#!/usr/bin/env bash
# gate_runner.sh — how check-all.sh runs its gates. Sourced, never run.
#
#   gate "<name>" <command...>         passes on exit 0
#   gate_count "<name>" <command...>   the same, and shows the command's last line
#   gate_tri "<name>" <command...>     exit 0 passes, exit 2 is a skip
#   gate_skip "<name>" "<reason>"      recorded as skipped, nothing is run
#   side_by_side                       the gates after this run at the same time
#   in_turn                            waits for them; the gates after run one by one
#   gate_report                        waits, prints the table; fails if a gate did
#
# Each gate writes to a log of its own, and the table lists them in the order
# they were declared, whichever finished first. A gate belongs between
# side_by_side and in_turn when it only reads, its own temporary folder aside:
# two gates that write one file would race.

GATE_LOGS="$(mktemp -d)"
GATE_JOBS="${GATE_JOBS:-8}"   # how many run at once
GATE_COUNT=0
GATE_TOGETHER=""

_gate() {
  local kind="$1" name="$2"; shift 2
  GATE_COUNT=$((GATE_COUNT+1))
  local at="$GATE_LOGS/$GATE_COUNT"
  printf '%s\n' "$kind" >"$at.kind"; printf '%s\n' "$name" >"$at.name"
  printf '  … %s\n' "$name" >&2
  if [ -n "$GATE_TOGETHER" ]; then
    while [ "$(jobs -rp | wc -l)" -ge "$GATE_JOBS" ]; do sleep 0.1; done
    { "$@" >"$at.log" 2>&1 </dev/null; echo $? >"$at.rc"; } &
  else
    "$@" >"$at.log" 2>&1; echo $? >"$at.rc"
  fi
}

gate()       { _gate plain "$@"; }
gate_count() { _gate count "$@"; }
gate_tri()   { _gate tri "$@"; }

gate_skip() {
  GATE_COUNT=$((GATE_COUNT+1))
  printf 'skip\n' >"$GATE_LOGS/$GATE_COUNT.kind"
  printf '%s\n' "$1 — $2" >"$GATE_LOGS/$GATE_COUNT.name"
}

side_by_side() { GATE_TOGETHER=1; }
in_turn()      { wait; GATE_TOGETHER=""; }

gate_report() {
  in_turn
  local n=0 at kind name rc pass=0 fail=0
  echo
  while [ "$n" -lt "$GATE_COUNT" ]; do
    n=$((n+1)); at="$GATE_LOGS/$n"; kind="$(cat "$at.kind")"; name="$(cat "$at.name")"
    if [ "$kind" = skip ]; then echo "  SKIP  $name"; continue; fi
    # No exit code means the gate never finished, which is not a pass.
    rc="$(cat "$at.rc" 2>/dev/null)"; rc="${rc:-none}"
    if [ "$rc" = 0 ]; then
      echo "  PASS  $name"; pass=$((pass+1))
      [ "$kind" != count ] || echo "          | $(tail -1 "$at.log")"
    elif [ "$kind" = tri ] && [ "$rc" = 2 ]; then
      echo "  SKIP  $name"; tail -4 "$at.log" | sed 's/^/          | /'
    else
      echo "  FAIL  $name"; fail=$((fail+1))
      [ "$rc" != none ] || echo "          | it ended without an exit code"
      tail -8 "$at.log" | sed 's/^/          | /'
    fi
  done
  echo
  echo "check-all: $pass passed, $fail failed"
  [ "$fail" -eq 0 ]
}
