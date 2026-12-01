package config

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/note"
	"github.com/alexherrero/agentm/daemon/internal/rules"
)

// The default `memory` space had no test at all, which is how it came to point
// at the one directory no background pass may read and stayed there through two
// vault moves.

// vaultWithContract writes a vault holding a filing contract whose
// model_exempt_spaces are the ones named, and returns its path.
func vaultWithContract(t *testing.T, exempt ...string) string {
	t.Helper()
	vault := t.TempDir()
	if err := os.MkdirAll(filepath.Join(vault, "standards"), 0o755); err != nil {
		t.Fatal(err)
	}
	list := ""
	for _, e := range exempt {
		list += "  - " + e + "\n"
	}
	if list == "" {
		list = "  []\n"
	}
	body := "# Storage rules\n\n```storage-rules\n" +
		"classes:\n  semantic: Facts.\n  procedural: How.\n  episodic: Traces.\n" +
		"  entities: Referents.\n  crystallized: Lessons.\n  mocs: Maps.\n" +
		"memory_types: [preference]\ndefault_type: preference\n" +
		"routing:\n  preference: memory/semantic\n" +
		"record_kinds: [brief]\ndeprecations: {}\n" +
		"model_exempt_spaces:\n" + list +
		"warrants: {}\nthresholds: {low_confidence: 0.65}\n```\n"
	if err := os.WriteFile(filepath.Join(vault, "standards", "storage-rules.md"),
		[]byte(body), 0o644); err != nil {
		t.Fatal(err)
	}
	return vault
}

// loadWith writes a kernel config holding the given keys and loads it.
func loadWith(t *testing.T, vault string, keys map[string]any) (*Config, error) {
	t.Helper()
	t.Setenv("MEMORY_ROOT", "")
	os.Unsetenv("MEMORY_ROOT")
	t.Setenv("MEMORY_VAULT_PATH", "")
	os.Unsetenv("MEMORY_VAULT_PATH")
	t.Setenv("AGENTM_STORAGE_RULES", "")
	os.Unsetenv("AGENTM_STORAGE_RULES")

	if keys == nil {
		keys = map[string]any{}
	}
	keys["plugins.obsidian-vault.vault_path"] = vault
	blob, err := json.Marshal(keys)
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(t.TempDir(), "config.json")
	if err := os.WriteFile(path, blob, 0o644); err != nil {
		t.Fatal(err)
	}
	return Load(Options{ConfigPath: path})
}

// The default memory space is not the space the contract forbids reading.
//
// Stated as the property rather than as a string comparison: "not personal"
// would pass the day somebody renames the private space, and the thing that
// matters is that capture does not write where no pass may read.
func TestTheDefaultMemorySpaceIsOneAPassMayRead(t *testing.T) {
	vault := vaultWithContract(t, "personal")
	cfg, err := loadWith(t, vault, map[string]any{
		"plugins.obsidian-vault.memory_root": "agent",
	})
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	loaded, err := cfg.Rules.Get()
	if err != nil {
		t.Fatalf("the test's own contract does not parse: %v", err)
	}
	dir := cfg.Spaces["memory"]
	if !loaded.MayReadWithModel(dir + "/a.md") {
		t.Errorf("captures default to %q, which the contract says no background "+
			"pass may read — every memory written there is invisible to "+
			"enrichment and dreaming", dir)
	}
}

// And it lands under the configured root, rather than where the vault used to
// keep it.
func TestTheDefaultSpacesFollowTheMemoryRoot(t *testing.T) {
	vault := vaultWithContract(t)
	cfg, err := loadWith(t, vault, map[string]any{
		"plugins.obsidian-vault.memory_root": "agent",
	})
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	// Exactly what this operator's own hand-written config says, which is the
	// evidence that the derivation is the right one rather than merely a
	// different literal.
	if got := cfg.Spaces["memory"]; got != "agent/memory" {
		t.Errorf("memory space = %q, want agent/memory", got)
	}
	// The projects space is the one exception to "follow the memory root":
	// since filing-v2 2b it is the vault-root `projects/`, a sibling of the
	// memory root, so the derivation names it unprefixed.
	if got := cfg.Spaces["projects"]; got != "projects" {
		t.Errorf("projects space = %q, want Projects", got)
	}
}

// A vault with no memory root keeps the spaces at its top level rather than
// growing an empty leading segment.
func TestWithNoMemoryRootTheSpacesSitAtTheTop(t *testing.T) {
	vault := vaultWithContract(t)
	cfg, err := loadWith(t, vault, nil)
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	if got := cfg.Spaces["memory"]; got != "memory" {
		t.Errorf("memory space = %q, want memory", got)
	}
}

// A config that names its own spaces still wins.
func TestAConfiguredSpaceBeatsTheDerivedDefault(t *testing.T) {
	vault := vaultWithContract(t)
	cfg, err := loadWith(t, vault, map[string]any{
		"plugins.obsidian-vault.memory_root": "agent",
		"daemon.spaces":                      map[string]any{"memory": "somewhere/else"},
	})
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	if got := cfg.Spaces["memory"]; got != "somewhere/else" {
		t.Errorf("memory space = %q; the configured value was overwritten", got)
	}
}

// A config that names spaces but not `memory` is still refused, which is the
// check the derived default had to be careful not to disarm.
func TestSpacesWithoutAMemorySpaceAreStillRefused(t *testing.T) {
	vault := vaultWithContract(t)
	_, err := loadWith(t, vault, map[string]any{
		"daemon.spaces": map[string]any{"projects": "p"},
	})
	if err == nil {
		t.Fatal("a spaces map with no memory space loaded")
	}
	if !strings.Contains(err.Error(), "memory") {
		t.Errorf("error does not name the missing space: %v", err)
	}
}

// Pointing `memory` at a model-exempt space is refused rather than accepted
// quietly. This is the shape the old default had, and the reason it went
// unnoticed for two vault moves is that it works in every visible way.
func TestAMemorySpaceNoPassMayReadIsRefused(t *testing.T) {
	vault := vaultWithContract(t, "personal")
	_, err := loadWith(t, vault, map[string]any{
		"daemon.spaces": map[string]any{"memory": "personal"},
	})
	if err == nil {
		t.Fatal("a memory space no background pass may read was accepted")
	}
	for _, want := range []string{"personal", "model_exempt_spaces", "invisible"} {
		if !strings.Contains(err.Error(), want) {
			t.Errorf("the error does not mention %q: %v", want, err)
		}
	}
}

// Case does not get a pass, in either direction. macOS treats `personal/` and
// `personal/` as one directory, so a case-sensitive check here would be a hazard
// rather than a precision.
//
// Both directions, because one is not the test it looks like: a lower-case
// contract against a mixed-case config passes whether or not the *contract* side
// is folded, and a battery run showed exactly that.
func TestTheRefusalIsCaseInsensitive(t *testing.T) {
	for _, tc := range []struct{ contract, configured string }{
		{contract: "personal", configured: "personal"},
		{contract: "personal", configured: "personal"},
		{contract: "PERSONAL", configured: "personal"},
	} {
		vault := vaultWithContract(t, tc.contract)
		if _, err := loadWith(t, vault, map[string]any{
			"daemon.spaces": map[string]any{"memory": tc.configured},
		}); err == nil {
			t.Errorf("contract %q against configured %q was accepted; they are "+
				"one directory on this filesystem", tc.contract, tc.configured)
		}
	}
}

// A memory space nested *inside* an exempt one is caught too — the exemption is
// on the top-level space, and everything under it inherits.
func TestANestedMemorySpaceInsideAnExemptOneIsRefused(t *testing.T) {
	vault := vaultWithContract(t, "personal")
	if _, err := loadWith(t, vault, map[string]any{
		"daemon.spaces": map[string]any{"memory": "personal/notes"},
	}); err == nil {
		t.Error("a memory space beneath an exempt space was accepted")
	}
}

// A contract that will not parse leaves the check silent. Guessing at
// exemptions from a file that would not load would take the whole memory down
// over a misplaced colon, which is the trade loadRules explicitly refuses.
func TestABrokenContractDoesNotBlockStartup(t *testing.T) {
	vault := t.TempDir()
	if err := os.MkdirAll(filepath.Join(vault, "standards"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(vault, "standards", "storage-rules.md"),
		[]byte("# Storage rules\n\n```storage-rules\nmemory_types: [unclosed\n```\n"),
		0o644); err != nil {
		t.Fatal(err)
	}
	cfg, err := loadWith(t, vault, map[string]any{
		"daemon.spaces": map[string]any{"memory": "personal"},
	})
	if err != nil {
		t.Fatalf("a broken contract stopped the daemon starting: %v", err)
	}
	// And the contract really is broken, so this is not passing because the
	// fixture accidentally parsed.
	if _, rerr := cfg.Rules.Get(); rerr == nil {
		t.Fatal("the fixture's contract parsed; this test proves nothing")
	}
}

// A contract that exempts nothing accepts any memory space, so the refusal is
// driven by the contract rather than by a name baked into the check.
func TestWithNoExemptSpacesAnyMemorySpaceLoads(t *testing.T) {
	vault := vaultWithContract(t)
	if _, err := loadWith(t, vault, map[string]any{
		"daemon.spaces": map[string]any{"memory": "personal"},
	}); err != nil {
		t.Errorf("a memory space no contract forbids was refused: %v", err)
	}
}

// The closed-task mover ships reporting (task 177): off unless the operator
// sets the switch, and on when they do.
func TestTheTaskMoverIsOffUntilItsSwitchIsSet(t *testing.T) {
	vault := vaultWithContract(t, "personal")
	cfg, err := loadWith(t, vault, map[string]any{"plugins.obsidian-vault.memory_root": "agent"})
	if err != nil {
		t.Fatal(err)
	}
	if cfg.TaskMoverEnabled {
		t.Error("the task mover is on with no switch set")
	}
	cfg, err = loadWith(t, vault, map[string]any{"plugins.obsidian-vault.memory_root": "agent",
		"daemon.task_mover_enabled": true})
	if err != nil {
		t.Fatal(err)
	}
	if !cfg.TaskMoverEnabled {
		t.Error("daemon.task_mover_enabled: true did not turn the mover on")
	}
}

// The restated-rules merge ships reporting (task 178, step 8): off unless the
// operator sets the switch, and on when they do.
func TestTheRestatedMergeIsOffUntilItsSwitchIsSet(t *testing.T) {
	vault := vaultWithContract(t, "personal")
	cfg, err := loadWith(t, vault, map[string]any{"plugins.obsidian-vault.memory_root": "agent"})
	if err != nil {
		t.Fatal(err)
	}
	if cfg.RestatedMergeEnabled {
		t.Error("the restated-rules merge is on with no switch set")
	}
	cfg, err = loadWith(t, vault, map[string]any{"plugins.obsidian-vault.memory_root": "agent",
		"daemon.restated_merge_enabled": true})
	if err != nil {
		t.Fatal(err)
	}
	if !cfg.RestatedMergeEnabled {
		t.Error("daemon.restated_merge_enabled: true did not turn the merge on")
	}
}

// The idea judge ships reporting (task 192): it writes nothing unless the
// operator sets the switch, and writes when they do.
func TestTheIdeaJudgeIsReportOnlyUntilItsSwitchIsSet(t *testing.T) {
	vault := vaultWithContract(t, "personal")
	cfg, err := loadWith(t, vault, map[string]any{"plugins.obsidian-vault.memory_root": "agent"})
	if err != nil {
		t.Fatal(err)
	}
	if cfg.IdeaJudgeEnabled || cfg.Switches()["daemon.idea_judge_enabled"] {
		t.Error("the idea judge writes with no switch set")
	}
	cfg, err = loadWith(t, vault, map[string]any{"plugins.obsidian-vault.memory_root": "agent",
		"daemon.idea_judge_enabled": true})
	if err != nil {
		t.Fatal(err)
	}
	if !cfg.IdeaJudgeEnabled || !cfg.Switches()["daemon.idea_judge_enabled"] {
		t.Error("daemon.idea_judge_enabled: true did not turn the judge's writes on")
	}
}

// The people email-evidence switch ships off (task 179 step 7): off unless the
// operator sets it, on when they do, and shown with the other switches on the
// status surface.
func TestThePeopleEmailEvidenceSwitchShipsOffAndIsShown(t *testing.T) {
	vault := vaultWithContract(t, "personal")
	cfg, err := loadWith(t, vault, map[string]any{"plugins.obsidian-vault.memory_root": "agent"})
	if err != nil {
		t.Fatal(err)
	}
	if on, shown := cfg.Switches()["daemon.people_email_evidence_enabled"]; on || !shown || cfg.PeopleEmailEvidenceEnabled {
		t.Errorf("the switch is on (%v) or not shown (%v) with nothing set", on, !shown)
	}
	cfg, err = loadWith(t, vault, map[string]any{"plugins.obsidian-vault.memory_root": "agent",
		"daemon.people_email_evidence_enabled": true})
	if err != nil {
		t.Fatal(err)
	}
	if !cfg.PeopleEmailEvidenceEnabled || !cfg.Switches()["daemon.people_email_evidence_enabled"] {
		t.Error("daemon.people_email_evidence_enabled: true did not turn the switch on")
	}
}

// `agentmd status` compares the running daemon's build with the clone the
// install runs from (#819). The installer writes it as a nested object.
func TestSourceCloneIsReadFromTheNestedObject(t *testing.T) {
	vault := vaultWithContract(t)
	cfg, err := loadWith(t, vault, map[string]any{
		"source_clones": map[string]any{"agentm": " /src/agentm "},
	})
	if err != nil {
		t.Fatal(err)
	}
	if cfg.SourceClone != "/src/agentm" {
		t.Errorf("SourceClone = %q, want /src/agentm", cfg.SourceClone)
	}

	cfg, err = loadWith(t, vault, map[string]any{"source_clones": map[string]any{}})
	if err != nil {
		t.Fatal(err)
	}
	if cfg.SourceClone != "" {
		t.Errorf("a release install has no clone, got %q", cfg.SourceClone)
	}
}

// The quiet-project rule is the contract's to turn off, and leaving the line out
// keeps it on, so a contract that predates the line ranks as it did. The list of
// what fades reaches the ranker on the same push.
func TestTheContractSetsTheFadeListAndTheQuietProjectRule(t *testing.T) {
	t.Cleanup(func() {
		note.SetProjectActivity(nil)
		note.SetProjectActivitySource(nil, nil)
		note.SetFadeAreas(nil)
	})
	state := t.TempDir()
	if err := os.WriteFile(filepath.Join(state, "project-activity.json"),
		[]byte(`{"activity":{"quiet-one":0.5}}`), 0o644); err != nil {
		t.Fatal(err)
	}
	const rel = "projects/quiet-one/designs/a.md"

	for _, tc := range []struct {
		name  string
		extra string
		want  float64
		fades bool
	}{
		{"no line", "", 0.5, true},
		{"switched off", "project_activity_ranks: 0, ", 1.0, true},
		{"switched on", "project_activity_ranks: 1, ", 0.5, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			vault := vaultWithContract(t)
			file := filepath.Join(vault, "standards", "storage-rules.md")
			raw, err := os.ReadFile(file)
			if err != nil {
				t.Fatal(err)
			}
			body := strings.Replace(string(raw), "thresholds: {", "thresholds: {"+tc.extra, 1)
			if err := os.WriteFile(file, []byte(body), 0o644); err != nil {
				t.Fatal(err)
			}
			c := &Config{EngineStateDir: state, Rules: rules.NewHolder(vault, time.Now())}
			c.ApplyContractToRanking()
			if got := note.ProjectActivityOf(rel); got != tc.want {
				t.Errorf("ProjectActivityOf = %v, want %v", got, tc.want)
			}
			if got := note.Fades(rel); got != tc.fades {
				t.Errorf("with no list, Fades = %v, want %v", got, tc.fades)
			}
		})
	}

	vault := vaultWithContract(t)
	file := filepath.Join(vault, "standards", "storage-rules.md")
	raw, err := os.ReadFile(file)
	if err != nil {
		t.Fatal(err)
	}
	body := strings.Replace(string(raw), "warrants: {}", "fade_areas:\n  - calendar\nwarrants: {}", 1)
	if err := os.WriteFile(file, []byte(body), 0o644); err != nil {
		t.Fatal(err)
	}
	c := &Config{EngineStateDir: state, Rules: rules.NewHolder(vault, time.Now())}
	c.ApplyContractToRanking()
	if note.Fades(rel) || !note.Fades("calendar/2026/10/30.md") {
		t.Errorf("the contract's list did not reach the ranker: %v", note.FadeAreas())
	}
}

// The runner's state directory: the named home, the machine's own home once its
// runner has moved there (task 209), else the cache root.
func TestDefaultRunnerState(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("USERPROFILE", home)
	t.Setenv("AGENTM_RUNNER_HOME", "")
	t.Setenv("XDG_CACHE_HOME", "")
	want := func(p ...string) {
		t.Helper()
		if got := DefaultRunnerState(); got != filepath.Join(p...) {
			t.Fatalf("DefaultRunnerState() = %q, want %q", got, filepath.Join(p...))
		}
	}
	want(home, ".cache", "agentm", "runner")
	t.Setenv("XDG_CACHE_HOME", filepath.Join(home, "xdg"))
	want(home, "xdg", "agentm", "runner")
	if err := os.MkdirAll(filepath.Join(home, ".agentm", "runner", "jobs"), 0o755); err != nil {
		t.Fatal(err)
	}
	want(home, "xdg", "agentm", "runner") // a job copied by hand has moved nothing
	if err := os.MkdirAll(filepath.Join(home, ".agentm", "runner", "state"), 0o755); err != nil {
		t.Fatal(err)
	}
	want(home, ".agentm", "runner", "state")
	t.Setenv("AGENTM_RUNNER_HOME", filepath.Join(home, "named"))
	want(home, "named", "state")
}
