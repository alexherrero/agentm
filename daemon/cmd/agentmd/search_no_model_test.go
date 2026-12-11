package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/index"
)

// A fresh install has no embedding model: the installer fetches none. The
// prompt hook still asks for `-mode hybrid` on every prompt, and that search
// has to answer from its lexical arm and say so. It used to exit with "an
// embedder URL was given but no model was named", because the search pointed
// itself at the resident daemon's embedder by default and then found no model
// to speak to it with. Nobody had given a URL (GH #1034).

// emptyHome points the model directory (~/.local/share/agentm/models) at a
// home with nothing in it, the state of a machine straight after an install,
// and lifts the test suite's own off switch so the resolution under test runs.
func emptyHome(t *testing.T) string {
	t.Helper()
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("USERPROFILE", home)
	t.Setenv("AGENTM_NO_EMBEDDER", "")
	return home
}

func TestHybridSearchAnswersFromTheLexicalArmWhenNoModelIsInstalled(t *testing.T) {
	emptyHome(t)
	t.Setenv("AGENTM_STATE_DIR", t.TempDir())
	// Setenv first, so the test restores whatever the caller had pinned.
	t.Setenv("AGENTM_STORAGE_RULES", "")
	os.Unsetenv("AGENTM_STORAGE_RULES")
	vault := t.TempDir()
	writeRules(t, vault, "reference")
	kernel := filepath.Join(t.TempDir(), "agentm-config.json")
	if err := os.WriteFile(kernel,
		[]byte(`{"plugins.obsidian-vault.memory_root": "agent"}`), 0o644); err != nil {
		t.Fatal(err)
	}
	const card = "agent/memory/semantic/staging-database.md"
	idxPath := filepath.Join(t.TempDir(), "index.db")
	x, err := index.Open(idxPath, vault, "agent", false)
	if err != nil {
		t.Fatal(err)
	}
	putNote(t, x, vault, card,
		"---\ntype: reference\ncreated: 2026-12-10\n---\n\nThe staging database is called heron-7.\n")
	x.Close()

	// The prompt hook's own call: hybrid, the question passed through, JSON out.
	out := captureStdout(t, func() error {
		if err := cmdSearch([]string{"-config", kernel, "-vault", vault, "-index", idxPath,
			"-json", "-k", "5", "-mode", "hybrid", "-surface", "measure", "-cwd", vault,
			"-question", "What is the staging database called?", "staging", "database"}); err != nil {
			t.Errorf("the prompt hook's search stopped with: %v", err)
		}
		return nil
	})
	if t.Failed() {
		return
	}

	var got index.SearchOutcome
	if err := json.Unmarshal([]byte(out), &got); err != nil {
		t.Fatalf("the search printed something that is not its JSON answer: %v\n%s", err, out)
	}
	if len(got.Results) != 1 || got.Results[0].Path != card {
		t.Fatalf("results = %+v, want the one card that holds both words", got.Results)
	}
	if !strings.Contains(got.Note, "no query vector was available") {
		t.Fatalf("note = %q, want the lexical-arm-alone note the prompt hook reads", got.Note)
	}
}
