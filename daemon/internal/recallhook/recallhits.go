package recallhook

import (
	"bufio"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/alexherrero/agentm/daemon/internal/alwaysload"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/projectbind"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// Which of the index's hits a prompt is sent, and how each one reads. The
// index ranks the whole vault; these are recall's own rules.

const (
	pointerReadHead = 8192 // characters of a note read for its pointer
	titleChars      = 120
	summaryChars    = 200
	kindProbeLines  = 60
	kindProbeBytes  = 1 << 20 // no real header is near this

	// A hybrid score is 1/(60+rank) from each arm, so the floor sits just under
	// a lone first place. A lexical score is BM25, and 2.0 drops what matched on
	// one stray word. In a vault under 25 notes every word is common and scores
	// near zero, so there the lexical floor would drop every match (GH #1051).
	floorHybrid     = 0.0160
	floorLexical    = 2.0
	smallVaultNotes = 25
)

// recallScope is which part of the index a prompt may be served from: "vault"
// is all of it, anything else the memory and its projects.
func recallScope(env hookrt.Env) string {
	if s := pytext.Fold(env.Get("RECALL_DAEMON_SCOPE")); s != "" {
		return strings.ToLower(s)
	}
	return "vault"
}

type choice struct {
	root   string // the memory root
	scope  string
	sent   map[string]bool // what this session was already sent
	traces bool            // session traces may be served: the prompt has a date
}

// choose takes the first five hits this prompt may be sent, and counts why the
// others were left out. A hit that is left out gives its place to the next one.
func choose(found Found, c choice) ([]recalled, map[string]int) {
	// Every reason Python could name, so its readers find each one they look for.
	drops := map[string]int{"returned": len(found.Results), "inadmissible": 0, "unrooted": 0, "out_of_scope": 0, "deduped": 0,
		"already_sent": 0, "session_trace_no_temporal_bound": 0, "malformed": 0, "always_load_area": 0, "recall_excluded": 0}
	base, err := filepath.Abs(c.root)
	if err != nil {
		return nil, drops
	}
	parent := filepath.Dir(base)
	// The project space is the memory root's neighbour when the memory sits
	// inside an Obsidian vault, and is part of the memory.
	projectsBeside := hookrt.IsDir(filepath.Join(parent, ".obsidian")) && !hookrt.IsDir(filepath.Join(base, ".obsidian")) &&
		!hookrt.IsDir(filepath.Join(base, "projects"))
	var out []recalled
	for _, hit := range found.Results {
		if len(out) == recallHits {
			break
		}
		file := filepath.Join(found.Root, filepath.FromSlash(hit.Path))
		rel, err := filepath.Rel(base, file)
		if !admissible(hit.Path) {
			drops["inadmissible"]++
			continue
		}
		if err != nil || !hookrt.Exists(file) {
			drops["unrooted"]++
			continue
		}
		rel = filepath.ToSlash(rel)
		external := strings.HasPrefix(rel, "../") && !(projectsBeside && strings.HasPrefix(rel, "../projects/"))
		why := ""
		switch {
		case external && c.scope != "vault":
			why = "out_of_scope"
		case inRetiredPen(rel):
			why = "deduped"
		case c.sent[rel]:
			why = "already_sent"
		case !c.traces && isSessionTrace(file):
			why = "session_trace_no_temporal_bound"
		}
		if why != "" {
			drops[why]++
			continue
		}
		out = append(out, recalled{file: file, path: rel, slug: stem(rel[strings.LastIndex(rel, "/")+1:]), external: external, hit: hit})
	}
	return out, drops
}

// admissible is whether recall serves notes from this folder at all.
func admissible(rel string) bool {
	parts := strings.Split(rel, "/")
	for _, dir := range parts[:len(parts)-1] {
		if dir == "scratch" || dir == "_inbox" || strings.HasPrefix(dir, ".") {
			return false
		}
	}
	return true
}

// inRetiredPen is whether session start has already sent this note, from the
// folder the standing notes lived in before `standards/`.
func inRetiredPen(rel string) bool {
	name, ok := strings.CutPrefix(rel, "memory/_always-load/")
	return ok && !strings.Contains(name, "/") && !strings.HasPrefix(name, "moc-")
}

// isSessionTrace is whether a note is a session's handoff record. A trace is
// the best match for any prompt that was once pasted into a session, and it
// answers only a question about a time, so a prompt with no date is never sent
// one. The lines are read one by one because a trace's first is often longer
// than any head worth reading.
func isSessionTrace(path string) bool {
	f, err := os.Open(path)
	if err != nil {
		return false
	}
	defer f.Close()
	r := bufio.NewReader(io.LimitReader(f, kindProbeBytes))
	for n := 0; n <= kindProbeLines; n++ {
		line, err := r.ReadString('\n')
		line = strings.TrimRight(line, "\r\n")
		if n == 0 {
			if line != "---" {
				return false
			}
			continue
		}
		if line == "---" {
			return false
		}
		if key, value, ok := strings.Cut(line, ":"); ok && strings.TrimRight(key, " \t") == "kind" { // an indented one is some other field's text
			return strings.Trim(pytext.Strip(value), `"'`) == "session-trace"
		}
		if err != nil {
			return false
		}
	}
	return false
}

// aboveFloor drops the hits that scored too low to be worth a line, and says
// how many. RECALL_SCORE_FLOOR_SCALE multiplies the floor; 0 turns it off.
func aboveFloor(env hookrt.Env, hits []recalled, found Found) (kept []recalled, below int) {
	scale, err := strconv.ParseFloat(pytext.Strip(env.Get("RECALL_SCORE_FLOOR_SCALE")), 64)
	if err != nil {
		scale = 1
	}
	floor := floorHybrid
	if !found.Hybrid {
		floor = floorLexical
		if found.Documents < smallVaultNotes {
			floor = 0
		}
	}
	for _, h := range hits {
		if scale > 0 && h.hit.Score < floor*scale {
			below++
			continue
		}
		kept = append(kept, h)
	}
	return kept, below
}

// hitPointer is one hit as the session sees it: the header every hit has always
// had, then its title, its path and one line on what it says. The body is not
// sent, because five whole notes pass the size the host shows. ok is false for
// a note that will not read, or that this session may not be served: the file
// is what decides that, whatever the index still says of it.
func hitPointer(env hookrt.Env, h *recalled, mode string, excluded []string) (block string, ok bool) {
	text, ok := readHead(h.file, pointerReadHead)
	if !ok {
		return "", false
	}
	fm, body := alwaysload.ParseFrontmatter(text)
	h.fm = fm
	if unserved(fm, env.Get(canaryAskEnv)) || projectbind.NoteExcluded(h.path, fm["project"], excluded) {
		return "", false
	}
	title := oneLine(firstOf(h.hit.Title, fm["title"]), titleChars)
	if title == "" {
		title = h.slug
	}
	facts := append(kindOf(fm), fmt.Sprintf("score=%.2f daemon-%s", h.hit.Score, mode))
	above := h.path
	for strings.HasPrefix(above, "../") {
		above = above[3:]
	}
	if space, _, in := strings.Cut(above, "/"); in {
		facts = append(facts, "space: "+space)
	}
	facts = append(facts, tagsOf(fm)...)
	if h.external {
		facts = append(facts, "outside the memory root")
	}
	header := "### " + h.slug + " (" + strings.Join(facts, ", ")
	line := fmt.Sprintf("**%s** — `%s`", title, h.path)
	if summary := oneLine(firstOf(h.hit.Summary, fm["summary"], firstProseLine(body)), summaryChars); summary != "" {
		line += " — " + summary
	}
	return header + ")\n\n" + line, true
}

func firstOf(values ...string) string {
	for _, v := range values {
		if v != "" {
			return v
		}
	}
	return ""
}

// readHead is a file's first n characters; false when it will not read or is
// not UTF-8.
func readHead(path string, n int) (string, bool) {
	f, err := os.Open(path)
	if err != nil {
		return "", false
	}
	defer f.Close()
	raw, err := io.ReadAll(io.LimitReader(f, int64(n)*utf8.UTFMax))
	if err != nil {
		return "", false
	}
	head := pytext.Head(pytext.Newlines(string(raw)), n)
	return head, utf8.ValidString(head)
}

// fitTokens keeps the pointers that fit the token budget, best first. One that
// does not fit is passed over, so a shorter one after it still can.
func fitTokens(blocks []string, hits []recalled, budget int) ([]string, []recalled, int) {
	if budget <= 0 {
		return blocks, hits, 0
	}
	var keptBlocks []string
	var kept []recalled
	used := 0
	for i, b := range blocks {
		if n := estimateTokens(b); used+n <= budget {
			used += n
			keptBlocks = append(keptBlocks, b)
			kept = append(kept, hits[i])
		}
	}
	return keptBlocks, kept, len(blocks) - len(kept)
}

func recallText(root, mode string, blocks []string, omitted, budget int) string {
	out := append([]string{
		"# MemoryVault — recall hits for your prompt", "",
		fmt.Sprintf("%d notes match your prompt (by daemon %s rank; deduped against the always-load set and "+
			"what this session already has). Each line is a pointer, not the note: open the file when its "+
			"summary bears on the task. Paths are relative to `%s`.", len(blocks), mode, root),
		"These are candidates matched by similarity (lexical and/or dense vector), not verified answers — " +
			"judge them, don't just relay them.", ""}, blocks...)
	if omitted > 0 {
		out = append(out, fmt.Sprintf("> [!NOTE] recall truncated: %d entries omitted to stay within token budget "+
			"(budget=%s tokens estimated)", omitted, pytext.Comma(budget)))
	}
	return strings.Join(out, "\n")
}

// holdsNotes is whether a folder has any Markdown in it, hidden folders aside:
// what tells an index nobody has built from a vault with nothing in it. It stops
// looking at the deadline.
func holdsNotes(root string, deadline time.Time) bool {
	if real, err := filepath.EvalSymlinks(root); err == nil {
		root = real // a walk does not follow a link it starts from
	}
	found := false
	_ = filepath.WalkDir(root, func(p string, d fs.DirEntry, err error) error {
		if err != nil {
			return nil // a folder that will not open holds nothing for us
		}
		if time.Now().After(deadline) {
			return filepath.SkipAll
		}
		if d.IsDir() {
			if p != root && strings.HasPrefix(d.Name(), ".") {
				return filepath.SkipDir
			}
			return nil
		}
		if strings.HasSuffix(d.Name(), ".md") {
			found = true
			return filepath.SkipAll
		}
		return nil
	})
	return found
}
