#!/usr/bin/env bash
# smoke-install-bash.sh — install agentm machine-wide into a scratch prefix and
# assert the expected tree, the installer boundary, idempotence, and that a
# re-run preserves the operator's own settings.json entries.
#
# Used by tests-linux.yml and tests-mac.yml. Invoked from repo root:
#   bash scripts/smoke-install-bash.sh
#
# Exits non-zero on first failed assertion with a diagnostic.
#
# HERMETIC BY CONSTRUCTION — a scratch HOME as well as a scratch prefix.
# $AGENTM_INSTALL_PREFIX redirects only the customizations tree; install.sh
# keys the ~/.local/bin launcher, the launchd daemon plist, and
# ~/.gemini/GEMINI.md off $HOME. Without the fake HOME this smoke test would
# rewrite the developer's real launcher and rebuild their running daemon — which
# is exactly what happened while this suite was being rewritten.
#
# An install always copies (task 211 retired the source mode that symlinked a
# detected clone), so the copy path this test checks is the only path there is.
# It once landed harness/{agents,skills,hooks} flat under the prefix instead of
# nested, invisible until CI hit it with no clone to fall back on.

set -euo pipefail

HARNESS_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRATCH="$(mktemp -d)"
trap 'rm -rf "$SCRATCH"' EXIT

PREFIX="$SCRATCH/prefix"
FAKE_HOME="$SCRATCH/home"
mkdir -p "$PREFIX" "$FAKE_HOME"
# The install builds agentmd; the scratch HOME must not make Go fetch its
# modules and compile everything again.
GOMODCACHE="$(go env GOMODCACHE)"
GOCACHE="$(go env GOCACHE)"
export GOMODCACHE GOCACHE

run_install() {
  HOME="$FAKE_HOME" CI=true AGENTM_INSTALL_PREFIX="$PREFIX" \
    bash "$HARNESS_ROOT/install.sh" --no-daemon "$@"
}

echo "==> fresh install into $PREFIX"
run_install > "$SCRATCH/install.log"

fail=0

# ── the install copied, and recorded no clone (task 211) ───────────────────
if ! grep -q '"mode": "release"' "$PREFIX/.agentm-config.json"; then
  echo "FAIL: .agentm-config.json mode is not 'release'" >&2
  fail=1
fi
if grep -qE '"(source_clones|installer_source)"' "$PREFIX/.agentm-config.json"; then
  echo "FAIL: .agentm-config.json records a clone (source_clones or installer_source)" >&2
  fail=1
fi

# ── expected files: the machine-wide tree ───────────────────────────────────
expected=(
  .agentm-config.json
  settings.json
  skills/doctor/SKILL.md
  skills/memory/SKILL.md
  skills/console/SKILL.md
  hooks/harness-context-session-start/hook.md
  hooks/memory-recall-prompt-submit/hook.md
  bin/agentmd
  hooks/memory-recall-session-start/hook.md
  hooks/memory-reflect-stop/hook.md
  hooks/verify-dispatch/hook.md
  hooks/compaction-marker/hook.md
  hooks/compaction-reanchor/hook.md
  hooks/project-brief-session-start/hook.md
  hooks/vault-worktree-guard/hook.md
  hooks/read-only-sessions/hook.md
  hooks/memory-automemory-note/hook.md
)
for p in "${expected[@]}"; do
  if [[ ! -e "$PREFIX/$p" ]]; then
    echo "MISSING: $p" >&2
    fail=1
  fi
done

# A hook that agentmd runs keeps no script (task 214).
for name in memory-recall-session-start memory-recall-prompt-submit harness-context-session-start \
    compaction-marker compaction-reanchor project-brief-session-start \
    vault-worktree-guard verify-dispatch memory-reflect-stop memory-automemory-note read-only-sessions; do
  for ext in sh ps1; do
    if [[ -e "$PREFIX/hooks/$name/$name.$ext" ]]; then
      echo "FAIL: $name still installs its .$ext" >&2
      fail=1
    fi
  done
done

# agentm-update is the released package's; an install from a working copy
# writes no launcher that would re-run it (task 211).
if [[ -e "$FAKE_HOME/.local/bin/agentm-update" ]]; then
  echo "FAIL: \$HOME/.local/bin/agentm-update was written by an install from a working copy" >&2
  fail=1
fi

# ── installer boundary: this repo's own tooling must NOT leak ───────────────
leaks=(
  .github/workflows/tests-linux.yml
  .github/workflows/tests-mac.yml
  .github/workflows/tests-windows.yml
  scripts/smoke-install-bash.sh
  scripts/smoke-install-pwsh.ps1
  scripts/check-parity.sh
  scripts/validate-adapters.py
  scripts/check-references.py
  scripts/check-syntax.sh
  scripts/check-syntax.ps1
  scripts/check-integrity-bash.sh
  scripts/check-integrity-pwsh.ps1
  wiki/Home.md
)
for p in "${leaks[@]}"; do
  if [[ -e "$PREFIX/$p" ]]; then
    echo "LEAK: $p should not be in the install prefix (installer boundary)" >&2
    fail=1
  fi
done

# ── the per-project install is really gone ──────────────────────────────────
# Every one of these was produced by the retired --scope project path. Finding
# any of them means a project-scope code path survived the collapse.
retired_project_artifacts=(
  .harness/PLAN.md
  .harness/features.json
  .harness/progress.md
  .harness/init.sh
  .harness/.version
  .harness/verify.sh
  .harness/hooks/precompact.sh
  .harness/hooks/session-start-compact.sh
  .harness/scripts/cross-review.sh
  .claude/settings.json
  .agents/rules/harness.md
  .gemini/settings.json
  AGENTS.md
  CLAUDE.md
  .github/workflows/wiki-sync.yml
)
for p in "${retired_project_artifacts[@]}"; do
  for root in "$PREFIX" "$FAKE_HOME"; do
    if [[ -e "$root/$p" ]]; then
      echo "PROJECT-SCOPE LEAK: $root/$p — the per-project install is retired" >&2
      fail=1
    fi
  done
done

# ── V5 dev-loop slim: phase commands + review sub-agents must NOT install ────
# These moved to the crickets development-lifecycle / code-review plugins.
slimmed=(
  commands/plan.md
  commands/work.md
  commands/review.md
  commands/release.md
  commands/setup.md
  commands/bugfix.md
  agents/explorer.md
  agents/adversarial-reviewer.md
  agents/adversarial-reviewer-cross.md
  skills/explorer/SKILL.md
)
for p in "${slimmed[@]}"; do
  if [[ -e "$PREFIX/$p" ]]; then
    echo "SLIM-LEAK: $p should NOT install after the V5 dev-loop slim" >&2
    fail=1
  fi
done

# ── settings.json: valid JSON, all hook events stored as arrays ─────────────
python3 - "$PREFIX/settings.json" <<'PY' || fail=1
import json, sys
s = json.load(open(sys.argv[1]))
assert 'hooks' in s, 'hooks key missing'
for k, v in s['hooks'].items():
    assert isinstance(v, list), f'{k} is not array (got {type(v).__name__})'
    assert len(v) >= 1, f'{k} is empty'
    assert 'matcher' in v[0], f'{k}[0] missing matcher'
    assert 'hooks' in v[0] and isinstance(v[0]['hooks'], list), f'{k}[0].hooks missing/non-array'
print(f'    settings.json OK ({len(s["hooks"])} events)')
PY

# ── every installed hook's fragment actually merged (the V4 #39 path) ───────
# Installing hook dirs is not enough: each hook's settings-fragment-bash.json
# must be merged into <prefix>/settings.json, absolutized to the installed
# script. Dropping the dirs without merging is the bug class V4 #39 fixed, and
# it is silent — the hooks simply never fire.
python3 - "$PREFIX/settings.json" <<'PY' || fail=1
import json, os, sys
path = sys.argv[1]
s = json.load(open(path))
commands = [
    h.get("command", "")
    for entries in s.get("hooks", {}).values()
    for entry in entries
    for h in entry.get("hooks", [])
]
binary = os.path.join(os.path.dirname(path), "bin", "agentmd")
moved = ("session-start", "prompt-submit", "harness-context", "compaction-marker", "compaction-reanchor", "project-brief",
         "vault-worktree-guard", "verify-dispatch", "reflect-stop", "automemory-note", "read-only-sessions")
missing = [h for h in moved if commands.count(f"{binary} hook {h}") != (3 if h == "read-only-sessions" else 1)]  # that one is there for three events
if missing:
    print(f"FAIL: settings.json has no merged fragment for: {missing}", file=sys.stderr)
    sys.exit(1)
print(f"    settings.json: all {len(moved)} hook fragments merged")
PY

if [[ $fail -ne 0 ]]; then
  echo "FAIL: expected-files / boundary / settings.json assertions failed" >&2
  exit 1
fi

# ── post-install integrity ──────────────────────────────────────────────────
echo "==> post-install integrity"
bash "$HARNESS_ROOT/scripts/check-integrity-bash.sh" "$PREFIX"

# ── a re-run is idempotent, and preserves what the operator owns ────────────
# The retired --update flag used to carry this contract for cp_user files. The
# machine-wide equivalent is settings.json: a refresh must merge without
# duplicating its own entries and without dropping entries the operator added
# by hand. Same intent, current contract.
echo "==> re-run is idempotent + preserves operator-authored settings"
python3 - "$PREFIX/settings.json" <<'PY'
import json, sys
path = sys.argv[1]
s = json.load(open(path))
s.setdefault("hooks", {}).setdefault("Stop", []).append({
    "matcher": ".*",
    "hooks": [{"type": "command", "command": "bash /operator/authored/marker.sh"}],
})
json.dump(s, open(path, "w"), indent=2)
PY

BEFORE_COMMANDS="$(python3 -c "
import json,sys
s=json.load(open('$PREFIX/settings.json'))
print(sum(len(e.get('hooks',[])) for v in s.get('hooks',{}).values() for e in v))
")"

# An install from before the hook moved into agentmd: its script, and the entry
# that ran it. The refresh takes both out, or the hook would run twice.
OLD_HOOK="$PREFIX/hooks/memory-recall-session-start/memory-recall-session-start"
printf 'exit 0\n' > "$OLD_HOOK.sh"
printf 'exit 0\n' > "$OLD_HOOK.ps1"
python3 - "$PREFIX/settings.json" "$OLD_HOOK.sh" <<'PY'
import json, sys
path, script = sys.argv[1:]
s = json.load(open(path))
s["hooks"]["SessionStart"].append({"matcher": ".*", "hooks": [{"type": "command", "command": f"bash {script}", "timeout": 5}]})
json.dump(s, open(path, "w"), indent=2)
PY

run_install > "$SCRATCH/rerun.log"
if [[ -e "$OLD_HOOK.sh" || -e "$OLD_HOOK.ps1" ]] || grep -q "memory-recall-session-start\.sh" "$PREFIX/settings.json"; then
  echo "FAIL: a refresh left the old session-start script or its settings.json entry" >&2
  exit 1
fi

python3 - "$PREFIX/settings.json" "$BEFORE_COMMANDS" <<'PY' || exit 1
import json, sys
s = json.load(open(sys.argv[1]))
before = int(sys.argv[2])
commands = [
    h.get("command", "")
    for entries in s.get("hooks", {}).values()
    for entry in entries
    for h in entry.get("hooks", [])
]
if not any("/operator/authored/marker.sh" in c for c in commands):
    print("FAIL: re-run dropped an operator-authored settings.json hook", file=sys.stderr)
    sys.exit(1)
if len(commands) != before:
    print(
        f"FAIL: re-run changed the hook count {before} -> {len(commands)} "
        "(a refresh must not duplicate its own entries)",
        file=sys.stderr,
    )
    sys.exit(1)
print(f"    re-run idempotent ({len(commands)} hook commands, operator entry intact)")
PY

# ── --local-state: first-class repo-local (vault-less) mode ─────────────────
# Hardening I #44 task 4. Proves the entry point end to end: the flag writes
# state_mode:local to .agentm-config.json (the on-host config; DC-8), and a
# subsequent state write lands repo-local with NO vault configured. This is the
# state-mode axis, which is orthogonal to install scope and survives it intact.
echo "==> --local-state writes state_mode:local + state lands repo-local"
LOCAL_PREFIX="$SCRATCH/local-prefix"
LOCAL_PROJECT="$SCRATCH/local-project"
mkdir -p "$LOCAL_PREFIX" "$LOCAL_PROJECT/.harness"

HOME="$FAKE_HOME" CI=true AGENTM_INSTALL_PREFIX="$LOCAL_PREFIX" \
  bash "$HARNESS_ROOT/install.sh" --no-daemon --local-state > "$SCRATCH/local.log"

python3 - "$LOCAL_PREFIX/.agentm-config.json" <<'PY' || exit 1
import json, sys
c = json.load(open(sys.argv[1]))
assert c.get("state_mode") == "local", f"state_mode not 'local': {c.get('state_mode')!r}"
print("    state_mode:local OK")
PY

printf '{"vault_project": "smokedemo"}\n' > "$LOCAL_PROJECT/.harness/project.json"
# A project with no vault keeps its plan pair in the repo's .harness/: the
# resolver names it there, and a progress append lands there.
PAIR="$(env -u MEMORY_ROOT -u MEMORY_VAULT_PATH AGENTM_INSTALL_PREFIX="$LOCAL_PREFIX" \
  python3 "$HARNESS_ROOT/scripts/harness_memory.py" resolve-active-plan \
  --project-root "$LOCAL_PROJECT")"
if [[ "${PAIR%%$'\t'*}" != "$LOCAL_PROJECT/.harness/PLAN.md" ]]; then
  echo "FAIL: --local-state resolve-active-plan did not name .harness/PLAN.md: got '$PAIR'" >&2
  exit 1
fi
printf '# smoke log\n' > "$LOCAL_PROJECT/.harness/progress.md"
echo "appended" | env -u MEMORY_ROOT -u MEMORY_VAULT_PATH AGENTM_INSTALL_PREFIX="$LOCAL_PREFIX" \
  python3 "$HARNESS_ROOT/scripts/harness_memory.py" append-progress \
  --project-root "$LOCAL_PROJECT" > /dev/null
GOT="$(cat "$LOCAL_PROJECT/.harness/progress.md")"
if [[ "$GOT" != $'# smoke log\nappended' ]]; then
  echo "FAIL: --local-state append-progress round-trip mismatch: got '$GOT'" >&2
  exit 1
fi
echo "    repo-local resolve + append round-trip OK"

# ── retired flags fail loudly rather than being ignored ─────────────────────
echo "==> retired flags are rejected"
for flag in --scope --update --hooks; do
  if HOME="$FAKE_HOME" CI=true AGENTM_INSTALL_PREFIX="$PREFIX" \
       bash "$HARNESS_ROOT/install.sh" "$flag" >/dev/null 2>&1; then
    echo "FAIL: $flag was accepted — retired flags must fail, not no-op" >&2
    exit 1
  fi
done
if HOME="$FAKE_HOME" CI=true AGENTM_INSTALL_PREFIX="$PREFIX" \
     bash "$HARNESS_ROOT/install.sh" "$SCRATCH/some-project" >/dev/null 2>&1; then
  echo "FAIL: a positional target was accepted — there is no target any more" >&2
  exit 1
fi
echo "    --scope / --update / --hooks / positional target all rejected"

# ── agy + claude get the memory daemon and the recall hooks, only when used ──
# Stand-in `agy`, `claude`, and `curl` on PATH: nothing real is touched, and
# the logs show exactly what the installer asked each host to do. Also verifies
# AGENTM_INSTALL_PREFIX suppresses host-wide MCP/plugin registrations. Last in
# the file because it creates $FAKE_HOME/.gemini and writes $FAKE_HOME/.claude.
echo "==> host MCP + agy recall hooks — skipped under AGENTM_INSTALL_PREFIX, wired otherwise"
SHIM="$SCRATCH/shim"
mkdir -p "$SHIM"
cat > "$SHIM/agy" <<'SH'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$AGY_LOG"
if [[ "${1:-}" == "plugin" && "${2:-}" == "install" ]]; then
  n=$(( $(ls "$AGY_PLUGIN_COPIES" 2>/dev/null | wc -l) + 1 ))
  cp -R "$3" "$AGY_PLUGIN_COPIES/$n"
fi
SH
cat > "$SHIM/claude" <<'SH'
#!/usr/bin/env bash
if [[ "${1:-}" == "mcp" && "${2:-}" == "get" ]]; then
  [[ -s "$CLAUDE_MCP_STATE" ]] && cat "$CLAUDE_MCP_STATE" && exit 0
  exit 1
fi
printf '%s\n' "$*" >> "$CLAUDE_LOG"
if [[ "${1:-}" == "mcp" && "${2:-}" == "add" ]]; then
  printf '%s\n' "$*" > "$CLAUDE_MCP_STATE"
fi
SH
cat > "$SHIM/curl" <<'SH'
#!/usr/bin/env bash
exit "${FAKE_CURL_EXIT:-0}"
SH
chmod +x "$SHIM/agy" "$SHIM/claude" "$SHIM/curl"
export AGY_LOG="$SCRATCH/agy.log"
export CLAUDE_LOG="$SCRATCH/claude.log"
export CLAUDE_MCP_STATE="$SCRATCH/claude-mcp.state"
export AGY_PLUGIN_COPIES="$SCRATCH/agy-plugin-copies"
mkdir -p "$AGY_PLUGIN_COPIES"
: > "$AGY_LOG"
: > "$CLAUDE_LOG"
: > "$CLAUDE_MCP_STATE"

run_install_default_prefix() {
  HOME="$FAKE_HOME" CI=true bash "$HARNESS_ROOT/install.sh" --no-daemon "$@"
}

# 0. Custom AGENTM_INSTALL_PREFIX skips both claude and agy registrations even
#    when ~/.gemini exists and /health answers.
mkdir -p "$FAKE_HOME/.gemini"
PATH="$SHIM:$PATH" run_install >/dev/null 2>&1
if [[ -s "$AGY_LOG" || -s "$CLAUDE_LOG" ]]; then
  echo "FAIL: custom AGENTM_INSTALL_PREFIX mutated host registrations (agy: $(cat "$AGY_LOG"); claude: $(cat "$CLAUDE_LOG"))" >&2
  exit 1
fi
rm -rf "$FAKE_HOME/.gemini"

# 1. No ~/.gemini: agy is never called; unhealthy daemon skips claude mcp add too.
FAKE_CURL_EXIT=22 PATH="$SHIM:$PATH" run_install_default_prefix >/dev/null 2>&1
if [[ -s "$AGY_LOG" || -s "$CLAUDE_LOG" ]]; then
  echo "FAIL: host registered without ~/.gemini or /health (agy: $(cat "$AGY_LOG"); claude: $(cat "$CLAUDE_LOG"))" >&2
  exit 1
fi

# 2. ~/.gemini exists but no daemon answers: registering the daemon would leave a
#    dead server in agy/claude, so no MCP server is added. Recall hooks still install.
mkdir -p "$FAKE_HOME/.gemini"
FAKE_CURL_EXIT=22 PATH="$SHIM:$PATH" run_install_default_prefix >/dev/null 2>&1
if grep -q '^mcp ' "$AGY_LOG" || [[ -s "$CLAUDE_LOG" ]]; then
  echo "FAIL: host registered daemon although none answers: agy=$(cat "$AGY_LOG") claude=$(cat "$CLAUDE_LOG")" >&2
  exit 1
fi
if [[ "$(grep -c '^plugin install ' "$AGY_LOG")" -ne 1 ]]; then
  echo "FAIL: expected one 'plugin install' without a daemon, agy was asked:" >&2
  cat "$AGY_LOG" >&2
  exit 1
fi
: > "$AGY_LOG"
: > "$CLAUDE_LOG"
rm -rf "$AGY_PLUGIN_COPIES" && mkdir -p "$AGY_PLUGIN_COPIES"

# 3. Both true: agy updated each run; claude added once at user scope and skipped
#    idempotently on the second run when `claude mcp get agentmemory` matches.
PATH="$SHIM:$PATH" run_install_default_prefix >/dev/null 2>&1
PATH="$SHIM:$PATH" run_install_default_prefix >/dev/null 2>&1
want='mcp add agentmemory http://127.0.0.1:7821/mcp'
if [[ "$(grep -cFx "$want" "$AGY_LOG")" -ne 2 ]]; then
  echo "FAIL: expected '$want' twice (once per install), agy was asked:" >&2
  cat "$AGY_LOG" >&2
  exit 1
fi
want_claude='mcp add --scope user --transport http agentmemory http://127.0.0.1:7821/mcp'
if [[ "$(grep -cFx "$want_claude" "$CLAUDE_LOG")" -ne 1 ]]; then
  echo "FAIL: expected '$want_claude' once (idempotent on second run), claude was asked:" >&2
  cat "$CLAUDE_LOG" >&2
  exit 1
fi
echo "    AGENTM_INSTALL_PREFIX skips hosts; claude user-scope MCP + agy wired idempotently"

# 4. The recall hooks: installed once per install, from a plugin that is the one
#    the generator writes — named agentm, carrying the declared hooks on agy's
#    events, each handler running agentmd, no program file of its own, and
#    nothing that is Claude Code's alone.
if [[ "$(grep -c '^plugin install ' "$AGY_LOG")" -ne 2 ]]; then
  echo "FAIL: expected one 'plugin install' per install (two), agy was asked:" >&2
  cat "$AGY_LOG" >&2
  exit 1
fi
PLUGIN="$AGY_PLUGIN_COPIES/1"
python3 - "$PLUGIN" "$FAKE_HOME/.claude" <<'PY'
import json, sys
from pathlib import Path
plugin, prefix = Path(sys.argv[1]), sys.argv[2]
manifest = json.loads((plugin / "plugin.json").read_text())
assert manifest["name"] == "agentm", manifest
hooks = json.loads((plugin / "hooks.json").read_text())
want = {
    "memory-recall-session-start": "SessionStart",
    "project-brief-session-start": "SessionStart",
    "memory-recall-prompt-submit": "PreInvocation",
    "vault-worktree-guard": "PreToolUse",
    "verify-dispatch": "PostToolUse",
}
moved = {"memory-recall-session-start": "session-start", "memory-recall-prompt-submit": "prompt-submit",
         "project-brief-session-start": "project-brief",
         "vault-worktree-guard": "vault-worktree-guard", "verify-dispatch": "verify-dispatch"}
assert set(hooks) == set(want), sorted(hooks)
for name, event in want.items():
    entry = hooks[name][event][0]
    handler = entry["hooks"][0] if event in ("PreToolUse", "PostToolUse") else entry
    cmd = handler["command"]
    assert "AGENTM_HOST=antigravity" in cmd, cmd
    assert cmd.endswith(f"{prefix}/bin/agentmd hook {moved[name]} --host antigravity"), cmd
    assert "python" not in cmd, cmd
assert not (plugin / "hooks").exists(), "the vendored adapter comes only with a hook that is a script"
for s in ("console", "doctor", "memory"):
    assert (plugin / "skills" / s / "SKILL.md").is_file(), s
assert (plugin / "skills" / "memory" / "references" / "SKILL.full.md").is_file()
assert not (plugin / "agents").exists(), "the plugin carries no agent since GH #840"
PY
echo "    recall hooks: the agentm plugin is installed once per install, from the installed hook scripts"

echo "==> smoke-install-bash: OK"
