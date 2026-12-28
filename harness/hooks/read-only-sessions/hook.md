---
name: read-only-sessions
description: "PreToolUse, PreSkillShellCommand and UserPromptSubmit hook, registered once machine-wide, that holds the sessions the event watcher opens to read, and the sub-agents and copies of them, to reading. They may read and search files, start sub-agents, run one plain gh command that only reads, run a script their installed list names, and write notes in one folder of their own. Every other tool call is refused, for as long as the session exists. It says nothing about any other session. Fails closed for calls it can't judge."
kind: hook
supported_hosts: [claude-code]
version: 0.1.0
---

# read-only-sessions — hold a session to reading

The event watcher (`agentmwatch`) can open a session to look at a pull request that someone else wrote. The text of that pull request, and any `CLAUDE.md` in it, can ask for anything. This hook is what makes "only read" true, whatever the text says.

## Which sessions it holds

- **One the watcher opened to read.** The watcher's first prompt to it names a file made for that job. The hook sees the prompt before a model does, and lists the session in `~/.agentm/watch/held/`.
- **A copy of one.** Claude Code gives a copy a new ID, and writes in its saved file which session it came from. The hook reads that.
- **Any session in `~/.agentm/watch/rooms/`.** Those are the empty folders the watcher opens for a repository that has no copy on this Mac.

A sub-agent's calls carry its session's ID, so it is held too. So is a shell command in the text of a skill it loads, which runs without a tool call. Nothing takes a session off the list, and waking one doesn't either.

For every other session the hook says nothing. Until the watcher has opened its first session to read, it does no work at all.

## What a held session may do

| Allowed | Limits |
|---|---|
| Read, search and list files; load skills and tools; keep a task list | None: it can read any file you can |
| Start sub-agents | Not in a worktree, on another machine or as another session |
| One `gh` command | From a fixed list that only reads, such as `gh pr view` and `gh pr diff`, with nothing else on the line. `gh api` works for reading: a flag that would send something is refused, and so is a `--jq` filter that reads the environment |
| A script named by its installed list | By its whole path, with `bash` or `python3`, and one of its own notes as input |
| Write a note | A `.md`, `.txt` or `.json` file straight in `~/.agentm/watch/notes/<job>/`, and never through a link |

All else is refused, a tool nobody has heard of included: editing, running, pushing, commenting, approving, the web and every connector. The refusal says what is allowed and suggests writing down what should be done.

A list can only name scripts of plugins you installed yourself. A session can give such a script any arguments, so a list should name only ones that change nothing.

## When it can't tell

A call it can't judge is refused: the hook ends with an error, and `"onFailure": "block"` makes that a refusal. This covers a payload it can't read, a saved session it can't open, its own crash and its 20 seconds running out. It can only happen once the watcher has opened a session to read. Then it can happen to any session, and the message names this hook.

Before the watcher sends a job to a new session, it checks that the hook is switched on, that it listed the session, and that it judged the session's first read. If any of these fails, the session is removed and nothing starts.

## What it can't reach

- **AgentM taken off this Mac, or hooks switched off, after a session was opened.** The hook is gone then, and so is the limit.
- **You.** What you type with `!` in a session runs as yours, and isn't a tool call.

## How it runs

`agentmd hook read-only-sessions`. It needs no other program and calls no model. Claude Code only: the watcher starts no sessions in Antigravity yet.
