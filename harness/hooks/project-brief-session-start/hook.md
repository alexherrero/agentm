---
name: project-brief-session-start
description: SessionStart hook that opens a session on where its project and task stand, in at most twenty lines. It reads the State and Next of the project's tracker and the task's, the last three progress lines, the count of open follow-ups and the count of captures still to be filed. A session with no tracker opens on the list of its repository's plans instead. Runs in `agentmd` and never blocks a session.
kind: hook
supported_hosts: [claude-code, antigravity]
version: 0.2.0
---

# project-brief-session-start — a session opens on where its project stands

The hook is `agentmd hook project-brief`. There is no script in this folder: the settings fragments register the command, and the code is `daemon/internal/planhook/brief.go` (task 214 moved it out of bash, PowerShell and Python).

A session bound to a project opens on what is true now and what comes next, for the project and for the task. Both come from the two trackers, not from the tail of a plan and a log.

## What it prints

First, one line when the always-load tier is over 40,000 tokens. The hook that sends the tier prints so much that the host collapses it unread, so the warning is given here.

Then the brief, at most 20 lines, each cut at 160 characters:

- a header that names the project and the task, and asks the session to pass both when it captures
- the project tracker's State (two lines) and Next (one)
- the task tracker's status, State (four lines) and Next (three)
- the last three progress lines, leaving out the marker a compaction writes there
- the number of open follow-ups in the project's `docs/followups.md`: unchecked boxes, and rows of a Status table not marked ✅
- the number of captures with `status: unfiled` and this `project:`
- the plan's path

## Output

```
[agentm] agentm · task build-the-brief — pass both as project and task when you capture
Project state: Plan 09 is building; plan 07 closes first.
Project next: Merge plan 07, then rebase plan 09.
Task state (active): Tasks 1-5 shipped in the worktree.
  The draft PR is open; CI is green.
Task next: Wait for plan 07's close-out.
Recent progress:
  2026-09-12 23:05 PDT /work — completed task 3
  ...
Open follow-ups: 8 · unfiled captures with project agentm: 2
Plan: <vault>/projects/agentm/tasks/build-the-brief/plan.md
```

## When there is no brief

A folder that is no project's, or whose project and task have no tracker, gets what [`harness-context-session-start`](../harness-context-session-start/hook.md) prints about the repository's plans. While this hook is registered, that hook leaves its plan block to this one, so a session never sees it twice.

A project whose `project.yaml` keeps its notes to certain folders keeps its brief to them too. A session started elsewhere gets the plan list.

## How it works

- **The folder** is the event's `cwd`. Its `.harness/project.json` names the project and its `.harness/active-plan` names the task.
- **Finding the engine:** `AGENTM_HOME`, then the installed release, and nothing else. An `AGENTM_HOME` that names no agentm tree is an error, exit 1, which the host shows without blocking.
- **Time:** two seconds for the brief, one for the line about the tier, half a second for the plan list. A vault in a synced folder can stall, and a session does not wait for it.
- **A repository is whatever was cloned.** Its names for a project and a task are printed as one short line without control characters. A tracker or log of its own that is a link is not read.
- **Python prints the same brief** for crickets' `/open` (`scripts/project_brief.py`). `scripts/test_plan_state_differential.py` holds the two to one answer.

## On Antigravity

The `agentm` plugin that `install.sh` builds registers it on `agy` 1.4 (`scripts/emit_agy_hooks.py`; this file's `supported_hosts` is what puts it there). It runs as `agentmd hook project-brief --host antigravity`, and the brief reaches the model as a `systemMessage`. The crickets `harness-context` hook also runs on agy and prints the repository's own `.harness/` paths, so the two can name the same plan twice.
