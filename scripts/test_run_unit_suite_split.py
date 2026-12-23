#!/usr/bin/env python3
"""run_unit_suite.py, split across processes, gives the answer one process gives.

Each case writes a small suite to a folder of its own and runs the runner over
it from outside, with `--jobs 1` and with several, and compares.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
_RUNNER = _SCRIPTS / "run_unit_suite.py"

PASSING = """import os, unittest
class One(unittest.TestCase):
    def test_a(self): pass
    def test_b(self): pass
    @unittest.skip("not here")
    def test_c(self): pass
class Two(unittest.TestCase):
    @classmethod
    def setUpClass(cls): raise unittest.SkipTest("none of these")
    def test_d(self): pass
"""
APART = """import os, unittest
RUN_CLASSES_APART = True
class Base(unittest.TestCase):
    def test_pid(self):
        with open(os.path.join(os.environ["PIDS"], type(self).__name__), "w") as f: f.write(str(os.getpid()))
class First(Base): pass
class Second(Base): pass
"""


class TheSplitRun(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.suite, self.pids = self.root / "suite", self.root / "pids"
        for d in (self.suite, self.pids, self.root / "tmp"):
            d.mkdir()

    def write(self, **files: str) -> None:
        for name, text in files.items():
            (self.suite / f"{name}.py").write_text(text, encoding="utf-8")

    def run_it(self, jobs: int) -> "tuple[int, str]":
        env = dict(os.environ, PIDS=str(self.pids), PYTHONDONTWRITEBYTECODE="1")
        env.update(dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(self.root / "tmp")))
        r = subprocess.run([sys.executable, str(_RUNNER), "--jobs", str(jobs), "--start-dir", str(self.suite)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                           cwd=str(self.root), env=env)
        # A process that is killed leaves its one directory, as a run always has.
        left = 1 if "reported nothing" in r.stderr else 0
        self.assertEqual(len(list((self.root / "tmp").iterdir())), left, "left in the temporary directory")
        return r.returncode, r.stdout + r.stderr

    def counts(self, text: str) -> tuple:
        return (int(re.findall(r"^Ran (\d+) tests?", text, re.M)[-1]),
                int((re.findall(r"skipped=(\d+)", text) or ["0"])[-1]))

    def test_it_counts_what_one_process_counts(self) -> None:
        self.write(test_one=PASSING, test_two=APART, test_empty="")
        package = self.suite / "inner"
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "test_three.py").write_text(PASSING, encoding="utf-8")
        alone, split = self.run_it(1), self.run_it(3)
        self.assertEqual((alone[0], split[0]), (0, 0), alone[1] + split[1])
        self.assertEqual(self.counts(split[1]), self.counts(alone[1]))
        self.assertEqual(self.counts(split[1]), (9, 4))
        self.assertEqual(split[1].splitlines()[-1], "OK (skipped=4)")

    def test_a_file_that_asks_gets_a_process_for_each_class(self) -> None:
        self.write(test_two=APART)
        self.assertEqual(self.run_it(1)[0], 0)
        together = {p.name: p.read_text() for p in self.pids.iterdir()}
        self.assertEqual(self.run_it(2)[0], 0)
        apart = {p.name: p.read_text() for p in self.pids.iterdir()}
        self.assertEqual(sorted(apart), ["Base", "First", "Second"])
        self.assertEqual((len(set(together.values())), len(set(apart.values()))), (1, 3))

    def assert_same(self, counts: tuple, **files: str) -> None:
        self.write(**files)
        alone, split = self.run_it(1), self.run_it(3)
        self.assertEqual(split[0], alone[0], alone[1] + split[1])
        self.assertEqual((self.counts(alone[1]), self.counts(split[1])), (counts, counts))

    def test_a_file_that_skips_itself_is_one_skipped_test(self) -> None:
        self.assert_same((1, 1), test_a="import unittest\nraise unittest.SkipTest('not on this system')\n")

    def test_a_file_that_fails_as_it_is_imported_is_one_failure(self) -> None:
        self.assert_same((2, 0), test_a="raise RuntimeError('boom')\n", test_b="def broken(:\n")
        self.assertIn("RuntimeError: boom", self.run_it(3)[1])

    def test_a_file_whose_load_tests_fails_is_one_failure(self) -> None:
        broken = "def load_tests(loader, tests, pattern): raise RuntimeError('boom')\n"
        self.assert_same((2, 0), test_a=broken, test_b="RUN_CLASSES_APART = True\n" + broken)

    def test_a_file_named_like_one_of_the_runners_own_is_the_one_that_runs(self) -> None:
        self.assert_same((1, 0), test_gate_runner="import unittest\nclass T(unittest.TestCase):\n    def test_x(self): pass\n")

    def test_the_working_directory_and_the_import_path_are_the_same(self) -> None:
        self.assert_same((1, 0), test_a=(
            "import os, sys, unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n"
            f"        self.assertEqual(os.path.realpath(os.getcwd()), os.path.realpath({str(self.root)!r}))\n"
            f"        self.assertEqual(sys.path[:2], [{str(self.suite)!r}, {str(_SCRIPTS)!r}])\n"))

    def assert_fails(self, saying: str, **files: str) -> None:
        """The run fails, and its last lines name what did, after the noise."""
        self.write(test_fine=PASSING, **files)
        rc, text = self.run_it(3)
        self.assertEqual(rc, 1, text)
        end = "\n".join(text.splitlines()[-4:])
        self.assertRegex(end, saying)
        self.assertRegex(end, r"FAILED \(failures=1, skipped=2\)")

    def test_a_failure_is_named_last_with_its_output_above(self) -> None:
        body = ("import unittest\nclass T(unittest.TestCase):\n"
                "    def test_bad(self): print('its own words'); self.assertEqual(1, 2)\n")
        self.assert_fails(r"FAIL: test_bad \(.*T.*\)", test_bad=body)
        self.assertIn("AssertionError: 1 != 2", self.run_it(3)[1])
        self.assertIn("its own words", self.run_it(3)[1])

    def test_an_error_in_a_class_fixture_fails(self) -> None:
        self.assert_fails(r"ERROR: setUpClass", test_bad=(
            "import unittest\nclass T(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls): 1/0\n"
            "    def test_x(self): pass\n"))

    def test_a_file_that_does_not_import_fails(self) -> None:
        self.assert_fails(r"ERROR: test_bad", test_bad="import nothing_of_that_name\n")

    def test_a_process_that_dies_without_reporting_fails(self) -> None:
        self.assert_fails(r"ERROR: test_bad: its process ended with 0 and reported nothing", test_bad=(
            "import os, unittest\nclass T(unittest.TestCase):\n    def test_x(self): os._exit(0)\n"))

    def test_a_process_that_loads_fewer_tests_than_were_found_fails(self) -> None:
        self.assert_fails(r"loaded 1 test\(s\) where discovery found 2", test_bad=(
            "import sys, unittest\nclass T(unittest.TestCase):\n    def test_x(self): pass\n"
            "    if '--part' not in sys.argv:\n        def test_y(self): pass\n"))

    def test_what_a_file_sets_as_it_is_imported_does_not_reach_the_others(self) -> None:
        self.write(test_a="import os, unittest\nos.environ['SET_BY_A'] = '1'\n"
                          "class T(unittest.TestCase):\n    def test_x(self): pass\n",
                   test_b="import os, unittest\nclass T(unittest.TestCase):\n"
                          "    def test_x(self): self.assertNotIn('SET_BY_A', os.environ)\n")
        rc, text = self.run_it(2)
        self.assertEqual(rc, 0, text)


if __name__ == "__main__":
    unittest.main()
