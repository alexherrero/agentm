#!/bin/sh
# locate-agentm.sh — print the agentm tree that runtime code should use.
#
# THE ONE LOOKUP (task 209). Every hook, skill and job finds agentm through this
# file or one of its two twins, locate-agentm.ps1 and locate_agentm.py, which
# apply the same rule and are held to the same cases by
# scripts/test_locate_agentm.py.
#
#   1. $AGENTM_HOME, when set. A value that is not an agentm tree is an error
#      (exit 2), never a fall-through: a session asked to run a working copy
#      must not quietly run the installed one.
#   2. ~/.local/share/agentm/current, the installed release.
#   3. Until task 211 only: the clone this machine was installed from, as
#      `source_clones.agentm` or the directory of `installer_source` in the
#      install config.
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

# ── until task 211: the clone the installer recorded ─────────────────────────
cfg="${AGENTM_INSTALL_PREFIX:-${HOME:-}/.claude}/.agentm-config.json"
[ -f "$cfg" ] || exit 1
command -v python3 >/dev/null 2>&1 || exit 1
clone="$(python3 -c '
import json, os, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    roots = [(d.get("source_clones") or {}).get("agentm"),
             os.path.dirname(d.get("installer_source") or "")]
except Exception:
    sys.exit(0)
for r in roots:
    r = os.path.expanduser(r.strip()) if isinstance(r, str) else ""
    if r and os.path.isfile(os.path.join(r, "scripts", "harness_memory.py")):
        print(r.rstrip("/"))
        break
' "$cfg" 2>/dev/null || true)"
[ -n "$clone" ] || exit 1
printf '%s\n' "$clone"
