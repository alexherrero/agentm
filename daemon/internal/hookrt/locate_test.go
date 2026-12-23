package hookrt

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

// The cases of scripts/test_locate_agentm.py (TestLookup), and those of the
// Python hooks' own config lookup, held against the Go one.

func mapEnv(m map[string]string) Env {
	return Env{Getenv: func(k string) string { return m[k] }}
}

func tree(t *testing.T, root string) string {
	t.Helper()
	if err := os.MkdirAll(filepath.Join(root, "scripts"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "scripts", "harness_memory.py"), nil, 0o644); err != nil {
		t.Fatal(err)
	}
	return root
}

type scratch struct {
	t     *testing.T
	home  string
	share string
}

func newScratch(t *testing.T) *scratch {
	// A space in the path, on purpose, as the Python cases have. Not at the end
	// of a name: Windows drops it there.
	base := filepath.Join(t.TempDir(), "agentm locate")
	home := filepath.Join(base, "home")
	if err := os.MkdirAll(home, 0o755); err != nil {
		t.Fatal(err)
	}
	return &scratch{t: t, home: home, share: filepath.Join(home, ".local", "share", "agentm")}
}

func (s *scratch) current() string {
	rel := tree(s.t, filepath.Join(s.share, "releases", "9.9.9"))
	link := filepath.Join(s.share, "current")
	if err := os.Symlink(rel, link); err != nil {
		s.t.Skipf("symlinks unavailable: %v", err)
	}
	return link
}

func (s *scratch) config(data map[string]any, prefix string) {
	if prefix == "" {
		prefix = filepath.Join(s.home, ".claude")
	}
	if err := os.MkdirAll(prefix, 0o755); err != nil {
		s.t.Fatal(err)
	}
	b, _ := json.Marshal(data)
	if err := os.WriteFile(filepath.Join(prefix, ".agentm-config.json"), b, 0o644); err != nil {
		s.t.Fatal(err)
	}
}

func (s *scratch) env(extra map[string]string) Env {
	m := map[string]string{"HOME": s.home}
	for k, v := range extra {
		m[k] = v
	}
	return mapEnv(m)
}

func TestLocate(t *testing.T) {
	type want struct {
		path string // "" = not found
		bad  bool   // an AgentmHomeError
	}
	cases := []struct {
		name  string
		setup func(s *scratch) (map[string]string, want)
	}{
		{"agentm_home_wins_over_everything", func(s *scratch) (map[string]string, want) {
			dev := tree(s.t, filepath.Join(s.home, "dev"))
			s.current()
			s.config(map[string]any{"source_clones": map[string]any{"agentm": tree(s.t, filepath.Join(s.home, "clone"))}}, "")
			return map[string]string{"AGENTM_HOME": dev}, want{path: dev}
		}},
		{"trailing_slash_is_dropped", func(s *scratch) (map[string]string, want) {
			dev := tree(s.t, filepath.Join(s.home, "dev"))
			return map[string]string{"AGENTM_HOME": dev + "/"}, want{path: dev}
		}},
		{"missing_agentm_home_is_an_error_not_a_fall_through", func(s *scratch) (map[string]string, want) {
			s.current()
			s.config(map[string]any{"source_clones": map[string]any{"agentm": tree(s.t, filepath.Join(s.home, "clone"))}}, "")
			return map[string]string{"AGENTM_HOME": filepath.Join(s.home, "gone")}, want{bad: true}
		}},
		{"agentm_home_that_is_not_an_agentm_tree_is_an_error", func(s *scratch) (map[string]string, want) {
			_ = os.Mkdir(filepath.Join(s.home, "empty"), 0o755)
			s.current()
			return map[string]string{"AGENTM_HOME": filepath.Join(s.home, "empty")}, want{bad: true}
		}},
		{"empty_agentm_home_counts_as_unset", func(s *scratch) (map[string]string, want) {
			return map[string]string{"AGENTM_HOME": ""}, want{path: s.current()}
		}},
		{"current_wins_over_the_recorded_clone_and_is_not_resolved", func(s *scratch) (map[string]string, want) {
			link := s.current()
			s.config(map[string]any{"source_clones": map[string]any{"agentm": tree(s.t, filepath.Join(s.home, "clone"))}}, "")
			return nil, want{path: link}
		}},
		{"dangling_current_does_not_fall_to_a_recorded_clone", func(s *scratch) (map[string]string, want) {
			s.current()
			_ = os.RemoveAll(filepath.Join(s.share, "releases"))
			s.config(map[string]any{"source_clones": map[string]any{"agentm": tree(s.t, filepath.Join(s.home, "clone"))}}, "")
			return nil, want{}
		}},
		{"a_recorded_clone_is_not_used_under_any_prefix", func(s *scratch) (map[string]string, want) {
			prefix := filepath.Join(s.home, "prefix")
			s.config(map[string]any{"source_clones": map[string]any{"agentm": tree(s.t, filepath.Join(s.home, "clone"))}}, prefix)
			return map[string]string{"AGENTM_INSTALL_PREFIX": prefix}, want{}
		}},
		{"a_recorded_installer_source_is_not_used", func(s *scratch) (map[string]string, want) {
			src := tree(s.t, filepath.Join(s.home, "src"))
			s.config(map[string]any{"source_clones": map[string]any{}, "installer_source": filepath.Join(src, "install.sh")}, "")
			return nil, want{}
		}},
		{"recorded_clone_that_is_gone_is_not_found", func(s *scratch) (map[string]string, want) {
			s.config(map[string]any{"source_clones": map[string]any{"agentm": filepath.Join(s.home, "gone")}}, "")
			return nil, want{}
		}},
		{"nothing_installed_is_silent", func(s *scratch) (map[string]string, want) {
			return nil, want{}
		}},
		{"malformed_config_is_not_found", func(s *scratch) (map[string]string, want) {
			_ = os.MkdirAll(filepath.Join(s.home, ".claude"), 0o755)
			_ = os.WriteFile(filepath.Join(s.home, ".claude", ".agentm-config.json"), []byte("{not json"), 0o644)
			return nil, want{}
		}},
		{"a_default_clone_path_is_not_guessed", func(s *scratch) (map[string]string, want) {
			tree(s.t, filepath.Join(s.home, "Antigravity", "agentm"))
			return nil, want{}
		}},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			s := newScratch(t)
			extra, w := c.setup(s)
			got, err := Locate(s.env(extra))
			var bad *AgentmHomeError
			if w.bad {
				if !errors.As(err, &bad) || got != "" {
					t.Fatalf("Locate = %q, %v; want an AgentmHomeError", got, err)
				}
				if !strings.Contains(err.Error(), "AGENTM_HOME") {
					t.Fatalf("error does not name AGENTM_HOME: %v", err)
				}
				return
			}
			if err != nil || got != w.path {
				t.Fatalf("Locate = %q, %v; want %q", got, err, w.path)
			}
		})
	}
}

func TestMemoryRoot(t *testing.T) {
	sep := string(filepath.Separator)
	cases := []struct {
		name string
		env  map[string]string
		cfg  map[string]any // nil = no config file
		raw  string         // a config file's text, when not JSON
		want string
	}{
		// the config key's own cases
		{name: "plugin_namespaced_key_resolves", cfg: map[string]any{"plugins.obsidian-vault.vault_path": "/tmp/example-vault"}, want: "/tmp/example-vault"},
		{name: "legacy_flat_key_still_resolves", cfg: map[string]any{"vault_path": "/tmp/legacy-vault"}, want: "/tmp/legacy-vault"},
		{name: "plugin_key_wins_over_legacy_when_both_present", cfg: map[string]any{
			"plugins.obsidian-vault.vault_path": "/tmp/plugin-vault", "vault_path": "/tmp/legacy-vault"}, want: "/tmp/plugin-vault"},
		// the rest of `_resolve_vault_path`
		{name: "memory_root_env_wins", env: map[string]string{"MEMORY_ROOT": "/m", "MEMORY_VAULT_PATH": "/a"},
			cfg: map[string]any{"vault_path": "/v"}, want: "/m"},
		{name: "deprecated_alias_next", env: map[string]string{"MEMORY_VAULT_PATH": "/a"}, cfg: map[string]any{"vault_path": "/v"}, want: "/a"},
		{name: "memory_root_is_joined", cfg: map[string]any{"plugins.obsidian-vault.vault_path": "/v",
			"plugins.obsidian-vault.memory_root": " agent/sub "}, want: "/v" + sep + "agent" + sep + "sub"},
		{name: "backslashes_and_empty_parts", cfg: map[string]any{"plugins.obsidian-vault.vault_path": "/v",
			"plugins.obsidian-vault.memory_root": `agent\\x//`}, want: "/v" + sep + "agent" + sep + "x"},
		{name: "a_dot_part_is_kept_not_cleaned", cfg: map[string]any{"plugins.obsidian-vault.vault_path": "/v/",
			"plugins.obsidian-vault.memory_root": "./agent"}, want: "/v/." + sep + "agent"},
		{name: "absolute_memory_root_is_ignored", cfg: map[string]any{"plugins.obsidian-vault.vault_path": "/v",
			"plugins.obsidian-vault.memory_root": "/etc"}, want: "/v"},
		{name: "drive_memory_root_is_ignored", cfg: map[string]any{"plugins.obsidian-vault.vault_path": "/v",
			"plugins.obsidian-vault.memory_root": "C:agent"}, want: "/v"},
		{name: "dotdot_memory_root_is_ignored", cfg: map[string]any{"plugins.obsidian-vault.vault_path": "/v",
			"plugins.obsidian-vault.memory_root": "agent/../x"}, want: "/v"},
		{name: "memory_root_without_vault_is_nothing", cfg: map[string]any{"plugins.obsidian-vault.memory_root": "agent"}, want: ""},
		{name: "no_config_is_nothing", want: ""},
		{name: "malformed_config_is_nothing", raw: "{not json", want: ""},
		{name: "a_config_that_is_not_an_object_is_nothing", raw: "[1, 2]", want: ""},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			s := newScratch(t)
			prefix := filepath.Join(s.home, "prefix")
			if c.cfg != nil {
				s.config(c.cfg, prefix)
			} else if c.raw != "" {
				_ = os.MkdirAll(prefix, 0o755)
				_ = os.WriteFile(filepath.Join(prefix, ".agentm-config.json"), []byte(c.raw), 0o644)
			}
			env := map[string]string{"AGENTM_INSTALL_PREFIX": prefix}
			for k, v := range c.env {
				env[k] = v
			}
			if got := MemoryRoot(s.env(env)); got != c.want {
				t.Fatalf("MemoryRoot = %q, want %q", got, c.want)
			}
		})
	}
}

// harness_memory.vault_path() over the same layouts
// (scripts/test_memory_root_config.py): the vault, never the memory root.
func TestVaultRoot(t *testing.T) {
	const vaultKey, rootKey = "plugins.obsidian-vault.vault_path", "plugins.obsidian-vault.memory_root"
	for name, c := range map[string]struct {
		export, alias string // under the scratch folder
		cfg           map[string]any
		want          string
	}{
		"the_configured_vault":                     {cfg: map[string]any{vaultKey: "V", rootKey: "agent"}, want: "V"},
		"the_old_key":                              {cfg: map[string]any{"vault_path": "V"}, want: "V"},
		"an_export_loses_the_configured_end":       {export: "V/agent", cfg: map[string]any{vaultKey: "other", rootKey: "agent"}, want: "V"},
		"and_one_of_two_parts":                     {export: "V/agent/sub", cfg: map[string]any{rootKey: "agent/sub"}, want: "V"},
		"a_trailing_slash_does_not_matter":         {export: "V/agent/", cfg: map[string]any{rootKey: "/agent/"[1:]}, want: "V"},
		"the_old_name_of_the_export":               {alias: "V/agent", cfg: map[string]any{rootKey: "agent"}, want: "V"},
		"an_export_without_that_end_is_both":       {export: "V", cfg: map[string]any{vaultKey: "other", rootKey: "agent"}, want: "V"},
		"and_only_a_whole_name_counts":             {export: "V/my-agent", cfg: map[string]any{rootKey: "agent"}, want: "V/my-agent"},
		"an_export_that_is_not_there_is_no_vault":  {export: "gone", cfg: map[string]any{vaultKey: "V"}, want: ""},
		"a_configured_vault_that_is_not_there_too": {cfg: map[string]any{vaultKey: "gone"}, want: ""},
		"nothing_configured":                       {want: ""},
	} {
		t.Run(name, func(t *testing.T) {
			s := newScratch(t)
			for _, d := range []string{"V/agent/sub", "V/my-agent", "other"} {
				if err := os.MkdirAll(filepath.Join(s.home, d), 0o755); err != nil {
					t.Fatal(err)
				}
			}
			at := func(rel string) string {
				if rel == "" {
					return ""
				}
				return s.home + string(filepath.Separator) + filepath.FromSlash(rel)
			}
			if c.cfg != nil {
				for _, k := range []string{vaultKey, "vault_path"} {
					if v, ok := c.cfg[k].(string); ok {
						c.cfg[k] = at(v)
					}
				}
				s.config(c.cfg, "")
			}
			env := s.env(map[string]string{"MEMORY_ROOT": at(c.export), "MEMORY_VAULT_PATH": at(c.alias)})
			if got := VaultRoot(env); got != at(c.want) {
				t.Fatalf("VaultRoot = %q, want %q", got, at(c.want))
			}
		})
	}
}

func TestAVaultAtTheTopOfTheDisk(t *testing.T) {
	top := string(filepath.Separator)
	if runtime.GOOS == "windows" {
		top = `C:\`
	}
	if got := withoutEnd(top+"agent", []string{"agent"}); got != top {
		t.Fatalf("withoutEnd = %q, want %q", got, top)
	}
	if got := withoutEnd("agent", []string{"agent"}); got != "agent" {
		t.Fatalf("a path that is only that end = %q, want it whole", got)
	}
}

// The runtime reads only the Env it is given: with no HOME or USERPROFILE
// there, the process's own home (an installed agentm, a real config) is
// never reached.
func TestAnEnvWithNoHomeNeverReachesTheProcessHome(t *testing.T) {
	s := newScratch(t)
	tree(t, filepath.Join(s.share, "current"))
	s.config(map[string]any{"plugins.obsidian-vault.vault_path": "/real/user/vault"}, "")
	t.Setenv("HOME", s.home)
	t.Setenv("USERPROFILE", s.home)
	empty := mapEnv(nil)
	if got, err := Locate(empty); err != nil || got != "" {
		t.Fatalf("Locate = %q, %v; want nothing", got, err)
	}
	if got := MemoryRoot(empty); got != "" {
		t.Fatalf("MemoryRoot = %q; want nothing", got)
	}
	if got := ConfigPath(empty); got != "" {
		t.Fatalf("ConfigPath = %q; want nothing", got)
	}
}

// On Unix a backslash is a file-name character: an AGENTM_HOME ending in one
// is the tree it names, kept as given.
func TestLocateKeepsATrailingBackslashOnUnix(t *testing.T) {
	if filepath.Separator == '\\' {
		t.Skip("a separator on Windows")
	}
	s := newScratch(t)
	dev := tree(t, filepath.Join(s.home, `dev\`))
	if got, err := Locate(s.env(map[string]string{"AGENTM_HOME": dev})); err != nil || got != dev {
		t.Fatalf("Locate = %q, %v; want %q", got, err, dev)
	}
}

func TestUserProfileStandsInForHome(t *testing.T) {
	s := newScratch(t)
	link := s.current()
	if got, _ := Locate(mapEnv(map[string]string{"USERPROFILE": s.home})); got != link {
		t.Fatalf("Locate = %q, want %q", got, link)
	}
}

// Python's expanduser reads USERPROFILE on Windows and never HOME, which a shell
// there can point elsewhere.
func TestHomeIsPythons(t *testing.T) {
	want := "/home"
	if runtime.GOOS == "windows" {
		want = "/profile"
	}
	if got := mapEnv(map[string]string{"HOME": "/home", "USERPROFILE": "/profile"}).Home(); got != want {
		t.Errorf("Home = %q, want %q", got, want)
	}
}

func TestConfigPathDefaultsToDotClaude(t *testing.T) {
	got := ConfigPath(mapEnv(map[string]string{"HOME": "/h"}))
	if want := filepath.Join("/h", ".claude", ".agentm-config.json"); got != want {
		t.Fatalf("ConfigPath = %q, want %q", got, want)
	}
}
