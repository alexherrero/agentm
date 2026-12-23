// Package planstate says where a repository's plans are and which one a session
// is bound to: the read side of scripts/harness_memory.py that the session hooks
// ask. It writes nothing. A project in the vault keeps each plan as a task,
// `projects/<name>/tasks/<task>/`; one with no vault keeps a flat pair in its own
// `.harness/`. scripts/test_plan_state_differential.py holds the two readers to
// the same answers.
package planstate

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/config"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// Project is the project a folder belongs to.
type Project struct {
	Folder string // the session's folder
	Slug   string // "" when nothing names one
	// Dir is the project's own folder in the vault, and Root the folder its
	// projects sit under, whose lock a writer holds. Both are "" when the plans
	// are the repository's own.
	Dir, Root string
	registry  string // where a list of set-up repositories may still be, besides the state folder; "" when none is read
}

// Local is the repository's own state folder.
func (p *Project) Local() string { return hookrt.Under(p.Folder, ".harness") }

// ErrStorage is a configured storage that cannot be used. The plans may be
// there, so the repository's own folder is never answered in its place.
var ErrStorage = errors.New("the configured storage is not available")

// Find is the project of the session in folder. ctx bounds the one thing that
// may be slow and is not a file, asking git for the repository's name.
func Find(ctx context.Context, env hookrt.Env, folder string) (*Project, error) {
	p := &Project{Folder: hookrt.CleanPath(env, folder)}
	slugName, err := slugOf(ctx, p.Folder)
	if err != nil {
		return nil, err
	}
	if p.Slug = slugName; p.Slug == "" {
		return p, nil
	}
	s, err := readSettings(env)
	if err != nil {
		return nil, err
	}
	memoryRoot, err := s.memoryRoot(env)
	if errors.Is(err, errLiveVault) {
		return p, nil // a dev session has no vault here, and its plans are the repository's
	}
	if err != nil {
		return nil, err
	}
	slug, err := parts(p.Slug)
	if err != nil {
		return nil, err
	}
	if memoryRoot == "" {
		p.registry = hookrt.Under(deviceRoot(env), "_meta", "repos.json")
		return p, nil
	}
	root, dir := projectFolder(memoryRoot, slug)
	p.registry = hookrt.Under(root, "_meta", "repos.json")
	mode, err := s.mode(p.Local())
	if err != nil {
		return nil, err
	}
	if mode != "local" {
		p.Root, p.Dir = root, dir
	}
	return p, nil
}

// slugOf is the project's name: what `.harness/project.json` says, else the
// name of git's origin. A file that is not UTF-8 may name another project, and is
// an error; one that is not JSON names none, as in Python.
func slugOf(ctx context.Context, folder string) (string, error) {
	file, err := object(hookrt.Under(folder, ".harness", "project.json"))
	if errors.Is(err, pytext.ErrNotUTF8) {
		return "", err
	}
	if s := text(file, "vault_project"); s != "" {
		return s, nil
	}
	github, _ := file["github"].(map[string]any)
	if s := repoName(text(github, "repo")); s != "" {
		return s, nil
	}
	url := Git(ctx, folder, "remote", "get-url", "origin")
	return repoName(strings.ReplaceAll(strings.TrimRight(url, "/"), ":", "/")), nil
}

func repoName(s string) string {
	return strings.TrimSuffix(s[strings.LastIndexByte(s, '/')+1:], ".git")
}

// Git is what a git command prints in folder, trimmed; "" when it fails. It runs
// only where there is a repository: on a Mac without the developer tools, git
// opens a window that offers to install them.
func Git(ctx context.Context, folder string, args ...string) string {
	abs, err := filepath.Abs(folder)
	if err != nil {
		return ""
	}
	if real, err := filepath.EvalSymlinks(abs); err == nil {
		abs = real // git looks above the folder a link leads to
	}
	for !hookrt.Exists(filepath.Join(abs, ".git")) {
		up := filepath.Dir(abs)
		if up == abs {
			return ""
		}
		abs = up
	}
	cmd := exec.CommandContext(ctx, "git", append([]string{"-C", folder}, args...)...)
	cmd.WaitDelay = 100 * time.Millisecond // whatever git started may still hold the pipe
	out, err := cmd.Output()
	if err != nil {
		return ""
	}
	return pytext.Strip(string(out))
}

// parts is a project's name as folders under projects/. One that climbs, or
// that Windows would read as a path, is refused.
func parts(slug string) ([]string, error) {
	var out []string
	for _, s := range strings.Split(slug, "/") {
		switch {
		case s == "" || s == ".":
		case s == ".." || strings.ContainsAny(s, "\\\x00"):
			return nil, errors.New("a project's name cannot leave the projects folder")
		default:
			out = append(out, s)
		}
	}
	if len(out) == 0 {
		return nil, errors.New("a project's name cannot be blank")
	}
	return out, nil
}

// projectFolder is where the vault keeps the project, and the root that place is
// under: `projects/` beside the memory root when that sits inside an Obsidian
// vault, or in it, then the two layouts before that. A project the vault does
// not hold yet goes in the newest one there is.
func projectFolder(memoryRoot string, slug []string) (root, dir string) {
	type place struct{ root, dir string }
	var places []place
	if d := hookrt.Under(memoryRoot, "projects"); isDirExact(d) {
		places = append(places, place{memoryRoot, d})
	}
	above := hookrt.ParentOf(memoryRoot)
	if !hookrt.IsDir(hookrt.Under(memoryRoot, ".obsidian")) && hookrt.IsDir(hookrt.Under(above, ".obsidian")) {
		if d := hookrt.Under(above, "projects"); isDirExact(d) {
			places = append(places, place{above, d})
		}
	}
	first := place{memoryRoot, hookrt.Under(memoryRoot, "desk", "projects")}
	if len(places) > 0 {
		first = places[0]
	}
	places = append(places, place{memoryRoot, hookrt.Under(memoryRoot, "desk", "projects")},
		place{memoryRoot, hookrt.Under(memoryRoot, "personal-projects")})
	for _, p := range places {
		if d := hookrt.Under(p.dir, slug...); hookrt.Exists(d) {
			return p.root, d
		}
	}
	return first.root, hookrt.Under(first.dir, slug...)
}

// isDirExact is true for a folder spelled exactly so: on a disk that ignores
// case, `Projects` beside a vault is the operator's own.
func isDirExact(dir string) bool {
	if !hookrt.IsDir(dir) {
		return false
	}
	names, err := os.ReadDir(hookrt.ParentOf(dir))
	return err == nil && slices.ContainsFunc(names, func(e os.DirEntry) bool { return e.Name() == filepath.Base(dir) })
}

// deviceRoot is where the device-local storage keeps its files.
func deviceRoot(env hookrt.Env) string {
	if v := env.Get("AGENTM_DEVICE_LOCAL_ROOT"); v != "" {
		return hookrt.CleanPath(env, v)
	}
	return hookrt.CleanPath(env, "~/.agentm/memory")
}

// settings is the kernel config, as far as it says where plans are.
type settings map[string]any

// readSettings is an empty one when there is no config file, and an error when
// there is one that cannot be read: it may be what names the vault.
func readSettings(env hookrt.Env) (settings, error) {
	path := hookrt.ConfigPath(env)
	if path == "" || !hookrt.Exists(path) {
		return settings{}, nil
	}
	if s, _ := object(path); s != nil {
		return s, nil
	}
	return nil, ErrStorage
}

var errLiveVault = errors.New("the live vault, in a dev session")

// memoryRoot is the memory root when the vault is the storage in use, and ""
// when the device's own folder is.
func (s settings) memoryRoot(env hookrt.Env) (string, error) {
	exported := pytext.Strip(env.Get("MEMORY_ROOT")) != "" || pytext.Strip(env.Get("MEMORY_VAULT_PATH")) != ""
	// An export also picks the vault as the storage, and there a blank one hides
	// the older name, in Python and so here.
	picks := env.Get("MEMORY_ROOT")
	if picks == "" {
		picks = env.Get("MEMORY_VAULT_PATH")
	}

	backend, set := s["storage.backend"]
	name, _ := backend.(string)
	name = pytext.Strip(name)
	// A config from before storage.backend names a vault and no storage.
	old := text(s, "plugins.obsidian-vault.vault_path") == "" && text(s, "vault_path") != ""
	switch {
	case !exported && old && (backend == nil || backend == "") && hookrt.IsDir(hookrt.CleanPath(env, text(s, "vault_path"))):
		name = "vault"
	case set && name == "":
		return "", ErrStorage
	case !set && pytext.Strip(picks) != "":
		name = "vault"
	case !set:
		name = "device-local"
	}

	root := hookrt.MemoryRoot(env)
	vault := root // what must be there: an exported memory root, or the config's vault
	if !exported {
		if vault = text(s, "plugins.obsidian-vault.vault_path"); vault == "" {
			vault = text(s, "vault_path")
		}
	}
	there := vault != "" && hookrt.IsDir(hookrt.CleanPath(env, vault))
	// Asked first, whatever the storage in use, as Python asks it.
	if there && config.LiveVault(hookrt.CleanPath(env, vault)) {
		return "", errLiveVault
	}
	switch {
	case name == "device-local":
		return "", nil
	case name != "vault" || !there || root == "":
		return "", ErrStorage
	}
	return hookrt.CleanPath(env, root), nil
}

// mode is "local" when the repository or the device keeps plans out of the
// vault; the repository's word comes first. One that is not UTF-8 (Windows
// PowerShell writes UTF-16) may say "local", and is an error.
func (s settings) mode(harness string) (string, error) {
	marker, err := hookrt.ReadText(hookrt.Under(harness, ".project-mode"))
	if errors.Is(err, pytext.ErrNotUTF8) {
		return "", err
	}
	if m := pytext.Lower(pytext.Strip(marker)); m != "" {
		return m, nil
	}
	return pytext.Lower(text(s, "state_mode")), nil
}

// object is the JSON object in a file, nil when there is none.
func object(path string) (map[string]any, error) {
	raw, err := hookrt.ReadText(path)
	if err != nil {
		return nil, err
	}
	var m map[string]any
	if err := json.Unmarshal([]byte(raw), &m); err != nil {
		return nil, err
	}
	return m, nil
}

// text is a string field, trimmed; "" when absent or not a string.
func text(m map[string]any, key string) string {
	s, _ := m[key].(string)
	return pytext.Strip(s)
}
