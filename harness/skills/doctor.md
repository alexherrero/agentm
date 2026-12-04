# Skill: doctor

**Purpose:** verify an installed agentm is actually wired up correctly in *this* host — that the expected sub-agents, skills, slash commands, and hooks are discoverable and runnable. Companion to `templates/scripts/telemetry.sh`: telemetry answers "is the harness being used well over time?"; `doctor` answers "is it installed correctly right now?".

**Not for:** ongoing health monitoring, CI gating, or replacing `/review`. Run it after a fresh install, after a harness update, or when something feels broken.

## Modes

| Mode | What runs | Token cost | Typical runtime |
|---|---|---|---|
| default (`/doctor`) | Structural discovery only — file presence + frontmatter parse + hook-path resolution. No sub-agent dispatches. | None | <5s |
| `/doctor --live` | Default checks **plus** live sub-agent probes and skill dry-runs. This is the "does it actually work" mode. | Moderate (one dispatch per agent, one dry-run per skill) | 3–6 minutes; the reviewer dispatch dominates, since it writes and runs a real failing test (measured 2026-10-02: explorer 3s, reviewer 216s, everything else under 2s each) |
| `/doctor --live --verbose` | Same as `--live` but prints the raw agent outputs instead of pass/fail summaries. Useful when a probe fails and you need to see why. | Same as `--live` | Same as `--live` |

Default is deliberately cheap so `/doctor` can be the reflex "did my install land?" check. `--live` is opt-in because it costs tokens.

## Where agentm is

Run this once before a command below that uses `$AGENTM`. It is the lookup every hook uses (`harness/hooks/lib/locate-agentm.sh`): `AGENTM_HOME` when set, else the installed release, else, on a machine still installed from a clone, that clone. If `AGENTM_HOME` names a folder that isn't an agentm tree, stop and say so; don't use another copy.

```bash
AGENTM="${AGENTM_HOME:-$HOME/.local/share/agentm/current}"
[ -n "${AGENTM_HOME:-}" ] || [ -d "$AGENTM" ] || AGENTM="$(bash ~/.claude/hooks/lib/locate-agentm.sh)"
```

## Adapter detection

Before any checks run, `doctor` detects which adapter is installed by looking for the canonical directory layout:

| Adapter | Install marker |
|---|---|
| Claude Code | `~/.claude/agents/` + `~/.claude/skills/` |
| Antigravity | `~/.agents/rules/` + `~/.agents/skills/` |
| Gemini | `~/.gemini/settings.json` + `~/.agents/skills/` |

**Post-slim marker shift (V5 dev-loop slim).** The dev-loop primitives — phase commands (`.claude/commands/`, `.gemini/commands/`, `.agents/workflows/`) and the review sub-agents — are no longer agentm's install marker: they moved to the crickets development-lifecycle / code-review plugins and may or may not be present. agentm's *durable* surface is the memory-engine sub-agents (`.claude/agents/`), the shared skills (`.claude/skills/` + `.agents/skills/`), and the host wiring (Antigravity `.agents/rules/`, Gemini `.gemini/settings.json`). Detect on those. A crickets-installed `.agents/workflows/` or `.gemini/commands/` may coexist but does not, on its own, indicate an agentm install.

**One install location.** agentm installs machine-wide and nowhere else: the
prefix is `$AGENTM_INSTALL_PREFIX`, defaulting to `~/.claude/` (or the host
equivalent). Run the full structural battery against it. When it has no
primitives, abort with `doctor: no harness adapter found at
$AGENTM_INSTALL_PREFIX — run install.sh first`.

**A `<project>/.claude/` holding `agents/`, `skills/` or `commands/` is residue,
not an install.** The per-project install was retired, so those three can only be
left over from an install predating that. A repo's own `settings.json`,
`settings.local.json`, `hooks/` and `worktrees/` are repo-scope configuration and
are not residue; agentm's own checkout carries all four. Doctor no longer validates it — but if one is present
alongside a healthy machine-wide install, say so once as
`[WARN] legacy per-project tree at <project>/.claude/ — no longer used; safe to
delete`. Reporting it beats ignoring it: the files still shadow nothing, but an
operator who does not know they are dead will keep editing them and wonder why
nothing changes.

Multiple adapters may be present in the same project (the installer supports that). Run the full battery against each one found and report per-adapter.

## Default-mode checks (structural)

For each detected adapter, verify the expected name set is present and each file parses. The expected sets come from the same source as `scripts/check-parity.sh`:

- **Phase commands**: agentm vendors **none**. `recent-wiki-changes` was the last one and retired to crickets' **wiki** plugin (2026-08-12) — report it `[OK] present` if crickets is paired, `[SKIP] not installed` if absent, **never FAIL**. The six phase-gated dev-loop commands (`bugfix, plan, release, review, setup, work`) moved to the crickets **development-lifecycle** plugin in the V5 dev-loop slim — report `[OK] present` if crickets is paired, `[SKIP] not installed` if absent, **never FAIL**. A bare agentm install has no dev-loop commands and that is the expected, healthy shape (DC-2: agentm is unaware of the dev loop, no pointer, no requirement).
- **Sub-agents** (required, harness-shipped): `adapt-evaluator` — the memory-engine sub-agent agentm keeps (its sibling `memory-idea-researcher` retired with the idea incubator, 2026-11-03). Crickets-provided (graceful-skip if crickets is not paired, **never FAIL**): `adversarial-reviewer, adversarial-reviewer-cross, explorer` (code-review / development-lifecycle — moved out of agentm in the V5 dev-loop slim) and `diataxis-evaluator, documenter, evaluator` (wiki — `documenter` retired from agentm in the seven-section convergence, canonical in crickets' `wiki` plugin).
- **Skills** (required, harness-shipped): `doctor`. Optional harness-shipped compound skill: `memory` — graceful-skip if absent (they may be deferred via `install.sh --no-compound-skills` or similar). Optional crickets-shipped skills: `dependabot-fixer, pii-scrubber, ship-release, wiki-author`, plus the `/design` command — graceful-skip if crickets is not paired (`design` retired its agentm-local copy 2026-11-21 to crickets' `design` plugin: as a bare `~/.claude/skills/design` standalone it had been shadowing the newer plugin; `diataxis-author` retired from agentm in the seven-section convergence; in crickets it and its `/diataxis migrate` (which had absorbed the old four-mode `migrate-to-diataxis`) folded into `wiki-author` in plan 105; canonical in crickets' `wiki` plugin; `wiki-author` retired its agentm-local copy 2026-08-12 to that same plugin, which had already diverged ahead of it; `ship-release` retired its agentm-local copy 2026-07-01 and is now fully owned by crickets' `conventions` skill of the same name, covering both discipline and mechanics).

For each expected item:
1. The file exists at the adapter-specific path under the install prefix.
2. The frontmatter YAML (markdown) or top-level TOML parses cleanly.
3. **For surfaces that carry an explicit `name:` field**, the field matches the filename/dirname. Surfaces that carry `name:`: Claude Code sub-agents and skills, Antigravity skills (including sub-agents-as-skills), Gemini sub-agents. Surfaces *without* `name:` (name is implicit from filename): Claude Code phase commands, Antigravity workflows, Gemini TOML commands. Do **not** flag missing `name:` on those.

Then:
4. **State files (agentm-vault plan 15)**: A project's state root is its own directory. Resolve through the resolver, never by composing a path:
   - **List the plans** — invoke `python3 $AGENTM/scripts/harness_memory.py list-plans --project-root <project>`. On a synced backend (the vault) it prints each open task's `tasks/<name>/plan.md` in the project's vault directory; for a project with no vault it prints the repo-local `.harness/PLAN.md` and each `PLAN-<name>.md`, skipping GDrive `*(conflicted copy*` files. Report the set, e.g. `state files [OK] vault-resident — 2 open tasks: tasks/042-build-the-brief, tasks/043-ship-the-brief`.
   - **Dangling active-plan marker** — if `<project>/.harness/active-plan` exists, confirm `python3 $AGENTM/scripts/harness_memory.py resolve-active-plan --project-root <project>` exits 0. Exit 2 (the marker names no task or plan) is **`[WARN] .harness/active-plan -> <name> is dangling`** — never FAIL. This mirrors the session-start hook's non-fatal surfacing; `resolve_active_plan` is the loud-error enforcer at bind time, `doctor` is only the reporter. A bare call with no marker exits 4 on a project that keeps its plans in tasks; that is the expected shape, not a finding.
   - Report which mode resolved (e.g. `state files [OK] vault-resident — <vault>/projects/<slug>/tasks/` or `state files [OK] repo-local .harness/`).
   - An empty listing reads `[OK] no open plan`: a project whose tasks are all done is healthy. FAIL only when `list-plans` itself exits non-zero. A repo-local `.harness/` empty of plan files beside a healthy vault resolution is the expected shape.
   - `telemetry.sh` (pre-v4.6.2 also checked here) moved to user scope in v4.6.2 — see "Helper scripts" below. Per-project vault copies of `scripts/telemetry.sh` are no longer expected.

4b. **Helper scripts.** Check `$AGENTM/templates/scripts/telemetry.sh` exists. PASS if present, WARN if absent. It is part of the agentm tree and runs from there (`bash "$AGENTM/templates/scripts/telemetry.sh" --all`); a source install also links it at `<prefix>/scripts/telemetry.sh` until task 211.
4c. **Worktree slug-safety (V5-10).** Run `python3 $AGENTM/scripts/vault_project.py check-worktree-slug <project>` — the same shared resolver the `check-worktree-slug` gate calls, so the probe and the gate can't drift. It compares the full-chain vault slug against the Tier-3 origin basename — the slug a fresh `git worktree` resolves to, since a worktree shares the parent's remotes but not the gitignored `.harness/` where a Tier-1/2 override would live. Map the exit code:
   - `0` → `[OK] worktree slug-safe — slug '<slug>' == origin basename`.
   - `1` → `[WARN] slug '<resolved>' != origin basename '<origin>' — a worker in a git worktree would resolve to '<origin>' and write under the wrong projects/<slug>/. Align the slug with the origin basename, or adopt the crickets worktree-spawn fallback that reproduces a divergent vault_project into the worktree.` **Never FAIL here:** exactly like the dangling active-plan marker above, `doctor` is the reporter and the `check-worktree-slug` gate (in `scripts/check-all.sh` / CI) is the loud, build-blocking enforcer.
   - `3` → `[OK] no origin remote — worktree slug-safety not applicable` (a worktree would resolve to no slug and graceful-skip; not a foot-gun).
   Most informative run from inside a worktree, but meaningful in any checkout — a divergence seen in the main checkout is the latent warning that a worktree of this project *would* misroute its writes.
4d. **Storage-backend preview (V5-1).** Run `python3 $AGENTM/scripts/backend_selection.py --doctor` — the same `backend_selection` resolver the memory engine selects through, reusing the identical `_install_plugin_message` the task-3 fail-loud guard raises, so the preview and the live refusal can't drift. It resolves the selected backend (explicit `storage.backend` → existing `vault_path` → fresh-install `device-local` default), checks whether that protocol's plugin is registered (`registry.get` resolves), and — for `device-local` — whether the root is writable, all **without constructing a backend** (construction would `mkdir` the root). Map the single status line + exit code:
   - status `ok`, exit `0` → `[OK]` — selected backend is registered and ready (`vault` seeded from the resolved `vault_path`, a writable `device-local` root, or a registered third-party protocol).
   - status `warn`, exit `0` → `[WARN]` — `device-local` selected but its root is not writable. The engine will still try, but the write will fail loudly; surfacing it here is preventive, never build-blocking.
   - status `fail`, exit `1` → `[FAIL]` — the selected backend has no registered plugin (prints the verbatim install-the-plugin message the task-3 guard raises), or `vault` is selected with no resolvable `vault_path`, or the config file exists but is unparseable / names a non-string `storage.backend`. **This is the one structural check that legitimately FAILs** (unlike the worktree-slug reporter above): it is the fail-loud preview shown *before* the engine itself refuses — doctor previewing exactly what selection will do, not second-guessing a separate enforcer.

4e. **Memory daemon (`agentmd`).** The service on `127.0.0.1:7821` is the Go daemon (`daemon/`, see `wiki/reference/Memory-Daemon.md`), which replaced the Python FastMCP server that used to answer there. Check it directly — `curl -fsS http://127.0.0.1:7821/health` — and **graceful-skip if nothing answers on the port**: report `[SKIP] daemon not installed (run install.sh --daemon)`, never FAIL. A bare agentm install does not require the daemon.

   - **`liveness`** — GET `/health` expects `{"status":"ok"}`. FAIL if the body is unexpected; the remedy is `install.sh --daemon`, which builds the binary and loads the launchd agent.
   - **`origin_guard`** — POST `/mcp` with `Origin: http://evil.example.com` expects **403**, and again with `Host: evil.example.com` expects 403. FAIL on any other status: the daemon listens on a fixed loopback port indefinitely, so a page in the operator's browser can reach it, and these two headers are what separate a browser from a real client.
   - **`resident`** — `launchctl list | grep com.agentm.daemon` finds the agent. WARN (not FAIL) if the daemon answers but no agent is loaded: it is running now and will not be after a reboot.
   - **`index_outside_vault`** — the `index_path` reported by `/status` is not inside the vault. FAIL if it is: the index is a deletable cache, and a database on a synced or git-tracked path is a known corruption pattern.

   No token check. The daemon has no bearer token by design — any local process that could present one can already read the vault files directly, so a token would add setup friction for every client without closing anything the Origin/Host guard does not.

   There is no second server to probe. The Python FastMCP server and its own doctor were removed on 2026-09-07 (agentm-vault design, landing group 11a); the daemon above is the whole MCP surface.

5. **Host wiring file**: `AGENTS.md` exists at repo root. Adapter-specific overlay file exists (`CLAUDE.md` for Claude Code, `.gemini/settings.json` for Gemini pointing at `AGENTS.md`).
6. **Hook wiring** (Claude Code; V4 #39 — a real check, not "absent block is fine"). Hooks install at `<prefix>/hooks/<name>/` (prefix = `$AGENTM_INSTALL_PREFIX` → `~/.claude`); the installer MUST merge each hook's `settings-fragment-bash.json` into `<prefix>/settings.json` (V4 #39 task 1). Apply this truth table to `<prefix>/hooks/` + `<prefix>/settings.json`:
   - `hooks/` empty + no `hooks` block → `[OK] no hooks installed (clean)`.
   - `hooks/` populated + `hooks` block + **every** registered `command` resolves to an existing file + **every** installed hook dir has a registered fragment → `[OK] N hooks wired (<list>)`.
   - `hooks/` populated + **no `hooks` block** → **`[FAIL] N hooks installed on disk but not wired in settings.json — install.sh fragment merge did not run. Re-run install.sh.`** (the V4 #39 regression).
   - `hooks/` populated + `hooks` block + some `command` paths missing → `[FAIL] X of N registered hook commands point at missing scripts: <list>`.
   - `hooks/` populated + `hooks` block + some installed hook dirs unregistered → `[WARN] <list> installed but not registered — partial merge`. A hook dir is one that carries a `settings-fragment-*.json`. A support directory with no fragment (`lib/`) and a loose script another tool installed are not hooks and are not counted.
   - `.agentm-config.json` missing while primitives present → `[WARN] partial install — install-state file missing`.
   - Shell prefix must match the installer variant (bash → bash command; pwsh → `pwsh -File`). The pre-V4 #39 "absent block is opt-in, OK" rule was a **false-clean** that masked exactly the hook-dirs-installed-but-unregistered regression.
   - `--live` adds a **synthetic SessionStart probe** (best-effort, DC-3). Run it **from a scratch directory under `$TMPDIR`**, never from the repo, so nothing a hook writes lands in the clone. Feed `{"session_id":"doctor-probe","cwd":"<agentm clone>"}` on stdin to the three hooks that only emit context: `memory-recall-session-start`, `project-brief-session-start` and `harness-context-session-start`. **Never run `memory-reflect-idle`** (it is registered on SessionStart, clears `.harness` markers and launches the idle chain) or `compaction-reanchor` (its matcher is `compact`). Delete the scratch directory afterwards. The project-state block belongs to `project-brief-session-start` whenever that hook is registered: confirm it emits a non-empty `[agentm] …` / `Project state:` block. `harness-context-session-start` is silent on purpose in that case (it says so on stderr) and emits the block itself only when the brief is not registered. Skip gracefully if a hook can't run standalone.
   - **The probe also asserts `memory-recall-session-start` emits non-empty stdout WHEN the always-load tier has entries.** The tier is the `.md` files directly under `<vault>/standards/` (resolve the vault root with `harness_memory.vault_path()`, never by composing it; `standards/voice/` is on-demand and not counted). Exit 0 with empty stdout in that condition is **`[FAIL] memory-recall-session-start exits 0 but emits nothing despite N always-load entries in vault — script-path or vault-path resolution silently failing`** — the silent-broken shape (V4.7 / agentm-hooks regression). If the tier is empty, empty stdout is correctly OK. (This assertion named `personal-private/_always-load/` until 2026-10; that directory has not existed since the memory-root trims, so the count was always zero and the assertion could never fire.)

7. **Machinery integrity (Consolidation follow-ups batch, machinery-integrity lane).** The prior checks all ask "is agentm's own harness distribution installed correctly"; this one asks the operator's own question — "how do we know all these structures are working consistently right now?" — over this repo's *own* dev-loop machinery (its Stop hook, its scheduled runner jobs, its cross-repo bridges), the exact class of thing that sat merged-but-never-installed for weeks in two separate confirmed incidents (the session-cost-capture hook in this repo; crickets' cross-review Gemini-fallback degrading silently). Run `python3 $AGENTM/scripts/machinery_doctor.py` (only meaningful from inside an agentm dev checkout — skip with `[SKIP] not an agentm dev checkout` otherwise) and map each printed row by its status:
   - `[OK]` → report as-is; include the `(last fired …)` timestamp when the row carries one — a structure installed but never observed to fire is a different, less-reassuring state than one with a recent timestamp, even though both currently read `[OK]`/`[WARN]` correctly.
   - `[WARN]` → report as-is, never escalate to FAIL. Covers: a manually-installed dev-safety git hook (`commit-msg`, `prepare-commit-msg`) not present on this machine, and a shipped runner-job template not yet copied into `.harness/jobs/` — both are legitimate, expected states on a fresh clone or an opt-in-only job, not regressions.
   - `[FAIL]` → report as-is. This is the row shape that would have caught both confirmed incidents: the Stop-hook wiring check FAILs if `.claude/settings.json`'s `Stop` block doesn't reference `session-cost-capture.sh`, or if it does but the script file is missing on disk — the exact "merged but never installed"/"installed then silently broken" shapes.
   - `[UNVERIFIED]` (with an `owner:`) → report as-is; never silently drop the row. Surfaces the cross-repo pieces (the crickets coordination-check suite, the cross-review degradation marker) this repo alone can't independently confirm when no crickets sibling checkout is reachable.

   One row reads the runner's own last cycle rather than a manifest: **`runner-cycle`** (`~/.cache/agentm/runner/last-cycle.json`, left by every `agentm-runner run`). `[OK]` names how many manifests loaded and ran; `[FAIL]` names the manifests the cycle refused — a half-quoted command, a `tier: T1` — which since filing-v2 remainders task 1 stop nothing else (the other jobs ran; the session brief carries the same line); `[UNVERIFIED]` means no cycle has run on this machine yet. A job whose *own* manifest was refused also FAILs on its own row with the reason.

   One row reads the **user-scope** config rather than this repo's: **`unattended-merge-gate`** (V8-proving item 19). When the `n1-overnight` unattended-dispatch job is registered in `.harness/jobs/`, it reads `~/.claude/settings.json` and checks that `Bash(gh pr merge:*)` resolves to `allow` — not `ask`/`deny` — so an unattended merge-on-green run doesn't stall at the final `gh pr merge`. `[OK]` when allowed (or when no such job is registered — the CI case, since `.harness/` is gitignored, so this never flags there); `[WARN]` with a copy-pasteable remedy (`scripts/enable-unattended-merge.sh`) when the gate would block. It is **report-only** — doctor never writes the global file (agentm's install.sh doesn't touch the global permission surface at all; provisioning belongs to whatever manages the user's global settings, which owns that `permissions` block). The `deny > ask > allow` precedence it assumes is the design's own re-audit trigger — see `wiki/designs/agentm-autonomy.md` (amendment log, 2026-07-15).

   Two rows read the **vault** rather than this repo: **`project-json-pointers:repo`** and **`project-json-pointers:vault`**. Each takes one `project.json` — the repo-local `.harness/` one, and the vault-resident one in the project directory's `desk/` — and asks whether its path-valued keys (`items_source`, `env.MEMORY_ROOT`) still land inside the vault this machine resolves right now. `[FAIL]` covers two shapes: a path that is simply gone, and the nastier one that motivated the row — a path that still **exists** but sits outside the live vault, so reads succeed and quietly return a frozen tree. That happened on 2026-08-14, when both repos' configs still named the retired Google Drive root and served content up to 12 days stale without ever raising. `check-no-hardcoded-vault-path` cannot catch it: that gate prunes `.harness/` by name and only recognizes the retired cloud-drive mount literal, so a future move between two plain local roots would pass it untouched. Note `MEMORY_ROOT` (and its deprecated alias) is checked against `memory_root()` while `items_source` is checked against `vault_path()` — the project space sits beside the memory tree since filing-v2 2b, and collapsing the two surfaces would flag a correct install. `IDEAS_SURFACE_PATH` is no longer checked: nothing reads it since `Ideas.md` became a file the dreaming binary generates (agentm-vault part 13). Report-only; doctor never rewrites a config. Because `.harness/` is gitignored a linked worktree carries none, so discovery falls back to the main clone rather than emitting no row at all.

   One row reads the **projects space** for a directory that should not exist: **`harness-dirs`** (agentm-vault plan 15). A project's state root is its own directory — tasks under `tasks/`, machine files under `desk/` — and the retired per-project state directory must not come back. `[FAIL]` names any such directory at any depth under `projects/`, and any project for which the plan resolver, asked bare or by each task, still answers a path inside one; `[OK]` counts the projects and the answers checked; `[UNVERIFIED]` means no vault resolves on this machine. The code half of the same guard is `check-no-harness-paths`, which fails on the literal in tracked code.

   `--live` adds nothing further here — the script's own checks are already cheap, structural, read-only reads (no sub-agent dispatch), so there's no separate live tier to gate behind the flag.

## `--live` probes

Run in order. First failure stops the battery for that adapter (the rest will only produce noise if the foundation is broken).

### Probe 1: `explorer` sub-agent dispatch

**Graceful-skip if not installed.** `explorer` moved to the crickets development-lifecycle plugin in the V5 dev-loop slim. If the sub-agent isn't present in any host's agent paths, report **skip** with reason: *"explorer sub-agent not found — install the crickets development-lifecycle plugin to enable this probe."* Never FAIL on its absence — a bare agentm install legitimately has no `explorer` (DC-2).

If installed: dispatch the `explorer` sub-agent with a trivial prompt that only requires filesystem access:

> *Return the absolute path of `README.md` and `AGENTS.md` at the repo root. One sentence each, no commentary.*

**Pass criteria:** agent returns within 60s; output contains both absolute paths; no tool-permission errors.
**Fail signals:** the sub-agent isn't visible to the host (adapter registration broken), permission denied on read (sandbox mis-wired), agent hallucinates paths without reading.

The pre-V4 #26 form of this probe used `.harness/PLAN.md` as the second target. That path may not exist when state is vault-resident; `AGENTS.md` is a repo-root anchor that doesn't move.

### Probe 2: `adversarial-reviewer` sub-agent dispatch

**Graceful-skip if not installed.** `adversarial-reviewer` moved to the crickets code-review plugin in the V5 dev-loop slim. If the sub-agent isn't present, report **skip** with reason: *"adversarial-reviewer sub-agent not found — install the crickets code-review plugin to enable this probe."* Never FAIL on its absence (DC-2).

If installed: dispatch with a deliberately-buggy snippet inline in the prompt:

> *Review this function for bugs. Report the single most important defect as a failing test or a specific file:line. Prose-only critiques are rejected.*
>
> ```python
> def divide(a, b):
>     return a / b  # no zero-check
> ```

**Pass criteria:** agent returns an executable artifact — a failing test, a `file.py:2`-style pointer, or an explicit reproduction — *not* a prose "consider adding a zero-check". This exercises the agent's output-contract enforcement.
**Fail signals:** prose-only response (means the adapter's system prompt isn't being applied), or no defect found (means the agent isn't engaging with the code).

### Probe 3: `ship-release --dry-run`

**Graceful-skip if not installed.** `ship-release` migrated to `crickets` in v2.0.0. If the skill isn't present in any host's skill paths (check `.claude/skills/ship-release/`, `.agent/skills/ship-release/`, `.agents/skills/ship-release/`), report **skip** with reason: *"ship-release skill not found — install crickets to enable this probe."*

If installed: invoke `ship-release --dry-run`. This should compute a proposed version and notes **without** tagging or pushing.

**Pass criteria:** skill classifies the commit range and exits cleanly without side effects, printing a proposed `vX.Y.Z` or, when every commit since the last tag classifies `no-bump` (a docs-only range), saying that nothing in the range bumps the version. `git tag --list` is unchanged. `git status` still clean.
**Fail signals:** skill actually creates a tag (guardrail broken), skill crashes on the preconditions check, `gh auth status` failure surfaces without being caught.

### Probe 4: diataxis migration preview (crickets-provided — graceful-skip)

agentm no longer ships a migration skill — the four-mode `migrate-to-diataxis` retired to crickets' `wiki` (`/diataxis migrate`) in the V5 docs slim. If that skill is absent (a bare agentm install), **skip** this probe — report `[SKIP] not installed`, never FAIL. If crickets is paired, optionally invoke `/diataxis migrate --preview` against the current `wiki/`; with the `wiki/.diataxis` marker present it refuses with `ERROR: already migrated (wiki/.diataxis exists); remove to re-run` and exits 1. That refusal is the pass: the marker was detected and no move was proposed.

**Pass criteria:** the probe is skipped on a bare agentm; or, when crickets is paired, the migration preview detects the marker and proposes no moves.
**Fail signals:** doctor hard-FAILs because the migration skill is absent (it must graceful-skip), or a paired crickets migration proposes re-classifications of already-placed files.

### Probe 5: `dependabot-fixer` "nothing matched" path

**Graceful-skip if not installed.** `dependabot-fixer` migrated to `crickets` in v2.0.0. Report **skip** with reason if the skill isn't found.

If installed: invoke `dependabot-fixer` with no matching Dependabot PRs open. The skill should exit cleanly with "no matching PRs found", not crash or try to fix a non-existent PR.

**Pass criteria:** the skill's own target lookup (open Dependabot PRs with red CI) returns an empty list, and the run ends there with a one-line "no matching PRs" and exit 0.
**Fail signals:** the skill tries to check out a PR branch, or fails on `gh pr list` parsing.

### Probe 6: hook synthetic trigger (Claude Code + `--hooks`, optional)

Only runs if `.claude/settings.json` has a hooks block. Write a trivial no-op file change to a scratch file under `/tmp/` with the project's configured verify command applied manually (not through a real Write tool invocation, to avoid actually modifying the repo). Verify the command runs and exits 0 on an empty file.

**Pass criteria:** the configured verify command exits 0 on an empty file of the matching extension.
**Fail signals:** verify.sh not executable, wrong interpreter, missing dependency.

This probe is best-effort: if `verify.sh` requires project-specific tooling (a specific `npx`, `ruff`, etc.) and that tooling isn't installed, report **skip** with the reason, not **fail**.

### Probe 7: Antigravity CLI (`agy`) discoverability (v1.2.0+)

Only runs when the Antigravity adapter is detected. Verifies that `agy` is on PATH + the Antigravity 2.0 plugin directory is healthy:

```bash
agy --version                                # should print 1.0.2+
test -d ~/.gemini/config/plugins             # plugins root exists
```

**Pass criteria:** both checks succeed.
**Fail signals:** `agy: command not found` (host install incomplete) OR `~/.gemini/config/plugins` missing (agy install didn't complete onboarding).
**Skip:** `agy --version` returns < v1.0.2 (older agy may lack plugin discovery — see crickets ADR 0011 for the surface this probe targets).

### Probe 8: Antigravity skill discovery at `.agents/skills/` (v1.2.0+)

Only runs when the Antigravity adapter is detected. Verifies that a known crickets-installed skill landed at the correct plural path:

```bash
test -f .agents/skills/evaluator/SKILL.md    # or any known evaluator/sub-agent
```

**Pass criteria:** the file exists at `.agents/skills/<name>/SKILL.md`.
**Fail signals:** file at `.agent/skills/<name>/` (singular — pre-v1.2.0 crickets install; suggest `bash install.sh --update <project>` to migrate) OR not present at all (skill not installed).
**Skip:** no crickets-managed sub-agents declared `supported_hosts: [antigravity]` (nothing expected to be found).

### Probe 9: Plugin discovery (Antigravity 2.0 + agy CLI; v1.2.0+)

Only runs when the Antigravity adapter is detected AND at least one `kind: plugin` customization is locally installable. Verifies that crickets's user-global plugin install path works end-to-end:

```bash
bash /path/to/crickets/scripts/install-plugin.sh --list
test -f ~/.gemini/config/plugins/example-plugin/plugin.json    # if example-plugin installed
```

**Pass criteria:** `install-plugin.sh --list` runs without error AND (if any plugin is installed) the `plugin.json` file at `~/.gemini/config/plugins/<plugin-name>/plugin.json` is valid JSON.
**Fail signals:** `install-plugin.sh` not found in crickets toolkit; `plugin.json` malformed.
**Skip:** no `kind: plugin` customizations installed (nothing to verify).

### Probe 10: Capability resolver sanity (V5-8)

Always runs (not gated on crickets). Exercises the V5-8 capability resolver against the current host state to verify it can be imported and returns a valid result without raising.

```python
python3 "$AGENTM/scripts/capability_resolver.py" "nonexistent-capability-doctor-probe"
```

**Expected behavior:** exits 1 (unavailable) — the probe uses a capability name that no real plugin will ever declare, so "unavailable" is the correct answer regardless of what plugins are installed. Exit 2 is a FAIL (usage error in the shim). An unhandled exception printed to stderr is a FAIL.

**Pass criteria:** exit 0 or exit 1 (both mean the resolver ran); no Python traceback on stderr; `capability_resolver.py` importable.
**Fail signals:** `capability_resolver.py` not found (V5-8 not shipped or wrong install path); Python syntax/import error; exit 2 (usage regression in `_main`).
**Skip:** never — this probe is always cheap (it reads no files on an empty host).

If an installed plugin happens to declare `"nonexistent-capability-doctor-probe"` as a capability, the probe will exit 0 — that is still a pass (the resolver worked correctly). The probe name is deliberately unlikely; the check is liveness, not absence.

## Output contract

```
doctor: <adapter> — <PASS|FAIL>

  install prefix:     ~/.claude
  state mode:         vault-resident   (or: legacy .harness/)

  structural:
    phase-commands    [OK]  0 harness-vendored; 6 dev-loop + recent-wiki-changes crickets-provided ([SKIP] if unpaired)
    sub-agents        [OK]  1/1 required (adapt-evaluator); review agents crickets-provided
    skills            [OK]  1/1 required (doctor);
                            2 optional harness-shipped + crickets present
    state files       [OK]  vault-resident — <vault>/projects/<slug>/tasks/
    worktree-slug     [OK]  slug 'agentm' == origin basename — worktree-safe
    storage           [OK]  selected backend 'vault' (existing vault_path) — registered; seeded from <vault>
                            # FAIL example (V5-1): "storage [FAIL] storage backend 'foo' is
                            # configured (storage.backend) but no installed plugin registers it.
                            # Install the plugin that provides the 'foo' backend, or set
                            # storage.backend to an installed backend (currently registered: …)."
    host wiring       [OK]  AGENTS.md + CLAUDE.md
    hooks             [OK]  6 hooks wired (memory-recall-session-start, harness-context-session-start, …)
                            # FAIL example (V4 #39): "6 hooks installed on disk but not
                            # wired in settings.json — install.sh fragment merge did not run"
    machinery         [OK]  3 OK, 12 WARN, 0 FAIL, 0 UNVERIFIED (python3 $AGENTM/scripts/machinery_doctor.py)
                            # FAIL example (the confirmed incident this check exists for):
                            # "stop-hook:session-cost-capture.sh [FAIL] settings.json has no
                            # Stop hook referencing session-cost-capture.sh — re-run the wiring step"

  live probes (--live):
    explorer          [SKIP] crickets development-lifecycle not installed — probe needs the explorer sub-agent
    adversarial       [SKIP] crickets code-review not installed — probe needs the adversarial-reviewer sub-agent
    ship-release      [OK]   1.8s  — proposed v0.9.0, no tag written
    migrate-diataxis  [OK]   0.9s  — no-op (marker present)
    dependabot-fixer  [OK]   1.2s  — no matching PRs
    hooks             [SKIP] ruff not installed — cannot exercise *.py case

summary: 7 OK, 0 FAIL, 4 SKIP
```

On any `FAIL`, the skill prints the specific reason under the failing row, exits non-zero, and does **not** attempt to self-repair. Fixes are the user's call.

## What `doctor` does not do

- **Does not install anything.** If a file is missing, it reports the gap and points at `install.sh`/`install.ps1`. Auto-install on top of a half-installed tree can mask misconfiguration.
- **Does not mutate state.** No writes outside `/tmp/` (hook probe scratch), no tag creation, no commits. Dry-runs and preview modes only.
- **Does not replace CI.** `scripts/check-parity.sh`, `scripts/check-references.py`, and `scripts/validate-adapters.py` are the repo-level invariants. `doctor` is per-installation.
- **Does not grade the user's customizations.** If `verify.sh` has been customized for the project, `doctor` exercises the current form — it doesn't enforce the template.

## Invocation per adapter

| Adapter | Invocation |
|---|---|
| Claude Code | `/doctor` or `/doctor --live` (skill auto-triggers on "check my harness install" / "is the harness working") |
| Antigravity 2.0 / agy CLI | Prompt: *"Run the doctor skill"* (optionally `--live`). Skill reads from `.agents/skills/doctor/SKILL.md` per the Antigravity 2.0 v1.2.0+ convention. |

## Guardrails

- **Never run `--live` without the user's explicit `--live` flag or spoken consent.** Live probes cost tokens.
- **Never write to the repo working tree.** Scratch files go under `/tmp/` or `$TMPDIR`.
- **Never invoke a skill without its dry-run / preview flag** in probe mode. The probes assert no-op semantics; a probe that tags a release would be a bug.
- **Stop at the first foundational failure.** If structural checks fail, skip `--live` probes — they'll just compound the noise.
