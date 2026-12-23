// Package tracehook holds the two session hooks the night's jobs read from:
// reflect-stop, which keeps the session's trace current, and automemory-note,
// which queues a note Claude Code saved for itself (task 214).
//
// episodic_trace.py and reflect.py stay, for the night's jobs and the memory
// skill, so a trace is written by either: scripts/test_trace_parity.py holds the
// two to the same bytes.
package tracehook

import (
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/config"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/note"
	"github.com/alexherrero/agentm/daemon/internal/projectbind"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// StopHook writes the session's trace at the end of every turn. It mines
// nothing: lessons are compiled at night.
var StopHook = hookrt.Hook{Name: "reflect-stop", Event: hookrt.Stop, NeedsEngine: true, Run: stop}

func stop(c *hookrt.Context) hookrt.Result {
	skip := func(why string) hookrt.Result {
		return hookrt.Result{Stderr: "[memory-reflect-stop] " + why + " (skipping)\n"}
	}
	if c.In.Empty {
		return skip("no stdin payload")
	}
	session := c.In.Str("session_id")
	if session == "" {
		return skip("no session_id on stdin")
	}
	// The payload's own path is the transcript. One that is not there is said,
	// never looked for elsewhere: a resumed or branched session's file can be
	// under another name. The name is worked out only for a host that sends none.
	path := c.In.Str("transcript_path")
	if path == "" {
		cwd := c.In.Str("cwd")
		if cwd == "" {
			cwd, _ = os.Getwd()
		}
		path = filepath.Join(c.Env.Home(), ".claude", "projects", projectbind.HostFolder(cwd), session+".jsonl")
	}
	if !isFile(path) {
		return skip("transcript not found: " + path)
	}
	if c.MemoryRoot == "" || config.LiveVault(c.MemoryRoot) {
		return hookrt.Result{}
	}
	// A trace never holds up a session, whatever is wrong with it.
	_, _ = record(c.Env, c.MemoryRoot, path, session)
	return hookrt.Result{}
}

// NoteHook queues an auto-memory note for the night's compile. Nothing is filed
// from here, so a note cannot get round the compile's daily cap. It runs on every
// file write, so the engine is looked for only once the path is one of these.
var NoteHook = hookrt.Hook{Name: "automemory-note", Event: hookrt.PostToolUse, Run: noteWritten}

var autoMemory = regexp.MustCompile(`/\.claude/projects/([^/]+)/memory/[^/]+\.md$`)

func noteWritten(c *hookrt.Context) hookrt.Result {
	path := str(c.In.ToolInput(), "file_path")
	slashed := strings.ReplaceAll(path, `\`, "/")
	m := autoMemory.FindStringSubmatch(slashed)
	if m == nil || strings.HasSuffix(slashed, "/MEMORY.md") { // the index is no note
		return hookrt.Result{}
	}
	engine, err := hookrt.Locate(c.Env)
	if err != nil {
		return hookrt.Result{Stderr: err.Error() + "\n", Code: 1}
	}
	state := hookrt.StateDir(c.Env)
	if engine == "" || state == "" {
		return hookrt.Result{}
	}
	_ = note.AppendRow(hookrt.Under(state, "lesson-compile", "automemory.jsonl"), pytext.Dumps(map[string]any{
		"path": path, "folder": m[1], "session": c.In.Str("session_id"),
		"ts": pytext.FormatTime(c.Env.Now().Truncate(time.Second))}, 0))
	return hookrt.Result{}
}
