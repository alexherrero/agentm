// Package hookrt is what every `agentmd hook <name>` shares: it reads the
// payload once, works out which host fired the hook, finds the engine and the
// memory root, keeps a hook's own failure from ever blocking a session, and
// shapes the answer for Claude Code or for Antigravity.
//
// It replaces the bash and PowerShell wrappers around Python (task 214). Each
// rule here is the one those wrappers and harness/hooks/lib/ apply today, held
// to the same cases by this package's tests.
package hookrt

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/pytext"
	"time"
)

// Env is the process environment a hook reads, kept apart so a test can give
// each case its own.
type Env struct {
	Getenv func(string) string
	Clock  func() time.Time // nil is the real one
}

// Now is the time a hook stamps its records with and reads dates against.
func (e Env) Now() time.Time {
	if e.Clock != nil {
		return e.Clock()
	}
	return time.Now()
}

// OSEnv reads the real environment.
func OSEnv() Env { return Env{Getenv: os.Getenv} }

func (e Env) Get(k string) string {
	if e.Getenv == nil {
		return ""
	}
	return e.Getenv(k)
}

// Home is the home folder every Python writer uses: $USERPROFILE on Windows,
// where a shell can set HOME to another folder, and $HOME elsewhere, each with
// the other to fall back on. It is read from this Env only, so a test's environment never reaches the real home. ""
// when neither is set, and then nothing under a home is looked for.
func (e Env) Home() string {
	first, second := "HOME", "USERPROFILE"
	if runtime.GOOS == "windows" {
		first, second = second, first
	}
	if h := e.Get(first); h != "" {
		return h
	}
	return e.Get(second)
}

// AgentmHomeError says AGENTM_HOME is set and names no agentm tree.
type AgentmHomeError struct{ Value string }

func (e *AgentmHomeError) Error() string {
	return fmt.Sprintf("agentm: AGENTM_HOME is set to %s, which is not an agentm tree; unset it or point it at one", e.Value)
}

func isTree(root string) bool {
	if root == "" {
		return false
	}
	fi, err := os.Stat(filepath.Join(root, "scripts", "harness_memory.py"))
	return err == nil && fi.Mode().IsRegular()
}

// Locate finds the engine the one way (wiki/designs/agentm-hld.md, finding the
// engine; harness/hooks/lib/locate-agentm.sh): AGENTM_HOME when set, then
// ~/.local/share/agentm/current, and nothing else. A tree counts when it holds
// scripts/harness_memory.py. It returns "" with no error when there is none,
// and an *AgentmHomeError when AGENTM_HOME is set and wrong, which is never a
// fall-through. The path is returned as found, not resolved, so a caller that
// went through `current` stays on it.
func Locate(env Env) (string, error) {
	if v := env.Get("AGENTM_HOME"); v != "" {
		if isTree(v) {
			return trimTrailingSep(v), nil
		}
		return "", &AgentmHomeError{Value: v}
	}
	home := env.Home()
	if home == "" {
		return "", nil
	}
	current := filepath.Join(home, ".local", "share", "agentm", "current")
	if isTree(current) {
		return current, nil
	}
	return "", nil
}

// trimTrailingSep drops trailing separators: "/" everywhere, and "\" only on
// Windows, where it is one (on Unix it is an ordinary file-name character).
func trimTrailingSep(p string) string {
	cut := "/"
	if filepath.Separator == '\\' {
		cut = `/\`
	}
	t := strings.TrimRight(p, cut)
	if t == "" || (len(t) == 2 && t[1] == ':') {
		return p // a root keeps its separator
	}
	return t
}

// ConfigPath is the kernel config the hooks read:
// ${AGENTM_INSTALL_PREFIX:-$HOME/.claude}/.agentm-config.json. "" when there
// is neither a prefix nor a home.
func ConfigPath(env Env) string {
	prefix := CleanPath(env, pytext.Strip(env.Get("AGENTM_INSTALL_PREFIX")))
	if prefix == "" || prefix == "." {
		home := env.Home()
		if home == "" {
			return ""
		}
		prefix = filepath.Join(home, ".claude")
	}
	return filepath.Join(prefix, ".agentm-config.json")
}

// MemoryRoot is the memory root a hook works in, resolved exactly as the
// hooks' `_resolve_vault_path` does: $MEMORY_ROOT, then the deprecated alias
// $MEMORY_VAULT_PATH, then the kernel config's
// plugins.obsidian-vault.vault_path (or the legacy flat vault_path) with a
// safe relative plugins.obsidian-vault.memory_root on its end. "" when none.
func MemoryRoot(env Env) string {
	if v := memoryRootExport(env); v != "" {
		return v
	}
	root, parts := configuredVault(env)
	if root != "" && len(parts) > 0 {
		root = joinLikePython(root, parts)
	}
	return root
}

// VaultRoot is the folder the memory root sits in, as harness_memory.vault_path()
// finds it: the export with the configured memory_root taken off its end (an
// export without that end is a flat vault, and both roots at once), else the
// config's vault_path. It has to be a folder; "" when there is none.
func VaultRoot(env Env) string {
	vault, parts := configuredVault(env)
	export := memoryRootExport(env)
	if export != "" {
		vault = export
	}
	if vault == "" {
		return ""
	}
	if vault = CleanPath(env, vault); !IsDir(vault) {
		return ""
	}
	if export != "" && len(parts) > 0 {
		return withoutEnd(vault, parts)
	}
	return vault
}

// withoutEnd is what is above parts when the path ends in them, else the path.
func withoutEnd(path string, parts []string) string {
	sep := string(filepath.Separator)
	above, ok := strings.CutSuffix(path, sep+strings.Join(parts, sep))
	switch {
	case !ok:
		return path
	case above == filepath.VolumeName(path): // the top of the disk keeps its separator
		return above + sep
	}
	return above
}

func memoryRootExport(env Env) string {
	if v := pytext.Strip(env.Get("MEMORY_ROOT")); v != "" {
		return v
	}
	return pytext.Strip(env.Get("MEMORY_VAULT_PATH"))
}

// configuredVault is the config's vault path as written, and its memory_root's
// parts: none when that is not a safe relative path.
func configuredVault(env Env) (string, []string) {
	cfg := ConfigPath(env)
	if cfg == "" {
		return "", nil
	}
	data, err := os.ReadFile(cfg)
	if err != nil {
		return "", nil
	}
	var d map[string]any
	if json.Unmarshal(data, &d) != nil || d == nil {
		return "", nil
	}
	root := truthyString(d["plugins.obsidian-vault.vault_path"])
	if root == "" {
		root = truthyString(d["vault_path"])
	}
	rel, _ := d["plugins.obsidian-vault.memory_root"].(string)
	rel = strings.ReplaceAll(strings.TrimSpace(rel), `\`, "/")
	if strings.HasPrefix(rel, "/") || strings.Contains(rel, ":") {
		return root, nil
	}
	var parts []string
	for _, s := range strings.Split(rel, "/") {
		if s != "" {
			parts = append(parts, s)
		}
	}
	if contains(parts, "..") {
		return root, nil
	}
	return root, parts
}

func truthyString(v any) string {
	s, _ := v.(string)
	return pytext.Strip(s)
}

func contains(xs []string, x string) bool {
	for _, s := range xs {
		if s == x {
			return true
		}
	}
	return false
}

// joinLikePython is os.path.join(root, *parts) for parts holding no separator:
// unlike filepath.Join it keeps "." parts and never cleans, so the path is the
// one the Python hooks printed, byte for byte.
func joinLikePython(root string, parts []string) string {
	sep := string(filepath.Separator)
	out := root
	for _, p := range parts {
		if strings.HasSuffix(out, "/") || strings.HasSuffix(out, sep) {
			out += p
		} else {
			out += sep + p
		}
	}
	return out
}
