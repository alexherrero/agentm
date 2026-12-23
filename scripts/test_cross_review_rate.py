#!/usr/bin/env python3
"""test_cross_review_rate.py — the cross-review fallback rate over loop records.

Every record, repo and vault is a scratch file; the clock is injected.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "scripts"))
sys.path.insert(0, str(_REPO / "harness" / "skills" / "memory" / "scripts"))

import cross_review_rate as crr  # noqa: E402
from engine_state_isolation import isolate_module  # noqa: E402

NOW = 1_800_000_000.0
DEGRADED_TEXT = ('{"passes": [{"name": "correctness", "rounds": [{"findings": [{"text": '
                 '"CROSS-REVIEW-DEGRADED: agy timed out after 180s, using same-model reviewer"}]}]}]}')
CLEAN_TEXT = '{"passes": [{"name": "correctness", "rounds": []}]}'


class Scratch(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.root = Path(self._td.name)
        self.repo = self.root / "repo"
        (self.repo / ".harness").mkdir(parents=True)
        self.projects = self.root / "vault" / "projects"
        self.n = 0

    def record(self, where: Path, text: str, ago_days: float = 1.0) -> Path:
        self.n += 1
        where.mkdir(parents=True, exist_ok=True)
        f = where / f"loop-{self.n:03d}.json"
        f.write_text(text, encoding="utf-8")
        os.utime(f, (NOW - ago_days * 86400 + self.n, NOW - ago_days * 86400 + self.n))
        return f

    def many(self, degraded: int, clean: int, ago_days=1.0):
        for _ in range(degraded):
            self.record(self.repo / ".harness", DEGRADED_TEXT, ago_days)
        for _ in range(clean):
            self.record(self.repo / ".harness", CLEAN_TEXT, ago_days)

    def measure(self):
        return crr.measure(repos=[("repo", self.repo)], projects_dir=self.projects, now=NOW)


class TheCount(Scratch):
    def test_the_baseline_is_task_225s_21_of_38(self):
        self.assertEqual((crr.BASELINE_DEGRADED, crr.BASELINE_TOTAL), (21, 38))

    def test_a_clean_window_is_ok_and_names_the_threshold(self):
        self.many(1, 9)
        status, detail = self.measure()
        self.assertEqual(status, "OK")
        self.assertIn("1 of the newest 10 loop records", detail)
        self.assertIn("10%", detail)
        self.assertIn("WARN is at 21 of 38 (55%)", detail)
        self.assertIn("floor", detail)

    def test_at_the_baseline_rate_it_warns(self):
        self.many(6, 4)   # 60% >= 21/38
        status, detail = self.measure()
        self.assertEqual(status, "WARN")
        self.assertIn("at or above the pre-fix baseline of 21 of 38", detail)

    def test_just_under_the_baseline_is_ok_and_exactly_at_it_warns(self):
        self.assertFalse(crr.at_or_above_baseline(5, 10))    # 50% < 55.3%
        self.assertTrue(crr.at_or_above_baseline(21, 38))
        self.assertFalse(crr.at_or_above_baseline(20, 38))
        self.assertFalse(crr.at_or_above_baseline(0, 0))

    def test_only_the_newest_ten_count(self):
        for _ in range(5):
            self.record(self.repo / ".harness", DEGRADED_TEXT, ago_days=5)    # older
        self.many(0, 10, ago_days=1)                                          # newest ten, clean
        status, detail = self.measure()
        self.assertEqual(status, "OK")
        self.assertIn("0 of the newest 10", detail)

    def test_records_older_than_seven_days_do_not_count(self):
        self.many(10, 0, ago_days=9)
        self.assertEqual(self.measure()[0], "UNVERIFIED")

    def test_fewer_than_three_records_is_too_few_to_judge(self):
        self.many(2, 0)
        status, detail = self.measure()
        self.assertEqual(status, "UNVERIFIED")
        self.assertIn("3 are needed", detail)

    def test_no_records_is_unverified_and_says_so(self):
        status, detail = self.measure()
        self.assertEqual(status, "UNVERIFIED")
        self.assertIn("no loop records in the last 7 days across 1 registered repo(s)", detail)


class TheDiscovery(Scratch):
    def test_records_are_found_in_the_repo_and_in_the_vault_project(self):
        a = self.record(self.repo / ".harness" / "loops", DEGRADED_TEXT)
        b = self.record(self.repo / ".harness", CLEAN_TEXT)
        c = self.record(self.projects / "repo" / "tasks" / "012-x", CLEAN_TEXT)
        d = self.record(self.projects / "repo" / "completed" / "tasks" / "009-y", CLEAN_TEXT)
        other = self.record(self.projects / "unregistered" / "tasks" / "001-z", DEGRADED_TEXT)
        files = crr.loop_record_files([("repo", self.repo)], self.projects)
        self.assertEqual(set(files), {a, b, c, d})
        self.assertNotIn(other, files)

    def test_the_registry_is_read_from_the_state_dir(self):
        (self.root / "repos.json").write_text(json.dumps({"version": 1, "repos": [
            {"slug": "agentm", "root_path": "/x/agentm"}, {"slug": "", "root_path": "/y"}, "junk"]}),
            encoding="utf-8")
        self.assertEqual(crr.registry_repos(self.root), [("agentm", Path("/x/agentm"))])
        self.assertEqual(crr.registry_repos(self.root / "nowhere"), [])

    def test_a_vanished_file_is_skipped(self):
        f = self.record(self.repo / ".harness", CLEAN_TEXT)
        files = crr.loop_record_files([("repo", self.repo)], None) + [self.root / "gone.json"]
        self.assertEqual(crr.newest(files, now=NOW), [f])


def structured(ran: str, reason: str = "", passes: bool = True) -> str:
    """A record as crickets' loop_record.py writes it since task 231: no marker text, a structured field."""
    return json.dumps({"version": 1, "passes": [{"name": "correctness", "reviewer": "cross-review",
                                                 "rounds": []}] if passes else [],
                       "cross_review": {"ran": ran, "reason": reason}})


class TheStructuredField(Scratch):
    def test_a_self_review_record_counts_as_degraded_with_no_marker_text(self):
        f = self.record(self.projects / "repo" / "tasks" / "012-x", structured("self-review", "agy timed out"))
        self.assertNotIn(crr.MARKER, f.read_text(encoding="utf-8"))
        self.assertEqual(crr.count([f]), (0, 1, 1))

    def test_a_cross_model_record_is_clean(self):
        f = self.record(self.repo / ".harness", structured("cross-model"))
        self.assertEqual(crr.count([f]), (0, 0, 1))

    def test_none_with_review_passes_is_degraded_and_none_without_any_is_not_a_review(self):
        a = self.record(self.repo / ".harness", structured("none", "no review ran"))
        b = self.record(self.repo / ".harness", structured("none", "no review at this size", passes=False))
        self.assertEqual(crr.count([a, b]), (1, 0, 1))

    def test_the_field_wins_over_the_marker_text(self):
        clean_with_marker = json.dumps({"passes": [{"name": "c"}], "note": crr.MARKER,
                                        "cross_review": {"ran": "cross-model", "reason": ""}})
        f = self.record(self.repo / ".harness", clean_with_marker)
        self.assertEqual(crr.count([f]), (0, 0, 1))

    def test_an_old_record_falls_back_to_the_marker(self):
        a = self.record(self.repo / ".harness", DEGRADED_TEXT)
        b = self.record(self.repo / ".harness", CLEAN_TEXT)
        c = self.record(self.repo / ".harness", "not json " + crr.MARKER)
        self.assertEqual(crr.count([a, b, c]), (1, 1, 3))

    def test_a_malformed_field_falls_back_to_the_marker(self):
        f = self.record(self.repo / ".harness", json.dumps({"cross_review": {"ran": "maybe"}, "passes": []}))
        self.assertEqual(crr.count([f]), (0, 0, 1))

    def test_records_with_no_review_do_not_crowd_the_window(self):
        for _ in range(12):
            self.record(self.repo / ".harness", structured("none", "no review at this size", passes=False))
        self.many(0, 3)
        status, detail = self.measure()
        self.assertEqual(status, "OK")
        self.assertIn("0 of the newest 3", detail)

    def test_degraded_vault_task_records_are_counted_in_the_row(self):
        for i in range(4):
            self.record(self.projects / "repo" / "tasks" / ("%03d-x" % i), structured("self-review", "agy missing"))
        self.record(self.projects / "repo" / "completed" / "tasks" / "009-y", structured("cross-model"))
        status, detail = self.measure()
        self.assertEqual(status, "WARN")
        self.assertIn("4 of the newest 5", detail)


class TheTwoKindsOfFallback(Scratch):
    """Reasons as real records hold them (2026-12-22): what a reader has to fix differs."""

    MODEL_FAULTS = (
        "correctness: agy returned no output (exit 3 after 302s; its 300s print timeout fired)",
        "correctness: agy returned no output (exit 0 after 181s; its 180s print timeout may have fired)",
        "correctness: agy response violated the output contract twice, using same-model reviewer",
        "correctness: agy returned partial output (exit 3 after 303s; its 300s print timeout fired) holding one finding",
        "correctness: the claude CLI ran out of its 300s timeout after agy CLI unavailable",
        "direction: agy CLI unavailable; correctness: agy returned partial output (exit 0 after 300s; its 300s print timeout fired)",
    )
    SETUP_FAULTS = (
        "direction: agy does not serve model 'Gemini 4 Neon (High)' (see agy models; CROSS_REVIEW_MODEL names another)",
        "direction: agy quota exhausted (429); claude CLI reviewed direction round 1",
        "correctness: adversarial-reviewer agent used; cross-review.sh not run (brief: no live model calls to other models)",
        "correctness: review material is 170000 bytes, over the 160000-byte ceiling for one review",
        "correctness: agy returned no output (exit 1 after 4s, before its 300s print timeout)",
        "correctness: agy models did not answer in 90s, so Gemini Neon (High) could not be looked up",
        "",
    )

    def test_each_reason_is_read_as_the_fault_it_is(self):
        for kind, reasons in ((crr.MODEL, self.MODEL_FAULTS), (crr.SETUP, self.SETUP_FAULTS)):
            for reason in reasons:
                with self.subTest(reason=reason):
                    f = self.record(self.repo / ".harness", structured("self-review", reason))
                    self.assertEqual(crr.classify(f), kind)

    def test_an_unfinished_record_is_left_out(self):
        # What crickets' loop_record.py writes at init: counted as a fallback until 2026-12-22.
        f = self.record(self.repo / ".harness", structured("none", "no cross-review outcome recorded yet"))
        self.assertIsNone(crr.classify(f))
        self.assertEqual(crr.count([f]), (0, 0, 0))

    def test_unfinished_records_do_not_crowd_the_window(self):
        self.many(0, 3, ago_days=2)
        for _ in range(12):
            self.record(self.repo / ".harness", structured("none", "no cross-review outcome recorded yet"))
        status, detail = self.measure()
        self.assertEqual(status, "OK")
        self.assertIn("0 of the newest 3", detail)

    def test_the_marker_of_an_old_record_is_read_to_the_end_of_its_own_line(self):
        served = "CROSS-REVIEW-DEGRADED: agy CLI unavailable, using same-model reviewer"
        f = self.record(self.repo / ".harness", json.dumps({"passes": [], "a": served, "b": "the test timed out"}))
        self.assertEqual(crr.classify(f), crr.SETUP)

    def test_the_row_gives_the_two_numbers_and_warns_on_their_sum(self):
        for reason in self.MODEL_FAULTS[:2] + self.SETUP_FAULTS[:4]:
            self.record(self.repo / ".harness", structured("self-review", reason))
        self.many(0, 4)
        status, detail = self.measure()
        self.assertEqual(status, "WARN")
        self.assertIn("6 of the newest 10", detail)
        self.assertIn("4 for a setup fault", detail)
        self.assertIn("2 for a model fault", detail)


class TheDoctorRow(Scratch):
    """The doctor row reads the vault's task folders when it is given the projects dir."""

    def test_the_row_counts_a_degraded_record_found_in_a_vault_task_folder(self):
        import machinery_doctor as md  # noqa: PLC0415
        for i in range(3):
            self.record(self.projects / "repo" / "tasks" / ("%03d-x" % i), structured("self-review", "agy missing"))
        c = md.check_cross_review_fallback_rate(repos=[("repo", self.repo)], projects_dir=self.projects, now=NOW)
        self.assertEqual(c.status, "WARN")
        self.assertIn("3 of the newest 3", c.detail)

    def test_without_the_projects_dir_the_same_records_are_not_found(self):
        import machinery_doctor as md  # noqa: PLC0415
        self.record(self.projects / "repo" / "tasks" / "001-x", structured("self-review", "agy missing"))
        self.assertEqual(crr.measure(repos=[("repo", self.repo)], projects_dir=None, now=NOW)[0], "UNVERIFIED")
        self.assertTrue(callable(md.check_cross_review_fallback_rate))


isolate_module(globals())

if __name__ == "__main__":
    unittest.main()
