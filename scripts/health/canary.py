#!/usr/bin/env python3
"""The nightly canary: one planted test fact, carried the whole way and removed.

Each night a made-up fact, named by a word nobody uses, goes through the same
road a real lesson takes, and the record says how far it got:

  1. **session** — a session transcript holding the fact, as Claude Code
     writes one, read by the lesson compile's own reader into a slice.
  2. **trace** — the session's trace, written by the trace writer the Stop
     hook runs, into a scratch memory root: the live vault gets no trace.
  3. **card** — the lesson compile's real draft and decision calls, on that
     slice and trace alone, file a new card in the live vault. The card is
     born marked as a test (`instrument: canary`, `canary: <word>`), and this
     run may only add: it can't augment, supersede or reinforce a real note.
  4. **index** — the memory daemon's search finds the card by its word.
  5. **embed** — `agentmd embed`, the same command the nightly retrieval gate
     runs, gives the card its embedding, scoped to the card alone. The daemon
     indexes a note's words as soon as it is written, but its embedding only
     when an embed run comes round. Recall ranks by both, so a card with words
     and no embedding loses to older notes that have both: a real card meets
     its first question after that run, and the canary's ask has to as well.
  6. **ask** — a new session asks for the fact through the recall hook's own
     code, and the card is among what it is handed. It has the time any session
     has; if that misses the card it asks again with longer, and a card only the
     second ask was handed passes with a note that a real session missed it.
  7. **hidden** — the same question from an ordinary session is not handed the
     card. The recall hook serves a canary card only to a process naming its
     word. The daemon's own search tool knows no such wall: a session that
     searches the vault by hand in the few minutes the card lives could see it.
  8. **removal** — the card is deleted, the search no longer finds it, and no
     note under the memory root holds the word.

The first stage that fails is the one the record names (`stopped_at`); the
stages after it are not run, except removal, which runs whenever a card was
filed. A canary card left by an earlier night that died half-way is removed
first, so no test card outlives a second night.

# What it costs, and what it spends against

Two Sonnet calls, the compile's draft and decision, about 5 to 20 cents. The
embed runs the local model on this machine and spends nothing, but it starts
an embedder of its own, which can take a few minutes cold. Each call
asks the night's spend ledger first (`spend_ledger`, 10 dollars a night across
every check), under the name `canary`. The record and the last line printed
carry `total_cost_usd`, which the runner reads.

# What it leaves

A record a night under the runner's state folder, `canary/<night>.json`, kept
for 90 nights. Nothing in the vault: the card is gone by the time the run ends,
and the trace and the transcript were never there. The ask is a measurement,
not a recall: the daemon is asked as one, so no note's clock moves, and the
recall ledger, the heat and decay sidecars and the delivery log record nothing.

    python3 canary.py run [--json]          # the night's canary (the job)
    python3 canary.py last [--json]         # the newest record

Exit 0 when every stage passed; 1 when a stage failed or a card could not be
removed; 2 when the canary could not start (no vault configured).
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import secrets
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from typing import Callable, Optional

_HERE = pathlib.Path(__file__).resolve().parent
_MEMORY = _HERE.parents[1] / "harness" / "skills" / "memory" / "scripts"
for _p in (str(_HERE), str(_HERE.parent), str(_MEMORY)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import spend_ledger  # noqa: E402

STAGES = ("session", "trace", "card", "index", "embed", "ask", "hidden", "removal")
CHECK = "canary"
INSTRUMENT = "canary"
ASK_ENV = "AGENTM_CANARY_ASK"
# What the ordinary session's ask sets it to: a measurement, and no card's word.
NO_WORD = "-"
RECORD_DIR = "canary"
KEEP_NIGHTS = 90
# What the canary asks the ledger for before it starts: two calls at the
# compile's most a call may hold. Released at once; each call then holds its own.
GATE_USD = 1.50
# How long the daemon may take to index the card, and to forget it.
WAIT_SECONDS = 180.0
POLL_SECONDS = 2.0
# How long the embed may take: its embedder's cold start (the daemon gives it
# three minutes) and one note.
EMBED_TIMEOUT_S = 600
# The canary asks first with exactly the time a session has. If that misses the
# card it asks once more with this much, so a busy machine at 2 a.m. is not read
# as a broken recall. A card only the second ask was handed still passes, and
# the record says so (`ask_needed_longer`), with what answered the first: a real
# session would have missed the card.
ASK_BUDGET_MS = 5000
# What answered, from the hook's closing line. It stops before the terms it
# searched for, which hold the night's word.
_ANSWER = re.compile(r"\(engine: (.*?)(?:, scope=|\)(?=\s|$)|$)", re.M)
# A word of this shape is nobody's: "canary" and eight letters drawn at random.
WORD_PREFIX = "canary"
_LETTERS = "bcdfghjklmnpqrstvwxz"
_WORD = re.compile(rf"\b{WORD_PREFIX}[{_LETTERS}]{{8}}\b")


# The line the recall hook always ends on, matched or not.
LOADED_LINE = "[memory-recall-prompt-submit] Loaded"
# What that line says when no search finished.
UNSEARCHED = "NOTHING WAS SEARCHED"


_FRONT_LINE = re.compile(r"^(?:[A-Za-z_][\w.-]*\s*:|\s|- |#)")


def frontmatter_of(text: str) -> str:
    """A note's frontmatter: the lines between an opening `---` on the first
    line and the next `---` line. Empty for a note with none. Line endings are
    read either way: a note saved on Windows has CRLF."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return ""
    end = text.find("\n---", 3)
    if end < 0:
        return ""
    front = text[4:end]
    # A note may open with a plain `---` rule and no frontmatter at all. Only a
    # block whose every line reads as YAML keys (`key:`, an indented or `- `
    # continuation, a comment) counts; prose or a code fence means it isn't one.
    lines = [ln for ln in front.split("\n") if ln.strip()]
    if not lines or not all(_FRONT_LINE.match(ln) for ln in lines):
        return ""
    return front


def marked(front: str, word) -> bool:
    """Whether frontmatter carries `instrument: canary` and `canary:` set to
    `word` (a string), or to any canary-shaped word (a compiled pattern)."""
    if not re.search(rf"^instrument: ['\"]?{INSTRUMENT}['\"]?\s*$", front, re.M):
        return False
    m = re.search(r"^canary: ['\"]?(\S+?)['\"]?\s*$", front, re.M)
    if not m:
        return False
    return bool(word.fullmatch(m.group(1))) if hasattr(word, "fullmatch") else m.group(1) == word


def make_word() -> str:
    return WORD_PREFIX + "".join(secrets.choice(_LETTERS) for _ in range(8))


def fact_for(word: str) -> tuple:
    """The operator's line and the agent's reply that plant tonight's fact."""
    # The word is a machine's name, which is something a reader types, so the
    # compile's plain-English rules keep it in the card (they write a made-up
    # label out of the prose, and a card without the word cannot be asked for).
    said = (f"From now on, always drain the relay's queue on the machine named {word} before you "
            "restart it. A restart with a full queue drops every waiting job.")
    reply = (f"Understood: before restarting the relay on {word} I will drain its queue first, "
             "because a restart with a full queue drops every waiting job.")
    return said, reply


def question_for(word: str) -> str:
    return f"What must I do before I restart the relay on {word}?"


# ── where things are ─────────────────────────────────────────────────────────

def memory_root() -> Optional[pathlib.Path]:
    """The live memory root: $MEMORY_ROOT (the runner exports it), else the
    kernel config's vault and memory root."""
    raw = (os.environ.get("MEMORY_ROOT") or os.environ.get("MEMORY_VAULT_PATH") or "").strip()
    if raw:
        return pathlib.Path(raw).expanduser()
    try:
        import harness_memory
        v = harness_memory.memory_root()
        return pathlib.Path(v) if v else None
    except Exception:
        return None


def vault_root(mem: pathlib.Path) -> pathlib.Path:
    import session_binding
    return pathlib.Path(session_binding._vault_root(mem) or mem)


def record_dir(state: Optional[pathlib.Path] = None) -> pathlib.Path:
    return (pathlib.Path(state) if state else spend_ledger.default_state_dir()) / RECORD_DIR


def subprocess_runner(argv, input_text=None, timeout=60, env=None):
    p = subprocess.run(argv, input=input_text, capture_output=True, encoding="utf-8", errors="replace",
                       timeout=timeout, env=env)
    return p.returncode, p.stdout, p.stderr


# ── the run ──────────────────────────────────────────────────────────────────

class Canary:
    """One night's canary. Every outside call goes through `runner` (argv in,
    `(code, stdout, stderr)` out) or `compile_card`, so tests can break any
    stage without a model or a daemon."""

    def __init__(self, *, memory_root: pathlib.Path, state_dir: Optional[pathlib.Path] = None,
                 runner: Callable = subprocess_runner, compile_card: Optional[Callable] = None,
                 compile_runner: Optional[Callable] = None,
                 ledger=None, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep, wait_s: float = WAIT_SECONDS,
                 poll_s: float = POLL_SECONDS, word: Optional[str] = None,
                 agentmd: Optional[str] = None):
        self.memory_root = pathlib.Path(memory_root)
        self.vault_root = vault_root(self.memory_root)
        self.state_dir = pathlib.Path(state_dir) if state_dir else spend_ledger.default_state_dir()
        self.runner = runner
        self.compile_card = compile_card or self._compile_card
        self.compile_runner = compile_runner  # the compile's own runner; None is the real one
        self.ledger = ledger
        self.clock, self.sleep = clock, sleep
        self.wait_s, self.poll_s = wait_s, poll_s
        self.word = word or make_word()
        self.agentmd = agentmd or os.environ.get("AGENTMD", "").strip() or "agentmd"
        self.session_id = str(uuid.uuid4())
        self.night = spend_ledger.night_of(self.clock())
        self.work = record_dir(self.state_dir) / f"work-{self.night}-{self.word}"
        self.stages: list = []
        self.cards: list = []          # memory-root-relative paths this run filed
        self.cost_usd = 0.0
        self.answered: dict = {}       # replies by the full id of the model that wrote them
        self.swept: list = []
        self.transcript: Optional[pathlib.Path] = None
        self.slice: Optional[dict] = None
        self.trace_lines: list = []
        # True when only the longer ask was handed the card, None when neither was.
        self.ask_needed_longer: Optional[bool] = None

    # each stage returns (ok, detail)

    def stage_session(self) -> tuple:
        import lesson_compile as lc
        said, reply = fact_for(self.word)
        cwd = str(self.work / "session")
        stamp = datetime.fromtimestamp(self.clock(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        rows = [
            {"type": "user", "sessionId": self.session_id, "cwd": cwd, "timestamp": stamp,
             "uuid": str(uuid.uuid4()), "message": {"role": "user", "content": said}},
            {"type": "assistant", "sessionId": self.session_id, "cwd": cwd, "timestamp": stamp,
             "uuid": str(uuid.uuid4()),
             "message": {"role": "assistant", "content": [{"type": "text", "text": reply}]}},
        ]
        folder = self.work / "session"
        folder.mkdir(parents=True, exist_ok=True)
        self.transcript = folder / f"{self.session_id}.jsonl"
        self.transcript.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        src = lc.Source(lc.CLAUDE, lc.claude_key(self.transcript), self.session_id, self.transcript)
        rows_read, _mark = lc.read_new(src, None)
        rec = lc.stage_record(src, rows_read, memory_root=self.memory_root, vault_root=self.vault_root,
                              scripted=set(), now=datetime.now(timezone.utc))
        if rec is None:
            return False, "the compile's reader found no conversation in the session"
        if self.word not in rec.get("text", ""):
            return False, "the session's slice lost the fact"
        self.slice = rec
        return True, f"a slice of {len(rec['text'])} characters holds the fact"

    def stage_trace(self) -> tuple:
        import episodic_trace as et
        import lesson_compile as lc
        scratch = self.work / "memory"
        (scratch / "memory").mkdir(parents=True, exist_ok=True)
        trace = et.from_transcript(self.transcript, session_id=self.session_id,
                                   history_path=self.work / "recall-history.jsonl", known=set(),
                                   memory_root=str(scratch))
        rel = et.write_trace(str(scratch), trace, known=set())
        if not rel:
            return False, "the trace writer wrote nothing for the session"
        text = (scratch / rel).read_text(encoding="utf-8")
        if self.word not in text:
            return False, "the trace does not hold the fact"
        day = str(trace.when)
        self.trace_lines = lc.traces_for(scratch, self.slice.get("project") or lc.GENERAL, {day})
        if not any(self.word in line for line in self.trace_lines):
            return False, "the compile's trace reader did not pick the trace up"
        return True, f"trace {rel} holds the fact"

    def _compile_card(self) -> dict:
        """The real compile on this slice and trace: `{"new": [...], "cost_usd": x,
        "error": "...", "answered": {model: replies}}`, `new` memory-root-relative."""
        import lesson_compile as lc
        settings = lc.Settings.from_config(lc.load_config())
        night = lc.Night(settings=settings, runner=self.compile_runner or lc.subprocess_runner,
                         memory_root=self.memory_root,
                         vault_root=self.vault_root, day=datetime.now().strftime("%Y-%m-%d"),
                         ledger=self.ledger,
                         stamps={"instrument": INSTRUMENT, "canary": self.word},
                         check=CHECK, always_ask=True)
        rep = lc.compile_project(night, self.slice.get("project") or lc.GENERAL, slices=[self.slice],
                                 automemory=[], history=[], traces=self.trace_lines)
        return {"new": list(rep.get("new") or []), "cost_usd": float(rep.get("cost_usd") or 0.0),
                "error": str(rep.get("error") or ""), "actions": rep.get("actions") or [],
                "answered": night.answered}

    def stage_card(self) -> tuple:
        # Ask the ledger for the night's whole canary first, so a night at its
        # cap records the canary's stop and says why. The compile then asks
        # again before each of its two calls.
        ledger = self.ledger if self.ledger is not None else spend_ledger.Ledger()
        self.ledger = ledger
        try:
            gate = ledger.ask(CHECK, GATE_USD, model="sonnet")
        except spend_ledger.Stopped as e:
            return False, str(e)
        ledger.release(gate)
        rep = self.compile_card()
        self.cost_usd += float(rep.get("cost_usd") or 0.0)
        self.answered = dict(rep.get("answered") or {})
        new = [str(r) for r in rep.get("new") or []]
        # Every new card this run filed is the canary's, whether or not it holds
        # the word, and every one is removed.
        self.cards = [r for r in new if (self.memory_root / r).is_file()]
        if rep.get("error"):
            return False, f"the compile stopped: {rep['error']}"
        holding = [r for r in self.cards if self.word in self._read(r)]
        if not holding:
            said = "; ".join(f"{a.get('action')}: {a.get('why', '')}"[:200] for a in rep.get("actions") or [])
            return False, "the compile filed no card holding the fact" + (f" ({said})" if said else "")
        unmarked = [r for r in self.cards if not self._marked(r)]
        if unmarked:
            return False, f"a card was filed without its test mark: {unmarked[0]}"
        return True, f"card {holding[0]} filed and marked"

    def _read(self, rel: str) -> str:
        try:
            return (self.memory_root / rel).read_text(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            return ""

    def _marked(self, rel: str, word: "str | None" = None) -> bool:
        """Whether the note's frontmatter carries the canary's mark and this
        night's word (or, with `word` a pattern, any canary word)."""
        return marked(frontmatter_of(self._read(rel)), word or self.word)

    def _vault_rel(self, rel: str) -> str:
        try:
            return (self.memory_root / rel).resolve().relative_to(self.vault_root.resolve()).as_posix()
        except ValueError:
            return rel

    def search(self) -> tuple:
        """The daemon's answer for the word: `(paths, problem)`. A measurement,
        so no note's clock moves."""
        argv = [self.agentmd, "search", "-json", "-surface", "measure", "-k", "10", self.word]
        try:
            code, out, err = self.runner(argv, timeout=60)
        except Exception as e:  # not on PATH, or no answer in time
            return [], f"the daemon could not be asked ({type(e).__name__})"
        if code != 0:
            return [], f"the daemon's search exited {code}: {(err or '').strip()[:200]}"
        try:
            data = json.loads(out) if out.strip() else {}
        except json.JSONDecodeError:
            return [], "the daemon's search answered something that is not JSON"
        rows = data.get("results", []) if isinstance(data, dict) else data if isinstance(data, list) else []
        return [r.get("path") for r in rows if isinstance(r, dict) and isinstance(r.get("path"), str)], ""

    def _until(self, done: Callable[[], tuple]) -> tuple:
        """Poll `done` (returning `(ok, detail)`) until it passes or time is up."""
        start = self.clock()
        ok, detail = done()
        while not ok and self.clock() - start < self.wait_s:
            self.sleep(self.poll_s)
            ok, detail = done()
        return ok, detail

    def stage_index(self) -> tuple:
        want = {self._vault_rel(r) for r in self.cards if self.word in self._read(r)}
        start = self.clock()

        def found():
            paths, problem = self.search()
            if problem:
                return False, problem
            if want & set(paths):
                return True, f"the daemon found the card after {self.clock() - start:.0f}s"
            return False, f"the daemon's search did not return the card within {self.wait_s:.0f}s"
        return self._until(found)

    def stage_embed(self) -> tuple:
        # The scope names the cards themselves (the daemon matches a scope entry
        # as a path or a folder), so the run embeds tonight's cards and no other
        # note. An empty scope would mean the configured one, the whole vault,
        # and the flag is split on commas, so neither is ever sent.
        rels = sorted({self._vault_rel(r) for r in self.cards})
        if not rels:
            return False, "there is no card to embed"
        if any("," in r for r in rels):
            return False, f"a card's path holds a comma, which the embed's scope can't name: {rels[0]}"
        argv = [self.agentmd, "embed", "-json", "-embed-scope", ",".join(rels)]
        try:
            code, out, err = self.runner(argv, timeout=EMBED_TIMEOUT_S)
        except Exception as e:  # not on PATH, or no answer in time
            return False, f"the embed could not be run ({type(e).__name__})"
        if code != 0:
            why = (err or "").strip().splitlines()
            return False, f"the embed exited {code}" + (f": {why[-1][:200]}" if why else "")
        try:
            rep = json.loads(out)
        except (json.JSONDecodeError, TypeError):
            rep = None
        if not isinstance(rep, dict):
            return False, "the embed answered something that is not a JSON report"
        def count(key: str, default=None):
            v = rep.get(key, default)
            return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None
        embedded, remaining, failed = count("embedded"), count("remaining"), count("failed", 0)
        if None in (embedded, remaining, failed):
            return False, "the embed's report has no usable counts"
        # The scope names only tonight's cards, so any refusal is one of them;
        # the report says which (a stalled run is one whose notes all failed).
        if failed:
            named = [p for p in rep.get("failed_paths") or [] if isinstance(p, str)]
            return False, f"the embedder refused {named[0] if named else 'the card'}"
        if remaining:
            return False, f"the card still has no embedding ({remaining} left to embed)"
        if embedded < 1:
            return False, "the embed found no card to embed (it left the index, or was never in it)"
        return True, "the card was embedded"

    def ask(self, *, as_canary: bool, patient: bool) -> tuple:
        """`agentmd hook prompt-submit`, run as a new session would run it:
        `(exit code, stdout, stderr)`. The canary's own ask names the word; an
        ordinary session's does not. A `patient` ask has `ASK_BUDGET_MS`; any
        other has the hook's own limits, whatever this process inherited."""
        env = dict(os.environ)
        env["MEMORY_ROOT"] = str(self.memory_root)
        env.pop(ASK_ENV, None)
        # The ask records nothing; the history is pointed at scratch as well,
        # in case an older agentmd runs it.
        env["AGENTM_RECALL_HISTORY"] = str(self.work / "recall-history.jsonl")
        env.pop("RECALL_BUDGET_MS", None)
        if patient:
            env["RECALL_BUDGET_MS"] = str(ASK_BUDGET_MS)
        # Set at all, the variable makes the ask a measurement that records
        # nothing; only the night's word lifts the card's wall. The ordinary
        # session's ask names no word, so it sees what any session sees.
        env[ASK_ENV] = self.word if as_canary else NO_WORD
        payload = json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "",
                              "cwd": str(self.work / "session"), "prompt": question_for(self.word)})
        argv = [self.agentmd, "hook", "prompt-submit"]
        try:
            code, out, err = self.runner(argv, input_text=payload, timeout=60, env=env)
        except Exception as e:
            return -1, "", f"recall could not be run ({type(e).__name__})"
        return code, out or "", err or ""

    def _served(self, out: str) -> bool:
        return any(f"`{self._vault_rel(r)}`" in out or f"`{r}`" in out
                   or pathlib.PurePosixPath(r).name in out for r in self.cards)

    def stage_ask(self) -> tuple:
        _code, out, err = self.ask(as_canary=True, patient=False)
        found = _ANSWER.search(err or "")
        first = found.group(1)[:160] if found else "it named no engine"
        if self._served(out):
            self.ask_needed_longer = False
            return True, f"recall handed the card to a new session (engine: {first})"
        _code, out, err = self.ask(as_canary=True, patient=True)
        if self._served(out):
            self.ask_needed_longer = True
            return True, (f"recall handed over the card only when given {ASK_BUDGET_MS // 1000}s, so a real "
                          f"session would have missed it (what a session got: {first})")
        why = (err or "").strip().splitlines()
        return False, f"recall did not hand the card to the canary's session (first ask: {first}" + (
            f"; second: {why[-1][:240]})" if why else ")")

    def stage_hidden(self) -> tuple:
        code, out, err = self.ask(as_canary=False, patient=True)
        if self._served(out):
            return False, "recall handed the test card to an ordinary session"
        # An empty answer proves nothing unless recall ran to its end: the hook
        # always closes with its transparency line, even when nothing matched.
        if code != 0 or LOADED_LINE not in (err or ""):
            why = (err or "").strip().splitlines()
            return False, f"the ordinary session's recall did not run to its end (exit {code})" + (
                f": {why[-1][:240]}" if why else "")
        if UNSEARCHED in err:
            return False, "the ordinary session's recall searched nothing, so it proves nothing about the card"
        return True, "an ordinary session was not handed the card"

    def remove(self, rels: list) -> list:
        """Delete these cards; returns the ones that could not be deleted."""
        left = []
        for rel in rels:
            p = self.memory_root / rel
            try:
                p.unlink(missing_ok=True)
            except OSError:
                left.append(rel)
        return left

    def stage_removal(self) -> tuple:
        # The cards the compile named go first, so a scan that fails below
        # never keeps a known card in the vault.
        left = self.remove(self.cards)
        # Then tonight's marked cards wherever they are: a compile that crashed
        # after filing one returned no list to name it.
        try:
            found = [rel for rel in self.notes_holding(self.word)
                     if rel not in self.cards and self._marked(rel)]
        except OSError as e:
            if left:
                return False, f"could not delete {left[0]}"
            return False, f"could not look through every folder for tonight's cards: {e}"[:300]
        self.cards.extend(found)
        left += self.remove(found)
        if left:
            return False, f"could not delete {left[0]}"
        gone = {self._vault_rel(r) for r in self.cards}

        def forgotten():
            paths, problem = self.search()
            if problem:
                return False, f"could not check the index: {problem}"
            still = gone & set(paths)
            if still:
                return False, f"the daemon still returns {sorted(still)[0]} after {self.wait_s:.0f}s"
            return True, ""
        ok, detail = self._until(forgotten) if gone else (True, "")
        if not ok:
            return False, detail
        holding = self.notes_holding(self.word)
        if holding:
            return False, f"a note still holds the word: {holding[0]}"
        return True, f"{len(self.cards)} card(s) deleted and gone from the index"

    def notes_holding(self, pattern) -> list:
        """Memory-root-relative notes whose text matches `pattern` (a word, or a
        compiled pattern). The walk follows a symlinked folder (once), and a
        folder it cannot read raises OSError: a scan that skipped part of the
        vault can't say a card is gone."""
        out, seen, problems = [], set(), []
        def unreadable(e: OSError) -> None:
            if not isinstance(e, FileNotFoundError):  # a folder removed mid-walk holds nothing
                problems.append(e)
        for d, dirs, files in os.walk(self.memory_root, followlinks=True,
                                      onerror=unreadable):
            real = os.path.realpath(d)
            if real in seen:
                dirs[:] = []
                continue
            seen.add(real)
            dirs[:] = [x for x in dirs if not x.startswith(".")]
            for f in files:
                if not f.endswith(".md") or f.startswith("."):
                    continue
                p = pathlib.Path(d) / f
                try:
                    text = p.read_text(encoding="utf-8", errors="replace")
                except FileNotFoundError:
                    continue
                except OSError as e:
                    problems.append(e)
                    continue
                hit = pattern.search(text) if hasattr(pattern, "search") else pattern in text
                if hit:
                    out.append(p.relative_to(self.memory_root).as_posix())
        if problems:
            raise problems[0]
        return sorted(out)

    def sweep(self) -> list:
        """Remove canary cards an earlier night left: a note marked
        `instrument: canary` whose `canary:` word has the canary's shape."""
        found = []
        for rel in self.notes_holding(_WORD):
            if self._marked(rel, _WORD):
                found.append(rel)
        left = self.remove(found)
        self.swept = [r for r in found if r not in left]
        return left

    def run(self) -> dict:
        started = self.clock()
        try:
            left_before = self.sweep()
        except Exception as e:  # a sweep that crashes can't say the vault is clean
            left_before = [f"(the sweep stopped: {type(e).__name__}: {e})"[:300]]
        stopped = None
        for name in STAGES[:-1]:
            t0 = self.clock()
            try:
                ok, detail = getattr(self, f"stage_{name}")()
            except Exception as e:  # a stage that crashes failed, and says how
                ok, detail = False, f"{type(e).__name__}: {e}"[:300]
            self.stages.append({"stage": name, "ok": ok, "detail": detail,
                                "seconds": round(self.clock() - t0, 1)})
            if not ok:
                stopped = name
                break
        t0 = self.clock()
        try:
            ok, detail = self.stage_removal()
        except Exception as e:
            ok, detail = False, f"{type(e).__name__}: {e}"[:300]
        self.stages.append({"stage": "removal", "ok": ok, "detail": detail,
                            "seconds": round(self.clock() - t0, 1)})
        if left_before:
            self.stages[-1]["ok"] = False
            self.stages[-1]["detail"] += f"; an earlier night's card would not delete: {left_before[0]}"
        if (not ok or left_before) and stopped is None:
            stopped = "removal"
        shutil.rmtree(self.work, ignore_errors=True)
        rec = {
            "night": self.night, "word": self.word,
            "started": datetime.fromtimestamp(started, timezone.utc).isoformat(timespec="seconds"),
            "seconds": round(self.clock() - started, 1),
            "passed": stopped is None, "stopped_at": stopped,
            "stages": self.stages, "cards": self.cards,
            "removed": ok and not left_before, "swept": self.swept,
            "ask_needed_longer": self.ask_needed_longer,
            "cost_usd": round(self.cost_usd, 4), "answered": self.answered,
        }
        self.save(rec)
        return rec

    def save(self, rec: dict) -> pathlib.Path:
        d = record_dir(self.state_dir)
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{rec['night']}.json"
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
        for old in sorted(d.glob("*.json"))[:-KEEP_NIGHTS]:
            old.unlink(missing_ok=True)
        return path


# ── reading the records ──────────────────────────────────────────────────────

def last_record(state: Optional[pathlib.Path] = None) -> Optional[dict]:
    files = sorted(record_dir(state).glob("*.json"))
    for f in reversed(files):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            return data
    return None


def describe(rec: dict) -> str:
    if rec.get("passed"):
        head = f"canary {rec.get('night')}: passed every stage"
        if rec.get("ask_needed_longer"):
            ask = next((s for s in rec.get("stages") or [] if s.get("stage") == "ask"), {})
            head += f", but {ask.get('detail', '')}"
    else:
        stage = next((s for s in rec.get("stages") or [] if s.get("stage") == rec.get("stopped_at")), {})
        head = f"canary {rec.get('night')}: stopped at {rec.get('stopped_at')} — {stage.get('detail', '')}"
    tail = f"; ${rec.get('cost_usd', 0):.2f}"
    if not rec.get("removed"):
        tail += "; NOT CLEANED UP — a test card may be left in the vault"
    return head + tail


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=("run", "last"))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.command == "last":
        rec = last_record()
        if rec is None:
            print("no canary has run")
            return 0
        print(json.dumps(rec, indent=2) if args.json else describe(rec))
        return 0
    mem = memory_root()
    if mem is None or not mem.is_dir():
        print("canary: no memory root (MEMORY_ROOT or the kernel config)", file=sys.stderr)
        print(json.dumps({"total_cost_usd": 0.0}))
        return 2
    rec = Canary(memory_root=mem).run()
    print(json.dumps(rec, indent=2) if args.json else describe(rec))
    print(json.dumps({"total_cost_usd": rec["cost_usd"], "stopped_at": rec["stopped_at"]}))
    return 0 if rec["passed"] and rec["removed"] else 1


if __name__ == "__main__":
    sys.exit(main())
