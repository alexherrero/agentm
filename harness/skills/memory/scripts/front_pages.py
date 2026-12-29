#!/usr/bin/env python3
"""Pages that have fallen behind the work they describe (task 205).

A project's `charter.md` and `tracker.md`, and a system's `system.md`, are the
pages a person opens first. The vault audit of 2026-11-13 found them weeks
behind the records beneath them: detail pages current, a charter still
describing an offer on a house that had been passed on. Nothing noticed,
because nothing compared the two.

This compares them. A front page is stale when its own date is more than
`GRACE_DAYS` older than the newest record beneath it:

  - a project's `charter.md` against every note under the project, other than
    the pages the night generates (its map, its project tracker);
  - a project's `tracker.md` against its task records, under `tasks/` and
    `completed/tasks/`. The night regenerates it from the task trackers, so it
    falls behind only when that stops or a task record moves without its
    tracker;
  - a system's `system.md` against every other note in that system's folder.
    A system that is one page has nothing beneath it to fall behind, so its
    page is held to its own age: past `ALONE_DAYS` it is due a read.

The pages behind the front ones go stale too, and nothing sits beneath them to
show it. Sherwood's trading conventions still described a version that was
never built, six weeks after the rewrite (2026-12-28). `stale_detail_pages`
covers them by a slower rule:

  - a project's `blueprint.md` and every page under its `docs/`, against the
    project's finished tasks: past `DETAIL_GRACE_DAYS` behind the newest one,
    the page is due a read;
  - every other page of a system, by its own age: past `DETAIL_AGE_DAYS`.

A page that is a record is never due one: a map, a report, an incident, or
anything marked done, superseded, parked or dropped. A project whose
`project.yaml` says `page_checks: false` is left out of both checks.

Dates are read from frontmatter and never from the file's modification time:
migrations have rewritten thousands of notes, and a file time says when a
script last touched a note, not when anyone worked on it. The rules for which
date counts as work are the dreaming binary's own (`projects_axis.go`,
`readActivity`): a map's dates never count, an `updated` that only records
the enrichment pass does not count, and a generated blueprint counts once
someone has edited it.

A date shows that a page was not touched, never that it is wrong or right.

Read-only. The nightly scorecard prints what this finds
(`corpus_scorecard.section_front_pages`), and the morning note names the first
few under *What needs you*.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

# How far behind a front page may be before it is flagged. A charter does not
# change every time a task record does, and the night regenerates a project
# tracker a day after the work, so some lag is normal. A week is the line:
# measured on the vault on 2026-11-13, two weeks flagged nothing, the house
# project's charter included, which was ten days behind and described an offer
# that had since been passed on.
GRACE_DAYS = 7

# How old a system's only page may be before it is due a read. Nothing in the
# vault says when such a page stops being true: AgentM's own still said its jobs
# ran from the clone after they had moved to an installed release (2026-12-28).
# Two months, because these pages change a few times a year and each one listed
# costs a read.
ALONE_DAYS = 60

# How far a blueprint or a `docs/` page may trail the project's newest finished
# task. These describe how a project works, which one task rarely changes, so a
# week would list every page of a busy project for good. Measured on the vault
# on 2026-12-29: 14 and 30 days list the same six pages, and 30 asks for a
# read once a month instead of twice.
DETAIL_GRACE_DAYS = 30

# How old a system's other pages may be. They change when the hardware or the
# household does, so they get longer than a system's only page.
DETAIL_AGE_DAYS = 90

# What makes a page a record of something finished rather than a description
# that has to stay true.
RECORD_KINDS = ("moc", "report", "failure-incident", "progress-log", "tracker")
RECORD_STATUSES = ("done", "superseded", "parked", "dropped", "archived")

_HEAD_BYTES = 16384
_KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.*)$")
_DAY_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")
_OPTED_OUT_RE = re.compile(r"^page_checks:\s*(?:false|no|off)\s*(?:#.*)?$", re.IGNORECASE | re.MULTILINE)


def read_head(path: Path) -> dict:
    """A note's top-level frontmatter keys, first value wins; {} when it has
    none. Only scalars matter here, so a block list's items are skipped."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read(_HEAD_BYTES)
    except OSError:
        return {}
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    if end < 0:
        return {}
    out: dict = {}
    for line in text[4:end].split("\n"):
        m = _KEY_RE.match(line)
        if m and m.group(1) not in out:
            out[m.group(1)] = m.group(2).strip().strip("\"'")
    return out


def _day(value) -> str:
    m = _DAY_RE.match(str(value or "").strip().strip("\"'"))
    if not m:
        return ""
    try:
        date.fromisoformat(m.group(1))
    except ValueError:
        return ""
    return m.group(1)


def work_dates(fm: dict) -> list:
    """The dates in a record's frontmatter that mean someone worked on it."""
    kind = fm.get("kind", "")
    if kind == "moc":
        return []
    created, updated = _day(fm.get("created")), _day(fm.get("updated"))
    if kind == "blueprint":
        if updated == created:
            updated = ""
        created = ""
    if updated and updated == _day(fm.get("enriched_at")):
        updated = ""
    dates = [updated, created, _day(fm.get("date"))]
    if kind == "tracker":
        dates += [_day(fm.get("opened")), _day(fm.get("closed"))]
    return [d for d in dates if d]


def page_date(fm: dict) -> str:
    """A front page's own date: when it was last updated, else when it was
    made."""
    return (_day(fm.get("updated")) or _day(fm.get("created"))
            or _day(fm.get("opened")) or _day(fm.get("date")))


@dataclass
class Stale:
    page: str          # vault-relative path of the front page
    page_date: str
    newest: str        # vault-relative path of the newest record it trails;
                       # "" for a page held to its own age, which is just old
    newest_date: str
    days_behind: int
    newer: int = 0     # how many records beneath it are newer than the page


def _notes(folder: Path):
    """Every `.md` under a folder, skipping hidden directories."""
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            if name.endswith(".md") and not name.startswith("."):
                yield Path(root) / name


def records_beneath(folders: list, skip: set, today: str) -> list:
    """(date, path) for every record under the folders that carries a work
    date, each at its own newest. A date after `today` is a typo or a
    period's last day, and is not work yet."""
    out = []
    for folder in folders:
        if not folder.is_dir():
            continue
        for note in _notes(folder):
            if note in skip:
                continue
            dates = [d for d in work_dates(read_head(note)) if d <= today]
            if dates:
                out.append((max(dates), note))
    return out


def newest_beneath(folders: list, skip: set, today: str) -> "Optional[tuple]":
    """(date, path) of the newest work under the folders, or None."""
    records = records_beneath(folders, skip, today)
    return max(records, key=lambda r: (r[0], r[1].as_posix())) if records else None


def _compare(vault_root: Path, page: Path, folders: list, skip: set, today: str,
             grace: int, alone: "Optional[int]" = None) -> "tuple[bool, Optional[Stale]]":
    """(was it checked, the finding or None). `alone` is how old the page may
    be when it has nothing beneath it; None lets such a page be any age."""
    own = page_date(read_head(page))
    if not own:
        return False, None
    rel = lambda p: p.relative_to(vault_root).as_posix()  # noqa: E731
    records = records_beneath(folders, skip | {page}, today)
    if not records:
        age = (date.fromisoformat(today) - date.fromisoformat(own)).days
        if alone is None or age <= alone:
            return True, None
        return True, Stale(page=rel(page), page_date=own, newest="", newest_date="",
                           days_behind=age)
    found = max(records, key=lambda r: (r[0], r[1].as_posix()))
    behind = (date.fromisoformat(found[0]) - date.fromisoformat(own)).days
    if behind <= grace:
        return True, None
    return True, Stale(page=rel(page), page_date=own, newest=rel(found[1]),
                       newest_date=found[0], days_behind=behind,
                       newer=sum(1 for d, _p in records if d > own))


def _projects(vault_root: Path) -> list:
    """The live projects whose pages are checked. `projects/completed/` holds
    finished projects, not a project."""
    space = vault_root / "projects"
    if not space.is_dir():
        return []
    out = []
    for project in sorted(p for p in space.iterdir() if p.is_dir()):
        if project.name.startswith(".") or project.name == "completed":
            continue
        try:
            settings = (project / "project.yaml").read_text(encoding="utf-8", errors="replace")
        except OSError:
            settings = ""
        if not _OPTED_OUT_RE.search(settings):
            out.append(project)
    return out


def _systems(vault_root: Path) -> list:
    space = vault_root / "systems"
    if not space.is_dir():
        return []
    return sorted(p for p in space.iterdir() if p.is_dir() and not p.name.startswith("."))


def stale_front_pages(vault_root, *, today: "Optional[date]" = None,
                      grace: int = GRACE_DAYS) -> "tuple[list, int]":
    """Every front page more than `grace` days behind the newest record
    beneath it, and every system's only page past `ALONE_DAYS`, most behind
    first, and how many front pages were checked."""
    vault_root = Path(vault_root)
    day = (today or date.today()).isoformat()
    stale, checked = [], 0

    def check(page: Path, folders: list, skip: set, alone: "Optional[int]" = None) -> None:
        nonlocal checked
        if not page.is_file():
            return
        did, finding = _compare(vault_root, page, folders, skip, day, grace, alone)
        checked += int(did)
        if finding:
            stale.append(finding)

    for project in _projects(vault_root):
        generated = {project / "tracker.md"} | set(project.glob("moc-*.md"))
        check(project / "charter.md", [project], generated)
        check(project / "tracker.md",
              [project / "tasks", project / "completed" / "tasks"], set())
    for system in _systems(vault_root):
        check(system / "system.md", [system], set(), alone=ALONE_DAYS)

    stale.sort(key=lambda s: (-s.days_behind, s.page))
    return stale, checked


def _finished_tasks(project: Path, today: str) -> list:
    """(closed, tracker) for every task of a project that closed as done."""
    out = []
    for tasks in (project / "tasks", project / "completed" / "tasks"):
        for tracker in sorted(tasks.glob("*/tracker.md")):
            fm = read_head(tracker)
            closed = _day(fm.get("closed"))
            if fm.get("status") == "done" and closed and closed <= today:
                out.append((closed, tracker))
    return out


def stale_detail_pages(vault_root, *, today: "Optional[date]" = None) -> "tuple[list, int]":
    """Every blueprint and `docs/` page more than `DETAIL_GRACE_DAYS` behind
    its project's newest finished task, and every system page other than
    `system.md` past `DETAIL_AGE_DAYS`, most behind first, and how many such
    pages were checked. A record, or a page with no date, is not checked."""
    vault_root = Path(vault_root)
    now = today or date.today()
    stale, checked = [], 0
    rel = lambda p: p.relative_to(vault_root).as_posix()  # noqa: E731

    def own_date(page: Path) -> str:
        fm = read_head(page)
        if fm.get("kind") in RECORD_KINDS or fm.get("status") in RECORD_STATUSES:
            return ""
        return page_date(fm)

    for project in _projects(vault_root):
        finished = _finished_tasks(project, now.isoformat())
        newest = max(finished, key=lambda f: (f[0], f[1].as_posix())) if finished else None
        blueprint = project / "blueprint.md"
        pages = ([blueprint] if blueprint.is_file() else []) + list(_notes(project / "docs"))
        for page in pages:
            own = own_date(page)
            if not own:
                continue
            checked += 1
            if newest is None:
                continue
            behind = (date.fromisoformat(newest[0]) - date.fromisoformat(own)).days
            if behind > DETAIL_GRACE_DAYS:
                stale.append(Stale(page=rel(page), page_date=own, newest=rel(newest[1]),
                                   newest_date=newest[0], days_behind=behind,
                                   newer=sum(1 for closed, _t in finished if closed > own)))
    for system in _systems(vault_root):
        for page in _notes(system):
            own = own_date(page) if page != system / "system.md" else ""
            if not own:
                continue
            checked += 1
            age = (now - date.fromisoformat(own)).days
            if age > DETAIL_AGE_DAYS:
                stale.append(Stale(page=rel(page), page_date=own, newest="", newest_date="",
                                   days_behind=age))

    stale.sort(key=lambda s: (-s.days_behind, s.page))
    return stale, checked
