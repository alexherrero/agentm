#!/usr/bin/env python3
"""crickets_row.py — the proof page's "crickets" row, from records already kept.

The question the row answers: **on the last full day, did crickets run, and did
its machinery hold?** It reads three records and makes no model call:

  * **Hooks**, from Claude Code's own transcripts. Claude Code writes down every
    hook that failed or printed something, and every hook at the end of a turn.
    *Runs* is what it recorded: a hook before a tool call that allowed the call
    and printed nothing leaves no record, so runs is a floor. *Failed* is a hook
    that broke or ran out of time. *Refused* is a hook that said no, which is a
    guard doing its job.
  * **Done-checks and review findings**, from the loop records that crickets'
    `loop_record.py` keeps beside each task and in a repo's `.harness/`. A round
    carries no time of its own, only the record does, so a record counts whole
    on the day it was last written to.
  * **The machinery doctor**, from the result its daily job keeps
    (`machinery_doctor.py --record`). Nothing kept that result before this row.

The hook counts take in every hook in the day's sessions, agentm's and the
machine's own beside crickets'. The desktop app records a hook as "command hook
3", with no name, so they can't be told apart. Whether crickets was used at all
is read from the hooks that do name themselves, and from the loop records.

The row reads one of three states, checked in this order:

  * **FAILED**, when a record of the day can't be read. Its counts are then left
    out, never shown as zero.
  * **STALE**, when nothing shows crickets was used that day.
  * **FAILED**, when a hook failed or the doctor found a failure. A refusal, a
    done-check that asked for more work and a review finding are counted, and
    fail nothing: each is crickets working.
  * **STALE**, when the doctor's last result is missing or over 36 hours old.
  * **PROVEN** otherwise.

    crickets_row.py                    # yesterday, one line
    crickets_row.py --day 2026-12-22   # another day, against the doctor's last result
    crickets_row.py --json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import cross_review_rate  # noqa: E402
import dreaming_budget  # noqa: E402
import vault_layout  # noqa: E402

ROW = "crickets"
PROVEN, FAILED, STALE = "PROVEN", "FAILED", "STALE"

# Where the machinery doctor's daily job keeps its result, under the runner's state.
DOCTOR_RECORD = ("machinery-doctor", "latest.json")
DOCTOR_STATUSES = ("OK", "WARN", "FAIL", "UNVERIFIED")
# A daily job, with room for a morning the machine slept through.
DOCTOR_MAX_AGE = 36 * 3600
# How far back a day with no use looks for the last one that had some.
LOOK_BACK_DAYS = 7
# A transcript written to this recently may still be mid-line.
SETTLE_SECONDS = 600
MAX_COUNT = 1_000_000
# The classes `loop_record.py` sorts a finding into.
FINDING_CLASSES = ("real", "tradeoff", "misread", "noise")
# Where the config names a vault (the second is the older spelling).
VAULT_KEYS = ("plugins.obsidian-vault.vault_path", "vault_path")

# crickets' own hooks, by the folder each lives in. `harness-context-session-start`
# is left out: agentm ships one of the same name.
CRICKETS_HOOKS = ("kill-switch", "push-guard", "coauthor-guard", "commit-on-stop",
                  "conflict-merger-session-start", "session-cost-capture")
_NAMED = re.compile(r"/hooks/(?:%s)/" % "|".join(CRICKETS_HOOKS))
# What a crickets hook opens its own log line with, where the command has no name.
_SIGNED = re.compile(r"\[(?:%s|developer-safety)\]" % "|".join(CRICKETS_HOOKS))
_MASKED = re.compile(r"command hook(?: \d+)?")
_LABEL = re.compile(r"/hooks/([\w-]+)| hook ([\w-]+)\s*$")
# How Claude Code opens the result of a tool call that a hook stopped.
_REFUSED = re.compile(r"\w+:\S+ hook error\b")
_STAMP = re.compile(rb'"timestamp":\s*"([^"]{10,40})"')
# The only lines worth parsing hold one of these.
_MARKS = (b'"hook_', b"stop_hook_summary", b"hook error")
_FAILED_TYPES = ("hook_non_blocking_error", "hook_error_during_execution", "hook_cancelled")
_RUN_TYPES = ("hook_success", "hook_blocking_error") + _FAILED_TYPES
_UNREADABLE = (OSError, ValueError, RecursionError)

# Failed hooks are also counted under names from these two lists, and "other",
# for a reader that may hold no text: a record can put anything in either field.
EVENTS = {"SessionStart": "session_start", "UserPromptSubmit": "user_prompt_submit", "PreToolUse": "pre_tool_use",
          "PostToolUse": "post_tool_use", "Stop": "stop", "SubagentStop": "subagent_stop", "PreCompact": "pre_compact",
          "SessionEnd": "session_end"}
EXITS = {1: "1", 2: "2", 126: "126", 127: "127"}
NOT_STARTED, OUT_OF_TIME, OTHER = "not_started", "out_of_time", "other"


def _day_start(day: date) -> float:
    return datetime(day.year, day.month, day.day).timestamp()


def _epoch(stamp) -> Optional[float]:
    if not isinstance(stamp, str):
        return None
    try:
        at = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        return at.timestamp() if at.tzinfo else None
    except (ValueError, OverflowError, OSError):
        return None


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _list(v) -> list:
    return v if isinstance(v, list) else []


# ── hooks, from the transcripts ──────────────────────────────────────────────

def _label(command) -> str:
    """A hook's name with no path in it: its folder, `agentmd hook <name>`'s
    name, or the number the desktop app gives in place of either."""
    text = str(command or "")
    if _MASKED.fullmatch(text):
        return text
    m = _LABEL.search(text)
    return (m.group(1) or m.group(2)) if m else "a hook with no name"


class _Hooks:
    """What the transcripts say about hooks in one stretch of time."""

    def __init__(self) -> None:
        self.runs = 0                 # outside the end of a turn
        self.stops = {}               # end of turn -> hooks its summary lists
        self.stop_records = Counter()  # end of turn -> hooks recorded one by one
        self.failures = Counter()
        self.by_event, self.by_exit = Counter(), Counter()
        self.refused = set()
        self.used_days = set()        # days a crickets hook was seen
        self.unreadable = 0

    def attachment(self, a: dict, day: date) -> None:
        kind, event, command = a.get("type"), a.get("hookEvent"), a.get("command")
        if kind not in _RUN_TYPES:
            return
        if _NAMED.search(str(command or "")) or _SIGNED.match(str(a.get("stderr") or "").lstrip()):
            self.used_days.add(day)
        if event == "Stop":
            self.stop_records[a.get("toolUseID")] += 1
        else:
            self.runs += 1
        if kind == "hook_blocking_error":
            self.refused.add(a.get("toolUseID"))
        elif kind == "hook_non_blocking_error":
            code = a.get("exitCode")
            known = isinstance(code, int) and not isinstance(code, bool)
            self._failed(command, event, f"exit {code}", EXITS.get(code, OTHER) if known else OTHER)
        elif kind == "hook_error_during_execution":
            self._failed(command, event, "did not run", NOT_STARTED)
        elif kind == "hook_cancelled" and a.get("timedOut"):
            self._failed(command, event, "out of time", OUT_OF_TIME)

    def _failed(self, command, event, how: str, code: str) -> None:
        self.failures[f"{_label(command)} at {event}, {how}"] += 1
        self.by_event[EVENTS.get(event, OTHER) if isinstance(event, str) else OTHER] += 1
        self.by_exit[code] += 1

    def summary(self, r: dict, day: date) -> None:
        """The end of a turn lists every hook it ran, silent ones too. The app's
        own callbacks are in the list and are not hooks anyone installed."""
        infos = r.get("hookInfos")
        if not isinstance(infos, list) or r.get("hookCount", len(infos)) != len(infos):
            self.unreadable += 1
            return
        commands = [str(_dict(h).get("command") or "") for h in infos]
        self.stops[r.get("toolUseID")] = sum(1 for c in commands if c != "callback")
        if any(_NAMED.search(c) for c in commands):
            self.used_days.add(day)

    def tool_results(self, r: dict) -> None:
        for block in _list(_dict(r.get("message")).get("content")):
            block = _dict(block)
            if block.get("type") != "tool_result" or not block.get("is_error"):
                continue
            text = block.get("content")
            if isinstance(text, list):
                text = " ".join(str(_dict(part).get("text") or "") for part in text)
            if _REFUSED.match(str(text or "")) and block.get("tool_use_id") not in self.refused:
                self.refused.add(block.get("tool_use_id"))
                self.runs += 1  # a hook that stops a call leaves only this

    def counts(self) -> dict:
        stops = sum(self.stops.values()) + sum(
            n for turn, n in self.stop_records.items() if turn not in self.stops)
        failed = sum(self.failures.values())
        # A summary can leave out a hook that has a record of its own. One that
        # failed did run.
        return {"runs": max(self.runs + stops, failed), "failed": failed,
                "refused": len(self.refused), "failures": dict(self.failures.most_common()),
                "by_event": dict(self.by_event.most_common()), "by_exit": dict(self.by_exit.most_common())}


def _transcripts(root: Path, since: float, bad: list) -> Iterable[tuple]:
    """Every transcript written to at or after `since`, with when that was. An
    older one can't hold a record of the day, and is not opened. No folder at all
    is a fault, not a day with no hooks."""
    for folder, _dirs, names in os.walk(root, onerror=lambda exc: bad.append(exc)):
        for name in names:
            if not name.endswith(".jsonl"):
                continue
            p = Path(folder) / name
            try:
                written = p.stat().st_mtime
            except FileNotFoundError:
                continue
            except OSError as exc:
                bad.append(exc)
                continue
            if written >= since:
                yield p, written


def read_hooks(root: Path, start: float, end: float, now: float) -> _Hooks:
    """The hooks recorded from `start` up to `end`."""
    got = _Hooks()
    _read_into(root, start, end, now, lambda at: got, lambda written: (got,))
    return got


def hooks_by_day(root: Path, days: Iterable[date], now: float) -> dict:
    """Each of these days as `read_hooks` would read it, from one pass over the
    transcripts: a busy fortnight is gigabytes, and most of them span days."""
    got = {d: _Hooks() for d in days}
    if got:
        starts = {d: _day_start(d) for d in got}
        _read_into(root, min(starts.values()), _day_start(max(got) + timedelta(days=1)), now,
                   lambda at: got.get(date.fromtimestamp(at)),
                   lambda written: [h for d, h in got.items() if starts[d] <= written])
    return got


def _read_into(root: Path, start: float, end: float, now: float, holder, holders) -> None:
    """Read every hook recorded from `start` up to `end` into what `holder` gives
    for its time, None to leave it out. A fault that can't say its own time goes
    to all that `holders` gives for the file's: any of those days may be short.
    A resumed session copies records into a new file under their old ids, so an
    id counts once."""
    seen, bad = set(), []

    def broken(line: bytes, written: float) -> None:
        # A torn line that still shows another day's time is not this day's.
        m = _STAMP.search(line)
        at = _epoch(m.group(1).decode("ascii", "replace")) if m else None
        if at is None:
            for h in holders(written):
                h.unreadable += 1
        elif start <= at < end and holder(at) is not None:
            holder(at).unreadable += 1

    for path, written in _transcripts(root, start, bad):
        try:
            with path.open("rb") as f:
                for line in f:
                    body = line.rstrip()
                    if not body:
                        continue
                    if not (body.startswith(b"{") and body.endswith(b"}")):
                        writing = not line.endswith(b"\n") and now - path.stat().st_mtime < SETTLE_SECONDS
                        if not writing:
                            broken(line, written)
                        continue
                    if not any(mark in body for mark in _MARKS):
                        continue
                    try:
                        r = _dict(json.loads(body))
                    except _UNREADABLE:
                        broken(line, written)
                        continue
                    at = _epoch(r.get("timestamp"))
                    if at is None and (r.get("subtype") == "stop_hook_summary"
                                       or _dict(r.get("attachment")).get("type") in _RUN_TYPES):
                        broken(line, written)  # a hook's record that can't say when it ran
                    if at is None or not start <= at < end:
                        continue
                    got = holder(at)
                    if got is None:
                        continue
                    try:
                        uid = r.get("uuid")
                        if uid is not None:
                            if uid in seen:
                                continue
                            seen.add(uid)
                        day = date.fromtimestamp(at)
                        if r.get("type") == "attachment":
                            got.attachment(_dict(r.get("attachment")), day)
                        elif r.get("subtype") == "stop_hook_summary":
                            got.summary(r, day)
                        elif r.get("type") == "user":
                            got.tool_results(r)
                    except TypeError:  # a list where an id belongs
                        got.unreadable += 1
        except FileNotFoundError:
            continue
        except OSError:
            for h in holders(written):
                h.unreadable += 1
    for h in holders(float("inf")):
        h.unreadable += len(bad)


# ── done-checks and findings, from the loop records ──────────────────────────

def _names(folder: Path, bad: list) -> list:
    try:
        return sorted(folder.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return []
    except OSError as exc:
        bad.append(exc)
        return []


def _projects_dir(bad: list) -> Optional[Path]:
    """The vault's projects folder. None is a fault when the machine has a vault
    and it can't be found: its loop records exist and weren't read."""
    root = vault_layout.env_memory_root()
    if root is None:
        import corpus_scorecard
        raw = corpus_scorecard.memory_root_from_daemon()
        root = Path(raw) if raw else None
    if root is None:
        prefix = Path(os.environ.get("AGENTM_INSTALL_PREFIX") or (Path.home() / ".claude"))
        try:
            config = _dict(json.loads((prefix / ".agentm-config.json").read_text(encoding="utf-8")))
        except FileNotFoundError:
            return None
        except _UNREADABLE as exc:
            bad.append(exc)
            return None
        if any(config.get(k) for k in VAULT_KEYS):
            bad.append(FileNotFoundError("the vault"))
        return None
    found = next((p for p in vault_layout.projects_dir_candidates(root) if p.is_dir()), None)
    if found is None:
        bad.append(FileNotFoundError("the vault's projects folder"))
    return found


def _repos(bad: list) -> list:
    """The registered repos. A registry that can't be read is a fault; a repo it
    lists that is no longer there has no records to read."""
    path = cross_review_rate.engine_state.engine_state_dir() / "repos.json"
    try:
        json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except _UNREADABLE as exc:
        bad.append(exc)
        return []
    return [root for _slug, root in cross_review_rate.registry_repos()]


def loop_files(projects: Optional[Path], repos: Iterable[Path], bad: list) -> list:
    """Every loop record: beside each task in the vault, open or completed, and
    in the `.harness/` of each registered repo and its worktrees."""
    folders = []
    for project in _names(projects, bad) if projects else []:
        for tasks in (project / "tasks", project / "completed" / "tasks"):
            folders += _names(tasks, bad)
    for repo in repos:
        for tree in [Path(repo)] + _names(Path(repo) / ".claude" / "worktrees", bad):
            folders.append(tree / ".harness")
    found = {p.resolve() for folder in folders for p in _names(folder, bad)
             if p.name.startswith("loop-") and p.suffix == ".json"}
    return sorted(found)


def _count_loop(rec: dict) -> Optional[Counter]:
    """One record's counts, or None when it isn't shaped like a loop record. A
    done-check round with no real finding is a pass."""
    out = Counter()
    if not isinstance(rec.get("passes"), list):
        return None
    for p in rec["passes"]:
        if not isinstance(p, dict) or not isinstance(p.get("rounds"), list):
            return None
        for r in p["rounds"]:
            if not isinstance(r, dict) or not isinstance(r.get("findings"), list):
                return None
            classes = [_dict(f).get("class") for f in r["findings"]]
            if any(c not in FINDING_CLASSES for c in classes):
                return None
            real = classes.count("real")
            if p.get("name") == "done-check":
                out["needs_work" if real else "passed"] += 1
            else:
                out["findings"] += len(classes)
                out["real"] += real
    return out


def read_loops(files: Iterable[Path], start: float, end: float) -> tuple:
    """`(counts, days with a record, unreadable)` for the records last written
    to from `start` up to `end`. A record says when that was; one that can't be
    read, or was kept by crickets before 2.7.0, which wrote no time, goes by its
    file's."""
    total, days, unreadable = Counter(records=0, passed=0, needs_work=0, findings=0, real=0), set(), 0
    for path in files:
        try:
            mtime = path.stat().st_mtime
        except FileNotFoundError:
            continue
        except OSError:
            unreadable += 1
            continue
        if mtime < start:
            continue
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except _UNREADABLE:
            rec = None
        got = _count_loop(rec) if isinstance(rec, dict) else None
        at = None
        if got is not None:
            at = _epoch(rec["updated"]) if "updated" in rec else mtime
        if at is None:
            unreadable += mtime < end
            continue
        if start <= at < end:
            total.update(got, records=1)
            days.add(date.fromtimestamp(at))
    return {k: total[k] for k in ("records", "passed", "needs_work", "findings", "real")}, days, unreadable


# ── the machinery doctor's last result ───────────────────────────────────────

def read_doctor(path: Path, now: float) -> tuple:
    """`(result, why not)`. The result is None when there is none to use; why is
    "unreadable", "missing" or "old"."""
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, "missing"
    except _UNREADABLE:
        return None, "unreadable"
    summary, at = _dict(_dict(rec).get("summary")), _dict(rec).get("at")
    counts = {s: summary.get(s) for s in DOCTOR_STATUSES}
    whole = all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX_COUNT
                for v in counts.values())
    if (not whole or not sum(counts.values()) or isinstance(at, bool)
            or not isinstance(at, (int, float)) or not 0 < at <= now + 3600):
        return None, "unreadable"
    result = {"at": int(at), "counts": counts,
              "failing": [str(n) for n in _list(rec.get("failing"))]}
    return result, "old" if now - at > DOCTOR_MAX_AGE else None


# ── the row ──────────────────────────────────────────────────────────────────

def _transcripts_root() -> Path:
    """The rule `lesson_compile.claude_projects_root` follows."""
    return Path(os.environ.get("AGENTM_CLAUDE_PROJECTS") or Path.home() / ".claude" / "projects")


def _plural(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def row(*, now: Optional[float] = None, day: Optional[date] = None, transcripts: Optional[Path] = None,
        projects: Optional[Path] = None, repos: Optional[Iterable[Path]] = None,
        state: Optional[Path] = None) -> dict:
    """The row for `day`, by default the last full one. The folders are
    injectable for tests; left out, they are this machine's own."""
    now = time.time() if now is None else now
    day = day or date.fromtimestamp(now) - timedelta(days=1)
    start, end = _day_start(day), _day_start(day + timedelta(days=1))
    transcripts = transcripts or _transcripts_root()
    lost = []
    projects = projects or _projects_dir(lost)
    repos = _repos(lost) if repos is None else list(repos)
    state = state or dreaming_budget.runner_state_dir()

    hooks = read_hooks(transcripts, start, end, now)
    files = loop_files(projects, repos, lost)
    loops, loop_days, bad_loops = read_loops(files, start, end)
    bad_loops += len(lost)
    doctor, doctor_why = read_doctor(state.joinpath(*DOCTOR_RECORD), now)

    counts = hooks.counts()
    used = bool(hooks.used_days or loop_days)
    unreadable = {"transcripts": hooks.unreadable, "loop records": bad_loops,
                  "doctor result": int(doctor_why == "unreadable")}
    evidence = day if used else None

    if any(unreadable.values()):
        state_name = FAILED
        why = "can't be read: " + ", ".join(f"{k} ({n})" for k, n in unreadable.items() if n)
    elif not used:
        state_name = STALE
        first = _day_start(day - timedelta(days=LOOK_BACK_DAYS))
        earlier = read_hooks(transcripts, first, start, now).used_days | read_loops(files, first, start)[1]
        evidence = max(earlier, default=None)
        why = f"nothing shows crickets was used on {day}" + (
            f"; it was last used on {evidence}" if evidence else f", or in the {LOOK_BACK_DAYS} days before")
    elif counts["failed"] or (doctor and not doctor_why and doctor["counts"]["FAIL"]):
        state_name, reasons = FAILED, []
        if counts["failed"]:
            reasons.append(f"{_plural(counts['failed'], 'hook run')} failed ("
                           + "; ".join(f"{n} × {what}" for what, n in counts["failures"].items()) + ")")
        if doctor and not doctor_why and doctor["counts"]["FAIL"]:
            named = ", ".join(doctor["failing"])
            reasons.append(f"the machinery doctor found {_plural(doctor['counts']['FAIL'], 'failure')}"
                           + (f" ({named})" if named else ""))
        why = "; ".join(reasons)
    elif doctor_why:
        state_name = STALE
        why = ("the machinery doctor has kept no result; its daily job is not on" if doctor_why == "missing"
               else f"the machinery doctor last ran {datetime.fromtimestamp(doctor['at']):%Y-%m-%d %H:%M}")
    else:
        state_name, why = PROVEN, "no hook failed, and the machinery doctor found no failure"

    return {
        "row": ROW,
        "state": state_name,
        "day": day.isoformat(),
        "evidence": evidence.isoformat() if evidence else None,
        "used": used,
        "hooks": None if unreadable["transcripts"] else counts,
        "loops": None if unreadable["loop records"] else loops,
        "doctor": doctor,
        "doctor_current": doctor is not None and doctor_why is None,
        "unreadable": unreadable,
        "why": why,
    }


def numbers(r: dict) -> dict:
    """The row as numbers for the metrics pusher. A source that couldn't be
    read, or a day with no crickets use, leaves its counts out, never at zero."""
    bad = sum(r["unreadable"].values())
    out = {"crickets_unreadable_1d": bad}
    if r["used"] or not bad:
        out["crickets_used_1d"] = int(r["used"])
    if r["used"] and r["hooks"] is not None:
        out.update(hook_runs_1d=r["hooks"]["runs"], hook_failed_1d=r["hooks"]["failed"],
                   hook_refused_1d=r["hooks"]["refused"])
    if r["used"] and r["loops"] is not None:
        out.update(done_check_passed_1d=r["loops"]["passed"], done_check_needs_work_1d=r["loops"]["needs_work"],
                   review_findings_1d=r["loops"]["findings"], review_findings_real_1d=r["loops"]["real"])
    if r["doctor_current"]:
        out.update({f"doctor_{s.lower()}": n for s, n in r["doctor"]["counts"].items()})
        out["doctor_at"] = r["doctor"]["at"]
    return out


def render(r: dict) -> str:
    parts = [f"{ROW}: {r['state']} ({r['day']})"]
    if r["used"] and r["hooks"] is not None:
        h = r["hooks"]
        parts.append(f"{_plural(h['runs'], 'hook run')} recorded, {h['failed']} failed, {h['refused']} refused")
    if r["used"] and r["loops"] is not None:
        n = r["loops"]
        parts.append(f"{_plural(n['passed'] + n['needs_work'], 'done-check')}, {n['passed']} passed and "
                     f"{n['needs_work']} asked for more work; {_plural(n['findings'], 'review finding')}, "
                     f"{n['real']} real")
    if r["doctor_current"]:
        c = r["doctor"]["counts"]
        parts.append(f"machinery doctor {c['OK']} OK, {c['WARN']} WARN, {c['FAIL']} FAIL, "
                     f"{c['UNVERIFIED']} UNVERIFIED")
    why = r["why"]
    return ". ".join(parts + [why[:1].upper() + why[1:]]) + "."


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--day", type=date.fromisoformat, help="the day to read, YYYY-MM-DD (default: yesterday)")
    ap.add_argument("--json", action="store_true", help="print the row as JSON")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    r = row(day=args.day)
    print(json.dumps(r, sort_keys=True) if args.json else render(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
