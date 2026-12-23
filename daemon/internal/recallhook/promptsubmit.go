package recallhook

import (
	"context"
	"errors"
	"fmt"
	"os"
	"slices"
	"strings"
	"time"

	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/index"
	"github.com/alexherrero/agentm/daemon/internal/projectbind"
	"github.com/alexherrero/agentm/daemon/internal/pytext"
)

const (
	promptBudgetMS = 600 // RECALL_BUDGET_MS overrides it
	wordReserveMS  = 200 // the part of that kept for the words when the vector is late
	recallHits     = 5
	promptPrefix   = "[memory-recall-prompt-submit] "
)

// SearchBudget is the search's part of the hook's 600 ms.
const SearchBudget = 500 * time.Millisecond

// Ask is one prompt's search.
type Ask struct {
	Terms    string // the content words, for the lexical arm
	Question string // the whole prompt, for the dense arm
	K        int
	After    string
	Before   string
	Project  string   // the session's project, which its notes rank under
	Exclude  []string // the projects this session may not be served
	Canary   bool     // the nightly canary is asking, on a budget of its own
	VectorMS int      // how long the query vector may take
}

// Found is what a search answered.
type Found struct {
	index.SearchOutcome
	Hybrid    bool   // the dense arm had a vector; false is the words alone
	Documents int    // how many notes the index holds
	Root      string // the folder the hits' paths start from
}

// Search asks the index. It returns ErrNoIndex when there is no index file,
// and never makes one. It records nothing: what was found is not what was sent.
type Search func(context.Context, Ask) (Found, error)

// ErrNoIndex is memory that has not been indexed yet.
var ErrNoIndex = errors.New("memory has no index yet")

const noIndexLine = "Memory has no index yet, so no notes were searched for this prompt. Run `agentmd reindex` to build it.\n"

// PromptSubmitHook sends the notes that match a prompt, for Claude Code's
// UserPromptSubmit and Antigravity's equivalent. The search is handed in,
// because the model that makes the query vector belongs to the command, and gets
// at most `limit`.
func PromptSubmitHook(search Search, limit time.Duration) hookrt.Hook {
	return hookrt.Hook{Name: "prompt-submit", Event: hookrt.UserPromptSubmit, NeedsEngine: true,
		Run: func(ctx *hookrt.Context) hookrt.Result { return promptSubmit(ctx, search, limit) }}
}

// recalled is one hit that will be sent as a pointer.
type recalled struct {
	file     string
	path     string // from the memory root, `../projects/…` for the project space
	slug     string
	external bool // one of the operator's own folders, outside the memory
	hit      index.Result
	key      string            // from the vault root: its name in the hit and date files
	rank     int               // its place among the hits over the floor, from 1
	fm       map[string]string // the note's own header
}

func promptSubmit(ctx *hookrt.Context, search Search, limit time.Duration) (res hookrt.Result) {
	start := time.Now()
	say := func(format string, args ...any) {
		res.Stderr += promptPrefix + fmt.Sprintf(format, args...) + "\n"
	}
	root := pytext.Strip(ctx.MemoryRoot)
	if root == "" {
		return res // no vault: the prompt goes on without memory
	}
	root = hookrt.CleanPath(ctx.Env, root)
	if !hookrt.Exists(root) {
		say("vault path not found: %s (skipping)", root)
		return res
	}
	prompt, ok := ctx.In.Payload["prompt"].(string)
	if !ok {
		say("no prompt on stdin (skipping)")
		return res
	}
	if marker := machineMarker(prompt); marker != "" {
		say("skipped: %s prompt is machine-generated, not an information need — no recall run", marker)
		return res
	}

	// The exclusion rule fails closed: a session that cannot be told apart from
	// one the rule covers goes without recall this turn, and says so.
	vaultRoot := VaultRoots(root)[0]
	cwd := field(ctx, "cwd")
	project := ""
	if cwd != "" {
		project = projectbind.SessionProject(vaultRoot, cwd)
	} else {
		cwd, _ = os.Getwd()
	}
	excluded, err := projectbind.Exclusions(vaultRoot, cwd)
	if err != nil {
		say("recall exclusions could not be read (%s): no recall run", ruleProblem(err))
		return res
	}

	host := limitsOf(ctx.In.Host)
	session := field(ctx, "session_id")
	budgetMS := envInt(ctx.Env, "RECALL_BUDGET_MS", promptBudgetMS)
	deadline := start.Add(time.Duration(budgetMS) * time.Millisecond)
	asking := pytext.Strip(ctx.Env.Get(canaryAskEnv)) != ""
	bound, dated := dateBound(prompt, ctx.Env.Now())
	ask := Ask{Terms: queryTerms(prompt), Question: prompt, K: 2 * recallHits,
		After: bound.after, Before: bound.before, Project: project, Exclude: excluded, Canary: asking}

	found, tookMS, err := searchWithin(search, ask, limit, budgetMS, deadline)
	if errors.Is(err, ErrNoIndex) || (err == nil && found.Documents == 0 && holdsNotes(found.Root, deadline)) {
		res.Stdout = noIndexLine
		if !asking {
			recordDelivery(ctx.Env, host, "prompt-submit", session, pytext.Len(noIndexLine), 0, false, ctx.Env.Now())
			recordRecall(ctx.Env, prompt, found, nil, nil, 0, ErrNoIndex)
		}
		return res
	}

	hits, drops := choose(found, choice{root: root, scope: recallScope(ctx.Env), sent: sentPaths(ctx.Env, session), traces: dated})
	hits, below := aboveFloor(ctx.Env, hits, found)
	if below > 0 {
		drops["below_score_floor"] = below
	}
	var blocks []string
	var kept []recalled
	for i, h := range hits {
		h.rank = i + 1
		if block, ok := hitPointer(ctx.Env, &h, found.mode(), excluded); ok {
			blocks = append(blocks, block)
			kept = append(kept, h)
		}
	}
	tokenBudget := envInt(ctx.Env, "RECALL_TOKEN_BUDGET", defaultTokenBudget)
	blocks, kept, omitted := fitTokens(blocks, kept, tokenBudget)

	var text string
	chars := 0
	if len(blocks) > 0 || omitted > 0 {
		text = clamp(recallText(root, found.mode(), blocks, omitted, tokenBudget), host.recall-1, host.cutNote()) // and the newline
		res.Stdout = text + "\n"
		chars = pytext.Len(text) + 1
	}
	// What the session now has: only the notes whose pointer survived the cut.
	kept = slices.DeleteFunc(kept, func(h recalled) bool { return !strings.Contains(text, "`"+h.path+"`") })
	// The canary's ask is a measurement and leaves no record.
	if !asking {
		paths := make([]string, len(kept))
		for i, h := range kept {
			paths[i] = h.path
		}
		rememberSent(ctx.Env, session, paths, ctx.Env.Now())
		recordDelivery(ctx.Env, host, "prompt-submit", session, chars, len(kept), wasCut(text, host.cutNote()), ctx.Env.Now())
		recordRecall(ctx.Env, prompt, found, kept, drops, tookMS, err)
		touchNotes(ctx.Env, root, kept, deadline)
	}

	slugs := make([]string, len(kept))
	for i, h := range kept {
		slugs[i] = h.slug
	}
	names := "(none)"
	if len(slugs) > 0 {
		names = strings.Join(slugs, ", ")
	}
	// Readers parse this line (scripts/health/recall_traffic.py and canary.py):
	// "Loaded N relevant entries: …", then "(engine: …".
	line := fmt.Sprintf("Loaded %d relevant entries: %s", len(kept), names)
	if err != nil {
		line += fmt.Sprintf(" (engine: none — search declined: %v)", err)
		if !errors.Is(err, errNoWords) {
			line += " (NOTHING WAS SEARCHED — this is not an empty vault)"
		}
	} else {
		line += fmt.Sprintf(" (engine: daemon, %.0fms, mode=%s, scope=%s, terms: '%s')",
			tookMS, found.mode(), recallScope(ctx.Env), ask.Terms)
		if dated {
			line += fmt.Sprintf(" (temporal: after=%s before=%s)", orDash(bound.after), orDash(bound.before))
		}
		if found.Note != "" {
			line += " [" + found.Note + "]"
		}
	}
	if named := namedExclusions(vaultRoot, cwd, excluded); len(named) > 0 {
		line += fmt.Sprintf(" (recall_excludes: %s)", strings.Join(named, ", "))
	}
	if budgetMS <= 0 || !time.Now().Before(deadline) {
		line += fmt.Sprintf(" (WARNING: %dms time budget exceeded)", budgetMS)
	}
	if omitted > 0 {
		line += fmt.Sprintf(" (token budget: %d entries omitted; budget=%s)", omitted, pytext.Comma(tokenBudget))
	}
	if below > 0 {
		line += fmt.Sprintf(" (%d below the score floor)", below)
	}
	say("%s", line)
	return res
}

func orDash(s string) string {
	if s == "" {
		return "—"
	}
	return s
}

func (f Found) mode() string {
	if f.Hybrid {
		return "hybrid"
	}
	return "lexical"
}

var (
	errNoWords   = errors.New("prompt carried no content words to search for")
	errTimeSpent = errors.New("the time budget was spent before the search began")
	errLate      = errors.New("the search did not answer within")
)

// searchWithin runs the search and stops waiting for it when its time is up:
// its limit, or all of a longer budget when the canary brings one. A search still running when the hook answers ends with the process.
func searchWithin(search Search, ask Ask, limit time.Duration, budgetMS int, deadline time.Time) (Found, float64, error) {
	if ask.Terms == "" {
		return Found{}, 0, errNoWords
	}
	allowed := int(time.Until(deadline).Milliseconds())
	if allowed <= 0 {
		return Found{}, 0, errTimeSpent
	}
	if patient := ask.Canary && budgetMS > promptBudgetMS; !patient {
		allowed = min(allowed, int(limit.Milliseconds()))
	}
	ask.VectorMS = max(1, allowed-wordReserveMS)

	type answer struct {
		found Found
		err   error
	}
	ctx, cancel := context.WithTimeout(context.Background(), time.Duration(allowed)*time.Millisecond)
	defer cancel()
	done := make(chan answer, 1)
	began := time.Now()
	go func() {
		defer func() {
			if p := recover(); p != nil {
				done <- answer{err: fmt.Errorf("the search failed: %v", p)}
			}
		}()
		found, err := search(ctx, ask)
		done <- answer{found, err}
	}()
	select {
	case a := <-done:
		if a.err != nil {
			return Found{}, 0, a.err // half an answer is not sent
		}
		return a.found, float64(time.Since(began).Microseconds()) / 1000, nil
	case <-ctx.Done():
		return Found{}, 0, fmt.Errorf("%w %dms", errLate, allowed)
	}
}

// ruleProblem is an exclusion error as the hooks' own sentences quote it.
func ruleProblem(err error) string {
	var rule *projectbind.RuleError
	if errors.As(err, &rule) {
		return rule.Where + ": " + rule.Problem
	}
	return err.Error()
}

// namedExclusions is the excluded projects the closing line may name. One a
// folder rule walls is left out: naming it would tell a session outside the
// folder what the rule keeps from it.
func namedExclusions(vaultRoot, cwd string, excluded []string) []string {
	if len(excluded) == 0 {
		return nil
	}
	walled := map[string]bool{}
	for _, s := range projectbind.FolderWalled(vaultRoot, cwd) {
		walled[s] = true
	}
	var out []string
	for _, s := range excluded {
		if !walled[s] {
			out = append(out, s)
		}
	}
	return out
}
