package recallhook

import (
	"regexp"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// parseFrontmatter is recall.py's `_parse_frontmatter`: the fields as written,
// one per line holding a ":", and the body. It is a line reader and not the
// daemon's YAML one on purpose. The hook has always read a note this way, so a
// note whose YAML is broken still loads, and still meets the walls its lines
// name.
func parseFrontmatter(content string) (map[string]string, string) {
	content = strings.ReplaceAll(content, "\r\n", "\n")
	if !strings.HasPrefix(content, "---\n") {
		return map[string]string{}, content
	}
	end := strings.Index(content[4:], "\n---\n")
	if end < 0 {
		return map[string]string{}, content
	}
	end += 4
	fm := map[string]string{}
	for _, line := range strings.Split(content[4:end], "\n") {
		key, value, ok := strings.Cut(line, ":")
		if !ok {
			continue
		}
		value = pytext.Strip(value)
		if n := len(value); n >= 2 && value[0] == value[n-1] && (value[0] == '"' || value[0] == '\'') {
			value = value[1 : n-1]
		}
		fm[pytext.Strip(key)] = value
	}
	return fm, content[end+5:]
}

// machineBlock is a fence the daemon reads out of the file; no session does.
const machineBlock = "storage-rules"

// stripMachineBlocks puts one line where each closed machine block was. A
// fence that never closes is left alone: guessing where it ended would cut
// prose out of what is sent.
func stripMachineBlocks(body string) string {
	lines := strings.Split(body, "\n")
	var out []string
	for i := 0; i < len(lines); i++ {
		info := pytext.Strip(lines[i])
		if !strings.HasPrefix(info, "```") || pytext.Strip(info[3:]) != machineBlock {
			out = append(out, lines[i])
			continue
		}
		end := -1
		for j := i + 1; j < len(lines); j++ {
			if pytext.Strip(lines[j]) == "```" {
				end = j
				break
			}
		}
		if end < 0 {
			out = append(out, lines[i:]...)
			break
		}
		out = append(out, "_The `"+machineBlock+"` block is read from this file by the daemon and is not injected._")
		i = end
	}
	return strings.Join(out, "\n")
}

// unquoteLower reads a value for a comparison: outer quotes off, lower case.
func unquoteLower(v string) string {
	return strings.ToLower(strings.Trim(pytext.Strip(v), `'"`))
}

// canaryAskEnv names the canary's token (task 212). recall.CANARY_ASK_ENV.
const canaryAskEnv = "AGENTM_CANARY_ASK"

// unserved is whether recall leaves this note out: a staging or retired
// status, a lifecycle that has left everyday search, or the canary's test card
// asked for by anyone but the canary.
func unserved(fm map[string]string, canaryAsk string) bool {
	switch fm["status"] {
	case "superseded", "inbox", "ingest_staged", "ingest_duplicate":
		return true
	}
	if pytext.Strip(fm["instrument"]) == "canary" {
		if token := pytext.Strip(fm["canary"]); token == "" || pytext.Strip(canaryAsk) != token {
			return true
		}
	}
	switch unquoteLower(fm["lifecycle"]) {
	case "superseded", "archived":
		return true
	}
	return false
}

// tokenLike is a run shaped like a key. Python's \b knows letters past ASCII
// and Go's does not, so a run right after an accented letter is redacted here
// and was not there; the difference only ever hides more.
var tokenLike = regexp.MustCompile(`\b(?:ghp_|gho_|ghs_|github_pat_|glpat-|sk-|xox[a-z]-|AKIA|AIza)[A-Za-z0-9_\-]{8,}` +
	`|\b[A-Za-z0-9+/_\-]{32,}={0,2}`)

func redact(s string) string { return tokenLike.ReplaceAllLiteralString(s, "[redacted]") }

// keyLike is tokenLike without the long runs that hold a "/" or a "-", which are
// mostly paths and file names.
var keyLike = regexp.MustCompile(`\b(?:ghp_|gho_|ghs_|github_pat_|glpat-|sk-|xox[a-z]-|AKIA|AIza)[A-Za-z0-9_\-]{8,}` +
	`|\b[A-Za-z0-9+_]{32,}={0,2}`)

var afterSlash = regexp.MustCompile(`/?(?:` + tokenLike.String() + `)`)

// redactKeys is redact for a note sent whole, which has to keep its paths. A long
// run with a "/" or a "-" goes only when it mixes capitals, small letters and
// digits, as a random key does, and no "/" comes before it, as one does before a
// path. It is a second guard: the note's own rule is that it holds no values.
func redactKeys(s string) string {
	return afterSlash.ReplaceAllStringFunc(s, func(run string) string {
		if run[0] != '/' && strings.ContainsAny(run, "ABCDEFGHIJKLMNOPQRSTUVWXYZ") && strings.ContainsAny(run, "abcdefghijklmnopqrstuvwxyz") &&
			strings.ContainsAny(run, "0123456789") {
			return "[redacted]"
		}
		return keyLike.ReplaceAllLiteralString(run, "[redacted]")
	})
}

// oneLine is text folded to one line and cut at a word to limit characters.
func oneLine(text string, limit int) string {
	line := redact(pytext.Fold(text))
	if pytext.Len(line) <= limit {
		return line
	}
	cut := pytext.Head(line, limit-1)
	if i := strings.LastIndex(cut, " "); i >= 0 && pytext.Len(cut[:i]) > limit/2 {
		cut = cut[:i]
	}
	return strings.TrimRight(cut, " ,;:—-") + "…"
}

// firstProseLine is the body's first paragraph that reads as prose, on one
// line: headings, rules, quotes, lists and fences before it are skipped.
func firstProseLine(body string) string {
	inFence := false
	var got []string
	for _, raw := range pytext.SplitLines(body) {
		line := pytext.Strip(raw)
		if strings.HasPrefix(line, "```") {
			inFence = !inFence
			continue
		}
		if inFence {
			continue
		}
		if line == "" {
			if len(got) > 0 {
				break
			}
			continue
		}
		if len(got) == 0 && strings.ContainsRune("#>|-_*[<", rune(line[0])) {
			continue
		}
		got = append(got, line)
	}
	return strings.Join(got, " ")
}

// clamp holds text to limit characters, cut at a line with cutNote after it.
func clamp(text string, limit int, cutNote string) string {
	if pytext.Len(text) <= limit {
		return text
	}
	room := limit - pytext.Len(cutNote) - 1
	if room <= 0 {
		return pytext.Head(cutNote, limit)
	}
	head := pytext.Head(text, room)
	if i := strings.LastIndex(head, "\n"); i > 0 {
		head = head[:i]
	}
	return strings.TrimRight(head, "\n") + "\n" + cutNote
}

func wasCut(text, cutNote string) bool {
	return strings.HasSuffix(strings.TrimRightFunc(text, pytext.IsSpace), cutNote)
}

// estimateTokens is recall's rough count: four characters a token, never 0.
func estimateTokens(s string) int { return max(1, pytext.Len(s)/4) }
