#!/usr/bin/env python3
"""One spend ledger for every Claude-driven nightly call, and one cap a night.

AgentM's scheduled checks (the recall judge, and the canary, card grading and
dreaming check that follow it), the lesson compile, the field brief and the
memory daemon's jobs (task 229) call a model. They share one cap a night at
list price. The cap is the night's share of
the Claude subscription week (task 227): `dreaming.quota_week_pct` percent
(default 10) of the week over any rolling seven days in total, less what the
run used in the six nights before, turned into list dollars with the price of
1% of the week that `dreaming_budget` works out from the status line's
snapshots. Until that price exists the cap is the old fixed figure below, 10
dollars unless `plugins.autonomy.check_spend_cap_usd` says otherwise, and
`mode` says which applies. The judge's own 2 dollars stay inside it.

# How a check spends

Before each model call the check asks the ledger for a hold: the most that call
may cost. The ledger grants it only if what was spent tonight, plus every hold
still open, plus this one, stays within the cap. After the call the check
settles the hold with what the call reported, and the hold becomes spending.

Asking and settling happen under one file lock, so two checks running at the
same time each see the other's hold and can't both take the last dollar. A
call that costs more than its hold goes over by the difference, which is why
the holds are set well above what a call usually costs.

# A cost the ledger can't read stops the night

`claude -p` reports each call's cost at list price as `total_cost_usd`. A call
that answers without a usable cost (no field, not a number, or zero for a call
that used tokens), or a model that reports none at all, has no price here.
Counting it as zero would let the checks spend without limit. So the hold is
counted in full, and the night stops for every check, with the reason kept.
A call that fails and returns nothing counts its hold as well, since it may
have spent before failing, but it doesn't stop the night.

# Where it lives

`spend-ledger.json` in the runner's state folder
(`$AGENTM_RUNNER_HOME/state`, else `~/.agentm/runner/state`), beside a lock
file. A night runs from noon to noon local time, so an evening's checks and the
next morning's are one night. The cap comes from `plugins.autonomy.
check_spend_cap_usd` in `.agentm-config.json`, else 10 dollars: the fallback
cap, used only while the Claude week has no price.

`python3 -m health.spend_ledger` prints tonight's spending, the cap and each
stop; `--json` prints the same as one JSON object. `ask`, `settle` and
`release` are the memory daemon's way in (see "the memory daemon's calls").
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import json
import math
import os
import pathlib
import sys
import tempfile
import time
import uuid
from typing import Callable, Optional

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:  # everywhere else
    msvcrt = None

CONFIG_KEY = "plugins.autonomy.check_spend_cap_usd"
DEFAULT_CAP_USD = 10.0
LEDGER_NAME = "spend-ledger.json"
LOCK_NAME = "spend-ledger.lock"
KEEP_NIGHTS = 14

CAP = "cap"
BUDGET = "budget"  # the night's share of the Claude week is spent (quota mode)
NO_PRICE = "no price"


class Stopped(Exception):
    """The ledger refused a hold. `why` is CAP, BUDGET or NO_PRICE."""

    def __init__(self, why: str, message: str):
        super().__init__(message)
        self.why = why


def _budget_module():
    """`dreaming_budget`, which sits in the memory skill; None where it is not shipped."""
    try:
        import dreaming_budget
        return dreaming_budget
    except ImportError:
        pass
    skill = pathlib.Path(__file__).resolve().parents[2] / "harness" / "skills" / "memory" / "scripts"
    if skill.is_dir():
        if str(skill) not in sys.path:
            sys.path.insert(0, str(skill))
        try:
            import dreaming_budget
            return dreaming_budget
        except ImportError:
            pass
    return None


# ── where, and how much ──────────────────────────────────────────────────────

def default_state_dir() -> pathlib.Path:
    """The runner's state folder, by the rule `runner.state` follows."""
    env = os.environ.get("AGENTM_RUNNER_HOME")
    home = (pathlib.Path(env).expanduser() if env
            else pathlib.Path.home() / ".agentm" / "runner")
    return home / "state"


def _install_prefix() -> pathlib.Path:
    return pathlib.Path(os.environ.get("AGENTM_INSTALL_PREFIX")
                        or (pathlib.Path.home() / ".claude"))


def configured_cap(install_prefix: Optional[pathlib.Path] = None) -> float:
    """The cap from config, else the agreed 10 dollars.

    A value that isn't a finite number of zero or more is ignored rather than
    trusted: a typo must not lift the cap. Zero is allowed and stops every check.
    """
    p = (install_prefix or _install_prefix()) / ".agentm-config.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DEFAULT_CAP_USD
    v = data.get(CONFIG_KEY) if isinstance(data, dict) else None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return DEFAULT_CAP_USD
    v = float(v)
    return v if math.isfinite(v) and v >= 0 else DEFAULT_CAP_USD


def night_of(now: float) -> str:
    """The night a moment belongs to: noon to noon, local time."""
    return (datetime.datetime.fromtimestamp(now)
            - datetime.timedelta(hours=12)).date().isoformat()


def _number(v) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        v = float(v)
    except OverflowError:
        return None
    return v if math.isfinite(v) and v >= 0 else None


def cost_of(envelope) -> Optional[float]:
    """What a `claude -p` envelope says the call cost, or None if it can't say.

    Zero is a price only for a call whose usage shows it used no tokens; a zero
    with no usage to back it is no price.
    """
    if not isinstance(envelope, dict):
        return None
    usd = _number(envelope.get("total_cost_usd"))
    if usd is None:
        return None
    if usd == 0:
        usage = envelope.get("usage")
        if not isinstance(usage, dict) or not usage:
            return None
        counts = [v for v in usage.values() if not isinstance(v, dict)]
        if any(_number(v) is None or _number(v) > 0 for v in counts):
            return None
    return usd


# ── the file and its lock ────────────────────────────────────────────────────

@contextlib.contextmanager
def _locked(path: pathlib.Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a+b")
    try:
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        elif msvcrt is not None:
            fh.seek(0)
            for attempt in range(6):  # LK_LOCK itself retries for ten seconds
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    if attempt == 5:
                        raise
        yield
    finally:
        try:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            elif msvcrt is not None:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        fh.close()


def _read(path: pathlib.Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"nights": {}}
    except (OSError, ValueError) as exc:
        # A ledger that can't be read can't show room under the cap.
        raise Stopped(NO_PRICE, f"the spend ledger can't be read: {exc}") from None
    if not isinstance(data, dict) or not isinstance(data.get("nights"), dict):
        raise Stopped(NO_PRICE, "the spend ledger is not in its expected shape")
    return data


def _write(path: pathlib.Path, data: dict) -> None:
    nights = data["nights"]
    for old in sorted(nights)[:-KEEP_NIGHTS]:
        del nights[old]
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".spend-ledger.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _night(data: dict, key: str, cap: float) -> dict:
    n = data["nights"].setdefault(key, {})
    n.setdefault("spent_usd", 0.0)
    n.setdefault("holds", {})
    n.setdefault("calls", 0)
    n.setdefault("by_check", {})
    n.setdefault("stops", {})
    n.setdefault("unpriced", None)
    n.setdefault("first_at", None)
    n.setdefault("last_at", None)
    n["cap_usd"] = cap
    return n


def _held(n: dict) -> float:
    return sum(float(h["usd"]) for h in n["holds"].values())


def _stop(n: dict, check: str, why: str, at: str) -> None:
    s = n["stops"].setdefault(f"{check}: {why}", {"check": check, "why": why,
                                                   "first": at, "times": 0})
    s["times"] += 1
    s["last"] = at


# ── the ledger ───────────────────────────────────────────────────────────────

class Ledger:
    def __init__(self, state_dir: Optional[pathlib.Path] = None, *,
                 cap: Optional[float] = None, clock: Callable[[], float] = time.time):
        self.dir = pathlib.Path(state_dir) if state_dir else default_state_dir()
        self.clock = clock
        # `mode` is "fixed" for a cap given or configured, "quota" for the night's
        # share of the Claude week, "fallback" for the fixed cap standing in until
        # the week has a price. `note` says why, for a report.
        self.mode, self.note, self.allowance = "fixed", "", None
        if cap is None:
            cap = self._allowance_cap()
        self.cap = float(cap)

    def _allowance_cap(self) -> float:
        bm = _budget_module()
        if bm is None:
            return configured_cap()
        try:
            st = bm.claude_status(self.clock(), nights=bm.read_ledger_nights(self.dir), write=True)
        except Exception as exc:  # a budget that will not compute must not stop the checks
            self.mode, self.note = "fallback", f"the quota budget could not be worked out ({type(exc).__name__})"
            return configured_cap()
        self.allowance = st
        self.note = st.get("note", "")
        if st.get("floor_hit"):
            # The Claude week is at its floor: nothing tonight, in either mode.
            self.mode = "quota"
            return 0.0
        if st.get("mode") == "quota":
            self.mode = "quota"
            return float(st["allowance_usd"])
        self.mode = "fallback"
        return configured_cap()

    @property
    def path(self) -> pathlib.Path:
        return self.dir / LEDGER_NAME

    def _at(self, now: float) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))

    def ask(self, check: str, usd: float, *, model: str = "") -> dict:
        """A hold of `usd` for one call, or Stopped. Records the stop if refused."""
        usd = _number(usd)
        if usd is None:
            raise ValueError("a hold must be a finite number of dollars, zero or more")
        now = self.clock()
        with _locked(self.dir / LOCK_NAME):
            data = _read(self.path)
            n = _night(data, night_of(now), self.cap)
            at = self._at(now)
            if n["unpriced"]:
                why, msg = NO_PRICE, (
                    f"stopped: no price for a call tonight "
                    f"({n['unpriced'].get('check')}, {n['unpriced'].get('model') or 'model unknown'})")
            elif n["spent_usd"] + _held(n) + usd > self.cap + 1e-9:
                why = BUDGET if self.mode == "quota" else CAP
                msg = (f"stopped at the night's share of the Claude week: ${n['spent_usd']:.2f} spent and "
                       f"${_held(n):.2f} held of ${self.cap:.2f}" if why == BUDGET else
                       f"stopped at cap: ${n['spent_usd']:.2f} spent and "
                       f"${_held(n):.2f} held of ${self.cap:.2f} tonight")
            else:
                n["first_at"] = n["first_at"] or now
                hold = {"id": uuid.uuid4().hex, "check": check, "usd": usd,
                        "model": model, "at": at, "night": night_of(now)}
                n["holds"][hold["id"]] = {k: hold[k] for k in ("check", "usd", "model", "at")}
                _write(self.path, data)
                return hold
            _stop(n, check, why, at)
            _write(self.path, data)
            raise Stopped(why, msg)

    def settle(self, hold: dict, envelope, *, answered: bool = True) -> float:
        """Turn a hold into spending; returns the dollars counted.

        `answered=False` is a call that failed and returned nothing: its hold
        counts in full. An answered call with no readable cost counts its hold
        too, and stops the night for every check.
        """
        now = self.clock()
        with _locked(self.dir / LOCK_NAME):
            data = _read(self.path)
            n = _night(data, hold["night"], data["nights"].get(
                hold["night"], {}).get("cap_usd", self.cap))
            n["holds"].pop(hold["id"], None)
            n["first_at"] = n["first_at"] or now
            n["last_at"] = now
            usd = cost_of(envelope) if answered else None
            if usd is None:
                usd = float(hold["usd"])
                if answered:
                    n["unpriced"] = {"check": hold["check"], "model": hold.get("model", ""),
                                     "at": self._at(now)}
                    _stop(n, hold["check"], NO_PRICE, self._at(now))
            n["spent_usd"] = round(n["spent_usd"] + usd, 6)
            n["calls"] += 1
            n["by_check"][hold["check"]] = round(
                n["by_check"].get(hold["check"], 0.0) + usd, 6)
            _write(self.path, data)
            return usd

    def record(self, check: str, usd: float) -> float:
        """Count spending that was bounded some other way, without asking.

        The lesson compile's own dollar limits cap it while the Claude week has
        no price; this books what it spent so the week's tally is whole when
        the price arrives. It never refuses and never reads the cap.
        """
        usd = _number(usd) or 0.0
        now = self.clock()
        with _locked(self.dir / LOCK_NAME):
            data = _read(self.path)
            n = _night(data, night_of(now), self.cap)
            n["first_at"] = n["first_at"] or now
            n["last_at"] = now
            n["spent_usd"] = round(n["spent_usd"] + usd, 6)
            n["calls"] += 1
            n["by_check"][check] = round(n["by_check"].get(check, 0.0) + usd, 6)
            _write(self.path, data)
        return usd

    def release(self, hold: dict) -> None:
        """Give back a hold whose call was never made."""
        with _locked(self.dir / LOCK_NAME):
            data = _read(self.path)
            n = data["nights"].get(hold["night"])
            if n and n.get("holds", {}).pop(hold["id"], None) is not None:
                _write(self.path, data)

    def left(self) -> float:
        """Dollars of tonight's cap neither spent nor held; read without writing."""
        now = self.clock()
        with _locked(self.dir / LOCK_NAME):
            data = _read(self.path)
        n = data["nights"].get(night_of(now)) or {}
        return max(0.0, self.cap - float(n.get("spent_usd", 0.0)) - (_held(n) if n.get("holds") else 0.0))

    def tonight(self) -> dict:
        """Tonight's record, for a report or the page; read without writing."""
        now = self.clock()
        with _locked(self.dir / LOCK_NAME):
            data = _read(self.path)
        n = data["nights"].get(night_of(now)) or {}
        return {
            "night": night_of(now),
            "cap_usd": self.cap,
            "mode": self.mode,
            "note": self.note,
            "spent_usd": round(float(n.get("spent_usd", 0.0)), 4),
            "held_usd": round(_held(n) if n.get("holds") else 0.0, 4),
            "calls": int(n.get("calls", 0)),
            "by_check": n.get("by_check", {}),
            "stops": sorted((n.get("stops") or {}).values(), key=lambda s: s["first"]),
            "unpriced": n.get("unpriced"),
        }


def guarded(caller: Callable, ledger: Ledger, check: str, *, hold_usd: float) -> Callable:
    """Wrap a `caller(prompt, **kw) -> envelope` so each call asks the ledger first.

    Raises Stopped instead of calling when the ledger refuses. `call.counted`
    is what the ledger has counted for this caller's calls, holds of failed and
    unpriced calls included: the figure to report as the check's cost.
    """
    def call(prompt, **kw):
        hold = ledger.ask(check, hold_usd, model=str(kw.get("model") or ""))
        try:
            envelope = caller(prompt, **kw)
        except BaseException:
            # Count the hold if the ledger can take it, but never let a ledger
            # error hide why the call itself failed.
            try:
                call.counted += ledger.settle(hold, None, answered=False)
            except Exception:  # noqa: BLE001
                pass
            raise
        call.counted += ledger.settle(hold, envelope, answered=bool(envelope))
        return envelope
    call.counted = 0.0
    return call


# ── the memory daemon's calls ────────────────────────────────────────────────
#
# The Go daemon's jobs (enrichment and its judge, crystallize, judge-ideas,
# restated, the tiers audit) call `claude -p` too, and since task 229 they spend
# from this ledger like everything else at night. They reach it through the
# `ask`, `settle` and `release` commands below, one process per step, so this
# module stays the only code that reads or writes the ledger and works out the
# cap. The policy is the compile's: in quota mode a call holds its most and
# settles what it cost; in fallback the daemon's own token lines bound it and
# the ledger books what it spent.

DAEMON_HOLD_USD = 0.75   # the compile's per-call hold
DAEMON_MIN_USD = 0.05    # less than this left tonight, and no daemon call starts


def daemon_ask(ledger: Ledger, check: str, *, model: str = "", usd: float = DAEMON_HOLD_USD) -> dict:
    """May one daemon call run? `{"go": True, "hold": ...}` or `{"go": False, ...}`.

    `hold` is None outside quota mode: the call runs under the daemon's own
    limits and `daemon_settle` books it with `record()`. A refusal is recorded
    in the night's stops and says whether the floor caused it.
    """
    floor = bool((ledger.allowance or {}).get("floor_hit"))
    if ledger.mode != "quota":
        return {"go": True, "mode": ledger.mode, "hold": None, "note": ledger.note}
    try:
        left = ledger.left()
        want = min(float(usd), left)
        # Too little left for a call: ask for the minimum anyway, so the
        # refusal lands in the night's stops like every other.
        hold = ledger.ask(check, want if want >= DAEMON_MIN_USD else DAEMON_MIN_USD, model=model)
    except Stopped as exc:
        message = ledger.note if floor and ledger.note else str(exc)
        return {"go": False, "mode": ledger.mode, "why": exc.why, "floor": floor, "message": message}
    return {"go": True, "mode": ledger.mode, "hold": hold, "left_usd": round(left, 4)}


def daemon_settle(ledger: Ledger, check: str, hold: Optional[dict], envelope, *, failed: bool = False) -> float:
    """Book one daemon call: settle its hold, or with none record what it cost."""
    if hold:
        return ledger.settle(hold, envelope, answered=not failed and bool(envelope))
    return ledger.record(check, (cost_of(envelope) if not failed else None) or 0.0)


def _daemon_main(argv) -> int:
    ap = argparse.ArgumentParser(prog="spend_ledger.py",
                                 description="The memory daemon's side of the ledger: one JSON answer on stdout.")
    sub = ap.add_subparsers(dest="command", required=True)
    a = sub.add_parser("ask", help="may one call run, and its hold")
    a.add_argument("--check", required=True)
    a.add_argument("--model", default="")
    a.add_argument("--usd", type=float, default=DAEMON_HOLD_USD)
    s = sub.add_parser("settle", help="book one call; its envelope JSON on stdin")
    s.add_argument("--check", required=True)
    s.add_argument("--hold", default="")
    s.add_argument("--failed", action="store_true")
    r = sub.add_parser("release", help="give back a hold whose call never ran")
    r.add_argument("--hold", required=True)
    args = ap.parse_args(argv)
    try:
        if args.command == "ask":
            out = daemon_ask(Ledger(), args.check, model=args.model, usd=args.usd)
        elif args.command == "settle":
            hold = json.loads(args.hold) if args.hold else None
            text = sys.stdin.read().strip()
            envelope = json.loads(text) if text else None
            # A hold settles against its own night's cap, so it needs no
            # allowance worked out; a record writes tonight's cap and does.
            led = Ledger(cap=0.0) if hold else Ledger()
            out = {"counted_usd": daemon_settle(led, args.check, hold, envelope, failed=args.failed)}
        else:
            Ledger(cap=0.0).release(json.loads(args.hold))
            out = {"released": True}
    except (Stopped, ValueError, OSError, KeyError, TypeError) as exc:
        print(f"spend ledger: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(out, sort_keys=True))
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] in ("ask", "settle", "release"):
        return _daemon_main(argv)
    ap = argparse.ArgumentParser(description="Tonight's spending by AgentM's checks.")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        t = Ledger().tonight()
    except Stopped as exc:
        print(f"spend ledger: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(t, sort_keys=True))
        return 0
    print(f"spend ledger, night of {t['night']}: ${t['spent_usd']:.2f} spent, "
          f"${t['held_usd']:.2f} held, cap ${t['cap_usd']:.2f} ({t['mode']}), {t['calls']} calls")
    if t["note"]:
        print(f"  {t['note']}")
    for check, usd in sorted(t["by_check"].items()):
        print(f"  {check}: ${usd:.2f}")
    for s in t["stops"]:
        print(f"  stopped: {s['check']} ({s['why']}), {s['times']} time(s) from {s['first']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
