---
name: memory-reflect-idle
description: "SessionStart hook that clears the retired .harness/session-id-*.start and .reflected markers. Until task 199 it swept those markers for crashed sessions and mined them; mining moved to the night's lesson compile, keyed by a per-session bookmark in the engine's state directory, and the markers retired. Never blocks session start."
kind: hook
supported_hosts: [claude-code]
version: 0.3.0
---

# memory-reflect-idle — clear the retired markers

A `SessionStart` hook with one job since skill discovery retired on 2026-12-12 (GH #840).

## Retired markers

Until task 199, SessionStart wrote `.harness/session-id-<sid>.start`, the Stop hook renamed it `.reflected` once it had mined the session, and this hook swept `.start` markers past an hour idle as crashed sessions and mined them retroactively. The result was a session mined once, at its first Stop, or at most again after a crash or compaction; every later turn of a long session went unread.

Mining moved to the night. The lesson compile ([`lesson_compile.py`](../../skills/memory/scripts/lesson_compile.py)) keeps a high-water mark per session in the engine's state directory and scans every transcript folder, worktree and chip sessions included, so it needs no marker to find a session. Nothing writes or reads a marker now. This hook deletes any `.harness/session-id-*.start` or `.reflected` it finds, whatever its age, and says how many on stderr. A marker was a pointer to a transcript, never the transcript, so deleting one loses nothing. Nothing else in `.harness/` is touched.

## The idle chain, retired

Until 2026-12-12 the hook also launched `orchestration_idle.py`, which ran skill discovery: it fetched a list of web pages, staged skill candidates, and left them for a reviewer sub-agent to file in a watchlist. The reviewer lost its command when forward learning retired, nothing was filed after that, and the weekly field brief covers new skills. The chain, its scripts and the sub-agent were removed (GH #840).

## Failure modes (all soft)

- **`.harness/` doesn't exist, or holds no markers** → nothing to clear.

## What it never does

- **Never blocks session start.**
- **Never mines a transcript, reads the vault or writes to it.**
- **Never touches a transcript, or any `.harness/` file but the retired markers.**

## Antigravity equivalent

Not registered on `agy`. There is no marker to clear there, and agy sessions reach the night's lesson compile through their own transcripts (`transcript_full.jsonl`), which it reads with their own bookmarks.

## See also

- [`lesson_compile.py`](../../skills/memory/scripts/lesson_compile.py) — the night's lesson compile, which replaced the orphan sweep.
- [`memory-reflect-stop`](../memory-reflect-stop/hook.md) — the Stop hook, which keeps each session's trace current.
- [`memory-recall-session-start`](../memory-recall-session-start/hook.md) — shares the SessionStart event; both fire on session boot.
- [MemoryVault reflection-and-recovery part](../../wiki/explanation/designs/memoryvault/parts/reflection-and-recovery.md) — full architectural context.
