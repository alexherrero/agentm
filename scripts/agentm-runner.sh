#!/usr/bin/env bash
# agentm-runner.sh — the runner's host-agnostic entry point (agentm-runner.md).
#
# Every trigger (Antigravity Scheduled Tasks, OS cron/launchd,
# or an on-demand call) invokes this same script; only the trigger differs.
# Runs from scripts/ as cwd so `runner.cli`'s sibling-module import of
# `vault_lock` (scripts/vault_lock.py) resolves via sys.path.
set -euo pipefail
# Resolved physically, so a run stays on one release when `current` is flipped
# under it.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(cd "$HERE/.." && pwd -P)"
# The runner is agentm: with AGENTM_HOME unset it runs its own tree, which is
# the one its trigger named (`current` on an installed machine). AGENTM_HOME
# overrides that the way it does everywhere (harness/hooks/lib/locate-agentm.sh),
# and one that names no agentm tree is an error.
if [[ -n "${AGENTM_HOME:-}" ]]; then
    _asked="$(bash "$REPO_ROOT/harness/hooks/lib/locate-agentm.sh")"
    _asked="$(cd "$_asked" && pwd -P)"
    if [[ "$_asked" != "$REPO_ROOT" ]]; then
        exec bash "$_asked/scripts/agentm-runner.sh" "$@"
    fi
fi
# The tree a job's command runs from, for a command that names an engine file
# by more than the `../harness/...` its working directory gives it.
export AGENTM_ROOT="$REPO_ROOT"
# The jobs are Python and their files are YAML. A memory install needs neither
# (task 214), so ask here, before anything is written, and say what to get. Only
# a cycle reads the YAML: `migrate`, which every update runs, must not need it.
# Asked from this folder, so a yaml.py in the caller's cannot answer.
cd "$HERE"
if ! _python="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2]); sys.exit(sys.version_info < (3, 8))' 2>/dev/null)"; then
    echo "agentm-runner: the background jobs need python3, 3.8 or newer: ${_python:+this one is }${_python:-none runs here}" >&2
    echo "agentm-runner: get it from python.org or your package manager, then run: python3 -m pip install pyyaml" >&2
    exit 1
fi
if [[ "${1:-}" == run ]] && ! python3 -c 'import yaml' 2>/dev/null; then
    echo "agentm-runner: the background jobs need PyYAML, and $(command -v python3) has none: python3 -m pip install pyyaml" >&2
    exit 1
fi
# Where the jobs and their state live is runner/home.py's to say. Neither default
# is relative to a working directory: until 2026-07 the jobs folder was, this
# script's `cd` above moved it, and every cycle ran clean with zero jobs found.
# A launchd LaunchAgent gets no shell profile and no environment beyond what
# the plist's own EnvironmentVariables block sets (PATH only, on this
# machine) -- MEMORY_ROOT is never one of them. A job manifest's own
# command (e.g. observability-digest-3day.yaml's `--vault-path
# "$MEMORY_ROOT"`) then silently expands to an empty string, which
# Path("") resolves to cwd (scripts/, per the cd above) -- inbox_digest.py's
# own is_dir() check passes on that and writes a real note into
# scripts/desk/briefs/ instead of the actual vault, exit 0, no error anywhere.
# Same category of bug as the --jobs-dir fix above (an environment-poor
# launcher's assumptions baked into a script that has to be launcher-
# agnostic) -- resolve it here via the canonical resolver rather than
# depending on the launchd plist to have set it.
#
# The resolver is memory_root(), not vault_path(): $MEMORY_ROOT names the
# agent's own tree to every consumer that reads it -- recall.py, reflect.py,
# capture.py and inbox_digest.py all join `memory/`, `_meta/` or `desk/briefs/`
# onto it -- so an export is already a memory root, which is exactly what
# memory_root()'s contract says. Exporting vault_path() here put a *vault* root
# in a variable read as a *memory* root, and after the 2026-08-10 git-transport
# cutover made those two different directories it sent every runner-launched job
# one level too high: the 2026-08-10 daily digest landed in `<vault>/desk/briefs/`
# instead of `<vault>/Agent/desk/briefs/`. The reflect/recall hooks were corrected at
# the cutover and already join the configured prefix; the runner was the last
# unpatched export. memory_root() falls back to vault_path() when the config key
# is unset, so an install whose vault root IS its memory root is unchanged.
#
# One name, one meaning (operator ruling 2026-09-11): MEMORY_ROOT is the memory
# root. MEMORY_VAULT_PATH is its deprecated alias -- read when the new name is
# unset, and exported alongside it for one release, because readers outside
# this repo (crickets' installed plugins) still know only the old name.
if [[ -z "${MEMORY_ROOT:-}" && -n "${MEMORY_VAULT_PATH:-}" ]]; then
    MEMORY_ROOT="$MEMORY_VAULT_PATH"
fi
if [[ -z "${MEMORY_ROOT:-}" ]]; then
    MEMORY_ROOT="$(python3 -c 'import harness_memory; print(harness_memory.memory_root() or "")' 2>/dev/null || true)"
fi
if [[ -n "${MEMORY_ROOT:-}" ]]; then
    export MEMORY_ROOT
    export MEMORY_VAULT_PATH="$MEMORY_ROOT"
fi

python3 -m runner.cli "$@"
_runner_exit=$?

# Commit the engine state repo, if it is one (filing-v2 part 2a). Machine
# state left the vault for $AGENTM_STATE_DIR / ~/.local/state/agentm, and its
# durability property — history — moved with it: the 2a migration initializes
# that directory as a git repository, and this is the cadence that commits it,
# beside the vault commits the daemon already makes per write. Best-effort by
# design: a machine whose state dir was never migrated (no .git) skips
# silently, and a commit failure never fails the runner — the jobs above are
# the runner's contract, this is bookkeeping.
_state_dir="${AGENTM_STATE_DIR:-$HOME/.local/state/agentm}"
if [[ -d "$_state_dir/.git" ]]; then
    if ! git -C "$_state_dir" diff --quiet HEAD 2>/dev/null \
        || [[ -n "$(git -C "$_state_dir" ls-files --others --exclude-standard 2>/dev/null | head -1)" ]]; then
        git -C "$_state_dir" add -A 2>/dev/null \
            && git -C "$_state_dir" commit -q -m "engine state: runner cadence commit" 2>/dev/null \
            || echo "agentm-runner: engine-state commit failed (non-fatal)" >&2
    fi
fi

exit "$_runner_exit"
