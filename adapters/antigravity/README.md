# Antigravity adapter

Adapter for running agentm in [Antigravity](https://antigravity.google.com/). Since the V5 unbundling this adapter is **slim**: it puts the memory engine on Antigravity, at user level. The phase-gated dev loop (setup/plan/work/release/bugfix + spec/developer-workflow/creative-workflow) and the review sub-agents are not vendored by agentm. The crickets development-lifecycle and code-review plugins provide them, with their own Antigravity surface.

## What an install puts on Antigravity

| Claude Code | Antigravity | Purpose |
|---|---|---|
| `UserPromptSubmit` / `SessionStart` / tool hooks in `settings.json` | an `agy` plugin named `agentm` (`agy plugin install`) | The session-start brief, the per-message recall, the worktree guard and the check that runs after a file is saved |
| `.claude/skills/<name>/SKILL.md` | `skills/<name>/SKILL.md` in that plugin | The `doctor`, `memory` and `console` skills |
| `claude mcp add …` (user level) | `agy mcp add agentmemory …` (user level) | The `memory_search` and `memory_capture` tools |
| global `CLAUDE.md` | the `AGENTMEMORY` section of `~/.gemini/GEMINI.md` | How to use the memory vault, in every workspace |

Nothing is installed into a project: there is no `.agents/` folder to set up. Both `install.sh` and `agentm-update` do these steps when `~/.gemini/` exists, and the two that call `agy` need it on the path. The MCP registration also needs the memory daemon to answer `/health` (the daemon runs on macOS and Linux but not on Windows). It uses the daemon's own `daemon.port`. `install.ps1` writes the `GEMINI.md` section only.

## Why the dev loop isn't here (V5 unbundling)

agentm's repositioning in V5 is "storage-agnostic memory OS + plugin host". The phase-gated dev loop that used to live in `adapters/antigravity/workflows/` + `adapters/antigravity/skills/` (the `explorer` / `adversarial-reviewer` / `adversarial-reviewer-cross` review sub-agents) moved to the crickets **development-lifecycle** and **code-review** plugins. A bare agentm install is intentionally unaware of that dev loop: it's optional, provided by crickets when installed, with no pointer and no requirement from agentm's side.

If you want the full spec/plan/work/developer-workflow/creative-workflow/release loop in Antigravity, install the crickets developer plugins alongside agentm. `agy` plugins have no `commands/` folder, so crickets ships each phase as a skill, which Antigravity exposes directly as a `/<name>` slash command (`/spec`, `/work`, `/developer-workflow`, `/creative-workflow`, `/release`, `/bugfix`). A bare `/plan` is agy's own planning mode; type `/development-lifecycle:plan` for the crickets one. Review sub-agents (`explorer`, `evaluator`, `adversarial-reviewer`, `adversarial-reviewer-cross`, `security-auditor`) ship under `agents/`.

## Automatic recall on Antigravity

Claude Code gets the vault's session-start brief and a recall before each prompt from agentm's hooks. `agy` 1.4 has a file-based hook surface (a `hooks.json` at a plugin's root, six events, answers as JSON on stdout), so `install.sh` registers five of those hooks there too, as a small plugin named `agentm`: `memory-recall-session-start` and `project-brief-session-start` on `SessionStart`, `memory-recall-prompt-submit` on `PreInvocation`, `vault-worktree-guard` on `PreToolUse` (for shell commands), and `verify-dispatch` on `PostToolUse`. A hook is registered when its `hook.md` lists `antigravity` in `supported_hosts`; [`scripts/emit_agy_hooks.py`](../../scripts/emit_agy_hooks.py) builds the plugin from the installed hooks' settings fragments and `agy plugin install` puts it in place. It runs under the same gate as the MCP step (`~/.gemini/` exists and `agy` is on the path), and needs no daemon.

`memory-recall-session-start` is `agentmd hook session-start --host antigravity`, `project-brief-session-start` is `agentmd hook project-brief --host antigravity`, `memory-recall-prompt-submit` is `agentmd hook prompt-submit --host antigravity`, and the two tool hooks are `agentmd hook vault-worktree-guard` and `agentmd hook verify-dispatch`, with the same `--host`: the program reads agy's payload and answers in agy's JSON itself. No hook agentm registers there needs Python, and the generator refuses one that runs anything but `agentmd hook <name>`.

What differs from Claude Code, measured on `agy` 1.4.12 unless a line says otherwise:

- **No crash-recovery marker, no pending-state briefing.** No host writes a session marker since task 199, and the idle hook that read them retired on 2026-12-12. The session-start hook still knows it is off Claude Code (the registration sets `AGENTM_HOST=antigravity`; a transcript under `.gemini` counts too), and skips the briefing for that reason: the briefing records that it was shown, so a run nobody reads would use up the operator's showing. Reflection stays Claude Code's: `memory-reflect-stop` is not registered on agy.
- **The hooks run one thing a workspace supplies: its check script.** Every handler names `agentmd` by its path, in the install or in the release that `AGENTM_HOME` or `current` names, never by a name looked up in the folder you opened. `verify-dispatch` runs the `.harness/verify.sh` of the project a saved file is in, and agy does not ask first whether you trust that folder. So it runs only in a project you have allowed with `agentmd save-check allow <folder>`, the same list Claude Code uses. Anywhere else the script does not run, and the next model call says so once.
- **One injected message is cut at 49,309 characters.** Claude Code's limit is 10,000. So the recall hooks cut their own text at 40,000 characters here, against 9,000 there for a message's recall and 8,000 for the session-start text, and the handlers set `RECALL_TOKEN_BUDGET=10000`, the same size, so the engine drops whole entries and names them rather than agy cutting one mid-sentence.
- **The secret rules arrive whole.** Session start sends the security note in full here, and a digest of it on Claude Code.
- **Per-message recall rides on `PreInvocation`.** agy has no `UserPromptSubmit`, so the recall goes in as an `ephemeralMessage`, once per message. On `agy` 1.6.3 it was still there after tool calls (12 runs of 12) and on the next message (3 of 3), in print mode with one model. On 1.4.12 it was gone after the first tool call.
- **A hook that times out lets the call through.** agy gives a hook 15 seconds and then runs the command, so the worktree guard gives itself 10 and refuses when they run out.
- **A `PostToolUse` hook speaks on the next model call.** agy rejects any answer but `{}` from one (measured on 1.5.18), so `agentmd` queues what `verify-dispatch` says, and a second handler on `PreInvocation`, `agentmd hook post-tool-feedback`, hands it over once.
- **It can be turned off.** `AGENTM_AGY_RECALL=off` in an `agy` run's environment silences the recall and brief handlers for that run. At session start `agentmd hook scripted-run` runs instead: it adds nothing to the conversation and lists it as a script's, so the nightly lesson compile skips it. The two tool hooks still run (set it in a script that shells out to `agy -p`, such as a cross-model review); `agy plugin disable agentm` turns the plugin off, and a later `install.sh` leaves it disabled.

The PowerShell installer has no counterpart: agy runs a hook through `sh -c`.

## Layout

```
adapters/antigravity/
├── README.md                             (this file)
└── rules/
    └── agentmemory-context.md            (trigger: always_on — AgentMemory vault context)
```

[`rules/agentmemory-context.md`](rules/agentmemory-context.md) is the tracked copy of the `GEMINI.md` section, rendered from [`templates/agentmemory-context.md`](../../templates/agentmemory-context.md) without a capture address. No installer copies it. Edit the template, then run `python3 harness/skills/memory/scripts/payload.py --write`; `check-payload-parity` fails when the two differ.
