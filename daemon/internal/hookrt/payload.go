package hookrt

import (
	"encoding/json"
	"io"
	"os"
	"strings"
)

// Event is the Claude Code hook event a hook answers. Under Antigravity the
// same names are used: the runtime rebuilds a Claude payload from agy's.
type Event string

const (
	SessionStart     Event = "SessionStart"
	UserPromptSubmit Event = "UserPromptSubmit"
	PreToolUse       Event = "PreToolUse"
	PostToolUse      Event = "PostToolUse"
	PreCompact       Event = "PreCompact"
	Stop             Event = "Stop"
)

// Host is the agent that fired the hook.
type Host int

const (
	Claude Host = iota
	Antigravity
)

// ReadPayload reads stdin once, whole, and parses it as one JSON object.
// Anything else (empty, malformed, an array) is an empty payload, never an
// error: a hook never fails a session over its input.
func ReadPayload(r io.Reader) (raw string, obj map[string]any) {
	b, _ := io.ReadAll(r)
	raw = string(b)
	obj = map[string]any{}
	if strings.TrimSpace(raw) == "" {
		return raw, obj
	}
	var v any
	if json.Unmarshal(b, &v) == nil {
		if m, ok := v.(map[string]any); ok {
			obj = m
		}
	}
	return raw, obj
}

// DetectHost decides the host from the raw payload, before any rebuild.
// Antigravity when the registration said so (--host antigravity), when
// AGENTM_HOST names anything but claude-code, or when the transcript lives
// under a .gemini directory, which is never Claude's whatever the environment
// says (memory-recall-session-start.sh's two signals).
func DetectHost(flagHost string, env Env, raw map[string]any) Host {
	if strings.EqualFold(flagHost, "antigravity") {
		return Antigravity
	}
	if h := env.Get("AGENTM_HOST"); h != "" && h != "claude-code" {
		return Antigravity
	}
	for _, k := range []string{"transcript_path", "transcriptPath"} {
		if s, _ := raw[k].(string); underGemini(s) {
			return Antigravity
		}
	}
	return Claude
}

// AgyShaped says the payload is agy's own and the answer must be agy's JSON:
// the registration passed --host antigravity, or the payload carries agy's
// fields and none of Claude's. It is apart from DetectHost on purpose: under
// crickets' Python adapter agy
// runs a hook with a payload already rebuilt in Claude's shape and reads a
// Claude answer back, while AGENTM_HOST still says Antigravity.
func AgyShaped(flagHost string, raw map[string]any) bool {
	if strings.EqualFold(flagHost, "antigravity") {
		return true
	}
	if _, claude := raw["hook_event_name"]; claude {
		return false
	}
	for _, k := range []string{"conversationId", "workspacePaths", "lastUserInput", "toolCall", "transcriptPath"} {
		if _, ok := raw[k]; ok {
			return true
		}
	}
	return false
}

func underGemini(p string) bool {
	p = strings.ReplaceAll(p, `\`, "/")
	return strings.Contains(p, "/.gemini/")
}

// agy tool names (the lowercased step type) -> the Claude tool name a hook
// expects (crickets' agy_hook_adapter.py's _CLAUDE_TOOL).
var claudeTool = map[string]string{
	"run_command":                "Bash",
	"view_file":                  "Read",
	"read_file":                  "Read",
	"write_file":                 "Write",
	"write_to_file":              "Write",
	"edit_file":                  "Edit",
	"replace_file_content":       "Edit",
	"multi_replace_file_content": "Edit",
}

// Workspace is agy's first workspace path, else the process's directory.
func Workspace(p map[string]any) string {
	if paths, ok := p["workspacePaths"].([]any); ok && len(paths) > 0 {
		if s, ok := paths[0].(string); ok {
			return s
		}
	}
	wd, _ := os.Getwd()
	return wd
}

// ClaudePayload rebuilds the Claude Code payload from agy's, as
// crickets' agy_hook_adapter.py's claude_payload does.
func ClaudePayload(event Event, p map[string]any, workspace string) map[string]any {
	out := map[string]any{
		"session_id":      str(p, "conversationId"),
		"transcript_path": str(p, "transcriptPath"),
		"cwd":             workspace,
		"hook_event_name": string(event),
	}
	switch event {
	case PreToolUse, PostToolUse:
		call, _ := p["toolCall"].(map[string]any)
		name := str(call, "name")
		args, _ := call["args"].(map[string]any)
		if args == nil {
			args = map[string]any{}
		}
		pick := func(keys ...string) any {
			for _, k := range keys {
				if v, ok := args[k]; ok {
					return v
				}
			}
			return ""
		}
		with := func(fp any) map[string]any {
			m := make(map[string]any, len(args)+1)
			for k, v := range args {
				m[k] = v
			}
			m["file_path"] = fp
			return m
		}
		switch name {
		case "run_command":
			args = map[string]any{"command": pick("CommandLine")}
		case "read_file":
			args = with(pick("Path", "file_path"))
		case "view_file":
			args = with(pick("AbsolutePath", "file_path"))
		case "write_file", "write_to_file", "edit_file", "replace_file_content", "multi_replace_file_content":
			args = with(pick("Path", "TargetFile", "file_path"))
		}
		if t, ok := claudeTool[name]; ok {
			out["tool_name"] = t
		} else {
			out["tool_name"] = name
		}
		out["tool_input"] = args
	case UserPromptSubmit:
		out["prompt"] = str(p, "lastUserInput")
	}
	return out
}

func str(m map[string]any, k string) string {
	if m == nil {
		return ""
	}
	s, _ := m[k].(string)
	return s
}

// Input is one hook invocation's payload, in Claude's shape whatever the host.
type Input struct {
	Host    Host
	Event   Event
	Raw     map[string]any // as received
	Payload map[string]any // Claude-shaped
	Empty   bool           // stdin held nothing at all
}

// Str is a string field of the Claude-shaped payload, "" when absent.
func (in *Input) Str(k string) string { return str(in.Payload, k) }

// ToolInput is the payload's tool_input object, never nil.
func (in *Input) ToolInput() map[string]any {
	m, _ := in.Payload["tool_input"].(map[string]any)
	if m == nil {
		m = map[string]any{}
	}
	return m
}
