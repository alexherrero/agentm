package tracehook

import (
	"crypto/sha256"
	"encoding/hex"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// The lines a session said in passing, and its idea remarks: the part of
// reflect.py's miner a trace holds. Why each rule is as it is, is written there.

// reading is one session being read.
type reading struct {
	*transcript
	ceiling int // the longest message a person is taken to have typed
}

// candidate is one line of `## Candidates`: the rule that fired, on what, and
// how often.
type candidate struct {
	rule, excerpt string
	count         int
}

// source is a text the session carried before the operator said a word.
type source struct{ label, folded string }

type rule struct {
	re   *regexp.Regexp
	name string
}

var (
	durable = ci(`\b(?:always|never|from now on|going forward|in general|every time|whenever|by default|as a rule|` +
		`in (?:the )?future|for all (?:future )?(?:sessions|commits|work))\b`)

	replies = []rule{
		{ci(`^\W*(?:yes|yeah|yep|yup|ok(?:ay)?|sure|sounds good|great|perfect|go ahead|do it|lgtm|` +
			`thanks|thank you|no|nope|ack(?:ed)?|agreed?|approved?|confirmed|noted)\b`),
			"a reply that opens with an acknowledgement"},
		{regexp.MustCompile(`(?m)^\s*1[.)]\s+\S[\s\S]*?(?:^|[\s,;])2[.)]\s+\S`), "a reply that answers numbered questions"},
		{ci(`^\W*let'?s\s+(?:do|go|start|continue|proceed|move|get|wrap|pick|take|keep|try|run|ship|` +
			`merge|land|call|finish|circle)\b`), "a reply that starts the next piece of work"},
		{ci(`\b(?:back to|come back to|revisit|return to|circle back (?:to|on))\s+(?:this|it|that)\b`),
			"an instruction to come back to this later"},
		{ci(`\b(?:file|capture|log|open|prepare|draft|write up)\s+(?:a|an|the|this|that|it|me a)\s+` +
			`(?:follow.?up|note|issue|ticket|task|plan|prompt|pr|backlog item)\b`),
			"an instruction to file or prepare something for the session"},
		{ci(`\b(?:change|touch|do)\s+nothing\b|\bleave\s+(?:it|this|that|the\s+[\w-]+(?:\s+[\w-]+)?)` +
			`\s+for\s+(?:now|later|a later)\b`), "an instruction to hold off"},
	}

	preferences = []rule{
		{ci(`\b(?:always|never)\s+\w+(?:\s+\w+){0,5}`), bareRule},
		{ci(`\bI\s+(?:prefer|want|need|like|expect|require)\b[^.!?\n]{0,80}`), "explicit preference statement"},
		{ci(`\b(?:use|do|prefer)\s+[\w\s-]{1,40}\s+(?:not|instead of|rather than)\s+\w+`), "explicit choice statement"},
		{ci(`\bdon'?t\s+(?:use|do|add|include|put|write|commit)\b[^.!?\n]{0,80}`), "explicit negative directive"},
	}

	corrections = []rule{
		{ci(`\b(?:no|nope|actually|wait)[\s,.]+[^.!?\n]{0,80}(?:wrong|incorrect|missing|broken|not right)\b`), "user correction signal"},
		{ci(`\b(?:you|that)\s+should(?:n'?t|\s+not)?\s+have\s+\w+`), "user retrospective correction"},
		{ci(`\bI\s+(?:said|told|asked)\s+(?:you\s+)?(?:to\s+)?\w+`), "user repeats instruction"},
	}

	fixes = []rule{
		{ci(`\bfixed by\b[^.!?\n]{0,120}`), "explicit fix statement"},
		{ci(`\bresolved by\b[^.!?\n]{0,120}`), "explicit resolution statement"},
		{ci(`\bworkaround\b[^.!?\n]{0,120}`), "workaround mention"},
		{ci(`\b(?:bug|error|issue|failure)\b[^.!?\n]{0,40}\bwas\b[^.!?\n]{0,40}\b(?:caused by|due to|because of)\b[^.!?\n]{0,80}`),
			"root cause statement"},
	}

	cause = ci(`\b(?:because|caused by|due to|root cause|failed because|broke when|broke because|` +
		`the cause was|turned out to be|was that)\b`)

	ideas = []rule{
		{ci(`\bwe\s+(?:should|could)\s+(?:also|later|eventually)\b[^.!?\n]{0,120}`), "explicit follow-up suggestion"},
		{ci(`\b(?:later|future)\b[\s,]+[^.!?\n]{0,30}\b(?:could|should|might|may|would)\b[^.!?\n]{0,80}`), "future-possibility statement"},
		{ci(`\bcould be (?:its|their) own\b[^.!?\n]{0,80}`), "potential project split"},
		{ci(`\bidea[s]?\s*[:\x03-]\s+\w+[^.!?\n]{0,120}`), "idea declaration"},
	}

	opensAQuestion = ci(`^\W*(?:(?:what|why|how|when|where|which|who)\s+)?(?:` +
		`(?:(?:should|shall|can|could|would|will|does|did|is|are|was|were|has|may|might|must)(?:n['\x02]t)?` +
		`|(?:do|have)n['\x02]t|can['\x02]t|won['\x02]t|shan['\x02]t)\s+(?:we|i|you|it|they|this|that|there|he|she|these|those)\b` +
		`|(?:do|have)\s+(?:we|i|you|they|there|he|she)\b)`)

	quoteBreak = regexp.MustCompile(`\.\.\.|\x04|[.!?]\s+|\n+`)
	asciiWord  = regexp.MustCompile(`[a-z0-9]+`)
)

const (
	bareRule     = "explicit always/never directive"
	questionRule = "not filed: a question, not a directive"
	firstRequest = "the session's first request"

	quoteWords   = 4    // a shorter run is nobody's in particular
	ideaContext  = 1200 // of conversation, about, with an idea remark
	saidBefore   = 400  // of it, the end of what the assistant last said
	remarkChars  = 600  // past this a remark is a window of its sentence
	loggedChars  = 200  // of a reply or a dropped line
	excerptReach = 80
	wordSearch   = 24 // how far a window widens to end on a whole word
)

func isQuestion(sentence string) bool {
	s := pytext.Strip(sentence)
	return strings.HasSuffix(s, "?") || matches(opensAQuestion, s)
}

// conversational is the rule a message breaks as a reply to the agent, "" for
// one that may hold a memory. A rule said in a reply is still a rule.
func conversational(t chars) string {
	if durable.MatchString(t.in) {
		return ""
	}
	for _, r := range replies {
		if r.re.MatchString(t.in) {
			return r.name
		}
	}
	return ""
}

// quotes is true when every run of four words or more in the text is in a
// source already folded, and there is one.
func quotes(text, folded string) bool {
	if folded == "" {
		return false
	}
	t := charsOf(text)
	found, start := false, 0
	cuts := append(quoteBreak.FindAllStringIndex(t.in, -1), []int{t.len(), t.len()})
	for _, c := range cuts {
		frag := fold(t.slice(start, c[0]))
		start = c[1]
		if len(strings.Fields(frag)) < quoteWords {
			continue
		}
		if !strings.Contains(folded, frag) {
			return false
		}
		found = true
	}
	return found
}

// sentence is a sentence with its spaces made one, and where it starts.
type sentence struct {
	start int
	text  string
}

// sentences ends one at white space after a full stop, or at a line's end.
func (t chars) sentences() []sentence {
	var out []sentence
	add := func(lo, hi int) {
		if s := pytext.Fold(t.slice(lo, hi)); s != "" {
			out = append(out, sentence{lo, s})
		}
	}
	start := 0
	for i := 0; i < len(t.in); {
		end := i
		if i > 0 && strings.IndexByte(".!?", t.in[i-1]) >= 0 {
			for end < len(t.in) && isBlank(t.in[end]) {
				end++
			}
		} else {
			for end < len(t.in) && t.in[end] == '\n' {
				end++
			}
		}
		if end == i {
			i++
			continue
		}
		add(start, i)
		start, i = end, end
	}
	add(start, len(t.in))
	return out
}

func isBlank(b byte) bool { return b == ' ' || b == '\t' || b == '\n' }

// sentenceAt is the sentence a place in the text falls in, and where the place
// falls in its words.
func (t chars) sentenceAt(pos int) (sentence, int) {
	found := sentence{}
	for _, s := range t.sentences() {
		if s.start > pos {
			break
		}
		found = s
	}
	// The words before pos, with each run of space made one and none in front.
	at, blank := 0, true
	for i := found.start; i < pos; i++ {
		if b := isBlank(t.in[i]); !b || !blank {
			at++
			blank = b
		}
	}
	return found, min(at, pytext.Len(found.text))
}

// excerpt is what is between lo and hi and up to reach characters on each side,
// widened to whole words, on one line, with "..." where the text goes on.
func (t chars) excerpt(lo, hi, reach int) string {
	lo, hi = t.wordBack(max(0, lo-reach)), t.wordForward(min(t.len(), hi+reach))
	s := pytext.Fold(t.slice(lo, hi))
	if lo > 0 {
		s = "..." + s
	}
	if hi < t.len() {
		s += "..."
	}
	return s
}

// wordBack moves lo left to the start of its word. A run too long to be a word
// (an address, a hash) is cut where it is.
func (t chars) wordBack(lo int) int {
	if lo <= 0 || isBlank(t.in[lo-1]) {
		return lo
	}
	limit := lo - 1 - wordSearch
	for i := lo - 1; i > max(-1, limit); i-- {
		if isBlank(t.in[i]) {
			return i + 1
		}
	}
	if limit < 0 {
		return 0
	}
	return lo
}

func (t chars) wordForward(hi int) int {
	if hi >= t.len() || isBlank(t.in[hi]) {
		return hi
	}
	limit := hi + wordSearch
	for i := hi; i < min(t.len(), limit); i++ {
		if isBlank(t.in[i]) {
			return i
		}
	}
	if limit >= t.len() {
		return t.len()
	}
	return hi
}

type hit struct {
	rule    string
	lo, hi  int
	excerpt string
}

func (t chars) scan(rules []rule) []hit {
	var out []hit
	for _, r := range rules {
		for _, m := range r.re.FindAllStringIndex(t.in, -1) {
			out = append(out, hit{r.name, m[0], m[1], t.excerpt(m[0], m[1], excerptReach)})
		}
	}
	return out
}

// scanInside is scan with a match free to start inside an earlier one: an idea
// runs on past its trigger, and a second trigger may be close behind.
func (t chars) scanInside(rules []rule) []hit {
	var out []hit
	for _, r := range rules {
		for pos := 0; pos <= len(t.in); {
			m := r.re.FindStringIndex(t.in[pos:])
			if m == nil {
				break
			}
			lo, hi := pos+m[0], pos+m[1]
			pos = lo + 1
			// Cut from its text, the middle of a word looks like the start of one.
			if lo > 0 && isWord(t.in[lo-1]) && isWord(t.in[lo]) {
				continue
			}
			out = append(out, hit{r.name, lo, hi, t.excerpt(lo, hi, excerptReach)})
		}
	}
	return out
}

func isWord(b byte) bool {
	return b == '_' || b >= '0' && b <= '9' || b >= 'a' && b <= 'z' || b >= 'A' && b <= 'Z'
}

func slugOf(s string) string {
	words := asciiWord.FindAllString(pytext.Lower(s), 6)
	if words == nil {
		return "candidate"
	}
	return strings.Join(words, "-")
}

// fix is a remedy, and the sentence that says what it was for.
type fix struct{ rule, cause, remedy string }

func (f fix) words() string {
	if f.cause == f.remedy {
		return f.remedy
	}
	return f.cause + " " + f.remedy
}

// fixPairs is each remedy with a cause in its own sentence or within two of it.
func (t chars) fixPairs() []fix {
	sents := t.sentences()
	var out []fix
	seen := map[[2]string]bool{}
	for i, s := range sents {
		name := ""
		in := charsOf(s.text).in
		for _, r := range fixes {
			if r.re.MatchString(in) {
				name = r.name
				break
			}
		}
		if name == "" || strings.HasPrefix(s.text, "|") || strings.HasPrefix(s.text, "#") {
			continue
		}
		for _, c := range sents[max(0, i-2):min(len(sents), i+3)] {
			if strings.HasPrefix(c.text, "|") || !matches(cause, c.text) {
				continue
			}
			if key := [2]string{c.text, s.text}; !seen[key] {
				seen[key] = true
				out = append(out, fix{name, c.text, s.text})
			}
			break
		}
	}
	return out
}

// remarkOf is the remark an idea at lo:hi of its sentence is, and the part of
// the sentence it covers: all of it, or a window with "…" where it is cut.
func remarkOf(s string, lo, hi int) (string, int, int) {
	t := charsOf(s)
	if t.len() <= remarkChars {
		return s, 0, t.len()
	}
	reach := max(0, floorHalf(remarkChars-(hi-lo)))
	from, to := t.wordBack(max(0, lo-reach)), t.wordForward(min(t.len(), hi+reach))
	remark := pytext.Strip(t.slice(from, to))
	if from > 0 {
		remark = "…" + remark
	}
	if to < t.len() {
		remark += "…"
	}
	return remark, from, to
}

// floorHalf is n // 2, which rounds down for a negative n too.
func floorHalf(n int) int { return n >> 1 }

// contextOf is what a judge needs to tell an idea from steering: the end of
// what the assistant last said, and the operator's message around the remark.
func contextOf(before, said, remark string) string {
	tail := charsOf(pytext.Fold(before))
	lead, room := "", ideaContext-len("operator: ")
	if n := tail.len(); n > 0 {
		s := string(tail.r)
		if n > saidBefore {
			s = "…" + strings.TrimLeftFunc(tail.slice(tail.wordForward(n-saidBefore), n), pytext.IsSpace)
		}
		lead = "assistant: " + s + "\n"
		room -= pytext.Len(lead)
	}
	said = pytext.Fold(said)
	if pytext.Len(said) > room {
		core := pytext.Fold(strings.Trim(pytext.Strip(remark), "…"))
		from, n := max(0, at(said, core)), pytext.Len(core)
		said = charsOf(said).excerpt(from, from+n, max(0, floorHalf(room-n)))
		if strings.HasPrefix(said, "...") {
			said = "…" + said[3:]
		}
		if strings.HasSuffix(said, "...") {
			said = said[:len(said)-3] + "…"
		}
	}
	if pytext.Len(said) > room {
		said = strings.TrimRightFunc(pytext.Head(said, max(0, room-1)), pytext.IsSpace) + "…"
	}
	return lead + "operator: " + said
}

// filedKey is how the ledger of filed cards knows one: its slug and a hash of
// its body's first line.
func filedKey(slug, body string) string {
	first := ""
	for _, l := range pytext.SplitLines(body) {
		if first = pytext.Fold(l); first != "" {
			break
		}
	}
	return slug + "|" + shortHash(first)
}

func shortHash(s string) string {
	h := sha256.Sum256([]byte(s))
	return hex.EncodeToString(h[:])[:16]
}

// mined is one candidate while its sightings are counted.
type mined struct {
	candidate
	slug string
	high bool // becomes a card, so the trace does not list it
}

type minedIdea struct {
	entry map[string]any
	slug  string
	count int
	// What tells one remark from another: its message, its sentence, the part of
	// that it covers, and its words.
	message       string
	start, lo, hi int
	words         string
}

func (d *minedIdea) same(message string, start, lo, hi int, words string) bool {
	return d.message == message && (d.words == words || d.start == start && d.lo <= lo && hi <= d.hi)
}

// mine is the lines for `## Candidates` and the entries for `## Ideas`, both
// uncapped. standing is what the session carried before its first message.
func (r *reading) mine(standing []source, pointer string) ([]candidate, []map[string]any) {
	var (
		found    []*mined
		byKey    = map[[2]string]*mined{}
		remarks  []*minedIdea
		replied  []candidate
		dropped  []*candidate
		dropKeys = map[[2]string]*candidate{}
		before   = "" // what the assistant last said
		first    = fold(r.request())
		sources  = append([]source{{firstRequest, first}}, standing...)
	)
	carriedBy := func(text string, from []source) string {
		for _, s := range from {
			if quotes(text, s.folded) {
				return s.label
			}
		}
		return ""
	}
	drop := func(rule, excerpt string) {
		key := [2]string{rule, excerpt}
		if c := dropKeys[key]; c != nil {
			c.count++
			return
		}
		c := &candidate{rule, pytext.Head(pytext.Fold(excerpt), loggedChars), 1}
		dropKeys[key] = c
		dropped = append(dropped, c)
	}
	sighting := func(lane, slug, rule, excerpt string, high bool) {
		key := [2]string{lane, slug}
		if c := byKey[key]; c != nil {
			c.count++
			return
		}
		c := &mined{candidate{rule, excerpt, 1}, slug, high}
		byKey[key] = c
		found = append(found, c)
	}
	// directive is a preference or a correction that is neither a question nor
	// a quote; what it drops, it lists.
	directive := func(t chars, h hit) bool {
		s, _ := t.sentenceAt(h.lo)
		if isQuestion(s.text) {
			drop(questionRule, h.excerpt)
			return false
		}
		if from := carriedBy(s.text, sources); from != "" {
			drop("not filed: quotes "+from, h.excerpt)
			return false
		}
		return true
	}

	for i, m := range r.messages {
		user := str(m, "type") == "user"
		if !user {
			if s := proseOf(m); s != "" {
				before = s
			}
		}
		t := charsOf(textOf(m))
		if user {
			t = r.operatorWords(m)
		}
		if t.len() == 0 {
			continue
		}
		if user {
			if why := conversational(t); why != "" {
				replied = append(replied, candidate{"not filed: " + why, pytext.Head(pytext.Fold(string(t.r)), loggedChars), 1})
				continue
			}
			for _, h := range t.scan(preferences) {
				if !directive(t, h) {
					continue
				}
				lasts, name := matches(durable, h.excerpt), h.rule
				if !lasts {
					name += " (no durability cue)"
				}
				sighting("preferences", slugOf(t.slice(h.lo, h.hi)), name, h.excerpt, lasts && h.rule != bareRule)
			}
			for _, h := range t.scan(corrections) {
				if directive(t, h) {
					sighting("preferences", slugOf(t.slice(h.lo, h.hi)), h.rule, h.excerpt, false)
				}
			}
			for _, h := range t.scanInside(ideas) {
				words := t.slice(h.lo, h.hi)
				s, lo := t.sentenceAt(h.lo)
				hi := lo + pytext.Len(pytext.Fold(words))
				if hi > pytext.Len(s.text) {
					// "Idea:" ends its line and the idea is on the next one: the
					// remark is the sentence the match runs on into.
					last := h.lo + pytext.Len(strings.TrimRightFunc(words, pytext.IsSpace)) - 1
					s, hi = t.sentenceAt(last)
					lo, hi = 0, hi+1
				}
				// A standing rule is no idea; the first request is the night's to judge.
				if from := carriedBy(s.text, standing); from != "" {
					drop("not filed: quotes "+from, h.excerpt)
					continue
				}
				remark, from, to := remarkOf(s.text, lo, hi)
				id := str(m, "uuid")
				message := id
				if id == "" {
					message = "@" + strconv.Itoa(i)
				}
				folded := fold(remark)
				if d := takenAs(remarks, message, s.start, lo, hi, folded); d != nil {
					d.count++
					continue
				}
				slug := slugOf(pytext.Head(h.excerpt, 60))
				remarks = append(remarks, &minedIdea{slug: slug, count: 1, message: message, start: s.start, lo: from, hi: to,
					words: folded, entry: map[string]any{"remark": pytext.Fold(remark), "rule": h.rule,
						"first_request": quotes(s.text, first), "transcript": pointer, "message": id,
						"context": contextOf(before, string(t.r), remark), "filed_key": filedKey(slug, h.excerpt)}})
			}
		}
		for _, f := range t.fixPairs() {
			if user {
				if from := carriedBy(f.remedy, sources); from != "" {
					drop("not filed: quotes "+from, f.words())
					continue
				}
			}
			sighting("fix", slugOf(pytext.Head(f.remedy, 60)), f.rule, f.words(), false)
		}
	}

	// Seen often first; the order they were met breaks no tie, their slugs do.
	sort.SliceStable(found, func(i, j int) bool {
		a, b := found[i], found[j]
		if a.count != b.count {
			return a.count > b.count
		}
		return a.slug < b.slug
	})
	sort.SliceStable(remarks, func(i, j int) bool {
		if a, b := remarks[i].count, remarks[j].count; a != b {
			return a > b
		}
		return remarks[i].slug < remarks[j].slug
	})
	var lines []candidate
	for _, c := range found {
		if !c.high {
			lines = append(lines, c.candidate)
		}
	}
	lines = append(lines, replied...)
	for _, c := range dropped {
		lines = append(lines, *c)
	}
	var entries []map[string]any
	for _, d := range remarks {
		entries = append(entries, d.entry)
	}
	return lines, entries
}

func takenAs(taken []*minedIdea, message string, start, lo, hi int, words string) *minedIdea {
	for _, d := range taken {
		if d.same(message, start, lo, hi, words) {
			return d
		}
	}
	return nil
}
