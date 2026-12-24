#!/usr/bin/env python3
"""The proof page's history: four small series, each by date.

  * **failed_hooks**: hook runs, and how many failed, on each of the last 14 full days.
  * **cards**: cards in memory, on each of the last 30 days and today.
  * **night_cost**: what a night's calls cost, and that night's own cap, 14 nights.
  * **job_runs**: jobs the runner ran, and how many ended in a fault, 14 full days.

A series is `{"from", "to", "points"}`, its points oldest first. **A date with no
record has no point.** It is never a zero: a day nobody measured is not a day on
which nothing went wrong. A series whose source can't be read is None.

# The hook counts are kept

They come from session transcripts, which is gigabytes for a fortnight. A day
that is over doesn't change, so its count is kept in `proof-page/hook-days.json`
and only days not kept yet are read. A day that couldn't be read is tried again
a day later, not every hour. Reading by hand (`fill=False`) shows the days that
are kept, and reads and writes nothing.
"""
from __future__ import annotations

import datetime
import json
import pathlib
import sys
from typing import Callable, Iterable, Optional

_HERE = pathlib.Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import canary  # noqa: E402,F401  (puts the memory skill's scripts on the path)
import night_records as nr  # noqa: E402
import spend_ledger  # noqa: E402

import crickets_row  # noqa: E402
import report_history  # noqa: E402

HOOK_DAYS, CARD_DAYS, COST_NIGHTS, JOB_DAYS = 14, 30, 14, 14
FOLDER, KEPT = "proof-page", "hook-days.json"
DIGEST = "digest.jsonl"
# The nightly corpus report, and the reading in it that counts the cards.
REPORT, READING = "health-scorecard", "class populations"
# What the runner calls a job that says "not yet, try again": not a fault.
NOT_READY_EXIT = 75
SETTLED, TRY_AGAIN = 3600.0, 86400.0
MAX_COUNT = 1_000_000


def _dates(last: datetime.date, n: int) -> list:
    return [(last - datetime.timedelta(days=i)).isoformat() for i in range(n - 1, -1, -1)]


def _series(dates: list, points: dict) -> dict:
    return {"from": dates[0], "to": dates[-1], "points": [{"date": d, **points[d]} for d in dates if d in points]}


def _count(v) -> Optional[int]:
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX_COUNT else None


def _today(now: float) -> datetime.date:
    return datetime.date.fromtimestamp(now)


# ── hooks ────────────────────────────────────────────────────────────────────

def _kept(state: pathlib.Path, now: float) -> dict:
    """The days kept so far. Anything in the file that isn't a day's counts is
    left out, so that day is read again."""
    rec = nr.read(state / FOLDER / KEPT) or {}
    out = {}
    for day, v in (rec["days"].items() if isinstance(rec.get("days"), dict) else ()):
        if not isinstance(v, dict):
            continue
        runs, failed, tried = _count(v.get("runs")), _count(v.get("failed")), v.get("tried")
        if runs is not None and failed is not None and failed <= runs:
            out[day] = {"runs": runs, "failed": failed}
        elif isinstance(tried, (int, float)) and not isinstance(tried, bool) and 0 <= tried <= now + 60:
            out[day] = {"tried": tried}
    return out


def failed_hooks(state: pathlib.Path, now: float, yesterday: Optional[dict], *, fill: bool) -> dict:
    """`yesterday` is what the crickets row has just counted, so the page never
    shows two answers for that day; None when it couldn't."""
    last = _today(now) - datetime.timedelta(days=1)
    dates = _dates(last, HOOK_DAYS)
    was = _kept(state, now)
    have = {d: v for d, v in was.items() if d in dates}
    if yesterday is not None:
        have[dates[-1]] = {"runs": yesterday["runs"], "failed": yesterday["failed"]}
    if fill:
        owed = [d for d in dates if d not in have or ("tried" in have[d] and not 0 <= now - have[d]["tried"] < TRY_AGAIN)]
        got = crickets_row.hooks_by_day(crickets_row._transcripts_root(), map(datetime.date.fromisoformat, owed), now)
        for day, hooks in got.items():
            c = hooks.counts()
            have[day.isoformat()] = {"tried": now} if hooks.unreadable else {"runs": c["runs"], "failed": c["failed"]}
        # Just after midnight a session may still be writing the day's last line.
        midnight = nr.morning(dates[-1], 0)
        keep = {d: v for d, v in have.items() if d != dates[-1] or now - midnight >= SETTLED}
        if keep != was:
            nr.write(state / FOLDER / KEPT, {"days": keep})
    # A day with no hook at all is a day with no session: nothing to chart.
    return _series(dates, {d: v for d, v in have.items() if v.get("runs")})


# ── cards, cost, jobs ────────────────────────────────────────────────────────

def cards(memory_root: Optional[pathlib.Path], now: float) -> Optional[dict]:
    if memory_root is None:
        return None
    points = {}
    for rec in report_history.read_rows(pathlib.Path(memory_root) / "diagnostics" / "health", REPORT):
        for section in rec["sections"] if isinstance(rec.get("sections"), list) else ():
            readings = section.get("readings") if isinstance(section, dict) else None
            for reading in readings if isinstance(readings, list) else ():
                n = _count(reading.get("value")) if isinstance(reading, dict) and reading.get("label") == READING else None
                if n is not None and isinstance(rec["date"], str):
                    points[rec["date"]] = {"cards": n}
    return _series(_dates(_today(now), CARD_DAYS + 1), points)


def night_cost(state: pathlib.Path, now: float) -> Optional[dict]:
    """Nights whose window has closed. Tonight's would read as a cheap night."""
    points = {}
    try:
        nights = spend_ledger._read(state / spend_ledger.LEDGER_NAME)["nights"]
    except (spend_ledger.Stopped, RecursionError):
        return None
    for night, n in nights.items():
        spent, cap = (spend_ledger._number(n.get(k)) for k in ("spent_usd", "cap_usd")) if isinstance(n, dict) else (None, None)
        if spent is not None and cap is not None:
            points[night] = {"spent_usd": round(spent, 2), "cap_usd": round(cap, 2)}
    return _series(_dates(datetime.date.fromisoformat(nr.due_night(now)), COST_NIGHTS), points)


def job_runs(state: pathlib.Path, now: float, finders: Iterable[str]) -> Optional[dict]:
    """`finders` are checks that exit non-zero to report what they found. As on
    the jobs row, that is not a broken job."""
    dates = _dates(_today(now) - datetime.timedelta(days=1), JOB_DAYS)
    points: dict = {}
    try:
        lines = (state / DIGEST).read_bytes().splitlines()
    except FileNotFoundError:
        lines = []
    except OSError:
        return None
    for line in lines:
        try:
            rec = json.loads(line)
            if rec["ran"] is not True or rec.get("dry_run"):
                continue
            day = _today(rec["ts"]).isoformat()
            fault = rec.get("exit_code") not in (0, NOT_READY_EXIT) and rec.get("job") not in finders
        except (ValueError, KeyError, TypeError, OverflowError, OSError, RecursionError):
            continue  # a torn line, or one that says no time
        p = points.setdefault(day, {"runs": 0, "faults": 0})
        p["runs"] += 1
        p["faults"] += fault
    return _series(dates, points)


def build(*, state: pathlib.Path, memory_root: Optional[pathlib.Path], now: float, yesterday: Optional[dict],
          finders: Iterable[str], fill: bool) -> dict:
    """All four. One that can't be worked out is None and the page says so; it
    never takes the page down."""
    def tried(work: Callable) -> Optional[dict]:
        try:
            return work()
        except Exception:  # noqa: BLE001 — a chart is worth less than the page it is on
            return None
    return {"failed_hooks": tried(lambda: failed_hooks(state, now, yesterday, fill=fill)),
            "cards": tried(lambda: cards(memory_root, now)),
            "night_cost": tried(lambda: night_cost(state, now)),
            "job_runs": tried(lambda: job_runs(state, now, finders))}
