# AGENTS.md

Universal instructions for AI coding agents working in a project using `agentm`. Antigravity, Gemini CLI, Cursor, and other tools that read `AGENTS.md` should use this as the entry point. Claude Code users should also read this file (it's linked from `CLAUDE.md`).

## What this harness is

A phase-gated workflow with on-disk state — single-threaded, one phase per session, with context carried between sessions on disk rather than in the conversation. Since the V5 unbundling the phase loop itself (Setup · Plan · Work · Release · Bugfix, plus the `/spec` and `/build-it` / `/create-it` loop) is provided by the companion crickets **development-lifecycle** / **code-review** plugins; `agentm` owns the durable state substrate and the memory engine those phases run on. The plugins are optional — a bare `agentm` is the memory engine alone.

## Phases (hard boundaries)

1. **Setup** — first-time scaffold and `init.sh`. Run once per project.
2. **Spec & Plan** — `/spec` writes the task anchor; `/plan` turns a brief into a plan with tasks and verification criteria. No code written.
3. **Work** — run each task from the plan through `/build-it` (code) or `/create-it` (art, sound, UI look, prose), update `progress.md`, and run the `evaluator` done-check. For reviewing an existing change, run `/build-it --check` (which replaced the retired `/review` phase).
4. **Release** — pre-merge gate. Clean tree, all verification passes, changelog updated.
5. **Bugfix** — a different pipeline: Report → Analyze → Fix → Verify. Used instead of Plan+Work for bugs.

Each phase's canonical spec ships in the crickets **development-lifecycle** plugin (Claude Code commands and Antigravity skills, both invoked as `/<name>`) — `agentm` no longer vendors them, having retired the byte-duplicated copies in the V5 unbundling.

## Non-negotiable rules

1. **Read the resolved `PLAN.md` before doing anything in `/work`.** If it doesn't exist, you're in the wrong phase — stop and run `/plan` first (or `/development-lifecycle:plan` on Antigravity).
2. **Assume the full task list; safety-gate each task.** A `/work` session works the plan's tasks autonomously, in sequence — no per-task approval. Before each task, run a safety pre-check and **stop to ask only when it fails (hard-to-reverse / ambiguous / scope-drifting / unverifiable) or a clarification is needed**; otherwise run to the end of the plan. Single-threaded always — never fan out parallel implementers.
3. **Verification must be executable.** LLM-judge "looks good to me" is not verification. Deterministic checks (typecheck, lint, tests, build) come first; LLM review augments, never replaces.
4. **State is on disk, not in this conversation.** Write progress to `.harness/progress.md` at the end of every phase. The next session won't have your context.
5. **Tests check real behavior. Don't dumb them down, disable them, or convert them into change-detectors.** A failing test is information — read it, understand the behavior it asserts, and fix the implementation. The forbidden moves are: weakening an assertion so it tolerates the broken output ("dumbing down"); slapping `@skip` / `xfail` on a real failure ("disabling"); or rewriting an assertion to match whatever the code now produces without preserving what's being checked ("change-detector"). When an accepted code change genuinely extends or alters the contract a test exercises, **updating the test is required** — not optional, not "stop for input" — to keep it checking the same semantic intent against the new contract. The distinction is *why* you're editing: to keep verifying the same behavior under a changed shape (allowed), or to make a real failure go away (forbidden).
6. **Sub-agents are for read-only fan-out**, not parallel implementation. Dispatch them to gather context; never to edit code. The one exception is the `worker`, the single implementer of its plan in its own worktree (on Antigravity, the sub-agent the host's worktree primitive spawns for it); there is still never more than one implementer per plan.

## Conventions

### Commit messages

Do not append a `Co-Authored-By:` trailer naming the agent or model (`Co-Authored-By: Claude`, `Co-Authored-By: Gemini`, etc.) to git commit messages. The user is the sole author of intent — the agent is the tool, not a co-author. Plain commit message only. Applies to every commit unless the user explicitly opts in for a specific commit.

This applies regardless of which host you're running in (Claude Code, Antigravity, Gemini CLI) and regardless of any default the host injects. If your host adds the trailer automatically, strip it before finalizing the commit.

### Running the checks (the standard gate battery)

Before every commit, run the full local gate battery — it's the one command that mirrors CI's deterministic checks plus the V4 push-surface integration test:

```bash
bash scripts/check-all.sh
```

It runs the unit suite (`scripts/test_*.py`) + every `check-*` gate (syntax · references · adapters · parity · vendored-parity (CONS-1 merge of the old lib-parity/vault-lock-parity scripts — lib + vault-lock + corpus-gate + storage-seam + hook-config modes) · multi-plan-naming · worktree-slug · no-auto-worktree · one-way-imports (CONS-1 merge of the old process-seam-import-direction/capability-resolver-one-way scripts — opinion-resolver + capability-resolver + process-seam + lc8-storage-vault + lc8-bridge rules) · storage-seam-no-path-leak · opinion-honesty · personas · governs-index · agent-tools · no-hardcoded-vault-path · no-clone-path · vault-frontmatter (strict YAML parse over every note under the vault root, not only `agent/`, and never behind the recall wall) · payload-layout-free · payload-parity · no-pii · wiki · slop · insider-words (blocking: no internal vocabulary on the README or the published wiki; the count is shown in the table) · kind-taxonomy (advisory, report-only)) + every `verify-*` integration check and the health-scorecard checks (`verify-v4` · `verify-orchestration-briefing` · `verify-hook-resolution` · `verify-state-routing` · `verify-reflection` · `verify-dreaming` · `verify-phases` · `verify-memory-roundtrip` · `health-score-determinism` · `validate-audit-coverage` · `run-ablation-baseline`, against throwaway scratch vaults), prints a PASS/FAIL table, and exits non-zero if any gate fails. CI additionally runs the heavier `smoke-install` + `gitleaks` on every push. As the project grows, add new checks to `check-all.sh` (and a CI step) so the battery stays the single source of truth for "is it green." Full reference: [wiki/internals/CI-Gates.md](wiki/internals/CI-Gates.md).

### Vault-path convention — resolve, don't recall

Vault paths are **resolved at runtime; never cache an absolute path as a literal constant, config value, or remembered fact.**

The canonical resolver is `harness_memory.vault_path()`, which reads `plugins.obsidian-vault.vault_path` from the kernel config (set by `agentm_config --vault-path`; V5-7 config-plane). The `$MEMORY_ROOT` env var is the escape hatch for per-invocation overrides, and it has one meaning: the value is the **memory root** — the directory holding `memory/`, `personal/`, `projects/` and `desk/` (`<vault>/agent` on the shipped layout) — never the vault root. `vault_path()` derives the vault root from it by taking the configured `plugins.obsidian-vault.memory_root` off its end; an export that does not end in that prefix is a flat layout and is both roots at once. `$MEMORY_VAULT_PATH` is the deprecated alias with the same meaning, honoured for at least one release (ruling of 2026-09-11; see [wiki/internals/Memory-Daemon.md](wiki/internals/Memory-Daemon.md)).

Why this matters: an absolute path like `/Users/<name>/Library/CloudStorage/GoogleDrive-<id>/…/Obsidian/agent` encodes machine-specific state (username, drive ID, mount point) that changes across installations and over time. A path cached as a literal in memory or code silently becomes wrong when any of those change — and wrong content is worse than no content because it reads as valid.

`check-no-hardcoded-vault-path` ([CI-Gates reference](wiki/internals/CI-Gates.md)) enforces this at the repo level: it fails if any non-test tracked file embeds `…/Library/CloudStorage/…` as an absolute literal or the retired pre-V5-3 vault root name `…/Obsidian/AgentMemory`.

### Close-out archiving — writes to `archive/`, not a flat path

When a plan closes out (the last task goes `[x]`, `/release` runs its close-out step), the completed `PLAN.md` and the rest of that close-out's done artifacts move into an `archive/` subdirectory of the active working directory — `archive/PLAN.archive.YYYYMMDD-<slug>.md`, not a flat `PLAN.archive.YYYYMMDD-<slug>.md` sitting directly alongside the still-active files. Done work moves one level deeper into its own `archive/`, so the eyeline at the top level stays a small, current set of active files rather than accumulating every past plan flat alongside them. A plan kept as a task in the vault (`tasks/NNN-<slug>/`) never moves at close-out: its tracker says it is done, and the nightly job moves its finished records.

This is close-out bookkeeping, not a new phase step — it's the existing archive-on-completion behavior (see the crickets `development-lifecycle` phase spec's own close-out constraint), with the destination corrected to a real subdirectory. Never stop to ask approval to archive; it's recoverable bookkeeping like the rest of close-out.

## Directory layout (in a project that installs this harness)

```
your-project/
├── .harness/
│   ├── PLAN.md             # current plan — goal, tasks, verification criteria
│   ├── features.json       # structured feature list with passes: true|false
│   ├── progress.md         # append-only log of what was done, when, what's next
│   ├── init.sh             # one-shot script to boot the dev environment
│   ├── known-migrations.md # per-project recipes for dependabot-fixer skill
│   ├── archive/            # completed plans + done close-out artifacts — PLAN.archive.YYYYMMDD-<slug>.md lives here, not flat in .harness/
│   └── scripts/            # shell helpers — cross-review.{sh,ps1} (Gemini shell-out), etc.
├── AGENTS.md               # this file (or a pointer to it)
├── CLAUDE.md               # Claude Code entry point — points back here
└── .claude/
    ├── commands/           # slash commands (Claude Code) — phase commands come from crickets development-lifecycle
    ├── agents/             # sub-agents (Claude Code) — memory-engine: adapt-evaluator (review agents come from crickets)
    └── skills/             # auto-triggered skills (Claude Code) — e.g. doctor (dev/docs skills come from crickets)
```

## How to invoke phases

These entrypoints are provided by the crickets **development-lifecycle** plugin — a bare `agentm` does not ship them:

- **Claude Code:** `/spec <brief>`, `/plan <brief>`, `/work`, `/build-it <what>`, `/create-it <what>`, `/release`, `/bugfix <report>`.
- **Antigravity:** the same commands ship as plugin skills and work as slash commands (`/<name>`). Antigravity's built-in `/plan` wins a bare name clash, so invoke crickets' plan skill as `/development-lifecycle:plan`; `/spec`, `/work`, `/build-it`, `/create-it`, `/release`, and `/bugfix` do not collide.

## Personal customizations

Skills, sub-agents, hooks, MCP servers, slash commands, bundles, etc. live in the sibling [`crickets`](https://github.com/alexherrero/crickets) repo (since v2.0.0); since the V5 unbundling the phase loop lives there too. Install both repos as siblings (e.g. `~/Antigravity/agentm/`, `~/Antigravity/crickets/`) to get the full set. The development-lifecycle `/release` and `/work` phases reference `ship-release` (also from crickets) as a graceful-skip suggestion — neither requires the other to exist.

## Git and worktree doctrine (moved from the global CLAUDE.md, 2026-12-11)

This applies in agentm and crickets (crickets imports this file). The global `~/.claude/CLAUDE.md` keeps a short rule for every other squash-merge repo.

### Worktrees

**Per-repo carve-out — `agentm` + `crickets` carry a durable opt-in (worktree-native flow, 2026-07-06).** Both repos ship a local, gitignored `.harness/project.json` with `isolation.mode: worktree-per-plan` — the durable authority this doctrine already names, now actually exercised. In those two repos, `/work` auto-spawns a worktree per plan and integrates via an auto-merged PR; every other repo on this machine (and every non-`/work` session in agentm/crickets) keeps the default above — no config, no authority, no auto-spawn. See the vault's `projects/agentm/completed/designs/architecture-governance/worktree-native-verdict-draft.md` memo for the full adjudication; the landed decision lives in crickets' `development-lifecycle` / `developer-safety` / `conventions` designs.

### Refreshing a stale branch — rebase, never back-merge

**In a squash-merge repo, never merge `main` backwards into a branch. Rebase.** Applies to every repo on this device that squash-merges — today `agentm` and `crickets`, whose `main` protection sets `required_status_checks.strict = true` (a branch **must** be up to date before it can merge) and `required_linear_history` (merge commits are barred from `main` outright).

**Why it is not a style preference.** A squashed commit on `main` carries no ancestry link to the branch commits it was built from. Git therefore cannot tell that the squashed commit already contains work the branch has since reverted, and merging `main` backwards re-adds that work **with no conflict and no signal**. The revert is correct; git simply cannot see that the two touched the same change.

**The trap is the default.** `gh pr update-branch` merges the base branch into the PR branch unless told otherwise — its own help text says so. Because `strict` makes the refresh mandatory whenever `main` moves under an open PR, the dangerous command runs by policy rather than by mistake.

- **Refresh with** `gh pr update-branch --rebase <N>`, or `git fetch origin && git rebase origin/main`.
- **Force-pushing your own un-shared branch afterwards is recoverable** → announce + proceed, per the doctrine above.
- **Squash stays.** It gives one commit per plan on `main`, and merge commits are blocked by branch protection anyway.

`development-lifecycle`'s stalled-PR shepherd passes `--rebase` itself; the rule above governs any refresh you run by hand.

**A related consequence, unchanged by that fix:** commit-identity tests still lie about whether a branch has *landed* (`git merge-base --is-ancestor`, subject matching, `merge-tree`). When deciding whether a stale branch is safe to delete, file-level presence on `main` is the only reliable test.

### Merging from a worktree — arm auto-merge, never `--delete-branch`

**Never pass `--delete-branch` (`-d`) to `gh pr merge` from inside a worktree.** Applies to every repo on this device that uses worktrees — today `agentm` and `crickets`.

**What it does.** To delete the *local* branch, `gh` first has to leave it — so it runs `git checkout main && git pull --ff-only` **in the worktree you are standing in**, then deletes the branch you were on. The worktree now holds `refs/heads/main`; its feature branch is gone; the session that spawned it is on `main` without having chosen to be. Seen twice on 2026-09-04 alone, in two different sessions.

**The trap is the default.** `-d` is the obvious flag, and nothing in the flow needs it: both repos set `delete_branch_on_merge`, so GitHub deletes the remote branch itself the moment a PR merges. The only thing `-d` adds is the local `checkout main` — the harmful part.

- **Default: arm auto-merge at open time and walk away** — `gh pr merge --auto --squash <N>` right after `gh pr create`. GitHub merges on green, deletes the remote branch, touches nothing local. This is what `/work` already does, and it is what "auto-merge on green" in the chip-session doctrine below means.
- **A hand merge, when one is actually wanted now:** `gh pr merge --squash <N>`, no `-d`. The worktree and its local branch are cleaned up by worktree teardown, not by the merge.
- **If a worktree is already stranded on `main`:** `git -C <worktree> checkout --detach` frees the ref and loses nothing — the working tree stays put; the slot can then be removed normally.

`development-lifecycle`'s `doctor_worktrees.py` reports a linked worktree holding the integration branch as `stranded-on-main`, and `worktree_shepherd.py` detaches a clean one.

**Why the primary clone does not stop this.** `~/Antigravity/agentm` is deliberately kept detached at `origin/main` — release commits are made there detached and pushed `HEAD:main` — so local `main` is never held anywhere and is always free for a worktree to take. That is fine: a stolen ref never blocks the primary. It just means the guard has to be the rule above, not a failing checkout.

### Background-task chip sessions

A session spun off from a background-task chip (`start_session` on an interactive desktop session, `spawn_task` in a scheduled-task session) carries the same authority as an explicit operator command for the task it names — clicking the chip **is** the "yes, do this" the generic ask-before-every-commit default requires. In any harness-installed repo (signal: `.harness/PLAN.md` or `.harness/ROADMAP.md` present — today `agentm` + `crickets`), a chip-spawned session runs its task to completion under the same recoverable → proceed doctrine as `/work` / `/release` (see the global CLAUDE.md's Push and confirmation): commit, push, open a PR, and — where the worktree-native carve-out already applies (agentm + crickets) — auto-merge on green required checks, then clean up the worktree/branch. Announce each step; don't wait for conversational confirmation on any of it.

Stop and ask only when the task itself hits something in the **Explicit permission required** / **Prohibited** action categories, or the push doctrine's unrecoverable bucket above — the same exceptions that gate `/work`, not a lower bar. When the run finishes, say so and stop; the operator archives the completed plan/PR on their own schedule — don't wait around for that or nudge for it.

Outside a harness-installed repo, a chip-spawned session has no plan/progress safety net to run against — keep the generic ask-before-commit default there.

### GitHub `claude` contributor chip

The user has accepted the residual `claude` entry in `mentionableUsers` / contributor sidebar on `alexherrero/agentm` and `alexherrero/sherwood` (the former from cache lag after a history rewrite, the latter anchored to immutable closed PR #23). Do not propose a GitHub Support ticket, PR deletion, or any further cleanup for this. If the topic comes up again, treat it as resolved unless the user explicitly reopens it.

## Core principles (why the harness looks like this)

See [harness/principles.md](harness/principles.md) for the full reasoning. Short version:

- Context is ephemeral, files are durable.
- Coherence-critical work (coding) should be single-threaded; read-only breadth can fan out.
- Deterministic verification is cheap and truthful; LLM judgment is expensive and sycophantic.
- Adversarial review only finds bugs if the reviewer is primed to assume bugs exist.
- Re-audit the harness whenever the underlying model ships a new version — scaffolding decays.
