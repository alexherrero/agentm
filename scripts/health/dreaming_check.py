#!/usr/bin/env python3
"""The nightly dreaming check: did tonight's changes lose an answer?

The night rewrites, merges and retires cards. This asks a fixed set of
questions before the night's first writer runs and again after its last, and a
question that was answered before and isn't after is an answer the night lost.
One lost answer makes the night FAILED. It makes no model call and spends
nothing.

# What counts as an answer

A question is asked the way the recall hook asks: the same search terms, the
same search mode and the same folders left out. It is answered when one of the
first `K` notes that come back holds the answer: at least one spelling from
every group in the question's `answer`. So a card may be renamed, reworded,
merged into another or retired, and the question stays answered as long as the
fact can still be found. A merge that drops the fact loses it.

Both askings embed first, as the retrieval gate does. A note rewritten a minute
ago has words in the index and no current embedding, and would look lost when
it is only waiting. If the embeddings can't be brought up to date, or the search
keeps failing or answering from words alone, the check says it could not run. In both askings a
question with no answer is asked again, `RETRIES` times, before that counts.

# The question set

`dreaming-questions.json`, in the vault's diagnostics folder beside the
retrieval gate's results. It quotes the operator's own notes, so it lives in
their vault and never in this repo. It is JSON, so the index never reads it and
it can't answer itself:

    {"questions": [{"id": "relay-queue",
                    "question": "What do I do before restarting the relay?",
                    "answer": [["drain", "empty"], ["queue"]]}]}

The set is fixed: a night whose set changed between the two askings is not
compared. When a fact really changes, edit its answer by hand.

# The record

`dreaming-check/<night>.json` in the runner's state folder: both askings, how
many cards changed between them, and each lost question, with whether any live
note still holds its answer.

    dreaming_check.py before   # before the night's first writer
    dreaming_check.py after    # after its last; exit 1 when an answer was lost
    dreaming_check.py row      # the proof page's "dreaming" row

To try it by hand, give `before` and `after` the flag `--try`: the record is
kept apart and no row reads it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import shutil
import sys
import tempfile
import time
from typing import Callable, Optional

_HERE = pathlib.Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import canary  # noqa: E402  (also puts the memory skill's scripts on the path)
import night_records as nr  # noqa: E402
import spend_ledger  # noqa: E402

CHECK = "dreaming-check"
ROW = "dreaming"
QUESTIONS_NAME = "dreaming-questions.json"
QUESTIONS_ENV = "AGENTM_DREAMING_QUESTIONS"
K = 10
RETRIES = 2
RETRY_SECONDS = 20.0
SEARCH_TIMEOUT_S = 60
EMBED_TIMEOUT_S = 1200
# The folders whose cards the night changes.
CARD_FOLDERS = ("memory/semantic", "memory/procedural", "memory/crystallized")
# The runner's jobs that change cards at night.
DREAMING_JOBS = ("dreaming-lessons", "enrich-nightly", "dreaming", "restated-nightly",
                 "crystallize-weekly", "dream")


class CannotAsk(Exception):
    """The questions could not be put, so nothing is known about any answer."""


# ── the question set ─────────────────────────────────────────────────────────

def questions_path(memory_root: pathlib.Path) -> pathlib.Path:
    raw = os.environ.get(QUESTIONS_ENV, "").strip()
    if raw:
        return pathlib.Path(raw).expanduser()
    return pathlib.Path(memory_root) / "diagnostics" / "health" / QUESTIONS_NAME


def load_questions(p: pathlib.Path) -> tuple:
    """`(questions, digest)`. A set with a malformed question is refused whole:
    a question that can't be asked would read as one that was never answered."""
    try:
        raw = p.read_bytes()
        data = json.loads(raw.decode("utf-8"))
    except FileNotFoundError:
        raise CannotAsk(f"there is no question set ({p.name})") from None
    except (OSError, ValueError, RecursionError) as e:
        raise CannotAsk(f"the question set can't be read ({type(e).__name__})") from None
    rows = data.get("questions") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise CannotAsk("the question set holds no questions")
    seen = set()
    for i, q in enumerate(rows, 1):
        ok = (isinstance(q, dict)
              and all(isinstance(q.get(k), str) and q[k].strip() for k in ("id", "question"))
              and isinstance(q.get("answer"), list) and q["answer"]
              and all(isinstance(g, list) and g and all(isinstance(s, str) and s.strip() for s in g)
                      for g in q["answer"]))
        if not ok:
            raise CannotAsk(f"question {i} in the set is malformed")
        if not all(plain(s) for g in q["answer"] for s in g):
            raise CannotAsk(f"question {i} in the set has an answer that is only quote or emphasis marks")
        if q["id"] in seen:
            raise CannotAsk(f"two questions share the id {q['id']}")
        seen.add(q["id"])
    return rows, hashlib.sha256(raw).hexdigest()[:16]


_MARKUP = re.compile(r"[*_`\"'\u2018\u2019\u201c\u201d]+")


def plain(text: str) -> str:
    """Lower case, one space between words, no quotes or emphasis marks."""
    return re.sub(r"\s+", " ", _MARKUP.sub("", text)).strip().lower()


def holds(text: str, answer: list) -> bool:
    """Whether the text holds the answer: one spelling from every group, each
    starting and ending where a word does ("9" is not in "19")."""
    t = plain(text)
    return all(any(re.search(rf"(?<!\w){re.escape(plain(s))}(?!\w)", t) for s in group)
               for group in answer)


_RETIRED = re.compile(r"^(?:status|lifecycle): *['\"]?(?:superseded|archived)\b", re.M)


def live_text(p: pathlib.Path) -> str:
    """A note's text, or nothing for one that is gone or retired: an index a
    moment behind can still return a card tonight's merge took out of use."""
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "" if _RETIRED.search(canary.frontmatter_of(text)) else text


# ── one asking ───────────────────────────────────────────────────────────────

class Check:
    """Every outside call goes through `runner` (argv in, `(code, stdout,
    stderr)` out), so a test can stand in for the daemon."""

    def __init__(self, *, memory_root: pathlib.Path, state_dir: Optional[pathlib.Path] = None,
                 questions: Optional[pathlib.Path] = None, runner: Callable = canary.subprocess_runner,
                 clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep,
                 agentmd: Optional[str] = None, trying: bool = False):
        self.memory_root = pathlib.Path(memory_root)
        self.vault_root = canary.vault_root(self.memory_root)
        self.state_dir = pathlib.Path(state_dir) if state_dir else spend_ledger.default_state_dir()
        self.questions = pathlib.Path(questions) if questions else questions_path(self.memory_root)
        self.runner, self.clock, self.sleep = runner, clock, sleep
        self.agentmd = agentmd or os.environ.get("AGENTMD", "").strip() or "agentmd"
        self.night = nr.TRY if trying else spend_ledger.night_of(self.clock())

    def _writers(self, **kw) -> list:
        """The jobs that change cards and have run in this night's window."""
        return [] if self.night == nr.TRY else nr.ran_on(self.night, DREAMING_JOBS, self.state_dir, **kw)

    @property
    def record_path(self) -> pathlib.Path:
        return nr.path(CHECK, self.night, self.state_dir)

    @property
    def cards_path(self) -> pathlib.Path:
        # Kept apart from the record, and only until the next night's first asking.
        return nr.folder(CHECK, self.state_dir) / f"{self.night}.cards"

    def embed(self) -> None:
        """Bring the embeddings up to date."""
        try:
            code, _out, err = self.runner([self.agentmd, "embed"], timeout=EMBED_TIMEOUT_S)
        except Exception as e:  # not on PATH, or no answer in time
            raise CannotAsk(f"the embed could not be run ({type(e).__name__})") from None
        if code != 0:
            last = (err or "").strip().splitlines()
            raise CannotAsk(f"the embed exited {code}" + (f": {last[-1][:200]}" if last else ""))

    def search(self, question: str, cwd: str) -> list:
        """The first K notes recall could hand over. A search that fails is
        tried again here: the first asking gets no second run once dreaming has
        begun, so a daemon restarting for a moment would cost the whole night."""
        for attempt in range(RETRIES):
            try:
                return self.search_once(question, cwd)
            except CannotAsk:
                self.sleep(RETRY_SECONDS)
        return self.search_once(question, cwd)

    def search_once(self, question: str, cwd: str) -> list:
        """The paths of one search, relative to the vault."""
        import recall
        terms = recall._daemon_query_terms(question) or question
        # The surface that moves no note's clock: nobody reads these answers.
        argv = [self.agentmd, "search", "-json", "-surface", "measure",
                "-k", str(K * recall.DAEMON_OVERFETCH), "-mode", recall.DAEMON_SEARCH_MODE,
                "-question", question, "-cwd", cwd, terms]
        try:
            code, out, err = self.runner(argv, timeout=SEARCH_TIMEOUT_S)
        except Exception as e:
            raise CannotAsk(f"the search could not be run ({type(e).__name__})") from None
        if code != 0:
            raise CannotAsk(f"the search exited {code}: {(err or '').strip()[:200]}")
        try:
            data = json.loads(out)
            paths = [str(r["path"]) for r in data["results"] or []]
            note = str(data.get("note") or "")
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            raise CannotAsk("the search answered something that is not a list of notes") from None
        if recall._DAEMON_HYBRID_DEGRADE_MARK in note:
            raise CannotAsk("the search answered from words alone, with no embedding of the question")
        return [p for p in paths
                if recall._daemon_admissible(p, include_inbox=False, include_archive=False)][:K]

    def answered(self, q: dict, cwd: str) -> bool:
        return any(holds(live_text(self.vault_root / rel), q["answer"])
                   for rel in self.search(q["question"], cwd))

    def ask_all(self, rows: list) -> list:
        """The ids that were answered, in the set's order, after the retries.
        Asked from an empty folder, so no project's rules decide what comes
        back."""
        cwd = tempfile.mkdtemp(prefix="agentm-dreaming-check-")
        try:
            got: set = set()
            for attempt in range(1 + RETRIES):
                left = [q for q in rows if q["id"] not in got]
                if not left:
                    break
                if attempt:
                    self.sleep(RETRY_SECONDS)
                got |= {q["id"] for q in left if self.answered(q, cwd)}
            return [q["id"] for q in rows if q["id"] in got]
        finally:
            shutil.rmtree(cwd, ignore_errors=True)

    def cards(self) -> dict:
        """Every card's path and a hash of its text. The canary's own is left
        out, and so are the folders' index pages, which the night rewrites."""
        out = {}
        for sub in CARD_FOLDERS:
            for p in sorted((self.memory_root / sub).rglob("*.md")):
                try:
                    raw = p.read_bytes()
                except OSError:
                    continue
                front = canary.frontmatter_of(raw.decode("utf-8", errors="replace"))
                if not canary.marked(front, canary._WORD) and not nr.index_page(front):
                    out[p.relative_to(self.memory_root).as_posix()] = hashlib.sha256(raw).hexdigest()[:16]
        return out

    def still_held(self, answer: list) -> bool:
        """Whether any live card still holds the answer, found or not."""
        return any(holds(live_text(p), answer) for sub in CARD_FOLDERS
                   for p in (self.memory_root / sub).rglob("*.md"))

    # the two askings

    def before(self) -> dict:
        """The night's first asking. One a night: the runner runs a failed job
        again, and a later asking would come after the changes it is meant to
        come before. So a good one stands, and once a job that changes cards has
        run there is no second try."""
        had = nr.read(self.record_path)
        begun = self._writers()
        if self.night != nr.TRY and had and isinstance(had.get("before"), dict) and (
                begun or not had["before"].get("problem")):
            return had
        side = {"at": self.clock(), "answered": [], "problem": ""}
        rec = {"night": self.night, "before": side, "after": None}
        try:
            if begun:
                raise CannotAsk(f"the night's changes had already begun ({', '.join(begun)})")
            rows, digest = load_questions(self.questions)
            rec.update(questions=len(rows), set=digest)
            self.embed()
            side["answered"] = self.ask_all(rows)
            nr.write(self.cards_path, self.cards())
            if self.night != nr.TRY:
                for old in self.cards_path.parent.glob("*.cards"):
                    if old != self.cards_path:
                        old.unlink()
        except CannotAsk as e:
            side["problem"] = str(e)
        nr.write(self.record_path, rec)
        return rec

    def after(self) -> dict:
        """The second asking, and the comparison. Run again the same night it
        asks again, since more may have changed, but an answer already lost
        stays lost: a card put right by hand must not hide what the night did."""
        rec = nr.read(self.record_path) or {"night": self.night}
        gone = {x["id"]: x for x in rec.get("lost") or []}
        side = {"at": self.clock(), "answered": [], "problem": ""}
        rec.update(after=side, lost=list(gone.values()), changed=None,
                   ran=["a try by hand"] if self.night == nr.TRY else self._writers())
        first = rec.get("before")
        try:
            rows, digest = load_questions(self.questions)
            rec["questions"] = len(rows)
            if not isinstance(first, dict):
                raise CannotAsk("the questions were not asked before the night's changes")
            if first.get("problem"):
                raise CannotAsk(f"the first asking failed: {first['problem']}")
            if digest != rec.get("set"):
                raise CannotAsk("the question set changed during the night")
            self.embed()
            side["answered"] = [i for i in self.ask_all(rows) if i not in gone]
            rec["lost"] = [gone.get(q["id"]) or {"id": q["id"], "still_in_a_card": self.still_held(q["answer"])}
                           for q in rows
                           if q["id"] in first["answered"] and q["id"] not in side["answered"]]
            was, now = nr.read(self.cards_path), self.cards()
            if was is not None:
                rec["changed"] = sum(was.get(p) != now.get(p) for p in set(was) | set(now))
        except CannotAsk as e:
            side["problem"] = str(e)
        nr.write(self.record_path, rec)
        nr.prune(CHECK, self.state_dir)
        return rec


# ── the row ──────────────────────────────────────────────────────────────────

def _ids(side) -> list:
    """One asking's answered ids; raises for anything that isn't a list of them."""
    got = side["answered"]
    if not isinstance(got, list) or not all(isinstance(x, str) for x in got) or len(set(got)) != len(got):
        raise ValueError("not a list of question ids")
    return got


def judge(rec: dict) -> tuple:
    """`(state, why, lost)` for one night's record. `lost` is None for a check
    that did not finish: an unknown is never shown as 0. What was lost is worked
    out again from the two askings, so a record that disagrees with itself can't
    read as a clean night."""
    broken = nr.FAILED, "the night's record can't be read", None
    first, second = rec.get("before"), rec.get("after")
    if second is None:
        return nr.FAILED, "the questions were never asked again after the night's changes", None
    if not isinstance(second, dict) or not isinstance(first, (dict, type(None))):
        return broken
    problem = second.get("problem") or (first or {}).get("problem")
    if problem:
        return nr.FAILED, f"the check could not finish: {problem}", None
    try:
        before, after, total = _ids(first), _ids(second), rec["questions"]
        said = {x["id"]: x["still_in_a_card"] for x in rec["lost"]}
        lost = [q for q in before if q not in after]
        if isinstance(total, bool) or not isinstance(total, int) or total < len(before) or set(said) != set(lost):
            return broken
    except (KeyError, TypeError, ValueError):
        return broken
    if lost:
        names = [f"{q} ({'still in a card, but not found' if said[q] else 'in no live card'})" for q in lost]
        return nr.FAILED, f"lost {len(lost)} of {len(before)} answers: {', '.join(names)}", len(lost)
    if not before:
        return nr.FAILED, f"none of the {total} questions was answered before the night, so nothing could be lost", 0
    kept = f"kept all {len(before)} answers it had, of {total} questions ({len(after)} answered now)"
    changed = rec.get("changed")
    if isinstance(changed, bool) or not isinstance(changed, int) or changed < 1:
        return nr.UNCHECKED, f"{kept}, but no card changed between the two askings", 0
    if not rec.get("ran"):
        return nr.UNCHECKED, f"{kept}, but no dreaming job had run by the second asking", 0
    return nr.PROVEN, f"{kept}; {changed} card{'s' if changed > 1 else ''} changed", 0


def row(*, now: Optional[float] = None, state_dir: Optional[pathlib.Path] = None) -> dict:
    """The proof page's row, for the current night only."""
    now = time.time() if now is None else now
    night = nr.current(CHECK, now, state_dir)
    known = nr.nights(CHECK, state_dir)
    out = {"row": ROW, "night": night, "state": nr.STALE, "evidence": None, "lost": None, "why": ""}
    if night not in known:
        ran = nr.ran_on(night, DREAMING_JOBS, state_dir)
        if ran and known:
            out.update(state=nr.FAILED, why=f"dreaming ran on the night of {night} ({', '.join(ran)}) and was not checked")
        else:
            out["why"] = f"no check for the night of {night}; " + (
                f"the newest is {known[-1]}" if known else "none has run")
        return out
    rec = nr.read(nr.path(CHECK, night, state_dir))
    if rec is None or rec.get("night") != night:
        return {**out, "state": nr.FAILED, "why": f"the record for the night of {night} can't be read"}
    if rec.get("after") is None and night == spend_ledger.night_of(now) and now < nr.morning(night, nr.WINDOW_CLOSES_HOUR):
        # Tonight's check is half done. Last night's result is not tonight's.
        return {**out, "state": nr.UNCHECKED, "why": f"the night of {night} is still running"}
    state, why, lost = judge(rec)
    side = rec.get("after") or rec.get("before")
    asked = side.get("at") if isinstance(side, dict) else None
    if state != nr.FAILED:
        # A writer the runner held back can run in a later cycle, after the
        # second asking. What it changed was not checked.
        late = nr.ran_on(night, DREAMING_JOBS, state_dir, after=asked if isinstance(asked, (int, float)) else 0.0)
        if late:
            state, why, lost = nr.FAILED, f"{', '.join(late)} ran after the second asking, so its changes were not checked", None
    return {**out, "state": state, "why": why, "evidence": nr.local_time(asked), "lost": lost}


def render(r: dict) -> str:
    head = f"{r['row']}: {r['state']}"
    if r["evidence"]:
        head += f" (checked {r['evidence']})"
    return f"{head}. {r['why'][:1].upper()}{r['why'][1:]}."


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=("before", "after", "row"))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--try", dest="trying", action="store_true",
                    help="a run by hand: keep its record apart from the nights'")
    args = ap.parse_args(argv)
    nr.safe_output()
    if args.command == "row":
        r = row()
        print(json.dumps(r, sort_keys=True) if args.json else render(r))
        return 0
    mem = canary.memory_root()
    if mem is None or not mem.is_dir():
        print("dreaming check: no memory root (MEMORY_ROOT or the kernel config)", file=sys.stderr)
        return 2
    check = Check(memory_root=mem, trying=args.trying)
    if not args.trying and not nr.opened(check.clock()):
        print("dreaming check: tonight's window has not opened; use --try to run it by hand", file=sys.stderr)
        return 2
    if args.command == "before":
        rec = check.before()
        side = rec["before"]
        print(json.dumps(rec, indent=2) if args.json else
              f"dreaming check {rec['night']}, before: " + (
                  side["problem"] or f"{len(side['answered'])} of {rec['questions']} questions answered"))
        return 1 if side["problem"] else 0
    rec = check.after()
    state, why, _lost = judge(rec)
    print(json.dumps(rec, indent=2) if args.json else f"dreaming check {rec['night']}: {state} — {why}")
    return 1 if state == nr.FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
