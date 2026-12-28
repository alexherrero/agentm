package claudeapp

import (
	"encoding/json"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

func (m *mac) wakes(short, id string) error {
	return m.Wake(bg, eventwatch.Session{ID: full(short)}, aJob(id, false))
}

func (m *mac) savesFlags(short string, flags ...string) {
	raw, _ := json.Marshal(map[string]any{"respawnFlags": flags})
	m.put(filepath.Join(m.claude, "jobs", short, "state.json"), string(raw))
}

// takes stands in for the module in an open session: it does with the outbox what
// harness/watch/wake.ts does, and ends as told.
func (m *mac) takes(end string) *[]message {
	var got []message
	m.look = func() {
		files, _ := filepath.Glob(filepath.Join(m.home, "outbox", "*.json"))
		for _, f := range files {
			job := strings.TrimSuffix(filepath.Base(f), ".json")
			if hookrt.Exists(m.in("fate", job)) {
				continue
			}
			var x message
			raw, _ := os.ReadFile(f)
			if err := json.Unmarshal(raw, &x); err != nil {
				m.t.Error(err)
			}
			got = append(got, x)
			m.put(m.in("fate", job), sending)
			if end != "" {
				m.put(m.in("fate", job+end), "")
			}
		}
	}
	return &got
}

func TestAWokenSessionMayDoNoMoreThanBefore(t *testing.T) {
	for _, c := range []struct {
		name  string
		last  string // the mode it was last in
		flags []string
		saved bool
		way   string // how the job must go: the flags of the command, or "outbox"
	}{
		{"never in the background", "default", nil, false, "--permission-mode manual"},
		{"never in the background, plan", "plan", nil, false, "--permission-mode plan"},
		{"never in the background, a mode nobody knows", "future", nil, false, "--permission-mode manual"},
		{"never in the background, no mode saved", "", nil, false, "--permission-mode manual"},
		{"never in the background, everything", "bypassPermissions", nil, false, "--permission-mode bypassPermissions"},
		{"the same mode", "dontAsk", []string{"--permission-mode", "dontAsk"}, true, ""},
		{"it was in everything before", "bypassPermissions", []string{"--name", "x"}, true, ""},
		{"wider when it was started", "acceptEdits", []string{"--permission-mode", "bypassPermissions"}, true, "outbox"},
		{"wider, by the other name", "default", []string{"--dangerously-skip-permissions"}, true, "outbox"},
		{"started in the person's own mode, whatever that is", "plan", []string{"--name", "x"}, true, "outbox"},
	} {
		m := newMac(t)
		m.saves("aaaaaaaa", says(1, t.TempDir(), "bypassPermissions", "hi"), says(2, "", c.last, "more"))
		if c.last == "" {
			m.saves("aaaaaaaa", says(2, t.TempDir(), "", "more"))
		}
		if c.saved {
			m.savesFlags("aaaaaaaa", c.flags...)
			m.list = append(m.list, &agent{ID: "aaaaaaaa", SessionID: full("aaaaaaaa"), Kind: "background", State: "done"})
		}
		got := m.takes(wentOut)
		if err := m.wakes("aaaaaaaa", "a"); err != nil {
			t.Errorf("%s: %v", c.name, err)
		}
		want := "claude --bg --resume " + full("aaaaaaaa") + " " + strings.TrimSpace(c.way+" -- ")
		if c.way == "outbox" {
			if len(*got) != 1 || m.ran("claude --bg") != 0 {
				t.Errorf("%s: %d in the outbox, ran %q", c.name, len(*got), m.calls)
			}
		} else if len(*got) != 0 || m.ran("claude --bg") != 1 || m.ran(want) != 1 {
			t.Errorf("%s: %d in the outbox, ran %q", c.name, len(*got), m.calls)
		}
	}
}

func TestASessionThatIsOpenGetsItFromInside(t *testing.T) {
	m := newMac(t)
	m.saves("aaaaaaaa", says(1, t.TempDir(), "default", "hi"))
	m.appHas("aaaaaaaa", "local_7", false, false, "OPEN")
	m.opens("aaaaaaaa")
	got := m.takes(wentOut)
	if err := m.wakes("aaaaaaaa", "a"); err != nil {
		t.Fatal(err)
	}
	if want := (message{full("aaaaaaaa"), "local_7", aJob("a", false).Prompt}); len(*got) != 1 || (*got)[0] != want {
		t.Errorf("the outbox held %+v", *got)
	}
	if m.ran("claude --bg") != 0 || m.ran("claude stop") != 0 {
		t.Errorf("ran %q", m.calls)
	}
	if left, _ := os.ReadDir(filepath.Join(m.home, "outbox")); len(left) != 0 {
		t.Errorf("left %v", left)
	}
}

func TestWhatBecameOfAMessage(t *testing.T) {
	for _, c := range []struct {
		end    string // what the module says, "none" for no module at all
		unsure bool
		took   bool
		tells  bool // Took can tell
	}{{"none", false, false, true}, {refused, false, false, true}, {"", true, false, false}} {
		m := newMac(t)
		m.saves("aaaaaaaa", says(1, t.TempDir(), "default", "hi"))
		m.opens("aaaaaaaa")
		if c.end != "none" {
			m.takes(c.end)
		}
		err := m.wakes("aaaaaaaa", "a")
		if err == nil || isUnsure(err) != c.unsure {
			t.Errorf("%q: said %v", c.end, err)
		}
		took, err := m.Took(bg, aJob("a", false).ID)
		if took != c.took || (err == nil) != c.tells {
			t.Errorf("%q: Took says %v, %v", c.end, took, err)
		}
		if raw, _ := os.ReadFile(m.in("fate", aJob("a", false).ID)); c.end == "none" && string(raw) != dropped {
			t.Error("a message nobody took could still be sent")
		}
	}
}

func TestABackgroundSessionThatIsAtWorkIsLeftAlone(t *testing.T) {
	m := newMac(t)
	m.saves("aaaaaaaa", says(1, t.TempDir(), "dontAsk", "hi"))
	m.savesFlags("aaaaaaaa", "--permission-mode", "dontAsk")
	g := &agent{PID: 9, ID: "aaaaaaaa", SessionID: full("aaaaaaaa"), Kind: "background", Status: "busy", State: "working"}
	m.list = append(m.list, g)
	if err := m.wakes("aaaaaaaa", "a"); err == nil || isUnsure(err) || g.PID == 0 || len(m.prompts()) != 0 {
		t.Errorf("said %v, ran %q", err, m.calls)
	}
	g.Status, g.State = "idle", "done"
	if err := m.wakes("aaaaaaaa", "b"); err != nil || !slices.Equal(m.prompts(), []string{aJob("b", false).Prompt}) {
		t.Errorf("said %v, sent %q", err, m.prompts())
	}
	if i := slices.IndexFunc(m.calls, func(c string) bool { return c == "claude stop aaaaaaaa" }); i < 0 {
		t.Error("it was resumed while its process still had it open")
	}
	// It is put away afterwards, and never removed.
	if err := m.Tidy(bg); err != nil || m.ran("open -g claude://resume?session=") != 1 || m.ran("claude rm") != 0 {
		t.Errorf("%v, ran %q", err, m.calls)
	}
}

func TestWhatANoteOfAProcessIsWorth(t *testing.T) {
	m := newMac(t)
	m.saves("aaaaaaaa", says(1, t.TempDir(), "default", "hi"))
	m.opens("aaaaaaaa")
	m.crashed = true // it left its note
	if err := m.wakes("aaaaaaaa", "a"); err != nil || m.ran("claude --bg") != 1 {
		t.Errorf("after a crash: %v, ran %q", err, m.calls)
	}
	m = newMac(t)
	m.saves("aaaaaaaa", says(1, t.TempDir(), "default", "hi"))
	m.put(filepath.Join(m.claude, "sessions", "9.json"), "{")
	if err := m.wakes("aaaaaaaa", "a"); err == nil || isUnsure(err) || m.ran("claude --bg") != 0 {
		t.Errorf("with a damaged note: %v, ran %q", err, m.calls)
	}
}

func TestASessionTheAppIsJustOpeningIsNotCopied(t *testing.T) {
	m := newMac(t)
	if err := m.Start(bg, aJob("a", false)); err != nil {
		t.Fatal(err)
	}
	m.saves("00000001", says(1, t.TempDir(), "default", "hi"))
	if err := m.Tidy(bg); err != nil {
		t.Fatal(err)
	}
	// The app takes a moment to have it open.
	got, opening := m.takes(wentOut), 0
	module := m.look
	m.look = func() {
		if opening++; opening == 1 {
			m.opens("00000001")
		}
		module()
	}
	if err := m.wakes("00000001", "b"); err != nil || len(*got) != 1 {
		t.Errorf("said %v, %d in the outbox, ran %q", err, len(*got), m.calls)
	}
}

func TestWakingWaitsForTheApp(t *testing.T) {
	m := newMac(t)
	m.closed = true
	m.saves("aaaaaaaa", says(1, t.TempDir(), "default", "hi"))
	if err := m.wakes("aaaaaaaa", "a"); err != errClosed || m.ran("claude") != 0 {
		t.Errorf("said %v, ran %q", err, m.calls)
	}
	if err := m.Tell(bg); err != nil || m.ran("osascript") != 1 {
		t.Errorf("%v, ran %q", err, m.calls)
	}
}

func TestASessionThatIsGoneIsNotWoken(t *testing.T) {
	m := newMac(t)
	for _, id := range []string{full("aaaaaaaa"), "../../x", "", "*"} {
		if err := m.Wake(bg, eventwatch.Session{ID: id}, aJob("a", false)); err == nil || isUnsure(err) {
			t.Errorf("%q: said %v", id, err)
		}
	}
	m.saves("aaaaaaaa", says(1, filepath.Join(t.TempDir(), "gone"), "default", "hi"))
	if err := m.wakes("aaaaaaaa", "a"); err == nil || isUnsure(err) || m.ran("claude --bg") != 0 {
		t.Errorf("said %v", err)
	}
}

func TestASavedModeNobodyKnowsIsNotResumed(t *testing.T) {
	m := newMac(t)
	m.saves("aaaaaaaa", says(1, t.TempDir(), "default", "hi"))
	m.savesFlags("aaaaaaaa", "--permission-mode", "futureWideMode")
	got := m.takes(wentOut)
	if err := m.wakes("aaaaaaaa", "a"); err != nil || len(*got) != 1 || m.ran("claude --bg") != 0 {
		t.Errorf("said %v, %d in the outbox, ran %q", err, len(*got), m.calls)
	}
}

func TestAMessageALaterCheckGaveUpIsNotWaitedFor(t *testing.T) {
	m := newMac(t)
	m.saves("aaaaaaaa", says(1, t.TempDir(), "default", "hi"))
	m.opens("aaaaaaaa")
	looks := 0
	m.look = func() {
		if looks++; looks == 1 {
			if took, err := m.Took(bg, aJob("a", false).ID); took || err != nil {
				t.Errorf("Took says %v, %v", took, err)
			}
		}
	}
	if err := m.wakes("aaaaaaaa", "a"); err == nil || isUnsure(err) || looks > 2 {
		t.Errorf("said %v after %d looks", err, looks)
	}
}

func TestWhichSessionsAreOpenCantBeRead(t *testing.T) {
	if runtime.GOOS == "windows" || os.Getuid() == 0 {
		t.Skip("nothing is unreadable here")
	}
	m := newMac(t)
	m.saves("aaaaaaaa", says(1, t.TempDir(), "default", "hi"))
	m.opens("aaaaaaaa")
	dir := filepath.Join(m.claude, "sessions")
	if err := os.Chmod(dir, 0); err != nil {
		t.Fatal(err)
	}
	defer os.Chmod(dir, 0o700)
	if err := m.wakes("aaaaaaaa", "a"); err == nil || isUnsure(err) || m.ran("claude --bg") != 0 {
		t.Errorf("said %v, ran %q", err, m.calls)
	}
}

func TestASessionThatIsBusyInASecondProcessIsLeftAlone(t *testing.T) {
	m := newMac(t)
	m.saves("aaaaaaaa", says(1, t.TempDir(), "dontAsk", "hi"))
	m.list = append(m.list, &agent{ID: "aaaaaaaa", SessionID: full("aaaaaaaa"), State: "done"},
		&agent{PID: 9, ID: "bbbbbbbb", SessionID: full("aaaaaaaa"), Status: "busy", State: "working"})
	if err := m.wakes("aaaaaaaa", "a"); err == nil || isUnsure(err) || m.ran("claude --bg") != 0 {
		t.Errorf("said %v, ran %q", err, m.calls)
	}
}

func TestAModeChangedAfterTheLastPromptCounts(t *testing.T) {
	m := newMac(t)
	m.saves("aaaaaaaa", says(1, t.TempDir(), "bypassPermissions", "hi"), line(2, "", "permission-mode", map[string]any{"permissionMode": "plan"}))
	if err := m.wakes("aaaaaaaa", "a"); err != nil || m.ran("claude --bg --resume "+full("aaaaaaaa")+" --permission-mode plan") != 1 {
		t.Errorf("said %v, ran %q", err, m.calls)
	}
}
