#!/usr/bin/env bash
# verify-hook-resolution.sh — regression guard for the hook config dual-key
# read (R1.2 / agentmEngine#0).
#
# Pre-fix, the four memory hooks' `_resolve_vault_path()` only checked a bare
# `vault_path` key in `.agentm-config.json`. The real config written by
# `agentm_config.py --vault-path` stores it under the plugin-namespaced key
# `plugins.obsidian-vault.vault_path` — so a fresh config with ONLY that key
# silently failed to resolve, and every hook no-op'd without a trace. R0's fix
# made the read dual-key: `d.get("plugins.obsidian-vault.vault_path") or
# d.get("vault_path")`. This script is the permanent regression guard.
#
# Builds a scratch HOME (`$HOME` — the hooks resolve config/scripts off
# `$HOME/.claude` and compute the transcript path off raw `$HOME`, not
# `AGENTM_INSTALL_PREFIX`) with a `.agentm-config.json` carrying ONLY the
# plugin-namespaced key (the hooks find this tree through `AGENTM_HOME`, or as
# the scratch home's installed release, without a real install) and a scratch vault seeded with an
# always-load entry + a memory/reference entry. Runs the three hooks
# against it (env -u MEMORY_ROOT -u MEMORY_ROOT — the config-read path must be what
# resolves the vault, not a leaked env var) and asserts each one actually used
# the vault:
#   - recall session-start:  always-load entry appears on stdout
#   - recall prompt-submit:  a matching query surfaces the reference entry
#   - reflect-stop:          the session's episodic trace lands in the vault
#     (the hook mines nothing since task 199; the trace is what it writes)
# (Check D, the idle hook clearing retired session markers, left with that
# hook on 2026-12-12.)
#
# It also covers transcript-path resolution on both branches: the hooks read
# `transcript_path` off the payload (checks F + G), and fall back to the
# computed `~/.claude/projects/<cwd-slug>/<sid>.jsonl` when a host is too old
# to send it (checks A + C, whose payloads deliberately omit the field).
#
# The assertions below are always the POSITIVE expectations (vault resolves;
# each hook produces real, vault-derived output). Mirrors the
# VERIFY_MEMORY_FAULT convention in verify-memory-roundtrip.sh: fault mode
# doesn't swap in different expected values, it deliberately breaks the setup
# (strips the plugin-namespaced key from config entirely — no vault key of any
# kind) so the SAME assertions fail loudly, proving they have teeth. Run
# normally (no fault var), every assertion should pass on the fixed hooks; run
# under VERIFY_HOOK_RESOLUTION_FAULT=1, every VAULT-DEPENDENT assertion should
# fail — that's the fault-injection mode "detecting" what agentmEngine#0
# actually looked like (a config with the real vault key present in its real
# location, but nothing resolving because the reader hadn't been taught to look
# for it).
#
# Five assertions are vault-INDEPENDENT by construction and stay green under
# fault mode: the three retired-marker sweeps in section D, the absent-transcript skip
# in section F, and the no-marker check in section G. They assert pointer
# hygiene — that a marker is cleared or never written, or that an unresolvable
# path is reported rather than guessed around — all true whether or not a vault
# resolves. That is correct, not a gap: naming it here so a reader running fault
# mode doesn't read those PASSes as teeth that fell out.
#
# Usage:   bash scripts/verify-hook-resolution.sh
#          VERIFY_HOOK_RESOLUTION_FAULT=1 bash scripts/verify-hook-resolution.sh
# Exit:    0 iff every check passes (CI / integration-test friendly); under
#          FAULT=1 every check is EXPECTED to fail (non-zero exit proves the
#          fault-injection mode has teeth — see Verification in the plan).

set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
S="$REPO/harness/skills/memory/scripts"

PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || { echo "verify-hook-resolution: $PY not found" >&2; exit 2; }

# R1.8 Task 2: JSONL check-record emission (health scorecard) — no-ops
# unless --jsonl-out <path> or $HEALTH_JSONL_OUT is set.
HEALTH_SUITE="verify-hook-resolution"
HEALTH_AXIS="memory persist+recall"
source "$HERE/health/jsonl_emit.sh"
resolve_jsonl_out "$@"

PASS=0; FAIL=0
RESULTS=()
pass() { RESULTS+=("  PASS  $1"); PASS=$((PASS+1)); emit_jsonl_check "$1" 1; }
fail() { RESULTS+=("  FAIL  $1"$'\n'"          ↳ $2"); FAIL=$((FAIL+1)); emit_jsonl_check "$1" 0; }

assert_contains() {
  if printf '%s' "$2" | grep -qF -- "$3"; then pass "$1"
  else fail "$1" "expected substring: '$3'  |  got: $(printf '%s' "$2" | tr '\n' '~' | cut -c1-160)"; fi
}
assert_exists() {
  if [ -e "$2" ]; then pass "$1"; else fail "$1" "missing path: $2"; fi
}
assert_absent() {
  if [ -e "$2" ]; then fail "$1" "did not expect path: $2"; else pass "$1"; fi
}

# ── scratch HOME + vault (isolated; auto-removed) ───────────────────────────
SCRATCH_HOME="$(mktemp -d)"
# Engine state is machine-scoped (filing-v2 2a): without this export a
# scratch-vault run writes the REAL ~/.local/state/agentm. Hermetic by
# default; phases needing distinct state override per-invocation.
export AGENTM_STATE_DIR="$SCRATCH_HOME/engine-state"
mkdir -p "$AGENTM_STATE_DIR"

SV="$(mktemp -d)"
PROJ="$(mktemp -d)"
# Best-effort, quiet, retried once: kept from when a hook here backgrounded a
# detached job that could still be writing as the run ended.
cleanup() { rm -rf "$SCRATCH_HOME" "$SV" "$PROJ" 2>/dev/null; rm -rf "$SCRATCH_HOME" "$SV" "$PROJ" 2>/dev/null || true; }
trap cleanup EXIT
echo "verify-hook-resolution: scratch HOME=$SCRATCH_HOME vault=$SV project=$PROJ"

mkdir -p "$SCRATCH_HOME/.claude"

FAULT="${VERIFY_HOOK_RESOLUTION_FAULT:-}"

# Baseline config carries ONLY the plugin-namespaced key (the real shape
# agentm_config.py --vault-path writes). The hooks find the memory scripts
# through AGENTM_HOME=$REPO, set where each hook runs, so a fault-mode failure
# stays attributable to vault resolution, not to the scripts being missing.
# FAULT=1 strips the vault key entirely.
if [ "$FAULT" = "1" ]; then
  "$PY" -c "
import json
json.dump({}, open('$SCRATCH_HOME/.claude/.agentm-config.json', 'w'))
"
else
  "$PY" -c "
import json
json.dump({'plugins.obsidian-vault.vault_path': '$SV'},
          open('$SCRATCH_HOME/.claude/.agentm-config.json', 'w'))
"
fi

# ── seed the scratch vault ──────────────────────────────────────────────────
mkdir -p "$SV/memory/_always-load"
printf -- '---\nkind: convention\ntags: []\n---\nHOOK-RESOLUTION-CANARY: always-load entry loaded via the dual-key vault_path read.\n' \
  > "$SV/memory/_always-load/hook-resolution-canary.md"

mkdir -p "$SV/memory/reference"
printf -- '---\nkind: reference\ntags: [hook-resolution]\n---\nHOOK-RESOLUTION-CANARY reference entry: deploy runbook staging gate lives here.\n' \
  > "$SV/memory/reference/hook-resolution-canary-ref.md"

SESSION_ID="00000000-0000-0000-0000-000000000001"
# The real Claude Code slug: every character but a letter, a digit and '-'
# becomes '-', with no extra prefix.
# This line used to mirror the hooks' own (wrong) formula verbatim, so it seeded
# the transcript at whatever path the hooks looked in — self-consistent, and
# therefore green while reflection was broken in production for 57 days. It now
# encodes the convention independently; scripts/test_transcript_slug.py pins the
# formula against known-good literals so both sides cannot silently drift again.
#
# Since the hooks read `transcript_path` off the payload, this slug is the
# FALLBACK path — checks A and C below deliberately omit the field so the
# fallback is what resolves them, and checks F and G cover the payload path.
CWD_SLUG="$(printf '%s' "$PROJ" | sed 's/[^A-Za-z0-9-]/-/g')"
mkdir -p "$SCRATCH_HOME/.claude/projects/$CWD_SLUG"
TRANSCRIPT="$SCRATCH_HOME/.claude/projects/$CWD_SLUG/$SESSION_ID.jsonl"
printf '%s\n%s\n' \
  '{"type":"user","message":{"role":"user","content":"Always check the HOOK-RESOLUTION-CANARY deploy staging gate before a release."}}' \
  '{"type":"assistant","message":{"role":"assistant","content":"noted"}}' \
  > "$TRANSCRIPT"

# A second transcript at a path the slug formula can NEVER produce — it sits
# under $PROJ rather than under $SCRATCH_HOME/.claude/projects/, so a hook that
# ignored `transcript_path` and computed instead could not find it by accident.
PAYLOAD_SESSION_ID="00000000-0000-0000-0000-000000000002"
PAYLOAD_TRANSCRIPT="$PROJ/elsewhere/payload-supplied.jsonl"
mkdir -p "$PROJ/elsewhere"
cp "$TRANSCRIPT" "$PAYLOAD_TRANSCRIPT"

# A machine with agentm installed has `agentmd` on PATH, and recall asks that
# live daemon first -- which indexes the operator's real vault, never this
# scratch one, so the canary note is never found. Run the hooks with every PATH
# directory that holds an executable `agentmd` left off, so nothing here can
# reach that one, as on CI. The hooks that are `agentmd` commands run the binary
# built above, over the scratch vault's own index (same fix as agentm#1060 in
# test_agy_recall_hooks.py).
HOOK_PATH=""
_old_ifs="$IFS"; IFS=:
for _d in $PATH; do
  [ -n "$_d" ] || continue
  [ -x "$_d/agentmd" ] && continue
  HOOK_PATH="${HOOK_PATH:+$HOOK_PATH:}$_d"
done
IFS="$_old_ifs"

# Session start is in agentmd (task 214), named here by its path: the binary is
# this tree's, while HOOK_PATH keeps recall from finding the installed one. Its
# hooks find this tree as the installed release, not through AGENTM_HOME: agentmd
# will not search a configured vault from a working copy.
mkdir -p "$SCRATCH_HOME/.local/share/agentm"
ln -s "$REPO" "$SCRATCH_HOME/.local/share/agentm/current"
AGENTMD_BIN="$(bash "$HERE/find-agentmd.sh" "$SCRATCH_HOME")" || exit 2

run_agentmd_hook() {  # run_agentmd_hook <name> <stdin> — stdout only
  ( cd "$PROJ" && HOME="$SCRATCH_HOME" PATH="$HOOK_PATH" env -u AGENTM_HOME -u MEMORY_ROOT -u MEMORY_VAULT_PATH -u AGENTM_INSTALL_PREFIX \
      "$AGENTMD_BIN" hook "$1" <<<"$2" 2>/dev/null )
}

run_agentmd_hook_stderr() {  # run_agentmd_hook_stderr <name> <stdin> — stderr only
  ( cd "$PROJ" && HOME="$SCRATCH_HOME" PATH="$HOOK_PATH" env -u AGENTM_HOME -u MEMORY_ROOT -u MEMORY_VAULT_PATH -u AGENTM_INSTALL_PREFIX \
      "$AGENTMD_BIN" hook "$1" <<<"$2" 2>&1 >/dev/null )
}

# ── A. recall session-start: always-load entry on stdout ───────────────────
SS_OUT="$(run_agentmd_hook session-start \
  "{\"session_id\":\"$SESSION_ID\",\"cwd\":\"$PROJ\"}")"
assert_contains "session-start: always-load entry resolved from the scratch vault" "$SS_OUT" "HOOK-RESOLUTION-CANARY"

# ── B. recall prompt-submit: matching query surfaces the reference entry ───
# The hook searches an index and never makes one, so build the scratch vault's.
# With no vault to index (the fault mode) the assertion below is what fails.
( cd "$PROJ" && HOME="$SCRATCH_HOME" env -u AGENTM_HOME -u MEMORY_ROOT -u MEMORY_VAULT_PATH -u AGENTM_INSTALL_PREFIX \
    "$AGENTMD_BIN" reindex >/dev/null 2>&1 ) || echo "verify-hook-resolution: the scratch vault was not indexed" >&2
PS_OUT="$(RECALL_BUDGET_MS=60000 run_agentmd_hook prompt-submit \
  '{"hookEventName":"UserPromptSubmit","prompt":"what do you know about the HOOK-RESOLUTION-CANARY deploy staging gate"}')"
assert_contains "prompt-submit: reference entry resolved from the scratch vault" "$PS_OUT" "hook-resolution-canary-ref"

# ── C. reflect-stop: the session's trace lands in the scratch vault ────────
# No `transcript_path` on this payload — this is the computed-fallback branch,
# which stays live for hosts too old to send the field. The hook mines nothing
# since task 199; the trace is the vault-derived output that proves it ran.
run_agentmd_hook reflect-stop \
  "{\"session_id\":\"$SESSION_ID\",\"cwd\":\"$PROJ\"}" >/dev/null
TRACE_C="$(grep -rl "$SESSION_ID" "$SV/memory/episodic" 2>/dev/null | head -1)"
if [ -n "$TRACE_C" ]; then TRACE_C_BODY="$(cat "$TRACE_C")"; else TRACE_C_BODY=""; fi
assert_contains "reflect-stop: the session's trace lands in the vault (computed fallback)" \
  "$TRACE_C_BODY" "HOOK-RESOLUTION-CANARY"

# ── F. reflect-stop: the payload's transcript_path wins over the formula ────
# The fixture lives outside $SCRATCH_HOME/.claude/projects/ entirely, so a hook
# that computed the path instead of reading it would miss and skip. Asserted on
# the trace the payload session leaves in the vault, which only a hook that read
# that file can write.
run_agentmd_hook reflect-stop \
  "{\"session_id\":\"$PAYLOAD_SESSION_ID\",\"cwd\":\"$PROJ\",\"transcript_path\":\"$PAYLOAD_TRANSCRIPT\"}" >/dev/null
TRACE_F="$(grep -rl "$PAYLOAD_SESSION_ID" "$SV/memory/episodic" 2>/dev/null | head -1)"
assert_exists "reflect-stop: traced the payload-supplied transcript_path" "${TRACE_F:-$SV/memory/episodic/<none>}"

# A payload path that does not exist is skipped, never silently retried against
# the computed one — the whole point is to stop guessing at a path.
RS_GHOST_ERR="$(run_agentmd_hook_stderr reflect-stop \
  "{\"session_id\":\"$SESSION_ID\",\"cwd\":\"$PROJ\",\"transcript_path\":\"$PROJ/no-such-transcript.jsonl\"}")"
assert_contains "reflect-stop: absent payload transcript_path skips (no fallback guess)" \
  "$RS_GHOST_ERR" "transcript not found: $PROJ/no-such-transcript.jsonl"

# ── G. session-start: writes no marker ──────────────────────────────────────
rm -rf "$PROJ/.harness"; mkdir -p "$PROJ/.harness"
run_agentmd_hook session-start \
  "{\"session_id\":\"$PAYLOAD_SESSION_ID\",\"cwd\":\"$PROJ\",\"transcript_path\":\"$PAYLOAD_TRANSCRIPT\",\"source\":\"resume\"}" >/dev/null
assert_absent "session-start: writes no session marker (retired, task 199)" \
  "$PROJ/.harness/session-id-$PAYLOAD_SESSION_ID.start"

# ── report ──────────────────────────────────────────────────────────────────
echo
if [ ${#RESULTS[@]} -gt 0 ]; then printf '%s\n' "${RESULTS[@]}"; fi
echo
echo "verify-hook-resolution: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
