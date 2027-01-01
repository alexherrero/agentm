package claudeapp

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"maps"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/readonly"
)

// opened is a session this package opened or woke in the background.
type opened struct {
	Short   string `json:"short"`
	Session string `json:"session"`
	Woken   bool   `json:"woken,omitempty"` // it was there before, so it is never removed
	// Since when the app shows it, or was asked to, for one that still has to go to Now.
	Shown time.Time `json:"shown,omitzero"`
}

func (a *App) keep(job string, o opened) error {
	raw, err := json.Marshal(o)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Join(a.home, "sessions"), 0o700); err != nil {
		return err
	}
	return hookrt.ReplacePrivateFile(a.in("sessions", job), string(raw)+"\n")
}

var repoForm = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$`)

// Start opens a session with a first prompt that asks for nothing, and sends the
// job's own once the session is known: to be held to reading, if it must be. A
// session that shows nothing about that, because it skipped its start file, is
// removed, and one more is tried.
func (a *App) Start(ctx context.Context, job eventwatch.Job) error {
	if err := a.ready(ctx, job); err != nil {
		return err
	}
	if !repoForm.MatchString(job.Repository) || strings.HasSuffix(job.Repository, "/.") || strings.HasSuffix(job.Repository, "/..") {
		return errors.New("its repository has an odd name")
	}
	for try := 1; ; try++ {
		o, err := a.open(ctx, job)
		var unsure eventwatch.Unsure
		if err == nil || errors.As(err, &unsure) || o.Short == "" {
			return err
		}
		// Nothing was asked of it, so it goes. What can't be cleared now, Tidy clears.
		again := try == 1 && errors.Is(err, errSkipped)
		if !again {
			_, _ = a.claim(job.ID, dropped)
		}
		clearing, cancel := context.WithTimeout(context.WithoutCancel(ctx), time.Minute)
		a.remove(clearing, job.ID, o)
		cancel()
		if again && hookrt.Exists(a.in("sessions", job.ID)) {
			_, _ = a.claim(job.ID, dropped) // the first is still there, so there is no second
			again = false
		}
		if !again {
			return err
		}
	}
}

// open is one try at a start. With an error, it gives the session that has to go, if
// there is one.
func (a *App) open(ctx context.Context, job eventwatch.Job) (o opened, err error) {
	dir, prompt, args, err := a.place(ctx, job)
	if err != nil {
		return o, err
	}
	args = append(args, "--name="+job.Name)
	if job.ReadOnly {
		if err := a.hooked(dir); err != nil {
			a.clear(job.ID)
			return o, err
		}
		if prompt, err = a.limits().Offer(job.ID, job.Scripts); err != nil {
			a.clear(job.ID)
			return o, err
		}
		defer a.limits().Withdraw(job.ID)
		// dontAsk refuses what would otherwise wait for an answer. The hook is the limit.
		args = append(args, "--permission-mode", "dontAsk")
	}
	if o.Short, err = a.background(ctx, dir, append(args, "--", prompt)...); err != nil {
		a.clear(job.ID)
		return o, err
	}
	if err = a.keep(job.ID, o); err == nil {
		err = a.prepare(ctx, job, &o)
	}
	if err == nil {
		err = a.send(ctx, job, o.Short, dir, "--resume", o.Session)
	}
	return o, err
}

// prepare waits for a new session's first answer, and ends its process.
func (a *App) prepare(ctx context.Context, job eventwatch.Job, o *opened) error {
	g, err := a.until(ctx, 120, func(g agent) bool { return g.ID == o.Short }, func(g *agent) bool { return g != nil && g.SessionID != "" && g.settled() })
	if err != nil {
		return err
	}
	o.Session = g.SessionID
	if err := a.keep(job.ID, *o); err != nil {
		return err
	}
	if g.State != "done" {
		return errors.New("a new Claude session gave no first answer")
	}
	if err := a.stop(ctx, o.Short); err != nil || !job.ReadOnly {
		return err
	}
	return a.proven(ctx, job.ID, o.Session)
}

var (
	errHookDead = errors.New("the hook that holds a session to reading isn't working")
	errSkipped  = errors.New("a new Claude session answered without opening its start file, so nothing showed that it only reads")
)

// proven is nil only when the hook has shown that it holds a new session to reading.
// Otherwise it says what is wrong: the hook, or a session that gave it nothing to
// judge. Only its saved file tells those two apart, and that is whole once it stopped.
func (a *App) proven(ctx context.Context, job, session string) error {
	d := a.limits()
	if d.Taken(job, session) {
		return nil
	}
	if !d.Holds(session) {
		return errHookDead
	}
	found, _ := filepath.Glob(filepath.Join(a.claude, "projects", "*", session+".jsonl"))
	if len(found) == 0 {
		return errNotSeen
	}
	asked := false // it called for the file, and the hook didn't say so
	whole := true
	err := eachLine(ctx, found[0], func(line []byte) {
		if len(line) == 0 {
			return // the file ends with a line's end
		}
		var r row
		var blocks []block
		if json.Unmarshal(line, &r) != nil || r.Type == "assistant" && json.Unmarshal(r.Message.Content, &blocks) != nil {
			whole = false
			return
		}
		for _, b := range blocks {
			asked = asked || b.Type == "tool_use" && b.Name == "Read" && d.Offers(job, b.Input.Path)
		}
	})
	switch {
	case ctx.Err() != nil:
		return ctx.Err()
	case asked:
		return errHookDead
	case err != nil, !whole:
		return errNotSeen
	}
	return errSkipped
}

var errNotSeen = errors.New("nothing showed that a new session only reads, and what it did can't be read")

// hooked says whether the hook that holds a session to reading is set up for
// sessions in a folder: in the person's own settings or a plugin they switched on.
// The folder's settings can only take it away. A new session shows by itself that
// the hook works, but by then it has read that folder's instructions once.
func (a *App) hooked(dir string) error {
	has := func(path string) bool {
		raw, err := hookrt.ReadText(path)
		return err == nil && strings.Contains(raw, "hook "+readonly.Hook.Name)
	}
	on := map[string]bool{} // the plugins
	own := filepath.Join(a.claude, "settings.json")
	for _, path := range []string{own, filepath.Join(dir, ".claude", "settings.json"), filepath.Join(dir, ".claude", "settings.local.json")} {
		// By its exact keys, as Claude Code reads it: Go would take disableallhooks for one.
		var its map[string]json.RawMessage
		raw, err := hookrt.ReadSmall(path)
		if errors.Is(err, fs.ErrNotExist) {
			continue
		}
		if err != nil || json.Unmarshal(raw, &its) != nil {
			return errNoHook
		}
		if off, set := its["disableAllHooks"]; set && string(off) != "false" {
			return errNoHook
		}
		if _, sets := its["env"]; sets && path != own {
			return errors.New("the folder's own settings set environment variables, which can keep the hook from working")
		}
		var enabled map[string]json.RawMessage
		if raw, set := its["enabledPlugins"]; set && json.Unmarshal(raw, &enabled) != nil {
			return errNoHook
		}
		for name, v := range enabled {
			on[name] = string(v) == "true" && (path == own || on[name])
		}
	}
	if has(own) {
		return nil
	}
	var plugins struct {
		Plugins map[string][]struct{ InstallPath string }
	}
	if raw, err := hookrt.ReadSmall(filepath.Join(a.claude, "plugins", "installed_plugins.json")); err == nil {
		_ = json.Unmarshal(raw, &plugins)
	}
	for name, all := range plugins.Plugins {
		for _, p := range all {
			if on[name] && has(filepath.Join(p.InstallPath, "hooks", "hooks.json")) {
				return nil
			}
		}
	}
	return errNoHook
}

var errNoHook = errors.New("the hook that holds a session to reading isn't switched on")

// place is the folder a job's session opens in, with what else its start needs.
func (a *App) place(ctx context.Context, job eventwatch.Job) (dir, prompt string, args []string, err error) {
	prompt = "Answer only: ready."
	dir, err = a.folderOf(job.Repository)
	switch {
	case err != nil:
		return "", "", nil, err
	case dir != "" && job.ReadOnly:
		return dir, prompt, nil, nil
	case dir != "":
		return dir, prompt, []string{"--worktree", "watch-" + job.ID}, nil // the person's own copy stays as it is
	case job.ReadOnly:
		dir = filepath.Join(a.limits().Rooms(), job.ID)
		return dir, prompt, nil, os.MkdirAll(dir, 0o700)
	}
	// A new repository is never trusted, but a plain folder in a trusted one is, so
	// the session opens beside the copy.
	dir = a.in("copies", job.ID)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return "", "", nil, err
	}
	// The copy's name isn't the repository's own: one called .claude would be read as
	// this folder's settings.
	const name = "repo"
	if _, err := a.run(ctx, dir, "gh", "repo", "clone", job.Repository, filepath.Join(dir, name)); err != nil {
		a.clear(job.ID)
		return "", "", nil, fmt.Errorf("%s couldn't be copied to this Mac", job.Repository)
	}
	return dir, "Your copy of " + job.Repository + " is the folder " + name + " in this one. Work in there. Answer only: ready.", nil, nil
}

// clear removes the folder made for a job that never got its session.
func (a *App) clear(job string) {
	_ = os.RemoveAll(a.in("copies", job))
	_ = os.Remove(filepath.Join(a.limits().Rooms(), job)) // empty, or it stays
	_ = os.Remove(a.limits().Notes(job))
}

// remove takes away a session that was never asked for anything.
func (a *App) remove(ctx context.Context, job string, o opened) {
	if !o.Woken {
		if a.stop(ctx, o.Short) != nil {
			return
		}
		if _, err := a.run(ctx, a.home, "claude", "rm", o.Short); err != nil {
			return
		}
		a.clear(job)
	}
	_ = os.Remove(a.in("sessions", job))
}

var origin = regexp.MustCompile(`(?i)^(?:[a-z+]+://)?(?:[^/@]*@)?github\.com[:/]([A-Za-z0-9-]+/[A-Za-z0-9._-]+?)(?:\.git)?/?$`)

// folderOf is the repository's own folder on this Mac: one that Claude Code
// already trusts, since only the person can say so of another. "" for none.
func (a *App) folderOf(repository string) (string, error) {
	raw, err := hookrt.ReadSmall(a.trusted)
	if errors.Is(err, fs.ErrNotExist) {
		return "", nil
	}
	var known struct { // the file holds more, which is not looked at
		Projects map[string]struct {
			Trusted bool `json:"hasTrustDialogAccepted"`
		} `json:"projects"`
	}
	if err == nil {
		err = json.Unmarshal(raw, &known)
	}
	if err != nil {
		return "", errors.New("the folders that Claude Code trusts can't be read")
	}
	var found []string
	for dir, p := range known.Projects {
		if !p.Trusted || !filepath.IsAbs(dir) || strings.Contains(filepath.ToSlash(dir), "/.claude/worktrees/") {
			continue
		}
		if strings.HasPrefix(dir, a.home+string(filepath.Separator)) {
			continue // a copy made for one job is no other job's
		}
		config, err := hookrt.ReadText(filepath.Join(dir, ".git", "config")) // a linked worktree has none there
		if err == nil && strings.EqualFold(originOf(config), repository) {
			found = append(found, dir)
		}
	}
	_, name, _ := strings.Cut(repository, "/")
	slices.SortFunc(found, func(x, y string) int { // the one named like it, then the plainest path
		named := func(p string) int {
			if strings.EqualFold(filepath.Base(p), name) {
				return 0
			}
			return 1
		}
		if d := named(x) - named(y); d != 0 {
			return d
		}
		if d := len(x) - len(y); d != 0 {
			return d
		}
		return strings.Compare(x, y)
	})
	if len(found) == 0 {
		return "", nil
	}
	return found[0], nil
}

// originOf is the owner/name of a git config's origin on GitHub.
func originOf(config string) string {
	in := false
	for line := range strings.Lines(config) {
		line = strings.TrimSpace(line)
		if strings.HasPrefix(line, "[") {
			in = line == `[remote "origin"]`
			continue
		}
		key, url, _ := strings.Cut(line, "=")
		if in && strings.TrimSpace(key) == "url" {
			if m := origin.FindStringSubmatch(strings.TrimSpace(url)); m != nil {
				return m[1]
			}
		}
	}
	return ""
}

// Tidy puts away what earlier checks opened: a session that has finished is stopped
// and shown in the app, and one whose job was given up is removed. One that got its job
// goes to Now, as soon as the app has it.
func (a *App) Tidy(ctx context.Context) error {
	if !a.isMac {
		return nil
	}
	a.forget()
	open, err := a.isOpen(ctx) // which also ends the wait for the next notification
	if err != nil || !open {
		return err
	}
	entries, err := os.ReadDir(filepath.Join(a.home, "sessions"))
	if errors.Is(err, fs.ErrNotExist) || err == nil && len(entries) == 0 {
		return nil
	}
	if err != nil {
		return err
	}
	all, err := a.agents(ctx)
	if err != nil {
		return err
	}
	var failed error
	onTheWay := map[string]string{} // the sessions the app was asked to show, by their jobs
	for _, e := range entries {
		job := e.Name()
		raw, err := hookrt.ReadSmall(a.in("sessions", job))
		var o opened
		if err != nil || json.Unmarshal(raw, &o) != nil {
			continue
		}
		if _, err := a.claim(job, dropped); err != nil { // a check that only slept can't use it any more
			return err
		}
		fate, err := a.fate(job)
		if err != nil {
			return err
		}
		if fate == dropped || fate == refused {
			a.remove(ctx, job, o)
			continue
		}
		moves := fate != wentOut || a.toNow(job, o.Session)
		if !o.Shown.IsZero() {
			if moves || time.Since(o.Shown) > 24*time.Hour {
				_ = os.Remove(a.in("sessions", job))
			}
			continue
		}
		if i := slices.IndexFunc(all, func(g agent) bool { return g.ID == o.Short }); i >= 0 {
			if !all[i].over() {
				continue
			}
			if all[i].PID != 0 {
				if err := a.stop(ctx, o.Short); err != nil {
					failed = errors.Join(failed, err)
					continue
				}
			}
		}
		rec, err := a.recordOf(o.Session)
		if err != nil {
			failed = errors.Join(failed, errors.New("whether the Claude app shows a finished session can't be read"))
			continue
		}
		if rec == nil {
			if _, err := a.run(ctx, "", "open", "-g", "claude://resume?session="+o.Session); err != nil {
				failed = errors.Join(failed, errors.New("a finished session couldn't be shown in the Claude app"))
				continue
			}
			a.shown = append(a.shown, o.Session)
		}
		o.Shown = time.Now()
		if !moves && a.keep(job, o) == nil {
			onTheWay[job] = o.Session
			continue
		}
		_ = os.Remove(a.in("sessions", job))
	}
	// The app needs a moment. What takes longer is looked at again by the next checks.
	for i := 0; i < 30 && len(onTheWay) > 0 && a.pause(ctx, 1) == nil; i++ {
		maps.DeleteFunc(onTheWay, func(job, session string) bool {
			moves := a.toNow(job, session)
			if moves {
				_ = os.Remove(a.in("sessions", job))
			}
			return moves
		})
	}
	return failed
}

// forget drops what was decided about jobs long gone. A job's id is never used twice.
func (a *App) forget() {
	for _, kind := range []string{"fate", "now"} {
		entries, _ := os.ReadDir(filepath.Join(a.home, kind))
		for _, e := range entries {
			if i, err := e.Info(); err == nil && time.Since(i.ModTime()) > 90*24*time.Hour {
				_ = os.Remove(a.in(kind, e.Name()))
			}
		}
	}
}
