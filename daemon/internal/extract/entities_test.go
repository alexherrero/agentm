package extract

import (
	"strings"
	"testing"
)

func TestQualifiedIssue(t *testing.T) {
	got := Entities("Fixed in alexherrero/agentm#466 last night.\n")
	eq(t, got, []string{"issue:alexherrero/agentm#466"})
}

func TestBareIssue(t *testing.T) {
	got := Entities("Closes #466 and reopens #12.\n")
	eq(t, got, []string{"issue:#12", "issue:#466"})
}

// A qualified reference must not also record a bare one. `owner/repo#123` is one
// fact; recording `#123` beside it would invent a second, local issue that does
// not exist.
func TestAQualifiedIssueDoesNotAlsoRecordABareOne(t *testing.T) {
	got := Entities("See alexherrero/agentm#466.\n")
	for _, g := range got {
		if g == "issue:#466" {
			t.Errorf("a qualified reference also recorded a bare one: %v", got)
		}
	}
}

// `#1` is as often a list marker or a heading fragment as a reference, and
// `#todo` is a tag.
func TestSingleDigitAndTagHashesAreIgnored(t *testing.T) {
	got := Entities("Item #1 in the list, tagged #todo and #wip.\n")
	if len(got) != 0 {
		t.Errorf("recorded %v", got)
	}
}

func TestRepositoryURL(t *testing.T) {
	got := Entities("Cloned from https://github.com/alexherrero/agentm.git today.\n")
	eq(t, got, []string{"repo:alexherrero/agentm"})
}

// `a/b` on its own is a path far more often than a repository, so the host is
// required.
func TestABarePathIsNotARepository(t *testing.T) {
	got := Entities("The file lives at memory/semantic and is fine.\n")
	if len(got) != 0 {
		t.Errorf("a bare path was recorded as a repo: %v", got)
	}
}

func TestCommitHash(t *testing.T) {
	got := Entities("Landed as 8296fc5 on main.\n")
	eq(t, got, []string{"commit:8296fc5"})
}

// All-digit runs are dates, counts and issue numbers far more often than
// commits.
func TestAllDigitRunsAreNotCommits(t *testing.T) {
	got := Entities("We captured 9473000 notes in 2026 across 15039 files.\n")
	for _, g := range got {
		if strings.HasPrefix(g, "commit:") {
			t.Errorf("a digit run was recorded as a commit: %v", got)
		}
	}
}

func TestShortHexIsNotACommit(t *testing.T) {
	got := Entities("The value was abc123 before.\n")
	for _, g := range got {
		if strings.HasPrefix(g, "commit:") {
			t.Errorf("a six-character token was recorded as a commit: %v", got)
		}
	}
}

func TestChangelist(t *testing.T) {
	got := Entities("Submitted as cl/123456789.\n")
	eq(t, got, []string{"cl:123456789"})
}

// A commit hash in a worked example is a sample, not a reference to something
// this note is about.
func TestFencedCodeIsSkipped(t *testing.T) {
	body := "Real: #466.\n\n```bash\ngit show 8296fc5   # not a reference\n```\n"
	got := Entities(body)
	eq(t, got, []string{"issue:#466"})
}

// Namespacing is what keeps two kinds of thing from colliding in one index.
func TestURIsAreNamespaced(t *testing.T) {
	got := Entities("Repo https://github.com/alexherrero/agentm, issue alexherrero/agentm#466.\n")
	eq(t, got, []string{"issue:alexherrero/agentm#466", "repo:alexherrero/agentm"})
}

func TestRepositoryCaseIsNormalised(t *testing.T) {
	a := Entities("https://github.com/AlexHerrero/AgentM\n")
	b := Entities("https://github.com/alexherrero/agentm\n")
	eq(t, a, b)
}

// A derived row set that varied between runs would make every rebuild a diff.
func TestSortedAndDeduped(t *testing.T) {
	got := Entities("#466 and #466 again, plus #12, plus #466 once more.\n")
	eq(t, got, []string{"issue:#12", "issue:#466"})
}

func TestNothingInPlainProse(t *testing.T) {
	got := Entities("Filing is a frontmatter edit, so nothing moves and no link breaks.\n")
	if len(got) != 0 {
		t.Errorf("plain prose produced %v", got)
	}
}

// The guard against the whole file being vacuous: if the regexes matched
// nothing, every negative assertion above would pass and say nothing.
func TestTheExtractorMatchesSomething(t *testing.T) {
	got := Entities("Fixed alexherrero/agentm#466 in 8296fc5, see https://github.com/alexherrero/agentm and cl/99.\n")
	if len(got) < 4 {
		t.Fatalf("only %d entities from input carrying one of each form: %v", len(got), got)
	}
}

// --- task 179: a note's context qualifies what it leaves bare ---------------

var known = map[string]string{"agentm": "alexherrero/agentm", "crickets": "alexherrero/crickets"}

// A note in a project that lists one repository means that repository.
func TestABareIssueTakesTheNotesRepository(t *testing.T) {
	got := EntitiesIn("Closes #466 and reopens #12.\n", Context{Repo: "alexherrero/agentm"})
	eq(t, got, []string{"issue:alexherrero/agentm#12", "issue:alexherrero/agentm#466"})
}

// A note of no project, or of a project listing two repositories, gets no
// Repo from the index, and its bare number stays bare.
func TestAnAmbiguousBareIssueStaysBare(t *testing.T) {
	got := EntitiesIn("Closes #466.\n", Context{Known: known})
	eq(t, got, []string{"issue:#466"})
}

// An issue's address names its repository, and the bare number written beside
// the link is that issue, whatever repository the note belongs to.
func TestAnIssueLinkIsQualifiedAndTakesItsBareNumber(t *testing.T) {
	got := EntitiesIn("Fixed in [#690](https://github.com/alexherrero/agentm/pull/690).\n",
		Context{Repo: "alexherrero/crickets", Known: known})
	eq(t, got, []string{"issue:alexherrero/agentm#690", "repo:alexherrero/agentm"})
	got = EntitiesIn("See https://github.com/alexherrero/crickets/issues/12 too.\n", Context{})
	eq(t, got, []string{"issue:alexherrero/crickets#12", "repo:alexherrero/crickets"})
}

// A version tag beside a repository's name, or its `owner/repo`, is that
// repository's release, whichever project the note is in.
func TestAReleaseBesideARepository(t *testing.T) {
	ctx := Context{Repo: "alexherrero/agentm", Known: known}
	eq(t, EntitiesIn("Paired with crickets v4.0.0 today.\n", ctx),
		[]string{"release:alexherrero/crickets@v4.0.0"})
	eq(t, EntitiesIn("Cut alexherrero/crickets v2.1.0.\n", ctx),
		[]string{"release:alexherrero/crickets@v2.1.0"})
	eq(t, EntitiesIn("Cut alexherrero/sherwood v2.1.0 from https://github.com/alexherrero/sherwood\n", ctx),
		[]string{"release:alexherrero/sherwood@v2.1.0", "repo:alexherrero/sherwood"})
	eq(t, EntitiesIn("Shipped **crickets [v5.0.0](https://example.com)**.\n", ctx),
		[]string{"release:alexherrero/crickets@v5.0.0"})
}

func TestAReleaseByItsAddress(t *testing.T) {
	got := EntitiesIn("Launched with [agentm v10.0.0](https://github.com/alexherrero/agentm/releases/tag/v10.0.0).\n",
		Context{Known: known})
	eq(t, got, []string{"release:alexherrero/agentm@v10.0.0", "repo:alexherrero/agentm"})
}

// With no word naming another thing, a version in a single-repo project's note
// is that project's release; a line naming one repository gives it that one.
func TestAReleaseFromTheNotesOrTheLinesRepository(t *testing.T) {
	ctx := Context{Repo: "alexherrero/agentm", Known: known}
	eq(t, EntitiesIn("Plan C shipped in v10.3.0.\n", ctx), []string{"release:alexherrero/agentm@v10.3.0"})
	eq(t, EntitiesIn("## v10.2.0\n", ctx), []string{"release:alexherrero/agentm@v10.2.0"})
	eq(t, EntitiesIn("Tagged v0.9.1 on https://github.com/alexherrero/nottingham\n", Context{}),
		[]string{"release:alexherrero/nottingham@v0.9.1", "repo:alexherrero/nottingham"})
}

// The words before a tag stop at the end of a sentence: what the sentence
// before was about does not own this one's version (#887).
func TestAReleaseAfterAnotherSentence(t *testing.T) {
	ctx := Context{Repo: "alexherrero/agentm", Known: known}
	for _, line := range []string{
		"Closed the last gap. Shipped v10.3.0.\n",
		"**Every check is green.** Released v10.3.0 today.\n",
		"That was the last of the work. v10.3.0 is out.\n",
	} {
		eq(t, EntitiesIn(line, ctx), []string{"release:alexherrero/agentm@v10.3.0"})
	}
}

// A stray version with no repository anywhere near it is no release.
func TestAStrayVersionIsNoRelease(t *testing.T) {
	if got := EntitiesIn("Upgraded to v1.2.3 yesterday.\n", Context{Known: known}); len(got) != 0 {
		t.Errorf("a stray version became %v", got)
	}
}

// A version after another thing's name belongs to that thing: a plugin, a tool.
// A pre-release, a four-part version, a two-part one and a version inside a
// path are not a release either.
func TestAVersionThatIsNotTheRepositorysIsNoRelease(t *testing.T) {
	ctx := Context{Repo: "alexherrero/agentm", Known: known}
	for _, line := range []string{
		"Installed development-lifecycle v0.44.1 from the cache.\n",
		"Ran it under agy v1.2.3 on the Mac.\n",
		"The candidate v10.4.0-rc1 is out.\n",
		"A four-part v1.2.3.4 build.\n",
		"Only v1.2 so far.\n",
		"Read plugins/cache/v0.49.0/scripts.\n",
		"See agentic-harness/CHANGELOG.md v1.4.0 and wiki/docs v2.0.0.\n",
		"Cut alexherrero/unlisted v2.1.0.\n",
		"Two repos: https://github.com/a/b and https://github.com/c/d at v1.0.0\n",
		"Paired with https://github.com/alexherrero/crickets today and shipped v10.0.0.\n",
	} {
		for _, g := range EntitiesIn(line, ctx) {
			if strings.HasPrefix(g, "release:") {
				t.Errorf("%q gave %s", line, g)
			}
		}
	}
}

// Only a repository is paged (task 202). Issues and releases, qualified or
// not, commits and changelists are indexed for search and never paged.
func TestOnlyRepositoriesArePaged(t *testing.T) {
	for uri, want := range map[string]bool{
		"repo:alexherrero/agentm":            true,
		"issue:alexherrero/agentm#466":       false,
		"release:alexherrero/agentm@v10.0.0": false,
		"issue:#466":                         false,
		"commit:8296fc5":                     false,
		"cl:99":                              false,
		"nonsense":                           false,
	} {
		if got := Paged(uri); got != want {
			t.Errorf("Paged(%q) = %v, want %v", uri, got, want)
		}
	}
}

// GitHub's own pages are not repositories: a subdomain's page, a gist, a
// project board, an organisation's forum. A real repository beside them is.
func TestGitHubsOwnPagesAreNotRepositories(t *testing.T) {
	got := Entities("Docs at https://docs.github.com/en/rest and https://gist.github.com/karpathy/442a6bf5.\n" +
		"Board: https://github.com/users/alexherrero/projects/2, forum https://github.com/orgs/community/discussions/1.\n" +
		"Code: https://github.com/alexherrero/crickets/issues/12.\n")
	// The gist's hex id still reads as a commit, which is indexed and never paged.
	eq(t, got, []string{"commit:442a6bf5", "issue:alexherrero/crickets#12", "repo:alexherrero/crickets"})
}

// From the release review (2026-09-30): versions that belong to something
// else, and the forms a release is written in that the first rule missed.
func TestTheReviewsReleaseAndIssueCases(t *testing.T) {
	ctx := Context{Repo: "alexherrero/agentm", Known: map[string]string{
		"agentm": "alexherrero/agentm", "crickets": "alexherrero/crickets"}}
	for line, want := range map[string][]string{
		// A dependency bump names someone else's repository.
		"Bump actions/checkout from v3.5.2 to v4.0.0.\n": nil,
		// A word two back names the thing the version belongs to.
		"Upgraded node to v20.11.1 on the runner.\n": nil,
		// A pre-release by its address is not the final release.
		"See https://github.com/alexherrero/agentm/releases/tag/v10.0.0-rc.1 for it.\n": {"repo:alexherrero/agentm"},
		// A bullet's dash is no word, and a possessive is its owner's.
		"- v10.0.0 shipped the vault series.\n": {"release:alexherrero/agentm@v10.0.0"},
		"agentm's v10.0.0 closed it.\n":         {"release:alexherrero/agentm@v10.0.0"},
		"crickets’s v5.0.0 paired with it.\n":   {"release:alexherrero/crickets@v5.0.0"},
		// A repository's name right before a bare number is its repository.
		"Fixed in crickets #235.\n": {"issue:alexherrero/crickets#235"},
		// And the legitimate forms still read.
		"Plan C shipped in v10.3.0.\n": {"release:alexherrero/agentm@v10.3.0"},
	} {
		got := EntitiesIn(line, ctx)
		if len(want) == 0 {
			for _, g := range got {
				if strings.HasPrefix(g, "release:") {
					t.Errorf("%q gave %s", line, g)
				}
			}
			continue
		}
		eq(t, got, want)
	}
}

// Task 186: the vault growth audit of 2026-10-03 found the builder paging
// roadmap item numbers and colours as the note's repository's issues. A
// number after a roadmap word, or six digits long, stays bare — indexed for
// search, never paged — and a pull request reference keeps its repository.
func TestARoadmapNumberOrALongNumberIsNoIssueOfTheRepository(t *testing.T) {
	ctx := Context{Repo: "alexherrero/agentm"}
	for line, want := range map[string]string{
		"Gemini-CLI excluded per ROADMAP item #15.":        "issue:#15",
		"The registry lands in V4 #30 plan 1.":             "issue:#30",
		"Deferred to post-V4 #12.":                         "issue:#12",
		"Observed during the plan #15 close-out.":          "issue:#15",
		"Task #179 shipped the entity pages.":              "issue:#179",
		"Dark mode: `--bg #191614` (Cocoa).":               "issue:#191614",
		"Two MLS numbers were removed: #41138876 in July.": "issue:#41138876",
		"Shipped in PR #553.":                              "issue:alexherrero/agentm#553",
		"- #720: an operator's filing survives.":           "issue:alexherrero/agentm#720",
		"This release ships task 182 (#797).":              "issue:alexherrero/agentm#797",
		"Recorded in ROADMAP item (#43).":                  "issue:alexherrero/agentm#43",
	} {
		got := EntitiesIn(line, ctx)
		if len(got) != 1 || got[0] != want {
			t.Errorf("%q: got %v, want [%s]", line, got, want)
		}
	}
}

// Task 187: below a project's `bare_issue_floor`, a bare number or one after
// the repository's short name stays unqualified, because the project's roadmap
// numbered its items in the same range. An explicit `PR #NN`, `issue #NN`,
// `owner/repo#NN` or GitHub address qualifies whatever the number.
func TestABareNumberBelowItsRepositorysFloorStaysUnqualified(t *testing.T) {
	floors := map[string]int{"alexherrero/agentm": 48, "alexherrero/crickets": 48}
	ctx := Context{Repo: "alexherrero/agentm", Known: known, Floors: floors}
	for line, want := range map[string]string{
		// Below the floor: bare, in parentheses, or after the repository's name.
		"Hardening II + Operator-personal (#10).":  "issue:#10",
		"Closed parent #15 after the split.":       "issue:#15",
		"#47 is the roadmap's last row.":           "issue:#47",
		"agentm #46 token-efficiency":              "issue:#46",
		"The github-projects bundle, crickets #41": "issue:#41",
		// At and above the floor, as before.
		"Fixed in #48.":              "issue:alexherrero/agentm#48",
		"Hardening I follow-up #70.": "issue:alexherrero/agentm#70",
		"Fixed in crickets #141.":    "issue:alexherrero/crickets#141",
		// Explicit, whatever the number.
		"Shipped in PR #36.":                                "issue:alexherrero/agentm#36",
		"Maps to GitHub issue #11.":                         "issue:alexherrero/agentm#11",
		"Opened pull request #35 for it.":                   "issue:alexherrero/agentm#35",
		"Merged in (PR #12).":                               "issue:alexherrero/agentm#12",
		"The board bodies live on alexherrero/crickets#13.": "issue:alexherrero/crickets#13",
		// Below the floor and after a roadmap word: unqualified, as before.
		"Excluded per ROADMAP item #15.": "issue:#15",
	} {
		got := EntitiesIn(line, ctx)
		if len(got) != 1 || got[0] != want {
			t.Errorf("%q: got %v, want [%s]", line, got, want)
		}
	}
	// An issue's address names its repository and its number.
	eq(t, EntitiesIn("See https://github.com/alexherrero/agentm/issues/12 (#12).\n", ctx),
		[]EntityURI{"issue:alexherrero/agentm#12", "repo:alexherrero/agentm"})
	// "request" alone is no pull request.
	eq(t, EntitiesIn("A feature request #20 came in.\n", ctx), []EntityURI{"issue:#20"})
}

// A project with no floor reads exactly as before, and one repository's floor
// says nothing about another's.
func TestAFloorBelongsToItsOwnRepository(t *testing.T) {
	for _, ctx := range []Context{
		{Repo: "alexherrero/agentm", Known: known},
		{Repo: "alexherrero/agentm", Known: known, Floors: map[string]int{"alexherrero/crickets": 48}},
	} {
		eq(t, EntitiesIn("Hardening II (#10), and #15 too.\n", ctx),
			[]EntityURI{"issue:alexherrero/agentm#10", "issue:alexherrero/agentm#15"})
	}
	ctx := Context{Repo: "alexherrero/agentm", Known: known, Floors: map[string]int{"alexherrero/crickets": 48}}
	eq(t, EntitiesIn("crickets #41, and agentm #41.\n", ctx),
		[]EntityURI{"issue:#41", "issue:alexherrero/agentm#41"})
}

// --- task 191: the repository a line names ----------------------------------

// The memory junk review found eleven issue pages credited to the wrong
// repository: in an agentm note, "crickets, PR #157" or a crickets ledger row
// ending "PR #188" was read as agentm's, and in a crickets note "(agentm main
// @ ea36223, PR #241)" as crickets'. Each line is the live one behind a page.
func TestAReferenceTakesTheRepositoryItsLineNames(t *testing.T) {
	ceilings := map[string]int{"alexherrero/agentm": 892, "alexherrero/crickets": 277}
	floors := map[string]int{"alexherrero/agentm": 48, "alexherrero/crickets": 48}
	agentm := Context{Repo: "alexherrero/agentm", Known: known, Floors: floors, Ceilings: ceilings}
	crickets := Context{Repo: "alexherrero/crickets", Known: known, Floors: floors, Ceilings: ceilings}
	for _, c := range []struct {
		ctx  Context
		line string
		want []string
	}{
		// The repository's name before the explicit word, a comma between or not.
		{agentm, "| 2026-07-06 | 4 new maintenance primitives (deps-currency) | crickets, PR #157 | AG Wave C |",
			[]string{"issue:alexherrero/crickets#157"}},
		{agentm, "| 2026-07-08 | Observability ledger | agentm PR #249 + crickets PR #174 | ⑩V8-13 |",
			[]string{"issue:alexherrero/agentm#249", "issue:alexherrero/crickets#174"}},
		{crickets, "closed via agentm PRs #239 and the rest", []string{"issue:alexherrero/agentm#239"}},
		// A lane label ends in the repository's name.
		{agentm, "A-crickets #189, A-agentm #291, B-agentm #289, B-crickets #188, C #290.",
			[]string{"issue:alexherrero/agentm#289", "issue:alexherrero/agentm#290", "issue:alexherrero/agentm#291",
				"issue:alexherrero/crickets#188", "issue:alexherrero/crickets#189"}},
		// A cell naming one other repository before an explicit reference.
		{agentm, "| F31 | F31 | Visitor-facing \"what is crickets\" wording | shipped | `crickets:README.md`; PR #188 | high |",
			[]string{"issue:alexherrero/crickets#188"}},
		{agentm, "> **Board:** crickets #5, feature `ag-wave-a` (issue #148) — \"AG Wave A\"",
			[]string{"issue:alexherrero/crickets#148"}},
		{agentm, "and v5.0.0 (task 101, PR #259, released) shipped from the crickets v4.0.0 plan",
			[]string{"issue:alexherrero/agentm#259"}},
		{agentm, "the crickets landings: crickets v4.0.0 (task 100, PR #257) and v5.0.0 (task 101, PR #259)",
			[]string{"issue:alexherrero/crickets#257", "issue:alexherrero/crickets#259"}},
		{crickets, "the grammar agentm's registry design just locked (agentm main @ `ea36223`, PR #241): a key",
			[]string{"issue:alexherrero/agentm#241"}},
		// A crickets plugin's name, and a later plugin of agentm's after it.
		{agentm, "not checkmarks): crickets-maintenance (4 primitives, PR #157) · crickets-developer-safety (coauthor-guard, PR #160) · agentm-personas (activation)",
			[]string{"issue:alexherrero/crickets#157", "issue:alexherrero/crickets#160"}},
		// A list keeps the repository its first number named; a name after the number.
		{agentm, "the five known overclaims (crickets #35, #36, #174; agentm #249, #239) get their fix",
			[]string{"issue:#35", "issue:#36", "issue:alexherrero/agentm#239", "issue:alexherrero/agentm#249",
				"issue:alexherrero/crickets#174"}},
		{agentm, "`observability-ledger` (#249 agentm + #174 crickets), `observability-console`",
			[]string{"issue:alexherrero/agentm#249", "issue:alexherrero/crickets#174"}},
	} {
		var got []string
		for _, u := range EntitiesIn(c.line, c.ctx) {
			if strings.HasPrefix(u, "issue:") {
				got = append(got, u)
			}
		}
		if strings.Join(got, " ") != strings.Join(c.want, " ") {
			t.Errorf("%q\n got %v\nwant %v", c.line, got, c.want)
		}
	}
}

// What the line rule leaves alone: a number with no PR or issue word, a cell
// that names the note's own repository too, a number past what the other
// repository's history reaches, and a context with no ceilings at all.
func TestTheLineRuleNeedsAnExplicitReferenceUnderTheCeiling(t *testing.T) {
	ceilings := map[string]int{"alexherrero/agentm": 892, "alexherrero/crickets": 277}
	agentm := Context{Repo: "alexherrero/agentm", Known: known, Ceilings: ceilings}
	for line, want := range map[string]string{
		"crickets Personal-notes capability, the vehicle for #402": "issue:alexherrero/agentm#402",
		// The live lines of agentm#248 and agentm#231, both agentm's own pull
		// requests: crickets is named only in a closed parenthetical, or two
		// clauses back.
		"`PLAN-relocate-pm-briefing-trigger` → legitimately queued (fresh provenance, pick up in a crickets `/work` session); the PR #248": "issue:alexherrero/agentm#248",
		"+ crickets OPINION_NAMES fix (Plan 2); V6-11 SQLite metadata (Plan 3); check-personas.py checks + the brain.md rename (PR #231":   "issue:alexherrero/agentm#231",
		"`harness/x.py`, `crickets:src/y.py`; PR #621":                           "issue:alexherrero/agentm#621",
		"Shipped as #681. The crickets half followed.":                           "issue:alexherrero/agentm#681",
		"| crickets row | done | 2026-09-02 | stays in its own cell | PR #205 |": "issue:alexherrero/agentm#205",
	} {
		got := EntitiesIn(line, agentm)
		if len(got) != 1 || got[0] != want {
			t.Errorf("%q: got %v, want [%s]", line, got, want)
		}
	}
	noClone := Context{Repo: "alexherrero/agentm", Known: known}
	eq(t, EntitiesIn("`crickets:README.md`; PR #188\n", noClone), []EntityURI{"issue:alexherrero/agentm#188"})
}

// A badge or a figure is presentation, not a mention: three README badges in
// captured pages paged a repository no note was about.
func TestAnImageOnGitHubIsNotAMentionOfItsRepository(t *testing.T) {
	for _, line := range []string{
		`<img alt="Homepage" src="https://github.com/deepseek-ai/DeepSeek-V2/blob/main/figures/badge.svg?raw=true"/>`,
		`![logo](https://github.com/deepseek-ai/DeepSeek-V2/raw/main/figures/logo.png)`,
		`<img src='https://github.com/acme/widgets/blob/main/docs/arch.jpeg'>`,
	} {
		for _, u := range EntitiesIn(line, Context{}) {
			if strings.HasPrefix(u, "repo:") {
				t.Errorf("%q paged %s", line, u)
			}
		}
	}
	// A link to the repository, or to a file in it that is not an image, still is.
	eq(t, EntitiesIn("Code at https://github.com/deepseek-ai/DeepSeek-V2/blob/main/README.md.\n", Context{}),
		[]EntityURI{"repo:deepseek-ai/deepseek-v2"})
	eq(t, EntitiesIn("[repo](https://github.com/deepseek-ai/DeepSeek-V2)\n", Context{}),
		[]EntityURI{"repo:deepseek-ai/deepseek-v2"})
}

// The review of #893 (task 191, #895): a number inheriting a list the clause
// rule started is held to the ceiling that gated the start. The list passed
// its repository on without the gate, so agentm's own #829 and #681 went to
// crickets. (A list started by a written name is not held to it; see
// TestAWrittenListIsNotHeldToTheCeiling.)
func TestAnInheritedNumberIsHeldToTheCeiling(t *testing.T) {
	ceilings := map[string]int{"alexherrero/agentm": 892, "alexherrero/crickets": 277}
	agentm := Context{Repo: "alexherrero/agentm", Known: known, Ceilings: ceilings}
	for line, want := range map[string][]EntityURI{
		"crickets-maintenance (PR #157, #829)":   {"issue:alexherrero/agentm#829", "issue:alexherrero/crickets#157"},
		"`crickets:README.md`; PR #188 and #681": {"issue:alexherrero/agentm#681", "issue:alexherrero/crickets#188"},
		// Under the ceiling, the list still keeps its repository.
		"crickets-maintenance (PR #157, #160)": {"issue:alexherrero/crickets#157", "issue:alexherrero/crickets#160"},
	} {
		eq(t, EntitiesIn(line, agentm), want)
	}
}

// A link to the repository wrapped around an image is a link: the bracket the
// image check reads is the one that pairs with the link's `](`, not the last
// one before the address (#895).
func TestALinkWrappingAnImageStillNamesTheRepository(t *testing.T) {
	eq(t, EntitiesIn("[![logo](https://example.com/logo.png)](https://github.com/acme/widgets)\n", Context{}),
		[]EntityURI{"repo:acme/widgets"})
	eq(t, EntitiesIn("[see [the docs]](https://github.com/acme/widgets)\n", Context{}),
		[]EntityURI{"repo:acme/widgets"})
	// The image inside is still an image.
	eq(t, EntitiesIn("[![logo](https://github.com/acme/widgets/raw/main/logo.png)](https://example.com/)\n", Context{}), nil)
	// A linked badge: the image pages nothing, and the link around it, to the
	// repository's own CI page or licence, names the repository as any link
	// does — the design's rule is the address used as an image (#895).
	eq(t, EntitiesIn("[![CI](https://github.com/acme/widgets/actions/workflows/ci.yml/badge.svg)](https://github.com/acme/widgets/actions/workflows/ci.yml)\n", Context{}),
		[]EntityURI{"repo:acme/widgets"})
	eq(t, EntitiesIn("[![License](https://img.shields.io/github/license/acme/widgets)](https://github.com/acme/widgets/blob/main/LICENSE)\n", Context{}),
		[]EntityURI{"repo:acme/widgets"})
}

// The second review (#895): a list started by a name written in the text keeps
// its repository past a stale ceiling, as the same number written alone does;
// only a list the clause rule started is held to it.
func TestAWrittenListIsNotHeldToTheCeiling(t *testing.T) {
	ceilings := map[string]int{"alexherrero/agentm": 892, "alexherrero/crickets": 277}
	agentm := Context{Repo: "alexherrero/agentm", Known: known, Ceilings: ceilings}
	eq(t, EntitiesIn("filed crickets #276, #280\n", agentm),
		[]EntityURI{"issue:alexherrero/crickets#276", "issue:alexherrero/crickets#280"})
	eq(t, EntitiesIn("filed crickets #280\n", agentm), []EntityURI{"issue:alexherrero/crickets#280"})
}

// An escaped bracket in an image's alt text is text, not a bracket (#895).
func TestAnEscapedBracketDoesNotPairInTheImageCheck(t *testing.T) {
	eq(t, EntitiesIn("![CI \\]](https://github.com/acme/widgets/actions/workflows/ci.yml/badge.svg)\n", Context{}), nil)
	eq(t, EntitiesIn("[see \\[x](https://github.com/acme/widgets)\n", Context{}),
		[]EntityURI{"repo:acme/widgets"})
}

// The third review (#895): a number the ceiling refuses does not end the list
// — the list goes on past it — and a backslash that is itself escaped does not
// escape the bracket after it.
func TestARefusedNumberDoesNotEndTheList(t *testing.T) {
	ceilings := map[string]int{"alexherrero/agentm": 892, "alexherrero/crickets": 277}
	agentm := Context{Repo: "alexherrero/agentm", Known: known, Ceilings: ceilings}
	eq(t, EntitiesIn("crickets-maintenance (PR #157, #829, #160)\n", agentm),
		[]EntityURI{"issue:alexherrero/agentm#829", "issue:alexherrero/crickets#157", "issue:alexherrero/crickets#160"})
}

func TestAnEscapedBackslashLeavesTheBracketReal(t *testing.T) {
	eq(t, EntitiesIn("[![C:\\\\](https://img.example/x.svg)](https://github.com/acme/widgets)\n", Context{}),
		[]EntityURI{"repo:acme/widgets"})
	eq(t, EntitiesIn("![C:\\\\](https://github.com/acme/widgets/actions/workflows/ci.yml/badge.svg)\n", Context{}), nil)
}
