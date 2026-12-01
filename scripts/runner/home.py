"""Where the runner's jobs and state live, and the move out of the clone (task 209).

The runner home is `$AGENTM_RUNNER_HOME`, else `~/.agentm/runner`:

    jobs/          the job manifests this machine runs
    budget.yaml    the daily spend ceiling, when set
    state/         markers, watchdog records, last-cycle.json, digest.jsonl

It is per-machine data that outlives any release, so it is not in the release.

Until task 211 a machine that has not migrated keeps what it has: jobs and the
budget in `<tree>/.harness/`, state in `~/.cache/agentm/runner`. `migrate` makes
`jobs/` last, so an interrupted move leaves the machine on the old setup.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Optional

from . import manifest as manifest_mod
from . import state as state_mod

# A clone's engine code, as a command may spell it. `--project-root <clone>`
# names the clone itself and is left alone: there the clone is the job's input.
_ENGINE_DIRS = ("scripts", "harness", "templates", "adapters")


class MigrationError(RuntimeError):
    """The move was refused or could not be finished; nothing was switched."""


def jobs_dir(tree: Path) -> Path:
    return state_mod.runner_home() / "jobs" if state_mod.home_in_use() else Path(tree) / ".harness" / "jobs"


def budget_dir(tree: Path) -> Path:
    """The directory that holds `budget.yaml`."""
    return state_mod.runner_home() if state_mod.home_in_use() else Path(tree) / ".harness"


# ── the move ─────────────────────────────────────────────────────────────────

def _clone_spellings(clone: Path) -> list[str]:
    """Every way a job on this machine may write the clone's path, longest first."""
    out = {str(clone), os.path.realpath(clone)}
    home = str(Path.home())
    for p in list(out):
        if p.startswith(home + os.sep):
            rest = p[len(home):]
            out |= {"~" + rest, "$HOME" + rest, "${HOME}" + rest}
    return sorted(out, key=len, reverse=True)


def rewrite_command(command: str, clone: Path) -> str:
    """`command` with the clone's engine code named by `$AGENTM_ROOT`, the tree
    the runner runs from, and a bare `..` argument (the clone itself, seen from
    the `scripts/` a job starts in) named by the clone's own path."""
    paths = "|".join(re.escape(p) for p in _clone_spellings(clone))
    command = re.sub(rf"(?:{paths})(?=/(?:{'|'.join(_ENGINE_DIRS)})/)", "$AGENTM_ROOT", command)
    return re.sub(r"(?<=\s)\.\.(?=\s|$)", lambda _: shlex.quote(str(clone)), command)


def _rewrite_text(text: str, clone: Path) -> str:
    """The manifest text with its command rewritten, comments left as they are."""
    return "\n".join(line if line.lstrip().startswith("#") else rewrite_command(line, clone)
                     for line in text.split("\n"))


def _mentions_clone(command: str, clone: Path) -> bool:
    return any(p in command for p in _clone_spellings(clone))


def _copy_jobs(src: Path, dst: Path, clone: Path) -> tuple[list[str], list[str]]:
    """Copy every manifest; returns (names rewritten, names that still name the
    clone). Each copy must load to the job it came from, its command aside."""
    changed: list[str] = []
    subjects: list[str] = []
    for p in manifest_mod._manifest_paths(src):
        text = p.read_text(encoding="utf-8")
        new = _rewrite_text(text, clone)
        out = dst / p.name
        out.write_text(new, encoding="utf-8")
        shutil.copystat(p, out)
        try:
            before = manifest_mod._load_one(p)
        except manifest_mod.ManifestError:
            # Refused where it is, so refused where it goes; the cycle report
            # names it there as it does here.
            continue
        after = manifest_mod._load_one(out)
        want = replace(before, command=rewrite_command(before.command, clone), path=out)
        if after != want:
            raise MigrationError(f"{p.name}: its copy does not load to the same job; move it by hand")
        if after.command != before.command:
            changed.append(p.name)
        if _mentions_clone(after.command, clone):
            subjects.append(p.name)
    return changed, subjects


def _cycle_running(old_state: Path) -> Optional[str]:
    """The job a cycle is in the middle of: one marked since the last finished
    cycle began. A cycle stamps every marker with the time it began, so a job it
    has already finished shows it as well as the one it is running."""
    try:
        last = float(json.loads((old_state / "last-cycle.json").read_text(encoding="utf-8")).get("at") or 0)
    except (OSError, ValueError, AttributeError, TypeError):
        last = 0.0
    for p in sorted(old_state.glob("*.json")):
        if p.name == "last-cycle.json" or p.name.endswith(".watchdog.json"):
            continue
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(m, dict) and float(m.get("started_at") or m.get("last_run") or 0) > last:
            return p.stem
    return None


def _reconcile_state(old_state: Path, new_state: Path) -> list[str]:
    """Copy each state file that is newer in the old place than in the new one.
    The newest record of a job wins, so running this again changes nothing until
    the old place moves on."""
    copied = []
    for p in sorted(old_state.iterdir()) if old_state.is_dir() else []:
        if p.suffix not in (".json", ".jsonl") or not p.is_file():
            continue
        out = new_state / p.name
        # A marker is replaced whole, so the newer one is the record. The digest
        # is appended to, so one already here is never replaced.
        if out.exists() and (p.suffix == ".jsonl" or out.stat().st_mtime_ns >= p.stat().st_mtime_ns):
            continue
        fd, tmp = tempfile.mkstemp(dir=new_state, prefix=f".{p.name}.")
        os.close(fd)
        shutil.copy2(p, tmp)
        os.replace(tmp, out)
        copied.append(p.name)
    return copied


def migrate(clone: Optional[Path], *, check: bool = False) -> dict:
    """Move this machine's jobs and runner state out of `clone` into the runner
    home. Repeatable: a machine already moved only has its state reconciled. The
    old folders are left in place. `check` stops before anything is written."""
    home = state_mod.runner_home()
    old_state = state_mod.legacy_state_root()
    busy = _cycle_running(old_state)
    if busy is not None:
        raise MigrationError(f"a cycle is running ({busy}); run this again when it has finished")

    jobs = home / "jobs"
    if jobs.is_dir() and not (home / "state").is_dir():
        raise MigrationError(f"{jobs} exists but nothing has moved here; move its files aside and run this again")
    report: dict = {"home": str(home), "already": jobs.is_dir(), "jobs": [], "rewritten": [],
                    "names_clone": [], "state": []}
    if not report["already"] and not (clone and manifest_mod._manifest_paths(Path(clone) / ".harness" / "jobs")):
        # An empty home is right only on a machine that never ran a job.
        ran = sorted(old_state.glob("*.json")) if old_state.is_dir() else []
        if clone or ran:
            raise MigrationError(f"no jobs found in {Path(clone) / '.harness' / 'jobs' if clone else 'any recorded clone'}; "
                                 "name the clone that holds them with --from")
    if check:
        return report
    if not report["already"]:
        (home / "state").mkdir(parents=True, exist_ok=True)
        staged = Path(tempfile.mkdtemp(dir=home, prefix=".jobs."))
        try:
            src = Path(clone) / ".harness" if clone else None
            if src is not None and (src / "jobs").is_dir():
                report["rewritten"], report["names_clone"] = _copy_jobs(src / "jobs", staged, Path(clone))
                report["jobs"] = sorted(p.name for p in staged.iterdir())
            if src is not None and (src / "budget.yaml").is_file() and not (home / "budget.yaml").exists():
                shutil.copy2(src / "budget.yaml", home / "budget.yaml")
            report["state"] = _reconcile_state(old_state, home / "state")
            staged.chmod(0o755)
            os.rename(staged, jobs)  # the switch
        except BaseException:
            shutil.rmtree(staged, ignore_errors=True)
            raise
    report["state"] = sorted(set(report["state"]) | set(_reconcile_state(old_state, home / "state")))
    return report
