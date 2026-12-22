#!/usr/bin/env python3
# recall.py — MemoryVault read loop.
#
# Provides the recall operations invoked by:
#   - the SessionStart hook (subcommand: session-start; plan #7a part 2 task 1).
#   - the UserPromptSubmit hook (subcommand: prompt-submit; plan #7a part 2
#     task 2 ships the scaffold, task 3 wires the recall engine).
#   - the operator-facing `query` subcommand (manual lexical search; plan
#     #7a part 2 task 3). Future `/memory search` sub-command in the memory
#     skill will be a thin wrapper around this.
#
# Recall engine. This was a hybrid of a vector stream and a lexical one until
# the vector stack was removed (see `wiki/designs/agentm-rescope-week1-
# experiment.md`); what remains is lexical throughout:
#   1. Tokenize query.
#   2. BM25 corpus walk — per-entry score, filter `status: superseded`,
#      exclude `_archive/` and `_inbox/` by default (each independently
#      reopenable: --include-archive / --include-inbox).
#   3. Rank-normalize via RRF, apply altitude boost + lifecycle decay.
#   4. Dedup against caller-provided path set (always-load), return top-K.
#
# All steps degrade gracefully:
#   - Time budget exceeded → the walk is discarded rather than ranked partially.
#   - Vault path unresolvable → exit 0 with no output (never blocks hooks).
#
# Vault resolution chain (matches save.py):
#   1. --vault-path arg (highest priority; overrides env).
#   2. MEMORY_ROOT env var.
#   3. No fallback — return None (caller decides what to do).
#
# Hook-invocation graceful-skip contract:
#   - If MEMORY_ROOT unset OR vault doesn't exist → exit 0 with no
#     stdout; stderr "no vault configured" line is optional. The hook
#     never blocks session boot for missing config.
#   - If _always-load/ directory missing → exit 0 with "Loaded 0" line.
#   - If time budget exceeded mid-load → emit partial + warn + exit 0.

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

# Sibling modules live in this same scripts/ dir — sys.path-injected import so
# the recall engine can pull in shared helpers. Lazy imports inside functions so
# a missing optional dep doesn't break module-level load.
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import hook_delivery  # noqa: E402
import hook_output_cap  # noqa: E402
import recall_exclusion  # noqa: E402
import recall_session  # noqa: E402

# Hard time budgets per locked design call (plan #7a part 2):
#   SessionStart: 500ms
#   UserPromptSubmit: 600ms. It was 300ms until 2026-12-21. See DAEMON_BUDGET_MS
#   for what that cost: about a third of recalls were cut off and showed nothing.
SESSION_START_BUDGET_MS = 500
PROMPT_SUBMIT_BUDGET_MS = 600

# The standalone `query` CLI subcommand is an explicit, operator-initiated
# search, so it can afford a full corpus walk (~3.1s measured on an M-series
# Mac) where the two interactive hooks above cannot. This budget was sized for
# a cold sentence-transformers load instead, back when the subcommand was the
# one surface that could reach the vector index; the walk it now covers is the
# same order of magnitude, so the number stands on its own terms.
QUERY_CLI_BUDGET_MS = 10_000

# Stream admission (GH #92). A recall stream runs to completion or does not run
# at all; recall never emits a ranking derived from a partially-searched
# corpus. See `query()` for why partial is not merely "degraded" here.
#
# Measured cost that sets these numbers (M-series Mac, 1745-entry vault):
#   full BM25 corpus walk ....................... ~3050ms
# Default top-K per locked design call (plan #7a part 2 recall-loop).
DEFAULT_K = 5

# Prompts nobody typed. The UserPromptSubmit hook fires on every record the host
# submits, and a third of them are the host talking to itself: background jobs
# reporting `pass: 15 | skipping: 2`, slash-command envelopes, the boilerplate
# caveat wrapped around local command output. No vault note can be relevant to
# any of them, and the sufficiency autorater agrees — it scores 86.3% of
# machine-generated turns `n/a` ("not an information need") against 56.2% of
# human-typed ones.
#
# Tags, matched as an opening tag at the start of the prompt (see
# `_machine_prompt_marker` for why position, not presence, is the test).
# `local-command-caveat` is not one the brief named: it turned up in the traffic
# survey as 89 prompts that are byte-identical 245-character boilerplate with
# nothing after the closing tag, which is the same class as the rest.
_MACHINE_PROMPT_TAGS: tuple[str, ...] = (
    "task-notification",
    "system-reminder",
    "local-command-stdout",
    "local-command-caveat",
    "command-name",
    "command-message",
    "command-args",
)

# Machine markers that are plain text rather than a tag. This banner prefixes a
# `<task-notification>` instead of leading with it, so the tag rule alone would
# serve the 20 prompts carrying it. Matched as a leading literal for the same
# reason the tags are: a human discussing the banner writes it mid-sentence.
_MACHINE_PROMPT_LITERALS: tuple[str, ...] = (
    "[SYSTEM NOTIFICATION - NOT USER INPUT]",
)

# Default per-recall token budget (≈10% of a 200k Claude context).
# 0 = unlimited. Override via --token-budget CLI arg or RECALL_TOKEN_BUDGET env.
DEFAULT_TOKEN_BUDGET = 20_000

# A recall hit below its floor is not sent. The two engines score on different
# scales, so each has its own.
#
# A hybrid hit's score is a reciprocal-rank fusion of two arms, 1/(60+rank) each:
# 0.0328 is first in both arms, 0.0164 is first in one arm and absent from the
# other. The floor sits just under a lone first place, so a hit that neither arm
# put first and the other did not also rank is dropped. A lexical hit's score is
# a raw BM25 value, where the 5th percentile of 855 observed injections was 0.3
# and the 25th 5.0; 2.0 drops the bottom tail that matched on one stray term.
# Both are set from the observed distribution and not yet tuned against recall
# sufficiency; `RECALL_SCORE_FLOOR_SCALE` (a multiplier, 0 turns the floor off)
# is the one knob for that.
SCORE_FLOOR_HYBRID = 0.0160
SCORE_FLOOR_LEXICAL = 2.0
# A vault with fewer notes than this has no lexical floor. BM25 weighs a word by
# how rare it is: ln((N - n + 0.5) / (n + 0.5)) for a word in n of N notes, and
# SQLite clamps anything at or under zero to 1e-6. In a vault of one or two
# notes every word is in half of them or more, so every word score is near zero
# and the floor dropped every match (issue 1051). A word found once in a single
# note's body scores about that weight, which first reaches 2.0 at about 12
# notes; 25 leaves room for longer notes. The hybrid floor ranks, not scores, so
# it does not depend on the vault's size and stays.
SMALL_VAULT_NOTES = 25
SUMMARY_MAX_CHARS = 200
_POINTER_READ_CHARS = 8192

# --- daemon fast path --------------------------------------------------------
# `agentmd` (the Go memory daemon) answers a search off a maintained index in
# ~12ms including process startup, against ~3170ms for this module's own corpus
# walk over the same vault. The prompt hook has 600ms (300ms until 2026-12-21),
# so on a daemon-backed machine the daemon is the only engine that can
# finish inside one — the in-process engine returned nothing at all on every
# prompt, because a partial corpus walk is discarded rather than ranked (GH #92).
#
# Shelling out is deliberate, not laziness: recall.py is a vendored standalone
# surface, and check-one-way-imports' lc8-bridge rule forbids it from importing
# harness_memory back. A subprocess keeps it dependency-free, and the 12ms
# measurement already includes the spawn.
DAEMON_BIN = "agentmd"

# Hook cutover (hybrid-retrieval plan, task 5): the daemon call that used to
# rely on `-mode`'s default (`and`, 10.9% R@5) now asks explicitly for the
# arm the ladder measured at 75.0% — lexical fusion plus a dense-vector arm,
# fused by reciprocal rank. `-lex3` (task 4, refuted) stays off; nothing here
# ever passes it. One place to flip back to "and" if the installed rule ever
# needs reverting.
DAEMON_SEARCH_MODE = "hybrid"
# What Go's flag package says to a binary built before `-project` existed.
_FLAG_UNKNOWN_PROJECT = "flag provided but not defined: -project"
_FLAG_UNKNOWN_CWD = "flag provided but not defined: -cwd"

# The Go index's own words for "the dense arm was asked for but had nothing to
# embed with" (daemon/internal/index/search.go, searchHybrid) — matched so a
# degrade is reported honestly (daemon-lexical, not daemon-hybrid) rather than
# claimed. Substring, not equality: the note can be joined with others.
_DAEMON_HYBRID_DEGRADE_MARK = "no query vector was available"

# Most of the 600ms goes to the daemon, and the split is deliberately lopsided.
#
# The fallback's value is almost entirely in the daemon-is-absent case, and that
# case costs nothing to detect: a missing binary raises FileNotFoundError in
# about 2ms, leaving the in-process engine essentially its whole budget. The
# case this number actually governs is daemon-installed-but-slow, and there the
# fallback cannot help — a corpus walk needs ~3170ms on this vault, so whatever
# is left after a daemon timeout is nowhere near enough. Cutting the daemon off
# early to hand 150ms to an engine that needs 3170ms produces exactly what this
# change exists to fix: no results, slower.
#
# 500ms, raised from 250ms on 2026-12-21. 250ms had been sized against 18
# short prompts on an idle machine (worst case 153ms). Real traffic is neither.
# The dense arm embeds the whole prompt, so a 7,400-character scheduled prompt
# took about 280ms by itself, and two sessions asking at once pushed an ordinary
# one past the wall. From 2026-11-27 to 2026-12-20, 900 of 2,892 recalls got no
# answer from the daemon; of the 1,700 that did and left a timing line, 272 took
# 225-250ms and almost none longer, which is what a cut-off tail looks like.
# With no limit, four long prompts asked at once all answered inside 489ms.
DAEMON_BUDGET_MS = 500

# How much of the daemon's budget is kept back for the lexical arm. The rest is
# the dense arm's: `-embed-budget-ms` tells the daemon how long the query vector
# may take, and when it is late the search answers from the words alone (see
# `_DAEMON_VECTOR_LATE_MARK`). A late vector used to mean no answer at all.
# The lexical arm alone, process start included, measured 60-97ms here, so
# 200ms leaves it twice that.
DAEMON_WORD_RESERVE_MS = 200
# What Go's flag package says to a binary built before the flag existed.
_FLAG_UNKNOWN_EMBED_BUDGET = "flag provided but not defined: -embed-budget-ms"
# The daemon's words for "the vector missed its budget" (noteVectorLate in
# daemon/cmd/agentmd/main.go). It rides with `_DAEMON_HYBRID_DEGRADE_MARK`,
# which says the answer is lexical; this says why.
_DAEMON_VECTOR_LATE_MARK = "was not ready within"

# Why the daemon gave no answer, as the recall ledger records it. Codes, never
# the reason's own words: a reason can quote a stderr line, and that file's
# contract is a hashed query and no raw text.
NO_ANSWER_NO_TERMS = "no_terms"            # nothing to search for ("yes", "ok")
NO_ANSWER_TIMEOUT = "timeout"              # the daemon was cut off
NO_ANSWER_NOT_INSTALLED = "not_installed"  # no agentmd on PATH
NO_ANSWER_BUDGET_SPENT = "budget_spent"    # no time left to ask it
NO_ANSWER_FAILED = "failed"                # it ran and did not answer

# The daemon ranks the whole vault and knows none of recall's hygiene rules
# (_dream-staging/, _inbox/, _archive/, superseded, memory-root scope), so ask
# for more than k and filter down.
#
# Over-fetching is not free — measured across 15 realistic prompts, p90 went
# 49ms (k=5) → 58ms (k=10) → 66ms (k=15), with worst cases 58ms → 134ms → 218ms.
# 2x is where the curve is still cheap and the yield is worth it: asking for k
# alone left 5 of those 15 prompts with fewer than k admissible hits after
# filtering, and 2x cuts that to 3 while staying inside the daemon's budget.
DAEMON_OVERFETCH = 2

# A prompt is not a query, and handing the daemon the raw one is both slow and
# worse. Measured: "what did we decide about the vault git transport?" takes
# 578ms and ranks a stale audit-findings file first; its extracted terms take
# 138ms and rank the vault-git design first. A 16-word prompt takes 2150ms —
# seven times the entire hook budget — because BM25 scores every document any
# common word appears in, and "what/did/we/about/the" appear in all of them.
#
# So the daemon is asked with content words only, capped. The cap is a guard
# against a pathological prompt rather than the main lever: latency tracks how
# common the terms are, not how many there are.
DAEMON_QUERY_TERM_CAP = 6

# Function words plus the conversational filler this corpus never uses as
# content. Deliberately excludes domain verbs that look like filler but are not
# ("run the gates", "fix the CI gate", "add a test", "update the changelog").
# `_tokenize` below stays stopword-free on purpose: it feeds the in-process BM25,
# whose scoring is tuned around that, and this list is a daemon-query concern.
_DAEMON_STOPWORDS = frozenset("""
a an the and or but if then than that this these those of to in on at by for
with from as is are was were be been being it its am
what which who whom whose when where why how do does did doing done
can could should would will shall may might must
i me my we us our you your he she they them their there here
about into over under again more most some any all no not
just really very please lets let tell show give got make made need want
know think say said now also still even only
last week today yesterday tomorrow
""".split())

# Which slice of the daemon's index ordinary recall may surface.
#
#   memory-root (default) — only notes under the resolved vault (the agent's
#       own tree, `plugins.obsidian-vault.memory_root`). This is the corpus the
#       Python engine searched, and the one agentm-rescope-topology.md's
#       2026-08-10 `memory_root` amendment settled on after the operator's
#       Church/Home/Tech/Other notes "silently entered the agent's retrieval
#       corpus" and were deliberately taken back out.
#   vault — everything the daemon indexes, personal folders included.
#
# Measured before choosing the default (20 prompts, top-5 each): technical
# queries leak nothing, but generic ones a dev session really does type —
# "what should I work on next", "the plan for this week" — pull Church notes
# into context at 13% of results overall. The daemon's rank penalty down-weights
# the unfiled landfill; it does not separate the operator's life from his work.
DAEMON_SCOPE_ENV = "RECALL_DAEMON_SCOPE"
# Flipped to `vault` (filing-contract part 3): the boundary is replaced by rank
# dampening. The leak that motivated `memory-root` was real — 13% of top-5 across
# 20 prompts fell outside `agent/`, and "what should I work on next" returned two
# Church notes — but it cured the leak by amputation, and an invisible space is
# how this vault lost 9,786 notes once already. The daemon now demotes a dampened
# space instead of recall hiding it, so a strong distinctive match still surfaces
# and a weak semantic neighbour does not. `RECALL_DAEMON_SCOPE=memory-root` is
# still the way back.
DAEMON_SCOPE_DEFAULT = "vault"

# V6-3 (PLAN-wave-e-v6-index task 5): Reciprocal Rank Fusion replaces the
# weighted-sum merge above as the live ranking formula. RRF combines ranked
# lists without needing their raw scores to be on comparable scales — each
# stream contributes 1/(RRF_K + rank) per entry (rank is 1-indexed), summed
# across streams. k=60 is the literature default (Cormack et al. 2009);
# kept as a named, tunable constant rather than inlined.
RRF_K = 60

# Tencent abstraction-altitude (memory-os-architecture-scan.md): query the
# abstracted layer first, drill to raw on demand. Realized here as a rank
# boost for anchor-file entries (_index/_summary — the existing MOC
# convention vault_lint.py already recognizes as _ANCHOR_SLUGS), not a
# separate query phase — a lighter but faithful reading of "prefer the
# abstracted layer" for a single-pass ranked-merge architecture.
_ALTITUDE_ANCHOR_SLUGS = frozenset({"_index", "_summary"})
# Deliberately tiny relative to a real RRF score gap (~1/61 - 1/62 ~= 2.7e-4
# between adjacent top ranks): this must only break near-exact ties in favor
# of the abstracted layer, never override a genuine relevance difference —
# an earlier draft set this to 1/RRF_K (~0.0167) and it drowned out real
# signal outright (any anchor file with one incidental keyword match
# rocketed to #1 regardless of true relevance; caught by this task's own
# eval, scripts/health/eval_v6_retrieval.py, before it shipped).
_ALTITUDE_BOOST = 1e-6

# BM25 (Robertson/Sparck Jones) parameters — literature defaults.
BM25_K1 = 1.5
BM25_B = 0.75

# Suffix list for a deterministic, zero-dependency stemmer (not a full
# Porter stemmer — a bounded, explicit suffix-strip list per FABLE's
# "BM25 (+ stemming/synonyms)" ask). Longest suffixes first so "ies" strips
# before "es"/"s" would partially match it. Synonym expansion is an
# explicit, honest v0 gap — no synonym set exists yet to ground one in;
# fabricating a list blind would be worse than not having one.
_STEM_SUFFIXES = ("ing", "edly", "ed", "ies", "es", "ly", "s")
_STEM_MIN_STEM_LEN = 3


# Filing states recall never serves. `superseded` has a successor that
# answers instead. The rest are the staging states: since filing v2 the
# ingest sweep stages a link candidate in place at its class directory, so
# what used to be a path exclusion — `_inbox/` — is a status read.
#
# `unfiled` is deliberately not here. It is the contract's default for any
# unattended capture — the daemon's own captures included, hundreds of notes
# the enrichment pass types later — and the daemon serves them with a rank
# penalty rather than a wall. Excluding them here would silently shrink the
# searched corpus against the indexed one (the retrieval gate's canary is one
# such note, and it fired). A low-confidence capture is a ranking matter, not
# a visibility one.
_UNSERVED_STATUSES = frozenset({"superseded", "inbox", "ingest_staged", "ingest_duplicate"})

# The lifecycle axis (filing v2 part 6): `superseded` never competes with its
# successor, and `archived` has left everyday search — on disk, in the index,
# and back for the explicit archive query (`include_archive`, `--include-archive`
# on the CLI, `-include-archived` on the daemon). `dormant` is a ranking matter,
# not a visibility one: it is demoted below its active twin here and in the
# daemon, never walled. `pinned` and `active` are served untouched.
_UNSERVED_LIFECYCLES = frozenset({"superseded", "archived"})
# The daemon's class weight for a dormant note (note.Weights[ClassDormant]) —
# and for an archived one the explicit archive query brought back (present,
# demoted, never restored to parity) — applied here so the in-process arm and
# the daemon agree on the ordering. The daemon's own sweep found strength is
# not the knob — every weight at or below 0.6 ranks the same — so this is not
# a tuning surface either.
_LIFECYCLE_DEMOTION = 0.30
_DEMOTED_LIFECYCLES = frozenset({"dormant", "archived", "superseded"})

# The filing axis, as the daemon ranks it (`note.Weights[ClassStatus]`). An
# unattended capture is served — excluding it would shrink the searched corpus
# against the indexed one — but it is not the equal of a filed memory, and
# until now the Python arm was the only place it ranked as one. `inbox` and a
# `status: superseded` note are walled above rather than demoted, so the two
# states this reaches are the ones recall actually serves.
_STATUS_DEMOTION = 0.60
_DEMOTED_STATUSES = frozenset({"unfiled", "expired"})
# The session's project (agentm-vault plan 09). When the session is bound, a card
# whose `project:` names another project, or none, takes this weight, so the
# session's own cards lift 1.25x against an equal card. Mirrors the daemon's
# note.ProjectMismatch; a lift is spelled as a dampening because nothing here
# multiplies above 1.0.
_PROJECT_MISMATCH = 0.80

# The spaces the contract asks to stay quiet on an ordinary question, as the
# daemon ranks them (`note.Weights[ClassSpace]`). This arm had no space
# dampening at all: `personal/` ranked at full weight here and at x0.30 in the
# daemon, so the same question answered differently depending on which arm was
# up. Which areas is the contract's (`dampened_spaces`); the strength is not a
# knob, for the reason the daemon's own sweep found — every weight at or below
# 0.6 ranks identically.
_SPACE_DEMOTION = 0.30

# Finished work, by its path: `archive`, `_archive` or `completed` as a
# directory anywhere above the file (`note.ArchiveSegments` in the Go arm). One
# class for the three names, on the design's ruling — the memory archive holds
# what has been retired from use and a project's `completed/` holds finished
# work that is still true, two words for two meanings and one ranker rule.
#
# Earned once however many of those directories a path passes through: archival
# twice over is not twice as finished, and compounding the multiplier would put
# a note under the floor of the decay curve for a folder name appearing twice.
#
# 0.95, not the 0.30 the other demoted classes share. Finished work is the one
# demoted class whose notes are routinely the right answer: asked directly about
# a finished design, the note under `completed/` is the answer, and at 0.30 it
# ranked 16th to 137th (R@5 0.015 on the v6 set) while at 0.95 it ranks with live
# work (R@5 0.803). At parity (1.0) the same questions rank well, but live-work
# gold questions lose hits to finished notes (4 of 30 against 6 of 30), so 0.95
# is the setting that finds finished work when it is clearly the best match and
# lets a live note win a close call. The sweep is in the Vault design's
# amendment log (task 236); the Go arm's `ClassArchiveClass` must equal it
# (scripts/test_archive_demotion_parity.py).
_ARCHIVE_DEMOTION = 0.95
ARCHIVE_SEGMENTS = ("archive", "_archive", "completed")

# A source whose lesson has been written: `consolidated_into` names the
# crystallized note the weekly phase built from it. The sources that taught a
# lesson must not crowd the lesson out of recall, so they drop to the same 0.30
# a demotion to `dormant` gives, among candidates that also hold one of their
# lessons (task 182 step 3). Where no lesson answers, the card keeps its rank:
# a query naming the specific case still reaches it, and the lesson's
# `consolidated_from` links resolve.
_CONSOLIDATED_DEMOTION = 0.30


_STAMP_LINK = re.compile(r"\[\[([^\]|]+)")


def _stamp_lessons(fm: dict) -> list:
    """The lesson stems a card's `consolidated_into` names: one link, or a list
    of them when several lessons rest on the card (task 182)."""
    value = fm.get("consolidated_into")
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(v) for v in value)
    return [m.strip().removesuffix(".md").rsplit("/", 1)[-1]
            for m in _STAMP_LINK.findall(str(value or ""))]


def _stamp_demotion(fm: dict, present_lessons=None) -> float:
    """What a note's `consolidated_into` stamp costs it: 0.30, or 1.0 when it
    carries none.

    A named function rather than two lines inside the ranking loop, because
    this number has to equal the daemon's `ClassConsolidated` and a number that
    can only be read by running a query is one nothing can hold to that.

    `present_lessons` is the stems of the lessons among the candidates being
    ranked. Given it, the 0.30 applies only when one of the card's lessons is
    there (task 182 step 3, the operator's ruling of 2026-10-01): the card must
    not crowd its lesson out, and where no lesson answers, the demotion only
    buries the note that does. None keeps the unconditional demotion.

    An empty value is not a stamp. A writer mid-edit leaves the key with
    nothing after it, and sinking a card because something started to write and
    stopped is the wrong direction to fail in.
    """
    value = fm.get("consolidated_into")
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(v) for v in value)
    if not str(value or "").strip():
        return 1.0
    if present_lessons is not None and not (set(_stamp_lessons(fm)) & set(present_lessons)):
        return 1.0
    return _CONSOLIDATED_DEMOTION


def in_archive_class(rel: str) -> bool:
    """Whether a vault-relative path sits under one of ARCHIVE_SEGMENTS.

    Directories only: a file that happens to carry a segment's name earns
    nothing, so `research/completed-work.md` is a note about finished work
    rather than a finished note.
    """
    parts = [p for p in str(rel).replace("\\", "/").split("/") if p]
    return any(seg.lower() in ARCHIVE_SEGMENTS for seg in parts[:-1])


def _status_of(fm: dict) -> str:
    return str(fm.get("status") or "").strip().strip("'\"").lower()


def _project_of(fm: dict) -> str:
    return str(fm.get("project") or "").strip().strip("'\"").lower()


def _lifecycle_of(fm: dict) -> str:
    return str(fm.get("lifecycle") or "").strip().strip("'\"").lower()


def _unserved(fm: dict, *, include_archive: bool = False) -> bool:
    """Whether recall leaves this note out: a staging or retired `status`, or
    a `lifecycle` that has left everyday search — `archived` and `superseded`
    alike, unless the caller asked for the archive by name, in which case both
    come back demoted (PLAN-superseded-vocabulary: one effect for one
    relation). One reading, shared by both in-process arms and the daemon path."""
    if fm.get("status") in _UNSERVED_STATUSES:
        return True
    if canary_hidden(fm):
        return True
    return _lifecycle_of(fm) in _UNSERVED_LIFECYCLES and not include_archive


# The canary's test card (task 212) carries `instrument: canary` and its night's
# token as `canary:`. Recall serves it only to the canary's own ask, which names
# the token in this variable; every other session is never handed it. Set to
# anything at all, the variable also makes the process a measurement
# (`canary_asking`): the canary's check that an ordinary session is not handed
# the card sets it to a word no card carries.
CANARY_INSTRUMENT = "canary"
CANARY_ASK_ENV = "AGENTM_CANARY_ASK"


def canary_hidden(fm: dict) -> bool:
    """Whether this is a canary card the asking process may not see."""
    if str(fm.get("instrument") or "").strip() != CANARY_INSTRUMENT:
        return False
    token = str(fm.get("canary") or "").strip()
    return not token or os.environ.get(CANARY_ASK_ENV, "").strip() != token


def canary_asking() -> bool:
    """Whether this process is the canary's ask. It is a measurement, not a
    recall: the daemon is asked as one (`-surface measure`, no clock moves),
    and nothing is recorded, so a nightly test question never warms a real
    note, fills the ledger or counts as a delivery."""
    return bool(os.environ.get(CANARY_ASK_ENV, "").strip())


def _stem(token: str) -> str:
    for suffix in _STEM_SUFFIXES:
        if token.endswith(suffix) and len(token) - len(suffix) >= _STEM_MIN_STEM_LEN:
            return token[: -len(suffix)]
    return token

# The always-load tier is `standards/` at the vault root (memory-root trims,
# plan 05); vault_layout.always_load_dirs() resolves it, and the retired pen
# `memory/_always-load/` behind it while that still holds anything.

# Filing-v2 2b: the project space is the vault-root `projects/`, a SIBLING of
# the memory root recall is handed. Its notes are corpus: the walk reaches
# them through a backend rooted one level up, their keys are vault-root-
# relative ("projects/<slug>/…"), and reads route through whichever backend
# owns the path.
_ROOT_PROJECTS_DIRNAME = "projects"


def _vault_rel(path: Path, vault: Path) -> str:
    """Entry key, always memory-root-relative: a root-space note keys as
    `../projects/<slug>/…` — joinable onto the vault like every other key,
    and the same form `space("projects")` names."""
    try:
        return path.relative_to(vault).as_posix()
    except ValueError:
        return os.path.relpath(path, vault).replace(os.sep, "/")


def _vault_root_rel(key: str, vault) -> str:
    """A recall key rendered as a path from the **vault root**.

    Entry keys in this module are memory-root-relative, and a root-space note
    keys as `../projects/…`. The contract's area rules — `dampened_spaces`,
    `recall_exempt_areas` — are written from the vault root, because that is
    where `personal/` and `agent/diagnostics` are legible. Comparing one to the
    other without this is the vault-root/memory-root confusion that has silently
    matched nothing twice in this codebase already.

    A flat vault is both roots at once, and the two spellings then agree.
    """
    import vault_layout  # noqa: E402 — lazy, mirrors this module's other cross-file imports

    vault = Path(vault)
    try:
        root = vault_layout.vault_root_candidates(vault)[0]
    except Exception:
        root = vault
    try:
        return (vault / key).resolve().relative_to(Path(root).resolve()).as_posix()
    except (ValueError, OSError):
        # Outside the vault root entirely, or unresolvable. Return the key as
        # it stands: no area rule will match it, which is the safe reading for
        # a dampen and the reason the wall is checked on the absolute path too.
        return str(key).replace("\\", "/")


def _always_load_areas() -> list:
    """The contract's `always_load_areas`, read once per call site.

    Separate from `_contract_areas` rather than a third element of it, because
    the two are asked at different moments. The wall and the dampen are asked on
    the walk, before a file is read; this is asked on the ranked result, after
    the corpus has answered — the files stay indexed on purpose so a search by
    name still finds them.
    """
    import storage_rules  # noqa: E402 — lazy, mirrors this module's other cross-file imports

    try:
        return storage_rules.rules().always_load_areas()
    except Exception:
        # Fails open: the cost of missing this list is a duplicate in the
        # window, not a leak. The wall above it fails closed for the opposite
        # reason.
        return list(storage_rules._FALLBACK_ALWAYS_LOAD_AREAS)


def _in_always_load_area(key: str, vault, areas) -> bool:
    """Whether a recall key names a path the loader already read whole.

    Keys arrive memory-root-relative (`../standards/x.md` for a vault-root
    file), so they are resolved against the vault root the same way the dampen
    resolves its areas — `_vault_root_rel` is the one place that translation
    lives, and a second copy of it here is how the two bases got out of step
    four times in plan 11.
    """
    if not areas:
        return False
    import storage_rules  # noqa: E402

    return storage_rules.in_always_load_set(_vault_root_rel(key, vault), areas)


# Which surface a recall was served on, for the ledger's `surface:` field
# (agentm-vault § Surfaces). The Go side has the same vocabulary in
# `note/surface.go`; these are the two arms Python owns. A name, not a literal
# at the call site, because the scorecard groups on these strings and a typo
# would read as a new surface rather than as a mistake.
SURFACE_SESSION_START = "session-start"
SURFACE_PROMPT_SUBMIT = "prompt-submit"
# `/memory search` is a person at a terminal reading their memory, so it is a
# genuine recall and moves the clock — the same as `agentmd search` by hand.
# Named here for the ledger's vocabulary; the daemon applies it as its own
# default, so nothing has to pass it.
SURFACE_CLI = "cli"

# The record kind a session trace carries. One constant, because the two arms
# and the tests all have to mean the same string.
SESSION_TRACE_KIND = "session-trace"

# How far into a file to look for its `kind:`. Counted in lines, not
# characters, and generously: a trace's `kind:` is on line three, but the
# `touched:` list two lines below it is a single line running to a thousand
# characters and more. A character cap large enough for that is a guess about
# the widest line in the corpus; a line cap is a statement about frontmatter.
_KIND_PROBE_LINES = 60


def prompt_admits_traces(prompt: str) -> bool:
    """Whether a session trace may be served for this prompt.

    A trace is the handoff record of a session — what was asked and what
    happened. It answers a time question well and almost nothing else, and it
    is the best lexical match in the corpus for a prompt that was itself
    pasted into a session, which is how one brief came back five times in its
    own first recall, one copy per session that had pasted it.

    So the rule is the one the design names: a trace is admitted when the
    prompt carries a temporal bound, and dropped before the five are chosen
    otherwise. Reusing `_extract_temporal_bound` rather than writing a second
    "is this a time question" test — it already draws exactly this line, and
    two heuristics for one question drift.

    Note what this deliberately does *not* admit: "when did I decide X" bounds
    nothing. The extractor abstains on every "when did I…" shape because those
    ask for a date rather than supply one, and a trace is not the answer to
    them either — the note that records the decision is.

    Traces stay indexed and `memory_search` still returns them when asked.
    This is the prompt hook's rule about what it injects unasked, not a wall.
    """
    return _extract_temporal_bound(prompt) is not None


def _is_session_trace(path: Path) -> bool:
    """Whether a note's `kind:` is `session-trace`, from a bounded head read.

    Read rather than inferred from the path: `episodic/` holds traces and other
    things, and a rule that dropped a whole class directory would be a different
    and much larger change than the one the design asked for.

    Scanned line by line rather than parsed out of a clipped head, because the
    first thing this was tried against on the live corpus defeated the clipped
    version: a trace's `touched:` list is one line of a thousand-odd characters,
    so a 512-character read ended inside the frontmatter, the closing `---`
    never arrived, `_parse_frontmatter` correctly returned nothing, and every
    real trace read as not-a-trace. The unit fixtures had short frontmatter and
    passed throughout.

    Lazy iteration, so the cost is the frontmatter rather than the file.
    """
    try:
        with path.open(encoding="utf-8") as fh:
            first = fh.readline()
            if first.rstrip("\r\n") != "---":
                return False
            for _ in range(_KIND_PROBE_LINES):
                line = fh.readline()
                if not line or line.rstrip("\r\n") == "---":
                    return False
                key, sep, value = line.partition(":")
                if sep and key.strip() == "kind":
                    return value.strip().strip("\"'") == SESSION_TRACE_KIND
    except (OSError, UnicodeDecodeError):
        return False
    return False


def _contract_areas() -> tuple:
    """`(walled, dampened)` from the filing contract, read once per call site.

    Read once and passed down rather than asked per note. The contract lives in
    Go and Python reaches it by spawning `agentmd rules --json`, so a read on
    the per-note path would be a subprocess per file — and on a machine with no
    daemon, a *failed* subprocess per file, since a failure is not cached.

    Falls back to the shipped wall and no dampening when the contract cannot be
    read: a missing dampen is a note that ranks louder than it should, and a
    missing wall is the operator's recovery codes in a prompt.
    """
    import storage_rules  # noqa: E402 — lazy, mirrors this module's other cross-file imports

    try:
        loaded = storage_rules.rules()
    except Exception:
        return (list(storage_rules._FALLBACK_RECALL_EXEMPT_AREAS), [])
    return (loaded.recall_exempt_areas(), loaded.dampened_spaces())


def _is_walled(key: str, vault, walled=None) -> bool:
    """Whether a recall key names a path the contract walls from the corpus.

    Asked of both spellings — the key as written and its vault-root form —
    because the wall must not depend on which layout the memory root is in.
    """
    import storage_rules  # noqa: E402 — lazy, mirrors this module's other cross-file imports

    if walled is None:
        walled, _ = _contract_areas()
    rel = str(key).replace("\\", "/")
    return (storage_rules.in_area(rel, walled)
            or storage_rules.in_area(_vault_root_rel(key, vault), walled))


def _area_demotion(key: str, vault, dampened=None) -> float:
    """The multiplier a path earns from where it sits: a dampened area, the
    archive family, or both.

    Both, when both apply: the classes compose multiplicatively here exactly as
    they do in the daemon, so the operator's own `personal/Home/_Archive` is a
    quiet space holding finished work and ranks below either one alone.
    """
    import storage_rules  # noqa: E402 — lazy, mirrors this module's other cross-file imports

    if dampened is None:
        _, dampened = _contract_areas()
    rel = _vault_root_rel(key, vault)
    mult = 1.0
    if storage_rules.in_area(rel, dampened):
        mult *= _SPACE_DEMOTION
    if in_archive_class(rel):
        mult *= _ARCHIVE_DEMOTION
    return mult


def _root_projects_dir(vault):
    """The vault-root `projects/` space, discovered never conjured (filing-v2
    2b). Flat layout: `<memory-root>/projects`. Nested layout — the memory
    root sits inside an Obsidian vault, witnessed by `.obsidian/` at the
    parent and none at the memory root itself: the sibling
    `<vault-root>/projects`. A memory root at the top of its own vault has no
    sibling, whatever directory named `Projects` sits beside it (its parent
    is the operator's home or a sync folder, where one is common and is not
    the vault's). None when no root space exists. Both rungs match the
    directory's exact case."""
    vault = Path(vault)
    flat = vault / "projects"
    if _is_dir_exact(flat):
        return flat
    parent = vault.parent
    if (parent / ".obsidian").is_dir() and not (vault / ".obsidian").is_dir():
        sibling = parent / "projects"
        if _is_dir_exact(sibling):
            return sibling
    return None


def _is_dir_exact(path):
    """`path` is a directory whose name matches exactly — on a case-insensitive
    filesystem a directory still spelled the retired way, `Projects` with the capital, would otherwise answer for it, and a vault the casing rename has not reached would read as renamed."""
    try:
        return path.is_dir() and any(p.name == path.name for p in path.parent.iterdir())
    except OSError:
        return False


def _under_root_projects(path: Path, vault: Path) -> bool:
    """Whether `path` sits in the vault-root projects/ sibling."""
    root = _root_projects_dir(vault)
    if root is None or root.parent == Path(vault):
        return False  # no root space, or the flat one — inside the memory root
    try:
        Path(path).resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def _read_entry(path: Path, vault: Path, backend) -> str:
    """Read an entry through the seam backend that owns it."""
    try:
        parts = path.relative_to(vault).parts
    except ValueError:
        from storage_device_local import DeviceLocalBackend  # noqa: E402 (lazy)
        sib = DeviceLocalBackend(root=vault.parent)
        return sib.read(sib.resolve(*path.relative_to(vault.parent).parts))
    return backend.read(backend.resolve(*parts))

# Directories excluded from recall walks unconditionally. _dream-staging/
# is always excluded (L1/F4 fix: dream.py already excludes it from its own
# source walk, but recall.py had no matching entry -- a bulk-review batch's
# proposal files, each embedding a full copy of a real note's content,
# were keyword-recall candidates until this line closed the gap). _archive/
# used to live in this same always-excluded set, and then had a toggle of its
# own for a while; the axis-per-space landing retired both readings, and the
# note under the set says why. _shelf/ was never in this set and
# needs no change: the shelf is a browse convention, not a search boundary,
# so shelved artifacts stay in everyday search by construction.
# Matched against a single directory NAME, not a relative path, so this holds
# the last segment of the scratch space rather than its full `desk/scratch`
# spelling. The stage-2 migration moved that space one level down and briefly
# put the two-segment path here, which silently matched nothing and let dream
# exhaust back into recall.
_EXCLUDE_DIR_NAMES = {"scratch"}
_INBOX_DIR_NAME = "_inbox"

# `_archive/` used to be a fourth exclusion here, toggled by --include-archive:
# an archived memory was invisible to ordinary recall and came back only when a
# caller asked for the archive by name. The axis-per-space landing retired the
# exclusion. A directory no longer hides a note; the archive *class* dampens it
# to x0.30 wherever it sits, which is what the daemon has always done and what
# the Python arm did not. The flag keeps its other and older meaning, the one
# `_unserved` reads: whether a note whose `lifecycle:` has left everyday search
# comes back, demoted.
#
# Retiring it is what makes the two arms agree. An exclusion cannot be
# out-ranked by a better match, so a note the operator was looking for could be
# unreachable in one arm and merely quiet in the other, and which arm answered
# depended on whether the daemon was up.


# Tokenization for grep search: split on non-alphanumeric, lowercase, drop
# tokens shorter than _MIN_TOKEN_LEN. Skipping classical stopword filtering
# in v1 — keep tokenization simple + greppable; tune via real-use feedback.
_MIN_TOKEN_LEN = 3
_TOKEN_PATTERN = re.compile(r"[a-z0-9]+")


def _estimate_tokens(text: str) -> int:
    """Rough token estimate: len(chars) / 4 (standard approximation, ±20%).

    Good enough for budget-enforcement heuristics; not used for billing or
    exact reporting. Returns at least 1 to avoid zero-cost infinite loops.
    """
    return max(1, len(text) // 4)


# An entry too big to inject whole is excerpted rather than dropped (see
# `_apply_token_budget`'s second pass). The excerpt may claim at most this share
# of the budget, so one enormous hit cannot swallow the room several oversized
# hits should be splitting — 1/k at the default k, which is the fair share in
# the case that motivated this: every hit oversized, every slot yielding nothing.
_EXCERPT_BUDGET_SHARE = 1.0 / DEFAULT_K

# Below this an excerpt is not worth emitting: the header and the truncation
# marker are themselves ~65 tokens, and an allowance that leaves room for little
# else spends a slot on ceremony instead of content.
_MIN_EXCERPT_TOKENS = 200

# Headroom over `token_budget` for the bounded entry read in `prompt_submit`.
# Covers the frontmatter (which is stripped before the body is measured, so it
# is not part of the budget but is part of the bytes) plus a margin, and
# guarantees the read cap sits strictly above the largest block that could ever
# fit whole — see the read-cap comment in `prompt_submit`.
_ENTRY_READ_SLACK_CHARS = 8192

# Marker that opens an excerpted block's body. Leads the body rather than
# trailing it: the agent has to know a block is partial before reading it, not
# after acting on it.
_EXCERPT_MARKER = "> [!NOTE] Excerpt only"


def _truncate_to_tokens(text: str, allowance_tokens: int) -> str:
    """Cut `text` down to at most `allowance_tokens` estimated tokens.

    Breaks on the last whitespace before the limit so an excerpt does not end
    mid-word, but only when that boundary is actually near the limit — a run of
    text with no whitespace in its last quarter should lose a few characters,
    not a quarter of its allowance. Returns `text` unchanged when it already
    fits, "" for a non-positive allowance.
    """
    if allowance_tokens <= 0:
        return ""
    limit = allowance_tokens * 4  # `_estimate_tokens` is len(chars) // 4
    if len(text) <= limit:
        return text
    cut = text[:limit]
    boundary = max(cut.rfind(" "), cut.rfind("\n"))
    if boundary >= int(limit * 0.75):
        cut = cut[:boundary]
    return cut.rstrip()


def _read_entry_head(path: Path, max_chars: int) -> tuple[str, bool]:
    """Read `path`, stopping after `max_chars` characters.

    Returns `(text, was_clipped)`. A `max_chars` of 0 or less reads the whole
    file, which is what an unlimited token budget asks for.

    Text mode, not bytes: the cut then falls on a character boundary and can
    never split a multi-byte character in half. Reading one character past the
    cap is how the clipped flag is learned without a second syscall.
    """
    if max_chars <= 0:
        return path.read_text(encoding="utf-8"), False
    with path.open("r", encoding="utf-8") as fh:
        text = fh.read(max_chars + 1)
    if len(text) > max_chars:
        return text[:max_chars], True
    return text, False


# Always-load priority tiers (R0.8 / voice#0). `priority:` frontmatter maps
# to a sort rank consumed before the token budget: `high` first, unset/
# unrecognized in the middle, `low` last — so a large low-priority entry
# can't crowd out smaller higher-priority ones by alphabetical luck alone.
_ALWAYS_LOAD_PRIORITY_RANK = {"high": 0, "low": 2}
_ALWAYS_LOAD_DEFAULT_PRIORITY_RANK = 1


def _always_load_priority_rank(fm: dict[str, str]) -> int:
    """Map an always-load entry's `priority:` frontmatter to a sort rank."""
    value = (fm.get("priority") or "").strip().lower()
    return _ALWAYS_LOAD_PRIORITY_RANK.get(value, _ALWAYS_LOAD_DEFAULT_PRIORITY_RANK)


def _resolve_token_budget(arg_value: int | None) -> int:
    """Resolve token budget: --token-budget arg → RECALL_TOKEN_BUDGET env → default.

    Returns 0 for unlimited (0 or negative disables budget enforcement).
    """
    if arg_value is not None:
        return arg_value
    env_val = os.environ.get("RECALL_TOKEN_BUDGET", "").strip()
    if env_val:
        try:
            return int(env_val)
        except ValueError:
            pass
    return DEFAULT_TOKEN_BUDGET


def _resolve_budget_ms(arg_value: int | None, default: int) -> int:
    """Resolve an interactive time budget: --budget-ms → RECALL_BUDGET_MS env → default.

    The two interactive subcommands are driven by shell/pwsh hook wrappers that
    pass no flags, so the environment is the only channel a caller has to widen
    the budget. `query` is excluded deliberately: it is invoked directly and can
    already pass --budget-ms.

    This exists because the budget is a production tuning constant that a test
    driving the hook end-to-end would otherwise race. The setup a recall pays
    before the corpus walk even starts is a FIXED cost, independent of corpus
    size. It was 25-42ms of the prompt-submit budget (300ms then) on an idle M-series
    Mac when opening the vector index dominated it, and is smaller now that
    nothing loads a native extension. On a loaded CI
    runner it can consume the whole budget, at which point `_bm25_search` finds
    the deadline already elapsed, reports `walked 0 of N`, and `query()`
    discards the stream — so recall emits nothing on a two-entry fixture vault
    for reasons that have nothing to do with the behavior under test.

    A non-positive value stays meaningful: 0 or negative is the forced-overrun
    path, so the check here is `is not None`, never truthiness.
    """
    if arg_value is not None:
        return arg_value
    env_val = os.environ.get("RECALL_BUDGET_MS", "").strip()
    if env_val:
        try:
            return int(env_val)
        except ValueError:
            pass
    return default


def _apply_token_budget(
    blocks: list[str],
    slugs: list,
    token_budget: int,
    *,
    excerpt=None,
) -> tuple[list[str], list, int]:
    """Fit blocks into the token budget (highest-salience/priority first).

    Walks blocks in order (caller must pass them pre-ordered, highest
    priority/salience first). R0.8 / voice#0: an oversized block is SKIPPED,
    not a hard stop — smaller entries later in the order can still fit after
    a large one overflows, rather than the entire tail being dropped at the
    first entry that doesn't fit. Returns (kept_blocks, kept_slugs,
    omitted_count); output order matches the input order (not a repack).

    `excerpt`, when given, gives those skipped blocks a second pass rather than
    leaving them dropped. It is called as `excerpt(index, allowance_tokens)` and
    returns a smaller replacement block for `blocks[index]`, or None when it
    cannot build one — in which case that block stays omitted, exactly as
    before. Passing nothing keeps the skip-only behavior.

    Two passes, not one, and the order matters. Whole blocks are packed first,
    so nothing that fits today starts arriving excerpted tomorrow; only the
    budget those blocks left over is spent on excerpts, and a single hit may
    claim at most `_EXCERPT_BUDGET_SHARE` of the whole budget so several
    oversized hits split the remainder instead of the first one taking it all.
    The problem this solves is a block that can never fit at any budget — a
    1MB append-only log the daemon ranks highly for many queries — spending one
    of k retrieval slots and yielding nothing at all.

    `slugs` is measured only by its length matching `blocks` — each element
    rides along with its block and is never itself inspected — so a caller
    may pack a richer per-block payload in here (recall-trace, Loose Ends
    Release 8: `prompt_submit` packs `(slug, hit_dict)` pairs) rather than
    bare slug strings, with no change to which blocks are kept.

    If token_budget <= 0, returns all blocks unchanged (0 = unlimited).
    """
    if token_budget <= 0 or not blocks:
        return blocks, slugs, 0
    kept: dict[int, str] = {}
    overflowed: list[int] = []
    tokens_used = 0
    for i, block in enumerate(blocks):
        est = _estimate_tokens(block)
        if tokens_used + est > token_budget:
            overflowed.append(i)  # doesn't fit — a smaller later entry still might
            continue
        kept[i] = block
        tokens_used += est

    if excerpt is not None:
        cap = max(1, int(token_budget * _EXCERPT_BUDGET_SHARE))
        for i in overflowed:
            allowance = min(cap, token_budget - tokens_used)
            if allowance < _MIN_EXCERPT_TOKENS:
                # `tokens_used` only grows, so nothing later in the order will
                # clear the floor either.
                break
            piece = excerpt(i, allowance)
            if not piece:
                continue
            est = _estimate_tokens(piece)
            if tokens_used + est > token_budget:
                continue
            kept[i] = piece
            tokens_used += est

    order = sorted(kept)
    kept_blocks = [kept[i] for i in order]
    kept_slugs = [slugs[i] for i in order]
    omitted = len(blocks) - len(kept_blocks)
    return kept_blocks, kept_slugs, omitted


def _resolve_vault_path(arg_vault_path: str | None) -> Path | None:
    """Resolve vault path per the chain: --vault-path → MEMORY_ROOT env → None.

    Returns None if no path resolves. Callers should treat None as
    "graceful-skip" — exit 0 with no output.
    """
    if arg_vault_path:
        return Path(arg_vault_path).expanduser()
    env_path = (os.environ.get("MEMORY_ROOT") or os.environ.get("MEMORY_VAULT_PATH", "")).strip()
    if env_path:
        return Path(env_path).expanduser()
    return None


def _parse_frontmatter(content: str) -> tuple[dict[str, str], str]:
    """Parse YAML frontmatter from a markdown file content string.

    Returns (frontmatter_dict, body). If no frontmatter present (no leading
    `---\\n`), returns ({}, content). Inline parser — handles the limited
    YAML subset that save.py / evolve.py write (string values, simple lists
    in `[a, b]` form). PyYAML is NOT a hook-time dependency.

    CRLF is read as LF first. A note written on Windows — or read back
    through a backend that does not translate newlines — arrives as
    `---\r\n`, and a parser that only knew `---\n` returned no frontmatter
    at all: every status and lifecycle wall silently off, on exactly the
    files it was meant to read. Found by the lifecycle recall tests on the
    Windows runner (filing v2 part 6).
    """
    if "\r\n" in content:
        content = content.replace("\r\n", "\n")
    if not content.startswith("---\n"):
        return {}, content
    end = content.find("\n---\n", 4)
    if end == -1:
        return {}, content
    fm_text = content[4:end]
    body = content[end + 5:]  # skip "\n---\n"
    fm: dict[str, str] = {}
    for line in fm_text.split("\n"):
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        # Strip surrounding quotes if present.
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        fm[key] = value
    return fm, body


# Fenced blocks whose info string names a machine surface. The daemon reads
# these out of the file at runtime; no session ever does.
MACHINE_BLOCK_LANGS = ("storage-rules",)


def _strip_machine_blocks(body: str) -> str:
    """The body an always-load entry injects, with its machine blocks removed.

    The filing contract is 22 KB, and three fifths of it is one fenced
    `storage-rules` block — a parse target for the Go daemon, injected whole
    into every session that never read a line of it. Stripping it is the same
    move as stripping frontmatter: the machine's half of a document is not the
    reader's half.

    The heading above the block stays, and a line takes the block's place, so
    what a session sees is that the routing table exists and is read from the
    file rather than a silent hole where two hundred lines were.

    Only a fence whose info string names a machine surface is touched. An
    unclosed fence is left alone: a body with one is malformed, and guessing
    where it ended would cut prose nobody can get back from the injection.
    """
    lines = body.split("\n")
    out, i, n = [], 0, len(lines)
    while i < n:
        line = lines[i]
        info = line.strip()
        if info.startswith("```") and info[3:].strip() in MACHINE_BLOCK_LANGS:
            lang = info[3:].strip()
            close = next((j for j in range(i + 1, n)
                          if lines[j].strip() == "```"), None)
            if close is None:
                out.extend(lines[i:])
                break
            out.append(f"_The `{lang}` block is read from this file by the "
                       f"daemon and is not injected._")
            i = close + 1
            continue
        out.append(line)
        i += 1
    return "\n".join(out)


def _format_entry_for_injection(slug: str, fm: dict[str, str], body: str) -> str:
    """Format a single always-load entry for stdout injection.

    Format (markdown):
        ### <slug> (kind: <kind>, tags: <tags>)
        <body>

    Keeps the formatting minimal so the agent gets the entry's content
    without ceremony. Frontmatter is summarized in the header so the agent
    can see kind + tags without the full YAML.
    """
    kind = fm.get("kind", "unknown")
    tags = fm.get("tags", "")
    header = f"### {slug} (kind: {kind}"
    if tags and tags not in {"[]", ""}:
        header += f", tags: {tags}"
    header += ")"
    return f"{header}\n\n{body.strip()}"


# What the always-load tier sends (operator decision D2, vault task 218, 2026-12-11).
#
# The tier used to send every `standards/` file whole: ~29 KB, which Claude Code
# replaces with a ~2 KB preview (a hook's output is cut at 10,000 characters),
# so the model got the header and the first slice of one note, and `user-
# preferences` was never in it. What is sent now fits:
#   - the entries in ALWAYS_LOAD_WHOLE whole, and any entry small enough to cost
#     less than a pointer's worth of thought (ALWAYS_LOAD_SMALL_CHARS);
#   - a digest of the entries in ALWAYS_LOAD_DIGEST, which says where secrets
#     live and that their values are never printed, and points at the full note;
#   - one pointer line for every other entry, which is how `storage-rules` (its
#     routing table is read by the daemon, not by a session) is reached.
# An entry that should go whole but would pass the cap is sent as a pointer with
# the reason, so the cap holds however the operator's notes grow.
ALWAYS_LOAD_WHOLE = frozenset({"user-preferences"})
ALWAYS_LOAD_DIGEST = frozenset({"security-and-secret-governance"})
# Always a pointer, however short: the contract's routing table is read by the
# daemon, and a session needs to know where it is, not to read it.
ALWAYS_LOAD_POINTER_ONLY = frozenset({"storage-rules"})
ALWAYS_LOAD_SMALL_CHARS = 1_500
# Under hook_output_cap.CAP, which the pending-state briefing (printed after
# this text by the same hook) shares.
ALWAYS_LOAD_CAP = 8_000
_DIGEST_BULLET_CHARS = 150
_DIGEST_MAX_BULLETS = 16
# One line per file the tier does not send whole, and no more than this many:
# the rest are named in one line. The tier is a handful of files; this is what
# keeps a folder of fifty from filling the hook's output with pointers.
ALWAYS_LOAD_MAX_POINTERS = 10
_POINTER_GIST_CHARS = 110
_DIGEST_RULE = (
    "**Never print, quote, echo or reproduce a secret's value** — not in a note, "
    "a commit, a log line, a chat reply or a test. Name the key, the file or "
    "the keychain item instead."
)
_CLAUSE_END = re.compile(r"\. |; | — ")


def _first_clause(text: str, limit: int = _DIGEST_BULLET_CHARS) -> str:
    """The opening clause of a bullet: up to the first sentence or dash."""
    flat = " ".join(text.split())
    m = _CLAUSE_END.search(flat, 20)
    if m:
        flat = flat[: m.start()]
    return _one_line(flat, limit).rstrip(".")


_TOKEN_LIKE = re.compile(
    r"\b(?:ghp_|gho_|ghs_|github_pat_|glpat-|sk-|xox[a-z]-|AKIA|AIza)[A-Za-z0-9_\-]{8,}"
    r"|\b[A-Za-z0-9+/_\-]{32,}={0,2}")


def _redact(text: str) -> str:
    """Belt and braces: the note holds no secret value, but a token-shaped run
    that landed there anyway is not carried into every session."""
    return _TOKEN_LIKE.sub("[redacted]", text)


def _secrets_digest(body: str) -> str:
    return _redact(_secrets_digest_raw(body))


def _secrets_digest_raw(body: str) -> str:
    """A short digest of a secrets note's first section: where each secret lives.

    The heading, the section's opening paragraph, and the first clause of each
    bullet, which in the vault's note is where the secret is kept (a file, a
    keychain item, a password manager). The note's own instruction never to
    print a value is always added, in this function's words, so it holds even if
    the note is reworded. Nothing here can carry a value: the note holds none.
    """
    lines = body.split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.startswith("## ")), None)
    out = []
    if start is not None:
        end = next((j for j in range(start + 1, len(lines)) if lines[j].startswith("## ")),
                   len(lines))
        section = lines[start + 1:end]
        out.append(f"**{lines[start][3:].strip()}**")
        intro, bullets, cur = [], [], None
        for ln in section:
            if ln.startswith("- "):
                cur = [ln[2:]]
                bullets.append(cur)
            elif cur is not None and ln.startswith("  "):
                cur.append(ln.strip())
            elif not bullets and ln.strip():
                intro.append(ln.strip())
            elif not ln.strip():
                cur = None
        if intro:
            out.append(_one_line(" ".join(intro), 240))
        out.extend(f"- {_first_clause(' '.join(b))}" for b in bullets[:_DIGEST_MAX_BULLETS])
        if len(bullets) > _DIGEST_MAX_BULLETS:
            out.append(f"- … and {len(bullets) - _DIGEST_MAX_BULLETS} more in the full note")
    out.append(_DIGEST_RULE)
    return "\n".join(out)


def _always_load_pointer(slug: str, fm: dict, body: str, path: Path, why: str = "") -> str:
    """One line naming an always-load note that is not sent whole."""
    gist = (_one_line(fm.get("summary") or "", _POINTER_GIST_CHARS)
            or _one_line(_first_prose_line(body), _POINTER_GIST_CHARS))
    line = f"- **{slug}** — `{path}`"
    if gist:
        line += f" — {gist}"
    if why:
        line += f" ({why})"
    return line


def _build_always_load(
    entries: list, paths: dict, cap: int, token_budget: int = 0,
) -> tuple[str, list[str]]:
    """The always-load text for `entries` (slug, fm, body), and the slugs it names.

    Sends whole, digest and pointer entries as the constants above describe,
    in the entries' own (priority) order within each part, and never more than
    `cap` characters: a whole entry that would pass the cap is sent as a
    pointer that says so. An explicit `token_budget` (RECALL_TOKEN_BUDGET) still
    applies to the whole entries as it always did: those past it are omitted
    and named.
    """
    digests, pointers, wholes, partial = [], [], [], []
    for slug, fm, body in entries:
        if slug in ALWAYS_LOAD_DIGEST:
            digests.append((slug, fm, body))
            partial.append(slug)
            pointers.append(_always_load_pointer(
                slug, fm, body, paths[slug], "the full note, read it for the rest"))
        elif slug not in ALWAYS_LOAD_POINTER_ONLY and (
                slug in ALWAYS_LOAD_WHOLE or len(body.strip()) <= ALWAYS_LOAD_SMALL_CHARS):
            wholes.append((slug, fm, body))
        else:
            pointers.append(_always_load_pointer(slug, fm, body, paths[slug]))
            partial.append(slug)
    digest_text = "\n\n".join(
        f"### {slug} — digest\n\n{_secrets_digest(body)}" for slug, _fm, body in digests)
    fixed = "\n\n".join(t for t in (digest_text, "\n".join(pointers)) if t)
    room = cap - len(fixed) - 600  # the header and the separators
    whole_blocks, named = [], [slug for slug, _f, _b in digests]
    fitted: list[tuple] = []
    for slug, fm, body in wholes:
        block = _format_entry_for_injection(slug, fm, body)
        if len(block) + 8 <= room:
            fitted.append((slug, fm, body, block))
            room -= len(block) + 8
        else:
            # First in the list: a note that should have been whole is the
            # one a reader most needs to find.
            pointers.insert(0, _always_load_pointer(
                slug, fm, body, paths[slug], "too large to send whole: read it"))
            named.append(slug)
            partial.append(slug)
    kept_blocks, kept_slugs, omitted = _apply_token_budget(
        [f[3] for f in fitted], [f[0] for f in fitted], token_budget)
    whole_blocks.extend(kept_blocks)
    named.extend(kept_slugs)
    omitted_slugs = [f[0] for f in fitted if f[0] not in kept_slugs]
    named.extend(re.findall(r"^- \*\*([^*]+)\*\*", "\n".join(pointers), re.M))
    parts = [
        "# MemoryVault — always-load entries",
        "The standing rules every session starts from. Whole where short; "
        "a digest or a pointer where the note is long. A pointer is a file to open "
        "when the task touches it.",
    ]
    parts.extend(whole_blocks)
    if digest_text:
        parts.append(digest_text)
    if pointers:
        shown = pointers[:ALWAYS_LOAD_MAX_POINTERS]
        if len(pointers) > len(shown):
            shown.append(f"- … and {len(pointers) - len(shown)} more files in the same folder")
        parts.append("### Also always-loaded, not sent here\n\n" + "\n".join(shown))
    if partial:
        parts.append(
            f"> [!NOTE] recall truncated: {len(partial)} always-load entries are not "
            f"sent whole ({', '.join(partial)}); open the file for the rest.")
    if omitted:
        parts.append(
            f"> [!NOTE] recall truncated: {omitted} always-load entries omitted to "
            f"stay within token budget (budget={token_budget:,} tokens estimated): "
            f"{', '.join(omitted_slugs)}")
    text = hook_output_cap.clamp("\n\n".join(parts), cap)
    seen_slugs: list[str] = []
    for slug in named:
        if slug not in seen_slugs:
            seen_slugs.append(slug)
    return text, seen_slugs


def session_start(
    *,
    vault: Path | None,
    budget_ms: int = SESSION_START_BUDGET_MS,
    token_budget: int = DEFAULT_TOKEN_BUDGET,
    exclusion: recall_exclusion.Exclusion = recall_exclusion.NONE,
    session_id: str | None = None,
    source: str | None = None,
    stdout=sys.stdout,
    stderr=sys.stderr,
) -> int:
    """Load _always-load/*.md entries; emit to stdout; transparency line to stderr.

    Sends `user-preferences` whole, a digest of the secret rules and pointers to
    the long notes, under `ALWAYS_LOAD_CAP` characters (see the constants above).

    A start that discards the conversation's context (`source` startup, clear or
    compact) also clears the record of what recall has sent this session, so the
    notes it already sent are sent again to a model that no longer has them.

    Returns exit code:
        0 — always, even on errors (graceful-skip contract).

    Errors are surfaced to stderr but never propagated to exit code. The hook
    contract is "never block session boot".
    """
    deadline = time.monotonic() + (budget_ms / 1000.0)

    if source in recall_session.RESET_SOURCES:
        recall_session.reset(session_id)

    if vault is None:
        # No vault configured. Exit 0 silently — session proceeds without memory.
        return 0
    if not vault.exists():
        print(
            f"[memory-recall-session-start] vault path not found: {vault} (skipping)",
            file=stderr,
        )
        return 0

    # Filing-v2 part 2a: `standards/` is the always-load surface — the
    # operator-owned rule files every session starts from — with the legacy
    # `memory/_always-load/` read in union while it still holds anything
    # (today it is the holding pen for `lifecycle: pinned` saves until part
    # 6's pinned loader lands). Standards sit at the vault root beside the
    # memory root, so the sibling probe comes first, the flat layout second —
    # the same two-probe order the rules loader uses.
    # The tier is `standards/` (memory-root trims, plan 05): the loader
    # resolves it through vault_layout, which also returns the retired pen
    # while it still holds anything, in that order. The voice library under
    # `standards/voice/` is on-demand and never in the glob.
    import vault_layout  # noqa: E402 — lazy, mirrors this module's other cross-file imports

    # Generated navigation (moc-*) carries no standing instruction and would
    # spend the token budget on links, so it is not read. One injection per
    # slug: the same stem on both surfaces means the pen still holds a copy of
    # something standards/ now owns (the normal transition state while `save
    # --always-load` targets the pen). Standards is the surface of record and
    # is read first — first occurrence wins, so a stale pen copy never rides
    # along, and the truncation NOTE's omitted-slug accounting stays truthful.
    # The reader is `vault_layout.always_load_files`, which the miner shares.
    candidates = vault_layout.always_load_files(vault)

    if not candidates:
        print(
            "[memory-recall-session-start] Loaded 0 always-load entries "
            "(no standards/ files and no legacy _always-load/ entries)",
            file=stderr,
        )
        hook_delivery.record("session-start", session_id, chars=0, injected=0, cut=False)
        return 0

    if exclusion.problem:
        print(
            f"[memory-recall-session-start] recall exclusions could not be read "
            f"({exclusion.problem}): entries that carry a project are withheld",
            file=stderr,
        )

    # This alphabetical-per-dir order is only the READ order for the
    # time-budget walk below; the order entries are token-budgeted in is
    # priority-first (R0.8 / voice#0) — see the sort after the read loop.

    parsed_entries: list[tuple[str, dict[str, str], str]] = []  # (slug, fm, body)
    # A non-positive budget is interpreted as "deadline already exceeded".
    # Forces immediate overrun + partial-results path regardless of
    # platform-specific monotonic clock resolution (Windows + some
    # high-resolution-but-quantized environments could otherwise observe
    # `time.monotonic() == deadline` on the first iteration check with
    # budget=0, where the `>=` comparison might or might not trip).
    # Operators using zero/negative budgets in production is a category
    # error; this branch makes the degraded-graceful path deterministic
    # for smoke tests + signals "you set this too low" via the
    # transparency warning.
    overrun = budget_ms <= 0
    if overrun:
        # Skip the entire walk — record no slugs; transparency line will
        # report 0 loaded + warning. Equivalent to deadline tripping on
        # iteration 1.
        candidates = []

    for md_path in candidates:
        # Budget check before each file.
        if time.monotonic() >= deadline:
            overrun = True
            break
        try:
            content = md_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            print(
                f"[memory-recall-session-start] warning: unreadable entry {md_path.name}: {e}",
                file=stderr,
            )
            continue
        fm, body = _parse_frontmatter(content)
        # Filter superseded entries (defense-in-depth; supersession normally
        # moves entries to _archive/, but a stale _always-load/ entry could
        # have been flagged superseded without being moved).
        if _unserved(fm):
            continue
        # The tier is the operator's standing rules and carries no project, so
        # the recall_excludes rule can only ever remove a stamped pen entry. With
        # the rule unreadable, every stamped entry is one it might have removed.
        if exclusion.hides(md_path.as_posix(), fm.get("project")) or (
            exclusion.problem and _project_of(fm)
        ):
            continue
        parsed_entries.append((md_path.stem, fm, _strip_machine_blocks(body)))

    # Priority-first ordering (R0.8 / voice#0): `priority: low` entries (the
    # heavy voice-style files) sort last, `priority: high` first, everything
    # else in the middle tier — alphabetical is the tiebreaker within a tier,
    # so ordering stays deterministic. This MUST run before the token budget
    # below: without it, a large low-priority entry that alphabetically
    # sorts early crowds out smaller higher-priority entries that sort
    # later — the exact failure this fixes (19 of 37 entries dropped,
    # including pii-guardrails-public-repo + vault-memory-overrides-default).
    parsed_entries.sort(key=lambda e: (_always_load_priority_rank(e[1]), e[0]))

    # What each entry becomes is the tier's policy (see ALWAYS_LOAD_WHOLE above),
    # and the text is held under the cap whatever the notes grow to. An explicit
    # `token_budget` (RECALL_TOKEN_BUDGET, which Antigravity sets per host) still
    # omits whole entries past it, as it always did.
    text, loaded_slugs = _build_always_load(
        parsed_entries, {c.stem: c for c in candidates}, ALWAYS_LOAD_CAP,
        token_budget) if parsed_entries else ("", [])
    blocks = [text] if text else []
    token_budget_omitted = len(parsed_entries) - len(loaded_slugs)

    if text:
        print(text, file=stdout)
    # What reached the host, for the `memory-reached-model` health row: the
    # characters printed, the entries in them, and whether the clamp cut them.
    hook_delivery.record("session-start", session_id, chars=len(text) + 1 if text else 0,
                         injected=len(loaded_slugs), cut=hook_delivery.was_cut(text))

    # Transparency line on stderr (shown in hook logs, not agent context).
    slug_list = ", ".join(loaded_slugs) if loaded_slugs else "(none)"
    # The tier's size, as injected: the part file asks the hook to print
    # its byte count, so a tier that creeps toward the 40,000-token ceiling
    # (design § the always-load tier) is visible in every hook log.
    injected_bytes = sum(len(b.encode("utf-8")) for b in blocks)
    transparency = (
        f"[memory-recall-session-start] Loaded {len(loaded_slugs)} "
        f"MemoryVault always-load entries ({injected_bytes:,} bytes injected): {slug_list}"
    )
    if overrun:
        transparency += (
            f" (WARNING: {budget_ms}ms time budget exceeded; partial results — "
            f"{len(candidates) - len(loaded_slugs)} entries skipped)"
        )
    if token_budget_omitted > 0:
        transparency += (
            f" (token budget: {token_budget_omitted} entries omitted; "
            f"budget={token_budget:,})"
        )
    print(transparency, file=stderr)
    return 0


def _read_prompt_from_stdin(stdin=sys.stdin) -> str | None:
    """Read the UserPromptSubmit JSON payload from stdin + extract `prompt`.

    Claude Code's UserPromptSubmit hook receives JSON like:
        {"hookEventName": "UserPromptSubmit", "prompt": "the user's text", ...}

    Returns the prompt string, or None on any parse failure (including empty
    stdin, malformed JSON, or missing `prompt` field). Caller treats None as
    "graceful-skip — exit 0 silently".

    The function does NOT raise on parse errors — it's the soft-failure layer
    that keeps the hook from ever blocking the user prompt.
    """
    try:
        raw = stdin.read()
    except Exception:  # pragma: no cover — stdin EOF or similar
        return None
    if not raw or not raw.strip():
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    prompt = payload.get("prompt")
    if not isinstance(prompt, str):
        return None
    return prompt


# The last payload `_read_prompt_payload` parsed, so `main` can read the
# session id beside the (prompt, cwd) pair that function's callers rely on.
_LAST_PAYLOAD: dict = {}


def _read_prompt_payload(stdin=sys.stdin) -> tuple[str | None, str | None]:
    """The prompt and the session's directory from a UserPromptSubmit payload.

    The directory binds the session's project (agentm-vault plan 09); a payload
    without one binds nothing. Soft-fails to `(None, None)`, like
    `_read_prompt_from_stdin`. The whole parsed payload is kept in
    `_LAST_PAYLOAD` for the session id.
    """
    global _LAST_PAYLOAD
    _LAST_PAYLOAD = _read_hook_payload(stdin)
    return _LAST_PAYLOAD["prompt"], _LAST_PAYLOAD["cwd"]


def _read_hook_payload(stdin=sys.stdin) -> dict:
    """The hook payload's fields recall uses: prompt, cwd, session_id and source.

    Each is None when absent or not a string. Soft-fails to all None, like
    `_read_prompt_payload`.
    """
    out = {"prompt": None, "cwd": None, "session_id": None, "source": None}
    try:
        raw = stdin.read()
        payload = json.loads(raw) if raw and raw.strip() else None
    except (OSError, ValueError):
        return out
    if not isinstance(payload, dict):
        return out
    for key in out:
        value = payload.get(key)
        if isinstance(value, str) and (key == "prompt" or value.strip()):
            out[key] = value
    return out


def _session_project(cwd: str | None, memory_root=None) -> str | None:
    """The vault project the session in `cwd` is bound to, or None."""
    if not cwd:
        return None
    try:
        import session_binding  # same skill dir
    except ImportError:
        return None
    return session_binding.read_binding(cwd, memory_root).project


def _machine_prompt_marker(prompt: str) -> str | None:
    """Return the marker naming `prompt` as machine-generated, or None.

    The UserPromptSubmit hook fires on every record the host submits, not only
    the ones a person typed. Matched at the START of the prompt only — never as
    a substring — because these markers are ordinary subject matter in a repo
    whose sessions discuss its own hooks; the brief for this very change quotes
    every tag below. A substring rule would drop recall for exactly the prompts
    most likely to need it, and it would do so silently.

    Measured over the operator's transcripts before this landed: of 9,107
    prompts, 704 led with one of these markers, while 233 carried one only
    mid-prompt — and every one of those 233 was a genuine information need (the
    sufficiency autorater's judge prompts, which quote real transcript traffic
    verbatim, plus the brief for this change). Position is what separates them.
    """
    head = prompt.lstrip()
    for tag in _MACHINE_PROMPT_TAGS:
        if head.startswith(f"<{tag}>") or head.startswith(f"<{tag} "):
            return f"<{tag}>"
    for literal in _MACHINE_PROMPT_LITERALS:
        if head.startswith(literal):
            return literal
    return None


def _collect_always_load_paths(vault: Path) -> set[str]:
    """The retired pen's entries, for dedup. Empty on a vault that has none.

    **Retired in favour of the contract's `always_load_areas`** (agentm-vault
    plan 12). This used to be how the prompt hook avoided re-injecting what the
    session had already read, and it is the reason the contract could be
    injected twice: the set it collected covered `memory/_always-load/` and the
    hook never learned that `standards/` had become the tier. A dedupe has to be
    repeated in every reader, and one of them forgets. Exclusion by area is read
    from the contract by both arms and by the daemon, so there is one place to
    forget and three readers that would notice.

    It stays, scoped to the legacy pen alone, for the vault that still has one.
    `standards/` is deliberately not collected here any more — it is covered by
    the contract, and collecting it too would hide a broken exclusion behind a
    working dedupe.
    """
    import vault_layout  # noqa: E402 — lazy, mirrors this module's other cross-file imports

    pen = vault_layout.legacy_pen_dir(vault)
    if not pen.is_dir():
        return set()
    out: set[str] = set()
    for md_path in pen.glob("*.md"):
        if md_path.stem.startswith("moc-"):
            continue
        # Memory-root-relative POSIX path (consistent with save.py's path
        # convention).
        out.add(_vault_rel(md_path, vault))
    return out


def _tokenize(text: str) -> list[str]:
    """Tokenize text for keyword matching.

    Lowercases, extracts alphanumeric runs, drops tokens shorter than
    _MIN_TOKEN_LEN. Used for both query tokenization + entry-content
    tokenization (symmetric).
    """
    return [t for t in _TOKEN_PATTERN.findall(text.lower()) if len(t) >= _MIN_TOKEN_LEN]


def _iter_entry_paths(
    vault: Path,
    *,
    include_inbox: bool = False,
    include_archive: bool = False,
) -> list[Path]:
    """Walk vault, yield all *.md entry paths (subject to filtering invariants).

    Excludes:
      - `_dream-staging/` subtrees (always — staging content, never
        surfaced to the agent).
      - `_inbox/` subtrees unless `include_inbox=True`.
      - `_archive/` subtrees unless `include_archive=True` (auto-
        organization part 1 task 5 — an archived memory answers an
        explicit archive search, never ordinary recall).
      - Hidden directories (dirnames starting with `.`).

    Does NOT filter by frontmatter `status` (that happens at match time).
    Walks `<vault>/**` so all groups (`personal/`, `work-public/`,
    future per-group dirs) are covered uniformly.

    V5-14 (agentm-memory-index.md / agentm-memory-system.md): the walk
    routes through the storage seam's `list`/`info` verbs
    (`DeviceLocalBackend`, recursing manually — the seam's `list` is one
    directory level, not a recursive walk) rather than a raw `os.walk`.
    Still returns `Path` objects (Locator -> `vault.joinpath(*parts)`) so
    every downstream caller (`_grep_search`, deadline checks, `.relative_to`)
    is unchanged — the seam-routing is internal to this function.
    """
    out: list[Path] = []
    if not vault.exists():
        return out
    from storage_device_local import DeviceLocalBackend  # noqa: E402 (lazy)
    backend = DeviceLocalBackend(root=vault)
    # One contract read for the whole walk, not one per file.
    walled, _ = _contract_areas()

    def _walk(be, root, locator) -> None:
        try:
            children = be.list(locator)
        except Exception:
            return
        for child in children:
            name = child.name
            try:
                info = be.info(child)
            except FileNotFoundError:
                continue
            if info.is_dir:
                if name in _EXCLUDE_DIR_NAMES:
                    continue
                if name == _INBOX_DIR_NAME and not include_inbox:
                    continue
                if name.startswith("."):
                    continue
                # The contract's `recall_exempt_areas`. Refused at the walk, so
                # the files inside are never read at all — "walked and filtered
                # later" would put their contents in this process's memory, and
                # the folder this was written for holds recovery codes.
                if _is_walled(root.joinpath(*child.parts), vault, walled):
                    continue
                _walk(be, root, child)
            elif name.endswith(".md"):
                path = root.joinpath(*child.parts)
                if _is_walled(path, vault, walled):
                    continue
                out.append(path)

    _walk(backend, vault, backend.resolve())
    # Filing-v2 2b: the vault-root projects/ sibling is corpus too — walked
    # from a backend rooted one level up, starting at the space, under the
    # same exclusions. Discovered, never conjured: absent means nothing.
    root_space = _root_projects_dir(vault)
    if root_space is not None and root_space.parent != Path(vault):
        sib_backend = DeviceLocalBackend(root=vault.parent)
        _walk(sib_backend, vault.parent, sib_backend.resolve(_ROOT_PROJECTS_DIRNAME))
    return out


def _grep_search(
    vault: Path,
    query_tokens: list[str],
    *,
    deadline: float | None = None,
    include_inbox: bool = False,
    include_archive: bool = False,
    filter_criteria: dict[str, str] | None = None,
) -> dict[str, int]:
    """Scan vault entries for keyword matches.

    Returns {relative_path_posix: keyword_match_count}. Each entry's score
    is the count of DISTINCT query tokens that appear (as substring) in the
    entry's searchable text (slug + tags + title + first 500 chars of body).
    Entries with `status: superseded` are filtered out.

    `filter_criteria` (from `parse_filter`) applies the same `--filter`
    predicate the SQL path uses — the grep fallback's equivalent of the
    joined `WHERE` clause, since a grep walk has no SQL to join against.

    If `deadline` is set and elapsed past it, the walk stops early and
    returns partial results (degraded-graceful).
    """
    if not query_tokens:
        return {}
    results: dict[str, int] = {}
    # V5-14: reads route through the seam's `read` verb rather than a raw
    # Path.read_text — same bytes-mode utf-8 decode DeviceLocalBackend.read
    # always did underneath, just called through the seam.
    from storage_device_local import DeviceLocalBackend  # noqa: E402
    backend = DeviceLocalBackend(root=vault)
    for md_path in _iter_entry_paths(vault, include_inbox=include_inbox, include_archive=include_archive):
        if deadline is not None and time.monotonic() >= deadline:
            break
        # Broad catch on file read: OSError for IO problems, UnicodeDecodeError
        # for invalid UTF-8 (rare but possible if an entry was hand-edited in
        # a non-UTF-8 editor or a cross-platform sync corrupted the encoding).
        # Skip the entry rather than crash the whole walk.
        try:
            content = _read_entry(md_path, vault, backend)
        except (OSError, UnicodeDecodeError):
            continue
        fm, body = _parse_frontmatter(content)
        if _unserved(fm, include_archive=include_archive):
            continue
        if filter_criteria and not _entry_matches_filter(fm, filter_criteria):
            continue
        slug = md_path.stem
        tags = fm.get("tags", "")
        # Searchable text: slug + tags + first 500 chars of body. Keeps
        # the scoring cheap; tail content rarely changes search relevance
        # for short MemoryVault entries (typical entry < 2 KB).
        searchable = (slug + " " + tags + " " + body[:500]).lower()
        score = sum(1 for t in query_tokens if t in searchable)
        if score > 0:
            rel = _vault_rel(md_path, vault)
            results[rel] = score
    return results


def _bm25_search(
    vault: Path,
    query_tokens: list[str],
    *,
    deadline: float | None = None,
    include_inbox: bool = False,
    include_archive: bool = False,
    filter_criteria: dict[str, str] | None = None,
    status: dict | None = None,
) -> dict[str, float]:
    """BM25 lexical scoring (V6-3, PLAN-wave-e-v6-index task 5) — replaces
    `_grep_search`'s raw substring-count as the lexical stream RRF fuses.

    Same walk, same exclusions (`status: superseded`, `_archive/`, `--filter`
    criteria) as `_grep_search` — only the scoring changes: proper term-
    frequency saturation (k1) + document-length normalization (b) + inverse
    document frequency, computed over this query's own matched-candidate set
    (a single-walk approximation — a persistent corpus-wide IDF index is a
    separate future build; this keeps the same one-walk cost `_grep_search`
    already had). Query and
    document tokens are both stemmed (`_stem`) before matching.

    Returns {relative_path_posix: bm25_score}, score > 0 only.

    `status`, when passed, is populated with `{"complete": bool, "walked": int,
    "total": int}`. `complete` is False when `deadline` cut the corpus walk
    short, and the caller is expected to DISCARD the results in that case
    rather than treat them as partial (GH #92).

    Why a truncated walk is not usable as "partial results": IDF and `avgdl`
    are both computed over the candidate set this walk actually reached, so
    stopping early does not yield a prefix of the full ranking — it yields a
    differently-scored ranking over an arbitrary, walk-order-determined
    subset. On a 1745-entry vault a 300ms budget reaches roughly the first 70
    candidates, and the top hits it reports are simply whichever entries the
    directory walk happened to visit first.
    """
    if status is not None:
        status.update({"complete": True, "walked": 0, "total": 0})
    if not query_tokens:
        return {}
    stemmed_query = [_stem(t) for t in query_tokens]

    try:
        import chunking  # type: ignore
    except ImportError:
        chunking = None  # type: ignore

    from storage_device_local import DeviceLocalBackend  # noqa: E402
    backend = DeviceLocalBackend(root=vault)

    # V6-10 (task 6): chunk-level term counts, scored per-chunk and
    # aggregated per-doc by max-passage (the doc's BM25 score is its best
    # chunk's score) — replaces the old fixed `body[:500]` window, which
    # silently missed any relevant passage past the first 500 characters
    # of a long entry (task 5's eval traced real recall gaps to exactly
    # this). Document frequency (df) below is still doc-level (does ANY
    # chunk of this doc contain the term), the standard IDF semantics —
    # only the per-doc term-frequency scoring is now chunk-max'd.
    doc_chunk_counts: dict[str, list[dict[str, int]]] = {}
    doc_chunk_lengths: dict[str, list[int]] = {}
    all_chunk_lengths: list[int] = []
    entry_paths = _iter_entry_paths(
        vault, include_inbox=include_inbox, include_archive=include_archive
    )
    if status is not None:
        status["total"] = len(entry_paths)
    for walked, md_path in enumerate(entry_paths):
        if deadline is not None and time.monotonic() >= deadline:
            # Budget cut the walk short. Record it so the caller can discard
            # this ranking rather than present an arbitrary prefix as results.
            if status is not None:
                status.update({"complete": False, "walked": walked})
            break
        if status is not None:
            status["walked"] = walked + 1
        try:
            content = _read_entry(md_path, vault, backend)
        except (OSError, UnicodeDecodeError):
            continue
        fm, body = _parse_frontmatter(content)
        if _unserved(fm, include_archive=include_archive):
            continue
        if filter_criteria and not _entry_matches_filter(fm, filter_criteria):
            continue
        slug = md_path.stem
        tags = fm.get("tags", "")
        prefix = (slug + " " + tags + " ").lower()
        chunks = chunking.chunk_text(body) if chunking is not None else [body[:500]]

        chunk_counts_list: list[dict[str, int]] = []
        chunk_lengths_list: list[int] = []
        doc_has_any_query_term = False
        for chunk in chunks:
            chunk_tokens = [
                _stem(t) for t in re.split(r"[^a-z0-9]+", (prefix + chunk).lower())
                if len(t) >= _MIN_TOKEN_LEN
            ]
            if any(t in chunk_tokens for t in stemmed_query):
                doc_has_any_query_term = True
            counts: dict[str, int] = {}
            for t in chunk_tokens:
                counts[t] = counts.get(t, 0) + 1
            chunk_counts_list.append(counts)
            chunk_lengths_list.append(len(chunk_tokens))

        if not doc_has_any_query_term:
            continue  # only score candidates that share at least one stemmed term
        rel = _vault_rel(md_path, vault)
        doc_chunk_counts[rel] = chunk_counts_list
        doc_chunk_lengths[rel] = chunk_lengths_list
        # avgdl scope matches the pre-chunking implementation: computed over
        # the CANDIDATE set only (documents sharing >=1 stemmed query term),
        # not the whole corpus — a whole-corpus avgdl would be dominated by
        # the vault's many short single-paragraph notes, incorrectly
        # penalizing longer, more substantive candidates' chunk lengths
        # relative to a denominator they were never being compared against
        # before (caught by this task's own eval: it silently regressed
        # exactly the long-document case chunking was built to help).
        all_chunk_lengths.extend(chunk_lengths_list)

    if not doc_chunk_counts:
        return {}

    avgdl = sum(all_chunk_lengths) / len(all_chunk_lengths) if all_chunk_lengths else 1.0
    n_docs = len(doc_chunk_counts)

    # Document frequency per stemmed query term: how many DOCUMENTS (not
    # chunks) contain the term in at least one chunk — standard IDF.
    df: dict[str, int] = {}
    for term in set(stemmed_query):
        df[term] = sum(
            1 for chunk_list in doc_chunk_counts.values()
            if any(term in counts for counts in chunk_list)
        )

    results: dict[str, float] = {}
    for rel, chunk_counts_list in doc_chunk_counts.items():
        chunk_lengths_list = doc_chunk_lengths[rel]
        best_score = 0.0
        for counts, dl in zip(chunk_counts_list, chunk_lengths_list):
            dl = dl or 1
            score = 0.0
            for term in stemmed_query:
                tf = counts.get(term, 0)
                if tf == 0:
                    continue
                n_t = df.get(term, 0)
                # BM25 IDF (Robertson-Sparck-Jones, +1 smoothing to stay
                # non-negative when n_t is close to n_docs on a tiny set).
                idf = math.log((n_docs - n_t + 0.5) / (n_t + 0.5) + 1.0)
                score += idf * (tf * (BM25_K1 + 1)) / (tf + BM25_K1 * (1 - BM25_B + BM25_B * dl / avgdl))
            if score > best_score:
                best_score = score
        if best_score > 0:
            results[rel] = best_score
    return results


def _rrf_fuse(*rank_sources: dict[str, float], k: int = RRF_K) -> dict[str, float]:
    """Reciprocal Rank Fusion over any number of {path: raw_score} dicts
    (higher raw_score = more relevant, within each source). Each source is
    independently rank-ordered (1-indexed, ties broken by path for
    determinism), then contributes 1/(k + rank) to that path's fused score.
    Paths absent from a source simply don't receive that source's term.

    Returns {path: fused_score}, empty if every source is empty.
    """
    fused: dict[str, float] = {}
    for source in rank_sources:
        if not source:
            continue
        ordered = sorted(source.items(), key=lambda kv: (-kv[1], kv[0]))
        for rank, (path, _raw) in enumerate(ordered, start=1):
            fused[path] = fused.get(path, 0.0) + 1.0 / (k + rank)
    return fused


def _metadata_filter_only(
    vault: Path,
    criteria: dict[str, str],
    *,
    deadline: float | None = None,
    include_inbox: bool = False,
    include_archive: bool = False,
) -> list[str]:
    """MemoryOS fallback's last level (V6-3): an unranked `--filter`-only
    match, used only when BM25 produced no candidate for a query that does
    carry filter criteria. No relevance ranking — just
    "these entries match the filter," the same degrade sqlite-only browsing
    would be without any query text at all.
    """
    if not criteria:
        return []
    from storage_device_local import DeviceLocalBackend  # noqa: E402
    backend = DeviceLocalBackend(root=vault)
    out: list[str] = []
    for md_path in _iter_entry_paths(vault, include_inbox=include_inbox, include_archive=include_archive):
        if deadline is not None and time.monotonic() >= deadline:
            break
        try:
            content = _read_entry(md_path, vault, backend)
        except (OSError, UnicodeDecodeError):
            continue
        fm, _ = _parse_frontmatter(content)
        if _unserved(fm, include_archive=include_archive):
            continue
        if _entry_matches_filter(fm, criteria):
            out.append(_vault_rel(md_path, vault))
    return out


# -----------------------------------------------------------------------------
# V6-11 --filter path (agentm-memory-index.md): a `--filter` expression parses
# to a set of frontmatter criteria the corpus walk applies as it goes. This
# compiled to a SQL WHERE joined with a vector MATCH while the vector index
# existed; the walk was always the fallback for that path and is now the only
# implementation, applying the same criteria.
# -----------------------------------------------------------------------------

class FilterError(ValueError):
    """A `--filter` expression is malformed or names an unknown key."""


# Supported filter keys -> the frontmatter field each one matches. `tag` is
# special-cased (membership in the `tags` list, not an equality match) and so
# is absent here; `parse_filter` allows it explicitly.
_FILTER_FIELD_MAP: dict[str, str] = {
    "kind": "kind", "project": "project", "status": "status", "group": "group_name",
}


def parse_filter(expr: str | None) -> dict[str, str]:
    """"tag=security AND project=sherwood" -> {"tag": "security", "project":
    "sherwood"}. AND-only (per the design's own example); `{}` for an empty
    expression. Raises `FilterError` on a malformed clause or an unknown key
    — fail loud at parse time, not silently drop half the filter."""
    if not expr or not expr.strip():
        return {}
    criteria: dict[str, str] = {}
    for clause in re.split(r"(?i)\s+AND\s+", expr.strip()):
        clause = clause.strip()
        if not clause:
            continue
        if "=" not in clause:
            raise FilterError(f"malformed filter clause: {clause!r} (expected key=value)")
        key, _, value = clause.partition("=")
        key = key.strip().lower()
        value = value.strip().strip("'\"")
        if key != "tag" and key not in _FILTER_FIELD_MAP:
            raise FilterError(
                f"unknown filter key: {key!r} (supported: tag, "
                + ", ".join(_FILTER_FIELD_MAP) + ")"
            )
        criteria[key] = value
    return criteria


_PROJECTS_GROUP_PREFIX = "desk/projects/"
# Filing-v2 2b: notes written into the vault-root `projects/` space carry a
# vault-root-relative group; notes moved from desk/projects keep the group
# they were stamped with (moves never rewrite frontmatter). Both derive.
_ROOT_PROJECTS_GROUP_PREFIX = "projects/"
# …and the lowercase form a root-space note is STAMPED with (group values
# are kebab; save.py maps `projects/<slug>` onto the projects/ directory).
_ROOT_PROJECTS_GROUP_STAMP = "projects/"


def _derive_project(group_value: str) -> str | None:
    """`desk/projects/<slug>/...` -> `<slug>`; None for any other group.

    The slug is taken as the first segment after the projects space rather than
    at a fixed index. The space gained a level at the stage-2 migration, and an
    index that happened to be right for `projects/<slug>` silently returned the
    literal "projects" for `desk/projects/<slug>` — a filter that matches
    nothing rather than one that errors.
    """
    if not group_value:
        return None
    for prefix in (_PROJECTS_GROUP_PREFIX, _ROOT_PROJECTS_GROUP_PREFIX, _ROOT_PROJECTS_GROUP_STAMP):
        if group_value.startswith(prefix):
            slug = group_value[len(prefix):].split("/", 1)[0]
            return slug or None
    return None


def _entry_matches_filter(fm: dict[str, str], criteria: dict[str, str]) -> bool:
    """Apply `criteria` (from `parse_filter`) to a grep-walked entry's
    frontmatter — the fallback path's equivalent of the SQL WHERE."""
    for key, value in criteria.items():
        if key == "tag":
            if f'"{value}"' not in fm.get("tags", "") and value not in fm.get("tags", ""):
                return False
        elif key == "project":
            if _derive_project(fm.get("group", "")) != value:
                return False
        elif key in ("kind", "type"):
            # One slot, two field names, while the collapse runs. Asking for
            # either spelling matches a note written in either — a filter that
            # read only the field it was asked about would silently return half
            # the corpus, and "half" is indistinguishable from "all there is".
            written = fm.get("type") or fm.get("kind")
            if written != value:
                return False
        else:
            field = "group" if key == "group" else key
            if fm.get(field) != value:
                return False
    return True


def query(
    *,
    vault: Path,
    query_text: str,
    k: int = DEFAULT_K,
    dedup_paths: set[str] | None = None,
    include_inbox: bool = False,
    include_archive: bool = False,
    deadline: float | None = None,
    filter_expr: str | None = None,
    status: dict | None = None,
    project: str | None = None,
    admit_traces: bool = True,
    exclusion: recall_exclusion.Exclusion = recall_exclusion.NONE,
    stderr=sys.stderr,
) -> list[dict]:
    """Run the in-process recall engine.

    Steps (recall-loop.md §recall-engine, minus the vector stream this
    engine fused with until that stack was removed):
      1. Tokenize query (lightweight; doesn't need to be in budget).
      2. BM25 corpus walk — score each entry; filter `status: superseded`;
         respect the `_inbox/` and `_archive/` flags.
      3. Rank-normalize via RRF, then apply the altitude boost and the
         lifecycle decay multiplier.
      4. Dedup against `dedup_paths` (typically the always-load set);
         sort by combined score; return top-k.

    Returns a list of dicts:
        [{"path": "<vault-relative-POSIX>", "slug": "<slug>",
          "sim": 0.0, "keyword": <float>, "combined": <float>}, ...]
    sorted by combined score descending. `sim` is retained at zero for
    result-shape compatibility with `trace` and the recall counter; nothing
    computes a similarity any more.

    `filter_expr` (V6-11 recall, agentm-memory-index.md): a
    `tag=security AND project=sherwood`-shaped expression, applied by the
    corpus walk as it goes. Raises `FilterError` on a malformed expression —
    fail loud at parse time, before the search runs.

    Stream admission (GH #92). The walk runs to completion or does not
    contribute: a corpus walk cut short by the deadline has its results
    DISCARDED rather than returned. The alternative — ranking whatever the
    walk reached — silently returns an arbitrary walk-order-determined
    ranking that is indistinguishable from a real one. `status`, when passed,
    records what it did so the caller can tell the operator "found nothing"
    apart from "could not search".
    """
    if status is not None:
        status.update({"lexical": {}, "searched": False})
    if dedup_paths is None:
        dedup_paths = set()
    if not query_text or not query_text.strip():
        return []
    query_tokens = _tokenize(query_text)
    criteria = parse_filter(filter_expr)

    # BM25 lexical search — independently scored. This is a full corpus walk:
    # it costs roughly 3050ms on a 1745-entry vault, NOT the "<50ms" an
    # earlier version of this comment claimed (that figure was measured on a
    # sub-100-entry vault and never revisited as the corpus grew).
    #
    # It is therefore normal for this half to be cut short by an interactive
    # budget. When that happens its results are DISCARDED, not fused — see
    # `_bm25_search`'s docstring for why a truncated walk is a differently-
    # scored ranking rather than a partial one (GH #92).
    bm25_status: dict = {"complete": True, "walked": 0, "total": 0}
    bm25_results = _bm25_search(
        vault, query_tokens, deadline=deadline, include_inbox=include_inbox,
        include_archive=include_archive, filter_criteria=criteria,
        status=bm25_status,
    )
    if not bm25_status["complete"]:
        print(
            f"[recall.query] lexical search discarded: the corpus walk reached "
            f"{bm25_status['walked']} of {bm25_status['total']} entries before the "
            f"time budget elapsed, and a partial walk produces an arbitrary "
            f"ranking rather than a partial one",
            file=stderr,
        )
        bm25_results = {}
    if status is not None:
        status["lexical"] = dict(bm25_status)
        status["searched"] = bm25_status["complete"]

    # V6-3 (PLAN-wave-e-v6-index task 5): RRF fusion replaces the old
    # weighted-sum merge (sim × 0.85 + keyword × 0.05). The cascade used to
    # choose between a vector stream and this one; since the vector stack was
    # removed there is a single ranked stream, and RRF over one source is just
    # a rank normalization of it — kept rather than inlined so the metadata-
    # filter-only fallback below still sits behind the same shape.
    if bm25_results:
        fused = _rrf_fuse(bm25_results)
    elif criteria:
        # Level 4: neither ranked signal produced anything -- an unranked
        # metadata-filter-only match (the SQLite-tier fallback).
        fused = {p: 0.0 for p in _metadata_filter_only(
            vault, criteria, deadline=deadline, include_inbox=include_inbox,
            include_archive=include_archive,
        )}
    else:
        fused = {}

    # Tencent abstraction-altitude: boost _index/_summary anchor entries so
    # the abstracted layer surfaces first when relevant, without a second
    # query phase.
    for path in list(fused.keys()):
        if Path(path).stem in _ALTITUDE_ANCHOR_SLUGS:
            fused[path] = fused[path] + _ALTITUDE_BOOST

    # V6-12 (task 6, time-weighted retrieval): decay_score multiplies the
    # fused RRF score for every candidate, not just a post-hoc top-k tag —
    # a stale volatile-tier note should rank lower than an equally-relevant
    # fresh one. Read once per candidate (bounded by the fused candidate
    # set BM25/vec already narrowed down to, not the whole corpus) rather
    # than per top-k result, since lifecycle now has to influence *which*
    # entries make the top-k, not just how they're labeled after.
    try:
        import lifecycle  # type: ignore
    except ImportError:
        lifecycle = None  # type: ignore

    all_paths = set(fused.keys())
    # The lessons among the top k candidates: a stamped card is demoted only
    # beside one, and only a lesson this arm would hand on counts as beside it
    # (the daemon's top-k window, task 182 #801). The keyword arm returns every
    # note sharing any query term, so "anywhere among the candidates" let a
    # lesson matching one weak word demote its card.
    top_k = sorted(all_paths, key=lambda p: (-fused[p], p))[:max(k, 1)]
    present_lessons = {Path(p).stem for p in top_k if "/crystallized/" in "/" + p}
    # One contract read for the whole ranking pass, not one per candidate.
    _, dampened_areas = _contract_areas()
    always_load = _always_load_areas()
    merged: list[dict] = []
    for path in all_paths:
        if path in dedup_paths:
            continue
        # The contract's `always_load_areas`, dropped before ranking. The
        # session read every file under `standards/` whole at start, so a hit
        # there is a second copy — and the filing contract is fifteen kilobytes
        # of it. Exclusion rather than a dedupe in the caller, because a dedupe
        # has to be repeated in every reader and one of them forgets: the
        # prompt hook's own set covered `memory/_always-load/` and not
        # `standards/`, which is how the double injection got in.
        if _in_always_load_area(path, vault, always_load):
            continue
        # No embedding stands behind any hit now that the vector stack is
        # gone, so zero is the true value rather than a failed match — the
        # same reasoning the daemon path already applies to its own hits.
        # The key stays for result-shape compatibility with `trace` and the
        # recall counter; `_format_recall_result` declines to print it.
        sim = 0.0
        keyword = bm25_results.get(path, 0.0)
        slug = Path(path).stem

        lifecycle_tier = None
        decay_score = 1.0
        try:
            content = (vault / path).read_text(encoding="utf-8")
            fm, _ = _parse_frontmatter(content)
        except (OSError, UnicodeDecodeError):
            fm = {}
        # The trace rule, on the arm that has the frontmatter in hand already.
        # Before the sort and the cut below, so a dropped trace leaves a slot
        # for a real hit rather than shortening the injection.
        if not admit_traces and fm.get("kind") == SESSION_TRACE_KIND:
            continue
        # The session's recall_excludes rule, here for the same reason.
        if exclusion.hides(path, fm.get("project")):
            continue
        if lifecycle is not None:
            lifecycle_tier = lifecycle.lifecycle_tier_for(fm, path)
            decay_score = lifecycle.compute_decay_score(vault, slug, fm, path)
        # The lifecycle axis as the daemon ranks it: a dormant note below its
        # active twin, an archived note (here only on the explicit archive
        # query) below both, multiplicatively, never dropped. `pinned` is not
        # a lift — nothing here multiplies above 1.0 — it is the absence of a
        # demotion.
        lifecycle_value = _lifecycle_of(fm)
        demoted = lifecycle_value in _DEMOTED_LIFECYCLES
        if demoted:
            decay_score *= _LIFECYCLE_DEMOTION
        # The lesson this card taught, once one has been written.
        decay_score *= _stamp_demotion(fm, present_lessons)
        # The filing axis, multiplicatively and independently: a dormant
        # unfiled capture takes both, which is what the daemon does too.
        status_value = _status_of(fm)
        status_demoted = status_value in _DEMOTED_STATUSES
        if status_demoted:
            decay_score *= _STATUS_DEMOTION
        # The session's project: every card it does not match takes the mild
        # dampening that is the session's own cards' lift (agentm-vault plan 09).
        if project and _project_of(fm) != project.strip().lower():
            decay_score *= _PROJECT_MISMATCH
        # Where the note sits: a dampened area, the archive family, or both.
        # This arm had neither until the axis-per-space landing — `personal/`
        # ranked here at full weight and at x0.30 in the daemon, and an
        # `_archive/` note was invisible here and merely quiet there.
        decay_score *= _area_demotion(path, vault, dampened_areas)

        combined = fused[path] * decay_score

        entry = {
            "path": path,
            "slug": slug,
            "sim": sim,
            "keyword": keyword,
            "combined": combined,
        }
        if lifecycle_tier is not None:
            entry["lifecycle_tier"] = lifecycle_tier
            entry["decay_score"] = decay_score
        if demoted:
            entry["lifecycle"] = lifecycle_value
            entry["decay_score"] = decay_score
        if status_demoted:
            entry["status"] = status_value
            entry["decay_score"] = decay_score
        merged.append(entry)
    # Sort by combined desc, tiebreak by sim desc then path asc.
    merged.sort(key=lambda r: (-r["combined"], -r["sim"], r["path"]))
    return merged[:k]


def _hit_space(rel_path: str) -> str:
    """Which top-level space a hit's vault-relative path falls under.

    The daemon's dense arm covers three named spaces — `memory/`, `desk/`,
    `external/`, the scope task 2 landed — but the lexical arms range over the
    whole indexed tree, so a hit can fall outside those three (`_meta/`, for
    instance). Reporting the literal first path segment either way is more
    honest than forcing an unmatched hit into one of the three names; it is
    also the metadata task 5's injection policy asks for regardless of which
    arm actually found this particular hit.
    """
    parts = PurePosixPath(rel_path).parts
    return parts[0] if parts else "?"


# The card's readable head, for `/memory search` (agentm-vault § Surfaces).
#
# The eleven fields in the card's own order, which is the order the operator
# reads a note in. The daemon's `agentmd search -json` fills them from the file
# at serve time and this prints what it returns; where no daemon answers, the
# in-process arm's own frontmatter parse fills the same fields, so the shell
# surface says the same thing either way.
#
# Never the body, which the reader opens the file for, and never `why`, which is
# the reason the operator kept the note — written for them, not about it.
HEAD_FIELDS = ("title", "type", "kind", "summary", "importance", "status",
               "lifecycle", "project")


def format_head(hit: dict) -> str:
    """One hit as a screen rather than an address."""
    title = (hit.get("title") or "").strip()
    if not title:
        title = Path(hit.get("path", "?")).stem
    lines = [title]
    facets = []
    if hit.get("type"):
        facets.append(str(hit["type"]))
    elif hit.get("kind"):
        facets.append(str(hit["kind"]))
    if hit.get("importance"):
        facets.append(f"importance {hit['importance']}")
    if hit.get("status"):
        facets.append(str(hit["status"]))
    # `lifecycle: active` is what every filing stamps; printing it on every hit
    # hides the `dormant` a reader actually needs to see.
    if hit.get("lifecycle") and hit["lifecycle"] != "active":
        facets.append(str(hit["lifecycle"]))
    if hit.get("project"):
        facets.append(f"project {hit['project']}")
    if facets:
        lines.append("   " + " · ".join(facets))
    if hit.get("summary"):
        lines.append("   " + str(hit["summary"]))
    lines.append("   " + str(hit.get("path", "?")))
    score = hit.get("score", hit.get("combined"))
    if score is not None:
        try:
            lines.append(f"   score {float(score):.4f}")
        except (TypeError, ValueError):
            pass
    if hit.get("snippet"):
        lines.append("   " + str(hit["snippet"]))
    return "\n".join(lines)


def _score_floor(result: dict, *, small_vault: bool = False) -> float:
    """The score a hit must reach to be sent, or 0.0 when it has no floor.

    Only the daemon's scores have a known scale; the in-process engine's
    sim-plus-keyword merge is left alone. A lexical hit has no floor in a
    small vault (see `SMALL_VAULT_NOTES`).
    """
    if result.get("source") != "daemon":
        return 0.0
    try:
        scale = float(os.environ.get("RECALL_SCORE_FLOOR_SCALE", "1"))
    except ValueError:
        scale = 1.0
    if scale <= 0:
        return 0.0
    if result.get("mode") == "lexical":
        return 0.0 if small_vault else SCORE_FLOOR_LEXICAL * scale
    return SCORE_FLOOR_HYBRID * scale


def _is_small_vault(vault: Path, daemon_root: str | None = None) -> bool:
    """Whether the daemon's index holds fewer than `SMALL_VAULT_NOTES` notes.

    BM25 weighs a word against every note the daemon indexed, so that is the
    count that matters, and the daemon indexes from its own root: the Obsidian
    root on a nested install, which holds the operator's own folders as well as
    the memory root. `daemon_root` is that root as `_daemon_search` found it;
    without it, the Obsidian root of a nested layout, else the memory root.
    Counts `.md` files, skipping hidden folders, and stops at the limit, so a
    large vault costs a few directory reads. A folder it cannot read counts as
    nothing.
    """
    vault = Path(vault)
    if daemon_root:
        root = Path(daemon_root)
    elif (vault.parent / ".obsidian").is_dir() and not (vault / ".obsidian").is_dir():
        root = vault.parent
    else:
        root = vault
    count = 0
    for _dir, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        count += sum(1 for f in files if f.endswith(".md"))
        if count >= SMALL_VAULT_NOTES:
            return False
    return True


def _one_line(text: str, limit: int = SUMMARY_MAX_CHARS) -> str:
    """`text` folded to one line and cut at a word to `limit` characters."""
    line = _redact(" ".join(str(text or "").split()))
    if len(line) <= limit:
        return line
    cut = line[: limit - 1]
    space = cut.rfind(" ")
    return (cut[:space] if space > limit // 2 else cut).rstrip(" ,;:—-") + "…"


def _first_prose_line(body: str) -> str:
    """The first paragraph of a body that reads as prose, on one line.

    Skips headings, rules, quotes, lists and fences before it, and stops at the
    first blank line after it starts.
    """
    in_fence = False
    got: list[str] = []
    for raw in (body or "").splitlines():
        line = raw.strip()
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if not line:
            if got:
                break
            continue
        if not got and (line[0] in "#>|-_*[<" or line.startswith("---")):
            continue
        got.append(line)
    return " ".join(got)


def _format_recall_pointer(result: dict, body: str, fm: dict[str, str]) -> str:
    """One recall hit as a pointer: header, then title, path and a one-line summary.

    The header is the one every recall hit has always had (slug, kind, the score
    and the engine's mode, the space, tags), so a reader sees why the note was
    recalled and what it is. Under it, where the note's body used to be, goes one
    line: the note's title, its path and a one-line summary. The body is not
    sent. On Claude Code a hook's output over 10,000 characters is replaced by a
    ~2 KB preview, and five whole notes passed that limit on 1,075 of 1,191
    injections in 14 days; a pointer is what fits, and the model opens the note
    when the line says it matters. The title and summary come from the daemon's
    answer when it sent them, else from the note's own frontmatter, else the
    file name and the first line of prose.
    """
    path = str(result.get("path", "?"))
    title = _one_line(result.get("title") or fm.get("title") or "", 120) or Path(path).stem
    summary = _one_line(result.get("summary") or fm.get("summary") or _first_prose_line(body))
    line = f"**{title}** — `{path}`"
    if summary:
        line += f" — {summary}"
    return _format_recall_result(result, line, fm)


def _format_recall_result(
    result: dict,
    body: str,
    fm: dict[str, str],
    *,
    excerpt_of_tokens: int | None = None,
) -> str:
    """Format a single recall result for stdout injection.

    Header includes slug + kind + the ranking evidence so the agent sees why
    this entry was recalled. Body follows verbatim (frontmatter stripped by
    caller).

    Neither engine reports a similarity score in the `sim` sense. Quoting one
    would be a small lie that reads as a real signal: the in-process engine
    fuses no vector stream at all, and a daemon hit's `score` is an RRF-fused
    rank (or a raw BM25 rank in `and`/`fusion`), never a cosine — so a `sim` of
    0.00 would look like a semantic match that failed rather than one that was
    never computed that way. A daemon-sourced hit instead carries `mode`
    (`hybrid` when the dense arm actually had a vector to fuse with, `lexical`
    when it degraded mid-query — see `_daemon_search`) and its `space`
    (`memory`/`desk`/`external`/…), per the hook cutover's injection policy:
    label what a hit is, rather than asserting it is correct.
    """
    kind = fm.get("kind", "unknown")
    tags = fm.get("tags", "")
    if result.get("source") == "daemon":
        score = result.get("score", result.get("combined", 0.0))
        mode = result.get("mode", "lexical")
        header = f"### {result['slug']} (kind: {kind}, score={score:.2f} daemon-{mode}"
        header += f", space: {_hit_space(result.get('path', ''))}"
    else:
        header = (
            f"### {result['slug']} (kind: {kind}, "
            f"keywords={result['keyword']}"
        )
    if tags and tags not in {"[]", ""}:
        header += f", tags: {tags}"
    if "lifecycle_tier" in result:
        header += f", tier: {result['lifecycle_tier']}"
    if result.get("external"):
        header += ", outside the memory root"
    if excerpt_of_tokens is not None:
        header += f", excerpt of ~{excerpt_of_tokens:,} tokens"
    header += ")"
    return f"{header}\n\n{body.strip()}"


def _build_excerpt_block(
    result: dict,
    fm: dict[str, str],
    body: str,
    *,
    allowance_tokens: int,
    full_tokens: int,
    token_budget: int,
) -> str | None:
    """Build a partial block for a hit that will not fit whole.

    Composition, in the order the agent reads it: the marker, so "this is
    partial" arrives before the content; then the daemon's match snippet when
    there is one, because it is centred on the region that matched and a head
    excerpt of a long append-only log is centred on its oldest lines instead;
    then as much of the entry's opening as the allowance still affords, which
    at least says what the document is.

    Returns None when the allowance cannot cover the marker and header, so the
    caller omits the entry rather than emitting a block that is all frame.
    """
    marker = (
        f"{_EXCERPT_MARKER} — this entry is ~{full_tokens:,} tokens, past this "
        f"recall's {token_budget:,}-token budget. Read "
        f"`{result.get('path', '?')}` in the vault for anything not shown here."
    )
    parts = [marker]
    snippet = (result.get("snippet") or "").strip()
    if snippet:
        parts.append(f"**Matched here:** {snippet}")

    scaffold = _format_recall_result(
        result, "\n\n".join(parts), fm, excerpt_of_tokens=full_tokens
    )
    # Reserve the separator and ellipsis the body append costs, so the finished
    # block lands under the allowance rather than one rounding away from it.
    remaining = allowance_tokens - _estimate_tokens(scaffold) - 4
    if remaining <= 0:
        return None
    head = _truncate_to_tokens(body.strip(), remaining)
    if head:
        parts.append(head + " …")
    return _format_recall_result(
        result, "\n\n".join(parts), fm, excerpt_of_tokens=full_tokens
    )


def trace(
    *,
    slug: str,
    n: int = 3,
    history_path: "Path | None" = None,
    stdout=sys.stdout,
) -> int:
    """Print the N most recent recall events that surfaced `slug`, with the
    evidence recall-trace (Loose Ends Release 8) captures at recall time —
    "why did this memory surface," durable past the session that surfaced it.

    Reads the whole ledger and filters, most-recent-first. Deliberately not
    a reverse-chunked scan: the design's own sizing (1,422 rows / 167KB at
    13 days, ~5x row growth from `hits`) doesn't warrant one yet — re-audit
    at ~50MB or a >1s read, per the design doc's named trigger.

    Degrades honestly, one explicit printed line per case, never silence:
      - no ledger file at all
      - `slug` never appears in any event's `hit_slugs` ("never recalled")
      - `slug` appears in `hit_slugs` but that event predates trace capture
        (no matching `hits` entry) — reported per-event, not folded into
        the "never recalled" case, since it WAS recalled, just before this
        feature existed to record why.

    A single event can legitimately contribute more than one match — two
    entries sharing a slug (duplicate basenames are real in a live vault;
    see recall.py's own `_ALTITUDE_ANCHOR_SLUGS`) can both appear in one
    recall's `hits`. `n` counts rendered matches, not events, so that case
    shows both rather than silently picking one.

    Returns 0 always — a CLI reader, never treated as a hook whose failure
    should block anything.
    """
    import recall_counter  # noqa: E402 — lazy, mirrors this module's other cross-file imports

    path = history_path if history_path is not None else recall_counter.default_history_path()
    if not path.is_file():
        print(
            f"[memory-recall trace] no recall ledger found at {path} — nothing recorded yet",
            file=stdout,
        )
        return 0

    try:
        raw_lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as e:
        print(
            f"[memory-recall trace] ledger at {path} is unreadable ({type(e).__name__}) — nothing to show",
            file=stdout,
        )
        return 0

    matches: list[tuple[str, dict | None]] = []
    ever_recalled = False
    for line in raw_lines:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        # A ledger line can be syntactically valid JSON without being the
        # object shape every row is written as (e.g. a bare list or scalar).
        # Skip rather than let `.get` raise -- same degraded-graceful
        # discipline as the JSONDecodeError guard above, just for a shape
        # error instead of a syntax one.
        if not isinstance(row, dict):
            continue
        if slug not in row.get("hit_slugs", []):
            continue
        ever_recalled = True
        ts = row.get("ts", "?")
        matched_hits = [
            h for h in (row.get("hits") or [])
            if isinstance(h, dict) and h.get("slug") == slug
        ]
        if matched_hits:
            matches.extend((ts, h) for h in matched_hits)
        else:
            # In hit_slugs but no `hits` entry — this event predates trace
            # capture (recall_counter.record_recall's `hits` param is
            # optional; older rows simply never had it).
            matches.append((ts, None))

    if not ever_recalled:
        print(
            f"[memory-recall trace] '{slug}' was never recalled (no matching event in {path})",
            file=stdout,
        )
        return 0

    matches.reverse()  # ledger is append-only → reversed read order is most-recent-first
    shown = matches[: max(n, 0)]
    for ts, hit in shown:
        if hit is None:
            print(
                f"### {slug} @ {ts}\n\nrecalled before trace capture landed — no evidence recorded for this event.\n",
                file=stdout,
            )
            continue
        header = f"### {slug} @ {ts} (path: {hit.get('path', '?')}"
        if "sim" in hit:
            header += f", sim={hit['sim']:.2f}"
        if "keyword" in hit:
            header += f", keyword={hit['keyword']:.1f}"
        if "combined" in hit:
            header += f", combined={hit['combined']:.4f}"
        if "rank" in hit:
            header += f", rank={hit['rank']}"
        if "lifecycle_tier" in hit:
            header += f", tier: {hit['lifecycle_tier']}"
        header += ")"
        print(header, file=stdout)
    remaining = len(matches) - len(shown)
    if remaining > 0:
        print(
            f"\n... {remaining} more recall event(s) for '{slug}' not shown (pass -n to see more)",
            file=stdout,
        )
    return 0


# --- temporal bound extraction (task 5.5, hybrid-retrieval plan) -----------
# Deterministic date-phrase extraction feeding the `-after`/`-before` bounds
# `agentmd search` already accepts (index.Query.After/Before, search.go) but
# the hook never set on its own. Re-scoped as non-regression, not a recall
# rung: a date bound is a filter, not a retrieval channel — applied to a
# query that already succeeds it either changes nothing or removes the
# answer, so a wrong bound is strictly worse than none. Every pattern below
# is built to abstain, not to guess.
_MONTH_NAMES: dict[str, int] = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}
_MONTH_ALTERNATION = "|".join(sorted(_MONTH_NAMES, key=len, reverse=True))


def _month_start(year: int, month: int) -> date:
    return date(year, month, 1)


def _add_months(d: date, months: int) -> date:
    # Every caller hands this a day-1 date, so plain month/year rollover
    # arithmetic is exact — no need to worry about a day that doesn't exist
    # in the target month.
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    return date(y, m, 1)


def _resolve_month_year(month: int, year: int | None, today: date) -> tuple[int, int]:
    """A bare month name with no year needs one inferred. A note can never be
    captured in the future, so a month that has not started yet this year
    almost certainly means last year's — otherwise this year's."""
    if year is not None:
        return year, month
    y = today.year
    if month > today.month:
        y -= 1
    return y, month


def _extract_temporal_bound(
    text: str, *, now: datetime | None = None
) -> tuple[str, str] | None:
    """Deterministically resolve one calendar bound from a natural-language
    prompt, or abstain with None.

    Returns `(after, before)` as `YYYY-MM-DD` strings, ready for the daemon's
    own `-after`/`-before` flags — `after` is inclusive of that day, `before`
    is exclusive, matching `normalizeBound`'s documented semantics (search.go)
    exactly, so nothing is reformatted on the Go side. `before` is `""` when
    the phrase has no natural upper bound ("since March" means March onward,
    not March alone) — `normalizeBound("")` is itself "no bound", so an empty
    string here reaches Go as absence, not as a literal empty-string date.

    No model, no network: a fixed set of regexes plus calendar arithmetic on
    `datetime.date`, priced in microseconds. Deliberately narrow — this
    recognizes the phrase shapes task 5.5 was scoped around ("last week", "in
    June", "yesterday", "since March", "in 2026") and their closest
    unambiguous siblings (today, this/last week/month/year, since <ISO date>,
    a bounded past-N days/weeks/months). Anything else abstains, including
    every "when did I ...", "how long has it been since my last ...", "the
    last time we ..." shape in this plan's own gold set: those ASK for a
    date, they do not SUPPLY one to bound with, and the fix for an
    unanswerable "when" is retrieval finding the note, not a filter that
    presupposes its answer. That is also the plan's own worked example —
    "when did I decide X" bounds nothing, "what did I decide last week"
    bounds something — realized here as two disjoint phrase classes rather
    than a judgment call at runtime.

    Content vs. constraint: every trigger ("in", "since", "last", "this",
    "past") must sit immediately before the date token, with nothing between
    them. "in June" bounds; "the June release" does not match at all — no
    trigger word precedes "June" — which is what keeps a topic label from
    being misread as a capture-date constraint. The residual case adjacency
    cannot separate — a trigger word used conversationally rather than
    temporally, e.g. "interested in June's numbers" — is a known, accepted
    risk named in the task's close-out; the non-regression measurement that
    ships alongside this function is the real backstop, not this heuristic
    alone.

    A resolved `after` later than `now`'s own date is refused outright:
    nothing is ever captured in the future, so a bound of that shape could
    only guarantee zero hits, which is worse than not bounding at all.

    `now` is the reference instant every relative phrase resolves against —
    injectable so tests are never time-dependent; defaults to the real UTC
    instant. Bounds are computed in UTC throughout, matching capturedFormat's
    own UTC convention (index.go) — the same "no client timezone available"
    choice `normalizeBound` already makes for a bare date.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    today = now.date()
    t = text.lower()

    def ok(after_d: date) -> bool:
        return after_d <= today

    def iso(d: date) -> str:
        return d.strftime("%Y-%m-%d")

    week_start = today - timedelta(days=today.weekday())  # Monday, ISO-style
    this_month = _month_start(today.year, today.month)
    this_year = date(today.year, 1, 1)

    relative_after: dict[str, date] = {
        "today": today,
        "yesterday": today - timedelta(days=1),
        "this week": week_start,
        "last week": week_start - timedelta(days=7),
        "this month": this_month,
        "last month": _add_months(this_month, -1),
        "this year": this_year,
        "last year": date(today.year - 1, 1, 1),
    }
    relative_before: dict[str, date] = {
        "today": today + timedelta(days=1),
        "yesterday": today,
        "this week": week_start + timedelta(days=7),
        "last week": week_start,
        "this month": _add_months(this_month, 1),
        "last month": this_month,
        "this year": date(today.year + 1, 1, 1),
        "last year": this_year,
    }
    # Longest phrase first so "this week" is tried before a hypothetical
    # shorter alternative could shadow it — not load-bearing today (no
    # relative phrase here is a prefix of another) but cheap to keep true.
    phrase_re = "|".join(
        k.replace(" ", r"\s+") for k in sorted(relative_after, key=len, reverse=True)
    )

    # Priority order matters: "since <phrase>" must be checked before the
    # bare phrase table below it, because "last week" is a literal substring
    # of "since last week" and the bare check would otherwise fire first and
    # hand back a closed range where the open one ("since" = onward, no
    # upper bound) is what the word actually means.

    m = re.search(r"\bsince\s+(\d{4}-\d{2}-\d{2})\b", t)
    if m:
        try:
            after_d = datetime.strptime(m.group(1), "%Y-%m-%d").date()
        except ValueError:
            return None
        return (iso(after_d), "") if ok(after_d) else None

    m = re.search(r"\bsince\s+(" + phrase_re + r")\b", t)
    if m:
        after_d = relative_after[re.sub(r"\s+", " ", m.group(1))]
        return (iso(after_d), "") if ok(after_d) else None

    m = re.search(r"\bsince\s+(" + _MONTH_ALTERNATION + r")\b(?:\s+(\d{4}))?", t)
    if m:
        y, mo = _resolve_month_year(_MONTH_NAMES[m.group(1)],
                                     int(m.group(2)) if m.group(2) else None, today)
        after_d = date(y, mo, 1)
        return (iso(after_d), "") if ok(after_d) else None

    m = re.search(r"\bsince\s+(\d{4})\b", t)
    if m:
        after_d = date(int(m.group(1)), 1, 1)
        return (iso(after_d), "") if ok(after_d) else None

    # Bare relative phrases: both a lower and an upper bound.
    m = re.search(r"\b(" + phrase_re + r")\b", t)
    if m:
        key = re.sub(r"\s+", " ", m.group(1))
        after_d = relative_after[key]
        return (iso(after_d), iso(relative_before[key])) if ok(after_d) else None

    # "past N day(s)/week(s)/month(s)": open-ended, like "since".
    m = re.search(r"\bpast\s+(\d{1,3})\s+day(?:s)?\b", t)
    if m:
        after_d = today - timedelta(days=int(m.group(1)))
        return (iso(after_d), "") if ok(after_d) else None
    m = re.search(r"\bpast\s+(\d{1,3})\s+week(?:s)?\b", t)
    if m:
        after_d = today - timedelta(weeks=int(m.group(1)))
        return (iso(after_d), "") if ok(after_d) else None
    m = re.search(r"\bpast\s+(\d{1,3})\s+month(?:s)?\b", t)
    if m:
        after_d = _add_months(this_month, -int(m.group(1)))
        return (iso(after_d), "") if ok(after_d) else None

    # "in <Month>[ <Year>]": bounded to that one month.
    m = re.search(r"\bin\s+(" + _MONTH_ALTERNATION + r")\b(?:\s+(\d{4}))?", t)
    if m:
        y, mo = _resolve_month_year(_MONTH_NAMES[m.group(1)],
                                     int(m.group(2)) if m.group(2) else None, today)
        after_d = date(y, mo, 1)
        return (iso(after_d), iso(_add_months(after_d, 1))) if ok(after_d) else None

    # "in <Year>": bounded to that one year.
    m = re.search(r"\bin\s+(\d{4})\b", t)
    if m:
        year = int(m.group(1))
        after_d = date(year, 1, 1)
        return (iso(after_d), iso(date(year + 1, 1, 1))) if ok(after_d) else None

    return None


def _daemon_query_terms(prompt: str, cap: int = DAEMON_QUERY_TERM_CAP) -> str:
    """Reduce a user prompt to the content words the daemon should search for.

    Lowercase, split on non-alphanumerics, drop tokens under `_MIN_TOKEN_LEN`,
    drop stopwords, drop repeats, keep source order, cap the count. See
    `DAEMON_QUERY_TERM_CAP` for the measurements that make this necessary rather
    than tidy — a raw prompt is both slower than the whole hook budget and worse
    ranked than its own keywords.

    Returns "" when the prompt carries no content words, which the caller treats
    as "do not ask the daemon" rather than "search for nothing".
    """
    terms: list[str] = []
    for token in _TOKEN_PATTERN.findall(prompt.lower()):
        if len(token) < _MIN_TOKEN_LEN or token in _DAEMON_STOPWORDS or token in terms:
            continue
        terms.append(token)
        if len(terms) >= cap:
            break
    return " ".join(terms)


def _daemon_root_for(vault: Path, rel_posix: str) -> Path | None:
    """The directory a daemon-returned path is relative to.

    The daemon indexes from its own configured root, which since the
    git-transport cutover is the Obsidian root — one level above the memory
    root recall is pointed at. So the daemon says `agent/memory/x.md` where
    recall wants `personal/x.md`.

    Rather than re-reading the kernel config (recall.py resolves its vault from
    --vault-path/env and nothing else, and a second resolver is a second thing
    that can disagree), find the ancestor of `vault` that makes the path a real
    file. `vault` itself is tried first, so an install whose daemon root and
    memory root are the same directory — `memory_root` unset, the install that
    never moved — costs a single stat and gets prefix "" for free.
    """
    for root in (vault, *vault.parents):
        try:
            if (root / rel_posix).is_file():
                return root
        except OSError:
            continue
    return None


def _daemon_admissible(
    rel_posix: str, *, include_inbox: bool, include_archive: bool
) -> bool:
    """Apply `_iter_entry_paths`' directory rules to a daemon-returned path.

    The daemon indexes everything by design; these are recall's rules, not the
    index's, and nothing in the daemon knows them. Deliberately path-only so it
    costs no I/O — the `status: superseded` half of the same policy runs in
    `prompt_submit`, where the frontmatter has already been parsed to format the
    entry anyway.
    """
    for name in PurePosixPath(rel_posix).parts[:-1]:
        if name in _EXCLUDE_DIR_NAMES:
            return False
        if name == _INBOX_DIR_NAME and not include_inbox:
            return False
        if name.startswith("."):
            return False
    # The `_archive/` rule that used to sit here retired with the walk's: a
    # directory no longer hides a note, the archive class dampens it, and the
    # daemon already ranks it that way. Keeping the rule here alone would have
    # made the fast path hide what the fallback path merely quieted.
    #
    # `recall_exempt_areas` is deliberately **not** re-checked here, and the
    # reason is the budget. Reading the contract from Python means spawning the
    # daemon, and this function runs on the prompt-submit path, which has 600ms
    # for everything — so a re-check would spend a second process per prompt to
    # re-derive what the process that just answered already enforced. The Go arm
    # walls twice, at the walk and again at search time by path, so a walled note
    # cannot be in a daemon answer at all: not from a fresh index, and not from a
    # stale one. The walk in `_iter_entry_paths` is where Python is the only
    # enforcement, and that is where the wall is read.
    return True


def _daemon_flag_at(argv: list[str], flag: str) -> int | None:
    """Where `flag` sits in a daemon call, or None. The prompt is in the call
    too, as `-question`'s value, and a prompt that is itself the name of a flag
    is not one."""
    for i, arg in enumerate(argv):
        if arg == flag and (i == 0 or argv[i - 1] != "-question"):
            return i
    return None


def _daemon_search(
    *,
    vault: Path,
    query_text: str,
    k: int = DEFAULT_K,
    dedup_paths: set[str] | None = None,
    sent_paths: set[str] | None = None,
    include_inbox: bool = False,
    include_archive: bool = False,
    budget_ms: int = DAEMON_BUDGET_MS,
    scope: str | None = None,
    status: dict | None = None,
    daemon_vault: str | None = None,
    daemon_index: str | None = None,
    drops: dict | None = None,
    project: str | None = None,
    admit_traces: bool = True,
    exclusion: recall_exclusion.Exclusion = recall_exclusion.NONE,
    session_cwd: str | None = None,
) -> list[dict] | None:
    """Ask the agentm daemon for the top-k entries relevant to `query_text`.

    Returns results in the same shape `query()` returns — `path` (vault-relative
    POSIX), `slug`, `sim`, `keyword`, `combined` — so every downstream consumer
    works unchanged, plus `score`/`source` recording that this ranking came from
    the daemon's BM25 rather than this module's sim+keyword merge, plus
    `snippet` when the daemon returned one (the match-centred extract
    `_build_excerpt_block` prefers over a head excerpt), plus `mode` — the
    effective arm this particular answer came from (`hybrid`, or `lexical` when
    the dense arm had nothing to embed with; see `_DAEMON_HYBRID_DEGRADE_MARK`).

    Returns None when the daemon could not answer, which is the caller's signal
    to fall back to the in-process engine. **None and [] are different answers,
    and `prompt_submit` branches on which one it gets** (GH #92): None is "no
    search happened", [] is "the daemon searched and nothing admissible matched".
    Collapsing them is how a broken recall reports itself as an empty vault.

    `query_text` drives both arms, exactly as the production hook hands them:
    the lexical arms search `_daemon_query_terms(query_text)` (the reduction
    FTS5 needs), and the dense arm embeds `query_text` itself, whole, via the
    daemon's own `-question` (task 3.5) — the whole reason this function takes
    the raw prompt rather than a pre-reduced query string.

    `daemon_vault`/`daemon_index`, when both given, are passed straight through
    as the daemon's own `-vault`/`-index` — a measurement-only escape hatch
    mirroring `retrieval_scorecard.py`'s `--vault`/`--index` (task 1), for a
    driver that needs to score the frozen gold corpus rather than whatever
    vault the daemon's own kernel config resolves. The production hook never
    passes these: it always wants the daemon's live-config vault.

    `query_text` is also handed to `_extract_temporal_bound` (task 5.5); when
    it resolves a confident calendar bound, `-after`/`-before` are added to
    the daemon call. This is deliberately unconditional — every caller of
    `_daemon_search`, including `retrieval_scorecard.py --via-hook`, exercises
    the real fast-path behavior rather than an opt-in a measurement run could
    forget to enable. On no match (the overwhelming common case) neither flag
    is sent, and the call is byte-identical to before this task.
    """
    dedup_paths = dedup_paths or set()
    # What this session was already sent. Left out like `dedup_paths`, but
    # counted apart (`drops["already_sent"]`): a prompt whose matches were all
    # sent earlier found something, and "nothing new to send" must not read as
    # "nothing matched" in the ledger.
    sent_paths = sent_paths or set()
    scope = (
        scope or os.environ.get(DAEMON_SCOPE_ENV) or DAEMON_SCOPE_DEFAULT
    ).strip().lower()

    def _skip(reason: str, code: str = NO_ANSWER_FAILED) -> None:
        if status is not None:
            status.update({"ran": False, "reason": reason, "engine": "daemon",
                           "no_answer": code})
        return None

    if not query_text or not query_text.strip():
        return _skip("empty query", NO_ANSWER_NO_TERMS)
    search_terms = _daemon_query_terms(query_text)
    if not search_terms:
        return _skip("prompt carried no content words to search for", NO_ANSWER_NO_TERMS)
    temporal = _extract_temporal_bound(query_text)

    argv = [
        DAEMON_BIN, "search", "-json",
        "-k", str(max(1, k) * DAEMON_OVERFETCH),
        "-mode", DAEMON_SEARCH_MODE,
        "-question", query_text,
        # The dense arm's share of the budget. Past it the daemon answers from
        # the lexical arm alone, inside what is kept back for it.
        "-embed-budget-ms", str(max(1, budget_ms - DAEMON_WORD_RESERVE_MS)),
    ]
    if canary_asking():
        argv += ["-surface", "measure"]
    if temporal is not None:
        after, before = temporal
        if after:
            argv += ["-after", after]
        if before:
            argv += ["-before", before]
    if daemon_vault and daemon_index:
        argv += ["-vault", daemon_vault, "-index", daemon_index]
    if include_archive:
        # The daemon walls `lifecycle: archived` itself; the explicit archive
        # query lifts its wall and this function's own reading together.
        argv.append("-include-archived")
    if project:
        # The session's project, which the daemon ranks against (agentm-vault
        # plan 09). Before the terms, because the flag parser stops at the first.
        argv += ["-project", project]
    if session_cwd:
        # So the daemon walls the rule's notes before the k are chosen. The
        # check below is what holds the rule; this keeps a slot from going to a
        # note it would then throw away. Always sent, because a binary left to
        # its own folder reads the rule for wherever the host ran this hook.
        argv += ["-cwd", session_cwd]
    argv.append(search_terms)

    started = time.monotonic()
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=budget_ms / 1000.0,
        )
    except FileNotFoundError:
        return _skip(f"{DAEMON_BIN} not on PATH", NO_ANSWER_NOT_INSTALLED)
    except subprocess.TimeoutExpired:
        return _skip(f"{DAEMON_BIN} did not answer within {budget_ms}ms", NO_ANSWER_TIMEOUT)
    except OSError as e:  # noqa: BLE001 — never block the prompt
        return _skip(f"{DAEMON_BIN} could not be run ({type(e).__name__})")
    elapsed_ms = (time.monotonic() - started) * 1000.0

    # An installed binary older than a flag refuses it. Ask it again without
    # the flag rather than send every prompt to the in-process engine until the
    # binary is rebuilt. Go names the first flag it does not know, so the
    # flags are tried in the order the call carries them, and each retry starts
    # from the call the last one made: a binary missing two is asked a third
    # time without both.
    for flag, refusal in (("-embed-budget-ms", _FLAG_UNKNOWN_EMBED_BUDGET),
                          ("-project", _FLAG_UNKNOWN_PROJECT),
                          ("-cwd", _FLAG_UNKNOWN_CWD)):
        if proc.returncode == 0:
            break
        at = _daemon_flag_at(argv, flag)
        if at is None or refusal not in (proc.stderr or ""):
            continue
        del argv[at:at + 2]
        try:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=budget_ms / 1000.0)
        except (subprocess.TimeoutExpired, OSError) as e:  # noqa: BLE001 — never block the prompt
            return _skip(
                f"{DAEMON_BIN} could not be asked again without {flag} ({type(e).__name__})",
                NO_ANSWER_TIMEOUT if isinstance(e, subprocess.TimeoutExpired) else NO_ANSWER_FAILED)
        elapsed_ms = (time.monotonic() - started) * 1000.0
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip().splitlines()
        return _skip(
            f"{DAEMON_BIN} exited {proc.returncode}"
            + (f": {detail[0][:120]}" if detail else "")
        )
    try:
        payload = json.loads(proc.stdout or "")
    except ValueError:
        return _skip(f"{DAEMON_BIN} returned unparseable JSON")
    raw = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        return _skip(f"{DAEMON_BIN} response carried no results array")

    # The daemon says so, in `note`, when hybrid was requested but the dense
    # arm had nothing to embed with (search.go's searchHybrid) — the same
    # graceful degrade an absent/off embedder always produced, now reachable
    # mid-query too (a wedged or not-yet-warm child). Every hit from this one
    # response shares the same effective mode, so it is computed once here
    # rather than per hit — there is no per-result arm-attribution field to
    # read it from individually.
    note = payload.get("note") if isinstance(payload, dict) else None
    note = note if isinstance(note, str) else ""
    effective_mode = "lexical" if _DAEMON_HYBRID_DEGRADE_MARK in note else DAEMON_SEARCH_MODE

    # The contract's `always_load_areas`, but only for a binary that does not
    # know the key yet.
    #
    # A daemon that does the drop itself reports how many rows it removed, so
    # the field's *presence* is how this arm learns the work is already done —
    # and asking the contract anyway would mean a `agentmd rules --json`
    # subprocess on every prompt, inside the interactive budget, to re-check
    # something that already happened. The window this covers is real but
    # narrow: a contract line lands before the binary that reads it is
    # deployed, which is the ordinary state on the day of a landing, and it is
    # exactly the day a session would otherwise get the contract twice.
    always_load = []
    if isinstance(payload, dict) and "always_load_hidden" not in payload:
        always_load = _always_load_areas()

    root: Path | None = None
    seen: set[str] = set()
    out: list[dict] = []
    # Why a recall came back empty (online-recall task 3). `hits: []` alone
    # cannot tell a retrieval miss from over-filtering, and those have opposite
    # fixes. Counting only — every branch below already existed, and none is
    # added, removed or reordered here.
    if drops is not None:
        drops.setdefault("returned", 0)
        drops["returned"] += len(raw)
        for _reason in ("malformed", "inadmissible", "unrooted",
                        "out_of_scope", "deduped", "already_sent", "always_load_area",
                        "session_trace_no_temporal_bound", "recall_excluded"):
            drops.setdefault(_reason, 0)

    def _drop(reason: str) -> None:
        # `setdefault` rather than `+=` on a pre-seeded key: the seed list above
        # and this call site are two places that have to agree, and they did not
        # the first time a reason was added — a drop reason missing from the seed
        # raised `KeyError` mid-recall, which is a crash in the one path whose
        # whole contract is never to block a prompt.
        if drops is not None:
            drops[reason] = drops.get(reason, 0) + 1

    for item in raw:
        if len(out) >= k:
            break
        if not isinstance(item, dict):
            _drop("malformed")
            continue
        rel_daemon = item.get("path")
        if not isinstance(rel_daemon, str) or not rel_daemon:
            _drop("malformed")
            continue
        if not _daemon_admissible(
            rel_daemon, include_inbox=include_inbox, include_archive=include_archive
        ):
            _drop("inadmissible")
            continue
        if root is None:
            root = _daemon_root_for(vault, rel_daemon)
            if root is None:
                _drop("unrooted")
                continue
        abs_path = root / rel_daemon
        external = False
        try:
            rel = abs_path.relative_to(vault).as_posix()
        except ValueError:
            if _under_root_projects(abs_path, vault):
                # Filing-v2 2b: the project space is the vault-root sibling —
                # the agent's own corpus, admitted in every scope and keyed
                # memory-root-relative like the grep arm keys it.
                rel = os.path.relpath(abs_path, vault).replace(os.sep, "/")
            else:
                # Outside the memory root — one of the operator's own folders.
                if scope != "vault":
                    _drop("out_of_scope")
                    continue
                rel = os.path.relpath(abs_path, vault).replace(os.sep, "/")
                external = True
        # Before anything else reads the path: the rule belongs to the session,
        # not to this binary, which may be older than the rule or asked for a
        # folder it read differently.
        if exclusion.hides(rel, item.get("project")):
            _drop("recall_excluded")
            continue
        if rel in dedup_paths or rel in seen:
            _drop("deduped")
            continue
        if rel in sent_paths:
            _drop("already_sent")
            continue
        if _in_always_load_area(rel, vault, always_load):
            _drop("always_load_area")
            continue
        # The trace rule, before the k are chosen rather than after, so a
        # dropped trace leaves a slot for a real hit instead of shortening the
        # injection. A bounded head read, and only on a prompt that carries no
        # temporal bound — on one that does, nothing here runs at all.
        if not admit_traces and _is_session_trace(vault / rel):
            _drop("session_trace_no_temporal_bound")
            continue
        seen.add(rel)
        try:
            score = float(item.get("score") or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        entry = {
            "path": rel,
            "slug": PurePosixPath(rel_daemon).stem,
            # The daemon ranks lexically and runs no embedding, so there is no
            # similarity to report. Zero here is the true value, not a
            # placeholder — `_format_recall_result` prints `score` for
            # daemon-sourced hits rather than a sim of 0.00 that would read as
            # a failed semantic match.
            "sim": 0.0,
            "keyword": 0,
            "combined": score,
            "score": score,
            "source": "daemon",
            "mode": effective_mode,
        }
        if external:
            # Not a curated memory entry: readable and rankable, but it gets no
            # heat count and no decay-clock reset (see prompt_submit).
            entry["external"] = True
        # The card's readable head, carried through from the daemon rather than
        # re-derived. This is what makes the design's "the three surfaces print
        # the same head" literally true: the daemon reads the file once at serve
        # time, and `memory_search`, `agentmd search` and `/memory search` all
        # print those same values. Re-parsing here would be a second reader to
        # keep in agreement, which is the drift this whole plan has been undoing.
        #
        # Only what the daemon sent: a field absent from the response is a field
        # the note does not carry, and inventing a blank would make "no summary"
        # indistinguishable from "an older daemon".
        for _head in HEAD_FIELDS:
            _value = item.get(_head)
            if _value not in (None, "", 0):
                entry[_head] = _value
        snippet = item.get("snippet")
        if isinstance(snippet, str) and snippet.strip():
            # Carried for the excerpt path alone (`_build_excerpt_block`). The
            # daemon computes it with FTS5's `snippet()` around the matched
            # region, which is the one view of an oversized entry that is about
            # the query rather than about the top of the file. Whitespace is
            # collapsed because it arrives folded across the note's line breaks.
            entry["snippet"] = " ".join(snippet.split())
        out.append(entry)

    if status is not None:
        status.update({
            "ran": True,
            "reason": "",
            "engine": "daemon",
            "elapsed_ms": elapsed_ms,
            "scope": scope,
            "terms": search_terms,
            "temporal": temporal,
            "returned": len(raw),
            "admitted": len(out),
            "matched": payload.get("matched"),
            "mode": effective_mode,
            # The answer is lexical because the vector missed its budget, as
            # opposed to there being no model to make one.
            "vector_late": _DAEMON_VECTOR_LATE_MARK in note,
            # The directory the daemon's paths are relative to: the root its
            # index covers, which the score floor's small-vault count walks.
            "root": str(root) if root is not None else None,
            "note": note,
        })
    return out


def _recall_answer(recall_status: dict, daemon_status: dict) -> dict:
    """Who answered this recall, for the ledger: the engine, and either how the
    daemon answered or why it did not. Without it a recall that was cut off and
    a recall that matched nothing write the same row, and for a month a third
    of recalls were the first kind while the empty rate counted them as the
    second."""
    if recall_status.get("engine") == "daemon":
        out: dict = {"engine": "daemon",
                     "mode": daemon_status.get("mode") or "",
                     "elapsed_ms": int(daemon_status.get("elapsed_ms") or 0)}
        if daemon_status.get("vector_late"):
            out["vector_late"] = True
        return out
    out = {"engine": recall_status.get("engine") or "none"}
    if daemon_status.get("no_answer"):
        out["no_answer"] = daemon_status["no_answer"]
    if (recall_status.get("lexical") or {}).get("complete") is False:
        # The in-process walk was cut short and thrown away: nothing was searched.
        out["searched"] = False
    return out


def prompt_submit(
    *,
    vault: Path | None,
    prompt: str | None,
    budget_ms: int = PROMPT_SUBMIT_BUDGET_MS,
    k: int = DEFAULT_K,
    token_budget: int = DEFAULT_TOKEN_BUDGET,
    include_inbox: bool = False,
    include_archive: bool = False,
    project: str | None = None,
    exclusion: recall_exclusion.Exclusion = recall_exclusion.NONE,
    session_cwd: str | None = None,
    session_id: str | None = None,
    stdout=sys.stdout,
    stderr=sys.stderr,
) -> int:
    """Inject query-relevant MemoryVault entries on user prompt submit.

    Calls the recall engine for top-K entries relevant to the prompt,
    dedups against the always-load set (already in session context per
    the SessionStart hook), formats matches as markdown + emits on stdout
    for context injection. Stderr gets a transparency line listing what
    got loaded so the operator can see what memory shaped the response.

    What is injected is a pointer per hit (title, path, score, one-line
    summary), not the note: the host replaces a hook's output over 10,000
    characters with a ~2 KB preview, and five whole notes were past that limit
    on nearly every injection. A hit below its score floor is left out, and so
    is a note this session was already sent (`session_id`; reset at compaction
    by the SessionStart hook). With no session id nothing is skipped.

    Returns exit code:
        0 — always, even on errors (graceful-skip contract).

    Errors are surfaced to stderr but never propagated to exit code. The
    hook contract is "never block the user prompt".
    """
    deadline = time.monotonic() + (budget_ms / 1000.0)

    if vault is None:
        return 0
    if not vault.exists():
        print(
            f"[memory-recall-prompt-submit] vault path not found: {vault} (skipping)",
            file=stderr,
        )
        return 0
    if prompt is None:
        print(
            "[memory-recall-prompt-submit] no prompt on stdin (skipping)",
            file=stderr,
        )
        return 0

    # A recall costs the same whether or not a person is on the other end. Over
    # 688 real injections in the operator's transcripts, 233 (33.9%) were
    # machine-generated, and the notes they pulled into context came to
    # 14,797,695 characters — roughly 3.7M tokens spent matching the vault
    # against text nobody wrote. Checked before the vault is touched, so a skip
    # costs a string comparison and nothing else.
    #
    # Deliberately not recorded in the recall ledger, though `record_recall`
    # would take it: that ledger's row is a recall event, and `count_since()`
    # reports every row as one. Writing skips there would quietly redefine its
    # "total recall calls" as "total hook fires" — the same conflation of "found
    # nothing" with "never searched" that GH #92 was made of. The stderr line
    # below is the durable signal instead, and `scripts/health/recall_traffic.py`
    # parses it into a `skipped` field, which is where the traffic arc already
    # asks how often something fires.
    machine_marker = _machine_prompt_marker(prompt)
    if machine_marker is not None:
        print(
            f"[memory-recall-prompt-submit] skipped: {machine_marker} prompt is "
            "machine-generated, not an information need — no recall run",
            file=stderr,
        )
        return 0

    # The recall_excludes rule fails closed. The session cannot be told apart
    # from one the rule covers, so it goes without recall this turn, and says so.
    if exclusion.problem:
        print(
            f"[memory-recall-prompt-submit] recall exclusions could not be read "
            f"({exclusion.problem}): no recall run",
            file=stderr,
        )
        return 0

    # Already in the conversation: the retired pen's entries, and whatever recall
    # sent this session. Both go to the searches as a drop list, so a hit that
    # is left out is replaced by the next one rather than leaving a short list.
    sent_this_session = recall_session.seen(session_id)
    retired_pen_paths = _collect_always_load_paths(vault)
    always_load_paths = retired_pen_paths | sent_this_session

    # The trace rule (agentm-vault § Surfaces). Computed once for the prompt
    # and handed to whichever arm answers, so the two cannot disagree about
    # what counts as a time question — the extractor is the only thing that
    # decides, and it is the same one that puts `-after`/`-before` on the
    # daemon call.
    admit_traces = prompt_admits_traces(prompt)

    # Non-positive budget → deterministic immediate-overrun path (matches
    # session_start's force-overrun branch). Smoke tests rely on this to
    # exercise the degraded-graceful path without depending on machine speed.
    recall_status: dict = {}
    daemon_status: dict = {}
    # Why an empty recall was empty (task 3). A plain dict, filled by
    # `_daemon_search` and handed to the ledger; nothing reads it in the
    # prompt path, so it cannot affect what gets injected.
    daemon_drops: dict = {}
    results: list[dict] = []
    if budget_ms > 0:
        # Ask the daemon first. On a daemon-backed machine it is the only engine
        # that fits an interactive budget at all — this module's own corpus walk
        # needs ~3170ms against 600ms, and a walk cut short is discarded rather
        # than ranked, so the in-process path returned nothing on every prompt.
        # When the daemon cannot answer, the engine below runs exactly as it did
        # before, with whatever budget the attempt did not spend.
        daemon_results: list[dict] | None = None
        remaining_ms = int((deadline - time.monotonic()) * 1000)
        # The canary's second ask brings a longer budget than any session has,
        # and the daemon gets all of it. Every other prompt keeps the limit,
        # the canary's first ask included: that one stands in for a session.
        patient = canary_asking() and budget_ms > PROMPT_SUBMIT_BUDGET_MS
        daemon_ms = remaining_ms if patient else min(DAEMON_BUDGET_MS, remaining_ms)
        if remaining_ms > 0:
            try:
                daemon_results = _daemon_search(
                    vault=vault,
                    query_text=prompt,
                    k=k,
                    dedup_paths=retired_pen_paths,
                    sent_paths=sent_this_session,
                    include_inbox=include_inbox,
                    include_archive=include_archive,
                    budget_ms=daemon_ms,
                    status=daemon_status,
                    drops=daemon_drops,
                    project=project,
                    admit_traces=admit_traces,
                    exclusion=exclusion,
                    session_cwd=session_cwd,
                )
            except Exception as e:  # noqa: BLE001 — never block the prompt
                daemon_status.update(
                    {"ran": False, "reason": f"{type(e).__name__}: {e}", "engine": "daemon",
                     "no_answer": NO_ANSWER_FAILED}
                )
                daemon_results = None
        else:
            daemon_status.update(
                {"ran": False, "reason": "budget exhausted before the daemon was asked",
                 "engine": "daemon", "no_answer": NO_ANSWER_BUDGET_SPENT}
            )

        if daemon_results is not None:
            results = daemon_results
            recall_status.update({"searched": True, "engine": "daemon"})
        else:
            try:
                results = query(
                    vault=vault,
                    query_text=prompt,
                    k=k,
                    dedup_paths=always_load_paths,
                    include_inbox=include_inbox,
                    include_archive=include_archive,
                    deadline=deadline,
                    status=recall_status,
                    project=project,
                    admit_traces=admit_traces,
                    exclusion=exclusion,
                    stderr=stderr,
                )
                recall_status.setdefault("engine", "in-process")
            except Exception as e:  # noqa: BLE001 — never block the prompt
                print(
                    f"[memory-recall-prompt-submit] recall engine error ({type(e).__name__}: {e}); "
                    "skipping injection",
                    file=stderr,
                )
                return 0

    # The score floor. A hit that scored under it is the engine's weakest
    # guess and costs a line of context for little; counted in the ledger's
    # drops so the floor's effect is visible.
    small_vault = any(r.get("mode") == "lexical" for r in results) and _is_small_vault(
        vault, daemon_status.get("root")
    )
    below_floor = [
        r for r in results if r.get("score", 0.0) < _score_floor(r, small_vault=small_vault)
    ]
    if below_floor:
        results = [r for r in results if r not in below_floor]
        daemon_drops["below_score_floor"] = (
            daemon_drops.get("below_score_floor", 0) + len(below_floor)
        )

    # Build the pointers from results (reading each entry's head).
    # Results are already salience-ordered (combined-score desc) from query().
    raw_blocks: list[str] = []
    raw_slugs: list[str] = []
    raw_hits: list[dict] = []
    # A pointer needs the frontmatter and the first line of prose, so read a
    # bounded head: a live project's progress log can be a megabyte the daemon
    # ranks highly for a great many queries.
    read_cap_chars = _POINTER_READ_CHARS
    # Part G (#46): lazy-import heat_policy for on-demand hit recording.
    # Best-effort — missing heat_policy never blocks the recall pipeline.
    try:
        from heat_policy import record_hit as _record_recall_hit  # type: ignore
    except ImportError:
        _record_recall_hit = None
    try:
        from lifecycle import record_recall_access as _record_lifecycle_access  # type: ignore
    except ImportError:
        _record_lifecycle_access = None
    # recall-trace (Loose Ends Release 8): rank is this hit's 1-indexed
    # position in the full `results` list -- enumerated over `results`
    # itself, before the loop's own unreadable-file `continue` can skip an
    # entry. Computing rank from a loop-local counter instead would
    # silently renumber every hit after a skip.
    servable_fm: dict = {}
    for rank, result in enumerate(results, start=1):
        md_path = vault / result["path"]
        try:
            content, _clipped = _read_entry_head(md_path, read_cap_chars)
        except (OSError, UnicodeDecodeError):
            continue
        fm, body = _parse_frontmatter(content)
        # `query()` filters superseded entries as it walks; the daemon indexes
        # everything and knows nothing about the field, so the check lives here
        # too. Harmless duplication for the in-process path, and the only such
        # check on the daemon path — a retired entry must not come back just
        # because a faster engine found it.
        if _unserved(fm, include_archive=include_archive):
            continue
        # The stamp is in the frontmatter, which only this read has for certain:
        # a binary older than the rule sends no `project` to check earlier.
        if exclusion.hides(result["path"], fm.get("project")):
            continue
        raw_blocks.append(_format_recall_pointer(result, body, fm))
        raw_slugs.append(result["slug"])
        # The ledger records evidence about a hit, not the hit's own text, so
        # the daemon's snippet stays out of what gets written there.
        raw_hits.append(
            {**{k: v for k, v in result.items() if k != "snippet"}, "rank": rank}
        )
        # The note's frontmatter, kept for the one recording this function makes
        # once the token budget has decided what was actually served. Recording
        # here instead would reset the clock for a candidate the budget then
        # dropped — a note nobody was shown, kept alive by having been ranked.
        # `external` hits are excluded: notes outside the memory root are
        # readable context, not curated memory, and heat and decay bookkeeping
        # on them would score a tree the memory engine does not own.
        if not result.get("external"):
            servable_fm[result["path"]] = fm

    # Apply token budget: results are highest-salience first → truncation
    # drops the least-relevant tail entries, never the top hits. Each
    # slug's evidence rides through packed as (slug, hit) pairs rather than
    # being recovered afterward by filtering `results` against the kept
    # slug list -- slugs are not unique in a real vault (duplicate
    # basenames, including the altitude-boosted `_index`/`_summary`
    # anchors), so a post-hoc membership filter can attach the wrong
    # entry's evidence to a kept slug. _apply_token_budget only ever
    # measures `blocks`, so packing this payload cannot change which
    # blocks survive (recall-trace, Loose Ends Release 8).
    #
    # A pointer is a line or two, so the budget only bites on a pathological k.
    kept_pairs_in = list(zip(raw_slugs, raw_hits))

    blocks, kept_pairs, token_budget_omitted = _apply_token_budget(
        raw_blocks, kept_pairs_in, token_budget
    )
    loaded_slugs = [slug for slug, _hit in kept_pairs]
    kept_hits = [hit for _slug, hit in kept_pairs]

    # One record of one recall, and everything that reads a recall reads it.
    #
    # The ledger row, the decay clocks and the heat counters were three separate
    # recordings on three different sets: the ledger wrote the slugs actually
    # surfaced, while the clock and the counters were written per candidate
    # inside the loop above, before the token budget had decided anything. So a
    # note that was ranked and then dropped had its clock reset — kept alive by
    # never being shown to anyone. The design's words are "the clock resets on
    # any hit **served** to any surface", and this is the set that was served.
    #
    # `record_recall` is the single call site; the sidecar updates ride with it,
    # batched, so the two files are read and written once each rather than once
    # per hit under the vault mutex on a 600ms path.
    served = [(hit["path"], slug) for slug, hit in kept_pairs
              if hit.get("path") in servable_fm]
    asking = canary_asking()
    if asking:
        served = []
    try:
        from recall_counter import record_recall as _record_recall_event  # type: ignore
        if not asking:
            _record_recall_event(prompt, loaded_slugs, hits=kept_hits,
                                 drops=daemon_drops or None,
                                 surface=SURFACE_PROMPT_SUBMIT,
                                 answer=_recall_answer(recall_status, daemon_status))
    except ImportError:
        pass
    if _record_recall_hit is not None and served:
        try:
            from heat_policy import record_hits as _record_recall_hits  # type: ignore
            _record_recall_hits(vault, served)
        except ImportError:
            pass
    if _record_lifecycle_access is not None and served:
        try:
            from lifecycle import record_recall_accesses as _record_lifecycle_accesses  # type: ignore
            _record_lifecycle_accesses(
                vault, [(rel, servable_fm[rel]) for rel, _slug in served])
        except ImportError:
            pass

    # What this prompt's output came to, for the `memory-reached-model` health row.
    printed_chars, delivered, was_cut = 0, 0, False

    # Output assembly: only print stdout when we have hits or a truncation notice.
    if blocks or token_budget_omitted > 0:
        out: list[str] = ["# MemoryVault — recall hits for your prompt", ""]
        if recall_status.get("engine") == "daemon":
            ranked_by = f"daemon {daemon_status.get('mode', 'lexical')} rank"
        else:
            ranked_by = "semantic+keyword merge"
        out.append(
            f"{len(blocks)} notes match your prompt (by {ranked_by}; "
            "deduped against the always-load set and what this session already "
            "has). Each line is a pointer, not the note: open the file when its "
            f"summary bears on the task. Paths are relative to `{vault}`."
        )
        if recall_status.get("engine") == "daemon":
            # Injection policy (hook cutover, task 5): inject with metadata,
            # never a manufactured empty. Task 3's cross-encoder investigation
            # found positives and hard negatives interleave at every threshold,
            # so the floor above only trims the weakest tail; these are still
            # candidates matched by similarity, not verified answers.
            out.append(
                "These are candidates matched by similarity (lexical and/or "
                "dense vector), not verified answers — judge them, don't just "
                "relay them."
            )
        out.append("")
        out.extend(blocks)
        if token_budget_omitted > 0:
            out.append(
                f"> [!NOTE] recall truncated: {token_budget_omitted} entries omitted "
                f"to stay within token budget "
                f"(budget={token_budget:,} tokens estimated)"
            )
        text = hook_output_cap.clamp("\n".join(out))
        print(text, file=stdout)
        # What this session has now been sent, so the next prompt leaves it
        # out: only the hits whose pointer survived the clamp and the print.
        reached = [hit.get("path") for hit in kept_hits
                   if hit.get("path") and f"`{hit['path']}`" in text]
        if not asking:
            recall_session.remember(session_id, reached)
        printed_chars, delivered, was_cut = len(text) + 1, len(reached), hook_delivery.was_cut(text)
    if not asking:
        hook_delivery.record("prompt-submit", session_id, chars=printed_chars, injected=delivered, cut=was_cut)

    overrun = (budget_ms <= 0) or (time.monotonic() >= deadline)
    slug_list = ", ".join(loaded_slugs) if loaded_slugs else "(none)"
    transparency = (
        f"[memory-recall-prompt-submit] Loaded {len(loaded_slugs)} relevant "
        f"entries: {slug_list}"
    )
    # Name the engine. Which one answered changes both the latency and the
    # ranking, so an operator reading this line should never have to guess —
    # and when the fast path declined, the reason is the first thing worth
    # knowing. Kept out of `blocked` below on purpose: an absent daemon is not
    # "partial coverage" when the in-process engine went on to walk the whole
    # corpus, and overloading that phrase would blunt it where it matters.
    if recall_status.get("engine") == "daemon":
        # The searched terms are quoted because they are not the prompt: the
        # daemon is asked with content words only, and an operator debugging a
        # miss needs to see what was actually looked for. `mode` is what the
        # strata clause in task 5's rule exists to catch: a cutover that
        # silently degrades to a weaker arm than it believes it shipped would
        # otherwise be invisible here. The daemon's own `note`, when it sent
        # one, says why — most often that the dense arm had nothing to embed
        # with (check `agentmd status`'s embedder line).
        transparency += (
            f" (engine: daemon, {daemon_status.get('elapsed_ms', 0.0):.0f}ms, "
            f"mode={daemon_status.get('mode', '')}, "
            f"scope={daemon_status.get('scope', DAEMON_SCOPE_DEFAULT)}, "
            f"terms: {daemon_status.get('terms', '')!r})"
        )
        # Only named when the extractor actually matched (task 5.5) — the
        # overwhelming common case is no bound at all, and printing that on
        # every single prompt would bury the rare line worth reading.
        temporal = daemon_status.get("temporal")
        if temporal:
            after, before = temporal
            transparency += f" (temporal: after={after or '—'} before={before or '—'})"
        note = daemon_status.get("note")
        if note:
            transparency += f" [{note}]"
    elif daemon_status.get("reason"):
        transparency += (
            f" (engine: in-process — daemon declined: {daemon_status['reason']})"
        )
    # A zero-result recall has two very different causes, and reporting them
    # identically is how GH #92 survived under green CI for months: the hook
    # fired, exited 0, and honestly announced "Loaded 0" whether the vault
    # genuinely held nothing relevant or no search had actually run. Name the
    # blocked streams whenever nothing was loaded and something was blocked.
    blocked: list[str] = []
    lexical_status = recall_status.get("lexical") or {}
    if lexical_status.get("complete") is False:
        blocked.append(
            f"lexical: discarded, walked {lexical_status.get('walked', 0)} of "
            f"{lexical_status.get('total', 0)} entries before the budget elapsed"
        )
    # "Nothing was searched" is reserved for the case where no stream completed.
    # With the vector stack gone the in-process engine has exactly one stream,
    # so a blocked stream and an unsearched vault now coincide — the branch is
    # kept because the daemon path can still report a search this one did not.
    searched = recall_status.get("searched", True)
    if blocked and not searched:
        transparency += (
            " (NOTHING WAS SEARCHED — this is not an empty vault: "
            + "; ".join(blocked)
            + ")"
        )
    elif blocked:
        transparency += " (partial coverage — " + "; ".join(blocked) + ")"
    # A folder rule's projects are left out of the line: naming them would tell
    # a session outside the folder what the rule keeps from it.
    excluded_by_rule = [s for s in exclusion.slugs if s not in exclusion.walled]
    if excluded_by_rule:
        transparency += f" (recall_excludes: {', '.join(excluded_by_rule)})"
    if overrun:
        transparency += (
            f" (WARNING: {budget_ms}ms time budget exceeded)"
        )
    if token_budget_omitted > 0:
        transparency += (
            f" (token budget: {token_budget_omitted} entries omitted; "
            f"budget={token_budget:,})"
        )
    if below_floor:
        transparency += f" ({len(below_floor)} below the score floor)"
    print(transparency, file=stderr)
    return 0


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="memory-recall",
        description=(
            "MemoryVault recall operations. Subcommands: session-start (load "
            "_always-load/ entries; called by the SessionStart hook). "
            "prompt-submit and query subcommands land in plan #7a part 2 "
            "tasks 2-3."
        ),
    )
    parser.add_argument(
        "--vault-path",
        required=False,
        help="MemoryVault root (overrides MEMORY_ROOT env var)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    ss = sub.add_parser(
        "session-start",
        help="load _always-load/ entries + emit on stdout for session-boot injection",
    )
    ss.add_argument(
        "--budget-ms",
        type=int,
        default=None,
        help=(
            f"time budget in milliseconds (default: {SESSION_START_BUDGET_MS}). "
            "Also read from RECALL_BUDGET_MS env."
        ),
    )
    ss.add_argument(
        "--token-budget",
        type=int,
        default=None,
        help=(
            f"per-recall token budget (default: {DEFAULT_TOKEN_BUDGET}; "
            "0 = unlimited). Also read from RECALL_TOKEN_BUDGET env."
        ),
    )
    ss.add_argument(
        "--stdin-payload",
        action="store_true",
        help=(
            "read the SessionStart JSON from stdin for the session's folder, which "
            "decides whether its project's recall_excludes rule applies (default: "
            "the folder this command runs in)"
        ),
    )

    ps = sub.add_parser(
        "prompt-submit",
        help=(
            "read UserPromptSubmit JSON from stdin + inject query-relevant "
            "entries on stdout (scaffold ships in task 2; recall engine wires "
            "in task 3)"
        ),
    )
    ps.add_argument(
        "--budget-ms",
        type=int,
        default=None,
        help=(
            f"time budget in milliseconds (default: {PROMPT_SUBMIT_BUDGET_MS}). "
            "Also read from RECALL_BUDGET_MS env."
        ),
    )
    ps.add_argument(
        "--token-budget",
        type=int,
        default=None,
        help=(
            f"per-recall token budget (default: {DEFAULT_TOKEN_BUDGET}; "
            "0 = unlimited). Also read from RECALL_TOKEN_BUDGET env."
        ),
    )

    q = sub.add_parser(
        "query",
        help=(
            "run the recall engine against a query string; prints top-K "
            "results as JSON (one record per line) for scripting / "
            "operator-debug. Useful for tuning the rank-merge weights."
        ),
    )
    q.add_argument("query_text", help="the query string (use '-' to read stdin)")
    q.add_argument("-k", type=int, default=DEFAULT_K,
                   help=f"top-K results to return (default: {DEFAULT_K})")
    q.add_argument("--heads", action="store_true",
                   help="print each hit as the card's readable head — title, "
                        "type or kind, summary, importance, status, lifecycle, "
                        "project, then the path, the score and the snippet. The "
                        "same head `memory_search` returns and `agentmd search` "
                        "prints. Default stays JSON-Lines, which is what every "
                        "script reading this already expects.")
    q.add_argument("--budget-ms", type=int, default=QUERY_CLI_BUDGET_MS,
                   help=f"time budget in milliseconds (default: {QUERY_CLI_BUDGET_MS})")
    q.add_argument("--include-inbox", action="store_true",
                   help="include _inbox/ entries in the search (default: excluded)")
    q.add_argument("--include-archive", action="store_true",
                   help="the explicit archive query: include notes whose lifecycle is archived "
                        "(and the legacy _archive/ directory) — excluded from everyday recall")
    q.add_argument("--filter", dest="filter_expr", default=None,
                   help="hybrid filter, e.g. 'tag=security AND project=sherwood' "
                        "(supported keys: tag, kind, project, status, group)")

    hp = sub.add_parser(
        "heat-policy",
        help=(
            "evaluate the heat-based always-load curation policy. "
            "Reports demotion/promotion candidates (dry-run by default). "
            "Pass --apply to move entries. Part G of ROADMAP #46."
        ),
    )
    hp.add_argument(
        "--apply",
        action="store_true",
        help="apply tier changes (move files). Default: dry-run only.",
    )

    hpin = sub.add_parser(
        "heat-pin",
        help=(
            "pin an entry to always-load (heat_pin: true). "
            "Restores the entry to the always-load directory if it was demoted. "
            "Part G of ROADMAP #46."
        ),
    )
    hpin.add_argument("slug", help="slug of the entry to pin (e.g. 'adr-shape')")

    tr = sub.add_parser(
        "trace",
        help=(
            "explain why a memory surfaced -- print the N most recent recall "
            "events that surfaced <slug>, with their score evidence. "
            "Loose Ends Release 8 (recall-trace)."
        ),
    )
    tr.add_argument("slug", help="slug of the entry to trace (e.g. 'adr-shape')")
    tr.add_argument(
        "-n", type=int, default=3,
        help="number of most-recent recall events to show (default: 3)",
    )

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    vault = _resolve_vault_path(args.vault_path)
    if args.cmd == "session-start":
        payload = _read_hook_payload() if args.stdin_payload else {}
        cwd = payload.get("cwd")
        return session_start(
            vault=vault,
            budget_ms=_resolve_budget_ms(args.budget_ms, SESSION_START_BUDGET_MS),
            token_budget=_resolve_token_budget(args.token_budget),
            exclusion=recall_exclusion.for_session(
                cwd or recall_exclusion.current_directory(), vault),
            session_id=payload.get("session_id"),
            source=payload.get("source"),
        )
    if args.cmd == "prompt-submit":
        prompt, cwd = _read_prompt_payload()
        payload = _LAST_PAYLOAD
        session_cwd = cwd or recall_exclusion.current_directory()
        return prompt_submit(
            vault=vault,
            prompt=prompt,
            session_id=payload.get("session_id"),
            project=_session_project(cwd, vault),
            exclusion=recall_exclusion.for_session(session_cwd, vault),
            session_cwd=session_cwd,
            budget_ms=_resolve_budget_ms(args.budget_ms, PROMPT_SUBMIT_BUDGET_MS),
            token_budget=_resolve_token_budget(args.token_budget),
        )
    if args.cmd == "query":
        if vault is None:
            print(
                "ERROR: no vault path resolved (set --vault-path or MEMORY_ROOT)",
                file=sys.stderr,
            )
            return 1
        if not vault.exists():
            print(f"ERROR: vault path does not exist: {vault}", file=sys.stderr)
            return 1
        session_cwd = recall_exclusion.current_directory()
        exclusion = recall_exclusion.for_session(session_cwd, vault)
        if exclusion.problem:
            print(f"ERROR: recall exclusions could not be read: {exclusion.problem}",
                  file=sys.stderr)
            return 1
        query_text = sys.stdin.read() if args.query_text == "-" else args.query_text
        deadline = time.monotonic() + (args.budget_ms / 1000.0)
        try:
            results = query(
                vault=vault,
                query_text=query_text,
                k=args.k,
                include_inbox=args.include_inbox,
                include_archive=args.include_archive,
                deadline=deadline,
                filter_expr=args.filter_expr,
                exclusion=exclusion,
            )
        except FilterError as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
        if getattr(args, "heads", False):
            # The readable head, the same one `memory_search` returns and
            # `agentmd search` prints. Asks the daemon first so all three
            # surfaces are literally the same fields from the same reader; the
            # in-process results above stand in where no daemon answers.
            hits = None
            try:
                # No `-surface` is passed, so the daemon's own default (`cli`)
                # applies — which is right: a person searching their memory at
                # a terminal is a genuine recall and moves the clock.
                hits = _daemon_search(vault=vault, query_text=query_text,
                                      k=args.k, include_inbox=args.include_inbox,
                                      include_archive=args.include_archive,
                                      budget_ms=10_000,
                                      exclusion=exclusion,
                                      session_cwd=session_cwd)
            except Exception:  # noqa: BLE001 — the fallback is the point
                hits = None
            # `None` and `[]` are different answers from the daemon and the
            # house rule (GH #92, `_daemon_search`'s docstring) is to branch on
            # which one arrived: `None` is "no search happened", `[]` is "the
            # daemon searched and nothing matched". So pick the arm once, then
            # report on the arm that was picked — asking `hits or results` would
            # consult the arm this code just decided not to use, and print
            # nothing at all on a daemon `[]` that the in-process engine
            # disagrees with.
            chosen = hits if hits is not None else results
            for i, r in enumerate(chosen, start=1):
                print(f"{i}. {format_head(r)}")
            if not chosen:
                print("(no results)")
            if hits is None and chosen:
                # A head is the daemon's read of the card's frontmatter. The
                # in-process engine ranks paths and never opens the file, so its
                # rows have no title and no summary — and a head rendered from
                # one looks exactly like a note that has neither. Say which it
                # is rather than letting a degraded surface pass for a thin card.
                print("note: the daemon did not answer, so these are the "
                      "in-process engine's rows — ranked paths, with no title "
                      "or summary to show.", file=sys.stderr)
            return 0
        # JSON-Lines output for scriptability.
        for r in results:
            print(json.dumps(r))
        return 0
    if args.cmd == "heat-policy":
        if vault is None:
            print(
                "ERROR: no vault path resolved (set --vault-path or MEMORY_ROOT)",
                file=sys.stderr,
            )
            return 1
        try:
            from heat_policy import run_policy  # type: ignore
        except ImportError:
            print("ERROR: heat_policy module not found", file=sys.stderr)
            return 1
        if args.apply:
            # Heat curation promotes and demotes entries across the whole
            # corpus, editing frontmatter in place. That is a corpus-wide write
            # and it asks the gate first.
            from corpus_gate import require_corpus_write_gate  # type: ignore

            require_corpus_write_gate(vault=str(vault))
        result = run_policy(vault, dry_run=not args.apply)
        print(json.dumps(result))
        return 0
    if args.cmd == "heat-pin":
        if vault is None:
            print(
                "ERROR: no vault path resolved (set --vault-path or MEMORY_ROOT)",
                file=sys.stderr,
            )
            return 1
        try:
            from heat_policy import pin_entry  # type: ignore
        except ImportError:
            print("ERROR: heat_policy module not found", file=sys.stderr)
            return 1
        ok = pin_entry(vault, args.slug)
        return 0 if ok else 1
    if args.cmd == "trace":
        # No vault gate — the ledger `trace` reads lives at a fixed
        # device-local path (recall_counter.default_history_path()), not
        # inside the vault.
        return trace(slug=args.slug, n=args.n)
    return 1  # pragma: no cover


if __name__ == "__main__":
    raise SystemExit(main())
