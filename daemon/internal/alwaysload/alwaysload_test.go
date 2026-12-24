package alwaysload

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestParseFrontmatter(t *testing.T) {
	fm, body := ParseFrontmatter("---\r\nkind: \"a b\"\r\ntitle: x: y\r\nno colon here\r\nbad: [unclosed\r\n---\r\nBody\r\n")
	if fm["kind"] != "a b" || fm["title"] != "x: y" || fm["bad"] != "[unclosed" || len(fm) != 3 || body != "Body\n" {
		t.Errorf("%v, %q", fm, body)
	}
	for _, text := range []string{"no fields\n", "---\nnever: closed\n", ""} {
		if fm, body := ParseFrontmatter(text); len(fm) != 0 || body != text {
			t.Errorf("%q: %v, %q", text, fm, body)
		}
	}
}

func TestMachineBlocksAreNotSent(t *testing.T) {
	got := StripMachineBlocks("a\n```storage-rules\nsecret: table\n```\nb\n```go\ncode\n```\n")
	if strings.Contains(got, "secret: table") || !strings.Contains(got, "```go\ncode\n```") || !strings.HasPrefix(got, "a\n_The ") {
		t.Errorf("got %q", got)
	}
	if open := "a\n```storage-rules\nnever closed\n"; StripMachineBlocks(open) != open {
		t.Error("an open fence was cut")
	}
}

func TestWhatEveryHostIsSentWhole(t *testing.T) {
	dir := t.TempDir()
	long := strings.Repeat("a rule. ", 400)
	for name, c := range map[string]struct {
		text string
		want bool
	}{
		"user-preferences.md":               {long, true},
		"security-and-secret-governance.md": {"Short, and still a digest on one host.\n", false},
		"storage-rules.md":                  {"Short, and still a pointer.\n", false},
		"small.md":                          {"---\ntitle: " + long + "\n---\nOnly the body counts.\n", true},
		"at-the-bound.md":                   {strings.Repeat("é", SmallChars) + "\n", true},
		"past-the-bound.md":                 {strings.Repeat("é", SmallChars+1) + "\n", false},
		"mostly-block.md":                   {"Text.\n```storage-rules\n" + long + "\n```\n", true},
	} {
		path := filepath.Join(dir, name)
		if err := os.WriteFile(path, []byte(c.text), 0o644); err != nil {
			t.Fatal(err)
		}
		if got := FileWholeEverywhere(path); got != c.want {
			t.Errorf("%s: %v, want %v", name, got, c.want)
		}
	}
	if FileWholeEverywhere(filepath.Join(dir, "missing.md")) {
		t.Error("a file that is not there was sent")
	}
}

func TestAWholeNoteKeepsItsPathsAndLosesItsKeys(t *testing.T) {
	for _, path := range []string{"/srv/a-long-folder-name/with-another-inside/deploy-key",
		"/srv/Library/LaunchAgents/com-example-v2-service-files", "2026-12-23-a-dated-note-with-a-long-name"} {
		if got := RedactKeys("in " + path + " here"); got != "in "+path+" here" {
			t.Errorf("a path was taken for a key: %s", got)
		}
	}
	// Made up, one of each shape: a prefix, hex, base64 with "/", URL-safe with "-".
	for _, key := range []string{"ghp_" + strings.Repeat("a", 20), strings.Repeat("0a1b", 8),
		"aB3" + strings.Repeat("xY7/zQ2+", 5), "aB3" + strings.Repeat("xY7-zQ2_", 5)} {
		if got := RedactKeys("is " + key + " here"); got != "is [redacted] here" {
			t.Errorf("%s came out as %s", key, got)
		}
	}
}
