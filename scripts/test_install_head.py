#!/usr/bin/env python3
"""The clone is the installation, so its git state is a deployment state.

Hooks and skills are symlinked into this clone, which makes whatever commit it
has checked out the machine-wide live configuration. Nothing said so. On
2026-09-06 a session's first minute ran `git checkout main` here and landed on
a ref 38 commits behind; the live config regressed two days, and a survey read
a stale design and published a false finding from it.

Three parts, all tested here. `refresh_local_main` levels the branch after
every release so a stray checkout is harmless; `check_install_release` names
the release the hooks run (task 211: it replaced `check_install_head`, which
asked how the clone's HEAD stood, from when the clone was the installation);
and `check_install_binary` says when the Go half has not followed the Python
half.

Every fixture is a real git repository. The behaviour under test is entirely
about what git reports, and a mocked git would only prove the mock agrees with
itself.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "scripts"))
sys.path.insert(0, str(_REPO / "harness" / "skills" / "memory" / "scripts"))

import machinery_doctor as doctor_mod  # noqa: E402
import orchestration_phase as phase_mod  # noqa: E402


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                       text=True, check=True)
    return r.stdout.strip()


def commit(repo: Path, message: str) -> str:
    (repo / "f.txt").write_text(message, encoding="utf-8")
    git(repo, "add", "f.txt")
    git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def clone_pair(tmp: Path) -> "tuple[Path, Path]":
    """An origin and a clone of it, the shape the primary checkout has."""
    origin = tmp / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    commit(origin, "one")

    work = tmp / "work"
    subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True,
                   capture_output=True)
    return origin, work


class TheFastForward(unittest.TestCase):
    def test_it_levels_a_stale_local_main(self):
        with tempfile.TemporaryDirectory() as td:
            origin, work = clone_pair(Path(td))
            stale = git(work, "rev-parse", "refs/heads/main")
            commit(origin, "two")
            git(work, "fetch", "-q", "origin")
            # The primary is kept detached, which is why `main` goes stale
            # unnoticed: nothing is standing on it.
            git(work, "checkout", "-q", "--detach", "origin/main")
            self.assertEqual(git(work, "rev-parse", "refs/heads/main"), stale)

            out = phase_mod.refresh_local_main(work)

            self.assertEqual(out["status"], "fast-forwarded")
            self.assertEqual(git(work, "rev-parse", "refs/heads/main"),
                             git(work, "rev-parse", "refs/remotes/origin/main"))

    def test_a_checkout_of_main_is_then_harmless(self):
        # The whole point. Nothing here stops the checkout; it makes the
        # checkout land on the same tree the detached HEAD was on.
        with tempfile.TemporaryDirectory() as td:
            origin, work = clone_pair(Path(td))
            commit(origin, "two")
            git(work, "fetch", "-q", "origin")
            git(work, "checkout", "-q", "--detach", "origin/main")
            detached = git(work, "rev-parse", "HEAD")

            phase_mod.refresh_local_main(work)
            git(work, "checkout", "-q", "main")

            self.assertEqual(git(work, "rev-parse", "HEAD"), detached)

    def test_it_is_a_no_op_when_already_level(self):
        with tempfile.TemporaryDirectory() as td:
            _, work = clone_pair(Path(td))
            self.assertEqual(phase_mod.refresh_local_main(work)["status"],
                             "already-current")

    def test_it_refuses_to_discard_local_commits(self):
        # A `main` holding unpushed work is somebody's work, not staleness.
        with tempfile.TemporaryDirectory() as td:
            origin, work = clone_pair(Path(td))
            commit(origin, "remote-two")
            git(work, "fetch", "-q", "origin")
            git(work, "checkout", "-q", "main")
            mine = commit(work, "mine")
            git(work, "checkout", "-q", "--detach", "HEAD")

            out = phase_mod.refresh_local_main(work)

            self.assertEqual(out["status"], "diverged")
            self.assertEqual(git(work, "rev-parse", "refs/heads/main"), mine)

    def test_it_refuses_while_the_branch_is_checked_out(self):
        with tempfile.TemporaryDirectory() as td:
            origin, work = clone_pair(Path(td))
            commit(origin, "two")
            git(work, "fetch", "-q", "origin")
            git(work, "checkout", "-q", "main")

            self.assertEqual(phase_mod.refresh_local_main(work)["status"],
                             "checked-out")

    def test_a_worktree_holding_main_also_blocks_it(self):
        # The stranded-worktree state. Forcing the ref out from under a
        # worktree standing on it is not a refresh.
        with tempfile.TemporaryDirectory() as td:
            origin, work = clone_pair(Path(td))
            commit(origin, "two")
            git(work, "fetch", "-q", "origin")
            git(work, "checkout", "-q", "--detach", "origin/main")
            slot = Path(td) / "slot"
            git(work, "worktree", "add", "-q", str(slot), "main")

            self.assertEqual(phase_mod.refresh_local_main(work)["status"],
                             "checked-out")

    def test_dry_run_changes_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            origin, work = clone_pair(Path(td))
            stale = git(work, "rev-parse", "refs/heads/main")
            commit(origin, "two")
            git(work, "fetch", "-q", "origin")
            git(work, "checkout", "-q", "--detach", "origin/main")

            out = phase_mod.refresh_local_main(work, dry_run=True)

            self.assertEqual(out["status"], "dry-run")
            self.assertEqual(git(work, "rev-parse", "refs/heads/main"), stale)

    def test_a_repo_without_the_remote_branch_is_reported_not_crashed(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "solo"
            repo.mkdir()
            git(repo, "init", "-q", "-b", "main")
            commit(repo, "one")
            self.assertEqual(phase_mod.refresh_local_main(repo)["status"],
                             "no-remote-branch")


class TheDoctorsReleaseRow(unittest.TestCase):
    """Task 211: the row names the release the hooks run, read from its VERSION
    file the way the hooks find it — AGENTM_HOME, else the installed release."""

    def test_the_installed_release_is_named_with_its_commit(self):
        with tempfile.TemporaryDirectory() as td:
            current = Path(td) / ".local" / "share" / "agentm" / "current"
            current.mkdir(parents=True)
            (current / "VERSION").write_text("10.12.0\nee163c77aaaabbbbccccddddeeeeffff00001111\n")
            check = doctor_mod.check_install_release(env={}, home=Path(td))
        self.assertEqual(check.status, "OK")
        self.assertEqual(check.detail, f"10.12.0, built from ee163c77 — {current}")

    def test_no_release_installed_fails(self):
        with tempfile.TemporaryDirectory() as td:
            check = doctor_mod.check_install_release(env={}, home=Path(td))
        self.assertEqual(check.status, "FAIL")
        self.assertIn("no release installed", check.detail)

    def test_agentm_home_wins_and_a_working_copy_is_named_as_one(self):
        with tempfile.TemporaryDirectory() as td:
            check = doctor_mod.check_install_release(env={"AGENTM_HOME": str(_REPO)}, home=Path(td))
        self.assertEqual(check.status, "OK")
        self.assertIn("working copy named by AGENTM_HOME", check.detail)

    def test_agentm_home_naming_no_tree_fails(self):
        with tempfile.TemporaryDirectory() as td:
            check = doctor_mod.check_install_release(env={"AGENTM_HOME": td}, home=Path(td))
        self.assertEqual(check.status, "FAIL")
        self.assertIn("not an agentm tree", check.detail)

    def test_a_clone_is_never_asked(self):
        self.assertFalse(hasattr(doctor_mod, "check_install_head"))

    def test_the_row_is_in_the_inventory(self):
        names = [c.name for c in doctor_mod.run_inventory(_REPO)]
        self.assertIn("install-release", names)
        self.assertNotIn("install-head", names)


class TheGoDurationParser(unittest.TestCase):
    """The daemon reports its uptime in Go's format, and the row reads it to
    tell a rebuild-without-restart from an ordinary one. A parser that sums
    the parts it recognises and ignores the rest reads `nonsense` as zero
    seconds, which the row would take for a daemon that started this instant."""

    def test_the_shapes_a_running_daemon_actually_prints(self):
        for text, want in (("20m15s", 1215.0), ("3h4m5s", 11045.0),
                           ("800ms", 0.8), ("45.2s", 45.2), ("0", 0.0)):
            with self.subTest(text=text):
                self.assertEqual(doctor_mod._parse_go_duration(text), want)

    def test_anything_that_is_not_a_duration_is_refused(self):
        for text in ("nonsense", "", "12x", "20m 15s", "m15s"):
            with self.subTest(text=text):
                self.assertIsNone(doctor_mod._parse_go_duration(text))


class TheResidentBinary(unittest.TestCase):
    """A commit touching both `daemon/` and `harness/` half-deploys: the
    symlinked Python goes live on the fast-forward, the binary does not.
    Every fixture is a real repository with a real file on disk, because the
    row's whole subject is what git and the filesystem report."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "daemon").mkdir()
        self.binary = self.tmp / "agentmd"
        self.binary.write_bytes(b"binary")

    def _commit_daemon(self, message: str) -> None:
        (self.repo / "daemon" / "main.go").write_text(message, encoding="utf-8")
        git(self.repo, "add", "daemon/main.go")
        git(self.repo, "-c", "user.email=t@t", "-c", "user.name=t",
            "commit", "-q", "-m", message)

    def _touch(self, when: float) -> None:
        import os
        os.utime(self.binary, (when, when))

    def _commit_time(self) -> int:
        return int(git(self.repo, "log", "-1", "--format=%ct", "--", "daemon"))

    def test_a_binary_built_after_the_newest_daemon_commit_is_current(self):
        self._commit_daemon("one")
        built = self._commit_time() + 60
        self._touch(built)
        check = doctor_mod.check_install_binary(
            self.repo, binary=self.binary, now=built + 20, uptime_seconds=10)
        self.assertEqual(check.status, "OK", check.detail)

    def test_a_binary_older_than_the_daemon_source_warns(self):
        self._commit_daemon("one")
        self._touch(self._commit_time() - 3600)
        check = doctor_mod.check_install_binary(
            self.repo, binary=self.binary, now=self._commit_time() + 20,
            uptime_seconds=10)
        self.assertEqual(check.status, "WARN")
        self.assertIn("rebuild", check.detail)

    def test_a_commit_touching_only_the_python_half_does_not_warn(self):
        # The asymmetry itself: the symlinked half is live already, and the
        # binary is not owed a rebuild for it.
        self._commit_daemon("one")
        built = self._commit_time() + 60
        self._touch(built)
        (self.repo / "harness").mkdir()
        (self.repo / "harness" / "hook.sh").write_text("later", encoding="utf-8")
        git(self.repo, "add", "harness/hook.sh")
        git(self.repo, "-c", "user.email=t@t", "-c", "user.name=t",
            "commit", "-q", "-m", "python only")
        check = doctor_mod.check_install_binary(
            self.repo, binary=self.binary, now=built + 20, uptime_seconds=10)
        self.assertEqual(check.status, "OK", check.detail)

    def test_a_rebuild_without_a_restart_warns(self):
        # `agentmd status` reports the old process as healthy in this state,
        # so the uptime is the only tell.
        self._commit_daemon("one")
        built = self._commit_time() + 60
        self._touch(built)
        check = doctor_mod.check_install_binary(
            self.repo, binary=self.binary, now=built + 10, uptime_seconds=100)
        self.assertEqual(check.status, "WARN")
        self.assertIn("without a restart", check.detail)

    def test_a_restart_after_the_build_is_current(self):
        self._commit_daemon("one")
        built = self._commit_time() + 60
        self._touch(built)
        check = doctor_mod.check_install_binary(
            self.repo, binary=self.binary, now=built + 100, uptime_seconds=50)
        self.assertEqual(check.status, "OK", check.detail)

    def test_a_daemon_that_cannot_be_asked_is_not_a_failure(self):
        # The daemon may simply be down; other rows own that.
        self._commit_daemon("one")
        self._touch(self._commit_time() + 60)
        check = doctor_mod.check_install_binary(self.repo, binary=self.binary)
        self.assertIn(check.status, ("OK", "WARN"))

    def test_no_installed_binary_is_unverified_rather_than_a_pass(self):
        self._commit_daemon("one")
        check = doctor_mod.check_install_binary(
            self.repo, binary=self.tmp / "absent", uptime_seconds=10)
        self.assertEqual(check.status, "UNVERIFIED")

    def test_a_tree_with_no_daemon_is_unverified(self):
        import shutil as _shutil
        _shutil.rmtree(self.repo / "daemon")
        check = doctor_mod.check_install_binary(
            self.repo, binary=self.binary, uptime_seconds=10)
        self.assertEqual(check.status, "UNVERIFIED")


if __name__ == "__main__":
    unittest.main()
