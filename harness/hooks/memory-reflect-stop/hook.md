---
name: memory-reflect-stop
description: "Stop-event hook that keeps the session's episodic trace current: on every Stop it rewrites the session's one trace under memory/episodic/ from the transcript. It mines nothing and files nothing — since task 199 lessons are compiled at night from every session's new slice, keyed by a per-session bookmark in the engine's state directory (lesson_compile.py). Never blocks session end."
kind: hook
supported_hosts: [claude-code]
version: 0.3.0
---

# memory-reflect-stop — keep the session's trace current on Stop

A `Stop` event hook that brings the session's trace up to date after each turn. It is `agentmd hook reflect-stop`, and needs no Python. The trace is the session's handoff record: what it asked, how it came out, what it captured and recalled, the lines the miner noticed in passing (`## Candidates`) and the idea remarks it made (`## Ideas`). The night's idea judge and the dreaming binary's promote job read those sections.

Until task 199 this hook also mined the transcript with `reflect.py --route` and filed what it found. It did so once per session, at the first Stop, and every later turn of a long session went unread. Mining moved to the night: the lesson compile reads every session's new slice since its bookmark and writes at most five lessons per project per day. See [`lesson_compile.py`](../../skills/memory/scripts/lesson_compile.py).

## How it works

- **Trigger:** Claude Code's `Stop` event (matcher `.*` — fires at the end of every agent turn).
- **Transcript resolution:** parses the Stop event's stdin JSON payload and reads **`transcript_path`**, which Claude Code sends on every hook event. That value is used verbatim. Claude Code's hook docs direct hooks to use it rather than constructing a path from `session_id`, because the session-id → transcript-filename correspondence is not guaranteed — resume, compact, fork and `/branch` all mint session ids whose transcript may live elsewhere or not exist yet under the computed name.
  - **Fallback:** when the payload carries no `transcript_path` (a Claude Code build predating the field), the path is computed as `~/.claude/projects/<cwd-slug>/<session_id>.jsonl`, where `<cwd-slug>` is `cwd` as Claude Code names the folder: every character but a letter, a digit and `-` becomes `-`, with **no** extra leading `-` (an absolute path's own leading `/` supplies it). Pinned against known-good literals by [`scripts/test_transcript_slug.py`](../../../scripts/test_transcript_slug.py).
  - A `transcript_path` that names a file which doesn't exist is reported and skipped — never quietly retried against the computed path.
- **The trace:** written on every Stop. It is a merge into the session's one note, found by its `session:` id, so what the night or you added stays and every turn reaches it. A trace that is already right is left alone. A session with nobody at it, and a sub-agent's transcript, leave none.
- **Two writers:** the night's jobs summarize the same notes with [`episodic_trace.py`](../../skills/memory/scripts/episodic_trace.py). [`scripts/test_trace_parity.py`](../../../scripts/test_trace_parity.py) writes made-up sessions with both and compares the files byte for byte, so a rule changed in one must be changed in the other.
- **Output:** nothing on stdout; a "transcript not found" or "no session_id" note on stderr when it skips.
- **Exit 0**, except when `AGENTM_HOME` names a folder that is not an agentm tree: that is said, with exit 1.

## What it never does

- **Never blocks session end.** Whatever fails, no exit code of this hook's holds a session open.
- **Never mines or files a card.** The regex miner's candidates still reach the trace's `## Candidates`, through the trace writer; they reach the vault only through the night's compile.
- **Never writes a `.harness` marker.** The `.start` / `.reflected` markers retired with task 199.
- **Never modifies the transcript.**

## Failure modes

- **No vault resolves** — the trace has nowhere to go; exit 0.
- **Stdin payload missing `session_id`** — "no session_id on stdin" + exit 0.
- **Transcript path doesn't exist** — "transcript not found: <path>" + exit 0.
- **No agentm installed** — exit 0 silently.
- **A development session whose vault is the live one** — no trace is written; exit 0 silently.
- **`AGENTM_HOME` names no agentm tree** — said on stderr, exit 1. Claude Code shows it and carries on.

## Antigravity equivalent

Not registered on `agy`. The trace writer reads Claude Code's transcript format. An agy session reaches the vault two ways: a capture through the `memory_capture` tool the installer registers with `agy mcp`, and the night's lesson compile, which reads agy's `transcript_full.jsonl` with its own bookmarks and has Flash digest each new slice. Until `lesson_compile.agy_enabled` is true, those digests go to a dry report in the engine's state directory and never reach the vault.

## See also

- [`lesson_compile.py`](../../skills/memory/scripts/lesson_compile.py) — the night's per-project lesson compile, which replaced mining here.
- [`episodic_trace.py`](../../skills/memory/scripts/episodic_trace.py) — the night's writer of the same trace.
- [`memory` skill — `/memory reflect`](../../skills/memory/SKILL.md) — the operator's own run of the regex miner, still available by hand.
- [MemoryVault reflection-and-recovery part](../../wiki/explanation/designs/memoryvault/parts/reflection-and-recovery.md) — full architectural context.
