package tracehook

import (
	"io"
	"os"
	"path/filepath"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// ScriptedMain is what Antigravity runs in place of the recall when a script has
// turned that off (AGENTM_AGY_RECALL=off): a cross-model review, a prose pass, the
// lesson compile's own digests. It lists the conversation for the nightly lesson
// compile, which skips a listed one while it holds one request, so a scripted call
// is not read as a session. lesson_compile.py's scripted_agy reads the list.
//
// It answers {} whatever happens: a scripted run never fails on bookkeeping.
func ScriptedMain(stdin io.Reader, stdout io.Writer, env hookrt.Env) int {
	defer io.WriteString(stdout, "{}\n")
	_, payload := hookrt.ReadPayload(stdin)
	id, _ := payload["conversationId"].(string)
	state := hookrt.StateDir(env)
	if id = pytext.Strip(id); id == "" || state == "" {
		return 0
	}
	dir := filepath.Join(state, "lesson-compile")
	if os.MkdirAll(dir, 0o755) != nil {
		return 0
	}
	row := &pytext.Object{}
	row.Set("conversation", id)
	row.Set("at", env.Now().UTC().Format("2006-01-02T15:04:05+00:00"))
	if f, err := os.OpenFile(filepath.Join(dir, "scripted-agy.jsonl"), os.O_WRONLY|os.O_CREATE|os.O_APPEND, 0o644); err == nil {
		f.WriteString(pytext.Dumps(row, -1) + "\n")
		f.Close()
	}
	return 0
}
