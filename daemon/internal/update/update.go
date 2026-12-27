// Package update installs, updates and rolls back AgentM's release package. It is
// what `agentmd update` runs, and agentm-update in ~/.local/bin is that command.
//
// A release is unpacked to ~/.local/share/agentm/releases/X and `current` points
// at one of them; the last three are kept. One on disk is never changed: other
// files of a version already there go beside it, at X-<checksum>. The binaries are
// copied into ~/.local/bin, so a rollback takes them back with it.
//
// Nothing is switched until the release has been checked: its checksums match, it
// unpacks, and its health check passes. Until then an error is returned and
// `current` is as it was. Once `current` has moved, what does not finish is a
// problem to name, and the next run does it again.
package update

import (
	"cmp"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/settings"
)

// Asked is what the command line asks for: the latest release when it is empty.
type Asked struct {
	Version      string // a plain X.Y.Z
	Rollback     bool
	From         string // a downloaded package, its checksums and the daemon's archive beside it
	MemoryFolder string // where the memory is kept, when nothing has set it yet
}

// Version is a release's number, as --version takes it.
var Version = regexp.MustCompile(`^\d+\.\d+\.\d+$`)

var releaseFolder = regexp.MustCompile(`^\d+\.\d+\.\d+(-[0-9a-f]{8}(-\d+)?)?$`)

const keep = 3

var binaries = []string{"agentmd", "agentmdream"}

// newer are binaries that some release here may lack: it is older than they are, or
// an updater that did not know them unpacked it. Neither is a release to refuse. Each
// is what the job of its name runs (templates/jobs), which is how a release says it
// has one.
var newer = []string{"agentmwatch"}

type updater struct {
	env      hookrt.Env
	home     string
	out      io.Writer
	problems []string
}

// Run does it. The problems are what did not finish after the switch; an error is
// a stop before it.
func Run(asked Asked, env hookrt.Env, out io.Writer) (problems []string, err error) {
	u, free, err := begin(env, out, "and a release is installed for the whole machine; unset it, or try one in a scratch HOME")
	if err != nil {
		return nil, err
	}
	defer free()
	if now := pointedAt(u.current()); now != "" {
		if err := u.recordPrevious(now); err != nil {
			return nil, fmt.Errorf("an earlier run could not record the release to roll back to, and it still cannot be: %w", err)
		}
	}
	name, err := u.choose(asked)
	if err == nil {
		err = u.activate(name, asked.MemoryFolder)
	}
	return u.problems, err
}

// begin takes the lock, which free gives back.
func begin(env hookrt.Env, out io.Writer, prefixed string) (u *updater, free func(), err error) {
	u = &updater{env: env, home: env.Home(), out: out}
	if u.home == "" {
		return nil, nil, errors.New("HOME is not set")
	}
	if env.Get("AGENTM_INSTALL_PREFIX") != "" {
		return nil, nil, errors.New("AGENTM_INSTALL_PREFIX is set, " + prefixed)
	}
	if _, err := hostTarget(); err != nil {
		return nil, nil, err
	}
	free, err = u.lock()
	return u, free, err
}

// choose is the folder in releases/ to switch to, checked and healthy.
func (u *updater) choose(asked Asked) (string, error) {
	if asked.Rollback {
		back := pointedAt(u.previous())
		if back == "" || back == pointedAt(u.current()) || !hookrt.IsDir(filepath.Join(u.releases(), back)) {
			return "", errors.New("there is no earlier release to go back to")
		}
		return back, u.health(filepath.Join(u.releases(), back), versionIn(back))
	}
	if asked.Version != "" && asked.From == "" {
		if kept := u.keptRelease(asked.Version); kept != "" {
			return kept, nil
		}
	}
	tmp, err := os.MkdirTemp(u.share(), ".download-*")
	if err != nil {
		return "", err
	}
	defer os.RemoveAll(tmp)
	got, err := u.obtain(asked.Version, asked.From, tmp)
	if err != nil {
		return "", err
	}
	return u.stage(got)
}

// keptRelease is a healthy copy of a version already here: the one in use, else
// the newest.
func (u *updater) keptRelease(version string) string {
	current := pointedAt(u.current())
	found := slices.DeleteFunc(u.kept(), func(f folder) bool { return versionIn(f.name) != version })
	slices.SortStableFunc(found, func(a, b folder) int {
		if (a.name == current) != (b.name == current) {
			return cmp.Compare(btoi(b.name == current), btoi(a.name == current))
		}
		return b.at.Compare(a.at)
	})
	for _, f := range found {
		path := filepath.Join(u.releases(), f.name)
		err := u.health(path, version)
		if err == nil {
			for _, name := range newer {
				if hookrt.Exists(filepath.Join(path, "templates", "jobs", name+".yaml")) && !hookrt.Exists(filepath.Join(path, "bin", name)) {
					err = fmt.Errorf("an older updater left bin/%s out of it", name)
				}
			}
		}
		if err == nil {
			return f.name
		}
		u.say("%s: %v", path, err)
	}
	return ""
}

func btoi(b bool) int {
	if b {
		return 1
	}
	return 0
}

func (u *updater) say(format string, a ...any) {
	fmt.Fprintf(u.out, "agentm-update: "+format+"\n", a...)
}

func (u *updater) problem(format string, a ...any) {
	u.problems = append(u.problems, fmt.Sprintf(format, a...))
}

// ── where things are ─────────────────────────────────────────────────────────

func (u *updater) share() string    { return filepath.Join(u.home, ".local", "share", "agentm") }
func (u *updater) releases() string { return filepath.Join(u.share(), "releases") }
func (u *updater) current() string  { return filepath.Join(u.share(), "current") }
func (u *updater) previous() string { return filepath.Join(u.share(), "previous") }
func (u *updater) bin() string      { return filepath.Join(u.home, ".local", "bin") }

func (u *updater) settings() settings.File { return settings.In(u.env, "") }

// runnerHome is runner/state.py's runner_home.
func (u *updater) runnerHome() string {
	if set := u.env.Get("AGENTM_RUNNER_HOME"); set != "" {
		return hookrt.CleanPath(u.env, set)
	}
	return filepath.Join(u.home, ".agentm", "runner")
}

// jobsOn says whether this machine runs background jobs, which are Python: one is
// there, or something is set to start them.
func (u *updater) jobsOn() bool {
	jobs, _ := os.ReadDir(filepath.Join(u.runnerHome(), "jobs"))
	return slices.ContainsFunc(jobs, func(e os.DirEntry) bool {
		return slices.Contains([]string{".yaml", ".yml"}, filepath.Ext(e.Name()))
	}) || hookrt.Exists(u.plist(runnerLabel)) || hookrt.Exists(u.unit(runnerTimer))
}

// versionIn is the version of a folder in releases/.
func versionIn(name string) string {
	version, _, _ := strings.Cut(name, "-")
	return version
}

// pointedAt is the folder in releases/ a link names, or "".
func pointedAt(link string) string {
	to, err := os.Readlink(link)
	if err != nil {
		return ""
	}
	return filepath.Base(to)
}
