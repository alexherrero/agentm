package recallhook

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/index"
	"github.com/alexherrero/agentm/daemon/internal/note"
	"github.com/alexherrero/agentm/daemon/internal/vaultlock"
)

// What the hook leaves after an ordinary prompt is held to Python's own files in
// cmd/agentmd's golden test. These are the cases no recording has.

const noteOne = "agent/memory/semantic/one.md"

func (p *prompted) state(name string) string { return filepath.Join(p.home, "state", name) }

func (p *prompted) ledger() string {
	return filepath.Join(p.home, ".cache", "agentm", "telemetry", "recall-history.jsonl")
}

func (p *prompted) read(t *testing.T, path string) map[string]any {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	lines := strings.Split(strings.TrimSpace(string(raw)), "\n")
	if strings.HasSuffix(path, ".jsonl") {
		raw = []byte(lines[len(lines)-1]) // the newest row
	}
	var v map[string]any
	if err := json.Unmarshal(raw, &v); err != nil {
		t.Fatalf("%s: %v\n%s", path, err, raw)
	}
	return v
}

func noteIn(t *testing.T, file map[string]any, path string) map[string]any {
	t.Helper()
	e, _ := file["entries"].(map[string]any)[path].(map[string]any)
	return e
}

func TestAHeldLockCostsTheCountAndNotThePrompt(t *testing.T) {
	p := newPrompted(t)
	p.answers(p.note(t, noteOne, "One."))
	p.vars["RECALL_BUDGET_MS"] = "400"
	dir, err := vaultlock.Dir("", p.home, filepath.Join(p.vault, "agent"))
	if err != nil {
		t.Fatal(err)
	}
	held, err := vaultlock.Acquire(dir, time.Minute, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	started := time.Now()
	out, _ := p.say(t, "widget alignment")
	if took := time.Since(started); took > 1500*time.Millisecond {
		t.Errorf("waited %s for the lock", took)
	}
	if len(sentTo(out)) != 1 {
		t.Errorf("sent nothing: %q", out)
	}
	for _, name := range []string{heatFile, lifecycleFile} {
		if hookrt.Exists(p.state(name)) {
			t.Errorf("wrote %s without the lock", name)
		}
	}
	if got := p.read(t, p.ledger())["hit_count"]; got != 1.0 {
		t.Errorf("the ledger's row says %v hits", got)
	}
	held.Release()
	p.vars["RECALL_BUDGET_MS"] = "60000"
	os.RemoveAll(p.state("recall-sessions")) // or it is not sent again
	p.say(t, "widget alignment")
	if got := noteIn(t, p.read(t, p.state(heatFile)), noteOne)["hits"]; got != 1.0 {
		t.Errorf("once the lock was free: %v hits, want 1", got)
	}
	if hookrt.Exists(dir) {
		t.Error("the hook kept the lock")
	}
}

// A follow-up whose matches the session already has found something.
func TestAResentNoteIsCountedApartFromNothingFound(t *testing.T) {
	p := newPrompted(t)
	p.answers(p.note(t, noteOne, "One."))
	p.say(t, "widget alignment")
	p.say(t, "widget alignment")
	row := p.read(t, p.ledger())
	drops, _ := row["drops"].(map[string]any)
	if row["hit_count"] != 0.0 || drops["already_sent"] != 1.0 || drops["returned"] != 1.0 {
		t.Errorf("the second prompt's row: %v", row)
	}
}

func TestANotesDaysAreCountedApartFromItsHits(t *testing.T) {
	p := newPrompted(t)
	p.note(t, noteOne, "One.")
	root := filepath.Join(p.vault, "agent")
	kept := []recalled{{file: filepath.Join(p.vault, filepath.FromSlash(noteOne)), path: "memory/semantic/one.md", slug: "one",
		hit: index.Result{Path: noteOne}}}
	for i, day := range []int{17, 17, 18} {
		env := hookrt.Env{Getenv: func(k string) string { return map[string]string{"HOME": p.home, "AGENTM_STATE_DIR": p.state("")}[k] },
			Clock: func() time.Time { return june17().AddDate(0, 0, day-17) }}
		touchNotes(env, root, kept, time.Now().Add(time.Minute))
		heat := p.read(t, p.state(heatFile))
		got := strings.TrimSpace(fmt.Sprintln(noteIn(t, heat, noteOne), heat["total_sessions"], heat["last_session_day"],
			noteIn(t, p.read(t, p.state(lifecycleFile)), noteOne)["last_access"]))
		want := []string{
			"map[hit_sessions:1 hits:1 last_hit:2026-06-17] 1 2026-06-17 2026-06-17",
			"map[hit_sessions:1 hits:2 last_hit:2026-06-17] 1 2026-06-17 2026-06-17",
			"map[hit_sessions:2 hits:3 last_hit:2026-06-18] 2 2026-06-18 2026-06-18"}[i]
		if got != want {
			t.Errorf("prompt %d: %s\nwant %s", i+1, got, want)
		}
	}
}

func TestWhichNotesAreCountedAndDated(t *testing.T) {
	for _, c := range []struct {
		name, path, text string
		hits, dated      bool
	}{
		{"a memory", noteOne, "One.", true, true},
		{"a durable one", noteOne, "---\nlifecycle_tier: durable\n---\nOne.", true, false},
		{"a failure's record", noteOne, "---\nkind: failure-incident\n---\nOne.", true, false},
		{"a decision", "projects/demo/decisions/one.md", "One.", true, false},
		{"a note named like the folder", "projects/demo/decisions.md", "One.", true, true},
		{"the operator's own note", "journal/one.md", "One.", false, false},
	} {
		t.Run(c.name, func(t *testing.T) {
			p := newPrompted(t)
			p.answers(p.note(t, c.path, c.text))
			if out, _ := p.say(t, "widget alignment"); len(sentTo(out)) != 1 {
				t.Fatalf("not sent: %q", out)
			}
			if got := hookrt.Exists(p.state(heatFile)); got != c.hits {
				t.Errorf("counted: %v, want %v", got, c.hits)
			} else if got && noteIn(t, p.read(t, p.state(heatFile)), c.path) == nil {
				t.Errorf("counted under another name")
			}
			if got := hookrt.Exists(p.state(lifecycleFile)) && noteIn(t, p.read(t, p.state(lifecycleFile)), c.path) != nil; got != c.dated {
				t.Errorf("dated: %v, want %v", got, c.dated)
			}
		})
	}
}

func TestWhatASidecarAlreadyHeldIsKept(t *testing.T) {
	p := newPrompted(t)
	p.answers(p.note(t, noteOne, "One."))
	write(t, `{"version": 1, "total_sessions": 9, "last_session_day": "2026-06-17", "extra": {"a": 1.50},
		"entries": {"one": {"hits": 4, "hit_sessions": 2, "last_hit": "2026-06-01"}, "two": {"hits": 1}}}`, p.state(heatFile))
	write(t, `{"version": 2, "entries": {"projects/x.md": {"last_access": "2026-01-01", "fingerprint": "abc", "why": "é"}}}`, p.state(lifecycleFile))
	p.say(t, "widget alignment")
	heat := p.read(t, p.state(heatFile))
	if got := fmt.Sprint(noteIn(t, heat, noteOne), heat["total_sessions"], heat["version"], noteIn(t, heat, "two"), noteIn(t, heat, "one")["hits"]); got !=
		"map[hit_sessions:3 hits:5 last_hit:2026-06-17] 9 2 map[hits:1] 4" {
		t.Errorf("heat: %s", got)
	}
	if raw, _ := os.ReadFile(p.state(heatFile)); !strings.Contains(string(raw), `"a": 1.50`) {
		t.Errorf("a number was written another way:\n%s", raw)
	}
	life := p.read(t, p.state(lifecycleFile))
	if got := fmt.Sprint(noteIn(t, life, "projects/x.md"), noteIn(t, life, noteOne)["last_access"]); got !=
		"map[fingerprint:abc last_access:2026-01-01 why:é]2026-06-17" {
		t.Errorf("lifecycle: %s", got)
	}
}

// A pointer cut from the end of a long answer never reached the session.
func TestANoteWhosePointerWasCutIsNotCounted(t *testing.T) {
	p := newPrompted(t)
	var paths []string
	for i := range 5 {
		paths = append(paths, p.note(t, fmt.Sprintf("agent/memory/semantic/n%d.md", i),
			"---\ntags: ["+strings.Repeat("a tag, ", 500)+"]\n---\nBody."))
	}
	p.answers(paths...)
	out, errs := p.say(t, "widget alignment")
	sent := len(sentTo(out))
	if sent == 0 || sent == len(paths) {
		t.Fatalf("%d of %d pointers were sent, so nothing was cut", sent, len(paths))
	}
	row := p.read(t, p.ledger())
	if got := fmt.Sprint(len(p.read(t, p.state(heatFile))["entries"].(map[string]any)),
		len(p.read(t, p.state(lifecycleFile))["entries"].(map[string]any)), row["hit_count"], len(row["hits"].([]any)),
		p.read(t, p.state(deliveryFile))["injected"]); got != fmt.Sprint(sent, sent, sent, sent, sent) {
		t.Errorf("%d were sent; counted, dated, and in the two logs: %s", sent, got)
	}
	has(t, "the line", errs, fmt.Sprintf("Loaded %d relevant entries", sent))
}

func TestARowCutShortDoesNotTakeTheNextOne(t *testing.T) {
	p := newPrompted(t)
	p.answers(p.note(t, noteOne, "One."))
	write(t, `{"ts": "2026-06-17T11:00:00+00:00", "hit_count": 1}`+"\n"+`{"drops": {"alre`, p.ledger())
	write(t, `{"ts": 1, "ho`, p.state(deliveryFile))
	p.say(t, "widget alignment")
	if got := p.read(t, p.ledger())["hit_count"]; got != 1.0 {
		t.Errorf("the ledger's row says %v hits", got)
	}
	if got := p.read(t, p.state(deliveryFile))["injected"]; got != 1.0 {
		t.Errorf("the delivery row says %v", got)
	}
}

// The daemon's search and this hook date notes in one file, from two processes.
func TestTheSearchAndTheHookKeepEachOthersDates(t *testing.T) {
	p := newPrompted(t)
	t.Setenv("HOME", p.home)
	t.Setenv("USERPROFILE", p.home)
	t.Setenv("XDG_CACHE_HOME", "")
	root := filepath.Join(p.vault, "agent")
	env := hookrt.Env{Getenv: func(k string) string { return map[string]string{"HOME": p.home, "AGENTM_STATE_DIR": p.state("")}[k] }}
	const n = 40
	done := make(chan struct{})
	go func() {
		defer close(done)
		log := note.NewAccessLog(p.state(""), root)
		for i := range n {
			path := fmt.Sprintf("agent/memory/semantic/search%d.md", i)
			for end := time.Now().Add(20 * time.Second); time.Now().Before(end); { // one that finds the lock busy asks again
				log.Refresh()
				log.Record([]string{path}, time.Now())
				if _, ok := log.LastAccess(path, ""); ok {
					break
				}
			}
		}
	}()
	for i := range n {
		file := p.note(t, fmt.Sprintf("agent/memory/semantic/hook%d.md", i), "One.")
		touchNotes(env, root, []recalled{{file: filepath.Join(p.vault, filepath.FromSlash(file)), path: file, slug: "x"}}, time.Now().Add(20*time.Second))
	}
	<-done
	if got := len(p.read(t, p.state(lifecycleFile))["entries"].(map[string]any)); got != 2*n {
		t.Errorf("%d of %d dates survive", got, 2*n)
	}
}

// The vault folder can hold a sidecar and can be shared, so a link planted there
// under a name the hook might use must not be written through.
func TestAPlantedLinkIsNotWrittenThrough(t *testing.T) {
	dir := t.TempDir()
	victim, path := filepath.Join(dir, "victim"), filepath.Join(dir, heatFile)
	write(t, "mine", victim)
	if err := os.Symlink(victim, fmt.Sprintf("%s.%d.tmp", path, os.Getpid())); err != nil {
		t.Skip(err)
	}
	if err := hookrt.ReplaceFile(path, "new"); err != nil {
		t.Fatal(err)
	}
	if raw, _ := os.ReadFile(victim); string(raw) != "mine" {
		t.Errorf("wrote through the link: %q", raw)
	}
	if raw, _ := os.ReadFile(path); string(raw) != "new" {
		t.Errorf("the file holds %q", raw)
	}
}

func TestASidecarThatWillNotReadStartsAgainOrIsLeftAlone(t *testing.T) {
	for _, c := range []struct{ name, held, want string }{
		{"torn", `{"version": 2, "entr`, "1"},
		{"a shape nobody writes", `{"version": 7, "entries": {}}`, "1"},
		{"entries that are not a map", `{"version": 2, "entries": []}`, ""},
		{"a count that is not a number", `{"version": 2, "entries": {"` + noteOne + `": {"hits": "many"}}}`, ""},
	} {
		t.Run(c.name, func(t *testing.T) {
			p := newPrompted(t)
			p.answers(p.note(t, noteOne, "One."))
			write(t, c.held, p.state(heatFile))
			p.say(t, "widget alignment")
			raw, _ := os.ReadFile(p.state(heatFile))
			if c.want == "" {
				if string(raw) != c.held {
					t.Errorf("rewrote it:\n%s", raw)
				}
			} else if got := fmt.Sprint(noteIn(t, p.read(t, p.state(heatFile)), noteOne)["hits"]); got != c.want {
				t.Errorf("hits %s, want %s", got, c.want)
			}
		})
	}
}

// A vault from before the two files moved keeps them at the memory root, and
// Python still writes them there while it does.
func TestASidecarStillAtTheMemoryRootIsTheOneUsed(t *testing.T) {
	p := newPrompted(t)
	p.answers(p.note(t, noteOne, "One."))
	old := filepath.Join(p.vault, "agent", heatFile)
	write(t, `{"version": 2, "total_sessions": 3, "entries": {}}`, old)
	p.say(t, "widget alignment")
	if got := p.read(t, old)["total_sessions"]; got != 4.0 {
		t.Errorf("total_sessions %v, want 4", got)
	}
	if hookrt.Exists(p.state(heatFile)) {
		t.Error("a second one was made in the state folder")
	}
}

func TestTheLedgerSaysWhyNothingWasFound(t *testing.T) {
	for _, c := range []struct {
		name, budget, prompt, code string
		searched                   any
		search                     Search
	}{
		{"no words", "60000", "ok, do it", "no_terms", nil, nil},
		{"no time", "0", "widget alignment", "budget_spent", false, nil},
		{"too slow", "80", "widget alignment", "timeout", false, func(ctx context.Context, _ Ask) (Found, error) {
			time.Sleep(time.Second)
			return Found{}, ctx.Err()
		}},
		{"an error", "60000", "widget alignment", "failed", false,
			func(context.Context, Ask) (Found, error) { return Found{}, errors.New("not a database") }},
		{"no index", "60000", "widget alignment", "failed", false,
			func(context.Context, Ask) (Found, error) { return Found{}, ErrNoIndex }},
	} {
		t.Run(c.name, func(t *testing.T) {
			p := newPrompted(t)
			p.vars["RECALL_BUDGET_MS"], p.search = c.budget, c.search
			p.say(t, c.prompt)
			row := p.read(t, p.ledger())
			if row["engine"] != "none" || row["no_answer"] != c.code || row["searched"] != c.searched || row["hit_count"] != 0.0 || row["mode"] != nil {
				t.Errorf("%v", row)
			}
			if raw, _ := os.ReadFile(p.ledger()); strings.Contains(string(raw), "widget") || strings.Contains(string(raw), "database") {
				t.Errorf("the ledger holds text: %s", raw)
			}
		})
	}
}

func TestALateVectorIsRecordedAsOne(t *testing.T) {
	p := newPrompted(t)
	p.search = func(context.Context, Ask) (Found, error) {
		return Found{SearchOutcome: index.SearchOutcome{Note: "the query vector was not ready within 300ms"}, Documents: 1000}, nil
	}
	p.say(t, "widget alignment")
	if row := p.read(t, p.ledger()); row["vector_late"] != true || row["mode"] != "lexical" {
		t.Errorf("%v", row)
	}
}

func TestTheLedgerKeepsNinetyDays(t *testing.T) {
	const day = 24 * time.Hour
	row := func(age time.Duration, layout string) string {
		return fmt.Sprintf(`{"ts": %q, "hit_count": 1}`, june17().Add(-age).Format(layout))
	}
	py, z := "2006-01-02T15:04:05.000000+00:00", time.RFC3339
	for _, c := range []struct {
		name       string
		rows, kept []string
	}{
		{"the oldest is inside the window", []string{row(89*day, py), "torn", row(day, z)}, []string{row(89*day, py), "torn", row(day, z)}},
		{"the oldest is past it", []string{row(91*day, py), row(89*day, z), "torn", row(100*day, z), row(day, py)}, []string{row(89*day, z), row(day, py)}},
		{"the first line is torn", []string{`{"ts": "20`, row(89*day, z)}, []string{row(89*day, z)}},
	} {
		t.Run(c.name, func(t *testing.T) {
			p := newPrompted(t)
			p.answers()
			write(t, strings.Join(c.rows, "\n")+"\n", p.ledger())
			p.say(t, "widget alignment")
			raw, _ := os.ReadFile(p.ledger())
			lines := strings.Split(strings.TrimSpace(string(raw)), "\n")
			if got := strings.Join(lines[:len(lines)-1], "\n"); got != strings.Join(c.kept, "\n") {
				t.Errorf("kept\n%s\nwant\n%s", got, strings.Join(c.kept, "\n"))
			}
			if !strings.Contains(lines[len(lines)-1], `"surface": "prompt-submit"`) {
				t.Errorf("the new row is not the last: %s", lines[len(lines)-1])
			}
		})
	}
}

func TestTheLedgerNamedInTheEnvironmentIsTheOneWritten(t *testing.T) {
	p := newPrompted(t)
	p.answers()
	named := filepath.Join(p.home, "elsewhere", "rows.jsonl")
	p.vars["AGENTM_RECALL_HISTORY"] = named
	p.say(t, "widget alignment")
	if p.read(t, named)["surface"] != "prompt-submit" || hookrt.Exists(p.ledger()) {
		t.Error("the row went to the machine's own ledger")
	}
}

func TestTheTimeIsWrittenAsPythonWritesIt(t *testing.T) {
	at := time.Date(2026, 6, 17, 5, 4, 3, 0, time.FixedZone("x", -7*3600))
	for add, want := range map[time.Duration]string{0: "2026-06-17T12:04:03+00:00", 1500 * time.Nanosecond: "2026-06-17T12:04:03.000001+00:00"} {
		if got := isoUTC(at.Add(add)); got != want {
			t.Errorf("%s, want %s", got, want)
		}
	}
}
