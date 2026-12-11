package rules

import "testing"

// `standards/voice/retired/` holds voice rules the operator withdrew. Recall
// served them as the current house voice (audit finding U40, 2026-12-11), so
// the shipped contract walls the folder, the way it walls the templates.
func TestTheShippedContractWallsRetiredVoiceRules(t *testing.T) {
	clearEnv(t)
	r, err := Load("")
	if err != nil {
		t.Fatalf("the shipped contract does not parse: %v", err)
	}
	if !r.IsRecallExempt("standards/voice/retired/2026-07-05-warm-complete-sentences.md") {
		t.Error("the shipped contract serves a retired voice rule")
	}
	if r.IsRecallExempt("standards/voice/2026-07-05-docs-prose-style.md") {
		t.Error("the wall swallowed the live voice library; it is the retired folder only")
	}
	if r.IsRecallExempt("standards/voice/retired-ideas.md") {
		t.Error("the wall matched by string prefix; an area is matched segment by segment")
	}
}
