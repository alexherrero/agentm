package claudeapp

import (
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// idles is a background session that is done, and keeps its process.
func (m *mac) idles(short string) *agent {
	m.saves(short, says(1, m.t.TempDir(), "dontAsk", "hi"))
	m.savesFlags(short, "--permission-mode", "dontAsk")
	g := &agent{PID: 9, ID: short, SessionID: full(short), Kind: "background", Status: "idle", State: "done"}
	m.list = append(m.list, g)
	m.keeps()
	return g
}

func TestASessionThatIsLetGoLateIsNotResumedEarly(t *testing.T) {
	for _, late := range []int{1, 3, 5, 20, 30} {
		for name, job := range map[string]func(*mac) error{
			"a new one that reads":   func(m *mac) error { return m.Start(bg, aJob("a", true)) },
			"a new one that changes": func(m *mac) error { return m.Start(bg, aJob("a", false)) },
			"a woken one":            func(m *mac) error { m.idles("aaaaaaaa"); return m.wakes("aaaaaaaa", "a") },
			"a woken one that is off the list already": func(m *mac) error {
				m.idles("aaaaaaaa").PID = 0
				m.going = []string{"aaaaaaaa"}
				m.keeps()
				return m.wakes("aaaaaaaa", "a")
			},
		} {
			m := newMac(t)
			m.late = late
			if err := job(m); err != nil || m.agent("c0c0c0c0") != nil || len(m.prompts()) != 1 {
				t.Errorf("%s, let go after %d looks: said %v, sent %q", name, late, err, m.prompts())
			}
		}
	}
}

func TestASessionThatIsNeverLetGoGetsNothing(t *testing.T) {
	for _, readOnly := range []bool{true, false} {
		m := newMac(t)
		m.never, m.late = true, 1
		job := aJob("a", readOnly)
		if err := m.Start(bg, job); err == nil || isUnsure(err) || !strings.Contains(err.Error(), "didn't let go") {
			t.Errorf("a new one: said %v", err)
		}
		if took, err := m.Took(bg, job.ID); took || err != nil || len(m.prompts()) != 0 || m.ran("claude --bg") != 1 {
			t.Errorf("a new one: Took says %v, %v; sent %q, ran %q", took, err, m.prompts(), m.calls)
		}
		if len(m.list) != 1 || m.ran("claude rm") != 0 {
			t.Errorf("one that isn't let go was removed: %q", m.calls)
		}
		m.never = false // and a later check clears it
		if err := m.Tidy(bg); err != nil || len(m.list) != 0 || len(m.prompts()) != 0 {
			t.Errorf("later: %v, %d sessions left, sent %q", err, len(m.list), m.prompts())
		}
	}
	m := newMac(t)
	m.never, m.late = true, 1
	m.idles("aaaaaaaa")
	if err := m.wakes("aaaaaaaa", "a"); err == nil || isUnsure(err) || !strings.Contains(err.Error(), "didn't let go") {
		t.Errorf("a woken one: said %v", err)
	}
	if took, err := m.Took(bg, aJob("a", false).ID); took || err != nil || len(m.prompts()) != 0 || m.ran("claude rm") != 0 {
		t.Errorf("a woken one: Took says %v, %v; ran %q", took, err, m.calls)
	}
}

func TestWhatTheDaemonsOwnListIsWorth(t *testing.T) {
	roster := func(m *mac) string { return filepath.Join(m.claude, "daemon", "roster.json") }
	for name, text := range map[string]string{"half written": `{"supervisorPid":7,"wor`, "of another form": `{"supervisorPid":7,"sessions":{}}`,
		"without the daemon's process": `{"workers":{"00000001":{"pid":4242}}}`, "without the session's": `{"supervisorPid":7,"workers":{"00000001":{}}}`, "gone": ""} {
		m := newMac(t)
		m.on = func(call string) {
			if !strings.HasPrefix(call, "claude stop") {
				return
			}
			if text == "" {
				_ = os.Remove(roster(m))
			} else {
				m.put(roster(m), text)
			}
		}
		if err := m.Start(bg, aJob("a", false)); err == nil || isUnsure(err) || len(m.prompts()) != 0 {
			t.Errorf("%s: said %v, sent %q", name, err, m.prompts())
		}
	}
	// One that is only being written is read at the next look.
	m := newMac(t)
	stopped := false
	m.on = func(call string) {
		if strings.HasPrefix(call, "claude stop") && !stopped {
			stopped = true
			m.put(roster(m), `{"supervisorPid":7,"wor`)
		}
	}
	looks := 0
	m.look = func() {
		if looks++; looks == 3 {
			m.keeps()
		}
	}
	if err := m.Start(bg, aJob("a", false)); err != nil || len(m.prompts()) != 1 {
		t.Errorf("being written: said %v, sent %q", err, m.prompts())
	}
	// A session that is listed had a daemon, also when its process ended by itself.
	m = newMac(t)
	m.on = func(call string) {
		if g := m.agent("00000001"); g != nil && strings.HasPrefix(call, "claude agents") {
			g.PID = 0
			_ = os.Remove(roster(m))
		}
	}
	if err := m.Start(bg, aJob("a", false)); err != errNoRoster || len(m.prompts()) != 0 {
		t.Errorf("gone, with the process: said %v, sent %q", err, m.prompts())
	}
	// Nothing ever ran in the background here.
	m = newMac(t)
	_ = os.Remove(roster(m))
	m.saves("aaaaaaaa", says(1, t.TempDir(), "default", "hi"))
	if err := m.wakes("aaaaaaaa", "a"); err != nil || len(m.prompts()) != 1 {
		t.Errorf("no list at all: said %v, sent %q", err, m.prompts())
	}
	// When ps can't tell, nobody knows whether the daemon is gone, or whether a session
	// is open: it isn't there, or it was killed (-1).
	for _, failed := range []error{errors.New("the ps command isn't installed"), exits(-1), exits(2)} {
		for name, open := range map[string]func(*mac){
			"the daemon may have it": func(m *mac) { m.idles("aaaaaaaa").PID = 0; m.has("aaaaaaaa") },
			"the app may have it": func(m *mac) {
				m.saves("aaaaaaaa", says(1, t.TempDir(), "default", "hi"))
				m.opens("aaaaaaaa")
			},
		} {
			m = newMac(t)
			open(m)
			m.noPS = failed
			if err := m.wakes("aaaaaaaa", "a"); err == nil || isUnsure(err) || len(m.prompts()) != 0 || !strings.Contains(err.Error(), "can't be read") {
				t.Errorf("%s, and ps said %v: said %v, sent %q", name, failed, err, m.prompts())
			}
		}
	}
	// A process's number can be another program's by now.
	m = newMac(t)
	m.idles("aaaaaaaa").PID = 0
	m.has("aaaaaaaa")
	m.reused = true
	if err := m.wakes("aaaaaaaa", "a"); err != nil || len(m.prompts()) != 1 {
		t.Errorf("with the numbers used again: said %v, sent %q", err, m.prompts())
	}
	// What a crash left behind counts only while the daemon or the session's process runs.
	for _, c := range []struct {
		dead []string
		sent int
	}{{[]string{"7", "4242"}, 1}, {[]string{"7"}, 0}, {[]string{"4242"}, 0}} {
		m = newMac(t)
		m.idles("aaaaaaaa").PID = 0
		m.has("aaaaaaaa")
		m.dead = c.dead
		if err := m.wakes("aaaaaaaa", "a"); (err == nil) != (c.sent == 1) || len(m.prompts()) != c.sent {
			t.Errorf("with %q gone: said %v, sent %q", c.dead, err, m.prompts())
		}
	}
}

func TestASkippedStartFileIsTriedOnceMore(t *testing.T) {
	m := newMac(t)
	m.skips = 1
	job := aJob("a", true) // no folder here, so its room has to be made again as well
	if err := m.Start(bg, job); err != nil {
		t.Fatal(err)
	}
	if m.made != 2 || len(m.list) != 1 || m.list[0].ID != "00000002" || !slices.Equal(m.said["00000002"][1:], []string{job.Prompt}) || len(m.said["00000001"]) != 1 {
		t.Errorf("%d were started, %d are left, and they were asked %q", m.made, len(m.list), m.said)
	}
	if !hookrt.Exists(m.at["00000002"]) || !hookrt.Exists(m.limits().Notes(job.ID)) {
		t.Error("the second one has no folder to work in")
	}
	if took, err := m.Took(bg, job.ID); !took || err != nil {
		t.Errorf("Took says %v, %v", took, err)
	}

	m = newMac(t)
	m.skips = 5
	err := m.Start(bg, job)
	if err == nil || isUnsure(err) || !strings.Contains(err.Error(), "without opening its start file") || strings.Contains(err.Error(), "isn't working") {
		t.Errorf("said %v", err)
	}
	if took, err := m.Took(bg, job.ID); took || err != nil || m.made != 2 || len(m.list) != 0 || len(m.prompts()) != 0 {
		t.Errorf("Took says %v, %v; %d were started, %d are left, sent %q", took, err, m.made, len(m.list), m.prompts())
	}
}

func TestNoSecondTryWhenTheFirstCantBeRemoved(t *testing.T) {
	m := newMac(t)
	m.skips, m.stuck = 1, true
	if err := m.Start(bg, aJob("a", true)); err != errSkipped || m.made != 1 || len(m.prompts()) != 0 {
		t.Errorf("said %v, started %d, sent %q", err, m.made, m.prompts())
	}
	if fate, err := m.fate(aJob("a", true).ID); fate != dropped || err != nil {
		t.Errorf("the job's fate is %q, %v", fate, err)
	}
	m.stuck = false
	if err := m.Tidy(bg); err != nil || len(m.list) != 0 {
		t.Errorf("later: %v, %d left", err, len(m.list))
	}
}

func TestOnlyASkippedStartFileIsTriedAgain(t *testing.T) {
	for name, c := range map[string]struct {
		how func(*mac)
		why string
	}{
		"the hook doesn't run":                    {func(m *mac) { m.noHook = true }, errHookDead.Error()},
		"the hook doesn't run, and it is skipped": {func(m *mac) { m.noHook, m.skips = true, 5 }, errHookDead.Error()},
		"the hook doesn't judge the read":         {func(m *mac) { m.noTools = true }, errHookDead.Error()},
		"what it did can't be read": {func(m *mac) {
			m.skips = 5
			m.on = func(call string) {
				if strings.HasPrefix(call, "claude --bg") {
					_ = os.RemoveAll(filepath.Join(m.claude, "projects"))
				}
			}
		}, "can't be read"},
		"what it did is damaged": {func(m *mac) {
			m.skips = 5
			m.on = func(call string) {
				if strings.HasPrefix(call, "claude --bg") {
					m.saves("00000001", `{"type":"assistant","message":{"content":[{"type":"tool_u`+"\n")
				}
			}
		}, "can't be read"},
		"its first answer is an error": {func(m *mac) { m.first, m.skips = "failed", 5 }, "no first answer"},
	} {
		m := newMac(t)
		c.how(m)
		err := m.Start(bg, aJob("a", true))
		if err == nil || isUnsure(err) || !strings.Contains(err.Error(), c.why) || errors.Is(err, errSkipped) {
			t.Errorf("%s: said %v", name, err)
		}
		if m.made != 1 || len(m.list) != 0 || len(m.prompts()) != 0 {
			t.Errorf("%s: started %d, left %d, sent %q", name, m.made, len(m.list), m.prompts())
		}
	}
}
