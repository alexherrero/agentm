#!/usr/bin/env python3
"""Tests for recall_row.py — the proof page's "recall in sessions" row (task 212 step 6).

Every test builds its own records folder, compile runs and config in a scratch
directory; nothing reads this machine's engine state or config.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
_SKILL = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
for p in (_SKILL, _HERE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import metrics_push as mp  # noqa: E402
import recall_misses  # noqa: E402
import recall_row as rr  # noqa: E402

# 09:00 local on 2026-12-17: tonight's compile (about 02:00) has already run.
NOW = datetime(2026, 12, 17, 9, 0).timestamp()
TODAY = date(2026, 12, 17)


def night(days_ago: int) -> str:
    return (TODAY - timedelta(days=days_ago)).isoformat()


def compile_at(n: str) -> str:
    """A compile run at 02:10 local on night `n`, in the runs.jsonl spelling."""
    d = date.fromisoformat(n)
    return datetime(d.year, d.month, d.day, 2, 10).astimezone().isoformat()


class Scratch:
    def __init__(self, td: Path):
        self.records = td / "recall-misses"
        self.records.mkdir()
        self.runs = td / "runs.jsonl"
        self.runs.write_text("")

    def record(self, n: str, missed=1, given_unused=0, unknown=2, **over):
        rec = {"night": n, "at": compile_at(n),
               "counts": {"missed": missed, "given_unused": given_unused, "unknown": unknown,
                          "excluded": {"counted this week": 1}}}
        rec.update(over)
        (self.records / f"{n}.json").write_text(json.dumps(rec))

    def compiled(self, *nights: str):
        with self.runs.open("a") as f:
            for n in nights:
                f.write(json.dumps({"at": compile_at(n), "projects": {}, "spent": 0.1}) + "\n")

    def week(self, accepted="2026-12-15"):
        for i in range(7):
            self.compiled(night(i))
            self.record(night(i), missed=i, given_unused=1, unknown=2)
        return self.row(accepted=accepted)

    def row(self, accepted="2026-12-15", now=NOW):
        return rr.row(now=now, records_dir=self.records, runs_path=self.runs, accepted=accepted)


@contextlib.contextmanager
def scratch():
    with tempfile.TemporaryDirectory() as td:
        yield Scratch(Path(td))


class ProvenOnlyWhenAccepted(unittest.TestCase):
    def test_a_fresh_week_the_operator_accepted_reads_proven_with_its_date_and_counts(self):
        with scratch() as s:
            r = s.week()
        self.assertEqual(r["state"], rr.PROVEN)
        self.assertEqual(r["evidence"], "2026-12-17")
        self.assertEqual(r["window"], {"from": "2026-12-11", "to": "2026-12-17"})
        self.assertEqual(r["nights"], 7)
        self.assertEqual(r["totals"], {"missed": 21, "given_unused": 7, "unknown": 14})
        self.assertEqual(r["accepted"], "2026-12-15")

    def test_no_acceptance_reads_unchecked_never_proven(self):
        for accepted in ("", "soon", "2026-13-01", "2026-12-18", "yes",
                         "20261215", "2026-W50-1", " 2026-12-15", "2026-12-15\n"):
            with self.subTest(accepted=accepted), scratch() as s:
                r = s.week(accepted=accepted)
                self.assertEqual(r["state"], rr.UNCHECKED)
                self.assertIsNone(r["accepted"])
                # the counts still show; they just aren't proven
                self.assertEqual(r["totals"]["missed"], 21)
                self.assertIn(rr.CONFIG_KEY, r["why"])

    def test_the_acceptance_is_read_from_the_config(self):
        with tempfile.TemporaryDirectory() as td:
            prefix = Path(td)
            self.assertIsNone(rr.accepted_on(prefix))
            (prefix / ".agentm-config.json").write_text(json.dumps({rr.CONFIG_KEY: "2026-12-15", "other": 1}))
            self.assertEqual(rr.accepted_on(prefix), "2026-12-15")
            (prefix / ".agentm-config.json").write_text(json.dumps({rr.CONFIG_KEY: True}))
            self.assertIsNone(rr.accepted_on(prefix))
            (prefix / ".agentm-config.json").write_text("{not json")
            self.assertIsNone(rr.accepted_on(prefix))
            (prefix / ".agentm-config.json").write_text(json.dumps({rr.CONFIG_KEY: "2026-12-15"}))
            with scratch() as s:
                for i in range(7):
                    s.record(night(i))
                with mock.patch.dict(os.environ, {"AGENTM_INSTALL_PREFIX": str(prefix)}):
                    r = rr.row(now=NOW, records_dir=s.records, runs_path=s.runs)
        self.assertEqual(r["state"], rr.PROVEN)


class FailedWhenANightHasNoRecord(unittest.TestCase):
    def test_a_night_the_compile_ran_with_no_record_reads_failed_and_names_it(self):
        with scratch() as s:
            s.week()
            (s.records / f"{night(2)}.json").unlink()
            r = s.row()
        self.assertEqual(r["state"], rr.FAILED)
        self.assertEqual(r["unrecorded"], [night(2)])
        self.assertIn(night(2), r["why"])
        self.assertIsNone(r["totals"])

    def test_a_night_the_compile_did_not_run_is_not_missing(self):
        with scratch() as s:
            s.week()
            (s.records / f"{night(2)}.json").unlink()
            s.runs.write_text("".join(json.dumps({"at": compile_at(night(i))}) + "\n"
                                      for i in range(7) if i != 2))
            r = s.row()
        self.assertEqual(r["state"], rr.PROVEN)
        self.assertEqual(r["nights"], 6)

    def test_nights_before_the_sorters_first_record_are_not_missing(self):
        with scratch() as s:
            s.compiled(*(night(i) for i in range(7)))
            for i in range(3):
                s.record(night(i))
            r = s.row()
        self.assertEqual(r["state"], rr.PROVEN)
        self.assertEqual(r["unrecorded"], [])
        self.assertEqual(r["nights"], 3)

    def test_two_compile_runs_on_one_night_need_one_record(self):
        with scratch() as s:
            s.week()
            s.compiled(night(1))
            self.assertEqual(s.row()["state"], rr.PROVEN)

    def test_a_compile_line_that_cannot_be_read_is_skipped(self):
        with scratch() as s:
            s.week()
            with s.runs.open("a") as f:
                f.write("{half a line\n" + json.dumps({"at": "not a time"}) + "\n" + json.dumps(["at"]) + "\n"
                        + json.dumps({"at": "0001-01-01T00:00:00+05:00"}) + "\n"
                        + "[" * 100000 + "]" * 100000 + "\n")
            self.assertEqual(s.row()["state"], rr.PROVEN)

    def test_a_compile_still_writing_its_record_is_not_yet_missing(self):
        with scratch() as s:
            s.week()
            (s.records / f"{night(0)}.json").unlink()
            # tonight's compile ran at 02:10; at 02:40 its record may still be coming
            early = datetime(2026, 12, 17, 2, 40).timestamp()
            self.assertEqual(s.row(now=early)["state"], rr.PROVEN)
            self.assertEqual(s.row()["state"], rr.FAILED)


class ACorruptRecordIsNeverZero(unittest.TestCase):
    BAD = {
        "bad json": "{not json",
        "a list": json.dumps([1, 2]),
        "another night": json.dumps({"night": "2026-01-01", "counts": {"missed": 0, "given_unused": 0, "unknown": 0}}),
        "no counts": json.dumps({"night": "@N"}),
        "a missing count": json.dumps({"night": "@N", "counts": {"missed": 0, "unknown": 0}}),
        "a bool count": json.dumps({"night": "@N", "counts": {"missed": True, "given_unused": 0, "unknown": 0}}),
        "a negative count": json.dumps({"night": "@N", "counts": {"missed": -1, "given_unused": 0, "unknown": 0}}),
        "a text count": json.dumps({"night": "@N", "counts": {"missed": "3", "given_unused": 0, "unknown": 0}}),
        "a fractional count": json.dumps({"night": "@N", "counts": {"missed": 1.5, "given_unused": 0, "unknown": 0}}),
        "an oversized count": '{"night": "@N", "counts": {"missed": %s, "given_unused": 0, "unknown": 0}}' % ("9" * 400),
        "a count past the cap": json.dumps({"night": "@N", "counts": {"missed": rr.MAX_COUNT + 1, "given_unused": 0, "unknown": 0}}),
        "nested past the interpreter's depth": "[" * 100000 + "]" * 100000,
    }

    def test_each_unreadable_record_reads_failed_and_withholds_the_counts(self):
        for why, text in self.BAD.items():
            with self.subTest(why=why), scratch() as s:
                s.week()
                (s.records / f"{night(3)}.json").write_text(text.replace("@N", night(3)))
                r = s.row()
                self.assertEqual(r["state"], rr.FAILED)
                self.assertEqual(r["unreadable"], [night(3)])
                self.assertIsNone(r["totals"])
                got = rr.numbers(r)
                self.assertEqual(got["recall_bad_nights_7d"], 1)
                for k in ("recall_missed_7d", "recall_given_unused_7d", "recall_unknown_7d"):
                    self.assertNotIn(k, got)


class StaleWhenTheRecordsStop(unittest.TestCase):
    def test_a_newest_record_older_than_seven_nights_reads_stale(self):
        with scratch() as s:
            s.record(night(7))
            s.record(night(9))
            r = s.row()
        self.assertEqual(r["state"], rr.STALE)
        self.assertIsNone(r["evidence"])
        self.assertIn(night(7), r["why"])
        self.assertEqual(rr.numbers(r), {"recall_nights_7d": 0, "recall_bad_nights_7d": 0})

    def test_no_record_at_all_reads_stale_even_if_the_compile_ran(self):
        with scratch() as s:
            s.compiled(night(0), night(1))
            r = s.row()
        self.assertEqual(r["state"], rr.STALE)
        self.assertIn("none", r["why"])

    def test_a_missing_records_folder_reads_stale(self):
        with tempfile.TemporaryDirectory() as td:
            r = rr.row(now=NOW, records_dir=Path(td) / "nope", runs_path=Path(td) / "nope.jsonl",
                       accepted="2026-12-15")
        self.assertEqual(r["state"], rr.STALE)

    def test_the_week_moves_with_the_clock(self):
        with scratch() as s:
            s.week()
            later = (datetime(2026, 12, 17, 9, 0) + timedelta(days=8)).timestamp()
            self.assertEqual(s.row(now=later)["state"], rr.STALE)
            three = (datetime(2026, 12, 17, 9, 0) + timedelta(days=3)).timestamp()
            r = s.row(now=three)
        self.assertEqual(r["nights"], 4)
        self.assertEqual(r["totals"]["missed"], 0 + 1 + 2 + 3)


@unittest.skipUnless(hasattr(time, "tzset"), "the zone can only be pinned where time.tzset exists (not Windows)")
class NightsAreLocal(unittest.TestCase):
    """The compile writes its time in UTC and the sorter names the night by the
    local date. Far east of UTC the two dates differ for most of the day, so a
    row that counted by UTC would lose tonight's record from the window."""

    def setUp(self):
        self._tz = os.environ.get("TZ")
        os.environ["TZ"] = "Pacific/Kiritimati"  # UTC+14
        time.tzset()

    def tearDown(self):
        if self._tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = self._tz
        time.tzset()

    def test_a_utc_compile_time_lands_on_its_local_night(self):
        with tempfile.TemporaryDirectory() as td:
            s = Scratch(Path(td))
            now = datetime(2026, 12, 17, 9, 0).timestamp()  # 2026-12-16 19:00 UTC
            for i in range(7):
                n = night(i)
                local = datetime(*date.fromisoformat(n).timetuple()[:3], 2, 10).astimezone()
                at = local.astimezone(timezone.utc).isoformat()  # the day before, in UTC
                with s.runs.open("a") as f:
                    f.write(json.dumps({"at": at}) + "\n")
                (s.records / f"{n}.json").write_text(json.dumps(
                    {"night": n, "counts": {"missed": 1, "given_unused": 0, "unknown": 0}}))
            r = rr.row(now=now, records_dir=s.records, runs_path=s.runs, accepted="2026-12-15")
        self.assertEqual(r["state"], rr.PROVEN)
        self.assertEqual(r["window"], {"from": "2026-12-11", "to": "2026-12-17"})
        self.assertEqual(r["evidence"], "2026-12-17")
        self.assertEqual(r["nights"], 7)


class OnlyItsOwnRecords(unittest.TestCase):
    def test_the_backtest_folder_and_stray_files_are_not_nights(self):
        with scratch() as s:
            s.week()
            (s.records / "backtest").mkdir()
            (s.records / "backtest" / f"{night(0)}.json").write_text("{not json")
            (s.records / f"{night(0)}.tmp").write_text("{not json")
            (s.records / "notes.json").write_text("{not json")
            r = s.row()
        self.assertEqual(r["state"], rr.PROVEN)
        self.assertEqual(r["totals"]["missed"], 21)

    def test_a_record_the_sorter_itself_writes_reads_back(self):
        """The row reads the sorter's own writer's output, so a change to the
        record's shape breaks this test rather than the page."""
        with scratch() as s:
            n = night(0)
            entry = {"card": "c", "stem": "c", "title": "t", "run": compile_at(n)}
            rec = {"night": n, "at": compile_at(n), "since": compile_at(night(1)),
                   "window": {"from": night(6), "to": n},
                   recall_misses.MISSED: [dict(entry, card="a")],
                   recall_misses.UNUSED: [dict(entry, card="b"), dict(entry, card="c")],
                   recall_misses.UNKNOWN: [], "excluded": []}
            rec["counts"] = recall_misses.counts(rec)
            recall_misses.write_record(s.records, rec)
            s.compiled(n)
            r = s.row()
        self.assertEqual(r["state"], rr.PROVEN)
        self.assertEqual(r["totals"], {"missed": 1, "given_unused": 2, "unknown": 0})


class TheNumbers(unittest.TestCase):
    def test_every_number_is_a_listed_name_and_passes_the_pushers_gate(self):
        with scratch() as s:
            got = rr.numbers(s.week())
        self.assertEqual(got, {"recall_nights_7d": 7, "recall_bad_nights_7d": 0, "recall_missed_7d": 21,
                               "recall_given_unused_7d": 7, "recall_unknown_7d": 14})
        for name, value in got.items():
            self.assertIn(name, mp.NAMES)
            self.assertEqual(mp.check(name, value, int(NOW))[0], name)

    def test_the_pusher_reads_the_row_from_the_engine_state(self):
        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / "engine"
            (state / "recall-misses").mkdir(parents=True)
            (state / "lesson-compile").mkdir()
            s = Scratch.__new__(Scratch)
            s.records, s.runs = state / "recall-misses", state / "lesson-compile" / "runs.jsonl"
            s.runs.write_text("")
            for i in range(7):
                s.compiled(night(i))
                s.record(night(i), missed=1)
            with mock.patch.dict(os.environ, {"AGENTM_STATE_DIR": str(state),
                                              "AGENTM_INSTALL_PREFIX": str(Path(td) / "prefix")}):
                got = mp.recall_numbers(NOW)
        self.assertEqual(got["recall_missed_7d"], 7)
        self.assertEqual(got["recall_nights_7d"], 7)


class ThePrintedRow(unittest.TestCase):
    def test_the_line_and_the_json(self):
        with scratch() as s:
            r = s.week(accepted="")
            line = rr.render(r)
            with tempfile.TemporaryDirectory() as td, \
                    mock.patch.dict(os.environ, {"AGENTM_STATE_DIR": td, "AGENTM_INSTALL_PREFIX": td}), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(rr.main(["--json"]), 0)
        self.assertTrue(line.startswith("recall in sessions: UNCHECKED (newest record 2026-12-17)"))
        self.assertIn("21 missed, 7 given but unused, 14 unknown", line)
        self.assertEqual(json.loads(out.getvalue())["state"], rr.STALE)


if __name__ == "__main__":
    unittest.main()
