#!/usr/bin/env python3
"""The nightly corpus health scorecard.

What the memory *is*, as opposed to what last night's run *did* — that second
report is the morning note (`morning_note.py`), which links this one. This is memory
statistics, the diversity meters, the retrieval numbers, component health, and
the memory context graph, written to one page, `latest_health_scorecard.md`
under `<memory root>/diagnostics/health/`, that a brief can link.

One page, rewritten each night (task 201). It used to be a new dated note a
night as well: seventy near-identical notes that search indexed and ranked
beside the notes a person wrote. What each night read now goes to
`history.jsonl` beside the page (`report_history.py`), a data file the index
never opens, holding every row of every night.

Not `scripts/health/health_score.py`. That name is already taken by the
harness's own capability scorecard — a different subject (are the designed
capabilities built and passing), a different destination
(`~/.cache/agentm/telemetry/`), and its own determinism gate. Two reports, two
names, one of which was here first.

# Nothing is fabricated

The rule this file is built around, and the reason for the `Reading` type below:
every number is either present *with the command that produced it*, or absent
*with the reason*. There is no third state and no default.

A zero standing in for "not measured" is the specific failure that makes a
dashboard worse than nothing. Nobody investigates a green number. A completeness
score of 0.00 on a corpus nobody has graded reads as a catastrophe; a diversity
meter of 0.00 on a corpus with no embedder reads as perfect variety. Both are the
same absence wearing two different disguises, and both would be believed.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

# The sibling import needs this directory on the path: run as a script it is
# already sys.path[0], but a foreign loader file-loads this module with a
# pristine path (the contract test_skill_modules_file_loadable pins).
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import drive_artifacts  # noqa: E402  (same skill dir)
import front_pages  # noqa: E402  (same skill dir)
import report_history  # noqa: E402  (same skill dir)
import retrieval_trend  # noqa: E402  (same skill dir)
from typing import Any, Optional

DAEMON_BIN = os.environ.get("AGENTMD", "agentmd")
_TIMEOUT_SECONDS = 300

# Where the health scorecards live, relative to the *memory root* rather than
# the vault root — joining onto the vault path instead produces a new top-level
# directory beside it, which is what the first run of this file did. Filing-v2
# part 2a promoted diagnostics out of the desk: per-system subdirectories under
# `agent/diagnostics/`, this writer's being `health/`.
DIAGNOSTICS_DIR = Path("diagnostics") / "health"
STABLE_NAME = "latest_health_scorecard.md"
# The report's name in `history.jsonl`, and the dated notes the history
# replaced: still read where they are on disk, never written again.
HISTORY_REPORT = "health-scorecard"
DATED_GLOB = "????-??-??-health-scorecard.md"
COMPLETENESS_RESULT_NAME = "latest_completeness.json"
# A grade older than this is not reported. Nothing schedules the grading pass, so
# its last result would otherwise be reprinted every night as if it were tonight's;
# one from 2026-08-27 was, until 2026-12-31.
COMPLETENESS_MAX_DAYS = 30

# The retrieval harness and the baseline it is guarded against, repo-relative.
EVAL_SCRIPT = "scripts/health/eval_retrieval_shipped.py"
PINNED_BASELINE = "scripts/health/fixtures/week1-gold/shipped-baseline.json"


def _cell(value) -> str:
    """One table cell's text, with pipes escaped.

    A `|` inside a cell ends the cell, so a reason that named a shell pipeline
    silently truncated its own row and left the table a column short. Escaped
    here rather than at each call site, because the next reason to contain one
    will not remember to.
    """
    return str(value).replace("|", r"\|")


@dataclass
class Reading:
    """One number, or one honest absence.

    `value` and `missing` are mutually exclusive by construction — a Reading is
    built through one of the two constructors below, never by hand.
    """

    label: str
    value: Optional[Any] = None
    unit: str = ""
    source: str = ""
    missing: str = ""
    note: str = ""

    @classmethod
    def measured(cls, label, value, *, source, unit="", note=""):
        return cls(label=label, value=value, unit=unit, source=source, note=note)

    @classmethod
    def unavailable(cls, label, why, *, source=""):
        """A number nobody has. `why` is shown verbatim in the report.

        Phrase it as what would make it available, not as an error. "no audit has
        been run" tells the reader what to do; "None" does not.
        """
        return cls(label=label, missing=why, source=source)

    def render(self) -> str:
        if self.missing:
            return (f"| {_cell(self.label)} | — | "
                    f"not measured: {_cell(self.missing)} |")
        shown = self.value
        if isinstance(shown, float):
            shown = f"{shown:.4f}"
        if self.unit:
            shown = f"{shown} {self.unit}"
        detail = self.note or f"`{self.source}`"
        return f"| {_cell(self.label)} | {_cell(shown)} | {_cell(detail)} |"


@dataclass
class Section:
    title: str
    readings: list = field(default_factory=list)
    blurb: str = ""

    def render(self) -> str:
        out = [f"## {self.title}", ""]
        if self.blurb:
            out += [self.blurb, ""]
        if not self.readings:
            out += ["Nothing to report yet.", ""]
            return "\n".join(out)
        out += ["| | | |", "|---|---|---|"]
        out += [r.render() for r in self.readings]
        out.append("")
        return "\n".join(out)


class DaemonUnavailable(RuntimeError):
    """The daemon could not answer.

    Raised rather than defaulted, for the reason in the module docstring: a
    scorecard that quietly reported zeros when the daemon was down would look
    exactly like a scorecard reporting a corpus in trouble.
    """


def _agentmd(args: list) -> Any:
    """Ask the daemon one question and parse its JSON.

    Returns the parsed answer, or raises DaemonUnavailable with what went wrong
    — the caller turns that into a `Reading.unavailable` carrying the reason.
    """
    argv = [DAEMON_BIN, args[0], "--json"] + args[1:]
    try:
        # `encoding` named explicitly: `text=True` alone decodes the child's
        # output with the *locale* encoding, which is cp1252 on Windows. The
        # daemon writes UTF-8 and its own messages carry em-dashes — the meters'
        # "no vectors to measure —" among them — so the default would mojibake
        # the reason a report is about to print.
        # Under the caller's own environment, memory-root export included. The
        # runner exports the memory root; until 2026-09-11 agentmd read that
        # variable as the vault root, the ledger answered "0 eligible" over a
        # corpus of 183 cards, and this report printed it as a measurement —
        # so the variable was stripped here before asking. The daemon now reads
        # the export as the memory root and derives the vault root from it,
        # the same way harness_memory does, so the strip is gone: a scratch
        # export reaches the daemon, and one meaning holds on both sides.
        proc = subprocess.run(argv, capture_output=True, text=True,
                              encoding="utf-8", timeout=_TIMEOUT_SECONDS)
    except FileNotFoundError as exc:
        raise DaemonUnavailable(
            f"{DAEMON_BIN} is not on PATH; set $AGENTMD to a built binary") from exc
    except subprocess.TimeoutExpired as exc:
        raise DaemonUnavailable(
            f"{DAEMON_BIN} {args[0]} did not answer within "
            f"{_TIMEOUT_SECONDS}s") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise DaemonUnavailable(
            f"{DAEMON_BIN} {args[0]} exited {proc.returncode}: "
            + (detail[-1][:200] if detail else "no reason given"))
    try:
        return json.loads(proc.stdout) if proc.stdout.strip() else None
    except json.JSONDecodeError as exc:
        raise DaemonUnavailable(
            f"{DAEMON_BIN} {args[0]} returned something that is not JSON") from exc


# ── the sections ────────────────────────────────────────────────────────────

CLASS_DIRS = ("semantic", "procedural", "episodic", "entities", "crystallized", "mocs")
_PROBE_LINE = re.compile(r"^probe:\s*['\"]?(self-probe|true|yes)['\"]?\s*$", re.M | re.I)


def is_self_probe(path: Path) -> bool:
    """Whether a note is the daemon's self-probe (`probe: self-probe` in its
    frontmatter): written and retired every day by design, and no card."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            head = fh.read(4096)
    except OSError:
        return False
    if not head.startswith("---"):
        return False
    return bool(_PROBE_LINE.search(head.split("\n---", 1)[0]))


def self_probes(vault: Path) -> int:
    """The self-probes in the classes, which `class_populations` leaves out."""
    mem = Path(vault) / "memory"
    return sum(1 for cls in CLASS_DIRS if (mem / cls).is_dir()
               for p in (mem / cls).glob("*.md") if is_self_probe(p))


def class_populations(vault: Path) -> "dict | None":
    """Memories per class directory, or None when the vault has no memory/.

    Filing-v2 part 3: the empty-shell failure — six class directories built
    and never populated while the corpus lived in a staging area — was
    invisible for months because nothing counted the classes. Each count is
    the flat `.md` files directly in the class (its generated `_index.md`
    aside); files in a subdirectory are the accumulate loop's supplement
    lanes, reported apart so a class that holds only lanes does not read as
    populated. The daemon's self-probe is no card and is left out (task 190);
    `self_probes` counts it apart."""
    mem = Path(vault) / "memory"
    if not mem.is_dir():
        return None
    out = {}
    for cls in CLASS_DIRS:
        d = mem / cls
        flat = lanes = 0
        if d.is_dir():
            for p in d.rglob("*.md"):
                if p.name == "_index.md" or drive_artifacts.is_artifact(p):
                    continue
                if p.parent == d:
                    flat += 0 if is_self_probe(p) else 1
                else:
                    lanes += 1
        out[cls] = (flat, lanes)
    return out


def _class_reading(vault) -> Reading:
    pops = class_populations(vault) if vault is not None else None
    if pops is None:
        return Reading.unavailable("class populations", "no memory/ under the vault",
                                   source="memory/<class>/ walk")
    total = sum(flat for flat, _ in pops.values())
    parts = []
    for cls, (flat, lanes) in pops.items():
        parts.append(f"{cls} {flat}" + (f" (+{lanes} in lanes)" if lanes else ""))
    probes = self_probes(vault)
    if probes:
        parts.append(f"{probes} self-probe(s) apart")
    return Reading.measured("class populations", total, source="memory/<class>/ walk",
                            note=" · ".join(parts))


def _needs_review_reading(vault) -> Reading:
    """The metadata soft inbox, counted (filing v2, the write path): notes
    filed at low confidence, captures still unfiled, probable duplicates
    flagged beside their twin. The design named this line as the alarm that
    replaces the pile the retired staging directory used to be."""
    if vault is None or not (Path(vault) / "memory").is_dir():
        return Reading.unavailable("needs review", "no memory/ under the vault",
                                   source="memory/<class>/ walk")
    import needs_review  # same skill dir
    summary = needs_review.summary(vault)
    parts = [f"{reason} {n}" for reason, n in summary["by_reason"].items() if n]
    return Reading.measured("needs review", summary["total"], source="memory/<class>/ walk",
                            note=(" · ".join(parts) or "nothing waiting") + f" · MOC {needs_review.MOC_REL}")


def _writes_reading(vault, *, today=None) -> Reading:
    """Writes per day with the week-over-week trend and the headroom under
    the volume gate's cap (filing v2, task 4) — the alarm that replaces the
    pile the retired staging directory used to be."""
    if vault is None or not (Path(vault) / "memory").is_dir():
        return Reading.unavailable("writes per day", "no memory/ under the vault",
                                   source="memory/<class>/ walk by captured date")
    import volume_gate  # same skill dir
    t = volume_gate.trend(vault, today=today)
    return Reading.measured("writes per day", t["today"],
                            source="memory/<class>/ walk by captured date",
                            note=volume_gate.describe(t))


def _write_meter_reading(vault, *, now: "datetime | None" = None) -> Reading:
    """What the vault wrote in the last 24 hours, from its git history: new
    cards by class against the contract's `daily_card_budget`, the vault's net
    notes, derived pages rewritten with only dates or order moved, and
    enrichment in project docs (task 190, the write-quality audit). The value
    is new cards, self-probes aside."""
    source = "git log of the vault, the last 24 hours"
    if vault is None:
        return Reading.unavailable("writes, the last 24 hours", "no memory root", source=source)
    import write_meter  # same skill dir
    try:
        m = write_meter.measure(Path(vault), until=now.timestamp() if now else None)
    except RuntimeError as exc:
        return Reading.unavailable("writes, the last 24 hours", str(exc), source=source)
    return Reading.measured("writes, the last 24 hours", m["new_cards"], source=source,
                            note=write_meter.describe(m))


def _lifecycle_reading(vault, *, today=None) -> Reading:
    """The lifecycle axis, counted (filing v2 part 6): how many memories sit
    in each state, and what the automatic lane and the confirm surface moved
    this week — what quietly sank, in one line."""
    if vault is None or not (Path(vault) / "memory").is_dir():
        return Reading.unavailable("lifecycle", "no memory/ under the vault",
                                   source="memory/<class>/ walk + lifecycle journal")
    import lifecycle_transitions  # same skill dir
    summary = lifecycle_transitions.summarize(vault, now=today)
    return Reading.measured("lifecycle", summary["populations"].get("dormant", 0),
                            source="memory/<class>/ walk + lifecycle journal",
                            note=lifecycle_transitions.describe(summary))


def residue_counts(vault: Path) -> "dict | None":
    """The residue shapes, counted per shape, or None when the vault has no memory/.

    Residue is what the retired miner and the retired ingest left behind: a tool
    tally, a `User stated:` or `Fix observed:` cut from mid-sentence, a one-line
    repo blurb, an opinion supplement stranded at `proposed`, a `~dup` twin. 627
    were purged as the six ruled manifests (agentm-vault, landing group 02); 292
    of those had survived an earlier purge by being enriched into confident
    prose, which is why this is a standing line rather than a migration report.

    The shapes come from `residue_shapes`, the same module the purge lane selects
    on, so the line cannot drift from the thing it measures. It is not `purge`:
    the purge lane is operator-only and nothing that runs nightly may import it.
    """
    import residue_shapes  # same skill dir
    return residue_shapes.counts(vault)


def _residue_reading(vault) -> Reading:
    """The line the purge is measured against. It reads zero, and a number
    that climbs off zero names a writer that started producing residue again —
    which is what the tally gate at the write door exists to stop."""
    counts = residue_counts(vault) if vault is not None else None
    if counts is None:
        return Reading.unavailable("residue", "no memory/ under the vault",
                                   source="memory/<class>/ walk")
    total = sum(counts.values())
    present = [f"{name} {n}" for name, n in counts.items() if n]
    return Reading.measured("residue", total, source="memory/<class>/ walk",
                            note=(" · ".join(present) if present
                                  else "no tally, fragment, blurb, supplement, `proposed`, "
                                       "`deleted` or `~dup` in the classes"))


def section_corpus(vault: "Path | None" = None, *, today=None, now=None) -> Section:
    """How much memory there is, and how much of it is waiting."""
    s = Section("The corpus", blurb=(
        "How much there is, and how much of it is still waiting to be filed."))
    s.readings.append(_class_reading(vault))
    s.readings.append(_residue_reading(vault))
    s.readings.append(_needs_review_reading(vault))
    s.readings.append(_writes_reading(vault, today=today))
    s.readings.append(_write_meter_reading(vault, now=now))
    s.readings.append(_lifecycle_reading(vault, today=today))
    try:
        status = _agentmd(["status"])
    except DaemonUnavailable as exc:
        s.readings.append(Reading.unavailable("documents", str(exc)))
        return s

    index = (status or {}).get("index_detail") or {}
    health = (status or {}).get("health") or {}
    queue = health.get("queue") or {}

    if "documents" in index:
        s.readings.append(Reading.measured(
            "documents indexed", index["documents"], source="agentmd status"))
    else:
        s.readings.append(Reading.unavailable(
            "documents indexed", "the index reported no document count"))

    if "unfiled" in queue:
        s.readings.append(Reading.measured(
            "unfiled and waiting", queue["unfiled"], source="agentmd status",
            note="`agentmd status` — filing has not run over these"))
        # The corpus that predates the current capture path is reported apart
        # from what has accumulated since. One is a backlog somebody inherited
        # and one is a queue that is not draining, and a single total hides
        # which of the two a number describes.
        if queue.get("inherited"):
            s.readings.append(Reading.measured(
                "of which inherited", queue["inherited"], source="agentmd status",
                note=f"captured before the baseline; oldest "
                     f"{queue.get('inherited_oldest_age', 'unknown')}"))
        if queue.get("since"):
            s.readings.append(Reading.measured(
                "since the baseline", queue["since"], source="agentmd status",
                note=f"written since {(queue.get('baseline') or '')[:10]}"))
    else:
        s.readings.append(Reading.unavailable(
            "unfiled and waiting", "the queue reported no count"))

    if queue.get("oldest_age"):
        s.readings.append(Reading.measured(
            "oldest unfiled item", queue["oldest_age"], source="agentmd status"))
    return s


def _graded_on(data: dict, path: Path, tz=None) -> date:
    """The day a grading run was made: the one it wrote, or, for a result from
    before it wrote one, the day the file was last changed."""
    try:
        return date.fromisoformat(str(data.get("graded") or "")[:10])
    except ValueError:
        return datetime.fromtimestamp(path.stat().st_mtime, tz).date()


def section_completeness(out_dir: Path = None, *, today: date = None, tz=None) -> Section:
    """Whether distillation kept what mattered.

    Read from the grading pass's last result rather than graded here. The number
    costs one model call per sampled note, and a scorecard that spends money
    every time somebody renders it is a scorecard nobody renders.
    """
    s = Section("Completeness", blurb=(
        "Whether enrichment kept what the source actually said, graded against "
        "the source claim by claim."))
    path = completeness_result_path(out_dir)
    if path is None or not path.exists():
        s.readings.append(Reading.unavailable(
            "claim-level coverage",
            "no grading run yet — `completeness_grade.py` writes one"))
        return s
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        s.readings.append(Reading.unavailable("claim-level coverage", str(exc)))
        return s

    graded = _graded_on(data, path, tz)
    age = ((today or date.today()) - graded).days
    if age > COMPLETENESS_MAX_DAYS:
        s.readings.append(Reading.unavailable(
            "claim-level coverage",
            f"last graded {graded.isoformat()}, {age} days ago, and a grade is shown "
            f"for {COMPLETENESS_MAX_DAYS} — `completeness_grade.py` writes a new one"))
        return s

    summary = data.get("summary") or {}
    if summary.get("coverage") is None:
        s.readings.append(Reading.unavailable(
            "claim-level coverage",
            f"the last run graded none of its {summary.get('notes', 0)} note(s)"))
        return s

    scored, notes = summary.get("scored", 0), summary.get("notes", 0)
    s.readings.append(Reading.measured(
        "claim-level coverage", summary["coverage"], source=path.name,
        note=f"{scored} of {notes} sampled note(s), "
             f"{summary.get('replicates', 1)} replicate(s) each · "
             f"graded {graded.isoformat()}"))
    if summary.get("ungraded"):
        # Said out loud rather than folded into the average, because a run the
        # judge could not answer is a different fact from a corpus that lost
        # its content.
        s.readings.append(Reading.measured(
            "notes the judge could not grade", summary["ungraded"],
            source=path.name, note="excluded from the average, not scored zero"))
    s.readings.append(Reading.measured(
        "widest spread across replicates", summary.get("max_spread", 0.0),
        source=path.name,
        note="0 means every replicate of every note agreed"))

    for cls, row in sorted((summary.get("by_class") or {}).items()):
        s.readings.append(Reading.measured(
            f"coverage · {cls}", row["coverage"], source=path.name,
            note=f"n={row['n']}"))
    return s


def completeness_result_path(out_dir: Path = None) -> Path:
    """Where the grading pass leaves its last result.

    Taken from the directory `build` already resolved, not rebuilt from a root.
    The first version of this joined `desk/diagnostics` onto the vault path and
    looked under `/…/Vault/desk/` while the file sat in `/…/Vault/agent/desk/` —
    the same vault-root-versus-memory-root confusion `diagnostics_dir` was
    written to stop, arrived at by a different door.
    """
    if out_dir is None:
        return None
    return Path(out_dir) / COMPLETENESS_RESULT_NAME


def section_meters() -> Section:
    """Whether the corpus is starting to sound like itself."""
    s = Section("Diversity", blurb=(
        "A corpus written by a model drifts toward itself, and no single note "
        "looks wrong while it happens. These four move when it does."))
    try:
        m = _agentmd(["meters"])
    except DaemonUnavailable as exc:
        for label in ("trigram concentration", "lexical diversity",
                      "pairwise similarity", "nearest-neighbour dispersion"):
            s.readings.append(Reading.unavailable(label, str(exc)))
        return s

    m = m or {}
    window = ""
    if m.get("from"):
        window = f"{m['from'][:10]} to {m['to'][:10]}"
    s.readings.append(Reading.measured(
        "notes measured", m.get("sample", 0), source="agentmd meters",
        note=f"`agentmd meters` — window {window}" if window else "`agentmd meters`"))

    s.readings.append(Reading.measured(
        "trigram concentration", m.get("trigram_concentration"),
        source="agentmd meters", note="rising means house phrasing"))
    s.readings.append(Reading.measured(
        "lexical diversity", m.get("lexical_diversity"),
        source="agentmd meters", note="falling means a narrowing vocabulary"))

    # The dense pair is absent rather than zero when the arm is not there, and
    # the daemon already says why — relayed verbatim rather than re-worded, so
    # the reason a reader sees is the reason the daemon gave.
    unavailable = {u.split(":", 1)[0].strip(): u for u in (m.get("unavailable") or [])}
    if m.get("pairwise_similarity"):
        s.readings.append(Reading.measured(
            "pairwise similarity", m["pairwise_similarity"]["median"],
            source="agentmd meters", note="median; rising means converging"))
    else:
        s.readings.append(Reading.unavailable(
            "pairwise similarity",
            unavailable.get("pairwise similarity", "no vectors to measure")))
    if m.get("dispersion"):
        s.readings.append(Reading.measured(
            "nearest-neighbour dispersion", m["dispersion"]["median"],
            source="agentmd meters", note="median distance; falling means converging"))
    else:
        s.readings.append(Reading.unavailable(
            "nearest-neighbour dispersion",
            unavailable.get("dispersion", "no vectors to measure")))
    return s


class EvalUnavailable(RuntimeError):
    """The live retrieval run produced no measurement.

    Raised for the same reason as DaemonUnavailable, with one temptation more:
    the pinned baseline sits right there, and printing it in the run's place
    would look exactly like a measurement.
    """


def live_retrieval(repo: Path) -> dict:
    """One run of the shipped harness on the live index, as its result.

    Run rather than reimplemented, so the page and the gate read one harness.
    `--baseline` is only how the harness writes its result: the path here is a
    scratch file, and the pinned fixture is not touched. Every search it issues
    carries `-surface measure`, so a run bumps no note's clock. Its own interpreter
    runs it, because the runner's python3 and a session's are different Pythons.
    """
    script = repo / EVAL_SCRIPT
    if not script.exists():
        raise EvalUnavailable(f"no eval at {EVAL_SCRIPT}")
    with tempfile.TemporaryDirectory(prefix="corpus-scorecard-") as scratch:
        out = Path(scratch) / "live-retrieval.json"
        try:
            proc = subprocess.run(
                [sys.executable, str(script), "--baseline", str(out)],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=_TIMEOUT_SECONDS)
        except OSError as exc:
            raise EvalUnavailable(f"the eval could not start: {exc}") from exc
        except subprocess.TimeoutExpired as exc:
            raise EvalUnavailable(
                f"the eval did not finish within {_TIMEOUT_SECONDS}s") from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            raise EvalUnavailable(
                detail[-1][:200] if detail
                else f"the eval exited {proc.returncode} with no reason")
        try:
            return json.loads(out.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise EvalUnavailable(f"the eval wrote no result: {exc}") from exc


def _pinned_baseline(repo: Path) -> dict:
    """The baseline the guard compares against, or {"unread": why}."""
    pinned = repo / PINNED_BASELINE
    if not pinned.exists():
        return {"unread": f"no pinned baseline at {pinned.name}"}
    try:
        return json.loads(pinned.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"unread": f"pinned baseline unreadable: {exc}"}


def _with_pinned_history(pin: dict, run: dict) -> dict:
    """The pin, with tonight's history group scored on its per-question hits.

    The pin predates the label, so the group is read from the rows it kept. Only
    questions it scored count, so its figure is never a fraction of a group it
    did not see.
    """
    rows = pin.get("per_question") or {}
    seen = [rows[q] for q in run.get("history_ids") or []
            if q in rows and rows[q].get("hit") is not None]
    if not seen:
        return pin
    hits = sum(1 for row in seen if row["hit"])
    return {**pin, "history_hits": hits, "history_scored": len(seen),
            "r_at_k_history": round(hits / len(seen), 4)}


def _shown(value) -> str:
    return f"{value:.4f}" if isinstance(value, float) else str(value)


def _beside(pin: dict, key: str, figure) -> str:
    """The pinned figure and its date, for the note beside a number or a dash."""
    if pin.get("unread"):
        return pin["unread"]
    if pin.get(key) is None:
        return "the pin carries no such figure"
    when = (pin.get("corpus") or {}).get("pinned") or "an unrecorded date"
    return f"pinned {figure(pin)} on {when}"


def section_retrieval(repo: Path) -> Section:
    """Whether the memory can still be found, on the index as it is tonight.

    Each row is a live run of the harness `check-retrieval-regression` uses,
    with the pinned baseline beside it. The rows once reprinted that baseline,
    so a 2,883-document measurement read as tonight's for six weeks while the
    index grew past 5,000. The live number and the pin never share a cell: with
    no run, the number is a dash and the pin stays in the note.
    """
    s = Section("Retrieval", blurb=(
        "Measured on the live index tonight, against the frozen gold set. The "
        "pinned baseline beside each number is what "
        "`check-retrieval-regression` guards on every commit."))
    pin = _pinned_baseline(repo)
    try:
        run, why = live_retrieval(repo), ""
    except EvalUnavailable as exc:
        run, why = {}, str(exc)
    pin = _with_pinned_history(pin, run)

    k = run.get("k") or pin.get("k") or 5
    when = (run.get("corpus") or {}).get("pinned")
    documents = (run.get("corpus") or {}).get("documents")
    rows = (
        (f"gold-set R@{k}", "r_at_k",
         lambda d: f"{_shown(d.get('r_at_k'))} ({d.get('hits')} of {d.get('scored')})",
         f"{run.get('hits')} of {run.get('scored')} scored questions"),
        (f"gold-set gate R@{k}", "r_at_k_gate",
         lambda d: f"{_shown(d.get('r_at_k_gate'))} ({d.get('gate_hits')} of {d.get('gate_scored')})",
         f"{run.get('gate_hits')} of {run.get('gate_scored')} gate questions"),
        ("gold-set R@1", "r_at_1",
         lambda d: f"{_shown(d.get('r_at_1'))} ({d.get('hits_at_1')} first-slot hits)",
         f"{run.get('hits_at_1')} first-slot hits — informational; the "
         "ordering headroom lives here"),
        ("average rank of the first hit", "avg_rank_to_first_hit",
         lambda d: _shown(d.get("avg_rank_to_first_hit")), ""),
        ("near-miss false positives", "false_positives_hard",
         lambda d: f"{d.get('false_positives_hard')} of {d.get('negatives_hard')}",
         f"{run.get('false_positives_hard')} of {run.get('negatives_hard')} "
         f"near-miss questions had their banned note in the top {k}"),
        (f"history questions R@{k}", "r_at_k_history",
         lambda d: (f"{_shown(d.get('r_at_k_history'))} "
                    f"({d.get('history_hits')} of {d.get('history_scored')})"),
         f"{run.get('history_hits')} of {run.get('history_scored')} questions "
         "that ask what happened, when or why"),
    )
    for label, key, figure, detail in rows:
        beside = _beside(pin, key, figure)
        if run.get(key) is None:
            s.readings.append(Reading.unavailable(
                label, f"{why or 'the run reported no such figure'}; {beside}"))
            continue
        measured = f"measured {when} on {documents} documents; {beside}"
        s.readings.append(Reading.measured(
            label, run[key], source=EVAL_SCRIPT,
            note=f"{detail}; {measured}" if detail else measured))
    return s


GATE_ARTIFACT_NAME = "latest_retrieval_gate.json"
GATE_STALE_HOURS = 48


def gate_reading(out_dir) -> "Reading":
    """The regression gate's last verdict, with its age.

    Read from the artifact `retrieval_gate_job.py` writes, so a gate that
    stops running surfaces as staleness rather than silence — the exact
    failure the CI SKIP had: a tripwire nobody could tell was dead.
    """
    import datetime as _dt
    path = Path(out_dir) / GATE_ARTIFACT_NAME
    if not path.exists():
        return Reading.unavailable(
            "regression gate, last run",
            "no artifact yet — copy templates/jobs/retrieval-gate-nightly.yaml "
            "into .harness/jobs/ so the runner writes one nightly")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        at = _dt.datetime.strptime(data["at"], "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=_dt.timezone.utc)
    except (OSError, json.JSONDecodeError, KeyError, ValueError) as exc:
        return Reading.unavailable("regression gate, last run", str(exc))
    age_h = (_dt.datetime.now(_dt.timezone.utc) - at).total_seconds() / 3600
    verdict = data.get("verdict", "?")
    note = f"{age_h:.0f}h ago"
    if verdict == "FAIL":
        note += " — REGRESSION: the ranker got worse against the pinned baseline"
    if verdict == "SKIP":
        note += (" — MEASURED NOTHING: the gate ran and could not score. A skip "
                 "is not a clean bar; nothing may be flipped behind it")
    if age_h > GATE_STALE_HOURS:
        note += (f" — STALE (>{GATE_STALE_HOURS}h): the nightly job has stopped "
                 "running, which is its own finding")
    return Reading.measured("regression gate, last run", verdict,
                            source=GATE_ARTIFACT_NAME, note=note)


def trend_reading(section: Section, out_dir, day: str) -> Reading:
    """Whether the weekly hit rate is sliding (task 205): the earlier nights
    from the history beside the page, tonight's from the row just measured.
    Prefers the 31-question gate-only row once present so expected-low report
    questions do not trigger a false slide; falls back to the combined row
    when no gate-only reading exists.
    Advisory, beside the gate rather than instead of it: the gate's verdict,
    the pinned baseline and the registered test are not touched."""
    label = "hit rate, week by week"
    source = "retrieval_trend.py"
    texts = [(d, t) for d, t, _name in scorecard_texts(out_dir)]
    texts.append((day, "\n".join(r.render() for r in section.readings)))
    gate_nights = retrieval_trend.gate_nights_from(texts)
    if gate_nights:
        result = retrieval_trend.trend(
            gate_nights, drop_points=retrieval_trend.GATE_SLIDE_DROP_POINTS)
        if len(result.weeks) < 2:
            return Reading.unavailable(
                label, f"{len(result.weeks)} week(s) of live gate readings; the trend needs two", source=source)
    else:
        result = retrieval_trend.trend(retrieval_trend.nights_from(texts))
        if len(result.weeks) < 2:
            return Reading.unavailable(
                label, f"{len(result.weeks)} week(s) of live readings; the trend needs two", source=source)
    shown = " · ".join(f"{w.key[5:]} {w.rate * 100:.1f}%" for w in result.weeks)
    newest = result.weeks[-1]
    if result.sliding:
        note = (f"SLIDING: {'; '.join(result.reasons)}. No single night is significant, so the gate "
                f"passes; the weeks together are the finding. {shown}")
    else:
        note = f"steady: {shown}"
    return Reading.measured(label, f"{newest.rate * 100:.1f}%", unit=f"({newest.key})",
                            source=source, note=note)


def _with_trend(section: Section, out_dir, day: str) -> Section:
    section.readings.append(trend_reading(section, out_dir, day))
    return section


RECALL_SURFACE_WINDOW_DAYS = 7


def section_surfaces(window_days: int = RECALL_SURFACE_WINDOW_DAYS) -> Section:
    """How the memory is actually being reached, by surface.

    Every row in the recall ledger used to come from the prompt-submit hook, so
    the file answered "how often does that hook fire" while being read as "how
    often is this memory used". Since the daemon writes rows of its own, the
    `surface:` field is the only thing that tells them apart — and it is what
    makes the design's own re-audit answerable: a memory reached only from
    claude.ai leaves no row here at all, and that absence is the point.

    Rows written before the field existed are counted as `(unlabelled)` rather
    than folded into `prompt-submit`. Thirteen thousand of them are, and they
    almost certainly were that hook, but "almost certainly" is not a
    measurement and this page is read as one.
    """
    import collections
    import datetime as _dt

    s = Section("Surfaces", blurb=(
        f"Which surface served each recall, over the last {window_days} days. "
        "A surface that cannot write the clock — claude.ai through Drive — "
        "leaves no row here, which is the design's named consequence rather "
        "than a gap."))
    try:
        import recall_counter
        path = recall_counter.default_history_path()
    except Exception as exc:  # noqa: BLE001 — a scorecard never raises
        s.readings.append(Reading.unavailable("recalls by surface", str(exc)))
        return s
    if not path.exists():
        s.readings.append(Reading.unavailable(
            "recalls by surface", f"no ledger at {path} yet"))
        return s

    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=window_days)
    counts: "collections.Counter" = collections.Counter()
    try:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                    ts = _dt.datetime.fromisoformat(str(row.get("ts", "")).replace("Z", "+00:00"))
                except (ValueError, TypeError):
                    continue
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=_dt.timezone.utc)
                if ts < cutoff:
                    continue
                counts[str(row.get("surface") or "(unlabelled)")] += 1
    except OSError as exc:
        s.readings.append(Reading.unavailable("recalls by surface", str(exc)))
        return s

    if not counts:
        s.readings.append(Reading.measured(
            "recalls by surface", 0, source=path.name,
            note=f"no recall in {window_days} days"))
        return s
    for surface, n in counts.most_common():
        s.readings.append(Reading.measured(
            f"recalls · {surface}", n, source=path.name,
            note=f"last {window_days} days"))
    return s


def section_coverage() -> Section:
    """How much of the corpus each stage has actually processed."""
    s = Section("Coverage", blurb=(
        "What the stages have done, from the coverage ledger."))
    try:
        rep = _agentmd(["ledger", "--pending", "--limit", "0"])
    except DaemonUnavailable as exc:
        s.readings.append(Reading.unavailable("enrichment coverage", str(exc)))
        return s
    rep = rep or {}
    eligible = rep.get("eligible", 0)
    current = rep.get("current", 0)
    if eligible:
        s.readings.append(Reading.measured(
            "enrichment coverage", f"{current} / {eligible}",
            source="agentmd ledger --pending",
            note=f"under contract `{(rep.get('rules_hash') or '')[:12]}`"))
    else:
        s.readings.append(Reading.unavailable(
            "enrichment coverage",
            "no eligible population — nothing is waiting for enrichment"))
    return s


# The picture is over a megabyte and the vault keeps every version of it, so it
# is replaced once a week. The counts beside it are read every night.
GRAPH_DAYS = 7


def section_graph(vault: Path, out_dir: Path, *, now: Optional[float] = None) -> Section:
    """The shape of what links to what."""
    s = Section("The memory graph", blurb=(
        "Every resolved link in the corpus, laid out by force. Colour is class; "
        "size is how much points at it. The picture is redrawn once a week; the "
        "counts are last night's."))
    svg = out_dir / "memory-graph.svg"
    now = time.time() if now is None else now
    # Half a day of slack, so a night that starts a little early still counts.
    due = not svg.is_file() or now - svg.stat().st_mtime >= (GRAPH_DAYS - 0.5) * 86400
    with tempfile.TemporaryDirectory() as scratch:
        try:
            rep = _agentmd(["graph", "--render", str(svg if due else Path(scratch) / svg.name)])
        except DaemonUnavailable as exc:
            s.readings.append(Reading.unavailable("linked notes", str(exc)))
            return s
    rep = rep or {}
    s.readings.append(Reading.measured(
        "linked notes", rep.get("nodes", 0), source="agentmd graph --render"))
    s.readings.append(Reading.measured(
        "links between them", rep.get("edges", 0), source="agentmd graph --render"))
    if rep.get("dropped"):
        s.readings.append(Reading.measured(
            "not drawn", rep["dropped"], source="agentmd graph --render",
            note=f"below the {rep.get('cap')}-node cap"))
    return s


# How many stale front pages get a row of their own; the rest are counted.
FRONT_PAGE_ROWS = 12


def vault_root_of(vault: Path) -> Path:
    """The vault root a memory root sits in: its parent when that is where
    Obsidian's folder is, itself in a flat layout."""
    vault = Path(vault)
    if (vault.parent / ".obsidian").is_dir() and not (vault / ".obsidian").is_dir():
        return vault.parent
    return vault


def section_front_pages(vault: Path, *, today=None) -> Section:
    """Whether the pages a person opens first have kept up with the work
    under them (task 205): each project's charter and tracker, each system's
    overview, against the newest record beneath it."""
    grace = front_pages.GRACE_DAYS
    s = Section("Front pages", blurb=(
        "A project's `charter.md` and `tracker.md` and a system's `system.md`, each "
        f"against the newest record beneath it. A page more than {grace} days behind "
        "is listed, and so is a system's only page once it is "
        f"{front_pages.ALONE_DAYS} days old. A project's blueprint and `docs/` pages are "
        f"listed once they are more than {front_pages.DETAIL_GRACE_DAYS} days behind its newest "
        f"finished task, and a system's other pages once they are {front_pages.DETAIL_AGE_DAYS} "
        "days old. The fix is to read it and bring it up to "
        "date, or to confirm it still holds and set its `updated`."))
    source = "front_pages.py"
    try:
        stale, checked = front_pages.stale_front_pages(vault_root_of(vault), today=today)
        detail, detail_checked = front_pages.stale_detail_pages(vault_root_of(vault), today=today)
    except OSError as exc:
        s.readings.append(Reading.unavailable("front pages checked", str(exc), source=source))
        return s
    if not checked:
        s.readings.append(Reading.unavailable(
            "front pages checked", "no project or system front page carries a date",
            source=source))
    else:
        _front_page_rows(s, stale, checked, grace, source)
    if detail_checked:
        _detail_page_rows(s, detail, detail_checked, source)
    return s


def _detail_page_rows(s: Section, stale: list, checked: int, source: str) -> None:
    s.readings.append(Reading.measured(
        "blueprints, project docs and system pages checked", checked, source=source))
    s.readings.append(Reading.measured(
        "of those, due a read", len(stale), source=source,
        note="STALE: listed below, most behind first" if stale else "none is past its line"))
    for row in stale[:FRONT_PAGE_ROWS]:
        if row.newest:
            s.readings.append(Reading.measured(
                f"`{row.page}`", f"{row.days_behind} days behind", source=source,
                note=(f"last updated {row.page_date}; {row.newer} task(s) finished since, "
                      f"the newest {row.newest_date}: `{row.newest}`")))
        else:
            s.readings.append(Reading.measured(
                f"`{row.page}`", f"{row.days_behind} days old", source=source,
                note=f"last updated {row.page_date}"))
    if len(stale) > FRONT_PAGE_ROWS:
        s.readings.append(Reading.measured(
            "and more of them", len(stale) - FRONT_PAGE_ROWS, source=source,
            note="not listed above; run `front_pages.stale_detail_pages` for all"))


def _front_page_rows(s: Section, stale: list, checked: int, grace: int, source: str) -> None:
    s.readings.append(Reading.measured("front pages checked", checked, source=source))
    s.readings.append(Reading.measured(
        f"more than {grace} days behind", len(stale), source=source,
        note=("STALE: listed below, most behind first" if stale
              else "every front page is within a week of the work under it")))
    for row in stale[:FRONT_PAGE_ROWS]:
        if not row.newest:
            s.readings.append(Reading.measured(
                f"`{row.page}`", f"{row.days_behind} days old", source=source,
                note=f"last updated {row.page_date}; the system's only page, so nothing beneath it shows a change"))
            continue
        s.readings.append(Reading.measured(
            f"`{row.page}`", f"{row.days_behind} days behind", source=source,
            note=(f"last updated {row.page_date}; {row.newer} record(s) beneath it are newer, "
                  f"the newest {row.newest_date}: `{row.newest}`")))
    if len(stale) > FRONT_PAGE_ROWS:
        s.readings.append(Reading.measured(
            "and more", len(stale) - FRONT_PAGE_ROWS, source=source,
            note="stale front pages not listed above; run `front_pages.stale_front_pages` for all"))


# ── the report ──────────────────────────────────────────────────────────────

def _with_gate(section: Section, out_dir) -> Section:
    section.readings.append(gate_reading(out_dir))
    return section


def render(sections: list, *, now: datetime, vault: Path, tz=None) -> str:
    stamp = now.astimezone(tz).strftime("%Y-%m-%d")
    out = [
        "---",
        "title: Corpus health scorecard",
        "kind: report",
        f"date: {stamp}",
        "---",
        "",
        f"# Corpus health — {stamp}",
        "",
        "What the memory *is*. What last night's run *did* is in the morning "
        "note: [[latest_morning_note]].",
        "",
        "Every row is either a number with the command that produced it, or a "
        "dash with the reason there is no number. Nothing here is defaulted.",
        "",
    ]
    for s in sections:
        out.append(s.render())
    out += [
        "![memory graph](memory-graph.svg)",
        "",
        "---",
        "",
        f"Written {now.strftime('%Y-%m-%d %H:%M')}Z from `{vault}`.",
        "",
    ]
    return "\n".join(out)


def build(vault: Path, repo: Path, *, now: datetime, rel: Path = None,
          tz=None) -> tuple:
    """Assemble the scorecard, write its page and the night's history row.
    Returns (page, history).

    `tz` is whose day the history row is dated for; None means the machine's own.
    An argument rather than ambient process state, because a test that has to
    mutate the environment to ask this question cannot run on Windows — where
    `time.tzset()` does not exist — and because a decision about whose day it is
    belongs in the signature rather than in the environment.
    """
    out_dir = vault / (rel if rel is not None else DIAGNOSTICS_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)

    sections = [
        section_corpus(vault, today=now.date(), now=now),
        section_front_pages(vault, today=now.astimezone(tz).date()),
        section_completeness(out_dir, today=now.astimezone(tz).date(), tz=tz),
        section_meters(),
        _with_trend(_with_gate(section_retrieval(repo), out_dir), out_dir,
                    now.astimezone(tz).strftime("%Y-%m-%d")),
        section_surfaces(),
        section_coverage(),
        section_graph(vault, out_dir),
    ]
    body = render(sections, now=now, vault=vault, tz=tz)

    # One page, and the night's row in the history beside it. The local date
    # keys the row: a nightly run late in the evening is stamped tomorrow in
    # UTC, and "last night's scorecard" should not be the row dated the day
    # after last night.
    stable = out_dir / STABLE_NAME
    stable.write_text(body, encoding="utf-8")
    report_history.record(
        out_dir, HISTORY_REPORT, now.astimezone(tz).strftime("%Y-%m-%d"),
        {"sections": [_section_row(s) for s in sections], "body": body}, now=now)
    return stable, report_history.history_path(out_dir)


def _plain(value):
    """A reading's value as JSON can hold it."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def _section_row(section: Section) -> dict:
    """One section as the history keeps it: every reading, measured or not."""
    return {"title": section.title, "readings": [
        {k: v for k, v in (("label", r.label), ("value", _plain(r.value)),
                           ("unit", r.unit), ("note", r.note),
                           ("missing", r.missing), ("source", r.source))
         if v not in ("", None)}
        for r in section.readings]}


_WRITTEN_RE = re.compile(r"^Written (\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})Z", re.M)


def backfill_history(out_dir: Path) -> tuple:
    """Copy the dated scorecards on disk into the history. Returns
    (rows added, notes read).

    The dated notes are read and never changed. A day the history already has
    is left as a real run recorded it, so this can be run twice. Once a note's
    text is in the history the note itself holds nothing the history lacks.
    """
    out_dir = Path(out_dir)
    have = {r["date"] for r in report_history.read_rows(out_dir, HISTORY_REPORT)}
    added = read = 0
    for note in sorted(out_dir.glob(DATED_GLOB)):
        try:
            body = note.read_text(encoding="utf-8")
        except OSError:
            continue
        read += 1
        day = note.name[:10]
        if day in have:
            continue
        m = _WRITTEN_RE.search(body)
        at = f"{m.group(1)}T{m.group(2)}:00Z" if m else f"{day}T00:00:00Z"
        report_history.record(out_dir, HISTORY_REPORT, day,
                              {"body": body, "at": at, "backfilled_from": note.name},
                              keep_existing=True)
        added += 1
    return added, read


def scorecard_texts(out_dir: Path) -> list:
    """Every night's scorecard text the folder still holds, oldest first, as
    (day, text, file name) triples.

    The history first; a dated note on disk fills a day the history lacks, so
    a reader works before the backfill, after it, and after the dated notes
    are gone. The name is what a link should point at: the page for a row
    from the history, the note itself for a note.
    """
    out_dir = Path(out_dir)
    by_day = {}
    for note in sorted(out_dir.glob(DATED_GLOB)):
        try:
            by_day[note.name[:10]] = (note.read_text(encoding="utf-8"), note.name)
        except OSError:
            continue
    for row in report_history.read_rows(out_dir, HISTORY_REPORT):
        if row.get("body"):
            by_day[str(row["date"])] = (row["body"], STABLE_NAME)
    return [(day, text, name) for day, (text, name) in sorted(by_day.items())]


def diagnostics_dir() -> Path:
    """Where the scorecard goes, vault-relative.

    Derived from the configured `projects` space, whose parent is the desk the
    design puts these beside: `agent/desk/projects` gives `agent/desk`, so the
    reports land at `agent/desk/diagnostics`.

    Asked of the daemon rather than reassembled from a root, and never cached.
    The first version of this joined `desk/diagnostics` straight onto the vault
    path and wrote a brand-new top-level directory beside `agent/` — the vault
    root and the memory root are different directories, and every vault-relative
    path built from the wrong one lands somewhere plausible that nothing reads.
    """
    try:
        spaces = (_agentmd(["status"]) or {}).get("spaces") or {}
    except DaemonUnavailable:
        spaces = {}
    configured = str(spaces.get("diagnostics") or "").strip("/")
    if configured:
        return Path(configured) / "health"
    # No configured diagnostics space: the shipped default layout.
    return DIAGNOSTICS_DIR


def memory_root_from_daemon() -> str:
    """Where the daemon says the memory root is: its vault plus the parent of
    its `memory` space (`agent/memory` → `<vault>/agent`). The vault root and
    the memory root are different directories, and `class_populations` and
    everything beside it read `<memory-root>/memory/`; handing them the vault
    root lands every walk somewhere plausible that holds nothing."""
    try:
        status = _agentmd(["status"]) or {}
    except DaemonUnavailable:
        return ""
    vault = str(status.get("vault") or "")
    space = str((status.get("spaces") or {}).get("memory") or "").strip("/")
    if not vault:
        return ""
    if not space:
        return vault
    parent = Path(space).parent
    return str(Path(vault) / parent) if str(parent) != "." else vault


# `vault_from_daemon()` used to sit here, returning the vault root. Nothing
# reads a diagnostics path from the vault root — `diagnostics_dir()` is relative
# to the memory root — and both of its callers were wrong about which root they
# wanted, writing a second `diagnostics/` tree beside the memory space. Both are
# repointed at `memory_root_from_daemon()` above, which left this with no callers
# at all. Removed rather than kept: a helper whose name reads like the obvious
# choice, sitting next to the one that is actually correct, is how a third caller
# gets it wrong. The daemon is still the component asked — `memory_root_from_
# daemon()` reads the same `status` for both halves of the answer.


def main(argv: list = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    repo = Path(__file__).resolve().parents[4]

    vault = (os.environ.get("MEMORY_ROOT") or os.environ.get("MEMORY_VAULT_PATH")) or memory_root_from_daemon()
    if not vault:
        print("corpus-scorecard: no vault. Set $MEMORY_ROOT, or start the "
              "daemon so it can say which vault it is serving.", file=sys.stderr)
        return 2

    stable, history = build(Path(vault), repo, now=datetime.now(timezone.utc),
                            rel=diagnostics_dir())
    print(f"corpus-scorecard: wrote {stable}")
    print(f"corpus-scorecard: and the night's row in {history}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
