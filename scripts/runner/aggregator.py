"""Observability ledger aggregator (PLAN-observability-ledger, agentm half,
task 1) -- a scheduled runner job that folds the raw telemetry event log
crickets' token-audit plugin writes into a small, derived SQLite rollup with
per-plan, per-task, per-model, and per-window tables (agentm-autonomy.md's
Design section: "A scheduled runner job folds the raw events into a small
SQLite file with per-plan, per-task, per-model, and per-window tables").

The event log is the source of truth; this rollup is fully rebuilt from it
on every run (delete + recreate, never an incremental upsert) -- so
rebuilding twice from the same events produces an identical rollup, the
design's own idempotency requirement ("if the aggregation logic changes,
the rollup rebuilds from the events and loses nothing").

Window bucketing reuses crickets' `analyzer._compute_windows()` (the same
five-hour billing-window logic the token-audit capability already has) via
the installed tokens plugin, found where a host installed it
(scripts/crickets_plugins.py, crickets task 107) -- resolved, never
vendor-copied, and never from a crickets clone. Unlike the Stop-hook capture
(which must never block a session close), this is a scheduled background job:
a missing tokens plugin is a loud, non-zero-exit failure, not a silent no-op --
the runner's own per-job outcome capture (`cycle._run_one`) already isolates
one job's failure from the rest of the cycle.

The rollup's `by_plan` / `by_task` / `by_model` tables are LIFETIME totals per
session (the latest snapshot of each); only `by_window` and `by_day` are
period figures. `by_day` (day, kind main or subagent) comes from events that
carry their own `by_day` (crickets tokens 0.11.0 onward); older events lack it
and are absent from that table, so a reader reports which days it covers.
`price_notes` says which of those dollars were first recorded at $0, and when
hour-long cache writes began to count at their own rate.

Only single-device merging exists today (every event log file under the
telemetry dir is read as one corpus) -- multi-machine support is designed,
not live, per the schema's own `device`/`schema_version` fields.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import sys
from pathlib import Path


_analyzer_module = None
_analyzer_loaded = False


def _crickets_plugins():
    """agentm's scripts/crickets_plugins.py, the one lookup of an installed
    crickets plugin (crickets task 107), loaded by path once."""
    import importlib.util
    module = sys.modules.get("agentm_crickets_plugins")
    if module is None:
        path = Path(__file__).resolve().parent.parent / "crickets_plugins.py"
        spec = importlib.util.spec_from_file_location("agentm_crickets_plugins", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules["agentm_crickets_plugins"] = module
    return module


def _candidate_analyzer_dirs() -> list[Path]:
    candidates = []
    env_dir = os.environ.get("CRICKETS_SCRIPTS_DIR", "").strip()
    if env_dir:
        candidates.append(Path(os.path.expanduser(env_dir)))
    candidates += [d / "scripts" for d in _crickets_plugins().plugin_dirs("tokens")]
    return candidates


def _find_analyzer_dir() -> "Path | None":
    for candidate in _candidate_analyzer_dirs():
        if (candidate / "analyzer.py").is_file():
            return candidate
    return None


def load_analyzer_module():
    """Return crickets' analyzer module, loaded once and cached. None if
    crickets is unresolvable (a loud failure at the call site, not here --
    this function itself is graceful-return, matching the sibling-clone
    resolution shape `session_cost_writer.load_save_module()` established)."""
    global _analyzer_module, _analyzer_loaded
    if _analyzer_loaded:
        return _analyzer_module
    _analyzer_loaded = True
    d = _find_analyzer_dir()
    if d is None:
        _analyzer_module = None
        return None
    spec = importlib.util.spec_from_file_location("crickets_analyzer_bridge_aggregator", d / "analyzer.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["crickets_analyzer_bridge_aggregator"] = module
    spec.loader.exec_module(module)
    _analyzer_module = module
    return module


def _reset_cache_for_tests() -> None:
    global _analyzer_module, _analyzer_loaded
    _analyzer_module = None
    _analyzer_loaded = False


def default_telemetry_dir() -> Path:
    """`$AGENTM_TELEMETRY_DIR` override, else `~/.agentm/telemetry/` -- the
    same default + override convention crickets' `event_log.py` uses on the
    write side."""
    env = os.environ.get("AGENTM_TELEMETRY_DIR", "").strip()
    return Path(env) if env else Path.home() / ".agentm" / "telemetry"


def load_events(telemetry_dir: "str | Path | None" = None) -> list[dict]:
    """Read every event line from every `events-*.jsonl` file under
    `telemetry_dir` (default: `default_telemetry_dir()`). Malformed lines
    and a missing directory are skipped gracefully, never raised.
    """
    root = Path(telemetry_dir) if telemetry_dir is not None else default_telemetry_dir()
    if not root.is_dir():
        return []
    events: list[dict] = []
    for path in sorted(root.glob("events-*.jsonl")):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for raw in lines:
            raw = raw.strip()
            if not raw:
                continue
            try:
                rec = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(rec, dict):
                events.append(rec)
    return events


def _usage_from_tokens(tokens: "dict | None") -> "dict | None":
    """Convert event-log `tokens_by_kind` into `pricing.cost_usd_or_none` keys,
    or None when the event carries zero tokens."""
    if not isinstance(tokens, dict):
        return None
    it = int(tokens.get("input", 0) or 0)
    cw = int(tokens.get("cache_write", 0) or 0)
    cr = int(tokens.get("cache_read", 0) or 0)
    ot = int(tokens.get("output", 0) or 0)
    if it + cw + cr + ot <= 0:
        return None
    usage = {
        "input_tokens": it,
        "cache_creation_input_tokens": cw,
        "cache_read_input_tokens": cr,
        "output_tokens": ot,
    }
    # The part of `cache_write` kept for an hour, which costs more (crickets
    # tokens 0.13.0 onward). It is inside `cw`, so it adds no tokens.
    hour_long = _hour_long_cache_writes(tokens)
    if hour_long:
        usage["cache_creation"] = {"ephemeral_1h_input_tokens": hour_long}
    return usage


def _hour_long_cache_writes(tokens: "dict | None") -> int:
    """`cache_write_1h` from an event's `tokens_by_kind`; 0 on an older event."""
    return int(tokens.get("cache_write_1h", 0) or 0) if isinstance(tokens, dict) else 0


def _effective_cost_and_unpriced(event: dict, analyzer) -> "tuple[float, bool, int]":
    """Return `(cost_usd, is_unpriced, total_tokens)` for a `session-cost` event.

    When an event carries tokens at $0 (logged before a model's price was
    added to `pricing.py`), re-price it from its tokens via `analyzer` so
    historical spend lands in its original 5h windows rather than spiking when
    prices land later. Skips `<synthetic>` and 0-token events from unpriced.
    """
    cost = float(event.get("cost_usd") or 0.0)
    model = event.get("model") or "unknown"
    tokens = event.get("tokens_by_kind")
    usage = _usage_from_tokens(tokens)
    total_tokens = (
        usage["input_tokens"] + usage["cache_creation_input_tokens"]
        + usage["cache_read_input_tokens"] + usage["output_tokens"]
    ) if usage else 0
    if model == "<synthetic>" or usage is None:
        return cost, False, total_tokens
    if cost == 0.0:
        cost_fn = getattr(analyzer, "cost_usd_or_none", None)
        if callable(cost_fn):
            repriced = cost_fn(usage, model)
            if repriced is not None:
                return float(repriced), False, total_tokens
            return 0.0, True, total_tokens
        return 0.0, True, total_tokens
    return cost, False, total_tokens


def _days_of(event: dict) -> "dict[str, float]":
    """An event's own `by_day`, without malformed entries; {} when it has none."""
    days = event.get("by_day")
    if not isinstance(days, dict):
        return {}
    return {d: float(c) for d, c in days.items() if isinstance(d, str) and isinstance(c, (int, float))}


def _cost_by_day(snapshots: list[dict], analyzer) -> "tuple[dict[str, float], bool]":
    """Return `(cost per day, priced_later)` for one (session_id, model), from
    its snapshots in time order.

    The latest snapshot's own `by_day` is the answer unless it was recorded at
    $0 and its model has a price now. Its days then all read $0, so the cost is
    rebuilt: each snapshot's rise goes to the newest day that snapshot covers,
    and a drop scales what came before, as in `by_window`. One day is exact; over
    several, a session's first snapshot of a day may carry the end of the day
    before. The days always add up to the repriced total.
    """
    latest = snapshots[-1]
    days = _days_of(latest)
    total, _, _ = _effective_cost_and_unpriced(latest, analyzer)
    if not days or total <= 0 or float(latest.get("cost_usd") or 0.0) != 0.0:
        return days, False
    listed = sorted(days)
    out = dict.fromkeys(listed, 0.0)
    prev = 0.0
    for snap in snapshots:
        cost, _, _ = _effective_cost_and_unpriced(snap, analyzer)
        if cost < prev:
            out = {d: c * cost / prev for d, c in out.items()}
        elif cost > prev:
            newest = max(_days_of(snap), default=str(snap.get("ts") or "")[:10])
            day = max((d for d in listed if d <= newest), default=listed[0])
            out[day] += cost - prev
        prev = cost
    return out, True


def _windows_for(events: list[dict], analyzer) -> list:
    """Bucket `events` (already sorted by `ts`) into five-hour windows via
    crickets' `analyzer._compute_windows()`, adapting each event into the
    lightweight `MessageRecord` shape that function expects."""
    records = [
        analyzer.MessageRecord(
            timestamp=e.get("ts", ""),
            model=e.get("model") or "unknown",
            input_tokens=0, cache_write_tokens=0, cache_read_tokens=0, output_tokens=0,
            cost_usd=float(e.get("cost_usd") or 0.0),
            is_floor=False,
        )
        for e in events
    ]
    return analyzer._compute_windows(records)


def build_rollup(events: list[dict], db_path: "str | Path", *, analyzer=None) -> None:
    """Fully rebuild the SQLite rollup at `db_path` from `events`. Always a
    from-scratch rebuild (delete + recreate) -- never an incremental
    upsert -- so two calls with the same events produce an identical
    rollup. Raises `RuntimeError` if crickets' analyzer can't be resolved
    (no silent, mathematically-wrong window bucketing).

    `session-cost` events are cumulative per (session_id, model), not
    deltas -- the Stop hook re-emits a fresh total on every turn, not once
    at session close. by_plan/by_task/by_model therefore aggregate only
    the latest capture per (session_id, model) pair (that value already IS
    the total); by_window instead attributes the delta since each pair's
    own previous capture to the window containing the current event, so a
    session spanning multiple 5h windows lands its cost in the windows it
    was actually incurred in. A total that drops is a correction: the pair's
    earlier deltas are scaled to it, never booked as negative spend.
    """
    analyzer = analyzer if analyzer is not None else load_analyzer_module()
    if analyzer is None:
        raise RuntimeError(
            "aggregator: cannot reuse analyzer._compute_windows(): "
            + _crickets_plugins().missing("tokens", "scripts/analyzer.py")
            + " (or set $CRICKETS_SCRIPTS_DIR to a folder holding analyzer.py)"
        )

    session_cost = [e for e in events if e.get("event") == "session-cost"]

    # The Stop hook fires once per turn, not once per session close -- each
    # firing re-analyzes the full transcript and re-emits the CUMULATIVE
    # cost-so-far for that (session_id, model) pair, not a delta since the
    # last capture. Naively summing every event therefore overcounts a
    # session in direct proportion to how many turns (Stop firings) it had.
    chrono = sorted(session_cost, key=lambda e: (e.get("ts") or "", e.get("model") or ""))

    # by_plan/by_task/by_model want a running TOTAL per (session_id, model):
    # the latest-timestamped event's cost_usd already IS that total, so
    # keeping only the latest per pair (discarding earlier, superseded
    # captures) gives the correct contribution with no double-counting.
    _snapshots_by_session_model: dict[tuple, list[dict]] = {}
    for e in chrono:
        key = (e.get("session_id") or "", e.get("model") or "")
        _snapshots_by_session_model.setdefault(key, []).append(e)  # chrono order -> last is latest
    histories = sorted(_snapshots_by_session_model.values(),
                       key=lambda h: (h[-1].get("ts") or "", h[-1].get("model") or ""))
    ordered = [h[-1] for h in histories]

    # by_window wants cost attributed to the window it was actually
    # incurred in. A long session can span several 5h windows; taking only
    # the latest capture (as above) would dump its ENTIRE total into
    # whichever window its last Stop firing happened to land in. Instead,
    # walk each (session_id, model)'s captures in chronological order and
    # attribute the DELTA since its own previous capture to the window
    # containing the current event's own timestamp.
    #
    # A total that goes DOWN is a correction, not a refund: the same usage
    # was measured again and found smaller (crickets tokens 0.10.0 stopped
    # counting each message once per transcript line, so a live session's
    # total about halved at its next capture). The pair's earlier deltas are
    # scaled to the corrected total and the correction itself adds nothing,
    # so no window goes negative and by_window still sums to by_model.
    _prev_cost_by_session_model: dict[tuple, float] = {}
    _window_events_by_session_model: dict[tuple, list[dict]] = {}
    window_events: list[dict] = []
    for e in chrono:
        key = (e.get("session_id") or "", e.get("model") or "")
        cost, _, _ = _effective_cost_and_unpriced(e, analyzer)
        prev = _prev_cost_by_session_model.get(key, 0.0)
        _prev_cost_by_session_model[key] = cost
        own = _window_events_by_session_model.setdefault(key, [])
        if cost < prev:
            for earlier in own:
                earlier["cost_usd"] *= cost / prev
        elif cost > prev:
            window_event = {**e, "cost_usd": cost - prev}
            own.append(window_event)
            window_events.append(window_event)

    db_path = Path(db_path)
    if db_path.exists():
        db_path.unlink()
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE by_plan (
                plan TEXT PRIMARY KEY, cost_usd REAL NOT NULL, event_count INTEGER NOT NULL
            );
            CREATE TABLE by_task (
                plan TEXT NOT NULL, task TEXT NOT NULL,
                cost_usd REAL NOT NULL, event_count INTEGER NOT NULL,
                PRIMARY KEY (plan, task)
            );
            CREATE TABLE by_model (
                model TEXT PRIMARY KEY, cost_usd REAL NOT NULL, event_count INTEGER NOT NULL
            );
            CREATE TABLE by_window (
                window_start TEXT PRIMARY KEY, cost_usd REAL NOT NULL, event_count INTEGER NOT NULL
            );
            CREATE TABLE by_day (
                day TEXT NOT NULL, kind TEXT NOT NULL,
                cost_usd REAL NOT NULL, event_count INTEGER NOT NULL,
                PRIMARY KEY (day, kind)
            );
            CREATE TABLE price_notes (
                day TEXT NOT NULL, reason TEXT NOT NULL, model TEXT NOT NULL,
                cost_usd REAL NOT NULL, PRIMARY KEY (day, reason, model)
            );
            CREATE TABLE unpriced_models (
                model TEXT PRIMARY KEY, total_tokens INTEGER NOT NULL, event_count INTEGER NOT NULL
            );
            """
        )

        by_plan: dict[str, list] = {}
        by_task: dict[tuple, list] = {}
        by_model: dict[str, list] = {}
        unpriced_models: dict[str, list] = {}

        for e in ordered:
            tags = e.get("tags") or {}
            plan = tags.get("plan")
            task = tags.get("task")
            model = e.get("model") or "unknown"
            cost, is_unpriced, total_tokens = _effective_cost_and_unpriced(e, analyzer)

            if plan:
                agg = by_plan.setdefault(plan, [0.0, 0])
                agg[0] += cost
                agg[1] += 1
                if task:
                    tagg = by_task.setdefault((plan, task), [0.0, 0])
                    tagg[0] += cost
                    tagg[1] += 1

            magg = by_model.setdefault(model, [0.0, 0])
            magg[0] += cost
            magg[1] += 1

            if is_unpriced:
                uagg = unpriced_models.setdefault(model, [0, 0])
                uagg[0] += total_tokens
                uagg[1] += 1

        # by_day: spend per calendar day and kind, from each latest snapshot's
        # own `by_day` (its cost split by the day of each message's timestamp),
        # or rebuilt by `_cost_by_day` when it was recorded at $0 before its
        # model had a price. Unlike by_plan / by_model, which are lifetime
        # totals, this is a period figure. Kind is "subagent" when the event has
        # a parent_id. An event written before the writer gained `by_day` is left
        # out: it cannot be split by day, and guessing would book its whole
        # history to one day.
        #
        # price_notes: why a day's total is higher than what was first recorded,
        # for the notes that show it. `priced-later` is the rebuilt cost per day
        # and model; `hour-long-cache` marks the first day an event counted its
        # hour-long cache writes, which cost more.
        by_day: dict[tuple, list] = {}
        price_notes: dict[tuple, float] = {}
        for history in histories:
            e = history[-1]
            days, priced_later = _cost_by_day(history, analyzer)
            kind = "subagent" if e.get("parent_id") else "main"
            for day, cost in days.items():
                dagg = by_day.setdefault((day, kind), [0.0, 0])
                dagg[0] += cost
                dagg[1] += 1
                if priced_later and cost > 0:
                    note = (day, "priced-later", e.get("model") or "unknown")
                    price_notes[note] = price_notes.get(note, 0.0) + cost
        first_hour_long = next((str(e.get("ts") or "")[:10] for e in chrono
                                if e.get("ts") and _hour_long_cache_writes(e.get("tokens_by_kind"))), "")
        if first_hour_long:
            price_notes[(first_hour_long, "hour-long-cache", "")] = 0.0
        for day, reason, model in sorted(price_notes):
            conn.execute("INSERT INTO price_notes VALUES (?, ?, ?, ?)",
                         (day, reason, model, price_notes[(day, reason, model)]))
        for day, kind in sorted(by_day):
            cost, count = by_day[(day, kind)]
            conn.execute("INSERT INTO by_day VALUES (?, ?, ?, ?)", (day, kind, cost, count))

        for plan in sorted(by_plan):
            cost, count = by_plan[plan]
            conn.execute("INSERT INTO by_plan VALUES (?, ?, ?)", (plan, cost, count))
        for plan, task in sorted(by_task):
            cost, count = by_task[(plan, task)]
            conn.execute("INSERT INTO by_task VALUES (?, ?, ?, ?)", (plan, task, cost, count))
        for model in sorted(by_model):
            cost, count = by_model[model]
            conn.execute("INSERT INTO by_model VALUES (?, ?, ?)", (model, cost, count))
        for model in sorted(unpriced_models):
            total_tokens, count = unpriced_models[model]
            conn.execute("INSERT INTO unpriced_models VALUES (?, ?, ?)", (model, total_tokens, count))

        for w in _windows_for(window_events, analyzer):
            conn.execute(
                "INSERT INTO by_window VALUES (?, ?, ?)",
                (w.start_ts, w.total_cost_usd, w.message_count),
            )

        conn.commit()
    finally:
        conn.close()


def default_db_path() -> Path:
    return Path.home() / ".cache" / "agentm" / "telemetry" / "rollup.db"


def main(argv: "list[str] | None" = None) -> int:
    """Runner-job / CLI entry point. Prints `{"total_cost_usd": 0.0}` as its
    final stdout line -- the aggregator spends nothing itself (a local
    read+write pass, not a dispatched agent) -- so the runner's cost-parsing
    convention (`cycle._parse_reported_cost`) has a well-formed line to read
    even though it's always zero."""
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--telemetry-dir", default=None)
    parser.add_argument("--db-path", default=str(default_db_path()))
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    events = load_events(args.telemetry_dir)
    try:
        build_rollup(events, args.db_path)
    except RuntimeError as e:
        print(f"aggregator: {e}", file=sys.stderr)
        return 1
    print(json.dumps({"total_cost_usd": 0.0}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
