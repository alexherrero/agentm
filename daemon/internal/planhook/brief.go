package planhook

import (
	"context"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/planstate"
	"github.com/alexherrero/agentm/daemon/internal/projectbind"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
	"github.com/alexherrero/agentm/daemon/internal/recallhook"
	"github.com/alexherrero/agentm/daemon/internal/tracker"
)

// BriefBudget is the most the brief waits for its files. The two things around
// it have less: the ceiling line half of it, the plan block a quarter, so the
// three stay inside the five seconds the host allows.
const BriefBudget = 2 * time.Second

// A host collapses a session-start print that is much larger, unread.
const (
	briefLines = 20
	briefWidth = 160
)

// BriefHook opens a session on where its project and task stand: each tracker's
// State and Next, the last progress and two counts. A session with no tracker
// opens on the plan block the context hook prints.
func BriefHook(budget time.Duration) hookrt.Hook {
	return hookrt.Hook{
		Name: "project-brief", Event: hookrt.SessionStart, NeedsEngine: true, NotInstalled: contextNotInstalled,
		Run: func(ctx *hookrt.Context) (res hookrt.Result) {
			// Said here and not by the hook that sends the tier, whose print is
			// large and collapsed unread.
			res.Stdout, _ = within(budget/2, func(context.Context) (string, error) { return ceilingLine(memoryRoot(ctx)) })
			folder := sessionFolder(ctx)
			if hookrt.IsDir(folder) {
				lines, _ := within(budget, func(c context.Context) ([]string, error) { return brief(c, ctx, folder) })
				if len(lines) > 0 {
					res.Stdout += strings.Join(lines, "\n") + "\n"
					res.Stderr = "[project-brief] brief for " + folder + "\n"
					return res
				}
			}
			block := planBlockResult(ctx, folder, budget/4)
			res.Stdout, res.Stderr = res.Stdout+block.Stdout, block.Stderr
			return res
		},
	}
}

// tierCeiling is the most the always-load tier should be. The packaged part is
// held to it by scripts/check-always-load-budget.py; the rest is the operator's
// own, so it gets a line and not a failure.
const tierCeiling = 40_000

func ceilingLine(root string) (string, error) {
	if root == "" {
		return "", nil
	}
	total, err := recallhook.AlwaysLoadTokens(root)
	if err != nil || total <= tierCeiling {
		return "", err
	}
	return fmt.Sprintf("[agentm] always-load tier is %s tokens, over the %s ceiling — every session pays this before your first word. Trim standards/.\n",
		pytext.Comma(total), pytext.Comma(tierCeiling)), nil
}

// brief is the brief's lines, none when neither the task nor the project has a
// tracker, or when the project keeps its notes to folders this one is not in.
func brief(c context.Context, ctx *hookrt.Context, folder string) ([]string, error) {
	name := projectbind.SessionProject("", folder) // the repository's own word, as the tracker writers take it
	if name == "" {
		return nil, nil
	}
	project, err := planstate.Find(c, ctx.Env, folder)
	if err != nil {
		return nil, err
	}
	task, err := project.Task()
	if err != nil {
		return nil, err
	}
	memory := memoryRoot(ctx)
	if memory != "" {
		walled, err := projectbind.Exclusions(recallhook.VaultRoots(memory)[0], folder)
		if err != nil || projectbind.NoteExcluded("projects/"+name+"/tracker.md", name, walled) || oneOf(project.Dir, walled) {
			return nil, err
		}
	}
	files, _ := project.Active() // none is a shape, not a fault: the project's own lines stand alone
	if project.Dir == "" {
		files.Progress, files.Tracker = ownFile(files.Progress), ownFile(files.Tracker)
	}
	b := standing{project: name, task: task, unfiled: unfiled(memory, name), progress: lastProgress(files.Progress)}
	if task != "" {
		b.taskTracker, b.plan = readTracker(files.Tracker), files.Plan
	}
	if project.Dir != "" {
		b.projectTracker = readTracker(hookrt.Under(project.Dir, "tracker.md"))
		b.followups = openFollowups(hookrt.Under(project.Dir, "docs", "followups.md"))
	}
	return b.lines(), nil
}

// oneOf is true when a project's folder is one of those named, or is inside one.
// It asks the disk: a repository can spell a project's name in many ways that
// open one folder.
func oneOf(dir string, names []string) bool {
	for dir != "" {
		up := filepath.Dir(dir)
		here, err := os.Stat(dir)
		for _, name := range names {
			if named, nerr := os.Stat(hookrt.Under(up, name)); err == nil && nerr == nil && os.SameFile(here, named) {
				return true
			}
		}
		if up == dir || strings.EqualFold(filepath.Base(up), "projects") {
			break
		}
		dir = up
	}
	return false
}

// ownFile is path, or "" for a link: a cloned repository could name any file of
// the user's with one, and its lines would be printed.
func ownFile(path string) string {
	if st, err := os.Lstat(path); err != nil || st.Mode()&os.ModeSymlink != 0 {
		return ""
	}
	return path
}

// standing is what the brief says.
type standing struct {
	project, task               string
	projectTracker, taskTracker *tracker.Tracker
	progress                    []string
	followups, unfiled          int
	plan                        string
}

func (b standing) lines() []string {
	if b.projectTracker == nil && b.taskTracker == nil {
		return nil
	}
	head := "[agentm] " + short(b.project)
	if b.task != "" {
		head += " · task " + short(b.task)
	}
	out := []string{head + " — pass both as project and task when you capture"}
	// add is a label and its lines, the first on the label's own.
	add := func(label string, lines []string) {
		for i, l := range lines {
			if i == 0 {
				out = append(out, label+": "+l)
			} else {
				out = append(out, "  "+l)
			}
		}
	}
	state := func(t *tracker.Tracker, most int) []string {
		if l := firstLines(t.Sections["State"], most); len(l) > 0 {
			return l
		}
		return []string{"(no State written)"}
	}
	if t := b.projectTracker; t != nil {
		add("Project state", state(t, 2))
		add("Project next", firstLines(t.Sections["Next"], 1))
	}
	if t := b.taskTracker; t != nil {
		add("Task state ("+t.Fields["status"]+")", state(t, 4))
		add("Task next", firstLines(t.Sections["Next"], 3))
	}
	if len(b.progress) > 0 {
		out = append(out, "Recent progress:")
		for _, l := range b.progress {
			out = append(out, "  "+l)
		}
	}
	out = append(out, fmt.Sprintf("Open follow-ups: %d · unfiled captures with project %s: %d", b.followups, short(b.project), b.unfiled))
	if b.plan != "" {
		out = append(out, "Plan: "+filepath.ToSlash(b.plan)) // a session's tools take these on Windows too
	}
	out = out[:min(len(out), briefLines)]
	for i, l := range out {
		if l = strings.TrimRightFunc(oneLine(l), pytext.IsSpace); pytext.Len(l) > briefWidth {
			l = pytext.Head(l, briefWidth-1) + "…"
		}
		out[i] = l
	}
	return out
}

func firstLines(text string, n int) []string {
	lines := written(text)
	return lines[:min(len(lines), n)]
}

// written is the lines of a text that have something on them.
func written(text string) (out []string) {
	for _, l := range pytext.SplitLines(text) {
		if l = pytext.Strip(l); l != "" {
			out = append(out, l)
		}
	}
	return out
}

// readTracker is a tracker that is there and reads, else nil: a malformed one is
// check-tracker-schema's to report.
func readTracker(path string) *tracker.Tracker {
	t, err := tracker.Read(path)
	if err != nil {
		return nil
	}
	return t
}

// markerLines are what a compaction marker writes under its heading.
var markerLines = []string{"- trigger:", "- branch:", "- /compact instructions:", "- The session was compacted at this point.",
	"were written before the context was lost;", "alone does not carry the per-file specifics"}

// lastProgress is the last three lines of a progress log. A compaction's marker
// there says nothing about the work, and is left out.
func lastProgress(path string) []string {
	text, err := hookrt.ReadText(path)
	if err != nil {
		return nil
	}
	var lines []string
	inMarker := false
	for _, l := range pytext.SplitLines(text) {
		l = pytext.Strip(l)
		inMarker = strings.HasPrefix(l, "## compaction event") ||
			inMarker && (l == "" || slices.ContainsFunc(markerLines, func(m string) bool { return strings.HasPrefix(l, m) }))
		if l != "" && !inMarker {
			lines = append(lines, l)
		}
	}
	return lines[max(0, len(lines)-3):]
}

// openFollowups counts a follow-ups file's unchecked boxes, and the rows of each
// table with a Status column whose status has no ✅. Any other table is part of
// an entry.
func openFollowups(path string) int {
	text, err := hookrt.ReadText(path)
	if err != nil {
		return 0
	}
	rows := pytext.SplitLines(text)
	for i := range rows {
		rows[i] = pytext.Strip(rows[i])
	}
	n, status := 0, -1
	for i, row := range rows {
		switch {
		case strings.HasPrefix(row, "- [ ]"):
			n++
		case len(row) < 2 || row[0] != '|' || row[len(row)-1] != '|':
			status = -1 // a table ends at the first line that is no row
		case isRule(row):
		case i+1 < len(rows) && isRule(rows[i+1]):
			status = slices.IndexFunc(cells(row), func(c string) bool { return pytext.Lower(c) == "status" })
		case status >= 0:
			if c := cells(row); status < len(c) && !strings.Contains(c[status], "✅") {
				n++
			}
		}
	}
	return n
}

func cells(row string) []string {
	c := strings.Split(strings.Trim(row, "|"), "|")
	for i := range c {
		c[i] = pytext.Strip(c[i])
	}
	return c
}

// isRule is true for the line of dashes under a table's header.
func isRule(row string) bool {
	return strings.HasPrefix(row, "|") &&
		!slices.ContainsFunc(cells(row), func(c string) bool { return strings.Trim(c, "-: ") != "" || c == "" })
}

var (
	statusLine  = regexp.MustCompile(`(?m)^status:[ \t]*(.+?)[ \t]*$`)
	projectLine = regexp.MustCompile(`(?m)^project:[ \t]*(.+?)[ \t]*$`)
)

// unfiled counts the captures still to be filed that carry the project's name.
func unfiled(memoryRoot, project string) (n int) {
	if memoryRoot == "" {
		return 0
	}
	memory := hookrt.Under(memoryRoot, "memory")
	classes, _ := os.ReadDir(memory)
	for _, class := range classes {
		if class.Name() == "mocs" { // maps, not captures
			continue
		}
		notes, _ := os.ReadDir(hookrt.Under(memory, class.Name()))
		for _, note := range notes {
			if !strings.HasSuffix(note.Name(), ".md") {
				continue
			}
			head := noteHead(hookrt.Under(memory, class.Name(), note.Name()))
			if field(head, statusLine) == "unfiled" && field(head, projectLine) == pytext.Lower(pytext.Strip(project)) {
				n++
			}
		}
	}
	return n
}

// noteHead is the start of a note, which its frontmatter fits in.
func noteHead(path string) string {
	f, err := os.Open(path)
	if err != nil {
		return ""
	}
	defer f.Close()
	head, _ := io.ReadAll(io.LimitReader(f, 4096))
	return string(head)
}

// field is one frontmatter field of a note's head, lower case and unquoted.
func field(head string, line *regexp.Regexp) string {
	head = strings.ReplaceAll(head, "\r\n", "\n")
	rest, ok := strings.CutPrefix(head, "---\n")
	if !ok {
		return ""
	}
	block, _, _ := strings.Cut("\n"+rest, "\n---")
	m := line.FindStringSubmatch(block)
	if m == nil {
		return ""
	}
	return pytext.Lower(strings.Trim(m[1], `'"`))
}
