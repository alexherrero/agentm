#!/usr/bin/env python3
"""lesson_compile.py — the night's lesson compile, one per project per day.

Mining used to happen at a session's first Stop, over the operator's typed
words only, once per session. Every later turn of a long session went unread,
an agent's own conclusions had no route in, Claude Code's auto-memory never
reached the vault, and Antigravity sessions were never read at all. This module
moves the work to the night (task 199):

  * **Bookmarks.** Each transcript keeps a high-water mark — how many of its
    lines have been read — in the engine's state directory. Every transcript
    folder is scanned, worktree and chip sessions included, and only the lines
    past the mark are read. A file that shrank was rewritten and is read again
    from the top.
  * **Slices.** What is new is condensed to prose: the operator's turns, the
    agent's, and relayed turns labelled as relayed; tool calls by name and a
    short head; a failed tool call by the first lines of its error; never tool
    output. The regex miner's candidates over the slice ride along as hints. A
    slice waits in a per-project pending queue until its project compiles, so a
    failed night loses nothing.
  * **The compile.** Per project, the slices, the day's commits and merged
    PRs, the session traces and the auto-memory notes saved since the last run
    go to one Sonnet call that drafts candidates. Each candidate is searched
    across the whole vault with the daemon's search, and a second call decides,
    for at most five, whether it is new, augments an existing lesson, or adds
    nothing. A new lesson files through `filing_engine` (`source:
    conversation`, `status: unfiled`, so enrichment judges it tonight). An
    augment is prose under the card's `## Added by dreaming` section, below
    everything already there. One that corrects the card is followed by a third
    call, which changes the sentences above it that are no longer true
    (`note_corrections`); a card it could not change is named on the night page.
    Lessons written earlier in the night are shown to each later
    project, so two projects do not file the same lesson twice.
  * **Releases.** Before anything compiles, the releases your own repositories
    published since the last check are held against the notes that name what
    they changed, and against those a search finds. The same call changes what a
    release made untrue, pinned lessons included.
  * **Projects kept apart.** A project's `project.yaml` can keep another
    project's notes from it, or its own from everyone else
    (`recall_exclusion`). No other project's compile is shown a note such a
    rule keeps apart, in the search or in the list of the night's lessons.
    What a project a rule names teaches always carries its label, preferences
    and conventions included, and is added only to that project's own cards.
    While a rule will not read nothing compiles, and the slices wait.
  * **From the web.** Agent prose that follows a web search or a page in the
    same turn is labelled, and the draft says which part of a lesson the
    session knows only from there. Such a lesson is filed `external-fetch`, so
    it is stamped `untrusted`, and its Evidence names the part; added to a card
    already on file, the part is named in the added paragraph.
  * **Antigravity.** agy transcripts are read with their own bookmarks and
    pre-digested through `agy -p` by a model `agy models` serves (the newest
    of the first family in AGY_DIGEST_FAMILIES, or `lesson_compile.flash_model`
    when it is set and served); with none, the night digests nothing and its
    record says why. Until
    `lesson_compile.agy_enabled` is true the digests go to a dry report and
    never reach the compile.
  * **Auto-memory.** A PostToolUse hook records each note written under
    `~/.claude/projects/*/memory/` (`note-automemory`); the night reads it as
    an input and files nothing from it directly. `backfill-automemory` folds the
    notes that existed before the hook, once, outside the daily cap.

Costs are bounded twice: a per-project daily cap and a night cap, both in
dollars, each model call given what is left as `--max-budget-usd`. The last
line printed is a JSON object carrying `total_cost_usd`, which the runner reads.

    lesson_compile.py night [--dry-run] [--project P]
    lesson_compile.py collect [--transcript PATH] [--dry-run]
    lesson_compile.py compile [--dry-run] [--project P]
    lesson_compile.py check-releases [--since YYYY-MM-DD] [--project P] [--dry-run]
    lesson_compile.py note-automemory            # PostToolUse payload on stdin
    lesson_compile.py backfill-automemory [--dry-run] [--project P]
    lesson_compile.py requeue-dropped --since YYYY-MM-DD [--dry-run]

Every external call — `claude`, `agy`, `agentmd`, `git`, `gh` — goes through one
injectable runner, so tests never reach a model or the network.
"""
from __future__ import annotations

import argparse
import difflib
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import claude_call  # noqa: E402
import dreaming_budget  # noqa: E402
import engine_state  # noqa: E402
import markup_gate  # noqa: E402
import note_corrections  # noqa: E402
import plain_check  # noqa: E402
import plain_english  # noqa: E402
import recall_exclusion  # noqa: E402

STATE_SUBDIR = "lesson-compile"
GENERAL = "general"
CLAUDE = "claude-code"
AGY = "antigravity"

# At most this many writes — new lessons and augments together — per project
# per day. The operator's line is three to five; five is the ceiling, and a
# quiet day writes none.
MAX_LESSONS = 5
# What the drafting call may propose before the dedupe narrows it.
MAX_CANDIDATES = 8
# The dollar limits the compile keeps only as a fallback (task 227): while the
# Claude week has no price in dollars yet, or no budget is wired in, a project
# and a night may spend this much. Once crickets' status-line snapshots price the
# week, the night's share of the weekly quota (`dreaming.quota_week_pct`) is
# the only limit and these are not read.
PROJECT_CAP_USD = 0.60
NIGHT_CAP_USD = 4.00
# The most a single call may hold from the night's share of the Claude week.
PER_CALL_HOLD_USD = 0.75
CHECK = "lesson-compile"
# How a project's error starts when the vault's recall rules would not read.
RULES_UNREAD = "the privacy rules could not be read"
# A call is not started with less than this left: it would stop half-way and
# the money spent on it would buy nothing.
MIN_CALL_USD = 0.05

# The condensing budget. A slice is prose, not a transcript: an agent turn is
# cut to its head, a tool call to its name and first characters, an error to
# its first lines, and a session's whole slice to a fixed size, head and tail.
OPERATOR_CHARS = 4000
AGENT_CHARS = 1500
TOOL_HEAD = 120
ERROR_HEAD = 240
SLICE_CHARS = 24000
PROJECT_INPUT_CHARS = 90000
AUTOMEMORY_NOTE_CHARS = 3000
HINTS_PER_SLICE = 10

# On the first run every transcript untouched this long is marked as read: the
# compile starts from today, not from the history.
SEED_QUIET_HOURS = 24
# A slice that has waited this long in the pending queue is dropped, unless
# the budget is what kept it waiting: that one is dropped only after
# DEFERRED_MAX_DAYS, with a warning naming it (task 227).
PENDING_MAX_DAYS = 3
DEFERRED_MAX_DAYS = dreaming_budget.DEFERRED_MAX_DAYS
# Digests a night make no model call of their own to count: the night's share
# of the Antigravity week (`dreaming.quota_week_pct`, measured from `agy usage`)
# is the limit. This many a night is only the sanity ceiling, far above a normal
# night; the rest wait in the pending queue for the next night.
AGY_SANITY_CEILING = 300
# Where `agy usage` cannot be read the week cannot be measured, so the old
# limit of 30 digests a night stands in, and the night's record says so.
AGY_FALLBACK_LIMIT = 30
# A digest that fails this many nights running is dropped and reported, not
# retried again.
AGY_MAX_ATTEMPTS = 3
# An agy slice shorter than this is a probe ("reply with the single word ok"),
# not a session: it is dropped without a digest.
AGY_MIN_SLICE_CHARS = 600

DEFAULT_MODEL = "sonnet"
# The model families an agy digest may use, in order of preference, each at
# medium effort and newest version first. Helium is Gemini's light tier since
# 2026-12-18, Hydrogen the one before it, and Flash the one before that. A
# night whose `agy models` list holds none of them digests
# nothing and says why: there is no hardcoded fallback, because a model agy
# no longer serves fails every call (the 12-01 outage).
AGY_DIGEST_FAMILIES = ("Helium", "Hydrogen", "Flash")
# How much of agy's stderr a failed digest keeps. The head, not the tail:
# agy prints the reason first and then, for a bad model, its whole model list.
AGY_ERROR_CHARS = 300
CLAUDE_TIMEOUT_SEC = 600
AGY_TIMEOUT_SEC = 180

# Within the night's own candidates, two bodies this alike are one lesson —
# the same bar `dream.py`'s dedup proposals use.
SAME_LESSON_RATIO = 0.92

LESSON_TYPES = ("preference", "convention", "reference", "workflow", "fix")
AUGMENT_CLASSES = ("memory/semantic/", "memory/procedural/")
DREAMING_HEADING = "## Added by dreaming"


# ── the runner ────────────────────────────────────────────────────────────────

def subprocess_runner(argv, input_text=None, cwd=None, timeout=60, env=None):
    """(returncode, stdout, stderr). The one door to every external program.
    Always UTF-8: Windows would pick a code page that can't carry every prompt."""
    proc = subprocess.run(argv, input=input_text, capture_output=True, encoding="utf-8", errors="replace",
                          cwd=cwd, timeout=timeout, env=env)
    return proc.returncode, proc.stdout, proc.stderr


# ── state and config ─────────────────────────────────────────────────────────

def state_dir() -> Path:
    return engine_state.engine_state_dir() / STATE_SUBDIR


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


def _append_jsonl(path: Path, rec: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")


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


def load_config() -> dict:
    """The `lesson_compile.*` keys of the kernel config, as a flat dict."""
    prefix = Path(os.environ.get("AGENTM_INSTALL_PREFIX") or Path.home() / ".claude")
    data = _read_json(prefix / ".agentm-config.json", {})
    if not isinstance(data, dict):
        return {}
    return {k.split(".", 1)[1]: v for k, v in data.items()
            if isinstance(k, str) and k.startswith("lesson_compile.")}


@dataclass
class Settings:
    model: str = DEFAULT_MODEL
    flash_model: str = ""
    max_lessons: int = MAX_LESSONS
    project_cap_usd: float = PROJECT_CAP_USD
    night_cap_usd: float = NIGHT_CAP_USD
    agy_enabled: bool = False

    @classmethod
    def from_config(cls, cfg: dict) -> "Settings":
        s = cls()
        if isinstance(cfg.get("model"), str) and cfg["model"].strip():
            s.model = cfg["model"].strip()
        if isinstance(cfg.get("flash_model"), str):
            s.flash_model = cfg["flash_model"].strip()
        for key, cast in (("max_lessons", int), ("project_cap_usd", float), ("night_cap_usd", float)):
            try:
                if cfg.get(key) is not None:
                    setattr(s, key, cast(cfg[key]))
            except (TypeError, ValueError):
                pass
        s.max_lessons = max(0, min(s.max_lessons, MAX_LESSONS))
        s.agy_enabled = cfg.get("agy_enabled") in (True, "true", "1", 1)
        return s


# ── sources and bookmarks ────────────────────────────────────────────────────

@dataclass
class Source:
    host: str
    key: str          # the bookmark's key: `claude-code:<folder>/<session>`, `antigravity:<session>`
    session: str
    path: Path


def claude_key(path: Path) -> str:
    """A Claude Code transcript's bookmark key: its folder and its session id.
    One session can file under more than one project folder (the main clone's
    and a worktree's, each a file of its own), and a mark keyed by the session
    alone was shared between them. Each file then started from where the other
    had stopped, the smaller one read itself from the top as rewritten, and
    the same old sessions were read again every night (task 199, 11-26)."""
    return f"{CLAUDE}:{path.parent.name}/{path.stem}"


def claude_projects_root() -> Path:
    return Path(os.environ.get("AGENTM_CLAUDE_PROJECTS") or Path.home() / ".claude" / "projects")


def agy_roots() -> list:
    raw = os.environ.get("AGENTM_AGY_ROOTS")
    if raw is not None:
        return [Path(p) for p in raw.split(os.pathsep) if p]
    gemini = Path.home() / ".gemini"
    return [gemini / "antigravity-cli", gemini / "antigravity", gemini / "antigravity-ide"]


# The system's temp roots. `$TMPDIR` is not added: on macOS it is under
# /var/folders already, and a TMPDIR someone set to `/` or under their home
# would make real folders look like temp ones, because the folder name cannot
# tell `/` from `-` (`~/tmp` would swallow `~/tmp-notes`).
TEMP_ROOTS = ("/tmp", "/private/tmp", "/var/folders", "/private/var/folders")


def temp_folder(folder: str) -> bool:
    """True for a Claude Code project folder whose sessions ran under a temp
    root. Claude Code names the folder after the session's working directory
    with every character but letters and digits turned into `-`. Those
    sessions are the harness's own headless calls — a scratch-folder
    `claude -p`, a recall expansion — not conversations, and before task 219
    they were 2,818 of the night's 18,707 bookmarks."""
    for root in TEMP_ROOTS:
        enc = re.sub(r"[^A-Za-z0-9]", "-", root)
        if folder == enc or folder.startswith(enc + "-"):
            return True
    return False


def _temp_key(key: str) -> bool:
    return key.startswith(f"{CLAUDE}:") and temp_folder(key[len(CLAUDE) + 1:].split("/", 1)[0])


def discover(claude_root: Path, agy: "list | None" = None) -> list:
    """Every session transcript there is: Claude Code's top-level session files
    in every project folder — worktree and chip sessions file there too — and
    agy's `transcript_full.jsonl`, one per conversation. A sub-agent's file and
    the daemon's own neutral-folder calls are not sessions, and nor is
    anything run under a temp root."""
    out = []
    if claude_root.is_dir():
        for p in sorted(claude_root.glob("*/*.jsonl")):
            if p.is_file() and "agentm-neutral-cwd" not in p.parent.name and not temp_folder(p.parent.name):
                out.append(Source(CLAUDE, claude_key(p), p.stem, p))
    for root in agy if agy is not None else agy_roots():
        for p in sorted(Path(root).glob("brain/*/.system_generated/logs/transcript_full.jsonl")):
            sid = p.parents[2].name
            out.append(Source(AGY, f"{AGY}:{sid}", sid, p))
    return out


def bookmarks_path() -> Path:
    return state_dir() / "bookmarks.json"


def load_bookmarks() -> "dict | None":
    data = _read_json(bookmarks_path(), None)
    return data if isinstance(data, dict) else None


def _count_lines(path: Path) -> "tuple[int, int]":
    """(complete lines, bytes through the last complete line)."""
    lines = size = 0
    with open(path, "rb") as f:
        for raw in f:
            if not raw.endswith(b"\n"):
                break
            lines += 1
            size += len(raw)
    return lines, size


def migrate_bookmarks(marks: dict, sources: list) -> dict:
    """Marks from before the per-file key, moved onto it. A mark keyed by the
    session alone goes to the file its `path` names. Any other file of that
    session starts at its end: under the shared mark it was read past its end
    already, and often more than once."""
    legacy = {k: v for k, v in marks.items()
              if k.startswith(f"{CLAUDE}:") and "/" not in k[len(CLAUDE) + 1:]}
    if not legacy:
        return marks
    out = {k: v for k, v in marks.items() if k not in legacy}
    sessions = set()
    for key, mark in legacy.items():
        sessions.add(key[len(CLAUDE) + 1:])
        path = (mark or {}).get("path") if isinstance(mark, dict) else None
        if path:
            out.setdefault(claude_key(Path(path)), mark)
    for s in sources:
        if s.host != CLAUDE or s.session not in sessions or s.key in out:
            continue
        try:
            lines, size = _count_lines(s.path)
        except OSError:
            continue
        out[s.key] = {"lines": lines, "size": size, "host": s.host, "path": str(s.path)}
    return out


def seed_bookmarks(sources: list, *, now: datetime) -> dict:
    """The first run's marks: a transcript untouched for a day is read to its
    end; one touched since starts from the top, so today's sessions are not
    lost to the switch-over."""
    marks = {}
    cutoff = now.timestamp() - SEED_QUIET_HOURS * 3600
    for s in sources:
        try:
            quiet = s.path.stat().st_mtime < cutoff
            lines, size = _count_lines(s.path) if quiet else (0, 0)
        except OSError:
            continue
        marks[s.key] = {"lines": lines, "size": size, "host": s.host, "path": str(s.path)}
    return marks


def read_new(source: Source, mark: "dict | None") -> "tuple[list, dict]":
    """The rows past the mark, parsed, and the mark after them. Only complete
    lines are read: a line still being written waits for the next pass. A file
    smaller than the mark was rewritten and is read from the top."""
    start = int((mark or {}).get("lines") or 0)
    seen = int((mark or {}).get("size") or 0)
    try:
        size_now = source.path.stat().st_size
    except OSError:
        return [], dict(mark or {})
    if size_now < seen:
        start, seen = 0, 0
    rows, lines, consumed = [], 0, 0
    with open(source.path, "rb") as f:
        for raw in f:
            if not raw.endswith(b"\n"):
                break
            lines += 1
            consumed += len(raw)
            if lines <= start:
                continue
            try:
                rec = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
            if isinstance(rec, dict):
                rows.append(rec)
    new_mark = {"lines": lines, "size": consumed, "host": source.host, "path": str(source.path)}
    return rows, new_mark


# ── condensing a slice ───────────────────────────────────────────────────────

def _cut(text: str, limit: int) -> str:
    text = " ".join((text or "").split()) if limit <= ERROR_HEAD else (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _tool_head(name: str, args) -> str:
    args = args if isinstance(args, dict) else {}
    for key in ("command", "CommandLine", "file_path", "AbsolutePath", "Path", "path", "pattern", "Query",
                "url", "query", "description", "prompt"):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            return f"  > {name}: {_cut(val, TOOL_HEAD)}"
    return f"  > {name}"


def _result_text(block: dict) -> str:
    c = block.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(str(x.get("text") or "") for x in c if isinstance(x, dict))
    return ""


def _fit(text: str, limit: int = SLICE_CHARS) -> str:
    """Head and tail of an over-long slice: the opening says what the session
    was for, the end says how it came out."""
    if len(text) <= limit:
        return text
    head = limit // 3
    tail = limit - head
    return f"{text[:head]}\n[… {len(text) - limit} characters left out …]\n{text[-tail:]}"


_WEB_TOOLS = frozenset({"WebSearch", "WebFetch", "search_web", "read_url_content", "webview_browser"})
_BROWSER_TOOL = re.compile(r"chrome|browser", re.I)
_URL_HOST = re.compile(r"https?://(\[[^\]]*\]|[^/\s\"'\\:?#]+)", re.I)
# This machine and the house: a page there is our own work, not the web.
_LOCAL_HOST = re.compile(r"localhost|.*\.(?:localhost|test|local|lan)|(?:127|10|192\.168)\.[\d.]+|\[::1\]|0\.0\.0\.0",
                         re.I)
# A browser takes an address with no scheme too: `floors.example/x`.
_BARE_URL = re.compile(r'"url": "(?!\w+:)(?=[^"/]+\.)')
# What reads the page the operator's own Chrome is already on.
_CHROME_READS = ("get_page_text", "read_page", "get_page_content", "javascript_tool", "execute_javascript")
_TASK_ID = re.compile(r"<task-id>([\w-]+)</task-id>")


def _reads_web(name: str, args) -> bool:
    """Whether a tool call brought in text from the web."""
    args = args if isinstance(args, dict) else {}
    if name in _WEB_TOOLS or args.get("subagent_type") == "web-fetch":
        return True
    if not _BROWSER_TOOL.search(name):
        return False
    hosts = _URL_HOST.findall(_BARE_URL.sub('"url": "https://', json.dumps(args)))
    if hosts:
        return any(not _LOCAL_HOST.fullmatch(h) for h in hosts)
    return "chrome" in name.lower() and name.lower().endswith(_CHROME_READS)


def helper_read_web(transcript: Path, agent: str) -> bool:
    """Whether a helper agent this session started read the web, by the helper's
    own transcript. The session holds only what the helper told it."""
    path = Path(transcript).with_suffix("") / "subagents" / f"agent-{agent}.jsonl"
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"tool_use"' not in line:
                    continue
                try:
                    content = json.loads(line)["message"]["content"]
                except (ValueError, KeyError, TypeError):
                    continue
                if any(isinstance(b, dict) and b.get("type") == "tool_use"
                       and _reads_web(str(b.get("name") or ""), b.get("input"))
                       for b in (content if isinstance(content, list) else [])):
                    return True
    except OSError:
        pass
    return False


def _agent_line(prose: str, web: bool) -> str:
    return f"AGENT{' (after a web page or search this turn)' if web else ''}: {_cut(prose, AGENT_CHARS)}"


def condense_claude(rows: list, helper_web=lambda agent: False) -> "tuple[str, list]":
    """A Claude Code slice as labelled prose, and the user/assistant messages
    the regex miner reads. Labels: OPERATOR for what the operator typed,
    RELAYED for a turn the host says arrived from another session, a script
    or a handoff, AGENT for the agent's own prose, marked once the turn has read
    the web, or heard from a helper agent that did (`helper_web`). Injected context, sidechains
    and compaction summaries are left out; tool output is left out except the
    head of an error."""
    import reflect
    lines: list = []
    messages: list = []
    web = False
    for r in rows:
        kind = r.get("type")
        if kind not in ("user", "assistant") or r.get("isSidechain"):
            continue
        messages.append(r)
        content = (r.get("message") or {}).get("content")
        if kind == "user":
            if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result"
                                                 for b in content):
                for b in content:
                    if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error"):
                        lines.append(f"  ! error: {_cut(_result_text(b), ERROR_HEAD)}")
                said = r.get("toolUseResult")
                if isinstance(said, dict) and said.get("agentId"):
                    # One started in the background has said nothing yet.
                    web = web or (not said.get("isAsync") and helper_web(said["agentId"]))
                continue
            if r.get("isCompactSummary") or r.get("isMeta"):
                continue
            if reflect.is_operator_turn(r):
                web = False
                lines.append(f"OPERATOR: {_cut(reflect._operator_text(r), OPERATOR_CHARS)}")
                continue
            whole = reflect._extract_text(r)
            heard = any(helper_web(agent) for agent in set(_TASK_ID.findall(whole)))
            raw = reflect._strip_envelopes(whole).strip()
            if raw and (reflect._relayed(r) or reflect._HANDOFF_MARKER_KEY in raw
                        or (isinstance(r.get("origin"), dict) and r["origin"].get("kind") not in (None, "human"))):
                web = False
                lines.append(f"RELAYED (not the operator; counts only if the agent checked or acted on it): "
                             f"{_cut(raw, OPERATOR_CHARS)}")
            web = web or heard
            continue
        prose = reflect._prose(r)
        if prose:
            lines.append(_agent_line(prose, web))
        for b in content if isinstance(content, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                lines.append(_tool_head(str(b.get("name") or "?"), b.get("input")))
                web = web or _reads_web(str(b.get("name") or ""), b.get("input"))
    return _fit("\n".join(lines)), messages


def scripted_exchange_ok(text: str) -> bool:
    """Whether a slice is a session at all. One with no operator turn and no
    tool call is a scripted exchange — a headless prompt in, an answer out, a
    translation job's batch — with nothing tried and nobody there."""
    return any(l.startswith(("OPERATOR:", "  > ")) for l in text.splitlines())


_AGY_REQUEST = re.compile(r"</?USER_REQUEST>")
_AGY_EXIT = re.compile(r"exited with code (\d+)")


def condense_agy(rows: list, *, relayed: bool) -> str:
    """An agy slice as labelled prose. agy cannot say who typed a request: a
    conversation run from another agent's scratch folder is labelled RELAYED,
    any other REQUESTER, and either way a claim in it counts only if the
    session checked or acted on it."""
    who = ("RELAYED (another agent's request; counts only if checked or acted on)" if relayed
           else "REQUESTER (the operator or a script)")
    lines = []
    web = False
    for r in rows:
        src, kind = r.get("source"), r.get("type")
        content = r.get("content") if isinstance(r.get("content"), str) else ""
        if kind == "USER_INPUT":
            web = False
            lines.append(f"{who}: {_cut(_AGY_REQUEST.sub('', content), OPERATOR_CHARS)}")
        elif src == "MODEL" and kind == "PLANNER_RESPONSE":
            if content.strip():
                lines.append(_agent_line(content, web))
            for call in r.get("tool_calls") or []:
                if isinstance(call, dict):
                    lines.append(_tool_head(str(call.get("name") or "?"), call.get("args")))
                    web = web or _reads_web(str(call.get("name") or ""), call.get("args"))
        elif src == "MODEL" and kind == "GENERIC":
            m = _AGY_EXIT.search(content)
            if (m and m.group(1) != "0") or r.get("error"):
                lines.append(f"  ! error: {_cut(str(r.get('error') or content), ERROR_HEAD)}")
        elif kind == "ERROR_MESSAGE":
            lines.append(f"  ! error: {_cut(content or str(r.get('error') or ''), ERROR_HEAD)}")
    return _fit("\n".join(lines))


def own_agy_digest(rows: list) -> bool:
    """Whether an agy conversation is one of the night's own digest calls. agy
    keeps a transcript of every `agy -p`, so each digest leaves a conversation
    that the next night would otherwise read as new work and digest again."""
    first = AGY_DIGEST_PROMPT.splitlines()[0]
    for r in rows:
        if r.get("type") == "USER_INPUT":
            content = r.get("content") if isinstance(r.get("content"), str) else ""
            return _AGY_REQUEST.sub("", content).lstrip().startswith(first)
    return False


# A script that runs `agy -p` sets AGENTM_AGY_RECALL=off, and agentm's agy
# plugin then lists the conversation here at SessionStart
# (`agentmd hook scripted-run`). On 11-22, 185 of the 206
# waiting slices were such calls: cross-model code reviews and prose passes,
# whose results the calling session already records.
SCRIPTED_LEDGER = "scripted-agy.jsonl"
SCRIPTED_KEEP_DAYS = 14


def scripted_agy(now: datetime) -> set:
    """The conversations a script opened, listed in the last two weeks. The
    list is rewritten without older rows, so it stays small."""
    path = state_dir() / SCRIPTED_LEDGER
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    keep, ids = [], set()
    for line in lines:
        try:
            row = json.loads(line)
            at = datetime.fromisoformat(str(row.get("at")))
        except (ValueError, TypeError, AttributeError):
            continue
        if (now - at).days <= SCRIPTED_KEEP_DAYS and str(row.get("conversation") or ""):
            keep.append(line)
            ids.add(str(row["conversation"]))
    if len(keep) < len(lines):
        try:
            path.write_text("".join(l + "\n" for l in keep), encoding="utf-8")
        except OSError:
            pass
    return ids


def agy_requests(path: Path) -> int:
    """How many requests a whole agy conversation holds."""
    n = 0
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    if json.loads(line).get("type") == "USER_INPUT":
                        n += 1
                except (ValueError, AttributeError):
                    continue
    except OSError:
        pass
    return n


AGY_IMAGE_TOOL = "generate_image"
# agy's wording when a hook adds a system message. Such a message (the memory
# a SessionStart hook loads, say) opens every conversation, so it is never the
# brief another agent gave.
_AGY_HOOK_NOTE = re.compile(r"system message was injected by an? \w+ hook")
HOOK_NOTE_HEAD = 400


def agy_image_run(path: Path) -> bool:
    """Whether an agy conversation was opened to make an image. A script that
    renders images one conversation at a time leaves hundreds of these a
    night, each a brief in and a picture out, and their slices took the
    night's digests from real work.

    A conversation with a request is one when the request names the image
    tool, so work that makes an image along the way still counts. A helper
    conversation, one another agent opened, has no request: its brief is the
    first system message a hook did not add, and it is one when that brief
    names the tool or the helper calls it. Briefs say "the image generator"
    or "remake this texture" as often as they name the tool, and a helper's
    lessons reach the compile through the conversation that opened it. The
    file is read from the top, so a slice that only continues one is known
    too."""
    request = brief = None
    calls_image = False
    try:
        with open(path, "rb") as f:
            for raw in f:
                try:
                    r = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    continue
                if not isinstance(r, dict):
                    continue
                content = r.get("content") if isinstance(r.get("content"), str) else ""
                kind = r.get("type")
                if kind == "USER_INPUT":
                    request = content
                    break
                if (kind == "SYSTEM_MESSAGE" and brief is None
                        and not _AGY_HOOK_NOTE.search(content[:HOOK_NOTE_HEAD])):
                    brief = content
                if kind == "PLANNER_RESPONSE" and any(
                        isinstance(c, dict) and c.get("name") == AGY_IMAGE_TOOL
                        for c in r.get("tool_calls") or []):
                    calls_image = True
    except OSError:
        return False
    if request is not None:
        return AGY_IMAGE_TOOL in request
    return calls_image or AGY_IMAGE_TOOL in (brief or "")


_SCRATCH = re.compile(r"^/(?:private/)?tmp/claude-[^/]+/([^/]+)/")
_AGY_PATH_ARGS = ("Cwd", "Path", "AbsolutePath", "TargetFile", "File", "DirectoryPath")


def agy_paths(rows: list) -> list:
    """Every absolute path an agy conversation's tool calls name. agy records no
    working folder: an older build put it in `run_command`'s `Cwd`, a newer one
    only in the file paths its tools read and edit."""
    out = []
    for r in rows:
        for call in r.get("tool_calls") or []:
            args = call.get("args") if isinstance(call, dict) else None
            for key in _AGY_PATH_ARGS if isinstance(args, dict) else ():
                val = args.get(key)
                if isinstance(val, str) and (val.startswith("/") or Path(val).is_absolute()):
                    out.append(val)
    return out


def agy_cwd(rows: list) -> "str | None":
    """The folder the conversation worked in: its first `Cwd`, else the folder
    of its first file path."""
    for path in agy_paths(rows):
        return path if Path(path).suffix == "" else str(Path(path).parent)
    return None


def _placed(bound: "str | None", vault_root, kept, *, directories=(), folder: str = "") -> "str | None":
    """The project a session's work is filed under: the one a recall rule says
    the session is in, else the one its folder binds it to. Filed under no
    project, a kept-apart project's session would teach every other one."""
    if not vault_root or kept is None or not kept.names or kept.ruled(bound):
        return bound
    return recall_exclusion.ruled_project(vault_root, kept, directories, folder, admitted=not bound) or bound


def _session_project(transcript: Path, *, memory_root, vault_root, kept) -> "str | None":
    """The project a Claude Code session's work is filed under, by every folder
    its first lines record and the folder its transcript is in."""
    import session_binding
    return _placed(session_binding.for_transcript(transcript, memory_root=memory_root).project, vault_root, kept,
                   directories=session_binding.transcript_cwds(transcript), folder=Path(transcript).parent.name)


def project_for_agy(rows: list, vault_root, kept=None) -> "tuple[str | None, bool]":
    """(project, relayed). The project most of the conversation's paths sit
    under, or the project a recall rule names when any of them is in one: no
    count of other files makes its digest safe to show. A path in a Claude session's scratch folder means that session
    started the conversation: it counts for the project the folder is named
    for, and the requests are relayed."""
    import session_binding
    votes: dict = {}
    relayed = False
    seen: dict = {}
    for path in agy_paths(rows):
        m = _SCRATCH.match(path)
        if m:
            relayed = True
            key = ("folder", m.group(1))
        else:
            key = ("dir", path if Path(path).suffix == "" else str(Path(path).parent))
        if key not in seen:
            seen[key] = (_placed(session_binding.project_for_transcript_folder(key[1], vault_root), vault_root, kept,
                                 folder=key[1]) if key[0] == "folder"
                         else _placed(session_binding.project_for_directory(key[1], vault_root), vault_root, kept,
                                      directories=(key[1],)))
        if seen[key]:
            votes[seen[key]] = votes.get(seen[key], 0) + 1
    if not votes:
        return None, relayed
    votes = {p: n for p, n in votes.items() if kept is not None and kept.ruled(p)} or votes
    return max(sorted(votes), key=lambda k: votes[k]), relayed


def miner_hints(messages: list) -> list:
    """The regex miner's memory candidates over the slice — one input among
    several, never a filing (task 199 call 7)."""
    try:
        import reflect
        mined = reflect.mine_transcript_messages(messages)
    except Exception:
        return []
    out = []
    for c in mined.get("memory_candidates", [])[:HINTS_PER_SLICE]:
        out.append(f"{c.category} ({c.confidence}): {_cut(c.body or c.title, 300)}")
    return out


# ── collect ──────────────────────────────────────────────────────────────────

def pending_dir() -> Path:
    return state_dir() / "pending"


def _bucket(project: "str | None") -> str:
    return project or GENERAL


def stage_record(s: Source, rows: list, *, memory_root, vault_root, scripted, now: datetime,
                 kept=None) -> "dict | None":
    """The pending slice for a transcript's rows, or None when the rows are
    not a conversation worth a digest: a scripted exchange, the compile's own
    digest call, an image run, a script's one-request agy call, or nothing
    left after condensing."""
    import session_binding
    if s.host == CLAUDE:
        text, messages = condense_claude(rows, lambda agent: helper_read_web(s.path, agent))
        if not scripted_exchange_ok(text):
            return None
        hints = miner_hints(messages)
        cwd = session_binding.transcript_cwd(s.path)
        project = _session_project(s.path, memory_root=memory_root, vault_root=vault_root, kept=kept)
        relayed = False
    else:
        # A script's call, while nobody has carried it on by hand.
        by_script = s.session in scripted and agy_requests(s.path) <= 1
        if own_agy_digest(rows) or agy_image_run(s.path) or by_script:
            return None
        cwd = agy_cwd(rows)
        project, relayed = project_for_agy(rows, vault_root, kept)
        text, hints = condense_agy(rows, relayed=relayed), []
    if not text.strip():
        return None
    return {"host": s.host, "session": s.session, "project": _bucket(project), "cwd": cwd or "",
            "collected": now.isoformat(timespec="seconds"), "text": text, "hints": hints,
            "relayed": relayed}


def requeue_dropped(*, memory_root: "Path | None", since: str, dry_run: bool = False,
                    now: "datetime | None" = None) -> dict:
    """Queue again every slice a night dropped on or after `since` (a date,
    `YYYY-MM-DD`), rebuilt from its transcript read from the top to its end,
    with `collected` stamped now and `requeued` set, so it is not aged out
    again. The rebuild replaces any slice of that session already pending (a
    conversation carried on after its slice dropped has a newer one), and the
    session's bookmark moves to the end it read, so the next collect does not
    stage the same rows again. A session already rebuilt (`requeued` and
    pending) is left alone, which makes a second run a no-op. Returns what was
    queued and what could not be, and why (task 219: the 62 slices the 12-01
    model outage dropped). Like the collect, it queues nothing while a recall
    rule will not read."""
    import session_binding
    now = now or datetime.now(timezone.utc)
    vault_root = session_binding._vault_root(memory_root) if memory_root else None
    try:
        date.fromisoformat(since)
    except (TypeError, ValueError):
        raise ValueError(f"--since must be a date, YYYY-MM-DD, not {since!r}")
    kept = recall_exclusion.kept_apart(memory_root)
    if kept.problem:
        return {"queued": [], "pending_already": [], "lost": [], "error": f"{RULES_UNREAD}: {kept.problem}"}
    marks = load_bookmarks() or {}
    pending = {f.stem: _read_jsonl(f) for f in sorted(pending_dir().glob("*.jsonl"))}
    rebuilt = {str(r.get("session")) for rs in pending.values() for r in rs if r.get("requeued")}
    scripted = scripted_agy(now)
    out = {"queued": [], "pending_already": [], "lost": []}
    moved: dict = {}
    seen = set()
    for run in _read_jsonl(state_dir() / "runs.jsonl"):
        if str(run.get("at") or "")[:10] < since:
            continue
        for d in run.get("dropped") or []:
            host, sid = str(d.get("host") or ""), str(d.get("session") or "")
            if not sid or (host, sid) in seen:
                continue
            seen.add((host, sid))
            entry = {"host": host, "session": sid, "project": d.get("project") or ""}
            if sid in rebuilt:
                out["pending_already"].append(entry)
                continue
            if host == AGY:
                keys = [f"{AGY}:{sid}"]
            else:
                keys = [k for k in marks if k.startswith(f"{CLAUDE}:") and k.endswith("/" + sid)
                        and not _temp_key(k)]
            paths = [Path(str((marks.get(k) or {}).get("path") or "")) for k in keys]
            paths = [p for p in paths if str(p) not in ("", ".") and p.is_file()]
            if not paths:
                out["lost"].append(dict(entry, why="its transcript is gone"))
                continue
            key = next(k for k in keys if Path(str((marks.get(k) or {}).get("path") or "")) == paths[0])
            src = Source(host, key, sid, paths[0])
            try:
                rows, new_mark = read_new(src, None)
            except OSError as e:
                out["lost"].append(dict(entry, why=f"its transcript could not be read ({type(e).__name__})"))
                continue
            rec = stage_record(src, rows, memory_root=memory_root, vault_root=vault_root,
                               scripted=scripted, now=now, kept=kept)
            if rec is None:
                out["lost"].append(dict(entry, why="nothing in it is a conversation to digest"))
                continue
            rec["requeued"] = True
            out["queued"].append(dict(entry, project=rec["project"]))
            rebuilt.add(sid)
            for proj in list(pending):
                others = [r for r in pending[proj] if str(r.get("session")) != sid]
                if len(others) != len(pending[proj]):
                    pending[proj] = others
                    moved[proj] = True
            pending.setdefault(rec["project"], []).append(rec)
            moved[rec["project"]] = True
            marks[key] = new_mark
    if not dry_run and out["queued"]:
        for proj in moved:
            _write_lines(pending_dir() / f"{proj}.jsonl", pending[proj])
        _write_json(bookmarks_path(), marks)
    return out


def collect(*, memory_root: "Path | None", claude_root: "Path | None" = None, agy: "list | None" = None,
            only: "Path | None" = None, dry_run: bool = False, now: "datetime | None" = None) -> dict:
    """Read every transcript past its mark, stage the condensed slices, and
    move the marks. `only` stages one transcript (the `/work` dispatch).

    While one of the vault's recall rules will not read, nothing is staged and
    no mark moves: a session read then could be filed under the wrong project."""
    import session_binding
    now = now or datetime.now(timezone.utc)
    vault_root = session_binding._vault_root(memory_root) if memory_root else None
    kept = recall_exclusion.kept_apart(memory_root)
    if kept.problem:
        return {"sessions": 0, "staged": 0, "seeded": False, "by_project": {},
                "error": f"{RULES_UNREAD}: {kept.problem}"}
    sources = everything = discover(claude_root or claude_projects_root(), agy)
    if only is not None:
        target = Path(only).resolve()
        sources = [s for s in sources if s.path.resolve() == target] or [
            Source(CLAUDE, claude_key(target), target.stem, target)]
    marks = load_bookmarks()
    scripted = scripted_agy(now)
    seeded = False
    if marks is None:
        marks = seed_bookmarks(sources if only is None else [], now=now)
        seeded = True
    else:
        # Over every transcript, not only `only`'s: a session's other files
        # are placed at their ends in the same pass that retires its old key.
        marks = migrate_bookmarks(marks, everything)
    # Marks for temp-rooted folders, left from before they were skipped.
    marks = {k: v for k, v in marks.items() if not _temp_key(k)}
    report = {"sessions": 0, "staged": 0, "seeded": seeded, "by_project": {}}
    for s in sources:
        try:
            rows, new_mark = read_new(s, marks.get(s.key))
        except OSError:
            continue
        marks[s.key] = new_mark
        if not rows:
            continue
        report["sessions"] += 1
        rec = stage_record(s, rows, memory_root=memory_root, vault_root=vault_root,
                           scripted=scripted, now=now, kept=kept)
        if rec is None:
            continue
        bucket = rec["project"]
        report["staged"] += 1
        report["by_project"][bucket] = report["by_project"].get(bucket, 0) + 1
        if not dry_run:
            _append_jsonl(pending_dir() / f"{bucket}.jsonl", rec)
    if not dry_run:
        _write_json(bookmarks_path(), marks)
    return report


# ── the day's other inputs ───────────────────────────────────────────────────

def automemory_queue() -> Path:
    return state_dir() / "automemory.jsonl"


_AUTOMEMORY = re.compile(r"/\.claude/projects/([^/]+)/memory/[^/]+\.md$")


def note_automemory(payload: dict, *, now: "datetime | None" = None) -> bool:
    """The PostToolUse hook's entry: a write under an auto-memory folder is
    recorded for tonight's compile. Nothing is filed. The index file is not a
    note."""
    tool_input = payload.get("tool_input") if isinstance(payload, dict) else None
    path = (tool_input or {}).get("file_path") if isinstance(tool_input, dict) else None
    if not isinstance(path, str):
        return False
    norm = path.replace("\\", "/")
    m = _AUTOMEMORY.search(norm)
    if not m or norm.endswith("/MEMORY.md"):
        return False
    now = now or datetime.now(timezone.utc)
    _append_jsonl(automemory_queue(), {"path": path, "folder": m.group(1),
                                       "ts": now.isoformat(timespec="seconds"),
                                       "session": str(payload.get("session_id") or "")})
    return True


def _project_paths(vault_root: Path, project: str) -> list:
    import session_binding
    for y in sorted(Path(vault_root).joinpath("projects").glob("*/project.yaml")):
        slug, paths = session_binding._project_yaml(y)
        if (slug or y.parent.name) == project:
            return [p for p in paths if isinstance(p, str)]
    return []


_GH_REMOTE = re.compile(r"github\.com[:/]+([^/\s]+/[^/\s]+?)(?:\.git)?/?$")


def commits_and_prs(vault_root, project: str, since: datetime, runner) -> list:
    """The project's commits and merged PRs since the last compile, one line
    each. Best-effort: a repo that is gone or a `gh` that fails adds nothing."""
    out: list = []
    seen_repos = set()
    for raw in _project_paths(vault_root, project) if vault_root else []:
        repo = str(Path(raw).expanduser())
        if repo in seen_repos or not Path(repo).is_dir():
            continue
        seen_repos.add(repo)
        try:
            code, log, _ = runner(["git", "-C", repo, "log", "--all", "--no-merges",
                                   f"--since={since.isoformat()}", "--format=%h %ad %s",
                                   "--date=short", "-n", "40"], timeout=30)
            if code == 0:
                out += [f"commit {l}" for l in log.splitlines() if l.strip()]
            code, url, _ = runner(["git", "-C", repo, "remote", "get-url", "origin"], timeout=15)
            m = _GH_REMOTE.search(url.strip()) if code == 0 else None
            if m:
                code, js, _ = runner(["gh", "pr", "list", "-R", m.group(1), "--state", "merged",
                                      "--search", f"merged:>={since.date().isoformat()}",
                                      "--json", "number,title", "--limit", "20"], timeout=30)
                for pr in json.loads(js) if code == 0 and js.strip() else []:
                    out.append(f"merged PR {m.group(1)}#{pr.get('number')} {pr.get('title')}")
        except Exception:
            continue
    return out[:60]


_FM_LINE = re.compile(r"^(\w+):\s*(.*)$")


def _frontmatter(text: str) -> "tuple[dict, str]":
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---", 4)
    if end < 0:
        return {}, text
    fm = {}
    for line in text[4:end].splitlines():
        m = _FM_LINE.match(line)
        if m:
            fm[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    nl = text.find("\n", end + 4)
    return fm, text[nl + 1:] if nl >= 0 else ""


def _section(body: str, heading: str, limit: int) -> str:
    m = re.search(rf"^## {re.escape(heading)}\s*$", body, re.M)
    if not m:
        return ""
    rest = body[m.end():]
    nxt = re.search(r"^## ", rest, re.M)
    return _cut((rest[: nxt.start()] if nxt else rest).strip(), limit)


def traces_for(memory_root: Path, project: str, days: set, limit: int = 15,
               placed: "dict | None" = None) -> list:
    """The day's session traces for the project — what each session asked and
    how it came out. `placed`, given while a recall rule names a project, is
    where the compile placed tonight's sessions: a project a rule names counts
    over the trace's own label, and a trace with no label goes to the general
    bucket only with its session. Otherwise nobody knows whose it is, and it is
    shown to no project."""
    out = []
    episodic = Path(memory_root) / "memory" / "episodic"
    if not episodic.is_dir():
        return out
    for p in sorted(episodic.rglob("*.md")):
        try:
            with open(p, encoding="utf-8") as f:
                head = f.read(4096)
        except OSError:
            continue
        fm, _ = _frontmatter(head)
        if fm.get("day", "")[:10] not in days:
            continue
        at = GENERAL if placed is None else placed.get(fm.get("session"))
        if (at if at not in (None, GENERAL) else fm.get("project") or at) != project:
            continue
        try:
            _, body = _frontmatter(p.read_text(encoding="utf-8"))
        except OSError:
            continue
        out.append(f"- {fm.get('title') or p.stem}: asked {_section(body, 'Asked', 300)!r}; "
                   f"outcome {_section(body, 'Outcome', 600)!r}")
        if len(out) >= limit:
            break
    return out


# ── the model calls ──────────────────────────────────────────────────────────

@dataclass
class CallResult:
    text: str = ""
    cost_usd: float = 0.0
    error: str = ""
    envelope: "dict | None" = None
    stopped: bool = False  # the night's budget refused the call: nothing was asked
    cut: bool = False  # an agy answer that still stops mid-sentence after a second ask


def claude_argv(model: str, budget: float) -> list:
    """The shape `field_brief.py` uses, with no tools at all: the compile
    reads what it is given and answers in JSON.

    `claude_call.UNATTENDED` leaves out the operator's global `~/.claude/CLAUDE.md`,
    which the scratch directory does not, and states the effort."""
    settings = {"disableAllHooks": True}
    return ["claude", "-p", "--model", model, "--no-session-persistence", "--tools=",
            "--settings", json.dumps(settings), *claude_call.UNATTENDED,
            "--strict-mcp-config", "--disable-slash-commands",
            "--output-format", "json", "--max-budget-usd", f"{budget:.2f}"]


def run_claude(prompt: str, *, model: str, budget: float, runner) -> CallResult:
    """One `claude -p` from a scratch directory with the user's settings left
    out (claude_argv), so no CLAUDE.md or memory index is loaded and no session
    transcript is left behind to be read tomorrow."""
    cwd = tempfile.mkdtemp(prefix="lesson-compile-")
    try:
        code, out, err = runner(claude_argv(model, budget), input_text=prompt, cwd=cwd,
                                timeout=CLAUDE_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        return CallResult(error=f"claude timed out after {CLAUDE_TIMEOUT_SEC} s")
    except OSError as e:
        return CallResult(error=f"claude could not be started ({type(e).__name__})")
    finally:
        shutil.rmtree(cwd, ignore_errors=True)
    try:
        res = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
    except ValueError:
        res = {}
    cost = float(res.get("total_cost_usd") or 0.0) if isinstance(res, dict) else 0.0
    env_ = res if isinstance(res, dict) and res else None
    if not isinstance(res, dict) or res.get("is_error") or "result" not in res:
        tail = (err or "").strip()[-300:] or (str(res.get("result")) if isinstance(res, dict) else "")
        return CallResult(cost_usd=cost, error=tail or f"claude exited {code} with no result", envelope=env_)
    return CallResult(text=str(res.get("result") or ""), cost_usd=cost, envelope=env_)


# agy 1.6.1 dropped the version from the names it shows ("Gemini 4 Hydrogen
# (Medium)" became "Gemini Hydrogen (Medium)"), so the number is optional.
_AGY_MEDIUM = re.compile(r"^(\S+)\t(Gemini (?:(\d+(?:\.\d+)*) )?(\w+) \(Medium\))\s*$")
# What agy says first when it does not know the model it was given.
_AGY_UNKNOWN_MODEL = ("invalid model selection", "not recognized as a known model")


def _head(text: str, n: int = AGY_ERROR_CHARS) -> str:
    return (text or "").strip()[:n]


def choose_agy_model(runner, configured: str = "") -> "tuple[str, str]":
    """`(model, "")` for the model tonight's agy digests use, or `("", reason)`
    when there is none. A configured model must be one `agy models` serves,
    by its name or its id. Otherwise the newest medium-effort model of the
    first family in AGY_DIGEST_FAMILIES that agy serves; a name without a
    version is newer than any with one."""
    try:
        code, out, err = runner(["agy", "models"], timeout=60)
    except Exception as e:
        return "", f"`agy models` failed ({type(e).__name__})"
    if code != 0:
        return "", f"`agy models` exited {code}: {_head(err) or 'no message'}"
    rows = [line.strip().split("\t", 1) for line in out.splitlines() if "\t" in line]
    if configured:
        if any(configured in (r[0].strip(), r[1].strip()) for r in rows if len(r) == 2):
            return configured, ""
        return "", (f"lesson_compile.flash_model is {configured!r}, which agy does not serve: "
                    "set it to a model `agy models` lists, or clear it")
    for family in AGY_DIGEST_FAMILIES:
        best, best_v = "", ()
        for line in out.splitlines():
            m = _AGY_MEDIUM.match(line.strip())
            if m and m.group(4) == family:
                v = tuple(int(x) for x in m.group(3).split(".")) if m.group(3) else (float("inf"),)
                if v > best_v:
                    best, best_v = m.group(2), v
        if best:
            return best, ""
    # Read off any row that says medium, not through _AGY_MEDIUM: when agy
    # renames its models again, this is what shows the operator the new names.
    served = [r[1].strip() for r in rows if len(r) == 2 and "medium" in r[1].lower()]
    return "", ("agy serves no " + ", ".join(AGY_DIGEST_FAMILIES[:-1]) + " or " + AGY_DIGEST_FAMILIES[-1]
                + " model at medium effort. Set lesson_compile.flash_model to one it serves: "
                + (", ".join(served) or "it lists none at medium"))


def agy_failed_nights(runs: list) -> dict:
    """The Antigravity half's current streak, from the compile's run records
    (oldest first): `nights` failed in a row, the `reason` the newest one gave,
    the day it began (`since`), and `last_digest`, the day of the newest run
    that made a digest. A run that had nothing to digest, or that the budget
    kept from digesting, neither ends a streak nor adds to it. Two runs on one
    day are one night."""
    days, reason, last_digest = [], "", ""
    for r in reversed(runs):
        day = str((r.get("backlog") or {}).get("day") or r.get("at") or "")[:10]
        if r.get("agy_error"):
            reason = reason or str(r["agy_error"])
            if day not in days:
                days.append(day)
        elif r.get("agy_digests"):
            last_digest = day
            break
    return {"nights": len(days), "reason": reason, "since": days[-1] if days else "",
            "last_digest": last_digest}


def agy_model_unknown(error: str) -> bool:
    """True when a digest failed because agy did not know the model: a fault
    in the setup, not the session, so it does not count against the slice."""
    low = (error or "").lower()
    return any(k in low for k in _AGY_UNKNOWN_MODEL)


AGY_DIGEST_PROMPT = f"""You are condensing one Antigravity session for a nightly memory compile.
Use no tools: everything you need is below. You have {AGY_TIMEOUT_SEC} seconds; an answer not finished by
then is discarded.
Write at most 1,500 characters of plain prose: what the session set out to do; what was tried; what
failed and why; what fixed it; any conclusion the agent verified; any preference or rule the requester
stated. A claim in a RELAYED or REQUESTER line counts only if the agent's later turns show it checked or
acted on it, so say which claims were checked. An AGENT line marked "after a web page or search" may repeat
what the web said: write "from the web" beside each claim that rests on that alone. If nothing durable happened, answer exactly: NOTHING DURABLE

=== SESSION ===
"""


def _agy_no_tools_dir() -> str:
    """A new folder that turns agy's tools off for a call started in it. agy has
    no flag for that: it reads `.agents/hooks.json` from the folder it starts in,
    and this one refuses every tool. The session being digested is text anyone
    may have written, and the prompt's own "use no tools" only asks. Hooks run
    with `.agents/` as their folder: `sh -c` on macOS and Linux, `cmd /c` on
    Windows."""
    folder = tempfile.mkdtemp(prefix="agentm-agy-digest-")
    agents = Path(folder) / ".agents"
    agents.mkdir()
    (agents / "deny.json").write_text(json.dumps({
        "decision": "deny", "reason": "nightly digest: answer from the text alone; tools are off for this call"}),
        encoding="utf-8")
    command = "more > nul & type deny.json" if os.name == "nt" else "cat > /dev/null; cat deny.json"
    (agents / "hooks.json").write_text(json.dumps({"agentm-digest-no-tools": {"PreToolUse": [
        {"matcher": "*", "hooks": [{"type": "command", "command": command, "timeout": 10}]}]}}), encoding="utf-8")
    return folder


# A sentence's end: the mark, then only marks that close, attached to it.
_SENTENCE_END = re.compile(r"""[.!?…。！？]["'”’)\]}*_`]*$""")
_OPEN_TAG = re.compile(r"(?<![A-Za-z0-9_])<[A-Za-z/!][^<>]*$")  # not the less-than in a<b
_CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)[\s\S]*?(?<!`)\1(?!`)")  # closed by a run as long as it opened


def agy_answer_cut(text: str) -> bool:
    """Whether an agy print-mode answer stops mid-sentence or mid-tag. agy takes
    a literal tag such as <thought> in an answer for its own and drops everything
    from there on, with exit 0 and nothing on stderr. A cut that happens to fall
    right after a full stop cannot be told from a finished answer."""
    t = (text or "").strip()
    if not t:
        return False
    prose, fenced = [], False  # the lines outside code fences, a blank where a block stood
    for line in t.splitlines():
        mark = line.strip()
        if fenced:
            fenced = not (len(mark) >= 3 and set(mark) == {"`"})  # only a bare fence closes
        elif mark.startswith("```"):
            fenced = True
            prose.append("")
        else:
            prose.append(line)
    if fenced:
        return True
    end = prose[-1]
    if not end or end.strip(" \"'`*_.") == "NOTHING DURABLE":  # ends on a whole block, or says so
        return False
    last = re.split(r"\n\s*\n", "\n".join(prose))[-1]
    loose = _CODE_SPAN.sub("", last.replace("\\``", "`"))  # what is outside closed code spans
    return "`" in loose or _OPEN_TAG.search(loose) is not None or _SENTENCE_END.search(end) is None


def digest_agy(text: str, *, model: str, runner) -> CallResult:
    """One digest. An answer cut short is asked for once more. If that one is cut
    too, or fails, the longer answer in hand is used and marked `cut`: calling it
    a failure would spend one of the slice's attempts."""
    # CRICKETS_HOOKS=off: no crickets hook runs in the digest call either.
    env = dict(os.environ, AGENTM_AGY_RECALL="off", CRICKETS_HOOKS="off")
    folder, short = None, ""
    try:
        folder = _agy_no_tools_dir()
        for _ in range(2):
            code, out, err = runner(["agy", "-p", AGY_DIGEST_PROMPT + text, "--model", model,
                                     "--print-timeout", f"{AGY_TIMEOUT_SEC}s"], cwd=folder,
                                    timeout=AGY_TIMEOUT_SEC + 30, env=env)
            answer = out.strip() if code == 0 else ""
            if not answer:
                if short:
                    break
                return CallResult(error=_head(err) or f"agy exited {code}")
            if not agy_answer_cut(answer):
                return CallResult(text=answer)
            short = max(short, answer, key=len)
    except Exception as e:
        if not short:
            return CallResult(error=f"agy failed ({type(e).__name__})")
    finally:
        if folder:
            shutil.rmtree(folder, ignore_errors=True)
    return CallResult(text=short, cut=True)


_ESCAPE = re.compile(r'\\(["\\/bfnrtu]?)')


def _repair_escapes(raw: str) -> str:
    """Every backslash that does not start a valid JSON escape, doubled. A
    valid escape is consumed whole, so `\\\\` stays a pair."""
    return _ESCAPE.sub(lambda m: m.group(0) if m.group(1) else "\\\\", raw)


def parse_json_reply(text: str) -> "dict | None":
    """The JSON object in a model's reply, fenced or bare; None when there is
    none. A reply about shell code tends to carry what strict JSON refuses —
    a raw newline inside a string, a `\\$` or `\\(` escape — so control
    characters are allowed and an invalid escape is read as a literal
    backslash before the reply is given up on."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    raw = m.group(0)
    for candidate in (raw, _repair_escapes(raw)):
        try:
            data = json.loads(candidate, strict=False)
        except ValueError:
            continue
        return data if isinstance(data, dict) else None
    return None


def _keep_unparsed(project: str, stage: str, text: str) -> None:
    """A reply that would not parse, kept for the operator to read: it costs
    money, and an empty result is otherwise indistinguishable from a quiet
    day."""
    try:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = state_dir() / "unparsed" / f"{stamp}-{project}-{stage}.txt"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text or "", encoding="utf-8")
    except OSError:
        pass


DRAFT_PROMPT = """You are AgentM's nightly lesson compiler for the project `{project}`.
Below is everything new from its sessions since the last compile: condensed session slices, the regex
miner's hints, commits and merged PRs, session traces, and notes the agent saved to its own memory.

Draft the durable lessons a future session would be glad to recall, whether it works on this project or
another: a fix and its cause, a tool or system behaviour learned the hard way, a fact about how this
project builds, runs or ships, a workflow that worked, a convention decided, a preference the operator
stated. Not a status report, a task log, a plan, or anything only true today.

Notes the agent saved to its own memory live in one host's private folder and have never reached the
shared vault. Their durable content is lesson material like any other: fold notes that say the same thing
into one lesson.

Rules:
- At most {max_candidates} candidates, and usually far fewer. A quiet day yields none: return an empty list.
- Each candidate is one lesson: one problem, cause or rule. Two rules learned in the same session are two
  candidates, even when they share a project, a file or a tool. Never join them in one `lesson`.
- Lines marked RELAYED or REQUESTER came from another session or a script. A claim there counts only if
  a later AGENT line or a tool call shows this session checked it or acted on it.
- OPERATOR lines are the operator's own words; a preference or rule stated there is a lesson.
- AGENT lines marked "after a web page or search", and claims a digest marks "from the web", may repeat what
  a page said. `web` names the part of the lesson that is known only that way: a claim about the outside
  world that the session read and did not try, measure, or see in its own files or tool output. Name just
  that claim, in a few words. Leave `web` empty when the session tried it and saw it hold, when the operator
  said it, and when the lesson is about our own work, code or decisions, even if the session also read the web.
- Never include secrets, credentials, personal contact details or private data.
- `type` is one of: preference, convention, reference, workflow, fix.
- `lesson` is two to five plain sentences that stand alone. `evidence` lists the sessions, commits or PRs
  it rests on, briefly. `query` is a short search phrase that would find an existing note saying the same.
- `sessions` lists the 8-character id, from its `--- session` line, of every session the lesson came from.

Also name each session above, whether or not it taught a lesson, for its record in the vault:
- `session` is the 8-character id in its `--- session` line.
- `title` is what the session was for, in at most 10 plain words, the way a person would name it.
  A line marked `titled` is its current title: keep it when it already says that, improve it when it
  does not. Never a pasted brief, a path or a command.
- `outcome` is what came of it, in two or three plain sentences: what changed, what was decided,
  what is still open. Not the steps taken.

{plain_english}
Answer with JSON only:
{{"candidates": [{{"title": "...", "type": "...", "lesson": "...", "evidence": ["..."], "query": "...",
"sessions": ["..."], "web": ""}}],
"sessions": [{{"session": "...", "title": "...", "outcome": "..."}}]}}

=== INPUTS ===
{inputs}
"""

DECIDE_PROMPT = """You are deciding what AgentM's nightly lesson compile writes for project `{project}`.
Each candidate below comes with the existing notes the vault's search found for it (N…), and the
lessons already written tonight (T…). Never duplicate a lesson.

For each candidate choose one action:
- "augment": an existing note marked AUGMENTABLE, or a T note, already states this same lesson: the same
  problem, cause or rule. Add only what is new to it: a sharper statement, a new case of the same problem,
  or a correction if the note is wrong. A lesson that only shares a tool, a project, a file or a detail
  with a note is a different lesson, and it is "new". An AUGMENTABLE note is shown whole, with what earlier
  nights added to it: if it already says what you would add, the candidate is "drop".
  `kind` is one of sharpen, evidence, correct; "correct" means the note's title or main text is now wrong.
  `added` is at most 600 characters of plain prose, and holds only what belongs to that note's lesson.
  If a candidate holds a second lesson, give it its own action (usually "new") with the same candidate
  number; never carry it into `added`.
- "drop": the vault already holds it (in any note, augmentable or not) and there is nothing to add, or it
  is not a durable lesson after all, or it repeats another candidate you already kept.
- "new": nothing in the vault says it. Give `title`, `type` and `body` (the lesson, plain sentences).

Merge candidates that say the same thing into one action. At most {max_lessons} actions may be new or
augment; drop the rest. Fewer is better than churn.

{plain_english}
Answer with JSON only:
{{"actions": [{{"candidate": 1, "action": "new|augment|drop", "target": "N2|T1", "kind": "...",
"title": "...", "type": "...", "body": "...", "evidence": ["..."], "added": "...", "why": "..."}}]}}

=== CANDIDATES ===
{candidates}

=== WRITTEN TONIGHT ===
{tonight}
"""


# ── neighbours ───────────────────────────────────────────────────────────────

@dataclass
class Neighbour:
    rel: str            # memory-root-relative where it falls under it, else vault-relative
    title: str
    summary: str
    augmentable: bool


SEARCH_FAILED = "the memory search failed"


class SearchFailed(Exception):
    """The daemon's search gave no answer. Not the same as finding nothing: a
    lesson decided without its neighbours is filed again beside the card that
    already holds it."""


def _label(project: str) -> str:
    """The project a compile's cards may carry: none for the general bucket."""
    return "" if project == GENERAL else project


def _may_change(kept, project: str, label) -> bool:
    """Whether a lesson of `project` may be written into a card labelled
    `label`. A project a recall rule names writes only in its own: anywhere
    else its lesson would lose the label the rule knows it by."""
    return not kept.ruled(_label(project)) or kept.canonical(label) == kept.canonical(_label(project))


def search_neighbours(query: str, *, vault_root: Path, memory_root: Path, runner, question: str = "",
                      k: int = 6, project: str = GENERAL, kept=recall_exclusion.KeptApart()) -> list:
    """The daemon's own search over the whole vault, in the hybrid mode recall
    uses: the query's terms on the lexical arm and the lesson itself on the
    dense one (`-surface measure`: nobody reads these hits, so none counts as a
    recall). Session traces are records of a day, not lessons, and are left
    out, and so is every note a recall rule keeps apart from `project`: the
    daemon leaves those out before it picks its best, and each row is checked
    again here."""
    hidden = kept.hidden_from(_label(project))
    if hidden.problem:
        return []
    binary = os.environ.get("AGENTMD", "").strip() or "agentmd"
    try:
        import recall
        terms = recall._daemon_query_terms(query) or query
    except Exception:
        terms = query
    if not terms.strip():
        return []
    # A wide pool, because a project's own lists and plans crowd a lesson card
    # out of the top few: a card that already holds the lesson ranked 20th
    # behind six of its project's files in the first live run.
    argv = [binary, "search", "-json", "-surface", "measure", "-mode", "hybrid", "-k", str(max(k * 4, 24)),
            f"-note-project={_label(project)}"]
    if question.strip():
        argv += ["-question", question.strip()[:1000]]
    data, why = None, ""
    for _ in range(2):  # a busy machine answers the second time
        try:
            code, out, err = runner(argv + [terms], timeout=30)
            if code == 0:
                data = json.loads(out)
                break
            why = _head(err) or f"exited {code}"
        except Exception as e:
            why = type(e).__name__
    if data is None:
        raise SearchFailed(why)
    rows = data.get("results", []) if isinstance(data, dict) else data if isinstance(data, list) else []
    # The daemon answers vault-relative paths; a card is written by its path
    # under the memory root, which is the vault root itself on a flat layout.
    try:
        inner = Path(memory_root).resolve().relative_to(Path(vault_root).resolve()).as_posix()
    except ValueError:
        inner = None
    prefix = "" if inner in (None, ".") else inner + "/"
    out_rows = []
    for row in rows:
        path = row.get("path") if isinstance(row, dict) else None
        if not isinstance(path, str) or hidden.hides(path, row.get("project")):
            continue
        under = inner is not None and path.startswith(prefix)
        rel = path[len(prefix):] if under else path
        if rel.startswith("memory/episodic/"):
            continue
        augmentable = (under and rel.startswith(AUGMENT_CLASSES) and bool(row.get("type"))
                       and row.get("lifecycle") not in ("superseded", "archived")
                       and _may_change(kept, project, row.get("project")))
        summary = _cut(str(row.get("summary") or row.get("snippet") or ""), 400)
        if augmentable:
            summary = _card_text(Path(memory_root) / rel) or summary
        out_rows.append(Neighbour(rel, str(row.get("title") or Path(path).stem), summary, augmentable))
    # Lesson cards first, in rank order: they are what a candidate may
    # augment. The best read-only matches fill what is left, so the decision
    # still sees a design or a list that already says the same thing.
    cards = [n for n in out_rows if n.augmentable][: max(1, k - 2)]
    others = [n for n in out_rows if not n.augmentable][: k - len(cards)]
    return cards + others


CARD_CHARS = 1500
CARD_HEAD = 500
# A hidden addition is still named by its first sentence, cut to this length.
HIDDEN_LINE = 200
_ADDITION = re.compile(r"^\*\*(\d{4}-\d\d-\d\d) · [^*\n]*?(\w+)\*\*\s*\n+(.+?)(?=\n\*\*\d{4}-\d\d-\d\d · |\n## |\Z)",
                       re.M | re.S)


def _first_sentence(text: str, limit: int = HIDDEN_LINE) -> str:
    flat = " ".join(text.split())
    m = re.search(r"(?<=[.!?])\s", flat)
    return _cut(flat[: m.start()] if m else flat, limit)


def _card_text(path: Path) -> str:
    """A card the decision may add to, whole: its body below the frontmatter,
    with what earlier nights added. The search's 400-character summary showed
    only the top of a card, so a night could not see that a case was already
    there and added it again."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        text = text[end + 4:] if end != -1 else text
    if len(text) > CARD_CHARS:
        # A long card keeps its lesson at the top and its newest additions at
        # the end, and the repeats come from the end: two projects in one
        # night added the same case to a 3,000-character card because the
        # first one's addition sat past the cut.
        # Every addition in the cut middle is still named by its first
        # sentence: a night added a rule a long card already held there.
        tail_at = len(text) - (CARD_CHARS - CARD_HEAD)

        def _cut_off(m) -> bool:  # the addition's first sentence does not fit in the top
            return m.start(3) + len(m.group(3).split(". ")[0]) > CARD_HEAD

        hidden = [f"- {m.group(1)} · {m.group(2)}: {_first_sentence(m.group(3))}"
                  for m in _ADDITION.finditer(text) if _cut_off(m) and m.start() < tail_at]
        middle = ("\n[… earlier additions, first sentence each:]\n" + "\n".join(hidden) + "\n[…]\n"
                  if hidden else "\n[…]\n")
        text = text[:CARD_HEAD].rstrip() + middle + text[tail_at:].lstrip()
    return "\n".join("      " + l for l in text.splitlines() if l.strip())


def neighbours_for(c: dict, night, k: int = 8, project: str = GENERAL) -> list:
    """A candidate's neighbours in the compile of `project`, searched three times: by the query the model
    wrote for it, by its own title, and by its lesson's first sentence. The
    query alone missed cards that held the same lesson under the same title
    (the first unattended night refiled three of them), and query and title
    together missed a card holding the same procedure in other words (11-21).
    The result lists are interleaved, each one's best first, and cut to up to
    six lesson cards and the best read-only notes after them."""
    question = f"{c.get('title') or ''}. {c.get('lesson') or ''}"
    runs = []
    asks = (str(c.get("query") or ""), str(c.get("title") or ""), _first_sentence(str(c.get("lesson") or "")))
    for terms in dict.fromkeys(t for t in asks if t.strip()):
        runs.append(search_neighbours(terms, vault_root=night.vault_root, memory_root=night.memory_root,
                                      runner=night.runner, question=question, k=k, project=project, kept=night.kept))
    merged, seen = [], set()
    for row in (n for tier in itertools.zip_longest(*runs) for n in tier if n is not None):
        if row.rel not in seen:
            seen.add(row.rel)
            merged.append(row)
    cards = [n for n in merged if n.augmentable][: max(1, k - 2)]
    return cards + [n for n in merged if not n.augmentable][: k - len(cards)]


# ── writing ──────────────────────────────────────────────────────────────────

def with_addition(current: str, added: str, *, day: str, kind: str) -> "str | None":
    """The card's text with `added` at the end of its `## Added by dreaming`
    section, or in a new section at the end. Nothing already there moves or
    changes. None when the card already holds the words."""
    added = added.strip()
    if not added or " ".join(added.split()) in " ".join(current.split()):
        return None
    entry = f"**{day} · lesson compile · {kind}**\n\n{added}\n"
    lines = current.split("\n")
    at = next((i for i, l in enumerate(lines) if l.startswith(DREAMING_HEADING)), None)
    if at is None:
        return current.rstrip("\n") + "\n\n" + DREAMING_HEADING + "\n\n" + entry
    end = next((i for i in range(at + 1, len(lines)) if lines[i].startswith(("## ", "# "))), len(lines))
    head = "\n".join(lines[:end]).rstrip("\n") + "\n\n" + entry
    tail = "\n".join(lines[end:])
    return head + ("\n" + tail if tail else "")


@dataclass
class Written:
    rel: str
    title: str
    text: str
    action: str
    project: str = GENERAL


def _web_part(value) -> str:
    """A candidate's `web` as text. The draft may answer with a list or a bare
    yes; only an empty or a negative answer leaves the lesson trusted."""
    parts = value if isinstance(value, list) else [value]
    said = "; ".join(p.strip() for p in parts if isinstance(p, str) and p.strip())
    if said:
        return "" if said.lower().strip(".") in ("none", "no", "n/a", "false", "null") else said
    return "part of this lesson" if any(p and not isinstance(p, str) for p in parts) else ""


def _web_note(web: str) -> str:
    return f"From the web, not checked here: {_cut(web, 300)}"


def _lesson_body(body: str, evidence: list, web: str = "") -> str:
    out = body.strip() + "\n"
    ev = [_web_note(web)] if web else []
    ev += [e for e in (evidence or []) if isinstance(e, str) and e.strip()]
    if ev:
        out += "\n## Evidence\n\n" + "\n".join(f"- {_cut(e, 300)}" for e in ev[:8]) + "\n"
    return out


def file_new(memory_root: Path, *, project: str, title: str, mtype: str, body: str, evidence: list,
             day: str, stamps: "dict | None" = None, kept=recall_exclusion.KeptApart(),
             web: str = "") -> "Path | None":
    """File a new lesson. A lesson of a project a recall rule names carries its
    label whatever its type. `web` is the part of it known only from the web;
    with one, the lesson is filed as fetched text and its Evidence names the
    part. Neither a web lesson nor one the rules keep apart from a card ever
    updates or supersedes that card: it is filed beside.

    `stamps`, when given, are extra frontmatter the card is born with, and they
    make the write add-only: a decision to update, supersede or reinforce a note
    already on file writes nothing. The canary (task 212) files its test card
    this way, so it is marked from its first byte and can never change a real
    note."""
    import card_shape
    import filing_engine
    import session_binding
    mtype = mtype if mtype in LESSON_TYPES else "reference"
    text = _lesson_body(body, evidence, web)
    slug = card_shape.kebab(title)[:60].strip("-") or "lesson"
    binding = session_binding.Binding(_label(project) or None, None)
    label = (session_binding.stamps(binding) if kept.ruled(project)
             else session_binding.stamps_for_type(binding, mtype))
    extra = {"captured": day, **label, **(stamps or {})}
    decision = filing_engine.decide(memory_root, title=title, body=text, slug=slug, type_hint=mtype,
                                    confidence="medium",
                                    source="external-fetch" if web else "conversation")
    if stamps and decision.op != "add":
        return None
    if decision.op in ("update", "supersede") and decision.related:
        # Both write the other card's name into this one, and a supersede
        # writes this one's into the other.
        theirs = _frontmatter(_read(Path(memory_root) / decision.related))[0].get("project")
        if (web or kept.hidden_from(_label(project)).hides(decision.related, theirs)
                or not _may_change(kept, project, theirs)):
            decision.op, decision.related, decision.flags = "add", None, []
    if decision.op == "noop":
        filing_engine.apply(memory_root, decision, body=text)
        return None
    return filing_engine.apply(memory_root, decision, body=text, title=title,
                               tags=["lesson-compile"], extra=extra)


def augment(memory_root: Path, rel: str, *, added: str, kind: str, day: str) -> bool:
    p = Path(memory_root) / rel
    if not p.is_file():
        return False
    current = p.read_text(encoding="utf-8")
    new = with_addition(current, added, day=day, kind=kind if kind in ("sharpen", "evidence", "correct")
                        else "evidence")
    if new is None:
        return False
    p.write_text(new, encoding="utf-8")
    return True


def _same(a: str, b: str) -> bool:
    return difflib.SequenceMatcher(None, " ".join(a.lower().split()), " ".join(b.lower().split())).ratio() \
        >= SAME_LESSON_RATIO


# ── the compile ──────────────────────────────────────────────────────────────

@dataclass
class Night:
    settings: Settings
    runner: object
    memory_root: Path
    vault_root: Path
    day: str
    dry_run: bool = False
    spent: float = 0.0
    # The night's replies, counted by the full id of the model that wrote them.
    answered: dict = field(default_factory=dict)
    written: list = field(default_factory=list)
    report: dict = field(default_factory=dict)
    # Task 227: the night's budget and the spend ledger. Neither is set when
    # the compile is run without them (the tests, a backfill): the dollar
    # limits of `settings` are then the whole of it.
    budget: "dreaming_budget.NightBudget | None" = None
    ledger: object = None
    # The canary's run (task 212): frontmatter every new card is born with.
    # Set, the night only adds: no augment, no trace summary, no write that
    # would change a note already on file.
    stamps: dict = field(default_factory=dict)
    check: str = CHECK  # the name the spend ledger books this night's calls under
    # A check (the canary) asks the ledger before every call whatever its mode,
    # as every Claude-driven check must (task 212 step 5).
    always_ask: bool = False
    plain_words: "frozenset | None" = None  # your everyday words, read on the first write
    # Which projects' notes the vault's recall rules keep apart, read once.
    kept: "recall_exclusion.KeptApart | None" = None

    def __post_init__(self) -> None:
        if self.kept is None:
            self.kept = recall_exclusion.kept_apart(self.memory_root)

    @property
    def quota_mode(self) -> bool:
        return self.ledger is not None and (self.always_ask or getattr(self.ledger, "mode", "") == "quota")

    def left(self, project_spent: float) -> float:
        if self.quota_mode:
            return self.ledger.left()
        return max(0.0, min(self.settings.project_cap_usd - project_spent,
                            self.settings.night_cap_usd - self.spent))

    def stop_reason(self) -> str:
        return "budget reached" if self.quota_mode else "cost cap reached"

    def claude(self, prompt: str, project_spent: float) -> CallResult:
        """One Claude call within what the night may still spend.

        In quota mode the spend ledger holds the call's most, settles it with
        what the call reported, and refuses it once the night's share of the
        Claude week is gone (`stopped` is then set and nothing was asked). In
        fallback the old dollar limits bound the call and the ledger, if wired,
        books what it cost, so the week's tally is whole once the price arrives.
        """
        if not self.quota_mode:
            res = run_claude(prompt, model=self.settings.model, budget=self.left(project_spent),
                             runner=self.runner)
            claude_call.count(self.answered, res.envelope)
            if self.ledger is not None:
                try:
                    self.ledger.record(self.check, res.cost_usd)
                except Exception:  # a ledger fault must not cost the night its lessons
                    pass
            return res
        hold_usd = min(self.left(project_spent), PER_CALL_HOLD_USD)
        try:
            hold = self.ledger.ask(self.check, hold_usd, model=self.settings.model)
        except Exception as exc:  # spend_ledger.Stopped, or a ledger that will not read
            return CallResult(error=f"{self.stop_reason()}: {exc}", stopped=True)
        res = run_claude(prompt, model=self.settings.model, budget=hold_usd, runner=self.runner)
        claude_call.count(self.answered, res.envelope)
        try:
            self.ledger.settle(hold, res.envelope, answered=bool(res.envelope))
        except Exception:
            pass
        return res


def spend_path() -> Path:
    return state_dir() / "spend.json"


def _inputs_text(slices: list, automemory: list, history: list, traces: list) -> str:
    parts = []
    for s in slices:
        head = f"--- session {s['session'][:8]} ({s['host']}{', ' + s['cwd'] if s.get('cwd') else ''})"
        if s.get("trace_title"):
            head += f" titled {json.dumps(s['trace_title'], ensure_ascii=False)}"
        body = s.get("digest") or s.get("text") or ""
        hints = "\n".join(f"  hint: {h}" for h in s.get("hints") or [])
        parts.append(f"{head}\n{body}" + (f"\n{hints}" if hints else ""))
    if automemory:
        parts.append("--- notes the agent saved to its own memory\n" + "\n\n".join(automemory))
    if history:
        parts.append("--- commits and merged PRs\n" + "\n".join(history))
    if traces:
        parts.append("--- session traces\n" + "\n".join(traces))
    return _fit("\n\n".join(parts), PROJECT_INPUT_CHARS)


def _render_candidates(cands: list, neighbours: list) -> str:
    out = []
    for i, (c, ns) in enumerate(zip(cands, neighbours), 1):
        out.append(f"[{i}] {c.get('title')} ({c.get('type')})\n{c.get('lesson')}\n"
                   f"evidence: {'; '.join(map(str, c.get('evidence') or []))}")
        for j, n in enumerate(ns, 1):
            flag = "AUGMENTABLE" if n.augmentable else "read-only"
            sep = "\n" if "\n" in n.summary else " "
            out.append(f"   N{i}.{j} [{flag}] {n.rel} — {n.title}:{sep}{n.summary}")
    return "\n".join(out)


def _lesson_sources(cand: dict, heads: dict) -> list:
    """The night's sessions a drafted lesson names, as full ids: its `sessions`
    list and its evidence lines are both read, since the draft cites a session
    either way. A head counts at the start of a word, so a full id the draft
    wrote out matches too."""
    named = cand.get("sessions")
    evidence = cand.get("evidence")
    text = "\n".join(map(str, [*(named if isinstance(named, list) else [named or ""]),
                               *(evidence if isinstance(evidence, list) else [evidence or ""])]))
    out: list = []
    for head, ids in heads.items():
        if re.search(rf"(?<![0-9A-Za-z]){re.escape(head)}", text):
            out += [i for i in ids if i not in out]
    return out


def _named(act: dict, among: list) -> list:
    """What `among`, one item for each candidate, holds for the candidates an
    action names."""
    cands = act.get("candidate")
    out = []
    for c in cands if isinstance(cands, list) else [cands]:
        try:
            i = int(c) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(among):
            out.append(among[i])
    return out


def _action_web(act: dict, webs: list) -> str:
    """The part of one decision known only from the web: its candidates', or
    every candidate's when it names none, since any of them may be in it."""
    return "; ".join(dict.fromkeys(w for w in _named(act, webs) or webs if w))


def _action_sources(act: dict, sources: list, every: list) -> "tuple[list, str]":
    """The sessions one decision rests on: its candidate's, or, when the
    candidate names none the night read (or the decision names no candidate),
    every session of the project's night, marked `night` so a reader can tell
    the two apart."""
    out = list(dict.fromkeys(s for found in _named(act, sources) for s in found))
    return (out, "draft") if out else (list(every), "night")


def compile_project(night: Night, project: str, *, slices: list, automemory: list, history: list,
                    traces: list, project_spent: float = 0.0) -> dict:
    """One project's compile: draft, search, decide, write. Returns its report."""
    rep = {"project": project, "slices": len(slices), "candidates": 0, "new": [], "augmented": [],
           "corrected": [], "rewritten": [], "dropped": 0, "cost_usd": 0.0, "error": "", "actions": [], "unplain": []}
    if night.kept.problem:
        rep["error"] = f"{RULES_UNREAD}: {night.kept.problem}"
        return rep
    if night.left(project_spent) < MIN_CALL_USD:
        rep["error"] = night.stop_reason()
        return rep
    slices = _with_trace_titles(night, slices)
    inputs = _inputs_text(slices, automemory, history, traces)
    draft = night.claude(DRAFT_PROMPT.format(project=project, max_candidates=MAX_CANDIDATES, inputs=inputs,
                                             plain_english=plain_english.section(
                                                 "every title, lesson and outcome")),
                         project_spent)
    night.spent += draft.cost_usd
    project_spent += draft.cost_usd
    rep["cost_usd"] += draft.cost_usd
    if draft.stopped:
        rep["error"] = night.stop_reason()
        return rep
    if draft.error:
        rep["error"] = f"draft: {draft.error}"
        return rep
    drafted = parse_json_reply(draft.text)
    if drafted is None:
        _keep_unparsed(project, "draft", draft.text)
        rep["error"] = "draft: the reply held no JSON"
        return rep
    rep["summarized"] = [] if night.stamps else apply_session_summaries(night, slices, drafted.get("sessions"))
    cands = [c for c in drafted.get("candidates") or [] if isinstance(c, dict)
             and str(c.get("lesson") or "").strip()][:MAX_CANDIDATES]
    # Which conversation each lesson came from, for the record (task 215):
    # the slices' 8-character heads, as the draft saw them, back to full ids.
    heads: dict = {}
    for s in slices:
        sid = str(s.get("session") or "")
        if sid and sid not in heads.setdefault(sid[:8], []):
            heads[sid[:8]].append(sid)
    every = [i for ids in heads.values() for i in ids]
    # The night's own duplicates, before any search: one lesson said twice is
    # one candidate, and it keeps the sessions of both.
    unique: list = []
    sources: list = []
    webs: list = []
    for c in cands:
        found = _lesson_sources(c, heads)
        web = _web_part(c.get("web"))
        twin = next((k for k, u in enumerate(unique) if _same(str(c["lesson"]), str(u["lesson"]))), None)
        if twin is None:
            unique.append(c)
            sources.append(found)
            webs.append(web)
        else:
            sources[twin] += [s for s in found if s not in sources[twin]]
            webs[twin] = "; ".join(dict.fromkeys(w for w in (webs[twin], web) if w))
    cands = unique
    rep["candidates"] = len(cands)
    if not cands:
        return rep
    try:
        neighbours = [neighbours_for(c, night, project=project) for c in cands]
    except SearchFailed as e:
        rep["error"] = f"{SEARCH_FAILED}: {e}"
        return rep
    rep["searched"] = [{"title": _cut(str(c.get("title") or ""), 120), "query": _cut(str(c.get("query") or ""), 200),
                        "neighbours": [n.rel for n in ns]} for c, ns in zip(cands, neighbours)]
    if night.left(project_spent) < MIN_CALL_USD:
        rep["error"] = f"{night.stop_reason()} before the decision"
        return rep
    # Tonight's lessons this project may be shown and may add to; `T` numbers
    # count these, not every lesson of the night.
    hidden = night.kept.hidden_from(_label(project))
    written = [w for w in night.written if not hidden.hides(w.rel, _label(w.project))
               and _may_change(night.kept, project, _label(w.project))]
    tonight = "\n".join(f"T{i} {w.rel} — {w.title}: {_cut(w.text, 300)}"
                        for i, w in enumerate(written, 1)) or "(none)"
    decide = night.claude(DECIDE_PROMPT.format(project=project, max_lessons=night.settings.max_lessons,
                                               candidates=_render_candidates(cands, neighbours), tonight=tonight,
                                               plain_english=plain_english.section(
                                                   "every title, body and added text")),
                          project_spent)
    night.spent += decide.cost_usd
    rep["cost_usd"] += decide.cost_usd
    if decide.stopped:
        rep["error"] = f"{night.stop_reason()} before the decision"
        return rep
    if decide.error:
        rep["error"] = f"decide: {decide.error}"
        return rep
    decided = parse_json_reply(decide.text)
    if decided is None:
        _keep_unparsed(project, "decide", decide.text)
        rep["error"] = "decide: the reply held no JSON"
        return rep
    writes = 0
    corrections: list = []
    for act in decided.get("actions") or []:
        if not isinstance(act, dict):
            continue
        kind = act.get("action")
        came_from, by = _action_sources(act, sources, every)
        web = _action_web(act, webs)
        rep["actions"].append({"action": str(kind), "title": _cut(str(act.get("title") or ""), 120),
                               "target": str(act.get("target") or ""), "why": _cut(str(act.get("why") or ""), 300),
                               "sessions": came_from, "sessions_from": by, **({"web": _cut(web, 300)} if web else {})})
        if kind not in ("new", "augment") or writes >= night.settings.max_lessons \
                or (kind == "augment" and night.stamps):
            rep["dropped"] += 1
            continue
        # One lesson with leaked tool-call markup is dropped; the rest still land.
        try:
            evidence = act.get("evidence")
            text = [act.get("added" if kind == "augment" else "body") or "",
                    *(evidence if isinstance(evidence, list) else []), web]
            markup_gate.check("\n".join(map(str, text)), title=str(act.get("title") or ""))
        except markup_gate.RefusedMarkup as e:
            rep["actions"][-1]["why"] = f"refused: {e}"
            rep["dropped"] += 1
            continue
        if kind == "augment":
            target = _resolve_target(str(act.get("target") or ""), act.get("candidate"), neighbours, written)
            if target is None:
                rep["dropped"] += 1
                continue
            added = str(act.get("added") or "").strip()
            if added and web:
                added += f" ({_web_note(web)})"
            akind = str(act.get("kind") or "")
            if night.dry_run or augment(night.memory_root, target, added=added, kind=akind, day=night.day):
                rep["augmented"].append(target)
                _note_unplain(rep, night, target, "augment", "", added)
                # An addition leaves the title and main text above it as they
                # were, so a corrected card reads against itself until they change.
                if akind == "correct":
                    rep["corrected"].append(target)
                    corrections.append((target, added, web))
                writes += 1
            continue
        title = _cut(str(act.get("title") or ""), 120)
        body = str(act.get("body") or "").strip()
        if not title or not body:
            rep["dropped"] += 1
            continue
        if any(_same(body, w.text) for w in written):
            rep["dropped"] += 1
            continue
        if night.dry_run:
            rep["new"].append(title)
            _note_unplain(rep, night, title, "new", title, body)
            written.append(Written("(dry run)", title, body, "new", project))
            night.written.append(written[-1])
            writes += 1
            continue
        try:
            path = file_new(night.memory_root, project=project, title=title, mtype=str(act.get("type") or ""),
                            body=body, evidence=act.get("evidence") or [], day=night.day,
                            stamps=night.stamps or None, kept=night.kept, web=web)
        except Exception as e:  # the volume gate, a contract that will not parse
            rep["error"] = f"filing: {e}"
            break
        if path is None:
            rep["dropped"] += 1
            continue
        rel = Path(path).resolve().relative_to(Path(night.memory_root).resolve()).as_posix()
        rep["new"].append(rel)
        _note_unplain(rep, night, rel, "new", title, body)
        written.append(Written(rel, title, body, "new", project))
        night.written.append(written[-1])
        writes += 1
    if corrections:
        try:
            rewrite_corrected(night, rep, corrections, project_spent + decide.cost_usd)
        except Exception as e:  # the cards are written: the night keeps them and names these
            rep["rewrite_error"] = f"{type(e).__name__}: {e}"[:300]
    return rep


REWRITE_WORDS = "every new sentence, title and summary"


def rewrite_corrected(night, rep: dict, corrections: list, project_spent: float) -> None:
    """Change what each corrected card says above its correction. `corrected`
    keeps the cards this could not change, which a person has to. A correction
    the session knows only from the web stays an addition: what an outside page
    said may be added to a card and marked, and does not replace what it says."""
    notes, news = {}, []
    for rel, added, web in corrections:
        if web:
            continue
        try:
            text = (Path(night.memory_root) / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        notes[rel] = note_corrections.Note(rel, text)
        news.append(f"About {rel}: {added}")
    if not notes or night.left(project_spent) < MIN_CALL_USD:
        return
    out = note_corrections.correct(
        night.memory_root, "\n\n".join(news), list(notes.values()), parse=parse_json_reply, day=night.day,
        ask=lambda prompt: night.claude(prompt, project_spent), dry_run=night.dry_run,
        plain_english=plain_english.section(REWRITE_WORDS))
    night.spent += out["cost_usd"]
    rep["cost_usd"] += out["cost_usd"]
    rep["rewritten"] = out["rewritten"]
    rep["rewrite_refused"] = out["refused"]
    if out["error"]:
        rep["rewrite_error"] = out["error"][:300]
    done = {row["note"] for row in out["rewritten"]}
    rep["corrected"] = [rel for rel in rep["corrected"] if rel not in done]


# ── what a release made untrue ───────────────────────────────────────────────

# How far back a repository's first check looks.
FIRST_RELEASE_DAYS = 7
RELEASES = "(releases)"  # what the day's spend books the checks under


def releases_path() -> Path:
    return state_dir() / "releases.json"


def releases_by_hand_path() -> Path:
    """What `check-releases` found when someone ran it, until the next night
    takes it into its own record, which the morning note reads."""
    return state_dir() / "releases-by-hand.jsonl"


def _own_repositories(night, me: str, only_project: "str | None") -> "tuple[dict, list]":
    """`({repository: [projects that list it]}, reports of those GitHub would not
    name)`. A repository that was renamed goes by the name it has now, so one
    listed under both is read once. Someone else's is left out: it is someone
    else's word on what is true."""
    import session_binding
    listed: dict = {}
    for y in sorted(night.vault_root.joinpath("projects").glob("*/project.yaml")):
        try:
            parsed = session_binding.parse_project_yaml(y.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        slug = parsed.slug or y.parent.name
        for repo in parsed.repositories if only_project in (None, slug) else []:
            if repo.split("/", 1)[0].lower() == me:
                listed.setdefault(repo, []).append(slug)
    repos, failed = {}, []
    for repo, projects in listed.items():
        try:
            code, name, err = night.runner(["gh", "api", f"repos/{repo}", "--jq", ".full_name"], timeout=30)
        except Exception as e:
            code, name, err = 1, "", type(e).__name__
        name = name.strip()
        if code != 0 or not name:
            failed.append(_release_report(projects[0], repo, error=f"GitHub did not answer: {_head(err)}"))
        elif name.split("/", 1)[0].lower() == me:
            known = repos.setdefault(name, [])
            known += [p for p in projects if p not in known]
    return repos, failed


def _release_report(project: str, repo: str, names=(), error: str = "") -> dict:
    return {"project": project, "repo": repo, "releases": list(names), "shown": 0, "left_out": 0, "rewritten": [],
            "refused": [], "waiting": False, "cost_usd": 0.0, "error": error}


def check_releases(night, *, now: datetime, only_project: "str | None" = None,
                   since: "datetime | None" = None, spent: float = 0.0) -> list:
    """Hold what your own repositories published since the last check against the
    notes of the projects that list them, and change the notes it made untrue.
    One report per project for each piece of news.

    A repository's bookmark moves only past what was checked in full, so a failed
    night leaves the rest for the next one. All the checks of a day share what one
    project may spend (`spent` is what earlier ones did), so a big release cannot
    cost the night its lessons. With `since` the bookmarks are neither read nor
    moved, and only the night's own limit holds."""
    if night.kept.problem or night.stamps:
        return []
    if not any(night.vault_root.joinpath("projects").glob("*/project.yaml")):
        return []
    try:
        code, login, err = night.runner(["gh", "api", "user", "--jq", ".login"], timeout=30)
    except Exception as e:
        code, login, err = 1, "", type(e).__name__
    me = login.strip().lower() if code == 0 else ""
    if not me:
        return [_release_report("", "", error=f"GitHub did not answer: {_head(err)}")]
    marks = _read_json(releases_path(), {})
    marks = marks if isinstance(marks, dict) else {}
    repos, reports = _own_repositories(night, me, only_project)
    for repo, projects in repos.items():
        mark = marks.get(repo) if since is None and isinstance(marks.get(repo), dict) else {}
        start = since or note_corrections.when(mark.get("at")) or now - timedelta(days=FIRST_RELEASE_DAYS)
        done = mark.get("parts") if isinstance(mark.get("parts"), int) else 0
        try:
            found = note_corrections.published(repo, start, night.runner, me=me)
        except Exception as e:
            reports.append(_release_report(projects[0], repo, error=f"{type(e).__name__}: {e}"[:300]))
            continue
        for news in note_corrections.pieces(repo, found, start, done):
            shown: set = set()  # a note two projects may both see is asked about once
            stopped = False
            for project in projects:
                rep = _release_report(project, repo, news.names)
                reports.append(rep)
                try:
                    _check_news(night, project, news.text, rep, shown, 0.0 if since else spent)
                except Exception as e:  # a fault here must not cost the night its lessons
                    rep["error"] = f"{type(e).__name__}: {e}"[:300]
                spent += rep["cost_usd"]
                stopped = stopped or rep["waiting"] or bool(rep["error"])
            if stopped:
                break
            if not night.dry_run and since is None:
                marks[repo] = {"at": news.upto.isoformat(), "parts": news.parts}
                _write_json(releases_path(), marks)
    return reports


def _check_news(night, project: str, news: str, rep: dict, shown: set, spent: float) -> None:
    """One piece of a repository's news against the notes that may be about it.
    `waiting` is set when the money ran out first."""
    notes = [n for n in note_corrections.live_notes(
        night.memory_root, may_change=lambda label: _may_change(night.kept, project, label),
        hides=night.kept.hidden_from(project).hides) if n.rel not in shown]
    by_rel = {n.rel: n for n in notes}
    found: dict = {}
    try:
        for part in note_corrections.paragraphs(news):
            for n in search_neighbours(part[:300], question=part, vault_root=night.vault_root,
                                       memory_root=night.memory_root, runner=night.runner, project=project,
                                       kept=night.kept):
                if n.rel in by_rel:
                    found.setdefault(n.rel, by_rel[n.rel])
    except SearchFailed as e:
        rep["error"] = f"{SEARCH_FAILED}: {e}"
        return
    named = note_corrections.naming(notes, note_corrections.names_in(news))
    batches, rep["left_out"] = note_corrections.batches(named, list(found.values()))
    for batch in batches:
        used = spent + rep["cost_usd"]
        if min(night.left(used), night.settings.project_cap_usd - used) < MIN_CALL_USD:
            rep["waiting"] = True
            return
        out = note_corrections.correct(
            night.memory_root, news, batch, parse=parse_json_reply, day=night.day,
            ask=lambda prompt: night.claude(prompt, used), dry_run=night.dry_run,
            plain_english=plain_english.section(REWRITE_WORDS))
        night.spent += out["cost_usd"]
        rep["cost_usd"] += out["cost_usd"]
        rep["rewritten"] += out["rewritten"]
        rep["refused"] += out["refused"]
        if out["stopped"]:
            rep["waiting"] = True
            return
        if out["error"]:
            rep["error"] = out["error"][:300]
            return
        rep["shown"] += len(batch)
        shown.update(n.rel for n in batch)


def _book_releases(spend: dict, reports: list) -> float:
    """Add what the checks cost to the day's spend; returns it."""
    cost = round(sum(r["cost_usd"] for r in reports), 4)
    if cost:
        spend["projects"][RELEASES] = round(float(spend["projects"].get(RELEASES, 0.0)) + cost, 4)
    return cost


def _day_spend(day: str) -> dict:
    spend = _read_json(spend_path(), {})
    return spend if isinstance(spend, dict) and spend.get("day") == day else {"day": day, "projects": {}}


def _note_unplain(rep: dict, night, card: str, action: str, title: str, text: str) -> None:
    """Count a write the plain-English check flags: its title or first
    sentence holds a file name, a path, a name from the code, a reference
    code, an id or an unexplained abbreviation. Your own everyday words, from
    the vault's list, are read once a night. The check only reports; the
    write has already landed."""
    if night.plain_words is None:
        night.plain_words = plain_check.vault_words(night.memory_root)
    found = plain_check.check_text(title, text, words=night.plain_words)
    if found:
        rep["unplain"].append({"card": card, "action": action, "kinds": plain_check.kinds(found),
                               "words": [f.word for f in found][:6]})


# ── the session traces' summaries (task 203) ────────────────────────────────

def _with_trace_titles(night, slices: list) -> list:
    """The slices, each Claude Code one carrying its trace's current title,
    so the draft can keep a title that already names the session."""
    import episodic_trace
    out = []
    for s in slices:
        title = ""
        if s.get("host") == CLAUDE and s.get("session"):
            path = episodic_trace.find_session_trace(night.memory_root, s["session"])
            if path is not None:
                head = path.read_text(encoding="utf-8").split("\n---", 1)[0]
                m = re.search(r"^title: (.+)$", head, re.M)
                if m:
                    try:
                        title = json.loads(m.group(1))
                    except json.JSONDecodeError:
                        title = m.group(1).strip().strip("'\"")
        out.append(dict(s, trace_title=title) if title else s)
    return out


def apply_session_summaries(night, slices: list, sessions) -> list:
    """Write each session's title and outcome from the draft into its trace.
    Only a Claude Code session the night read has a trace to write; a reply
    naming any other id is ignored. Returns the traces written, memory-root
    relative (the would-be writes, on a dry run)."""
    import episodic_trace
    by_head = {}
    for s in slices:
        if s.get("host") == CLAUDE and s.get("session"):
            by_head.setdefault(str(s["session"])[:8], str(s["session"]))
    written = []
    for item in sessions if isinstance(sessions, list) else []:
        if not isinstance(item, dict):
            continue
        sid = by_head.get(str(item.get("session") or "").strip()[:8])
        title = str(item.get("title") or "").strip()
        outcome = str(item.get("outcome") or "").strip()
        if sid is None or not (title or outcome):
            continue
        if night.dry_run:
            path = episodic_trace.find_session_trace(night.memory_root, sid)
            if path is not None:
                written.append(path.relative_to(night.memory_root).as_posix())
            continue
        rel = episodic_trace.apply_summary(night.memory_root, sid, title=title, outcome=outcome, day=night.day)
        if rel:
            written.append(rel)
    return written


def _resolve_target(ref: str, cand, neighbours: list, written: list) -> "str | None":
    """An action's target, only if it may be written: an augmentable
    neighbour, or a lesson written tonight."""
    m = re.fullmatch(r"T(\d+)", ref.strip())
    if m:
        i = int(m.group(1)) - 1
        return written[i].rel if 0 <= i < len(written) and written[i].rel != "(dry run)" else None
    m = re.fullmatch(r"N(\d+)\.(\d+)", ref.strip()) or re.fullmatch(r"N(\d+)", ref.strip())
    if not m:
        return None
    if m.lastindex == 2:
        ci, ni = int(m.group(1)) - 1, int(m.group(2)) - 1
    else:
        try:
            ci = int(cand) - 1
        except (TypeError, ValueError):
            return None
        ni = int(m.group(1)) - 1
    if not (0 <= ci < len(neighbours)) or not (0 <= ni < len(neighbours[ci])):
        return None
    n = neighbours[ci][ni]
    return n.rel if n.augmentable else None


def _automemory_by_project(entries: list, vault_root, kept=None, memory_root=None) -> dict:
    """The saved notes by project: the one a recall rule names when the folder
    the note is in, or the session that saved it, is in one."""
    import session_binding
    by: dict = {}
    transcripts: dict = {}
    for key, mark in ((load_bookmarks() or {}) if kept is not None and kept.names else {}).items():
        if key.startswith(f"{CLAUDE}:") and isinstance(mark, dict) and mark.get("path"):
            transcripts.setdefault(key.rsplit("/", 1)[-1], []).append(Path(str(mark["path"])))
    for e in entries:
        folder = str(e.get("folder") or "")
        project = _placed(session_binding.project_for_transcript_folder(folder, vault_root), vault_root, kept,
                          folder=folder)
        for path in transcripts.get(str(e.get("session") or ""), []) if not (kept and kept.ruled(project)) else []:
            of_session = _session_project(path, memory_root=memory_root, vault_root=vault_root, kept=kept)
            if kept.ruled(of_session):
                project = of_session
                break
        by.setdefault(_bucket(project), []).append(e)
    return by


def _read(path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _note_text(path: str) -> str:
    text = _read(path)
    if not text:
        return ""
    return f"({Path(path).name})\n" + _cut(text, AUTOMEMORY_NOTE_CHARS)


def compile_night(*, memory_root: Path, runner=subprocess_runner, settings: "Settings | None" = None,
                  only_project: "str | None" = None, dry_run: bool = False,
                  now: "datetime | None" = None, budget: "dreaming_budget.NightBudget | None" = None,
                  ledger: object = None) -> dict:
    """Compile every project with something new. A project whose compile fails
    keeps its pending slices for the next night.

    `budget` and `ledger` (task 227) bound the night by its share of the
    weekly quotas: Claude through the spend ledger, Antigravity by measured
    use. A slice the budget (or the digest ceiling) leaves undone is stamped
    `deferred`; it waits up to DEFERRED_MAX_DAYS instead of PENDING_MAX_DAYS,
    and the night records the backlog either way. Without them the night is
    bounded by `settings`' dollar limits and AGY_FALLBACK_LIMIT, as before.

    While one of the vault's recall rules will not read, no project compiles:
    every slice is stamped and waits, and none is dropped for its age.
    """
    import session_binding
    now = now or datetime.now(timezone.utc)
    settings = settings or Settings.from_config(load_config())
    vault_root = session_binding._vault_root(memory_root) or Path(memory_root)
    day = now.astimezone().date().isoformat()
    night = Night(settings, runner, Path(memory_root), Path(vault_root), day, dry_run,
                  budget=budget, ledger=ledger)
    spend = _day_spend(day)
    night.spent = sum(float(v) for v in spend["projects"].values())
    last = _read_json(state_dir() / "last-run.json", {})
    try:
        since = datetime.fromisoformat(last["at"])
    except (KeyError, TypeError, ValueError):
        since = now - timedelta(days=1)
    since = max(since, now - timedelta(days=3))
    days = {(since + timedelta(days=i)).astimezone().date().isoformat()
            for i in range((now - since).days + 2)}
    pending = {p.stem: _read_jsonl(p) for p in sorted(pending_dir().glob("*.jsonl"))}
    queue = _read_jsonl(automemory_queue())
    auto_by = _automemory_by_project(queue, vault_root, night.kept, memory_root)
    projects = sorted(set(pending) | set(auto_by))
    if only_project:
        projects = [p for p in projects if p == only_project]
    if night.kept.problem and not projects:
        projects = [GENERAL]  # nothing waits, and the morning note still says why
    flash = ""
    # Why tonight's agy digests failed as a whole: no model to choose, agy
    # refusing the chosen one, or every digest erroring. Empty on a good night.
    agy_error = ""
    agy_chosen = False
    agy_failed = 0
    agy_first_failure = ""
    agy_dry: list = []
    agy_digests = 0
    agy_cut = 0  # digests used although they stop short
    reports = []
    done_projects = set()
    stamped = set()
    leftover: dict = {}
    dropped: list = []
    fresh_by: dict = {}
    deferred_agy = 0
    floor_quotas = set()  # quotas whose week reached the floor tonight (task 227, the floor)
    deferred_claude = 0
    deferred_limit = 0
    agy_metered = bool(budget is not None and budget.metered)
    stamp_day = now.isoformat(timespec="seconds")
    if any(s.get("host") == AGY and len(s.get("text") or "") >= AGY_MIN_SLICE_CHARS
           for p in projects for s in pending.get(p, [])):
        # Chosen before the age check: a night with no model to digest with
        # is a fault in the setup, and an Antigravity slice is not dropped
        # for waiting through it.
        agy_chosen = True
        flash, agy_error = choose_agy_model(runner, settings.flash_model)
    # Before anything compiles, so a lesson is decided against notes that are true.
    try:
        releases = check_releases(night, now=now, only_project=only_project,
                                  spent=float(spend["projects"].get(RELEASES, 0.0)))
    except Exception as e:  # the lessons do not depend on it
        releases = [_release_report("", "", error=f"{type(e).__name__}: {e}"[:300])]
    release_cost = _book_releases(spend, releases)
    for project in projects:
        fresh_by[project] = []
        for s in pending.get(project, []):
            # A slice put back by `requeue-dropped` already lost its nights
            # to a fault that was not its own; it waits until it is digested.
            # A slice the budget kept waiting is not stale: it has the longer wait.
            deferred = bool(s.get("deferred"))
            limit = DEFERRED_MAX_DAYS if deferred else PENDING_MAX_DAYS
            if (_age_days(s.get("collected"), now) <= limit or s.get("requeued")
                    or (agy_error and s.get("host") == AGY) or night.kept.problem):
                fresh_by[project].append(s)
            else:
                dropped.append(_dropped(project, s, f"waited over {limit} days"
                                        + (WAITED_ON.get(s["deferred"], WAITED_ON["budget"]) if deferred else "")))
    # Tonight's digests go to operator conversations first (oldest first), and
    # relayed unattended runs take any remaining slots under the ceiling. The
    # ceiling is only a sanity limit when `agy usage` can be measured; the
    # night's share of the week is what stops the digests then.
    # Across projects, oldest-first prevents one busy project from starving the
    # rest of the alphabet.
    placed = {s.get("session"): p for p in projects if p == GENERAL or night.kept.ruled(p)
              for s in fresh_by[p]} if night.kept.names else None
    agy_queue = sorted((s for p in projects for s in fresh_by[p]
                        if s.get("host") == AGY and len(s.get("text") or "") >= AGY_MIN_SLICE_CHARS),
                       key=lambda s: (bool(s.get("relayed")), str(s.get("collected") or "")))
    digest_limit = AGY_SANITY_CEILING if agy_metered else AGY_FALLBACK_LIMIT
    tonight = {id(s) for s in agy_queue[:digest_limit]}
    for project in projects:
        if night.kept.problem:  # before any digest is bought for it
            reports.append(compile_project(night, project, slices=[], automemory=[], history=[], traces=[]))
            for s in fresh_by[project]:
                s.update(_defer(s, "rule", stamp_day))
                stamped.add(project)
            continue
        slices = []
        for s in fresh_by[project]:
            if s.get("host") != AGY:
                slices.append(s)
                continue
            if len(s.get("text") or "") < AGY_MIN_SLICE_CHARS:
                continue
            if id(s) not in tonight or agy_error:
                if id(s) not in tonight:
                    deferred_limit += 1
                    s = _defer(s, "limit", stamp_day)
                leftover.setdefault(project, []).append(s)
                continue
            if not agy_chosen:
                agy_chosen = True
                flash, agy_error = choose_agy_model(runner, settings.flash_model)
                if agy_error:
                    leftover.setdefault(project, []).append(s)
                    continue
            if agy_metered and not budget.agy_room(flash):
                # The night's share of the Antigravity week is spent: the slice
                # waits, and that is not a failure.
                deferred_agy += 1
                if budget.agy_floor_hit(flash):
                    floor_quotas.add(dreaming_budget.quota_for_model(flash))
                leftover.setdefault(project, []).append(_defer(s, "budget", stamp_day))
                continue
            d = digest_agy(s.get("text") or "", model=flash, runner=runner)
            if agy_metered:
                budget.meter.measure(flash, "digest")
            if d.error and agy_model_unknown(d.error):
                # agy does not know the model: no slice is at fault, so none
                # spends an attempt, and the rest of tonight's digests wait.
                agy_error = f"agy does not serve {flash}: {d.error}"
                leftover.setdefault(project, []).append(s)
                continue
            agy_digests += 1
            if d.error:
                agy_failed += 1
                agy_first_failure = agy_first_failure or d.error
                # A digest that failed (agy's print timeout, a quota refusal) is
                # not a verdict on the session: the slice waits for the next
                # night, until it has failed AGY_MAX_ATTEMPTS times.
                attempts = int(s.get("attempts") or 0) + 1
                retry = attempts < AGY_MAX_ATTEMPTS
                agy_dry.append({"session": s["session"], "project": project, "model": flash,
                                "digest": d.text, "error": d.error, "retry": retry, "attempts": attempts})
                if retry:
                    leftover.setdefault(project, []).append(dict(s, attempts=attempts))
                else:
                    dropped.append(_dropped(project, s, f"digest failed {attempts} times: {d.error[-120:]}"))
                continue
            agy_cut += d.cut
            mark = {"cut": True} if d.cut else {}
            if d.text.strip() == "NOTHING DURABLE":
                agy_dry.append({"session": s["session"], "project": project, "model": flash,
                                "digest": d.text})
                continue
            if settings.agy_enabled:
                # Recorded too, so the report counts every digest the night made.
                agy_dry.append({"session": s["session"], "project": project, "model": flash,
                                "digest": d.text, "compiled": True, **mark})
                slices.append(dict(s, digest=d.text))
            else:
                agy_dry.append({"session": s["session"], "project": project, "model": flash,
                                "digest": d.text, "slice": s.get("text", "")[:4000], **mark})
        automemory = [t for t in (_note_text(e["path"]) for e in auto_by.get(project, [])) if t]
        if not slices and not automemory:
            done_projects.add(project)
            continue
        history = commits_and_prs(vault_root, project, since, runner) if project != GENERAL else []
        traces = traces_for(memory_root, project, days, placed=placed)
        rep = compile_project(night, project, slices=slices, automemory=automemory, history=history,
                              traces=traces, project_spent=float(spend["projects"].get(project, 0.0)))
        spend["projects"][project] = round(float(spend["projects"].get(project, 0.0)) + rep["cost_usd"], 4)
        reports.append(rep)
        if not rep["error"] or rep["error"].startswith("filing"):
            done_projects.add(project)
        elif rep["error"].startswith(night.stop_reason()):
            # Not a failure: the budget ran out before this project's turn.
            # Its slices stay as they are, stamped so they outlast three days.
            rep["deferred"] = len(slices)
            deferred_claude += len(slices)
            for s in fresh_by[project]:
                s.update(_defer(s, "budget", stamp_day))
            stamped.add(project)
        elif rep["error"].startswith(SEARCH_FAILED):
            # A fault of the search, not of these sessions: they get the longer wait.
            for s in fresh_by[project]:
                s.update(_defer(s, "search", stamp_day))
            stamped.add(project)
    if not agy_error and agy_digests and agy_failed == agy_digests:
        agy_error = (f"all {agy_digests} Antigravity digests failed; the first said: "
                     f"{agy_first_failure}")
    waiting = {p: len(leftover.get(p, []) if p in done_projects else pending.get(p, [])) for p in projects}
    waiting = {p: n for p, n in waiting.items() if n}
    still = [s for p in projects for s in (leftover.get(p, []) if p in done_projects else fresh_by[p])]
    backlog = {"day": day, "at": stamp_day, "waiting": len(still),
               "oldest_days": round(max((_age_days(s.get("collected"), now) for s in still), default=0.0), 2),
               "deferred": deferred_claude + deferred_agy + deferred_limit,
               "deferred_claude": deferred_claude, "deferred_agy": deferred_agy,
               "deferred_limit": deferred_limit, "claude_mode": night.ledger.mode if night.ledger else "fixed",
               "agy_metered": agy_metered, "budget_pct": budget.pct if budget else None}
    if night.ledger and (night.ledger.allowance or {}).get("floor_hit"):
        floor_quotas.add(dreaming_budget.CLAUDE)
    if floor_quotas:
        backlog["floor"] = sorted(floor_quotas)
        backlog["floor_pct"] = budget.floor if budget else dreaming_budget.DEFAULT_FLOOR
    if budget is not None:
        try:
            # Read the week as it stands at the end of the run, not its start: the
            # digests booked during the run are part of the week (a start-time read
            # left out every one booked more than a minute in).
            at = max(now.timestamp(), budget.meter.clock())
            backlog["week"] = dreaming_budget.report(at, night_at=now.timestamp())["week"]
        except Exception as e:  # a report that will not read costs the record its shares
            backlog["week_error"] = f"{type(e).__name__}: {e}"[:200]
    if not dry_run:
        for project in done_projects:
            _write_lines(pending_dir() / f"{project}.jsonl", leftover.get(project, []))
        for project in stamped:
            _write_lines(pending_dir() / f"{project}.jsonl", pending.get(project, []))
        dreaming_budget.record_backlog(backlog)
        keep = [e for proj, es in auto_by.items() if proj not in done_projects for e in es]
        _write_lines(automemory_queue(), keep)
        _write_json(spend_path(), spend)
        _write_json(state_dir() / "last-run.json", {"at": now.isoformat(timespec="seconds")})
        by_hand = _read_jsonl(releases_by_hand_path())
        _append_jsonl(state_dir() / "runs.jsonl", {"at": now.isoformat(timespec="seconds"),
                                                   "projects": reports, "releases": by_hand + releases, "spent": round(night.spent, 4),
                                                   "model": settings.model, "answered": night.answered,
                                                   "night_cap_usd": None if night.quota_mode else settings.night_cap_usd,
                                                   "ledger_cap_usd": night.ledger.cap if night.ledger else None,
                                                   "claude_mode": backlog["claude_mode"], "backlog": backlog,
                                                   "agy_digests": agy_digests, "agy_model": flash,
                                                   "agy_cut": agy_cut,
                                                   "agy_error": agy_error, "pending": waiting,
                                                   "dropped": dropped})
        if by_hand:
            _write_lines(releases_by_hand_path(), [])
    if agy_dry:
        out = state_dir() / "agy-dry" / f"{day}.jsonl"
        for rec in agy_dry:
            _append_jsonl(out, rec)
    return {"pass": "compile", "day": day, "dry_run": dry_run, "projects": reports,
            "releases": releases, "agy_digests": agy_digests, "agy_enabled": settings.agy_enabled,
            "agy_model": flash, "agy_cut": agy_cut, "agy_error": agy_error, "backlog": backlog,
            "pending": waiting, "dropped": dropped, "answered": night.answered,
            "total_cost_usd": round(sum(r["cost_usd"] for r in reports) + release_cost, 4)}


# What kept a deferred slice waiting, as the record of a dropped one says it.
WAITED_ON = {"budget": ", deferred by the budget", "rule": ", held while a privacy rule could not be read",
             "search": ", held while the memory search failed"}


def _defer(s: dict, why: str, at: str) -> dict:
    """The slice stamped as deferred; the first stamp keeps its day."""
    return dict(s, deferred=why, deferred_at=s.get("deferred_at") or at)


def _dropped(project: str, s: dict, why: str) -> dict:
    return {"project": project, "host": s.get("host") or "", "session": s.get("session") or "",
            "collected": s.get("collected") or "", "why": why}


def _write_lines(path: Path, recs: list) -> None:
    if not recs:
        if path.exists():
            path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in recs), encoding="utf-8")


def _age_days(iso, now: datetime) -> float:
    try:
        then = datetime.fromisoformat(str(iso))
    except ValueError:
        return 0.0
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return (now - then).total_seconds() / 86400


# ── the one-time auto-memory backfill ────────────────────────────────────────

def backfill_automemory(*, memory_root: Path, runner=subprocess_runner, claude_root: "Path | None" = None,
                        settings: "Settings | None" = None, only_project: "str | None" = None,
                        dry_run: bool = False, now: "datetime | None" = None) -> dict:
    """Fold the auto-memory notes that predate the hook into a short set per
    project, deduped against the vault like any night's lessons. Outside the
    daily cap: it has its own, the night cap, per run. A marker records each
    project folded, so a run the cap stops is finished by the next one and a
    folded project is never folded twice."""
    import session_binding
    now = now or datetime.now(timezone.utc)
    marker = state_dir() / "automemory-backfill.json"
    state = _read_json(marker, {})
    done = dict(state.get("done") or {}) if isinstance(state, dict) else {}
    settings = settings or Settings.from_config(load_config())
    vault_root = session_binding._vault_root(memory_root) or Path(memory_root)
    root = claude_root or claude_projects_root()
    saved = [{"path": str(p), "folder": p.parent.parent.name} for p in sorted(root.glob("*/memory/*.md"))
             if p.name != "MEMORY.md"]
    by = {project: [e["path"] for e in entries] for project, entries in _automemory_by_project(
        saved, vault_root, recall_exclusion.kept_apart(memory_root), memory_root).items()}
    if only_project:
        by = {k: v for k, v in by.items() if k == only_project}
    by = {k: v for k, v in by.items() if k not in done}
    if not by and not dry_run:
        return {"pass": "backfill", "skipped": "already run", "total_cost_usd": 0.0}
    night = Night(Settings(settings.model, settings.flash_model, settings.max_lessons,
                           settings.night_cap_usd, settings.night_cap_usd, False),
                  runner, Path(memory_root), Path(vault_root), now.astimezone().date().isoformat(), dry_run)
    reports = []
    for project, paths in sorted(by.items()):
        notes = [t for t in (_note_text(p) for p in paths) if t]
        rep = compile_project(night, project, slices=[], automemory=notes, history=[], traces=[])
        rep["notes"] = len(notes)
        reports.append(rep)
        if not rep["error"] or rep["error"].startswith("filing"):
            done[project] = now.isoformat(timespec="seconds")
    if not dry_run:
        runs = state.get("runs") if isinstance(state, dict) and isinstance(state.get("runs"), list) else []
        _write_json(marker, {"done": done,
                             "runs": runs + [{"at": now.isoformat(timespec="seconds"), "projects": reports}]})
    return {"pass": "backfill", "dry_run": dry_run, "projects": reports,
            "total_cost_usd": round(sum(r["cost_usd"] for r in reports), 4)}


# ── CLI ──────────────────────────────────────────────────────────────────────

def _memory_root(arg: "str | None") -> "Path | None":
    raw = arg or os.environ.get("MEMORY_ROOT") or os.environ.get("MEMORY_VAULT_PATH", "")
    return Path(raw).expanduser() if raw else None


def sort_recall_misses(memory_root: Path) -> dict:
    """Tonight's matches sorted into missed and given-but-unused (task 215),
    from the record just written: no model, no spend. Its failure is reported
    here and never fails the compile."""
    try:
        import recall_misses
        return recall_misses.sort_latest(memory_root=memory_root)
    except Exception as e:  # a reader's fault must not cost the night its lessons
        return {"error": f"{type(e).__name__}: {e}"[:300]}


def open_budget(runner=subprocess_runner) -> tuple:
    """`(budget, ledger)` for a real night: the share of each weekly quota and the
    spend ledger that enforces the Claude part. `(None, None)` where either
    cannot be built, which leaves the night on its dollar limits."""
    try:
        health = Path(__file__).resolve().parents[4] / "scripts" / "health"
        if health.is_dir() and str(health) not in sys.path:
            sys.path.insert(0, str(health))
        import spend_ledger
        return dreaming_budget.NightBudget.open(runner=runner), spend_ledger.Ledger()
    except Exception as e:  # the budget is a guard rail; its fault must not cost the night
        print(f"[lesson-compile] no quota budget tonight, dollar limits apply: {type(e).__name__}: {e}",
              file=sys.stderr)
        return None, None


def main(argv: "list | None" = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=("night", "collect", "compile", "note-automemory",
                                        "backfill-automemory", "requeue-dropped", "check-releases"))
    ap.add_argument("--since", help="a date (YYYY-MM-DD). requeue-dropped: slices dropped on or after it; "
                                    "check-releases: releases published since it, with the bookmarks left alone")
    ap.add_argument("--vault-path", help="memory root (else $MEMORY_ROOT)")
    ap.add_argument("--transcript", help="collect: stage this one transcript now")
    ap.add_argument("--project", help="compile only this project")
    ap.add_argument("--dry-run", action="store_true", help="read and decide, write nothing")
    args = ap.parse_args(argv)

    if args.command == "note-automemory":
        try:
            payload = json.loads(sys.stdin.read() or "{}")
        except ValueError:
            return 0
        try:
            note_automemory(payload)
        except OSError:
            pass
        return 0

    memory_root = _memory_root(args.vault_path)
    if memory_root is None or not memory_root.is_dir():
        print("[lesson-compile] no vault resolved: pass --vault-path or set MEMORY_ROOT", file=sys.stderr)
        print(json.dumps({"error": "no vault", "total_cost_usd": 0.0}))
        return 1
    out: dict = {}
    if args.command in ("collect", "night"):
        out["collect"] = collect(memory_root=memory_root, dry_run=args.dry_run,
                                 only=Path(args.transcript) if args.transcript else None)
        if out["collect"].get("error"):
            print(f"[lesson-compile] no session was read: {out['collect']['error']}", file=sys.stderr)
    if args.command in ("compile", "night"):
        budget, ledger = open_budget()
        out.update(compile_night(memory_root=memory_root, only_project=args.project, dry_run=args.dry_run,
                                 budget=budget, ledger=ledger))
        if not args.dry_run:
            out["recall_misses"] = sort_recall_misses(memory_root)
    if args.command == "check-releases":
        import session_binding
        now = datetime.now(timezone.utc)
        since = note_corrections.when(args.since) if args.since else None
        if args.since and since is None:
            print("[lesson-compile] --since must be a date, YYYY-MM-DD", file=sys.stderr)
            return 2
        budget, ledger = open_budget()
        night = Night(Settings.from_config(load_config()), subprocess_runner, memory_root,
                      session_binding._vault_root(memory_root) or memory_root,
                      now.astimezone().date().isoformat(), args.dry_run, budget=budget, ledger=ledger)
        spend = _day_spend(night.day)
        night.spent = sum(float(v) for v in spend["projects"].values())
        out["releases"] = check_releases(night, now=now, only_project=args.project, since=since,
                                         spent=float(spend["projects"].get(RELEASES, 0.0)))
        out["total_cost_usd"] = _book_releases(spend, out["releases"])
        if not args.dry_run:
            _write_json(spend_path(), spend)
            for rep in out["releases"]:
                _append_jsonl(releases_by_hand_path(), {**rep, "by_hand": now.isoformat(timespec="seconds")})
    if args.command == "requeue-dropped":
        if not args.since:
            print("[lesson-compile] requeue-dropped needs --since YYYY-MM-DD", file=sys.stderr)
            return 2
        try:
            out.update(requeue_dropped(memory_root=memory_root, since=args.since, dry_run=args.dry_run))
        except ValueError as e:
            print(f"[lesson-compile] {e}", file=sys.stderr)
            return 2
        if out.get("error"):
            print(f"[lesson-compile] {out['error']}", file=sys.stderr)
            return 1
    if args.command == "backfill-automemory":
        out.update(backfill_automemory(memory_root=memory_root, only_project=args.project,
                                       dry_run=args.dry_run))
    out.setdefault("total_cost_usd", 0.0)
    print(json.dumps(out, sort_keys=True))
    if out.get("agy_error") and not args.dry_run:
        # Said, and not a non-zero exit: the runner's watchdog parks a job
        # after eight failures in a row, and that would stop the Claude half
        # with it. The streak is in the run records (agy_failed_nights), which
        # the doctor's `antigravity-digests` row and the morning headline read.
        print(f"[lesson-compile] Antigravity digests failed: {out['agy_error']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
