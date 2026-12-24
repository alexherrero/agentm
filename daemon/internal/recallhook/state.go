package recallhook

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"maps"
	"math"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/note"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// The records recall keeps in the engine's state folder. Python still reads
// both (the health checks, the morning note), so the names, the keys and the
// way they are written are recall_session.py's and hook_delivery.py's. Every
// write is best effort: a record that cannot be written costs a record, never
// a hook.

func sessionKey(id string, n int) string {
	if id == "" {
		return ""
	}
	h := sha256.Sum256([]byte(id))
	return hex.EncodeToString(h[:])[:n]
}

// forgetSent drops the record of which notes this session has been sent. A
// start that discards the conversation discards what the notes said with it,
// so recall must send them again.
func forgetSent(env hookrt.Env, session string) {
	if file := sentFile(env, session); file != "" {
		_ = os.Remove(file)
	}
}

const (
	sentStale = 14 * 24 * time.Hour // a session this quiet is not coming back
	sentMax   = 500
)

func sentFile(env hookrt.Env, session string) string {
	dir := hookrt.StateDir(env)
	if dir == "" || session == "" {
		return ""
	}
	return filepath.Join(dir, "recall-sessions", sessionKey(session, 24)+".json")
}

// sentPaths is what recall has sent this session, empty when nobody can say.
func sentPaths(env hookrt.Env, session string) map[string]bool {
	out := map[string]bool{}
	file := sentFile(env, session)
	if file == "" {
		return out
	}
	raw, err := os.ReadFile(file)
	if err != nil {
		return out
	}
	var record struct {
		Paths []any `json:"paths"`
	}
	if json.Unmarshal(raw, &record) != nil {
		return out
	}
	for _, p := range record.Paths {
		if s, ok := p.(string); ok {
			out[s] = true
		}
	}
	return out
}

// rememberSent adds paths to the session's record, and drops the records of
// sessions long gone.
func rememberSent(env hookrt.Env, session string, paths []string, now time.Time) {
	file := sentFile(env, session)
	if file == "" || len(paths) == 0 {
		return
	}
	have := sentPaths(env, session)
	all := slices.Sorted(maps.Keys(have))
	for _, p := range paths {
		if !have[p] {
			all = append(all, p)
		}
	}
	all = all[max(0, len(all)-sentMax):]
	list := make([]any, len(all))
	for i, p := range all {
		list[i] = p
	}
	if hookrt.ReplaceFile(file, pytext.Dumps(map[string]any{"paths": list}, 0)) != nil {
		return
	}
	old, _ := filepath.Glob(filepath.Join(filepath.Dir(file), "*.json"))
	for _, f := range old {
		if fi, err := os.Stat(f); f != file && err == nil && fi.ModTime().Before(now.Add(-sentStale)) {
			_ = os.Remove(f)
		}
	}
}

const (
	deliveryFile      = "hook-delivery.jsonl"
	deliveryRetention = 14 * 24 * time.Hour
	deliveryMaxBytes  = 128 * 1024
)

// recordDelivery adds one row on what a recall hook printed: for which host, how
// many characters, how many entries were in them, and whether they were cut.
func recordDelivery(env hookrt.Env, l limits, hook, session string, chars, injected int, cut bool, at time.Time) {
	dir := hookrt.StateDir(env)
	if dir == "" || os.MkdirAll(dir, 0o755) != nil {
		return
	}
	row := pytext.Dumps(map[string]any{
		"ts":       math.Round(float64(at.UnixNano())/1e6) / 1e3,
		"hook":     hook,
		"host":     l.host,
		"session":  sessionKey(session, 12),
		"chars":    chars,
		"injected": injected,
		"cut":      cut,
		"over":     chars > l.shown,
	}, 0)
	path := filepath.Join(dir, deliveryFile)
	if note.AppendRow(path, row) != nil {
		return
	}
	if fi, err := os.Stat(path); err == nil && fi.Size() > deliveryMaxBytes {
		trimDelivery(path, at)
	}
}

// trimDelivery drops lines that are not rows, rows past retention, and all but the newest half of the
// ceiling when what is left is still over it.
func trimDelivery(path string, now time.Time) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return
	}
	cutoff := float64(now.Add(-deliveryRetention).UnixNano()) / 1e9
	size := 0
	var keep []string
	for _, line := range strings.Split(strings.ToValidUTF8(string(raw), "�"), "\n") {
		var r struct {
			TS   *float64 `json:"ts"`
			Hook string   `json:"hook"`
		}
		if json.Unmarshal([]byte(line), &r) != nil || r.TS == nil ||
			(r.Hook != "session-start" && r.Hook != "prompt-submit") {
			continue
		}
		if *r.TS >= cutoff {
			keep = append(keep, line+"\n")
			size += len(line) + 1
		}
	}
	if size > deliveryMaxBytes {
		half := 0
		from := len(keep)
		for from > 0 && half+len(keep[from-1]) <= deliveryMaxBytes/2 {
			from--
			half += len(keep[from])
		}
		keep = keep[from:]
	}
	if left := strings.Join(keep, ""); left != string(raw) {
		_ = hookrt.ReplaceFile(path, left)
	}
}
