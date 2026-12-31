---
name: doctor
description: Verify the agentm install in this project is correctly wired up. Trigger when the user says "check my harness install", "is the harness working", "run doctor", or invokes /doctor. Default mode is structural only (no tokens, <5s) — checks that expected phase commands, sub-agents, skills, state files, and hooks are present and parseable. The --live flag adds real sub-agent dispatches and skill dry-runs to prove end-to-end wiring (a few minutes, moderate token cost). Never installs or mutates state; reports gaps and points at install.sh.
---

You are running the `doctor` skill. Full canonical spec: `harness/skills/doctor.md` in the agentm repo. The summary below is the operational version.

## Input handling

- **No argument** → default mode: structural discovery only.
- **`--live`** → default checks plus live probes (one dispatch per sub-agent, one dry-run per skill).
- **`--live --verbose`** → same as `--live` but print raw probe output on each row.

## Where agentm is

Run this once before a command below that uses `$AGENTM`. It follows the rule every hook does, as `harness/hooks/lib/locate-agentm.sh` has it: `AGENTM_HOME` when set, else the installed release, and nothing else. If `AGENTM_HOME` names a folder that isn't an agentm tree, stop and say so; don't use another copy.

```bash
AGENTM="${AGENTM_HOME:-$HOME/.local/share/agentm/current}"
```

## Host + adapter detection

`doctor` ships to all three agentm host adapters from one source — **detect which host you're in from disk first**, then run that host's structural battery. The expected NAME sets (phase commands, sub-agents, skills) are identical across hosts; only the paths and hook-applicability differ.

| Host | Detect (disk marker) | Phase commands | Sub-agents | Skills | Hooks |
|---|---|---|---|---|---|
| **Claude Code** | `.claude/agents/` or `.claude/skills/` present | `$ROOT/commands/*.md` (none harness-vendored; all crickets-provided) | `$ROOT/agents/*.md` (none of agentm's; review agents crickets-provided) | `$ROOT/skills/*/` | `$ROOT/hooks/` + `settings.json` |
| **Antigravity** | `~/.gemini/config/plugins/agentm/hooks.json` present | crickets-provided | none of agentm's (review agents crickets-provided) | `~/.gemini/config/plugins/agentm/skills/*/` | the same `hooks.json` |
| **Gemini CLI** | `.gemini/settings.json` present, no `.claude/` | crickets-provided (`.gemini/commands/*.toml` if paired) | crickets-provided (`.gemini/agents/*.md` if paired) | `.agents/skills/*/` (shared delivery) | none — skip |

- **Resolve the install prefix** before checking: `$AGENTM_INSTALL_PREFIX` → `~/.claude`. That is the only place agentm installs; use it as `$ROOT`. A `<project>/.claude/` holding `agents/`, `skills/` or `commands/` is residue from the retired per-project install (a repo's own `settings.json`, `settings.local.json`, `hooks/` and `worktrees/` are repo-scope configuration, not residue) — do not validate it, but if one exists alongside a healthy install, report `[WARN] legacy per-project tree at <project>/.claude/ — no longer used; safe to delete`.
- **An installed release (the `agentm@agentm` plugin).** When `$AGENTM` is the installed release (`~/.local/share/agentm/current`) and `claude plugin list --json` lists `agentm@agentm`, agentm's own agents, skills and hooks are the plugin's, read through `current`. Check the Required names in `$AGENTM/claude/agentm/skills/` instead of `$ROOT` (the plugin has no `agents/`), and run check 6 against the plugin (see its last row). An agentm agent, skill or hook still under `$ROOT` is a leftover of the clone install: a hook there, or a `$ROOT/settings.json` hook command naming one of the plugin's hook folders, is `[FAIL] <name> runs twice — once from the plugin, once from <path>`; a skill or agent is `[WARN] leftover <path> — agentm-update moves it to ~/.agentm/backups`. The crickets-provided rows still read `$ROOT` and Claude's plugin list.
- **Antigravity** runs agentm as a plugin that `install.sh` or `agentm-update` puts in `~/.gemini/config/plugins/agentm/`. With Claude Code there too, check both and report a block for each.
- **No hook surface on Gemini CLI** — skip the hook-wiring check (#6) and probes #6–#7 there; report them `[SKIP] no hook surface on gemini`, never FAIL.
- **None detected** — abort: `doctor: no agentm install detected (~/.claude/ or ~/.gemini/) — run install.sh /path/to/project`.

Report the detected `host:` on the output, and use the detected host's primitive paths as `$ROOT` for the checks below.

## Default-mode checks

Expected name sets:

| Surface | Required (harness-shipped) | Crickets-provided / optional (graceful-skip if absent — never FAIL) |
|---|---|---|
| `$ROOT/commands/*.md` | — (agentm vendors no commands) | `bugfix, coordinate, creative-workflow, developer-workflow, open, plan, release, setup, snooze, spec, work` (crickets development-lifecycle — moved out of agentm in the V5 dev-loop slim); `recent-wiki-changes` (crickets wiki — retired from agentm 2026-08-12) |
| `$ROOT/agents/*.md` | none (agentm ships no sub-agent since `adapt-evaluator` retired, 2026-12-12) | `adversarial-reviewer, adversarial-reviewer-cross, security-auditor, tech-lead` (crickets code-review); `art-director, evaluator, explorer, worker, writer` (crickets development-lifecycle); `documenter` (crickets wiki) |
| `$ROOT/skills/*/` | `doctor` | `memory` (harness compound); `dependabot-fixer, pii-scrubber, ship-release, wiki-author`, plus the `/design` command (crickets — `design` fully crickets-owned since 2026-11-21; `diataxis-author` folded into `wiki-author` in crickets plan 105; `ship-release` fully crickets-owned since 2026-07-01; `wiki-author` fully crickets-owned since 2026-08-12) |

The table above is written with Claude Code's surfaces (`commands` / `agents` / `skills`); on **Antigravity** map them per the detection table (the same Required name sets apply); on **Gemini** the required skills come from the shared `.agents/skills/*/` delivery. The dev-loop surfaces (phase commands + review agents) are crickets-provided on every host — `[OK] present` if crickets is paired, `[SKIP] not installed` if absent, never FAIL.

"Required" must be present and parse cleanly — missing or broken is FAIL. "Optional" is reported as `[OK] N present` or `[SKIP] not installed` — never FAIL. Extras outside both lists are reported as a soft `note:` row, not a failure. A crickets from before the rename has `build-it` and `create-it` instead of `developer-workflow` and `creative-workflow`, and the first one after it has both: count each command once under either name, so neither case is a missing row or a `note:` extra. An older crickets also has no `coordinate`, `snooze`, `art-director`, `tech-lead` or `writer`: that is not a finding either.

For each expected file:
1. Exists at the right path.
2. Frontmatter YAML parses cleanly (no trailing-tab or quote issues).
3. `name:` field matches dirname — **only** for sub-agents and skills (which carry an explicit `name:`). Phase commands (Claude Code `.md` / Antigravity workflows) intentionally have no `name:` field; their name is implicit from the filename. Don't flag them for a missing `name:`.

Then:
4. **State files (agentm-vault plan 15)**: A project's state root is its own directory. Resolve through the resolver, never by composing a path:
   - **List the plans** — `python3 $AGENTM/scripts/harness_memory.py list-plans --project-root <project>`. On a synced backend (the vault) it prints each open task's `tasks/<name>/plan.md`; for a project with no vault it prints the repo-local `.harness/PLAN.md` and each `PLAN-<name>.md`. Report the set, e.g. `state files [OK] vault-resident — 2 open tasks: tasks/042-build-the-brief, tasks/043-ship-the-brief`.
   - **Dangling active-plan marker** — if `<project>/.harness/active-plan` exists, confirm `harness_memory.py resolve-active-plan --project-root <project>` exits 0. Exit 2 is **`[WARN] .harness/active-plan -> <name> is dangling`** — never FAIL. A bare call with no marker exits 4 on a project that keeps its plans in tasks; that is the expected shape, not a finding.
4c. **Storage-backend preview (V5-1).** Shell out to `python3 $AGENTM/scripts/backend_selection.py --doctor` — the same resolver the memory engine selects through, reusing the identical install-the-plugin message the fail-loud guard raises. It resolves the selected backend (explicit `storage.backend` → existing `vault_path` → fresh `device-local`), confirms that protocol's plugin is registered, and (for `device-local`) that its root is writable — read-only, never constructing a backend. Print its single status line and map: `[OK]` (exit 0) ready; `[WARN]` (exit 0) `device-local` root not writable — preventive, never FAIL; `[FAIL]` (exit 1) unregistered plugin (prints the verbatim install-the-plugin message), `vault` with no `vault_path`, or a corrupt / non-string config. **The one structural check that legitimately FAILs** — it's the fail-loud preview shown *before* the engine refuses.
4d. **Memory daemon (`agentmd`).** The service on `127.0.0.1:7821` is the Go daemon (`daemon/`, see `wiki/internals/Memory-Daemon.md`), which replaced the Python FastMCP server that used to answer there. Check it directly — `curl -fsS http://127.0.0.1:7821/health` — and **graceful-skip if nothing answers on the port**: report `[SKIP] daemon not installed (run install.sh --daemon)`, never FAIL. A bare agentm install does not require the daemon.

   - **`liveness`** — GET `/health` expects `{"status":"ok"}`. FAIL if the body is unexpected; the remedy is `install.sh --daemon`, which builds the binary and loads the launchd agent.
   - **`origin_guard`** — POST `/mcp` with `Origin: http://evil.example.com` expects **403**, and again with `Host: evil.example.com` expects 403. FAIL on any other status: the daemon listens on a fixed loopback port indefinitely, so a page in the operator's browser can reach it, and these two headers are what separate a browser from a real client.
   - **`resident`** — `launchctl list | grep com.agentm.daemon` finds the agent. WARN (not FAIL) if the daemon answers but no agent is loaded: it is running now and will not be after a reboot.
   - **`index_outside_vault`** — the `index_path` reported by `/status` is not inside the vault. FAIL if it is: the index is a deletable cache, and a database on a synced or git-tracked path is a known corruption pattern.

   No token check. The daemon has no bearer token by design — any local process that could present one can already read the vault files directly, so a token would add setup friction for every client without closing anything the Origin/Host guard does not.

   The daemon is the whole memory tool surface. The payload copies its surfaces read from are reported by `machinery_doctor.py` in step 7.

5. `AGENTS.md` + `CLAUDE.md` exist at repo root.
6. **Hook wiring (V4 #39 — a real check, not "absent block is fine"). _Claude Code here; Antigravity is 6b._** Hooks install at `~/.claude/hooks/<name>/`; the installer MUST merge each hook's `settings-fragment-bash.json` into `<prefix>/settings.json` (V4 #39 task 1). Resolve the prefix (`$AGENTM_INSTALL_PREFIX` → `~/.claude`) and apply this truth table against `<prefix>/hooks/` + `<prefix>/settings.json`:

   | Disk state | Report |
   |---|---|
   | `hooks/` empty + no `hooks` block in settings.json | `[OK] no hooks installed (clean)` |
   | `hooks/` populated + `hooks` block present + **every** registered `command` path resolves to an existing file + **every** installed hook dir has a registered fragment | `[OK] N hooks wired (<comma-list>)` |
   | `hooks/` populated + **no `hooks` block** | **`[FAIL] N hooks installed on disk but not wired in settings.json — install.sh fragment merge did not run. Re-run install.sh.`** ← the V4 #39 bug |
   | `hooks/` populated + `hooks` block + some `command` paths point at missing files | `[FAIL] X of N registered hook commands point at missing scripts: <list>` |
   | `hooks/` populated + `hooks` block + some installed hook dirs not registered | `[WARN] <list> installed but not registered — partial merge` (a hook dir is one carrying a `settings-fragment-*.json`; a support dir such as `lib/` and a loose script another tool installed are not counted) |
   | `<prefix>/.agentm-config.json` missing while primitives present | `[WARN] partial install — install-state file missing` |
   | An installed release: `agentm@agentm` listed and enabled, every `command` in `$AGENTM/claude/agentm/hooks/hooks.json` ends in `hook <name>` with a name that `"$AGENTM/bin/agentmd" hook` lists, and no agentm hook left under `<prefix>/hooks/` or in `<prefix>/settings.json` | `[OK] N hooks wired by the agentm plugin (<comma-list>)`. `<prefix>/hooks/` may still hold another tool's loose scripts (e.g. `rm-guard.py`); they are not agentm's and are not counted. A missing `bin/agentmd`, or a name it does not list, is `[FAIL]`; the plugin listed but disabled is `[FAIL] agentm@agentm is disabled — claude plugin enable agentm@agentm` |

   **6b. Hook wiring on Antigravity.** Ask each registered command's own program whether it has the hook:

   ```bash
   python3 -I - ~/.gemini/config/plugins/agentm/hooks.json <<'EOF'
   import json, re, subprocess, sys
   for name, hook in json.load(open(sys.argv[1])).items():
       for cmd in re.findall(r'"command": ("(?:[^"\\]|\\.)*")', json.dumps(hook)):
           m = re.search(r"""('[^']*'|"[^"]*"|\S+) hook ([a-z-]+) --host antigravity$""", json.loads(cmd))
           has = m and subprocess.run(["sh", "-c", m[1] + " hook"], text=True, stdout=-1, stderr=-2).stdout.splitlines()
           print("ok" if m and "  " + m[2] in has else "DOES NOT RESOLVE", name, m[2] if m else cmd)
   EOF
   ```

   All `ok` → `[OK] N hooks wired (<list>)`. Any other line, or one of agentm's five (`memory-recall-session-start`, `memory-recall-prompt-submit`, `project-brief-session-start`, `vault-worktree-guard`, `verify-dispatch` with its `post-tool-feedback`) missing, is `[FAIL] <name>`: Antigravity carries on without a hook that fails, and says nothing. `agentm-update` or `install.sh` puts it back.

   Also confirm bash-installed commands are bash-shell (not pwsh). An absent `hooks` block with hooks on disk is never "opt-in, OK".

7. **Machinery integrity (Consolidation follow-ups batch).** Shell out to `python3 $AGENTM/scripts/machinery_doctor.py` (only meaningful inside an agentm dev checkout — `[SKIP] not an agentm dev checkout` otherwise). This asks a different question than the checks above: not "is agentm's harness distribution installed," but "is THIS repo's own dev-loop machinery — its session-cost hook, its scheduled runner jobs, its cross-repo bridges — actually wired on this machine right now," the exact class of gap that let the session-cost-capture hook and crickets' cross-review Gemini fallback sit merged-but-never-installed / silently-degraded for weeks. Report the script's own summary line (`N OK, N WARN, N FAIL, N UNVERIFIED`) plus every non-OK row verbatim:
   - `[WARN]` rows (an optional git hook not installed, a shipped job template not yet registered) never escalate to FAIL — expected on a fresh clone.
   - `[FAIL]` rows are real: e.g. crickets' tokens plugin no longer wires `session-cost-capture`, or does but the script file went missing.
   - `[UNVERIFIED]` rows (with an `owner:`) mean this repo alone can't confirm a cross-repo piece (a crickets plugin it reads is not installed) — surface plainly, never drop.

Report a pass/fail table. Exit here unless `--live` was passed.

## `--live` probes

Run in order. Stop at first foundational failure — structural breakage makes later probes meaningless.

### 1. `explorer` dispatch

**Graceful-skip if not installed.** `explorer` moved to the crickets development-lifecycle plugin in the V5 dev-loop slim. If the sub-agent isn't present, report **skip** (*"explorer not found — install crickets development-lifecycle to enable this probe"*), never FAIL — a bare agentm install legitimately has no `explorer` (DC-2).

If installed, dispatch `explorer` with:
> *Return the absolute path of `README.md` and `AGENTS.md` at the repo root. One sentence each, no commentary.*

Pass: returns both absolute paths within 60s.

### 2. `adversarial-reviewer` dispatch

**Graceful-skip if not installed.** `adversarial-reviewer` moved to the crickets code-review plugin in the V5 dev-loop slim. If the sub-agent isn't present, report **skip** (*"adversarial-reviewer not found — install crickets code-review to enable this probe"*), never FAIL (DC-2).

If installed, dispatch with this inline prompt:

> *Review this function for bugs. Report the single most important defect as a failing test or a specific file:line. Prose-only critiques are rejected.*
>
> ````python
> def divide(a, b):
>     return a / b  # no zero-check
> ````

Pass: returns an executable artifact (failing test or file:line pointer), not prose.

### 3. `ship-release --dry-run`

**Graceful-skip if not installed.** `ship-release` is crickets-owned. If the skill isn't present in any host's skill paths, report **skip** (*"ship-release skill not found — install crickets to enable this probe"*), never FAIL.

If installed, invoke the `ship-release` skill with `--dry-run`.

Pass: classifies the commit range and prints a proposed `vX.Y.Z` and notes, or says that nothing in the range bumps the version (every commit since the last tag classifies `no-bump`, as on a docs-only range); `git tag --list` unchanged; `git status` still clean.

### 5. `dependabot-fixer` no-match path

Invoke with no matching Dependabot PRs open.

Pass: the skill's target lookup (open Dependabot PRs with red CI) comes back empty and the run ends there — one-line "no matching PRs", exit 0.

### 6. Hook synthetic trigger (optional)

Skip on Gemini CLI. Only if `verify-dispatch` is wired on this host. Exercise the project's `verify.sh` against an empty scratch file under `$TMPDIR` with a matching extension. Report **skip** (not fail) if project tooling (`ruff`, `npx`, etc.) is missing.

Pass: verify command exits 0 on the empty file.

### 7. Synthetic SessionStart probe (V4 #39; best-effort per DC-3)

Skip on Gemini CLI. **Run it from a scratch directory under `$TMPDIR`, never from the repo,** so nothing a hook writes lands in the clone. On Antigravity, run the `SessionStart` commands of its `hooks.json` with `sh -c`, and `{"conversationId":"doctor-probe","workspacePaths":["<agentm clone>"]}` on stdin: each must print one JSON object, and the recall one an `injectSteps` entry whose `systemMessage` starts `# MemoryVault — always-load entries`. On Claude Code, send a synthetic SessionStart event JSON (`{"session_id":"doctor-probe","cwd":"<agentm clone>"}`) on stdin to the three hooks that only emit context — `memory-recall-session-start`, `project-brief-session-start`, `harness-context-session-start` — and capture stdout. Run each by the command its `settings.json` or plugin entry registers; none has a script: they are `agentmd hook session-start`, `agentmd hook project-brief` and `agentmd hook harness-context`. **Never run `compaction-reanchor`** (its matcher is `compact`). Delete the scratch directory afterwards. **Best-effort:** skip gracefully (report **skip**, not fail) if a hook can't be run standalone. Check #6 is the gate; this confirms that a wired hook fires.

The project-state block belongs to `project-brief-session-start` whenever that hook is registered: confirm it emits a non-empty `[agentm] …` / `Project state:` block. `harness-context-session-start` is silent on purpose in that case (it says so on stderr); it emits the block itself only when the brief is not registered.

**Additionally** assert `memory-recall-session-start` emits **non-empty stdout** when the always-load tier has entries:

- The tier is the `.md` files directly under `<vault>/standards/`. Resolve the vault root with `python3 -c "import harness_memory; print(harness_memory.vault_path())"` from `$AGENTM/scripts`, never by composing it; `standards/voice/` is on-demand and not counted. Count: `find "<vault>/standards" -maxdepth 1 -name '*.md' | wc -l`.
- If count > 0 AND the probe's stdout is empty → **`[FAIL] memory-recall-session-start exits 0 but emits nothing despite N always-load entries in vault — script-path or vault-path resolution silently failing`**. This is the silent-broken shape (V4.7 / agentm-hooks regression).
- If count == 0 → empty stdout is correctly OK.

Pass: `project-brief-session-start` (or, where it is not registered, `harness-context-session-start`) emits the project-state block AND, when the tier has entries, `memory-recall-session-start` emits a `# MemoryVault — always-load entries` header followed by entry bodies.

### 8. Capability resolver sanity (V5-8) — always runs

`python3 $AGENTM/scripts/capability_resolver.py "nonexistent-capability-doctor-probe"`.

Pass: exit 1 (unavailable — no plugin declares that name) or exit 0, with no Python traceback. Exit 2 or a traceback is FAIL. Never skipped; it reads no files on an empty host.

The canonical spec's Antigravity probes run only when Antigravity is detected; otherwise report them `[SKIP] antigravity not detected`.

## Output contract

```
doctor: claude-code — <PASS|FAIL>     (host: claude-code | antigravity | gemini)

  host:               claude-code
  install prefix:     ~/.claude
  state mode:         vault-resident   (or: legacy .harness/)

  structural:
    phase-commands    [OK]  0 harness-vendored; 9 dev-loop + recent-wiki-changes crickets-provided ([SKIP] if unpaired)
    sub-agents        [OK]  none required (agentm ships none); review agents crickets-provided
    skills            [OK]  1/1 required, optional present
    state files       [OK]  vault-resident — <vault>/projects/<slug>/tasks/
    storage           [OK]  selected backend 'vault' (existing vault_path) — registered; seeded from <vault>
    host wiring       [OK]  AGENTS.md + CLAUDE.md
    hooks             [OK]  6 hooks wired (memory-recall-session-start, harness-context-session-start, …)
    machinery         [OK]  3 OK, 12 WARN, 0 FAIL, 0 UNVERIFIED (python3 $AGENTM/scripts/machinery_doctor.py)

  live probes (--live):
    explorer          [SKIP] crickets development-lifecycle not installed
    adversarial       [SKIP] crickets code-review not installed
    ship-release      [OK]   1.8s  — proposed v0.9.0, no tag written
    dependabot-fixer  [OK]   1.2s
    verify.sh         [SKIP] ruff not installed
    sessionstart      [OK]   0.6s  — project-brief-session-start emitted the project state; recall emitted the always-load tier
    capability        [OK]   0.1s  — resolver answered unavailable (exit 1), no traceback

summary: 6 OK, 0 FAIL, 4 SKIP

# Example of the V4 #39 regression the new hook-wiring check now catches:
#     hooks             [FAIL] 10 hooks installed on disk but not wired in
#                              settings.json — install.sh fragment merge did not
#                              run. Re-run install.sh.
```

On any `FAIL`, print the specific reason under the failing row, exit non-zero, do not auto-repair.

## Guardrails

- Never run `--live` probes without an explicit `--live` flag or spoken user consent.
- Never write to the repo working tree. Scratch files go under `$TMPDIR`.
- Never invoke a skill without its dry-run / preview flag in probe mode.
- Stop at the first foundational failure; don't compound noise.
