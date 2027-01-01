package claudeapp

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// toMove is the app's ids of the sessions that an open session is asked to move to Now.
func (m *mac) toMove() (all []string) {
	files, _ := filepath.Glob(m.in("now", "*.json"))
	for _, f := range files {
		raw, err := os.ReadFile(f)
		if err != nil {
			m.t.Fatal(err)
		}
		all = append(all, strings.TrimSpace(string(raw)))
	}
	return all
}

func (m *mac) tidies() {
	m.t.Helper()
	if err := m.Tidy(bg); err != nil {
		m.t.Fatal(err)
	}
}

func (m *mac) starts(id string) {
	m.t.Helper()
	if err := m.Start(bg, aJob(id, false)); err != nil {
		m.t.Fatal(err)
	}
}

func TestAStartedSessionGoesToNowOnceTheAppHasIt(t *testing.T) {
	for _, looks := range []int{1, 29} {
		m := newMac(t)
		m.lists = looks
		m.starts("a")
		m.starts("b")
		if got := m.toMove(); len(got) != 0 {
			t.Errorf("asked before the app has it: %q", got)
		}
		m.agent("00000001").Status = "busy"
		m.tidies()
		if got := m.toMove(); !slices.Equal(got, []string{`{"app":"local_00000002"}`}) {
			t.Errorf("after %d looks, with one at work: %q", looks, got)
		}
		m.agent("00000001").Status = "idle"
		m.tidies()
		m.tidies()
		if got := m.toMove(); !slices.Equal(got, []string{`{"app":"local_00000001"}`, `{"app":"local_00000002"}`}) || m.ran("open") != 2 {
			t.Errorf("after %d looks: %q, ran %q", looks, got, m.calls)
		}
	}
}

func TestASessionTheAppIsSlowToListIsLookedForAgain(t *testing.T) {
	m := newMac(t)
	m.starts("a")
	job := aJob("a", false).ID
	m.tidies()
	m.tidies()
	if got := m.toMove(); len(got) != 0 || m.ran("open") != 1 || !hookrt.Exists(m.in("sessions", job)) {
		t.Errorf("without a record: %q, ran %q", got, m.calls)
	}
	m.appHas("00000001", "local_5", false, false, "OPEN")
	m.tidies()
	if got := m.toMove(); !slices.Equal(got, []string{`{"app":"local_5"}`}) || hookrt.Exists(m.in("sessions", job)) {
		t.Errorf("with a record: %q", got)
	}

	m = newMac(t) // and for a day at most
	m.starts("a")
	m.tidies()
	if err := m.keep(job, opened{Short: "00000001", Session: full("00000001"), Shown: time.Now().Add(-25 * time.Hour)}); err != nil {
		t.Fatal(err)
	}
	m.tidies()
	if hookrt.Exists(m.in("sessions", job)) || len(m.toMove()) != 0 || m.ran("open") != 1 {
		t.Errorf("a day later it is still looked for, or shown again: %q", m.calls)
	}
}

func TestAWokenSessionGoesToNow(t *testing.T) {
	want := []string{`{"app":"local_7"}`}
	m := newMac(t)
	m.idles("aaaaaaaa")
	m.appHas("aaaaaaaa", "local_7", false, false, "OPEN")
	if err := m.wakes("aaaaaaaa", "a"); err != nil || !slices.Equal(m.toMove(), want) {
		t.Errorf("said %v, asked %q", err, m.toMove())
	}
	m.agent("aaaaaaaa").Status = "busy"
	if err := m.wakes("aaaaaaaa", "b"); err == nil || len(m.toMove()) != 1 {
		t.Errorf("one that was not woken: said %v, asked %q", err, m.toMove())
	}
	// Once for each time it is woken, whatever became of the first.
	m.agent("aaaaaaaa").Status = "idle"
	if err := m.wakes("aaaaaaaa", "c"); err != nil || !slices.Equal(m.toMove(), append(want, want...)) {
		t.Errorf("woken again: said %v, asked %q", err, m.toMove())
	}

	m = newMac(t) // the app gets its record later
	m.idles("aaaaaaaa")
	m.lists = 1
	if err := m.wakes("aaaaaaaa", "a"); err != nil || len(m.toMove()) != 0 {
		t.Errorf("without a record: said %v, asked %q", err, m.toMove())
	}
	m.tidies()
	if got := m.toMove(); !slices.Equal(got, []string{`{"app":"local_aaaaaaaa"}`}) {
		t.Errorf("once it has one: %q", got)
	}

	m = newMac(t) // the message goes in from inside, and the session starts work in the app
	m.saves("aaaaaaaa", says(1, t.TempDir(), "default", "hi"))
	m.appHas("aaaaaaaa", "local_7", false, false, "OPEN")
	m.opens("aaaaaaaa")
	m.takes(wentOut)
	if err := m.wakes("aaaaaaaa", "a"); err != nil || len(m.toMove()) != 0 {
		t.Errorf("one that was open: said %v, asked %q", err, m.toMove())
	}
}

// A check that is killed right after the session was woken has written down enough.
func TestACheckThatIsKilledAfterAWakeLeavesWord(t *testing.T) {
	m := newMac(t)
	m.idles("aaaaaaaa")
	m.appHas("aaaaaaaa", "local_7", false, false, "OPEN")
	m.on = func(call string) {
		if strings.HasPrefix(call, "claude --bg") {
			if !hookrt.Exists(m.in("sessions", aJob("a", false).ID)) {
				t.Error("the session was woken before it was written down")
			}
		}
	}
	if err := m.wakes("aaaaaaaa", "a"); err != nil {
		t.Fatal(err)
	}
	if err := os.RemoveAll(filepath.Join(m.home, "now")); err != nil { // as if it never got there
		t.Fatal(err)
	}
	m.tidies()
	if got := m.toMove(); !slices.Equal(got, []string{`{"app":"local_7"}`}) {
		t.Errorf("asked %q", got)
	}
}

func TestOnlyASessionThatGotItsJobGoesToNow(t *testing.T) {
	for name, how := range map[string]func(*mac){
		"it was refused":        func(m *mac) { m.fails = true },
		"nobody knows":          func(m *mac) { m.mute = true },
		"it was given up":       func(m *mac) { _, _ = m.claim(aJob("a", false).ID, dropped) },
		"a copy was made of it": func(m *mac) { m.copies = true },
	} {
		m := newMac(t)
		m.idles("aaaaaaaa")
		m.appHas("aaaaaaaa", "local_7", false, false, "OPEN")
		how(m)
		err := m.wakes("aaaaaaaa", "a")
		if fate, _ := m.fate(aJob("a", false).ID); !isUnsure(err) && fate != refused && fate != dropped {
			t.Errorf("%s: its fate is %q", name, fate)
		}
		m.tidies()
		m.tidies()
		if err == nil || len(m.toMove()) != 0 || m.ran("claude rm") != 0 || m.ran("open") != 0 || hookrt.Exists(m.in("sessions", aJob("a", false).ID)) {
			t.Errorf("%s: said %v, asked %q, ran %q", name, err, m.toMove(), m.calls)
		}
	}
}

// The move is never the job's trouble.
func TestAMoveThatCantBeAskedForIsNoTrouble(t *testing.T) {
	m := newMac(t)
	m.put(filepath.Join(m.home, "now"), "not a folder")
	m.idles("aaaaaaaa")
	m.appHas("aaaaaaaa", "local_7", false, false, "OPEN")
	if err := m.wakes("aaaaaaaa", "a"); err != nil || !slices.Equal(m.prompts(), []string{aJob("a", false).Prompt}) {
		t.Errorf("said %v, sent %q", err, m.prompts())
	}
	m.lists = 1
	m.starts("b")
	m.tidies()
	m.tidies()
	if err := os.Remove(filepath.Join(m.home, "now")); err != nil {
		t.Fatal(err)
	}
	m.tidies()
	if got := m.toMove(); !slices.Equal(got, []string{`{"app":"local_7"}`, `{"app":"local_00000001"}`}) {
		t.Errorf("once it can: asked %q, ran %q", got, m.calls)
	}
}

// A check that is out of time doesn't wait for the app.
func TestACheckThatIsStoppedDoesntWaitForTheApp(t *testing.T) {
	m := newMac(t)
	m.starts("a")
	ctx, stop := context.WithCancel(bg)
	m.on = func(call string) {
		if strings.HasPrefix(call, "open") {
			stop()
		}
	}
	looks := 0
	m.look = func() { looks++ }
	if err := m.Tidy(ctx); err != nil && !errors.Is(err, context.Canceled) || looks > 3 || !hookrt.Exists(m.in("sessions", aJob("a", false).ID)) {
		t.Errorf("said %v after %d looks", err, looks)
	}
}

func TestWhatWasAskedLongAgoIsForgotten(t *testing.T) {
	m := newMac(t)
	for name, days := range map[string]int{"old.json": 91, "old": 91, "new.json": 89} {
		at := m.in("now", name)
		m.put(at, "{}")
		when := time.Now().AddDate(0, 0, -days)
		if err := os.Chtimes(at, when, when); err != nil {
			t.Fatal(err)
		}
	}
	m.tidies()
	left, _ := os.ReadDir(filepath.Join(m.home, "now"))
	if len(left) != 1 || left[0].Name() != "new.json" {
		t.Errorf("left %v", left)
	}
}
