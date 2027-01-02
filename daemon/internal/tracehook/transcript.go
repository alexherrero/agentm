package tracehook

import (
	"bufio"
	"io"
	"os"
	"regexp"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// Reading a Claude Code transcript: the messages, and who said what. The rules
// are reflect.py's, which the night's jobs still run; scripts/test_trace_parity.py
// holds the two to one answer.

type message = map[string]any

type transcript struct {
	path     string
	messages []message // the user's and the assistant's, in order
	name     string    // the title the desktop app last gave the session
	cwds     []string  // the folders its first lines name, in order
}

// headLines is how far into a transcript its folder is looked for.
const headLines = 50

// readTranscript passes over a line that is not a JSON object: a session cut
// off part-way leaves one. The file must be UTF-8. It is read a line at a time,
// because this runs every turn and a long session's file runs to gigabytes.
func readTranscript(path string) (*transcript, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	t := &transcript{path: path}
	n := 0
	for rows := bufio.NewReaderSize(f, 1<<20); ; {
		raw, err := rows.ReadBytes('\n')
		if err != nil && err != io.EOF {
			return nil, err
		}
		if !utf8.Valid(raw) {
			return nil, pytext.ErrNotUTF8
		}
		for line := range strings.SplitSeq(strings.TrimSuffix(pytext.Newlines(string(raw)), "\n"), "\n") {
			n++
			t.take(line, n <= headLines)
		}
		if err == io.EOF {
			return t, nil
		}
	}
}

func (t *transcript) take(line string, head bool) {
	v, err := pytext.Loads([]byte(pytext.Strip(line)))
	m, ok := v.(message)
	if err != nil || !ok {
		return
	}
	if cwd := str(m, "cwd"); head && pytext.Strip(cwd) != "" && !has(t.cwds, cwd) {
		t.cwds = append(t.cwds, cwd)
	}
	switch str(m, "type") {
	case "user", "assistant":
		delete(m, "toolUseResult") // the host's second copy of what a tool gave back
		t.messages = append(t.messages, m)
	case "custom-title":
		if s := pytext.Strip(str(m, "customTitle")); s != "" {
			t.name = s
		}
	}
}

func str(m map[string]any, k string) string { s, _ := m[k].(string); return s }

func object(v any) map[string]any { m, _ := v.(map[string]any); return m }

func has(xs []string, x string) bool {
	for _, s := range xs {
		if s == x {
			return true
		}
	}
	return false
}

// truthy is bool(v).
func truthy(v any) bool {
	switch t := v.(type) {
	case nil:
		return false
	case bool:
		return t
	case string:
		return t != ""
	case []any:
		return len(t) > 0
	case map[string]any:
		return len(t) > 0
	case interface{ Float64() (float64, error) }:
		f, _ := t.Float64()
		return f != 0
	}
	return true
}

// blocks is a message's content as a list of blocks.
func blocks(m message) []map[string]any {
	switch c := object(m["message"])["content"].(type) {
	case string:
		return []map[string]any{{"type": "text", "text": c}}
	case []any:
		var out []map[string]any
		for _, v := range c {
			if b := object(v); b != nil {
				out = append(out, b)
			}
		}
		return out
	}
	return nil
}

// textOf is a message's words, with each tool call as a marker.
func textOf(m message) string {
	var parts []string
	for _, b := range blocks(m) {
		switch str(b, "type") {
		case "text":
			parts = append(parts, str(b, "text"))
		case "tool_use":
			name, ok := b["name"].(string)
			if !ok {
				name = "?"
			}
			parts = append(parts, "[tool_use: "+name+"]")
		}
	}
	return strings.Join(parts, " ")
}

// proseOf is a message's text blocks alone, a line each.
func proseOf(m message) string {
	var parts []string
	for _, b := range blocks(m) {
		if str(b, "type") == "text" {
			parts = append(parts, str(b, "text"))
		}
	}
	return pytext.Strip(strings.Join(parts, "\n"))
}

// envelopes are what a host or a hook puts inside a user's message. The closed
// ones come first: the last two take everything after an opener never closed.
var envelopes = []*regexp.Regexp{
	regexp.MustCompile(`(?s)<system-reminder>.*?</system-reminder>`),
	regexp.MustCompile(`(?s)<local-command-[a-z-]+>.*?</local-command-[a-z-]+>`),
	regexp.MustCompile(`(?s)<command-(?:name|message|args)>.*?</command-(?:name|message|args)>`),
	regexp.MustCompile(`(?s)<persisted-output>.*?</persisted-output>`),
	regexp.MustCompile(`(?s)<user-prompt-submit-hook>.*?</user-prompt-submit-hook>`),
	regexp.MustCompile(`(?s)<!--\s*BEGIN\b.*?<!--\s*END\b[^>]*-->`),
	regexp.MustCompile(`(?s)<system-reminder>.*`),
	regexp.MustCompile(`(?s)<!--\s*BEGIN\b.*`),
}

func withoutEnvelopes(s string) chars {
	t := charsOf(s)
	for _, re := range envelopes {
		t = t.blanked(re)
	}
	return t.stripped()
}

// handoffMark opens a prompt an agent wrote for the operator to paste.
const handoffMark = "<!-- agentm:handoff"

// fromElsewhere is true when the host says someone but a person sent the message.
func fromElsewhere(m message) bool {
	kind := object(m["origin"])["kind"]
	return truthy(kind) && kind != "human"
}

// relayed is true when the desktop app says it delivered the turn itself.
func relayed(m message) bool { o := m["turnOrigin"]; return truthy(o) && o != "human" }

// operatorWords is the part of a user's message that may be the operator's own
// words: none for one a host, a hook or an agent wrote, and none past the
// ceiling, which nobody types.
func (r *reading) operatorWords(m message) chars {
	raw := textOf(m)
	if strings.Contains(raw, handoffMark) || fromElsewhere(m) || relayed(m) || truthy(m["isMeta"]) {
		return chars{}
	}
	t := withoutEnvelopes(raw)
	if t.len() > r.ceiling {
		return chars{}
	}
	return t
}

var (
	hostLine      = regexp.MustCompile(`^\[.*\]$|^The app was quit while you were working\b`)
	scheduledTask = regexp.MustCompile(`(?s)<scheduled-task\b[^>]*>.*?(?:</scheduled-task>|\z)`)
	commandCalled = regexp.MustCompile(`<command-name>\s*/\S+\s*</command-name>`)
	commandArgs   = regexp.MustCompile(`(?s)<command-args>(.*?)</command-args>`)
	commandName   = regexp.MustCompile(`<command-name>\s*/(\S+?)\s*</command-name>`)
)

// hasWords is true when a line of the text is somebody's and not the host's.
func hasWords(t chars) bool {
	for _, l := range pytext.SplitLines(string(t.r)) {
		if l = pytext.Strip(l); l != "" && !matches(hostLine, l) {
			return true
		}
	}
	return false
}

// mayBeTyped is false for a message no operator sent, whatever it says.
func mayBeTyped(m message) bool {
	return str(m, "type") == "user" && !truthy(m["isSidechain"]) && !truthy(m["isCompactSummary"]) &&
		!(str(m, "entrypoint") == "sdk-cli" && str(m, "promptSource") == "sdk")
}

// typedWords is what the operator wrote in a turn, or "". A slash command alone
// is none.
func (r *reading) typedWords(m message) string {
	if !mayBeTyped(m) {
		return ""
	}
	t := r.operatorWords(m).blanked(scheduledTask)
	if !hasWords(t) {
		return ""
	}
	return string(t.r)
}

// typed is true for a turn the operator took. A slash command is one, though
// its envelope holds nothing to read.
func (r *reading) typed(m message) bool {
	if !mayBeTyped(m) {
		return false
	}
	if r.typedWords(m) != "" {
		return true
	}
	raw := charsOf(textOf(m)).in
	return !fromElsewhere(m) && !relayed(m) && !truthy(m["isMeta"]) && commandCalled.MatchString(raw) &&
		!scheduledTask.MatchString(raw)
}

func (r *reading) attended() bool {
	for _, m := range r.messages {
		if r.typed(m) {
			return true
		}
	}
	return false
}

// trialName is a name another session gives one it starts to try something out:
// `trial-123-gap-0`, `watch-trial-wake-1`, `Trial: a copy to change`. A name that
// only mentions a trial ("Snooze trial: overnight checks") is not one.
// throwawayName is the other word for it: `Throwaway night C`. Further into a name
// it is what the work is about (`remove-throwaway-branches`), unless the name ends
// there (`watch-throwaway-2`).
var (
	trialName     = regexp.MustCompile(`^(?:[A-Za-z0-9]+-)*[Tt][Rr][Ii][Aa][Ll]\b`)
	throwawayName = regexp.MustCompile(`^(?:` + throwaway + `\b|(?:[A-Za-z0-9]+-)+` + throwaway + `(?:-[0-9]+)?\z)`)
)

const throwaway = `[Tt][Hh][Rr][Oo][Ww][Aa][Ww][Aa][Yy]`

// trial is true for a session started from the command line under a trial's name.
// Its messages read as typed, but a script sent them. One you open in the app is
// kept, whatever it is called, unless it is called a throwaway and you typed no
// words in it, not even after a command: another session started that one, and its
// messages are relays.
func (r *reading) trial() bool {
	thrown := throwawayName.MatchString(r.name)
	if !thrown && !trialName.MatchString(r.name) {
		return false
	}
	for _, m := range r.messages {
		if str(m, "type") == "user" {
			if str(m, "entrypoint") == "cli" {
				return true
			}
			break
		}
	}
	if !thrown {
		return false
	}
	for _, m := range r.messages {
		if r.typedWords(m) != "" {
			return false
		}
		for _, args := range commandArgs.FindAllStringSubmatch(textOf(m), -1) {
			if pytext.Strip(args[1]) != "" && r.typed(m) {
				return false
			}
		}
	}
	return true
}

// onlyReady is true for a session started ahead of its work: it was told to read
// a brief, or nothing, and to answer "ready", and nothing came after. The turn
// that gives it work writes the trace, and so does one that says anything besides.
func (r *reading) onlyReady() bool {
	said := false
	for _, m := range r.messages {
		if r.typed(m) {
			words := r.typedWords(m)
			if len(strings.FieldsFunc(words, pytext.IsSpace)) > readyAsk || !readyWord.MatchString(words) {
				return false
			}
		}
		if str(m, "type") != "assistant" {
			continue
		}
		for _, b := range blocks(m) {
			if str(b, "type") == "tool_use" && str(b, "name") != "Read" {
				return false
			}
		}
		if s := proseOf(m); s != "" {
			if pytext.Lower(strings.Trim(s, readyMarks)) != "ready" {
				return false
			}
			said = true
		}
	}
	return said
}

// readyMarks is what may stand around the one word.
const readyMarks = ".!*`\"'"

// readyAsk is the longest request that only asks for the word, counted in words.
const readyAsk = 12

var readyWord = regexp.MustCompile(`(?i)\bready\b`)

// localCommands are the ones the host runs itself. They carry no request.
var localCommands = func() map[string]bool {
	out := map[string]bool{}
	for _, name := range strings.Fields(`add-dir agents bug clear compact config context cost doctor effort exit export fast
		help hooks ide login logout mcp memory model output-style permissions privacy-settings quit release-notes resume
		rewind status statusline terminal-setup theme upgrade usage vim`) {
		out[name] = true
	}
	return out
}()

func (r *reading) isLocalCommand(i int, raw chars) bool {
	if m := commandName.FindStringSubmatchIndex(raw.in); m != nil && localCommands[pytext.Lower(raw.slice(m[2], m[3]))] {
		return true
	}
	for _, m := range r.messages[i+1:] {
		if str(m, "type") == "user" {
			return strings.Contains(textOf(m), "<local-command-stdout>")
		}
	}
	return false
}

// request is the session's opening ask, whole. It keeps a paste past the
// ceiling and a handoff prompt: a brief is what it is looking for.
func (r *reading) request() string {
	for i, m := range r.messages {
		if str(m, "type") != "user" || truthy(m["isSidechain"]) || truthy(m["isCompactSummary"]) || truthy(m["isMeta"]) ||
			fromElsewhere(m) {
			continue
		}
		raw := textOf(m)
		if t := withoutEnvelopes(raw); hasWords(t) {
			return string(t.r)
		}
		c := charsOf(raw)
		if !commandCalled.MatchString(c.in) || r.isLocalCommand(i, c) {
			continue
		}
		if a := commandArgs.FindStringSubmatchIndex(c.in); a != nil {
			return pytext.Strip(c.slice(a[2], a[3]))
		}
		return ""
	}
	return ""
}

func isFence(line string) bool { return strings.HasPrefix(pytext.Strip(line), "```") }

// firstLine is the first line of words the operator typed, for the title and
// `## Asked`. A line inside a pasted block is taken only when there is no other.
func (r *reading) firstLine() string {
	for _, m := range r.messages {
		if !r.typed(m) {
			continue
		}
		prose, pasted, inside := "", "", false
		for _, l := range pytext.SplitLines(string(r.operatorWords(m).r)) {
			l = pytext.Strip(l)
			if isFence(l) {
				inside = !inside
				continue
			}
			if l == "" || matches(hostLine, l) {
				continue
			}
			if !inside {
				prose = l
				break
			}
			if pasted == "" {
				pasted = l
			}
		}
		if prose == "" {
			prose = pasted
		}
		if prose != "" && !strings.HasPrefix(prose, "<") && !strings.Contains(prose, "tool_result") {
			return prose
		}
	}
	return ""
}

// recap is the last thing the assistant said, which is the session's own
// summary of itself.
func (r *reading) recap() string {
	for i := len(r.messages) - 1; i >= 0; i-- {
		if m := r.messages[i]; str(m, "type") == "assistant" {
			if s := proseOf(m); s != "" {
				return pytext.Head(s, outcomeChars)
			}
		}
	}
	return ""
}

// span is when the session's first and last messages were written.
func (r *reading) span() (start, end time.Time, ok bool) {
	for _, m := range r.messages {
		at, good := pytext.ParseTime(m["timestamp"])
		if !good {
			continue
		}
		if !ok || at.Before(start) {
			start = at
		}
		if !ok || at.After(end) {
			end = at
		}
		ok = true
	}
	return start, end, ok
}

// memoryNotes is the notes the session captured and the ones it was given, by
// what the two memory tools answered.
func (r *reading) memoryNotes() (captured, recalled []string) {
	asked := map[string]string{} // the tool, by the id of the call
	for _, m := range r.messages {
		for _, b := range blocks(m) {
			switch str(b, "type") {
			case "tool_use":
				if name := str(b, "name"); strings.HasSuffix(name, "memory_capture") || strings.HasSuffix(name, "memory_search") {
					asked[str(b, "id")] = name
				}
			case "tool_result":
				id := str(b, "tool_use_id")
				tool, ok := asked[id]
				if !ok {
					continue
				}
				delete(asked, id)
				capture := strings.HasSuffix(tool, "memory_capture")
				for _, p := range pathsIn(capture, answerOf(b)) {
					if has(captured, p) || has(recalled, p) {
						continue
					}
					if capture {
						captured = append(captured, p)
					} else {
						recalled = append(recalled, p)
					}
				}
			}
		}
	}
	return captured, recalled
}

func answerOf(b map[string]any) string {
	switch c := b["content"].(type) {
	case string:
		return c
	case []any:
		var parts []string
		for _, v := range c {
			if t := object(v); str(t, "type") == "text" {
				parts = append(parts, str(t, "text"))
			}
		}
		return strings.Join(parts, "\n")
	}
	return ""
}

func pathsIn(capture bool, answer string) []string {
	i := strings.Index(answer, "{")
	if i < 0 {
		return nil
	}
	v, err := pytext.Loads([]byte(pytext.Strip(answer[i:])))
	if err != nil {
		return nil
	}
	data := object(v)
	if capture {
		if p := str(data, "path"); strings.HasSuffix(p, ".md") {
			return []string{p}
		}
		return nil
	}
	var out []string
	hits, _ := data["results"].([]any)
	for _, h := range hits {
		if p := str(object(h), "path"); strings.HasSuffix(p, ".md") {
			out = append(out, p)
		}
	}
	return out
}
