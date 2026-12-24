#!/usr/bin/env python3
"""The sufficient-context judge: its parser, its sampler, and its arithmetic.

The judge itself is a model and cannot be unit-tested. What can be tested is
everything around it, and that is where the failures this arc has actually seen
live: a malformed answer scored as zero, an excluded turn folded into a rate, a
sampler that re-samples differently on every run.

See results/online-v1/RULE-sufficient-context.md for the bars the live judge
has to clear.
"""
from __future__ import annotations

import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest

_REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "scripts" / "health"))

import sufficient_context as sc  # noqa: E402


class TheParser(unittest.TestCase):
    def test_a_plain_sufficient_verdict(self):
        self.assertEqual(sc.parse_verdict('{"verdict": "sufficient"}'),
                         {"verdict": "sufficient", "missing": []})

    def test_prose_around_the_json_is_tolerated(self):
        got = sc.parse_verdict('Here you go:\n{"verdict": "n/a"}\nhope that helps')
        self.assertEqual(got["verdict"], "n/a")

    def test_a_rejection_must_name_the_gap(self):
        # Borrowed from grounding.go: a rejection with nothing named is a judge
        # that disliked the context, not one that found a problem.
        #
        # Still not a verdict — it now records what it would have been, because
        # this demand applies to `insufficient` alone, so anything that makes
        # the judge terser drops those selectively and pushes the rate toward
        # "sufficient".
        for bad in ('{"verdict": "insufficient"}',
                    '{"verdict": "insufficient", "missing": []}'):
            got = sc.parse_verdict(bad)
            self.assertIsNone(got["verdict"], bad)
            self.assertEqual(got["dropped_as"], "insufficient")
        good = sc.parse_verdict(
            '{"verdict": "insufficient", "missing": ["a date"]}')
        self.assertEqual(good["verdict"], "insufficient")

    def test_a_dropped_verdict_never_counts_as_an_answer(self):
        got = sc.judge_turn({"prompt_hash": "abc", "_prompt": "q",
                             "_injected": "c"}, replicates=2,
                            caller=lambda _p, **_kw: {
                                "result": '{"verdict": "insufficient"}'})
        self.assertIsNone(got["verdict"])
        self.assertEqual(got["failures"], 2)
        self.assertEqual(got["failed_as"], ["insufficient"])

    def test_an_unknown_verdict_is_not_a_verdict(self):
        self.assertIsNone(sc.parse_verdict('{"verdict": "maybe"}'))
        self.assertIsNone(sc.parse_verdict('{"verdict": true}'))

    def test_junk_is_none_rather_than_a_guess(self):
        for junk in ("", "I think it is sufficient", "{not json", "[1,2]", None):
            self.assertIsNone(sc.parse_verdict(junk), junk)

    def test_a_missing_field_of_the_wrong_shape_is_rejected(self):
        self.assertIsNone(
            sc.parse_verdict('{"verdict": "insufficient", "missing": "a date"}'))


class TheSampler(unittest.TestCase):
    def test_it_picks_the_same_turns_every_run(self):
        keys = [f"session-{i}:2026-08-29T0{i}:00:00Z" for i in range(50)]
        first = [k for k in keys if sc.sample_every(5)(k)]
        second = [k for k in keys if sc.sample_every(5)(k)]
        self.assertEqual(first, second)
        self.assertTrue(first, "a sampler that selects nothing proves nothing")

    def test_it_spreads_evenly_on_the_keys_that_break_the_raw_hash(self):
        # FNV-1a's low bit is close to input parity, so `h % 10` on keys shaped
        # `s0:t0, s1:t1, …` lands only on even residues and a 1-in-10 sample
        # takes one in five. Measured before the finalizer went in:
        # [401, 0, 377, 0, 401, 0, 410, 0, 411, 0].
        keys = [f"s{i}:t{i}" for i in range(2000)]
        picked = sum(1 for k in keys if sc.sample_every(10)(k))
        self.assertGreater(picked, 140)
        self.assertLess(picked, 260)

    def test_no_residue_is_starved(self):
        # The failure this guards is not "the count is off" but "half the key
        # space can never be selected", which a count alone can miss. Asserted
        # through `sample_every`, not `_mix` — reaching past the sampler into
        # its helper let a mutation that dropped the finalizer from the real
        # path stay green.
        keys = [f"s{i}:t{i}" for i in range(2000)]
        half = sum(1 for k in keys if sc.sample_every(2)(k))
        # Without the finalizer FNV-1a's low bit tracks input parity, and on
        # these keys every hash came out even: a "one in two" sample took all
        # 2000. Anything near 0% or 100% means the modulus is reading structure
        # rather than a hash.
        self.assertGreater(half, 800)
        self.assertLess(half, 1200)

    def test_every_residue_class_is_reachable_through_the_sampler(self):
        keys = [f"s{i}:t{i}" for i in range(2000)]
        # If a residue class were unreachable, one of these divisors would
        # select nothing at all.
        for n in (2, 4, 10):
            picked = sum(1 for k in keys if sc.sample_every(n)(k))
            self.assertGreater(picked, len(keys) / n * 0.6, f"1-in-{n}")
            self.assertLess(picked, len(keys) / n * 1.6, f"1-in-{n}")

    def test_the_degenerate_settings_match_the_daemon(self):
        self.assertTrue(sc.sample_every(1)("anything"))
        self.assertFalse(sc.sample_every(0)("anything"))
        self.assertFalse(sc.sample_every(-3)("anything"))

    def test_the_key_is_the_turn_not_the_query(self):
        # The same prompt asked twice is two turns with two contexts. Keying on
        # the prompt hash would judge one and skip the other, which is sampling
        # contexts by their queries.
        a = {"session": "s1", "ts": "t1", "prompt_hash": "same"}
        b = {"session": "s2", "ts": "t2", "prompt_hash": "same"}
        self.assertNotEqual(sc.turn_key(a), sc.turn_key(b))


class TheJudgeLoop(unittest.TestCase):
    def _caller(self, *answers):
        it = iter(answers)
        return lambda _p, **_kw: next(it)

    def test_use_unanimity_is_absent_at_one_replicate(self):
        # The same defect already fixed on the sufficiency axis: one answer
        # cannot disagree with itself, so True there is a statistic that
        # cannot fail, sitting where stability is looked for.
        got = sc.judge_use({"_injected": "c", "_answer": "a"}, replicates=1,
                           caller=lambda _p, **_kw: {
                               "result": '{"verdict": "unused"}'})
        self.assertNotIn("use_unanimous", got)
        two = sc.judge_use({"_injected": "c", "_answer": "a"}, replicates=2,
                           caller=lambda _p, **_kw: {
                               "result": '{"verdict": "unused"}'})
        self.assertTrue(two["use_unanimous"])

    def test_a_row_carries_the_samplers_own_key(self):
        # Keyed on the prompt hash alone, a verdict and a label can be joined
        # across two different retrievals: 32 hashes cover 83 turns here.
        a = sc.judge_turn({"prompt_hash": "same", "session": "s1", "ts": "t1",
                           "_prompt": "q", "_injected": "c"}, replicates=1,
                          caller=lambda _p, **_kw: {
                              "result": '{"verdict": "n/a"}'})
        b = sc.judge_turn({"prompt_hash": "same", "session": "s2", "ts": "t2",
                           "_prompt": "q", "_injected": "c"}, replicates=1,
                          caller=lambda _p, **_kw: {
                              "result": '{"verdict": "n/a"}'})
        self.assertEqual(a["turn"], b["turn"])
        self.assertNotEqual(a["turn_key"], b["turn_key"])

    def test_a_floor_that_never_fires_reports_no_disagreement(self):
        # With the floor at zero the disagreement equals the judged rate
        # exactly, and printing all three reads as a cross-check between two
        # signals when there is one signal and a constant.
        rows = [{"use_verdict": "used", "deterministic_used": False},
                {"use_verdict": "unused", "deterministic_used": False}]
        got = sc.cross(rows)
        self.assertNotIn("utilization_disagreement", got)
        self.assertIn("cannot corroborate", got["utilization_disagreement_note"])

    def test_a_floor_that_fires_does_report_disagreement(self):
        rows = [{"use_verdict": "used", "deterministic_used": True},
                {"use_verdict": "used", "deterministic_used": False}]
        got = sc.cross(rows)
        self.assertEqual(got["utilization_disagreement"], 0.5)

    def test_it_reports_unanimity_when_replicates_agree(self):
        got = sc.judge_turn({"prompt_hash": "abc", "_prompt": "q",
                             "_injected": "c"}, replicates=3,
                            caller=self._caller(*['{"verdict": "sufficient"}'] * 3))
        self.assertEqual(got["verdict"], "sufficient")
        self.assertTrue(got["unanimous"])
        self.assertEqual(got["failures"], 0)

    def test_a_split_is_reported_as_a_split(self):
        got = sc.judge_turn(
            {"prompt_hash": "abc", "_prompt": "q", "_injected": "c"},
            replicates=3,
            caller=self._caller('{"verdict": "sufficient"}',
                                '{"verdict": "insufficient", "missing": ["x"]}',
                                '{"verdict": "sufficient"}'))
        self.assertEqual(got["verdict"], "sufficient")
        self.assertFalse(got["unanimous"])

    def test_a_failed_call_is_counted_and_the_rest_still_answer(self):
        got = sc.judge_turn(
            {"prompt_hash": "abc", "_prompt": "q", "_injected": "c"},
            replicates=3,
            caller=self._caller("timed out", '{"verdict": "sufficient"}',
                                '{"verdict": "sufficient"}'))
        self.assertEqual(got["verdict"], "sufficient")
        self.assertEqual(got["failures"], 1)

    def test_a_turn_where_every_call_failed_has_no_verdict(self):
        # Not zero, not "insufficient". The completeness-v1 run scored failures
        # as zero and spent a day explaining a number made of timeouts.
        got = sc.judge_turn(
            {"prompt_hash": "abc", "_prompt": "q", "_injected": "c"},
            replicates=2, caller=self._caller("", "nonsense"))
        self.assertIsNone(got["verdict"])
        self.assertEqual(got["failures"], 2)

    def test_the_gap_wording_is_kept_out_of_the_persisted_fields(self):
        # The judge's wording of a gap restates the query, and the query does
        # not go to disk. Underscore-prefixed keys are stripped by the writer.
        got = sc.judge_turn(
            {"prompt_hash": "abc", "_prompt": "q", "_injected": "c"},
            replicates=1,
            caller=self._caller(
                '{"verdict": "insufficient", "missing": ["the vault path"]}'))
        persisted = {k: v for k, v in got.items() if not k.startswith("_")}
        self.assertEqual(got["missing_count"], 1)
        self.assertNotIn("the vault path", repr(persisted))


class TheCostAccounting(unittest.TestCase):
    def test_cost_is_summed_from_the_envelope_not_estimated(self):
        # The plan budgeted ~$0.014/turn. A real call with an empty prompt
        # bills about $0.14, because the CLI ships a large system prompt even
        # with `--tools none`. Estimating would have been wrong by ~30x, so the
        # number comes from the envelope.
        env = {"result": '{"verdict": "sufficient"}', "total_cost_usd": 0.05}
        got = sc.judge_turn({"prompt_hash": "abc", "_prompt": "q",
                             "_injected": "c"}, replicates=3,
                            caller=lambda _p, **_kw: env)
        self.assertEqual(got["cost_usd"], 0.15)

    def test_a_failed_turn_still_reports_what_it_spent(self):
        # A call that fails still bills. Dropping its cost would understate the
        # run by exactly the calls that went wrong.
        env = {"result": "garbage", "total_cost_usd": 0.05}
        got = sc.judge_turn({"prompt_hash": "abc", "_prompt": "q",
                             "_injected": "c"}, replicates=2,
                            caller=lambda _p, **_kw: env)
        self.assertIsNone(got["verdict"])
        self.assertEqual(got["cost_usd"], 0.10)

    def test_the_run_total_is_reported(self):
        got = sc.aggregate([{"verdict": "sufficient", "replicates": 3,
                             "unanimous": True, "cost_usd": 0.15},
                            {"verdict": "n/a", "replicates": 3,
                             "unanimous": True, "cost_usd": 0.05}])
        self.assertEqual(got["cost_usd"], 0.20)
        self.assertEqual(got["cost_per_turn_usd"], 0.1)

    def test_both_axes_are_in_the_total(self):
        # A live run summed only the sufficiency call and printed "$1.75" on
        # the same screen as "STOPPED at the $15.00 cap".
        got = sc.aggregate([{"verdict": "sufficient", "replicates": 1,
                             "cost_usd": 0.10, "use_cost_usd": 0.09}])
        self.assertEqual(got["cost_usd"], 0.19)


class TheArithmetic(unittest.TestCase):
    def test_excluded_turns_are_not_in_the_denominator(self):
        rows = [
            {"verdict": "sufficient", "replicates": 3, "unanimous": True},
            {"verdict": "insufficient", "replicates": 3, "unanimous": True},
            {"verdict": "n/a", "replicates": 3, "unanimous": True},
            {"verdict": None, "replicates": 3, "unanimous": None},
        ]
        got = sc.aggregate(rows)
        self.assertEqual(got["turns_seen"], 4)
        self.assertEqual(got["scored"], 2)
        self.assertEqual(got["sufficient_rate"], 0.5)
        self.assertEqual(got["excluded_not_an_information_need"], 1)
        self.assertEqual(got["excluded_judge_failed"], 1)

    def test_nothing_scored_is_a_note_not_a_zero(self):
        got = sc.aggregate([{"verdict": None, "replicates": 3, "unanimous": None},
                            {"verdict": "n/a", "replicates": 3, "unanimous": True}])
        self.assertNotIn("sufficient_rate", got)
        self.assertIn("note", got)

    def test_unanimity_is_reported_over_turns_that_produced_a_verdict(self):
        rows = [
            {"verdict": "sufficient", "replicates": 3, "unanimous": True},
            {"verdict": "sufficient", "replicates": 3, "unanimous": False},
            {"verdict": None, "replicates": 3, "unanimous": None},
        ]
        got = sc.aggregate(rows)
        self.assertEqual(got["unanimity_rate"], 0.5)

    def test_an_unstable_na_turn_counts_against_stability(self):
        # The failure this guards: unanimity computed over scored turns alone
        # reports 100% here, while the judge in fact disagreed with itself on
        # two thirds of what it saw. A calibration run had exactly this shape —
        # 2 of 3 n/a turns split.
        rows = [
            {"verdict": "sufficient", "replicates": 3, "unanimous": True, "scoreable_split": False},
            {"verdict": "n/a", "replicates": 3, "unanimous": False, "scoreable_split": True},
            {"verdict": "n/a", "replicates": 3, "unanimous": False, "scoreable_split": True},
        ]
        got = sc.aggregate(rows)
        self.assertEqual(got["unanimity_rate"], round(1 / 3, 4))

    def test_a_split_over_scoreability_is_reported_separately(self):
        # Disagreeing about whether a turn is an information need is not one
        # row wobbling — it moves that turn in or out of the denominator of
        # sufficient_rate, so it gets its own number.
        rows = [
            {"verdict": "sufficient", "replicates": 3, "unanimous": True, "scoreable_split": False},
            {"verdict": "insufficient", "replicates": 3, "unanimous": False,
             "scoreable_split": False},
            {"verdict": "n/a", "replicates": 3, "unanimous": False, "scoreable_split": True},
        ]
        got = sc.aggregate(rows)
        self.assertEqual(got["scoreability_split_rate"], round(1 / 3, 4))

    def test_the_judge_marks_a_scoreability_split(self):
        # End to end from the replicates, not just the aggregate: a turn whose
        # replicates straddle n/a must carry the flag.
        answers = iter(['{"verdict": "n/a"}',
                        '{"verdict": "insufficient", "missing": ["x"]}',
                        '{"verdict": "n/a"}'])
        got = sc.judge_turn({"prompt_hash": "abc", "_prompt": "q",
                             "_injected": "c"}, replicates=3,
                            caller=lambda _p, **_kw: next(answers))
        self.assertTrue(got["scoreable_split"])
        self.assertFalse(got["unanimous"])

    def test_a_turn_split_only_on_sufficiency_is_not_a_scoreability_split(self):
        answers = iter(['{"verdict": "sufficient"}',
                        '{"verdict": "insufficient", "missing": ["x"]}',
                        '{"verdict": "sufficient"}'])
        got = sc.judge_turn({"prompt_hash": "abc", "_prompt": "q",
                             "_injected": "c"}, replicates=3,
                            caller=lambda _p, **_kw: next(answers))
        self.assertFalse(got["scoreable_split"])
        self.assertFalse(got["unanimous"])

    def test_stability_is_labelled_as_measured(self):
        # `claude -p` has no temperature flag, so a reader must not take the
        # judge for deterministic just because it is a judge.
        got = sc.aggregate([{"verdict": "sufficient", "replicates": 3,
                             "unanimous": True}])
        self.assertIn("measured, not assumed", got["stability_note"])

    def test_one_replicate_reports_no_unanimity_at_all(self):
        # A single verdict cannot disagree with itself, so `unanimous` is True
        # by construction. A live run printed "judge agrees with itself: 100.0%
        # of turns, across 1 replicates" — a statistic that cannot fail, in the
        # place a reader looks for evidence of stability.
        got = sc.aggregate([{"verdict": "sufficient", "replicates": 1,
                             "unanimous": True},
                            {"verdict": "insufficient", "replicates": 1,
                             "unanimous": True}])
        self.assertNotIn("unanimity_rate", got)
        self.assertNotIn("scoreability_split_rate", got)
        self.assertIn("cannot disagree with itself", got["stability_note"])

    def test_a_missing_replicate_count_is_treated_as_one(self):
        got = sc.aggregate([{"verdict": "sufficient", "unanimous": True}])
        self.assertNotIn("unanimity_rate", got)


class TheWriter(unittest.TestCase):
    def test_a_hash_is_grouped_so_it_is_not_read_as_a_phone_number(self):
        # Sixteen bare hex characters match the repo's US-phone pattern; the
        # PII gate has stopped four pushes over exactly that.
        self.assertEqual(sc.grouped_hash("0123456789abcdef"),
                         "0123-4567-89ab-cdef")

    def test_grouping_keeps_the_value(self):
        for h in ("0123456789abcdef", "abc", ""):
            self.assertEqual(sc.grouped_hash(h).replace("-", ""), h)

    def test_the_written_rows_carry_no_text_and_no_bare_hash(self):
        # The real writer, not a copy of it — a test that reimplements the
        # serialization would pass while the writer leaked.
        rows = [{"turn": "0123456789abcdef", "verdict": "insufficient",
                 "missing_count": 1, "_missing": ["the vault path"],
                 "_prompt": "where is the vault",
                 "_injected": "the injected block"}]
        text = json.dumps(sc.persist_rows(rows))
        self.assertNotIn("the vault path", text)
        self.assertNotIn("where is the vault", text)
        self.assertNotIn("the injected block", text)
        self.assertNotIn("0123456789abcdef", text)
        self.assertIn("0123-4567-89ab-cdef", text)
        self.assertIn('"missing_count": 1', text)


class TheSpendCap(unittest.TestCase):
    def _run(self, argv, turns, per_call=0.10):
        import recall_traffic
        real_iter = recall_traffic.iter_injections
        real_call = sc.completeness_grade._call_claude_json
        recall_traffic.iter_injections = lambda **_kw: iter(turns)
        sc.completeness_grade._call_claude_json = lambda _p, **_kw: {
            "result": '{"verdict": "sufficient"}', "total_cost_usd": per_call}
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                sc.main(argv)
        finally:
            recall_traffic.iter_injections = real_iter
            sc.completeness_grade._call_claude_json = real_call
        return buf.getvalue()

    def _turns(self, n):
        return [{"session": f"s{i}", "ts": f"t{i}", "prompt_hash": f"h{i}",
                 "_prompt": "q", "_injected": "c"} for i in range(n)]

    def test_the_cap_stops_the_loop_and_says_so(self):
        # 20 turns at $0.30 each (3 replicates x $0.10) against a $1.00 cap:
        # the run must stop, and must not present its rate as a full sweep.
        out = self._run(["--sample-every", "1", "--replicates", "3",
                         "--max-spend", "1.0"], self._turns(20))
        self.assertIn("STOPPED", out)
        self.assertIn("were not judged", out)

    def test_the_truncation_reaches_the_machine_readable_summary(self):
        # Printed prose is for a person reading now; the JSON is what a
        # scheduled job and a later reader consume. A truncated sweep that says
        # so only on the terminal is a sweep that looks complete in the file.
        out = self._run(["--sample-every", "1", "--replicates", "3",
                         "--max-spend", "1.0", "--json"], self._turns(20))
        got = json.loads(out)
        self.assertEqual(got["stopped_at_spend_cap"], 1.0)
        self.assertGreater(got["turns_not_judged"], 0)

    def test_a_complete_sweep_carries_no_truncation_fields(self):
        out = self._run(["--sample-every", "1", "--replicates", "1",
                         "--max-spend", "0", "--json"], self._turns(4))
        got = json.loads(out)
        self.assertNotIn("stopped_at_spend_cap", got)
        self.assertNotIn("turns_not_judged", got)

    def test_without_a_cap_every_sampled_turn_is_judged(self):
        out = self._run(["--sample-every", "1", "--replicates", "1",
                         "--max-spend", "0"], self._turns(5))
        self.assertNotIn("STOPPED", out)
        self.assertIn("5 scored of 5", out)

    def test_the_spend_is_printed_as_measured(self):
        out = self._run(["--sample-every", "1", "--replicates", "1",
                         "--max-spend", "0"], self._turns(4))
        self.assertIn("measured not estimated", out)
        self.assertIn("$0.40", out)


class TheUseParser(unittest.TestCase):
    def test_a_claim_of_use_must_say_what_it_drew_on(self):
        # Symmetric with the sufficiency judge's rule. "Used" with nothing
        # named is a judge asserting a conclusion.
        for bad in ('{"verdict": "used"}', '{"verdict": "used", "drew_on": []}'):
            self.assertIsNone(sc.parse_use(bad)["verdict"], bad)
        self.assertEqual(
            sc.parse_use('{"verdict": "used", "drew_on": ["the vault path"]}'
                         )["verdict"], "used")

    def test_unused_needs_nothing(self):
        self.assertEqual(sc.parse_use('{"verdict": "unused"}'),
                         {"verdict": "unused", "drew_on": []})

    def test_a_sufficiency_verdict_is_not_a_use_verdict(self):
        # The two axes have disjoint vocabularies on purpose; a judge answering
        # the wrong question must not be silently accepted by the wrong parser.
        self.assertIsNone(sc.parse_use('{"verdict": "sufficient"}'))
        self.assertIsNone(sc.parse_verdict('{"verdict": "used"}'))

    def test_junk_is_none(self):
        for junk in ("", "yes it used it", "{oops", None):
            self.assertIsNone(sc.parse_use(junk), junk)


class TheUseJudge(unittest.TestCase):
    def test_it_asks_a_different_question_than_sufficiency(self):
        # The whole reason for a second call: if the utilization prompt
        # mentioned sufficiency, one answer would prime the other and the
        # crossing would measure one axis twice.
        seen = {}

        def spy(prompt, **_kw):
            seen["prompt"] = prompt
            return {"result": '{"verdict": "unused"}'}

        sc.judge_use({"_injected": "ctx", "_answer": "reply"}, caller=spy)
        self.assertNotIn("sufficient", seen["prompt"].lower())
        self.assertIn("REPLY:", seen["prompt"])
        self.assertIn("CONTEXT:", seen["prompt"])

    def test_a_failed_call_leaves_no_verdict(self):
        got = sc.judge_use({"_injected": "c", "_answer": "a"},
                           caller=lambda _p, **_kw: {"result": "junk"})
        self.assertIsNone(got["use_verdict"])
        self.assertEqual(got["use_failures"], 1)

    def test_it_carries_its_own_cost(self):
        got = sc.judge_use({"_injected": "c", "_answer": "a"}, replicates=2,
                           caller=lambda _p, **_kw: {
                               "result": '{"verdict": "unused"}',
                               "total_cost_usd": 0.04})
        self.assertEqual(got["use_cost_usd"], 0.08)

    def test_what_it_drew_on_stays_out_of_the_persisted_fields(self):
        got = sc.judge_use({"_injected": "c", "_answer": "a"},
                           caller=lambda _p, **_kw: {"result": json.dumps(
                               {"verdict": "used",
                                "drew_on": ["the operator's vault path"]})})
        self.assertNotIn("vault path", repr(sc.persist_rows([got])))


class TheQuadrant(unittest.TestCase):
    def test_all_four_corners_are_reachable(self):
        # The verification the plan asks for: each corner populates.
        self.assertEqual(sc.quadrant("sufficient", "used"), "served")
        self.assertEqual(sc.quadrant("sufficient", "unused"), "ignored")
        self.assertEqual(sc.quadrant("insufficient", "used"), "salvaged")
        self.assertEqual(sc.quadrant("insufficient", "unused"), "missed")

    def test_good_context_ignored_is_not_the_same_corner_as_bad_retrieval(self):
        # The confound this crossing exists to break. If these collapsed, a
        # model that ignores perfect context would read as a retrieval failure.
        self.assertNotEqual(sc.quadrant("sufficient", "unused"),
                            sc.quadrant("insufficient", "unused"))

    def test_an_undecided_axis_lands_nowhere(self):
        for pair in (("n/a", "used"), ("sufficient", "n/a"),
                     (None, "used"), ("sufficient", None)):
            self.assertIsNone(sc.quadrant(*pair), pair)

    def test_undecided_turns_are_counted_not_dropped(self):
        rows = [
            {"verdict": "sufficient", "use_verdict": "used"},
            {"verdict": "n/a", "use_verdict": "used"},
            {"verdict": "insufficient", "use_verdict": None},
        ]
        got = sc.cross(rows)
        self.assertEqual(got["turns"], 3)
        self.assertEqual(got["quadrants"]["served"], 1)
        self.assertEqual(got["undecided"], 2)

    def test_rates_are_over_placed_turns_not_all_turns(self):
        rows = [{"verdict": "sufficient", "use_verdict": "used"},
                {"verdict": "insufficient", "use_verdict": "unused"},
                {"verdict": "n/a", "use_verdict": "n/a"}]
        got = sc.cross(rows)
        self.assertEqual(got["quadrant_rates"]["served"], 0.5)
        self.assertEqual(got["quadrant_rates"]["missed"], 0.5)


class TheTwoUtilizationSignals(unittest.TestCase):
    def test_they_are_reported_apart_with_their_disagreement(self):
        # Never silently merged — the plan's own requirement.
        rows = [
            {"use_verdict": "used", "deterministic_used": True},
            {"use_verdict": "used", "deterministic_used": False},
            {"use_verdict": "unused", "deterministic_used": False},
            {"use_verdict": "used", "deterministic_used": False},
        ]
        got = sc.cross(rows)
        self.assertEqual(got["utilization_judged"], 0.75)
        self.assertEqual(got["utilization_deterministic"], 0.25)
        self.assertEqual(got["utilization_disagreement"], 0.5)

    def test_the_note_says_which_signal_is_the_floor(self):
        # A reader meeting a large disagreement must not conclude the judge is
        # wrong: the deterministic signal fired for 7 of 3,004 notes.
        got = sc.cross([{"use_verdict": "used", "deterministic_used": False}])
        note = got["utilization_note"]
        # The phrase that carries the meaning, not just the word "floor" —
        # which appears twice, so a mutation removing one left the assertion
        # satisfied by the other.
        self.assertIn("almost no reach", note)
        self.assertIn("7 of 3,004", note)
        self.assertNotIn("second opinion", note)

    def test_a_turn_missing_either_signal_is_not_compared(self):
        rows = [{"use_verdict": "used", "deterministic_used": None},
                {"use_verdict": "n/a", "deterministic_used": True}]
        got = sc.cross(rows)
        self.assertNotIn("utilization_disagreement", got)


class TheTruncatedRun(unittest.TestCase):
    def _turns(self, n_sessions, per_session):
        return [{"session": f"s{s}", "ts": f"t{i}", "prompt_hash": f"h{s}-{i}",
                 "_prompt": "q", "_injected": "c"}
                for s in range(n_sessions) for i in range(per_session)]

    def _run(self, argv, turns, per_call=0.10):
        import recall_traffic
        real_iter = recall_traffic.iter_injections
        real_call = sc.completeness_grade._call_claude_json
        seen = []

        def spy(prompt, **_kw):
            seen.append(prompt)
            return {"result": '{"verdict": "n/a"}', "total_cost_usd": per_call}

        recall_traffic.iter_injections = lambda **_kw: iter(turns)
        sc.completeness_grade._call_claude_json = spy
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                sc.main(argv)
        finally:
            recall_traffic.iter_injections = real_iter
            sc.completeness_grade._call_claude_json = real_call
        return seen

    def test_a_capped_run_spreads_across_sessions(self):
        # Turns arrive grouped by session. Judging in arrival order and letting
        # the cap stop the loop takes the first few sessions entire and never
        # reaches the rest — which is what produced a 110-turn "pool" drawn
        # from 10 of 36 sessions.
        turns = self._turns(n_sessions=20, per_session=10)
        # $0.30/turn against a $6 cap judges about 20 of the 200.
        self._run(["--sample-every", "1", "--replicates", "3",
                   "--max-spend", "6.0"], turns)
        # Recover which turns were judged from the order the module built.
        keep = sc.sample_every(1)
        ordered = [t for t in turns if keep(sc.turn_key(t))]
        import random as _r
        _r.Random(sc.SHUFFLE_SEED).shuffle(ordered)
        judged = ordered[:20]
        sessions = {t["session"] for t in judged}
        self.assertGreater(len(sessions), 8,
                           f"only {len(sessions)} sessions in a 20-turn cut")

    def test_the_order_is_fixed_so_a_capped_run_is_reproducible(self):
        turns = self._turns(6, 6)
        import random as _r
        first = list(turns)
        _r.Random(sc.SHUFFLE_SEED).shuffle(first)
        second = list(turns)
        _r.Random(sc.SHUFFLE_SEED).shuffle(second)
        self.assertEqual([t["prompt_hash"] for t in first],
                         [t["prompt_hash"] for t in second])


class TheCorpusStamp(unittest.TestCase):
    def _inj(self, n, session="s", start=1):
        return [{"session": session, "ts": f"2026-08-{start + i:02d}T00:00:00Z"}
                for i in range(n)]

    def test_it_reports_the_span_it_read(self):
        got = sc.corpus_stamp(self._inj(3))
        self.assertEqual(got["injections"], 3)
        self.assertEqual(got["first_ts"], "2026-08-01T00:00:00Z")
        self.assertEqual(got["last_ts"], "2026-08-03T00:00:00Z")
        self.assertEqual(got["sessions"], 1)

    def test_a_grown_corpus_stamps_differently(self):
        # The whole point: live traffic grows while it is measured, and two
        # runs over different corpora must not read as two points on one line.
        before = sc.corpus_stamp(self._inj(3))
        after = sc.corpus_stamp(self._inj(4))
        self.assertNotEqual(before, after)
        # Specifically by the count. "The stamps differ" would still pass if
        # only the timestamps moved, which is not what a reader leans on it for.
        self.assertNotEqual(before["injections"], after["injections"])

    def test_it_counts_distinct_sessions(self):
        got = sc.corpus_stamp(self._inj(2, "a") + self._inj(2, "b"))
        self.assertEqual(got["sessions"], 2)

    def test_an_empty_corpus_does_not_crash(self):
        got = sc.corpus_stamp([])
        self.assertEqual(got["injections"], 0)
        self.assertEqual(got["first_ts"], "")


class TheCallShape(unittest.TestCase):
    def test_the_judge_runs_with_hooks_disabled(self):
        # Safety-critical and easy to lose: a live reflect hook would write
        # into the operator's real vault from a judging run — a scorer that
        # mutates the corpus it is scoring. Only `--settings` closes the
        # deferred-tool surface; `--disallowedTools` does not.
        import completeness_grade
        seen = {}

        def fake_run(cmd, **kw):
            seen["cmd"] = cmd
            raise OSError("not actually calling out")

        real = completeness_grade.subprocess.run
        completeness_grade.subprocess.run = fake_run
        try:
            completeness_grade._call_claude("hi", system=sc.SYSTEM)
        finally:
            completeness_grade.subprocess.run = real
        self.assertIn('{"disableAllHooks":true}', seen["cmd"])
        self.assertIn("--strict-mcp-config", seen["cmd"])
        self.assertIn(sc.SYSTEM, seen["cmd"])


class TheAgyJudge(unittest.TestCase):
    def _call(self, returncode=0, stdout="{}", stderr=""):
        seen = {}

        def fake_run(cmd, **kw):
            seen["cmd"], seen["env"] = cmd, kw.get("env")
            return type("P", (), {"returncode": returncode, "stdout": stdout, "stderr": stderr})()

        real = sc.subprocess.run
        sc.subprocess.run = fake_run
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                envelope = sc._call_agy("grade this", model="Gemini Test (Medium)", system=sc.SYSTEM)
        finally:
            sc.subprocess.run = real
        return envelope, seen, err.getvalue()

    def test_the_call_silences_the_agentm_recall_plugin(self):
        # Without this the judge's own prompt is recalled against, and the vault's
        # always-load set is put in front of the model that is grading the context.
        _, seen, _ = self._call()
        self.assertEqual((seen["env"] or {}).get("AGENTM_AGY_RECALL"), "off")
        self.assertEqual((seen["env"] or {}).get("CRICKETS_HOOKS"), "off")  # task 225, U31

    def test_the_call_names_its_model(self):
        envelope, seen, said = self._call(stdout='{"verdict": "n/a"}')
        self.assertEqual(seen["cmd"][seen["cmd"].index("--model") + 1], "Gemini Test (Medium)")
        self.assertEqual(envelope, {"result": '{"verdict": "n/a"}'})
        self.assertEqual(said, "")

    def test_a_refused_call_says_what_agy_said(self):
        envelope, _, said = self._call(returncode=1, stdout="", stderr="invalid model selection: nope")
        self.assertEqual(envelope, {})
        self.assertIn("Gemini Test (Medium)", said)
        self.assertIn("invalid model selection: nope", said)

    def test_an_error_agy_writes_to_stdout_is_said_too(self):
        _, _, said = self._call(returncode=1, stdout="quota exceeded")
        self.assertIn("quota exceeded", said)

    def test_a_call_that_never_returns_is_said(self):
        def hang(cmd, **kw):
            raise sc.subprocess.TimeoutExpired(cmd, 1)

        real = sc.subprocess.run
        sc.subprocess.run = hang
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                envelope = sc._call_agy("grade this", model="Gemini Test (Medium)")
        finally:
            sc.subprocess.run = real
        self.assertEqual(envelope, {})
        self.assertIn("TimeoutExpired", err.getvalue())

    def test_an_empty_answer_is_a_failure_that_is_said(self):
        envelope, _, said = self._call(stdout="  \n")
        self.assertEqual(envelope, {})
        self.assertIn("no answer", said)


class TheAgyRun(unittest.TestCase):
    def _run(self, chosen, *argv):
        import recall_traffic
        real_iter, real_pick, real_call = recall_traffic.iter_injections, sc.agy_judge_model, sc.JUDGES["gemini"]
        asked, self.wanted = [], []

        def judge(_prompt, *, model, **_kw):
            asked.append(model)
            return {"result": '{"verdict": "sufficient"}'}

        recall_traffic.iter_injections = lambda **_kw: iter(
            [{"session": "s", "ts": "t", "prompt_hash": "h", "_prompt": "q", "_injected": "c"}])
        sc.agy_judge_model = lambda model=None: self.wanted.append(model) or chosen
        sc.JUDGES["gemini"] = judge
        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = sc.main(["--judge", "gemini", "--sample-every", "1", "--replicates", "1", *argv])
        finally:
            recall_traffic.iter_injections, sc.agy_judge_model = real_iter, real_pick
            sc.JUDGES["gemini"] = real_call
        return code, asked, out.getvalue(), err.getvalue()

    def test_the_run_uses_and_records_the_model_agy_serves(self):
        code, asked, out, _ = self._run(("Gemini Test (Medium)", ""), "--json")
        self.assertEqual(code, 0)
        self.assertEqual(asked, ["Gemini Test (Medium)"])
        summary = json.loads(out)
        self.assertEqual((summary["judge"], summary["model"]), ("gemini", "Gemini Test (Medium)"))

    def test_a_model_asked_for_is_the_one_looked_up_and_each_row_records_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            written = pathlib.Path(tmp) / "rows.json"
            code, _, _, _ = self._run(("Gemini Test (Medium)", ""), "--model", "gemini-test",
                                      "--out", str(written))
            rows = json.loads(written.read_text(encoding="utf-8"))["rows"]
        self.assertEqual((code, self.wanted), (0, ["gemini-test"]))
        self.assertEqual([r["model"] for r in rows], ["Gemini Test (Medium)"])

    def test_the_default_model_comes_from_the_live_list(self):
        sys.path.insert(0, str(_REPO / "harness" / "skills" / "memory" / "scripts"))
        import lesson_compile as lc
        listing = "gemini-helium-medium\tGemini Helium (Medium)\n"
        real = lc.subprocess_runner
        lc.subprocess_runner = lambda argv, **_kw: (0, listing, "")
        try:
            self.assertEqual(sc.agy_judge_model(None), ("Gemini Helium (Medium)", ""))
            self.assertEqual(sc.agy_judge_model("gemini-helium-medium"), ("gemini-helium-medium", ""))
            model, why = sc.agy_judge_model("nope")
            self.assertEqual(model, "")
            self.assertIn("'nope'", why)
        finally:
            lc.subprocess_runner = real

    def test_with_no_model_nothing_is_judged_and_the_reason_is_said(self):
        code, asked, _, err = self._run(("", "agy serves no Helium"))
        self.assertEqual((code, asked), (2, []))
        self.assertIn("agy serves no Helium", err)


if __name__ == "__main__":
    unittest.main()
