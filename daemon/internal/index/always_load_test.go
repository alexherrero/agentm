package index

import (
	"slices"
	"strings"
	"testing"

	"github.com/alexherrero/agentm/daemon/internal/note"
)

// The contract's `always_load_areas`: the files the loader reads at session
// start. The ones it sends whole on every host are never ranked, because a hit
// would be a second copy (agentm-vault § Surfaces). The ones it sends as a
// digest or a pointer are, because the session does not have them (task 243).
//
// The fourth list, and the one most easily mistaken for the wall beside it. The
// difference is the point: a walled area is refused at the walk and never enters
// the corpus; an always-load file is always indexed and embedded.

func withAlwaysLoad(t *testing.T, areas []string) {
	t.Helper()
	before := note.AlwaysLoadAreas()
	note.SetAlwaysLoadAreas(areas)
	t.Cleanup(func() { note.SetAlwaysLoadAreas(before) })
}

func TestAnAlwaysLoadAreaIsIndexedButNeverRanked(t *testing.T) {
	x := newTestIndex(t)
	withAlwaysLoad(t, []string{"standards"})

	writeNote(t, x.vault, "standards/user-preferences.md",
		"---\ntitle: How I like things\n---\n\nThe routing table for a capture.\n")
	writeNote(t, x.vault, "agent/memory/semantic/routing.md",
		"---\ntitle: Routing\n---\n\nHow a capture takes its routing.\n")

	if _, err := x.Reconcile(); err != nil {
		t.Fatalf("reconcile: %v", err)
	}
	out, err := x.Search(Query{Text: "routing", K: 10})
	if err != nil {
		t.Fatalf("search: %v", err)
	}
	for _, r := range out.Results {
		if r.Path == "standards/user-preferences.md" {
			t.Fatal("an always-load file was ranked into the answer")
		}
	}
	if len(out.Results) != 1 {
		t.Fatalf("expected the one memory note, got %v", resultPaths(out.Results))
	}
	// The count, so the drop is a number in the call log rather than a hit list
	// that quietly got shorter.
	if out.AlwaysLoadHidden != 1 {
		t.Errorf("AlwaysLoadHidden = %d, want 1", out.AlwaysLoadHidden)
	}
}

// The property that separates this list from the wall above it. A test that only
// checked the drop would still pass if someone "simplified" the two into one and
// started refusing these files at the walk — and a `standards/` file that is not
// in the index cannot be found by name, which is what Drive-side surfaces and
// `agentmd search` both need.
func TestAnAlwaysLoadFileStaysInTheIndex(t *testing.T) {
	x := newTestIndex(t)
	writeNote(t, x.vault, "standards/user-preferences.md",
		"---\ntitle: How I like things\n---\n\nThe routing table for a capture.\n")

	if _, err := x.Reconcile(); err != nil {
		t.Fatalf("reconcile: %v", err)
	}
	// Indexed, with no area set: the baseline.
	out, err := x.Search(Query{Text: "routing", K: 5})
	if err != nil {
		t.Fatalf("search: %v", err)
	}
	if len(out.Results) != 1 {
		t.Fatalf("the fixture never indexed: %v", resultPaths(out.Results))
	}

	// Naming the area must not cause a reconcile to *remove* the row, which is
	// exactly what the wall's own contract requires and this one forbids.
	withAlwaysLoad(t, []string{"standards"})
	rep, err := x.Reconcile()
	if err != nil {
		t.Fatalf("second reconcile: %v", err)
	}
	if rep.Removed != 0 {
		t.Errorf("the reconcile removed %d row(s); an always-load area is not a wall",
			rep.Removed)
	}
}

// The rule this list got wrong first, and the only reason it is written the way
// it is. `standards/voice/` is the operator's voice library; the loader's glob
// is `<area>/*.md`, non-recursive, so it has never been injected. A subtree rule
// excluded it from recall as well, and the library left every memory surface at
// once — four gold questions to a miss, and the retrieval gate refused it.
//
// The same reasoning covers `moc-`: the loader skips a generated map, so a
// session never has one, so recall has to keep answering with it.
func TestASubdirectoryTheLoaderNeverReadsStaysInRecall(t *testing.T) {
	x := newTestIndex(t)
	withAlwaysLoad(t, []string{"standards"})

	writeNote(t, x.vault, "standards/user-preferences.md",
		"---\ntitle: Contract\n---\n\nThe prose style of a routing rule.\n")
	writeNote(t, x.vault, "standards/voice/design-doc-prose.md",
		"---\ntitle: Voice\n---\n\nThe prose style for a design document.\n")
	writeNote(t, x.vault, "standards/moc-standards.md",
		"---\ntitle: Map\n---\n\nA map of the prose rules.\n")

	if _, err := x.Reconcile(); err != nil {
		t.Fatalf("reconcile: %v", err)
	}
	out, err := x.Search(Query{Text: "prose", K: 10})
	if err != nil {
		t.Fatalf("search: %v", err)
	}
	got := map[string]bool{}
	for _, r := range out.Results {
		got[r.Path] = true
	}
	if got["standards/user-preferences.md"] {
		t.Error("a loaded file was ranked; the session already has it")
	}
	if !got["standards/voice/design-doc-prose.md"] {
		t.Error("the voice library left recall — the loader never injected it, " +
			"so dropping it here makes it unreachable from every surface")
	}
	if !got["standards/moc-standards.md"] {
		t.Error("a generated map left recall — the loader skips `moc-`, so a " +
			"session never has one")
	}
}

// An area is a directory. A file whose name merely starts with the word is not
// inside it — the same near-miss the wall's own test pins.
func TestAWordInsideANameIsNotTheArea(t *testing.T) {
	x := newTestIndex(t)
	withAlwaysLoad(t, []string{"standards"})

	writeNote(t, x.vault, "standards-draft/proposal.md",
		"---\ntitle: Draft\n---\n\nA proposal about routing.\n")
	writeNote(t, x.vault, "standards/user-preferences.md",
		"---\ntitle: Contract\n---\n\nThe routing table.\n")

	if _, err := x.Reconcile(); err != nil {
		t.Fatalf("reconcile: %v", err)
	}
	out, err := x.Search(Query{Text: "routing", K: 10})
	if err != nil {
		t.Fatalf("search: %v", err)
	}
	got := resultPaths(out.Results)
	if len(got) != 1 || got[0] != "standards-draft/proposal.md" {
		t.Fatalf("expected only the draft, got %v", got)
	}
}

// Empty means nothing is dropped. The list fails open by design — the cost of
// missing it is a duplicate in the window, not a leak — and an empty list read
// as "match everything" would blank every answer.
func TestNoAreaDropsNothing(t *testing.T) {
	x := newTestIndex(t)
	withAlwaysLoad(t, nil)

	writeNote(t, x.vault, "standards/user-preferences.md",
		"---\ntitle: Contract\n---\n\nThe routing table.\n")
	if _, err := x.Reconcile(); err != nil {
		t.Fatalf("reconcile: %v", err)
	}
	out, err := x.Search(Query{Text: "routing", K: 5})
	if err != nil {
		t.Fatalf("search: %v", err)
	}
	if len(out.Results) != 1 {
		t.Fatalf("an empty area list dropped a row: %v", resultPaths(out.Results))
	}
	if out.AlwaysLoadHidden != 0 {
		t.Errorf("AlwaysLoadHidden = %d with no area set", out.AlwaysLoadHidden)
	}
}

// An explicit archive query lifts the archive wall. It must not lift this one:
// asking for cold notes is not asking to be told twice.
func TestIncludeArchivedDoesNotLiftIt(t *testing.T) {
	x := newTestIndex(t)
	withAlwaysLoad(t, []string{"standards"})

	writeNote(t, x.vault, "standards/user-preferences.md",
		"---\ntitle: Contract\n---\n\nThe routing table.\n")
	if _, err := x.Reconcile(); err != nil {
		t.Fatalf("reconcile: %v", err)
	}
	out, err := x.Search(Query{Text: "routing", K: 5, IncludeArchived: true})
	if err != nil {
		t.Fatalf("search: %v", err)
	}
	if len(out.Results) != 0 {
		t.Errorf("served under IncludeArchived: %v", resultPaths(out.Results))
	}
}

// What task 243 changed: a file the session was sent only a part of comes back.
// The two named notes are never whole on every host, so they do however short
// they are; any other note goes by its length.
func TestAFileTheSessionHasOnlyAPartOfIsRanked(t *testing.T) {
	x := newTestIndex(t)
	withAlwaysLoad(t, []string{"standards"})

	long := strings.Repeat("One more sentence of the rule. ", 60)
	writeNote(t, x.vault, "standards/storage-rules.md", "---\ntitle: Contract\n---\n\nWhere the marmalade is filed.\n")
	writeNote(t, x.vault, "standards/security-and-secret-governance.md", "---\ntitle: Security\n---\n\nThe marmalade key is in the made-up keychain.\n")
	writeNote(t, x.vault, "standards/long.md", "---\ntitle: Long\n---\n\nMarmalade. "+long+"\n")
	writeNote(t, x.vault, "standards/short.md", "---\ntitle: Short\n---\n\nMarmalade.\n")
	writeNote(t, x.vault, "standards/user-preferences.md", "---\ntitle: Preferences\n---\n\nMarmalade. "+long+"\n")

	if _, err := x.Reconcile(); err != nil {
		t.Fatalf("reconcile: %v", err)
	}
	out, err := x.Search(Query{Text: "marmalade", K: 10})
	if err != nil {
		t.Fatalf("search: %v", err)
	}
	got := resultPaths(out.Results)
	slices.Sort(got)
	want := []string{"standards/long.md", "standards/security-and-secret-governance.md", "standards/storage-rules.md"}
	if !slices.Equal(got, want) {
		t.Errorf("got %v, want %v", got, want)
	}
	if out.AlwaysLoadHidden != 2 {
		t.Errorf("AlwaysLoadHidden = %d, want 2", out.AlwaysLoadHidden)
	}
}

// The security note is findable now, so a key pasted into it against its own
// rule must not come back in a result, as the loader never sends one. The key is
// made up and longer than a snippet, which would show a part of it.
func TestAKeyInTheSecurityNoteIsNotServed(t *testing.T) {
	x := newTestIndex(t)
	withAlwaysLoad(t, []string{"standards"})

	key := "aB3" + strings.Repeat("xY7-zQ2_", 5) + "-marmalade"
	text := "---\ntitle: Security " + key + "\nsummary: It is " + key + "\n---\n\nThe marmalade key is " + key + " for now.\n"
	writeNote(t, x.vault, "standards/security-and-secret-governance.md", text)
	writeNote(t, x.vault, "agent/memory/semantic/other.md", text)
	if _, err := x.Reconcile(); err != nil {
		t.Fatalf("reconcile: %v", err)
	}
	out, err := x.Search(Query{Text: "marmalade", K: 10})
	if err != nil || len(out.Results) != 2 {
		t.Fatalf("got %v, %v", resultPaths(out.Results), err)
	}
	for _, r := range out.Results {
		security := strings.HasPrefix(r.Path, "standards/")
		for field, text := range map[string]string{"title": r.Title, "summary": r.Summary, "snippet": r.Snippet} {
			if strings.Contains(text, "xY7") == security {
				t.Errorf("%s: %s is %q", r.Path, field, text)
			}
		}
	}
}
