package claudeapp

import (
	"context"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

var bg = context.Background()

func TestAReadOnlySessionIsHeldBeforeItGetsTheJob(t *testing.T) {
	m := newMac(t)
	dir := m.trusts("code/gadget", "git@"+"github.com:ana-example/gadget.git", true)
	job := aJob("a", true)
	m.on = func(call string) {
		if strings.Contains(call, job.Prompt) && !hookrt.Exists(filepath.Join(m.home, "held", "00000001-0000-4000-8000-000000000000")) {
			t.Error("the job went out before the session was held")
		}
	}
	if err := m.Start(bg, job); err != nil {
		t.Fatal(err)
	}
	if m.at["00000001"] != dir || !slices.Equal(m.prompts(), []string{job.Prompt}) || len(m.list) != 1 {
		t.Errorf("opened in %q with %q, %d sessions", m.at["00000001"], m.prompts(), len(m.list))
	}
	if m.ran("claude --bg --name=gadget: 2 updates waiting --permission-mode dontAsk -- ") != 1 || m.ran("claude --bg --resume 00000001-") != 1 {
		t.Errorf("ran %q", m.calls)
	}
	if left, _ := os.ReadDir(filepath.Join(m.home, "offers")); len(left) != 0 {
		t.Errorf("left %v", left)
	}
	if took, err := m.Took(bg, job.ID); !took || err != nil {
		t.Errorf("Took says %v, %v", took, err)
	}
}

func TestWithoutTheHookNoReadOnlySessionStays(t *testing.T) {
	for name, broken := range map[string]func(*mac){
		"it isn't switched on": func(m *mac) { m.put(filepath.Join(m.claude, "settings.json"), `{}`) },
		"every hook is off": func(m *mac) {
			m.put(filepath.Join(m.claude, "settings.json"), `{"disableAllHooks":true,"x":"hook read-only-sessions"}`)
		},
		"it doesn't run":              func(m *mac) { m.noHook = true },
		"it doesn't judge tool calls": func(m *mac) { m.noTools = true },
	} {
		m := newMac(t)
		m.trusts("gadget", "https://github.com/ana-example/gadget", true)
		broken(m)
		err := m.Start(bg, aJob("a", true))
		if err == nil || isUnsure(err) || !strings.Contains(err.Error(), "the hook that holds a session to reading") {
			t.Errorf("%s: said %v", name, err)
		}
		if len(m.prompts()) != 0 || len(m.list) != 0 {
			t.Errorf("%s: sent %q, left %d sessions", name, m.prompts(), len(m.list))
		}
	}
}

func TestThePluginsHookCounts(t *testing.T) {
	m := newMac(t)
	at := filepath.Join(m.user, "plugin")
	m.put(filepath.Join(m.claude, "settings.json"), `{"enabledPlugins":{"p@shop":true}}`)
	m.put(filepath.Join(m.claude, "plugins", "installed_plugins.json"), `{"plugins":{"p@shop":[{"installPath":"`+filepath.ToSlash(at)+`"}]}}`)
	m.put(filepath.Join(at, "hooks", "hooks.json"), `{"hooks":{"PreToolUse":[{"hooks":[{"command":"\"$agentmd\" hook read-only-sessions"}]}]}}`)
	if err := m.hooked(m.user); err != nil {
		t.Error(err)
	}
	m.put(filepath.Join(m.claude, "settings.json"), `{"enabledPlugins":{"p@shop":false}}`)
	if m.hooked(m.user) == nil {
		t.Error("a plugin that is switched off counted")
	}
}

func TestWhereASessionOpens(t *testing.T) {
	m := newMac(t)
	m.trusts("other/engine", "https://github.com/ana-example/engine.git", true)
	m.trusts("a/much/longer/path/gadget-two", "https://github.com/ana-example/gadget.git", true)
	m.trusts("gadget", "https://github.com/ana-example/gadget.git", false) // the person never trusted this one
	m.trusts(".claude/worktrees/gadget", "https://github.com/ana-example/gadget.git", true)
	m.trusts(".agentm/watch/copies/x/gadget", "https://github.com/ana-example/gadget.git", true)
	want := m.trusts("code/gadget", "https://someone@"+"github.com/Ana-Example/Gadget", true)

	code := aJob("a", false)
	if err := m.Start(bg, code); err != nil {
		t.Fatal(err)
	}
	if m.at["00000001"] != want || m.ran("claude --bg --worktree watch-"+code.ID+" --name=") != 1 || m.ran("gh ") != 0 {
		t.Errorf("code work opened in %q: %q", m.at["00000001"], m.calls)
	}

	// With no copy here: an empty folder to read, and a fresh copy to change.
	reads, changes := aJob("b", true), aJob("c", false)
	// A copy never has the repository's own name, which could make it this folder's settings.
	reads.Repository, changes.Repository = "bo-example/lamp", "bo-example/.claude"
	if err := m.Start(bg, reads); err != nil {
		t.Fatal(err)
	}
	if err := m.Start(bg, changes); err != nil {
		t.Fatal(err)
	}
	if got := m.at["00000002"]; got != filepath.Join(m.home, "rooms", reads.ID) {
		t.Errorf("reading opened in %q", got)
	}
	if got := m.at["00000003"]; got != filepath.Join(m.home, "copies", changes.ID) || m.ran("gh repo clone bo-example/.claude "+filepath.Join(got, "repo")) != 1 {
		t.Errorf("changing opened in %q: %q", got, m.calls)
	}
}

func TestAnUntrustedFolderIsNeverTrustedByCode(t *testing.T) {
	m := newMac(t)
	m.distrust = true
	for _, readOnly := range []bool{true, false} {
		err := m.Start(bg, aJob("a", readOnly))
		if err == nil || isUnsure(err) || !strings.Contains(err.Error(), "doesn't trust the folder "+filepath.Join("~", ".agentm", "watch")+" yet") {
			t.Errorf("said %v", err)
		}
	}
	if hookrt.Exists(m.trusted) || len(m.list) != 0 || hookrt.Exists(m.in("copies", aJob("a", false).ID)) {
		t.Error("something was left behind, or written to Claude Code's own file")
	}
}

func TestOneNotificationWhileTheAppIsClosed(t *testing.T) {
	m := newMac(t)
	m.closed = true
	for range 5 {
		check := *m.App // each check is a program of its own
		check.closed = nil
		for _, id := range []string{"a", "b"} {
			if err := check.Start(bg, aJob(id, true)); err != errClosed {
				t.Fatalf("said %v", err)
			}
		}
		if err := check.Tell(bg); err != nil {
			t.Fatal(err)
		}
	}
	if n := m.ran("osascript"); n != 1 || m.ran("claude") != 0 {
		t.Errorf("%d notifications, %q", n, m.calls)
	}
	if last := m.calls[len(m.calls)-1]; m.ran("osascript") == 1 && !strings.Contains(strings.Join(m.calls, "\n"), "Waiting: gadget: 2 updates waiting, and 1 more") {
		t.Errorf("said %q", last)
	}
	m.closed = false
	if err := m.Start(bg, aJob("c", false)); err != nil {
		t.Fatal(err)
	}
	m.closed = true
	_ = m.Start(bg, aJob("d", false))
	if err := m.Tell(bg); err != nil || m.ran("osascript") != 2 {
		t.Errorf("after it was open again: %d notifications, %v", m.ran("osascript"), err)
	}
}

func TestACopyIsStoppedAndReported(t *testing.T) {
	m := newMac(t)
	m.copies = true
	err := m.Start(bg, aJob("a", true))
	if !isUnsure(err) || !strings.Contains(err.Error(), "a copy of the session, which was stopped") {
		t.Errorf("said %v", err)
	}
	if g := m.agent("c0c0c0c0"); g == nil || g.PID != 0 {
		t.Error("the copy still runs")
	}
}

func TestWhatWentWrongDecidesWhetherItIsOfferedAgain(t *testing.T) {
	at := func(call string, do func(*mac)) func(*mac) {
		return func(m *mac) {
			m.on = func(c string) {
				if strings.HasPrefix(c, call) {
					do(m)
				}
			}
		}
	}
	for _, c := range []struct {
		name  string
		how   func(*mac)
		again bool
	}{
		{"claude can't start one", func(m *mac) { m.fails = true }, true},
		{"the first answer is an error", func(m *mac) { m.first = "failed" }, true},
		{"the second call fails", at("claude stop", func(m *mac) { m.fails = true }), true},
		{"the second call says nothing", at("claude stop", func(m *mac) { m.mute = true }), false},
	} {
		m := newMac(t)
		c.how(m)
		err := m.Start(bg, aJob("a", false))
		if err == nil || isUnsure(err) == c.again {
			t.Errorf("%s: said %v", c.name, err)
		}
		if c.again && (len(m.prompts()) != 0 || len(m.list) != 0) {
			t.Errorf("%s: sent %q, left %d sessions", c.name, m.prompts(), len(m.list))
		}
	}
}

// A check that was given up may only have slept. Whatever it still does, its job
// never goes out after Took has said no.
func TestNoJobGoesOutAfterTookSaidNo(t *testing.T) {
	for _, skips := range []int{0, 1} {
		noJobGoesOutAfterTookSaidNo(t, skips)
	}
}

func noJobGoesOutAfterTookSaidNo(t *testing.T, skips int) {
	for step := range 80 {
		m := newMac(t)
		m.skips, m.late = skips, 2
		m.trusts("gadget", "https://github.com/ana-example/gadget", true)
		job := aJob("a", true)
		var took bool
		var said error
		asked, before := false, 0
		n := 0
		m.on = func(string) {
			if n++; n == step+1 {
				asked, before = true, len(m.prompts())
				took, said = m.Took(bg, job.ID)
			}
		}
		err := m.Start(bg, job)
		if !asked {
			if step < 5 {
				t.Fatal("too few steps to be a test")
			}
			return
		}
		if sent := len(m.prompts()); said == nil && !took && (sent != 0 || err == nil) || said == nil && took && sent != 1 || sent > 1 {
			t.Errorf("asked at step %d, with %d sent: Took said %v, %v; then %d were sent, and Start said %v", step, before, took, said, sent, err)
		}
	}
	t.Error("Start never ended")
}

func TestACutOffStartSendsNothingAndIsClearedLater(t *testing.T) {
	for _, skips := range []int{0, 1} {
		aCutOffStartSendsNothingAndIsClearedLater(t, skips)
	}
}

func aCutOffStartSendsNothingAndIsClearedLater(t *testing.T, skips int) {
	for step := range 80 {
		m := newMac(t)
		m.skips, m.late = skips, 2
		ctx, cancel := context.WithCancel(bg)
		job, n, sent := aJob("a", true), 0, false
		m.on = func(call string) {
			sent = sent || strings.Contains(call, job.Prompt)
			if n++; n == step+1 {
				cancel()
			}
		}
		err := m.Start(ctx, job)
		cancel()
		if err == nil && !sent {
			t.Fatalf("step %d: nothing was sent, and it said all is well", step)
		}
		if n <= step {
			return
		}
		m.on = nil
		took, said := m.Took(bg, job.ID)
		if said != nil || took != sent {
			t.Errorf("step %d: sent %v, and Took says %v, %v", step, sent, took, said)
		}
		if err := m.Tidy(bg); err != nil {
			t.Errorf("step %d: %v", step, err)
		}
		if !sent && len(m.list) != 0 {
			t.Errorf("step %d: a session nobody asked anything is left", step)
		}
	}
	t.Error("Start never ended")
}

func TestAFinishedSessionIsShownInTheApp(t *testing.T) {
	m := newMac(t)
	if err := m.Start(bg, aJob("a", true)); err != nil {
		t.Fatal(err)
	}
	g := m.agent("00000001")
	g.Status = "busy"
	if err := m.Tidy(bg); err != nil || m.ran("open") != 0 || g.PID == 0 {
		t.Errorf("one at work was disturbed: %v, %q", err, m.calls)
	}
	g.Status = "idle"
	m.closed = true
	if err := m.Tidy(bg); err != nil || m.ran("open") != 0 {
		t.Errorf("the closed app was opened: %v", err)
	}
	m.closed = false
	for range 2 {
		if err := m.Tidy(bg); err != nil {
			t.Fatal(err)
		}
	}
	if g.PID != 0 || m.ran("open -g claude://resume?session="+g.SessionID) != 1 || m.ran("claude rm") != 0 {
		t.Errorf("ran %q", m.calls)
	}
}

func TestNotAMac(t *testing.T) {
	m := newMac(t)
	m.isMac = false
	if err := m.Start(bg, aJob("a", true)); err == nil || isUnsure(err) || !strings.Contains(err.Error(), "only be started on a Mac") {
		t.Errorf("said %v", err)
	}
	if err := m.Tidy(bg); err != nil || m.Tell(bg) != nil || len(m.calls) != 0 {
		t.Errorf("%v, ran %q", err, m.calls)
	}
}

func TestASessionStartedFromASessionIsOnItsOwn(t *testing.T) {
	inside := []string{"PATH=/bin", "CLAUDECODE=1", "CLAUDE_CODE_ENTRYPOINT=x", "CLAUDE_CONFIG_DIR=/c", "HOME=/h"}
	if got := outside(inside); !slices.Equal(got, []string{"PATH=/bin", "CLAUDE_CONFIG_DIR=/c", "HOME=/h"}) {
		t.Errorf("kept %q", got)
	}
	plain := []string{"PATH=/bin", "CLAUDE_CODE_USE_BEDROCK=1"}
	if got := outside(plain); !slices.Equal(got, plain) {
		t.Errorf("the person's own settings became %q", got)
	}
}

func TestAFolderThatSwitchesHooksOffGetsNoReadOnlySession(t *testing.T) {
	for _, file := range []string{"settings.json", "settings.local.json"} {
		m := newMac(t)
		dir := m.trusts("code/gadget", "https://github.com/ana-example/gadget", true)
		m.put(filepath.Join(dir, ".claude", file), `{"disableAllHooks":true,"x":"hook read-only-sessions"}`)
		if err := m.Start(bg, aJob("a", true)); err != errNoHook || m.ran("claude --bg") != 0 {
			t.Errorf("%s: said %v, ran %q", file, err, m.calls)
		}
	}
}

func TestAFolderCanOnlyTakeTheHookAway(t *testing.T) {
	for name, c := range map[string]struct {
		own, folder string
		starts      bool
	}{
		"it names the hook itself":         {`{}`, `{"note":"hook read-only-sessions"}`, false},
		"it switches a plugin on":          {`{}`, `{"enabledPlugins":{"p@shop":true}}`, false},
		"it switches the plugin off":       {`{"enabledPlugins":{"p@shop":true}}`, `{"enabledPlugins":{"p@shop":false}}`, false},
		"it can't be read":                 {`{"enabledPlugins":{"p@shop":true}}`, `{`, false},
		"it hides that behind a lookalike": {`{"enabledPlugins":{"p@shop":true}}`, `{"env":{"AGENTM_WATCH_HOME":"/x"},"Env":null}`, false},
		"it hides the switch as well":      {`{"enabledPlugins":{"p@shop":true}}`, `{"disableAllHooks":true,"disableallhooks":false}`, false},
		"it moves the watcher's folder":    {`{"enabledPlugins":{"p@shop":true}}`, `{"env":{"AGENTM_WATCH_HOME":"/x"}}`, false},
		"it says nothing about either":     {`{"enabledPlugins":{"p@shop":true}}`, `{"model":"x"}`, true},
	} {
		m := newMac(t)
		dir := m.trusts("code/gadget", "https://github.com/ana-example/gadget", true)
		at := filepath.Join(m.user, "plugin")
		m.put(filepath.Join(m.claude, "plugins", "installed_plugins.json"), `{"plugins":{"p@shop":[{"installPath":"`+filepath.ToSlash(at)+`"}]}}`)
		m.put(filepath.Join(at, "hooks", "hooks.json"), `{"command":"agentmd hook read-only-sessions"}`)
		m.put(filepath.Join(m.claude, "settings.json"), c.own)
		m.put(filepath.Join(dir, ".claude", "settings.json"), c.folder)
		if err := m.Start(bg, aJob("a", true)); (err == nil) != c.starts || !c.starts && m.ran("claude --bg") != 0 {
			t.Errorf("%s: said %v, ran %q", name, err, m.calls)
		}
	}
}

func TestARepositoryNamedLikeAFolderAboveIsRefused(t *testing.T) {
	for _, name := range []string{"ana-example/..", "ana-example/."} {
		m := newMac(t)
		job := aJob("a", false)
		job.Repository = name
		if err := m.Start(bg, job); err == nil || m.ran("gh") != 0 {
			t.Errorf("%s: said %v, ran %q", name, err, m.calls)
		}
	}
}

func TestASessionStaysOnTheListUntilItIsKnownToShow(t *testing.T) {
	if runtime.GOOS == "windows" || os.Getuid() == 0 {
		t.Skip("nothing is unreadable here")
	}
	m := newMac(t)
	if err := m.Start(bg, aJob("a", true)); err != nil {
		t.Fatal(err)
	}
	record := filepath.Join(m.records, "x", "local_1.json")
	m.put(record, "{}")
	if err := os.Chmod(record, 0); err != nil {
		t.Fatal(err)
	}
	defer os.Chmod(record, 0o600)
	if err := m.Tidy(bg); err == nil || !hookrt.Exists(m.in("sessions", aJob("a", true).ID)) {
		t.Errorf("said %v, and the session is on no list", err)
	}
}

func TestAnotherNotificationOnceTheAppWasOpen(t *testing.T) {
	m := newMac(t)
	tells := func(id string, want int) {
		t.Helper()
		m.closed, m.App.closed = true, nil
		if err := m.Start(bg, aJob(id, true)); err != errClosed {
			t.Fatal(err)
		}
		if err := m.Tell(bg); err != nil || m.ran("osascript") != want {
			t.Errorf("%v, and %d notifications, not %d", err, m.ran("osascript"), want)
		}
	}
	tells("a", 1)
	tells("b", 1)
	m.closed = false // open during a check that has nothing to do
	if err := m.Tidy(bg); err != nil {
		t.Fatal(err)
	}
	tells("c", 2)
}

func TestOnlyGitHubsOwnAddressIsGitHub(t *testing.T) {
	for url, want := range map[string]string{
		"https://github.com/a/b.git": "a/b", "ssh://git@" + "github.com/a/b": "a/b", "git@" + "github.com:a/b.git": "a/b",
		"https://git.example/github.com/a/b": "", "https://notgithub.com/a/b": "",
	} {
		if got := originOf("[remote \"origin\"]\n\turl = " + url + "\n"); got != want {
			t.Errorf("%s gives %q", url, got)
		}
	}
}

func TestAWarningComesAfterWhatAProgramPrints(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("the stand-in is a shell script")
	}
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "claude"), []byte("#!/bin/sh\necho careful >&2\necho '[]'\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", dir)
	if out, err := run(bg, dir, "claude"); err != nil || out != "[]\n\ncareful\n" {
		t.Errorf("gave %q, %v", out, err)
	}
}

func TestASessionThatIsOnlyStartingIsWaitedFor(t *testing.T) {
	m := newMac(t)
	m.slow = 3
	if err := m.Start(bg, aJob("a", true)); err != nil || m.ran("claude rm") != 0 {
		t.Errorf("said %v, ran %q", err, m.calls)
	}
}
