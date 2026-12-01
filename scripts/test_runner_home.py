#!/usr/bin/env python3
"""The runner home and the move out of the clone (scripts/runner/home.py, task 209).

Run: python3 scripts/test_runner_home.py
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

from runner import cli, cycle, home, manifest, state  # noqa: E402

NOW = 1_800_000_000.0
_POSIX = unittest.skipIf(os.name == "nt", "job commands are POSIX shell, and the move is agentm-runner.sh's")

_JOBS = {
    "capture.yaml": "schedule: hourly\nlookback: 6h\ncommand: python3 ../harness/skills/memory/scripts/x.py\n"
                    "dry_run: false\n",
    "weekly.yaml": "# reads {clone}/scripts/health\nschedule: weekly\nlookback: 14d\n"
                   "command: >-\n  python3 {clone}/scripts/health/x.py\n  --vault \"$MEMORY_ROOT\"\n"
                   "dry_run: false\ntier: T2\nwindow: '02:00-06:00'\norder: 3\nbudget:\n  tokens: 9\n",
    "shepherd.yaml": "schedule: daily\nlookback: 3d\n"
                     "command: \"python3 ~/Antigravity/crickets/x.py --project-root {clone}\"\ndry_run: false\n",
    "docs.yaml": "schedule: daily\nlookback: 3d\ncommand: python3 docs.py --repo ..\nenabled: false\n",
    "broken.yaml": "schedule: daily\n",
}


class _Scratch(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="agentm-runner-home-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        self.home = self.root / "home"
        self.clone = self.home / "Antigravity" / "agentm"
        (self.clone / ".harness" / "jobs").mkdir(parents=True)
        env = {k: v for k, v in os.environ.items()
               if k not in ("AGENTM_RUNNER_HOME", "XDG_CACHE_HOME", "AGENTM_INSTALL_PREFIX")}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home))
        for p in (mock.patch.dict(os.environ, env, clear=True),
                  mock.patch.object(Path, "home", return_value=self.home)):
            p.start()
            self.addCleanup(p.stop)
        self.old_state = self.home / ".cache" / "agentm" / "runner"
        self.new = self.home / ".agentm" / "runner"

    def seed(self, spelled: str | None = None) -> None:
        for name, text in _JOBS.items():
            (self.clone / ".harness" / "jobs" / name).write_text(
                text.format(clone=spelled or self.clone), encoding="utf-8")
        (self.clone / ".harness" / "budget.yaml").write_text("daily_usd_ceiling: 7\n", encoding="utf-8")
        for name, ago in (("capture", 600), ("weekly", 5 * 86400), ("shepherd", 3600)):
            state.mark_done(name, now=NOW - ago, state_root=self.old_state)
        (self.old_state / "capture.watchdog.json").write_text('{"rung": "healthy"}', encoding="utf-8")
        (self.old_state / "last-cycle.json").write_text(json.dumps({"at": NOW - 600}), encoding="utf-8")
        (self.old_state / "digest.jsonl").write_text("{}\n", encoding="utf-8")

    def moved(self) -> None:
        for d in ("jobs", "state"):
            (self.new / d).mkdir(parents=True)

    def files(self, root: Path) -> dict:
        return {str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in sorted(root.rglob("*")) if p.is_file()}


class TestWhere(_Scratch):
    def test_before_the_move_everything_is_where_it_was(self) -> None:
        self.assertEqual(home.jobs_dir(self.clone), self.clone / ".harness" / "jobs")
        self.assertEqual(home.budget_dir(self.clone), self.clone / ".harness")
        self.assertEqual(state.default_state_root(), self.old_state)

    def test_half_a_runner_home_is_not_in_use(self) -> None:
        (self.new / "state").mkdir(parents=True)
        self.assertEqual(state.default_state_root(), self.old_state)
        (self.new / "state").rmdir()
        (self.new / "jobs").mkdir()  # a job copied in by hand, before the move
        self.assertEqual(state.default_state_root(), self.old_state)
        self.assertEqual(home.jobs_dir(self.clone), self.clone / ".harness" / "jobs")
        with self.assertRaisesRegex(home.MigrationError, "nothing has moved here"):
            home.migrate(self.clone)

    def test_after_the_move_everything_is_in_the_runner_home(self) -> None:
        self.moved()
        self.assertEqual(home.jobs_dir(self.clone), self.new / "jobs")
        self.assertEqual(home.budget_dir(self.clone), self.new)
        self.assertEqual(state.default_state_root(), self.new / "state")
        # The cache root no longer decides once the machine has moved.
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.root / "xdg")}):
            self.assertEqual(state.default_state_root(), self.new / "state")

    def test_the_variable_names_the_home(self) -> None:
        with mock.patch.dict(os.environ, {"AGENTM_RUNNER_HOME": str(self.root / "r")}):
            self.assertEqual(home.jobs_dir(self.clone), self.root / "r" / "jobs")
            self.assertEqual(state.default_state_root(), self.root / "r" / "state")


@_POSIX
class TestRewrite(_Scratch):
    def test_engine_code_becomes_the_tree_the_runner_runs(self) -> None:
        for spelled in (str(self.clone), "~/Antigravity/agentm", "$HOME/Antigravity/agentm",
                        "${HOME}/Antigravity/agentm"):
            for d in ("scripts", "harness", "templates", "adapters"):
                with self.subTest(spelled=spelled, d=d):
                    self.assertEqual(home.rewrite_command(f"python3 {spelled}/{d}/x.py -v", self.clone),
                                     f"python3 $AGENTM_ROOT/{d}/x.py -v")

    def test_the_clone_as_an_input_is_left(self) -> None:
        for cmd in ("x --project-root ~/Antigravity/agentm --age 3", "x ~/Antigravity/agentm/wiki",
                    "python3 ~/Antigravity/crickets/scripts/x.py", "python3 ~/Antigravity/agentm-old/scripts/x.py",
                    "python3 ../harness/x.py", "$HOME/.local/bin/agentmd enrich", "x ../.."):
            with self.subTest(cmd=cmd):
                self.assertEqual(home.rewrite_command(cmd, self.clone), cmd)

    def test_a_clone_path_is_quoted_for_the_shell(self) -> None:
        self.assertEqual(home.rewrite_command("x --repo ..", Path("/a b/agentm")), "x --repo '/a b/agentm'")

    def test_a_bare_dotdot_is_the_clone(self) -> None:
        self.assertEqual(home.rewrite_command("python3 docs.py --repo ..", self.clone),
                         f"python3 docs.py --repo {self.clone}")


class TestMigrate(_Scratch):
    @_POSIX
    def test_same_jobs_same_history_and_the_old_folder_untouched(self) -> None:
        self.seed()
        old = self.files(self.clone), self.files(self.old_state)
        before, refused = manifest.load_manifests_lenient(home.jobs_dir(self.clone))
        due = {j.name: cycle.is_due(j, now=NOW, state_root=None) for j in before}
        marks = {j.name: state.read_marker(j.name) for j in before}
        ceiling = cycle._read_daily_ceiling(home.budget_dir(self.clone))

        r = home.migrate(self.clone)

        self.assertEqual((self.files(self.clone), self.files(self.old_state)), old)
        after, refused_after = manifest.load_manifests_lenient(home.jobs_dir(self.clone))
        self.assertEqual(home.jobs_dir(self.clone), self.new / "jobs")
        self.assertEqual([j.name for j in after], [j.name for j in before])
        self.assertEqual([x.path.name for x in refused_after], [x.path.name for x in refused])
        for a, b in zip(after, before):
            self.assertEqual((a.schedule, a.lookback, a.tier, a.window, a.order, a.enabled, a.dry_run, a.budget_tokens),
                             (b.schedule, b.lookback, b.tier, b.window, b.order, b.enabled, b.dry_run, b.budget_tokens))
        self.assertEqual({j.name: state.read_marker(j.name) for j in after}, marks)
        self.assertEqual({j.name: cycle.is_due(j, now=NOW, state_root=None) for j in after}, due)
        self.assertFalse(due["capture"][0], "a job that ran ten minutes ago is not due again")
        self.assertEqual(cycle._read_daily_ceiling(home.budget_dir(self.clone)), ceiling)
        self.assertTrue((self.new / "state" / "capture.watchdog.json").is_file())
        self.assertTrue((self.new / "state" / "digest.jsonl").is_file())

        commands = {j.name: j.command for j in after}
        self.assertEqual(commands["weekly"], 'python3 $AGENTM_ROOT/scripts/health/x.py --vault "$MEMORY_ROOT"')
        self.assertEqual(commands["docs"], f"python3 docs.py --repo {self.clone}")
        self.assertIn(f"# reads {self.clone}/scripts/health", (self.new / "jobs" / "weekly.yaml").read_text())
        self.assertEqual(r["rewritten"], ["docs.yaml", "weekly.yaml"])
        self.assertEqual(r["names_clone"], ["docs.yaml", "shepherd.yaml"])

    def test_a_second_run_changes_nothing(self) -> None:
        self.seed()
        home.migrate(self.clone)
        first = self.files(self.new)
        r = home.migrate(self.clone)
        self.assertTrue(r["already"])
        self.assertEqual(r["state"], [])
        self.assertEqual(self.files(self.new), first)

    def test_no_job_is_due_twice_after_the_move(self) -> None:
        """A real cycle before the move and one after it: each job runs once."""
        ran = self.root / "ran"
        for n in ("a", "b"):
            (self.clone / ".harness" / "jobs" / f"{n}.yaml").write_text(
                f"schedule: daily\nlookback: 3d\ncommand: echo {n} >> {ran.as_posix()}\ndry_run: false\n",
                encoding="utf-8")
        cycle.run_cycle(home.jobs_dir(self.clone), now=NOW)
        home.migrate(self.clone)
        cycle.run_cycle(home.jobs_dir(self.clone), now=NOW + 60)
        self.assertEqual(sorted(ran.read_text().split()), ["a", "b"])

    def test_refuses_while_a_cycle_is_running(self) -> None:
        self.seed()
        state.mark_start("weekly", now=NOW - 10, state_root=self.old_state)
        with self.assertRaisesRegex(home.MigrationError, "weekly"):
            home.migrate(self.clone)
        self.assertFalse((self.new / "jobs").exists())
        # A start older than the last finished cycle is a crash, not a cycle.
        (self.old_state / "last-cycle.json").write_text(json.dumps({"at": NOW}), encoding="utf-8")
        home.migrate(self.clone)
        self.assertTrue((self.new / "jobs").is_dir())

    def test_an_interrupted_move_leaves_the_old_setup_in_use(self) -> None:
        self.seed()
        with mock.patch.object(home.os, "rename", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                home.migrate(self.clone)
        self.assertEqual(home.jobs_dir(self.clone), self.clone / ".harness" / "jobs")
        self.assertEqual([p.name for p in self.new.iterdir() if p.name.startswith(".jobs")], [])
        home.migrate(self.clone)
        self.assertEqual(len(list((self.new / "jobs").iterdir())), len(_JOBS))

    def test_a_later_run_brings_newer_old_state_and_never_older(self) -> None:
        self.seed()
        home.migrate(self.clone)
        state.mark_done("capture", now=NOW + 50, state_root=self.old_state)
        os.utime(self.old_state / "capture.json", ns=(2**62, 2**62 // 10**9 * 10**9))
        (self.old_state / "last-cycle.json").write_text(json.dumps({"at": NOW + 50}), encoding="utf-8")
        os.utime(self.old_state / "last-cycle.json", ns=(2**62, 2**62 // 10**9 * 10**9))
        state.mark_done("weekly", now=NOW + 60)  # the new home moves on by itself
        (self.old_state / "digest.jsonl").write_text("old\n", encoding="utf-8")
        os.utime(self.old_state / "digest.jsonl", ns=(2**62, 2**62 // 10**9 * 10**9))
        self.assertEqual(home.migrate(self.clone)["state"], ["capture.json", "last-cycle.json"])
        self.assertEqual(state.read_marker("capture")["last_run"], NOW + 50)
        self.assertEqual(state.read_marker("weekly")["last_run"], NOW + 60)

    def test_a_manifest_that_would_change_stops_the_move(self) -> None:
        self.seed()
        real = manifest._load_one
        with mock.patch.object(home.manifest_mod, "_load_one",
                               side_effect=lambda p: real(p) if ".jobs." not in str(p)
                               else home.replace(real(p), tier="T2")):
            with self.assertRaisesRegex(home.MigrationError, "same job"):
                home.migrate(self.clone)
        self.assertFalse((self.new / "jobs").exists())

    def test_a_move_that_finds_no_jobs_is_refused_where_jobs_ran(self) -> None:
        self.seed()
        for clone in (None, self.root / "typo"):
            with self.assertRaisesRegex(home.MigrationError, "no jobs found"):
                home.migrate(clone)
        self.assertFalse((self.new / "jobs").exists())
        shutil.rmtree(self.old_state)
        with self.assertRaisesRegex(home.MigrationError, "no jobs found"):
            home.migrate(self.root / "typo")

    def test_check_says_what_the_move_would_and_writes_nothing(self) -> None:
        self.seed()
        home.migrate(self.clone, check=True)
        self.assertFalse(self.new.exists())
        state.mark_start("weekly", now=NOW, state_root=self.old_state)
        with self.assertRaises(home.MigrationError):
            home.migrate(self.clone, check=True)

    def test_a_cycle_between_two_jobs_is_running(self) -> None:
        self.seed()
        state.mark_done("weekly", now=NOW - 10, state_root=self.old_state)
        with self.assertRaisesRegex(home.MigrationError, "weekly"):
            home.migrate(self.clone)

    def test_a_machine_that_never_ran_a_job_gets_an_empty_home(self) -> None:
        r = home.migrate(None)
        self.assertEqual((r["jobs"], r["state"]), ([], []))
        self.assertEqual(state.default_state_root(), self.new / "state")


class TestCli(_Scratch):
    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    @_POSIX
    def test_migrate_reports_and_repeats(self) -> None:
        self.seed("~/Antigravity/agentm")
        rc, out, err = self.run_cli("migrate", "--from", str(self.clone))
        self.assertEqual(rc, 0, err)
        self.assertIn("5 job(s)", out)
        self.assertIn("weekly.yaml: its command no longer runs", out)
        self.assertIn("shepherd.yaml: still names the clone", out)
        rc, out, _ = self.run_cli("migrate", "--from", str(self.clone))
        self.assertEqual(rc, 0)
        self.assertIn("already in", out)

    def test_migrate_finds_the_recorded_clone(self) -> None:
        self.seed()
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / ".agentm-config.json").write_text(
            json.dumps({"source_clones": {"agentm": str(self.clone)}}), encoding="utf-8")
        with mock.patch.object(cli, "_REPO_ROOT", self.root / "release"):
            rc, out, err = self.run_cli("migrate")
        self.assertEqual(rc, 0, err)
        self.assertIn("5 job(s)", out)

    def test_migrate_finds_the_installers_folder(self) -> None:
        self.seed()
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / ".agentm-config.json").write_text(
            json.dumps({"source_clones": {}, "installer_source": str(self.clone / "install.sh")}), encoding="utf-8")
        with mock.patch.object(cli, "_REPO_ROOT", self.root / "release"):
            self.assertEqual(self.run_cli("migrate", "--check"), (0, "", ""))
            self.assertIn("5 job(s)", self.run_cli("migrate")[1])

    def test_migrate_says_why_it_refused(self) -> None:
        self.seed()
        state.mark_start("weekly", now=NOW, state_root=self.old_state)
        rc, out, err = self.run_cli("migrate", "--from", str(self.clone))
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("a cycle is running (weekly)", err)

    def test_run_reads_the_runner_home(self) -> None:
        self.moved()
        (self.new / "jobs" / "a.yaml").write_text(
            "schedule: daily\nlookback: 3d\ncommand: echo hi\ndry_run: false\n", encoding="utf-8")
        rc, out, err = self.run_cli("run")
        self.assertEqual(rc, 0, err)
        self.assertTrue((self.new / "state" / "a.json").is_file())
        self.assertTrue((self.new / "state" / "last-cycle.json").is_file())
        self.assertTrue((self.new / "state" / "digest.jsonl").is_file())
        self.assertFalse(self.old_state.exists())

    def test_a_named_home_without_jobs_is_refused(self) -> None:
        with mock.patch.dict(os.environ, {"AGENTM_RUNNER_HOME": str(self.root / "typo")}):
            rc, _, err = self.run_cli("run")
        self.assertEqual(rc, 3)
        self.assertIn("AGENTM_RUNNER_HOME", err)


@unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "bash")
class TestShell(_Scratch):
    """Through agentm-runner.sh, from a scratch HOME."""

    def sh(self, *argv: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(_HERE / "agentm-runner.sh"), *argv], capture_output=True, text=True,
                              env={**os.environ, "AGENTM_STATE_DIR": str(self.root / "engine"),
                                   "MEMORY_ROOT": str(self.root / "m"), "PYTHONDONTWRITEBYTECODE": "1",
                                   # A scratch HOME hides a user-site PyYAML.
                                   "PYTHONPATH": str(Path(yaml.__file__).parents[1])}, timeout=60)

    def test_a_job_sees_the_tree_it_runs_from(self) -> None:
        self.moved()
        (self.new / "jobs" / "a.yaml").write_text(
            f"schedule: daily\nlookback: 3d\ncommand: echo \"$AGENTM_ROOT $PWD\" > {self.root}/seen\ndry_run: false\n",
            encoding="utf-8")
        r = self.sh("run")
        self.assertEqual(r.returncode, 0, r.stderr)
        tree = os.path.realpath(_HERE.parent)
        self.assertEqual((self.root / "seen").read_text().split(), [tree, f"{tree}/scripts"])

    def test_health_and_resume_take_the_script(self) -> None:
        self.assertEqual(self.sh("health").returncode, 0)
        self.assertEqual(self.sh("resume", "a").returncode, 0)


if __name__ == "__main__":
    unittest.main()
