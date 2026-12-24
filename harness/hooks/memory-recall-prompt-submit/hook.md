---
name: memory-recall-prompt-submit
description: "UserPromptSubmit hook that points the session at the vault notes that match a prompt, before the agent reads it. Runs in `agentmd`: top five by the memory index's own ranking, minus what the session already has. Hard time budget of 600 ms; it never blocks a prompt."
kind: hook
supported_hosts: [claude-code, antigravity]
version: 0.2.0
---

# memory-recall-prompt-submit — point the session at the notes that match a prompt

The hook is `agentmd hook prompt-submit`. There is no script in this folder: the settings fragments register the command, and the code is `daemon/internal/recallhook/` (task 214 moved it out of bash, PowerShell and Python, so it runs on a machine with no Python).

It takes the prompt as a search, asks the memory index, leaves out what the session already has, and prints a pointer to each of the five best notes that remain.

## How it works

- **Trigger:** Claude Code's `UserPromptSubmit` event (matcher `.*`: every prompt). A prompt nobody typed (a background task's notice, a system reminder, a slash command's envelope) is skipped, and stderr says which marker it opened with.
- **Finding the engine and the vault:** as [`memory-recall-session-start`](../memory-recall-session-start/hook.md) does. With neither it says nothing and exits 0.
- **The search:** the index the memory service keeps, by words and by meaning together. The hook reads the index and never builds it. With no index yet it prints one line that says so and names `agentmd reindex`; there is no slower search to fall back to.
- **What it leaves out:** the always-load notes that session start sends whole on every host (a note it sends as a digest or a pointer can come back); `_inbox/`, `desk/scratch/` and hidden folders; a note whose `status:` or `lifecycle:` took it out of everyday recall; a session trace, unless the prompt names a date; and a note this session was already sent. That last list is kept by session id in the engine's state folder, and a compaction, a clear or a fresh start empties it, because the model no longer has what was sent. A prompt with no session id skips nothing.
- **Score floor:** a hit below its floor is not sent (0.016 when both arms answered, just under a lone first place in one of them; 2.0 for words alone), and the ledger counts it as `below_score_floor`. `RECALL_SCORE_FLOOR_SCALE` multiplies both, and 0 turns the floor off. When the index holds fewer than 25 notes there is no floor on words alone: a word's score depends on how rare it is across every indexed note, and with a note or two every score is near zero, so the floor would drop every match. The floors come from the observed score distribution and have not been tuned against how useful the hits were.
- **stdout:** a header, then one pointer per hit: the hit's header line (name, kind, score and the search's mode, space, tags; a note that says no `type:` or `kind:` has no kind there, and the space is its top folder in the memory root, or in the vault when it is outside that) and under it the note's title, its path and a one-line summary. The note's body is not sent; the model opens the file when the summary bears on the task. The text is cut at 9,000 characters on Claude Code and at 40,000 on Antigravity.
  - **Why pointers.** Claude Code replaces any hook output over 10,000 characters with a ~2 KB preview, and five whole notes passed that on 1,075 of 1,191 injections in 14 days. A pointer is what fits. Antigravity takes far more, 49,309 characters in one message, and gets the same five pointers: more of them would not be better matches.
- **stderr:** one line: `[memory-recall-prompt-submit] Loaded N relevant entries: <names> (engine: …)`. It shows in hook logs and not in the agent's context. When no search finished it says why and ends `NOTHING WAS SEARCHED`, so a search that failed never reads like a vault with nothing in it. `scripts/health/recall_traffic.py` and `canary.py` read this line.
- **Time budget:** 600ms, or `RECALL_BUDGET_MS`. The search gets 500ms of it. Inside that, turning the prompt into a vector gets 300ms, and the rest is kept for the search by words. When the vector is late, because the prompt is long or the model is busy with another session's prompt, the search answers from the words alone and the line says so. A search that has not answered in its time is dropped, never half used.
  - **Why 600ms.** The budget was 300ms, 250ms of it for the search, until 2026-12-21. The search by meaning embeds the whole prompt, so a 7,400-character scheduled prompt took about 280ms by itself, and two sessions asking at once pushed ordinary prompts past the limit. A late answer was thrown away: from 2026-11-27 to 2026-12-20 there was no answer to 900 of 2,892 recalls, and the hook showed nothing for them.
- **Exit 0** always, but for an `AGENTM_HOME` that names no agentm tree, which is exit 1 and does not block.

## Records

It writes these, all in the engine's state folder but the ledger, and nothing in the vault:

- the list of notes the session was sent;
- one row in `hook-delivery.jsonl` (the host, characters printed, pointers in them, whether they were cut);
- one row in the recall ledger, `~/.cache/agentm/telemetry/recall-history.jsonl`: the prompt's hash and never its words, the notes sent, what was left out and why, `engine`, `mode`, `elapsed_ms` and `vector_late`. A recall with no answer carries `no_answer` (`timeout`, `no_terms`, `budget_spent` or `failed`), and `scripts/health/recall_traffic.py` counts those apart from searches that matched nothing;
- each sent note's count in `.heat.json` and its last-recalled date in `.lifecycle.json`, taken under the lock the memory skill's scripts use.

A record it cannot write is dropped. The nightly canary's own ask leaves none.

## Recall exclusions

A project's `project.yaml` can name other projects under `recall_excludes:`, and a session working on that project gets no hit from them. The folder comes from the payload's `cwd`, or from the hook's own folder when the payload has none, and it counts when it is under one of the project's `code_paths`, under the project's folder in the vault, or in a linked git worktree of either. The hook drops a hit that sits under `projects/<slug>/` or `projects/completed/<slug>/`, or whose `project:` names an excluded project, before the five are chosen. The stderr line ends `(recall_excludes: <slugs>)` when the rule applied.

A project whose `project.yaml` sets `recall_cwd_match:` is the other direction: its own notes are dropped the same way unless the session's folder contains one of the fragments it lists, and a session with no folder is outside. The stderr line never names a project walled this way. A rule of this kind that cannot be read walls only its project, and the rest of the recall runs. See [Vault project.yaml reference](../../../wiki/internals/Vault-Project-Yaml.md#recall-cwd-match).

A rule that cannot be read fails closed: no recall runs for that prompt, and stderr says `recall exclusions could not be read`, with the reason. See [Vault project.yaml reference](../../../wiki/internals/Vault-Project-Yaml.md#recall-excludes).

## What it never does

- **Never blocks a prompt.** With the vault gone, no index, or a search that fails, it exits 0 and the prompt goes on as it is.
- **Never repeats what the session has.** Always-load notes and notes already sent are left out by path.
- **Never writes to the vault.**
- **Never runs anything from the opened folder.** The engine's place comes from the environment or the installed release.

## On Antigravity

agy has no `UserPromptSubmit`; the nearest event is `PreInvocation`, which fires before every model call, not once per message. It is registered on `agy` 1.4 by the `agentm` plugin that `install.sh` builds from the installed hooks (`scripts/emit_agy_hooks.py`; this file's `supported_hosts` is what puts it there), gated like the MCP step: `~/.gemini/` exists and `agy` is on the path. The command there is `agentmd hook prompt-submit --host antigravity`. The program reads `lastUserInput` as the prompt and runs once per user message (it remembers a hash of the message per conversation and answers `{}` for the repeats; a message identical to the one before it is also skipped). The recall arrives as an `ephemeralMessage`.

**The recall stays for the rest of the conversation, measured on `agy` 1.6.3 on 2026-12-23.** The recall held a code word, the message told the model to run shell commands first, and only then to say the word. It was still there after the tool calls in 12 runs of 12: six short recalls with one call, three with four calls, and three of 40,000 characters with two calls. It was also there on the next message, in 3 runs of 3. With no recall sent, the model never had the word (0 of 3). The tests ran in print mode (`agy -p`) with one model, so a session in the app is not covered.

On `agy` 1.4.12 it was different: the recall reached the model's first call after a message and was gone after a tool call. That is why the hook answers once per message, and `ephemeralMessage` stays the way it is sent.

The same `AGENTM_HOST=antigravity` and `AGENTM_AGY_RECALL=off` apply as for [`memory-recall-session-start`](../memory-recall-session-start/hook.md#on-antigravity). The registration sets `RECALL_TOKEN_BUDGET=10000`, about 40,000 characters, which is where the text is cut there; an environment override still wins.

## See also

- [`memory-recall-session-start`](../memory-recall-session-start/hook.md) — the companion SessionStart hook, which sends the always-load notes.
- [`memory` skill](../../skills/memory/SKILL.md) — the write side, and search by hand.
- [MemoryVault recall-loop part](../../wiki/explanation/designs/memoryvault/parts/recall-loop.md) — the design of the two-hook recall pattern.
