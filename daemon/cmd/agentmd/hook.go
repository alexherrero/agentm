package main

import (
	"fmt"
	"io"
	"os"
	"sort"

	"github.com/alexherrero/agentm/daemon/internal/guardhook"
	"github.com/alexherrero/agentm/daemon/internal/hookrt"
	"github.com/alexherrero/agentm/daemon/internal/planhook"
	"github.com/alexherrero/agentm/daemon/internal/readonly"
	"github.com/alexherrero/agentm/daemon/internal/recallhook"
	"github.com/alexherrero/agentm/daemon/internal/tracehook"
	"github.com/alexherrero/agentm/daemon/internal/vaultlock"
)

// hooks is every session hook this binary runs, by the name its folder had
// under harness/hooks/ (task 214). A name not in
// the table is answered by hookrt.Unknown, which never blocks.
var hooks = map[string]hookrt.Hook{
	recallhook.SessionStartHook.Name: recallhook.SessionStartHook,
	"prompt-submit":                  recallhook.PromptSubmitHook(hookSearch, recallhook.SearchBudget),
	"harness-context":                planhook.ContextHook(planhook.ContextBudget),
	"project-brief":                  planhook.BriefHook(planhook.BriefBudget),
	"compaction-marker":              planhook.MarkerHook(planhook.MarkerBudget),
	"compaction-reanchor":            planhook.ReanchorHook(planhook.ReanchorBudget),
	guardhook.GuardHook.Name:         guardhook.GuardHook,
	guardhook.VerifyHook.Name:        guardhook.VerifyHook,
	readonly.Hook.Name:               readonly.Hook,
	tracehook.StopHook.Name:          tracehook.StopHook,
	tracehook.NoteHook.Name:          tracehook.NoteHook,
}

// feedbackHook is Antigravity's PreInvocation handler for queued PostToolUse
// messages; it has no Claude form and no body of its own.
const feedbackHook = "post-tool-feedback"

// scriptedHook is what Antigravity runs at session start with the recall turned off.
const scriptedHook = "scripted-run"

// cmdHook runs `agentmd hook <name> [--host antigravity]` and returns the
// process's exit code. It never returns an error: a hook's failure is its own
// and never the session's.
func cmdHook(args []string, stdin io.Reader, stdout, stderr io.Writer) int {
	if len(args) == 0 || args[0] == "-h" || args[0] == "--help" {
		fmt.Fprint(stderr, hookUsage())
		return 0
	}
	name, rest := args[0], args[1:]
	switch name {
	case feedbackHook:
		return hookrt.FeedbackMain(stdin, stdout)
	case scriptedHook:
		return tracehook.ScriptedMain(stdin, stdout, hookrt.OSEnv())
	}
	h, ok := hooks[name]
	if !ok {
		return hookrt.Unknown(name, stderr)
	}
	return hookrt.Main(h, rest, stdin, stdout, stderr, hookrt.OSEnv())
}

func hookUsage() string {
	names := []string{feedbackHook, scriptedHook}
	for n := range hooks {
		names = append(names, n)
	}
	sort.Strings(names)
	s := "usage: agentmd hook <name> [--host antigravity]\n\nRuns one session hook on the payload on stdin. Hooks:\n"
	for _, n := range names {
		s += "  " + n + "\n"
	}
	return s
}

func runHookCommand() {
	vaultlock.ReleaseOnSignal() // a host stops a hook that is over its time
	code := cmdHook(os.Args[2:], os.Stdin, os.Stdout, os.Stderr)
	vaultlock.ReleaseAll() // a write it gave up on may hold one
	os.Exit(code)
}
