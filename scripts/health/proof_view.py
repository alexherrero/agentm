#!/usr/bin/env python3
"""`view.json`: the proof page as numbers alone, for another program to draw.

It holds numbers, states, dates, times and names from the fixed lists below. It
holds no sentence, note name, title, path, address or reason: those stay on this
machine, in the page itself. `SHAPE` is the whole list of what may be in it, and
`check` holds a file to that: one field or value more, and nothing is written.

    schema       1; it changes when a field changes its meaning or goes away
    built_at     when the page was built. Every time is epoch seconds
    links        the eight links in the page's order, each:
        key        jobs, capture, card_shape, card_quality, dreaming, search,
                   recall or crickets
        state      PROVEN, UNCHECKED, STALE or FAILED
        at         when its evidence is from, null when there is none
        until      when that evidence stops counting. Past it the link reads
                   STALE, whatever `state` says; null when it already does
        numbers    what its card draws (below), null when there is nothing current
    drills       the six weekly drills: key, link (the one that must turn), state,
                 at, until. PROVEN means the planted fault was seen
    series       four charts, each {from, to, points} or null when its source
                 can't be read. A date with no point has no record; it is not zero
        failed_hooks   date, runs, failed
        cards          date, cards
        night_cost     date (the night that began then), spent_usd, cap_usd
        job_runs       date, runs, faults
    missed       runs missed in the last `days` days, and older ones of a job that
                 still hasn't run. `jobs` has job, times and due_at (its newest)
                 for each job AgentM ships, `other` counts the runs of any other
                 job; null when the record can't be read
    checks       the night's spending: night, spent_usd and cap_usd, `stopped`,
                 the checks the cap stopped, and `stopped_no_price`, those a call
                 with no known price stopped; null when the ledger can't be read

`numbers`, by link; a count that isn't known is null:

    jobs          missed (in the last 7 days), older (missed before that, by a job
                  that still hasn't run), open (still counted against the link),
                  broken (jobs that failed, stopped, never ran or were refused)
    capture       stages (session, trace, card, removal), daemon_answers,
                  self_test, refused
    card_shape    notes, violations
    card_quality  new_good of new, older_true of older, older_compared
    dreaming      kept of had, changed
    search        stages (index, embed, ask, hidden), gate, slow, daemon_answers,
                  index_fresh
    recall        nights, missed, given_unused, unknown, accepted
    crickets      date, runs, failed, refused, by_event, by_exit, doctor (ok,
                  warn, fail, unverified)

A stage is passed, failed or not_reached; `self_test` and `gate` are passed,
failed or none. `by_event` and `by_exit` count the failed hooks under names from
`crickets_row.EVENTS` and `EXITS`, with "other" for anything else.
"""
from __future__ import annotations

import datetime
import json
import math
import os
import pathlib
import re
import sys
from typing import Callable, Optional

_HERE = pathlib.Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import canary  # noqa: E402,F401  (puts the memory skill's scripts on the path)
import night_records as nr  # noqa: E402
import spend_ledger  # noqa: E402

import crickets_row  # noqa: E402
import metrics_push  # noqa: E402

NAME = "view.json"
SCHEMA = 1
MISSED_DAYS = 7
MAX_COUNT, MAX_USD = 1_000_000, 1_000_000.0
LINKS = ("jobs", "capture", "card_shape", "card_quality", "dreaming", "search", "recall", "crickets")
DRILLS = ("dead_daemon", "lapsed_login", "missed_night", "lost_card", "stale_index", "refused_hook")


class Refused(ValueError):
    """Something that may not leave. The message names the field, not the value."""


# ── what may be in it ────────────────────────────────────────────────────────

def _is(ok: Callable) -> Callable:
    def rule(v, at: str) -> None:
        if not ok(v):
            raise Refused(f"{at} holds something that is not on the list")
    return rule


def _int(v) -> bool:
    return type(v) is int  # noqa: E721 — a bool is an int to isinstance


def _date(v) -> bool:
    try:
        return isinstance(v, str) and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", v, re.ASCII)) and bool(
            datetime.date.fromisoformat(v))
    except ValueError:
        return False


def _one_of(*names: str) -> Callable:
    return _is(lambda v: isinstance(v, str) and v in names)


def _maybe(rule) -> Callable:
    return lambda v, at: None if v is None else _hold(v, rule, at)


def _each(rule, most: int) -> Callable:
    def run(v, at: str) -> None:
        if not isinstance(v, list) or len(v) > most:
            raise Refused(f"{at} is not a list of at most {most}")
        for i, item in enumerate(v):
            _hold(item, rule, f"{at}[{i}]")
    return run


def _counts_of(*names: str) -> Callable:
    """Counts under some of these names."""
    def run(v, at: str) -> None:
        if not isinstance(v, dict) or not set(v) <= set(names):
            raise Refused(f"{at} has a name that is not on the list")
        for k, n in v.items():
            COUNT(n, f"{at}.{k}")
    return run


COUNT = _is(lambda v: _int(v) and 0 <= v <= MAX_COUNT)
TIME = _is(lambda v: _int(v) and metrics_push.MIN_TS <= v <= metrics_push.MAX_TS)
USD = _is(lambda v: isinstance(v, float) and math.isfinite(v) and 0 <= v <= MAX_USD)
FLAG = _is(lambda v: isinstance(v, bool))
DATE = _is(_date)
STATE = _one_of(nr.PROVEN, nr.UNCHECKED, nr.STALE, nr.FAILED)
RESULT = _one_of("passed", "failed", "none")
STAGE = _one_of("passed", "failed", "not_reached")


def _stages(*names: str) -> Callable:
    return _maybe({n: STAGE for n in names})


def _points(fields: dict, most: int) -> Callable:
    return _maybe({"from": DATE, "to": DATE, "points": _each({"date": DATE, **fields}, most)})


NUMBERS = {
    "jobs": {"missed": COUNT, "older": COUNT, "open": COUNT, "broken": COUNT},
    "capture": {"stages": _stages("session", "trace", "card", "removal"), "daemon_answers": FLAG,
                "self_test": _maybe(RESULT), "refused": _maybe(COUNT)},
    "card_shape": {"notes": COUNT, "violations": COUNT},
    "card_quality": {k: COUNT for k in ("new_good", "new", "older_true", "older", "older_compared")},
    "dreaming": {"had": COUNT, "kept": COUNT, "changed": _maybe(COUNT)},
    "search": {"stages": _stages("index", "embed", "ask", "hidden"), "gate": RESULT, "slow": FLAG,
               "daemon_answers": FLAG, "index_fresh": _maybe(FLAG)},
    "recall": {"nights": COUNT, "missed": COUNT, "given_unused": COUNT, "unknown": COUNT, "accepted": FLAG},
    "crickets": {"date": DATE, "runs": COUNT, "failed": COUNT, "refused": COUNT,
                 "by_event": _counts_of(*crickets_row.EVENTS.values(), crickets_row.OTHER),
                 "by_exit": _counts_of(*crickets_row.EXITS.values(), crickets_row.NOT_STARTED,
                                       crickets_row.OUT_OF_TIME, crickets_row.OTHER),
                 "doctor": _maybe({k: COUNT for k in ("ok", "warn", "fail", "unverified")})},
}
_EVIDENCE = {"state": STATE, "at": _maybe(TIME), "until": _maybe(TIME)}


def _link(v, at: str) -> None:
    key = v.get("key") if isinstance(v, dict) else None
    _one_of(*LINKS)(key, f"{at}.key")
    _hold(v, {"key": _one_of(key), **_EVIDENCE, "numbers": _maybe(NUMBERS[key])}, at)


SHAPE = {
    "schema": _is(lambda v: _int(v) and v == SCHEMA),
    "built_at": TIME,
    "links": _each(_link, len(LINKS)),
    "drills": _each({"key": _one_of(*DRILLS), "link": _one_of(*LINKS), **_EVIDENCE}, len(DRILLS)),
    "series": {"failed_hooks": _points({"runs": COUNT, "failed": COUNT}, 31),
               "cards": _points({"cards": COUNT}, 31),
               "night_cost": _points({"spent_usd": USD, "cap_usd": USD}, 31),
               "job_runs": _points({"runs": COUNT, "faults": COUNT}, 31)},
    "missed": _maybe({"days": COUNT, "other": COUNT, "jobs": _each(
        {"job": _one_of(*metrics_push.JOBS), "times": COUNT, "due_at": TIME}, len(metrics_push.JOBS))}),
    "checks": _maybe({"stopped": COUNT, "stopped_no_price": COUNT, "night": _maybe(DATE), "spent_usd": _maybe(USD), "cap_usd": _maybe(USD)}),
}


def _hold(v, rule, at: str) -> None:
    if callable(rule):
        rule(v, at)
        return
    if not isinstance(v, dict) or set(v) != set(rule):
        raise Refused(f"{at} does not have exactly the fields it should")
    for k, r in rule.items():
        _hold(v[k], r, f"{at}.{k}")


def check(view) -> None:
    """The gate. Raises Refused for anything `SHAPE` does not name."""
    _hold(view, SHAPE, "view")


# ── building it ──────────────────────────────────────────────────────────────

def _evidence(r: dict) -> dict:
    return {"state": r["state"], **{k: None if r[k] is None else int(r[k]) for k in ("at", "until")}}


def _numbers(r: dict) -> Optional[dict]:
    """A link's numbers, with a null for each its row could not give."""
    facts = r.get("facts")
    return None if not facts else {**dict.fromkeys(NUMBERS[r["key"]]), **facts}


def _missed(gaps: list) -> dict:
    jobs: dict = {}
    for g in gaps:
        if g["job"] in metrics_push.JOBS:
            j = jobs.setdefault(g["job"], {"job": g["job"], "times": 0, "due_at": 0})
            j["times"] += 1
            j["due_at"] = max(j["due_at"], int(g["due_at"]))
    return {"days": MISSED_DAYS, "jobs": list(jobs.values()), "other": len(gaps) - sum(j["times"] for j in jobs.values())}


def _checks(sp: dict) -> dict:
    night = sp["nights"][0] if sp["nights"] else None
    no_price = {s["check"] for s in sp["stops"] if s["why"] == spend_ledger.NO_PRICE}
    return {"stopped": len({s["check"] for s in sp["stops"] if s["why"] != spend_ledger.NO_PRICE}),
            "stopped_no_price": len(no_price), "night": night and night["night"],
            "spent_usd": night and round(night["spent"], 2), "cap_usd": night and round(night["cap"], 2)}


def build(page: dict) -> dict:
    out = {
        "schema": SCHEMA,
        "built_at": int(page["at"]),
        "links": [{"key": r["key"], **_evidence(r), "numbers": _numbers(r)} for r in page["rows"]],
        "drills": [{"key": d["key"], "link": d["row"], **_evidence(d)} for d in page["drills"]],
        "series": page["series"],
        "missed": None if page["missed"] is None else _missed(page["missed"]),
        "checks": None if page["spending"]["problem"] else _checks(page["spending"]),
    }
    check(out)
    return out


def save(page: dict, path: pathlib.Path) -> bool:
    """Write the file, whole or not at all. One that can't be written leaves the
    last one, whose own times say how old it is; the page is built either way."""
    try:
        text = json.dumps(build(page), separators=(",", ":"), allow_nan=False)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except Exception as e:  # noqa: BLE001 — the page and the pushed numbers don't wait on this file
        print(f"proof page: {NAME} was not written: {e if isinstance(e, Refused) else type(e).__name__}", file=sys.stderr)
        return False
    return True
