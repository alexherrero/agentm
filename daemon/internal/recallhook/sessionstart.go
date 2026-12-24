// Package recallhook is what memory puts into a session by itself: `agentmd
// hook session-start`, the standing rules every session starts from, and
// `agentmd hook prompt-submit`, the notes that match a prompt. They were
// recall.py's two hook commands and orchestration_briefing.py, behind bash and
// PowerShell wrappers (task 214).
package recallhook

import (
	"fmt"
	"os"
	"slices"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/alwaysload"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/projectbind"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

// SessionStartHook is registered for Claude Code's and Antigravity's
// SessionStart.
var SessionStartHook = hookrt.Hook{
	Name: "session-start", Event: hookrt.SessionStart, NeedsEngine: true, Run: SessionStart,
}

const (
	sessionStartBudgetMS = 500    // RECALL_BUDGET_MS overrides it
	defaultTokenBudget   = 20_000 // RECALL_TOKEN_BUDGET overrides it; 0 is none
	logPrefix            = "[memory-recall-session-start] "
)

// SessionStart prints the always-load tier and, for Claude Code, the pending
// briefing after it. It never fails a session: whatever goes wrong is a line
// on stderr and exit 0.
func SessionStart(ctx *hookrt.Context) hookrt.Result {
	root := pytext.Strip(ctx.MemoryRoot)
	if root != "" {
		root = hookrt.CleanPath(ctx.Env, root)
	}
	res := sendAlwaysLoad(ctx, root)
	// The briefing is Claude Code's only: it records that it was shown, and a
	// run nobody reads would use up the operator's one showing.
	if root != "" && ctx.In.Host == hookrt.Claude {
		if block := briefing(ctx.Env, root, ctx.Env.Now()); block != "" {
			res.Stdout += "\n" + block
		}
	}
	return res
}

func sendAlwaysLoad(ctx *hookrt.Context, root string) (res hookrt.Result) {
	start := time.Now()
	say := func(format string, args ...any) {
		res.Stderr += logPrefix + fmt.Sprintf(format, args...) + "\n"
	}
	host := limitsOf(ctx.In.Host)
	session := field(ctx, "session_id")
	switch field(ctx, "source") {
	case "startup", "clear", "compact": // a resume keeps the conversation
		forgetSent(ctx.Env, session)
	}
	if root == "" {
		return res // no vault: the session goes on without memory
	}
	if !hookrt.Exists(root) {
		say("vault path not found: %s (skipping)", root)
		return res
	}
	files := AlwaysLoadFiles(root)
	if len(files) == 0 {
		say("Loaded 0 always-load entries (no standards/ files and no legacy _always-load/ entries)")
		recordDelivery(ctx.Env, host, "session-start", session, 0, 0, false, ctx.Env.Now())
		return res
	}

	// The projects whose notes this session may not be served. When the rule
	// cannot be read, every note that carries a project is one it might name.
	cwd := field(ctx, "cwd")
	if cwd == "" {
		cwd, _ = os.Getwd()
	}
	excluded, ruleErr := projectbind.Exclusions(VaultRoots(root)[0], cwd)
	if ruleErr != nil {
		say("recall exclusions could not be read (%s): entries that carry a project are withheld", ruleProblem(ruleErr))
	}

	budgetMS := envInt(ctx.Env, "RECALL_BUDGET_MS", sessionStartBudgetMS)
	overrun := budgetMS <= 0
	if overrun {
		files = nil
	}
	var entries []entry
	for _, path := range files {
		if time.Since(start) >= time.Duration(budgetMS)*time.Millisecond {
			overrun = true
			break
		}
		name := path[strings.LastIndexByte(path, os.PathSeparator)+1:]
		text, err := pytext.ReadText(path)
		if err != nil {
			say("warning: unreadable entry %s: %v", name, err)
			continue
		}
		fm, body := alwaysload.ParseFrontmatter(text)
		if unserved(fm, ctx.Env.Get(canaryAskEnv)) ||
			projectbind.NoteExcluded(path, fm["project"], excluded) ||
			(ruleErr != nil && unquoteLower(fm["project"]) != "") {
			continue
		}
		entries = append(entries, entry{slug: stem(name), path: path, fm: fm, body: alwaysload.StripMachineBlocks(body)})
	}
	// Priority comes before the token budget, so a long note that sorts early
	// cannot crowd out a short one that matters more.
	slices.SortStableFunc(entries, func(a, b entry) int {
		if d := priorityRank(a.fm) - priorityRank(b.fm); d != 0 {
			return d
		}
		return strings.Compare(a.slug, b.slug)
	})

	tokenBudget := envInt(ctx.Env, "RECALL_TOKEN_BUDGET", defaultTokenBudget)
	var text string
	var sent []string
	chars := 0
	if len(entries) > 0 {
		text, sent = buildAlwaysLoad(entries, host, tokenBudget)
		res.Stdout = text + "\n"
		chars = pytext.Len(text) + 1
	}
	recordDelivery(ctx.Env, host, "session-start", session, chars, len(sent), wasCut(text, host.cutNote()), ctx.Env.Now())

	names := "(none)"
	if len(sent) > 0 {
		names = strings.Join(sent, ", ")
	}
	line := fmt.Sprintf("Loaded %d MemoryVault always-load entries (%s bytes injected): %s",
		len(sent), pytext.Comma(len(text)), names)
	if overrun {
		line += fmt.Sprintf(" (WARNING: %dms time budget exceeded; partial results — %d entries skipped)",
			budgetMS, len(files)-len(sent))
	}
	if omitted := len(entries) - len(sent); omitted > 0 {
		line += fmt.Sprintf(" (token budget: %d entries omitted; budget=%s)", omitted, pytext.Comma(tokenBudget))
	}
	say("%s", line)
	return res
}

// field is a payload's text, "" when it is missing or blank.
func field(ctx *hookrt.Context, key string) string {
	if v := ctx.In.Str(key); pytext.Strip(v) != "" {
		return v
	}
	return ""
}

// envInt is a whole number from the environment, or the default when it is
// unset or is not one.
func envInt(env hookrt.Env, key string, def int) int {
	if n, ok := pytext.Int(env.Get(key)); ok {
		return n
	}
	return def
}
