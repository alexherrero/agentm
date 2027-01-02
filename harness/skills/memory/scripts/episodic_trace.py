#!/usr/bin/env python3
"""episodic_trace.py — the agent's memory of its own sessions.

One note per session under `memory/episodic/`, `kind: session-trace`: the
session's handoff record, built from the transcript and the recall history
with no model call, capped, and written at session end by the reflection hook.

Six sections, all of them the session's own words: `## Asked` (the first
request), `## Outcome` (the closing recap the session already wrote — free,
and better than anything a cold model could reconstruct afterwards), `##
Captured` and `## Recalled` as wikilinks, `## Candidates` — every line the
miner once filed as a note, kept as a line with the rule that fired, the
excerpt, and the count — and `## Ideas`, each idea-shaped remark word for word
with the conversation around it and a pointer back, for the night's idea judge
(task 192). The calendar's day index links the day's traces by
`day:`; the dreaming binary's promotion job reads their links as its
recurrence signal. A session that left nothing to record — nothing touched
and nothing said in passing — leaves no trace: "what happened" without "to
what" is a diary entry, and the diary is the calendar's.

    python3 episodic_trace.py <transcript.jsonl> --session <id> [--vault-path <memory root>] [--day YYYY-MM-DD]

Prints the vault-relative path it wrote, or `nothing touched`. Exit 0 either
way; a hook must never block session end on a trace.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

EPISODIC_DIR = "memory/episodic"
KIND = "session-trace"
# A trace links what the session touched, not everything it saw. Past this
# many links a trace is a search result, not a memory.
MAX_TOUCHED = 40
# The candidates a session said in passing. The miner files a note for none of
# them below HIGH, so this list is where the material lives — capped for the
# same reason the links are: past this it is a transcript, not a record.
MAX_CANDIDATES = 40
# The idea remarks a session made, for the night's judge (task 192). Each
# carries up to about 1,200 characters of conversation, so the cap is lower.
MAX_IDEAS = 20
TITLE_CHARS = 120
# A title made from a typed line is cut shorter, at a sentence or a word
# (task 203): the 2026-11-13 audit found 108 traces titled with a pasted
# brief cut mid-path at 120 characters.
TYPED_TITLE_CHARS = 80
# What was asked, at more than title length. The title is the handle; `##
# Asked` is the request, and cutting it to a filename's worth would throw away
# the half that makes the trace readable a month later.
ASKED_CHARS = 600
# The closing recap. It is the best summary the session produced and it costs
# nothing — it was already written — but a long final answer is an essay, and
# a handoff record wants its head.
OUTCOME_CHARS = 1200
_TOOL_SUFFIXES = ("memory_capture", "memory_search")
_KEBAB = re.compile(r"[^a-z0-9]+")


def slugify(text: str, *, fallback: str = "session") -> str:
    s = _KEBAB.sub("-", (text or "").lower()).strip("-")
    s = re.sub(r"-{2,}", "-", s)[:48].strip("-")
    return s or fallback


def _head(session_id: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (session_id or "").lower())[:8] or "session"


def fallback_title(session_id: str) -> str:
    """The title of a session whose first request could not be read."""
    return f"session {(session_id or '')[:8]}"


def trace_rel(when: date, session_id: str, title: str) -> str:
    """`memory/episodic/YYYY-MM-DD-<slug>-<session8>.md` — the session id's
    head keeps two sessions on one day from writing the same file. A title that
    already ends in the head (the fallback, `session <id8>`) does not repeat it."""
    head = _head(session_id)
    slug = slugify(title)
    if slug != head and slug.endswith("-" + head):
        slug = slug[: -len(head) - 1]
    return f"{EPISODIC_DIR}/{when:%Y-%m-%d}-{slug}-{head}.md"


def _yaml_scalar(value: str) -> str:
    value = (value or "").replace("\n", " ").strip()
    return json.dumps(value, ensure_ascii=False)


@dataclass
class Trace:
    when: date
    session_id: str
    title: str
    touched: list = field(default_factory=list)  # vault-relative paths or slugs, in first-touch order
    captured: list = field(default_factory=list)
    recalled: list = field(default_factory=list)
    # What the session asked for and what it concluded. Both are the session's
    # own words, lifted from the transcript with no model call: the first
    # request, and the closing recap every session already ends with.
    asked: str = ""
    outcome: str = ""
    # The lines the miner used to file as notes. Each is `{"rule", "excerpt",
    # "count"}`: which rule fired, what it fired on, how often. MEDIUM and LOW
    # live here and nowhere else — a fragment does not become a memory by
    # being rewritten, but the record of what was said in passing is free, and
    # the next session's model can promote from it with context a nightly pass
    # over a lone note never has.
    candidates: list = field(default_factory=list)
    # The idea remarks, for the night's judge (task 192): each a dict with the
    # remark as it was said, the rule that fired, the conversation around it,
    # and the pointer back (`transcript`, `message`). `first_request` marks a
    # remark the session's first request carried. Nothing is filed at session
    # end; the judge reads these from the vault, never from the transcript.
    ideas: list = field(default_factory=list)
    project: str = ""
    task: str = ""
    surface: str = ""
    # Whether the operator took a turn (`has_operator_turn`). A session nobody
    # was at writes no trace, whatever it touched, and nor does a trial
    # (`is_trial`), and nor does one that only said it was ready (`only_ready`).
    attended: bool = True
    # A sub-agent's transcript (under `<session>/subagents/`), never written.
    helper: bool = False
    # Whether the title is the app's own name for the session. The app names
    # a session a moment after its first turn, so a later write may carry it
    # where the first carried a typed line; that title replaces the typed one.
    title_from_host: bool = False

    @property
    def rel(self) -> str:
        return trace_rel(self.when, self.session_id, self.title)

    @property
    def slug(self) -> str:
        return Path(self.rel).stem

    def render(self) -> str:
        # `touched:`, not `entities:`. The old name promised named things and
        # held note basenames, which is what the field always was.
        touched = sorted({_stem(t) for t in self.touched})
        # A record keeps the card's order for the fields it shares with a card
        # and adds its own after the read block (agentm-vault § The card): the
        # shared read fields, then the trace's own, then the machine block.
        lines = [
            "---",
            f"title: {_yaml_scalar(self.title)}",
            f"kind: {KIND}",
            "status: active",
            "lifecycle: active",
            "source: conversation",
            f"created: {self.when:%Y-%m-%d}",
            # Required by the vault lint; a later write that changes the
            # trace moves it forward, never back (`with_updated`).
            f"updated: {self.when:%Y-%m-%d}",
        ]
        if self.project:
            lines.append(f"project: {_yaml_scalar(self.project)}")
        if self.task:
            lines.append(f"task: {_yaml_scalar(self.task)}")
        lines += [
            f"day: {self.when:%Y-%m-%d}",
            f"session: {_yaml_scalar(self.session_id)}",
        ]
        if touched:
            lines.append("touched: [" + ", ".join(_yaml_scalar(t) for t in touched) + "]")
        lines.append(f"slug: {self.slug}")
        if self.surface:
            lines.append(f"surface: {_yaml_scalar(self.surface)}")
        lines += ["---", ""]
        # The six sections of a handoff record: what was asked, what came of
        # it, what was written, what was read, what was said in passing, and
        # the idea remarks the night will judge.
        # A section with nothing in it is omitted — a trace is a record, not a
        # form to be filled in.
        asked = _fences_closed((self.asked or self.title).strip())
        if asked:
            lines += ["## Asked", "", asked, ""]
        if self.outcome.strip():
            lines += ["## Outcome", "", _fences_closed(self.outcome.strip()), ""]
        if self.captured:
            lines += ["## Captured", ""] + [f"- [[{_link(t)}]]" for t in self.captured] + [""]
        if self.recalled:
            lines += ["## Recalled", ""] + [f"- [[{_link(t)}]]" for t in self.recalled] + [""]
        if self.candidates:
            lines += ["## Candidates", ""] + [_candidate_line(c) for c in self.candidates] + [""]
        if self.ideas:
            lines += ["## Ideas", ""] + render_ideas(self.ideas) + [""]
        return "\n".join(lines)


def _is_fence(line: str) -> bool:
    return line.strip().startswith("```")


def _fences_closed(text: str) -> str:
    """`text` with a code block it leaves open closed. A recap cut part-way
    through a block, or a request that opens on one, would otherwise fence
    every section after it, and turn `## Ideas`' own fence inside out."""
    if sum(1 for line in text.split("\n") if _is_fence(line)) % 2:
        return text.rstrip("\n") + "\n```"
    return text


# An excerpt is one line of someone's prose dropped into a bullet. Flattened
# and capped so it cannot break the list, and left otherwise exactly as it was
# said — the point of keeping it is that it is what was said.
EXCERPT_CHARS = 240


def _candidate_line(candidate) -> str:
    """One `## Candidates` bullet: the rule that fired, how often, and what it
    fired on. Tolerant of a dict or of anything carrying the three
    attributes, so the miner can hand over its own candidate objects."""
    def read(name, default=""):
        if isinstance(candidate, dict):
            return candidate.get(name, default)
        return getattr(candidate, name, default)

    rule = str(read("rule") or "unnamed rule").strip()
    excerpt = " ".join(str(read("excerpt") or "").split())[:EXCERPT_CHARS]
    try:
        count = int(read("count", 1) or 1)
    except (TypeError, ValueError):
        count = 1
    line = f"- {rule}"
    if count > 1:
        line += f" (×{count})"
    if excerpt:
        line += f" — “{excerpt}”"
    return line


# ── ## Ideas ─────────────────────────────────────────────────────────────────
#
# One JSON object per remark, inside a fenced block. Fenced, because the context
# is somebody's conversation: an issue number or a link in it is a sample, not a
# mention, and the link and entity extractors skip fenced text. One object a
# line, because a line that opens with `{` can never close the fence, whatever
# the words inside it hold. The dreaming binary's idea judge reads the same
# shape (`daemon/internal/ideajudge`).
IDEAS_FENCE = "```jsonl"
_IDEA_KEYS = ("remark", "rule", "first_request", "transcript", "message", "context", "filed_key", "key")


def idea_entry(candidate, transcript: str = "") -> dict:
    """A miner's idea candidate as the trace keeps it."""
    def read(name, default=""):
        if isinstance(candidate, dict):
            return candidate.get(name, default)
        return getattr(candidate, name, default)

    remark = " ".join(str(read("remark") or read("title") or "").split())
    # The key the retired session-end lane would have recorded in the filed
    # ledger for this remark (`reflect.filed_key`): a remark whose card the
    # night or the operator removed is dropped by the judge without a call.
    filed_key = str(read("filed_key") or "")
    if not filed_key and read("slug"):
        import reflect
        filed_key = reflect.filed_key(str(read("slug")), str(read("body") or read("title") or ""))
    return {"remark": remark, "rule": str(read("rationale") or read("rule") or ""),
            "first_request": bool(read("from_first_request", False) or read("first_request", False)),
            "transcript": transcript, "message": str(read("message_id") or read("message") or ""),
            "context": str(read("context") or ""), "filed_key": filed_key}


def _idea_key(entry: dict) -> str:
    """An entry's identity in its trace: `key`, set from its message and its
    words as they were mined. Stored, so an entry whose words the operator
    corrected is still the one a later write of the session would add again."""
    if entry.get("key"):
        return str(entry["key"])
    import reflect
    words = reflect.fold(" ".join(str(entry.get("remark") or "").split()))
    return hashlib.sha256(f"{entry.get('message') or ''}|{words}".encode("utf-8")).hexdigest()[:16]


def render_ideas(ideas: list, notes: "list | None" = None) -> list:
    out = [IDEAS_FENCE]
    for e in ideas:
        out.append(json.dumps({**{k: e.get(k, "") for k in _IDEA_KEYS}, "key": _idea_key(e)}, ensure_ascii=False))
    return out + ["```"] + list(notes or [])


def _idea_notes(section: str) -> list:
    """What else `## Ideas` holds — a line the operator wrote, outside the
    entries — kept, after the fence, when the trace is written again."""
    return [line for line in (section or "").splitlines()
            if line.strip() and not line.strip().startswith("{") and not _is_fence(line)]


def parse_ideas(section: str) -> list:
    """The entries of a `## Ideas` section; a line that is not one is skipped."""
    out = []
    for line in (section or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict) and str(entry.get("remark") or "").strip():
            out.append(entry)
    return out


def _transcript_pointer(path) -> str:
    """The transcript, home-relative when it is under the home directory."""
    p = Path(path).expanduser()
    try:
        return "~/" + p.resolve().relative_to(Path.home().resolve()).as_posix()
    except (ValueError, OSError):
        return p.as_posix()


def _stem(ref: str) -> str:
    return Path(ref).stem if "/" in ref or ref.endswith(".md") else ref


def _link(ref: str) -> str:
    ref = ref.strip()
    return ref[:-3] if ref.endswith(".md") else ref


# ── reading a session ─────────────────────────────────────────────────────────

def _blocks(msg: dict) -> list:
    content = (msg.get("message") or {}).get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [c for c in (content or []) if isinstance(c, dict)]


def _result_text(block: dict) -> str:
    content = block.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return ""


def _paths_from_result(tool: str, text: str) -> list:
    """The vault-relative paths a memory tool's result names."""
    text = (text or "").strip()
    start = text.find("{")
    if start < 0:
        return []
    try:
        data = json.loads(text[start:])
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []
    if tool.endswith("memory_capture"):
        p = data.get("path")
        return [p] if isinstance(p, str) and p.endswith(".md") else []
    out = []
    for r in data.get("results") or []:
        p = r.get("path") if isinstance(r, dict) else None
        if isinstance(p, str) and p.endswith(".md"):
            out.append(p)
    return out


# Who was at a session is reflect's reading (task 192 moved it there, so the
# miner and the trace writer share one): `reflect.is_operator_turn` and
# `reflect.has_operator_turn`, the host's bracketed lines in `reflect.HOST_LINE`.

def _is_operator_turn(msg: dict) -> bool:
    import reflect  # the sidecar's own reading of who said what
    return reflect.is_operator_turn(msg)


def has_operator_turn(messages: list) -> bool:
    """Whether anyone was at the session. One with nobody at it writes no
    trace; the job's own run records say what it did."""
    import reflect
    return reflect.has_operator_turn(messages)


# A name another session gives one it starts to try something out:
# `trial-123-gap-0`, `watch-trial-wake-1`, `Trial: a copy to change`. A name that
# only mentions a trial ("Snooze trial: overnight checks") is not one.
# `_THROWAWAY_NAME` is the other word for it: `Throwaway night C`. Further into a
# name it is what the work is about (`remove-throwaway-branches`), unless the name
# ends there (`watch-throwaway-2`).
_TRIAL_NAME = re.compile(r"^(?:[A-Za-z0-9]+-)*[Tt][Rr][Ii][Aa][Ll]\b", re.ASCII)
_THROWAWAY = "[Tt][Hh][Rr][Oo][Ww][Aa][Ww][Aa][Yy]"
_THROWAWAY_NAME = re.compile(rf"^(?:{_THROWAWAY}\b|(?:[A-Za-z0-9]+-)+{_THROWAWAY}(?:-[0-9]+)?\Z)", re.ASCII)
# The longest request that only asks for the word, counted in words.
READY_ASK = 12


def is_trial(host_title: str, messages: list) -> bool:
    """Whether the session was started from the command line under a trial's
    name. Its messages read as typed, but a script sent them. One the operator
    opens in the app is kept, whatever it is called, unless it is called a
    throwaway and they typed no words in it, not even after a command: another
    session started that one, and its messages are relays."""
    import reflect
    throwaway = bool(_THROWAWAY_NAME.match(host_title))
    if not throwaway and not _TRIAL_NAME.match(host_title):
        return False
    first = next((m for m in messages if m.get("type") == "user"), {})
    return first.get("entrypoint") == "cli" or (
        throwaway and not any(reflect.typed_words(m) or (reflect.is_operator_turn(m) and any(
            a.strip() for a in reflect._COMMAND_ARGS.findall(reflect._extract_text(m)))) for m in messages))


def only_ready(messages: list) -> bool:
    """Whether the session was started ahead of its work: told to read a brief,
    or nothing, and to answer "ready", with nothing after. The turn that gives
    it work writes the trace, and so does one that says anything besides."""
    import reflect
    said = False
    for m in messages:
        if reflect.is_operator_turn(m):
            words = reflect.typed_words(m)
            if len(words.split()) > READY_ASK or not re.search(r"\bready\b", words, re.I | re.ASCII):
                return False
        if m.get("type") != "assistant":
            continue
        content = (m.get("message") or {}).get("content")
        blocks = ([{"type": "text", "text": content}] if isinstance(content, str)
                  else [b for b in content if isinstance(b, dict)] if isinstance(content, list) else [])
        if any(b.get("type") == "tool_use" and b.get("name") != "Read" for b in blocks):
            return False
        prose = "\n".join(str(b.get("text") or "") for b in blocks if b.get("type") == "text").strip()
        if prose:
            if prose.strip(".!*`\"'").lower() != "ready":
                return False
            said = True
    return said


def _first_request(messages: list) -> str:
    """The session's opening ask, uncut. The title takes its head; `## Asked`
    takes more of it. Only a turn the operator typed counts (`reflect.
    is_operator_turn`): another session's message, a chip's background prompt
    and a command's expansion are relays, and 26 traces took one as their title
    (#904). A line the host wrote is skipped, and so is a pasted code block: its
    fence line is no request, and its first line is a paste, not the ask (the
    first prose line outside it is, when there is one)."""
    import reflect
    for m in messages:
        if m.get("type") != "user" or not reflect.is_operator_turn(m):
            continue
        prose, pasted, inside = "", "", False
        for raw in reflect._operator_text(m).splitlines():
            line = raw.strip()
            if _is_fence(line):
                inside = not inside
                continue
            if not line or reflect.HOST_LINE.match(line):
                continue
            if inside:
                pasted = pasted or line
            else:
                prose = line
                break
        line = prose or pasted
        if line and not line.startswith("<") and "tool_result" not in line:
            return line
    return ""


_PATHISH = re.compile(r'^(?:@"?|[~/]|[A-Za-z]:\\|`?/)')
_SENTENCE_END = re.compile(r"[.?!](?=\s|$)")


def typed_title(line: str, limit: int = TYPED_TITLE_CHARS) -> str:
    """A title from the line the operator typed (task 203): "" for a line that
    is an attachment or a path rather than words, else the first sentence when
    it fits in `limit`, else the words that fit, never cut mid-word."""
    line = (line or "").strip()
    if not line or _PATHISH.match(line):
        return ""
    if len(line) <= limit:
        return line
    m = _SENTENCE_END.search(line)
    if m and m.end() <= limit:
        return line[:m.end()].strip()
    cut = line[:limit + 1]
    space = cut.rfind(" ")
    head = cut[:space] if space > limit // 2 else line[:limit]
    return head.rstrip(" ,;:-–—(`\"'") + "…"


def _opened_by_relay(messages: list) -> bool:
    """Whether the session's first readable turn came from somewhere other than
    the operator: a chip's background prompt, another session's message, a
    command's expansion or a pasted brief past the typing ceiling."""
    import reflect
    for m in messages:
        if m.get("type") != "user" or m.get("isSidechain") or m.get("isCompactSummary"):
            continue
        if not reflect._extract_text(m).strip():
            continue
        return not reflect.is_operator_turn(m)
    return False


def _host_title(transcript_path: Path) -> str:
    """The title the desktop app gave the session (its last `custom-title`
    record), or "". The app names a chip's session from its task and keeps the
    name current, which `reflect.load_messages` drops as metadata."""
    title = ""
    try:
        with open(transcript_path, encoding="utf-8") as f:
            for line in f:
                if '"custom-title"' not in line:
                    continue
                try:
                    r = json.loads(line)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                if r.get("type") == "custom-title" and str(r.get("customTitle") or "").strip():
                    title = str(r["customTitle"]).strip()
    except OSError:
        return ""
    return title


def _closing_recap(messages: list) -> str:
    """The last thing the assistant said, which is the session's own summary
    of itself. Free — it was already written — and better than anything a
    cold model could reconstruct from the transcript afterwards.

    Prose only: a final turn that is nothing but tool calls has no recap, and
    a manufactured one would be worse than none."""
    for m in reversed(messages):
        if m.get("type") != "assistant":
            continue
        text = "\n".join(
            (b.get("text") or "") for b in _blocks(m) if b.get("type") == "text"
        ).strip()
        if text:
            return text[:OUTCOME_CHARS]
    return ""


def _timestamps(messages: list) -> tuple:
    stamps = []
    for m in messages:
        ts = m.get("timestamp")
        if isinstance(ts, str):
            try:
                stamps.append(datetime.fromisoformat(ts.replace("Z", "+00:00")))
            except ValueError:
                pass
    if not stamps:
        return None, None
    return min(stamps), max(stamps)


def recalled_between(history_path: Path, start, end) -> list:
    """Slugs the recall hook injected between two instants, from the recall
    history the daemon's gate already reads. Empty when either bound is
    unknown or the history is missing."""
    if start is None or end is None or not Path(history_path).is_file():
        return []
    out: list = []
    try:
        with open(history_path, encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ts = row.get("ts")
                if not isinstance(ts, str):
                    continue
                try:
                    at = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                except ValueError:
                    continue
                if start <= at <= end:
                    for s in row.get("hit_slugs") or []:
                        if isinstance(s, str) and s and s not in out:
                            out.append(s)
    except OSError:
        return []
    return out


def default_history_path() -> Path:
    """The ledger `recall_counter` writes, override included, so a test that
    redirects the ledger reads back the one it wrote."""
    import recall_counter  # same skill dir
    return recall_counter.default_history_path()


def _mine(messages: list, standing: "dict | None" = None) -> dict:
    """The miner's reading of a session, or an empty one when the miner fails:
    a miner failure must never cost the trace — the sections above its lists
    are the handoff, and the lists are the appendix."""
    try:
        import reflect
        return reflect.mine_transcript_messages(messages, standing=standing)
    except Exception:
        return {}


def mined_ideas(messages: list, transcript="", *, standing: "dict | None" = None, mined: "dict | None" = None) -> list:
    """The session's idea remarks as the trace keeps them (`idea_entry`)."""
    mined = _mine(messages, standing) if mined is None else mined
    pointer = _transcript_pointer(transcript) if transcript else ""
    return [idea_entry(c, pointer) for c in mined.get("idea_candidates") or []]


def mined_candidates(messages: list, *, standing: "dict | None" = None, mined: "dict | None" = None) -> list:
    """The lines the miner will not file: every candidate below HIGH, as
    `{"rule", "excerpt", "count"}`, and what it dropped and why.

    Mined here rather than handed over from the routing pass, because the two
    run as separate processes from the Stop hook and `mine_transcript` is
    deterministic over the same transcript — reading it twice is cheaper than
    passing a candidate list between them, and it keeps the trace buildable
    from the transcript alone. A HIGH candidate is not listed: it becomes a
    card, and a record that says both would double-count it. `standing` is
    `reflect.load_standing`'s sources, the same the routing pass reads.
    """
    mined = _mine(messages, standing) if mined is None else mined
    out = []
    for c in mined.get("memory_candidates") or []:
        if getattr(c, "confidence", "") == "HIGH":
            continue
        out.append({
            "rule": getattr(c, "rationale", "") or "",
            "excerpt": (getattr(c, "excerpts", None) or [getattr(c, "title", "")])[0],
            "count": getattr(c, "occurrences", 1),
        })
    # A reply to the agent is never filed; the trace is where it is logged.
    out.extend(mined.get("dropped_replies") or [])
    # Nor is a question, or a quote of what the session already carried.
    out.extend(mined.get("dropped") or [])
    return out


def note_names(memory_root) -> "dict[str, str]":
    """Every note's file name without `.md`, valued as the file spells it, and
    keyed both as spelled and in lower case, across the vault the memory root
    sits in: the vault is the nearest folder at or above it that holds
    `.obsidian` or `.git`, else the memory root itself. Hidden folders are not
    read. A name two files spell differently (`ROADMAP.md`, `roadmap.md`)
    answers to each spelling as itself."""
    start = Path(memory_root)
    vault = start
    for cand in (start, *list(start.parents)[:2]):
        if (cand / ".obsidian").is_dir() or (cand / ".git").exists():
            vault = cand
            break
    names: dict = {}
    for dirpath, dirnames, filenames in os.walk(vault):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            if name.endswith(".md"):
                names[name[:-3]] = name[:-3]
                names.setdefault(name[:-3].lower(), name[:-3])
    return names


def _spelled(known: dict, name: str) -> "str | None":
    """`name` as a note's file spells it: itself when a file has that exact
    name, else the spelling of a file whose name differs only in capitals,
    else None."""
    return known.get(name) or known.get(name.lower())


def note_stems(memory_root) -> "set[str]":
    """Every note's file name, without `.md` and in lower case."""
    return {k.lower() for k in note_names(memory_root)}


def from_transcript(transcript_path: Path, *, session_id: str, when: date = None,
                    history_path: Path = None, project: str = "", task: str = "", surface: str = "",
                    candidates: list = None, known: "set | None" = None, memory_root=None,
                    ideas: list = None) -> Trace:
    """The session's trace. `known` is the vault's note names (`note_stems`,
    or `note_names` to link each by its file's own spelling): when given, a
    recall-history slug that names no note is not linked. The
    history is the machine's, shared by every surface, and holds names that
    are no note — a self-probe's note retired the same minute, a test's
    fixture — and a trace that linked them linked nowhere (task 186).
    `memory_root`, when given, lets the miner read the always-load tier as
    what the session already carried (task 192)."""
    import reflect  # the sidecar's own transcript reader, so both read one shape

    messages = reflect.load_messages(Path(transcript_path))
    if candidates is None or ideas is None:
        standing = reflect.load_standing(messages, memory_root) if memory_root else None
        mined = _mine(messages, standing)
        if candidates is None:
            candidates = mined_candidates(messages, mined=mined)
        if ideas is None:
            ideas = mined_ideas(messages, transcript_path, mined=mined)
    pending: dict = {}
    captured: list = []
    recalled: list = []
    for m in messages:
        for b in _blocks(m):
            if b.get("type") == "tool_use" and any(str(b.get("name", "")).endswith(s) for s in _TOOL_SUFFIXES):
                pending[b.get("id")] = str(b.get("name", ""))
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in pending:
                tool = pending.pop(b["tool_use_id"])
                for p in _paths_from_result(tool, _result_text(b)):
                    target = captured if tool.endswith("memory_capture") else recalled
                    if p not in captured and p not in recalled:
                        target.append(p)
    start, end = _timestamps(messages)
    for slug in recalled_between(history_path or default_history_path(), start, end):
        if known is not None and slug.lower() not in known:
            continue
        if isinstance(known, dict):
            # The history keeps a name as it was searched; a file renamed
            # since (`FOLLOWUPS.md` → `followups.md`) is linked as it is now.
            slug = _spelled(known, slug)
        if slug not in recalled and slug not in captured:
            recalled.append(slug)
    if when is None:
        when = (start or datetime.now(timezone.utc)).date()
    asked = _first_request(messages)
    # The app's own title for the session wins whenever there is one (task
    # 203): it is written to name the session, where the first typed line is
    # often a pasted brief. Then the typed line, cut at a sentence or a word;
    # then the id. The night's lesson compile writes a title of its own later
    # (`apply_summary`), which a later turn does not undo.
    host = _host_title(Path(transcript_path))
    title = host[:TITLE_CHARS] if host else (typed_title(asked) or fallback_title(session_id))
    touched = (captured + recalled)[:MAX_TOUCHED]
    return Trace(when=when, session_id=session_id, title=title, touched=touched,
                 captured=[t for t in captured if t in touched], recalled=[t for t in recalled if t in touched],
                 asked=asked[:ASKED_CHARS], outcome=_closing_recap(messages),
                 candidates=list(candidates or [])[:MAX_CANDIDATES],
                 ideas=list(ideas or [])[:MAX_IDEAS],
                 project=project, task=task, surface=surface,
                 attended=(has_operator_turn(messages) and not is_trial(host, messages)
                           and not only_ready(messages)),
                 helper="subagents" in Path(transcript_path).parts,
                 title_from_host=bool(host))


# ── one trace per session ────────────────────────────────────────────────────
#
# A session keeps one trace (agentm-vault § Capture, amended 2026-09-28). Its
# path used to be a pure function of the day, the first request and the id, so
# a session resumed after a compaction — whose transcript now opens on a
# summary, or on a bare "yes" — wrote a second file under the same id: eleven
# sessions had two by 2026-09-24. The trace is found by its `session:` id
# first, and a later write merges into it: the first request and the file name
# stay, what was captured, recalled and said in passing accumulates, and the
# newest closing recap is the Outcome.

_SECTIONS = ("Asked", "Outcome", "Captured", "Recalled", "Candidates", "Ideas")


def _split_trace(text: str) -> "tuple[list, dict]":
    """A trace's frontmatter lines, and its sections by heading, in order."""
    fm_lines: list = []
    body = text
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end >= 0:
            fm_lines = text[4:end].split("\n")
            body = text[end + 5:]
    sections: dict = {}
    current = None
    for line in body.split("\n"):
        if line.startswith("## "):
            current = line[3:].strip()
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(line)
    return fm_lines, {k: "\n".join(v).strip("\n") for k, v in sections.items()}


def _fm_value(fm_lines: list, key: str) -> "str | None":
    for line in fm_lines:
        if line.startswith(key + ":"):
            raw = line[len(key) + 1:].strip()
            try:
                value = json.loads(raw)
                return value if isinstance(value, str) else raw
            except (json.JSONDecodeError, ValueError):
                return raw.strip("'\"")
    return None


def _fm_list(fm_lines: list, key: str) -> list:
    raw = next((line[len(key) + 1:].strip() for line in fm_lines if line.startswith(key + ":")), "")
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return []
    return [str(v) for v in value] if isinstance(value, list) else []


def _set_fm(fm_lines: list, key: str, rendered: "str | None", after: str) -> list:
    """Set `key` to its rendered line, keeping its place; a new key goes after
    `after`, and None removes the key."""
    out = [line for line in fm_lines if not line.startswith(key + ":")]
    if rendered is None:
        return out
    for i, line in enumerate(fm_lines):
        if line.startswith(key + ":"):
            return fm_lines[:i] + [rendered] + fm_lines[i + 1:]
    for i, line in enumerate(out):
        if line.startswith(after + ":"):
            return out[:i + 1] + [rendered] + out[i + 1:]
    return out + [rendered]


_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _later_updated(fm_lines: list, *days) -> list:
    """`fm_lines` with `updated:` set to the latest of its own value and
    `days`, right after `created:` when it is new. The date moves forward and
    never back; with no day to set, the lines come back as they were."""
    known = [str(d)[:10] for d in (_fm_value(fm_lines, "updated"), *days) if d]
    known = [d for d in known if _DAY.match(d)]
    if not known:
        return fm_lines
    return _set_fm(fm_lines, "updated", f"updated: {max(known)}", "created")


def with_updated(text: str, day: str) -> str:
    """`text` with its `updated:` moved forward to `day`, never back."""
    if not text.startswith("---\n"):
        return text
    end = text.find("\n---\n", 4)
    if end < 0:
        return text
    fm = _later_updated(text[4:end].split("\n"), day)
    return "---\n" + "\n".join(fm) + text[end:]


def _link_target(line: str) -> str:
    """What a list line points at, whether it is a link or a name in plain
    text: a link unlinked by hand, or by `checked_links`, is the same entry as
    the link a later write brings, so the write does not add the link back.
    A path is the whole path, and capitals count: two tasks' `plan` notes are
    two entries, and so are `PLAN.md` and `plan.md`."""
    s = line.strip()
    m = re.match(r"^- \[\[([^\]|]+)", s) or re.match(r"^- `([^`]+)`", s)
    if not m:
        return s
    target = m.group(1).strip()
    return target[:-3] if target.endswith(".md") else target


_LIST_LINK = re.compile(r"^- \[\[([^\]|]+)(\|[^\]]*)?\]\]\s*$")


def checked_links(text: str, known: dict) -> str:
    """`text` with each link in its Captured and Recalled lists checked against
    the vault's notes (`note_names`). A link whose note is gone becomes its
    name in plain text, so the record of what the session read stays and the
    link to nowhere goes; a bare name spelled in other capitals than its file
    takes the file's spelling. Every write checks the whole list, the lines an
    earlier write left included: a note the session read can be deleted after
    (a subtitle list once its job is done, a rip's stage note once promoted)."""
    out: list = []
    section, fence, seen = None, False, set()
    for line in text.split("\n"):
        if _is_fence(line):
            fence = not fence
        elif not fence and line.startswith("## "):
            section, seen = line[3:].strip(), set()
        elif not fence and section in ("Captured", "Recalled") and line.strip():
            m = _LIST_LINK.match(line.strip())
            if m:
                target = m.group(1).strip()
                name = Path(target).name
                spelled = _spelled(known, name[:-3] if name.endswith(".md") else name)
                if spelled is None:
                    line = f"- `{target}`"
                elif "/" not in target and spelled != target:
                    line = f"- [[{spelled}{m.group(2) or ''}]]"
            key = _link_target(line)
            if key in seen:
                continue
            seen.add(key)
        out.append(line)
    return "\n".join(out)


def _union_lines(base: str, incoming: str, key) -> str:
    lines = [ln for ln in base.split("\n") if ln.strip()]
    seen = {key(ln) for ln in lines}
    for ln in incoming.split("\n"):
        if ln.strip() and key(ln) not in seen:
            lines.append(ln)
            seen.add(key(ln))
    return "\n".join(lines)


_COUNT = re.compile(r" \(×\d+\)(?= — |$)")


def _merge_candidates(base: str, incoming: str) -> str:
    """`## Candidates` from two writes of a session: one line per rule and
    excerpt, at its newest count — the count is how often it fired, not part
    of what fired. Uncapped, as the union always was: a later turn's
    candidate is a sighting promotion counts, however long the session ran."""
    lines: dict = {}
    for ln in base.split("\n") + incoming.split("\n"):
        if ln.strip():
            lines[_COUNT.sub("", ln.strip())] = ln
    return "\n".join(lines.values())


def merge_trace_text(base: str, incoming: str, session_id: str, *, newest_outcome: bool = True) -> str:
    """One session's trace, from the file it already has (`base`) and a later
    write of it (`incoming`). The base keeps its name, its `created` day and its
    first request; a base written before any request could be read takes the
    incoming title and request. `touched` and the three lists take the union,
    in first-seen order. The Outcome is the incoming one when it has one: the
    newest closing recap is where the session stands. A fold that merges an
    older file into a newer one passes `newest_outcome=False` to keep the
    base's. `updated:` is the later of the two files', so a fold never moves
    it back; the day of a write is `with_updated`'s."""
    b_fm, b_sec = _split_trace(base)
    i_fm, i_sec = _split_trace(incoming)
    fm = _later_updated(list(b_fm), _fm_value(i_fm, "updated"))
    fallback = _fm_value(b_fm, "title") == fallback_title(session_id)
    # A trace the night has summarized keeps the night's title and outcome
    # (task 203); a later turn adds to its lists and nothing else.
    summarized = bool(_fm_value(b_fm, SUMMARIZED_KEY))
    if fallback and _fm_value(i_fm, "title") not in (None, fallback_title(session_id)):
        fm = _set_fm(fm, "title", next(line for line in i_fm if line.startswith("title:")), "title")
        b_sec["Asked"] = i_sec.get("Asked", b_sec.get("Asked", ""))

    # A project bound after the first write goes where a fresh trace has it,
    # after `updated` (the card-shape order); after `created`, it failed the
    # card-shape check on 11-22.
    for key, after in (("project", "updated"), ("task", "project"), ("surface", "slug")):
        line = next((ln for ln in i_fm if ln.startswith(key + ":")), None)
        if line is not None:
            fm = _set_fm(fm, key, line, after)
    touched = _fm_list(b_fm, "touched")
    touched += [t for t in _fm_list(i_fm, "touched") if t not in touched]
    if touched:
        fm = _set_fm(fm, "touched", "touched: [" + ", ".join(_yaml_scalar(t) for t in sorted(set(touched))) + "]",
                     "session")
    sections = dict(b_sec)
    if (not summarized and i_sec.get("Outcome", "").strip()
            and (newest_outcome or not b_sec.get("Outcome", "").strip())):
        sections["Outcome"] = i_sec["Outcome"]
    for name in ("Captured", "Recalled"):
        merged = _union_lines(b_sec.get(name, ""), i_sec.get(name, ""), _link_target)
        if merged:
            sections[name] = merged
    merged = _merge_candidates(b_sec.get("Candidates", ""), i_sec.get("Candidates", ""))
    if merged:
        sections["Candidates"] = merged
    # An idea remark is one entry whatever its words hold, so the union is by
    # entry (`_idea_key`), never by line; the base's entry wins, edits and all.
    ideas = parse_ideas(b_sec.get("Ideas", ""))
    seen = {_idea_key(e) for e in ideas}
    for e in parse_ideas(i_sec.get("Ideas", "")):
        if _idea_key(e) not in seen:
            ideas.append(e)
            seen.add(_idea_key(e))
    if ideas:
        sections["Ideas"] = "\n".join(render_ideas(ideas[:MAX_IDEAS], _idea_notes(b_sec.get("Ideas", ""))))
    out = ["---", *fm, "---", ""]
    for name in list(_SECTIONS) + [k for k in sections if k not in _SECTIONS]:
        text = _fences_closed((sections.get(name) or "").strip("\n"))
        if text.strip():
            out += [f"## {name}", "", text, ""]
    return "\n".join(out)


# ── the night's summary ──────────────────────────────────────────────────────
#
# Task 203: a trace's title and outcome come from a written summary. The
# night's lesson compile already reads every session it has not read before;
# its draft call returns a short title and a two-or-three-sentence outcome for
# each, and `apply_summary` writes them here with the day it did. A trace that
# carries `summarized:` keeps them when a later turn is merged; a session that
# went on after the summary is read again the next night and summarized again.

SUMMARIZED_KEY = "summarized"
SUMMARY_TITLE_CHARS = 80
SUMMARY_OUTCOME_CHARS = 700


def summarized_text(text: str, *, title: str, outcome: str, day: str) -> str:
    """A trace's text with the night's title and outcome and `summarized:
    <day>`. The file name, `## Asked` and every list stay as they were. A
    summary that changes the trace moves its `updated:` forward to `day`
    (never back); one that changes nothing leaves the text as it was."""
    fm, sections = _split_trace(text)
    title = " ".join((title or "").split())[:SUMMARY_TITLE_CHARS].strip()
    outcome = (outcome or "").strip()[:SUMMARY_OUTCOME_CHARS].strip()
    if title:
        fm = _set_fm(fm, "title", f"title: {_yaml_scalar(title)}", "title")
    fm = _set_fm(fm, SUMMARIZED_KEY, f"{SUMMARIZED_KEY}: {day}", "session")
    if outcome:
        sections = dict(sections)
        sections["Outcome"] = outcome
    out = ["---", *fm, "---", ""]
    for name in list(_SECTIONS) + [k for k in sections if k not in _SECTIONS]:
        body = _fences_closed((sections.get(name) or "").strip("\n"))
        if body.strip():
            out += [f"## {name}", "", body, ""]
    after = "\n".join(out)
    return after if after == text else with_updated(after, day)


def apply_summary(vault_path, session_id: str, *, title: str, outcome: str, day: str) -> "str | None":
    """Write the night's summary into the session's trace. Returns the
    trace's path relative to the memory root, or None when the session has
    no trace (nobody attended it, or it touched nothing)."""
    root = Path(vault_path)
    path = find_session_trace(root, session_id)
    if path is None or not (title or outcome):
        return None
    text = path.read_text(encoding="utf-8")
    after = summarized_text(text, title=title, outcome=outcome, day=day)
    if after != text:
        tmp = path.with_suffix(".md.tmp")
        tmp.write_text(after, encoding="utf-8")
        os.replace(tmp, path)
    return path.relative_to(root).as_posix()


def find_session_trace(vault_path, session_id: str) -> "Path | None":
    """The trace this session already has, by its `session:` id. When a past
    write left two, the one titled from a request wins over a fallback title,
    then the older day, then the name. A superseded trace is never found."""
    folder = Path(vault_path) / EPISODIC_DIR
    if not session_id or not folder.is_dir():
        return None
    found = []
    for p in folder.glob("*.md"):
        try:
            with p.open(encoding="utf-8") as fh:
                head = fh.read(16384)
        except (OSError, UnicodeDecodeError):
            continue
        fm_lines, _ = _split_trace(head if "\n---\n" in head[4:] else head + "\n---\n")
        if _fm_value(fm_lines, "session") != session_id:
            continue
        if (_fm_value(fm_lines, "lifecycle") or "").lower() == "superseded" or _fm_value(fm_lines, "superseded_by"):
            continue
        titled = _fm_value(fm_lines, "title") != fallback_title(session_id)
        found.append((not titled, _fm_value(fm_lines, "created") or "", p.name, p))
    return sorted(found)[0][3] if found else None


def write_trace(vault_path, trace: Trace, *, today: "date | None" = None,
                known: "dict | None" = None) -> str | None:
    """Write the trace under the memory root; None when the session left
    nothing to record. A session that already has a trace is written into it,
    whatever its title says now; only a session with none gets a new name.
    `known` (`note_names`), when given, checks every link in the lists
    (`checked_links`).

    Candidates and ideas count as something to record. The miner files no note
    below HIGH and no idea at all, so a session whose only durable output was
    things said in passing has that material here or nowhere.

    A session with no operator turn writes nothing (the operator's ruling of
    2026-10-07): a scheduled poll every three hours wrote nine of the twenty
    cards in the 2026-10-07 write-quality audit, each one a trace of nobody. A
    trial another session started writes nothing either: 39 of the 73 traces of
    2026-12-22 to 12-28 were trials."""
    if not trace.attended:
        return None
    if not trace.touched and not trace.candidates and not trace.ideas:
        return None
    if trace.helper:
        # A sub-agent's transcript (task 203): its work is its parent's.
        return None
    root = Path(vault_path)
    existing = find_session_trace(root, trace.session_id)
    if existing is not None:
        rel = existing.relative_to(root).as_posix()
        incoming = trace.render().replace(f"slug: {trace.slug}\n", f"slug: {existing.stem}\n", 1)
        base = existing.read_text(encoding="utf-8")
        text = merge_trace_text(base, incoming, trace.session_id)
        if trace.title_from_host and not _fm_value(_split_trace(base)[0], SUMMARIZED_KEY):
            # The app's name for the session replaces a typed line the first
            # write had; never the night's summary, and the file keeps its name.
            fm, sections = _split_trace(text)
            text = text.replace(next(ln for ln in fm if ln.startswith("title:")),
                                f"title: {_yaml_scalar(trace.title)}", 1)
    else:
        rel = trace.rel
        text = trace.render()
    # A link this trace carries to another session's trace by a name that
    # trace no longer has points at its current file.
    text, _ = retarget_trace_links(text, _trace_stems_by_key(root))
    if known is not None:
        text = checked_links(text, known)
    if existing is not None and text != base:
        # A write that changes the trace moves its `updated:` forward to the
        # day of the write (`today` pins it for a test); a repeat that adds
        # nothing leaves the file byte-identical.
        text = with_updated(text, f"{today or date.today():%Y-%m-%d}")
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".md.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    if existing is None:
        # A new file for a session that had one under another name: the
        # notes that link the old name follow it (2026-11-16: 77 broken links
        # in traces named traces re-created under their app-given titles).
        retarget_vault_links(root, Path(rel).stem)
    return rel


# ── links to a trace that changed its name ──────────────────────────────────
# A trace is named `<day>-<slug>-<head>`, and only the slug ever changes: a
# trace removed and written again later takes its session's current title.
# The day and the session's head stay, so a link whose name has them and
# names no trace is a link to the trace that has them now.

_TRACE_STEM = re.compile(r"^(\d{4}-\d{2}-\d{2})-.+-([a-z0-9]{8})$")
_WIKI = re.compile(r"\[\[([^\]|#]*/)?([a-z0-9][a-z0-9-]*)((?:#|\|)[^\]]*)?\]\]")
_QUOTED = re.compile(r"([\"'])([a-z0-9][a-z0-9-]*)\1")


def _trace_key(stem: str) -> "tuple | None":
    m = _TRACE_STEM.match(stem)
    return (m.group(1), m.group(2)) if m else None


def _trace_stems_by_key(memory_root) -> dict:
    """Each trace on disk by its (day, head), memory-root relative."""
    folder = Path(memory_root) / EPISODIC_DIR
    out = {}
    if folder.is_dir():
        for p in sorted(folder.glob("*.md")):
            key = _trace_key(p.stem)
            if key is not None:
                out.setdefault(key, set()).add(p.stem)
    return out


def retarget_trace_links(text: str, stems_by_key: dict) -> "tuple[str, int]":
    """`text` with each wikilink, and each quoted frontmatter item, that names
    a trace by a name no trace has pointed at the one trace with the same day
    and session head. A name that still has a file, or whose day and head have
    no trace or two, is left as it is."""
    def target(stem: str) -> "str | None":
        key = _trace_key(stem)
        found = stems_by_key.get(key) if key else None
        if not found or stem in found or len(found) != 1:
            return None
        return next(iter(found))

    count = 0

    def wiki(m):
        nonlocal count
        new = target(m.group(2))
        if new is None:
            return m.group(0)
        count += 1
        return f"[[{m.group(1) or ''}{new}{m.group(3) or ''}]]"

    def quoted(m):
        nonlocal count
        new = target(m.group(2))
        if new is None:
            return m.group(0)
        count += 1
        return f"{m.group(1)}{new}{m.group(1)}"

    text = _WIKI.sub(wiki, text)
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end > 0:
            text = _QUOTED.sub(quoted, text[:end]) + text[end:]
    return text, count


def retarget_vault_links(memory_root, stem: str) -> list:
    """Point every note in the vault that links this trace's session by an old
    name at `stem`. Only names with the trace's own day and head are touched.
    Returns the notes rewritten, relative to the vault root."""
    key = _trace_key(stem)
    if key is None:
        return []
    import vault_layout  # same skill dir
    vault = vault_layout.vault_root_candidates(memory_root)[0]
    # Every trace the day and head have on disk: an old name that still has
    # its file is a trace of its own, and a link to it is not stale.
    stems = {key: _trace_stems_by_key(memory_root).get(key) or {stem}}
    needle = "-" + key[1]
    written = []
    for p in sorted(vault.rglob("*.md")):
        rel = p.relative_to(vault)
        if any(part.startswith(".") for part in rel.parts) or p.stem == stem:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if needle not in text:
            continue
        after, n = retarget_trace_links(text, stems)
        if n:
            tmp = p.with_suffix(".md.tmp")
            tmp.write_text(after, encoding="utf-8")
            os.replace(tmp, p)
            written.append(rel.as_posix())
    return written


def _stamps_for(transcript: Path, project: str, task: str, memory_root=None) -> tuple:
    """The trace's `project` and `task`: a flag when one is given, else the binding
    of the directory the session ran in (agentm-vault plan 09). A task comes from
    the binding only beside the binding's own project."""
    import session_binding  # same skill dir
    binding = session_binding.for_transcript(transcript, memory_root=memory_root)
    if project:
        default_task = binding.task if project == binding.project else None
    else:
        project, default_task = binding.project or "", binding.task
    return project, task or default_task or ""


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description="write the session's episodic trace")
    ap.add_argument("transcript")
    ap.add_argument("--session", required=True)
    ap.add_argument("--vault-path", default=None, help="the memory root (default: $MEMORY_ROOT)")
    ap.add_argument("--day", default=None, help="YYYY-MM-DD (default: the transcript's first message)")
    ap.add_argument("--history", default=None, help="recall history JSONL (default: $AGENTM_RECALL_HISTORY, else ~/.cache/agentm/telemetry/recall-history.jsonl)")
    ap.add_argument("--project", default="", help="the vault project (default: the session's binding)")
    ap.add_argument("--task", default="", help="the task (default: the session's binding)")
    ap.add_argument("--surface", default=os.environ.get("AGENTM_SURFACE", "").strip(),
                    help="where the session ran, e.g. claude-code (default: $AGENTM_SURFACE)")
    a = ap.parse_args(argv)
    vault = a.vault_path or (os.environ.get("MEMORY_ROOT") or os.environ.get("MEMORY_VAULT_PATH", "")).strip()
    if not vault:
        print("episodic_trace: no memory root (--vault-path or MEMORY_ROOT)", file=sys.stderr)
        return 0
    project, task = _stamps_for(Path(a.transcript), a.project, a.task, memory_root=vault)
    try:
        names = note_names(vault)
        trace = from_transcript(Path(a.transcript), session_id=a.session,
                                when=date.fromisoformat(a.day) if a.day else None,
                                history_path=Path(a.history) if a.history else None,
                                project=project, task=task, surface=a.surface,
                                known=names, memory_root=vault)
        rel = write_trace(vault, trace, known=names)
    except Exception as e:  # a hook never blocks session end on a trace
        print(f"episodic_trace: skipped ({e})", file=sys.stderr)
        return 0
    print(rel or ("nothing touched" if trace.attended else "no operator turn"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
