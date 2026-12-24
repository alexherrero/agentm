# Hooks

Claude Code hooks that strengthen the harness. They ship in `harness/hooks/<name>/` and register machine-wide during a normal install (or through the agentm plugin's `hooks.json`). Each hook's contract is in its own `hook.md`; the notes below are the shape of the three that guard a work session.

## PostToolUse — verification after every Write/Edit

After every Write or Edit, runs `.harness/verify.sh <file>` in a project you have allowed with `agentmd save-check allow <folder>` ([contract](hooks/verify-dispatch/hook.md)). Lets the harness's verification gates fire incrementally, not just at review time.

- Script: `.harness/verify.sh` (per-project — uncomment your stack's typecheck/lint)
- Matcher: `Write|Edit`
- Timeout: 10s

## PreCompact — write a marker before context is wiped

Compaction (manual `/compact` or automatic) wipes most of the conversation. The hook appends a timestamped "compaction event" entry to the active plan's progress log so the post-compaction session has an explicit anchor in the durable state.

- Command: `agentmd hook compaction-marker` ([contract](hooks/compaction-marker/hook.md))
- Matcher: `manual|auto`
- Pure side-effect — never blocks compaction
- stdin payload: `{ trigger: "manual"|"auto", custom_instructions: "..." }`

## SessionStart (matcher: `compact`) — re-anchor Claude on the state files

Fires once when a session resumes after compaction. Outputs a reminder that the conversation is gone, and which progress log holds the marker. Claude Code injects the stdout into the post-compaction context.

- Command: `agentmd hook compaction-reanchor` ([contract](hooks/compaction-reanchor/hook.md))
- Matcher: `compact` (does not fire on normal session start)

## Why both `PreCompact` and `SessionStart`

`PreCompact` writes the breadcrumb. `SessionStart` reads the room afterwards and tells Claude where the breadcrumbs are. Either alone is half the loop:

- `PreCompact` only: marker exists but Claude has no reason to read it.
- `SessionStart` only: Claude is told to look at progress.md, but progress.md has no marker for *this* compaction.

Together: the marker is written, then Claude is reliably pointed at it.

## What hooks must never do

- Modify code or tests (use a slash command if you want that)
- Block compaction silently (exit 2 blocks; only do this if the user explicitly opts in)
- Run anything that takes more than a few seconds — hooks have short timeouts and slow hooks ruin the editing loop
- Log to stdout from `PostToolUse` (Claude reads it as user input — only `SessionStart` and `UserPromptSubmit` should emit context)
