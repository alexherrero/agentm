---
name: compaction-marker
description: PreCompact hook that adds a dated marker to the active plan's progress log when a conversation is compacted, so that what stands above it reads as written before the context was lost. Runs in `agentmd` and writes under the vault's shared lock. Does nothing where there is no plan with a log, and never blocks a compaction.
kind: hook
supported_hosts: [claude-code]
version: 0.2.0
---

# compaction-marker — record that the context was lost here

The hook is `agentmd hook compaction-marker`. There is no script in this folder: the settings fragments register the command, and the code is `daemon/internal/planhook/` (task 214 moved it out of bash, PowerShell and Python).

Compaction discards the conversation. This leaves a dated marker in the plan's progress log, so the entries above it read as *"written before the context was lost"* and not as one history by an author who remembers all of it:

```
## compaction event — 2026-06-12T09:30:00Z
- trigger: auto
- branch: main
- The session was compacted at this point. Entries above this marker
  were written before the context was lost; the compaction summary
  alone does not carry the per-file specifics /work needs.
```

What was typed after `/compact`, if anything, is one more line.

## When it earns its keep

Mostly on **automatic** compaction. A deliberate `/compact` is a choice you remember making. An automatic one comes in the middle of a task with nothing said, and the next session reads entries by a session that can no longer explain them.

## How it works

- **Which log:** that of the plan `.harness/active-plan` names, a task's in the vault or a `progress-<name>.md` in the repository, else the repository's own `progress.md`. A project that keeps its plans in tasks and has none bound gets no marker.
- **The folder** is the event's `cwd`, not the hook's own.
- **Writing:** a log in the vault is read and written while holding the lock its other writers take, so the marker cannot race the daemon or another session. It waits five seconds for that lock at most, and eight for everything. Once it has given up it writes nothing. The log keeps every byte it had.
- **A log that is absent or empty** is left as it is. So is one that is a link, and stderr says so.

## What it never does

It never blocks a compaction: it exits 0 whatever happens, except when `AGENTM_HOME` names no agentm tree, which is exit 1 and shown without blocking. When it had a marker to write and could not, stderr says which log is missing it.
