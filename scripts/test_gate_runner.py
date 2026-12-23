#!/usr/bin/env python3
"""gate_runner.sh: gates that run side by side each keep their own log, and one
that fails still fails the battery."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

_RUNNER = Path(__file__).resolve().parent / "gate_runner.sh"


@unittest.skipUnless(os.name != "nt" and shutil.which("bash"), "check-all.sh is a POSIX shell script")
class TheGateRunner(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def run_it(self, gates: str) -> "tuple[int, list[str]]":
        script = f'set -uo pipefail\n. "{_RUNNER}"\ntrap \'rm -rf "$GATE_LOGS"\' EXIT\n{gates}\ngate_report\n'
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, TMPDIR=str(self.tmp)), cwd=str(self.tmp))
        return r.returncode, r.stdout.splitlines()

    def test_a_failure_among_gates_run_together_fails_the_battery(self) -> None:
        rc, out = self.run_it(
            "side_by_side\n"
            "gate one bash -c 'sleep 0.3; echo from one'\n"
            "gate two bash -c 'echo from two; exit 3'\n"
            "gate_count three bash -c 'echo noise; echo 41 pages'\n"
            "in_turn\n"
            "gate four true")
        self.assertEqual(rc, 1)
        self.assertEqual([line for line in out if line], [
            "  PASS  one",
            "  FAIL  two", "          | from two",
            "  PASS  three", "          | 41 pages",
            "  PASS  four",
            "check-all: 3 passed, 1 failed"])

    def test_every_gate_passing_passes(self) -> None:
        rc, out = self.run_it("side_by_side\ngate one true\ngate two true\ngate three true")
        self.assertEqual((rc, out[-1]), (0, "check-all: 3 passed, 0 failed"))

    def test_they_run_at_the_same_time_and_the_next_waits_for_them(self) -> None:
        # Each of the two waits for the other, so one after the other would fail.
        meet = "for i in $(seq 100); do [ -e %s ] && exit 0; sleep 0.1; done; exit 1"
        rc, out = self.run_it(
            "side_by_side\n"
            f"gate a bash -c 'touch a; {meet % 'b'}'\n"
            f"gate b bash -c 'touch b; {meet % 'a'}; '\n"
            "gate slow bash -c 'sleep 0.5; touch slow'\n"
            "in_turn\n"
            "gate after test -e slow")
        self.assertEqual((rc, out[-1]), (0, "check-all: 4 passed, 0 failed"), out)

    def test_no_more_than_the_limit_run_at_once(self) -> None:
        gates = "\n".join(
            f"gate g{i} bash -c 'mkdir on.{i}; ls -d on.* | wc -l >seen.{i}; sleep 0.2; rmdir on.{i}'" for i in range(6))
        rc, out = self.run_it(f"GATE_JOBS=2\nside_by_side\n{gates}")
        self.assertEqual(rc, 0, out)
        self.assertLessEqual(max(int(p.read_text()) for p in self.tmp.glob("seen.*")), 2)

    def test_a_gate_may_say_it_could_not_measure(self) -> None:
        for how in ("side_by_side", "in_turn"):
            with self.subTest(how):
                rc, out = self.run_it(f"{how}\ngate_tri a bash -c 'echo no model; exit 2'\n"
                                      "gate_skip b 'no pwsh'\ngate c bash -c 'exit 2'")
                self.assertEqual(rc, 1)
                self.assertEqual([line for line in out if line], [
                    "  SKIP  a", "          | no model", "  SKIP  b — no pwsh", "  FAIL  c",
                    "check-all: 0 passed, 1 failed"])

    def test_a_gate_that_never_finished_is_a_failure(self) -> None:
        rc, out = self.run_it("gate a true\nrm -f \"$GATE_LOGS/1.rc\"")
        self.assertEqual(rc, 1)
        self.assertIn("  FAIL  a", out)

    def test_it_leaves_nothing_in_the_temporary_directory(self) -> None:
        self.run_it("side_by_side\ngate a true\ngate b false")
        self.assertEqual(list(self.tmp.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
