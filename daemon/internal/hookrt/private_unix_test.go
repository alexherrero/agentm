//go:build !windows

package hookrt

import (
	"os"
	"path/filepath"
	"strconv"
	"testing"
)

// The once-per-message record lives in a folder only this user can open. A
// folder planted for it that others can write to is not used: the record is
// not written there, and every call answers.
func TestASeenPromptRecordIsNeverWrittenIntoAFolderOthersCanWrite(t *testing.T) {
	tmp := t.TempDir()
	t.Setenv("TMPDIR", tmp)
	planted := filepath.Join(tmp, "agentm-agy-hooks-"+strconv.Itoa(os.Getuid()))
	if err := os.Mkdir(planted, 0o777); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(planted, 0o777); err != nil { // past the umask
		t.Fatal(err)
	}
	p := map[string]any{"conversationId": "c", "lastUserInput": "hi"}
	if AlreadySeenPrompt(p, "h") || AlreadySeenPrompt(p, "h") {
		t.Fatal("a call was suppressed by a record in a shared folder")
	}
	if names, _ := os.ReadDir(planted); len(names) != 0 {
		t.Fatalf("wrote into the shared folder: %v", names)
	}
}

func TestASeenPromptRecordIsPrivate(t *testing.T) {
	tmp := t.TempDir()
	t.Setenv("TMPDIR", tmp)
	p := map[string]any{"conversationId": "c", "lastUserInput": "hi"}
	if AlreadySeenPrompt(p, "h") || !AlreadySeenPrompt(p, "h") {
		t.Fatal("the second call for one message should be suppressed")
	}
	dir := filepath.Join(tmp, "agentm-agy-hooks-"+strconv.Itoa(os.Getuid()))
	fi, err := os.Stat(dir)
	if err != nil || fi.Mode().Perm() != 0o700 {
		t.Fatalf("folder mode %v, %v", fi.Mode().Perm(), err)
	}
	names, _ := os.ReadDir(dir)
	for _, n := range names {
		info, _ := n.Info()
		if info.Mode().Perm() != 0o600 || filepath.Ext(n.Name()) == ".tmp" {
			t.Fatalf("record %s mode %v", n.Name(), info.Mode().Perm())
		}
	}
}
