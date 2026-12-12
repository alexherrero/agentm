---
name: harness-context-session-start
description: SessionStart hook that injects the project's vault-resident PLAN.md + progress.md paths into session context. Fires on every session boot in any cwd; resolves the active project's harness state via `harness_memory.py vault-state-path` and emits a short 4-line block only when both files exist. Enumerates `PLAN-<name>.md` siblings and, when ≥1 exists, emits a named-plan block listing every active plan + the `.harness/active-plan` binding instead — falling through to the byte-identical singleton block when none exist (V5-10). When state does NOT resolve but the cwd is an unconfigured git repo, emits a one-line auto-detect nudge instead (V4 #32, via `project_config.py should-nudge`). Silent no-op for non-harness/non-git cwds. Also appends the observability session brief — one visible line (latest digest headline + last-cycle age, or a deadman "no digest in N days — ladder stalled") via `scripts/health/session_brief.py`, the autonomy design's Delivery workhorse channel, kept off the memory-recall hook's unread <persisted-output> blob (2026-07-17). Hard 500ms budget; degraded-graceful. V4 #39 + #32 + V5-10.
kind: hook
supported_hosts: [claude-code]
version: 0.1.0
---

# harness-context-session-start — surface vault PLAN.md / progress.md on session boot

A `SessionStart` event hook — installed machine-wide, so it fires in every project the operator works in. Post-V4 #26, a project's plan state lives in the MemoryVault — since the projects migration as its tasks, `<vault>/projects/<slug>/tasks/<name>/` — not in the repo's `.harness/`. Nothing told the agent that at session boot — it had to *think* to call the resolver, and sometimes didn't (the gap that motivated V4 #39). This hook closes it: on every SessionStart it reads the event's `cwd`, resolves the active project's vault state paths via `harness_memory.py vault-state-path`, and — **only when both `PLAN.md` and `progress.md` resolve and exist on disk** — injects a 4-line context block telling the agent where they live and to read `PLAN.md` before plan-status questions or phase commands.

## Behavior

- **Reads `cwd` from the SessionStart event JSON on stdin** (not the script's `pwd` — Claude Code's hook-firing cwd may differ from the project cwd; DC-6).
- **Resolves `harness_memory.py`** through the shared lookup, [`../lib/locate-agentm.sh`](../lib/locate-agentm.sh).
- **Injects only when both state files exist** — otherwise a silent `exit 0` with a one-line stderr reason. Non-harness cwds, an unreachable vault, or a missing resolver all degrade gracefully (DC-3).
- **Named-plan discovery (V5-10).** Before the singleton check, the hook enumerates the plans `harness_memory.py list-plans` names — a project's open tasks on a synced backend, or the repo-local `PLAN-<name>.md` files — (pure path construction, so it resolves even when the unnamed `PLAN.md` is absent), skipping GDrive `*(conflicted copy*` copies. When ≥1 named plan exists it emits the **named-plan block** (below) listing every `PLAN*.md` and the `.harness/active-plan` binding; when zero exist it falls through to the **locked singleton block**, byte-identical to pre-V5-10 — so a solo repo is unchanged (back-compat). A present `.harness/active-plan` marker naming an absent `PLAN-<name>.md` is surfaced as `DANGLING`, never fatal (the hook reports; `resolve_active_plan` is the loud-error enforcer at bind time).
- **Auto-detect nudge (V4 #32).** When state does NOT resolve, the hook asks `project_config.py should-nudge` whether this cwd is an unconfigured project worth offering setup to (gate: has `.git` AND not registered AND no `.agentm-no-register` marker AND not a harness-source bypass). If so, it emits a single line — `[agentm] New project — I haven't configured this repo. Say 'configure this project' or run /setup --detect.` — instead of staying silent. All nudge logic lives in testable Python; the hook only emits. The nudge fires each unconfigured session until the repo is registered or `.agentm-no-register` is dropped.
- **Named plans are listed up to 25** (`... and N more`), so a project with hundreds of task plans cannot pass the host's 10,000-character hook limit on that list alone. The active plan is named whether or not it is listed.
- **Observability session brief (2026-07-17).** After the plan-state block, the hook runs `scripts/health/session_brief.py` (resolved as a sibling of `harness_memory.py`) and appends its single line: the latest digest headline + how long ago the last cycle ran, or a deadman `[agentm] ⚠ Observability — no digest in N days, ladder stalled` when the digest ladder has gone quiet. This is the autonomy design's [Delivery → Session-start line](../../../wiki/designs/agentm-autonomy.md) workhorse channel. It lives on **this** visible hook — not appended to the memory-recall hook, whose multi-KB always-load dump the host collapses into an unread `<persisted-output>` blob, so a briefing line there is emitted into context but never *seen*. The script self-resolves the vault + telemetry paths, honest-quiets when the ladder never ran, and anti-fatigues itself (a short cooldown + semantic signature) so `/clear`/resume in the same window doesn't repeat it. Own 2s budget, `|| true`-guarded — never blocks boot.
- **Leaves its plan block to the opening brief (agentm-vault plan 09).** The check runs first, before the plan lookup, so a registered brief costs no Python start here. While `project-brief-session-start` is registered in the user or project settings, this hook prints no plan block; that hook prints a tracker brief, or this block by running this hook with `AGENTM_PLAN_BLOCK_ONLY=1`, which prints the plan block and nothing after it. The observability line below still prints here.
- **Hard 500ms budget** for the plan lookup (and the nudge check), 2s for the session brief. `gtimeout`/`timeout` when installed; otherwise a built-in watchdog kills the call, since macOS has neither by default (2026-12-11, audit U36).
- **Fires on matcher `.*`** (every SessionStart — startup / resume / clear / compact). Idempotent: re-injecting the same block on resume is harmless (DC-8).
- **Output block — singleton** (4 lines, locked DC-7; emitted when zero named plans exist):

  ```
  [agentm] Project state for this repo lives in the vault, not in .harness/:
    PLAN.md:     <resolved path>
    progress.md: <resolved path>
  Read PLAN.md before answering plan-status questions or running /work or /release.
  ```

- **Output block — named-plan mode** (additive; emitted when ≥1 `PLAN-<name>.md` exists). Keeps the `[agentm] Project state` opening (the `--live` doctor probe asserts that substring), then lists every plan and the active binding:

  ```
  [agentm] Project state for this repo lives in the vault, not in .harness/:
  Named-plan mode - this repo has more than one active plan:
    PLAN.md                <resolved path>          (only if the unnamed singleton also exists)
    PLAN-foo.md            <resolved path>
    PLAN-bar.md            <resolved path>
  Active plan (.harness/active-plan -> foo): <resolved path>   (or "DANGLING - PLAN-foo.md not found" when unresolvable)
  Read the plan you own (or the .harness/active-plan one) before /work or /release.
  ```

## Antigravity equivalent

Not registered on `agy` by itself. [`project-brief-session-start`](../project-brief-session-start/hook.md#antigravity-equivalent) is, and it runs this hook as its fallback for the plan block. What registering this one would add is the observability line, which records that it was shown, so a session that only injects it into a model would use up the showing the operator is owed.

## Install

Universal — installs to `~/.claude/hooks/harness-context-session-start/` under `--scope user`; the installer merges `settings-fragment-bash.json` into `~/.claude/settings.json` and absolutizes the command to `bash ~/.claude/hooks/harness-context-session-start/harness-context-session-start.sh` (V4 #39 task 1). Never blocks session boot.
