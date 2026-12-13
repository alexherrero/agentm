package enrich

import (
	"context"
	"errors"
	"fmt"
	"strings"
)

// The dreaming budget's say over each call (task 229).
//
// The nightly run may use a share of each weekly quota, and never the week's
// last tenth (agentm's experience-and-dreaming design, amendments of 2026-12-11
// and 2026-12-12). The spend ledger is where that share is kept, and every
// model call the daemon makes asks it first and books what it cost after. A
// call the ledger refuses is not made, and the refusal comes back as a
// DeferredError: the job stops and the work waits for a later night. It is not
// a failure, and nothing turns red over it.
//
// The ledger is a Python module, and stays the only code that works out the
// night's allowance; SpendGate is the seam, so this package neither knows where the
// ledger lives nor how to reach it.

// SpendGate asks the dreaming budget whether a call may run, and books it after.
type SpendGate interface {
	// Ask returns a hold for one call, or a *DeferredError when the budget or
	// its floor says no. Any other error is a ledger fault, which the caller
	// also treats as a refusal: an unbooked call is the one thing the budget
	// exists to prevent.
	Ask(ctx context.Context, call SpendCall) (SpendHold, error)
	// Settle books a call that ran. answered is false when the call returned
	// no envelope, and the hold then counts in full.
	Settle(ctx context.Context, h SpendHold, u Usage, answered bool) error
	// Release gives back a hold whose call never started.
	Release(ctx context.Context, h SpendHold) error
}

// SpendCall names one call for the ledger.
type SpendCall struct {
	// Check is the ledger's name for the spend: `agentmd <job>`.
	Check string
	Model string
}

// SpendHold is the ledger's answer to one Ask, carried back to Settle or Release.
// Token is the ledger's own hold, opaque here; it is empty when the ledger
// books the call without holding (fallback mode, where the daemon's token
// lines bound it).
type SpendHold struct {
	Token string
	Mode  string
	// Check is the name the call was asked under, for the booking.
	Check string
}

// ErrDeferred is what every DeferredError matches.
var ErrDeferred = errors.New("enrich: the dreaming budget deferred the call")

// DeferredError is a call the dreaming budget refused.
type DeferredError struct {
	// Reason is the ledger's own sentence.
	Reason string
	// Floor is true when the week is at or under its floor, rather than the
	// night's share being spent.
	Floor bool
}

func (e *DeferredError) Error() string { return "enrich: " + e.StoppedBy() }

// Is lets errors.Is(err, ErrDeferred) find a deferral however it is wrapped.
func (e *DeferredError) Is(target error) bool { return target == ErrDeferred }

// StoppedBy is the phrase a run's "stopped by" line takes.
func (e *DeferredError) StoppedBy() string {
	what := "the dreaming budget"
	if e.Floor {
		what = "the dreaming budget's floor"
	}
	if r := strings.TrimSpace(e.Reason); r != "" {
		return what + " (" + r + ")"
	}
	return what
}

// Deferral is the DeferredError inside err, when there is one.
func Deferral(err error) (*DeferredError, bool) {
	var d *DeferredError
	if errors.As(err, &d) {
		return d, true
	}
	return nil, false
}

// gateCheck is the ledger's name for this caller's spend: `agentmd` and the
// tier-table job, or `agentmd enrich` for a caller that names none (the
// enrichment pass's faithfulness judge spends under enrichment).
func (c *Caller) gateCheck() string {
	if c.Job != "" {
		return "agentmd " + c.Job
	}
	return "agentmd enrich"
}

// ask asks the gate for one call. ok is false when there is no gate.
func (c *Caller) ask(ctx context.Context) (SpendHold, bool, error) {
	if c.Spend == nil {
		return SpendHold{}, false, nil
	}
	h, err := c.Spend.Ask(ctx, SpendCall{Check: c.gateCheck(), Model: c.Model})
	if err == nil {
		return h, true, nil
	}
	if _, ok := Deferral(err); ok {
		return SpendHold{}, true, err
	}
	// Fail closed: a ledger that cannot answer cannot show room.
	return SpendHold{}, true, &DeferredError{Reason: fmt.Sprintf("the spend ledger could not be asked: %v", err)}
}

// settle books a call that ran. A booking that fails is reported and does not
// fail the call: the call has already happened, and its answer is still good.
func (c *Caller) settle(ctx context.Context, h SpendHold, u Usage, answered bool) {
	if err := c.Spend.Settle(context.WithoutCancel(ctx), h, u, answered); err != nil && c.SpendErr != nil {
		c.SpendErr(fmt.Errorf("booking %s in the spend ledger: %w", c.gateCheck(), err))
	}
}

// release gives back the hold of a call that never started.
func (c *Caller) release(ctx context.Context, h SpendHold) {
	if err := c.Spend.Release(context.WithoutCancel(ctx), h); err != nil && c.SpendErr != nil {
		c.SpendErr(fmt.Errorf("releasing a hold for %s in the spend ledger: %w", c.gateCheck(), err))
	}
}
