#!/usr/bin/env bash
# verify-orchestration-briefing.sh — integration check for the V4 #23
# orchestration-briefing push surface (the briefing's signal and its retired ones).
#
# PM-half: these checks verify orchestration_briefing.py signal-gathering and
# nudge behavior. They travel with the PM-trigger plan in crickets when that
# plan ships — until then they run on the agentm side. Extracted from
# verify-v4.sh by V5-5 task 4.
#
# Runs orchestration_briefing.py against a throwaway scratch vault — never reads
# or writes a real vault, never hits the network, never dispatches a sub-agent.
#
# Usage:   bash scripts/verify-orchestration-briefing.sh
# Exit:    0 iff every check passes (CI / integration-test friendly).

set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
S="$REPO/harness/skills/memory/scripts"

PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || { echo "verify-orchestration-briefing: $PY not found" >&2; exit 2; }

# R1.8 Task 2: JSONL check-record emission (health scorecard) — no-ops
# unless --jsonl-out <path> or $HEALTH_JSONL_OUT is set.
HEALTH_SUITE="verify-orchestration-briefing"
HEALTH_AXIS="memory freshness+experience"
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
# assert_absent <desc> <haystack> <needle>  (passes iff needle NOT present)
assert_absent() {
  if printf '%s' "$2" | grep -qF -- "$3"; then fail "$1" "did not expect '$3'"; else pass "$1"; fi
}

# ── scratch vault (isolated; auto-removed) ──────────────────────────────────
SV="$(mktemp -d)"
# Hermetic engine state (filing-v2 part 2a).
export AGENTM_STATE_DIR="$SV/engine-state"
mkdir -p "$AGENTM_STATE_DIR"
cleanup() { rm -rf "$SV"; }
trap cleanup EXIT
# Nothing reads this any more (agentm-vault part 13). It stays pointed at the
# scratch vault so that a reader of the old ledger coming back would read the
# old-shape file section D writes, and fail there, rather than read the
# operator's real Ideas.md and pass.
export IDEAS_SURFACE_PATH="$SV/Ideas.md"

# Read-only render of the briefing from the scratch vault's current state.
render() {
  "$PY" -c "
import sys; sys.path.insert(0,'$S')
import orchestration_briefing as ob, auto_orchestration as ao
from datetime import datetime, timezone
v='$SV'; cfg=ao.load_config(v)
print(ob.build_briefing(ob.gather_signals(v, cfg, datetime.now(timezone.utc)), cfg), end='')
" 2>/dev/null
}

echo "verify-orchestration-briefing: scratch vault = $SV"

# Seed config so load_config() has a valid baseline.
"$PY" "$S/auto_orchestration.py" --vault-path "$SV" seed-config >/dev/null 2>&1

# ── B. briefing signals (read-only render) ──────────────────────────────────
assert_equals  "briefing: empty vault renders nothing" "$(render)" ""

# Ten memories waiting for a judgment. Filing v2 removed the staging
# directory this used to stage into: a capture lands in its class folder
# carrying `status: unfiled`, and the pending signal is a query over that.
mkdir -p "$SV/memory/semantic"
for i in $(seq 1 10); do
  printf -- "---\nkind: reference\nstatus: unfiled\n---\n\nwaiting %s\n" "$i" > "$SV/memory/semantic/e$i.md"
done
assert_contains "briefing: inbox over threshold surfaces"       "$(render)" "10 inbox entries to sort"


# The incubator retired on 2026-11-03 (ideas are cards in personal/ideas/): a
# leftover `_idea-incubator/<slug>/` dir puts no line in the briefing.
mkdir -p "$SV/_idea-incubator/an-idea"
assert_absent   "briefing: leftover incubator dir stays silent" "$(render)" "incubator"

# ── C. the skill-discovery signals retired (GH #840) ───────────────────────
# Skill discovery retired on 2026-12-12. Leftover watchlist entries and staged
# candidates, of every shape the three signals counted, put no line in it.
mkdir -p "$SV/projects/agentm/_skill-watchlist/src" "$AGENTM_STATE_DIR/skill-discovery-cache/adapt-state/src"
printf -- '---\nstatus: pending-review\nevaluator_classification: HIGH\n---\nb\n' \
  > "$SV/projects/agentm/_skill-watchlist/src/p1.md"
printf -- '---\nstatus: promoted\npromoted_at: 2026-01-01T00:00:00+00:00\n---\nb\n' \
  > "$SV/projects/agentm/_skill-watchlist/src/stale.md"
printf '{}' > "$AGENTM_STATE_DIR/skill-discovery-cache/adapt-state/src/newpat.json"
assert_absent  "briefing: a leftover HIGH watchlist entry stays silent" "$(render)" "skill-watchlist"
assert_absent  "briefing: a leftover staged candidate stays silent"     "$(render)" "adapt"
assert_absent  "briefing: a leftover promoted entry stays silent"       "$(render)" "promoted"
assert_contains "briefing: the inbox line still surfaces beside them"   "$(render)" "10 inbox entries to sort"

# The two idea-ledger nudges retired with the hand-kept Ideas.md (agentm-vault
# part 13): the file is generated over personal/ideas/ now, and an idea is never
# garbage-collected. A ledger in the old shape, recurring and stale, must raise
# neither.
printf '## 2020-01-01: Recurring idea\nb\n## 2020-02-01: Recurring idea\nb\n## 2020-03-01: Recurring idea\nb\n' \
  > "$SV/Ideas.md"
assert_absent  "nudge: no promote-suggest from an old-shape ledger" "$(render)" "/memory promote"
assert_absent  "nudge: no idea-ledger GC from an old-shape ledger"  "$(render)" "idea-ledger"

# ── report ──────────────────────────────────────────────────────────────────
echo
if [ ${#RESULTS[@]} -gt 0 ]; then printf '%s\n' "${RESULTS[@]}"; fi
echo
echo "verify-orchestration-briefing: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
