package recallhook

import (
	"fmt"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookgolden"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

var briefNow = time.Date(2026, 6, 1, 12, 0, 0, 0, time.UTC)

func write(t *testing.T, body string, path ...string) string {
	t.Helper()
	p := filepath.Join(path...)
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
		t.Fatal(err)
	}
	return p
}

// brief is a scratch vault with its own engine state.
type brief struct {
	t            *testing.T
	vault, state string
}

func newBrief(t *testing.T) brief {
	return brief{t, filepath.Join(t.TempDir(), "vault"), filepath.Join(t.TempDir(), "state")}
}

func (b brief) env() hookrt.Env {
	vars := map[string]string{"AGENTM_STATE_DIR": b.state}
	return hookrt.Env{Getenv: func(k string) string { return vars[k] }}
}

func (b brief) at(hours float64) string {
	return briefing(b.env(), b.vault, briefNow.Add(time.Duration(hours*float64(time.Hour))))
}

func (b brief) note(class, name, field string) string {
	b.t.Helper()
	return write(b.t, "---\nkind: reference\n"+field+"\n---\n\nbody\n", b.vault, "memory", class, name)
}

// pile adds notes from..to-1, each waiting for a judgment.
func (b brief) pile(from, to int) {
	for i := from; i < to; i++ {
		b.note("semantic", fmt.Sprintf("w%d.md", i), "status: unfiled")
	}
}

func (b brief) settings(lines string) {
	write(b.t, "# Settings\n\nprose = 1\n\n```\ninbox_threshold = 99\n```\n\n```settings\n"+lines+"\n```\n",
		b.vault, "projects", "agentm", "desk", configFileName)
}

func (b brief) says(hours float64, want string) {
	b.t.Helper()
	got := b.at(hours)
	if want == "" && got != "" || !strings.Contains(got, want) {
		b.t.Fatalf("at %vh: got %q, want %q", hours, got, want)
	}
}

func (b brief) shown() map[string]any {
	_, _, shown := readState(filepath.Join(b.state, stateFileName))
	return shown
}

func TestTheBriefingCountsWhatWaits(t *testing.T) {
	b := newBrief(t)
	count := func(want int, why string) {
		t.Helper()
		if n := countWaiting(b.vault); n != want {
			t.Fatalf("%s: counted %d, want %d", why, n, want)
		}
	}
	count(0, "an empty vault")
	b.note("semantic", "a.md", "status: unfiled")
	b.note("procedural", "b.md", "filing_confidence: low")
	b.note("entities", "c.md", "review_flags: [stale, near-duplicate]")
	b.note("mocs", "d.md", "review_flags: 'update-candidate'")
	count(4, "each way a note waits, in any class folder")
	b.note("semantic", "settled.md", "status: active")
	b.note("semantic", "flag.md", "review_flags: [stale]")
	b.note("semantic", "gone.md", "status: unfiled\nlifecycle: superseded")
	b.note("semantic", "old.md", "status: unfiled\nlifecycle: archived")
	b.note("semantic", "_index.md", "status: unfiled")
	b.note("semantic", "needs-review.md", "status: unfiled")
	b.note("semantic", "deep.md", "nested:\n  status: unfiled")
	b.note("semantic", "again.md", "status: active\nstatus: unfiled")
	write(t, "---\nstatus: unfiled\nno closing line\n", b.vault, "memory", "semantic", "open.md")
	// The staging folder retired with filing v2, the rest with their features.
	b.note("_inbox", "e.md", "status: unfiled")
	b.note(filepath.Join("semantic", "sub"), "f.md", "status: unfiled")
	count(4, "notes that do not wait")
}

// Skill discovery, the idea incubator and the hand-kept idea ledger retired.
// What they left on disk, in every shape their signals counted, says nothing.
func TestRetiredSignalsStaySilent(t *testing.T) {
	b := newBrief(t)
	b.pile(0, 10)
	list := filepath.Join(b.vault, "projects", "agentm", "_skill-watchlist", "src")
	write(t, "---\nstatus: pending-review\nevaluator_classification: HIGH\n---\nb\n", list, "high.md")
	write(t, "---\nstatus: promoted\npromoted_at: 2020-01-01T00:00:00Z\n---\nb\n", list, "old.md")
	write(t, "{}", b.state, "skill-discovery-cache", "adapt-state", "src", "p1.json")
	write(t, "x", b.vault, "_idea-incubator", "an-idea", "x.md")
	write(t, strings.Repeat("## 2020-01-01: Recurring idea\nb\n\n", 3), b.vault, "Ideas.md")
	if got, want := b.at(0), "# MemoryVault — pending\n- 10 inbox entries to sort\n"; got != want {
		t.Fatalf("got %q, want %q", got, want)
	}
}

func TestTheBriefingShowsAChangeOnce(t *testing.T) {
	b := newBrief(t)
	b.pile(0, 10)
	b.says(0, "10 inbox entries")
	if got := fmt.Sprint(b.shown()); got != "map[inbox:10]" {
		t.Fatalf("recorded %s", got)
	}
	b.says(24, "") // the same number, past the cooldown
	b.pile(10, 11)
	b.says(2, "") // changed, inside the cooldown
	b.says(24, "11 inbox entries")
}

// After a pile clears, the same number again is news and not a repeat.
func TestAClearedPileThatRefillsIsShown(t *testing.T) {
	b := newBrief(t)
	b.pile(0, 10)
	b.says(0, "10 inbox entries")
	if err := os.RemoveAll(filepath.Join(b.vault, "memory", "semantic")); err != nil {
		t.Fatal(err)
	}
	b.says(1, "") // recorded inside the cooldown
	if shown := b.shown(); len(shown) != 0 {
		t.Fatalf("the cleared pile is still recorded: %v", shown)
	}
	b.pile(20, 30)
	b.says(24, "10 inbox entries")
}

func TestNothingPendingWritesNothing(t *testing.T) {
	b := newBrief(t)
	b.pile(0, 9) // one below the threshold
	b.says(0, "")
	if hookrt.Exists(b.state) {
		t.Fatal("a start with nothing to say wrote a state file")
	}
}

func TestAnOldRecordOfRetiredSignals(t *testing.T) {
	record := func(b brief, shown string) {
		write(t, `{"last_fire": {"briefing": "2026-05-31T12:00:00+00:00", "phase": "x"}, "last_shown": `+shown+`, "kept": 1.50}`,
			b.state, stateFileName)
	}
	b := newBrief(t)
	b.pile(0, 10)
	record(b, `{"inbox": 10, "watchlist_high": 1, "staged_adapt": 187}`)
	b.says(0, "") // the retired keys alone are not a change
	b.pile(10, 11)
	b.says(0, "11 inbox entries")
	body, err := os.ReadFile(filepath.Join(b.state, stateFileName))
	if err != nil {
		t.Fatal(err)
	}
	for _, keep := range []string{`"kept": 1.50`, `"phase": "x"`} { // another writer's
		if !strings.Contains(string(body), keep) {
			t.Errorf("the shared record lost %s:\n%s", keep, body)
		}
	}

	empty := newBrief(t)
	record(empty, `{"staged_adapt": 187}`)
	empty.says(0, "")
	if shown := empty.shown(); len(shown) != 0 {
		t.Fatalf("still recorded: %v", shown)
	}
}

func TestTheBriefingSettings(t *testing.T) {
	b := newBrief(t)
	b.pile(0, 1)
	b.settings("inbox_threshold = 1  # low\nbriefing_cooldown_hours: 0\nenable_idle_chain = true")
	b.says(0, "- 1 inbox entry to sort\n")
	b.pile(1, 2)
	b.says(0, "2 inbox entries") // no cooldown
	b.pile(2, 3)
	b.settings("inbox_threshold = 1\nenable_briefing = false")
	b.says(48, "")

	for lines, want := range map[string]briefingConfig{
		"":                                  {true, 10, 8},
		"inbox_threshold = lots":            {true, 10, 8},
		"# inbox_threshold = 3":             {true, 10, 8},
		"enable_briefing = Yes":             {true, 10, 8},
		"enable_briefing = maybe":           {false, 10, 8},
		"inbox_threshold=1_2\n retired = 2": {true, 12, 8},
	} {
		b.settings(lines)
		if got := readBriefingConfig(b.vault); got != want {
			t.Errorf("%q: %+v, want %+v", lines, got, want)
		}
	}
}

// The briefing reads the vault and puts no file of its own there.
func TestTheBriefingWritesNothingIntoTheVault(t *testing.T) {
	b := newBrief(t)
	b.pile(0, 10)
	before := hookgolden.FilesUnder(t, b.vault)
	b.says(0, "10 inbox entries")
	if after := hookgolden.FilesUnder(t, b.vault); !maps.Equal(before, after) {
		t.Fatalf("the vault holds %v", slices.Sorted(maps.Keys(after)))
	}
}

// A record that cannot be written would show the same line at every start.
func TestABriefingItCannotRecordIsNotShown(t *testing.T) {
	b := newBrief(t)
	b.pile(0, 10)
	write(t, "a file where the state folder should be", b.state)
	b.says(0, "")
}

func TestParseISO(t *testing.T) {
	want := time.Date(2026, 6, 1, 12, 0, 0, 0, time.UTC)
	for _, s := range []string{"2026-06-01T12:00:00+00:00", "2026-06-01T12:00:00Z", "2026-06-01T12:00:00",
		"2026-06-01 12:00:00", "2026-06-01T12:00", "2026-06-01T08:00:00-04:00", "2026-06-01T12:00:00.000000+00:00"} {
		if got, ok := pytext.ParseTime(s); !ok || !got.Equal(want) {
			t.Errorf("%q read as %v, %v", s, got, ok)
		}
	}
	for _, v := range []any{"", "yesterday", nil, 5} {
		if _, ok := pytext.ParseTime(v); ok {
			t.Errorf("%v read as a time", v)
		}
	}
	if got := pytext.FormatTime(want.Add(1500 * time.Microsecond)); got != "2026-06-01T12:00:00.001500+00:00" {
		t.Errorf("wrote %s", got)
	}
}
