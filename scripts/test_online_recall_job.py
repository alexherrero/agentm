#!/usr/bin/env python3
"""The nightly pass: does it accumulate, and does it stop when told?

Three properties carry this. It must judge only what is new, or it spends every
night re-learning the same thing. It must stop at its cap, because unattended
and uncapped it is a three-figure monthly bill. And it must never rewrite a
verdict, because a pool whose old entries change is a mixture of measurements
from an instrument known to drift.
"""
from __future__ import annotations

import datetime
import json
import pathlib
import sys
import os
import tempfile
import unittest
from unittest import mock

_REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "scripts" / "health"))

import online_recall_job as job  # noqa: E402
import spend_ledger  # noqa: E402
import sufficient_context as sc  # noqa: E402


def turns(n, start=0):
    return [{"session": f"s{i}", "ts": f"t{i}", "prompt_hash": f"h{i}",
             "_prompt": f"question {i}", "_injected": "some notes",
             "arm": "hybrid"}
            for i in range(start, start + n)]


class TheAccumulation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = pathlib.Path(self.tmp.name)
        # The night's spend ledger and its cap live in a scratch folder, never
        # the machine's. These tests are about the judge's own rules, so the
        # shared cap is set out of their way; StopsWhenTheLedgerSays tests it.
        prefix = self.vault / "prefix"
        prefix.mkdir()
        (prefix / ".agentm-config.json").write_text(json.dumps(
            {spend_ledger.CONFIG_KEY: 1000.0}))
        env = mock.patch.dict(os.environ, {
            "AGENTM_RUNNER_HOME": str(self.vault / "runner"),
            "AGENTM_INSTALL_PREFIX": str(prefix)})
        env.start()
        self.addCleanup(env.stop)
        self._iter = job.recall_traffic.iter_injections
        self._call = sc.completeness_grade._call_claude_json
        sc.completeness_grade._call_claude_json = lambda _p, **_kw: {
            "result": '{"verdict": "insufficient", "missing": ["x"]}',
            "total_cost_usd": 0.20}

    def tearDown(self):
        job.recall_traffic.iter_injections = self._iter
        sc.completeness_grade._call_claude_json = self._call
        self.tmp.cleanup()

    def _serve(self, ts):
        job.recall_traffic.iter_injections = lambda **_kw: iter(ts)

    def test_a_second_night_judges_only_what_is_new(self):
        # Re-judging the same turns burns money to learn nothing; the whole
        # point of a schedule here is that the sample grows.
        self._serve(turns(5))
        first = job.run(self.vault, cap=10.0)
        self.assertEqual(first["judged_tonight"], 5)

        self._serve(turns(8))          # three of them new
        second = job.run(self.vault, cap=10.0)
        self.assertEqual(second["judged_tonight"], 3)
        self.assertEqual(second["pool_total"], 8)

    def test_nothing_new_costs_nothing(self):
        self._serve(turns(4))
        job.run(self.vault, cap=10.0)
        again = job.run(self.vault, cap=10.0)
        self.assertEqual(again["judged_tonight"], 0)
        self.assertEqual(again["cost_usd"], 0.0)

    def test_it_stops_at_the_cap_and_says_what_is_left(self):
        # $0.20 a turn against a $1 cap: five turns, and the rest named as
        # waiting rather than silently dropped.
        self._serve(turns(40))
        got = job.run(self.vault, cap=1.0)
        self.assertEqual(got["judged_tonight"], 5)
        self.assertEqual(got["unjudged_remaining"], 35)

    def test_the_pool_never_shrinks(self):
        # A pool that dropped aged-out traffic would make the interval widen
        # and narrow for reasons unrelated to recall.
        self._serve(turns(6))
        job.run(self.vault, cap=10.0)
        self._serve(turns(3, start=100))     # entirely different turns
        got = job.run(self.vault, cap=10.0)
        self.assertEqual(got["pool_total"], 9)

    def test_an_existing_verdict_is_never_rewritten(self):
        self._serve(turns(3))
        job.run(self.vault, cap=10.0)
        before = json.loads(job.pool_path(self.vault).read_text())["rows"]
        # A judge that would now answer differently.
        sc.completeness_grade._call_claude_json = lambda _p, **_kw: {
            "result": '{"verdict": "sufficient"}', "total_cost_usd": 0.20}
        job.run(self.vault, cap=10.0)
        after = json.loads(job.pool_path(self.vault).read_text())["rows"]
        self.assertEqual([r["verdict"] for r in before],
                         [r["verdict"] for r in after[:len(before)]])

    def test_machine_prompts_never_enter_the_pool(self):
        # A third of live retrievals fire on task notifications; judging them
        # would spend the budget on text nobody typed.
        ts = turns(2) + [{"session": "s9", "ts": "t9", "prompt_hash": "h9",
                          "_prompt": "<task-notification> done",
                          "_injected": "notes", "arm": "hybrid"}]
        self._serve(ts)
        got = job.run(self.vault, cap=10.0)
        self.assertEqual(got["judged_tonight"], 2)

    def test_the_pool_lands_in_the_agentm_projects_labelling_folder(self):
        # The labelling artifacts moved into projects/agentm/labelling/ with the
        # projects merge; the old spelling re-created `desk/` at the vault root,
        # outside every space the vault declares.
        self._serve(turns(1))
        job.run(self.vault, cap=10.0)
        self.assertTrue((self.vault / "projects" / "agentm" / "labelling"
                         / "online-recall-pool.json").is_file())
        self.assertFalse((self.vault / "desk").exists())

    def test_every_run_is_recorded_even_an_empty_one(self):
        # A job that stopped running should be visible as a gap in the log,
        # not as silence.
        self._serve(turns(2))
        job.run(self.vault, cap=10.0)
        job.run(self.vault, cap=10.0)
        runs = json.loads(job.pool_path(self.vault).read_text())["runs"]
        self.assertEqual(len(runs), 2)
        self.assertEqual(runs[1]["judged"], 0)

    def test_turns_are_keyed_on_the_sampler_key_not_the_prompt_hash(self):
        # 32 prompt hashes cover 83 turns in the real corpus, so a hash-keyed
        # check would skip turns it had never judged.
        same_hash = [
            {"session": "a", "ts": "1", "prompt_hash": "SAME",
             "_prompt": "q", "_injected": "n", "arm": "hybrid"},
            {"session": "b", "ts": "2", "prompt_hash": "SAME",
             "_prompt": "q", "_injected": "n", "arm": "hybrid"},
        ]
        self._serve(same_hash)
        got = job.run(self.vault, cap=10.0)
        self.assertEqual(got["judged_tonight"], 2)


class AFailedCallIsNotAVerdict(TheAccumulation):
    """A call with no verdict is kept apart, retried a little, and never
    counted. Inherits the whole accumulation contract: none of it may bend."""

    NOW = 1_800_000_000.0

    @staticmethod
    def _fails(_p, **_kw):
        # A refused call uses no tokens, and its usage says so; a zero with no
        # usage behind it would read as no price and stop the night.
        return {"result": "Not logged in", "total_cost_usd": 0.0,
                "usage": {"input_tokens": 0, "output_tokens": 0}}

    @staticmethod
    def _answers(_p, **_kw):
        return {"result": '{"verdict": "sufficient"}', "total_cost_usd": 0.20}

    def _judge_with(self, fn):
        sc.completeness_grade._call_claude_json = fn

    def _turns(self, n, days_old=1, start=0):
        ts = datetime.datetime.fromtimestamp(
            self.NOW - days_old * 86400, datetime.timezone.utc)
        return [{**t, "ts": ts.isoformat().replace("+00:00", "Z")}
                for t in turns(n, start)]

    def _pool(self):
        return json.loads(job.pool_path(self.vault).read_text())

    def test_a_failed_call_is_not_counted_and_is_asked_again(self):
        self._serve(self._turns(1))
        self._judge_with(self._fails)
        got = job.run(self.vault, cap=10.0, now=self.NOW)
        self.assertEqual((got["judged_tonight"], got["pool_total"]), (0, 0))
        self.assertEqual((got["failed_tonight"], got["pool_failed"]), (1, 1))
        self._judge_with(self._answers)
        got = job.run(self.vault, cap=10.0, now=self.NOW + 86400)
        self.assertEqual((got["judged_tonight"], got["pool_total"]), (1, 1))
        # And having answered, it is done.
        got = job.run(self.vault, cap=10.0, now=self.NOW + 2 * 86400)
        self.assertEqual(got["judged_tonight"], 0)

    def test_an_old_pools_failed_rows_leave_the_count_and_are_kept(self):
        # The live pool on 2026-11-30: failures sitting among the verdicts.
        path = job.pool_path(self.vault)
        path.parent.mkdir(parents=True)
        bad = [{"turn_key": f"s{i}:t{i}", "verdict": None, "ts": f"t{i}",
                "failures": 1} for i in range(4)]
        good = [{"turn_key": f"s{i}:t{i}", "verdict": v, "ts": f"t{i}"}
                for i, v in enumerate(("sufficient", "insufficient", "n/a"),
                                      start=4)]
        path.write_text(json.dumps({"rows": bad + good, "runs": []}))
        self._serve([])
        got = job.run(self.vault, cap=10.0, now=self.NOW)
        self.assertEqual((got["pool_total"], got["pool_failed"]), (3, 4))
        self.assertEqual(self._pool()["rows"], good)
        self.assertEqual(self._pool()["failed"], bad)
        # A second load moves nothing and duplicates nothing.
        job.run(self.vault, cap=10.0, now=self.NOW)
        self.assertEqual(self._pool()["failed"], bad)

    def test_old_failures_are_not_retried_and_do_not_return_as_new(self):
        old = self._turns(50, days_old=job.RETRY_DAYS + 1)
        path = job.pool_path(self.vault)
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"rows": [
            {"turn_key": sc.turn_key(t), "verdict": None, "ts": t["ts"]}
            for t in old], "runs": []}))
        self._serve(old + self._turns(2, start=100))
        self._judge_with(self._answers)
        got = job.run(self.vault, cap=10.0, now=self.NOW)
        self.assertEqual(got["judged_tonight"], 2)

    def test_retries_cannot_take_the_night(self):
        path = job.pool_path(self.vault)
        path.parent.mkdir(parents=True)
        recent = self._turns(40)
        path.write_text(json.dumps({"rows": [
            {"turn_key": sc.turn_key(t), "verdict": None, "ts": t["ts"]}
            for t in recent], "runs": []}))
        self._serve(recent + self._turns(40, start=100))
        self._judge_with(self._answers)
        # Just under $2, so ten calls at $0.20 reach it whatever the rounding.
        job.run(self.vault, cap=1.95, now=self.NOW)
        keys = [r["turn_key"].split(":")[0] for r in self._pool()["rows"]]
        self.assertEqual(len(keys), 10)
        retried = [k for k in keys if int(k[1:]) < 100]
        self.assertEqual(len(retried), job.RETRIES_PER_NIGHT)

    def test_a_turn_that_always_fails_is_given_up_on(self):
        self._serve(self._turns(1))
        self._judge_with(self._fails)
        calls = []
        for _ in range(job.MAX_ATTEMPTS + 2):
            calls.append(
                job.run(self.vault, cap=10.0, now=self.NOW)["failed_tonight"])
        self.assertEqual(calls, [1] * job.MAX_ATTEMPTS + [0, 0])

    def test_a_dead_login_ends_the_night_early(self):
        # The night of 2026-10-31 asked 1,928 turns and every call failed.
        self._serve(self._turns(60))
        self._judge_with(self._fails)
        got = job.run(self.vault, cap=2.0, now=self.NOW)
        self.assertEqual(got["failed_tonight"], job.STOP_AFTER_FAILURES)
        self.assertTrue(got["stopped_on_failures"])
        self.assertEqual(got["unjudged_remaining"],
                         60 - job.STOP_AFTER_FAILURES)
        # The turns it never asked are untouched and come first-class tomorrow.
        self._judge_with(self._answers)
        got = job.run(self.vault, cap=100.0, now=self.NOW)
        self.assertGreaterEqual(got["judged_tonight"], 55)


class StopsWhenTheLedgerSays(TheAccumulation):
    """The judge asks the night's shared ledger before every call (task 212
    step 5), and the ledger's word ends the night."""

    def ledger(self, cap):
        return spend_ledger.Ledger(self.vault / "ledger", cap=cap)

    def test_a_one_cent_cap_stops_it_before_any_call(self):
        calls = []
        sc.completeness_grade._call_claude_json = lambda _p, **_kw: calls.append(1) or {
            "result": '{"verdict": "insufficient", "missing": ["x"]}',
            "total_cost_usd": 0.20}
        self._serve(turns(5))
        ledger = self.ledger(0.01)
        got = job.run(self.vault, cap=2.0, ledger=ledger)
        self.assertEqual(calls, [])
        self.assertEqual(got["judged_tonight"], 0)
        self.assertEqual(got["stopped_by_ledger"]["why"], spend_ledger.CAP)
        self.assertIn("stopped at cap", got["stopped_by_ledger"]["said"])
        self.assertEqual(got["unjudged_remaining"], 5)
        # The page reads the stop from the ledger, and from the pool's run.
        stops = ledger.tonight()["stops"]
        self.assertEqual([(s["check"], s["why"]) for s in stops],
                         [(job.CHECK, spend_ledger.CAP)])
        run = json.loads(job.pool_path(self.vault).read_text())["runs"][-1]
        self.assertEqual(run["stopped_by_ledger"]["why"], spend_ledger.CAP)

    def test_what_another_check_spent_counts_against_the_judge(self):
        ledger = self.ledger(1.0)
        other = ledger.ask("canary", 0.60)
        ledger.settle(other, {"total_cost_usd": 0.60})
        self._serve(turns(10))
        got = job.run(self.vault, cap=2.0, ledger=ledger)
        # $0.40 of room and a $0.50 hold per call: nothing is asked.
        self.assertEqual(got["judged_tonight"], 0)
        self.assertEqual(got["stopped_by_ledger"]["why"], spend_ledger.CAP)

    def test_a_judge_that_reports_no_price_stops_after_one_call(self):
        # agy reports no cost. Counting it as zero would let it run unbounded.
        calls = []
        sc.completeness_grade._call_claude_json = lambda _p, **_kw: calls.append(1) or {
            "result": '{"verdict": "insufficient", "missing": ["x"]}'}
        self._serve(turns(10))
        ledger = self.ledger(10.0)
        got = job.run(self.vault, cap=2.0, ledger=ledger)
        self.assertEqual(len(calls), 1)
        self.assertEqual(got["stopped_by_ledger"]["why"], spend_ledger.NO_PRICE)
        self.assertEqual(ledger.tonight()["spent_usd"], job.HOLD_PER_CALL_USD)
        # The runner is told what the ledger counted, not the $0 reported.
        self.assertEqual((got["cost_usd"], got["ledger_usd"]),
                         (0.0, job.HOLD_PER_CALL_USD))

    def test_a_gemini_judge_is_asked_for_a_gemini_model(self):
        asked = []

        def judge(_prompt, *, model, **_kw):
            asked.append(model)
            return {"result": '{"verdict": "sufficient"}', "total_cost_usd": 0.0}

        self._serve(turns(2))
        with mock.patch.dict(sc.JUDGES, {"gemini": judge}), \
                mock.patch.object(sc, "agy_judge_model", lambda model=None: ("Gemini Test (Medium)", "")):
            job.run(self.vault, cap=10.0, judge="gemini", ledger=self.ledger(10.0))
        self.assertEqual(set(asked), {"Gemini Test (Medium)"})

    def test_with_no_gemini_model_the_job_asks_nothing_and_says_why(self):
        self._serve(turns(2))
        with mock.patch.object(sc, "agy_judge_model", lambda model=None: ("", "agy serves no Helium")):
            got = job.run(self.vault, cap=10.0, judge="gemini", ledger=self.ledger(10.0))
        self.assertEqual((got["judged_tonight"], got["failed_tonight"]), (0, 0))
        self.assertIn("agy serves no Helium", got["stopped_by_ledger"]["said"])

    def test_a_ledger_that_fails_mid_run_keeps_the_verdicts_paid_for(self):
        self._serve(turns(6))
        ledger = self.ledger(10.0)
        real, n = ledger.settle, []

        def settle(*a, **k):
            n.append(1)
            if len(n) == 4:
                raise OSError("disk full")
            return real(*a, **k)
        ledger.settle = settle
        got = job.run(self.vault, cap=2.0, ledger=ledger)
        self.assertEqual(got["judged_tonight"], 3)
        self.assertEqual(got["stopped_by_ledger"]["why"], "ledger error")
        pool = json.loads(job.pool_path(self.vault).read_text())
        self.assertEqual(len(pool["rows"]), 3)
        self.assertEqual(pool["runs"][-1]["stopped_by_ledger"]["why"], "ledger error")

    def test_a_run_that_crosses_noon_charges_the_new_night(self):
        clock = [datetime.datetime(2026, 12, 10, 11, 59).timestamp()]
        ledger = spend_ledger.Ledger(self.vault / "ledger", cap=10.0,
                                     clock=lambda: clock[0])
        real = sc.completeness_grade._call_claude_json

        def call(p, **kw):
            clock[0] += 60       # each call takes a minute
            return real(p, **kw)
        sc.completeness_grade._call_claude_json = call
        self._serve(turns(3))
        job.run(self.vault, cap=2.0, ledger=ledger)
        data = json.loads(ledger.path.read_text())["nights"]
        self.assertEqual(data["2026-12-09"]["calls"], 1)
        self.assertEqual(data["2026-12-10"]["calls"], 2)

    def test_the_runner_can_read_what_it_cost(self):
        out = []
        with mock.patch.object(job, "run", lambda *a, **k: {
                "judged_tonight": 3, "failed_tonight": 0,
                "stopped_on_failures": False, "stopped_by_ledger": {
                    "why": "cap", "said": "stopped at cap: x"},
                "cost_usd": 0.6, "ledger_usd": 0.7, "pool_total": 3, "pool_scored": 3,
                "pool_failed": 0, "unjudged_remaining": 0, "pool": "p"}), \
                mock.patch("builtins.print", lambda *a, **k: out.append(" ".join(map(str, a)))), \
                mock.patch.dict(sys.modules, {"harness_memory": mock.Mock(
                    vault_path=lambda: str(self.vault))}):
            self.assertEqual(job.main([]), 0)
        self.assertIn("online-recall: stopped at cap: x", out)
        self.assertEqual(json.loads(out[-1]), {"total_cost_usd": 0.7})


if __name__ == "__main__":
    unittest.main()
