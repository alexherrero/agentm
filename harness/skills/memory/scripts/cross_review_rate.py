#!/usr/bin/env python3
"""cross_review_rate.py — how often cross-review fell back to a same-model reviewer.

The unhobbling audit (vault task 218, finding U16) found that 21 of 38 loop
records noted a timeout or degradation: the Gemini review the per-step stack
depends on had quietly become a second Claude read. `cross-review.sh` now prints
a `CROSS-REVIEW-DEGRADED` line when it falls back, and task 225 raised its
ceilings. This counts that marker across the newest loop records, so the rate
shows up on the doctor and in the morning note instead of in an audit.

A loop record is the JSON file the developer-workflow and creative-workflow
loop keeps for one step. They live in a registered repo's `.harness/` (`loops/*.json` or
`loop-*.json`) and, for a repo whose plans live in the vault, beside each task
(`projects/<slug>/tasks/<task>/loop-*.json`, and under `completed/tasks/`). The
newest `WINDOW_RECORDS` records modified in the last `WINDOW_DAYS` days count.

A record says how its review ran in a structured field, `cross_review`:
`{"ran": "cross-model" | "self-review" | "none", "reason": "..."}` (crickets'
`loop_record.py cross-review`, task 231). That field is read first: `self-review` is a
fallback, `cross-model` is not, and `none` is a fallback unless the record has no
review pass at all (a small step), in which case it is not a review and is left out of
the count. A record whose review has no outcome written yet is still being worked on, and
is left out too. A record without the field (written before it existed) falls back to the
text marker. A run that wrote neither is not seen, so the count is a floor and the row
says so.

A fallback is one of two kinds, read from its reason, and the row gives both numbers. A
model fault is a reviewer that ran and gave nothing usable: out of time, cut off, or an
answer in the wrong form. Everything else is a setup fault: no reviewer was reached
(the model is not served, the quota is spent, the change is too large, the brief ruled it
out). They need different fixes, and until 2026-12-22 one number held both (task 235, G11).

WARN at or above the pre-fix baseline, 21 of 38 (task 225, plan step 9), with at
least `MIN_RECORDS` records; fewer is too few to judge. Stdlib only.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import Iterable, Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import engine_state  # noqa: E402

MARKER = "CROSS-REVIEW-DEGRADED"
BASELINE_DEGRADED = 21
BASELINE_TOTAL = 38
WINDOW_RECORDS = 10
WINDOW_DAYS = 7
MIN_RECORDS = 3
CROSS_MODEL, SETUP, MODEL = "cross-model", "setup", "model"
# crickets' loop_record.py writes this until a pass's outcome is recorded.
UNFINISHED = "no cross-review outcome recorded yet"
# How cross-review.sh says that a reviewer ran and gave no usable answer. "before its 300s
# print timeout" is not one: that call ended for another reason.
_MODEL_FAULT = re.compile(r"print timeout (?:may have )?fired|partial output|output contract|timed out|ran out of its",
                          re.IGNORECASE)


def registry_repos(state_dir: Optional[Path] = None) -> list:
    """`[(slug, root Path)]` from the repo registry in the engine state dir."""
    path = (Path(state_dir) if state_dir else engine_state.engine_state_dir()) / "repos.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for r in (data.get("repos") or []) if isinstance(data, dict) else []:
        if isinstance(r, dict) and r.get("slug") and r.get("root_path"):
            out.append((str(r["slug"]), Path(str(r["root_path"]))))
    return out


def loop_record_files(repos: Iterable, projects_dir: Optional[Path] = None) -> list:
    """Every loop record of the registered repos, as a sorted list of unique paths."""
    found = set()
    for slug, root in repos:
        harness = Path(root) / ".harness"
        for pattern in ("loops/*.json", "loop-*.json"):
            found.update(harness.glob(pattern))
        if projects_dir is not None:
            project = Path(projects_dir) / slug
            for sub in ("tasks", "completed/tasks"):
                found.update((project / sub).glob("*/loop-*.json"))
    return sorted(found)


def newest(files: Iterable, *, now: Optional[float] = None) -> list:
    """The newest `WINDOW_RECORDS` files modified in the last `WINDOW_DAYS` days."""
    now = time.time() if now is None else now
    dated = []
    for f in files:
        try:
            mtime = Path(f).stat().st_mtime
        except OSError:
            continue
        if mtime >= now - WINDOW_DAYS * 86400:
            dated.append((mtime, str(f)))
    dated.sort(reverse=True)
    return [Path(f) for _m, f in dated[:WINDOW_RECORDS]]


def fault(reason: str) -> str:
    """Which kind of fallback a reason describes: `MODEL` or `SETUP`. A record's reason joins its
    passes' reasons, so one pass whose reviewer failed makes it a model fault."""
    return MODEL if _MODEL_FAULT.search(reason or "") else SETUP


def classify(path) -> Optional[str]:
    """`CROSS_MODEL`, or the kind of fallback (`SETUP` or `MODEL`). None when the file is
    unreadable, the record ran no review at all, or its review has no outcome yet (so it says
    nothing about the rate). The structured `cross_review` field first, the text marker second."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    cr = data.get("cross_review") if isinstance(data, dict) else None
    ran = cr.get("ran") if isinstance(cr, dict) else None
    if ran == "cross-model":
        return CROSS_MODEL
    if ran in ("self-review", "none"):
        reason = str(cr.get("reason") or "")
        if ran == "none" and (not data.get("passes") or reason == UNFINISHED):
            return None
        return fault(reason)
    at = text.find(MARKER)
    # The marker's own line; in JSON it ends at the closing quote.
    return CROSS_MODEL if at < 0 else fault(re.split(r'["\n]', text[at:], maxsplit=1)[0])


def count(files: Iterable) -> tuple:
    """`(setup, model, total)` over `files`: the two kinds of fallback, and every record that says how
    its review ran."""
    verdicts = [v for v in map(classify, files) if v is not None]
    return verdicts.count(SETUP), verdicts.count(MODEL), len(verdicts)


def at_or_above_baseline(degraded: int, total: int) -> bool:
    return total > 0 and degraded * BASELINE_TOTAL >= BASELINE_DEGRADED * total


def grade(setup: int, model: int, total: int, *, repos: int = 0) -> tuple:
    """`(status, detail)` for the doctor row and the morning note. Both kinds of fallback count
    towards the WARN: either way the change got a same-model review."""
    degraded = setup + model
    threshold = f"{BASELINE_DEGRADED} of {BASELINE_TOTAL} ({BASELINE_DEGRADED / BASELINE_TOTAL:.0%})"
    if total == 0:
        return ("UNVERIFIED", f"no loop records in the last {WINDOW_DAYS} days across {repos} registered "
                              f"repo(s), so there is no rate to read. WARN is at {threshold}")
    if total < MIN_RECORDS:
        return ("UNVERIFIED", f"only {total} loop record(s) in the last {WINDOW_DAYS} days ({degraded} with "
                              f"{MARKER}); {MIN_RECORDS} are needed to judge. WARN is at {threshold}")
    rate = degraded / total
    facts = (f"{degraded} of the newest {total} loop records (last {WINDOW_DAYS} days, {repos} registered "
             f"repo(s)) fell back to a same-model review ({MARKER}): {rate:.0%}. {setup} for a setup fault (no "
             "reviewer was reached: not served, quota, size, or ruled out by the brief) and "
             f"{model} for a model fault (it ran out of time or answered in the wrong form). A record counts through its "
             "`cross_review` field, or the marker for an older one; a run that wrote neither is not seen, "
             "so this is a floor")
    if at_or_above_baseline(degraded, total):
        return ("WARN", f"{facts}. That is at or above the pre-fix baseline of {threshold}, task 225's "
                        "measurement before the ceilings were raised: the Gemini review is falling back "
                        "to a same-model reviewer as often as it did before the fix")
    return ("OK", f"{facts}. WARN is at {threshold}, task 225's pre-fix baseline")


def measure(*, repos: Optional[list] = None, projects_dir: Optional[Path] = None,
            now: Optional[float] = None) -> tuple:
    """`(status, detail)` over the registered repos' newest loop records."""
    repos = registry_repos() if repos is None else repos
    reviewed = [f for f in loop_record_files(repos, projects_dir) if classify(f) is not None]
    files = newest(reviewed, now=now)
    return grade(*count(files), repos=len(repos))
