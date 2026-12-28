package claudeapp

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/readonly"
)

// Wake sends a session a job's prompt, by one of two ways. When nothing has the
// session open, the claude command resumes it, in the permission mode it was last
// in. When something has, or when that command would give it a wider mode, the
// message goes in the outbox, and the module AgentM's plugin runs in every open
// session (harness/watch/wake.ts) passes it on.
func (a *App) Wake(ctx context.Context, s eventwatch.Session, job eventwatch.Job) error {
	if err := a.ready(ctx, job); err != nil {
		return err
	}
	if !readonly.IsSession(s.ID) {
		return errors.New("its session has an odd id")
	}
	found, err := filepath.Glob(filepath.Join(a.claude, "projects", "*", s.ID+".jsonl"))
	if err != nil || len(found) == 0 {
		return errors.New("its session is gone")
	}
	was, err := about(found[0])
	if err != nil || was.dir == "" {
		return errors.New("its session can't be opened any more")
	}
	open, err := a.held(ctx, s.ID)
	for i := 0; err == nil && !open && i < 10 && slices.Contains(a.shown, s.ID); i++ { // the app may be opening it at this moment
		if err = a.pause(ctx, 1); err == nil {
			open, err = a.held(ctx, s.ID)
		}
	}
	if err != nil {
		return err
	}
	if open {
		return a.pass(ctx, s.ID, job)
	}
	all, err := a.agents(ctx)
	if err != nil {
		return err
	}
	of := func(g agent) bool { return g.SessionID == s.ID }
	args := []string{"--resume", s.ID}
	short := s.ID[:8]
	if slices.ContainsFunc(all, func(g agent) bool { return of(g) && !g.over() }) {
		return errors.New("its session is busy")
	}
	if i := slices.IndexFunc(all, of); i >= 0 {
		short = all[i].ID
	}
	switch mode, saved, err := a.savedMode(short); {
	case err != nil:
		return err
	case !saved:
		// Only a session that has no saved options takes one; with any, it makes a copy.
		args = append(args, "--permission-mode", flagFor(was.mode))
	case mode != flagFor(was.mode) && was.mode != widest:
		return a.pass(ctx, s.ID, job)
	}
	if err := a.stop(ctx, short); err != nil {
		return err
	}
	err = a.send(ctx, job, short, was.dir, args...)
	var unsure eventwatch.Unsure
	if err == nil || errors.As(err, &unsure) {
		if kept := a.keep(job.ID, opened{Short: short, Session: s.ID, Woken: true}); kept != nil && err == nil {
			err = eventwatch.Unsure("it was woken, and that couldn't be written down")
		}
	}
	return err
}

// held says whether the app or a terminal has a session open. The app keeps a
// process ready for each session it shows, and the claude command doesn't list
// those; resuming such a session makes a copy. So this reads the notes that every
// Claude Code process keeps of itself.
func (a *App) held(ctx context.Context, session string) (bool, error) {
	errUnknown := errors.New("which sessions are open can't be read")
	notes, err := os.ReadDir(filepath.Join(a.claude, "sessions"))
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		return false, errUnknown
	}
	for _, note := range notes {
		if filepath.Ext(note.Name()) != ".json" {
			continue
		}
		var p struct {
			PID       int    `json:"pid"`
			SessionID string `json:"sessionId"`
			Kind      string `json:"kind"`
		}
		raw, err := hookrt.ReadSmall(filepath.Join(a.claude, "sessions", note.Name()))
		if errors.Is(err, os.ErrNotExist) {
			continue // it ended just now
		}
		if err == nil {
			err = json.Unmarshal(raw, &p)
		}
		if err != nil {
			return false, errUnknown
		}
		if p.SessionID != session || p.Kind == "bg" || p.Kind == "background" || p.PID <= 0 {
			continue
		}
		// A process that crashed leaves its note. ps finds none then, and fails.
		if out, err := a.run(ctx, "", "ps", "-o", "comm=", "-p", strconv.Itoa(p.PID)); err == nil && strings.Contains(out, "claude") {
			return true, nil
		} else if ctx.Err() != nil {
			return false, ctx.Err()
		}
	}
	return false, nil
}

const widest = "bypassPermissions"

const asks = "manual" // the mode that asks before most things. It is saved as "default"

// flagFor is the permission mode a session was last in, as the claude command takes
// it. What isn't known counts as the mode that asks.
func flagFor(mode string) string {
	if slices.Contains([]string{"acceptEdits", "auto", widest, "dontAsk", "plan"}, mode) {
		return mode
	}
	return asks
}

// savedMode is the permission mode that a background session was started with, and
// comes back in when it is resumed. saved is false when it has no saved options.
// "" is the person's usual mode, whatever that is, and one that isn't known stays as
// it is, so that it is never taken for a narrow one.
func (a *App) savedMode(short string) (mode string, saved bool, err error) {
	raw, err := hookrt.ReadSmall(filepath.Join(a.claude, "jobs", short, "state.json"))
	if errors.Is(err, os.ErrNotExist) {
		return "", false, nil
	}
	var job struct {
		Flags []string `json:"respawnFlags"`
	}
	if err == nil {
		err = json.Unmarshal(raw, &job)
	}
	if err != nil {
		return "", true, errors.New("its session's saved options can't be read")
	}
	named := func(v string) string {
		if v == "default" {
			return asks
		}
		return v
	}
	for i, f := range job.Flags {
		if f == "--dangerously-skip-permissions" {
			return widest, true, nil
		}
		if v, ok := strings.CutPrefix(f, "--permission-mode="); ok {
			mode = named(v)
		}
		if f == "--permission-mode" && i+1 < len(job.Flags) {
			mode = named(job.Flags[i+1])
		}
	}
	return mode, true, nil
}

// message is what the outbox holds for one job.
type message struct {
	Session string `json:"session"`       // Claude Code's id for it
	App     string `json:"app,omitempty"` // the app's, for another session to reach it by
	Text    string `json:"text"`
}

// pass leaves a message in the outbox, and waits for an open session to take it.
func (a *App) pass(ctx context.Context, session string, job eventwatch.Job) error {
	m := message{Session: session, Text: job.Prompt}
	r, err := a.recordOf(session)
	if err != nil {
		return err
	}
	if r != nil {
		m.App = r.App
	}
	raw, err := json.Marshal(m)
	if err != nil {
		return err
	}
	for _, dir := range []string{"outbox", "fate"} {
		if err := os.MkdirAll(filepath.Join(a.home, dir), 0o700); err != nil {
			return err
		}
	}
	at := a.in("outbox", job.ID+".json")
	if err := hookrt.ReplacePrivateFile(at, string(raw)+"\n"); err != nil {
		return err
	}
	defer os.Remove(at)
	// A minute for one to take it, and then as long again for one that has.
	for i := range 120 {
		if i == 60 {
			if mine, err := a.claim(job.ID, dropped); err != nil {
				return eventwatch.Unsure("its message couldn't be taken back")
			} else if mine {
				return errors.New("one Claude session has to be open to pass its message on, and none did")
			}
		}
		switch fate, err := a.fate(job.ID); {
		case err != nil:
			return eventwatch.Unsure("what became of its message can't be read")
		case fate == wentOut:
			return nil
		case fate == dropped:
			return errGivenUp // by a later check, while this one slept
		case fate == refused:
			return errors.New("the Claude app wouldn't pass its message on")
		}
		if err := a.pause(ctx, 1); err != nil {
			return err // the next check asks Took
		}
	}
	return eventwatch.Unsure("an open Claude session took its message and didn't say how it went")
}
