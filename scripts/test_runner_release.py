#!/usr/bin/env python3
"""A cycle records the release its jobs run from (task 211).

Until task 211 the runner compared the primary clone with its local origin/main
and recorded how far behind it was (#815). Jobs run from an installed release
now, so the cycle record and each job record carry the release its VERSION file
names instead, and nothing is held back either way.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

from runner import cycle, state  # noqa: E402


def _write_job(jobs_dir: Path, name: str, **fields) -> Path:
    """test_runner's helper: one manifest, its fields as JSON scalars."""
    jobs_dir.mkdir(parents=True, exist_ok=True)
    p = jobs_dir / f"{name}.yaml"
    p.write_text("".join(f"{k}: {json.dumps(v)}\n" for k, v in fields.items()), encoding="utf-8")
    return p


class TheCycleRecordsTheRelease(unittest.TestCase):

    def _cycle(self, root: Path, tree):
        jobs_dir, state_root, report_path = root / "jobs", root / "state", root / "digest.jsonl"
        ran = root / "it-ran"
        _write_job(jobs_dir, "j", schedule="daily", lookback="6h",
                   command=f"touch {ran}", tier="T3", dry_run=False)
        report = cycle.run_cycle(jobs_dir, now=1000.0, state_root=state_root,
                                 report_path=report_path, tree=tree)
        summary = json.loads(state.cycle_summary_path(state_root).read_text(encoding="utf-8"))
        records = [json.loads(l) for l in report_path.read_text(encoding="utf-8").splitlines()]
        return report, summary, records, ran.exists()

    def test_a_release_is_named_in_the_cycle_and_the_job_records(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tree = root / "releases" / "10.12.0-3764538c"
            tree.mkdir(parents=True)
            (tree / "VERSION").write_text("10.12.0\nee163c77aaaabbbb\n", encoding="utf-8")
            report, summary, records, ran = self._cycle(root, tree)
        self.assertTrue(ran)
        self.assertTrue(report.outcomes[0].ran)
        self.assertEqual(summary["release"],
                         {"tree": str(tree), "version": "10.12.0", "commit": "ee163c77aaaabbbb"})
        self.assertEqual(records[0]["release"], "10.12.0")
        self.assertNotIn("clone", summary)
        self.assertNotIn("clone_behind", records[0])

    def test_a_working_copy_runs_and_is_recorded_as_one(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tree = root / "checkout"
            tree.mkdir()
            _, summary, records, ran = self._cycle(root, tree)
        self.assertTrue(ran)
        self.assertEqual(summary["release"], {"tree": str(tree), "version": None})
        self.assertNotIn("release", records[0])

    def test_no_tree_named_leaves_the_record_as_it_was(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jobs_dir, state_root = root / "jobs", root / "state"
            _write_job(jobs_dir, "j", schedule="daily", lookback="6h",
                       command="true", tier="T3", dry_run=False)
            cycle.run_cycle(jobs_dir, now=1000.0, state_root=state_root)
            summary = json.loads(state.cycle_summary_path(state_root).read_text(encoding="utf-8"))
        self.assertNotIn("release", summary)
        self.assertNotIn("clone", summary)


if __name__ == "__main__":
    unittest.main()
