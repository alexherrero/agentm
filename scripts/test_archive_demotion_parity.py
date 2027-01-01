#!/usr/bin/env python3
"""The finished-work demotion is one number, spelled in two arms.

`recall._ARCHIVE_DEMOTION` (the in-process arm) and `Weights[ClassArchiveClass]`
in daemon/internal/note/classify.go (the daemon) both multiply a note under an
`archive`, `_archive` or `completed` directory. They must agree, or the same
question ranks a closed task differently depending on which arm answers it.
`ClassCompleted`, the retired spelling of the class, is weighted identically so
index rows written before the rename rank the same.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "harness" / "skills" / "memory" / "scripts"))
import recall  # noqa: E402

_CLASSIFY = _REPO / "daemon" / "internal" / "note" / "classify.go"


def _go_weight(name: str) -> float:
    text = _CLASSIFY.read_text(encoding="utf-8")
    m = re.search(rf"^\s*{name}:\s*([0-9.]+),", text, re.M)
    assert m, f"Weights[{name}] not found in classify.go"
    return float(m.group(1))


class ArchiveDemotionParity(unittest.TestCase):
    def test_both_arms_use_the_same_multiplier(self):
        self.assertEqual(_go_weight("ClassArchiveClass"), recall._ARCHIVE_DEMOTION)

    def test_both_arms_weigh_an_archived_note_alike(self):
        self.assertEqual(_go_weight("ClassArchived"), recall._ARCHIVE_DEMOTION)

    def test_the_retired_spelling_weighs_the_same(self):
        self.assertEqual(_go_weight("ClassCompleted"), _go_weight("ClassArchiveClass"))

    def test_a_path_earns_it_once_however_many_segments(self):
        self.assertTrue(recall.in_archive_class("projects/x/completed/tasks/y/plan.md"))
        self.assertTrue(recall.in_archive_class("a/archive/b/_archive/c.md"))
        self.assertFalse(recall.in_archive_class("projects/x/tasks/y/plan.md"))


if __name__ == "__main__":
    unittest.main()
