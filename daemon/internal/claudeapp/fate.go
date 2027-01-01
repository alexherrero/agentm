package claudeapp

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/handoff"
)

// handoff.Fates says what these mean.
const (
	sending = handoff.Sending
	dropped = handoff.Dropped

	wentOut = handoff.WentOut
	refused = handoff.Refused
)

func (a *App) fates() handoff.Fates { return handoff.Fates(filepath.Join(a.home, "fate")) }

func (a *App) claim(job, fate string) (bool, error) { return a.fates().Claim(job, fate) }

func (a *App) mark(job, how string) error { return a.fates().Mark(job, how, "") }

func (a *App) fate(job string) (string, error) { return a.fates().Of(job) }

// Took answers no only after it has claimed the job as dropped.
func (a *App) Took(_ context.Context, job string) (bool, error) {
	took, err := a.fates().Took(job)
	if err == nil && !took {
		_ = os.Remove(a.in("outbox", job+".json"))
	}
	return took, err
}

var errGivenUp = errors.New("another check gave this one up")

// send resumes a session with a job's prompt, once. Nothing may have the session
// open, and the caller has made sure of that.
func (a *App) send(ctx context.Context, job eventwatch.Job, short, dir string, args ...string) error {
	if ctx.Err() != nil {
		return ctx.Err()
	}
	if mine, err := a.claim(job.ID, sending); err != nil || !mine {
		return errors.Join(err, errGivenUp)
	}
	// From here on it isn't cut short: it either goes out or it doesn't.
	ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 2*time.Minute)
	defer cancel()
	got, err := a.background(ctx, dir, append(args, "--", job.Prompt)...)
	switch {
	case errors.Is(err, errNoID), err != nil && ctx.Err() != nil:
		return eventwatch.Unsure("the claude command didn't say how it went")
	case err != nil:
		return errors.Join(a.mark(job.ID, refused), err)
	case got != short:
		// Something else opened the session in the last seconds.
		why := "Claude Code made a copy of the session, which was stopped"
		if _, err := a.run(ctx, a.home, "claude", "stop", got); err != nil {
			why = "Claude Code made a copy of the session, " + got + ", which couldn't be stopped"
		}
		return eventwatch.Unsure(why)
	}
	if err := a.mark(job.ID, wentOut); err != nil {
		return eventwatch.Unsure("it went out, and that couldn't be written down")
	}
	return nil
}
