package restated

import (
	"os"
	"path"
	"path/filepath"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/fmlist"
	"github.com/alexherrero/agentm/daemon/internal/projectbind"
)

const sacred = "---\ntitle: Tests are sacred\ntype: convention\nsummary: \"Tests check real behaviour.\"\n" +
	"importance: 9\nstatus: active\nlifecycle: active\ncreated: 2026-05-19\nslug: tests-are-sacred\n---\n\n" +
	"Tests check real behaviour. Don't dumb them down.\n"

const neverEdit = "---\ntitle: Never Edit or Delete a Failing Test to Make It Pass\ntype: convention\n" +
	"summary: \"A failing test is information: fix the code, never the test.\"\nimportance: 7\n" +
	"why: \"kept after a weakened assertion slipped through\"\nstatus: active\nlifecycle: active\n" +
	"created: 2026-08-21\nslug: never-edit-or-delete-a-failing-test\n---\n\n" +
	"A failing test is information. Read it, then fix the implementation.\n"

func writeNote(t *testing.T, dir, name, text string) {
	t.Helper()
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, name), []byte(text), 0o644); err != nil {
		t.Fatal(err)
	}
}

func TestGatherReadsActiveRuleCardsOnly(t *testing.T) {
	vault := t.TempDir()
	sem := filepath.Join(vault, "agent", "memory", "semantic")
	writeNote(t, sem, "tests-are-sacred.md", sacred)
	writeNote(t, sem, "never-edit-or-delete-a-failing-test.md", neverEdit)
	writeNote(t, sem, "a-fact.md", "---\ntype: reference\n---\nA fact.\n")
	writeNote(t, sem, "old-rule.md", "---\ntype: convention\nlifecycle: superseded\n---\nOld.\n")
	writeNote(t, sem, "a-lesson.md", "---\nkind: crystallized\ntype: convention\n---\nA record.\n")
	writeNote(t, sem, "_index.md", "---\ntype: convention\n---\nAn index.\n")
	writeNote(t, filepath.Join(vault, "agent", "memory", "procedural"), "run-the-battery.md",
		"---\ntype: workflow\ncreated: 2026-09-01\n---\nRun the battery.\n")
	notes, err := Gather(vault, "agent")
	if err != nil {
		t.Fatal(err)
	}
	var rels []string
	for _, n := range notes {
		rels = append(rels, n.Rel)
	}
	want := "agent/memory/procedural/run-the-battery.md agent/memory/semantic/never-edit-or-delete-a-failing-test.md agent/memory/semantic/tests-are-sacred.md"
	if strings.Join(rels, " ") != want {
		t.Errorf("gathered %v", rels)
	}
	if notes[2].MemoryRel != "memory/semantic/tests-are-sacred.md" || notes[2].Importance != "9" {
		t.Errorf("note read as %+v", notes[2])
	}
}

func TestShortlistScoresByTheBestChunkPairAboveTheLine(t *testing.T) {
	a, b, c := Note{Rel: "a"}, Note{Rel: "b"}, Note{Rel: "c"}
	vecs := map[string][][]float32{
		"a": {{1, 0, 0}, {0, 1, 0}},
		"b": {{0, 0.8, 0.6}},
		"c": {{0, 0, 1}},
	}
	got := Shortlist([]Note{a, b, c}, vecs, 0.5, projectbind.KeptApart{})
	// a~b is 0.8 through a's second chunk; b~c is 0.6; a~c is 0.
	if len(got) != 2 || got[0].A.Rel != "a" || got[0].B.Rel != "b" || got[1].A.Rel != "b" || got[1].B.Rel != "c" {
		t.Fatalf("shortlist %+v", got)
	}
	if d := got[0].Similarity - 0.8; d > 1e-6 || d < -1e-6 {
		t.Errorf("a~b = %v, want 0.8 from a's second chunk", got[0].Similarity)
	}
	if len(Shortlist([]Note{a, b, c}, vecs, 0.9, projectbind.KeptApart{})) != 0 {
		t.Error("pairs under the line were shortlisted")
	}
}

func TestParseVerdictReadsTheJudgesObject(t *testing.T) {
	v, err := ParseVerdict("```json\n{\"verdict\": \"Same\", \"reason\": \"both forbid editing a failing test\"}\n```")
	if err != nil || !v.Same() || v.Reason == "" {
		t.Errorf("verdict %+v, err %v", v, err)
	}
	for _, bad := range []string{"no json here", `{"verdict": "maybe"}`, `{"verdict": `} {
		if _, err := ParseVerdict(bad); err == nil {
			t.Errorf("%q parsed", bad)
		}
	}
}

func TestAMergeKeepsTheOlderNoteWithTheNewerWording(t *testing.T) {
	vault := t.TempDir()
	sem := filepath.Join(vault, "agent", "memory", "semantic")
	writeNote(t, sem, "tests-are-sacred.md", sacred)
	writeNote(t, sem, "never-edit-or-delete-a-failing-test.md", neverEdit)
	notes, _ := Gather(vault, "agent")
	older, newer, _ := Order(Pair{A: notes[0], B: notes[1]})
	if older.Title != "Tests are sacred" {
		t.Fatalf("older is %q", older.Title)
	}
	survivor, superseded, err := Merge(older, newer, "2026-09-29")
	if err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{"title: Tests are sacred\n", "slug: tests-are-sacred\n", "importance: 9\n",
		"summary: \"A failing test is information: fix the code, never the test.\"\n",
		"why: \"kept after a weakened assertion slipped through\"\n",
		`supersedes: "[[agent/memory/semantic/never-edit-or-delete-a-failing-test|never-edit-or-delete-a-failing-test]]"` + "\n", "updated: 2026-09-29\n",
		"A failing test is information. Read it, then fix the implementation.\n"} {
		if !strings.Contains(survivor, want) {
			t.Errorf("survivor lacks %q:\n%s", want, survivor)
		}
	}
	if strings.Contains(survivor, "Don't dumb them down") || strings.Contains(survivor, "importance: 7") {
		t.Errorf("survivor kept the older wording or took the newer importance:\n%s", survivor)
	}
	for _, want := range []string{"lifecycle: superseded\n", `superseded_by: "[[agent/memory/semantic/tests-are-sacred|tests-are-sacred]]"` + "\n",
		// Task 204: the status says so too, in the same write.
		"lifecycle_since: 2026-09-29\n", "status: superseded\n", "Read it, then fix the implementation."} {
		if !strings.Contains(superseded, want) {
			t.Errorf("superseded lacks %q:\n%s", want, superseded)
		}
	}
}

// Two rules a recall rule keeps apart are never a pair, by folder or by label;
// two of one project's own still are (agentm-vault § Projects and tasks,
// 2026-12-22).
func TestShortlistNeverPairsWhatARuleKeepsApart(t *testing.T) {
	vault := t.TempDir()
	for slug, text := range map[string]string{
		"clean": "recall_excludes:\n  - port\n", "port": "", "sealed": "recall_cwd_match:\n  - /sealed/\n"} {
		writeNote(t, filepath.Join(vault, "projects", slug), "project.yaml", "slug: "+slug+"\n"+text)
	}
	apart, err := projectbind.ReadKeptApart(vault)
	if err != nil {
		t.Fatal(err)
	}
	notes := []Note{{Rel: "a", Project: "other"}, {Rel: "b"}, {Rel: "c", Project: "port"},
		{Rel: "d", Project: "port"}, {Rel: "e", Project: "sealed"},
		// clean's notes are hidden from nobody, but a merge into another note
		// would lose the label its rule knows them by.
		{Rel: "f", Project: "clean"}, {Rel: "g", Project: "clean"},
		// And one stamped untrusted would lose the stamp.
		{Rel: "h", Trust: "untrusted"}, {Rel: "i", Trust: "untrusted"},
		// A project's folder says whose a note is when its label doesn't.
		{Rel: "projects/port/j"}, {Rel: "projects/port/k"}}
	vecs := map[string][][]float32{}
	for _, n := range notes {
		vecs[n.Rel] = [][]float32{{1, 0}}
	}
	var got []string
	for _, p := range Shortlist(notes, vecs, 0.5, apart) {
		got = append(got, path.Base(p.A.Rel)+path.Base(p.B.Rel))
	}
	if want := "ab cd fg hi jk"; strings.Join(got, " ") != want {
		t.Errorf("paired %v, want %s", got, want)
	}
}

func TestGatherReadsTheProjectLabel(t *testing.T) {
	vault := t.TempDir()
	writeNote(t, filepath.Join(vault, "agent", "memory", "semantic"), "a-rule.md",
		"---\ntype: convention\nproject: sealed\ntrust: untrusted\n---\nA rule.\n")
	notes, err := Gather(vault, "agent")
	if err != nil || len(notes) != 1 || notes[0].Project != "sealed" || notes[0].Trust != "untrusted" {
		t.Errorf("gathered %+v (%v)", notes, err)
	}
}

// The newer of two rules is known by their times, or by their days; two of one
// day where either has only the date are not ordered.
func TestOrderKnowsWhichIsNewer(t *testing.T) {
	for name, c := range map[string]struct {
		a, b  string
		older string
		known bool
	}{
		"different days":      {"2026-08-21", "2026-05-19", "b", true},
		"a day and a time":    {"2026-08-21", "2026-05-19T09:00:00Z", "b", true},
		"one day, two times":  {"2026-08-21T17:00:00Z", "2026-08-21T09:00:00Z", "b", true},
		"times in two zones":  {"2026-08-21T10:00:00+02:00", "2026-08-21T09:00:00+00:00", "a", true},
		"instants over a day": {"2026-08-22T01:00:00+03:00", "2026-08-21T23:00:00Z", "a", true},
		"one day, one time":   {"2026-08-21T17:00:00Z", "2026-08-21", "", false},
		"one day, no times":   {"2026-08-21", "2026-08-21", "", false},
		"the same instant":    {"2026-08-21T09:00:00Z", "2026-08-21T09:00:00Z", "", false},
		"one has no created":  {"", "2026-08-21", "", false},
		"one is not a date":   {"last week", "2026-08-21", "", false},
	} {
		older, _, known := Order(Pair{A: Note{Rel: "a", Created: c.a}, B: Note{Rel: "b", Created: c.b}})
		if known != c.known || (c.known && older.Rel != c.older) {
			t.Errorf("%s: older %q, known %v; want %q, %v", name, older.Rel, known, c.older, c.known)
		}
	}
}

// A note that absorbs a second one names both.
func TestAMergeKeepsWhatTheSurvivorAlreadySupersedes(t *testing.T) {
	first := "[[agent/memory/semantic/first|first]]"
	for name, had := range map[string]string{
		"a quoted link":    "supersedes: \"" + first + "\"\n",
		"an unquoted link": "supersedes: " + first + "\n",
		"a block list":     "supersedes:\n  - \"" + first + "\"\n",
		"a bare path":      "supersedes: memory/semantic/first.md\n",
		"both already":     "supersedes: [\"" + first + "\", memory/semantic/second.md]\n",
	} {
		older := Note{Rel: "agent/memory/semantic/kept.md", MemoryRel: "memory/semantic/kept.md",
			Raw: "---\ntype: convention\n" + had + "---\nOld.\n"}
		newer := Note{Rel: "agent/memory/semantic/second.md", MemoryRel: "memory/semantic/second.md",
			Raw: "---\ntype: convention\n---\nNew.\n"}
		survivor, _, err := Merge(older, newer, "2026-09-29")
		if err != nil {
			t.Fatal(err)
		}
		var got []string
		for _, l := range fmlist.LinksOf(survivor, "supersedes") {
			got = append(got, l.MemoryRel("agent"))
		}
		if want := "memory/semantic/first.md memory/semantic/second.md"; strings.Join(got, " ") != want {
			t.Errorf("%s: supersedes names %v, want %s:\n%s", name, got, want, survivor)
		}
	}
}

func TestAMergeDropsTheOldSummaryWhenTheNewerNoteHasNone(t *testing.T) {
	older := Note{Rel: "a.md", MemoryRel: "a.md", Raw: "---\ntype: convention\nsummary: \"The old summary.\"\n---\nOld.\n"}
	for name, front := range map[string]string{"no field": "", "an empty field": "summary: \"\"\n"} {
		newer := Note{Rel: "b.md", MemoryRel: "b.md", Raw: "---\ntype: convention\n" + front + "---\nNew.\n"}
		survivor, _, err := Merge(older, newer, "2026-09-29")
		if err != nil {
			t.Fatal(err)
		}
		if strings.Contains(survivor, "summary:") {
			t.Errorf("%s: the survivor has a summary:\n%s", name, survivor)
		}
	}
}
