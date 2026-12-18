#!/usr/bin/env python3
"""recall_row.py — the proof page's "recall in sessions" row, from dreaming's records.

The question the row answers: **over the last seven nights, did recall give
sessions what the vault already held?** It answers from the records
`recall_misses.py` writes at the end of each lesson-compile night
(`<engine state>/recall-misses/<night>.json`): how many matches recall *missed*,
how many it *gave* that the session didn't use, and how many it couldn't tell
(*unknown*). It makes no model call, runs no job of its own and spends nothing.
It only reads those records; it never changes their shape.

The row reads one of four states, checked in this order:

  * **FAILED** — a night in the window the lesson compile ran and left no
    record, or a record that can't be read. A record that can't be read is
    never counted as zero.
  * **STALE** — no record from the last seven nights.
  * **UNCHECKED** — the counts are fresh, but the operator has not yet accepted
    the sorter's back-test. Until they do, the counts are shown as they are and
    the row is never PROVEN.
  * **PROVEN** — fresh counts, and the operator accepted the back-test.

The operator accepts the back-test by setting `plugins.autonomy.recall_counts_accepted`
in `.agentm-config.json` to the date they did (`YYYY-MM-DD`). A value that isn't
a date, or a date still to come, is not an acceptance.

Nights before the sorter's first record are not counted as missing: the
compile ran for weeks before the sorter existed.

    recall_row.py           # the row, one line
    recall_row.py --json    # the row as JSON
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import recall_misses  # noqa: E402

ROW = "recall in sessions"
CONFIG_KEY = "plugins.autonomy.recall_counts_accepted"
WINDOW_NIGHTS = 7
KINDS = recall_misses.KINDS  # missed, given_unused, unknown

PROVEN, FAILED, STALE, UNCHECKED = "PROVEN", "FAILED", "STALE", "UNCHECKED"

_NIGHT_FILE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.json$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# A night's count past this is not a count: the record is read as broken.
MAX_COUNT = 100_000
# A compile run this recent may still be writing its record.
SETTLE_SECONDS = 3600
# What reading a file can raise: a bad file, bad JSON, or JSON nested deeper
# than the interpreter will follow.
_UNREADABLE = (OSError, ValueError, RecursionError)


def _install_prefix() -> Path:
    return Path(os.environ.get("AGENTM_INSTALL_PREFIX") or (Path.home() / ".claude"))


def accepted_on(install_prefix: Optional[Path] = None) -> Optional[str]:
    """The configured acceptance date, as written, or None."""
    p = (install_prefix or _install_prefix()) / ".agentm-config.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    v = data.get(CONFIG_KEY) if isinstance(data, dict) else None
    return v if isinstance(v, str) else None


def _date(text) -> Optional[date]:
    if not isinstance(text, str) or not _DATE.match(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _count(v) -> Optional[int]:
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX_COUNT else None


def _read_record(path: Path, night: str) -> Optional[dict]:
    """The record's three counts, or None when it can't be read as a night's
    record: bad JSON, the wrong night, or a count that isn't a whole number."""
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except _UNREADABLE:
        return None
    if not isinstance(rec, dict) or rec.get("night") != night:
        return None
    counts = rec.get("counts")
    if not isinstance(counts, dict):
        return None
    out = {k: _count(counts.get(k)) for k in KINDS}
    return out if all(v is not None for v in out.values()) else None


def _compile_nights(runs_path: Path, now: float) -> set:
    """Every night the lesson compile recorded a run, named as the sorter names
    them, leaving out a night whose newest run is under an hour old (the sorter
    writes its record just after). A line that can't be read is skipped, as the
    sorter skips it."""
    try:
        lines = runs_path.read_text(encoding="utf-8").splitlines()
    except _UNREADABLE:
        return set()
    newest = {}
    for line in lines:
        try:
            rec = json.loads(line)
            at = recall_misses._ts(rec.get("at")) if isinstance(rec, dict) else None
            if at is None:
                continue
            night, stamp = recall_misses.night_of(at).isoformat(), at.timestamp()
        except (*_UNREADABLE, OverflowError):
            continue
        newest[night] = max(stamp, newest.get(night, stamp))
    return {n for n, stamp in newest.items() if now - stamp >= SETTLE_SECONDS}


def row(*, now: Optional[float] = None, records_dir: Optional[Path] = None,
        runs_path: Optional[Path] = None, accepted: Optional[str] = None,
        install_prefix: Optional[Path] = None) -> dict:
    """The row. `accepted` stands in for the configured acceptance in tests;
    left out, the config is read."""
    now = time.time() if now is None else now
    records_dir = records_dir or recall_misses.state_dir()
    runs_path = runs_path or recall_misses.runs_path()
    if accepted is None:
        accepted = accepted_on(install_prefix)
    today = date.fromtimestamp(now)
    window = [(today - timedelta(days=i)).isoformat() for i in range(WINDOW_NIGHTS)]

    on_disk = set()
    try:
        for p in records_dir.iterdir():
            m = _NIGHT_FILE.match(p.name)
            if m and p.is_file():
                on_disk.add(m.group(1))
    except OSError:
        pass
    first = min(on_disk) if on_disk else None

    nights, unreadable = {}, []
    for night in window:
        if night in on_disk:
            got = _read_record(records_dir / f"{night}.json", night)
            if got is None:
                unreadable.append(night)
            else:
                nights[night] = got
    compiled = _compile_nights(runs_path, now)
    unrecorded = sorted(n for n in window
                        if n in compiled and n not in on_disk and first is not None and n >= first)

    totals = {k: sum(c[k] for c in nights.values()) for k in KINDS}
    newest = max(nights) if nights else None
    acc = _date(accepted)
    is_accepted = acc is not None and acc <= today

    if unreadable or unrecorded:
        state = FAILED
        why = []
        if unrecorded:
            why.append("the lesson compile ran with no record on " + ", ".join(unrecorded))
        if unreadable:
            why.append("the record can't be read for " + ", ".join(sorted(unreadable)))
        why = "; ".join(why)
    elif not nights:
        state = STALE
        why = (f"no record from the last {WINDOW_NIGHTS} nights"
               + (f"; the newest is {max(on_disk)}" if on_disk else "; the sorter has written none"))
    elif not is_accepted:
        state = UNCHECKED
        why = f"the operator hasn't accepted the sorter's back-test ({CONFIG_KEY})"
    else:
        state = PROVEN
        why = f"accepted {acc.isoformat()}"

    return {
        "row": ROW,
        "state": state,
        "evidence": newest,
        "window": {"from": window[-1], "to": window[0]},
        "nights": len(nights),
        "totals": None if state == FAILED else totals,
        "unrecorded": unrecorded,
        "unreadable": sorted(unreadable),
        "accepted": acc.isoformat() if is_accepted else None,
        "why": why,
    }


def numbers(r: dict) -> dict:
    """The row as numbers for the metrics pusher. A night that should have a
    usable record and doesn't is counted; the three counts are left out then,
    never sent as zero."""
    out = {
        "recall_nights_7d": r["nights"],
        "recall_bad_nights_7d": len(r["unrecorded"]) + len(r["unreadable"]),
    }
    if r["totals"] is not None and r["nights"]:
        out["recall_missed_7d"] = r["totals"]["missed"]
        out["recall_given_unused_7d"] = r["totals"]["given_unused"]
        out["recall_unknown_7d"] = r["totals"]["unknown"]
    return out


def render(r: dict) -> str:
    head = f"{ROW}: {r['state']}"
    if r["evidence"]:
        head += f" (newest record {r['evidence']})"
    if r["totals"] is not None and r["nights"]:
        t = r["totals"]
        head += (f" — {r['window']['from']} to {r['window']['to']}, {r['nights']} nights: "
                 f"{t['missed']} missed, {t['given_unused']} given but unused, {t['unknown']} unknown")
    why = r["why"]
    return f"{head}. {why[:1].upper()}{why[1:]}."


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--json", action="store_true", help="print the row as JSON")
    args = ap.parse_args(argv)
    r = row()
    print(json.dumps(r, sort_keys=True) if args.json else render(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
