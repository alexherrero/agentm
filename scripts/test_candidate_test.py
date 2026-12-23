#!/usr/bin/env python3
"""candidate_test.py (task 210 step 6).

The light cases always run: a candidate whose files do not match its
SHA256SUMS.txt fails the download line, and the launchctl stand-in answers no
job and changes nothing.

The heavy case builds two packages and the daemon from this commit, installs
them into scratch HOMEs, breaks one hook, one job and the rollback, and holds
each to failing its own line while the rest pass. It needs Go and a POSIX
shell, takes a few minutes, and runs where AGENTM_CANDIDATE_TESTS=1 (the
clone-free workflow sets it).

Run: python3 scripts/test_candidate_test.py
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
_REPO = _SCRIPTS.parent
sys.path.insert(0, str(_SCRIPTS))
import candidate_test as ct  # noqa: E402


def _dist(root: Path, version: str, good: bool = True) -> Path:
    root.mkdir(parents=True)
    names = (f"agentm-{version}.tar.gz", f"agentm-{version}-{ct.host_target()}.tar.gz")
    lines = []
    for n in names:
        (root / n).write_bytes(b"package " + n.encode())
        digest = hashlib.sha256((root / n).read_bytes()).hexdigest()
        lines.append(f"{digest if good else '0' * 64}  {n}")
    (root / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return root


class Download(unittest.TestCase):
    def run_check(self, dist: Path) -> ct.Report:
        report = ct.Report()
        with contextlib.redirect_stdout(io.StringIO()):
            ct.check_download("v9.9.9-rc.1", dist, dist.parent, report)
        return report

    def test_matching_files_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.run_check(_dist(Path(tmp) / "d", "9.9.9")).failures, [])

    def test_a_file_that_does_not_match_fails_the_download_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.run_check(_dist(Path(tmp) / "d", "9.9.9", good=False)).failures,
                             ["download v9.9.9-rc.1"])

    def test_a_missing_daemon_archive_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = _dist(Path(tmp) / "d", "9.9.9")
            next(d.glob(f"agentm-9.9.9-{ct.host_target()}.tar.gz")).unlink()
            self.assertEqual(self.run_check(d).failures, ["download v9.9.9-rc.1"])


@unittest.skipIf(os.name == "nt", "the stand-in is a shell script")
class LaunchctlStandIn(unittest.TestCase):
    def test_it_knows_no_job_and_logs_the_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stub = ct.launchctl_stub(Path(tmp))
            r = subprocess.run([str(stub), "kickstart", "-k", "gui/501/com.agentm.daemon"])
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("kickstart -k gui/501/com.agentm.daemon",
                          (Path(tmp) / "launchctl.log").read_text(encoding="utf-8"))


def _build(src: Path, version: str, out: Path) -> None:
    for argv in ([sys.executable, str(src / "scripts" / "build_release.py"), "--version", version, "--out", str(out)],
                 ["bash", str(src / "scripts" / "build-daemon-release.sh"), "--version", version, "--out", str(out),
                  "--targets", ct.host_target().replace("-", "/")]):
        r = subprocess.run(argv, cwd=src, capture_output=True, text=True, timeout=900)
        if r.returncode != 0:
            raise RuntimeError(f"{argv[1]}: {r.stdout}\n{r.stderr}")


@unittest.skipUnless(os.environ.get("AGENTM_CANDIDATE_TESTS") == "1" and shutil.which("go")
                     and shutil.which("git") and os.name != "nt",
                     "set AGENTM_CANDIDATE_TESTS=1 (needs Go, git and a POSIX shell)")
class BrokenPartsFailTheirOwnLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="agentm-candidate-test-")))
        src = cls.tmp / "src"  # this commit, clean, as a release is built from one
        subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(_REPO), str(src)], check=True)
        subprocess.run(["git", "-C", str(src), "checkout", "-q",
                        subprocess.run(["git", "-C", str(_REPO), "rev-parse", "HEAD"], capture_output=True,
                                       text=True, check=True).stdout.strip()], check=True)
        cls.install_sh = src / "install.sh"
        cls.current, cls.candidate = cls.tmp / "current", cls.tmp / "candidate"
        _build(src, "0.0.1", cls.current)
        _build(src, "0.0.2", cls.candidate)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_a_broken_hook_job_and_rollback_each_fail_their_own_line(self) -> None:
        report = ct.Report()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            h = ct.Home(self.candidate, self.install_sh, self.tmp / "clean", report)
            h.install()
            h.configure()
            hooks = h.current / "claude" / "agentm" / "hooks" / "hooks.json"
            broken = json.loads(hooks.read_text(encoding="utf-8"))
            (entry,) = [e for g in broken["hooks"]["SessionStart"] for e in g["hooks"] if "hook project-brief" in e["command"]]
            entry["command"] += "; exit 9"
            hooks.write_text(json.dumps(broken), encoding="utf-8")
            job = h.current / "templates" / "jobs" / "vault-lint.yaml"
            job.write_text("schedule: weekly\ntier: T3\ndry_run: false\ncommand: exit 7\n", encoding="utf-8")
            h.while_daemon_up = [ct.check_jobs]
            h.daemon()
            u = ct.Home(self.current, self.install_sh, self.tmp / "upgrade", report)
            u.install()
            u.configure()
            old, old_daemon = ct.check_upgrade(u, self.candidate)
            shutil.rmtree(u.home / ".local" / "share" / "agentm" / "releases" / old)
            ct.check_rollback(u, old, old_daemon)
        lines = out.getvalue()
        self.assertIn("FAIL  hook SessionStart project-brief\n", lines)
        self.assertIn("FAIL  job vault-lint", lines)
        self.assertIn("FAIL  rollback", lines)
        self.assertIn("PASS  upgrade from the current release", lines)
        self.assertIn("PASS  capture", lines)
        others = [n for n in report.failures if n.startswith(("hook ", "job ")) and
                  "project-brief" not in n and n != "job vault-lint"]
        self.assertEqual(others, [], lines)


if __name__ == "__main__":
    unittest.main()
