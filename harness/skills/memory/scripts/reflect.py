#!/usr/bin/env python3
# reflect.py — MemoryVault reflection sidecar mining logic.
#
# Reads a Claude Code session transcript (JSONL at
# ~/.claude/projects/<repo>/<session-id>.jsonl) + emits candidate entries
# in two parallel mining passes:
#
#   1. 3-category mine (writes to MemoryVault):
#      - Successful Workflows
#      - User Preferences
#      - Fixes & Workarounds
#   2. Idea-candidate mine (downstream idea-ledger part subscribes):
#      - follow-ups / future projects / research candidates
#
# Each candidate carries:
#   - category (preferences | workflow | fix | idea)
#   - confidence (HIGH | MEDIUM | LOW) per the locked tri-modal heuristic
#   - rationale (what pattern matched — instrumentation per Tech Debt #7)
#   - excerpts (verbatim transcript snippets supporting the candidate)
#   - occurrences (match count — used for confidence routing)
#
# Plan #7a part 3 task 1 (this commit) ships ONLY the mining module +
# CLI surface. Tasks 2-7 of part 3 wire this into:
#   - /memory reflect sub-command (task 2)
#   - Stop-event hook (task 3)
#   - Idle-time hook (task 4)
#   - Tri-modal routing + interactive review (task 5)
#   - Crash-recovery markers (task 6)
#   - Documentation (task 7)
#
# Locked design calls referenced:
#   - B1: aggressive end-of-session sweep + parallel idea-candidate sweep
#   - B2.iii: tri-modal confidence routing (HIGH/MEDIUM/LOW)
#   - Tech Debt #7: ship instrumented + tune from real use

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

# Bootstrap this directory before any sibling import: a foreign loader
# (crickets' bridges file-path-load memory-skill modules) has none of it on
# sys.path, and a bare sibling import only ever worked when the hooks ran the
# file as a script. Pinned by scripts/test_skill_modules_file_loadable.py.
import sys
from pathlib import Path
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_state  # noqa: E402

# save_entry / evolve_entry live in this same scripts/ dir; lazy-imported
# inside route_candidates() so reflect.py's mining-only path doesn't pay
# the import cost (sys.path is augmented at module load below).
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

# ── Pattern catalog ────────────────────────────────────────────────────────
#
# Each entry is (compiled_regex, rationale_string). The rationale gets
# surfaced in the candidate's `rationale` field — operator-debug surface
# for "why was this mined?". Patterns are CASE-INSENSITIVE.
#
# Heuristic shape per Tech Debt #7 — ship simple + instrumented; tune from
# real use. v1 explicitly avoids fancy NLP / LLM-based extraction. The
# "user manually corrected the agent" pattern is the noisy one (per part
# doc's "Notes for the implementing /work session" — defer fancy detection
# to follow-up if simple heuristic too noisy).

# HIGH-confidence: explicit user preference statements ("always X" / "I prefer X").
#
# The bare always/never pattern (below) is demoted out of the HIGH lane at
# candidate-creation time (R0.3 / agentmExperience#2) — it fires on any
# sentence containing "always"/"never" in any user-role message, and in
# practice the overwhelming majority of matches are mid-sentence discussion
# ("was never touched", "it always crashes") or quoted document prose, not an
# operator directive. Demoted candidates still route through the tri-modal
# system (MEDIUM → filed at class, flagged, in auto mode) rather than being dropped, so a real
# "always X" / "never Y" directive still reaches the operator for triage.
_BARE_ALWAYS_NEVER_RATIONALE = "explicit always/never directive"

# Ruling 4 (miner-provenance, 2026-09-04): a preference is HIGH only when the
# sentence also says it is meant to last. "explain … what I need to think
# about" is a request about this task; "from now on I want you to pre-judge
# things" is a rule. Without a cue the candidate is MEDIUM, which the
# single-occurrence demotion below files at low confidence for review.
_DURABILITY_CUE = re.compile(
    r"\b(?:always|never|from now on|going forward|in general|every time|whenever|by default|as a rule|"
    r"in (?:the )?future|for all (?:future )?(?:sessions|commits|work))\b", re.IGNORECASE)

# ── A reply to the agent is not a memory ─────────────────────────────────────
#
# agentm-vault § Capture, amended 2026-09-28. The operator's side of a session
# is mostly direction: "yes, and then please file a follow-up", "let's do
# follow-up b", "back to this in a few days". The idea lane files every idea
# candidate, and its follow-up marker fired on exactly these, so replies were
# filed as memories. A user message that reads as a reply to the agent — an
# acknowledgement opening it, or an instruction about the session's own work —
# and carries no durability cue is dropped before any lane scans it, and listed
# in the trace instead. A reply that states a rule ("yes, and from now on always
# run the gates") has the cue and is mined as before.
_REPLY_RULES: list[tuple[str, re.Pattern]] = [
    ("a reply that opens with an acknowledgement",
     re.compile(r"^\W*(?:yes|yeah|yep|yup|ok(?:ay)?|sure|sounds good|great|perfect|go ahead|do it|lgtm|"
                r"thanks|thank you|no|nope|ack(?:ed)?|agreed?|approved?|confirmed|noted)\b", re.IGNORECASE)),
    # "1. agree, 2. private on github ok, …": the agent asked numbered
    # questions and this is the answer list (task 186; the vault growth audit
    # of 2026-10-03 found two such replies filed as idea cards).
    ("a reply that answers numbered questions",
     re.compile(r"^\s*1[.)]\s+\S[\s\S]*?(?:^|[\s,;])2[.)]\s+\S", re.MULTILINE)),
    ("a reply that starts the next piece of work",
     re.compile(r"^\W*let'?s\s+(?:do|go|start|continue|proceed|move|get|wrap|pick|take|keep|try|run|ship|"
                r"merge|land|call|finish|circle)\b", re.IGNORECASE)),
    ("an instruction to come back to this later",
     re.compile(r"\b(?:back to|come back to|revisit|return to|circle back (?:to|on))\s+(?:this|it|that)\b",
                re.IGNORECASE)),
    ("an instruction to file or prepare something for the session",
     re.compile(r"\b(?:file|capture|log|open|prepare|draft|write up)\s+(?:a|an|the|this|that|it|me a)\s+"
                r"(?:follow.?up|note|issue|ticket|task|plan|prompt|pr|backlog item)\b", re.IGNORECASE)),
    ("an instruction to hold off",
     re.compile(r"\b(?:change|touch|do)\s+nothing\b|\bleave\s+(?:it|this|that|the\s+[\w-]+(?:\s+[\w-]+)?)"
                r"\s+for\s+(?:now|later|a later)\b", re.IGNORECASE)),
]


def conversational_reply(text: str) -> "str | None":
    """The rule a user message breaks as a reply to the agent, or None when it
    may hold a memory. A durability cue keeps it: a rule stated in a reply is
    still a rule."""
    if not text or _DURABILITY_CUE.search(text):
        return None
    for name, pattern in _REPLY_RULES:
        if pattern.search(text):
            return name
    return None


_PREFERENCE_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\b(?:always|never)\s+\w+(?:\s+\w+){0,5}", re.IGNORECASE),
     _BARE_ALWAYS_NEVER_RATIONALE),
    (re.compile(r"\bI\s+(?:prefer|want|need|like|expect|require)\b[^.!?\n]{0,80}",
                re.IGNORECASE),
     "explicit preference statement"),
    (re.compile(r"\b(?:use|do|prefer)\s+[\w\s-]{1,40}\s+(?:not|instead of|rather than)\s+\w+",
                re.IGNORECASE),
     "explicit choice statement"),
    (re.compile(r"\bdon'?t\s+(?:use|do|add|include|put|write|commit)\b[^.!?\n]{0,80}",
                re.IGNORECASE),
     "explicit negative directive"),
]

# MEDIUM-confidence: user corrected the agent — simple heuristic per part-doc
# note. Detection is intentionally lossy — false positives are filtered by the
# interactive review prompt (task 5); false negatives file as low-confidence
# captures or stay uncaptured. Tune from real use per Tech Debt #7.
_CORRECTION_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\b(?:no|nope|actually|wait)[\s,.]+[^.!?\n]{0,80}(?:wrong|incorrect|missing|broken|not right)\b",
                re.IGNORECASE),
     "user correction signal"),
    (re.compile(r"\b(?:you|that)\s+should(?:n'?t|\s+not)?\s+have\s+\w+",
                re.IGNORECASE),
     "user retrospective correction"),
    (re.compile(r"\bI\s+(?:said|told|asked)\s+(?:you\s+)?(?:to\s+)?\w+",
                re.IGNORECASE),
     "user repeats instruction"),
]

# MEDIUM-confidence: fixes / workarounds
_FIX_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\bfixed by\b[^.!?\n]{0,120}", re.IGNORECASE),
     "explicit fix statement"),
    (re.compile(r"\bresolved by\b[^.!?\n]{0,120}", re.IGNORECASE),
     "explicit resolution statement"),
    (re.compile(r"\bworkaround\b[^.!?\n]{0,120}", re.IGNORECASE),
     "workaround mention"),
    (re.compile(r"\b(?:bug|error|issue|failure)\b[^.!?\n]{0,40}\bwas\b[^.!?\n]{0,40}\b(?:caused by|due to|because of)\b[^.!?\n]{0,80}",
                re.IGNORECASE),
     "root cause statement"),
]

# Idea-candidate patterns
_IDEA_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\bwe\s+(?:should|could)\s+(?:also|later|eventually)\b[^.!?\n]{0,120}",
                re.IGNORECASE),
     "explicit follow-up suggestion"),
    (re.compile(r"\b(?:later|future)\b[\s,]+[^.!?\n]{0,30}\b(?:could|should|might|may|would)\b[^.!?\n]{0,80}",
                re.IGNORECASE),
     "future-possibility statement"),
    # The bare "follow-up" marker is retired (task 186). Plan 13's census of
    # 2026-09-21 found it fired on 62 of the miner's 69 idea cards, almost
    # always the operator steering the session, and 7 of the 69 were kept.
    (re.compile(r"\bcould be (?:its|their) own\b[^.!?\n]{0,80}", re.IGNORECASE),
     "potential project split"),
    (re.compile(r"\bidea[s]?\s*[:—-]\s+\w+[^.!?\n]{0,120}", re.IGNORECASE),
     "idea declaration"),
]

# Workflow detection: tool-use frequency threshold. Locked design call B1
# says "pattern-inferred 3+ occurrences" → MEDIUM. Simple v1 detection: count
# distinct tool names used; any tool used N>=3 times suggests a workflow.
_WORKFLOW_OCCURRENCE_THRESHOLD = 3


@dataclass
class Candidate:
    """A mined candidate entry. Either heading for MemoryVault (memory pass)
    or for the future idea-ledger (idea pass)."""
    category: str          # preferences | workflow | fix | idea
    confidence: str        # HIGH | MEDIUM | LOW
    slug: str              # kebab-case slug suggestion
    title: str             # 1-line summary
    body: str              # full markdown body for save.py
    rationale: str         # what pattern matched (instrumentation)
    excerpts: list[str] = field(default_factory=list)  # verbatim snippets
    occurrences: int = 1   # match count (instrumentation)
    # An idea remark the session's first request already carried: kept for the
    # night's judge, which reads the mark (task 192).
    from_first_request: bool = False
    # What the night's idea judge reads (task 192): the remark as it was said
    # (the sentence it is in), the conversation around it, and the message it
    # came from. Set on idea candidates only.
    remark: str = ""
    context: str = ""
    message_id: str = ""


def _extract_text(msg: dict) -> str:
    """Extract plain text from a transcript message.

    Claude Code transcripts have two content shapes:
      - user messages: `message.content` is a string OR a list of content blocks
      - assistant messages: `message.content` is always a list of content blocks
        ({type: text|thinking|tool_use|tool_result, ...})

    We extract `text` blocks + record tool_use names as bracketed markers
    (e.g. `[tool_use: Bash]`) so workflow detection can tally them downstream.
    Thinking blocks are skipped — they're internal-only and not part of the
    agent's visible output.
    """
    content = msg.get("message", {}).get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for c in content:
            if not isinstance(c, dict):
                continue
            ctype = c.get("type")
            if ctype == "text":
                parts.append(c.get("text", ""))
            elif ctype == "tool_use":
                tool = c.get("name", "?")
                parts.append(f"[tool_use: {tool}]")
            # Skip thinking + tool_result + attachments — not part of mining
            # surface area (per part doc: mining works on user signals +
            # assistant turn content, not introspection).
        return " ".join(parts)
    return ""


# ── What the operator actually said ────────────────────────────────────────
# Preferences, corrections and ideas are mined off user-role messages on the
# premise that the user role is operator intent. In Claude Code it is not. The
# same role carries slash-command expansions, sub-agent dispatch prompts,
# hook-injected context and compaction summaries — so `AGENTS.md` writing
# "never fan out parallel implementers" came back as a mined preference, and
# agentm's own retrieval-gate prompt, which quotes vault notes into its text,
# mined the vault back into itself.
#
# Measured over 400 transcripts: 1,452 of 1,490 preference matches came from
# messages nobody typed. The ones that were typed ran to a median of 270
# characters; everything else, 8,266.
#
# The filter is layered, precise signals first, heuristic last:
#   1. `origin.kind` — the host's own attribution. Decides outright in ONE
#      direction: a message the host says a person did not send is not mined.
#      A human stamp is not the converse, because the stamp names who *sent*
#      the message and the ceiling below is about who *wrote* it. Only ~10% of
#      transcripts carry it today.
#   2. `isMeta` — Claude Code's flag for injected content. Precise, but set on
#      only ~6% of the messages that produce matches.
#   3. Envelope stripping — remove injected blocks from an otherwise real
#      message, so a typed sentence with a reminder stapled to it still mines
#      on the typed half rather than being thrown away whole.
#   4. A length ceiling on what survives, applied to everything that gets this
#      far. This one IS a heuristic and is named as such: at 4,000 characters
#      it keeps 99% of the human-attributed messages in the sample and drops
#      80% of the rest.
MAX_OPERATOR_UTTERANCE_CHARS = int(
    os.environ.get("AGENTM_MAX_OPERATOR_UTTERANCE_CHARS", "").strip() or 4000
)

# Ordered: the terminated forms must match before the unterminated fallback,
# which drops everything after an unclosed opener.
_ENVELOPE_BLOCKS = [
    re.compile(r"<system-reminder>.*?</system-reminder>", re.S),
    re.compile(r"<local-command-[a-z-]+>.*?</local-command-[a-z-]+>", re.S),
    re.compile(r"<command-(?:name|message|args)>.*?</command-(?:name|message|args)>", re.S),
    re.compile(r"<persisted-output>.*?</persisted-output>", re.S),
    re.compile(r"<user-prompt-submit-hook>.*?</user-prompt-submit-hook>", re.S),
    re.compile(r"<!--\s*BEGIN\b.*?<!--\s*END\b[^>]*-->", re.S),
    re.compile(r"<system-reminder>.*", re.S),
    re.compile(r"<!--\s*BEGIN\b.*", re.S),
]


def _strip_envelopes(text: str) -> str:
    """Remove injected blocks, leaving whatever the operator typed around them."""
    for pat in _ENVELOPE_BLOCKS:
        text = pat.sub(" ", text)
    return text.strip()


# The handoff marker (miner-provenance, ruling 1). A handoff prompt is text the
# agent wrote in one session for the operator to paste into the next; the host
# stamps the paste `origin.kind: human` because a person sent it, and the
# labeled sample showed five "User stated: … never …" preferences mined from
# one such paste. Every handoff carries this line, and a message carrying it is
# not the operator speaking. A plain HTML comment on purpose: the envelope
# strippers leave it alone, Obsidian does not render it, and a pasted section of
# a longer pack still carries it when the renderer puts one under each prompt.
HANDOFF_MARKER = "<!-- agentm:handoff — agent-authored; not the operator's own words -->"
_HANDOFF_MARKER_KEY = "<!-- agentm:handoff"


def _relayed(msg: dict) -> bool:
    """Whether the host stamped the turn as arriving from somewhere other than
    the person at the keyboard (#904). The desktop app writes `turnOrigin` on a
    turn it delivered: `peer` for another session's message, `sdk` for the
    background prompt a chip or a launching session hands over, `scheduled` and
    `task_notification` for its own. A typed turn carries `human`, or nothing.
    Some of these arrive with no `origin` at all, so `origin.kind` alone let a
    relayed prompt read as the operator's."""
    turn_origin = msg.get("turnOrigin")
    return bool(turn_origin) and turn_origin != "human"


def _operator_text(msg: dict) -> str:
    """The part of a user message worth mining as operator intent, or "".

    Returns text rather than a bool so envelope stripping composes: a real
    sentence with an injected block appended is still a real sentence, and
    throwing the whole message away would lose it. A message carrying the
    handoff marker is nothing to mine, whoever the host says sent it.
    """
    if _HANDOFF_MARKER_KEY in _extract_text(msg):
        return ""
    origin = msg.get("origin")
    if isinstance(origin, dict) and origin.get("kind") and origin.get("kind") != "human":
        # The host said someone other than a person sent this. Believe it.
        return ""
    if _relayed(msg):
        return ""
    if msg.get("isMeta"):
        return ""
    text = _strip_envelopes(_extract_text(msg))
    # The ceiling applies whatever the host says about who sent it (ruling 1).
    # The stamp says who *sent* the message, not who wrote it: a 7,684-char
    # handoff prompt the agent wrote and the operator pasted arrives stamped
    # `origin.kind: human`, and the labeled sample found five "User stated: …
    # never …" preferences mined out of one. Typed messages ran to a median of
    # 270 characters; nothing a person types by hand reaches four thousand.
    if len(text) > MAX_OPERATOR_UTTERANCE_CHARS:
        return ""
    return text


# ── Who was at the session ──────────────────────────────────────────────────
# One reading for the miner and the trace writer (agentm-vault § Capture, the
# operator's ruling of 2026-10-07): a session nobody typed in writes no trace and
# mines nothing. It lived in `episodic_trace` until task 192, which left the
# miner filing cards from sessions the trace writer had already refused.

# Lines the host writes into a user turn, not the operator's words: a
# bracketed annotation ("[Image: original 2560x1600, …]", "[Request
# interrupted by user]") and the desktop app's resume notice. Five traces
# took one as their title before task 186.
HOST_LINE = re.compile(r"^\[.*\]$|^The app was quit while you were working\b")

# A Desktop scheduled task's opening turn: the wrapper, whose preamble says "The
# user is not present". The host stamps it as it stamps an operator's turn
# (`origin.kind: human`, `promptSource: sdk`), so only its content tells.
_SCHEDULED_TASK = re.compile(r"<scheduled-task\b[^>]*>.*?(?:</scheduled-task>|\Z)", re.S)
_COMMAND = re.compile(r"<command-name>\s*/\S+\s*</command-name>")


def _may_be_typed(msg: dict) -> bool:
    """False for a message no operator sent, whatever it says."""
    return (msg.get("type") == "user" and not msg.get("isSidechain") and not msg.get("isCompactSummary")
            and not (msg.get("entrypoint") == "sdk-cli" and msg.get("promptSource") == "sdk"))


def typed_words(msg: dict) -> str:
    """What the operator wrote in a turn, or "". A slash command alone is none."""
    text = _SCHEDULED_TASK.sub(" ", _operator_text(msg)) if _may_be_typed(msg) else ""
    return text if any(l.strip() and not HOST_LINE.match(l.strip()) for l in text.splitlines()) else ""


def is_operator_turn(msg: dict) -> bool:
    """A user message the operator typed.

    `_operator_text` decides what the operator said: a host attribution other
    than a person, `isMeta`, the injected envelopes, a handoff prompt and a
    paste past the typing ceiling are not. On top of it, a tool result, a
    sidechain message, a compaction summary, a line the host wrote, the
    scheduled-task wrapper and a headless `claude -p` prompt are not either. A
    slash command typed in the box is: its envelope is nothing to mine, but
    somebody typed it."""
    if not _may_be_typed(msg):
        return False
    if typed_words(msg):
        return True
    origin = msg.get("origin")
    human = not (isinstance(origin, dict) and origin.get("kind") and origin.get("kind") != "human")
    human = human and not _relayed(msg)
    raw = _extract_text(msg)
    return (human and not msg.get("isMeta") and bool(_COMMAND.search(raw))
            and not _SCHEDULED_TASK.search(raw))


def has_operator_turn(messages: list) -> bool:
    """Whether anyone was at the session."""
    return any(is_operator_turn(m) for m in messages)


# ── A question is not a directive ───────────────────────────────────────────
#
# Follow-ups F40, folded into #676 (task 192): "should we always rebase here?"
# carries a directive word and was mined as a directive. A sentence that ends
# in a question mark, or opens with an auxiliary before its subject ("should
# we", "can you", "shouldn't we", "do we", "would it", "how should we"), yields
# no preference and no correction. "Do not use X" and "what I want is X" are
# statements: the auxiliary has to come before a subject. "Do it with rebase"
# and "have it use…" are orders: after a bare "do" or "have", "it", "this" and
# "that" are the object, not a subject.
_WH = r"^\W*(?:(?:what|why|how|when|where|which|who)\s+)?"
_QUESTION_OPENER = re.compile(
    _WH + r"(?:(?:should|shall|can|could|would|will|does|did|is|are|was|were|has|may|might|must)(?:n['’]t)?"
    r"|(?:do|have)n['’]t|can['’]t|won['’]t|shan['’]t)\s+"
    r"(?:we|i|you|it|they|this|that|there|he|she|these|those)\b"
    r"|" + _WH + r"(?:do|have)\s+(?:we|i|you|they|there|he|she)\b", re.IGNORECASE)
QUESTION_RULE = "not filed: a question, not a directive"


def is_question(sentence: str) -> bool:
    s = (sentence or "").strip()
    return s.endswith("?") or bool(_QUESTION_OPENER.match(s))


# ── Origins, not repeats ────────────────────────────────────────────────────
#
# Task 192 (locked call 3, #676). A candidate whose words the session already
# carried is not the operator saying it: the session's own first request (its
# brief, typed or pasted), `~/.claude/CLAUDE.md`, the repo's AGENTS.md and the
# always-load tier (`standards/`). The 2026-10-07 audit found a CLAUDE.md
# paragraph pasted into three chip briefs promoted as "said in 3 sessions".
#
# At mining the unit is the sentence the match is in: it is in the source,
# folded the way the dreaming binary's `candidateKey` folds (letters and digits,
# lower-cased, every other run one space), and four words long or more. The
# window around a match is not the unit, because the operator's own words beside
# a pasted line ("Remember the house rules.") would hide it.
#
# At promotion a trace line carries only that window, so the dreaming binary's
# `quotedIn` takes it whole: every fragment of four or more words in it appears
# in the source. A fragment ends at a sentence, a line, or the `...` a window
# was cut at; a shorter one is a connective ("ok, and"), too short to be anybody's
# in particular. `quoted_in` is that rule, and a sentence is its one-fragment case.
QUOTE_MIN_WORDS = 4
_QUOTE_FRAGMENT = re.compile(r"\.\.\.|…|[.!?]\s+|\n+")
FIRST_REQUEST = "the session's first request"


def fold(text: str) -> str:
    """Letters and digits, lower-cased; every other run one space."""
    import unicodedata
    out: list[str] = []
    space = False
    for ch in (text or "").lower():
        cat = unicodedata.category(ch)
        if cat.startswith("L") or cat == "Nd":
            out.append(ch)
            space = False
        elif not space and out:
            out.append(" ")
            space = True
    return "".join(out).strip()


def quoted_in(excerpt: str, folded_source: str) -> bool:
    """Whether `excerpt` quotes a source already folded with `fold`."""
    if not folded_source:
        return False
    frags = [fold(f) for f in _QUOTE_FRAGMENT.split(excerpt or "")]
    frags = [f for f in frags if len(f.split()) >= QUOTE_MIN_WORDS]
    return bool(frags) and all(f in folded_source for f in frags)


_COMMAND_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
_COMMAND_NAME = re.compile(r"<command-name>\s*/(\S+?)\s*</command-name>")
# Commands the host runs itself. They carry no brief (`/model opusplan`'s
# argument is a model's name), so a session that opens on one asks its first
# request in what comes next. A command answered by `<local-command-stdout>` is
# one too, whatever its name.
_LOCAL_COMMANDS = frozenset({
    "add-dir", "agents", "bug", "clear", "compact", "config", "context", "cost", "doctor", "effort", "exit",
    "export", "fast", "help", "hooks", "ide", "login", "logout", "mcp", "memory", "model", "output-style",
    "permissions", "privacy-settings", "quit", "release-notes", "resume", "rewind", "status", "statusline",
    "terminal-setup", "theme", "upgrade", "usage", "vim",
})


def _local_command(messages: list, i: int, raw: str) -> bool:
    """Whether the command message at `i` is one the host ran itself."""
    name = _COMMAND_NAME.search(raw)
    if name and name.group(1).lower() in _LOCAL_COMMANDS:
        return True
    for m in messages[i + 1:]:
        if m.get("type") == "user":
            return "<local-command-stdout>" in _extract_text(m)
    return False


def first_request_text(messages: list) -> str:
    """The session's opening ask, whole: the first user message with words in
    it once the injected envelopes are off, or the arguments of the slash
    command a session opened on. Unlike `_operator_text` it keeps a paste past
    the typing ceiling and a handoff prompt, because a brief is exactly what it
    is looking for. A tool result, a host notice and an injected message are
    not a request, and nor is a command the host runs itself (`/clear`,
    `/model opusplan`): the request is what follows it."""
    for i, m in enumerate(messages):
        if m.get("type") != "user" or m.get("isSidechain") or m.get("isCompactSummary") or m.get("isMeta"):
            continue
        origin = m.get("origin")
        if isinstance(origin, dict) and origin.get("kind") and origin.get("kind") != "human":
            continue
        raw = _extract_text(m)
        text = _strip_envelopes(raw)
        if any(l.strip() and not HOST_LINE.match(l.strip()) for l in text.splitlines()):
            return text
        if _COMMAND.search(raw):
            if _local_command(messages, i, raw):
                continue
            args = _COMMAND_ARGS.search(raw)
            return args.group(1).strip() if args else ""
    return ""


def _agents_md_for(cwd: str) -> "Path | None":
    """The AGENTS.md of the repo a session ran in: the nearest one at or above
    its directory, which may be a worktree that is gone by now."""
    p = Path(cwd) if cwd else None
    home = Path.home()
    while p is not None and p != p.parent and p != home:
        if (p / "AGENTS.md").is_file():
            return p / "AGENTS.md"
        p = p.parent
    return None


def load_standing(messages: list, memory_root=None) -> dict:
    """What a session carries before the operator says a word, by name:
    `~/.claude/CLAUDE.md`, the repo's AGENTS.md, and each file of the
    always-load tier when a memory root is known. A source that cannot be read
    is left out."""
    out: dict = {}

    def add(label: str, path: Path) -> None:
        try:
            out[label] = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass

    add("~/.claude/CLAUDE.md", Path.home() / ".claude" / "CLAUDE.md")
    cwd = next((m.get("cwd") for m in messages if isinstance(m.get("cwd"), str) and m.get("cwd")), "")
    agents = _agents_md_for(cwd)
    if agents is not None:
        add("AGENTS.md", agents)
    if memory_root:
        try:
            import vault_layout  # same skill dir
            for p in vault_layout.always_load_files(memory_root):
                add(f"standards/{p.name}", p)
        except Exception:
            pass
    return out


def _extract_tool_uses(msg: dict) -> list[str]:
    """Return the list of tool names used in an assistant message."""
    if msg.get("type") != "assistant":
        return []
    content = msg.get("message", {}).get("content")
    if not isinstance(content, list):
        return []
    tools: list[str] = []
    for c in content:
        if isinstance(c, dict) and c.get("type") == "tool_use":
            tools.append(c.get("name", "?"))
    return tools


def _slug_from_text(text: str, max_words: int = 6) -> str:
    """Generate a kebab-case slug from text.

    Lowercases, extracts alphanumeric runs, takes the first N tokens,
    joins with `-`. Falls back to "candidate" if input has no extractable
    alphanumerics (rare — typically only for emoji-only messages).
    """
    words = re.findall(r"[a-z0-9]+", text.lower())[:max_words]
    return "-".join(words) or "candidate"


# How far past `radius` the window may reach to find a word boundary.
#
# Bounded rather than unbounded because the thing being searched for is a space,
# and a long unbroken run — a URL, a base64 blob, a hash — has none. Without a
# limit those inputs would drag the window to the end of the text; with one, they
# fall back to the character offset, which is the old behaviour and is correct for
# a token that has no word boundaries to snap to.
_BOUNDARY_SEARCH = 24


def _excerpt_around(text: str, start: int, end: int, radius: int = 80) -> str:
    """Extract a windowed excerpt around a regex match, on word boundaries.

    Returns the match plus up to `radius` chars on each side, widened outward to
    the nearest whitespace so the excerpt never begins or ends part-way through a
    word. `...` ellipses mark a window that does not cover the full text. Newlines
    are flattened to spaces so the excerpt is a single line.

    # Why the boundary snapping is not cosmetic

    This function was written for transparency lines and interactive review
    prompts, where a ragged edge is ugly and harmless. It is also called to build
    the *body* of a mined memory — `body=f"User stated: {excerpt}"` and three
    siblings — and there a body opening `...all back to direct push` is a memory
    nobody can read.

    Measured on the live vault before the fix: 3,709 notes carried a mined-excerpt
    body and 2,496 of them started mid-word, 239 of those in the filed memory
    space rather than the inbox. The operator found it by reading fifteen of them
    during a labelling calibration and saying they did not look like they were
    supposed to be that way.

    The window only ever widens. Narrowing to a boundary could clip the match
    itself, which would drop the very words the pattern fired on.
    """
    lo = _snap_back(text, max(0, start - radius))
    hi = _snap_forward(text, min(len(text), end + radius))
    # One collapse, not three. The `\s+` below already folds newlines and
    # carriage returns into the same single space the explicit `.replace()` pair
    # used to; removing them changes no output, which is why no mutation of them
    # could turn a test red.
    excerpt = re.sub(r"\s+", " ", text[lo:hi].strip())
    if lo > 0:
        excerpt = "..." + excerpt
    if hi < len(text):
        excerpt = excerpt + "..."
    return excerpt


def _snap_back(text: str, lo: int) -> int:
    """Move `lo` left to just after the nearest whitespace.

    The start of the text counts as a boundary. A window landing one character
    inside the first word finds no whitespace behind it, and returning `lo` there
    produces exactly the ragged edge this exists to prevent — `...hen the gh CLI`
    for a text beginning "When".

    Falls back to `lo` only when the bounded search runs out without reaching
    either a space or the start, which is the unbroken-token case where there is
    no boundary to find.
    """
    if lo <= 0 or text[lo - 1].isspace():
        return lo
    limit = lo - 1 - _BOUNDARY_SEARCH
    for i in range(lo - 1, max(-1, limit), -1):
        if text[i].isspace():
            return i + 1
    return 0 if limit < 0 else lo


def _snap_forward(text: str, hi: int) -> int:
    """Move `hi` right to the nearest whitespace.

    The end of the text counts as a boundary, for the reason `_snap_back` gives
    about the start.
    """
    if hi >= len(text) or text[hi].isspace():
        return hi
    limit = hi + _BOUNDARY_SEARCH
    for i in range(hi, min(len(text), limit)):
        if text[i].isspace():
            return i
    return len(text) if limit >= len(text) else hi


def load_messages(transcript_path: Path) -> list[dict]:
    """Read transcript JSONL + return only user + assistant messages in order.

    Skips queue-operation / ai-title / last-prompt / attachment / system /
    custom-title — those are metadata, not mining surface area.

    Raises FileNotFoundError if the transcript path doesn't exist. Malformed
    JSON lines are silently skipped (transcripts can have partial writes if
    Claude Code crashed mid-line; ship robust).
    """
    if not transcript_path.exists():
        raise FileNotFoundError(f"Transcript not found: {transcript_path}")
    messages: list[dict] = []
    with open(transcript_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            if r.get("type") in ("user", "assistant"):
                messages.append(r)
    return messages


_CAUSE_CUE = re.compile(
    r"\b(?:because|caused by|due to|root cause|failed because|broke when|broke because|"
    r"the cause was|turned out to be|was that)\b", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")


def _sentences(text: str) -> list:
    """Sentences with their start offsets, whitespace flattened per sentence."""
    out = []
    pos = 0
    for part in _SENTENCE_END.split(text):
        if part is None:
            continue
        start = text.find(part, pos)
        if start < 0:
            start = pos
        pos = start + len(part)
        s = re.sub(r"\s+", " ", part).strip()
        if s:
            out.append((start, s))
    return out


def _fix_pairs(text: str) -> list:
    """(cause sentence, remedy sentence, rationale) for every remedy cue that
    has a cause cue in the same sentence or within two sentences of it. A
    table row, a heading, or a half-sentence carries no cause and yields
    nothing — that was the whole finding."""
    sents = _sentences(text)
    out = []
    seen = set()
    for i, (_start, s) in enumerate(sents):
        rationale = next((r for pat, r in _FIX_PATTERNS if pat.search(s)), None)
        if rationale is None or s.startswith("|") or s.startswith("#"):
            continue
        window = [sents[j][1] for j in range(max(0, i - 2), min(len(sents), i + 3))]
        cause = next((c for c in window if _CAUSE_CUE.search(c) and not c.startswith("|")), None)
        if cause is None:
            continue
        key = (cause, s)
        if key in seen:
            continue
        seen.add(key)
        out.append((cause, s, rationale))
    return out


def _scan_patterns(
    text: str,
    patterns: list[tuple[re.Pattern, str]],
    *,
    role: str,
) -> list[tuple[str, str, str, int]]:
    """Run all patterns over text. Returns list of (match_text, rationale,
    excerpt, start) tuples; `start` is the match's offset in `text`.

    `role` is used in the excerpt rationale tagging but doesn't change matching
    behavior (kept here for future per-role pattern tuning).
    """
    out: list[tuple[str, str, str, int]] = []
    for pattern, rationale in patterns:
        for m in pattern.finditer(text):
            excerpt = _excerpt_around(text, m.start(), m.end())
            out.append((m.group(0), rationale, excerpt, m.start()))
    return out


def _scan_overlapping(text: str, patterns: list[tuple[re.Pattern, str]]) -> list[tuple[str, str, str, int]]:
    """`_scan_patterns`, with a match free to start inside an earlier one. An
    idea pattern runs on past its trigger, so a second trigger close behind
    the first ("idea: X idea:" then the next idea on the line below) sits
    inside the first match, where `finditer` never starts one. A trigger is a
    word, so each search resumes one character past the last match's start."""
    out: list[tuple[str, str, str, int]] = []
    for pattern, rationale in patterns:
        pos = 0
        while (m := pattern.search(text, pos)) is not None:
            out.append((m.group(0), rationale, _excerpt_around(text, m.start(), m.end()), m.start()))
            pos = m.start() + 1
    return out


def _sentence_at(text: str, pos: int) -> str:
    """The sentence of `text` that offset `pos` falls in."""
    return _sentence_placed(text, pos)[1]


def _sentence_placed(text: str, pos: int) -> "tuple[int, str, int]":
    """The sentence `pos` falls in: its start in `text`, its flattened words,
    and where `pos` falls in those words."""
    found = (0, "")
    for start, s in _sentences(text):
        if start > pos:
            break
        found = (start, s)
    start, sentence = found
    at = len(re.sub(r"\s+", " ", text[start:pos]).lstrip())
    return start, sentence, min(at, len(sentence))


# ── An idea remark's context ────────────────────────────────────────────────
#
# The night's judge reads only the vault, never a transcript, which may be gone
# by then (task 192). So the trace keeps what the judge needs to tell an idea
# from steering: the tail of what the assistant last said, and the operator's
# message around the remark, together at most about this many characters.
IDEA_CONTEXT_CHARS = 1200
_ASSISTANT_TAIL_CHARS = 400
# A remark is its sentence, but a dictated run-on with no full stop is one
# sentence of thousands of characters: past this, the remark is the window
# around the words that fired.
REMARK_CHARS = 600


def _ellipsis(text: str) -> str:
    if text.startswith("..."):
        text = "…" + text[3:]
    if text.endswith("..."):
        text = text[:-3] + "…"
    return text


def idea_remark(sentence: str, start: int, end: int) -> "tuple[str, int, int]":
    """The remark an idea match at `start:end` of its sentence is, and the
    span of the sentence it covers: the sentence, or a window of it widened
    to whole words as `_excerpt_around` widens (a bounded search, so a long
    token is cut, not swallowed), `…` where it cuts."""
    if len(sentence) <= REMARK_CHARS:
        return sentence, 0, len(sentence)
    radius = max(0, (REMARK_CHARS - (end - start)) // 2)
    lo = _snap_back(sentence, max(0, start - radius))
    hi = _snap_forward(sentence, min(len(sentence), end + radius))
    remark = sentence[lo:hi].strip()
    return ("…" if lo > 0 else "") + remark + ("…" if hi < len(sentence) else ""), lo, hi


def _same_remark(taken: tuple, message: str, start: int, off: int, end: int, words: str) -> bool:
    """Whether an idea match is a remark already taken from its message: the
    same words, or a match lying wholly inside that remark — anywhere in a
    whole sentence, inside the window of a run-on. A pattern's match runs on
    past the words that flag the idea, so a match inside a remark is an idea
    whose words the remark already holds."""
    t_message, t_start, lo, hi, t_words = taken
    return t_message == message and (t_words == words or (t_start == start and lo <= off and end <= hi))


def _prose(msg: dict) -> str:
    """An assistant message's prose: its text blocks, without the tool calls."""
    content = (msg.get("message") or {}).get("content")
    if isinstance(content, str):
        return content.strip()
    return "\n".join((c.get("text") or "") for c in content or []
                     if isinstance(c, dict) and c.get("type") == "text").strip()


def idea_context(prior_said: str, operator_text: str, remark: str) -> str:
    """`assistant: …<tail>` then `operator: <message>`, bounded. The tail is the
    end of what the assistant said, cut on a word boundary; the operator's
    message is whole when it fits, else a window around the remark."""
    tail = " ".join((prior_said or "").split())
    if len(tail) > _ASSISTANT_TAIL_CHARS:
        cut = len(tail) - _ASSISTANT_TAIL_CHARS
        cut = _snap_forward(tail, cut)
        tail = "…" + tail[cut:].lstrip()
    said = " ".join((operator_text or "").split())
    room = IDEA_CONTEXT_CHARS - (len(tail) + len("assistant: \n") if tail else 0) - len("operator: ")
    if len(said) > room:
        # A windowed remark carries `…` at its cut edges; the words between are
        # what the message holds.
        core = " ".join(remark.strip().strip("…").split())
        at = max(0, said.find(core))
        radius = max(0, (room - len(core)) // 2)
        said = _ellipsis(_excerpt_around(said, at, at + len(core), radius=radius))
    if len(said) > room:
        said = said[:max(0, room - 1)].rstrip() + "…"
    lines = ([f"assistant: {tail}"] if tail else []) + [f"operator: {said}"]
    return "\n".join(lines)


def mine_transcript(transcript_path: Path, *, standing: "dict | None" = None) -> dict:
    """Mine a session transcript for memory + idea candidates.

    Returns a dict with:
      - transcript_path: stringified path
      - messages_processed: int (user + assistant messages scanned)
      - memory_candidates: list[Candidate] for the 3-category pass
      - idea_candidates: list[Candidate] for the idea-ledger pass

    Candidates are deduped per (category, slug) — repeated patterns bump
    `occurrences` rather than emit duplicate candidates. Confidence is set per
    pattern type; a MEDIUM-initial candidate seen fewer than three times is
    demoted to LOW, and everything below HIGH is a line in the session's trace
    rather than a note.

    The function is deterministic for a given transcript — same input
    produces same output. No I/O beyond reading the transcript; `standing` is
    what `load_standing` read, for a caller that wants it checked.
    """
    return {"transcript_path": str(transcript_path),
            **mine_transcript_messages(load_messages(transcript_path), standing=standing)}


def _empty_mine(messages: list) -> dict:
    """What a session nobody was at yields: no candidate of any lane. The tool
    tally is instrumentation, not a candidate, and is still counted."""
    tool_counts: dict[str, int] = {}
    for msg in messages:
        for tool in _extract_tool_uses(msg):
            tool_counts[tool] = tool_counts.get(tool, 0) + 1
    return {"messages_processed": len(messages), "tool_counts": dict(sorted(tool_counts.items())),
            "memory_candidates": [], "idea_candidates": [], "dropped_replies": [], "dropped": [],
            "attended": False}


def mine_transcript_messages(messages: list, *, standing: "dict | None" = None) -> dict:
    """`mine_transcript` over messages already in hand.

    Split out for the episodic trace, which loads the same transcript to build
    its links and would otherwise read and parse the file a second time to
    list what the miner is not filing.

    A session with no operator turn mines nothing (task 192): a scheduled run
    or a headless prompt is nobody stating a preference. Every candidate the
    operator's side yields is checked against what the session already carried:
    its first request, and `standing` (`load_standing`'s sources, by name). A
    quote is listed in `dropped` with the source it quotes, not mined. The one
    exception is an idea remark in the first request: a session can open on an
    idea, so it is kept, marked `from_first_request`, for the night's judge
    (the operator's ruling of 2026-10-16).
    """
    if not has_operator_turn(messages):
        return _empty_mine(messages)
    # (category, slug) → Candidate. Dedupes repeated matches.
    seen_memory: dict[tuple[str, str], Candidate] = {}
    seen_ideas: dict[tuple, Candidate] = {}

    # Tool-use frequency tally for workflow mining
    tool_counts: dict[str, int] = {}
    # What the operator said to the agent rather than about the work: dropped
    # before the lanes, and listed here for the trace (`conversational_reply`).
    dropped_replies: list[dict] = []
    # A question, or a quote of what the session already carried: dropped from
    # a lane, and listed for the trace with the reason, once per excerpt.
    dropped: dict[tuple[str, str], dict] = {}
    first = fold(first_request_text(messages))
    sources = [(FIRST_REQUEST, first)] + [(label, fold(text)) for label, text in (standing or {}).items()]

    def origin_of(excerpt: str, *, skip_first: bool = False) -> "str | None":
        for label, folded in sources:
            if skip_first and label == FIRST_REQUEST:
                continue
            if quoted_in(excerpt, folded):
                return label
        return None

    def drop(rule: str, excerpt: str) -> None:
        key = (rule, excerpt)
        if key in dropped:
            dropped[key]["count"] += 1
        else:
            dropped[key] = {"rule": rule, "excerpt": " ".join(excerpt.split())[:200], "count": 1}

    # The last thing the assistant said in prose, for an idea remark's context.
    prior_said = ""

    for msg in messages:
        role = msg.get("type")
        text = _extract_text(msg)
        if role == "assistant":
            said = _prose(msg)
            if said:
                prior_said = said
        if not text:
            continue
        if role == "user":
            # Mine only what the operator plausibly said. The assistant side —
            # tool tallies and workflow candidates — is untouched by this.
            text = _operator_text(msg)
            if not text:
                continue
            reply = conversational_reply(text)
            if reply:
                dropped_replies.append({"rule": f"not filed: {reply}",
                                        "excerpt": " ".join(text.split())[:200], "count": 1})
                continue

        # ── Preferences + corrections + ideas only apply to user messages.
        # User intent is the signal; agent outputs are derivative.
        if role == "user":
            # HIGH-confidence preferences
            for match, rationale, excerpt, at in _scan_patterns(
                text, _PREFERENCE_PATTERNS, role=role
            ):
                sentence = _sentence_at(text, at)
                if is_question(sentence):
                    drop(QUESTION_RULE, excerpt)
                    continue
                origin = origin_of(sentence)
                if origin:
                    drop(f"not filed: quotes {origin}", excerpt)
                    continue
                slug = _slug_from_text(match)
                key = ("preferences", slug)
                if key in seen_memory:
                    seen_memory[key].occurrences += 1
                    seen_memory[key].excerpts.append(excerpt)
                else:
                    durable = bool(_DURABILITY_CUE.search(excerpt))
                    seen_memory[key] = Candidate(
                        category="preferences",
                        confidence=(
                            "HIGH" if durable and rationale != _BARE_ALWAYS_NEVER_RATIONALE
                            else "MEDIUM"
                        ),
                        slug=slug,
                        title=match.strip()[:80],
                        body=f"User stated: {excerpt}",
                        rationale=rationale + ("" if durable else " (no durability cue)"),
                        excerpts=[excerpt],
                    )

            # MEDIUM-confidence corrections
            for match, rationale, excerpt, at in _scan_patterns(
                text, _CORRECTION_PATTERNS, role=role
            ):
                sentence = _sentence_at(text, at)
                if is_question(sentence):
                    drop(QUESTION_RULE, excerpt)
                    continue
                origin = origin_of(sentence)
                if origin:
                    drop(f"not filed: quotes {origin}", excerpt)
                    continue
                slug = _slug_from_text(match)
                key = ("preferences", slug)
                if key in seen_memory:
                    seen_memory[key].occurrences += 1
                    seen_memory[key].excerpts.append(excerpt)
                else:
                    seen_memory[key] = Candidate(
                        category="preferences",
                        confidence="MEDIUM",
                        slug=slug,
                        title=f"Correction: {match.strip()[:60]}",
                        body=f"User corrected the agent: {excerpt}",
                        rationale=rationale,
                        excerpts=[excerpt],
                    )

            # Idea candidates. A standing rule is not an idea; the first
            # request is the night's to judge (the ruling of 2026-10-16).
            for match, rationale, excerpt, at in _scan_overlapping(text, _IDEA_PATTERNS):
                start, sentence, off = _sentence_placed(text, at)
                end = off + len(" ".join(match.split()))
                if end > len(sentence):
                    # The trigger ends its line ("Idea:"), the idea is on the
                    # next: the remark is the sentence the match runs on into,
                    # whole, so it carries the idea and is the remark any other
                    # trigger on that line makes. The trigger's line is context.
                    start, sentence, end = _sentence_placed(text, at + len(match.rstrip()) - 1)
                    off, end = 0, end + 1
                origin = origin_of(sentence, skip_first=True)
                if origin:
                    drop(f"not filed: quotes {origin}", excerpt)
                    continue
                # One remark per sentence of a message, or per window of a
                # run-on: two ideas in one message are two remarks, and a match
                # inside a remark already taken is that remark again. The slug
                # stays the window's, the key the retired lane filed by.
                slug = _slug_from_text(excerpt[:60])
                remark, lo, hi = idea_remark(sentence, off, end)
                # A message with no uuid is still its own message.
                uid = str(msg.get("uuid") or f"@{id(msg)}")
                words = fold(remark)
                key = next((k for k in seen_ideas if _same_remark(k, uid, start, off, end, words)),
                           (uid, start, lo, hi, words))
                if key in seen_ideas:
                    seen_ideas[key].occurrences += 1
                    seen_ideas[key].excerpts.append(excerpt)
                else:
                    seen_ideas[key] = Candidate(
                        category="idea",
                        confidence="MEDIUM",
                        slug=slug,
                        title=excerpt[:80],
                        body=excerpt,
                        rationale=rationale,
                        excerpts=[excerpt],
                        from_first_request=quoted_in(sentence, first),
                        remark=remark,
                        context=idea_context(prior_said, text, remark),
                        message_id=str(msg.get("uuid") or ""),
                    )

        # ── Fixes apply to both user + assistant messages (either side can
        # report a fix). Ruling 3 (miner-provenance): a fix is a cause
        # sentence and a remedy sentence, verbatim; a remedy cue inside a
        # status report with no cause near it is a fragment, not a fix.
        for cause, remedy, rationale in _fix_pairs(text):
            slug = _slug_from_text(remedy[:60])
            key = ("fix", slug)
            body = f"{cause} {remedy}" if cause != remedy else remedy
            origin = origin_of(remedy) if role == "user" else None
            if origin:
                drop(f"not filed: quotes {origin}", body)
                continue
            if key in seen_memory:
                seen_memory[key].occurrences += 1
                seen_memory[key].excerpts.append(body)
            else:
                seen_memory[key] = Candidate(
                    category="fix",
                    confidence="MEDIUM",
                    slug=slug,
                    title=f"Fix: {remedy[:70]}",
                    body=f"Fix observed: {body}",
                    rationale=rationale,
                    excerpts=[body],
                )

        # ── Workflow: tally tool usages from assistant turns.
        for tool in _extract_tool_uses(msg):
            tool_counts[tool] = tool_counts.get(tool, 0) + 1

    memory_candidates: list[Candidate] = list(seen_memory.values())
    idea_candidates: list[Candidate] = list(seen_ideas.values())

    # Ruling 2 (miner-provenance, 2026-09-04): the per-tool tally is
    # instrumentation, reported in the summary, never a memory candidate. The
    # "Workflow: Bash used 2592x" stubs it used to emit recorded a count, not a
    # procedure — 824 of them held 55% of the flat corpus and nothing ever
    # captured the sequence the body asked for.
    # ── Tri-modal demotion: MEDIUM-initial candidates with <3 occurrences
    # get demoted to LOW (a single-instance inference files at low filing
    # confidence, per locked design call B2.iii — which used to mean the
    # retired `_inbox/`, and since filing v2's write path means
    # `filing_confidence: low` at the note's own class directory).
    # HIGH candidates stay HIGH regardless of count
    # (explicit user signal trumps frequency).
    for c in memory_candidates:
        if c.confidence == "MEDIUM" and c.occurrences < _WORKFLOW_OCCURRENCE_THRESHOLD:
            c.confidence = "LOW"
    # For idea candidates, the bar is lower (2+ occurrences keeps MEDIUM;
    # ideas don't need 3 repetitions to be worth surfacing).
    for c in idea_candidates:
        if c.confidence == "MEDIUM" and c.occurrences < 2:
            c.confidence = "LOW"

    # Sort: HIGH first, then MEDIUM, then LOW; within tier, by occurrences desc.
    _confidence_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    memory_candidates.sort(
        key=lambda c: (_confidence_order.get(c.confidence, 99), -c.occurrences, c.slug)
    )
    idea_candidates.sort(
        key=lambda c: (_confidence_order.get(c.confidence, 99), -c.occurrences, c.slug)
    )

    return {
        "messages_processed": len(messages),
        "tool_counts": dict(sorted(tool_counts.items())),
        "memory_candidates": memory_candidates,
        "idea_candidates": idea_candidates,
        "dropped_replies": dropped_replies,
        "dropped": list(dropped.values()),
        "attended": True,
    }


# ── Routing ────────────────────────────────────────────────────────────────
#
#   HIGH → one card, `status: unfiled`, `why` empty. A durability cue the
#          operator typed, under the utterance ceiling, whatever the host says
#          about who sent it. `unfiled` because the miner is not a writer that
#          knows: it can see that a sentence was meant to last, not why it was
#          kept, and only a writer that knows may write a `why`. The nightly
#          pass judges it.
#   below → a line in the session's episodic trace, under `## Candidates`,
#          carrying the rule that fired, the excerpt and the count. Never a
#          note.
#
# What this replaces was a tri-modal ladder that filed MEDIUM and LOW as notes
# at low confidence. Enrichment read 283 of the resulting fragments and scored
# 85 of them at 0.2 or below; 572 of the 769 notes in the classes were that
# residue. A fragment does not become a memory by being rewritten. Keeping the
# line costs nothing and is the record of what a session said in passing —
# and the next session's model, or dreaming, can promote from a trace with a
# context that a nightly pass over one orphaned note never has.
#
# `--route-mode` / `MEMORY_REVIEW_MODE` are still accepted and no longer route
# anything: all three modes existed to decide what happened to a MEDIUM.

ROUTE_MODE_AUTO = "auto"
ROUTE_MODE_SILENT = "silent"
ROUTE_MODE_INTERACTIVE = "interactive"
_VALID_ROUTE_MODES = {ROUTE_MODE_AUTO, ROUTE_MODE_SILENT, ROUTE_MODE_INTERACTIVE}


def _resolve_route_mode(arg_mode: str | None) -> str:
    """Resolve routing mode: CLI arg → MEMORY_REVIEW_MODE env → default 'auto'."""
    if arg_mode:
        if arg_mode not in _VALID_ROUTE_MODES:
            raise ValueError(
                f"unknown route mode {arg_mode!r}: expected one of {_VALID_ROUTE_MODES}"
            )
        return arg_mode
    env_mode = os.environ.get("MEMORY_REVIEW_MODE", "").strip().lower()
    if env_mode in _VALID_ROUTE_MODES:
        return env_mode
    return ROUTE_MODE_AUTO


def _utcnow_iso() -> str:
    """Second-precision UTC timestamp, e.g. `2026-07-11T18:42:05+00:00`.

    A per-entry creation timestamp is what tells "existing backlog" from
    "captured after a given mechanism first ran" — the pre-existing
    1,565-note backlog never carried this field at all, so its mere
    presence is itself part of the signal (the rule the retired inbox
    triage engine read it by; see
    `_is_pre_existing_backlog`). Full ISO-8601 datetime, not `save.py`'s
    bare `created: YYYY-MM-DD` date convention — the cutover marker is a
    point in time, not a calendar day, so same-day precision matters here
    in a way it doesn't for `save_entry()`'s canonical entries.
    """
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# ── Capture dedup ──────────────────────────────────────────────────────────
# Returned in place of a Path when the candidate was already on disk, so nothing
# was written. The caller has to tell three outcomes apart — wrote, already
# there, failed — and a bare None could only ever carry two of them.
from volume_gate import VolumeCapRefused  # noqa: E402  (same skill dir)

ALREADY_CAPTURED = object()

# What this lane has filed, in the engine's state directory (task 186). A card
# the night or the operator removes is not filed again when a later pass reads
# the same conversation: the vault growth audit of 2026-10-03 found a mined
# reply the night had deleted on 09-16 filed again on 09-28 by a second pass
# over its transcript, because "already captured" only ever looked at what was
# still on disk. The key is the slug and the body's first line: a re-mine
# regenerates both, and two different captures that happen to slug alike are
# still two notes.
FILED_LEDGER = "reflect-filed.jsonl"


def filed_ledger_path() -> Path:
    return engine_state.engine_state_dir() / FILED_LEDGER


def filed_key(slug: str, body: str) -> str:
    """The ledger's key for a candidate, or for a card already on disk: its slug
    and a hash of its body's first non-empty line, whitespace collapsed."""
    first = next((l for l in (body or "").splitlines() if l.strip()), "")
    line = " ".join(first.split())
    return f"{slug}|{hashlib.sha256(line.encode('utf-8')).hexdigest()[:16]}"


def filed_keys(path: "Path | None" = None) -> set:
    """Every key the ledger records. A missing or unreadable ledger is empty."""
    out: set = set()
    try:
        with open(path or filed_ledger_path(), encoding="utf-8") as f:
            for line in f:
                try:
                    key = json.loads(line).get("key")
                except (json.JSONDecodeError, AttributeError):
                    continue
                if isinstance(key, str) and key:
                    out.add(key)
    except OSError:
        pass
    return out


def record_filed(key: str, session_id: "str | None", path: "Path | None" = None) -> None:
    """Append one key to the ledger. Best-effort: a ledger that cannot be
    written never stops a filing."""
    if not key:
        return
    p = path or filed_ledger_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps({"key": key, "session": session_id or "",
                                "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}) + "\n")
    except OSError:
        pass
# The volume gate shut the door (task 4): not a write, not a failure of this
# candidate — the day's cap is spent. Counted as `refused` so the transparency
# line says a flood was stopped rather than that filing broke.
VOLUME_REFUSED = object()


def _candidate_type(candidate: Candidate) -> str:
    """A candidate's contract type: reflect's category names are the legacy
    type register in the plural, and the engine's deprecations map carries
    the singular the rest of the way."""
    cat = (candidate.category or "").strip().lower()
    return _CATEGORY_TYPES.get(cat, cat.rstrip("s") if cat.endswith("s") else cat)


_CATEGORY_TYPES = {
    "preferences": "preference", "workflows": "workflow", "fixes": "fix",
    "facts": "fact", "ideas": "idea", "idea": "idea",
}

def _file_candidate(
    candidate: Candidate, vault: Path, *, source: str | None = None, corpus=None, search=None,
    stderr=sys.stderr, type_hint: str | None = None, extra: dict | None = None,
) -> "Path | object | None":
    """File a candidate through the write-time filing engine (filing-v2, the
    write path): type via the contract, class routing, the update relationship
    to the corpus — add / update / supersede / noop — and the confidence and
    provenance stamps. Returns the path written, `ALREADY_CAPTURED` for an exact
    twin (the note already home was reinforced), or None on failure.

    This replaced `_save_candidate_to_inbox` and `_save_candidate_canonical`:
    nothing writes to a staging directory any more. A MEDIUM or LOW candidate
    lands at its real destination carrying `filing_confidence`, which is the
    soft inbox the needs-review MOC reads. `source` (L1, ledger ruling 8) is
    a session tag, not a transport: a machine session's filings carry the
    `machine-session` tag so a bulk review can still find them."""
    try:
        import filing_engine  # type: ignore  (same skill dir)
    except ImportError as e:
        print(f"[reflect.route] cannot import filing_engine: {e}", file=stderr)
        return None
    try:
        decision = filing_engine.decide(
            vault, title=candidate.title, body=candidate.body, slug=candidate.slug,
            type_hint=type_hint or _candidate_type(candidate), confidence=candidate.confidence,
            source=filing_engine.transport(source), corpus=corpus, search=search,
        )
        if decision.op == "noop":
            filing_engine.apply(vault, decision, body=candidate.body)
            return ALREADY_CAPTURED  # type: ignore[return-value]
        tags = ["machine-session"] if source == "machine-session" else None
        return filing_engine.apply(vault, decision, body=candidate.body, tags=tags,
                                   title=candidate.title, corpus=corpus, extra=extra)
    except VolumeCapRefused as e:
        print(f"[reflect.route] {e}", file=stderr)
        return VOLUME_REFUSED  # type: ignore[return-value]
    except Exception as e:
        print(f"[reflect.route] could not file {candidate.slug} ({candidate.category}): {e}", file=stderr)
        return None


# L1 (ledger ruling 8): first-cut per-session inbox cap for machine-sourced
# reflection -- coordinator/worker sessions were burying the operator's own
# captures at hundreds/day, far above dreaming's weekly cap of 25. Untuned
# default; revisit once real machine-session inbox volume exists post-cap.
DEFAULT_MACHINE_SESSION_MAX_INBOX = 10


def _session_binding(transcript: Path, memory_root=None):
    """The binding of the session a transcript records (agentm-vault plan 09): the
    directory the transcript names, else this process's own, which is the
    session's when the Stop hook runs. The corpus batch passes none — a marker
    read today may name a different task than the one an old session worked."""
    import session_binding  # same skill dir
    return session_binding.for_transcript(transcript, fallback=Path.cwd(), memory_root=memory_root)


def route_candidates(
    memory_candidates: list[Candidate],
    idea_candidates: list[Candidate],
    *,
    vault: Path,
    mode: str = ROUTE_MODE_AUTO,
    source: str | None = None,
    session_id: str | None = None,
    max_inbox: int | None = None,
    binding=None,
    stdin=sys.stdin,
    stdout=sys.stdout,
    stderr=sys.stderr,
) -> dict:
    """Route mined candidates: HIGH files a card, everything below is a line
    in the session's trace.

    Args:
        memory_candidates: from `mine_transcript`'s memory_candidates list
        idea_candidates: ditto idea_candidates
        vault: MemoryVault root (where save.py writes)
        mode: accepted for the CLI's stable interface and no longer routes
            memory candidates — the three modes existed to decide what
            happened to a MEDIUM, and nothing below HIGH becomes a note in
            any of them.
        session_id: accepted for the CLI's stable interface. It fed the
            opinion lanes' `sessions:` field, and the lanes retired with the
            loop that read them.
        source: optional origin tag (e.g. "machine-session"). The contract's
            `source:` field carries the transport (a mined candidate arrived
            through a conversation, whoever was driving it), so a session tag
            becomes a tag on every entry this call files — a bulk-review pass
            can still batch a machine flood by origin (L1, ruling 8).
        max_inbox: accepted for the CLI's stable interface. It capped the
            low-confidence filings a machine session made, and ideas were the
            last of them; since task 192 nothing below HIGH is filed at session
            end, so it bounds nothing and `stats["capped"]` stays 0.
        binding: the session's `session_binding.Binding`. Every card this
            call files carries the bound `project` and `task`
            (agentm-vault plan 09); None stamps neither.

    Returns stats dict:
        {
            "auto_saved": N,       # HIGH candidates filed as unfiled cards
            "candidates": N,       # everything below HIGH — a trace line, no note
            "ideas_recorded": N,   # idea remarks, each a line in the trace's
                                   #   `## Ideas` for the night's judge (task 192)
            "ideas_filed": N,      # 0: ideas are no longer filed at session end
            "ideas_appended": N,   # 0: a repeat reaches its card at night
            "capped": N,           # 0: nothing below HIGH files, so nothing is capped
            "deduped": N,          # already on disk from an earlier pass over
                                   #   this transcript — skipped, not written
            "refused": N,          # the volume gate shut the door (daily cap)
            "errors": N,           # save errors (e.g. slug collision)
            "approved"/"rejected"/"skipped"/"filed_low"/"opinion_supplements":
                                   # kept at 0 so a reader of the transparency
                                   # line does not have to learn a new shape
                                   # in the same release the shape changed
        }
    """
    stats = {
        "auto_saved": 0, "approved": 0, "rejected": 0,
        "skipped": 0, "filed_low": 0, "ideas_filed": 0, "ideas_appended": 0, "ideas_recorded": 0,
        "capped": 0, "errors": 0,
        "opinion_supplements": 0, "deduped": 0, "refused": 0, "candidates": 0,
    }
    # One corpus index and one search per pass: every candidate is judged
    # against the notes already home plus the ones this pass just filed.
    try:
        import filing_engine  # type: ignore
        corpus = filing_engine.CorpusIndex(vault)
        search = filing_engine.default_search(vault)
    except Exception as e:  # the engine's own errors surface per candidate below
        print(f"[reflect.route] filing engine unavailable up front: {e}", file=stderr)
        corpus, search = None, None
    import session_binding  # same skill dir
    filed_before = filed_keys()

    def _file(c: Candidate, *, type_hint: "str | None" = None) -> "Path | object | None":
        # A candidate this lane filed before is not filed again, even when its
        # card has since been removed (task 186).
        key = filed_key(c.slug, c.body or c.title)
        if c.slug and key in filed_before:
            return ALREADY_CAPTURED
        # A convention or preference is a rule for every project, and carries
        # no project of its own (agentm-vault § Projects and tasks, amended
        # 2026-09-28).
        stamps = session_binding.stamps_for_type(binding, type_hint or _candidate_type(c)) if binding else {}
        saved = _file_candidate(c, vault, source=source, corpus=corpus, search=search, stderr=stderr,
                                type_hint=type_hint, extra=dict(stamps) or None)
        if c.slug and (saved is ALREADY_CAPTURED or (saved and saved is not VOLUME_REFUSED)):
            record_filed(key, session_id)
            filed_before.add(key)
        return saved

    def _file_counted(c: Candidate, key: str) -> None:
        saved = _file(c)
        if saved is VOLUME_REFUSED:
            stats["refused"] += 1
        elif saved is ALREADY_CAPTURED:
            stats["deduped"] += 1
        elif saved:
            stats[key] += 1
        else:
            stats["errors"] += 1

    if mode == ROUTE_MODE_INTERACTIVE:
        print(
            "[reflect.route] interactive mode has nothing to ask about: the miner "
            "files a card only for a HIGH candidate, and everything below it is a "
            "line in the session's trace. To keep one, capture it with a `why`.",
            file=stderr,
        )

    for c in memory_candidates:
        if c.confidence == "HIGH":
            _file_counted(c, "auto_saved")
            continue
        # Everything below HIGH stays a line in the session's trace and never
        # becomes a note, in every mode. Enrichment read 283 of these fragments
        # and scored 85 of them at 0.2 or below: a fragment does not become a
        # memory by being rewritten. The record of what was said in passing is
        # worth keeping and costs nothing — the next session's model, or
        # dreaming, can promote from the trace with a context a nightly pass
        # over a lone note never has. An operator who wants one kept has a
        # better door than approving a mined fragment: `memory_capture` with a
        # `why`, which files the card judged.
        stats["candidates"] += 1

    # Ideas are not filed at session end (task 192, #676). Each idea remark is a
    # line in the trace's `## Ideas`, with the conversation around it, and the
    # night's judge decides: steering, a repeat of an idea card, or a new idea
    # for the inbox. A match at session end could not tell "we should also add
    # X" said to steer the session from an idea worth keeping; the context does,
    # and judging context takes a model call this hook does not make.
    stats["ideas_recorded"] = len(idea_candidates)

    return stats


# ── Corpus mode (plan #7b task 2) ──────────────────────────────────────────
#
# Batched paced processing of historical Claude Code transcripts at
# ~/.claude/projects/*/<session>.jsonl. Single-transcript reflect logic
# (mine_transcript + route_candidates) stays unchanged; corpus mode wraps
# both in a paced loop with skip-resume state-file management.
#
# Locked design calls for this mode:
#   - Default behavior is DRY-RUN: first call counts sessions + estimates
#     candidate volume without writing entries. Operator re-runs with
#     --execute after seeing scope. Mitigates the "transcript backlog
#     produces thousands of inbox candidates" risk flagged in PLAN.md.
#   - State file lives at <vault>/_meta/transcript-reflection-state.json.
#     Schema (versioned): {schema_version: 1, sessions: {<session-id>:
#     {processed_at, message_count, memory_count, idea_count, status}}}.
#   - Sessions identified by transcript-file BASENAME (typically the
#     session UUID assigned by Claude Code). Resume = skip session IDs
#     already present in state file with status == "done".
#   - Atomic state-file writes via tempfile + rename so Ctrl-C mid-write
#     can't leave a half-written state file. State writes happen after
#     each session (not each batch) — finer-grained resume.
#   - MEDIUM-confidence candidates file at low confidence by default (auto
#     mode) since historical-pass volume makes interactive routing
#     impractical.
#     A low-confidence filing waits in the review queue
#     (`needs_review.py`) rather than in a staging directory.

_STATE_SCHEMA_VERSION = 1


def _resolve_projects_root(arg_path: str | None) -> Path:
    """Resolve transcript-projects root: arg → env → default ~/.claude/projects."""
    if arg_path:
        return Path(arg_path).expanduser()
    env = os.environ.get("MEMORY_TRANSCRIPT_ROOT", "").strip()
    if env:
        return Path(env).expanduser()
    return Path.home() / ".claude" / "projects"


# The prefix every enrichment `claude -p` call's temporary working directory
# carries (daemon/internal/enrich/model.go, scripts/alias_backfill.py). Claude
# Code names a transcript's project directory after its cwd, so the prefix
# survives into the directory name. scripts/health/recall_traffic.py skips the
# same marker for the same reason.
_NEUTRAL_CWD_MARKER = "agentm-neutral-cwd"


def _discover_transcripts(projects_root: Path) -> list[Path]:
    """Find every operator-session .jsonl transcript under projects_root.

    Excludes machine-generated transcripts that are not operator conversation:
    any path with a `subagents` component (subagent transcripts + nested
    workflow journals), any path with a `wf_*` component (workflow run dirs),
    and any `journal.jsonl` filename. Mining these as user statements is the
    R0.3 source of the HIGH-lane junk-slug pollution — a subagent prompt or a
    quoted design doc saying "always X" is not the operator stating a
    preference.

    Also excludes every project directory named for an `agentm-neutral-cwd-*`
    working directory. Those are enrichment calls — the daemon's, and
    `scripts/alias_backfill.py`'s — whose only user turn is a vault note
    wrapped in the enrichment prompt. Both pass `--no-session-persistence`
    from 2026-09-20; transcripts saved before then stay until Claude Code's
    retention sweep ages them out. The marker is matched below
    `projects_root` only, so a root that itself sits under such a directory
    still yields its own transcripts.

    Returns a sorted list of absolute paths. Deterministic ordering (by
    relative path) so batch boundaries are stable across runs.
    """
    if not projects_root.exists() or not projects_root.is_dir():
        return []
    found: list[Path] = []
    for p in projects_root.rglob("*.jsonl"):
        if not p.is_file():
            continue
        parts = p.parts
        if "subagents" in parts:
            continue
        if any(part.startswith("wf_") for part in parts):
            continue
        if p.name == "journal.jsonl":
            continue
        rel_dirs = p.relative_to(projects_root).parts[:-1]
        if any(_NEUTRAL_CWD_MARKER in part for part in rel_dirs):
            continue
        found.append(p.resolve())
    return sorted(found)


def _state_file_path(vault: Path) -> Path:
    del vault  # engine state left the vault (filing-v2 part 2a)
    return engine_state.engine_state_dir() / "transcript-reflection-state.json"


def load_state(vault: Path) -> dict:
    """Load resume state from disk. Returns empty initialized state if missing.

    State shape:
        {
            "schema_version": 1,
            "sessions": {
                "<session-id>": {
                    "processed_at": "<ISO8601>",
                    "message_count": int,
                    "memory_count": int,
                    "idea_count": int,
                    "status": "done" | "error",
                    "transcript_path": "<absolute path>"
                },
                ...
            }
        }
    """
    sf = _state_file_path(vault)
    if not sf.exists():
        return {"schema_version": _STATE_SCHEMA_VERSION, "sessions": {}}
    try:
        data = json.loads(sf.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        # Corrupted state file — start fresh rather than corrupt further.
        return {"schema_version": _STATE_SCHEMA_VERSION, "sessions": {}}
    if not isinstance(data, dict) or "sessions" not in data:
        return {"schema_version": _STATE_SCHEMA_VERSION, "sessions": {}}
    # Forward-compat: if a future schema bumps the version, we don't try to
    # interpret it. Treat unknown-future as "skip nothing" + warn.
    if data.get("schema_version", 0) != _STATE_SCHEMA_VERSION:
        return {"schema_version": _STATE_SCHEMA_VERSION, "sessions": {}}
    return data


def save_state(vault: Path, state: dict) -> None:
    """Atomically write state to disk via tempfile + rename.

    Ctrl-C mid-write can't leave a half-written state file because we write
    to a sibling tempfile first, fsync, then rename (rename is atomic on
    POSIX + acceptably-atomic on Windows for files on the same volume).
    """
    sf = _state_file_path(vault)
    sf.parent.mkdir(parents=True, exist_ok=True)
    tmp = sf.with_suffix(sf.suffix + ".tmp")
    payload = json.dumps(state, indent=2, sort_keys=True)
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, sf)


def _session_id_from_path(transcript_path: Path) -> str:
    """Extract a session ID from a transcript file path.

    For ~/.claude/projects/<repo-slug>/<session-uuid>.jsonl the session ID
    is the file stem. We also prefix the parent-dir name so sessions across
    different projects don't collide even if their UUIDs somehow matched.
    """
    return f"{transcript_path.parent.name}/{transcript_path.stem}"


def reflect_corpus(
    *,
    vault: Path,
    projects_root: Path,
    batch_size: int = 10,
    max_batches: int | None = None,
    dry_run: bool = True,
    reset: bool = False,
    route_mode: str = ROUTE_MODE_AUTO,
    stdout=sys.stdout,
    stderr=sys.stderr,
) -> dict:
    """Walk historical transcripts; mine + route in paced batches.

    Args:
        vault: MemoryVault root (where inbox + state file live).
        projects_root: where to find .jsonl transcripts (recursive).
        batch_size: sessions per batch (state-flushed each session, but
            batch summaries print every N sessions).
        max_batches: if set, stop after this many batches (operator scout
            mode). None = process all unseen sessions.
        dry_run: if True, count + estimate but don't write entries or
            update state. Default True for safety.
        reset: if True, ignore the existing state file (re-process everything).
        route_mode: route_candidates() mode; default 'auto' (MEDIUM → filed flagged).
        stdout, stderr: streams for output.

    Returns summary dict:
        {
            "dry_run": bool,
            "projects_root": str,
            "total_transcripts": int,
            "skipped_already_processed": int,
            "to_process": int,
            "processed_this_run": int,
            "candidates_estimated": int  (dry-run only),
            "candidates_written": int    (real-run only),
            "memory_filed_low": int,
            "memory_auto_saved": int,
            "ideas_filed": int,
            "errors": int,
            "batches": int,
        }
    """
    if not vault.exists() or not vault.is_dir():
        raise FileNotFoundError(
            f"vault path does not exist or is not a directory: {vault}"
        )

    transcripts = _discover_transcripts(projects_root)
    state = {"schema_version": _STATE_SCHEMA_VERSION, "sessions": {}} if reset else load_state(vault)
    already_done = {
        sid for sid, info in state["sessions"].items()
        if info.get("status") == "done"
    }

    to_process: list[Path] = []
    for t in transcripts:
        sid = _session_id_from_path(t)
        if sid not in already_done:
            to_process.append(t)

    summary = {
        "dry_run": dry_run,
        "projects_root": str(projects_root),
        "total_transcripts": len(transcripts),
        "skipped_already_processed": len(transcripts) - len(to_process),
        "to_process": len(to_process),
        "processed_this_run": 0,
        "candidates_estimated": 0,
        "candidates_written": 0,
        "memory_filed_low": 0,
        "memory_auto_saved": 0,
        "ideas_filed": 0,
        "errors": 0,
        "batches": 0,
    }

    if not to_process:
        print(
            f"[reflect.corpus] nothing to process: "
            f"{len(transcripts)} transcripts, all already in state file.",
            file=stderr,
        )
        return summary

    mode_label = "DRY-RUN" if dry_run else "EXECUTE"
    print(
        f"[reflect.corpus] {mode_label} mode | projects_root={projects_root} | "
        f"to_process={len(to_process)} sessions (of {len(transcripts)} total; "
        f"{summary['skipped_already_processed']} already in state)",
        file=stderr,
    )

    batch_idx = 0
    batch_processed = 0
    batch_mem_total = 0
    batch_idea_total = 0

    for t_idx, transcript in enumerate(to_process, start=1):
        sid = _session_id_from_path(transcript)
        try:
            messages = load_messages(transcript)
            result = {"transcript_path": str(transcript),
                      **mine_transcript_messages(messages, standing=load_standing(messages, vault))}
        except (FileNotFoundError, OSError) as e:
            print(f"[reflect.corpus] ERROR mining {sid}: {e}", file=stderr)
            summary["errors"] += 1
            if not dry_run:
                state["sessions"][sid] = {
                    "processed_at": _utcnow_iso(),
                    "message_count": 0,
                    "memory_count": 0,
                    "idea_count": 0,
                    "status": "error",
                    "transcript_path": str(transcript),
                    "error": str(e),
                }
                save_state(vault, state)
            continue

        mem_count = len(result["memory_candidates"])
        idea_count = len(result["idea_candidates"])
        batch_mem_total += mem_count
        batch_idea_total += idea_count
        summary["processed_this_run"] += 1
        batch_processed += 1

        if dry_run:
            summary["candidates_estimated"] += mem_count + idea_count
        else:
            stats = route_candidates(
                result["memory_candidates"],
                result["idea_candidates"],
                vault=vault,
                mode=route_mode,
                session_id=sid,
                stderr=stderr,
            )
            summary["memory_auto_saved"] += stats["auto_saved"]
            summary["memory_filed_low"] += stats["filed_low"]
            summary["ideas_filed"] += stats["ideas_filed"]
            summary["errors"] += stats["errors"]
            summary["candidates_written"] += (
                stats["auto_saved"] + stats["filed_low"] + stats["ideas_filed"]
            )
            state["sessions"][sid] = {
                "processed_at": _utcnow_iso(),
                "message_count": result["messages_processed"],
                "memory_count": mem_count,
                "idea_count": idea_count,
                "status": "done",
                "transcript_path": str(transcript),
            }
            save_state(vault, state)

        # Batch boundary (every `batch_size` sessions or at the end of to_process)
        is_batch_end = (
            batch_processed >= batch_size or t_idx == len(to_process)
        )
        if is_batch_end:
            batch_idx += 1
            summary["batches"] = batch_idx
            print(
                f"[reflect.corpus] Batch {batch_idx}"
                f"{f'/{max_batches}' if max_batches else ''}: "
                f"{batch_processed} session(s) | "
                f"~{batch_mem_total} memory + {batch_idea_total} idea candidates"
                f"{' (dry-run; not written)' if dry_run else ''}",
                file=stderr,
            )
            batch_processed = 0
            batch_mem_total = 0
            batch_idea_total = 0
            if max_batches is not None and batch_idx >= max_batches:
                print(
                    f"[reflect.corpus] reached --max-batches={max_batches}; "
                    f"halting. State preserved for resume.",
                    file=stderr,
                )
                break

    return summary


def _utcnow_iso() -> str:
    """UTC now in ISO 8601 (sub-second precision dropped for state-file readability)."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="memory-reflect",
        description=(
            "Mine a Claude Code session transcript for durable candidate "
            "entries. Emits one JSON record per line (pass='memory' for the "
            "3-category mine; pass='idea' for the idea-ledger mine). "
            "Plan #7a part 3 task 1 — mining only; wiring to /memory reflect "
            "+ Stop/idle hooks + tri-modal routing lands in tasks 2-7."
        ),
    )
    parser.add_argument(
        "transcript_path",
        help="path to a Claude Code session transcript JSONL "
             "(typically ~/.claude/projects/<repo>/<session-id>.jsonl)",
    )
    parser.add_argument(
        "--memory-only", action="store_true",
        help="emit only the 3-category memory candidates (skip idea pass)",
    )
    parser.add_argument(
        "--idea-only", action="store_true",
        help="emit only the idea candidates (skip memory pass)",
    )
    parser.add_argument(
        "--summary", action="store_true",
        help="prefix output with a 1-line summary "
             "(messages processed + candidate counts per pass)",
    )
    parser.add_argument(
        "--route", action="store_true",
        help="after mining, route candidates per tri-modal heuristic "
             "(HIGH → auto-save; MEDIUM → see --route-mode; LOW → filed flagged low). "
             "Requires --vault-path or MEMORY_ROOT env var.",
    )
    parser.add_argument(
        "--route-mode", choices=list(_VALID_ROUTE_MODES), default=None,
        help="MEDIUM-confidence routing: 'auto' (default; → filed flagged), "
             "'silent' (auto-save), or 'interactive' (prompt user via stdin; "
             "falls back to 'auto' if stdin isn't a TTY). "
             "Resolves from --route-mode flag → MEMORY_REVIEW_MODE env → 'auto'.",
    )
    parser.add_argument(
        "--vault-path",
        help="MemoryVault root (used when --route is set). Resolves from "
             "--vault-path → MEMORY_ROOT env. Required for --route.",
    )
    parser.add_argument(
        "--source", default=None,
        help="L1/ruling 8: origin tag written as a tag on every entry this run files — the "
             "frontmatter, e.g. 'machine-session'. Resolves from --source "
             "flag → AGENTM_SESSION_SOURCE env → unset (no tag).",
    )
    parser.add_argument(
        "--max-inbox", type=int, default=None,
        help="L1/ruling 8: cap total inbox writes this call (combined "
             "memory-inbox + idea-inbox). Only applied when --source (or "
             "AGENTM_SESSION_SOURCE) resolves to 'machine-session' and this "
             f"flag is unset defaults to {DEFAULT_MACHINE_SESSION_MAX_INBOX}; "
             "pass 0 or a negative number for no cap even in that case.",
    )
    return parser.parse_args(argv)


def _parse_corpus_args(argv: list[str]) -> argparse.Namespace:
    """Parse args for the corpus subcommand (plan #7b task 2)."""
    parser = argparse.ArgumentParser(
        prog="memory-reflect corpus",
        description=(
            "Walk historical Claude Code transcripts (~/.claude/projects/*/) "
            "and mine each via the single-transcript reflect pipeline. "
            "Batched + paced with state-file resume. Dry-run by default — "
            "first call counts sessions + estimates candidate volume; "
            "operator re-runs with --execute after seeing scope."
        ),
    )
    parser.add_argument(
        "--projects-root", default=None,
        help="root dir to walk for .jsonl transcripts "
             "(default: $MEMORY_TRANSCRIPT_ROOT or ~/.claude/projects)",
    )
    parser.add_argument(
        "--vault-path", default=None,
        help="MemoryVault root (default: $MEMORY_ROOT env var). "
             "Required — state file + inbox entries land here.",
    )
    parser.add_argument(
        "--batch-size", type=int, default=10,
        help="sessions per batch (state saved each session; batch summary "
             "printed every N sessions). Default 10.",
    )
    parser.add_argument(
        "--max-batches", type=int, default=None,
        help="stop after this many batches — scout mode. State preserved for "
             "resume. Default: process all unseen sessions.",
    )
    parser.add_argument(
        "--execute", action="store_true",
        help="actually write entries + update state (default: dry-run, "
             "estimates only). Pair with --reset to re-process everything.",
    )
    parser.add_argument(
        "--reset", action="store_true",
        help="ignore existing state file (re-process everything). Combine "
             "with --execute to actually re-write — otherwise the dry-run "
             "just re-counts.",
    )
    parser.add_argument(
        "--route-mode", choices=list(_VALID_ROUTE_MODES), default=None,
        help="MEDIUM-confidence routing mode. Default 'auto' (→ filed flagged) — "
             "appropriate for historical-pass volume.",
    )
    return parser.parse_args(argv)


def _main_corpus(argv: list[str]) -> int:
    """Entry point for the `reflect.py corpus ...` subcommand."""
    args = _parse_corpus_args(argv)
    # Resolve vault.
    vault_arg = args.vault_path
    if not vault_arg:
        vault_arg = (os.environ.get("MEMORY_ROOT") or os.environ.get("MEMORY_VAULT_PATH", "")).strip() or None
    if not vault_arg:
        print(
            "ERROR: corpus mode requires --vault-path or MEMORY_ROOT env var",
            file=sys.stderr,
        )
        return 1
    vault = Path(vault_arg).expanduser()
    if not vault.exists() or not vault.is_dir():
        print(
            f"ERROR: vault path does not exist or is not a directory: {vault}",
            file=sys.stderr,
        )
        return 1
    projects_root = _resolve_projects_root(args.projects_root)
    try:
        route_mode = _resolve_route_mode(args.route_mode)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    # --reset without --execute = dry-run re-count (harmless).
    summary = reflect_corpus(
        vault=vault,
        projects_root=projects_root,
        batch_size=args.batch_size,
        max_batches=args.max_batches,
        dry_run=not args.execute,
        reset=args.reset,
        route_mode=route_mode,
    )
    print(json.dumps(summary, indent=2))
    return 0 if summary["errors"] == 0 else 2


def main(argv: list[str] | None = None) -> int:
    argv = list(argv if argv is not None else sys.argv[1:])
    # Subcommand dispatch — corpus mode is a different shape from the
    # existing single-transcript mine + route path.
    if argv and argv[0] == "corpus":
        return _main_corpus(argv[1:])
    args = _parse_args(argv)
    transcript = Path(args.transcript_path).expanduser()
    try:
        messages = load_messages(transcript)
    except FileNotFoundError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    # What the session already carried, read once for the mine (task 192). The
    # always-load tier needs the memory root, which may be unset when not routing.
    memory_root = args.vault_path or (os.environ.get("MEMORY_ROOT") or os.environ.get("MEMORY_VAULT_PATH", "")).strip()
    standing = load_standing(messages, Path(memory_root).expanduser() if memory_root else None)
    result = {"transcript_path": str(transcript), **mine_transcript_messages(messages, standing=standing)}

    if args.summary:
        print(json.dumps({
            "pass": "summary",
            "transcript_path": result["transcript_path"],
            "messages_processed": result["messages_processed"],
            "memory_candidate_count": len(result["memory_candidates"]),
            "idea_candidate_count": len(result["idea_candidates"]),
        }))

    if not args.idea_only:
        for c in result["memory_candidates"]:
            print(json.dumps({"pass": "memory", **asdict(c)}))
    if not args.memory_only:
        for c in result["idea_candidates"]:
            print(json.dumps({"pass": "idea", **asdict(c)}))

    # ── Routing pass (plan #7a part 3 task 5) ──────────────────────────────
    if args.route:
        # Resolve vault path: arg → env → error.
        vault_arg = args.vault_path
        if not vault_arg:
            vault_arg = (os.environ.get("MEMORY_ROOT") or os.environ.get("MEMORY_VAULT_PATH", "")).strip() or None
        if not vault_arg:
            print(
                "ERROR: --route requires --vault-path or MEMORY_ROOT env var",
                file=sys.stderr,
            )
            return 1
        vault = Path(vault_arg).expanduser()
        if not vault.exists() or not vault.is_dir():
            print(f"ERROR: vault path does not exist or is not a directory: {vault}",
                  file=sys.stderr)
            return 1
        try:
            route_mode = _resolve_route_mode(args.route_mode)
        except ValueError as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
        # idea_only / memory_only filter the routing pass too — if the
        # operator only emitted one pass, only route that pass.
        memory_to_route = result["memory_candidates"] if not args.idea_only else []
        idea_to_route = result["idea_candidates"] if not args.memory_only else []
        # L1/ruling 8: source resolves --source → AGENTM_SESSION_SOURCE env
        # → unset. The cap only ever applies for source == "machine-session"
        # (an interactive operator session is never capped) — --max-inbox
        # defaults to DEFAULT_MACHINE_SESSION_MAX_INBOX in that case unless
        # explicitly overridden (0 or negative disables it even then).
        source = args.source or os.environ.get("AGENTM_SESSION_SOURCE", "").strip() or None
        max_inbox = args.max_inbox
        if source == "machine-session" and max_inbox is None:
            max_inbox = DEFAULT_MACHINE_SESSION_MAX_INBOX
        elif max_inbox is not None and max_inbox <= 0:
            max_inbox = None
        stats = route_candidates(
            memory_to_route, idea_to_route, vault=vault, mode=route_mode,
            source=source, session_id=_session_id_from_path(Path(args.transcript_path).expanduser()),
            max_inbox=max_inbox,
            binding=_session_binding(Path(args.transcript_path).expanduser(), memory_root=vault),
        )
        # Routing stats as a final JSON-Lines record on stdout (after the
        # candidate records). Operator scripts + hooks can parse this to
        # surface counts in transparency lines.
        print(json.dumps({
            "pass": "route",
            "route_mode": route_mode,
            **stats,
            # Replies to the agent the miner dropped before any lane; each is a
            # line in the session's trace (`conversational_reply`).
            "dropped_replies": len(result.get("dropped_replies") or []),
            # Questions and quotes of what the session already carried (task
            # 192), and whether anyone was at the session at all.
            "dropped": len(result.get("dropped") or []),
            "attended": bool(result.get("attended", True)),
        }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
