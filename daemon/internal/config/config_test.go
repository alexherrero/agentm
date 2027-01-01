package config

import (
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

// The vector arm's scope is derived from `memory_root`, never written as a
// literal. The root has moved twice, and a hardcoded `agent/memory` would resolve
// to nothing on the next move — silently, because an empty scope embeds zero
// notes and a vector arm with no vectors looks exactly like one that is cold.
func TestDefaultEmbedScopeFollowsMemoryRoot(t *testing.T) {
	got := defaultEmbedScope("agent")
	want := []string{"agent/memory", "agent/desk", "agent/external", "agent/diagnostics", "agent/inbox", "agent/archive", "projects", "calendar", "standards", "personal/ideas", "resources", "systems"}
	if strings.Join(got, ",") != strings.Join(want, ",") {
		t.Fatalf("got %v, want %v", got, want)
	}
}

// A vault whose memory root is the vault root yields unprefixed names, not names
// with a stray leading slash — that is the pre-migration topology and it is still
// a correct install.
func TestDefaultEmbedScopeWithoutMemoryRoot(t *testing.T) {
	for _, root := range []string{"", "  ", "/"} {
		got := defaultEmbedScope(root)
		want := "memory,desk,external,diagnostics,inbox,archive,projects,calendar,standards,personal/ideas,resources,systems"
		if strings.Join(got, ",") != want {
			t.Errorf("memory_root %q gave %v, want %s", root, got, want)
		}
	}
}

// `inbox` is deliberately IN the default scope (agentm-vault plan 16): a card
// in the drop folder is dampened, not walled, so it has to come back for a
// query that matches it on both arms. Left out, the lexical arm would return a
// card the dense arm cannot see, which reads as a ranking decision and is
// really an absent vector.
func TestDefaultEmbedScopeCoversTheDropFolder(t *testing.T) {
	got := strings.Join(defaultEmbedScope("agent"), ",")
	if !strings.Contains(got, "agent/inbox") {
		t.Errorf("the drop folder is outside the vector arm's scope: %s", got)
	}
}

// `archive` is IN the default scope for the same reason. Everyday search leaves an
// archived note out whether or not it has a vector; a search that asks for
// archived notes needs both arms to see it.
func TestDefaultEmbedScopeCoversTheArchive(t *testing.T) {
	if scope := defaultEmbedScope("agent"); !slices.Contains(scope, "agent/archive") {
		t.Errorf("the archive is outside the vector arm's scope: %v", scope)
	}
}

// The two shared spaces of 2026-09-24 are IN the default scope, named at the
// vault root like `projects` and `calendar` rather than under the memory root.
// Their notes arrive by a move from spaces already in scope — the reference
// cards from `projects`, the homelab notes from
// `memory/semantic` — so leaving either out would drop vectors the dense arm
// already had.
func TestDefaultEmbedScopeCoversTheResourcesAndSystemsSpaces(t *testing.T) {
	for _, root := range []string{"agent", ""} {
		scope := defaultEmbedScope(root)
		for _, want := range []string{"resources", "systems"} {
			found := false
			for _, s := range scope {
				if s == want {
					found = true
				}
				if s == root+"/"+want && root != "" {
					t.Errorf("memory_root %q: %q is a vault-root sibling, not under the memory root: %v", root, s, scope)
				}
			}
			if !found {
				t.Errorf("memory_root %q: %q is outside the vector arm's scope: %v", root, want, scope)
			}
		}
	}
}

// The idea cards are IN the default scope and the rest of `personal/` is not
// (agentm-vault part 13). The cards left `memory/semantic/`, which is in scope,
// for `personal/ideas/`; named alone, because `personal/` is the operator's and
// the carve-out is one folder, not the space.
func TestDefaultEmbedScopeCoversTheIdeaCardsAndNoOtherPersonalFolder(t *testing.T) {
	scope := defaultEmbedScope("agent")
	ideas := false
	for _, s := range scope {
		if s == "personal/ideas" {
			ideas = true
			continue
		}
		if s == "personal" || strings.HasPrefix(s, "personal/") {
			t.Errorf("%q widens the vector arm into the operator's space: %v", s, scope)
		}
	}
	if !ideas {
		t.Fatalf("personal/ideas missing from the default embed scope: %v", scope)
	}
}

// `diagnostics` is deliberately IN the default scope (filing-v2 2a): the daily
// digests and scorecards it holds lived under `desk` before the move and were
// dense-retrievable; the move must not silently drop them from the vector arm.
func TestDefaultEmbedScopeIncludesDiagnostics(t *testing.T) {
	for _, s := range defaultEmbedScope("agent") {
		if s == "agent/diagnostics" {
			return
		}
	}
	t.Fatalf("diagnostics missing from default embed scope: %v", defaultEmbedScope("agent"))
}

// All of `standards/` is IN the default scope: the voice library (agentm-vault
// plan 05), and since task 243 the rule files, which a search now returns when a
// session was sent only a part of them. Without vectors they rank too low to be.
func TestDefaultEmbedScopeIncludesTheStandards(t *testing.T) {
	for _, root := range []string{"agent", ""} {
		if scope := defaultEmbedScope(root); !slices.Contains(scope, "standards") {
			t.Errorf("memory_root %q: standards missing from default embed scope: %v", root, scope)
		}
	}
}

// Captures into the projects space land at the vault-root `projects/` — the
// default is unprefixed because the space is a sibling of the memory root, not
// under it (filing-v2 2b, after the move).
func TestDefaultSpacesProjectsIsTheVaultRootSibling(t *testing.T) {
	got := defaultSpaces("agent")["projects"]
	if got != "projects" {
		t.Fatalf("projects space = %q, want %q", got, "projects")
	}
}

// The vault-root `projects/` space is IN the default scope, unprefixed (filing-v2
// 2b): it is a sibling of the memory root, not under it, and the project trees
// were dense-retrievable under `desk` before the merge.
func TestDefaultEmbedScopeIncludesRootProjects(t *testing.T) {
	for _, s := range defaultEmbedScope("agent") {
		if s == "projects" {
			return
		}
	}
	t.Fatalf("root Projects missing from default embed scope: %v", defaultEmbedScope("agent"))
}

// `_meta` must never be in the default scope. Its notes run to 200,000 tokens and
// would be embedded as a single centroid; that is the case a chunking policy
// exists for, and there is no chunking policy.
func TestDefaultEmbedScopeExcludesMeta(t *testing.T) {
	for _, s := range defaultEmbedScope("agent") {
		if strings.Contains(s, "_meta") || strings.Contains(s, "_vault-archive") {
			t.Errorf("default scope includes %q, which has no chunking policy", s)
		}
	}
}

// A trailing slash in the configured root must not produce a doubled separator —
// the scope is matched as a path prefix, and `agent//memory` matches nothing.
func TestDefaultEmbedScopeNormalizesRoot(t *testing.T) {
	got := defaultEmbedScope("agent/")
	for _, s := range got {
		if strings.Contains(s, "//") {
			t.Fatalf("scope %q contains a doubled separator", s)
		}
	}
	if got[0] != "agent/memory" {
		t.Fatalf("got %v, want agent/memory first", got)
	}
}

// The judge shadow's two keys (task 232): a model and an end date, both needed.
func TestJudgeShadowKeys(t *testing.T) {
	load := func(body string) *Config {
		t.Helper()
		dir := t.TempDir()
		p := filepath.Join(dir, "kernel.json")
		if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
		c, err := Load(Options{ConfigPath: p, VaultPath: dir, IndexPath: filepath.Join(t.TempDir(), "i.db")})
		if err != nil {
			t.Fatal(err)
		}
		return c
	}
	c := load(`{"enrich.judge_shadow_model":" claude-haiku-5-5 ","enrich.judge_shadow_until":"2026-12-20"}`)
	if c.JudgeShadowModel != "claude-haiku-5-5" || c.JudgeShadowUntil.Format("2006-01-02") != "2026-12-20" {
		t.Fatalf("got %q %v", c.JudgeShadowModel, c.JudgeShadowUntil)
	}
	off := load(`{}`)
	if off.JudgeShadowModel != "" || !off.JudgeShadowUntil.IsZero() {
		t.Fatalf("absent keys are not off: %q %v", off.JudgeShadowModel, off.JudgeShadowUntil)
	}
	if bad := load(`{"enrich.judge_shadow_model":"m","enrich.judge_shadow_until":"next week"}`); !bad.JudgeShadowUntil.IsZero() {
		t.Fatalf("an unparseable end date was accepted: %v", bad.JudgeShadowUntil)
	}
}
