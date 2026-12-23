//go:build !windows

package planhook

import (
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/vaultlock"
)

// slowGit makes the machine's plans depend on a git that takes 20 seconds, as a
// read of a synced folder that has stalled would. It returns a file with a line
// for each time git ran.
func (m *machine) slowGit(t *testing.T) string {
	t.Helper()
	ran := filepath.Join(m.root, "ran")
	git := m.put(t, "bin/git", "#!/bin/sh\necho x >> '"+ran+"'\nexec sleep 20\n")
	if err := os.Chmod(git, 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", filepath.Dir(git)+":"+os.Getenv("PATH"))
	m.put(t, "a project/.harness/project.json", "{}")
	m.put(t, "a project/.git/HEAD", "")
	return ran
}

func under(t *testing.T, limit time.Duration, f func()) {
	t.Helper()
	began := time.Now()
	f()
	if took := time.Since(began); took > limit {
		t.Errorf("took %s", took)
	}
}

func TestAStalledFolderHoldsNoSession(t *testing.T) {
	m := newMachine(t)
	ran := m.slowGit(t)
	under(t, 5*time.Second, func() {
		out, errs := m.run(t, ContextHook(300*time.Millisecond), map[string]any{})
		if out != "" || !strings.Contains(errs, "skipped") {
			t.Errorf("stdout %q, stderr %q", out, errs)
		}
	})
	if hookrt.Exists(ran) && read(t, ran) != "x\n" {
		t.Error("the wait was made twice")
	}
	under(t, 5*time.Second, func() {
		if out, _ := m.run(t, ReanchorHook(300*time.Millisecond), map[string]any{}); out != "" {
			t.Errorf("stdout %q", out)
		}
	})
}

func TestAStalledFolderDoesNotHoldTheBrief(t *testing.T) {
	m := newMachine(t)
	m.slowGit(t)
	m.put(t, "vault/standards/huge.md", strings.Repeat("x ", tierCeiling*4))
	under(t, 5*time.Second, func() {
		out, errs := m.run(t, BriefHook(time.Second), map[string]any{})
		if !strings.HasPrefix(out, "[agentm] always-load tier is ") || strings.Count(out, "\n") != 1 || !strings.Contains(errs, "skipped") {
			t.Errorf("stdout %q, stderr %q", out, errs)
		}
	})
}

func TestAMarkerThatTakesTooLongIsGivenUp(t *testing.T) {
	m := newMachine(t)
	dir, err := vaultlock.Dir(m.vars["XDG_CACHE_HOME"], m.vars["HOME"], filepath.Join(m.root, "vault"))
	if err != nil {
		t.Fatal(err)
	}
	lock, err := vaultlock.Acquire(dir, vaultlock.VaultStale, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	under(t, 3*time.Second, func() {
		if _, errs := m.run(t, MarkerHook(200*time.Millisecond), map[string]any{}); !strings.Contains(errs, "not written") {
			t.Errorf("stderr %q", errs)
		}
	})
	lock.Release()
	time.Sleep(500 * time.Millisecond) // longer than a waiting taker looks away
	if got := read(t, m.log); got != "started\n" {
		t.Errorf("a marker said to be given up was written: %q", got)
	}
}

// Whatever the moment the time runs out, what the hook says is what happened.
func TestAMarkerIsWrittenOrSaidToBeLost(t *testing.T) {
	m := newMachine(t)
	var lost, written int
	end := time.Now().Add(20 * time.Second)
	for i := 0; written < 100 && time.Now().Before(end); i++ { // from no time at all to enough
		if err := os.WriteFile(m.log, []byte("started\n"), 0o644); err != nil {
			t.Fatal(err)
		}
		_, errs := m.run(t, MarkerHook(time.Duration(i)*20*time.Microsecond), map[string]any{})
		time.Sleep(5 * time.Millisecond) // what was given up on may still be going
		switch got := read(t, m.log); {
		case errs == "" && strings.Contains(got, "## compaction event"):
			written++
		case errs != "" && got == "started\n":
			lost++
		default:
			t.Fatalf("stderr %q, log %q", errs, got)
		}
	}
	if written == 0 || lost == 0 {
		t.Errorf("%d written and %d lost: the moment between was never met", written, lost)
	}
}

// A registered brief prints the plans itself, so none are looked for here.
func TestARegisteredBriefMeansNoLookup(t *testing.T) {
	m := newMachine(t)
	ran := m.slowGit(t)
	m.put(t, "home/.claude/settings.json", `{"command": "x/project-brief-session-start.sh"}`)
	if _, errs := m.run(t, ContextHook(time.Second), map[string]any{}); !strings.Contains(errs, "plan block left to") {
		t.Errorf("stderr %q", errs)
	}
	if hookrt.Exists(ran) {
		t.Error("the plans were looked for")
	}
}

// A repository is whatever was cloned: a pipe where a file should be never
// answers, and must not hold a session.
func TestAFileThatIsNoFileHoldsNoSession(t *testing.T) {
	for _, rel := range []string{"a project/.harness/project.json", "a project/.harness/.project-mode",
		"a project/.harness/active-plan", "a project/.claude/settings.json", "home/.claude/settings.json",
		"vault/projects/demo/tasks/001-cut/plan.md", "vault/projects/demo/tasks/001-cut/tracker.md",
		"vault/projects/demo/tasks/001-cut/progress.md"} {
		t.Run(rel, func(t *testing.T) {
			m := newMachine(t)
			path := filepath.Join(m.root, filepath.FromSlash(rel))
			if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
				t.Fatal(err)
			}
			if err := os.Remove(path); err != nil && !os.IsNotExist(err) {
				t.Fatal(err)
			}
			if err := syscall.Mkfifo(path, 0o600); err != nil {
				t.Fatal(err)
			}
			under(t, 5*time.Second, func() {
				for _, h := range []hookrt.Hook{ContextHook(10 * time.Second), MarkerHook(10 * time.Second), ReanchorHook(10 * time.Second)} {
					m.run(t, h, map[string]any{})
				}
			})
		})
	}
}

// A cloned repository's log may be a link to any file of the user's.
func TestALinkedLogIsLeftAlone(t *testing.T) {
	m := newMachine(t)
	m.put(t, "home/.claude/.agentm-config.json", `{"storage.backend": "device-local"}`)
	private := m.put(t, "home/private", "a secret\n")
	m.put(t, "a project/.harness/PLAN-001-cut.md", "# plan\n")
	log := filepath.Join(m.proj, ".harness", "progress-001-cut.md")
	if err := os.Symlink(private, log); err != nil {
		t.Fatal(err)
	}
	if _, errs := m.run(t, MarkerHook(unhurried), map[string]any{}); !strings.Contains(errs, "it is a link") {
		t.Errorf("stderr %q", errs)
	}
	if st, err := os.Lstat(log); err != nil || st.Mode()&os.ModeSymlink == 0 {
		t.Errorf("the link was replaced: %v, %v", st, err)
	}
	if got := read(t, private); got != "a secret\n" {
		t.Errorf("the file it names was changed: %q", got)
	}
}
