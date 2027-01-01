package claudeapp

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
)

// toNow asks for a session to be moved to the sidebar's section Now, once for each
// job. Only a session that is open in the app can move one, so this leaves the app's id
// of it in a file, and the module AgentM's plugin runs in every open session
// (harness/watch/wake.ts) does the rest. It is false while the app has no record of the
// session, or the file can't be written. That is no error of the job's.
func (a *App) toNow(job, session string) bool {
	at := a.in("now", job+".json")
	if hookrt.Exists(at) {
		return true
	}
	r, err := a.recordOf(session)
	if err != nil || r == nil {
		return false
	}
	raw, err := json.Marshal(map[string]string{"app": r.App})
	if err = errors.Join(err, os.MkdirAll(filepath.Dir(at), 0o700)); err != nil {
		return false
	}
	return hookrt.ReplacePrivateFile(at, string(raw)+"\n") == nil
}
