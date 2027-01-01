package update

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"slices"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// The two programs AgentM works inside, Claude Code and Antigravity: the plugin,
// the rules and the memory tools each of them gets.

const agentmPlugin = "agentm@agentm"

func (u *updater) onPath(name string) bool {
	return slices.ContainsFunc(filepath.SplitList(u.env.Get("PATH")), func(dir string) bool {
		_, err := exec.LookPath(filepath.Join(dir, name))
		return filepath.IsAbs(dir) && err == nil
	})
}

// ── Claude Code ──────────────────────────────────────────────────────────────

type claudePlugin struct {
	ID             string `json:"id"`
	Scope          string `json:"scope"`
	Enabled        *bool  `json:"enabled"`
	ReadFromFolder string `json:"readFromFolder"`
}

// claudeRow is nil when Claude does not have the plugin; ok is false when it could
// not say.
func (u *updater) claudeRow() (row *claudePlugin, ok bool) {
	var rows []claudePlugin
	got := u.run([]string{"claude", "plugin", "list", "--json"})
	if got.code != 0 || json.Unmarshal([]byte(got.out), &rows) != nil {
		return nil, false
	}
	for _, r := range rows {
		if r.ID == agentmPlugin && (r.Scope == "" || r.Scope == "user") {
			return &r, true
		}
	}
	return nil, true
}

// Whether a host runs AgentM's plugin.
type plugin int

const (
	absent plugin = iota
	disabled
	enabled
)

// claudePlugin installs the plugin through `current`.
func (u *updater) claudePlugin() plugin {
	if !u.onPath("claude") {
		u.say("Claude Code: skipped, `claude` is not on PATH")
		return absent
	}
	market := filepath.Join(u.current(), "claude")
	if row, _ := u.claudeRow(); row == nil {
		added := u.run([]string{"claude", "plugin", "marketplace", "add", market})
		if got := u.run([]string{"claude", "plugin", "install", agentmPlugin}); got.code != 0 {
			if added.code != 0 {
				got = added
			}
			u.problem("the Claude plugin was not installed: %s", got.last())
			return absent
		}
	} else {
		// It is read through `current`; this only refreshes the recorded version.
		u.run([]string{"claude", "plugin", "update", agentmPlugin})
	}
	row, _ := u.claudeRow()
	if row == nil {
		u.problem("Claude does not list %s after installing it", agentmPlugin)
		return absent
	}
	// Through the link, whichever way this machine spells the home directory.
	ours := []string{filepath.Join(market, "agentm"), filepath.Join(real(u.share()), "current", "claude", "agentm")}
	if from := row.ReadFromFolder; from != "" && !slices.Contains(ours, filepath.Clean(from)) {
		u.problem("Claude reads %s from %s, not %s", agentmPlugin, from, ours[0])
		return absent
	}
	if row.Enabled != nil && !*row.Enabled {
		u.say("Claude Code: plugin %s (disabled)", agentmPlugin)
		return disabled
	}
	u.say("Claude Code: plugin %s", agentmPlugin)
	return enabled
}

// ── Antigravity ──────────────────────────────────────────────────────────────

func (u *updater) gemini(parts ...string) string {
	return filepath.Join(append([]string{u.home, ".gemini"}, parts...)...)
}

func (u *updater) agyPresent() bool { return hookrt.IsDir(u.gemini()) && u.onPath("agy") }

var oldInstallHook = regexp.MustCompile(`\.claude/(hooks|bin/agentmd)\b`)

// agyPlugin installs the plugin the release was built with. It is true when nothing
// of Antigravity's runs the hooks an older install left.
func (u *updater) agyPlugin(version string) bool {
	if !u.agyPresent() {
		for _, at := range []string{"plugins", "*/plugins", "*/*/plugins"} {
			found, _ := filepath.Glob(u.gemini(at, "agentm", "hooks.json"))
			for _, p := range found {
				if body, _ := hookrt.ReadSmall(p); oldInstallHook.Match(body) {
					u.problem("the Antigravity plugin at %s was not replaced: `agy` is not on PATH", filepath.Dir(p))
					return false
				}
			}
		}
		return true
	}
	plugin := filepath.Join(u.current(), "antigravity", "agentm")
	if !hookrt.IsDir(plugin) {
		// A release from before the package held it, which a rollback can reach. Its
		// hooks need Python as much as this does.
		tmp, err := os.MkdirTemp("", "agentm-agy-")
		if err != nil {
			u.problem("the Antigravity plugin was not built: %v", err)
			return false
		}
		defer os.RemoveAll(tmp)
		plugin = filepath.Join(tmp, "agentm")
		if r := u.run([]string{"python3", filepath.Join(u.current(), "scripts", "emit_agy_hooks.py"),
			"--prefix", filepath.Join(u.current(), "claude", "agentm"), "--out", plugin, "--version", version}); r.code != 0 {
			u.problem("the Antigravity plugin was not built: %s", r.last())
			return false
		}
	}
	if r := u.run([]string{"agy", "plugin", "install", plugin}); r.code != 0 {
		u.problem("the Antigravity plugin was not installed: %s", r.last())
		return false
	}
	u.say("Antigravity: plugin agentm")
	return true
}

// The part of ~/.gemini/GEMINI.md that is AgentM's, as merge-managed-section.py
// writes it.
const (
	rulesBegin = "<!-- AGENTMEMORY:BEGIN"
	rulesEnd   = "<!-- AGENTMEMORY:END -->"
)

var rulesSection = regexp.MustCompile("(?s)" + rulesBegin + ".*?" + rulesEnd + "\n?")

// geminiRules puts the release's rules in Antigravity's global ones, and leaves
// every other byte there.
func (u *updater) geminiRules() error {
	body, err := os.ReadFile(filepath.Join(u.current(), "antigravity", "GEMINI.md"))
	if !hookrt.IsDir(u.gemini()) || errors.Is(err, fs.ErrNotExist) { // a release from before the package held them
		return nil
	}
	if err != nil {
		return err
	}
	path := u.gemini("GEMINI.md")
	old, err := hookrt.ReadText(path)
	if err != nil && !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	section := rulesBegin + " — managed by agentm; do not edit between these markers (refreshed on install --update) -->\n\n" +
		strings.TrimSpace(string(body)) + "\n\n" + rulesEnd + "\n"
	now := section
	if at := rulesSection.FindStringIndex(old); at != nil {
		now = old[:at[0]] + section + old[at[1]:]
	} else if strings.TrimSpace(old) != "" {
		gap := "\n\n"
		if strings.HasSuffix(old, "\n\n") {
			gap = ""
		} else if strings.HasSuffix(old, "\n") {
			gap = "\n"
		}
		now = old + gap + section
	}
	if now == old {
		return nil
	}
	return put(strings.NewReader(now), path, modeOf(path, 0o644))
}

// agyHelper puts AgentM Watch, the event watcher's helper, where the Antigravity app
// looks for the programs it can run. The app starts a new one switched off, and only
// the person switches it on. It works on a Mac.
func (u *updater) agyHelper() error {
	dir := u.gemini("config", "sidecars", "agentm-watch")
	body, err := os.ReadFile(filepath.Join(u.current(), "templates", "antigravity", "agentm-watch", "sidecar.json"))
	if errors.Is(err, fs.ErrNotExist) { // a release from before it, whose program has no such helper
		u.removeAgyHelper()
		return nil
	}
	if err != nil || runtime.GOOS != "darwin" || !hookrt.IsDir(u.gemini("config")) {
		return err
	}
	path := filepath.Join(dir, "sidecar.json")
	if old, err := hookrt.ReadSmall(path); err == nil && bytes.Equal(old, body) {
		return nil
	}
	if err := put(bytes.NewReader(body), path, 0o644); err != nil {
		return err
	}
	u.say("Antigravity: AgentM Watch is on its Automations page, switched off until you switch it on")
	return nil
}

func (u *updater) removeAgyHelper() {
	dir := u.gemini("config", "sidecars", "agentm-watch")
	path := filepath.Join(dir, "sidecar.json")
	if !there(path) {
		return
	}
	u.removeFile(path)
	_ = os.Remove(dir) // only once it is empty
}

// ── the vault's own check ────────────────────────────────────────────────────

// vaultCheck puts the check a saved note gets in <vault>/.harness, both twins: the
// vault syncs between machines. One without the marker is the operator's.
func (u *updater) vaultCheck() error {
	vault, _ := u.settings().Get("vault_path")
	if vault = hookrt.CleanPath(u.env, vault); !filepath.IsAbs(vault) || !hookrt.IsDir(vault) {
		return nil
	}
	for name, mode := range map[string]os.FileMode{"verify.sh": 0o755, "verify.ps1": 0o644} {
		body, err := os.ReadFile(filepath.Join(u.current(), "templates", "vault-"+name))
		if errors.Is(err, fs.ErrNotExist) { // a release from before there was one
			continue
		} else if err != nil {
			return err
		}
		dest := filepath.Join(vault, ".harness", name)
		held, err := hookrt.ReadSmall(dest)
		if err != nil && !errors.Is(err, fs.ErrNotExist) {
			return err
		}
		head := strings.Join(strings.SplitN(string(held), "\n", 4)[:min(3, strings.Count(string(held), "\n")+1)], "\n")
		if (err == nil || there(dest)) && !strings.Contains(head, "vault-verify (AgentM)") { // or a link to nowhere
			u.say("%s is not AgentM's; left as it is, so a saved note is not checked on this host", dest)
			continue
		}
		if string(held) == string(body) {
			continue
		}
		if err := put(strings.NewReader(string(body)), dest, mode); err != nil {
			return err
		}
	}
	return nil
}

// ── the memory tools ─────────────────────────────────────────────────────────

const memoryTools = "agentmemory"

// registerTools tells each host where the memory daemon answers, once it does.
func (u *updater) registerTools() {
	base := fmt.Sprintf("http://127.0.0.1:%d", u.daemonPort())
	if !answers(base + "/health") {
		return
	}
	if u.onPath("claude") {
		got := u.run([]string{"claude", "mcp", "get", memoryTools})
		if !strings.Contains(got.out, base+"/mcp") {
			if got.code == 0 { // registered at another address: a port that changed
				u.run([]string{"claude", "mcp", "remove", "--scope", "user", memoryTools})
			}
			if r := u.run([]string{"claude", "mcp", "add", "--scope", "user", "--transport", "http", memoryTools, base + "/mcp"}); r.code != 0 {
				u.problem("the memory tools were not registered with claude: %s", r.last())
			}
		}
	}
	if u.agyPresent() {
		if r := u.run([]string{"agy", "mcp", "add", memoryTools, base + "/mcp"}); r.code != 0 { // adds or updates
			u.problem("the memory tools were not registered with agy: %s", r.last())
		}
	}
}

func (u *updater) unregisterTools() {
	if u.onPath("claude") && u.run([]string{"claude", "mcp", "get", memoryTools}).code == 0 {
		if r := u.run([]string{"claude", "mcp", "remove", "--scope", "user", memoryTools}); r.code != 0 {
			u.problem("the memory tools are still registered with claude: %s", r.last())
		}
	}
	if u.agyPresent() && strings.Contains(u.run([]string{"agy", "mcp", "list"}).out, memoryTools) {
		if r := u.run([]string{"agy", "mcp", "remove", memoryTools}); r.code != 0 {
			u.problem("the memory tools are still registered with agy: %s", r.last())
		}
	}
}
