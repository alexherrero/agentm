#!/usr/bin/env python3
"""Tests for harness/skills/memory/scripts/dreaming_budget.py (task 227).

The dreaming run's budget is a share of each weekly quota. These pin the
measurement of Antigravity (`agy usage` before and after), the price of 1% of the
Claude week from the status line's snapshots, the observed correction, the
allowance, and the backlog's "falling behind" rules. No test reaches `agy`, a
model or live state: every runner is injected and every path is a scratch one.

Run: python3 scripts/test_dreaming_budget.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

_SKILL = Path(__file__).resolve().parent.parent / "harness" / "skills" / "memory" / "scripts"
if str(_SKILL) not in sys.path:
    sys.path.insert(0, str(_SKILL))

import dreaming_budget as db  # noqa: E402

NOW = datetime(2026, 12, 11, 4, 0).timestamp()  # 04:00 local: inside the night of 12-10
HOUR = 3600
RESET = 1_800_500_000.0


def usage_json(gemini=0.5, third=0.8) -> str:
    def bucket(i, w, f):
        return {"id": i, "window": w, "remaining_fraction": f, "reset_time": "2026-12-12T00:00:00Z"}
    return json.dumps({"command": {"data": {"groups": [
        {"name": "Gemini Models", "buckets": [bucket("gemini-weekly", "weekly", gemini),
                                              bucket("gemini-5h", "5h", 0.9)]},
        {"name": "Claude and GPT models", "buckets": [bucket("3p-weekly", "weekly", third),
                                                      bucket("3p-5h", "5h", 1.0)]}]}}})


class Usage:
    """An injectable runner that answers `agy usage --json` from a script of readings."""

    def __init__(self, *readings):
        self.readings = list(readings)
        self.calls = []

    def __call__(self, argv, input_text=None, cwd=None, timeout=60, env=None):
        self.calls.append((list(argv), dict(env or {})))
        r = self.readings.pop(0) if len(self.readings) > 1 else self.readings[0]
        if r is None:
            return 1, "", "no"
        return 0, r, ""


def snap(t, pct, cost, sid="s1", resets=RESET):
    return {"t": t, "session_id": sid, "cost_usd": cost, "seven_day": {"pct": pct, "resets_at": resets}}


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        env = mock.patch.dict(os.environ, {
            "AGENTM_STATE_DIR": str(self.root / "state"),
            "AGENTM_RUNNER_HOME": str(self.root / "runner"),
            "AGENTM_RATE_LIMITS_LOG": str(self.root / "rate-limits.jsonl"),
            "AGENTM_INSTALL_PREFIX": str(self.root / "prefix"),
        })
        env.start()
        self.addCleanup(env.stop)
        (self.root / "prefix").mkdir()

    def config(self, **kw):
        (self.root / "prefix" / ".agentm-config.json").write_text(json.dumps(kw), encoding="utf-8")


class TestConfig(Scratch):
    def test_default_is_ten(self):
        self.assertEqual(db.budget_pct(), 10.0)

    def test_the_key_sets_it(self):
        self.config(**{db.CONFIG_KEY: 5})
        self.assertEqual(db.budget_pct(), 5.0)

    def test_a_typo_does_not_lift_the_budget(self):
        for bad in ("lots", True, -1, 150, None, float("nan")):
            self.config(**{db.CONFIG_KEY: bad})
            self.assertEqual(db.budget_pct(), 10.0, bad)


class TestAgyMeter(Scratch):
    def test_parse_reads_every_bucket(self):
        u = db.parse_agy_usage(usage_json(0.25, 0.5))
        self.assertEqual(u["gemini-weekly"]["remaining"], 0.25)
        self.assertEqual(u["3p-weekly"]["window"], "weekly")
        self.assertIsNone(db.parse_agy_usage("not json"))
        self.assertIsNone(db.parse_agy_usage(json.dumps({"command": {"data": {"groups": []}}})))

    def test_the_read_turns_hooks_off_and_is_one_free_call(self):
        run = Usage(usage_json())
        self.assertIsNotNone(db.read_agy_usage(run))
        (argv, env), = run.calls
        self.assertEqual(argv, ["agy", "usage", "--json"])
        self.assertEqual(env["CRICKETS_HOOKS"], "off")

    def test_a_fall_in_the_models_weekly_bucket_is_its_use(self):
        run = Usage(usage_json(0.50), usage_json(0.49))
        meter = db.AgyMeter(run, clock=lambda: NOW)
        self.assertTrue(meter.start())
        used = meter.measure("Gemini 4 Hydrogen (Medium)", "digest")
        self.assertAlmostEqual(used, 1.0, places=6)
        self.assertAlmostEqual(db.agy_week_pct(db.GEMINI, NOW), 1.0, places=6)
        self.assertEqual(db.agy_week_pct(db.THIRD_PARTY, NOW), 0.0)

    def test_the_next_call_is_measured_from_the_last_reading(self):
        run = Usage(usage_json(0.50), usage_json(0.49), usage_json(0.47))
        meter = db.AgyMeter(run, clock=lambda: NOW)
        meter.start()
        meter.measure("Gemini 4 Hydrogen (Medium)")
        meter.measure("Gemini 4 Hydrogen (Medium)")
        self.assertAlmostEqual(db.agy_week_pct(db.GEMINI, NOW), 3.0, places=6)

    def test_a_rise_is_a_reset_and_counts_zero(self):
        run = Usage(usage_json(0.05), usage_json(1.0))
        meter = db.AgyMeter(run, clock=lambda: NOW)
        meter.start()
        self.assertEqual(meter.measure("Gemini 4 Hydrogen (Medium)"), 0.0)
        self.assertEqual(db.agy_week_pct(db.GEMINI, NOW), 0.0)

    def test_a_claude_model_is_booked_to_the_other_bucket(self):
        run = Usage(usage_json(third=0.80), usage_json(third=0.78))
        meter = db.AgyMeter(run, clock=lambda: NOW)
        meter.start()
        meter.measure("Claude Sonnet 5.5")
        self.assertAlmostEqual(db.agy_week_pct(db.THIRD_PARTY, NOW), 2.0, places=6)
        self.assertEqual(db.agy_week_pct(db.GEMINI, NOW), 0.0)

    def test_an_unreadable_reading_leaves_the_call_unmeasured_and_the_next_starts_afresh(self):
        run = Usage(usage_json(0.50), None, usage_json(0.40), usage_json(0.39))
        meter = db.AgyMeter(run, clock=lambda: NOW)
        meter.start()
        self.assertIsNone(meter.measure("Gemini 4 Hydrogen (Medium)"))
        self.assertEqual(meter.unmeasured, 1)
        self.assertIsNone(meter.measure("Gemini 4 Hydrogen (Medium)"))  # no reading to measure from
        self.assertAlmostEqual(meter.measure("Gemini 4 Hydrogen (Medium)"), 1.0, places=6)

    def test_only_the_last_seven_days_count(self):
        led = db.agy_ledger_path()
        led.parent.mkdir(parents=True)
        led.write_text("".join(json.dumps(r) + "\n" for r in (
            {"t": NOW - 8 * 86400, "bucket": db.GEMINI, "used_pct": 4.0},
            {"t": NOW - 6 * 86400, "bucket": db.GEMINI, "used_pct": 1.5},
            {"t": NOW - HOUR, "bucket": db.GEMINI, "used_pct": 0.5})), encoding="utf-8")
        self.assertAlmostEqual(db.agy_week_pct(db.GEMINI, NOW), 2.0)

    def test_room_stops_at_the_budget(self):
        meter = db.AgyMeter(Usage(usage_json()), clock=lambda: NOW)
        b = db.NightBudget(now=NOW, pct=10.0, claude={}, meter=meter, metered=True)
        led = db.agy_ledger_path()
        led.parent.mkdir(parents=True)
        led.write_text(json.dumps({"t": NOW - 60, "bucket": db.GEMINI, "used_pct": 9.99}) + "\n", encoding="utf-8")
        self.assertTrue(b.agy_room("Gemini 4 Hydrogen (Medium)"))
        led.write_text(json.dumps({"t": NOW - 60, "bucket": db.GEMINI, "used_pct": 10.0}) + "\n", encoding="utf-8")
        self.assertFalse(b.agy_room("Gemini 4 Hydrogen (Medium)"))
        self.assertTrue(b.agy_room("Claude Sonnet 5.5"), "the other quota is counted on its own")

    def test_use_booked_after_the_night_began_still_counts(self):
        clock = [NOW]
        meter = db.AgyMeter(Usage(usage_json(0.50), usage_json(0.40)), clock=lambda: clock[0])
        b = db.NightBudget(now=NOW, pct=10.0, claude={}, meter=meter, metered=True)
        meter.start()
        clock[0] = NOW + 600
        meter.measure("Gemini 4 Hydrogen (Medium)")
        self.assertFalse(b.agy_room("Gemini 4 Hydrogen (Medium)"))


class TestCalibrate(unittest.TestCase):
    def rows(self, n, price=2.0, **kw):
        out, cost = [], 1.0
        for i in range(n + 1):
            out.append(snap(NOW - 10 * HOUR + i * 600, 10.0 + i, cost + i * price, **kw))
        return out

    def test_a_price_needs_three_pairs(self):
        self.assertEqual(db.calibrate(self.rows(2), NOW), (None, 2))
        price, pairs = db.calibrate(self.rows(3), NOW)
        self.assertEqual((price, pairs), (2.0, 3))

    def test_the_median_ignores_one_wild_pair(self):
        rows = self.rows(5, price=2.0)
        rows[3]["cost_usd"] += 40.0  # one pair 40 dollars dear, the next 40 cheap: no, drop it
        rows[4]["cost_usd"] += 40.0
        price, _ = db.calibrate(rows, NOW)
        self.assertAlmostEqual(price, 2.0)

    def test_pairs_from_different_sessions_or_weeks_are_not_pairs(self):
        a = self.rows(4)
        for i, r in enumerate(a):
            r["session_id"] = f"s{i}"
        self.assertEqual(db.calibrate(a, NOW)[1], 0)
        b = self.rows(4)
        for i, r in enumerate(b):
            r["seven_day"]["resets_at"] = RESET + i
        self.assertEqual(db.calibrate(b, NOW)[1], 0)

    def test_a_long_gap_or_a_pair_without_a_rise_is_dropped(self):
        rows = self.rows(4)
        rows[2]["t"] += 7 * HOUR
        for r in rows[3:]:
            r["t"] += 7 * HOUR
        self.assertEqual(db.calibrate(rows, NOW)[1], 3)
        flat = self.rows(4)
        for r in flat:
            r["seven_day"]["pct"] = 10.0
        self.assertEqual(db.calibrate(flat, NOW)[1], 0)

    def test_a_snapshot_without_cost_or_week_breaks_the_pair(self):
        rows = self.rows(4)
        rows[2]["cost_usd"] = None
        self.assertEqual(db.calibrate(rows, NOW)[1], 2)
        del rows[1]["seven_day"]
        self.assertEqual(db.calibrate(rows, NOW)[1], 1)

    def test_old_snapshots_are_not_read(self):
        rows = [dict(r, t=r["t"] - 20 * 86400) for r in self.rows(5)]
        self.assertEqual(db.calibrate(rows, NOW), (None, 0))


class TestClaudeWeek(Scratch):
    NIGHTS = {"2026-12-10": {"spent_usd": 3.0, "first_at": NOW - 2 * HOUR, "last_at": NOW - HOUR},
              "2026-12-09": {"spent_usd": 2.0},
              "2026-12-01": {"spent_usd": 99.0}}

    def test_estimate_is_spend_over_the_price_and_old_nights_do_not_count(self):
        w = db.claude_week(self.NIGHTS, NOW, 1.0, {})
        self.assertAlmostEqual(w["pct"], 5.0)
        self.assertTrue(w["estimated"])

    def test_an_observation_replaces_the_estimate(self):
        w = db.claude_week(self.NIGHTS, NOW, 1.0, {"2026-12-10": {"pct": 1.5}})
        self.assertAlmostEqual(w["pct"], 3.5)
        self.assertTrue(w["estimated"], "the other night is still an estimate")
        w = db.claude_week(self.NIGHTS, NOW, 1.0, {"2026-12-10": {"pct": 1.5}, "2026-12-09": {"pct": 1.0}})
        self.assertAlmostEqual(w["pct"], 2.5)
        self.assertFalse(w["estimated"])

    def test_spend_with_no_price_leaves_the_week_unknown(self):
        w = db.claude_week(self.NIGHTS, NOW, None, {})
        self.assertIsNone(w["pct"])
        self.assertAlmostEqual(w["unpriced_usd"], 5.0)

    def test_tonight_can_be_left_out(self):
        w = db.claude_week(self.NIGHTS, NOW, 1.0, {}, exclude_tonight=True)
        self.assertAlmostEqual(w["pct"], 2.0)


class TestObserve(unittest.TestCase):
    FIRST, LAST = NOW - 2 * HOUR, NOW - HOUR
    NIGHTS = {"2026-12-10": {"first_at": FIRST, "last_at": LAST, "spent_usd": 1.0}}

    def test_the_change_across_the_night_is_observed(self):
        snaps = [snap(self.FIRST - HOUR, 20.0, 1), snap(self.LAST + HOUR, 21.4, 1, sid="s2")]
        got = db.observe_nights(self.NIGHTS, snaps, {})
        self.assertAlmostEqual(got["2026-12-10"]["pct"], 1.4)

    def test_an_interactive_snapshot_inside_the_night_voids_it(self):
        snaps = [snap(self.FIRST - HOUR, 20.0, 1), snap(self.FIRST + 600, 20.5, 2), snap(self.LAST + HOUR, 21.4, 3)]
        self.assertEqual(db.observe_nights(self.NIGHTS, snaps, {}), {})

    def test_no_snapshot_after_yet_means_no_observation(self):
        self.assertEqual(db.observe_nights(self.NIGHTS, [snap(self.FIRST - HOUR, 20.0, 1)], {}), {})

    def test_a_week_that_reset_or_a_gap_over_a_day_is_not_observed(self):
        reset = [snap(self.FIRST - HOUR, 20.0, 1), snap(self.LAST + HOUR, 1.0, 1, resets=RESET + 7 * 86400)]
        self.assertEqual(db.observe_nights(self.NIGHTS, reset, {}), {})
        gap = [snap(self.FIRST - 30 * HOUR, 20.0, 1), snap(self.LAST + HOUR, 21.0, 1)]
        self.assertEqual(db.observe_nights(self.NIGHTS, gap, {}), {})

    def test_zero_change_keeps_the_estimate_and_an_old_observation_stays(self):
        flat = [snap(self.FIRST - HOUR, 20.0, 1), snap(self.LAST + HOUR, 20.0, 1)]
        self.assertEqual(db.observe_nights(self.NIGHTS, flat, {}), {})
        kept = db.observe_nights(self.NIGHTS, flat, {"2026-12-10": {"pct": 0.7}})
        self.assertEqual(kept["2026-12-10"]["pct"], 0.7)


class TestClaudeShareIsOffByDefault(Scratch):
    """The operator's decision of 2027-01-01: fixed dollar limits hold Claude, not the share."""

    def priced(self):
        return [snap(NOW - 10 * HOUR + i * 600, 10.0 + i, 1.0 + i * 2.0) for i in range(5)]

    def test_a_week_that_could_be_priced_still_keeps_the_dollar_limits(self):
        st = db.claude_status(NOW, nights={}, snaps=self.priced())
        self.assertEqual((st["mode"], st["allowance_usd"]), ("fallback", None))
        self.assertIn("fixed dollar limits do", st["note"])
        rep = db.report(NOW, nights={}, snaps=self.priced())
        self.assertEqual((rep["mode"], rep["claude_share"]), ("fallback", False))

    def test_only_a_literal_true_turns_it_on(self):
        for v, want in ((True, True), (False, False), ("yes", False), (1, False), (None, False)):
            self.config(**{db.CLAUDE_SHARE_KEY: v})
            self.assertIs(db.claude_share(), want, v)

    def test_the_floor_holds_all_the_same(self):
        st = db.claude_status(NOW, nights={}, snaps=[snap(NOW - HOUR, 92.0, 1.0)])
        self.assertTrue(st["floor_hit"])


class TestClaudeStatus(Scratch):
    def setUp(self):
        super().setUp()
        self.config(**{db.CLAUDE_SHARE_KEY: True})

    def priced(self, price=2.0, n=4):
        return [snap(NOW - 10 * HOUR + i * 600, 10.0 + i, 1.0 + i * price) for i in range(n + 1)]

    def test_no_price_is_fallback_and_says_so(self):
        st = db.claude_status(NOW, nights={}, snaps=[])
        self.assertEqual(st["mode"], "fallback")
        self.assertIsNone(st["allowance_usd"])
        self.assertIn("old dollar limits apply", st["note"])

    def test_the_allowance_is_the_budget_less_the_six_nights_before(self):
        nights = {"2026-12-09": {"spent_usd": 4.0}, "2026-12-10": {"spent_usd": 9.0}}  # tonight is 12-10
        st = db.claude_status(NOW, nights=nights, snaps=self.priced(2.0))
        self.assertEqual(st["mode"], "quota")
        self.assertAlmostEqual(st["used_pct"], 2.0)          # 12-09's 4 dollars at 2 per percent
        self.assertAlmostEqual(st["allowance_pct"], 8.0)     # of 10, tonight's own spend not subtracted
        self.assertAlmostEqual(st["allowance_usd"], 16.0)
        self.assertTrue(st["estimated"])

    def test_a_week_already_over_leaves_nothing(self):
        nights = {"2026-12-09": {"spent_usd": 30.0}}
        st = db.claude_status(NOW, nights=nights, snaps=self.priced(2.0))
        self.assertEqual(st["allowance_usd"], 0.0)

    def test_the_share_comes_from_config(self):
        self.config(**{db.CONFIG_KEY: 5, db.CLAUDE_SHARE_KEY: True})
        st = db.claude_status(NOW, nights={}, snaps=self.priced(2.0))
        self.assertAlmostEqual(st["allowance_usd"], 10.0)

    def test_an_observation_is_kept_only_when_asked(self):
        nights = {"2026-12-09": {"spent_usd": 4.0, "first_at": NOW - 30 * HOUR, "last_at": NOW - 29 * HOUR}}
        snaps = self.priced(2.0) + [snap(NOW - 31 * HOUR, 5.0, 1.0), snap(NOW - 27 * HOUR, 6.2, 2.0, sid="z")]
        snaps.sort(key=lambda r: r["t"])
        st = db.claude_status(NOW, nights=nights, snaps=snaps)
        self.assertAlmostEqual(st["used_pct"], 1.2)
        self.assertFalse((db.state_dir() / db.OBSERVED).exists())
        db.claude_status(NOW, nights=nights, snaps=snaps, write=True)
        kept = json.loads((db.state_dir() / db.OBSERVED).read_text(encoding="utf-8"))
        self.assertAlmostEqual(kept["2026-12-09"]["pct"], 1.2)


class TestBehind(unittest.TestCase):
    def rec(self, day, waiting=0, oldest=0.0, deferred=0, week=None):
        return {"day": day, "waiting": waiting, "oldest_days": oldest, "deferred": deferred,
                "budget_pct": 10.0, "week": week or {}}

    def test_a_quiet_run_is_not_behind(self):
        self.assertEqual(db.falling_behind([self.rec("d1", 5, 1.0)]), [])
        self.assertEqual(db.falling_behind([]), [])
        self.assertEqual(db.behind_sentence([self.rec("d1", 5, 1.0)]), "")

    def test_any_deferral_is_behind(self):
        self.assertTrue(db.falling_behind([self.rec("d1", 5, 1.0, deferred=2)]))

    def test_the_oldest_slice_over_two_days_is_behind(self):
        self.assertEqual(db.falling_behind([self.rec("d1", 5, 2.0)]), [])
        self.assertTrue(db.falling_behind([self.rec("d1", 5, 2.6)]))
        self.assertEqual(db.falling_behind([self.rec("d1", 0, 9.0)]), [], "nothing waiting, nothing old")

    def test_growth_three_nights_running_is_behind_but_two_is_not(self):
        two = [self.rec("d1", 1), self.rec("d2", 2), self.rec("d3", 3)]
        self.assertEqual(db.falling_behind(two), [])
        three = two + [self.rec("d4", 4)]
        (why,) = db.falling_behind(three)
        self.assertIn("grew 3 nights running", why)
        self.assertEqual(db.falling_behind(two + [self.rec("d4", 3)]), [])

    def test_the_sentence_names_the_backlog_and_the_share(self):
        week = {db.CLAUDE: {"pct": 0.0}, db.GEMINI: {"pct": 9.6}, db.THIRD_PARTY: {"pct": 0.0}}
        s = db.behind_sentence([self.rec("d1", 86, 4.0, deferred=12, week=week)])
        self.assertEqual(s, "Dreaming is falling behind: 86 slices waiting, the oldest 4 days; "
                            "this week used 9.6% of the 10% budget")

    def test_the_sentence_marks_a_claude_estimate_and_names_several_quotas(self):
        week = {db.CLAUDE: {"pct": 3.0, "estimated": True}, db.GEMINI: {"pct": 9.6}}
        s = db.behind_sentence([self.rec("d1", 3, 1.0, deferred=1, week=week)])
        self.assertIn("Claude 3.0% (estimated), Gemini 9.6% of the 10% budget each", s)
        only = db.behind_sentence([self.rec("d1", 3, 1.0, deferred=1,
                                            week={db.CLAUDE: {"pct": 3.0, "estimated": True}})])
        self.assertIn("this week used 3.0% (estimated) of the 10% budget (Claude)", only)

    def test_a_record_a_night_and_the_same_day_is_replaced(self):
        path = Path(tempfile.mkdtemp()) / "b.jsonl"
        db.record_backlog(self.rec("2026-12-10", 3), path=path)
        db.record_backlog(self.rec("2026-12-10", 5), path=path)
        db.record_backlog(self.rec("2026-12-11", 7), path=path)
        self.assertEqual([r["waiting"] for r in db.read_backlog(path)], [5, 7])


class TestReport(Scratch):
    def setUp(self):
        super().setUp()
        self.config(**{db.CLAUDE_SHARE_KEY: True})

    def test_shares_per_quota_and_mark_claude_an_estimate(self):
        nights = {"2026-12-10": {"spent_usd": 3.0}, "2026-12-09": {"spent_usd": 1.0}}
        snaps = [snap(NOW - 10 * HOUR + i * 600, 10.0 + i, 1.0 + i * 2.0) for i in range(5)]
        led = db.agy_ledger_path()
        led.parent.mkdir(parents=True)
        led.write_text("".join(json.dumps(r) + "\n" for r in (
            {"t": NOW - 2 * 86400, "bucket": db.GEMINI, "used_pct": 1.0},
            {"t": NOW - HOUR, "bucket": db.GEMINI, "used_pct": 0.25})), encoding="utf-8")
        rep = db.report(NOW, nights=nights, snaps=snaps)
        self.assertEqual(rep["mode"], "quota")
        self.assertAlmostEqual(rep["week"][db.CLAUDE]["pct"], 2.0)
        self.assertAlmostEqual(rep["week"][db.CLAUDE]["night_pct"], 1.5)
        self.assertTrue(rep["week"][db.CLAUDE]["estimated"])
        self.assertAlmostEqual(rep["week"][db.GEMINI]["pct"], 1.25)
        self.assertAlmostEqual(rep["week"][db.GEMINI]["night_pct"], 0.25)

    def test_unpriced_claude_spend_is_unknown_not_zero(self):
        rep = db.report(NOW, nights={"2026-12-10": {"spent_usd": 3.0}}, snaps=[])
        self.assertEqual(rep["mode"], "fallback")
        self.assertIsNone(rep["week"][db.CLAUDE]["pct"])
        self.assertIsNone(rep["week"][db.CLAUDE]["night_pct"])

class TestFloor(Scratch):
    """Task 228: dreaming stops on a quota whose week has 10% or less left."""

    HYDROGEN = "Gemini 4 Hydrogen (Medium)"

    def priced(self, last_pct, price=2.0, n=4):
        rows = [snap(NOW - 10 * HOUR + i * 600, last_pct - n + i, 1.0 + i * price) for i in range(n + 1)]
        return rows

    def test_default_floor_is_ten_and_a_typo_keeps_it(self):
        self.assertEqual(db.floor_pct(), 10.0)
        self.config(**{db.FLOOR_KEY: "five"})
        self.assertEqual(db.floor_pct(), 10.0)
        self.config(**{db.FLOOR_KEY: 5})
        self.assertEqual(db.floor_pct(), 5.0)

    def test_an_antigravity_week_at_the_floor_has_no_room(self):
        meter = db.AgyMeter(Usage(usage_json(gemini=0.10, third=0.50)), clock=lambda: NOW)
        b = db.NightBudget(now=NOW, pct=10.0, claude={}, meter=meter, metered=True)
        meter.start()
        self.assertFalse(b.agy_room(self.HYDROGEN), "10% left is at the floor")
        self.assertTrue(b.agy_floor_hit(self.HYDROGEN))
        self.assertTrue(b.agy_room("Claude Sonnet 5.5"), "the other week is counted on its own")

    def test_an_antigravity_week_above_the_floor_keeps_its_room(self):
        meter = db.AgyMeter(Usage(usage_json(gemini=0.11)), clock=lambda: NOW)
        b = db.NightBudget(now=NOW, pct=10.0, claude={}, meter=meter, metered=True)
        meter.start()
        self.assertTrue(b.agy_room(self.HYDROGEN))
        self.assertFalse(b.agy_floor_hit(self.HYDROGEN))

    def test_the_floor_is_read_again_after_each_digest(self):
        meter = db.AgyMeter(Usage(usage_json(gemini=0.12), usage_json(gemini=0.095)), clock=lambda: NOW)
        b = db.NightBudget(now=NOW, pct=10.0, claude={}, meter=meter, metered=True)
        meter.start()
        self.assertTrue(b.agy_room(self.HYDROGEN))
        meter.measure(self.HYDROGEN, "digest")
        self.assertFalse(b.agy_room(self.HYDROGEN))

    def test_claude_allowance_never_plans_past_the_floor(self):
        self.config(**{db.CLAUDE_SHARE_KEY: True})
        st = db.claude_status(NOW, nights={}, snaps=self.priced(86.0))  # 14% of the week left
        self.assertEqual(st["mode"], "quota")
        self.assertAlmostEqual(st["remaining_pct"], 14.0)
        self.assertAlmostEqual(st["allowance_pct"], 4.0)
        self.assertAlmostEqual(st["allowance_usd"], 8.0)
        self.assertFalse(st["floor_hit"])

    def test_claude_at_the_floor_gets_nothing_even_in_fallback(self):
        st = db.claude_status(NOW, nights={}, snaps=[snap(NOW - HOUR, 92.0, 1.0)])
        self.assertEqual(st["mode"], "fallback")
        self.assertTrue(st["floor_hit"])
        self.assertIn("floor", st["note"])

    def test_a_week_that_reset_since_the_snapshot_has_no_floor(self):
        st = db.claude_status(NOW, nights={}, snaps=[snap(NOW - HOUR, 95.0, 1.0, resets=NOW - 60)])
        self.assertIsNone(st["remaining_pct"])
        self.assertFalse(st["floor_hit"])

    def test_the_morning_line_names_a_week_at_the_floor(self):
        line = db.behind_sentence([{"waiting": 12, "oldest_days": 1.0, "deferred": 12, "budget_pct": 10,
                                    "week": {db.GEMINI: {"pct": 1.2}}, "floor": [db.GEMINI], "floor_pct": 10}])
        self.assertIn("the Gemini week is at the 10% floor", line)

if __name__ == "__main__":
    unittest.main()
