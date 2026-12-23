# Auto-orchestration

Why the memory skills became a *push* surface instead of a *pull* one — and how the SessionStart briefing and the phase-boundary dispatches surface pending work without ever blocking a session or nagging. For the operator knobs, see [Tune auto-orchestration](Tune-Auto-Orchestration); for every config key, see [Auto-orchestration config](Auto-Orchestration-Config).

## The gap it closes

The memory skills — recall, reflect, the review queue — already did real work, but you had to *remember* to use them. Pending work piled up unseen: memories waiting for a judgment, sessions nobody reflected on. The skills sat there until you thought to ask.

Auto-orchestration closes that gap on two surfaces, and the *posture* is the whole point — it is plumbing and nudges, never an autonomous actor:

- **At session start**, a briefing tells you what needs attention — *"12 inbox entries to sort"* — in one tight block.
- **At the phase boundaries**, a finished `/work` session gets reflected and a finished `/release` refreshes the local main branch, without you running `reflect` by hand. The entry point is `phase_dispatch()` in [`scripts/harness_memory.py`](https://github.com/alexherrero/agentm/blob/main/scripts/harness_memory.py) (V5-5 / LC-3); the valid phases are locked in the `_BRIDGE_PHASES` frozenset in that same module. **Live since 2026-07-25** — crickets' `development-lifecycle` calls in through this bridge (see the Developer plugin note below). On Claude Code, session reflection also happens on every session through the Stop hook; on Antigravity, which has no Stop hook, this phase-dispatch call is the only session-completion reflect.

Every surface is non-blocking and graceful-skips on any failure, so a broken script never fails your session boot or wedges a phase. Cooldowns plus a "only fire when state has shifted since last shown" guard keep the briefing from nagging. And nothing is autonomous: the system proposes and nudges, but every adoption, every fork, every write outside the permeable boundary still waits for you.

## Trigger ownership (V5-5)

Each loop's *trigger* — the *when* — lives with the owner of that boundary; the *memory operations* and *cadence state* stay kernel-resident (two writers share the state file, and each writes it whole: `auto_orchestration.py` for the phase dispatch, and `agentmd hook session-start` for the briefing it showed). Three owners:

- **Kernel** — config/state core and all memory operations (reflect, index). Always agentm-resident.
- **Developer plugin** — the phase-boundary trigger, calling in through the `phase_dispatch()` bridge described [above](#the-gap-it-closes) rather than re-implementing the orchestration logic. The plugin that originally called it (`crickets/development-lifecycle`) was retired, and its replacement (`crickets/development-lifecycle`) went without a caller for a while — from the plugin's own retirement until `agentm_bridge.py`'s sixth verb, `phase-dispatch`, landed 2026-07-25 ([crickets PR #214](https://github.com/alexherrero/crickets/pull/214)). `work.md` now fires `post-work` after each task's commit; `release.md` fires `post-release` after the release lands.
- **PM plugin** (`crickets/github-projects`) — the session-start briefing trigger. The briefing is **currently kernel-resident and working** (the kernel `memory-recall-session-start` hook, which runs `agentmd hook session-start`); relocating it into the `github-projects` plugin is a planned optimization, staged as a concrete crickets-side plan (`PLAN-relocate-pm-briefing-trigger.md`, 2026-07-07) rather than executed. The failure mode there would only be non-relocation, not a broken briefing.

## The load-bearing design calls

- **The mechanism is hook/file-based and cross-host.** It extends the existing SessionStart hook plus file-based state and config — deliberately *not* the Anthropic Workflow SDK primitive, which is Claude-tier-gated and would lose Antigravity parity. The Workflow hybrid stays a post-V4 research follow-up.
- **Full scope shipped, nothing autonomous deferred.** The state + config core, the briefing, the SessionStart wiring and the phase-integration dispatch all landed. The idle chain and the two nudges shipped too, and retired with skill discovery on 2026-12-12: the watchlist they fed had no reviewer left.
- **Everything is harness-native.** The scripts, hooks, and phase wiring all live in `agentm` — there is no crickets crossover and no paired release; the push-surface ships entirely from the harness.
- **Stays out of the way.** Every surface exits clean on any failure, so a broken script never blocks a session or wedges a phase; cooldowns and the shifted-since-last-shown check guard notification fatigue.
- **The permeable boundary holds.** Every write outside the contract still waits for an operator gate.

## The named risk

**Notification fatigue** is the risk that only calibrates under real use. The cooldowns, the shifted-since-last-shown guard, and the operator-tunable thresholds are the mitigations, but the real acceptance gate is dogfooding on the operator's own vault — deterministic tests alone can't calibrate it. If a step proves too costly to auto-fire, it gets demoted to a SessionStart "you could run X" nudge.

## Related

- [Tune auto-orchestration](Tune-Auto-Orchestration) — the operator recipe for thresholds, cooldowns, and chain toggles.
- [Auto-orchestration config](Auto-Orchestration-Config) — the config-key and state-file reference.
- [Use auto-context in harness phases](Use-Auto-Context-In-Harness-Phases) — the phase-boundary pull surface this push-surface complements.
- [Orchestration and auto-detection](Orchestration-And-Auto-Detection) — where the memory hooks sit in the architecture.
