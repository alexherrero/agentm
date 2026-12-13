#!/usr/bin/env bash
# verify-phases.sh — end-to-end phase-lifecycle integration check, run in BOTH
# state modes (vault-resident AND repo-local), proving #44's single-repo mode is
# first-class (Hardening I #45 task 5).
#
# Drives the DETERMINISTIC, non-LLM seams of a /setup → /plan → /work → /release
# lifecycle against a throwaway fixture project: project registration + the
# enablement block, recall graceful-skip, the plan placed where the resolver
# names it and read back, progress appends through the kernel (by name and by the
# worktree's binding), and the post-phase dispatch plumbing
# (post-work / post-release, dry-run). It does NOT — and cannot — run the
# agent-driven reasoning of those phases; it tests exactly the plumbing that
# regresses silently (state I/O + dispatch + where writes LAND per mode), which
# is what a single-repo-mode regression breaks.
#
# Runs the REAL `harness_memory.py` / `project_config.py` CLIs against a `mktemp`
# scratch — never a real vault, never the network, never a sub-agent dispatch.
# The whole suite runs TWICE:
#   • vault pass  — MEMORY_ROOT set; the plan is a task,
#                   <vault>/desk/projects/<slug>/tasks/NNN-<slug>/, and machine
#                   files land in the project directory's desk/
#   • local pass  — device state_mode:local, NO vault; everything lands <repo>/.harness/
# so a write that lands in the wrong place (or a vault-assumption that breaks
# without a vault) fails loudly in one of the two passes.
#
# Usage:   bash scripts/verify-phases.sh
# Exit:    0 iff every check passes (CI / integration-test friendly).
#
# Negative check (task-5 verification): VERIFY_PHASES_FAULT=drop-plan-write skips
# the plan write so the downstream round-trip assertions MUST fail — proving a
# broken state-write path is caught, not silently passed. CI runs WITHOUT the
# fault. See the `write_plan` helper.

set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
S="$REPO/harness/skills/memory/scripts"   # memory toolkit scripts (post-phase dispatch)
HM="$REPO/scripts/harness_memory.py"      # harness↔memory bridge
PC="$REPO/scripts/project_config.py"      # detect + register

PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || { echo "verify-phases: $PY not found" >&2; exit 2; }

# R1.8 Task 2: JSONL check-record emission (health scorecard) — no-ops
# unless --jsonl-out <path> or $HEALTH_JSONL_OUT is set.
HEALTH_SUITE="verify-phases"
HEALTH_AXIS="plan-adherence+drift"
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
# assert_equals <desc> <actual> <expected>
assert_equals() {
  if [ "$2" = "$3" ]; then pass "$1"; else fail "$1" "want '[$3]'  got '[$2]'"; fi
}
# assert_exists <desc> <path>
assert_exists() {
  if [ -e "$2" ]; then pass "$1"; else fail "$1" "missing path: $2"; fi
}
# assert_absent <desc> <path>  (passes iff path does NOT exist)
assert_absent() {
  if [ -e "$2" ]; then fail "$1" "did not expect path: $2"; else pass "$1"; fi
}

# ── scratch root (isolated; auto-removed) ───────────────────────────────────
SCRATCH="$(mktemp -d)"
# Hermetic engine state (filing-v2 part 2a): machine state lives at
# $AGENTM_STATE_DIR now, so the scratch run gets its own.
export AGENTM_STATE_DIR="$SCRATCH/engine-state"
mkdir -p "$AGENTM_STATE_DIR"
# Every state write takes the vault mutex, whose lock directory sits under
# $XDG_CACHE_HOME/agentm/locks, ~/.cache by default. Left there, every run of
# this gate left a hash-named directory per fixture vault in the operator's
# own cache.
export XDG_CACHE_HOME="$SCRATCH/cache"

cleanup() { rm -rf "$SCRATCH"; }
trap cleanup EXIT
echo "verify-phases: scratch root = $SCRATCH"

SLUG="phasedemo"
PLAN_BODY=$'# Plan: fixture\n\n### 1. Task one\n- **Status:** [ ]\n'

# MODE_ENV is set per-pass; the helpers below run the CLIs under it. `-u` of BOTH
# vault + prefix vars keeps each pass hermetic (no leak from the other mode or the
# caller's shell).
MODE_ENV=()
hm()  { env -u MEMORY_ROOT -u MEMORY_VAULT_PATH -u AGENTM_INSTALL_PREFIX "${MODE_ENV[@]+"${MODE_ENV[@]}"}" "$PY" "$HM" "$@"; }
pcli(){ env -u MEMORY_ROOT -u MEMORY_VAULT_PATH -u AGENTM_INSTALL_PREFIX "${MODE_ENV[@]+"${MODE_ENV[@]}"}" PYTHONPATH="$REPO/scripts" "$PY" "$PC" "$@"; }

# write_plan <path>  (content on stdin) — /plan's write at the path the resolver
# named, with the fault hook for the negative check.
write_plan() {
  if [ "${VERIFY_PHASES_FAULT:-}" = "drop-plan-write" ]; then
    cat >/dev/null   # consume stdin, write NOTHING → downstream asserts fail
    return 0
  fi
  mkdir -p "$(dirname "$1")" && cat > "$1"
}

# run_lifecycle <label> <proj_root> <machine_dir> <vault_mode:0|1> <expect_plan> <marker_name>
#   <machine_dir>  where the project's machine files land: its vault directory's
#                  desk/, or the repo-local .harness/ with no vault
#   <expect_plan>  where the resolver must place the plan named verify-lifecycle
#   <marker_name>  the name the worktree's .harness/active-plan carries for it
run_lifecycle() {
  local label="$1" proj="$2" machine="$3" vault_mode="$4" expect_plan="$5" marker="$6"

  # ── /setup seam: register the project + recall (graceful) ─────────────────
  local reg rc
  reg="$(pcli register "$proj" 2>&1)"; rc=$?
  assert_equals  "$label setup: register exits 0"                  "$rc" "0"
  assert_contains "$label setup: register emits the project type"   "$reg" '"type": "coding"'
  # The enablement block is a machine file: it lands in this mode's machine home.
  assert_exists  "$label setup: enablement block at $machine/project.json" "$machine/project.json"
  if [ -f "$machine/project.json" ]; then
    assert_contains "$label setup: project.json carries the skills block" \
      "$(cat "$machine/project.json")" '"skills"'
  fi
  # recall is invoked by every phase; with an empty/absent vault it graceful-skips.
  hm recall --phase setup --project "$SLUG" >/dev/null 2>&1
  assert_equals  "$label setup: recall graceful-skip (exit 0)"     "$?" "0"

  # ── /plan seam: resolve the plan's place, write it there, read it back ─────
  local line plan progress tracker
  line="$(hm resolve-active-plan --project-root "$proj" --plan verify-lifecycle --with-tracker 2>/dev/null)"
  plan="$(printf '%s' "$line" | cut -f1)"; progress="$(printf '%s' "$line" | cut -f2)"
  tracker="$(printf '%s' "$line" | cut -f3)"
  assert_equals  "$label plan: the plan is placed at $expect_plan" "$plan" "$expect_plan"
  assert_equals  "$label plan: its tracker sits beside it" "$(dirname "$tracker")" "$(dirname "$plan")"
  printf '%s' "$PLAN_BODY" | write_plan "$plan"
  assert_exists  "$label plan: the plan lands in this mode's home" "$expect_plan"
  local again
  again="$(hm resolve-active-plan --project-root "$proj" --plan verify-lifecycle 2>/dev/null | cut -f1)"
  assert_contains "$label plan: resolving the name again finds the written plan" \
    "$(cat "$again" 2>/dev/null)" "Task one"

  # ── /work seam: the progress log, appended through the kernel ─────────────
  if [ -n "$progress" ]; then printf '%s\n' "2026-01-01 /plan — seeded" > "$progress"; fi
  printf '%s\n' "2026-01-02 /work — task one done" | \
    hm append-progress --project-root "$proj" --plan verify-lifecycle >/dev/null 2>&1
  local prog
  prog="$(cat "$progress" 2>/dev/null)"
  assert_contains "$label work: progress append landed"        "$prog" "task one done"
  assert_contains "$label work: progress preserved prior line" "$prog" "/plan — seeded"
  # A worktree bound to the plan appends with a bare call.
  printf '%s\n' "$marker" > "$proj/.harness/active-plan"
  printf '%s\n' "2026-01-03 /work — bound append" | \
    hm append-progress --project-root "$proj" >/dev/null 2>&1
  assert_contains "$label work: a bare append follows the worktree's binding" \
    "$(cat "$progress" 2>/dev/null)" "bound append"
  rm -f "$proj/.harness/active-plan"

  # ── post-phase dispatch plumbing (dry-run, non-blocking) ──────────────────
  # vault mode → renders the real dry-run plan; local mode (no vault) → the
  # dispatcher graceful-skips (exit 0, empty) — proving it degrades cleanly.
  local pw pr
  pw="$(hm phase-dispatch post-work --project-root "$proj" --dry-run 2>/dev/null)"; rc=$?
  assert_equals  "$label work: post-work dispatch non-blocking (exit 0)" "$rc" "0"
  pr="$(hm phase-dispatch post-release --project-root "$proj" --dry-run 2>/dev/null)"; rc=$?
  assert_equals  "$label release: post-release dispatch non-blocking (exit 0)" "$rc" "0"
  if [ "$vault_mode" = "1" ]; then
    assert_contains "$label work: post-work renders a dry-run plan"  "$pw" '"status"'
    if printf '%s' "$pr" | grep -qE 'index_skills\.py|discover_skills\.py'; then
      fail "$label release: post-release runs no skill script" "the dry-run plan still names one"
    else
      pass "$label release: post-release runs no skill script"
    fi
    assert_contains "$label release: post-release renders a dry-run plan" "$pr" '"status"'
  else
    assert_equals  "$label work: post-work graceful-skips (no vault, empty)"  "$pw" ""
    assert_equals  "$label release: post-release graceful-skips (no vault)"   "$pr" ""
  fi
}

# ── PASS 1: vault-resident ───────────────────────────────────────────────────
echo "verify-phases: ── pass 1/2 — vault-resident ──"
V_VAULT="$SCRATCH/vault"; mkdir -p "$V_VAULT/desk/projects"
V_PROJ="$SCRATCH/vault-proj"; mkdir -p "$V_PROJ/.harness"
printf '{"vault_project": "%s"}\n' "$SLUG" > "$V_PROJ/.harness/project.json"
# Toolkit path lets the post-release dispatch resolve orchestration_phase.py.
# V5-3 deleted scripts/storage_vault.py (kernel built-in). Write a minimal
# plugin shim into SCRATCH; the loader adds scripts/ to sys.path before
# exec'ing so vault_backend_stub is importable from the shim.
_VP_SHIM="$SCRATCH/vault-plugin"
mkdir -p "$_VP_SHIM"
printf 'from vault_backend_stub import VaultBackend\nPROTOCOL = "vault"\n' > "$_VP_SHIM/storage_vault.py"
MODE_ENV=("MEMORY_ROOT=$V_VAULT" "HARNESS_MEMORY_TOOLKIT_PATH=$S" "OBSIDIAN_VAULT_SCRIPTS=$_VP_SHIM")
V_PROJECT_DIR="$V_VAULT/desk/projects/$SLUG"
run_lifecycle "[vault]" "$V_PROJ" "$V_PROJECT_DIR/desk" 1 \
  "$V_PROJECT_DIR/tasks/001-verify-lifecycle/plan.md" "001-verify-lifecycle"
# The vault repo_registry seam fired (cross-device index).
assert_exists "[vault] setup: repo_registry index written (the engine store, plan 05)" "$AGENTM_STATE_DIR/repos.json"
assert_absent "[vault] setup: no registry under the vault's retired _meta/" "$V_VAULT/_meta/repos.json"
# ADR 0020 + agentm-vault plan 15: a synced backend routes plan state into the
# project's own vault directory — a task, and machine files in desk/; the
# device-local .harness/ stays the thin {vault_project} pointer and must NOT
# carry the plan.
assert_absent "[vault] isolation: device-local .harness/ free of kernel plan state" \
  "$V_PROJ/.harness/PLAN-verify-lifecycle.md"
BARE_RC=0; hm resolve-active-plan --project-root "$V_PROJ" >/dev/null 2>&1 || BARE_RC=$?
assert_equals "[vault] plan: a bare call names no plan (exit 4)" "$BARE_RC" "4"

# ── PASS 2: repo-local (device state_mode:local, NO vault) ───────────────────
echo "verify-phases: ── pass 2/2 — repo-local (vault-less) ──"
L_PREFIX="$SCRATCH/prefix"; mkdir -p "$L_PREFIX"
printf '{"schema_version": 2, "mode": "release", "state_mode": "local"}\n' \
  > "$L_PREFIX/.agentm-config.json"
L_PROJ="$SCRATCH/local-proj"; mkdir -p "$L_PROJ/.harness"
printf '{"vault_project": "%s"}\n' "$SLUG" > "$L_PROJ/.harness/project.json"
MODE_ENV=("AGENTM_INSTALL_PREFIX=$L_PREFIX")
run_lifecycle "[local]" "$L_PROJ" "$L_PROJ/.harness" 0 \
  "$L_PROJ/.harness/PLAN-verify-lifecycle.md" "verify-lifecycle"


# Local mode (no vault) must not invent a vault repo_registry — neither under the
# device prefix nor the project tree (the register() guard skips it when vault is None).
assert_absent "[local] isolation: no registry under device prefix" "$L_PREFIX/_meta/repos.json"
assert_absent "[local] isolation: no registry under project tree"  "$L_PROJ/_meta/repos.json"

# ── phase-dispatch bridge: session discovery ────────────────────────────────
# post-work stages the session's new slice for the night's lesson compile
# (task 199). It finds the session in the host's transcript folder for the
# project root — never through a `.harness` marker, which retired — and plans a
# `lesson_compile.py collect`, never a `reflect.py --route`.
# Relocated from verify-v4.sh (V5-5 task 4 fracture) — Developer-half owner.
echo "verify-phases: ── bridge: session discovery ──"
SM_PROJ="$SCRATCH/sm-proj"; mkdir -p "$SM_PROJ/.harness"
SM_VAULT="$SCRATCH/sm-vault"; mkdir -p "$SM_VAULT"
SM_CLAUDE="$SCRATCH/sm-claude-projects"; mkdir -p "$SM_CLAUDE"
sm_hm() { env -u AGENTM_INSTALL_PREFIX MEMORY_ROOT="$SM_VAULT" AGENTM_CLAUDE_PROJECTS="$SM_CLAUDE" \
  HARNESS_MEMORY_TOOLKIT_PATH="$S" "$PY" "$HM" "$@"; }

PW_SM0="$(sm_hm phase-dispatch post-work --project-root "$SM_PROJ" --dry-run 2>/dev/null)"
assert_contains "bridge: post-work no transcript → no-session"      "$PW_SM0" '"status": "no-session"'
printf 'session_id: s\ntranscript: /tmp/t.jsonl\n' > "$SM_PROJ/.harness/session-id-s.start"
PW_SMM="$(sm_hm phase-dispatch post-work --project-root "$SM_PROJ" --dry-run 2>/dev/null)"
assert_contains "bridge: a retired marker names no session"         "$PW_SMM" '"status": "no-session"'
SM_FOLDER="$SM_CLAUDE/$("$PY" -c "import sys; sys.path.insert(0, '$S'); import session_binding, os; print(session_binding.host_folder_name(os.path.realpath('$SM_PROJ')))")"
mkdir -p "$SM_FOLDER"; printf '{}\n' > "$SM_FOLDER/s.jsonl"
PW_SM1="$(sm_hm phase-dispatch post-work --project-root "$SM_PROJ" --dry-run 2>/dev/null)"
assert_contains "bridge: post-work transcript → dry-run plan"       "$PW_SM1" '"status": "dry-run"'
assert_contains "bridge: post-work stages through lesson_compile"   "$PW_SM1" 'lesson_compile.py'
if printf '%s' "$PW_SM1" | grep -qF -- '--route'; then
  fail "bridge: post-work never routes" "got: $(printf '%s' "$PW_SM1" | tr '\n' '~' | cut -c1-140)"
else
  pass "bridge: post-work never routes"
fi
PR_SM="$(sm_hm phase-dispatch post-release --project-root "$SM_PROJ" --dry-run 2>/dev/null)"
assert_contains "bridge: post-release renders a dry-run plan"       "$PR_SM"  '"status"'
if printf '%s' "$PR_SM" | grep -qF 'discover_skills.py'; then
  fail "bridge: post-release runs no skill discovery" "the dry-run plan names discover_skills.py"
else
  pass "bridge: post-release runs no skill discovery"
fi

# ── crystallization staging: retired ────────────────────────────────────────
# The sibling step that staged a marker per session at post-work and
# post-release retired in agentm-vault plan 04 (52 markers, none ever
# composed; crystallize is a weekly dreaming phase and an on-request synthesis
# now, never a session's act). Narrowed to the one thing still worth proving
# end to end: a real, non-dry-run dispatch stages nothing and reports no
# crystallization key.
echo "verify-phases: ── crystallization staging (retired) ──"
CZ_PROJ="$SCRATCH/cz-proj"; mkdir -p "$CZ_PROJ/.harness"
CZ_VAULT="$SCRATCH/cz-vault"; mkdir -p "$CZ_VAULT"
cz_hm() { env -u AGENTM_INSTALL_PREFIX MEMORY_ROOT="$CZ_VAULT" AGENTM_CLAUDE_PROJECTS="$SCRATCH/cz-claude-projects" \
  HARNESS_MEMORY_TOOLKIT_PATH="$S" "$PY" "$HM" "$@"; }
CZ_R1="$(cz_hm phase-dispatch post-work --project-root "$CZ_PROJ" 2>/dev/null)"
CZ_R2="$(cz_hm phase-dispatch post-release --project-root "$CZ_PROJ" 2>/dev/null)"
# Both dispatches really ran (a status came back), so the absences below are
# not the vacuous result of a CLI that failed to start.
assert_contains "crystallize: post-work dispatch ran" "$CZ_R1" '"status"'
assert_contains "crystallize: post-release dispatch ran" "$CZ_R2" '"status"'
for CZ_R in "$CZ_R1" "$CZ_R2"; do
  if printf '%s' "$CZ_R" | grep -qF '"crystallization"'; then
    fail "crystallize: dispatch reports no crystallization key" "got: $(printf '%s' "$CZ_R" | tr '\n' '~' | cut -c1-140)"
  else
    pass "crystallize: dispatch reports no crystallization key"
  fi
done
assert_absent "crystallize: no staging directory after either dispatch" \
  "$AGENTM_STATE_DIR/crystallize-staging"

# ── report ──────────────────────────────────────────────────────────────────
echo
if [ ${#RESULTS[@]} -gt 0 ]; then printf '%s\n' "${RESULTS[@]}"; fi
echo
echo "verify-phases: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
