package eventwatch

import (
	"context"
	"errors"
	"slices"
	"strings"
	"testing"
	"time"
)

// wide is an app that can't hold a session to reading.
type wide struct{ *desk }

func (wide) CannotLimit() string { return "Other can't hold a session to reading" }

func (d wide) Start(ctx context.Context, j Job) error {
	if j.ReadOnly {
		return errors.New("it can't be held to reading")
	}
	return d.desk.Start(ctx, j)
}

const insteadLine = "Other can't hold a session to reading, so what only reads opens in Claude instead."

// twoApps has the made-up list with GitHub set to the second app.
func twoApps(t *testing.T) (*watcher, *desk) {
	w := newWatcher(t, strings.Replace(readFile(t, "testdata/watch.yaml"), "github: claude", "github: other", 1))
	other := &desk{sessions: map[string]*Session{}}
	w.o.Apps["other"] = wide{other}
	w.o.Now = noon.Add(-soon)
	w.check()
	return w, other
}

// Each kind opens in the app its list sets, with the prompts it has in the other one.
// Only what must read opens elsewhere where that app can't see to it.
func TestEveryEventOpensInTheAppSetForIt(t *testing.T) {
	all, ending := cases(t)
	changing := 0
	for _, c := range all {
		if c.Do != "start" {
			continue
		}
		w, other := twoApps(t)
		w.answers = c.Answers
		r := w.later(soon)
		in, not, name := other, w.desk, "other"
		if c.ReadOnly {
			in, not, name = w.desk, other, "claude"
		} else {
			changing++
		}
		if len(in.started) != 1 || len(not.started)+len(w.woke)+len(other.woke) != 0 {
			t.Fatalf("%s: %q started in Claude and %q in the other", c.Case, w.names(), other.names())
		}
		if j := in.started[0]; j.App != name || j.ReadOnly != c.ReadOnly || j.Name != c.Name || j.Prompt != strings.TrimSpace(c.Prompt)+"\n\n"+strings.TrimSpace(ending) {
			t.Errorf("%s: %s got %+v", c.Case, name, j)
		}
		if strings.Contains(r.Line(), insteadLine) != c.ReadOnly || len(r.Waiting) != 0 {
			t.Errorf("%s: the log says %q", c.Case, r.Line())
		}
		w.later(soon)
		if len(w.started)+len(other.started) != 1 {
			t.Errorf("%s: it was handed over again", c.Case)
		}
	}
	if changing < 2 {
		t.Errorf("only %d of the cases change code", changing)
	}
}

func TestADryRunShowsTheAppItWouldOpenIn(t *testing.T) {
	all, _ := cases(t)
	for _, c := range all {
		if c.Do != "start" {
			continue
		}
		w, other := twoApps(t)
		w.answers, w.o.DryRun = c.Answers, true
		r := w.later(soon)
		want := map[bool]string{true: "claude", false: "other"}[c.ReadOnly]
		if len(r.Planned) == 0 || r.Planned[len(r.Planned)-1].Job.App != want || len(w.started)+len(other.started) != 0 {
			t.Errorf("%s: planned %+v", c.Case, r.Planned)
		}
	}
}

func TestWithNoAppThatCanLimitItWhatOnlyReadsWaits(t *testing.T) {
	w, other := twoApps(t)
	delete(w.o.Apps, "claude")
	all, _ := cases(t)
	for _, c := range all {
		if c.Do == "start" && c.ReadOnly {
			w.answers = c.Answers
			break
		}
	}
	if r := w.later(soon); len(r.Waiting) != 1 || len(other.started) != 0 || !strings.Contains(r.Line(), "can't be held to reading") {
		t.Errorf("the log says %q", r.Line())
	}
}

// The pull request's session can be in either app, in both or in neither, whichever
// app new sessions open in.
func TestTheSessionThatHasThePullRequestIsWokenInItsOwnApp(t *testing.T) {
	all, _ := cases(t)
	const link = "https://github.com/some-team/engine/pull/61"
	for _, c := range all {
		if c.Do != "wake" {
			continue
		}
		for _, x := range []struct {
			in     string
			claude *Session
			other  *Session
			wokeIn string
		}{
			{"Claude", &Session{ID: "a", LastUsed: noon}, nil, "claude"},
			{"the other", nil, &Session{ID: "b", LastUsed: noon}, "other"},
			{"both, Claude last", &Session{ID: "a", LastUsed: noon}, &Session{ID: "b", LastUsed: noon.Add(-time.Hour)}, "claude"},
			{"both, the other last", &Session{ID: "a", LastUsed: noon.Add(-time.Hour)}, &Session{ID: "b", LastUsed: noon}, "other"},
			{"neither", nil, nil, ""},
		} {
			w, other := twoApps(t)
			w.answers, w.sessions[link], other.sessions[link] = c.Answers, x.claude, x.other
			w.later(soon)
			woke := map[string]int{"claude": len(w.woke), "other": len(other.woke)}
			started := len(w.started) + len(other.started)
			if x.wokeIn == "" {
				if started != 1 || len(w.started) != 1 || woke["claude"]+woke["other"] != 0 {
					t.Errorf("%s, in %s: started %d, woke %v", c.Case, x.in, started, woke)
				}
			} else if woke[x.wokeIn] != 1 || woke["claude"]+woke["other"] != 1 || started != 0 {
				t.Errorf("%s, in %s: started %d, woke %v", c.Case, x.in, started, woke)
			}
		}
	}
}

// scripts/test_agentmwatch.py holds these lines to plain English.
func TestTheLogLinesAboutBothApps(t *testing.T) {
	checked := func(r Report) string {
		r.Lists, r.Repositories, r.New = 1, 18, 1
		return r.Line()
	}
	red := "gadget: Nightly build failed on main"
	got := []string{
		checked(Report{Waiting: []Waiting{{Name: red, Why: "AgentM Watch is off in Antigravity"}}}),
		checked(Report{Waiting: []Waiting{{Name: red, Why: "the Antigravity app isn't open"}}}),
		checked(Report{Started: []string{"gadget: bo-example opened a pull request"},
			Problems: []string{"Antigravity can't hold a session to reading, so what only reads opens in Claude instead."}}),
	}
	if want := strings.Split(strings.TrimSpace(readFile(t, "testdata/log-lines-both-apps.txt")), "\n"); !slices.Equal(got, want) {
		t.Errorf("the lines are\n%s", strings.Join(got, "\n"))
	}
}

// A repository's own files speak to a session, and nothing limits one in the other app.
func TestAJobThatChangesSomebodyElsesRepositoryOpensInClaude(t *testing.T) {
	e := &Event{Name: "x", Kind: kindGitHub, Start: &Start{Prompt: "p", Name: "x", ReadOnly: new(bool)}, list: &List{Apps: map[string]string{kindGitHub: "other"}, Prompts: map[string]string{"p": "x"}}}
	for repo, want := range map[string]string{"Ana-Example/gadget": "other", "some-team/engine": "claude"} {
		c := &check{Options: Options{Apps: map[string]App{"claude": &desk{}, "other": wide{&desk{}}}}, state: &state{}, login: "ana-example"}
		g := &group{items: []found{{event: e, repo: repo}}}
		if got := c.starts(g).App; got != want || (len(c.report.Problems) == 0) != (want == "other") {
			t.Errorf("%s opens in %s, and the log says %q", repo, got, c.report.Problems)
		}
	}
}
