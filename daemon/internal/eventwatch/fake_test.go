package eventwatch

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"
)

// Every name here is made up: the account is ana-example, and it owns
// ana-example/gadget.
const (
	me     = "ana-example"
	gadget = "ana-example/gadget"
)

var noon = time.Date(2026, 3, 10, 18, 0, 0, 0, time.UTC)

type m = map[string]any

func ago(d time.Duration) string { return noon.Add(-d).Format(time.RFC3339) }

// github answers from what a test put in it, by question. A question nothing was
// put in for finds nothing.
type github struct {
	t       *testing.T
	mu      sync.Mutex
	answers map[string]any
	fail    map[string]error
	asked   []string
	searchs []string // the searches as sent, with their dates
	fields  string   // what the last search asked for
}

func newGitHub(t *testing.T) *github {
	return &github{t: t, answers: map[string]any{}, fail: map[string]error{}}
}

var dated = regexp.MustCompile(` updated:>=\S+`)

func (g *github) Query(_ context.Context, query string, vars map[string]any) (json.RawMessage, error) {
	after, _ := vars["after"].(string)
	if after != "" {
		after = " after " + after
	}
	switch {
	case strings.Contains(query, "{viewer{"):
		return g.answer("repositories"+after, owned(repo(gadget)))
	case strings.Contains(query, "pullRequests("):
		return g.answer(fmt.Sprintf("pulls %s/%s%s", vars["owner"], vars["name"], after), pulls())
	case strings.Contains(query, "search("):
		q := vars["q"].(string)
		g.fields = query
		g.searchs = append(g.searchs, q)
		return g.answer("search "+dated.ReplaceAllString(q, "")+after, results())
	case strings.Contains(query, "comments("), strings.Contains(query, "reviews("):
		kind := "comments"
		if strings.Contains(query, "reviews(") {
			kind = "reviews"
		}
		return g.answer(fmt.Sprintf("%s %s%s", kind, vars["id"], after), nil)
	case strings.Contains(query, "node("):
		return g.answer(fmt.Sprintf("checks %s after %s", vars["id"], vars["checks"]), nil)
	}
	g.t.Fatalf("a question nobody expected: %s", query)
	return nil, nil
}

func (g *github) Get(_ context.Context, path string) (json.RawMessage, error) {
	if strings.HasSuffix(path, "/actions/workflows?per_page=100") {
		return g.answer(path, m{"workflows": []any{}})
	}
	return g.answer(path, m{"workflow_runs": []any{}})
}

func (g *github) answer(key string, otherwise any) (json.RawMessage, error) {
	g.mu.Lock()
	defer g.mu.Unlock()
	g.asked = append(g.asked, key)
	if err := g.fail[key]; err != nil {
		return nil, err
	}
	a, ok := g.answers[key]
	if !ok {
		a = otherwise
	}
	raw, err := json.Marshal(a)
	if err != nil {
		g.t.Fatal(err)
	}
	return raw, nil
}

var lastPage = m{"hasNextPage": false, "endCursor": nil}

func repo(name string) m {
	owner, _, _ := strings.Cut(name, "/")
	return m{"nameWithOwner": name, "isFork": false, "isArchived": false, "owner": m{"login": owner}, "defaultBranchRef": m{"name": "main"}}
}

func with(x m, more m) m {
	for k, v := range more {
		x[k] = v
	}
	return x
}

func owned(repos ...any) m {
	return m{"viewer": m{"login": me, "repositories": m{"pageInfo": lastPage, "nodes": repos}}}
}

func pulls(prs ...any) m {
	return m{"repository": m{"pullRequests": m{"pageInfo": lastPage, "nodes": prs}}}
}

func results(prs ...any) m { return m{"search": m{"pageInfo": lastPage, "nodes": prs}} }

func human(login string) m { return m{"__typename": "User", "login": login} }
func bot(login string) m   { return m{"__typename": "Bot", "login": login} }

// pull is an open pull request in gadget, two days old. Its checks are done unless
// one says it is running.
func pull(number int, by m, checks ...any) m {
	return m{"id": fmt.Sprintf("PR_%d", number), "number": number, "url": fmt.Sprintf("https://github.com/%s/pull/%d", gadget, number),
		"createdAt": ago(48 * time.Hour), "isInMergeQueue": false, "autoMergeRequest": nil, "headRefName": "topic", "author": by,
		"commits": m{"nodes": []any{m{"commit": m{"committedDate": ago(48 * time.Hour),
			"statusCheckRollup": m{"contexts": m{"pageInfo": lastPage, "nodes": checks}}}}}}}
}

func checkRun(name, conclusion string) m {
	c := m{"name": name, "status": "COMPLETED", "conclusion": conclusion, "startedAt": ago(47 * time.Hour), "completedAt": ago(46 * time.Hour)}
	if conclusion == "" {
		c["status"], c["conclusion"], c["completedAt"] = "IN_PROGRESS", nil, nil
	}
	return c
}

// elsewhere is a pull request a search finds, in somebody's repository.
func elsewhere(number int, by m, comments ...any) m {
	return m{"id": fmt.Sprintf("PR_%d", number), "number": number, "url": fmt.Sprintf("https://github.com/some-team/engine/pull/%d", number),
		"createdAt": ago(48 * time.Hour), "headRefName": "topic", "author": by, "repository": m{"nameWithOwner": "some-team/engine"},
		"comments": m{"nodes": comments}, "reviews": m{"nodes": []any{}}}
}

// comment is by somebody with access to the repository, and strange by somebody without.
func comment(id string, by m, at string) m {
	return m{"id": id, "createdAt": at, "author": by, "authorAssociation": "COLLABORATOR"}
}

func strange(id string, by m, at string) m {
	return with(comment(id, by, at), m{"authorAssociation": "NONE"})
}

const (
	workflowsPath = "repos/" + gadget + "/actions/workflows?per_page=100"
	runsPath      = "repos/" + gadget + "/actions/runs?status=completed&per_page=100&branch=main"
	mineSearch    = "search is:pr author:" + me
)

func workflows(names ...string) m {
	var all []any
	for i, n := range names {
		all = append(all, m{"id": i + 1, "name": n, "state": "active"})
	}
	return m{"workflows": all}
}

func workflowRun(workflow, number int, conclusion string) m {
	id := workflow*1000 + number
	return m{"id": id, "workflow_id": workflow, "run_number": number, "event": "push", "conclusion": conclusion,
		"html_url": fmt.Sprintf("https://github.com/%s/actions/runs/%d", gadget, id), "created_at": ago(time.Hour), "head_repository": m{"full_name": gadget}}
}

func runs(all ...any) m { return m{"workflow_runs": all} }

// desk stands in for an app that opens sessions.
type desk struct {
	mu       sync.Mutex
	started  []Job
	woke     []Job
	wokeIDs  []string
	sessions map[string]*Session // by the pull request's link
	startErr error
	wakeErr  error
	findErr  error
	tookErr  error
	finding  func()    // while a session is being looked for
	during   func(Job) // while a session is being started or woken
	looked   int
	tidied   int
	tidyErr  error
}

func (d *desk) Start(_ context.Context, j Job) error {
	if d.during != nil {
		d.during(j)
	}
	d.mu.Lock()
	defer d.mu.Unlock()
	if d.startErr != nil {
		return d.startErr
	}
	d.started = append(d.started, j)
	return nil
}

func (d *desk) SessionFor(_ context.Context, pr PullRequest) (*Session, error) {
	d.looked++
	if d.finding != nil {
		d.finding()
	}
	return d.sessions[pr.Link], d.findErr
}

func (d *desk) Wake(_ context.Context, s Session, j Job) error {
	if d.during != nil {
		d.during(j)
	}
	if d.wakeErr != nil {
		return d.wakeErr
	}
	d.woke, d.wokeIDs = append(d.woke, j), append(d.wokeIDs, s.ID)
	return nil
}

func (d *desk) Took(_ context.Context, id string) (bool, error) {
	return slices.ContainsFunc(append(slices.Clone(d.started), d.woke...), func(j Job) bool { return j.ID == id }), d.tookErr
}

func (d *desk) Tidy(context.Context) error { d.tidied++; return d.tidyErr }

func (d *desk) names() (all []string) {
	for _, j := range d.started {
		all = append(all, j.Name)
	}
	return all
}

// watcher is one machine: its folder lasts from check to check.
type watcher struct {
	t *testing.T
	*github
	*desk
	o Options
}

func newWatcher(t *testing.T, lists ...string) *watcher {
	w := &watcher{t: t, github: newGitHub(t), desk: &desk{sessions: map[string]*Session{}}}
	w.o = Options{Home: filepath.Join(t.TempDir(), "watch"), Ask: w.github, Apps: map[string]App{"claude": w.desk}, Now: noon}
	for _, text := range lists {
		w.o.Lists = append(w.o.Lists, readList(t, text))
	}
	return w
}

func readList(t *testing.T, text string) *List {
	t.Helper()
	l, err := ReadList([]byte(text), []string{"claude", "other"})
	if err != nil {
		t.Fatal(err)
	}
	return l
}

func readFile(t *testing.T, path string) string {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return strings.ReplaceAll(string(raw), "\r\n", "\n")
}

// check runs one that must work.
func (w *watcher) check() Report {
	w.t.Helper()
	r, err := Check(context.Background(), w.o)
	if err != nil {
		w.t.Fatal(err)
	}
	return r
}

// later is a check half an hour on, or more.
func (w *watcher) later(d time.Duration) Report {
	w.t.Helper()
	w.o.Now = w.o.Now.Add(d)
	return w.check()
}

func (w *watcher) wantStarted(names ...string) {
	w.t.Helper()
	if got := w.names(); !slices.Equal(got, names) {
		w.t.Fatalf("started %q, want %q", got, names)
	}
}

const soon = 30 * time.Minute

// oneEvent is a list with one event in it.
func oneEvent(name, event string) string {
	return "format: 1\nname: " + name + "\napps: {github: claude}\nprompts:\n  go: Look at {repo}.\n  hey: Look again at {link}.\nevents:\n" + event
}

const (
	failingWorkflows = "  - {name: red, kind: github, find: failed-workflows, start: {prompt: go, name: \"{name} in {repository}\", read_only: false}}\n"
	saidOnMine       = "  - {name: said, kind: github, find: comments-on-my-pull-requests, wake: {prompt: hey}, start: {prompt: go, name: \"{person} on {number}\", read_only: true}}\n"
	redPulls         = "  - {name: red-pulls, kind: github, find: pull-request-checks, where: {author: people, checks: failed}, start: {prompt: go, name: \"red {number}\", read_only: true}}\n"
	stalePulls       = "  - {name: stale, kind: github, find: pull-request-checks, where: {author: people, checks: clear, waited: 24h, merges_itself: false}, start: {prompt: go, name: \"stale {number}\", read_only: true}}\n"
	openedPulls      = "  - {name: opened, kind: github, find: new-pull-requests, where: {author: people}, start: {prompt: go, name: \"opened {number}\", read_only: true}}\n"
)
