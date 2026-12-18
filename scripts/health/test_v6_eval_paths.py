#!/usr/bin/env python3
"""The V6 eval label sets name notes by their pre-move paths; v6_eval_paths
points each at where the note lives now, without editing the hash-pinned v0
files. A note that is not listed keeps its path, so a deleted one still reports
as missing rather than passing."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import eval_v6_graph  # noqa: E402
import eval_v6_retrieval  # noqa: E402
import v6_eval_paths as vp  # noqa: E402

_FIX = _HERE / "fixtures" / "v6-eval"


class TestRepoint(unittest.TestCase):
    def test_a_moved_design_is_pointed_at_its_new_home_from_the_memory_root(self):
        old = "projects/agentm/_harness/designs/v5-5-orchestration-split/design-doc.md"
        self.assertEqual(
            vp.repoint(old),
            "../projects/agentm/completed/designs/v5-5-orchestration-split/design-doc.md")

    def test_the_memory_root_spelling_gives_the_same_answer(self):
        old = "projects/agentm/decisions/research-v6-retrieval-stack.md"
        self.assertEqual(vp.repoint("../" + old), vp.repoint(old))

    def test_an_unlisted_path_is_left_alone(self):
        self.assertEqual(vp.repoint("memory/gone.md"), "memory/gone.md")

    def test_no_target_is_still_under_the_retired_harness_folder(self):
        for new in vp.VAULT_ROOT_MOVES.values():
            self.assertNotIn("_harness", new)

    def test_no_label_path_still_resolves_into_the_retired_harness_folder(self):
        # The label sets still name `_harness/` spellings; none the evals resolve
        # may keep it.
        doc = json.loads((_FIX / "edge-fixture-v0.json").read_text(encoding="utf-8"))
        for e in doc["entries"]:
            out = vp.repoint(e["source_path"])
            self.assertNotIn("/_harness/", out, e["source_path"])
        q = json.loads((_FIX / "query-set-v0.json").read_text(encoding="utf-8"))
        for entry in q["entries"]:
            for n in entry["expected_notes"]:
                out = eval_v6_retrieval._resolve_expected_path(n)
                self.assertNotIn("_harness", out, n)


class TestTheEvalsFollowTheMove(unittest.TestCase):
    def test_the_graph_eval_reads_a_moved_note_from_beside_the_memory_root(self):
        old = "projects/agentm/decisions/research-v6-retrieval-stack.md"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            memory = root / "agent"
            memory.mkdir()
            new = root / vp.VAULT_ROOT_MOVES[old]
            new.parent.mkdir(parents=True)
            new.write_text("[[some-target]]", encoding="utf-8")
            fixture = root / "fixture.json"
            fixture.write_text(json.dumps({"entries": [
                {"source_path": old, "target": "some-target", "is_edge": True,
                 "edge_type": "references"}]}), encoding="utf-8")
            out = eval_v6_graph.run_eval(memory, fixture)
        self.assertEqual(out["files_missing"], 0)
        self.assertEqual(out["files_read"], 1)

    def test_the_retrieval_eval_resolves_a_moved_expected_note(self):
        old = "projects/agentm/_harness/designs/v6-25-external-thinking-audit/design-doc.md"
        got = eval_v6_retrieval._resolve_expected_path(old)
        self.assertEqual(
            got, "../projects/agentm/completed/designs/v6-25-external-thinking-audit/design-doc.md")


if __name__ == "__main__":
    unittest.main()
