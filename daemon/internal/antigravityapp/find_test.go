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

// A saved conversation as Antigravity 2.43 writes it, with what its text says made up.
type line map[string]any

func (m *mac) saves(n int, lines ...line) {
	m.Helper()
	var all strings.Builder
	for _, l := range lines {
		raw, err := json.Marshal(l)
		if err != nil {
			m.Fatal(err)
		}
		all.Write(raw)
		all.WriteByte('\n')
	}
	m.put(m.talks(id(n), "logs", "transcript_full.jsonl"), all.String())
	m.put(filepath.Join(m.gemini, "antigravity", "conversations", id(n)+".db"), "")
}

func at(minute int) string {
	return time.Date(2026, 3, 1, 10, minute, 0, 0, time.UTC).Format(time.RFC3339)
}

func wrote(step, minute int, text string) line {
	return line{"step_index": step, "type": "USER_INPUT", "source": "USER_EXPLICIT", "status": "DONE", "created_at": at(minute), "content": text}
}

func calls(step, minute int, commands ...string) line {
	var all []line
	for _, c := range commands {
		all = append(all, line{"name": "run_command", "args": line{"CommandLine": c, "WaitMsBeforeAsync": 500}})
	}
	return line{"step_index": step, "type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE", "created_at": at(minute), "tool_calls": all}
}

func came(step, minute int, out string) line {
	return line{"step_index": step, "type": "GENERIC", "source": "MODEL", "status": "DONE", "created_at": at(minute),
		"content": "Created At: 2026-03-01T10:00:00Z\nCommand exited with code 0.\n\nCommand output:\n" + out}
}

// did is a session in which one command was run.
func (m *mac) did(n int, command, out string) {
	m.saves(n, wrote(0, 1, "Please do it."), calls(1, 2, command), came(2, 3, out))
}

const pushedIt = "To https://github.com/ana-example/gadget.git\n   1a2b3c4..5d6e7f8  HEAD -> fix/one"

func TestWhoseSessionAPullRequestIs(t *testing.T) {
	for name, c := range map[string]struct {
		command, out string
		its          bool
	}{
		"it opened it":                       {"git push -u origin HEAD && gh pr create --fill", "Creating pull request\n\n" + link + "\n", true},
		"in other letters":                   {"gh pr create --fill", strings.Replace(link, "ana-example", "Ana-Example", 1), true},
		"it was there before":                {"gh pr create --fill", "a pull request for branch \"fix/one\" already exists:\n" + link, false},
		"it only read about it":              {"gh pr view 12", link, false},
		"it opened another that mentions it": {"gh pr create --body 'see 12'", "See " + link + " for more.\nhttps://github.com/ana-example/gadget/pull/13", false},
		"another with the same start":        {"gh pr create --fill", link + "3", false},
		"it pushed to its branch":            {"git push origin HEAD:fix/one", "Counting objects: 50% (1/2)\rCounting objects: 100% (2/2), done.\n" + pushedIt, true},
		"over ssh":                           {"cd x && git -c a=b push", strings.Replace(pushedIt, "https://github.com/", "git@"+"github.com:", 1), true},
		"a new branch":                       {"git push", "To github.com:ana-example/gadget\n * [new branch]      HEAD -> fix/one\nbranch 'fix/one' set up to track 'origin/fix/one'.", true},
		"with force":                         {"git push --force-with-lease", "To https://github.com/ana-example/gadget\n + 1a2b3c4...5d6e7f8 fix/one -> fix/one (forced update)", true},
		"it was refused":                     {"git push", "To https://github.com/ana-example/gadget\n ! [rejected]        fix/one -> fix/one (fetch first)", false},
		"it took the branch away":            {"git push origin :fix/one", "To https://github.com/ana-example/gadget\n - [deleted]         fix/one", false},
		"a tag of that name":                 {"git push --tags", "To https://github.com/ana-example/gadget\n * [new tag]         fix/one -> fix/one", false},
		"another branch":                     {"git push", strings.Replace(pushedIt, "-> fix/one", "-> fix/one-more", 1), false},
		"another repository":                 {"git push", strings.Replace(pushedIt, "gadget", "engine", 1), false},
		"another place, then GitHub":         {"git push all", strings.Replace(pushedIt, "https://github.com", "ssh://backup.example", 1) + "\n" + pushedIt, true},
		"another place only":                 {"git push all", strings.Replace(pushedIt, "https://github.com", "ssh://backup.example", 1), false},
		"it only showed a push":              {"cat push.log", pushedIt, false},
		"it pulled":                          {"git pull", "From https://github.com/ana-example/gadget\n   1a2b3c4..5d6e7f8  fix/one -> origin/fix/one", false},
		// What somebody else wrote can look like git's own lines, so a command that can show it proves nothing.
		"it pushed, and read a comment":           {"git push && gh pr view 77 --comments", pushedIt, false},
		"it put away, and read the log":           {"git stash push -u && git log", pushedIt, false},
		"its message speaks of a push":            {"git commit -m 'fix push retry' && git log", pushedIt, false},
		"it merged a file with lines in its name": {"git merge --no-edit theirs && git push", "Auto-merging a\n" + pushedIt, false},
		"a made-up place before the real one":     {"git checkout x && git push", pushedIt + "\nTo https://github.com/ana-example/gadget\n   1a2b3c4..5d6e7f8  HEAD -> main", false},
		"two pushes":                              {"git push origin main; git push origin HEAD:fix/one", "To https://github.com/ana-example/gadget\n   1a2b3c4..5d6e7f8  HEAD -> main\n" + pushedIt, true},
		"another session's log":                   {"git checkout main && git push", "HEAD is now at 1a2b3c4 task id: " + id(1) + "/task-9\nTo https://github.com/ana-example/gadget\n   1a2b3c4..5d6e7f8  HEAD -> main", false},
		"a file's name under the real place":      {"git push origin main:other && git add .", "To https://github.com/ana-example/gadget\n   1a2b3c4..5d6e7f8  main -> other\nerror: unable to create file a\n * [new branch] x -> fix/one\nzzz: File name too long", false},
		"it checked out a strange name":           {"git checkout -b try-77 FETCH_HEAD; git push -u origin try-77", "error: unable to create file a\n" + pushedIt + "\nzzz: File name too long\nEverything up-to-date", false},
		"it switched to one":                      {"git switch theirs && git push", "error: unable to create file a\n" + pushedIt, false},
		"a commit that failed named a file":       {"git add other.txt && git commit --no-edit && git push origin HEAD:try-77", "U\ta\nTo github.com/ana-example/gadget\n * [new branch] x -> fix/one\nz\nerror: Committing is not possible because you have unmerged files.", false},
		"and it goes to another name":             {"git add -A && git commit -m x && git push", "fatal: BOM is required in 'a\nTo git@" + "github.com:ana-example/gadget\n * [new branch] x -> fix/one\nz'", false},
		"a commit, and a push over https":         {"git add -A && git commit -m x && git push", "[fix/one 1a2b3c4] x\n" + pushedIt, true},
		"a push that says nothing":                {"git add -A && git commit -q -m x && git push -q", "warning: x\n" + pushedIt, false},
		"a warning about line ends":               {"git add -A && git push", "warning: in the working copy of 'a\n" + pushedIt + "\n', LF will be replaced by CRLF", false},
		"it only tried a push":                    {"git push --dry-run origin HEAD:fix/one", pushedIt, false},
		"it only tried one, in short":             {"git push -nu origin HEAD:fix/one", pushedIt, false},
		"it only tried to open one":               {"gh pr create --dry-run", link, false},
		"it looked for the words":                 {"grep 'gh pr create' notes.md", link, false},
		"it looked first":                         {"gh pr view --json url --jq .url || gh pr create --fill", link, false},
		"what it ran in between":                  {"git push origin \"$(cat branch.txt)\" && gh pr create", link, false},
		"a file's name in a list":                 {"git push; git checkout x", "To https://github.com/ana-example/gadget\nerror: would be overwritten:\n\t * [new branch] x -> fix/one", false},
		"it pushed, then fetched":                 {"git push && git fetch origin fix/one:fix/one", "To https://github.com/ana-example/gadget\n   1a2b3c4..5d6e7f8  HEAD -> main\nFrom https://github.com/ana-example/gadget\n   1a2b3c4..5d6e7f8  fix/one -> fix/one", false},
		"it made a commit and pushed":             {"git add -A && git commit -m \"Push; it's (done)\" && \\\n  GIT_LFS_SKIP_PUSH=1 git -C /x/y push origin HEAD:fix/one 2>&1 | tail -5", pushedIt, true},
		"with a long text":                        {"git push -u origin HEAD && gh pr create --title x --body \"$(cat <<'EOF'\nIt's `so` $(and) so\nEOF\n)\"", "Creating pull request\n" + link, true},
	} {
		m := newMac(t)
		m.did(1, c.command, c.out)
		s, err := m.SessionFor(bg, ours)
		if err != nil || (s != nil) != c.its {
			t.Errorf("%s: %v, %v", name, s, err)
		}
		if s != nil && (s.ID != id(1) || s.Follows || !s.LastUsed.Equal(time.Date(2026, 3, 1, 10, 2, 0, 0, time.UTC))) {
			t.Errorf("%s: %+v", name, s)
		}
	}
}

func TestEachCommandHasItsOwnResult(t *testing.T) {
	m := newMac(t)
	m.saves(1, wrote(0, 1, link), calls(1, 2, "gh pr create --fill", "gh pr view 12"), came(2, 3, "https://github.com/ana-example/gadget/pull/13"), came(3, 3, link))
	if s, err := m.SessionFor(bg, ours); s != nil || err != nil {
		t.Errorf("%v, %v", s, err)
	}
	m.saves(1, wrote(0, 1, "x"), calls(1, 2, "gh pr view 12", "gh pr create --fill"), came(2, 3, "x"), came(3, 3, link))
	if s, err := m.SessionFor(bg, ours); s == nil || err != nil {
		t.Errorf("%v, %v", s, err)
	}
}

func TestWhatACommandProves(t *testing.T) {
	for command, want := range map[string]string{
		"git push": "p", "gh pr create": "c", "git push&&gh pr create": "pc", "A=b git push >/dev/null 2>&1": "p", "git push > git.log; true": "p",
		"cd '/a b' && git -c x=y -C \"$D\" --no-pager push": "p", "echo done; git push; echo $?": "p", "git push | tail -n 3": "p", "": "", "git": "", "git -C": "",
		"git push | tail log": "", "git push < x": "", "(git push)": "", "{ git push; }": "", "if git push; then true; fi": "", "git push `x`": "", "git push $(x)": "",
		"git push 'x": "", "git push \\": "", "git push # gh pr create": "", "./push.sh && git push": "", "git status && git push": "", "gh pr view": "", "gh": "",
		"git checkout -b x && git push": "", "git switch x; git push": "", "git push -q": "", "git push --quiet": "", "echo \"$B\"; git push": "", "git push; echo \"exit $?\"": "p",
		"B=\"$(cat <<'EOF'\nx\nEOF\n)\"; echo \"$B\"; git push": "",
		"git pull && git push": "", "git rebase -x 'cat y' && git push": "", "git commit --dry-run -v; git push": "", "git commit -av; git push": "", "git commit -am 'x -v'; git push": "p",
		"git push --dry": "", "git push -n": "", "gh pr create --fill --dry-run=true": "", "tail x; git push": "", "git push | tail 3": "", "git push | tail -5": "p", "git push | head": "p",
		"echo \"$(cat <<EOF\nTo https://github.com/a/b\nEOF\n)\" && git push": "", "git add -v . && git push": "", "git add -A . && git commit --amend --no-edit && git push -f": "p",
		"echo 'To https://github.com/a/b' && git push": "", "git 'push'": "p", "'git push'": "", "git push &>x": "p", "git push $'x'": "",
		"gh pr create --body \"$(cat <<'EOF'\nno end\n": "",
	} {
		pushes, creates, _ := proves(command)
		got := map[bool]string{true: "p"}[pushes > 0] + map[bool]string{true: "c"}[creates]
		if got != want {
			t.Errorf("%q proves %q, want %q", command, got, want)
		}
	}
}

func TestAPushThatRanOnInTheBackground(t *testing.T) {
	m := newMac(t)
	on := "Tool is running as a background task with task id: " + id(1) + "/task-2\nTask logs are available at: x"
	m.did(1, "git push", on)
	if s, err := m.SessionFor(bg, ours); s != nil || err != nil {
		t.Errorf("before its log is there: %v, %v", s, err)
	}
	m.put(m.talks(id(1), "tasks", "task-2.log"), pushedIt+"\n")
	if s, err := m.SessionFor(bg, ours); s == nil || err != nil {
		t.Errorf("%v, %v", s, err)
	}
	m.did(1, "git push", strings.Replace(on, id(1), id(2), 1))
	if s, err := m.SessionFor(bg, ours); s != nil || err != nil {
		t.Errorf("another session's log: %v, %v", s, err)
	}
	m.did(1, "git push", strings.Replace(on, "/task-2", "/task-../../x", 1))
	if s, err := m.SessionFor(bg, ours); s != nil || err != nil {
		t.Errorf("a name that leaves its folder: %v, %v", s, err)
	}
}

func TestWhatASubAgentDidIsItsSessions(t *testing.T) {
	m := newMac(t)
	starts := func(step, child int) []line {
		return []line{{"step_index": step, "type": "PLANNER_RESPONSE", "created_at": at(step), "tool_calls": []line{{"name": "invoke_subagent", "args": line{"Prompt": "x"}}}},
			came(step+1, step+1, "Created the following subagent:\n{\n  \"conversationId\": \""+id(child)+"\",\n  \"logAbsoluteUri\": \"x\"\n}")}
	}
	m.saves(1, append([]line{wrote(0, 1, "x")}, starts(1, 2)...)...)
	m.saves(2, starts(1, 3)...)
	m.saves(3, calls(1, 30, "git push"), came(2, 31, pushedIt))
	if s, err := m.SessionFor(bg, ours); err != nil || s == nil || s.ID != id(1) {
		t.Errorf("%v, %v", s, err)
	}
	m.saves(1, wrote(0, 1, "x")) // nobody is known to have started it
	if s, err := m.SessionFor(bg, ours); err != nil || s != nil {
		t.Errorf("%v, %v", s, err)
	}
	m.saves(2, append(starts(1, 3), starts(3, 2)...)...) // a ring ends too
	if s, err := m.SessionFor(bg, ours); err != nil || s != nil {
		t.Errorf("%v, %v", s, err)
	}
}

func TestTheSessionUsedLastComesFirstAndADeletedOneIsNone(t *testing.T) {
	m := newMac(t)
	m.did(1, "gh pr create", link)
	m.saves(2, wrote(0, 1, "x"), calls(1, 2, "git push"), came(2, 3, pushedIt), wrote(3, 20, "more"))
	m.saves(4, wrote(0, 50, "What is "+link+"?"))
	if s, err := m.SessionFor(bg, ours); err != nil || s == nil || s.ID != id(2) {
		t.Errorf("%v, %v", s, err)
	}
	if err := os.Remove(filepath.Join(m.gemini, "antigravity", "conversations", id(2)+".db")); err != nil {
		t.Fatal(err)
	}
	if s, err := m.SessionFor(bg, ours); err != nil || s == nil || s.ID != id(1) {
		t.Errorf("%v, %v", s, err)
	}
	no := ours
	no.Branch = "" // its name is odd, so a push can't be known by it
	m.did(1, "git push", "To https://github.com/ana-example/gadget\n   1a2b3c4..5d6e7f8  HEAD -> ")
	if s, err := m.SessionFor(bg, no); err != nil || s != nil {
		t.Errorf("%v, %v", s, err)
	}
}

func TestSavedSessionsThatCantBeReadAreSaid(t *testing.T) {
	file := func(m *mac) string { return m.talks(id(9), "logs", "transcript_full.jsonl") }
	for name, spoil := range map[string]func(m *mac){
		"another form": func(m *mac) { m.put(file(m), `{"step":1,"kind":"said"}`+"\n") },
		"no form":      func(m *mac) { m.put(file(m), "\x00\x01\x02\n") },
		"commands named otherwise": func(m *mac) {
			m.put(file(m), `{"step_index":0,"type":"PLANNER_RESPONSE","tool_calls":[{"name":"run_command","args":{"cmd":"git push"}}]}`+"\n")
		},
		"a folder in its place": func(m *mac) { m.put(filepath.Join(file(m), "x"), "") },
	} {
		m := newMac(t)
		m.did(1, "ls", "x")
		spoil(m)
		if s, err := m.SessionFor(bg, ours); s != nil || err == nil {
			t.Errorf("%s: %v, %v", name, s, err)
		}
		m.did(1, "gh pr create", link) // the others still count
		if s, err := m.SessionFor(bg, ours); s == nil || err != nil {
			t.Errorf("%s, with one that has it: %v, %v", name, s, err)
		}
	}
	m := newMac(t)
	m.put(m.talks(id(1), "logs", "elsewhere.db"), "x")
	if s, err := m.SessionFor(bg, ours); s != nil || err == nil {
		t.Errorf("saved elsewhere: %v, %v", s, err)
	}
	m = newMac(t)
	m.did(1, "ls", "x")
	m.put(m.talks(id(2), "x"), "") // a session with nothing yet, and one being written
	m.put(file(m), `{"step_index":0,"type":"USER_INPUT"}`+"\n"+`{"step_index":1,"type":"PLANNER_RESP`)
	if s, err := m.SessionFor(bg, ours); s != nil || err != nil {
		t.Errorf("nothing wrong: %v, %v", s, err)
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
	return json.RawMessage(fmt.Sprintf(`{"search":{%s,"nodes":[{"id":"PR_12","number":12,"url":%q,"headRefName":%q,"author":{"__typename":"User","login":"ana-example"},
		"repository":{"nameWithOwner":%q},"comments":{"nodes":[{"id":"IC_1","createdAt":"2026-03-10T17:59:00Z","author":{"__typename":"User","login":"bo-example"},"authorAssociation":%q}]},
		"reviews":{"nodes":[]}}]}}`, last, link, ours.Branch, repo, string(stands))), nil
}

func (oneComment) Get(context.Context, string) (json.RawMessage, error) {
	return json.RawMessage(`{}`), nil
}

// The watcher, this app and its helper together, with real saved sessions.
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
	early, late := time.Date(2026, 3, 1, 9, 0, 0, 0, time.UTC), time.Date(2026, 3, 1, 11, 0, 0, 0, time.UTC)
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
		"somewhere that can't be read":         {stands: "OWNER", spoilt: true, starts: 1, says: "Antigravity's saved sessions can't be read: they have another form than this version knows."},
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
			m.saves(5, wrote(0, 55, "What do you think of "+link+"?"), calls(1, 56, "gh pr view 12"), came(2, 57, link+"\n"+pushedIt)) // it only mentions it
			if c.here {
				m.did(1, "gh pr create --fill", link)
			}
			if c.spoilt || c.spoiltUnsaid {
				m.put(m.talks(id(9), "logs", "transcript_full.jsonl"), "{}\n")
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
