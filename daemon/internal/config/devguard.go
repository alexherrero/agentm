package config

// The dev-session guard (task 210). A dev session sets AGENTM_HOME to a
// working copy so hooks, jobs and the daemon run code that has not been
// released. That code must never touch the live install's data: its vault,
// the index the live daemon keeps, or the port the live daemon listens on.
// The guard sits here, in the resolver every agentmd command goes through, so
// a command typed by hand in a dev shell is covered as well as one a hook
// runs. harness_memory.py holds the Python twin; both read "live" the same
// way.
//
// Live means the install whose kernel config sits at ~/.claude — never the
// AGENTM_INSTALL_PREFIX a dev session points at its own config. With no live
// config there is no live install on this machine, and nothing to protect.
// With AGENTM_HOME unset, or naming an installed release (no .git), the
// guard is off: installed mode is untouched.

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strings"
)

// DevHome is the working copy AGENTM_HOME names, or "" when the process is
// not in a dev session. A working copy has a .git entry: a directory in a
// clone, a file in a worktree. An unpacked release has neither.
func DevHome() string {
	home := strings.TrimSpace(os.Getenv("AGENTM_HOME"))
	if home == "" {
		return ""
	}
	if _, err := os.Stat(filepath.Join(home, ".git")); err != nil {
		return ""
	}
	return home
}

// Live is what the live install uses.
type Live struct {
	ConfigPath string
	VaultPath  string // "" when the live config names none
	IndexPath  string
	Port       int
}

// LiveInstall reads the live install's values, or returns false when this
// machine has no live config. Only HOME is consulted: AGENTM_INSTALL_PREFIX,
// AGENTM_STATE_DIR and XDG_STATE_HOME are how a dev session moves its own
// data, so they cannot also say where the live data is.
func LiveInstall() (Live, bool) {
	home, err := os.UserHomeDir()
	if err != nil {
		return Live{}, false
	}
	path := filepath.Join(home, ".claude", ".agentm-config.json")
	blob, err := os.ReadFile(path)
	if err != nil {
		return Live{}, false
	}
	raw := map[string]any{}
	_ = json.Unmarshal(blob, &raw) // an unreadable live config still marks a live install
	l := Live{ConfigPath: path, Port: DefaultPort}
	v := strVal(raw, "plugins.obsidian-vault.vault_path")
	if v == "" {
		v = strVal(raw, "vault_path")
	}
	if v = strings.TrimSpace(v); v != "" {
		l.VaultPath = realAbs(expandHome(v))
	}
	if v := strings.TrimSpace(strVal(raw, "daemon.index_path")); v != "" {
		l.IndexPath = realAbs(expandHome(v))
	} else if runtime.GOOS == "darwin" {
		l.IndexPath = realAbs(filepath.Join(home, "Library", "Application Support", "agentm", "index.db"))
	} else {
		l.IndexPath = realAbs(filepath.Join(home, ".local", "state", "agentm", "index.db"))
	}
	if n, ok := intVal(raw, "daemon.port"); ok {
		l.Port = n
	}
	return l, true
}

// LiveDataError is the refusal. Its message names what was refused and how
// to point the session somewhere else.
type LiveDataError struct {
	What, Value, DevHome string
}

func (e *LiveDataError) Error() string {
	return fmt.Sprintf(
		"agentm: refusing the live %s (%s) in a dev session: AGENTM_HOME is the working copy %s. "+
			"Point the session at a vault, index and port of its own (a dev session does), or unset AGENTM_HOME",
		e.What, e.Value, e.DevHome)
}

// RefuseLive returns a *LiveDataError when the process is in a dev session
// and the resolved config names the live vault, index or port.
func RefuseLive(c *Config) error {
	dev := DevHome()
	if dev == "" {
		return nil
	}
	live, ok := LiveInstall()
	if !ok {
		return nil
	}
	if live.holds(c.VaultPath) {
		return &LiveDataError{"vault", c.VaultPath, dev}
	}
	if c.IndexPath != "" && sameFile(realAbs(c.IndexPath), live.IndexPath) {
		return &LiveDataError{"index", c.IndexPath, dev}
	}
	if c.Port == live.Port {
		return &LiveDataError{"daemon port", fmt.Sprint(c.Port), dev}
	}
	return nil
}

// LiveVault is true in a dev session when path is the live install's vault, a
// folder in it, or one that holds it.
func LiveVault(path string) bool {
	if DevHome() == "" {
		return false
	}
	live, ok := LiveInstall()
	return ok && live.holds(path)
}

func (l Live) holds(path string) bool {
	return l.VaultPath != "" && path != "" && overlaps(realAbs(path), l.VaultPath)
}

// overlaps is true when either path holds the other: a memory root inside the
// live vault is the live vault, and so is a folder that holds it.
func overlaps(a, b string) bool {
	return sameFile(a, b) || within(a, b) || within(b, a)
}

func sameFile(a, b string) bool {
	if runtime.GOOS == "windows" || runtime.GOOS == "darwin" {
		return strings.EqualFold(a, b)
	}
	return a == b
}

// realAbs is the absolute path with symlinks followed as far as the path
// exists, so /tmp and /private/tmp, or a vault reached through a link,
// compare equal.
func realAbs(p string) string {
	abs, err := filepath.Abs(p)
	if err != nil {
		return p
	}
	if r, err := filepath.EvalSymlinks(abs); err == nil {
		return r
	}
	dir, base := filepath.Split(abs)
	dir = filepath.Clean(dir)
	if dir == abs {
		return abs
	}
	return filepath.Join(realAbs(dir), base)
}
