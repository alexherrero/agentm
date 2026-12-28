package tracehook

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/dreaming"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/ideajudge"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

func put(t *testing.T, path, text string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(text), 0o644); err != nil {
		t.Fatal(err)
	}
}

// said is a transcript in which the operator types each line.
func said(lines ...string) string {
	var b strings.Builder
	for i, l := range lines {
		row, _ := json.Marshal(map[string]any{"type": "user", "uuid": fmt.Sprintf("m-%d", i),
			"timestamp": fmt.Sprintf("2026-06-15T12:%02d:00Z", i), "message": map[string]any{"role": "user", "content": l}})
		b.Write(append(row, '\n'))
	}
	return b.String()
}

func scratch(t *testing.T) (env hookrt.Env, vault, root string) {
	t.Helper()
	top := t.TempDir()
	vault = filepath.Join(top, "vault")
	put(t, filepath.Join(vault, ".obsidian", "app.json"), "{}")
	vars := map[string]string{"HOME": filepath.Join(top, "home"), "USERPROFILE": filepath.Join(top, "home")}
	return hookrt.Env{Getenv: func(k string) string { return vars[k] },
		Clock: func() time.Time { return time.Date(2026, 6, 15, 18, 0, 0, 0, time.UTC) }}, vault, filepath.Join(vault, "agent")
}

// A session another one started under a trial's name leaves no trace; one that
// only mentions a trial, or that was opened in the app, does.
func TestATrialLeavesNoTrace(t *testing.T) {
	for _, c := range []struct {
		name, entrypoint string
		want             bool
	}{
		{"trial-123-gap-0", "cli", true},
		{"watch-trial-wake-1", "cli", true},
		{"Trial: a copy to change", "cli", true},
		{"Trial: type /snooze", "claude-desktop", false},
		{"trial-123-gap-0", "", false},
		{"Snooze trial: overnight checks and GitHub", "cli", false},
		{"trials of the new model", "cli", false},
		{"industrial-fan", "cli", false},
		{"", "cli", false},
	} {
		r := &reading{transcript: &transcript{name: c.name, messages: []message{
			{"type": "assistant"}, {"type": "user", "entrypoint": c.entrypoint}, {"type": "user", "entrypoint": "cli"}}}}
		if got := r.trial(); got != c.want {
			t.Errorf("trial() for %q from %q = %v, want %v", c.name, c.entrypoint, got, c.want)
		}
	}
}

// The two jobs that read a trace at night read the one this hook writes.
func TestTheNightReadsWhatTheHookWrote(t *testing.T) {
	env, vault, root := scratch(t)
	const idea = "We should also automate the PlayOn recordings later, as that is tedious by hand."
	for i, s := range []string{"aaaaaaaa-1", "bbbbbbbb-2", "cccccccc-3"} {
		file := filepath.Join(t.TempDir(), s+".jsonl")
		put(t, file, said(fmt.Sprintf("work on part %d of the vault", i), "Always run the battery before a release tag.", idea))
		if _, err := record(env, root, file, s); err != nil {
			t.Fatal(err)
		}
	}
	plan, err := dreaming.PlanPromote(root, nil, env.Now())
	if err != nil {
		t.Fatal(err)
	}
	if len(plan.Promotions) != 1 || len(plan.Promotions[0].Sources) != 3 {
		t.Errorf("the promote job found %+v, want one line in three traces", plan.Promotions)
	}
	remarks, err := ideajudge.Gather(vault, "agent")
	if err != nil {
		t.Fatal(err)
	}
	if len(remarks) != 3 {
		t.Fatalf("the idea judge gathered %d remarks, want 3: %+v", len(remarks), remarks)
	}
	for _, r := range remarks {
		if !strings.Contains(r.Remark, idea) {
			t.Errorf("the idea judge read %q, want the words as said", r.Remark)
		}
	}
}

// Beside Python, whose answers these are, on purpose: episodic_trace.py wrote
// nothing for a session with any of these in it.
func TestWhatPythonGaveUpOn(t *testing.T) {
	for name, c := range map[string]struct{ line, want string }{
		"half_a_character_pair":   {`{"type":"user","message":{"role":"user","content":"Always put \ud83d at the top of a page."}}`, "Always put \ufffd at the top of a page."},
		"text_that_is_a_number":   {`{"type":"user","message":{"role":"user","content":5}}`, ""},
		"message_that_is_a_list":  {`{"type":"user","message":[1]}`, ""},
		"a_line_that_is_a_number": {`5`, ""},
		"a_line_cut_short":        {`{"type":"user","mess`, ""},
	} {
		t.Run(name, func(t *testing.T) {
			env, _, root := scratch(t)
			file := filepath.Join(t.TempDir(), "dddddddd-4.jsonl")
			put(t, file, said("look at the vault", "Always run the battery before a release tag.")+c.line+"\n")
			path, err := record(env, root, file, "dddddddd-4")
			if err != nil || path == "" {
				t.Fatalf("record = %q, %v; want a trace", path, err)
			}
			raw, _ := os.ReadFile(path)
			for _, want := range []string{"Always run the battery before a release tag.", c.want} {
				if !strings.Contains(string(raw), want) {
					t.Errorf("the trace has no %q:\n%s", want, raw)
				}
			}
		})
	}
}

// A history row that is not one is passed over, and the rows after it count.
func TestABadHistoryRowIsPassedOver(t *testing.T) {
	env, vault, root := scratch(t)
	put(t, filepath.Join(vault, "torque.md"), "a note\n")
	put(t, filepath.Join(env.Home(), ".cache", "agentm", "telemetry", "recall-history.jsonl"),
		"[]\n{\"ts\": 5, \"hit_slugs\": [\"torque\"]}\n{\"ts\": \"2026-06-15T12:00:30+00:00\", \"hit_slugs\": \"torque\"}\n"+
			"{\"ts\": \"2026-06-15T12:00:30+00:00\", \"hit_slugs\": [7, \"gone\", \"Torque\"]}")
	file := filepath.Join(t.TempDir(), "eeeeeeee-5.jsonl")
	put(t, file, said("how tight is the flange", "thanks"))
	path, err := record(env, root, file, "eeeeeeee-5")
	if err != nil || path == "" {
		t.Fatalf("record = %q, %v", path, err)
	}
	if raw, _ := os.ReadFile(path); !strings.Contains(string(raw), "[[torque]]") || strings.Contains(string(raw), "gone") {
		t.Errorf("the recalled note is not listed as the file is named:\n%s", raw)
	}
}

// A trace that is already right is left alone, so nothing that watches the
// vault sees a change at every turn.
func TestAnUnchangedTraceIsNotWritten(t *testing.T) {
	env, _, root := scratch(t)
	file := filepath.Join(t.TempDir(), "ffffffff-6.jsonl")
	put(t, file, said("look at the vault", "Always run the battery before a release tag."))
	path, err := record(env, root, file, "ffffffff-6")
	if err != nil || path == "" {
		t.Fatalf("record = %q, %v", path, err)
	}
	old := time.Date(2020, 1, 1, 0, 0, 0, 0, time.UTC)
	if err := os.Chtimes(path, old, old); err != nil {
		t.Fatal(err)
	}
	if again, err := record(env, root, file, "ffffffff-6"); err != nil || again != path {
		t.Fatalf("record = %q, %v; want %q", again, err, path)
	}
	if st, _ := os.Stat(path); !st.ModTime().Equal(old) {
		t.Error("an unchanged trace was written again")
	}
}

// A trace that is not UTF-8 is nobody's: the session gets one of its own.
func TestATraceThatIsNotUTF8IsNotTheSessions(t *testing.T) {
	env, _, root := scratch(t)
	broken := filepath.Join(tracesDir(root), "2026-06-15-old-12121212.md")
	put(t, broken, "---\ntitle: \"old\"\nsession: 12121212-8\n---\n\nbody \xff")
	file := filepath.Join(t.TempDir(), "12121212-8.jsonl")
	put(t, file, said("look at the vault", "Always run the battery before a release tag."))
	path, err := record(env, root, file, "12121212-8")
	if err != nil || path == "" || path == broken {
		t.Errorf("record = %q, %v; want a new trace", path, err)
	}
}

// A file that is not UTF-8 is not a transcript, wherever in it the byte is.
func TestATranscriptThatIsNotUTF8WritesNothing(t *testing.T) {
	env, _, root := scratch(t)
	file := filepath.Join(t.TempDir(), "99999999-7.jsonl")
	put(t, file, said("Always run the battery before a release tag.")+"\xff\n")
	if path, err := record(env, root, file, "99999999-7"); err != pytext.ErrNotUTF8 || path != "" {
		t.Errorf("record = %q, %v; want nothing and ErrNotUTF8", path, err)
	}
}
