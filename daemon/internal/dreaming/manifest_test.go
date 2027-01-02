package dreaming

import (
	"bufio"
	"encoding/base64"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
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
