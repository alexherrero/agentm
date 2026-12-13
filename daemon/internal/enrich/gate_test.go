package enrich

import (
	"context"
	"errors"
	"fmt"
	"path/filepath"
	"strings"
	"sync"
	"testing"
)

// fakeGate is the spend ledger in miniature: it grants or refuses, and
// remembers what it was told.
type fakeGate struct {
	mu       sync.Mutex
	refuse   error // returned by Ask when set
	asked    []SpendCall
	settled  []fakeSettle
	released []SpendHold
	// refuseAfter refuses every Ask after this many grants; zero never does.
	refuseAfter int
}

type fakeSettle struct {
	hold     SpendHold
	usage    Usage
	answered bool
}

func (g *fakeGate) Ask(_ context.Context, c SpendCall) (SpendHold, error) {
	g.mu.Lock()
	defer g.mu.Unlock()
	g.asked = append(g.asked, c)
	if g.refuse != nil {
		return SpendHold{}, g.refuse
	}
	if g.refuseAfter > 0 && len(g.asked) > g.refuseAfter {
		return SpendHold{}, &DeferredError{Reason: "$20.00 spent of $20.00"}
	}
	return SpendHold{Token: fmt.Sprintf("hold-%d", len(g.asked)), Mode: "quota"}, nil
}

func (g *fakeGate) Settle(_ context.Context, h SpendHold, u Usage, answered bool) error {
	g.mu.Lock()
	defer g.mu.Unlock()
	g.settled = append(g.settled, fakeSettle{h, u, answered})
	return nil
}

func (g *fakeGate) Release(_ context.Context, h SpendHold) error {
	g.mu.Lock()
	defer g.mu.Unlock()
	g.released = append(g.released, h)
	return nil
}

// Every call the daemon makes is booked: the hold it was granted is settled
// with what the envelope says it cost, under the job's own name.
func TestAGatedCallIsBookedWithItsCostUnderItsJob(t *testing.T) {
	g := &fakeGate{}
	c := newStubCaller(t, stubOpts{stdout: "ok", inTokens: 150000, outTokens: 50000})
	c.Spend, c.Job = g, "crystallize"
	if _, err := c.Call(context.Background(), "p"); err != nil {
		t.Fatalf("Call: %v", err)
	}
	if len(g.asked) != 1 || g.asked[0].Check != "agentmd crystallize" || g.asked[0].Model != "sonnet" {
		t.Fatalf("asked %+v, want one ask for agentmd crystallize on sonnet", g.asked)
	}
	if len(g.settled) != 1 {
		t.Fatalf("settled %d times, want once", len(g.settled))
	}
	s := g.settled[0]
	if s.hold.Token != "hold-1" || !s.answered || s.usage.CostUSD != 0.2 {
		t.Errorf("settled %+v, want hold-1 answered at $0.20", s)
	}
}

// A refused call is never made: nothing reaches the model, nothing is metered,
// and the error says it was the budget.
func TestARefusedCallIsNotMadeAndSaysWhy(t *testing.T) {
	g := &fakeGate{refuse: &DeferredError{Reason: "$19.98 spent of $20.00"}}
	c := newStubCaller(t, stubOpts{stdout: "ok", inTokens: 10})
	m := NewMeter()
	c.Spend, c.Meter = g, m
	_, err := c.Call(context.Background(), "p")
	if !errors.Is(err, ErrDeferred) {
		t.Fatalf("err = %v, want a deferral", err)
	}
	if m.Total().Calls != 0 || len(g.settled) != 0 {
		t.Errorf("a refused call was metered (%d calls) or settled (%d)", m.Total().Calls, len(g.settled))
	}
	if !strings.Contains(err.Error(), "the dreaming budget ($19.98 spent of $20.00)") {
		t.Errorf("err = %q, want the budget and the ledger's reason", err)
	}
}

func TestAFloorRefusalNamesTheFloor(t *testing.T) {
	g := &fakeGate{refuse: &DeferredError{Floor: true,
		Reason: "the Claude week has 8.0% left, at or under the 10% floor"}}
	c := newStubCaller(t, stubOpts{stdout: "ok"})
	c.Spend = g
	_, err := c.Call(context.Background(), "p")
	d, ok := Deferral(err)
	if !ok || !d.Floor {
		t.Fatalf("err = %v, want a floor deferral", err)
	}
	if !strings.HasPrefix(d.StoppedBy(), "the dreaming budget's floor (the Claude week has 8.0% left") {
		t.Errorf("StoppedBy = %q", d.StoppedBy())
	}
}

// A ledger that cannot answer cannot show room: the call is refused, and the
// reason names the fault.
func TestALedgerFaultRefusesTheCall(t *testing.T) {
	g := &fakeGate{refuse: errors.New("python3: not found")}
	c := newStubCaller(t, stubOpts{stdout: "ok"})
	c.Spend = g
	_, err := c.Call(context.Background(), "p")
	d, ok := Deferral(err)
	if !ok || d.Floor {
		t.Fatalf("err = %v, want a (non-floor) deferral", err)
	}
	if !strings.Contains(d.Reason, "the spend ledger could not be asked: python3: not found") {
		t.Errorf("reason = %q", d.Reason)
	}
}

// A call that fails with no envelope counts its hold in full; one that fails
// with an envelope is booked at the envelope's cost.
func TestAFailedCallSettlesUnansweredOrAtItsCost(t *testing.T) {
	g := &fakeGate{}
	c := newStubCaller(t, stubOpts{exit: 1, stderr: "boom"})
	c.Spend = g
	if _, err := c.Call(context.Background(), "p"); err == nil {
		t.Fatal("a failing call returned no error")
	}
	if len(g.settled) != 1 || g.settled[0].answered {
		t.Fatalf("settled %+v, want one unanswered settle", g.settled)
	}

	g2 := &fakeGate{}
	c2 := newStubCaller(t, stubOpts{stdout: "usage limit reached", exit: 1, inTokens: 1000})
	c2.Spend = g2
	if _, err := c2.Call(context.Background(), "p"); err == nil {
		t.Fatal("an error envelope returned no error")
	}
	if len(g2.settled) != 1 || !g2.settled[0].answered || g2.settled[0].usage.InputTokens != 1000 {
		t.Fatalf("settled %+v, want one answered settle with the envelope's usage", g2.settled)
	}
}

// A process that never starts spent nothing, so its hold goes back.
func TestACallThatNeverStartsReleasesItsHold(t *testing.T) {
	g := &fakeGate{}
	c := DefaultCaller("sonnet")
	c.Bin = filepath.Join(t.TempDir(), "no-such-claude")
	c.Spend = g
	if _, err := c.Call(context.Background(), "p"); err == nil {
		t.Fatal("a missing binary returned no error")
	}
	if len(g.released) != 1 || len(g.settled) != 0 {
		t.Errorf("released %d, settled %d; want the hold given back and nothing booked",
			len(g.released), len(g.settled))
	}
}

// With routes the judge and every tier through the same budget.
func TestWithKeepsTheGate(t *testing.T) {
	g := &fakeGate{}
	c := DefaultCaller("opus")
	c.Spend = g
	if c.With(Route{Model: "haiku", Tier: TierCheap, Job: "summarize"}, "x").Spend != g {
		t.Error("a routed copy lost the gate, so its calls would go unbooked")
	}
}

// The batch stops when the budget refuses, reports itself deferred rather than
// failed, and leaves the cursor before the refused note so the next run takes
// it first.
func TestTheBatchDefersWhenTheBudgetRefuses(t *testing.T) {
	p := passWith(t, "enriched")
	p.caller.Spend = &fakeGate{refuseAfter: 3}
	write, written := collector()

	rep, err := p.RunBatch(context.Background(), queue(fixture(10)), write, "",
		Budget{MaxCalls: 50, PageSize: 4, MaxFailuresInARow: 2})
	if err != nil {
		t.Fatalf("RunBatch: %v", err)
	}
	if !rep.Deferred || !strings.HasPrefix(rep.StoppedBy, "the dreaming budget (") {
		t.Errorf("deferred %v, stopped by %q; want a deferral by the dreaming budget", rep.Deferred, rep.StoppedBy)
	}
	if rep.Failed != 0 || len(rep.Errors) != 0 {
		t.Errorf("a deferral counted as %d failure(s): %v", rep.Failed, rep.Errors)
	}
	if n := len(written()); n != 3 {
		t.Errorf("wrote %d notes, want the 3 the budget allowed", n)
	}
	if rep.Cursor != "agent/memory/n002.md" {
		t.Errorf("cursor %q, want the last note written (n002), so n003 is next", rep.Cursor)
	}
	if rep.Calls != 3 || rep.Considered != 3 {
		t.Errorf("calls %d considered %d, want 3 and 3", rep.Calls, rep.Considered)
	}
}
