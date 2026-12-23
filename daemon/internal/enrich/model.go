// Package enrich turns a raw capture into a memory.
//
// Capture writes the file and returns; enrichment runs afterwards, out of band,
// and does the work that needs judgment — distilling the body into real prose,
// correcting the title and slug while nothing links to them, assigning type and
// altitude, filling tags and aliases. The model is never on the critical path: a
// failure here leaves the note `unfiled` and the nightly pass picks it up.
//
// This file is only the call. The gates around it are the rest of the package,
// and there are eleven of them for a reason — the model's writing becomes the
// corpus, so every field it touches is checked by something that is not a model.
package enrich

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

// Caller runs one model call.
//
// It shells out to `claude -p` rather than speaking to an API, because that is
// what this machine has credentials for: `--bare` would close the last hole in
// the isolation below, but it skips the keychain read and demands an
// `ANTHROPIC_API_KEY` that does not exist in this environment.
type Caller struct {
	// Bin is the executable. Overridable so a test can point at a stub without
	// a real model, and so a machine with a non-standard install still works.
	Bin string
	// Model is the model name passed through to `claude -p`. A name, not a
	// tier: tier qualification is earned by sampled audit against the strong
	// tier, and that machinery is not this pass's job.
	Model string
	// Timeout bounds a single call.
	Timeout time.Duration
	// MaxTurns caps the conversation.
	//
	// Still 4, with no tool offered at all (see noTools). The Python pass this
	// is ported from found that a batch whose honest answer is "skip all of
	// these" reliably needs a second turn — capping at one turned 132 of those
	// into hard errors instead of into skips. Whether turning the tools off
	// removes that second turn is a measurement this code cannot make without a
	// real call, and the cap is a ceiling, not a spend: a call that finishes in
	// one turn pays for one. It is a candidate to lower once a week of
	// post-release runs shows no call using more than one.
	MaxTurns int
	// SystemPrompt is prepended to every call.
	SystemPrompt string
	// Tier is the budget line this caller's calls spend from — `strong` or
	// `cheap`, as the tier table routed them. Empty reads as strong: the tier
	// doctrine routes every unaudited job strong, and an unlabelled call must
	// not escape the stricter line.
	Tier string
	// Label names the call in the per-call line, so a reader can tell the
	// note's call from its judge's.
	Label string
	// Job is the tier-table job this call belongs to — `classify-unfiled`,
	// `summarize`, `crystallize`. The tier table already names the night's
	// work; carrying that name down to the meter is what lets the morning
	// note's spend section give each job a line rather than reporting one
	// total for everything a night called.
	Job string
	// Meter, when set, is told what every call spent.
	Meter *Meter
	// Spend, when set, is the dreaming budget (gate.go): asked before every
	// call, told what it cost after. A refused call is not made and returns a
	// *DeferredError. Copied by With, so the judge and every route a night
	// takes spend from the same budget.
	Spend SpendGate
	// SpendErr, when set, hears about a booking that failed after the call ran.
	SpendErr func(error)
}

// Route is where one call runs: the model the tier table chose and the tier
// whose line it spends.
type Route struct {
	Model string `json:"model"`
	Tier  string `json:"tier"`
	// Job is the tier-table job the route was decided for, and Why is the
	// table's reason. Both are for the per-call line; neither changes the call.
	Job string `json:"job,omitempty"`
	Why string `json:"why,omitempty"`
}

// With returns a copy of the caller routed to one model and tier. The copy
// shares the meter, so every route a night takes adds up in one place.
func (c *Caller) With(r Route, label string) *Caller {
	cp := *c
	if r.Model != "" {
		cp.Model = r.Model
	}
	if r.Tier != "" {
		cp.Tier = r.Tier
	}
	if label != "" {
		cp.Label = label
	}
	if r.Job != "" {
		cp.Job = r.Job
	}
	return &cp
}

// DefaultCaller is the shipped configuration.
func DefaultCaller(model string) *Caller {
	if model == "" {
		model = DefaultStrongModel
	}
	return &Caller{
		Bin:          "claude",
		Model:        model,
		Timeout:      120 * time.Second,
		MaxTurns:     4,
		SystemPrompt: defaultSystemPrompt,
		Tier:         TierStrong,
	}
}

// DefaultStrongModel is the strong tier when the kernel config names none: Opus
// through `claude -p`, as session 3 ruled for the deep pass (agentm-vault
// § Dreaming, Q4). It sets `importance_proposed` and `related`, the two fields
// the operator reads and the daemon ranks by.
const DefaultStrongModel = "opus"

const defaultSystemPrompt = "You enrich cards in a personal memory vault: you fill in their fields and may add prose, " +
	"and you never rewrite the card's own text. " +
	"You reply with JSON and nothing else — no preamble, no code fence, no commentary."

// noTools is the value of `--tools` that offers the call no built-in tool at
// all. Enrichment reads one note, which is handed to it in the prompt, and
// returns one object; it has no business opening anything.
//
// It is also a spend. Every tool offered is a definition in the prompt, and the
// prompt is what the night is billed for: output was about 2.5% of the 30-day
// cost, the rest a prefix that the model never used (vault task 218, finding
// U3). Offering nothing shortens that prefix and, because it no longer varies
// with what the CLI would have offered, keeps it the same from one call to the
// next.
const noTools = ""

// disallowedTools is the same wall, named tool by tool, kept beside noTools on
// purpose. `--tools ""` is the whole measure when the CLI honours it; this list
// is what still holds if a later CLI reads an empty value as "the default set".
// It costs nothing: a denial is a filter, not a definition in the prompt.
var disallowedTools = []string{
	"Bash", "Read", "Write", "Edit", "Glob", "Grep",
	"WebFetch", "WebSearch", "Task", "ToolSearch",
}

// hookIsolation is the flag that keeps this call out of the vault it is writing
// to.
//
// Without it, this project's own recall hooks fire inside the subprocess: the
// model's session queries the daemon that spawned it, and the vault ends up in
// the prompt that is rewriting the vault. That is a correctness problem before
// it is a performance one, and it produces plausible output rather than an
// error, which is why `command` asserts on it and a test asserts on `command`.
const hookIsolation = `{"disableAllHooks":true}`

// mcpIsolation is the third measure, and the one with a price on it.
//
// Claude Code loads every MCP server the operator has configured into each
// call, and their tool definitions are part of the prompt. An enrichment call
// has no business holding a door to the operator's mail, calendar or issue
// tracker, for the same reason it holds no hooks: this pass reads one note and
// writes one note.
//
// It is also most of what the night spends. Measured on this machine on
// 2026-09-11, one trivial call carried 113,509 tokens of baseline context with
// the servers loaded and 30,783 without — and the night's token line counts
// every token a call processed, so the servers were four fifths of the budget
// before the first note was read.
const mcpIsolation = `{"mcpServers":{}}`

// effort is how hard the model thinks, stated on every call. It is what the
// night already ran at; unstated, it is the CLI's own default, which can change
// with a release (vault task 237, decision D-O3).
const effort = "medium"

// settingIsolation keeps the operator's own Claude Code setup out of the call:
// the setting sources it names are the only ones loaded, and the user's is not
// among them.
//
// The neutral working directory keeps out the instruction files of a project.
// It does nothing for the operator's global `~/.claude/CLAUDE.md`, which the CLI
// loads from the user's settings home whatever the directory. Until 2026-12-20
// every enrichment and judge call carried it — about 12K characters of the
// operator's standing instructions to coding sessions, in front of a prompt that
// is supposed to see only the card — and nothing showed it: the answers looked
// like any other. Measured through a logging proxy, one trivial call sent
// 15,090 bytes with the user's settings loaded and 2,705 without, and the
// difference was that file. The user's other settings (plugins, permissions,
// a default model) have no business in this call either.
//
// The project and local sources stay named rather than the list left empty: in
// the neutral directory there is nothing for them to load (neutralCwd removes
// any `.claude` it finds), and naming them keeps the flag's meaning plain —
// everything but the user's.
//
// What this does not remove: the CLI also attaches the signed-in account's
// email address as a context block, and no flag or setting turns that off short
// of `--bare`, which refuses the subscription login this call is billed through.
const settingIsolation = "project,local"

// transcriptIsolation keeps the call from leaving a copy of the note behind.
//
// The other measures keep things out of the call; this one is about what the
// call leaves. Claude Code saves every session as a transcript under
// `~/.claude/projects/`, a `-p` call included, and the transcript holds the
// whole prompt — the note being enriched, in plain text. Every call was one more
// copy of vault content outside the vault, where nothing that purges a note from
// the vault can reach it: 2,572 of them by 2026-09-20, a directory each, because
// each call gets its own working directory.
//
// Nothing reads them. Hooks are off inside the call, so no Stop hook captures
// its cost, and the night meters its spend from the envelope (usage.go). The
// flag is honoured only beside `-p`, which is why the test that pins it pins
// `-p` too. `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1` in the child's environment would
// do the same; a flag is visible in the command, where the tests look.
const transcriptIsolation = "--no-session-persistence"

// command builds the invocation.
//
// Split out from Call so a test can inspect what would run. Every measure below
// fails silently — a contaminated generation looks exactly like a clean one, and
// a call that leaves its transcript behind answers exactly like one that does
// not — so they are asserted on the command rather than inferred from a result.
func (c *Caller) command(ctx context.Context, prompt, cwd string) *exec.Cmd {
	// The envelope carries the call's usage beside its text; see usage.go.
	return c.build(ctx, cwd, []string{"-p", prompt}, "--output-format", "json")
}

// sharedCommand builds the invocation for a prompt with a shared head
// (CallShared). The prompt goes in on stdin as one user message of two text
// blocks rather than as an argument, because a block is the only place a cache
// point can be set; the CLI accepts that message only as stream-json, and
// answers stream-json only beside it. -p stays, without an argument, so the
// transcript flag keeps the place it is honoured in.
func (c *Caller) sharedCommand(ctx context.Context, shared, rest, cwd string) (*exec.Cmd, error) {
	msg, err := sharedMessage(shared, rest)
	if err != nil {
		return nil, err
	}
	cmd := c.build(ctx, cwd, []string{"-p"},
		"--input-format", "stream-json",
		"--output-format", "stream-json", "--verbose")
	cmd.Stdin = strings.NewReader(string(msg) + "\n")
	return cmd, nil
}

// sharedPrefixTTL is how long the cache point after the shared head lives.
//
// It is not a choice of ours so much as the only value the request accepts:
// the CLI marks its own cache points with a one-hour lifetime, and the API
// refuses a request in which a one-hour point comes after a shorter one. Ours
// sits before the CLI's last point (the environment block it appends after the
// message), so it has to be at least as long. A night's calls arrive seconds
// apart, so the hour costs nothing it would not have cost at five minutes:
// the CLI already wrote every token at the one-hour price.
const sharedPrefixTTL = "1h"

// sharedMessage is the stream-json line that carries a split prompt: one user
// message whose first block is the shared head, marked as a cache point, and
// whose second is the rest. The two blocks hold shared and rest exactly, so the
// model reads the same text the one-string call sends.
func sharedMessage(shared, rest string) ([]byte, error) {
	type cacheControl struct {
		Type string `json:"type"`
		TTL  string `json:"ttl"`
	}
	type block struct {
		Type         string        `json:"type"`
		Text         string        `json:"text"`
		CacheControl *cacheControl `json:"cache_control,omitempty"`
	}
	type message struct {
		Role    string  `json:"role"`
		Content []block `json:"content"`
	}
	return json.Marshal(struct {
		Type    string  `json:"type"`
		Message message `json:"message"`
	}{"user", message{"user", []block{
		{Type: "text", Text: shared, CacheControl: &cacheControl{"ephemeral", sharedPrefixTTL}},
		{Type: "text", Text: rest},
	}}})
}

// build is the invocation both shapes share: everything but how the prompt
// goes in and how the answer comes out.
func (c *Caller) build(ctx context.Context, cwd string, input []string, output ...string) *exec.Cmd {
	args := append([]string{}, input...)
	args = append(args,
		// Load-bearing, and honoured only beside -p. See transcriptIsolation.
		transcriptIsolation,
		"--model", c.Model,
		// Load-bearing. See hookIsolation.
		"--settings", hookIsolation,
		// Load-bearing. See settingIsolation.
		"--setting-sources", settingIsolation,
		"--effort", effort,
		// Load-bearing, and the cheapest tokens in the night. See mcpIsolation.
		"--strict-mcp-config", "--mcp-config", mcpIsolation,
		"--system-prompt", c.SystemPrompt,
		// Load-bearing for cost and for the wall. See noTools.
		"--tools", noTools,
		"--disallowed-tools", strings.Join(disallowedTools, ","),
		"--max-turns", fmt.Sprint(c.MaxTurns),
	)
	args = append(args, output...)
	cmd := exec.CommandContext(ctx, c.Bin, args...)
	// Killing the process is not enough to unblock the read.
	//
	// `claude` spawns children, and a child inherits the write end of the pipe
	// Go creates for stdout. When the context fires, CommandContext kills
	// `claude` — but Wait still blocks until every holder of that pipe closes it,
	// so a hung grandchild holds this call for its own lifetime rather than for
	// the timeout. Measured at 5.1s against a 200ms deadline before WaitDelay was
	// set. The grace period gives a well-behaved process time to flush, then
	// forces the pipes shut.
	cmd.WaitDelay = 2 * time.Second
	// The third load-bearing measure. Claude Code auto-loads any CLAUDE.md or
	// AGENTS.md it finds above its working directory, so inheriting the daemon's
	// cwd would feed this repository's own instructions into a generation that is
	// supposed to be blind to them. The Python pass this is ported from ran two
	// alias pilots before someone noticed, and both were very likely contaminated
	// that way. A temporary directory has no such file above it. It is also the
	// same directory for every call (neutralCwd), because the working directory
	// is part of the prompt's prefix and a different one per call made every
	// prefix new.
	cmd.Dir = cwd
	return cmd
}

// neutralCwd is the one working directory every call runs in, created on first
// use.
//
// It used to be a fresh directory per call, on the reasoning that a long-lived
// directory is somewhere another process can drop a file. The price was that
// the working directory is part of what the CLI puts in front of the model, so
// no two calls shared a prefix and the cache could share nothing: 21,586 tokens
// written to it per call, against 20,799 read, over 1,874 calls in 30 days. One
// directory makes the prefix the same.
//
// The guarantee is unchanged — no CLAUDE.md or AGENTS.md above it — and the
// risk the fresh directory guarded against is closed two ways. Nothing in a call
// writes here: no tool is offered, and no transcript is saved. And every call
// removes the instruction files Claude Code would pick up before it runs,
// so a file that did appear is gone by the next call. The directory is private
// to the user (its mode is tightened to 0700, or the call refuses it) and is not a symlink. Calls run concurrently and share it; it is
// only ever read.
func neutralCwd() (string, error) {
	name := "agentm-neutral-cwd"
	// A shared temp directory (Linux's /tmp) holds one per user; macOS's is
	// already the user's own.
	if uid := os.Getuid(); uid >= 0 {
		name = fmt.Sprintf("%s-%d", name, uid)
	}
	dir := filepath.Join(os.TempDir(), name)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return "", err
	}
	// Lstat, not Stat: a symlink planted at this name would point the call
	// somewhere with files above it.
	fi, err := os.Lstat(dir)
	if err != nil {
		return "", err
	}
	if !fi.IsDir() {
		return "", fmt.Errorf("%s is not a directory", dir)
	}
	// MkdirAll accepts a directory that already exists, whoever made it and
	// whatever its mode. On a shared /tmp another user could have made this
	// name first and kept the right to write in it. Only the owner can
	// chmod, so tightening the mode both repairs ours and refuses theirs.
	if os.Getuid() >= 0 && fi.Mode().Perm()&0o077 != 0 {
		if err := os.Chmod(dir, 0o700); err != nil {
			return "", fmt.Errorf("%s is open to other users and is not ours to close: %w", dir, err)
		}
	}
	for _, stray := range []string{"CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".claude"} {
		if err := os.RemoveAll(filepath.Join(dir, stray)); err != nil {
			return "", err
		}
	}
	return dir, nil
}

// ErrNoResponse is returned when the model produced nothing usable. It is an
// error rather than an empty result on purpose: a caller that treats "no output"
// as "nothing to change" writes the unenriched note and marks it done.
var ErrNoResponse = errors.New("enrich: model returned no usable response")

// Call runs one enrichment call and returns the raw response text.
func (c *Caller) Call(ctx context.Context, prompt string) (string, error) {
	text, _, err := c.CallUsage(ctx, prompt)
	return text, err
}

// CallUsage is Call that also returns what the call spent, read from its
// envelope. The usage is zero when the call never ran, and carries one call
// with no cost when it ran and answered nothing.
func (c *Caller) CallUsage(ctx context.Context, prompt string) (string, Usage, error) {
	return c.callUsage(ctx, "", prompt)
}

// CallShared is Call for a prompt whose head is the same on every call of a
// night: shared + rest is the prompt, byte for byte.
//
// The difference is what the cache can keep. Sent as one string, the prompt
// sits in one block, and the only cache point the CLI sets on it falls after
// the whole of it, card included, so every call writes its whole prompt to the
// cache and no other call ever reads it back. From 10.16.0, when the tool
// definitions that used to carry a shared prefix left the call, the strong tier
// read nothing from the cache at all, night after night. With the head in a
// block of its own and a cache point after it, the second call onwards reads
// the head instead of writing it: measured on 2026-12-18, two different cards
// read 7,887 tokens each where the one-string call read none.
func (c *Caller) CallShared(ctx context.Context, shared, rest string) (string, error) {
	text, _, err := c.CallSharedUsage(ctx, shared, rest)
	return text, err
}

// CallSharedUsage is CallShared that also returns what the call spent.
//
// If the API refuses the cache point itself — a later CLI that sets more cache
// points of its own, or shorter-lived ones, can make the request invalid — the
// call is made again as one string, which is what it was before the split, and
// the refused attempt is metered as the failed call it was. A cache point is
// worth money, never a night.
func (c *Caller) CallSharedUsage(ctx context.Context, shared, rest string) (string, Usage, error) {
	if shared == "" {
		return c.callUsage(ctx, "", rest)
	}
	text, u, err := c.callUsage(ctx, shared, rest)
	if err != nil && strings.Contains(err.Error(), "cache_control") {
		return c.callUsage(ctx, "", shared+rest)
	}
	return text, u, err
}

// callUsage runs one call. An empty shared sends prompt as one string; a
// non-empty one sends shared and prompt as the two blocks of CallShared.
func (c *Caller) callUsage(ctx context.Context, shared, prompt string) (string, Usage, error) {
	cwd, err := neutralCwd()
	if err != nil {
		return "", Usage{}, fmt.Errorf("enrich: neutral working directory: %w", err)
	}

	// The dreaming budget first: a refused call is never started.
	hold, gated, err := c.ask(ctx)
	if err != nil {
		return "", Usage{}, err
	}

	ctx, cancel := context.WithTimeout(ctx, c.Timeout)
	defer cancel()

	var cmd *exec.Cmd
	if shared == "" {
		cmd = c.command(ctx, prompt, cwd)
	} else {
		if cmd, err = c.sharedCommand(ctx, shared, prompt, cwd); err != nil {
			if gated {
				c.release(ctx, hold)
			}
			return "", Usage{}, fmt.Errorf("enrich: building the message: %w", err)
		}
	}
	var stdout, stderr strings.Builder
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr

	runErr := cmd.Run()
	if gated && cmd.ProcessState == nil {
		// The process never started (no binary, a cancelled context): nothing
		// was spent, so the hold goes back rather than counting in full.
		c.release(ctx, hold)
		gated = false
	}
	if runErr != nil && ctx.Err() != nil {
		if gated {
			c.settle(ctx, hold, Usage{Calls: 1}, false)
		}
		c.record(Usage{Calls: 1}, "", runErr)
		return "", Usage{Calls: 1}, fmt.Errorf("enrich: call timed out after %s: %w", c.Timeout, ctx.Err())
	}

	// The envelope is read even on a non-zero exit: an authentication failure
	// or a usage limit comes back as an envelope with `is_error` set, and its
	// `result` is the only place the reason is written.
	// A stream-json answer is a line per event; the envelope is its last
	// `result` line, with the same fields the json answer carries.
	answer := stdout.String()
	if shared != "" {
		answer = resultLine(answer)
	}
	text, usage, perr := parseEnvelope(answer)
	answered := answeredBy(answer)
	if gated {
		// An envelope with usage in it is an answered call, whatever its exit:
		// the ledger books its cost. Without one the hold counts in full.
		c.settle(ctx, hold, usage, usage.Calls > 0)
	}
	if runErr != nil {
		// A non-zero exit with an empty stderr is common enough here — usage
		// limits come back that way — that reporting only stderr produced 132
		// journal lines reading "failed: " and nothing else in the Python pass.
		detail := envelopeReason(answer)
		if detail == "" {
			detail = strings.TrimSpace(stderr.String())
		}
		if detail == "" {
			detail = strings.TrimSpace(stdout.String())
		}
		if detail == "" {
			detail = "(no output)"
		}
		usage.Calls = 1
		err := fmt.Errorf("enrich: %s exited %w: %s", c.Bin, runErr, truncate(detail, 400))
		c.record(usage, answered, err)
		return "", usage, err
	}
	if perr != nil {
		usage.Calls = 1
		c.record(usage, answered, perr)
		return "", usage, perr
	}
	if answered == "" {
		answered = UnknownModel
	}
	c.record(usage, answered, nil)

	out := strings.TrimSpace(text)
	if out == "" {
		return "", usage, ErrNoResponse
	}
	return out, usage, nil
}

// record tells the meter what one call spent and which model answered it.
func (c *Caller) record(u Usage, answered string, err error) {
	if c.Meter == nil {
		return
	}
	tier := c.Tier
	if tier == "" {
		tier = TierStrong
	}
	c.Meter.Record(CallRecord{Label: c.Label, Job: c.Job, Model: c.Model,
		Answered: answered, Tier: tier, Usage: u, Err: err})
}

// envelopeReason is the `result` text of an error envelope, when there is one.
func envelopeReason(stdout string) string {
	var e envelope
	if json.Unmarshal([]byte(strings.TrimSpace(stdout)), &e) != nil || e.Result == nil {
		return ""
	}
	return strings.TrimSpace(*e.Result)
}

// resultLine is the last `result` event of a stream-json answer, or the whole
// answer when it has none, so that parseEnvelope refuses it with the output in
// the message rather than this reading it as an empty call.
func resultLine(stdout string) string {
	lines := strings.Split(strings.TrimSpace(stdout), "\n")
	for i := len(lines) - 1; i >= 0; i-- {
		var e struct {
			Type string `json:"type"`
		}
		if json.Unmarshal([]byte(lines[i]), &e) == nil && e.Type == "result" {
			return lines[i]
		}
	}
	return stdout
}

// CallJSON runs one call and unmarshals the response into v.
//
// The model is asked for JSON and nothing else, and mostly obliges; when it
// wraps the object in a fence or a sentence, the outermost balanced object is
// extracted rather than the call being failed. What is *not* tolerated is a
// partial parse: a response that yields an object missing the fields the caller
// needs is the caller's problem to reject, and this returns the error rather
// than a half-filled struct.
func (c *Caller) CallJSON(ctx context.Context, prompt string, v any) error {
	raw, err := c.Call(ctx, prompt)
	if err != nil {
		return err
	}
	obj, err := extractJSON(raw)
	if err != nil {
		return err
	}
	if err := json.Unmarshal([]byte(obj), v); err != nil {
		return fmt.Errorf("enrich: response is not the expected shape: %w", err)
	}
	return nil
}

// ExtractJSON is extractJSON for a caller outside the package that has a
// model's raw answer in hand — the tier audit's judge — and wants the same
// tolerance of a fence or a sentence around the object.
func ExtractJSON(s string) (string, error) { return extractJSON(s) }

// extractJSON pulls the outermost balanced JSON object or array out of a
// response, ignoring braces inside strings.
//
// A regex was the first attempt and it was wrong on the first note whose body
// contained a `}` inside a quoted string, which on this corpus is any note about
// JSON. Balance-counting with string awareness is barely longer and is right.
func extractJSON(s string) (string, error) {
	start := strings.IndexAny(s, "{[")
	if start < 0 {
		return "", fmt.Errorf("%w: no JSON in %q", ErrNoResponse, truncate(s, 200))
	}
	open := s[start]
	close := byte('}')
	if open == '[' {
		close = ']'
	}

	depth := 0
	inString := false
	escaped := false
	for i := start; i < len(s); i++ {
		ch := s[i]
		switch {
		case escaped:
			escaped = false
		case ch == '\\' && inString:
			escaped = true
		case ch == '"':
			inString = !inString
		case inString:
			// Braces inside a string are text.
		case ch == open:
			depth++
		case ch == close:
			depth--
			if depth == 0 {
				return s[start : i+1], nil
			}
		}
	}
	return "", fmt.Errorf("%w: unbalanced JSON in %q", ErrNoResponse, truncate(s, 200))
}

func truncate(s string, n int) string {
	if len(s) <= n {
		return s
	}
	return s[:n] + "…"
}
