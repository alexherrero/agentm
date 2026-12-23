//go:build !windows

package settings

import (
	"errors"
	"os"
	"path/filepath"
	"syscall"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// A pipe never answers a read, and nothing says who made it.
func TestOnlyAPlainFileIsRead(t *testing.T) {
	f := File{filepath.Join(t.TempDir(), ".agentm-config.json")}
	if err := syscall.Mkfifo(f.Path, 0o600); err != nil {
		t.Fatal(err)
	}
	if v, ok := f.Get("state_mode"); ok {
		t.Errorf("read %q", v)
	}
	if gone, err := f.Unset("state_mode"); gone || err != nil {
		t.Errorf("cleared: %v, %v", gone, err)
	}
	var r Refusal
	if _, _, _, err := f.Set("state_mode", "local"); !errors.As(err, &r) {
		t.Errorf("set: %v", err)
	}
	if _, _, _, err := f.SetVault(hookrt.OSEnv(), t.TempDir()); !errors.As(err, &r) {
		t.Errorf("the vault: %v", err)
	}
	if info, err := os.Lstat(f.Path); err != nil || info.Mode()&os.ModeNamedPipe == 0 {
		t.Errorf("the pipe was replaced: %v, %v", info, err)
	}
}
