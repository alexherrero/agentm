#!/usr/bin/env bash
# memory-recall-prompt-submit — inject query-relevant MemoryVault entries on prompt submit.
#
# Fires on Claude Code's UserPromptSubmit event. Receives the user's prompt
# (and other session metadata) as JSON on stdin; passes it through to
# recall.py's prompt-submit subcommand, which calls the recall engine for
# top-K relevant entries and emits them on stdout for context injection.
# Transparency line on stderr. Hard 300ms time budget; degraded-graceful
# on overrun.
#
# See hook.md in this directory for full documentation.

set -uo pipefail  # NOTE: no -e — graceful-skip pattern; hook must never block the user prompt.

# Find agentm the one way every hook does (../lib/locate-agentm.sh): AGENTM_HOME,
# the installed release, then, until task 211, the recorded clone. Not found is
# a quiet skip; an AGENTM_HOME that names no agentm tree is an error the host
# shows without blocking.
_lib="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)/../lib"
AGENTM_ROOT="$(bash "$_lib/locate-agentm.sh")" || { [[ $? -eq 2 ]] && exit 1; exit 0; }

RECALL_PY="$AGENTM_ROOT/harness/skills/memory/scripts/recall.py"
if [[ ! -f "$RECALL_PY" ]]; then
    exit 0
fi

# Resolve MEMORY_ROOT from .agentm-config.json if not in env (Claude Code
# doesn't inject it into hook envs). See memory-recall-session-start.sh for
# rationale + bug history.
_resolve_vault_path() {
    if [[ -n "${MEMORY_ROOT:-}" ]]; then
        printf '%s\n' "$MEMORY_ROOT"; return 0
    fi
    if [[ -n "${MEMORY_VAULT_PATH:-}" ]]; then
        printf '%s\n' "$MEMORY_VAULT_PATH"; return 0
    fi
    local cfg="${AGENTM_INSTALL_PREFIX:-$HOME/.claude}/.agentm-config.json"
    if [[ -f "$cfg" ]] && command -v python3 >/dev/null 2>&1; then
        local v
        v="$(python3 -c '
import json, os, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(0)
root = d.get("plugins.obsidian-vault.vault_path") or d.get("vault_path") or ""
rel = d.get("plugins.obsidian-vault.memory_root")
rel = rel.strip().replace(chr(92), "/") if isinstance(rel, str) else ""
if rel.startswith("/") or ":" in rel:
    rel = ""
parts = [s for s in rel.split("/") if s]
if root and parts and ".." not in parts:
    root = os.path.join(root, *parts)
print(root)
' "$cfg" 2>/dev/null || true)"
        if [[ -n "$v" ]]; then printf '%s\n' "$v"; return 0; fi
    fi
    return 1
}
_resolved_vault="$(_resolve_vault_path 2>/dev/null)" || _resolved_vault=""
if [[ -n "$_resolved_vault" ]]; then
    # The memory root, under its one name (operator ruling 2026-09-11).
    # MEMORY_VAULT_PATH is the deprecated alias with the same meaning, exported
    # alongside for one release because readers outside this repo (crickets'
    # installed plugins) still know only that name.
    export MEMORY_ROOT="$_resolved_vault"
    export MEMORY_VAULT_PATH="$_resolved_vault"
fi
unset _resolved_vault

# Require python3 — exit 0 if missing.
if ! command -v python3 >/dev/null 2>&1; then
    exit 0
fi

# Resolve the interpreter that runs the memory scripts. See
# memory-recall-session-start.sh for the rationale + bug history.
_resolve_agentm_python() {
    local lib
    lib="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)/../lib/resolve-python.sh"
    if [[ -r "$lib" ]]; then
        local resolved
        resolved="$(bash "$lib" 2>/dev/null || true)"
        if [[ -n "$resolved" ]]; then printf '%s\n' "$resolved"; return 0; fi
    fi
    printf '%s\n' "python3"
}
AGENTM_PY="$(_resolve_agentm_python)"

# Pipe stdin (the UserPromptSubmit JSON payload) through to recall.py.
# recall.py handles MEMORY_ROOT resolution, JSON parsing, prompt
# extraction, recall engine query (lands in task 3), dedup, output, and
# the 300ms time budget internally.
exec "$AGENTM_PY" "$RECALL_PY" prompt-submit
