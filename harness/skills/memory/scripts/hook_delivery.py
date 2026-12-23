#!/usr/bin/env python3
"""hook_delivery.py — did memory reach the model? A small bounded counter.

The unhobbling audit (vault task 218, finding U28) found that 1,075 of 1,191
recall injections and all 331 always-load injections were replaced by the host
with a ~2 KB preview, because they were over its 10,000-character hook limit,
and that nothing said so. Task 220 fixed the sizes; this keeps the fix honest.
The two recall hooks write one row here at the point they print, and the doctor
row `memory-reached-model` and the morning note read it back.

A row is `{ts, hook, host, session, chars, injected, cut, over}`:

- `host` is `claude-code` or `antigravity`, which take different amounts
  (`hook_output_cap.BY_HOST`), so each is graded apart. A row from before
  2026-12-23 has none and is graded as `unknown`, with Claude Code's numbers,
  which is what every row was written with then;
- `hook` is `session-start` (the always-load text) or `prompt-submit` (recall's
  pointers);
- `session` is a short hash of the session id, never the id itself, and empty
  when the host sent none;
- `chars` is what the hook printed, which is what the host counts against its
  limit. Anything else the same event prints (the pending-state briefing that
  follows the always-load text) is not counted here, and the doctor row says so;
- `injected` is how many entries or pointers reached the output;
- `cut` is true when the hook cut the text to fit;
- `over` is true when `chars` passed the host's limit despite the cut.

The file is bounded two ways: past `MAX_BYTES` (128 KB) rows older than
`RETENTION_DAYS` go, and if it is still over, all but the newest `MAX_BYTES / 2`. It lives in the engine state dir, and every
function fails open: a counter that cannot write costs a row, never a hook.
Stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import engine_state  # noqa: E402
import hook_output_cap  # noqa: E402

FILE_NAME = "hook-delivery.jsonl"
RETENTION_DAYS = 14
MAX_BYTES = 128 * 1024
HOOKS = ("session-start", "prompt-submit")
UNKNOWN_HOST = "unknown"

# A day of prompts with no recall hit at all is a finding once there are this many.
MIN_PROMPTS_FOR_SILENCE = 10


def path() -> Path:
    return engine_state.engine_state_dir() / FILE_NAME


def _limits(host: str) -> tuple:
    return hook_output_cap.BY_HOST.get(host, (hook_output_cap.CAP, hook_output_cap.HOST_LIMIT))


def _session_key(session_id: Optional[str]) -> str:
    if not session_id:
        return ""
    return hashlib.sha256(str(session_id).encode("utf-8")).hexdigest()[:12]


def was_cut(text: str) -> bool:
    """Whether `hook_output_cap.clamp` cut this text: its note is the last line."""
    return text.rstrip().endswith(hook_output_cap.CUT_NOTE)


def record(hook: str, session_id: Optional[str], *, chars: int, injected: int,
           cut: bool, host: str = "claude-code", now: Optional[float] = None, file: Optional[Path] = None) -> None:
    """Append one row. Best effort: never raises."""
    now = time.time() if now is None else now
    row = {
        "ts": round(now, 3), "hook": hook, "host": host, "session": _session_key(session_id),
        "chars": int(chars), "injected": int(injected), "cut": bool(cut),
        "over": int(chars) > _limits(host)[1],
    }
    target = Path(file) if file else path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
        if target.stat().st_size > MAX_BYTES:
            _trim(target, now)
    except OSError:
        pass


def _trim(target: Path, now: float) -> None:
    """Drop rows past retention, and the oldest half when still over the ceiling."""
    try:
        rows = _read_all(target)
        keep = [r for r in rows if r["ts"] >= now - RETENTION_DAYS * 86400]
        lines = [json.dumps(r, sort_keys=True) + "\n" for r in keep]
        # Still over the ceiling after retention: keep the newest half of it.
        if sum(len(x.encode("utf-8")) for x in lines) > MAX_BYTES:
            kept, size = [], 0
            for line in reversed(lines):
                size += len(line.encode("utf-8"))
                if size > MAX_BYTES // 2:
                    break
                kept.append(line)
            lines = kept[::-1]
        if len(lines) != len(rows):
            tmp = target.with_name(target.name + f".{os.getpid()}.tmp")
            tmp.write_text("".join(lines), encoding="utf-8")
            os.replace(tmp, target)
    except OSError:
        pass


def _read_all(target: Path) -> list:
    rows = []
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return rows
    for line in text.splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict) and isinstance(r.get("ts"), (int, float)) and r.get("hook") in HOOKS:
            rows.append(r)
    return rows


def read(*, now: Optional[float] = None, hours: float = 24, file: Optional[Path] = None) -> Optional[list]:
    """The rows of the last `hours`, or None when the file has never been written."""
    target = Path(file) if file else path()
    if not target.is_file():
        return None
    now = time.time() if now is None else now
    return [r for r in _read_all(target) if r["ts"] >= now - hours * 3600]


def summarize(rows: list) -> dict:
    """What the last day's rows say, counted the way the doctor row reports it."""
    sessions = {r.get("session", "") for r in rows}
    start = [r for r in rows if r["hook"] == "session-start"]
    prompts = [r for r in rows if r["hook"] == "prompt-submit"]
    return {
        "rows": len(rows),
        "sessions": len(sessions),
        "always_load_sessions": len({r.get("session", "") for r in start if r.get("injected", 0) > 0}),
        "recall_sessions": len({r.get("session", "") for r in prompts if r.get("injected", 0) > 0}),
        "prompts": len(prompts),
        "injections": sum(int(r.get("injected", 0)) for r in rows),
        "recall_injections": sum(int(r.get("injected", 0)) for r in prompts),
        "cut": sum(1 for r in rows if r.get("cut")),
        "over": sum(1 for r in rows if r.get("over")),
        "max_chars": max((int(r.get("chars", 0)) for r in rows), default=0),
    }


def host_of(row: dict) -> str:
    host = row.get("host")
    return host if isinstance(host, str) and host in hook_output_cap.BY_HOST else UNKNOWN_HOST


def grade_hosts(*, now: Optional[float] = None, file: Optional[Path] = None) -> list:
    """`(host, status, detail)` for each host in the last day's rows, and for each
    known host the file still remembers: one that has gone quiet is said. With no
    row to go by at all, one entry whose host is ""."""
    now = time.time() if now is None else now
    kept = read(now=now, hours=RETENTION_DAYS * 24, file=file)
    by_host: dict = {host_of(r): [] for r in kept or [] if host_of(r) != UNKNOWN_HOST}
    for r in kept or []:
        if r["ts"] >= now - 86400:
            by_host.setdefault(host_of(r), []).append(r)
    if not by_host:
        return [("", *grade(None if kept is None else []))]
    return [(host, *grade(by_host[host], host)) for host in sorted(by_host)]


def grade(rows: Optional[list], host: str = "claude-code") -> tuple:
    """`(status, detail)` for one host's rows, against that host's limits.

    UNVERIFIED when there is nothing to grade (the counter has never written, or
    no hook ran in the last day); WARN when output was cut, or went over the
    host's limit, or no memory reached any session on a day with sessions, or a
    day of prompts found no recall hit at all; OK otherwise."""
    if rows is None:
        return ("UNVERIFIED", "no hook-delivery record yet: the counter starts with the release that "
                              "carries it, and writes one row each time a recall hook prints")
    if not rows:
        return ("UNVERIFIED", "no recall hook ran in the last 24 hours, so there is nothing to grade")
    s = summarize(rows)
    cap, limit = _limits(host)
    facts = (f"last 24h: {s['sessions']} session(s), {s['always_load_sessions']} got always-load text, "
             f"{s['recall_sessions']} got recall; {s['injections']} injection(s) sent "
             f"({s['recall_injections']} recall pointers); {s['cut']} cut by the "
             f"{cap:,}-character clamp; {s['over']} over the host's "
             f"{limit:,}-character limit (largest {s['max_chars']:,}). "
             "Counts recall's own output only, not the briefing printed after it")
    problems = []
    if s["over"]:
        problems.append(f"{s['over']} hook output(s) passed {limit:,} characters, "
                        "so the host did not show all of it")
    if s["cut"]:
        problems.append(f"{s['cut']} output(s) were cut to fit, so part of the memory did not reach the model")
    if s["sessions"] and not (s["always_load_sessions"] or s["recall_sessions"]):
        problems.append("no memory reached any session")
    elif s["prompts"] >= MIN_PROMPTS_FOR_SILENCE and not s["recall_injections"]:
        problems.append(f"recall sent nothing for {s['prompts']} prompts")
    if problems:
        return ("WARN", "; ".join(problems) + ". " + facts)
    return ("OK", facts)
