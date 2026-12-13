package tiers

import (
	"context"
	"fmt"
	"testing"
)

type refusal struct{}

func (refusal) Error() string     { return "enrich: the dreaming budget's floor (8% left)" }
func (refusal) StoppedBy() string { return "the dreaming budget's floor (8% left)" }

// The dreaming budget stops the audit early, like its fuse: the refused call
// is not counted as made, nor the sample as failed (task 229).
func TestTheDreamingBudgetStopsTheAudit(t *testing.T) {
	ask, calls := asker(0)
	asked := 0
	refusing := func(ctx context.Context, model, prompt string) (string, error) {
		asked++
		if asked > 4 {
			return "", fmt.Errorf("wrapped: %w", refusal{})
		}
		return ask(ctx, model, prompt)
	}
	rep, _, err := Audit(context.Background(), Summarize, cheapM, strongM, version,
		samplesN(30), refusing, sameAnswer, auditAt())
	if err != nil {
		t.Fatal(err)
	}
	if rep.StoppedBy != "the dreaming budget's floor (8% left)" {
		t.Errorf("StoppedBy = %q", rep.StoppedBy)
	}
	if rep.Sampled != 2 || rep.Failed != 0 || *calls != 4 || rep.Calls != 6 {
		t.Errorf("sampled %d failed %d tier calls %d counted %d; want 2, 0, 4 and 6 (two judgments)",
			rep.Sampled, rep.Failed, *calls, rep.Calls)
	}
	if rep.Qualified {
		t.Error("an audit the budget stopped at two samples qualified")
	}
}
