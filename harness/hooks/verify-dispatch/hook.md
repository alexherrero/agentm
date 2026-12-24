---
name: verify-dispatch
description: "PostToolUse hook, registered once machine-wide, that runs the edited file's OWN project verification script. Reads the Write|Edit payload from stdin, resolves the project by walking up from the edited file's path (never the cwd), and runs that project's .harness/verify.sh (on Windows, verify.ps1 first) with the path as $1, if the operator has put the project on this machine's list. In a project that is not on it nothing runs, and the session is told once. Silent no-op when the project has no verify script. Replaces the retired per-project --hooks registration."
kind: hook
supported_hosts: [claude-code, antigravity]
version: 0.1.0
---

# verify-dispatch — run the edited file's own project verification

Per-project verification survived the retirement of the per-project install, but it had to change shape to do so. This hook is that shape: **one registration for the machine, resolving the project at fire time.**

## What it does

On every `Write` and `Edit`, Claude Code hands the hook a JSON payload on stdin. The hook pulls the edited file's path out of it, walks up from that path until it finds a `.harness/verify.sh`, and runs it with the path as `$1` if you have allowed that project. If no ancestor has one, it exits 0 and prints nothing.

`templates/verify.sh` in this repo is the reference to copy from. Nothing installs it for you — whether a project has verification, and what it checks, is the operator's call per project.

## Which projects may run theirs

A `verify.sh` is a program that whoever wrote the repository wrote, and it runs as you. If every one ran, a repository you cloned could run anything at the first saved file. So this machine keeps a list of the projects whose check may run, outside every repository: `save-checks.json` in agentm's state folder (`$AGENTM_STATE_DIR`, else `~/.local/state/agentm`).

| To | Run |
|---|---|
| Allow a project | `agentmd save-check allow <folder>` |
| Stop it | `agentmd save-check remove <folder>` |
| See the list | `agentmd save-check list` |

The folder is the one that holds `.harness`. Read the script before you allow it: you aren't asked again when it changes.

**In a project that isn't on the list, nothing runs, and the session is told once.** The message names the project and gives the command that allows it. It asks the agent to leave the choice to you. The project's name comes last, because whoever made the folder chose it and could write it to look like part of the message. When the path is very long, or holds line breaks or other characters that don't print, or on Windows any that a shell reads, the message gives no command. The nearest check above the file is the only one considered, so a repository copied into a listed project is still not allowed.

**A worktree counts as its project.** The hook believes the project's own git folder about that, never the worktree's `.git` file, which could say anything. So a downloaded folder can't pass itself off as a worktree of a listed project. Both records have to hold full paths, as git writes them, because an archive can carry a pair that names itself by relative ones. A worktree you made with git's `--relative-paths` is therefore a project of its own: allow it by its folder. Allowing a worktree puts its main project on the list. A repository whose git folder is kept elsewhere, as a vault's can be, doesn't say where its main folder is, so there the worktree goes on the list as itself.

**A list that can't be read allows nothing.** The session is told why, and `allow` won't write over it.

## Why resolution starts at the file, not the cwd

The predecessor was registered per project and its command hardcoded `.harness/verify.sh` — a **cwd-relative** path. That worked only because the hook and the project were installed into the same directory, so cwd was always the project.

Machine-wide, that assumption breaks. The cwd is whatever directory the session was opened in, which is routinely not the project the edited file belongs to. An agent editing `~/work/api/src/x.ts` from a session opened in `~/work/tools` would have run tools' verify script against api's file — or, far more often, found no `.harness/verify.sh` in tools, done nothing, and said nothing about it.

The edited file's own path is the only anchor that is always right. The walk stops at your home folder, so a stray `~/.harness/verify.sh` cannot capture every edit made anywhere on the machine. The disk is asked whether a folder is the home folder, so one reached through a link is recognised too. It also stops at `/`. On Windows the top of a drive is looked in too, because a drive can be a project.

## Three deliberate behaviours

**Silence is the default.** A project with no verify script is the normal case, not a problem, and one that isn't allowed is mentioned once a session. This hook fires on every Write and Edit in every project on the machine; anything it prints on the ordinary path is noise multiplied by every edit you will ever make.

**A non-executable `verify.sh` still runs.** When the file is executable it is exec'd directly, so its own shebang chooses the interpreter and you may write verification in something other than bash. When it is present but not executable, it runs under `bash` anyway rather than being skipped. So does an executable one with no `#!` line, as in a shell. A verify script that exists and silently never runs because of a missing `+x` bit is the most confusing outcome available here, and the shipped reference is bash. One that cannot be started at all is named on stderr, with exit code 126.

**A failing verify script fails.** Its exit code and output pass through, each stream cut to its last 4,500 bytes so a noisy project check cannot pass the 10,000-character limit at which Claude Code replaces a hook's output with a preview; a failing check prints its verdict last, so the tail is what is kept. The predecessor ended its command in `|| true`, which meant a project's typecheck could fail on every single edit and never once say so. Verification that cannot fail is not verification.

## How it runs

`agentmd hook verify-dispatch`. It needs nothing of its own. A `verify.sh` that is not executable, or has no `#!` line, needs `bash`.

On Windows, `.harness/verify.ps1` is run with `pwsh`. A project with only a `verify.sh` has it run with `bash`, and so has one with both on a machine with no `pwsh`. With no `bash` either, a project with only a `verify.sh` is passed over in silence: most Windows machines have none, and every save in a repository written for macOS or Linux would report a failure.

A check that leaves something running in the background does not hold the hook: it ends when the script does. The host gives the hook 10 seconds.
