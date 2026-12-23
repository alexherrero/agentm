// Package planhook is the three session hooks that keep an agent on its plan:
// where the plans are at a session's start, a marker in the progress log when a
// conversation is compacted, and a word about it to the session that resumes.
package planhook

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"
	"unicode"

	"github.com/alexherrero/agentm/daemon/internal/config"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/planstate"
)

// The most each hook waits for a plan to be found. The vault may be in a synced
// folder that has stalled, and a session's start does not wait for it.
const (
	ContextBudget  = 500 * time.Millisecond
	ReanchorBudget = 2 * time.Second
)

const contextPrefix = "[harness-context] "

// The most plans the block lists, and the size it stops listing at: a host cuts a
// hook's output at 10,000 characters, which a project with hundreds of tasks
// would pass, and the active plan is named last.
const (
	plansShown = 25
	listed     = 6000
)

const contextNotInstalled = contextPrefix + "harness_memory.py resolver unavailable — skipped\n"

// ContextHook tells a session where the plans of its repository are, or offers
// to set the repository up when agentm does not know it. A line about the night
// comes after, which has four times the block's budget.
func ContextHook(budget time.Duration) hookrt.Hook {
	return hookrt.Hook{
		Name: "harness-context", Event: hookrt.SessionStart, NeedsEngine: true, NotInstalled: contextNotInstalled,
		Run: func(ctx *hookrt.Context) (res hookrt.Result) {
			folder := sessionFolder(ctx)
			blockOnly := ctx.Env.Get("AGENTM_PLAN_BLOCK_ONLY") == "1"
			if !blockOnly && hookrt.IsDir(folder) && briefOwnsTheBlock(ctx.Env, folder) {
				res.Stderr = contextPrefix + "plan block left to project-brief-session-start\n"
			} else {
				res = planBlockResult(ctx, folder, budget)
			}
			if blockOnly || !hookrt.IsDir(folder) {
				return res
			}
			night, _ := within(4*budget, func(context.Context) (nightLine, error) {
				return morningLine(ctx.Env, memoryRoot(ctx)), nil
			})
			res.Stdout += night.say(ctx.Env)
			return res
		},
	}
}

// planBlockResult is the plan block, or the offer to set the repository up.
func planBlockResult(ctx *hookrt.Context, folder string, budget time.Duration) (res hookrt.Result) {
	say := func(format string, args ...any) { res.Stderr = contextPrefix + fmt.Sprintf(format, args...) + "\n" }
	if !hookrt.IsDir(folder) {
		say("event cwd not a directory — skipped")
		return res
	}
	found, _ := within(budget, func(c context.Context) (found lookup, err error) {
		p, err := planstate.Find(c, ctx.Env, folder)
		if err != nil {
			return found, err
		}
		found.Listing = p.Plans()
		if found.Singleton != "" {
			found.progress = hookrt.Under(hookrt.ParentOf(found.Singleton), "progress.md")
		}
		if len(found.Named) == 0 && !isFile(found.progress) {
			found.progress, found.newProject = "", p.NeedsSetup(ctx.Env)
		}
		return found, nil
	})
	plans, progress := found.Listing, found.progress
	switch {
	case len(plans.Named) > 0:
		res.Stdout = planBlock(plans)
		say("injected %d named plan(s) for slug=%s", len(plans.Named), filepath.Base(folder))
	case progress != "":
		res.Stdout = "[agentm] Project state for this repo lives in .harness/:\n" +
			"  PLAN.md:     " + plans.Singleton + "\n" +
			"  progress.md: " + progress + "\n" +
			"Read PLAN.md before answering plan-status questions or running /work or /release.\n"
		say("injected vault paths for slug=%s", filepath.Base(folder))
	case found.newProject:
		res.Stdout = "[agentm] New project — I haven't configured this repo. Say 'configure this project' or run /setup --detect.\n"
		say("configure-nudge emitted for %s", folder)
	default:
		say("non-harness cwd or vault paths unresolved — skipped")
	}
	return res
}

// lookup is all the block needs to know, found in one go.
type lookup struct {
	planstate.Listing
	progress   string // the singleton's log, "" when it has none
	newProject bool
}

func planBlock(l planstate.Listing) string {
	var b strings.Builder
	b.WriteString("[agentm] Project state for this repo lives in .harness/:\n" +
		"Named-plan mode - this repo has more than one active plan:\n")
	line := func(label, path string) { fmt.Fprintf(&b, "  %-22s %s\n", label, path) }
	if l.Singleton != "" {
		line("PLAN.md", l.Singleton)
	}
	for i, p := range l.Named {
		if i == plansShown || b.Len()+len(p.Label())+len(p.Path) > listed {
			fmt.Fprintf(&b, "  ... and %d more (the active plan is named below)\n", len(l.Named)-i)
			break
		}
		line(p.Label(), p.Path)
	}
	if l.Bound != "" {
		bound := short(l.Bound)
		at := fmt.Sprintf("DANGLING - PLAN-%[1]s.md not found, nor tasks/%[1]s/plan.md; run doctor.", bound)
		for _, p := range l.Named {
			if p.Name == l.Bound {
				at = p.Path
				break
			}
		}
		fmt.Fprintf(&b, "Active plan (.harness/active-plan -> %s): %s\n", bound, at)
	}
	b.WriteString("Read the plan you own (or the .harness/active-plan one) before /work or /release.\n")
	return b.String()
}

// short is a binding fit to print. It is whatever the repository's file says, and
// what is printed is read as the agent's own instructions.
func short(s string) string {
	if r := []rune(oneLine(s)); len(r) > 100 {
		return string(r[:100]) + "..."
	}
	return oneLine(s)
}

// oneLine is s with nothing in it that moves a terminal or starts a line.
func oneLine(s string) string {
	return strings.Map(func(r rune) rune {
		if unicode.IsControl(r) || r == '\u2028' || r == '\u2029' {
			return ' '
		}
		return r
	}, s)
}

// briefOwnsTheBlock is true while the opening brief is registered beside this
// hook. The brief prints the plan block itself when a session has no tracker to
// open on, so the block is never printed twice. The brief's name is the one in
// its command, or its script's in the settings of an install not yet updated.
func briefOwnsTheBlock(env hookrt.Env, folder string) bool {
	files := []string{filepath.Join(folder, ".claude", "settings.json"), filepath.Join(folder, ".claude", "settings.local.json")}
	if home := env.Home(); home != "" {
		files = append(files, filepath.Join(home, ".claude", "settings.json"))
	}
	if plugin := env.Get("CLAUDE_PLUGIN_ROOT"); plugin != "" {
		files = append(files, filepath.Join(plugin, "hooks", "hooks.json"))
	}
	for _, f := range files {
		raw, _ := hookrt.ReadSmall(f)
		if strings.Contains(string(raw), "hook project-brief") || strings.Contains(string(raw), "project-brief-session-start") {
			return true
		}
	}
	return false
}

// sessionFolder is the folder the event names, which is the session's; the
// hook's own may be another. A payload that names none leaves the hook's own.
func sessionFolder(ctx *hookrt.Context) string {
	if dir := ctx.In.Str("cwd"); dir != "" {
		return dir
	}
	dir, _ := os.Getwd()
	return dir
}

// memoryRoot is the memory root to read notes from, "" when there is none there.
// Where a project keeps its plans does not change it. A dev session does not read
// the live one.
func memoryRoot(ctx *hookrt.Context) string {
	root := hookrt.CleanPath(ctx.Env, ctx.MemoryRoot)
	if ctx.MemoryRoot == "" || !hookrt.IsDir(root) || config.LiveVault(root) {
		return ""
	}
	return root
}

func isFile(path string) bool {
	st, err := os.Stat(path)
	return err == nil && st.Mode().IsRegular()
}

var errTooSlow = errors.New("not found in time")

// within is f's answer, or an error once the time is up. f goes on alone then: a
// read of a stalled folder cannot be called back, and the process ends soon.
func within[T any](limit time.Duration, f func(context.Context) (T, error)) (T, error) {
	type answer struct {
		v   T
		err error
	}
	ctx, cancel := context.WithTimeout(context.Background(), limit)
	defer cancel()
	done := make(chan answer, 1)
	go func() {
		defer func() {
			if p := recover(); p != nil {
				done <- answer{err: fmt.Errorf("%v", p)}
			}
		}()
		v, err := f(ctx)
		done <- answer{v, err}
	}()
	select {
	case a := <-done:
		return a.v, a.err
	case <-ctx.Done():
		var none T
		return none, errTooSlow
	}
}
