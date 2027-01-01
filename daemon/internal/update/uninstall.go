package update

import (
	"cmp"
	"encoding/json"
	"errors"
	"io"
	"io/fs"
	"os"
	"os/user"
	"path/filepath"
	"regexp"
	"runtime"
	"slices"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

const defaultMemory = "agentm-memory"

// keptInAgentm is inside ~/.agentm and never AgentM's to remove: the device-local
// storage backend's notes, and a Drive-backed vault's git folder.
var keptInAgentm = []string{"memory", "vault-git"}

// Uninstall removes what an install put down and, with purge, what AgentM wrote
// since. The memory folder stays, always.
func Uninstall(purge bool, env hookrt.Env, out io.Writer) (problems []string, err error) {
	u, free, err := begin(env, out, "unset it to uninstall the release")
	if err != nil {
		return nil, err
	}
	defer free()
	if err := u.settings().Check(); err != nil { // they say where the memory is, and it must not be deleted
		return nil, err
	}
	memory := u.memoryFolders()
	u.unregisterTools()
	u.removeClaudePlugin()
	u.removeAgyPlugin()
	u.removeAgyHelper()
	before := len(u.problems)
	u.removeService()
	u.removeRunner()
	if len(u.problems) > before {
		// A job still loaded would start a binary or script that is gone, again and again.
		u.problem("the release and its binaries were kept, for the job that is still loaded; run agentm-update --uninstall again once it unloads")
		return u.problems, nil
	}
	for _, name := range slices.Concat(binaries, newer, []string{"agentm-update"}) {
		u.remove(filepath.Join(u.bin(), name), memory)
	}
	stale, _ := filepath.Glob(filepath.Join(u.bin(), ".*.new-*"))
	for _, p := range stale {
		os.Remove(p)
	}
	u.remove(u.share(), memory)
	copied := u.claudeCopy()
	if purge {
		for _, p := range append(u.state(), copied) {
			if p != "" {
				u.remove(p, memory)
			}
		}
		if dir := filepath.Join(u.home, ".agentm"); !slices.ContainsFunc(memory, func(m string) bool { return inside(m, real(dir)) }) {
			os.Remove(dir) // only once nothing is kept in it
		}
	}
	for i, m := range memory {
		if hookrt.IsDir(m) && !slices.Contains(memory[:i], m) {
			u.say("kept %s", m)
		}
	}
	if purge {
		return u.problems, nil
	}
	if left := slices.DeleteFunc(u.state(), func(p string) bool { return !there(p) }); len(left) > 0 {
		u.say("kept agentm's settings and state (--uninstall --purge removes them): %s", strings.Join(left, ", "))
	}
	if copied != "" {
		u.say("Claude Code keeps its own copy of the plugin for the sessions still open, and clears it later by itself "+
			"(--uninstall --purge removes it now): %s", copied)
	}
	return u.problems, nil
}

// ── what must stay ───────────────────────────────────────────────────────────

// memoryFolders is every folder that may hold the memory, with its links followed.
// Nothing under one of them is removed, and nothing that holds one.
func (u *updater) memoryFolders() (found []string) {
	found = append(found, filepath.Join(u.home, defaultMemory))
	for _, k := range keptInAgentm {
		found = append(found, filepath.Join(u.home, ".agentm", k))
	}
	named := u.settings().Vaults()
	for _, k := range []string{"MEMORY_ROOT", "MEMORY_VAULT_PATH", "AGENTM_DEVICE_LOCAL_ROOT"} {
		named = append(named, u.env.Get(k))
	}
	for _, p := range named {
		if p != "" {
			found = append(found, hookrt.CleanPath(u.env, p))
		}
	}
	for i, p := range found {
		found[i] = real(p)
	}
	return found
}

// inside is true for dir itself too. One folder can have two spellings: most Mac
// disks ignore the case of a name.
func inside(dir, p string) bool {
	this, err := os.Stat(dir)
	for {
		if p == dir {
			return true
		}
		if info, at := os.Stat(p); err == nil && at == nil && os.SameFile(this, info) {
			return true
		}
		up := filepath.Dir(p)
		if up == p {
			return false
		}
		p = up
	}
}

// remove deletes a file, link or folder of AgentM's. A link goes, never what it
// names.
func (u *updater) remove(path string, memory []string) {
	info, err := os.Lstat(path)
	if err != nil {
		return
	}
	if info.Mode()&fs.ModeSymlink == 0 {
		at := real(path)
		for _, m := range memory {
			if inside(at, m) || inside(m, at) {
				u.problem("%s was left in place: it is, holds or sits in the memory folder %s", path, m)
				return
			}
		}
	}
	if err := os.RemoveAll(path); err != nil { // it follows no link
		u.problem("%v", err)
		return
	}
	u.say("removed %s", path)
}

// state is what AgentM writes while it runs: its settings, the runner's jobs and
// state, backups, the daemon's index, logs and caches.
func (u *updater) state() []string {
	found := []string{u.claude(".agentm-config.json")}
	inside, _ := os.ReadDir(filepath.Join(u.home, ".agentm"))
	for _, e := range inside {
		if !slices.Contains(keptInAgentm, e.Name()) {
			found = append(found, filepath.Join(u.home, ".agentm", e.Name()))
		}
	}
	found = append(found, filepath.Join(u.home, ".local", "state", "agentm"), filepath.Join(u.home, ".cache", "agentm"))
	for _, k := range []string{"XDG_STATE_HOME", "XDG_CACHE_HOME"} {
		if set := u.env.Get(k); set != "" {
			found = append(found, filepath.Join(set, "agentm"))
		}
	}
	if runtime.GOOS == "darwin" {
		found = append(found, filepath.Join(u.home, "Library", "Application Support", "agentm"), filepath.Join(u.home, "Library", "Logs", "agentm"))
	}
	var once []string
	for _, p := range found {
		if !slices.Contains(once, p) {
			once = append(once, p)
		}
	}
	return once
}

// ── the hosts ────────────────────────────────────────────────────────────────

type marketplace struct {
	Name            string `json:"name"`
	Path            string `json:"path"`
	InstallLocation string `json:"installLocation"`
}

// marketplaces is false when Claude cannot be asked.
func (u *updater) marketplaces() (all []marketplace, ok bool) {
	r := u.run([]string{"claude", "plugin", "marketplace", "list", "--json"})
	return all, json.Unmarshal([]byte(r.out), &all) == nil && r.code == 0
}

func agentms(m marketplace) bool { return m.Name == "agentm" }

// removeClaudePlugin takes the plugin and the marketplace the install added out,
// through Claude's own command. One that reads from somewhere other than this
// install is someone else's.
func (u *updater) removeClaudePlugin() {
	if !u.onPath("claude") {
		return
	}
	all, ok := u.marketplaces()
	row, listed := u.claudeRow()
	if !ok || !listed {
		u.problem("Claude could not say which plugins it has, so %s was left: claude plugin uninstall %s", agentmPlugin, agentmPlugin)
		return
	}
	at := slices.IndexFunc(all, agentms)
	if at < 0 {
		if row != nil {
			u.problem("Claude has %s but no agentm marketplace; remove it with `claude plugin uninstall %s`", agentmPlugin, agentmPlugin)
		}
		return
	}
	if from := cmp.Or(all[at].Path, all[at].InstallLocation); from == "" || !inside(real(u.share()), real(from)) {
		u.say("Claude Code: %s comes from %s, not this install; left as it is", agentmPlugin, cmp.Or(from, "a place Claude does not name"))
		return
	}
	if row != nil {
		if r := u.run([]string{"claude", "plugin", "uninstall", "--scope", "user", agentmPlugin}); r.code != 0 {
			u.problem("the Claude plugin was not uninstalled: %s", r.last())
			return
		}
	}
	if r := u.run([]string{"claude", "plugin", "marketplace", "remove", "agentm"}); r.code != 0 {
		u.problem("the agentm marketplace was not removed from Claude: %s", r.last())
		return
	}
	u.say("Claude Code: plugin %s and its marketplace removed", agentmPlugin)
}

// claudeCopy is Claude Code's own copy of the plugin, once the plugin is gone from
// it. Claude keeps it for the sessions still open and clears it in a later sweep.
// It is "" while Claude still has an agentm plugin or marketplace, whoever's: that
// copy is in use. And it is "" when Claude can't be asked, or would answer for
// another settings folder than this one.
func (u *updater) claudeCopy() string {
	copied := u.claude("plugins", "cache", "agentm")
	if !hookrt.IsDir(copied) || !u.onPath("claude") {
		return ""
	}
	if other := u.env.Get("CLAUDE_CONFIG_DIR"); other != "" && real(hookrt.CleanPath(u.env, other)) != real(u.claude()) {
		return ""
	}
	if all, ok := u.marketplaces(); !ok || slices.ContainsFunc(all, agentms) {
		return ""
	}
	var rows []claudePlugin
	r := u.run([]string{"claude", "plugin", "list", "--json"})
	if r.code != 0 || json.Unmarshal([]byte(r.out), &rows) != nil ||
		slices.ContainsFunc(rows, func(p claudePlugin) bool { return strings.HasSuffix(p.ID, "@agentm") }) {
		return ""
	}
	return copied
}

var rulesWithGap = regexp.MustCompile("(?s)\n*" + rulesBegin + ".*?" + rulesEnd + "\n*")

func (u *updater) removeAgyPlugin() {
	var installed []string
	for _, at := range []string{"plugins", "*/plugins", "*/*/plugins"} {
		found, _ := filepath.Glob(u.gemini(at, "agentm"))
		installed = append(installed, found...)
	}
	if u.agyPresent() {
		var all []struct {
			Name string `json:"name"`
		}
		r := u.run([]string{"agy", "plugin", "list", "--json"})
		if (r.code != 0 || json.Unmarshal([]byte(r.out), &all) != nil) && len(installed) > 0 {
			u.problem("the Antigravity plugin was left in place: agy could not say which plugins it has: %s", r.last())
		}
		for _, p := range all {
			if p.Name != "agentm" {
				continue
			}
			if r := u.run([]string{"agy", "plugin", "uninstall", "agentm"}); r.code != 0 {
				u.problem("the Antigravity plugin was not uninstalled: %s", r.last())
			} else {
				u.say("Antigravity: plugin agentm removed")
			}
			break
		}
	} else if len(installed) > 0 {
		u.problem("the Antigravity plugin was left in place: `agy` is not on PATH (agy plugin uninstall agentm)")
	}
	path := u.gemini("GEMINI.md")
	old, err := hookrt.ReadText(path)
	if err != nil {
		if !errors.Is(err, fs.ErrNotExist) {
			u.problem("%s: %v", path, err)
		}
		return
	}
	left := strings.Trim(rulesWithGap.ReplaceAllString(old, "\n\n"), "\n")
	if left == strings.Trim(old, "\n") {
		return
	}
	if strings.TrimSpace(left) == "" {
		err = os.Remove(path)
	} else {
		err = put(strings.NewReader(left+"\n"), path, modeOf(path, 0o644))
	}
	if err != nil {
		u.problem("%s: %v", path, err)
		return
	}
	u.say("took agentm's section out of %s", path)
}

// ── the login services ───────────────────────────────────────────────────────

var jobPath = regexp.MustCompile(`(?m)^\s*path = (.+)$`)

// unloadLaunchd unloads this HOME's job for a label and deletes its agent file.
func (u *updater) unloadLaunchd(label, what string) {
	path := u.plist(label)
	if !hookrt.Exists(path) {
		return
	}
	if r := u.launchctl("print", domain()+"/"+label); r.code == 0 {
		if m := jobPath.FindStringSubmatch(r.out); m == nil || real(strings.TrimSpace(m[1])) != real(path) {
			u.say("%s is loaded from another file than %s; that job stays loaded", label, path)
		} else if r := u.launchctl("bootout", domain()+"/"+label); r.code != 0 {
			u.problem("%s's launchd job did not unload: %s", what, r.last())
			return
		}
	}
	u.removeFile(path)
}

// disableSystemd stops and disables the first of these units, when it is this
// HOME's, and deletes them all.
func (u *updater) disableSystemd(names ...string) {
	var files []string
	for _, n := range names {
		if p := u.unit(n); hookrt.Exists(p) {
			files = append(files, p)
		}
	}
	if len(files) == 0 {
		return
	}
	first := filepath.Base(files[0])
	loaded := ""
	if r := u.systemctl("show", "-p", "FragmentPath", "--value", first); r.code == 0 {
		loaded = strings.TrimSpace(r.out)
	}
	mine := loaded != "" && real(loaded) == real(files[0])
	if mine {
		if r := u.systemctl("disable", "--now", first); r.code != 0 {
			u.problem("systemctl --user disable --now %s: %s", first, r.last())
			return
		}
	} else if loaded != "" {
		u.say("%s runs from %s, not %s; that unit stays", first, loaded, files[0])
	}
	for _, f := range files {
		u.removeFile(f)
	}
	if mine {
		u.systemctl("daemon-reload")
	}
}

func (u *updater) removeFile(path string) {
	if err := os.Remove(path); err != nil {
		u.problem("%v", err)
		return
	}
	u.say("removed %s", path)
}

func (u *updater) removeService() {
	switch manager, err := u.serviceManager(); {
	case err != nil:
		u.problem("the memory daemon: %v", err)
	case manager == "launchd":
		u.unloadLaunchd(daemonLabel, "the memory daemon")
	case manager == "systemd":
		u.disableSystemd(daemonUnit)
	}
}

var loginHome = func() string {
	who, err := user.Current()
	if err != nil {
		return ""
	}
	return who.HomeDir
}

// removeRunner takes out the runner's trigger, set up by hand from
// templates/triggers: the launchd job or the systemd units. A crontab line is said,
// not edited: crontab is the login user's, whichever HOME this runs in.
func (u *updater) removeRunner() {
	u.unloadLaunchd(runnerLabel, "the runner")
	u.disableSystemd(runnerTimer, "agentm-runner.service")
	marks := []string{filepath.Join(u.current(), runnerScript)}
	// The template's line spells HOME as $HOME, which is this HOME only when this is
	// the login user's own.
	if login := loginHome(); login != "" && real(login) == real(u.home) {
		for _, home := range []string{"$HOME", "${HOME}", "~"} {
			marks = append(marks, home+"/.local/share/agentm/current/"+runnerScript)
		}
	}
	r := u.run([]string{cmp.Or(u.env.Get("AGENTM_CRONTAB"), "crontab"), "-l"})
	for line := range strings.Lines(r.out) {
		if r.code == 0 && !strings.HasPrefix(strings.TrimSpace(line), "#") &&
			slices.ContainsFunc(marks, func(m string) bool { return strings.Contains(line, m) }) {
			u.say("your crontab still runs agentm-runner.sh: take that line out with `crontab -e`")
			return
		}
	}
}
