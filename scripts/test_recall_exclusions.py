#!/usr/bin/env python3
"""recall.py's `_iter_entry_paths` directory-exclusion set (L1/F4).

`_dream-staging/` used to be recall-visible: a bulk-review batch's proposal
files, each embedding a full copy of a real note's content, were
keyword-recall candidates until this test's fix closed the gap (dream.py
already excluded the directory from its own source walk; recall.py had no
matching entry). `_dream-staging/` is unconditionally excluded.

`_archive/` is excluded by default too, but — since auto-organization part
1 task 5 — independently reopenable via `include_archive=True`
(`--include-archive` on the CLI), mirroring `_inbox/`'s existing
`include_inbox` toggle exactly: an archived memory answers an explicit
archive search, never ordinary recall. `_shelf/` is never excluded at all
— the shelf is a browse convention, not a search boundary.

Run directly:
    cd scripts && python3 -m unittest test_recall_exclusions
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_SKILL_SCRIPTS = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
if str(_SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SKILL_SCRIPTS))

import recall  # noqa: E402


class TestIterEntryPathsExclusions(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _write(self, rel: str) -> None:
        p = self.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("---\nkind: note\n---\nbody\n", encoding="utf-8")

    def test_dream_staging_subtree_excluded(self):
        self._write("memory/reference/live-note.md")
        self._write("desk/scratch/inbox-20260712-abc/123-proposal.md")
        paths = recall._iter_entry_paths(self.vault)
        names = {p.name for p in paths}
        self.assertIn("live-note.md", names)
        self.assertNotIn("123-proposal.md", names)

    def test_an_archive_subtree_is_walked_and_dampened_not_excluded(self):
        # The axis-per-space landing retired the exclusion. A directory no
        # longer hides a note: the archive class ranks it at x0.95 wherever it
        # sits, which is what the daemon has always done and what this arm did
        # not. An exclusion cannot be out-ranked by a better match, so a note
        # the operator was looking for was unreachable in one arm and merely
        # quiet in the other, and which arm answered depended on whether the
        # daemon happened to be up.
        self._write("memory/reference/live-note.md")
        self._write("desk/projects/foo/_archive/old.md")
        paths = recall._iter_entry_paths(self.vault)
        names = {p.name for p in paths}
        self.assertIn("live-note.md", names)
        self.assertIn("old.md", names)

    def test_the_archive_class_is_what_quiets_it(self):
        self.assertTrue(recall.in_archive_class("desk/projects/foo/_archive/old.md"))
        self.assertTrue(recall.in_archive_class("agent/archive/memory/semantic/a.md"))
        self.assertTrue(recall.in_archive_class("projects/completed/blog/x.md"))
        self.assertFalse(recall.in_archive_class("memory/reference/live-note.md"))
        # A file is not a directory, and a word inside a name is not the name.
        self.assertFalse(recall.in_archive_class("projects/agentm/completed.md"))
        self.assertFalse(recall.in_archive_class("projects/agentm/archived-ideas/x.md"))

    def test_shelf_subtree_never_excluded(self):
        # Task 5: the shelf is a browse convention, not a search boundary —
        # no toggle needed, it's simply never in the exclusion set.
        self._write("memory/_shelf/old-plan.md")
        paths = recall._iter_entry_paths(self.vault)
        names = {p.name for p in paths}
        self.assertIn("old-plan.md", names)


class TestQueryEndToEndArchiveAndShelf(unittest.TestCase):
    """Task 5's own verification bar, exercised through the real
    recall.query() pipeline (mode="stub" -- deterministic, no network):
    a shelved artifact is found by ordinary search; an archived memory is
    not found by ordinary search but is found with include_archive=True."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _write(self, rel: str, body: str) -> None:
        p = self.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"---\nkind: note\nslug: {Path(rel).stem}\n---\n{body}\n", encoding="utf-8")

    def test_shelved_artifact_found_by_ordinary_search(self):
        self._write("memory/_shelf/old-plan.md", "widget subsystem retry logic notes")
        results = recall.query(vault=self.vault, query_text="widget subsystem", k=5)
        paths = {r["path"] for r in results}
        self.assertIn("memory/_shelf/old-plan.md", paths)

    def test_an_archived_memory_is_found_and_ranks_below_its_twin(self):
        """The reversal, end to end.

        This asserted that an `_archive/` note was absent from an ordinary
        search and came back only with `include_archive=True`. The
        axis-per-space landing retired that exclusion: the note is served, at
        x0.95 (eased from x0.30 in task 236), below an equally-good live twin. Same intent — the archive does
        not crowd the present — expressed as a rank rather than an absence, so
        the note is still reachable when it is the only answer.
        """
        self._write("memory/_archive/old-widget.md", "widget subsystem retry logic notes")
        self._write("memory/reference/live-widget.md", "widget subsystem retry logic notes")
        results = recall.query(vault=self.vault, query_text="widget subsystem", k=5)
        paths = [r["path"] for r in results]
        self.assertIn("memory/_archive/old-widget.md", paths)
        self.assertEqual(paths[0], "memory/reference/live-widget.md",
                         "the archived twin outranked the live note")
        # The multiplier itself, asserted where it is not tangled up with RRF's
        # own rank contributions: the two notes fuse at different ranks, so
        # their combined scores are not in the ratio of their dampens.
        self.assertEqual(
            recall._area_demotion("memory/_archive/old-widget.md", self.vault), 0.95)
        self.assertEqual(
            recall._area_demotion("memory/reference/live-widget.md", self.vault), 1.0)


class TestALessonOutranksWhatTaughtIt(unittest.TestCase):
    """A source stamped `consolidated_into` ranks at x0.30 in this arm, the same
    number the daemon's `ClassConsolidated` gives it.

    Once the weekly crystallize phase writes a lesson, the cards it consolidated
    must not crowd the lesson out of recall — the operator's ruling, and the
    reason the stamp is immediate rather than something the decay curve gets to
    in six months. They stay where they are and stay findable: a query naming
    the specific case still reaches the card, below the lesson.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _write(self, rel: str, body: str, extra: str = "") -> None:
        p = self.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"---\nkind: note\nslug: {Path(rel).stem}\n{extra}---\n{body}\n",
                     encoding="utf-8")

    def test_the_stamp_is_what_moves_it(self):
        """The multiplier on its own, where it is not tangled up with RRF's own
        rank contributions."""
        self.assertEqual(recall._stamp_demotion(
            {"consolidated_into": "[[widget-retries]]"}), 0.30)
        self.assertEqual(recall._stamp_demotion({}), 1.0)
        # A writer mid-edit leaves the key with nothing after it. Not a stamp.
        self.assertEqual(recall._stamp_demotion({"consolidated_into": ""}), 1.0)
        self.assertEqual(recall._stamp_demotion({"consolidated_into": None}), 1.0)

    def test_the_lesson_comes_first_and_the_source_is_still_served(self):
        # The source is the better keyword match — it says the query's words
        # twice — so only the stamp can put the lesson above it. A fixture
        # where the lesson wins anyway would pass against a dampen that was
        # never applied.
        self._write("memory/crystallized/widget-retries.md",
                    "widget subsystem retry logic notes")
        self._write("memory/semantic/the-case.md",
                    "widget subsystem retry logic notes, widget subsystem again",
                    extra='consolidated_into: "[[widget-retries]]"\n')
        results = recall.query(vault=self.vault, query_text="widget subsystem", k=5)
        paths = [r["path"] for r in results]
        self.assertIn("memory/semantic/the-case.md", paths,
                      "a consolidated source was dropped rather than demoted")
        self.assertEqual(paths[0], "memory/crystallized/widget-retries.md",
                         "the card that taught the lesson outranked the lesson")

    def test_the_stamp_is_demoted_only_beside_its_lesson(self):
        """Task 182 step 3: with the candidates' lessons in hand, the 0.30
        applies only when one of the card's lessons is among them."""
        one = {"consolidated_into": "[[widget-retries]]"}
        listed = {"consolidated_into": '["[[other]]", "[[widget-retries]]"]'}
        parsed = {"consolidated_into": ["[[other]]", "[[widget-retries]]"]}
        for fm in (one, listed, parsed):
            self.assertEqual(recall._stamp_demotion(fm, {"widget-retries"}), 0.30, fm)
            self.assertEqual(recall._stamp_demotion(fm, {"something-else"}), 1.0, fm)
            self.assertEqual(recall._stamp_demotion(fm, set()), 1.0, fm)
        self.assertEqual(recall._stamp_demotion({}, {"widget-retries"}), 1.0)

    def test_a_source_whose_lesson_does_not_match_keeps_its_rank(self):
        # The stamped card says the query's words twice, the unstamped note
        # once; the lesson says none of them. With no lesson among the
        # candidates the card takes no demotion and stays first. Under the old
        # unconditional 0.30 the unstamped note would win.
        self._write("memory/crystallized/widget-retries.md",
                    "widget subsystem retry logic notes")
        self._write("memory/semantic/the-case.md",
                    "gadget sprocket timing notes, gadget sprocket again",
                    extra='consolidated_into: "[[widget-retries]]"\n')
        self._write("memory/semantic/plain.md", "gadget sprocket timing notes")
        results = recall.query(vault=self.vault, query_text="gadget sprocket", k=5)
        paths = [r["path"] for r in results]
        self.assertNotIn("memory/crystallized/widget-retries.md", paths)
        self.assertEqual(paths[0], "memory/semantic/the-case.md",
                         "a card was demoted though its lesson was not a candidate")

    def test_a_lesson_outside_the_top_k_does_not_demote_its_card(self):
        # Task 182 release review: the daemon counts a lesson only within the
        # arm's top k (#801); this arm counted any candidate, and the keyword
        # search returns every note sharing one query term.
        self._write("memory/crystallized/widget-retries.md", "widget retry logic notes")
        self._write("memory/semantic/the-case.md",
                    "gadget sprocket timing, gadget sprocket again",
                    extra='consolidated_into: "[[widget-retries]]"\n')
        self._write("memory/semantic/plain.md", "gadget sprocket timing")
        results = recall.query(vault=self.vault, query_text="gadget sprocket notes", k=1)
        self.assertEqual([r["path"] for r in results][0], "memory/semantic/the-case.md",
                         "a card was demoted beside a lesson outside the top k")

    def test_the_number_is_the_daemons_number(self):
        """0.30 on both sides, read from the two tables rather than asserted
        twice by hand: the same question answered differently depending on
        which arm was up is the failure this parity exists to stop."""
        go = (Path(__file__).resolve().parent.parent / "daemon" / "internal" /
              "note" / "classify.go").read_text(encoding="utf-8")
        self.assertIn("ClassConsolidated: 0.30,", go,
                      "the daemon's consolidated weight moved without this arm")
        self.assertEqual(recall._CONSOLIDATED_DEMOTION, 0.30)


class TestInboxExclusion(unittest.TestCase):
    """`_inbox/` never leaks into ordinary recall.

    This used to test `_is_inbox_path`, a defense-in-depth backstop that
    `_vec_search`/`_vec_search_filtered` applied to their sqlite-vec result
    rows — those two queried the index by rowid and never walked via
    `_iter_entry_paths`, so they had no exclusion of their own until a
    retroactive /review found the gap. Both searches and the backstop went
    with the vector stack. The exclusion those tests were really protecting
    still exists, in `_iter_entry_paths`, which every surviving search walks
    through — so the same intent is pinned against that instead of deleted
    along with the function that used to need reminding."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _write(self, rel: str) -> None:
        p = self.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("---\nkind: note\n---\nbody\n", encoding="utf-8")

    def test_inbox_subtree_excluded_at_any_depth(self):
        self._write("memory/reference/live-note.md")
        self._write("memory/_inbox/candidate.md")
        self._write("memory/_inbox/ingested/typography/domain-reference/deep.md")
        names = {p.name for p in recall._iter_entry_paths(self.vault)}
        self.assertIn("live-note.md", names)
        self.assertNotIn("candidate.md", names)
        self.assertNotIn("deep.md", names)

    def test_inbox_subtree_reopens_with_include_inbox(self):
        self._write("memory/_inbox/candidate.md")
        names = {p.name for p in recall._iter_entry_paths(self.vault, include_inbox=True)}
        self.assertIn("candidate.md", names)

    def test_inbox_substring_in_a_filename_is_not_the_directory(self):
        self._write("memory/reference/inbox-notes.md")
        names = {p.name for p in recall._iter_entry_paths(self.vault)}
        self.assertIn("inbox-notes.md", names)


if __name__ == "__main__":
    unittest.main()
