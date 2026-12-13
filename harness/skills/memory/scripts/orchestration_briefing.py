#!/usr/bin/env python3
"""orchestration_briefing.py — the SessionStart pending-state briefing (V4 #23 task 3,
sub-item b).

Scans the vault for "things worth your attention" and emits a tight (1-3 line)
briefing block, but ONLY when something has shifted since it was last shown AND
the cooldown allows — the anti-fatigue guard from auto_orchestration.py. The
`memory-recall-session-start` hook appends this block to the SessionStart context
after the always-load recall.

Signals (each defensive — absent/empty/malformed source → 0, never raises):
  - inbox          : how many memories are waiting to be looked at (needs_review)

The skill-discovery signals (`watchlist_high`, `staged_adapt` and the
`stale_promoted` nudge) retired with skill discovery on 2026-12-12 (GH #840):
nothing files a watchlist entry any more, so they could only count leftovers.

The idea-ledger signal and the promote-suggest nudge read the hand-kept
`Ideas.md` and retired with it (agentm-vault part 13): the file is generated over
`personal/ideas/` now, and nothing nudges an idea toward collection. The
incubator signal (a count of `_idea-incubator/<slug>/` dirs) retired with the
incubator itself on 2026-11-03: ideas are cards, and that folder is gone.

Each signal surfaces only at/above its configured threshold. If nothing is over
threshold, the briefing is empty (and nothing is recorded/printed).

The observability digest-ladder deadman is NOT one of these signals: it lives on
the VISIBLE `harness-context-session-start` hook via `scripts/health/session_brief.py`
(the autonomy design's "Delivery → Session-start line"). #320 briefly rode a
`digest_stale_days` signal here too, but this whole block is tail-appended to the
memory-recall hook's multi-KB always-load dump, which the host collapses into an
unread `<persisted-output>` blob -- so the line was never seen. #321 moved the
deadman to the small-output visible hook; this block no longer carries it.

The whole thing is non-blocking by contract: any unexpected error is swallowed and
yields an empty briefing, so a SessionStart hook can `|| true` around it safely.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

# Bootstrap this directory before any sibling import: a foreign loader
# (crickets' bridges file-path-load memory-skill modules) has none of it on
# sys.path, and a bare sibling import only ever worked when the hooks ran the
# file as a script. Pinned by scripts/test_skill_modules_file_loadable.py.
import sys
from pathlib import Path
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
# sibling import (same scripts dir; Python puts the script dir on sys.path[0],
# and tests insert it explicitly)
import auto_orchestration as ao

_CHAIN = "briefing"
_SKIP_INBOX = {"_index.md", "readme.md", "_readme.md"}


# ── signal counters (each returns int; never raises) ────────────────────────
def count_inbox(vault: Path) -> int:
    """How many memories are waiting to be looked at.

    Filing v2 removed the staging directory: a capture lands in its class
    folder carrying `status: unfiled` or a low confidence stamp, and "what
    needs review" became a query rather than a place. This counted
    `memory/_inbox/*.md` until 2026-09-06, which has been zero since the
    directory went — a signal that could never fire, feeding a threshold that
    could never trip."""
    try:
        import needs_review
        return int(needs_review.summary(Path(vault)).get("total", 0))
    except Exception:
        return 0


# ── gather + render ─────────────────────────────────────────────────────────
def gather_signals(vault: Path, config: dict, now: datetime) -> dict:
    return {"inbox": count_inbox(vault)}


def _over_threshold(signals: dict, config: dict) -> dict:
    """Return only the signals that meet/exceed their configured threshold."""
    out = {}
    if signals["inbox"] >= int(config.get("inbox_threshold", 10)):
        out["inbox"] = signals["inbox"]
    return out


def build_briefing(signals: dict, config: dict) -> str:
    """Render the briefing block, or "" if nothing is over threshold."""
    active = _over_threshold(signals, config)
    if not active:
        return ""
    parts = []
    if "inbox" in active:
        parts.append(f"{active['inbox']} inbox entr{'y' if active['inbox'] == 1 else 'ies'} to sort")
    lines = ["# MemoryVault — pending"]
    for p in parts:
        lines.append(f"- {p}")
    return "\n".join(lines) + "\n"


def emit_briefing(vault: Path, now: datetime | None = None) -> str:
    """The hook entry point. Returns the briefing block to inject, or "".

    Honors: the enable_briefing toggle, the briefing cooldown, and the
    shifted-since-last-shown guard. On a real emission, records the fire +
    the shown snapshot so the next boot stays quiet until something changes.
    Swallows any unexpected error → "" (never blocks SessionStart)."""
    if now is None:
        now = datetime.now(timezone.utc)
    try:
        # No settings note is written here: the defaults apply without one, and
        # a briefing puts no file of its own into the vault. Seeding it at the
        # first session start put a note nobody had asked for into every new
        # vault (GH #1045). `auto_orchestration.py seed-config` makes the note
        # for whoever wants to tune the settings.
        config = ao.load_config(vault)
        if not config.get("enable_briefing", True):
            return ""
        state = ao.load_state(vault)
        # Gather BEFORE the cooldown gate: detecting "everything cleared" is
        # cooldown-independent bookkeeping, not an emission. The shifted-guard
        # compares the *over-threshold* snapshot, so a count wobbling below
        # threshold doesn't count as a change worth re-surfacing.
        signals = gather_signals(vault, config, now)
        active = _over_threshold(signals, config)
        # A snapshot written before a signal retired (the skill-discovery ones,
        # 2026-12-12) still names it. Compare only the signals gathered now, so
        # the retired key alone never reads as a change worth re-showing.
        shown = state.get("last_shown") or {}
        pruned = {k: v for k, v in shown.items() if k in signals}
        if pruned != shown:
            state["last_shown"] = pruned
        if not active:
            # Nothing pending right now. Record the cleared snapshot so a later
            # equal-count pile reads as a genuine shift instead of being
            # suppressed by a stale last_shown. This writes the *shown* snapshot
            # only (no fire → cooldown is not consumed), and only when there's a
            # stale snapshot to clear (avoids churning the state file every boot).
            if shown:
                ao.record_shown(state, {})
                ao.save_state(vault, state)
            return ""
        cooldown = float(config.get("briefing_cooldown_hours", 0) or 0)
        if not ao.should_fire(state, _CHAIN, now, cooldown):
            return ""
        if not ao.state_shifted_since_last_shown(state, active):
            return ""
        block = build_briefing(signals, config)
        if not block:
            return ""
        ao.record_fire(state, _CHAIN, now)
        ao.record_shown(state, active)
        ao.save_state(vault, state)
        return block
    except Exception:
        return ""


def _main(argv: list[str]) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="orchestration_briefing.py")
    parser.add_argument("--vault-path", default=None)
    args = parser.parse_args(argv[1:])
    try:
        vault = ao._resolve_vault_path(args.vault_path)
    except ValueError:
        return 0  # no vault → silent, non-blocking
    block = emit_briefing(vault)
    if block:
        # leading blank line so it separates cleanly from the recall block above
        print("\n" + block, end="")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(_main(sys.argv))
