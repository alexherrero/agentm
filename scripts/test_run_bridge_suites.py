#!/usr/bin/env python3
"""run_bridge_suites.py (task 210 step 7): a bridge suite that skipped for want
of crickets fails the mixed-version job, as does one that fails; one that runs
and passes does not.

Run: python3 scripts/test_run_bridge_suites.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent


class BridgeRunner(unittest.TestCase):
    def suite(self, body: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "fixture_bridge_suite.py").write_text(textwrap.dedent(f"""
                import unittest
                class T(unittest.TestCase):
                    def test_it(self):
                        {body}
                """), encoding="utf-8")
            env = dict(os.environ, PYTHONPATH=tmp, PYTHONDONTWRITEBYTECODE="1")
            return subprocess.run([sys.executable, str(_SCRIPTS / "run_bridge_suites.py"),
                                   "--suite", "fixture_bridge_suite"],
                                  capture_output=True, text=True, env=env, timeout=120)

    def test_a_passing_suite_passes(self) -> None:
        self.assertEqual(self.suite("pass").returncode, 0)

    def test_a_skip_for_want_of_crickets_fails(self) -> None:
        r = self.suite('self.skipTest("no crickets sibling checkout")')
        self.assertEqual(r.returncode, 1)
        self.assertIn("skipped: no crickets sibling checkout", r.stderr)

    def test_a_failing_suite_fails(self) -> None:
        self.assertEqual(self.suite("self.fail('broken')").returncode, 1)

    def test_an_unrelated_skip_is_allowed(self) -> None:
        self.assertEqual(self.suite('self.skipTest("needs pwsh")').returncode, 0)

    def test_the_bridge_set_names_real_suites(self) -> None:
        sys.path.insert(0, str(_SCRIPTS))
        import run_bridge_suites
        for name in run_bridge_suites.BRIDGE_SUITES:
            self.assertTrue((_SCRIPTS / f"{name}.py").is_file(), name)


if __name__ == "__main__":
    unittest.main()
