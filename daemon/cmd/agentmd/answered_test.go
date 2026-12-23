package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/enrich"
	"github.com/alexherrero/agentm/daemon/internal/index"
)

func opusMeter() *enrich.Meter {
	m := enrich.NewMeter()
	m.Record(enrich.CallRecord{Label: "judge", Job: "summarize", Model: "opus", Answered: "claude-opus-5-6",
		Tier: enrich.TierStrong, Usage: enrich.Usage{Calls: 1, OutputTokens: 7, CostUSD: 0.5}})
	return m
}

// Vault task 244: every nightly record says which model answered, by its full
// id and in the same field, whatever short name the job asked for. Each command
// runs against the stub, and the id is read back from the line it wrote; the
// enrichment night's is in TestAnEnrichNightIsBookedCallByCall.
func TestEveryNightlyRecordNamesTheModelThatAnswered(t *testing.T) {
	n := newStubNight(t)
	ledgerStub(t)
	rule := "---\ntitle: %s\ntype: convention\nstatus: active\nlifecycle: active\ncreated: 2026-08-01\n---\n\n%s\n"
	n.put("agent/memory/semantic/tests-are-sacred.md", fmt.Sprintf(rule, "Tests are sacred", "Never weaken a test."))
	n.put("agent/memory/semantic/fix-the-code.md", fmt.Sprintf(rule, "Fix the code", "Fix the code, not the test."))
	for i, day := range []string{"2026-08-01", "2026-08-20", "2026-09-10"} {
		n.put(fmt.Sprintf("agent/memory/semantic/c%d.md", i), fmt.Sprintf("---\ntitle: c\nstatus: active\ncreated: %s\n"+
			"updated: %s\nsource_session: s%d\ntags: [git-worktree]\n---\n\nWhat happened with `git worktree`.\n", day, day, i))
	}
	n.put("agent/memory/episodic/s1.md", "---\ntitle: a session\nkind: session-trace\ncreated: 2026-10-16\n"+
		"day: 2026-10-16\nsession: s1\nslug: s-s1\n---\n\n## Ideas\n\n```jsonl\n"+
		`{"remark": "We should also look into automating the recordings, as that is tedious by hand.", `+
		`"rule": "explicit follow-up suggestion", "first_request": false, "transcript": "s.jsonl", `+
		`"message": "m1", "context": "operator: automate it", "filed_key": "k1"}`+"\n```\n")
	x, err := index.Open(n.idx, n.vault, "agent", false)
	if err != nil {
		t.Fatal(err)
	}
	docs, err := x.PendingEmbeds("m", []string{"agent"}, 0)
	if err != nil {
		t.Fatal(err)
	}
	for _, d := range docs {
		if _, err := x.PutVectors("m", []index.VectorRow{{DocID: d.ID, MtimeNS: d.MtimeNS, Vec: []float32{1, 0}}}); err != nil {
			t.Fatal(err)
		}
	}
	x.Close()

	t.Setenv("AGENTMD_STUB_ANSWER", `{"verdict": "steering", "reason": "no"}`)
	common := []string{"-config", n.kernel, "-vault", n.vault, "-index", n.idx, "-model", "opus"}
	for file, run := range map[string]func() error{
		"restated-runs.jsonl":    func() error { return cmdRestated(common) },
		"idea-judge-runs.jsonl":  func() error { return cmdJudgeIdeas(append(common, "-report")) },
		"crystallize-runs.jsonl": func() error { return cmdCrystallize(append(common, "-yes")) },
	} {
		captureStdout(t, run)
		raw, err := os.ReadFile(filepath.Join(n.state, file))
		if err != nil {
			t.Fatal(err)
		}
		var back struct {
			Model    string         `json:"model"`
			Calls    int            `json:"model_calls"`
			Answered map[string]int `json:"answered"`
		}
		if err := json.Unmarshal(raw, &back); err != nil {
			t.Fatalf("%s: %v\n%s", file, err, raw)
		}
		if back.Model != "opus" || back.Calls == 0 || back.Answered["claude-opus-5-6"] != back.Calls {
			t.Errorf("%s: asked for %q, %d call(s), answered %v", file, back.Model, back.Calls, back.Answered)
		}
	}
}

// The line printed per call names the model that answered, and the one asked
// for when nothing did.
func TestTheCallLineNamesTheModelThatAnswered(t *testing.T) {
	m := opusMeter()
	var out bytes.Buffer
	say := callLinePrinter(m, &out)
	say(enrich.CallRecord{Label: "judge", Model: "opus", Answered: "claude-opus-5-6", Tier: "strong"})
	say(enrich.CallRecord{Label: "judge", Model: "opus", Tier: "strong"})
	lines := strings.Split(out.String(), "\n")
	if !strings.Contains(lines[0], "claude-opus-5-6/strong") || !strings.Contains(lines[1], "· opus/strong") {
		t.Errorf("the lines read:\n%s", out.String())
	}
}
