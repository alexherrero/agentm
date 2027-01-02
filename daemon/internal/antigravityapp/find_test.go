package antigravityapp

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/eventwatch"
)

// saves is a saved conversation as Antigravity 2.43 writes it, in which one command ran.
func (m *mac) saves(n, minute int, command, out string) {
	m.Helper()
	at := time.Date(2026, 3, 1, 10, minute, 0, 0, time.UTC)
	var all strings.Builder
	for _, l := range []map[string]any{
		{"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "status": "DONE", "created_at": at, "content": "Please do it."},
		{"step_index": 1, "type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE", "created_at": at, "tool_calls": []any{map[string]any{"name": "run_command", "args": map[string]any{"CommandLine": command}}}},
		{"step_index": 2, "type": "GENERIC", "source": "MODEL", "status": "DONE", "created_at": at, "content": "Created At: " + at.Format(time.RFC3339) + "\nCompleted At: " + at.Format(time.RFC3339) + "\nCommand exited with code 0.\n\nCommand output:\n" + out},
	} {
		raw, err := json.Marshal(l)
		if err != nil {
			m.Fatal(err)
		}
		all.Write(append(raw, '\n'))
	}
	path := filepath.Join(m.gemini, "antigravity", "brain", id(n), ".system_generated", "logs", "transcript_full.jsonl")
	m.put(path, all.String())
	m.since(path, at)
	m.there(n)
}

// there is a session that the app has.
func (m *mac) there(n int) {
	m.put(filepath.Join(m.gemini, "antigravity", "conversations", id(n)+".db"), "")
}

func (m *mac) since(path string, at time.Time) {
	m.Helper()
	if err := os.Chtimes(path, at, at); err != nil {
		m.Fatal(err)
	}
}

// gave is the helper's note that a session got a job, a few minutes past ten.
func (m *mac) gave(n, session, minute int, repository string, number int64) {
	m.Helper()
	m.there(session)
	m.helper().keep(job(n).ID, given{id(session), repository, number})
	m.since(own(m.home, "sessions", job(n).ID+".json"), time.Date(2026, 3, 1, 10, minute, 0, 0, time.UTC))
}

// The watcher knows a session by having started it: for the pull request, or for
// something else that the session then made the pull request from.
func TestASessionIsFoundByTheJobItGot(t *testing.T) {
	first, other := job(1), ours
	first.PR = &other
	branch := "watch-" + first.ID
	from := func(pr eventwatch.PullRequest, branch string, inside bool) eventwatch.PullRequest {
		pr.Branch, pr.Inside = branch, inside
		return pr
	}
	another, elsewhere, capitals := ours, ours, ours
	another.Number, elsewhere.Repository, capitals.Repository = 13, "ana-example/engine", "Ana-Example/Gadget"
	for name, c := range map[string]struct {
		about *eventwatch.PullRequest // what the job was about
		pr    eventwatch.PullRequest
		its   bool
	}{
		"the same one":                          {&ours, ours, true},
		"in other letters":                      {&ours, capitals, true},
		"another one":                           {&ours, another, false},
		"the same number elsewhere":             {&ours, elsewhere, false},
		"one from its branch":                   {nil, from(another, branch, true), true},
		"one from its branch, and its job's":    {&ours, from(another, branch, true), true},
		"one from another branch":               {nil, another, false},
		"a fork has a branch of that name":      {nil, from(another, branch, false), false},
		"another repository has such a branch":  {nil, from(elsewhere, branch, true), false},
		"a branch with an odd name":             {nil, from(another, "", true), false},
		"a branch whose name only begins so":    {nil, from(another, branch+"-2", true), false},
		"its branch, with its job about no one": {nil, from(ours, branch, true), true},
	} {
		m := newMac(t)
		m.made(1, "", m.clones(filepath.Join(m.user, "gadget"), repo))
		m.helps()
		first.PR = c.about
		if err := m.Start(bg, first); err != nil {
			t.Fatal(err)
		}
		m.there(7001)
		s, err := m.SessionFor(bg, c.pr)
		if err != nil || (s != nil) != c.its || s != nil && (s.ID != id(7001) || time.Since(s.LastUsed) > time.Minute) {
			t.Errorf("%s: %v, %v", name, s, err)
		}
	}
}

// A wake is written down too, so that a session in use isn't forgotten after a while.
func TestAWokenSessionIsKnownByThatJobToo(t *testing.T) {
	m := newMac(t)
	m.there(3)
	m.helps()
	j := job(1)
	j.PR = &ours
	if err := m.Wake(bg, eventwatch.Session{ID: id(3)}, j); err != nil {
		t.Fatal(err)
	}
	if s, err := m.SessionFor(bg, ours); err != nil || s == nil || s.ID != id(3) {
		t.Errorf("%v, %v", s, err)
	}
}

// One that was opened and refused its job is empty, and nobody's.
func TestOnlyASessionThatMayHaveItsJobIsKept(t *testing.T) {
	for how, want := range map[string]bool{"PermissionDenied": false, "DeadlineExceeded": true} {
		m := newMac(t)
		m.made(1, "", m.clones(filepath.Join(m.user, "gadget"), repo))
		m.says["send-message"] = func() (string, error) { return `{"error":"rpc error: code = ` + how + `"}`, nil }
		m.helps()
		j := job(1)
		j.PR = &ours
		if err := m.Start(bg, j); err == nil {
			t.Errorf("%s: it went well", how)
		}
		m.there(7001)
		if s, err := m.SessionFor(bg, ours); err != nil || (s != nil) != want {
			t.Errorf("%s: %v, %v", how, s, err)
		}
	}
}

func TestTheSessionUsedLastComesFirstAndADeletedOneIsNone(t *testing.T) {
	m := newMac(t)
	m.gave(1, 1, 10, repo, 12)
	m.gave(2, 2, 5, repo, 12)
	m.gave(3, 3, 50, repo, 13)
	is := func(n, minute int) {
		t.Helper()
		if s, err := m.SessionFor(bg, ours); err != nil || s == nil || s.ID != id(n) || !s.LastUsed.Equal(time.Date(2026, 3, 1, 10, minute, 0, 0, time.UTC)) {
			t.Errorf("%v, %v, want %d", s, err, n)
		}
	}
	is(1, 10)
	m.saves(2, 20, "ls", "") // the person went on with it
	is(2, 20)
	if err := os.Remove(filepath.Join(m.gemini, "antigravity", "conversations", id(2)+".db")); err != nil {
		t.Fatal(err)
	}
	is(1, 10)
}

func TestANoteThatCantBeReadIsSaid(t *testing.T) {
	for name, text := range map[string]string{"half of one": `{"session":"`, "no session": "{}", "an odd id": `{"session":"--help","repository":"` + repo + `","pull_request":12}`} {
		m := newMac(t)
		m.put(own(m.home, "sessions", job(9).ID+".json"), text)
		m.put(own(m.home, "sessions", ".DS_Store"), "x")
		if s, err := m.SessionFor(bg, ours); s != nil || err == nil {
			t.Errorf("%s: %v, %v", name, s, err)
		}
		m.gave(1, 1, 3, repo, 12) // the others still count
		if s, err := m.SessionFor(bg, ours); s == nil || err != nil {
			t.Errorf("%s, with one that has it: %v, %v", name, s, err)
		}
	}
	m := newMac(t)
	if s, err := m.SessionFor(bg, ours); s != nil || err != nil {
		t.Errorf("before the first one: %v, %v", s, err)
	}
	m.put(own(m.home, "sessions"), "a file in its place")
	if s, err := m.SessionFor(bg, ours); s != nil || err == nil {
		t.Errorf("no folder: %v, %v", s, err)
	}
}

func TestANoteIsForgottenInTheEnd(t *testing.T) {
	m := newMac(t)
	m.gave(1, 1, 3, repo, 12)
	m.gave(2, 2, 3, repo, 13)
	m.since(own(m.home, "sessions", job(1).ID+".json"), time.Now().Add(-91*24*time.Hour))
	m.since(own(m.home, "sessions", job(2).ID+".json"), time.Now().Add(-89*24*time.Hour))
	if err := m.Tidy(bg); err != nil {
		t.Fatal(err)
	}
	if left, _ := filepath.Glob(own(m.home, "sessions", "*")); len(left) != 1 || filepath.Base(left[0]) != job(2).ID+".json" {
		t.Errorf("left %q", left)
	}
}

// claude stands in for the other app: it has the sessions a test says, and takes all.
type claude struct {
	has           *eventwatch.Session
	started, woke []eventwatch.Job
}

func (c *claude) Start(_ context.Context, j eventwatch.Job) error {
	c.started = append(c.started, j)
	return nil
}
func (c *claude) Wake(_ context.Context, _ eventwatch.Session, j eventwatch.Job) error {
	c.woke = append(c.woke, j)
	return nil
}
func (c *claude) SessionFor(context.Context, eventwatch.PullRequest) (*eventwatch.Session, error) {
	return c.has, nil
}
func (c *claude) Took(context.Context, string) (bool, error) { return false, nil }
func (c *claude) Tidy(context.Context) error                 { return nil }

// oneComment stands in for GitHub: one comment on our pull request, by somebody who
// stands to the repository as it says.
type oneComment string

func (stands oneComment) Query(_ context.Context, query string, _ map[string]any) (json.RawMessage, error) {
	const last = `"pageInfo":{"hasNextPage":false}`
	if strings.Contains(query, "{viewer{") {
		return json.RawMessage(`{"viewer":{"login":"ana-example","repositories":{` + last + `,"nodes":[]}}}`), nil
	}
	return json.RawMessage(fmt.Sprintf(`{"search":{%s,"nodes":[{"id":"PR_12","number":12,"url":%q,"createdAt":"2026-03-01T10:02:30Z","headRefName":%q,"headRepository":{"nameWithOwner":"ana-example/gadget"},"author":{"__typename":"User","login":"ana-example"},
		"repository":{"nameWithOwner":%q},"comments":{"nodes":[{"id":"IC_1","createdAt":"2026-03-10T17:59:00Z","author":{"__typename":"User","login":"bo-example"},"authorAssociation":%q}]},
		"reviews":{"nodes":[]}}]}}`, last, link, ours.Branch, repo, string(stands))), nil
}

func (oneComment) Get(context.Context, string) (json.RawMessage, error) {
	return json.RawMessage(`{}`), nil
}

// The watcher, this app and its helper together, with real files.
func TestACommentReachesTheSessionThatHasThePullRequest(t *testing.T) {
	const text = `{format: 1, name: one, apps: {github: APP}, prompts: {wake: "Answer {link}.", read: "Read {link}."}, events: [
		{name: said, kind: github, find: comments-on-my-pull-requests, wake: {prompt: wake}, start: {prompt: read, name: "On {number}", read_only: true}}]}`
	lists := map[string]*eventwatch.List{}
	for _, app := range []string{"claude", "antigravity"} {
		l, err := eventwatch.ReadList([]byte(strings.Replace(text, "APP", app, 1)), []string{"claude", "antigravity"})
		if err != nil {
			t.Fatal(err)
		}
		lists[app] = l
	}
	early, between, late := time.Now().Add(-3*time.Hour), time.Now().Add(-2*time.Hour), time.Now().Add(-time.Hour)
	inClaude := func(t time.Time) *eventwatch.Session { return &eventwatch.Session{ID: "c", LastUsed: t} }
	for name, c := range map[string]struct {
		stands               string
		claude               *eventwatch.Session
		here, spoilt, off    bool
		wakesHere, wakesThat int
		starts               int    // always in the other app: it only reads
		list                 string // "" for one that names Antigravity
		closed, ranOnce      bool
		settings             string // the app's own
		spoiltUnsaid         bool   // and nothing says so, since Antigravity isn't in use
		says                 string
	}{
		"in Claude":                            {stands: "OWNER", claude: inClaude(early), wakesThat: 1},
		"in Antigravity":                       {stands: "OWNER", here: true, wakesHere: 1},
		"in both, Antigravity last":            {stands: "MEMBER", claude: inClaude(early), here: true, wakesHere: 1},
		"in both, Claude last":                 {stands: "COLLABORATOR", claude: inClaude(late), here: true, wakesThat: 1},
		"in neither":                           {stands: "OWNER", starts: 1, says: "so what only reads opens in Claude instead."},
		"here, and by a stranger":              {stands: "NONE", here: true, starts: 1},
		"here, and by someone who once helped": {stands: "CONTRIBUTOR", here: true, starts: 1},
		"somewhere that can't be read":         {stands: "OWNER", spoilt: true, starts: 1, says: "Antigravity's saved sessions can't be read: a note of one that it started can't be read."},
		"here, and the helper is off":          {stands: "OWNER", here: true, off: true, says: "AgentM Watch is off in Antigravity"},
		// With a list that names Claude, the helper may never have been switched on.
		"a list for Claude, helper on":                 {stands: "OWNER", here: true, list: "claude", wakesHere: 1},
		"a list for Claude, helper off":                {stands: "OWNER", here: true, list: "claude", off: true, starts: 1},
		"a list for Claude, switched off again":        {stands: "OWNER", here: true, list: "claude", off: true, ranOnce: true, starts: 1},
		"a list for Claude, helper off, both have it":  {stands: "OWNER", claude: inClaude(early), here: true, list: "claude", off: true, wakesThat: 1},
		"a list for Claude, closed and never on":       {stands: "OWNER", here: true, list: "claude", off: true, closed: true, starts: 1},
		"a list for Claude, closed with the helper on": {stands: "OWNER", here: true, list: "claude", off: true, closed: true, ranOnce: true, says: "the Antigravity app isn't open"},
		"a list for Claude, closed and switched off":   {stands: "OWNER", here: true, list: "claude", off: true, closed: true, ranOnce: true, settings: `{"sidecars":{"agentm-watch":{"enabled":false}}}`, starts: 1},
		"a list for Claude, closed and switched on":    {stands: "OWNER", here: true, list: "claude", off: true, closed: true, ranOnce: true, settings: `{"sidecars":{"agentm-watch":{"enabled":true}}}`, says: "the Antigravity app isn't open"},
		"a list for Claude, closed, settings are odd":  {stands: "OWNER", here: true, list: "claude", off: true, closed: true, ranOnce: true, settings: `{"sidecars":[]}`, says: "the Antigravity app isn't open"},
		"a list for Claude, helper off, can't be read": {stands: "OWNER", list: "claude", off: true, spoiltUnsaid: true, starts: 1},
		"in Claude with the helper off":                {stands: "OWNER", claude: inClaude(early), off: true, wakesThat: 1},
	} {
		t.Run(name, func(t *testing.T) {
			m := newMac(t)
			m.saves(5, 55, "gh pr create --fill", link) // nobody can know whether this is true
			if c.here {
				m.gave(1, 1, 3, repo, 12)
				m.since(own(m.home, "sessions", job(1).ID+".json"), between) // a check forgets an old one
			}
			if c.spoilt || c.spoiltUnsaid {
				m.put(own(m.home, "sessions", job(9).ID+".json"), "{}\n")
			}
			if c.ranOnce {
				m.helps()()
			}
			if !c.off {
				m.helps()
			}
			m.open = !c.closed
			if c.settings != "" {
				m.put(filepath.Join(m.gemini, "config", "config.json"), c.settings)
			}
			if c.list == "" {
				c.list = "antigravity"
			}
			other := &claude{has: c.claude}
			now := time.Date(2026, 3, 10, 17, 30, 0, 0, time.UTC)
			said := ""
			for range 3 { // the first only begins to look, and the last finds nothing new
				m.away = nil // each check is a new process
				r, err := eventwatch.Check(bg, eventwatch.Options{Home: m.home, Lists: []*eventwatch.List{lists[c.list]}, Ask: oneComment(c.stands),
					Apps: map[string]eventwatch.App{"claude": other, "antigravity": m}, Now: now})
				if err != nil {
					t.Fatal(err)
				}
				said += r.Line() + "\n"
				now = now.Add(30 * time.Minute)
			}
			if len(m.asked) != c.wakesHere || len(other.woke) != c.wakesThat || len(other.started) != c.starts {
				t.Errorf("Antigravity was asked %q; Claude woke %d and started %d", m.asked, len(other.woke), len(other.started))
			}
			if c.wakesHere == 1 && strings.Join(m.asked[0].args, " ") != "send-message --as-user -- "+id(1)+" Answer "+link+"." {
				t.Errorf("asked %q", m.asked)
			}
			for _, j := range other.started {
				if !j.ReadOnly || j.App != "claude" || j.Prompt != "Read "+link+"." {
					t.Errorf("started %+v", j)
				}
			}
			if !strings.Contains(said, c.says) {
				t.Errorf("the log says %q, want %q in it", said, c.says)
			}
			s, err := eventwatch.ReadStatus(m.home)
			if err != nil || (s.CannotReadSessions != nil) != c.spoilt {
				t.Errorf("the status has %+v, %v", s.CannotReadSessions, err)
			}
		})
	}
}
