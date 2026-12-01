#!/usr/bin/env bash
# vault-verify (AgentM) — the vault's verify script: check a note when it is saved.
#
# Installed to <vault>/.harness/verify.sh by install.sh and install.ps1, and
# rewritten by every later install while this first line still says AgentM put
# it there. Delete that line to keep your own edits.
#
# The machine-wide verify-dispatch PostToolUse hook walks up from every file a
# Claude Code session writes or edits to the nearest `.harness/verify.sh`, and
# for a note in the vault that is this script. It hands the note to
# `scripts/vault_note_check.py` in the AgentM tree, which asks it the three
# vault gates' questions: does the header parse, is its type registered, and
# does a tracker hold.
#
# Silence is the default: a clean note, a file that isn't Markdown and a
# machine missing any piece below all exit 0 with nothing printed. A note with
# a problem exits 2 with the problem on stderr, which Claude Code hands back to
# the session that saved it. The save itself stands; the session fixes the
# note. Scripts, the daemon and other hosts' sessions don't pass through here;
# the nightly sweep names what they leave in the morning note.

set -uo pipefail

file="${1:-}"
[[ "$file" == *.md && -f "$file" ]] || exit 0
command -v python3 >/dev/null 2>&1 || exit 0

# The agentm tree, found by its own lookup: AGENTM_HOME's when that is set, the
# installed release's, else (until task 211) the one the source install linked.
lib="${AGENTM_HOME:-$HOME/.local/share/agentm/current}/harness/hooks/lib"
if [[ -z "${AGENTM_HOME:-}" && ! -f "$lib/locate-agentm.sh" ]]; then
    lib="${AGENTM_INSTALL_PREFIX:-$HOME/.claude}/hooks/lib"
fi
if [[ ! -f "$lib/locate-agentm.sh" ]]; then
    [[ -z "${AGENTM_HOME:-}" ]] && exit 0
    echo "agentm: AGENTM_HOME is set to $AGENTM_HOME, which is not an agentm tree" >&2
    exit 1
fi
root="$(bash "$lib/locate-agentm.sh")" || { [[ $? -eq 2 ]] && exit 1; exit 0; }
check="$root/scripts/vault_note_check.py"
[[ -f "$check" ]] || exit 0

# The interpreter the memory hooks run on, and the daemon that reads the
# filing contract: a hook's PATH is often thinner than a terminal's.
py="python3"
if [[ -r "$lib/resolve-python.sh" ]]; then
    py="$(bash "$lib/resolve-python.sh" 2>/dev/null || true)"
    [[ -n "$py" ]] || py="python3"
fi
if [[ -z "${AGENTMD:-}" && -x "$HOME/.local/bin/agentmd" ]]; then
    export AGENTMD="$HOME/.local/bin/agentmd"
fi

PYTHONDONTWRITEBYTECODE=1 exec "$py" "$check" --file "$file"
