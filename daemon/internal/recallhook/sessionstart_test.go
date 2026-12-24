package recallhook

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// repoRoot is an agentm tree, which is all a hook asks of AGENTM_HOME.
var repoRoot, _ = filepath.Abs(filepath.Join("..", "..", ".."))

const goldenNow = 1781524800 // 2026-06-15T12:00:00Z

func read(t *testing.T, path ...string) string {
	t.Helper()
	b, err := os.ReadFile(filepath.Join(path...))
	if err != nil {
		t.Fatal(err)
	}
	return string(b)
}

// start runs the hook on a flat scratch vault, as Claude Code does.
func start(t *testing.T, vault string, vars map[string]string) (stdout, stderr string) {
	t.Helper()
	return startAt(t, vault, vars, nil)
}

func startAt(t *testing.T, vault string, vars map[string]string, clock func() time.Time) (stdout, stderr string) {
	t.Helper()
	home := t.TempDir()
	all := map[string]string{"HOME": home, "AGENTM_HOME": repoRoot, "MEMORY_ROOT": vault,
		"AGENTM_STATE_DIR": filepath.Join(home, "state"), "RECALL_BUDGET_MS": "60000"}
	for k, v := range vars {
		all[k] = v
	}
	payload, _ := json.Marshal(map[string]string{"session_id": "s", "cwd": home, "source": "startup"})
	var out, errs bytes.Buffer
	if code := hookrt.Main(SessionStartHook, nil, bytes.NewReader(payload), &out, &errs,
		hookrt.Env{Getenv: func(k string) string { return all[k] }, Clock: clock}); code != 0 {
		t.Fatalf("exit %d: %s", code, errs.String())
	}
	return out.String(), errs.String()
}

func TestPriorityRank(t *testing.T) {
	for value, want := range map[string]int{"high": 0, " HIGH ": 0, "": 1, "urgent": 1, "low": 2, "Low": 2} {
		if got := priorityRank(map[string]string{"priority": value}); got != want {
			t.Errorf("priority %q ranks %d, want %d", value, got, want)
		}
	}
	if got := priorityRank(nil); got != 1 {
		t.Errorf("no priority ranks %d, want 1", got)
	}
}

// What a session starts from is the front of its prompt cache, so it says
// nothing about when it was made.
func TestTheOutputDoesNotFollowTheClock(t *testing.T) {
	vault := t.TempDir()
	write(t, "---\nkind: convention\n---\nBody one.\n", vault, "memory", "_always-load", "one.md")
	write(t, "---\npriority: high\n---\n"+strings.Repeat("long line\n", 400), vault, "memory", "_always-load", "two.md")
	var outs []string
	for _, at := range []time.Time{time.Unix(0, 0), time.Date(2031, 2, 3, 4, 5, 6, 7, time.UTC)} {
		out, _ := startAt(t, vault, nil, func() time.Time { return at })
		outs = append(outs, out)
	}
	if outs[0] == "" || outs[0] != outs[1] {
		t.Fatalf("two clocks, two outputs:\n%s\n---\n%s", outs[0], outs[1])
	}
}

func TestATimeBudgetAlreadySpentLoadsNothingAndSaysSo(t *testing.T) {
	vault := t.TempDir()
	write(t, "Body.\n", vault, "memory", "_always-load", "one.md")
	out, errs := start(t, vault, map[string]string{"RECALL_BUDGET_MS": "0"})
	if out != "" || !strings.Contains(errs, "0ms time budget exceeded") {
		t.Fatalf("stdout %q, stderr %q", out, errs)
	}
}

func TestAMissingVaultIsSaidAndSkipped(t *testing.T) {
	out, errs := start(t, filepath.Join(t.TempDir(), "gone"), nil)
	if out != "" || !strings.Contains(errs, "vault path not found") {
		t.Fatalf("stdout %q, stderr %q", out, errs)
	}
}

func TestTheTierStaysUnderItsCap(t *testing.T) {
	var entries []entry
	for i := range 30 {
		size := []int{200, smallChars, 9_000}[i%3]
		entries = append(entries, entry{slug: fmt.Sprintf("note-%02d", i), path: "/v/" + strings.Repeat("d", 300),
			fm: map[string]string{"summary": strings.Repeat("gist ", 60)}, body: strings.Repeat("é", size)})
	}
	entries = append(entries,
		entry{slug: wholeSlug, path: "/v/p.md", body: strings.Repeat("whole ", 5_000)},
		entry{slug: digestSlug, path: "/v/s.md", body: "## Where\n" + strings.Repeat("- a place. more\n", 90)})
	host := limitsOf(hookrt.Claude)
	text, sent := buildAlwaysLoad(entries, host, 0)
	if n := pytext.Len(text); n > host.alwaysLoad {
		t.Errorf("%d characters, over the cap of %d", n, host.alwaysLoad)
	}
	if len(sent) == 0 || !strings.Contains(text, "- **"+wholeSlug+"** — `/v/p.md` — whole ") {
		t.Errorf("the note that should go whole is not named:\n%s", text)
	}
	if !strings.Contains(text, digestRule) {
		t.Error("the rule on secrets is gone")
	}
}

// securityVault holds a made-up security note of about size characters beside
// the filing contract.
func securityVault(t *testing.T, size int) string {
	t.Helper()
	vault := t.TempDir()
	write(t, "---\npriority: high\n---\nPlain words.\n", vault, "standards", "user-preferences.md")
	write(t, strings.Repeat("rule ", 1_000)+"\nThe contract ends.", vault, "standards", "storage-rules.md")
	write(t, "---\nkind: reference\n---\n## Where secrets live\n\n- The boat key is in the shed. It hangs left of the door.\n"+
		"- A stray one: ghp_"+strings.Repeat("a", 20)+"\n- A path: /srv/a-long-folder-name/with-another-inside/deploy-key\n"+
		"\n## A later section\n\n"+strings.Repeat("More words here.\n", size/17)+"The last line.\n",
		vault, "standards", "security-and-secret-governance.md")
	return vault
}

func TestTheSecurityNoteGoesWholeOnAntigravityOnly(t *testing.T) {
	vault := securityVault(t, 9_600)
	whole := []string{"It hangs left of the door.", "/srv/a-long-folder-name/with-another-inside/deploy-key", "## A later section", "The last line."}
	out, _ := start(t, vault, map[string]string{"AGENTM_HOST": "antigravity", "RECALL_TOKEN_BUDGET": "10000"})
	has(t, "Antigravity", out, append(whole, "Plain words.", "- **storage-rules** — `", "(storage-rules)", "[redacted]")...)
	hasNot(t, "Antigravity", out, "— digest", "The contract ends.", "ghp_", "- **security-and-secret-governance**")

	out, _ = start(t, vault, nil)
	has(t, "Claude Code", out, "— digest", digestRule, "- The boat key is in the shed\n", "- **storage-rules** — `", "- **security-and-secret-governance** — `")
	hasNot(t, "Claude Code", out, append(whole, "The contract ends.", "ghp_")...)
	if pytext.Len(out) > 8_001 {
		t.Errorf("Claude Code is sent %d characters", pytext.Len(out))
	}
}

func TestAWholeNoteKeepsItsPathsAndLosesItsKeys(t *testing.T) {
	for _, path := range []string{"/srv/a-long-folder-name/with-another-inside/deploy-key",
		"/srv/Library/LaunchAgents/com-example-v2-service-files", "2026-12-23-a-dated-note-with-a-long-name"} {
		if got := redactKeys("in " + path + " here"); got != "in "+path+" here" {
			t.Errorf("a path was taken for a key: %s", got)
		}
	}
	// Made up, one of each shape: a prefix, hex, base64 with "/", URL-safe with "-".
	for _, key := range []string{"ghp_" + strings.Repeat("a", 20), strings.Repeat("0a1b", 8),
		"aB3" + strings.Repeat("xY7/zQ2+", 5), "aB3" + strings.Repeat("xY7-zQ2_", 5)} {
		if got := redactKeys("is " + key + " here"); got != "is [redacted] here" {
			t.Errorf("%s came out as %s", key, got)
		}
	}
}

// The rule on secrets is sent whatever else gives way.
func TestASecurityNoteThatDoesNotFitGoesAsItsDigest(t *testing.T) {
	for name, c := range map[string]struct {
		size   int
		budget string
	}{"past the cut": {41_000, "0"}, "past the token budget": {9_600, "100"}} {
		out, _ := start(t, securityVault(t, c.size), map[string]string{"AGENTM_HOST": "antigravity", "RECALL_TOKEN_BUDGET": c.budget})
		has(t, name, out, "— digest", digestRule, "- **security-and-secret-governance** — `")
		hasNot(t, name, out, "The last line.")
		if pytext.Len(out) > 40_001 {
			t.Errorf("%s: %d characters", name, pytext.Len(out))
		}
	}
}

func TestEachHostsLimits(t *testing.T) {
	claude, agy := limitsOf(hookrt.Claude), limitsOf(hookrt.Antigravity)
	if claude != (limits{host: "claude-code", shown: 10_000, recall: 9_000, alwaysLoad: 8_000}) {
		t.Errorf("Claude Code: %+v", claude)
	}
	if agy != (limits{host: "antigravity", shown: 49_309, recall: 40_000, alwaysLoad: 40_000, wholeSecurity: true}) {
		t.Errorf("Antigravity: %+v", agy)
	}
	has(t, "Claude Code's note", claude.cutNote(), "10,000-character")
	has(t, "Antigravity's note", agy.cutNote(), "49,309-character")
	// The Python that reads the record holds the same numbers.
	has(t, "hook_output_cap.py", read(t, repoRoot, "harness", "skills", "memory", "scripts", "hook_output_cap.py"),
		"HOST_LIMIT = 10_000", "CAP = 9_000", `"antigravity": (40_000, 49_309)`)
}

func TestClampCutsAtALineAndSaysSo(t *testing.T) {
	text, cutNote := strings.Repeat("ünïcode line\n", 100), limitsOf(hookrt.Claude).cutNote()
	got := clamp(text, 300, cutNote)
	if pytext.Len(got) > 300 || !wasCut(got, cutNote) || !wasCut(got+"\n", cutNote) {
		t.Errorf("%d characters, cut=%v", pytext.Len(got), wasCut(got, cutNote))
	}
	if body := strings.TrimSuffix(got, "\n"+cutNote); !strings.HasSuffix(body, "ünïcode line") {
		t.Errorf("cut inside a line: %q", body)
	}
	if got := clamp("short", 300, cutNote); got != "short" || wasCut(got, cutNote) {
		t.Errorf("a short text became %q", got)
	}
	if got := clamp(text, 20, cutNote); pytext.Len(got) != 20 {
		t.Errorf("no room for the note: %q", got)
	}
}

func TestTheSecretsDigest(t *testing.T) {
	got := secretsDigest("lead\n\n## Where secrets live\n\nTheir\nplaces.\n\n" +
		"- The login is in the keychain. It rotates.\n- A key sits in a long\n  wrapped place; and more\n" +
		"- token ghp_" + strings.Repeat("a", 20) + " leaked\n\n## Another section\n- not this\n")
	want := "**Where secrets live**\nTheir places.\n- The login is in the keychain\n" +
		"- A key sits in a long wrapped place\n- token [redacted] leaked\n" + digestRule
	if got != want {
		t.Errorf("got\n%s\nwant\n%s", got, want)
	}
	if got := secretsDigest("no headings"); got != digestRule {
		t.Errorf("a note with no section: %q", got)
	}
	long := secretsDigest("## H\n" + strings.Repeat("- one\n", digestMaxBullets+3))
	if !strings.Contains(long, "- … and 3 more in the full note") {
		t.Errorf("the bullets left out are not counted:\n%s", long)
	}
}

func TestParseFrontmatter(t *testing.T) {
	fm, body := parseFrontmatter("---\r\nkind: \"a b\"\r\ntitle: x: y\r\nno colon here\r\nbad: [unclosed\r\n---\r\nBody\r\n")
	if fm["kind"] != "a b" || fm["title"] != "x: y" || fm["bad"] != "[unclosed" || len(fm) != 3 || body != "Body\n" {
		t.Errorf("%v, %q", fm, body)
	}
	for _, text := range []string{"no fields\n", "---\nnever: closed\n", ""} {
		if fm, body := parseFrontmatter(text); len(fm) != 0 || body != text {
			t.Errorf("%q: %v, %q", text, fm, body)
		}
	}
}

func TestMachineBlocksAreNotSent(t *testing.T) {
	got := stripMachineBlocks("a\n```storage-rules\nsecret: table\n```\nb\n```go\ncode\n```\n")
	if strings.Contains(got, "secret: table") || !strings.Contains(got, "```go\ncode\n```") || !strings.HasPrefix(got, "a\n_The ") {
		t.Errorf("got %q", got)
	}
	if open := "a\n```storage-rules\nnever closed\n"; stripMachineBlocks(open) != open {
		t.Error("an open fence was cut")
	}
}

func TestUnserved(t *testing.T) {
	for _, c := range []struct {
		fm   map[string]string
		ask  string
		want bool
	}{
		{map[string]string{}, "", false},
		{map[string]string{"status": "active"}, "", false},
		{map[string]string{"status": "superseded"}, "", true},
		{map[string]string{"status": "inbox"}, "", true},
		{map[string]string{"lifecycle": "'Archived'"}, "", true},
		{map[string]string{"instrument": "canary", "canary": "tok"}, "", true},
		{map[string]string{"instrument": "canary", "canary": "tok"}, "other", true},
		{map[string]string{"instrument": "canary", "canary": "tok"}, "tok", false},
		{map[string]string{"instrument": "canary"}, "", true},
	} {
		if got := unserved(c.fm, c.ask); got != c.want {
			t.Errorf("%v asked by %q: %v", c.fm, c.ask, got)
		}
	}
}

func TestTheDeliveryRecordIsTrimmed(t *testing.T) {
	state := t.TempDir()
	env := hookrt.Env{Getenv: func(k string) string {
		return map[string]string{"AGENTM_STATE_DIR": state}[k]
	}}
	now := time.Unix(goldenNow, 0)
	path := filepath.Join(state, deliveryFile)
	rows := func() []string {
		t.Helper()
		b, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		return strings.Split(strings.TrimSuffix(string(b), "\n"), "\n")
	}
	old := now.Add(-deliveryRetention - time.Hour)
	recordDelivery(env, limitsOf(hookrt.Claude), "session-start", "the-session", 9, 1, false, old)
	recordDelivery(env, limitsOf(hookrt.Claude), "session-start", "", 10_001, 2, true, now)
	recordDelivery(env, limitsOf(hookrt.Antigravity), "session-start", "", 10_001, 2, false, old)
	recordDelivery(env, limitsOf(hookrt.Antigravity), "session-start", "", 49_310, 2, false, old)
	got := rows()
	for i, want := range []string{`"host": "claude-code"`, `"over": true`, `"over": false`, `"over": true`} {
		if !strings.Contains(got[i], want) {
			t.Errorf("row %d does not say %s: %s", i, want, got[i])
		}
	}
	if len(got) != 4 {
		t.Fatalf("%d rows; a small file is left alone", len(got))
	}
	if strings.Contains(got[0], "the-session") || !strings.Contains(got[1], `"cut": true`) ||
		!strings.Contains(got[1], `"over": true`) || !strings.Contains(got[1], `"session": ""`) {
		t.Errorf("rows:\n%s", strings.Join(got, "\n"))
	}
	trimDelivery(path, now)
	if got := rows(); len(got) != 1 || !strings.Contains(got[0], `"over": true`) {
		t.Errorf("past retention, still there:\n%s", strings.Join(got, "\n"))
	}

	// Lines no reader can use go too, or they would hold the file over the
	// ceiling for good.
	write(t, strings.Repeat("torn\n", deliveryMaxBytes/5+1)+got[1]+"\n", path)
	trimDelivery(path, now)
	if left := rows(); len(left) != 1 || left[0] != got[1] {
		t.Errorf("%d lines left", len(left))
	}

	// Over the ceiling, the newest half of it stays.
	var b strings.Builder
	for i := range 1_500 {
		fmt.Fprintf(&b, `{"ts": %d, "hook": "prompt-submit", "chars": %d, "pad": %q}`+"\n", goldenNow, i, strings.Repeat("x", 60))
	}
	write(t, b.String(), path)
	recordDelivery(env, limitsOf(hookrt.Claude), "session-start", "", 5, 1, false, now)
	got = rows()
	if fi, _ := os.Stat(path); fi.Size() > deliveryMaxBytes/2 || len(got) < 100 {
		t.Fatalf("%d bytes, %d rows", fi.Size(), len(got))
	}
	if !strings.Contains(got[len(got)-1], `"chars": 5,`) || !strings.Contains(got[len(got)-2], `"chars": 1499,`) {
		t.Errorf("the newest rows went: %s", got[len(got)-2:])
	}
}

func TestVaultRoots(t *testing.T) {
	vault := t.TempDir()
	root := filepath.Join(vault, "agent")
	if err := os.MkdirAll(root, 0o755); err != nil {
		t.Fatal(err)
	}
	if got := VaultRoots(root); len(got) != 1 || got[0] != root {
		t.Errorf("a flat vault: %v", got)
	}
	write(t, "Rules.\n", vault, "standards", "rules.md")
	write(t, "x\n", vault, "standards", "moc-map.md")
	write(t, "Copy.\n", root, "memory", "_always-load", "rules.md")
	write(t, "Pen.\n", root, "memory", "_always-load", "pen.md")
	if got := VaultRoots(root); len(got) != 2 || got[0] != vault {
		t.Errorf("a vault with standards/ above: %v", got)
	}
	var names []string
	for _, f := range AlwaysLoadFiles(root) {
		rel, _ := filepath.Rel(vault, f)
		names = append(names, filepath.ToSlash(rel))
	}
	if got := strings.Join(names, " "); got != "standards/rules.md agent/memory/_always-load/pen.md" {
		t.Errorf("sends %s", got)
	}

	// A relative root names its files as Path does, with no "./".
	t.Chdir(vault)
	for _, rel := range []string{".", "agent"} {
		if got := AlwaysLoadFiles(rel)[0]; got != filepath.Join("standards", "rules.md") {
			t.Errorf("from %q: %s", rel, got)
		}
	}
}
