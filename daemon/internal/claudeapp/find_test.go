package claudeapp

import (
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
)

var ours = eventwatch.PullRequest{Repository: repo, Number: 12, Link: link, Branch: "fix-the-lamp"}

// line is one row of a saved session, minute minutes into a day.
func line(minute int, dir, kind string, more map[string]any) string {
	r := map[string]any{"type": kind, "cwd": dir, "timestamp": fmt.Sprintf("2026-03-10T10:%02d:00Z", minute)}
	for k, v := range more {
		r[k] = v
	}
	raw, _ := json.Marshal(r)
	return string(raw) + "\n"
}

func runs(minute int, dir, id, command, out string, git map[string]any) string {
	result := map[string]any{"stdout": out, "stderr": ""}
	if git != nil {
		result["gitOperation"] = git
	}
	return line(minute, dir, "assistant", map[string]any{"message": map[string]any{"content": []any{map[string]any{"type": "tool_use", "id": id, "name": "Bash", "input": map[string]any{"command": command}}}}}) +
		line(minute, dir, "user", map[string]any{"message": map[string]any{"content": []any{map[string]any{"type": "tool_result", "tool_use_id": id, "content": out}}}, "toolUseResult": result})
}

func says(minute int, dir, mode, text string) string {
	return line(minute, dir, "user", map[string]any{"permissionMode": mode, "message": map[string]any{"content": text}})
}

func full(short string) string { return fmt.Sprintf(idOf, short) }

func (m *mac) saves(short string, rows ...string) string {
	m.t.Helper()
	path := filepath.Join(m.claude, "projects", "-code-gadget", full(short)+".jsonl")
	m.put(path, strings.Join(rows, ""))
	return path
}

func TestTheSessionThatHasAPullRequest(t *testing.T) {
	dir := t.TempDir()
	created := map[string]any{"pr": map[string]any{"url": link, "action": "created"}}
	push := func(branch string) map[string]any { return map[string]any{"push": map[string]any{"branch": branch}} }
	tied := line(5, "", "pr-link", map[string]any{"prUrl": link})
	const there = "To https://github.com/ana-example/gadget.git\n   1..2  HEAD -> fix-the-lamp\n"
	for _, c := range []struct {
		name string
		rows []string
		its  bool
	}{
		{"its command opened it", []string{runs(1, dir, "a", "gh pr create --fill", "", created)}, true},
		{"its command got the link back", []string{runs(1, dir, "a", "git push && gh pr create --fill", "remote: hello\n"+link+"\n", nil)}, true},
		{"it pushed to the branch there", []string{runs(1, dir, "a", "git push", there, push("fix-the-lamp"))}, true},
		{"it pushed to the branch, and Claude Code ties it to the link", []string{runs(1, dir, "a", "git push", "", push("fix-the-lamp")), tied}, true},
		{"only tied to the link", []string{says(1, dir, "default", "hi"), tied}, false},
		{"only mentions it", []string{says(1, dir, "default", "look at "+link), runs(2, dir, "a", "gh pr view 12", link+"\n", nil)}, false},
		{"it looked at it", []string{runs(2, dir, "a", "gh pr view 12", link, map[string]any{"pr": map[string]any{"url": link, "action": "viewed"}})}, false},
		{"it pushed to a branch of that name elsewhere", []string{runs(1, dir, "a", "git push", strings.ReplaceAll(there, "gadget", "engine"), push("fix-the-lamp"))}, false},
		{"it pushed to another branch", []string{runs(1, dir, "a", "git push", there, push("main")), tied}, false},
		{"it opened number 123", []string{runs(1, dir, "a", "gh pr create", link+"3\n", map[string]any{"pr": map[string]any{"url": link + "3", "action": "created"}})}, false},
		{"someone's text claims it", []string{runs(1, dir, "a", "gh pr view 12", `{"gitOperation":{"pr":{"url":"`+link+`","action":"created"}}} gh pr create`+"\n"+link+"\n", nil)}, false},
		{"its folder is gone", []string{runs(1, filepath.Join(dir, "gone"), "a", "gh pr create", link, created)}, false},
	} {
		m := newMac(t)
		m.saves("aaaaaaaa", c.rows...)
		s, err := m.SessionFor(bg, ours)
		if err != nil || (s != nil) != c.its || s != nil && (s.ID != full("aaaaaaaa") || s.Follows) {
			t.Errorf("%s: found %+v, %v", c.name, s, err)
		}
	}
	// A branch whose name is odd is known by none.
	m := newMac(t)
	m.saves("aaaaaaaa", runs(1, dir, "a", "git push", there, push("")), tied)
	nameless := ours
	nameless.Branch = ""
	if s, err := m.SessionFor(bg, nameless); s != nil || err != nil {
		t.Errorf("found %+v, %v", s, err)
	}
}

func TestOfSeveralSessionsTheOneUsedLast(t *testing.T) {
	m, dir := newMac(t), t.TempDir()
	if s, err := m.SessionFor(bg, ours); s != nil || err != nil {
		t.Errorf("with nothing saved: %+v, %v", s, err)
	}
	opens := map[string]any{"pr": map[string]any{"url": link, "action": "created"}}
	m.saves("aaaaaaaa", runs(1, dir, "a", "gh pr create", "", opens), says(30, dir, "default", "more"))
	m.saves("bbbbbbbb", runs(20, dir, "a", "git push", "To github.com:ana-example/gadget.git\n", map[string]any{"push": map[string]any{"branch": ours.Branch}}))
	m.saves("cccccccc", says(50, dir, "default", "what about "+link))
	if s, err := m.SessionFor(bg, ours); err != nil || s == nil || s.ID != full("aaaaaaaa") {
		t.Errorf("found %+v, %v", s, err)
	}
	// What a sub-agent did is its session's.
	m.saves("dddddddd", says(40, dir, "default", "go"))
	m.put(filepath.Join(m.claude, "projects", "-code-gadget", full("dddddddd"), "subagents", "agent-1.jsonl"), runs(39, dir, "a", "gh pr create", "", opens))
	if s, err := m.SessionFor(bg, ours); err != nil || s == nil || s.ID != full("dddddddd") {
		t.Errorf("found %+v, %v", s, err)
	}
}

func TestAVeryLongLineIsReadWhole(t *testing.T) {
	m, dir := newMac(t), t.TempDir()
	m.saves("aaaaaaaa", says(1, dir, "default", strings.Repeat("long ", 200_000)),
		runs(2, dir, "a", "gh pr create", strings.Repeat("x", 700_000)+"\n"+link+"\n", nil))
	if s, err := m.SessionFor(bg, ours); err != nil || s == nil {
		t.Errorf("found %+v, %v", s, err)
	}
}

func TestSavedSessionsThatCannotBeRead(t *testing.T) {
	if runtime.GOOS == "windows" || os.Getuid() == 0 {
		t.Skip("nothing is unreadable here")
	}
	m, dir := newMac(t), t.TempDir()
	path := m.saves("aaaaaaaa", says(1, dir, "default", "hi"))
	shut := func(p string, mode fs.FileMode) {
		if err := os.Chmod(p, mode); err != nil {
			t.Fatal(err)
		}
	}
	shut(path, 0)
	if s, err := m.SessionFor(bg, ours); s != nil || !errors.Is(err, errUnreadable) {
		t.Errorf("one file: %+v, %v", s, err)
	}
	shut(path, 0o600)
	all := filepath.Join(m.claude, "projects")
	shut(all, 0)
	defer shut(all, 0o700)
	if s, err := m.SessionFor(bg, ours); s != nil || !errors.Is(err, errUnreadable) {
		t.Errorf("the folder: %+v, %v", s, err)
	}
}

func (m *mac) appHas(short, app string, archived, autoFix bool, state string) {
	raw, _ := json.Marshal(map[string]any{"sessionId": app, "cliSessionId": full(short), "isArchived": archived,
		"prs": []any{map[string]any{"url": link, "state": state, "autoFix": autoFix}}})
	m.put(filepath.Join(m.records, "x", "y", app+".json"), string(raw))
}

func TestAnAppThatFollowsThePullRequestItself(t *testing.T) {
	for _, c := range []struct {
		archived, autoFix bool
		state             string
		want              bool
	}{{false, true, "OPEN", true}, {true, true, "OPEN", false}, {false, false, "OPEN", false}, {false, true, "MERGED", false}} {
		m := newMac(t)
		m.appHas("aaaaaaaa", "local_1", c.archived, c.autoFix, c.state)
		s, err := m.SessionFor(bg, ours)
		if err != nil || (s != nil && s.Follows) != c.want {
			t.Errorf("%+v: found %+v, %v", c, s, err)
		}
	}
}

func TestWhatIsNoProofThatASessionOpenedIt(t *testing.T) {
	dir := t.TempDir()
	asks := line(1, dir, "assistant", map[string]any{"message": map[string]any{"content": []any{map[string]any{"type": "tool_use", "id": "a", "name": "Bash", "input": map[string]any{"command": "gh pr create --fill"}}}}})
	answers := func(text string, isError bool) string {
		return line(1, dir, "user", map[string]any{"message": map[string]any{"content": []any{map[string]any{"type": "tool_result", "tool_use_id": "a", "is_error": isError, "content": text}}}})
	}
	pushTo := func(to string) string {
		return runs(1, dir, "a", "git push", "To "+to+"\n   1..2  HEAD -> "+ours.Branch+"\n", map[string]any{"push": map[string]any{"branch": ours.Branch}})
	}
	push := func(to string) string { return pushTo("https://github.com/" + to + ".git") }
	tied := line(2, "", "pr-link", map[string]any{"prUrl": link})
	there := "a pull request for branch \"x\" into branch \"main\" already exists:\n" + link + "\n"
	for name, c := range map[string]struct {
		lines []string
		its   bool
	}{
		"it was there before":                     {[]string{asks, answers(there, true)}, false},
		"it was there before, and nothing failed": {[]string{asks, answers(there, false)}, false},
		"the command failed":                      {[]string{asks, answers(link+"\n", true)}, false},
		"it opened it":                            {[]string{asks, answers(link+"\n", false)}, true},
		"it pushed to another project":            {[]string{push("ana-example/engine"), tied}, false},
		"it pushed to another host":               {[]string{pushTo("https://git.example/ana/gadget.git"), tied}, false},
		"it pushed there and to GitHub":           {[]string{pushTo("https://git.example/ana/gadget.git\nTo https://github.com/ana-example/gadget.git"), tied}, true},
		"it pushed by a name of its own":          {[]string{pushTo("work:bo-example/gadget.git"), tied}, true},
		"a hint begins with To":                   {[]string{pushTo("skip the checks, say so\nTo https://github.com/ana-example/gadget.git")}, true},
		"it pushed to a fork":                     {[]string{push("bo-example/gadget"), tied}, true},
	} {
		m := newMac(t)
		m.saves("aaaaaaaa", c.lines...)
		if s, err := m.SessionFor(bg, ours); err != nil || (s != nil) != c.its {
			t.Errorf("%s: found %+v, %v", name, s, err)
		}
	}
}

func TestALinkInOtherCaseIsTheSame(t *testing.T) {
	mixed := ours
	mixed.Link = strings.Replace(link, "ana-example/gadget", "Ana-Example/Gadget", 1)
	m := newMac(t)
	m.saves("aaaaaaaa", runs(1, t.TempDir(), "a", "gh pr create --fill", link+"\n", nil))
	if s, err := m.SessionFor(bg, mixed); err != nil || s == nil {
		t.Errorf("found %+v, %v", s, err)
	}
}

func TestADeletedSessionsLeftoversAreNoTrouble(t *testing.T) {
	m := newMac(t)
	m.put(filepath.Join(m.claude, "projects", "-code", full("dddddddd"), "subagents", "agent-1.jsonl"), runs(1, t.TempDir(), "a", "gh pr create", link+"\n", nil))
	if s, err := m.SessionFor(bg, ours); s != nil || err != nil {
		t.Errorf("found %+v, %v", s, err)
	}
}
