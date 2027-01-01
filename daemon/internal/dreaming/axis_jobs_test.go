package dreaming

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/rules"
)

// The three free jobs the axis added, and the facet that reports them.

func writeFile(t *testing.T, root, rel, body string) string {
	t.Helper()
	p := filepath.Join(root, filepath.FromSlash(rel))
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
		t.Fatal(err)
	}
	return rel
}

// ── retain ───────────────────────────────────────────────────────────────────

func TestRetentionRemovesItsOwnPaperAndNothingElse(t *testing.T) {
	root := t.TempDir()
	now := time.Date(2026, 9, 18, 9, 0, 0, 0, time.UTC)
	contract := axisContract(t)

	old := writeFile(t, root, "diagnostics/digests/20260101-digest-daily.md", "a day\n")
	writeFile(t, root, "diagnostics/digests/20260901-digest-daily.md", "a recent day\n")
	// A weekly digest of the same age is kept: 260 days is past 90 and inside
	// 365, which is the whole point of a per-kind line.
	writeFile(t, root, "diagnostics/digests/20260101-digest-weekly.md", "a week\n")
	oldMorning := writeFile(t, root, "diagnostics/morning/2026-01-01.md", "a morning\n")
	// The record of what moved and what was forgotten. Nothing prunes it.
	writeFile(t, root, "diagnostics/deletions/20200101T000000Z/manifest.json", "{}\n")
	writeFile(t, root, "diagnostics/migrations/purge/20200101T000000Z/manifest.json", "{}\n")
	writeFile(t, root, "diagnostics/migrations/20200101-something.md", "a migration record\n")
	// A memory is not the night's paper.
	writeFile(t, root, "memory/semantic/a-fact.md", "---\nkind: note\n---\n\nbody\n")

	plan, err := PlanRetain(root, contract, now, 0)
	if err != nil {
		t.Fatal(err)
	}
	var removed []string
	for _, r := range plan.Removed {
		removed = append(removed, r.Rel)
	}
	want := []string{old, oldMorning}
	if strings.Join(removed, ",") != strings.Join(want, ",") {
		t.Errorf("removed %v, want %v", removed, want)
	}
	for _, in := range plan.Intents {
		if !in.Delete {
			t.Errorf("%s: retention produced something that is not a deletion", in.Rel)
		}
	}
}

func TestRetentionKeepsAFileWithNoDateInItsName(t *testing.T) {
	root := t.TempDir()
	now := time.Date(2026, 9, 18, 9, 0, 0, 0, time.UTC)
	contract := axisContract(t)
	writeFile(t, root, "diagnostics/morning/latest_morning_note.md", "the current one\n")
	writeFile(t, root, "diagnostics/lint/report.md", "no date at all\n")

	plan, err := PlanRetain(root, contract, now, 0)
	if err != nil {
		t.Fatal(err)
	}
	if len(plan.Removed) != 0 {
		t.Errorf("removed %d file(s) whose age is not knowable from the name", len(plan.Removed))
	}
	if plan.Undated != 2 {
		t.Errorf("undated = %d, want the two counted rather than guessed at", plan.Undated)
	}
}

func TestRetentionWithNoContractRemovesNothing(t *testing.T) {
	root := t.TempDir()
	writeFile(t, root, "diagnostics/digests/20200101-digest-daily.md", "ancient\n")
	plan, err := PlanRetain(root, nil, time.Now(), 0)
	if err != nil {
		t.Fatal(err)
	}
	if len(plan.Removed) != 0 {
		t.Error("a missing contract deleted something; the safe direction is to keep")
	}
}

// The sweep's deletions reach a manifest. The lifecycle job's rows keep only
// its own intents, so these arrived as no rows, no manifest was written, and
// the run dropped every retention deletion: the sweep never deleted anything.
func TestRetentionRowsReachTheManifest(t *testing.T) {
	root := t.TempDir()
	now := time.Date(2026, 10, 10, 9, 0, 0, 0, time.UTC)
	old := writeFile(t, root, "diagnostics/digests/20260711-digest-daily.md", "a day\n")
	plan, err := PlanRetain(root, axisContract(t), now, 0)
	if err != nil {
		t.Fatal(err)
	}
	rows := RetentionRows(plan.Intents, plan.Removed)
	if len(rows) != 1 || rows[0].Rel != old || rows[0].SHA256 == "" {
		t.Fatalf("retention rows %+v, want one row for %s with its hash", rows, old)
	}
	if len(DeletionRows(root, plan.Intents, nil)) != 0 {
		t.Errorf("the lifecycle job's rows now carry retention's; the two records would merge")
	}
}

// The operator's condition for plan 11: retention's first deletion is
// report-only, and the list is read before anything goes. Held until the gate
// note says `approved: true`; then deleted behind its own manifest.
func TestRetentionHoldsItsFirstDeletionUntilTheOperatorApproves(t *testing.T) {
	cfg, root := scratchConfig(t)
	cfg.Rules = rules.NewHolder(root, time.Now())
	old := writeFile(t, root, "diagnostics/digests/20260711-digest-daily.md", "a day\n")
	gate := filepath.Join(root, filepath.FromSlash(RetentionGateRel))
	run := func(day int) Report {
		t.Helper()
		rep, err := Run(cfg, Options{Apply: true, Force: true, Now: time.Date(2026, 10, day, 9, 0, 0, 0, time.UTC)})
		if err != nil {
			t.Fatal(err)
		}
		return rep
	}

	rep := run(10)
	if _, err := os.Stat(filepath.Join(root, old)); err != nil {
		t.Fatalf("the first pass deleted %s before the operator read the list: %v", old, err)
	}
	if len(rep.Retain.Held) != 1 || len(rep.Retain.Removed) != 0 || rep.Retain.Gate != RetentionGateRel {
		t.Errorf("held %+v removed %+v gate %q", rep.Retain.Held, rep.Retain.Removed, rep.Retain.Gate)
	}
	first, err := os.ReadFile(gate)
	if err != nil || !strings.Contains(string(first), "approved: false") || !strings.Contains(string(first), old) {
		t.Fatalf("the gate note should list %s at approved: false: %v\n%s", old, err, first)
	}

	// The same list on another night: nothing to rewrite, so nothing to commit.
	run(11)
	if again, _ := os.ReadFile(gate); string(again) != string(first) {
		t.Errorf("an unchanged list rewrote the gate note:\n%s", again)
	}

	approved := strings.Replace(string(first), "approved: false", "approved: true", 1)
	if err := os.WriteFile(gate, []byte(approved), 0o644); err != nil {
		t.Fatal(err)
	}
	rep = run(12)
	if _, err := os.Stat(filepath.Join(root, old)); !os.IsNotExist(err) {
		t.Errorf("an approved sweep kept %s", old)
	}
	if len(rep.Retain.Removed) != 1 || len(rep.Retain.Held) != 0 {
		t.Errorf("after approval: removed %+v held %+v", rep.Retain.Removed, rep.Retain.Held)
	}
	manifests, _ := filepath.Glob(filepath.Join(root, filepath.FromSlash(PurgeManifestDir), "*", "retention.json"))
	if len(manifests) != 1 {
		t.Fatalf("retention manifests %v, want one", manifests)
	}
	if blob, _ := os.ReadFile(manifests[0]); !strings.Contains(string(blob), old) {
		t.Errorf("the manifest does not name %s:\n%s", old, blob)
	}
	if kept, _ := os.ReadFile(gate); string(kept) != approved {
		t.Errorf("the approved gate note changed; it is the record of the approval")
	}
}

// The deletion records moved from `migrations/purge/` to `deletions/` on
// 2026-12-31. A vault that has not moved the folder keeps its answer: an approval
// given at the old path lets the sweep delete, and one still withheld holds it,
// without a second note at the new path.
func TestRetentionReadsAnApprovalAtTheFoldersOldName(t *testing.T) {
	const old = "diagnostics/migrations/purge/retention-first-deletion.md"
	held := []RetainRow{{Rel: "diagnostics/digests/20260711-digest-daily.md", What: "daily digest", Days: 91, Keep: 90}}
	now := time.Date(2026, 12, 31, 9, 0, 0, 0, time.UTC)
	for _, approved := range []bool{true, false} {
		root := t.TempDir()
		writeFile(t, root, old, fmt.Sprintf("---\nkind: report\napproved: %v\n---\n\nThe list.\n", approved))
		got, gate, err := RetentionApproved(root, held, now)
		if err != nil || got != approved || gate != old {
			t.Errorf("approved: %v at the old path reads %v at %q: %v", approved, got, gate, err)
		}
		if _, err := os.Stat(filepath.Join(root, filepath.FromSlash(RetentionGateRel))); !os.IsNotExist(err) {
			t.Errorf("approved: %v: a second gate note was written at the new path", approved)
		}
	}
}

// ── reconcile ────────────────────────────────────────────────────────────────

func TestReconcileFollowsAMoveByItsBody(t *testing.T) {
	known := map[string]string{"memory/semantic/a-fact.md": "abc123"}
	onDisk := map[string]string{"archive/memory/semantic/a-fact.md": "abc123"}
	plan := PlanReconcile(known, onDisk, nil, time.Now())
	if len(plan.Repaired) != 1 ||
		plan.Repaired[0].From != "memory/semantic/a-fact.md" ||
		plan.Repaired[0].To != "archive/memory/semantic/a-fact.md" {
		t.Errorf("repaired = %+v, want the one pairing", plan.Repaired)
	}
}

func TestReconcileRefusesToGuessBetweenTwins(t *testing.T) {
	// Two files carrying the same body is a copy, not a move, and pairing it
	// would pick one at random.
	known := map[string]string{"memory/semantic/a-fact.md": "abc123"}
	onDisk := map[string]string{
		"memory/semantic/one.md": "abc123",
		"memory/semantic/two.md": "abc123",
	}
	plan := PlanReconcile(known, onDisk, nil, time.Now())
	if len(plan.Repaired) != 0 {
		t.Errorf("repaired = %+v, want nothing: the body is at two paths", plan.Repaired)
	}
	if plan.Vanished != 1 {
		t.Errorf("vanished = %d, want the one counted", plan.Vanished)
	}
}

func TestReconcileLeavesADeletedNoteAlone(t *testing.T) {
	known := map[string]string{"memory/semantic/gone.md": "abc123"}
	plan := PlanReconcile(known, map[string]string{"memory/semantic/other.md": "zzz"}, nil, time.Now())
	if len(plan.Repaired) != 0 {
		t.Errorf("repaired = %+v, want nothing: the note was deleted, not moved", plan.Repaired)
	}
	if plan.Vanished != 1 {
		t.Errorf("vanished = %d, want 1", plan.Vanished)
	}
}

// ── the facet ────────────────────────────────────────────────────────────────

func TestTheFacetNamesEveryActAndTheManifest(t *testing.T) {
	vault := t.TempDir()
	root := filepath.Join(vault, "agent")
	os.MkdirAll(root, 0o755)
	os.MkdirAll(filepath.Join(vault, ".obsidian"), 0o755)
	os.MkdirAll(filepath.Join(vault, "calendar"), 0o755)
	now := time.Date(2026, 9, 18, 9, 0, 0, 0, time.UTC)

	rep := &Report{
		Plan: LifecyclePlan{
			Demoted:  []Move{{"memory/semantic/sank.md", 400}},
			Archived: []Move{{"memory/semantic/cold.md", 2000}},
			Deleted:  []Move{{"archive/memory/semantic/ancient.md", 3000}},
			Returned: []Move{{"memory/semantic/back.md", 0}},
			Touched:  []Move{{"memory/semantic/edited.md", 0}},
		},
		Retain: RetainPlan{Removed: []RetainRow{
			{Rel: "diagnostics/digests/20260101-digest-daily.md", What: "daily digest", Days: 260, Keep: 90}}},
		Reconcile:         ReconcilePlan{Repaired: []ReconcileRow{{From: "memory/semantic/x.md", To: "archive/memory/semantic/x.md"}}},
		SkippedByHandMove: []string{"memory/semantic/moved-under-us.md"},
		DeletionManifest:  "/state/purge/20260918T090000Z/manifest.json",
	}

	plan := PlanDreamingFacet(root, axisContract(t), rep, now)
	if plan.Skipped != "" {
		t.Fatalf("skipped: %s", plan.Skipped)
	}
	if plan.Rel != "diagnostics/dreaming/latest_night.md" {
		t.Errorf("the night's log at %q, want its one page under diagnostics", plan.Rel)
	}
	if len(plan.Intents) != 1 {
		t.Fatalf("%d intents, want the one that writes the page", len(plan.Intents))
	}
	body := string(plan.Intents[0].After)
	for _, want := range []string{
		"title: What the night did", "kind: report", "date: 2026-09-18", "generated_by: agentmdream",
		"# What the night did — 2026-09-18",
		"## Sank", "sank",
		"## Archived", "archive/memory/semantic/cold.md",
		"## Deleted", "manifest.json",
		"## Removed by retention", "daily digest",
		"## Skipped, and repaired by reconcile", "moved-under-us",
		"## Followed a move you made",
		"## Left alone", "edited",
	} {
		if !strings.Contains(body, want) {
			t.Errorf("the facet does not name %q", want)
		}
	}
}

// The mover's folders and the finished records are moves like any other: a night
// that filed five tasks said "0 act(s)" until this.
func TestTheFacetNamesTheFinishedTasksItFiled(t *testing.T) {
	folders := []TaskFolder{
		{From: "projects/a/tasks/001-x", To: "projects/a/completed/tasks/001-x"},
		{From: "projects/a/tasks/002-y", To: "projects/a/completed/tasks/002-y"}}
	rep := &Report{
		Tasks: TaskMovePlan{Mode: "apply", Folders: folders, Links: 25,
			Stopped: []HeldTask{{From: "projects/a/tasks/002-y"}}},
		Projects: ProjectsPlan{Moved: []MoveRow{
			{From: "../projects/a/tasks/old.md", To: "../projects/a/completed/old.md"},
			{From: "../projects/a/tasks/edited.md", To: "../projects/a/completed/edited.md"}}},
		SkippedByHandMove: []string{"../projects/a/tasks/edited.md"},
	}
	body, acts := renderNightSections(rep)
	for _, want := range []string{"## Finished tasks filed", "completed/tasks/001-x", "25 link(s)",
		"## Finished records and projects filed", "completed/old.md"} {
		if !strings.Contains(body, want) {
			t.Errorf("the night does not say %q:\n%s", want, body)
		}
	}
	for _, not := range []string{"002-y", "completed/edited.md"} {
		if strings.Contains(body, not) {
			t.Errorf("the night claims %q, which did not move:\n%s", not, body)
		}
	}
	if acts != 4 {
		t.Errorf("%d acts, want the folder, its links, the record and the skipped note", acts)
	}

	rep = &Report{Tasks: TaskMovePlan{Mode: "report", Folders: folders, Links: 25}}
	if body, acts := renderNightSections(rep); acts != 0 || body != "" {
		t.Errorf("a mover that only reports claimed %d act(s):\n%s", acts, body)
	}
}

func TestANightThatMovedNothingWritesNoFacet(t *testing.T) {
	vault := t.TempDir()
	root := filepath.Join(vault, "agent")
	os.MkdirAll(root, 0o755)
	os.MkdirAll(filepath.Join(vault, ".obsidian"), 0o755)
	os.MkdirAll(filepath.Join(vault, "calendar"), 0o755)

	plan := PlanDreamingFacet(root, axisContract(t), &Report{}, time.Now())
	if len(plan.Intents) != 0 || plan.Acts != 0 {
		t.Error("a quiet night wrote its log; the page is rewritten only on a " +
			"night that did something")
	}
}

// Task 201: the calendar is a diary. Two nights are one page under
// diagnostics, rewritten, and a row each in the history beside it; nothing is
// written under calendar/, whatever the contract's `facets` list says.
func TestTwoNightsAreOnePageAndTwoRowsAndNothingInTheCalendar(t *testing.T) {
	vault := t.TempDir()
	root := filepath.Join(vault, "agent")
	engine := t.TempDir()
	for _, d := range []string{root, filepath.Join(vault, ".obsidian"), filepath.Join(vault, "calendar")} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	journal, err := OpenJournal(engine)
	if err != nil {
		t.Fatal(err)
	}
	night := func(now time.Time, moved string, acts int) FacetPlan {
		t.Helper()
		rep := &Report{}
		for i := 0; i < acts; i++ {
			rep.Plan.Demoted = append(rep.Plan.Demoted, Move{fmt.Sprintf("memory/semantic/%s-%d.md", moved, i), 400})
		}
		plan := PlanDreamingFacet(root, axisContract(t), rep, now)
		if err := applyAll(journal, root, "run-"+now.Format("0102"), plan.Intents, now, 0, rep); err != nil {
			t.Fatal(err)
		}
		if err := WriteNightHistory(root, plan); err != nil {
			t.Fatal(err)
		}
		return plan
	}
	first := time.Date(2026, 11, 13, 9, 0, 0, 0, time.UTC)
	night(first, "monday", 2)
	plan := night(first.AddDate(0, 0, 1), "tuesday", 3)

	dir := filepath.Join(root, "diagnostics", "dreaming")
	entries, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	var names []string
	for _, e := range entries {
		names = append(names, e.Name())
	}
	if strings.Join(names, " ") != "history.jsonl latest_night.md" {
		t.Errorf("the folder holds %v, want the page and its history and nothing else", names)
	}
	page, err := os.ReadFile(filepath.Join(dir, "latest_night.md"))
	if err != nil {
		t.Fatal(err)
	}
	text := string(page)
	for _, want := range []string{"date: 2026-11-14", "tuesday-2", "## Earlier nights", "- 2026-11-13 — 2 act(s)"} {
		if !strings.Contains(text, want) {
			t.Errorf("the page lacks %q:\n%s", want, text)
		}
	}
	if strings.Contains(text, "monday-0") {
		t.Errorf("the page still carries the earlier night in full:\n%s", text)
	}
	if plan.Acts != 3 {
		t.Errorf("acts = %d, want 3", plan.Acts)
	}

	rows := readNightHistory(filepath.Join(dir, "history.jsonl"))
	if len(rows) != 2 {
		t.Fatalf("%d rows in the history, want one a night", len(rows))
	}
	if rows[0]["date"] != "2026-11-13" || rows[1]["date"] != "2026-11-14" {
		t.Errorf("rows dated %v and %v, want oldest first", rows[0]["date"], rows[1]["date"])
	}
	if rows[0]["report"] != NightLogReport || rows[0]["acts"] != float64(2) {
		t.Errorf("the first row is %v", rows[0])
	}
	if body, _ := rows[0]["body"].(string); !strings.Contains(body, "monday-1") || strings.Contains(body, "---") {
		t.Errorf("the first row's body is not that night's lines: %q", body)
	}

	// The calendar holds nothing the night wrote.
	var inCalendar []string
	filepath.WalkDir(filepath.Join(vault, "calendar"), func(p string, d os.DirEntry, err error) error {
		if err == nil && !d.IsDir() {
			inCalendar = append(inCalendar, p)
		}
		return nil
	})
	if len(inCalendar) != 0 {
		t.Errorf("the night wrote under calendar/: %v", inCalendar)
	}
}

// A second pass the same day replaces that day's row, and a night whose page
// would read the same writes nothing and adds no row.
func TestASecondPassTheSameDayReplacesTheRow(t *testing.T) {
	root := filepath.Join(t.TempDir(), "agent")
	if err := os.MkdirAll(root, 0o755); err != nil {
		t.Fatal(err)
	}
	now := time.Date(2026, 11, 13, 3, 0, 0, 0, time.UTC)
	write := func(rep *Report, at time.Time) FacetPlan {
		t.Helper()
		plan := PlanDreamingFacet(root, axisContract(t), rep, at)
		for _, in := range plan.Intents {
			abs := filepath.Join(root, filepath.FromSlash(in.Rel))
			os.MkdirAll(filepath.Dir(abs), 0o755)
			if err := os.WriteFile(abs, in.After, 0o644); err != nil {
				t.Fatal(err)
			}
		}
		if err := WriteNightHistory(root, plan); err != nil {
			t.Fatal(err)
		}
		return plan
	}
	one := &Report{Plan: LifecyclePlan{Demoted: []Move{{"memory/semantic/a.md", 400}}}}
	write(one, now)
	if again := write(one, now.Add(time.Hour)); len(again.Intents) != 0 || again.History != nil {
		t.Error("a pass that changed nothing rewrote the page or the history")
	}
	two := &Report{Plan: LifecyclePlan{Demoted: []Move{{"memory/semantic/a.md", 400}, {"memory/semantic/b.md", 401}}}}
	write(two, now.Add(12*time.Hour))
	rows := readNightHistory(filepath.Join(root, "diagnostics", "dreaming", "history.jsonl"))
	if len(rows) != 1 || rows[0]["acts"] != float64(2) {
		t.Errorf("rows = %v, want the day's one row with the later pass's 2 acts", rows)
	}
}

// A torn last line in the history is skipped, and the next night's write
// leaves a whole file. A link in a body keeps its angle brackets and its
// accents as written, the way the Python reports' history does.
func TestTheHistorySurvivesATornLineAndKeepsTextAsWritten(t *testing.T) {
	root := filepath.Join(t.TempDir(), "agent")
	dir := filepath.Join(root, "diagnostics", "dreaming")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	torn := `{"acts":1,"at":"2026-11-12T03:00:00Z","body":"x","date":"2026-11-12","report":"dreaming-night"}` + "\n" +
		`{"acts":4,"date":"2026-11-13","bo`
	if err := os.WriteFile(filepath.Join(dir, "history.jsonl"), []byte(torn), 0o644); err != nil {
		t.Fatal(err)
	}
	rep := &Report{SkippedByHandMove: []string{"memory/semantic/café <moved> & kept.md"}}
	plan := PlanDreamingFacet(root, axisContract(t), rep, time.Date(2026, 11, 14, 3, 0, 0, 0, time.UTC))
	if err := WriteNightHistory(root, plan); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(filepath.Join(dir, "history.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	lines := strings.Split(strings.TrimRight(string(data), "\n"), "\n")
	if len(lines) != 2 {
		t.Fatalf("%d lines, want the whole earlier row and tonight's:\n%s", len(lines), data)
	}
	if !strings.Contains(lines[1], "café <moved> & kept.md") {
		t.Errorf("the row does not keep the text as written: %s", lines[1])
	}
	if !strings.Contains(string(plan.Intents[0].After), "- 2026-11-12 — 1 act(s)") {
		t.Errorf("the page does not list the earlier night the history holds")
	}
}

// A hand move during the run: skipped, named, and repaired the same night.
//
// This is the whole of "the night follows what you moved" in one test. The
// operator moves a file between the moment the pass reads it and the moment it
// writes; the journal's per-write re-check refuses the intent because the
// target no longer hashes as the plan saw it; the facet says so rather than
// swallowing it; and reconcile pairs the vanished path with the file that now
// carries its body.
func TestAHandMoveDuringTheRunIsSkippedNamedAndRepaired(t *testing.T) {
	vault := t.TempDir()
	root := filepath.Join(vault, "agent")
	os.MkdirAll(filepath.Join(vault, ".obsidian"), 0o755)
	os.MkdirAll(filepath.Join(vault, "calendar"), 0o755)
	now := time.Date(2026, 9, 18, 9, 0, 0, 0, time.UTC)
	contract := axisContract(t)

	rel := writeNote(t, root, "memory/semantic/moved-under-us.md", "active", 400, now, "")
	plan, err := PlanLifecycle(root, "", contract, now, 0)
	if err != nil {
		t.Fatal(err)
	}
	if len(plan.Intents) != 1 {
		t.Fatalf("%d intents, want the one demotion the fixture earns", len(plan.Intents))
	}
	body, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(rel)))
	if err != nil {
		t.Fatal(err)
	}

	// The operator moves it, now, between the plan and the write.
	moved := "memory/procedural/moved-under-us.md"
	os.MkdirAll(filepath.Join(root, "memory", "procedural"), 0o755)
	if err := os.Rename(filepath.Join(root, filepath.FromSlash(rel)),
		filepath.Join(root, filepath.FromSlash(moved))); err != nil {
		t.Fatal(err)
	}

	// Applying the plan now: the target is gone, so the intent is refused.
	journal, err := OpenJournal(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	rep := Report{}
	if err := applyAll(journal, root, "run-1", plan.Intents, now, 0, &rep); err != nil {
		t.Fatal(err)
	}
	if rep.Applied != 0 || rep.Skipped != 1 {
		t.Errorf("applied %d skipped %d, want the moved file refused", rep.Applied, rep.Skipped)
	}
	if strings.Join(rep.SkippedByHandMove, ",") != rel {
		t.Errorf("skipped by hand move = %v, want the file that moved", rep.SkippedByHandMove)
	}
	// It is still where the operator put it, unedited.
	if got, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(moved))); err != nil ||
		string(got) != string(body) {
		t.Error("the pass wrote to a file the operator had moved")
	}

	// Reconcile pairs the two by the body, and the facet names both the skip
	// and the repair.
	//
	// `known` is keyed the way the sidecar keys it — from the vault root — and
	// not the way this line used to key it, from the memory root. Built by hand
	// from the same rel the walk returned, the two sides agreed because one
	// value was used twice, and the pass reported every note in the corpus as
	// moved on the first real vault it saw. `reconcile_base_test.go` holds the
	// bases apart against a sidecar on disk; this keeps using a literal, so the
	// literal has to be the sidecar's spelling.
	vaultRel := func(memRel string) string {
		return vaultRelOf(vaultRootOf(root), filepath.Join(root, filepath.FromSlash(memRel)), memRel)
	}
	known := map[string]string{vaultRel(rel): BodyFingerprint(string(body))}
	onDisk, err := FingerprintsOnDisk(root)
	if err != nil {
		t.Fatal(err)
	}
	rep.Reconcile = PlanReconcile(known, onDisk, nil, now)
	if len(rep.Reconcile.Repaired) != 1 || rep.Reconcile.Repaired[0].To != vaultRel(moved) {
		t.Fatalf("reconcile = %+v, want the pairing to %s", rep.Reconcile.Repaired, vaultRel(moved))
	}

	facet := PlanDreamingFacet(root, contract, &rep, now)
	if len(facet.Intents) != 1 {
		t.Fatalf("%d facet intents, want the one", len(facet.Intents))
	}
	text := string(facet.Intents[0].After)
	if !strings.Contains(text, "moved by hand during the run") {
		t.Error("the facet does not say the file moved under the pass")
	}
	if !strings.Contains(text, moved) {
		t.Error("the facet does not say where reconcile found it")
	}
}

// A note the operator edits is named under "Left alone" once, on the night the
// lifecycle pass finds the edit and journals it as theirs (task 187). The
// journal then agrees with the note, so the next night finds nothing to name;
// a later edit of the same note is a new edit, and is named on its own night.
// Task 186 kept a standing touch and filtered on the earlier facets instead —
// the 2026-09-30 and 10-01 facets had carried the same five lines.
func TestTheFacetNamesEachHandEditOnce(t *testing.T) {
	vault := t.TempDir()
	root := filepath.Join(vault, "agent")
	engine := t.TempDir()
	for _, d := range []string{root, filepath.Join(vault, ".obsidian"), filepath.Join(vault, "calendar")} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	contract := axisContract(t)
	journal, err := OpenJournal(engine)
	if err != nil {
		t.Fatal(err)
	}
	start := time.Date(2026, 10, 5, 9, 0, 0, 0, time.UTC)
	// The night sank it last month; the operator has put it back by hand.
	rel := writeNote(t, root, "memory/semantic/edited.md", "active", 400, start, "")
	if err := AppendLifecycleJournal(engine, rel, "active", "dormant", "silent 370 days",
		"run-0", start.AddDate(0, -1, 0)); err != nil {
		t.Fatal(err)
	}
	night := func(now time.Time) string {
		t.Helper()
		plan, err := PlanLifecycle(root, engine, contract, now, 0)
		if err != nil {
			t.Fatal(err)
		}
		rep := &Report{Plan: plan}
		runID := "run-" + now.Format("0102")
		if err := applyAll(journal, root, runID, plan.Intents, now, 0, rep); err != nil {
			t.Fatal(err)
		}
		facet := PlanDreamingFacet(root, contract, rep, now)
		if err := applyAll(journal, root, runID+"-facet", facet.Intents, now, 0, rep); err != nil {
			t.Fatal(err)
		}
		if len(facet.Intents) == 0 {
			return ""
		}
		return string(facet.Intents[0].After)
	}
	first := night(start)
	if !strings.Contains(first, "## "+leftAloneHeading) || !strings.Contains(first, rel) {
		t.Errorf("the night that found the edit does not name it:\n%s", first)
	}
	if second := night(start.AddDate(0, 0, 1)); strings.Contains(second, rel) {
		t.Errorf("the next night named it again:\n%s", second)
	}
	// A second edit, a week later: the operator sets it `dormant`.
	p := filepath.Join(root, filepath.FromSlash(rel))
	raw, _ := os.ReadFile(p)
	if err := os.WriteFile(p, []byte(strings.Replace(string(raw), "lifecycle: active", "lifecycle: dormant", 1)), 0o644); err != nil {
		t.Fatal(err)
	}
	if third := night(start.AddDate(0, 0, 7)); !strings.Contains(third, rel) {
		t.Errorf("a later edit of the same note is not named:\n%s", third)
	}
}
