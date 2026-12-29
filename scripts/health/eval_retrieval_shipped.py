#!/usr/bin/env python3
"""Retrieval eval against the ranker that actually ships.

`eval_v6_retrieval.py` is the eval this arc inherited, and auditing it before
relying on it found three reasons it cannot carry a promotion decision. All three
were verified on this machine rather than read off its docstring:

  1. **It measures the wrong ranker.** It calls Python `recall.query`. Search
     ships from the Go daemon, and whatever the Python path scores is not
     evidence about what a question actually hits.
  2. **Its dense arm is off.** `sqlite3.Connection.enable_load_extension` does
     not exist on the Python this repo runs, so `sqlite-vec` cannot load and the
     comparison is lexical-only — while the daemon's embedder is warm. It is
     blind to precisely the arm that ranks differently.
  3. **It runs a 22-question v0 set**, not the frozen 84-entry gold set.

This harness is the replacement, and its one job is to run the shipped
competition. It shells `agentmd search` with the same flags, the same mode and
the same term extraction the recall hook uses, because a query built differently
is a different query and scoring it answers a question nobody asked.

Determinism, not replicates. There is no model judgment in the scoring path —
fixed corpus, fixed weights, fixed query — so repeated runs are identical and
replicates would measure nothing. `--verify-determinism` runs twice and compares,
so that is checked rather than assumed. The variation that matters is across
questions, which is what the paired test reads.

Usage:
  python3 scripts/health/eval_retrieval_shipped.py --baseline out.json
  python3 scripts/health/eval_retrieval_shipped.py --compare baseline.json
  python3 scripts/health/eval_retrieval_shipped.py --verify-determinism

Exit:
  0  the run completed (and, with --compare, cleared its bar)
  1  the comparison failed its bar, or determinism did not hold
  2  setup error — no daemon, no gold set, or a cold embedder (gates SKIP)
  3  comparison refused — no provenance, moved corpus, or a different gold set
  4  instrument control fired — empty expectations, dead canary, or flat scores
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent.parent
sys.path.insert(0, str(_REPO / "harness" / "skills" / "memory" / "scripts"))

# The term extraction the hook uses, imported rather than reimplemented. A
# reimplementation would drift, and a drifted query means the eval and the
# shipped path are asking different things while reporting one number.
import recall  # noqa: E402

GOLD_SET = _HERE / "fixtures" / "week1-gold" / "gold-set-v3.json"

# The field the fixture actually uses. The output rows elsewhere in this repo
# call it `expected`, and reading the wrong one scores a silent, total null that
# reads as a finding rather than as a bug.
EXPECTED_FIELD = "expected_note_paths"

# Filing-v2 2b (2026-09-03): the project space moved from the memory root's
# desk/projects/ to the vault-root projects/ (and desk/labelling into
# projects/agentm/labelling/). The gold set is frozen evidence and keeps its
# pinned paths; the move is corrected here at score time, the same way the
# archive moves are corrected in eval_v6_retrieval. Paths on both sides are
# vault-root-relative, so this is a prefix swap.
_MERGE_REMAPS = (
    ("Agent/desk/labelling/", "Projects/agentm/labelling/"),  # root-casing: the gold set's frozen spelling on the old side
    ("Agent/desk/projects/", "Projects/"),  # root-casing: the gold set's frozen spelling on the old side
    # Filing-v2 part 3 (2026-09-03): the operator's whole-tree moves, which the
    # migration's disposition reports do not record (they were not routes).
    ("Agent/external/primos/", "Projects/primos/"),  # root-casing: the gold set's frozen spelling on the old side
    ("Agent/_vault-archive/ag-design-history/", "Projects/agentm/_harness/archive/designs/ag-design-history/"),  # root-casing: the gold set's frozen spelling on the old side · harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("Agent/memory/_inbox/20260711-digest-daily.md", "Agent/diagnostics/digests/20260711-digest-daily.md"),  # root-casing: the gold set's frozen spelling on the old side
)


def _remap_merged(path: str) -> str:
    for old, new in _MERGE_REMAPS:
        if path.startswith(old):
            return new + path[len(old):]
    return path


# Memory-root trims (agentm-vault plan 05, 2026-09-11): the voice library and
# the two settings files moved again — but by a migration the operator runs
# at deploy time, so on a vault that has not moved yet the pre-trims paths
# are still the true ones. Each remap here is taken only when the vault
# holds the destination; with no vault (CI) the eval stays pre-trims. Keyed
# on the paths as the 2b remap leaves them.
_TRIMS_REMAPS = (
    # Retired on the operator's ruling of 2026-11-02: crickets' style guide
    # carries the list now, and the file moved out of the folder the style
    # tools glob. Ahead of the folder row, because the first prefix wins.
    ("Projects/_global/wiki-style/2026-06-09-llm-tell-vocabulary.md", "standards/voice/retired/2026-06-09-llm-tell-vocabulary.md"),  # root-casing: the gold set's frozen spelling on the old side
    ("Projects/_global/wiki-style/", "standards/voice/"),  # root-casing: the gold set's frozen spelling on the old side
    ("Agent/memory/skill-discovery-sources.md", "Projects/agentm/skill-discovery-sources.md"),  # root-casing: the gold set's frozen spelling on the old side
    ("Agent/memory/trusted-sources.md", "Projects/agentm/trusted-sources.md"),  # root-casing: the gold set's frozen spelling on the old side
)
_VAULT_ROOT: "Path | None | bool" = False  # False = not resolved yet


def _vault_root() -> "Path | None":
    """The vault root the eval's paths are relative to, from the memory root
    the same way `_migration_table` resolves it (`$MEMORY_ROOT` wins). Cached
    for the process; a test isolates it by setting `_VAULT_ROOT`."""
    global _VAULT_ROOT
    if _VAULT_ROOT is False:
        import os
        env = (os.environ.get("MEMORY_ROOT") or os.environ.get("MEMORY_VAULT_PATH", "")).strip()
        root = Path(env) if env else None
        if root is None:
            try:
                sys.path.insert(0, str(_REPO / "scripts"))
                import harness_memory  # noqa: E402
                root = harness_memory.memory_root()
            except Exception:
                root = None
        if root is None or not root.is_dir():
            _VAULT_ROOT = None
        else:
            sys.path.insert(0, str(_REPO / "harness" / "skills" / "memory" / "scripts"))
            import vault_layout  # noqa: E402
            _VAULT_ROOT = vault_layout.vault_root_candidates(root)[0]
    return _VAULT_ROOT


def _remap_trims(path: str, vault_root: "Path | None | bool" = False) -> str:
    root = _vault_root() if vault_root is False else vault_root
    if root is None:
        return path
    for old, new in _TRIMS_REMAPS:
        if path.startswith(old):
            candidate = new + path[len(old):]
            # The remap's own spelling is the gold set's; the probe folds it
            # to the spelling this root lists (the root casing), so it reads
            # the file on either side of the rename and on any disk.
            try:
                import os
                spellings = {n.lower(): n for n in os.listdir(root)}
            except OSError:
                spellings = {}
            folded = _remap_casing(candidate, spellings)
            if (Path(root) / folded).exists():
                return candidate
            # A later move took the file on from where the trims left it (the
            # AgentKV convergence put the settings files in `desk/`): the trims
            # still happened, and the convergence fold finishes the path.
            converged = _remap_convergence(folded, root)
            if converged != folded:
                return candidate
            # Or a retirement took it on to `completed/` (skill discovery's
            # two source lists, 2026-12-12).
            if _remap_retired(converged, root) != converged:
                return candidate
            return path
    return path


# The projects migration (agentm-vault plan 10, 2026-09-16): the per-project
# state directory dissolves and every plan unit becomes `tasks/NNN-<verb-slug>/`.
# The gold set is frozen evidence and keeps its pinned paths; the move is
# corrected here at score time, like the two above it.
#
# The old side of each row still spells the retired directory, and must: it is
# the gold set's own text, and the row is what lets that frozen path resolve now
# the directory is gone. Deleting a row because it names the directory breaks
# the gate (agentm-vault plan 15, the operator's ruling of 2026-09-22), so each
# carries check-no-harness-paths' marker instead.
#
# Each row is a whole path, not a prefix. Eleven of them carry a task number
# that only the migration's own recorded plan knows, so the table is generated
# by `scripts/migrate/projects_layout.py --gold-remap` rather than written by
# hand — a hand-written number would be a guess that scores as a miss.
#
# Taken only when the vault holds the destination, so the gate reads true on
# both sides of the data run and on CI, where no vault resolves at all.
_PROJECTS_REMAPS = (
    ("projects/_archive/agent-m-v4/_index.md", "projects/completed/agent-m-v4/_index.md"),
    ("projects/_archive/experimental/onenote-migration-summary.md", "projects/completed/experimental/onenote-migration-summary.md"),
    ("projects/_archive/memoryvault/conversations/2026-05-10-vault-design.md", "projects/completed/memoryvault/conversations/2026-05-10-vault-design.md"),
    ("projects/agentm/_harness/archive/PLAN.archive.20260725-eval-v6-retrieval-failloud.md", "projects/agentm/tasks/116-eval-v6-retrieval-failloud/plan.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/archive/ROADMAP-AgentMemoryV4.md", "projects/agentm/completed/ROADMAP-AgentMemoryV4.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/archive/designs/consolidation-review/E0-coordinator-log.md", "projects/agentm/designs/consolidation-review/E0-coordinator-log.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/archive/friday/PLAN.archive.20260718-capture-article-ingestion.md", "projects/agentm/tasks/100-capture-article-ingestion/plan.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/archive/friday/PLAN.archive.20260718-proactive-delivery.md", "projects/agentm/tasks/103-proactive-delivery/plan.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/archive/loose-ends/PLAN.archive.20260724-loose-ends-newcomer-onboarding.md", "projects/agentm/tasks/112-loose-ends-newcomer-onboarding/plan.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/archive/loose-ends/PLAN.archive.20260724-loose-ends-os-install-matrix.md", "projects/agentm/tasks/113-loose-ends-os-install-matrix/plan.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/archive/v3/PLAN.archive.20260517-memoryvault-recall-loop.md", "projects/agentm/tasks/008-memoryvault-recall-loop/plan.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/designs/architecture-governance/PHASE-5B-wiki-transformation.md", "projects/agentm/designs/architecture-governance/PHASE-5B-wiki-transformation.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/designs/architecture-governance/abbreviated-design-template.md", "projects/agentm/designs/architecture-governance/abbreviated-design-template.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/designs/architecture-governance/hld-template.md", "projects/agentm/designs/architecture-governance/hld-template.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/designs/friday/F1-REAUDIT.md", "projects/agentm/designs/friday/F1-REAUDIT.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/designs/roadmap-finish/PROMPTS-FIN.md", "projects/agentm/designs/roadmap-finish/PROMPTS-FIN.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/designs/roadmap-finish/friday-surface-audit.md", "projects/agentm/designs/roadmap-finish/friday-surface-audit.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/designs/roadmap-research-2026-06/R06-token-efficiency.md", "projects/agentm/designs/roadmap-research-2026-06/R06-token-efficiency.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/designs/token-efficiency-46/queued-plans/model-routing-and-levers.PLAN.md", "projects/agentm/designs/token-efficiency-46/queued-plans/model-routing-and-levers.PLAN.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/designs/v5-10-coordinator-team/design-doc.md", "projects/agentm/designs/v5-10-coordinator-team/design-doc.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/designs/vault-backing/vault-drive.md", "projects/agentm/designs/vault-backing/vault-drive.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/designs/vault-backing/vault-git.md", "projects/agentm/designs/vault-backing/vault-git.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/agentm/_harness/research/SYNTHESIS-memory-ingestion.md", "projects/agentm/research/SYNTHESIS-memory-ingestion.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/blog/_harness/PLAN.md", "projects/blog/tasks/015-write-the-assistant-arc/plan.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/blog/_harness/progress.md", "projects/blog/tasks/015-write-the-assistant-arc/progress.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/crickets/_harness/archive/designs/developer-workflows-autonomy/parts/autonomy-doctrine.md", "projects/crickets/designs/developer-workflows-autonomy/parts/autonomy-doctrine.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/crickets/_harness/archive/progress-model-routing-and-levers.md", "projects/crickets/tasks/044-model-routing-and-levers/progress.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/crickets/_harness/archive/wave-c/PLAN.archive.20260706-wave-c-design-and-conventions.md", "projects/crickets/tasks/079-wave-c-design-and-conventions/plan.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/dev-setup/_harness/progress.md", "projects/dev-setup/completed/desk/progress.md"),  # harness-deprecation: the frozen gold set's spelling, remapped at score time
    ("projects/home-tech-next/_index.md", "projects/home-tech-next/charter.md"),
    ("projects/primos/_index.md", "projects/primos/charter.md"),
    ("projects/sherwood/_index.md", "projects/sherwood/charter.md"),
    ("projects/shrimpi/_index.md", "projects/shrimpi/charter.md"),
)


def _remap_projects(path: str, vault_root: "Path | None | bool" = False) -> str:
    """A gold-set path as the projects migration leaves it, when it has run.

    Keyed on the paths as the 2b remap and the trims leave them, and matched
    whole rather than by prefix: a prefix row could rewrite a note the move
    never touched."""
    root = _vault_root() if vault_root is False else vault_root
    if root is None:
        return path
    for old, new in _PROJECTS_REMAPS:
        if path != old:
            continue
        try:
            import os
            spellings = {n.lower(): n for n in os.listdir(root)}
        except OSError:
            spellings = {}
        folded = _remap_casing(new, spellings)
        # A task the table points at may since have closed and moved on to
        # `completed/tasks/`; the migration still happened, and the fold below
        # finishes the path.
        if (Path(root) / folded).exists() or _remap_completed_tasks(folded, root) != folded:
            return new
        return path
    return path


# The desk dissolution (2026-09-02, ahead of Filing v2 part 3): `agent/desk/`
# emptied out and the diagnostics moved up a level into per-kind buckets. The
# vault's own history is the evidence and not a guess from the filename — the
# old path is deleted in `0c7f54c68` and the new one added in `48287a3e6`, both
# on 2026-09-02, and `ebce1f0c7` folds the root to lowercase on 2026-09-14.
#
# Whole paths, not a prefix, for the reason `_PROJECTS_REMAPS` gives: the desk's
# other children did not all land in the same bucket, and a prefix row would
# rewrite a note this move never touched. Keyed on the paths as the casing fold
# leaves them, and taken only when the vault holds the destination.
_DESK_REMAPS = (
    ("agent/desk/diagnostics/latest_health_scorecard.md",
     "agent/diagnostics/health/latest_health_scorecard.md"),
)


def _remap_desk(path: str, vault_root: "Path | None | bool" = False) -> str:
    """A gold-set path as the desk dissolution leaves it, when it has run."""
    root = _vault_root() if vault_root is False else vault_root
    if root is None:
        return path
    for old, new in _DESK_REMAPS:
        if path != old:
            continue
        if (Path(root) / new).exists():
            return new
        return path
    return path


# The AgentKV layout convergence (task 176, the operator's rulings of
# 2026-09-24). A project root keeps five files, so the rest move to `docs/` or
# `desk/`; agentm's reference cards leave `research/<topic>/reference/` for
# `resources/topics/<topic>/`; the homelab notes leave `memory/semantic/` for
# `systems/homelab/`. The gold set keeps its pinned paths, and each move is
# folded here at score time, keyed on the paths as the folds above leave them
# and taken only when the vault holds the destination — so the gate reads true
# before the move, after it, and on CI, where no vault resolves.
_CONVERGENCE_REMAPS = (
    ("projects/agentm/skill-discovery-sources.md", "projects/agentm/desk/skill-discovery-sources.md"),
    ("projects/agentm/trusted-sources.md", "projects/agentm/desk/trusted-sources.md"),
    ("projects/agentm/version-summaries.md", "projects/agentm/docs/version-summaries.md"),
    ("projects/blog/writing-voice.md", "projects/blog/docs/writing-voice.md"),
    ("agent/memory/semantic/home-server.md", "systems/homelab/components/home-server.md"),
    ("agent/memory/semantic/homelab-domain.md", "systems/homelab/components/homelab-domain.md"),
    ("agent/memory/semantic/nas-unraid.md", "systems/homelab/components/nas-unraid.md"),
    ("agent/memory/semantic/network-topology.md", "systems/homelab/components/network-topology.md"),
)
# The one move that is a whole folder: every card under a topic's `reference/`
# went, and the `reference/` level went with it.
_REFERENCE_CARDS = re.compile(r"^projects/agentm/research/([^/]+)/reference/(.+)$")


def _remap_convergence(path: str, vault_root: "Path | None | bool" = False) -> str:
    """A gold-set path as the AgentKV layout moves leave it, when they have run."""
    root = _vault_root() if vault_root is False else vault_root
    if root is None:
        return path
    new = dict(_CONVERGENCE_REMAPS).get(path)
    if new is None:
        m = _REFERENCE_CARDS.match(path)
        if m is None:
            return path
        new = f"resources/topics/{m.group(1)}/{m.group(2)}"
    return new if (Path(root) / new).exists() else path


# Closed tasks move (task 177; the 2026-09-24 rulings, section 2): two weeks
# after a task's tracker reads `done` or `dropped`, the night moves its whole
# directory, name kept, from `projects/<slug>/tasks/` to
# `projects/<slug>/completed/tasks/`. A pattern rather than a table, because the
# night keeps moving tasks as they age and no list of them could be frozen.
# Taken only when the vault holds the moved file and not the open one, so the
# gate reads true on both sides of the move.
_OPEN_TASK = re.compile(r"^(projects/[^/]+)/tasks/([^/]+/.+)$")


def _remap_completed_tasks(path: str, vault_root: "Path | None | bool" = False) -> str:
    """A gold-set path as the closed-task move leaves it, when it has run."""
    root = _vault_root() if vault_root is False else vault_root
    if root is None:
        return path
    m = _OPEN_TASK.match(path)
    if m is None:
        return path
    moved = f"{m.group(1)}/completed/tasks/{m.group(2)}"
    if (Path(root) / path).exists() or not (Path(root) / moved).exists():
        return path
    return moved


# The memory junk purge (task 191; the review of 2026-10-09, ruled 2026-10-10).
# Two gold cards leave memory: rc09's is deleted as a duplicate of the article
# it is `superseded_by`, and rc10's and rc12's moves to the archive because its
# finding is inside the kept aliases card. Each row names the note that now
# answers the question, in the order to look for it: the article moves to
# `resources/` in the same task, and until it has, it is still in `semantic/`.
# Taken only once the gold card is gone and an answer is on disk, so the gate
# reads true before the purge, between its steps and after it.
_PURGE_REMAPS = (
    ("agent/memory/semantic/always-on-memory-agent-stack-and-operational-shape.md", (
        "resources/topics/agent-memory/google-cloud-s-always-on-memory-agent-replaces-rag-and-embeddings-with-continuous-llm-consolidation-on-gemini-3-1-flash-lite-marktechpost-discord.md",
        "agent/memory/semantic/google-cloud-s-always-on-memory-agent-replaces-rag-and-embeddings-with-continuous-llm-consolidation-on-gemini-3-1-flash-lite-marktechpost-discord.md")),
    ("agent/memory/semantic/desk-documents-outrank-memory-notes-for-memory-questions.md", (
        "agent/memory/semantic/aliases-carry-concept-recall-unanticipated-vocabulary-still-misses-entir.md",)),
)


def _remap_purged(path: str, vault_root: "Path | None | bool" = False) -> str:
    """A gold-set path as the memory junk purge leaves it, when it has run."""
    root = _vault_root() if vault_root is False else vault_root
    if root is None:
        return path
    answers = dict(_PURGE_REMAPS).get(path)
    if answers is None or (Path(root) / path).exists():
        return path
    return next((a for a in answers if (Path(root) / a).exists()), path)



# Retired project notes (the content review of 2026-11-02, ruled 2026-11-03):
# a finished design, plan, handoff pack or overtaken doc moves to its project's
# `completed/` folder, and roadmap research moves to `research/`. Keyed on the
# path the rest of the chain leaves, because the earlier stages only take a
# destination that exists and these destinations have since moved again. Taken
# only when the vault holds the new file and not the old one, so the gate reads
# true on both sides of the move.
_RETIRE_REMAPS = (
    ("projects/crickets/decisions/2026-05-12-key-decisions.md",
     "projects/crickets/completed/decisions/2026-05-12-key-decisions.md"),
    ("projects/agentm/version-summaries.md",
     "projects/agentm/completed/docs/version-summaries.md"),
    ("projects/agentm/_harness/designs/roadmap-research-2026-06/R06-token-efficiency.md",  # harness-deprecation: the frozen gold set's spelling, remapped at score time
     "projects/agentm/research/roadmap-research-2026-06/R06-token-efficiency.md"),
    ("projects/agentm/_harness/designs/token-efficiency-46/queued-plans/model-routing-and-levers.PLAN.md",  # harness-deprecation: the frozen gold set's spelling, remapped at score time
     "projects/agentm/completed/designs/token-efficiency-46/queued-plans/model-routing-and-levers.PLAN.md"),
    ("projects/crickets/_harness/archive/designs/developer-workflows-autonomy/parts/autonomy-doctrine.md",  # harness-deprecation: the frozen gold set's spelling, remapped at score time
     "projects/crickets/completed/designs/developer-workflows-autonomy/parts/autonomy-doctrine.md"),
    # The second batch of the same rulings: AgentM's shipped designs, the vault-backing
    # recast, and primos closed into projects/completed/.
    ("projects/agentm/_harness/designs/roadmap-finish/PROMPTS-FIN.md",  # harness-deprecation: the frozen gold set's spelling, remapped at score time
     "projects/agentm/completed/designs/roadmap-finish/PROMPTS-FIN.md"),
    ("projects/agentm/_harness/designs/vault-backing/vault-git.md",  # harness-deprecation: the frozen gold set's spelling, remapped at score time
     "projects/agentm/completed/designs/vault-backing/vault-git.md"),
    ("projects/primos/_index.md",
     "projects/completed/primos/charter.md"),
    ("projects/agentm/_harness/designs/architecture-governance/hld-template.md",  # harness-deprecation: the frozen gold set's spelling, remapped at score time
     "projects/agentm/completed/designs/architecture-governance/hld-template.md"),
    ("projects/agentm/_harness/designs/architecture-governance/PHASE-5B-wiki-transformation.md",  # harness-deprecation: the frozen gold set's spelling, remapped at score time
     "projects/agentm/completed/designs/architecture-governance/PHASE-5B-wiki-transformation.md"),
    ("projects/agentm/_harness/archive/designs/consolidation-review/E0-coordinator-log.md",  # harness-deprecation: the frozen gold set's spelling, remapped at score time
     "projects/agentm/completed/designs/consolidation-review/E0-coordinator-log.md"),
    ("projects/agentm/_harness/designs/v5-10-coordinator-team/design-doc.md",  # harness-deprecation: the frozen gold set's spelling, remapped at score time
     "projects/agentm/completed/designs/v5-10-coordinator-team/design-doc.md"),
    ("projects/agentm/_harness/designs/architecture-governance/abbreviated-design-template.md",  # harness-deprecation: the frozen gold set's spelling, remapped at score time
     "projects/agentm/completed/designs/architecture-governance/abbreviated-design-template.md"),
    ("projects/agentm/_harness/designs/friday/F1-REAUDIT.md",  # harness-deprecation: the frozen gold set's spelling, remapped at score time
     "projects/agentm/completed/designs/friday/F1-REAUDIT.md"),
    ("projects/agentm/_harness/designs/roadmap-finish/friday-surface-audit.md",  # harness-deprecation: the frozen gold set's spelling, remapped at score time
     "projects/agentm/completed/designs/roadmap-finish/friday-surface-audit.md"),
    ("projects/primos/analysis/03-review/verdict.md",
     "projects/completed/primos/analysis/03-review/verdict.md"),
    ("projects/primos/decisions/launch-readiness-verdict.md",
     "projects/completed/primos/decisions/launch-readiness-verdict.md"),
    ("projects/primos/analysis/_summary.md",
     "projects/completed/primos/analysis/_summary.md"),
    # The vault audit's batch m03 (2026-11-14): the June decision and research
    # notes the later work overtook moved to agentm's `completed/`, each
    # marked archived with an "Overtaken" line.
    ("projects/agentm/decisions/research-concurrent-vault-writes.md",
     "projects/agentm/completed/research-concurrent-vault-writes.md"),
    ("projects/agentm/decisions/research-token-efficiency-novel.md",
     "projects/agentm/completed/research-token-efficiency-novel.md"),
    # Skill discovery retired (agentm task 228, GH #840, 2026-12-12): its two
    # source lists left `desk/` for a dated folder in agentm's `completed/`.
    # Keyed on the path the convergence fold returns once `desk/` no longer
    # holds them.
    ("projects/agentm/skill-discovery-sources.md",
     "projects/agentm/completed/skill-discovery-2026-12/skill-discovery-sources.md"),
    ("projects/agentm/trusted-sources.md",
     "projects/agentm/completed/skill-discovery-2026-12/trusted-sources.md"),
)


# A retired note whose old path now holds a pointer stub, not the answer: the
# stub exists, so the table above never fires for it. Taken whenever the vault
# holds the kept original. dt05 asks whether Obsidian is a hard prerequisite;
# the stub says where the draft went, the draft answers.
_STUB_REMAPS = {
    "projects/agentm/designs/vault-backing/vault-drive.md":
        "projects/agentm/completed/designs/vault-backing/vault-drive.md",
}

def _remap_retired(path: str, vault_root: "Path | None | bool" = False) -> str:
    """A gold-set path as the retirement of project notes leaves it, when it has run."""
    root = _vault_root() if vault_root is False else vault_root
    if root is None:
        return path
    stub = _STUB_REMAPS.get(path)
    if stub is not None and (Path(root) / stub).exists():
        return stub
    new = dict(_RETIRE_REMAPS).get(path)
    if new is None or (Path(root) / path).exists() or not (Path(root) / new).exists():
        return path
    return new

# Expectations whose note left the vault on purpose. These are not drift and
# they are not repairable by a remap: there is no destination to point at, so
# the only honest thing the eval can do is drop them from the expected set and
# say so on every run.
#
# The distinction matters in both directions, and getting it wrong is silent
# either way. A retired expectation left in a *positive* entry is a permanent
# miss that reads as a ranking failure. Left in a *negative* entry it is a
# permanent free pass, because a banned note that cannot be returned can never
# be returned wrongly — the same painted-on dial `RULE-hard-negatives.md` found
# in the original twenty.
#
# Keyed on the paths as the casing fold leaves them. Each row carries its
# evidence, because "this note was deleted deliberately" is a claim about the
# past that nobody can check from the code alone.
_RETIRED = {
    "agent/desk/scratch/_index.md":
        "scratch left the vault (agentm-vault, `agent/` holds diagnostics, "
        "memory and archive, nothing loose); no destination inside the vault",
    "agent/memory/preferences/i-want-this-context-vault-to.md":
        "purged 2026-09-03 as expired auto-miner output — corpus-migration-3 "
        "run 20260903T150538-purge, purge-manifest.csv",
    "agent/memory/preferences/i-want-to-create-the-vault.md":
        "purged 2026-09-03 as expired auto-miner output — corpus-migration-3 "
        "run 20260903T150538-purge, purge-manifest.csv",
}


# Crystallize's successors (#749, 2026-09-30). A lesson that folds a card in
# stamps the card `consolidated_into` and ranks it ×0.30 from then on, so for a
# question the card answered, search puts the lesson first. Where the lesson is
# true of the card it is the card's successor, and returning it answers the
# question. Where it is not, the stamp is the defect #749 names, and
# `agentmd crystallize -recheck` releases it — so a row is never inferred from
# the stamp alone, or the system under test would be writing the answer key.
#
# Each row is a lesson the recheck of 2026-09-30 kept as true of the gold card,
# read against the lesson's text. It is taken only while the card on disk still
# names the lesson, so a later release revokes it with no edit here. Keyed on
# the paths as the casing fold leaves them; the lesson is spelled the same way.
_SUCCESSORS = {
    "agent/memory/semantic/its-query-agent-cites-the-memory-ids-it-used-as-sources.md": (
        "agent/memory/crystallized/answers-that-cite-the-memories-they-came-from.md",
        "rc07: the lesson is the card's point made general, that an answer names "
        "the memories it rests on; kept by the recheck of 2026-09-30"),
    "agent/memory/semantic/aliases-carry-concept-recall-unanticipated-vocabulary-still-misses-entir.md": (
        "agent/memory/crystallized/bm25-length-bias-favors-desk-over-memory.md",
        "rc11: the lesson states the card's finding, that capture-time aliases fix "
        "only the questions their writer foresaw; kept by the recheck of 2026-09-30"),
    "agent/memory/semantic/desk-documents-outrank-memory-notes-for-memory-questions.md": (
        "agent/memory/crystallized/bm25-length-bias-favors-desk-over-memory.md",
        "rc12: the lesson's title is the card's measurement, long desk documents "
        "outranking short memory notes; kept by the recheck of 2026-09-30"),
    "agent/memory/semantic/vault-as-canonical-context.md": (
        "agent/memory/crystallized/context-is-ephemeral-files-are-durable.md",
        "pp10: the lesson generalises the card's claim that the vault is the "
        "canonical home of context; kept by the recheck of 2026-09-30, which "
        "released the lesson's two other cards"),
}


def successors(live: list, vault_root: "Path | None | bool" = False) -> list:
    """The lessons that stand in for `live`'s cards, each only while its card on
    disk still names it in `consolidated_into` and the lesson is a file."""
    root = _vault_root() if vault_root is False else vault_root
    if root is None:
        return []
    out = []
    for p in live:
        row = _SUCCESSORS.get(p)
        if row is None:
            continue
        lesson = row[0]
        stem = lesson.rsplit("/", 1)[-1][:-len(".md")]
        try:
            card = (Path(root) / p).read_text(encoding="utf-8")
        except OSError:
            continue
        # One quoted link, or a flow list of them when several lessons rest on
        # the card (task 182): the card names the lesson if any link does.
        line = re.search(r"(?m)^consolidated_into:[ \t]*(.*)$", card)
        named = line is not None and any(
            t.strip().rsplit("/", 1)[-1] == stem
            for t in re.findall(r"\[\[([^\]|]+)", line.group(1)))
        if named and (Path(root) / lesson).is_file() and lesson not in out:
            out.append(lesson)
    return out


# The root casing (agentm-vault plan 08, 2026-09-14): the four root spaces are
# lowercase. The gold set is frozen and keeps the old spelling; the daemon
# returns what is on disk. The first segment is folded here, at score time,
# after the other corrections, to the spelling the vault root lists — lowercase
# once the rename has run, the old spelling on a vault it has not reached, so
# the gate reads true on both sides of the data run — and to lowercase, the
# designed layout, when no vault resolves.
_ROOT_CASINGS = {name: name.lower() for name in ("Agent", "Calendar", "Personal", "Projects")}  # root-casing: the frozen spellings
_ROOT_SPELLINGS: "dict | None" = None  # {lowercase root: the name the vault root lists}


def _root_spellings() -> dict:
    global _ROOT_SPELLINGS
    if _ROOT_SPELLINGS is None:
        import os
        root = _vault_root()
        names = {}
        if root is not None:
            try:
                names = {n.lower(): n for n in os.listdir(root)}
            except OSError:
                names = {}
        _ROOT_SPELLINGS = names
    return _ROOT_SPELLINGS


def _remap_casing(path: str, spellings: "dict | None" = None) -> str:
    """`path` with its first segment, when it names a root space in either
    spelling, spelled as the vault lists it (lowercase with no vault)."""
    first, sep, rest = path.partition("/")
    key = first.lower()
    if not sep or key not in _ROOT_CASINGS.values():
        return path
    names = _root_spellings() if spellings is None else spellings
    return names.get(key, key) + sep + rest


# Filing-v2 part 3 (2026-09-03): the corpus migration routed every memory out
# of the inbox, the legacy type-named dirs, the 2026/ month buckets, _archive
# and _opinions into the six class directories. The gold set keeps its pinned
# pre-migration paths, so an expectation is translated through the migration's
# own disposition reports — `<memory root>/diagnostics/migrations/
# corpus-migration-3/<run>/dispositions.csv`, one row per note with the exact
# destination it took, later runs overriding earlier ones. Exact, per note:
# a basename fold would call two different notes that shared a name in
# different month buckets the same note, and score a wrong hit as a right one
# (the pre-tag review's finding). A path no report names compares as it is —
# on a machine with no vault or no reports, the eval is the pre-migration one.
_REPORTS_REL = Path("diagnostics") / "migrations" / "corpus-migration-3"
_MIGRATION_TABLE: "dict | None" = None


def _disposition_map(memory_root: "Path | None") -> dict:
    """`{pre-migration memory-root-relative path: destination}` from every
    run's dispositions.csv under the memory root, later runs overriding
    earlier. Keys are spelled as the reports spell them (`memory/...`); the
    vault-relative prefix the daemon adds (`agent/`) is matched by suffix in
    `_migrated`, so nothing here has to know how the vault is laid out."""
    table: dict = {}
    if memory_root is None:
        return table
    reports = Path(memory_root) / _REPORTS_REL
    if not reports.is_dir():
        return table
    import csv
    for run in sorted(p for p in reports.iterdir() if p.is_dir()):
        f = run / "dispositions.csv"
        if not f.is_file():
            continue
        try:
            with f.open(encoding="utf-8", newline="") as fh:
                for row in csv.DictReader(fh):
                    if row.get("disposition") == "route" and row.get("dest"):
                        table[row["path"]] = row["dest"]
        except OSError:
            continue
    return table


def _migration_table() -> dict:
    """The reports of the memory root this process is pointed at. `$MEMORY_ROOT`
    wins when set — the per-invocation override every hermetic harness uses, so
    a test vault never reads the operator's live reports — else the configured
    root. Cached for the process; a test isolates it by setting `_MIGRATION_TABLE`."""
    global _MIGRATION_TABLE
    if _MIGRATION_TABLE is None:
        import os
        env = (os.environ.get("MEMORY_ROOT") or os.environ.get("MEMORY_VAULT_PATH", "")).strip()
        root = Path(env) if env else None
        if root is None:
            try:
                sys.path.insert(0, str(_REPO / "scripts"))
                import harness_memory  # noqa: E402
                root = harness_memory.memory_root()
            except Exception:
                root = None
        _MIGRATION_TABLE = _disposition_map(root)
    return _MIGRATION_TABLE


def _migrated(path: str, table: "dict | None" = None) -> str:
    """Where a pinned pre-migration path lives now, per the reports; the path
    itself when no report moved it. A report key is memory-root-relative and
    the eval's paths are vault-relative, so the key is matched as a suffix
    on a path boundary and the prefix in front of it is kept."""
    table = _migration_table() if table is None else table
    if not table:
        return path
    key = path
    while True:
        if key in table:
            return path[:len(path) - len(key)] + table[key]
        cut = key.find("/")
        if cut < 0:
            return path
        key = key[cut + 1:]


# `negative` entries are questions the corpus is not supposed to answer. They are
# scored separately: counting them in R@5 would reward a ranker for finding
# nothing, and hiding them would lose the only check on false confidence.
NEGATIVE_STRATUM = "negative"

# The two groups a scored question belongs to (the gold set's `group`, ruled
# 2026-11-21). A `gate` question's answer is a note nothing is meant to demote,
# so it decides pass or fail. A `report` question's answer is one the vault
# demotes on purpose — finished work, a card merged into a lesson, a replaced
# note, an open task, a walled project — so it is scored and printed and never
# fails the gate. Before the split every question gated, and each deliberate
# filing pass (the content review of 2026-11-03, the Shrimpi wall of
# 2026-11-20) read as a ranker regression. An entry with no `group` gates, which
# is what every set did before the field existed.
GROUP_GATE = "gate"
GROUP_REPORT = "report"

# What makes a note one the vault demotes on purpose, read from the note itself
# rather than from the index's flags. The index's flags are the ranker's own
# classifier, and the guard below must not trust the thing it guards: a
# classifier bug that flagged notes wrongly would otherwise move questions out
# of the gate quietly, which is the failure the gate exists to catch.
_FINISHED_SEGMENTS = frozenset({"archive", "_archive", "completed"})
_REPLACED_STATES = frozenset({"superseded", "expired", "archived", "dormant"})

DEFAULT_K = 5

# Extra `agentmd search` flags every query carries: a frozen snapshot's
# `-vault`/`-index`, and an experiment arm's stage flag (task 184's `-mmr`,
# `-spread`). Empty is the nightly gate's shape, and the argv is then the hook's
# but for the folder below. Set from the command line, never by a gate.
SEARCH_EXTRA: list = []

# The folder every query says it is working in (`-cwd`). Without it the search
# command takes the folder this script runs in, and a project's
# `recall_excludes:` wall follows the folder. The nightly gate runs from the
# AgentM clone, so since 2026-11-15, when AgentM's wall began naming `shrimpi`,
# it has been scoring what an AgentM session sees, not the vault: the gold
# question about Shrimpi lost its answer to the wall, not to the ranker.
# Measuring the vault means asking from a folder no project claims. An empty
# directory made for the run is one: no project's code path can sit under a
# fresh temporary name. A run that wants a project's view passes its own
# `-cwd` through --search-flag, and that wins.
_NEUTRAL_CWD: list = []


def neutral_cwd() -> str:
    """An empty folder no project claims, made once per run and removed at exit."""
    if not _NEUTRAL_CWD:
        import atexit
        import shutil
        import tempfile
        made = tempfile.mkdtemp(prefix="agentm-eval-neutral-")
        atexit.register(shutil.rmtree, made, True)
        _NEUTRAL_CWD.append(made)
    return _NEUTRAL_CWD[0]

# The snapshot index an experiment measures, or None for the live one. `agentmd
# status` always reports the resident daemon's own index, so with a snapshot the
# fingerprint and the stale-vector refusal read the snapshot's tables instead —
# otherwise a run on a frozen copy would carry the live corpus's provenance.
SNAPSHOT_INDEX = None


class Setup(Exception):
    """The environment cannot produce a trustworthy measurement."""


def daemon_binary() -> str:
    import os
    return os.environ.get("AGENTMD", "").strip() or "agentmd"


def require_warm_embedder(binary: str) -> str:
    """Refuse to score with a cold or partial dense arm.

    This is the guard the inherited eval lacked. A lexical-only run reported as a
    hybrid result is not a weaker measurement, it is a different one — and the
    arm that is missing is the one a paraphrase question depends on.
    """
    try:
        proc = subprocess.run([binary, "status", "--json"], capture_output=True, text=True)
    except OSError as exc:
        raise Setup(f"{binary} could not be run: {exc}") from exc
    if proc.returncode not in (0, 3):
        raise Setup(f"{binary} status failed: {(proc.stderr or '').strip()[:200]}")
    try:
        payload = json.loads(proc.stdout or "{}")
    except ValueError as exc:
        raise Setup(f"{binary} status was not JSON: {exc}") from exc

    emb = (payload.get("health") or {}).get("embedder") or {}
    state = emb.get("state")
    vectors, in_scope, stale = emb.get("vectors", 0), emb.get("in_scope", 0), emb.get("stale", 0)
    if state != "warm":
        raise Setup(
            f"the embedder is {state!r}, so this would be a lexical-only run "
            f"reported as a hybrid one. Start the daemon and let the model load.")
    if SNAPSHOT_INDEX is not None:
        # The model is the resident daemon's, which is what a snapshot run
        # attaches to; the vectors are the snapshot's own.
        snap = snapshot_vectors(SNAPSHOT_INDEX)
        vectors, in_scope, stale = snap["fresh"], snap["fresh"] + snap["stale"], snap["stale"]
    if in_scope and stale > in_scope * 0.05:
        raise Setup(
            f"{stale} of {in_scope} in-scope notes carry stale vectors "
            f"({stale / in_scope:.0%}). Scoring now measures a half-embedded "
            f"corpus rather than the ranker. Run `agentmd embed` first.")
    where = f" (snapshot {SNAPSHOT_INDEX})" if SNAPSHOT_INDEX is not None else ""
    return f"{vectors}/{in_scope} embedded, {stale} stale{where}"


def snapshot_vectors(index_path) -> dict:
    """A snapshot index's documents and vector freshness, read from its tables.

    Stale is the daemon's own definition (`VectorStats`): a note whose stored
    vector was taken at a different mtime than the one indexed. Counted over the
    whole index rather than the embed scope — a superset, so a snapshot that
    passes here passes the scoped check too.
    """
    import sqlite3
    uri = f"file:{index_path}?mode=ro"
    wal = Path(f"{index_path}-wal")
    if not wal.exists() or wal.stat().st_size == 0:
        # `agentmd` opens every index in WAL mode, and a WAL database opened
        # read-only needs a `-shm` that only a writer creates — after the last
        # search closes, it is gone and the open fails. With no frames waiting
        # in the WAL, the main file is the whole database, so `immutable`
        # reads it exactly and creates nothing beside it.
        uri += "&immutable=1"
    try:
        con = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise Setup(f"snapshot index {index_path} could not be opened: {exc}") from exc
    try:
        documents = con.execute("SELECT count(*) FROM docmeta").fetchone()[0]
        fresh = con.execute(
            "SELECT count(DISTINCT m.id) FROM docmeta m JOIN embeddings e "
            "ON e.doc_id = m.id AND e.mtime_ns = m.mtime_ns").fetchone()[0]
        stale = con.execute(
            "SELECT count(DISTINCT m.id) FROM docmeta m JOIN embeddings e "
            "ON e.doc_id = m.id AND e.mtime_ns <> m.mtime_ns").fetchone()[0]
    except sqlite3.Error as exc:
        raise Setup(f"snapshot index {index_path} is not an agentmd index: {exc}") from exc
    finally:
        con.close()
    return {"documents": documents, "fresh": fresh, "stale": stale}


class Control(Exception):
    """An instrument-liveness control fired — the number must not print.

    Distinct from Setup (exit 2, the environment cannot measure → gates SKIP)
    and from Refused (exit 3, the sides are not comparable). A control firing
    means the environment looked fine and the instrument itself is broken: the
    gold set parsed into empty expectations, the planted canary did not come
    back, or every score came back identical. Exit 4, and the gate maps it to
    FAIL — this arc produced two clean false nulls from exactly these states,
    each indistinguishable from a real refutation until someone added the
    control by hand.
    """


# The canary: a note planted in the live corpus whose token appears nowhere
# else. A query for it that does not return it at rank 1 means the index is
# dead or detached, which is the state that produced the arc's "clean 0 of 5"
# false null. Checked before any question is scored.
CANARY_QUERY = "canary-eval-liveness-q7g3xz"
CANARY_PATH = "agent/memory/2026/08/eval-canary.md"


class Refused(Exception):
    """A comparison that must not happen — distinct from a Setup skip.

    Setup means the environment cannot measure (exit 2, gates SKIP). Refused
    means the environment measured fine and the two sides are not comparable
    (exit 3): the baseline carries no provenance, names a different gold set, or
    was pinned on a corpus that has since moved. Sharing exit 2 would let the
    regression gate silently SKIP forever after the first drifted day — a
    tripwire that dies quietly the moment it matters.
    """


# Fields that label a question without changing what it asks or what scores it.
# The hash leaves them out: a label is not a new question paper, so adding one
# needs no re-pin. Every other change to the file still moves the hash.
GOLD_LABELS = ("history", "not_counted")


def gold_sha() -> str:
    """A content hash of the question paper, grouped so no ten-digit run survives.

    Grouped because the PII gate reads a long hex digest's digit runs as a US
    phone number — the third time this arc has hit that, so the format is now
    the habit rather than the retrofit.
    """
    paper = json.loads(GOLD_SET.read_text(encoding="utf-8"))
    for entry in paper.get("entries") or []:
        for label in GOLD_LABELS:
            entry.pop(label, None)
    # The file's own format, so a set carrying no label hashes to its bytes and
    # the pin taken before labels existed still compares.
    canonical = json.dumps(paper, indent=2, ensure_ascii=False) + "\n"
    h = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
    return "-".join(h[i:i + 4] for i in range(0, 12, 4))


def corpus_fingerprint(binary: str) -> dict:
    """What corpus this measurement is about.

    The old baseline recorded seven scores and nothing else, which made two
    baselines from two different corpora silently comparable — 0.781 → 0.734
    nearly got read as a code regression when six of its nine flips were the
    corpus halving underneath the instrument (see goldv3/NOTES.md, task 1).
    """
    if SNAPSHOT_INDEX is not None:
        snap = snapshot_vectors(SNAPSHOT_INDEX)
        return {"documents": snap["documents"], "embedded_in_scope": snap["fresh"],
                "gold_sha": gold_sha(), "snapshot": str(SNAPSHOT_INDEX)}
    proc = subprocess.run([binary, "status", "--json"], capture_output=True, text=True)
    if proc.returncode not in (0, 3):
        raise Setup(f"{binary} status failed: {(proc.stderr or '').strip()[:200]}")
    try:
        payload = json.loads(proc.stdout or "{}")
    except ValueError as exc:
        raise Setup(f"{binary} status was not JSON: {exc}") from exc
    emb = (payload.get("health") or {}).get("embedder") or {}
    return {
        "documents": (payload.get("index_detail") or {}).get("documents"),
        "embedded_in_scope": emb.get("in_scope"),
        "gold_sha": gold_sha(),
    }


def check_comparable(baseline: dict, current: dict, drifted_ok: bool):
    """Refuse a comparison the fingerprints cannot support; describe one they can.

    Returns None when the fingerprints match, or a drift description to print
    when they differ and the caller said `--drifted-ok`. Raises Refused
    otherwise. The gold-set check is never overridable: two gold sets are two
    different question papers, and no flag makes their scores one experiment.
    """
    pinned = baseline.get("corpus")
    if not pinned:
        raise Refused(
            "the baseline carries no corpus fingerprint, so nothing can say "
            "whether it was measured on this corpus or a different one. Re-pin "
            "with --baseline; comparing across unknown corpora is how a corpus "
            "change gets read as a code regression.")
    if pinned.get("gold_sha") != current.get("gold_sha"):
        raise Refused(
            f"the baseline was pinned against gold set {pinned.get('gold_sha')} "
            f"and this run scores {current.get('gold_sha')} — different question "
            "papers. No override exists for this one.")
    drift = [
        f"{name}: {pinned.get(name)} -> {current.get(name)}"
        for name in ("documents", "embedded_in_scope")
        if pinned.get(name) != current.get(name)
    ]
    if not drift:
        return None
    if not drifted_ok:
        raise Refused(
            "the corpus moved since the baseline was pinned ("
            + "; ".join(drift) +
            "). Flips on a moved corpus may be drift rather than code — pass "
            "--drifted-ok to compare anyway with the drift printed beside the "
            "verdict, or re-pin with --baseline.")
    return ("corpus drift since the baseline was pinned: " + "; ".join(drift) +
            " — flips below may be drift, not code")


def load_gold() -> list:
    if not GOLD_SET.is_file():
        raise Setup(f"the frozen gold set is missing: {GOLD_SET}")
    entries = json.loads(GOLD_SET.read_text(encoding="utf-8")).get("entries") or []
    if not entries:
        raise Setup("the gold set carries no entries")
    # The schema control. A scored entry whose expected set parses empty is the
    # field-name bug class — `expected` read where the fixture says
    # `expected_note_paths` — which produced two false nulls in this arc, each a
    # clean-looking "0 of N" that was really N comparisons against an empty
    # list. Named per entry, so a partial hole is as loud as a total one.
    for e in entries:
        if e.get("stratum") == NEGATIVE_STRATUM:
            continue
        if not [p for p in (e.get(EXPECTED_FIELD) or []) if p]:
            raise Control(
                f"entry {e.get('id')!r} parsed with an empty {EXPECTED_FIELD!r}"
                + (" (it carries only expected_note_prefixes, which this eval "
                   "does not score)" if e.get("expected_note_prefixes") else
                   " — the field-name bug class; check the fixture's key names")
            )
    return entries


def resolve_expected(entry: dict) -> tuple:
    """`(live, retired)` for one entry's expectations, through the whole chain.

    `_remap_projects` runs after the casing fold, `_remap_desk` after it,
    `_remap_convergence` next, `_remap_completed_tasks` after that and
    `_remap_purged` and `_remap_retired` last, for the reason the score loop's own note gives: a
    table keyed on the folded path only matches once that fold has happened,
    and a task a table names may since have closed and moved.
    """
    live, retired = [], []
    for p in (entry.get(EXPECTED_FIELD) or []):
        if not p:
            continue
        r = _remap_retired(_remap_purged(_remap_completed_tasks(_remap_convergence(_remap_desk(_remap_projects(
            _remap_casing(_migrated(_remap_trims(_remap_merged(p))))))))))
        (retired if r in _RETIRED else live).append(r)
    return live, retired


def scored_expected(entry: dict) -> tuple:
    """`(live, retired)` as the question is scored: a gate question's own notes.

    A gate question that also names notes the vault demotes on purpose carries
    `gate_note_paths`, the expected notes it is scored on. Every expected path
    still has to exist (`check_expectations` checks them all); only the scoring
    narrows.
    """
    live, retired = resolve_expected(entry)
    if entry.get("group", GROUP_GATE) == GROUP_GATE and entry.get("gate_note_paths"):
        keep, _ = resolve_expected({EXPECTED_FIELD: entry["gate_note_paths"]})
        live = [p for p in live if p in keep]
    return live, retired


def _frontmatter(path: Path) -> dict:
    """The top-level keys of a note's frontmatter, as plain strings.

    Enough to read the four keys the demotion guard needs, without a YAML
    dependency: a key whose value sits on the following indented `- ` lines (a
    block list) reads as the literal "[list]", so it is truthy.
    """
    try:
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    except OSError:
        return {}
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    if end < 0:
        return {}
    lines = text[4:end].split("\n")
    out = {}
    for i, line in enumerate(lines):
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if not m:
            continue
        value = m.group(2).strip().strip("'\"")
        if not value and i + 1 < len(lines) and re.match(r"^\s*- ", lines[i + 1]):
            value = "[list]"
        out[m.group(1)] = value
    return out


def _walled(root: Path, slug: str) -> bool:
    """Whether a project keeps its notes to its own folders (`recall_cwd_match`)."""
    yaml = Path(root) / "projects" / slug / "project.yaml"
    try:
        text = yaml.read_text(encoding="utf-8")
    except OSError:
        return False
    return any(line.startswith("recall_cwd_match:") for line in text.splitlines())


def demotion(path: str, vault_root: "Path | None | bool" = False) -> "str | None":
    """Why the vault now demotes this note on purpose, or None if it doesn't.

    A gate question's notes were all ones nothing demotes when the baseline was
    pinned. When one has since become finished work, a merged card, a replaced
    note or part of a walled project, the question no longer measures the ranker
    alone: the gate names it and leaves it out of the paired test, and the next
    re-pin sorts it into the report.
    """
    parts = path.split("/")
    if _FINISHED_SEGMENTS & set(parts[:-1]):
        return "now sits in a finished-work folder"
    root = _vault_root() if vault_root is False else vault_root
    if root is None:
        return None
    fm = _frontmatter(Path(root) / path)
    if fm.get("consolidated_into"):
        return "merged into a lesson (consolidated_into)"
    for key in ("status", "lifecycle"):
        if fm.get(key, "").lower() in _REPLACED_STATES:
            return f"{key}: {fm[key]}"
    slugs = set()
    if parts[0] == "projects" and len(parts) > 2:
        slugs.add(parts[1])
    stamped = fm.get("project", "")
    m = re.search(r"projects/([^/|\]]+)", stamped)
    slug = m.group(1) if m else stamped.strip("[]")
    if slug:
        slugs.add(slug)
    for s in sorted(slugs):
        if _walled(root, s):
            return f"walled to {s}'s own folder (recall_cwd_match)"
    return None


def check_expectations(entries: list) -> dict:
    """Every surviving expectation names a file that is on disk, or the run stops.

    Without this the gate is quiet about exactly the failure it exists to catch.
    A gold-set path whose note has moved still *compares* — it just never
    matches, so a positive becomes a permanent miss and a negative a permanent
    pass, and the number goes on being printed with three decimal places.
    That is how `0.734 -> 0.641` was read for two plans as a ranking drop when
    part of it was a fixture pointing at files that were not there.

    Runs only where a vault resolves: with no vault there is nothing to check
    against, and CI is meant to get past this to the setup skip.

    Returns the retirement census, which `render` prints on every run.
    """
    root = _vault_root()
    if root is None:
        return {"retired": 0, "checked": 0, "reasons": {}}
    stale, checked, retired = [], 0, {}
    for e in entries:
        live, gone = resolve_expected(e)
        for r in gone:
            retired[r] = _RETIRED[r]
        for r in live:
            checked += 1
            if not (Path(root) / r).exists():
                stale.append((e.get("id"), r))
    if stale:
        named = "; ".join(f"{i}: {p}" for i, p in sorted(stale))
        raise Control(
            f"{len(stale)} expectation(s) in the frozen gold set name a file "
            f"that is not in the vault: {named}. The gold set is evidence and "
            "is never edited; add a remap row for a note that moved, or a "
            "_RETIRED row with its evidence for one that left on purpose. "
            "Scoring past this measures the fixture's drift and calls it the "
            "ranker's.")
    return {"retired": len(retired), "checked": checked, "reasons": retired}


def check_canary(binary: str) -> None:
    """The planted note must come back at rank 1, or nothing gets scored.

    Probed through the lexical arm, deliberately. The first live fire of this
    control found the hybrid competition burying the canary at rank 6 under four
    archive PLAN documents — fusion normalization drowning a one-token exact
    match under long-document dense mass, which is the corpus's known
    desk-outranks-memory behaviour, not an instrument fault. Liveness needs a
    deterministic answer: a unique token through FTS is rank 1 whenever the
    index is alive and attached, full stop. The dense arm's liveness is
    require_warm_embedder's job, and the hybrid path's sanity is the spread
    control's.
    """
    got = [path for path, _ in _search_rows(binary, CANARY_QUERY, 3,
                                            mode="and")]
    if not got or got[0] != _remap_casing(_migrated(CANARY_PATH)):
        raise Control(
            f"the canary query returned {got[:2] or 'nothing'} instead of "
            f"{CANARY_PATH} at rank 1 — the index is dead, detached, or serving "
            "a corpus without the planted note. No number from this state is "
            "a measurement.")


def _search_rows(binary: str, question: str, k: int,
                 mode: str = None, record: dict = None) -> list:
    """One query, as the recall hook issues it — including what it does after.

    Same mode, same `-question` for the dense arm, same extracted terms for the
    lexical arm, and the same three things the hook does around the call that
    this function used to skip:

    * **Over-fetch then filter.** The hook asks for `k * DAEMON_OVERFETCH` and
      truncates to `k` *after* filtering, so a rejected path is replaced from
      deeper in the ranking rather than leaving a hole. Asking for `k` directly
      measured a shorter list than the hook ever shows.
    * **Admissibility.** `_daemon_admissible` applies recall's directory rules
      to what the daemon returns. The daemon indexes `_inbox`, `scratch` and
      `_archive` by design and only rank-penalizes them; the hook drops them.
    * **Temporal bounds.** `_extract_temporal_bound` adds `-after` / `-before`
      when the question carries a date range, which the twelve-question
      episodic-temporal stratum exists to exercise.

    Reproducing the shape is the entire point of this harness, and for three
    questions (`dt01`, `ep10`, `ep12`) the difference was the whole result: the
    gold set marks them `hook_reachable: false` and the old baseline counted
    them as hits.

    Imported from `recall` rather than reimplemented. The module is already a
    dependency here for `_daemon_query_terms` and `DAEMON_SEARCH_MODE`, so this
    adds no new direction — and a second copy of the admissibility rules is a
    second thing to drift.

    `record`, when given, receives the daemon's whole answer in order
    (`daemon`) and the call's wall time in milliseconds (`ms`) — what an
    experiment needs to see a stage reorder rows the hook then filters, and to
    price it against the hook's budget.
    """
    terms = recall._daemon_query_terms(question)
    if not terms:
        return []

    # The gate runs 64 questions a night against the same gold set. Counted as
    # recalls they would hold about three hundred notes at day zero forever, and
    # the axis the whole lifecycle rests on would read healthy while measuring
    # nothing. `measure` is the surface that never touches a clock.
    argv = [binary, "search", "-json", "-surface", "measure",
            "-k", str(max(1, k) * recall.DAEMON_OVERFETCH),
            "-mode", mode or recall.DAEMON_SEARCH_MODE,
            "-question", question]
    temporal = recall._extract_temporal_bound(question)
    if temporal is not None:
        after, before = temporal
        if after:
            argv += ["-after", after]
        if before:
            argv += ["-before", before]
    # Before the terms, because the flag parser stops at the first positional.
    if "-cwd" not in SEARCH_EXTRA:
        argv += ["-cwd", neutral_cwd()]
    argv += SEARCH_EXTRA
    argv.append(terms)

    started = time.monotonic()
    proc = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    elapsed_ms = (time.monotonic() - started) * 1000
    if proc.returncode != 0:
        raise Setup(f"search failed for {question[:60]!r}: "
                    f"{(proc.stderr or '').strip()[:200]}")
    payload = json.loads(proc.stdout or "{}")
    if record is not None:
        record["daemon"] = [row.get("path", "") for row in (payload.get("results") or [])]
        record["ms"] = round(elapsed_ms, 1)

    # `include_inbox` / `include_archive` are False here because that is what a
    # prompt-submit recall passes. A measurement run that admitted more than the
    # hook does would be scoring a system nobody uses.
    out = []
    for row in (payload.get("results") or []):
        if len(out) >= k:
            break
        path = row.get("path", "")
        if not path:
            continue
        if not recall._daemon_admissible(
            path, include_inbox=False, include_archive=False
        ):
            continue
        out.append((path, row.get("score")))
    return out


def search(binary: str, question: str, k: int) -> list:
    """The hook-shaped query, as paths. Scores stay internal to the controls."""
    return [path for path, _score in _search_rows(binary, question, k)]


def score(binary: str, entries: list, k: int, record: bool = False) -> dict:
    """Run every question and return the per-question outcomes plus the summary.

    `record` keeps each question's returned paths (`got`, after admissibility)
    and the daemon's own answer (`daemon`) on its row, and every call's wall
    time under `latency_ms`. The paths sit inside `per_question`, so the
    determinism check compares whole rank lists rather than hit flags; the
    timings sit outside it, because no two runs take the same time.
    """
    per_question = {}
    latency_ms = {}
    hits = 0
    hits_at_1 = 0
    scored = 0
    rank_sum = 0
    ranked = 0
    history_ids = []
    history_hits = 0
    false_positives = 0
    negatives = 0
    negatives_hard = 0
    false_positives_hard = 0
    gate_scored = gate_hits = report_scored = report_hits = 0
    left_gate = {}

    all_scores = []
    for e in entries:
        # Ambiguous on the evidence, by the operator's ruling, with the reason on
        # the question. A row with no verdict, so the paired comparison skips it
        # the way it skips a question with nothing to score.
        if e.get("not_counted"):
            per_question[e["id"]] = {"hit": None, "negative": False, "rank": None,
                                     "note": "not counted: " + e["not_counted"]}
            continue
        question = e["question"]
        # The whole remap chain, and the retirement split, live in
        # `resolve_expected` so that the control which checks these paths and
        # the loop which scores them can never resolve them differently. A
        # second copy of the chain here is how the ordering bug of 2026-09-16
        # got in: `_remap_projects` has to run outermost, after the casing
        # fold, because its table is keyed on the folded path.
        is_negative = e.get("stratum") == NEGATIVE_STRATUM
        expected, _retired = (resolve_expected(e) if is_negative
                              else scored_expected(e))
        seen = {} if record else None
        rows = _search_rows(binary, question, k, record=seen)
        got = [path for path, _score in rows]
        all_scores.extend(s for _path, s in rows if s is not None)
        if record:
            latency_ms[e["id"]] = seen.get("ms")

        if is_negative:
            negatives += 1
            hard = e.get("hardness") == "near-miss"
            if hard:
                negatives_hard += 1
            # A negative is answered correctly by not returning what the fixture
            # named. The original twenty carry empty banned lists, which made
            # `false_positives` structurally zero — a dial painted on, found and
            # documented in RULE-hard-negatives.md. The near-miss ten each ban
            # the ranker's own top hit at authoring, so this branch finally has
            # something to count.
            hit = False
            if expected:
                hit = any(p in got for p in expected)
                if hit:
                    false_positives += 1
                    if hard:
                        false_positives_hard += 1
            per_question[e["id"]] = {"hit": not hit, "negative": True,
                                     "rank": None, "hard": hard}
            if record:
                per_question[e["id"]].update(got=got, daemon=seen.get("daemon", []))
            continue

        if not expected:
            per_question[e["id"]] = {"hit": None, "negative": False, "rank": None,
                                     "note": "no expected paths in the fixture"}
            continue

        scored += 1
        rank = None
        # A lesson stands in for a card it was confirmed true of; named on the
        # row when it is what answered, so a successor hit never reads as the
        # card's own.
        stand_ins = successors(expected)
        via = None
        for i, path in enumerate(got, start=1):
            if path in expected or path in stand_ins:
                rank = i
                via = path if path in stand_ins else None
                break
        if e.get("history"):
            history_ids.append(e["id"])
            history_hits += rank is not None
        if rank is not None:
            hits += 1
            rank_sum += rank
            ranked += 1
            if rank == 1:
                hits_at_1 += 1
        group = e.get("group", GROUP_GATE)
        per_question[e["id"]] = {"hit": rank is not None, "negative": False,
                                 "rank": rank, "group": group}
        if group == GROUP_GATE:
            why = [f"{p} {d}" for p in expected for d in [demotion(p)] if d]
            if why:
                per_question[e["id"]]["left_gate"] = "; ".join(why)
                left_gate[e["id"]] = "; ".join(why)
            else:
                gate_scored += 1
                gate_hits += rank is not None
        else:
            report_scored += 1
            report_hits += rank is not None
        if via:
            per_question[e["id"]]["successor"] = via
        if record:
            per_question[e["id"]].update(got=got, daemon=seen.get("daemon", []))

    # Rounded at the source, not for taste: a full-precision float carries a
    # ten-digit decimal run, and the PII gate reads that as a US phone number.
    # Fourth occurrence in this arc; the writer is where it stays fixed.
    # The spread control. A run whose every returned score is identical is a
    # flat or misattached scorer, not a ranking — the floorless-rerank rule
    # named this exact state as "what a dead or misattached reranker produces,
    # not a verdict", and checked it by hand. Now the eval checks it every run.
    if len(all_scores) >= 2 and min(all_scores) == max(all_scores):
        raise Control(
            f"all {len(all_scores)} returned scores are identical "
            f"({all_scores[0]}) — a flat scorer is not ranking anything, and "
            "hit/miss counts read off it are noise wearing a metric's clothes.")

    return {
        "k": k,
        "scored": scored,
        "hits": hits,
        "r_at_k": round(hits / scored, 4) if scored else 0.0,
        # Informational, deliberately: R@5 stays the product metric because the
        # hook injects five, and the gate compares on hit/miss at k. R@1 is the
        # sensitive ordering instrument — 31 questions of headroom against 9 at
        # R@5 on the audited baseline — reported so ordering work has a number
        # to read without a new harness.
        "hits_at_1": hits_at_1,
        "r_at_1": round(hits_at_1 / scored, 4) if scored else 0.0,
        "avg_rank_to_first_hit": round(rank_sum / ranked, 4) if ranked else None,
        # The labelled group, on its own line so a ruling on the archive penalty
        # can be read without a harness. None rather than 0.0 with no marks: a
        # set that labels nothing has not measured history at zero.
        "history_ids": history_ids,
        "history_hits": history_hits,
        "history_scored": len(history_ids),
        "r_at_k_history": (round(history_hits / len(history_ids), 4)
                           if history_ids else None),
        # The split (2026-11-21). The paired test runs on the gate alone; the
        # report is printed so the cost of deliberate demotions stays visible.
        # `left_gate` names gate questions whose notes the vault has since
        # demoted on purpose: out of the paired test, back in at the next pin.
        "gate_scored": gate_scored,
        "gate_hits": gate_hits,
        "r_at_k_gate": round(gate_hits / gate_scored, 4) if gate_scored else None,
        "report_scored": report_scored,
        "report_hits": report_hits,
        "r_at_k_report": (round(report_hits / report_scored, 4)
                          if report_scored else None),
        "left_gate": left_gate,
        "negatives": negatives,
        "false_positives": false_positives,
        "negatives_hard": negatives_hard,
        "false_positives_hard": false_positives_hard,
        "negatives_easy": negatives - negatives_hard,
        "false_positives_easy": false_positives - false_positives_hard,
        "per_question": per_question,
        **({"latency_ms": latency_ms} if record else {}),
    }


def wilson_ci(hits: int, n: int, z: float = 1.96) -> tuple:
    """Wilson 95% interval on a proportion.

    Wilson rather than normal approximation because n is 64 and the score sits
    near 0.75, where the normal interval overshoots 1.0 and undercovers. This is
    the interval the report prints so a reader sees the number's width — on the
    current baseline it is about twenty points wide, which is the honest context
    for any single-run comparison of two rankers.
    """
    if n == 0:
        return (0.0, 0.0)
    p = hits / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def coin_pass_probability(bar: int, n: int) -> float:
    """P(a fair coin clears `bar` of `n`) — the pre-registration power check.

    A probe bar a coin passes half the time is not a bar; it is a coin with
    paperwork. Both of this arc's pre-flight bars — floorless rerank's ≥5 of 9
    and fusion's ≥3 of 5 — sit at exactly 0.5 by this arithmetic, which is why
    one refutation is withdrawn and the other stands only on its deterministic
    per-question trace. The contract page requires ≤ 0.05 before a bar may be
    registered, and this function is what a RULE file quotes.
    """
    from math import comb
    if n <= 0:
        return 1.0
    return sum(comb(n, k) for k in range(max(0, bar), n + 1)) / (2 ** n)


def min_detectable_flips(alpha: float = 0.05) -> int:
    """The smallest all-one-way flip count the exact paired test can call.

    Derived from the test itself rather than hardcoded: the two-sided exact
    binomial p for k flips all in one direction is 2 * (1/2)^k, so this walks k
    upward until that clears alpha. At alpha 0.05 the answer is six — which is
    why every report prints it: a pre-registered bar smaller than this is a bar
    the instrument cannot resolve, and two of this arc's probe bars were exactly
    that.
    """
    k = 1
    while mcnemar_exact(0, k) >= alpha:
        k += 1
    return k


def mcnemar_exact(flips_for: int, flips_against: int) -> float:
    """Two-sided exact binomial p for a paired hit/miss comparison.

    The right test for this shape: the corpus, the weights and the queries are
    all fixed, so the variation lives across questions rather than across runs.
    Only the questions that *flipped* carry information — the ones that agree say
    nothing about which ranker is better.
    """
    n = flips_for + flips_against
    if n == 0:
        return 1.0
    from math import comb
    smaller = min(flips_for, flips_against)
    tail = sum(comb(n, i) for i in range(smaller + 1))
    return min(1.0, 2.0 * tail / (2 ** n))


def compare(baseline: dict, current: dict) -> dict:
    """Paired comparison over the gate questions' outcomes.

    Only gate questions are paired, and a gate question that has left the gate
    since the pin (its note now demoted on purpose) is left out on both sides.
    Report questions get the same flip count, printed beside the verdict and
    never part of it. A baseline written before the split has no `group` on its
    rows, so every question in it gates, as it always did.
    """
    b, c = baseline["per_question"], current["per_question"]
    both = [q for q in b if q in c and not b[q].get("negative")
            and b[q].get("hit") is not None and c[q].get("hit") is not None]

    def gates(row):
        return row.get("group", GROUP_GATE) == GROUP_GATE and not row.get("left_gate")

    shared = [q for q in both if gates(b[q]) and gates(c[q])]
    report = [q for q in both
              if GROUP_REPORT in (b[q].get("group"), c[q].get("group"))]
    left = sorted(q for q in both if gates(b[q]) and c[q].get("left_gate"))

    for_current = [q for q in shared if c[q]["hit"] and not b[q]["hit"]]
    against = [q for q in shared if b[q]["hit"] and not c[q]["hit"]]
    p = mcnemar_exact(len(for_current), len(against))

    def r(side, ids):
        return round(sum(1 for q in ids if side[q]["hit"]) / len(ids), 4) if ids else 0.0

    return {
        "compared": len(shared),
        "flips_for": len(for_current),
        "flips_against": len(against),
        "flipped_for_ids": sorted(for_current),
        "flipped_against_ids": sorted(against),
        "p": p,
        # Over the questions actually paired, so the two numbers and the flips
        # describe one set — the whole-run R@k mixes in the report.
        "r_at_k_before": r(b, shared),
        "r_at_k_after": r(c, shared),
        "report": {
            "compared": len(report),
            "r_at_k_before": r(b, report),
            "r_at_k_after": r(c, report),
            "flipped_for_ids": sorted(q for q in report if c[q]["hit"] and not b[q]["hit"]),
            "flipped_against_ids": sorted(q for q in report if b[q]["hit"] and not c[q]["hit"]),
        },
        "left_gate_ids": left,
        "regressed": len(against) > len(for_current) and p < 0.05,
        # Symmetric with `regressed`, because a gate that can only ever say "not
        # worse" leaves an intervention worth +5 questions exiting identically to
        # one worth nothing — which is how improvements went unreadable for the
        # whole goldv2 arc.
        "improved": len(for_current) > len(against) and p < 0.05,
    }


def shown_ids(ids: list, limit: int = 6) -> str:
    """The first `limit` question ids, then how many more there are past them.

    A bare `[:6]` read the same whether six questions flipped or sixty."""
    more = len(ids) - limit
    return f"{ids[:limit]}" + (f" and {more} more" if more > 0 else "")


def comparison_lines(cmp: dict, k: int) -> list:
    """The paired comparison, as the gate prints it."""
    lines = [
        f"\npaired comparison over {cmp['compared']} gate question(s):",
        f"  R@{k}            : {cmp['r_at_k_before']:.3f} -> {cmp['r_at_k_after']:.3f}",
        f"  flipped to a hit  : {cmp['flips_for']} {shown_ids(cmp['flipped_for_ids'])}",
        f"  flipped to a miss : {cmp['flips_against']} {shown_ids(cmp['flipped_against_ids'])}",
        f"  exact paired p    : {cmp['p']:.4f}",
    ]
    if cmp.get("left_gate_ids"):
        lines.append(f"  left the gate since the pin: {shown_ids(cmp['left_gate_ids'])}"
                     " — their notes are now demoted on purpose; the next re-pin"
                     " moves them to the report")
    rep = cmp.get("report") or {}
    if rep.get("compared"):
        lines += [
            f"\nreport questions, which never fail the gate ({rep['compared']}):",
            f"  R@{k}            : {rep['r_at_k_before']:.3f} -> {rep['r_at_k_after']:.3f}",
            f"  flipped to a hit  : {len(rep['flipped_for_ids'])} {shown_ids(rep['flipped_for_ids'])}",
            f"  flipped to a miss : {len(rep['flipped_against_ids'])} {shown_ids(rep['flipped_against_ids'])}",
        ]
    return lines


def render(result: dict, provenance: str, census: dict = None) -> str:
    lines = [
        f"corpus: {provenance}",
    ]
    # Printed every run, not only when it changes: a retired expectation is a
    # question quietly measuring less than the fixture says it does, and a
    # number that hides that is the thing this arc was written to stop.
    if census and census.get("retired"):
        lines.append(
            f"expectations: {census['checked']} live, {census['retired']} "
            f"retired (the note left the vault on purpose)")
        for path, why in sorted(census["reasons"].items()):
            lines.append(f"  retired: {path} — {why}")
    lines.append(f"scored {result['scored']} question(s) at k={result['k']}")
    lines.append(f"  R@{result['k']}              : "
                 f"{result['r_at_k']:.3f} ({result['hits']} hits)")
    if "r_at_1" in result:
        lines.append(f"  R@1 (informational): {result['r_at_1']:.3f} "
                     f"({result['hits_at_1']} first-slot hits)")
    if result.get("r_at_k_gate") is not None:
        lines.append(f"  gate questions     : {result['r_at_k_gate']:.3f} "
                     f"({result['gate_hits']} of {result['gate_scored']}) — these decide pass or fail")
    if result.get("r_at_k_report") is not None:
        lines.append(f"  report questions   : {result['r_at_k_report']:.3f} "
                     f"({result['report_hits']} of {result['report_scored']}) — answers the vault "
                     f"demotes on purpose; printed, never failing")
    for q, why in sorted((result.get("left_gate") or {}).items()):
        lines.append(f"  left the gate: {q} — {why}")
    # The interval and the resolution describe the set the verdict is read on:
    # the gate when the set is split, the whole run when it is not.
    n = result.get("gate_scored") or result["scored"]
    h = result["gate_hits"] if result.get("gate_scored") else result["hits"]
    if n:
        lo, hi = wilson_ci(h, n)
        flips = min_detectable_flips()
        # The report states its own resolution, every run, so a bar below it
        # cannot be pre-registered by someone who never saw the number.
        lines.append(f"  Wilson 95% CI      : [{lo:.3f}, {hi:.3f}] "
                     f"({(hi - lo) * 100:.1f}pp wide)")
        lines.append(f"  smallest clean gain: {flips} flips one way "
                     f"(+{flips / n:.1%}) — smaller true effects are invisible here")
    via = sorted((q, r["successor"]) for q, r in (result.get("per_question") or {}).items()
                 if r.get("successor"))
    for q, lesson in via:
        lines.append(f"  answered by a lesson: {q} via {lesson}")
    if result["avg_rank_to_first_hit"] is not None:
        lines.append(f"  rank to first hit  : {result['avg_rank_to_first_hit']:.2f}")
    if result.get("r_at_k_history") is not None:
        lines.append(f"  history questions  : {result['r_at_k_history']:.3f} "
                     f"({result['history_hits']} of {result['history_scored']})")
    if result.get("negatives_hard"):
        lines.append(
            f"  negatives (easy)   : {result['negatives_easy']}, "
            f"{result['false_positives_easy']} answered wrongly — empty banned "
            f"lists; structurally quiet")
        lines.append(
            f"  negatives (hard)   : {result['negatives_hard']}, "
            f"{result['false_positives_hard']} served their banned note — the "
            f"line a rejection floor would move")
    else:
        lines.append(f"  negatives          : {result['negatives']}, "
                     f"{result['false_positives']} answered wrongly")
    return "\n".join(lines)


def main(argv: list) -> int:
    ap = argparse.ArgumentParser(description="retrieval eval against the shipped ranker")
    ap.add_argument("--baseline", metavar="OUT", help="score and write the result here")
    ap.add_argument("--compare", metavar="BASELINE", help="score and compare against this")
    ap.add_argument("--verify-determinism", action="store_true",
                    help="run twice and assert the two runs agree")
    ap.add_argument("--drifted-ok", action="store_true",
                    help="compare even though the corpus moved since the "
                         "baseline was pinned; the drift is printed beside the "
                         "verdict (the standing tripwire's mode — experiments "
                         "should re-pin instead)")
    ap.add_argument("-k", type=int, default=DEFAULT_K)
    ap.add_argument("--vault", metavar="DIR",
                    help="measure a frozen snapshot: its copy of the vault "
                         "(with --index). The caller freezes the engine state "
                         "too, through AGENTM_STATE_DIR")
    ap.add_argument("--index", metavar="FILE",
                    help="measure a frozen snapshot: its copy of the index "
                         "(with --vault)")
    ap.add_argument("--search-flag", action="append", default=[], metavar="FLAG",
                    help="an extra `agentmd search` flag every query carries — "
                         "an experiment arm's stage, such as -mmr; repeatable")
    ap.add_argument("--record", action="store_true",
                    help="keep each question's returned paths and the daemon's "
                         "own answer in the result, and every call's wall time")
    args = ap.parse_args(argv)

    global SNAPSHOT_INDEX
    if bool(args.vault) != bool(args.index):
        print("eval-retrieval-shipped: --vault and --index name one snapshot "
              "and come together", file=sys.stderr)
        return 2
    SEARCH_EXTRA[:] = list(args.search_flag)
    if args.index:
        SNAPSHOT_INDEX = Path(args.index)
        SEARCH_EXTRA[:0] = ["-vault", args.vault, "-index", args.index]

    binary = daemon_binary()
    try:
        provenance = require_warm_embedder(binary)
        entries = load_gold()
        census = check_expectations(entries)
        check_canary(binary)
    except Setup as exc:
        print(f"eval-retrieval-shipped: {exc}", file=sys.stderr)
        return 2
    except Control as exc:
        print(f"\nINSTRUMENT CONTROL FIRED: {exc}", file=sys.stderr)
        return 4

    try:
        first = score(binary, entries, args.k, record=args.record)
    except Setup as exc:
        print(f"eval-retrieval-shipped: {exc}", file=sys.stderr)
        return 2
    except Control as exc:
        print(f"\nINSTRUMENT CONTROL FIRED: {exc}", file=sys.stderr)
        return 4

    print(render(first, provenance, census))

    if args.verify_determinism:
        second = score(binary, entries, args.k, record=args.record)
        differing = [q for q in first["per_question"]
                     if first["per_question"][q] != second["per_question"].get(q)]
        if differing:
            print(f"\nNOT DETERMINISTIC: {len(differing)} question(s) differ between "
                  f"two consecutive runs: {differing[:8]}\n"
                  f"Every conclusion from this harness assumes a fixed input gives a "
                  f"fixed answer. It does not.", file=sys.stderr)
            return 1
        print(f"\ndeterministic: two consecutive runs agree on all "
              f"{len(first['per_question'])} question(s)")

    try:
        fingerprint = (corpus_fingerprint(binary)
                       if args.baseline or args.compare else None)
    except Setup as exc:
        print(f"eval-retrieval-shipped: {exc}", file=sys.stderr)
        return 2

    if args.baseline:
        pinned = dict(first)
        pinned["corpus"] = {**fingerprint, "pinned": date.today().isoformat()}
        Path(args.baseline).write_text(json.dumps(pinned, indent=2, sort_keys=True) + "\n",
                                       encoding="utf-8")
        print(f"\nbaseline written to {args.baseline} "
              f"(corpus: {pinned['corpus']['documents']} documents)")

    if args.compare:
        baseline = json.loads(Path(args.compare).read_text(encoding="utf-8"))
        try:
            drift = check_comparable(baseline, fingerprint, args.drifted_ok)
        except Refused as exc:
            print(f"\nCOMPARISON REFUSED: {exc}", file=sys.stderr)
            return 3
        if drift:
            print(f"\n{drift}")
        cmp = compare(baseline, first)
        for line in comparison_lines(cmp, args.k):
            print(line)
        if cmp["regressed"]:
            print("\nREGRESSION: more questions got worse than better, and the flip "
                  "count is unlikely under chance. The bar is not met.", file=sys.stderr)
            return 1
        if cmp["improved"]:
            print("\nIMPROVEMENT: more questions got better than worse, and the "
                  "flip count is unlikely under chance. Worth re-pinning.")
        else:
            print("\nno significant regression")

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
