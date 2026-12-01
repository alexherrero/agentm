"""What each job was due to do, against what ran (agentm-runner.md, Safety).

A machine that is off runs nothing and says nothing, and the runner's own catch-up
is quiet about what it skipped: on 2026-11-28 a system update shut the machine
down at 02:09, no night ran, and nothing said so. Each cycle starts by working
out which slots closed since the cycle before with no run in them, and keeps
them in `missed-runs.json` beside the markers. It records and never alerts:
going quiet is not urgent.

A slot is a gap when its time to run has passed with no run in it:

* a job with a `window`, daily or more often, has until the window closes;
* a job that runs less often than daily has its `lookback`, up to its next slot,
  because catching up a day later is what its lookback is for;
* any other job has its `lookback`.

So a late run inside its window is not a gap, and neither is a catch-up a job's
own lookback allows. A run that failed ran: the watchdog and the retry carry
that. A run that started and was cut off did not.

A daily job with a window owes every night, so its slots count from its last real
run and step by the calendar. Read from the runner's own next due time, a
`missed` re-anchor would hide the night it skipped, and a night that loses an hour
would lose its slot. Any other job owes what the runner scheduled, re-anchors
included: its missed slot was recorded before the re-anchor, in the same cycle.

Only a job with a marker, that is enabled and not a dry run, is read; a job that
has never run has no slot to count from. A job owes nothing from before it was
switched on, as seen by the checks. A job whose manifest is refused keeps its
place, so the time it was refused is worked out when it loads again.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from . import cycle as cycle_mod
from . import manifest as manifest_mod
from . import state as state_mod

RECORD_NAME = "missed-runs.json"
KEEP_SECONDS = 90 * 86400
_DAY = 86400


def record_path(state_root: Optional[Path] = None) -> Path:
    return state_mod._state_dir(state_root) / RECORD_NAME


def read(state_root: Optional[Path] = None) -> dict:
    """`{"checked_through": epoch or None, "gaps": [...], "jobs": {...}}`.

    `jobs` is each job being watched: `since`, when it was first seen switched
    on, and `through`, the check its slots are worked out up to."""
    try:
        data = json.loads(record_path(state_root).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = None
    if not isinstance(data, dict):
        data = {}
    through, gaps, jobs = (data.get(k) for k in ("checked_through", "gaps", "jobs"))
    return {
        "checked_through": through if isinstance(through, (int, float)) else None,
        "gaps": gaps if isinstance(gaps, list) else [],
        "jobs": jobs if isinstance(jobs, dict) else {},
    }


def _deadline(job: manifest_mod.JobManifest, slot: float) -> float:
    window = job.window_minutes
    if window is not None and job.interval_seconds <= _DAY:
        start, end = window
        t = datetime.fromtimestamp(slot)
        # The close that follows this slot's opening, in calendar time.
        close = t.replace(hour=end // 60, minute=end % 60, second=0, microsecond=0)
        if close.timestamp() <= slot:
            close = close + timedelta(days=1)
        return close.timestamp()
    if job.interval_seconds > _DAY:
        return slot + min(job.lookback_seconds, job.interval_seconds)
    return slot + job.lookback_seconds


def _nightly(job: manifest_mod.JobManifest) -> bool:
    return job.window is not None and job.interval_seconds == _DAY


def _slot_after(job: manifest_mod.JobManifest, at: float) -> float:
    """The slot after a run, or a slot, at `at`."""
    if _nightly(job) and cycle_mod.in_window(job.window_minutes, at):
        return cycle_mod._next_opening(job.window_minutes, at)
    return cycle_mod._next_due(job, at)


def missed_slots(job: manifest_mod.JobManifest, marker: dict, *,
                 since: float, now: float) -> list:
    """`(slot, deadline, started)` for each slot of `job` whose deadline fell in
    `(since, now]` with no run since the marker's last one."""
    if state_mod.is_orphaned_start(marker):
        # The run this marker names never finished; the slot it was serving is
        # the first one owed.
        started = marker.get("started_at")
        if not isinstance(started, (int, float)):
            return []
        slot, cut_off = float(started), True
    else:
        if _nightly(job) and state_mod.was_last_advance_a_miss(marker):
            anchor = state_mod.last_real_run_epoch(marker)
        else:
            anchor = cycle_mod._anchor(job, marker)
        if anchor is None:
            return []
        slot, cut_off = _slot_after(job, anchor), False
    out = []
    while slot <= now:
        deadline = _deadline(job, slot)
        if since < deadline <= now:
            out.append((slot, deadline, cut_off))
        if job.interval_seconds < _DAY:
            # An hourly job off for a night is one gap, not eight.
            break
        following = _slot_after(job, slot)
        if following <= slot:
            break
        slot, cut_off = following, False
    return out


def check(jobs: list, *, now: float, state_root: Optional[Path] = None,
          refused: tuple = ()) -> list:
    """Record what went missing since the last check, and return it.

    Called at the start of a cycle, before anything runs: the markers still say
    what the last cycle left. The first check that sees a job only notes it.
    `refused` names the jobs whose manifest did not load this cycle.
    """
    record = read(state_root)
    last_check = record["checked_through"]
    known = {(g.get("job"), g.get("due_at")) for g in record["gaps"]}
    watched = {name: seen for name, seen in record["jobs"].items() if name in refused}
    found = []
    for job in jobs:
        if not job.enabled or job.dry_run:
            continue
        seen = record["jobs"].get(job.name)
        if last_check is None or not isinstance(seen, dict) or not all(
                isinstance(seen.get(k), (int, float)) for k in ("since", "through")):
            watched[job.name] = {"since": now, "through": now}
            continue
        watched[job.name] = {"since": seen["since"], "through": now}
        marker = state_mod.read_marker(job.name, state_root=state_root)
        for slot, deadline, cut_off in missed_slots(
                job, marker, since=seen["through"], now=now):
            if slot < seen["since"] or (job.name, slot) in known:
                continue
            found.append({
                "job": job.name,
                "date": datetime.fromtimestamp(slot).strftime("%Y-%m-%d"),
                "due_at": slot,
                "deadline": deadline,
                "noticed_at": now,
                # "cut-off": it started and never finished. "skipped": the
                # runner was cycling while it was due. "no-cycle": the
                # runner did not cycle at all.
                "why": ("cut-off" if cut_off
                        else "skipped" if last_check >= slot else "no-cycle"),
            })
    gaps = [g for g in record["gaps"]
            if now - float(g.get("deadline") or 0) <= KEEP_SECONDS] + found
    p = record_path(state_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"checked_through": now, "jobs": watched, "gaps": gaps},
                              indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return found
