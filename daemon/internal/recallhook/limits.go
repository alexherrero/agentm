package recallhook

import (
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// limits is what one host takes from a hook, in characters.
// harness/skills/memory/scripts/hook_output_cap.py holds the same numbers for
// the records' readers.
type limits struct {
	host       string // its name in the delivery record
	shown      int    // past this the host cuts the text, or shows a preview of it
	recall     int    // what a prompt's recall is cut at
	alwaysLoad int    // what the always-load text is cut at
	// wholeSecurity sends the security note whole instead of its digest
	// (operator decision of 2026-12-23).
	wholeSecurity bool
}

func limitsOf(host hookrt.Host) limits {
	if host == hookrt.Antigravity {
		// agy cuts one message at 49,309 characters; 40,000 is operator decision
		// D-H5 (vault task 235). No briefing follows the always-load text there.
		return limits{host: "antigravity", shown: 49_309, recall: 40_000, alwaysLoad: 40_000, wholeSecurity: true}
	}
	// Claude Code shows a 2 KB preview of anything over 10,000. The always-load
	// text leaves room for the briefing the same hook prints after it.
	return limits{host: "claude-code", shown: 10_000, recall: 9_000, alwaysLoad: 8_000}
}

func (l limits) cutNote() string {
	return "> [!NOTE] Output cut to fit the host's " + pytext.Comma(l.shown) + "-character hook limit; the rest is in the vault."
}
