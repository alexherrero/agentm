#!/usr/bin/env python3
"""The night's spend ledger: one cap for every Claude-driven check (task 212 step 5).

Three properties carry it. A check over the cap stops and says so. Two checks
running together can't pass the cap between them. And a call whose cost can't
be read stops the night rather than counting as free.
"""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

_REPO = pathlib.Path(__file__).resolve().parent.parent
_HEALTH = _REPO / "scripts" / "health"
sys.path.insert(0, str(_HEALTH))

import spend_ledger as sl  # noqa: E402


def at(y, mo, d, h, mi=0):
    return datetime.datetime(y, mo, d, h, mi).timestamp()


PRICED = {"result": "ok", "total_cost_usd": 0.20,
          "usage": {"input_tokens": 900, "output_tokens": 40}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name) / "state"
        self.now = at(2026, 12, 9, 23)

    def ledger(self, cap, **kw):
        return sl.Ledger(self.dir, cap=cap, clock=lambda: self.now, **kw)


class StopsAtTheCap(Base):
    def test_a_one_cent_cap_refuses_the_first_call_and_records_why(self):
        led = self.ledger(0.01)
        with self.assertRaises(sl.Stopped) as cm:
            led.ask("recall-judge", 0.50)
        self.assertEqual(cm.exception.why, sl.CAP)
        self.assertIn("stopped at cap", str(cm.exception))
        t = led.tonight()
        self.assertEqual([(s["check"], s["why"], s["times"]) for s in t["stops"]],
                         [("recall-judge", sl.CAP, 1)])
        self.assertEqual((t["spent_usd"], t["held_usd"], t["calls"]), (0, 0, 0))

    def test_every_check_is_stopped_not_only_the_first(self):
        led = self.ledger(0.01)
        for check in ("recall-judge", "canary", "card-grading", "dreaming-check"):
            with self.assertRaises(sl.Stopped):
                led.ask(check, 0.10)
        self.assertEqual(len(led.tonight()["stops"]), 4)

    def test_open_holds_count_until_settled_or_released(self):
        led = self.ledger(1.0)
        first = led.ask("a", 0.60)
        with self.assertRaises(sl.Stopped):
            led.ask("b", 0.50)
        led.release(first)
        led.ask("b", 0.50)

    def test_a_hold_becomes_what_the_call_reported(self):
        led = self.ledger(1.0)
        h = led.ask("a", 0.50)
        self.assertEqual(led.settle(h, PRICED), 0.20)
        t = led.tonight()
        self.assertEqual((t["spent_usd"], t["held_usd"], t["calls"]), (0.2, 0, 1))
        self.assertEqual(t["by_check"], {"a": 0.2})

    def test_a_call_dearer_than_its_hold_counts_in_full(self):
        led = self.ledger(10.0)
        h = led.ask("a", 0.50)
        led.settle(h, {"result": "ok", "total_cost_usd": 0.80})
        self.assertEqual(led.tonight()["spent_usd"], 0.8)

    def test_the_cap_is_exact_at_the_edge(self):
        led = self.ledger(1.0)
        for _ in range(5):
            led.settle(led.ask("a", 0.20), {"total_cost_usd": 0.20})
        with self.assertRaises(sl.Stopped):
            led.ask("a", 0.01)


class TwoChecksTogether(Base):
    """Separate processes, as the runner starts them, each asking until refused."""

    def test_they_cannot_pass_the_cap_between_them(self):
        worker = textwrap.dedent(f"""
            import sys, time
            sys.path.insert(0, {str(_HEALTH)!r})
            import spend_ledger as sl
            led = sl.Ledger({str(self.dir)!r}, cap=1.0, clock=lambda: {self.now!r})
            got = 0
            while True:
                try:
                    h = led.ask(sys.argv[1], 0.30)
                except sl.Stopped:
                    break
                time.sleep(0.02)          # the call
                led.settle(h, {{"total_cost_usd": 0.30}})
                got += 1
            print(got)
        """)
        procs = [subprocess.Popen([sys.executable, "-c", worker, f"check-{i}"],
                                  stdout=subprocess.PIPE, text=True)
                 for i in range(6)]
        granted = sum(int(p.communicate(timeout=120)[0].strip()) for p in procs)
        self.assertEqual(granted, 3)
        t = self.ledger(1.0).tonight()
        self.assertLessEqual(t["spent_usd"], 1.0)
        self.assertAlmostEqual(t["spent_usd"], 0.9)
        self.assertEqual(t["held_usd"], 0)


class NoPriceStopsTheNight(Base):
    def test_an_answer_with_no_cost_counts_its_hold_and_stops_every_check(self):
        led = self.ledger(10.0)
        h = led.ask("recall-judge", 0.50, model="gemini")
        self.assertEqual(led.settle(h, {"result": "an answer"}), 0.50)
        for check in ("recall-judge", "canary"):
            with self.assertRaises(sl.Stopped) as cm:
                led.ask(check, 0.10)
            self.assertEqual(cm.exception.why, sl.NO_PRICE)
        t = led.tonight()
        self.assertEqual(t["spent_usd"], 0.5)
        self.assertEqual(t["unpriced"]["model"], "gemini")

    def test_zero_for_a_call_that_used_tokens_is_no_price(self):
        self.assertIsNone(sl.cost_of({"total_cost_usd": 0,
                                      "usage": {"input_tokens": 12}}))
        self.assertEqual(sl.cost_of({"total_cost_usd": 0,
                                     "usage": {"input_tokens": 0, "output_tokens": 0}}), 0.0)

    def test_zero_with_no_usage_to_back_it_is_no_price(self):
        for env in ({"result": "an answer", "total_cost_usd": 0},
                    {"total_cost_usd": 0.0, "usage": {}},
                    {"total_cost_usd": 0, "usage": "none"},
                    {"total_cost_usd": 0, "usage": {"input_tokens": "?"}}):
            self.assertIsNone(sl.cost_of(env), env)

    def test_nothing_that_is_not_a_plain_number_is_a_price(self):
        for bad in ("0.20", None, True, float("nan"), float("inf"), -0.1, 10 ** 400, [0.2]):
            self.assertIsNone(sl.cost_of({"total_cost_usd": bad}), bad)
        self.assertIsNone(sl.cost_of("text"))
        self.assertIsNone(sl.cost_of(None))

    def test_a_failed_call_counts_its_hold_but_the_night_goes_on(self):
        led = self.ledger(10.0)
        h = led.ask("a", 0.50)
        self.assertEqual(led.settle(h, None, answered=False), 0.50)
        led.ask("a", 0.50)
        self.assertIsNone(led.tonight()["unpriced"])

    def test_a_ledger_that_cannot_be_read_grants_nothing(self):
        self.dir.mkdir(parents=True)
        (self.dir / sl.LEDGER_NAME).write_text("{not json")
        with self.assertRaises(sl.Stopped) as cm:
            self.ledger(10.0).ask("a", 0.10)
        self.assertEqual(cm.exception.why, sl.NO_PRICE)


class TheGuardedCaller(Base):
    def test_it_asks_before_calling_and_never_calls_when_refused(self):
        calls = []
        call = sl.guarded(lambda p, **kw: calls.append(p) or PRICED,
                          self.ledger(0.01), "a", hold_usd=0.50)
        with self.assertRaises(sl.Stopped):
            call("prompt", model="sonnet")
        self.assertEqual(calls, [])

    def test_it_settles_what_came_back(self):
        led = self.ledger(10.0)
        call = sl.guarded(lambda p, **kw: PRICED, led, "a", hold_usd=0.50)
        self.assertEqual(call("p", model="sonnet"), PRICED)
        self.assertEqual(led.tonight()["spent_usd"], 0.2)

    def test_an_empty_answer_is_a_failed_call_not_a_missing_price(self):
        led = self.ledger(10.0)
        sl.guarded(lambda p, **kw: {}, led, "a", hold_usd=0.50)("p")
        t = led.tonight()
        self.assertEqual((t["spent_usd"], t["unpriced"]), (0.5, None))

    def test_a_caller_that_raises_still_counts_its_hold(self):
        led = self.ledger(10.0)

        def boom(p, **kw):
            raise TimeoutError("slow")
        call = sl.guarded(boom, led, "a", hold_usd=0.50)
        with self.assertRaises(TimeoutError):
            call("p")
        t = led.tonight()
        self.assertEqual((t["spent_usd"], t["held_usd"]), (0.5, 0))
        self.assertEqual(call.counted, 0.5)

    def test_a_ledger_error_never_hides_why_the_call_failed(self):
        led = self.ledger(10.0)

        def boom(p, **kw):
            raise KeyboardInterrupt

        with mock.patch.object(led, "settle", side_effect=OSError("disk full")):
            with self.assertRaises(KeyboardInterrupt):
                sl.guarded(boom, led, "a", hold_usd=0.50)("p")

    def test_counted_is_what_the_ledger_counted(self):
        led = self.ledger(10.0)
        call = sl.guarded(lambda p, **kw: PRICED, led, "a", hold_usd=0.50)
        call("p")
        failed = sl.guarded(lambda p, **kw: {}, led, "a", hold_usd=0.50)
        failed("p")
        self.assertEqual((call.counted, failed.counted), (0.2, 0.5))


class TheNight(Base):
    def test_an_evening_and_the_next_morning_are_one_night(self):
        led = self.ledger(1.0)
        led.settle(led.ask("a", 0.60), {"total_cost_usd": 0.60})
        self.now = at(2026, 12, 10, 8)
        with self.assertRaises(sl.Stopped):
            led.ask("a", 0.60)
        self.assertEqual(sl.night_of(self.now), "2026-12-09")

    def test_the_next_afternoon_starts_a_new_night(self):
        led = self.ledger(1.0)
        led.settle(led.ask("a", 0.60), {"total_cost_usd": 0.60})
        self.now = at(2026, 12, 10, 13)
        led.ask("a", 0.60)
        self.assertEqual(led.tonight()["night"], "2026-12-10")

    def test_old_nights_are_dropped(self):
        led = self.ledger(1.0)
        for d in range(1, 21):
            self.now = at(2026, 11, d, 23)
            led.settle(led.ask("a", 0.10), {"total_cost_usd": 0.10})
        nights = json.loads((self.dir / sl.LEDGER_NAME).read_text())["nights"]
        self.assertEqual(len(nights), sl.KEEP_NIGHTS)
        self.assertEqual(max(nights), "2026-11-20")


class TheCapItself(unittest.TestCase):
    def cap_with(self, value):
        with tempfile.TemporaryDirectory() as d:
            if value is not ...:
                pathlib.Path(d, ".agentm-config.json").write_text(
                    json.dumps({sl.CONFIG_KEY: value}))
            return sl.configured_cap(pathlib.Path(d))

    def test_ten_dollars_unless_set(self):
        self.assertEqual(self.cap_with(...), 10.0)

    def test_a_set_number_is_the_cap_zero_included(self):
        self.assertEqual(self.cap_with(0.01), 0.01)
        self.assertEqual(self.cap_with(0), 0.0)

    def test_a_typo_never_lifts_the_cap(self):
        for bad in ("ten", None, True, -1, [5]):
            self.assertEqual(self.cap_with(bad), 10.0, bad)

    def test_the_ledger_lives_in_the_runners_state_folder(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, {"AGENTM_RUNNER_HOME": d}):
            self.assertEqual(sl.default_state_dir(), pathlib.Path(d) / "state")


class TheReport(Base):
    def test_it_prints_tonights_spending_and_each_stop(self):
        led = self.ledger(0.01)
        with self.assertRaises(sl.Stopped):
            led.ask("canary", 0.10)
        out = []
        real = sl.Ledger
        with mock.patch.object(sl, "Ledger", lambda: real(
                self.dir, cap=0.01, clock=lambda: self.now)), \
                mock.patch("builtins.print", lambda *a, **k: out.append(a[0])):
            self.assertEqual(sl.main(["--json"]), 0)
        got = json.loads(out[0])
        self.assertEqual(got["stops"][0]["why"], sl.CAP)
        self.assertEqual(got["cap_usd"], 0.01)


class QuotaMode(unittest.TestCase):
    """Task 227: the cap is the night's share of the Claude week once it has a price."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = pathlib.Path(self.tmp.name)
        self.dir = root / "runner-state"
        self.snaps = root / "rate-limits.jsonl"
        (root / "prefix").mkdir()
        (root / "prefix" / ".agentm-config.json").write_text('{"dreaming.claude_share": true}', encoding="utf-8")
        env = mock.patch.dict(os.environ, {
            "AGENTM_STATE_DIR": str(root / "engine"), "AGENTM_RATE_LIMITS_LOG": str(self.snaps),
            "AGENTM_INSTALL_PREFIX": str(root / "prefix"), "AGENTM_RUNNER_HOME": str(root / "runner")})
        env.start()
        self.addCleanup(env.stop)
        self.now = at(2026, 12, 9, 23)

    def price(self, per_pct):
        """Four pairs of snapshots an hour before `now`, each percent costing `per_pct` dollars."""
        rows = [{"t": self.now - 3600 + i * 60, "session_id": "s", "cost_usd": 1.0 + i * per_pct,
                 "seven_day": {"pct": 10.0 + i, "resets_at": 1_800_000_000}} for i in range(5)]
        self.snaps.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def ledger(self):
        return sl.Ledger(self.dir, clock=lambda: self.now)

    def test_without_a_price_the_fixed_cap_stands_in_and_says_so(self):
        led = self.ledger()
        self.assertEqual((led.mode, led.cap), ("fallback", sl.DEFAULT_CAP_USD))
        self.assertIn("old dollar limits apply", led.tonight()["note"])

    def test_with_a_price_the_cap_is_the_share_of_the_week_in_dollars(self):
        self.price(2.0)
        led = self.ledger()
        self.assertEqual(led.mode, "quota")
        self.assertAlmostEqual(led.cap, 20.0)   # 10 percent of the week at 2 dollars a percent

    def test_a_claude_week_at_the_floor_caps_the_night_at_nothing_even_unpriced(self):
        row = {"t": self.now - 600, "session_id": "s", "cost_usd": 1.0,
               "seven_day": {"pct": 91.0, "resets_at": 1_800_000_000}}
        self.snaps.write_text(json.dumps(row) + "\n", encoding="utf-8")
        led = self.ledger()
        self.assertEqual((led.mode, led.cap), ("quota", 0.0))
        self.assertIn("floor", led.tonight()["note"])

    def test_what_the_run_used_in_the_six_nights_before_comes_off(self):
        self.price(2.0)
        self.dir.mkdir(parents=True)
        (self.dir / sl.LEDGER_NAME).write_text(json.dumps({"nights": {
            "2026-12-08": {"spent_usd": 6.0}, "2026-12-09": {"spent_usd": 99.0},
            "2026-11-20": {"spent_usd": 50.0}}}), encoding="utf-8")
        self.assertAlmostEqual(self.ledger().cap, 14.0)  # tonight (12-09) and old nights not subtracted

    def test_a_week_already_spent_stops_every_call_as_budget_not_cap(self):
        self.price(2.0)
        self.dir.mkdir(parents=True)
        (self.dir / sl.LEDGER_NAME).write_text(json.dumps({"nights": {
            "2026-12-08": {"spent_usd": 40.0}}}), encoding="utf-8")
        led = self.ledger()
        self.assertEqual(led.cap, 0.0)
        with self.assertRaises(sl.Stopped) as cm:
            led.ask("lesson-compile", 0.10)
        self.assertEqual(cm.exception.why, sl.BUDGET)
        self.assertIn("share of the Claude week", str(cm.exception))

    def test_the_night_notes_when_its_calls_began_and_ended(self):
        led = sl.Ledger(self.dir, cap=5.0, clock=lambda: self.now)
        hold = led.ask("c", 1.0)
        self.now += 90
        led.settle(hold, {"total_cost_usd": 0.2, "usage": {"input_tokens": 5}})
        n = json.loads((self.dir / sl.LEDGER_NAME).read_text(encoding="utf-8"))["nights"]["2026-12-09"]
        self.assertEqual(n["last_at"] - n["first_at"], 90)

    def test_record_books_spending_without_asking_and_left_reads_the_rest(self):
        led = sl.Ledger(self.dir, cap=1.0, clock=lambda: self.now)
        led.record("lesson-compile", 1.5)
        self.assertEqual(led.left(), 0.0)
        t = led.tonight()
        self.assertEqual((t["spent_usd"], t["by_check"]), (1.5, {"lesson-compile": 1.5}))
        self.assertEqual(sl.Ledger(self.dir, cap=4.0, clock=lambda: self.now).left(), 2.5)


class TheDaemonsCalls(unittest.TestCase):
    """Task 229: the Go daemon's calls ask, settle and release through the CLI."""

    # QuotaMode's scratch homes and pricing, without re-running its tests.
    setUp = QuotaMode.setUp
    price = QuotaMode.price
    ledger = QuotaMode.ledger

    def night(self):
        return json.loads((self.dir / sl.LEDGER_NAME).read_text(encoding="utf-8"))["nights"]["2026-12-09"]

    def test_in_quota_mode_a_call_holds_and_settles_its_cost_under_its_job(self):
        self.price(2.0)
        led = self.ledger()
        ans = sl.daemon_ask(led, "agentmd classify-unfiled", model="opus")
        self.assertTrue(ans["go"])
        self.assertEqual((ans["mode"], ans["hold"]["usd"]), ("quota", sl.DAEMON_HOLD_USD))
        self.now += 30
        sl.daemon_settle(led, "agentmd classify-unfiled", ans["hold"], PRICED)
        n = self.night()
        self.assertEqual((n["spent_usd"], n["calls"], n["holds"]), (0.2, 1, {}))
        self.assertEqual(n["by_check"], {"agentmd classify-unfiled": 0.2})
        self.assertEqual(n["last_at"] - n["first_at"], 30)

    def test_in_fallback_a_call_runs_unheld_and_is_recorded(self):
        led = self.ledger()
        ans = sl.daemon_ask(led, "agentmd crystallize")
        self.assertEqual((ans["go"], ans["mode"], ans["hold"]), (True, "fallback", None))
        sl.daemon_settle(led, "agentmd crystallize", None, PRICED)
        self.assertEqual(self.night()["by_check"], {"agentmd crystallize": 0.2})

    def test_a_spent_night_refuses_and_the_stop_is_recorded(self):
        self.price(2.0)
        self.dir.mkdir(parents=True)
        (self.dir / sl.LEDGER_NAME).write_text(json.dumps({"nights": {
            "2026-12-09": {"spent_usd": 19.98}}}), encoding="utf-8")
        ans = sl.daemon_ask(self.ledger(), "agentmd judge-ideas")
        self.assertFalse(ans["go"])
        self.assertEqual((ans["why"], ans["floor"]), (sl.BUDGET, False))
        self.assertIn("share of the Claude week", ans["message"])
        self.assertIn("agentmd judge-ideas: budget", self.night()["stops"])

    def test_a_week_at_the_floor_refuses_and_says_floor(self):
        row = {"t": self.now - 600, "session_id": "s", "cost_usd": 1.0,
               "seven_day": {"pct": 92.0, "resets_at": 1_800_000_000}}
        self.snaps.write_text(json.dumps(row) + "\n", encoding="utf-8")
        ans = sl.daemon_ask(self.ledger(), "agentmd classify-unfiled")
        self.assertFalse(ans["go"])
        self.assertTrue(ans["floor"])
        self.assertIn("floor", ans["message"])

    def test_an_unreadable_ledger_refuses_in_quota_mode(self):
        self.price(2.0)
        led = self.ledger()
        self.assertEqual(led.mode, "quota")
        (self.dir).mkdir(parents=True, exist_ok=True)
        (self.dir / sl.LEDGER_NAME).write_text("not json", encoding="utf-8")
        ans = sl.daemon_ask(led, "agentmd x")
        self.assertEqual((ans["go"], ans["why"]), (False, sl.NO_PRICE))

    def test_a_failed_call_counts_its_hold(self):
        self.price(2.0)
        led = self.ledger()
        hold = sl.daemon_ask(led, "agentmd classify-unfiled")["hold"]
        self.assertEqual(sl.daemon_settle(led, "agentmd classify-unfiled", hold, None, failed=True),
                         sl.DAEMON_HOLD_USD)
        self.assertIsNone(self.night()["unpriced"])

    def cli(self, *args, stdin=""):
        return subprocess.run([sys.executable, str(_HEALTH / "spend_ledger.py"), *args],
                              input=stdin, capture_output=True, text=True, encoding="utf-8")

    def test_the_cli_round_trip_asks_settles_and_releases(self):
        # The CLI runs on the real clock: price the week then, and read tonight's key.
        self.now = time.time()
        self.price(2.0)
        state = pathlib.Path(os.environ["AGENTM_RUNNER_HOME"]) / "state"
        p = self.cli("ask", "--check", "agentmd classify-unfiled", "--model", "opus")
        self.assertEqual(p.returncode, 0, p.stderr)
        ans = json.loads(p.stdout)
        self.assertTrue(ans["go"], ans)
        p = self.cli("settle", "--check", "agentmd classify-unfiled", "--hold", json.dumps(ans["hold"]),
                     stdin=json.dumps(PRICED))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), {"counted_usd": 0.2})
        ans2 = json.loads(self.cli("ask", "--check", "agentmd classify-unfiled").stdout)
        p = self.cli("release", "--hold", json.dumps(ans2["hold"]))
        self.assertEqual(p.returncode, 0, p.stderr)
        n = json.loads((state / sl.LEDGER_NAME).read_text(encoding="utf-8"))["nights"][sl.night_of(self.now)]
        self.assertEqual((n["spent_usd"], n["holds"]), (0.2, {}))

    def test_the_cli_exits_non_zero_on_a_malformed_hold(self):
        p = self.cli("release", "--hold", "{not json")
        self.assertEqual(p.returncode, 2)
        self.assertIn("spend ledger:", p.stderr)


if __name__ == "__main__":
    unittest.main()
