#!/usr/bin/env python3
"""The prompts a person typed, drawn at random, with the conversation before each.

The paired run (`online_recall_ab.py`) measures recall on real questions, so
what it draws from decides what it measures. Most records that look like a
prompt in a Claude Code transcript were not typed: background tasks reporting,
scheduled tasks, other sessions' messages, scripted `claude -p` calls, and the
opening brief of a session an agent started.

# What counts as typed

The host has to say so. A record is a candidate only when its `origin.kind` is
`human`, so a kind of machine text nobody has met yet is left out rather than
let in. That mark is necessary and not sufficient, because the host also puts it
on text a person only launched. So a candidate is dropped when:

  * the host flags the text as not typed, or as possibly not typed;
  * it opens with a tag (a scheduled task, a slash command, a shell command),
    or is nothing but pasted text;
  * an agent wrote its opening line earlier, in a reply or a tool call: a
    session brief started from a chip, or a prompt pasted from one session into
    the next;
  * it opens a session, is as long as a brief and spells out a file path. That
    is how a brief reads when the transcript that wrote it has been pruned;
  * it is longer than MAX_TYPED_CHARS. Read by hand, nearly everything past that
    length was a pasted brief whose author the transcripts no longer hold.

Each rule would rather lose a real prompt than keep a machine's. What each one
dropped is counted, so a rule that starts eating real prompts shows.

No model calls, and nothing here writes to disk.
"""
from __future__ import annotations

import collections
import concurrent.futures
import hashlib
import json
import os
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import recall_traffic  # noqa: E402

MAX_TYPED_CHARS = 2000
# How long a session's opening message must be before a file path in it marks it
# as a brief. A person opens with "look at ~/notes" too.
MIN_BRIEF_CHARS = 200
# How much of a prompt's opening line is matched against what agents wrote. A
# line under the minimum ("run the tests") is written by everyone.
OPENING_CHARS = 80
MIN_OPENING_CHARS = 30

# How much of the conversation the judge reads, newest first, and how much of
# any one message.
CONVERSATION_CHARS = 6000
MESSAGE_CHARS = 1500

NOT_TYPED_FLAGS = ("textNotTyped", "hostSaysNotTyped", "mayNotBeTyped", "mayBeFromLink")
_REMINDERS = re.compile(r"^\s*(?:<system-reminder>.*?</system-reminder>\s*)+", re.S)
_PASTED = re.compile(r"<pasted_content\b[^>]*>.*?</pasted_content[^>]*>", re.S)
_LEADING_TAG = re.compile(r"\s*<[A-Za-z!]")
# A path spelled out in the text, not one the host wrote for an attached file.
_FILE_PATH = re.compile(r"""(?<![\w@"'/.~])(?:~/|/(?:Users|home)/|[A-Za-z]:\\)\S""")
_HOST_NOTICE = re.compile(r"\s*(?:\[SYSTEM NOTIFICATION|\[Request interrupted|# Autonomous loop check)")


def _blocks(rec: dict) -> str:
    c = (rec.get("message") or {}).get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "".join(b.get("text") or "" for b in c
                       if isinstance(b, dict) and b.get("type") == "text")
    return ""


def prompt_text(rec: dict) -> str:
    """The prompt as the recall hook receives it: the host's reminders, which it
    stores in front of the typed text, are not part of it."""
    return _REMINDERS.sub("", _blocks(rec))


def _is_prompt_record(rec: dict) -> bool:
    if rec.get("type") != "user" or rec.get("toolUseResult") is not None:
        return False
    if rec.get("isSidechain") or rec.get("isMeta") or rec.get("isCompactSummary"):
        return False
    origin = rec.get("origin")
    return isinstance(origin, dict) and origin.get("kind") == "human"


def why_not_typed(rec: dict):
    """Why this human-marked record was not typed, or None when it may have
    been. The earlier-author rule needs the whole corpus: see `agent_openings`."""
    if any(rec.get(flag) for flag in NOT_TYPED_FLAGS):
        return "the host says it was not typed"
    text = prompt_text(rec)
    if not text.strip():
        return "no text"
    own = _PASTED.sub("", text)
    if not own.strip():
        return "only pasted text"
    if _LEADING_TAG.match(own) or _HOST_NOTICE.match(own):
        return "opens with a machine tag"
    if len(text) > MAX_TYPED_CHARS:
        return "too long to have been typed"
    return None


def opening(text: str) -> str:
    """The first line with something on it, folded, or "" when no line is long
    enough to name an author."""
    for line in text.splitlines():
        folded = _fold(line)
        if len(folded) >= MIN_OPENING_CHARS:
            return folded
    return ""


def _fold(line: str) -> str:
    """A line as it is compared: without the quote mark an agent shows a prompt
    behind, spaces folded, and cut to length."""
    return " ".join(line.lstrip("> \t").split())[:OPENING_CHARS]


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def _records(path: str, needle: str):
    """A transcript's records whose line holds `needle`. The check on the raw
    line is what makes a sweep of every transcript take seconds."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if needle in line:
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(rec, dict):
                        yield rec
    except OSError:
        return


def _human_records(path: str) -> list:
    out = []
    for rec in _records(path, '"human"'):
        if _is_prompt_record(rec) and rec.get("uuid"):
            text, why = prompt_text(rec), why_not_typed(rec)
            if not why and not out and len(text) >= MIN_BRIEF_CHARS and _FILE_PATH.search(text):
                why = "a session's opening brief"
            out.append({"uuid": rec["uuid"], "ts": rec.get("timestamp") or "",
                        "cwd": rec.get("cwd") or "", "file": path,
                        "why": why, "text": text})
    return out


def _agent_lines(job: tuple) -> dict:
    """When an agent first wrote each of `wanted`'s lines in one transcript."""
    path, wanted = job
    found: dict = {}
    for rec in _records(path, '"assistant"'):
        if rec.get("type") != "assistant":
            continue
        ts = rec.get("timestamp") or ""
        for block in (rec.get("message") or {}).get("content") or []:
            if not isinstance(block, dict) or block.get("type") not in ("text", "tool_use"):
                continue
            for text in _strings(block.get("text") or block.get("input")):
                if len(text) < MIN_OPENING_CHARS:
                    continue
                for line in text.splitlines():
                    key = _fold(line)
                    if key in wanted and ts < found.get(key, "~"):
                        found[key] = ts
    return found


def _sweep(fn, jobs: list, workers: int) -> list:
    if workers <= 1 or len(jobs) < 50:
        return [fn(j) for j in jobs]
    with concurrent.futures.ProcessPoolExecutor(workers) as pool:
        return list(pool.map(fn, jobs, chunksize=32))


def typed_prompts(projects: pathlib.Path = None, *, until: str = "", workers: int = None) -> tuple:
    """Every typed prompt on this machine, and a count of what was left out.

    `(prompts, dropped)`. A prompt is `{uuid, ts, cwd, file, text}`. A forked
    session copies its parent's records, so each uuid counts once.
    """
    root = pathlib.Path(projects or recall_traffic.PROJECTS)
    workers = workers or max(1, min(8, (os.cpu_count() or 2) - 1))
    files = [str(f) for f in sorted(root.rglob("*.jsonl"))
             if recall_traffic.SYNTHETIC_MARKER not in str(f)]
    dropped: collections.Counter = collections.Counter()
    by_uuid: dict = {}
    for rows in _sweep(_human_records, [f for f in files if "/subagents/" not in f.replace(os.sep, "/")],
                       workers):
        for row in rows:
            if until and row["ts"] >= until:
                continue
            by_uuid.setdefault(row["uuid"], row)
    kept = []
    for row in by_uuid.values():
        why = row.pop("why")
        if why:
            dropped[why] += 1
        else:
            kept.append(row)

    wanted = frozenset(opening(r["text"]) for r in kept) - {""}
    first: dict = {}
    if wanted:
        for found in _sweep(_agent_lines, [(f, wanted) for f in files], workers):
            for key, ts in found.items():
                first[key] = min(ts, first.get(key, "~"))
    out = []
    for row in kept:
        written = first.get(opening(row["text"]))
        if written is not None and written < row["ts"]:
            dropped["an agent wrote it first"] += 1
        else:
            out.append(row)
    return out, dict(dropped)


def draw(prompts: list, n: int, seed: int) -> list:
    """`n` prompts at random, the same ones for the same seed.

    Each prompt's place comes from a hash of the seed and its own id, not from
    its position in a list. So file order cannot reach the draw, any prefix of
    it is itself a random sample, and new transcripts add to a sample instead of
    reshuffling it.
    """
    def place(p):
        return hashlib.sha256(f"{seed}:{p['uuid']}".encode()).hexdigest()
    return sorted(prompts, key=place)[:max(0, n)]


def conversation_before(prompt: dict, *, limit: int = CONVERSATION_CHARS) -> str:
    """What was said before this prompt in its session, oldest first: the newest
    messages that fit in `limit`. Words only, no tool calls and no reasoning."""
    said = []
    for rec in recall_traffic.read_records(pathlib.Path(prompt["file"])) or []:
        if rec.get("uuid") == prompt["uuid"]:
            break
        if rec.get("isSidechain") or rec.get("type") not in ("user", "assistant"):
            continue
        if rec.get("toolUseResult") is not None:
            continue
        text = prompt_text(rec).strip()
        if not text:
            continue
        if rec["type"] == "assistant":
            who = "ASSISTANT"
        else:
            who = "PERSON" if _is_prompt_record(rec) else "SYSTEM"
        said.append(f"{who}: " + (text if len(text) <= MESSAGE_CHARS
                                  else text[:MESSAGE_CHARS // 2] + " […] " + text[-MESSAGE_CHARS // 2:]))
    out, used = [], 0
    for message in reversed(said):
        if used + len(message) > limit:
            break
        out.append(message)
        used += len(message)
    return "\n\n".join(reversed(out))
