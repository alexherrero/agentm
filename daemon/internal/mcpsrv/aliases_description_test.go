package mcpsrv

import (
	"strings"
	"testing"
)

// The aliases hint asked a caller for "alternate phrasings someone might later
// search for", which is a request to guess. The enrichment rule measured
// invented aliases at -3.85 recall@5 (audit finding U41, 2026-12-11), so the
// hint now asks only for names the note itself uses.
func TestAliasesAsksForNamesTheNoteUsesAndNotForGuesses(t *testing.T) {
	alias, ok := captureProperties(t)["aliases"].(map[string]any)
	if !ok {
		t.Fatalf("memory_capture advertises no aliases property")
	}
	desc, _ := alias["description"].(string)
	if !strings.Contains(desc, "Other names the note itself uses") {
		t.Errorf("aliases description = %q; want it to ask for other names the note itself uses", desc)
	}
	if strings.Contains(strings.ToLower(desc), "alternate phrasings") {
		t.Errorf("aliases description still asks for alternate phrasings: %q", desc)
	}
}
