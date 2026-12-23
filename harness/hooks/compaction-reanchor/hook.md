---
name: compaction-reanchor
description: SessionStart hook, matcher `compact`, that tells a session resuming from a compaction that its conversation is gone and which progress log holds the marker. Runs in `agentmd` within two seconds. Says nothing where there is no plan with a log.
kind: hook
supported_hosts: [claude-code]
version: 0.2.0
---

# compaction-reanchor — the summary is not enough

The hook is `agentmd hook compaction-reanchor`. There is no script in this folder: the settings fragments register the command, and the code is `daemon/internal/planhook/` (task 214 moved it out of bash, PowerShell and Python).

It runs only when a session resumes from a compaction (`SessionStart`, matcher `compact`), never on an ordinary start. Claude Code puts what it prints into the new context.

## What it says

That the conversation was discarded and not paused. That the summary keeps themes and loses specifics: which files were mid-edit, which assertion was failing, which decision was already settled. And that everything above the last `## compaction event` marker, written by [`compaction-marker`](../compaction-marker/hook.md), came from the session whose context is gone. It names the log by its file name.

## Why it is this short

Where the plan and its log are is said at every session start, this one included, by [`project-brief-session-start`](../project-brief-session-start/hook.md) or [`harness-context-session-start`](../harness-context-session-start/hook.md). Saying it here too would print it twice in the sessions that are already short on context.

What those hooks cannot say, because they run at every start, is that **this session lost its conversation.** That is the whole job here.

## When it says nothing

When the session has no plan (none bound, and no `PLAN.md` of the repository's own), or the plan or its log is not on disk, or two seconds were not enough to find them. An `AGENTM_HOME` that names no agentm tree is exit 1, which the host shows without blocking.
