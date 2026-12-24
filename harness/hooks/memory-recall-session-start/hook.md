---
name: memory-recall-session-start
description: SessionStart hook that puts the always-load notes into the session, runs in `agentmd`, and stays under the host's output limit. On Claude Code it adds one line when memories are waiting to be sorted. Hard time budget of 500 ms; it never blocks a session.
kind: hook
supported_hosts: [claude-code, antigravity]
version: 0.2.0
---

# memory-recall-session-start — put the standing rules into every session

The hook is `agentmd hook session-start`. There is no script in this folder: the settings fragments register the command, and the code is `daemon/internal/recallhook/` (task 214 moved it out of bash, PowerShell and Python, so it runs on a machine with no Python).

It reads the always-load tier (`standards/`, and the retired `_always-load/` pen while it holds anything) and prints what a session must start from: `user-preferences` whole, the secret rules (a digest on Claude Code, the whole note on Antigravity), and a pointer to each long note. The agent sees it before any user input.

**On Claude Code the output stays under 9,000 characters.** It replaces any hook output over 10,000 characters with a ~2 KB preview, and the whole tier used to be about 29 KB, so every always-load injection (331 of 331 in 14 days) reached the model as a header and the first slice of one note. What is sent now fits: `user-preferences` whole; a digest of `security-and-secret-governance` (its first section's heading, opening line and the first clause of each bullet, which is where each secret is kept, plus a fixed line that a secret's value is never printed); and one pointer line (title, absolute path, a one-line gist) for every other note, `storage-rules` included, since its routing table is read by the daemon and not by a session. A short note (up to 1,500 characters) goes whole. A note that should go whole but would pass the cap is sent as a pointer that says so, and the always-load text is cut at 8,000 characters as a last guard, which leaves the briefing its room. `scripts/test_hook_output_cap.py` runs the hook against a worst-case tier and fails above the cap.

## How it works

- **Trigger:** Claude Code's `SessionStart` event (matcher `.*`: startup, resume, clear and compact). On startup, clear and compact it also deletes the record of which notes the recall hook has sent this session, because the model's context no longer holds them; resume keeps the record.
- **Finding the engine:** `AGENTM_HOME`, then the installed release at `~/.local/share/agentm/current`, and nothing else. With neither it says nothing and exits 0. An `AGENTM_HOME` that names no agentm tree is an error, exit 1, which the host shows without blocking.
- **Finding the vault:** `MEMORY_ROOT`, its old name `MEMORY_VAULT_PATH`, then `.agentm-config.json`. With none it exits 0 and says nothing.
- **What it reads:** the `.md` files directly in `standards/`, then the pen's, without the generated `moc-*` files and without `standards/voice/`. A note whose `status:` or `lifecycle:` took it out of everyday recall is left out. A note's `priority:` (`high`, unset, `low`) decides the order.
- **stdout:** the text above, under a header line, then the briefing.
- **stderr:** one line: `[memory-recall-session-start] Loaded N MemoryVault always-load entries (B bytes injected): <names>`. It shows in hook logs and not in the agent's context.
- **Records:** one row in the engine state's `hook-delivery.jsonl` (the host, characters printed, entries in them, whether they were cut), which the health checks and the morning note read.
- **Time budget:** 500 ms, or `RECALL_BUDGET_MS`. On overrun it prints what it has read so far and says so on stderr.
- **Exit 0** always, but for a wrong `AGENTM_HOME`.

## The briefing

On Claude Code, when enough memories are waiting to be sorted, one more line says how many. It shows only when the number has changed since it was last shown and eight hours have passed. The threshold, the wait and the off switch are in the vault's `auto-orchestration-config.md` (see [Tune auto-orchestration](../../../wiki/internals/Tune-Auto-Orchestration.md)). What was last shown is kept in the engine state's `auto-orchestration-state.json`, which `auto_orchestration.py` shares.

## Recall exclusions

A project's `recall_excludes:` rule follows the session's folder, which the event's JSON names, and not this process's (see [`memory-recall-prompt-submit`](../memory-recall-prompt-submit/hook.md#recall-exclusions)). The tier is the operator's standing rules and carries no project, so the rule can only ever remove a pen entry stamped with an excluded project. If the rule cannot be read, every entry that carries a project is withheld, the standing rules still load, and stderr says `recall exclusions could not be read`.

A project's `recall_cwd_match:` rule follows the same folder: a pen entry stamped with a project whose folder fragments the session's folder does not contain is not loaded.

## What it never does

- **Never blocks a session.** A missing vault, an unreadable note or a record it cannot write is a line on stderr at most.
- **Never writes to the vault.** Its two records are in the engine's state folder.
- **Never runs anything from the opened folder.** The engine's place comes from the environment or the installed release, so a cloned repository cannot put code or text in front of a session.
- **Never writes a session marker.** It did until task 199; `scripts/test_agy_recall_hooks.py` and `scripts/verify-hook-resolution.sh` hold that none comes back.

## On Antigravity

`install.sh` registers it on `agy` through the `agentm` plugin it builds from the installed hooks (`scripts/emit_agy_hooks.py`; this file's `supported_hosts` is what puts it there), when `~/.gemini/` exists and `agy` is on the path. The command there is `agentmd hook session-start --host antigravity`, with `AGENTM_HOST=antigravity` and `RECALL_TOKEN_BUDGET=10000` in its environment. The program reads agy's payload itself (`conversationId`, the first of `workspacePaths`, `transcriptPath`) and answers with agy's JSON, a `systemMessage` that stays in the conversation.

**It does not print the briefing there.** The briefing records that it was shown, so a session that only hands it to a model (an `agy -p` run nobody reads) would use up the one showing the operator is owed. Any one of `--host antigravity`, `AGENTM_HOST`, or a transcript under a `.gemini` directory is enough to skip it.

**Size.** agy cuts one injected message at 49,309 characters whatever it holds, keeps the head and replaces the rest with `<truncated N bytes>` and a note (measured on `agy` 1.4.12 with a 72 KB payload of English text and again of hex text: the stored message was the same length both times, so it is a character cap, not a token cap). So the always-load text is cut at 40,000 characters there, and the handler sets `RECALL_TOKEN_BUDGET=10000`, which is the same size: over that, the hook drops whole entries by its own priority order and names them in a note the model reads.

**The secret rules go whole.** There is room for them, so `security-and-secret-governance` is sent in full and not as the digest. If the rest of the tier leaves no room for it, the digest goes instead. Most strings shaped like a key are still replaced with `[redacted]`; the note's own rule, that it holds no values, is what keeps one out. `storage-rules` stays a pointer on both hosts.

**Turning it off.** `AGENTM_AGY_RECALL=off` in the environment of an `agy` run makes every agentm handler answer `{}` without running a hook (checked live: the variable set on `agy -p` reaches the hook process). `agy plugin disable agentm` turns the plugin off for good, and a later `install.sh` keeps it disabled. A script that shells out to `agy -p` and does not want the vault in it, such as a cross-model review, should set the variable.

## See also

- [`memory-recall-prompt-submit`](../memory-recall-prompt-submit/hook.md) — the companion UserPromptSubmit hook.
- [`memory` skill](../../skills/memory/SKILL.md) — the write side, and search by hand.
