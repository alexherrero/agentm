package hookrt

import (
	"bytes"
	"encoding/json"
	"path/filepath"
	"strings"
	"testing"
)

func runHook(t *testing.T, h Hook, args []string, payload string, env Env) (string, string, int) {
	t.Helper()
	var out, errb bytes.Buffer
	code := Main(h, args, strings.NewReader(payload), &out, &errb, env)
	return out.String(), errb.String(), code
}

func echoHook(event Event, res Result) Hook {
	return Hook{Name: "test-echo", Event: event, Run: func(*Context) Result { return res }}
}

func TestDetectHost(t *testing.T) {
	none := mapEnv(nil)
	cases := []struct {
		name string
		flag string
		env  Env
		raw  map[string]any
		want Host
	}{
		{"default_is_claude", "", none, map[string]any{"transcript_path": "/u/.claude/projects/x.jsonl"}, Claude},
		{"flag", "antigravity", none, nil, Antigravity},
		{"agentm_host_other", "", mapEnv(map[string]string{"AGENTM_HOST": "antigravity"}), nil, Antigravity},
		{"agentm_host_claude", "", mapEnv(map[string]string{"AGENTM_HOST": "claude-code"}), nil, Claude},
		{"snake_transcript_under_gemini", "", none, map[string]any{"transcript_path": "/u/.gemini/antigravity/t.jsonl"}, Antigravity},
		{"agy_camel_transcript_under_gemini", "", none, map[string]any{"transcriptPath": "/u/.gemini/antigravity/t.jsonl"}, Antigravity},
		{"windows_transcript_under_gemini", "", none, map[string]any{"transcript_path": `C:\Users\u\.gemini\t.jsonl`}, Antigravity},
		{"gemini_in_a_name_is_not_a_segment", "", none, map[string]any{"transcript_path": "/u/my.gemini.notes/t.jsonl"}, Claude},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			if got := DetectHost(c.flag, c.env, c.raw); got != c.want {
				t.Fatalf("DetectHost = %v, want %v", got, c.want)
			}
		})
	}
}

func TestClaudeHostPassesTheAnswerThrough(t *testing.T) {
	out, errs, code := runHook(t, echoHook(SessionStart, Result{Stdout: "hello\n", Stderr: "note\n", Code: 0}), nil, "{}", mapEnv(nil))
	if out != "hello\n" || errs != "note\n" || code != 0 {
		t.Fatalf("got %q %q %d", out, errs, code)
	}
}

func TestAGuardRefusalKeepsItsExitTwo(t *testing.T) {
	_, errs, code := runHook(t, echoHook(PreToolUse, Result{Stderr: "refused\n", Code: 2}), nil, "{}", mapEnv(nil))
	if code != 2 || errs != "refused\n" {
		t.Fatalf("got %q %d", errs, code)
	}
}

func TestAPanicFailsOpen(t *testing.T) {
	h := Hook{Name: "boom", Event: PreToolUse, Run: func(*Context) Result { panic("kaboom") }}
	out, errs, code := runHook(t, h, nil, "{}", mapEnv(nil))
	if code != 0 || out != "" || !strings.Contains(errs, "kaboom") {
		t.Fatalf("claude: got %q %q %d", out, errs, code)
	}
	// Under agy a PreToolUse with nothing to say prints nothing (a {} is a deny).
	out, _, code = runHook(t, h, []string{"--host", "antigravity"}, "{}", mapEnv(nil))
	if code != 0 || out != "" {
		t.Fatalf("agy PreToolUse: got %q %d", out, code)
	}
	h.Event = SessionStart
	out, _, code = runHook(t, h, []string{"--host", "antigravity"}, "{}", mapEnv(nil))
	if code != 0 || out != "{}\n" {
		t.Fatalf("agy SessionStart: got %q %d", out, code)
	}
}

func TestEngineLookupInMain(t *testing.T) {
	ran := false
	h := Hook{Name: "needs", Event: SessionStart, NeedsEngine: true, Run: func(c *Context) Result {
		ran = true
		return Result{Stdout: c.Engine + "|" + c.MemoryRoot}
	}}
	s := newScratch(t)

	// Not installed: a quiet skip.
	out, errs, code := runHook(t, h, nil, "{}", s.env(nil))
	if ran || out != "" || errs != "" || code != 0 {
		t.Fatalf("not installed: ran=%v %q %q %d", ran, out, errs, code)
	}
	// A wrong AGENTM_HOME is shown, never blocks, and prints nothing for the model
	// (test_a_bad_agentm_home_is_shown_and_never_blocks).
	out, errs, code = runHook(t, h, nil, "{}", s.env(map[string]string{"AGENTM_HOME": filepath.Join(s.home, "gone")}))
	if ran || out != "" || code != 1 || !strings.Contains(errs, "AGENTM_HOME") {
		t.Fatalf("bad home: ran=%v %q %q %d", ran, out, errs, code)
	}
	// Under agy the same is an empty answer at exit 0.
	out, _, code = runHook(t, h, []string{"--host", "antigravity"}, "{}", s.env(map[string]string{"AGENTM_HOME": filepath.Join(s.home, "gone")}))
	if out != "{}\n" || code != 0 {
		t.Fatalf("bad home under agy: %q %d", out, code)
	}
	// Found: the body sees the engine and the memory root.
	link := s.current()
	out, _, code = runHook(t, h, nil, "{}", s.env(map[string]string{"MEMORY_ROOT": "/mem"}))
	if !ran || out != link+"|/mem" || code != 0 {
		t.Fatalf("found: %q %d", out, code)
	}
}

func TestHooksWithoutTheEngineNeverLookItUp(t *testing.T) {
	s := newScratch(t)
	out, _, code := runHook(t, echoHook(PreToolUse, Result{Code: 0, Stdout: "ok"}), nil, "{}",
		s.env(map[string]string{"AGENTM_HOME": filepath.Join(s.home, "gone")}))
	if out != "ok" || code != 0 {
		t.Fatalf("got %q %d", out, code)
	}
}

func TestAntigravityShapes(t *testing.T) {
	t.Setenv("TMPDIR", t.TempDir())
	agy := []string{"--host", "antigravity"}
	cases := []struct {
		name  string
		event Event
		res   Result
		want  string
	}{
		{"session_start_text", SessionStart, Result{Stdout: "pinned\n"}, `{"injectSteps": [{"systemMessage": {"systemMessage": "pinned"}}]}` + "\n"},
		{"session_start_json_context", SessionStart, Result{Stdout: `{"hookSpecificOutput": {"additionalContext": "ctx"}}`}, `{"injectSteps": [{"systemMessage": {"systemMessage": "ctx"}}]}` + "\n"},
		{"session_start_nothing", SessionStart, Result{}, "{}\n"},
		{"session_start_failed", SessionStart, Result{Stdout: "x", Code: 1}, "{}\n"},
		{"prompt_text", UserPromptSubmit, Result{Stdout: "recall é\n"}, `{"injectSteps": [{"ephemeralMessage": "recall \u00e9"}]}` + "\n"},
		{"prompt_blocked", UserPromptSubmit, Result{Stderr: "no", Code: 2}, `{"injectSteps": [{"errorMessage": {"userMessage": "no"}}], "terminationBehavior": "terminate"}` + "\n"},
		{"pretool_refusal", PreToolUse, Result{Stderr: "vault refused\n", Code: 2}, `{"decision": "deny", "reason": "vault refused"}` + "\n"},
		{"pretool_no_opinion_prints_nothing", PreToolUse, Result{}, ""},
		{"pretool_json_allow", PreToolUse, Result{Stdout: `{"hookSpecificOutput": {"permissionDecision": "allow", "permissionDecisionReason": "fine"}}`}, `{"decision": "allow", "reason": "fine"}` + "\n"},
		{"posttool_is_empty", PostToolUse, Result{Stdout: "verified"}, "{}\n"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			payload := `{"conversationId": "c-` + c.name + `", "lastUserInput": "hi"}`
			out, _, code := runHook(t, echoHook(c.event, c.res), agy, payload, mapEnv(nil))
			if out != c.want || code != 0 {
				t.Fatalf("got %q (exit %d), want %q", out, code, c.want)
			}
		})
	}
}

func TestAntigravityPromptRunsOncePerUserMessage(t *testing.T) {
	t.Setenv("TMPDIR", t.TempDir())
	n := 0
	h := Hook{Name: "once", Event: UserPromptSubmit, Run: func(c *Context) Result {
		n++
		return Result{Stdout: "for " + c.In.Str("prompt")}
	}}
	agy := []string{"--host", "antigravity"}
	p1 := `{"conversationId": "conv", "lastUserInput": "first"}`
	if out, _, _ := runHook(t, h, agy, p1, mapEnv(nil)); !strings.Contains(out, "for first") {
		t.Fatalf("first call: %q", out)
	}
	if out, _, _ := runHook(t, h, agy, p1, mapEnv(nil)); out != "{}\n" || n != 1 {
		t.Fatalf("second model call for the same message: %q, ran %d times", out, n)
	}
	p2 := `{"conversationId": "conv", "lastUserInput": "second"}`
	if out, _, _ := runHook(t, h, agy, p2, mapEnv(nil)); !strings.Contains(out, "for second") || n != 2 {
		t.Fatalf("a new message: %q, ran %d times", out, n)
	}
}

func TestAntigravityPostToolFeedbackIsQueuedAndHandedOverOnce(t *testing.T) {
	t.Setenv("TMPDIR", t.TempDir())
	h := echoHook(PostToolUse, Result{Stdout: "verified\n"})
	payload := `{"conversationId": "conv-fb", "toolCall": {"name": "write_to_file", "args": {"TargetFile": "/w/a.go"}}}`
	if out, _, _ := runHook(t, h, []string{"--host", "antigravity"}, payload, mapEnv(nil)); out != "{}\n" {
		t.Fatalf("PostToolUse answer: %q", out)
	}
	var out bytes.Buffer
	FeedbackMain(strings.NewReader(`{"conversationId": "conv-fb"}`), &out)
	if out.String() != `{"injectSteps": [{"ephemeralMessage": "verified"}]}`+"\n" {
		t.Fatalf("first hand-over: %q", out.String())
	}
	out.Reset()
	FeedbackMain(strings.NewReader(`{"conversationId": "conv-fb"}`), &out)
	if out.String() != "{}\n" {
		t.Fatalf("second hand-over: %q", out.String())
	}
}

func TestClaudePayloadRebuild(t *testing.T) {
	agy := map[string]any{}
	_ = json.Unmarshal([]byte(`{"conversationId": "c", "transcriptPath": "/t", "workspacePaths": ["/w"],
		"toolCall": {"name": "run_command", "args": {"CommandLine": "git worktree add x"}}}`), &agy)
	got := ClaudePayload(PreToolUse, agy, Workspace(agy))
	in := &Input{Payload: got}
	if in.Str("session_id") != "c" || in.Str("transcript_path") != "/t" || in.Str("cwd") != "/w" ||
		in.Str("tool_name") != "Bash" || in.ToolInput()["command"] != "git worktree add x" {
		t.Fatalf("run_command: %v", got)
	}
	_ = json.Unmarshal([]byte(`{"toolCall": {"name": "view_file", "args": {"AbsolutePath": "/a"}}}`), &agy)
	in.Payload = ClaudePayload(PostToolUse, agy, "/w")
	if in.Str("tool_name") != "Read" || in.ToolInput()["file_path"] != "/a" || in.ToolInput()["AbsolutePath"] != "/a" {
		t.Fatalf("view_file: %v", in.Payload)
	}
	in.Payload = ClaudePayload(UserPromptSubmit, map[string]any{"lastUserInput": "hello"}, "/w")
	if in.Str("prompt") != "hello" {
		t.Fatalf("prompt: %v", in.Payload)
	}
}

func TestReadPayloadIsLenient(t *testing.T) {
	for _, s := range []string{"", "  ", "{not json", "[1,2]", `"str"`} {
		if _, obj := ReadPayload(strings.NewReader(s)); len(obj) != 0 {
			t.Fatalf("%q: %v", s, obj)
		}
	}
}

// The payload is read whole, as `cat` and the adapter's sys.stdin.read() do: a
// large Write keeps its tool_input.
func TestALargePayloadIsReadWhole(t *testing.T) {
	big := strings.Repeat("x", 9<<20)
	p := `{"tool_name": "Write", "tool_input": {"file_path": "/w/a.txt", "content": "` + big + `"}}`
	_, obj := ReadPayload(strings.NewReader(p))
	in := &Input{Payload: obj}
	if in.Str("tool_name") != "Write" || in.ToolInput()["file_path"] != "/w/a.txt" {
		t.Fatalf("a 9 MiB payload lost its fields: %d keys", len(obj))
	}
}

// python3 -c 'import json; print(json.dumps({"m": "a\x7f~é"}))' prints
// {"m": "a\u007f~é"}: DEL is escaped too, and "~" is not.
func TestPyDumpsEscapesDELButNotTilde(t *testing.T) {
	got := pyDumps(map[string]any{"ephemeralMessage": "a\x7f~é"})
	if want := `{"ephemeralMessage": "a\u007f~\u00` + "e9" + `"}`; got != want {
		t.Fatalf("got %s\nwant %s", got, want)
	}
}

func TestPyDumpsEscapesLikePython(t *testing.T) {
	got := pyDumps(map[string]any{"ephemeralMessage": "a\"b\\c\n\x01é😀"})
	want := `{"ephemeralMessage": "a\"b\\c\n\u0001\u00e9\ud83d\ude00"}`
	if got != want {
		t.Fatalf("got %s\nwant %s", got, want)
	}
}

// A Claude-shaped payload that only says Antigravity (AGENTM_HOST, a .gemini
// transcript) is what the Python adapter hands a hook: it keeps its fields, gets
// a Claude answer, and no once-per-message gate (the adapter keeps that one).
func TestAClaudeShapedPayloadMarkedAntigravityKeepsItsFields(t *testing.T) {
	t.Setenv("TMPDIR", t.TempDir())
	var runs int
	var got *Input
	h := Hook{Name: "recall", Event: UserPromptSubmit, Run: func(c *Context) Result {
		runs++
		got = c.In
		return Result{Stdout: "ok"}
	}}
	for i, prompt := range []string{"first question", "second question"} {
		p := `{"hook_event_name": "UserPromptSubmit", "session_id": "s1", "transcript_path": "/u/.gemini/antigravity/t.jsonl", "cwd": "/w", "prompt": "` + prompt + `"}`
		out, _, code := runHook(t, h, nil, p, mapEnv(map[string]string{"AGENTM_HOST": "antigravity"}))
		if code != 0 || out != "ok" || runs != i+1 {
			t.Fatalf("%s: exit %d, stdout %q, runs %d", prompt, code, out, runs)
		}
		if got.Host != Antigravity || got.Str("session_id") != "s1" || got.Str("cwd") != "/w" || got.Str("prompt") != prompt {
			t.Fatalf("%s: fields lost: host %v, payload %v", prompt, got.Host, got.Payload)
		}
	}
}

func TestAgyShaped(t *testing.T) {
	cases := []struct {
		name string
		flag string
		raw  string
		want bool
	}{
		{"flag", "antigravity", `{"hook_event_name": "SessionStart"}`, true},
		{"raw_agy_payload", "", `{"conversationId": "c", "lastUserInput": "hi"}`, true},
		{"raw_agy_transcript_only", "", `{"transcriptPath": "/u/.gemini/t.jsonl"}`, true},
		{"claude_payload", "", `{"hook_event_name": "UserPromptSubmit", "prompt": "hi"}`, false},
		{"claude_payload_from_the_adapter", "", `{"hook_event_name": "Stop", "session_id": "c", "transcript_path": "/u/.gemini/t.jsonl"}`, false},
		{"empty", "", `{}`, false},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			_, raw := ReadPayload(strings.NewReader(c.raw))
			if got := AgyShaped(c.flag, raw); got != c.want {
				t.Fatalf("AgyShaped = %v, want %v", got, c.want)
			}
		})
	}
}
