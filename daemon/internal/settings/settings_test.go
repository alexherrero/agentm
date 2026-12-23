package settings

import (
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

func fileWith(t *testing.T, body string) File {
	t.Helper()
	f := File{filepath.Join(t.TempDir(), ".agentm-config.json")}
	if err := os.WriteFile(f.Path, []byte(body), 0o600); err != nil {
		t.Fatal(err)
	}
	return f
}

func refused(t *testing.T, f File, want, body string, err error) {
	t.Helper()
	var r Refusal
	if !errors.As(err, &r) || !strings.Contains(err.Error(), want) {
		t.Errorf("got %v, want a refusal that says %q", err, want)
	}
	if now, _ := os.ReadFile(f.Path); string(now) != body {
		t.Errorf("the file changed to %q", now)
	}
}

// The Python started such a file again from nothing.
func TestAFileThatCannotBeReadKeepsWhatItHolds(t *testing.T) {
	for _, body := range []string{`{"daemon.port": 1,}`, `[1]`, "{\"a\": \"\xff\"}"} {
		f := fileWith(t, body)
		_, _, _, err := f.Set("storage.backend", "vault")
		refused(t, f, "not a JSON object", body, err)
		_, _, _, err = f.SetVault(hookrt.OSEnv(), t.TempDir())
		refused(t, f, "not a JSON object", body, err)
	}
}

func TestASettingItDoesNotKnowIsRefused(t *testing.T) {
	f := fileWith(t, `{}`)
	for _, field := range []string{"daemon.decay_enable", "vault_path", "schema_version", "plugins.autonomy.email_to", ""} {
		_, _, _, err := f.Set(field, "true")
		refused(t, f, "daemon.decay_enabled", `{}`, err)
	}
}

func TestAnEmptyVaultPathIsRefused(t *testing.T) {
	f := fileWith(t, `{}`)
	_, _, _, err := f.SetVault(hookrt.OSEnv(), " ")
	refused(t, f, "needs a folder", `{}`, err)
}

func TestAFileThatIsALinkStaysOne(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("a link needs a right this machine may not give")
	}
	kept := fileWith(t, `{"daemon.port": 1}`)
	f := File{filepath.Join(t.TempDir(), ".agentm-config.json")}
	if err := os.Symlink(kept.Path, f.Path); err != nil {
		t.Fatal(err)
	}
	if _, _, _, err := f.Set("state_mode", "local"); err != nil {
		t.Fatal(err)
	}
	if to, _ := os.Readlink(f.Path); to != kept.Path {
		t.Errorf("the link names %q", to)
	}
	if v, _ := kept.Get("state_mode"); v != "local" {
		t.Errorf("the file it names holds %q", v)
	}

	if err := os.Remove(kept.Path); err != nil {
		t.Fatal(err)
	}
	_, _, _, err := f.Set("state_mode", "local")
	refused(t, f, "not there", "", err)
	if to, _ := os.Readlink(f.Path); to != kept.Path {
		t.Errorf("the link was replaced: %q", to)
	}
}
