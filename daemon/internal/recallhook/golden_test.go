package recallhook_test

import (
	"strconv"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/hookgolden"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
	"github.com/alexherrero/agentm/daemon/internal/recallhook"
)

func TestTheSessionStartGoldens(t *testing.T) {
	hookgolden.Run(t, recallhook.SessionStartHook, "memory-recall-session-start",
		hookgolden.Options{Cases: 25, Expect: sinceTheRecording})
}

// What Antigravity was sent of the security note, and what it is sent now.
const (
	recordedDigest = "### user-preferences (kind: reference, tags: [preferences, always-load])\n\n" +
		"# User preferences\n\nShort sentences. Say what a thing means before how it works.\n\n" +
		"### security-and-secret-governance — digest\n\n**Where secrets live**\n" +
		"This note names where a secret is kept. It never holds one.\n- The mail password is in the keychain\n" +
		"- The deploy key is on the build box\n- A stray token [redacted] is redacted\n" +
		"**Never print, quote, echo or reproduce a secret's value** — not in a note, a commit, a log line, a chat reply " +
		"or a test. Name the key, the file or the keychain item instead."
	recordedPointer = "- **security-and-secret-governance** — `{{ROOT}}/vault/standards/security-and-secret-governance.md` — " +
		"The standing rules for secrets. (the full note, read it for the rest)\n"
	recordedCount = "2 always-load entries are not sent whole (security-and-secret-governance, storage-rules)"

	wholeNote = "### user-preferences (kind: reference, tags: [preferences, always-load])\n\n" +
		"# User preferences\n\nShort sentences. Say what a thing means before how it works.\n\n" +
		"### security-and-secret-governance (kind: reference)\n\n# Security\n\n## Where secrets live\n\n" +
		"This note names where a secret is kept.\nIt never holds one.\n\n" +
		"- The mail password is in the keychain. Read it there.\n" +
		"- The deploy key is on the build box;\n  only root reads it\n- A stray token [redacted] is redacted\n\n" +
		"## Who may read them\n\n- Nobody else"
	countNow = "1 always-load entries are not sent whole (storage-rules)"
)

func sinceTheRecording(t *testing.T, rel, recorded string) string {
	recorded = hookgolden.NamesItsHost(t, rel, recorded)
	if !hookgolden.OnAntigravity(t) {
		return recorded
	}
	quoted := func(s string) string { return strings.Trim(pytext.Quote(s), `"`) }
	recorded = strings.NewReplacer(recordedDigest, wholeNote, recordedPointer, "", recordedCount, countNow,
		quoted(recordedDigest), quoted(wholeNote), quoted(recordedPointer), "").Replace(recorded)
	recorded = strings.Replace(recorded, quoted(recordedCount), countNow, 1)
	// The root is 120 characters long where the recording has its mark.
	was := recordedDigest + strings.Replace(recordedPointer, "{{ROOT}}", strings.Repeat("r", 120), 1) + recordedCount
	now := wholeNote + countNow
	return strings.NewReplacer(
		`"chars": 1538`, `"chars": `+strconv.Itoa(1538+pytext.Len(now)-pytext.Len(was)),
		"1,553 bytes", pytext.Comma(1553+len(now)-len(was))+" bytes",
		"security-and-secret-governance, user-preferences, storage-rules", "user-preferences, security-and-secret-governance, storage-rules",
	).Replace(recorded)
}
