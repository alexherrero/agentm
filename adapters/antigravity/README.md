# Antigravity adapter

Adapter for running agentm in [Antigravity](https://antigravity.google.com/). Since the V5 unbundling this adapter is **slim**: it ships the always-on operating-contract rules plus the shared utility skills. The phase-gated dev loop (setup/plan/work/release/bugfix + spec/build-it/create-it) and the review sub-agents are no longer vendored by agentm — they're provided by the crickets development-lifecycle / code-review plugins, which install their own Antigravity surface.

## What this adapter ships

| Claude Code | Antigravity | Purpose |
|---|---|---|
| `CLAUDE.md` pointer | `.agents/rules/harness.md` (`trigger: always_on`) | Always-on operating contract |
| — | `.agents/rules/agentmemory-context.md` (`trigger: always_on`) | AgentMemory vault context |
| `.claude/skills/<name>/SKILL.md` | `.agents/skills/<name>/SKILL.md` | Shared utility skill (doctor) |
| — | `agy mcp add agentmemory …` (user level, by `install.sh`) | The `memory_search` and `memory_capture` tools |
| `UserPromptSubmit` / `SessionStart` hooks in `settings.json` | an `agy` plugin named `agentm` (`agy plugin install`, by `install.sh`) | The session-start brief and the per-message recall |

The MCP registration happens only when `~/.gemini/` exists, `agy` is on the path and the memory daemon answers `/health` (the daemon runs on macOS and Linux but not on Windows, so `install.ps1` has no counterpart). It uses the daemon's own `daemon.port`.

The shared skill is delivered to `.agents/skills/` by `install.sh` / `install.ps1` (sourced from `adapters/claude-code/skills/`, the parity-enforced single copy). Antigravity reads that path natively per the Agent Skills standard.

## Why the dev loop isn't here (V5 unbundling)

agentm's repositioning in V5 is "storage-agnostic memory OS + plugin host". The phase-gated dev loop that used to live in `adapters/antigravity/workflows/` + `adapters/antigravity/skills/` (the `explorer` / `adversarial-reviewer` / `adversarial-reviewer-cross` review sub-agents) moved to the crickets **development-lifecycle** and **code-review** plugins. A bare agentm install is intentionally unaware of that dev loop: it's optional, provided by crickets when installed, with no pointer and no requirement from agentm's side.

If you want the full spec/plan/work/build-it/create-it/release loop in Antigravity, install the crickets developer plugins alongside agentm. `agy` plugins have no `commands/` folder, so crickets ships each phase as a skill, which Antigravity exposes directly as a `/<name>` slash command (`/spec`, `/work`, `/build-it`, `/create-it`, `/release`, `/bugfix`). A bare `/plan` is agy's own planning mode; type `/development-lifecycle:plan` for the crickets one. Review sub-agents (`explorer`, `evaluator`, `adversarial-reviewer`, `adversarial-reviewer-cross`, `security-auditor`) ship under `agents/`.

## Automatic recall on Antigravity

Claude Code gets the vault's session-start brief and a recall before each prompt from agentm's hooks. `agy` 1.4 has a file-based hook surface (a `hooks.json` at a plugin's root, six events, answers as JSON on stdout), so `install.sh` registers five of those hooks there too, as a small plugin named `agentm`: `memory-recall-session-start` and `project-brief-session-start` on `SessionStart`, `memory-recall-prompt-submit` on `PreInvocation`, `vault-worktree-guard` on `PreToolUse` (for shell commands), and `verify-dispatch` on `PostToolUse`. A hook is registered when its `hook.md` lists `antigravity` in `supported_hosts`; [`scripts/emit_agy_hooks.py`](../../scripts/emit_agy_hooks.py) builds the plugin from the installed hooks' settings fragments and `agy plugin install` puts it in place. It runs under the same gate as the MCP step (`~/.gemini/` exists and `agy` is on the path), and needs no daemon.

`memory-recall-session-start` is `agentmd hook session-start --host antigravity`, `project-brief-session-start` is `agentmd hook project-brief --host antigravity`, `memory-recall-prompt-submit` is `agentmd hook prompt-submit --host antigravity`, and the two tool hooks are `agentmd hook vault-worktree-guard` and `agentmd hook verify-dispatch`, with the same `--host`: the program reads agy's payload and answers in agy's JSON itself. No hook agentm registers there needs Python, and the generator refuses one that runs anything but `agentmd hook <name>`.

What differs from Claude Code, measured on `agy` 1.4.12 unless a line says otherwise:

- **No crash-recovery marker, no pending-state briefing.** No host writes a session marker since task 199, and the idle hook that read them retired on 2026-12-12. The session-start hook still knows it is off Claude Code (the registration sets `AGENTM_HOST=antigravity`; a transcript under `.gemini` counts too), and skips the briefing for that reason: the briefing records that it was shown, so a run nobody reads would use up the operator's showing. Reflection stays Claude Code's: `memory-reflect-stop` is not registered on agy.
- **The hooks run one thing a workspace supplies: its check script.** Every handler names `agentmd` by its path, in the install or in the release that `AGENTM_HOME` or `current` names, never by a name looked up in the folder you opened. But `verify-dispatch` runs the `.harness/verify.sh` of the project a saved file is in, and agy does not ask first whether you trust that folder. In a repository you don't trust, read that script before you let the agent save a file, or turn the plugin off with `agy plugin disable agentm`.
- **One injected message is cut at 49,309 characters.** Claude Code's limit is 10,000. So the recall hooks cut their own text at 40,000 characters here, against 9,000 there for a message's recall and 8,000 for the session-start text, and the handlers set `RECALL_TOKEN_BUDGET=10000`, the same size, so the engine drops whole entries and names them rather than agy cutting one mid-sentence.
- **The secret rules arrive whole.** Session start sends the security note in full here, and a digest of it on Claude Code.
- **Per-message recall rides on `PreInvocation`.** agy has no `UserPromptSubmit`, so the recall goes in as an `ephemeralMessage`, once per message. On `agy` 1.6.3 it was still there after tool calls (12 runs of 12) and on the next message (3 of 3), in print mode with one model. On 1.4.12 it was gone after the first tool call.
- **A hook that times out lets the call through.** agy gives a hook 15 seconds and then runs the command, so the worktree guard gives itself 10 and refuses when they run out.
- **A `PostToolUse` hook speaks on the next model call.** agy rejects any answer but `{}` from one (measured on 1.5.18), so `agentmd` queues what `verify-dispatch` says, and a second handler on `PreInvocation`, `agentmd hook post-tool-feedback`, hands it over once.
- **It can be turned off.** `AGENTM_AGY_RECALL=off` in an `agy` run's environment silences the recall and brief handlers for that run; the two tool hooks still run (set it in a script that shells out to `agy -p`, such as a cross-model review); `agy plugin disable agentm` turns the plugin off, and a later `install.sh` leaves it disabled.

The PowerShell installer has no counterpart: agy runs a hook through `sh -c`.

## Layout

```
adapters/antigravity/
├── README.md                             (this file)
└── rules/
    ├── harness.md                        (trigger: always_on — operating contract)
    └── agentmemory-context.md            (trigger: always_on — AgentMemory vault context)
```

`install.sh` (POSIX) or `install.ps1` (Windows/PowerShell 7+) copies the rules to the target's `.agents/rules/` and delivers the shared skills to `.agents/skills/`, with the same managed-file semantics as the Claude Code adapter: refreshed on `--update` / `-Update`, preserved on fresh install if already present.

## Single source of truth

The shared skills here point back to their canonical specs under [`harness/skills/`](../../harness/skills/). If an adapter copy drifts from the canonical spec, the canonical spec wins — file an issue or fix it. `scripts/check-parity.sh` pins the canonical set.
