#!/usr/bin/env python3
"""test_job_templates.py — every shipped runner job template loads through the
runner's own manifest parser.

The runner loads every manifest in `.harness/jobs/` or none: one bad file
stops every scheduled job on the machine, and the only trace is a traceback
in a launchd log nobody reads. `templates/jobs/dreaming.yaml` shipped with a
command that started with a quoted path and kept going — a YAML parse error —
and the runner ran nothing for the afternoon of 2026-09-05. This is the gate that
class of slip never passes again.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from runner import cycle, manifest  # noqa: E402

TEMPLATES = _HERE.parent / "templates" / "jobs"


class JobTemplatesLoad(unittest.TestCase):
    def test_every_template_loads_as_a_manifest(self):
        templates = sorted(TEMPLATES.glob("*.yaml"))
        self.assertTrue(templates, f"no templates under {TEMPLATES}")
        with tempfile.TemporaryDirectory() as td:
            jobs = Path(td) / "jobs"
            jobs.mkdir()
            for t in templates:
                shutil.copy(t, jobs / t.name)
            loaded = manifest.load_manifests(jobs)
        self.assertEqual(sorted(j.name for j in loaded), sorted(t.stem for t in templates))
        for j in loaded:
            self.assertTrue(j.command.strip(), f"{j.name}: empty command")

    def test_the_dreaming_job_applies_as_one_shell_command(self):
        with tempfile.TemporaryDirectory() as td:
            jobs = Path(td) / "jobs"
            jobs.mkdir()
            shutil.copy(TEMPLATES / "dreaming.yaml", jobs / "dreaming.yaml")
            (job,) = manifest.load_manifests(jobs)
        # Nightly (agentm-vault plan 04): the window makes it once a night, and
        # twelve hours sits between a night's spread and the gap between nights.
        self.assertEqual(job.command, "$HOME/.local/bin/agentmdream run -every 12h -apply")
        self.assertFalse(job.dry_run)

    def test_the_nightly_enrichment_job_is_registered_and_off(self):
        """Registered so the job has a name and a home; off because its
        budget, walk order and prompt are the night's plan to decide.

        `enabled: false` is not `dry_run: true` — a dry run still runs the
        command and asks it not to write, and this command has nothing
        decided for it yet.
        """
        with tempfile.TemporaryDirectory() as td:
            jobs = Path(td) / "jobs"
            jobs.mkdir()
            shutil.copy(TEMPLATES / "enrich-nightly.yaml", jobs / "enrich-nightly.yaml")
            (job,) = manifest.load_manifests(jobs)
        self.assertFalse(job.enabled)
        self.assertIn("agentmd enrich", job.command)
        # No `--yes`. That flag bypasses `daemon.enrich_enabled` outright, so a
        # scheduled command carrying it would spend every night with the
        # operator's standing spend switch still off — which is the one thing
        # that switch exists to prevent.
        self.assertNotIn("--yes", job.command)
        # The runner exports the memory root and agentmd reads it as the memory
        # root (2026-09-11). The `env -u MEMORY_VAULT_PATH` prefix that hid the
        # variable while the daemon still read it as the vault root is gone,
        # and must not come back: hiding the export from one job is how the
        # two meanings survived in the first place.
        self.assertNotIn("env -u", job.command, job.command)
        self.assertTrue(job.command.startswith("$HOME/.local/bin/agentmd enrich"), job.command)
        # It declares that it spends, so the fleet ceiling gates it (and only
        # it); the number is the night's line (plan 04, task 2; raised to
        # 2,000,000 on 2026-09-11).
        self.assertEqual(job.budget_tokens, 2_000_000)

    def test_a_manifest_without_the_field_is_enabled(self):
        """Every manifest written before the field existed keeps running."""
        with tempfile.TemporaryDirectory() as td:
            jobs = Path(td) / "jobs"
            jobs.mkdir()
            shutil.copy(TEMPLATES / "dreaming.yaml", jobs / "dreaming.yaml")
            (job,) = manifest.load_manifests(jobs)
        self.assertTrue(job.enabled)

    def test_the_nightly_steps_share_the_window_in_the_night_order(self):
        """agentm-vault plan 04, tasks 1 and 6, and plan 11 task 7: enrichment,
        the binary, the weekly crystallize phase, the Python cycle, the
        scorecards, then the morning note and the email that carries it —
        inside 02:00-06:00, in that order, because each reads what the one
        before it wrote.

        `crystallize-weekly` shares `order: 3` with the Python cycle and the
        loader breaks the tie by name, which puts it first of the two. Sorted
        here by the loader's own key, `(order, name)`, so the assertion is the
        sequence the cycle actually runs rather than one reading of an
        ambiguous sort. The two ends are what matter: it runs after the binary,
        whose promote and projects passes write what it reads, and before the
        morning note, which lists the lessons it wrote.

        `restated-nightly` (task 178, step 8) shares `order: 2` with the binary
        and sorts after it by name: it merges restated rules after the binary's
        lifecycle and copies jobs, and before the Python cycle regenerates the
        needs-review map that lists the pairs it did not merge.

        `judge-ideas-nightly` (task 192) shares `order: 1` with enrichment and
        sorts after it by name: the idea judge writes its night's counts before
        the binary runs, so the binary's facet reports them and its `Ideas.md`
        rebuild lists a card a repeat changed.

        `dreaming-lessons` (task 199) is the night's first step, at `order: 0`:
        the operator ruled on 2026-11-06 that the lesson compile is a dreaming
        step that runs before enrichment, so a lesson it writes or augments is
        judged the same night, and before the binary, whose promote job then
        sees the night's lessons on disk. The hourly ingest sweep also sorts at
        order 0, and before it by name, when both are due in one cycle.

        `dreaming-check-before` (task 212) is at `order: -1`, before anything
        that changes a card, and `dreaming-check` at `order: 4`, after
        everything that does: between them they are the whole night.
        """
        night = ["dreaming-check-before", "dreaming-lessons", "enrich-nightly", "judge-ideas-nightly", "dreaming", "restated-nightly", "crystallize-weekly", "dream",
                 "canary", "card-grades", "corpus-scorecard", "dreaming-check", "morning-note", "observability-email-daily"]
        with tempfile.TemporaryDirectory() as td:
            jobs = Path(td) / "jobs"
            jobs.mkdir()
            for t in TEMPLATES.glob("*.yaml"):
                shutil.copy(t, jobs / t.name)
            loaded = {j.name: j for j in manifest.load_manifests(jobs)}
        for name in night:
            self.assertEqual(loaded[name].window_minutes, (120, 360), name)
        self.assertEqual(sorted(night, key=lambda n: (loaded[n].order, n)), night)
        # The weekly field brief (task 185) is the one deliberate evening job: it
        # has no reason to queue behind the night's enrichment and crystallize
        # phase, and it runs weekly on the evening its first run set.
        evening = ["field-brief-weekly"]
        for name in evening:
            self.assertEqual(loaded[name].window_minutes, (18 * 60, 23 * 60), name)
        # The morning jobs (task 200) read what the night wrote: the urgent
        # lane's check for a lapsed login, Sunday's weekly email, the numbers
        # push with the doctor whose result it sends, and the daily report for
        # a mail drop (task 212). The report's
        # window runs all day: a machine opened at noon still builds that day's.
        morning = {"urgent-lane": (6 * 60, 9 * 60), "weekly-email": (7 * 60, 13 * 60),
                   "metrics-push": (6 * 60, 9 * 60), "weekly-report": (6 * 60, 23 * 60),
                   "machinery-doctor": (6 * 60, 9 * 60)}
        for name, window in morning.items():
            self.assertEqual(loaded[name].window_minutes, window, name)
        for name in ("metrics-push", "urgent-lane", "weekly-email"):
            self.assertLess((loaded[name].order, name), (loaded["weekly-report"].order, "weekly-report"))
        self.assertLess(loaded["machinery-doctor"].order, loaded["metrics-push"].order)
        # The proof page is the last thing in a cycle, so it reads what the
        # cycle did, and the drills before it, so it shows their results.
        self.assertEqual([j.name for j in sorted(loaded.values(), key=lambda j: (j.order, j.name))][-2:],
                         ["proof-drills", "proof-page"])
        # Nothing else is windowed: the hourly sweep and the shepherds are not
        # night work, and a window on them would stall them all day.
        others = [n for n, j in loaded.items() if j.window and n not in night and n not in evening and n not in morning]
        self.assertEqual(others, [])
        sweep = loaded["capture-ingest-sweep"]
        self.assertLess((sweep.order, sweep.name),
                        (loaded["dreaming-lessons"].order, "dreaming-lessons"))

    def test_the_second_spending_job_ships_off_and_declares_its_budget(self):
        """A job that spends is armed by a person, never by an update.

        `crystallize-weekly` is the second manifest to declare a `budget:`,
        which is what tells the runner's pre-flight it spends at all. It ships
        `enabled: false` for the same reason the enrichment batch did: the
        operator reads one supervised run before a model runs unattended over
        their corpus. Its own `daemon.crystallize_enabled` switch is the other
        half, and the command refuses without it.
        """
        with tempfile.TemporaryDirectory() as td:
            jobs = Path(td) / "jobs"
            jobs.mkdir()
            for name in ("crystallize-weekly.yaml", "enrich-nightly.yaml"):
                shutil.copy(TEMPLATES / name, jobs / name)
            loaded = {j.name: j for j in manifest.load_manifests(jobs)}
        job = loaded["crystallize-weekly"]
        self.assertFalse(job.enabled, "the weekly phase ships armed")
        self.assertIsNotNone(job.budget_tokens,
                             "a job that spends must declare a budget, or the "
                             "fleet ceiling never gates it")
        self.assertEqual(job.schedule, "weekly")
        self.assertIn("agentmd crystallize", job.command)
        self.assertNotIn("--yes", job.command,
                         "--yes in a scheduled command bypasses the switch that "
                         "is the whole point of the switch")

    def test_the_idea_judge_ships_off_reporting_and_declares_its_budget(self):
        """Task 192: the idea judge spends, so it ships `enabled: false` with a
        budget, and its command passes `-apply` without `-yes`: with the job on
        and `daemon.idea_judge_enabled` off it judges and reports, writing
        nothing, which is the supervised night the plan runs first."""
        with tempfile.TemporaryDirectory() as td:
            jobs = Path(td) / "jobs"
            jobs.mkdir()
            shutil.copy(TEMPLATES / "judge-ideas-nightly.yaml", jobs / "judge-ideas-nightly.yaml")
            job = {j.name: j for j in manifest.load_manifests(jobs)}["judge-ideas-nightly"]
        self.assertFalse(job.enabled, "the idea judge ships armed")
        self.assertIsNotNone(job.budget_tokens)
        self.assertEqual(job.schedule, "daily")
        self.assertIn("agentmd judge-ideas -apply", job.command)
        self.assertNotIn("-yes", job.command)

    def test_the_model_release_watch_is_cheap_unwindowed_and_registered_by_copy(self):
        """Task 230: the daily check for a new Claude or Gemini model. It calls
        no model, so it declares no budget and sits in no window; it writes a
        queued task into the operator's vault, so it is the operator-curated
        tier; and it ships enabled, because its first run only seeds a list."""
        with tempfile.TemporaryDirectory() as td:
            jobs = Path(td) / "jobs"
            jobs.mkdir()
            shutil.copy(TEMPLATES / "model-release-watch.yaml", jobs / "model-release-watch.yaml")
            (job,) = manifest.load_manifests(jobs)
        self.assertEqual((job.schedule, job.tier, job.enabled, job.dry_run), ("daily", "T2", True, False))
        self.assertIsNone(job.budget_tokens)
        self.assertIsNone(job.window)
        self.assertIn("model_release_watch.py check", job.command)
        for model_call in ("claude -p", "agy -p", "--yes"):
            self.assertNotIn(model_call, job.command)
        # The script the command names exists where the command says.
        self.assertTrue((_HERE.parent / "harness" / "skills" / "memory" / "scripts"
                         / "model_release_watch.py").is_file())

    def _watch(self, td: str, **changed) -> tuple:
        """The event watcher's job as shipped, with a command that only counts."""
        jobs, ran = Path(td) / "jobs", Path(td) / "ran"
        jobs.mkdir()
        text = (TEMPLATES / "agentmwatch.yaml").read_text(encoding="utf-8")
        self.assertEqual(text.count('command: "$HOME/.local/bin/agentmwatch check"\n'), 1)
        self.assertEqual(text.count("\nenabled: false\n"), 1)
        text = text.replace('"$HOME/.local/bin/agentmwatch check"', json.dumps(f"echo ran >> {ran}{changed.get('then', '')}"))
        if changed.get("enabled"):
            text = text.replace("\nenabled: false\n", "\nenabled: true\n")
        (jobs / "agentmwatch.yaml").write_text(text, encoding="utf-8")

        def tick(now: float):
            before = len(ran.read_text().splitlines()) if ran.exists() else 0
            (outcome,) = cycle.run_cycle(jobs, now=now, state_root=Path(td) / "state").outcomes
            return outcome, (len(ran.read_text().splitlines()) if ran.exists() else 0) - before
        return tick, ran

    def test_the_event_watcher_ships_off_and_off_runs_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            tick, ran = self._watch(td)
            for n in range(4):
                outcome, _ = tick(1_000_000 + n * 1800)
                self.assertEqual((outcome.ran, outcome.skipped_reason), (False, "disabled"))
            self.assertFalse(ran.exists(), "its command ran while it was off")

    @unittest.skipUnless(os.name == "posix", "the runner's jobs run under a POSIX shell")
    def test_the_event_watcher_runs_at_every_cycle_and_the_first_after_a_long_sleep(self):
        with tempfile.TemporaryDirectory() as td:
            tick, _ = self._watch(td, enabled=True)
            at = 1_000_000.0
            for late in (0, 40, -55, 30, -20, 0):  # a cycle never starts to the second
                self.assertEqual(tick(at + late)[1], 1, f"no run at the cycle {late:+} s off its time")
                at += 1800
            for asleep in (9 * 3600, 3 * 86400, 60 * 86400):
                at += asleep
                self.assertEqual(tick(at)[1], 1, f"no run at the first cycle after {asleep} s")

    @unittest.skipUnless(os.name == "posix", "the runner's jobs run under a POSIX shell")
    def test_an_event_watcher_that_cannot_read_github_is_never_stopped_for_it(self):
        """Exit 75 is the watcher's "ask again". A weekend offline is 96 of them,
        and the watchdog, which stops a job that keeps failing, hears of none."""
        with tempfile.TemporaryDirectory() as td:
            tick, _ = self._watch(td, enabled=True, then="; exit 75")
            for n in range(96):
                outcome, ran = tick(1_000_000 + n * 1800)
                self.assertEqual((ran, outcome.deferred), (1, True), n)


if __name__ == "__main__":
    unittest.main()
