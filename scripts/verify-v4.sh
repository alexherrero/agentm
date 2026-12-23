#!/usr/bin/env bash
# verify-v4.sh — kernel integration check for V4 #23 auto-orchestration
# invariants: config-seed · emit-gating/atomic-state. (The idle chain retired
# with skill discovery on 2026-12-12, GH #840.)
#
# V5-5 (task 4) fracture: briefing+nudge signals → verify-orchestration-briefing.sh
# (PM-half); phase-dispatch checks → verify-phases.sh (Developer half). This file
# keeps only the kernel-owned contracts.
#
# Runs the REAL scripts against a throwaway SCRATCH vault (a mktemp dir) — it
# never reads or writes a real vault, never hits the network, never mines real
# transcripts, never dispatches a sub-agent. It asserts the deterministic
# CLI/render outputs, cleans up after itself, and prints a PASS/FAIL table.
# Complements the unit suite (`scripts/test_*.py`): those test functions in
# isolation; this tests the installed scripts wiring together via their CLIs.
#
# Usage:   bash scripts/verify-v4.sh
# Exit:    0 iff every check passes (CI / integration-test friendly).
#
# Extending: as you add a kernel signal/behavior, add a `check` that drives the
# real script against $SV and asserts the output. Keep every check scratch-isolated
# (read/write only under $SV) so the test stays hermetic and side-effect-free.

set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
S="$REPO/harness/skills/memory/scripts"   # memory skill scripts

PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || { echo "verify-v4: $PY not found" >&2; exit 2; }

# R1.8 Task 2: JSONL check-record emission (health scorecard) — no-ops
# unless --jsonl-out <path> or $HEALTH_JSONL_OUT is set.
HEALTH_SUITE="verify-v4"
HEALTH_AXIS="capability function"
source "$HERE/health/jsonl_emit.sh"
resolve_jsonl_out "$@"

PASS=0; FAIL=0
RESULTS=()
pass() { RESULTS+=("  PASS  $1"); PASS=$((PASS+1)); emit_jsonl_check "$1" 1; }
fail() { RESULTS+=("  FAIL  $1"$'\n'"          ↳ $2"); FAIL=$((FAIL+1)); emit_jsonl_check "$1" 0; }

# assert_contains <desc> <haystack> <needle>
assert_contains() {
  if printf '%s' "$2" | grep -qF -- "$3"; then pass "$1"
  else fail "$1" "expected substring: '$3'  |  got: $(printf '%s' "$2" | tr '\n' '~' | cut -c1-140)"; fi
}
# assert_not_contains <desc> <haystack> <needle>
assert_not_contains() {
  if printf '%s' "$2" | grep -qF -- "$3"; then fail "$1" "unexpected substring: '$3'"
  else pass "$1"; fi
}
# assert_equals <desc> <actual> <expected>
assert_equals() {
  if [ "$2" = "$3" ]; then pass "$1"; else fail "$1" "want '[$3]'  got '[$2]'"; fi
}

# ── scratch vault (isolated; auto-removed) ──────────────────────────────────
SV="$(mktemp -d)"
# Hermetic engine state (filing-v2 part 2a).
export AGENTM_STATE_DIR="$SV/engine-state"
mkdir -p "$AGENTM_STATE_DIR"

cleanup() { rm -rf "$SV"; }
trap cleanup EXIT
mkdir -p "$SV/home"
AGENTMD_BIN="$(bash "$HERE/find-agentmd.sh" "$SV/home")" || exit 2

echo "verify-v4: scratch vault = $SV"

# ── A. config seed + parse ──────────────────────────────────────────────────
"$PY" "$S/auto_orchestration.py" --vault-path "$SV" seed-config >/dev/null 2>&1
# Task 176: a vault with no copy yet gets the config in projects/agentm/desk/.
[ -f "$SV/projects/agentm/desk/auto-orchestration-config.md" ] \
  && pass "config: seed-config materializes the operator config" \
  || fail "config: seed-config materializes the operator config" "no file created"
CFG="$("$PY" "$S/auto_orchestration.py" --vault-path "$SV" show-config 2>/dev/null)"
assert_contains "config: show-config emits valid keys"          "$CFG" '"briefing_cooldown_hours"'
assert_contains "config: defaults parse (inbox_threshold=10)"   "$CFG" '"inbox_threshold": 10'
assert_not_contains "config: no skill-discovery key (GH #840)"  "$CFG" 'idle_chain'
assert_not_contains "config: no watchlist key (GH #840)"        "$CFG" 'watchlist'
[ ! -e "$S/orchestration_idle.py" ] \
  && pass "idle: the idle chain is gone (GH #840)" \
  || fail "idle: the idle chain is gone (GH #840)" "orchestration_idle.py is still shipped"

# ── G-seed: minimal inbox signal so emit-gating check has content ────────────
# Ten memories waiting for a judgment. Filing v2 removed the staging
# directory this used to stage into: a capture lands in its class folder
# carrying `status: unfiled`, and the pending signal is a query over that.
mkdir -p "$SV/memory/semantic"
for i in $(seq 1 10); do
  printf -- "---\nkind: reference\nstatus: unfiled\n---\n\nwaiting %s\n" "$i" > "$SV/memory/semantic/e$i.md"
done

# ── G. emit gating (shifted-guard + cooldown) + atomic state ────────────────
# (run last — these mutate the scratch STATE file)
emit() {
  printf '{"session_id": "s", "cwd": "%s"}' "$SV/home" |
    env -u MEMORY_VAULT_PATH -u AGENTM_INSTALL_PREFIX -u AGENTM_HOST HOME="$SV/home" AGENTM_HOME="$REPO" MEMORY_ROOT="$SV" \
      "$AGENTMD_BIN" hook session-start 2>/dev/null
}
EMIT1="$(emit)"
assert_contains "emit: first run emits the briefing block"      "$EMIT1" "MemoryVault — pending"
EMIT2="$(emit)"
assert_equals  "emit: second run (cooldown/unchanged) is silent" "$EMIT2" ""
[ -f "$AGENTM_STATE_DIR/auto-orchestration-state.json" ] \
  && pass "state: emit records the state file" \
  || fail "state: emit records the state file" "no file created"
TMPS="$(find "$AGENTM_STATE_DIR" -maxdepth 1 -name '*.tmp' 2>/dev/null | wc -l | tr -d ' ')"
assert_equals  "state: atomic write leaves no .tmp artifact"    "$TMPS" "0"
# The two writers share the file: Python reads back what the hook recorded.
READ="$("$PY" -c "
import sys; sys.path.insert(0, '$S')
import auto_orchestration as ao
print(ao.load_state('$SV')['last_shown'])" 2>&1)"
assert_equals  "state: auto_orchestration.py reads the hook's record" "$READ" "{'inbox': 10}"
# V5-5 [LC-2] single-writer: in Python, save_state is defined only in
# auto_orchestration.py; orchestration_phase calls ao.save_state() and never
# defines its own writer or touches the state file directly.
SW_DEFS="$(grep -l "^def save_state" "$S"/orchestration_*.py 2>/dev/null | wc -l | tr -d ' ')"
assert_equals  "state: single-writer — save_state not redefined in sibling scripts" "$SW_DEFS" "0"

# ── report ──────────────────────────────────────────────────────────────────
echo
if [ ${#RESULTS[@]} -gt 0 ]; then printf '%s\n' "${RESULTS[@]}"; fi
echo
echo "verify-v4: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
