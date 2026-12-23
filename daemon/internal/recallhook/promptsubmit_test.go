package recallhook

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookgolden"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/index"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// prompted is one run of the prompt hook on a vault laid out as an install lays
// it: the memory in `agent/`, the projects beside it.
type prompted struct {
	vault, home string
	vars        map[string]string
	cwd         string
	search      Search
	asked       []Ask
}

func newPrompted(t *testing.T) *prompted {
	t.Helper()
	p := &prompted{vault: t.TempDir(), home: t.TempDir(), vars: map[string]string{}}
	p.cwd = p.home
	if err := os.MkdirAll(filepath.Join(p.vault, ".obsidian"), 0o755); err != nil {
		t.Fatal(err)
	}
	write(t, "", p.vault, "agent", "keep")
	return p
}

// answers has the search return these paths, best first, in a large vault.
func (p *prompted) answers(paths ...string) {
	p.search = func(context.Context, Ask) (Found, error) {
		f := Found{Hybrid: true, Documents: 1000, Root: p.vault}
		for i, path := range paths {
			f.Results = append(f.Results, index.Result{Path: path, Score: 0.03 - float64(i)/10000})
		}
		return f, nil
	}
}

func (p *prompted) note(t *testing.T, path, text string) string {
	t.Helper()
	write(t, text, p.vault, filepath.FromSlash(path))
	return path
}

func (p *prompted) say(t *testing.T, prompt string) (stdout, stderr string) {
	t.Helper()
	vars := map[string]string{"HOME": p.home, "AGENTM_HOME": repoRoot, "MEMORY_ROOT": filepath.Join(p.vault, "agent"),
		"AGENTM_STATE_DIR": filepath.Join(p.home, "state"), "RECALL_BUDGET_MS": "60000"}
	for k, v := range p.vars {
		vars[k] = v
	}
	hook := PromptSubmitHook(func(ctx context.Context, ask Ask) (Found, error) {
		p.asked = append(p.asked, ask)
		return p.search(ctx, ask)
	}, SearchBudget)
	payload, _ := json.Marshal(map[string]string{"session_id": "s", "cwd": p.cwd, "prompt": prompt})
	var out, errs bytes.Buffer
	if code := hookrt.Main(hook, nil, bytes.NewReader(payload), &out, &errs,
		hookrt.Env{Getenv: func(k string) string { return vars[k] }, Clock: june17}); code != 0 {
		t.Fatalf("exit %d: %s", code, errs.String())
	}
	return out.String(), errs.String()
}

func june17() time.Time { return time.Date(2026, 6, 17, 12, 0, 0, 0, time.UTC) }

// sentTo is the notes an output points at, in order.
func sentTo(stdout string) []string {
	var out []string
	for _, line := range strings.Split(stdout, "\n") {
		if strings.HasPrefix(line, "**") {
			out = append(out, strings.Split(line, "`")[1])
		}
	}
	return out
}

func has(t *testing.T, what, text string, parts ...string) {
	t.Helper()
	for _, part := range parts {
		if !strings.Contains(text, part) {
			t.Errorf("%s does not say %q:\n%s", what, part, text)
		}
	}
}

func hasNot(t *testing.T, what, text string, parts ...string) {
	t.Helper()
	for _, part := range parts {
		if strings.Contains(text, part) {
			t.Errorf("%s says %q:\n%s", what, part, text)
		}
	}
}

func TestTheDatePhrases(t *testing.T) {
	var table struct {
		Now   time.Time
		Cases []struct {
			Prompt string
			Bound  []string
		}
	}
	if err := json.Unmarshal([]byte(read(t, repoRoot, "scripts", "fixtures", "date-phrases.json")), &table); err != nil {
		t.Fatal(err)
	}
	if len(table.Cases) < 50 {
		t.Fatalf("%d phrases in the table", len(table.Cases))
	}
	for _, c := range table.Cases {
		got, ok := dateBound(c.Prompt, table.Now)
		var want dates
		if c.Bound != nil {
			want = dates{c.Bound[0], c.Bound[1]}
		}
		if ok != (c.Bound != nil) || got != want {
			t.Errorf("%q: %+v %v, want %v", c.Prompt, got, ok, c.Bound)
		}
	}
}

// Python reads the first four digits here as a year. Its scripts stay as they
// are, so these two are not in the table both sides answer.
func TestALongerNumberIsNotAYear(t *testing.T) {
	now := time.Date(2026, 6, 17, 12, 0, 0, 0, time.UTC)
	for prompt, want := range map[string]dates{
		"in may 10000 users signed up":  {after: "2026-05-01", before: "2026-06-01"},
		"since march 30000 rows failed": {after: "2026-03-01"},
	} {
		if got, ok := dateBound(prompt, now); !ok || got != want {
			t.Errorf("%q: %+v %v, want %+v", prompt, got, ok, want)
		}
	}
}

func TestQueryTerms(t *testing.T) {
	for prompt, want := range map[string]string{
		"What is the protocol for widget alignment?": "protocol widget alignment",
		"yes":                              "yes",
		"ok do it":                         "",
		"fix the CI gate, the gate is red": "fix gate red",
		"one two three four five six seven eight nine":   "one two three four five six",
		"caf\u00e9 WIDGET v2 task-214":                   "caf widget task 214",
		"\u0130stanbul trip":                             "stanbul trip",
		"what did we do last week today yesterday about": "",
	} {
		if got := queryTerms(prompt); got != want {
			t.Errorf("%q: %q, want %q", prompt, got, want)
		}
	}
}

func TestOnlyAPromptThatOpensWithAMarkerIsAMachines(t *testing.T) {
	for prompt, want := range map[string]string{
		"<task-notification>\n<id>3</id>":                      "<task-notification>",
		"  \n<command-name>/plan</command-name>":               "<command-name>",
		"<system-reminder kind=\"x\">":                         "<system-reminder>",
		"[SYSTEM NOTIFICATION - NOT USER INPUT]\nhello":        "[SYSTEM NOTIFICATION - NOT USER INPUT]",
		"<task-notification id=\"7\">done</task-notification>": "<task-notification>",
		"<local-command-stdout>On branch main":                 "<local-command-stdout>",
		"<local-command-caveat>Caveat: the messages":           "<local-command-caveat>",
		"<command-message>clear</command-message>":             "<command-message>",
		"<command-args></command-args>":                        "<command-args>",
		"":                                                     "",
		"   \n\t  ":                                            "",
		"</task-notification> is left over":                    "",
		"<task-notification-format> is what I want":            "",
		"<3 this refactor":                                     "",
		"why does task-notification traffic hit us":            "",
		"why does <task-notification> fire so often":           "",
		"<task-notifications> is not the tag":                  "",
		"the [SYSTEM NOTIFICATION - NOT USER INPUT] line":      "",
	} {
		if got := machineMarker(prompt); got != want {
			t.Errorf("%q: %q, want %q", prompt, got, want)
		}
	}
}

func TestADroppedHitGivesItsPlaceToTheNext(t *testing.T) {
	p := newPrompted(t)
	trace := p.note(t, "agent/memory/episodic/trace.md", "---\nkind: session-trace\ntouched: ["+strings.Repeat("x, ", 9000)+"]\n---\nWidget.\n")
	p.answers(
		p.note(t, "agent/memory/_inbox/a.md", "In."),
		p.note(t, "agent/desk/scratch/b.md", "Scratch."),
		p.note(t, "agent/.trash/c.md", "Hidden."),
		"agent/memory/semantic/gone.md",
		p.note(t, "agent/memory/_always-load/pen.md", "Sent at the start."),
		trace,
		p.note(t, "agent/memory/semantic/one.md", "---\ntype: fix\n---\nOne."),
		p.note(t, "projects/demo/two.md", "---\nkind: report\n---\nTwo."),
		p.note(t, "Home/three.md", "Three."),
	)
	out, errs := p.say(t, "widget alignment")
	want := []string{"memory/semantic/one.md", "../projects/demo/two.md", "../Home/three.md"}
	if got := sentTo(out); !slices.Equal(got, want) {
		t.Fatalf("sent %v, want %v\n%s", got, want, errs)
	}
	has(t, "a card, whose kind is its type", out, "### one (kind: fix, score=0.03 daemon-hybrid, space: memory)")
	has(t, "a project's note", out, "### two (kind: report, score=0.03 daemon-hybrid, space: projects)")
	has(t, "the note outside the memory", out, "### three (score=0.03 daemon-hybrid, space: Home, outside the memory root)")
	if strings.Count(out, "outside the memory root") != 1 {
		t.Errorf("a project's note is part of the memory:\n%s", out)
	}

	// The same prompt again has nothing new to send.
	if out, errs = p.say(t, "widget alignment"); out != "" {
		t.Errorf("sent again:\n%s", out)
	}
	has(t, "the second line", errs, "Loaded 0 relevant entries: (none) (engine: daemon, ")
	hasNot(t, "the second line", errs, "NOTHING WAS SEARCHED")

	// A date admits a trace.
	if out, _ = p.say(t, "widget alignment last week"); !slices.Equal(sentTo(out), []string{"memory/episodic/trace.md"}) {
		t.Errorf("a dated prompt was sent %v", sentTo(out))
	}
	if a := p.asked[2]; a.After != "2026-06-08" || a.Before != "2026-06-15" {
		t.Errorf("the search was asked for %q to %q", a.After, a.Before)
	}
}

func TestATraceIsToldByItsOwnKind(t *testing.T) {
	for text, want := range map[string]bool{
		"---\nkind: session-trace\n---\n":                                     true,
		"---\r\ntitle: x\r\nkind: \"session-trace\"\r\n---\r\n":               true,
		"---\nsummary: |\n  kind: decision\nkind: session-trace\n---\n":       true,
		"---\nsummary: |\n  kind: session-trace\nkind: design\n---\n":         false,
		"---\ntitle: x\n---\nkind: session-trace\n":                           false,
		"kind: session-trace\n":                                               false,
		"---\n" + strings.Repeat("a: b\n", 60) + "kind: session-trace\n---\n": false,
		"---\n" + strings.Repeat("a: b\n", 59) + "kind: session-trace\n---\n": true,
	} {
		path := write(t, text, t.TempDir(), "a.md")
		if got := isSessionTrace(path); got != want {
			t.Errorf("%q: %v, want %v", pytext.Head(text, 60), got, want)
		}
	}
}

// One endless line must not hold the prompt up, nor be read into memory whole.
func TestAnEndlessFirstLineIsNotReadToItsEnd(t *testing.T) {
	path := filepath.Join(t.TempDir(), "a.md")
	f, err := os.Create(path)
	if err != nil {
		t.Fatal(err)
	}
	// A hole: 64 GB to a reader and nothing on the disk.
	err = f.Truncate(64 << 30)
	f.Close()
	if err != nil {
		t.Skip("no sparse files here:", err)
	}
	done := make(chan bool, 1)
	go func() { done <- isSessionTrace(path) }()
	select {
	case got := <-done:
		if got {
			t.Error("a hole is a trace")
		}
	case <-time.After(5 * time.Second):
		t.Fatal("still reading")
	}
}

func TestTheLookForNotesStopsAtTheDeadline(t *testing.T) {
	dir := t.TempDir()
	write(t, "x", dir, "a", "one.md")
	if !holdsNotes(dir, time.Now().Add(time.Hour)) {
		t.Error("found no note")
	}
	if holdsNotes(dir, time.Now().Add(-time.Second)) {
		t.Error("looked past the deadline")
	}
	link := filepath.Join(t.TempDir(), "link")
	if err := os.Symlink(dir, link); err != nil {
		t.Skip("no links here:", err)
	}
	if !holdsNotes(link, time.Now().Add(time.Hour)) {
		t.Error("found no note through a link")
	}
}

func TestAtMostFiveNotesAreSent(t *testing.T) {
	p := newPrompted(t)
	var paths []string
	for i := range 9 {
		paths = append(paths, p.note(t, fmt.Sprintf("agent/memory/semantic/n%d.md", i), "Body."))
	}
	p.answers(paths...)
	out, _ := p.say(t, "widget alignment")
	if got := sentTo(out); len(got) != 5 || got[4] != "memory/semantic/n4.md" {
		t.Fatalf("sent %v", got)
	}
	if p.asked[0].K != 10 {
		t.Errorf("asked for %d, want twice the five", p.asked[0].K)
	}
}

// A note deleted since the index was built does not use up a place.
func TestAMissingNoteGivesUpItsPlace(t *testing.T) {
	p := newPrompted(t)
	paths := []string{"agent/memory/semantic/gone.md"}
	for i := range 5 {
		paths = append(paths, p.note(t, fmt.Sprintf("agent/memory/semantic/n%d.md", i), "Body."))
	}
	p.answers(paths...)
	if out, _ := p.say(t, "widget alignment"); len(sentTo(out)) != 5 {
		t.Fatalf("sent %v", sentTo(out))
	}
}

// Past the cap, only what the session was really given counts as sent.
func TestAPointerTheCapCutIsNotRememberedAsSent(t *testing.T) {
	p := newPrompted(t)
	var paths []string
	for i := range 5 {
		paths = append(paths, p.note(t, fmt.Sprintf("agent/memory/semantic/n%d.md", i),
			"---\ntags: ["+strings.Repeat("a tag, ", 500)+"]\n---\nBody."))
	}
	p.answers(paths...)
	out, _ := p.say(t, "widget alignment")
	first := sentTo(out)
	if len(out) > 9_000 || len(first) == 0 || len(first) == 5 {
		t.Fatalf("%d characters with %v", len(out), first)
	}
	out, _ = p.say(t, "widget alignment")
	if got := sentTo(out); len(got) == 0 || got[0] != fmt.Sprintf("memory/semantic/n%d.md", len(first)) {
		t.Errorf("then sent %v", got)
	}
}

func TestEachHostsCapCountsTheNewline(t *testing.T) {
	for host, c := range map[string]struct{ limit, others, othersTags int }{
		"claude-code": {9_000, 1, 4_000}, "antigravity": {40_000, 4, 7_900}} {
		limit := c.limit
		// The tags are the one part of a pointer nothing else shortens, and a
		// note's header is read for its first 8,192 characters.
		run := func(tags int) (int, string) {
			p := newPrompted(t)
			p.vars["AGENTM_HOST"] = host
			paths := []string{p.note(t, "agent/memory/semantic/last.md", "---\ntags: "+strings.Repeat("x", tags)+"\n---\nBody.")}
			for i := range c.others {
				paths = append(paths, p.note(t, fmt.Sprintf("agent/memory/semantic/n%d.md", i),
					"---\ntags: "+strings.Repeat("x", c.othersTags)+"\n---\nBody."))
			}
			p.answers(paths...)
			out, _ := p.say(t, "widget alignment")
			return pytext.Len(out), read(t, p.home, "state", "hook-delivery.jsonl")
		}
		small, _ := run(3000)
		fits := 3000 + limit - small
		if got, row := run(fits); got != limit || !strings.Contains(row, `"cut": false`) || !strings.Contains(row, `"host": "`+host+`"`) {
			t.Errorf("%s: an output that just fits is %d characters, recorded as %s", host, got, row)
		}
		if got, row := run(fits + 1); got >= limit || !strings.Contains(row, `"cut": true`) {
			t.Errorf("%s: one past it is %d characters, want it cut; recorded as %s", host, got, row)
		}
	}
}

// A map of the standing notes is a note like any other, and session start does
// not send it.
func TestAMapInTheRetiredPenIsServed(t *testing.T) {
	p := newPrompted(t)
	p.answers(p.note(t, "agent/memory/_always-load/moc-rules.md", "Map."), p.note(t, "agent/memory/_always-load/deep/x.md", "Deep."))
	if out, _ := p.say(t, "widget alignment"); len(sentTo(out)) != 2 {
		t.Errorf("sent %v", sentTo(out))
	}
}

// Where the memory holds its own projects, a `projects` folder beside it is
// one of the operator's.
func TestAProjectsFolderBesideAMemoryThatHasItsOwnIsOutside(t *testing.T) {
	p := newPrompted(t)
	p.answers(p.note(t, "projects/demo/two.md", "Two."), p.note(t, "agent/projects/demo/one.md", "One."))
	out, _ := p.say(t, "widget alignment")
	if len(sentTo(out)) != 2 || strings.Count(out, "outside the memory root") != 1 {
		t.Errorf("%s", out)
	}
}

func TestTheIndexsTitleAndSummaryComeFirst(t *testing.T) {
	p := newPrompted(t)
	path := p.note(t, "agent/memory/semantic/one.md", "---\ntitle: File title\nsummary: File summary.\n---\nBody.")
	p.search = func(context.Context, Ask) (Found, error) {
		return Found{SearchOutcome: index.SearchOutcome{Results: []index.Result{{Path: path, Score: 0.03, Title: "Index title", Summary: "Index summary."}}},
			Hybrid: true, Documents: 1000, Root: p.vault}, nil
	}
	out, _ := p.say(t, "widget alignment")
	has(t, "the pointer", out, "**Index title** ", " Index summary.")
}

func TestTheSearchIsAskedForTheWordsAndTheWholePrompt(t *testing.T) {
	p := newPrompted(t)
	p.answers()
	p.say(t, "What is the protocol for widget alignment?")
	if a := p.asked[0]; a.Terms != "protocol widget alignment" || a.Question != "What is the protocol for widget alignment?" {
		t.Errorf("asked for %q and %q", a.Terms, a.Question)
	}
}

func TestANarrowScopeLeavesTheOperatorsFoldersOut(t *testing.T) {
	p := newPrompted(t)
	p.vars["RECALL_DAEMON_SCOPE"] = "Memory-Root"
	p.answers(p.note(t, "Home/three.md", "Three."), p.note(t, "projects/demo/two.md", "Two."))
	out, errs := p.say(t, "widget alignment")
	if got := sentTo(out); !slices.Equal(got, []string{"../projects/demo/two.md"}) {
		t.Fatalf("sent %v", got)
	}
	has(t, "the line", errs, "scope=memory-root, terms: 'widget alignment')")
}

func TestTheFloorFollowsTheArmAndTheVaultsSize(t *testing.T) {
	for _, c := range []struct {
		name      string
		hybrid    bool
		documents int
		scale     string
		scores    []float64
		kept      int
	}{
		{"hybrid", true, 1000, "", []float64{0.0164, 0.0160, 0.0159}, 2},
		{"hybrid in a small vault", true, 3, "", []float64{0.0159}, 0},
		{"words", false, 1000, "", []float64{2.0, 1.99}, 1},
		{"words at the size limit", false, 25, "", []float64{1.99}, 0},
		{"words in a small vault", false, 24, "", []float64{1e-6}, 1},
		{"twice the floor", false, 1000, "2", []float64{4.0, 3.99}, 1},
		{"no floor", false, 1000, "0", []float64{0.1}, 1},
		{"not a number", false, 1000, "low", []float64{1.99}, 0},
	} {
		t.Run(c.name, func(t *testing.T) {
			p := newPrompted(t)
			p.vars["RECALL_SCORE_FLOOR_SCALE"] = c.scale
			f := Found{Hybrid: c.hybrid, Documents: c.documents, Root: p.vault}
			for i, s := range c.scores {
				f.Results = append(f.Results, index.Result{Score: s,
					Path: p.note(t, fmt.Sprintf("agent/memory/semantic/n%d.md", i), "Body.")})
			}
			p.search = func(context.Context, Ask) (Found, error) { return f, nil }
			out, errs := p.say(t, "widget alignment")
			if got := sentTo(out); len(got) != c.kept {
				t.Errorf("sent %v, want %d", got, c.kept)
			}
			if below := len(c.scores) - c.kept; below > 0 {
				has(t, "the line", errs, fmt.Sprintf("(%d below the score floor)", below))
			}
		})
	}
}

// The file decides what may be served, whatever the index still says of it.
func TestTheNoteItselfIsAskedBeforeItIsSent(t *testing.T) {
	p := newPrompted(t)
	code := filepath.Join(p.home, "code")
	write(t, "", code, "keep")
	write(t, "slug: clean\ncode_paths:\n  - "+code+"\nrecall_excludes:\n  - tainted\n", p.vault, "projects", "clean", "project.yaml")
	write(t, "slug: tainted\n", p.vault, "projects", "tainted", "project.yaml")
	write(t, "slug: secret\nrecall_cwd_match:\n  - /secret/\n", p.vault, "projects", "secret", "project.yaml")
	p.cwd = code
	p.answers(
		p.note(t, "agent/memory/semantic/retired.md", "---\nstatus: superseded\n---\nOld."),
		p.note(t, "agent/memory/semantic/labelled.md", "---\nproject: tainted\n---\nTheirs."),
		p.note(t, "projects/secret/plan.md", "Theirs."),
		p.note(t, "agent/memory/semantic/ok.md", "---\nkind: reference\ntags: [a, b]\ntitle: Fine\nsummary: What it says.\n---\nBody."),
	)
	out, errs := p.say(t, "widget alignment")
	has(t, "the pointer", out,
		"### ok (kind: reference, score=0.03 daemon-hybrid, space: memory, tags: [a, b])\n\n**Fine** \u2014 `memory/semantic/ok.md` \u2014 What it says.")
	if got := sentTo(out); len(got) != 1 {
		t.Errorf("sent %v", got)
	}
	// A project a folder rule walls is never named to a session outside it.
	has(t, "the line", errs, "(recall_excludes: tainted)")
	hasNot(t, "the line", errs, "secret")
	if a := p.asked[0]; a.Project != "clean" || !slices.Equal(a.Exclude, []string{"tainted", "secret"}) {
		t.Errorf("asked for project %q without %v", a.Project, a.Exclude)
	}
}

// Best first, and one that does not fit gives its room to a shorter one after it.
func TestThePointersThatFitTheTokenBudget(t *testing.T) {
	size := func(tokens int) string { return strings.Repeat("x", 4*tokens) }
	blocks := []string{size(40), size(50), size(20), size(30)}
	hits := []recalled{{slug: "a"}, {slug: "b"}, {slug: "c"}, {slug: "d"}}
	for budget, want := range map[int]string{-1: "abcd", 0: "abcd", 140: "abcd", 139: "abc", 100: "ab", 70: "ac", 19: ""} {
		gotBlocks, kept, omitted := fitTokens(blocks, hits, budget)
		got := ""
		for i, h := range kept {
			got += h.slug
			if gotBlocks[i] != blocks[strings.Index("abcd", h.slug)] {
				t.Errorf("budget %d: %s was sent another note's pointer", budget, h.slug)
			}
		}
		if got != want || len(gotBlocks) != len(kept) || omitted != 4-len(want) {
			t.Errorf("budget %d: kept %q in %d pointers and left out %d, want %q", budget, got, len(gotBlocks), omitted, want)
		}
	}
}

func TestAMissingIndexIsOneLineAndNothingElse(t *testing.T) {
	missing := func(context.Context, Ask) (Found, error) { return Found{}, ErrNoIndex }
	for name, search := range map[string]func(*prompted) Search{
		"no file": func(*prompted) Search { return missing },
		"nothing in it": func(p *prompted) Search {
			return func(context.Context, Ask) (Found, error) { return Found{Root: p.vault}, nil }
		},
	} {
		t.Run(name, func(t *testing.T) {
			p := newPrompted(t)
			p.note(t, "agent/memory/semantic/one.md", "One.")
			p.search = search(p)
			out, errs := p.say(t, "widget alignment")
			if errs != "" || strings.Count(out, "\n") != 1 || !strings.HasSuffix(out, "\n") {
				t.Fatalf("stdout %q, stderr %q", out, errs)
			}
			has(t, "the line", out, "no index yet", "agentmd reindex")
		})
	}
}

// An empty index is the truth about an empty vault.
func TestAnEmptyVaultIsNotAMissingIndex(t *testing.T) {
	p := newPrompted(t)
	p.search = func(context.Context, Ask) (Found, error) { return Found{Root: p.vault}, nil }
	out, errs := p.say(t, "widget alignment")
	if out != "" {
		t.Errorf("printed %q", out)
	}
	has(t, "the line", errs, "Loaded 0 relevant entries: (none) (engine: daemon, ")
}

func TestASearchThatDoesNotAnswerIsSaidToBeThat(t *testing.T) {
	for _, c := range []struct {
		name, budget, prompt, says string
		search                     Search
	}{
		{"too slow", "80", "widget alignment", "(engine: none \u2014 search declined: the search did not answer within ",
			func(ctx context.Context, _ Ask) (Found, error) {
				time.Sleep(3 * time.Second) // deaf to ctx, as a wedged database is
				return Found{}, ctx.Err()
			}},
		{"an error", "60000", "widget alignment", "search declined: the file is not a database)",
			func(context.Context, Ask) (Found, error) { return Found{}, errors.New("the file is not a database") }},
		{"an error with results", "60000", "widget alignment", "search declined: the count failed)",
			func(context.Context, Ask) (Found, error) {
				return Found{SearchOutcome: index.SearchOutcome{Results: []index.Result{{Path: "agent/keep", Score: 1}}}, Hybrid: true, Documents: 1000},
					errors.New("the count failed")
			}},
		{"a panic", "60000", "widget alignment", "search declined: the search failed: boom)",
			func(context.Context, Ask) (Found, error) { panic("boom") }},
		{"no time", "0", "widget alignment", "search declined: the time budget was spent before the search began)", nil},
	} {
		t.Run(c.name, func(t *testing.T) {
			p := newPrompted(t)
			p.vars["RECALL_BUDGET_MS"] = c.budget
			p.search = c.search
			started := time.Now()
			out, errs := p.say(t, c.prompt)
			if took := time.Since(started); took > 2*time.Second {
				t.Errorf("took %s", took)
			}
			if out != "" {
				t.Errorf("printed %q", out)
			}
			has(t, "the line", errs, "[memory-recall-prompt-submit] Loaded 0 relevant entries: (none) (engine: none", c.says, "NOTHING WAS SEARCHED")
		})
	}
}

func TestAPromptWithNoWordsAsksNothing(t *testing.T) {
	p := newPrompted(t)
	out, errs := p.say(t, "ok, do it")
	if out != "" || len(p.asked) != 0 {
		t.Errorf("printed %q after %d searches", out, len(p.asked))
	}
	has(t, "the line", errs, "(engine: none \u2014 search declined: prompt carried no content words to search for)")
	hasNot(t, "the line", errs, "NOTHING WAS SEARCHED")
}

func TestTheSearchGetsItsShareOfTheTime(t *testing.T) {
	p := newPrompted(t)
	p.answers()
	p.say(t, "widget alignment")
	if got := p.asked[0].VectorMS; got != 300 {
		t.Errorf("the vector was given %dms, want 300 of the search's 500", got)
	}
	// The canary's own second ask brings a longer budget and may use it all.
	p.vars["AGENTM_CANARY_ASK"] = "canaryword"
	p.say(t, "widget alignment")
	if got := p.asked[1].VectorMS; got < 50_000 || got > 59_800 {
		t.Errorf("the canary's vector was given %dms of a 60000ms budget", got)
	}
	p.vars["RECALL_BUDGET_MS"] = "600"
	p.say(t, "widget alignment")
	if got := p.asked[2].VectorMS; got > 300 {
		t.Errorf("the canary's first ask was given %dms, want a session's share", got)
	}
}

func TestTheCanaryLeavesNoRecord(t *testing.T) {
	p := newPrompted(t)
	p.answers(p.note(t, "agent/memory/semantic/one.md", "One."))
	p.vars["AGENTM_CANARY_ASK"] = "canaryword"
	if out, _ := p.say(t, "widget alignment"); len(sentTo(out)) != 1 {
		t.Fatalf("sent nothing: %s", out)
	}
	if !p.asked[0].Canary {
		t.Error("the canary's ask was not marked as one")
	}
	for rel := range hookgolden.FilesUnder(t, p.home) {
		t.Errorf("left %s", rel)
	}
	p.vars["AGENTM_CANARY_ASK"] = ""
	p.say(t, "widget alignment")
	if p.asked[1].Canary {
		t.Error("a session's ask was marked as the canary's")
	}
	left := hookgolden.FilesUnder(t, p.home)
	for _, want := range []string{"state/hook-delivery.jsonl", "state/.heat.json", "state/.lifecycle.json",
		".cache/agentm/telemetry/recall-history.jsonl"} {
		if left[want] == "" {
			t.Errorf("a session left no %s", want)
		}
	}
	if len(left) != 5 { // and the sent list; no lock, no half-written file
		t.Errorf("left %v", slices.Sorted(maps.Keys(left)))
	}
}

func TestTheSentListKeepsItsNewestAndDropsOldSessions(t *testing.T) {
	state := t.TempDir()
	env := hookrt.Env{Getenv: func(k string) string { return map[string]string{"AGENTM_STATE_DIR": state}[k] }}
	now := time.Now()
	old := filepath.Join(state, "recall-sessions", "old.json")
	write(t, "{}", old)
	if err := os.Chtimes(old, now.Add(-15*24*time.Hour), now.Add(-15*24*time.Hour)); err != nil {
		t.Fatal(err)
	}
	var first []string
	for i := range 499 {
		first = append(first, fmt.Sprintf("a%03d.md", i))
	}
	rememberSent(env, "s", first, now)
	rememberSent(env, "s", []string{"z1.md", "a001.md", "z2.md"}, now)
	got := sentPaths(env, "s")
	if len(got) != 500 || got["a000.md"] || !got["a001.md"] || !got["z1.md"] || !got["z2.md"] {
		t.Errorf("%d paths, a000 %v, z2 %v", len(got), got["a000.md"], got["z2.md"])
	}
	if hookrt.Exists(old) {
		t.Error("a session two weeks gone kept its list")
	}
	// Its own record is never one of them, even when the clock it was handed is ahead.
	rememberSent(env, "s", []string{"new.md"}, now.Add(30*24*time.Hour))
	if !sentPaths(env, "s")["new.md"] {
		t.Error("the session's own list was dropped")
	}
	// Nobody to remember it for.
	rememberSent(env, "", []string{"x.md"}, now)
	if files, _ := filepath.Glob(filepath.Join(state, "recall-sessions", "*")); len(files) != 1 {
		t.Errorf("%v", files)
	}
}

func TestAHeadIsReadByCharactersAndMustBeText(t *testing.T) {
	dir := t.TempDir()
	write(t, strings.Repeat("\u00e9\r\n", 10), dir, "a.md")
	if got, ok := readHead(filepath.Join(dir, "a.md"), 5); !ok || got != "\u00e9\n\u00e9\n\u00e9" {
		t.Errorf("%q %v", got, ok)
	}
	write(t, "ab\xff", dir, "b.md")
	if _, ok := readHead(filepath.Join(dir, "b.md"), 5); ok {
		t.Error("read a file that is not text")
	}
	if _, ok := readHead(filepath.Join(dir, "none.md"), 5); ok {
		t.Error("read a file that is not there")
	}
}
