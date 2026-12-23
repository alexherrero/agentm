---
name: harness-context-session-start
description: SessionStart hook that tells a session where its repository's plans are, and which one it is bound to. In a git repository agentm does not know, it offers to set it up instead. Then one line about the night: the morning note's headline, or how long there has been none. Runs in `agentmd`, and leaves the plan block to the opening brief wherever that hook is registered. It never blocks a session.
kind: hook
supported_hosts: [claude-code]
version: 0.2.0
---

# harness-context-session-start — tell a session where its plans are

The hook is `agentmd hook harness-context`. There is no script in this folder: the settings fragments register the command, and the code is `daemon/internal/planhook/` (task 214 moved it out of bash, PowerShell and Python).

A project's plans are its tasks in the vault, or, in a repository with no vault, files in its own `.harness/`. A session cannot guess which. At every session start this hook works it out from the folder the session is in and says so before any user input.

## What it prints

**Named plans**, when there is at least one. Each open plan is listed, then the one the session is bound to:

```
[agentm] Project state for this repo lives in .harness/:
Named-plan mode - this repo has more than one active plan:
  PLAN.md                <path>
  tasks/001-foo          <path>
  PLAN-bar.md            <path>
Active plan (.harness/active-plan -> 001-foo): <path>
Read the plan you own (or the .harness/active-plan one) before /work or /release.
```

A binding that names no open plan reads `DANGLING - …; run doctor.` and stops nothing. At most 25 plans are listed, fewer where their paths are very long (`... and N more`), so a project with hundreds of tasks stays under the host's limit on a hook's output. The bound plan is named whether or not it is listed.

**The unnamed plan**, when `.harness/PLAN.md` and `progress.md` are both there and no plan has a name: the two paths, and a line that says to read the plan first.

**An offer to set the repository up**, when there is no plan and the folder is a git repository that agentm does not know:

```
[agentm] New project — I haven't configured this repo. Say 'configure this project' or run /setup --detect.
```

It comes back at every session until the repository is registered, or has a `.agentm-no-register` file. The vault, and a repository kept inside it, are never offered this.

Anywhere else it prints nothing about plans.

**One line about the night**, last, in every folder:

```
[agentm] Morning — <headline> (written 5h ago).
```

When the newest morning note is two days old, the line says that instead (`AGENTM_DIGEST_DEADMAN_DAYS` changes the two). It also says how many runs are parked, which job files the runner refused and which jobs its watchdog stopped. With no morning note at all it reads the digest, and with neither it says nothing. The same line is not printed again for four hours (`AGENTM_SESSION_BRIEF_COOLDOWN_HOURS`; `0` prints it every time).

## How it works

- **The folder** is the event's `cwd`, not the hook's own.
- **Finding the engine:** `AGENTM_HOME`, then the installed release, and nothing else. With neither it exits 0 and says so on stderr. An `AGENTM_HOME` that names no agentm tree is an error, exit 1, which the host shows without blocking.
- **Which plans are open:** a task whose tracker says it is done or dropped is left out. A task whose tracker cannot be read is listed.
- **Python reads the same state** for the commands that plan and do the work (`harness_memory.py list-plans` and `resolve-active-plan`). `scripts/test_plan_state_differential.py` holds the two readers to one answer.
- **The line about the night** is also what the desktop notification sends, from Python (`scripts/health/session_brief.py`). `scripts/test_morning_line_differential.py` holds the two to one answer.
- **Time:** half a second for the plans, half a second for the offer, and two for the line about the night. A vault in a synced folder can stall, and a session does not wait for it.
- **git** is run only in a repository, to read its remote for the project's name.

## The opening brief

While [`project-brief-session-start`](../project-brief-session-start/hook.md) is registered, in the user's settings, the project's or the plugin this hook is in, this hook prints no plan block. That hook opens the session on the project's trackers, or prints the block above itself. So a session never sees it twice. `AGENTM_PLAN_BLOCK_ONLY=1` makes this hook print the block and nothing else. The check comes first, before any plan is looked for.

## On Antigravity

It is not registered on `agy`. The brief is, and it prints the plan block when there is no brief.
