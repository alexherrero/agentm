#!/usr/bin/env bash
# memory-reflect-idle — retire the old session markers.
#
# Fires on Claude Code's SessionStart event. Until task 199 it swept
# .harness/session-id-*.start markers for sessions whose Stop never fired and
# mined them retroactively. Mining moved to the night (lesson_compile.py),
# keyed by a per-session bookmark in the engine's state directory, so the
# markers retired: this hook deletes any it finds, .start and .reflected
# alike. It also launched the idle chain (skill discovery) until that retired
# on 2026-12-12 (GH #840).
#
# See hook.md in this directory for full documentation.

set -uo pipefail  # NOTE: no -e — graceful-skip pattern; hook must never block session start.

# ── Retired markers (task 199) ─────────────────────────────────────────────
# Nothing writes a session marker any more and nothing reads one, so whatever
# an earlier version left behind is deleted on sight. A marker was a pointer to
# a transcript, never the transcript, so deleting one loses nothing.
shopt -s nullglob
old_markers=(.harness/session-id-*.start .harness/session-id-*.reflected)
shopt -u nullglob
if (( ${#old_markers[@]} > 0 )); then
    rm -f "${old_markers[@]}" 2>/dev/null || true
    echo "[memory-reflect-idle] cleared ${#old_markers[@]} retired session markers" >&2
fi

exit 0
