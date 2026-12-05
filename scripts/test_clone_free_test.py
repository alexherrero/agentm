#!/usr/bin/env python3
"""clone_free_test.py keeps its scratch installs away from the real launchd.

launchd does not follow HOME. On a Mac that already runs agentm, an install into
a scratch HOME would reach `launchctl kickstart` on the machine's own memory
daemon, so a hand run of the clone-free test restarted it. `Run` hands the
installers two guards: AGENTM_SERVICE_MANAGER=none, so an install sets up no
login service at all, and a stand-in launchctl through AGENTM_LAUNCHCTL. These
tests hold both ends: with Run's own environment, `agentm_update.ensure_service`
reaches no launchctl; with the first guard taken away, it reaches only the
stand-in, and what it writes stays in the scratch HOME.

Skipped on Windows: Run links bash into its thin PATH and the stand-in is a
shell script, the same reason the repo's other bash-driving suites skip there.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

import clone_free_test as cft  # noqa: E402

_SERVICE = (
    "import sys; sys.path.insert(0, sys.argv[1]); import agentm_update as u; "
    "u.on_mac = lambda: True; u.time.sleep = lambda s: None; problems = []; u.ensure_service(True, problems); "
    "print('problems', problems)"
)


@unittest.skipIf(os.name == "nt", "Run links bash into its PATH and the stand-in is a shell script")
class StandInLaunchctlTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(os.path.realpath(tempfile.mkdtemp(prefix="agentm-clone-free-test-")))
        self.run_ = cft.Run(self.root / "dist", self.root / "install.sh", self.root)
        self.log = self.root / "launchctl.log"

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_the_installers_get_a_stand_in_inside_the_scratch_folder(self) -> None:
        stub = Path(self.run_.env["AGENTM_LAUNCHCTL"])
        self.assertTrue(stub.is_file() and os.access(stub, os.X_OK), stub)
        self.assertEqual(stub.parent.parent, self.root, "the stand-in must live in the scratch folder")
        real = shutil.which("launchctl")
        if real:
            self.assertNotEqual(stub.resolve(), Path(real).resolve())

    def test_an_install_sets_up_no_login_service(self) -> None:
        r = self.run_.sh(["python3", "-c", _SERVICE, _HERE])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("problems []", r.stdout)
        self.assertIn("run `agentmd serve` yourself", r.stdout)
        self.assertFalse(self.log.exists(), "a launchctl was called")
        self.assertFalse((self.run_.home / "Library" / "LaunchAgents").exists())

    def test_without_that_guard_only_the_stand_in_is_reached(self) -> None:
        r = self.run_.sh(["python3", "-c", _SERVICE, _HERE], AGENTM_SERVICE_MANAGER="launchd")
        calls = self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []
        self.assertTrue(calls, "agentm_update never called the stand-in: it reached some other launchctl")
        self.assertTrue(calls[0].startswith("print gui/") and calls[0].endswith("/com.agentm.daemon"), calls)
        self.assertFalse([c for c in calls if c.startswith("kickstart")], calls)
        self.assertIn("did not load", r.stdout + r.stderr)
        self.assertTrue((self.run_.home / "Library" / "LaunchAgents" / "com.agentm.daemon.plist").is_file())


if __name__ == "__main__":
    unittest.main()
