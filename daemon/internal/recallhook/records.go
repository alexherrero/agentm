package recallhook

import (
	"bufio"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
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
	"github.com/alexherrero/agentm/daemon/internal/vaultlock"
)

// What one recall leaves behind: a row in the recall ledger, and for each note
// it sent a hit in `.heat.json` and a new date in `.lifecycle.json`. Python
// reads all three (the scorecard, the heat policy, the ranking) and writes the
// last two as well, so the shapes are recall_counter.py's, heat_policy.py's and
// lifecycle.py's. All of it is best effort.
//
// The hook's search is asked as a measurement, so these are the only records of
// it. The one Python ran as a command counted itself as a person's search, and
// moved the date of every note it found, sent or not.

const (
	ledgerRetention = 90 * 24 * time.Hour
	ledgerMaxBytes  = 25 * 1024 * 1024
	heatFile        = ".heat.json"
	lifecycleFile   = ".lifecycle.json"
)

// Why a search gave no answer: the ledger's codes. An index nobody has built is
// a failure too, since nothing was looked for.
func noAnswer(err error) string {
	switch {
	case errors.Is(err, errNoWords):
		return "no_terms"
	case errors.Is(err, errTimeSpent):
		return "budget_spent"
	case errors.Is(err, errLate):
		return "timeout"
	}
	return "failed"
}

// recordRecall adds the ledger's row for one prompt. The prompt itself is never
// written, only its hash.
func recordRecall(env hookrt.Env, prompt string, found Found, kept []recalled, drops map[string]int, tookMS float64, err error) {
	path := env.Get("AGENTM_RECALL_HISTORY")
	if path == "" {
		if env.Home() == "" {
			return
		}
		path = filepath.Join(env.Home(), ".cache", "agentm", "telemetry", "recall-history.jsonl")
	}
	now := env.Now()
	hash := sha256.Sum256([]byte(prompt))
	slugs, hits := make([]any, len(kept)), make([]any, len(kept))
	for i, h := range kept {
		slugs[i], hits[i] = h.slug, evidence(h, found.mode())
	}
	row := map[string]any{"ts": isoUTC(now), "query_hash": hex.EncodeToString(hash[:])[:16], "surface": note.SurfaceSubmit,
		"hit_slugs": slugs, "hit_count": len(kept), "hits": hits}
	if err != nil {
		row["engine"], row["no_answer"] = "none", noAnswer(err)
		if !errors.Is(err, errNoWords) {
			row["searched"] = false
		}
	} else {
		row["engine"], row["mode"], row["elapsed_ms"] = "daemon", found.mode(), int(tookMS)
		if strings.Contains(found.Note, "was not ready within") {
			row["vector_late"] = true
		}
		counts := map[string]any{}
		for why, n := range drops {
			counts[why] = n
		}
		row["drops"] = counts
	}
	if note.AppendRow(path, pytext.Dumps(row, 0)) == nil {
		pruneLedger(path, now)
	}
}

// evidence is what the ledger keeps of one hit: where it ranked and what the
// index said of it, and none of the note's own text past its title and summary.
func evidence(h recalled, mode string) map[string]any {
	r := h.hit
	out := map[string]any{"path": h.path, "slug": h.slug, "sim": 0.0, "keyword": 0, "combined": r.Score, "score": r.Score,
		"source": "daemon", "mode": mode, "rank": h.rank}
	if h.external {
		out["external"] = true
	}
	for name, v := range map[string]string{"title": r.Title, "type": r.Type, "kind": r.Kind, "summary": r.Summary,
		"status": r.Status, "lifecycle": r.Lifecycle, "project": r.Project} {
		if v != "" {
			out[name] = v
		}
	}
	if r.Importance != 0 {
		out["importance"] = r.Importance
	}
	return out
}

// isoUTC is datetime.isoformat() for a time in UTC.
func isoUTC(t time.Time) string {
	t = t.UTC().Truncate(time.Microsecond)
	if t.Nanosecond() == 0 {
		return t.Format("2006-01-02T15:04:05") + "+00:00"
	}
	return t.Format("2006-01-02T15:04:05.000000") + "+00:00"
}

// pruneLedger drops the rows past retention once the oldest is, or once the
// file is over its ceiling. The first line is the oldest, so most prompts read
// only that.
func pruneLedger(path string, now time.Time) {
	cutoff := now.Add(-ledgerRetention)
	if !ledgerIsDue(path, cutoff) {
		return
	}
	raw, err := pytext.ReadText(path)
	if err != nil {
		return
	}
	var keep strings.Builder
	dropped := false
	for _, line := range strings.Split(raw, "\n") {
		if line = pytext.Strip(line); line == "" {
			continue
		}
		if at, ok := rowTime(line); !ok || at.Before(cutoff) {
			dropped = true
			continue
		}
		keep.WriteString(line + "\n")
	}
	if dropped {
		_ = hookrt.ReplaceFile(path, keep.String())
	}
}

func ledgerIsDue(path string, cutoff time.Time) bool {
	f, err := os.Open(path)
	if err != nil {
		return false
	}
	defer f.Close()
	if fi, err := f.Stat(); err != nil || fi.Size() >= ledgerMaxBytes {
		return err == nil
	}
	first, _ := bufio.NewReader(io.LimitReader(f, 1<<20)).ReadString('\n')
	if pytext.Strip(first) == "" {
		return false
	}
	at, ok := rowTime(first)
	return !ok || at.Before(cutoff) // a torn row is dropped by the same sweep
}

// rowTime is when a ledger row was written, in either spelling the file has:
// Python's and the search's own. A time with no zone is in UTC.
func rowTime(line string) (time.Time, bool) {
	var row struct {
		TS *string `json:"ts"`
	}
	if json.Unmarshal([]byte(line), &row) != nil || row.TS == nil {
		return time.Time{}, false
	}
	for _, layout := range []string{time.RFC3339, "2006-01-02T15:04:05", "2006-01-02 15:04:05Z07:00", "2006-01-02 15:04:05", "2006-01-02"} {
		if at, err := time.Parse(layout, *row.TS); err == nil {
			return at, true
		}
	}
	return time.Time{}, false
}

// touchNotes counts a hit and stamps today on every note this prompt was sent.
// Notes in the operator's own folders are left out: the memory does not own
// them, so it keeps no score of them. Both files are written under the vault's
// lock, which a Python writer may hold. When it is not free by the deadline this
// prompt goes uncounted, because the next one is waiting on the hook.
func touchNotes(env hookrt.Env, memoryRoot string, kept []recalled, deadline time.Time) {
	kept = slices.DeleteFunc(slices.Clone(kept), func(h recalled) bool { return h.external })
	if len(kept) == 0 || hookrt.StateDir(env) == "" {
		return
	}
	for i := range kept {
		kept[i].key = vaultRel(memoryRoot, kept[i])
	}
	dir, err := vaultlock.Dir(env.Get("XDG_CACHE_HOME"), env.Home(), memoryRoot)
	if err != nil {
		return
	}
	lock, err := vaultlock.Acquire(dir, vaultlock.VaultStale, time.Until(deadline))
	if err != nil {
		return
	}
	defer lock.Release()
	today := env.Now().Format("2006-01-02")
	updateSidecar(sidecar(env, memoryRoot, heatFile), map[string]any{"version": 2, "total_sessions": 0, "entries": map[string]any{}},
		func(data, entries map[string]any) bool { return countHits(data, entries, kept, today) })
	updateSidecar(sidecar(env, memoryRoot, lifecycleFile), map[string]any{"version": 2, "entries": map[string]any{}},
		func(_, entries map[string]any) bool { return stampAccess(entries, kept, today) })
}

// vaultRel is vault_layout.vault_rel: a note's path from the vault root. The
// search's own path starts at the configured folder, which in an older setup is
// the memory root, a level further in.
func vaultRel(memoryRoot string, h recalled) string {
	resolved := func(p string) string {
		if real, err := filepath.EvalSymlinks(p); err == nil {
			return real
		}
		return p
	}
	rel, err := filepath.Rel(resolved(VaultRoots(memoryRoot)[0]), resolved(h.file))
	if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
		return h.path
	}
	return filepath.ToSlash(rel)
}

// sidecar is where one of the two files is: the state folder, or the memory
// root while a vault from before the move still has it there.
func sidecar(env hookrt.Env, memoryRoot, name string) string {
	here := filepath.Join(hookrt.StateDir(env), name)
	if old := hookrt.Under(memoryRoot, name); !hookrt.Exists(here) && hookrt.Exists(old) {
		return old
	}
	return here
}

// updateSidecar reads a file, changes it and writes it whole. A file that is
// missing or is not one of its two known shapes starts again from `fresh`; one
// that will not open is left alone.
func updateSidecar(path string, fresh map[string]any, change func(data, entries map[string]any) bool) {
	raw, err := os.ReadFile(path)
	if err != nil && !os.IsNotExist(err) {
		return
	}
	loaded, _ := pytext.Loads(raw)
	data, ok := loaded.(map[string]any)
	if ok {
		v, _ := data["version"].(json.Number)
		ok = v == "1" || v == "2"
	}
	if !ok {
		data = fresh
	}
	if data["entries"] == nil {
		data["entries"] = map[string]any{}
	}
	entries, ok := data["entries"].(map[string]any)
	if !ok || !change(data, entries) {
		return
	}
	data["version"] = 2
	_ = hookrt.ReplaceFile(path, pytext.Dumps(data, 2))
}

// countHits adds one to each note's hits, and to its days when this is its
// first today. The file's own count of days goes up once a day.
func countHits(data, entries map[string]any, kept []recalled, today string) bool {
	old, _ := data["version"].(json.Number)
	for _, h := range kept {
		entry := entryFor(entries, h.key)
		if len(entry) == 0 && old == "1" {
			entry = maps.Clone(entryFor(entries, h.slug)) // version 1 knew a note by its name
		}
		if len(entry) == 0 {
			entry = map[string]any{"hits": 0, "hit_sessions": 0}
		}
		if !addOne(entry, "hits") || (entry["last_hit"] != today && !addOne(entry, "hit_sessions")) {
			return false
		}
		entry["last_hit"] = today
		entries[h.key] = entry
	}
	if data["last_session_day"] != today {
		if !addOne(data, "total_sessions") {
			return false
		}
		data["last_session_day"] = today
	}
	return true
}

// stampAccess dates each note that ages, with a hash of its body: what finds
// the note again when it has moved. The hash leaves the header out, because
// other programs rewrite that.
func stampAccess(entries map[string]any, kept []recalled, today string) bool {
	stamped := false
	for _, h := range kept {
		if neverAges(h) {
			continue
		}
		entry := entryFor(entries, h.key)
		entry["last_access"] = today
		if text, err := pytext.ReadText(h.file); err == nil {
			if strings.HasPrefix(text, "---") {
				if _, body, ok := strings.Cut(text, "\n---"); ok {
					text = body
				}
			}
			sum := sha256.Sum256([]byte(pytext.Strip(text)))
			entry["fingerprint"] = hex.EncodeToString(sum[:])[:16]
		}
		entries[h.key] = entry
		stamped = true
	}
	return stamped
}

// neverAges is lifecycle.is_decay_exempt: a durable note, a failure's record, or
// anything in a `decisions/` folder.
func neverAges(h recalled) bool {
	return h.fm["lifecycle_tier"] == "durable" || h.fm["kind"] == "failure-incident" ||
		slices.Contains(strings.Split(h.path, "/"), "decisions")
}

// entryFor is one note's entry, empty when it has none.
func entryFor(entries map[string]any, key string) map[string]any {
	if e, ok := entries[key].(map[string]any); ok {
		return e
	}
	return map[string]any{}
}

// addOne counts up, and is false for a count that is not a whole number.
func addOne(m map[string]any, key string) bool {
	switch n := m[key].(type) {
	case nil:
		m[key] = 1
	case int:
		m[key] = n + 1
	case json.Number:
		i, err := n.Int64()
		if err != nil || i >= math.MaxInt32 {
			return false
		}
		m[key] = int(i) + 1
	default:
		return false
	}
	return true
}
