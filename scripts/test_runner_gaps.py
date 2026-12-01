#!/usr/bin/env python3
"""A night with no run leaves a record that names each job and the date.

On 2026-11-28 a system update shut the machine down at 02:09 and nothing ran
until it was next used at 11:51. No job failed, so nothing was red; the runner
caught up what its lookbacks allowed and said nothing. Two jobs then skipped the
next morning as well, because their one-day lookback had run out by minutes.
These replay that with a faked clock.

Run directly: `cd scripts && python3 -m unittest test_runner_gaps -v`
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import time
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from runner import cli, cycle, gaps, state


def at(text: str) -> float:
    return datetime.strptime(text, "%Y-%m-%d %H:%M").timestamp()


class RunnerGapsTest(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name) / "state"
        self.jobs = Path(td.name) / "jobs"
        self.jobs.mkdir()

    def job(self, name, **fields):
        body = {"schedule": "daily", "lookback": "24h", "command": "true",
                "dry_run": False, **fields}
        (self.jobs / f"{name}.yaml").write_text(
            "\n".join(f"{k}: {json.dumps(v)}" for k, v in body.items()) + "\n",
            encoding="utf-8")

    def cycle(self, when):
        return cycle.run_cycle(self.jobs, now=at(when), state_root=self.root)

    def recorded(self):
        return [(g["date"], g["job"], g["why"]) for g in gaps.read(self.root)["gaps"]]


class ANightWithNoRun(RunnerGapsTest):
    def test_the_night_of_11_28_is_named_job_by_job(self):
        night = {"window": "02:00-06:00"}
        self.job("dreaming", lookback="3d", **night)
        self.job("scorecard", lookback="24h", **night)
        self.job("urgent-lane", lookback="24h", window="06:00-09:00")
        self.job("health-pass")
        self.cycle("2026-11-27 02:35")
        self.cycle("2026-11-27 06:18")
        self.cycle("2026-11-28 01:51")
        self.assertEqual(self.recorded(), [])
        # Off from 02:09 to 11:51; the first cycle after is the one that says so.
        report = self.cycle("2026-11-28 11:56")
        self.assertEqual(self.recorded(), [
            ("2026-11-28", "dreaming", "no-cycle"),
            ("2026-11-28", "scorecard", "no-cycle"),
            ("2026-11-28", "urgent-lane", "no-cycle"),
        ])
        self.assertEqual([g["job"] for g in report.missed],
                         ["dreaming", "scorecard", "urgent-lane"])
        self.assertIn("missed", json.loads(
            state.cycle_summary_path(self.root).read_text()))
        # The next night dreaming runs. The other two are a day and minutes
        # overdue, past their one-day lookback, so the runner skips them again.
        self.cycle("2026-11-29 02:05")
        self.cycle("2026-11-29 06:11")
        self.cycle("2026-11-29 09:27")
        self.assertEqual(self.recorded()[3:], [
            ("2026-11-29", "scorecard", "skipped"),
            ("2026-11-29", "urgent-lane", "skipped"),
        ])
        # A quiet day adds nothing, and nothing is recorded twice.
        for when in ("2026-11-30 02:18", "2026-11-30 06:25", "2026-11-30 12:00"):
            self.cycle(when)
        self.assertEqual(len(self.recorded()), 5)

    def test_every_night_of_a_long_silence_is_named(self):
        self.job("dreaming", lookback="3d", window="02:00-06:00")
        self.cycle("2026-11-20 02:30")
        self.cycle("2026-11-24 08:00")
        self.assertEqual([g[0] for g in self.recorded()],
                         ["2026-11-21", "2026-11-22", "2026-11-23", "2026-11-24"])


class WhatIsNotAGap(RunnerGapsTest):
    def test_a_late_run_inside_its_window(self):
        self.job("dreaming", window="02:00-06:00")
        self.cycle("2026-11-27 02:05")
        self.cycle("2026-11-28 05:55")
        self.cycle("2026-11-28 12:00")
        self.assertEqual(self.recorded(), [])

    def test_a_job_that_is_due_and_still_has_time(self):
        self.job("dreaming", window="02:00-06:00")
        self.cycle("2026-11-27 02:35")
        self.job("dreaming", window="02:00-06:00", command="exit 75")  # not ready yet
        self.cycle("2026-11-28 04:00")
        self.assertEqual(self.recorded(), [])
        # And once the window closes with it still waiting, it is one.
        self.cycle("2026-11-28 06:00")
        self.assertEqual(self.recorded(), [("2026-11-28", "dreaming", "skipped")])

    def test_a_catch_up_inside_a_jobs_own_lookback(self):
        self.job("health-pass")                              # 24h after it fell due
        self.job("weekly-email", schedule="weekly", lookback="2d",
                 window="07:00-13:00")
        self.cycle("2026-11-22 08:00")
        for day in range(23, 29):
            self.cycle(f"2026-11-{day} 08:00")
        self.cycle("2026-11-30 07:30")                       # both a day late
        self.assertEqual(self.recorded(), [])

    def test_a_run_that_failed(self):
        self.job("dreaming", window="02:00-06:00", command="false")
        self.cycle("2026-11-27 02:05")
        self.cycle("2026-11-28 02:05")
        self.cycle("2026-11-28 07:00")
        self.assertEqual(self.recorded(), [])

    def test_a_job_that_is_off_or_rehearsing(self):
        self.job("dreaming", window="02:00-06:00")
        self.job("rehearsal", window="02:00-06:00")
        self.cycle("2026-11-27 02:05")
        self.job("dreaming", window="02:00-06:00", enabled=False)
        self.job("rehearsal", window="02:00-06:00", dry_run=True)
        self.cycle("2026-11-29 07:00")
        # Turned back on, the time it was off is not owed.
        self.job("dreaming", window="02:00-06:00")
        self.cycle("2026-11-29 12:00")
        self.assertEqual(self.recorded(), [])

    def test_the_first_check_on_a_machine_invents_no_history(self):
        self.job("dreaming", window="02:00-06:00")
        state.mark_done("dreaming", now=at("2026-10-01 02:05"), state_root=self.root)
        self.cycle("2026-11-28 12:00")
        self.assertEqual(self.recorded(), [])

    def test_an_hourly_job_off_for_a_night_is_one_gap(self):
        self.job("sweep", schedule="hourly", lookback="3h")
        self.cycle("2026-11-28 01:21")
        self.cycle("2026-11-28 11:56")
        self.assertEqual(self.recorded(), [("2026-11-28", "sweep", "no-cycle")])
        self.cycle("2026-11-28 12:56")
        self.assertEqual(len(self.recorded()), 1)


    def test_the_time_a_job_was_off_even_past_re_enabling(self):
        # Its lookback ends after it is back on; the slot is from before.
        self.job("health-pass")
        self.job("weekly", schedule="weekly", lookback="2d", window="07:00-13:00")
        self.cycle("2026-11-20 12:28")
        self.job("health-pass", enabled=False)
        self.job("weekly", schedule="weekly", lookback="2d", window="07:00-13:00",
                 enabled=False)
        for day in range(21, 30):
            self.cycle(f"2026-11-{day} 11:00")
        self.job("health-pass")
        self.job("weekly", schedule="weekly", lookback="2d", window="07:00-13:00")
        for when in ("2026-11-29 12:00", "2026-11-29 12:30"):
            self.cycle(when)
        self.assertEqual(self.recorded(), [])

    def test_a_weekly_job_is_not_owed_on_the_schedule_it_left(self):
        # Ten days away: 11-14 is missed, and the runner counts from its return.
        weekly = {"schedule": "weekly", "lookback": "2d", "window": "18:00-23:00"}
        self.job("brief", **weekly)
        self.cycle("2026-11-07 18:05")
        for day in range(17, 27):
            self.cycle(f"2026-11-{day} 19:00")
        self.assertEqual(self.recorded(), [("2026-11-14", "brief", "no-cycle")])

    def test_a_weekly_miss_after_a_retry_is_recorded_once(self):
        weekly = {"schedule": "weekly", "lookback": "2d", "window": "18:00-23:00"}
        self.job("brief", **weekly)
        self.cycle("2026-10-24 18:05")
        self.job("brief", command="false", **weekly)
        self.cycle("2026-10-31 18:05")
        self.job("brief", **weekly)
        self.cycle("2026-11-01 18:10")               # the retry, still on Saturdays
        for day in range(2, 7):
            self.cycle(f"2026-11-{day:02d} 18:10")
        for when in ("2026-11-09 19:00", "2026-11-09 19:30",
                     "2026-11-10 19:30", "2026-11-11 19:30"):
            self.cycle(when)
        self.assertEqual(self.recorded(), [("2026-11-07", "brief", "no-cycle")])


class WhatIsStillAGap(RunnerGapsTest):
    def test_a_night_whose_manifest_was_refused(self):
        self.job("dreaming", window="02:00-06:00")
        self.cycle("2026-11-27 02:05")
        (self.jobs / "dreaming.yaml").write_text("schedule: [broken\n", encoding="utf-8")
        for when in ("2026-11-28 02:05", "2026-11-28 06:05"):
            self.cycle(when)
        self.job("dreaming", window="02:00-06:00")
        self.cycle("2026-11-28 12:00")
        self.assertEqual(self.recorded(), [("2026-11-28", "dreaming", "skipped")])

    def test_each_silent_night_of_an_hourly_job(self):
        self.job("sweep", schedule="hourly", lookback="3h")
        self.cycle("2026-11-20 22:00")
        for when in ("2026-11-21 08:00", "2026-11-21 08:30", "2026-11-22 08:00"):
            self.cycle(when)
        self.assertEqual([g[0] for g in self.recorded()], ["2026-11-20", "2026-11-21"])

    @unittest.skipUnless(hasattr(time, "tzset"), "needs a settable time zone")
    def test_the_night_that_loses_an_hour(self):
        # 24 hours after a 05:20 run is 06:20 by the clock that night, past the
        # window, and the runner skips the night. It is still a night with no run.
        before = os.environ.get("TZ")

        def restore():
            os.environ.pop("TZ", None)
            if before is not None:
                os.environ["TZ"] = before
            time.tzset()
        self.addCleanup(restore)
        os.environ["TZ"] = "America/Los_Angeles"
        time.tzset()
        self.job("dreaming", window="02:00-06:00", lookback="3d")
        for when in ("2027-03-13 05:20", "2027-03-14 03:05", "2027-03-14 05:30",
                     "2027-03-14 12:00", "2027-03-15 02:05", "2027-03-15 12:00"):
            self.cycle(when)
        self.assertEqual(self.recorded(), [("2027-03-14", "dreaming", "skipped")])

    def test_a_job_the_watchdog_parked(self):
        self.job("dreaming", window="02:00-06:00")
        self.cycle("2026-11-27 02:05")
        with mock.patch.object(cycle.watchdog_mod, "is_stopped", return_value=True):
            self.cycle("2026-11-28 02:05")
            self.cycle("2026-11-28 06:05")
        self.assertEqual(self.recorded(), [("2026-11-28", "dreaming", "skipped")])

    def test_a_run_the_machine_cut_off(self):
        self.job("dreaming", window="02:00-06:00")
        self.cycle("2026-11-27 02:05")
        self.cycle("2026-11-28 01:51")
        state.mark_start("dreaming", now=at("2026-11-28 02:08"), state_root=self.root)
        self.cycle("2026-11-28 11:56")
        self.assertEqual(self.recorded(), [("2026-11-28", "dreaming", "cut-off")])


class TheRecord(RunnerGapsTest):
    def test_a_crashed_cycle_does_not_record_twice(self):
        self.job("dreaming", window="02:00-06:00", lookback="3d")
        self.cycle("2026-11-27 02:05")
        self.cycle("2026-11-28 12:00")
        record = gaps.read(self.root)
        record["jobs"]["dreaming"]["through"] = at("2026-11-28 01:00")  # write lost
        gaps.record_path(self.root).write_text(json.dumps(record))
        self.cycle("2026-11-28 12:30")
        self.assertEqual(len(self.recorded()), 1)

    def test_a_record_that_cannot_be_read_stops_nothing(self):
        self.job("dreaming", window="02:00-06:00")
        self.root.mkdir(parents=True)
        gaps.record_path(self.root).write_text("{torn")
        report = self.cycle("2026-11-27 02:05")
        self.assertTrue(report.outcomes[0].ran)

    def test_a_check_that_breaks_never_stops_the_cycle(self):
        self.job("dreaming", window="02:00-06:00")
        with mock.patch.object(gaps, "check", side_effect=RuntimeError("boom")):
            report = self.cycle("2026-11-27 02:05")
        self.assertTrue(report.outcomes[0].ran)
        self.assertIn("boom", report.missed_error)

    def test_the_record_is_never_read_as_a_jobs_marker(self):
        self.job("dreaming", window="02:00-06:00")
        self.cycle("2026-11-27 02:05")
        self.assertEqual(cycle._spend_so_far(self.root, at("2026-11-27 03:00")), 0.0)

    def test_the_command_lists_them(self):
        self.job("dreaming", window="02:00-06:00", lookback="3d")
        self.cycle("2026-11-27 02:05")
        self.cycle("2026-11-28 12:00")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["gaps", "--state-root", str(self.root)]), 0)
        self.assertIn("2026-11-28 dreaming (no-cycle)", out.getvalue())


if __name__ == "__main__":
    unittest.main()
