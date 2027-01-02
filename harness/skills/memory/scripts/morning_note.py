#!/usr/bin/env python3
"""morning_note.py — one note a morning (agentm-vault plan 04, task 6).

The last step of the night. It reads what the night's other steps left behind
and writes one page: `<memory root>/diagnostics/morning/latest_morning_note.md`,
rewritten each morning, with the morning's row added to `history.jsonl` beside
it (task 201; it used to be a new dated note a morning as well). The page is
the body of the daily email, and its first section is the line the session
brief shows. It replaces the dreaming scorecard and the daily observability
digest.

Four sections, each left out when it has nothing to say:

  1. **What ran.** Enrichment as judged · filed active · below the floor ·
     sank · calls · tokens · model; the dreaming binary's seven jobs; the
     Python cycle's findings; and which nightly steps did not run, and why.
  2. **What needs you.** Notes the vault gates fail, which no save-time check
     saw; pages that have fallen behind the work they describe; unfiled notes the batch judged below the floor,
     possible twins, shared keys, proposed facets, the binary's archive
     candidates, and what sank this week — counts and the first five of each,
     with the needs-review map holding the full lists.
  3. **The corpus**, in one line: class populations, the queue and its oldest
     item, enrichment coverage, and a link to the day's corpus scorecard;
     then the write meter's line, and the vault's notes by area with the
     change since yesterday.
  4. **Spend.** Last night's tokens against the tier's line, the seven-day
     total, and session spend when there was any.

Everything here is read from files the night's steps already write — the
enrichment run record, the binary's last report, the Python cycle's report and
findings, the lifecycle journal, the runner's markers — plus two questions to
the daemon for the corpus line. A step that did not run is a sentence saying so
and why, never a row of zeros.

CLI: `python3 morning_note.py [--vault-path <memory root>]`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

# Bootstrap this directory before any sibling import: a foreign loader
# (crickets' bridges file-path-load memory-skill modules) has none of it on
# sys.path. Pinned by scripts/test_skill_modules_file_loadable.py.
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import claude_login  # noqa: E402  (same skill dir)
import corpus_scorecard  # noqa: E402
import cross_review_rate  # noqa: E402
import front_pages  # noqa: E402
import dreaming_budget  # noqa: E402
import engine_state  # noqa: E402
import hook_delivery  # noqa: E402
import lesson_compile  # noqa: E402
import lifecycle_transitions  # noqa: E402
import model_release_watch  # noqa: E402
import needs_review  # noqa: E402
import report_history  # noqa: E402
import runner_pulse  # noqa: E402
import vault_layout  # noqa: E402
import vault_size  # noqa: E402
import vault_worktrees  # noqa: E402
import write_meter  # noqa: E402

DIAGNOSTICS_DIR = Path("diagnostics") / "morning"
STABLE_NAME = "latest_morning_note.md"
# The report's name in `history.jsonl`, and the dated notes the history
# replaced: still read where they are on disk, never written again.
HISTORY_REPORT = "morning-note"
DATED_GLOB = "????-??-??.md"


def note_path(out_dir: Path, day: str) -> Path:
    """The file that holds a day's morning note: the dated note where one is
    still on disk, the page otherwise."""
    dated = Path(out_dir) / f"{day}.md"
    return dated if dated.is_file() else Path(out_dir) / STABLE_NAME

# The night window every nightly step carries (templates/jobs/*.yaml), as
# local minutes. The note's "last night" is everything since its last opening.
NIGHT_WINDOW = (2 * 60, 6 * 60)

# The nightly steps, by runner job name, in the night's order.
NIGHT_JOBS = (
    ("enrich-nightly", "enrichment"),
    ("dreaming", "the dreaming binary"),
    ("dream", "the Python cycle"),
    ("corpus-scorecard", "the corpus scorecard"),
)

# How many items each "what needs you" list shows before "and N more".
FIRST = 5

# How long to wait before reading coverage a second time, when the first answer
# says nothing is eligible over a corpus that has cards. The note runs right
# after the batch rewrites notes, and one read can land while the daemon is
# still reconciling them.
COVERAGE_REREAD_PAUSE = 2.0

# The operator's budget (agentm-vault § Dreaming, Q2): a token line per night
# per tier, and a call guard. The Go constants StrongTokenLine, CheapTokenLine
# and CallGuard are the enforcing copy, and a test holds these equal. A run
# record carries the line it ran under, which a hand run may have lowered with
# a flag, so the note compares the night against these rather than the last
# run's flags.
OPERATOR_LINES = {"strong": 2_000_000, "cheap": 2_000_000}
CALL_GUARD = 250

ENRICH_RUNS = "enrich-runs.jsonl"
# The weekly crystallize phase keeps its own record beside enrichment's, because
# it is a different job on a different cadence and folding it into the
# enrichment row would make one night's batch look like it judged notes it never
# saw. The two are read together only in the spend section, where the design
# asks for a line per job (agentm-vault, "loose ends from session 4").
CRYSTALLIZE_RUNS = "crystallize-runs.jsonl"
# The restated-rules pass (task 178, step 8) keeps its own record beside them:
# what it shortlisted, judged and merged. What it merged is the night's act, so
# it is listed under what ran; what it spent joins the per-job lines.
RESTATED_RUNS = "restated-runs.jsonl"
# The idea judge (task 192) keeps its record beside them too: what it judged and
# what it wrote. A new idea in the inbox is the operator's to read, so the cards
# it wrote are named; what it spent joins the per-job lines.
IDEA_JUDGE_RUNS = "idea-judge-runs.jsonl"

# The tier table's job names, in the order the spend section lists them, with
# the words a reader wants rather than the table's slugs.
JOB_NAMES = {
    "classify-unfiled": "enrichment deep",
    "summarize": "enrichment light",
    "crystallize": "crystallize",
    "fuzzy-merge": "restated rules",
    "judge-ideas": "idea judge",
}
LAST_REPORT = Path("dreaming") / "last-report.json"
# `dream.CYCLE_REPORT_NAME`; a test holds the two equal.
CYCLE_REPORT = Path("dreaming") / "python-cycle.json"

DEFAULT_ROLLUP = Path.home() / ".cache" / "agentm" / "telemetry" / "rollup.db"


def default_runner_state() -> Path:
    """`$AGENTM_RUNNER_HOME/state`, else `~/.agentm/runner/state`, and nothing
    else (task 211). Read on every call: the rule the runner's own
    `state.default_state_root` follows, kept as a copy because the skill's
    scripts stand alone once installed. A test's moved roots move the note's
    reading of the night with the runner's markers."""
    env = os.environ.get("AGENTM_RUNNER_HOME")
    home = Path(env).expanduser() if env else Path.home() / ".agentm" / "runner"
    return home / "state"


def default_watch_dir() -> Path:
    """The event watcher's folder, by the rule `agentmwatch` follows."""
    env = os.environ.get("AGENTM_WATCH_HOME")
    return Path(env).expanduser() if env else Path.home() / ".agentm" / "watch"


# ── the clock ────────────────────────────────────────────────────────────────

def night_start(now: float) -> float:
    """The most recent opening of the night window at or before `now`.

    Calendar arithmetic on local wall-clock time, the way the runner computes
    the same opening, so a daylight-saving night lands on 02:00 rather than an
    hour off it."""
    t = datetime.fromtimestamp(now)
    opening = t.replace(hour=NIGHT_WINDOW[0] // 60, minute=NIGHT_WINDOW[0] % 60,
                        second=0, microsecond=0)
    if opening > t:
        opening -= timedelta(days=1)
    return opening.timestamp()


def _age(seconds: float) -> str:
    seconds = max(0.0, seconds)
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    return f"{int(seconds // 86400)} d ago"


# agentmd writes a run's `at` as Go's RFC3339Nano, which trims a fraction's
# trailing zeros, so the fraction runs from one digit to nine
# (`2026-09-14T01:26:17.80599Z`). fromisoformat takes only three or six before
# Python 3.11, and macOS's python3 is 3.9, so on 2026-09-13 a run whose `at` did
# not parse fell out of the note: it read 61 judged over two runs and missed a
# third, with its $3.16. The fraction is cut or padded to six digits first.
_FRACTION = re.compile(r"(\d{2}:\d{2}:\d{2})\.(\d+)")


def _epoch(value) -> Optional[float]:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value:
        text = _FRACTION.sub(lambda m: f"{m.group(1)}.{m.group(2)[:6].ljust(6, '0')}",
                             value.replace("Z", "+00:00"), count=1)
        try:
            return datetime.fromisoformat(text).timestamp()
        except ValueError:
            return None
    return None


# ── what the night left behind ───────────────────────────────────────────────

def _read_json(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _runs_file(path: Path) -> list:
    """One JSONL record of runs, oldest first, each line stamped with `_at`."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            run = json.loads(line)
        except ValueError:
            continue
        at = _epoch(run.get("at")) if isinstance(run, dict) else None
        if at is not None:
            run["_at"] = at
            out.append(run)
    return sorted(out, key=lambda r: r["_at"])


def enrich_runs(engine_dir: Path) -> list:
    """Every run the enrichment record holds, oldest first, each with `_at`."""
    return _runs_file(Path(engine_dir) / ENRICH_RUNS)


def crystallize_runs(engine_dir: Path) -> list:
    """Every run the weekly phase recorded, oldest first, each with `_at`."""
    return _runs_file(Path(engine_dir) / CRYSTALLIZE_RUNS)


def restated_runs(engine_dir: Path) -> list:
    """Every run the restated-rules pass recorded, oldest first, each with `_at`."""
    return _runs_file(Path(engine_dir) / RESTATED_RUNS)


def lesson_runs(engine_dir: Path) -> list:
    """Every night the lesson compile recorded, oldest first, each with `_at`."""
    return _runs_file(Path(engine_dir) / lesson_compile.STATE_SUBDIR / "runs.jsonl")


def idea_judge_runs(engine_dir: Path) -> list:
    """Every run the idea judge recorded, oldest first, each with `_at`."""
    return _runs_file(Path(engine_dir) / IDEA_JUDGE_RUNS)


def binary_report(engine_dir: Path) -> Optional[dict]:
    """The dreaming binary's last completed pass, with the file's `_mtime`."""
    p = Path(engine_dir) / LAST_REPORT
    data = _read_json(p)
    if not isinstance(data, dict) or not data.get("run_id"):
        return None
    try:
        data["_mtime"] = p.stat().st_mtime
    except OSError:
        return None
    return data


def python_cycle(engine_dir: Path) -> Optional[dict]:
    data = _read_json(Path(engine_dir) / CYCLE_REPORT)
    if not isinstance(data, dict) or _epoch(data.get("at")) is None:
        return None
    data["_at"] = _epoch(data.get("at"))
    return data


def runner_state(state_dir: Path) -> tuple:
    """(markers by job, the last cycle's outcomes by job, when that cycle started)."""
    markers = {}
    for job, _label in NIGHT_JOBS:
        m = _read_json(Path(state_dir) / f"{job}.json")
        if isinstance(m, dict):
            markers[job] = m
    outcomes = {}
    cycle = _read_json(Path(state_dir) / "last-cycle.json")
    if not isinstance(cycle, dict):
        cycle = {}
    rows = cycle.get("outcomes")
    for o in rows if isinstance(rows, list) else []:
        if isinstance(o, dict) and o.get("job"):
            outcomes[o["job"]] = o
    return markers, outcomes, _epoch(cycle.get("at"))


def session_spend(rollup: Path, now: float) -> Optional[tuple]:
    """(cost, events) the observability rollup recorded in the last day, or
    None when there is no rollup to read. Read as data: the ladder's own code
    lives outside this skill and is not imported."""
    p = Path(rollup)
    if not p.is_file():
        return None
    try:
        conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        try:
            rows = conn.execute("SELECT window_start, cost_usd, event_count FROM by_window").fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    cost, events = 0.0, 0
    for start, c, n in rows:
        at = _epoch(start)
        if at is None or at < now - 86400:
            continue
        cost += float(c or 0)
        events += int(n or 0)
    return cost, events


def session_spend_days(rollup: Path, first: str, last: str) -> Optional[float]:
    """What your sessions cost from day `first` to day `last` (`YYYY-MM-DD`,
    both counted), by the rollup's `by_day`; None when it cannot be read."""
    p = Path(rollup)
    if not p.is_file():
        return None
    try:
        conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        try:
            row = conn.execute("SELECT SUM(cost_usd) FROM by_day WHERE day BETWEEN ? AND ?",
                               (first, last)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return float(row[0] or 0)


def price_note_lines(rollup: Path, now: float) -> list:
    """Why the last day's session spend is higher than what was first recorded
    (task 241), from the rollup's `price_notes`; [] when it has none. The
    digests say the same in `inbox_digest._price_note_lines`."""
    p = Path(rollup)
    if not p.is_file():
        return []
    cutoff = datetime.fromtimestamp(now - 86400, tz=timezone.utc).strftime("%Y-%m-%d")
    try:
        conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        try:
            rows = conn.execute("SELECT day, reason, model, cost_usd FROM price_notes WHERE day >= ? "
                                "ORDER BY day, reason, model", (cutoff,)).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []
    lines, later = [], {}
    for day, reason, model, cost in rows:
        if reason == "priced-later":
            later[model] = later.get(model, 0.0) + float(cost or 0)
        elif reason == "hour-long-cache":
            lines.append(f"  - totals step up from {day}: hour-long cache writes now count at twice the "
                         "input price, not 1.25 times")
    if later:
        models = ", ".join(f"{m} ${c:,.2f}" for m, c in sorted(later.items()))
        lines.insert(0, f"  - totals step up: ${sum(later.values()):,.2f} was first recorded at $0, before its "
                        f"model had a price ({models})")
    return lines


# ── the night, gathered ──────────────────────────────────────────────────────

Ask = Callable[[list], object]


@dataclass
class Night:
    now: float
    start: float
    tonight_runs: list = field(default_factory=list)
    week_runs: list = field(default_factory=list)
    crystallize_tonight: list = field(default_factory=list)
    crystallize_week: list = field(default_factory=list)
    restated_tonight: list = field(default_factory=list)
    idea_judge_tonight: list = field(default_factory=list)
    binary: Optional[dict] = None
    binary_tonight: bool = False
    python: Optional[dict] = None
    ran: dict = field(default_factory=dict)       # job -> ran since the opening
    reasons: dict = field(default_factory=dict)   # job -> why it did not
    below_floor: list = field(default_factory=list)
    proposals: dict = field(default_factory=dict)
    sank: list = field(default_factory=list)
    populations: Optional[dict] = None
    queue: Optional[dict] = None
    queue_missing: str = ""
    refused_by_volume: int = 0      # captures the daily cap turned away (#813)
    coverage: Optional[dict] = None
    coverage_missing: str = ""
    scorecard: str = ""
    sessions: Optional[tuple] = None
    price_notes: list = field(default_factory=list)  # why session spend stepped up (task 241)
    worktrees: list = field(default_factory=list)  # signs of a git worktree in the vault
    writes: Optional[dict] = None   # the write meter over the last 24 hours
    offenders: list = field(default_factory=list)  # notes the vault gates fail (task 195)
    stale_pages: list = field(default_factory=list)  # pages behind the work they describe
    writes_missing: str = ""
    size: Optional[dict] = None     # the vault's notes by area, now and before (task 199)
    pulse: Optional["runner_pulse.Pulse"] = None  # is the runner still cycling (task 198)
    size_missing: str = ""
    lessons: Optional[dict] = None  # the lesson compile's run tonight (task 199)
    lessons_last: Optional[float] = None  # when it last ran, tonight or not
    agy_failed_nights: int = 0  # nights in a row the Antigravity digests failed
    backlog: list = field(default_factory=list)  # the compile's nightly backlog records (task 227)
    quota: Optional[dict] = None    # the dreaming run's share of each weekly quota
    ledger_night: Optional[dict] = None  # the spend ledger's record of the night (task 229)
    model_releases: list = field(default_factory=list)  # new models whose re-audit task is still queued (task 230)
    model_removals: list = field(default_factory=list)  # models that left the list lately, one line each (crickets task 113)
    model_pins: list = field(default_factory=list)      # preferred models agy does not serve (crickets task 113)
    memory_reached: list = field(default_factory=list)  # (host, status, detail): did memory reach the model (task 230)
    watch: Optional[dict] = None    # the event watcher's status (crickets task 123)
    cross_review: Optional[tuple] = None    # (status, detail): the cross-review fallback rate (task 230)


# The reasons a cycle gives whatever the hour, because it reads the switch and
# the watchdog before it looks at the window. Every other reason is that
# cycle's reading of its own moment: outside the window, not due, over the
# ceiling.
STANDING_REASONS = ("disabled", "watchdog-stop")


def _skip_reason(job: str, outcomes: dict, registered: bool, *, cycle_tonight: bool) -> str:
    o = outcomes.get(job)
    if o is None:
        return "not registered" if not registered else "no cycle has reported it"
    if not cycle_tonight and o.get("skipped_reason") not in STANDING_REASONS:
        return "no reason on record for the night"
    if o.get("dry_run"):
        return "dry run"
    if o.get("skipped_reason"):
        return str(o["skipped_reason"])
    if o.get("deferred"):
        return "waiting on its input"
    if o.get("ran") and o.get("exit_code") not in (0, None):
        return f"exited {o.get('exit_code')}"
    return "not due"


def _cards(populations: Optional[dict]) -> int:
    return sum(flat for flat, _lanes in (populations or {}).values())


def _coverage(ask: Ask, populations: Optional[dict], pause: float) -> tuple:
    """The ledger's coverage, read twice when the first answer cannot be right.

    Zero eligible over a corpus that holds cards is not a measurement: on
    2026-09-11 the note read "0 of 0" straight after a batch while the ledger
    held 18 of 183, and the same call a minute later answered correctly. So an
    inconsistent answer is read once more after a pause, and one that stays
    inconsistent is reported as not measured rather than printed as a zero."""
    def read():
        try:
            return ask(["ledger", "--pending", "--limit", "0"]) or {}, ""
        except corpus_scorecard.DaemonUnavailable as exc:
            return None, str(exc)

    cov, missing = read()
    if cov is None:
        return None, missing
    if not cov.get("eligible") and _cards(populations):
        time.sleep(pause)
        cov, missing = read()
        if cov is None:
            return None, missing
        if not cov.get("eligible"):
            return None, (f"the ledger answered 0 eligible twice over a corpus of "
                          f"{_cards(populations)} cards — read it again")
    return cov, ""


def gather(vault: Path, *, now: float, engine_dir: Path, runner_dir: Path,
           rollup: Path, out_dir: Path, ask: Ask, pause: float = COVERAGE_REREAD_PAUSE,
           watch_dir: Optional[Path] = None) -> Night:
    start = night_start(now)
    night = Night(now=now, start=start)

    runs = enrich_runs(engine_dir)
    night.tonight_runs = [r for r in runs if r["_at"] >= start]
    night.week_runs = [r for r in runs if r["_at"] >= now - 7 * 86400]
    cryst = crystallize_runs(engine_dir)
    night.crystallize_tonight = [r for r in cryst if r["_at"] >= start]
    # Seven days rather than tonight for the lesson list as well: the phase runs
    # weekly, and a note that only listed what last night wrote would name the
    # week's lessons on one morning in seven and say nothing on the other six.
    night.crystallize_week = [r for r in cryst if r["_at"] >= now - 7 * 86400]
    night.restated_tonight = [r for r in restated_runs(engine_dir) if r["_at"] >= start]
    night.idea_judge_tonight = [r for r in idea_judge_runs(engine_dir) if r["_at"] >= start]
    night.binary = binary_report(engine_dir)
    night.binary_tonight = bool(night.binary and night.binary["_mtime"] >= start)
    cycle = python_cycle(engine_dir)
    night.python = cycle if cycle and cycle["_at"] >= start else None

    markers, outcomes, cycle_at = runner_state(runner_dir)
    # A cycle writes its account only when it ends, and the note runs inside
    # one, so the account on disk is an earlier cycle's. Only a cycle that
    # started inside the window saw the night. On 2026-09-13 the note read the
    # 01:52 cycle, where every night step was outside the window, and gave that
    # as the reason enrichment did not run; the 02:22 cycle it ran in had held
    # the batch at the budget ceiling, and the 02:56 cycle ran it.
    closes = datetime.fromtimestamp(start).replace(
        hour=NIGHT_WINDOW[1] // 60, minute=NIGHT_WINDOW[1] % 60).timestamp()
    cycle_tonight = cycle_at is not None and start <= cycle_at < closes
    today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    # The scorecard is one page now; a dated note counts only where an older
    # install left one for today.
    health = out_dir.parent / "health"
    scorecard = health / corpus_scorecard.STABLE_NAME
    if not scorecard.is_file() and (health / f"{today}-health-scorecard.md").is_file():
        scorecard = health / f"{today}-health-scorecard.md"
    for job, _label in NIGHT_JOBS:
        m = markers.get(job) or {}
        last = m.get("last_real_run", m.get("last_run")) if m.get("status") == "done" else None
        ran = last is not None and float(last) >= start
        # What a step left behind counts as well as the runner's word: a batch
        # run by hand inside the window ran, whatever its manifest says.
        if job == "enrich-nightly":
            ran = ran or bool(night.tonight_runs)
        elif job == "dreaming":
            ran = ran or night.binary_tonight
        elif job == "dream":
            ran = ran or night.python is not None
        elif job == "corpus-scorecard":
            ran = ran or (scorecard.is_file() and scorecard.stat().st_mtime >= start)
        night.ran[job] = ran
        if not ran:
            night.reasons[job] = _skip_reason(job, outcomes, registered=bool(m),
                                              cycle_tonight=cycle_tonight)
    if scorecard.is_file():
        night.scorecard = scorecard.stem

    night.below_floor = [e for e in needs_review.collect(vault)
                         if "unfiled" in e.reasons and e.judged]
    night.proposals = needs_review.read_proposals(engine_dir)
    try:
        summary = lifecycle_transitions.summarize(
            vault, now=today, journal=Path(engine_dir) / lifecycle_transitions.JOURNAL_NAME)
        night.sank = [e.get("rel", "") for e in summary["entries"]["sank"] if e.get("rel")]
    except Exception:  # a journal that will not read costs the note one list
        night.sank = []
    # A git worktree in the vault. Drive uploads it, and the config key it
    # leaves stops the daemon committing on its next restart (#859), so the
    # morning after is the day to hear about it.
    try:
        night.worktrees = vault_worktrees.describe(
            vault_worktrees.inspect(vault_worktrees.vault_root_of(vault)))
    except Exception:  # a check that will not run costs the note one line
        night.worktrees = []

    # Is the runner still cycling (task 198)? Inside a cycle the answer is yes
    # by construction, so this speaks only when the note is run by hand while
    # the runner is down; the daemon's alert is what goes red the same day. The
    # machine's wake time is read only for a note about now, never a fixture's.
    try:
        night.pulse = runner_pulse.grade(runner_dir, now=now, read_wake=abs(now - time.time()) < 300)
    except Exception:  # a check that will not run costs the note one line
        night.pulse = None

    # A note the vault gates fail. A Claude Code session hears it the moment
    # it saves; a script, the daemon or another host's session doesn't, so
    # the morning names what they left (task 195).
    try:
        night.offenders = vault_offenders(vault)
    except Exception:  # a check that will not run costs the note one list
        night.offenders = []

    # The scorecard has listed stale pages since task 205, and nobody opens it:
    # the count went from 0 to 13 in five weeks (2026-11-20 to 2026-12-28).
    try:
        root, day = corpus_scorecard.vault_root_of(vault), datetime.fromtimestamp(now).date()
        night.stale_pages = (front_pages.stale_front_pages(root, today=day)[0]
                             + front_pages.stale_detail_pages(root, today=day)[0])
    except Exception:  # a check that will not run costs the note one list
        night.stale_pages = []

    if watch_dir is not None:
        watch = _read_json(Path(watch_dir) / "state.json")
        night.watch = watch.get("status") if isinstance(watch, dict) else None

    night.populations = corpus_scorecard.class_populations(vault)
    read_writes(night, vault, since=previous_window_end(out_dir, now))
    read_size(night, vault)
    lessons = lesson_runs(engine_dir)
    tonight = [r for r in lessons if r["_at"] >= start]
    night.lessons = tonight[-1] if tonight else None
    night.lessons_last = lessons[-1]["_at"] if lessons else None
    night.agy_failed_nights = lesson_compile.agy_failed_nights(lessons)["nights"]
    # The dreaming run's backlog and its share of the weekly quotas (task 227).
    # A reader that will not run costs the note these lines, never the note.
    try:
        budget_dir = Path(engine_dir) / dreaming_budget.STATE_SUBDIR
        night.backlog = dreaming_budget.read_backlog(budget_dir / dreaming_budget.BACKLOG)
        nights = dreaming_budget.read_ledger_nights(runner_dir)
        night.quota = dreaming_budget.report(now, nights=nights, state=budget_dir, night_at=start)
        night.ledger_night = nights.get(dreaming_budget.night_of(start))
    except Exception:
        night.backlog, night.quota, night.ledger_night = [], None, None
    # A new Claude or Gemini model whose re-audit task has not been started
    # (task 230). A reader that will not run costs the note this line only.
    try:
        night.model_releases = model_release_watch.open_reminders(
            Path(engine_dir) / model_release_watch.STATE_SUBDIR,
            model_release_watch.default_tasks_dir(vault),
            datetime.fromtimestamp(now).date())
    except Exception:
        night.model_releases = []
    # What left the model lists, and the preferences agy no longer serves as
    # asked (crickets task 113). From the same daily check, on the same terms.
    watch_dir, checks = Path(engine_dir) / model_release_watch.STATE_SUBDIR, []
    try:
        checks = model_release_watch.read_pins(watch_dir)
        night.model_pins = model_release_watch.pin_problems(checks)
    except Exception:
        night.model_pins = []
    try:
        night.model_removals = [model_release_watch.removal_line(r, checks) for r in
                                model_release_watch.recent_removals(
                                    watch_dir, datetime.fromtimestamp(now).date(),
                                    model_release_watch.REMOVED_NOTE_DAYS)]
    except Exception:
        night.model_removals = []
    # The two health rows the doctor shares (task 230), named in the note only
    # when they WARN. Read from the same engine state the doctor reads.
    try:
        night.memory_reached = hook_delivery.grade_hosts(now=now, file=Path(engine_dir) / hook_delivery.FILE_NAME)
    except Exception:
        night.memory_reached = []
    try:
        night.cross_review = cross_review_rate.measure(
            repos=cross_review_rate.registry_repos(Path(engine_dir)),
            projects_dir=next((p for p in vault_layout.projects_dir_candidates(vault) if p.is_dir()), None),
            now=now)
    except Exception:
        night.cross_review = None
    try:
        status = ask(["status"]) or {}
        night.queue = (status.get("health") or {}).get("queue") or {}
        contract = (status.get("health") or {}).get("contract") or {}
        night.refused_by_volume = int(contract.get("refused_by_volume") or 0)
    except corpus_scorecard.DaemonUnavailable as exc:
        night.queue_missing = str(exc)
    night.coverage, night.coverage_missing = _coverage(ask, night.populations, pause)
    night.sessions = session_spend(rollup, now)
    night.price_notes = price_note_lines(rollup, now)
    return night


# ── the sections ─────────────────────────────────────────────────────────────

def _link(rel: str) -> str:
    return f"[[{Path(str(rel)).stem}]]"


def vault_offenders(vault: Path) -> list:
    """The vault gates' sweep, `scripts/vault_note_check.py`'s `sweep`, over
    the vault root this memory root sits in. Loaded by path from the clone this
    file sits in, and empty when it isn't there."""
    import importlib.util

    path = _HERE.parents[3] / "scripts" / "vault_note_check.py"
    if not path.is_file():
        return []
    saved = list(sys.path)
    try:
        spec = importlib.util.spec_from_file_location("vault_note_check", path)
        check = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(check)
    finally:
        sys.path[:] = saved
    try:
        import yaml
    except ImportError:
        yaml = None  # the header check needs PyYAML; the other two don't
    return check.sweep(check.kind_registry.corpus_root(vault), yaml)


def _first(items: list, fmt) -> str:
    shown = [fmt(i) for i in items[:FIRST]]
    more = len(items) - FIRST
    return ", ".join(shown) + (f", and {more} more" if more > 0 else "")


def _sum(runs: list, key: str) -> int:
    return sum(int(r.get(key) or 0) for r in runs)


def _verdicts(runs: list, key: str) -> int:
    return sum(int((r.get("verdicts") or {}).get(key) or 0) for r in runs)


def _enrichment_line(runs: list) -> str:
    models = sorted({r.get("model") for r in runs if r.get("model")})
    # Project records are merged into rather than filed (agentm-vault plan 09), so
    # they sit beside the filing verdicts instead of inside them. A night that
    # merged none reads as it always did.
    records = _verdicts(runs, "records")
    merged = f"{records} project records · " if records else ""
    line = (f"**Enrichment** — {_sum(runs, 'notes_sent')} judged · "
            f"{_verdicts(runs, 'filed_active')} filed active · "
            f"{_verdicts(runs, 'below_floor')} below the floor · "
            f"{_verdicts(runs, 'sank')} sank · {merged}{_sum(runs, 'model_calls')} calls · "
            f"{sum(_tier_added(runs).values()):,} tokens against the line · "
            f"{', '.join(models) or 'no model recorded'}")
    # A judgment that matched what the note already said writes nothing (task
    # 181): counted in the verdicts above, and named here so a night of them
    # does not read as a night of rewrites.
    unchanged = _verdicts(runs, "unchanged")
    if unchanged:
        line += f" · {unchanged} unchanged, not rewritten"
    failed = _sum(runs, "failed")
    if failed:
        line += f" · {failed} failed"
        # A lapsed login fails every call alike, at no cost; say so rather
        # than leave "failed" to be read as the notes' fault (task 198).
        lapsed = sum(claude_login.lapsed(r.get("errors") or []) for r in runs)
        if lapsed:
            line += f" ({lapsed} because {claude_login.ADVICE})"
    stopped = [r["stopped_by"] for r in runs if r.get("stopped_by")]
    if stopped:
        line += f". Stopped by {stopped[-1]}"
    return line + "." + _cause_sentence(runs) + _refusal_sentence(runs) + _problem_sentence(runs)


def _problem_sentence(runs: list) -> str:
    """The cards whose model said it could not do the job, and what it said
    (task 219). Silence means no model reported one."""
    problems = [p for r in runs for p in (r.get("problems") or []) if isinstance(p, str)]
    if not problems:
        return ""
    return (f" ⚠ {len(problems)} card(s) the model could not do: "
            + _first(problems, lambda p: p[:160]) + ".")


# The causes a note can be owed for, in the order the night takes them (the
# daemon's ledger, task 181 step 4).
CAUSE_ORDER = ("never", "changed", "retry", "deep pass", "judgment", "skipped")
CAUSE_WORDS = {"never": "never judged", "changed": "changed", "retry": "retried",
               "deep pass": "deep pass", "judgment": "older contract",
               "skipped": "skipped before"}


def _cause_sentence(runs: list) -> str:
    """What the night judged and what it owed when it started, by cause.

    The night takes the notes it owes by cause — never judged first, then
    changed, then owed the deep pass, and a contract edit's re-judgments last —
    so the counts say where the line went: a night that judged only the deep
    pass while nothing stood never judged spent it on the backlog, as it should.
    A run record written before the causes were counted carries neither, and
    the sentence is left out rather than printed as zeros."""
    judged: dict = {}
    for r in runs:
        for k, v in (r.get("judged_by") or {}).items():
            judged[k] = judged.get(k, 0) + int(v or 0)
    owed = (runs[-1].get("owed") or {}) if runs else {}
    if not judged and not owed:
        return ""

    def counts(c: dict) -> str:
        parts = [f"{int(c[k])} {CAUSE_WORDS[k]}" for k in CAUSE_ORDER if c.get(k)]
        return " · ".join(parts) or "nothing"
    return f" By cause, judged {counts(judged)}; owed at the start {counts(owed)}."


def _refusal_sentence(runs: list) -> str:
    """What the post-gates refused, and what not asking again saved.

    A refused card leaves no stamp, so it comes back around every night unless
    something remembers. `refusals_open` is what the last run saw standing and
    `refused` is how many of them it declined for free instead of paying twice
    to be told no again. Silence here means nothing is standing, which is the
    state worth being able to tell apart from nobody counting."""
    if not runs:
        return ""
    standing = int(runs[-1].get("refusals_open") or 0)
    if not standing:
        return ""
    skipped = _sum(runs, "refused")
    out = f" {standing} card(s) stand refused at this pass"
    if skipped:
        out += f", {skipped} of them skipped free rather than judged again"
    return out + "."


def _binary_rows(rep: dict) -> list:
    """The binary's seven jobs, one row each."""
    n = lambda key, d: len(d.get(key) or [])
    plan = rep.get("plan") or {}
    copies = rep.get("copies") or {}
    refile = rep.get("refile") or {}
    promote = rep.get("promote") or {}
    cal = rep.get("calendar") or {}
    mocs = rep.get("mocs") or {}
    dates = rep.get("dates") or {}
    changed = sum(1 for p in (mocs.get("pages") or []) if isinstance(p, dict) and p.get("changed"))
    calendar = cal.get("skipped") or f"{n('written', cal)} written of {cal.get('refreshed', 0)} checked"
    return [
        "| job | what the pass did |", "|---|---|",
        f"| lifecycle | sank {n('demoted', plan)}, revived {n('revived', plan)}, archive candidates "
        f"{n('archive_candidates', plan)}, held by cap {plan.get('skipped_by_cap', 0)} |",
        f"| copies | {n('families', copies)} families collapsed, {copies.get('deferred', 0)} deferred |",
        f"| refile | {n('moves', refile)} moves, {n('unflags', refile)} unflags, {n('blocked', refile)} blocked |",
        f"| promote | {n('promotions', promote)} new candidates, {n('existing', promote)} already carded |",
        f"| calendar | {calendar} |",
        f"| mocs | {changed} regenerated of {n('pages', mocs)} pages |",
        f"| dates | {n('glossed', dates)} glosses across {dates.get('aging', 0)} aging notes |",
    ] + _tasks_row(rep)


def _tasks_verb(tasks: dict) -> str:
    return "moved" if tasks.get("mode") == "apply" else "would move"


def _tasks_row(rep: dict) -> list:
    """The task mover's row (task 177), when the pass carried one. Closed tasks
    move to `completed/tasks/` two weeks after they close; until the operator
    switches the mover on, the pass says what it would have moved."""
    tasks = rep.get("tasks")
    if not isinstance(tasks, dict):
        return []
    return [f"| tasks | {_tasks_verb(tasks)} {len(tasks.get('folders') or [])} closed task "
            f"folder(s), {tasks.get('links', 0)} link(s) rewritten, held "
            f"{len(tasks.get('held') or [])}, waiting on the cap {tasks.get('capped', 0)} |"]


def _task_folder(f: dict) -> str:
    return f"`{f.get('project', '?')}/{f.get('task', '?')}` ({f.get('status', '?')} {f.get('closed', '?')})"


def _python_line(cycle: dict) -> str:
    if cycle.get("storage_rules_ok") is False:
        return (f"**The Python cycle** — filing is halted: the contract did not parse "
                f"({cycle.get('storage_rules_error') or 'no reason recorded'}).")
    lint = cycle.get("lint") or {}
    return (f"**The Python cycle** — {cycle.get('possible_twins', 0)} possible twin(s) · "
            f"{cycle.get('same_key', 0)} shared key(s) · {cycle.get('proposed_facets', 0)} "
            f"proposed facet(s) · lint {lint.get('orphan_count', 0)} orphan(s), "
            f"{lint.get('contradiction_count', 0)} contradiction(s), "
            f"{lint.get('repairable_count', 0)} mis-cased link(s) it would repair.")


def _restated_line(runs: list) -> str:
    """What the restated-rules pass did: the pairs it weighed, and every merge by
    name, since a merge is the one act of the night that rewrites a rule."""
    merged = [p for r in runs for p in (r.get("pairs") or []) if p.get("merged")]
    line = (f"**Restated rules** — {_sum(runs, 'shortlisted')} pair(s) at or above the line · "
            f"{_sum(runs, 'judged')} judged · {_sum(runs, 'same')} the same rule · {len(merged)} merged")
    if merged:
        line += ": " + "; ".join(f"{_link(p.get('folded', ''))} into {_link(p.get('survivor', ''))}"
                                 for p in merged[:5])
    return line + "."


def _idea_judge_line(runs: list) -> str:
    """What the idea judge did: its verdicts, and every card it wrote by name,
    since a new idea in the inbox waits for the operator's review."""
    written = [rel for r in runs for rel in (r.get("written") or [])]
    reporting = all(r.get("mode") != "apply" for r in runs)
    line = (f"**Idea judge** — {_sum(runs, 'judged')} remark(s) judged · {_sum(runs, 'steering')} steering · "
            f"{_sum(runs, 'repeats')} repeat(s) · {_sum(runs, 'new')} new")
    if _sum(runs, "removed"):
        line += f" · {_sum(runs, 'removed')} you had removed, dropped without a call"
    if _sum(runs, "deferred"):
        line += f" · {_sum(runs, 'deferred')} past the cap, for tonight"
    if reporting:
        line += " — reporting only, nothing written"
    elif written:
        line += ": " + "; ".join(_link(rel) for rel in written[:5])
    return line + "."


def what_ran(night: Night) -> list:
    lines = []
    if night.tonight_runs:
        lines.append(f"- {_enrichment_line(night.tonight_runs)}")
    if night.binary_tonight:
        rep = night.binary
        decision = rep.get("decision") or {}
        lines.append(f"- **The dreaming binary** — {rep.get('mode', '?')} pass, outcome "
                     f"{rep.get('outcome', '?')}; gate: {decision.get('reason', '?')}.")
        lines += [""] + _binary_rows(rep) + [""]
        tasks = rep.get("tasks") if isinstance(rep.get("tasks"), dict) else {}
        folders = tasks.get("folders") or []
        if folders:
            lines.append(f"- **Closed tasks the night {_tasks_verb(tasks)} to `completed/tasks/`** "
                         f"({len(folders)}): " + _first(folders, _task_folder))
    elif night.ran.get("dreaming") and night.binary:
        lines.append(f"- **The dreaming binary** — ran, and its gate held; the last pass was "
                     f"{_age(night.now - night.binary['_mtime'])} ({night.binary.get('outcome', '?')}).")
    if night.python is not None:
        lines.append(f"- {_python_line(night.python)}")
    if night.restated_tonight:
        lines.append(f"- {_restated_line(night.restated_tonight)}")
    if night.idea_judge_tonight:
        lines.append(f"- {_idea_judge_line(night.idea_judge_tonight)}")
    skipped = [f"{label} ({night.reasons[job]})" for job, label in NIGHT_JOBS
               if not night.ran.get(job)]
    if skipped:
        lines.append(f"- Did not run last night: {' · '.join(skipped)}.")
    if night.model_removals:
        lines.append(f"- **Models that left the list** ({len(night.model_removals)}): "
                     + "; ".join(night.model_removals) + ".")
    return lines


def dreaming_behind(night: Night) -> Optional[tuple]:
    """`("Dreaming is falling behind", the rest)` when the compile's backlog says so.

    Task 227. The run is behind when the budget deferred any slice last night,
    the oldest waiting slice is over two days old, or the backlog grew three
    nights running. It is not a failure: the watchdog stays as it is, and the
    note says what to turn to catch up.
    """
    sentence = dreaming_budget.behind_sentence(night.backlog)
    if not sentence:
        return None
    title, _, rest = sentence.partition(": ")
    why = "; ".join(dreaming_budget.falling_behind(night.backlog))
    budget = night.backlog[-1].get("budget_pct") or dreaming_budget.DEFAULT_PCT
    return title, (f"{rest} ({why}). Nothing is lost: a deferred slice waits up to "
                   f"{dreaming_budget.DEFERRED_MAX_DAYS} days. To catch up faster, raise "
                   f"`{dreaming_budget.CONFIG_KEY}` (now {budget:g}).")


def model_release_lines(night: Night) -> list:
    """One line per new model whose re-audit task is still `queued` (task 230).

    A reminder, never a failure: the audit is a large multi-agent review the
    operator starts, so the line says when it is due and where the staged task
    is, and it stops the day that task's tracker leaves `queued`."""
    lines = []
    for r in night.model_releases:
        task = (r.get("release") or {}).get("task_dir")
        where = (f" The task is staged at [[projects/agentm/tasks/{task}/spec|{task}]]; its spec ends with "
                 "the prompt to paste." if task else " No task could be staged; the method is task 218's.")
        lines.append(f"- **{r['line']}.**{where}")
    return lines


def model_pin_lines(night: Night) -> list:
    """One line when a preferred model is not served as asked (crickets task 113).

    It stays until the daily check finds the preference served again, or the
    preference changes: until then every such call fails or takes a later choice."""
    if not night.model_pins:
        return []
    title = ("A preferred model is gone" if any(p["state"] == "missing" for p in night.model_pins)
             else "A preferred model is on its fallback")
    return [f"- **{title}:** " + "; ".join(p["line"] for p in night.model_pins)
            + ". The doctor's `model-release-watch` row has the detail."]


def delivery_lines(night: Night) -> list:
    """The two health rows, each only when it WARNs (task 230).

    Memory that does not reach the model, and a cross-review that keeps falling
    back to a same-model reviewer, are the audit's two worst findings. Quiet
    when they are fine; the doctor's rows carry the figures either way."""
    lines = []
    names = {"claude-code": " on Claude Code", "antigravity": " on Antigravity",
             "unknown": " (the records name no host)"}
    for host, status, detail in night.memory_reached:
        if status == "WARN":
            lines.append(f"- **Memory is not reaching the model as it should{names.get(host, '')}:** {detail}. "
                         f"The doctor's `memory-reached-model:{host}` row has the detail.")
    if night.cross_review and night.cross_review[0] == "WARN":
        lines.append(f"- **Cross-review is falling back to a same-model reviewer:** {night.cross_review[1]}. "
                     "The doctor's `cross-review-fallback-rate` row has the detail.")
    return lines


# What the event watcher can't do, and how long that goes on before the note says so.
WATCH_TROUBLES = (
    ("cannot_read_github", 86400, "The event watcher hasn't been able to read GitHub since {since}"),
    ("cannot_start_sessions", 86400, "The event watcher hasn't been able to start or wake a session since {since}"),
    ("cannot_read_sessions", 0, "The event watcher couldn't look for the session that has a pull request"),
)


def watch_lines(night: Night) -> list:
    """What the event watcher couldn't do for a day, and why. Saved sessions it
    couldn't read are said the next morning, since a new session was started in
    their place. A watcher that has stopped checking says nothing new, so its last
    word is dropped after two days."""
    status = night.watch if isinstance(night.watch, dict) else {}
    checked = _epoch(status.get("last_check"))
    if checked is None or night.now - checked > 2 * 86400:
        return []
    lines = []
    for key, after, said in WATCH_TROUBLES:
        trouble = status.get(key)
        since = _epoch(trouble.get("since")) if isinstance(trouble, dict) else None
        if since is None or night.now - since < after:
            continue
        day = datetime.fromtimestamp(since)
        why = " ".join(str(trouble.get("why") or "").split())[:300].rstrip(". ") or "it left no reason"
        lines.append(f"- **{said.format(since=f'{day:%A} {day.day} {day:%B at %H:%M}')}:** {why}.")
    return lines


def needs_you(night: Night) -> list:
    lines = []
    lapsed = sum(claude_login.lapsed(r.get("errors") or []) for r in night.tonight_runs)
    if lapsed:
        advice = claude_login.ADVICE
        lines.append(f"- **{advice[0].upper() + advice[1:]}.** Enrichment failed {lapsed} call(s) "
                     "on it last night, and every job that calls the model fails the same way "
                     "until then.")
    behind = dreaming_behind(night)
    if behind:
        lines.append(f"- **{behind[0]}:** {behind[1]}")
    lines.extend(model_release_lines(night))
    lines.extend(model_pin_lines(night))
    lines.extend(delivery_lines(night))
    if night.pulse is not None and night.pulse.level in ("WARN", "FAIL"):
        lines.append(f"- **The runner {'has stopped' if night.pulse.level == 'FAIL' else 'is late'}:** "
                     f"{night.pulse.detail}. The doctor's `runner-cycle` row has the detail.")
    lines.extend(watch_lines(night))
    if night.offenders:
        lines.append(f"- **Notes the vault gates fail** ({len(night.offenders)}), written where "
                     "no save-time check saw them: "
                     + _first(night.offenders,
                              lambda o: f"`{o['rel']}` ({o['project']}): {o['finding']}")
                     + ". Fix each by hand; `check-all` names the same notes.")
    if night.stale_pages:
        lines.append(f"- **Pages that have fallen behind** ({len(night.stale_pages)}): "
                     + _first(night.stale_pages,
                              lambda p: f"`{p.page}` ({p.days_behind} days "
                                        f"{'behind the work' if p.newest else 'old'})")
                     + ". Read each and bring it up to date, or set its `updated` to today if it "
                     "still holds. The scorecard's *Front pages* section says what overtook each.")
    if night.worktrees:
        lines.append(f"- **A git worktree is in the vault** ({len(night.worktrees)}): "
                     + "; ".join(night.worktrees[:FIRST])
                     + ". Archive the session that owns it; the doctor's `vault-worktrees` row has the detail.")
    tasks = (night.binary or {}).get("tasks") if night.binary_tonight else None
    held = (tasks or {}).get("held") or [] if isinstance(tasks, dict) else []
    if held:
        lines.append(f"- **Closed tasks held back** ({len(held)}): " + _first(
            held, lambda h: f"`{h.get('from', '?')}` — {h.get('reason', 'no reason recorded')}"))
    stopped = (tasks or {}).get("stopped") or [] if isinstance(tasks, dict) else []
    if stopped:
        lines.append(f"- **Closed tasks the night began and did not finish** ({len(stopped)}; the next "
                     f"night carries on): " + _first(stopped, lambda h: f"`{h.get('from', '?')}`"))
    errors = (tasks or {}).get("errors") or [] if isinstance(tasks, dict) else []
    if errors:
        lines.append("- **The task mover reported** " + "; ".join(str(e) for e in errors[:3]) + ".")
    if night.refused_by_volume > 0:
        lines.append(f"- **Captures turned away by the daily write cap** ({night.refused_by_volume} "
                     "since the daemon started): nothing was written for them. The cap is "
                     "`thresholds.daily_write_cap` in the filing contract.")
    if night.below_floor:
        lines.append(f"- **Unfiled below the floor** ({len(night.below_floor)}): "
                     + _first(night.below_floor, lambda e: f"[[{e.slug}]]"))
    twins = night.proposals.get("twins") or []
    if twins:
        def twin(t):
            sim = t.get("similarity")
            pct = f" ({sim:.0%})" if isinstance(sim, (int, float)) else ""
            return f"{_link(t.get('a', ''))} and {_link(t.get('b', ''))}{pct}"
        lines.append(f"- **Possible twins** ({len(twins)}): " + _first(twins, twin))
    same = night.proposals.get("same_key") or []
    if same:
        lines.append(f"- **Shared keys** ({len(same)}): " + _first(
            same, lambda c: f"`{c.get('slug', '?')}` in " + " and ".join(_link(p) for p in c.get("paths") or [])))
    facets = night.proposals.get("facets") or []
    if facets:
        lines.append(f"- **Proposed facets** ({len(facets)}): " + _first(
            facets, lambda f: f"`{f.get('label', '?')}` on {f.get('days', '?')} days"))
    if night.sank:
        lines.append(f"- **Sank this week** ({len(night.sank)}): " + _first(night.sank, _link))

    # The two forward lists, each omitted when empty. What the axis is about to
    # do, before it does it: the whole of "you see a demotion before it happens"
    # is this line and the facet below it.
    #
    # `archive_candidates` used to be listed here as what the operator had to
    # confirm. The night moves them itself now, so what is worth their eye is
    # not the backlog but what is coming — a threshold can be argued with while
    # it is still thirty days off.
    plan = (night.binary or {}).get("plan") or {}
    forward = (
        ("sinking", plan.get("sinking_within_30_days") or []),
        ("archiving", plan.get("archiving_within_30_days") or []),
    )
    for what, items in forward:
        if not items:
            continue
        lines.append(f"- **{what.capitalize()} within 30 days** ({len(items)}): " + _first(
            items, lambda c: f"{_link(c.get('rel', ''))} ({int(c.get('days') or 0):,} days silent)"))

    # Every lesson the weekly phase wrote, named rather than counted.
    #
    # The re-audit trigger the design sets for this phase is "any crystallized
    # note you would not keep", and that cannot be read from a count. A lesson
    # never decays and nothing ages it out, so the morning it is written is the
    # cheapest morning to disagree with it.
    lessons = [l for r in night.crystallize_week for l in (r.get("lessons") or [])]
    if lessons:
        def lesson(l):
            stem = str(l.get("rel", "")).rsplit("/", 1)[-1][:-3]
            return f"[[{stem}]] (from {len(l.get('consolidated_from') or [])})"
        lines.append(f"- **Lessons this week** ({len(lessons)}): "
                     + _first(lessons, lesson)
                     + " — permanent learning; nothing ages one out but you.")

    facet = (night.binary or {}).get("facet") or {}
    if facet.get("rel"):
        missed = facet.get("recall_missed") or 0
        lines.append(f"- **What the night did** ({facet.get('acts', 0)} act(s)"
                     f"{f', {missed} possible recall miss(es)' if missed else ''}): "
                     f"{_link(facet['rel'])} — every move, with the manifest behind any deletion.")
    if lines:
        lines.append(f"- The full lists: [[{needs_review.MOC_SLUG}]].")
    return lines


def corpus_line(night: Night) -> list:
    parts = []
    if night.populations:
        parts.append(" · ".join(f"{cls} {flat}" for cls, (flat, _lanes) in night.populations.items()))
    if night.queue is not None:
        q = night.queue
        oldest = f", the oldest {q['oldest_age']}" if q.get("oldest_age") else ""
        parts.append(f"{q.get('unfiled', 0)} awaiting a judgment{oldest}")
    elif night.queue_missing:
        parts.append(f"the queue not measured ({night.queue_missing})")
    if night.coverage:
        parts.append(f"coverage {night.coverage.get('current', 0)} of "
                     f"{night.coverage.get('eligible', 0)} stamped at this pass")
    elif night.coverage_missing:
        parts.append(f"coverage not measured ({night.coverage_missing})")
    if night.scorecard:
        parts.append(f"[[{night.scorecard}]]")
    return [" — ".join(parts)] if parts else []


# How far back a window may start when the last note is older than a day: a
# week of missed mornings is read as one window, a longer gap as the last week.
WINDOW_MAX_DAYS = 7


def previous_window_end(out_dir: Path, now: float) -> Optional[float]:
    """Where the last note's write window ended, read from its `window_until`.
    Each window starts there, so two mornings never count one write twice:
    a fixed 24 hours drifted with the note's own start and overlapped the
    night before's by minutes (task 199, 2026-11-08). None when no earlier
    note recorded one; the window is then the last 24 hours."""
    today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    # day -> where that morning's window ended, or None when it recorded none.
    # The history is the record; a dated note still on disk fills a day the
    # history lacks.
    ends = {}
    for p in Path(out_dir).glob(DATED_GLOB):
        try:
            head = p.read_text(encoding="utf-8").split("\n---", 1)[0]
        except OSError:
            ends[p.stem] = None
            continue
        m = re.search(r"^window_until: (\d+)$", head, re.M)
        ends[p.stem] = float(m.group(1)) if m else None
    for row in report_history.read_rows(out_dir, HISTORY_REPORT):
        until = row.get("window_until")
        ends[str(row["date"])] = float(until) if isinstance(until, (int, float)) else None
    earlier = sorted(day for day in ends if day < today)
    if not earlier:
        return None
    end = ends[earlier[-1]]
    if end is None:
        return None
    return end if now - WINDOW_MAX_DAYS * 86400 <= end < now else None


def read_writes(night: Night, vault: Path, since: Optional[float] = None) -> None:
    """The write meter since the last note's window ended, or over the last
    24 hours (task 190): what the vault wrote, by class, against the card
    budget."""
    try:
        night.writes = write_meter.measure(vault, since=since, until=night.now)
    except RuntimeError as exc:
        night.writes_missing = str(exc)


def writes_line(night: Night) -> list:
    """One line: the new cards against the budget, the derived pages that
    were rewritten with only dates or order moved, and enrichment in project
    docs. A warning rides on the line itself, so drift shows the morning it
    starts."""
    if night.writes is not None:
        hours = (night.writes["until"] - night.writes["since"]) / 3600
        span = "the last 24 hours" if abs(hours - 24) < 0.05 else f"the last {hours:.1f} hours"
        return [f"- **Writes, {span}:** {write_meter.describe(night.writes)}"]
    if night.writes_missing:
        return [f"- Writes not measured ({night.writes_missing})"]
    return []


def read_size(night: Night, vault: Path) -> None:
    """The vault's notes by area, against a day and a week before (task 199)."""
    try:
        night.size = vault_size.measure(vault, now=night.now)
    except RuntimeError as exc:
        night.size_missing = str(exc)


def size_line(night: Night) -> list:
    """One line: the notes in each area and the change since yesterday. Fast
    growth puts a warning on the line, as the write meter does."""
    if night.size is not None:
        return [f"- **Vault size:** {vault_size.describe(night.size)}"]
    if night.size_missing:
        return [f"- Vault size not measured ({night.size_missing})"]
    return []


def lessons_line(night: Night) -> list:
    """One line for the lesson compile: new and augmented lessons per
    project, the night's spend against its cap, how many of the night's
    writes the plain-English check flagged, the slices still waiting, a
    warning naming any slice the night dropped unread, one giving the reason
    when the night's Antigravity digests failed, one naming any card an
    addition corrected whose title and main text still say the old thing, and
    the notes a correction or a release made the night rewrite."""
    r = night.lessons
    if r is None:
        if night.lessons_last is None:
            return []
        last = datetime.fromtimestamp(night.lessons_last).strftime("%Y-%m-%d %H:%M")
        return [f"- **Lessons:** the compile did not run last night; it last ran {last}"]
    per = []
    for p in r.get("projects") or []:
        bits = [f"{len(p[k])} {k}" for k in ("new", "augmented") if p.get(k)]
        if p.get("error"):
            bits.append(f"failed ({str(p['error'])[:80]})")
        per.append(f"{p.get('project')} " + (", ".join(bits) or "nothing kept"))
    parts = [" · ".join(per) or "nothing new to compile"]
    cap = r.get("night_cap_usd")
    share = r.get("ledger_cap_usd")
    if r.get("claude_mode") == "quota" and share is not None:
        parts.append(f"${float(r.get('spent') or 0):,.2f} of tonight's ${float(share):,.2f} share of the Claude week")
    else:
        parts.append(f"${float(r.get('spent') or 0):,.2f}" + (f" of the ${float(cap):,.2f} cap" if cap else ""))
    # A record from before the check carries no count: say nothing rather
    # than a count of zero that was never measured.
    checked = [p for p in r.get("projects") or [] if "unplain" in p]
    writes = sum(len(p.get("new") or []) + len(p.get("augmented") or []) for p in checked)
    if writes:
        flagged = sum(len(p["unplain"] or []) for p in checked)
        parts.append(f"the plain-English check flagged {flagged} of {writes} write(s)")
    waiting = r.get("pending") or {}
    if waiting:
        parts.append(f"{sum(waiting.values())} slice(s) waiting ("
                     + ", ".join(f"{p} {n}" for p, n in sorted(waiting.items())) + ")")
    line = "- **Lessons:** " + " — ".join(parts)
    if r.get("agy_error"):
        line += f" — ⚠ Antigravity digests failed: {str(r['agy_error'])[:200]}"
    dropped = r.get("dropped") or []
    if dropped:
        line += " — ⚠ dropped " + _first(dropped, lambda d: (
            f"{d.get('project')} {str(d.get('session'))[:8]} ({d.get('why')})"))
    corrected = [rel for p in r.get("projects") or [] for rel in p.get("corrected") or []]
    if corrected:
        line += " — ⚠ corrected, so rewrite the card: " + _first(
            corrected, lambda rel: f"[[{Path(str(rel)).stem}]]")
    return [line] + rewritten_lines(r)


def rewritten_lines(r: dict) -> list:
    """The notes whose own sentences the night changed, and why, since a pass
    that edits what a note says must say so the next morning. Then the notes a
    release may have made untrue that it could not change, which are yours to
    look at, and the checks that did not finish."""
    releases = [c for c in r.get("releases") or [] if isinstance(c, dict)]
    rows = [(n, "") for p in r.get("projects") or [] for n in p.get("rewritten") or []]
    rows += [(n, str(c.get("repo") or "").rsplit("/", 1)[-1]) for c in releases for n in c.get("rewritten") or []]
    out = []
    if rows:
        out.append(f"- **Notes brought up to date:** {len(rows)}")
        out += [f"  - [[{Path(str(n.get('note'))).stem}]]" + (f" ({repo} release)" if repo else "")
                + f": {' '.join(str(n.get('why') or '').split())}" for n, repo in rows]
    refused = [(n, c) for c in releases for n in c.get("refused") or []]
    if refused:
        out.append("- ⚠ A release may have made these notes untrue, and the night could not change them: " + _first(
            refused, lambda r: f"[[{Path(str(r[0].get('note'))).stem}]]"
                               f" ({' '.join(str(r[0].get('why') or r[0].get('refused') or '').split())})"))
    waiting = sorted({str(c.get("repo")) for c in releases if c.get("waiting")})
    if waiting:
        out.append("- Release notes left for the next night, since today's money for them is used: " + ", ".join(waiting))
    failed = [c for c in releases if c.get("error")]
    if failed:
        out.append("- ⚠ Notes not checked against the latest releases: " + _first(
            failed, lambda c: f"{c.get('repo') or 'every project'} ({str(c['error'])[:120]})"))
    return out


def _tier_added(runs: list) -> dict:
    """What the line counts, per tier: the tokens a call added — input, cache
    writes, output — and not the cached prefix it re-read (the operator's
    ruling, 2026-09-11). Every call re-reads the same ~37,000 tokens of Claude
    Code's own baseline; counted, that constant was most of every card."""
    out: dict = {}
    for r in runs:
        for tier, u in (r.get("usage") or {}).items():
            if not isinstance(u, dict):
                continue
            n = sum(int(u.get(k) or 0) for k in (
                "input_tokens", "cache_creation_input_tokens", "output_tokens"))
            out[tier] = out.get(tier, 0) + n
    return out


def _by_job(runs: list) -> dict:
    """What each tier-table job spent across these runs.

    Read from each run's own `by_job` block, which the meter fills from the
    route the tier table chose. A run written before that block existed
    contributes nothing here and still counts in the totals — the per-job lines
    are a finer reading of the same spend, not a second accounting of it.
    """
    out: dict = {}
    for r in runs:
        for job, u in (r.get("by_job") or {}).items():
            if not isinstance(u, dict):
                continue
            added = sum(int(u.get(k) or 0) for k in (
                "input_tokens", "cache_creation_input_tokens", "output_tokens"))
            cur = out.setdefault(job, {"tokens": 0, "calls": 0, "cost": 0.0})
            cur["tokens"] += added
            cur["calls"] += int(u.get("calls") or 0)
            # `total_cost_usd`, the key `enrich.Usage` writes; this read
            # `cost_usd` until 2026-09-30 and printed $0.00 on every line.
            cur["cost"] += float(u.get("total_cost_usd") or 0)
    return out


def per_job(night: Night) -> list:
    """A line for each job that spent last night, in the table's own order.

    The design's ask (session 4's second loose end): "per-job lines for
    enrichment deep, enrichment light, and crystallize, alongside nightly and
    seven-day totals". The cadence re-audit for the weekly phase reads its line
    after three runs, and a single total cannot answer what that phase costs
    while the batch is spending on the same nights.
    """
    by = _by_job(night.tonight_runs)
    for job, u in _by_job(night.crystallize_tonight + night.restated_tonight + night.idea_judge_tonight).items():
        cur = by.setdefault(job, {"tokens": 0, "calls": 0, "cost": 0.0})
        cur["tokens"] += u["tokens"]
        cur["calls"] += u["calls"]
        cur["cost"] += u["cost"]
    if not by:
        return []
    order = list(JOB_NAMES) + sorted(k for k in by if k not in JOB_NAMES)
    lines = []
    for job in order:
        u = by.get(job)
        if not u:
            continue
        lines.append(f"  - {JOB_NAMES.get(job, job)}: {u['tokens']:,} tokens · "
                     f"{u['calls']} call(s) · ${u['cost']:,.2f}")
    return lines


def quota_lines(night: Night) -> list:
    """The dreaming run's share of each weekly quota, last night and over seven
    days, against the budget (task 227). The Claude figure is an estimate until
    the status line has seen the week move across a night, and there is none
    while fixed dollar limits hold Claude (`dreaming.claude_share` off); a quota the run has
    not used this week is left out (the Claude week is shown once it is priced,
    even at zero)."""
    q = night.quota
    if not q:
        return []
    budget = float(q.get("budget_pct") or dreaming_budget.DEFAULT_PCT)
    out = []
    for quota in dreaming_budget.QUOTAS:
        w = (q.get("week") or {}).get(quota) or {}
        label = dreaming_budget.LABELS[quota]
        week, last = w.get("pct"), w.get("night_pct")
        if quota == dreaming_budget.CLAUDE:
            if q.get("mode") != "quota":
                spent = float(q.get("night_spent_usd") or 0)
                if not spent or not q.get("claude_share"):
                    continue
                out.append(f"- Dreaming's Claude share: not priced yet (the status line has not recorded "
                           f"enough weekly snapshots), so the dollar limits apply; ${spent:,.2f} last night")
                continue
            mark = " (estimate until the status line sees it)" if w.get("estimated") else ""
            out.append(f"- Dreaming's {label} share: {last or 0:.1f}% last night · "
                       f"{week or 0:.1f}% of the {budget:g}% budget over 7 days{mark}")
        elif (week or 0) > 0 or (last or 0) > 0:
            out.append(f"- Dreaming's {label} share: {last or 0:.2f}% last night · "
                       f"{week or 0:.2f}% of the {budget:g}% budget over 7 days")
    return out


# The spend ledger's name for a memory-daemon call: `agentmd <job>` (task 229).
DAEMON_CHECK = "agentmd "


def ledger_line(night: Night) -> list:
    """The spend ledger's night in one line, the daemon's share split out (task 229).

    Everything the nightly run spent on Claude is booked in the ledger: the
    checks, the lesson compile, the field brief, and since task 229 the memory
    daemon's jobs, each under `agentmd <job>`. In quota mode the night's cap is
    its share of the Claude week, and the line names it.
    """
    n = night.ledger_night
    if not isinstance(n, dict):
        return []
    by = n.get("by_check") or {}
    spent = float(n.get("spent_usd") or 0)
    if not spent and not by:
        return []
    daemon = {k[len(DAEMON_CHECK):]: float(v or 0) for k, v in by.items() if k.startswith(DAEMON_CHECK)}
    line = f"- The spend ledger, last night: ${spent:,.2f}"
    if (night.quota or {}).get("mode") == "quota" and n.get("cap_usd") is not None:
        line += f" of the night's ${float(n['cap_usd']):,.2f} share of the Claude week"
    if daemon:
        share = sum(daemon.values())
        jobs = " · ".join(f"{JOB_NAMES.get(j, j)} ${u:,.2f}" for j, u in sorted(daemon.items()))
        line += (f" · the memory daemon ${share:,.2f} ({jobs}) · everything else "
                 f"${max(0.0, spent - share):,.2f}")
    else:
        line += " · none of it the memory daemon's"
    stops = [s for s in (n.get("stops") or {}).values()
             if isinstance(s, dict) and str(s.get("check", "")).startswith(DAEMON_CHECK)]
    if stops:
        times = sum(int(s.get("times") or 0) for s in stops)
        line += f" · the budget deferred the daemon {times} time(s)"
    return [line]


def spend(night: Night) -> list:
    lines = []
    runs = night.tonight_runs
    if runs:
        added = _tier_added(runs)
        against = " · ".join(
            f"{tier} {n:,} of {OPERATOR_LINES[tier]:,}" if tier in OPERATOR_LINES else f"{tier} {n:,}"
            for tier, n in sorted(added.items()))
        calls = _sum(runs, "model_calls")
        cost = sum(float(r.get("total_cost_usd") or 0) for r in runs)
        lines.append(f"- Last night: {sum(added.values()):,} tokens against the line"
                     + (f" ({against})" if against else "")
                     + f" · {_sum(runs, 'tokens'):,} processed"
                     + f" · {calls} calls of the {CALL_GUARD}-call guard · ${cost:,.2f}")
    lines += per_job(night)
    if night.crystallize_tonight:
        cryst = night.crystallize_tonight
        wrote = sum(len(r.get("lessons") or []) for r in cryst)
        cost = sum(float(r.get("total_cost_usd") or 0) for r in cryst)
        lines.append(f"- The weekly phase: {wrote} lesson(s) from "
                     f"{_sum(cryst, 'clusters')} recurrence(s) over the bar · "
                     f"{_sum(cryst, 'model_calls')} call(s) · ${cost:,.2f}")
    week = night.week_runs + night.crystallize_week
    if week:
        cost = sum(float(r.get("total_cost_usd") or 0) for r in week)
        lines.append(f"- Seven days: {sum(_tier_added(week).values()):,} tokens against "
                     f"the line · {_sum(night.week_runs, 'tokens'):,} processed across "
                     f"{len(week)} run(s) · ${cost:,.2f}")
    lines += ledger_line(night)
    lines += quota_lines(night)
    if night.sessions and (night.sessions[0] > 0 or night.sessions[1] > 0):
        lines.append(f"- Sessions, the last day: ${night.sessions[0]:,.2f} across "
                     f"{night.sessions[1]} event(s)")
        lines += night.price_notes
    return lines


def headline(night: Night, needs: list) -> str:
    """The note's first section in one line — what the session brief shows."""
    parts = []
    if night.tonight_runs:
        runs = night.tonight_runs
        judged = (f"enrichment judged {_sum(runs, 'notes_sent')} "
                  f"({_verdicts(runs, 'filed_active')} active, "
                  f"{_verdicts(runs, 'sank')} sank)")
        # The standing refusals ride on the headline rather than only in the
        # body, because a set that grows quietly is the failure this number was
        # added to prevent, and the headline is the line that gets read.
        standing = int(runs[-1].get("refusals_open") or 0)
        if standing:
            judged += f", {standing} refused"
        parts.append(judged)
    elif "enrich-nightly" in night.reasons:
        parts.append(f"enrichment did not run ({night.reasons['enrich-nightly']})")
    if night.binary_tonight:
        parts.append(f"the binary {night.binary.get('outcome', 'ran')}")
    if night.python is not None:
        if night.python.get("storage_rules_ok") is False:
            parts.append("filing is halted")
        else:
            parts.append(f"{night.python.get('possible_twins', 0)} possible twin(s)")
    behind = dreaming_behind(night)
    if behind:
        waiting = int(night.backlog[-1].get("waiting") or 0)
        parts.append(f"dreaming is falling behind ({waiting} waiting)")
    # The job itself stays green on such a night, so this is where it is said.
    if night.agy_failed_nights:
        n = night.agy_failed_nights
        parts.append(f"Antigravity digests failed {n} night{'s' if n != 1 else ''}")
    # A model's audit moves up here from day 5, and says overdue after day 7.
    for r in night.model_releases:
        if r["headline"]:
            rel = r["release"]
            parts.append(f"{rel['name']} re-audit {'overdue' if r['overdue'] else 'due ' + rel['due']}")
    n = sum(1 for line in needs if not line.startswith("- The full lists"))
    parts.append(f"{n} list(s) need you" if n else "nothing needs you")
    return " · ".join(parts)


def render(night: Night, *, vault: Path) -> tuple:
    """(the note's text, its headline)."""
    stamp = datetime.fromtimestamp(night.now).strftime("%Y-%m-%d")
    ran, needs, money = what_ran(night), needs_you(night), spend(night)
    corpus = corpus_line(night) + writes_line(night) + size_line(night) + lessons_line(night)
    head = headline(night, needs)
    out = [
        "---",
        f"title: Morning {stamp}",
        "kind: report",
        f"date: {stamp}",
        # JSON-quoted, which is a valid YAML double-quoted scalar whatever the
        # line holds.
        f"headline: {json.dumps(head, ensure_ascii=False)}",
        "generated_by: morning_note.py",
        # Where this note's write window ended: the next note's starts here.
        *([f"window_until: {night.writes['until']}"] if night.writes is not None else []),
        "---",
        "",
        f"# Morning — {stamp}",
        "",
    ]
    for title, body in (("What ran", ran), ("What needs you", needs),
                        ("The corpus", corpus), ("Spend", money)):
        if body:
            out += [f"## {title}", ""] + body + [""]
    if not (ran or needs or money):
        out += ["Nothing ran last night and nothing needs you.", ""]
    out += ["---", "",
            f"Written {datetime.fromtimestamp(night.now, tz=timezone.utc).strftime('%Y-%m-%d %H:%M')}Z "
            f"from `{vault}`.", ""]
    return "\n".join(out), head


def build(vault: Path, *, now: Optional[float] = None, rel: Path = None,
          engine_dir: Path = None, runner_dir: Path = None, rollup: Path = None,
          ask: Ask = None, watch_dir: Path = None) -> tuple:
    """Gather, render and write the note's one page and the morning's row in
    the history. Returns (page, history, headline)."""
    vault = Path(vault)
    now = now if now is not None else datetime.now(timezone.utc).timestamp()
    out_dir = vault / (rel if rel is not None else DIAGNOSTICS_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    night = gather(
        vault, now=now,
        engine_dir=Path(engine_dir) if engine_dir is not None else engine_state.engine_state_dir(),
        runner_dir=Path(runner_dir) if runner_dir is not None else default_runner_state(),
        rollup=Path(rollup) if rollup is not None else DEFAULT_ROLLUP,
        out_dir=out_dir, ask=ask or corpus_scorecard._agentmd,
        # Beside a runner that was named, as in a test, there is no watcher to read.
        watch_dir=watch_dir if watch_dir is not None or runner_dir is not None else default_watch_dir())
    text, head = render(night, vault=vault)
    stable = out_dir / STABLE_NAME
    stable.write_text(text, encoding="utf-8")
    fields = {"headline": head, "body": text}
    if night.writes is not None:
        # Where this morning's write window ended: the next morning's starts here.
        fields["window_until"] = night.writes["until"]
    report_history.record(out_dir, HISTORY_REPORT,
                          datetime.fromtimestamp(now).strftime("%Y-%m-%d"), fields,
                          now=datetime.fromtimestamp(now, tz=timezone.utc))
    return stable, report_history.history_path(out_dir), head


def backfill_history(out_dir: Path) -> tuple:
    """Copy the dated morning notes on disk into the history. Returns
    (rows added, notes read). The notes are read and never changed, and a day
    the history already has is left as it is."""
    out_dir = Path(out_dir)
    have = {r["date"] for r in report_history.read_rows(out_dir, HISTORY_REPORT)}
    added = read = 0
    for note in sorted(out_dir.glob(DATED_GLOB)):
        try:
            text = note.read_text(encoding="utf-8")
        except OSError:
            continue
        read += 1
        if note.stem in have:
            continue
        head = text.split("\n---", 1)[0]
        fields = {"body": text, "backfilled_from": note.name}
        m = re.search(r"^headline: (.+)$", head, re.M)
        if m:
            try:
                fields["headline"] = json.loads(m.group(1))
            except json.JSONDecodeError:
                fields["headline"] = m.group(1).strip()
        m = re.search(r"^window_until: (\d+)$", head, re.M)
        if m:
            fields["window_until"] = int(m.group(1))
        m = re.search(r"^Written (\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})Z", text, re.M)
        fields["at"] = f"{m.group(1)}T{m.group(2)}:00Z" if m else f"{note.stem}T00:00:00Z"
        report_history.record(out_dir, HISTORY_REPORT, note.stem, fields, keep_existing=True)
        added += 1
    return added, read


def main(argv: list = None) -> int:
    ap = argparse.ArgumentParser(description="Write the morning note.")
    ap.add_argument("--vault-path", default=None, help="the memory root (overrides MEMORY_ROOT)")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    vault = args.vault_path or (os.environ.get("MEMORY_ROOT") or os.environ.get("MEMORY_VAULT_PATH")) or corpus_scorecard.memory_root_from_daemon()
    if not vault:
        print("morning-note: no memory root. Set $MEMORY_ROOT, or start the daemon "
              "so it can say which vault it is serving.", file=sys.stderr)
        return 2
    # Always the memory root's diagnostics/morning: the session brief and the
    # email read that path without asking the daemon, so the note is written
    # where they look rather than wherever a configured space would put it.
    stable, history, head = build(Path(vault))
    print(f"morning-note: wrote {stable} and its row in {history.name} — {head}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
