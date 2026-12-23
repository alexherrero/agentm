package recallhook

import (
	"fmt"
	"regexp"
	"slices"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// What the always-load tier sends (operator decision D2, vault task 218). Claude
// Code replaces a hook's output past 10,000 characters with a short preview, so
// sending every `standards/` file whole meant the model read almost none of it.
// What is sent fits the host (limits.go):
//   - user-preferences whole, and any entry of at most smallChars characters;
//   - the security note whole on Antigravity, where it fits. On Claude Code, and
//     wherever it does not fit, a digest of it: where each secret lives, and that
//     a value is never printed;
//   - one pointer line for every other entry.
//
// An entry that should go whole and would pass the cap is sent as a pointer
// that says so, so the cap holds however the operator's notes grow.
const (
	wholeSlug   = "user-preferences"
	digestSlug  = "security-and-secret-governance"
	pointerSlug = "storage-rules" // always a pointer: the daemon reads its routing table, a session doesn't

	smallChars        = 1_500
	digestBulletChars = 150
	digestIntroChars  = 240
	digestMaxBullets  = 16
	maxPointers       = 10
	pointerGistChars  = 110

	digestRule = "**Never print, quote, echo or reproduce a secret's value** — not in a note, " +
		"a commit, a log line, a chat reply or a test. Name the key, the file or the keychain item instead."
)

// entry is one always-load note, read.
type entry struct {
	slug string
	path string
	fm   map[string]string
	body string
}

// priorityRank orders the tier: `priority: high` first, `low` last.
func priorityRank(fm map[string]string) int {
	switch strings.ToLower(pytext.Strip(fm["priority"])) {
	case "high":
		return 0
	case "low":
		return 2
	}
	return 1
}

var clauseEnd = regexp.MustCompile(`\. |; | — `)

// firstClause is a bullet's opening clause: up to the first sentence or dash.
func firstClause(text string) string {
	flat := pytext.Fold(text)
	from := len(pytext.Head(flat, 20))
	if m := clauseEnd.FindStringIndex(flat[from:]); m != nil {
		flat = flat[:from+m[0]]
	}
	return strings.TrimRight(oneLine(flat, digestBulletChars), ".")
}

// secretsDigest says where each secret lives, from the note's first section:
// its heading, its opening paragraph and the first clause of each bullet. The
// rule never to print a value is always added, in this function's words.
func secretsDigest(body string) string {
	lines := strings.Split(body, "\n")
	isHeading := func(l string) bool { return strings.HasPrefix(l, "## ") }
	var out []string
	if start := slices.IndexFunc(lines, isHeading); start >= 0 {
		section := lines[start+1:]
		if end := slices.IndexFunc(section, isHeading); end >= 0 {
			section = section[:end]
		}
		out = append(out, "**"+pytext.Strip(lines[start][3:])+"**")
		var intro, bullets []string
		inBullet := false
		for _, l := range section {
			switch {
			case strings.HasPrefix(l, "- "):
				bullets = append(bullets, l[2:])
				inBullet = true
			case inBullet && strings.HasPrefix(l, "  "):
				bullets[len(bullets)-1] += " " + pytext.Strip(l)
			case len(bullets) == 0 && pytext.Strip(l) != "":
				intro = append(intro, pytext.Strip(l))
			case pytext.Strip(l) == "":
				inBullet = false
			}
		}
		if len(intro) > 0 {
			out = append(out, oneLine(strings.Join(intro, " "), digestIntroChars))
		}
		for _, b := range bullets[:min(len(bullets), digestMaxBullets)] {
			out = append(out, "- "+firstClause(b))
		}
		if more := len(bullets) - digestMaxBullets; more > 0 {
			out = append(out, fmt.Sprintf("- … and %d more in the full note", more))
		}
	}
	return redact(strings.Join(append(out, digestRule), "\n"))
}

// pointer is one line naming a note that is not sent whole.
func pointer(e entry, why string) string {
	gist := oneLine(e.fm["summary"], pointerGistChars)
	if gist == "" {
		gist = oneLine(firstProseLine(e.body), pointerGistChars)
	}
	line := "- **" + e.slug + "** — `" + e.path + "`"
	if gist != "" {
		line += " — " + gist
	}
	if why != "" {
		line += " (" + why + ")"
	}
	return line
}

// kindOf is what a note says it is, for its header. A card names it under
// `type:` and every other note under `kind:`; one that names neither has none.
func kindOf(fm map[string]string) []string {
	if kind := firstOf(fm["type"], fm["kind"]); kind != "" {
		return []string{"kind: " + kind}
	}
	return nil
}

func tagsOf(fm map[string]string) []string {
	if tags := fm["tags"]; tags != "" && tags != "[]" {
		return []string{"tags: " + tags}
	}
	return nil
}

// wholeBlock is a note as it is sent whole: its body under a one-line header.
func wholeBlock(e entry) string {
	header := "### " + e.slug
	if facts := append(kindOf(e.fm), tagsOf(e.fm)...); len(facts) > 0 {
		header += " (" + strings.Join(facts, ", ") + ")"
	}
	body := pytext.Strip(e.body)
	if e.slug == digestSlug {
		body = redactKeys(body) // it names where secrets are kept, so a stray one is likeliest here
	}
	return header + "\n\n" + body
}

var pointerName = regexp.MustCompile(`(?m)^- \*\*([^*]+)\*\*`)

// buildAlwaysLoad is the tier's text for entries already in priority order, at
// most the host's share of characters, and the slugs it names. tokenBudget
// (RECALL_TOKEN_BUDGET) still leaves out whole entries past it, by name; 0 or
// less is no budget.
func buildAlwaysLoad(entries []entry, host limits, tokenBudget int) (string, []string) {
	text, slugs := layOut(entries, host, tokenBudget)
	for _, e := range entries {
		// A security note that did not go whole goes as its digest: the rule on
		// secrets is never left out, however long the notes grow.
		if host.wholeSecurity && e.slug == digestSlug && !strings.Contains(text, wholeBlock(e)) {
			host.wholeSecurity = false
			return layOut(entries, host, tokenBudget)
		}
	}
	return text, slugs
}

func layOut(entries []entry, host limits, tokenBudget int) (string, []string) {
	limit := host.alwaysLoad
	var digests, wholes []entry
	var pointers, partial, named []string
	for _, e := range entries {
		switch {
		case e.slug == digestSlug && !host.wholeSecurity:
			digests = append(digests, e)
			partial = append(partial, e.slug)
			named = append(named, e.slug)
			pointers = append(pointers, pointer(e, "the full note, read it for the rest"))
		case e.slug != pointerSlug && (e.slug == wholeSlug || e.slug == digestSlug || pytext.Len(pytext.Strip(e.body)) <= smallChars):
			wholes = append(wholes, e)
		default:
			pointers = append(pointers, pointer(e, ""))
			partial = append(partial, e.slug)
		}
	}
	var digestTexts []string
	for _, e := range digests {
		digestTexts = append(digestTexts, "### "+e.slug+" — digest\n\n"+secretsDigest(e.body))
	}
	digestText := strings.Join(digestTexts, "\n\n")
	fixed := digestText
	if len(pointers) > 0 {
		if fixed != "" {
			fixed += "\n\n"
		}
		fixed += strings.Join(pointers, "\n")
	}

	room := limit - pytext.Len(fixed) - 600 // the header and the separators
	var blocks, kept, omitted []string
	used := 0
	for _, e := range wholes {
		block := wholeBlock(e)
		if n := pytext.Len(block) + 8; n <= room {
			room -= n
			// An entry past the token budget is left out, and a smaller one after
			// it can still fit.
			if est := estimateTokens(block); tokenBudget > 0 && used+est > tokenBudget {
				omitted = append(omitted, e.slug)
			} else {
				used += est
				blocks = append(blocks, block)
				kept = append(kept, e.slug)
			}
			continue
		}
		// First in the list: a note that should have been whole is the one a
		// reader most needs to find.
		pointers = slices.Insert(pointers, 0, pointer(e, "too large to send whole: read it"))
		partial = append(partial, e.slug)
		named = append(named, e.slug)
	}
	named = append(named, kept...)
	for _, m := range pointerName.FindAllStringSubmatch(strings.Join(pointers, "\n"), -1) {
		named = append(named, m[1])
	}

	parts := []string{
		"# MemoryVault — always-load entries",
		"The standing rules every session starts from. Whole where short; a digest or a pointer " +
			"where the note is long. A pointer is a file to open when the task touches it.",
	}
	parts = append(parts, blocks...)
	if digestText != "" {
		parts = append(parts, digestText)
	}
	if len(pointers) > 0 {
		shown := pointers
		if more := len(pointers) - maxPointers; more > 0 {
			shown = append(slices.Clone(pointers[:maxPointers]), fmt.Sprintf("- … and %d more files in the same folder", more))
		}
		parts = append(parts, "### Also always-loaded, not sent here\n\n"+strings.Join(shown, "\n"))
	}
	if len(partial) > 0 {
		parts = append(parts, fmt.Sprintf("> [!NOTE] recall truncated: %d always-load entries are not sent whole (%s); "+
			"open the file for the rest.", len(partial), strings.Join(partial, ", ")))
	}
	if len(omitted) > 0 {
		parts = append(parts, fmt.Sprintf("> [!NOTE] recall truncated: %d always-load entries omitted to stay within token "+
			"budget (budget=%s tokens estimated): %s", len(omitted), pytext.Comma(tokenBudget), strings.Join(omitted, ", ")))
	}
	var slugs []string
	for _, s := range named {
		if !slices.Contains(slugs, s) {
			slugs = append(slugs, s)
		}
	}
	return clamp(strings.Join(parts, "\n\n"), limit, host.cutNote()), slugs
}
