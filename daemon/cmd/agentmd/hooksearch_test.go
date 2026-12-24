package main

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookgolden"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
	"github.com/alexherrero/agentm/daemon/internal/recallhook"
)

// Python ran its search as a command, which left two marks of its own beside
// the hook's: a `cli` row in the ledger, as if a person had searched, and today's
// date on every note it found, the ones it did not send among them. The Go hook
// leaves neither, on purpose.
func withoutTheCommandsMarks(t *testing.T, rel, recorded string) string {
	recorded = hookgolden.NamesItsHost(t, rel, recorded)
	switch rel {
	case "home/.cache/agentm/telemetry/recall-history.jsonl":
		var kept strings.Builder
		for _, row := range strings.SplitAfter(recorded, "\n") {
			if !strings.HasSuffix(row, `"surface":"cli"}`+"\n") {
				kept.WriteString(row)
			}
		}
		return kept.String()
	case "home/.local/state/agentm/.lifecycle.json":
		loaded, err := pytext.Loads([]byte(recorded))
		if err != nil {
			t.Fatal(err)
		}
		if again := pytext.Dumps(loaded, 2); again != recorded {
			t.Fatalf("reading and writing the recorded file changes it:\n%s", again)
		}
		entries := loaded.(map[string]any)["entries"].(map[string]any)
		for path, e := range entries {
			// The search's own clock was the real one; the hook's was pinned. Only
			// the hook writes a fingerprint, so an entry with one was sent, in an
			// earlier prompt when the search is what dated it last.
			entry := e.(map[string]any)
			if entry["last_access"] != "{{REAL-TODAY}}" {
				continue
			}
			if entry["fingerprint"] == nil {
				delete(entries, path)
			} else {
				entry["last_access"] = "2026-06-15"
			}
		}
		if len(entries) == 0 {
			return ""
		}
		return pytext.Dumps(loaded, 2)
	}
	return recorded
}

func TestThePromptSubmitGoldens(t *testing.T) {
	// A limit no machine misses, so a slow one does not change an answer.
	hook := recallhook.PromptSubmitHook(hookSearch, time.Minute)
	hookgolden.Run(t, hook, "memory-recall-prompt-submit", hookgolden.Options{
		Cases:  22,
		Expect: withoutTheCommandsMarks,
		Prepare: func(t *testing.T, root string) {
			if _, err := os.Stat(filepath.Join(root, "vault")); err != nil {
				return
			}
			// As the capture did: the index is built from the config alone.
			for _, k := range []string{"MEMORY_ROOT", "MEMORY_VAULT_PATH"} {
				was := os.Getenv(k)
				os.Setenv(k, "")
				defer os.Setenv(k, was)
			}
			captureStdout(t, func() error {
				if err := cmdReindex(nil); err != nil && !strings.Contains(err.Error(), "no vault path") {
					return err
				}
				return nil
			})
		},
	})
}

// promptVault is a machine with agentm, one note, and a config that names both.
func promptVault(t *testing.T, config map[string]any) (indexPath string) {
	t.Helper()
	_, vault, idxPath := budgetVault(t)
	repo, err := filepath.Abs("../../..")
	if err != nil {
		t.Fatal(err)
	}
	prefix := t.TempDir()
	config["plugins.obsidian-vault.vault_path"] = vault
	config["plugins.obsidian-vault.memory_root"] = "agent"
	config["daemon.index_path"] = idxPath
	raw, _ := json.Marshal(config)
	if err := os.WriteFile(filepath.Join(prefix, ".agentm-config.json"), raw, 0o644); err != nil {
		t.Fatal(err)
	}
	for k, v := range map[string]string{"AGENTM_HOME": repo, "AGENTM_INSTALL_PREFIX": prefix, "MEMORY_ROOT": "",
		"MEMORY_VAULT_PATH": "", "RECALL_BUDGET_MS": "", "AGENTM_CANARY_ASK": "", "RECALL_DAEMON_SCOPE": "", "AGENTM_RECALL_HISTORY": ""} {
		t.Setenv(k, v)
	}
	return idxPath
}

func ask(t *testing.T) (stdout, stderr string) {
	t.Helper()
	payload, _ := json.Marshal(map[string]string{"session_id": "s", "cwd": t.TempDir(),
		"prompt": "What is the staging database called?"})
	var out, errs bytes.Buffer
	if code := cmdHook([]string{"prompt-submit"}, bytes.NewReader(payload), &out, &errs); code != 0 {
		t.Fatalf("exit %d: %s", code, errs.String())
	}
	return out.String(), errs.String()
}

func TestAPromptIsAnsweredByBothArmsAndSaysSo(t *testing.T) {
	srv := embedderThatTakes(t, 0)
	promptVault(t, map[string]any{"daemon.embedder_url": srv.URL, "daemon.embed_model": "embeddinggemma-300M-Q8_0"})
	t.Setenv("RECALL_BUDGET_MS", "60000")
	t.Setenv("AGENTM_CANARY_ASK", "patient") // the whole budget, so a slow machine is not a late vector
	out, errs := ask(t)
	for _, want := range []string{"### staging-database (kind: ", "daemon-hybrid, space: memory", "by daemon hybrid rank"} {
		if !strings.Contains(out, want) {
			t.Errorf("stdout does not say %q:\n%s", want, out)
		}
	}
	if !strings.Contains(errs, "mode=hybrid, scope=vault, terms: 'staging database called')") {
		t.Errorf("stderr: %s", errs)
	}
}

// The words find the note; the vector is made from the whole prompt.
func TestTheVectorIsMadeFromTheWholePrompt(t *testing.T) {
	var asked atomic.Value
	asked.Store("")
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if body, _ := io.ReadAll(r.Body); len(body) > 0 {
			asked.Store(string(body))
		}
		http.Error(w, "no vector", http.StatusInternalServerError)
	}))
	defer srv.Close()
	promptVault(t, map[string]any{"daemon.embedder_url": srv.URL, "daemon.embed_model": "embeddinggemma-300M-Q8_0"})
	t.Setenv("RECALL_BUDGET_MS", "60000")
	t.Setenv("AGENTM_CANARY_ASK", "patient")
	ask(t)
	if got := asked.Load().(string); !strings.Contains(got, "What is the staging database called?") {
		t.Errorf("the embedder was sent %q", got)
	}
}

// A session's prompt dates the notes it was sent; the canary's ask must not.
func TestAMeasurementMovesNoClock(t *testing.T) {
	for asking, moved := range map[string]bool{"": true, "canaryword": false} {
		promptVault(t, map[string]any{})
		t.Setenv("RECALL_BUDGET_MS", "60000")
		t.Setenv("AGENTM_CANARY_ASK", asking)
		if out, errs := ask(t); !strings.Contains(out, "### staging-database") {
			t.Fatalf("stdout %q, stderr %q", out, errs)
		}
		if _, err := os.Stat(filepath.Join(os.Getenv("AGENTM_STATE_DIR"), ".lifecycle.json")); (err == nil) != moved {
			t.Errorf("AGENTM_CANARY_ASK=%q: %v", asking, err)
		}
	}
}

func TestALateVectorStillAnswersThePrompt(t *testing.T) {
	srv := embedderThatTakes(t, 5*time.Second)
	promptVault(t, map[string]any{"daemon.embedder_url": srv.URL, "daemon.embed_model": "embeddinggemma-300M-Q8_0"})
	t.Setenv("RECALL_BUDGET_MS", "2200") // the canary's longer budget: 2000ms for the vector
	t.Setenv("AGENTM_CANARY_ASK", "patient")
	var out, errs string
	for range 3 { // the words have 200ms, which a loaded machine can miss
		started := time.Now()
		out, errs = ask(t)
		if took := time.Since(started); took > 4*time.Second {
			t.Errorf("waited %s for the vector", took)
		}
		if !strings.Contains(errs, "the search did not answer within") {
			break
		}
	}
	if !strings.Contains(out, "daemon-lexical, space: memory") || !strings.Contains(errs, "was not ready within ") {
		t.Errorf("stdout %q\nstderr %q", out, errs)
	}
}

func TestAPromptWithNoIndexSaysSoAndMakesNone(t *testing.T) {
	idxPath := promptVault(t, map[string]any{})
	says := func() {
		t.Helper()
		out, errs := ask(t)
		if errs != "" || strings.Count(out, "\n") != 1 || !strings.Contains(out, "agentmd reindex") {
			t.Errorf("stdout %q, stderr %q", out, errs)
		}
	}
	for _, suffix := range []string{"", "-wal", "-shm"} {
		os.Remove(idxPath + suffix)
	}
	if err := os.WriteFile(idxPath, nil, 0o644); err != nil {
		t.Fatal(err)
	}
	says()
	if b, err := os.ReadFile(idxPath); err != nil || len(b) != 0 {
		t.Errorf("the hook wrote %d bytes into the empty file (%v)", len(b), err)
	}
	os.Remove(idxPath)
	says()
	if left, _ := filepath.Glob(idxPath + "*"); len(left) != 0 {
		t.Errorf("the hook made %v", left)
	}
}
