#!/usr/bin/env python3
"""The lifecycle axis in recall (filing v2 part 6, task 1).

A dormant note ranks below its active twin and stays served; an archived note
leaves everyday recall and answers the explicit archive query; a superseded
note never competes with its successor; pinned and active are served
untouched. The daemon path carries the same switch to the daemon's own wall.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
_SCRIPTS = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import recall  # noqa: E402

BODY = "The release gate waits for the checks to finish before the tag is pushed.\n"
QUERY = "release gate checks tag"


def _note(vault: Path, rel: str, lifecycle: str | None = None, *, status: str = "active",
          body: str = BODY) -> Path:
    p = vault / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    fm = f"---\ntitle: Gate\nkind: reference\nstatus: {status}\n"
    if lifecycle:
        fm += f"lifecycle: {lifecycle}\n"
    p.write_text(fm + "---\n\n" + body, encoding="utf-8")
    return p


class _Vault(unittest.TestCase):
    def setUp(self):
        self.vault = Path(tempfile.mkdtemp(prefix="lifecycle-recall-"))
        self.addCleanup(shutil.rmtree, self.vault, ignore_errors=True)
        (self.vault / "memory" / "semantic").mkdir(parents=True)

    def _rows(self, **kw):
        return recall.query(vault=self.vault, query_text=QUERY, k=5, **kw)

    def _paths(self, **kw):
        return [r["path"] for r in self._rows(**kw)]


class TheReading(unittest.TestCase):
    def test_one_reading_for_status_and_lifecycle(self):
        served = [{}, {"status": "active"}, {"lifecycle": "active"}, {"lifecycle": "dormant"},
                  {"lifecycle": "pinned"}, {"status": "unfiled"}]
        for fm in served:
            self.assertFalse(recall._unserved(fm), fm)
        self.assertTrue(recall._unserved({"lifecycle": "archived"}))
        self.assertFalse(recall._unserved({"lifecycle": "archived"}, include_archive=True))
        self.assertTrue(recall._unserved({"lifecycle": '"Archived"'}), "quoted, cased value still reads")
        self.assertTrue(recall._unserved({"lifecycle": "superseded"}))
        self.assertFalse(recall._unserved({"lifecycle": "superseded"}, include_archive=True),
                         "the explicit archive query brings a superseded note back, demoted beside its successor")
        for st in recall._UNSERVED_STATUSES:
            self.assertTrue(recall._unserved({"status": st, "lifecycle": "active"}), st)


class TheInProcessArm(_Vault):
    def test_a_dormant_twin_ranks_below_its_active_twin_and_stays_served(self):
        # The dormant twin sorts first by path, so a tie would put it on top:
        # the ordering is the demotion, not the tiebreak.
        _note(self.vault, "memory/semantic/a-dormant.md", "dormant")
        _note(self.vault, "memory/semantic/b-active.md", "active")
        self.assertEqual(self._paths(), ["memory/semantic/b-active.md", "memory/semantic/a-dormant.md"])

    def test_the_demotion_is_visible_on_the_row(self):
        _note(self.vault, "memory/semantic/a-dormant.md", "dormant")
        _note(self.vault, "memory/semantic/b-active.md", "active")
        rows = self._rows()
        dormant = next(r for r in rows if r["path"].endswith("a-dormant.md"))
        active = next(r for r in rows if r["path"].endswith("b-active.md"))
        self.assertEqual(dormant.get("lifecycle"), "dormant")
        self.assertAlmostEqual(dormant["decay_score"], recall._LIFECYCLE_DEMOTION, places=6)
        self.assertNotIn("lifecycle", active)
        # The fused base differs by rank (RRF), so the twins never share one;
        # what the demotion promises is the order, and that it is a multiplier
        # on the dormant row alone.
        self.assertLess(dormant["combined"], active["combined"])

    def test_an_archived_note_leaves_everyday_recall_and_answers_the_explicit_query(self):
        _note(self.vault, "memory/semantic/a-archived.md", "archived")
        _note(self.vault, "memory/semantic/b-active.md", "active")
        self.assertEqual(self._paths(), ["memory/semantic/b-active.md"])
        # Brought back, the archived twin is present and demoted — never
        # restored to parity with the active one (the daemon does the same).
        self.assertEqual(self._paths(include_archive=True),
                         ["memory/semantic/b-active.md", "memory/semantic/a-archived.md"])
        rows = self._rows(include_archive=True)
        self.assertEqual(rows[1].get("lifecycle"), "archived")
        self.assertTrue((self.vault / "memory/semantic/a-archived.md").exists(), "on disk, in place")

    def test_an_archived_note_answers_for_being_archived_once(self):
        # Its folder and the lesson written from it say nothing more about it: at
        # 0.30, and again for each, a search for archived notes buried them.
        p = _note(self.vault, "archive/memory/semantic/a-cold.md", "archived")
        p.write_text(p.read_text(encoding="utf-8").replace(
            "lifecycle: archived\n", 'lifecycle: archived\nconsolidated_into: "[[the-lesson]]"\n'),
            encoding="utf-8")
        _note(self.vault, "memory/crystallized/the-lesson.md", "pinned")
        row = next(r for r in self._rows(include_archive=True) if r["path"].endswith("a-cold.md"))
        self.assertAlmostEqual(row["decay_score"], recall._ARCHIVE_DEMOTION, places=6)

    def test_an_archived_note_that_is_the_only_answer_is_still_absent(self):
        _note(self.vault, "memory/semantic/only.md", "archived")
        self.assertEqual(self._paths(), [])
        self.assertEqual(self._paths(include_archive=True), ["memory/semantic/only.md"])

    def test_a_superseded_note_leaves_everyday_recall_and_comes_back_demoted_on_the_explicit_query(self):
        # PLAN-superseded-vocabulary: one effect for one relation, like `archived`.
        _note(self.vault, "memory/semantic/a-old.md", "superseded")
        _note(self.vault, "memory/semantic/b-new.md", "active")
        self.assertEqual(self._paths(), ["memory/semantic/b-new.md"])
        self.assertEqual(self._paths(include_archive=True), ["memory/semantic/b-new.md", "memory/semantic/a-old.md"])

    def test_pinned_and_active_twins_tie(self):
        _note(self.vault, "memory/semantic/a-pinned.md", "pinned")
        _note(self.vault, "memory/semantic/b-active.md", "active")
        rows = self._rows()
        # Path order, which is what equal treatment looks like here: a demoted
        # pinned twin would sort below, and a lifted one would carry a key it
        # must not have. Pinned is the absence of a demotion, never a lift.
        self.assertEqual([r["path"] for r in rows],
                         ["memory/semantic/a-pinned.md", "memory/semantic/b-active.md"])
        for r in rows:
            self.assertNotIn("lifecycle", r)


class TheFilingAxis(_Vault):
    """An unattended capture is served and ranked below a filed memory —
    the daemon has demoted it at `note.Weights[ClassStatus]` since the
    rescope, and the Python arm ranked it at parity until 2026-09-06."""

    def test_an_unfiled_capture_ranks_below_its_filed_twin(self):
        # The unfiled twin sorts first by path, so a tie would put it on top:
        # the ordering is the demotion, not the tiebreak.
        _note(self.vault, "memory/semantic/a-unfiled.md", status="unfiled")
        _note(self.vault, "memory/semantic/b-filed.md", status="active")
        paths = self._paths()
        self.assertIn("memory/semantic/a-unfiled.md", paths,
                      "an unfiled capture is served, not walled")
        self.assertEqual(paths, ["memory/semantic/b-filed.md", "memory/semantic/a-unfiled.md"])

    def test_the_filing_demotion_is_visible_on_the_row(self):
        _note(self.vault, "memory/semantic/a-unfiled.md", status="unfiled")
        _note(self.vault, "memory/semantic/b-filed.md", status="active")
        row = next(r for r in self._rows() if r["path"] == "memory/semantic/a-unfiled.md")
        self.assertEqual(row.get("status"), "unfiled")
        self.assertIn("decay_score", row)

    def test_an_unfiled_dormant_note_takes_both_demotions(self):
        # The axes are independent and multiplicative, as they are in the
        # daemon: a dormant unfiled capture sits below a dormant filed one.
        _note(self.vault, "memory/semantic/a-both.md", "dormant", status="unfiled")
        _note(self.vault, "memory/semantic/b-dormant.md", "dormant", status="active")
        self.assertEqual(self._paths(),
                         ["memory/semantic/b-dormant.md", "memory/semantic/a-both.md"])

    def test_the_weights_mirror_the_daemons(self):
        self.assertEqual(recall._STATUS_DEMOTION, 0.60,
                         "the Python arm mirrors note.Weights[ClassStatus]")
        self.assertEqual(recall._LIFECYCLE_DEMOTION, 0.30)


class TheParserReadsCRLF(unittest.TestCase):
    # The Windows runner writes CRLF; a parser that only knew LF returned no
    # frontmatter and every wall was silently off there.
    def test_crlf_frontmatter_parses_like_lf(self):
        lf = "---\ntitle: T\nstatus: active\nlifecycle: archived\n---\n\nBody line.\n"
        crlf = lf.replace("\n", "\r\n")
        fm_lf, body_lf = recall._parse_frontmatter(lf)
        fm_crlf, body_crlf = recall._parse_frontmatter(crlf)
        self.assertEqual(fm_crlf, fm_lf)
        self.assertEqual(fm_crlf.get("lifecycle"), "archived")
        self.assertEqual(body_crlf, body_lf)
        self.assertTrue(recall._unserved(fm_crlf))

    def test_a_crlf_note_on_disk_is_walled_too(self):
        vault = Path(tempfile.mkdtemp(prefix="lifecycle-crlf-"))
        self.addCleanup(shutil.rmtree, vault, ignore_errors=True)
        (vault / "memory" / "semantic").mkdir(parents=True)
        p = vault / "memory/semantic/a-archived.md"
        p.write_bytes(("---\ntitle: Gate\nkind: reference\nstatus: active\nlifecycle: archived\n---\n\n" + BODY)
                      .replace("\n", "\r\n").encode("utf-8"))
        _note(vault, "memory/semantic/b-active.md", "active")
        got = [r["path"] for r in recall.query(vault=vault, query_text=QUERY, k=5)]
        self.assertEqual(got, ["memory/semantic/b-active.md"])


class TheDaemonPath(_Vault):
    def _argv(self, **kw) -> list:
        # Every call, not the last one: after the search, recall asks the
        # contract for its always-load areas (`agentmd rules --json`) unless
        # that is already cached in this process. Keeping only the last call
        # read the rules call as the search whenever the cache was cold, which
        # it always is on a hand run of this file.
        calls: list = []

        def fake_run(argv, *a, **k):
            calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"results": []}), stderr="")

        with mock.patch.object(recall.subprocess, "run", side_effect=fake_run):
            recall._daemon_search(vault=self.vault, query_text="release gate checks", k=5, drops={}, **kw)
        searches = [argv for argv in calls if argv[1:2] == ["search"]]
        self.assertEqual(len(searches), 1, f"the daemon was not asked exactly once: {calls}")
        return searches[0]

    def test_the_explicit_archive_query_reaches_the_daemons_own_wall(self):
        self.assertIn("-include-archived", self._argv(include_archive=True))
        self.assertNotIn("-include-archived", self._argv())


if __name__ == "__main__":
    unittest.main()
