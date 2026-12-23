#!/usr/bin/env python3
"""Tests for scripts/health/dreaming_check.py and night_records.py (task 212 step 8).

A scratch vault holds two made-up cards. A fake daemon indexes the files as the
real one does (a superseded note leaves search) and ranks them by shared words.
Between the two askings each test does what a night might: a merge that keeps
both facts, a merge that drops one, a rewording, nothing at all.

No test reaches a model, the live daemon or the live vault.

Run: python3 scripts/test_dreaming_check.py
"""
from __future__ import annotations

import datetime
import io
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
for p in (str(_HERE / "health"), str(_HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

import dreaming_check as dc  # noqa: E402
import night_records as nr  # noqa: E402
import spend_ledger as sl  # noqa: E402

NIGHT = "2030-05-01"  # noon on the 1st to noon on the 2nd


def at(day: int, hour: int, minute: int = 0) -> float:
    return datetime.datetime(2030, 5, day, hour, minute).timestamp()


def card(title: str, body: str, extra: str = "lifecycle: active\n") -> str:
    return f"---\ntitle: {title}\ntype: reference\ncreated: 2030-04-01\n{extra}---\n\n{body}\n"


PUMP = card("The greenhouse pump trips above nine litres",
            "Keep the greenhouse pump under nine litres a minute, or it trips the breaker.")
VALVE = card("The greenhouse valve sticks when cold",
             "Warm the greenhouse valve with the lamp first: it sticks below four degrees.")
QUESTIONS = [
    {"id": "pump-limit", "question": "How much water can the greenhouse pump move?",
     "answer": [["nine litres", "9 litres"]]},
    {"id": "valve-cold", "question": "Why does the greenhouse valve stick?", "answer": [["four degrees"], ["lamp"]]},
]


class Vault(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.mem = Path(tmp.name) / "vault"
        self.state = Path(tmp.name) / "state"
        self.state.mkdir()
        self.semantic = self.mem / "memory" / "semantic"
        self.semantic.mkdir(parents=True)
        self.qpath = Path(tmp.name) / "questions.json"
        self.ask(QUESTIONS)
        (self.semantic / "pump.md").write_text(PUMP, encoding="utf-8")
        (self.semantic / "valve.md").write_text(VALVE, encoding="utf-8")
        self.now = at(2, 2, 5)
        self.calls: list = []
        self.slept: list = []
        self.broken = ""           # "search" or "embed": that command fails
        self.hidden_for = 0        # how many searches return nothing, from now
        self.found = None          # the search's whole reply, when a test sets it
        self.down_for = 0          # how many searches fail, from now
        root = mock.patch.object(dc.canary, "vault_root", lambda m: Path(m))
        root.start()
        self.addCleanup(root.stop)

    def ask(self, rows):
        self.qpath.write_text(json.dumps({"questions": rows}), encoding="utf-8")

    def daemon(self, argv, input_text=None, timeout=60, env=None):
        self.calls.append(argv)
        if argv[1] == "embed":
            return (1, "", "no model\n") if self.broken == "embed" else (0, "", "")
        self.assertEqual(argv[argv.index("-surface") + 1], "measure")
        if self.down_for:
            self.down_for -= 1
            return 1, "", "restarting"
        if self.broken == "search":
            return 1, "", "no index"
        if self.found is not None:
            return 0, json.dumps(self.found), ""
        if self.hidden_for:
            self.hidden_for -= 1
            return 0, json.dumps({"results": None}), ""
        words = set(re.findall(r"\w{4,}", argv[argv.index("-question") + 1].lower()))
        hits = []
        for p in self.mem.rglob("*.md"):
            text = p.read_text(encoding="utf-8")
            if "lifecycle: superseded" in text:
                continue
            n = len(words & set(re.findall(r"\w{4,}", text.lower())))
            if n:
                hits.append((-n, p.relative_to(self.mem).as_posix()))
        return 0, json.dumps({"results": [{"path": r} for _, r in sorted(hits)]}), ""

    def ran(self, job: str, **marker):
        (self.state / f"{job}.json").write_text(json.dumps({"status": "done", **marker}), encoding="utf-8")

    def check(self, **more) -> dc.Check:
        return dc.Check(**more, memory_root=self.mem, state_dir=self.state, questions=self.qpath,
                        runner=self.daemon, clock=lambda: self.now, sleep=self.slept.append, agentmd="agentmd")

    def night(self, change=lambda: None) -> dict:
        self.check().before()
        change()
        self.ran("dreaming", last_run=at(2, 2), last_real_run=at(2, 2))  # the runner stamps the cycle's start
        self.now = at(2, 2, 40)
        return self.check().after()

    def merge(self, survivor: str):
        (self.semantic / "pump.md").write_text(survivor, encoding="utf-8")
        (self.semantic / "valve.md").write_text(
            VALVE.replace("lifecycle: active", "lifecycle: superseded"), encoding="utf-8")

    def row(self, now=None) -> dict:
        return dc.row(now=self.now if now is None else now, state_dir=self.state)


class ANight(Vault):
    def test_a_planted_bad_merge_turns_the_row_failed(self):
        rec = self.night(lambda: self.merge(PUMP))  # the survivor never took the valve's fact
        self.assertEqual(rec["lost"], [{"id": "valve-cold", "still_in_a_card": False}])
        r = self.row()
        self.assertEqual((r["state"], r["lost"]), ("FAILED", 1))
        self.assertIn("valve-cold", r["why"])
        self.assertIn("2030-05-02 02:40", dc.render(r))

    def test_a_merge_that_keeps_both_facts_is_proven(self):
        both = PUMP + "\nThe greenhouse valve can stick below four degrees: warm it with the lamp.\n"
        rec = self.night(lambda: self.merge(both))
        self.assertEqual((rec["lost"], rec["changed"]), ([], 2))
        r = self.row()
        self.assertEqual((r["state"], r["lost"]), ("PROVEN", 0))

    def test_a_rename_and_a_rewording_keep_the_answer(self):
        def change():
            (self.semantic / "pump.md").unlink()
            (self.semantic / "greenhouse-pump-limit.md").write_text(
                PUMP.replace("nine litres", "**9 litres**"), encoding="utf-8")
        self.night(change)
        self.assertEqual(self.row()["state"], "PROVEN")

    def test_an_answer_that_is_on_file_but_not_found_is_lost_and_says_so(self):
        def change():
            self.merge(PUMP + "\nextra\n")
            (self.semantic / "other.md").write_text(
                card("Notes", "four degrees, lamp"), encoding="utf-8")  # no word of the question
        rec = self.night(change)
        self.assertEqual(rec["lost"], [{"id": "valve-cold", "still_in_a_card": True}])
        self.assertIn("not found", self.row()["why"])

    def test_an_answer_that_comes_back_on_a_second_asking_is_not_lost(self):
        def change():
            (self.semantic / "pump.md").write_text(PUMP + "\nMore.\n", encoding="utf-8")
            self.hidden_for = 2  # the index is a moment behind for both questions
        rec = self.night(change)
        self.assertEqual(rec["lost"], [])
        self.assertEqual(self.slept, [dc.RETRY_SECONDS])
        self.assertEqual(rec["after"]["answered"], ["pump-limit", "valve-cold"])

    def test_a_question_never_answered_is_not_a_lost_one(self):
        self.ask(QUESTIONS + [{"id": "roof", "question": "What colour is the roof?", "answer": [["teal"]]}])
        rec = self.night(lambda: (self.semantic / "pump.md").write_text(PUMP + "\nMore.\n", encoding="utf-8"))
        self.assertEqual(rec["lost"], [])
        self.assertIn("all 2 answers it had, of 3 questions", self.row()["why"])

    def test_a_night_that_changed_no_card_proves_nothing(self):
        self.night()
        self.assertEqual(self.row()["state"], "UNCHECKED")

    def test_no_question_answered_before_is_a_failed_check(self):
        self.ask([{"id": "roof", "question": "What colour is the roof?", "answer": [["teal"]]}])
        self.night(lambda: self.merge(PUMP))
        self.assertEqual(self.row()["state"], "FAILED")

    def test_both_askings_embed_first(self):
        self.night()
        kinds = [c[1] for c in self.calls]
        self.assertEqual(kinds, ["embed", "search", "search"] * 2)

    def test_a_second_first_asking_does_not_replace_the_nights_own(self):
        self.check().before()
        self.merge(PUMP)            # the damage is done
        self.now = at(2, 3)
        self.check().before()       # asked again by hand, too late to be "before"
        self.now = at(2, 3, 30)
        self.assertEqual([x["id"] for x in self.check().after()["lost"]], ["valve-cold"])

    def test_a_retried_job_cannot_hide_a_lost_answer(self):
        self.night(lambda: self.merge(PUMP))
        both = PUMP + "\nThe greenhouse valve sticks below four degrees: warm it with the lamp.\n"
        self.merge(both)            # put right by hand before the runner tries again
        self.now = at(2, 3, 40)
        self.check().before()
        self.assertEqual([x["id"] for x in self.check().after()["lost"]], ["valve-cold"])

    def test_a_first_asking_retried_after_the_writers_does_not_count(self):
        def ran():
            (self.state / "dreaming.json").write_text(json.dumps({"last_run": at(2, 2, 30)}), encoding="utf-8")
        self.broken = "search"
        self.check().before()
        ran()
        self.merge(PUMP)
        self.broken, self.now = "", at(2, 3)
        self.assertIn("exited 1", self.check().before()["before"]["problem"])
        nr.path(dc.CHECK, NIGHT, self.state).unlink()  # nor one that never ran in time
        self.assertIn("already begun (dreaming)", self.check().before()["before"]["problem"])

    def test_dreaming_run_by_hand_the_evening_before_is_not_the_nights(self):
        (self.state / "dreaming.json").write_text(json.dumps({"last_run": at(1, 21)}), encoding="utf-8")
        self.assertEqual(self.check().before()["before"]["problem"], "")

    def test_a_second_asking_that_failed_can_be_tried_again(self):
        def change():
            self.merge(PUMP)
            self.broken = "search"
        self.night(change)
        self.broken = ""
        rec = self.check().after()
        self.assertEqual((len(rec["lost"]), rec["changed"]), (1, 1))

    def test_the_canarys_card_is_not_a_change(self):
        def change():
            (self.semantic / "c.md").write_text(card(
                "A test", "x", "instrument: canary\ncanary: canarybcdfghjk\n"), encoding="utf-8")
        self.assertEqual(self.night(change)["changed"], 0)

    def test_the_daemons_own_test_card_is_not_a_change(self):
        page = card("A self-probe", "This note is not a memory.", "probe: self-probe\n")
        self.assertEqual(self.night(lambda: (self.semantic / "p.md").write_text(page, encoding="utf-8"))["changed"], 0)

    def test_an_evening_try_does_not_stand_in_for_the_night(self):
        self.now = at(1, 20)
        self.check(trying=True).before()
        (self.semantic / "pump.md").write_text(PUMP + "\nTidied.\n", encoding="utf-8")
        self.check(trying=True).after()
        self.assertEqual(nr.nights(dc.CHECK, self.state), [])
        self.now = at(2, 2, 5)
        self.night(lambda: self.merge(PUMP))
        self.assertEqual((self.row()["state"], self.row()["lost"]), ("FAILED", 1))

    def test_an_early_second_asking_does_not_stand_in_for_the_last(self):
        self.night(lambda: (self.semantic / "pump.md").write_text(PUMP + "\nMore.\n", encoding="utf-8"))
        self.assertEqual(self.row()["state"], "PROVEN")
        self.merge(PUMP)  # a job later in the same cycle; its marker has the cycle's start
        self.now = at(2, 2, 50)
        self.check().after()
        self.assertEqual((self.row()["state"], self.row()["lost"]), ("FAILED", 1))

    def test_a_lost_answer_stays_lost_through_a_failed_asking(self):
        self.night(lambda: self.merge(PUMP))
        self.broken = "search"
        self.check().after()
        self.broken = ""
        (self.semantic / "valve.md").write_text(VALVE, encoding="utf-8")
        self.assertEqual([x["id"] for x in self.check().after()["lost"]], ["valve-cold"])
        self.assertEqual((self.row()["state"], self.row()["lost"]), ("FAILED", 1))

    def test_a_night_with_no_dreaming_proves_nothing(self):
        self.check().before()
        self.merge(PUMP + "\nThe greenhouse valve sticks below four degrees: warm it with the lamp.\n")
        self.check().after()
        self.assertEqual(self.row()["state"], "UNCHECKED")
        self.assertIn("no dreaming job had run", self.row()["why"])

    def test_a_folders_index_page_is_not_a_change(self):
        page = card("Facts", "All of them.", "kind: dir-index\n")
        self.assertEqual(self.night(lambda: (self.semantic / "_index.md").write_text(page, encoding="utf-8"))["changed"], 0)

    def test_a_card_out_of_use_is_no_answer_though_the_index_still_has_it(self):
        self.found = {"results": [{"path": "memory/semantic/pump.md"}, {"path": "memory/semantic/valve.md"}]}
        self.night(lambda: self.merge(PUMP))
        self.assertEqual((self.row()["state"], self.row()["lost"]), ("FAILED", 1))

    def test_an_answer_below_the_tenth_note_is_not_found(self):
        filler = []
        for i in range(dc.K):
            (self.semantic / f"f{i}.md").write_text(card("Filler", "Nothing here."), encoding="utf-8")
            filler.append({"path": f"memory/semantic/f{i}.md"})
        pump = {"path": "memory/semantic/pump.md"}
        c = self.check()
        self.found = {"results": filler[:-1] + [pump]}
        self.assertTrue(c.answered(QUESTIONS[0], "/"))
        self.found = {"results": filler + [pump]}
        self.assertFalse(c.answered(QUESTIONS[0], "/"))

    def test_a_note_recall_never_hands_over_is_no_answer(self):
        (self.mem / "inbox").mkdir()
        (self.mem / "inbox" / "p.md").write_text(PUMP, encoding="utf-8")
        with mock.patch("recall._daemon_admissible", lambda rel, **_k: not rel.startswith("inbox/")):
            self.found = {"results": [{"path": "inbox/p.md"}]}
            self.assertFalse(self.check().answered(QUESTIONS[0], "/"))

    def test_a_question_is_asked_as_recall_asks_it(self):
        import recall
        self.check().before()
        argv = next(c for c in self.calls if c[1] == "search")
        q = QUESTIONS[0]["question"]
        self.assertEqual(argv[argv.index("-mode") + 1], recall.DAEMON_SEARCH_MODE)
        self.assertEqual(argv[argv.index("-question") + 1], q)
        self.assertEqual(argv[-1], recall._daemon_query_terms(q))
        self.assertEqual(int(argv[argv.index("-k") + 1]), dc.K * recall.DAEMON_OVERFETCH)
        cwd = argv[argv.index("-cwd") + 1]
        self.assertIn("agentm-dreaming-check-", cwd)
        self.assertFalse(Path(cwd).exists())  # its own empty folder, and gone again

    def test_only_the_nights_own_card_list_is_kept_and_old_nights_are_pruned(self):
        for i in range(nr.KEEP_NIGHTS + 3):
            day = datetime.date(2029, 1, 1) + datetime.timedelta(days=i)
            nr.write(nr.path(dc.CHECK, day.isoformat(), self.state), {})
        old = nr.folder(dc.CHECK, self.state) / "2029-01-01.cards"
        old.write_text("{}", encoding="utf-8")
        self.check(trying=True).before()
        self.assertTrue(old.exists())  # a try leaves a night's own alone
        self.check().before()
        self.assertEqual([p.name for p in nr.folder(dc.CHECK, self.state).glob("*.cards")], [f"{NIGHT}.cards"])
        self.check().after()
        self.assertEqual(len(nr.nights(dc.CHECK, self.state)), nr.KEEP_NIGHTS)


class ACheckThatCouldNotRun(Vault):
    def failed(self, needle: str):
        r = self.row()
        self.assertEqual((r["state"], r["lost"]), ("FAILED", None), r)
        self.assertIn(needle, r["why"])

    def test_no_first_asking(self):
        self.now = at(2, 2, 40)
        self.check().after()
        self.failed("not asked before")

    def test_no_second_asking_once_the_window_has_closed(self):
        self.check().before()
        self.assertEqual(self.row()["state"], "UNCHECKED")  # still running
        self.now = at(2, 6, 1)
        self.failed("never asked again")

    def test_the_search_fails(self):
        def change():
            self.broken = "search"
        self.night(change)
        self.failed("exited 1")

    def test_the_first_search_fails(self):
        self.broken = "search"
        self.night(lambda: setattr(self, "broken", ""))
        self.failed("first asking failed")

    def test_the_set_changed_in_the_night(self):
        self.night(lambda: self.ask(QUESTIONS[:1]))
        self.failed("question set changed")

    def test_no_question_set(self):
        self.qpath.unlink()
        self.night()
        self.failed("no question set")

    def test_a_malformed_question_refuses_the_whole_set(self):
        for bad in ({"id": "x", "question": "?", "answer": []}, {"id": "x", "question": "?", "answer": ["loose"]},
                    {"id": "x", "question": "?", "answer": [["* * * * *"]]}, {"id": "", "question": "?", "answer": [["a"]]}, {"id": "x", "answer": [["a"]]},
                    QUESTIONS[0]):
            self.ask(QUESTIONS + [bad])
            with self.assertRaises(dc.CannotAsk, msg=bad):
                dc.load_questions(self.qpath)

    def test_a_failed_embed_is_named_beside_a_lost_answer(self):
        def change():
            self.broken = "embed"
            self.merge(PUMP)
        self.night(change)
        self.assertIn("the embed exited 1: no model", self.row()["why"])

    def test_a_first_asking_with_no_embeddings_is_no_first_asking(self):
        self.broken = "embed"
        self.night(lambda: setattr(self, "broken", ""))
        self.failed("first asking failed: the embed exited 1")

    def test_a_daemon_down_for_a_moment_does_not_cost_the_night(self):
        self.down_for = dc.RETRIES
        self.assertEqual(self.check().before()["before"], {
            "at": self.now, "answered": ["pump-limit", "valve-cold"], "problem": ""})
        self.assertEqual(self.slept, [dc.RETRY_SECONDS] * dc.RETRIES)

    def test_a_search_from_words_alone_is_no_asking(self):
        import recall
        self.found = {"results": [], "note": f"x {recall._DAEMON_HYBRID_DEGRADE_MARK} y"}
        self.night(lambda: setattr(self, "found", None))
        self.failed("words alone")

    def test_a_reply_that_is_no_list_of_notes(self):
        for bad in ([], {"results": 3}, {"results": [3]}, {}):
            self.found = bad
            with self.assertRaises(dc.CannotAsk, msg=bad):
                self.check().search("x", "/")

    def test_a_writer_after_the_second_asking(self):
        self.night(lambda: (self.semantic / "pump.md").write_text(PUMP + "\nMore.\n", encoding="utf-8"))
        self.ran("dreaming", last_run=at(2, 2, 0), last_real_run=at(2, 2, 0))
        self.assertEqual(self.row(at(2, 7))["state"], "PROVEN")
        self.ran("enrich-nightly", last_run=at(2, 3), last_real_run=at(2, 3))
        r = self.row(at(2, 7))
        self.assertEqual((r["state"], r["lost"]), ("FAILED", None))
        self.assertIn("enrich-nightly ran after the second asking", r["why"])

    def test_a_first_asking_after_a_writer_that_was_killed(self):
        self.ran("dreaming", status="start", started_at=at(2, 2, 2))
        self.assertIn("already begun (dreaming)", self.check().before()["before"]["problem"])

    def test_a_record_that_disagrees_with_itself_or_has_the_wrong_shape(self):
        ok = {"answered": ["a"]}
        for more in ({"before": {"answered": ["a", "b"]}, "after": {"answered": []}, "lost": []},
                     {"before": ok, "after": ok, "lost": {}, "questions": "2"},
                     {"before": {"answered": "abc"}, "after": {"answered": ""}, "lost": []},
                     {"before": {"answered": ["a"], "problem": "x"}, "after": ok, "lost": []},
                     {"before": ok, "after": "x"}, {"before": "x", "after": None},
                     {"before": ok, "after": ok, "lost": [], "questions": float("inf")},
                     {"before": ok, "after": ok, "lost": [], "questions": 0}):
            nr.write(nr.path(dc.CHECK, NIGHT, self.state), {"night": NIGHT, "questions": 2, "changed": 1, **more})
            r = self.row(at(2, 7))
            self.assertEqual((r["state"], r["lost"]), ("FAILED", None), more)
            dc.render(r)

    def test_an_unreadable_record(self):
        self.night(lambda: self.merge(PUMP))
        for text in ("{", "[]", json.dumps({"night": "2030-04-30"}), json.dumps(
                {"night": NIGHT, "before": {}, "after": {"answered": []}, "lost": [], "questions": 2})):
            nr.path(dc.CHECK, NIGHT, self.state).write_text(text, encoding="utf-8")
            r = self.row()
            self.assertEqual(r["state"], "FAILED", text)
            self.assertIn("can't be read", r["why"])


class TheNightTheRowSpeaksFor(Vault):
    def test_last_nights_result_is_not_the_next_nights(self):
        self.night(lambda: self.merge(PUMP + "\nstick, four degrees, lamp, greenhouse valve\n"))
        self.assertEqual(self.row(at(2, 23))["state"], "PROVEN")
        self.assertEqual(self.row(at(3, 5, 59))["state"], "PROVEN")  # the next window is still open
        r = self.row(at(3, 6))
        self.assertEqual((r["state"], r["evidence"], r["lost"]), ("STALE", None, None))
        self.assertIn(NIGHT, r["why"])

    def test_a_night_dreaming_ran_unchecked_is_failed(self):
        self.night(lambda: self.merge(PUMP))
        (self.state / "dreaming.json").write_text(json.dumps({"last_run": at(3, 2, 30)}), encoding="utf-8")
        r = self.row(at(3, 7))
        self.assertEqual(r["state"], "FAILED")
        self.assertIn("was not checked", r["why"])

    def test_a_slot_the_runner_skipped_is_not_a_run(self):
        nr.write(nr.path(dc.CHECK, "2030-04-20", self.state), {"night": "2030-04-20"})
        self.ran("dreaming", last_run=at(2, 2, 5), missed=True, last_real_run=at(1, 2) - 5 * 86400)
        self.assertEqual(self.row(at(2, 7))["state"], "STALE")

    def test_a_marker_that_is_no_marker(self):
        for m in ({"status": "start"}, {"last_run": "x"}, {"last_run": True}, {}):
            self.assertIsNone(nr.last_started(m))

    def test_before_the_first_check_the_row_is_stale(self):
        (self.state / "dreaming.json").write_text(json.dumps({"last_run": at(2, 2, 30)}), encoding="utf-8")
        self.assertEqual(self.row(at(2, 7))["state"], "STALE")

    def test_the_due_night(self):
        for when, night in ((at(2, 5, 59), "2030-04-30"), (at(2, 6), NIGHT), (at(2, 11, 59), NIGHT),
                            (at(2, 12), NIGHT), (at(3, 0), NIGHT), (at(3, 6), "2030-05-02")):
            self.assertEqual(nr.due_night(when), night)

    def test_old_records_are_pruned_and_strays_ignored(self):
        for d in range(1, 6):
            nr.write(nr.path("x", f"2030-01-0{d}", self.state), {})
        (nr.folder("x", self.state) / "notes.json").write_text("{}", encoding="utf-8")
        nr.prune("x", self.state, keep=2)
        self.assertEqual(nr.nights("x", self.state), ["2030-01-04", "2030-01-05"])


class TheAnswerMatch(unittest.TestCase):
    def test_every_group_must_be_there_as_whole_words(self):
        self.assertTrue(dc.holds("Costs **$16** a\nsquare foot", [["$16"], ["a square foot"]]))
        self.assertFalse(dc.holds("Costs $160 a square foot", [["$16"]]))
        self.assertFalse(dc.holds("Takes 19 litres", [["9 litres"]]))
        self.assertFalse(dc.holds("Only the lamp", [["lamp"], ["four degrees"]]))
        self.assertTrue(dc.holds("The operator\u2019s own", [["operator's own"]]))


class TheCommand(Vault):
    def test_after_exits_one_on_a_lost_answer_and_zero_otherwise(self):
        env = {"MEMORY_ROOT": str(self.mem), "AGENTM_RUNNER_HOME": str(self.state.parent / "home"),
               dc.QUESTIONS_ENV: str(self.qpath)}
        real = dc.Check
        def made(**kw):
            return real(**kw, runner=self.daemon, clock=lambda: self.now, sleep=self.slept.append)
        with mock.patch.dict(os.environ, env), mock.patch.object(dc, "Check", made), \
                redirect_stdout(io.StringIO()) as out:
            self.assertEqual(dc.main(["before"]), 0)
            (self.semantic / "pump.md").write_text(PUMP + "\nMore.\n", encoding="utf-8")
            self.assertEqual(dc.main(["after"]), 0)
            self.now = at(3, 2)
            self.assertEqual(dc.main(["before"]), 0)
            self.merge(PUMP)
            self.assertEqual(dc.main(["after"]), 1)
            self.now = at(3, 20)
            with redirect_stderr(io.StringIO()) as err:
                self.assertEqual((dc.main(["before"]), dc.main(["after"])), (2, 2))
            self.assertIn("--try", err.getvalue())
            self.assertEqual(nr.nights(dc.CHECK, self.state), [])  # the command's own state is under its home
        self.assertIn("2 of 2 questions answered", out.getvalue())
        self.assertIn("lost 1 of 2", out.getvalue())


if __name__ == "__main__":
    unittest.main()
