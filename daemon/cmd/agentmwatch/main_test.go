package main

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/antigravityapp"
	"github.com/alexherrero/agentm/daemon/internal/claudeapp"
	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// This test binary stands in for gh when it is copied under that name: one
// repository, with one workflow that failed. FAKE_GH is the folder it counts its
// calls in; a file called offline there takes GitHub away.
func TestMain(m *testing.M) {
	dir := os.Getenv("FAKE_GH")
	if dir == "" {
		shipped = open
		open = func(_ string, _ hookrt.Env, home string) desk {
			return recorded{eventwatch.Recorder{Path: filepath.Join(home, "jobs.jsonl")}}
		}
		os.Exit(m.Run())
	}
	in, _ := io.ReadAll(os.Stdin)
	f, _ := os.OpenFile(filepath.Join(dir, "calls"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o600)
	_, _ = f.WriteString("call\n")
	_ = f.Close()
	if _, err := os.Stat(filepath.Join(dir, "offline")); err == nil {
		_, _ = os.Stderr.WriteString("error connecting to api.github.com\n")
		os.Exit(1)
	}
	asked := string(in) + strings.Join(os.Args[1:], " ")
	switch {
	case strings.Contains(asked, "{viewer{"):
		_, _ = os.Stdout.WriteString(`{"data":{"viewer":{"login":"ana-example","repositories":{"pageInfo":{"hasNextPage":false},"nodes":[{"nameWithOwner":"ana-example/gadget","owner":{"login":"ana-example"},"defaultBranchRef":{"name":"main"}}]}}}}`)
	case strings.Contains(asked, "/actions/workflows"):
		_, _ = os.Stdout.WriteString(`{"workflows":[{"id":1,"name":"Tests","state":"active"}]}`)
	case strings.Contains(asked, "/actions/runs"):
		_, _ = os.Stdout.WriteString(`{"workflow_runs":[{"id":9,"workflow_id":1,"run_number":3,"event":"push","conclusion":"failure","html_url":"https://github.com/ana-example/gadget/actions/runs/9","created_at":"2026-03-01T10:00:00Z","head_repository":{"full_name":"ana-example/gadget"}}]}`)
	default:
		_, _ = os.Stderr.WriteString("nobody expected: " + asked + "\n")
		os.Exit(1)
	}
	os.Exit(0)
}

// recorded writes jobs down, so that no test starts a real session.
type recorded struct{ eventwatch.Recorder }

func (recorded) Tell(context.Context) error {
	told++
	return nil
}

var (
	told    int // how often anyone was asked to tell
	shipped func(string, hookrt.Env, string) desk
)

const aList = `format: 1
name: made-up
apps: {github: claude}
prompts: {go: "Look at {link}."}
events:
  - {name: red, kind: github, find: failed-workflows, start: {prompt: go, name: "{name} failed in {repository}", read_only: true}}
`

// machine is a home folder with a list installed in it, and gh in front of PATH.
type machine struct {
	t    *testing.T
	home string
	gh   string
}

func newMachine(t *testing.T, list string) machine {
	t.Helper()
	m := machine{t, t.TempDir(), t.TempDir()}
	self, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(self)
	if err != nil {
		t.Fatal(err)
	}
	name := "gh"
	if runtime.GOOS == "windows" {
		name += ".exe"
	}
	m.put(filepath.Join(m.gh, name), string(raw), 0o755)
	t.Setenv("PATH", m.gh)
	t.Setenv("FAKE_GH", m.gh)
	if list != "" {
		m.put(filepath.Join(m.home, "plugin", "watch.yaml"), list, 0o644)
		at, _ := json.Marshal(filepath.Join(m.home, "plugin"))
		m.put(filepath.Join(m.home, ".claude", "plugins", "installed_plugins.json"), `{"plugins":{"p@shop":[{"scope":"user","installPath":`+string(at)+`}]}}`, 0o644)
		m.put(filepath.Join(m.home, ".claude", "settings.json"), `{"enabledPlugins":{"p@shop":true}}`, 0o644)
	}
	return m
}

func (m machine) put(path, text string, mode os.FileMode) {
	m.t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		m.t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(text), mode); err != nil {
		m.t.Fatal(err)
	}
}

func (m machine) run(args ...string) (code int, out, errs string) {
	var o, e bytes.Buffer
	env := hookrt.Env{Getenv: func(k string) string {
		if k == "HOME" || k == "USERPROFILE" {
			return m.home
		}
		return ""
	}, Clock: func() time.Time { return time.Date(2026, 3, 10, 18, 0, 0, 0, time.UTC) }}
	code = run(args, env, &o, &e)
	return code, o.String(), e.String()
}

func (m machine) calls() int {
	raw, _ := os.ReadFile(filepath.Join(m.gh, "calls"))
	return strings.Count(string(raw), "\n")
}

func (m machine) jobs() (all []eventwatch.Job) {
	m.t.Helper()
	raw, _ := os.ReadFile(filepath.Join(m.home, ".agentm", "watch", "jobs.jsonl"))
	for line := range strings.Lines(string(raw)) {
		var j eventwatch.Job
		if err := json.Unmarshal([]byte(line), &j); err != nil {
			m.t.Fatal(err)
		}
		all = append(all, j)
	}
	return all
}

func TestCheckWithNoList(t *testing.T) {
	m := newMachine(t, "")
	code, out, errs := m.run("check")
	if code != 0 || m.calls() != 0 || out != "No list of events is installed, so there was nothing to check.\n" || errs != "" {
		t.Errorf("exit %d, %d calls, said %q, %q", code, m.calls(), out, errs)
	}
}

func TestTheStatusBeforeAnyCheck(t *testing.T) {
	m := newMachine(t, "")
	if code, out, errs := m.run("status"); code != 0 || out == "" || errs != "" {
		t.Errorf("exit %d, said %q, %q", code, out, errs)
	}
	var s eventwatch.Status
	code, out, errs := m.run("status", "-json")
	if err := json.Unmarshal([]byte(out), &s); code != 0 || err != nil || errs != "" || !s.LastCheck.IsZero() {
		t.Errorf("exit %d, said %q, %q (%v)", code, out, errs, err)
	}
	if _, err := os.Stat(filepath.Join(m.home, ".agentm")); !os.IsNotExist(err) {
		t.Errorf("asking for the status wrote something: %v", err)
	}
}

func TestTheAppItOpensIsClaude(t *testing.T) {
	if _, isClaude := shipped("", hookrt.Env{Getenv: func(string) string { return "" }}, t.TempDir()).(*claudeapp.App); !isClaude {
		t.Error("the program as it ships opens something else")
	}
	m := newMachine(t, aList)
	told = 0
	if code, _, _ := m.run("check", "-dry-run"); code != 0 || told != 0 || len(m.jobs()) != 0 {
		t.Errorf("a dry run: exit %d, told %d times", code, told)
	}
	if code, _, _ := m.run("check"); code != 0 || told != 1 {
		t.Errorf("a check: exit %d, told %d times", code, told)
	}
}

func TestAListMayNameAntigravity(t *testing.T) {
	if _, is := antigravity(hookrt.Env{Getenv: func(string) string { return "" }}, t.TempDir()).(*antigravityapp.App); !is {
		t.Error("the program as it ships opens something else")
	}
	was := antigravity
	defer func() { antigravity = was }()
	antigravity = func(_ hookrt.Env, home string) desk {
		return recorded{eventwatch.Recorder{Path: filepath.Join(home, "there.jsonl")}}
	}
	m := newMachine(t, strings.NewReplacer("github: claude", "github: antigravity", "read_only: true", "read_only: false").Replace(aList))
	if code, out, errs := m.run("check"); code != 0 || errs != "" || len(m.jobs()) != 0 {
		t.Fatalf("exit %d, said %q, %q, and Claude got %d jobs", code, out, errs, len(m.jobs()))
	}
	if raw, err := os.ReadFile(filepath.Join(m.home, ".agentm", "watch", "there.jsonl")); err != nil || strings.Count(string(raw), "\n") != 1 {
		t.Errorf("Antigravity got %q, %v", raw, err)
	}
}

func TestTheHelperRunsOnlyInsideAntigravity(t *testing.T) {
	m := newMachine(t, "")
	if code, _, errs := m.run("sidecar"); code != 1 || !strings.Contains(errs, "Antigravity") {
		t.Errorf("outside the app: exit %d, said %q", code, errs)
	}
	if code, _, errs := m.run("sidecar", "now"); code != 2 || errs == "" {
		t.Errorf("with an argument: exit %d, said %q", code, errs)
	}
	if _, err := os.Stat(filepath.Join(m.home, ".agentm")); !os.IsNotExist(err) {
		t.Errorf("it wrote something: %v", err)
	}
}

func TestCheckWritesAJobDownOnce(t *testing.T) {
	m := newMachine(t, aList)
	for i := range 2 {
		if code, out, errs := m.run("check"); code != 0 || errs != "" {
			t.Fatalf("check %d: exit %d, said %q, %q", i+1, code, out, errs)
		}
	}
	jobs := m.jobs()
	if len(jobs) != 1 || jobs[0].Prompt != "Look at https://github.com/ana-example/gadget/actions/runs/9." || !jobs[0].ReadOnly {
		t.Errorf("wrote down %+v", jobs)
	}
	code, out, _ := m.run("status")
	if code != 0 || !strings.Contains(out, "Checked 1 repository and found nothing new.") {
		t.Errorf("status: exit %d, %q", code, out)
	}
	code, out, _ = m.run("status", "-json")
	var s eventwatch.Status
	if err := json.Unmarshal([]byte(out), &s); code != 0 || err != nil || len(s.Lists) != 1 || s.Lists[0] != "made-up" {
		t.Errorf("status -json: exit %d, %v, %s", code, err, out)
	}
}

func TestCheckWithABrokenList(t *testing.T) {
	m := newMachine(t, strings.Replace(aList, "failed-workflows", "lottery-numbers", 1))
	code, out, _ := m.run("check")
	if code != 0 || m.calls() != 0 || len(m.jobs()) != 0 || !strings.Contains(out, "The list from p@shop isn't used:") || !strings.Contains(out, "lottery-numbers") {
		t.Errorf("exit %d, %d calls, said %q", code, m.calls(), out)
	}
	log, err := os.ReadFile(filepath.Join(m.home, ".agentm", "watch", "watch.log"))
	if err != nil || !strings.Contains(string(log), "lottery-numbers") {
		t.Errorf("the log says %q, %v", log, err)
	}
}

func TestCheckOfflineAsksTheRunnerToTryAgain(t *testing.T) {
	m := newMachine(t, aList)
	m.put(filepath.Join(m.gh, "offline"), "", 0o644)
	if code, out, _ := m.run("check"); code != askAgain || out != "GitHub couldn't be checked: GitHub didn't answer.\n" {
		t.Errorf("exit %d, said %q", code, out)
	}
	if code, out, _ := m.run("status"); code != 0 || !strings.Contains(out, "GitHub hasn't been readable since") {
		t.Errorf("status: exit %d, %q", code, out)
	}
	if err := os.Remove(filepath.Join(m.gh, "offline")); err != nil {
		t.Fatal(err)
	}
	if code, _, _ := m.run("check"); code != 0 || len(m.jobs()) != 1 {
		t.Errorf("back online: exit %d, wrote down %d", code, len(m.jobs()))
	}
}

func TestTheStatusNamesWhatWaits(t *testing.T) {
	m := newMachine(t, "")
	m.put(filepath.Join(m.home, ".agentm", "watch", "state.json"), `{"format":1,"status":{"last_check":"2026-03-10T17:30:00Z","last_line":"GitHub couldn't be checked.",
		"cannot_read_sessions":{"since":"2026-03-10T17:00:00Z","why":"some of the saved sessions can't be opened"},
		"waiting":[{"name":"gadget: Tests failed","why":"Claude is closed","since":"2026-03-10T17:00:00Z"}]}}`, 0o600)
	if code, out, _ := m.run("status"); code != 0 || !strings.Contains(out, "Waiting: gadget: Tests failed, because Claude is closed.\n") || !strings.Contains(out, ", some of the saved sessions can't be opened.\n") {
		t.Errorf("exit %d, said %q", code, out)
	}
}

func TestADryRunOfAListThatIsntInstalled(t *testing.T) {
	m := newMachine(t, "")
	file := filepath.Join(m.home, "mine.yaml")
	m.put(file, aList, 0o644)
	code, out, errs := m.run("check", "-dry-run", "-list", file, "-since", "2026-03-01T00:00:00Z")
	var got struct {
		Line string
		Jobs []eventwatch.Planned
	}
	if err := json.Unmarshal([]byte(out), &got); code != 0 || err != nil || len(got.Jobs) != 1 || got.Jobs[0].Do != "start" || got.Jobs[0].Job.Name != "Tests failed in gadget" {
		t.Errorf("exit %d, %v, %q, %q", code, err, out, errs)
	}
	if _, err := os.Stat(filepath.Join(m.home, ".agentm")); !os.IsNotExist(err) {
		t.Errorf("a dry run left something behind: %v", err)
	}
	m.put(file, "format: 1\n", 0o644)
	if code, _, errs := m.run("check", "-dry-run", "-list", file); code != 2 || !strings.Contains(errs, "can't be used") {
		t.Errorf("a bad list: exit %d, %q", code, errs)
	}
}

func TestWhatIsNotACommand(t *testing.T) {
	m := newMachine(t, aList)
	for _, args := range [][]string{{}, {"start"}, {"check", "x"}, {"check", "-list", "x"}, {"check", "-since", "2026-03-01T00:00:00Z"}, {"check", "-odd"}, {"status", "x"}, {"check", "-dry-run", "-since", "soon"}} {
		if code, out, errs := m.run(args...); code != 2 || out != "" {
			t.Errorf("%q: exit %d, %q, %q", args, code, out, errs)
		}
	}
	if m.calls() != 0 {
		t.Errorf("GitHub was asked %d times", m.calls())
	}
	if code, out, _ := m.run("version"); code != 0 || !strings.HasPrefix(out, "agentmwatch 0.1.0-dev (") {
		t.Errorf("version: exit %d, %q", code, out)
	}
	if code, out, _ := m.run("help"); code != 0 || !strings.Contains(out, "agentmwatch check") {
		t.Errorf("help: exit %d, %q", code, out)
	}
}
