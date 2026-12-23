#!/bin/sh
# locate-agentm.sh — print the agentm tree that runtime code should use.
#
# THE ONE LOOKUP (task 209). Every skill, every job and crickets' plugins find
# agentm through this file or one of its two twins, locate-agentm.ps1 and
# locate_agentm.py, which apply the same rule and are held to the same cases by
# scripts/test_locate_agentm.py. A hook runs in agentmd, which has the rule in Go
# (daemon/internal/hookrt) under the same cases.
#
#   1. $AGENTM_HOME, when set. A value that is not an agentm tree is an error
#      (exit 2), never a fall-through: a session asked to run a working copy
#      must not quietly run the installed one.
#   2. ~/.local/share/agentm/current, the installed release.
#
# Nothing else: no clone is ever looked for (task 211). A developer who wants a
# working copy names it in AGENTM_HOME.
#
# A tree counts when it holds scripts/harness_memory.py.
#
# Exit 0 with the path on stdout; exit 1, silent, when agentm is not found; exit
# 2 with a message on stderr when AGENTM_HOME is set and wrong. The path is
# printed as found, not resolved, so a caller that went through `current` stays
# on `current`.

is_tree() { [ -f "$1/scripts/harness_memory.py" ]; }

if [ -n "${AGENTM_HOME:-}" ]; then
    if is_tree "$AGENTM_HOME"; then
        printf '%s\n' "${AGENTM_HOME%/}"
        exit 0
    fi
    echo "agentm: AGENTM_HOME is set to $AGENTM_HOME, which is not an agentm tree; unset it or point it at one" >&2
    exit 2
fi

current="${HOME:-}/.local/share/agentm/current"
if is_tree "$current"; then
    printf '%s\n' "$current"
    exit 0
fi
exit 1
