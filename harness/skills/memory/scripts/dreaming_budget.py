#!/usr/bin/env python3
"""dreaming_budget.py — the dreaming run's budget is a share of each weekly quota.

The nightly run (the lesson compile, the recall judge and the other checks, the
field brief) may use at most `dreaming.quota_week_pct` percent (default 10) of
each weekly quota over any rolling seven days, in total, not per night. A night's
allowance is the budget minus what the run itself used in the last seven days.
Each quota is counted on its own:

    claude         the Claude subscription week
    gemini-weekly  Antigravity's "Gemini Models" week
    3p-weekly      Antigravity's "Claude and GPT models" week

# Antigravity is measured

`agy usage --json` makes no model call and reports each bucket's exact
`remaining_fraction`. The compile reads it before the first digest and after
every one; a fall in the model's weekly bucket is that call's use, a rise (the
week reset) counts as zero, and each call is a dated line in `agy-ledger.jsonl`
in the `dreaming-budget/` folder of agentm's state directory.

# Claude keeps fixed dollar limits, unless you ask for the share

The share does not hold Claude: `dreaming.claude_share` is off by default, the
mode is `fallback`, and the fixed dollar limits apply. The floor still holds
whenever the status line has recorded the week. With `dreaming.claude_share`
true, the share is worked out as follows.

Nothing a script can call reads the Claude subscription quota; only the
interactive status line carries `rate_limits`. crickets' `tokens` status-line
meter keeps those snapshots (`rate-limits.jsonl`, with the session's cost beside
each). Two snapshots in a row from one session, in one week, give a price for
1% of the week in list dollars; the median of the recent pairs is the night's
conversion, and the spend ledger enforces the night's allowance as dollars.
When the first snapshot after a night shows the week's percentage moved across
it, and no interactive snapshot fell inside the night, that observed change
replaces the estimate in the seven-day tally. With fewer than `MIN_PAIRS` pairs
there is no price yet: the mode is `fallback`, and the old dollar limits apply.

# Falling behind is recorded

Each night the compile records its backlog (`backlog.jsonl`): slices waiting,
the oldest one's age, those the budget deferred tonight. `falling_behind` says
when the run is behind, and the morning note and the machinery doctor print it.

`python3 dreaming_budget.py status [--json]` prints the allowance from live
state, reading only (agy usage is one free call).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import engine_state  # noqa: E402

CONFIG_KEY = "dreaming.quota_week_pct"
# Whether the share holds Claude too. Off: fixed dollar limits do.
CLAUDE_SHARE_KEY = "dreaming.claude_share"
DEFAULT_PCT = 10.0
# The floor: dreaming stops on a quota whose week has less than this share left,
# whatever its budget still allows, so the operator's own use keeps the rest.
FLOOR_KEY = "dreaming.quota_floor_pct"
DEFAULT_FLOOR = 10.0
WEEK = 7 * 86400
STATE_SUBDIR = "dreaming-budget"

CLAUDE = "claude"
GEMINI = "gemini-weekly"
THIRD_PARTY = "3p-weekly"
QUOTAS = (CLAUDE, GEMINI, THIRD_PARTY)
LABELS = {CLAUDE: "Claude", GEMINI: "Gemini", THIRD_PARTY: "Claude and GPT on Antigravity"}

# A price for 1% of the Claude week needs this many pairs of snapshots.
MIN_PAIRS = 3
# Only this many of the newest pairs set the price (their median).
KEEP_PAIRS = 15
# A pair spans at most this long; a longer gap holds use no snapshot saw.
MAX_PAIR_SECONDS = 6 * 3600
# An observation of a night spans at most this long, for the same reason.
MAX_OBSERVE_SECONDS = 24 * 3600
# Snapshots older than this are not read for a price.
SNAPSHOT_DAYS = 14

# The compile's falling-behind thresholds.
BEHIND_OLDEST_DAYS = 2.0
BEHIND_GROWTH_NIGHTS = 3
# A slice the budget deferred waits this long before it is dropped.
DEFERRED_MAX_DAYS = 14
BACKLOG_KEEP = 30

AGY_LEDGER = "agy-ledger.jsonl"
AGY_LEDGER_KEEP_DAYS = 14
BACKLOG = "backlog.jsonl"
OBSERVED = "claude-observed.json"
SPEND_LEDGER = "spend-ledger.json"


# ── where, and how much ──────────────────────────────────────────────────────

def install_prefix() -> Path:
    return Path(os.environ.get("AGENTM_INSTALL_PREFIX") or (Path.home() / ".claude"))


def state_dir() -> Path:
    return engine_state.engine_state_dir() / STATE_SUBDIR


def runner_state_dir() -> Path:
    """The runner's state folder, by the rule `runner.state` follows."""
    env = os.environ.get("AGENTM_RUNNER_HOME")
    home = Path(env).expanduser() if env else Path.home() / ".agentm" / "runner"
    return home / "state"


def rate_limits_path() -> Path:
    """Where crickets' status-line meter writes the snapshots."""
    for var in ("AGENTM_RATE_LIMITS_LOG", "CRICKETS_RATE_LIMITS_LOG"):
        if os.environ.get(var):
            return Path(os.environ[var]).expanduser()
    base = os.environ.get("XDG_STATE_HOME")
    root = Path(base) if base else Path.home() / ".local" / "state"
    return root / "crickets" / "rate-limits.jsonl"


def _config_pct(key: str, default: float, prefix: Optional[Path]) -> float:
    p = (prefix or install_prefix()) / ".agentm-config.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    v = data.get(key) if isinstance(data, dict) else None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return default
    v = float(v)
    return v if math.isfinite(v) and 0 <= v <= 100 else default


def budget_pct(prefix: Optional[Path] = None) -> float:
    """The weekly share, from config, else 10. A value that is not a finite
    number from 0 to 100 is ignored: a typo must not lift the budget."""
    return _config_pct(CONFIG_KEY, DEFAULT_PCT, prefix)


def claude_share(prefix: Optional[Path] = None) -> bool:
    """Whether the weekly share holds Claude too; only a literal `true` turns it on."""
    data = _read_json((prefix or install_prefix()) / ".agentm-config.json", {})
    return isinstance(data, dict) and data.get(CLAUDE_SHARE_KEY) is True


def floor_pct(prefix: Optional[Path] = None) -> float:
    """The share of a week that dreaming leaves untouched, from config, else 10.
    A value that is not a finite number from 0 to 100 is ignored."""
    return _config_pct(FLOOR_KEY, DEFAULT_FLOOR, prefix)


def night_of(now: float) -> str:
    """The night a moment belongs to: noon to noon, local time (the spend ledger's rule)."""
    return (datetime.fromtimestamp(now) - timedelta(hours=12)).date().isoformat()


def night_start(now: float) -> float:
    """The noon that opened the night `now` is in."""
    d = datetime.fromtimestamp(now) - timedelta(hours=12)
    return datetime(d.year, d.month, d.day, 12).timestamp()


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _read_jsonl(path: Path) -> list:
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict):
                    out.append(rec)
    except OSError:
        pass
    return out


def _num(v) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    v = float(v)
    return v if math.isfinite(v) else None


# ── Antigravity: measured ────────────────────────────────────────────────────

def _run(argv, input_text=None, cwd=None, timeout=60, env=None):
    proc = subprocess.run(argv, input=input_text, capture_output=True, text=True, cwd=cwd,
                          timeout=timeout, env=env, encoding="utf-8", errors="replace")
    return proc.returncode, proc.stdout, proc.stderr


def parse_agy_usage(text: str) -> Optional[dict]:
    """`{bucket id: {"remaining", "window", "reset", "group"}}` from `agy usage
    --json`, or None when the text is not that. `remaining` is a fraction, 0 to 1."""
    try:
        data = json.loads(text)
        groups = data["command"]["data"]["groups"]
    except (ValueError, KeyError, TypeError):
        return None
    out: dict = {}
    for g in groups if isinstance(groups, list) else []:
        for b in (g.get("buckets") or []) if isinstance(g, dict) else []:
            rem = _num(b.get("remaining_fraction")) if isinstance(b, dict) else None
            if rem is None or not b.get("id"):
                continue
            out[str(b["id"])] = {"remaining": min(1.0, max(0.0, rem)), "window": str(b.get("window") or ""),
                                 "reset": str(b.get("reset_time") or ""), "group": str(g.get("name") or "")}
    return out or None


def read_agy_usage(runner: Optional[Callable] = None) -> Optional[dict]:
    """One free `agy usage --json` call, parsed; None when it cannot be read."""
    # CRICKETS_HOOKS=off: no crickets hook runs in this call either.
    env = dict(os.environ, CRICKETS_HOOKS="off")
    try:
        code, out, _err = (runner or _run)(["agy", "usage", "--json"], timeout=60, env=env)
    except Exception:
        return None
    return parse_agy_usage(out) if code == 0 else None


def quota_for_model(model: str) -> str:
    """The weekly bucket a model draws on: Claude and GPT models share one, Gemini the other."""
    low = (model or "").lower()
    return THIRD_PARTY if ("claude" in low or "gpt" in low) else GEMINI


def agy_ledger_path() -> Path:
    return state_dir() / AGY_LEDGER


def agy_week_pct(bucket: str, now: float, *, path: Optional[Path] = None) -> float:
    """Percent of the bucket's week the dreaming run used in the last seven days."""
    total = 0.0
    for r in _read_jsonl(path or agy_ledger_path()):
        t, used = _num(r.get("t")), _num(r.get("used_pct"))
        if r.get("bucket") == bucket and t is not None and used is not None and now - WEEK < t <= now + 60:
            total += used
    return total


def agy_since_pct(bucket: str, since: float, now: float, *, path: Optional[Path] = None) -> float:
    total = 0.0
    for r in _read_jsonl(path or agy_ledger_path()):
        t, used = _num(r.get("t")), _num(r.get("used_pct"))
        if r.get("bucket") == bucket and t is not None and used is not None and since <= t <= now + 60:
            total += used
    return total


class AgyMeter:
    """Reads `agy usage` around calls and books what each one used.

    `start()` takes the first reading; `measure(model, label)` is called after
    each agy call and books the fall in the model's weekly bucket since the
    last reading. A reading that fails leaves that call unmeasured (counted in
    `unmeasured`) and the next one starts afresh.
    """

    def __init__(self, runner: Optional[Callable] = None, *, clock: Callable[[], float] = time.time,
                 path: Optional[Path] = None):
        self.runner = runner
        self.clock = clock
        self.path = path
        self.last: Optional[dict] = None
        self.unmeasured = 0

    def start(self) -> bool:
        self.last = read_agy_usage(self.runner)
        return self.last is not None

    def measure(self, model: str, label: str = "") -> Optional[float]:
        new = read_agy_usage(self.runner)
        bucket = quota_for_model(model)
        before, self.last = self.last, new
        a = (before or {}).get(bucket)
        b = (new or {}).get(bucket)
        if a is None or b is None:
            self.unmeasured += 1
            return None
        # A rise is the week resetting under the call: it counts as zero.
        used = max(0.0, (a["remaining"] - b["remaining"]) * 100.0)
        rec = {"t": round(self.clock(), 1), "bucket": bucket, "used_pct": round(used, 6),
               "model": model, "label": label}
        path = self.path or agy_ledger_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, sort_keys=True) + "\n")
        self._trim(path)
        return used

    def _trim(self, path: Path) -> None:
        try:
            if path.stat().st_size < 200_000:
                return
            keep = self.clock() - AGY_LEDGER_KEEP_DAYS * 86400
            recs = [r for r in _read_jsonl(path) if (_num(r.get("t")) or 0) >= keep]
            path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in recs), encoding="utf-8")
        except OSError:
            pass


# ── Claude: estimated, then corrected ────────────────────────────────────────

def read_snapshots(path: Optional[Path] = None) -> list:
    """The meter's snapshots, oldest first, those that carry a time."""
    recs = [r for r in _read_jsonl(path or rate_limits_path()) if _num(r.get("t")) is not None]
    return sorted(recs, key=lambda r: r["t"])


def _seven(rec: dict) -> Optional[tuple]:
    w = rec.get("seven_day")
    if not isinstance(w, dict):
        return None
    pct, resets = _num(w.get("pct")), _num(w.get("resets_at"))
    return (pct, resets) if pct is not None and resets is not None else None


def claude_remaining(snaps: list, now: float) -> Optional[float]:
    """The percent of the Claude week left at the newest snapshot, or None when
    no snapshot carries the week or the week has reset since it was taken."""
    for r in reversed(snaps):
        w = _seven(r)
        if w is None:
            continue
        pct, resets = w
        return max(0.0, 100.0 - pct) if resets > now else None
    return None


def calibrate(snaps: list, now: float) -> tuple:
    """`(list dollars per 1% of the Claude week, pairs used)`; the price is None
    until `MIN_PAIRS` pairs exist.

    A pair is two snapshots in a row from one session, in one week, no more than
    six hours apart, with the week's percentage up and the session's cost up:
    the dollars between them over the percent between them. Snapshots from
    another session in between would have broken the row, so a pair holds one
    session's use alone (sub-agents and other clients show only as extra
    percent, which makes the price cheaper and the budget stricter, never looser).
    The newest `KEEP_PAIRS` pairs set the price, by their median.
    """
    recent = [s for s in snaps if now - SNAPSHOT_DAYS * 86400 <= s["t"] <= now + 60]
    prices = []
    for a, b in zip(recent, recent[1:]):
        sa, sb = _seven(a), _seven(b)
        ca, cb = _num(a.get("cost_usd")), _num(b.get("cost_usd"))
        if (sa is None or sb is None or ca is None or cb is None or not a.get("session_id")
                or a.get("session_id") != b.get("session_id") or sa[1] != sb[1]
                or b["t"] - a["t"] > MAX_PAIR_SECONDS):
            continue
        dpct, dcost = sb[0] - sa[0], cb - ca
        if dpct > 0 and dcost > 0:
            prices.append(dcost / dpct)
    prices = prices[-KEEP_PAIRS:]
    if len(prices) < MIN_PAIRS:
        return None, len(prices)
    return statistics.median(prices), len(prices)


def read_ledger_nights(runner_state: Optional[Path] = None) -> dict:
    """The spend ledger's nights, `{night: record}`; empty when unreadable."""
    data = _read_json((runner_state or runner_state_dir()) / SPEND_LEDGER, {})
    nights = data.get("nights") if isinstance(data, dict) else None
    return nights if isinstance(nights, dict) else {}


def _week_keys(now: float, *, exclude_tonight: bool) -> list:
    """The night keys of the rolling seven: tonight and the six before it."""
    tonight = datetime.fromtimestamp(now) - timedelta(hours=12)
    keys = [(tonight - timedelta(days=i)).date().isoformat() for i in range(7)]
    return keys[1:] if exclude_tonight else keys


def observe_nights(nights: dict, snaps: list, observed: dict) -> dict:
    """`observed` plus every night whose use the status line saw directly.

    A night's calls ran from `first_at` to `last_at` (the spend ledger notes
    both). The snapshot just before the first and the first one after the last
    give the change in the week's percentage across the night, if both are in
    one week, no more than a day apart, and no snapshot (no interactive
    response) fell inside the calls. A change of zero keeps the estimate: the
    percentage is too coarse to say the night used nothing.
    """
    out = {k: dict(v) for k, v in observed.items() if isinstance(v, dict)}
    for key, n in nights.items():
        first, last = _num((n or {}).get("first_at")), _num((n or {}).get("last_at"))
        if key in out or first is None or last is None:
            continue
        before = [s for s in snaps if s["t"] <= first and _seven(s)]
        after = [s for s in snaps if s["t"] > last and _seven(s)]
        if not before or not after:
            continue
        s0, s1 = before[-1], after[0]
        if any(first < s["t"] <= last for s in snaps):
            continue
        p0, p1 = _seven(s0), _seven(s1)
        if p0[1] != p1[1] or s1["t"] - s0["t"] > MAX_OBSERVE_SECONDS:
            continue
        delta = p1[0] - p0[0]
        if delta > 0:
            out[key] = {"pct": round(delta, 4), "from": s0["t"], "to": s1["t"]}
    return out


def claude_week(nights: dict, now: float, dpp: Optional[float], observed: dict, *,
                exclude_tonight: bool = False) -> dict:
    """The dreaming run's use of the Claude week over the rolling seven nights.

    `pct` is None when a night has spend that cannot be priced (no calibration
    and no observation). `estimated` is True while any night counts by estimate.
    """
    pct, estimated, unpriced = 0.0, False, 0.0
    per = {}
    for key in _week_keys(now, exclude_tonight=exclude_tonight):
        n = nights.get(key) or {}
        spent = _num(n.get("spent_usd")) or 0.0
        if key in observed and _num(observed[key].get("pct")) is not None:
            per[key] = (float(observed[key]["pct"]), False)
        elif spent > 0 and dpp:
            per[key] = (spent / dpp, True)
        elif spent > 0:
            unpriced += spent
            continue
        else:
            continue
        pct += per[key][0]
        estimated = estimated or per[key][1]
    return {"pct": None if unpriced else pct, "estimated": estimated, "nights": per,
            "unpriced_usd": round(unpriced, 4)}


def claude_status(now: Optional[float] = None, *, nights: Optional[dict] = None,
                  snaps: Optional[list] = None, prefix: Optional[Path] = None,
                  write: bool = False) -> dict:
    """The Claude allowance for the night `now` is in.

    `mode` is `quota` once a price exists, and `allowance_usd` is then what the
    budget leaves after the six nights before this one; `fallback` otherwise,
    with no dollar figure, and the caller keeps its old dollar limits.
    `write=True` keeps any observation this call found.
    """
    now = time.time() if now is None else now
    pct = budget_pct(prefix)
    nights = read_ledger_nights() if nights is None else nights
    snaps = read_snapshots() if snaps is None else snaps
    share = claude_share(prefix)
    dpp, pairs = calibrate(snaps, now) if share else (None, 0)
    path = state_dir() / OBSERVED
    observed = _read_json(path, {})
    observed = observed if isinstance(observed, dict) else {}
    seen = observe_nights(nights, snaps, observed)
    if write and seen != observed:
        try:
            _write_json(path, seen)
        except OSError:
            pass
    floor = floor_pct(prefix)
    remaining = claude_remaining(snaps, now)
    st = {"quota": CLAUDE, "budget_pct": pct, "dollars_per_pct": dpp, "pairs": pairs,
          "snapshots": len(snaps), "mode": "quota" if dpp else "fallback",
          "floor_pct": floor, "remaining_pct": remaining,
          "floor_hit": remaining is not None and remaining <= floor}
    if st["floor_hit"]:
        st.update(allowance_usd=0.0 if dpp else None, allowance_pct=0.0, used_pct=None, estimated=True,
                  note=(f"the Claude week has {remaining:.1f}% left, at or under the {floor:g}% floor: "
                        "dreaming spends nothing on Claude tonight"))
        return st
    if not dpp:
        st.update(allowance_usd=None, allowance_pct=None, used_pct=None, estimated=True,
                  note=(f"the Claude week is not priced yet ({pairs} of {MIN_PAIRS} snapshot pairs): "
                        "the old dollar limits apply") if share else
                       "the weekly share does not hold Claude: fixed dollar limits do")
        return st
    before = claude_week(nights, now, dpp, seen, exclude_tonight=True)
    left = max(0.0, pct - (before["pct"] or 0.0))
    if remaining is not None:
        # Never plan past the floor: the week's last share stays the operator's.
        left = min(left, max(0.0, remaining - floor))
    st.update(allowance_pct=round(left, 4), allowance_usd=round(left * dpp, 4),
              used_pct=round(before["pct"] or 0.0, 4), estimated=before["estimated"],
              note=f"{left:.2f}% of the Claude week left tonight, about ${left * dpp:.2f}")
    return st


# ── the night's budget, for the compile ──────────────────────────────────────

class NightBudget:
    """What one compile run may spend: Claude through the spend ledger, Antigravity
    by measured use. Built once at the start of the night."""

    def __init__(self, *, now: float, pct: float, claude: dict, meter: AgyMeter, metered: bool,
                 agy_path: Optional[Path] = None, floor: float = DEFAULT_FLOOR):
        self.now = now
        self.pct = pct
        self.floor = floor
        self.claude = claude
        self.meter = meter
        self.metered = metered
        self.agy_path = agy_path
        self.agy_deferred = 0

    @classmethod
    def open(cls, *, now: Optional[float] = None, runner: Optional[Callable] = None,
             clock: Callable[[], float] = time.time, agy: bool = True) -> "NightBudget":
        now = clock() if now is None else now
        meter = AgyMeter(runner, clock=clock)
        metered = meter.start() if agy else False
        return cls(now=now, pct=budget_pct(), claude=claude_status(now, write=True), meter=meter,
                   metered=metered, floor=floor_pct())

    def agy_used(self, model: str) -> float:
        return agy_week_pct(quota_for_model(model), self.meter.clock(), path=self.agy_path)

    def agy_room(self, model: str) -> bool:
        """True while the model's weekly bucket has budget left, counting what this run has
        booked, and the week, at the latest reading, has more than the floor left."""
        if self.agy_used(model) >= self.pct - 1e-9:
            return False
        reading = (self.meter.last or {}).get(quota_for_model(model))
        return reading is None or reading["remaining"] * 100.0 > self.floor + 1e-9

    def agy_floor_hit(self, model: str) -> bool:
        reading = (self.meter.last or {}).get(quota_for_model(model))
        return reading is not None and reading["remaining"] * 100.0 <= self.floor + 1e-9

    @property
    def claude_mode(self) -> str:
        return self.claude.get("mode", "fallback")


# ── the backlog, and when it is behind ───────────────────────────────────────

def backlog_path() -> Path:
    return state_dir() / BACKLOG


def record_backlog(rec: dict, *, path: Optional[Path] = None) -> None:
    """One record a night, by its `day`; a later run of the same day replaces it."""
    path = path or backlog_path()
    recs = [r for r in _read_jsonl(path) if r.get("day") != rec.get("day")] + [rec]
    recs = sorted(recs, key=lambda r: str(r.get("day")))[-BACKLOG_KEEP:]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in recs), encoding="utf-8")


def read_backlog(path: Optional[Path] = None) -> list:
    return sorted(_read_jsonl(path or backlog_path()), key=lambda r: str(r.get("day")))


def falling_behind(history: list) -> list:
    """Why the run is behind, newest record last in `history`; empty when it is not.

    Behind: any slice deferred tonight by the budget, the oldest waiting slice
    older than two days, or the backlog up three nights running.
    """
    if not history:
        return []
    last = history[-1]
    why = []
    n = int(last.get("deferred") or 0)
    if n:
        why.append(f"{n} slice(s) deferred by the budget")
    oldest = _num(last.get("oldest_days"))
    if oldest is not None and oldest > BEHIND_OLDEST_DAYS and int(last.get("waiting") or 0) > 0:
        why.append(f"the oldest waiting slice is {oldest:.0f} days old")
    tail = [int(r.get("waiting") or 0) for r in history[-(BEHIND_GROWTH_NIGHTS + 1):]]
    if len(tail) == BEHIND_GROWTH_NIGHTS + 1 and all(b > a for a, b in zip(tail, tail[1:])):
        why.append(f"the backlog grew {BEHIND_GROWTH_NIGHTS} nights running ({' to '.join(map(str, tail))})")
    return why


def _fmt_pct(v: float) -> str:
    return f"{v:.1f}"


def behind_sentence(history: list) -> str:
    """The plain line for a run that is behind, or an empty string."""
    why = falling_behind(history)
    if not why:
        return ""
    last = history[-1]
    waiting = int(last.get("waiting") or 0)
    oldest = _num(last.get("oldest_days"))
    head = f"Dreaming is falling behind: {waiting} slice{'' if waiting == 1 else 's'} waiting"
    if oldest is not None and waiting:
        head += f", the oldest {oldest:.0f} day{'' if round(oldest) == 1 else 's'}"
    tail = budget_phrase(last.get("week") or {}, _num(last.get("budget_pct")) or DEFAULT_PCT)
    floor = [LABELS.get(q, q) for q in (last.get("floor") or []) if isinstance(q, str)]
    if floor:
        fl = _num(last.get("floor_pct")) or DEFAULT_FLOOR
        tail += (f"; the {' and '.join(floor)} week {'is' if len(floor) == 1 else 'are'} at the "
                 f"{fl:g}% floor, so dreaming waits for the reset")
    return head + "; " + tail


def budget_phrase(week: dict, budget: float) -> str:
    """"this week used 9.6% of the 10% budget", naming each quota when several were used."""
    parts = []
    for q in QUOTAS:
        w = week.get(q)
        if not isinstance(w, dict) or _num(w.get("pct")) is None:
            continue
        mark = " (estimated)" if q == CLAUDE and w.get("estimated") else ""
        parts.append((q, _num(w["pct"]), mark))
    used = [p for p in parts if p[1] > 0]
    if not used:
        return f"this week used none of the {budget:g}% budget"
    if len(used) == 1:
        q, v, mark = used[0]
        return f"this week used {_fmt_pct(v)}%{mark} of the {budget:g}% budget" + (
            f" ({LABELS[q]})" if q != GEMINI else "")
    return ("this week used " + ", ".join(f"{LABELS[q]} {_fmt_pct(v)}%{mark}" for q, v, mark in used)
            + f" of the {budget:g}% budget each")


# ── what to show: the week's share per quota ─────────────────────────────────

def report(now: Optional[float] = None, *, nights: Optional[dict] = None, snaps: Optional[list] = None,
           prefix: Optional[Path] = None, state: Optional[Path] = None,
           night_at: Optional[float] = None) -> dict:
    """Last night's and the rolling week's share per quota, against the budget.

    Read-only. `week[q]` is `{"pct", "night_pct", "estimated"}`; a Claude
    figure is None while the week is not priced. `mode` is the Claude mode.
    `state` is the `dreaming-budget` folder to read (the engine's, by default)
    and `night_at` any moment inside the night to report as last night.
    """
    now = time.time() if now is None else now
    pct = budget_pct(prefix)
    nights = read_ledger_nights() if nights is None else nights
    snaps = read_snapshots() if snaps is None else snaps
    share = claude_share(prefix)
    dpp, pairs = calibrate(snaps, now) if share else (None, 0)
    state = Path(state) if state is not None else state_dir()
    observed = _read_json(state / OBSERVED, {})
    observed = observe_nights(nights, snaps, observed if isinstance(observed, dict) else {})
    cw = claude_week(nights, now, dpp, observed)
    # The note is written in the morning, inside the night it reports.
    at = now if night_at is None else night_at
    last_key = night_of(at)
    spent = _num((nights.get(last_key) or {}).get("spent_usd")) or 0.0
    if last_key in observed:
        night_pct, night_est = float(observed[last_key]["pct"]), False
    elif dpp:
        night_pct, night_est = spent / dpp, True
    else:
        night_pct, night_est = (0.0 if not spent else None), True
    week = {CLAUDE: {"pct": cw["pct"], "night_pct": night_pct, "estimated": cw["estimated"] or night_est}}
    ns = night_start(at)
    ledger = state / AGY_LEDGER
    for q in (GEMINI, THIRD_PARTY):
        week[q] = {"pct": agy_week_pct(q, now, path=ledger),
                   "night_pct": agy_since_pct(q, ns, ns + 86400, path=ledger), "estimated": False}
    return {"budget_pct": pct, "week": week, "mode": "quota" if dpp else "fallback",
            "claude_share": share, "dollars_per_pct": dpp, "pairs": pairs, "night": last_key, "night_spent_usd": round(spent, 4)}


# ── CLI ──────────────────────────────────────────────────────────────────────

def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=("status",))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    now = time.time()
    claude = claude_status(now)
    usage = read_agy_usage()
    gem = {q: agy_week_pct(q, now) for q in (GEMINI, THIRD_PARTY)}
    out = {"budget_pct": claude["budget_pct"], "floor_pct": floor_pct(), "claude": claude, "agy_readable": usage is not None,
           "agy_used_week_pct": gem,
           "agy_remaining": {k: v["remaining"] for k, v in (usage or {}).items() if v["window"] == "weekly"},
           "report": report(now), "backlog": read_backlog()[-1:] }
    if args.json:
        print(json.dumps(out, sort_keys=True))
        return 0
    b = out["budget_pct"]
    fl = floor_pct()
    print(f"budget: {b:g}% of each weekly quota over any rolling 7 days; nothing once a week has {fl:g}% or less left")
    print(f"claude: mode {claude['mode']}; {claude['note']}")
    for q in (GEMINI, THIRD_PARTY):
        rem = out["agy_remaining"].get(q)
        left = max(0.0, b - gem[q])
        if rem is not None:
            left = min(left, max(0.0, rem * 100 - fl))
        print(f"{q}: dreaming used {gem[q]:.3f}% of the week; allowance {left:.3f}% tonight"
              + (f"; the week has {rem * 100:.1f}% remaining" if rem is not None else "; agy usage unreadable"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
