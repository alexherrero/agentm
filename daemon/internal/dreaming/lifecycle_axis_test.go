package dreaming

import (
	"encoding/json"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/rules"
)

// The axis, end to end on a fixture corpus: what moves, what does not, and what
// is written before a file goes.
//
// The three acts this covers were not on the axis before. Archive was a
// candidate list the job never acted on and deletion was not on the axis at
// all — "a purge is an operator act with a manifest, never a policy outcome".
// Session 5 reversed both, on the reasoning that a stage nobody confirms is a
// stage that never happens, and bounded the reversal by naming the folders the
// machinery may touch and requiring a manifest and a journal line before every
// deletion. These are the tests of that boundary.

// axisContract is the shipped contract's lines, so the fixture runs on the
// numbers the operator set rather than on this package's defaults, with the one
// exception of the sink line. The shipped line is the archive line, which leaves
// no gap to test what a note does between the two, so the fixture keeps a sink
// at a year. TestTheShippedLinesTakeACardStraightToTheArchive reads the real one.
func axisContract(t *testing.T) *rules.Rules {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join("..", "rules", "storage-rules.default.md"))
	if err != nil {
		t.Fatal(err)
	}
	text := strings.Replace(string(raw), "dormant_after_days: 1825", "dormant_after_days: 365", 1)
	if text == string(raw) {
		t.Fatal("the shipped contract has no `dormant_after_days: 1825` line to replace")
	}
	file := filepath.Join(t.TempDir(), "storage-rules.md")
	if err := os.WriteFile(file, []byte(text), 0o644); err != nil {
		t.Fatal(err)
	}
	r, err := rules.LoadFile(file)
	if err != nil {
		t.Fatalf("the shipped contract does not parse: %v", err)
	}
	return r
}

// A fact card or a how-to nobody has needed in a year keeps its rank: sinking
// was a ×0.30 fade by another name (the operator's ruling of 2026-10-30). It
// still leaves at the archive line, and a trace still sinks on its own.
func TestTheShippedLinesTakeACardStraightToTheArchive(t *testing.T) {
	root := t.TempDir()
	now := time.Date(2026, 9, 18, 9, 0, 0, 0, time.UTC)
	shipped, err := rules.Load("")
	if err != nil {
		t.Fatalf("the shipped contract does not parse: %v", err)
	}

	writeNote(t, root, "memory/semantic/fact-a-year-silent.md", "active", 400, now, "type: reference\n")
	writeNote(t, root, "memory/procedural/how-to-four-years-silent.md", "active", 1500, now, "")
	due := writeNote(t, root, "memory/semantic/fact-past-the-line.md", "active", 1900, now, "type: reference\n")
	trace := writeNote(t, root, "memory/episodic/a-trace.md", "active", 100, now, "")

	plan, err := PlanLifecycle(root, "", shipped, now, 0)
	if err != nil {
		t.Fatal(err)
	}
	got := relsOf(plan.Demoted)
	sort.Strings(got)
	want := []string{trace, due}
	sort.Strings(want)
	if strings.Join(got, " ") != strings.Join(want, " ") {
		t.Fatalf("sank %v, want only the card past the archive line and the trace %v", got, want)
	}

	// Sunk at the line, so the very next night moves it: dormant, past the same
	// line, is the archive move.
	writeNote(t, root, "memory/semantic/fact-past-the-line.md", "dormant", 1900, now, "type: reference\n")
	plan, err = PlanLifecycle(root, "", shipped, now, 0)
	if err != nil {
		t.Fatal(err)
	}
	if got := relsOf(plan.Archived); len(got) != 1 || got[0] != due {
		t.Fatalf("archived %v, want %s", got, due)
	}
}

func relsOf(ms []Move) []string {
	out := make([]string, 0, len(ms))
	for _, m := range ms {
		out = append(out, m.Rel)
	}
	return out
}

func TestTheAxisMovesExactlyWhatIsPastEachLine(t *testing.T) {
	root := t.TempDir()
	now := time.Date(2026, 9, 18, 9, 0, 0, 0, time.UTC)
	contract := axisContract(t)

	// Past the sink line, and not.
	sinks := writeNote(t, root, "memory/semantic/silent.md", "active", 400, now, "")
	writeNote(t, root, "memory/semantic/recent.md", "active", 100, now, "")
	// A rule decays and never sinks: one that has not come up in a year is
	// still the rule.
	writeNote(t, root, "memory/semantic/a-preference.md", "active", 900, now, "type: preference\n")
	writeNote(t, root, "memory/procedural/a-convention.md", "active", 900, now, "type: convention\n")
	// Past the archive line: moved now, not merely named.
	archives := writeNote(t, root, "memory/semantic/cold.md", "dormant", 2000, now, "")
	// A trace runs the shorter line the contract's overrides set: dormant at
	// 90 where a card sinks at 365.
	trace := writeNote(t, root, "memory/episodic/a-trace.md", "active", 120, now, "")
	writeNote(t, root, "memory/episodic/a-fresh-trace.md", "active", 40, now, "")
	// The classes the machinery does not move, however old.
	writeNote(t, root, "memory/crystallized/a-lesson.md", "active", 4000, now, "")
	writeNote(t, root, "memory/entities/someone.md", "active", 4000, now, "")
	writeNote(t, root, "memory/mocs/a-map.md", "active", 4000, now, "")
	// Pinned is the one word that exempts.
	writeNote(t, root, "memory/semantic/pinned.md", "pinned", 4000, now, "")

	plan, err := PlanLifecycle(root, "", contract, now, 0)
	if err != nil {
		t.Fatal(err)
	}

	if got := relsOf(plan.Demoted); strings.Join(got, ",") != trace+","+sinks {
		t.Errorf("demoted = %v, want the silent card and the silent trace only", got)
	}
	if got := relsOf(plan.Archived); strings.Join(got, ",") != archives {
		t.Errorf("archived = %v, want the dormant note past the archive line", got)
	}
	if len(plan.Deleted) != 0 {
		t.Errorf("deleted = %v, want nothing: no note here is in the archive", relsOf(plan.Deleted))
	}

	// The list is not the act. Naming a note archived while moving nothing is
	// the arrangement this landing replaced, so the intent is asserted too:
	// where the file goes, and that it is stamped on the way.
	var moved bool
	for _, in := range plan.Intents {
		if in.Rel != archives {
			continue
		}
		moved = true
		if in.To != "archive/"+archives {
			t.Errorf("the archive intent moves to %q, want the mirrored archive path", in.To)
		}
		if !strings.Contains(string(in.After), "lifecycle: archived") {
			t.Error("the note is moved without being stamped archived")
		}
	}
	if !moved {
		t.Error("the note past the archive line was named and not moved")
	}
}

func TestATraceRunsTheShorterLine(t *testing.T) {
	root := t.TempDir()
	now := time.Date(2026, 9, 18, 9, 0, 0, 0, time.UTC)
	contract := axisContract(t)

	// 120 days: past `episodic`'s 90 and nowhere near a card's 365.
	writeNote(t, root, "memory/episodic/a-trace.md", "active", 120, now, "")
	writeNote(t, root, "memory/semantic/a-card.md", "active", 120, now, "")

	plan, err := PlanLifecycle(root, "", contract, now, 0)
	if err != nil {
		t.Fatal(err)
	}
	if got := relsOf(plan.Demoted); strings.Join(got, ",") != "memory/episodic/a-trace.md" {
		t.Errorf("demoted = %v; the class override is not being read", got)
	}

	// And with no contract, both run the shared line and neither sinks.
	bare, err := PlanLifecycle(root, "", nil, now, 0)
	if err != nil {
		t.Fatal(err)
	}
	if len(bare.Demoted) != 0 {
		t.Errorf("with no contract, demoted = %v, want nothing at 120 days", relsOf(bare.Demoted))
	}
}

func TestADeletionNeedsBothClocks(t *testing.T) {
	root := t.TempDir()
	now := time.Date(2026, 9, 18, 9, 0, 0, 0, time.UTC)
	contract := axisContract(t)

	// Silent for eight years and archived seven years ago: due.
	due := writeNote(t, root, "archive/memory/semantic/ancient.md", "archived", 3000, now,
		"lifecycle_since: 2019-01-01\n")
	// Silent for eight years and archived this morning — by hand, or by last
	// night's pass. Not due: the wait is from the archive move, not from the
	// silence, or a note archived today would be deleted tonight.
	writeNote(t, root, "archive/memory/semantic/just-archived.md", "archived", 3000, now,
		"lifecycle_since: "+now.Format("2006-01-02")+"\n")
	// In the archive and not yet silent long enough.
	writeNote(t, root, "archive/memory/semantic/young.md", "archived", 2000, now,
		"lifecycle_since: 2020-01-01\n")

	plan, err := PlanLifecycle(root, "", contract, now, 0)
	if err != nil {
		t.Fatal(err)
	}
	if got := relsOf(plan.Deleted); strings.Join(got, ",") != due {
		t.Errorf("deleted = %v, want the one note past both clocks", got)
	}
}

func TestAnArchivedNoteMovedBackReturnsToActive(t *testing.T) {
	root := t.TempDir()
	now := time.Date(2026, 9, 18, 9, 0, 0, 0, time.UTC)
	contract := axisContract(t)

	// The file is in its class directory and still carries the stamp. Where the
	// file is wins: the operator put it back, and nothing they move is moved
	// back by the night.
	back := writeNote(t, root, "memory/semantic/returned.md", "archived", 4000, now, "")
	writeNote(t, root, "archive/memory/semantic/still-away.md", "archived", 4000, now,
		"lifecycle_since: "+now.Format("2006-01-02")+"\n")

	plan, err := PlanLifecycle(root, "", contract, now, 0)
	if err != nil {
		t.Fatal(err)
	}
	if got := relsOf(plan.Returned); strings.Join(got, ",") != back {
		t.Errorf("returned = %v, want the note sitting in its class", got)
	}
	for _, in := range plan.Intents {
		if in.Rel == back && !strings.Contains(string(in.After), "lifecycle: active") {
			t.Error("the returned note was not stamped active")
		}
	}
}

func TestTheCapHoldsEachActSeparately(t *testing.T) {
	root := t.TempDir()
	now := time.Date(2026, 9, 18, 9, 0, 0, 0, time.UTC)
	contract := axisContract(t)

	for _, name := range []string{"a", "b", "c"} {
		writeNote(t, root, "memory/semantic/silent-"+name+".md", "active", 400, now, "")
		writeNote(t, root, "memory/semantic/cold-"+name+".md", "dormant", 2000, now, "")
	}

	plan, err := PlanLifecycle(root, "", contract, now, 2)
	if err != nil {
		t.Fatal(err)
	}
	if len(plan.Demoted) != 2 {
		t.Errorf("demoted %d, want the cap's 2", len(plan.Demoted))
	}
	if len(plan.Archived) != 2 {
		t.Errorf("archived %d, want the cap's 2", len(plan.Archived))
	}
	if plan.Capped != 2 {
		t.Errorf("capped %d, want the one held back from each act", plan.Capped)
	}
}

func TestTheContractsCapIsRead(t *testing.T) {
	contract := axisContract(t)
	if got := DemotionCap(contract, 0); got != 25 {
		t.Errorf("cap = %d, want the contract's 25", got)
	}
	if got := DemotionCap(contract, 3); got != 3 {
		t.Errorf("cap = %d, want the flag to win for a supervised run", got)
	}
	if got := DemotionCap(nil, 0); got != DefaultDemotionCap {
		t.Errorf("cap = %d, want the package default with no contract", got)
	}
}

// The rule that replaced "no policy outcome ever deletes a memory".
func TestTheManifestIsWrittenBeforeTheFileGoes(t *testing.T) {
	root := t.TempDir()
	now := time.Date(2026, 9, 18, 9, 0, 0, 0, time.UTC)
	contract := axisContract(t)
	rel := writeNote(t, root, "archive/memory/semantic/ancient.md", "archived", 3000, now,
		"lifecycle_since: 2019-01-01\n")

	plan, err := PlanLifecycle(root, "", contract, now, 0)
	if err != nil {
		t.Fatal(err)
	}
	rows := DeletionRows(root, plan.Intents, plan.Deleted)
	if len(rows) != 1 {
		t.Fatalf("%d manifest rows, want one per deletion", len(rows))
	}
	if rows[0].Rel != rel || rows[0].SHA256 == "" || rows[0].Title == "" {
		t.Errorf("row %+v does not name the note well enough to find it again", rows[0])
	}

	path, err := WriteDeletionManifest(root, "run-1", rows, now)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(filepath.ToSlash(path), PurgeManifestDir) {
		t.Errorf("manifest at %s, want it beside the other purge manifests", path)
	}
	blob, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("the manifest is not on disk: %v", err)
	}
	var back map[string]any
	if err := json.Unmarshal(blob, &back); err != nil {
		t.Fatalf("the manifest is not readable: %v", err)
	}
	if back["count"].(float64) != 1 {
		t.Errorf("manifest counts %v, want 1", back["count"])
	}
	// And the file it names is still there — the manifest comes first.
	if _, err := os.Stat(filepath.Join(root, filepath.FromSlash(rel))); err != nil {
		t.Error("the note was deleted before its manifest was written")
	}
}

func TestTheForwardListsNameWhatIsComing(t *testing.T) {
	root := t.TempDir()
	now := time.Date(2026, 9, 18, 9, 0, 0, 0, time.UTC)
	contract := axisContract(t)

	// Ten days short of the sink line, and ten short of the archive line.
	sinking := writeNote(t, root, "memory/semantic/nearly-dormant.md", "active", 355, now, "")
	archiving := writeNote(t, root, "memory/semantic/nearly-archived.md", "dormant", 1815, now, "")
	// Well short of either: not coming within thirty days.
	writeNote(t, root, "memory/semantic/fine.md", "active", 100, now, "")

	plan, err := PlanLifecycle(root, "", contract, now, 0)
	if err != nil {
		t.Fatal(err)
	}
	if got := relsOf(plan.SinkingSoon); strings.Join(got, ",") != sinking {
		t.Errorf("sinking within 30 days = %v, want the one note", got)
	}
	if got := relsOf(plan.ArchivingSoon); strings.Join(got, ",") != archiving {
		t.Errorf("archiving within 30 days = %v, want the one note", got)
	}
}

// The operator's own edit of `lifecycle`, made in Obsidian rather than through
// a lane that journals.
func TestAHandEditIsATouchAndTheNightLeavesItAlone(t *testing.T) {
	root := t.TempDir()
	engine := t.TempDir()
	now := time.Date(2026, 9, 18, 9, 0, 0, 0, time.UTC)
	contract := axisContract(t)

	// The night sank it last month; the operator has since put it back to
	// `active` by hand, and the file is four hundred days silent — so without
	// this rule tonight's pass would sink it straight back.
	rel := writeNote(t, root, "memory/semantic/argued-with.md", "active", 400, now, "")
	if err := AppendLifecycleJournal(engine, rel, "active", "dormant",
		"silent 380 days", "run-0", now.AddDate(0, -1, 0)); err != nil {
		t.Fatal(err)
	}

	plan, err := PlanLifecycle(root, engine, contract, now, 0)
	if err != nil {
		t.Fatal(err)
	}
	if got := relsOf(plan.Touched); strings.Join(got, ",") != rel {
		t.Errorf("touched = %v, want the note the operator edited", got)
	}
	if len(plan.Demoted) != 0 {
		t.Errorf("demoted = %v; the night re-sank a note the operator had just "+
			"put back", relsOf(plan.Demoted))
	}
}

// And a note the night itself moved last time is not mistaken for one the
// operator touched.
func TestTheNightsOwnLastMoveIsNotAHandEdit(t *testing.T) {
	root := t.TempDir()
	engine := t.TempDir()
	now := time.Date(2026, 9, 18, 9, 0, 0, 0, time.UTC)
	contract := axisContract(t)

	rel := writeNote(t, root, "memory/semantic/sank.md", "dormant", 2000, now, "")
	if err := AppendLifecycleJournal(engine, rel, "active", "dormant",
		"silent 380 days", "run-0", now.AddDate(0, -1, 0)); err != nil {
		t.Fatal(err)
	}

	plan, err := PlanLifecycle(root, engine, contract, now, 0)
	if err != nil {
		t.Fatal(err)
	}
	if len(plan.Touched) != 0 {
		t.Errorf("touched = %v, want nothing: the journal and the file agree",
			relsOf(plan.Touched))
	}
	if got := relsOf(plan.Archived); strings.Join(got, ",") != rel {
		t.Errorf("archived = %v, want the pass to carry on with its own note", got)
	}
}

// planAndApply is one night of the lifecycle pass, applied through a journal
// whose governance lines land in engine.
func planAndApply(t *testing.T, root, engine string, now time.Time) LifecyclePlan {
	t.Helper()
	plan, err := PlanLifecycle(root, engine, axisContract(t), now, 0)
	if err != nil {
		t.Fatal(err)
	}
	journal, err := OpenJournal(engine)
	if err != nil {
		t.Fatal(err)
	}
	if err := applyAll(journal, root, "run-"+now.Format("20060102"), plan.Intents, now, 0, &Report{}); err != nil {
		t.Fatal(err)
	}
	return plan
}

// recallOn records a genuine recall of the note on day, in the sidecar the
// pass reads.
func recallOn(t *testing.T, root, slug string, day time.Time) {
	t.Helper()
	blob, _ := json.Marshal(map[string]any{"version": 1, "entries": map[string]any{
		slug: map[string]any{"last_access": day.Format("2006-01-02")}}})
	if err := os.WriteFile(filepath.Join(root, ".lifecycle.json"), blob, 0o644); err != nil {
		t.Fatal(err)
	}
}

func journalLinesFor(t *testing.T, engine, rel string) []lifecycleLine {
	t.Helper()
	blob, _ := os.ReadFile(filepath.Join(engine, LifecycleJournalName))
	var out []lifecycleLine
	for _, raw := range strings.Split(string(blob), "\n") {
		var line lifecycleLine
		if json.Unmarshal([]byte(raw), &line) == nil && line.Rel == rel {
			out = append(out, line)
		}
	}
	return out
}

// Task 187: the operator's edit of `dormant` back to `active` is journaled as
// theirs, once, with `lifecycle_since` stamped, and the note's quiet time
// counts from that day. It is not sunk the next night, nor on any night within
// the line, and it is sunk once it has been quiet for the full line again.
func TestAHandEditIsJournaledAsTheOperatorsAndTheClockRestartsFromIt(t *testing.T) {
	root, engine := t.TempDir(), t.TempDir()
	edit := time.Date(2026, 10, 5, 9, 0, 0, 0, time.UTC)
	rel := writeNote(t, root, "memory/semantic/put-back.md", "active", 400, edit, "")
	if err := AppendLifecycleJournal(engine, rel, "active", "dormant", "silent 370 days",
		"run-0", edit.AddDate(0, -1, 0)); err != nil {
		t.Fatal(err)
	}

	plan := planAndApply(t, root, engine, edit)
	if got := relsOf(plan.Touched); strings.Join(got, ",") != rel {
		t.Fatalf("touched = %v, want the note the operator edited", got)
	}
	lines := journalLinesFor(t, engine, rel)
	if len(lines) != 2 {
		t.Fatalf("journal lines for the note = %+v, want the night's sink and the operator's edit", lines)
	}
	if got := lines[1]; got.Actor != ActorOperator || got.From != "dormant" || got.To != "active" {
		t.Errorf("the edit's line = %+v, want the operator, dormant → active", got)
	}
	raw, _ := os.ReadFile(filepath.Join(root, filepath.FromSlash(rel)))
	if !strings.Contains(string(raw), "lifecycle_since: 2026-10-05\n") {
		t.Errorf("the note is not stamped with the day the edit was found:\n%s", raw)
	}

	for _, after := range []int{1, 100, 364, 365} {
		plan := planAndApply(t, root, engine, edit.AddDate(0, 0, after))
		if len(plan.Demoted) != 0 || len(plan.Touched) != 0 || len(plan.Intents) != 0 {
			t.Errorf("%d days after the edit: demoted %v, touched %v, %d intents; want nothing",
				after, relsOf(plan.Demoted), relsOf(plan.Touched), len(plan.Intents))
		}
	}
	if got := len(journalLinesFor(t, engine, rel)); got != 2 {
		t.Errorf("journal lines after the quiet nights = %d, want still 2: an edit is journaled once", got)
	}
	plan = planAndApply(t, root, engine, edit.AddDate(0, 0, 366))
	if got := relsOf(plan.Demoted); strings.Join(got, ",") != rel {
		t.Errorf("a full line of quiet after the edit: demoted %v, want the note", got)
	}
}

// Task 187: a note the operator sinks by hand — one no writer ever journaled —
// stays `dormant`. A recall from before the edit does not bring it back; a
// genuine recall after it does.
func TestAHandSinkStaysDormantUntilARecallAfterIt(t *testing.T) {
	root, engine := t.TempDir(), t.TempDir()
	edit := time.Date(2026, 10, 5, 9, 0, 0, 0, time.UTC)
	rel := writeNote(t, root, "memory/semantic/set-aside.md", "active", 40, edit, "")
	recallOn(t, root, "set-aside", edit.AddDate(0, 0, -10))
	p := filepath.Join(root, filepath.FromSlash(rel))
	raw, _ := os.ReadFile(p)
	if err := os.WriteFile(p, []byte(strings.Replace(string(raw), "lifecycle: active", "lifecycle: dormant", 1)), 0o644); err != nil {
		t.Fatal(err)
	}

	plan := planAndApply(t, root, engine, edit)
	if got := relsOf(plan.Touched); strings.Join(got, ",") != rel {
		t.Fatalf("touched = %v, want the hand sink", got)
	}
	if lines := journalLinesFor(t, engine, rel); len(lines) != 1 || lines[0].Actor != ActorOperator ||
		lines[0].From != "active" || lines[0].To != "dormant" {
		t.Errorf("journal = %+v, want one line: the operator, active → dormant", lines)
	}
	plan = planAndApply(t, root, engine, edit.AddDate(0, 0, 1))
	if len(plan.Revived) != 0 || len(plan.Intents) != 0 {
		t.Errorf("the next night: revived %v, %d intents; a recall from before the edit brought it back",
			relsOf(plan.Revived), len(plan.Intents))
	}
	recallOn(t, root, "set-aside", edit.AddDate(0, 0, 3))
	plan = planAndApply(t, root, engine, edit.AddDate(0, 0, 4))
	if got := relsOf(plan.Revived); strings.Join(got, ",") != rel {
		t.Errorf("after a recall that followed the edit: revived %v, want the note", got)
	}
}

// Task 187, the operator's ruling of 2026-10-04: a dormant note returns only on
// a genuine recall after its `lifecycle_since`. Enrichment's sink, journaled as
// the machinery's, restamps `updated` as it writes; that is no recall.
func TestEnrichmentsSinkIsNotUndoneByItsOwnRewrite(t *testing.T) {
	root, engine := t.TempDir(), t.TempDir()
	now := time.Date(2026, 10, 5, 9, 0, 0, 0, time.UTC)
	rel := writeNote(t, root, "memory/semantic/below-the-floor.md", "dormant", 60, now,
		"lifecycle_since: 2026-09-19\nupdated: 2026-10-01\n")
	if err := AppendLifecycleJournal(engine, rel, "active", "dormant",
		"enrichment: a second verdict below the floor", "", time.Date(2026, 9, 19, 9, 0, 0, 0, time.UTC)); err != nil {
		t.Fatal(err)
	}
	recallOn(t, root, "below-the-floor", time.Date(2026, 9, 10, 0, 0, 0, 0, time.UTC))
	plan := planAndApply(t, root, engine, now)
	if len(plan.Revived) != 0 || len(plan.Touched) != 0 {
		t.Errorf("revived %v, touched %v; want it left dormant", relsOf(plan.Revived), relsOf(plan.Touched))
	}
	recallOn(t, root, "below-the-floor", now)
	plan = planAndApply(t, root, engine, now.AddDate(0, 0, 1))
	if got := relsOf(plan.Revived); strings.Join(got, ",") != rel {
		t.Errorf("after a recall: revived %v, want the note", got)
	}
}

// Editing a note to `pinned` exempts it: journaled as the operator's, and never
// moved again, however long it stays quiet.
func TestEditingToPinnedExemptsTheNote(t *testing.T) {
	root, engine := t.TempDir(), t.TempDir()
	now := time.Date(2026, 10, 5, 9, 0, 0, 0, time.UTC)
	rel := writeNote(t, root, "memory/semantic/keep.md", "pinned", 3000, now, "")
	if err := AppendLifecycleJournal(engine, rel, "active", "dormant", "silent", "run-0", now.AddDate(-5, 0, 0)); err != nil {
		t.Fatal(err)
	}
	plan := planAndApply(t, root, engine, now)
	if lines := journalLinesFor(t, engine, rel); len(lines) != 2 || lines[1].Actor != ActorOperator || lines[1].To != "pinned" {
		t.Errorf("journal = %+v, want the operator's pin after the night's sink", lines)
	}
	for _, years := range []int{1, 5, 10} {
		plan = planAndApply(t, root, engine, now.AddDate(years, 0, 1))
		if len(plan.Intents) != 0 {
			t.Errorf("%d years on: %d intents for a pinned note", years, len(plan.Intents))
		}
	}
}

// A journal line that ends where no file can be — `purged` — says nothing about
// the file at that path now, which is a new note: it is no hand edit.
func TestAPurgedPathHoldsANewNoteNotAHandEdit(t *testing.T) {
	root, engine := t.TempDir(), t.TempDir()
	now := time.Date(2026, 10, 5, 9, 0, 0, 0, time.UTC)
	rel := writeNote(t, root, "memory/semantic/again.md", "active", 10, now, "")
	if err := AppendLifecycleJournal(engine, rel, "active", "purged", "purge manifest", "", now.AddDate(0, -1, 0)); err != nil {
		t.Fatal(err)
	}
	if plan := planAndApply(t, root, engine, now); len(plan.Touched) != 0 || len(plan.Intents) != 0 {
		t.Errorf("touched %v, %d intents; want nothing", relsOf(plan.Touched), len(plan.Intents))
	}
}

// Task 191: the four lessons the memory junk review found each carried
// `superseded_by` naming the lesson that replaced it, and each still sat in
// `crystallized/` beside its replacement, a second answer to one question. The
// night retires such a lesson to the archive, stamped and journaled, once its
// successor is on disk.
func TestASupersededLessonRetiresToTheArchive(t *testing.T) {
	root := t.TempDir()
	engine := t.TempDir()
	now := time.Date(2026, 10, 15, 9, 0, 0, 0, time.UTC)

	keep1 := "memory/crystallized/progress-md-is-the-only-thing-that-survives.md"
	keep2 := "memory/crystallized/reachability-over-inventory-for-security-findings.md"
	writeNote(t, root, keep1, "pinned", 20, now, "")
	writeNote(t, root, keep2, "pinned", 20, now, "")
	by := func(rel string) string { return "superseded_by: " + rel + "\n" }
	retired := []string{
		writeNote(t, root, "memory/crystallized/plan-state-written-for-the-next-session.md", "superseded", 20, now, by(keep1)),
		writeNote(t, root, "memory/crystallized/task-closure-is-a-durable-write.md", "superseded", 20, now, by(keep1)),
		writeNote(t, root, "memory/crystallized/reachability-over-presence.md", "superseded", 20, now, by(keep2)),
		// The successor named by its link, as a lesson's own fields name notes.
		writeNote(t, root, "memory/crystallized/security-findings-need-context-not-more-scanning.md", "superseded", 20, now,
			"superseded_by: \"[[reachability-over-inventory-for-security-findings]]\"\n"),
	}
	// Left where they are: a successor that is not on disk, the operator's pin,
	// and a copy outside the lessons, which the copies job keeps by design.
	orphan := writeNote(t, root, "memory/crystallized/its-successor-is-gone.md", "superseded", 20, now,
		by("memory/crystallized/no-such-lesson.md"))
	pinned := writeNote(t, root, "memory/crystallized/pinned-anyway.md", "pinned", 20, now, by(keep1))
	card := writeNote(t, root, "memory/semantic/a-copy.md", "superseded", 20, now, by("memory/semantic/"+filepath.Base(keep1)))
	writeNote(t, root, "memory/semantic/"+filepath.Base(keep1), "active", 20, now, "")

	plan := planAndApply(t, root, engine, now)

	sort.Strings(retired)
	if got, want := strings.Join(relsOf(plan.Retired), ","), strings.Join(retired, ","); got != want {
		t.Errorf("retired = %v\nwant %v", relsOf(plan.Retired), retired)
	}
	if len(plan.Archived) != 0 {
		t.Errorf("a retirement is not a silent note's archive: archived = %v", relsOf(plan.Archived))
	}
	for _, rel := range retired {
		if _, err := os.Stat(filepath.Join(root, rel)); !os.IsNotExist(err) {
			t.Errorf("%s is still in crystallized/", rel)
		}
		raw, err := os.ReadFile(filepath.Join(root, ArchiveDestination(rel)))
		if err != nil {
			t.Errorf("%s is not in the archive: %v", rel, err)
			continue
		}
		if !strings.Contains(string(raw), "lifecycle: archived\n") || !strings.Contains(string(raw), "lifecycle_since: 2026-10-15\n") {
			t.Errorf("%s was not stamped archived:\n%s", rel, raw)
		}
		lines := journalLinesFor(t, engine, rel)
		if len(lines) == 0 || lines[len(lines)-1].To != "archived" || lines[len(lines)-1].From != "superseded" {
			t.Errorf("%s: journal = %+v, want superseded → archived", rel, lines)
		}
	}
	for _, rel := range []string{orphan, pinned, card, keep1, keep2} {
		if _, err := os.Stat(filepath.Join(root, rel)); err != nil {
			t.Errorf("%s moved, and it should have stayed: %v", rel, err)
		}
	}
}

// A lesson the cap holds back is retired on a later night, not skipped for good.
func TestTheCapHoldsRetirementsToo(t *testing.T) {
	root := t.TempDir()
	now := time.Date(2026, 10, 15, 9, 0, 0, 0, time.UTC)
	keep := writeNote(t, root, "memory/crystallized/the-keeper.md", "active", 20, now, "")
	for _, n := range []string{"a", "b", "c"} {
		writeNote(t, root, "memory/crystallized/dup-"+n+".md", "superseded", 20, now, "superseded_by: "+keep+"\n")
	}
	plan, err := PlanLifecycle(root, "", axisContract(t), now, 2)
	if err != nil {
		t.Fatal(err)
	}
	if len(plan.Retired) != 2 || plan.Capped != 1 {
		t.Errorf("retired %d, capped %d; want 2 and 1", len(plan.Retired), plan.Capped)
	}
}

// The review of #893 (task 191, #895): a lesson retires only when following
// `superseded_by` reaches a live lesson — one in `crystallized/`, not itself,
// and not superseded — so a cycle or a pointer to itself retires nothing.
func TestALessonRetiresOnlyToALiveSuccessor(t *testing.T) {
	now := time.Date(2026, 10, 15, 9, 0, 0, 0, time.UTC)
	by := func(rel string) string { return "superseded_by: " + rel + "\n" }

	t.Run("two lessons naming each other both stay", func(t *testing.T) {
		root, engine := t.TempDir(), t.TempDir()
		writeNote(t, root, "memory/crystallized/a.md", "active", 20, now, by("memory/crystallized/b.md"))
		writeNote(t, root, "memory/crystallized/b.md", "active", 20, now, by("memory/crystallized/a.md"))
		if p := planAndApply(t, root, engine, now); len(p.Retired) != 0 {
			t.Errorf("retired %v from a cycle", relsOf(p.Retired))
		}
	})
	t.Run("a lesson naming itself stays", func(t *testing.T) {
		root, engine := t.TempDir(), t.TempDir()
		writeNote(t, root, "memory/crystallized/a.md", "active", 20, now, "superseded_by: \"[[a]]\"\n")
		if p := planAndApply(t, root, engine, now); len(p.Retired) != 0 {
			t.Errorf("retired %v as superseded by itself", relsOf(p.Retired))
		}
	})
	t.Run("a chain to a live end retires every link but the end", func(t *testing.T) {
		root, engine := t.TempDir(), t.TempDir()
		writeNote(t, root, "memory/crystallized/a.md", "active", 20, now, by("memory/crystallized/b.md"))
		writeNote(t, root, "memory/crystallized/b.md", "active", 20, now, by("memory/crystallized/c.md"))
		c := writeNote(t, root, "memory/crystallized/c.md", "active", 20, now, "")
		p := planAndApply(t, root, engine, now)
		if got := strings.Join(relsOf(p.Retired), ","); got != "memory/crystallized/a.md,memory/crystallized/b.md" {
			t.Errorf("retired %s, want a and b", got)
		}
		if _, err := os.Stat(filepath.Join(root, c)); err != nil {
			t.Errorf("the live end moved: %v", err)
		}
	})
	t.Run("a chain through a lesson already archived still reaches its end", func(t *testing.T) {
		root, engine := t.TempDir(), t.TempDir()
		writeNote(t, root, "memory/crystallized/a.md", "active", 20, now, by("memory/crystallized/b.md"))
		writeNote(t, root, "archive/memory/crystallized/b.md", "archived", 20, now,
			"lifecycle_since: 2026-10-14\n"+by("memory/crystallized/c.md"))
		writeNote(t, root, "memory/crystallized/c.md", "active", 20, now, "")
		if p := planAndApply(t, root, engine, now); strings.Join(relsOf(p.Retired), ",") != "memory/crystallized/a.md" {
			t.Errorf("retired %v, want a", relsOf(p.Retired))
		}
	})
	t.Run("a chain whose end is gone stays", func(t *testing.T) {
		root, engine := t.TempDir(), t.TempDir()
		writeNote(t, root, "memory/crystallized/a.md", "active", 20, now, by("memory/crystallized/b.md"))
		writeNote(t, root, "archive/memory/crystallized/b.md", "archived", 20, now,
			"lifecycle_since: 2026-10-14\n"+by("memory/crystallized/gone.md"))
		if p := planAndApply(t, root, engine, now); len(p.Retired) != 0 {
			t.Errorf("retired %v with no live end", relsOf(p.Retired))
		}
	})
}

// The operator moves a retired lesson back and sets it active. The night that
// finds the edit journals it as theirs, and no later night retires it again:
// nothing the operator moves is moved back (#895).
func TestALessonTheOperatorPutBackStays(t *testing.T) {
	root, engine := t.TempDir(), t.TempDir()
	now := time.Date(2026, 10, 15, 9, 0, 0, 0, time.UTC)
	writeNote(t, root, "memory/crystallized/keep.md", "pinned", 20, now, "")
	old := writeNote(t, root, "memory/crystallized/old.md", "active", 20, now, "superseded_by: memory/crystallized/keep.md\n")
	if p := planAndApply(t, root, engine, now); len(p.Retired) != 1 {
		t.Fatalf("night 1 retired %v", relsOf(p.Retired))
	}
	os.Remove(filepath.Join(root, ArchiveDestination(old)))
	writeNote(t, root, old, "active", 20, now, "superseded_by: memory/crystallized/keep.md\n")
	n2 := now.AddDate(0, 0, 1)
	if p := planAndApply(t, root, engine, n2); len(p.Touched) != 1 || len(p.Retired) != 0 {
		t.Fatalf("night 2: touched %v, retired %v; want the hand edit journaled and nothing retired",
			relsOf(p.Touched), relsOf(p.Retired))
	}
	for night := 3; night <= 4; night++ {
		if p := planAndApply(t, root, engine, now.AddDate(0, 0, night-1)); len(p.Retired) != 0 {
			t.Errorf("night %d retired the lesson the operator put back: %v", night, relsOf(p.Retired))
		}
	}
}

// The second review (#895): only the operator's undoing of an archive holds a
// lesson in place. An unrelated hand edit long before — an unpin — does not
// stop a lesson superseded later from retiring.
func TestAnUnrelatedOperatorEditDoesNotHoldALessonBack(t *testing.T) {
	root, engine := t.TempDir(), t.TempDir()
	now := time.Date(2026, 10, 15, 9, 0, 0, 0, time.UTC)
	writeNote(t, root, "memory/crystallized/keep.md", "pinned", 20, now, "")
	old := writeNote(t, root, "memory/crystallized/old.md", "active", 20, now, "")
	if err := EnsureLifecycleJournalAs(engine, old, "pinned", "active", "unpinned by hand", "run-0",
		ActorOperator, now.AddDate(0, -3, 0)); err != nil {
		t.Fatal(err)
	}
	writeNote(t, root, old, "superseded", 20, now, "superseded_by: memory/crystallized/keep.md\n")
	for night := 0; night < 3; night++ {
		if p := planAndApply(t, root, engine, now.AddDate(0, 0, night)); len(p.Retired) == 1 {
			return
		}
	}
	t.Errorf("a superseded lesson with a live successor was never retired")
}

// A successor written with CRLF line endings is read like any other: its own
// `superseded_by` closes the cycle (#895).
func TestACRLFSuccessorStillClosesACycle(t *testing.T) {
	root, engine := t.TempDir(), t.TempDir()
	now := time.Date(2026, 10, 15, 9, 0, 0, 0, time.UTC)
	writeNote(t, root, "memory/crystallized/a.md", "active", 20, now, "superseded_by: memory/crystallized/b.md\n")
	b := writeNote(t, root, "memory/crystallized/b.md", "superseded", 20, now, "superseded_by: memory/crystallized/a.md\n")
	raw, _ := os.ReadFile(filepath.Join(root, b))
	os.WriteFile(filepath.Join(root, b), []byte(strings.ReplaceAll(string(raw), "\n", "\r\n")), 0o644)
	if p := planAndApply(t, root, engine, now); len(p.Retired) != 0 {
		t.Errorf("retired %v from a cycle through a CRLF successor", relsOf(p.Retired))
	}
}

// The third review (#895): the operator's undoing of an archive holds for good,
// not only while it is the journal's last line — a pin and an unpin after it do
// not lift it.
func TestALessonPutBackStaysThroughLaterEdits(t *testing.T) {
	root, engine := t.TempDir(), t.TempDir()
	now := time.Date(2026, 10, 15, 9, 0, 0, 0, time.UTC)
	writeNote(t, root, "memory/crystallized/keep.md", "pinned", 20, now, "")
	old := writeNote(t, root, "memory/crystallized/old.md", "active", 20, now, "superseded_by: memory/crystallized/keep.md\n")
	if p := planAndApply(t, root, engine, now); len(p.Retired) != 1 {
		t.Fatalf("night 1 retired %v", relsOf(p.Retired))
	}
	os.Remove(filepath.Join(root, ArchiveDestination(old)))
	writeNote(t, root, old, "active", 20, now, "superseded_by: memory/crystallized/keep.md\n")
	planAndApply(t, root, engine, now.AddDate(0, 0, 1))
	writeNote(t, root, old, "pinned", 20, now, "superseded_by: memory/crystallized/keep.md\n")
	planAndApply(t, root, engine, now.AddDate(0, 0, 2))
	writeNote(t, root, old, "active", 20, now, "superseded_by: memory/crystallized/keep.md\n")
	planAndApply(t, root, engine, now.AddDate(0, 0, 3))
	if p := planAndApply(t, root, engine, now.AddDate(0, 0, 4)); len(p.Retired) != 0 {
		t.Errorf("night 5 retired the lesson the operator put back: %v", relsOf(p.Retired))
	}
}

// A successor's `lifecycle` is read case-blind, as every other reader reads it.
func TestASuccessorSupersededInCapitalsIsNotLive(t *testing.T) {
	root, engine := t.TempDir(), t.TempDir()
	now := time.Date(2026, 10, 15, 9, 0, 0, 0, time.UTC)
	writeNote(t, root, "memory/crystallized/a.md", "active", 20, now, "superseded_by: memory/crystallized/b.md\n")
	writeNote(t, root, "memory/crystallized/b.md", "Superseded", 20, now, "")
	if p := planAndApply(t, root, engine, now); len(p.Retired) != 0 {
		t.Errorf("retired %v to a superseded successor", relsOf(p.Retired))
	}
}

// The fourth review (#895): a fresh lesson written at a retired lesson's freed
// path (an arc's synthesis always lands at the same name) is not one the
// operator put back. The night's hand-edit pass journals it as theirs, from
// `archived`, so the hold also asks the disk: a put-back leaves no copy in the
// archive, and the fresh lesson sits beside the retired one.
func TestAFreshLessonAtARetiredPathIsNotHeldAsAPutBack(t *testing.T) {
	root, engine := t.TempDir(), t.TempDir()
	now := time.Date(2026, 10, 15, 9, 0, 0, 0, time.UTC)
	writeNote(t, root, "memory/crystallized/keep.md", "pinned", 20, now, "")
	arc := writeNote(t, root, "memory/crystallized/agentm-v5.md", "superseded", 20, now,
		"superseded_by: memory/crystallized/keep.md\n")
	if p := planAndApply(t, root, engine, now); len(p.Retired) != 1 {
		t.Fatalf("night 1 retired %v", relsOf(p.Retired))
	}
	// The crystallizer writes a new lesson at the freed path; the retired one
	// stays in the archive.
	writeNote(t, root, arc, "pinned", 0, now, "")
	planAndApply(t, root, engine, now.AddDate(0, 0, 1))
	// Later it is superseded in its turn.
	writeNote(t, root, arc, "superseded", 0, now, "superseded_by: memory/crystallized/keep.md\n")
	for night := 2; night < 6; night++ {
		if p := planAndApply(t, root, engine, now.AddDate(0, 0, night)); len(p.Retired) == 1 {
			return
		}
	}
	t.Errorf("the fresh lesson was held as a put-back and never retired")
}

// A retired lesson keeps its archive path, and a later lesson written at the
// freed one still has to be able to follow it there (#897): under a free name,
// with the first copy left as it was.
func TestAnArchiveMoveTakesAFreeNameWhenTheSlotHoldsAnotherNote(t *testing.T) {
	now := time.Date(2026, 10, 15, 9, 0, 0, 0, time.UTC)
	const old = "---\nlifecycle: archived\nlifecycle_since: 2026-09-01\n---\n\nThe retired lesson.\n"
	cases := []struct {
		name, rel, state string
		silent           int
		extra            string
	}{
		{"a superseded lesson", "memory/crystallized/a.md", "superseded", 20, "superseded_by: memory/crystallized/keep.md\n"},
		{"a silent note", "memory/semantic/a.md", "dormant", 4000, ""},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			root, engine := t.TempDir(), t.TempDir()
			writeNote(t, root, "memory/crystallized/keep.md", "pinned", 20, now, "")
			slot := filepath.Join(root, ArchiveDestination(c.rel))
			os.MkdirAll(filepath.Dir(slot), 0o755)
			if err := os.WriteFile(slot, []byte(old), 0o644); err != nil {
				t.Fatal(err)
			}
			// A live note already owns `a-2`, so the name has to pass it by.
			writeNote(t, root, filepath.ToSlash(filepath.Join(filepath.Dir(c.rel), "a-2.md")), "pinned", 20, now, "")
			writeNote(t, root, c.rel, c.state, c.silent, now, c.extra)

			p := planAndApply(t, root, engine, now)

			want := strings.TrimSuffix(ArchiveDestination(c.rel), ".md") + "-3.md"
			moves := append(append([]Move(nil), p.Retired...), p.Archived...)
			if len(moves) != 1 || p.ArchivedTo[c.rel] != want {
				t.Fatalf("moves = %+v to %v, want %s → %s", moves, p.ArchivedTo, c.rel, want)
			}
			if _, err := os.Stat(filepath.Join(root, c.rel)); !os.IsNotExist(err) {
				t.Errorf("%s did not move", c.rel)
			}
			if raw, err := os.ReadFile(filepath.Join(root, want)); err != nil || !strings.Contains(string(raw), "lifecycle: archived\n") {
				t.Errorf("%s: %v\n%s", want, err, raw)
			}
			if raw, _ := os.ReadFile(slot); string(raw) != old {
				t.Errorf("the first copy changed:\n%s", raw)
			}
		})
	}
}

// The same note, already in the archive under the slot's name or a suffixed
// one, is not filed there a second time.
func TestAnArchiveMoveDoesNotFileASecondCopyOfTheSameNote(t *testing.T) {
	now := time.Date(2026, 10, 15, 9, 0, 0, 0, time.UTC)
	const rel = "memory/crystallized/a.md"
	// `a-3.md` sits past a free `a-2.md`.
	for _, held := range []string{"a.md", "a-2.md", "a-3.md"} {
		t.Run(held, func(t *testing.T) {
			root, engine := t.TempDir(), t.TempDir()
			writeNote(t, root, "memory/crystallized/keep.md", "pinned", 20, now, "")
			writeNote(t, root, rel, "superseded", 20, now, "superseded_by: memory/crystallized/keep.md\n")
			raw, _ := os.ReadFile(filepath.Join(root, rel))
			dir := filepath.Join(root, "archive/memory/crystallized")
			os.MkdirAll(dir, 0o755)
			if held != "a.md" {
				os.WriteFile(filepath.Join(dir, "a.md"), []byte("---\nlifecycle: archived\n---\n\nAnother.\n"), 0o644)
			}
			os.WriteFile(filepath.Join(dir, held), []byte(SetLifecycle(string(raw), "archived", "2026-09-01")), 0o644)

			planAndApply(t, root, engine, now)

			entries, _ := os.ReadDir(dir)
			if want := map[string]int{"a.md": 1, "a-2.md": 2, "a-3.md": 2}[held]; len(entries) != want {
				t.Errorf("the archive holds %d files, want %d", len(entries), want)
			}
			if _, err := os.Stat(filepath.Join(root, rel)); err != nil {
				t.Errorf("the note moved over its own copy: %v", err)
			}
		})
	}
}

// The vault's disk ignores case, so a slot held as `A.md` is held.
func TestAnArchiveSlotHeldUnderAnotherCaseIsHeld(t *testing.T) {
	root := t.TempDir()
	dir := filepath.Join(root, "archive", "memory", "crystallized")
	os.MkdirAll(dir, 0o755)
	if err := os.WriteFile(filepath.Join(dir, "A.md"), []byte("---\nlifecycle: archived\n---\n\nThe retired lesson.\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	got := archiveSlot(root, "memory/crystallized/a.md", "---\nlifecycle: superseded\n---\n\nA different lesson.\n", map[string]bool{"a": true})
	if want := "archive/memory/crystallized/a-2.md"; got != want {
		t.Errorf("archiveSlot = %q, want %q", got, want)
	}
}

// The night's note names the path a note actually went to, suffix and all.
func TestTheNightsNoteNamesASuffixedArchivePath(t *testing.T) {
	const rel, to = "memory/crystallized/a.md", "archive/memory/crystallized/a-2.md"
	p := LifecyclePlan{ArchivedTo: map[string]string{rel: to}}
	if got := archivedAt(p, rel); got != to {
		t.Errorf("archivedAt = %q, want %q", got, to)
	}
	p.Retired = []Move{{rel, 0}}
	out, _ := renderNightSections(&Report{Plan: p})
	if !strings.Contains(out, "moved to `"+to+"`") {
		t.Errorf("the note does not name %s:\n%s", to, out)
	}
}
