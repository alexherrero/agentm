#!/usr/bin/env python3
"""The proof page: one row per link, each PROVEN, FAILED or STALE, with its date.

The question the page answers each morning: **did AgentM and crickets work, and
how do we know?** It makes no model call. Each row reads evidence something else
already kept:

  * **jobs run**: the runner's markers and its record of missed runs.
  * **capture**: the daemon's daily self-probe, and the canary as far as its card.
  * **card shape**: the frontmatter check over every note, run here.
  * **card quality**: last night's grades (`card_grades.py`).
  * **dreaming**: last night's questions, before and after (`dreaming_check.py`).
  * **search**: the nightly retrieval gate, the index's age, and the canary from
    its index stage on.
  * **recall in sessions**: the last seven nights' counts (`recall_row.py`).
  * **crickets**: the last full day (`crickets_row.py`).

# Every row can go stale

A row carries `at`, when its evidence is from, and `until`, when that evidence
stops counting. Past `until` a row reads STALE, whatever it read before: a green
that nobody has renewed is not a green, and neither is a red. The same rule runs
in three places, so no copy of the page can go on saying something old: here
when the page is built, in the page's own script while it is open, and on the
live page, which is sent `until` as a number.

A row whose evidence is several things reads the worst of them, and FAILED is
worse than STALE, STALE than UNCHECKED, UNCHECKED than PROVEN.

# What leaves this machine

Numbers only, through `metrics_push.py` and its fixed list: each row's state,
`at` and `until`, a few counts, the drills' results, and for a missed run the
time it was due, under a name that holds the job's own. Only jobs AgentM ships
are on that list; any other is counted. The reasons, which name cards and jobs,
stay on this machine, in the page itself.

    proof_page.py run             # build the page and send its numbers (the job)
    proof_page.py run --no-send   # build it only
    proof_page.py show [--json]   # print the rows now; writes nothing
    proof_page.py open            # open the page last built

Four files make the page: this one works out the rows, `proof_history.py` the
charts' numbers, `proof_look.py` draws `proof-page/index.html` in the runner's
state folder, and `proof_view.py` writes `proof-page/view.json` beside it, the
same page as numbers alone for another program to draw. `proof-page/latest.json`
is everything the page was built from, and stays on this machine.
"""
from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import re
import subprocess
import sys
import time
from typing import Callable, Optional

_HERE = pathlib.Path(__file__).resolve().parent
_SCRIPTS = _HERE.parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import canary  # noqa: E402  (also puts the memory skill's scripts on the path)
import card_grades  # noqa: E402
import dreaming_check  # noqa: E402
import night_records as nr  # noqa: E402
import proof_history  # noqa: E402
import proof_look  # noqa: E402
import proof_view  # noqa: E402
import spend_ledger  # noqa: E402

import claude_login  # noqa: E402
import crickets_row  # noqa: E402
import metrics_push  # noqa: E402
import recall_row  # noqa: E402
from runner import manifest, watchdog  # noqa: E402

PROVEN, UNCHECKED, STALE, FAILED = nr.PROVEN, nr.UNCHECKED, nr.STALE, nr.FAILED
# The states as numbers, best to worst: how they are sent and how they are ranked.
CODES = {PROVEN: 0, UNCHECKED: 1, STALE: 2, FAILED: 3}

PAGE = "proof-page"
SHAPE = "card-shape"
DRILLS = "proof-drills"

HOUR, DAY = 3600.0, 86400.0
# The machine is a laptop: something it does whenever it is awake may be a night
# and a slow morning old, and something daily may be half a day late.
AWAKE_LIMIT = 26 * HOUR
DAILY_LIMIT = 36 * HOUR
PROBE_LIMIT = 48 * HOUR      # the daemon's own limit for its self-probe
DRILLS_LIMIT = 9 * DAY       # weekly, and a weekend late
MISSED_DAYS = 7
# A missed run stays on the row this long after it was noticed, even if the job
# has run since, so a morning's reader sees last night's.
MISSED_SHOWN = 24 * HOUR
SHAPE_TIMEOUT_S = 300

# Jobs that exit non-zero to report what they found. Each has a row of its own,
# so a finding there is not also a broken job here.
FINDERS = frozenset({"canary", "card-grades", "dreaming-check", "retrieval-gate-nightly"})

# The canary's stages, by the link each one proves.
CAPTURE_STAGES = ("session", "trace", "card", "removal")
SEARCH_STAGES = ("index", "embed", "ask", "hidden")

GAP_WHY = {"no-cycle": "nothing ran then: the machine was off or asleep, or the runner stopped",
           "skipped": "the runner was up and did not run it", "cut-off": "it started and never finished"}


# ── one piece of evidence ────────────────────────────────────────────────────

def piece(state: str, why: str, at=None, until: Optional[float] = None) -> dict:
    return {"state": state, "why": why, "at": _epoch(at), "until": until}


def _epoch(v) -> Optional[float]:
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and metrics_push.MIN_TS <= v <= metrics_push.MAX_TS
    return float(v) if ok else None


def _whole(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def aged(p: dict, now: float) -> dict:
    """The rule every row passes through: past `until`, evidence is out of date.
    So is evidence dated in the future, left by a clock that was wrong: it would
    outlast its limit by as much as the clock was out."""
    if p["state"] == STALE:
        return p
    if p["at"] is not None and p["at"] > now + HOUR:
        return piece(STALE, f"the evidence is dated {nr.local_time(p['at'])}, which is still to come. "
                            f"It read {p['state']}: {p['why']}")
    if p["until"] is None or now < p["until"]:
        return p
    return {**p, "state": STALE,
            "why": f"the evidence is out of date since {nr.local_time(p['until'])}. It read {p['state']}: {p['why']}"}


def with_facts(p: dict, **facts) -> dict:
    """A row with the numbers its card draws. They are counts, dates and names
    from fixed lists, never words, because `view.json` carries them too."""
    return {**p, "facts": facts}


def worst(pieces: list, now: float) -> dict:
    """One row from several pieces: the worst state, the oldest evidence that
    says so, and the soonest any of that evidence stops counting."""
    pieces = [aged(p, now) for p in pieces]
    state = max((p["state"] for p in pieces), key=CODES.get)
    said = [p for p in pieces if p["state"] == state]
    ats = [p["at"] for p in said if p["at"] is not None]
    untils = [p["until"] for p in said if p["until"] is not None]
    return piece(state, "; ".join(p["why"] for p in said), min(ats, default=None), min(untils, default=None))


def when(at) -> str:
    """A row's date as it is shown. Evidence that is a whole day has no time."""
    return "—" if at is None else nr.local_time(at).replace(" 00:00", "")


def _midnight(day: str) -> float:
    d = datetime.date.fromisoformat(day)
    return datetime.datetime(d.year, d.month, d.day).timestamp()


def night_until(night: str) -> float:
    """When a night's record stops being the current one: when the next night's
    window closes (`night_records.due_night`)."""
    following = datetime.date.fromisoformat(night) + datetime.timedelta(days=1)
    return nr.morning(following.isoformat(), nr.WINDOW_CLOSES_HOUR)


# ── the evidence two rows share ──────────────────────────────────────────────

class Evidence:
    """What the rows read, at one moment. Every source can be named, so a test
    can point it at a scratch folder; left out, each is this machine's own."""

    def __init__(self, *, now: Optional[float] = None, state: Optional[pathlib.Path] = None,
                 memory_root: Optional[pathlib.Path] = None,
                 ask: Optional[Callable[[], dict]] = None):
        self.now = time.time() if now is None else now
        self.state = pathlib.Path(state) if state else spend_ledger.default_state_dir()
        self._memory_root, self._ask = memory_root, ask or metrics_push._agentmd_status
        self._health: Optional[dict] = None
        self._crickets: Optional[dict] = None

    @property
    def memory_root(self) -> Optional[pathlib.Path]:
        if self._memory_root is None:
            self._memory_root = canary.memory_root()
        return self._memory_root

    @property
    def health(self) -> dict:
        """The daemon's account of itself, asked for once; `{}` when it does not
        answer."""
        if self._health is None:
            try:
                h = self._ask().get("health")
            except Exception:  # not running, not installed, or not answering in time
                h = None
            self._health = h if isinstance(h, dict) else {}
        return self._health

    @property
    def crickets(self) -> dict:
        """The crickets row's own answer, read once: it reads a day of transcripts."""
        if self._crickets is None:
            self._crickets = crickets_row.row(now=self.now, state=self.state)
        return self._crickets

    def part(self, name: str) -> dict:
        v = self.health.get(name)
        return v if isinstance(v, dict) else {}

    def no_daemon(self) -> dict:
        return piece(FAILED, "the memory daemon does not answer", self.now, self.now + AWAKE_LIMIT)

    def canary_piece(self, stages: tuple) -> dict:
        """What last night's canary proves about some of its stages. `stages` says
        how far it got, and is left out when there is no such record."""
        night = nr.current(canary.CHECK, self.now, self.state)
        known = nr.nights(canary.CHECK, self.state)
        if night not in known:
            last = nr.read(nr.path(canary.CHECK, known[-1], self.state)) if known else None
            return piece(STALE, f"no canary ran on the night of {night}; "
                         + (f"the newest is {known[-1]}" if known else "none has"), _started(last))
        rec = nr.read(nr.path(canary.CHECK, night, self.state))
        at, until = _started(rec) or nr.morning(night, nr.WINDOW_OPENS_HOUR), night_until(night)
        try:
            if rec["night"] != night:
                raise KeyError("night")
            ran = {s["stage"]: s for s in rec["stages"]}
            failed = [s for s in stages if s in ran and ran[s]["ok"] is not True]
            missing = [s for s in stages if s not in ran]
            detail = str(ran[failed[0]].get("detail") or "") if failed else ""
        except (KeyError, TypeError, AttributeError):
            return piece(FAILED, f"the canary's record for the night of {night} can't be read", at, until)
        got = {"stages": {s: "not_reached" if s in missing else "failed" if s in failed else "passed" for s in stages}}
        if failed:
            return {**piece(FAILED, f"the canary stopped at its {failed[0]} stage: {detail}", at, until), **got}
        if missing:
            return {**piece(STALE, f"the canary stopped before it reached {missing[0]}", at, until), **got}
        slow = " (a real session would have missed it: the first ask ran out of time)" if (
            rec.get("ask_needed_longer") and "ask" in stages) else ""
        return {**piece(PROVEN, f"the canary passed {', '.join(stages)}{slow}", at, until), **got, "slow": bool(slow)}


def _started(rec) -> Optional[float]:
    return metrics_push._epoch(rec.get("started")) if isinstance(rec, dict) else None


# ── the rows ─────────────────────────────────────────────────────────────────

def missed_runs(ev: Evidence) -> Optional[list]:
    """The runs missed in the last seven days, and any older one of a job that
    still hasn't run (`recent` is False), newest first. Each says whether the job
    has `still` not run since, whether it has `run_since` (neither, for a job
    switched off), and whether the row counts it as `open`: still not run, or
    noticed within a day.
    None when the runner's record can't be read."""
    rec = nr.read(ev.state / "missed-runs.json")
    if rec is None or not isinstance(rec.get("gaps"), list) or not isinstance(rec.get("jobs"), dict):
        return None
    out = []
    for g in rec["gaps"]:
        due = _epoch(g.get("due_at")) if isinstance(g, dict) else None
        if due is None or not isinstance(g.get("job"), str):
            return None
        ran = nr.last_started(nr.read(ev.state / f"{g['job']}.json") or {})
        noticed, why = _epoch(g.get("noticed_at")) or due, g.get("why")
        still = g["job"] in rec["jobs"] and (ran is None or ran <= due)
        recent = ev.now - max(due, noticed) < MISSED_DAYS * DAY
        if still or recent:
            out.append({"job": g["job"], "due_at": due, "why": GAP_WHY.get(why if isinstance(why, str) else "", "it did not run"),
                        "still": still, "run_since": ran is not None and ran > due, "recent": recent, "open": still or ev.now - noticed < MISSED_SHOWN})
    return sorted(out, key=lambda g: (-g["due_at"], g["job"]))


def _missed_words(gaps: list) -> str:
    return "; ".join(f"{g['job']} on {nr.local_time(g['due_at'])[:10]} ({g['why']})" for g in gaps)


def broken_jobs(ev: Evidence, watched: dict, last: dict) -> list:
    """Jobs the runner refuses, has stopped, that never ran, or whose last run
    failed. `watched` is the runner's own list of the jobs switched on."""
    refused = last.get("refused")
    out = [f"{r['file']} is refused: {r.get('reason')}" for r in (refused if isinstance(refused, list) else [])
           if isinstance(r, dict) and r.get("file")]
    stopped = {name for name, _ in watchdog.stopped_jobs(state_root=ev.state)}
    loaded = {j.name: j.interval_seconds for j in manifest.load_manifests_lenient(ev.state.parent / "jobs")[0]}
    for job, seen in sorted(watched.items()):
        marker = ev.state / f"{job}.json"
        ran = nr.read(marker)
        since = _epoch(seen.get("since")) if isinstance(seen, dict) else None
        if job in stopped:
            out.append(f"{job} is stopped after failing again and again")
        elif ran is None and marker.exists():
            out.append(f"the record of {job}'s last run can't be read")
        elif nr.last_started(ran or {}) is None:
            # The runner counts missed slots from a job's last run, so one that
            # has never run owes it nothing. Here it owes its first.
            if since is not None and ev.now - since > loaded.get(job, 31 * DAY) + DAY:
                out.append(f"{job} has never run since it was switched on ({nr.local_time(since)[:10]})")
        elif job not in FINDERS and ran.get("failed"):
            out.append(f"{job} failed on its last run")
    return out


def jobs_row(ev: Evidence) -> dict:
    # The evidence is the runner's check for missed runs, which each cycle makes
    # as it begins. Cycles that go on without that check prove nothing.
    rec_at, last_at = ev.state / "missed-runs.json", ev.state / "last-cycle.json"
    if not rec_at.exists() and not last_at.exists():
        return piece(STALE, "the runner has kept no record of a cycle")
    rec, last, gaps = nr.read(rec_at), nr.read(last_at), missed_runs(ev)
    at = _epoch(rec.get("checked_through")) if rec else None
    if gaps is None or at is None:
        return piece(FAILED, "the runner's record of missed runs can't be read", at, ev.now + AWAKE_LIMIT)
    until, watched = at + AWAKE_LIMIT, rec["jobs"]
    if last is None:
        return piece(FAILED, "the runner's record of its last cycle can't be read", at, until) if last_at.exists() else (
            piece(STALE, "the runner has not finished a cycle yet", at))
    if last.get("missed_error"):
        return piece(FAILED, f"the runner {last['missed_error']}", at, until)
    if not watched:
        return piece(STALE, "no job is switched on", at)
    still, broken = [g for g in gaps if g["open"]], broken_jobs(ev, watched, last)
    recent = sum(g["recent"] for g in gaps)
    facts = {"missed": recent, "older": len(gaps) - recent, "open": len(still), "broken": len(broken)}
    if still or broken:
        out = with_facts(piece(FAILED, "; ".join(([f"missed: {_missed_words(still)}"] if still else []) + broken), at, until), **facts)
        # The page lists every missed run under the row, each with its own reason.
        out["finding"] = "; ".join(broken)
        return out
    since = "run since" if all(g["run_since"] for g in gaps) else "run since or switched off"
    return with_facts(piece(PROVEN, "every job due has run" + (
        f". Missed in the last {MISSED_DAYS} days, and {since}: {_missed_words(gaps)}" if gaps else
        f", with none missed in the last {MISSED_DAYS} days"), at, until), **facts)


PASSED = {PROVEN: "passed", FAILED: "failed", STALE: "none"}


def _canary_facts(said: dict, now: float) -> dict:
    """What the canary's piece lets a card draw: nothing once it is out of date."""
    current = aged(said, now)["state"] == said["state"]
    return {"stages": said.get("stages") if current else None, "slow": current and said.get("slow", False)}


def capture_row(ev: Evidence) -> dict:
    canary_said = ev.canary_piece(CAPTURE_STAGES)
    stages = _canary_facts(canary_said, ev.now)["stages"]
    if not ev.health:
        return with_facts(worst([ev.no_daemon(), canary_said], ev.now), stages=stages, daemon_answers=False)
    probe, contract = ev.part("probe"), ev.part("contract")
    at = metrics_push._epoch(probe.get("at"))
    if not probe.get("recorded") or at is None:
        probed = piece(STALE, "the daemon has not tested itself yet")
    elif probe.get("ok") is not True:
        probed = piece(FAILED, "the daemon wrote its own test note and could not find it again", at, at + PROBE_LIMIT)
    else:
        probed = piece(PROVEN, "the daemon wrote its own test note and found it again", at, at + PROBE_LIMIT)
    pieces = [probed, canary_said]
    if contract.get("state") not in ("healthy", "default"):
        pieces.append(piece(FAILED, "the daemon has stopped filing: it can't read its filing rules"
                            if contract.get("state") == "broken" else "the daemon does not say whether it can file",
                            ev.now, ev.now + AWAKE_LIMIT))
    refused = contract.get("refused_captures")
    if refused:
        pieces.append(piece(FAILED, f"{refused} capture(s) refused since the daemon started",
                            ev.now, ev.now + AWAKE_LIMIT))
    return with_facts(worst(pieces, ev.now), stages=stages, daemon_answers=True,
                      self_test=PASSED[aged(probed, ev.now)["state"]],
                      refused=refused if _whole(refused) else None)


def check_shape(ev: Evidence, *, run: Callable = subprocess.run) -> dict:
    """Run the frontmatter check over every note and keep what it said."""
    argv = [sys.executable, str(_SCRIPTS / "check-vault-frontmatter.py")]
    try:
        p = run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=SHAPE_TIMEOUT_S)
        said = [ln.strip() for ln in ((p.stdout or "") + (p.stderr or "")).splitlines() if ln.strip()]
        code, first = p.returncode, said[0] if said else ""
    except (OSError, subprocess.SubprocessError) as e:
        code, first = None, f"it could not be run ({type(e).__name__})"
    # Exit 0 also means "no vault, skipped": only a count of clean notes is a pass.
    count = re.search(r"(\d+) notes clean ", first)
    clean = code == 0 and count is not None
    rec = {"at": ev.now, "ran": clean or code == 1, "clean": clean, "empty": clean and int(count.group(1)) == 0,
           "said": first.split(": ", 1)[-1].split(" (/")[0].split(" in /")[0][:300]}
    nr.write(ev.state / SHAPE / "latest.json", rec)
    return rec


def shape_row(ev: Evidence) -> dict:
    p = ev.state / SHAPE / "latest.json"
    rec = nr.read(p)
    if rec is None:
        return piece(FAILED, "the check's record can't be read", ev.now, ev.now + AWAKE_LIMIT) if p.exists() else (
            piece(STALE, "the notes have not been checked yet"))
    at, said = _epoch(rec.get("at")), str(rec.get("said") or "")
    if at is None or at > ev.now + HOUR or not isinstance(rec.get("clean"), bool):
        return piece(FAILED, "the check's record can't be read", ev.now, ev.now + AWAKE_LIMIT)
    if not rec["clean"]:
        found = re.search(r"(\d+) violation\(s\) across (\d+) notes", said)
        return with_facts(piece(FAILED, f"the frontmatter check says: {said}", at, at + DAILY_LIMIT),
                          **({"violations": int(found.group(1)), "notes": int(found.group(2))} if found else {}))
    if rec.get("empty"):
        return piece(STALE, "the check found no notes to read", at)
    found = re.search(r"(\d+) notes clean", said)
    return with_facts(piece(PROVEN, f"every note's properties can be read: {said}", at, at + DAILY_LIMIT),
                      **({"notes": int(found.group(1)), "violations": 0} if found else {}))


def _night_piece(check: str, r: dict, why: str, ev: Evidence, at_of: Callable) -> dict:
    """A nightly check's own row as a piece. A row with no record for its night
    is dated by the newest record there is."""
    known = nr.nights(check, ev.state)
    night = r["night"] if r["night"] in known else (known[-1] if known else None)
    rec = nr.read(nr.path(check, night, ev.state)) if night else None
    at = _epoch(at_of(rec)) if rec else None
    if at is None and night:
        at = nr.morning(night, nr.WINDOW_OPENS_HOUR)
    return piece(r["state"], why, at, None if r["state"] == STALE else night_until(r["night"]))


def quality_row(ev: Evidence) -> dict:
    r = card_grades.row(now=ev.now, state_dir=ev.state)
    s, why = r["score"], r["why"]
    lapsed = ""
    if s and not (s["new"] or s["older"]):
        s = None  # a night that graded nothing has no score
    if s:
        why = (f"{s['new_good']} of {s['new']} new cards good, {s['older_ok']} of {s['older']} older cards still true "
               f"(sample {s['new']} and {s['older']}, graded {r['evidence']}). {why[:1].upper()}{why[1:]}")
    rec = nr.read(nr.path(card_grades.CHECK, r["night"], ev.state)) or {}
    if _login_lapsed(rec):
        # The ledger's own words for this are "no price for a call", which sends
        # nobody to the login.
        lapsed = f"{claude_login.ADVICE}. "
    out = _night_piece(card_grades.CHECK, r, lapsed + why, ev, lambda rec: rec.get("at"))
    out["score"] = s = s if r["state"] != STALE else None
    if s:
        out["finding"] = lapsed + r["why"]
        out = with_facts(out, new_good=s["new_good"], new=s["new"], older_true=s["older_ok"], older=s["older"],
                         older_compared=s["older_compared"])
    return out


def _login_lapsed(rec: dict) -> bool:
    lines = [ln for k in ("new", "older") for ln in (rec.get(k) if isinstance(rec.get(k), list) else [])]
    return bool(claude_login.lapsed(ln.get("why_not") for ln in lines if isinstance(ln, dict)))


def dreaming_row(ev: Evidence) -> dict:
    def asked(rec):
        side = rec.get("after") or rec.get("before")
        return side.get("at") if isinstance(side, dict) else None
    r = dreaming_check.row(now=ev.now, state_dir=ev.state)
    out = _night_piece(dreaming_check.CHECK, r, r["why"], ev, asked)
    out["lost"] = r["lost"]
    rec = nr.read(nr.path(dreaming_check.CHECK, r["night"], ev.state)) or {}
    if r["lost"] is not None:  # the check finished, so its two askings can be compared
        had, changed = len(rec["before"]["answered"]), rec.get("changed")
        out = with_facts(out, had=had, kept=had - r["lost"], changed=changed if _whole(changed) else None)
    return out


def search_row(ev: Evidence) -> dict:
    gate, canary_said = _gate_piece(ev), ev.canary_piece(SEARCH_STAGES)
    pieces = [gate, canary_said]
    facts = {**_canary_facts(canary_said, ev.now), "gate": PASSED[aged(gate, ev.now)["state"]]}
    if not ev.health:
        return with_facts(worst([ev.no_daemon()] + pieces, ev.now), **facts, daemon_answers=False)
    index = ev.part("index")
    at = metrics_push._epoch(index.get("last_at"))
    until = ev.now + AWAKE_LIMIT
    if index.get("fresh") is not True:
        pieces.append(piece(FAILED, "the index is stale: " + (
            f"it last caught up with the notes at {nr.local_time(at)}" if at else "it has never caught up with the notes"),
            at or ev.now, until))
    else:
        pieces.append(piece(PROVEN, "the index is up to date", at or ev.now, until))
    return with_facts(worst(pieces, ev.now), **facts, daemon_answers=True, index_fresh=index.get("fresh") is True)


def _gate_piece(ev: Evidence) -> dict:
    if ev.memory_root is None:
        return piece(STALE, "no memory root is configured, so the retrieval gate's result can't be found")
    rec = nr.read(pathlib.Path(ev.memory_root) / "diagnostics" / "health" / "latest_retrieval_gate.json")
    at = metrics_push._epoch(rec.get("at")) if rec else None
    if at is None:
        return piece(STALE, "the retrieval gate has kept no result")
    until, verdict = at + DAILY_LIMIT, rec.get("verdict")
    if verdict == "FAIL":
        return piece(FAILED, "the retrieval gate found that search got worse", at, until)
    if verdict != "PASS" or rec.get("measured") is not True:
        return piece(STALE, "the retrieval gate last ran without measuring anything", at)
    return piece(PROVEN, "the retrieval gate found no loss", at, until)


def recall_piece(ev: Evidence) -> dict:
    r = recall_row.row(now=ev.now)
    at = _midnight(r["evidence"]) if r["evidence"] else None
    why, t = r["why"], r["totals"]
    if t is not None and r["nights"]:
        why = (f"{r['window']['from']} to {r['window']['to']}, {r['nights']} nights: {t['missed']} missed, "
               f"{t['given_unused']} given but unused, {t['unknown']} unknown. {why[:1].upper()}{why[1:]}")
    if r["state"] == FAILED or at is None:
        until = ev.now + AWAKE_LIMIT
    else:
        until = _midnight(r["evidence"]) + recall_row.WINDOW_NIGHTS * DAY
    out = piece(r["state"], why, at, None if r["state"] == STALE else until)
    if t is None or not r["nights"]:
        return out
    return with_facts(out, nights=r["nights"], missed=t["missed"], given_unused=t["given_unused"], unknown=t["unknown"],
                      accepted=r["accepted"] is not None)


def crickets_piece(ev: Evidence) -> dict:
    r = ev.crickets
    until = _midnight(r["day"]) + DAY + DAILY_LIMIT
    if r["state"] == PROVEN:
        until = min(until, r["doctor"]["at"] + crickets_row.DOCTOR_MAX_AGE)
    why = r["why"]
    if r["used"] and r["hooks"] is not None:
        why = f"{crickets_row._plural(r['hooks']['runs'], 'hook run')}, {r['hooks']['failed']} failed, {r['hooks']['refused']} refused. " + why
    out = piece(r["state"], why, _midnight(r["evidence"]) if r["evidence"] else None,
                None if r["state"] == STALE else until)
    if r["used"] and r["hooks"] is not None:
        out["finding"] = r["why"]
        if r["state"] == FAILED and r["hooks"]["failed"]:
            # Which hooks failed is a list, and what the doctor found is a reason.
            hooks, doctor, found = r["why"].partition("the machinery doctor found")
            out["detail"], out["finding"] = hooks.rstrip("; "), doctor + found
        out = with_facts(out, date=r["day"], **{k: r["hooks"][k] for k in ("runs", "failed", "refused", "by_event", "by_exit")},
                         doctor={k.lower(): n for k, n in r["doctor"]["counts"].items()} if r["doctor_current"] else None)
    return out


# key (as sent), the link's name, what works out its row
ROWS = (
    ("jobs", "Jobs run", jobs_row),
    ("capture", "Capture", capture_row),
    ("card_shape", "Card shape", shape_row),
    ("card_quality", "Card quality", quality_row),
    ("dreaming", "Dreaming", dreaming_row),
    ("search", "Search", search_row),
    ("recall", "Recall in sessions", recall_piece),
    ("crickets", "crickets", crickets_piece),
)


def row(key: str, ev: Evidence) -> dict:
    """One finished row. A row that can't be worked out has failed: a crash here
    must not leave yesterday's answer standing."""
    name, build = next((n, b) for k, n, b in ROWS if k == key)
    try:
        said = build(ev)
        r = aged(said, ev.now)
        if r["state"] != said["state"]:  # its numbers went out of date with it
            r = {k: v for k, v in r.items() if k not in ("facts", "finding", "detail")}
    except Exception as e:  # noqa: BLE001 — whatever it was, the link is not proven
        r = piece(FAILED, f"the row could not be worked out ({type(e).__name__})", None, ev.now + AWAKE_LIMIT)
    return {"key": key, "name": name, **r}


# ── the rest of the page ─────────────────────────────────────────────────────

def drills(ev: Evidence) -> list:
    """The weekly drills' results, each a row. A drill whose fault went unseen is
    FAILED; results past their limit are STALE. `ran` is False when there is no
    run on record, so nothing to be out of date."""
    import proof_drills
    p = ev.state / DRILLS / "latest.json"
    rec = nr.read(p) or {}
    at, kept = _epoch(rec.get("at")), rec.get("drills")
    if p.exists() and (at is None or not isinstance(kept, list)):
        bad = piece(FAILED, "the drills' record can't be read", None, ev.now + AWAKE_LIMIT)
        return [{"key": d.key, "name": d.title, "row": d.row, "ran": True, **bad} for d in proof_drills.DRILLS]
    ran = {d["key"]: d for d in kept or [] if isinstance(d, dict) and isinstance(d.get("key"), str)}
    out = []
    for d in proof_drills.DRILLS:
        got = ran.get(d.key)
        if got is None or at is None or not isinstance(got.get("caught"), bool):
            p = piece(STALE, "it has not run yet" if not ran else "the last run has no result for it", at)
        else:
            p = aged(piece(PROVEN if got["caught"] else FAILED, str(got.get("why") or ""), at, at + DRILLS_LIMIT), ev.now)
        out.append({"key": d.key, "name": d.title, "row": d.row, "ran": bool(ran), **p})
    return out


def spending(ev: Evidence) -> dict:
    """What the checks spent last night and tonight, and what the cap stopped.
    Read from the ledger's file, never through `Ledger`, which prices the week
    and writes."""
    out = {"stops": [], "nights": [], "problem": ""}
    try:
        nights = spend_ledger._read(ev.state / spend_ledger.LEDGER_NAME)["nights"]
        for night in sorted({nr.due_night(ev.now), spend_ledger.night_of(ev.now)}):
            n = nights.get(night)
            if not n:
                continue
            spent, cap = (spend_ledger._number(n[k]) for k in ("spent_usd", "cap_usd"))
            stops = [{"night": night, "check": s["check"], "why": s["why"], "first": metrics_push._epoch(s["first"])}
                     for s in n.get("stops", {}).values()]
            if spent is None or cap is None or not all(isinstance(s[k], str) for s in stops for k in ("check", "why")):
                raise ValueError(night)
            out["nights"].append({"night": night, "spent": spent, "cap": cap})
            out["stops"] += stops
    except (spend_ledger.Stopped, KeyError, TypeError, ValueError, AttributeError, OverflowError, RecursionError):
        return {"stops": [], "nights": [], "problem": "the spend ledger can't be read, so no check may spend"}
    return out


def build(ev: Evidence, *, fill: bool = False) -> dict:
    """The whole page as data. With `fill`, days of history not kept yet are read
    and kept, which writes a file and can take a while the first time."""
    rows = [row(key, ev) for key, _, _ in ROWS]

    def tried(work: Callable):
        try:
            return work()
        except Exception:  # noqa: BLE001 — a row above has said so; the page is still built
            return None
    history = proof_history.build(state=ev.state, memory_root=tried(lambda: ev.memory_root), now=ev.now,
                                  yesterday=tried(lambda: ev.crickets["hooks"]), finders=FINDERS, fill=fill)
    return {"at": ev.now, "rows": rows, "drills": drills(ev), "missed": tried(lambda: missed_runs(ev)),
            "spending": spending(ev), "series": history}


def cap_words(sp: dict) -> str:
    """What the page says when the cap stopped the checks; empty when it didn't."""
    if sp["problem"]:
        return sp["problem"][:1].upper() + sp["problem"][1:] + "."
    if not sp["stops"]:
        return ""
    # A call with no price stops the night too, and is not the cap's doing.
    by_cap = [s for s in sp["stops"] if s["why"] != spend_ledger.NO_PRICE]
    said = []
    for stops, head in ((by_cap, "The spending cap stopped"),
                        ([s for s in sp["stops"] if s not in by_cap], "A call with no known price stopped")):
        if stops:
            nights = sorted({s["night"] for s in stops})
            said.append(f"{head} " + ", and ".join(
                f"{', '.join(sorted({s['check'] for s in stops if s['night'] == n}))} on the night of {n}"
                for n in nights) + ".")
    caps = ", ".join(f"${n['spent']:.2f} of ${n['cap']:.2f} on {n['night']}" for n in sp["nights"])
    return " ".join(said) + f" Spent: {caps}."


# ── the numbers ──────────────────────────────────────────────────────────────

def numbers(page: dict) -> dict:
    """The page as numbers for the pusher, every name from its fixed list."""
    out = {}
    for r in page["rows"]:
        out[f"proof_{r['key']}_state"] = CODES[r["state"]]
        for k in ("at", "until"):
            if r[k] is not None:
                out[f"proof_{r['key']}_{k}"] = int(r[k])
        s = r.get("score")
        if s:
            out.update(cards_new_good=s["new_good"], cards_new_graded=s["new"],
                       cards_older_true=s["older_ok"], cards_older_graded=s["older"])
        if r.get("lost") is not None:
            out["dreaming_lost"] = r["lost"]
    for d in page["drills"]:
        out[f"drill_{d['key']}_state"] = CODES[d["state"]]
        if d["at"] is not None:
            out["drills_at"] = int(d["at"])
    for g in page["missed"] or []:
        if g["job"] in metrics_push.JOBS:
            name = metrics_push.missed_name(g["job"])
            out[name] = max(int(g["due_at"]), out.get(name, 0))
    # What can't be read is left out: a 0 would say that nothing was missed.
    if page["missed"] is not None:
        out["missed_other"] = sum(g["job"] not in metrics_push.JOBS for g in page["missed"])
    sp = page["spending"]
    if not sp["problem"]:
        out["checks_stopped"] = len({s["check"] for s in sp["stops"] if s["why"] != spend_ledger.NO_PRICE})
    if sp["nights"]:
        out.update(checks_spent_usd=sp["nights"][0]["spent"], checks_cap_usd=sp["nights"][0]["cap"])
    return out


def render(page: dict) -> str:
    """The page, whole and on its own: no other file, no network."""
    return proof_look.render(page, cap_words(page["spending"]))


# ── the run ──────────────────────────────────────────────────────────────────

def save(page: dict, state: pathlib.Path) -> pathlib.Path:
    folder = state / PAGE
    nr.write(folder / "latest.json", page)
    out = folder / "index.html"
    tmp = out.with_name(out.name + ".tmp")
    # A job file's name can hold a character that has no code; it prints as `?`.
    tmp.write_bytes(render(page).encode("utf-8", "replace"))
    tmp.replace(out)
    # Last, and refused whole if anything but numbers got into it.
    proof_view.save(page, folder / proof_view.NAME)
    return out


def _print(page: dict) -> None:
    for r in page["rows"] + page["drills"]:
        print(f"{r['state']:<9} {r['name']} ({when(r['at'])}): {r['why']}")
    cap = cap_words(page["spending"])
    if cap:
        print(cap)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=("run", "show", "open"))
    ap.add_argument("--json", action="store_true", help="with show: print it as JSON")
    ap.add_argument("--row", choices=[k for k, _, _ in ROWS], help="with show: this row alone")
    ap.add_argument("--now", type=float, help="with show: read the evidence as at this time, in epoch seconds")
    ap.add_argument("--no-send", action="store_true", help="with run: build the page and send nothing")
    args = ap.parse_args(argv)
    nr.safe_output()
    if args.command == "open":
        page = spend_ledger.default_state_dir() / PAGE / "index.html"
        if not page.is_file():
            print("proof page: none has been built; run `proof_page.py run`", file=sys.stderr)
            return 1
        import webbrowser
        webbrowser.open(page.as_uri())
        return 0
    ev = Evidence(now=args.now if args.command == "show" else None)
    if args.command == "show":
        if args.row:
            r = row(args.row, ev)
            print(json.dumps(r, sort_keys=True) if args.json else f"{r['state']}: {r['why']}")
            return 0
        page = build(ev)
        print(json.dumps(page, sort_keys=True)) if args.json else _print(page)
        return 0
    check_shape(ev)
    page = build(ev, fill=True)
    out = save(page, ev.state)
    _print(page)
    print(f"proof page: written to {out}")
    if not args.no_send:
        # Whether the door took them is the pusher's own job to report, each
        # morning; the page is built either way.
        metrics_push.push(numbers(page), now=ev.now, state=ev.state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
