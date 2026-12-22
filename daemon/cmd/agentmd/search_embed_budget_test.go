package main

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/index"
)

// The prompt hook has a deadline. A long prompt takes longer to embed, and a
// model busy with another session's prompt takes longer still, so the vector
// was often late and the hook, cut off, showed nothing: 60 of one scheduled
// prompt's 162 runs in December 2026. `-embed-budget-ms` gives the dense arm
// its own clock. When the vector is late the search answers from the words
// alone and says so, which is a worse search and still an answer.

const budgetCard = "agent/memory/semantic/staging-database.md"

// budgetVault is a vault with one card and no installed model, and an embedder
// off switch lifted so the search under test resolves one.
func budgetVault(t *testing.T) (kernel, vault, idxPath string) {
	t.Helper()
	emptyHome(t)
	t.Setenv("AGENTM_STATE_DIR", t.TempDir())
	t.Setenv("AGENTM_STORAGE_RULES", "")
	os.Unsetenv("AGENTM_STORAGE_RULES")
	vault = t.TempDir()
	writeRules(t, vault, "reference")
	kernel = filepath.Join(t.TempDir(), "agentm-config.json")
	if err := os.WriteFile(kernel,
		[]byte(`{"plugins.obsidian-vault.memory_root": "agent"}`), 0o644); err != nil {
		t.Fatal(err)
	}
	idxPath = filepath.Join(t.TempDir(), "index.db")
	x, err := index.Open(idxPath, vault, "agent", false)
	if err != nil {
		t.Fatal(err)
	}
	putNote(t, x, vault, budgetCard,
		"---\ntype: reference\ncreated: 2026-12-10\n---\n\nThe staging database is called heron-7.\n")
	x.Close()
	return kernel, vault, idxPath
}

// embedderThatTakes stands in for the embedding server: it answers after
// `delay` with a unit vector of the catalog model's width, or gives up when the
// caller hangs up first.
func embedderThatTakes(t *testing.T, delay time.Duration) *httptest.Server {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "/health") {
			w.WriteHeader(http.StatusOK)
			return
		}
		// Read the request first: the server only notices a caller that hung
		// up once the body is consumed, and without that a slow stand-in holds
		// the test open for its whole delay.
		io.Copy(io.Discard, r.Body)
		select {
		case <-time.After(delay):
		case <-r.Context().Done():
			return
		}
		vec := make([]float64, 768)
		vec[0] = 1
		json.NewEncoder(w).Encode([]map[string]any{{"index": 0, "embedding": [][]float64{vec}}})
	}))
	t.Cleanup(srv.Close)
	return srv
}

func budgetSearch(t *testing.T, kernel, vault, idxPath, url string, extra ...string) (index.SearchOutcome, time.Duration) {
	t.Helper()
	args := []string{"-config", kernel, "-vault", vault, "-index", idxPath,
		"-json", "-k", "5", "-mode", "hybrid", "-surface", "measure", "-cwd", vault,
		"-embedder-url", url, "-embed-model", "embeddinggemma-300M-Q8_0",
		"-question", "What is the staging database called?"}
	args = append(args, extra...)
	args = append(args, "staging", "database")
	started := time.Now()
	out := captureStdout(t, func() error {
		if err := cmdSearch(args); err != nil {
			t.Errorf("the search stopped with: %v", err)
		}
		return nil
	})
	took := time.Since(started)
	var got index.SearchOutcome
	if !t.Failed() {
		if err := json.Unmarshal([]byte(out), &got); err != nil {
			t.Fatalf("the search printed something that is not its JSON answer: %v\n%s", err, out)
		}
	}
	return got, took
}

func TestALateVectorAnswersFromTheWordsAndSaysItWasLate(t *testing.T) {
	kernel, vault, idxPath := budgetVault(t)
	srv := embedderThatTakes(t, 5*time.Second)

	got, took := budgetSearch(t, kernel, vault, idxPath, srv.URL, "-embed-budget-ms", "60")
	if t.Failed() {
		return
	}
	if len(got.Results) != 1 || got.Results[0].Path != budgetCard {
		t.Fatalf("results = %+v, want the one card that holds both words", got.Results)
	}
	if !strings.Contains(got.Note, "no query vector was available") {
		t.Errorf("note = %q, want the lexical-arm-alone note the prompt hook reads", got.Note)
	}
	if !strings.Contains(got.Note, "was not ready within 60ms") {
		t.Errorf("note = %q, want it to say the vector was late and by what budget", got.Note)
	}
	// The embedder would have taken five seconds. Generous, because CI is slow;
	// what it rules out is waiting for the vector.
	if took > 3*time.Second {
		t.Errorf("the search took %s: it waited for the vector past its 60ms budget", took)
	}
}

func TestAVectorInsideTheBudgetIsNotCalledLate(t *testing.T) {
	kernel, vault, idxPath := budgetVault(t)
	srv := embedderThatTakes(t, 0)

	got, _ := budgetSearch(t, kernel, vault, idxPath, srv.URL, "-embed-budget-ms", "5000")
	if t.Failed() {
		return
	}
	if len(got.Results) != 1 || got.Results[0].Path != budgetCard {
		t.Fatalf("results = %+v, want the one card that holds both words", got.Results)
	}
	if strings.Contains(got.Note, "was not ready within") || strings.Contains(got.Note, "no query vector was available") {
		t.Errorf("note = %q: the vector arrived in time, so the search was hybrid", got.Note)
	}
}

// An embedder that is down is not a late one. The search still answers from
// the words, and the note must not blame a deadline that was never reached.
func TestAnEmbedderThatIsDownIsNotCalledLate(t *testing.T) {
	kernel, vault, idxPath := budgetVault(t)
	srv := embedderThatTakes(t, 0)
	url := srv.URL
	srv.Close()

	got, _ := budgetSearch(t, kernel, vault, idxPath, url, "-embed-budget-ms", "5000")
	if t.Failed() {
		return
	}
	if len(got.Results) != 1 {
		t.Fatalf("results = %+v, want the card from the lexical arm", got.Results)
	}
	if !strings.Contains(got.Note, "no query vector was available") {
		t.Errorf("note = %q, want the lexical-arm-alone note", got.Note)
	}
	if strings.Contains(got.Note, "was not ready within") {
		t.Errorf("note = %q: nothing was late, the embedder was unreachable", got.Note)
	}
}

func TestANegativeEmbedBudgetIsRefused(t *testing.T) {
	kernel, vault, idxPath := budgetVault(t)
	err := cmdSearch([]string{"-config", kernel, "-vault", vault, "-index", idxPath,
		"-mode", "hybrid", "-embed-budget-ms", "-1", "staging"})
	if err == nil || !strings.Contains(err.Error(), "embed-budget-ms") {
		t.Fatalf("err = %v, want the flag named as the problem", err)
	}
}
