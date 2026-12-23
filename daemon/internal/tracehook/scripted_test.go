package tracehook

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// The cases were recorded from the Python this replaced (agentm_scripted_run.py, in
// the shell line that ran it) with the clock at noon on 2026-06-15, before it was
// deleted. They are never recorded again from Go.
func TestAScriptedRunAnswersAsThePythonDid(t *testing.T) {
	body, err := os.ReadFile(filepath.Join("testdata", "scripted-run.json"))
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		Name, Stdin, Stdout, Ledger string
		Exit                        int
	}
	if err := json.Unmarshal(body, &cases); err != nil || len(cases) != 10 {
		t.Fatal(len(cases), err)
	}
	for _, c := range cases {
		t.Run(c.Name, func(t *testing.T) {
			state := filepath.Join(t.TempDir(), "state")
			env := hookrt.Env{
				Getenv: func(k string) string { return map[string]string{"AGENTM_STATE_DIR": state}[k] },
				Clock:  func() time.Time { return time.Date(2026, 6, 15, 12, 0, 0, 0, time.UTC) },
			}
			var out bytes.Buffer
			code := ScriptedMain(strings.NewReader(c.Stdin), &out, env)
			row, _ := os.ReadFile(filepath.Join(state, "lesson-compile", "scripted-agy.jsonl"))
			if code != c.Exit || out.String() != c.Stdout || string(row) != c.Ledger {
				t.Errorf("exit %d, said %q, wrote %q\nwant %d, %q, %q", code, out.String(), row, c.Exit, c.Stdout, c.Ledger)
			}
		})
	}
}
