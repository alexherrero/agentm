package dreaming

// A reviewed manifest of in-place rewrites, made through the journal (task 178).
//
// The one-time cleanups of the AgentKV rulings' Plan C — a session's second
// trace folded into its first, an article's chunk notes and an idea card's
// semantic copies superseded — are planned in Python, where the trace, ingest
// and idea code live. They still have to leave the record the night leaves:
// an intent journaled before each write, a lifecycle line for each supersede,
// a skip rather than a clobber when a note changed under the plan. So the
// plan is written as a manifest, the operator can read it, and this command
// makes it: every act names a note, the sha256 of the bytes the plan read,
// and the bytes to write in their place.
//
// It is all or nothing before the first write. A manifest one of whose notes
// changed since it was planned, or has gone, is refused whole: its acts were
// reviewed together, and half of a fold is not what anyone read. A note that
// already holds its planned bytes has not changed in that sense: a run that was
// interrupted is finished by running the same list again.
//
// It writes only `.md` notes inside the vault and outside every dot-folder,
// judged both by the path as written and by where its links lead.

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"syscall"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/config"
)

// Manifest is the plan a one-time pass wrote.
type Manifest struct {
	// Job names the pass in the journal (`manifest-<name>` by convention).
	Job    string        `json:"job"`
	Reason string        `json:"reason,omitempty"`
	Acts   []ManifestAct `json:"acts"`
}

// ManifestAct is one rewrite of a note in place.
type ManifestAct struct {
	// Rel is relative to the memory root; `../` reaches the rest of the vault
	// (an idea card in `personal/ideas/`), and nothing may reach past it.
	Rel     string `json:"rel"`
	Before  string `json:"before_sha256"`
	After   string `json:"after"`
	Summary string `json:"summary,omitempty"`
	// From and To are the note's lifecycle state before and after, when the
	// act moves it on the axis (a supersede); they become the lifecycle
	// journal's line, the same as the night's own transitions.
	From string `json:"from,omitempty"`
	To   string `json:"to,omitempty"`
	// Needs is the Rel of an earlier act this one depends on: when that note is
	// skipped at its write, this one is skipped with it.
	Needs string `json:"needs,omitempty"`
}

// ManifestResult is what a check or an application found.
type ManifestResult struct {
	Mode    string   `json:"mode"`
	Job     string   `json:"job"`
	Acts    int      `json:"acts"`
	Ready   int      `json:"ready"`
	Changed []string `json:"changed,omitempty"`
	Missing []string `json:"missing,omitempty"`
	Refused []string `json:"refused,omitempty"`
	Pending int      `json:"pending,omitempty"`
	RunID   string   `json:"run_id,omitempty"`
	Applied int      `json:"applied"`
	Skipped int      `json:"skipped"`
	Resumed int      `json:"resumed"`
	// Done counts the notes that already held their planned bytes.
	Done int `json:"done"`
	// SkippedNotes are the notes that changed between the check and their
	// write, and the ones that needed them, as the manifest names them.
	SkippedNotes []string `json:"skipped_notes,omitempty"`
}

// ApplyManifestOptions carries the run's switches.
type ApplyManifestOptions struct {
	Apply    bool
	Now      time.Time
	LockWait time.Duration
	RunID    string
	// BeforeWrite, when set, is a test's stand-in for a hand edit between the
	// check and a note's write.
	BeforeWrite func(rel string)
}

// ErrManifestNotReady is a manifest refused before its first write: a note
// changed since it was planned, has gone, or lies outside the vault.
var ErrManifestNotReady = errors.New("the manifest is not ready to apply; nothing was written")

var manifestJob = regexp.MustCompile(`^[a-z0-9][a-z0-9-]{0,63}$`)

// LoadManifest reads a manifest file.
func LoadManifest(path string) (Manifest, error) {
	var m Manifest
	raw, err := os.ReadFile(path)
	if err != nil {
		return m, err
	}
	if err := json.Unmarshal(raw, &m); err != nil {
		return m, fmt.Errorf("%s: %w", path, err)
	}
	return m, nil
}

// checkManifest reads every act's note against the plan. It writes nothing.
func checkManifest(root string, m Manifest, res *ManifestResult) map[int][]byte {
	current := map[int][]byte{}
	vault, realVault := vaultDirs(root)
	var named []os.FileInfo
	if !manifestJob.MatchString(m.Job) {
		res.Refused = append(res.Refused, fmt.Sprintf("job %q is not a lower-case name", m.Job))
	}
	for i, a := range m.Acts {
		abs := filepath.Clean(filepath.Join(root, filepath.FromSlash(a.Rel)))
		inVault, within := relWithin(vault, abs)
		switch {
		case a.Rel == "" || filepath.IsAbs(filepath.FromSlash(a.Rel)) || strings.HasPrefix(a.Rel, "/") ||
			strings.HasPrefix(a.Rel, `\`) || filepath.VolumeName(filepath.FromSlash(a.Rel)) != "" || !within:
			res.Refused = append(res.Refused, a.Rel+": outside the vault")
			continue
		case hasDotPart(a.Rel) || hasDotPart(inVault) || !strings.HasSuffix(abs, ".md"):
			res.Refused = append(res.Refused, a.Rel+": not a note")
			continue
		case a.After == "":
			res.Refused = append(res.Refused, a.Rel+": no bytes to write")
			continue
		}
		// A write renames a file over the path, which would replace a link with a
		// plain note and leave the one it names as it was.
		if isLink(abs) {
			res.Refused = append(res.Refused, a.Rel+": not a note")
			continue
		}
		// And it writes through a temporary name, following any link there.
		if isLink(abs + tmpSuffix) {
			res.Refused = append(res.Refused, a.Rel+": a link at its temporary file's name")
			continue
		}
		resolved, err := filepath.EvalSymlinks(abs)
		if os.IsNotExist(err) {
			res.Missing = append(res.Missing, a.Rel)
			continue
		}
		if err != nil {
			res.Refused = append(res.Refused, a.Rel+": "+err.Error())
			continue
		}
		if inReal, ok := relWithin(realVault, resolved); !ok {
			res.Refused = append(res.Refused, a.Rel+": outside the vault")
			continue
		} else if hasDotPart(inReal) || !strings.HasSuffix(resolved, ".md") {
			res.Refused = append(res.Refused, a.Rel+": not a note")
			continue
		}
		// One file under two spellings: a disk that ignores case, or a link.
		info, err := os.Stat(resolved)
		if err != nil {
			res.Refused = append(res.Refused, a.Rel+": "+err.Error())
			continue
		}
		if slices.ContainsFunc(named, func(other os.FileInfo) bool { return os.SameFile(info, other) }) {
			res.Refused = append(res.Refused, a.Rel+": named twice")
			continue
		}
		named = append(named, info)
		cur, err := os.ReadFile(abs)
		switch {
		case os.IsNotExist(err):
			res.Missing = append(res.Missing, a.Rel)
		case err != nil:
			res.Refused = append(res.Refused, a.Rel+": "+err.Error())
		case Hash(cur) == a.Before:
			current[i] = cur
			res.Ready++
		case Hash(cur) == Hash([]byte(a.After)):
			res.Done++
		default:
			res.Changed = append(res.Changed, a.Rel)
		}
	}
	return current
}

// vaultDirs is the vault that holds the memory root, as written and with its
// links resolved.
func vaultDirs(root string) (vault, realVault string) {
	vault = filepath.Clean(vaultRootOf(root))
	realVault, err := filepath.EvalSymlinks(vault)
	if err != nil {
		realVault = vault
	}
	return vault, realVault
}

// checkReplay refuses a journaled path whose write would leave the vault or go
// through a link. It asks less than a new list is asked: other jobs journal
// hidden files and files that are not notes.
func checkReplay(root, rel string) error {
	vault, realVault := vaultDirs(root)
	abs := filepath.Join(root, filepath.FromSlash(rel))
	if _, ok := relWithin(vault, abs); !ok {
		return errors.New("outside the vault")
	}
	if isLink(abs) || isLink(abs+tmpSuffix) {
		return errors.New("a link is at it or at its temporary file's name")
	}
	// A path not made yet lands where its nearest folder that exists does.
	there := abs
	for {
		_, err := os.Lstat(there)
		if err == nil {
			break
		}
		// ENOTDIR: something that is no folder sits where one should be.
		if !os.IsNotExist(err) && !errors.Is(err, syscall.ENOTDIR) {
			return err
		}
		there = filepath.Dir(there)
	}
	resolved, err := filepath.EvalSymlinks(there)
	if err != nil {
		return err
	}
	if _, ok := relWithin(realVault, resolved); !ok {
		return errors.New("outside the vault")
	}
	// What is above a path not made yet is a folder, or a file nothing can be
	// written through, which the replay skips. A Windows junction is neither
	// here, and EvalSymlinks leaves it unresolved, so where it leads is unknown.
	// A note that exists is not asked: a cloud drive can report it irregular.
	if there != abs {
		info, err := os.Lstat(resolved)
		if err != nil || !info.IsDir() && !info.Mode().IsRegular() {
			return errors.New("what is above it is neither a folder nor a file")
		}
	}
	return nil
}

// relWithin is path relative to dir, and false when it lands outside.
func relWithin(dir, path string) (string, bool) {
	rel, err := filepath.Rel(dir, path)
	if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
		return "", false
	}
	return rel, true
}

// tmpSuffix is what writeAtomic adds to a note's name for the file it writes
// before renaming it into place.
const tmpSuffix = ".dreaming.tmp"

func isLink(path string) bool {
	info, err := os.Lstat(path)
	return err == nil && info.Mode()&os.ModeSymlink != 0
}

// hasDotPart reports a folder or file name that starts with a dot: git's,
// Obsidian's, or any other hidden one.
func hasDotPart(path string) bool {
	return slices.ContainsFunc(strings.Split(filepath.ToSlash(path), "/"), func(part string) bool {
		return part != "." && part != ".." && strings.HasPrefix(part, ".")
	})
}

// settle finishes the intents a stopped run left journaled and closes that run.
// It checks every path they write first, and replays none of them when one
// fails, so the journal still owes them all.
func settle(journal *Journal, root, runID string, pending []Entry, now time.Time) (int, error) {
	for _, e := range pending {
		for _, rel := range []string{e.Rel, e.To} {
			if rel == "" {
				continue
			}
			if err := checkReplay(root, rel); err != nil {
				return 0, fmt.Errorf("%s: %w; the stopped run was left as it was", rel, err)
			}
		}
	}
	settled := 0
	for _, e := range pending {
		if _, err := journal.Resolve(root, e, now); err != nil {
			return settled, err
		}
		settled++
	}
	return settled, journal.Append(Entry{Kind: KindRunDone, RunID: runID, TS: now,
		Outcome: fmt.Sprintf("resumed: %d intent(s) settled", len(pending))})
}

// SettleUnfinished finishes what a stopped run left journaled, under the pass's
// own lock. A pass that plans from the notes calls it before it reads them:
// settled only inside ApplyManifest, the old writes change notes the new plan
// was already made from, and the whole list is refused.
func SettleUnfinished(cfg *config.Config, now time.Time) error {
	lock, err := Acquire(SingletonLockDir(cfg.EngineStateDir), 30*time.Second, 2*time.Second)
	if err != nil {
		var held *ErrHeld
		if errors.As(err, &held) {
			return ErrRefused
		}
		return err
	}
	defer lock.Release()
	journal, err := OpenJournal(cfg.EngineStateDir)
	if err != nil {
		return err
	}
	entries, err := journal.Read()
	if err != nil {
		return err
	}
	runID, pending := Unfinished(entries)
	if runID == "" {
		return nil
	}
	_, err = settle(journal, filepath.Join(cfg.VaultPath, filepath.FromSlash(cfg.MemoryRoot)), runID, pending, now)
	return err
}

// ApplyManifest checks a manifest and, with Apply, makes it through the
// journal under the pass's own lock, after settling anything a crashed pass
// left half-done. Without Apply it writes nothing at all.
func ApplyManifest(cfg *config.Config, m Manifest, opt ApplyManifestOptions) (ManifestResult, error) {
	now := opt.Now
	if now.IsZero() {
		now = time.Now().UTC()
	}
	if opt.LockWait <= 0 {
		opt.LockWait = 2 * time.Second
	}
	res := ManifestResult{Mode: "check", Job: m.Job, Acts: len(m.Acts)}
	if opt.Apply {
		res.Mode = "apply"
	}
	root := filepath.Join(cfg.VaultPath, filepath.FromSlash(cfg.MemoryRoot))
	lock, err := Acquire(SingletonLockDir(cfg.EngineStateDir), 30*time.Second, opt.LockWait)
	if err != nil {
		var held *ErrHeld
		if errors.As(err, &held) {
			return res, ErrRefused
		}
		return res, err
	}
	defer lock.Release()
	journal, err := OpenJournal(cfg.EngineStateDir)
	if err != nil {
		return res, err
	}
	entries, err := journal.Read()
	if err != nil {
		return res, err
	}
	runID, pending := Unfinished(entries)
	if !opt.Apply {
		res.Pending = len(pending)
	} else if runID != "" {
		if res.Resumed, err = settle(journal, root, runID, pending, now); err != nil {
			return res, err
		}
	}
	current := checkManifest(root, m, &res)
	if len(res.Refused)+len(res.Changed)+len(res.Missing) > 0 {
		if opt.Apply {
			return res, ErrManifestNotReady
		}
		return res, nil
	}
	if !opt.Apply {
		return res, nil
	}
	newRun := opt.RunID
	if newRun == "" {
		newRun = newRunID(now)
	}
	res.RunID = newRun
	if err := journal.Append(Entry{Kind: KindRunStart, RunID: newRun, TS: now, Mode: "apply"}); err != nil {
		return res, err
	}
	var rep Report
	for i, a := range m.Acts {
		before, ready := current[i]
		if !ready {
			continue // it already holds its planned bytes
		}
		in := Intent{Job: m.Job, Rel: filepath.ToSlash(filepath.Clean(filepath.FromSlash(a.Rel))),
			Before: before, After: []byte(a.After), Summary: a.Summary}
		if a.From != "" || a.To != "" {
			reason := a.Summary
			if reason == "" {
				reason = m.Reason
			}
			in.Meta = map[string]string{"from": a.From, "to": a.To, "reason": reason}
		}
		if a.Needs != "" && slices.Contains(res.SkippedNotes, a.Needs) {
			rep.Skipped++
			res.SkippedNotes = append(res.SkippedNotes, a.Rel)
			continue
		}
		if opt.BeforeWrite != nil {
			opt.BeforeWrite(a.Rel)
		}
		written, err := commitOne(journal, root, newRun, in, now, &rep)
		if err != nil {
			return res, err
		}
		if !written {
			res.SkippedNotes = append(res.SkippedNotes, a.Rel)
		}
	}
	res.Applied, res.Skipped = rep.Applied, rep.Skipped
	err = journal.Append(Entry{Kind: KindRunDone, RunID: newRun, TS: now,
		Outcome: fmt.Sprintf("%s: %d act(s), %d applied, %d skipped, %d done before", m.Job, len(m.Acts),
			rep.Applied, rep.Skipped, res.Done)})
	return res, err
}
