// Package claudeapp starts, finds and wakes Claude Code sessions on this Mac for
// the event watcher (eventwatch.App). It drives the `claude` command and the
// Claude app, reads what both keep on disk, and changes no setting of either.
package claudeapp

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/readonly"
)

// App is Claude, as the watcher sees it. In the watcher's folder it keeps, besides
// what readonly.Dir does:
//
//	fate/<job>       who has the last word on a job (see claim)
//	sessions/<job>   a session it opened or woke, until it is put away (see Tidy)
//	outbox/<job>     a message for a session that is open (see Wake)
//	now/<job>        a session to move to the sidebar's section Now (see toNow)
//	copies/<job>/    a fresh copy of a repository that has none on this Mac
//	told             a notification was shown since the app was last open
type App struct {
	home    string // the watcher's folder
	user    string // the person's home folder
	claude  string // Claude Code's folder
	trusted string // the file it keeps its folders in
	records string // the app's own records of its sessions

	// What a test puts something else in for.
	isMac bool
	run   func(ctx context.Context, dir, program string, args ...string) (string, error)
	tick  time.Duration // between two looks at something that is on its way
	look  func()        // before each of them, nil for nothing

	closed []string // the jobs that found the app closed in this check
	shown  []string // the sessions the app was asked to show in this check
}

var _ eventwatch.App = (*App)(nil)

// New is Claude on this machine, for the watcher whose folder is home.
func New(env hookrt.Env, home string) *App {
	a := &App{home: home, user: env.Home(), isMac: runtime.GOOS == "darwin", run: run, tick: time.Second}
	a.claude, a.trusted = filepath.Join(a.user, ".claude"), filepath.Join(a.user, ".claude.json")
	if set := env.Get("CLAUDE_CONFIG_DIR"); set != "" {
		a.claude = hookrt.CleanPath(env, set)
		a.trusted = filepath.Join(a.claude, ".claude.json")
	}
	a.records = filepath.Join(a.user, "Library", "Application Support", "Claude", "claude-code-sessions")
	return a
}

func (a *App) limits() readonly.Dir { return readonly.Dir(a.home) }

func (a *App) in(kind, job string) string { return filepath.Join(a.home, kind, job) }

// run is the one way this package starts a program, and program is one of five.
// Every argument is passed as it is: no shell reads them. It gives what the program
// printed, with its warnings after that.
func run(ctx context.Context, dir, program string, args ...string) (string, error) {
	path := map[string]string{"ps": "/bin/ps", "open": "/usr/bin/open", "osascript": "/usr/bin/osascript"}[program]
	if path == "" {
		var err error
		if path, err = exec.LookPath(program); err != nil {
			// The background runner's PATH is short.
			home, _ := os.UserHomeDir()
			for _, dir := range []string{filepath.Join(home, ".local", "bin"), "/opt/homebrew/bin", "/usr/local/bin"} {
				if at := filepath.Join(dir, program); hookrt.Exists(at) {
					path = at
					break
				}
			}
		}
		if path == "" {
			return "", fmt.Errorf("the %s command isn't installed", program)
		}
	}
	cmd := exec.CommandContext(ctx, path, args...)
	var out, warned bytes.Buffer
	cmd.Dir, cmd.Stdout, cmd.Stderr = dir, &out, &warned
	cmd.Env = outside(os.Environ())
	cmd.WaitDelay = 5 * time.Second // what it leaves running may keep its output open
	err := cmd.Run()
	if errors.Is(err, exec.ErrWaitDelay) {
		err = nil
	}
	return out.String() + "\n" + warned.String(), err
}

// outside is an environment without what a Claude Code session gives the programs
// it runs. A session started with it would take itself for a part of that one.
func outside(env []string) []string {
	if !slices.ContainsFunc(env, func(v string) bool { return strings.HasPrefix(v, "CLAUDECODE=") }) {
		return env
	}
	return slices.DeleteFunc(slices.Clone(env), func(v string) bool {
		return strings.HasPrefix(v, "CLAUDE") && !strings.HasPrefix(v, "CLAUDE_CONFIG_DIR=")
	})
}

var errClosed = errors.New("the Claude app isn't open")

// ready says why no session can be started or woken now, if none can.
func (a *App) ready(ctx context.Context, job eventwatch.Job) error {
	if !a.isMac {
		return errors.New("Claude sessions can only be started on a Mac")
	}
	open, err := a.isOpen(ctx)
	if err != nil {
		return err
	}
	if !open {
		a.closed = append(a.closed, job.Name)
		return errClosed
	}
	return nil
}

func (a *App) isOpen(ctx context.Context) (bool, error) {
	out, err := a.run(ctx, "", "ps", "-axo", "comm=")
	if err != nil {
		return false, errors.New("the list of open apps can't be read")
	}
	for line := range strings.Lines(out) {
		if strings.HasSuffix(strings.TrimSpace(line), "/Claude.app/Contents/MacOS/Claude") {
			_ = os.Remove(filepath.Join(a.home, "told"))
			return true, nil
		}
	}
	return false, nil
}

// Tell shows one notification when jobs of this check wait for the app, and no
// other until the app has been open again.
func (a *App) Tell(ctx context.Context) error {
	told := filepath.Join(a.home, "told")
	if len(a.closed) == 0 || hookrt.Exists(told) {
		return nil
	}
	text := a.closed[0]
	if more := len(a.closed) - 1; more > 0 {
		text = fmt.Sprintf("%s, and %d more", text, more)
	}
	// The text is handed to the script as an argument, and is never part of it.
	_, err := a.run(ctx, "", "osascript", "-e", "on run argv", "-e",
		"display notification (item 1 of argv) with title (item 2 of argv)", "-e", "end run",
		"Waiting: "+text, "Open Claude to start this")
	if err != nil {
		return errors.New("the notification about the closed Claude app couldn't be shown")
	}
	return hookrt.ReplacePrivateFile(told, "")
}

// agent is a session as `claude agents` lists it.
type agent struct {
	PID       int    `json:"pid"` // 0 when nothing runs it
	ID        string `json:"id"`  // the short one, which only a background session has
	SessionID string `json:"sessionId"`
	Kind      string `json:"kind"`   // background or interactive
	Status    string `json:"status"` // busy or idle, while it runs
	State     string `json:"state"`  // a background session's: done, blocked and more
}

// over is true once a background session has no more to do by itself.
func (g agent) over() bool {
	return g.PID == 0 || g.settled()
}

// settled is over by its own word. A session that is only starting has no process yet
// either.
func (g agent) settled() bool {
	return g.Status != "busy" && slices.Contains([]string{"done", "blocked", "failed", "stopped"}, g.State)
}

func (a *App) agents(ctx context.Context) ([]agent, error) {
	out, err := a.run(ctx, a.home, "claude", "agents", "--json", "--all")
	var all []agent
	if err == nil {
		err = json.NewDecoder(strings.NewReader(out)).Decode(&all) // and no further: a warning may follow
	}
	if err != nil {
		return nil, errors.New("the claude command doesn't list its sessions")
	}
	return all, nil
}

// until waits for one session to be as asked, and gives it as it last was: nil when
// it isn't listed.
func (a *App) until(ctx context.Context, tries int, is func(agent) bool, ok func(*agent) bool) (last *agent, err error) {
	for range tries {
		all, err := a.agents(ctx)
		if err != nil {
			return nil, err
		}
		last = nil
		if i := slices.IndexFunc(all, is); i >= 0 {
			last = &all[i]
		}
		if ok(last) {
			return last, nil
		}
		if err := a.pause(ctx, 1); err != nil {
			return last, err
		}
	}
	return last, errTooLong
}

var errTooLong = errors.New("the claude command took too long")

func (a *App) pause(ctx context.Context, ticks int) error {
	if a.look != nil {
		a.look()
	}
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-time.After(time.Duration(ticks) * a.tick):
		return nil
	}
}

// stop ends a background session's process, and waits until Claude Code has let go of
// the session: one resumed before that becomes a copy.
func (a *App) stop(ctx context.Context, short string) error {
	is := func(g agent) bool { return g.ID == short }
	ended := func(g *agent) bool { return g == nil || g.PID == 0 }
	if g, err := a.until(ctx, 1, is, ended); err == nil {
		return a.letGo(ctx, short, g != nil)
	}
	if _, err := a.run(ctx, a.home, "claude", "stop", short); err != nil {
		return errors.New("a session couldn't be stopped")
	}
	if _, err := a.until(ctx, 30, is, ended); err != nil {
		return err
	}
	return a.letGo(ctx, short, true)
}

// letGo waits until Claude Code's daemon no longer has a session. That comes after the
// session's process has left `claude agents`: half a second later, or more than five.
// listed says that `claude agents` has the session, so that there was a daemon.
func (a *App) letGo(ctx context.Context, short string, listed bool) error {
	for waits := 30; ; waits-- {
		has, err := a.daemonHas(ctx, short, listed)
		if err == nil && !has {
			return nil
		}
		why := errNotLetGo
		if err != nil {
			why = err // its file may only be half written at this moment
		}
		if waits == 0 {
			return why
		}
		if err := a.pause(ctx, 1); err != nil {
			return err
		}
	}
}

var (
	errNotLetGo = errors.New("Claude Code didn't let go of a session that was stopped")
	errNoRoster = errors.New("whether Claude Code has let go of a session can't be read")
)

// daemonHas reads the daemon's own list of the sessions it has. It writes that list as
// it lets go of one, and leaves it there when it ends.
func (a *App) daemonHas(ctx context.Context, short string, listed bool) (bool, error) {
	raw, err := hookrt.ReadSmall(filepath.Join(a.claude, "daemon", "roster.json"))
	if errors.Is(err, fs.ErrNotExist) && !listed {
		return false, nil // nothing was ever in the background here
	}
	var its struct {
		PID     int `json:"supervisorPid"`
		Workers map[string]struct {
			PID int `json:"pid"`
		} `json:"workers"`
	}
	if err != nil || json.Unmarshal(raw, &its) != nil || its.Workers == nil {
		return false, errNoRoster
	}
	w, has := its.Workers[short]
	if !has {
		return false, nil
	}
	if its.PID <= 0 || w.PID <= 0 {
		return false, errNoRoster
	}
	// A daemon that crashed, or a Mac that did, leaves its list.
	for _, pid := range []int{its.PID, w.PID} {
		if runs, err := a.runsClaude(ctx, pid); runs || err != nil {
			return runs, err
		}
	}
	return false, nil
}

// runsClaude says whether a process is there, and is Claude Code. Its number may be
// another program's by now.
func (a *App) runsClaude(ctx context.Context, pid int) (bool, error) {
	if pid <= 0 {
		return false, nil
	}
	out, err := a.run(ctx, "", "ps", "-o", "comm=", "-p", strconv.Itoa(pid))
	var ended interface{ ExitCode() int }
	switch {
	case ctx.Err() != nil:
		return false, ctx.Err()
	case errors.As(err, &ended) && ended.ExitCode() == 1 && strings.TrimSpace(out) == "":
		return false, nil // ps ran, and found no such process
	case err != nil:
		return false, errors.New("which processes run can't be read")
	}
	return strings.Contains(out, "claude"), nil
}

var printed = regexp.MustCompile(`backgrounded · ([0-9a-f]{8})\b`)

// background runs `claude --bg` and gives the short id it prints.
func (a *App) background(ctx context.Context, dir string, args ...string) (string, error) {
	out, err := a.run(ctx, dir, "claude", append([]string{"--bg"}, args...)...)
	if m := printed.FindStringSubmatch(out); m != nil {
		return m[1], nil
	}
	if strings.Contains(out, "not trusted") {
		if inWatchFolder := strings.HasPrefix(dir, a.home+string(filepath.Separator)); inWatchFolder {
			dir = a.home
		}
		if rest, ok := strings.CutPrefix(dir, a.user+string(filepath.Separator)); ok {
			dir = filepath.Join("~", rest)
		}
		return "", untrusted(dir)
	}
	if err != nil {
		if ctx.Err() != nil {
			return "", ctx.Err()
		}
		return "", errors.New("the claude command couldn't start a session")
	}
	return "", errNoID
}

var errNoID = errors.New("the claude command didn't say which session it started")

// untrusted is a folder Claude Code hasn't been told to trust. Only the person can.
type untrusted string

func (u untrusted) Error() string {
	return "Claude Code doesn't trust the folder " + string(u) + " yet: run claude in it once and accept"
}
