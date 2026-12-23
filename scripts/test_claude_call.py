#!/usr/bin/env python3
"""The one place a Python caller reads which model answered (vault task 244)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "harness" / "skills" / "memory" / "scripts"))

import claude_call as cc  # noqa: E402


def reply(**models) -> dict:
    return {"result": "ok", "modelUsage": {k.replace("_", "-"): {"outputTokens": v} for k, v in models.items()}}


class Answered(unittest.TestCase):
    def test_the_full_id_is_read_from_the_reply(self):
        self.assertEqual(cc.answered(reply(claude_opus_5_6=4)), "claude-opus-5-6")

    def test_the_longer_window_is_the_same_model(self):
        self.assertEqual(cc.answered({"modelUsage": {"claude-opus-5-6[1m]": {"outputTokens": 4}}}), "claude-opus-5-6")
        self.assertEqual(cc.answered({"modelUsage": {"opus": {"canonicalModel": "claude-opus-5-6"}}}),
                         "claude-opus-5-6")

    def test_of_several_the_one_that_wrote_most_and_a_tie_by_name(self):
        self.assertEqual(cc.answered(reply(claude_haiku_4_5=9, claude_opus_5_6=40)), "claude-opus-5-6")
        self.assertEqual(cc.answered(reply(claude_sonnet_5_6=4, claude_opus_5_6=4)), "claude-opus-5-6")
        self.assertEqual(cc.answered({"modelUsage": {"a": {"canonicalModel": "claude-sonnet-5-6"},
                                                     "b": {"canonicalModel": "claude-opus-5-6"}}}), "claude-opus-5-6")

    def test_a_reply_that_names_none_reads_as_empty(self):
        for odd in (None, {}, "text", {"modelUsage": None}, {"modelUsage": []}, {"modelUsage": {}}):
            self.assertEqual(cc.answered(odd), "", odd)

    def test_an_odd_entry_does_not_stop_the_night(self):
        self.assertEqual(cc.answered({"modelUsage": {"claude-opus-5-6": None}}), "claude-opus-5-6")
        self.assertEqual(cc.answered({"modelUsage": {"claude-opus-5-6": {"outputTokens": "many"}}}), "claude-opus-5-6")


class Tally(unittest.TestCase):
    def test_replies_are_counted_by_model_and_an_unnamed_one_shows(self):
        tally: dict = {}
        for r in (reply(claude_opus_5_6=4), reply(claude_opus_5_6=4), {"result": "ok"}):
            cc.count(tally, r)
        self.assertEqual(tally, {"claude-opus-5-6": 2, cc.UNKNOWN: 1})

    def test_no_reply_and_an_unnamed_error_count_for_nobody(self):
        tally: dict = {}
        for r in (None, {}, {"is_error": True, "result": "Not logged in", "modelUsage": {}}):
            cc.count(tally, r)
        self.assertEqual(tally, {})

    def test_an_error_that_names_its_model_counts(self):
        tally: dict = {}
        cc.count(tally, {**reply(claude_opus_5_6=4), "is_error": True})
        self.assertEqual(tally, {"claude-opus-5-6": 1})

    def test_another_runs_tally_is_added_and_anything_else_is_left_out(self):
        tally = {"claude-opus-5-6": 1}
        cc.add(tally, {"claude-opus-5-6": 2, "claude-sonnet-5-6": 1, "odd": "x", "flag": True})
        cc.add(tally, None)
        self.assertEqual(tally, {"claude-opus-5-6": 3, "claude-sonnet-5-6": 1})


if __name__ == "__main__":
    unittest.main()
