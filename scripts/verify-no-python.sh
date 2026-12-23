#!/usr/bin/env bash
# verify-no-python.sh — count the times a release install, its hooks, its settings
# and its update start Python.
#
# Task 214's bar: a newcomer whose only python3 is Apple's stub runs the
# one-liner and gets working memory. This builds two releases and this
# platform's daemon from the working tree, serves them on 127.0.0.1, and in an
# empty scratch HOME, with a stand-in `claude` and `agy`:
#
#   1. installs the first with `install.sh --release`, piped;
#   2. names a scratch vault with `agentmd config`;
#   3. runs every command in the installed Claude Code hooks.json and in the
#      Antigravity plugin's, against that vault, each with its host's payload;
#   4. moves to the second with `agentm-update`.
#
# Throughout, `python3` and `python` on PATH are a stub that logs each call.
#
# Usage:  bash scripts/verify-no-python.sh [--strict]
#
#   (default)  report-only: the stub logs each call and then runs the real
#              interpreter, so every step completes and every later call is
#              counted too. Prints the calls by phase, then the census line;
#              exits 0 whatever it finds, including when it cannot run (no Go,
#              a build that fails).
#   --strict   the bar: the stub exits 127, as Apple's stub does on a Mac with
#              no developer tools. Exits 1 when any call is logged, or when any
#              step or hook did not do its work, so an empty log can never mean
#              that nothing ran.
#
# Python run by this script itself (building the package, serving it, reading
# hooks.json) is the test's, not the product's, and is never counted. A call
# that names an interpreter by absolute path (/opt/homebrew/bin/python3) would
# not be seen; for the hooks, both plugin builders refuse a command that is not
# exactly `agentmd hook <name>`.
set -uo pipefail

STRICT=0
for a in "$@"; do
  case "$a" in
    --strict) STRICT=1 ;;
    -h|--help) awk 'NR==1{next} /^#/{sub(/^# ?/,""); print; next} {exit}' "$0"; exit 0 ;;
    *) echo "verify-no-python: unknown argument: $a" >&2; exit 2 ;;
  esac
done

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REAL_PY="$(command -v python3 || true)"

# Report-only never fails the battery: it says why it could not count.
not_run() {
  echo "census: not run ($1)"
  if [[ "$STRICT" == 1 ]]; then exit 1; fi
  exit 0
}
[[ -n "$REAL_PY" ]] || not_run "the test needs a python3 of its own to build and serve the package"
command -v go >/dev/null 2>&1 || not_run "go is not installed"

# Checked on its own: `cd ""` stays where it is, and this folder is removed at the end.
MADE="$(mktemp -d "${TMPDIR:-/tmp}/agentm-no-python.XXXXXX")" || not_run "no scratch folder could be made"
ROOT="$(cd "$MADE" && pwd -P)" || not_run "the scratch folder could not be opened"
SERVER_PID=""
cleanup() {
  if [[ -n "$SERVER_PID" ]]; then kill "$SERVER_PID" 2>/dev/null; wait "$SERVER_PID" 2>/dev/null; fi
  rm -rf "$ROOT"
}
trap cleanup EXIT

HOME_DIR="$ROOT/home"
VAULT="$ROOT/vault"
PROJECT="$ROOT/project"
TOOLS="$ROOT/tools"
SITE="$ROOT/site"
LOG="$ROOT/python-calls.log"
FIRST=0.0.1
SECOND=0.0.2
mkdir -p "$HOME_DIR/.gemini" "$VAULT/agent/memory" "$VAULT/standards" "$PROJECT/.harness" "$TOOLS" "$ROOT/tmp" "$SITE/latest"
: > "$LOG"

# ── two releases, built from this tree ──────────────────────────────────────
for v in "$FIRST" "$SECOND"; do
  "$REAL_PY" "$REPO/scripts/build_release.py" --version "$v" --out "$SITE/download/v$v" --allow-dirty >"$ROOT/build.log" 2>&1 \
    || not_run "the package did not build: $(tail -1 "$ROOT/build.log")"
  bash "$REPO/scripts/build-daemon-release.sh" --version "$v" --out "$SITE/download/v$v" \
    --targets "$(go env GOOS)/$(go env GOARCH)" >>"$ROOT/build.log" 2>&1 \
    || not_run "the daemon did not build: $(tail -1 "$ROOT/build.log")"
done
latest_is() { rm -f "$SITE/latest/download"; ln -s "$SITE/download/v$1" "$SITE/latest/download"; }
latest_is "$FIRST"

PORT="$("$REAL_PY" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')"
"$REAL_PY" -m http.server --bind 127.0.0.1 --directory "$SITE" "$PORT" >/dev/null 2>&1 &
SERVER_PID=$!
for _ in $(seq 1 50); do
  curl -fsS -o /dev/null "http://127.0.0.1:$PORT/latest/download/SHA256SUMS.txt" 2>/dev/null && break
  sleep 0.1
done

# ── the stubs ───────────────────────────────────────────────────────────────
# One log line per call: the phase, a tab, then the arguments with any tab or
# newline in them (a `python3 -c` script) flattened to spaces.
for name in python3 python; do
  if [[ "$STRICT" == 1 ]]; then
    tail_line="echo '$name: not available (verify-no-python stub)' >&2; exit 127"
  else
    tail_line="exec '$REAL_PY' \"\$@\""
  fi
  cat > "$TOOLS/$name" <<STUB
#!/bin/sh
{ printf '%s\t%s' "\${CENSUS_PHASE:-unknown}" "$name"; printf ' %s' "\$@" | tr '\t\n' '  '; printf '\n'; } >> '$LOG'
$tail_line
STUB
done
# The two agents, as far as an install asks them: a plugin is there once installed.
cat > "$TOOLS/claude" <<'STUB'
#!/bin/sh
at="$HOME/.claude-plugins"
case "$*" in
  "plugin list --json") if [ -f "$at" ]; then echo '[{"id":"agentm@agentm","scope":"user","enabled":true}]'; else echo '[]'; fi ;;
  "plugin install agentm@agentm") : > "$at" ;;
  "plugin marketplace "*|"plugin update "*|"mcp "*) ;;
  *) exit 98 ;;
esac
STUB
cat > "$TOOLS/agy" <<'STUB'
#!/bin/sh
case "$*" in
  "plugin install "*) [ -f "$3/hooks.json" ] && echo "$3" > "$HOME/.agy-plugin" ;;
  "plugin list --json") echo '[]' ;;
  "mcp "*) ;;
  *) exit 98 ;;
esac
STUB
# launchd, systemd and crontab do not follow HOME: stand-ins that know no job
# keep the scratch install away from this machine's own memory daemon.
printf '#!/bin/sh\nexit 113\n' > "$TOOLS/launchctl-none"
printf '#!/bin/sh\necho "no crontab" >&2\nexit 1\n' > "$TOOLS/crontab-none"
chmod +x "$TOOLS"/*

# A clean environment: nothing of this machine's agentm leaks in.
run_env() {
  env -i HOME="$HOME_DIR" USER="${USER:-agentm}" LANG=C TERM=dumb TMPDIR="$ROOT/tmp" \
    PATH="$TOOLS:/usr/bin:/bin:/usr/sbin:/sbin" \
    PYTHONDONTWRITEBYTECODE=1 \
    AGENTM_LAUNCHCTL="$TOOLS/launchctl-none" AGENTM_CRONTAB="$TOOLS/crontab-none" \
    AGENTM_SERVICE_MANAGER=none AGENTM_RELEASES_URL="http://127.0.0.1:$PORT" \
    GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 \
    "$@"
}

FAILED=()
CURRENT="$HOME_DIR/.local/share/agentm/current"
BIN="$HOME_DIR/.local/bin"
release_is() { [[ "$(head -1 "$CURRENT/VERSION" 2>/dev/null)" == "$1" ]]; }

# ── the hooks ───────────────────────────────────────────────────────────────
# run_hook HOST EVENT NAME COMMAND [NAME=VALUE]: one command, as its host runs it.
run_hook() {
  local host="$1" event="$2" name="$3" command="$4" switch="${5:-CENSUS_SWITCH=none}"
  local log="$ROOT/hook-$1-$3-$switch.log" want=0 rc payload
  local forbidden="git -C $VAULT worktree add x"
  if [[ "$host" == claude ]]; then
    local tool=Write; [[ "$event" == PreToolUse ]] && tool=Bash
    [[ "$name" == vault-worktree-guard ]] && want=2
    payload="$(printf '{"hook_event_name": "%s", "session_id": "00000000-0000-0000-0000-000000000001", "cwd": "%s", "transcript_path": "%s", "source": "startup", "trigger": "manual", "prompt": "what is the protocol for widget alignment?", "tool_name": "%s", "tool_input": {"file_path": "%s", "command": "%s"}}' \
      "$event" "$PROJECT" "$TRANSCRIPT" "$tool" "$NOTE" "$forbidden")"
    (cd "$PROJECT" && printf '%s' "$payload" | run_env CENSUS_PHASE="hook:$host $name" "$switch" \
      CLAUDE_PLUGIN_ROOT="$CURRENT/claude/agentm" bash -c "$command") >"$log" 2>&1
    rc=$?
  else
    local call='"name": "write_to_file", "args": {"TargetFile": "'"$NOTE"'"}'
    [[ "$event" == PreToolUse ]] && call='"name": "run_command", "args": {"CommandLine": "'"$forbidden"'"}'
    payload="$(printf '{"conversationId": "conv-1", "workspacePaths": ["%s"], "transcriptPath": "%s", "modelName": "auto", "lastUserInput": "what is the protocol for widget alignment?", "toolCall": {%s}}' \
      "$PROJECT" "$TRANSCRIPT" "$call")"
    (cd "$CURRENT/antigravity/agentm" && printf '%s' "$payload" | run_env CENSUS_PHASE="hook:$host $name" "$switch" \
      sh -c "$command") >"$log" 2>&1
    rc=$?
  fi
  if [[ "$rc" != "$want" ]]; then FAILED+=("$host's hook $name: exit $rc, want $want"); fi
}

# ── 1. the install ──────────────────────────────────────────────────────────
if ! (cd "$PROJECT" && run_env CENSUS_PHASE=install bash -s -- --release < "$REPO/install.sh") >"$ROOT/install.log" 2>&1; then
  FAILED+=("install: $(tail -1 "$ROOT/install.log")")
elif ! release_is "$FIRST"; then
  FAILED+=("install: $FIRST is not the installed release")
else
  [[ -f "$HOME_DIR/.claude-plugins" ]] || FAILED+=("install: Claude Code was given no plugin")
  [[ -f "$HOME_DIR/.agy-plugin" ]] || FAILED+=("install: Antigravity was given no plugin")

  # ── 2. the settings ───────────────────────────────────────────────────────
  # A vault of its own, seeded with one always-load note, and a project that
  # keeps its plan beside itself, so each hook gets as far as its work.
  printf -- '---\ntitle: canary\nkind: reference\ntags: [always-load]\n---\n\nALWAYS-LOAD-CANARY\n' > "$VAULT/standards/canary.md"
  run_env git -c init.defaultBranch=main init -q "$VAULT"
  printf '{"vault_project": "nopython"}\n' > "$PROJECT/.harness/project.json"
  printf 'local\n' > "$PROJECT/.harness/.project-mode"
  printf '# Plan: fixture\n' > "$PROJECT/.harness/PLAN.md"
  printf '2026-01-01 started\n' > "$PROJECT/.harness/progress.md"
  TRANSCRIPT="$ROOT/session.jsonl"
  printf '%s\n%s\n' '{"type": "user", "message": {"role": "user", "content": "Always check the gap before a release."}}' \
    '{"type": "assistant", "message": {"role": "assistant", "content": "noted"}}' > "$TRANSCRIPT"
  NOTE="$HOME_DIR/.claude/projects/x/memory/n.md"
  mkdir -p "$(dirname "$NOTE")"
  printf 'x\n' > "$NOTE"
  {
    run_env CENSUS_PHASE=config "$BIN/agentmd" config --vault-path "$VAULT" \
      && run_env CENSUS_PHASE=config "$BIN/agentmd" config --set memory_root=agent \
      && [[ "$(run_env CENSUS_PHASE=config "$BIN/agentmd" config --get vault_path)" == "$VAULT" ]]
  } >"$ROOT/config.log" 2>&1 || FAILED+=("agentmd config: the vault was not set: $(tail -1 "$ROOT/config.log")")

  # ── 3. the hooks ──────────────────────────────────────────────────────────
  # One line per registered command: host <TAB> event <TAB> name <TAB> command.
  "$REAL_PY" - "$CURRENT" > "$ROOT/hooks.tsv" 2>"$ROOT/hooks.err" <<'PY'
import json, pathlib, re, sys
current = pathlib.Path(sys.argv[1])
claude = json.loads((current / "claude/agentm/hooks/hooks.json").read_text())["hooks"]
agy = json.loads((current / "antigravity/agentm/hooks.json").read_text())
for host, events in [("claude", claude)] + [("antigravity", e) for e in agy.values()]:
    for event, groups in events.items():
        for g in groups if isinstance(groups, list) else []:  # agy's file also says whether each is enabled
            for h in g.get("hooks", [g]):
                name = re.findall(r'agentmd"?\S* hook ([\w-]+)', h["command"])
                print(host, event, name[-1] if name else "?", h["command"], sep="\t")
PY
  while IFS=$'\t' read -r host event name command <&3; do
    run_hook "$host" "$event" "$name" "$command"
    if [[ "$host $event" == "antigravity SessionStart" ]]; then
      run_hook "$host" "$event" "$name" "$command" AGENTM_AGY_RECALL=off  # as a script's own agy run sets it
    fi
  done 3< "$ROOT/hooks.tsv"
  for host in claude antigravity; do
    grep -q "^$host" "$ROOT/hooks.tsv" || FAILED+=("$host has no hooks: $(tail -1 "$ROOT/hooks.err")")
    grep -q ALWAYS-LOAD-CANARY "$ROOT/hook-$host-session-start-"*none.log 2>/dev/null \
      || FAILED+=("$host's session start did not load the vault's always-load note")
  done

  # ── 4. the update ─────────────────────────────────────────────────────────
  latest_is "$SECOND"
  if ! run_env CENSUS_PHASE=update "$BIN/agentm-update" >"$ROOT/update.log" 2>&1; then
    FAILED+=("agentm-update: $(tail -1 "$ROOT/update.log")")
  elif ! release_is "$SECOND"; then
    FAILED+=("agentm-update: $SECOND is not the installed release")
  fi
fi

# ── the census ──────────────────────────────────────────────────────────────
TOTAL="$(wc -l < "$LOG" | tr -d ' ')"
echo "Python calls by phase:"
if [[ "$TOTAL" -gt 0 ]]; then
  cut -f1 "$LOG" | sort | uniq -c | sort -rn | sed 's/^/  /'
else
  echo "  none"
fi
if [[ ${#FAILED[@]} -gt 0 ]]; then
  echo "Did not complete:"
  printf '  %s\n' "${FAILED[@]}"
fi
RAN=0
[[ -f "$ROOT/hooks.tsv" ]] && RAN="$(wc -l < "$ROOT/hooks.tsv" | tr -d ' ')"
echo "census: $TOTAL python calls (an install, $RAN hooks, the settings and an update)$([[ "$STRICT" == 1 ]] && echo ', strict' || echo ', report-only')"
if [[ "$STRICT" == 1 && ( "$TOTAL" -gt 0 || ${#FAILED[@]} -gt 0 ) ]]; then
  exit 1
fi
exit 0
