package tracehook

import (
	"encoding/json"
	"regexp"
	"slices"
	"sort"
	"strconv"
	"strings"
	"unicode"

	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// A session's trace as a note: what a first write says, and what a later write
// adds to it. episodic_trace.py writes the night's summary into the same notes.

const (
	maxTouched    = 40 // past this a trace is a search result
	maxCandidates = 40
	maxIdeas      = 20
	titleChars    = 120
	typedChars    = 80 // of a title made from a typed line
	askedChars    = 600
	outcomeChars  = 1200
	quotedChars   = 240 // of a candidate's excerpt
	summarizedKey = "summarized"
)

// trace is one session's record before it is written.
type trace struct {
	day, session, title  string
	named                bool // the title is the app's own name for the session
	captured, recalled   []string
	asked, outcome       string
	candidates           []candidate
	ideas                []map[string]any
	project, task        string
	attended, subsession bool
}

var notSlug = regexp.MustCompile(`[^a-z0-9]+`)

// idHead is the start of a session's id, as a file name takes it.
func idHead(session string) string {
	s := notSlug.ReplaceAllString(pytext.Lower(session), "")
	if s = s[:min(8, len(s))]; s == "" {
		return "session"
	}
	return s
}

// unread is the title of a session whose first request could not be read.
func unread(session string) string { return "session " + pytext.Head(session, 8) }

// slug is the trace's file name: the day, the title and the head of the id,
// which keeps two sessions of one day apart.
func (t *trace) slug() string {
	head := idHead(t.session)
	s := strings.Trim(notSlug.ReplaceAllString(pytext.Lower(t.title), "-"), "-")
	if s = strings.Trim(s[:min(48, len(s))], "-"); s == "" {
		s = "session"
	}
	if s != head {
		s = strings.TrimSuffix(s, "-"+head) // the fallback title ends in it already
	}
	return t.day + "-" + s + "-" + head
}

// quoted is a one-line YAML string.
func quoted(s string) string {
	return pytext.QuoteText(pytext.Strip(strings.ReplaceAll(s, "\n", " ")))
}

// lastPart is the last name in a path.
func lastPart(p string) string {
	p = strings.TrimRight(p, "/")
	return p[strings.LastIndexByte(p, '/')+1:]
}

// noteName is a note's name from its path, or the name itself.
func noteName(ref string) string {
	if !strings.Contains(ref, "/") && !strings.HasSuffix(ref, ".md") {
		return ref
	}
	name := lastPart(ref)
	if i := strings.LastIndexByte(name, '.'); i > 0 && i < len(name)-1 {
		return name[:i]
	}
	return name
}

func (t *trace) render() string {
	names := make([]string, 0, len(t.captured)+len(t.recalled))
	for _, ref := range append(slices.Clone(t.captured), t.recalled...) {
		names = append(names, noteName(ref))
	}
	out := []string{"---", "title: " + quoted(t.title), "kind: session-trace", "status: active", "lifecycle: active",
		"source: conversation", "created: " + t.day, "updated: " + t.day}
	if t.project != "" {
		out = append(out, "project: "+quoted(t.project))
	}
	if t.task != "" {
		out = append(out, "task: "+quoted(t.task))
	}
	out = append(out, "day: "+t.day, "session: "+quoted(t.session))
	if len(names) > 0 {
		out = append(out, touchedLine(names))
	}
	out = append(out, "slug: "+t.slug(), `surface: "claude-code"`, "---", "")
	section := func(name string, lines ...string) {
		out = append(append(append(out, "## "+name, ""), lines...), "")
	}
	asked := t.asked
	if asked == "" {
		asked = t.title
	}
	if s := fencesClosed(pytext.Strip(asked)); s != "" {
		section("Asked", s)
	}
	if s := pytext.Strip(t.outcome); s != "" {
		section("Outcome", fencesClosed(s))
	}
	for _, l := range []struct {
		name string
		refs []string
	}{{"Captured", t.captured}, {"Recalled", t.recalled}} {
		var lines []string
		for _, ref := range l.refs {
			lines = append(lines, "- [["+strings.TrimSuffix(pytext.Strip(ref), ".md")+"]]")
		}
		if lines != nil {
			section(l.name, lines...)
		}
	}
	if len(t.candidates) > 0 {
		var lines []string
		for _, c := range t.candidates {
			lines = append(lines, c.line())
		}
		section("Candidates", lines...)
	}
	if len(t.ideas) > 0 {
		section("Ideas", renderIdeas(t.ideas, nil)...)
	}
	return strings.Join(out, "\n")
}

func touchedLine(names []string) string {
	names = slices.Clone(names)
	sort.Strings(names)
	names = slices.Compact(names)
	for i, n := range names {
		names[i] = quoted(n)
	}
	return "touched: [" + strings.Join(names, ", ") + "]"
}

func (c candidate) line() string {
	s := "- " + c.rule
	if c.count > 1 {
		s += " (×" + strconv.Itoa(c.count) + ")"
	}
	if e := pytext.Head(pytext.Fold(c.excerpt), quotedChars); e != "" {
		s += " — “" + e + "”"
	}
	return s
}

// fencesClosed closes a code block the text leaves open, or every section after
// it would be inside it.
func fencesClosed(s string) string {
	open := false
	for l := range strings.SplitSeq(s, "\n") {
		if isFence(l) {
			open = !open
		}
	}
	if open {
		return strings.TrimRight(s, "\n") + "\n```"
	}
	return s
}

// ── the idea remarks ──
//
// One JSON object a line, in a fenced block: the words are somebody's
// conversation, and what reads links and issue numbers out of a note skips
// fenced text. The night's idea judge reads the same lines (ideajudge).

var ideaKeys = []string{"remark", "rule", "first_request", "transcript", "message", "context", "filed_key"}

// text is str(v or "").
func text(v any) string {
	switch t := v.(type) {
	case string:
		return t
	case json.Number:
		return t.String()
	case bool:
		if t {
			return "True"
		}
	}
	return ""
}

// ideaKey is an entry's identity in its trace: kept in it, so an entry whose
// words were corrected by hand is still the one a later write would add again.
func ideaKey(e map[string]any) string {
	if k := text(e["key"]); k != "" {
		return k
	}
	return shortHash(text(e["message"]) + "|" + fold(pytext.Fold(text(e["remark"]))))
}

func renderIdeas(ideas []map[string]any, notes []string) []string {
	out := []string{"```jsonl"}
	for _, e := range ideas {
		s := "{"
		for _, k := range ideaKeys {
			v, ok := e[k]
			if !ok {
				v = ""
			}
			s += pytext.Quote(k) + ": " + pytext.DumpsText(v) + ", "
		}
		out = append(out, s+`"key": `+pytext.QuoteText(ideaKey(e))+"}")
	}
	return append(append(out, "```"), notes...)
}

// readIdeas is a section's entries, and the lines in it that are not: what the
// operator wrote there is kept.
func readIdeas(section string) (ideas []map[string]any, notes []string) {
	for _, l := range pytext.SplitLines(section) {
		s := pytext.Strip(l)
		if !strings.HasPrefix(s, "{") {
			if s != "" && !isFence(l) {
				notes = append(notes, l)
			}
			continue
		}
		v, err := pytext.Loads([]byte(s))
		if e := object(v); err == nil && pytext.Strip(text(e["remark"])) != "" {
			ideas = append(ideas, e)
		}
	}
	return ideas, notes
}

// ── a trace that is there already ──

// sheet is a trace read back: its frontmatter's lines, and its sections.
type sheet struct {
	fm    []string
	names []string // the sections, in the file's order
	body  map[string]string
}

var sectionOrder = []string{"Asked", "Outcome", "Captured", "Recalled", "Candidates", "Ideas"}

func readSheet(s string) sheet {
	out := sheet{body: map[string]string{}}
	if strings.HasPrefix(s, "---\n") {
		if i := strings.Index(s[4:], "\n---\n"); i >= 0 {
			out.fm = strings.Split(s[4:4+i], "\n")
			s = s[4+i+5:]
		}
	}
	lines := map[string][]string{}
	current, in := "", false
	for l := range strings.SplitSeq(s, "\n") {
		if name, ok := strings.CutPrefix(l, "## "); ok {
			current, in = pytext.Strip(name), true
			if _, ok := lines[current]; !ok {
				lines[current] = []string{}
				out.names = append(out.names, current)
			}
		} else if in {
			lines[current] = append(lines[current], l)
		}
	}
	for name, ls := range lines {
		out.body[name] = strings.Trim(strings.Join(ls, "\n"), "\n")
	}
	return out
}

func (s sheet) String() string {
	out := append(append([]string{"---"}, s.fm...), "---", "")
	names := slices.Clone(sectionOrder)
	for _, n := range s.names {
		if !has(sectionOrder, n) {
			names = append(names, n)
		}
	}
	for _, n := range names {
		if body := fencesClosed(strings.Trim(s.body[n], "\n")); pytext.Strip(body) != "" {
			out = append(out, "## "+n, "", body, "")
		}
	}
	return strings.Join(out, "\n")
}

// line is the frontmatter line of a key, "" when there is none.
func (s sheet) line(key string) string {
	for _, l := range s.fm {
		if strings.HasPrefix(l, key+":") {
			return l
		}
	}
	return ""
}

// value is a key's string, as it is written when it is not a JSON one.
func (s sheet) value(key string) string {
	l := s.line(key)
	if l == "" {
		return ""
	}
	raw := pytext.Strip(l[len(key)+1:])
	v, err := pytext.Loads([]byte(raw))
	if err != nil {
		return strings.Trim(raw, `'"`)
	}
	if s, ok := v.(string); ok {
		return s
	}
	return raw
}

func (s sheet) list(key string) []string {
	l := s.line(key)
	if l == "" {
		return nil
	}
	v, _ := pytext.Loads([]byte(pytext.Strip(l[len(key)+1:])))
	items, _ := v.([]any)
	var out []string
	for _, i := range items {
		out = append(out, text(i))
	}
	return out
}

// set puts a key's line where the key is, or after another key when it is new.
func (s *sheet) set(key, line, after string) {
	place := func(k string) int {
		return slices.IndexFunc(s.fm, func(l string) bool { return strings.HasPrefix(l, k+":") })
	}
	if i := place(key); i >= 0 {
		s.fm = slices.Clone(s.fm)
		s.fm[i] = line
	} else if i := place(after); i >= 0 {
		s.fm = slices.Insert(slices.Clone(s.fm), i+1, line)
	} else {
		s.fm = append(slices.Clone(s.fm), line)
	}
}

// isDay is true for YYYY-MM-DD.
func isDay(s string) bool {
	r := []rune(s)
	if len(r) != 10 {
		return false
	}
	for i, c := range r {
		if i == 4 || i == 7 {
			if c != '-' {
				return false
			}
		} else if !unicode.Is(unicode.Nd, c) {
			return false
		}
	}
	return true
}

// touchedOn moves `updated:` forward to a day, never back.
func (s *sheet) touchedOn(day string) {
	last := ""
	for _, d := range []string{s.value("updated"), day} {
		if d = pytext.Head(d, 10); isDay(d) && d > last {
			last = d
		}
	}
	if last != "" {
		s.set("updated", "updated: "+last, "created")
	}
}

func withUpdated(s, day string) string {
	if !strings.HasPrefix(s, "---\n") {
		return s
	}
	i := strings.Index(s[4:], "\n---\n")
	if i < 0 {
		return s
	}
	h := sheet{fm: strings.Split(s[4:4+i], "\n")}
	h.touchedOn(day)
	return "---\n" + strings.Join(h.fm, "\n") + s[4+i:]
}

var (
	listed   = regexp.MustCompile("^- (?:\\[\\[([^\\]|]+)|`([^`]+)`)")
	listLink = regexp.MustCompile(`^- \[\[([^\]|]+)(\|[^\]]*)?\]\]$`)
)

// entryOf is what a list line points at. A link and the name it had, once its
// note is gone and it is plain text, are one entry.
func entryOf(line string) string {
	s := pytext.Strip(line)
	m := listed.FindStringSubmatch(s)
	if m == nil {
		return s
	}
	return strings.TrimSuffix(pytext.Strip(m[1]+m[2]), ".md")
}

// joined is two lists as one, in the order first seen.
func joined(base, more string) string {
	var out []string
	seen := map[string]bool{}
	for l := range strings.SplitSeq(base, "\n") {
		if pytext.Strip(l) != "" {
			out = append(out, l)
			seen[entryOf(l)] = true
		}
	}
	for l := range strings.SplitSeq(more, "\n") {
		if k := entryOf(l); pytext.Strip(l) != "" && !seen[k] {
			out = append(out, l)
			seen[k] = true
		}
	}
	return strings.Join(out, "\n")
}

// uncounted is a candidate's line without how often it fired: " (×3)" at the
// end of the line or before the excerpt.
func uncounted(s string) string {
	const open = " (×"
	var b strings.Builder
	for {
		i := strings.Index(s, open)
		if i < 0 {
			return b.String() + s
		}
		rest := strings.TrimLeftFunc(s[i+len(open):], func(r rune) bool { return unicode.Is(unicode.Nd, r) })
		after, closed := strings.CutPrefix(rest, ")")
		if closed && len(rest) < len(s)-i-len(open) && (after == "" || strings.HasPrefix(after, " — ")) {
			b.WriteString(s[:i])
			s = after
			continue
		}
		b.WriteString(s[:i+1])
		s = s[i+1:]
	}
}

// joinedCandidates is one line for each rule and excerpt, at its newest count.
func joinedCandidates(base, more string) string {
	var order []string
	lines := map[string]string{}
	for l := range strings.SplitSeq(base+"\n"+more, "\n") {
		s := pytext.Strip(l)
		if s == "" {
			continue
		}
		k := uncounted(s)
		if _, ok := lines[k]; !ok {
			order = append(order, k)
		}
		lines[k] = l
	}
	for i, k := range order {
		order[i] = lines[k]
	}
	return strings.Join(order, "\n")
}

// merged is one session's trace from the file it has and a later write of it.
// The file keeps its name, its day and its first request; the lists take what
// is new, and the newest recap is the Outcome. A trace the night has summarized
// keeps the night's title and outcome.
func merged(base, incoming, session string) string {
	b, in := readSheet(base), readSheet(incoming)
	b.touchedOn(in.value("updated"))
	if in.line("title") != "" && b.line("title") != "" && b.value("title") == unread(session) && in.value("title") != unread(session) {
		b.set("title", in.line("title"), "title")
		if asked, ok := in.body["Asked"]; ok {
			b.put("Asked", asked)
		}
	}
	for _, k := range [][2]string{{"project", "updated"}, {"task", "project"}, {"surface", "slug"}} {
		if l := in.line(k[0]); l != "" {
			b.set(k[0], l, k[1])
		}
	}
	if names := append(b.list("touched"), in.list("touched")...); len(names) > 0 {
		b.set("touched", touchedLine(names), "session")
	}
	if o := in.body["Outcome"]; b.value(summarizedKey) == "" && pytext.Strip(o) != "" {
		b.put("Outcome", o)
	}
	for _, name := range []string{"Captured", "Recalled"} {
		if s := joined(b.body[name], in.body[name]); s != "" {
			b.put(name, s)
		}
	}
	if s := joinedCandidates(b.body["Candidates"], in.body["Candidates"]); s != "" {
		b.put("Candidates", s)
	}
	ideas, notes := readIdeas(b.body["Ideas"])
	seen := map[string]bool{}
	for _, e := range ideas {
		seen[ideaKey(e)] = true
	}
	more, _ := readIdeas(in.body["Ideas"])
	for _, e := range more {
		if k := ideaKey(e); !seen[k] {
			seen[k] = true
			ideas = append(ideas, e)
		}
	}
	if len(ideas) > 0 {
		b.put("Ideas", strings.Join(renderIdeas(ideas[:min(maxIdeas, len(ideas))], notes), "\n"))
	}
	return b.String()
}

func (s *sheet) put(name, body string) {
	if _, ok := s.body[name]; !ok {
		s.names = append(s.names, name)
	}
	s.body[name] = body
}

// names is a vault's note names, each under its own spelling and in lower case.
type names map[string]string

// spelled is a name as its note's file has it, "" when no note has it.
func (n names) spelled(name string) string {
	if s := n[name]; s != "" {
		return s
	}
	return n[pytext.Lower(name)]
}

// checkedLinks checks every link in the two lists. One whose note is gone
// becomes its name in plain text; one spelled in other capitals than its file
// takes the file's spelling.
func checkedLinks(s string, known names) string {
	var out []string
	section, fence, seen := "", false, map[string]bool{}
	for l := range strings.SplitSeq(s, "\n") {
		name, heads := strings.CutPrefix(l, "## ")
		switch {
		case isFence(l):
			fence = !fence
		case fence:
		case heads:
			section, seen = pytext.Strip(name), map[string]bool{}
		case (section == "Captured" || section == "Recalled") && pytext.Strip(l) != "":
			if m := listLink.FindStringSubmatch(pytext.Strip(l)); m != nil {
				target := pytext.Strip(m[1])
				spelled := known.spelled(strings.TrimSuffix(lastPart(target), ".md"))
				if spelled == "" {
					l = "- `" + target + "`"
				} else if !strings.Contains(target, "/") && spelled != target {
					l = "- [[" + spelled + m[2] + "]]"
				}
			}
			k := entryOf(l)
			if seen[k] {
				continue
			}
			seen[k] = true
		}
		out = append(out, l)
	}
	return strings.Join(out, "\n")
}

// ── links to a trace that changed its name ──
//
// Only the middle of a trace's name ever changes: a trace removed and written
// again takes its session's title of that day. So a name no trace has, with the
// day and head of one that is there, means that one.

type dayAndHead struct{ day, head string }

func keyOf(stem string) (dayAndHead, bool) {
	r := []rune(stem)
	n := len(r)
	if n < 21 || !isDay(string(r[:10])) || r[10] != '-' || r[n-9] != '-' || strings.ContainsRune(stem, '\n') {
		return dayAndHead{}, false
	}
	for _, c := range r[n-8:] {
		if !(c >= 'a' && c <= 'z' || c >= '0' && c <= '9') {
			return dayAndHead{}, false
		}
	}
	return dayAndHead{string(r[:10]), string(r[n-8:])}, true
}

var (
	wikilink   = regexp.MustCompile(`\[\[([^\]|#]*/)?([a-z0-9][a-z0-9-]*)((?:#|\|)[^\]]*)?\]\]`)
	quotedItem = regexp.MustCompile(`"[a-z0-9][a-z0-9-]*"|'[a-z0-9][a-z0-9-]*'`)
)

// followed points each wikilink, and each quoted item of the frontmatter, that
// names a trace by a name no trace has, at the one trace it can mean.
func followed(s string, stems map[dayAndHead][]string) string {
	target := func(stem string) string {
		k, ok := keyOf(stem)
		if there := stems[k]; ok && len(there) == 1 && there[0] != stem {
			return there[0]
		}
		return ""
	}
	s = wikilink.ReplaceAllStringFunc(s, func(l string) string {
		m := wikilink.FindStringSubmatch(l)
		if to := target(m[2]); to != "" {
			return "[[" + m[1] + to + m[3] + "]]"
		}
		return l
	})
	if !strings.HasPrefix(s, "---\n") {
		return s
	}
	i := strings.Index(s[4:], "\n---")
	if i < 0 {
		return s
	}
	return quotedItem.ReplaceAllStringFunc(s[:4+i], func(q string) string {
		if to := target(q[1 : len(q)-1]); to != "" {
			return q[:1] + to + q[:1]
		}
		return q
	}) + s[4+i:]
}
