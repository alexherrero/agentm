"""harness-deprecation: file — the old side of a frozen remap: the label sets name the retired layout.

Where the notes the V6 eval label sets name have moved to.

`fixtures/v6-eval/edge-fixture-v0.json` and `query-set-v0.json` are hash-pinned
(see that folder's README: a correction is a new hashed version, never an edit
to v0), so they keep the paths they were written with. The vault has moved
those notes since -- `_harness/` was retired, designs went to `completed/designs/`
or `designs/`, decisions to `completed/` -- and the two evals correct each path
here, at score time, the same way `eval_v6_retrieval` already corrects its
archived plans. Each target was checked to exist on 2026-12-17 and to be the same
note (same relative name under the moved folder; the two plan archives are the
task plans that replaced them).

Keys and values are vault-root-relative. A note that no longer exists anywhere is
not listed, and the evals then report it missing instead of passing silently.
"""
from __future__ import annotations

_UP = "../"

VAULT_ROOT_MOVES: dict[str, str] = {
    "projects/agentm/_harness/archive/designs/persona-tier/design-doc.md":
        "projects/agentm/designs/persona-tier/design-doc.md",
    "projects/agentm/_harness/archive/designs/v4-device-wide/05-state-migration.md":
        "projects/agentm/completed/designs/v4-device-wide/05-state-migration.md",
    "projects/agentm/_harness/archive/designs/v5-2-obsidian-vault/design-doc.md":
        "projects/agentm/completed/designs/v5-2-obsidian-vault/design-doc.md",
    "projects/agentm/_harness/archive/designs/v5-3-storage-cutover/design-doc.md":
        "projects/agentm/completed/designs/v5-3-storage-cutover/design-doc.md",
    "projects/agentm/_harness/archive/designs/v5-6-narrative-shed/design-doc.md":
        "projects/agentm/completed/designs/v5-6-narrative-shed/design-doc.md",
    "projects/agentm/_harness/archive/designs/v5-6-seam-devaulting/design-doc.md":
        "projects/agentm/completed/designs/v5-6-seam-devaulting/design-doc.md",
    "projects/agentm/_harness/archive/designs/v5-7-config-model/design-doc.md":
        "projects/agentm/completed/designs/v5-7-config-model/design-doc.md",
    "projects/agentm/_harness/archive/designs/v5-8-capability-discovery/design-doc.md":
        "projects/agentm/completed/designs/v5-8-capability-discovery/design-doc.md",
    "projects/agentm/_harness/archive/designs/v5-acceleration-plan.md":
        "projects/agentm/completed/designs/v5-acceleration-plan.md",
    "projects/agentm/_harness/archive/roadmap-finish/PLAN.archive.20260705-r3-uplift-scoring.md":
        "projects/agentm/completed/tasks/077-r3-uplift-scoring/plan.md",
    "projects/agentm/_harness/archive/wave-e/PLAN.archive.20260707-wave-e-v6-index.md":
        "projects/agentm/completed/tasks/090-wave-e-v6-index/plan.md",
    "projects/agentm/_harness/designs/architecture-governance/LOCK-SWEEP-PLAN.md":
        "projects/agentm/completed/designs/architecture-governance/LOCK-SWEEP-PLAN.md",
    "projects/agentm/_harness/designs/roadmap-research-2026-06/R01-retrieval-and-knowledge-graph.md":
        "projects/agentm/research/roadmap-research-2026-06/R01-retrieval-and-knowledge-graph.md",
    "projects/agentm/_harness/designs/roadmap-research-2026-06/R09-pkm-and-content-shapes.md":
        "projects/agentm/research/roadmap-research-2026-06/R09-pkm-and-content-shapes.md",
    "projects/agentm/_harness/designs/roadmap-research-2026-06/_index.md":
        "projects/agentm/research/roadmap-research-2026-06/_index.md",
    "projects/agentm/_harness/designs/token-efficiency-46/design-doc.md":
        "projects/agentm/completed/designs/token-efficiency-46/design-doc.md",
    "projects/agentm/_harness/designs/v5-1-storage-seam/design-doc.md":
        "projects/agentm/designs/v5-1-storage-seam/design-doc.md",
    "projects/agentm/_harness/designs/v5-10-coordinator-team/design-doc.md":
        "projects/agentm/completed/designs/v5-10-coordinator-team/design-doc.md",
    "projects/agentm/_harness/designs/v5-11-pm-chief-of-staff/design-doc.md":
        "projects/agentm/completed/designs/v5-11-pm-chief-of-staff/design-doc.md",
    "projects/agentm/_harness/designs/v5-3-storage-cutover/design-doc.md":
        "projects/agentm/completed/designs/v5-3-storage-cutover/design-doc.md",
    "projects/agentm/_harness/designs/v5-5-orchestration-split/design-doc.md":
        "projects/agentm/completed/designs/v5-5-orchestration-split/design-doc.md",
    "projects/agentm/_harness/designs/v5-9-mcp-server/design-doc.md":
        "projects/agentm/completed/designs/v5-9-mcp-server/design-doc.md",
    "projects/agentm/_harness/designs/v5-acceleration-plan.md":
        "projects/agentm/completed/designs/v5-acceleration-plan.md",
    "projects/agentm/_harness/designs/v6-25-external-thinking-audit/FABLE-PRE-VERDICT.md":
        "projects/agentm/completed/designs/v6-25-external-thinking-audit/FABLE-PRE-VERDICT.md",
    "projects/agentm/_harness/designs/v6-25-external-thinking-audit/_dispatch.md":
        "projects/agentm/completed/designs/v6-25-external-thinking-audit/_dispatch.md",
    "projects/agentm/_harness/designs/v6-25-external-thinking-audit/design-doc.md":
        "projects/agentm/completed/designs/v6-25-external-thinking-audit/design-doc.md",
    "projects/agentm/_harness/designs/vault-backing/_index.md":
        "projects/agentm/designs/vault-backing/_index.md",
    "projects/agentm/_harness/designs/vault-backing/vault-drive.md":
        "projects/agentm/completed/designs/vault-backing/vault-drive.md",
    "projects/agentm/_harness/designs/vault-backing/vault-git.md":
        "projects/agentm/completed/designs/vault-backing/vault-git.md",
    "projects/agentm/_harness/designs/vault-backing/vault-obsidian.md":
        "projects/agentm/completed/designs/vault-backing/vault-obsidian.md",
    "projects/agentm/decisions/autonomous-write-contract.md":
        "projects/agentm/completed/autonomous-write-contract.md",
    "projects/agentm/decisions/llm-wiki-v2-design-cautions.md":
        "projects/agentm/completed/llm-wiki-v2-design-cautions.md",
    "projects/agentm/decisions/memory-os-architecture-scan.md":
        "projects/agentm/completed/memory-os-architecture-scan.md",
    "projects/agentm/decisions/research-dream-mode-design.md":
        "projects/agentm/completed/research-dream-mode-design.md",
    "projects/agentm/decisions/research-friday-capture-paths.md":
        "projects/agentm/completed/research-friday-capture-paths.md",
    "projects/agentm/decisions/research-loop-engineering-autonomy.md":
        "projects/agentm/completed/research-loop-engineering-autonomy.md",
    "projects/agentm/decisions/research-mcp-memory-server.md":
        "projects/agentm/completed/research-mcp-memory-server.md",
    "projects/agentm/decisions/research-memory-eval-benchmarks.md":
        "projects/agentm/completed/research-memory-eval-benchmarks.md",
    "projects/agentm/decisions/research-multi-developer-vault.md":
        "projects/agentm/completed/research-multi-developer-vault.md",
    "projects/agentm/decisions/research-token-efficiency-novel.md":
        "projects/agentm/completed/research-token-efficiency-novel.md",
    "projects/agentm/decisions/research-v6-graph-lifecycle.md":
        "projects/agentm/completed/research-v6-graph-lifecycle.md",
    "projects/agentm/decisions/research-v6-retrieval-stack.md":
        "projects/agentm/completed/research-v6-retrieval-stack.md",
    "projects/agentm/decisions/research-v7-sidecar-framework.md":
        "projects/agentm/completed/research-v7-sidecar-framework.md"
}


def repoint(path: str) -> str:
    """The memory-root-relative path of the note a label names, today.

    `path` is as the label set spells it: vault-root-relative, or with a leading
    `../` already. The vault-root `projects/` space sits beside the memory root,
    so a note there is reached by climbing out (`../projects/...`), which is the
    spelling recall keys it by too."""
    bare = path[len(_UP):] if path.startswith(_UP) else path
    bare = VAULT_ROOT_MOVES.get(bare, bare)
    return (_UP + bare) if bare.startswith("projects/") else (path if not path.startswith(_UP) else bare)
