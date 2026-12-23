#!/usr/bin/env bash
# check-all.sh — the standard local gate battery. Run before every commit.
#
# One command that runs the deterministic checks CI runs (unit tests + the
# check-* gates) plus the verify-v4 push-surface integration test. Each gate is
# independent — a failure doesn't abort the rest; the script prints a PASS/FAIL
# table and exits non-zero iff any gate failed.
#
# Usage:   bash scripts/check-all.sh
# Exit:    0 iff every gate passes.
#
# CI additionally runs the heavier smoke-install + gitleaks on every push; those
# are intentionally NOT in this fast local battery (slow / external tooling).
# Grow this battery as the project grows: add a `gate "<name>" <command...>` line.

set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
cd "$REPO"
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || { echo "check-all: $PY not found" >&2; exit 2; }

LOG="$(mktemp)"
# Set below, once the battery has a directory to build agentmd into. It is
# removed here with the log: left behind, every battery run added a directory
# holding a 22 MB binary to the temporary directory.
AGENTMD_BUILD_DIR=""
trap 'rm -f "$LOG"; [ -z "$AGENTMD_BUILD_DIR" ] || rm -rf "$AGENTMD_BUILD_DIR"' EXIT

PASS=0; FAIL=0
RESULTS=()

# gate "<name>" <command...>  — run a gate; capture output; record pass/fail.
gate() {
  local name="$1"; shift
  printf '  … %s\n' "$name" >&2
  if "$@" >"$LOG" 2>&1; then
    RESULTS+=("  PASS  $name"); PASS=$((PASS+1))
  else
    RESULTS+=("  FAIL  $name"$'\n'"$(tail -8 "$LOG" | sed 's/^/          | /')"); FAIL=$((FAIL+1))
  fi
}

# gate_skip "<name>" "<reason>"  — record a named gate as skipped (not a
# failure) when its prerequisite tool isn't on this machine. Keeps the gate
# named/countable in the printed table without forcing every machine to have
# every optional tool installed.
gate_skip() {
  RESULTS+=("  SKIP  $1 — $2")
}

# gate_count "<name>" <command...>  — a gate whose count belongs in
# the table. It passes or fails like `gate`, and on a pass it shows the
# command's last line beside the name, so today's number is read at a glance
# instead of hiding in a log nobody opens.
gate_count() {
  local name="$1"; shift
  printf '  … %s\n' "$name" >&2
  if "$@" >"$LOG" 2>&1; then
    RESULTS+=("  PASS  $name"$'\n'"          | $(tail -1 "$LOG")"); PASS=$((PASS+1))
  else
    RESULTS+=("  FAIL  $name"$'\n'"$(tail -8 "$LOG" | sed 's/^/          | /')"); FAIL=$((FAIL+1))
  fi
}

# gate_tri "<name>" <command...>  — a gate that reports its own skip.
#
# Exit 0 passes, exit 2 is a skip (recorded, never counted as a failure), and
# anything else fails. For a gate that can only measure on a machine with the
# thing it grades: the plain `gate` above has to read non-zero as failure, so a
# gate wanting to say "I could not measure" had no choice but to exit 0 and
# hope somebody read the text. That is how a skip and a pass came to share an
# exit code on the retrieval gate.
gate_tri() {
  local name="$1"; shift
  printf '  … %s\n' "$name" >&2
  "$@" >"$LOG" 2>&1
  local rc=$?
  case "$rc" in
    0) RESULTS+=("  PASS  $name"); PASS=$((PASS+1)) ;;
    2) RESULTS+=("  SKIP  $name"$'\n'"$(tail -4 "$LOG" | sed 's/^/          | /')") ;;
    *) RESULTS+=("  FAIL  $name"$'\n'"$(tail -8 "$LOG" | sed 's/^/          | /')"); FAIL=$((FAIL+1)) ;;
  esac
}

# The filing contract is parsed by the daemon and asked for over `agentmd rules`
# — one parser, in Go, so a type added to standards/storage-rules.md is live
# everywhere at once. Several Python gates below read it, so the battery builds
# the binary from THIS tree first and points them at it. Testing against whatever
# `agentmd` happens to be installed would grade the last release, not this diff.
AGENTMD_BUILD_DIR="$(mktemp -d)"
AGENTMD_BUILD="$AGENTMD_BUILD_DIR/agentmd"
if command -v go >/dev/null 2>&1 && (cd "$REPO/daemon" && go build -o "$AGENTMD_BUILD" ./cmd/agentmd) 2>/dev/null; then
  export AGENTMD="$AGENTMD_BUILD"
  echo "check-all: built agentmd from this tree for the contract-reading gates" >&2
else
  echo "check-all: go unavailable — contract-reading gates will use whatever 'agentmd' is on PATH" >&2
fi

echo "check-all: running the local gate battery…" >&2

# run_unit_suite.py = unittest discover + a fresh directory per test for every
# variable scripts/engine_state_isolation.py governs ($AGENTM_STATE_DIR,
# $XDG_CACHE_HOME, $AGENTM_RECALL_HISTORY, $AGENTM_DEVICE_LOCAL_ROOT), the same
# hermetic guard scripts/conftest.py gives pytest — without it, tests would read
# and write the machine's real ~/.local/state/agentm (filing-v2 part 2a moved
# machine state there), append to the recall ledger under
# ~/.cache/agentm/telemetry and rebuild graph snapshots under
# ~/.agentm/memory/_meta.
gate "unit tests (scripts/test_*.py)"          bash -c "cd scripts && $PY run_unit_suite.py"
gate "check-syntax (bash -n every .sh)"        bash scripts/check-syntax.sh
if command -v pwsh >/dev/null 2>&1; then
  gate "check-syntax.ps1 (PowerShell AST parse every .ps1)" pwsh -NoProfile -File scripts/check-syntax.ps1
else
  gate_skip "check-syntax.ps1 (PowerShell AST parse every .ps1)" "pwsh not on this machine (CI runs it on all 3 OS matrices)"
fi
gate "check-references"                        "$PY" scripts/check-references.py
gate "validate-adapters"                       "$PY" scripts/validate-adapters.py
gate "check-parity (adapter sets)"             bash scripts/check-parity.sh
gate "check-vendored-parity (lib + vault-lock + corpus-gate + storage-seam + hook-config + agy-adapter + plain-english)" bash scripts/check-vendored-parity.sh
gate "check-multi-plan-naming (named-plan contract)" bash scripts/check-multi-plan-naming.sh
gate "check-worktree-slug (slug == origin basename)" bash scripts/check-worktree-slug.sh
gate "check-no-auto-worktree (no agentm auto-spawn)" bash scripts/check-no-auto-worktree.sh
gate "check-one-way-imports (process-seam + LC-8 back-edges + opinion/capability resolvers, never import plugin/process code)" "$PY" scripts/check-one-way-imports.py
gate "check-storage-seam-no-path-leak (no Path crosses the seam)" "$PY" scripts/check-storage-seam-no-path-leak.py
gate "check-opinion-honesty (no orphan Opinion references)" "$PY" scripts/check-opinion-honesty.py
gate "check-personas (requires ⊆ substrate + no-always-load)" "$PY" scripts/check-personas.py
gate "check-governs-index (governs:/area: overlap + unknown-area)" "$PY" scripts/check-governs-index.py
gate "check-agent-tools (every agent states tools:; read-only grants no write tool)" "$PY" scripts/check-agent-tools.py
gate "check-no-hardcoded-vault-path (no absolute vault literals)" "$PY" scripts/check-no-hardcoded-vault-path.py
gate "check-no-clone-path (no shipped file names a development clone)" "$PY" scripts/check-no-clone-path.py
gate "check-no-title-case-roots (no literal spells a root space Title Case)" "$PY" scripts/check-no-title-case-roots.py
gate "check-no-harness-paths (no code names the retired project state directory)" "$PY" scripts/check-no-harness-paths.py
gate "check-sync-artifacts (the Drive Icon rule has one home)" "$PY" scripts/check-sync-artifacts.py
gate "check-storage-rules (the filing contract parses + the taxonomy growth rule)" "$PY" scripts/check-storage-rules.py
gate "check-payload-layout-free (the pasted payload names no folder a migration moves)" "$PY" scripts/check-payload-layout-free.py
gate "check-payload-parity (every payload copy is the template's derivation)" "$PY" scripts/check-payload-parity.py
gate "check-vocabulary-membership (--strict: any unregistered type/kind value fails; collision self-test)" "$PY" scripts/check-vocabulary-membership.py --strict
gate_tri "check-retrieval-regression (shipped ranker vs the pinned gold-set baseline)" bash scripts/check-retrieval-regression.sh
gate "check-vault-frontmatter (every note's frontmatter parses as YAML)" "$PY" scripts/check-vault-frontmatter.py
gate "check-memory-root-shape (agent/ holds its four standard children; memory/ only the classes; the standards set)" "$PY" scripts/check-memory-root-shape.py
gate "check-card-shape (class cards in the card's order: required fields, no retired field, no counter name; personal/ideas/ idea cards in their own shape)" "$PY" scripts/check-card-shape.py
gate "check-card-prompt (the inbox paste teaches the card's own shape)" "$PY" scripts/check-card-prompt.py
gate "check-memory-skill-table (the /memory table names every section the skill has)" "$PY" scripts/check-memory-skill-table.py
gate "check-class-directories (a class directory holds only cards and records)" "$PY" scripts/check-class-directories.py
gate "check-no-empty-tags (no empty tag list in the class directories)" "$PY" scripts/check-no-empty-tags.py
gate "check-root-notes (Home.md and Filing.md retired, nothing links to them, index.md holds the authority table once)" "$PY" scripts/check-root-notes.py
gate "check-index-self-description (index.md carries the payload's reading order and card guide)" "$PY" scripts/check-index-self-description.py
gate "check-always-load-budget (the packaged always-load tier stays under 40,000 tokens)" "$PY" scripts/check-always-load-budget.py
gate "check-measurement-surface (a pass that grades searching says so)" "$PY" scripts/check-measurement-surface.py
gate "check-calendar-root (the calendar root holds years, their maps and the daily-note template)" "$PY" scripts/check-calendar-root.py
gate "check-tracker-schema (every tracker in the projects space has the one schema, in its place)" "$PY" scripts/check-tracker-schema.py
gate "check-project-yaml (every project root carries project.yaml in its one schema)" "$PY" scripts/check-project-yaml.py
gate "check-memory-root-consistency (daemon spaces sit beneath memory_root)" "$PY" scripts/check-memory-root-consistency.py
gate "check-registry-hygiene (no throwaway temp path registered as a repo)" "$PY" scripts/check-registry-hygiene.py
# Graceful-skips (PASS) when no crickets checkout is reachable — it needs
# crickets' real plugin set as ground truth, and a hardcoded list would be the
# very drift it exists to catch. Same posture as check-slop.py's delegation.
gate "check-crickets-plugin-refs (no dead crickets link / stale plugin qualifier)" "$PY" scripts/check-crickets-plugin-refs.py
gate "check-no-pii (--all)"                    bash scripts/check-no-pii.sh --all
gate "check-wiki (--strict)"                   "$PY" scripts/check-wiki.py --strict
gate "check-slop (--strict)"                    "$PY" scripts/check-slop.py --strict --wiki-root wiki wiki
# Blocks on an insider word. It reads the README and every wiki page outside the
# folders wiki/wiki.json keeps for maintainers, where the word lists are too.
# Its reading warnings are counted, never blocking.
gate_count "check-insider-words (no internal vocabulary on user-facing pages)" "$PY" scripts/check-insider-words.py --strict
gate "home-from-readme (the wiki Home is the README's body)" "$PY" scripts/home-from-readme.py
gate "verify-v4 (push-surface integration)"    bash scripts/verify-v4.sh
gate "verify-orchestration-briefing (PM-half · briefing + nudge signals)" bash scripts/verify-orchestration-briefing.sh
gate "verify-hook-resolution (dual-key vault_path read, 3 hooks)" bash scripts/verify-hook-resolution.sh
gate "verify-state-routing (backend x project-mode matrix, never-demote)" bash scripts/verify-state-routing.sh
gate "verify-reflection (tri-lane routing, machine-source filter)" bash scripts/verify-reflection.sh
gate "verify-dreaming (a twin found, no note changed, the pair on the needs-review map)" bash scripts/verify-dreaming.sh
gate "check-dreaming-parity (the dreaming binary reproduces the recorded Python pass)" bash scripts/check-dreaming-parity.sh
gate "verify-declare-a-type (contract edit -> coverage falls -> the batch queue offers it -> climbs, real binary)" bash scripts/verify-declare-a-type.sh
gate "verify-auto-org-meters (connectivity + browse-surface e2e)" bash scripts/verify-auto-org-meters.sh
gate "health-score-determinism (scorecard byte-identical across two runs)" "$PY" scripts/health/health_score.py --check-determinism --path scripts/health/fixtures/sample-records.jsonl
gate "validate-audit-coverage (4 in-scope mythos-readiness blockers detectable)" bash scripts/health/validate-audit-coverage.sh
gate "run-ablation-baseline (mechanical uplift, on/off per subsystem)" bash scripts/health/run-ablation-baseline.sh
gate "verify-phases (lifecycle e2e · both modes)" bash scripts/verify-phases.sh
gate "verify-memory-roundtrip (engine e2e)"    bash scripts/verify-memory-roundtrip.sh
gate "check-kind-taxonomy (advisory, report-only — V6-15)" bash scripts/check-kind-taxonomy.sh
gate "check-daemon (Go daemon: fmt, vet, build CGO_ENABLED=0, test -count=1)" bash scripts/check-daemon.sh

echo
if [ ${#RESULTS[@]} -gt 0 ]; then printf '%s\n' "${RESULTS[@]}"; fi
echo
echo "check-all: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
