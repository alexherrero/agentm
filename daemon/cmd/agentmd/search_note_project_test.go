package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/index"
)

// A scheduled job's search names the project of the note it is for, and is
// shown no other project's notes that a recall rule keeps apart, whatever
// folder the job runs in (agentm-vault § Projects and tasks, 2026-12-22).
func TestSearchForANoteLeavesOutKeptApartProjects(t *testing.T) {
	vault := t.TempDir()
	put := func(rel, body string) {
		t.Helper()
		p := filepath.Join(vault, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	put("projects/clean/project.yaml", "slug: clean\nrecall_excludes:\n  - port\n")
	put("projects/port/project.yaml", "slug: port\n")
	// The folder rule lets a session in this vault read the project's notes, so
	// a job run from here would be shown them if its folder decided.
	put("projects/sealed/project.yaml", "slug: sealed\nrecall_cwd_match:\n  - "+filepath.Base(vault)+"\n")
	kernel := filepath.Join(t.TempDir(), "agentm-config.json")
	if err := os.WriteFile(kernel, []byte(`{"plugins.obsidian-vault.memory_root": "agent"}`), 0o644); err != nil {
		t.Fatal(err)
	}
	idxPath := filepath.Join(t.TempDir(), "index.db")
	x, err := index.Open(idxPath, vault, "agent", false)
	if err != nil {
		t.Fatal(err)
	}
	const body = "created: 2026-12-10\n---\n\nThe zoning simulation floods the valley.\n"
	putNote(t, x, vault, "projects/port/research/zoning.md", "---\nkind: reference\n"+body)
	putNote(t, x, vault, "agent/memory/semantic/port-card.md", "---\ntype: reference\nproject: port\n"+body)
	putNote(t, x, vault, "projects/sealed/docs/zoning.md", "---\nkind: reference\n"+body)
	putNote(t, x, vault, "agent/memory/semantic/shared.md", "---\ntype: reference\n"+body)
	// A page that lists other notes carries no one project's label.
	putNote(t, x, vault, "projects/moc-zoning.md", "---\nkind: moc\n"+body)
	putNote(t, x, vault, "agent/memory/entities/repos/zoning.md", "---\nkind: entity-profile\n"+body)
	x.Close()

	search := func(extra ...string) ([]string, error) {
		args := append([]string{"-config", kernel, "-vault", vault, "-index", idxPath, "-json",
			"-k", "9", "-surface", "measure", "-cwd", vault}, extra...)
		var failed error
		out := captureStdout(t, func() error {
			failed = cmdSearch(append(args, "zoning", "simulation"))
			return nil
		})
		if failed != nil {
			return nil, failed
		}
		var got index.SearchOutcome
		if err := json.Unmarshal([]byte(out), &got); err != nil {
			t.Fatalf("not a JSON answer: %v\n%s", err, out)
		}
		var paths []string
		for _, r := range got.Results {
			paths = append(paths, r.Path)
		}
		sort.Strings(paths)
		return paths, nil
	}
	const shared, portCard = "agent/memory/semantic/shared.md", "agent/memory/semantic/port-card.md"
	const portNote, sealedNote = "projects/port/research/zoning.md", "projects/sealed/docs/zoning.md"
	for _, c := range []struct {
		why  string
		args []string
		want []string
	}{
		{"no flag: the folder decides", nil, []string{
			"agent/memory/entities/repos/zoning.md", portCard, shared, "projects/moc-zoning.md", portNote, sealedNote}},
		{"a note with no project", []string{"-note-project="}, []string{shared}},
		{"a page left out gives up its place", []string{"-note-project=", "-k", "1"}, []string{shared}},
		{"no more than asked for", []string{"-note-project", "port", "-k", "2"}, []string{shared, portNote}},
		{"the project that excludes", []string{"-note-project", "clean"}, []string{shared}},
		{"the excluded project", []string{"-note-project", "port"}, []string{portCard, shared, portNote}},
		{"the sealed project", []string{"-note-project", "sealed"}, []string{shared, sealedNote}},
	} {
		got, err := search(c.args...)
		if err != nil || !reflect.DeepEqual(got, c.want) {
			t.Errorf("%s: got %v (%v), want %v", c.why, got, err, c.want)
		}
	}

	put("projects/clean/project.yaml", "slug: clean\nrecall_excludes: port\n")
	if got, err := search("-note-project", "other"); err == nil || !strings.Contains(err.Error(), "cannot be read") {
		t.Errorf("a rule that can't be read answered %v (%v)", got, err)
	}
}

// The commands the runner calls stop, and say which rule, before a model is
// asked anything: a card judged without the rule could be shown any note.
func TestAJobStopsWhenARuleCannotBeRead(t *testing.T) {
	buildNightStub(t)
	t.Setenv("AGENTMD_STUB_ANSWER", `{"title": "Rewritten", "slug": "rewritten", "type": "reference", `+
		`"summary": "Rewritten.", "tags": ["a", "b"], "confidence": 0.95, "importance_proposed": 7, "body": "New."}`)
	t.Setenv("AGENTMD_STUB_VERDICT", `{"grounded": true}`)
	t.Setenv("AGENTM_STATE_DIR", t.TempDir())
	t.Setenv("AGENTM_STORAGE_RULES", "")
	os.Unsetenv("AGENTM_STORAGE_RULES")
	vault := t.TempDir()
	writeRules(t, vault, "reference")
	project := filepath.Join(vault, "projects", "clean")
	if err := os.MkdirAll(project, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(project, "project.yaml"), []byte("slug: clean\nrecall_excludes: port\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	kernel := filepath.Join(t.TempDir(), "agentm-config.json")
	if err := os.WriteFile(kernel, []byte(`{"plugins.obsidian-vault.memory_root": "agent", `+
		`"daemon.embedder_url": "http://127.0.0.1:1"}`), 0o644); err != nil {
		t.Fatal(err)
	}
	idxPath := filepath.Join(t.TempDir(), "index.db")
	x, err := index.Open(idxPath, vault, "agent", false)
	if err != nil {
		t.Fatal(err)
	}
	const rel, card = "agent/memory/semantic/a-card.md", "---\ntitle: A card\ntype: reference\n---\n\nThe card.\n"
	putNote(t, x, vault, rel, card)
	x.Close()
	common := []string{"-config", kernel, "-vault", vault, "-index", idxPath, "-yes"}
	for name, run := range map[string]func([]string) error{"enrich": cmdEnrich, "restated": cmdRestated} {
		var failed error
		captureStdout(t, func() error {
			failed = run(common)
			return nil
		})
		if failed == nil || !strings.Contains(failed.Error(), "clean") || !strings.Contains(failed.Error(), "cannot be read") {
			t.Errorf("%s did not stop on the rule: %v", name, failed)
		}
	}
	if raw, err := os.ReadFile(filepath.Join(vault, filepath.FromSlash(rel))); err != nil || string(raw) != card {
		t.Errorf("the card was changed (%v):\n%s", err, raw)
	}
}
