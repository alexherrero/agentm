#!/usr/bin/env python3
"""run_bridge_suites.py — the suites that run crickets code against this agentm.

    python3 scripts/run_bridge_suites.py [--suite NAME ...]

CI's mixed-version job checks crickets' `stable` branch out beside this
checkout (the sibling layout `sibling_repo_root.py` reads) and runs these. Each
suite skips where no crickets checkout is found, which is right on a developer's
machine and wrong here: a mixed-version job that skipped would pass having
tested nothing. So a skip that names crickets fails the run, as does any
failure or error.

Exit: 0 all ran and passed; 1 otherwise. Stdlib only.
"""
from __future__ import annotations

import argparse
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent

# The suites that load crickets' own code from the sibling checkout and drive
# it against this tree: crickets' plan resolver and tracker through agentm's
# seam, its slop rules, and its plugin set.
BRIDGE_SUITES = (
    "test_crickets_finds_a_moved_task",
    "test_check_slop",
    "test_check_crickets_plugin_refs",
)


def run(suites: "list[str]") -> int:
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    loader = unittest.TestLoader()
    tests = unittest.TestSuite(loader.loadTestsFromName(name) for name in suites)
    result = unittest.TextTestRunner(verbosity=2).run(tests)
    skipped_for_crickets = [(str(t), why) for t, why in result.skipped if "crickets" in why.lower()]
    for test, why in skipped_for_crickets:
        print(f"FAIL  {test} skipped: {why}", file=sys.stderr)
    if result.testsRun == 0:
        print("FAIL  no bridge test ran", file=sys.stderr)
        return 1
    return 0 if result.wasSuccessful() and not skipped_for_crickets else 1


def main(argv: "list[str] | None" = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--suite", action="append", help="run this suite instead of the bridge set")
    args = ap.parse_args(argv)
    return run(args.suite or list(BRIDGE_SUITES))


if __name__ == "__main__":
    sys.exit(main())
