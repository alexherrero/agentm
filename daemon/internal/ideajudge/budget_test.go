package ideajudge

import (
	"fmt"
	"testing"
)

// refusal is the dreaming budget's refusal as this package sees it: an error
// with a StoppedBy phrase (task 229).
type refusal struct{}

func (refusal) Error() string     { return "enrich: the dreaming budget ($20.00 spent of $20.00)" }
func (refusal) StoppedBy() string { return "the dreaming budget ($20.00 spent of $20.00)" }

// A refusal stops the night's judging: the remark it refused and every one
// after it are deferred like those past the cap, not reported as errors, and
// the plan says what stopped it.
func TestTheDreamingBudgetDefersTheRestOfTheNight(t *testing.T) {
	var entries []string
	for i := 0; i < 6; i++ {
		entries = append(entries, entry(fmt.Sprintf("We should also try variant %d of the queue report later.", i),
			fmt.Sprintf("m%02d", i), ""))
	}
	v := vault(t, map[string]string{"a.md": trace("s1", entries...)})
	f := &fake{}
	asked := 0
	call := func(prompt string) (string, error) {
		asked++
		if asked > 2 {
			return "", fmt.Errorf("enrich: %w", refusal{})
		}
		return f.call(prompt)
	}
	plan, err := Decide(Options{Vault: v, MemoryRoot: "agent", Cap: 20, Now: now, Ledger: map[string]bool{},
		Call: call}, &State{})
	if err != nil {
		t.Fatal(err)
	}
	if plan.Calls != 2 || plan.Deferred != 4 || len(plan.Errors) != 0 {
		t.Fatalf("calls %d deferred %d errors %v; want 2 judged, 4 deferred, no errors",
			plan.Calls, plan.Deferred, plan.Errors)
	}
	if asked != 3 {
		t.Errorf("asked %d times; after the refusal no remark should ask again", asked)
	}
	if plan.StoppedBy != "the dreaming budget ($20.00 spent of $20.00)" {
		t.Errorf("StoppedBy = %q", plan.StoppedBy)
	}
}
