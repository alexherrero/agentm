#!/usr/bin/env python3
"""eval_v6_consolidate.py must run and emit its record.

It called `recall.query(..., mode="stub")` after `query()` lost that keyword, so
the suite crashed with a TypeError and the health tier saw no record at all.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import eval_v6_consolidate  # noqa: E402


class TestConsolidateEvalRuns(unittest.TestCase):
    def test_run_eval_returns_its_record_and_passes(self) -> None:
        result = eval_v6_consolidate.run_eval()
        self.assertTrue(result["recall_regression_check"]["consolidated_entry_found_in_top5"])
        self.assertLess(
            result["redundancy_entries_needed_for_topic_coverage"]["after"],
            result["redundancy_entries_needed_for_topic_coverage"]["before"])

    def test_it_does_not_pass_query_a_keyword_it_no_longer_has(self) -> None:
        self.assertNotIn("mode=", Path(eval_v6_consolidate.__file__).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
