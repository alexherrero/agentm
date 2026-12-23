// Package settings reads and changes this machine's settings file,
// `.agentm-config.json`, as scripts/agentm_config.py does: a change leaves every
// other setting as it was, in its place. The daemon's own reader is
// internal/config. scripts/test_config_parity.py holds the two programs to the
// same file.
package settings

import (
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
	"github.com/alexherrero/agentm/daemon/internal/vaultlock"
)

const (
	vaultPath     = "plugins.obsidian-vault.vault_path"
	oldVaultPath  = "vault_path"
	memoryRoot    = "plugins.obsidian-vault.memory_root"
	backend       = "storage.backend"
	stateMode     = "state_mode"
	schemaKey     = "schema_version"
	schemaVersion = 2
)

// switches are the settings that are true or false.
var switches = []string{
	"daemon.crystallize_enabled", "daemon.decay_enabled", "daemon.enrich_enabled", "daemon.idea_judge_enabled",
	"daemon.people_email_evidence_enabled", "daemon.restated_merge_enabled", "daemon.task_mover_enabled",
}

// Settable is every setting Set takes.
func Settable() []string {
	return append([]string{backend, stateMode, "memory_root"}, switches...)
}

// Refusal is a change that was not made because of what was asked for.
type Refusal string

func (r Refusal) Error() string { return string(r) }

func refuse(format string, args ...any) error { return Refusal(fmt.Sprintf(format, args...)) }

// File is the settings file of one install.
type File struct{ Path string }

// In is the settings file under prefix, or under the environment's install
// prefix when prefix is "".
func In(env hookrt.Env, prefix string) File {
	if prefix == "" {
		return File{hookrt.ConfigPath(env)}
	}
	return File{filepath.Join(hookrt.CleanPath(env, prefix), ".agentm-config.json")}
}

// Get is one setting as the Python prints it, and false when it is not set.
func (f File) Get(field string) (string, bool) {
	held, err := f.read()
	if err != nil {
		return "", false
	}
	v := held.Values[field]
	switch field {
	case "vault_path":
		if v = held.Values[vaultPath]; empty(v) {
			v = held.Values[oldVaultPath]
		}
	case "memory_root":
		v = held.Values[memoryRoot]
	}
	return shown(v), v != nil
}

// Set changes one setting. It returns the setting's full name and what it now
// holds, and the file written: "" when it held that already.
func (f File) Set(field, value string) (name, now, written string, err error) {
	name = field
	var v any
	switch trimmed := pytext.Strip(value); {
	case slices.Contains(switches, field):
		on := strings.ToLower(trimmed)
		if on != "true" && on != "false" {
			return "", "", "", refuse("%s is true or false, not %q", field, value)
		}
		v = on == "true"
	case field == backend:
		if trimmed == "" {
			return "", "", "", refuse("%s needs the name of a storage backend", field)
		}
		v = trimmed
	case field == stateMode:
		switch value {
		case "vault": // the old name
			v = "backend"
		case "local", "backend":
			v = value
		default:
			return "", "", "", refuse("%s is local or backend, not %q", field, value)
		}
	case field == "memory_root" || field == memoryRoot:
		name = memoryRoot
		rel := strings.Trim(strings.ReplaceAll(trimmed, `\`, "/"), "/")
		if rel == "" {
			return "", "", "", refuse("memory_root is a folder inside the vault; --unset memory_root makes it the vault itself")
		}
		if strings.HasPrefix(trimmed, "/") || strings.Contains(rel, ":") || slices.Contains(strings.Split(rel, "/"), "..") {
			return "", "", "", refuse("memory_root is a folder inside the vault, written from the vault's top, not %q", trimmed)
		}
		v = rel
	default:
		return "", "", "", refuse("--set does not take %q. It takes %s. --vault-path sets the vault's folder, and scripts/agentm_config.py some others",
			field, strings.Join(Settable(), ", "))
	}
	written, err = f.change(map[string]any{name: v}, name)
	return name, shown(v), written, err
}

// SetVault makes folder, which must be there, the vault, and the vault the
// place projects' records are kept.
func (f File) SetVault(env hookrt.Env, folder string) (name, now, written string, err error) {
	if pytext.Strip(folder) == "" {
		return "", "", "", refuse("--vault-path needs a folder")
	}
	path := hookrt.CleanPath(env, folder)
	if !filepath.IsAbs(path) && filepath.VolumeName(path) == "" && !strings.HasPrefix(path, string(filepath.Separator)) {
		here, err := os.Getwd()
		if err != nil {
			return "", "", "", err
		}
		path = here + string(filepath.Separator) + path // not cleaned: a `..` may follow a link
	}
	real, err := vaultlock.RealPath(path)
	if err != nil || !hookrt.IsDir(real) {
		return "", "", "", refuse("%s is not a folder that is there", path)
	}
	written, err = f.change(map[string]any{vaultPath: real, backend: "vault"}, vaultPath, backend)
	return vaultPath, real, written, err
}

// SetRelease records the installed release, which other tools read here. The two
// records task 211 retired go: nothing is found through a clone any more.
func (f File) SetRelease(version string) error {
	held, err := f.read()
	if errors.Is(err, errBroken) {
		return f.broken()
	}
	if err != nil {
		return err
	}
	if len(held.Keys) == 0 {
		held.Set("mode", "release")
	}
	held.Set("harness_version", "v"+version)
	held.Delete("source_clones")    // clone-path-ok: drops a retired record
	held.Delete("installer_source") // clone-path-ok: and another
	_, err = f.write(held)
	return err
}

// Unset clears one setting, and is false when it was not set.
func (f File) Unset(field string) (bool, error) {
	held, err := f.read()
	if err != nil || len(held.Keys) == 0 {
		return false, nil // nothing in it to clear
	}
	if field == schemaKey {
		return false, refuse("%s is the file's own and stays", schemaKey)
	}
	keys := []string{field}
	switch field {
	case "vault_path":
		keys = []string{vaultPath, oldVaultPath}
	case "memory_root":
		keys = []string{memoryRoot}
	}
	was := len(held.Keys)
	for _, k := range keys {
		held.Delete(k)
	}
	if len(held.Keys) == was {
		return false, nil
	}
	_, err = f.write(held)
	return err == nil, err
}

// change puts the values in, in the order of names, and writes the file unless
// it holds them all already.
func (f File) change(values map[string]any, names ...string) (written string, err error) {
	held, err := f.read()
	if errors.Is(err, errBroken) {
		return "", f.broken()
	}
	if err != nil {
		return "", err
	}
	if !slices.ContainsFunc(names, func(k string) bool { return held.Values[k] != values[k] }) {
		return "", nil
	}
	for _, k := range names {
		held.Set(k, values[k])
	}
	return f.write(held)
}

// Vaults is every folder the file names as the vault, by today's key and the old one.
func (f File) Vaults() (named []string) {
	held, err := f.read()
	if err != nil {
		return nil
	}
	for _, k := range []string{vaultPath, oldVaultPath} {
		if v, ok := held.Values[k].(string); ok && v != "" {
			named = append(named, v)
		}
	}
	return named
}

// Check says why the file cannot be read, where Get finds nothing in it.
func (f File) Check() error {
	_, err := f.read()
	if errors.Is(err, errBroken) {
		return f.broken()
	}
	return err
}

var errBroken = errors.New("not a JSON object")

func (f File) broken() error {
	return refuse("%s is not a JSON object. Fix it by hand first: writing it now would lose what it holds", f.Path)
}

// read is what the file holds: nothing when it is not there or is blank.
func (f File) read() (*pytext.Object, error) {
	data, err := hookrt.ReadSmall(f.Path)
	if errors.Is(err, fs.ErrNotExist) || err == nil && strings.Trim(string(data), " \t\r\n") == "" {
		return &pytext.Object{}, nil
	}
	if errors.Is(err, hookrt.ErrNotSmall) {
		return nil, errBroken
	}
	if err != nil {
		return nil, err
	}
	v, err := pytext.LoadsInOrder(data)
	held, ok := v.(*pytext.Object)
	if err != nil || !ok {
		return nil, errBroken
	}
	return held, nil
}

// write puts the file in place whole, for its owner's eyes only: it can hold a
// mail password. Through a link, so a file kept elsewhere stays there.
func (f File) write(held *pytext.Object) (string, error) {
	path := f.Path
	if info, err := os.Lstat(path); err == nil && info.Mode()&fs.ModeSymlink != 0 {
		if path, err = vaultlock.RealPath(path); err != nil {
			return "", refuse("%s is a link to a file that is not there", f.Path)
		}
	}
	held.Set(schemaKey, schemaVersion)
	return path, hookrt.ReplacePrivateFile(path, pytext.Dumps(held, 2)+"\n")
}

// empty is what Python's `or` passes over.
func empty(v any) bool {
	switch t := v.(type) {
	case nil:
		return true
	case string:
		return t == ""
	case bool:
		return !t
	case float64:
		return t == 0
	case json.Number:
		return t == "0"
	case []any:
		return len(t) == 0
	case *pytext.Object:
		return len(t.Keys) == 0
	}
	return false
}

func shown(v any) string {
	switch t := v.(type) {
	case nil:
		return ""
	case string:
		return t
	case bool:
		if t {
			return "True"
		}
		return "False"
	}
	return pytext.Dumps(v, 0)
}
