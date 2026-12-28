package eventwatch

import (
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"maps"
	"path/filepath"
	"slices"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// ListFile is a list's name at the top of a plugin's folder.
const ListFile = "watch.yaml"

const largestList = 256 << 10

// Refused is a list that is not used, and why.
type Refused struct {
	From string `json:"from"`
	Why  string `json:"why"`
}

// Installed is every list an install put on this machine: watch.yaml at the top of
// a Claude Code plugin the user installed for themselves and has switched on.
//
// A list can start sessions, so one is never looked for anywhere else. A
// repository can name plugins for whoever opens it; those are installed for that
// project, not for the user, and are passed over.
func Installed(env hookrt.Env, apps []string) (lists []*List, refused []Refused) {
	claude := env.Get("CLAUDE_CONFIG_DIR")
	if claude == "" {
		if env.Home() == "" {
			return nil, []Refused{{"this machine", "there is no home folder to look in"}}
		}
		claude = filepath.Join(env.Home(), ".claude")
	}
	claude = hookrt.CleanPath(env, claude)

	var settings struct {
		Enabled map[string]json.RawMessage `json:"enabledPlugins"`
	}
	var plugins struct {
		Plugins map[string][]struct{ Scope, InstallPath string }
	}
	for _, f := range []struct {
		path string
		into any
	}{
		{filepath.Join(claude, "plugins", "installed_plugins.json"), &plugins},
		{filepath.Join(claude, "settings.json"), &settings},
	} {
		raw, err := hookrt.ReadSmall(f.path)
		if errors.Is(err, fs.ErrNotExist) {
			return nil, nil
		}
		if err == nil {
			err = json.Unmarshal(raw, f.into)
		}
		if err != nil {
			return nil, []Refused{{"Claude Code's " + filepath.Base(f.path), "it can't be read, so no list is used"}}
		}
	}

	// at is where a script of an installed plugin is.
	at := func(script string) (string, bool) {
		plugin, path, _ := strings.Cut(script, "/")
		if on := string(settings.Enabled[plugin]); on == "" || on == "false" || on == "null" {
			return "", false
		}
		for _, entry := range plugins.Plugins[plugin] {
			full := filepath.Join(entry.InstallPath, filepath.FromSlash(path))
			if entry.Scope == "user" && filepath.IsAbs(full) && hookrt.Exists(full) {
				return full, true
			}
		}
		return "", false
	}

	names := map[string]bool{}
	for _, plugin := range slices.Sorted(maps.Keys(plugins.Plugins)) {
		if on := string(settings.Enabled[plugin]); on == "" || on == "false" || on == "null" {
			continue
		}
		for _, entry := range plugins.Plugins[plugin] {
			if entry.Scope != "user" || !filepath.IsAbs(entry.InstallPath) {
				continue
			}
			raw, err := hookrt.ReadSmall(filepath.Join(entry.InstallPath, ListFile))
			if errors.Is(err, fs.ErrNotExist) {
				continue
			}
			from := oneLine(plugin, 80)
			l, err := readOne(raw, err, apps)
			if err == nil && names[l.Name] {
				err = fmt.Errorf("another plugin's list is already called %q", l.Name)
			}
			for i := 0; err == nil && i < len(l.Scripts); i++ {
				full, ok := at(l.Scripts[i])
				if l.scripts = append(l.scripts, full); !ok {
					err = fmt.Errorf("it names the script %q, which isn't installed", l.Scripts[i])
				}
			}
			if err != nil {
				refused = append(refused, Refused{from, err.Error()})
				continue
			}
			names[l.Name] = true
			lists = append(lists, l)
		}
	}
	return lists, refused
}

func readOne(raw []byte, err error, apps []string) (*List, error) {
	if err != nil {
		return nil, errors.New("its file can't be read")
	}
	if len(raw) > largestList {
		return nil, errors.New("its file is too large to be a list")
	}
	return ReadList(raw, apps)
}
