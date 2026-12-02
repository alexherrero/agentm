package config

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
)

// A dev session (AGENTM_HOME on a working copy) must never resolve the live
// install's vault, index or port. These tests build a fake live install under
// a scratch HOME and a fake working copy beside it.

type devFixture struct {
	home, liveVault, worktree, release string
}

func newDevFixture(t *testing.T, liveKeys map[string]any) devFixture {
	t.Helper()
	root := t.TempDir()
	f := devFixture{
		home:      filepath.Join(root, "home"),
		liveVault: filepath.Join(root, "LiveVault"),
		worktree:  filepath.Join(root, "worktree"),
		release:   filepath.Join(root, "release"),
	}
	for _, d := range []string{
		filepath.Join(f.home, ".claude"), filepath.Join(f.liveVault, "agent"),
		filepath.Join(f.worktree, ".git"), f.release,
	} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	keys := map[string]any{
		"plugins.obsidian-vault.vault_path":  f.liveVault,
		"plugins.obsidian-vault.memory_root": "agent",
	}
	for k, v := range liveKeys {
		keys[k] = v
	}
	writeJSON(t, filepath.Join(f.home, ".claude", ".agentm-config.json"), keys)
	for _, n := range []string{"MEMORY_ROOT", "MEMORY_VAULT_PATH", "AGENTM_STORAGE_RULES",
		"AGENTM_HOME", "AGENTM_INSTALL_PREFIX", "AGENTM_STATE_DIR", "XDG_STATE_HOME"} {
		t.Setenv(n, "")
		os.Unsetenv(n)
	}
	t.Setenv("HOME", f.home)
	t.Setenv("USERPROFILE", f.home)
	return f
}

func writeJSON(t *testing.T, path string, v any) {
	t.Helper()
	blob, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, blob, 0o644); err != nil {
		t.Fatal(err)
	}
}

// devPrefix writes a dev session's own config and returns its prefix.
func devPrefix(t *testing.T, keys map[string]any) string {
	t.Helper()
	prefix := t.TempDir()
	writeJSON(t, filepath.Join(prefix, ".agentm-config.json"), keys)
	return prefix
}

func wantRefusal(t *testing.T, err error, what string) {
	t.Helper()
	var le *LiveDataError
	if !errors.As(err, &le) {
		t.Fatalf("err = %v, want a refusal of the live %s", err, what)
	}
	if le.What != what {
		t.Fatalf("refused the live %s, want the live %s", le.What, what)
	}
}

func TestADevSessionRefusesTheLiveVault(t *testing.T) {
	f := newDevFixture(t, nil)
	t.Setenv("AGENTM_HOME", f.worktree)
	// Through the live config, as a hand-run command with no dev env would.
	_, err := Load(Options{})
	wantRefusal(t, err, "vault")
	// And through an export naming the live memory root.
	t.Setenv("MEMORY_ROOT", filepath.Join(f.liveVault, "agent"))
	_, err = Load(Options{})
	wantRefusal(t, err, "vault")
}

func TestADevSessionAllowsItsOwnScratchData(t *testing.T) {
	f := newDevFixture(t, nil)
	scratch := t.TempDir()
	t.Setenv("AGENTM_HOME", f.worktree)
	t.Setenv("AGENTM_INSTALL_PREFIX", devPrefix(t, map[string]any{
		"plugins.obsidian-vault.vault_path": scratch,
		"daemon.index_path":                 filepath.Join(t.TempDir(), "index.db"),
		"daemon.port":                       17999,
	}))
	cfg, err := Load(Options{})
	if err != nil {
		t.Fatalf("scratch data refused: %v", err)
	}
	if cfg.Port != 17999 {
		t.Fatalf("port = %d, want the dev config's 17999 (AGENTM_INSTALL_PREFIX not read)", cfg.Port)
	}
}

func TestADevSessionRefusesTheLiveIndexAndPort(t *testing.T) {
	f := newDevFixture(t, nil)
	scratch := t.TempDir()
	t.Setenv("AGENTM_HOME", f.worktree)
	// No daemon.port: the live default port, and the default index under HOME.
	t.Setenv("AGENTM_INSTALL_PREFIX", devPrefix(t, map[string]any{
		"plugins.obsidian-vault.vault_path": scratch,
		"daemon.index_path":                 filepath.Join(t.TempDir(), "index.db"),
	}))
	_, err := Load(Options{})
	wantRefusal(t, err, "daemon port")

	live, ok := LiveInstall()
	if !ok {
		t.Fatal("no live install found under the fixture HOME")
	}
	_, err = Load(Options{IndexPath: live.IndexPath, Port: 17998, PortSet: true})
	wantRefusal(t, err, "index")
}

func TestInstalledModeIsUntouched(t *testing.T) {
	f := newDevFixture(t, nil)
	// AGENTM_HOME unset: the live install resolves its own data.
	cfg, err := Load(Options{})
	if err != nil {
		t.Fatalf("installed mode refused: %v", err)
	}
	if cfg.VaultPath != realAbs(f.liveVault) && cfg.VaultPath != f.liveVault {
		t.Fatalf("vault = %q, want the live vault", cfg.VaultPath)
	}
	// AGENTM_HOME on an unpacked release (no .git) is not a dev session.
	t.Setenv("AGENTM_HOME", f.release)
	if _, err := Load(Options{}); err != nil {
		t.Fatalf("a release named by AGENTM_HOME refused: %v", err)
	}
}

func TestNoLiveInstallNothingToProtect(t *testing.T) {
	f := newDevFixture(t, nil)
	if err := os.Remove(filepath.Join(f.home, ".claude", ".agentm-config.json")); err != nil {
		t.Fatal(err)
	}
	t.Setenv("AGENTM_HOME", f.worktree)
	t.Setenv("MEMORY_ROOT", t.TempDir())
	if _, err := Load(Options{}); err != nil {
		t.Fatalf("refused with no live install on the machine: %v", err)
	}
}

func TestAWorktreeCountsAsAWorkingCopy(t *testing.T) {
	f := newDevFixture(t, nil)
	wt := t.TempDir()
	if err := os.WriteFile(filepath.Join(wt, ".git"), []byte("gitdir: elsewhere\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	t.Setenv("AGENTM_HOME", wt)
	_ = f
	_, err := Load(Options{})
	wantRefusal(t, err, "vault")
}
