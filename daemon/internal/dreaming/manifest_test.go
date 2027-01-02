package dreaming

import (
	"bufio"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/config"
)

// manifestVault is a nested vault: <tmp>/vault/.obsidian marks the vault root,
// <tmp>/vault/agent is the memory root.
func manifestVault(t *testing.T) (root string) {
	t.Helper()
	vault := filepath.Join(t.TempDir(), "vault")
	root = filepath.Join(vault, "agent")
	for _, d := range []string{".obsidian", "agent/memory/episodic", "personal/ideas"} {
		if err := os.MkdirAll(filepath.Join(vault, d), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	return root
}

func supersedeAct(t *testing.T, root, rel, to string) ManifestAct {
	t.Helper()
	cur, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(rel)))
	if err != nil {
		t.Fatal(err)
	}
	after := strings.Replace(string(cur), "lifecycle: active\n", "lifecycle: superseded\nsuperseded_by: "+to+"\n", 1)
	return ManifestAct{Rel: rel, Before: Hash(cur), After: after, Summary: "folded into " + to,
		From: "active", To: "superseded"}
}

const traceBody = "---\ntitle: \"yes\"\nkind: session-trace\nstatus: active\nlifecycle: active\n---\n\n## Asked\n\nyes\n"

func TestAManifestThatIsCheckedWritesNothing(t *testing.T) {
	root := manifestVault(t)
	writeAt(t, root, "memory/episodic/b.md", traceBody)
	cfg := moverConfig(t, root)
	m := Manifest{Job: "manifest-traces", Acts: []ManifestAct{supersedeAct(t, root, "memory/episodic/b.md", "memory/episodic/a.md")}}
	res, err := ApplyManifest(cfg, m, ApplyManifestOptions{Now: taskNow})
	if err != nil {
		t.Fatal(err)
	}
	if res.Mode != "check" || res.Ready != 1 || res.Applied != 0 {
		t.Errorf("check: %+v", res)
	}
	got, _ := os.ReadFile(filepath.Join(root, "memory/episodic/b.md"))
	if string(got) != traceBody {
		t.Errorf("a check rewrote the note:\n%s", got)
	}
	if _, err := os.Stat(filepath.Join(cfg.EngineStateDir, "dreaming", "journal.jsonl")); err == nil {
		if raw, _ := os.ReadFile(filepath.Join(cfg.EngineStateDir, "dreaming", "journal.jsonl")); len(raw) > 0 {
			t.Errorf("a check journaled something:\n%s", raw)
		}
	}
}

func TestAnAppliedManifestIsJournaledAndReachesTheLifecycleJournal(t *testing.T) {
	root := manifestVault(t)
	writeAt(t, root, "memory/episodic/b.md", traceBody)
	writeAt(t, root, "../personal/ideas/card.md", "---\ntype: idea\n---\nAn idea.\n")
	cfg := moverConfig(t, root)
	card := "../personal/ideas/card.md"
	cardBefore, _ := os.ReadFile(filepath.Join(root, card))
	m := Manifest{Job: "manifest-traces", Acts: []ManifestAct{
		supersedeAct(t, root, "memory/episodic/b.md", "memory/episodic/a.md"),
		{Rel: card, Before: Hash(cardBefore), After: string(cardBefore) + "\n## Added by capture\n\nMore.\n"},
	}}
	res, err := ApplyManifest(cfg, m, ApplyManifestOptions{Now: taskNow, Apply: true, RunID: "run-m"})
	if err != nil {
		t.Fatal(err)
	}
	if res.Applied != 2 || res.Skipped != 0 {
		t.Fatalf("applied %d skipped %d", res.Applied, res.Skipped)
	}
	got, _ := os.ReadFile(filepath.Join(root, "memory/episodic/b.md"))
	if !strings.Contains(string(got), "superseded_by: memory/episodic/a.md") {
		t.Errorf("the supersede was not written:\n%s", got)
	}
	got, _ = os.ReadFile(filepath.Join(root, card))
	if !strings.HasSuffix(string(got), "## Added by capture\n\nMore.\n") {
		t.Errorf("the card outside the memory root was not written:\n%s", got)
	}
	journal, _ := OpenJournal(cfg.EngineStateDir)
	entries, _ := journal.Read()
	kinds := map[string]int{}
	for _, e := range entries {
		kinds[e.Kind]++
		if e.Kind == KindIntent && e.Job != "manifest-traces" {
			t.Errorf("intent journaled under job %q", e.Job)
		}
	}
	if kinds[KindIntent] != 2 || kinds[KindApplied] != 2 || kinds[KindRunStart] != 1 || kinds[KindRunDone] != 1 {
		t.Errorf("journal kinds %v", kinds)
	}
	// The supersede is a lifecycle transition, and the lifecycle journal says so;
	// the card's append is not one, and it says nothing.
	f, err := os.Open(filepath.Join(cfg.EngineStateDir, "lifecycle-journal.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	var lines []map[string]any
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		var l map[string]any
		if json.Unmarshal(sc.Bytes(), &l) == nil {
			lines = append(lines, l)
		}
	}
	if len(lines) != 1 || !strings.Contains(toJSON(lines), `"superseded"`) {
		t.Errorf("lifecycle journal: %v", lines)
	}
}

func toJSON(v any) string {
	b, _ := json.Marshal(v)
	return string(b)
}

func TestAManifestWithAChangedNoteIsRefusedWhole(t *testing.T) {
	root := manifestVault(t)
	writeAt(t, root, "memory/episodic/a.md", traceBody)
	writeAt(t, root, "memory/episodic/b.md", traceBody)
	cfg := moverConfig(t, root)
	m := Manifest{Job: "manifest-traces", Acts: []ManifestAct{
		supersedeAct(t, root, "memory/episodic/a.md", "x"),
		supersedeAct(t, root, "memory/episodic/b.md", "x"),
	}}
	writeAt(t, root, "memory/episodic/b.md", traceBody+"\nedited by hand\n")
	res, err := ApplyManifest(cfg, m, ApplyManifestOptions{Now: taskNow, Apply: true})
	if !errors.Is(err, ErrManifestNotReady) {
		t.Fatalf("err %v, want ErrManifestNotReady", err)
	}
	if len(res.Changed) != 1 || res.Changed[0] != "memory/episodic/b.md" || res.Applied != 0 {
		t.Errorf("result %+v", res)
	}
	got, _ := os.ReadFile(filepath.Join(root, "memory/episodic/a.md"))
	if string(got) != traceBody {
		t.Error("the ready act was applied although the manifest was refused")
	}
}

func TestAManifestCannotReachPastTheVault(t *testing.T) {
	root := manifestVault(t)
	cfg := moverConfig(t, root)
	outside := filepath.Join(filepath.Dir(filepath.Dir(root)), "outside.md")
	if err := os.WriteFile(outside, []byte("x"), 0o644); err != nil {
		t.Fatal(err)
	}
	for _, rel := range []string{"../../outside.md", "../.git/config", "", "/etc/hosts"} {
		m := Manifest{Job: "manifest-x", Acts: []ManifestAct{{Rel: rel, Before: Hash([]byte("x")), After: "y"}}}
		res, err := ApplyManifest(cfg, m, ApplyManifestOptions{Now: taskNow, Apply: true})
		if !errors.Is(err, ErrManifestNotReady) || len(res.Refused) != 1 {
			t.Errorf("%q: err %v refused %v", rel, err, res.Refused)
		}
	}
	if got, _ := os.ReadFile(outside); string(got) != "x" {
		t.Error("a manifest wrote outside the vault")
	}
	m := Manifest{Job: "Bad Job", Acts: nil}
	if res, _ := ApplyManifest(cfg, m, ApplyManifestOptions{Now: taskNow}); len(res.Refused) != 1 {
		t.Errorf("a job name that is not a lower-case name was accepted: %+v", res)
	}
}

// linkOrSkip makes a symlink, or skips the test where the system won't.
func linkOrSkip(t *testing.T, target, link string) {
	t.Helper()
	if err := os.Symlink(target, link); err != nil {
		t.Skipf("no symlinks here: %v", err)
	}
}

func noteText(t *testing.T, path string) string {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return string(raw)
}

// refuses applies a list of one good act and one act at rel, and requires that
// the list is refused for it and that neither file is written.
func refuses(t *testing.T, root, rel string) {
	t.Helper()
	writeAt(t, root, "memory/episodic/good.md", traceBody)
	m := Manifest{Job: "manifest-x", Acts: []ManifestAct{
		supersedeAct(t, root, "memory/episodic/good.md", "x"),
		supersedeAct(t, root, rel, "x"),
	}}
	res, err := ApplyManifest(moverConfig(t, root), m, ApplyManifestOptions{Now: taskNow, Apply: true})
	if !errors.Is(err, ErrManifestNotReady) || len(res.Refused) != 1 {
		t.Errorf("%q: err %v refused %v applied %d", rel, err, res.Refused, res.Applied)
	}
	for _, r := range []string{"memory/episodic/good.md", rel} {
		if got := noteText(t, filepath.Join(root, filepath.FromSlash(r))); got != traceBody {
			t.Errorf("%q: %s was written:\n%s", rel, r, got)
		}
	}
}

func TestAManifestWritesOnlyNotes(t *testing.T) {
	for _, rel := range []string{"memory/episodic/note.txt", "memory/episodic/.hidden.md",
		"../.GIT/x.md", "../projects/p/.git/x.md", "memory/.cache/x.md"} {
		root := manifestVault(t)
		writeAt(t, root, rel, traceBody)
		refuses(t, root, rel)
	}
}

func TestAManifestFollowsLinksBeforeItWrites(t *testing.T) {
	for name, c := range map[string]struct{ file, link, target, rel string }{
		"a folder outside the vault": {"../../outside/x.md", "memory/out", "../../../outside", "memory/out/x.md"},
		"a hidden folder":            {"../.git/x.md", "memory/plain", "../../.git", "memory/plain/x.md"},
		"a file that is no note":     {"memory/episodic/x.txt", "memory/episodic/x.md", "x.txt", "memory/episodic/x.md"},
	} {
		t.Run(name, func(t *testing.T) {
			root := manifestVault(t)
			writeAt(t, root, c.file, traceBody)
			linkOrSkip(t, filepath.FromSlash(c.target), filepath.Join(root, filepath.FromSlash(c.link)))
			refuses(t, root, c.rel)
		})
	}
}

func TestAManifestAppliesToAVaultReachedThroughALink(t *testing.T) {
	real := manifestVault(t)
	writeAt(t, real, "memory/episodic/b.md", traceBody)
	link := filepath.Join(t.TempDir(), "linked")
	linkOrSkip(t, filepath.Dir(real), link)
	root := filepath.Join(link, "agent")
	m := Manifest{Job: "manifest-x", Acts: []ManifestAct{supersedeAct(t, root, "memory/episodic/b.md", "x")}}
	res, err := ApplyManifest(moverConfig(t, root), m, ApplyManifestOptions{Now: taskNow, Apply: true})
	if err != nil || res.Applied != 1 {
		t.Fatalf("err %v result %+v", err, res)
	}
	if got := noteText(t, filepath.Join(real, "memory/episodic/b.md")); !strings.Contains(got, "superseded_by: x") {
		t.Errorf("not written:\n%s", got)
	}
}

func TestANoteNamedTwiceByItsCapitalsIsRefused(t *testing.T) {
	root := manifestVault(t)
	writeAt(t, root, "memory/episodic/b.md", traceBody)
	if _, err := os.Stat(filepath.Join(root, "memory", "episodic", "B.md")); err != nil {
		t.Skip("this disk tells capitals apart")
	}
	a := supersedeAct(t, root, "memory/episodic/b.md", "x")
	again := a
	again.Rel = "memory/episodic/B.md"
	res, err := ApplyManifest(moverConfig(t, root), Manifest{Job: "manifest-x", Acts: []ManifestAct{a, again}},
		ApplyManifestOptions{Now: taskNow, Apply: true})
	if !errors.Is(err, ErrManifestNotReady) || len(res.Refused) != 1 || !strings.Contains(res.Refused[0], "named twice") {
		t.Errorf("err %v refused %v", err, res.Refused)
	}
	if got := noteText(t, filepath.Join(root, "memory/episodic/b.md")); got != traceBody {
		t.Errorf("written:\n%s", got)
	}
}

// A run stopped at any point is finished by running the same list again, and no
// change is made twice.
func TestAnInterruptedManifestIsFinishedByRunningItAgain(t *testing.T) {
	// How far the stopped run got with the first of its two acts.
	for _, stopped := range []string{"after the intent", "after the write", "after the act"} {
		t.Run(stopped, func(t *testing.T) {
			root := manifestVault(t)
			writeAt(t, root, "memory/episodic/a.md", traceBody)
			writeAt(t, root, "memory/episodic/b.md", traceBody)
			cfg := moverConfig(t, root)
			m := Manifest{Job: "manifest-x", Acts: []ManifestAct{
				supersedeAct(t, root, "memory/episodic/a.md", "x"),
				supersedeAct(t, root, "memory/episodic/b.md", "x"),
			}}
			journal, err := OpenJournal(cfg.EngineStateDir)
			if err != nil {
				t.Fatal(err)
			}
			first := m.Acts[0]
			intent := Entry{Kind: KindIntent, RunID: "run-stopped", TS: taskNow, ID: "run-stopped-0001",
				Job: m.Job, Rel: first.Rel, BeforeHash: first.Before, AfterHash: Hash([]byte(first.After)),
				After: base64.StdEncoding.EncodeToString([]byte(first.After))}
			for _, e := range []Entry{{Kind: KindRunStart, RunID: "run-stopped", TS: taskNow}, intent} {
				if err := journal.Append(e); err != nil {
					t.Fatal(err)
				}
			}
			if stopped != "after the intent" {
				writeAt(t, root, first.Rel, first.After)
			}
			if stopped == "after the act" {
				if err := journal.Append(Entry{Kind: KindApplied, RunID: "run-stopped", TS: taskNow,
					ID: intent.ID, Job: m.Job, Rel: first.Rel}); err != nil {
					t.Fatal(err)
				}
			}
			res, err := ApplyManifest(cfg, m, ApplyManifestOptions{Now: taskNow, Apply: true, RunID: "run-again"})
			if err != nil {
				t.Fatalf("err %v result %+v", err, res)
			}
			if res.Done != 1 || res.Ready != 1 || res.Applied != 1 || res.Skipped != 0 {
				t.Errorf("result %+v", res)
			}
			for i, a := range m.Acts {
				if got := noteText(t, filepath.Join(root, filepath.FromSlash(a.Rel))); got != a.After {
					t.Errorf("act %d was not made:\n%s", i, got)
				}
			}
			entries, _ := journal.Read()
			intents := map[string]int{}
			for _, e := range entries {
				if e.Kind == KindIntent {
					intents[e.Rel]++
				}
			}
			if intents[m.Acts[0].Rel] != 1 || intents[m.Acts[1].Rel] != 1 {
				t.Errorf("intents per note %v, want one each", intents)
			}
		})
	}
}

func TestAManifestPartlyAppliedIsStillRefusedWhenANoteMatchesNeitherText(t *testing.T) {
	root := manifestVault(t)
	writeAt(t, root, "memory/episodic/a.md", traceBody)
	writeAt(t, root, "memory/episodic/b.md", traceBody)
	writeAt(t, root, "memory/episodic/c.md", traceBody)
	var m Manifest
	m.Job = "manifest-x"
	for _, rel := range []string{"memory/episodic/a.md", "memory/episodic/b.md", "memory/episodic/c.md"} {
		m.Acts = append(m.Acts, supersedeAct(t, root, rel, "x"))
	}
	writeAt(t, root, m.Acts[0].Rel, m.Acts[0].After)
	writeAt(t, root, m.Acts[1].Rel, traceBody+"\nedited by hand\n")
	res, err := ApplyManifest(moverConfig(t, root), m, ApplyManifestOptions{Now: taskNow, Apply: true})
	if !errors.Is(err, ErrManifestNotReady) || res.Done != 1 || len(res.Changed) != 1 || res.Applied != 0 {
		t.Errorf("err %v result %+v", err, res)
	}
	if got := noteText(t, filepath.Join(root, "memory/episodic/c.md")); got != traceBody {
		t.Errorf("a refused list wrote a note:\n%s", got)
	}
}

// A note that changes between the check and its write is skipped, and named.
func TestAManifestNamesTheNotesItSkipped(t *testing.T) {
	root := manifestVault(t)
	writeAt(t, root, "memory/episodic/a.md", traceBody)
	writeAt(t, root, "memory/episodic/b.md", traceBody)
	m := Manifest{Job: "manifest-x", Acts: []ManifestAct{
		supersedeAct(t, root, "memory/episodic/a.md", "x"),
		supersedeAct(t, root, "memory/episodic/b.md", "x"),
	}}
	res, err := ApplyManifest(moverConfig(t, root), m, ApplyManifestOptions{Now: taskNow, Apply: true,
		BeforeWrite: func(rel string) {
			if rel == "memory/episodic/b.md" {
				writeAt(t, root, rel, traceBody+"\nedited by hand\n")
			}
		}})
	if err != nil || res.Applied != 1 || res.Skipped != 1 {
		t.Fatalf("err %v result %+v", err, res)
	}
	if len(res.SkippedNotes) != 1 || res.SkippedNotes[0] != "memory/episodic/b.md" {
		t.Errorf("skipped notes %v", res.SkippedNotes)
	}
	if got := noteText(t, filepath.Join(root, "memory/episodic/b.md")); got != traceBody+"\nedited by hand\n" {
		t.Errorf("the edit was overwritten:\n%s", got)
	}
}

// A path that is itself a link would be replaced by a plain file, leaving the
// note it names unchanged.
func TestAManifestRefusesAPathThatIsALink(t *testing.T) {
	root := manifestVault(t)
	writeAt(t, root, "memory/episodic/real.md", traceBody)
	linkOrSkip(t, "real.md", filepath.Join(root, "memory", "episodic", "alias.md"))
	refuses(t, root, "memory/episodic/alias.md")
	if info, err := os.Lstat(filepath.Join(root, "memory", "episodic", "alias.md")); err != nil ||
		info.Mode()&os.ModeSymlink == 0 {
		t.Errorf("the link is gone: %v", err)
	}
}

func TestAManifestAppliesThroughALinkedFolderInTheVault(t *testing.T) {
	root := manifestVault(t)
	writeAt(t, root, "memory/episodic/b.md", traceBody)
	linkOrSkip(t, "episodic", filepath.Join(root, "memory", "also"))
	m := Manifest{Job: "manifest-x", Acts: []ManifestAct{supersedeAct(t, root, "memory/also/b.md", "x")}}
	res, err := ApplyManifest(moverConfig(t, root), m, ApplyManifestOptions{Now: taskNow, Apply: true})
	if err != nil || res.Applied != 1 {
		t.Fatalf("err %v result %+v", err, res)
	}
	if got := noteText(t, filepath.Join(root, "memory/episodic/b.md")); got != m.Acts[0].After {
		t.Errorf("not written:\n%s", got)
	}
}

// A write goes through `<note>.dreaming.tmp`, and would follow a link left
// there. A plain file a crash left there is in nobody's way.
func TestAManifestRefusesALinkAtItsTemporaryName(t *testing.T) {
	root := manifestVault(t)
	writeAt(t, root, "memory/episodic/good.md", traceBody)
	writeAt(t, root, "memory/episodic/b.md", traceBody)
	outside := filepath.Join(t.TempDir(), "outside.txt")
	if err := os.WriteFile(outside, []byte("untouched"), 0o644); err != nil {
		t.Fatal(err)
	}
	tmp := filepath.Join(root, "memory", "episodic", "b.md.dreaming.tmp")
	linkOrSkip(t, outside, tmp)
	m := Manifest{Job: "manifest-x", Acts: []ManifestAct{
		supersedeAct(t, root, "memory/episodic/good.md", "x"),
		supersedeAct(t, root, "memory/episodic/b.md", "x"),
	}}
	res, err := ApplyManifest(moverConfig(t, root), m, ApplyManifestOptions{Now: taskNow, Apply: true})
	if !errors.Is(err, ErrManifestNotReady) || len(res.Refused) != 1 {
		t.Errorf("err %v result %+v", err, res)
	}
	if got := noteText(t, outside); got != "untouched" {
		t.Errorf("written outside the vault:\n%s", got)
	}
	if got := noteText(t, filepath.Join(root, "memory/episodic/good.md")); got != traceBody {
		t.Errorf("a refused list wrote a note:\n%s", got)
	}
	if err := os.Remove(tmp); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(tmp, []byte("left by a crash"), 0o644); err != nil {
		t.Fatal(err)
	}
	res, err = ApplyManifest(moverConfig(t, root), m, ApplyManifestOptions{Now: taskNow, Apply: true})
	if err != nil || res.Applied != 2 {
		t.Errorf("with a plain file there: err %v result %+v", err, res)
	}
}

// stoppedRun journals a run that wrote none of its intents: each makes the
// note at Rel (or moved from Rel to To) read `new`.
func stoppedRun(t *testing.T, cfg *config.Config, intents ...Entry) *Journal {
	t.Helper()
	journal, err := OpenJournal(cfg.EngineStateDir)
	if err != nil {
		t.Fatal(err)
	}
	entries := []Entry{{Kind: KindRunStart, RunID: "run-stopped", TS: taskNow}}
	for i, e := range intents {
		e.Kind, e.RunID, e.TS, e.Job = KindIntent, "run-stopped", taskNow, "another-job"
		e.ID = fmt.Sprintf("run-stopped-%04d", i+1)
		e.AfterHash, e.After = Hash([]byte("new")), base64.StdEncoding.EncodeToString([]byte("new"))
		if !e.Create {
			e.BeforeHash = Hash([]byte("old"))
		}
		entries = append(entries, e)
	}
	for _, e := range entries {
		if err := journal.Append(e); err != nil {
			t.Fatal(err)
		}
	}
	return journal
}

// A replayed write gets the checks a new one gets: nothing a stopped run left
// is finished when any of it would write outside the vault or through a link.
func TestAStoppedRunIsNotReplayedThroughALink(t *testing.T) {
	const bad = "memory/semantic/b.md"
	// Each plants its link and returns the entry it endangers; `out` is a
	// folder outside the vault.
	for name, plant := range map[string]func(t *testing.T, root, out string) Entry{
		"a link at the temporary name": func(t *testing.T, root, out string) Entry {
			writeAt(t, root, bad, "old")
			linkOrSkip(t, filepath.Join(out, "b.md"), filepath.Join(root, bad+".dreaming.tmp"))
			return Entry{Rel: bad}
		},
		"a link at the note": func(t *testing.T, root, out string) Entry {
			writeAt(t, root, "memory/semantic/other.md", "old")
			linkOrSkip(t, filepath.Join(out, "b.md"), filepath.Join(root, bad))
			return Entry{Rel: bad}
		},
		"its folder is a link out": func(t *testing.T, root, out string) Entry {
			writeAt(t, root, "memory/x.md", "x")
			linkOrSkip(t, out, filepath.Join(root, "memory", "semantic"))
			return Entry{Rel: bad}
		},
		"a note to be made under a link out": func(t *testing.T, root, out string) Entry {
			writeAt(t, root, "memory/x.md", "x")
			linkOrSkip(t, out, filepath.Join(root, "memory", "semantic"))
			return Entry{Rel: "memory/semantic/new/c.md", Create: true}
		},
		"where a move lands": func(t *testing.T, root, out string) Entry {
			writeAt(t, root, bad, "old")
			linkOrSkip(t, out, filepath.Join(root, "memory", "moved"))
			return Entry{Rel: bad, To: "memory/moved/b.md"}
		},
		"a path written outside": func(t *testing.T, root, out string) Entry {
			rel, err := filepath.Rel(root, filepath.Join(out, "b.md"))
			if err != nil {
				t.Fatal(err)
			}
			return Entry{Rel: filepath.ToSlash(rel)}
		},
	} {
		t.Run(name, func(t *testing.T) { notReplayed(t, plant) })
	}
}

// notReplayed plants one link with an entry that would write through it, and
// requires that a stopped run holding it and a good entry is left as it was.
func notReplayed(t *testing.T, plant func(t *testing.T, root, out string) Entry) {
	t.Helper()
	root := manifestVault(t)
	out := t.TempDir()
	writeAt(t, out, "b.md", "old")
	writeAt(t, root, "memory/episodic/good.md", "old")
	cfg := moverConfig(t, root)
	entry := plant(t, root, out)
	journal := stoppedRun(t, cfg, Entry{Rel: "memory/episodic/good.md"}, entry)
	before := noteText(t, journal.Path)
	untouched := func(how string, err error) {
		t.Helper()
		named := entry.Rel
		if entry.To != "" {
			named = entry.To
		}
		if err == nil || !strings.Contains(err.Error(), named) {
			t.Errorf("%s: err %v, want one naming %s", how, err, named)
		}
		if got := noteText(t, journal.Path); got != before {
			t.Errorf("%s: the journal changed:\n%s", how, got)
		}
		if got := noteText(t, filepath.Join(root, "memory/episodic/good.md")); got != "old" {
			t.Errorf("%s: another entry was replayed", how)
		}
		files, _ := os.ReadDir(out)
		if len(files) != 1 || noteText(t, filepath.Join(out, "b.md")) != "old" {
			t.Errorf("%s: written outside the vault: %v", how, files)
		}
	}
	untouched("settling", SettleUnfinished(cfg, taskNow))
	_, err := ApplyManifest(cfg, Manifest{Job: "manifest-x"}, ApplyManifestOptions{Now: taskNow, Apply: true})
	untouched("applying a list", err)
}

// junction makes a Windows folder junction at link. It is not a symlink to Go,
// and needs no privilege to make, so failing to make one fails the test.
func junction(t *testing.T, target, link string) {
	t.Helper()
	if out, err := exec.Command("cmd", "/c", "mklink", "/J", link, target).CombinedOutput(); err != nil {
		t.Fatalf("mklink /J %s %s: %v\n%s", link, target, err, out)
	}
}

func windowsOnly(t *testing.T) {
	t.Helper()
	if runtime.GOOS != "windows" {
		t.Skip("junctions are Windows'")
	}
}

func TestAStoppedRunIsNotReplayedThroughAJunction(t *testing.T) {
	windowsOnly(t)
	const bad = "memory/semantic/b.md"
	folderOut := func(t *testing.T, root, out, rel string) {
		t.Helper()
		writeAt(t, root, "memory/x.md", "x")
		junction(t, out, filepath.Join(root, filepath.FromSlash(rel)))
	}
	for name, plant := range map[string]func(t *testing.T, root, out string) Entry{
		"a note whose folder is a junction out": func(t *testing.T, root, out string) Entry {
			folderOut(t, root, out, "memory/semantic")
			return Entry{Rel: bad}
		},
		"a note to be made under a junction out": func(t *testing.T, root, out string) Entry {
			folderOut(t, root, out, "memory/semantic")
			return Entry{Rel: "memory/semantic/new/c.md", Create: true}
		},
		"where a move lands": func(t *testing.T, root, out string) Entry {
			writeAt(t, root, bad, "old")
			folderOut(t, root, out, "memory/moved")
			return Entry{Rel: bad, To: "memory/moved/landed.md"}
		},
	} {
		t.Run(name, func(t *testing.T) { notReplayed(t, plant) })
	}
}

func TestAManifestThroughAJunctionOutIsRefused(t *testing.T) {
	windowsOnly(t)
	root := manifestVault(t)
	out := t.TempDir()
	writeAt(t, out, "x.md", traceBody)
	writeAt(t, root, "memory/episodic/good.md", traceBody)
	junction(t, out, filepath.Join(root, "memory", "out"))
	m := Manifest{Job: "manifest-x", Acts: []ManifestAct{
		supersedeAct(t, root, "memory/episodic/good.md", "x"),
		supersedeAct(t, root, "memory/out/x.md", "x"),
	}}
	res, err := ApplyManifest(moverConfig(t, root), m, ApplyManifestOptions{Now: taskNow, Apply: true})
	if !errors.Is(err, ErrManifestNotReady) || res.Applied != 0 {
		t.Errorf("err %v result %+v", err, res)
	}
	for _, path := range []string{filepath.Join(root, "memory", "episodic", "good.md"), filepath.Join(out, "x.md")} {
		if got := noteText(t, path); got != traceBody {
			t.Errorf("%s was written:\n%s", path, got)
		}
	}
	if files, _ := os.ReadDir(out); len(files) != 1 {
		t.Errorf("something was made outside the vault: %v", files)
	}
}

func TestAStoppedRunIsFinishedOnceTheLinkIsGone(t *testing.T) {
	root := manifestVault(t)
	writeAt(t, root, "memory/episodic/a.md", "old")
	cfg := moverConfig(t, root)
	outside := filepath.Join(t.TempDir(), "outside.md")
	tmp := filepath.Join(root, "memory", "episodic", "a.md.dreaming.tmp")
	linkOrSkip(t, outside, tmp)
	stoppedRun(t, cfg, Entry{Rel: "memory/episodic/a.md"})
	if err := SettleUnfinished(cfg, taskNow); err == nil {
		t.Fatal("settled through the link")
	}
	if err := os.Remove(tmp); err != nil {
		t.Fatal(err)
	}
	if err := SettleUnfinished(cfg, taskNow); err != nil {
		t.Fatal(err)
	}
	if got := noteText(t, filepath.Join(root, "memory/episodic/a.md")); got != "new" {
		t.Errorf("not finished: %q", got)
	}
}

// Other jobs write hidden and non-Markdown files, and a vault or a folder in it
// may be reached through a link: all of those are still replayed.
// Nothing can be written through an ordinary file, so an entry under one is
// skipped by the replay itself and holds nothing else back.
func TestAStoppedRunSkipsAnEntryUnderAFile(t *testing.T) {
	root := manifestVault(t)
	writeAt(t, root, "memory/semantic", "a file where a folder should be")
	writeAt(t, root, "memory/episodic/good.md", "old")
	cfg := moverConfig(t, root)
	journal := stoppedRun(t, cfg, Entry{Rel: "memory/semantic/b.md"}, Entry{Rel: "memory/episodic/good.md"})
	if err := SettleUnfinished(cfg, taskNow); err != nil {
		t.Fatal(err)
	}
	if got := noteText(t, filepath.Join(root, "memory/episodic/good.md")); got != "new" {
		t.Errorf("the good entry was not replayed: %q", got)
	}
	if got := noteText(t, filepath.Join(root, "memory/semantic")); got != "a file where a folder should be" {
		t.Errorf("the file was written over: %q", got)
	}
	entries, err := journal.Read()
	if err != nil {
		t.Fatal(err)
	}
	if runID, pending := Unfinished(entries); runID != "" {
		t.Errorf("%s is still unfinished: %+v", runID, pending)
	}
	if _, err := ApplyManifest(cfg, Manifest{Job: "manifest-x"}, ApplyManifestOptions{Now: taskNow, Apply: true}); err != nil {
		t.Errorf("a later list is blocked: %v", err)
	}
}

func TestAStoppedRunReplaysWhatStaysInTheVault(t *testing.T) {
	real := manifestVault(t)
	writeAt(t, real, "memory/episodic/a.md", "old")
	writeAt(t, real, "memory/.state.json", "old")
	link := filepath.Join(t.TempDir(), "linked")
	linkOrSkip(t, filepath.Dir(real), link)
	linkOrSkip(t, "episodic", filepath.Join(real, "memory", "also"))
	root := filepath.Join(link, "agent")
	cfg := moverConfig(t, root)
	stoppedRun(t, cfg, Entry{Rel: "memory/also/a.md"}, Entry{Rel: "memory/.state.json"},
		Entry{Rel: "memory/new/deeper/c.md", Create: true}, Entry{Rel: "../personal/ideas/d.txt", Create: true})
	if err := SettleUnfinished(cfg, taskNow); err != nil {
		t.Fatal(err)
	}
	for _, rel := range []string{"memory/episodic/a.md", "memory/.state.json", "memory/new/deeper/c.md",
		"../personal/ideas/d.txt"} {
		if got := noteText(t, filepath.Join(real, filepath.FromSlash(rel))); got != "new" {
			t.Errorf("%s not replayed: %q", rel, got)
		}
	}
}
