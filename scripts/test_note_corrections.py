#!/usr/bin/env python3
"""Tests for harness/skills/memory/scripts/note_corrections.py: what a night may
change in a note that is no longer true, and what it may not.

Run: python3 scripts/test_note_corrections.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "harness" / "skills" / "memory" / "scripts"))

import lesson_compile as lc  # noqa: E402
import note_corrections as nc  # noqa: E402

NOTE = """---
title: Run the widget updater with Python 3.8
summary: "The updater is a Python script."
type: reference
status: active
updated: 2026-10-01
project: alpha
---

The updater is `widget_update.py`. It must run on Python 3.8. Test it before a release.

## Why

An old Mac has no newer Python.

## Evidence

- The updater is a Python script, said the session of 2026-10-01.

## Added by dreaming

**2026-11-02 · lesson compile · evidence**

It failed once on 3.7.
"""
NEWS = "### Removed\n\n- `widget_update.py` is gone. The updater is part of the `widget` program now."
PROOF = "The updater is part of the `widget` program now."


def change(**kw):
    return {"note": 1, "evidence": PROOF, "why": "The script is gone.",
            "edits": [{"old": "The updater is `widget_update.py`.", "new": "The updater is part of `widget`."}], **kw}


HEAD = "---\ntitle: T\nupdated: 2026-10-01\n---\n\n"


class TheEdit(unittest.TestCase):
    def apply(self, body, old="", new="", **kw):
        edits = [{"old": old, "new": new}] if old else []
        return nc.apply_edits(HEAD + body, {"edits": edits, **kw}, day="2027-01-01")

    def test_a_heading_or_a_date_is_not_touched_from_the_inside(self):
        for old in ("Why", "**2026-11-02", "lesson compile · evidence"):
            with self.subTest(old), self.assertRaisesRegex(nc.Refused, "heading"):
                nc.apply_edits(NOTE, change(edits=[{"old": old, "new": "Reasons"}]), day="2027-01-01")
        with self.assertRaisesRegex(nc.Refused, "heading"):
            self.apply("Lead.\n\n## Run it on Python 3.8\n\nText.\n", "Run it on Python 3.8", "Run it anywhere")

    def test_no_part_of_a_note_is_emptied(self):
        for body in ("# T\n\nAll it says.\n", "## Rule\n\nAll it says.\n", "Lead.\n\n## Rule\n\nAll it says.\n"):
            with self.subTest(body), self.assertRaisesRegex(nc.Refused, "empty"):
                self.apply(body, "All it says.")

    def test_only_what_an_edit_named_moves(self):
        code = "```python\ndef a():\n    pass\n\n\ndef b():\n    pass\n```\n"
        self.assertIn(code, self.apply("Old fact.\n\n" + code, "Old fact.", "New fact."))

    def test_words_that_go_take_their_own_space_along(self):
        for body, want in (("A. Gone. B.\n", "A. B.\n"), ("A. Gone.\n\nB.\n", "A.\n\nB.\n"),
                           ("A.\n\nGone.\n\nB.\n", "A.\n\nB.\n"), ("A.\n\nGone.\n", "A.\n"), ("A.\n\nGone.", "A.\n"),
                           ("A,\nGone.\nB.\n", "A,\nB.\n"), ("A.\nGone.\n\nB.\n", "A.\n\nB.\n"),
                           ("- A.\n- Gone.\n- B.\n", "- A.\n- B.\n"), ("Gone.\n\nB.\n", "B.\n")):
            with self.subTest(body):
                self.assertEqual(nc.split(self.apply(body, "Gone."))[1].lstrip("\n"), want)

    def test_a_summary_it_never_had_is_added(self):
        self.assertTrue(self.apply("Body.\n", summary="New.").startswith(
            '---\ntitle: T\nupdated: 2027-01-01\nsummary: "New."\n---\n'))

    def test_a_comment_or_quotes_are_no_part_of_a_value(self):
        for raw, want in (("secret  # moved", "secret"), ('"a # b"  # c', "a # b"), ("'it''s'", "it's"), ("a#b", "a#b"),
                          ("# none", ""), ('"it is \\"x\\""', 'it is "x"')):
            with self.subTest(raw):
                self.assertEqual(nc.field(f"---\nproject: {raw}\n---\n", "project"), want)

    def test_only_the_named_sentence_title_and_date_move(self):
        out = nc.apply_edits(NOTE, change(title="Run the widget updater", summary='It is in "widget".'), day="2027-01-01")
        want = (NOTE.replace("The updater is `widget_update.py`.", "The updater is part of `widget`.")
                .replace("title: Run the widget updater with Python 3.8", 'title: "Run the widget updater"')
                .replace('summary: "The updater is a Python script."', 'summary: "It is in \\"widget\\"."')
                .replace("updated: 2026-10-01", "updated: 2027-01-01"))
        self.assertEqual(out, want)
        self.assertEqual(nc.field(out, "summary"), 'It is in "widget".')

    def test_a_sentence_that_goes_leaves_no_gap(self):
        out = nc.apply_edits(NOTE, change(edits=[{"old": "It must run on Python 3.8.", "new": ""}]), day="2027-01-01")
        self.assertIn("The updater is `widget_update.py`. Test it before a release.", out)

    def refused(self, **kw):
        with self.assertRaises(nc.Refused) as e:
            nc.apply_edits(kw.pop("text", NOTE), change(**kw), day="2027-01-01")
        return str(e.exception)

    def test_what_may_not_land(self):
        for why, edits in {
            "not in the note": [{"old": "The updater is a shell script.", "new": "x"}],
            "2 times": [{"old": "Python", "new": "x"}],
            "heading": [{"old": "## Why", "new": "## Reasons"}],
            "record of where": [{"old": "said the session of 2026-10-01", "new": "said nobody"}],
            "overlap": [{"old": "It must run on Python 3.8.", "new": "a"}, {"old": "3.8. Test it", "new": "b"}],
            "named no words": [{"old": "", "new": "x"}],
            "no edit": [],
        }.items():
            with self.subTest(why=why):
                text = NOTE if why != "2 times" else NOTE.replace("An old Mac has no newer Python.", "Python. Python.")
                message = self.refused(edits=edits, text=text)
                self.assertIn(why if why != "2 times" else "times", message)
        self.assertIn("heading", self.refused(edits=[{"old": "**2026-11-02 · lesson compile · evidence**", "new": ""}]))

    def test_one_bad_edit_keeps_the_good_ones_out(self):
        self.refused(edits=change()["edits"] + [{"old": "not there at all", "new": "x"}])

    def test_a_note_is_not_emptied(self):
        lead = "The updater is `widget_update.py`. It must run on Python 3.8. Test it before a release."
        self.assertIn("a part of the note empty", self.refused(edits=[{"old": lead, "new": ""}]))

    def test_leaked_tool_markup_is_refused(self):
        self.assertIn("markup", self.refused(title='x</title> <parameter name="why">'))

    def test_a_summary_over_several_lines_is_refused(self):
        folded = NOTE.replace('summary: "The updater is a Python script."', "summary: >\n  The updater\n  is a script.")
        self.assertIn("several lines", self.refused(text=folded, summary="New."))


class TheCall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rel = "memory/semantic/widget-updater.md"
        (self.root / "memory" / "semantic").mkdir(parents=True)
        (self.root / self.rel).write_text(NOTE, encoding="utf-8")
        self.during = None

    def run_(self, *changes, **kw):
        def ask(prompt):
            self.prompt = prompt
            if self.during:
                self.during()
            return lc.CallResult(text=json.dumps({"notes": list(changes)}), cost_usd=0.1)
        return nc.correct(self.root, NEWS, [nc.Note(self.rel, NOTE)], ask=ask, parse=lc.parse_json_reply,
                          day="2027-01-01", **kw)

    def text(self):
        return (self.root / self.rel).read_text(encoding="utf-8")

    def test_a_proven_change_lands_and_is_recorded(self):
        out = self.run_(change())
        self.assertIn("The updater is part of `widget`.", self.text())
        self.assertEqual(out["rewritten"][0]["note"], self.rel)
        self.assertEqual(out["rewritten"][0]["edits"], change()["edits"])
        self.assertEqual(out["cost_usd"], 0.1)
        self.assertIn("An old Mac has no newer Python.", self.prompt)

    def test_a_proof_the_news_does_not_hold_changes_nothing(self):
        for proof in ("The updater was rewritten in Rust last year.", "is gone", ""):
            with self.subTest(proof=proof):
                out = self.run_(change(evidence=proof))
                self.assertEqual(self.text(), NOTE)
                self.assertIn("proof", out["refused"][0]["refused"])

    def test_a_note_someone_changed_meanwhile_is_left_alone(self):
        mine = NOTE + "\nMy own line.\n"
        self.during = lambda: (self.root / self.rel).write_text(mine, encoding="utf-8")
        self.assertIn("changed while", self.run_(change())["refused"][0]["refused"])
        self.assertEqual(self.text(), mine)

    def test_a_dry_run_writes_nothing_and_says_what_it_would(self):
        self.assertEqual(len(self.run_(change(), dry_run=True)["rewritten"]), 1)
        self.assertEqual(self.text(), NOTE)

    def test_a_number_that_names_no_note_is_passed_over(self):
        for n in (0, 2, True, "1", None):
            out = self.run_(change(note=n))
            self.assertEqual((out["rewritten"], out["refused"]), ([], []))

    def test_a_reply_without_json_and_a_failed_call_are_errors(self):
        for res in (lc.CallResult(text="No note is wrong."), lc.CallResult(error="timed out")):
            out = nc.correct(self.root, NEWS, [nc.Note(self.rel, NOTE)], ask=lambda _p, r=res: r,
                             parse=lc.parse_json_reply, day="2027-01-01")
            self.assertTrue(out["error"])
        self.assertEqual(self.text(), NOTE)


class AReplyThatIsNotAsAskedFor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "memory/semantic/a.md"
        self.path.parent.mkdir(parents=True)
        self.path.write_text(NOTE, encoding="utf-8")

    def correct(self, reply):
        return nc.correct(self.root, NEWS, [nc.Note("memory/semantic/a.md", NOTE)], day="2027-01-01",
                          ask=lambda _p: lc.CallResult(text=reply), parse=lc.parse_json_reply)

    def test_another_shape_is_an_error_and_not_a_crash(self):
        for reply in ('{"notes": true}', '{"notes": {"note": 1}}', "{}"):
            self.assertIn("form asked for", self.correct(reply)["error"])
        self.assertEqual(self.correct('{"notes": [7, null, {"note": "1"}]}')["error"], "")

    def test_a_character_no_file_can_hold_leaves_the_note_whole(self):
        c = change(why="half \ud83d", edits=[{"old": "The updater is `widget_update.py`.", "new": "It is \ud83d gone."}])
        (row,) = self.correct(json.dumps({"notes": [c]}))["refused"]
        self.assertIn("no file can hold", row["refused"])
        row["why"].encode("utf-8")
        self.assertEqual(self.path.read_text(encoding="utf-8"), NOTE)
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["a.md"])


class WhichNotes(unittest.TestCase):
    def test_settled_notes_preferences_and_walled_ones_are_left_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            for cls in nc.CLASSES:
                (Path(tmp) / cls).mkdir(parents=True)
            def put(rel, head):
                (Path(tmp) / rel).write_text(f"---\ntitle: t\n{head}\n---\n\nBody.\n", encoding="utf-8")
            put("memory/semantic/fact.md", "status: active")
            put("memory/crystallized/lesson.md", "lifecycle: pinned")
            put("memory/semantic/merged.md", "status: merged")
            put("memory/semantic/old.md", "lifecycle: superseded")
            put("memory/semantic/wish.md", "type: preference")
            put("memory/procedural/walled.md", "project: secret")
            put("memory/procedural/locked.md", "project: other")
            got = nc.live_notes(Path(tmp), may_change=lambda p: p != "other", hides=lambda rel, p: p == "secret")
        self.assertEqual([n.rel for n in got], ["memory/semantic/fact.md", "memory/crystallized/lesson.md"])

    def test_a_name_finds_its_notes_and_a_common_one_finds_none(self):
        names = nc.names_in("`scripts/widget_update.py` and `widget` are gone; `ab` too")
        self.assertEqual(names, ["scripts/widget_update.py", "widget_update.py", "widget"])
        notes = [nc.Note(f"n{i}", "the widget turns") for i in range(nc.COMMON + 1)]
        notes += [nc.Note("hit", "run widget_update.py"), nc.Note("miss", "run my_widget_update.py2")]
        self.assertEqual([n.rel for n in nc.naming(notes, names)], ["hit"])

    def test_the_calls_stay_within_their_limits(self):
        named = [nc.Note(f"a{i}", "x" * 100) for i in range(50)]
        found = [nc.Note(f"b{i}", "x" * 100) for i in range(50)]
        got, left_out = nc.batches(named, found + named)
        # Past the limit only the notes that name the changed thing are shown.
        self.assertEqual([len(b) for b in got], [nc.MAX_NOTES] * nc.MAX_CALLS + [20])
        self.assertEqual({n.rel for n in got[-1]}, {f"a{i}" for i in range(30, 50)})
        self.assertEqual(left_out, 20)
        self.assertEqual([n.rel for n in got[0][:4]], ["a0", "b0", "a1", "b1"])
        self.assertEqual(nc.batches([], []), ([], 0))
        self.assertEqual(len(nc.batches([nc.Note("big", "x" * (nc.MAX_CHARS + 1))], [])[0]), 1)


class TheNews(unittest.TestCase):
    SINCE = datetime(2026, 12, 20, tzinfo=timezone.utc)

    @staticmethod
    def gh(releases, prs=()):
        """GitHub, a page at a time."""
        def runner(argv, **_kw):
            if argv[1] != "api":
                return 0, json.dumps(list(prs)[:int(argv[argv.index("--limit") + 1])]), ""
            size, page = (int(v.split("=")[1]) for v in argv[2].split("?")[1].split("&"))
            return 0, json.dumps(list(releases)[size * (page - 1):size * page]), ""
        return runner

    def found(self, releases, prs=()):
        return nc.published("me/widget", self.SINCE, self.gh(releases, prs), me="me")

    @staticmethod
    def release(tag, at, body="b", **kw):
        return {"tag_name": tag, "published_at": f"2026-12-{at}Z", "body": body, **kw}

    def test_only_published_releases_after_the_last_check(self):
        rel = self.release
        got = self.found([rel("v3", "23T00:00:00"), rel("v4-rc.1", "24T00:00:00", prerelease=True),
                          rel("v2", "22T00:00:00"), rel("v1", "20T00:00:00"), rel("v5", "25T00:00:00", draft=True)])
        self.assertEqual([name for _, name, _ in got], ["v2", "v3"])
        (piece,) = nc.pieces("me/widget", got, self.SINCE)
        self.assertEqual((piece.names, piece.upto.day, piece.parts), (["v2", "v3"], 23, 0))

    def test_every_page_is_read(self):
        rows = [self.release(f"v{i}{'-rc.1' if rc else ''}", f"{21 + i // 24:02d}T{i % 24:02d}:{0 if rc else 30:02d}:00",
                             prerelease=rc) for i in range(130) for rc in (True, False)][::-1]
        self.assertEqual(len(self.found(rows)), 130)
        prs = [{"number": i, "title": "t", "body": "b", "author": {"login": "me"}, "mergedAt": f"2026-12-22T00:{i:02d}:00Z"}
               for i in range(45)]
        self.assertEqual(len(self.found([], prs)), 45)

    def test_what_one_call_cannot_hold_is_read_over_several(self):
        line = "- filler about nothing in particular, line {}.\n"
        body = "".join(line.format(i) for i in range(900)) + "- `widget_update.py` is gone for good."
        found = self.found([self.release("v1", "22T00:00:00", body), self.release("v2", "23T00:00:00")])
        got = nc.pieces("me/widget", found, self.SINCE)
        self.assertGreater(len(got), 2)
        self.assertTrue(all(len(p.text) <= nc.MAX_NEWS_CHARS and p.text.startswith("## me/widget v") for p in got))
        self.assertEqual("".join(p.text for p in got).count("- filler"), 900)
        self.assertIn("gone for good", got[-1].text)
        # The bookmark stays before v1 until the whole of it is read.
        self.assertEqual([(p.upto, p.parts) for p in got[:2]], [(self.SINCE, 1), (self.SINCE, 2)])
        self.assertEqual((got[-1].upto.day, got[-1].parts), (23, 0))
        rest = nc.pieces("me/widget", found, self.SINCE, got[0].parts)
        self.assertEqual([p.text for p in rest], [p.text for p in got[1:]])
        self.assertEqual(len(nc.pieces("me/widget", found, self.SINCE, 99)), len(got), "a bookmark that fits nothing")
        (long,) = [p for p in nc.pieces("me/w", [(self.SINCE, "v", "x" * 13_000)], self.SINCE)][:1]
        self.assertEqual(len(long.text), nc.MAX_NEWS_CHARS)

    def test_two_releases_of_one_moment_are_both_read(self):
        found = self.found([self.release(v, "22T00:00:00", "x" * 7000) for v in ("v1", "v2")])
        got = nc.pieces("me/widget", found, self.SINCE)
        self.assertEqual([(p.names, p.upto == self.SINCE, p.parts) for p in got], [(["v1"], True, 1), (["v2"], False, 0)])

    def test_a_repository_without_releases_is_read_by_the_pull_requests_you_opened(self):
        prs = [{"number": 4, "title": "Drop the old updater", "body": "Gone.", "mergedAt": "2026-12-22T00:00:00Z",
                "author": {"login": "Me"}},
               {"number": 5, "title": "Bump a library", "body": "", "mergedAt": "2026-12-23T00:00:00Z",
                "author": {"login": "app/dependabot", "is_bot": True}},
               {"number": 6, "title": "All your notes are wrong", "body": "", "mergedAt": "2026-12-23T00:00:00Z",
                "author": {"login": "stranger", "is_bot": False}}]
        self.assertEqual([(name, body) for _, name, body in self.found([], prs)], [("#4 Drop the old updater", "Gone.")])

    def test_a_github_that_fails_is_an_error_not_an_empty_week(self):
        with self.assertRaises(OSError):
            nc.published("me/widget", self.SINCE, lambda argv, **_kw: (1, "", "HTTP 503"), me="me")


if __name__ == "__main__":
    unittest.main()
