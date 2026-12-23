package dreaming

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// The record `recall_misses.py` writes: one missed card with a title, one
// whose title has quotes the Python reader leaves escaped, one with none, and
// a card given but not used.
const missesRecord = `{
 "night": "2026-12-22", "at": "2026-12-22T02:09:00Z",
 "window": {"from": "2026-12-16", "to": "2026-12-22"},
 "missed": [
  {"stem": "water-the-ferns", "title": "Water the ferns on Mondays", "project": "garden", "card": "memory/semantic/water-the-ferns.md"},
  {"stem": "quoted-title", "title": "Say \\\"please\\\" or \\\"thanks\\", "project": "general", "card": "memory/semantic/quoted-title.md"},
  {"stem": "no-title", "title": "", "project": "", "card": "memory/semantic/no-title.md"}
 ],
 "given_unused": [{"stem": "shown-and-ignored", "title": "Shown and ignored", "project": "garden"}],
 "unknown": [{"stem": "cannot-tell", "title": "Cannot tell", "project": "garden"}]
}`

func writeMisses(t *testing.T, state, night, text string) {
	t.Helper()
	dir := filepath.Join(state, "recall-misses")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, night+".json"), []byte(text), 0o644); err != nil {
		t.Fatal(err)
	}
}

// writeNight puts a plan's page and history on disk, as the pass does.
func writeNight(t *testing.T, root string, plan FacetPlan) {
	t.Helper()
	for _, in := range plan.Intents {
		abs := filepath.Join(root, filepath.FromSlash(in.Rel))
		if err := os.MkdirAll(filepath.Dir(abs), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(abs, in.After, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	if err := WriteNightHistory(root, plan); err != nil {
		t.Fatal(err)
	}
}

// Task 215 step 3: the page lists the cards recall may have missed, by name,
// with the window's dates, and leaves the two other kinds off. A miss is not
// an act: nothing in the vault moved.
func TestTheNightPageListsWhatRecallMayHaveMissed(t *testing.T) {
	root, state := t.TempDir(), t.TempDir()
	now := time.Date(2026, 12, 22, 3, 0, 0, 0, time.Local)
	writeMisses(t, state, "2026-12-22", missesRecord)

	plan := PlanDreamingFacet(root, axisContract(t), &Report{RecallMisses: ReadRecallMisses(state, now)}, now)
	if len(plan.Intents) != 1 {
		t.Fatalf("%d intents, want the page", len(plan.Intents))
	}
	body := string(plan.Intents[0].After)
	for _, want := range []string{
		"## Recall may have missed\n",
		"2026-12-16 to 2026-12-22",
		"- [[water-the-ferns]] — Water the ferns on Mondays (garden)\n",
		"- [[quoted-title]] — Say \"please\" or \"thanks\" (general)\n",
		"- [[no-title]]\n",
	} {
		if !strings.Contains(body, want) {
			t.Errorf("the page lacks %q:\n%s", want, body)
		}
	}
	for _, not := range []string{"shown-and-ignored", "cannot-tell"} {
		if strings.Contains(body, not) {
			t.Errorf("the page lists %q, which is not a miss:\n%s", not, body)
		}
	}
	if plan.Acts != 0 || plan.RecallMissed != 3 {
		t.Errorf("acts = %d and missed = %d, want 0 and 3", plan.Acts, plan.RecallMissed)
	}

	// The next night's page names the count on this night's line.
	writeNight(t, root, plan)
	next := &Report{Plan: LifecyclePlan{Demoted: []Move{{"memory/semantic/a.md", 400}}}}
	body = string(PlanDreamingFacet(root, axisContract(t), next, now.AddDate(0, 0, 1)).Intents[0].After)
	if !strings.Contains(body, "0 act(s), 3 possible recall miss(es)\n") {
		t.Errorf("the earlier night's line does not count its misses:\n%s", body)
	}
}

// A night with no missed card writes nothing new, whatever else its record holds.
func TestANightWithNoMissWritesNothing(t *testing.T) {
	now := time.Date(2026, 12, 22, 3, 0, 0, 0, time.Local)
	for name, text := range map[string]string{
		"empty":         `{"night": "2026-12-22", "missed": [], "given_unused": [], "unknown": []}`,
		"only unused":   `{"night": "2026-12-22", "missed": [], "given_unused": [{"stem": "a"}]}`,
		"torn":          `{"night": "2026-12-22", "missed": [{"st`,
		"another night": strings.Replace(missesRecord, `"night": "2026-12-22"`, `"night": "2026-12-21"`, 1),
	} {
		t.Run(name, func(t *testing.T) {
			root, state := t.TempDir(), t.TempDir()
			writeMisses(t, state, "2026-12-22", text)
			plan := PlanDreamingFacet(root, axisContract(t), &Report{RecallMisses: ReadRecallMisses(state, now)}, now)
			if len(plan.Intents) != 0 || plan.History != nil || plan.Rel != "" {
				t.Errorf("a night with no miss wrote its page: %+v", plan)
			}
		})
	}
}

// Only the night's own record is read: last night's misses are not tonight's.
func TestTheMissesAreReadForTheirOwnNightOnly(t *testing.T) {
	state := t.TempDir()
	now := time.Date(2026, 12, 22, 3, 0, 0, 0, time.Local)
	writeMisses(t, state, "2026-12-22", missesRecord)
	if got := ReadRecallMisses(state, now); got == nil || len(got.Missed) != 3 {
		t.Errorf("the night's record read as %+v", got)
	}
	if got := ReadRecallMisses(state, now.AddDate(0, 0, 1)); got != nil {
		t.Errorf("last night's record was read as tonight's: %+v", got)
	}
}

// A later pass the same day that moved nothing still sees the night's record.
// It must not replace the first pass's page, which holds what moved.
func TestAQuietSecondPassKeepsTheFirstPagesActs(t *testing.T) {
	root, state := t.TempDir(), t.TempDir()
	now := time.Date(2026, 12, 22, 3, 0, 0, 0, time.Local)
	writeMisses(t, state, "2026-12-22", missesRecord)
	first := &Report{Plan: LifecyclePlan{Demoted: []Move{{"memory/semantic/sank.md", 400}}},
		RecallMisses: ReadRecallMisses(state, now)}
	writeNight(t, root, PlanDreamingFacet(root, axisContract(t), first, now))

	again := PlanDreamingFacet(root, axisContract(t), &Report{RecallMisses: ReadRecallMisses(state, now)}, now.Add(10*time.Minute))
	if len(again.Intents) != 0 || again.History != nil {
		t.Errorf("a quiet second pass rewrote the page:\n%s", again.Intents[0].After)
	}
}

// The whole pass reads the record from the engine's state folder and puts it on
// the page, with nothing else to report.
func TestAPassPutsTheNightsMissesOnThePage(t *testing.T) {
	cfg, root := scratchConfig(t)
	now := time.Date(2026, 12, 22, 3, 0, 0, 0, time.Local)
	writeMisses(t, cfg.EngineStateDir, "2026-12-22", missesRecord)
	rep, err := Run(cfg, Options{Now: now, Force: true, Apply: true})
	if err != nil {
		t.Fatal(err)
	}
	page, err := os.ReadFile(filepath.Join(root, "diagnostics", "dreaming", "latest_night.md"))
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(page), "[[water-the-ferns]]") || rep.Facet.RecallMissed != 3 {
		t.Errorf("missed = %d; the page:\n%s", rep.Facet.RecallMissed, page)
	}
}
