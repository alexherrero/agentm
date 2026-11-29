package e2e

import (
	"os"
	"strings"
	"testing"
)

// A daemon this suite starts records its recalls in the suite's own ledger,
// never the machine's. HOME is pointed at an empty folder too, so a daemon that
// ignored the variable would leave its row there for this test to find.
func TestASuiteDaemonsRecallsStayOutOfTheMachinesLedger(t *testing.T) {
	bin := buildDaemon(t)
	env := newVault(t)
	home := t.TempDir()
	p := start(t, bin, env, "HOME="+home, "USERPROFILE="+home)
	defer p.kill(t)

	before, _ := os.ReadFile(suiteLedger)
	p.search(t, "anything at all", 3)
	after, err := os.ReadFile(suiteLedger)
	if err != nil {
		t.Fatalf("the search wrote no row to the suite's ledger: %v", err)
	}
	if added := strings.Count(string(after), "\n") - strings.Count(string(before), "\n"); added < 1 {
		t.Errorf("the suite's ledger gained %d rows, want at least 1", added)
	}
	if _, err := os.Stat(home + "/.cache/agentm/telemetry/recall-history.jsonl"); err == nil {
		t.Error("the daemon wrote a recall ledger under the home folder")
	}
}
