#!/usr/bin/env python3
"""inbox_digest.py — the observability ledger's four-cadence digest ladder
(PLAN-observability-console task 2, `wiki/designs/agentm-autonomy.md`'s
"Digests" section).

Each cadence reads the rollup's `by_window` table at its own lookback,
writes a note into the vault's `_inbox/` (the B1-ratified contract:
`personal/_inbox/<slug>.md`, minimal frontmatter, direct file write --
mirrors `harness/skills/memory/scripts/reflect.py`'s `_save_candidate_to_
inbox()`), and appends a row to a local digest-history ledger so the
monthly cadence can report a trend across the shorter horizons without
re-deriving it from the (already-flat) rollup.

Cadence -> lookback:
  daily    24h   -- spend + run summary
  3day     72h   -- 3-day rollup
  weekly   168h  -- weekly rollup
  monthly  --    -- trend across the digest-history ledger's last 30 days

Idempotent per day: a same-day rerun of the same cadence returns the
already-written note's path without creating a second file or re-appending
a duplicate history row for that (cadence, date) pair.

An empty digest is never written (agentm-vault plan 04): a window with no
spend and no events writes no note and appends no history row, the same rule
the calendar's empty reviews follow. A page that says "$0 · 0 events" is a
page you open for nothing. The daily rung's job retired in the same plan —
the morning note carries the day's spend — though the cadence stays here for
a hand run.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent

_CADENCE_LOOKBACK_SECONDS = {
    "daily": 86400,
    "3day": 3 * 86400,
    "weekly": 7 * 86400,
}
_CADENCE_LABELS = {
    "daily": "spend and run summary",
    "3day": "3-day rollup",
    "weekly": "weekly rollup",
    "monthly": "trends across all of the above",
}


def default_history_path() -> Path:
    return Path.home() / ".cache" / "agentm" / "telemetry" / "digest-history.jsonl"


def _parse_ts(ts: str) -> "datetime | None":
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def compute_window_slice(by_window_rows: list[dict], *, now: datetime, lookback_seconds: int) -> dict:
    """Sum `by_window` rows whose `window_start` falls within `lookback_seconds`
    of `now`. Rows with an unparseable timestamp are skipped, never raised."""
    cutoff = now - timedelta(seconds=lookback_seconds)
    cost = 0.0
    events = 0
    windows = 0
    for row in by_window_rows:
        dt = _parse_ts(row.get("window_start", ""))
        if dt is None or dt < cutoff:
            continue
        cost += row["cost_usd"]
        events += row["event_count"]
        windows += 1
    return {"cost_usd": round(cost, 6), "event_count": events, "window_count": windows}


def append_digest_history(cadence: str, slice_data: dict, *, now: datetime,
                           history_path: "Path | None" = None) -> dict:
    """Append one row to the digest-history ledger. Idempotent per (cadence,
    date): if a row for this cadence+date already exists, it is not
    duplicated -- the existing row is returned unchanged."""
    path = history_path if history_path is not None else default_history_path()
    date = now.strftime("%Y-%m-%d")

    existing = read_all_history(path)
    for row in existing:
        if row.get("cadence") == cadence and row.get("date") == date:
            return row

    row = {
        "cadence": cadence, "date": date, "ts": now.isoformat(),
        "cost_usd": slice_data["cost_usd"], "event_count": slice_data["event_count"],
        "window_count": slice_data["window_count"],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")
    return row


def read_all_history(history_path: "Path | None" = None) -> list[dict]:
    path = history_path if history_path is not None else default_history_path()
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def read_recent_history(history_path: "Path | None", *, now: datetime, lookback_seconds: int) -> list[dict]:
    cutoff = now - timedelta(seconds=lookback_seconds)
    out = []
    for row in read_all_history(history_path):
        dt = _parse_ts(row.get("ts", ""))
        if dt is not None and dt >= cutoff:
            out.append(row)
    return sorted(out, key=lambda r: r["ts"])


def _read_unpriced_models(db_path: "str | Path") -> list[dict]:
    """Read `unpriced_models` from `rollup.db` when present (graceful on older rollups)."""
    p = Path(db_path)
    if not p.is_file():
        return []
    conn = sqlite3.connect(str(p))
    try:
        rows = conn.execute(
            "SELECT model, total_tokens, event_count FROM unpriced_models ORDER BY model"
        ).fetchall()
        return [{"model": r[0], "total_tokens": r[1], "event_count": r[2]} for r in rows]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def _read_by_day(db_path: "str | Path") -> list[dict]:
    """Read `by_day` (day, kind, cost_usd) from `rollup.db`; empty on a rollup
    built before the table existed."""
    p = Path(db_path)
    if not p.is_file():
        return []
    conn = sqlite3.connect(str(p))
    try:
        rows = conn.execute("SELECT day, kind, cost_usd FROM by_day ORDER BY day").fetchall()
        return [{"day": r[0], "kind": r[1], "cost_usd": r[2]} for r in rows]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def _read_price_notes(db_path: "str | Path", *, now: datetime, lookback_seconds: int) -> list[dict]:
    """`price_notes` rows (day, reason, model, cost_usd) for the days in the
    lookback; empty on a rollup built before the table existed."""
    p = Path(db_path)
    if not p.is_file():
        return []
    cutoff = (now - timedelta(seconds=lookback_seconds)).strftime("%Y-%m-%d")
    conn = sqlite3.connect(str(p))
    try:
        rows = conn.execute("SELECT day, reason, model, cost_usd FROM price_notes WHERE day >= ? "
                            "ORDER BY day, reason, model", (cutoff,)).fetchall()
        return [{"day": r[0], "reason": r[1], "model": r[2], "cost_usd": r[3]} for r in rows]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def _price_note_lines(notes: "list[dict] | None") -> list[str]:
    """Why these totals are higher than what was first recorded. The morning
    note says the same in `morning_note.price_note_lines`."""
    lines = []
    later: dict[str, float] = {}
    for n in notes or []:
        if n["reason"] == "priced-later":
            later[n["model"]] = later.get(n["model"], 0.0) + n["cost_usd"]
        elif n["reason"] == "hour-long-cache":
            lines.append(f"- Totals step up from {n['day']}: hour-long cache writes now count at twice the "
                         "input price, not 1.25 times")
    if later:
        models = ", ".join(f"{m} ${c:,.2f}" for m, c in sorted(later.items()))
        lines.insert(0, f"- Totals step up: ${sum(later.values()):,.2f} was first recorded at $0, before its "
                        f"model had a price ({models})")
    return lines


def compute_subagent_share(by_day_rows: list[dict], *, now: datetime, lookback_seconds: int) -> dict:
    """Sub-agent share of the spend `by_day` captured in the lookback.

    Only days whose events carried a per-day split are in `by_day`, so the
    share is of captured spend, not of every `by_window` dollar; `days` and
    `first_day` say how much of the lookback that is. `share` is None when
    nothing was captured."""
    cutoff = (now - timedelta(seconds=lookback_seconds)).strftime("%Y-%m-%d")
    main = sub = 0.0
    days = set()
    for row in by_day_rows:
        day = row.get("day") or ""
        if day < cutoff:
            continue
        days.add(day)
        if row.get("kind") == "subagent":
            sub += row["cost_usd"]
        else:
            main += row["cost_usd"]
    total = main + sub
    return {
        "main_usd": round(main, 6), "subagent_usd": round(sub, 6), "total_usd": round(total, 6),
        "share": (sub / total) if total > 0 else None,
        "days": len(days), "first_day": min(days) if days else None,
    }


def _share_line(share: "dict | None") -> "str | None":
    if share is None:
        return None
    if share["share"] is None:
        return ("- Sub-agent share: not captured yet (needs crickets `tokens` 0.11.0 or later "
                "writing events)")
    return (f"- Sub-agent share: {share['share'] * 100:.1f}% "
            f"(${share['subagent_usd']:.2f} of ${share['total_usd']:.2f} captured; "
            f"{share['days']} day(s) from {share['first_day']}, by each message's own day)")


def render_digest_body(cadence: str, slice_data: "dict | None", *, now: datetime,
                        trend_rows: "list[dict] | None" = None,
                        total_slice: "dict | None" = None,
                        unpriced_models: "list[dict] | None" = None,
                        subagent_share: "dict | None" = None,
                        price_notes: "list[dict] | None" = None) -> str:
    """Render the digest note's markdown body. Deterministic given its inputs."""
    label = _CADENCE_LABELS[cadence]
    lines = [f"# Observability digest — {cadence} ({label})", ""]
    lines.append(f"Generated: {now.strftime('%Y-%m-%d %H:%M UTC')}")
    lines.append("")

    if cadence == "monthly":
        rows = trend_rows or []
        if not rows:
            lines.append("No digest history recorded yet this month.")
        else:
            lines.append("| Date | Cadence | Cost (list prices) | Events |")
            lines.append("|---|---|---:|---:|")
            for r in rows:
                lines.append(f"| {r['date']} | {r['cadence']} | ${r['cost_usd']:.4f} | {r['event_count']} |")
        # F3 fix: daily/3day/weekly history rows cover overlapping windows
        # (a 3day row's cost is a superset of that day's daily row's cost,
        # etc.) -- summing rows above would multiply-count the same spend,
        # the same bug class as #284's turn-multiplication. The total is
        # instead a fresh disjoint-window slice straight off `by_window`
        # (each row a unique 5h bucket, so a 30-day lookback here can never
        # double-count), independent of which of the three cadences happened
        # to run and get recorded on a given day.
        assert total_slice is not None
        lines.append("")
        lines.append(f"**Total spend, last 30 days: ${total_slice['cost_usd']:.4f}** "
                      f"(list prices; {total_slice['window_count']} 5h windows, {total_slice['event_count']} events)")
    else:
        assert slice_data is not None
        lines.append(f"- Spend: ${slice_data['cost_usd']:.4f} (list prices)")
        lines.append(f"- Events: {slice_data['event_count']}")
        lines.append(f"- 5h windows in range: {slice_data['window_count']}")

    lines += _price_note_lines(price_notes)

    share_line = _share_line(subagent_share)
    if share_line:
        lines.append(share_line)

    if unpriced_models:
        summary = ", ".join(f"{m['model']} ({m['total_tokens']:,} tok / {m['event_count']} sess)" for m in unpriced_models)
        lines.append(f"- Unpriced models: {summary}")

    lines.append("")
    return "\n".join(lines) + "\n"


DIGEST_DIR = "diagnostics/digests"
_DIGEST_DATE_RE = re.compile(r"^digest_date:\s*(\d{4}-\d{2}-\d{2})\s*$", re.MULTILINE)


def digest_slug(cadence: str, now: datetime = None) -> str:
    """The stem of a cadence's one page. `now` is accepted and ignored: the
    slug carried the date while every digest was its own note (until task
    201), and a caller that still passes one gets the page."""
    return f"latest_digest_{cadence}"


def _report_history():
    """`report_history`, from the memory skill's scripts beside this repo's
    `scripts/`: the one writer of a report's `history.jsonl`."""
    skill = HERE.parent.parent / "harness" / "skills" / "memory" / "scripts"
    if str(skill) not in sys.path:
        sys.path.insert(0, str(skill))
    import report_history  # noqa: E402
    return report_history


def page_digest_date(path: Path) -> str:
    """The day a digest page was last written for, from its `digest_date`."""
    try:
        head = path.read_text(encoding="utf-8").split("\n---", 1)[0]
    except OSError:
        return ""
    m = _DIGEST_DATE_RE.search(head)
    return m.group(1) if m else ""


def write_digest_note(vault_path: "str | Path", cadence: str, body: str, *, now: datetime) -> "Path | None":
    """Write a cadence's digest to its one page,
    `<vault>/diagnostics/digests/latest_digest_<cadence>.md`, and add the
    day's row to `history.jsonl` beside it (task 201).

    Each digest used to be its own dated note: 79 of them by 2026-11-13,
    each indexed and ranked beside the notes a person wrote. The page is
    rewritten in place now, and what earlier digests said is in the history,
    a data file the index never opens.

    `kind: brief`, `status: active`: a dedicated home that dream_confirm's
    staging machinery does not walk (L1, ledger finding F2: digests filed as
    inbox telemetry were expired within hours).

    Idempotent per day: if the page was already written for today it is
    returned unchanged, and no second history row is added. Returns None if
    the vault directory doesn't exist, or if `vault_path` is empty/falsy
    (2026-07-17 finding: an unset `$MEMORY_ROOT` upstream expands to "", and
    `Path("")` resolves to cwd -- which always "is a directory", so a bare
    `.is_dir()` check silently treats cwd as the vault -- graceful-skip).
    """
    if not vault_path:
        return None
    vault = Path(vault_path)
    if not vault.is_dir():
        return None
    briefs_dir = vault / DIGEST_DIR
    briefs_dir.mkdir(parents=True, exist_ok=True)
    slug = digest_slug(cadence)
    target = briefs_dir / f"{slug}.md"
    today = now.strftime("%Y-%m-%d")
    if page_digest_date(target) == today:
        return target

    fm = (
        "---\n"
        "kind: brief\n"
        "status: active\n"
        f"created: {today}\n"
        f"slug: {slug}\n"
        f"digest_cadence: {cadence}\n"
        f"digest_date: {today}\n"
        "---\n"
    )
    target.write_text(fm + "\n" + body, encoding="utf-8")
    _report_history().record(briefs_dir, f"digest-{cadence}", today,
                             {"cadence": cadence, "body": body}, now=now)
    return target


_DATED_DIGEST_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})-digest-([a-z0-9]+)$")


def backfill_history(vault_path: "str | Path") -> tuple:
    """Copy the dated digest notes on disk into the history. Returns
    (rows added, notes read). The notes are read and never changed, and a
    day a cadence already has a row for is left as it is."""
    rh = _report_history()
    folder = Path(vault_path) / DIGEST_DIR
    have = {(r.get("report"), r["date"]) for r in rh.read_rows(folder)}
    added = read = 0
    for note in sorted(folder.glob("*-digest-*.md")):
        m = _DATED_DIGEST_RE.match(note.stem)
        if not m:
            continue
        try:
            text = note.read_text(encoding="utf-8")
        except OSError:
            continue
        read += 1
        day = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        cadence = m.group(4)
        if (f"digest-{cadence}", day) in have:
            continue
        body = text.split("\n---\n", 1)[1].lstrip("\n") if text.startswith("---") and "\n---\n" in text else text
        rh.record(folder, f"digest-{cadence}", day,
                  {"cadence": cadence, "body": body, "at": f"{day}T00:00:00Z",
                   "backfilled_from": note.name}, keep_existing=True)
        added += 1
    return added, read


def is_empty(slice_data: "dict | None") -> bool:
    """A window with no spend and no events: nothing a digest could report."""
    return not slice_data or (not slice_data.get("cost_usd") and not slice_data.get("event_count"))


def run_digest(cadence: str, db_path: "str | Path", vault_path: "str | Path", *,
               now: "datetime | None" = None, history_path: "Path | None" = None) -> "Path | None":
    """End-to-end: compute the cadence's slice (or trend, for monthly), append
    to history (non-monthly cadences), and write the vault note. Returns the
    written (or already-existing) note path, or None on graceful-skip —
    including an empty window, which writes nothing at all."""
    now = now if now is not None else datetime.now(timezone.utc)

    # Local import to avoid a hard dependency at module-import time for
    # callers that only need the pure functions above (e.g. unit tests).
    sys.path.insert(0, str(HERE))
    import observability_console as oc  # noqa: E402

    try:
        rollup = oc.read_rollup(db_path)
    except ValueError:
        return None

    unpriced_models = _read_unpriced_models(db_path)
    by_day_rows = _read_by_day(db_path)

    if cadence == "monthly":
        trend_rows = read_recent_history(history_path, now=now, lookback_seconds=30 * 86400)
        total_slice = compute_window_slice(rollup["by_window"], now=now, lookback_seconds=30 * 86400)
        if is_empty(total_slice) and not trend_rows:
            return None
        body = render_digest_body(
            cadence, None, now=now, trend_rows=trend_rows,
            total_slice=total_slice, unpriced_models=unpriced_models,
            subagent_share=compute_subagent_share(by_day_rows, now=now, lookback_seconds=30 * 86400),
            price_notes=_read_price_notes(db_path, now=now, lookback_seconds=30 * 86400),
        )
    else:
        lookback = _CADENCE_LOOKBACK_SECONDS[cadence]
        slice_data = compute_window_slice(rollup["by_window"], now=now, lookback_seconds=lookback)
        if is_empty(slice_data):
            return None
        append_digest_history(cadence, slice_data, now=now, history_path=history_path)
        body = render_digest_body(
            cadence, slice_data, now=now, unpriced_models=unpriced_models,
            subagent_share=compute_subagent_share(by_day_rows, now=now, lookback_seconds=lookback),
            price_notes=_read_price_notes(db_path, now=now, lookback_seconds=lookback),
        )

    return write_digest_note(vault_path, cadence, body, now=now)


def main(argv: "list[str] | None" = None) -> int:
    ap = argparse.ArgumentParser(description="Write one observability digest note.")
    ap.add_argument("--cadence", required=True, choices=("daily", "3day", "weekly", "monthly"))
    ap.add_argument("--db-path", required=True)
    ap.add_argument("--vault-path", required=True)
    ap.add_argument("--history-path", default=None)
    args = ap.parse_args(argv if argv is not None else sys.argv[1:])

    history_path = Path(args.history_path) if args.history_path else None
    target = run_digest(args.cadence, args.db_path, args.vault_path, history_path=history_path)
    if target is None:
        print("inbox_digest: no note (missing rollup or vault, or nothing to report)", file=sys.stderr)
        return 0
    print(json.dumps({"total_cost_usd": 0.0}))
    print(f"inbox_digest: wrote {target}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
