#!/usr/bin/env python3
"""What the nightly checks share: their records, and which night is current.

A check writes one JSON record a night, `<check>/<night>.json` in the runner's
state folder, named as the spend ledger names a night (noon to noon, local
time). A row on the proof page may only speak for the night that is due: the
newest night whose window (02:00-06:00) has closed, or tonight's as soon as its
record is there. An older record is out of date, whatever it says.

A run by hand to try a check out (`--try`) keeps its record apart, in
`<check>/try.json`, which no row reads: an evening's try must not stand in for
the night that follows it.
"""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import re
import sys
import time
from typing import Iterable, Optional

_HERE = pathlib.Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import spend_ledger  # noqa: E402

PROVEN, FAILED, STALE, UNCHECKED = "PROVEN", "FAILED", "STALE", "UNCHECKED"
# When the night's window closes, local time. A night with no record by then
# has missed its check, so the night before stops being the current one.
WINDOW_OPENS_HOUR, WINDOW_CLOSES_HOUR = 2, 6
KEEP_NIGHTS = 90
TRY = "try"
_UNREADABLE = (OSError, ValueError, RecursionError)


def folder(check: str, state: Optional[pathlib.Path] = None) -> pathlib.Path:
    return (pathlib.Path(state) if state else spend_ledger.default_state_dir()) / check


def path(check: str, night: str, state: Optional[pathlib.Path] = None) -> pathlib.Path:
    return folder(check, state) / f"{night}.json"


def write(p: pathlib.Path, data: dict) -> None:
    """The whole file or none of it."""
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def read(p: pathlib.Path) -> Optional[dict]:
    """The record, or None when there is none or it can't be read as one."""
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except _UNREADABLE:
        return None
    return data if isinstance(data, dict) else None


def safe_output() -> None:
    """Let a character the terminal or pipe has no code for print as `?`. On
    Windows it would raise instead, after the work and before the cost line."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")


def no_card(front: str) -> bool:
    """Whether frontmatter is a page in the card folders that holds no memory:
    a folder's own index page, or the test card the daemon writes once a day."""
    return bool(re.search(r"^(?:kind: *['\"]?dir-index\b|probe: *['\"]?self-probe\b)", front, re.M))


def nights(check: str, state: Optional[pathlib.Path] = None) -> list:
    """Every night this check has a record for, oldest first."""
    out = []
    for p in folder(check, state).glob("*.json"):
        try:
            out.append(datetime.date.fromisoformat(p.stem).isoformat())
        except ValueError:
            continue
    return sorted(out)


def prune(check: str, state: Optional[pathlib.Path] = None, keep: int = KEEP_NIGHTS) -> None:
    for night in nights(check, state)[:-keep]:
        path(check, night, state).unlink(missing_ok=True)


def due_night(now: float) -> str:
    """The newest night whose window has closed."""
    t = datetime.datetime.fromtimestamp(now)
    morning = t.date() if t.hour >= WINDOW_CLOSES_HOUR else t.date() - datetime.timedelta(days=1)
    return (morning - datetime.timedelta(days=1)).isoformat()


def current(check: str, now: float, state: Optional[pathlib.Path] = None) -> str:
    """The night a row must speak for: tonight's once its record is there, else
    the one that is due."""
    tonight = spend_ledger.night_of(now)
    return tonight if path(check, tonight, state).is_file() else due_night(now)


def local_time(epoch) -> str:
    """`YYYY-MM-DD HH:MM`, local, for a moment kept as an epoch."""
    if isinstance(epoch, bool) or not isinstance(epoch, (int, float)):
        return "an unknown time"
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(epoch))
    except (OverflowError, ValueError, OSError):
        return "an unknown time"


def morning(night: str, hour: int) -> float:
    """That hour on the morning the night ends, local time, as an epoch."""
    d = datetime.date.fromisoformat(night) + datetime.timedelta(days=1)
    return datetime.datetime(d.year, d.month, d.day, hour).timestamp()


def opened(now: float) -> bool:
    """Whether the window of the night this moment belongs to has opened."""
    return now >= morning(spend_ledger.night_of(now), WINDOW_OPENS_HOUR)


def last_started(marker: dict) -> Optional[float]:
    """When a runner marker's job last really ran: a run still going or killed
    midway counts, a slot the runner skipped does not."""
    if marker.get("status") == "start":
        at = marker.get("started_at")
    else:
        at = marker.get("last_real_run", marker.get("last_run"))
    return None if isinstance(at, bool) or not isinstance(at, (int, float)) else at


def ran_on(night: str, jobs: Iterable[str], state: Optional[pathlib.Path] = None, *,
           after: float = 0.0) -> list:
    """Which of these runner jobs last ran in that night's window (and after
    the moment given), by the runner's own markers. A marker holds only its
    job's newest run."""
    root = pathlib.Path(state) if state else spend_ledger.default_state_dir()
    out = []
    for job in jobs:
        at = last_started(read(root / f"{job}.json") or {})
        if at is not None and at > after and (
                morning(night, WINDOW_OPENS_HOUR) <= at < morning(night, WINDOW_CLOSES_HOUR)):
            out.append(job)
    return out
