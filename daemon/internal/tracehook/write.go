package tracehook

import (
	"bufio"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/planstate"
	"github.com/alexherrero/agentm/daemon/internal/projectbind"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
	"github.com/alexherrero/agentm/daemon/internal/recallhook"
	"github.com/alexherrero/agentm/daemon/internal/vaultlock"
)

// typedCeiling is the longest message a person is taken to have typed:
// AGENTM_MAX_OPERATOR_UTTERANCE_CHARS, else 4,000 characters.
func typedCeiling(env hookrt.Env) int {
	if n, ok := pytext.Int(env.Get("AGENTM_MAX_OPERATOR_UTTERANCE_CHARS")); ok {
		return n
	}
	return 4000
}

// record writes the session's trace under the memory root, and returns its
// path; "" when there is nothing to write. A session with nobody at it leaves
// no trace, and nor does a trial, one that only said it was ready, or a
// subagent's transcript, whose work is its parent's.
func record(env hookrt.Env, memoryRoot, path, session string) (string, error) {
	file, err := readTranscript(path)
	if err != nil {
		return "", err
	}
	r := &reading{transcript: file, ceiling: typedCeiling(env)}
	if !r.attended() || r.trial() || r.onlyReady() || has(strings.Split(filepath.ToSlash(path), "/"), "subagents") {
		return "", nil
	}
	known := noteNames(memoryRoot)
	t := r.traceOf(env, memoryRoot, session, known)
	if len(t.captured)+len(t.recalled)+len(t.candidates)+len(t.ideas) == 0 {
		return "", nil
	}
	return t.write(env, memoryRoot, known)
}

func (r *reading) traceOf(env hookrt.Env, memoryRoot, session string, known names) *trace {
	vault := recallhook.VaultRoots(memoryRoot)[0]
	lines, remarks := r.mine(r.standing(env, memoryRoot), homeRelative(env, r.path))
	captured, recalled := r.memoryNotes()
	start, end, dated := r.span()
	if dated {
		for _, name := range recalledBetween(env, start, end) {
			// The history is the machine's: it has names that are no note.
			if name = known.spelled(name); name != "" && !has(captured, name) && !has(recalled, name) {
				recalled = append(recalled, name)
			}
		}
	} else {
		start = env.Now().UTC()
	}
	captured = captured[:min(len(captured), maxTouched)]
	recalled = recalled[:min(len(recalled), maxTouched-len(captured))]
	t := &trace{day: start.Format("2006-01-02"), session: session, captured: captured, recalled: recalled, outcome: r.recap(),
		candidates: lines[:min(len(lines), maxCandidates)], ideas: remarks[:min(len(remarks), maxIdeas)]}
	asked := r.firstLine()
	t.asked = pytext.Head(asked, askedChars)
	t.project, t.task = r.binding(vault)
	if t.named = r.name != ""; t.named {
		t.title = pytext.Head(r.name, titleChars)
	} else if t.title = typedTitle(asked); t.title == "" {
		t.title = unread(session)
	}
	return t
}

// typedTitle is a title from the line the operator typed: its first sentence
// when that fits, else the words that do. "" for a path or an attachment.
func typedTitle(line string) string {
	r := []rune(line)
	if len(r) == 0 || isPath(line) {
		return ""
	}
	if len(r) <= typedChars {
		return line
	}
	for i, c := range r[:len(r)-1] {
		if strings.ContainsRune(".?!", c) && pytext.IsSpace(r[i+1]) {
			if i < typedChars {
				return string(r[:i+1])
			}
			break
		}
	}
	cut := string(r[:typedChars])
	for i := typedChars; i > typedChars/2; i-- {
		if r[i] == ' ' {
			cut = string(r[:i])
			break
		}
	}
	return strings.TrimRight(cut, " ,;:-–—(`\"'") + "…"
}

func isPath(s string) bool {
	switch {
	case strings.HasPrefix(s, "@"), strings.HasPrefix(s, "~"), strings.HasPrefix(s, "/"), strings.HasPrefix(s, "`/"):
		return true
	}
	return len(s) > 2 && s[1:3] == `:\` && (s[0] >= 'a' && s[0] <= 'z' || s[0] >= 'A' && s[0] <= 'Z')
}

// binding is the project and the task the session worked on: from the first
// folder it names that has a project, else from the folder its transcript is
// filed under.
func (r *reading) binding(vault string) (project, task string) {
	for _, cwd := range r.cwds {
		if project = projectbind.SessionProject(vault, cwd); project != "" {
			task, _ = (&planstate.Project{Folder: hookrt.CleanPath(hookrt.Env{}, cwd)}).Task()
			return project, task
		}
	}
	return projectbind.TranscriptProject(vault, filepath.Base(filepath.Dir(r.path))), ""
}

// standing is what a session carries before the operator says a word. A file
// that will not read is left out.
func (r *reading) standing(env hookrt.Env, memoryRoot string) []source {
	var out []source
	add := func(label, path string) {
		if raw, err := os.ReadFile(path); err == nil {
			out = append(out, source{label, fold(string(raw))})
		}
	}
	home := env.Home()
	if home != "" {
		add("~/.claude/CLAUDE.md", filepath.Join(home, ".claude", "CLAUDE.md"))
	}
	for _, m := range r.messages {
		cwd := str(m, "cwd")
		if cwd == "" {
			continue
		}
		// The nearest one above: the folder may be a worktree that is gone.
		for p := hookrt.CleanPath(hookrt.Env{}, cwd); p != hookrt.ParentOf(p) && p != home; p = hookrt.ParentOf(p) {
			if f := hookrt.Under(p, "AGENTS.md"); isFile(f) {
				add("AGENTS.md", f)
				break
			}
		}
		break
	}
	for _, p := range recallhook.AlwaysLoadFiles(memoryRoot) {
		add("standards/"+filepath.Base(p), p)
	}
	return out
}

func isFile(p string) bool {
	st, err := os.Stat(p)
	return err == nil && st.Mode().IsRegular()
}

// homeRelative is a path as `~/…` when it is under the home folder.
func homeRelative(env hookrt.Env, path string) string {
	p := hookrt.CleanPath(env, path)
	if home := env.Home(); home != "" {
		real, err := vaultlock.RealPath(p)
		top, homeErr := vaultlock.RealPath(home)
		if err == nil && homeErr == nil {
			if rel, ok := strings.CutPrefix(real, strings.TrimSuffix(top, string(filepath.Separator))+string(filepath.Separator)); ok {
				return "~/" + filepath.ToSlash(rel)
			}
		}
	}
	return filepath.ToSlash(p)
}

// recalledBetween is the notes the prompt hook gave out between two times.
func recalledBetween(env hookrt.Env, start, end time.Time) []string {
	path := env.Get("AGENTM_RECALL_HISTORY")
	if path == "" {
		if env.Home() == "" {
			return nil
		}
		path = filepath.Join(env.Home(), ".cache", "agentm", "telemetry", "recall-history.jsonl")
	}
	if !isFile(path) {
		return nil
	}
	f, err := os.Open(path)
	if err != nil {
		return nil
	}
	defer f.Close()
	var out []string
	for rows := bufio.NewReader(f); ; {
		line, err := rows.ReadBytes('\n')
		if v, bad := pytext.Loads(line); bad == nil {
			row := object(v)
			if at, ok := pytext.ParseTime(row["ts"]); ok && !at.Before(start) && !at.After(end) {
				slugs, _ := row["hit_slugs"].([]any)
				for _, s := range slugs {
					if s, _ := s.(string); s != "" && !has(out, s) {
						out = append(out, s)
					}
				}
			}
		}
		if err != nil {
			return out
		}
	}
}

// noteNames is every note's name in the vault the memory root is in: the
// nearest folder at or above it that is an Obsidian vault or a repository.
func noteNames(memoryRoot string) names {
	vault := memoryRoot
	for p, i := memoryRoot, 0; i < 3; p, i = hookrt.ParentOf(p), i+1 {
		if hookrt.IsDir(hookrt.Under(p, ".obsidian")) || hookrt.Exists(hookrt.Under(p, ".git")) {
			vault = p
			break
		}
	}
	known := names{}
	eachNote(vault, func(path string) {
		name := strings.TrimSuffix(filepath.Base(path), ".md")
		known[name] = name
		if low := pytext.Lower(name); known[low] == "" {
			known[low] = name
		}
	})
	return known
}

// eachNote calls fn with every Markdown file below dir, a folder's own before
// its subfolders'. A hidden folder is not opened, and nor is a link to one.
func eachNote(dir string, fn func(path string)) {
	entries, _ := os.ReadDir(dir)
	for _, e := range entries {
		if !e.IsDir() && strings.HasSuffix(e.Name(), ".md") {
			fn(filepath.Join(dir, e.Name()))
		}
	}
	for _, e := range entries {
		if e.IsDir() && !strings.HasPrefix(e.Name(), ".") {
			eachNote(filepath.Join(dir, e.Name()), fn)
		}
	}
}

func tracesDir(memoryRoot string) string { return hookrt.Under(memoryRoot, "memory", "episodic") }

// tracesIn is the traces' names without `.md`, sorted.
func tracesIn(memoryRoot string) []string {
	entries, _ := os.ReadDir(tracesDir(memoryRoot))
	var out []string
	for _, e := range entries {
		if name, ok := strings.CutSuffix(e.Name(), ".md"); ok {
			out = append(out, name)
		}
	}
	return out
}

const headChars = 16384

// headOf is the first part of a file, enough for its frontmatter.
func headOf(path string) (string, bool) {
	f, err := os.Open(path)
	if err != nil {
		return "", false
	}
	defer f.Close()
	raw, err := io.ReadAll(io.LimitReader(f, headChars*utf8.UTFMax))
	if err != nil {
		return "", false
	}
	if len(raw) == headChars*utf8.UTFMax {
		for i := 0; i < utf8.UTFMax && !utf8.Valid(raw); i++ {
			raw = raw[:len(raw)-1] // a character cut in two
		}
	}
	return pytext.Head(pytext.Newlines(string(raw)), headChars), utf8.Valid(raw)
}

// existing is the trace a session has, by the id in it; "" for none. Of two, the
// one titled from a request wins, then the older. One another trace replaced is
// never it.
func existing(memoryRoot, session string) string {
	type found struct{ rank, created, name string }
	var all []found
	for _, name := range tracesIn(memoryRoot) {
		head, ok := headOf(hookrt.Under(tracesDir(memoryRoot), name+".md"))
		if !ok {
			continue
		}
		if len(head) < 4 || !strings.Contains(head[4:], "\n---\n") {
			head += "\n---\n"
		}
		s := readSheet(head)
		if s.line("session") == "" || s.value("session") != session || pytext.Lower(s.value("lifecycle")) == "superseded" ||
			s.value("superseded_by") != "" {
			continue
		}
		rank := "titled"
		if s.line("title") != "" && s.value("title") == unread(session) {
			rank = "unread"
		}
		all = append(all, found{rank, s.value("created"), name})
	}
	if len(all) == 0 {
		return ""
	}
	sort.Slice(all, func(i, j int) bool {
		a, b := all[i], all[j]
		if a.rank != b.rank {
			return a.rank < b.rank
		}
		if a.created != b.created {
			return a.created < b.created
		}
		return a.name+".md" < b.name+".md"
	})
	return all[0].name
}

func stemsByKey(memoryRoot string) map[dayAndHead][]string {
	out := map[dayAndHead][]string{}
	for _, name := range tracesIn(memoryRoot) {
		if k, ok := keyOf(name); ok {
			out[k] = append(out[k], name)
		}
	}
	return out
}

func (t *trace) write(env hookrt.Env, memoryRoot string, known names) (string, error) {
	name := existing(memoryRoot, t.session)
	s, base := t.render(), ""
	if name == "" {
		name = t.slug()
	} else {
		var err error
		if base, err = pytext.ReadText(hookrt.Under(tracesDir(memoryRoot), name+".md")); err != nil {
			return "", err
		}
		s = merged(base, strings.Replace(s, "slug: "+t.slug()+"\n", "slug: "+name+"\n", 1), t.session)
		if t.named && readSheet(base).value(summarizedKey) == "" {
			// The app names a session a moment after its first turn.
			if old := readSheet(s).line("title"); old != "" {
				s = strings.Replace(s, old, "title: "+quoted(t.title), 1)
			}
		}
	}
	s = checkedLinks(followed(s, stemsByKey(memoryRoot)), known)
	path := hookrt.Under(tracesDir(memoryRoot), name+".md")
	if base != "" {
		if s == base {
			return path, nil
		}
		s = withUpdated(s, env.Now().Format("2006-01-02"))
	}
	if err := hookrt.ReplaceFile(path, s); err != nil {
		return "", err
	}
	if base == "" {
		followIn(memoryRoot, name)
	}
	return path, nil
}

// followIn points every note that links this session's trace by an old name at
// the name it has now.
func followIn(memoryRoot, stem string) {
	k, ok := keyOf(stem)
	if !ok {
		return
	}
	stems := map[dayAndHead][]string{k: stemsByKey(memoryRoot)[k]}
	eachNote(recallhook.VaultRoots(memoryRoot)[0], func(path string) {
		if strings.TrimSuffix(filepath.Base(path), ".md") == stem {
			return
		}
		s, err := pytext.ReadText(path)
		if err != nil || !strings.Contains(s, "-"+k.head) {
			return
		}
		if now := followed(s, stems); now != s {
			_ = hookrt.ReplaceFile(path, now)
		}
	})
}
