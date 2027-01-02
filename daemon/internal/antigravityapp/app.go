// Package antigravityapp starts, finds and wakes Antigravity sessions on this Mac for
// the event watcher (eventwatch.App).
//
// Only a program that the Antigravity app itself started can reach its sessions. So
// this is two halves. The watcher's half (App) works out what a job needs and leaves
// an order for it in a file. The other (Help) is the helper the app shows as AgentM
// Watch: it takes each order once, and runs Antigravity's own commands for it.
package antigravityapp

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"slices"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/handoff"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// App is Antigravity, as the watcher sees it. In the watcher's folder it keeps
// fate/<job> (see handoff.Fates), and in the folder antigravity there:
//
//	alive             the helper writes it every few seconds while it runs, and leaves it
//	orders/<job>.json what the helper is to do
//	sessions/<job>.json the session that got a job, which the helper writes
//	copies/<owner>_<name>/ a copy of a repository that has none on this Mac
//	refused           a new session was opened, and Antigravity wouldn't give it its job
//	told              a notification was shown since the helper last ran
type App struct {
	home    string // the watcher's folder
	gemini  string // Antigravity's folder
	trusted string // the file Claude Code keeps the folders it trusts in
	apps    []string

	// What a test puts something else in for.
	isMac bool
	run   func(ctx context.Context, program string, args ...string) (string, error)
	tick  time.Duration // between two looks at something that is on its way

	waiting []string // the jobs of this check that the helper wasn't there for
	closed  bool     // because the app is closed
	away    error    // why it isn't there: a check waits for it once, not for each job
	stuck   error    // it is there and takes nothing
}

var _ eventwatch.App = (*App)(nil)
var _ eventwatch.Unlimited = (*App)(nil)
var _ eventwatch.Optional = (*App)(nil)

// New is Antigravity on this machine, for the watcher whose folder is home.
func New(env hookrt.Env, home string) *App {
	user := env.Home()
	a := &App{home: home, gemini: filepath.Join(user, ".gemini"), trusted: filepath.Join(user, ".claude.json"), isMac: runtime.GOOS == "darwin", run: run, tick: time.Second}
	if set := env.Get("CLAUDE_CONFIG_DIR"); set != "" {
		a.trusted = filepath.Join(hookrt.CleanPath(env, set), ".claude.json")
	}
	a.apps = []string{"/Applications/Antigravity.app", filepath.Join(user, "Applications", "Antigravity.app")}
	return a
}

func own(home string, parts ...string) string {
	return filepath.Join(append([]string{home, "antigravity"}, parts...)...)
}

func fates(home string) handoff.Fates { return handoff.Fates(filepath.Join(home, "fate")) }

// run is the one way the watcher's half starts a program, and program is one of four.
// Every argument is passed as it is: no shell reads them.
func run(ctx context.Context, program string, args ...string) (string, error) {
	path := map[string]string{"ps": "/bin/ps", "osascript": "/usr/bin/osascript"}[program]
	if path == "" {
		var err error
		if path, err = exec.LookPath(program); err != nil { // the background runner's PATH is short
			home, _ := os.UserHomeDir()
			places := []string{filepath.Join(home, ".local", "bin"), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"}
			i := slices.IndexFunc(places, func(dir string) bool { return hookrt.Exists(filepath.Join(dir, program)) })
			if i < 0 {
				return "", fmt.Errorf("the %s command isn't installed", program)
			}
			path = filepath.Join(places[i], program)
		}
	}
	cmd := exec.CommandContext(ctx, path, args...)
	var out bytes.Buffer
	cmd.Stdout = &out
	// Nobody is there to answer a question, and git looks for its helpers on PATH too.
	// What git-lfs keeps elsewhere stays there: a repository can name any server for it.
	cmd.Env = append(os.Environ(), "GIT_TERMINAL_PROMPT=0", "GIT_LFS_SKIP_SMUDGE=1", "PATH="+strings.TrimPrefix(os.Getenv("PATH")+":/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin", ":"))
	cmd.WaitDelay = 5 * time.Second
	err := cmd.Run()
	return out.String(), err
}

// uuid is the form of the ids Antigravity gives sessions and projects.
var uuid = regexp.MustCompile(`^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$`)

var (
	errClosed = errors.New("the Antigravity app isn't open")
	errOff    = errors.New("AgentM Watch is off in Antigravity")
)

// beats says whether the helper ran a moment ago.
func (a *App) beats() bool {
	i, err := os.Stat(own(a.home, "alive"))
	return err == nil && time.Since(i.ModTime()).Abs() < 20*time.Second
}

func (a *App) installed() bool { return a.beats() || slices.ContainsFunc(a.apps, hookrt.IsDir) }

// ready says why no session can be started or woken now, if none can.
func (a *App) ready(ctx context.Context, job eventwatch.Job) error {
	if !a.isMac {
		return errors.New("Antigravity sessions can only be started on a Mac")
	}
	if !a.installed() {
		return errors.New("Antigravity isn't installed")
	}
	err := a.reach(ctx)
	if errors.Is(err, errClosed) || errors.Is(err, errOff) {
		a.waiting, a.closed = append(a.waiting, job.Name), errors.Is(err, errClosed)
	}
	return err
}

// reach says why the helper isn't there, if it isn't.
func (a *App) reach(ctx context.Context) error {
	if a.stuck != nil {
		return a.stuck
	}
	open := false
	for i := 0; !a.beats(); i++ { // a Mac that just woke up has an old file for a moment
		if a.away != nil {
			return a.away
		}
		if i == 0 {
			var err error
			if open, err = a.isOpen(ctx); err != nil {
				return err
			}
		}
		if !open || i == 12 {
			if a.away = errOff; !open {
				a.away = errClosed
			}
			return a.away
		}
		if err := a.pause(ctx); err != nil {
			return err
		}
	}
	_ = os.Remove(own(a.home, "told"))
	return nil
}

// InUse says whether the person has switched the helper on (eventwatch.Optional). With
// the app closed, it is known from the helper's having run, unless the app's own
// settings say that it was switched off since.
func (a *App) InUse(ctx context.Context) bool {
	if !a.isMac || !a.installed() {
		return false
	}
	err := a.reach(ctx)
	return err == nil || !errors.Is(err, errOff) && hookrt.Exists(own(a.home, "alive")) && !a.isSwitchedOff()
}

// isSwitchedOff says whether the app's settings have the helper as off. Settings that
// can't be read, or don't have it, say nothing.
func (a *App) isSwitchedOff() bool {
	raw, err := hookrt.ReadSmall(filepath.Join(a.gemini, "config", "config.json"))
	var settings struct {
		Sidecars map[string]struct {
			Enabled bool `json:"enabled"`
		} `json:"sidecars"`
	}
	if err != nil || json.Unmarshal(raw, &settings) != nil {
		return false
	}
	helper, is := settings.Sidecars["agentm-watch"]
	return is && !helper.Enabled
}

func (a *App) isOpen(ctx context.Context) (bool, error) {
	out, err := a.run(ctx, "ps", "-axo", "comm=")
	if err != nil {
		return false, errors.New("the list of open apps can't be read")
	}
	for line := range strings.Lines(out) {
		if strings.HasSuffix(strings.TrimSpace(line), "/Antigravity.app/Contents/MacOS/Antigravity") {
			return true, nil
		}
	}
	return false, nil
}

func (a *App) pause(ctx context.Context) error {
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-time.After(a.tick):
		return nil
	}
}

// Tell shows one notification when jobs of this check wait for the helper, and no
// other until the helper has run again.
func (a *App) Tell(ctx context.Context) error {
	told := own(a.home, "told")
	if len(a.waiting) == 0 || hookrt.Exists(told) {
		return nil
	}
	text := a.waiting[0]
	if more := len(a.waiting) - 1; more > 0 {
		text = fmt.Sprintf("%s, and %d more", text, more)
	}
	title := "Switch on AgentM Watch in Antigravity"
	if a.closed {
		title = "Open Antigravity to start this"
	}
	ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 10*time.Second) // also when the check's time is over
	defer cancel()
	// The text is handed to the script as an argument, and is never part of it.
	_, err := a.run(ctx, "osascript", "-e", "on run argv", "-e",
		"display notification (item 1 of argv) with title (item 2 of argv)", "-e", "end run",
		"Waiting: "+text, title)
	if err != nil {
		return errors.New("the notification about Antigravity couldn't be shown")
	}
	if err := os.MkdirAll(filepath.Dir(told), 0o700); err != nil {
		return err
	}
	return hookrt.ReplacePrivateFile(told, "")
}

// CannotLimit says why no session here can be held to reading (eventwatch.Unlimited).
// Antigravity documents no such mode, and lets a change through if the hook that
// should stop it breaks.
func (a *App) CannotLimit() string { return "Antigravity can't hold a session to reading" }

// Start opens a session in the repository's folder. Its first message asks for
// nothing and names the copy to work in. The job's own prompt follows, unchanged.
func (a *App) Start(ctx context.Context, job eventwatch.Job) error {
	if job.ReadOnly {
		return errors.New(a.CannotLimit())
	}
	if !handoff.IsRepository(job.Repository) {
		return errors.New("its repository has an odd name")
	}
	if err := a.ready(ctx, job); err != nil {
		return err
	}
	refused := own(a.home, "refused")
	if i, err := os.Stat(refused); err == nil && time.Since(i.ModTime()).Abs() < 6*time.Hour {
		return errors.New(noJob)
	}
	dir, err := a.folder(ctx, job.Repository)
	if err != nil {
		return err
	}
	_, name, _ := strings.Cut(job.Repository, "/")
	project, err := a.project(dir, name)
	if err != nil {
		return err
	}
	tree, err := a.tree(ctx, dir, job.ID)
	if err != nil {
		return err
	}
	o := about(job)
	o.Project, o.Title = project, job.Name
	o.Opening = "Your own copy of " + job.Repository + " is the folder " + tree + ", a git worktree on a branch of its own. Work only in there. Answer only: ready."
	err = a.give(ctx, job.ID, o)
	if err == nil {
		_ = os.Remove(refused)
	} else if err.Error() == noJob {
		_ = hookrt.ReplacePrivateFile(refused, "")
	}
	var unsure eventwatch.Unsure
	if err != nil && !errors.As(err, &unsure) {
		// A session may be in it, unless it is known that none got the job.
		if fate, err := fates(a.home).Of(job.ID); err == nil && fate != handoff.Sending && fate != handoff.WentOut {
			a.fell(ctx, dir, job.ID)
		}
	}
	return err
}

// Wake leaves a session what it is told as the person's own next message. One that is
// busy gets it when it is done.
func (a *App) Wake(ctx context.Context, s eventwatch.Session, job eventwatch.Job) error {
	if !uuid.MatchString(s.ID) {
		return errors.New("its session has an odd id")
	}
	if !a.has(s.ID) {
		return errors.New("its session is gone")
	}
	if err := a.ready(ctx, job); err != nil {
		return err
	}
	o := about(job)
	o.Session = s.ID
	return a.give(ctx, job.ID, o)
}

// Took answers no only after it has claimed the job as dropped.
func (a *App) Took(_ context.Context, job string) (bool, error) {
	return fates(a.home).Took(job)
}

// Tidy clears the orders that a check which was cut off left. None is being handed
// over now: one check runs at a time, and it has asked Took first.
func (a *App) Tidy(context.Context) error {
	if a.beats() {
		_ = os.Remove(own(a.home, "told"))
	}
	handoff.Forget(own(a.home, "sessions"))
	left, _ := filepath.Glob(own(a.home, "orders", "*.json"))
	for _, path := range left {
		if _, err := fates(a.home).Claim(strings.TrimSuffix(filepath.Base(path), ".json"), handoff.Dropped); err != nil {
			return err
		}
		_ = os.Remove(path)
	}
	return nil
}
