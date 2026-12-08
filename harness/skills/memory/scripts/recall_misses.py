#!/usr/bin/env python3
"""recall_misses.py — what recall should have given, read from the night's lessons.

The lesson compile already does the hard part each night. For every lesson it
drafts, it searches the vault and decides whether the lesson is new, adds to a
card already on file (augment), or adds nothing because a card already says it
(drop). An augment or a drop that names a card is a match: a session worked
something out that the vault already held. This pass asks one question of each
match, with no model call: did recall give that card to the session?

  * **Missed** — the card was on file before the session and recall did not
    inject it. Recall should have found it.
  * **Given but unused** — recall injected it, and the session worked the lesson
    out again anyway.
  * **Unknown** — the session's injections cannot be read: an Antigravity
    session (its transcripts do not record what the recall hook injected), or
    a transcript no longer on disk. Never counted as missed.

What is not counted, each for a reason:

  * a card in the always-load set — every session already carries it;
  * a card in the session's standing instructions — its instruction files and
    what its session-start hooks loaded name it;
  * a card written during the session (or after it) — it was not on file when
    the session needed it. A card whose text names the session (its evidence,
    or an addition dreaming made from it) was written from it, however long
    ago the conversation began; otherwise the card's first commit to the vault
    is compared with the part of the session the night read;
  * a card already counted in the last seven days — one card counts once a
    week, however many sessions repeat its lesson.

The lesson compile drops the transcripts' attachment records on purpose (they
are not conversation), so the injections are read here, from the transcript,
with `scripts/health/recall_traffic.py`'s parser rather than a second one.

**Where it runs.** At the end of the lesson compile's own night, after the
compile writes its record: it reads only that record, the session transcripts
and the vault, all on this machine, so it needs no job of its own, no model and
no spend, and the dreaming binary (later in the same window) finds tonight's
record on disk. A failure here is reported in the compile's output and never
fails the compile.

    recall_misses.py night [--vault-path P]              # the latest compile run
    recall_misses.py backtest [--vault-path P] [--out D] # every recorded run

Each night writes `<engine state>/recall-misses/<night>.json`.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import engine_state  # noqa: E402

STATE_SUBDIR = "recall-misses"
WINDOW_DAYS = 7
MISSED = "missed"
UNUSED = "given_unused"
UNKNOWN = "unknown"
KINDS = (MISSED, UNUSED, UNKNOWN)

# Why a match is left out. The words are the record's, read by the night page.
ALWAYS_LOAD = "always-load"
STANDING = "standing instructions"
DURING = "written during the session"
AFTER = "written after the session"
UNDATED = "no date the card was written"
NO_CARD = "card not found"
COUNTED = "counted this week"

# `N3.2` is the decision's name for candidate 3's second neighbour. A `T` ref is
# a lesson written earlier the same night, never on file before a session.
_REF = re.compile(r"(?<![0-9A-Za-z])N(\d+)\.(\d+)(?!\d)")
# A title this short appears in instruction text by accident.
MIN_TITLE_MATCH = 20


def state_dir() -> Path:
    return engine_state.engine_state_dir() / STATE_SUBDIR


def runs_path() -> Path:
    return engine_state.engine_state_dir() / "lesson-compile" / "runs.jsonl"


def _ts(value) -> "datetime | None":
    if not isinstance(value, str) or not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def night_of(at: datetime) -> date:
    """The night's date, as the lesson compile names its day: local time."""
    return at.astimezone().date()


# ── the injection reader ─────────────────────────────────────────────────────

def load_traffic():
    """`scripts/health/recall_traffic.py`, loaded by path from this checkout or
    release, or None when it is not there (every session then reads as
    unknown, never as missed)."""
    path = _HERE.parents[3] / "scripts" / "health" / "recall_traffic.py"
    if not path.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("recall_misses_traffic", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception:
        return None
    return mod if hasattr(mod, "injections_from") and hasattr(mod, "read_records") else None


# ── the matches ──────────────────────────────────────────────────────────────

def targets(action: dict, searched: list) -> list:
    """The cards one decision matched, as the compile's search named them. An
    augment's card is its target; a drop names its card in its reason (the
    record keeps a drop's target empty). Each `N<c>.<n>` is candidate c's n-th
    neighbour in the run's `searched` list, numbered from 1 as the decision
    saw them."""
    kind = action.get("action")
    if kind == "augment":
        text = str(action.get("target") or "")
    elif kind == "drop":
        text = str(action.get("why") or "")
    else:
        return []
    out: list = []
    for c, n in _REF.findall(text):
        ci, ni = int(c) - 1, int(n) - 1
        if not (0 <= ci < len(searched)):
            continue
        ns = searched[ci].get("neighbours") or [] if isinstance(searched[ci], dict) else []
        if 0 <= ni < len(ns) and isinstance(ns[ni], str) and ns[ni] not in out:
            out.append(ns[ni])
    return out


@dataclass
class Card:
    rel: str
    path: "Path | None"
    stem: str
    title: str = ""
    created: "date | None" = None
    text: str = ""


def _frontmatter(text: str) -> dict:
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    out = {}
    for line in text[4:end if end > 0 else 0].splitlines():
        m = re.match(r"^(\w+):\s*(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return out


def load_card(rel: str, *, memory_root: Path, vault_root: Path) -> Card:
    """A card by the path the search gave: memory-root-relative where it falls
    under the memory root, else vault-relative."""
    stem = Path(rel).stem
    for base in (memory_root, vault_root):
        p = Path(base) / rel
        if p.is_file():
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            fm = _frontmatter(text)
            try:
                created = date.fromisoformat(str(fm.get("created") or "")[:10])
            except ValueError:
                created = None
            return Card(rel, p, stem, str(fm.get("title") or ""), created, text)
    return Card(rel, None, stem)


def git_born(vault_root: Path):
    """When a card was first added to the vault's git history, following
    renames; None outside a repository. The vault's commits can trail the
    write, which only ever makes a card look newer — never missed by mistake."""
    def born(path: Path) -> "datetime | None":
        try:
            r = subprocess.run(["git", "-C", str(vault_root), "log", "--follow", "--diff-filter=A",
                                "--format=%aI", "--", str(Path(path).resolve())],
                               capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return None
        lines = [ln for ln in r.stdout.splitlines() if ln.strip()] if r.returncode == 0 else []
        return _ts(lines[-1]) if lines else None
    return born


# ── the sessions ─────────────────────────────────────────────────────────────

@dataclass
class Session:
    sid: str
    host: str                       # claude-code | antigravity | gone | unread
    start: "datetime | None" = None  # the first record of the part the night read
    end: "datetime | None" = None    # its last record before the compile ran
    injected: set = field(default_factory=set)
    standing: str = ""
    ids: list = field(default_factory=list)


def _content_text(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(_content_text(v) for v in value)
    if isinstance(value, dict):
        return _content_text(value.get("text") or value.get("content") or "")
    return ""


def standing_text(recs: list) -> str:
    """What a session carried from its start: the instruction files the host
    loaded, and what the session-start hooks printed into it."""
    out = []
    for rec in recs:
        att = rec.get("attachment") or {}
        if att.get("type") == "instructions":
            for f in att.get("files") or []:
                if isinstance(f, dict):
                    out.append(str(f.get("content") or ""))
        elif att.get("hookEvent") == "SessionStart":
            out.append(_content_text(att.get("stdout")))
            out.append(_content_text(att.get("content")))
    return "\n".join(t for t in out if t)


def read_session(sid: str, *, since: "datetime | None", until: datetime, claude_root: Path,
                 agy_roots: list, traffic) -> Session:
    """One session as the night saw it: the part the night read (its records
    after `since`, up to the compile's run), every recall injection up to the
    run, and what it carried from its start.

    The part, not the whole session: one conversation can run for months, and
    every card written since it began would read as written in it. A card the
    session wrote earlier is caught by its text instead (`classify`)."""
    files = [p for p in sorted(Path(claude_root).glob(f"*/{sid}.jsonl")) if "agentm-neutral-cwd" not in str(p)]
    if not files:
        if any((Path(r) / "brain" / sid).is_dir() for r in agy_roots):
            return Session(sid, "antigravity")
        return Session(sid, "gone")
    if traffic is None:
        return Session(sid, "unread")
    s = Session(sid, "claude-code", ids=[sid])
    stamps, window = [], []
    standing = []
    for f in files:
        recs = traffic.read_records(f) or []
        standing.append(standing_text(recs))
        for rec in recs:
            t = _ts(rec.get("timestamp"))
            if t is None or t > until:
                continue
            stamps.append(t)
            if since is None or t > since:
                window.append(t)
        for inj in traffic.injections_from(recs, sid):
            t = _ts(inj.get("ts"))
            if t is not None and t > until:
                continue
            s.injected.update(inj.get("slugs") or [])
    s.standing = "\n".join(t for t in standing if t)
    span = window or stamps
    if span:
        s.start, s.end = min(span), max(span)
    return s


def merged(sessions: list, label: str) -> Session:
    """Several sessions read as one, for a night recorded before decisions named
    theirs: given if any was given, standing if any carried it, on file only if
    it predates the earliest."""
    live = [s for s in sessions if s.host == "claude-code" and s.start is not None]
    if not live:
        return Session(label, "none")
    out = Session(label, "claude-code", min(s.start for s in live), max(s.end for s in live))
    for s in live:
        out.injected |= s.injected
        out.ids += s.ids
    out.standing = "\n".join(s.standing for s in live)
    return out


_STAMP = re.compile(r'"timestamp"\s*:\s*"([^"]+)"')


def _stamps(p: Path) -> list:
    """Every record time in one transcript, sorted. A plain scan, not a JSON
    parse: the back-test reads every recent transcript once."""
    out = []
    try:
        with p.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"timestamp"' not in line:
                    continue
                m = _STAMP.search(line)
                t = _ts(m.group(1)) if m else None
                if t is not None:
                    out.append(t)
    except OSError:
        return []
    return sorted(out)


def sessions_by_project(project: str, *, since: datetime, until: datetime, claude_root: Path,
                        vault_root: Path, index: "dict | None" = None) -> list:
    """The session ids of a project with records between two runs, for nights
    recorded before decisions named their sessions. Every transcript touched
    since the first `since` asked is read once into `index` (path → project
    and record times); a back-test passes the same index to every night."""
    import bisect
    import session_binding
    index = {} if index is None else index
    if not index:
        folders: dict = {}
        for p in sorted(Path(claude_root).glob("*/*.jsonl")):
            if "agentm-neutral-cwd" in str(p) or p.stat().st_mtime < since.timestamp():
                continue
            if p.parent.name not in folders:
                folders[p.parent.name] = (session_binding.project_for_transcript_folder(p.parent.name, vault_root)
                                          or "general")
            index[p] = (folders[p.parent.name], _stamps(p))
        index.setdefault(None, None)  # built, even when empty
    out = []
    for p, entry in index.items():
        if p is None or entry[0] != project or p.stem in out:
            continue
        stamps = entry[1]
        i = bisect.bisect_right(stamps, since)
        if i < len(stamps) and stamps[i] <= until:
            out.append(p.stem)
    return out


# ── the sort ─────────────────────────────────────────────────────────────────

def classify(card: Card, session: Session, *, always_load: set, born) -> "tuple[str | None, str]":
    """One match's kind, or (None, why it is not counted)."""
    if card.path is None:
        return None, NO_CARD
    if card.stem in always_load:
        return None, ALWAYS_LOAD
    if session.host == "antigravity":
        return UNKNOWN, "Antigravity session: its injections are not recorded"
    if session.host == "gone":
        return UNKNOWN, "transcript no longer on disk"
    if session.host == "none":
        return UNKNOWN, "no transcript of the project's night on disk"
    if session.host == "unread" or session.start is None:
        return UNKNOWN, "transcript holds nothing before the night"
    text = session.standing
    if card.stem in text or (len(card.title) >= MIN_TITLE_MATCH and card.title.lower() in text.lower()):
        return None, STANDING
    # A card that names the session — its evidence, or an addition dreaming
    # made from it — was written from this conversation, whenever that was.
    if any(re.search(rf"(?<![0-9A-Za-z]){re.escape(i[:8])}", card.text) for i in session.ids if len(i) >= 8):
        return None, DURING
    at = born(card.path) if born else None
    if at is not None:
        if at >= session.start:
            return None, DURING if at <= session.end else AFTER
    elif card.created is not None:
        # A day, not a time: a card dated the session's first day may have been
        # written in it, so it is not counted.
        if card.created >= session.start.astimezone().date():
            return None, DURING
    else:
        return None, UNDATED
    return (UNUSED if card.stem in session.injected else MISSED), ""


def counted_before(out_dir: Path, night: date, at: str = "") -> dict:
    """Cards counted in the six nights before this one, and by an earlier run
    the same night: stem → night. The run `at` itself is left out, so sorting
    a run again does not count its cards against themselves."""
    seen: dict = {}
    for back in range(WINDOW_DAYS - 1, -1, -1):
        d = night - timedelta(days=back)
        try:
            rec = json.loads((out_dir / f"{d.isoformat()}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for kind in (MISSED, UNUSED):
            for m in rec.get(kind) or []:
                if isinstance(m, dict) and m.get("stem") and m.get("run") != at:
                    seen[m["stem"]] = d.isoformat()
    return seen


def sort_run(run: dict, *, since: "datetime | None", memory_root: Path, vault_root: Path,
             claude_root: Path, agy_roots: list, traffic, born, always_load: set,
             counted: dict, index: "dict | None" = None) -> dict:
    """Sort one compile run's matches. `counted` (stem → night) is read and
    extended: a card already in it is not counted again."""
    at = _ts(run.get("at"))
    if at is None:
        raise ValueError("the run has no time")
    night = night_of(at)
    rec = {"night": night.isoformat(), "at": run["at"], "since": since.isoformat() if since else None,
           "window": {"from": (night - timedelta(days=WINDOW_DAYS - 1)).isoformat(), "to": night.isoformat()},
           MISSED: [], UNUSED: [], UNKNOWN: [], "excluded": []}
    cache: dict = {}
    born_cache: dict = {}

    def born_once(p):
        if p not in born_cache:
            born_cache[p] = born(p) if born else None
        return born_cache[p]

    def session(sid):
        if sid not in cache:
            cache[sid] = read_session(sid, since=since, until=at, claude_root=claude_root,
                                      agy_roots=agy_roots, traffic=traffic)
        return cache[sid]

    for proj in run.get("projects") or []:
        project = str(proj.get("project") or "")
        searched = proj.get("searched") or []
        for act in proj.get("actions") or []:
            if not isinstance(act, dict):
                continue
            cards = targets(act, searched)
            if not cards:
                continue
            if "sessions" in act:
                matched_by = "session"
                pairs = [(sid, session(sid)) for sid in act.get("sessions") or []]
            else:
                matched_by = "project and date"
                sids = (sessions_by_project(project, since=since, until=at, claude_root=claude_root,
                                            vault_root=vault_root, index=index) if since else [])
                label = f"{len(sids)} sessions of {project}"
                pairs = [(label, merged([session(s) for s in sids], label))]
            for rel in cards:
                card = load_card(rel, memory_root=memory_root, vault_root=vault_root)
                for sid, sess in pairs:
                    kind, why = classify(card, sess, always_load=always_load, born=born_once)
                    entry = {"card": rel, "stem": card.stem, "title": card.title, "project": project,
                             "session": sid, "action": act.get("action"), "why": act.get("why") or "",
                             "matched_by": matched_by, "run": run["at"]}
                    if kind in (MISSED, UNUSED) and card.stem in counted:
                        kind, why = None, f"{COUNTED} ({counted[card.stem]})"
                    if kind is None:
                        rec["excluded"].append(dict(entry, reason=why))
                        continue
                    if kind == UNKNOWN:
                        entry["reason"] = why
                    else:
                        counted[card.stem] = night.isoformat()
                    rec[kind].append(entry)
    rec["counts"] = counts(rec)
    return rec


def counts(rec: dict) -> dict:
    by: dict = {}
    for e in rec.get("excluded") or []:
        reason = re.sub(r" \(.*\)$", "", str(e.get("reason") or ""))
        by[reason] = by.get(reason, 0) + 1
    return {MISSED: len(rec.get(MISSED) or []), UNUSED: len(rec.get(UNUSED) or []),
            UNKNOWN: len(rec.get(UNKNOWN) or []), "excluded": dict(sorted(by.items()))}


def write_record(out_dir: Path, rec: dict) -> Path:
    """`<night>.json`. A second compile run on the same night adds to the
    night's record rather than replacing it; the same run sorted again
    replaces its own part."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{rec['night']}.json"
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = None
    if isinstance(old, dict):
        for key in (MISSED, UNUSED, UNKNOWN, "excluded"):
            rec[key] = [e for e in old.get(key) or [] if e.get("run") != rec["at"]] + rec[key]
        runs = set(old.get("runs") or []) | {rec["at"]}
        rec["runs"] = sorted(runs, key=_ts)
        if old.get("since") and rec["runs"][0] != rec["at"]:
            rec["since"] = old["since"]
        rec["counts"] = counts(rec)
    else:
        rec["runs"] = [rec["at"]]
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


# ── the entry points ─────────────────────────────────────────────────────────

def _runs() -> list:
    out = []
    try:
        lines = runs_path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and _ts(rec.get("at")) is not None:
            out.append(rec)
    return sorted(out, key=lambda r: _ts(r["at"]))


def _context(memory_root: Path) -> dict:
    import lesson_compile
    import session_binding
    import vault_layout
    vault_root = session_binding._vault_root(memory_root) or Path(memory_root)
    try:
        always = {p.stem for p in vault_layout.always_load_files(memory_root)}
    except Exception:
        always = set()
    return {"memory_root": Path(memory_root), "vault_root": Path(vault_root),
            "claude_root": lesson_compile.claude_projects_root(), "agy_roots": lesson_compile.agy_roots(),
            "traffic": load_traffic(), "born": git_born(Path(vault_root)), "always_load": always}


def sort_latest(*, memory_root: Path, out_dir: "Path | None" = None, ctx: "dict | None" = None) -> dict:
    """Sort the newest compile run in `runs.jsonl` and write its night's record.
    Returns the counts, for the compile's output line."""
    runs = _runs()
    if not runs:
        return {"night": None, "counts": None}
    run = runs[-1]
    since = _ts(runs[-2]["at"]) if len(runs) > 1 else _ts(run["at"]) - timedelta(days=1)
    ctx = ctx or _context(memory_root)
    out_dir = out_dir or state_dir()
    night = night_of(_ts(run["at"]))
    rec = sort_run(run, since=since, counted=counted_before(out_dir, night, run["at"]), **ctx)
    path = write_record(out_dir, rec)
    return {"night": rec["night"], "counts": rec["counts"], "record": str(path)}


def backtest(*, memory_root: Path, out_dir: "Path | None" = None, ctx: "dict | None" = None) -> list:
    """Every recorded run, oldest first, into `out_dir` (by default a
    `backtest` folder beside the nightly records, so the live record stays the
    night's own)."""
    out_dir = out_dir or state_dir() / "backtest"
    ctx = dict(ctx or _context(memory_root))
    ctx.setdefault("index", {})
    out = []
    prev = None
    for run in _runs():
        at = _ts(run["at"])
        since = prev or at - timedelta(days=1)
        rec = sort_run(run, since=since, counted=counted_before(out_dir, night_of(at), run["at"]), **ctx)
        write_record(out_dir, rec)
        out.append(rec)
        prev = at
    return out


def main(argv: "list | None" = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=("night", "backtest"))
    ap.add_argument("--vault-path", help="memory root (else $MEMORY_ROOT)")
    ap.add_argument("--out", help="where the records go (backtest)")
    args = ap.parse_args(argv)
    import lesson_compile
    memory_root = lesson_compile._memory_root(args.vault_path)
    if memory_root is None or not memory_root.is_dir():
        print("[recall-misses] no vault resolved: pass --vault-path or set MEMORY_ROOT", file=sys.stderr)
        return 1
    if args.command == "night":
        print(json.dumps(sort_latest(memory_root=memory_root), sort_keys=True))
        return 0
    recs = backtest(memory_root=memory_root, out_dir=Path(args.out) if args.out else None)
    print(json.dumps([{"night": r["night"], "counts": r["counts"]} for r in recs], sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
