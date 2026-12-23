#!/usr/bin/env python3
"""session_brief.py — the one line about the night, for the jobs that send it.

A session opens on this line, and `agentmd hook harness-context` prints that one
from Go (task 214, `daemon/internal/planhook/morning.go`). This module composes
the same line for the desktop notification (`session_notify.py`), and finds the
morning note and the digest for the email (`session_email.py`).
`test_morning_line_differential.py` holds the two copies to one answer, so a
change to the line is made in both. The design is
`wiki/designs/agentm-autonomy.md`, Delivery.

The line is the morning note's headline and how long ago the note was written.
When notes stop arriving, the line says that instead. An install with no morning
note gets the digest's line, from the notes `inbox_digest.py` writes and the
park-state files `window_park.py` writes, and one that never ran either gets
nothing: the alarm is for a night that stopped, not for one that never was.
"""
from __future__ import annotations

import os as _os_engine
from pathlib import Path as _P_engine


def _engine_state_dir():
    """The engine state directory (filing-v2 part 2a). A deliberate tiny copy
    of the family resolver, pinned equal to the others by
    `scripts/test_engine_state_parity.py`."""
    override = _os_engine.environ.get("AGENTM_STATE_DIR", "").strip()
    return _P_engine(override).expanduser() if override else _P_engine.home() / ".local" / "state" / "agentm"

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent

# A digest is one page per cadence, `latest_digest_<cadence>.md`, dated by
# its `digest_date` (task 201). Before that each was its own note,
# `YYYYMMDD-digest-<cadence>`; those are still read where they are on disk
# (park notes share the folder but not `-digest-`).
_DIGEST_SLUG_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})-digest-([a-z0-9]+)$")
_DIGEST_PAGE_RE = re.compile(r"^latest_digest_([a-z0-9]+)$")
_DIGEST_DATE_RE = re.compile(r"^digest_date:\s*(\d{4})-(\d{2})-(\d{2})\s*$", re.MULTILINE)
# Finest cadence first — "the day's headline" prefers the daily digest.
_CADENCE_PRIORITY = {"daily": 0, "3day": 1, "weekly": 2, "monthly": 3}

_SPEND_RE = re.compile(r"^- Spend:\s*\$([0-9][0-9.]*)", re.MULTILINE)
_EVENTS_RE = re.compile(r"^- Events:\s*([0-9]+)", re.MULTILINE)
_MONTHLY_TOTAL_RE = re.compile(r"\*\*Total spend, last 30 days:\s*\$([0-9][0-9.]*)")
_H1_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)

_DEFAULT_DEADMAN_DAYS = 2  # matches #320's digest_ladder_stale_days_threshold


# ── resolution (device-local telemetry + vault) ──────────────────────────────
def _cache_root() -> Path:
    return Path.home() / ".cache" / "agentm" / "telemetry"


def _runner_watchdog():
    """The runner's watchdog module, imported late and defensively.

    An import error here costs the line a clause, and not the line.
    """
    import sys as _sys
    scripts = Path(__file__).resolve().parent.parent
    if str(scripts) not in _sys.path:
        _sys.path.insert(0, str(scripts))
    from runner import watchdog
    return watchdog


class _LazyWatchdog:
    def stopped_jobs(self, *, state_root=None):
        return _runner_watchdog().stopped_jobs(state_root=state_root)


watchdog_mod = _LazyWatchdog()


def default_park_dir() -> Path:
    return _cache_root() / "park"


def default_history_path() -> Path:
    return _cache_root() / "digest-history.jsonl"


def _runner_state():
    """The runner's state module, imported the way `_runner_watchdog` is."""
    scripts = Path(__file__).resolve().parent.parent
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from runner import state
    return state


def default_runner_cycle_path() -> Path:
    """Where the runner leaves its last cycle's account, asked of the runner's
    own resolver so the brief reads what the runner wrote: under a moved
    runner home as on a live machine. Until 2026-09-14 this named the
    home directory's path on its own, and a test's moved cache root left the
    brief reading the live file."""
    return _runner_state().cycle_summary_path()


def runner_refusals(path: "Path | None" = None) -> list:
    """The manifests the last runner cycle refused, as [{"file", "reason"}].
    Empty when no cycle has been recorded or none were refused. A refused
    manifest used to stop every scheduled job with only a launchd-log
    traceback to show for it; this is where it reaches the operator."""
    if path is not None:
        p = Path(path)
    else:
        try:
            p = default_runner_cycle_path()
        except Exception:
            # The runner package is out of reach, so there is no cycle to
            # read, and the line does without the clause.
            return []
    if not p.is_file():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    rows = data.get("refused") if isinstance(data, dict) else None
    return [r for r in (rows or []) if isinstance(r, dict) and r.get("file")]


def _refusal_names(refused: list) -> str:
    names = ", ".join(str(r["file"]) for r in refused[:3])
    return names + (", …" if len(refused) > 3 else "")


def _refusal_clause(refused: list) -> str:
    if not refused:
        return ""
    n = len(refused)
    return (f" · ⚠ runner refused {n} manifest{'s' if n != 1 else ''}: {_refusal_names(refused)}"
            " (every other job still runs; see `agentm-runner.sh health`)")


def parked_jobs(state_root: "Path | None" = None) -> list:
    """Job names the watchdog has parked at its `stop` rung, sorted.

    A refused manifest already reaches the operator here; a parked job did not,
    and it is the same class of silence with a longer fuse. `health-pass` sat
    at `stop` from 2026-07-25 to 2026-09-07 — the local health scorecard simply
    was not produced for six weeks — and the only record of it anywhere was a
    JSON file no surface read. Another job had been parked since
    2026-07-19 and nobody knew at all.
    """
    try:
        return [name for name, _ in watchdog_mod.stopped_jobs(state_root=state_root)]
    except Exception:
        # The line does without the clause.
        return []


def _parked_clause(parked: list) -> str:
    if not parked:
        return ""
    n = len(parked)
    names = ", ".join(parked[:3]) + (", …" if len(parked) > 3 else "")
    return (f" · ⚠ {n} job{'s' if n != 1 else ''} parked by the watchdog: {names}"
            " (they do not run until resumed: agentm-runner.sh resume <job>)")


def resolve_vault(arg_path: "str | None" = None) -> "Path | None":
    """arg → $MEMORY_ROOT → ~/.claude/.agentm-config.json → None.

    A job may run with no MEMORY_ROOT, so fall back to the config's dual key
    (the V5-8 `plugins.obsidian-vault.vault_path`, then the legacy flat
    `vault_path`).

    What every reader here wants is the memory root — the directory holding
    `diagnostics/` — which is what `$MEMORY_ROOT` names. The config's
    vault path is the vault root, so the fallback joins the configured
    `plugins.obsidian-vault.memory_root` onto it when there is one. Without the
    join the line looked for `<vault>/diagnostics/` beside `agent/` and reported
    "no digest note delivered" over a ladder that was delivering fine."""
    if arg_path:
        p = Path(arg_path).expanduser()
        return p if p.is_dir() else None
    env = (os.environ.get("MEMORY_ROOT") or os.environ.get("MEMORY_VAULT_PATH", "")).strip()
    if env:
        p = Path(env).expanduser()
        if p.is_dir():
            return p
    prefix = os.environ.get("AGENTM_INSTALL_PREFIX", str(Path.home() / ".claude"))
    cfg = Path(prefix) / ".agentm-config.json"
    if cfg.is_file():
        try:
            d = json.loads(cfg.read_text(encoding="utf-8", errors="replace"))
            v = (d.get("plugins.obsidian-vault.vault_path") or d.get("vault_path") or "").strip()
            if v:
                p = Path(v).expanduser()
                sub = str(d.get("plugins.obsidian-vault.memory_root") or "").strip().strip("/")
                if sub and not Path(sub).is_absolute() and (p / sub).is_dir():
                    p = p / sub
                return p if p.is_dir() else None
        except (OSError, ValueError, AttributeError):
            return None
    return None


# ── digest / park / history readers (each defensive → benign default) ────────
def _safe_read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def latest_digest(vault: Path) -> "dict | None":
    """The newest delivered digest note under `<vault>/desk/briefs/`, or None.

    Newest by slug date; ties (same date, multiple cadences) resolve to the
    finest cadence — "the day's headline" is the daily digest when one landed.
    Returns {date, cadence, slug, path, mtime, spend, events, headline}."""
    d = Path(vault) / "diagnostics/digests"
    if not d.is_dir():
        return None
    best = None  # (date, -cadence_priority_inverted) tuple for max()
    best_key = None
    try:
        for p in d.glob("*digest*.md"):
            if not p.is_file():
                continue
            m = _DIGEST_SLUG_RE.match(p.stem)
            page = _DIGEST_PAGE_RE.match(p.stem)
            if m:
                ymd, cadence = m.groups()[:3], m.group(4)
            elif page:
                dm = _DIGEST_DATE_RE.search(_safe_read(p).split("\n---", 1)[0])
                if not dm:
                    continue
                ymd, cadence = dm.groups(), page.group(1)
            else:
                continue
            try:
                dt = datetime(int(ymd[0]), int(ymd[1]), int(ymd[2]), tzinfo=timezone.utc)
            except ValueError:
                continue
            # Sort key: later date wins; on a tie, finer cadence (lower priority
            # number) wins → negate so max() picks it.
            key = (dt, -_CADENCE_PRIORITY.get(cadence, 99))
            if best_key is None or key > best_key:
                best_key = key
                best = (p, dt, cadence)
    except OSError:
        pass
    if best is None:
        return None
    path, dt, cadence = best
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = None
    body = _safe_read(path)
    spend = None
    events = None
    if cadence == "monthly":
        mt = _MONTHLY_TOTAL_RE.search(body)
        if mt:
            spend = _to_float(mt.group(1))
    else:
        sm = _SPEND_RE.search(body)
        if sm:
            spend = _to_float(sm.group(1))
        em = _EVENTS_RE.search(body)
        if em:
            events = _to_int(em.group(1))
    headline = _build_headline(cadence, spend, events, body)
    return {
        "date": dt, "cadence": cadence, "slug": path.stem, "path": path,
        "mtime": mtime, "spend": spend, "events": events, "headline": headline,
    }


MORNING_DIR = Path("diagnostics") / "morning"
MORNING_STABLE = "latest_morning_note.md"
_MORNING_DATED_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_FM_LINE_RE = re.compile(r"^(date|headline):\s*(.*)$")


def latest_morning_note(vault: Path) -> "dict | None":
    """The morning note's mirror (else the newest dated note), or None.

    Returns {date, headline, path, mtime}; `date` is the note's own date line,
    `headline` its first section in one line (morning_note.py writes both)."""
    d = Path(vault) / MORNING_DIR
    path = d / MORNING_STABLE
    if not path.is_file():
        try:
            dated = sorted(p for p in d.glob("*.md") if _MORNING_DATED_RE.match(p.stem))
        except OSError:
            dated = []
        if not dated:
            return None
        path = dated[-1]
    text = _safe_read(path)
    if not text.startswith("---"):
        return None
    fields = {}
    for line in text.split("\n---", 1)[0].splitlines()[1:]:
        m = _FM_LINE_RE.match(line)
        if m:
            fields[m.group(1)] = m.group(2).strip()
    headline = fields.get("headline", "")
    if headline.startswith('"'):
        try:
            headline = json.loads(headline)
        except ValueError:
            headline = headline.strip('"')
    dm = _MORNING_DATED_RE.match(fields.get("date", ""))
    if not dm or not headline:
        return None
    try:
        date = datetime(int(dm.group(1)), int(dm.group(2)), int(dm.group(3)), tzinfo=timezone.utc)
        mtime = path.stat().st_mtime
    except (ValueError, OSError):
        return None
    return {"date": date, "headline": headline, "path": path, "mtime": mtime}


def _to_float(s: str) -> "float | None":
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _to_int(s: str) -> "int | None":
    try:
        return int(s)
    except (TypeError, ValueError):
        return None


def _build_headline(cadence: str, spend: "float | None", events: "int | None", body: str) -> str:
    if cadence == "monthly" and spend is not None:
        return f"monthly digest: ${spend:,.2f} over 30 days"
    if spend is not None:
        tail = f", {events} events" if events is not None else ""
        return f"{cadence} digest: ${spend:,.2f}{tail}"
    # Fall back to the note's own H1 if the body shape changed.
    m = _H1_RE.search(body)
    if m:
        return m.group(1).strip()
    return f"{cadence} digest"


def count_parked(park_dir: Path) -> int:
    """Live parked runs awaiting the operator's one-paste resume — the
    observability-native 'needs your eye' signal (`window_park.py`)."""
    if not Path(park_dir).is_dir():
        return 0
    try:
        return sum(1 for p in Path(park_dir).glob("*-park-state.json") if p.is_file())
    except OSError:
        return 0


def history_latest_date(history_path: Path) -> "datetime | None":
    """The newest `date` recorded in the digest-history ledger — evidence the
    ladder *computed* a digest even when no note reached `_briefs/`. The gap
    between this and `latest_digest()` is the note-delivery stall #320 fixed
    at the runner; surfacing it here composes the two diagnoses in one line."""
    p = Path(history_path)
    if not p.is_file():
        return None
    best = None
    for line in _safe_read(p).splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except (json.JSONDecodeError, ValueError):
            continue
        raw = (row.get("date") or "").strip() if isinstance(row, dict) else ""
        if not raw:
            continue
        try:
            dt = datetime.strptime(raw[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if best is None or dt > best:
            best = dt
    return best


# ── age formatting ───────────────────────────────────────────────────────────
def _age_phrase(seconds: float) -> str:
    seconds = max(0.0, seconds)
    if seconds < 90:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    return f"{int(seconds // 86400)}d ago"


def _days_between(later: datetime, earlier: datetime) -> int:
    return max(0, (later.date() - earlier.date()).days)


# ── the line + its anti-fatigue signature ───────────────────────────────────
def build_brief(
    *, vault: Path, now: datetime, deadman_days: int = _DEFAULT_DEADMAN_DAYS,
    park_dir: "Path | None" = None, history_path: "Path | None" = None,
    runner_cycle_path: "Path | None" = None,
) -> "dict | None":
    """Compose the observability line, or None when there is honestly nothing
    to say (the ladder was never configured on this vault). Returns
    {"line": str, "signature": str}; the signature is what the line says without
    how long ago, so a caller can tell a repeat."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    park_dir = Path(park_dir) if park_dir is not None else default_park_dir()
    history_path = Path(history_path) if history_path is not None else default_history_path()

    morning = latest_morning_note(vault)
    digest = latest_digest(vault)
    hist_latest = history_latest_date(history_path)
    refused = runner_refusals(runner_cycle_path)
    if morning is None and digest is None and hist_latest is None:
        parked_by_watchdog = parked_jobs()
        if parked_by_watchdog and not refused:
            n = len(parked_by_watchdog)
            names = ", ".join(parked_by_watchdog[:3])
            return {"line": f"[agentm] ⚠ Runner — {n} job{'s' if n != 1 else ''} "
                            f"parked by the watchdog: {names}; they do not run "
                            f"until resumed.",
                    "signature": f"parked|{names}"}
        if refused:
            # The ladder never ran here, but the runner has something to say.
            n = len(refused)
            return {"line": f"[agentm] ⚠ Runner — refused {n} manifest{'s' if n != 1 else ''}: "
                            f"{_refusal_names(refused)}; every other job still runs.",
                    "signature": f"refused|{_refusal_names(refused)}"}
        return None  # honest-quiet: ladder never ran here

    parked = count_parked(park_dir)
    parked_clause = ""
    if parked > 0:
        parked_clause = f" · {parked} run{'s' if parked != 1 else ''} parked, awaiting resume"
    parked_clause += _refusal_clause(refused)
    parked_by_watchdog = parked_jobs()
    parked_clause += _parked_clause(parked_by_watchdog)
    refusal_sig = f"|refused={len(refused)}|parked={len(parked_by_watchdog)}"

    hist_str = hist_latest.strftime("%Y-%m-%d") if hist_latest is not None else None

    if morning is not None:
        stale_days = _days_between(now, morning["date"])
        last = morning["date"].strftime("%Y-%m-%d")
        if stale_days < deadman_days:
            # The morning note's first section, in one line, and how long ago
            # the note was written.
            age = _age_phrase(now.timestamp() - morning["mtime"])
            line = f"[agentm] Morning — {morning['headline']} (written {age}){parked_clause}."
            return {"line": line, "signature": f"morning|{last}|{parked}{refusal_sig}"}
        # Deadman — the note stopped arriving, so the night stopped finishing.
        line = (
            f"[agentm] ⚠ Morning note — none in {stale_days} days (last: {last}); "
            f"the night has stopped finishing — see runner.{parked_clause}"
        )
        return {"line": line, "signature": f"morning-deadman|{last}|{stale_days}|{parked}{refusal_sig}"}

    if digest is not None:
        stale_days = _days_between(now, digest["date"])
        if stale_days < deadman_days:
            # Fresh — the workhorse headline + how long ago the cycle ran.
            if digest["mtime"] is not None:
                age = _age_phrase(now.timestamp() - digest["mtime"])
            else:
                age = f"{stale_days}d ago" if stale_days else "today"
            line = f"[agentm] Observability — {digest['headline']} (last cycle {age}){parked_clause}."
            signature = f"fresh|{digest['slug']}|{parked}{refusal_sig}"
            return {"line": line, "signature": signature}
        # Deadman — a note exists but the ladder has gone quiet.
        extra = ""
        if hist_str and hist_latest is not None and hist_latest > digest["date"]:
            extra = f" Digests computed through {hist_str} but not delivered — see runner."
        last = digest["date"].strftime("%Y-%m-%d")
        line = (
            f"[agentm] ⚠ Observability — no digest in {stale_days} days, "
            f"ladder stalled (last: {last}).{extra}{parked_clause}"
        )
        signature = f"deadman|{last}|{stale_days}|{hist_str or '-'}|{parked}{refusal_sig}"
        return {"line": line, "signature": signature}

    # No digest note at all, but the ledger shows the ladder ran before → the
    # note-delivery path is broken (exactly the current stall's shape).
    line = (
        f"[agentm] ⚠ Observability — no digest note delivered to _briefs/ "
        f"(ladder last computed {hist_str}, but no note reached the vault — see runner)"
        f"{parked_clause}."
    )
    signature = f"deadman-nonote|{hist_str}|{parked}{refusal_sig}"
    return {"line": line, "signature": signature}
