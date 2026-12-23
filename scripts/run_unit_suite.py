#!/usr/bin/env python3
"""The unit suite, with every variable `engine_state_isolation` governs rotated per test.

    run_unit_suite.py              several processes at once, one test file each
    run_unit_suite.py --jobs 1     one process, every file in turn

`scripts/conftest.py` gives every pytest-run test its own engine state; this
runner is the same guard for the unittest harness the battery and CI actually
invoke. One place, not a setUp edit in every state-touching TestCase: the
result object points the governed variables at a fresh temporary directory
before each test starts, so no test can read the machine's real
`~/.local/state/agentm` or another test's leftovers (filing-v2 part 2a moved
machine state there, which made this guard load-bearing).

Which variables move is `engine_state_isolation.GOVERNED`'s to say, and the
runner takes the list from there rather than naming any itself. It once named
two, the engine state directory and the recall ledger, while the helper
governed four, so a suite that never asked for isolation still reached the
operator's own directories from inside the battery: anything that lints,
dreams or rebuilds a graph snapshot writes under the device-local root,
`~/.agentm/memory/_meta` by default, and vault locks and the dream revert log
follow `XDG_CACHE_HOME` into the real `~/.cache`, where one run of the unit
suite left 155 lock directories on 2026-09-14. A variable added to `GOVERNED`
is covered here from then on.

The rotation starts before the first test rather than at it, because a
class's `setUpClass` runs before `startTest` is called for any of its tests,
and the first class's would otherwise run under whatever the shell had.

A run leaves nothing in the temporary directory. It makes one directory
there, gives each rotation a numbered child of it, removes a child as soon as
the next rotation has moved the variables off it, and removes the directory
itself when the run stops. Until 2026-10-03 each rotation made a directory of
its own in the temporary directory and none was ever removed, on the
reasoning that a run's are small and the platform reclaims its temporary
space. macOS did not: one machine's temporary directory held 1,839,068
entries that day, 1,824,209 of them left by this runner, and whatever listed
it stalled. `pwsh` took 18 to 45 seconds to start with its home or working
directory in there, and 0.3 seconds anywhere else. A run that is killed
outright leaves its one directory behind, holding one test's state, where it
used to leave a directory for every test it had reached. Split, it leaves its
directory of reports; its workers finish their file and clean up after it.

It runs the tests `python -m unittest discover -p 'test_*.py'` finds, and
exits as that does. One process used to run them all, and took about a quarter
of an hour. Now each test file gets a process of its own, several at a time. A
file whose classes are slow says so with `RUN_CLASSES_APART = True`, and each
of its classes then gets its own process, started before the rest. The parent
does the discovery, so it knows how many tests each process was given: one that
loads a different number, or dies without reporting, fails the run. It prints
the output of what failed, then the names of the failures, then the count.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import engine_state_isolation


class _HermeticStateResult(unittest.TextTestResult):
    """Rotates the governed variables before each test and removes what they left.

    The run's directory is made on the first rotation and removed in
    `stopTestRun`, which `TextTestRunner.run` reaches however the run ends
    short of the process being killed: a failing test, an error in a fixture
    and a Ctrl-C all pass through it.

    A class's `setUpClass` runs under the directory of the test before it, or
    under the one made before the run for the first class, and that directory
    goes when the class's first test starts. The variables have moved off it
    by then, so nothing that asks a resolver can still reach it; a fixture
    that wants a directory for the whole class makes its own.
    """

    _run_dir: "Path | None" = None   # this run's one entry in the temporary directory
    _test_dir: "Path | None" = None  # the child the governed variables sit under now
    _rotations = 0

    def _rotate(self) -> None:
        """Point every governed variable under a fresh child of the run's directory.

        The children are numbered, so a path never names a second directory
        within a run: one a test kept after its own rotation stays gone. The
        child the variables just left is removed only once they have moved,
        so there is no moment when they name a directory that is not there.
        """
        if self._run_dir is None:
            self._run_dir = Path(tempfile.mkdtemp(prefix="agentm-unit-"))
        left = self._test_dir
        self._rotations += 1
        self._test_dir = self._run_dir / str(self._rotations)
        engine_state_isolation.redirect(self._test_dir)
        if left is not None:
            # Whatever cannot go now, a file a child process still holds open
            # on Windows say, goes with the run's directory at the end.
            shutil.rmtree(left, ignore_errors=True)

    def startTestRun(self):  # noqa: N802 (unittest API)
        self._rotate()
        super().startTestRun()

    def startTest(self, test):  # noqa: N802 (unittest API)
        self._rotate()
        super().startTest(test)

    def stopTestRun(self):  # noqa: N802 (unittest API)
        super().stopTestRun()
        run_dir, self._run_dir, self._test_dir = self._run_dir, None, None
        if run_dir is None:
            return
        # The governed variables still name the last test's directory. They
        # are left there and not handed back to the shell's values: anything
        # that writes after the run would otherwise write the machine's own.
        shutil.rmtree(run_dir, ignore_errors=True)
        if os.path.lexists(run_dir):
            # Said aloud, because a directory left behind in silence is how
            # the temporary directory came to hold 1.8 million of them.
            if self.dots:
                self.stream.writeln()  # the line of progress dots is still open
            self.stream.writeln(f"run_unit_suite: could not remove {run_dir}; it is safe to delete")


SCRIPTS = os.path.dirname(os.path.abspath(__file__))

# Enough to finish early, few enough to leave the machine usable: past this the
# longest class sets the time.
MAX_JOBS = 10


class _Loader(unittest.TestLoader):
    """Discovery that remembers which tests came from which file."""

    def __init__(self) -> None:
        super().__init__()
        self.modules: list = []  # (module, its tests)

    def loadTestsFromModule(self, module, *args, **kwargs):  # noqa: N802 (unittest API)
        suite = super().loadTestsFromModule(module, *args, **kwargs)
        self.modules.append((module, suite))
        return suite


def _tests(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _tests(item)
        else:
            yield item


def discover(start_dir: str) -> "list[tuple[str, int]]":
    """`[(name, tests)]`: what each process runs, the slow classes first."""
    loader = _Loader()
    whole = loader.discover(start_dir=start_dir, pattern="test_*.py")
    apart, files = [], []
    for module, suite in loader.modules:
        if getattr(module, "RUN_CLASSES_APART", False):
            counts: dict = {}
            for test in _tests(suite):
                if type(test).__module__ == "unittest.loader":
                    continue
                name = f"{module.__name__}.{type(test).__qualname__}"
                counts[name] = counts.get(name, 0) + 1
            apart.extend(counts.items())
        elif suite.countTestCases():
            files.append((module.__name__, suite.countTestCases()))
    # A file that would not import, or that skips itself as it is imported, is
    # a test of unittest's own, named for the file.
    listed = {name for name, _ in files}
    files.extend((test._testMethodName, 1) for test in _tests(whole)
                 if type(test).__module__ == "unittest.loader" and test._testMethodName not in listed)
    return apart + files


def run_part(name: str, report: str, start_dir: str) -> int:
    """In a process of its own: run `name`, and leave the counts in `report`."""
    sys.path.insert(0, start_dir)  # as discovery does
    try:
        suite = unittest.defaultTestLoader.loadTestsFromName(name)
    except unittest.SkipTest as why:  # discovery makes one skipped test of this
        suite = unittest.loader._make_skipped_test(name, why, unittest.TestSuite)
    except Exception:  # and one failing test, with its traceback, of this
        suite = unittest.loader._make_failed_import_test(name, unittest.TestSuite)[0]
    result = unittest.TextTestRunner(resultclass=_HermeticStateResult, verbosity=1).run(suite)
    bad = ([("FAIL", str(test)) for test, _ in result.failures]
           + [("ERROR", str(test)) for test, _ in result.errors]
           + [("UNEXPECTED SUCCESS", str(test)) for test in result.unexpectedSuccesses])
    Path(report).write_text(json.dumps({
        "loaded": suite.countTestCases(), "ran": result.testsRun,
        "skipped": len(result.skipped), "bad": bad}), encoding="utf-8")
    return 0 if result.wasSuccessful() else 1


def _spawn(name: str, tests: int, start_dir: str, env: dict, reports: str) -> dict:
    report = Path(reports) / f"{name}.json"
    began = time.monotonic()
    done = subprocess.run([sys.executable, os.path.abspath(__file__), "--start-dir", start_dir,
                           "--part", name, "--report", str(report)],
                          env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    part = {"name": name, "secs": time.monotonic() - began, "ran": 0, "skipped": 0,
            "output": done.stdout.decode("utf-8", "replace")}
    try:
        part.update(json.loads(report.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        part["bad"] = [("ERROR", f"{name}: its process ended with {done.returncode} and reported nothing")]
        return part
    if part["loaded"] != tests:
        part["bad"].append(("ERROR", f"{name}: loaded {part['loaded']} test(s) where discovery found {tests}"))
    elif done.returncode and not part["bad"]:
        part["bad"].append(("ERROR", f"{name}: its process ended with {done.returncode}"))
    return part


def run_split(start_dir: str, jobs: int, out=None) -> int:
    out = out if out is not None else sys.stderr
    # Taken before discovery, so nothing a test file sets as it is imported
    # reaches the processes that run the others.
    env = dict(os.environ)
    began = time.monotonic()
    parts = discover(start_dir)
    with tempfile.TemporaryDirectory(prefix="agentm-unit-reports-") as reports:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            done = list(pool.map(lambda part: _spawn(*part, start_dir, env, reports), parts))
    failed = [part for part in done if part["bad"]]
    for part in failed:
        print(f"{'=' * 70}\n{part['name']}\n{part['output'].rstrip()}", file=out)
    print("-" * 70, file=out)
    slowest = sorted(done, key=lambda part: -part["secs"])[:3]
    print("slowest: " + ", ".join(f"{part['name']} {part['secs']:.0f}s" for part in slowest), file=out)
    for part in failed:
        for what, test in part["bad"]:
            print(f"{what}: {test}", file=out)
    ran, skipped = sum(part["ran"] for part in done), sum(part["skipped"] for part in done)
    print(f"Ran {ran} tests in {time.monotonic() - began:.0f}s, in {len(done)} processes, {jobs} at a time", file=out)
    notes = [f"failures={sum(len(part['bad']) for part in failed)}"] if failed else []
    notes += [f"skipped={skipped}"] if skipped else []
    print(("FAILED" if failed else "OK") + (f" ({', '.join(notes)})" if notes else ""), file=out)
    return 1 if failed else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run the unit suite, several test files at a time.")
    parser.add_argument("--jobs", type=int, default=min(os.cpu_count() or 1, MAX_JOBS),
                        help="how many processes at once; 1 runs everything in this one (default: %(default)s)")
    parser.add_argument("--start-dir", default=SCRIPTS, help="where the tests are (default: this folder)")
    parser.add_argument("--part", help=argparse.SUPPRESS)
    parser.add_argument("--report", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.part:
        return run_part(args.part, args.report, os.path.abspath(args.start_dir))
    if args.jobs > 1:
        return run_split(os.path.abspath(args.start_dir), args.jobs)
    suite = unittest.TestLoader().discover(start_dir=args.start_dir, pattern="test_*.py")
    result = unittest.TextTestRunner(resultclass=_HermeticStateResult, verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
