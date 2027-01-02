package antigravityapp

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

const (
	repo = "ana-example/gadget"
	link = "https://github.com/ana-example/gadget/pull/12"
)

var (
	bg   = context.Background()
	ours = eventwatch.PullRequest{Repository: repo, Number: 12, Link: link, Branch: "fix/one", Inside: true}
)

// id is a made-up id in the form Antigravity's have.
func id(n int) string { return fmt.Sprintf("%08d-0000-4000-8000-000000000000", n) }

func job(n int) eventwatch.Job {
	return eventwatch.Job{ID: fmt.Sprintf("%016x", n), App: "antigravity", Name: "gadget: Tests failed on main", Prompt: "Look at " + link + ".\n\n--odd \"quotes\" $(and) `more`", Repository: repo}
}

// mac stands in for one Mac. Its folders and git are real. Antigravity, its helper's
// command and everything that leaves the Mac are not.
type mac struct {
	*testing.T
	*App
	user string
	mu   sync.Mutex
	open bool     // the app
	ran  []string // each program but git, with its arguments
	// What Antigravity's own command was given, and what it answers: all fine, unless
	// says has something for the command.
	asked []call
	says  map[string]func() (string, error)
}

type call struct {
	project string
	args    []string
}

func newMac(t *testing.T) *mac {
	t.Helper()
	if runtime.GOOS == "windows" {
		t.Skip("Antigravity's half only works on a Mac, and its files hold a Mac's paths")
	}
	user := t.TempDir()
	env := hookrt.Env{Getenv: func(k string) string { return map[string]string{"HOME": user}[k] }}
	m := &mac{T: t, App: New(env, filepath.Join(user, ".agentm", "watch")), user: user, open: true, says: map[string]func() (string, error){}}
	m.isMac, m.tick, m.run = true, 5*time.Millisecond, m.program
	m.apps = []string{filepath.Join(user, "Antigravity.app")}
	m.put(filepath.Join(user, "Antigravity.app", "x"), "")
	return m
}

func (m *mac) put(path, text string) {
	m.Helper()
	if err := errors.Join(os.MkdirAll(filepath.Dir(path), 0o755), os.WriteFile(path, []byte(text), 0o644)); err != nil {
		m.Fatal(err)
	}
}

func git(t *testing.T, dir string, args ...string) string {
	t.Helper()
	cmd := exec.Command("git", append([]string{"-C", dir, "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"}, args...)...)
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("git %q: %v\n%s", args, err, out)
	}
	return strings.TrimSpace(string(out))
}

// clones puts a repository in a folder.
func (m *mac) clones(dir, name string) string {
	m.Helper()
	m.put(filepath.Join(dir, "README.md"), "Hello.\n")
	git(m.T, dir, "init", "--quiet", "--initial-branch=main")
	git(m.T, dir, "add", ".")
	git(m.T, dir, "commit", "--quiet", "-m", "One")
	git(m.T, dir, "remote", "add", "origin", "https://github.com/"+name+".git")
	git(m.T, dir, "update-ref", "refs/remotes/origin/main", "HEAD")
	git(m.T, dir, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
	return dir
}

func (m *mac) program(ctx context.Context, program string, args ...string) (string, error) {
	if program == "git" {
		if slices.Contains(args, "fetch") || slices.Contains(args, "set-head") {
			return "", errors.New("offline")
		}
		return run(ctx, program, args...)
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	m.ran = append(m.ran, program+" "+strings.Join(args, " "))
	switch program {
	case "ps":
		if m.open {
			return "/sbin/launchd\n/Applications/Antigravity.app/Contents/MacOS/Antigravity\n", nil
		}
		return "/sbin/launchd\n/Applications/Antigravity.app/Contents/Resources/bin/language_server\n", nil
	case "gh":
		m.clones(args[3], args[2])
	}
	return "", nil
}

func (m *mac) count(program string) (n int) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, r := range m.ran {
		if strings.HasPrefix(r, program+" ") {
			n++
		}
	}
	return n
}

// agentapi is Antigravity's own command.
func (m *mac) agentapi(_ context.Context, project string, args ...string) (string, error) {
	m.mu.Lock()
	m.asked = append(m.asked, call{project, args})
	say, n := m.says[args[0]], len(m.asked)
	m.mu.Unlock()
	if say != nil {
		return say()
	}
	if args[0] == "new-conversation" {
		return fmt.Sprintf(`{"response":{"newConversation":{"prompt":"x","conversationId":%q}}}`, id(7000+n)), nil
	}
	return `{"response":{}}`, nil
}

func (m *mac) helper() helper {
	return helper{home: m.home, api: m.agentapi, tick: time.Millisecond}
}

// helps runs the helper until the test ends, or until stop.
func (m *mac) helps() (stop func()) {
	m.Helper()
	ctx, cancel := context.WithCancel(bg)
	ended := make(chan error, 1)
	go func() { ended <- m.helper().work(ctx, func() bool { return false }) }()
	for !m.beats() {
		time.Sleep(time.Millisecond)
	}
	var once sync.Once
	stop = func() {
		once.Do(func() {
			cancel()
			if err := <-ended; err != nil {
				m.Error(err)
			}
		})
	}
	m.Cleanup(stop)
	return stop
}

// made is a project of Antigravity's own.
func (m *mac) made(n int, more string, dirs ...string) string {
	var all []resource
	for _, d := range dirs {
		all = append(all, resource{Folder: "file://" + strings.ReplaceAll(d, " ", "%20")})
	}
	raw, _ := json.Marshal(all)
	m.put(filepath.Join(m.gemini, "config", "projects", id(n)+".json"), fmt.Sprintf(`{"id":%q,"name":"x"%s,"projectResources":{"resources":%s}}`, id(n), more, raw))
	return id(n)
}

// trusts is what Claude Code was told.
func (m *mac) trusts(dirs ...string) {
	all := map[string]any{}
	for _, d := range dirs {
		all[d] = map[string]bool{"hasTrustDialogAccepted": true}
	}
	raw, _ := json.Marshal(map[string]any{"projects": all})
	m.put(m.trusted, string(raw))
}

func (m *mac) projectFiles() []string {
	all, _ := filepath.Glob(filepath.Join(m.gemini, "config", "projects", "*.json"))
	return all
}

func isUnsure(err error) bool {
	var u eventwatch.Unsure
	return errors.As(err, &u)
}
