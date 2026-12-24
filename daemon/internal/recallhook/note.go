package recallhook

import (
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/alwaysload"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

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

func redact(s string) string { return alwaysload.TokenLike.ReplaceAllLiteralString(s, "[redacted]") }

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
