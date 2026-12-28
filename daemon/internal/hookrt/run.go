package hookrt

import (
	"errors"
	"flag"
	"fmt"
	"io"
	"runtime/debug"
	"strings"
	"time"
)

// Result is what a hook says, in Claude Code's terms: stdout for the model's
// context (or a JSON answer), stderr for the transcript, and an exit code.
type Result struct {
	Stdout string
	Stderr string
	Code   int
}

// Context is everything a hook body gets.
type Context struct {
	In         *Input
	Env        Env
	Engine     string // the located engine tree; "" when the hook does not need one
	MemoryRoot string // "" when none is configured
}

// Hook is one `agentmd hook <name>`.
type Hook struct {
	Name  string
	Event Event
	// NeedsEngine: the hook skips quietly when agentm is not installed, and a
	// wrong AGENTM_HOME is shown (exit 1, never blocking). verify-dispatch looks
	// for nothing of agentm's, and the worktree guard looks only once a call
	// makes a worktree.
	NeedsEngine bool
	// NotInstalled is what the hook says on stderr when it skips because agentm
	// is not installed; "" is nothing.
	NotInstalled string
	// Closed: the hook's own crash is exit 1, not 0, which a registration with
	// "onFailure": "block" takes for a refusal.
	Closed bool
	Run    func(*Context) Result
}

// Plugin names the agentm plugin in the adapter's once-per-message key.
const Plugin = "agentm"

// Main runs one hook: it reads the payload once, decides the host, finds the
// engine and the memory root, runs the body with a panic guard, and writes
// the answer in the host's shape. It returns the process's exit code, which
// is 0 for every failure of the hook's own, unless the hook is Closed: a hook
// never blocks a session. The only other codes are deliberate: 1 for a wrong AGENTM_HOME, which the
// host shows without blocking (wiki/designs/agentm-hld.md: a wrong
// AGENTM_HOME is an error), and whatever the body returns on purpose: 2 for the
// worktree guard's refusal, and the exit code of a project's own check.
func Main(h Hook, args []string, stdin io.Reader, stdout, stderr io.Writer, env Env) (code int) {
	fs := flag.NewFlagSet("agentmd hook "+h.Name, flag.ContinueOnError)
	fs.SetOutput(stderr)
	hostFlag := fs.String("host", "", "the host that registered this hook: claude-code (default) or antigravity")
	if err := fs.Parse(args); err != nil {
		return 0
	}
	text, raw := ReadPayload(stdin)
	host := DetectHost(*hostFlag, env, raw)
	agy := AgyShaped(*hostFlag, raw)
	if agy {
		host = Antigravity
	}
	event := h.Event

	// The panic guard covers everything from here, the answer included.
	defer func() {
		if r := recover(); r != nil {
			fmt.Fprintf(stderr, "agentmd hook %s: %v\n%s", h.Name, r, debug.Stack())
			if agy {
				io.WriteString(stdout, AnswerJSON(NoOpinion(event)))
			}
			code = 0
			if h.Closed {
				code = 1
			}
		}
	}()

	in := &Input{Host: host, Event: event, Raw: raw, Payload: raw, Empty: strings.TrimRight(text, "\r\n") == ""}
	if agy {
		if event == UserPromptSubmit && AlreadySeenPrompt(raw, HookID(Plugin, []string{"agentmd", "hook", h.Name})) {
			io.WriteString(stdout, AnswerJSON(NoOpinion(event)))
			return 0
		}
		in.Payload = ClaudePayload(event, raw, Workspace(raw))
	}

	ctx := &Context{In: in, Env: env}
	var res Result
	if h.NeedsEngine {
		root, err := Locate(env)
		var bad *AgentmHomeError
		switch {
		case errors.As(err, &bad):
			res = Result{Stderr: err.Error() + "\n", Code: 1}
		case root == "":
			res = Result{Stderr: h.NotInstalled}
		default:
			ctx.Engine = root
		}
		if ctx.Engine == "" {
			return emit(agy, event, in, res, env.Now(), stdout, stderr)
		}
	}
	ctx.MemoryRoot = MemoryRoot(env)
	res = h.Run(ctx)
	return emit(agy, event, in, res, env.Now(), stdout, stderr)
}

// emit writes the answer: Claude's (stdout, stderr, the exit code) unless the
// payload is agy's own, which takes one JSON object.
func emit(agy bool, event Event, in *Input, res Result, now time.Time, stdout, stderr io.Writer) int {
	if !agy {
		io.WriteString(stdout, res.Stdout)
		io.WriteString(stderr, res.Stderr)
		return res.Code
	}
	// agy reads one JSON object on stdout and nothing else, and the exit code
	// is always 0. A hook that worked says nothing on stderr there, as through
	// the Python adapter; one that failed does, so agy's log can show it. What
	// the model is given (a refusal's reason, a check's output) is not said twice.
	if event == PostToolUse {
		QueueFeedback(in.Raw, FeedbackText(res.Code, res.Stdout, res.Stderr), now)
	} else if res.Code != 0 && res.Code != 2 {
		io.WriteString(stderr, res.Stderr)
	}
	io.WriteString(stdout, AnswerJSON(Translate(event, res.Code, res.Stdout, res.Stderr)))
	return 0
}

// FeedbackMain is Antigravity's PreInvocation handler that hands the queued
// PostToolUse messages to the next model call. It has no Claude form.
func FeedbackMain(stdin io.Reader, stdout io.Writer) int {
	_, raw := ReadPayload(stdin)
	text := TakeFeedback(raw)
	ans := map[string]any{}
	if text != "" {
		ans = map[string]any{"injectSteps": []any{map[string]any{"ephemeralMessage": text}}}
	}
	io.WriteString(stdout, AnswerJSON(ans))
	return 0
}

// Unknown answers a hook name this binary does not know: a note on stderr,
// nothing on stdout, exit 0. An older binary meeting a newer registration
// degrades this way. Nothing is the one answer safe for every event: agy
// reads a bare {} from a PreToolUse hook as a deny, and the event is not
// known here.
func Unknown(name string, stderr io.Writer) int {
	fmt.Fprintf(stderr, "agentmd hook: no hook named %q in this agentmd\n", name)
	return 0
}
