package update

import (
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// An install from before the package put AgentM's hooks, skills and agent straight
// into ~/.claude. They go to ~/.agentm/backups once what replaces each of them runs.

// Hooks AgentM shipped and no longer does. The release has no copy to name them, so
// an older install's copy and settings.json entry would otherwise stay. A folder of
// one of these names is AgentM's by the same test as any hook's.
var retiredHooks = []string{"memory-reflect-idle"}

// Agents AgentM shipped and no longer does. A plain file of one of these names is
// AgentM's only when it carries every marker each version of it carried: a looser
// test would take an agent the operator wrote and named the same.
var retiredAgents = map[string][]string{"adapt-evaluator.md": {"name: adapt-evaluator", "adapt_skills.py"}}

func (u *updater) claude(parts ...string) string {
	return filepath.Join(append([]string{u.home, ".claude"}, parts...)...)
}

// oldHook matches a settings entry an earlier install merged.
func (u *updater) oldHook(names []string) *regexp.Regexp {
	prefix := regexp.QuoteMeta(u.claude())
	// A source install's own binary, quoted when it must be.
	any := []string{"^'?" + prefix + "/bin/agentmd'? hook "}
	for _, n := range names {
		n = regexp.QuoteMeta(n)
		any = append(any, `\.claude/hooks/(?:`+n+`/)?`+n+`\.sh\b`, prefix+"/hooks/"+n+"/"+n+`\.sh\b`)
	}
	return regexp.MustCompile(strings.Join(any, "|"))
}

// withoutOldHooks takes AgentM's own entries out of a settings.json, and says how
// many went.
func withoutOldHooks(settings *pytext.Object, old *regexp.Regexp) (gone int) {
	events, ok := settings.Values["hooks"].(*pytext.Object)
	if !ok {
		return 0
	}
	for _, event := range slices.Clone(events.Keys) {
		groups, ok := events.Values[event].([]any)
		if !ok {
			continue
		}
		left := slices.DeleteFunc(slices.Clone(groups), func(g any) bool {
			group, ok := g.(*pytext.Object)
			if !ok {
				return false
			}
			hooks, ok := group.Values["hooks"].([]any)
			if !ok {
				return false
			}
			stay := slices.DeleteFunc(slices.Clone(hooks), func(h any) bool {
				hook, ok := h.(*pytext.Object)
				if !ok {
					return false
				}
				command, ok := hook.Values["command"].(string)
				return ok && old.MatchString(command)
			})
			gone += len(hooks) - len(stay)
			group.Set("hooks", stay)
			return len(stay) == 0 && len(hooks) > 0
		})
		if events.Set(event, left); len(left) == 0 && len(groups) > 0 {
			events.Delete(event)
		}
	}
	if gone > 0 && len(events.Keys) == 0 {
		settings.Delete("hooks")
	}
	return gone
}

// isOurs says whether a file an older install put in ~/.claude is AgentM's, and not
// one of the operator's with its name.
func isOurs(path, plugin string) bool {
	info, err := os.Lstat(path)
	if err != nil {
		return false
	}
	name, in := filepath.Base(path), filepath.Base(filepath.Dir(path))
	if info.Mode()&fs.ModeSymlink != 0 {
		to, _ := os.Readlink(path)
		return slices.ContainsFunc([]string{"/harness/", "/adapters/claude-code/", "/templates/scripts/"}, func(part string) bool {
			return strings.Contains(to, part)
		})
	}
	holds := func(p string, marks ...string) bool {
		body, err := hookrt.ReadText(p)
		return err == nil && !slices.ContainsFunc(marks, func(m string) bool { return !strings.Contains(body, m) })
	}
	plain := func(p string) bool {
		info, err := os.Stat(p)
		return err == nil && info.Mode().IsRegular()
	}
	switch {
	case in == "agents" && retiredAgents[name] != nil:
		return holds(path, retiredAgents[name]...)
	case in == "hooks" && name == "lib":
		held, err := os.ReadDir(path)
		return err == nil && !slices.ContainsFunc(held, func(e os.DirEntry) bool {
			_, err := os.Lstat(filepath.Join(plugin, "hooks", "lib", e.Name()))
			return err != nil && e.Name() != "__pycache__"
		})
	case in == "hooks":
		// Its script, or (since task 214) the fragment that runs it from agentmd.
		return plain(filepath.Join(path, "hook.md")) &&
			(plain(filepath.Join(path, name+".sh")) || plain(filepath.Join(path, "settings-fragment-bash.json")))
	case in == "bin":
		return info.Mode().IsRegular()
	case in == "scripts":
		return holds(path, "harness is pulling its weight")
	case info.IsDir():
		path = filepath.Join(path, "SKILL.md")
	}
	return holds(path, "agentm") || holds(path, "MemoryVault")
}

func (u *updater) retireOldInstall(root string, claude plugin, agyDone bool) error {
	plugin := filepath.Join(root, "claude", "agentm")
	names := func(dir string) (found []string) {
		all, _ := os.ReadDir(filepath.Join(plugin, dir))
		for _, e := range all {
			found = append(found, e.Name())
		}
		return found
	}
	hooks := slices.DeleteFunc(names("hooks"), func(n string) bool {
		return n == "lib" || !hookrt.IsDir(filepath.Join(plugin, "hooks", n))
	})
	hooks = append(hooks, retiredHooks...)
	backup := filepath.Join(u.home, ".agentm", "backups", time.Now().Format("package-install-20060102T150405"))
	if done, err := u.retireOldHooks(u.oldHook(hooks), claude, backup); err != nil {
		return fmt.Errorf("%s: %w; its old hook entries would run beside the plugin's", u.claude("settings.json"), err)
	} else if !done || claude != enabled {
		return nil
	}

	var old []string
	for _, n := range names("skills") {
		old = append(old, u.claude("skills", n))
	}
	agents := names("agents")
	for n := range retiredAgents {
		agents = append(agents, n)
	}
	for _, n := range agents {
		old = append(old, u.claude("agents", n))
	}
	old = append(old, u.claude("scripts", "telemetry.sh"))
	run := []string{u.claude("bin", "agentmd")}
	for _, n := range append(hooks, "lib") {
		run = append(run, u.claude("hooks", n))
	}
	if agyDone {
		old = append(old, run...)
	} else if slices.ContainsFunc(run, there) {
		u.problem("%s was left in place: the Antigravity plugin still runs it", u.claude("hooks"))
	}
	moved := 0
	var failed []error
	for _, p := range old {
		if !there(p) || !isOurs(p, plugin) {
			continue
		}
		dest := filepath.Join(backup, filepath.Base(filepath.Dir(p)), filepath.Base(p))
		err := os.MkdirAll(filepath.Dir(dest), 0o755)
		if err == nil {
			err = os.Rename(p, dest) // a link moves as a link
		}
		if err != nil {
			failed = append(failed, err)
			continue
		}
		moved++
	}
	if moved > 0 {
		u.say("moved %d older agentm files from %s to %s", moved, u.claude(), backup)
	}
	return errors.Join(failed...)
}

// retireOldHooks is false when the old hooks must stay, since nothing replaces them.
func (u *updater) retireOldHooks(old *regexp.Regexp, claude plugin, backup string) (bool, error) {
	path := u.claude("settings.json")
	body, err := hookrt.ReadSmall(path)
	if errors.Is(err, fs.ErrNotExist) {
		return true, nil
	}
	if err != nil {
		return false, err
	}
	held, err := pytext.LoadsInOrder(body)
	if err != nil {
		return false, err
	}
	settings, ok := held.(*pytext.Object)
	if !ok {
		return false, errors.New("not a JSON object")
	}
	gone := withoutOldHooks(settings, old)
	if gone == 0 {
		return true, nil
	}
	if claude != enabled {
		why := "not installed"
		if claude == disabled {
			why = "disabled (claude plugin enable " + agentmPlugin + ")"
		}
		u.problem("the older install's hooks were left in settings.json: the Claude plugin is %s", why)
		return false, nil
	}
	mode := modeOf(path, 0o600)
	if err := put(strings.NewReader(string(body)), filepath.Join(backup, "settings.json"), mode); err != nil {
		return false, err
	}
	// A settings.json that is a link (a dotfiles repo's) keeps being one.
	to := real(path)
	if err := hookrt.ReplacePrivateFile(to, pytext.Dumps(settings, 2)+"\n"); err != nil {
		return false, err
	}
	u.say("took %d hook entries out of settings.json", gone)
	return true, os.Chmod(to, mode)
}

// there is true for anything at p, a link to nowhere included.
func there(p string) bool {
	_, err := os.Lstat(p)
	return err == nil
}

func modeOf(path string, otherwise os.FileMode) os.FileMode {
	if info, err := os.Stat(path); err == nil {
		return info.Mode().Perm()
	}
	return otherwise
}

// real is where a path leads, from the root, with every link in it followed as far
// as what is there goes and the rest as it is spelled: a folder on a disk that is
// not mounted is still told apart from one that is.
func real(path string) string {
	if !filepath.IsAbs(path) {
		if wd, err := os.Getwd(); err == nil {
			path = wd + "/" + path // not joined: `..` is the parent of where a link leads
		}
	}
	names := func(p string) []string { return strings.Split(filepath.ToSlash(p[len(filepath.VolumeName(p)):]), "/") }
	root := func(p string) string { return filepath.VolumeName(p) + string(filepath.Separator) }
	at, rest := root(path), names(path)
	for links := 0; len(rest) > 0; {
		name := rest[0]
		rest = rest[1:]
		if name == ".." {
			at = filepath.Dir(at)
			continue
		}
		at = filepath.Join(at, name)
		to, err := os.Readlink(at)
		if name == "" || name == "." || err != nil || links == 40 { // more is a loop
			continue
		}
		links++
		if at = filepath.Dir(at); filepath.IsAbs(to) {
			at = root(to)
		}
		rest = append(names(to), rest...)
	}
	return at
}
