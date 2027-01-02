package main

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/enrich"
	"github.com/alexherrero/agentm/daemon/internal/index"
)

// A memory card the operator filed by hand, driven through the night itself: an
// older pass version stamped it, so it is owed the deep pass, and the model
// scores it far below the floor while proposing another kind, title and name.
// Beside it sit the same card without the line, which shows what that answer
// does to an unmarked card, one whose line has another value, and a marked card
// in the inbox, where the line does nothing.
func TestAFixtureNightLeavesAHandFiledCardFiled(t *testing.T) {
	buildNightStub(t)
	const (
		markedRel = "agent/memory/semantic/marked-card.md"
		plainRel  = "agent/memory/semantic/plain-card.md"
		inboxRel  = "agent/inbox/dropped-card.md"
		wrongRel  = "agent/memory/semantic/wrong-card.md"
		operator  = "Pin the clock in any test that compares dates.\n"
	)
	card := "---\ntitle: Pin the clock in date tests\ntype: reference\nstatus: active\n" +
		"filing_confidence: high\nfiled_by: operator\ncreated: 2026-05-20\n" +
		"enriched_by: enrich/1+prompt/000000000000\nenriched_at: 2026-09-01T00:00:00Z\n---\n\n" + operator
	plain := strings.Replace(card, "filed_by: operator\n", "", 1)

	t.Setenv("AGENTMD_STUB_ANSWER", `{"title": "Clock pinning", "slug": "clock-pinning", `+
		`"type": "workflow", "summary": "Fixed clocks survive midnight.", "tags": ["testing"], `+
		`"confidence": 0.10, "body": "A fixed clock keeps the comparison stable."}`)
	t.Setenv("AGENTMD_STUB_VERDICT", `{"grounded": true}`)
	state := t.TempDir()
	t.Setenv("AGENTM_STATE_DIR", state)
	t.Setenv("AGENTM_STORAGE_RULES", "")
	os.Unsetenv("AGENTM_STORAGE_RULES")
	vault := t.TempDir()
	writeRules(t, vault, "reference", "workflow")
	kernel := filepath.Join(t.TempDir(), "agentm-config.json")
	if err := os.WriteFile(kernel, []byte(`{"plugins.obsidian-vault.memory_root": "agent", `+
		`"daemon.embedder_url": "http://127.0.0.1:1"}`), 0o644); err != nil {
		t.Fatal(err)
	}
	idxPath := filepath.Join(t.TempDir(), "index.db")
	x, err := index.Open(idxPath, vault, "agent", false)
	if err != nil {
		t.Fatal(err)
	}
	putNote(t, x, vault, markedRel, card)
	putNote(t, x, vault, plainRel, plain)
	putNote(t, x, vault, inboxRel, card)
	putNote(t, x, vault, wrongRel, strings.Replace(card, "filed_by: operator", "filed_by: model", 1))
	// A link keeps the wrong-value card's name, so the night cannot give it the
	// one the plain card takes. The night never reads this note.
	putNote(t, x, vault, "personal/Home/list.md", "---\ntitle: List\n---\n\n[[wrong-card]]\n")
	x.Close()
	// A card just written to the inbox is left to settle until the next night.
	yesterday := time.Now().Add(-24 * time.Hour)
	if err := os.Chtimes(filepath.Join(vault, filepath.FromSlash(inboxRel)), yesterday, yesterday); err != nil {
		t.Fatal(err)
	}

	if err := cmdEnrich([]string{"-config", kernel, "-vault", vault, "-index", idxPath, "-yes"}); err != nil {
		t.Fatalf("the night: %v", err)
	}

	raw, err := os.ReadFile(filepath.Join(state, "enrich-runs.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	var run enrichRun
	if err := json.Unmarshal(raw, &run); err != nil {
		t.Fatal(err)
	}
	if run.Enriched != 4 || run.Failed != 0 {
		t.Fatalf("the night enriched %d and failed %d, want 4 and 0: %v", run.Enriched, run.Failed, run.Errors)
	}
	// The marked card counts by the status it kept; the rest are below the floor.
	if v := run.Verdicts; v.Active != 1 || v.BelowFloor != 3 || v.Ideas != 0 || v.Sank != 0 {
		t.Errorf("verdicts %+v, want 1 filed active, 3 below the floor and no ideas", v)
	}

	// read returns a card off disk and reports which lines its frontmatter
	// holds.
	read := func(rel string) (string, func(string) bool) {
		t.Helper()
		b, err := os.ReadFile(filepath.Join(vault, filepath.FromSlash(rel)))
		if err != nil {
			t.Fatalf("the card left %s: %v", rel, err)
		}
		note := string(b)
		front, _, ok := strings.Cut(strings.TrimPrefix(note, "---\n"), "\n---\n")
		if !ok {
			t.Fatalf("no frontmatter in %s:\n%s", rel, note)
		}
		return note, func(line string) bool { return strings.Contains("\n"+front+"\n", "\n"+line+"\n") }
	}

	marked, has := read(markedRel)
	for _, want := range []string{
		"title: Pin the clock in date tests", "type: reference", "status: active",
		"filing_confidence: high", "filed_by: operator", "lifecycle: active",
		"summary: Fixed clocks survive midnight.", "tags: [testing]", "confidence: 0.10",
	} {
		if !has(want) {
			t.Errorf("the marked card lacks %q:\n%s", want, marked)
		}
	}
	if got := enrich.FrontmatterValue(marked, "enriched_by"); got != enrich.PassVersion {
		t.Errorf("enriched_by %q, want this pass %q", got, enrich.PassVersion)
	}
	if !strings.Contains(marked, "\n## Added by dreaming (") || !strings.Contains(marked, operator) {
		t.Errorf("the night did not add its section below the operator's text:\n%s", marked)
	}

	// Without the line the same answer unfiles and renames the card.
	renamed, has := read("agent/memory/semantic/clock-pinning.md")
	for _, want := range []string{"title: Clock pinning", "type: workflow", "status: unfiled", "filing_confidence: low"} {
		if !has(want) {
			t.Errorf("the unmarked card lacks %q:\n%s", want, renamed)
		}
	}

	// Any other value is judged like no line at all.
	wrong, has := read(wrongRel)
	for _, want := range []string{"title: Clock pinning", "type: workflow", "status: unfiled", "filing_confidence: low", "filed_by: model"} {
		if !has(want) {
			t.Errorf("the card with another value lacks %q:\n%s", want, wrong)
		}
	}

	// In the inbox the line does nothing, though the night keeps it.
	dropped, has := read(inboxRel)
	for _, want := range []string{"title: Clock pinning", "status: unfiled", "filing_confidence: low", "filed_by: operator"} {
		if !has(want) {
			t.Errorf("the inbox card lacks %q:\n%s", want, dropped)
		}
	}
}

// A card that cannot be read when its judgment comes back is not written: with
// nothing to compose over, the night would put a new card where the operator's
// was and never see the mark. Here the card goes while the model is answering.
func TestANightThatCannotReReadACardWritesNothing(t *testing.T) {
	const rel = "agent/memory/semantic/marked-card.md"
	source := strings.Replace(nightStubSource, "func main() {\n",
		"func main() {\n\tos.Remove(os.Getenv(\"AGENTMD_STUB_REMOVE\"))\n", 1)
	stub := t.TempDir()
	src := filepath.Join(stub, "main.go")
	if err := os.WriteFile(src, []byte(source), 0o644); err != nil {
		t.Fatal(err)
	}
	bin := filepath.Join(stub, "claude")
	if runtime.GOOS == "windows" {
		bin += ".exe"
	}
	if out, err := exec.Command("go", "build", "-o", bin, src).CombinedOutput(); err != nil {
		t.Fatalf("building the model stub: %v\n%s", err, out)
	}
	t.Setenv("PATH", stub+string(os.PathListSeparator)+os.Getenv("PATH"))
	if found, err := exec.LookPath("claude"); err != nil || filepath.Dir(found) != stub {
		t.Fatalf("claude resolves to %q (%v), not to the stub", found, err)
	}

	t.Setenv("AGENTMD_STUB_ANSWER", `{"title": "Clock pinning", "type": "reference", `+
		`"summary": "Fixed clocks survive midnight.", "confidence": 0.10}`)
	t.Setenv("AGENTMD_STUB_VERDICT", `{"grounded": true}`)
	state := t.TempDir()
	t.Setenv("AGENTM_STATE_DIR", state)
	t.Setenv("AGENTM_STORAGE_RULES", "")
	os.Unsetenv("AGENTM_STORAGE_RULES")
	vault := t.TempDir()
	writeRules(t, vault, "reference")
	kernel := filepath.Join(t.TempDir(), "agentm-config.json")
	if err := os.WriteFile(kernel, []byte(`{"plugins.obsidian-vault.memory_root": "agent", `+
		`"daemon.embedder_url": "http://127.0.0.1:1"}`), 0o644); err != nil {
		t.Fatal(err)
	}
	idxPath := filepath.Join(t.TempDir(), "index.db")
	x, err := index.Open(idxPath, vault, "agent", false)
	if err != nil {
		t.Fatal(err)
	}
	putNote(t, x, vault, rel, "---\ntitle: Pin the clock\ntype: reference\nstatus: active\n"+
		"filed_by: operator\n---\n\nPin the clock.\n")
	x.Close()
	t.Setenv("AGENTMD_STUB_REMOVE", filepath.Join(vault, filepath.FromSlash(rel)))

	if err := cmdEnrich([]string{"-config", kernel, "-vault", vault, "-index", idxPath, "-yes"}); err != nil {
		t.Fatalf("the night: %v", err)
	}

	left, err := os.ReadDir(filepath.Join(vault, "agent/memory/semantic"))
	if err != nil {
		t.Fatal(err)
	}
	if len(left) != 0 {
		t.Errorf("the night wrote %s over a card it could not read", left[0].Name())
	}
	raw, err := os.ReadFile(filepath.Join(state, "enrich-runs.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	var run enrichRun
	if err := json.Unmarshal(raw, &run); err != nil {
		t.Fatal(err)
	}
	if run.Failed != 1 || run.Enriched != 0 {
		t.Errorf("the night enriched %d and failed %d, want 0 and 1: %v", run.Enriched, run.Failed, run.Errors)
	}
}
