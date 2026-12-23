#!/usr/bin/env python3
"""Tests for scripts/health/inbox_digest.py (PLAN-observability-console
task 2)."""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import inbox_digest as idg  # noqa: E402


def _make_rollup(path: Path, *, window_rows=(), day_rows=None, note_rows=None) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(
            """
            CREATE TABLE by_plan (plan TEXT PRIMARY KEY, cost_usd REAL NOT NULL, event_count INTEGER NOT NULL);
            CREATE TABLE by_task (plan TEXT NOT NULL, task TEXT NOT NULL, cost_usd REAL NOT NULL, event_count INTEGER NOT NULL, PRIMARY KEY (plan, task));
            CREATE TABLE by_model (model TEXT PRIMARY KEY, cost_usd REAL NOT NULL, event_count INTEGER NOT NULL);
            CREATE TABLE by_window (window_start TEXT PRIMARY KEY, cost_usd REAL NOT NULL, event_count INTEGER NOT NULL);
            """
        )
        if day_rows is not None:  # None: a rollup built before by_day existed
            conn.execute("CREATE TABLE by_day (day TEXT NOT NULL, kind TEXT NOT NULL, cost_usd REAL NOT NULL, "
                         "event_count INTEGER NOT NULL, PRIMARY KEY (day, kind))")
            for day, kind, cost in day_rows:
                conn.execute("INSERT INTO by_day VALUES (?, ?, ?, 1)", (day, kind, cost))
        if note_rows is not None:  # None: a rollup built before price_notes existed
            conn.execute("CREATE TABLE price_notes (day TEXT, reason TEXT, model TEXT, cost_usd REAL)")
            conn.executemany("INSERT INTO price_notes VALUES (?, ?, ?, ?)", note_rows)
        for ws, cost, count in window_rows:
            conn.execute("INSERT INTO by_window VALUES (?, ?, ?)", (ws, cost, count))
        conn.commit()
    finally:
        conn.close()


_NOW = datetime(2026, 7, 7, 12, 0, 0, tzinfo=timezone.utc)


class ComputeWindowSliceTests(unittest.TestCase):
    def test_includes_only_windows_within_lookback(self):
        rows = [
            {"window_start": "2026-07-07T10:00:00Z", "cost_usd": 1.0, "event_count": 1},  # in range (2h ago)
            {"window_start": "2026-07-01T00:00:00Z", "cost_usd": 99.0, "event_count": 9},  # out of range
        ]
        s = idg.compute_window_slice(rows, now=_NOW, lookback_seconds=86400)
        self.assertAlmostEqual(s["cost_usd"], 1.0, places=6)
        self.assertEqual(s["event_count"], 1)
        self.assertEqual(s["window_count"], 1)

    def test_malformed_timestamp_is_skipped(self):
        rows = [{"window_start": "not-a-date", "cost_usd": 5.0, "event_count": 1}]
        s = idg.compute_window_slice(rows, now=_NOW, lookback_seconds=86400)
        self.assertEqual(s["cost_usd"], 0.0)

    def test_empty_rows_yields_zero(self):
        s = idg.compute_window_slice([], now=_NOW, lookback_seconds=86400)
        self.assertEqual(s, {"cost_usd": 0.0, "event_count": 0, "window_count": 0})


class SubagentShareTests(unittest.TestCase):
    ROWS = [
        {"day": "2026-07-06", "kind": "main", "cost_usd": 90.0},
        {"day": "2026-07-06", "kind": "subagent", "cost_usd": 10.0},
        {"day": "2026-06-01", "kind": "main", "cost_usd": 1000.0},  # outside a week
    ]

    def test_share_is_subagent_over_total_within_the_lookback(self):
        s = idg.compute_subagent_share(self.ROWS, now=_NOW, lookback_seconds=7 * 86400)
        self.assertAlmostEqual(s["share"], 0.10)
        self.assertEqual((s["days"], s["first_day"]), (1, "2026-07-06"))

    def test_no_captured_days_is_none_not_zero(self):
        s = idg.compute_subagent_share([], now=_NOW, lookback_seconds=86400)
        self.assertIsNone(s["share"])

    def test_the_weekly_digest_shows_the_share_and_its_coverage(self):
        with tempfile.TemporaryDirectory() as td:
            db, vault = Path(td) / "r.db", Path(td) / "vault"
            vault.mkdir()
            _make_rollup(db, window_rows=[("2026-07-07T10:00:00Z", 100.0, 4)],
                         day_rows=[("2026-07-06", "main", 90.0), ("2026-07-06", "subagent", 10.0)])
            target = idg.run_digest("weekly", db, vault, now=_NOW, history_path=Path(td) / "h.jsonl")
            text = target.read_text(encoding="utf-8")
        self.assertIn("Sub-agent share: 10.0% ($10.00 of $100.00 captured; 1 day(s) from 2026-07-06", text)

    def test_a_rollup_without_by_day_says_not_captured_yet(self):
        with tempfile.TemporaryDirectory() as td:
            db, vault = Path(td) / "r.db", Path(td) / "vault"
            vault.mkdir()
            _make_rollup(db, window_rows=[("2026-07-07T10:00:00Z", 5.0, 1)])
            target = idg.run_digest("weekly", db, vault, now=_NOW, history_path=Path(td) / "h.jsonl")
            text = target.read_text(encoding="utf-8")
        self.assertIn("Sub-agent share: not captured yet", text)

    def test_the_monthly_digest_shows_the_share_too(self):
        with tempfile.TemporaryDirectory() as td:
            db, vault = Path(td) / "r.db", Path(td) / "vault"
            vault.mkdir()
            _make_rollup(db, window_rows=[("2026-07-07T10:00:00Z", 100.0, 4)],
                         day_rows=[("2026-07-06", "main", 75.0), ("2026-07-06", "subagent", 25.0)])
            target = idg.run_digest("monthly", db, vault, now=_NOW, history_path=Path(td) / "h.jsonl")
            text = target.read_text(encoding="utf-8")
        self.assertIn("Sub-agent share: 25.0%", text)
        self.assertIn("Total spend, last 30 days: $100.0000", text)


class DigestHistoryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.history_path = self.tmp / "digest-history.jsonl"

    def tearDown(self):
        self._tmp.cleanup()

    def test_append_then_read_back(self):
        idg.append_digest_history("daily", {"cost_usd": 1.5, "event_count": 2, "window_count": 1}, now=_NOW, history_path=self.history_path)
        rows = idg.read_all_history(self.history_path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["cadence"], "daily")
        self.assertEqual(rows[0]["date"], "2026-07-07")

    def test_same_day_same_cadence_is_idempotent(self):
        idg.append_digest_history("daily", {"cost_usd": 1.0, "event_count": 1, "window_count": 1}, now=_NOW, history_path=self.history_path)
        idg.append_digest_history("daily", {"cost_usd": 999.0, "event_count": 999, "window_count": 999}, now=_NOW, history_path=self.history_path)
        rows = idg.read_all_history(self.history_path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["cost_usd"], 1.0)  # first write wins, no duplicate/overwrite

    def test_different_cadences_same_day_both_recorded(self):
        idg.append_digest_history("daily", {"cost_usd": 1.0, "event_count": 1, "window_count": 1}, now=_NOW, history_path=self.history_path)
        idg.append_digest_history("weekly", {"cost_usd": 5.0, "event_count": 3, "window_count": 2}, now=_NOW, history_path=self.history_path)
        rows = idg.read_all_history(self.history_path)
        self.assertEqual(len(rows), 2)

    def test_read_recent_history_filters_by_lookback(self):
        old_row = {"cadence": "daily", "date": "2026-06-01", "ts": "2026-06-01T00:00:00+00:00", "cost_usd": 1.0, "event_count": 1, "window_count": 1}
        import json
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        self.history_path.write_text(json.dumps(old_row) + "\n", encoding="utf-8")
        idg.append_digest_history("daily", {"cost_usd": 2.0, "event_count": 1, "window_count": 1}, now=_NOW, history_path=self.history_path)
        recent = idg.read_recent_history(self.history_path, now=_NOW, lookback_seconds=30 * 86400)
        self.assertEqual(len(recent), 1)
        self.assertEqual(recent[0]["cost_usd"], 2.0)


class RenderDigestBodyTests(unittest.TestCase):
    def test_daily_body_shows_slice_figures(self):
        body = idg.render_digest_body("daily", {"cost_usd": 3.5, "event_count": 4, "window_count": 2}, now=_NOW)
        self.assertIn("$3.5000", body)
        self.assertIn("(list prices)", body)
        self.assertIn("4", body)

    def test_body_includes_unpriced_models_when_present(self):
        body = idg.render_digest_body(
            "daily",
            {"cost_usd": 1.0, "event_count": 2, "window_count": 1},
            now=_NOW,
            unpriced_models=[{"model": "claude-opus-future", "total_tokens": 1200, "event_count": 3}],
        )
        self.assertIn("Unpriced models: claude-opus-future (1,200 tok / 3 sess)", body)

    def test_monthly_body_shows_trend_table(self):
        trend = [
            {"date": "2026-07-01", "cadence": "daily", "cost_usd": 1.0, "event_count": 1},
            {"date": "2026-07-02", "cadence": "daily", "cost_usd": 2.0, "event_count": 1},
        ]
        # F3: the total is a disjoint by_window slice, independent of the
        # trend rows shown above it -- passed in separately, deliberately
        # NOT 3.0 (what naively summing the trend rows would give), so this
        # test would fail if the total ever silently reverted to that sum.
        total_slice = {"cost_usd": 9.0, "event_count": 5, "window_count": 3}
        body = idg.render_digest_body("monthly", None, now=_NOW, trend_rows=trend, total_slice=total_slice)
        self.assertIn("2026-07-01", body)
        self.assertIn("2026-07-02", body)
        self.assertIn("$9.0000", body)
        self.assertNotIn("$3.0000", body)

    def test_monthly_body_with_no_history_is_graceful(self):
        zero_slice = {"cost_usd": 0.0, "event_count": 0, "window_count": 0}
        body = idg.render_digest_body("monthly", None, now=_NOW, trend_rows=[], total_slice=zero_slice)
        self.assertIn("No digest history recorded yet", body)


class WriteDigestNoteTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.vault = self.tmp / "vault"
        self.vault.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def test_writes_note_with_expected_frontmatter(self):
        target = idg.write_digest_note(self.vault, "daily", "body text\n", now=_NOW)
        self.assertIsNotNone(target)
        self.assertEqual(target.parent, self.vault / "diagnostics/digests")
        content = target.read_text(encoding="utf-8")
        self.assertIn("kind: brief", content)
        self.assertIn("status: active", content)
        self.assertIn("digest_cadence: daily", content)
        self.assertIn("body text", content)

    def test_same_day_rerun_does_not_duplicate(self):
        t1 = idg.write_digest_note(self.vault, "daily", "first\n", now=_NOW)
        t2 = idg.write_digest_note(self.vault, "daily", "second\n", now=_NOW)
        self.assertEqual(t1, t2)
        files = list((self.vault / "diagnostics/digests").glob("*digest*daily*.md"))
        self.assertEqual(len(files), 1)
        self.assertIn("first", files[0].read_text(encoding="utf-8"))  # not overwritten
        rows = self._history().read_rows(self.vault / "diagnostics/digests")
        self.assertEqual([r["body"] for r in rows], ["first\n"], "the rerun added a second row")

    def _history(self):
        return idg._report_history()

    def test_a_cadence_keeps_one_page_and_a_row_per_day(self):
        # Task 201: a digest is one page per cadence, rewritten in place. What
        # the earlier ones said is a row each in history.jsonl.
        folder = self.vault / "diagnostics/digests"
        idg.write_digest_note(self.vault, "weekly", "week one\n", now=_NOW)
        page = idg.write_digest_note(self.vault, "weekly", "week two\n", now=_NOW + timedelta(days=7))
        idg.write_digest_note(self.vault, "monthly", "the month\n", now=_NOW + timedelta(days=7))
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ["history.jsonl", "latest_digest_monthly.md", "latest_digest_weekly.md"])
        text = page.read_text(encoding="utf-8")
        self.assertIn("week two", text)
        self.assertNotIn("week one", text)
        self.assertIn("digest_date: 2026-07-14\n", text)
        self.assertIn("slug: latest_digest_weekly\n", text)
        rh = self._history()
        weekly = rh.read_rows(folder, "digest-weekly")
        self.assertEqual([(r["date"], r["body"]) for r in weekly],
                         [("2026-07-07", "week one\n"), ("2026-07-14", "week two\n")])
        self.assertEqual([r["body"] for r in rh.read_rows(folder, "digest-monthly")], ["the month\n"])

    def test_the_backfill_copies_dated_digests_into_the_history_and_changes_none(self):
        folder = self.vault / "diagnostics/digests"
        folder.mkdir(parents=True)
        old = "---\nkind: brief\nstatus: active\nslug: 20260601-digest-3day\n---\n\n# Observability digest\n- Spend: $1.0000\n"
        (folder / "20260601-digest-3day.md").write_text(old, encoding="utf-8")
        (folder / "20260602-digest-weekly.md").write_text("no header\n", encoding="utf-8")
        (folder / "20260717-park-myplan.md").write_text("# Run parked\n", encoding="utf-8")
        self.assertEqual(idg.backfill_history(self.vault), (2, 2))
        self.assertEqual(idg.backfill_history(self.vault), (0, 2))
        rows = self._history().read_rows(folder)
        self.assertEqual([(r["report"], r["date"]) for r in rows],
                         [("digest-3day", "2026-06-01"), ("digest-weekly", "2026-06-02")])
        self.assertEqual(rows[0]["body"], "# Observability digest\n- Spend: $1.0000\n")
        self.assertEqual(rows[0]["backfilled_from"], "20260601-digest-3day.md")
        self.assertEqual(rows[1]["body"], "no header\n")
        self.assertEqual((folder / "20260601-digest-3day.md").read_text(encoding="utf-8"), old)

    def test_missing_vault_is_a_clean_noop(self):
        target = idg.write_digest_note(self.tmp / "no-such-vault", "daily", "x", now=_NOW)
        self.assertIsNone(target)

    def test_empty_vault_path_is_a_clean_noop_not_cwd(self):
        # 2026-07-17 finding: an unset $MEMORY_VAULT_PATH upstream expands to
        # "" -- Path("") resolves to cwd, which always "is a directory", so a
        # bare .is_dir() check would silently treat cwd as the vault and
        # write a real note there instead of correctly no-op'ing.
        target = idg.write_digest_note("", "daily", "x", now=_NOW)
        self.assertIsNone(target)

    def test_slug_naming_convention(self):
        # One page per cadence since task 201: the slug no longer carries a date.
        self.assertEqual(idg.digest_slug("weekly", _NOW), "latest_digest_weekly")
        self.assertEqual(idg.digest_slug("weekly"), "latest_digest_weekly")


class RunDigestEndToEndTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.vault = self.tmp / "vault"
        self.vault.mkdir()
        self.db_path = self.tmp / "rollup.db"
        self.history_path = self.tmp / "digest-history.jsonl"

    def tearDown(self):
        self._tmp.cleanup()

    def test_daily_cadence_end_to_end(self):
        _make_rollup(self.db_path, window_rows=[("2026-07-07T10:00:00Z", 2.0, 1)])
        target = idg.run_digest("daily", self.db_path, self.vault, now=_NOW, history_path=self.history_path)
        self.assertIsNotNone(target)
        self.assertIn("$2.0000", target.read_text(encoding="utf-8"))
        history = idg.read_all_history(self.history_path)
        self.assertEqual(len(history), 1)

    def test_monthly_cadence_shows_the_history_trend_even_with_an_empty_rollup(self):
        idg.append_digest_history("daily", {"cost_usd": 1.0, "event_count": 1, "window_count": 1}, now=_NOW, history_path=self.history_path)
        _make_rollup(self.db_path)  # empty rollup -- the trend table still comes from history, not rollup
        target = idg.run_digest("monthly", self.db_path, self.vault, now=_NOW, history_path=self.history_path)
        content = target.read_text(encoding="utf-8")
        self.assertIn("$1.0000", content)  # the daily trend row
        self.assertIn("Total spend, last 30 days: $0.0000", content)  # disjoint total, empty rollup -> zero

    def test_monthly_total_does_not_multiply_across_overlapping_cadences(self):
        # F3 regression: one real 5h window's spend, recorded into the
        # history ledger by all three shorter cadences on the same day (as
        # genuinely happens in production -- daily/3day/weekly all fire and
        # all see the same underlying window). The old code summed all three
        # history rows for a monthly total of $30; the fix re-slices
        # by_window directly, so the total must read the true $10 once.
        _make_rollup(self.db_path, window_rows=[("2026-07-07T10:00:00Z", 10.0, 4)])
        for cadence in ("daily", "3day", "weekly"):
            idg.append_digest_history(cadence, {"cost_usd": 10.0, "event_count": 4, "window_count": 1}, now=_NOW, history_path=self.history_path)
        target = idg.run_digest("monthly", self.db_path, self.vault, now=_NOW, history_path=self.history_path)
        content = target.read_text(encoding="utf-8")
        self.assertIn("Total spend, last 30 days: $10.0000", content)
        self.assertIn("list prices", content)
        self.assertNotIn("$30.0000", content)

    def test_the_digest_says_why_its_total_stepped_up(self):
        notes = [("2026-07-01", "priced-later", "claude-new", 100.0),
                 ("2026-07-05", "hour-long-cache", "", 0.0),
                 ("2026-07-05", "priced-later", "claude-new", 2.5), ("2026-07-06", "priced-later", "claude-new", 4.0),
                 ("2026-07-06", "priced-later", "claude-other", 1.0)]
        _make_rollup(self.db_path, window_rows=[("2026-07-07T10:00:00Z", 9.0, 4)], note_rows=notes)
        content = idg.run_digest("3day", self.db_path, self.vault, now=_NOW,
                                 history_path=self.history_path).read_text(encoding="utf-8")
        self.assertIn("- Totals step up: $7.50 was first recorded at $0, before its model had a price "
                      "(claude-new $6.50, claude-other $1.00)", content)
        self.assertIn("- Totals step up from 2026-07-05: hour-long cache writes now count at twice", content)
        # The monthly page covers the first day too.
        content = idg.run_digest("monthly", self.db_path, self.vault, now=_NOW,
                                 history_path=self.history_path).read_text(encoding="utf-8")
        self.assertIn("$107.50 was first recorded at $0", content)

    def test_no_step_up_is_mentioned_outside_its_days_or_on_an_older_rollup(self):
        for notes in (None, [("2026-07-01", "hour-long-cache", "", 0.0), ("2026-07-01", "priced-later", "m", 1.0)]):
            self.db_path.unlink(missing_ok=True)
            _make_rollup(self.db_path, window_rows=[("2026-07-07T10:00:00Z", 9.0, 4)], note_rows=notes)
            content = idg.run_digest("3day", self.db_path, self.vault, now=_NOW,
                                     history_path=self.history_path).read_text(encoding="utf-8")
            self.assertNotIn("step up", content)

    def test_missing_rollup_is_a_clean_noop(self):
        target = idg.run_digest("daily", self.tmp / "nope.db", self.vault, now=_NOW, history_path=self.history_path)
        self.assertIsNone(target)

    def test_an_empty_window_writes_no_note_and_no_history(self):
        # agentm-vault plan 04: a digest that would say "$0 · 0 events" is
        # never written. Only the out-of-range window exists, so the 3-day
        # slice at _NOW is empty.
        _make_rollup(self.db_path, window_rows=[("2026-06-01T10:00:00Z", 4.0, 2)])
        for cadence in ("daily", "3day", "weekly"):
            self.assertIsNone(idg.run_digest(cadence, self.db_path, self.vault, now=_NOW,
                                             history_path=self.history_path), cadence)
        self.assertFalse((self.vault / "diagnostics/digests").exists()
                         and list((self.vault / "diagnostics/digests").glob("*.md")))
        self.assertEqual(idg.read_all_history(self.history_path), [])

    def test_an_empty_month_with_no_history_writes_no_monthly_note(self):
        _make_rollup(self.db_path, window_rows=[])
        self.assertIsNone(idg.run_digest("monthly", self.db_path, self.vault, now=_NOW,
                                         history_path=self.history_path))

    def test_events_without_spend_still_write(self):
        # Zero dollars is not nothing when something happened.
        _make_rollup(self.db_path, window_rows=[("2026-07-07T10:00:00Z", 0.0, 3)])
        target = idg.run_digest("daily", self.db_path, self.vault, now=_NOW, history_path=self.history_path)
        self.assertIsNotNone(target)
        self.assertIn("- Events: 3", target.read_text(encoding="utf-8"))


class MainCliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.vault = self.tmp / "vault"
        self.vault.mkdir()
        self.db_path = self.tmp / "rollup.db"
        # An hour before the real clock: the CLI takes no `now`, and an empty
        # window writes no note (agentm-vault plan 04).
        recent = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        _make_rollup(self.db_path, window_rows=[(recent, 1.0, 1)])

    def tearDown(self):
        self._tmp.cleanup()

    def test_main_writes_a_note(self):
        rc = idg.main([
            "--cadence", "daily", "--db-path", str(self.db_path), "--vault-path", str(self.vault),
            "--history-path", str(self.tmp / "hist.jsonl"),
        ])
        self.assertEqual(rc, 0)
        self.assertTrue(list((self.vault / "diagnostics/digests").glob("*.md")))


if __name__ == "__main__":
    unittest.main()
