#!/usr/bin/env python3
"""Unit tests for harness/skills/memory/scripts/orchestration_briefing.py (V4 #23 task 3).

Covers the pending-state signal (the needs-review count, defensive), the
retired signals staying retired, the threshold + render logic, and the `emit_briefing` gating (enable toggle + cooldown +
shifted-since-last-shown + never-raises).

Run: python3 scripts/test_orchestration_briefing.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_SKILL_SCRIPTS = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
if str(_SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SKILL_SCRIPTS))

import auto_orchestration as ao  # noqa: E402
import orchestration_briefing as ob  # noqa: E402

_NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)


def _waiting(vault: Path, cls: str, name: str, line: str) -> None:
    """A memory in its class folder, carrying whatever makes it wait."""
    d = vault / "memory" / cls
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(f"---\nkind: reference\n{line}\n---\n\nbody\n", encoding="utf-8")


def _pile(vault: Path, n: int, start: int = 0) -> None:
    """`n` memories waiting for a judgment: the briefing's one signal."""
    for i in range(start, start + n):
        _waiting(vault, "semantic", f"w{i}.md", "status: unfiled")


def _inbox_entry(vault: Path, name: str) -> None:
    d = vault / "memory" / "_inbox"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text("x", encoding="utf-8")


class TestCounters(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_inbox_empty_vault_is_zero(self) -> None:
        self.assertEqual(ob.count_inbox(self.vault), 0)

    def test_inbox_counts_the_review_queue(self) -> None:
        # Filing v2 removed the staging directory; the signal is now how many
        # memories are waiting for a judgment, wherever they were filed.
        _waiting(self.vault, "semantic", "a.md", "status: unfiled")
        _waiting(self.vault, "procedural", "b.md", "filing_confidence: low")
        _waiting(self.vault, "semantic", "settled.md", "status: active")  # not waiting
        self.assertEqual(ob.count_inbox(self.vault), 2)

    def test_inbox_does_not_count_a_staging_directory(self) -> None:
        # The retired `memory/_inbox/` is not the signal any more. A vault
        # that still has one contributes nothing on its own.
        d = self.vault / "memory" / "_inbox"
        d.mkdir(parents=True, exist_ok=True)
        (d / "a.md").write_text("---\nstatus: unfiled\n---\n\nx\n", encoding="utf-8")
        self.assertEqual(ob.count_inbox(self.vault), 0)

    def test_inbox_agrees_with_the_console(self) -> None:
        # Two implementations of one signal; they must not drift apart again.
        import importlib.util
        _waiting(self.vault, "semantic", "a.md", "status: unfiled")
        spec = importlib.util.spec_from_file_location(
            "console_for_count",
            Path(__file__).resolve().parent.parent / "harness" / "skills" / "console" / "scripts" / "console.py")
        console = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(console)
        self.assertEqual(ob.count_inbox(self.vault), console.count_inbox(self.vault))

    def test_no_signal_counts_skill_discovery_leftovers(self) -> None:
        # Skill discovery retired on 2026-12-12 (GH #840). Watchlist entries
        # and staged candidates of every shape the three signals counted raise
        # nothing, the counters are gone, and so are their settings.
        wl = self.vault / "projects" / "agentm" / "_skill-watchlist" / "src"
        wl.mkdir(parents=True)
        (wl / "high.md").write_text("---\nstatus: pending-review\nevaluator_classification: HIGH\n---\nb\n", encoding="utf-8")
        (wl / "old.md").write_text("---\nstatus: promoted\npromoted_at: 2020-01-01T00:00:00Z\n---\nb\n", encoding="utf-8")
        import engine_state
        staged = engine_state.engine_state_dir() / "skill-discovery-cache" / "adapt-state" / "src"
        staged.mkdir(parents=True)
        (staged / "p1.json").write_text("{}", encoding="utf-8")
        sig = ob.gather_signals(self.vault, dict(ao.DEFAULT_CONFIG), _NOW)
        self.assertEqual(sig, {"inbox": 0})
        for gone in ("count_watchlist_high_pending", "count_staged_adapt", "count_stale_promoted"):
            self.assertFalse(hasattr(ob, gone), gone)
        for key in ("watchlist_high_threshold", "enable_idle_chain", "idle_chain_cooldown_hours",
                    "enable_stale_promotion_nudge", "stale_promotion_days"):
            self.assertNotIn(key, ao.DEFAULT_CONFIG)
        self.assertEqual(ob.build_briefing(sig, dict(ao.DEFAULT_CONFIG)), "")

    def test_no_signal_counts_a_leftover_incubator(self) -> None:
        # The incubator retired on 2026-11-03 (ideas are cards in
        # personal/ideas/). A leftover `_idea-incubator/<slug>/` dir raises no
        # signal and puts no line in the briefing.
        (self.vault / "_idea-incubator" / "idea-one").mkdir(parents=True)
        sig = ob.gather_signals(self.vault, dict(ao.DEFAULT_CONFIG), _NOW)
        self.assertNotIn("incubator", sig)
        self.assertFalse(hasattr(ob, "count_incubator_pending"))
        self.assertNotIn("incubator_pending_threshold", ao.DEFAULT_CONFIG)
        self.assertNotIn("incubator", ob.build_briefing(sig, dict(ao.DEFAULT_CONFIG)))

    def test_no_signal_reads_the_hand_kept_ideas_ledger(self) -> None:
        # The idea-ledger signal and the promote-suggest nudge retired with the
        # hand-kept Ideas.md (agentm-vault part 13). A ledger in the old shape —
        # stale, and one title three times — raises neither.
        ideas = self.vault / "Ideas.md"
        ideas.write_text(
            "# Ideas\n\n"
            "## 2020-01-01: Recurring idea\nb\n\n## 2020-02-01: Recurring idea\nb\n\n"
            "## 2020-03-01: Recurring idea\nb\n",
            encoding="utf-8",
        )
        os.environ["IDEAS_SURFACE_PATH"] = str(ideas)
        try:
            sig = ob.gather_signals(self.vault, dict(ao.DEFAULT_CONFIG), _NOW)
        finally:
            del os.environ["IDEAS_SURFACE_PATH"]
        self.assertNotIn("idea_ledger", sig)
        self.assertNotIn("promote_suggest", sig)
        self.assertFalse(hasattr(ob, "count_idea_ledger_stale"))
        self.assertFalse(hasattr(ob, "count_promote_suggest"))

class TestRender(unittest.TestCase):
    def _cfg(self, **over):
        c = dict(ao.DEFAULT_CONFIG)
        c.update(over)
        return c

    def test_nothing_over_threshold_is_empty(self) -> None:
        self.assertEqual(ob.build_briefing({"inbox": 0}, self._cfg()), "")

    def test_renders_active_signals(self) -> None:
        out = ob.build_briefing({"inbox": 12}, self._cfg())
        self.assertIn("MemoryVault — pending", out)
        self.assertIn("12 inbox entries", out)

    def test_inbox_below_threshold_suppressed(self) -> None:
        self.assertEqual(ob.build_briefing({"inbox": 5}, self._cfg(inbox_threshold=10)), "")

    def test_singular_plural(self) -> None:
        out = ob.build_briefing({"inbox": 1}, self._cfg(inbox_threshold=1))
        self.assertIn("1 inbox entry to sort", out)


class TestEmit(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)
        # one over-threshold signal so a briefing is warranted
        _pile(self.vault, 10)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_emits_when_warranted_and_records_state(self) -> None:
        out = ob.emit_briefing(self.vault, _NOW)
        self.assertIn("10 inbox entries", out)
        st = ao.load_state(self.vault)
        self.assertIn("briefing", st["last_fire"])
        self.assertEqual(st["last_shown"], {"inbox": 10})

    def test_emit_writes_no_settings_note_into_the_vault(self) -> None:
        # A briefing reads the vault; it puts no file of its own there. The
        # settings work on their defaults with no note (GH #1045), and
        # `seed-config` makes the note for whoever wants one.
        self.assertFalse(ao.config_path(self.vault).exists())
        before = sorted(str(f.relative_to(self.vault)) for f in self.vault.rglob("*"))
        out = ob.emit_briefing(self.vault, _NOW)
        self.assertIn("10 inbox entries", out)  # it ran, on the defaults
        self.assertFalse(ao.config_path(self.vault).exists())
        self.assertEqual(sorted(str(f.relative_to(self.vault)) for f in self.vault.rglob("*")), before)

    def test_second_call_unchanged_is_silent(self) -> None:
        first = ob.emit_briefing(self.vault, _NOW)
        self.assertTrue(first)
        # cooldown=8h default; even past cooldown, unchanged state → silent
        later = _NOW + timedelta(hours=24)
        self.assertEqual(ob.emit_briefing(self.vault, later), "")

    def test_resurfaces_when_state_shifts(self) -> None:
        ob.emit_briefing(self.vault, _NOW)
        _pile(self.vault, 1, start=10)  # now 11
        later = _NOW + timedelta(hours=24)  # past cooldown
        out = ob.emit_briefing(self.vault, later)
        self.assertIn("11 inbox entries", out)

    def test_clear_then_refill_resurfaces(self) -> None:
        # Adversarial #1 (clear-refill suppression): after a pile fully clears,
        # the cleared snapshot must be recorded so a later *equal-count* pile
        # reads as a genuine shift instead of being suppressed forever.
        first = ob.emit_briefing(self.vault, _NOW)
        self.assertIn("10 inbox entries", first)
        # operator clears the pile; the clearing session fires even within the
        # cooldown window (recording the clear is cooldown-independent)
        for p in (self.vault / "memory" / "semantic").glob("w*.md"):
            p.unlink()
        cleared = ob.emit_briefing(self.vault, _NOW + timedelta(hours=1))
        self.assertEqual(cleared, "")
        self.assertEqual(ao.load_state(self.vault)["last_shown"], {})  # snapshot reset
        # a fresh, unrelated equal-count pile builds up → must resurface
        _pile(self.vault, 10, start=20)  # back to 10
        out = ob.emit_briefing(self.vault, _NOW + timedelta(hours=24))  # past cooldown
        self.assertIn("10 inbox entries", out)

    def test_clear_snapshot_not_rewritten_when_already_empty(self) -> None:
        # The clear-recording must not churn the state file every boot: with an
        # already-empty last_shown and nothing pending, emit writes no state.
        empty = Path(tempfile.mkdtemp())
        try:
            self.assertEqual(ob.emit_briefing(empty, _NOW), "")
            self.assertFalse(ao.state_path(empty).exists())  # no needless write
        finally:
            import shutil
            shutil.rmtree(empty, ignore_errors=True)

    def test_a_retired_signal_in_an_old_snapshot_does_not_reshow(self) -> None:
        # A snapshot written before skill discovery retired (GH #840) still
        # names its signals. With the inbox unchanged, the retired key alone is
        # not a change: the briefing stays quiet past the cooldown.
        ao.save_state(self.vault, {"last_fire": {"briefing": (_NOW - timedelta(hours=24)).isoformat()},
                                   "last_shown": {"inbox": 10, "watchlist_high": 1, "staged_adapt": 187}})
        self.assertEqual(ob.emit_briefing(self.vault, _NOW), "")

    def test_a_snapshot_of_only_retired_signals_is_cleared(self) -> None:
        empty = Path(tempfile.mkdtemp())
        try:
            ao.save_state(empty, {"last_shown": {"staged_adapt": 187}})
            self.assertEqual(ob.emit_briefing(empty, _NOW), "")
            self.assertEqual(ao.load_state(empty)["last_shown"], {})
        finally:
            import shutil
            shutil.rmtree(empty, ignore_errors=True)

    def test_cooldown_blocks_within_window(self) -> None:
        ob.emit_briefing(self.vault, _NOW)
        _pile(self.vault, 1, start=10)  # changed
        soon = _NOW + timedelta(hours=2)  # within 8h cooldown
        self.assertEqual(ob.emit_briefing(self.vault, soon), "")

    def test_a_config_still_carrying_the_retired_keys_loads(self) -> None:
        # An operator's config seeded before agentm-vault part 13 carries the
        # three idea keys. They are ignored, and everything else still reads.
        ao.seed_config(self.vault)
        p = ao.config_path(self.vault)
        p.write_text(p.read_text(encoding="utf-8").replace(
            "inbox_threshold = 10",
            "inbox_threshold = 7\nenable_promote_suggest = false\n"
            "idea_ledger_stale_months = 6\npromote_mention_threshold = 3"), encoding="utf-8")
        cfg = ao.load_config(self.vault)
        self.assertEqual(cfg["inbox_threshold"], 7)
        for retired in ("enable_promote_suggest", "idea_ledger_stale_months", "promote_mention_threshold"):
            self.assertNotIn(retired, cfg)

    def test_a_config_still_carrying_the_skill_discovery_keys_loads(self) -> None:
        # A settings note seeded before 2026-12-12 carries the skill-discovery
        # keys (GH #840). They are ignored, and everything else still reads.
        ao.seed_config(self.vault)
        p = ao.config_path(self.vault)
        p.write_text(p.read_text(encoding="utf-8").replace(
            "inbox_threshold = 10",
            "inbox_threshold = 7\nenable_idle_chain = true\nidle_chain_cooldown_hours = 24\n"
            "watchlist_high_threshold = 1\nenable_stale_promotion_nudge = true\nstale_promotion_days = 30"),
            encoding="utf-8")
        cfg = ao.load_config(self.vault)
        self.assertEqual(cfg["inbox_threshold"], 7)
        for retired in ("enable_idle_chain", "idle_chain_cooldown_hours", "watchlist_high_threshold",
                        "enable_stale_promotion_nudge", "stale_promotion_days"):
            self.assertNotIn(retired, cfg)

    def test_disabled_is_silent(self) -> None:
        ao.seed_config(self.vault)
        p = ao.config_path(self.vault)
        p.write_text(p.read_text(encoding="utf-8").replace("enable_briefing = true", "enable_briefing = false"), encoding="utf-8")
        self.assertEqual(ob.emit_briefing(self.vault, _NOW), "")

    def test_nothing_pending_is_silent(self) -> None:
        empty = Path(tempfile.mkdtemp())
        try:
            self.assertEqual(ob.emit_briefing(empty, _NOW), "")
        finally:
            import shutil
            shutil.rmtree(empty, ignore_errors=True)


# Every test in this module gets its own engine state dir. Without it a hand
# run shares one directory across the file and reads what the last test left
# (PLAN-source-and-hygiene, task 3); the battery's runner hid that from CI.
# The path insert is here rather than assumed: a hand run reaches this module
# as `scripts.<name>`, which puts the repo root on the path and not `scripts/`.
import os.path as _osp  # noqa: E402
import sys as _sys  # noqa: E402

if _osp.dirname(_osp.abspath(__file__)) not in _sys.path:
    _sys.path.insert(0, _osp.dirname(_osp.abspath(__file__)))
from engine_state_isolation import isolate_module  # noqa: E402

isolate_module(globals())


if __name__ == "__main__":
    unittest.main()
