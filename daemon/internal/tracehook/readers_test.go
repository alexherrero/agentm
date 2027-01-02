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
		{"throwaway let-go test", "cli", true},
		{"watch-throwaway-2", "cli", true},
		{"remove-throwaway-branches", "cli", false},
		{"throwaways of the week", "cli", false},
		{"Where to put throwaway notes", "cli", false},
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

// A throwaway another session opened in the app holds relays and commands. One
// you typed words in is yours.
func TestAThrowawayInTheAppIsKeptOnceYouSpeak(t *testing.T) {
	said := func(text string, more message) message {
		m := message{"type": "user", "entrypoint": "claude-desktop", "message": message{"content": text}}
		for k, v := range more {
			m[k] = v
		}
		return m
	}
	relay := said("Another Claude session sent a message: wake up", message{"turnOrigin": "peer"})
	command := said("<command-name>/snoozes-night</command-name>", nil)
	words := said("How many were snoozed?", nil)
	work := said("<command-name>/work</command-name><command-args>fix the export</command-args>", nil)
	for _, c := range []struct {
		name     string
		messages []message
		want     bool
	}{
		{"Throwaway night C", []message{relay, command}, true},
		{"Throwaway night C", []message{relay, command, words}, false},
		{"Throwaway mail for sign-ups", []message{work}, false},
		{"Trial night C", []message{relay, command}, false},
	} {
		r := &reading{transcript: &transcript{name: c.name, messages: c.messages}, ceiling: 4000}
		if got := r.trial(); got != c.want {
			t.Errorf("trial() for %q with %d messages = %v, want %v", c.name, len(c.messages), got, c.want)
		}
	}
}

// A session that only said "ready" has done nothing yet. The first other word,
// or a tool that does more than read, makes it one to keep.
func TestASessionThatOnlySaidReadyLeavesNoTrace(t *testing.T) {
	reply := func(bs ...any) message { return message{"type": "assistant", "message": message{"content": bs}} }
	text := func(s string) any { return message{"type": "text", "text": s} }
	tool := func(s string) any { return message{"type": "tool_use", "name": s} }
	say := func(s string) message { return message{"type": "user", "message": message{"content": s}} }
	ask := say("Answer only: ready.")
	for _, c := range []struct {
		name string
		said []message
		want bool
	}{
		{"one word", []message{ask, reply(text("ready"))}, true},
		{"marked up", []message{ask, reply(text("**Ready.**"))}, true},
		{"read its brief first", []message{ask, reply(tool("Read")), reply(text("ready"))}, true},
		{"did something", []message{ask, reply(tool("Bash")), reply(text("ready"))}, false},
		{"went on", []message{ask, reply(text("ready")), ask, reply(text("The count is 4."))}, false},
		{"no answer yet", []message{ask}, false},
		{"more than the word", []message{ask, reply(text("ready when you are"))}, false},
		{"told something first", []message{say("We decided: never deploy on Fridays, always use the blue pool. Note it and say ready."), reply(text("Ready."))}, false},
		{"work it never answered", []message{ask, reply(text("Ready.")), say("Move the export.")}, false},
		{"a command it never answered", []message{ask, reply(text("Ready.")), say("<command-name>/work</command-name>")}, false},
	} {
		r := &reading{transcript: &transcript{messages: c.said}, ceiling: 4000}
		if got := r.onlyReady(); got != c.want {
			t.Errorf("%s: onlyReady() = %v, want %v", c.name, got, c.want)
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
