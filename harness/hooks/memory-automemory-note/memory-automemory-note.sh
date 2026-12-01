#!/usr/bin/env bash
# memory-automemory-note — record a Claude Code auto-memory note for tonight.
#
# A PostToolUse hook on Write, Edit and MultiEdit. When a session saves a note
# under ~/.claude/projects/<folder>/memory/, the note's path is appended to the
# lesson compile's input queue in the engine's state directory, and the night's
# compile reads it with the rest of that project's day (task 199). Nothing is
# filed from here, so a note cannot bypass the compile's daily cap.
#
# THE PRE-FILTER. This fires on every file write on the machine, so a payload
# that does not name an auto-memory folder exits before any Python starts.
#
# IT FAILS OPEN. No python3, no payload, or a script it cannot find: exit 0.

set -uo pipefail

payload="$(cat 2>/dev/null || true)"
[[ -n "$payload" ]] || exit 0
[[ "$payload" == */.claude/projects/*/memory/* ]] || exit 0

command -v python3 >/dev/null 2>&1 || exit 0

# Find agentm the one way every hook does (../lib/locate-agentm.sh): AGENTM_HOME,
# the installed release, then, until task 211, the recorded clone. Not found is
# a quiet skip; an AGENTM_HOME that names no agentm tree is an error the host
# shows without blocking.
_lib="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)/../lib"
AGENTM_ROOT="$(bash "$_lib/locate-agentm.sh")" || { [[ $? -eq 2 ]] && exit 1; exit 0; }
COMPILE_PY="$AGENTM_ROOT/harness/skills/memory/scripts/lesson_compile.py"
[[ -f "$COMPILE_PY" ]] || exit 0

printf '%s' "$payload" | PYTHONDONTWRITEBYTECODE=1 python3 "$COMPILE_PY" note-automemory >/dev/null 2>&1 || true
exit 0
