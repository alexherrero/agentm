#!/usr/bin/env python3
"""weekly_email.py — one weekly summary email, read from the week's records.

The weekly email replaces the stream of separate status emails (the daily
morning email, the weekly field brief, the daemon's non-urgent alerts) with one
message a week: a stack of cards, each with a green / yellow / red pill, at
most three items, and a link to the detail. A card that is green shrinks to a
chip; only cards that are not green are drawn in full.

It reads records, never mail. Every source it summarises already writes one:
the morning notes and scorecards under the memory root, the enrichment and
lesson-compile run logs in the engine state dir, the runner's markers, the
field brief notes, project trackers, and GitHub through `gh`. A project with
tooling of its own can drop a small JSON feed (`projects/<p>/weekly-feed.json`)
that its card shows, so the email needs to know nothing about that project's
internals.

Everything personal is configuration, under `plugins.autonomy.weekly` in
`.agentm-config.json`: the link base (a web view of the vault, since mail
clients strip `obsidian://` links), the GitHub owner, which projects get a card
of their own, and an optional outside report to quote in one line (`report`:
any Markdown status page another system writes, fetched over HTTPS). Absent
the key, the email still builds, with the agent's own cards, no links and no
outside report.

The same run writes the full report to `diagnostics/weekly/<date>.md` under the
memory root (the chips link to its sections), pushes the vault so those links
resolve, and sends through `session_email`'s mail path with an HTML part.

`--urgent` is the urgent lane's daily check: it emails straight away, once,
when the `claude` login has lapsed or the daemon does not answer, and logs the
send where the weekly email reads it ("Emailed you …"). The daemon logs its
own urgent alerts to the same file.

With a mail drop configured (`mail_drop.py`), another machine sends too.
`--daily` builds the week so far, writes it over the same week's note and hands
the finished report over; Sunday's email hands over the very report it mails;
and `--urgent` hands over each new condition as well as mailing it. The daily
run owns delivery: it sends again what an earlier run could not hand over, and
it alone fails or waits because of the drop, so a drop that is away never costs
the urgent check or Sunday's email a run. The report
then leaves out the outside report and never waits for it, since the machine it
comes from reports for itself. When the drop is the only sender, nothing here
mails. With no drop configured, `--daily` does nothing and exits 0.

Never raises out of a collector: a card whose source will not read becomes a
yellow card saying so.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import claude_login  # noqa: E402
import corpus_scorecard  # noqa: E402
import engine_state  # noqa: E402
import mail_drop  # noqa: E402
import morning_note  # noqa: E402
import needs_review  # noqa: E402
import runner_pulse  # noqa: E402
import write_meter  # noqa: E402

WEEKLY_DIR = Path("diagnostics") / "weekly"
URGENT_LOG = "urgent-log.jsonl"
URGENT_STATE = "urgent-sent.json"
URGENT_DROPPED = "urgent-dropped.json"      # the same, for what the mail drop was handed
PENDING_REPORT = "mail-drop-report.json"    # a built report the drop has not taken yet
# The runner's "not ready yet" exit (scripts/runner/cycle.py NOT_READY_EXIT):
# the job stays due and runs again next cycle.
NOT_READY = 75
CONFIG_KEY = "plugins.autonomy.weekly"

OK, LOOK, ACT = "ok", "look", "act"
_RANK = {OK: 0, LOOK: 1, ACT: 2}
VERDICT = {OK: "All good", LOOK: "Needs a look", ACT: "Needs action"}

# A tracker's Next paragraph that says the operator is the one to move.
_WAITS = re.compile(r"\b(waits? (on|for)|waiting (on|for)|needs) (the operator|you)\b"
                    r"|\b(operator'?s|your) (call|say-so|ruling|decision|answer)\b", re.IGNORECASE)
_BLOCKED = re.compile(r"\bblocked\b", re.IGNORECASE)
# What a private project's card must never carry out of the vault.
_PRIVATE = re.compile(r"[$€£]\s?\d|\b\d{1,3}(,\d{3})+\b|\b\d{4,}\b|\b\d+\s?[kKmM]\b")
STALE_REPO_DAYS = 180
AGING_PR_DAYS = 14


# ── the model ────────────────────────────────────────────────────────────────

@dataclass
class Item:
    text: str
    link: Optional[str] = None
    mark: Optional[str] = None       # ok | look | act, drawn as ✓ ▲ ■
    emailed: Optional[str] = None    # "Emailed you Wed 4 Nov, 02:10"


@dataclass
class Number:
    value: str
    label: str
    link: Optional[str] = None
    status: Optional[str] = None


@dataclass
class Tile:
    name: str
    status: str
    note: str = ""
    emailed: Optional[str] = None
    link: Optional[str] = None


@dataclass
class Meter:
    label: str
    value: float
    total: float
    status: str = OK
    mark: Optional[float] = None     # last week's value, drawn as a tick
    mark_label: str = ""
    link: Optional[str] = None


@dataclass
class Card:
    slug: str
    title: str
    icon: str
    status: str = OK
    chip: str = ""                   # the one or two words a green chip carries
    items: list = field(default_factory=list)
    numbers: list = field(default_factory=list)
    tiles: list = field(default_factory=list)
    strip: Optional[list] = None     # seven night states, Monday first
    meters: list = field(default_factory=list)
    footer: Optional[tuple] = None   # (text, link)
    line: bool = False               # drawn as a single line, never a full card
    tray: bool = False               # the Needs-you action tray
    hidden: bool = False
    detail: list = field(default_factory=list)   # extra Markdown for the report

    def worsen(self, status: str) -> None:
        if _RANK[status] > _RANK[self.status]:
            self.status = status


@dataclass
class Week:
    end: datetime                    # the Sunday the email is for (local)
    start: datetime                  # the Monday before it, 00:00 local
    now: datetime
    cards: list = field(default_factory=list)
    headline: str = ""
    report_link: Optional[str] = None
    report_rel: str = ""

    @property
    def status(self) -> str:
        shown = [c.status for c in self.cards if not c.hidden]
        return max(shown, key=_RANK.get) if shown else OK


# ── configuration and links ──────────────────────────────────────────────────

def _install_prefix() -> Path:
    return Path(os.environ.get("AGENTM_INSTALL_PREFIX") or (Path.home() / ".claude"))


def load_config(install_prefix: Optional[Path] = None) -> dict:
    p = (install_prefix or _install_prefix()) / ".agentm-config.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    cfg = data.get(CONFIG_KEY) if isinstance(data, dict) else None
    return cfg if isinstance(cfg, dict) else {}


class Links:
    """Vault-relative paths to web links. With no base, no links: a link to a
    page that does not exist is worse than none."""

    def __init__(self, base: Optional[str]):
        self.base = (base.rstrip("/") + "/") if base else None

    def __call__(self, rel: Optional[str], anchor: str = "") -> Optional[str]:
        if not self.base or not rel:
            return None
        rel = "/".join(part for part in str(rel).split("/") if part)
        return self.base + rel + (f"#{anchor}" if anchor else "")


def _rel(vault_root: Path, path: Path) -> str:
    try:
        return Path(path).resolve().relative_to(Path(vault_root).resolve()).as_posix()
    except ValueError:
        return Path(path).as_posix()


# ── the clock ────────────────────────────────────────────────────────────────

def week_of(now: datetime, *, so_far: bool = False) -> tuple:
    """(start, end): the Monday 00:00 before the latest Sunday, and that Sunday.
    Run on a Sunday, the week is this one; run any other day (a hand run, a
    catch-up), it is the last full week. With `so_far` it is the week `now` is
    in, up to the Sunday still to come: a daily build's week."""
    local = now.astimezone()
    days_back = (local.weekday() + 1) % 7      # Sunday → 0, Monday → 1 …
    if so_far and days_back:
        days_back -= 7
    # Calendar steps on the bare date, then the zone: a week that holds a clock
    # change still starts and ends at local midnight.
    day = (local - timedelta(days=days_back)).replace(tzinfo=None)
    end = day.replace(hour=23, minute=59, second=59, microsecond=0)
    start = (end - timedelta(days=6)).replace(hour=0, minute=0, second=0)
    return start.astimezone(), end.astimezone()


def _day(dt: datetime) -> str:
    return f"{dt:%a} {dt.day} {dt:%b}"


def _stamp(at: float) -> str:
    dt = datetime.fromtimestamp(at).astimezone()
    return f"{dt:%a} {dt.day} {dt:%b}, {dt:%H:%M}"


# ── small readers ────────────────────────────────────────────────────────────

def frontmatter(path: Path) -> dict:
    """The flat `key: value` pairs of a note's frontmatter. Enough for the
    tracker and idea fields read here; nested YAML is left alone."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    out = {}
    for line in text[3:end if end > 0 else 0].splitlines():
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return out


def section(path: Path, heading: str) -> str:
    """The text under `## <heading>`, up to the next heading."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    m = re.search(rf"^##\s+{re.escape(heading)}\s*$(.*?)(?=^#{{1,2}}\s|\Z)", text, re.MULTILINE | re.DOTALL)
    return m.group(1).strip() if m else ""


def _date(value: str) -> Optional[datetime]:
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").astimezone()
    except ValueError:
        return None


def _in_week(value, week: Week) -> bool:
    d = _date(value) if not isinstance(value, datetime) else value
    return d is not None and week.start.date() <= d.date() <= week.end.date()


def _short(text: str, words: int = 6) -> str:
    parts = re.sub(r"\s+", " ", text or "").strip().split(" ")
    return " ".join(parts[:words]) + ("…" if len(parts) > words else "")


def _title(tracker: Path, fm: dict) -> str:
    t = fm.get("title") or tracker.parent.name.split("-", 1)[-1].replace("-", " ")
    return t[:1].upper() + t[1:]


def trackers(vault_root: Path, project: Optional[str] = None) -> list:
    base = Path(vault_root) / "projects"
    glob = f"{project}/tasks/*/tracker.md" if project else "*/tasks/*/tracker.md"
    return sorted(base.glob(glob))


def _first_sentence(text: str) -> str:
    text = re.sub(r"\s+", " ", re.sub(r"\[\[[^|\]]*\|([^\]]*)\]\]|\[\[([^\]]*)\]\]",
                                       lambda m: m.group(1) or m.group(2), text or "")).strip()
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    return (m.group(1) if m else text).strip()


def read_jsonl(path: Path) -> list:
    out = []
    try:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    except OSError:
        pass
    return out


def _epoch(value) -> Optional[float]:
    return morning_note._epoch(value)


# ── the urgent lane's record ─────────────────────────────────────────────────

# What each logged code is about, so the weekly email can put "Emailed you …"
# on the right tile.
URGENT_TILE = {
    "runner-stale": "Runner", "backup-stale": "Backup", "index-stale": "Daemon",
    "commit-stalled": "Daemon", "probe-failed": "Daemon", "daemon-down": "Daemon",
    "claude-login": "Login",
}


def urgent_sends(engine_dir: Path, week: Week) -> dict:
    """{tile name: "Emailed you <when>"} for the week's urgent emails, the
    latest per tile."""
    out = {}
    for rec in read_jsonl(Path(engine_dir) / URGENT_LOG):
        at = _epoch(rec.get("at"))
        if at is None or not (week.start.timestamp() <= at <= week.end.timestamp()):
            continue
        for code in rec.get("codes") or []:
            tile = URGENT_TILE.get(code)
            if tile:
                out[tile] = f"Emailed you {_stamp(at)}"
    return out


def log_urgent(engine_dir: Path, codes: list, *, source: str, at: Optional[float] = None) -> None:
    p = Path(engine_dir) / URGENT_LOG
    p.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromtimestamp(at or time.time(), tz=timezone.utc).isoformat(timespec="seconds")
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": stamp, "codes": list(codes), "source": source}) + "\n")


# ── the cards ────────────────────────────────────────────────────────────────

@dataclass
class Sources:
    vault: Path                      # the memory root
    vault_root: Path
    engine_dir: Path
    runner_dir: Path
    link: Links
    config: dict
    ask: Callable
    gh: Callable                     # (args) -> parsed JSON, or raises
    rollup: Path = morning_note.DEFAULT_ROLLUP   # what your sessions cost, by day


def _morning_link(src: Sources) -> Optional[str]:
    """The morning note's page, the one place that says why the night went as
    it did. Not its folder: a folder opens a file list, not an answer."""
    return src.link(_rel(src.vault_root, src.vault / morning_note.DIAGNOSTICS_DIR / morning_note.STABLE_NAME))


def needs_you(src: Sources, week: Week, health: Optional[Card] = None) -> Card:
    card = Card("needs-you", "Needs you", "✋", tray=True)
    items: list = []
    if health is not None and any(t.name == "Login" and t.status == ACT for t in health.tiles):
        items.append(Item("Sign in: run claude, then /login", _morning_link(src), ACT))
    # The second is where deletion records went until 2026-12-31.
    for note in (n for d in ("deletions", "migrations/purge")
                 for n in sorted((src.vault / "diagnostics" / d).glob("*.md"))):
        fm = frontmatter(note)
        if fm.get("approved", "").lower() == "false":
            files = fm.get("files") or fm.get("count") or ""
            label = "Approve retention purge" + (f" · {files} files" if files else "")
            items.append(Item(label, src.link(_rel(src.vault_root, note)), LOOK))
    inbox = src.vault / "inbox"
    waiting = [p for p in inbox.iterdir() if not p.name.startswith(".")] if inbox.is_dir() else []
    if waiting:
        items.append(Item(f"{len(waiting)} notes in the inbox", src.link(_rel(src.vault_root, inbox)), LOOK))
    for tracker in trackers(src.vault_root):
        fm = frontmatter(tracker)
        if fm.get("status") != "active":
            continue
        nxt = section(tracker, "Next")
        if _WAITS.search(nxt):
            items.append(Item(_short(f"{tracker.parent.parent.parent.name}: {_title(tracker, fm)}"),
                              src.link(_rel(src.vault_root, tracker)), LOOK))
    try:
        review = len(needs_review.collect(src.vault))
    except Exception:
        review = 0
    if not items:
        card.hidden = True
        return card
    for it in items:
        card.worsen(it.mark or LOOK)
    card.items = items[:3]
    extra = len(items) - 3
    bits = ([f"{review} notes to review"] if review else []) + ([f"{extra} more waiting"] if extra > 0 else [])
    if bits:
        card.footer = (" · ".join(bits), src.link("agent/memory/mocs/needs-review.md"))
    card.detail = [f"- {it.text}" for it in items]
    return card


def _scorecard_rows(text: str) -> dict:
    out = {}
    m = re.search(r"\|\s*gold-set R@5\s*\|\s*[\d.]+\s*\|\s*(\d+) of (\d+)", text)
    if m:
        out["recall"] = (int(m.group(1)), int(m.group(2)))
    m = re.search(r"\|\s*writes, the last 24 hours\s*\|\s*(\d+)\s*\|[^|\n]*?budget (\d+)", text)
    if m:
        out["writes"] = (int(m.group(1)), int(m.group(2)))
    return out


def _scorecards(vault: Path) -> list:
    """Every night's scorecard, oldest first, as (day, text, file name): from
    the scorecard's history, and from a dated note still on disk for a day the
    history lacks (task 201)."""
    return corpus_scorecard.scorecard_texts(Path(vault) / corpus_scorecard.DIAGNOSTICS_DIR)


def agent_health(src: Sources, week: Week, *, now: float) -> Card:
    card = Card("agent-health", "Agent health", "🧠")
    report = src.link(week.report_rel, "agent-health")
    emailed = urgent_sends(src.engine_dir, week)

    status = None
    try:
        status = (src.ask(["status"]) or {}).get("health") or {}
    except Exception:
        status = None
    codes = {a.get("code") for a in (status or {}).get("alerts") or [] if isinstance(a, dict)}
    if status is None:
        daemon = ACT
    else:
        daemon = ACT if codes & {"index-stale", "probe-failed", "commit-stalled"} else OK
    try:
        pulse = runner_pulse.grade(src.runner_dir, now=now, read_wake=abs(now - time.time()) < 300)
        runner = {"OK": OK, "WARN": LOOK, "FAIL": ACT}.get(pulse.level, LOOK)
    except Exception:
        runner = LOOK
    backup = ACT if "backup-stale" in codes else (LOOK if status is None else OK)

    runs = morning_note.enrich_runs(src.engine_dir)
    week_runs = [r for r in runs if week.start.timestamp() <= r["_at"] <= week.end.timestamp()]
    last = runs[-1] if runs else None
    login = ACT if last and claude_login.lapsed(last.get("errors") or []) else OK

    for name, st in (("Daemon", daemon), ("Runner", runner), ("Backup", backup), ("Login", login)):
        # An alert from earlier in the week, under a tile that is green now, says
        # so: a bare "Emailed you" beside a green dot reads as a live problem.
        sent = emailed.get(name)
        if sent and st == OK:
            sent += " · OK now"
        card.tiles.append(Tile(name, st, emailed=sent, link=report))
        card.worsen(st)
    if daemon == ACT:
        card.items.append(Item("Daemon not answering" if status is None else "Daemon red: " + ", ".join(sorted(codes)),
                               report, ACT))
    if login == ACT:
        refused = claude_login.lapsed(last.get("errors") or [])
        card.items.append(Item(f"Claude login lapsed: {refused} call{'s' if refused != 1 else ''} refused "
                               f"{_stamp(last['_at'])}", _morning_link(src), ACT))

    # Seven nights, Monday first: ● the batch ran, ■ it did not, ○ not yet.
    ran = {datetime.fromtimestamp(r["_at"]).astimezone().date() for r in week_runs
           if not (r.get("errors") and claude_login.lapsed(r.get("errors")) == len(r.get("errors")))}
    strip = []
    for i in range(7):
        day = (week.start + timedelta(days=i)).date()
        if datetime.fromtimestamp(now).astimezone().date() < day:
            strip.append("future")
        else:
            strip.append(OK if day in ran else ACT)
    card.strip = strip
    missed = strip.count(ACT)
    if missed:
        card.worsen(LOOK if missed == 1 else ACT)

    cards = _scorecards(src.vault)
    this = [c for c in cards if _in_week(c[0], week)]
    if this:
        day, text, name = this[-1]
        rows = _scorecard_rows(text)
        before = [c for c in cards if c[0] < this[0][0]]
        prev = _scorecard_rows(before[-1][1]).get("recall") if before else None
        if "recall" in rows:
            hit, total = rows["recall"]
            st = LOOK if prev and hit < prev[0] else OK
            card.meters.append(Meter(f"Recall {hit}/{total}", hit, total, st,
                                     mark=prev[0] if prev else None,
                                     mark_label=f"last week {prev[0]}" if prev else "",
                                     link=src.link(_rel(
                                         src.vault_root,
                                         src.vault / corpus_scorecard.DIAGNOSTICS_DIR / name))))
            card.worsen(st)
        if "writes" in rows:
            n, budget = rows["writes"]
            st = LOOK if n > budget else OK
            # One night's count, not the week's: the row is "the last 24 hours".
            card.meters.append(Meter(f"Writes {n} vs budget {budget}", n, max(n, budget), st, mark=budget,
                                     mark_label=f"night of {_day(_date(day))}" if _date(day) else "one night",
                                     link=src.link(_rel(src.vault_root, morning_note.note_path(
                                         src.vault / morning_note.DIAGNOSTICS_DIR, day)))))
            card.worsen(st)
    try:
        offenders = morning_note.vault_offenders(src.vault)
    except Exception:
        offenders = []
    if offenders:
        one = len(offenders) == 1
        # One note: open it. Several: the morning note lists every one. The
        # review list never named them, so it was the wrong page either way.
        rel = (offenders[0].get("rel") if one and isinstance(offenders[0], dict) else None)
        card.items.append(Item(f"{len(offenders)} note{'' if one else 's'} fail{'s' if one else ''} the vault checks",
                               src.link(rel) if rel else _morning_link(src), LOOK))
        card.worsen(LOOK)

    cost = 0.0
    for reader in (morning_note.enrich_runs, morning_note.crystallize_runs, morning_note.restated_runs,
                   morning_note.idea_judge_runs, morning_note.lesson_runs):
        try:
            # The lesson compile records its spend as `spent`, the rest as `total_cost_usd`.
            cost += sum(float(r.get("total_cost_usd") or r.get("spent") or 0) for r in reader(src.engine_dir)
                        if week.start.timestamp() <= r["_at"] <= week.end.timestamp())
        except Exception:
            continue
    # The nightly jobs run without the hooks that record a session, so the two
    # are counted apart and never overlap.
    sessions = morning_note.session_spend_days(
        src.rollup, week.start.strftime("%Y-%m-%d"), week.end.strftime("%Y-%m-%d"))
    if sessions is None:
        card.footer = (f"${cost:,.0f} on nightly jobs", report)
        spend = f"- Nightly jobs this week: ${cost:,.2f} (your sessions' spend could not be read)"
    else:
        card.footer = (f"${sessions + cost:,.0f} this week", report)
        spend = (f"- Spend this week, at list prices: ${sessions + cost:,.2f} "
                 f"(your sessions ${sessions:,.2f}, AgentM's nightly jobs ${cost:,.2f})")
    card.chip = "all OK"
    card.items = card.items[:3]
    card.detail = [f"- {t.name}: {VERDICT[t.status] if t.status != OK else 'OK'}"
                   + (f" ({t.emailed})" if t.emailed else "") for t in card.tiles]
    card.detail += [f"- Nights: {' '.join({'ok': '●', 'act': '■', 'future': '○'}[s] for s in strip)} (Mon to Sun)"]
    card.detail += [f"- {m.label}" + (f" ({m.mark_label})" if m.mark_label else "") for m in card.meters]
    card.detail += [spend]
    return card


def _gh_json(gh: Callable, args: list):
    try:
        return gh(args)
    except Exception:
        return None


def github(src: Sources, week: Week, *, now: float) -> Optional[Card]:
    owner = src.config.get("github_owner")
    if not owner:
        return None
    card = Card("github", "GitHub", "🐙")
    repos = _gh_json(src.gh, ["repo", "list", owner, "--limit", "200", "--json",
                              "name,isArchived,pushedAt,defaultBranchRef"]) or []
    repos = [r for r in repos if not r.get("isArchived")]
    if not repos:
        card.status, card.items = LOOK, [Item("GitHub did not answer")]
        return card
    red, red_urls, alerts_on, high, aging, stale = [], [], 0, [], [], []
    for r in repos:
        name = r["name"]
        branch = (r.get("defaultBranchRef") or {}).get("name") or "main"
        runs = _gh_json(src.gh, ["run", "list", "-R", f"{owner}/{name}", "--branch", branch, "--limit", "20",
                                 "--json", "workflowName,conclusion,createdAt,url"]) or []
        latest = {}
        for run in runs:
            latest.setdefault(run.get("workflowName"), run)
        failed = [x for x in latest.values()
                  if x.get("conclusion") == "failure" and (_epoch(x.get("createdAt")) or 0) >= week.start.timestamp()]
        if failed:
            red.append(name)
            red_urls.append(failed[0].get("url") or f"https://github.com/{owner}/{name}/actions")
        dep = _gh_json(src.gh, ["api", f"repos/{owner}/{name}/dependabot/alerts?state=open&per_page=100"])
        if isinstance(dep, list):
            alerts_on += 1
            if any(((a.get("security_advisory") or {}).get("severity") in ("high", "critical")) for a in dep):
                high.append(name)
        sec = _gh_json(src.gh, ["api", f"repos/{owner}/{name}/secret-scanning/alerts?state=open"])
        if isinstance(sec, list) and sec:
            high.append(name)
        prs = _gh_json(src.gh, ["pr", "list", "-R", f"{owner}/{name}", "--state", "open", "--json", "number,createdAt"]) or []
        if any(now - (_epoch(p.get("createdAt")) or now) > AGING_PR_DAYS * 86400 for p in prs):
            aging.append(name)
        pushed = _epoch(r.get("pushedAt"))
        if pushed and now - pushed > STALE_REPO_DAYS * 86400:
            stale.append(name)
    total = len(repos)
    base = f"https://github.com/{owner}"
    if high:
        card.numbers.append(Number(str(len(set(high))), "high alert" + ("s" if len(set(high)) > 1 else ""),
                                   f"{base}/{sorted(set(high))[0]}/security", ACT))
        card.worsen(ACT)
    # One red repo: its failing run. Several: the first one's.
    card.numbers.append(Number(str(len(red)), "red on main",
                               red_urls[0] if red else f"{base}?tab=repositories", LOOK if red else None))
    if red:
        card.worsen(LOOK)
    if not high:
        card.numbers.append(Number(f"{alerts_on} of {total}", "alerts on", "https://github.com/settings/security_analysis",
                                   LOOK if alerts_on < total else None))
        if alerts_on < total:
            card.worsen(LOOK)
    card.numbers.append(Number(str(len(aging)), "PRs aging", f"{base}/{aging[0]}/pulls" if aging else None,
                               LOOK if aging else None))
    if aging:
        card.worsen(LOOK)
    card.numbers.append(Number(str(len(stale)), "repos stale", f"{base}?tab=repositories&sort=updated"))
    if stale:
        card.worsen(LOOK)
    card.numbers = card.numbers[:4]
    card.chip = f"{total} green" if not red else f"{total - len(red)} green"
    card.detail = [f"- Red on main: {', '.join(red) or 'none'}",
                   f"- Dependabot alerts on: {alerts_on} of {total}; high or critical: {', '.join(sorted(set(high))) or 'none'}",
                   f"- PRs open over {AGING_PR_DAYS} days: {', '.join(aging) or 'none'}",
                   f"- Quiet over {STALE_REPO_DAYS} days: {', '.join(stale) or 'none'}"]
    return card


def _lesson_cards(vault: Path, week: Week) -> list:
    out = []
    for kind in ("procedural", "semantic"):
        d = Path(vault) / "memory" / kind
        for note in d.glob("*.md") if d.is_dir() else []:
            try:
                head = note.read_text(encoding="utf-8")[:1500]
            except (OSError, UnicodeDecodeError):
                continue
            if "lesson-compile" not in head:
                continue
            fm = frontmatter(note)
            if _in_week(fm.get("created", ""), week):
                out.append((int(fm.get("importance") or 0), fm.get("title") or note.stem, note))
    return sorted(out, key=lambda t: -t[0])


def learned(src: Sources, week: Week) -> Card:
    card = Card("what-the-agent-learned", "What the agent learned", "📚")
    new = aug = 0
    for run in morning_note.lesson_runs(src.engine_dir):
        if not (week.start.timestamp() <= run["_at"] <= week.end.timestamp()):
            continue
        for proj in run.get("projects") or []:
            for a in proj.get("actions") or []:
                new += a.get("action") == "new"
                aug += a.get("action") == "augment"
    card.chip = f"{new} new"
    lessons = _lesson_cards(src.vault, week)
    card.items = [Item(_short(t, 8), src.link(_rel(src.vault_root, p))) for _i, t, p in lessons[:3]]
    card.detail = [f"- {new} new, {aug} updated"] + [f"- [{t}]({src.link(_rel(src.vault_root, p)) or ''})"
                                                     for _i, t, p in lessons[:5]]
    return card


def research(src: Sources, week: Week) -> Card:
    card = Card("agent-and-memory-research", "Agent and memory research", "🔭")
    d = src.vault_root / "resources" / "briefs"
    briefs = [p for p in sorted(d.glob("*-field-brief.md")) if _in_week(p.name[:10], week)] if d.is_dir() else []
    if not briefs:
        card.status = LOOK
        card.items = [Item("No field brief this week", src.link("resources/briefs"))]
        card.chip = "none"
        return card
    note = briefs[-1]
    text = note.read_text(encoding="utf-8")
    stories = re.findall(r"^###\s+\d+\.\s+\[([^\]]+)\]\(([^)]+)\)", text, re.MULTILINE)
    card.chip = f"{len(stories)} stor{'y' if len(stories) == 1 else 'ies'}"
    card.items = [Item(_short(t, 8), u) for t, u in stories[:3]]
    card.footer = ("Read the brief", src.link(_rel(src.vault_root, note)))
    card.detail = [f"- [{t}]({u})" for t, u in stories]
    return card


def _task_states(src: Sources, project: str, week: Week, *, private: bool = False) -> tuple:
    """(items, closed, waiting, blocked) for one project's trackers."""
    items, closed, waiting, blocked = [], 0, 0, 0
    for tracker in trackers(src.vault_root, project):
        fm = frontmatter(tracker)
        link = src.link(_rel(src.vault_root, tracker))
        title = _title(tracker, fm)
        if fm.get("status") in ("done", "closed") and _in_week(fm.get("closed", ""), week):
            closed += 1
            items.append(Item(_short(title), link, OK))
        elif fm.get("status") == "active":
            nxt = section(tracker, "Next")
            if _BLOCKED.search(nxt):
                blocked += 1
                items.append(Item(_short(title), link, ACT))
            elif _WAITS.search(nxt):
                waiting += 1
                items.append(Item(_short(f"{title}: waits on you"), link, LOOK))
            elif _in_week(fm.get("updated", ""), week):
                note = "" if private else _first_sentence(nxt)
                if note and _PRIVATE.search(note):
                    note = ""
                items.append(Item(_short(note or title), link))
    order = {ACT: 0, LOOK: 1, OK: 2, None: 3}
    items.sort(key=lambda it: order.get(it.mark, 3))
    return items, closed, waiting, blocked


def _tracker_of(src: Sources, it: Item) -> Path:
    """The tracker an item links to, back from its link."""
    if it.link and src.link.base and it.link.startswith(src.link.base):
        return src.vault_root / it.link[len(src.link.base):]
    return Path("/nonexistent")


def read_feed(src: Sources, project: str, week: Week) -> Optional[dict]:
    p = src.vault_root / "projects" / project / "weekly-feed.json"
    try:
        feed = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    at = _epoch(feed.get("generated"))
    if not isinstance(feed, dict) or at is None or at < week.start.timestamp() - 86400:
        return None
    return feed


def project_card(src: Sources, week: Week, spec: dict) -> Card:
    project = spec["project"]
    private = bool(spec.get("private"))
    card = Card(re.sub(r"[^a-z0-9]+", "-", spec.get("title", project).lower()).strip("-"),
                spec.get("title", project), spec.get("icon", "📁"))
    items, closed, waiting, blocked = _task_states(src, project, week, private=private)
    own_items = [(it, _date(frontmatter(_tracker_of(src, it)).get("updated", ""))) for it in items]
    for it in items:
        if it.mark in (LOOK, ACT):
            card.worsen(LOOK)
    feed = read_feed(src, project, week)
    if feed:
        for n in feed.get("numbers") or []:
            card.numbers.append(Number(str(n.get("value")), str(n.get("label", "")),
                                       n.get("link") or src.link(n.get("rel")), n.get("status")))
        items = [Item(str(i.get("text", "")), i.get("link") or src.link(i.get("rel")), i.get("mark"))
                 for i in feed.get("items") or []] + items
        if feed.get("status") in _RANK:
            card.worsen(feed["status"])
    if private:
        # Steps and dates only: a private project's own words (a title can name
        # a place, a Next line a figure) never leave the vault.
        words = {OK: "A step closed", LOOK: "A step waits on you", ACT: "A step is blocked"}
        items = [Item(it.text, it.link, it.mark) for it in items[:len(items) - len(own_items)]
                 if not _PRIVATE.search(it.text)] + \
                [Item(words.get(it.mark) or (f"Moved {_day(updated)}" if updated else "In progress"), it.link, it.mark)
                 for it, updated in own_items]
    card.items = items[:3]
    card.numbers = card.numbers[:4]
    card.chip = (feed or {}).get("chip") or (f"{closed} closed" if closed else
                                             "quiet" if not items else f"{len(items)} moving")
    charter = src.vault_root / "projects" / project / "charter.md"
    card.footer = (spec.get("footer") or "Open the project", src.link(_rel(src.vault_root, charter)) if charter.is_file() else None)
    card.detail = [f"- {'✓ ' if it.mark == OK else '▲ ' if it.mark == LOOK else '■ ' if it.mark == ACT else ''}{it.text}"
                   for it in items]
    return card


def projects_in_motion(src: Sources, week: Week, *, merged: Optional[dict] = None) -> Card:
    card = Card("projects-in-motion", "Projects in motion", "🚀")
    own = {c.get("project") for c in src.config.get("project_cards") or []} | set(src.config.get("exclude_projects") or [])
    rows, quiet = [], []
    base = src.vault_root / "projects"
    for proj in sorted(p.name for p in base.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))) if base.is_dir() else []:
        if proj in own:
            continue
        items, closed, _waiting, blocked = _task_states(src, proj, week)
        prs = (merged or {}).get(proj, 0)
        if not (closed or prs or any(it.mark is None or it.mark == LOOK for it in items) or blocked):
            if (base / proj / "tasks").is_dir():
                quiet.append(proj)
            continue
        active = next((it for it in items if it.mark in (ACT, LOOK, None)), None)
        if blocked:
            row = Item(f"{proj} ■ {active.text}" if active else f"{proj} ■ blocked", active.link if active else None, ACT)
        else:
            done = f" ✓ {prs} PRs merged" if prs else (f" ✓ {closed} done" if closed else "")
            nxt = f" → {active.text}" if active else ""
            row = Item(_short(f"{proj}{done}{nxt}", 8), active.link if active else None, OK if done else None)
        rows.append(row)
        if blocked:
            card.worsen(LOOK)
    rows.sort(key=lambda it: 0 if it.mark == ACT else 1)
    card.items = rows[:5]
    card.chip = f"{len(rows)} moved"
    if quiet:
        card.footer = (f"{len(quiet)} quiet", src.link("projects/moc-projects.md"))
    card.detail = [f"- {it.text}" for it in rows] + ([f"- Quiet: {', '.join(quiet)}"] if quiet else [])
    return card


def merged_prs(src: Sources, week: Week) -> dict:
    owner = src.config.get("github_owner")
    if not owner:
        return {}
    found = _gh_json(src.gh, ["search", "prs", "--owner", owner, "--merged",
                              "--merged-at", f">={week.start:%Y-%m-%d}", "--limit", "300",
                              "--json", "repository"]) or []
    out: dict = {}
    for pr in found:
        name = (pr.get("repository") or {}).get("name")
        if name:
            out[name] = out.get(name, 0) + 1
    return out


def outside_report(src: Sources, week: Week, *, fetch: Callable) -> Optional[Card]:
    """One line quoting a status report another system publishes, opt-in
    under `report`. The report is Markdown: a `**All good.**`, `**Needs a
    look.**` or `**Needs action.**` line gives the verdict, and table rows
    `| ACT | [area] |` / `| LOOK | [area] |` name what needs attention."""
    spec = src.config.get("report")
    if not isinstance(spec, dict):
        return None
    card = Card("report", spec.get("title", "Outside report"), spec.get("icon", "📄"), line=True)
    fill = {"date": f"{week.end:%Y-%m-%d}", "year": f"{week.end:%Y}"}
    link = (spec.get("link") or "").format(**fill) or None
    name = spec.get("name", "Report")
    text = None
    try:
        text = fetch((spec.get("report_url") or "").format(**fill), spec.get("token_command"))
    except Exception:
        text = None
    card.footer = (None, link)
    if not text:
        card.status, card.chip = LOOK, "no report"
        card.items = [Item(name + " · not in yet", link)]
        return card
    m = re.search(r"^\*\*(All good|Needs a look|Needs action)\.\*\*", text, re.MULTILINE)
    verdict = m.group(1) if m else "No verdict"
    card.status = {"All good": OK, "Needs a look": LOOK, "Needs action": ACT}.get(verdict, LOOK)
    # The areas that need action first: the report's table keeps its own
    # order, which need not put the red rows on top.
    rows = re.findall(r"^\|\s*(LOOK|ACT)\s*\|\s*\[([^\]]+)\]", text, re.MULTILINE)
    areas = [a for s, a in rows if s == "ACT"] + [a for s, a in rows if s == "LOOK"]
    words = verdict + (" · " + ", ".join(a.lower() for a in areas[:2]) if areas else "")
    card.items = [Item(f"{name} · {words}", link)]
    card.chip = "all good" if card.status == OK else verdict.lower()
    card.detail = [f"- {name}: {words}"]
    return card


def report_pending(src: Sources, week: Week, now: float) -> bool:
    """Whether to hold the email for an outside report that lands late. Only
    when `report.wait_until` ("HH:MM") is set: while the report is missing,
    on the week's own Sunday, before that time, the email waits. A report
    still missing then, or a catch-up run on a later day, goes out with the
    line saying "not in yet". Without `wait_until` the email never waits."""
    spec = src.config.get("report")
    card = next((c for c in week.cards if c.slug == "report"), None)
    if not isinstance(spec, dict) or card is None or card.chip != "no report":
        return False
    if not spec.get("wait_until"):
        return False
    try:
        hour, minute = (int(x) for x in str(spec["wait_until"]).split(":"))
    except ValueError:
        return False
    local = datetime.fromtimestamp(now).astimezone()
    return local.date() == week.end.date() and (local.hour, local.minute) < (hour, minute)


def _fetch(url: str, token_command: Optional[list]) -> Optional[str]:
    """GET a report over HTTPS with a token read from a command (a keychain
    lookup), passed straight to the request and never kept."""
    if not url:
        return None
    import urllib.request
    headers = {}
    if token_command:
        tok = subprocess.run(token_command, capture_output=True, text=True, timeout=10).stdout.strip()
        if tok:
            headers["Authorization"] = f"token {tok}"
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler())
    with opener.open(urllib.request.Request(url, headers=headers), timeout=20) as resp:
        return resp.read().decode("utf-8", "replace")


def ideas(src: Sources, week: Week) -> Card:
    card = Card("ideas", "Ideas", "💡")
    new, added, best = [], 0, None
    d = src.vault_root / "personal" / "ideas"
    for note in sorted(d.glob("*.md")) if d.is_dir() else []:
        fm = frontmatter(note)
        if _in_week(fm.get("created", ""), week):
            new.append(note)
        try:
            text = note.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        dreamed = section(note, "Added by dreaming")
        if dreamed and any(_in_week(x, week) for x in re.findall(r"\d{4}-\d{2}-\d{2}", dreamed)):
            added += 1
        if not fm.get("dismissed"):
            score = int(re.sub(r"\D", "", fm.get("importance", "") or "0") or 0)
            if best is None or score > best[0]:
                best = (score, fm.get("title") or note.stem, note)
    card.chip = f"{len(new)} new" if new else "quiet"
    if not new and not added:
        card.hidden = True
    card.items = [Item(_short(frontmatter(n).get("title") or n.stem), src.link(_rel(src.vault_root, n))) for n in new[:2]]
    if best:
        card.items.append(Item("Worth a look: " + _short(best[1], 6), src.link(_rel(src.vault_root, best[2]))))
    card.detail = [f"- New: {len(new)} · dreaming added to {added}"] + \
                  ([f"- Worth a look: {best[1]}"] if best else [])
    return card


# ── the week ─────────────────────────────────────────────────────────────────

def _guard(name: str, fn: Callable, *a, **kw) -> Optional[Card]:
    try:
        return fn(*a, **kw)
    except Exception as exc:  # one source that will not read costs one card
        return Card(re.sub(r"[^a-z0-9]+", "-", name.lower()), name, "⚠️", LOOK, chip="unread",
                    items=[Item(_short(f"could not read: {type(exc).__name__}", 8))])


def collect(src: Sources, *, now: Optional[float] = None, fetch: Callable = _fetch,
            so_far: bool = False) -> Week:
    now = now if now is not None else time.time()
    start, end = week_of(datetime.fromtimestamp(now, tz=timezone.utc), so_far=so_far)
    week = Week(end=end, start=start, now=datetime.fromtimestamp(now).astimezone())
    week.report_rel = _rel(src.vault_root, src.vault / WEEKLY_DIR / f"{end:%Y-%m-%d}.md")
    week.report_link = src.link(week.report_rel)

    health = _guard("Agent health", agent_health, src, week, now=now)
    merged = _gh_json(lambda a: merged_prs(src, week), []) or {}
    cards = [
        _guard("Needs you", needs_you, src, week, health),
        health,
        _guard("GitHub", github, src, week, now=now),
        _guard("What the agent learned", learned, src, week),
        _guard("Agent and memory research", research, src, week),
        _guard("Projects in motion", projects_in_motion, src, week, merged=merged),
    ]
    for spec in src.config.get("project_cards") or []:
        if isinstance(spec, dict) and spec.get("project"):
            cards.append(_guard(spec.get("title", spec["project"]), project_card, src, week, spec))
    cards.append(_guard("Outside report", outside_report, src, week, fetch=fetch))
    cards.append(_guard("Ideas", ideas, src, week))
    week.cards = [c for c in cards if c is not None]
    week.headline = headline(week)
    return week


def headline(week: Week) -> str:
    """Twelve words or fewer, from the cards."""
    needs = next((c for c in week.cards if c.slug == "needs-you" and not c.hidden), None)
    red = [c.title for c in week.cards if c.status == ACT and not c.hidden and c.slug != "needs-you"]
    if red:
        return _short(f"{' and '.join(red[:2])} need{'s' if len(red) == 1 else ''} action.", 12)
    if needs:
        n = len(needs.items)
        return f"A healthy week. {n} decision{'s' if n != 1 else ''} wait on you."
    if week.status == OK:
        return "Everything checked out."
    look = [c.title for c in week.cards if c.status == LOOK and not c.hidden]
    return _short(f"A few things to look at: {', '.join(look[:2]).lower()}.", 12)


def subject(week: Week) -> str:
    names = [c.title for c in week.cards if c.status != OK and not c.hidden]
    tail = (" · " + ", ".join(names[:5]) + (", …" if len(names) > 5 else "")) if names else ""
    return f"AgentM weekly · {VERDICT[week.status]}{tail}"


# ── delivery ─────────────────────────────────────────────────────────────────

def _gh(args: list):
    out = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip()[:200])
    return json.loads(out.stdout or "null")


def wait_for_commit(vault_root: Path, rel: str, *, timeout: float = 300, step: float = 10,
                    clock: Callable = time.monotonic, sleep: Callable = time.sleep) -> bool:
    """Wait until the vault's own committer has committed the report. The
    daemon commits on its own cycle, and a push that runs first leaves the
    email's links on a 404 until the next push: the first live run on
    2026-11-08 pushed six seconds before the report was committed."""
    deadline = clock() + timeout
    while True:
        try:
            out = subprocess.run(["git", "-C", str(vault_root), "status", "--porcelain", "--", rel],
                                 capture_output=True, text=True, timeout=30)
            if out.returncode == 0 and not out.stdout.strip():
                return True
        except (OSError, subprocess.SubprocessError):
            return False
        if clock() >= deadline:
            return False
        sleep(step)


def push_vault(command: Optional[list]) -> bool:
    """Run the vault's backup push so the report's links resolve. A failure
    is logged and the email goes anyway: the links catch up on the next push."""
    if not command:
        return False
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=300).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _session_email():
    import importlib.util
    path = _HERE.parents[3] / "scripts" / "health" / "session_email.py"
    spec = importlib.util.spec_from_file_location("weekly_session_email", path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    spec.loader.exec_module(mod)
    return mod


def build_sources(vault: Path, config: dict) -> Sources:
    vault = Path(vault)
    return Sources(vault=vault, vault_root=write_meter.vault_root_of(vault),
                   engine_dir=engine_state.engine_state_dir(), runner_dir=morning_note.default_runner_state(),
                   link=Links(config.get("link_base")), config=config, ask=corpus_scorecard._agentmd, gh=_gh)


def _write_report(src: Sources, week: Week) -> Path:
    import weekly_render
    out = src.vault / WEEKLY_DIR / f"{week.end:%Y-%m-%d}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(weekly_render.markdown(week), encoding="utf-8")
    print(f"weekly-email: wrote {out} — {VERDICT[week.status]}")
    return out


def _drop_message(drop: mail_drop.Drop, week: Week, built_at: float) -> dict:
    import weekly_render
    return mail_drop.report(drop, built_at=built_at, subject=subject(week), text=weekly_render.text(week),
                            html=weekly_render.html(week))


def _hand_over(drop: mail_drop.Drop, message: dict, push: Callable) -> mail_drop.Result:
    result = push(drop, message)
    print(f"weekly-email: mail drop {result.outcome}" + (f" ({result.detail})" if result.detail else ""))
    return result


def _without_outside_report(config: dict) -> dict:
    return {k: v for k, v in config.items() if k != "report"}


def run_daily(vault: Path, *, now: Optional[float] = None, install_prefix: Optional[Path] = None,
              push: Callable = mail_drop.push) -> int:
    """Build the week so far and hand it to the mail drop. Never mails.

    A drop out of reach keeps the built report beside the engine's records and
    asks for another cycle; the next run that day sends that one rather than
    reading the whole week again. Urgent messages the morning's check could not
    hand over go first. A drop that says no is a fault, and fails the job."""
    drop = mail_drop.load(install_prefix)
    if drop is None:
        why = mail_drop.status(install_prefix)[1]
        print("weekly-email: no mail drop configured; nothing to do" + (f" ({why})" if why else ""))
        return 0
    now = now if now is not None else time.time()
    engine_dir = Path(engine_state.engine_state_dir())
    outcomes = _resend_urgent(drop, engine_dir, now, push)
    pending = engine_dir / PENDING_REPORT
    message = _read_pending(pending, drop, now)
    if message is None:
        src = build_sources(vault, _without_outside_report(load_config(install_prefix)))
        week = collect(src, now=now, so_far=True)
        _write_report(src, week)
        message = _drop_message(drop, week, now)
    result = _hand_over(drop, message, push)
    if result.outcome == mail_drop.UNREACHABLE:
        _write_private(pending, json.dumps(message))
    else:
        pending.unlink(missing_ok=True)
    outcomes.append(result.outcome)
    if mail_drop.REFUSED in outcomes:
        return 1
    return NOT_READY if mail_drop.UNREACHABLE in outcomes else 0


def _read_pending(path: Path, drop: mail_drop.Drop, now: float) -> Optional[dict]:
    """The report kept from an earlier run today, if it is still for this drop."""
    try:
        message = json.loads(path.read_text(encoding="utf-8"))
        built = datetime.fromtimestamp(message["built_at"]).date()
        same = message["kind"] == "report" and message["to"] == drop.to
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return None
    return message if same and built == datetime.fromtimestamp(now).date() else None


def _write_private(path: Path, text: str) -> None:
    """Whole or not at all, and readable by its owner only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def run_weekly(vault: Path, *, mail: bool = True, push: bool = True, now: Optional[float] = None,
               install_prefix: Optional[Path] = None, wait: bool = True,
               hand_over: Callable = mail_drop.push) -> int:
    import weekly_render
    config = load_config(install_prefix)
    drop = mail_drop.load(install_prefix)
    if drop is not None:
        config = _without_outside_report(config)
    src = build_sources(vault, config)
    now = now if now is not None else time.time()
    week = collect(src, now=now)
    if mail and wait and report_pending(src, week, now):
        print("weekly-email: the outside report is not in yet; the runner asks again next cycle")
        return NOT_READY
    out = _write_report(src, week)
    if push:
        if config.get("push_command") and not wait_for_commit(src.vault_root, _rel(src.vault_root, out)):
            print("weekly-email: the report is not committed yet; pushing anyway")
        pushed = push_vault(config.get("push_command"))
        print(f"weekly-email: vault push {'done' if pushed else 'skipped or failed'}")
    if not mail:
        return 0
    # The drop gets the report this run mails, so the two emails can be laid
    # side by side. Only on the week's own Sunday: a catch-up on a later day is
    # last week's report, and it would be newer than the daily build. A failure
    # is only said here; the daily run is the one that waits or fails over it.
    if drop is not None and datetime.fromtimestamp(now).date() == week.end.date():
        _hand_over(drop, _drop_message(drop, week, now), hand_over)
    if drop is not None and drop.only_sender:
        print("weekly-email: not mailed from here; the mail drop is the only sender")
        return 0
    se = _session_email()
    if se is None:
        print("weekly-email: no mail path in this checkout", file=sys.stderr)
        return 1
    res = se.send(subject(week), weekly_render.text(week), html=weekly_render.html(week),
                  install_prefix=install_prefix, sender_name="AgentM weekly")
    print(f"weekly-email: {'sent' if res.get('sent') else 'not sent: ' + str(res.get('skipped'))}")
    return 0 if res.get("sent") or not res.get("configured") else 1


# How each condition reads as a subject line on the drop's own urgent email.
KEEP_URGENT_DAYS = 7                # an undelivered urgent message is news for this long
URGENT_SUBJECT = {
    "claude-login": "the Claude login has lapsed",
    "daemon-down": "the memory daemon does not answer",
}


def _read_state(path: Path) -> dict:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def _push_urgent(drop: mail_drop.Drop, name: str, message: dict, push: Callable) -> mail_drop.Result:
    result = push(drop, message)
    print(f"urgent-lane: mail drop {result.outcome} for {name}"
          + (f" ({result.detail})" if result.detail else ""))
    return result


def _drop_urgent(drop: mail_drop.Drop, found: dict, path: Path, now: float, *, push: Callable,
                 test: bool = False) -> list:
    """Hand each new condition to the drop, one message each, and return the
    codes that arrived. What did not is kept, message and all, for the daily
    run, even when the condition clears first: it happened, and nobody has been
    told.

    A condition keeps the message it was first given until it clears, id
    included, so one whose answer got lost is the same message when it is tried
    again, and the drop mails it once. So the record is written before the
    first hand-over as well as after."""
    old = {} if test else _read_state(path)
    state = {name: rec for name, rec in old.items()
             if _undelivered(rec) and now - rec["message"]["at"] < KEEP_URGENT_DAYS * 86400}
    for name, text in found.items():
        rec = old.get(name)
        if isinstance(rec, dict) and rec.get("handed") is True or _undelivered(rec):
            state[name] = rec
            continue
        title, key = URGENT_SUBJECT.get(name, name), name
        if test:
            # A key of its own each time: a test must never hold back a real
            # alert, or the next test, inside the drop's cool-down.
            title, key = f"TEST · {title} · nothing is wrong", f"test-{name}-{int(now)}"
            text = "This is a test of the urgent lane. Nothing is wrong.\n\n" + text
        state[name] = {"handed": False, "message": mail_drop.urgent(
            drop, at=now, id=f"{name}-{int(now)}", key=key, subject=title, text=text)}
    _keep(path, state)
    handed = []
    for name in found:
        rec = state[name]
        if rec["handed"] is True:
            continue
        rec["message"]["to"] = drop.to
        rec["handed"] = _push_urgent(drop, name, rec["message"], push).ok
        if rec["handed"]:
            handed.append(name)
    _keep(path, state)
    return handed


def _undelivered(rec) -> bool:
    """A whole message that is still to be handed over. Anything else in the
    state file, damage included, is built again if its condition still holds."""
    if not isinstance(rec, dict) or rec.get("handed") is not False:
        return False
    m = rec.get("message")
    return (isinstance(m, dict) and m.get("kind") == "urgent" and isinstance(m.get("at"), int)
            and all(isinstance(m.get(k), str) and m[k] for k in ("id", "key", "subject", "text")))


def _keep(path: Path, state: dict) -> None:
    """Write the record, or say it could not be: a full disk must not stop the
    message itself."""
    try:
        _write_private(path, json.dumps(state))
    except OSError as exc:
        print(f"urgent-lane: could not write {path.name} ({type(exc).__name__})", file=sys.stderr)


def _resend_urgent(drop: mail_drop.Drop, engine_dir: Path, now: float, push: Callable) -> list:
    """Hand over what the urgent check could not. Returns each outcome."""
    path = Path(engine_dir) / URGENT_DROPPED
    state = _read_state(path)
    outcomes, handed = [], []
    for name, rec in state.items():
        if not _undelivered(rec):
            continue
        rec["message"]["to"] = drop.to
        result = _push_urgent(drop, name, rec["message"], push)
        outcomes.append(result.outcome)
        if result.ok:
            rec["handed"] = True
            handed.append(name)
    if handed:
        _keep(path, state)
        log_urgent(engine_dir, handed, source="urgent-lane", at=now)
    return outcomes


def run_urgent(vault: Path, *, now: Optional[float] = None, install_prefix: Optional[Path] = None,
               ask: Optional[Callable] = None, send: Optional[Callable] = None,
               push: Callable = mail_drop.push, test: bool = False) -> int:
    """The urgent lane's daily check, for what the daemon cannot see or say:
    a lapsed `claude` login, and the daemon itself not answering. Once per
    condition until it clears, by each route: this machine's mail, and the mail
    drop when one is configured. Neither route's failure stops the other, and
    neither fails the job: this check has to run again tomorrow. `test` marks
    the messages as a test, uses the drop alone, and exits 1 if one did not
    arrive."""
    now = now if now is not None else time.time()
    engine_dir = engine_state.engine_state_dir()
    state_path = Path(engine_dir) / URGENT_STATE
    runs = morning_note.enrich_runs(engine_dir)
    found = {}
    refused = claude_login.lapsed(runs[-1].get("errors") or []) if runs else 0
    if refused:
        # The evidence rides with the claim, so a wrong alarm can be seen for one.
        found["claude-login"] = (
            f"The claude login has lapsed, so the nightly work cannot reach the model: the enrichment "
            f"run at {_stamp(runs[-1]['_at'])} had {refused} of its "
            f"{runs[-1].get('model_calls') or len(runs[-1].get('errors') or [])} call(s) refused. "
            "Run `claude`, then `/login`, in a terminal.")
    try:
        (ask or corpus_scorecard._agentmd)(["status"])
    except Exception:
        found["daemon-down"] = "The memory daemon did not answer `agentmd status`."
    codes = list(found)

    drop = mail_drop.load(install_prefix)
    handed = []
    if drop is not None:
        try:
            handed = _drop_urgent(drop, found, Path(engine_dir) / URGENT_DROPPED, now, push=push, test=test)
        except Exception as exc:
            print(f"urgent-lane: the mail drop step failed ({type(exc).__name__}); this machine's mail goes on",
                  file=sys.stderr)

    emailed = []
    if not test:
        mails = drop is None or not drop.only_sender
        state = _read_state(state_path)
        fresh = [c for c in codes if c not in state]
        # A cleared condition may page again. One this machine did not mail,
        # because the drop is the only sender, is not recorded as mailed.
        state = {c: state.get(c, now) for c in codes if mails or c in state}
        if fresh and mails:
            send = send or (lambda s, b: (_session_email() or object()).send(s, b, install_prefix=install_prefix))
            res = send(f"[agentm] urgent: {', '.join(fresh)}", "\n\n".join(found.values()) + "\n")
            if isinstance(res, dict) and res.get("sent"):
                emailed = fresh
            else:
                state = {c: v for c, v in state.items() if c not in fresh}
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state), encoding="utf-8")
    told = [c for c in codes if c in emailed or c in handed]
    if told:
        log_urgent(engine_dir, told, source="urgent-lane", at=now)
    print(f"urgent-lane: {', '.join(codes) or 'nothing urgent'}; emailed {', '.join(emailed) or 'nothing'}"
          + (f"; handed over {', '.join(handed) or 'nothing'}" if drop is not None else ""))
    return 1 if test and len(handed) < max(1, len(codes)) else 0


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description="The weekly summary email, or the urgent lane's daily check.")
    ap.add_argument("--vault-path", default=None, help="the memory root (overrides MEMORY_ROOT)")
    ap.add_argument("--no-mail", action="store_true", help="write the report, send nothing")
    ap.add_argument("--no-push", action="store_true", help="do not push the vault before sending")
    ap.add_argument("--no-wait", action="store_true", help="send now, even if the outside report is not in")
    ap.add_argument("--urgent", action="store_true", help="run the urgent lane's daily check instead")
    ap.add_argument("--daily", action="store_true",
                    help="build the week so far and hand it to the mail drop; mail nothing")
    ap.add_argument("--test", action="store_true",
                    help="with --urgent: mark the messages TEST and use the mail drop alone. "
                         "Needs $AGENTM_STATE_DIR set to a scratch folder that holds the fault")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if args.test:
        live = Path.home() / ".local" / "state" / "agentm"
        scratch = os.environ.get("AGENTM_STATE_DIR", "").strip()
        if not args.urgent or not scratch or Path(scratch).expanduser().resolve() == live.resolve():
            print("weekly-email: --test goes with --urgent and a scratch $AGENTM_STATE_DIR", file=sys.stderr)
            return 2
        return run_urgent(Path(), test=True)        # reads the scratch folder, and no vault
    if args.daily and mail_drop.load() is None:
        return run_daily(Path())        # says why, and needs no vault to do nothing
    vault = args.vault_path or os.environ.get("MEMORY_ROOT") or corpus_scorecard.memory_root_from_daemon()
    if not vault:
        print("weekly-email: no memory root. Set $MEMORY_ROOT, or start the daemon.", file=sys.stderr)
        return 2
    if args.urgent:
        return run_urgent(Path(vault))
    if args.daily:
        return run_daily(Path(vault))
    return run_weekly(Path(vault), mail=not args.no_mail, push=not args.no_push, wait=not args.no_wait)


if __name__ == "__main__":
    raise SystemExit(main())
