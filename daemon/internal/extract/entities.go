package extract

import (
	"path"
	"regexp"
	"sort"
	"strconv"
	"strings"
)

// An entity reference is a mention of something that exists outside this note
// and is referred to by a stable identifier — an issue, a pull request, a
// repository, a commit.
//
// Indexing these is what makes an entity timeline possible *before* any `person`
// type exists: every note mentioning a given issue is one lookup away, and the
// rollup that eventually summarizes it is built from that set rather than from a
// directory scan. It is regex over text with no model involved, and it creates
// no new type, so the taxonomy's growth rule is untouched.

// EntityURI is a namespaced identifier, so two kinds of thing can never collide
// in the index: `issue:owner/repo#123` is not `repo:owner/repo`.
type EntityURI = string

var (
	// `owner/repo#123` — a fully-qualified issue or pull request.
	qualifiedIssueRe = regexp.MustCompile(`\b([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(\d+)\b`)

	// `#123` on its own. Deliberately requires a word boundary before the hash
	// and at least two digits, because `#1` is as often a list marker or a
	// heading fragment as a reference, and a tag like `#todo` is not a number.
	bareIssueRe = regexp.MustCompile(`(^|[\s(\[])#(\d{2,})\b`)

	// A GitHub-shaped repository path. Requires the host, because `a/b` on its
	// own is a path far more often than a repository.
	//
	// Matched greedily and trimmed afterwards rather than terminated by a
	// character class. The first version required an explicit terminator and so
	// missed `github.com/owner/repo,` — a comma was not in the class, and the
	// list of punctuation that can follow a URL in prose is longer than it looks.
	// Trimming what a repository name cannot end with is the smaller claim.
	repoURLRe = regexp.MustCompile(`\bgithub\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)`)

	// A full or abbreviated commit hash. Seven is the shortest git abbreviates
	// to; below that the false-positive rate against ordinary hex-looking words
	// stops being worth the recall.
	commitRe = regexp.MustCompile(`\b([0-9a-f]{7,40})\b`)

	// A changelist, the other system's identifier form.
	changelistRe = regexp.MustCompile(`\bcl/(\d+)\b`)

	// An issue or pull request by its GitHub address. The link names its repo,
	// so it is qualified whatever the note is about (task 179).
	issueURLRe = regexp.MustCompile(`\bgithub\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/(?:issues|pull)/(\d+)\b`)

	// A release by its GitHub address: `…/releases/tag/v1.2.3`.
	releaseURLRe = regexp.MustCompile(`\bgithub\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/releases/tag/(v\d+\.\d+\.\d+)\b`)

	// A version tag in prose. Only the three-part `vX.Y.Z` form: a two-part
	// `v1.2` is as often a model or a document revision as a release.
	versionRe = regexp.MustCompile(`v\d+\.\d+\.\d+`)

	// An `owner/repo` written out in prose, the word before a version tag.
	ownerRepoRe = regexp.MustCompile(`^[a-z0-9_.-]+/[a-z0-9_.-]+$`)
)

// Context is what a note's place tells the extractor about the repository a
// bare reference means (task 179). The zero value is no context, which is how
// `Entities` behaves: a bare `#12` stays `issue:#12` and a version tag with no
// repository beside it is no release.
type Context struct {
	// Repo is the one repository the note's project lists, as `owner/repo` in
	// lower case, or "" when the note belongs to no project or its project
	// lists none or several. A bare `#12` in the note is `issue:<Repo>#12`.
	Repo string
	// Known maps a repository's short name, in lower case, to its `owner/repo`
	// for every repository a project lists, so "crickets v4.0.0" in any note
	// names crickets' release. A short name two repositories share is left out.
	Known map[string]string
	// Floors maps a repository's `owner/repo` to its project's
	// `bare_issue_floor` (task 187). Below it a bare `#15`, or one after the
	// repository's short name, stays `issue:#15`: the project's notes used the
	// same numbers for its roadmap's items. A repository with no floor is
	// absent.
	Floors map[string]int
	// Ceilings maps a repository's `owner/repo` to the highest `#N` its clone's
	// commit subjects cite (task 191). A reference the line gives to another
	// repository than the note's moves there only at or under that number: a
	// number past it is one that repository never had. With no ceiling for a
	// repository, nothing moves to it on the line's word.
	Ceilings map[string]int
}

// releaseWords are the words that may stand right before a version tag that
// belongs to the note's own repository: prepositions, articles and the words a
// release is spoken of with. Any other word names the thing the version belongs
// to — a tool, a plugin, a model — and a version after it is not the repo's.
// Drawn from the live vault on 2026-09-29: of the ~3,400 version tags in it,
// these and a repository's own name stand before nearly every one that is a
// release, and "agy", "desktop" or a plugin's hyphenated name before the rest.
var releaseWords = map[string]bool{
	"the": true, "in": true, "at": true, "as": true, "since": true, "to": true,
	"for": true, "of": true, "on": true, "after": true, "before": true,
	"from": true, "into": true, "through": true, "with": true, "and": true,
	"or": true, "a": true, "is": true, "was": true, "until": true, "by": true,
	"shipped": true, "ship": true, "ships": true, "released": true,
	"release": true, "releases": true, "tag": true, "tagged": true, "cut": true,
	"create": true, "view": true, "version": true, "changelog": true,
	"changelog.md": true, "pair": true, "paired": true, "bump": true,
	"bumped": true, "landed": true, "lands": true, "launched": true,
	"deployed": true, "merged": true, "published": true, "promoted": true,
	"reopened": true, "closed": true, "fixed": true, "shipping": true,
	"via": true, "per": true,
}

// Paged reports whether an entity may have a page of its own: a repository.
// Everything else the extractor finds is indexed for search and never paged.
//
// Task 179 paged a repo-qualified issue and a release too. The vault audit of
// 2026-11-13 found 246 of 303 entity pages were those: a number with a list
// of the notes that mention it, which says nothing a search for the number
// does not (task 202). A commit, a changelist and a bare `#12` were never
// paged. People are paged separately, from the operator's people file.
func Paged(uri EntityURI) bool {
	kind, _, ok := strings.Cut(uri, ":")
	return ok && kind == "repo"
}

// Entities pulls every external reference out of a note, with no context.
func Entities(body string) []EntityURI { return EntitiesIn(body, Context{}) }

// EntitiesIn pulls every external reference out of a note, qualifying what the
// note's context allows.
//
// Returned sorted and deduped, because these become index rows and a derived
// row set that varied between runs would make every rebuild a diff.
//
// Fenced code is skipped for the same reason links skip it: a commit hash in a
// worked example is a sample, not a reference to something this note is about.
func EntitiesIn(body string, ctx Context) []EntityURI {
	seen := map[string]bool{}
	var out []EntityURI
	add := func(uri string) {
		if !seen[uri] {
			seen[uri] = true
			out = append(out, uri)
		}
	}

	inFence := false
	for _, line := range strings.Split(body, "\n") {
		if fenceRe.MatchString(line) {
			inFence = !inFence
			continue
		}
		if inFence {
			continue
		}

		// Qualified issues first, and their spans are remembered, so the bare-issue
		// pass does not also record `#123` out of `owner/repo#123` as if it were a
		// reference to a different, local issue.
		qualified := map[int]bool{}
		// The repositories this line names, for a version tag on it.
		lineRepos := map[string]bool{}
		for _, m := range qualifiedIssueRe.FindAllStringSubmatchIndex(line, -1) {
			repo := strings.ToLower(line[m[2]:m[3]])
			num := line[m[4]:m[5]]
			add("issue:" + repo + "#" + num)
			lineRepos[repo] = true
			for i := m[0]; i < m[1]; i++ {
				qualified[i] = true
			}
		}

		// An issue by its address. Its number, written bare beside the link —
		// `[#690](https://github.com/o/r/pull/690)` — is the same issue, so the
		// bare pass takes the link's repository for it.
		linked := map[string]string{}
		for _, m := range issueURLRe.FindAllStringSubmatch(line, -1) {
			repo := strings.ToLower(m[1])
			if reservedOwner(repo) {
				continue
			}
			add("issue:" + repo + "#" + m[2])
			linked[m[2]] = repo
		}

		listRepo, listEnd, listGated := "", 0, false
		for _, m := range bareIssueRe.FindAllStringSubmatchIndex(line, -1) {
			if qualified[m[0]] || qualified[m[1]-1] {
				continue
			}
			num := line[m[4]:m[5]]
			before := strings.ToLower(wordBefore(line, m[3]))
			named := ctx.Known[possessive(before)]
			if named == "" {
				// "crickets, PR #157", "A-crickets #189" (task 191).
				named = repoBeforeRef(line, m[3], ctx)
			}
			if named == "" {
				// "(#249 agentm + #174 crickets)" (task 191).
				named = repoAfterNumber(line, m[5], ctx)
			}
			inherited, gated := false, false
			inList := listRepo != "" && listSepRe.MatchString(line[listEnd:m[3]])
			refused := inList && listGated && !underCeiling(ctx, listRepo, num)
			if named == "" && inList && !refused {
				// "crickets #35, #36, #174": a list keeps its repository (task
				// 191). A list the clause rule started keeps it only within the
				// ceiling that gated the start; one started by a written name
				// keeps it as that name would alone (#895).
				named, inherited = listRepo, true
			}
			if named == "" && explicitRef(line, m[3]) {
				// "`crickets:README.md`; PR #188" in an agentm note (task 191).
				named = clauseRepo(line[:m[3]], num, ctx)
				gated = named != ""
			}
			if named == "" && refused {
				// Over the ceiling: this number is the note's own, and the list
				// goes on past it (#895).
				listEnd = m[5]
			} else {
				listRepo, listEnd, listGated = named, m[5], gated || (inherited && listGated)
			}
			switch {
			case linked[num] != "":
				add("issue:" + linked[num] + "#" + num)
			case !refShaped(line[m[2]:m[3]], before, num):
				// "ROADMAP item #15", "V4 #30", a colour `#191614`: a number,
				// but not one of the repository's (task 186).
				add("issue:#" + num)
			case belowFloor(ctx, named, num) && !explicitRef(line, m[3]):
				// "Hardening II (#10)", "crickets #41": below the floor the
				// project's roadmap numbered its items in the same range, and
				// only an explicit `PR #12` or `issue #12` says which (task 187).
				add("issue:#" + num)
			case named != "":
				// "Fixed in crickets #235": the word before names the repository.
				add("issue:" + named + "#" + num)
			case ctx.Repo != "":
				add("issue:" + ctx.Repo + "#" + num)
			default:
				add("issue:#" + num)
			}
		}

		for _, m := range repoURLRe.FindAllStringSubmatchIndex(line, -1) {
			if !onGitHubItself(line, m[0]) {
				continue
			}
			if imageOnGitHub(line, m[0], m[1]) {
				// A badge or a figure shown from the repository is presentation:
				// it says nothing about what the note is about (task 191).
				continue
			}
			repo := strings.TrimSuffix(line[m[2]:m[3]], ".git")
			repo = strings.TrimRight(repo, "./-")
			if strings.Count(repo, "/") != 1 || strings.HasSuffix(repo, "/") || reservedOwner(repo) {
				continue
			}
			add("repo:" + strings.ToLower(repo))
			lineRepos[strings.ToLower(repo)] = true
		}

		// Releases: by their address, then by a version tag in the prose.
		for _, m := range releaseURLRe.FindAllStringSubmatchIndex(line, -1) {
			if !versionEndsHere(line, m[1]) {
				continue // `…/tag/v10.0.0-rc.1` is a pre-release, not v10.0.0
			}
			add("release:" + strings.ToLower(line[m[2]:m[3]]) + "@" + line[m[4]:m[5]])
		}
		foreign := foreignRepoOnLine(line, lineRepos, ctx)
		for _, m := range versionRe.FindAllStringIndex(line, -1) {
			if repo := releaseRepo(line, m[0], m[1], lineRepos, foreign, ctx); repo != "" {
				add("release:" + repo + "@" + line[m[0]:m[1]])
			}
		}

		for _, m := range changelistRe.FindAllStringSubmatch(line, -1) {
			add("cl:" + m[1])
		}

		for _, m := range commitRe.FindAllStringSubmatch(line, -1) {
			h := m[1]
			// All-digit runs are dates, counts and issue numbers far more often
			// than commits. A hash worth recording has at least one hex letter.
			if !strings.ContainsAny(h, "abcdef") {
				continue
			}
			add("commit:" + h)
		}
	}

	sort.Strings(out)
	return out
}

// releaseRepo decides which repository the version tag at line[start:end]
// belongs to, or "" when it cannot tell. The two words before it are read in
// turn, past release words and other versions: a repository's own name or a
// known `owner/repo` names it; any other word names what the version belongs
// to — a tool, a plugin, `node` — and it is no release of a repository. With
// neither word deciding, the one repository the line names, or the note's own,
// takes it; a line naming one repository in a note of another, or naming a
// repository no project lists (`Bump actions/checkout from v3.5.2 to v4.0.0`),
// is ambiguous and gives none.
func releaseRepo(line string, start, end int, lineRepos map[string]bool, foreign bool, ctx Context) string {
	// The tag must stand alone: not inside a word, a path or a URL (a release
	// URL is read by its own pattern), and not the head of a longer version or
	// a pre-release.
	if start > 0 {
		switch c := line[start-1]; {
		case c == '/' || c == '.' || c == '-' || c == '_' || c == '@' || c == '#' ||
			(c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9'):
			return ""
		}
	}
	if !versionEndsHere(line, end) {
		return ""
	}
	at := start
	for i := 0; i < 2; i++ {
		raw, from := wordBeforeAt(line, at)
		// A full stop after the word ends its sentence: what comes before it
		// says nothing about whose version this is (#887).
		if strings.HasSuffix(strings.TrimRight(line[from:at], " \t[(*`\""), ".") {
			break
		}
		at = from
		word := possessive(strings.ToLower(strings.Trim(raw, "-_")))
		switch {
		case word == "" || releaseWords[word] || allDigits(word) ||
			versionRe.MatchString(word) && len(versionRe.FindString(word)) == len(word):
			// A release word, another version, or a number (`#466 after v10.0.0`)
			// says nothing about whose version this is; read the word before.
			continue
		case ownerRepoRe.MatchString(word):
			if lineRepos[word] || knownRepo(ctx, word) {
				return word
			}
			return ""
		case ctx.Known[word] != "":
			return ctx.Known[word]
		default:
			return ""
		}
	}
	if foreign {
		return ""
	}
	if len(lineRepos) == 1 {
		for r := range lineRepos {
			if ctx.Repo == "" || ctx.Repo == r {
				return r
			}
		}
		return ""
	}
	if len(lineRepos) == 0 {
		return ctx.Repo
	}
	return ""
}

// versionEndsHere reports whether a version ending at line[end] stops there: it
// is not followed by a letter, a digit, `-`, `_` or `+` (a pre-release or a
// build), or by `.` and a digit (a longer version).
func versionEndsHere(line string, end int) bool {
	if end >= len(line) {
		return true
	}
	c := line[end]
	if c == '-' || c == '_' || c == '+' || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
		(c >= '0' && c <= '9') {
		return false
	}
	return !(c == '.' && end+1 < len(line) && line[end+1] >= '0' && line[end+1] <= '9')
}

// foreignRepoOnLine reports whether the line names an `owner/repo` no project
// lists and no link on the line points at — a dependency, most often — which
// makes a version on it nobody's release unless a word right before it says
// whose.
func foreignRepoOnLine(line string, lineRepos map[string]bool, ctx Context) bool {
	for _, w := range strings.FieldsFunc(line, func(r rune) bool {
		return !(r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' || r >= '0' && r <= '9' ||
			r == '-' || r == '_' || r == '.' || r == '/')
	}) {
		w = strings.ToLower(strings.Trim(w, "./-_"))
		if strings.Count(w, "/") != 1 || !ownerRepoRe.MatchString(w) || strings.Contains(w, ".md") {
			continue
		}
		if !lineRepos[w] && !knownRepo(ctx, w) {
			return true
		}
	}
	return false
}

// allDigits reports whether w is a number, an issue's or a count.
func allDigits(w string) bool {
	if w == "" {
		return false
	}
	for _, c := range w {
		if c < '0' || c > '9' {
			return false
		}
	}
	return true
}

// roadmapWordRe is a word that numbers something other than an issue: a
// roadmap's items, a plan's steps, a task, a track, or a version line read as
// a bucket ("V4 #30", "v3.0 #33", "post-V4 #12"). A three-part version is a
// release, so "v10.4.0 (#797)" is not one of these.
var roadmapWordRe = regexp.MustCompile(`^(?:items?|roadmap(?:-[\w.]+)?|plans?|features?|phases?|steps?|parts?|waves?|tracks?|tasks?|rows?|ideas?|catalog|master|(?:post-|pre-)?v\d+(?:\.\d+)?)$`)

// refShaped reports whether a bare `#num` reads as an issue or pull request
// number at all (task 186, the vault growth audit of 2026-10-03). Six digits or
// more is a colour or a listing number, never an issue; a number after a
// roadmap word is that roadmap's. A number in parentheses or brackets — the
// `(#851)` a squash merge leaves — always is one.
func refShaped(opener, before, num string) bool {
	if len(num) >= 6 {
		return false
	}
	if opener == "(" || opener == "[" {
		return true
	}
	return !roadmapWordRe.MatchString(strings.Trim(before, ".:,;"))
}

// belowFloor reports whether a bare `#num` falls under the floor of the
// repository it would qualify to: the one the word before names, else the
// note's own.
func belowFloor(ctx Context, named, num string) bool {
	repo := named
	if repo == "" {
		repo = ctx.Repo
	}
	floor := ctx.Floors[repo]
	if floor == 0 {
		return false
	}
	n, err := strconv.Atoi(num)
	return err == nil && n < floor
}

// explicitWords say that the number after them is an issue or a pull request.
var explicitWords = map[string]bool{"pr": true, "prs": true, "pull": true, "pulls": true,
	"issue": true, "issues": true}

// explicitRef reports whether the bare number whose `#` sits at line[i] is
// written as an issue or a pull request: "PR #12", "issue #12", "pull request
// #12". An `owner/repo#12` and an address are explicit too, and are qualified
// before this is asked.
func explicitRef(line string, i int) bool {
	w, at := wordBeforeAt(line, i)
	w = strings.ToLower(w)
	if explicitWords[w] {
		return true
	}
	if w == "request" || w == "requests" {
		prev, _ := wordBeforeAt(line, at)
		return strings.ToLower(prev) == "pull"
	}
	return false
}

// repoBeforeRef is the repository a known short name names when it stands in
// front of the explicit word before a number — "crickets PR #157", "crickets,
// PR #157", "agentm PRs #239", "crickets pull request #12" — or ends the
// hyphenated label right before it, "A-crickets #189" (task 191). "" otherwise.
func repoBeforeRef(line string, i int, ctx Context) string {
	w, at := wordBeforeAt(line, i)
	lw := strings.ToLower(w)
	if lw == "request" || lw == "requests" {
		if w, at = wordBeforeAt(line, at); strings.ToLower(w) != "pull" {
			return ""
		}
		lw = "pull"
	}
	if explicitWords[lw] {
		j := at
		for j > 0 && (line[j-1] == ',' || line[j-1] == ' ') {
			j--
		}
		prev, _ := wordBeforeAt(line, j)
		return ctx.Known[possessive(strings.ToLower(prev))]
	}
	if k := strings.LastIndex(lw, "-"); k > 0 && k < len(lw)-1 {
		return ctx.Known[lw[k+1:]]
	}
	return ""
}

// clauseRepo is the repository an explicit reference belongs to when the
// clause it sits in names another repository than the note's (task 191):
// "`crickets:README.md`; PR #188" in an agentm ledger, "crickets v4.0.0 (task
// 100, PR #257" in an agentm plan, "(agentm main @ ea36223, PR #241)" in a
// crickets one. The nearest repository named before the reference decides, read
// back to the start of its table cell, its sentence or its `·` item, and no
// further than one `;` clause; a name inside a parenthetical that has already
// closed does not count ("(… a crickets /work session); PR #248" is agentm's).
// The number has to be within that repository's ceiling, so a number only the
// note's own repository reached stays the note's. "" when nothing moves it.
func clauseRepo(before, num string, ctx Context) string {
	if ctx.Repo == "" {
		return ""
	}
	v := outsideClosedParens(before)
	for _, sep := range []string{"|", " · ", ". "} {
		if i := strings.LastIndex(v, sep); i >= 0 {
			v = v[i+len(sep):]
		}
	}
	clauses := strings.Split(v, ";")
	look := []string{clauses[len(clauses)-1]}
	if len(clauses) > 1 {
		look = append(look, clauses[len(clauses)-2])
	}
	for _, clause := range look {
		repo := lastRepoNamed(clause, ctx)
		if repo == "" {
			continue
		}
		if repo == ctx.Repo {
			return ""
		}
		if ctx.Ceilings[repo] > 0 && underCeiling(ctx, repo, num) {
			return repo
		}
		return ""
	}
	return ""
}

// underCeiling reports whether num is within the highest `#N` repo's clone
// cites. A repository with no ceiling known puts no bound on it.
func underCeiling(ctx Context, repo, num string) bool {
	ceiling := ctx.Ceilings[repo]
	if ceiling == 0 {
		return true
	}
	n, err := strconv.Atoi(num)
	return err == nil && n <= ceiling
}

// outsideClosedParens is s with everything inside a parenthetical that closes
// before its end blanked out, so only what is still open at the end is read.
func outsideClosedParens(s string) string {
	b := []byte(s)
	depth := 0
	for i := len(b) - 1; i >= 0; i-- {
		switch {
		case b[i] == ')':
			depth++
			b[i] = ' '
		case b[i] == '(' && depth > 0:
			depth--
			b[i] = ' '
		case depth > 0:
			b[i] = ' '
		}
	}
	return string(b)
}

// lastRepoNamed is the last known repository the text names: by its short
// name, possessive or not ("agentm's"), at the head of a path ("crickets:"),
// or at the head of a hyphenated name ("crickets-maintenance", a crickets
// plugin). "" when it names none.
func lastRepoNamed(text string, ctx Context) string {
	last := ""
	for _, w := range strings.FieldsFunc(strings.ToLower(text), func(r rune) bool {
		return !(r >= 'a' && r <= 'z' || r >= '0' && r <= '9' || r == '-' || r == '_' || r == '\'' || r == '’')
	}) {
		w = possessive(w)
		if repo := ctx.Known[w]; repo != "" {
			last = repo
		} else if i := strings.Index(w, "-"); i > 0 && ctx.Known[w[:i]] != "" {
			last = ctx.Known[w[:i]]
		}
	}
	return last
}

// repoAfterNumber is the repository a known short name right after the number
// names: "(#249 agentm + #174 crickets)" (task 191).
func repoAfterNumber(line string, end int, ctx Context) string {
	rest := strings.TrimLeft(line[end:], " \t")
	k := 0
	for k < len(rest) {
		c := rest[k]
		if (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '-' || c == '_' {
			k++
			continue
		}
		break
	}
	return ctx.Known[strings.ToLower(rest[:k])]
}

// listSep reports whether what stands between two references is only a list's
// joints — "crickets #35, #36, #174", "#239/#240", "#12 and #13" — so the
// second one is read as the first one's repository's (task 191).
var listSepRe = regexp.MustCompile(`^[\s,/&]*(?:(?:and|or)\s+)?$`)

// imageOnGitHub reports whether the repository address at line[start:end] is
// an image shown from it: the source of an `<img>` or a markdown image, or a
// `blob/` or `raw/` path to an image file.
func imageOnGitHub(line string, start, end int) bool {
	head := strings.TrimSuffix(strings.TrimSuffix(line[:start], "www."), "https://")
	head = strings.TrimSuffix(head, "http://")
	if strings.HasSuffix(head, `src="`) || strings.HasSuffix(head, `src='`) || strings.HasSuffix(head, "src=") {
		return true
	}
	if strings.HasSuffix(head, "](") {
		// The `[` that pairs with this `]`, not the last one before it: in
		// `[![logo](…)](github.com/o/r)` the last `[` is the nested image's, and
		// the address is the outer link's (#895).
		if open := pairedBracket(head, len(head)-2); open > 0 && head[open-1] == '!' {
			return true
		}
	}
	rest := line[end:]
	if !strings.HasPrefix(rest, "/blob/") && !strings.HasPrefix(rest, "/raw/") {
		return false
	}
	if k := strings.IndexAny(rest, " \t\"'()<>"); k >= 0 {
		rest = rest[:k]
	}
	if k := strings.IndexAny(rest, "?#"); k >= 0 {
		rest = rest[:k]
	}
	switch strings.ToLower(path.Ext(rest)) {
	case ".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico":
		return true
	}
	return false
}

// pairedBracket is the index of the `[` that pairs with the `]` at s[close],
// counting nested pairs; -1 when none does.
func pairedBracket(s string, close int) int {
	depth := 0
	for i := close; i >= 0; i-- {
		if escaped(s, i) {
			continue // an escaped bracket is text (#895)
		}
		switch s[i] {
		case ']':
			depth++
		case '[':
			depth--
			if depth == 0 {
				return i
			}
		}
	}
	return -1
}

// escaped reports whether s[i] is escaped: an odd run of backslashes before
// it. `\\]` is an escaped backslash and a real bracket.
func escaped(s string, i int) bool {
	n := 0
	for j := i - 1; j >= 0 && s[j] == '\\'; j-- {
		n++
	}
	return n%2 == 1
}

// possessive drops a trailing "'s" or "’s": "agentm's v10.0.0" is agentm's.
func possessive(w string) string {
	for _, suffix := range []string{"'s", "’s"} {
		if strings.HasSuffix(w, suffix) {
			return strings.TrimSuffix(w, suffix)
		}
	}
	return w
}

// onGitHubItself reports whether the `github.com` at line[i:] is the host
// itself and not a subdomain of it: `docs.github.com/en/rest` is a manual page
// and `gist.github.com/karpathy/<id>` a gist, and neither names a repository.
func onGitHubItself(line string, i int) bool {
	return i == 0 || line[i-1] != '.'
}

// reservedFirstSegments are GitHub's own pages at the place a repository's
// owner would be: `github.com/users/alexherrero/projects/2` is a project board,
// `github.com/orgs/community/discussions` a forum.
var reservedFirstSegments = map[string]bool{
	"users": true, "orgs": true, "organizations": true, "settings": true,
	"sponsors": true, "marketplace": true, "apps": true, "topics": true,
	"features": true, "enterprise": true, "login": true, "about": true,
	"pricing": true, "collections": true, "trending": true, "notifications": true,
	"codespaces": true, "search": true, "explore": true, "site": true,
	"security": true, "customer-stories": true, "readme": true, "events": true,
	"new": true, "account": true, "pulls": true, "issues": true,
}

// reservedOwner reports whether an `owner/repo` is one of GitHub's own pages.
func reservedOwner(repo string) bool {
	owner, _, _ := strings.Cut(strings.ToLower(repo), "/")
	return reservedFirstSegments[owner]
}

// knownRepo reports whether repo is one a project lists.
func knownRepo(ctx Context, repo string) bool {
	for _, r := range ctx.Known {
		if r == repo {
			return true
		}
	}
	return false
}

// wordBefore is the word right before position i, past spaces and the
// markdown around a link or an emphasis: `[`, `(`, `*`, `_`, a backtick and a
// quote. Empty when the line starts there or punctuation stands between.
func wordBefore(line string, i int) string {
	w, _ := wordBeforeAt(line, i)
	return w
}

// wordBeforeAt is wordBefore and the index the word starts at, so a caller can
// read the word before that one. An apostrophe inside the word is kept, so a
// possessive arrives whole.
func wordBeforeAt(line string, i int) (string, int) {
	j := i
	for j > 0 && strings.ContainsRune(" \t[(*`\"", rune(line[j-1])) {
		j--
	}
	k := j
	for k > 0 {
		c := line[k-1]
		if (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
			c == '-' || c == '_' || c == '.' || c == '/' || c == '\'' {
			k--
			continue
		}
		// The typographic apostrophe, three bytes in UTF-8.
		if k >= 3 && line[k-3:k] == "’" {
			k -= 3
			continue
		}
		break
	}
	return strings.Trim(line[k:j], "./'"), k
}
