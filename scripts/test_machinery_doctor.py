#!/usr/bin/env python3
"""Unit tests for machinery_doctor.py (Consolidation follow-ups batch,
machinery-integrity lane, piece 2). Hermetic — every check is exercised
against synthetic fixture trees, never the real repo/vault/telemetry dir,
except `RealRepoSmokeTests`, which confirms `run_inventory()` runs clean
(never raises) against this actual checkout.

Run: `cd scripts && python3 -m unittest test_machinery_doctor -v`
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import machinery_doctor as md


# Every git call these tests make runs with no global or system config. A global
# `core.hooksPath` (crickets' coauthor guard sets one) makes `git rev-parse
# --git-path hooks` in a scratch repo answer the operator's real hooks
# directory, and the hook tests below then wrote into it: on 2026-10-02 a battery
# run replaced the live `commit-msg` dispatcher with a non-executable stub, which
# git skips silently.
_GIT_ISOLATION = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})


def setUpModule() -> None:
    _GIT_ISOLATION.start()


def tearDownModule() -> None:
    _GIT_ISOLATION.stop()


def _init_repo(path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)


# Slow, so run_unit_suite.py gives each class here a process of its own.
RUN_CLASSES_APART = True


class CostHookTests(unittest.TestCase):
    """The cost hook is crickets' tokens plugin's; the row reads the plugin."""

    COMMAND = "bash ${CLAUDE_PLUGIN_ROOT}/hooks/session-cost-capture/session-cost-capture.sh"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.crickets = Path(self._tmp.name) / "crickets"
        self.hooks = self.crickets / "src" / "tokens" / "hooks"

    def _write_hooks(self, content: str) -> None:
        self.hooks.mkdir(parents=True, exist_ok=True)
        (self.hooks / "hooks.json").write_text(content, encoding="utf-8")

    def _wire(self, command: str = COMMAND) -> None:
        self._write_hooks(json.dumps({"hooks": {"Stop": [{"hooks": [{"command": command}]}]}}))

    def _write_script(self) -> None:
        (self.hooks / "session-cost-capture").mkdir(parents=True)
        (self.hooks / "session-cost-capture" / "session-cost-capture.sh").write_text("#!/bin/sh\n", encoding="utf-8")

    def _check(self, **kw):
        return md.check_cost_hook(self.crickets, telemetry_root=kw.get("telemetry", self.crickets / "none"))

    def test_unverified_without_the_plugin(self):
        c = self._check()
        self.assertEqual(c.status, "UNVERIFIED")
        self.assertIn("tokens", c.owner)

    def test_fail_when_the_script_has_no_hooks_json(self):
        self._write_script()
        self.assertEqual(self._check().status, "FAIL")

    def test_fail_invalid_json(self):
        self._write_hooks("{not json")
        self.assertEqual(self._check().status, "FAIL")
        (self.hooks / "hooks.json").write_bytes(b"\xff\xfe")
        self.assertEqual(self._check().status, "FAIL")

    def test_fail_when_the_hook_is_not_wired(self):
        for content in ("[]", "{}", '{"hooks": []}', '{"hooks": {}}', '{"hooks": {"Stop": [{"hooks": null}]}}'):
            with self.subTest(content):
                self._write_hooks(content)
                c = self._check()
                self.assertEqual(c.status, "FAIL")
                self.assertIn("no Stop hook", c.detail)

    def test_fail_when_another_command_is_wired(self):
        self._wire("bash something-else.sh")
        self.assertEqual(self._check().status, "FAIL")

    def test_fail_wired_but_script_missing(self):
        self._wire()
        c = self._check()
        self.assertEqual(c.status, "FAIL")
        self.assertIn("is missing", c.detail)

    def test_ok_wired_and_script_present(self):
        self._wire()
        self._write_script()
        c = self._check()
        self.assertEqual(c.status, "OK")
        self.assertIsNone(c.last_fired)

    def test_ok_reports_last_fired_from_telemetry_log(self):
        self._wire()
        self._write_script()
        telemetry = self.crickets / "telemetry"
        telemetry.mkdir()
        (telemetry / "events-202607.jsonl").write_text(
            json.dumps({"ts": "2026-07-10T12:00:00Z", "event": "session-cost"}) + "\n"
            + json.dumps({"ts": "2026-07-11T08:30:00Z", "event": "session-cost"}) + "\n"
            + json.dumps({"ts": "2026-07-11T09:00:00Z", "event": "other-kind"}) + "\n",
            encoding="utf-8",
        )
        c = self._check(telemetry=telemetry)
        self.assertEqual(c.status, "OK")
        # The latest session-cost event, not the later other-kind one.
        self.assertEqual(c.last_fired, datetime(2026, 7, 11, 8, 30, tzinfo=timezone.utc).timestamp())


class LastEventEpochTests(unittest.TestCase):
    def test_absent_dir_is_none(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(md.last_event_epoch("session-cost", telemetry_root=Path(td) / "nope"))

    def test_ignores_unparseable_lines(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "events-202607.jsonl").write_text("not json\n{}\n", encoding="utf-8")
            self.assertIsNone(md.last_event_epoch("session-cost", telemetry_root=root))

    def test_picks_max_across_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "events-202606.jsonl").write_text(
                json.dumps({"ts": "2026-06-01T00:00:00Z", "event": "session-cost"}) + "\n", encoding="utf-8"
            )
            (root / "events-202607.jsonl").write_text(
                json.dumps({"ts": "2026-07-05T00:00:00Z", "event": "session-cost"}) + "\n", encoding="utf-8"
            )
            got = md.last_event_epoch("session-cost", telemetry_root=root)
            self.assertIsNotNone(got)
            self.assertGreater(got, time.mktime((2026, 6, 15, 0, 0, 0, 0, 0, 0)))


class GitHookInstalledTests(unittest.TestCase):
    def test_a_scratch_repos_hooks_stay_inside_it(self):
        # The guard for the leak above: a hook test that would write outside
        # its scratch repo fails here instead of writing.
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _init_repo(repo)
            hooks = md.git_hooks_dir(repo)
            self.assertIsNotNone(hooks)
            self.assertTrue(str(hooks.resolve()).startswith(str(repo.resolve())),
                            f"hooks resolve outside the scratch repo: {hooks}")

    def test_warn_when_not_installed(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _init_repo(repo)
            c = md.check_git_hook_installed(repo, "commit-msg")
            self.assertEqual(c.status, "WARN")
            self.assertIn("not installed", c.detail)

    def test_ok_when_installed_and_executable(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _init_repo(repo)
            hooks_dir = md.git_hooks_dir(repo)
            self.assertIsNotNone(hooks_dir)
            hook_path = hooks_dir / "commit-msg"
            hook_path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            hook_path.chmod(0o755)
            c = md.check_git_hook_installed(repo, "commit-msg")
            self.assertEqual(c.status, "OK")

    @unittest.skipIf(os.name == "nt", "chmod executable-bit semantics are POSIX-only; Windows has no equivalent permission model")
    def test_warn_when_installed_but_not_executable(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _init_repo(repo)
            hooks_dir = md.git_hooks_dir(repo)
            hook_path = hooks_dir / "commit-msg"
            hook_path.write_text("#!/bin/sh\n", encoding="utf-8")
            hook_path.chmod(0o644)
            c = md.check_git_hook_installed(repo, "commit-msg")
            self.assertEqual(c.status, "WARN")
            self.assertIn("not executable", c.detail)

    def test_unverified_when_not_a_git_repo(self):
        with tempfile.TemporaryDirectory() as td:
            c = md.check_git_hook_installed(Path(td), "commit-msg")
            self.assertEqual(c.status, "UNVERIFIED")

    def test_worktree_safe_resolution(self):
        """A real git worktree's `.git` is a FILE, not a directory -- confirms
        `git_hooks_dir` resolves through the shared common dir rather than
        silently failing on `repo / '.git' / 'hooks'`."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            main_repo = root / "main"
            main_repo.mkdir()
            _init_repo(main_repo)
            (main_repo / "f.txt").write_text("x", encoding="utf-8")
            subprocess.run(["git", "add", "f.txt"], cwd=main_repo, check=True)
            subprocess.run(["git", "-c", "user.email=t@example.com", "-c", "user.name=t",
                             "commit", "-q", "-m", "init"], cwd=main_repo, check=True)
            wt = root / "wt"
            subprocess.run(["git", "worktree", "add", "-q", str(wt), "-b", "wt-branch"],
                            cwd=main_repo, check=True)
            self.assertTrue((wt / ".git").is_file(), "expected a worktree gitlink file")
            hooks_dir = md.git_hooks_dir(wt)
            self.assertIsNotNone(hooks_dir)
            self.assertEqual(hooks_dir, md.git_hooks_dir(main_repo))


class RunnerJobCheckTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        runner_home = mock.patch.dict(os.environ, {"AGENTM_RUNNER_HOME": str(self.repo / ".harness")})
        runner_home.start()
        self.addCleanup(runner_home.stop)
        (self.repo / "templates" / "jobs").mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def _write_template(self, name: str, *, dry_run: bool = True) -> None:
        (self.repo / "templates" / "jobs" / f"{name}.yaml").write_text(
            f"schedule: daily\nlookback: 24h\ncommand: python3 -c 'pass'\n"
            f"tier: T2\ndry_run: {'true' if dry_run else 'false'}\n",
            encoding="utf-8",
        )

    def test_unverified_no_template(self):
        c = md.check_runner_job(self.repo, "nonexistent")
        self.assertEqual(c.status, "UNVERIFIED")

    def test_warn_template_not_registered(self):
        self._write_template("myjob")
        c = md.check_runner_job(self.repo, "myjob", state_root=self.repo / "state")
        self.assertEqual(c.status, "WARN")
        self.assertIn("not registered", c.detail)

    def test_fail_registered_manifest_malformed(self):
        self._write_template("myjob")
        jobs_dir = self.repo / ".harness" / "jobs"
        jobs_dir.mkdir(parents=True)
        (jobs_dir / "myjob.yaml").write_text("schedule: bogus-cadence\n", encoding="utf-8")
        c = md.check_runner_job(self.repo, "myjob", state_root=self.repo / "state")
        self.assertEqual(c.status, "FAIL")

    def test_warn_registered_never_fired(self):
        self._write_template("myjob")
        jobs_dir = self.repo / ".harness" / "jobs"
        jobs_dir.mkdir(parents=True)
        (jobs_dir / "myjob.yaml").write_text(
            (self.repo / "templates" / "jobs" / "myjob.yaml").read_text(encoding="utf-8"), encoding="utf-8"
        )
        c = md.check_runner_job(self.repo, "myjob", state_root=self.repo / "state")
        self.assertEqual(c.status, "WARN")
        self.assertIn("never fired", c.detail)
        self.assertIsNone(c.last_fired)

    def test_ok_registered_and_fired(self):
        from runner import state as state_mod

        self._write_template("myjob")
        jobs_dir = self.repo / ".harness" / "jobs"
        jobs_dir.mkdir(parents=True)
        (jobs_dir / "myjob.yaml").write_text(
            (self.repo / "templates" / "jobs" / "myjob.yaml").read_text(encoding="utf-8"), encoding="utf-8"
        )
        state_root = self.repo / "state"
        state_mod.mark_done("myjob", now=1_700_000_000.0, state_root=state_root)
        c = md.check_runner_job(self.repo, "myjob", state_root=state_root)
        self.assertEqual(c.status, "OK")
        self.assertEqual(c.last_fired, 1_700_000_000.0)

    def test_warn_at_the_pause_rung_before_the_job_is_parked(self):
        from runner import state as state_mod, watchdog

        self._write_template("myjob")
        jobs_dir = self.repo / ".harness" / "jobs"
        jobs_dir.mkdir(parents=True)
        (jobs_dir / "myjob.yaml").write_text(
            (self.repo / "templates" / "jobs" / "myjob.yaml").read_text(encoding="utf-8"), encoding="utf-8"
        )
        state_root = self.repo / "state"
        state_mod.mark_done("myjob", now=1_700_000_000.0, state_root=state_root)
        seen = []
        for _ in range(8):
            watchdog.record_outcome("myjob", succeeded=False, now=1_700_000_000.0, state_root=state_root)
            seen.append(md.check_runner_job(self.repo, "myjob", state_root=state_root))
        self.assertEqual([c.status for c in seen], ["OK"] * 4 + ["WARN"] * 3 + ["FAIL"])
        self.assertIn("failed 5 times in a row; 3 more and the watchdog parks it", seen[4].detail)

    def test_ok_registered_and_switched_off(self):
        # Registered with the runner's own off switch: a decision, not a job
        # that has yet to fire, so it does not warn.
        self._write_template("myjob")
        jobs_dir = self.repo / ".harness" / "jobs"
        jobs_dir.mkdir(parents=True)
        (jobs_dir / "myjob.yaml").write_text(
            (self.repo / "templates" / "jobs" / "myjob.yaml").read_text(encoding="utf-8")
            + "enabled: false\n", encoding="utf-8"
        )
        c = md.check_runner_job(self.repo, "myjob", state_root=self.repo / "state")
        self.assertEqual(c.status, "OK")
        self.assertIn("switched off", c.detail)

    def test_job_names_discovers_all_templates(self):
        self._write_template("a")
        self._write_template("b")
        self.assertEqual(md.job_names(self.repo), ["a", "b"])


class CrossRepoChecksTests(unittest.TestCase):
    def _no_crickets_installed(self):
        """An empty HOME and no CLAUDE_CONFIG_DIR: no host has a crickets
        plugin, and no checkout is named (crickets task 107)."""
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "CRICKETS_SCRIPTS_DIR")}
        for patcher in (mock.patch.dict(os.environ, env, clear=True),
                        mock.patch.object(Path, "home", return_value=home)):
            patcher.start()
            self.addCleanup(patcher.stop)
        return home

    def _installed_folder_marketplace(self, home, files):
        """A folder marketplace, the way this Mac runs crickets until 211."""
        root = home / "crickets-live" / "dist" / "claude-code"
        (root / ".claude-plugin").mkdir(parents=True)
        names = sorted({f.split("/")[0] for f in files})
        (root / ".claude-plugin" / "marketplace.json").write_text(json.dumps(
            {"plugins": [{"name": n, "source": f"./plugins/{n}"} for n in names]}))
        for f in files:
            path = root / "plugins" / f
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('echo "CROSS-REVIEW-DEGRADED: x"\n', encoding="utf-8")
        (home / ".claude" / "plugins").mkdir(parents=True)
        (home / ".claude" / "plugins" / "known_marketplaces.json").write_text(json.dumps(
            {"crickets": {"source": {"source": "directory", "path": str(root)}}}))

    def test_cross_review_unverified_when_no_sibling(self):
        self._no_crickets_installed()
        c = md.check_cross_review_visible_degradation(None)
        self.assertEqual(c.status, "UNVERIFIED")
        self.assertEqual(c.owner, "crickets code-review plugin")
        self.assertIn("code-review is not installed", c.detail)

    def test_cross_review_ok_through_the_installed_plugin(self):
        home = self._no_crickets_installed()
        self._installed_folder_marketplace(home, ["code-review/scripts/cross-review.sh"])
        self.assertEqual(md.check_cross_review_visible_degradation(None).status, "OK")

    def test_coordination_suite_ok_through_the_installed_plugin(self):
        home = self._no_crickets_installed()
        self._installed_folder_marketplace(home, [
            f"development-lifecycle/scripts/{n}" for n in
            ("preflight_reconcile.py", "escalation_tripwire.py", "agentm_bridge.py", "doctor_worktrees.py")])
        self.assertEqual(md.check_crickets_coordination_suite(None).status, "OK")
        self.assertEqual(md.check_crickets_sibling().status, "OK")

    def test_the_crickets_row_warns_and_names_the_missing_plugin(self):
        self._no_crickets_installed()
        c = md.check_crickets_sibling()
        self.assertEqual(c.status, "WARN")
        self.assertIn("development-lifecycle is not installed", c.detail)

    def test_cross_review_ok_when_marker_present(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            script_dir = root / "src" / "code-review" / "scripts"
            script_dir.mkdir(parents=True)
            (script_dir / "cross-review.sh").write_text('echo "CROSS-REVIEW-DEGRADED: no gemini"\n', encoding="utf-8")
            c = md.check_cross_review_visible_degradation(root)
            self.assertEqual(c.status, "OK")

    def test_cross_review_fail_when_marker_absent(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            script_dir = root / "src" / "code-review" / "scripts"
            script_dir.mkdir(parents=True)
            (script_dir / "cross-review.sh").write_text('echo "fallback"\n', encoding="utf-8")
            c = md.check_cross_review_visible_degradation(root)
            self.assertEqual(c.status, "FAIL")

    def test_coordination_suite_unverified_when_no_sibling(self):
        self._no_crickets_installed()
        c = md.check_crickets_coordination_suite(None)
        self.assertEqual(c.status, "UNVERIFIED")

    def test_coordination_suite_ok_when_all_present(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            scripts_dir = root / "src" / "development-lifecycle" / "scripts"
            scripts_dir.mkdir(parents=True)
            # check-plan-grounding.py is absent on purpose: crickets retired it
            # (its test_dead_weight_retired.py fails if the script comes back),
            # so wanting it made this row FAIL on a healthy checkout.
            for n in ("preflight_reconcile.py", "escalation_tripwire.py",
                      "agentm_bridge.py", "doctor_worktrees.py"):
                (scripts_dir / n).write_text("", encoding="utf-8")
            c = md.check_crickets_coordination_suite(root)
            self.assertEqual(c.status, "OK")

    def test_coordination_suite_names_each_script_that_goes_missing(self):
        wanted = ("preflight_reconcile.py", "escalation_tripwire.py",
                  "agentm_bridge.py", "doctor_worktrees.py")
        for gone in wanted:
            with self.subTest(gone), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                scripts_dir = root / "src" / "development-lifecycle" / "scripts"
                scripts_dir.mkdir(parents=True)
                for n in wanted:
                    if n != gone:
                        (scripts_dir / n).write_text("", encoding="utf-8")
                c = md.check_crickets_coordination_suite(root)
                self.assertEqual(c.status, "FAIL")
                self.assertIn(gone, c.detail)

    def test_coordination_suite_fail_when_missing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "src" / "development-lifecycle" / "scripts").mkdir(parents=True)
            c = md.check_crickets_coordination_suite(root)
            self.assertEqual(c.status, "FAIL")


class SummarizeAndRenderTests(unittest.TestCase):
    def test_summarize_counts_each_status(self):
        checks = [
            md.Check("a", "OK", "x"), md.Check("b", "WARN", "x"),
            md.Check("c", "FAIL", "x"), md.Check("d", "UNVERIFIED", "x"),
            md.Check("e", "OK", "x"),
        ]
        counts = md.summarize(checks)
        self.assertEqual(counts, {"OK": 2, "WARN": 1, "FAIL": 1, "UNVERIFIED": 1})

    def test_render_text_includes_summary_line(self):
        checks = [md.Check("a", "OK", "fine")]
        text = md.render_text(checks)
        self.assertIn("summary: 1 OK, 0 WARN, 0 FAIL, 0 UNVERIFIED", text)
        self.assertIn("a", text)

    def test_check_rejects_invalid_status(self):
        with self.assertRaises(ValueError):
            md.Check("x", "NOPE", "detail")


class JobConfigTests(unittest.TestCase):
    """`registered` and `able to do anything` are different questions.

    The 2026-08-02 installer regression stripped every `plugins.autonomy.*`
    key out of `.agentm-config.json` while both delivery jobs kept reporting
    `registered (live)` — the jobs fired daily and delivered nothing, and
    nothing in this doctor said so. These pin the row that now does.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.repo = self.root / "repo"
        runner_home = mock.patch.dict(os.environ, {"AGENTM_RUNNER_HOME": str(self.repo / ".harness")})
        runner_home.start()
        self.addCleanup(runner_home.stop)
        self.prefix = self.root / "prefix"
        self.prefix.mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def _register(self, job_name: str) -> None:
        jobs = self.repo / ".harness" / "jobs"
        jobs.mkdir(parents=True, exist_ok=True)
        (jobs / f"{job_name}.yaml").write_text("name: x\n", encoding="utf-8")

    def _write_config(self, data: dict) -> None:
        (self.prefix / ".agentm-config.json").write_text(json.dumps(data), encoding="utf-8")

    def _check(self, job_name: str) -> "md.Check":
        label = dict((n, l) for n, l in md._JOB_CONFIG_CHECKS)[job_name]
        return md.check_job_config(self.repo, job_name, label, install_prefix=self.prefix)

    def test_unverified_when_job_not_registered(self):
        c = self._check("observability-notify-daily")
        self.assertEqual(c.status, "UNVERIFIED")
        self.assertIn("not registered", c.detail)

    def test_notify_warns_when_registered_but_key_absent(self):
        self._register("observability-notify-daily")
        self._write_config({"schema_version": 2, "mode": "release"})
        c = self._check("observability-notify-daily")
        self.assertEqual(c.status, "WARN")
        self.assertIn("silently delivers nothing", c.detail)

    def test_notify_warns_when_config_file_missing_entirely(self):
        self._register("observability-notify-daily")
        self.assertEqual(self._check("observability-notify-daily").status, "WARN")

    def test_notify_ok_when_opted_in(self):
        self._register("observability-notify-daily")
        self._write_config({"plugins.autonomy.notify_enabled": True})
        self.assertEqual(self._check("observability-notify-daily").status, "OK")

    def test_notify_warns_when_explicitly_opted_out(self):
        self._register("observability-notify-daily")
        self._write_config({"plugins.autonomy.notify_enabled": False})
        self.assertEqual(self._check("observability-notify-daily").status, "WARN")

    def test_email_ok_when_both_required_keys_present(self):
        self._register("observability-email-daily")
        self._write_config({
            "plugins.autonomy.email_to": "ops@example.com",
            "plugins.autonomy.email_smtp_url": "smtp://relay@localhost:587",
        })
        self.assertEqual(self._check("observability-email-daily").status, "OK")

    def test_email_warns_when_only_one_required_key_present(self):
        """Half-configured is the same silence as unconfigured — the sender
        graceful-skips unless BOTH keys are set."""
        self._register("observability-email-daily")
        self._write_config({"plugins.autonomy.email_to": "ops@example.com"})
        self.assertEqual(self._check("observability-email-daily").status, "WARN")

    def test_email_warns_when_keys_were_wiped(self):
        """The literal regression: a config that kept its install fields but
        lost the autonomy family."""
        self._register("observability-email-daily")
        self._write_config({
            "schema_version": 2, "mode": "release", "source_clones": {},
            "installed_at": "2026-08-02T12:00:00Z", "harness_version": "v9.6.0",
            "vault_path": None, "installer_source": "/srv/install.sh",
        })
        self.assertEqual(self._check("observability-email-daily").status, "WARN")

    def test_a_drop_that_does_all_the_sending_is_not_a_lost_email_key(self):
        """`only_sender` turns the email channel off on purpose (task 212)."""
        self._register("observability-email-daily")
        cfg = {"plugins.autonomy.email_to": "ops@example.com",
               "plugins.autonomy.email_smtp_url": "smtp://relay@localhost:587",
               "plugins.autonomy.mail_drop": {"host": "mail.example.com", "only_sender": True}}
        self._write_config(cfg)
        self.assertEqual(self._check("observability-email-daily").status, "OK")

    def test_the_daily_report_warns_until_its_drop_is_usable(self):
        self._register("weekly-report")
        for drop, status in (({"host": "mail.example.com"}, "OK"), ({"only_sender": True}, "WARN"), (None, "WARN")):
            self._write_config({"plugins.autonomy.email_to": "ops@example.com",
                                "plugins.autonomy.mail_drop": drop})
            self.assertEqual(self._check("weekly-report").status, status, drop)

    def test_corrupt_config_reads_as_unconfigured_not_crash(self):
        self._register("observability-notify-daily")
        (self.prefix / ".agentm-config.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(self._check("observability-notify-daily").status, "WARN")

    def test_inventory_includes_a_config_row_per_autonomy_job(self):
        checks = md.run_inventory(self.repo, install_prefix=self.prefix)
        names = {c.name for c in checks}
        for job_name, _ in md._JOB_CONFIG_CHECKS:
            self.assertIn(f"{job_name}:config", names)


class ProjectJsonPointerTests(unittest.TestCase):
    """The 2026-08-14 staleness shape: a pointer at a path that still EXISTS
    but sits outside the live vault, so every read returns a frozen tree and
    nothing ever raises."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.vault = root / "Vault"
        self.mem = self.vault / "agent"
        self.mem.mkdir(parents=True)
        # A real, populated tree OUTSIDE the vault -- the retired vault root.
        self.stale = root / "OldDrive" / "agent"
        self.stale.mkdir(parents=True)
        (self.stale / "board-items.json").write_text("[]", encoding="utf-8")
        self.cfg = root / "project.json"

    def tearDown(self):
        self._tmp.cleanup()

    def _check(self, payload: dict):
        self.cfg.write_text(json.dumps(payload), encoding="utf-8")
        return md.check_project_json_pointers(
            self.cfg, "test", vault_root=self.vault, mem_root=self.mem,
        )

    def test_ok_when_every_pointer_is_inside_the_vault(self):
        items = self.mem / "desk" / "projects" / "p" / "_harness"
        items.mkdir(parents=True)
        (items / "board-items.json").write_text("[]", encoding="utf-8")
        c = self._check({
            "items_source": str(items / "board-items.json"),
            "env": {"MEMORY_VAULT_PATH": str(self.mem)},
        })
        self.assertEqual(c.status, "OK")
        self.assertIn("2 vault pointer(s)", c.detail)

    def test_the_retired_ideas_pointer_is_no_longer_checked(self):
        # Nothing reads IDEAS_SURFACE_PATH since agentm-vault part 13, so an
        # operator's project.json still carrying one — even a stale one — is not
        # a finding, and is not counted as a pointer.
        c = self._check({"env": {"MEMORY_ROOT": str(self.mem),
                                 "IDEAS_SURFACE_PATH": str(self.stale / "Ideas.md")}})
        self.assertEqual(c.status, "OK")
        self.assertIn("1 vault pointer(s)", c.detail)

    def test_the_new_name_is_checked_the_same_way(self):
        c = self._check({"env": {"MEMORY_ROOT": str(self.mem)}})
        self.assertEqual(c.status, "OK")
        c = self._check({"env": {"MEMORY_ROOT": str(self.stale)}})
        self.assertEqual(c.status, "FAIL")
        self.assertIn("outside", c.detail)

    def test_fail_when_pointer_exists_but_is_outside_the_vault(self):
        c = self._check({"env": {"MEMORY_VAULT_PATH": str(self.stale)}})
        self.assertEqual(c.status, "FAIL")
        self.assertIn("outside", c.detail)
        self.assertIn("reads as valid", c.detail)

    def test_fail_when_pointer_names_a_missing_path(self):
        c = self._check({"items_source": str(self.mem / "gone" / "board-items.json")})
        self.assertEqual(c.status, "FAIL")
        self.assertIn("does not exist", c.detail)

    def test_memory_and_vault_surfaces_are_distinguished(self):
        """A file at the vault root is legitimate for items_source (the project
        space is a sibling of the memory root since filing-v2 2b), and wrong
        for the memory-root pointers. Collapsing both surfaces onto one root --
        in either direction -- flips exactly one of these assertions."""
        board = self.vault / "projects" / "agentm" / "_harness" / "board-items.json"
        board.parent.mkdir(parents=True, exist_ok=True)
        board.write_text("[]", encoding="utf-8")
        ok = self._check({"items_source": str(board)})
        self.assertEqual(ok.status, "OK")
        bad = self._check({"env": {"MEMORY_ROOT": str(self.vault)}})
        self.assertEqual(bad.status, "FAIL")
        self.assertIn("outside", bad.detail)

    def test_warn_when_no_vault_resolves(self):
        """Drives the real resolution path with the resolver returning nothing,
        rather than passing None -- which the signature reads as "not supplied,
        go resolve" and would quietly measure this machine's own vault."""
        import harness_memory
        self.cfg.write_text(json.dumps({"items_source": "/nowhere"}), encoding="utf-8")
        with mock.patch.object(harness_memory, "vault_path", return_value=None), \
             mock.patch.object(harness_memory, "memory_root", return_value=None):
            c = md.check_project_json_pointers(self.cfg, "test")
        self.assertEqual(c.status, "WARN")
        self.assertIn("no vault resolves", c.detail)

    def test_warn_when_the_resolver_raises(self):
        """On a machine with no storage backend installed `vault_path()` raises
        rather than returning None. A doctor row degrades to WARN there; it must
        not propagate and take the whole inventory down with it."""
        import harness_memory
        self.cfg.write_text(json.dumps({"items_source": "/nowhere"}), encoding="utf-8")
        boom = harness_memory.StorageBackendNotInstalledError("no backend")
        with mock.patch.object(harness_memory, "vault_path", side_effect=boom):
            c = md.check_project_json_pointers(self.cfg, "test")
        self.assertEqual(c.status, "WARN")

    def test_warn_on_unparseable_json(self):
        self.cfg.write_text("{not json", encoding="utf-8")
        c = md.check_project_json_pointers(
            self.cfg, "test", vault_root=self.vault, mem_root=self.mem,
        )
        self.assertEqual(c.status, "WARN")

    def test_ok_when_config_carries_no_pointer_keys(self):
        c = self._check({"vault_project": "p", "github": {"number": 2}})
        self.assertEqual(c.status, "OK")
        self.assertIn("no vault pointers", c.detail)

    def test_discovery_falls_back_to_main_clone_from_a_worktree(self):
        """`.harness/` is gitignored, so a linked worktree has none. Discovery
        must still find the main clone's config rather than emitting no row."""
        main = Path(self._tmp.name) / "clone"
        main.mkdir()
        _init_repo(main)
        (main / "README.md").write_text("x", encoding="utf-8")
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e"}
        subprocess.run(["git", "add", "-A"], cwd=main, check=True)
        subprocess.run(["git", "commit", "-qm", "init"], cwd=main, check=True, env=env)
        (main / ".harness").mkdir()
        (main / ".harness" / "project.json").write_text(
            json.dumps({"vault_project": "p"}), encoding="utf-8")
        wt = Path(self._tmp.name) / "wt"
        subprocess.run(["git", "worktree", "add", "-q", str(wt), "-b", "b"],
                       cwd=main, check=True, env=env)
        self.assertFalse((wt / ".harness" / "project.json").is_file())
        found = md.project_json_configs(wt, mem_root=self.mem)
        # Resolved both sides: on macOS a tempdir is /var/... but git reports
        # the /private/var/... realpath, and that difference is not the subject.
        self.assertEqual(
            [((main / ".harness" / "project.json").resolve(), "repo")],
            [(p.resolve(), label) for p, label in found],
        )


class RealRepoSmokeTests(unittest.TestCase):
    """Confirms the composed inventory runs clean (never raises) against
    this actual checkout -- the same "always degrades, never crashes"
    contract console.py's own sections hold."""

    def test_run_inventory_never_raises(self):
        checks = md.run_inventory(md.repo_root())
        self.assertGreater(len(checks), 0)
        for c in checks:
            self.assertIn(c.status, ("OK", "WARN", "FAIL", "UNVERIFIED"))

    def test_main_exits_zero(self):
        self.assertEqual(md.main([]), 0)

    def test_main_json_mode(self):
        import io
        import contextlib

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = md.main(["--format", "json"])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertIn("checks", payload)
        self.assertIn("summary", payload)


class RunnerCycleRowTests(unittest.TestCase):
    """Filing-v2 remainders task 1: the doctor reads the runner's last cycle."""

    def test_the_three_states(self):
        import json as _json
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            row = md.check_runner_cycle(state_root=root)
            self.assertEqual(row.status, "UNVERIFIED")
            (root / "last-cycle.json").write_text(_json.dumps({
                "at": 1000.0, "loaded": 2, "refused": [{"file": "dreaming.yaml", "reason": "invalid YAML"}],
                "outcomes": [{"job": "dream", "ran": True}]}), encoding="utf-8")
            row = md.check_runner_cycle(state_root=root)
            self.assertEqual(row.status, "FAIL")
            self.assertIn("dreaming.yaml", row.detail)
            self.assertIn("every other job still ran", row.detail)
            (root / "last-cycle.json").write_text(_json.dumps({
                "at": 1000.0, "loaded": 2, "refused": [], "outcomes": [{"job": "dream", "ran": True}, {"job": "x", "ran": False}]}),
                encoding="utf-8")
            row = md.check_runner_cycle(state_root=root, now=1060.0)
            self.assertEqual(row.status, "OK")
            self.assertIn("loaded 2 manifest(s), 1 ran", row.detail)

    def test_the_cycles_age_is_graded(self):
        """Task 198: a summary that is hours old is a runner that stopped."""
        import json as _json
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "runner"
            root.mkdir()
            (root / "last-cycle.json").write_text(_json.dumps({
                "at": 1000.0, "loaded": 2, "refused": [], "outcomes": []}), encoding="utf-8")
            log = Path(td) / "runner.log"
            log.write_text("Traceback (most recent call last):\n  File x\n"
                           "runner.manifest.ManifestError: PyYAML not available — cannot parse job manifests\n",
                           encoding="utf-8")
            iv = 1800
            self.assertEqual(md.check_runner_cycle(state_root=root, now=1000.0 + iv, log=log).status, "OK")
            row = md.check_runner_cycle(state_root=root, now=1000.0 + iv + 60, log=log)
            self.assertEqual(row.status, "WARN")
            row = md.check_runner_cycle(state_root=root, now=1000.0 + 2 * iv + 60, log=log)
            self.assertEqual(row.status, "FAIL")
            self.assertIn("PyYAML not available", row.detail)

    def test_a_lapsed_login_is_named(self):
        """Task 198: 2026-11-01's enrichment failed every call on an expired
        OAuth session, and the night said only "7 failed"."""
        import json as _json
        with tempfile.TemporaryDirectory() as td:
            engine = Path(td)
            self.assertEqual(md.check_claude_login(engine_dir=engine).status, "UNVERIFIED")
            runs = engine / "enrich-runs.jsonl"
            lapsed = "a.md: enrich: claude exited exit status 1: Failed to authenticate: OAuth session expired"
            runs.write_text(_json.dumps({"at": "2026-10-31T09:14:09Z", "model_calls": 14, "errors": []}) + "\n"
                            + _json.dumps({"at": "2026-11-01T10:16:49Z", "model_calls": 7,
                                           "errors": [lapsed] * 7}) + "\n", encoding="utf-8")
            row = md.check_claude_login(engine_dir=engine)
            self.assertEqual(row.status, "FAIL")
            self.assertIn("the Claude login has lapsed — run `claude` then `/login` in a terminal", row.detail)
            self.assertIn("failed 7 call(s)", row.detail)
            with runs.open("a", encoding="utf-8") as f:
                f.write(_json.dumps({"at": "2026-11-02T10:03:26Z", "model_calls": 24, "errors": []}) + "\n")
            row = md.check_claude_login(engine_dir=engine)
            self.assertEqual(row.status, "OK")
            self.assertIsNotNone(row.last_fired)

    def test_a_siblings_refusal_is_not_this_jobs_failure(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "templates" / "jobs").mkdir(parents=True)
            runner_home = mock.patch.dict(os.environ, {"AGENTM_RUNNER_HOME": str(repo / ".harness")})
            runner_home.start()
            self.addCleanup(runner_home.stop)
            (repo / ".harness" / "jobs").mkdir(parents=True)
            good = "schedule: daily\nlookback: 6h\ncommand: true\ntier: T3\n"
            (repo / "templates" / "jobs" / "vault-lint.yaml").write_text(good, encoding="utf-8")
            (repo / ".harness" / "jobs" / "vault-lint.yaml").write_text(good, encoding="utf-8")
            (repo / ".harness" / "jobs" / "broken.yaml").write_text("schedule: daily\ncommand: [\n", encoding="utf-8")
            row = md.check_runner_job(repo, "vault-lint", state_root=repo / "state")
            self.assertNotEqual(row.status, "FAIL", row.detail)
            # This job's own manifest refused: its row says so, with the reason.
            (repo / ".harness" / "jobs" / "vault-lint.yaml").write_text(good.replace("T3", "T1"), encoding="utf-8")
            row = md.check_runner_job(repo, "vault-lint", state_root=repo / "state")
            self.assertEqual(row.status, "FAIL")
            self.assertIn("never a job target", row.detail)


import shutil as _shutil  # noqa: E402


# `ClaudeDesktopRowTests` lived here. The Claude Desktop surface — its stdio
# bridge, the `claude-desktop-entry` row and the how-to — retired in
# agentm-vault plan 16: the reason it was built (a chat surface with no route to
# the machine) is answered by `agent/inbox/` over Drive instead. The row's own
# hard-won property, that a doctor row must never reproduce a config file it
# does not own, is kept by `ProjectJsonPointerTests` and `JobConfigTests`, which
# read the operator's files and report answers about them rather than contents.
#
# `TheDoctorsRowCountFell` below is what stops the removal from being a silent
# one.


class TheDoctorsRowCountFell(unittest.TestCase):
    def test_the_desktop_row_is_gone_and_nothing_else_is(self):
        # Exactly one row, and only that row. A removal that took a neighbour
        # with it would look identical in a summary line.
        rows = {c.name for c in md.run_inventory(md.repo_root())}
        self.assertNotIn("claude-desktop-entry", rows)
        for still_there in ("install-release", "install-binary", "storage-rules",
                            "runner-cycle",
                            "crickets-sibling"):
            self.assertIn(still_there, rows, f"{still_there} went with the desktop row")
        self.assertNotIn("memory-hook-interpreter", rows)  # no hook runs Python (task 214)
        self.assertFalse(hasattr(md, "check_claude_desktop_entry"))
        self.assertFalse(hasattr(md, "claude_desktop_config_path"))


class HarnessDirsRowTests(unittest.TestCase):
    """agentm-vault plan 15: the `harness-dirs` row fails on any `_harness/`
    under the projects space and on a resolver whose answer names one, and
    passes on a vault in the task layout. The backend is the test stub rooted
    at a scratch vault, so the live vault is never read."""

    def _vault(self, tmp: str):
        from vault_backend_stub import VaultBackend
        vault = Path(tmp) / "vault"
        task = vault / "projects" / "alpha" / "tasks" / "001-build-the-thing"
        task.mkdir(parents=True)
        (task / "plan.md").write_text("# Plan\n", encoding="utf-8")
        (vault / "projects" / "beta").mkdir(parents=True)
        (vault / "projects" / "beta" / "charter.md").write_text("# Beta\n", encoding="utf-8")
        return vault, VaultBackend(vault, lock_root=Path(tmp) / "locks")

    def _check(self, vault: Path, backend):
        with mock.patch("harness_memory._read_project_mode", return_value=None):
            return md.check_harness_dirs(projects_dir=vault / "projects", backend=backend)

    def test_a_vault_in_the_task_layout_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault, backend = self._vault(tmp)
            c = self._check(vault, backend)
            self.assertEqual(c.status, "OK", c.detail)
            self.assertIn("2 projects", c.detail)
            # alpha bare + its one task, beta bare.
            self.assertIn("3 answers checked", c.detail)

    def test_a_harness_directory_under_a_project_fails_and_names_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault, backend = self._vault(tmp)
            (vault / "projects" / "alpha" / "_harness" / "n1-handoff").mkdir(parents=True)
            c = self._check(vault, backend)
            self.assertEqual(c.status, "FAIL", c.detail)
            self.assertIn("projects/alpha/_harness", c.detail)
            # Until plan 15's task 2 the directory's return also flipped a bare
            # call back to the retired singleton — the live defect of
            # 2026-09-22. The resolver no longer consults the disk, so only the
            # directory half fires now.
            self.assertNotIn("the resolver answers", c.detail)

    def test_a_harness_directory_at_any_depth_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault, backend = self._vault(tmp)
            (vault / "projects" / "beta" / "research" / "_harness").mkdir(parents=True)
            c = self._check(vault, backend)
            self.assertEqual(c.status, "FAIL", c.detail)
            self.assertIn("projects/beta/research/_harness", c.detail)

    def test_a_hidden_directory_is_not_walked(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault, backend = self._vault(tmp)
            (vault / "projects" / ".trash" / "_harness").mkdir(parents=True)
            c = self._check(vault, backend)
            self.assertEqual(c.status, "OK", c.detail)

    def test_a_resolver_that_composes_one_fails_with_no_directory_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault, backend = self._vault(tmp)
            composed = vault / "projects" / "alpha" / "_harness" / "PLAN.md"
            with mock.patch("harness_memory.active_plan_paths",
                            return_value=(composed, composed, composed)):
                c = md.check_harness_dirs(projects_dir=vault / "projects", backend=backend)
            self.assertEqual(c.status, "FAIL", c.detail)
            self.assertNotIn("under projects/", c.detail)
            self.assertIn("the resolver answers `_harness/` for alpha", c.detail)

    def test_no_vault_is_unverified(self):
        with mock.patch("harness_memory.memory_root", return_value=None):
            c = md.check_harness_dirs()
        self.assertEqual(c.status, "UNVERIFIED")

    def test_the_row_is_in_the_inventory(self):
        rows = {c.name for c in md.run_inventory(md.repo_root())}
        self.assertIn("harness-dirs", rows)


# The doctor reads the runner's markers, watchdog records and last cycle
# through the runner's default state root. That root follows `XDG_CACHE_HOME`
# since 2026-09-14, so this keeps a hand run off the live runner's records;
# test_engine_state_not_leaked runs this suite by hand.
# The path insert is here rather than assumed: a hand run reaches this module
# as `scripts.<name>`, which puts the repo root on the path and not `scripts/`.
import os.path as _osp  # noqa: E402
import sys as _sys  # noqa: E402

if _osp.dirname(_osp.abspath(__file__)) not in _sys.path:
    _sys.path.insert(0, _osp.dirname(_osp.abspath(__file__)))
from engine_state_isolation import isolate_module  # noqa: E402

isolate_module(globals())


class CrossReviewLoginsTests(unittest.TestCase):
    """The cross-review-logins row: agy's sign-in from its own logs, the claude
    CLI's from `claude auth status`. On 2026-11-26 both were signed out during
    an Antigravity /work run and nothing said so; the log lines below are
    agy 1.5.26's own, from 2026-12-08."""

    _FAILED = ("I1208 07:51:57.208303 1 printmode.go:410] Print mode: not authenticated, trying silent auth\n"
               "I1208 07:51:57.219729 1 printmode.go:416] Print mode: silent auth failed\n"
               "I1208 07:51:57.219777 1 printmode.go:433] Print mode: triggering interactive OAuth\n"
               "E1208 07:52:57.220490 1 printmode.go:483] Print mode: auth timed out\n")
    _SIGNED_IN = ("I1208 07:53:17.305878 1 printmode.go:410] Print mode: not authenticated, trying silent auth\n"
                  "I1208 07:53:18.173611 1 printmode.go:412] Print mode: silent auth succeeded\n")
    _SESSION = ("W1208 07:52:52.1 83 cache.go:269] error getting token source: You are not logged into Antigravity.\n"
                "I1208 07:52:52.930047 1 server_oauth.go:226] OAuth: authenticated successfully as someone\n")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.logs = Path(tmp.name)

    def log(self, stamp: str, text: str) -> None:
        (self.logs / f"cli-{stamp}.log").write_text(text, encoding="utf-8")

    @staticmethod
    def claude(payload) -> "callable":
        def run(cmd, **_kw):
            assert cmd == ["claude", "auth", "status"], cmd
            out = payload if isinstance(payload, str) else json.dumps(payload)
            return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
        return run

    def row(self, run=None, *, installed=("agy", "claude"), now=None):
        run = run or self.claude({"loggedIn": True, "loginExpiresAt": "2027-01-06T19:21:48.121Z"})
        return md.check_cross_review_logins(
            which=lambda n: f"/bin/{n}" if n in installed else None,
            run=run, agy_log_dir=self.logs, now=now or time.mktime((2026, 12, 8, 8, 0, 0, 0, 0, -1)))

    def test_both_signed_in_is_ok(self):
        self.log("20261208_075157", self._FAILED)
        self.log("20261208_075317", self._SIGNED_IN)
        r = self.row()
        self.assertEqual(r.status, "OK", r.detail)
        self.assertIn("agy: a print-mode call signed in at 2026-12-08 07:53", r.detail)
        self.assertIn("claude CLI: signed in until 2027-01-06", r.detail)
        self.assertIsNone(r.owner)

    def test_a_signed_out_agy_fails_with_the_fix(self):
        self.log("20261208_065317", self._SIGNED_IN)  # an older run signed in
        self.log("20261208_075157", self._FAILED)     # the newest could not
        r = self.row()
        self.assertEqual(r.status, "FAIL", r.detail)
        self.assertIn("agy is signed out (a print-mode call could not sign in at 2026-12-08 07:51)", r.detail)
        self.assertIn("run `agy` in a terminal", r.detail)
        self.assertTrue(r.owner)

    def test_an_interactive_sign_in_since_the_failure_is_a_warn(self):
        self.log("20261208_075157", self._FAILED)
        self.log("20261208_075252", self._SESSION)
        r = self.row()
        self.assertEqual(r.status, "WARN", r.detail)
        self.assertIn("signed in at 2026-12-08 07:52 since", r.detail)

    def test_startup_noise_alone_says_nothing(self):
        # "not logged into Antigravity" is logged at startup even on runs that sign in.
        self.log("20261208_075252", self._SESSION.splitlines()[0] + "\n")
        r = self.row(installed=("agy",))
        self.assertEqual(r.status, "UNVERIFIED", r.detail)
        self.assertIn("no print-mode call", r.detail)

    def test_a_signed_out_claude_cli_fails_with_the_fix(self):
        self.log("20261208_075317", self._SIGNED_IN)
        r = self.row(self.claude({"loggedIn": False}))
        self.assertEqual(r.status, "FAIL", r.detail)
        self.assertIn("the claude CLI is signed out: run `claude` in a terminal, then `/login`", r.detail)

    def test_a_claude_sign_in_about_to_expire_warns_and_an_expired_one_fails(self):
        self.log("20261208_075317", self._SIGNED_IN)
        now = time.mktime((2026, 12, 8, 8, 0, 0, 0, 0, -1))
        soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + 3600))
        r = self.row(self.claude({"loggedIn": True, "loginExpiresAt": soon}), now=now)
        self.assertEqual(r.status, "WARN", r.detail)
        r = self.row(self.claude({"loggedIn": True, "loginExpiresAt": "2026-12-01T00:00:00Z"}), now=now)
        self.assertEqual(r.status, "FAIL", r.detail)
        self.assertIn("expired on 2026-12-01", r.detail)

    def test_an_unreadable_status_or_missing_clis_are_unverified(self):
        r = self.row(self.claude("not json"), installed=("claude",))
        self.assertEqual(r.status, "UNVERIFIED", r.detail)
        self.assertIn("agy: not installed", r.detail)

        def hangs(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
        r = self.row(hangs, installed=("claude",))
        self.assertEqual(r.status, "UNVERIFIED", r.detail)
        r = self.row(installed=())
        self.assertEqual(r.status, "UNVERIFIED", r.detail)

    def test_the_row_is_in_the_inventory(self):
        rows = {c.name for c in md.run_inventory(md.repo_root())}
        self.assertIn("cross-review-logins", rows)


class DreamingBacklogRow(unittest.TestCase):
    """Task 227: the doctor says when the dreaming run is behind, as a WARN and never a FAIL."""

    def engine(self, *recs):
        d = Path(tempfile.mkdtemp(prefix="doctor-backlog-"))
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        if recs:
            (d / "dreaming-budget").mkdir()
            (d / "dreaming-budget" / "backlog.jsonl").write_text(
                "".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
        return d

    def rec(self, day, waiting=0, oldest=0.0, deferred=0):
        return {"day": day, "waiting": waiting, "oldest_days": oldest, "deferred": deferred,
                "budget_pct": 10.0, "week": {"gemini-weekly": {"pct": 9.6}}}

    def test_no_record_yet_is_unverified(self):
        self.assertEqual(md.check_dreaming_backlog(engine_dir=self.engine()).status, "UNVERIFIED")

    def test_keeping_up_is_ok(self):
        row = md.check_dreaming_backlog(engine_dir=self.engine(self.rec("2026-12-10", 3, 1.0)))
        self.assertEqual(row.status, "OK")
        self.assertIn("3 slice(s) waiting", row.detail)

    def test_behind_is_a_warn_with_the_morning_notes_words_never_a_fail(self):
        row = md.check_dreaming_backlog(engine_dir=self.engine(self.rec("2026-12-10", 86, 4.0, deferred=12)))
        self.assertEqual(row.status, "WARN")
        self.assertIn("Dreaming is falling behind: 86 slices waiting, the oldest 4 days; "
                      "this week used 9.6% of the 10% budget", row.detail)
        self.assertIn("dreaming.quota_week_pct", row.detail)

    def test_the_row_is_in_the_inventory(self):
        names = [c.name for c in md.run_inventory()]
        self.assertIn("dreaming-backlog", names)


class AntigravityDigestsRow(unittest.TestCase):
    """Task 235: the job stays green when only its Antigravity half fails, so this row says it."""

    def engine(self, *recs):
        d = Path(tempfile.mkdtemp(prefix="doctor-agy-"))
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        (d / "lesson-compile").mkdir()
        (d / "lesson-compile" / "runs.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
        return d

    def rec(self, day, error="", digests=0):
        return {"at": f"{day}T10:00:00+00:00", "backlog": {"day": day}, "agy_error": error, "agy_digests": digests}

    def test_nothing_tried_yet_is_unverified_and_never_ok(self):
        self.assertEqual(md.check_antigravity_digests(engine_dir=self.engine()).status, "UNVERIFIED")
        self.assertEqual(md.check_antigravity_digests(engine_dir=self.engine(self.rec("2026-12-10"))).status,
                         "UNVERIFIED")

    def test_a_streak_is_a_warn_with_its_length_and_reason(self):
        row = md.check_antigravity_digests(engine_dir=self.engine(
            self.rec("2026-12-18", digests=2), self.rec("2026-12-19", "no model"), self.rec("2026-12-20", "no model")))
        self.assertEqual((row.status, row.detail), ("WARN", "failed 2 nights in a row since 2026-12-19: no model"))

    def test_a_digest_ends_it(self):
        row = md.check_antigravity_digests(engine_dir=self.engine(
            self.rec("2026-12-20", "no model"), self.rec("2026-12-21", digests=13)))
        self.assertEqual((row.status, row.detail), ("OK", "last digested on 2026-12-21"))

    def test_the_row_is_in_the_inventory(self):
        self.assertIn("antigravity-digests", [c.name for c in md.run_inventory()])


class MemoryReachedModelRow(unittest.TestCase):
    """Task 230: did memory reach the model over the last 24 hours."""

    NOW = 1_800_000_000.0

    def file(self, *rows):
        d = Path(tempfile.mkdtemp(prefix="doctor-delivery-"))
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        f = d / "hook-delivery.jsonl"
        if rows:
            f.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return f

    def row(self, hook, session, chars, injected, cut=False, ago=600, host="claude-code"):
        return {"host": host, "ts": self.NOW - ago, "hook": hook, "session": session, "chars": chars,
                "injected": injected, "cut": cut, "over": chars > (49_309 if host == "antigravity" else 10_000)}

    def test_a_counter_never_written_is_unverified_not_ok(self):
        row, = md.check_memory_reached_model(file=self.file(), now=self.NOW)
        self.assertEqual(row.status, "UNVERIFIED")
        self.assertIn("no hook-delivery record yet", row.detail)

    def test_a_healthy_day_is_ok_with_the_counts(self):
        f = self.file(self.row("session-start", "a", 6000, 4), self.row("prompt-submit", "a", 800, 3))
        row, = md.check_memory_reached_model(file=f, now=self.NOW)
        self.assertEqual(row.status, "OK")
        self.assertIn("1 session(s)", row.detail)
        self.assertIn("7 injection(s) sent", row.detail)

    def test_a_cut_output_is_a_warn_and_never_a_fail(self):
        f = self.file(self.row("session-start", "a", 9000, 4, cut=True))
        row, = md.check_memory_reached_model(file=f, now=self.NOW)
        self.assertEqual(row.status, "WARN")
        self.assertIn("cut to fit", row.detail)

    def test_output_over_the_hosts_limit_is_a_warn(self):
        row, = md.check_memory_reached_model(
            file=self.file(self.row("prompt-submit", "a", 10_400, 5)), now=self.NOW)
        self.assertEqual(row.status, "WARN")
        self.assertIn("10,000", row.detail)

    def test_sessions_with_no_memory_are_a_warn(self):
        f = self.file(self.row("session-start", "a", 0, 0), self.row("prompt-submit", "a", 0, 0))
        row, = md.check_memory_reached_model(file=f, now=self.NOW)
        self.assertEqual(row.status, "WARN")
        self.assertIn("no memory reached any session", row.detail)

    def test_rows_older_than_a_day_are_not_graded(self):
        f = self.file(self.row("session-start", "a", 9000, 4, cut=True, ago=2 * 86400))
        self.assertEqual(md.check_memory_reached_model(file=f, now=self.NOW)[0].status, "UNVERIFIED")

    def test_each_host_has_its_own_row(self):
        old = self.row("prompt-submit", "c", 700, 2)
        del old["host"]
        f = self.file(self.row("session-start", "a", 6000, 4), old,
                      self.row("session-start", "b", 30_000, 3, cut=True, host="antigravity"))
        rows = md.check_memory_reached_model(file=f, now=self.NOW)
        self.assertEqual([(r.name, r.status) for r in rows], [
            ("memory-reached-model:antigravity", "WARN"), ("memory-reached-model:claude-code", "OK"),
            ("memory-reached-model:unknown", "OK")])
        self.assertIn("40,000-character clamp; 0 over the host's 49,309-character limit", rows[0].detail)
        self.assertIn("9,000-character clamp; 0 over the host's 10,000-character limit", rows[1].detail)


class CrossReviewFallbackRateRow(unittest.TestCase):
    """Task 230: how often cross-review fell back, against task 225's 21 of 38."""

    NOW = 1_800_000_000.0

    def repo(self, degraded, clean):
        root = Path(tempfile.mkdtemp(prefix="doctor-loops-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        (root / ".harness").mkdir()
        for i in range(degraded + clean):
            f = root / ".harness" / f"loop-{i}.json"
            f.write_text('{"x": "CROSS-REVIEW-DEGRADED: agy timed out"}' if i < degraded else "{}",
                         encoding="utf-8")
            os.utime(f, (self.NOW - 3600, self.NOW - 3600))
        return [("r", root)]

    def test_a_low_rate_is_ok_and_names_its_threshold(self):
        row = md.check_cross_review_fallback_rate(repos=self.repo(1, 9), projects_dir=None, now=self.NOW)
        self.assertEqual(row.status, "OK")
        self.assertIn("1 of the newest 10", row.detail)
        self.assertIn("21 of 38", row.detail)

    def test_a_rate_at_the_baseline_is_a_warn(self):
        row = md.check_cross_review_fallback_rate(repos=self.repo(6, 4), projects_dir=None, now=self.NOW)
        self.assertEqual(row.status, "WARN")
        self.assertIn("pre-fix baseline", row.detail)

    def test_no_records_is_unverified(self):
        row = md.check_cross_review_fallback_rate(repos=self.repo(0, 0), projects_dir=None, now=self.NOW)
        self.assertEqual(row.status, "UNVERIFIED")


class UnpricedModelsRow(unittest.TestCase):
    """Task 241: a model with no price counts as $0, and nothing said so."""

    NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc).timestamp()

    def telemetry(self, *events):
        root = Path(tempfile.mkdtemp(prefix="doctor-prices-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        if events:
            (root / "events-202612.jsonl").write_text(
                "".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        return root

    @staticmethod
    def event(model, session="s1", ts="2026-12-22T10:00:00Z", tokens=1000, cost=0.0):
        return {"event": "session-cost", "ts": ts, "model": model, "session_id": session, "cost_usd": cost,
                "tokens_by_kind": {"input": tokens, "cache_write": 0, "cache_read": 0, "output": 0}}

    def row(self, root, *priced):
        analyzer = mock.Mock(cost_usd_or_none=lambda usage, model: 1.0 if model in priced else None)
        return md.check_unpriced_models(telemetry_root=root, analyzer=analyzer, now=self.NOW)

    def test_every_model_priced_is_ok(self):
        row = self.row(self.telemetry(self.event("a"), self.event("b", "s2")), "a", "b")
        self.assertEqual((row.name, row.status), ("unpriced-models", "OK"))
        self.assertIn("all 2 model(s)", row.detail)

    def test_a_model_with_no_price_is_a_warn_that_names_it(self):
        row = self.row(self.telemetry(self.event("a"), self.event("new", "s2", tokens=400),
                                      self.event("new", "s2", ts="2026-12-22T11:00:00Z"),
                                      self.event("new", "s3")), "a")
        self.assertEqual(row.status, "WARN")
        # Each snapshot is a running total, so only a session's latest counts.
        self.assertIn("no price for new (2,000 tokens, 2 sessions)", row.detail)

    def test_a_price_that_was_removed_is_a_warn_though_the_events_have_a_cost(self):
        root = self.telemetry(self.event("a", cost=3.0))
        self.assertEqual(self.row(root, "a").status, "OK")
        self.assertEqual(self.row(root).status, "WARN")

    def test_synthetic_and_empty_messages_are_never_named(self):
        row = self.row(self.telemetry(self.event("<synthetic>"), self.event("idle", "s2", tokens=0),
                                      self.event("a", "s3")), "a")
        self.assertEqual(row.status, "OK")
        self.assertIn("all 1 model(s)", row.detail)

    def test_a_model_not_used_in_thirty_days_is_left_out(self):
        row = self.row(self.telemetry(self.event("old", ts="2026-11-01T10:00:00Z")))
        self.assertEqual(row.status, "OK")
        self.assertIn("no model use recorded", row.detail)

    def test_an_event_log_that_cannot_be_read_is_unverified(self):
        root = self.telemetry(self.event("a"))
        (root / "events-202611.jsonl").mkdir()  # opening a directory raises OSError
        row = self.row(root, "a")
        self.assertEqual(row.status, "UNVERIFIED")
        self.assertIn("did not read", row.detail)

    def test_no_event_log_or_no_plugin_is_unverified(self):
        self.assertEqual(self.row(self.telemetry()).status, "UNVERIFIED")
        from runner import aggregator
        with mock.patch.object(aggregator, "load_analyzer_module", return_value=None):
            row = md.check_unpriced_models(telemetry_root=self.telemetry(self.event("a")), now=self.NOW)
        self.assertEqual(row.status, "UNVERIFIED")
        self.assertIn("tokens", row.detail)

    def test_the_inventory_carries_the_row(self):
        self.assertIn("unpriced-models", {c.name for c in md.run_inventory(md.repo_root())})


class ModelReleaseWatchRow(unittest.TestCase):
    """Task 230: an unreadable model source is an UNVERIFIED row, never a failure."""

    NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc).timestamp()

    def state(self, **status):
        d = Path(tempfile.mkdtemp(prefix="doctor-mrw-"))
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        if status:
            at = "2026-12-12T06:00:00+00:00"
            body = {p: {"ok": True, "error": "", "at": at} for p in ("claude", "gemini")}
            for p, v in status.items():
                body[p].update(v)
            (d / "status.json").write_text(json.dumps(body), encoding="utf-8")
            (d / "seen.json").write_text(json.dumps({"version": 1, "providers": {
                "claude": {"models": {"claude-opus-5-5": {}, "claude-fable-5-2": {}}},
                "gemini": {"models": {"gemini-4-neon": {}}}}}), encoding="utf-8")
        return d

    def test_never_run_is_unverified(self):
        row = md.check_model_release_watch(state_dir=self.state(), now=self.NOW)
        self.assertEqual(row.status, "UNVERIFIED")
        self.assertIn("has not run yet", row.detail)

    def test_both_sources_read_is_ok(self):
        row = md.check_model_release_watch(state_dir=self.state(claude={}), now=self.NOW)
        self.assertEqual(row.status, "OK")
        self.assertIn("2 claude, 1 gemini models known", row.detail)

    def pins(self, d, **pin):
        status = json.loads((d / "status.json").read_text(encoding="utf-8"))
        status["pins"] = {"ok": True, "error": "", "checks": [
            {"use": "wording reviews", "families": ["Gemini Helium", "Gemini Hydrogen"], "effort": "High", "unserved": [],
             **pin}]}
        (d / "status.json").write_text(json.dumps(status), encoding="utf-8")

    def test_a_preference_with_nothing_served_is_a_warn(self):
        d = self.state(claude={})
        self.pins(d, state="missing", using="")
        row = md.check_model_release_watch(state_dir=d, now=self.NOW)
        self.assertEqual(row.status, "WARN")
        self.assertIn("agy serves no Gemini Helium (High) or Gemini Hydrogen (High)", row.detail)

    def test_a_fallback_and_a_recent_removal_are_named_and_stay_ok(self):
        d = self.state(claude={})
        self.pins(d, state="fallback", using="Gemini Hydrogen (High)", unserved=["Gemini Helium"])
        seen = json.loads((d / "seen.json").read_text(encoding="utf-8"))
        def left(name, day):
            return {"": {"name": name, "key": name.lower().replace(" ", "-"), "first_seen": "2026-11-01", "removed": day}}
        seen["providers"]["gemini"].update(last={}, lineup={
            "gemini neon": {"4": {"name": "Gemini Neon", "key": "gemini-4-neon", "first_seen": "2026-11-01"}},
            "gemini helium": left("Gemini Helium", "2026-12-08"), "gemini old": left("Gemini Old", "2026-12-01")})
        (d / "seen.json").write_text(json.dumps(seen), encoding="utf-8")
        row = md.check_model_release_watch(state_dir=d, now=self.NOW)
        self.assertEqual(row.status, "OK")
        self.assertIn("wording reviews use Gemini Hydrogen (High) instead", row.detail)
        self.assertIn("Gemini Helium is no longer listed (gone 2026-12-08); asked for by wording reviews", row.detail)
        self.assertNotIn("Gemini Old", row.detail)
        self.assertIn("1 gemini models known", row.detail)      # the two that left are not counted

    def test_an_unreadable_source_does_not_hide_a_missing_preference_or_a_removal(self):
        page_down = {"claude": {"ok": False, "error": "the page did not load"}}
        flood = {"claude": {}, "gemini": {"ok": True, "error": "9 models gone at once"}}
        for sources, why in ((page_down, "the page did not load"), (flood, "9 models gone at once")):
            with self.subTest(why=why):
                d = self.state(**sources)
                (d / "seen.json").write_text(json.dumps({"providers": {"gemini": {"models": {}, "last": {}, "lineup": {
                    "gemini old": {"": {"name": "Gemini Old", "key": "gemini-old", "removed": "2026-12-08"}}}}}}),
                    encoding="utf-8")
                for state, using, want in (("missing", "", "WARN"), ("ok", "Gemini Helium (High)", "UNVERIFIED")):
                    self.pins(d, state=state, using=using)
                    row = md.check_model_release_watch(state_dir=d, now=self.NOW)
                    self.assertEqual(row.status, want)
                    self.assertIn(why, row.detail)
                    self.assertIn("Gemini Old is no longer listed", row.detail)
                    self.assertEqual("agy serves no Gemini Helium (High)" in row.detail, want == "WARN")

    def lacks(self, d, *behind, needs=None, error=""):
        """What the check found about Claude releases (task 244)."""
        status = json.loads((d / "status.json").read_text(encoding="utf-8"))
        status["claude_code"] = {"ok": not error, "error": error,
                                 "needs": needs or {}, "behind": [{"what": w, "line": l} for w, l in behind]}
        (d / "status.json").write_text(json.dumps(status), encoding="utf-8")

    def test_a_new_model_with_no_table_row_is_a_warn_and_an_old_claude_is_the_other_rows(self):
        d = self.state(claude={})
        self.lacks(d, ("price", "X has no price"), ("routing", "X has no routing row"), ("claude", "X needs claude 9"))
        row = md.check_model_release_watch(state_dir=d, now=self.NOW)
        self.assertEqual((row.status, row.detail), ("WARN", "X has no price; X has no routing row"))
        self.lacks(d, ("claude", "X needs claude 9"))
        self.assertEqual(md.check_model_release_watch(state_dir=d, now=self.NOW).status, "OK")

    def test_a_table_that_did_not_read_is_unverified_and_named_beside_a_warn(self):
        d = self.state(claude={})
        for behind, want in (((), "UNVERIFIED"), ((("routing", "X has no routing row"),), "WARN")):
            self.lacks(d, *behind, error="pricing.py did not load")
            row = md.check_model_release_watch(state_dir=d, now=self.NOW)
            self.assertEqual(row.status, want)
            self.assertIn("pricing.py did not load", row.detail)

    NEEDS = {"claude-opus-5-6": "2.1.354", "claude-sonnet-5-6": "2.1.354", "claude-fable-5-2": "2.1.99"}

    def runner_row(self, d, installed, why=""):
        return md.check_runner_claude_version(state_dir=d, claude=lambda: (installed, why))

    def test_the_runners_claude_is_compared_with_the_newest_models_need(self):
        d = self.state(claude={})
        self.lacks(d, needs=self.NEEDS)
        row = self.runner_row(d, "2.1.339")
        self.assertEqual(row.status, "WARN")
        self.assertIn("claude 2.1.339; Claude Opus 5.6 and Claude Sonnet 5.6 need 2.1.354 or later", row.detail)
        for new_enough in ("2.1.354", "2.1.1000", "2.2.0"):
            self.assertEqual(self.runner_row(d, new_enough).status, "OK")

    def test_a_version_that_cannot_be_read_on_either_side_is_unverified(self):
        d = self.state(claude={})
        row = self.runner_row(d, "2.1.339")
        self.assertEqual(row.status, "UNVERIFIED")
        self.assertIn("has not been read", row.detail)
        self.lacks(d, needs=self.NEEDS)
        row = self.runner_row(d, "", "no `claude` on the runner's PATH")
        self.assertEqual((row.status, row.detail), ("UNVERIFIED", "no `claude` on the runner's PATH"))
        for damaged in ("x", {"needs": ["x"], "behind": 7}, {"needs": {"a": "new"}, "behind": [{"what": 1}]}):
            with self.subTest(damaged=damaged):
                (d / "status.json").write_text(json.dumps({"claude_code": damaged}), encoding="utf-8")
                self.assertEqual(self.runner_row(d, "2.1.339").status, "UNVERIFIED")
                self.assertIn(md.check_model_release_watch(state_dir=d, now=self.NOW).status, ("OK", "UNVERIFIED"))

    def test_damaged_state_is_a_row_and_never_raises(self):
        for seen, pins in ((None, "x"), ({}, {"checks": [{"families": ["A"]}]}), ({"removed": 7}, {"checks": "x"})):
            with self.subTest(seen=seen, pins=pins):
                d = self.state(claude={})
                status = json.loads((d / "status.json").read_text(encoding="utf-8"))
                (d / "status.json").write_text(json.dumps({**status, "pins": pins}), encoding="utf-8")
                (d / "seen.json").write_text(json.dumps({"providers": {"gemini": {
                    "models": {"a": seen}, "lineup": {"a": {"x": seen}}, "last": pins}}}),
                                             encoding="utf-8")
                self.assertIn(md.check_model_release_watch(state_dir=d, now=self.NOW).status, ("OK", "UNVERIFIED"))

    def test_an_unreadable_claude_page_is_unverified_and_says_which(self):
        d = self.state(claude={"ok": False, "error": "no 'Claude API ID' row in the models overview page"})
        row = md.check_model_release_watch(state_dir=d, now=self.NOW)
        self.assertEqual(row.status, "UNVERIFIED")
        self.assertIn("claude: no 'Claude API ID' row", row.detail)
        self.assertIn("would go unnoticed", row.detail)

    def test_a_missing_agy_is_unverified(self):
        d = self.state(gemini={"ok": False, "error": "agy is not installed"})
        self.assertEqual(md.check_model_release_watch(state_dir=d, now=self.NOW).status, "UNVERIFIED")

    def test_a_check_that_stopped_running_is_unverified(self):
        later = self.NOW + 5 * 86400
        row = md.check_model_release_watch(state_dir=self.state(claude={}), now=later)
        self.assertEqual(row.status, "UNVERIFIED")
        self.assertIn("5 days ago", row.detail)

    def test_the_rows_are_in_the_inventory_and_the_job_is_listed_as_shipped(self):
        names = [c.name for c in md.run_inventory()]
        # One row for each host seen, so the name goes on: `memory-reached-model:claude-code`.
        self.assertTrue([n for n in names if n.startswith("memory-reached-model")], names)
        for n in ("cross-review-fallback-rate", "model-release-watch", "runner-claude-version"):
            self.assertIn(n, names)
        self.assertIn("model-release-watch", md.job_names(md.repo_root()))


if __name__ == "__main__":
    unittest.main()
