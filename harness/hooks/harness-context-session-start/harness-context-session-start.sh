#!/usr/bin/env bash
# harness-context-session-start — inject the project's PLAN.md/progress.md
# paths into session context on SessionStart.
#
# ADR 0020 (amends ADR 0018 DC-1): harness state is backend-aware — on a synced
# backend a project's plans are its tasks, <vault>/projects/<slug>/tasks/<name>/,
# else device-local <project_root>/.harness/. This hook resolves the location through
# the bridge (list-plans -> state_dir) and tells the agent where, on every
# session boot, so it reads PLAN.md before plan-status questions or phase commands.
# Only fires the injection when PLAN.md or PLAN-*.md is resolved; silent no-op
# otherwise. See hook.md for full docs. V4 #39, V5-3 cutover, ADR 0020 re-vault.

set -uo pipefail   # NOTE: no -e — must never block session boot (graceful-skip).

# ── Read the SessionStart event JSON; extract cwd (DC-6: event cwd, not $PWD) ──
PAYLOAD="$(cat 2>/dev/null || true)"
command -v python3 >/dev/null 2>&1 || { echo "[harness-context] python3 unavailable — skipped" >&2; exit 0; }

EVENT_CWD=""
if [[ -n "$PAYLOAD" ]]; then
    EVENT_CWD="$(printf '%s' "$PAYLOAD" | python3 -c '
import json, sys
try:
    d = json.loads(sys.stdin.read())
except Exception:
    sys.exit(0)
print(d.get("cwd") or "")
' 2>/dev/null || true)"
fi
[[ -z "$EVENT_CWD" ]] && EVENT_CWD="$(pwd)"
if [[ ! -d "$EVENT_CWD" ]]; then
    echo "[harness-context] event cwd not a directory — skipped" >&2
    exit 0
fi

# Find agentm the one way every hook does (../lib/locate-agentm.sh): AGENTM_HOME,
# then the installed release, and nothing else. Not found is
# a quiet skip; an AGENTM_HOME that names no agentm tree is an error the host
# shows without blocking.
_lib="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)/../lib"
AGENTM_ROOT="$(bash "$_lib/locate-agentm.sh")" || {
    [[ $? -eq 2 ]] && exit 1
    echo "[harness-context] harness_memory.py resolver unavailable — skipped" >&2
    exit 0
}
RESOLVER="$AGENTM_ROOT/scripts/harness_memory.py"

# ── The opening brief owns the plan block once it is registered ─────────────────
# The opening brief (project-brief-session-start, agentm-vault plan 09) prints a
# tracker brief, or this block by running this hook with AGENTM_PLAN_BLOCK_ONLY=1.
# While it is registered this hook leaves the block to it, so the block never
# prints twice. It is registered in a settings file, or in the hooks.json of the
# plugin this hook is part of. Checked BEFORE the plan lookup below: when the
# brief owns the block, the lookup's output is never used, and it is the slowest
# thing this hook does (a Python start on every session).
BRIEF_REGISTERED=""
_hooks_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." 2>/dev/null && pwd || true)"
if [[ "${AGENTM_PLAN_BLOCK_ONLY:-}" != "1" ]]; then
    for _settings in "$HOME/.claude/settings.json" "$EVENT_CWD/.claude/settings.json" "$EVENT_CWD/.claude/settings.local.json" "$_hooks_dir/hooks.json"; do
        if [[ -f "$_settings" ]] && grep -q 'project-brief-session-start' "$_settings" 2>/dev/null; then
            BRIEF_REGISTERED=1
            break
        fi
    done
fi

# ── Time budget: _bounded SECONDS COMMAND... ───────────────────────────────────
# Run COMMAND and print its stdout, but stop it after SECONDS. gtimeout/timeout
# when installed; macOS has neither by default, so otherwise a background
# watchdog kills it. The exit status is the command's (143 when the watchdog
# killed it). The command's stdin is closed and its stderr dropped.
_bounded() {
    local secs="$1"; shift
    if command -v gtimeout >/dev/null 2>&1; then gtimeout "$secs" "$@" </dev/null 2>/dev/null; return; fi
    if command -v timeout >/dev/null 2>&1; then timeout "$secs" "$@" </dev/null 2>/dev/null; return; fi
    local out pid wd rc
    out="$(mktemp 2>/dev/null)" || { "$@" </dev/null 2>/dev/null; return; }
    "$@" >"$out" 2>/dev/null </dev/null &
    pid=$!
    ( sleep "$secs"; kill "$pid" 2>/dev/null ) >/dev/null 2>&1 &
    wd=$!
    wait "$pid" 2>/dev/null; rc=$?
    kill "$wd" 2>/dev/null; wait "$wd" 2>/dev/null
    cat "$out" 2>/dev/null; rm -f "$out"
    return $rc
}

# ── V5-5: route plan discovery through the bridge (harness_memory.py list-plans) ──
# Outputs plan file paths (one per line) + "active-binding=<slug>" when binding set.
# Routes through state_dir for V5-6 state_mode compat (no inline .harness/).
PLANS_OUT=""
if [[ -z "$BRIEF_REGISTERED" ]]; then
    PLANS_OUT="$(_bounded 0.5 python3 "$RESOLVER" list-plans --project-root "$EVENT_CWD" || true)"
fi
NAMED_PLANS=()
PLAN_PATH=""
ACTIVE_BINDING=""
if [[ -n "$PLANS_OUT" ]]; then
    while IFS= read -r _line; do
        case "$_line" in
            active-binding=*) ACTIVE_BINDING="${_line#active-binding=}" ;;
            *PLAN.md)         PLAN_PATH="$_line" ;;
            *)                [[ -n "$_line" ]] && NAMED_PLANS+=("$_line") ;;
        esac
    done <<< "$PLANS_OUT"
fi
# progress.md is the sibling of the resolved PLAN.md: co-locate it with whatever
# directory the bridge resolved PLAN_PATH into, so the singleton injection reads
# the right log (ADR 0020 — amends the V5-3 device-local hardcode). A singleton
# is only ever a repo-local plan now: on a synced backend every plan is a task.
# Fall back to the device-local path only when no singleton plan was resolved.
if [[ -n "$PLAN_PATH" ]]; then
    PROGRESS_PATH="$(dirname "$PLAN_PATH")/progress.md"
else
    PROGRESS_PATH="$EVENT_CWD/.harness/progress.md"
fi

# ── Inject: named-plan mode → singleton (DC-7, locked) → nudge/skip ────────────
# A task's plan is tasks/<slug>/plan.md in the project's vault directory
# (agentm-vault plans 09 and 15); a repo-local flat plan is PLAN-<slug>.md. Each is
# labelled by the name a reader types.
_plan_label() {
    case "$1" in
        */tasks/*/plan.md) _t="${1%/plan.md}"; printf 'tasks/%s\n' "${_t##*/}" ;;
        *) basename "$1" ;;
    esac
}

if [[ -n "$BRIEF_REGISTERED" ]]; then
    echo "[harness-context] plan block left to project-brief-session-start" >&2
elif [[ ${#NAMED_PLANS[@]} -gt 0 ]]; then
    # Named-plan mode: surface every PLAN*.md + the .harness/active-plan binding.
    {
        echo "[agentm] Project state for this repo lives in .harness/:"
        echo "Named-plan mode - this repo has more than one active plan:"
        # Unnamed singleton first (only if it exists), then named alphabetically.
        # Each plan's progress is its progress-<name>.md.
        [[ -n "$PLAN_PATH" ]] && printf '  %-22s %s\n' "PLAN.md" "$PLAN_PATH"
        # At most 25 are listed: the host replaces a hook's output over 10,000
        # characters with a preview, and a project with hundreds of task plans
        # would pass that on this list alone. The active plan is named below
        # whether or not it is listed here.
        _listed=0
        for _pf in "${NAMED_PLANS[@]}"; do
            if (( _listed >= 25 )); then
                printf '  ... and %d more (the active plan is named below)\n' $(( ${#NAMED_PLANS[@]} - 25 ))
                break
            fi
            printf '  %-22s %s\n' "$(_plan_label "$_pf")" "$_pf"
            _listed=$(( _listed + 1 ))
        done
        # Active-plan binding — resolved by list-plans from .harness/active-plan.
        # A binding whose plan file is absent in the output is dangling — surfaced, not fatal.
        if [[ -n "$ACTIVE_BINDING" ]]; then
            BOUND_PATH=""
            for _np in "${NAMED_PLANS[@]}"; do
                case "$_np" in
                    */PLAN-"$ACTIVE_BINDING".md|*/tasks/"$ACTIVE_BINDING"/plan.md) BOUND_PATH="$_np"; break ;;
                esac
            done
            if [[ -n "$BOUND_PATH" ]]; then
                echo "Active plan (.harness/active-plan -> $ACTIVE_BINDING): $BOUND_PATH"
            else
                echo "Active plan (.harness/active-plan -> $ACTIVE_BINDING): DANGLING - PLAN-$ACTIVE_BINDING.md not found, nor tasks/$ACTIVE_BINDING/plan.md; run doctor."
            fi
        fi
        echo "Read the plan you own (or the .harness/active-plan one) before /work or /release."
    }
    SLUG="$(basename "$EVENT_CWD" 2>/dev/null || echo '?')"
    echo "[harness-context] injected ${#NAMED_PLANS[@]} named plan(s) for slug=$SLUG" >&2

elif [[ -n "$PLAN_PATH" && -n "$PROGRESS_PATH" && -f "$PLAN_PATH" && -f "$PROGRESS_PATH" ]]; then
    # Singleton path — LOCKED DC-7 4-line block, byte-identical (back-compat).
    cat <<EOF
[agentm] Project state for this repo lives in .harness/:
  PLAN.md:     $PLAN_PATH
  progress.md: $PROGRESS_PATH
Read PLAN.md before answering plan-status questions or running /work or /release.
EOF
    # Transparency line on stderr. Slug = basename of project root dir.
    SLUG="$(basename "$EVENT_CWD" 2>/dev/null || echo '?')"
    echo "[harness-context] injected vault paths for slug=$SLUG" >&2
else
    # No vault PLAN/progress resolved. This may be an UNCONFIGURED project that
    # should be offered auto-detect (V4 #32). Delegate the decision to
    # project_config.py should-nudge — it gates on: cwd has .git AND not already
    # registered AND no .agentm-no-register marker AND not a harness-source
    # bypass. All nudge logic lives in testable Python; the hook only emits.
    PC="$(dirname "$RESOLVER")/project_config.py"
    if [[ -f "$PC" ]] && ( cd "$EVENT_CWD" 2>/dev/null && _bounded 0.5 python3 "$PC" should-nudge . >/dev/null ); then
        echo "[agentm] New project — I haven't configured this repo. Say 'configure this project' or run /setup --detect."
        echo "[harness-context] configure-nudge emitted for $EVENT_CWD" >&2
    else
        echo "[harness-context] non-harness cwd or vault paths unresolved — skipped" >&2
    fi
fi

# ── Observability session brief (autonomy Delivery → the workhorse line) ──────
# One VISIBLE line: the latest digest headline + how long ago the last cycle
# ran, or the deadman "no digest in N days — ladder stalled" when the digest
# ladder has gone quiet. Emitted HERE — a small-output, operator-visible hook,
# the same surface as the "[agentm] Project state" line above — rather than
# appended to the memory-recall hook's multi-KB always-load dump, which the host
# collapses into a single unread <persisted-output> blob (2026-07-17 visibility
# fix: the design's Delivery channel rests on a line that never actually
# appeared, because the only briefing lived on that invisible surface). The
# script self-resolves the vault + telemetry paths, anti-fatigues itself, and is
# graceful on every edge (missing vault, never-run ladder, GDrive stall). It
# lives next to the digest/park writers whose delivered notes it reads.
# The opening brief asking for the plan block alone gets nothing more.
[[ "${AGENTM_PLAN_BLOCK_ONLY:-}" == "1" ]] && exit 0

SESSION_BRIEF="$(dirname "$RESOLVER")/health/session_brief.py"
if [[ -f "$SESSION_BRIEF" ]]; then
    _bounded 2 python3 "$SESSION_BRIEF" || true
fi

exit 0
