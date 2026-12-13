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


isolate_module(globals())

if __name__ == "__main__":
    unittest.main()
