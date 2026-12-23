package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/enrich"
)

// TestMain keeps every test in this package away from the live spend ledger
// (task 229). A command that calls a model attaches the dreaming budget, and
// with nothing set that would find the installed release and book a stub's
// spend into this machine's night. Tests that exercise the gate set their own
// AGENTM_SPEND_LEDGER and scratch homes.
func TestMain(m *testing.M) {
	os.Setenv(spendLedgerEnv, "off")
	runner, err := os.MkdirTemp("", "agentmd-runner-")
	if err == nil {
		os.Setenv("AGENTM_RUNNER_HOME", runner)
	}
	code := m.Run()
	if runner != "" {
		os.RemoveAll(runner)
	}
	os.Exit(code)
}

// ledgerStubSource is a stand-in for spend_ledger.py, compiled so it runs on
// every platform: it logs each command with its stdin and answers from the
// environment.
const ledgerStubSource = `package main

import (
	"fmt"
	"io"
	"os"
	"strings"
)

func main() {
	args := os.Args[1:]
	in, _ := io.ReadAll(os.Stdin)
	if f, err := os.OpenFile(os.Getenv("LEDGER_STUB_LOG"), os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644); err == nil {
		fmt.Fprintf(f, "%s\t%s\n", strings.Join(args, " "), strings.TrimSpace(string(in)))
		f.Close()
	}
	if c := os.Getenv("LEDGER_STUB_EXIT"); c != "" && c != "0" {
		fmt.Fprint(os.Stderr, "the ledger broke")
		os.Exit(3)
	}
	switch args[0] {
	case "ask":
		a := os.Getenv("LEDGER_STUB_ASK")
		// One check refused, the rest answered as usual (task 232).
		if d := os.Getenv("LEDGER_STUB_DENY"); d != "" && strings.Contains(strings.Join(args, " "), d) {
			a = ` + "`" + `{"go": false, "why": "budget", "message": "the night is spent"}` + "`" + `
		}
		if a == "" {
			a = ` + "`" + `{"go": true, "mode": "quota", "hold": {"id": "h1", "night": "2026-12-12", "usd": 0.75}}` + "`" + `
		}
		fmt.Print(a)
	case "settle":
		fmt.Print(` + "`" + `{"counted_usd": 0.1}` + "`" + `)
	case "release":
		fmt.Print(` + "`" + `{"released": true}` + "`" + `)
	}
}
`

// ledgerStub builds the stub, points AGENTM_SPEND_LEDGER at it, and returns
// the path of its log.
func ledgerStub(t *testing.T) string {
	t.Helper()
	dir := t.TempDir()
	src := filepath.Join(dir, "main.go")
	if err := os.WriteFile(src, []byte(ledgerStubSource), 0o644); err != nil {
		t.Fatal(err)
	}
	bin := filepath.Join(dir, "spend-ledger")
	if runtime.GOOS == "windows" {
		bin += ".exe"
	}
	if out, err := exec.Command("go", "build", "-o", bin, src).CombinedOutput(); err != nil {
		t.Fatalf("building the ledger stub: %v\n%s", err, out)
	}
	log := filepath.Join(dir, "ledger.log")
	t.Setenv(spendLedgerEnv, bin)
	t.Setenv("LEDGER_STUB_LOG", log)
	t.Setenv("LEDGER_STUB_ASK", "")
	t.Setenv("LEDGER_STUB_EXIT", "")
	t.Setenv("LEDGER_STUB_DENY", "")
	return log
}

func ledgerLog(t *testing.T, path string) []string {
	t.Helper()
	raw, err := os.ReadFile(path)
	if os.IsNotExist(err) {
		return nil
	}
	if err != nil {
		t.Fatal(err)
	}
	return strings.Split(strings.TrimSpace(string(raw)), "\n")
}

func TestTheLedgerIsFoundByTheRule(t *testing.T) {
	home, _ := os.UserHomeDir()
	for _, tc := range []struct {
		ledger, root, agentmHome, want string
	}{
		{"off", "/r", "/h", ""},
		{"OFF", "", "", ""},
		{"/x/ledger", "/r", "/h", "/x/ledger"},
		{"", "/r", "/h", filepath.Join("/r", "scripts", "health", "spend_ledger.py")},
		{"", "", "/h", filepath.Join("/h", "scripts", "health", "spend_ledger.py")},
		{"", "", "", filepath.Join(home, ".local", "share", "agentm", "current", "scripts", "health", "spend_ledger.py")},
	} {
		t.Setenv(spendLedgerEnv, tc.ledger)
		t.Setenv("AGENTM_ROOT", tc.root)
		t.Setenv("AGENTM_HOME", tc.agentmHome)
		if got := spendLedgerPath(); got != tc.want {
			t.Errorf("ledger %q root %q home %q: got %q, want %q", tc.ledger, tc.root, tc.agentmHome, got, tc.want)
		}
	}
}

func TestOffRunsUnbookedAndSaysSo(t *testing.T) {
	t.Setenv(spendLedgerEnv, "off")
	g, notice := newSpendGate()
	if g != nil || !strings.Contains(notice, "neither bounded by the dreaming budget nor counted in it") {
		t.Errorf("gate %v, notice %q", g, notice)
	}
}

func TestTheClientReadsTheLedgersAnswers(t *testing.T) {
	log := ledgerStub(t)
	g, _ := newSpendGate()
	ctx := context.Background()
	call := enrich.SpendCall{Check: "agentmd crystallize", Model: "opus"}

	h, err := g.Ask(ctx, call)
	if err != nil || h.Mode != "quota" || !strings.Contains(h.Token, `"id": "h1"`) || h.Check != call.Check {
		t.Fatalf("quota ask: %+v, %v", h, err)
	}
	if err := g.Settle(ctx, h, enrich.Usage{InputTokens: 10, CostUSD: 0.25}, true); err != nil {
		t.Fatal(err)
	}
	if err := g.Release(ctx, h); err != nil {
		t.Fatal(err)
	}
	lines := ledgerLog(t, log)
	if len(lines) != 3 || !strings.HasPrefix(lines[0], "ask --check agentmd crystallize --model opus\t") ||
		!strings.Contains(lines[1], "settle --check agentmd crystallize --hold ") ||
		!strings.Contains(lines[1], `"total_cost_usd":0.25`) || !strings.HasPrefix(lines[2], "release --hold ") {
		t.Fatalf("the ledger was told:\n%s", strings.Join(lines, "\n"))
	}

	t.Setenv("LEDGER_STUB_ASK", `{"go": true, "mode": "fallback", "hold": null}`)
	h, err = g.Ask(ctx, call)
	if err != nil || h.Token != "" || h.Mode != "fallback" {
		t.Fatalf("fallback ask: %+v, %v", h, err)
	}
	if err := g.Settle(ctx, h, enrich.Usage{}, false); err != nil {
		t.Fatal(err)
	}
	// The log is trimmed at its end, so the last line has lost its tab.
	if last := ledgerLog(t, log); strings.TrimSpace(last[len(last)-1]) != "settle --check agentmd crystallize --failed" {
		t.Errorf("a held-nothing failed call settled as %q", last[len(last)-1])
	}

	t.Setenv("LEDGER_STUB_ASK", `{"go": false, "why": "budget", "floor": true, "message": "the Claude week has 8.0% left"}`)
	_, err = g.Ask(ctx, call)
	if d, ok := enrich.Deferral(err); !ok || !d.Floor || d.Reason != "the Claude week has 8.0% left" {
		t.Fatalf("floor ask: %v", err)
	}

	t.Setenv("LEDGER_STUB_EXIT", "3")
	if _, err = g.Ask(ctx, call); err == nil || !strings.Contains(err.Error(), "the ledger broke") {
		t.Fatalf("a broken ledger answered %v", err)
	}

	t.Setenv(spendLedgerEnv, filepath.Join(t.TempDir(), "no-ledger.py"))
	g, _ = newSpendGate()
	if _, err = g.Ask(ctx, call); err == nil || !strings.Contains(err.Error(), "no spend ledger at") {
		t.Fatalf("a missing ledger answered %v", err)
	}
}

const twoCards = "---\ntype: reference\nstatus: unfiled\n---\n\n"

// A night is booked call by call: each call the night makes asks the ledger
// first and settles with its cost after, under the job's name.
func TestAnEnrichNightIsBookedCallByCall(t *testing.T) {
	n := newStubNight(t)
	log := ledgerStub(t)
	n.put("agent/memory/semantic/keep-git-out-of-drive.md", twoCards+"Drive corrupts git.\n")
	n.put("agent/memory/semantic/keep-the-wall.md", twoCards+"The wall stays.\n")

	run := n.run(sameAnswer)
	if run.Enriched != 2 || run.StoppedBy != "" {
		t.Fatalf("enriched %d, stopped by %q; want both cards and no stop", run.Enriched, run.StoppedBy)
	}
	var asks, settles int
	for _, l := range ledgerLog(t, log) {
		switch {
		case strings.HasPrefix(l, "ask --check agentmd "):
			asks++
		case strings.HasPrefix(l, "settle --check agentmd ") && strings.Contains(l, `"total_cost_usd":`):
			settles++
		default:
			t.Errorf("unexpected ledger line %q", l)
		}
	}
	if asks != run.ModelCalls || settles != run.ModelCalls || asks == 0 {
		t.Errorf("%d asks and %d settles for %d model calls; want one of each per call",
			asks, settles, run.ModelCalls)
	}
	// Vault task 244: the record says which model answered each of them.
	if want := map[string]int{"claude-" + run.Model + "-5-6": run.ModelCalls}; !reflect.DeepEqual(run.Answered, want) {
		t.Errorf("the record reads answered %v, want %v", run.Answered, want)
	}
}

// A night the floor refuses defers: nothing is called, nothing written, the
// run says the floor stopped it, and the command still succeeds.
func TestAFloorRefusalDefersTheNight(t *testing.T) {
	n := newStubNight(t)
	ledgerStub(t)
	t.Setenv("LEDGER_STUB_ASK", `{"go": false, "why": "budget", "floor": true, `+
		`"message": "the Claude week has 8.0% left, at or under the 10% floor"}`)
	card := "agent/memory/semantic/keep-git-out-of-drive.md"
	n.put(card, twoCards+"Drive corrupts git.\n")

	run := n.run(sameAnswer)
	if !strings.HasPrefix(run.StoppedBy, "the dreaming budget's floor (the Claude week has 8.0% left") {
		t.Errorf("stopped by %q", run.StoppedBy)
	}
	if run.ModelCalls != 0 || run.Enriched != 0 || run.Failed != 0 {
		t.Errorf("calls %d enriched %d failed %d; want nothing called and nothing failed",
			run.ModelCalls, run.Enriched, run.Failed)
	}
	raw, _ := os.ReadFile(filepath.Join(n.vault, filepath.FromSlash(card)))
	if strings.Contains(string(raw), "enriched_at:") {
		t.Error("a deferred night stamped the card")
	}
}

// A ledger that will not answer defers the night and names the fault.
func TestABrokenLedgerDefersTheNightAndSaysWhy(t *testing.T) {
	n := newStubNight(t)
	ledgerStub(t)
	t.Setenv("LEDGER_STUB_EXIT", "3")
	n.put("agent/memory/semantic/keep-git-out-of-drive.md", twoCards+"Drive corrupts git.\n")

	run := n.run(sameAnswer)
	if !strings.Contains(run.StoppedBy, "the spend ledger could not be asked") ||
		!strings.Contains(run.StoppedBy, "the ledger broke") {
		t.Errorf("stopped by %q", run.StoppedBy)
	}
	if run.ModelCalls != 0 {
		t.Errorf("%d model calls with no ledger to book them", run.ModelCalls)
	}
}

// The client against the real spend_ledger.py, in scratch homes: a call is
// recorded under its job while the week has no price, and a week at its floor
// refuses with the floor named.
func TestTheRealLedgerBooksAndHoldsTheFloor(t *testing.T) {
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("python3 is not on PATH")
	}
	script, err := filepath.Abs(filepath.Join("..", "..", "..", "scripts", "health", "spend_ledger.py"))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(script); err != nil {
		t.Skipf("no spend ledger beside this checkout: %v", err)
	}
	root := t.TempDir()
	for k, v := range map[string]string{
		spendLedgerEnv: script, "AGENTM_RUNNER_HOME": filepath.Join(root, "runner"),
		"AGENTM_STATE_DIR": filepath.Join(root, "engine"), "AGENTM_INSTALL_PREFIX": filepath.Join(root, "prefix"),
		"AGENTM_RATE_LIMITS_LOG": filepath.Join(root, "rate-limits.jsonl"), "XDG_STATE_HOME": filepath.Join(root, "xdg"),
	} {
		t.Setenv(k, v)
	}
	g, _ := newSpendGate()
	ctx := context.Background()
	call := enrich.SpendCall{Check: "agentmd crystallize", Model: "opus"}
	h, err := g.Ask(ctx, call)
	if err != nil || h.Mode != "fallback" || h.Token != "" {
		t.Fatalf("an unpriced week asked: %+v, %v", h, err)
	}
	if err := g.Settle(ctx, h, enrich.Usage{InputTokens: 900, OutputTokens: 40, CostUSD: 0.2}, true); err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(filepath.Join(root, "runner", "state", "spend-ledger.json"))
	if err != nil {
		t.Fatal(err)
	}
	var data struct {
		Nights map[string]struct {
			ByCheck map[string]float64 `json:"by_check"`
		} `json:"nights"`
	}
	if err := json.Unmarshal(raw, &data); err != nil {
		t.Fatal(err)
	}
	booked := 0.0
	for _, n := range data.Nights {
		booked += n.ByCheck["agentmd crystallize"]
	}
	if booked != 0.2 {
		t.Errorf("the ledger booked $%v under agentmd crystallize, want $0.20:\n%s", booked, raw)
	}

	// A status-line snapshot ten minutes ago: 92% of the week used.
	snap := fmt.Sprintf(`{"t": %d, "session_id": "s", "cost_usd": 1.0, `+
		`"seven_day": {"pct": 92.0, "resets_at": %d}}`+"\n", time.Now().Unix()-600, time.Now().Unix()+86400)
	if err := os.WriteFile(filepath.Join(root, "rate-limits.jsonl"), []byte(snap), 0o644); err != nil {
		t.Fatal(err)
	}
	_, err = g.Ask(ctx, call)
	if d, ok := enrich.Deferral(err); !ok || !d.Floor || !strings.Contains(d.Reason, "floor") {
		t.Fatalf("a week at its floor answered %v", err)
	}
}
