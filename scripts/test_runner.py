#!/usr/bin/env python3
"""Unit tests for scripts/runner/ — the AgentM runner (agentm-runner.md,
Wave-B leader 1/5). Stdlib unittest, no network, no real vault.

Run directly: `cd scripts && python3 -m unittest test_runner -v`
Auto-discovered by `python3 -m unittest discover -p 'test_*.py'` (check-all.sh).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import yaml

import vault_lock
from runner import cycle, manifest, state, watchdog


def _write_job(jobs_dir: Path, name: str, **fields) -> Path:
    jobs_dir.mkdir(parents=True, exist_ok=True)
    body = {
        "schedule": fields.pop("schedule", "daily"),
        "lookback": fields.pop("lookback", "6h"),
        "command": fields.pop("command", "true"),
    }
    body.update(fields)
    lines = [f"{k}: {json.dumps(v)}" for k, v in body.items()]
    p = jobs_dir / f"{name}.yaml"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


class DurationParsingTests(unittest.TestCase):
    def test_named_schedules(self):
        self.assertEqual(manifest.schedule_interval_seconds("hourly"), 3600)
        self.assertEqual(manifest.schedule_interval_seconds("daily"), 86400)
        self.assertEqual(manifest.schedule_interval_seconds("weekly"), 604800)

    def test_raw_duration(self):
        self.assertEqual(manifest.parse_duration("24h"), 86400)
        self.assertEqual(manifest.parse_duration("7d"), 604800)
        self.assertEqual(manifest.parse_duration("30m"), 1800)

    def test_malformed_duration_raises(self):
        with self.assertRaises(manifest.ManifestError):
            manifest.parse_duration("not-a-duration")


class ManifestLoadTests(unittest.TestCase):
    def test_missing_jobs_dir_is_empty_not_an_error(self):
        with TemporaryDirectory() as td:
            jobs = manifest.load_manifests(Path(td) / "nonexistent")
            self.assertEqual(jobs, [])

    def test_loads_valid_manifest(self):
        with TemporaryDirectory() as td:
            jobs_dir = Path(td) / "jobs"
            _write_job(jobs_dir, "dreaming", schedule="daily", lookback="24h",
                       command="echo hi", tier="T3", dry_run=False)
            jobs = manifest.load_manifests(jobs_dir)
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0].name, "dreaming")
            self.assertEqual(jobs[0].interval_seconds, 86400)
            self.assertEqual(jobs[0].lookback_seconds, 86400)
            self.assertFalse(jobs[0].dry_run)

    def test_missing_required_field_raises(self):
        with TemporaryDirectory() as td:
            jobs_dir = Path(td) / "jobs"
            jobs_dir.mkdir(parents=True)
            (jobs_dir / "broken.yaml").write_text("schedule: daily\n", encoding="utf-8")
            with self.assertRaises(manifest.ManifestError):
                manifest.load_manifests(jobs_dir)

    def test_t1_tier_is_rejected(self):
        with TemporaryDirectory() as td:
            jobs_dir = Path(td) / "jobs"
            _write_job(jobs_dir, "personal-write-job", tier="T1")
            with self.assertRaises(manifest.ManifestError):
                manifest.load_manifests(jobs_dir)

    def test_default_dry_run_is_true(self):
        with TemporaryDirectory() as td:
            jobs_dir = Path(td) / "jobs"
            _write_job(jobs_dir, "fresh-job")
            jobs = manifest.load_manifests(jobs_dir)
            self.assertTrue(jobs[0].dry_run)


class DueDecisionTests(unittest.TestCase):
    def _job(self, **overrides) -> manifest.JobManifest:
        fields = dict(name="j", schedule="daily", lookback="6h", command="true", tier="T3", dry_run=False)
        fields.update(overrides)
        return manifest.JobManifest(**fields)

    def test_never_run_is_due(self):
        with TemporaryDirectory() as td:
            due, reason = cycle.is_due(self._job(), now=1000.0, state_root=Path(td))
            self.assertTrue(due)
            self.assertEqual(reason, "never-run")

    def test_not_yet_due(self):
        with TemporaryDirectory() as td:
            state.mark_done("j", now=1000.0, state_root=Path(td))
            due, reason = cycle.is_due(self._job(), now=1000.0 + 100, state_root=Path(td))
            self.assertFalse(due)
            self.assertEqual(reason, "not-due")

    def test_due_after_interval(self):
        with TemporaryDirectory() as td:
            state.mark_done("j", now=1000.0, state_root=Path(td))
            due, reason = cycle.is_due(self._job(), now=1000.0 + 86400 + 1, state_root=Path(td))
            self.assertTrue(due)
            self.assertEqual(reason, "due")

    def test_catch_up_within_lookback_after_sleep(self):
        # A device off over a long weekend: daily job overdue by 2 days,
        # well within a 6h... use a generous lookback to model "still catches up".
        with TemporaryDirectory() as td:
            job = self._job(lookback="3d")
            state.mark_done("j", now=1000.0, state_root=Path(td))
            now = 1000.0 + 86400 + (2 * 86400)  # 2 days late
            due, reason = cycle.is_due(job, now=now, state_root=Path(td))
            self.assertTrue(due)
            self.assertEqual(reason, "due")

    def test_missed_beyond_lookback_reanchors_without_running(self):
        with TemporaryDirectory() as td:
            job = self._job(lookback="1h")
            state.mark_done("j", now=1000.0, state_root=Path(td))
            now = 1000.0 + 86400 + (10 * 86400)  # way past lookback
            due, reason = cycle.is_due(job, now=now, state_root=Path(td))
            self.assertFalse(due)
            self.assertEqual(reason, "missed-beyond-lookback")
            # Re-anchored: immediately after, it should read as "not-due" again
            # rather than perpetually "missed" on every subsequent check.
            due2, reason2 = cycle.is_due(job, now=now + 1, state_root=Path(td))
            self.assertFalse(due2)
            self.assertEqual(reason2, "not-due")

    def test_missed_beyond_lookback_marker_stays_distinguishable_from_a_real_run(self):
        # 2026-07-17 honesty-surface finding: pre-fix, mark_done's marker for
        # a re-anchor was byte-identical to a real success -- a job that
        # never actually ran read exactly like one that did.
        with TemporaryDirectory() as td:
            root = Path(td)
            job = self._job(lookback="1h")
            state.mark_done("j", now=1000.0, state_root=root)
            now = 1000.0 + 86400 + (10 * 86400)
            cycle.is_due(job, now=now, state_root=root)
            marker = state.read_marker("j", state_root=root)
            self.assertTrue(state.was_last_advance_a_miss(marker))
            # last_run (the due-clock) advanced to `now` -- scheduling still works.
            self.assertEqual(state.last_run_epoch(marker), now)
            # last_real_run stays pinned to the prior GENUINE run, not `now`.
            self.assertEqual(state.last_real_run_epoch(marker), 1000.0)

    def test_a_real_run_after_a_miss_clears_the_flag_and_advances_last_real_run(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            state.mark_done("j", now=1000.0, state_root=root)
            state.mark_missed("j", now=2000.0, state_root=root)
            state.mark_done("j", now=3000.0, cost_usd=0.01, state_root=root)
            marker = state.read_marker("j", state_root=root)
            self.assertFalse(state.was_last_advance_a_miss(marker))
            self.assertEqual(state.last_real_run_epoch(marker), 3000.0)
            self.assertEqual(state.last_run_epoch(marker), 3000.0)

    def test_a_miss_against_a_legacy_pre_field_marker_falls_back_to_last_run(self):
        # /review finding (2026-07-17): every marker on disk at the instant
        # this field ships was written by the OLD mark_done -- status/
        # last_run/last_cost_usd only, no last_real_run key at all. The
        # first mark_missed() against one of those (cycle.is_due's re-anchor
        # firing on exactly the kind of long-overdue job this feature exists
        # to catch) must not read that absent key as "genuinely never run" --
        # it must fall back to the legacy marker's own last_run.
        with TemporaryDirectory() as td:
            root = Path(td)
            legacy = root / "j.json"
            legacy.write_text(json.dumps({"status": "done", "last_run": 1000.0, "last_cost_usd": 0.02}),
                               encoding="utf-8")
            state.mark_missed("j", now=2_000_000.0, state_root=root)
            marker = state.read_marker("j", state_root=root)
            self.assertEqual(state.last_real_run_epoch(marker), 1000.0)
            self.assertTrue(state.was_last_advance_a_miss(marker))

    def test_repeated_misses_do_not_re_clobber_the_legacy_fallback_with_none(self):
        # A SECOND mark_missed (no real run in between) must not read the
        # first mark_missed's own last_real_run (already correctly 1000.0
        # via the legacy fallback above) and somehow lose it.
        with TemporaryDirectory() as td:
            root = Path(td)
            legacy = root / "j.json"
            legacy.write_text(json.dumps({"status": "done", "last_run": 1000.0, "last_cost_usd": 0.02}),
                               encoding="utf-8")
            state.mark_missed("j", now=2_000_000.0, state_root=root)
            state.mark_missed("j", now=3_000_000.0, state_root=root)
            marker = state.read_marker("j", state_root=root)
            self.assertEqual(state.last_real_run_epoch(marker), 1000.0)

    def test_a_job_that_has_never_really_run_reports_no_last_real_run(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            state.mark_missed("j", now=1000.0, state_root=root)
            marker = state.read_marker("j", state_root=root)
            self.assertTrue(state.was_last_advance_a_miss(marker))
            self.assertIsNone(state.last_real_run_epoch(marker))
            # Due-clock still advanced, so scheduling is unaffected.
            self.assertEqual(state.last_run_epoch(marker), 1000.0)

    def test_orphaned_start_is_retried(self):
        with TemporaryDirectory() as td:
            state.mark_start("j", now=1000.0, state_root=Path(td))
            due, reason = cycle.is_due(self._job(), now=1000.5, state_root=Path(td))
            self.assertTrue(due)
            self.assertEqual(reason, "orphaned-start")


class CycleIdempotencyTests(unittest.TestCase):
    def test_repeat_cycle_on_same_instant_is_a_no_op_second_time(self):
        with TemporaryDirectory() as td:
            jobs_dir = Path(td) / "jobs"
            state_root = Path(td) / "state"
            report_path = Path(td) / "digest.jsonl"
            _write_job(jobs_dir, "j", schedule="daily", lookback="6h",
                       command="true", tier="T3", dry_run=False)

            r1 = cycle.run_cycle(jobs_dir, now=1000.0, state_root=state_root, report_path=report_path)
            self.assertEqual(len(r1.outcomes), 1)
            self.assertTrue(r1.outcomes[0].ran)

            # Re-run the identical cycle an instant later: nothing is due yet.
            r2 = cycle.run_cycle(jobs_dir, now=1000.5, state_root=state_root, report_path=report_path)
            self.assertEqual(len(r2.outcomes), 1)
            self.assertFalse(r2.outcomes[0].ran)
            self.assertEqual(r2.outcomes[0].skipped_reason, "not-due")

    def test_a_disabled_job_is_skipped_by_name_and_never_runs(self):
        """Registered and off. Reported rather than dropped at load time: a
        job nobody can see in the cycle report is a job nobody remembers to
        turn on. The command below would create a file if it ran."""
        with TemporaryDirectory() as td:
            jobs_dir = Path(td) / "jobs"
            state_root = Path(td) / "state"
            marker = Path(td) / "it-ran"
            _write_job(jobs_dir, "off", schedule="daily", lookback="6h",
                       command=f"touch {marker}", tier="T3", dry_run=False,
                       enabled=False)

            report = cycle.run_cycle(jobs_dir, now=1000.0, state_root=state_root)
            self.assertEqual(len(report.outcomes), 1)
            self.assertEqual(report.outcomes[0].name, "off")
            self.assertFalse(report.outcomes[0].ran)
            self.assertEqual(report.outcomes[0].skipped_reason, "disabled")
            self.assertFalse(marker.exists(), "a disabled job ran its command")

    @unittest.skipUnless(os.name == "posix",
                          "reproduces a bash ctype mis-tokenization; "
                          "job.command runs under cmd.exe on Windows, not bash")
    def test_survives_child_locale_coercion(self):
        # A launchd-invoked process (no LANG/LC_ALL in its plist) gets
        # LC_CTYPE=C.UTF-8 written into os.environ by CPython's PEP 538
        # startup coercion. macOS system bash mis-tokenizes a `$var`
        # immediately followed by multibyte punctuation under that locale,
        # corrupting stderr bytes enough that decoding raises inside
        # subprocess.communicate() -- reproduced live 2026-07-15 via
        # run-fast-tier.sh:31's exact `$label…` pattern. Uncaught, that
        # exception used to fall into cycle.py's bare `except Exception`
        # and surface as an undiagnosable exit_code=-1.
        #
        # The command below is the REAL failure shape, not a simplified
        # stand-in: a `local` variable inside a function, under `set -u`,
        # immediately followed by multibyte punctuation -- exactly
        # run-fast-tier.sh's own `run_suite() { local label="$1"; ...;
        # echo "...$label…"; }`. A top-level (non-local, no `set -u`)
        # variable does NOT reproduce this -- it silently mis-renders
        # instead of raising "unbound variable", which is why the original
        # version of this test (a bare `label="x"; echo "$label…"`) passed
        # even against the broken `en_US.UTF-8` fix that shipped in #316
        # and didn't actually resolve the real job's failure. Re-verified
        # 2026-07-16: only `LC_ALL=C` (byte-oriented, no multibyte ctype
        # classification) avoids the mis-tokenization for this shape --
        # en_US.UTF-8 reproduces the same "unbound variable" failure C.UTF-8
        # does, just via a different corrupted byte.
        from unittest import mock
        with TemporaryDirectory() as td:
            jobs_dir = Path(td) / "jobs"
            state_root = Path(td) / "state"
            report_path = Path(td) / "digest.jsonl"
            command = (
                'set -u; '
                'f() { local label="$1"; shift; echo "run: $label…" >&2; }; '
                'f x; echo ok'
            )
            _write_job(jobs_dir, "j", schedule="daily", lookback="6h",
                       command=command, tier="T3", dry_run=False)

            poisoned = {k: v for k, v in os.environ.items()
                        if k not in ("LANG", "LC_ALL", "LC_CTYPE")}
            poisoned["LC_CTYPE"] = "C.UTF-8"
            with mock.patch.dict("os.environ", poisoned, clear=True):
                report = cycle.run_cycle(jobs_dir, now=1000.0, state_root=state_root,
                                          report_path=report_path)
            self.assertEqual(report.outcomes[0].exit_code, 0)

    def test_dry_run_job_writes_nothing_but_reports(self):
        with TemporaryDirectory() as td:
            jobs_dir = Path(td) / "jobs"
            state_root = Path(td) / "state"
            report_path = Path(td) / "digest.jsonl"
            _write_job(jobs_dir, "fresh", schedule="daily", lookback="6h", command="true")  # dry_run defaults True

            report = cycle.run_cycle(jobs_dir, now=1000.0, state_root=state_root, report_path=report_path)
            self.assertEqual(len(report.outcomes), 1)
            self.assertTrue(report.outcomes[0].dry_run)
            self.assertFalse(report.outcomes[0].ran)
            # No per-job marker written on a dry-run — it stays "never-run".
            marker = state.read_marker("fresh", state_root=state_root)
            self.assertEqual(marker, {})
            # But the report surface got the rendered command.
            lines = report_path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 1)
            record = json.loads(lines[0])
            self.assertTrue(record["dry_run"])
            self.assertEqual(record["rendered_command"], "true")

    def test_budget_ceiling_stops_further_real_runs(self):
        with TemporaryDirectory() as td:
            jobs_dir = Path(td) / "jobs"
            state_root = Path(td) / "state"
            harness_dir = Path(td) / "harness"
            harness_dir.mkdir()
            (harness_dir / "budget.yaml").write_text("daily_usd_ceiling: 0.0\n", encoding="utf-8")
            # A spending job says so with a `budget:` (plan 04, task 2): the
            # fleet ceiling gates the jobs that spend.
            _write_job(jobs_dir, "expensive", schedule="daily", lookback="6h",
                       command="true", tier="T3", dry_run=False, budget={"tokens": 1000})

            report = cycle.run_cycle(jobs_dir, now=1000.0, state_root=state_root, harness_dir=harness_dir)
            self.assertTrue(report.budget_ceiling_hit)
            self.assertFalse(report.outcomes[0].ran)
            self.assertEqual(report.outcomes[0].skipped_reason, "budget-ceiling")

    def test_budget_gate_fails_closed_with_no_config(self):
        # ROADMAP-TAIL-ADJUDICATIONS.md B3 / AA4 2026-07-08 fix: a stranger's
        # clone ships no .harness/budget.yaml at all -- the fleet ceiling
        # must still default to a safe cap and gate a fleet that has already
        # reported large spend, not skip the check entirely (the fail-open
        # bug this test guards against regressing).
        with TemporaryDirectory() as td:
            jobs_dir = Path(td) / "jobs"
            state_root = Path(td) / "state"
            harness_dir = Path(td) / "harness"
            harness_dir.mkdir()  # exists, but no budget.yaml inside it
            _write_job(jobs_dir, "expensive", schedule="daily", lookback="6h",
                       command="true", tier="T3", dry_run=False, budget={"tokens": 1000})
            # Seed prior spend directly (no real subprocess needed) well
            # above any sane default ceiling — today's, from another spending
            # job, since the ceiling reads the last 20 hours of spend.
            state.mark_done("other-spender", now=90000.0 - 3600, cost_usd=100.0,
                            state_root=state_root)

            # "expensive" has never run, so it is squarely "due".
            report = cycle.run_cycle(jobs_dir, now=90000.0, state_root=state_root, harness_dir=harness_dir)
            self.assertTrue(report.budget_ceiling_hit)
            self.assertFalse(report.outcomes[0].ran)
            self.assertEqual(report.outcomes[0].skipped_reason, "budget-ceiling")

    def test_the_spend_line_reads_the_cost_a_job_reports(self):
        """agentm-vault plan 04, task 2: the batch prints `total_cost_usd` on
        its last line, and the runner's spend line reads that field."""
        with TemporaryDirectory() as td:
            jobs_dir, sr = Path(td) / "jobs", Path(td) / "state"
            # A script rather than shell `echo`s: cmd.exe keeps single quotes
            # and would print a line that is not JSON.
            batch = Path(td) / "batch.py"
            batch.write_text('print("call 1 - note - opus/strong")\n'
                             'print(\'{"total_cost_usd": 0.4217, "tokens": 51200}\')\n',
                             encoding="utf-8")
            _write_job(jobs_dir, "enrich-nightly", dry_run=False, budget={"tokens": 1000000},
                       command=f'"{sys.executable}" "{batch}"')
            report = cycle.run_cycle(jobs_dir, now=1000.0, state_root=sr)
            self.assertTrue(report.outcomes[0].ran)
            self.assertAlmostEqual(report.outcomes[0].cost_usd, 0.4217)
            summary = json.loads(state.cycle_summary_path(sr).read_text())
            self.assertAlmostEqual(summary["outcomes"][0]["cost_usd"], 0.4217)
            self.assertAlmostEqual(state.last_cost_usd(state.read_marker("enrich-nightly", state_root=sr)), 0.4217)

    def test_a_job_that_spends_nothing_is_never_held_by_the_fleet_ceiling(self):
        """The hourly sweep and the shepherds declare no budget; holding them
        back because the batch spent would save nothing."""
        with TemporaryDirectory() as td:
            jobs_dir, sr, hd = Path(td) / "jobs", Path(td) / "state", Path(td) / "harness"
            hd.mkdir()
            (hd / "budget.yaml").write_text("daily_usd_ceiling: 0.0\n", encoding="utf-8")
            _write_job(jobs_dir, "capture-ingest-sweep", schedule="hourly", dry_run=False)
            _write_job(jobs_dir, "enrich-nightly", dry_run=False, budget={"tokens": 1000})
            report = cycle.run_cycle(jobs_dir, now=1000.0, state_root=sr, harness_dir=hd)
            by = {o.name: o for o in report.outcomes}
            self.assertTrue(by["capture-ingest-sweep"].ran)
            self.assertEqual(by["enrich-nightly"].skipped_reason, "budget-ceiling")

    def test_spend_older_than_a_day_does_not_hold_the_ceiling(self):
        """A cost summed forever is a deadlock: the job that spent could never
        run again to replace its own number."""
        with TemporaryDirectory() as td:
            jobs_dir, sr, hd = Path(td) / "jobs", Path(td) / "state", Path(td) / "harness"
            hd.mkdir()
            (hd / "budget.yaml").write_text("daily_usd_ceiling: 5.0\n", encoding="utf-8")
            _write_job(jobs_dir, "enrich-nightly", dry_run=False, lookback="3d",
                       budget={"tokens": 1000})
            state.mark_done("enrich-nightly", now=1000.0, cost_usd=9.0, state_root=sr)
            # Two days on: yesterday's $9 night has aged out of the daily ceiling.
            report = cycle.run_cycle(jobs_dir, now=1000.0 + 2 * 86400, state_root=sr, harness_dir=hd)
            self.assertTrue(report.outcomes[0].ran, report.outcomes[0].skipped_reason)
            # Within the day it still holds.
            state.mark_done("enrich-nightly", now=1000.0 + 2 * 86400, cost_usd=9.0, state_root=sr)
            self.assertAlmostEqual(cycle._spend_so_far(sr, 1000.0 + 2 * 86400 + 3600), 9.0)

    def test_last_nights_batch_does_not_hold_tonights(self):
        """2026-09-13: the batch that started at 02:23 the night before still
        counted at 02:22, 40 seconds short of 24 hours, so the night's first
        cycle held it and the next one ran it. Held that way, every night starts
        later than the last until one falls past 06:00. The window is 20 hours,
        the day less the four-hour night, so a nightly job's own cost has aged
        out by its next opening."""
        with TemporaryDirectory() as td:
            jobs_dir, sr, hd = Path(td) / "jobs", Path(td) / "state", Path(td) / "harness"
            hd.mkdir()  # no budget.yaml: the $5 default
            _write_job(jobs_dir, "enrich-nightly", lookback="36h", window="02:00-06:00",
                       dry_run=False, budget={"tokens": 2000000})
            last_night = datetime(2026, 9, 12, 2, 23, 25).timestamp()
            tonight = datetime(2026, 9, 13, 2, 22, 45).timestamp()
            state.mark_done("enrich-nightly", now=last_night, cost_usd=21.99, state_root=sr)
            report = cycle.run_cycle(jobs_dir, now=tonight, state_root=sr, harness_dir=hd)
            self.assertTrue(report.outcomes[0].ran, report.outcomes[0].skipped_reason)
            # A second paid run inside the same night is still held.
            state.mark_done("enrich-nightly", now=tonight, cost_usd=22.13, state_root=sr)
            self.assertAlmostEqual(cycle._spend_so_far(sr, tonight + 1800), 22.13)
            self.assertAlmostEqual(cycle._spend_so_far(sr, tonight + 20 * 3600 + 1), 0.0)

    def test_a_second_paid_run_ten_hours_later_is_still_held(self):
        """The other side of the 20-hour window: last night's cost ages out, the
        same day's does not. The batch's own limits start again on every run,
        so nothing but the budget pre-flight stops a second paid run in a day
        (operator ruling, 2026-09-13). A spending job due again ten hours after
        it ran, as a mistyped schedule would make it, is held.

        Held by the repeat gate rather than by the fleet ceiling since the
        weekly crystallize phase registered as the second spending job
        (agentm-vault plan 11, task 7). It used to be the ceiling, and only
        because $5 was below one night of enrichment: the batch's own ~$22 put
        the fleet over and the fleet gate caught everything. The ceiling had to
        rise to cover two paid jobs, so the repeated-run guard the ruling
        actually named became a rule of its own. Same job held at the same
        moment; the report now says which of the two gates did it."""
        with TemporaryDirectory() as td:
            jobs_dir, sr, hd = Path(td) / "jobs", Path(td) / "state", Path(td) / "harness"
            hd.mkdir()  # no budget.yaml: the shipped default
            _write_job(jobs_dir, "enrich-nightly", schedule="10h", lookback="1h",
                       dry_run=False, budget={"tokens": 2000000})
            first = datetime(2026, 9, 13, 2, 22, 45).timestamp()
            state.mark_done("enrich-nightly", now=first, cost_usd=22.13, state_root=sr)
            report = cycle.run_cycle(jobs_dir, now=first + 10 * 3600, state_root=sr, harness_dir=hd)
            self.assertTrue(report.budget_ceiling_hit)
            self.assertFalse(report.outcomes[0].ran)
            self.assertEqual(report.outcomes[0].skipped_reason, "budget-repeat")

    def test_neither_paid_job_holds_the_other(self):
        """The night runs two jobs that spend: the nightly enrichment batch and
        the weekly crystallize phase. Neither may hold the other.

        The fixture is the real arithmetic. The batch reports ~$22 a night, and
        at the old $5 default that put the fleet over the ceiling before the
        second job was even considered — so whichever paid job carried the
        higher `order` was refused that night, and refused again on every cycle
        for the next twenty hours. A weekly phase behind a nightly batch would
        never have run at all, and the only trace would be one `budget-ceiling`
        line on a night it was not due anyway.

        So: the batch runs and reports its night, and the phase behind it still
        runs. Then the reverse, with the phase first, because a rule that only
        works in one declared order is an accident of `order` and not a rule."""
        for first_name, first_cost, second_name in (
                ("enrich-nightly", 22.13, "crystallize-weekly"),
                ("crystallize-weekly", 1.40, "enrich-nightly")):
            with self.subTest(ran_first=first_name), TemporaryDirectory() as td:
                jobs_dir, sr, hd = Path(td) / "jobs", Path(td) / "state", Path(td) / "harness"
                hd.mkdir()  # no budget.yaml: the shipped default
                _write_job(jobs_dir, first_name, lookback="36h", dry_run=False,
                           budget={"tokens": 2000000})
                _write_job(jobs_dir, second_name, lookback="36h", dry_run=False,
                           budget={"tokens": 200000})
                night = datetime(2026, 9, 20, 2, 30, 0).timestamp()
                state.mark_done(first_name, now=night, cost_usd=first_cost, state_root=sr)

                report = cycle.run_cycle(jobs_dir, now=night + 60, state_root=sr,
                                         harness_dir=hd)
                by = {o.name: o for o in report.outcomes}
                self.assertTrue(
                    by[second_name].ran,
                    f"{second_name} was held after {first_name} spent "
                    f"${first_cost}: {by[second_name].skipped_reason}")
                # And the one that did spend does not run again tonight. On a
                # daily schedule the due check holds it before the budget gate
                # is reached, which is the cheaper of the two and the reason
                # the repeat gate has its own test above.
                self.assertFalse(by[first_name].ran)

    def test_a_fleet_genuinely_over_its_ceiling_still_stops_everything(self):
        """The ceiling rose; it did not soften. A fleet whose window already
        holds more than the ceiling holds every spending job, including one that
        has not itself spent a cent — which is the whole of what a stop-loss is
        for, and the property the per-job repeat gate must not have taken away."""
        with TemporaryDirectory() as td:
            jobs_dir, sr, hd = Path(td) / "jobs", Path(td) / "state", Path(td) / "harness"
            hd.mkdir()
            (hd / "budget.yaml").write_text("daily_usd_ceiling: 30.0\n", encoding="utf-8")
            _write_job(jobs_dir, "runaway", lookback="36h", dry_run=False,
                       budget={"tokens": 2000000})
            _write_job(jobs_dir, "crystallize-weekly", lookback="36h", dry_run=False,
                       budget={"tokens": 200000})
            night = datetime(2026, 9, 20, 2, 30, 0).timestamp()
            state.mark_done("runaway", now=night, cost_usd=44.00, state_root=sr)

            report = cycle.run_cycle(jobs_dir, now=night + 60, state_root=sr, harness_dir=hd)
            by = {o.name: o for o in report.outcomes}
            self.assertTrue(report.budget_ceiling_hit)
            self.assertEqual(by["crystallize-weekly"].skipped_reason, "budget-ceiling")
            self.assertFalse(by["crystallize-weekly"].ran)

    def test_t2_report_survives_concurrent_style_append(self):
        # T2 reports route through vault_lock.atomic_write; two sequential
        # cycles should both land, proving the write path doesn't clobber.
        with TemporaryDirectory() as td:
            jobs_dir = Path(td) / "jobs"
            state_root = Path(td) / "state"
            report_path = Path(td) / "digest.jsonl"
            _write_job(jobs_dir, "curated-job", schedule="hourly", lookback="1h",
                       command="true", tier="T2", dry_run=False)

            cycle.run_cycle(jobs_dir, now=1000.0, state_root=state_root, report_path=report_path)
            cycle.run_cycle(jobs_dir, now=1000.0 + 3600 + 1, state_root=state_root, report_path=report_path)

            lines = report_path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 2)


class HealthPassJobManifestTests(unittest.TestCase):
    """Locks the schema shape of `.harness/jobs/health-pass.yaml`
    (templates/jobs/health-pass.yaml, registered V8 proving Lane S,
    2026-07-13). The manifest itself is gitignored (`.harness/` is
    machine-local, per repo convention) so it can't be asserted against
    directly in a portable test — this fixture mirrors its exact content so a
    regression in `manifest.py`'s parsing of this job shape still fails loud."""

    _HEALTH_PASS_FIELDS = dict(
        schedule="daily",
        lookback="24h",
        command="bash health/run-fast-tier.sh | python3 health/health_score.py --history --html",
        tier="T2",
        dry_run=True,
    )

    def test_health_pass_manifest_shape_loads(self):
        with TemporaryDirectory() as td:
            jobs_dir = Path(td) / "jobs"
            _write_job(jobs_dir, "health-pass", **self._HEALTH_PASS_FIELDS)
            jobs = manifest.load_manifests(jobs_dir)
            self.assertEqual(len(jobs), 1)
            job = jobs[0]
            self.assertEqual(job.name, "health-pass")
            self.assertEqual(job.interval_seconds, 86400)  # daily
            self.assertEqual(job.lookback_seconds, 86400)  # 24h — catches one missed daily run
            self.assertEqual(job.tier, "T2")  # curated: appends the vault-resolved health-history ledger
            self.assertTrue(job.dry_run)  # ships dry-run; the operator promotes it
            self.assertEqual(
                job.command,
                "bash health/run-fast-tier.sh | python3 health/health_score.py --history --html",
            )


@unittest.skipUnless(os.name == "posix",
                      "agentm-runner.sh is a bash/launchd artifact with no Windows "
                      "counterpart (no agentm-runner.ps1, no cron/launchd equivalent "
                      "wired yet) -- mirrors this file's own "
                      "CycleIdempotencyTests.test_survives_child_locale_coercion "
                      "posix-only precedent, for the same underlying reason: bash "
                      "isn't the shell CI's Windows runner executes job commands under.")
class RunnerEntrypointTests(unittest.TestCase):
    """End-to-end regression coverage for scripts/agentm-runner.sh itself --
    the actual launchd entry point, not just the cycle.py/manifest.py
    internals the rest of this file exercises against. Reproduces the exact
    invocation com.agentm.runner.plist uses (`bash agentm-runner.sh run`,
    PATH-only environment, cwd not the repo root -- launchd sets none)
    against an isolated fixture repo, so the two bugs this class guards
    against fail here the same way they silently failed for real (12 days,
    2026-07-05 through 2026-07-17: every launchd-triggered cycle completed
    exit-0 with zero jobs discovered)."""

    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.repo_root = Path(self.tmp.name) / "repo"
        self.scripts_dir = self.repo_root / "scripts"
        real_scripts_dir = Path(__file__).resolve().parent
        # Only what agentm-runner.sh + runner.cli actually need -- not the
        # whole scripts/ tree, which would drag in unrelated sibling-import
        # surface this test has no business depending on.
        shutil.copytree(real_scripts_dir / "runner", self.scripts_dir / "runner")
        shutil.copy2(real_scripts_dir / "agentm-runner.sh", self.scripts_dir / "agentm-runner.sh")
        shutil.copy2(real_scripts_dir / "vault_lock.py", self.scripts_dir / "vault_lock.py")
        shutil.copy2(real_scripts_dir / "vault_project.py", self.scripts_dir / "vault_project.py")
        shutil.copy2(real_scripts_dir / "harness_memory.py", self.scripts_dir / "harness_memory.py")
        (self.scripts_dir / "_vault_probe.py").write_text(
            "import os, sys\n"
            "ok = os.environ.get('MEMORY_ROOT') == sys.argv[1]\n"
            "ok = ok and os.environ.get('MEMORY_VAULT_PATH') == sys.argv[1]\n"
            "sys.exit(0 if ok else 1)\n",
            encoding="utf-8",
        )
        self.fake_home = Path(self.tmp.name) / "home"
        self.fake_home.mkdir()
        # The runner home under the faked HOME: jobs are read nowhere else (task 211).
        self.jobs_dir = self.fake_home / ".agentm" / "runner" / "jobs"
        self.jobs_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _run(self, *, env_extra: "dict | None" = None) -> dict:
        # Put this same interpreter's directory first on PATH so the
        # subprocess's `python3` resolves to whichever one is actually
        # running this test suite -- the ambient shell's own PATH may
        # resolve `python3` to a different interpreter (e.g. the macOS
        # system stub). HOME is faked so the subprocess's runner state
        # writes (~/.agentm/runner/state/*) never touch the real machine's
        # state -- but PyYAML here is resolved via *user* site-packages
        # (rooted at the real $HOME), so faking HOME would otherwise also
        # hide it; PYTHONPATH pointed straight at yaml's own actual
        # site-packages dir keeps it importable regardless.
        path = f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}"
        env = {
            "PATH": path,
            "HOME": str(self.fake_home),
            "PYTHONPATH": str(Path(yaml.__file__).resolve().parent.parent),
        }
        if env_extra:
            env.update(env_extra)
        proc = subprocess.run(
            ["bash", str(self.scripts_dir / "agentm-runner.sh"), "run"],
            cwd=str(self.tmp.name),  # deliberately not the repo root -- launchd sets no cwd
            env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_discovers_jobs_in_the_runner_home_whatever_the_cwd(self) -> None:
        # Pre-fix: --jobs-dir defaulted to ".harness/jobs", resolved against
        # cwd=scripts/ (the cd agentm-runner.sh does for its own sibling
        # import) -- a directory that never exists, so load_manifests()
        # silently returned [] every single cycle. Since task 211 the jobs
        # live only in the runner home.
        _write_job(self.jobs_dir, "probe", schedule="daily", lookback="6h",
                   command="true", tier="T3", dry_run=False)
        summary = self._run()
        self.assertEqual(len(summary["outcomes"]), 1, summary)
        self.assertEqual(summary["outcomes"][0]["job"], "probe")
        self.assertTrue(summary["outcomes"][0]["ran"], summary)
        self.assertEqual(summary["outcomes"][0]["exit_code"], 0, summary)

    def test_exports_memory_vault_path_when_launcher_does_not_set_it(self) -> None:
        # Pre-fix: a launchd LaunchAgent's plist sets no MEMORY_VAULT_PATH (its
        # EnvironmentVariables block on the real machine sets only PATH), so a
        # job command referencing "$MEMORY_VAULT_PATH" (e.g. inbox_digest.py
        # --vault-path) silently expanded to "" -- which Path("") resolves to
        # cwd, not "no vault".
        vault = Path(self.tmp.name) / "vault"
        vault.mkdir()
        prefix = Path(self.tmp.name) / "install-prefix"
        prefix.mkdir()
        (prefix / ".agentm-config.json").write_text(
            json.dumps({"plugins.obsidian-vault.vault_path": str(vault)}), encoding="utf-8",
        )
        _write_job(
            self.jobs_dir, "vault-probe", schedule="daily", lookback="6h", tier="T3", dry_run=False,
            command=f"{sys.executable} {self.scripts_dir / '_vault_probe.py'} {vault}",
        )
        summary = self._run(env_extra={"AGENTM_INSTALL_PREFIX": str(prefix)})
        self.assertEqual(summary["outcomes"][0]["exit_code"], 0, summary)

    def test_respects_an_already_set_memory_root(self) -> None:
        # The new name, and the alias follows it: a job reading either sees
        # the same directory.
        override = Path(self.tmp.name) / "override-root"
        override.mkdir()
        _write_job(
            self.jobs_dir, "vault-probe", schedule="daily", lookback="6h", tier="T3", dry_run=False,
            command=f"{sys.executable} {self.scripts_dir / '_vault_probe.py'} {override}",
        )
        summary = self._run(env_extra={"MEMORY_ROOT": str(override)})
        self.assertEqual(summary["outcomes"][0]["exit_code"], 0, summary)

    def test_the_new_name_wins_over_the_alias(self) -> None:
        wins = Path(self.tmp.name) / "wins"; wins.mkdir()
        loses = Path(self.tmp.name) / "loses"; loses.mkdir()
        _write_job(
            self.jobs_dir, "vault-probe", schedule="daily", lookback="6h", tier="T3", dry_run=False,
            command=f"{sys.executable} {self.scripts_dir / '_vault_probe.py'} {wins}",
        )
        summary = self._run(env_extra={"MEMORY_ROOT": str(wins), "MEMORY_VAULT_PATH": str(loses)})
        self.assertEqual(summary["outcomes"][0]["exit_code"], 0, summary)

    def _run_without(self, python3: str, verb: str = "run", code: int = 1) -> subprocess.CompletedProcess:
        """The script on a machine whose `python3` is this stub."""
        tools = Path(self.tmp.name) / "tools"
        tools.mkdir()
        (tools / "python3").write_text(python3, encoding="utf-8")
        (tools / "python3").chmod(0o755)
        if verb == "run":
            _write_job(self.jobs_dir, "probe", schedule="daily", lookback="6h",
                       command="true", tier="T3", dry_run=False)
        else:
            shutil.rmtree(self.jobs_dir)  # a home the runner has not been to
        state = Path(self.tmp.name) / "engine-state"
        state.mkdir()

        def tree() -> list:
            return sorted((str(p), p.read_bytes() if p.is_file() else None) for p in Path(self.tmp.name).rglob("*"))
        before = tree()
        r = subprocess.run(
            ["bash", str(self.scripts_dir / "agentm-runner.sh"), verb], cwd=self.tmp.name,
            env={"PATH": f"{tools}:/usr/bin:/bin", "HOME": str(self.fake_home), "AGENTM_STATE_DIR": str(state),
                 "PYTHONDONTWRITEBYTECODE": "1"},
            capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        if code:
            self.assertEqual(r.stdout, "")
            self.assertEqual(tree(), before, "it wrote something before it stopped")
        return r

    def test_with_no_python_it_says_so_and_writes_nothing(self) -> None:
        # A memory install needs no Python (task 214); the jobs do. Apple's own
        # stand-in, on a Mac with no developer tools, answers like this one.
        r = self._run_without("#!/bin/sh\necho 'xcode-select: note: no developer tools were found' >&2\nexit 127\n")
        self.assertIn("need python3, 3.8 or newer: none runs here", r.stderr)
        self.assertIn("pip install pyyaml", r.stderr)
        self.assertNotIn("xcode-select", r.stderr)

    def test_with_an_old_python_it_says_which(self) -> None:
        # It answers what it is asked, as 3.6 would.
        r = self._run_without(f"""#!/bin/sh\nexec '{sys.executable}' -c 'import sys; sys.version_info = (3, 6, 0); exec(sys.argv[1])' "$2"\n""")
        self.assertIn("need python3, 3.8 or newer: this one is 3.6", r.stderr)

    def test_with_no_pyyaml_it_says_so(self) -> None:
        r = self._run_without(f"#!/bin/sh\nexec '{sys.executable}' -S -E -s \"$@\"\n")
        self.assertIn("need PyYAML", r.stderr)
        self.assertIn("python3 -m pip install pyyaml", r.stderr)

    def test_a_yaml_py_in_the_callers_folder_is_not_run(self) -> None:
        (Path(self.tmp.name) / "yaml.py").write_text("open('ran', 'w').close()\n", encoding="utf-8")
        r = self._run_without(f"#!/bin/sh\nexec '{sys.executable}' -S -E -s \"$@\"\n")
        self.assertIn("need PyYAML", r.stderr)

    def test_an_update_moves_the_jobs_with_no_pyyaml(self) -> None:
        # Every update runs `migrate`, on a machine that may never run a job.
        r = self._run_without(f"#!/bin/sh\nexec '{sys.executable}' -S -E -s \"$@\"\n", "migrate", 0)
        self.assertNotIn("PyYAML", r.stderr)

    def test_respects_an_already_set_memory_vault_path(self) -> None:
        # The deprecated alias alone still selects the root, and the new name
        # is exported from it.
        override = Path(self.tmp.name) / "override-vault"
        override.mkdir()
        _write_job(
            self.jobs_dir, "vault-probe", schedule="daily", lookback="6h", tier="T3", dry_run=False,
            command=f"{sys.executable} {self.scripts_dir / '_vault_probe.py'} {override}",
        )
        summary = self._run(env_extra={"MEMORY_VAULT_PATH": str(override)})
        self.assertEqual(summary["outcomes"][0]["exit_code"], 0, summary)


class WatchdogTests(unittest.TestCase):
    def test_healthy_by_default(self):
        with TemporaryDirectory() as td:
            health = watchdog.read_health("j", state_root=Path(td))
            self.assertEqual(health["rung"], "healthy")
            self.assertFalse(watchdog.is_paused("j", state_root=Path(td)))

    def test_escalates_through_the_ladder_on_a_failure_streak(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            for i in range(1, 9):
                health = watchdog.record_outcome("j", succeeded=False, now=float(i), state_root=root)
            self.assertEqual(health["consecutive_failures"], 8)
            self.assertEqual(health["rung"], "stop")
            self.assertTrue(watchdog.is_stopped("j", state_root=root))
            self.assertTrue(watchdog.is_paused("j", state_root=root))

    def test_a_success_resets_the_streak(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            for i in range(1, 4):
                watchdog.record_outcome("j", succeeded=False, now=float(i), state_root=root)
            health = watchdog.record_outcome("j", succeeded=True, now=100.0, state_root=root)
            self.assertEqual(health["rung"], "healthy")
            self.assertEqual(health["consecutive_failures"], 0)
            self.assertFalse(watchdog.is_paused("j", state_root=root))

    def test_cycle_halts_a_job_that_hits_the_stop_rung(self):
        with TemporaryDirectory() as td:
            jobs_dir = Path(td) / "jobs"
            state_root = Path(td) / "state"
            _write_job(jobs_dir, "flaky", schedule="hourly", lookback="1h",
                       command="false", tier="T3", dry_run=False)

            now = 1000.0
            for _ in range(8):
                report = cycle.run_cycle(jobs_dir, now=now, state_root=state_root)
                self.assertTrue(report.outcomes[0].ran, report.outcomes[0])  # throttle/pause still attempt
                now += 3601  # just past the hourly interval each time
            # 8 consecutive real failures ("false" always exits 1) trips the
            # stop rung; the 9th cycle is the first that's actually halted.
            report = cycle.run_cycle(jobs_dir, now=now, state_root=state_root)
            self.assertFalse(report.outcomes[0].ran)
            self.assertEqual(report.outcomes[0].skipped_reason, "watchdog-stop")


class LenientLoadingTests(unittest.TestCase):
    """Filing-v2 remainders task 1: a refused manifest is data, not a halt."""

    def _dir_with_one_good_and_two_bad(self, td: Path) -> Path:
        jobs_dir = td / "jobs"
        _write_job(jobs_dir, "good", schedule="daily", lookback="6h", command="true", dry_run=False)
        (jobs_dir / "half-quoted.yaml").write_text(
            'schedule: daily\nlookback: 6h\ncommand: "$HOME/bin/x" run -every 168h\n', encoding="utf-8")
        _write_job(jobs_dir, "always-load", schedule="daily", lookback="6h", command="true", tier="T1")
        return jobs_dir

    def test_lenient_load_keeps_the_good_manifest_and_names_each_bad_one(self):
        with tempfile.TemporaryDirectory() as td:
            jobs_dir = self._dir_with_one_good_and_two_bad(Path(td))
            loaded, refused = manifest.load_manifests_lenient(jobs_dir)
        self.assertEqual([j.name for j in loaded], ["good"])
        self.assertEqual(sorted(r.path.name for r in refused), ["always-load.yaml", "half-quoted.yaml"])
        reasons = {r.path.name: r.reason for r in refused}
        self.assertIn("invalid YAML", reasons["half-quoted.yaml"])
        self.assertIn("never a job target", reasons["always-load.yaml"])
        # The strict loader still raises on the first bad file, as before.
        with tempfile.TemporaryDirectory() as td:
            jobs_dir = self._dir_with_one_good_and_two_bad(Path(td))
            with self.assertRaises(manifest.ManifestError):
                manifest.load_manifests(jobs_dir)

    def test_the_cycle_runs_the_good_job_and_reports_the_refusals(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            jobs_dir = self._dir_with_one_good_and_two_bad(td)
            state_root = td / "state"
            report = cycle.run_cycle(jobs_dir, now=1000.0, state_root=state_root,
                                     report_path=td / "digest.jsonl", harness_dir=td / "harness")
            self.assertEqual(report.loaded, 1)
            self.assertEqual(sorted(r["file"] for r in report.refused), ["always-load.yaml", "half-quoted.yaml"])
            good = [o for o in report.outcomes if o.name == "good"]
            self.assertEqual(len(good), 1)
            self.assertTrue(good[0].ran)
            self.assertEqual(good[0].exit_code, 0)
            # The cycle leaves its own account for the brief and the doctor.
            summary = json.loads(state.cycle_summary_path(state_root).read_text(encoding="utf-8"))
            self.assertEqual(summary["loaded"], 1)
            self.assertEqual(sorted(r["file"] for r in summary["refused"]), ["always-load.yaml", "half-quoted.yaml"])
            self.assertEqual([o["job"] for o in summary["outcomes"]], ["good"])
            self.assertEqual(summary["at"], 1000.0)
            # strict=True is the old contract.
            with self.assertRaises(manifest.ManifestError):
                cycle.run_cycle(jobs_dir, now=1001.0, state_root=state_root, report_path=td / "digest.jsonl",
                                harness_dir=td / "harness", strict=True)

    def test_the_cli_exits_3_only_when_nothing_loaded(self):
        import contextlib
        import io
        from runner import cli
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            jobs_dir = self._dir_with_one_good_and_two_bad(td)
            common = ["--harness-dir", str(td / "harness"), "--report-path", str(td / "digest.jsonl"),
                      "--state-root", str(td / "state")]
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = cli.main(["run", "--jobs-dir", str(jobs_dir)] + common)
            self.assertEqual(rc, 0, "one manifest loaded and ran: the cycle is a success that names its refusals")
            printed = json.loads(out.getvalue())
            self.assertEqual(sorted(r["file"] for r in printed["refused"]), ["always-load.yaml", "half-quoted.yaml"])
            # Only bad manifests: nothing loaded, exit 3, one line on stderr, no traceback.
            only_bad = td / "only-bad"
            (only_bad).mkdir()
            (only_bad / "broken.yaml").write_text("schedule: daily\nlookback: 6h\ncommand: [\n", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                rc = cli.main(["run", "--jobs-dir", str(only_bad)] + common)
            self.assertEqual(rc, 3)
            self.assertIn("no manifest loaded", err.getvalue())
            self.assertIn("broken.yaml", err.getvalue())
            # --strict: the first bad manifest ends the cycle before any job runs.
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                rc = cli.main(["run", "--jobs-dir", str(jobs_dir), "--strict"] + common)
            self.assertEqual(rc, 3)
            self.assertIn("agentm-runner:", err.getvalue())


def _local(y, mo, d, h, mi) -> float:
    """An epoch for a local wall-clock minute, so a test about 13:07 means 13:07
    on whatever machine runs it."""
    import time as _time
    return _time.mktime((y, mo, d, h, mi, 0, 0, 0, -1))


class WindowTests(unittest.TestCase):
    """The night window (agentm-vault plan 04, task 1): a job due outside its
    window waits for it, and the report says so."""

    NIGHT = "02:00-06:00"

    def _job(self, **overrides) -> manifest.JobManifest:
        fields = dict(name="night", schedule="daily", lookback="24h", command="true",
                      tier="T3", dry_run=False, window=self.NIGHT)
        fields.update(overrides)
        return manifest.JobManifest(**fields)

    def test_parse_window(self):
        self.assertEqual(manifest.parse_window("02:00-06:00"), (120, 360))
        self.assertEqual(manifest.parse_window("02:00–06:00"), (120, 360))
        self.assertEqual(manifest.parse_window("22:30-01:15"), (1350, 75))
        for bad in ("2:00-6:00", "02:00", "25:00-06:00", "02:00-02:00", "night"):
            with self.assertRaises(manifest.ManifestError, msg=bad):
                manifest.parse_window(bad)

    def test_window_and_order_load_and_are_validated(self):
        with TemporaryDirectory() as td:
            jobs_dir = Path(td) / "jobs"
            _write_job(jobs_dir, "batch", window="02:00-06:00", order=1)
            job, = manifest.load_manifests(jobs_dir)
            self.assertEqual(job.window, "02:00-06:00")
            self.assertEqual(job.window_minutes, (120, 360))
            self.assertEqual(job.order, 1)
            _write_job(jobs_dir, "batch", window="2am")
            with self.assertRaises(manifest.ManifestError):
                manifest.load_manifests(jobs_dir)
            _write_job(jobs_dir, "batch", order="first")
            with self.assertRaises(manifest.ManifestError):
                manifest.load_manifests(jobs_dir)

    def test_a_manifest_without_a_window_runs_at_any_hour(self):
        with TemporaryDirectory() as td:
            job = self._job(window=None)
            state.mark_done(job.name, now=_local(2026, 9, 10, 13, 7), state_root=Path(td))
            due, reason = cycle.is_due(job, now=_local(2026, 9, 11, 13, 7), state_root=Path(td))
            self.assertEqual((due, reason), (True, "due"))

    def test_the_half_open_window_and_one_that_wraps_midnight(self):
        night, late = (120, 360), (1350, 75)
        self.assertTrue(cycle.in_window(night, _local(2026, 9, 11, 2, 0)))
        self.assertTrue(cycle.in_window(night, _local(2026, 9, 11, 5, 59)))
        self.assertFalse(cycle.in_window(night, _local(2026, 9, 11, 6, 0)))
        self.assertFalse(cycle.in_window(night, _local(2026, 9, 11, 1, 59)))
        self.assertTrue(cycle.in_window(late, _local(2026, 9, 11, 23, 0)))
        self.assertTrue(cycle.in_window(late, _local(2026, 9, 12, 1, 0)))
        self.assertFalse(cycle.in_window(late, _local(2026, 9, 11, 12, 0)))

    def test_a_job_due_at_1307_waits_and_starts_inside_the_window(self):
        """The part file's criterion, end to end through the cycle: the command
        does not run at 13:07, the report names the window as the reason, and
        the next cycle inside the window runs it."""
        with TemporaryDirectory() as td:
            root = Path(td)
            jobs_dir, sr = root / "jobs", root / "state"
            ran = root / "ran.txt"
            # A script rather than `echo x >> file`: cmd.exe writes the space
            # before the redirect into the file.
            append = root / "append.py"
            append.write_text(f"open({str(ran)!r}, 'a').write('x\\n')\n", encoding="utf-8")
            _write_job(jobs_dir, "enrich-nightly", command=f'"{sys.executable}" "{append}"',
                       dry_run=False, lookback="24h", window="02:00-06:00")
            # Last ran yesterday at 13:07, the hour every daily job had drifted to.
            state.mark_done("enrich-nightly", now=_local(2026, 9, 10, 13, 7), state_root=sr)

            report = cycle.run_cycle(jobs_dir, now=_local(2026, 9, 11, 13, 7), state_root=sr)
            outcome, = report.outcomes
            self.assertFalse(outcome.ran)
            self.assertEqual(outcome.skipped_reason, "outside-window 02:00-06:00")
            self.assertFalse(ran.exists())
            summary = json.loads(state.cycle_summary_path(sr).read_text())
            self.assertEqual(summary["outcomes"][0]["skipped_reason"],
                             "outside-window 02:00-06:00")

            # Still waiting just before the window opens.
            report = cycle.run_cycle(jobs_dir, now=_local(2026, 9, 12, 1, 37), state_root=sr)
            self.assertEqual(report.outcomes[0].skipped_reason, "outside-window 02:00-06:00")
            self.assertFalse(ran.exists())

            # The first tick inside the window runs it — thirteen hours after it
            # fell due, which is waiting rather than lateness, so a 24h lookback
            # does not re-anchor it past its first night.
            report = cycle.run_cycle(jobs_dir, now=_local(2026, 9, 12, 2, 7), state_root=sr)
            self.assertTrue(report.outcomes[0].ran)
            self.assertEqual(ran.read_text(), "x\n")

            # Once a night, not once a tick.
            report = cycle.run_cycle(jobs_dir, now=_local(2026, 9, 12, 2, 37), state_root=sr)
            self.assertEqual(report.outcomes[0].skipped_reason, "not-due")

    def test_a_late_start_does_not_push_the_next_night_later(self):
        """A night whose first step ran long started this job at 05:37. It is
        due again at tomorrow's opening, not at 05:37 — otherwise nightly jobs
        drift apart and stop meeting in one cycle."""
        with TemporaryDirectory() as td:
            job = self._job()
            state.mark_done(job.name, now=_local(2026, 9, 11, 5, 37), state_root=Path(td))
            due, reason = cycle.is_due(job, now=_local(2026, 9, 12, 2, 7), state_root=Path(td))
            self.assertEqual((due, reason), (True, "due"))

    def test_waiting_for_the_window_never_reanchors_the_schedule(self):
        with TemporaryDirectory() as td:
            job = self._job(lookback="1h")
            state.mark_done(job.name, now=_local(2026, 9, 10, 13, 7), state_root=Path(td))
            before = state.read_marker(job.name, state_root=Path(td))
            due, reason = cycle.is_due(job, now=_local(2026, 9, 11, 22, 0), state_root=Path(td))
            self.assertFalse(due)
            self.assertTrue(reason.startswith("outside-window"))
            self.assertEqual(state.read_marker(job.name, state_root=Path(td)), before)
            due, reason = cycle.is_due(job, now=_local(2026, 9, 12, 2, 7), state_root=Path(td))
            self.assertEqual((due, reason), (True, "due"))

    def test_a_night_slept_through_is_not_caught_up_past_the_lookback(self):
        with TemporaryDirectory() as td:
            job = self._job(lookback="24h")
            state.mark_done(job.name, now=_local(2026, 9, 10, 2, 7), state_root=Path(td))
            due, reason = cycle.is_due(job, now=_local(2026, 9, 13, 2, 30), state_root=Path(td))
            self.assertEqual((due, reason), (False, "missed-beyond-lookback"))
            due, reason = cycle.is_due(job, now=_local(2026, 9, 14, 2, 7), state_root=Path(td))
            self.assertEqual((due, reason), (True, "due"))

    def test_a_sub_day_interval_keeps_its_own_clock_inside_the_window(self):
        with TemporaryDirectory() as td:
            job = self._job(schedule="hourly", lookback="3h")
            state.mark_done(job.name, now=_local(2026, 9, 11, 3, 7), state_root=Path(td))
            due, _ = cycle.is_due(job, now=_local(2026, 9, 11, 3, 37), state_root=Path(td))
            self.assertFalse(due)
            due, _ = cycle.is_due(job, now=_local(2026, 9, 11, 4, 7), state_root=Path(td))
            self.assertTrue(due)

    def test_an_orphaned_start_waits_for_the_window_too(self):
        with TemporaryDirectory() as td:
            job = self._job()
            state.mark_start(job.name, now=_local(2026, 9, 11, 3, 0), state_root=Path(td))
            due, reason = cycle.is_due(job, now=_local(2026, 9, 11, 13, 7), state_root=Path(td))
            self.assertFalse(due)
            due, reason = cycle.is_due(job, now=_local(2026, 9, 12, 2, 7), state_root=Path(td))
            self.assertEqual((due, reason), (True, "orphaned-start"))

    def test_the_night_runs_in_declared_order_not_filename_order(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            jobs_dir, sr, log = root / "jobs", root / "state", root / "order.txt"
            for name, order in (("corpus-scorecard", 4), ("dream", 3),
                                ("dreaming", 2), ("enrich-nightly", 1)):
                _write_job(jobs_dir, name, command=f"echo {name} >> {log}",
                           dry_run=False, window="02:00-06:00", order=order)
            _write_job(jobs_dir, "capture-ingest-sweep", command=f"echo sweep >> {log}",
                       dry_run=False, schedule="hourly")
            cycle.run_cycle(jobs_dir, now=_local(2026, 9, 12, 2, 7), state_root=sr)
            self.assertEqual(log.read_text().split(),
                             ["sweep", "enrich-nightly", "dreaming", "dream", "corpus-scorecard"])


class FailedRunRetryTests(unittest.TestCase):
    """A failed run of a job that runs less often than daily is retried the
    next day, while the slot it missed is within the lookback (task 198
    follow-up). The case is the 2026-10-31 field brief: it failed on a lapsed
    login at 18:12 on a Saturday and nothing ran again until 11-07."""

    EVENING = "18:00-23:00"

    def _weekly(self, **overrides) -> manifest.JobManifest:
        fields = dict(name="brief", schedule="weekly", lookback="2d", command="true",
                      tier="T3", dry_run=False, window=self.EVENING)
        fields.update(overrides)
        return manifest.JobManifest(**fields)

    def _fail_on_saturday(self, sr: Path, job: manifest.JobManifest) -> None:
        state.mark_done(job.name, now=_local(2026, 10, 24, 18, 7), state_root=sr)
        now = _local(2026, 10, 31, 18, 12)
        slot = cycle.serving_slot(job, state.read_marker(job.name, state_root=sr), now)
        self.assertEqual(slot, _local(2026, 10, 31, 18, 0))
        state.mark_done(job.name, now=now, state_root=sr, failed=True, slot=slot)

    def test_a_failed_weekly_run_is_retried_the_next_evening(self):
        with TemporaryDirectory() as td:
            sr, job = Path(td), self._weekly()
            self._fail_on_saturday(sr, job)
            self.assertEqual(cycle.is_due(job, now=_local(2026, 10, 31, 18, 42), state_root=sr),
                             (False, "retry-wait"))
            self.assertEqual(cycle.is_due(job, now=_local(2026, 11, 1, 17, 42), state_root=sr),
                             (False, "outside-window 18:00-23:00"))
            self.assertEqual(cycle.is_due(job, now=_local(2026, 11, 1, 18, 12), state_root=sr),
                             (True, "retry"))

    def test_a_retry_that_succeeds_keeps_the_job_on_its_day(self):
        with TemporaryDirectory() as td:
            sr, job = Path(td), self._weekly()
            self._fail_on_saturday(sr, job)
            now = _local(2026, 11, 1, 18, 12)
            marker = state.read_marker(job.name, state_root=sr)
            slot = cycle.serving_slot(job, marker, now)
            self.assertEqual(slot, state.failed_slot(marker))
            state.mark_done(job.name, now=now, state_root=sr, due_from=slot)
            self.assertEqual(cycle.is_due(job, now=_local(2026, 11, 6, 18, 12), state_root=sr),
                             (False, "not-due"))
            self.assertEqual(cycle.is_due(job, now=_local(2026, 11, 7, 18, 12), state_root=sr),
                             (True, "due"))

    def test_retries_stop_once_the_missed_slot_is_past_the_lookback(self):
        with TemporaryDirectory() as td:
            sr, job = Path(td), self._weekly()
            self._fail_on_saturday(sr, job)
            # The Sunday retry fails too, and still serves Saturday's slot.
            now = _local(2026, 11, 1, 18, 12)
            slot = cycle.serving_slot(job, state.read_marker(job.name, state_root=sr), now)
            state.mark_done(job.name, now=now, state_root=sr, failed=True, slot=slot)
            # Monday evening is more than two days after Saturday 18:00.
            self.assertEqual(cycle.is_due(job, now=_local(2026, 11, 2, 18, 30), state_root=sr),
                             (False, "not-due"))
            # The regular schedule takes over, counted from the missed Saturday.
            self.assertEqual(cycle.is_due(job, now=_local(2026, 11, 6, 18, 30), state_root=sr),
                             (False, "not-due"))
            self.assertEqual(cycle.is_due(job, now=_local(2026, 11, 7, 18, 12), state_root=sr),
                             (True, "due"))

    def test_a_daily_job_is_not_retried_before_its_next_run(self):
        """Its next regular run is the retry; retrying sooner would only
        hasten its watchdog stop."""
        with TemporaryDirectory() as td:
            sr = Path(td)
            job = manifest.JobManifest(name="night", schedule="daily", lookback="24h",
                                       command="true", tier="T3", dry_run=False,
                                       window="02:00-06:00")
            state.mark_done(job.name, now=_local(2026, 9, 11, 2, 7), state_root=sr,
                            failed=True, slot=_local(2026, 9, 11, 2, 0))
            self.assertEqual(cycle.is_due(job, now=_local(2026, 9, 11, 3, 7), state_root=sr),
                             (False, "not-due"))
            self.assertEqual(cycle.is_due(job, now=_local(2026, 9, 12, 2, 7), state_root=sr),
                             (True, "due"))

    def test_through_the_cycle(self):
        """End to end: the command fails, the marker says so, the next day's
        cycle retries it, and the success records the slot it served."""
        with TemporaryDirectory() as td:
            root = Path(td)
            jobs_dir, sr = root / "jobs", root / "state"
            login = root / "logged-in"
            script = root / "brief.py"
            script.write_text(f"import os, sys\nsys.exit(0 if os.path.exists({str(login)!r}) else 3)\n",
                              encoding="utf-8")
            _write_job(jobs_dir, "brief", schedule="weekly", lookback="2d",
                       window=self.EVENING, command=f'"{sys.executable}" "{script}"',
                       tier="T3", dry_run=False)
            state.mark_done("brief", now=_local(2026, 10, 24, 18, 7), state_root=sr)

            report = cycle.run_cycle(jobs_dir, now=_local(2026, 10, 31, 18, 12), state_root=sr)
            self.assertEqual(report.outcomes[0].exit_code, 3)
            marker = state.read_marker("brief", state_root=sr)
            self.assertTrue(marker["failed"])
            self.assertEqual(marker["slot"], _local(2026, 10, 31, 18, 0))

            report = cycle.run_cycle(jobs_dir, now=_local(2026, 10, 31, 18, 42), state_root=sr)
            self.assertEqual(report.outcomes[0].skipped_reason, "retry-wait")

            login.write_text("", encoding="utf-8")
            report = cycle.run_cycle(jobs_dir, now=_local(2026, 11, 1, 18, 12), state_root=sr)
            self.assertTrue(report.outcomes[0].ran)
            self.assertEqual(report.outcomes[0].exit_code, 0)
            marker = state.read_marker("brief", state_root=sr)
            self.assertNotIn("failed", marker)
            self.assertEqual(marker["due_from"], _local(2026, 10, 31, 18, 0))
            self.assertEqual(watchdog.read_health("brief", state_root=sr)["rung"], "healthy")


class NotReadyTests(unittest.TestCase):
    """A job that exits NOT_READY_EXIT ran and found its input missing (task
    200 follow-up: the weekly email went out on 2026-11-22 at 07:07, before
    the NAS report it reads landed at 12:00). It stays due, and the next cycle
    inside its window runs it again."""

    MORNING = "07:00-13:00"

    def _script(self, root: Path, ready: Path) -> str:
        script = root / "weekly.py"
        script.write_text(f"import os, sys\nsys.exit(0 if os.path.exists({str(ready)!r}) else "
                          f"{cycle.NOT_READY_EXIT})\n", encoding="utf-8")
        return f'"{sys.executable}" "{script}"'

    def test_a_job_whose_input_is_late_runs_again_next_cycle(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            jobs_dir, sr, ready = root / "jobs", root / "state", root / "nas-report"
            _write_job(jobs_dir, "weekly", schedule="weekly", lookback="2d", window=self.MORNING,
                       command=self._script(root, ready), tier="T2", dry_run=False)
            state.mark_done("weekly", now=_local(2026, 11, 15, 7, 7), state_root=sr)
            prior = state.read_marker("weekly", state_root=sr)

            report = cycle.run_cycle(jobs_dir, now=_local(2026, 11, 22, 7, 7), state_root=sr)
            outcome = report.outcomes[0]
            self.assertTrue(outcome.ran)
            self.assertTrue(outcome.deferred)
            self.assertEqual(outcome.exit_code, cycle.NOT_READY_EXIT)
            self.assertEqual(state.read_marker("weekly", state_root=sr), prior)
            self.assertEqual(watchdog.read_health("weekly", state_root=sr)["consecutive_failures"], 0)
            self.assertTrue(cycle.report_summary(report)["outcomes"][0]["deferred"])

            report = cycle.run_cycle(jobs_dir, now=_local(2026, 11, 22, 7, 37), state_root=sr)
            self.assertTrue(report.outcomes[0].deferred)

            ready.write_text("", encoding="utf-8")
            report = cycle.run_cycle(jobs_dir, now=_local(2026, 11, 22, 12, 7), state_root=sr)
            self.assertEqual(report.outcomes[0].exit_code, 0)
            self.assertFalse(report.outcomes[0].deferred)
            self.assertEqual(state.read_marker("weekly", state_root=sr)["last_run"], _local(2026, 11, 22, 12, 7))
            report = cycle.run_cycle(jobs_dir, now=_local(2026, 11, 22, 12, 37), state_root=sr)
            self.assertFalse(report.outcomes[0].ran)
            self.assertEqual(report.outcomes[0].skipped_reason, "not-due")

    def test_a_first_run_that_is_not_ready_leaves_no_marker(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            jobs_dir, sr = root / "jobs", root / "state"
            _write_job(jobs_dir, "weekly", schedule="weekly", lookback="2d", window=self.MORNING,
                       command=self._script(root, root / "never"), tier="T2", dry_run=False)
            report = cycle.run_cycle(jobs_dir, now=_local(2026, 11, 22, 7, 7), state_root=sr)
            self.assertTrue(report.outcomes[0].deferred)
            self.assertEqual(state.read_marker("weekly", state_root=sr), {})


class StateRootTests(unittest.TestCase):
    """The default state root, and who may make it (2026-09-14).

    The root was fixed at import from the home directory alone, and
    `_state_dir` made it for every caller, readers included: a test that asked
    after a marker or the cycle summary left `~/.cache/agentm/runner` under
    whatever home it ran in, and the battery's `XDG_CACHE_HOME`, which moves
    the vault locks, moved nothing here. The live runner writes that directory
    on every cycle."""

    def test_the_default_sits_beside_the_locks_under_the_cache_root(self):
        with TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": td}):
                self.assertEqual(state.legacy_state_root(), Path(td) / "agentm" / "runner")
                self.assertEqual(state.legacy_state_root().parent,
                                 vault_lock._default_lock_root().parent,
                                 "the runner's root and the lock root read the variable differently")

    def test_with_no_variable_the_path_is_the_one_the_live_runner_writes(self):
        # Byte-identical to the root that was fixed at import.
        with TemporaryDirectory() as td:
            without = {k: v for k, v in os.environ.items() if k not in ("XDG_CACHE_HOME", "AGENTM_RUNNER_HOME")}
            with mock.patch.dict(os.environ, without, clear=True), \
                    mock.patch.object(Path, "home", return_value=Path(td)):
                # The runner home, never the old cache root (task 211).
                self.assertEqual(state.default_state_root(), Path(td) / ".agentm" / "runner" / "state")
                self.assertEqual(state.cycle_summary_path(),
                                 Path(td) / ".agentm" / "runner" / "state" / "last-cycle.json")

    def test_the_root_is_read_on_every_call(self):
        with TemporaryDirectory() as a, TemporaryDirectory() as b:
            with mock.patch.dict(os.environ, {"AGENTM_RUNNER_HOME": a}):
                first = state.default_state_root()
            with mock.patch.dict(os.environ, {"AGENTM_RUNNER_HOME": b}):
                second = state.default_state_root()
            without = {k: v for k, v in os.environ.items() if k != "AGENTM_RUNNER_HOME"}
            with mock.patch.object(Path, "home", return_value=Path(a)):
                with mock.patch.dict(os.environ, {**without, "XDG_CACHE_HOME": a}, clear=True):
                    third = state.default_state_root()
                with mock.patch.dict(os.environ, {**without, "XDG_CACHE_HOME": b}, clear=True):
                    fourth = state.default_state_root()
        self.assertEqual(first, Path(a) / "state")
        self.assertEqual(second, Path(b) / "state")
        # With no variable the home follows HOME, and the cache root moves nothing (task 211).
        self.assertEqual(third, Path(a) / ".agentm" / "runner" / "state")
        self.assertEqual(fourth, Path(a) / ".agentm" / "runner" / "state")

    def test_a_reader_makes_nothing(self):
        job = manifest.JobManifest(name="j", schedule="daily", lookback="6h", command="true",
                                   tier="T3", dry_run=False)
        with TemporaryDirectory() as td:
            root = Path(td) / "never-made"
            self.assertEqual(state.read_marker("j", state_root=root), {})
            self.assertEqual(state.cycle_summary_path(root), root / "last-cycle.json")
            self.assertEqual(watchdog.read_health("j", state_root=root)["rung"], "healthy")
            self.assertFalse(watchdog.is_stopped("j", state_root=root))
            self.assertEqual(watchdog.stopped_jobs(state_root=root), [])
            self.assertEqual(cycle._spend_so_far(root, now=1000.0), 0.0)
            due, reason = cycle.is_due(job, now=1000.0, state_root=root)
            self.assertEqual((due, reason), (True, "never-run"))
            self.assertFalse(root.exists(), "a reader made the state root")
            # The same through the default, under a runner home of this test's
            # own. The default root follows `AGENTM_RUNNER_HOME` (task 211), not
            # the cache root, so patching `XDG_CACHE_HOME` left a hand run
            # asserting on the machine's real `~/.agentm/runner/state`.
            with mock.patch.dict(os.environ, {"AGENTM_RUNNER_HOME": str(Path(td) / "runner-home")}):
                state.read_marker("j")
                state.cycle_summary_path()
                watchdog.read_health("j")
                watchdog.stopped_jobs()
                self.assertFalse(state.default_state_root().exists(), "a reader made the default state root")

    def test_every_writer_makes_the_directory(self):
        writers = {
            "mark_start": lambda root: state.mark_start("j", now=1.0, state_root=root),
            "mark_done": lambda root: state.mark_done("j", now=1.0, state_root=root),
            "mark_missed": lambda root: state.mark_missed("j", now=1.0, state_root=root),
            "record_outcome": lambda root: watchdog.record_outcome("j", succeeded=True, now=1.0, state_root=root),
            "clear": lambda root: watchdog.clear("j", state_root=root),
            "the cycle summary": lambda root: cycle.run_cycle(root.parent / "no-jobs", now=1.0, state_root=root),
        }
        for name, write in writers.items():
            with self.subTest(writer=name), TemporaryDirectory() as td:
                root = Path(td) / "made-on-first-write"
                write(root)
                self.assertTrue(root.is_dir(), f"{name} did not make the state root")
                self.assertTrue(any(root.iterdir()), f"{name} wrote nothing under the root it made")


if __name__ == "__main__":
    unittest.main()
