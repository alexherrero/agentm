package planhook

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"time"
	"unicode/utf8"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/planstate"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
	"github.com/alexherrero/agentm/daemon/internal/vaultlock"
)

// The host stops the marker's hook after ten seconds, and the wait for the
// vault's lock is the longest part of it.
const (
	MarkerBudget = 8 * time.Second
	gitWait      = 2 * time.Second
	lockWait     = 5 * time.Second
)

// MarkerHook writes a dated marker in the active plan's progress log when a
// conversation is compacted, so that what stands above it reads as written before
// the context was lost. A session with no plan, or a plan with no log yet, is left
// alone. Nothing here stops a compaction.
func MarkerHook(budget time.Duration) hookrt.Hook {
	return hookrt.Hook{
		Name: "compaction-marker", Event: hookrt.PreCompact, NeedsEngine: true,
		Run: func(ctx *hookrt.Context) (res hookrt.Result) {
			// Out of time, either nothing is written or the write is waited for:
			// the process ends, and lets go of the vault's lock, right after.
			var taken atomic.Bool
			first := func() bool { return taken.CompareAndSwap(false, true) }
			marked := make(chan error, 1)
			_, err := within(budget, func(c context.Context) (struct{}, error) {
				err := mark(c, ctx, first)
				marked <- err
				return struct{}{}, err
			})
			if errors.Is(err, errTooSlow) {
				if err = errNotInTime; !first() {
					err = <-marked
				}
			}
			if err != nil {
				res.Stderr = fmt.Sprintf("[compaction-marker] %v\n", err)
			}
			return res
		},
	}
}

var errNotInTime = errors.New("the marker was not written in time")

// mark writes the marker if mayWrite still says so when it comes to it.
func mark(c context.Context, ctx *hookrt.Context, mayWrite func() bool) error {
	folder := sessionFolder(ctx)
	if !hookrt.IsDir(folder) {
		return nil
	}
	quick, cancel := context.WithTimeout(c, gitWait)
	defer cancel()
	project, err := planstate.Find(quick, ctx.Env, folder)
	if err != nil {
		return nil
	}
	plan, err := project.Active()
	if err != nil {
		return nil
	}
	if err := appendTo(ctx.Env, project.Root, plan.Progress, marker(quick, ctx, folder), mayWrite); err != nil {
		return fmt.Errorf("the marker was not written to %s: %w", plan.Progress, err)
	}
	return nil
}

func marker(c context.Context, ctx *hookrt.Context, folder string) string {
	oneLine := func(field string) string {
		return pytext.Strip(strings.NewReplacer("\t", " ", "\n", " ", "\r", " ").Replace(ctx.In.Str(field)))
	}
	trigger := oneLine("trigger")
	if trigger == "" {
		trigger = "unknown"
	}
	// git says HEAD for a commit that is on no branch.
	branch := planstate.Git(c, folder, "rev-parse", "--abbrev-ref", "HEAD")
	if branch == "" || branch == "HEAD" {
		branch = "unknown"
	}
	text := "\n## compaction event — " + ctx.Env.Now().UTC().Format("2006-01-02T15:04:05Z") + "\n" +
		"- trigger: " + trigger + "\n" +
		"- branch: " + branch + "\n"
	if said := oneLine("custom_instructions"); said != "" {
		text += "- /compact instructions: " + said + "\n"
	}
	return text + "- The session was compacted at this point. Entries above this marker\n" +
		"  were written before the context was lost; the compaction summary\n" +
		"  alone does not carry the per-file specifics /work needs.\n"
}

// appendTo adds text to a progress log that has something in it. A log in the
// vault is read and written under the lock its other writers hold, by the root
// Python takes it for; root is "" for a repository's own log, which has none.
func appendTo(env hookrt.Env, root, log, text string, mayWrite func() bool) error {
	if root != "" {
		dir, err := vaultlock.Dir(env.Get("XDG_CACHE_HOME"), env.Home(), root)
		if err != nil {
			return err
		}
		lock, err := vaultlock.Acquire(dir, vaultlock.VaultStale, lockWait)
		if err != nil {
			return err
		}
		defer lock.Release()
	}
	// Replacing a link would leave a copy of the file it names in the repository,
	// and writing through it would change a file that is no log.
	if st, err := os.Lstat(log); err == nil && st.Mode()&os.ModeSymlink != 0 {
		return errors.New("it is a link")
	}
	raw, err := hookrt.ReadSmall(log)
	switch {
	case os.IsNotExist(err):
		return nil
	case err != nil:
		return err
	case !utf8.Valid(raw):
		return pytext.ErrNotUTF8
	case pytext.Strip(string(raw)) == "":
		return nil
	case !mayWrite():
		return errNotInTime
	}
	return hookrt.ReplaceFile(log, string(raw)+text)
}

// ReanchorHook tells a session that resumes from a compaction that its
// conversation is gone and which log holds the marker. It says nothing where
// there is no plan with a log.
func ReanchorHook(budget time.Duration) hookrt.Hook {
	return hookrt.Hook{
		Name: "compaction-reanchor", Event: hookrt.SessionStart, NeedsEngine: true,
		Run: func(ctx *hookrt.Context) (res hookrt.Result) {
			folder := sessionFolder(ctx)
			if !hookrt.IsDir(folder) {
				return res
			}
			log, err := within(budget, func(c context.Context) (string, error) {
				project, err := planstate.Find(c, ctx.Env, folder)
				if err != nil {
					return "", err
				}
				files, err := project.Active()
				if err != nil || !isFile(files.Plan) || !isFile(files.Progress) {
					return "", err
				}
				return files.Progress, nil
			})
			if err == nil && log != "" {
				res.Stdout = fmt.Sprintf(reanchorText, filepath.Base(log))
			}
			return res
		},
	}
}

const reanchorText = `[agentm] This session resumed from a **compaction** — the previous conversation
was discarded, not paused.

Read the durable state before continuing. The compaction summary preserves
themes and loses specifics: which files were mid-edit, which assertion was
failing, which decision was already settled and should not be reopened.

Look for the most recent ` + "`## compaction event`" + ` marker in %s —
everything above it was written by the session whose context is now gone.

(The session-start context block printed alongside this one names where the
plan and progress log actually live.)
`
