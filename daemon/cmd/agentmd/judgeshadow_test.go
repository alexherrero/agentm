package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/enrich"
)

// The judge's shadow (task 232), through whole nights of the command against
// the model stub and the ledger stub.

const shadowModel = "cheap-m"

// shadowKernel rewrites the night's kernel config with the shadow's two keys.
func (n *stubNight) shadowKernel(model, until string) {
	n.t.Helper()
	body := `{"plugins.obsidian-vault.memory_root": "agent", "daemon.embedder_url": "http://127.0.0.1:1"`
	if model != "" {
		body += `, "enrich.judge_shadow_model": "` + model + `"`
	}
	if until != "" {
		body += `, "enrich.judge_shadow_until": "` + until + `"`
	}
	if err := os.WriteFile(n.kernel, []byte(body+"}"), 0o644); err != nil {
		n.t.Fatal(err)
	}
}

func (n *stubNight) shadowLog() []enrich.ShadowRecord {
	n.t.Helper()
	recs, err := enrich.ReadShadowLog(filepath.Join(n.state, enrich.ShadowLogFile), time.Time{})
	if err != nil {
		n.t.Fatal(err)
	}
	return recs
}

func shadowCards(n *stubNight) {
	n.put("agent/memory/semantic/keep-git-out-of-drive.md", twoCards+"Drive corrupts git.\n")
	n.put("agent/memory/semantic/keep-the-wall.md", twoCards+"The wall stays.\n")
}

func tomorrow() string { return time.Now().AddDate(0, 0, 1).Format("2006-01-02") }

func TestTheShadowIsGatedBookedAndNeverChangesTheNight(t *testing.T) {
	// The same two cards on a night without the shadow, for the outcome to match.
	plain := newStubNight(t)
	shadowCards(plain)
	want := plain.run(sameAnswer)

	n := newStubNight(t)
	log := ledgerStub(t)
	t.Setenv("AGENTMD_STUB_SHADOW_MODEL", shadowModel)
	// The shadow rejects, naming a claim; the real judge says grounded.
	t.Setenv("AGENTMD_STUB_SHADOW_VERDICT", `{"grounded": false, "unsupported": ["a claim the cheap model made up"]}`)
	n.shadowKernel(shadowModel, tomorrow())
	shadowCards(n)

	got := n.run(sameAnswer)
	if got.Enriched != want.Enriched || got.Failed != want.Failed || got.Refused != want.Refused ||
		got.ModelCalls != want.ModelCalls || got.StoppedBy != want.StoppedBy {
		t.Fatalf("the shadow changed the night: with %+v, without %+v", got, want)
	}
	if got.Enriched != 2 {
		t.Fatalf("enriched %d, want both cards", got.Enriched)
	}

	// Gated and booked: every shadow call asked, and settled, under its own check.
	var asks, settles int
	for _, l := range ledgerLog(t, log) {
		switch {
		case strings.HasPrefix(l, "ask --check agentmd judge-shadow --model "+shadowModel+"\t"):
			asks++
		case strings.HasPrefix(l, "settle --check agentmd judge-shadow ") && strings.Contains(l, `"total_cost_usd":`):
			settles++
		}
	}
	if asks != 2 || settles != 2 {
		t.Fatalf("%d asks and %d settles under agentmd judge-shadow; want 2 of each:\n%s",
			asks, settles, strings.Join(ledgerLog(t, log), "\n"))
	}

	recs := n.shadowLog()
	if len(recs) != 2 {
		t.Fatalf("%d shadow records, want 2", len(recs))
	}
	for _, r := range recs {
		if r.Real != enrich.ShadowGrounded || r.Shadow != enrich.ShadowRejected || r.ShadowModel != shadowModel ||
			r.ShadowCost <= 0 || r.RealCost <= 0 {
			t.Errorf("record = %+v", r)
		}
	}
	raw, _ := os.ReadFile(filepath.Join(n.state, enrich.ShadowLogFile))
	for _, text := range []string{"Drive corrupts git", "The wall stays", "made up", "keep-the-wall"} {
		if strings.Contains(string(raw), text) {
			t.Errorf("the log holds %q", text)
		}
	}
}

func TestARefusedShadowCallIsSkippedAndTheNightGoesOn(t *testing.T) {
	n := newStubNight(t)
	log := ledgerStub(t)
	t.Setenv("LEDGER_STUB_DENY", "judge-shadow")
	n.shadowKernel(shadowModel, tomorrow())
	shadowCards(n)

	run := n.run(sameAnswer)
	if run.Enriched != 2 || run.StoppedBy != "" || run.Failed != 0 {
		t.Fatalf("enriched %d failed %d stopped by %q; a refused shadow must not touch the night",
			run.Enriched, run.Failed, run.StoppedBy)
	}
	if recs := n.shadowLog(); len(recs) != 0 {
		t.Fatalf("a refused shadow call was logged: %+v", recs)
	}
	var shadowSettles int
	for _, l := range ledgerLog(t, log) {
		if strings.HasPrefix(l, "settle --check agentmd judge-shadow") {
			shadowSettles++
		}
	}
	if shadowSettles != 0 {
		t.Errorf("%d settles for calls that never ran", shadowSettles)
	}
}

func TestTheShadowIsOffByDefaultAndStopsAtItsEndDate(t *testing.T) {
	yesterday := time.Now().AddDate(0, 0, -1).Format("2006-01-02")
	for name, kernel := range map[string][2]string{
		"no keys":           {"", ""},
		"model, no end":     {shadowModel, ""},
		"end, no model":     {"", tomorrow()},
		"end date has gone": {shadowModel, yesterday},
	} {
		t.Run(name, func(t *testing.T) {
			n := newStubNight(t)
			log := ledgerStub(t)
			t.Setenv("AGENTMD_STUB_SHADOW_MODEL", shadowModel)
			t.Setenv("AGENTMD_STUB_SHADOW_VERDICT", `{"grounded": false, "unsupported": ["x"]}`)
			n.shadowKernel(kernel[0], kernel[1])
			shadowCards(n)
			run := n.run(sameAnswer)
			if run.Enriched != 2 {
				t.Fatalf("enriched %d", run.Enriched)
			}
			if recs := n.shadowLog(); len(recs) != 0 {
				t.Fatalf("shadow records: %+v", recs)
			}
			for _, l := range ledgerLog(t, log) {
				if strings.Contains(l, "judge-shadow") {
					t.Errorf("the shadow asked the ledger: %q", l)
				}
			}
		})
	}
}

func TestTheReportComputesBothRejectionRates(t *testing.T) {
	n := newStubNight(t)
	n.shadowKernel(shadowModel, tomorrow())
	l := enrich.NewShadowLog(n.state)
	now := time.Now()
	add := func(real, shadow string, age time.Duration) {
		if err := l.Append(enrich.ShadowRecord{TS: now.Add(-age), Item: "i", RealModel: "opus", ShadowModel: shadowModel,
			Real: real, Shadow: shadow, RealCost: 0.30, ShadowCost: 0.02}); err != nil {
			t.Fatal(err)
		}
	}
	add("grounded", "grounded", time.Hour)
	add("rejected", "rejected", time.Hour)
	add("rejected", "grounded", time.Hour)
	add("grounded", "grounded", time.Hour)
	add("grounded", "error", time.Hour)
	add("rejected", "rejected", 30*24*time.Hour) // outside -days 7

	args := []string{"-config", n.kernel, "-vault", n.vault, "-index", n.idx}
	out := captureStdout(t, func() error { return cmdJudgeShadowReport(append(args, "-days", "7")) })
	for _, want := range []string{
		"items judged by both: 4 (the shadow could not answer 1 more)",
		"real judge rejected:   2 (50.0%)",
		"shadow judge rejected: 1 (25.0%)",
		"agreement: 3 of 4 (75.0%)",
		"cost: shadow $0.1000",
		"on: " + shadowModel,
	} {
		if !strings.Contains(out, want) {
			t.Errorf("report lacks %q:\n%s", want, out)
		}
	}
	all := captureStdout(t, func() error { return cmdJudgeShadowReport(args) })
	if !strings.Contains(all, "items judged by both: 5") {
		t.Errorf("without -days the whole log counts:\n%s", all)
	}

	empty := newStubNight(t)
	out = captureStdout(t, func() error {
		return cmdJudgeShadowReport([]string{"-config", empty.kernel, "-vault", empty.vault, "-index", empty.idx})
	})
	if !strings.Contains(out, "nothing logged") || !strings.Contains(out, "(off)") {
		t.Errorf("empty report:\n%s", out)
	}
}
