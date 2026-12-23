package planstate

import (
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"unicode"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
	"github.com/alexherrero/agentm/daemon/internal/tracker"
)

// Plan is one open plan: a task's plan.md, or a PLAN-<name>.md.
type Plan struct {
	Name string // the task's folder, or the <name>
	Path string
	Task bool
}

// Label is the plan as a reader types it.
func (p Plan) Label() string {
	if p.Task {
		return "tasks/" + p.Name
	}
	return filepath.Base(p.Path)
}

// Listing is a project's open plans.
type Listing struct {
	Singleton string // the unnamed PLAN.md, "" when there is none
	Named     []Plan // by name
	Bound     string // what `.harness/active-plan` says, "" when nothing
}

// Plans is every open plan of the project. A task whose tracker says it is done
// or dropped is left out; one whose tracker is missing or cannot be read is
// still work, and stays.
func (p *Project) Plans() Listing {
	var l Listing
	if marker, ok, err := p.binding(); ok && err == nil {
		l.Bound, _, _ = strings.Cut(marker, "\n")
	}
	if p.Dir != "" {
		tasks := hookrt.Under(p.Dir, "tasks")
		for _, name := range entries(tasks) {
			plan := hookrt.Under(tasks, name, "plan.md")
			if !safeName(name) || !isFile(plan) {
				continue
			}
			if t, err := tracker.Read(hookrt.Under(tasks, name, "tracker.md")); err == nil && t.Finished() {
				continue
			}
			l.Named = append(l.Named, Plan{Name: name, Path: plan, Task: true})
		}
		return l
	}
	if plan := hookrt.Under(p.Local(), "PLAN.md"); isFile(plan) {
		l.Singleton = plan
	}
	for _, file := range entries(p.Local()) {
		name, ok := strings.CutPrefix(file, "PLAN-")
		if name, md := strings.CutSuffix(name, ".md"); ok && md && safeName(name) && !conflictCopy(file) && isFile(hookrt.Under(p.Local(), file)) {
			l.Named = append(l.Named, Plan{Name: name, Path: hookrt.Under(p.Local(), file)})
		}
	}
	return l
}

// ErrNameTheTask is a session bound to no plan in a project that keeps its plans
// as tasks: there is no plan it could mean.
var ErrNameTheTask = errors.New("no plan is bound, and this project keeps its plans as tasks")

// Files are a plan and what is kept beside it.
type Files struct{ Plan, Progress, Tracker string }

// Active is the files of the plan the session works on: the one
// `.harness/active-plan` names, else the repository's PLAN.md. A binding that
// names no plan is an error and never another plan. The files of an unbound
// session may not exist.
func (p *Project) Active() (Files, error) {
	marker, bound, err := p.binding()
	if err != nil {
		return Files{}, err
	}
	at := func(dir, plan, progress, tracker string) Files {
		return Files{hookrt.Under(dir, plan), hookrt.Under(dir, progress), hookrt.Under(dir, tracker)}
	}
	if !bound {
		if p.Dir != "" {
			return Files{}, ErrNameTheTask
		}
		return at(p.Local(), "PLAN.md", "progress.md", "tracker.md"), nil
	}
	name := planName(marker)
	if name == "" || !safeName(name) {
		return Files{}, errors.New(".harness/active-plan names no usable plan")
	}
	files := at(p.Local(), "PLAN-"+name+".md", "progress-"+name+".md", "tracker-"+name+".md")
	if p.Dir != "" {
		folder, err := p.task(name)
		if err != nil {
			return Files{}, err
		}
		files = at(folder, "plan.md", "progress.md", "tracker.md")
	}
	if body, err := hookrt.ReadText(files.Plan); err != nil || pytext.Strip(body) == "" {
		return Files{}, errors.New(".harness/active-plan names a plan that is absent or empty")
	}
	return files, nil
}

// planName is the plan a binding names, "" for none: `PLAN-x.md` is x.
func planName(marker string) string {
	name := strings.TrimPrefix(strings.TrimSuffix(marker, ".md"), "PLAN-")
	if name == "PLAN" {
		return ""
	}
	return name
}

// Task is the task `.harness/active-plan` names, there or not; "" for none.
func (p *Project) Task() (string, error) {
	marker, _, err := p.binding()
	if err != nil {
		return "", err
	}
	first := ""
	if lines := pytext.SplitLines(marker); len(lines) > 0 {
		first = lines[0]
	}
	name := pytext.Strip(planName(pytext.Strip(first)))
	if name == "." || name == ".." || strings.ContainsAny(name, "/\\\x00") {
		return "", nil
	}
	return name, nil
}

var numbered = regexp.MustCompile(`^\d{3}-(.+)$`)

// task is the folder of the one task called name, by its whole name or by the
// part after its number, open or put away in completed/.
func (p *Project) task(name string) (string, error) {
	homes := []string{hookrt.Under(p.Dir, "tasks"), hookrt.Under(p.Dir, "completed", "tasks")}
	found := map[string]string{} // the open one when both hold it
	for _, home := range homes {
		for _, n := range entries(home) {
			if dir := hookrt.Under(home, n); found[n] == "" && safeName(n) && hookrt.IsDir(dir) {
				found[n] = dir
			}
		}
	}
	if dir := found[name]; dir != "" {
		return dir, nil
	}
	var match []string
	for n, dir := range found {
		if m := numbered.FindStringSubmatch(n); m != nil && m[1] == name {
			match = append(match, dir)
		}
	}
	if len(match) != 1 {
		return "", errors.New(".harness/active-plan names no one task")
	}
	return match[0], nil
}

// binding is the text of `.harness/active-plan`, and whether the file is there.
func (p *Project) binding() (text string, there bool, err error) {
	path := hookrt.Under(p.Local(), "active-plan")
	if !isFile(path) {
		return "", false, nil
	}
	text, err = hookrt.ReadText(path)
	return pytext.Strip(text), true, err
}

// inside is true when folder is top or below it. The disk is asked, because one
// folder can be spelled in several ways.
func inside(folder, top string) bool {
	want, err := os.Stat(top)
	if err != nil {
		return false
	}
	if folder, err = filepath.Abs(folder); err != nil {
		return false
	}
	if folder, err = filepath.EvalSymlinks(folder); err != nil {
		return false
	}
	for {
		if at, err := os.Stat(folder); err == nil && os.SameFile(at, want) {
			return true
		}
		up := filepath.Dir(folder)
		if up == folder {
			return false
		}
		folder = up
	}
}

// NeedsSetup is true for a repository agentm has not been set up in and has not
// been told to leave alone. agentm's own source is not one to set up, and nor is
// the vault, or a repository kept inside it.
func (p *Project) NeedsSetup(env hookrt.Env) bool {
	at := func(parts ...string) string { return hookrt.Under(p.Folder, parts...) }
	if !hookrt.Exists(at(".git")) || hookrt.Exists(at(".agentm-no-register")) ||
		(hookrt.IsDir(at("harness")) && isFile(at("scripts", "harness_memory.py"))) {
		return false
	}
	if inside(p.Folder, hookrt.VaultRoot(env)) {
		return false
	}
	setup := hookrt.Under(p.Local(), "project.json")
	if p.Dir != "" {
		setup = hookrt.Under(p.Dir, "desk", "project.json")
	}
	set, _ := object(setup)
	if skills, _ := set["skills"].(map[string]any); len(skills) > 0 {
		return false
	}
	if p.registry == "" {
		return true
	}
	list := hookrt.Under(hookrt.StateDir(env), "repos.json")
	if hookrt.StateDir(env) == "" || !hookrt.Exists(list) {
		list = p.registry
	}
	registry, _ := object(list)
	repos, _ := registry["repos"].([]any)
	for _, r := range repos {
		if m, _ := r.(map[string]any); m != nil && m["slug"] == p.Slug {
			return false
		}
	}
	return true
}

// safeName is true for a name that stays in the folder it is joined onto and
// prints as one line: the hooks print names into an agent's context.
func safeName(s string) bool {
	return s != "." && s != ".." && !strings.ContainsAny(s, "/\\:") && !strings.ContainsFunc(s, unicode.IsControl)
}

var numberedCopy = regexp.MustCompile(`\s+\(\d+\)(\.[^.]+)?$`)

// conflictCopy is true for the name a sync client gives a file two machines
// changed at once.
func conflictCopy(name string) bool {
	low := pytext.Lower(name)
	return strings.Contains(low, "(conflicted copy") || strings.Contains(low, "[conflict") ||
		strings.HasPrefix(low, "copy of ") || numberedCopy.MatchString(name)
}

// entries is the names in a folder, sorted; none when it will not open.
func entries(dir string) []string {
	list, _ := os.ReadDir(dir)
	names := make([]string, len(list))
	for i, e := range list {
		names[i] = e.Name()
	}
	return names
}

func isFile(path string) bool {
	st, err := os.Stat(path)
	return err == nil && st.Mode().IsRegular()
}
