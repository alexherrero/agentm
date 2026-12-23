package note

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/vaultlock"
)

// Decay: a memory nobody has needed in years ranks lower, and never disappears.
//
// # Why this is here rather than in Python
//
// It was in Python, and that turned out to mean it almost never ran. The curve
// lives in `lifecycle.compute_decay_score`, which is applied in exactly one
// place — `recall.query`, the in-process engine that the recall hook uses only
// as a *fallback* for when the daemon is absent, slow, or broken. The daemon
// serves the real path and had no decay at all, so a design that says "a decay
// score governs rank" was true of a code path that rarely executes.
//
// That also explains a measurement trap this arc walked into: promoting the
// stepped curve and scoring it against the gold set through the daemon would
// have reported exactly zero effect, and the null would have meant nothing.
//
// # The curve
//
// Full strength through six months of silence, half to a year, an eighth to
// three years, a sixteenth to five — and **the sixteenth is a floor, not a
// waypoint.** The curve never reaches zero, because a memory nobody has needed
// in four years is cold rather than worthless, and a floorless curve makes it
// unreachable rather than merely unlikely.
//
// # What resets the clock
//
// Only a genuine recall. A lint walk, an index rebuild or a nightly pass
// touching a file must never count, or the maintenance machinery quietly
// refreshes everything it inspects and decay stops working. The access record
// lives in the vault's `.lifecycle.json`, written by whatever served the recall;
// when a note has no record, the fallback anchor is `updated` and then
// `captured`.
//
// `updated`, not `captured`, is the right fallback: an entry substantively
// edited today is fresh regardless of when it was first written, and anchoring
// to `captured` would penalize a frequently-maintained reference for staleness
// it does not have.

// Band is one step of the curve: every note at or below Days scores Score.
//
// The JSON tags are a surface, not decoration: `agentmd decay --json` prints
// these, and the cross-arm parity test reads them.
type Band struct {
	Days  float64 `json:"days"`
	Score float64 `json:"score"`
}

// DecayFloor is what a memory scores once past the last band when the contract
// names no weight of its own. A floor, not a waypoint: the curve never reaches
// zero.
const DecayFloor = 0.0625

// defaultBands is the curve with no contract behind it. It is the curve this
// package carried as constants before the contract's `decay_*` lines were read,
// kept so a vault whose contract predates them ranks exactly as it did.
var defaultBands = []Band{
	{182, 1.0},
	{365, 0.5},
	{1095, 0.125},
	{1825, DecayFloor},
}

// curve is the live set, replaced once at boot from the contract and again
// whenever the health pass re-reads it. Held in an atomic for the reason
// dampened spaces are: four call sites parse notes and one is the self-probe,
// which has no configuration and no business acquiring one.
//
// One curve, and it is the contract's. Before this, the Go bands were constants
// here and the Python arm ran a thirty-day exponential, so the same note ranked
// two different ways depending on which arm answered, and the contract's five
// `decay_*` lines were read by nobody at all.
var curve atomic.Pointer[[]Band]

// SetDecayBands replaces the curve from the contract's `decay_*` thresholds.
//
// A day boundary that is missing or not ascending falls the whole curve back to
// the default rather than accepting a partial one: a curve read half from the
// contract and half from a constant is the drift this change exists to end, and
// it would be invisible. `floorWeight` of zero means the contract named none,
// and DecayFloor stands.
func SetDecayBands(fullDays, halfDays, eighthDays, floorDays, floorWeight float64) {
	weight := floorWeight
	if weight <= 0 {
		weight = DecayFloor
	}
	days := []float64{fullDays, halfDays, eighthDays, floorDays}
	prev := 0.0
	for _, d := range days {
		if d <= prev {
			curve.Store(nil)
			return
		}
		prev = d
	}
	bands := []Band{
		{fullDays, 1.0},
		{halfDays, 0.5},
		{eighthDays, 0.125},
		{floorDays, weight},
	}
	curve.Store(&bands)
}

// DecayBands is the curve currently in force, for the status surface and tests.
func DecayBands() []Band {
	if p := curve.Load(); p != nil {
		return append([]Band(nil), *p...)
	}
	return append([]Band(nil), defaultBands...)
}

// DecayScore maps elapsed days to a multiplier.
func DecayScore(elapsedDays float64) float64 {
	if elapsedDays < 0 {
		// A clock that went backwards — a timezone change, an NTP correction, an
		// mtime from the future on a synced mount. Treated as fresh rather than as
		// a negative age, which would otherwise read as the far side of the curve.
		return 1.0
	}
	bands := defaultBands
	if p := curve.Load(); p != nil {
		bands = *p
	}
	for _, b := range bands {
		if elapsedDays <= b.Days {
			return b.Score
		}
	}
	return bands[len(bands)-1].Score
}

// accessRecord is the shape `.lifecycle.json` carries.
type accessRecord struct {
	// Version is checked rather than ignored, because the failure mode of
	// reading an unrecognised shape is worse than reading nothing: a v2 sidecar
	// misparsed as v1 yields wrong anchors, and a wrong anchor ranks a note
	// confidently rather than declining to.
	Version int `json:"version"`
	Entries map[string]struct {
		LastAccess string `json:"last_access"`
		// Fingerprint is the note's body hash, written since version 2 so a
		// file that moves can be followed to its new path. Read here so the
		// shape round-trips; the pairing itself is the reconcile step's.
		Fingerprint string `json:"fingerprint,omitempty"`
	} `json:"entries"`
}

// The sidecar shapes this reader understands, matching `lifecycle._load_sidecar`.
//
// Version 1 keyed an entry on a note's slug — its basename, or the `slug:` in
// its frontmatter. That is not an identity: 26 keys in the live file matched
// more than one file in the vault, `progress` matching eight, so eight notes
// shared one clock and a recall of any of them read as a recall of all eight.
// Version 2 keys on the note's path from the vault root, which is the key every
// row in this index already carries.
const (
	accessRecordV1 = 1
	accessRecordV2 = 2
)

// AccessLog is the recall-access sidecar, read once and cached.
//
// A cache in the strict sense: losing it costs every note its access anchor and
// falls the whole corpus back to `updated`, which is a ranking change and not a
// data loss. It is deliberately not consulted per search — a 50KB parse on the
// hot path would be the kind of thing the capture budget exists to catch.
type AccessLog struct {
	mu sync.RWMutex
	// byKey is keyed on whatever the sidecar keys on: a path in version 2, a
	// slug in version 1. `version` says which, so a lookup knows whether the
	// slug fallback is a compatibility read or a wrong answer waiting to be
	// given.
	byKey map[string]time.Time
	// fingerprints is the body hash each entry carries, kept because this type
	// now writes the file it reads. The reader parsed the field and dropped it,
	// which was harmless while nothing here wrote; a writer that dropped it
	// would erase every fingerprint in the sidecar on its first hit, and the
	// reconcile step that follows a moved note to its new path has nothing else
	// to follow it by.
	fingerprints map[string]string
	version      int
	loaded       bool
	dirs         []string
	modTime      time.Time
}

// NewAccessLog reads the sidecar from the first of `dirs` that holds one; the
// last is the memory root, which the vault's lock is named for. The
// memory-root trims (agentm-vault plan 05) moved `.lifecycle.json` into the
// engine state directory, so a caller passes that first and the memory root
// second, and a vault on either side of the move reads the same file; an
// empty dir is skipped. A missing or unparseable file is an empty log rather
// than an error: decay still works from `updated`, and a ranking pass that
// refused to run because a cache was corrupt would be trading a small
// inaccuracy for no answer at all.
func NewAccessLog(dirs ...string) *AccessLog {
	a := &AccessLog{byKey: map[string]time.Time{}, fingerprints: map[string]string{}}
	for _, d := range dirs {
		if strings.TrimSpace(d) != "" {
			a.dirs = append(a.dirs, d)
		}
	}
	a.Refresh()
	return a
}

// SidecarPath is where the sidecar is read from: the first candidate that
// exists, else the first candidate (the engine directory, where a fresh one
// is created).
func (a *AccessLog) SidecarPath() string {
	if len(a.dirs) == 0 {
		return ""
	}
	for _, d := range a.dirs {
		p := filepath.Join(d, ".lifecycle.json")
		if _, err := os.Stat(p); err == nil {
			return p
		}
	}
	return filepath.Join(a.dirs[0], ".lifecycle.json")
}

// Refresh re-reads the sidecar when it has changed on disk.
func (a *AccessLog) Refresh() {
	info, err := os.Stat(a.SidecarPath())
	if err != nil {
		return
	}
	a.mu.RLock()
	unchanged := a.loaded && info.ModTime().Equal(a.modTime)
	a.mu.RUnlock()
	if unchanged {
		return
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	_ = a.read()
}

// read loads the sidecar, and fails only when there is one and it will not open.
// The caller holds a.mu from before the file is opened: a slower reader would
// otherwise put an older copy back over a newer one.
func (a *AccessLog) read() error {
	path := a.SidecarPath()
	info, err := os.Stat(path)
	if os.IsNotExist(err) {
		return nil
	} else if err != nil {
		return err
	}
	blob, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	var rec accessRecord
	if json.Unmarshal(blob, &rec) != nil || (rec.Version != accessRecordV1 && rec.Version != accessRecordV2) {
		return nil
	}

	parsed := make(map[string]time.Time, len(rec.Entries))
	prints := make(map[string]string, len(rec.Entries))
	for key, e := range rec.Entries {
		if t, err := time.Parse("2006-01-02", strings.TrimSpace(e.LastAccess)); err == nil {
			parsed[key] = t
		}
		if fp := strings.TrimSpace(e.Fingerprint); fp != "" {
			prints[key] = fp
		}
	}

	a.byKey = parsed
	a.fingerprints = prints
	a.version = rec.Version
	a.loaded = true
	a.modTime = info.ModTime()
	return nil
}

// LastAccess returns the recorded genuine-recall date for one note.
//
// By path, which is the note's identity. The slug is consulted only when the
// sidecar on disk is still version 1, where it is the only key there is — and
// not otherwise, because a slug lookup against a version-2 file would be a
// basename collision reintroduced by the reader.
func (a *AccessLog) LastAccess(rel, slug string) (time.Time, bool) {
	a.mu.RLock()
	defer a.mu.RUnlock()
	if t, ok := a.byKey[rel]; ok {
		return t, true
	}
	if a.version == accessRecordV1 && slug != "" {
		if t, ok := a.byKey[slug]; ok {
			return t, true
		}
	}
	return time.Time{}, false
}

// Len is how many notes carry an access record.
func (a *AccessLog) Len() int {
	a.mu.RLock()
	defer a.mu.RUnlock()
	return len(a.byKey)
}

// Record stamps today's date against each of `rels` and writes the sidecar.
//
// The Go arm read this file and never wrote it, which is why a memory used only
// over MCP aged as if unread — the design's "a surface that can write writes the
// clock" was true of the Python hooks and of nothing else.
//
// Same day, no write: the sidecar's resolution is a date, so a second recall of
// the same note on the same day changes nothing, and rewriting a 50KB file for
// every hit of every search would be a real cost for no information.
//
// Written whole and renamed into place, because a torn `.lifecycle.json` is
// every note's anchor at once. Best-effort by contract: a failure here loses an
// anchor, and refusing to answer a search because a cache could not be written
// would trade a ranking inaccuracy for no answer at all.
//
// The prompt hook and Python write this file too, so it is read again and
// written under the vault's lock: without it, whoever renamed last dropped the
// other's dates. A lock that is not free within recordWait costs this search its
// dates, and the note's next search today stamps them.
//
// A version-1 sidecar is upgraded on first write rather than appended to: its
// keys are slugs, 26 of which matched more than one file, and adding path keys
// beside them would leave a file that is two schemas at once.
func (a *AccessLog) Record(rels []string, now time.Time) {
	if len(rels) == 0 {
		return
	}
	path := a.SidecarPath()
	if path == "" {
		return
	}
	day := now.UTC().Truncate(24 * time.Hour)
	if !a.anyBefore(rels, day) {
		return
	}
	home, _ := os.UserHomeDir()
	dir, err := vaultlock.Dir(os.Getenv("XDG_CACHE_HOME"), home, a.dirs[len(a.dirs)-1])
	if err != nil {
		return
	}
	lock, err := vaultlock.Acquire(dir, vaultlock.VaultStale, recordWait)
	if err != nil {
		return
	}
	defer lock.Release()

	a.mu.Lock()
	defer a.mu.Unlock()
	if a.read() != nil {
		return // what it holds would be lost
	}
	before := map[string]time.Time{}
	for _, rel := range rels {
		rel = strings.TrimSpace(rel)
		if rel == "" {
			continue
		}
		if prev, ok := a.byKey[rel]; !ok || prev.Before(day) {
			before[rel] = prev
			a.byKey[rel] = day
		}
	}
	if len(before) == 0 || a.write(path) == nil {
		return
	}
	// Not on disk, so not here either, or no search would try again today.
	for rel, prev := range before {
		if prev.IsZero() {
			delete(a.byKey, rel)
		} else {
			a.byKey[rel] = prev
		}
	}
}

// write saves the dates, whole. The caller holds a.mu and the vault's lock.
func (a *AccessLog) write(path string) error {
	out := accessRecord{Version: accessRecordV2}
	out.Entries = make(map[string]struct {
		LastAccess  string `json:"last_access"`
		Fingerprint string `json:"fingerprint,omitempty"`
	}, len(a.byKey))
	for k, t := range a.byKey {
		e := out.Entries[k]
		e.LastAccess = t.UTC().Format("2006-01-02")
		e.Fingerprint = a.fingerprints[k]
		out.Entries[k] = e
	}
	blob, err := json.MarshalIndent(out, "", "  ")
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, append(blob, '\n'), 0o644); err != nil {
		return err
	}
	if err := os.Rename(tmp, path); err != nil {
		_ = os.Remove(tmp)
		return err
	}
	a.version = accessRecordV2
	a.loaded = true
	// The write is ours, so the next Refresh must not read it back as a change
	// somebody else made and discard the in-memory map for a re-parse.
	if info, err := os.Stat(path); err == nil {
		a.modTime = info.ModTime()
	}
	return nil
}

// recordWait is how long a search's answer is held for the lock. A writer has it
// for a few milliseconds.
const recordWait = 100 * time.Millisecond

// anyBefore is whether any of the notes was last read before this day.
func (a *AccessLog) anyBefore(rels []string, day time.Time) bool {
	a.mu.RLock()
	defer a.mu.RUnlock()
	for _, rel := range rels {
		if rel = strings.TrimSpace(rel); rel == "" {
			continue
		}
		if prev, ok := a.byKey[rel]; !ok || prev.Before(day) {
			return true
		}
	}
	return false
}

// ElapsedDays resolves a note's age by the anchor chain the design specifies:
// genuine recall first, then `updated`, then `captured`. Returns false when no
// anchor resolves, which callers treat as no basis to decay rather than as
// maximum age.
func ElapsedDays(log *AccessLog, rel, slug, updated, created, captured, capturedSrc string,
	now time.Time) (float64, bool) {
	var anchor time.Time
	if log != nil {
		if t, ok := log.LastAccess(rel, slug); ok {
			anchor = t
		}
	}
	if anchor.IsZero() {
		anchor = parseAnchor(updated)
	}
	// `created` is where the Python chain ends, and on this corpus it is the rung
	// that matters: 69.7% of notes carry it and 7.6% carry `updated`. A chain
	// that stops at `updated` leaves seven notes in ten with no age at all.
	if anchor.IsZero() {
		anchor = parseAnchor(created)
	}
	// `captured` only when the note said so itself. It falls back to the
	// filesystem, and mtime is the one anchor this corpus cannot use: the
	// type-collapse migration rewrote 9,899 notes' frontmatter in an afternoon,
	// which would make every one of them look freshly updated to a curve reading
	// the filesystem — and, worse, make the handful it missed look uniquely old.
	if anchor.IsZero() && strings.HasPrefix(capturedSrc, "frontmatter:") {
		anchor = parseAnchor(captured)
	}
	if anchor.IsZero() {
		// No basis to compute an age. Fresh rather than ancient: a note with no
		// date is a note nothing is known about, and the safe direction is to
		// leave its rank alone.
		return 0, false
	}
	return now.Sub(anchor).Hours() / 24, true
}

// parseAnchor accepts the two shapes the corpus writes: a bare date, and an
// RFC3339 timestamp.
func parseAnchor(s string) time.Time {
	s = strings.TrimSpace(s)
	if s == "" {
		return time.Time{}
	}
	for _, layout := range []string{time.RFC3339, "2006-01-02T15:04:05Z", "2006-01-02"} {
		if t, err := time.Parse(layout, s); err == nil {
			return t
		}
	}
	if len(s) >= 10 {
		if t, err := time.Parse("2006-01-02", s[:10]); err == nil {
			return t
		}
	}
	return time.Time{}
}

// IsDecayExempt reports whether a note never ages.
//
// One flag, set at index time by `isDurable`, which is where the four routes
// into durability are read — see classify.go. This is a lookup on the search hot
// path rather than a re-derivation, for the same reason the class penalties are.
func IsDecayExempt(flags []string) bool {
	for _, f := range flags {
		if f == ClassDurable {
			return true
		}
	}
	return false
}
