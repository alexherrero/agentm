"""CLI entry for the AgentM runner. Invoke via `scripts/agentm-runner.sh run`
(the three host triggers — Desktop/Antigravity Scheduled Tasks, OS cron, and
an on-demand pass — all call this same entry point; only the trigger differs).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import cycle as cycle_mod
from . import gaps as gaps_mod
from . import home as home_mod
from . import manifest as manifest_mod
from . import state as state_mod
from . import watchdog as watchdog_mod

# scripts/runner/cli.py -> the clone the runner, and every job it starts, runs from.
_REPO_ROOT = Path(__file__).resolve().parents[2]


def _default_report_path() -> Path:
    """`<state root>/digest.jsonl`, beside the markers: one resolver places both."""
    return state_mod.default_state_root() / "digest.jsonl"


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agentm-runner", description="One idempotent runner cycle.")
    sub = p.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="run one cycle now")
    run.add_argument("--jobs-dir", default=None, help="job manifests (default: the runner home's jobs/)")
    run.add_argument("--harness-dir", default=None, help="holds budget.yaml (default: the runner home)")
    run.add_argument("--report-path", default=str(_default_report_path()))
    run.add_argument("--state-root", default=None,
                     help="per-job markers and the cycle summary (default: the runner home's state/)")
    run.add_argument("--clone", default=str(_REPO_ROOT),
                     help="the clone the jobs run from, compared with its local origin/main "
                          "at the start of the cycle and recorded (default: this one)")
    run.add_argument("--strict", action="store_true",
                     help="the old all-or-nothing load: exit 3 on the first refused manifest, run nothing")

    # The watchdog's `stop` rung is the runner's only hard gate and had no
    # operator surface: the ladder's own docstring said a stopped job waits for
    # "an operator to clear its watchdog state", which in practice meant
    # deleting a JSON file whose path nothing printed. `health-pass` sat parked
    # for six weeks that way. These two are the way in and the way out.
    health = sub.add_parser("health", help="what the watchdog has parked, and why")
    health.add_argument("--state-root", default=None)
    health.add_argument("--json", action="store_true")

    gaps = sub.add_parser("gaps", help="the runs that went missing, newest first")
    gaps.add_argument("--state-root", default=None)
    gaps.add_argument("--json", action="store_true")

    resume = sub.add_parser("resume", help="clear a job's watchdog stop and let it run again")
    resume.add_argument("job", help="the job name, as the manifest names it")
    resume.add_argument("--state-root", default=None)

    mig = sub.add_parser("migrate", help="move jobs and runner state out of a clone into the runner home")
    mig.add_argument("--from", dest="clone", default=None,
                     help="the clone whose .harness/ holds the jobs (default: the recorded one)")
    mig.add_argument("--check", action="store_true", help="say whether the move could run now; write nothing")
    return p


def _recorded_clone() -> Optional[Path]:
    """The clone `migrate` moves from when none is named: this tree when it
    holds jobs, else the one the installer recorded."""
    if (_REPO_ROOT / ".harness" / "jobs").is_dir():
        return _REPO_ROOT
    prefix = Path(os.environ.get("AGENTM_INSTALL_PREFIX") or Path.home() / ".claude")
    try:
        cfg = json.loads((prefix / ".agentm-config.json").read_text(encoding="utf-8"))
        roots = [(cfg.get("source_clones") or {}).get("agentm"), os.path.dirname(cfg.get("installer_source") or "")]
    except (OSError, ValueError, AttributeError, TypeError):
        return None
    return next((Path(r).expanduser() for r in roots
                 if r and (Path(r).expanduser() / ".harness" / "jobs").is_dir()), None)


def _migrate(ns) -> int:
    clone = Path(ns.clone).expanduser().absolute() if ns.clone else _recorded_clone()
    try:
        r = home_mod.migrate(clone, check=ns.check)
    except home_mod.MigrationError as e:
        print(f"agentm-runner: {e}", file=sys.stderr)
        return 1
    if ns.check:
        return 0
    if r["already"]:
        print(f"agentm-runner: already in {r['home']}; {len(r['state'])} newer state file(s) brought over")
        return 0
    print(f"agentm-runner: moved {len(r['jobs'])} job(s) and {len(r['state'])} state file(s) to {r['home']}")
    for name in r["rewritten"]:
        print(f"  {name}: its command no longer runs engine code from the clone")
    for name in r["names_clone"]:
        print(f"  {name}: still names the clone, as its input")
    return 0


def main(argv=None) -> int:
    ns = _build_parser().parse_args(argv)
    if ns.cmd == "migrate":
        return _migrate(ns)

    if ns.cmd == "run":
        jobs_dir = Path(ns.jobs_dir) if ns.jobs_dir else home_mod.jobs_dir(_REPO_ROOT)
        if not ns.jobs_dir and os.environ.get("AGENTM_RUNNER_HOME") and not jobs_dir.is_dir():
            # A fresh install has no jobs folder and that is no error; a runner
            # home someone named and that has none is a wrong path, and running
            # nothing would look like a quiet night.
            print(f"agentm-runner: AGENTM_RUNNER_HOME is set and {jobs_dir} is missing", file=sys.stderr)
            return 3
        try:
            report = cycle_mod.run_cycle(
                jobs_dir,
                harness_dir=Path(ns.harness_dir) if ns.harness_dir else home_mod.budget_dir(_REPO_ROOT),
                report_path=Path(ns.report_path),
                state_root=Path(ns.state_root) if ns.state_root else None,
                strict=ns.strict,
                clone_repo=Path(ns.clone) if ns.clone else None,
            )
        except manifest_mod.ManifestError as e:  # --strict only
            print(f"agentm-runner: {e}", file=sys.stderr)
            return 3
        print(json.dumps(cycle_mod.report_summary(report), indent=2))
        if report.refused and report.loaded == 0:
            names = ", ".join(r["file"] for r in report.refused)
            print(f"agentm-runner: no manifest loaded — refused {len(report.refused)}: {names}", file=sys.stderr)
            return 3
        return 0

    state_root = Path(ns.state_root) if ns.state_root else None

    if ns.cmd == "health":
        stopped = watchdog_mod.stopped_jobs(state_root=state_root)
        if ns.json:
            print(json.dumps([{"job": n, **r} for n, r in stopped], indent=2))
        elif not stopped:
            print("agentm-runner: nothing parked — every job is free to run.")
        else:
            print(f"agentm-runner: {len(stopped)} job(s) parked at the watchdog's "
                  f"stop rung and will not run until resumed:\n")
            for name, record in stopped:
                last = record.get("last_success")
                when = (datetime.fromtimestamp(last, timezone.utc)
                        .strftime("%Y-%m-%d") if last else "never")
                print(f"  {name} — {record.get('consecutive_failures', 0)} "
                      f"consecutive failures, last success {when}")
            print("\nResume one with: agentm-runner.sh resume <job>")
        # Parked jobs are a state to report, not an error to exit on: this is
        # the surface that says so, and a non-zero exit would make every caller
        # treat "something is parked" as "the runner is broken".
        return 0

    if ns.cmd == "gaps":
        record = gaps_mod.read(state_root)
        found = sorted(record["gaps"], key=lambda g: g.get("due_at") or 0, reverse=True)
        through = record["checked_through"]
        if ns.json:
            print(json.dumps({"checked_through": through, "gaps": found}, indent=2))
        elif through is None:
            print("agentm-runner: no cycle has checked for missed runs yet.")
        else:
            when = datetime.fromtimestamp(through).strftime("%Y-%m-%d %H:%M")
            print(f"agentm-runner: {len(found)} missed run(s) on record, checked through {when}.")
            for g in found:
                print(f"  {g['date']} {g['job']} ({g['why']})")
        # A record to read, as `health` is: missed runs are not an error.
        return 0

    if ns.cmd == "resume":
        record = watchdog_mod.read_health(ns.job, state_root=state_root)
        rung = record.get("rung", "healthy")
        existed = watchdog_mod.clear(ns.job, state_root=state_root)
        if not existed:
            print(f"agentm-runner: {ns.job} had no watchdog record; it was already "
                  "free to run.")
        else:
            print(f"agentm-runner: {ns.job} cleared from `{rung}` "
                  f"({record.get('consecutive_failures', 0)} consecutive failures) "
                  "— it runs at its next due cycle.")
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
