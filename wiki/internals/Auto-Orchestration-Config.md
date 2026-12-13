<!-- mode: reference -->
# Auto-orchestration config reference

Two files drive the memory push-surface. You tune the config at `<vault>/projects/agentm/desk/auto-orchestration-config.md`, where the AgentKV layout move (task 176 step 3, 2026-09-25) put it — the project root is never read for it (task 176 step 4 locked the root to five files, and the config lists aren't among them), and neither is the retired `<vault>/memory/` spelling the memory-root trims (agentm-vault plan 05) moved it out of before that. It holds toggles, thresholds, and cooldowns. The file is optional: with none, the defaults apply, and nothing writes one unasked. The `seed-config` command writes it with the defaults. Re-seeding never clobbers your edits. The system stores runtime state at `~/.local/state/agentm/auto-orchestration-state.json` — the engine state directory (`$AGENTM_STATE_DIR` overrides it; machine state left the vault in filing-v2 part 2a). This state holds last-fire-per-chain timestamps. It also holds the last-shown snapshot for the shifted-since-last-shown check. All keys live in `DEFAULT_CONFIG` in [`auto_orchestration.py`](https://github.com/alexherrero/agentm/blob/main/harness/skills/memory/scripts/auto_orchestration.py). See [Auto-orchestration](Auto-Orchestration) for the why. See [Tune auto-orchestration](Tune-Auto-Orchestration) to edit the config.

## ⚡ Quick Reference

| Question | Answer |
|---|---|
| Where is the operator config? | `<vault>/projects/agentm/desk/auto-orchestration-config.md` — optional, made by `seed-config`, operator-editable. The project root and the retired `<vault>/memory/` spelling are never read (task 176 locked the root to five files). |
| Where is the runtime state? | `~/.local/state/agentm/auto-orchestration-state.json` (engine state directory; `$AGENTM_STATE_DIR` overrides) — `last_fire` timestamps + `last_shown` snapshot. |
| Does a re-seed overwrite my edits? | No. `seed_config` is idempotent and never clobbers an existing file. |
| What are the three config groups? | Emission toggles · briefing thresholds · chain cooldowns. |
| What does the state file gate? | Cooldown windows (`should_fire(chain, now)`) and the shifted-since-last-shown briefing check. |
| Who writes the state file? | `auto_orchestration.py` alone — via `save_state()`. No other script in `orchestration_*.py` may call `save_state` directly (V5-5 single-writer invariant, LC-2; enforced by `verify-v4.sh` segment G). |
| Related pages | [Auto-orchestration](Auto-Orchestration), [Tune auto-orchestration](Tune-Auto-Orchestration) |

## Emission toggles

Each `enable_*` toggle turns one emission off entirely. A `false` value short-circuits that chain before any work. You set these with `true` or `false`.

| Key | Controls | Default |
|---|---|---|
| `enable_briefing` | the SessionStart pending-state briefing | `true` |
| `enable_phase_integration` | post-`/work` reflect + post-`/release` refresh of the local main branch | `true` |

## Briefing thresholds

These counts decide whether the SessionStart briefing reports a section. A signal surfaces only at or above its threshold.

| Key | Controls | Default |
|---|---|---|
| `inbox_threshold` | The `_inbox/*.md` count that triggers a briefing flag. Filing v2's write path retired `_inbox/` as a capture destination, so this still reads that directory and effectively sees nothing — it does not see the low-confidence filings (`filing_confidence: low`) that now live at their class directories instead | `10` |

`incubator_pending_threshold` retired with the idea incubator on 2026-11-03 — ideas are cards in `personal/ideas/` now, and `_idea-incubator/` is gone. A config file that still carries the key is read as before; nothing consults it.

## Retired keys

Skill discovery retired on 2026-12-12, and these keys with it: `enable_idle_chain`, `idle_chain_cooldown_hours`, `watchlist_high_threshold`, `enable_stale_promotion_nudge` and `stale_promotion_days`. The idle chain, the watchlist signal and the stale-promotion nudge are gone. The idea-ledger signal and its nudge (`idea_ledger_stale_months`, `promote_mention_threshold`, `enable_promote_suggest`) retired earlier, in agentm-vault part 13. A config file that still carries any of these keys is read as before; nothing consults them.

## Chain cooldowns

This is the minimum window in hours between fires of each chain. The `should_fire(chain, now)` check honors it. A non-positive value means "always eligible".

| Key | Controls | Default |
|---|---|---|
| `briefing_cooldown_hours` | min gap between SessionStart briefing emissions (chain `briefing`) | `8` |
| `phase_reflect_cooldown_hours` | min gap between post-`/work` reflects (chain `phase_reflect`) | `1` |

## State file shape

`auto_orchestration.py:save_state()` writes `<engine-state-dir>/auto-orchestration-state.json` exclusively (default `~/.local/state/agentm/`; `$AGENTM_STATE_DIR` overrides). This enforces the V5-5 LC-2 single-writer invariant. No other script writes this file directly. Sibling orchestration scripts call through `ao.save_state()` instead. The vault's git never carried it; since filing-v2 part 2a it lives in the engine state directory, its own git repo the runner commits on cadence. It holds JSON with two top-level objects.

| Field | Type | Meaning |
|---|---|---|
| `last_fire` | object | `{<chain>: <ISO-8601 timestamp>}` of the most recent fire per chain; read by `should_fire`. Chains: `briefing`, `phase_reflect`. An older file may still hold `idle_chain` or `phase_release`; nothing reads them. |
| `last_shown` | object | `{<signal>: <count>}` snapshot of the over-threshold signals the briefing last displayed; `state_shifted_since_last_shown` compares against it to suppress re-firing until a count changes. |

## Related

- [Auto-orchestration](Auto-Orchestration) explains what these knobs change. It shows why the surface never nags.
- [Tune auto-orchestration](Tune-Auto-Orchestration) provides the recipe for editing the config.
- [AgentMemory context payload](AgentMemory-Context-Payload) details the vault folder map. These files reference the `_inbox/`, `_meta/`, and `memory/` paths.
