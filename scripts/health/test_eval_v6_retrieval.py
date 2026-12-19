#!/usr/bin/env python3
"""Tests for scripts/health/eval_v6_retrieval.py's decay-curve gate (auto-
organization part 1, task 2).

The V6-3 old-formula-vs-new-formula comparison (this module's original
behavior) is gone: its old side reconstructed a weighted sum over the vector
search, and that stack was removed (see
wiki/designs/agentm-rescope-week1-experiment.md). What remains, and what was
always the unit-testable part, is the seam: run_eval()'s injectable
old_top_k_fn/new_top_k_fn parameters, the decay-curve context manager, and
the --decay-curve CLI dispatch — all exercised here with fake, deterministic
top-k functions so no recall.py dependency is needed.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent.parent
_MEMORY_SCRIPTS = _REPO / "harness" / "skills" / "memory" / "scripts"
for p in (_HERE, _MEMORY_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import eval_v6_retrieval as ev  # noqa: E402
import lifecycle  # noqa: E402


def _write_query_set(path: Path) -> None:
    path.write_text(json.dumps({
        "entries": [
            {"id": "q1", "query": "alpha", "expected_notes": ["a.md"]},
            {"id": "q2", "query": "beta", "expected_notes": ["b.md", "c.md"]},
        ]
    }), encoding="utf-8")


class TestRunEvalInjectableTopKFns(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)
        self.query_set = self.vault / "queries.json"
        _write_query_set(self.query_set)

    def tearDown(self):
        self.tmp.cleanup()

    def test_identical_top_k_fns_show_no_delta(self):
        def same(vault, query_text, k=5):
            return ["a.md"] if query_text == "alpha" else ["b.md", "c.md"]

        result = ev.run_eval(self.vault, self.query_set, old_top_k_fn=same, new_top_k_fn=same)
        acc = result["accuracy"]
        self.assertEqual(acc["old_r_at_5"], acc["new_r_at_5"])
        self.assertEqual(acc["old_p_at_5"], acc["new_p_at_5"])
        self.assertEqual(result["discovery_rate"]["rate"], 0.0)

    def test_new_fn_finding_more_improves_accuracy_and_discovery(self):
        def old_fn(vault, query_text, k=5):
            return []  # finds nothing

        def new_fn(vault, query_text, k=5):
            return ["a.md"] if query_text == "alpha" else ["b.md", "c.md"]

        result = ev.run_eval(self.vault, self.query_set, old_top_k_fn=old_fn, new_top_k_fn=new_fn)
        acc = result["accuracy"]
        self.assertEqual(acc["old_r_at_5"], 0.0)
        self.assertGreater(acc["new_r_at_5"], 0.0)
        self.assertGreater(result["discovery_rate"]["rate"], 0.0)

    def test_default_top_k_fns_both_resolve_to_the_live_pipeline(self):
        # The V6-3 comparison had a reconstructed old formula on one side
        # (weighted sum over `_vec_search` + `_grep_search`). That formula's
        # inputs went with the vector stack — see
        # wiki/designs/agentm-rescope-week1-experiment.md — so it cannot be
        # reconstructed, and the uninjected default is now the live pipeline
        # on both sides. Pinned so a caller relying on the defaults gets a
        # self-comparison rather than a silently half-broken one.
        import inspect
        sig = inspect.signature(ev.run_eval)
        self.assertIs(sig.parameters["old_top_k_fn"].default, ev._new_formula_top_k)
        self.assertIs(sig.parameters["new_top_k_fn"].default, ev._new_formula_top_k)


_FAKE_RESULT = {
    "expected_files_checked": 0,
    "expected_files_missing": 0,
    "missing_expected_paths": [],
    "accuracy": {"old_p_at_5": 0.0, "new_p_at_5": 0.0, "old_r_at_5": 0.0, "new_r_at_5": 0.0},
    "compression": {
        "old_avg_rank_to_first_hit": None, "new_avg_rank_to_first_hit": None,
        "old_queries_with_a_hit": 0, "new_queries_with_a_hit": 0,
    },
    "discovery_rate": {"new_found_old_missed_pairs": 0, "total_expected_pairs": 0, "rate": 0.0},
    "per_query": [],
}


class TestCLIDispatch(unittest.TestCase):
    """Verifies main() reaches run_eval with the default top_k_fn pair
    without ever running a real query — run_eval() itself is mocked out
    entirely, so no recall.py dependency is needed here.

    The `--decay-curve stepped` half of this class retired with the mode
    itself: it compared the live exponential curve against the shadow
    stepped one, and there is one curve now, read from the contract by both
    arms. A gate that compares a thing to itself cannot fail; the parity
    that replaced it is scripts/test_decay_curve_parity.py."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)
        self.query_set = self.vault / "queries.json"
        _write_query_set(self.query_set)

    def tearDown(self):
        self.tmp.cleanup()

    def test_default_mode_uses_legacy_top_k_fns(self):
        with mock.patch.object(ev, "run_eval", return_value=dict(_FAKE_RESULT)) as spy:
            ev.main(["--vault-path", str(self.vault), "--query-set", str(self.query_set)])
        _, kwargs = spy.call_args
        self.assertEqual(kwargs, {})  # no override kwargs passed -> defaults apply


class TestFloorGate(unittest.TestCase):
    """The verdict is an absolute floor on R@5 (contract changed in task 236:
    it was an old-vs-new comparison that could never pass, because both arms
    are the live pipeline)."""

    @staticmethod
    def _result(r5, rank=2.0):
        res = dict(_FAKE_RESULT)
        res["accuracy"] = dict(_FAKE_RESULT["accuracy"], new_r_at_5=r5)
        res["compression"] = dict(_FAKE_RESULT["compression"], new_avg_rank_to_first_hit=rank)
        return res

    def test_passes_at_and_above_the_floor(self):
        self.assertTrue(ev.gate_verdict(self._result(ev.R_AT_5_FLOOR))[0])
        self.assertTrue(ev.gate_verdict(self._result(0.95))[0])

    def test_fails_below_the_floor(self):
        passed, why = ev.gate_verdict(self._result(ev.R_AT_5_FLOOR - 0.01))
        self.assertFalse(passed)
        self.assertIn("FAIL", why)

    def test_the_old_always_false_case_now_passes(self):
        # Identical old and new arms, no discovery, no compression gain: the
        # case the retired gate rejected whatever the ranker did.
        res = self._result(0.8)
        self.assertEqual(res["discovery_rate"]["rate"], 0.0)
        self.assertTrue(ev.gate_verdict(res)[0])

    def test_main_reports_the_verdict_through_the_jsonl_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            qs = vault / "q.json"
            _write_query_set(qs)
            out = vault / "out.jsonl"
            for r5, want in ((0.9, True), (0.1, False)):
                out.write_text("")
                with mock.patch.object(ev, "run_eval", return_value=self._result(r5)):
                    code = ev.main(["--vault-path", str(vault), "--query-set", str(qs),
                                    "--jsonl-out", str(out)])
                self.assertEqual(code, 0)
                rec = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
                self.assertEqual(rec["pass"], want)


class TestExpectedNotesExistenceCheck(unittest.TestCase):
    """run_eval() reports expected-notes paths that don't exist in the vault —
    the corpus-drift signal eval_v6_graph.py's v9.0.5 fix pioneered
    (files_missing/files_read), extended here to this sibling script."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)
        self.query_set = self.vault / "queries.json"
        _write_query_set(self.query_set)

    def tearDown(self):
        self.tmp.cleanup()

    def _same(self, vault, query_text, k=5):
        return ["a.md"] if query_text == "alpha" else ["b.md", "c.md"]

    def test_missing_expected_paths_are_reported(self):
        # None of a.md/b.md/c.md exist under self.vault (setUp never creates
        # them) — all three should come back as missing.
        result = ev.run_eval(self.vault, self.query_set, old_top_k_fn=self._same, new_top_k_fn=self._same)
        self.assertEqual(result["expected_files_checked"], 3)
        self.assertEqual(result["expected_files_missing"], 3)
        self.assertEqual(result["missing_expected_paths"], ["a.md", "b.md", "c.md"])

    def test_all_expected_paths_present_reports_zero_missing(self):
        (self.vault / "a.md").touch()
        (self.vault / "b.md").touch()
        (self.vault / "c.md").touch()
        result = ev.run_eval(self.vault, self.query_set, old_top_k_fn=self._same, new_top_k_fn=self._same)
        self.assertEqual(result["expected_files_checked"], 3)
        self.assertEqual(result["expected_files_missing"], 0)
        self.assertEqual(result["missing_expected_paths"], [])

    def test_partial_drift_reports_only_the_missing_ones(self):
        (self.vault / "a.md").touch()
        (self.vault / "b.md").touch()
        # c.md deliberately left missing.
        result = ev.run_eval(self.vault, self.query_set, old_top_k_fn=self._same, new_top_k_fn=self._same)
        self.assertEqual(result["expected_files_missing"], 1)
        self.assertEqual(result["missing_expected_paths"], ["c.md"])


class TestMainFailsLoudOnMissingExpectedPaths(unittest.TestCase):
    """main() fails loud (exit 1 + a failing JSONL record) when the query
    set's expected_notes have drifted from the vault — mirrors
    eval_v6_graph.py's test_main_fails_loud_instead_of_silently_shrinking."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)
        self.query_set = self.vault / "queries.json"
        _write_query_set(self.query_set)
        self.jsonl_out = self.vault / "out.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def test_returns_1_and_emits_failing_record_when_a_path_is_missing(self):
        # a.md/b.md/c.md are never created — a drifted/wrong-vault fixture.
        # The existence check runs before any top-k retrieval, so this fires
        # regardless of what real retrieval against this fake vault returns.
        exit_code = ev.main([
            "--vault-path", str(self.vault), "--query-set", str(self.query_set),
            "--jsonl-out", str(self.jsonl_out),
        ])
        self.assertEqual(exit_code, 1)
        records = [json.loads(line) for line in self.jsonl_out.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(records), 1)
        self.assertFalse(records[0]["pass"])
        self.assertEqual(records[0]["suite"], "eval-v6-retrieval")

    def test_returns_0_when_all_expected_paths_present(self):
        # main() calls run_eval() with no top_k_fn override in the default
        # (non-stepped) path, so retrieval runs for real against this fake,
        # content-free vault — the point here is only that the existence
        # check itself doesn't fire (no `--decay-curve` gate mixed in), not
        # what the real merge-gate/pass verdict comes out to.
        (self.vault / "a.md").touch()
        (self.vault / "b.md").touch()
        (self.vault / "c.md").touch()
        exit_code = ev.main([
            "--vault-path", str(self.vault), "--query-set", str(self.query_set),
            "--jsonl-out", str(self.jsonl_out),
        ])
        self.assertEqual(exit_code, 0)
        records = [json.loads(line) for line in self.jsonl_out.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(records), 1)


if __name__ == "__main__":
    unittest.main()
