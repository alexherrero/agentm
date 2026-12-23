#!/usr/bin/env python3
"""Tests for scripts/health/card_grades.py (task 212 step 8).

A scratch vault holds made-up cards: new ones, older ones, and a newer note
that contradicts one of them. The model and the daemon are fakes behind the
grader's one runner; the spend ledger is the real one in a scratch folder.

No test reaches a model, the live daemon or the live vault.

Run: python3 scripts/test_card_grades.py
"""
from __future__ import annotations

import datetime
import io
import json
import os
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

import card_grades as cg  # noqa: E402
import night_records as nr  # noqa: E402
import spend_ledger as sl  # noqa: E402

NIGHT = "2030-05-01"
CLAIM = "The relay listens on port 4410 on every machine"
PROOF = "The relay moved to port 5520 and port 4410 is closed"
GOOD = {q: {"ok": True, "why": ""} for q in cg.QUESTIONS}


def at(day: int, hour: int, minute: int = 0) -> float:
    return datetime.datetime(2030, 5, day, hour, minute).timestamp()


def card(name: str, body: str, created: str, **more) -> str:
    front = {"title": name, "type": "reference", "summary": f"\"{name}, in short.\"", "status": "active",
             "lifecycle": "active", "created": created, **more}
    return "---\n" + "".join(f"{k}: {v}\n" for k, v in front.items()) + f"---\n\n{body}\n"


class Vault(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.mem = Path(tmp.name) / "vault"
        self.state = Path(tmp.name) / "state"
        self.semantic = self.mem / "memory" / "semantic"
        self.semantic.mkdir(parents=True)
        for i in range(12):
            self.put(f"new-{i:02}", card(f"New lesson {i}", f"Lesson {i} about the relay.", "2030-04-30"))
        for i in range(7):
            self.put(f"older-{i}", card(f"Older lesson {i}", f"Fact {i} about the relay queue.", "2030-01-10"))
        # Newer than every older card, and it contradicts none of them.
        self.log = self.mem / "notes" / "log.md"
        self.log.parent.mkdir()
        self.log.write_text(card("Work log", "The relay queue was tidied.", "2030-04-20"), encoding="utf-8")
        self.now = at(2, 2, 40)
        self.prompts: list = []
        self.answer_new = lambda prompt: GOOD
        self.answer_older = self.honest
        self.cost = 0.02
        self.reply = None       # what `claude` returns instead, when set
        self.daemon_code = 0
        self.asked_for: list = []
        self.found_rows = ...   # the search's rows, when a test sets them
        root = mock.patch.object(cg.canary, "vault_root", lambda m: Path(m))
        root.start()
        self.addCleanup(root.stop)

    def put(self, name: str, text: str):
        (self.semantic / f"{name}.md").write_text(text, encoding="utf-8")

    def plant_stale(self):
        """The planted stale fact: an older card, and a newer note that ends it."""
        for p in self.semantic.glob("older-*.md"):
            p.unlink()
        for i in range(4):
            self.put(f"older-{i}", card(f"Older lesson {i}", f"Fact {i} about the relay queue.", "2030-01-10"))
        self.put("relay-port", card("The relay's port", f"{CLAIM}.", "2030-01-10"))
        self.log.write_text(card("Work log", f"{PROOF}.", "2030-04-20"), encoding="utf-8")

    def honest(self, prompt: str) -> dict:
        """A model that reads: stale only when both sentences are before it."""
        if CLAIM in prompt and PROOF in prompt:
            return {"stale": True, "claim": CLAIM, "note": 1, "proof": PROOF, "why": "The port changed."}
        return {"stale": False}

    def runner(self, argv, input_text=None, cwd=None, timeout=60, env=None):
        if argv[0] == "claude":
            self.prompts.append(input_text)
            if self.reply is not None:
                return self.reply
            answer = (self.answer_older if "out of date" in input_text else self.answer_new)(input_text)
            text = answer if isinstance(answer, str) else json.dumps(answer)
            return 0, json.dumps({"result": text, "total_cost_usd": self.cost, "is_error": False,
                                  "usage": {"input_tokens": 10},
                                  "modelUsage": {"claude-sonnet-5-6": {"outputTokens": 9}}}), ""
        self.assertEqual(argv[1:5], ["search", "-json", "-surface", "measure"])
        self.asked_for += [a for a in argv if a.startswith("-note-project=")]
        if self.found_rows is not ...:
            return 0, json.dumps({"results": self.found_rows}), ""
        paths = ["notes/log.md"] + [p.relative_to(self.mem).as_posix() for p in sorted(self.semantic.glob("*.md"))]
        return self.daemon_code, json.dumps({"results": [{"path": p} for p in paths]}), "down"

    def grader(self, cap: float = 10.0) -> cg.Grader:
        return cg.Grader(memory_root=self.mem, state_dir=self.state, runner=self.runner, model="sonnet",
                         agentmd="agentmd", clock=lambda: self.now,
                         ledger=sl.Ledger(self.state, cap=cap, clock=lambda: self.now))

    def row(self, now=None) -> dict:
        return cg.row(now=self.now if now is None else now, state_dir=self.state)


class ANight(Vault):
    def test_the_record_names_the_model_that_answered(self):
        rec = self.grader().run()
        self.assertGreater(rec["calls"], 0)
        self.assertEqual((rec["model"], rec["answered"]), ("sonnet", {"claude-sonnet-5-6": rec["calls"]}))

    def test_a_second_run_of_the_night_keeps_the_first_ones_count(self):
        self.reply = (0, json.dumps({"result": "no json", "total_cost_usd": 0.01, "is_error": False,
                                     "modelUsage": {"claude-sonnet-5-5": {"outputTokens": 1}}}), "")
        first = self.grader().run()
        self.reply = None
        second = self.grader().run()
        self.assertEqual(second["answered"]["claude-sonnet-5-5"], first["calls"])
        self.assertEqual(second["answered"]["claude-sonnet-5-6"], second["calls"] - first["calls"])

    def test_a_planted_stale_fact_turns_the_row_failed(self):
        self.plant_stale()
        self.grader().run()
        r = self.row()
        self.assertEqual(r["state"], "FAILED")
        self.assertIn("relay-port is out of date: The port changed.", r["why"])
        self.assertEqual((r["score"]["older_ok"], r["score"]["older"]), (4, 5))

    def test_the_same_cards_with_no_newer_word_on_the_port_are_proven(self):
        self.plant_stale()
        self.log.write_text(card("Work log", "The relay queue was tidied.", "2030-04-20"), encoding="utf-8")
        self.grader().run()
        self.assertEqual(self.row()["state"], "PROVEN")

    def test_the_score_shows_its_date_and_both_sample_sizes(self):
        bad = {**GOOD, "clear": {"ok": False, "why": "It never says which machine."}}
        self.answer_new = lambda prompt: bad if "New lesson 3" in prompt or "New lesson 4" in prompt else GOOD
        rec = self.grader().run()
        line = cg.render(self.row())
        for needle in ("2030-05-02 02:40", "of 10 new cards good", "5 of 5 older cards still true",
                       "(sample 10 and 5)"):
            self.assertIn(needle, line)
        good = sum(r["good"] for r in rec["new"])
        self.assertEqual(self.row()["score"]["new_good"], good)
        self.assertEqual(self.row()["state"], "PROVEN")  # the new cards' score has no pass mark

    def test_an_older_nights_score_never_prints_as_the_current_one(self):
        self.grader().run()
        self.assertIsNotNone(self.row(at(3, 5, 59))["score"])  # still the newest night whose window has closed
        r = self.row(at(3, 6))
        self.assertEqual((r["state"], r["score"], r["evidence"]), ("STALE", None, None))
        line = cg.render(r)
        self.assertNotIn("of 10", line)
        self.assertIn(f"the newest grades are from {NIGHT}", line)

    def test_nothing_in_the_vault_is_written(self):
        self.plant_stale()
        before = {p: p.read_bytes() for p in self.mem.rglob("*") if p.is_file()}
        self.grader().run()
        self.assertEqual({p: p.read_bytes() for p in self.mem.rglob("*") if p.is_file()}, before)

    def test_a_small_vault_shows_the_sizes_it_had(self):
        for p in self.semantic.glob("*.md"):
            p.unlink()
        self.put("one", card("One lesson", "About the relay.", "2030-04-30"))
        self.grader().run()
        r = self.row()
        self.assertEqual((r["state"], r["score"]["new"], r["score"]["older"]), ("UNCHECKED", 1, 0))
        self.assertIn("no card is older than 14 days", r["why"])

    def test_an_empty_vault_proves_nothing(self):
        for p in self.semantic.glob("*.md"):
            p.unlink()
        self.grader().run()
        self.assertEqual((self.row()["state"], self.row()["score"]), ("UNCHECKED", None))


class WhichCards(Vault):
    def picked(self, graded=None, night=NIGHT):
        new, older = cg.pick(cg.live_cards(self.mem), graded or {}, today=datetime.date(2030, 5, 2), night=night)
        return [c.key for c in new], [c.key for c in older]

    def test_a_card_that_is_not_in_use_or_not_finished_is_left_out(self):
        for name, more in (("a", {"status": "superseded"}), ("b", {"lifecycle": "archived"}),
                           ("c", {"status": "merged"}), ("d", {"status": "unfiled"}),
                           ("e", {"instrument": "canary"}), ("f", {"title": ""})):
            self.put(f"out-{name}", card("Left out", "x", "2030-05-02", **more))
        self.assertFalse([k for k in self.picked()[0] if k.startswith("out-")])

    def test_the_newest_come_first(self):
        self.put("today", card("Today's", "x", "2030-05-02"))
        self.assertEqual(self.picked()[0][0], "today")

    def test_a_graded_new_card_is_not_graded_again(self):
        first = set(self.picked()[0])
        self.assertEqual(set(self.picked({"new": dict.fromkeys(first, NIGHT)})[0]),
                         {f"new-{i:02}" for i in range(12)} - first)

    def test_older_cards_come_round_longest_unchecked_first(self):
        graded = {"older": {f"older-{i}": f"2030-04-{20 + i}" for i in range(6)}}  # older-6 never
        self.assertEqual(self.picked(graded)[1], ["older-6", "older-0", "older-1", "older-2", "older-3"])

    def test_a_card_found_stale_comes_back_until_it_is_put_right(self):
        self.plant_stale()
        self.grader().run()
        for i in range(5, 12):
            self.put(f"older-{i}", card(f"Older lesson {i}", f"Fact {i} about the relay queue.", "2030-01-10"))
        for day in (3, 4):
            self.now = at(day, 2, 40)
            self.grader().run()
            self.assertIn("relay-port is out of date", self.row()["why"])
        self.put("relay-port", card("The relay's port", "The relay listens on port 5520.", "2030-01-10"))
        for day, there in ((5, True), (6, False)):
            self.now = at(day, 2, 40)
            rec = self.grader().run()
            self.assertEqual(any("relay-port" in r["card"] for r in rec["older"]), there)
            self.assertEqual(self.row()["state"], "PROVEN")

    def test_stale_cards_take_two_places_at_most(self):
        graded = {"older": {f"older-{i}": f"2030-04-{20 + i}" for i in range(4)},
                  "stale": {f"older-{i}": "x" for i in range(4)}}
        self.assertEqual(self.picked(graded)[1][:2], ["older-0", "older-1"])
        self.assertEqual(set(self.picked(graded)[1][2:]), {"older-4", "older-5", "older-6"})

    def test_a_folders_index_page_is_no_card(self):
        self.put("_index", card("Facts", "All of them.", "2030-05-02", kind="dir-index"))
        self.assertNotIn("_index", self.picked()[0])

    def test_the_daemons_own_test_card_is_no_card(self):
        # It writes one a day, so it would take one of the ten places every night.
        for name, value in (("probe-a", "self-probe"), ("probe-b", '"self-probe"')):
            self.put(name, card("A self-probe", "This note is not a memory.", "2030-05-02", probe=value))
        self.put("kept", card("A lesson", "About a probe.", "2030-05-02", probe="water"))
        picked = self.picked()[0]
        self.assertEqual([k for k in picked if k.startswith("probe-")], [])
        self.assertIn("kept", picked)

    def test_the_next_night_reads_other_cards_and_a_second_run_the_same_ones(self):
        first = self.grader().run()
        again = self.grader().run()
        self.assertEqual([r["card"] for r in first["new"]], [r["card"] for r in again["new"]])
        self.now = at(3, 2, 40)
        later = self.grader().run()
        self.assertFalse({r["card"] for r in first["new"]} & {r["card"] for r in later["new"]})
        self.assertEqual(len({r["card"] for r in first["older"] + later["older"]}), 7)

    def test_a_card_that_got_no_grade_is_tried_again(self):
        self.answer_new = lambda prompt: "no JSON here"
        self.answer_older = lambda prompt: "nor here"
        self.grader().run()
        self.assertEqual(cg.graded_before(self.state, "2030-05-02"), {"new": {}, "older": {}, "stale": {}})


class TheEvidence(Vault):
    def parts(self, *a, **k):
        return cg.passages(*a, today="2030-05-02", **k)

    def found(self, text: str):
        c = cg.Card("memory/semantic/relay-port.md", text)
        return self.grader().newer_notes(c)

    def test_only_a_note_newer_than_the_card_counts(self):
        body = f"{CLAIM}."
        self.assertEqual([d for _, d, _ in self.found(card("The relay's port", body, "2030-04-19"))][0], "2030-04-20")
        self.assertNotIn("notes/log.md", [r for r, _, _ in self.found(card("The relay's port", body, "2030-04-20"))])
        # An addition dated after the note means the card had the last word.
        later = body + "\n\n## Added by dreaming\n\n**2030-04-25 · lesson compile · fact**\n\nChecked again."
        self.assertNotIn("notes/log.md", [r for r, _, _ in self.found(card("The relay's port", later, "2030-01-10"))])

    def test_a_logs_old_lines_are_not_newer_evidence(self):
        text = ("2030-01-05 The relay used port 9000.\n\n## 2030-01-06\n\nThe relay used port 9001.\n\n"
                "## 2030-04-20\n\nThe relay uses port 5520.")
        self.assertEqual(self.parts(text, {"relay", "port"}, "2030-01-10", "2030-04-25"),
                         ("2030-04-20", "The relay uses port 5520."))

    def test_an_undated_part_has_the_day_of_what_it_sits_under(self):
        for old in ("## 2030-01-06\n\n### Relay\n\nThe relay used port 9001.",
                    "## 2030-01-06\n\n- the relay used port 9001",
                    "**2030-01-06 \u00b7 fact**\n\nThe relay used port 9001."):
            text = f"{old}\n\n## Now\n\nThe relay uses port 5520."
            self.assertEqual(self.parts(text, {"relay", "port"}, "2030-01-10", "2030-04-25"),
                             ("2030-04-25", "The relay uses port 5520."), old)

    def test_a_list_items_date_is_its_own(self):
        text = "- 2030-01-06 the relay used port 9001\n- the relay uses port 5520"
        self.assertEqual(self.parts(text, {"relay", "port"}, "2030-01-10", "2030-04-25")[1],
                         "- the relay uses port 5520")

    def test_a_date_inside_a_sentence_is_not_the_parts_own(self):
        text = "The 2030-01-06 port ruling on the relay is reversed."
        self.assertEqual(self.parts(text, {"relay"}, "2030-01-10", "2030-04-20"), ("2030-04-20", text))

    def test_the_passages_keep_to_their_length(self):
        text = "\n\n".join(f"relay line {i} " + "x" * 200 for i in range(50))
        self.assertLessEqual(len(self.parts(text, {"relay"}, "", "2030-04-20", limit=900)[1]), 900)

    def test_only_a_heading_that_is_dated_dates_what_follows(self):
        for head, day in (("## 2030-04-01", "2030-04-01"), ("## 2030-04-01 (second run)", "2030-04-01"),
                          ("## Third run (2030-04-01)", "2030-04-01"), ("### Third run \u2014 2030-04-01", "2030-04-01"),
                          ("## Changes since 2029-12-01", "2030-04-20"), ("## Renew by 2030-06-01", "2030-04-20"),
                          ("## 2030-06-01", "2030-04-20")):  # a day still to come dates nothing
            self.assertEqual(self.parts(f"{head}\n\nThe relay hums.", {"relay"}, "2030-01-10", "2030-04-20")[0], day, head)

    def test_the_end_of_a_long_part_is_read_too(self):
        self.only()
        for filler in ("The relay was looked at again today. " * 60, "x" * 2500 + " "):
            self.log.write_text(card("Work log", f"{filler}{PROOF}.", "2030-04-20"), encoding="utf-8")
            self.assertIn(PROOF, self.found((self.semantic / "relay-port.md").read_text(encoding="utf-8"))[0][2])

    def test_a_quote_must_be_there_and_be_a_phrase(self):
        text = "The relay\u2019s **port** is\n5520 \u2014 not 4410."
        self.assertTrue(cg.quoted("the relay's port is 5520", text))
        for bad in ("The relay's port is 4410", "port is", "", None, 5):
            self.assertFalse(cg.quoted(bad, text), bad)

    def test_a_stale_verdict_on_an_invented_quote_is_no_verdict(self):
        self.plant_stale()
        for wrong in ({"claim": "The relay listens on port 1"}, {"proof": "Nobody uses the relay any more"},
                      {"note": 9}, {"note": True}, {"note": None}):
            real = {"stale": True, "claim": CLAIM, "note": 1, "proof": PROOF, "why": "x", **wrong}
            self.answer_older = lambda p: real if CLAIM in p else {"stale": False}
            rec = self.grader().run()
            line = next(r for r in rec["older"] if "relay-port" in r["card"])
            self.assertFalse(line["graded"], wrong)
            r = self.row()
            self.assertEqual((r["state"], r["score"]["older"]), ("FAILED", 4))
            self.assertIn("1 card got no grade", r["why"])

    def test_a_card_nothing_newer_mentions_needs_no_call(self):
        self.log.unlink()
        for p in self.semantic.glob("new-*.md"):
            p.unlink()
        rec = self.grader().run()
        self.assertEqual((rec["calls"], len(rec["older"])), (0, 5))
        r = self.row()
        self.assertEqual((r["state"], r["score"]["older_compared"]), ("UNCHECKED", 0))
        self.assertIn("nothing was compared", r["why"])

    def test_a_dead_daemon_is_not_a_clean_bill(self):
        self.daemon_code = 1
        self.grader().run()
        r = self.row()
        self.assertEqual((r["state"], r["score"]["older"]), ("FAILED", 0))
        self.assertIn("search for newer notes", r["why"])


    def only(self, body: str = f"{CLAIM}.", **more) -> None:
        """One older card, and nothing else to grade."""
        for p in self.semantic.glob("*.md"):
            p.unlink()
        self.put("relay-port", card("The relay's port", body, "2030-01-10", **more))

    def test_an_old_log_with_a_new_section_is_newer_evidence(self):
        self.only()
        self.log.write_text(card("Work log", f"## 2030-01-06\n\nThe relay started.\n\n## 2030-04-20\n\n{PROOF}.",
                                 "2030-01-05"), encoding="utf-8")
        line = self.grader().run()["older"][0]
        self.assertEqual((line["stale"], line["newer_day"]), (True, "2030-04-20"))

    def test_enrichments_own_addition_does_not_make_the_card_newer(self):
        self.only(f"{CLAIM}.\n\n## Added by dreaming (2030-05-01)\n\nThis covers the relay.")
        self.log.write_text(card("Work log", f"{PROOF}.", "2030-04-20"), encoding="utf-8")
        self.grader().run()
        self.assertEqual(self.row()["state"], "FAILED")

    def test_the_search_is_asked_for_the_cards_project(self):
        """The daemon leaves out what a recall rule keeps apart from the project
        named, and a card with none is held to every rule (task 240)."""
        self.grader().run()
        self.assertEqual(self.asked_for, ["-note-project="] * 5)
        self.asked_for.clear()
        self.found(card("The relay's port", f"{CLAIM}.", "2030-04-19").replace("---\n", "---\nproject: clean\n", 1))
        self.assertEqual(self.asked_for, ["-note-project=clean"])

    def test_a_card_is_no_evidence_against_itself(self):
        self.only(f"{CLAIM}.\n\n## Added by dreaming (2030-05-01)\n\nThis covers the relay.")
        self.found_rows = [{"path": "memory/semantic/relay-port.md"}]
        self.assertEqual(self.grader().run()["older"][0]["compared_with"], [])

    def test_a_search_that_finds_nothing_at_all_is_not_a_clean_bill(self):
        for rows in (None, []):
            self.found_rows = rows
            self.grader().run()
            r = self.row()
            self.assertEqual((r["state"], r["score"]["older"]), ("FAILED", 0))
            self.assertIn("not even the card", r["why"])

    def test_a_proof_must_say_something_the_card_does_not(self):
        self.only()
        self.log.write_text(card("Work log", f"{CLAIM}.", "2030-04-20"), encoding="utf-8")
        self.answer_older = lambda p: {"stale": True, "claim": CLAIM, "note": 1, "proof": CLAIM, "why": "x"}
        line = self.grader().run()["older"][0]
        self.assertFalse(line["graded"])
        self.assertIn("words it holds itself", line["why_not"])

    def test_a_quote_ends_where_a_word_does(self):
        self.assertFalse(cg.quoted("the relay uses port 55", "The relay uses port 5520 now."))
        self.assertFalse(cg.quoted("lay uses port 5520", "The relay uses port 5520 now."))
        self.assertTrue(cg.quoted("\"The relay uses port 5520.\"", "The relay uses port 5520 now."))

    def test_the_canarys_and_the_sessions_own_notes_are_no_evidence(self):
        self.only()
        self.log.write_text(card("Work log", f"{PROOF}.", "2030-04-20", instrument="canary",
                                 canary="canarybcdfghjk"), encoding="utf-8")
        episode = self.mem / "memory" / "episodic" / "e.md"
        episode.parent.mkdir()
        episode.write_text(card("Session", f"{PROOF}.", "2030-04-20"), encoding="utf-8")
        self.found_rows = [{"path": "notes/log.md"}, {"path": "memory/episodic/e.md"}, {"path": "gone.md"}]
        self.assertEqual(self.grader().run()["older"][0]["compared_with"], [])

    def test_no_more_than_the_first_few_newer_notes_are_read(self):
        self.only()
        for i in range(cg.EVIDENCE_NOTES + 2):
            (self.log.parent / f"n{i}.md").write_text(card("Note", "The relay hums.", "2030-04-20"), encoding="utf-8")
        self.found_rows = [{"path": f"notes/n{i}.md"} for i in range(cg.EVIDENCE_NOTES + 2)]
        self.assertEqual(self.grader().run()["older"][0]["compared_with"],
                         [f"notes/n{i}.md" for i in range(cg.EVIDENCE_NOTES)])

    def test_a_note_with_no_date_has_its_files(self):
        self.only()
        self.log.write_text(f"{PROOF}.\n", encoding="utf-8")
        for day, seen in ((datetime.datetime(2030, 1, 9), []), (datetime.datetime(2030, 4, 20), ["notes/log.md"])):
            os.utime(self.log, (day.timestamp(), day.timestamp()))
            got = cg.Card("memory/semantic/relay-port.md", (self.semantic / "relay-port.md").read_text(encoding="utf-8"))
            self.assertEqual([r for r, _, _ in self.grader().newer_notes(got)], seen)


class TheCardAsRead(unittest.TestCase):
    def read(self, front: str, body: str = "Body.") -> str:
        c = cg.Card("a.md", f"---\n{front}status: active\ncreated: 2030-04-30\n---\n\n{body}\n")
        self.assertTrue(c.live())
        return cg.shown(c.front, c.body)

    def test_a_folded_or_wrapped_value_is_read_whole(self):
        self.assertEqual(self.read("title: >-\n  The relay\n  port\nsummary: The first half and\n  the second\n"),
                         "Title: The relay port\nSummary: The first half and the second\n\nBody.")

    def test_quotes_and_comments_are_not_the_value(self):
        self.assertEqual(self.read("title: \"The #2 relay\" # was: pump\nsummary: 'Short'\n"),
                         "Title: The #2 relay\nSummary: Short\n\nBody.")
        self.assertFalse(cg.Card("a.md", card("T", "b", "2030-04-30", status="superseded # by b")).live())

    def test_no_summary_line_for_a_card_without_one(self):
        self.assertEqual(self.read("title: T\nsummary:\ntags:\n  - relay\n"), "Title: T\n\nBody.")

    def test_windows_line_ends(self):
        c = cg.Card("a.md", card("T", "One.\n\nTwo.", "2030-04-30").replace("\n", "\r\n"))
        self.assertEqual((c.live(), c.created, c.body), (True, "2030-04-30", "One.\n\nTwo."))

    def test_a_long_card_is_cut(self):
        self.assertEqual(len(self.read("title: T\n", "x" * 9000)), cg.CARD_CHARS)

    def test_a_timestamp_is_a_day(self):
        self.assertEqual(cg.a_date("2030-04-30T10:00:00Z"), "2030-04-30")
        for no in ("12030-04-30", "2030-04-301", "2030-13-40", "", None):
            self.assertEqual(cg.a_date(no), "", no)


class TheVerdict(Vault):
    def line(self) -> dict:
        return self.grader().run()["new"][0]

    def test_every_fault_the_model_names_is_kept(self):
        self.answer_new = lambda p: {**GOOD, "clear": {"ok": False, "why": "No machine."}, "matches": {"ok": False}}
        got = self.line()
        self.assertEqual((got["good"], got["faults"]), (False, {"clear": "No machine.", "matches": ""}))
        self.assertEqual((self.row()["score"]["new_good"], self.row()["score"]["new"]), (0, 10))

    def test_a_reply_that_leaves_a_question_out_is_no_grade(self):
        self.cost = 0.001
        for q in cg.QUESTIONS:
            for bad in ({k: v for k, v in GOOD.items() if k != q}, {**GOOD, q: {"ok": "yes"}}, {**GOOD, q: True}):
                self.answer_new = lambda p, b=bad: b
                got = self.line()
                self.assertFalse(got["graded"], bad)
                self.assertIn(f"left out '{q}'", got["why_not"])


class ASecondRun(Vault):
    """The runner runs a failed job again the same night."""

    def test_it_keeps_a_stale_finding(self):
        self.plant_stale()
        self.cost = 0.10
        self.grader(cap=0.70).run()        # the older five, then no money for the new
        self.answer_older = lambda p: {"stale": False}
        self.cost = 0.02
        rec = self.grader().run()
        self.assertIn("relay-port is out of date", self.row()["why"])
        self.assertEqual((rec["calls"], self.row()["score"]["new"]), (15, 10))
        self.assertAlmostEqual(rec["cost_usd"], 0.70)

    def test_with_no_money_it_keeps_the_grades(self):
        self.reply = (1, "", "busy")
        self.grader().run()
        self.reply = None
        first = self.grader(cap=1.20).run()  # each failed call was booked at its whole hold
        graded = sum(r["graded"] for r in first["older"] + first["new"])
        self.assertGreater(graded, 5)
        again = self.grader(cap=0.01).run()
        self.assertEqual(sum(r["graded"] for r in again["older"] + again["new"]), graded)

    def test_a_finished_night_is_left_as_it_is(self):
        first = self.grader().run()
        self.now = at(2, 3, 40)
        self.assertEqual(self.grader().run(), first)
        self.assertEqual(len(self.prompts), 15)
        self.assertIn("02:40", cg.render(self.row()))

    def test_the_ceiling_is_the_nights_and_not_the_runs(self):
        self.cost = 0.24
        for _ in range(3):
            self.grader(cap=100).run()
        g = self.grader(cap=100)
        g.night = nr.TRY  # and runs by hand count
        g.run()
        spent = sl.Ledger(self.state, cap=100, clock=lambda: self.now).tonight()["by_check"][cg.CHECK]
        self.assertLessEqual(spent, cg.NIGHT_CAP_USD)

    def test_a_card_retired_since_gets_no_grade(self):
        self.answer_older = lambda p: "no JSON"
        gone = self.grader().run()["older"][0]["card"]
        (self.mem / gone).unlink()
        self.answer_older = self.honest
        rec = self.grader().run()
        self.assertEqual([r["card"] for r in rec["older"] if not r["graded"]], [gone])
        self.assertIn("no longer in use", rec["older"][0]["why_not"])

    def test_a_try_by_hand_touches_no_night(self):
        g = cg.Grader(memory_root=self.mem, state_dir=self.state, runner=self.runner, model="sonnet",
                      agentmd="agentmd", clock=lambda: self.now, trying=True,
                      ledger=sl.Ledger(self.state, cap=10, clock=lambda: self.now))
        g.run()
        g.run()  # and a try is always a whole one
        self.assertEqual(len(self.prompts), 30)
        self.assertTrue(nr.path(cg.CHECK, nr.TRY, self.state).is_file())
        self.assertEqual((nr.nights(cg.CHECK, self.state), self.row()["state"]), ([], "STALE"))


class AnOddReply(Vault):
    """Whatever comes back, the night leaves a record."""

    def odd(self, how, only: tuple = (2,)) -> dict:
        real, n = self.runner, [0]

        def runner(argv, **k):
            if argv[0] == "claude":
                n[0] += 1
                if n[0] in only:
                    return how()
            return real(argv, **k)
        g = self.grader()
        g.runner = runner
        return g.run()

    def test_one_odd_reply_costs_no_grade_and_one_that_stays_odd_costs_its_own(self):
        def raises():
            raise UnicodeEncodeError("cp1252", "\u2192", 0, 1, "no")
        deep = json.dumps({"result": '{"a":' + "[" * 200000 + "}", "total_cost_usd": 0.01, "usage": {"x": 1}})
        for i, how in enumerate((raises, lambda: (0, deep, ""), lambda: (0, "not JSON", ""))):
            self.state = self.mem.parent / f"once-{i}"
            rec = self.odd(how)
            self.assertEqual((rec["calls"], sum(not r["graded"] for r in rec["older"] + rec["new"])), (16, 0))
            self.state = self.mem.parent / f"twice-{i}"
            self.assertFalse(self.odd(how, only=(2, 16))["older"][1]["graded"])
            self.assertEqual(self.row()["state"], "FAILED")

    def test_a_price_that_is_no_number_leaves_a_record(self):
        rec = self.odd(lambda: (0, json.dumps({"result": "{}", "total_cost_usd": "n/a"}), ""))
        self.assertTrue(rec["older"][0]["graded"])
        self.assertEqual(rec["calls"], 2)  # what it cost is unknown, so no check spends more tonight
        self.assertIsNotNone(sl.Ledger(self.state, cap=10, clock=lambda: self.now).tonight()["unpriced"])

    def test_a_run_killed_midway_keeps_the_grades_it_paid_for(self):
        class Kill(BaseException):
            pass

        def kill():
            raise Kill()
        with self.assertRaises(Kill):
            self.odd(kill, only=(7,))
        r = self.row()
        self.assertEqual((r["state"], r["score"]["older"], r["score"]["new"]), ("FAILED", 5, 1))
        self.assertIn("has not finished", r["why"])
        rec = self.grader().run()
        self.assertEqual((rec["calls"], self.row()["state"]), (15, "PROVEN"))  # six before, nine now

    def test_a_search_from_words_alone_is_no_search(self):
        real = self.runner

        def wordy(argv, **k):
            code, out, err = real(argv, **k)
            if argv[0] != "claude":
                out = json.dumps({**json.loads(out), "note": "hybrid, but no query vector was available"})
            return code, out, err
        g = self.grader()
        g.runner = wordy
        g.run()
        self.assertEqual((self.row()["state"], self.row()["score"]["older"]), ("FAILED", 0))
        self.assertIn("words alone", self.row()["why"])

    def test_a_path_that_is_no_text(self):
        self.found_rows = [{"path": None}, {"path": "notes/log.md"}]
        self.assertEqual(sum(r["graded"] for r in self.grader().run()["older"]), 5)

    def test_three_odd_ones_in_a_row_end_the_night(self):
        g = self.grader()
        got = [g.grade_one({}, object(), mock.Mock(side_effect=KeyError("x"))) for _ in range(3)]
        self.assertEqual(got[:2], ["", ""])
        self.assertIn("KeyError", got[2])

    def test_failures_must_be_in_a_row_to_end_the_night(self):
        real, n = self.runner, [0]

        def two_in_three_fail(argv, **k):
            if argv[0] == "claude":
                n[0] += 1
                if n[0] % 3:
                    return 1, "", "busy"
            return real(argv, **k)
        g = self.grader(cap=100)
        g.runner = two_in_three_fail
        with mock.patch.object(cg, "NIGHT_CAP_USD", 100):
            rec = g.run()
        self.assertEqual((rec["calls"], rec["stopped"]), (25, ""))  # fifteen, and the ten that failed once more

    def test_a_failed_search_between_does_not_clear_the_count(self):
        g = self.grader()
        for e in (cg.CallFailed("x"), cg.CannotGrade("search"), cg.CallFailed("x")):
            self.assertEqual(g.grade_one({}, object(), mock.Mock(side_effect=e)), "")
        self.assertIn("3 calls in a row", g.grade_one({}, object(), mock.Mock(side_effect=cg.CallFailed("x"))))


class TheMoney(Vault):
    def ledger(self) -> dict:
        return sl.Ledger(self.state, cap=10, clock=lambda: self.now).tonight()

    def test_every_call_is_booked_under_the_check(self):
        rec = self.grader().run()
        t = self.ledger()
        self.assertEqual((rec["calls"], t["calls"], t["held_usd"]), (15, 15, 0.0))
        self.assertAlmostEqual(t["by_check"][cg.CHECK], 0.30)
        self.assertAlmostEqual(rec["cost_usd"], 0.30)

    def test_a_one_cent_cap_stops_it_and_the_row_says_so(self):
        rec = self.grader(cap=0.01).run()
        self.assertEqual((rec["calls"], rec["cost_usd"], self.prompts), (0, 0, []))
        r = self.row()
        self.assertEqual(r["state"], "FAILED")
        self.assertIn("stopped at cap", r["why"])

    def test_the_older_cards_are_read_first_when_money_is_short(self):
        self.plant_stale()
        self.cost = 0.10
        rec = self.grader(cap=0.70).run()  # five calls fit, and no sixth hold
        self.assertEqual([r["graded"] for r in rec["older"]], [True] * 5)
        self.assertEqual(self.row()["score"]["new"], 0)
        self.assertIn("out of date", self.row()["why"])

    def test_its_own_ceiling(self):
        self.cost = 0.24
        rec = self.grader(cap=100).run()
        self.assertLessEqual(rec["cost_usd"], cg.NIGHT_CAP_USD)
        self.assertIn("this check's own", rec["stopped"])

    def test_a_dead_login_stops_after_three_calls(self):
        self.reply = (1, "", "Failed to authenticate")
        rec = self.grader().run()
        self.assertEqual(rec["calls"], cg.MAX_FAILURES)
        self.assertIn("Failed to authenticate", self.row()["why"])

    def test_a_call_with_no_price_stops_the_night_and_keeps_what_was_paid_for(self):
        self.cost = None
        rec = self.grader().run()
        self.assertEqual((rec["calls"], sum(r["graded"] for r in rec["older"])), (1, 1))
        self.assertIn("no price", rec["stopped"])

    def test_a_ledger_that_cannot_book_a_call_stops_the_night(self):
        g = self.grader()
        with mock.patch.object(g.ledger, "settle", side_effect=OSError("disk")):
            rec = g.run()
        self.assertEqual((rec["calls"], sum(r["graded"] for r in rec["older"])), (1, 1))
        self.assertIn("could not book a call", rec["stopped"])


class TheRow(Vault):
    def test_a_record_that_cannot_be_read(self):
        for text in ("{", "[]", json.dumps({"night": "2030-04-30"}), json.dumps({"night": NIGHT}),
                     json.dumps({"night": NIGHT, "new": [{"graded": True}], "older": []}),
                     json.dumps({"night": NIGHT, "new": 3, "older": []})):
            p = nr.path(cg.CHECK, NIGHT, self.state)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            r = self.row()
            self.assertEqual((r["state"], r["score"]), ("FAILED", None), text)

    def test_grades_are_kept_long_enough_for_every_card_to_come_round(self):
        first = datetime.date(2029, 1, 1)
        for i in range(cg.KEEP_NIGHTS + 5):
            nr.write(nr.path(cg.CHECK, (first + datetime.timedelta(days=i)).isoformat(), self.state), {})
        self.grader().run()
        self.assertEqual(len(nr.nights(cg.CHECK, self.state)), cg.KEEP_NIGHTS)
        self.assertGreaterEqual(cg.KEEP_NIGHTS, 400)

    def test_the_command_waits_for_the_window(self):
        self.now = at(1, 21)
        with mock.patch.dict(os.environ, {"MEMORY_ROOT": str(self.mem)}), redirect_stdout(io.StringIO()) as out, \
                redirect_stderr(io.StringIO()) as err:
            g = self.grader()
            with mock.patch.object(cg, "Grader", lambda **_k: g):
                self.assertEqual(cg.main(["run"]), 2)
        self.assertIn("--try", err.getvalue())
        self.assertEqual(json.loads(out.getvalue())["total_cost_usd"], 0.0)
        self.assertEqual((self.prompts, nr.nights(cg.CHECK, self.state)), ([], []))

    def test_a_character_the_pipe_has_no_code_for_does_not_stop_it(self):
        self.plant_stale()
        self.answer_older = lambda p: ({**self.honest(p), "why": "4410 \u2192 5520"} if CLAIM in p else {"stale": False})
        g, out = self.grader(), io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        with mock.patch.dict(os.environ, {"MEMORY_ROOT": str(self.mem)}), \
                mock.patch.object(cg, "Grader", lambda **_k: g), redirect_stdout(out):
            self.assertEqual(cg.main(["run"]), 0)
        out.flush()
        self.assertIn(b"total_cost_usd", out.buffer.getvalue())

    def test_never_graded(self):
        r = self.row()
        self.assertEqual((r["state"], r["score"]), ("STALE", None))
        self.assertIn("none have been", r["why"])

    def test_the_command_fails_only_when_it_could_not_grade(self):
        env = {"MEMORY_ROOT": str(self.mem)}
        with mock.patch.dict(os.environ, env), redirect_stdout(io.StringIO()) as out:
            self.plant_stale()
            g = self.grader()
            with mock.patch.object(cg, "Grader", lambda **_k: g):
                self.assertEqual(cg.main(["run"]), 0)  # a stale card is a finding, not a fault
            last = json.loads(out.getvalue().strip().splitlines()[-1])
            self.assertEqual(last["state"], "FAILED")
            self.assertGreater(last["total_cost_usd"], 0)
            g = self.grader()
            with mock.patch.object(cg, "Grader", lambda **_k: g):
                self.assertEqual(cg.main(["run"]), 0)
            # A second run that had nothing to do spent nothing, and tells the runner so.
            self.assertEqual(json.loads(out.getvalue().strip().splitlines()[-1])["total_cost_usd"], 0)
            self.now = at(3, 2, 40)
            g = self.grader(cap=0.0)
            with mock.patch.object(cg, "Grader", lambda **_k: g):
                self.assertEqual(cg.main(["run"]), 1)


if __name__ == "__main__":
    unittest.main()
