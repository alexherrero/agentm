package main

// Whole nights of `agentmd restated`, against a stub judge that calls every pair
// it is shown the same rule.

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/config"
	"github.com/alexherrero/agentm/daemon/internal/dreaming"
	"github.com/alexherrero/agentm/daemon/internal/index"
)

const (
	keptRel   = "memory/semantic/tests-are-sacred.md"
	foldedRel = "memory/semantic/fix-the-code.md"
	keptCard  = "---\ntitle: Tests are sacred\ntype: convention\nstatus: active\nlifecycle: active\n" +
		"created: 2026-05-19\n---\n\nNever weaken a test.\n"
	foldedCard = "---\ntitle: Fix the code\ntype: convention\nstatus: active\nlifecycle: active\n" +
		"created: 2026-08-21\n---\n\nFix the code, not the test.\n"
)

type ruleNight struct{ *stubNight }

func newRuleNight(t *testing.T) ruleNight {
	t.Helper()
	n := ruleNight{newStubNight(t)}
	ledgerStub(t)
	n.put("agent/"+keptRel, keptCard)
	n.put("agent/"+foldedRel, foldedCard)
	x, err := index.Open(n.idx, n.vault, "agent", false)
	if err != nil {
		t.Fatal(err)
	}
	defer x.Close()
	docs, err := x.PendingEmbeds("m", []string{"agent"}, 0)
	if err != nil {
		t.Fatal(err)
	}
	for _, d := range docs {
		if _, err := x.PutVectors("m", []index.VectorRow{{DocID: d.ID, MtimeNS: d.MtimeNS, Vec: []float32{1, 0}}}); err != nil {
			t.Fatal(err)
		}
	}
	t.Setenv("AGENTMD_STUB_ANSWER", `{"verdict": "same", "reason": "one rule"}`)
	return n
}

// night runs one merging night that sees one pair, and returns its run record.
func (n ruleNight) night() restatedRun {
	n.t.Helper()
	run := n.record()
	if len(run.Pairs) != 1 {
		n.t.Fatalf("the night saw %d pairs: %+v", len(run.Pairs), run)
	}
	return run
}

// record runs one merging night and returns its run record.
func (n ruleNight) record() restatedRun {
	n.t.Helper()
	captureStdout(n.t, func() error {
		return cmdRestated([]string{"-config", n.kernel, "-vault", n.vault, "-index", n.idx, "-apply", "-yes"})
	})
	raw, err := os.ReadFile(filepath.Join(n.state, RestatedRunsFile))
	if err != nil {
		n.t.Fatal(err)
	}
	lines := bytes.Split(bytes.TrimSpace(raw), []byte("\n"))
	var run restatedRun
	if err := json.Unmarshal(lines[len(lines)-1], &run); err != nil {
		n.t.Fatal(err)
	}
	return run
}

// on sets the day the nights after it run on.
func (n ruleNight) on(day int) {
	was := restatedNow
	n.t.Cleanup(func() { restatedNow = was })
	restatedNow = func() time.Time { return time.Date(2026, 10, day, 3, 0, 0, 0, time.UTC) }
}

// vector gives a note's indexed text the stored vector vec.
func (n ruleNight) vector(name string, vec []float32) {
	n.t.Helper()
	x, err := index.Open(n.idx, n.vault, "agent", false)
	if err != nil {
		n.t.Fatal(err)
	}
	defer x.Close()
	docs, err := x.PendingEmbeds("other", []string{"agent"}, 0)
	if err != nil {
		n.t.Fatal(err)
	}
	for _, d := range docs {
		if strings.HasSuffix(d.Path, name) {
			if _, err := x.PutVectors("m", []index.VectorRow{{DocID: d.ID, MtimeNS: d.MtimeNS, Vec: vec}}); err != nil {
				n.t.Fatal(err)
			}
		}
	}
}

func (n ruleNight) read(rel string) string {
	n.t.Helper()
	raw, err := os.ReadFile(filepath.Join(n.vault, "agent", filepath.FromSlash(rel)))
	if err != nil {
		n.t.Fatal(err)
	}
	return string(raw)
}

func (n ruleNight) write(rel, text string) {
	n.t.Helper()
	if err := os.WriteFile(filepath.Join(n.vault, "agent", filepath.FromSlash(rel)), []byte(text), 0o644); err != nil {
		n.t.Fatal(err)
	}
}

func (n ruleNight) merged() {
	n.t.Helper()
	if !strings.Contains(n.read(keptRel), "supersedes: ") || !strings.Contains(n.read(foldedRel), "superseded_by: ") {
		n.t.Errorf("not merged:\n%s\n%s", n.read(keptRel), n.read(foldedRel))
	}
}

func TestAnUndoneMergeStaysUndone(t *testing.T) {
	n := newRuleNight(t)
	if run := n.night(); run.Merged != 1 {
		t.Fatalf("the first night: %+v", run)
	}
	n.merged()
	// Undone by hand, and both rules reworded since.
	kept := strings.Replace(keptCard, "Never weaken", "Never ever weaken", 1)
	folded := strings.Replace(foldedCard, "not the test", "and never the test", 1)
	n.write(keptRel, kept)
	n.write(foldedRel, folded)
	for night := 2; night <= 3; night++ {
		run := n.night()
		row := run.Pairs[0]
		if run.Merged != 0 || row.Merged || row.Verdict != "undone" || !strings.Contains(row.Reason, "you undid") {
			t.Errorf("night %d: %+v", night, row)
		}
		if run.ModelCalls != 0 || run.Judged != 0 {
			t.Errorf("night %d: an undone pair was judged", night)
		}
		if n.read(keptRel) != kept || n.read(foldedRel) != folded {
			t.Errorf("night %d wrote a note the operator had restored", night)
		}
		raw, err := os.ReadFile(filepath.Join(n.state, "dreaming", RestatedReviewFile))
		if err != nil || !strings.Contains(string(raw), `"undone"`) {
			t.Errorf("night %d: the review list does not show the pair: %v\n%s", night, err, raw)
		}
	}
}

// Only the survivor is written: the other rule changes between the check and
// its write. The run says the pair did not merge, and the next night merges it.
func TestAHalfWrittenMergeIsNoUndo(t *testing.T) {
	n := newRuleNight(t)
	edited := foldedCard + "\nAn edit made while the night ran.\n"
	apply := applyManifest
	t.Cleanup(func() { applyManifest = apply })
	applyManifest = withBeforeWrite(apply, func(rel string) {
		if rel == foldedRel {
			n.write(rel, edited)
		}
	})
	run := n.night()
	if run.Merged != 0 || run.Pairs[0].Merged || run.Pairs[0].Survivor != "" {
		t.Errorf("a half-written pair is recorded as merged: %+v", run.Pairs[0])
	}
	if !strings.Contains(n.read(keptRel), "supersedes: ") || n.read(foldedRel) != edited {
		t.Fatalf("want only the survivor written:\n%s\n%s", n.read(keptRel), n.read(foldedRel))
	}
	applyManifest = apply
	if run := n.night(); run.Merged != 1 || run.Pairs[0].Verdict != "same" {
		t.Errorf("the next night: %+v", run.Pairs[0])
	}
	n.merged()
}

// A night stopped between its two writes is finished by the next one, days
// later, which still makes its own merges.
func TestAnInterruptedMergeIsNoUndo(t *testing.T) {
	n := newRuleNight(t)
	block := filepath.Join(n.vault, "agent", filepath.FromSlash(foldedRel)) + ".dreaming.tmp"
	if err := os.Mkdir(block, 0o755); err != nil {
		t.Fatal(err)
	}
	n.on(1)
	if run := n.night(); run.Merged != 0 || len(run.Errors) == 0 {
		t.Fatalf("the stopped night: %+v", run)
	}
	if err := os.Remove(block); err != nil {
		t.Fatal(err)
	}
	survivor := n.read(keptRel)
	if !strings.Contains(survivor, "supersedes: ") || n.read(foldedRel) != foldedCard {
		t.Fatalf("want only the survivor written:\n%s\n%s", survivor, n.read(foldedRel))
	}
	// Another restated pair, new since the stopped night.
	for name, day := range map[string]string{"squash-merge": "2026-06-01", "one-commit": "2026-07-01"} {
		n.put("agent/memory/semantic/"+name+".md", "---\ntitle: "+name+"\ntype: convention\nstatus: active\n"+
			"lifecycle: active\ncreated: "+day+"\n---\n\nSquash every branch.\n")
		n.vector(name+".md", []float32{0, 1})
	}
	n.on(2)
	run := n.record()
	if len(run.Errors) != 0 || run.Merged != 1 {
		t.Errorf("the next night: merged %d, errors %v, %+v", run.Merged, run.Errors, run.Pairs)
	}
	n.merged()
	if got := n.read(keptRel); got != survivor {
		t.Errorf("the survivor was changed a second time:\n%s", got)
	}
	if !strings.Contains(n.read("memory/semantic/one-commit.md"), "superseded_by: ") {
		t.Errorf("the night's other pair was held back:\n%s", n.read("memory/semantic/one-commit.md"))
	}
	folded := n.read(foldedRel)
	n.on(3)
	run = n.record()
	for _, r := range run.Pairs {
		if r.Verdict == "undone" {
			t.Errorf("a finished merge was taken for an undo: %+v", r)
		}
	}
	if len(run.Errors) != 0 || n.read(keptRel) != survivor || n.read(foldedRel) != folded {
		t.Errorf("the night after: %+v", run)
	}
}

func TestTwoRulesOfOneDayWithNoTimeAreNotMerged(t *testing.T) {
	n := newRuleNight(t)
	folded := strings.Replace(foldedCard, "2026-08-21", "2026-05-19T09:00:00Z", 1)
	n.write(foldedRel, folded)
	run := n.night()
	row := run.Pairs[0]
	if run.Merged != 0 || row.Verdict != "same" || !strings.Contains(row.Reason, "not merged") {
		t.Errorf("row %+v", row)
	}
	if n.read(keptRel) != keptCard || n.read(foldedRel) != folded {
		t.Errorf("a note was written:\n%s\n%s", n.read(keptRel), n.read(foldedRel))
	}
	raw, _ := os.ReadFile(filepath.Join(n.state, "dreaming", RestatedReviewFile))
	if !strings.Contains(string(raw), "not merged") {
		t.Errorf("the review list does not say why:\n%s", raw)
	}
}

type manifestApplier = func(*config.Config, dreaming.Manifest, dreaming.ApplyManifestOptions) (dreaming.ManifestResult, error)

// withBeforeWrite is apply with a hand edit made between its check and a write.
func withBeforeWrite(apply manifestApplier, edit func(rel string)) manifestApplier {
	return func(cfg *config.Config, m dreaming.Manifest, opt dreaming.ApplyManifestOptions) (dreaming.ManifestResult, error) {
		opt.BeforeWrite = edit
		return apply(cfg, m, opt)
	}
}

// The survivor changes between the check and its write: the other rule is not
// written either, or the newer wording would drop out of use.
func TestASkippedSurvivorLeavesTheOtherRuleAlone(t *testing.T) {
	n := newRuleNight(t)
	edited := keptCard + "\nAn edit made while the night ran.\n"
	apply := applyManifest
	t.Cleanup(func() { applyManifest = apply })
	applyManifest = withBeforeWrite(apply, func(rel string) {
		if rel == keptRel {
			n.write(rel, edited)
		}
	})
	run := n.night()
	if run.Merged != 0 || run.Pairs[0].Merged {
		t.Errorf("recorded as merged: %+v", run.Pairs[0])
	}
	if n.read(keptRel) != edited || n.read(foldedRel) != foldedCard {
		t.Fatalf("want neither note written:\n%s\n%s", n.read(keptRel), n.read(foldedRel))
	}
	applyManifest = apply
	if run := n.night(); run.Merged != 1 || run.Pairs[0].Verdict != "same" {
		t.Errorf("the next night: %+v", run.Pairs[0])
	}
	n.merged()
}

func TestAnUndoneMergeWithBareSupersedesLinkStaysUndone(t *testing.T) {
	n := newRuleNight(t)
	withBare := strings.Replace(keptCard, "created: 2026-05-19\n",
		"created: 2026-05-19\nsupersedes: \"[[fix-the-code]]\"\n", 1)
	n.write(keptRel, withBare)
	if run := n.night(); run.Merged != 1 {
		t.Fatalf("the first night: %+v", run)
	}
	n.merged()
	n.write(keptRel, keptCard)
	n.write(foldedRel, foldedCard)
	run := n.night()
	row := run.Pairs[0]
	if run.Merged != 0 || row.Merged || row.Verdict != "undone" {
		t.Errorf("night 2 re-merged an undone pair: merged=%d row=%+v", run.Merged, row)
	}
}

// An undone pair reworded far below the similarity line is still listed, with
// its own similarity, and never judged.
func TestAnUndonePairBelowTheLineIsStillListed(t *testing.T) {
	n := newRuleNight(t)
	if run := n.night(); run.Merged != 1 {
		t.Fatalf("the first night: %+v", run)
	}
	n.write(keptRel, keptCard)
	n.write(foldedRel, strings.Replace(foldedCard, "Fix the code, not the test.", "Water the tomatoes.", 1))
	x, err := index.Open(n.idx, n.vault, "agent", false)
	if err != nil {
		t.Fatal(err)
	}
	// The two notes' vectors, turned until their similarity is 0.6.
	docs, err := x.PendingEmbeds("other", []string{"agent"}, 0)
	if err != nil {
		t.Fatal(err)
	}
	for _, d := range docs {
		vec := []float32{1, 0}
		if strings.HasSuffix(d.Path, "fix-the-code.md") {
			vec = []float32{0.6, 0.8}
		}
		if _, err := x.PutVectors("m", []index.VectorRow{{DocID: d.ID, MtimeNS: d.MtimeNS, Vec: vec}}); err != nil {
			t.Fatal(err)
		}
	}
	x.Close()
	run := n.night()
	row := run.Pairs[0]
	if row.Verdict != "undone" || row.Similarity < 0.599 || row.Similarity > 0.601 {
		t.Errorf("row %+v", row)
	}
	if run.Shortlisted != 0 || run.Judged != 0 || run.ModelCalls != 0 || run.Merged != 0 {
		t.Errorf("run %+v", run)
	}
	raw, _ := os.ReadFile(filepath.Join(n.state, "dreaming", RestatedReviewFile))
	if !strings.Contains(string(raw), `"undone"`) {
		t.Errorf("the review list does not show the pair:\n%s", raw)
	}
}

// An undone pair with nothing to compare is listed with no similarity at all.
func TestAnUndonePairWithNoVectorsListsNoSimilarity(t *testing.T) {
	n := newRuleNight(t)
	if run := n.night(); run.Merged != 1 {
		t.Fatalf("the first night: %+v", run)
	}
	n.write(keptRel, keptCard)
	n.write(foldedRel, foldedCard)
	// A vector of another width compares with nothing.
	n.vector("fix-the-code.md", []float32{1, 0, 0})
	if row := n.night().Pairs[0]; row.Verdict != "undone" {
		t.Fatalf("row %+v", row)
	}
	raw, err := os.ReadFile(filepath.Join(n.state, "dreaming", RestatedReviewFile))
	if err != nil {
		t.Fatal(err)
	}
	var review struct{ Pairs []map[string]any }
	if err := json.Unmarshal(raw, &review); err != nil || len(review.Pairs) != 1 {
		t.Fatalf("%v:\n%s", err, raw)
	}
	if got, ok := review.Pairs[0]["similarity"]; ok {
		t.Errorf("similarity %v, want no field", got)
	}
}

// A night that cannot finish what a stopped one left still judges, and merges
// nothing: its plan would be made from notes the journal still owes a write.
func TestANightThatCannotSettleAStoppedRunMergesNothing(t *testing.T) {
	n := newRuleNight(t)
	block := filepath.Join(n.vault, "agent", filepath.FromSlash(foldedRel)) + ".dreaming.tmp"
	if err := os.Mkdir(block, 0o755); err != nil {
		t.Fatal(err)
	}
	n.on(1)
	n.night()
	if err := os.Remove(block); err != nil {
		t.Fatal(err)
	}
	for name, day := range map[string]string{"squash-merge": "2026-06-01", "one-commit": "2026-07-01"} {
		n.put("agent/memory/semantic/"+name+".md", "---\ntitle: "+name+"\ntype: convention\nstatus: active\n"+
			"lifecycle: active\ncreated: "+day+"\n---\n\nSquash every branch.\n")
		n.vector(name+".md", []float32{0, 1})
	}
	notes := []string{keptRel, foldedRel, "memory/semantic/squash-merge.md", "memory/semantic/one-commit.md"}
	before := map[string]string{}
	for _, rel := range notes {
		before[rel] = n.read(rel)
	}

	// Another pass holds the lock while this night tries to settle, and is done
	// before the night would merge: the clock is read once for each.
	lock, err := dreaming.Acquire(dreaming.SingletonLockDir(n.state), time.Minute, 0)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { lock.Release() })
	n.on(2)
	day, reads := restatedNow, 0
	restatedNow = func() time.Time {
		if reads++; reads == 2 {
			lock.Release()
		}
		return day()
	}
	run := n.record()
	if len(run.Errors) != 1 || !strings.Contains(run.Errors[0], "finishing a stopped run") {
		t.Errorf("errors %v", run.Errors)
	}
	if run.Merged != 0 || run.Same != 2 {
		t.Errorf("merged %d of %d judged the same", run.Merged, run.Same)
	}
	for _, rel := range notes {
		if got := n.read(rel); got != before[rel] {
			t.Errorf("%s was written:\n%s", rel, got)
		}
	}

	n.on(3)
	if run := n.record(); len(run.Errors) != 0 || run.Merged != 1 {
		t.Errorf("the next night: merged %d, errors %v", run.Merged, run.Errors)
	}
	n.merged()
	if !strings.Contains(n.read("memory/semantic/one-commit.md"), "superseded_by: ") {
		t.Errorf("the other pair is not merged:\n%s", n.read("memory/semantic/one-commit.md"))
	}
}
