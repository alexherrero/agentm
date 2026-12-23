---
name: verify-dispatch
description: "PostToolUse hook, registered once machine-wide, that runs the edited file's OWN project verification script. Reads the Write|Edit payload from stdin, resolves the project by walking up from the edited file's path (never the cwd), and runs that project's .harness/verify.sh (on Windows, verify.ps1 first) with the path as $1. Silent no-op when the project has no verify script. Replaces the retired per-project --hooks registration."
kind: hook
supported_hosts: [claude-code, antigravity]
version: 0.1.0
---

# verify-dispatch — run the edited file's own project verification

Per-project verification survived the retirement of the per-project install, but it had to change shape to do so. This hook is that shape: **one registration for the machine, resolving the project at fire time.**

## What it does

On every `Write` and `Edit`, Claude Code hands the hook a JSON payload on stdin. The hook pulls the edited file's path out of it, walks up from that path until it finds a `.harness/verify.sh`, and runs it with the path as `$1`. If no ancestor has one, it exits 0 and prints nothing.

`templates/verify.sh` in this repo is the reference to copy from. Nothing installs it for you — whether a project has verification, and what it checks, is the operator's call per project.

## Why resolution starts at the file, not the cwd

The predecessor was registered per project and its command hardcoded `.harness/verify.sh` — a **cwd-relative** path. That worked only because the hook and the project were installed into the same directory, so cwd was always the project.

Machine-wide, that assumption breaks. The cwd is whatever directory the session was opened in, which is routinely not the project the edited file belongs to. An agent editing `~/work/api/src/x.ts` from a session opened in `~/work/tools` would have run tools' verify script against api's file — or, far more often, found no `.harness/verify.sh` in tools, done nothing, and said nothing about it.

The edited file's own path is the only anchor that is always right. The walk stops at your home folder, so a stray `~/.harness/verify.sh` cannot capture every edit made anywhere on the machine. The disk is asked whether a folder is the home folder, so one reached through a link is recognised too. It also stops at `/`. On Windows the top of a drive is looked in too, because a drive can be a project.

## Three deliberate behaviours

**Silence is the default.** A project with no verify script is the normal case, not a problem. This hook fires on every Write and Edit in every project on the machine; anything it prints on the ordinary path is noise multiplied by every edit you will ever make.

**A non-executable `verify.sh` still runs.** When the file is executable it is exec'd directly, so its own shebang chooses the interpreter and you may write verification in something other than bash. When it is present but not executable, it runs under `bash` anyway rather than being skipped. So does an executable one with no `#!` line, as in a shell. A verify script that exists and silently never runs because of a missing `+x` bit is the most confusing outcome available here, and the shipped reference is bash. One that cannot be started at all is named on stderr, with exit code 126.

**A failing verify script fails.** Its exit code and output pass through, each stream cut to its last 4,500 bytes so a noisy project check cannot pass the 10,000-character limit at which Claude Code replaces a hook's output with a preview; a failing check prints its verdict last, so the tail is what is kept. The predecessor ended its command in `|| true`, which meant a project's typecheck could fail on every single edit and never once say so. Verification that cannot fail is not verification.

## How it runs

`agentmd hook verify-dispatch`. It needs nothing of its own. A `verify.sh` that is not executable, or has no `#!` line, needs `bash`.

On Windows, `.harness/verify.ps1` is run with `pwsh`. A project with only a `verify.sh` has it run with `bash`, and so has one with both on a machine with no `pwsh`. With no `bash` either, a project with only a `verify.sh` is passed over in silence: most Windows machines have none, and every save in a repository written for macOS or Linux would report a failure.

A check that leaves something running in the background does not hold the hook: it ends when the script does. The host gives the hook 10 seconds.
