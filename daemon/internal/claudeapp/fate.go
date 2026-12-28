package claudeapp

import (
	"context"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// A job's prompt goes out at most once, whoever wakes up late: just before it goes,
// the sender claims the job's fate as sending, and whoever gives the job up claims
// it as dropped. One file can be made only once, so only one of them can.
// How the sending went is then written beside it.
const (
	sending = "sending"
	dropped = "dropped"

	wentOut = ".done"
	refused = ".failed"
)

// claim is true for the one that decides a job's fate.
func (a *App) claim(job, fate string) (bool, error) {
	at := a.in("fate", job)
	if err := os.MkdirAll(filepath.Dir(at), 0o700); err != nil {
		return false, err
	}
	// Written whole beside it first, so that nobody can find it empty.
	f, err := os.CreateTemp(filepath.Dir(at), ".claim-")
	if err != nil {
		return false, err
	}
	defer os.Remove(f.Name())
	_, err = f.WriteString(fate)
	if err = errors.Join(err, f.Close()); err != nil {
		return false, err
	}
	err = os.Link(f.Name(), at)
	if errors.Is(err, fs.ErrExist) {
		return false, nil
	}
	return err == nil, err
}

func (a *App) mark(job, how string) error {
	return hookrt.ReplacePrivateFile(a.in("fate", job+how), "")
}

// fate is what was decided about a job: "" for nothing yet.
func (a *App) fate(job string) (string, error) {
	raw, err := os.ReadFile(a.in("fate", job))
	if errors.Is(err, fs.ErrNotExist) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	for _, how := range []string{wentOut, refused} {
		if hookrt.Exists(a.in("fate", job+how)) {
			return how, nil
		}
	}
	if strings.TrimSpace(string(raw)) == dropped {
		return dropped, nil
	}
	return sending, nil
}

// Took answers no only after it has claimed the job as dropped.
func (a *App) Took(_ context.Context, job string) (bool, error) {
	if _, err := a.claim(job, dropped); err != nil {
		return false, err
	}
	switch fate, err := a.fate(job); {
	case err != nil:
		return false, err
	case fate == wentOut:
		return true, nil
	case fate == sending:
		return false, errors.New("it was being sent when the check was cut off")
	}
	_ = os.Remove(a.in("outbox", job+".json"))
	return false, nil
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
