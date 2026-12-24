#!/usr/bin/env python3
"""How the proof page looks: one page of HTML from `proof_page.build`'s data.

Three columns under the path a memory takes: links that need a look, worst
first, with the weekly drills; links that are proven; and charts. A link changes
column with its state, and in the page's own script too, when its evidence goes
out of date while the page is open.

The rules every card keeps:

  * What it says is true of the evidence it has, in all four states. A link that
    isn't proven gives its reason in full, beside any drawing.
  * A drawing is only of current evidence, and hides once that is out of date.
  * A day with no record is an empty place in a chart, never a zero.
  * Text is HTML, never part of a scaled drawing, so it is 13px or more at any
    width. Colours are the pairs in `_CSS`; a test holds each to 4.5:1.

Everything that comes from data goes through `e`. The page loads nothing.
"""
from __future__ import annotations

import datetime
import html
import pathlib
import re
import sys
from typing import Callable, Optional

_HERE = pathlib.Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import night_records as nr  # noqa: E402

PROVEN, UNCHECKED, STALE, FAILED = nr.PROVEN, nr.UNCHECKED, nr.STALE, nr.FAILED
WORST_FIRST = (FAILED, STALE, UNCHECKED, PROVEN)
# state: (css class, the word for it)
LOOK = {PROVEN: ("ok", "Proven"), FAILED: ("act", "Failed"), UNCHECKED: ("look", "Unchecked"), STALE: ("old", "Out of date")}
NO_PROOF = "No proof"  # STALE, with no evidence that has a date: none yet, or none recent enough to be looked at
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

PATH = (("capture", "Capture", "a session is noted down"), ("card_shape", "Card shape", "the note is well formed"),
        ("card_quality", "Card quality", "it is right and worth keeping"),
        ("dreaming", "Dreaming", "the night tidies, loses nothing"), ("search", "Search", "it can be found again"),
        ("recall", "Recall", "a session gets it when it helps"))
GROUND = (("jobs", "Jobs run", "the schedule all of this stands on"), ("crickets", "crickets", "the tools your sessions work with"))
# The order of the proven cards. The last two are small and share a line.
WORKING = ("dreaming", "card_quality", "capture", "search", "recall", "crickets", "card_shape", "jobs")
SMALL = ("card_shape", "jobs")

STAGES = {"session": "Noted", "trace": "Traced", "card": "Filed", "removal": "Removed",
          "index": "Indexed", "embed": "Embedded", "ask": "Found", "hidden": "Hidden"}
EVENTS = {"stop": "at the end of a turn", "pre_tool_use": "before a tool ran", "post_tool_use": "after a tool ran",
          "user_prompt_submit": "when you sent a message", "session_start": "when a session opened",
          "session_end": "when a session closed", "subagent_stop": "when a helper finished",
          "pre_compact": "before a long session was shortened", "other": "at another moment"}

EXITS = {"127": "the command wasn’t there to run", "126": "the command couldn’t be run", "out_of_time": "it ran out of time",
         "not_started": "it did not start", "1": "it stopped with an error", "2": "it stopped with an error",
         "other": "it stopped with an error"}

LONG = 260           # a reason past this is cut, with the whole of it one click away
MISSED_SHOWN = 5     # missed runs listed before the rest are folded away
MOST_PEBBLES = 60

e = html.escape
_ICONS = {
    "ok": '<circle cx="12" cy="12" r="9"/><path d="m8.2 12.3 2.6 2.6 5-5.6"/>',
    "act": '<path d="M12 4 2.8 19.5h18.4z"/><path d="M12 10v4.2M12 16.9v.1"/>',
    "look": '<circle cx="12" cy="12" r="9"/><path d="M12 7.6v5.2M12 16.2v.1"/>',
    "old": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5.3l3.3 2"/>',
    "none": '<path d="M7 12h10"/>',
}


# ── words ────────────────────────────────────────────────────────────────────

def icon(kind: str, size: int = 16) -> str:
    return f'<svg class="ic" viewBox="0 0 24 24" width="{size}" height="{size}" aria-hidden="true">{_ICONS[kind]}</svg>'


def day(d) -> str:
    d = datetime.date.fromisoformat(d) if isinstance(d, str) else d
    return f"{d.day} {MONTHS[d.month - 1]}"


def plural(n: int, one: str, many: str = "") -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def ago(at: Optional[float], now: float) -> str:
    """When, as a reader wants it: how long ago within a day, then the date.
    Evidence that is a whole day has no time. The page's script does the same."""
    if at is None:
        return "no evidence"
    t = datetime.datetime.fromtimestamp(at)
    if (t.hour, t.minute, t.second) == (0, 0, 0):
        return f"for {day(t.date())}"
    minutes = (now - at) / 60
    if -60 <= minutes < 2:
        return "just now"
    if 0 < minutes < 90:
        return f"{minutes:.0f} min ago"
    if 0 < minutes < 1440:
        return f"{minutes / 60:.0f} h ago"
    return f"{day(t.date())}, {t:%H:%M}"


def _time(r: dict, now: float) -> str:
    if r["at"] is None:
        return ""
    return f'<time data-at="{int(r["at"])}" data-tip="{e(nr.local_time(r["at"]))}">{ago(r["at"], now)}</time>'


def word(r: dict) -> str:
    return NO_PROOF if r["state"] == STALE and r["at"] is None else LOOK[r["state"]][1]


def pill(kind: str, text: str) -> str:
    return f'<span class="pill {kind}">{icon(kind)}<span class="word">{text}</span></span>'


# A date standing alone. One inside a card's name is part of the name.
_DATE = re.compile(r"(?<![\w./-])(\d{4}-\d{2}-\d{2})(?![\w-])", re.ASCII)


def _plain(text: str, now: float) -> str:
    """A row's reason in the page's own words: its states, and its dates."""
    def short(m) -> str:
        try:
            d = datetime.date.fromisoformat(m.group(1))
        except ValueError:
            return m.group(1)
        return day(d) if abs((datetime.date.fromtimestamp(now) - d).days) < 300 else m.group(1)
    for state, (_, said) in LOOK.items():
        for before, after in (("It read ", ":"), ("row turned ", ":"), ("read ", " (")):
            text = text.replace(before + state + after, before + said + after)
    return _DATE.sub(short, text)


def _sentence(text: str, now: float, *, name_first: bool = False) -> str:
    text = _plain(text.strip(), now)
    if not text:
        return ""
    return (text[:1] if name_first else text[:1].upper()) + text[1:] + ("" if text[-1:] in ".!?" else ".")


def reason(text: str, now: float, *, lead: bool = False, name_first: bool = False) -> str:
    """Why, in full. A long one opens with its start."""
    text = _sentence(text, now, name_first=name_first)
    if not text:
        return ""
    cls = "why lead" if lead else "why"
    if len(text) <= LONG:
        return f'<p class="{cls}">{e(text)}</p>'
    head = text[:LONG].rsplit(" ", 1)[0]
    return (f'<details class="{cls}"><summary>{e(head)}… <span class="more">Read it all</span></summary>'
            f"<p>{e(text)}</p></details>")


# ── drawings ─────────────────────────────────────────────────────────────────

def steps(stages: Optional[dict], *, quiet: bool) -> str:
    """How far last night's test session got."""
    if not stages:
        return ""
    look = {"passed": ("", "ok", "passed"), "failed": ("bad", "act", "failed"), "not_reached": ("skip", "none", "not reached")}
    return f'{"" if quiet else "<h4>The nightly test card</h4>"}<ol class="steps draw">' + "".join(
        f'<li class="{look[s][0]}">{icon(look[s][1], 18)}<span>{STAGES[k]}</span><span class="sr">{look[s][2]}</span></li>'
        for k, s in stages.items()) + "</ol>"


def pebbles(good: int, of: int, what: str) -> str:
    if not 0 < of <= MOST_PEBBLES:
        return ""
    return (f'<div class="peb draw" role="img" aria-label="{good} of {of} {what}">'
            + '<i class="on"></i>' * good + '<i class="off"></i>' * (of - good) + "</div>")


def _dates(series: dict) -> list:
    first, last = (datetime.date.fromisoformat(series[k]) for k in ("from", "to"))
    return [(first + datetime.timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]


def columns(series: dict, what: str, value: Callable, say: Callable, tip: Callable, *,
            cap: Callable = lambda p: None, hot: Callable = lambda p: False) -> str:
    """One bar a day, each in its own date's place. A day with no record has an
    empty place, and a recorded zero says 0."""
    dates, got = _dates(series), {p["date"]: p for p in series["points"]}
    top = max([value(p) for p in got.values()] + [cap(p) or 0 for p in got.values()], default=0) or 1
    known = [i for i, d in enumerate(dates) if d in got]
    last = known[-1]
    peak = max(known, key=lambda i: value(got[dates[i]]))
    # A label is wider than its bar, so the last one is left out where it would
    # run into the peak's or into a taller bar beside it. The card says it in words.
    beside = got.get(dates[last - 1]) if last else None
    clear = last - peak > 2 and (beside is None or value(beside) <= value(got[dates[last]]))
    named = {peak} | ({last} if clear else set())
    n = len(dates)

    def room(i: int) -> bool:
        """Can a limit's label start here? It is some four bars wide, and would
        be lost behind a bar that went over."""
        over = [got[d] for d in dates[i:i + 4] if d in got]
        return n - i >= 4 and all(value(p) <= (cap(p) or 0) for p in over)
    limits, label_at = [cap(got[d]) if d in got else None for d in dates], set()
    for c in {c for c in limits if c is not None}:
        at = [i for i, x in enumerate(limits) if x == c]
        label_at.add(next((i for i in at if room(i)), at[0]))
    out, spoken = [], []
    for i, d in enumerate(dates):
        p = got.get(d)
        if p is None:
            out.append(f'<div class="col none" data-tip="{day(d)}: no record"></div>')
            spoken.append(f"{day(d)} no record")
            continue
        v, c = value(p), cap(p)
        bar = (f'<i class="bar{" hot" if hot(p) else ""}" style="height:{max(100 * v / top, 1.5):.1f}%">'
               f"{f'<b>{e(say(v))}</b>' if i in named else ''}</i>") if v else '<i class="zero">0</i>'
        line = ""
        if c is not None:
            tag = f'<b{" class=end" if n - i < 4 else ""}>{e(say(c))} limit</b>' if i in label_at else ""
            line = f'<i class="cap" style="bottom:{100 * c / top:.1f}%">{tag}</i>'
        out.append(f'<div class="col" data-tip="{e(tip(p))}">{line}{bar}</div>')
        spoken.append(f"{day(d)} {say(v)}")
    middle = f"<span>{day(dates[n // 2])}</span>" if n > 6 else ""
    return (f'<div class="chart" role="img" aria-label="{e(what)}: {e(", ".join(spoken))}"><div class="cols">{"".join(out)}</div>'
            f'<div class="axis"><span>{day(dates[0])}</span>{middle}<span>{day(dates[-1])}</span></div></div>')


def line(series: dict, what: str) -> str:
    """A count over time, each point at its own date. A day with no record breaks
    the line rather than being drawn through."""
    points = [(datetime.date.fromisoformat(p["date"]), p["cards"]) for p in series["points"]]
    first, last = points[0][0], points[-1][0]
    span = (last - first).days or 1
    low, high = min(v for _, v in points), max(v for _, v in points)
    low, high = low - max(1, (high - low) * 0.15), high + max(1, (high - low) * 0.05)
    x, y = (lambda d: 1000 * (d - first).days / span), (lambda v: 100 - 100 * (v - low) / (high - low))
    runs: list = []
    for d, v in points:
        if not runs or (d - runs[-1][-1][0]).days > 1:
            runs.append([])
        runs[-1].append((d, v))
    drawn = []
    for run in runs:
        at = " ".join(f"{x(d):.1f},{y(v):.1f}" for d, v in run)
        drawn.append(f'<polygon class="area" points="{x(run[0][0]):.1f},100 {at} {x(run[-1][0]):.1f},100"/><polyline class="ln" points="{at}"/>')
    alone = [r[0] for r in runs if len(r) == 1]
    dots = "".join(f'<i class="dot" style="left:{x(d) / 10:.2f}%;top:{y(v):.1f}%"></i>'
                   for d, v in dict.fromkeys([points[0], points[-1]] + alone))
    hits = "".join(f'<i class="hit" style="left:{x(d) / 10:.2f}%;width:{100 / (span + 1):.2f}%" data-tip="{day(d)}: {plural(v, "card")}"></i>'
                   for d, v in points)
    ends = (f'<b class="at0" style="top:{y(points[0][1]):.1f}%">{points[0][1]:,}</b>' if len(points) > 1 else "") + (
        f'<b class="at1" style="top:{y(points[-1][1]):.1f}%">{points[-1][1]:,}</b>')
    spoken = ", ".join(f"{day(d)} {v:,}" for d, v in points)
    axis = f"<span>{day(first)}</span><span>{day(last)}</span>" if len(points) > 1 else f"<span></span><span>{day(last)}</span>"
    return (f'<div class="chart" role="img" aria-label="{e(what)}: {spoken}"><div class="plot">'
            f'<svg viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true">{"".join(drawn)}</svg>{dots}{ends}{hits}</div>'
            f'<div class="axis">{axis}</div></div>')


# ── a card for each link ─────────────────────────────────────────────────────
#
# Each gives what the card says and draws from its row's numbers. `None` for
# what it says means the row's reason says it.

def _capture(r: dict, f: dict, page: dict) -> tuple:
    said = "A made-up session went in, and its card came out. The daemon’s own daily test passed too."
    return (said if r["state"] == PROVEN else None), steps(f.get("stages"), quiet=r["state"] == PROVEN)


def _search(r: dict, f: dict, page: dict) -> tuple:
    said = ("The test card was found, and hidden from other sessions. The nightly search test found no loss, and the "
            "index is up to date.")
    if f.get("slow"):
        said += " <strong>The first try ran out of time, so a real session would have missed the card.</strong>"
    return (said if r["state"] == PROVEN else None), steps(f.get("stages"), quiet=r["state"] == PROVEN)


def _shape(r: dict, f: dict, page: dict) -> tuple:
    if r["state"] == PROVEN and f.get("notes") is not None:
        return f'<strong class="big">{f["notes"]:,}</strong> notes, all readable.', ""
    return None, ""


def _quality(r: dict, f: dict, page: dict) -> tuple:
    if not f:
        return None, ""
    parts = ([f'<strong>{f["new_good"]} of {f["new"]}</strong> new cards are good'] if f["new"] else ["there was no new card to grade"]) + (
        [f'<strong>{f["older_true"]} of {f["older"]}</strong> older ones still true'] if f["older"] else ["there was no older card to check"])
    said = f"Graded on {day(datetime.date.fromtimestamp(r['at']))}: {', '.join(parts)}."
    if f["older"]:
        n = f["older_compared"]
        said += f" {'All' if n == f['older'] else n or 'None'} of those {f['older']} had newer notes to compare with."
    groups = [(f["new_good"], f["new"], "new cards good", "New cards"), (f["older_true"], f["older"], "older cards still true", "Older cards")]
    return said, '<div class="two draw">' + "".join(
        f"<div>{pebbles(good, of, what)}<small>{name}</small></div>" for good, of, what, name in groups if of) + "</div>"


def _dreaming(r: dict, f: dict, page: dict) -> tuple:
    if not f or not f["had"]:
        return None, ""
    if r["state"] == UNCHECKED:
        return None, pebbles(f["kept"], f["had"], "answers kept")
    n = f.get("changed")
    changed = f", while changing {plural(n, 'card')}" if n else ", and no card changed" if n == 0 else ""
    return (f'Kept <strong>{f["kept"]} of {f["had"]}</strong> answers it had{changed}.', pebbles(f["kept"], f["had"], "answers kept"))


def _recall(r: dict, f: dict, page: dict) -> tuple:
    if not f:
        return None, ""
    counts = ((f["missed"], "missed"), (f["given_unused"], "shown, not used"), (f["unknown"], "can’t tell"))
    total, nights = sum(n for n, _ in counts), "the last 7 nights" if f["nights"] == 7 else f"{plural(f['nights'], 'night')} of the last 7"
    said = f"In {nights}, dreaming listed {plural(total, 'card') if total else 'no card'} that a session might have used."
    seg = '<div class="seg draw">' + "".join(
        f'<div style="flex-grow:{n}"><b>{n:,}</b><span>{what}</span></div>' for n, what in counts) + "</div>" if total else ""
    if r["state"] == UNCHECKED:
        seg += ('<p class="ask">These counts wait for you to accept how they are sorted.</p>'
                "<small>To accept, set plugins.autonomy.recall_counts_accepted to the day’s date.</small>")
    return said, seg


def _failed_hooks(s: Optional[dict]) -> str:
    title = "Failed hook runs a day"
    if s is None:
        return "<small>The count of failed hook runs a day can’t be read.</small>"
    if not s["points"]:
        return ""
    if not any(p["failed"] for p in s["points"]):
        n = len(s["points"])
        return f"<small>No hook failed on {'the only day' if n == 1 else f'any of the {n} days'} on record since {day(s['points'][0]['date'])}.</small>"
    return f"<h4>{title}</h4>" + columns(
        s, title, lambda p: p["failed"], lambda v: f"{v:,}",
        lambda p: f"{day(p['date'])}: {p['failed']:,} failed of {plural(p['runs'], 'hook run')}")


def _how(by_exit: dict, failed: int) -> str:
    """How the hooks failed. What is said of all of them is true of each."""
    ways: dict = {}
    for code, n in by_exit.items():
        ways[EXITS[code]] = ways.get(EXITS[code], 0) + n
    if len(ways) == 1:
        way = next(iter(ways))
        return f" {way[:1].upper()}{way[1:]}." if failed == 1 else f" Each time, {way}."
    return " " + "; ".join(f"{n:,} {'time' if n == 1 else 'times'} {way}" for way, n in sorted(ways.items(), key=lambda w: -w[1])) + "."


def _crickets(r: dict, f: dict, page: dict) -> tuple:
    chart = _failed_hooks(page["series"]["failed_hooks"])
    if not f:
        return None, chart
    when, failed, runs = day(f["date"]), f["failed"], f["runs"]
    if failed:
        said = f'<strong class="big">{failed:,}</strong> of {plural(runs, "hook run")} failed on {when}.' + _how(f["by_exit"], failed)
    else:
        said = f"No hook failed on {when}, in {plural(runs, 'run')}." if runs else f"No hook ran on {when}."
    if f["doctor"] and not f["doctor"]["fail"]:
        said += " The machinery doctor found no failure."
    if f["refused"]:
        said += f" A guard said no {plural(f['refused'], 'time')}, which is its job."
    chips = '<ul class="caps draw">' + "".join(
        f"<li><b>{n:,}</b> {EVENTS[k]}</li>" for k, n in f["by_event"].items()) + "</ul>" if failed else ""
    which = _sentence(r.get("detail") or "", page["at"])
    if len(which) > LONG / 2:
        which = f'<details class="why"><summary><span class="more">Which hooks failed</span></summary><p>{e(which)}</p></details>'
    elif which:
        which = f'<p class="why">{e(which)}</p>'
    return said, chips + which + chart


def _missed(gaps: list, now: float) -> str:
    """Every run missed in the last week, each with its reason."""
    items = [f'<li><b>{e(g["job"])}</b> <span class="due">due {ago_date(g["due_at"])}{", not run since" if g["still"] else "" if g["run_since"] else ", switched off since"}</span>'
             f"<span>{e(_sentence(g['why'], now))}</span></li>" for g in gaps]
    more = items[MISSED_SHOWN:]
    return f'<ul class="missed">{"".join(items[:MISSED_SHOWN])}</ul>' + (
        f'<details class="why"><summary><span class="more">{len(more)} more</span></summary><ul class="missed">{"".join(more)}</ul></details>'
        if more else "")


def ago_date(at: float) -> str:
    t = datetime.datetime.fromtimestamp(at)
    return f"{day(t.date())}, {t:%H:%M}"


def _jobs(r: dict, f: dict, page: dict) -> tuple:
    gaps = page["missed"] or []
    listed = f"<h4>Runs missed</h4>{_missed(gaps, page['at'])}" if gaps else ""
    if not f:
        return None, listed
    n, older, bad = f["missed"], f["older"], f["broken"]
    said = f'<strong class="big">{n:,}</strong> missed in 7 days'
    if older:
        said += f", and {older:,} before that, not run since"
    elif n and all(g["run_since"] for g in gaps):
        said += ", and run since"
    elif n and not any(g["still"] for g in gaps):
        said += ", and run since or switched off"
    return f"{said}." + (f" {plural(bad, 'job')} {'needs' if bad == 1 else 'need'} a look." if bad else ""), listed


CARDS = {"jobs": _jobs, "capture": _capture, "card_shape": _shape, "card_quality": _quality, "dreaming": _dreaming,
         "search": _search, "recall": _recall, "crickets": _crickets}


def card(r: dict, page: dict) -> str:
    state, kind = r["state"], LOOK[r["state"]][0]
    said, body = CARDS[r["key"]](r, r.get("facts") or {}, page)
    # What the numbers can't say, the row's own reason does. The recall card says
    # in full what it is waiting for.
    told = state == PROVEN or (r["key"] == "recall" and state == UNCHECKED)
    if said is None:
        why = reason(r["why"], page["at"], lead=True)
    else:
        why = "" if told else reason(r.get("finding", r["why"]), page["at"], name_first=state == FAILED and r["key"] in ("jobs", "card_quality"))
    until = f' data-until="{int(r["until"])}"' if r["until"] is not None else ""
    return (f'<article class="card {kind}" id="card-{r["key"]}" data-state="{state}"{until}><header><h3>{e(r["name"])}</h3>'
            f'{pill(kind, word(r))}{_time(r, page["at"])}</header>{f"<p>{said}</p>" if said else ""}{why}{body}</article>')


# ── the rest of the page ─────────────────────────────────────────────────────

UNREAD = "the drills can’t be read"


def _unseen(page: dict) -> tuple:
    """How many drills went unseen, and whether their record can't be read at
    all, which says nothing about what they saw."""
    failed = [d for d in page["drills"] if d["state"] == FAILED]
    return sum(d["at"] is not None for d in failed), any(d["at"] is None for d in failed)


def _head(page: dict) -> str:
    rows = page["rows"]
    missed_drills, unread = _unseen(page)
    worst = next(s for s in WORST_FIRST if any(r["state"] == s for r in rows) or (s == FAILED and (missed_drills or unread)))
    top = [r for r in rows if r["state"] == worst]
    shown = NO_PROOF if top and all(word(r) == NO_PROOF for r in top) else LOOK[worst][1]
    counts: dict = {}
    for r in sorted(rows, key=lambda r: WORST_FIRST.index(r["state"])):
        if r["state"] != PROVEN:
            counts[word(r).lower()] = counts.get(word(r).lower(), 0) + 1
    said = [f"<b>{sum(r['state'] == PROVEN for r in rows)}</b> of {len(rows)} proven"] + [f"<b>{n}</b> {w}" for w, n in counts.items()]
    if missed_drills:
        said.append(f"<b>{missed_drills}</b> {'drill' if missed_drills == 1 else 'drills'} failed")
    if unread:
        said.append(UNREAD)
    t = datetime.datetime.fromtimestamp(page["at"])
    return (f'<header class="top"><span id="worst">{pill(LOOK[worst][0], shown)}</span><h1>Does AgentM work?</h1>'
            f'<span class="sum" id="sum">{" · ".join(said)}</span><span class="built">Built {day(t.date())}, {t:%H:%M} · every hour</span></header>')


def _path(page: dict) -> str:
    rows, now = {r["key"]: r for r in page["rows"]}, page["at"]

    def stop(tag: str, key: str, name: str, what: str, inner: Callable) -> str:
        r = rows[key]
        until = f' data-until="{int(r["until"])}"' if r["until"] is not None else ""
        return f'<{tag} class="{LOOK[r["state"]][0]}" data-stop data-state="{r["state"]}"{until}>{inner(r, name, what)}</{tag}>'

    def on_path(r: dict, name: str, what: str) -> str:
        when = _time(r, now) if r["at"] is not None else ""
        return (f'<b class="at">{icon(LOOK[r["state"]][0], 22)}</b><strong>{name}</strong><span class="what">{what}</span>'
                f'<em><span class="word">{word(r)}</span>{" · " + when if when else ""}</em>')

    def under(r: dict, name: str, what: str) -> str:
        return (f'{icon(LOOK[r["state"]][0], 20)}<strong>{name}</strong><span class="what">{what}</span>'
                f'<em class="word">{word(r)}</em>')
    return ('<section class="hero"><div class="cap2"><h2>The path a memory takes</h2><span>Each stop shows its newest proof</span></div>'
            f'<ol class="path">{"".join(stop("li", *s, on_path) for s in PATH)}</ol>'
            f'<div class="ground">{"".join(stop("div", *s, under) for s in GROUND)}</div></section>')


def _drills(page: dict) -> str:
    names = {r["key"]: r["name"] for r in page["rows"]}
    drills, caught = page["drills"], sum(d["state"] == PROVEN for d in page["drills"])
    at = max((d["at"] for d in drills if d["at"] is not None), default=None)
    if not any(d["ran"] for d in drills):
        said = "Once a week, six faults are planted in a scratch copy. That has not run yet."
    elif at is None:
        said = e(_sentence(drills[0]["why"], page["at"]))
    elif any(d["state"] != STALE for d in drills):
        said = f"{caught} of {len(drills)} planted faults caught"
        said += f" · {_time({'at': at, 'state': PROVEN}, page['at'])} · weekly"
    else:
        said = f"The weekly drills last ran {ago(at, page['at'])}, too long ago to count."
    tiles, whys = [], []
    for d in drills:
        kind = LOOK[d["state"]][0]
        if d["state"] == STALE or d["at"] is None:
            text = "not run yet" if not d["ran"] else "no result" if d["until"] is None or d["at"] is None else "out of date"
        else:
            text = f"{'' if d['state'] == PROVEN else 'not '}seen on {names[d['row']]}"
        until = f' data-until="{int(d["until"])}"' if d["until"] is not None else ""
        tiles.append(f'<div class="{kind}" data-drill data-state="{d["state"]}"{until}{" data-unread" if d["state"] == FAILED and d["at"] is None else ""}>{icon(kind, 20)}<strong>{e(d["name"])}</strong>'
                     f'<span class="word">{e(text)}</span></div>')
        whys.append((d, f"<b>{e(d['name'])}.</b> {e(_sentence(d['why'], page['at']))}"))
    failed = "".join(f'<p class="why unseen">{w}</p>' for d, w in whys if d["state"] == FAILED and d["at"] is not None)
    rest = [w for d, w in whys if d["state"] != FAILED and d["at"] is not None]
    seen = (f'<details class="why"><summary><span class="more">What each link said</span></summary>{"".join(f"<p>{w}</p>" for w in rest)}</details>'
            if rest else "")
    return (f'<article class="card drill" id="drills"><header><h3>Would this page notice?</h3></header><p id="drilled">{said}</p>'
            f'{failed}<div class="dg">{"".join(tiles)}</div>{seen}</article>')


def _chart_card(title: str, said: str, chart: str = "") -> str:
    return f'<article class="card"><header><h3>{title}</h3></header><p>{said}</p>{chart}</article>'


UNREADABLE = "The record can’t be read, so there is nothing to draw."


def _cards_chart(s: Optional[dict]) -> str:
    title = "Cards in memory"
    if s is None:
        return _chart_card(title, UNREADABLE)
    if not s["points"]:
        return _chart_card(title, "No count in the last 30 days.")
    first, last = s["points"][0], s["points"][-1]
    if len(s["points"]) == 1:
        return _chart_card(title, f"{plural(last['cards'], 'card')} on {day(last['date'])}, the only count so far.", line(s, title))
    days = (datetime.date.fromisoformat(last["date"]) - datetime.date.fromisoformat(first["date"])).days
    n = last["cards"] - first["cards"]
    said = f"{abs(n):,} {'more' if n > 0 else 'fewer'} in {plural(days, 'day')}." if n else f"The same number as {plural(days, 'day')} before."
    return _chart_card(title, said, line(s, title))


def _money(v: float) -> str:
    return f"${v:,.0f}" if v >= 10 and round(v, 2) == round(v) or v >= 100 else f"${v:,.2f}"


def _cost_chart(s: Optional[dict]) -> str:
    title = "What the nights cost"
    if s is None:
        return _chart_card(title, UNREADABLE)
    if not s["points"]:
        return _chart_card(title, "No night has kept its cost yet.")
    last, over = s["points"][-1], sum(p["spent_usd"] > p["cap_usd"] for p in s["points"])
    said = (f"{_money(last['spent_usd'])} on the night of {day(last['date'])}, "
            f"{'over' if last['spent_usd'] > last['cap_usd'] else 'within'} its limit of {_money(last['cap_usd'])}.")
    said += f" {over} of {plural(len(s['points']), 'night')} went over." if over else ""
    return _chart_card(title, said, columns(
        s, "Cost of each night", lambda p: p["spent_usd"], _money,
        lambda p: f"Night of {day(p['date'])}: {_money(p['spent_usd'])}, limit {_money(p['cap_usd'])}",
        cap=lambda p: p["cap_usd"], hot=lambda p: p["spent_usd"] > p["cap_usd"]))


def _jobs_chart(s: Optional[dict]) -> str:
    title = "Jobs run each day"
    if s is None:
        return _chart_card(title, UNREADABLE)
    if not s["points"]:
        return _chart_card(title, "No job has run on a full day yet.")
    got, dates = {p["date"]: p for p in s["points"]}, _dates(s)
    runs, faults = (sum(p[k] for p in s["points"]) for k in ("runs", "faults"))
    said = (f"{plural(runs, 'run')} from {day(dates[0])} to {day(dates[-1])}, {faults if faults else 'none'} ended in a fault. "
            "Runs above, day of the month below.")
    tiles, spoken = [], []
    for d in dates:
        p, n = got.get(d), datetime.date.fromisoformat(d).day
        if p is None:
            tiles.append(f'<div class="none" data-tip="{day(d)}: no record">{icon("none", 18)}<b>&nbsp;</b><span>{n}</span></div>')
            spoken.append(f"{day(d)} no record")
            continue
        kind, tip = ("act" if p["faults"] else "ok"), f"{day(d)}: {plural(p['runs'], 'run')}, {p['faults'] or 'none'} ended in a fault"
        tiles.append(f'<div class="{kind}" data-tip="{tip}">{icon(kind, 18)}<b>{p["runs"]:,}</b><span>{n}</span></div>')
        spoken.append(tip)
    return _chart_card(title, said, f'<div class="days" role="img" aria-label="{title}: {"; ".join(spoken)}">{"".join(tiles)}</div>')


def render(page: dict, cap: str = "") -> str:
    """The page. `cap` is what to say when the spending cap stopped the checks."""
    rows = page["rows"]
    by_key = {r["key"]: r for r in rows}
    needs = sorted((r for r in rows if r["state"] != PROVEN), key=lambda r: WORST_FIRST.index(r["state"]))
    fine = [by_key[k] for k in WORKING if k in by_key and by_key[k]["state"] == PROVEN]
    small = [r for r in fine if r["key"] in SMALL and not (r["key"] == "jobs" and page["missed"])]
    small = small if len(small) == 2 else []
    calm = '<article class="card calm" id="calm"' + (" hidden" if needs or any(_unseen(page)) else "") + '><p>Nothing. Every link has fresh proof that it works.</p></article>'
    working = "".join(card(r, page) for r in fine if r not in small) + (
        f'<div class="pair">{"".join(card(r, page) for r in small)}</div>' if small else "")
    s = page["series"]
    parts = [
        _head(page),
        f'<section class="note" role="status">{icon("look", 20)}<p>{e(_plain(cap, page["at"]))}</p></section>' if cap else "",
        _path(page),
        f'<div class="grid{"" if fine else " full"}"><section id="needs"><h2>Needs a look</h2><div class="cards">{calm}'
        f'{"".join(card(r, page) for r in needs)}{_drills(page)}</div></section>',
        f'<section id="working"><h2>Working</h2>{working}</section>' if fine else "",
        f"<section><h2>Over time</h2>{_cards_chart(s['cards'])}{_cost_chart(s['night_cost'])}{_jobs_chart(s['job_runs'])}</section></div>",
        '<footer><b>Proven</b>: fresh evidence that it worked. <b>Failed</b>: evidence that it did not. <b>Out of date</b>: no evidence '
        "recent enough to say. <b>Unchecked</b>: fresh, but nobody has accepted the counts, or there was nothing to check.</footer>",
    ]
    return ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><title>Does AgentM work?</title>'
            f"<style>{_CSS}</style></head><body><main>{''.join(parts)}</main>"
            f'{"".join(f"<template id=i-{k}>{icon(k)}</template>" for k in ("ok", "act", "look", "old"))}<div id="tip" hidden></div><script>{_JS}</script></body></html>\n')


# ── the look: Soft Ceramic, light and dark ───────────────────────────────────

_LIGHT = ("--bg:#eef2ef;--card:#fff;--ink:#1b211e;--mut:#4f5a54;--line:#d5ddd8;--act:#8b1e24;--actin:#fff7f5;--actsub:#ffdad7;"
          "--actwell:#74161c;--look:#fbf0d9;--lookin:#563004;--lookwell:#f1dfb9;--ok:#e0f0e6;--okin:#164a30;--okwell:#c9e4d4;"
          "--green:#1e6b47;--hot:#b3262e;--old:#e3e7e4;--oldin:#414a45;--oldwell:#d3dad6;--sh:0 1px 2px #1b211e0d,0 6px 20px #1b211e12;"
          "color-scheme:light")
_DARK = ("--bg:#111513;--card:#1b211e;--ink:#edf2ee;--mut:#a4b0a8;--line:#36403a;--act:#5e161c;--actin:#ffebe9;--actsub:#f7b5b0;"
         "--actwell:#7a2229;--look:#2e2312;--lookin:#f8ce7d;--lookwell:#45351b;--ok:#162b1f;--okin:#8ee0b0;--okwell:#1f4230;"
         "--green:#5cbd8b;--hot:#e8747a;--old:#262c29;--oldin:#b7c1bb;--oldwell:#38403c;--sh:none;color-scheme:dark")
_CSS = ":root{" + _LIGHT + "}@media(prefers-color-scheme:dark){:root{" + _DARK + "}}" + """
*{box-sizing:border-box;margin:0}
[hidden]{display:none!important}
body{background:var(--bg);color:var(--ink);font:16px/1.45 ui-rounded,"SF Pro Rounded",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
main{max-width:1440px;margin:0 auto;padding:22px 24px 40px}
.ic{fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;flex:none}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
h1{font-size:28px;letter-spacing:-.02em}h2{font-size:19px;letter-spacing:-.01em}h3{font-size:19px;letter-spacing:-.01em}
h4{font-size:13px;font-weight:600;margin:16px 0 2px}small{font-size:13px;color:var(--mut);display:block;margin-top:6px}em{font-style:normal}
.top{display:flex;align-items:center;gap:8px 14px;flex-wrap:wrap;margin-bottom:18px}.top>span{display:inline-flex}
.top .sum{display:block;color:var(--mut)}.sum b{color:var(--ink)}.built{margin-left:auto;color:var(--mut);font-size:14px}
.pill{display:inline-flex;align-items:center;gap:6px;padding:5px 12px 5px 9px;border-radius:99px;font-size:14px;font-weight:650;white-space:nowrap}
.pill.ok{background:var(--okwell);color:var(--okin)}.pill.act{background:var(--act);color:var(--actin)}.pill.look{background:var(--lookwell);color:var(--lookin)}.pill.old{background:var(--oldwell);color:var(--oldin)}
.card.act .pill{background:var(--actwell)}
.note{display:flex;gap:12px;align-items:flex-start;background:var(--look);color:var(--lookin);border-radius:18px;padding:14px 18px;margin-bottom:14px}.note .ic{margin-top:2px}
.hero{background:var(--card);border-radius:24px;padding:22px 24px;box-shadow:var(--sh)}
.cap2{display:flex;align-items:baseline;gap:2px 14px;flex-wrap:wrap;margin-bottom:18px}.cap2 span{color:var(--mut);font-size:14px}
.path{list-style:none;padding:0;display:grid;grid-template-columns:repeat(6,1fr)}
.path li{position:relative;display:flex;flex-direction:column;align-items:center;text-align:center;padding:0 10px}
.path li+li:before{content:"";position:absolute;top:27px;right:calc(50% + 34px);width:calc(100% - 68px);height:4px;border-radius:4px;background:var(--line)}
.at{width:56px;height:56px;border-radius:20px;display:grid;place-items:center;margin-bottom:10px;background:var(--okwell);color:var(--okin)}
.path .act .at{background:var(--act);color:var(--actin)}.path .look .at{background:var(--lookwell);color:var(--lookin)}.path .old .at{background:var(--old);color:var(--oldin)}
.path strong{font-size:17px}.path .what{color:var(--mut);font-size:14px;line-height:1.35;margin:2px 0 6px;max-width:160px}
.path em{font-size:13px;font-weight:600;color:var(--mut)}.path .look em{color:var(--lookin)}.path .act em{color:var(--hot)}
.ground{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:20px}
.ground div{display:flex;align-items:center;gap:10px;border-radius:16px;padding:12px 16px}
.ground strong{white-space:nowrap}.ground .what{font-size:14px}.ground em{margin-left:auto;font-size:13px;font-weight:600;white-space:nowrap}
.ground .ok,.dg .ok,.days .ok{background:var(--ok);color:var(--okin)}.ground .act,.dg .act,.days .act{background:var(--act);color:var(--actin)}
.ground .look,.dg .look{background:var(--look);color:var(--lookin)}.ground .old,.dg .old{background:var(--old);color:var(--oldin)}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:20px;margin:26px 0 10px}.grid>section>h2{margin:0 0 12px 6px}
.full #needs{grid-column:span 2}.full .cards{columns:2;column-gap:20px}.full .cards>*{break-inside:avoid}
.card{background:var(--card);border-radius:24px;padding:18px 20px;box-shadow:var(--sh);margin-bottom:14px}
.card header{display:flex;align-items:center;gap:4px 10px;flex-wrap:wrap;margin-bottom:6px}
.card time{font-size:13px;color:var(--mut);white-space:nowrap}.card header time{margin-left:auto}.card p time{font-size:inherit;color:inherit}
.card.act{background:var(--act);color:var(--actin)}.card.act time,.card.act h4,.card.act small{color:var(--actsub)}
.card.look{background:var(--look);color:var(--lookin)}.card.look time,.card.look small{color:inherit}
.card.old{background:var(--old);color:var(--oldin)}.card.old time,.card.old small{color:inherit}
.calm{background:var(--ok);color:var(--okin)}
.big{font-size:34px;line-height:1.1;letter-spacing:-.02em;margin-right:2px}
.why{font-size:15px;margin-top:8px}.why.lead{font-size:16px;margin-top:0}.why p{margin-top:8px}
summary{cursor:pointer;list-style:none}summary::-webkit-details-marker{display:none}.more{font-weight:650;text-decoration:underline;text-underline-offset:3px;white-space:nowrap}
details.why[open]>summary{margin-bottom:6px}
.caps{list-style:none;padding:0;display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}.caps li{background:var(--actwell);border-radius:12px;padding:6px 12px;font-size:14px}
.missed{list-style:none;padding:0;margin-top:8px;display:grid;gap:10px;font-size:14px}.missed span{display:block}.missed .due{display:inline}
.chart{margin-top:10px}.cols{display:flex;height:128px;padding-top:24px;border-bottom:1px solid var(--line)}
.card.act .cols,.card.act .plot{border-color:#ffffff40}
.col{position:relative;flex:1;height:100%;display:flex;align-items:flex-end;justify-content:center}
.bar{position:relative;display:block;width:64%;max-width:26px;border-radius:4px 4px 0 0;background:var(--green)}.bar.hot{background:var(--hot)}
.bar b,.plot b{position:absolute;font-size:14px;font-style:normal;line-height:1;white-space:nowrap}.bar b{bottom:calc(100% + 5px);left:50%;transform:translateX(-50%)}
.col:last-child .bar b{left:auto;right:0;transform:none}
.zero{font-style:normal;font-size:13px;line-height:1;padding-bottom:3px;color:var(--mut)}
.col.none:after{content:"";width:64%;max-width:26px;height:14px;border:1.5px dashed var(--mut);border-bottom:0;border-radius:4px 4px 0 0;opacity:.6}
.cap{position:absolute;left:0;right:0;border-top:1.5px dashed var(--mut)}.cap b{position:absolute;bottom:4px;left:0;font-size:13px;font-weight:400;line-height:1;color:var(--mut);white-space:nowrap;font-style:normal}.cap .end{left:auto;right:0}
.axis{display:flex;justify-content:space-between;gap:8px;font-size:13px;color:var(--mut);margin-top:5px}
.card.act .bar{background:var(--actsub)}.card.act .axis,.card.act .zero{color:var(--actsub)}.card.act .col.none:after{border-color:var(--actsub)}
.card.look .bar{background:var(--lookin)}.card.look .axis,.card.look .zero{color:inherit}.card.old .bar{background:var(--oldin)}.card.old .axis,.card.old .zero{color:inherit}
.plot{position:relative;height:130px;margin:26px 6px 0;border-bottom:1px solid var(--line)}.plot svg{position:absolute;inset:0;width:100%;height:100%;overflow:visible}
.ln{fill:none;stroke:var(--green);stroke-width:3;stroke-linejoin:round;stroke-linecap:round;vector-effect:non-scaling-stroke}.area{fill:var(--green);opacity:.12}
.dot{position:absolute;width:11px;height:11px;margin:-5.5px;border-radius:50%;background:var(--green);border:2px solid var(--card)}
.at0{left:-6px;transform:translateY(-24px)}.at1{right:-6px;transform:translateY(-24px)}
.hit{position:absolute;top:0;bottom:0;transform:translateX(-50%)}.hit:hover,.col:hover{background:color-mix(in srgb,currentColor 7%,transparent)}
.seg{display:flex;gap:3px;margin:14px 0 12px}.seg div{flex:0 1 88px;background:var(--lookwell);color:var(--lookin);padding:10px 12px;min-width:80px;border-radius:6px}
.seg:last-child{margin-bottom:0}.seg div:first-child{border-radius:16px 6px 6px 16px;background:var(--lookin);color:var(--look)}.seg div:last-child{border-radius:6px 16px 16px 6px}
.card.ok .seg div{background:var(--ok);color:var(--okin)}.card.ok .seg div:first-child{background:var(--okin);color:var(--ok)}
.seg b{display:block;font-size:24px;line-height:1.1}.seg span{display:block;font-size:13px;line-height:1.3;overflow-wrap:normal}.ask{font-weight:600;font-size:15px}
.peb{display:grid;grid-template-columns:repeat(auto-fill,18px);gap:7px;margin-top:12px}.peb i{width:18px;height:18px;border-radius:7px}
.on{background:var(--green)}.off{border:2px solid var(--hot)}.card.act .on{background:var(--actsub)}.card.act .off{border-color:var(--actsub)}
.card.look .on{background:var(--lookin)}.card.look .off{border-color:var(--lookin)}.card.old .on{background:var(--oldin)}.card.old .off{border-color:var(--oldin)}
.two{display:flex;flex-wrap:wrap;gap:4px 26px}.two .peb{grid-template-columns:repeat(5,22px)}.two i{width:22px;height:22px}
.steps{list-style:none;padding:0;display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-top:12px}
.steps li{position:relative;background:var(--ok);color:var(--okin);border-radius:14px;padding:9px 2px;display:flex;flex-direction:column;align-items:center;gap:3px;font-size:13px;font-weight:600;overflow-wrap:normal}
.steps .bad{background:var(--act);color:var(--actin)}.steps .skip{background:none;color:inherit;border:1.5px dashed currentColor;font-weight:400}
.card.act .steps li{background:var(--actwell);color:var(--actin)}.card.act .steps .bad{background:var(--actin);color:var(--act)}.card.act .steps .skip{background:none}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:14px}.pair h3{flex-basis:100%}.pair>:only-child{grid-column:span 2}
.days{display:grid;grid-template-columns:repeat(7,1fr);gap:6px;margin-top:12px}
.days div{border-radius:14px;padding:8px 2px;display:flex;flex-direction:column;align-items:center;font-size:13px}.days b{font-size:17px}
.days .none{border:1.5px dashed var(--line);color:var(--mut)}
.dg{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:12px}.dg div{border-radius:16px;padding:11px 13px;display:flex;flex-direction:column;gap:4px}.dg span{font-size:14px}
.flipped .draw{display:none}
footer{color:var(--mut);font-size:13px;margin:6px 6px 0}footer b{color:var(--ink)}
#tip{position:fixed;background:var(--ink);color:var(--bg);padding:6px 11px;border-radius:10px;font-size:14px;pointer-events:none;max-width:calc(100vw - 16px);z-index:9}
@media(max-width:1050px){.grid{grid-template-columns:minmax(0,1fr)}.full #needs{grid-column:auto}}
@media(max-width:700px){main{padding:14px 12px 30px}h1{font-size:23px}.built{margin-left:0}.hero{padding:18px 16px}.full .cards{columns:1}
.path{grid-template-columns:minmax(0,1fr);gap:16px}.path li{display:grid;grid-template-columns:48px 1fr auto;column-gap:12px;text-align:left;padding:0;align-items:center}
.path .at{width:48px;height:48px;border-radius:17px;grid-row:1/3;margin:0}.path .what{grid-column:2/4;margin:0;max-width:none}.path em{grid-column:3;grid-row:1}
.path li+li:before{top:-16px;left:22px;right:auto;width:4px;height:16px}.ground{grid-template-columns:minmax(0,1fr)}.ground .what{display:none}}
@media(prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
"""

# What the page does while it is open: ages every link past its `until` as
# `proof_page.aged` would, keeps its times current, and shows a value on hover.
_JS = """
(function(){
var M='Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' '),D=document;
function all(q,r){return Array.prototype.slice.call((r||D).querySelectorAll(q))}
function id(n){return D.getElementById(n)}
function two(n){return(n<10?'0':'')+n}
function date(t){var d=new Date(t*1000);return d.getDate()+' '+M[d.getMonth()]}
function clock(t){var d=new Date(t*1000);return date(t)+', '+two(d.getHours())+':'+two(d.getMinutes())}
function ago(t,now){var d=new Date(t*1000),m=(now-t)/60;
 if(!d.getHours()&&!d.getMinutes()&&!d.getSeconds())return'for '+date(t);
 if(m>=-60&&m<2)return'just now';if(m>0&&m<90)return Math.round(m)+' min ago';if(m>0&&m<1440)return Math.round(m/60)+' h ago';return clock(t)}
function setIcon(n,k){var s=n.querySelector('.ic'),o=id('i-'+k).content.firstChild.cloneNode(true);
 if(s){o.setAttribute('width',s.getAttribute('width'));o.setAttribute('height',s.getAttribute('height'));s.replaceWith(o)}}
function flip(n){var was=n.dataset.state,said=n.querySelector('.word');n.dataset.state='STALE';
 n.classList.remove('ok','act','look');n.classList.add('old');
 if(n.classList.contains('card')){var p=D.createElement('p');p.className='gone';
  p.textContent='Out of date since '+clock(+n.dataset.until)+'. What it said until then:';
  var pill=n.querySelector('.pill');pill.className='pill old';setIcon(pill,'old');n.classList.add('flipped');
  n.insertBefore(p,n.querySelector('header').nextSibling);
  if(was==='PROVEN'){var to=id('needs').querySelector('.cards'),at=to.querySelector('.card.look,#drills');to.insertBefore(n,at);
   if(!id('working').querySelector('.card'))id('working').hidden=true}
 }else setIcon(n,'old');
 said.textContent='Out of date'}
function recount(){var stops=all('[data-stop]'),drills=all('[data-drill]'),n={},s=id('sum'),missed,unread;
 stops.forEach(function(x){var w=x.querySelector('.word').textContent.toLowerCase();n[w]=(n[w]||0)+1});
 unread=drills.some(function(x){return x.dataset.state==='FAILED'&&'unread'in x.dataset});
 missed=unread?0:drills.filter(function(x){return x.dataset.state==='FAILED'}).length;
 var said=[[n.proven||0,'of '+stops.length+' proven']].concat(['failed','out of date','no proof','unchecked'].map(function(w){return[n[w],w]}),[
  [missed,missed===1?'drill failed':'drills failed']]).filter(function(x,i){return!i||x[0]});
 s.textContent='';said.forEach(function(x,i){var b=D.createElement('b');b.textContent=x[0];if(i)s.append(' \\u00b7 ');s.append(b,' '+x[1])});
 if(unread)s.append(' \\u00b7 UNREAD');
 var bad=missed||unread,w=bad||n.failed?'Failed':n['out of date']?'Out of date':n['no proof']?'No proof':n.unchecked?'Unchecked':'Proven',
  k={Failed:'act',Unchecked:'look',Proven:'ok'}[w]||'old',p=id('worst').querySelector('.pill');
 p.className='pill '+k;setIcon(p,k);p.querySelector('.word').textContent=w;
 id('calm').hidden=bad||n.proven!==stops.length;
 if(drills.length&&drills.every(function(x){return x.dataset.state==='STALE'})&&drills.some(function(x){return x.dataset.until})){
  id('drilled').textContent='The last drills are too old to count.';all('.unseen').forEach(function(x){x.hidden=true})}}
function tick(){var now=Date.now()/1000,late=all('[data-until]').filter(function(n){return n.dataset.state!=='STALE'&&now>=+n.dataset.until});
 all('time[data-at]').forEach(function(n){n.textContent=ago(+n.dataset.at,now)});
 if(late.length){late.forEach(flip);recount()}}
tick();setInterval(tick,60000);
var t=id('tip');
D.addEventListener('mousemove',function(v){var n=v.target.closest&&v.target.closest('[data-tip]');if(!n){t.hidden=true;return}
 t.textContent=n.dataset.tip;t.hidden=false;t.style.left=Math.max(8,Math.min(innerWidth-t.offsetWidth-8,v.clientX-t.offsetWidth/2))+'px';
 t.style.top=(v.clientY>60?v.clientY-44:v.clientY+20)+'px'});
D.addEventListener('mouseleave',function(){t.hidden=true});
})();
""".replace("UNREAD", UNREAD)
