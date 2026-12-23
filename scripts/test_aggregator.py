#!/usr/bin/env python3
"""Unit tests for scripts/runner/aggregator.py -- the observability ledger
aggregator (PLAN-observability-ledger, agentm half, task 1).

Run directly: `cd scripts && python3 -m unittest test_aggregator -v`
Auto-discovered by `python3 -m unittest discover -p 'test_*.py'` (check-all.sh).

A hermetic fake `analyzer` module (matching crickets' real `MessageRecord` /
`_compute_windows` shape) is injected via `build_rollup(..., analyzer=fake)`
so these tests never require a real crickets sibling checkout. A separate
small class proves `load_analyzer_module()`'s own sibling-clone resolution
(env override -> conventional clone -> None) without needing the real
analyzer.py to exist at either path.
"""
from __future__ import annotations

import json
import os
import sqlite3
import unittest
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from runner import aggregator


@dataclass
class _FakeMessageRecord:
    timestamp: str
    model: str
    input_tokens: int
    cache_write_tokens: int
    cache_read_tokens: int
    output_tokens: int
    cost_usd: float
    is_floor: bool


@dataclass
class _FakeWindowSummary:
    start_ts: str
    message_count: int
    total_cost_usd: float


class _FakeAnalyzer:
    """Mirrors crickets' analyzer.py just enough for the aggregator: real
    five-hour bucketing logic (copied verbatim from analyzer._compute_windows
    for test hermeticity -- the aggregator itself never vendors this)."""

    MessageRecord = _FakeMessageRecord
    _WINDOW = timedelta(hours=5)

    @staticmethod
    def _parse_ts(ts):
        if not ts:
            return None
        try:
            return datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            return None

    @classmethod
    def cost_usd_or_none(cls, usage, model):
        if model == "claude-opus-5-5":
            return (
                int(usage.get("input_tokens", 0)) * 4.0 / 1_000_000
                + int(usage.get("output_tokens", 0)) * 20.0 / 1_000_000
                + int((usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens", 0)) * 8.0 / 1_000_000
            )
        return None

    @classmethod
    def _compute_windows(cls, messages):
        if not messages:
            return []
        windows = []
        win_start_ts = messages[0].timestamp
        win_start_dt = cls._parse_ts(win_start_ts)
        win_cost = 0.0
        win_count = 0
        for msg in messages:
            dt = cls._parse_ts(msg.timestamp)
            if win_start_dt is not None and dt is not None and dt - win_start_dt >= cls._WINDOW:
                windows.append(_FakeWindowSummary(win_start_ts, win_count, win_cost))
                win_start_ts = msg.timestamp
                win_start_dt = dt
                win_cost = 0.0
                win_count = 0
            win_cost += msg.cost_usd
            win_count += 1
        if win_count:
            windows.append(_FakeWindowSummary(win_start_ts, win_count, win_cost))
        return windows


_ANALYZER = _FakeAnalyzer()


def _event(ts, model, cost, *, event="session-cost", plan=None, task=None, session_id="s1"):
    return {
        "ts": ts, "schema_version": 1, "device": "devbox", "session_id": session_id,
        "parent_id": None, "event": event, "model": model,
        "tokens_by_kind": {"input": 0, "cache_write": 0, "cache_read": 0, "output": 0},
        "cost_usd": cost, "tags": {"plan": plan, "task": task, "arc": None, "grade": None},
    }


class LoadEventsTests(unittest.TestCase):
    def test_missing_telemetry_dir_is_empty(self):
        with TemporaryDirectory() as td:
            self.assertEqual(aggregator.load_events(Path(td) / "nope"), [])

    def test_reads_across_multiple_files(self):
        with TemporaryDirectory() as td:
            d = Path(td)
            (d / "events-202606.jsonl").write_text(json.dumps(_event("2026-06-30T00:00:00Z", "a", 1.0)) + "\n", encoding="utf-8")
            (d / "events-202607.jsonl").write_text(json.dumps(_event("2026-07-01T00:00:00Z", "b", 2.0)) + "\n", encoding="utf-8")
            events = aggregator.load_events(d)
            self.assertEqual(len(events), 2)

    def test_malformed_line_is_skipped(self):
        with TemporaryDirectory() as td:
            d = Path(td)
            (d / "events-202607.jsonl").write_text("not json\n" + json.dumps(_event("2026-07-01T00:00:00Z", "a", 1.0)) + "\n", encoding="utf-8")
            events = aggregator.load_events(d)
            self.assertEqual(len(events), 1)


class BuildRollupTests(unittest.TestCase):
    def _query_all(self, db_path):
        conn = sqlite3.connect(str(db_path))
        try:
            out = {}
            for table in ("by_plan", "by_task", "by_model", "by_window"):
                cur = conn.execute(f"SELECT * FROM {table} ORDER BY rowid")
                out[table] = cur.fetchall()
            return out
        finally:
            conn.close()

    def test_raises_without_a_resolvable_analyzer(self):
        # analyzer=None means "auto-resolve", not "force absent" -- stub out
        # the resolution path entirely (empty $HOME + no env override) so
        # this doesn't just find the real crickets sibling on this machine.
        with TemporaryDirectory() as td:
            aggregator._reset_cache_for_tests()
            empty_home = Path(td) / "empty_home"
            empty_home.mkdir()
            with mock.patch.object(Path, "home", return_value=empty_home):
                with mock.patch.dict(os.environ, {"CRICKETS_SCRIPTS_DIR": ""}):
                    with self.assertRaises(RuntimeError):
                        aggregator.build_rollup([], Path(td) / "rollup.db", analyzer=None)
            aggregator._reset_cache_for_tests()

    def test_aggregates_by_plan_task_model(self):
        # Distinct session_id per event -- this test's intent is "separate
        # sessions' charges sum correctly by plan/task/model," not the
        # same-session dedup mechanism (covered by its own test below).
        events = [
            _event("2026-07-07T10:00:00Z", "claude-sonnet-5", 1.0, plan="p1", task="1", session_id="s1"),
            _event("2026-07-07T10:05:00Z", "claude-sonnet-5", 2.0, plan="p1", task="1", session_id="s2"),
            _event("2026-07-07T10:10:00Z", "claude-opus-4-8", 3.0, plan="p1", task="2", session_id="s3"),
            _event("2026-07-07T10:15:00Z", "claude-opus-4-8", 4.0, plan="p2", task="1", session_id="s4"),
        ]
        with TemporaryDirectory() as td:
            db_path = Path(td) / "rollup.db"
            aggregator.build_rollup(events, db_path, analyzer=_ANALYZER)
            rows = self._query_all(db_path)
            by_plan = dict((r[0], (r[1], r[2])) for r in rows["by_plan"])
            self.assertAlmostEqual(by_plan["p1"][0], 6.0, places=6)
            self.assertEqual(by_plan["p1"][1], 3)
            self.assertAlmostEqual(by_plan["p2"][0], 4.0, places=6)
            self.assertEqual(by_plan["p2"][1], 1)

            by_task = {(r[0], r[1]): (r[2], r[3]) for r in rows["by_task"]}
            self.assertAlmostEqual(by_task[("p1", "1")][0], 3.0, places=6)
            self.assertEqual(by_task[("p1", "1")][1], 2)
            self.assertAlmostEqual(by_task[("p1", "2")][0], 3.0, places=6)

            by_model = dict((r[0], (r[1], r[2])) for r in rows["by_model"])
            self.assertAlmostEqual(by_model["claude-sonnet-5"][0], 3.0, places=6)
            self.assertEqual(by_model["claude-sonnet-5"][1], 2)
            self.assertAlmostEqual(by_model["claude-opus-4-8"][0], 7.0, places=6)
            self.assertEqual(by_model["claude-opus-4-8"][1], 2)

    def test_repeated_captures_of_the_same_session_dedup_to_latest_not_summed(self):
        # The Stop hook fires once per turn, not once per session close --
        # each firing re-emits the CUMULATIVE total-so-far for that
        # (session_id, model) pair, not a delta. Three captures of the same
        # long-running session must contribute ONE total (the latest),
        # never the sum of all three (which would overcount by ~3x).
        events = [
            _event("2026-07-07T10:00:00Z", "claude-sonnet-5", 5.0, plan="p1", task="1", session_id="s1"),
            _event("2026-07-07T11:00:00Z", "claude-sonnet-5", 12.0, plan="p1", task="1", session_id="s1"),
            _event("2026-07-07T12:00:00Z", "claude-sonnet-5", 20.0, plan="p1", task="1", session_id="s1"),
        ]
        with TemporaryDirectory() as td:
            db_path = Path(td) / "rollup.db"
            aggregator.build_rollup(events, db_path, analyzer=_ANALYZER)
            rows = self._query_all(db_path)
            by_plan = dict((r[0], (r[1], r[2])) for r in rows["by_plan"])
            by_model = dict((r[0], (r[1], r[2])) for r in rows["by_model"])
            self.assertAlmostEqual(by_plan["p1"][0], 20.0, places=6)
            self.assertEqual(by_plan["p1"][1], 1)
            self.assertAlmostEqual(by_model["claude-sonnet-5"][0], 20.0, places=6)
            self.assertEqual(by_model["claude-sonnet-5"][1], 1)

    def test_window_attribution_splits_one_sessions_delta_across_windows_it_spanned(self):
        # A single long session captured 3 times, spanning a window
        # boundary (>=5h between the first and last capture). Each
        # window's contribution must be the DELTA incurred during that
        # window, not the session's whole cumulative total dumped into
        # whichever window the last capture happened to land in.
        events = [
            _event("2026-07-07T00:00:00Z", "a", 3.0, session_id="s1"),   # window 1: +3.0
            _event("2026-07-07T02:00:00Z", "a", 7.0, session_id="s1"),   # window 1: +4.0 more (total 7.0)
            _event("2026-07-07T06:00:00Z", "a", 9.0, session_id="s1"),   # window 2: +2.0 (7.0 -> 9.0)
        ]
        with TemporaryDirectory() as td:
            db_path = Path(td) / "rollup.db"
            aggregator.build_rollup(events, db_path, analyzer=_ANALYZER)
            rows = self._query_all(db_path)
            self.assertEqual(len(rows["by_window"]), 2)
            first_window, second_window = rows["by_window"]
            self.assertAlmostEqual(first_window[1], 7.0, places=6)  # 3.0 + 4.0
            self.assertAlmostEqual(second_window[1], 2.0, places=6)  # 9.0 - 7.0
            # by_model still reflects the correct grand total (the latest capture).
            by_model = dict((r[0], (r[1], r[2])) for r in rows["by_model"])
            self.assertAlmostEqual(by_model["a"][0], 9.0, places=6)
            self.assertEqual(by_model["a"][1], 1)

    def test_a_total_that_drops_is_a_correction_not_negative_spend(self):
        # A live session whose capture was re-measured smaller (the double
        # count fix): 8.0 + 4.0 recorded, then re-measured at 6.0, then +1.0
        # of new usage. The second session is untouched by the correction.
        events = [
            _event("2026-07-07T00:00:00Z", "a", 8.0, session_id="s1"),
            _event("2026-07-07T01:00:00Z", "a", 5.0, session_id="s2"),
            _event("2026-07-07T06:00:00Z", "a", 12.0, session_id="s1"),
            _event("2026-07-07T12:00:00Z", "a", 6.0, session_id="s1"),
            _event("2026-07-07T13:00:00Z", "a", 7.0, session_id="s1"),
        ]
        with TemporaryDirectory() as td:
            db_path = Path(td) / "rollup.db"
            aggregator.build_rollup(events, db_path, analyzer=_ANALYZER)
            rows = self._query_all(db_path)
            costs = [r[1] for r in rows["by_window"]]
            self.assertTrue(all(c >= 0 for c in costs), costs)
            # s1's 8.0 and 4.0 halve; s2's 5.0 stays; then the +1.0.
            self.assertEqual([round(c, 6) for c in costs], [9.0, 2.0, 1.0])
            self.assertAlmostEqual(sum(costs), sum(r[1] for r in rows["by_model"]), places=6)

    def test_totals_that_alternate_still_sum_to_the_latest_capture(self):
        # Two writers on one session, one of them double counting.
        events = [
            _event(f"2026-07-07T00:0{i}:00Z", "a", c, session_id="s1")
            for i, c in enumerate((2.0, 1.0, 4.0, 2.0))
        ]
        with TemporaryDirectory() as td:
            db_path = Path(td) / "rollup.db"
            aggregator.build_rollup(events, db_path, analyzer=_ANALYZER)
            rows = self._query_all(db_path)
            self.assertAlmostEqual(sum(r[1] for r in rows["by_window"]), 2.0, places=6)

    def test_events_with_no_plan_tag_skip_by_plan_and_by_task_but_count_in_by_model(self):
        events = [_event("2026-07-07T10:00:00Z", "claude-sonnet-5", 1.0, plan=None, task=None)]
        with TemporaryDirectory() as td:
            db_path = Path(td) / "rollup.db"
            aggregator.build_rollup(events, db_path, analyzer=_ANALYZER)
            rows = self._query_all(db_path)
            self.assertEqual(rows["by_plan"], [])
            self.assertEqual(rows["by_task"], [])
            self.assertEqual(len(rows["by_model"]), 1)

    def test_non_session_cost_events_are_excluded(self):
        events = [
            _event("2026-07-07T10:00:00Z", "claude-sonnet-5", 1.0, event="run-start", plan="p1", task="1"),
            _event("2026-07-07T10:05:00Z", "claude-sonnet-5", 2.0, event="session-cost", plan="p1", task="1"),
        ]
        with TemporaryDirectory() as td:
            db_path = Path(td) / "rollup.db"
            aggregator.build_rollup(events, db_path, analyzer=_ANALYZER)
            rows = self._query_all(db_path)
            by_plan = dict((r[0], (r[1], r[2])) for r in rows["by_plan"])
            self.assertAlmostEqual(by_plan["p1"][0], 2.0, places=6)
            self.assertEqual(by_plan["p1"][1], 1)

    def test_windows_bucket_across_five_hours(self):
        # Distinct session_id per event -- this test's intent is "events at
        # different timestamps bucket into windows correctly," independent
        # of the same-session delta-attribution mechanism (covered by its
        # own test below).
        events = [
            _event("2026-07-07T00:00:00Z", "a", 1.0, session_id="s1"),
            _event("2026-07-07T02:00:00Z", "a", 1.0, session_id="s2"),   # same window
            _event("2026-07-07T06:00:00Z", "a", 1.0, session_id="s3"),   # new window (>=5h later)
        ]
        with TemporaryDirectory() as td:
            db_path = Path(td) / "rollup.db"
            aggregator.build_rollup(events, db_path, analyzer=_ANALYZER)
            rows = self._query_all(db_path)
            self.assertEqual(len(rows["by_window"]), 2)
            first_window = rows["by_window"][0]
            self.assertAlmostEqual(first_window[1], 2.0, places=6)
            self.assertEqual(first_window[2], 2)

    def _by_day(self, events):
        with TemporaryDirectory() as td:
            db = Path(td) / "rollup.db"
            aggregator.build_rollup(events, db, analyzer=_ANALYZER)
            conn = sqlite3.connect(str(db))
            try:
                return conn.execute(
                    "SELECT day, kind, cost_usd, event_count FROM by_day ORDER BY day, kind").fetchall()
            finally:
                conn.close()

    def test_by_day_uses_the_latest_snapshot_per_session_not_the_sum(self):
        first = {**_event("2026-12-11T10:00:00Z", "m", 1.0), "by_day": {"2026-12-10": 0.4, "2026-12-11": 0.6}}
        later = {**_event("2026-12-11T12:00:00Z", "m", 3.0), "by_day": {"2026-12-10": 0.4, "2026-12-11": 2.6}}
        self.assertEqual(self._by_day([first, later]), [
            ("2026-12-10", "main", 0.4, 1), ("2026-12-11", "main", 2.6, 1)])

    def test_by_day_splits_subagents_by_parent_id(self):
        main = {**_event("2026-12-11T10:00:00Z", "m", 1.0, session_id="s1"), "by_day": {"2026-12-11": 1.0}}
        sub = {**_event("2026-12-11T10:00:00Z", "m", 0.5, session_id="agent-a"),
               "parent_id": "s1", "by_day": {"2026-12-11": 0.5}}
        self.assertEqual(self._by_day([main, sub]), [
            ("2026-12-11", "main", 1.0, 1), ("2026-12-11", "subagent", 0.5, 1)])

    def test_an_event_without_by_day_is_left_out_not_booked_to_one_day(self):
        old = _event("2026-12-11T10:00:00Z", "m", 50.0)
        self.assertEqual(self._by_day([old]), [])

    def test_by_day_ignores_malformed_entries(self):
        bad = {**_event("2026-12-11T10:00:00Z", "m", 1.0), "by_day": {"2026-12-11": "x", 5: 1.0, "2026-12-12": 2.0}}
        self.assertEqual(self._by_day([bad]), [("2026-12-12", "main", 2.0, 1)])

    # A $0 event whose model has a price now (task 241). The fake analyzer
    # prices claude-opus-5-5 at $4 a million input tokens.
    def _unpriced(self, ts, millions, days, **extra):
        e = {**_event(ts, "claude-opus-5-5", 0.0, session_id="s1"), **extra}
        e["tokens_by_kind"] = {"input": millions * 1_000_000, "cache_write": 0, "cache_read": 0, "output": 0}
        if days is not None:
            e["by_day"] = dict.fromkeys(days, 0.0)
        return e

    def _price_notes(self, events):
        with TemporaryDirectory() as td:
            db = Path(td) / "rollup.db"
            aggregator.build_rollup(events, db, analyzer=_ANALYZER)
            conn = sqlite3.connect(str(db))
            try:
                return conn.execute(
                    "SELECT day, reason, model, cost_usd FROM price_notes ORDER BY day, reason, model").fetchall()
            finally:
                conn.close()

    def test_a_day_recorded_at_zero_is_priced_once_the_model_has_a_price(self):
        self.assertEqual(self._by_day([self._unpriced("2026-12-22T10:00:00Z", 2, ["2026-12-22"])]),
                         [("2026-12-22", "main", 8.0, 1)])

    def test_a_repriced_subagent_lands_on_the_subagent_row(self):
        main = self._unpriced("2026-12-22T10:00:00Z", 2, ["2026-12-22"])
        sub = self._unpriced("2026-12-22T10:00:00Z", 1, ["2026-12-22"], session_id="agent-a", parent_id="s1")
        self.assertEqual(self._by_day([main, sub]), [
            ("2026-12-22", "main", 8.0, 1), ("2026-12-22", "subagent", 4.0, 1)])

    def test_a_repriced_session_over_two_days_splits_by_its_own_snapshots(self):
        events = [self._unpriced("2026-12-21T20:00:00Z", 1, ["2026-12-21"]),
                  self._unpriced("2026-12-21T22:00:00Z", 2, ["2026-12-21"]),
                  self._unpriced("2026-12-22T10:00:00Z", 5, ["2026-12-21", "2026-12-22"])]
        self.assertEqual(self._by_day(events), [
            ("2026-12-21", "main", 8.0, 1), ("2026-12-22", "main", 12.0, 1)])
        self.assertEqual(self._price_notes(events), [
            ("2026-12-21", "priced-later", "claude-opus-5-5", 8.0),
            ("2026-12-22", "priced-later", "claude-opus-5-5", 12.0)])

    def test_repriced_days_always_add_up_to_the_sessions_total(self):
        # The latest snapshot lists fewer days than its history covers: nothing
        # may be lost. The first has no by_day at all, the second a later day.
        events = [self._unpriced("2026-12-19T12:00:00Z", 1, None),
                  self._unpriced("2026-12-23T12:00:00Z", 3, ["2026-12-23"]),
                  self._unpriced("2026-12-24T12:00:00Z", 4, ["2026-12-20", "2026-12-22"])]
        self.assertEqual(self._by_day(events), [
            ("2026-12-20", "main", 4.0, 1), ("2026-12-22", "main", 12.0, 1)])

    def test_a_repriced_total_that_drops_scales_the_earlier_days(self):
        events = [self._unpriced("2026-12-21T20:00:00Z", 4, ["2026-12-21"]),
                  self._unpriced("2026-12-22T10:00:00Z", 8, ["2026-12-21", "2026-12-22"]),
                  self._unpriced("2026-12-22T11:00:00Z", 4, ["2026-12-21", "2026-12-22"])]
        self.assertEqual(self._by_day(events), [
            ("2026-12-21", "main", 8.0, 1), ("2026-12-22", "main", 8.0, 1)])

    def test_a_model_still_without_a_price_keeps_its_zero_day_and_has_no_note(self):
        e = {**self._unpriced("2026-12-22T10:00:00Z", 2, ["2026-12-22"]), "model": "claude-opus-future"}
        self.assertEqual(self._by_day([e]), [("2026-12-22", "main", 0.0, 1)])
        self.assertEqual(self._price_notes([e]), [])

    def test_hour_long_cache_writes_reach_the_price_and_mark_their_first_day(self):
        old = self._unpriced("2026-12-21T10:00:00Z", 0, ["2026-12-21"], session_id="old")
        old["tokens_by_kind"]["cache_write"] = 1_000_000
        new = self._unpriced("2026-12-22T10:00:00Z", 0, ["2026-12-22"])
        new["tokens_by_kind"].update(cache_write=1_000_000, cache_write_1h=1_000_000)
        later = {**_event("2026-12-23T10:00:00Z", "m", 1.0, session_id="s3"), "tokens_by_kind": new["tokens_by_kind"]}
        self.assertEqual(self._by_day([old, new, later]), [
            ("2026-12-21", "main", 0.0, 1), ("2026-12-22", "main", 8.0, 1)])
        self.assertEqual(self._price_notes([old, new, later]), [
            ("2026-12-22", "hour-long-cache", "", 0.0),
            ("2026-12-22", "priced-later", "claude-opus-5-5", 8.0)])

    def test_an_event_with_no_time_does_not_hide_the_first_hour_long_day(self):
        no_ts = self._unpriced("", 0, ["2026-12-21"], session_id="no-ts")
        dated = self._unpriced("2026-12-22T10:00:00Z", 0, ["2026-12-22"])
        for e in (no_ts, dated):
            e["tokens_by_kind"].update(cache_write=1_000_000, cache_write_1h=1_000_000)
        self.assertIn(("2026-12-22", "hour-long-cache", "", 0.0), self._price_notes([no_ts, dated]))

    def test_rebuild_twice_is_byte_identical(self):
        events = [
            _event("2026-07-07T10:00:00Z", "claude-sonnet-5", 1.23456, plan="p1", task="1"),
            _event("2026-07-07T11:00:00Z", "claude-opus-4-8", 9.87654, plan="p2", task="3"),
        ]
        with TemporaryDirectory() as td:
            d = Path(td)
            db1 = d / "rollup1.db"
            db2 = d / "rollup2.db"
            aggregator.build_rollup(events, db1, analyzer=_ANALYZER)
            aggregator.build_rollup(events, db2, analyzer=_ANALYZER)
            self.assertEqual(db1.read_bytes(), db2.read_bytes())

    def test_rebuild_is_from_scratch_not_incremental(self):
        with TemporaryDirectory() as td:
            db_path = Path(td) / "rollup.db"
            aggregator.build_rollup(
                [_event("2026-07-07T10:00:00Z", "a", 1.0, plan="p1", task="1")],
                db_path, analyzer=_ANALYZER,
            )
            # Second build with a DISJOINT event set -- if it were
            # incremental, p1 would still show up.
            aggregator.build_rollup(
                [_event("2026-07-07T10:00:00Z", "b", 2.0, plan="p2", task="1")],
                db_path, analyzer=_ANALYZER,
            )
            rows = self._query_all(db_path)
            plans = {r[0] for r in rows["by_plan"]}
            self.assertEqual(plans, {"p2"})

    def test_reprices_zero_cost_token_events_and_tracks_unpriced_models(self):
        # Historical $0 captures with tokens must be re-priced into the window
        # where the tokens happened rather than dumping a spike into a later
        # window once pricing is added; unpriced models with tokens appear in
        # unpriced_models while <synthetic> and 0-token events are ignored.
        e1 = _event("2026-07-07T00:00:00Z", "claude-opus-5-5", 0.0, session_id="s1")
        e1["tokens_by_kind"] = {"input": 1_000_000, "cache_write": 0, "cache_read": 0, "output": 0}
        e2 = _event("2026-07-07T06:00:00Z", "claude-opus-5-5", 6.0, session_id="s1")
        e2["tokens_by_kind"] = {"input": 1_000_000, "cache_write": 0, "cache_read": 0, "output": 100_000}
        u1 = _event("2026-07-07T06:00:00Z", "claude-opus-future", 0.0, session_id="s2")
        u1["tokens_by_kind"] = {"input": 500, "cache_write": 0, "cache_read": 0, "output": 250}
        syn = _event("2026-07-07T06:00:00Z", "<synthetic>", 0.0, session_id="s2")
        zero = _event("2026-07-07T06:00:00Z", "claude-zero-tok", 0.0, session_id="s3")

        with TemporaryDirectory() as td:
            db_path = Path(td) / "rollup.db"
            aggregator.build_rollup([e1, e2, u1, syn, zero], db_path, analyzer=_ANALYZER)
            conn = sqlite3.connect(str(db_path))
            try:
                windows = conn.execute("SELECT window_start, cost_usd FROM by_window ORDER BY window_start").fetchall()
                unpriced = conn.execute("SELECT model, total_tokens, event_count FROM unpriced_models ORDER BY model").fetchall()
            finally:
                conn.close()
            self.assertEqual(len(windows), 2)
            self.assertAlmostEqual(windows[0][1], 4.0, places=6)
            self.assertAlmostEqual(windows[1][1], 2.0, places=6)
            self.assertEqual(unpriced, [("claude-opus-future", 750, 1)])


class LoadAnalyzerModuleResolutionTests(unittest.TestCase):
    def setUp(self):
        aggregator._reset_cache_for_tests()

    def tearDown(self):
        aggregator._reset_cache_for_tests()

    def test_env_override_pointing_nowhere_yields_none_not_a_crash(self):
        # Also stub $HOME so this doesn't fall through to the real crickets
        # sibling checkout that happens to exist on this machine.
        with TemporaryDirectory() as td:
            empty_home = Path(td) / "empty_home"
            empty_home.mkdir()
            with mock.patch.object(Path, "home", return_value=empty_home):
                with mock.patch.dict(os.environ, {"CRICKETS_SCRIPTS_DIR": str(Path(td) / "nowhere")}):
                    self.assertIsNone(aggregator.load_analyzer_module())

    def test_env_override_pointing_at_a_real_analyzer_resolves(self):
        with TemporaryDirectory() as td:
            scripts_dir = Path(td) / "scripts"
            scripts_dir.mkdir()
            (scripts_dir / "analyzer.py").write_text(
                "SENTINEL = 'aggregator-test-resolved'\n", encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"CRICKETS_SCRIPTS_DIR": str(scripts_dir)}):
                mod = aggregator.load_analyzer_module()
            self.assertIsNotNone(mod)
            self.assertEqual(mod.SENTINEL, "aggregator-test-resolved")


class RealCricketsBridgeTests(unittest.TestCase):
    """Integration-style: proves the sibling-clone resolution finds the real
    crickets checkout (when present) and that `build_rollup()` produces
    correct, real windows against it -- not just the hermetic fake analyzer
    the other tests use. Skipped without a sibling checkout."""

    @classmethod
    def setUpClass(cls):
        aggregator._reset_cache_for_tests()
        if aggregator.load_analyzer_module() is None:
            raise unittest.SkipTest("crickets sibling checkout unavailable -- real-bridge test skipped")

    @classmethod
    def tearDownClass(cls):
        aggregator._reset_cache_for_tests()

    def test_real_analyzer_windows_match_hand_computed_sums(self):
        # Distinct session_id per event -- proves window bucketing against
        # the real crickets analyzer, independent of the same-session
        # delta-attribution mechanism (covered separately in BuildRollupTests).
        events = [
            _event("2026-07-07T00:00:00Z", "claude-sonnet-5", 1.0, plan="p1", task="1", session_id="s1"),
            _event("2026-07-07T02:00:00Z", "claude-sonnet-5", 1.5, plan="p1", task="1", session_id="s2"),
            _event("2026-07-07T06:00:00Z", "claude-opus-4-8", 3.0, plan="p1", task="2", session_id="s3"),
        ]
        with TemporaryDirectory() as td:
            db_path = Path(td) / "rollup.db"
            aggregator.build_rollup(events, db_path)  # analyzer=None -> real resolution
            conn = sqlite3.connect(str(db_path))
            try:
                windows = conn.execute("SELECT window_start, cost_usd, event_count FROM by_window ORDER BY window_start").fetchall()
            finally:
                conn.close()
            self.assertEqual(len(windows), 2)
            self.assertAlmostEqual(windows[0][1], 2.5, places=6)
            self.assertEqual(windows[0][2], 2)
            self.assertAlmostEqual(windows[1][1], 3.0, places=6)
            self.assertEqual(windows[1][2], 1)


class MainCliTests(unittest.TestCase):
    def test_exits_nonzero_and_prints_stderr_when_analyzer_unresolvable(self):
        with TemporaryDirectory() as td:
            aggregator._reset_cache_for_tests()
            empty_home = Path(td) / "empty_home"
            empty_home.mkdir()
            with mock.patch.object(Path, "home", return_value=empty_home):
                with mock.patch.dict(os.environ, {"CRICKETS_SCRIPTS_DIR": ""}):
                    rc = aggregator.main([
                        "--telemetry-dir", str(Path(td) / "telemetry"),
                        "--db-path", str(Path(td) / "rollup.db"),
                    ])
            aggregator._reset_cache_for_tests()
            self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
