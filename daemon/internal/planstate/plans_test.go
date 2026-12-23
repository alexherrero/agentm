package planstate

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// A folder may be named from where the hook stands. The other cases are in
// scripts/test_plan_state_differential.py, which names every folder in full.
func TestTheVaultNamedFromWithinIsNotOfferedSetup(t *testing.T) {
	vault := t.TempDir()
	repo := filepath.Join(vault, "sub", "repo")
	if err := os.MkdirAll(filepath.Join(repo, ".git"), 0o755); err != nil {
		t.Fatal(err)
	}
	was, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	defer os.Chdir(was)
	if err := os.Chdir(repo); err != nil {
		t.Fatal(err)
	}
	for root, want := range map[string]bool{vault: false, t.TempDir(): true} {
		env := hookrt.Env{Getenv: func(k string) string { return map[string]string{"MEMORY_ROOT": root}[k] }}
		if got := (&Project{Folder: "."}).NeedsSetup(env); got != want {
			t.Errorf("with the vault at %s, setup offered: %v, want %v", root, got, want)
		}
	}
}
