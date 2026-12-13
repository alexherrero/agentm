#!/usr/bin/env python3
"""model_release_watch.py — notice a new Claude or Gemini model, locally.

The harness's own principle (`harness/principles.md` § 6) says to re-audit it
whenever the model underneath changes, and the unhobbling audit (vault task 218,
finding U12, decision D14) found nobody was running that check. This is the
reminder: once a day it reads the two model lists, and when a new model has
appeared it records the release, stages a queued vault task that carries the
audit's method, and leaves a line for the morning note. It never runs the audit,
which is a large multi-agent review the operator starts, and it makes no model
call: commit cf2ac7e0's `model_bumped` diff, without the CI runner that had to
sign `claude` in on a schedule (reverted in 13574965).

Sources, both read-only and neither needing a key or a login:

- **Gemini:** `agy models`, which lists every id it serves with a display name.
- **Claude:** Anthropic's public Models overview page, fetched over plain HTTPS
  as markdown. Its "Claude API ID" row is the current lineup. The `claude-*`
  ids `agy models` lists are read too, and can fire first, but only the page
  seeds the list. Why the page: it is first-party, it changes the day a model
  ships, and it needs no key. The installed Claude Code has no stable read-only
  model list, and the Models API needs a key.

A model is a *key*: its id with a trailing date, `-latest` and any effort suffix
(`-low`, `-medium`, `-high`, `-xhigh`) removed. A re-dated snapshot, or another
effort level of a model already seen, is the same key and fires nothing. The
first successful read of a provider seeds its list and fires nothing. A read
that finds more than `MAX_AT_ONCE` new keys is treated as a changed source (a
page redesign, a renamed id scheme), recorded as such, and fires nothing.

State, in `<engine state>/model-releases/`: `seen.json` (every key seen, with
its first-seen date), `releases.json` (one record per release, newest last) and
`status.json` (whether each source could be read last time, for the doctor).

Usage:
    python3 model_release_watch.py check [--dry-run] [--state-dir DIR] [--tasks-dir DIR]
    python3 model_release_watch.py status [--state-dir DIR]

Exit 0 unless the state itself cannot be written. An unreadable source is data,
not a failure. Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import engine_state  # noqa: E402

PROVIDERS = ("claude", "gemini")
STATE_SUBDIR = "model-releases"
SEEN, RELEASES, STATUS = "seen.json", "releases.json", "status.json"

# The audit is due this many days after a release; the morning note moves the
# line into the headline from `HEADLINE_DAY`, and says overdue after `DUE_DAYS`.
DUE_DAYS = 7
HEADLINE_DAY = 5
MAX_AT_ONCE = 8

CLAUDE_URLS = (
    "https://platform.claude.com/docs/en/models/overview.md",
    "https://platform.claude.com/docs/en/models/overview",
)
FETCH_TIMEOUT = 20
FETCH_MAX_BYTES = 2_000_000
AGY_TIMEOUT = 40

_EFFORT = re.compile(r"-(?:low|medium|high|xhigh)$")
_DATED = re.compile(r"-(?:\d{8}|latest)$")
_EFFORT_NAME = re.compile(r"\s*\((?:low|medium|high|xhigh)\)\s*$", re.IGNORECASE)
_CLAUDE_ID = re.compile(r"`(claude-[a-z0-9]+(?:-[a-z0-9]+)*)`")

TASK_PREFIX = "re-audit-the-harness-for-"


# ── the pure core ────────────────────────────────────────────────────────────

def model_key(raw: str) -> str:
    """The id with its date, `-latest` and effort suffix removed, lowercased."""
    key = raw.strip().lower()
    while True:
        stripped = _DATED.sub("", _EFFORT.sub("", key))
        if stripped == key:
            return key
        key = stripped


def model_bumped(previous: Optional[set], current: set) -> list:
    """The keys in `current` that `previous` has not seen, sorted.

    `previous` of None is a first run: nothing to compare against, so nothing is
    new and the caller seeds the list instead (cf2ac7e0's contract, kept)."""
    if previous is None:
        return []
    return sorted(set(current) - set(previous))


def pretty(key: str) -> str:
    """`claude-opus-5-5` as `Claude Opus 5.5`; numbers join with a dot."""
    words, nums = [], []
    for part in key.split("-"):
        if part.isdigit():
            nums.append(part)
            continue
        if nums:
            words.append(".".join(nums))
            nums = []
        words.append(part.capitalize())
    if nums:
        words.append(".".join(nums))
    return " ".join(words)


def parse_agy_models(text: str) -> dict:
    """`{provider: {key: display name}}` from `agy models` output.

    Lines are `id<TAB>Display name`; anything else (the "Fetching" banner) is
    skipped. Only `claude-*` and `gemini-*` ids count."""
    out: dict = {p: {} for p in PROVIDERS}
    for line in text.splitlines():
        if "\t" not in line:
            continue
        raw_id, _, display = line.partition("\t")
        raw_id = raw_id.strip()
        provider = "claude" if raw_id.startswith("claude-") else "gemini" if raw_id.startswith("gemini-") else None
        if provider is None or not raw_id.replace("-", "").replace(".", "").isalnum():
            continue
        key = model_key(raw_id)
        name = _EFFORT_NAME.sub("", display.strip()) or pretty(key)
        out[provider].setdefault(key, name)
    return out


def parse_claude_overview(text: str) -> dict:
    """`{key: display name}` from the Models overview page (markdown).

    The latest-models table has a `| Claude API ID |` row whose cells are the
    current ids, under a header row naming each model. Raises ValueError when
    the row is not there, which is how a redesigned page announces itself."""
    header, ids = None, None
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and cells[0].lower() == "feature" and header is None:
            header = cells
        elif cells and cells[0].lower().startswith("claude api id") and ids is None:
            ids = cells
    if not ids:
        raise ValueError("no 'Claude API ID' row in the models overview page")
    out: dict = {}
    for i, cell in enumerate(ids[1:], start=1):
        m = _CLAUDE_ID.search(cell)
        if not m:
            continue
        key = model_key(m.group(1))
        name = header[i] if header and i < len(header) and header[i] else pretty(key)
        out.setdefault(key, name)
    if not out:
        raise ValueError("the 'Claude API ID' row names no claude-* id")
    return out


def slug_for(keys: list) -> str:
    return TASK_PREFIX + re.sub(r"[^a-z0-9]+", "-", keys[0]).strip("-")


def release_day(release: dict) -> date:
    return date.fromisoformat(release["first_seen"])


def reminder(release: dict, today: date) -> dict:
    """What the morning note says about one open release.

    `{"line", "headline", "overdue", "days"}`: the line from day 0, `headline`
    true from day 5, `overdue` once past day 7."""
    days = (today - release_day(release)).days
    due = date.fromisoformat(release["due"])
    name = release.get("name") or release.get("models", [{}])[0].get("name", "A new model")
    line = f"{name} shipped on {release['first_seen']}: re-run the hobbling audit by {due.isoformat()}"
    overdue = days > DUE_DAYS
    if overdue:
        line += f" (overdue by {days - DUE_DAYS} day{'s' if days - DUE_DAYS != 1 else ''})"
    return {"line": line, "headline": days >= HEADLINE_DAY, "overdue": overdue, "days": days}


# ── state ────────────────────────────────────────────────────────────────────

def default_state_dir() -> Path:
    return engine_state.engine_state_dir() / STATE_SUBDIR


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, data) -> None:
    from vault_lock import atomic_write  # noqa: PLC0415
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(data, indent=2, sort_keys=True) + "\n")


def read_seen(state_dir: Path) -> dict:
    data = _read_json(Path(state_dir) / SEEN, {})
    providers = data.get("providers") if isinstance(data, dict) else None
    return providers if isinstance(providers, dict) else {}


def read_releases(state_dir: Path) -> list:
    data = _read_json(Path(state_dir) / RELEASES, [])
    return [r for r in data if isinstance(r, dict) and r.get("first_seen")] if isinstance(data, list) else []


def read_status(state_dir: Path) -> dict:
    data = _read_json(Path(state_dir) / STATUS, {})
    return data if isinstance(data, dict) else {}


# ── reading the two sources (injectable) ─────────────────────────────────────

def fetch_text(url: str, *, accept: str = "text/markdown") -> str:
    req = urllib.request.Request(url, headers={
        "Accept": accept, "User-Agent": "agentm-model-release-watch"})
    with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as resp:  # noqa: S310 — a fixed https URL
        return resp.read(FETCH_MAX_BYTES).decode("utf-8", errors="replace")


def run_agy_models() -> str:
    res = subprocess.run(["agy", "models"], capture_output=True, text=True, timeout=AGY_TIMEOUT, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"agy models exited {res.returncode}: {(res.stderr or res.stdout).strip()[:200]}")
    return res.stdout


def read_sources(fetch: Callable = fetch_text, agy: Callable = run_agy_models) -> dict:
    """`{provider: {"models": {key: name}, "page": {...}|None, "error": str}}`.

    Never raises: a source that cannot be read leaves `error` set."""
    result = {p: {"models": {}, "error": "", "ok": False} for p in PROVIDERS}
    agy_models: dict = {p: {} for p in PROVIDERS}
    agy_error = ""
    try:
        agy_models = parse_agy_models(agy())
        if not agy_models["gemini"]:
            agy_error = "agy models listed no gemini model"
    except FileNotFoundError:
        agy_error = "agy is not installed"
    except Exception as exc:  # noqa: BLE001 — a source that will not read is data
        agy_error = f"agy models failed: {exc}"
    result["gemini"]["models"] = dict(agy_models["gemini"])
    result["gemini"]["ok"] = not agy_error
    result["gemini"]["error"] = agy_error

    page: dict = {}
    page_error = ""
    for url in CLAUDE_URLS:
        try:
            page = parse_claude_overview(fetch(url))
            page_error = ""
            break
        except Exception as exc:  # noqa: BLE001
            page_error = f"{url}: {exc}"
    claude = dict(agy_models["claude"])
    claude.update(page)
    result["claude"]["models"] = claude
    result["claude"]["ok"] = bool(page)
    result["claude"]["error"] = page_error
    return result


# ── the staged task ──────────────────────────────────────────────────────────

_TASK_DIR = re.compile(r"^(\d+)-(.+)$")


def _task_names(tasks_dir: Path) -> list:
    names = []
    for base in (tasks_dir, tasks_dir.parent / "completed" / "tasks"):
        if base.is_dir():
            names.extend(p.name for p in base.iterdir() if p.is_dir())
    return names


def next_task_number(tasks_dir: Path) -> str:
    """One past the highest number in `tasks/` or `completed/tasks/`."""
    used = [int(m.group(1)) for n in _task_names(tasks_dir) if (m := _TASK_DIR.match(n))]
    return f"{(max(used) + 1) if used else 1:03d}"


def existing_task(tasks_dir: Path, slug: str) -> Optional[str]:
    for n in _task_names(tasks_dir):
        m = _TASK_DIR.match(n)
        if m and m.group(2) == slug:
            return n
    return None


OPENING_PROMPT = """\
Re-run the unhobbling audit for {name}, which shipped on {first_seen}. This is the re-audit decision D14 asked for after every Claude or Gemini model release.

Method: vault task 218, in ~/Vault/projects/agentm/tasks/218-audit-the-harness-for-hobbling/. Read recommendations.md (Plan 5, item 5), final-review-prompt.md and antigravity-cross-check-brief.md first, then:
1. Prompt audit: run `/claude-api prompt-audit` over each surface that carries instructions (the repos, the personal skills, the user-level config), split into read-only subagents, plus adversarial subagents that try to refute each finding.
2. Harness-code pass: hooks, scripts, nightly jobs and telemetry, as in harness-code-audit.md. Start from the two health rows `memory-reached-model` and `cross-review-fallback-rate` in `python3 scripts/machinery_doctor.py`.
3. For every rule, gate, hook and prompt ask one question: is it still load-bearing on {name}, or does it now hobble it? Say what you checked and how; a finding with no file:line is not a finding.
4. Have Antigravity write its own record from the brief, then reconcile both (final-review-prompt.md).
5. Write findings, reconciled findings and a plan into this task's folder. Change nothing in any repo until the operator answers the decisions, and record each answer with their words.
Read-only in every repo until then.\
"""


def _spec(release: dict) -> str:
    models = ", ".join(f"{m['name']} (`{m['key']}`)" for m in release["models"])
    prompt = OPENING_PROMPT.format(name=release["name"], first_seen=release["first_seen"])
    return f"""# Spec: Re-audit the harness for {release['name']}

**Profile:** build

## Goal
Find what the harness still does for {release['name']} and what it now holds back, using the same method as the unhobbling audit (vault task 218), and leave a plan the operator can decide on.

## Approval
Audit decision D14, accepted 2026-12-11 ("Accept all (Recommended)"): "Re-audit at each model release — A ROADMAP rule plus a scheduled task: re-run this audit within a week of any Claude or Gemini model release". The model-release watch staged this task on {release['first_seen']}; the operator starts it by opening a session with the prompt below.

## Done when
- Findings and reconciled findings are written into this task's folder, each with a file:line or a command that reproduces it.
- A plan lists the changes, each with the decision it needs, in the shape of task 218's `final-plan.md`.
- The operator has answered the decisions and their words are recorded.
- Due {release['due']} (seven days after the release was first seen).

## Rules
- Read-only in every repo until the operator decides — source: task 218's brief.
- The release: {models}; first seen {release['first_seen']} ({release['provider']}) — source: `model_release_watch.py`.

## Not doing
- Changing any repo before the decisions are answered.

## Open questions
none

## Opening prompt

Paste this into a fresh Claude Code session in `~/Antigravity/agentm`:

```text
{prompt}
```
"""


def _plan(release: dict, task_dir: str) -> str:
    return f"""---
parent_design_doc: wiki/designs/agentm-memory-system.md
---

# Plan: Re-audit the harness for {release['name']}

**Created:** {release['first_seen']}
**Brief:** See [[projects/agentm/tasks/{task_dir}/spec|spec]]. Staged by the model-release watch; run `/plan` on it to turn the audit into steps.

## Goal
Find what the harness still does for {release['name']} and what it now holds back.

## Constraints
- Read-only in every repo until the operator decides.

## Steps

### 1. Run the audit
- **Anchor:** projects/agentm/tasks/{task_dir}/spec.md
- **Profile:** build
- **Size:** large
- **Verification:** findings, reconciled findings and a plan are in this folder.
- **Status:** [ ]

## Locked design calls
D14 as accepted 2026-12-11.
"""


def _tracker(release: dict, task_dir: str) -> str:
    return f"""---
kind: tracker
title: Re-audit the harness for {release['name']}
project: agentm
task: {task_dir}
status: queued
opened: {release['first_seen']}
updated: {release['first_seen']}
closed:
design: wiki/designs/agentm-memory-system.md
---

[[projects/agentm/tasks/{task_dir}/plan|Plan]] · [[projects/agentm/tasks/{task_dir}/progress|Progress log]]

Artifacts: [[projects/agentm/tasks/{task_dir}/spec|spec]]

## Objective

Find what the harness still does for {release['name']} and what it now holds back. Due {release['due']}.

## State

Staged by the model-release watch on {release['first_seen']}. Not started.

## Next

Open a session with the prompt at the end of the spec.

## Outcome
"""


def stage_task(tasks_dir: Path, release: dict) -> str:
    """Write the queued task for `release`; return its directory name.

    Idempotent: a task with the slug already in `tasks/` or `completed/tasks/` is
    reused, never written twice."""
    from vault_lock import atomic_write  # noqa: PLC0415
    tasks_dir = Path(tasks_dir)
    slug = release["task"]
    have = existing_task(tasks_dir, slug)
    if have:
        return have
    name = f"{next_task_number(tasks_dir)}-{slug}"
    folder = tasks_dir / name
    folder.mkdir(parents=True, exist_ok=False)
    atomic_write(folder / "spec.md", _spec(release))
    atomic_write(folder / "plan.md", _plan(release, name))
    atomic_write(folder / "progress.md", f"\n{release['first_seen']} Staged by the model-release watch: "
                                         f"{release['name']} first seen. Not started.\n")
    atomic_write(folder / "tracker.md", _tracker(release, name))
    return name


def tracker_status(tasks_dir: Path, task_dir: str) -> Optional[str]:
    """The `status:` of a staged task's tracker, or None when it is not found."""
    for base in (Path(tasks_dir), Path(tasks_dir).parent / "completed" / "tasks"):
        tracker = base / task_dir / "tracker.md"
        try:
            text = tracker.read_text(encoding="utf-8")
        except OSError:
            continue
        m = re.search(r"^status:\s*(\S+)", text, re.MULTILINE)
        return m.group(1) if m else ""
    return None


def open_reminders(state_dir: Path, tasks_dir: Optional[Path], today: date) -> list:
    """Every release whose task has not left `queued`, as `reminder()` dicts.

    A release with no staged task (staging failed, or no vault) stays open for
    `DUE_DAYS + 14` days and then drops, so a missing task cannot nag forever."""
    out = []
    for rel in read_releases(state_dir):
        try:
            r = reminder(rel, today)
        except (ValueError, KeyError):
            continue
        task = rel.get("task_dir")
        if task and tasks_dir is not None:
            status = tracker_status(tasks_dir, task)
            if status is not None and status != "queued":
                continue
        elif r["days"] > DUE_DAYS + 14:
            continue
        out.append({**r, "release": rel})
    return out


# ── the check ────────────────────────────────────────────────────────────────

def run_check(*, now: Optional[datetime] = None, state_dir: Optional[Path] = None,
              tasks_dir: Optional[Path] = None, dry_run: bool = False,
              fetch: Callable = fetch_text, agy: Callable = run_agy_models) -> dict:
    """One daily pass. Returns a report; writes state unless `dry_run`.

    `{"seeded": [provider], "new": [release], "source_change": [provider],
      "status": {provider: {"ok", "error"}}}`."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone().date() if now.tzinfo else now.date()
    state_dir = Path(state_dir) if state_dir else default_state_dir()
    sources = read_sources(fetch, agy)
    seen = read_seen(state_dir)
    releases = read_releases(state_dir)
    report: dict = {"seeded": [], "new": [], "source_change": [], "status": {}}

    for provider in PROVIDERS:
        src = sources[provider]
        report["status"][provider] = {"ok": src["ok"], "error": src["error"], "at": now.isoformat(timespec="seconds")}
        have = seen.get(provider)
        models = src["models"]
        if have is None:
            # Only a full read seeds: a Claude read with the page down would
            # seed a partial list, and the page's models would fire as new later.
            if src["ok"] and models:
                seen[provider] = {"seeded": today.isoformat(), "models": {
                    k: {"name": n, "first_seen": today.isoformat()} for k, n in models.items()}}
                report["seeded"].append(provider)
            continue
        new = model_bumped(set(have["models"]), set(models))
        if not new:
            continue
        for key in new:
            have["models"][key] = {"name": models[key], "first_seen": today.isoformat()}
        if len(new) > MAX_AT_ONCE:
            report["source_change"].append(provider)
            report["status"][provider]["error"] = (
                f"{len(new)} new models at once; treated as a changed source, nothing fired")
            continue
        rel = {
            "id": f"{today.isoformat()}-{provider}-{new[0]}",
            "provider": provider,
            "models": [{"key": k, "name": models[k]} for k in new],
            "name": " and ".join(models[k] for k in new),
            "first_seen": today.isoformat(),
            "due": (today + timedelta(days=DUE_DAYS)).isoformat(),
            "task": slug_for(new),
            "task_dir": None,
        }
        releases.append(rel)
        report["new"].append(rel)

    if dry_run:
        return report
    tasks_error = ""
    for rel in report["new"]:
        if tasks_dir is None:
            continue
        try:
            rel["task_dir"] = stage_task(Path(tasks_dir), rel)
        except Exception as exc:  # noqa: BLE001 — the release stays recorded without its task
            tasks_error = f"could not stage {rel['task']}: {exc}"
    if tasks_error:
        report["status"]["tasks"] = {"ok": False, "error": tasks_error}
    _write_json(state_dir / SEEN, {"version": 1, "providers": seen})
    _write_json(state_dir / RELEASES, releases)
    _write_json(state_dir / STATUS, report["status"])
    return report


def default_tasks_dir(memory_root: Optional[Path] = None) -> Optional[Path]:
    """The agentm project's `tasks/` in the vault, or None when no memory root is known.

    The memory root is `$MEMORY_ROOT` (the runner exports it) unless given."""
    import vault_layout  # noqa: PLC0415
    root = Path(memory_root) if memory_root else vault_layout.env_memory_root()
    if root is None:
        return None
    projects = next((p for p in vault_layout.projects_dir_candidates(root) if p.is_dir()), None)
    return projects / "agentm" / "tasks" if projects else None


def _main(argv: Optional[list] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="one daily pass")
    c.add_argument("--dry-run", action="store_true", help="read the sources, write nothing")
    c.add_argument("--state-dir", type=Path)
    c.add_argument("--tasks-dir", type=Path, help="where to stage the task (default: the vault's agentm tasks/)")
    c.add_argument("--memory-root", type=Path, help="the memory root (default: $MEMORY_ROOT)")
    s = sub.add_parser("status", help="print the seen counts and open releases")
    s.add_argument("--state-dir", type=Path)
    ns = p.parse_args(argv)
    state_dir = ns.state_dir or default_state_dir()
    if ns.cmd == "status":
        seen = read_seen(state_dir)
        print(json.dumps({
            "seen": {k: sorted(v.get("models", {})) for k, v in seen.items()},
            "releases": read_releases(state_dir), "status": read_status(state_dir)}, indent=2))
        return 0
    tasks_dir = ns.tasks_dir or default_tasks_dir(ns.memory_root)
    try:
        report = run_check(state_dir=state_dir, tasks_dir=tasks_dir, dry_run=ns.dry_run)
    except OSError as exc:
        print(f"model-release-watch: the state could not be written: {exc}", file=sys.stderr)
        return 1
    for provider, st in report["status"].items():
        if not st.get("ok", True):
            print(f"model-release-watch: {provider}: {st.get('error')}", file=sys.stderr)
    for provider in report["seeded"]:
        print(f"model-release-watch: seeded {provider}; nothing fires on a first run")
    for rel in report["new"]:
        print(f"model-release-watch: {rel['name']} first seen {rel['first_seen']}; "
              f"audit due {rel['due']}; task {rel.get('task_dir') or '(not staged)'}")
    print(json.dumps({"total_cost_usd": 0.0, "new": len(report["new"]), "seeded": report["seeded"]}))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
