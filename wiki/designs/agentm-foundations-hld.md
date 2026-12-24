---
title: Foundations for a useful assistant — AgentM and Crickets
status: launched
seeded: 2026-06-19
approved: 2026-06-20
kind: design
scope: arc
area: shared/foundations
---

> [!NOTE]
> **LAUNCHED (2026-06-20) · locked 2026-06-28 (final AG design sweep).** The live shared-philosophy / foundations parent HLD, lifted into tracked `wiki/designs/` in AG Phase 2. This is the root the agentm and crickets HLDs point *up* at and inherit by reference.

# Foundations for a useful assistant
Artificial Intelligence, and by extension an Agent, must be useful to be worthwhile. Agents are gaining capabilities fast through harnesses like Claude Code or Antigravity. But to be useful to the largest audience, a harness must appeal to large groups. So agents today are versatile tools more than personal, individualized extensions of the person using them.

A useful agent — one that acts as an extension of you — needs to think, remember, and know you. To be engaging, it needs character and attitude. To be helpful, it needs opinions, and to teach what good 'looks like'. A useful agent feels natural to use, and isn't limited by its harness.

Here we discuss the foundations for a useful assistant, inspired by the assistants we've seen in the movies for years that talk, act, and help naturally.


The bedrock the whole system stands on: the beliefs every part holds in common, and how the two halves — agentm (the person) and crickets (its tools) — relate. The agentm and crickets HLDs both point *up* at this doc and inherit it by reference instead of restating it.

## Overview - AgentM and Crickets

AgentM and Crickets represent one vision for a useful assistant. They work together to follow the principles laid out below. These principles are the foundation and inspiration for their designs. By building on this foundation, we get an AI agent that can do real engineering work — steadily, across many sessions, the way a careful engineer works over weeks. 

### Goals - What we're trying to achieve

- **Continuity** — the agent picks up where it left off, even though every session starts with no memory of the last.
- **Trust** — you can believe the output because it was checked.
- **Control** — the human stays in charge of anything hard to undo. The agent moves fast on what's reversible and stops at what isn't.
- **Durability** — the whole thing keeps working as the underlying models change, and stays cheap enough to run all day.

### Foundations - What we build to achieve them

To achieve our goals, we build our foundation around two ideas. A **person** and the **capabilities** they use to get the job done. The person provides persistence: they **remember**, gain **experience** over time, form **opinions** about how work should go, and they wear different hats (**personas**) as needed to do different jobs. The actual capabilities — planning, building, reviewing, releasing — are like tools that a person uses. Stateless by design, but more useful as that person gains experience in how to use them. 

## How agentm and crickets work together

agentm is the stateful person; crickets are its stateless tools. agentm holds everything that persists — the memory of what past sessions learned, the opinions about how work should go, the personas it puts on for different jobs. crickets holds each capability: plan, build, review, release, etc. — abilities the person picks up, uses, and sets down, carrying no state of its own between uses.

The relationship runs strictly one way. A tool **draws on** agentm's memory (what earlier sessions wrote), **follows** agentm's opinions (the gates and conventions the substrate enforces), and is **wielded by** agentm's personas — architect, tech-lead, engineer, reviewer are hats the person wears. crickets may lean on agentm; agentm never leans on crickets. A bare agentm — the memory engine with no tools attached — is whole and runs on its own. The toolbox is the optional part: it can run alone too, but it works best in the hands of agentm, which knows how to use it.

agentm and crickets are built off of this same, shared foundation, inheriting the same beliefs. 

![How agentm and crickets work together: the stateful person — Experience, Memory, Opinions, Personas — and its stateless tools, which draw on, follow, and are wielded by the person, all on a shared foundation](diagrams/foundations-relate.svg)

## Principles

The principles that govern our implementation branch into three groups: shaping the work, trusting the work, and staying in control and current.

![The principle tree: one root belief (P1, context is ephemeral) branching into three groups — Shaping the work (P2 single ownership, P6 snap-together pieces, P7 simplest that works), Trusting the work (P3 checks beat claims, P4 review comes in cold), and Control & currency (P5 human owns the undo, P8 re-audit the scaffold, P9 match model to work). Dashed links show sequencing: checks run before the cold review, and a model change drives both re-audit and re-routing](diagrams/foundations-tree.svg)

Each principle below includes an **explanation** about why we believe it, citations from **prior research and investigations** it is based on, and **examples** of how it shows up in the system (ratified by statements in Appendix A). Source paths are repo-qualified (`agentm:` / `crickets:`) or vault-relative; the full index is in [References](#references).

**P1 · Memory lives on disk, not in the conversation.**
Every session starts blank — on its own, the agent recalls nothing from last time. So anything worth keeping is written to a durable file and read back when the next session begins. Memory lives on disk, written as the agent works and recalled when it returns, the way a careful engineer trusts their notes over their recollection.
*Grounded in [`harness/principles.md` § "State lives on disk, not in context"](#references).*

**P2 · Coherent work is grouped and owned.**
Work that has to hold together in one mind — building a feature, keeping a design straight — suffers when it's split across several hands at once. So each coherent piece has one owner that sees it through. Reading and research can fan out widely; the authoring stays with a single owner. In practice, one session works one task at a time, and the build stops a change that crosses ownership the wrong way.
*Grounded in [`harness/principles.md` § "Single-threaded for coherence, fan-out only for read-only breadth"](#references).*

**P3 · Checks before opinions.**
A test that runs tells you the truth; an AI's "looks good to me" only sounds like it does. So the agent trusts deterministic checks — types, lint, tests, build — ahead of any judgment, its own or another model's. The checks pass before anything counts as done, and a model's review sits on top of them.
*Grounded in [`scripts/check-all.sh` — the deterministic gate battery](#references).*

**P4 · Assume there are bugs.**
A reviewer only finds problems if it goes in expecting them. So review starts from the assumption that the work is flawed and hunts for the flaw — and it has to come back with something concrete, a failing test or an exact line, to count. A review that waves everything through is doing nothing.
*Grounded in [`adversarial-reviewer.md` — the assume-bugs review contract](#references).*

**P5 · The human owns the irreversible.**
The agent should move fast on anything it can undo and stop on anything it can't. The line that matters is recoverability: a change you can roll back, it just makes; a change you can't — rewriting shared history, deleting the only copy of something — it pauses and hands to you. When the answer to "can this be undone?" is no, the human owns the call.
*Grounded in [`recoverability/SKILL.md` § the recoverable-vs-unrecoverable gate](#references).*

**P6 · Build from independent pieces that snap together.**
A part you can add or remove on its own is a part you can understand, test, and replace; one tangled whole is none of those. So the system is built from separate pieces that snap together — the memory engine stands alone, and each capability plugs on beside it, finding the others by name and carrying on when one is missing.
*Grounded in [agentm-hld](agentm-hld.md) — V5 unbundling call.*

**P7 · Prefer the simplest thing that works.**
Reach for the least machinery the job needs, and add more only when the work demands it. This shows up most in what we choose to leave out — splitting the toolbox out of the core, unbundling the phase loop — keeping each piece small enough to hold in your head.
*Grounded in [`harness/principles.md` § "Simplicity first"](#references).*

**P8 · Re-check the scaffolding when the model changes.**
The whole harness is scaffolding shaped around how one model behaves. When the model changes, that shaping can quietly stop helping. So a new model is a cue to re-audit the scaffolding rather than carry it forward on faith — every decision record carries its own "re-check this if…" note for exactly that moment.
*Grounded in [`harness/principles.md` § "Re-audit the harness on every model bump"](#references).*

**P9 · Match the model to the work.**
A capable model doing simple work spends the day's budget for nothing. So the heavy model is saved for planning and judgment, a lighter one runs the long mechanical stretches, and memory loads only what's warm enough to earn its cost. Done right, it's the difference between running for an hour and running all day.
*Grounded in [`heat_policy.py` — the warm-set heat lever](#references).*

*A note on the list:* "work in phases" isn't among these nine — running work in phases is how the person operates, so it lives in the [agentm HLD](agentm-hld.md), not in the shared foundation.

## How it all connects

All nine principles are shared — agentm and crickets stand on every one. But each has a natural home, the place it's mostly lived out. The person (agentm) is where memory, ownership, the checks, and model-routing sit. The tools (crickets) are where *assume there are bugs* and *the human owns the irreversible* turn into real behavior. And a middle group — building from independent pieces, keeping things simple, re-checking the scaffolding — belongs to both, because it's about how the whole thing is built.

![How it all connects: the nine principles as shared bedrock, each with a natural home — agentm carries P1 memory on disk, P2 grouped & owned, P3 checks before opinions, P9 match model to work; jointly held are P6 independent pieces, P7 simplest thing, P8 re-check the scaffold; crickets carries P4 assume there are bugs, P5 human owns the irreversible](diagrams/foundations-synthesis.svg)

These homes are centers of gravity with shared edges. *Checks before opinions* (P3) lives with the person — the checks are agentm's — yet it's a crickets tool, the review phase, that runs them. *The human owns the irreversible* (P5) shows up in a crickets safety gate, while its mirror on the memory side is agentm guarding each write. Where a principle is shared, the tool reaches up to the person for it.

## References

A single primary source per principle, grouped by where it lives today. Repo paths are relative to each repo root; vault paths are relative to `projects/agentm/_harness/` unless noted; a folded decision is cited by the living design that now holds it (the decision lives in that design's amendment log), not by a retired ADR number. These point at today's evidence and will move as the code evolves — the principle is what matters, the citation just shows where it's grounded now.

**agentm repo**
- `harness/principles.md` — memory-on-disk (P1), single ownership (P2), the evaluator section (P3), simplest-thing (P7), re-audit (P8)
- `AGENTS.md` — state-on-disk (P1), single-thread + sub-agent rules (P2), checks-first (P3)
- `scripts/` — `harness_memory.py`, `vault_lock.py`, `harness/skills/memory/scripts/recall.py` (P1); `check-all.sh` (P3); `check-process-seam-import-direction.sh`, `queue_status_lite.py` (P2); `capability_resolver.py` (P6); `heat_policy.py` (P9)
- `wiki/internals/CI-Gates.md`, `Vault-Write-Protocol.md` (P1, P3); `wiki/explanation/How-AgentM-Works.md` (P7, P8)
- [memory-storage-seam](memory-storage-seam.md) (P1 — the storage + write-protocol decisions); [agentm-hld](agentm-hld.md) (P4 phase-gating · P6 unbundling · P9 model-routing); [agentm-foundations-hld](agentm-foundations-hld.md) (P6 crickets-split · P8 the doc + vault-taxonomy conventions); [persona-tier](persona-tier.md) (P8 — the persona tier)

**crickets repo**
- `src/code-review/agents/adversarial-reviewer.md`, `wiki/explanation/Why-Adversarial-Review.md` (P4)
- `src/developer-safety/skills/recoverability/SKILL.md` (P5, primary), `hooks/commit-on-stop/hook.md` (P5)
- `src/development-lifecycle/commands/{work,bugfix,release,review}.md` (P4, P5)
- [crickets-composition](https://github.com/alexherrero/crickets/wiki/crickets-composition) (P6) — the `enhances:` soft-composition design (subsumed `developer-plugin-suite.md`, AG Wave 2)
- [development-lifecycle](https://github.com/alexherrero/crickets/wiki/crickets-development-lifecycle) (P9 — phase-aware model routing) · [build-system](https://github.com/alexherrero/crickets/wiki/crickets-build-system) (P6 — native plugin distribution)

**vault research** (`projects/agentm/`)
- `decisions/` — `autonomous-write-contract.md` (P1, P5), `research-concurrent-vault-writes.md` (P1), `research-multi-developer-vault.md` (P2), `memory-os-architecture-scan.md` (P6), `research-dream-mode-design.md` (P5), `research-token-efficiency-novel.md` (P9), `research-loop-engineering-autonomy.md` (P8)
- `_harness/` research + archives — `R08-storage-and-local-first.md` (P1), `R04-multi-agent-concurrency.md` (P2), `token-efficiency-46/` (P9), the recall-loop and heat-policy PLAN archives (P1, P9)

**global**
- `~/.claude/CLAUDE.md` — push / recoverability doctrine (P5), opusplan routing (P9)

## Amendment log

**2026-12-23 — the worktree guard refuses when it runs out of time (task 235).** The guard resolves the paths in a command and asks git whether a repository is the vault's. A git that took over 5 seconds counted as "not the vault". And on Antigravity a hook that passes 15 seconds is stopped and the command runs, so a slow git, or a command padded with thousands of `cd`s, got a worktree past it. The guard now reads the call first without the disk or git, and a call that makes no worktree passes at once. For one that does, everything after that has 10 seconds together, and then the guard refuses with a reason, on both hosts. No git at all, or an error from git, still allows. *Why not refuse on every failure:* a machine with no git, or a folder that is no repository, would lose worktrees that have nothing to do with the vault. *Re-audit trigger:* a refusal on a repository that is not the vault's, or a host whose limit is under 10 seconds.

**2026-12-22 — the two hooks that judge a tool call run in `agentmd` (task 214).** The vault worktree guard and `verify-dispatch` were shell and PowerShell scripts around Python, so on a machine with no Python the guard let every call through and no project's check ever ran, with nothing said. Both are now `agentmd hook <name>`, in `daemon/internal/guardhook/`, one implementation on every system. What each refuses, runs and prints is held to recorded cases of the scripts, and the guard's reading of a command line was compared with Python's over 220,000 generated ones before the Python went. `verify-dispatch` still finds the project from the edited file; two things about it changed. It asks the disk whether it has reached the home folder, because a home folder reached through a link was walked past. And on Windows each stream keeps its own last 4,500 bytes, where the two were merged. *Why the guard does not read more shell than before:* a refusal on a guess blocks commands that touch no worktree, and the doctor's `vault-worktrees` row names what gets past. *Re-audit trigger:* that row names a worktree a Bash command made.

**2026-08-26 — what per-project install was carrying, re-homed: registration is machine-wide, discovery happens at fire time.** Three hooks the retired `--scope project` path was the sole delivery mechanism for now install once for the machine and resolve the project when they fire: `verify-dispatch` (PostToolUse) runs the **edited file's own** project's `.harness/verify.sh`; `compaction-marker` (PreCompact) appends a marker to the active plan's progress log; `compaction-reanchor` (SessionStart, matcher `compact`) tells a resuming session its conversation was discarded rather than paused. *The pattern this establishes:* a per-project **behaviour** does not require a per-project **installation** — it requires a machine-wide registration plus an honest answer to "which project is this?" at the moment the hook runs. The honest answer is never the cwd: the predecessor hardcoded a cwd-relative `.harness/verify.sh` and worked only because hook and project were installed into the same directory. `verify-dispatch` resolves from the edited file's path; the compaction pair reads the event's `cwd` (DC-6) and asks the process seam. *Why not extend `install.sh` to register them:* it needs no extension — the existing hook-bundle mechanism (`harness/hooks/<name>/` + fragments, merged by `_agentm_merge_user_hook_fragments`, which rewrites each command to its absolute installed path) already does exactly this, so all three are additive and the installer was untouched. *Why the compaction marker writes through `write-state` rather than appending:* the resolved log may live in the vault, where a direct append bypasses `vault_lock.atomic_write` and can race the daemon. *A guard deliberately not built:* enforcing `supported_hosts` at install time was investigated and rejected — the machine-wide install has no Antigravity primitives destination, so filtering an antigravity-only primitive out of `~/.claude/` would deliver it nowhere rather than correctly; the missing piece is a delivery path, not a filter. *Re-audit triggers:* a fourth hook needing per-project behaviour that cannot resolve its project from either an edited file or the event cwd; an Antigravity primitives delivery path arriving, which makes the host filter meaningful for the first time; `supported_hosts` acquiring a reader in agentm (today it has none — only two writes in `persona_compile.py`).

**2026-08-24 — the per-project install is retired; AgentM installs machine-wide and nowhere else.** `install.sh --scope project` — the historical default, which copied a `.claude/` / `.harness/` / `.agents/` tree into each target repo — is deleted along with the code implementing it, the tests exercising it, the templates it delivered, the CI gates guarding those templates, and the docs describing it. `install.sh` drops 1336 → 764 lines and `install.ps1` 704 → 244. There is one install location, `$AGENTM_INSTALL_PREFIX` (default `~/.claude/`), and one command: re-running the installer *is* the refresh, so `--update` retires with it. `--scope`, `--update` and `--hooks` **fail** rather than being ignored, each naming its replacement — a stale caller passing one is announcing an expectation the installer no longer meets, and a silent no-op would let that ride until something downstream broke. *Why not keep per-project as a supported exception:* it was the documented default while being the path almost nobody wanted, so it carried the maintenance weight of a first-class mode — two delivery mechanisms with different on-disk shapes, a migration tool, a parity surface — to serve cases (team dotfiles, pinned config) that a machine-wide install plus per-project *state* already covers. *Why not a deprecation window:* nothing outside this machine consumes the installer, so a shim would have been ceremony with no beneficiary. *What this amendment reconciles in the body above:* the installer-boundary invariant still holds, but its enforcement moved — the copy-time `ensure_boundary_src` guard lived inside the `cp_managed` / `cp_user` helpers that existed only to serve per-project copying, so it went with them; the boundary is now asserted by the smoke suites' leak checks, which fail if this repo's own tooling or `wiki/` appears in a scratch install. *Re-audit triggers:* a genuine multi-tenant or CI-runner case where one machine must host two different AgentM versions simultaneously (the one scenario per-project scope actually solved); a host that stops supporting a user-level customization directory.

**2026-06-30 — Decisions section retired: taxonomy reduced from seven sections to six (machine-wide).** Once the ADR model retired and decisions moved into living-design amendment logs, the `decisions/` section held no surviving artifact class — so it is removed from the taxonomy, not kept as an empty slot. The body above now reads six sections (How-to · Reference · Architecture · Designs · Explanation · Operational; Architecture + Operational conditional). The shared scaffolder, the convention spec (`harness/documentation.md`), `check-wiki.py`'s folder map, and the project templates drop `decisions/` in the same pass; agentm + crickets delete their (already-empty) `wiki/decisions/` tombstones. *Why not keep an empty Decisions slot:* a permanently-empty always-present section is documentation drift that misleads every reader and re-scaffolds itself — the crickets [conventions](https://github.com/alexherrero/crickets/wiki/crickets-conventions) ADR-0020 re-audit trigger ("a universally-empty section — drop it") names exactly this case. *Why not a transient redirect stub:* the AG design-doc resolved (2026-06-19) the stub is only a revert-anchor, never the end-state; this finishes that migration tail. *Re-audit trigger:* a new durable decision-artifact class with no living-design home (re-add a section); a host that reintroduces the ADR model as the operator's default.

**2026-06-28 — lock-down sweep (operator review).** Sized the three diagrams (`width`/`height` so they render large like the other designs); made each P-by-P **grounding link specific** — it now names the section within its source (e.g. `principles.md` § "State lives on disk") rather than the bare file; reworked **References** to point at the living designs (whose amendment logs hold the former-ADR decisions) instead of citing retired ADR numbers; and reordered this log newest-first. *Presentation + citation hygiene only — no change to the principles or the model.*

**2026-06-24 — subsumed the agentm documentation-convention design (`seven-section-convergence.md`) into this shared root (AG Wave 2, move-and-retire).** That living design — itself the home of the folded agentm ADRs **0002** (documentation convention) and **0004** (Diátaxis spec) — is deleted; git retains the full convergence narrative. The shared documentation convention now lives here.

**The documentation convention (shared, current truth).** Both repos keep a narrative wiki at `wiki/`, organized by the **six-section taxonomy** — How-to · Reference · Architecture · Designs · Explanation · Operational (four always-present; Architecture conditional on a `wiki/architecture.yml` manifest, Operational conditional on non-public visibility; Tutorials fold into How-to). **The taxonomy is authoritative in the crickets [conventions](https://github.com/alexherrero/crickets/wiki/crickets-conventions) `documentation` domain — that is the single source for any conflict;** agentm follows it, and its `scripts/check-wiki.py` enforces the same six-folder map. There is **no `decisions/` section:** the agentm/crickets ADR model is retired and the section retired with it — a new decision amends the relevant living design, not a new record (this fold is itself an instance; the taxonomy dropped from seven sections to six in the 2026-06-30 pass below). Four agentm invariants carry forward: phase-boundary `documenter` writes (never inline — the rule against defensive documentation); the **installer boundary** (`install.sh` / `install.ps1` copy only from `harness/` + `adapters/` + `templates/`, never this repo's own `wiki/` / `scripts/` / CI, asserted by the smoke suites' leak checks — the copy-time `ensure_boundary_src` guard retired with the per-project copy helpers it lived in; see the 2026-08-24 amendment); the dumb-mirror GitHub-Wiki sync (the repo is source of truth); and deterministic structural lint over LLM judgment (`check-wiki.py`, [P3](#principles)). agentm's duplicate four-mode `diataxis-author` copy was retired toward crickets' canonical `wiki` plugin (graceful-skip when absent); the skill internals live in the crickets [wiki](https://github.com/alexherrero/crickets/wiki/crickets-wiki) design.

The two decisions this convention folded in (preserved with decision + why-not + re-audit; the "ADR" labels are historical — these are living-design entries, not records to amend):

- **Documentation convention (2026-04-01; was ADR 0002).** A narrative wiki at `wiki/` with `CamelCase-With-Dashes.md` globally-unique filenames and the four invariants above. *Why not docs-alongside-code:* the implementer biases toward confirming the plan, not describing what shipped, and it bloats implementer context. *Why not a single `DOCS.md` / auto-generated-from-code / YAML-status-frontmatter:* doesn't scale / humans can't freely edit / overhead nobody maintains. *Key assumption:* target projects want a wiki-shaped narrative; unused sections may collapse to a `README.md` pointer, but the frame stays for cross-project navigability.
- **Diátaxis spec → seven-section convergence (2026-04-21, amended 2026-06-11; was ADR 0004).** Replaced the audience-based four-subdir split with an intent-based Diátaxis split (tutorial / how-to / reference / explanation) + the deterministic `check-wiki.py` lint + mode-aware `documenter` writes; then converged 2026-06-11 onto the seven-section frame (since reduced to six — see the 2026-06-30 entry below) (matching crickets' standardized taxonomy that agentm's gate already enforced — the duplicate four-mode `diataxis-author` copy retired toward crickets in the same pass). *Why not the audience model:* every page ended up simultaneously reference + how-to + explanation, optimizing for none; intent (learn / do / look-up / understand) is how readers and agents actually navigate. *Why not LLM-judged quality:* structural lints catch ≥80% of authoring mistakes deterministically; the rest stays a human call. *Re-audit trigger:* a model bump that changes how agents consume mode-separated docs; a sixth documentation surface asserting a different taxonomy (reconcile to the crickets `documentation` domain, which is authoritative).

**2026-06-24 — folded ADR 0010 (MemoryVault internal taxonomy) into this design (AG ADR-migration tail, move-and-retire).** The held ADR 0010 resolved (design-doc amendment 2026-06-24) and folds here alongside the documentation convention — agentm's two "what-goes-where" taxonomies (the wiki seven-section frame above; the MemoryVault folder frame below) now share this conventions root. *(Its brief named `seven-section-convergence.md`, the doc-convention design since subsumed into this root, so 0010 lands here too.)*

**0010 — MemoryVault internal taxonomy (2026-06-05; amended 2026-06-18, V5-3).** The vault has four top-level areas with fixed semantics: **`personal/`** (the operator's cross-cutting personal data — preferences, domains, inbox, and the always-injected `_always-load/` subset; *not* project-keyed), **`projects/<slug>/`** (per-project work memory — `_harness/`, `decisions/`, `conventions/`, `wiki-style/`, `_index.md`; the `projects/_global/` pseudo-project holds on-demand cross-project globals), **`_idea-incubator/`** (pre-project ideas/research), **`_meta/`** (vault infrastructure — embeddings, indexes, backups, manifests). The governing rule: **anything project-keyed — including `_global` — lives under the top-level `projects/` root; never nest `projects/` under `personal/`** (project-keyed and personal are distinct axes, scoped through the one read path `_vault_projects_dir()`). The cross-project "house voice" lives in `projects/_global/wiki-style/`, **not** `_always-load/` (which auto-injects into *every* session — the context tax the on-demand global voice was designed to remove). *Updated 2026-07-05 (PLAN-r3-voice-mechanism task 3):* the base-voice source `docs-prose-style.md` no longer seeds `_always-load/` either — it demoted to `projects/_global/wiki-style/` alongside the other genre refinements, and a new ~15-line `voice-kernel.md` entry (the sound-like-the-operator essence + top anti-slop tells + a library index) is the only voice content still always-loaded. See crickets [wiki](https://github.com/alexherrero/crickets/wiki/crickets-wiki)'s 2026-07-05 amendment for the full cascade. *Why not nest project-keyed stores under `personal/`:* it conflates two unrelated axes (is-private? / is-project-scoped?) into one path segment and forks the projects root in two, so a reader scanning a project's memory misses half of it. *Re-audit triggers:* a vault-root rename (the `personal-private/` → `personal/` rename already fired this in V5-3, agentm v5.3.0 `053217b`, applied in lockstep across the vault dir + `_ALWAYS_LOAD_REL` + all path refs); any new vault-rename migration; agentm V6 indexed-recall (when the global tier becomes vector-discovered, "lives under `projects/_global/`" becomes a provenance tag, not a read path). *(`resolve_documenter_context()` returns `None` post-V5-3; documenter context is now provided by the V5-9 MCP memory server — the taxonomy itself is unchanged.)*

**2026-06-24 — folded ADRs 0003 / 0005 / 0006 / 0008 into this design (AG Phase 4, move-and-retire).**

**0003 — GitHub ProjectsV2 ownership and linking (2026-04-21).** Two-call flow: create the issue, then `gh project item-add` to classify it. `@me` must be passed literally (not interpolatable by the CLI); the `repo` field is the audit anchor for cross-project tracing. Why not a single GQL call: GitHub's API has no one-shot create-and-classify; the two-call split is required, not convenience. *Re-audit trigger:* if GitHub adds one-shot create-and-classify to the GQL API.

**0005 — Drop Codex adapter support (2026-05-11).** Scope the adapter layer to three hosts — Claude / Gemini / Antigravity — at v1.0.0. The managed-parents wipe model is incompatible with Codex's execution model. Why not retain Codex: no active users; maintenance cost is disproportionate; three adapters cover the model-family diversity goal. *Re-audit trigger:* if Codex or an equivalent OpenAI-hosted agent executor re-enters active use.

**0006 — Crickets split: personal customizations into a sibling repo (2026-05-12).** Personal skills, sub-agents, hooks, slash commands, and the phase loop live in the sibling [`crickets`](https://github.com/alexherrero/crickets) repo. agentm exports byte-identical `lib/` and `install/` stubs. PII guardrails and the soft-dependency pattern (agentm works without crickets; crickets requires agentm) are the interface contract. Why not monorepo: agentm is the public harness; personal customizations are private; separation enforces the clean interface and prevents accidental PII leakage. *Cross-repo:* crickets side of this decision lives in the [Crickets HLD](https://github.com/alexherrero/crickets/wiki/crickets-hld). *Re-audit trigger:* if the soft-dependency pattern causes installation friction or the byte-identical stubs drift.

**0008 — Project surface split: agentm → #2, crickets → #5 (2026-06-03).** Two separate GitHub Projects boards; cross-repo dependencies expressed via the issue graph, not board membership; operator-personal issues stay in agentm#2. Why not a single board: the two projects have different audiences and lifecycles; one board hides crickets work behind agentm noise. *Cross-repo:* the crickets board and its depth convention live in the [Crickets GitHub Projects design](https://github.com/alexherrero/crickets/wiki/crickets-github-projects). *Re-audit trigger:* if the two boards diverge in tooling or the cross-repo issue graph becomes unmanageable.

**2026-06-20 — lifted + launched (AG Phase 2, A0/A1).** Lifted into tracked `wiki/designs/` and flipped `status: proposed → launched`. Stamped the AG governance frontmatter: `kind: design`, `scope: arc`, `area: shared/foundations` — **area-only, no `governs:`**: the shared-philosophy root governs no code (it's reached by area, not by file glob), per the [area taxonomy](Design-Governance). *Re-audit trigger satisfied:* status flipped at the lift. (Area reconciled 2026-06-21 from the placeholder `foundations`/`harness/principles.md` stamp to the canonical two-level vocab.)

**2026-06-20 — authored, reviewed, and finalized.**

Authored 2026-06-19 from the ratified shared-philosophy Overview (design-doc Appendix A) and a two-round read-only grounding sweep (readers + a completeness critic), then taken through operator review to a vision-led voice. The nine principles **P1–P9** each carry a plain-English explanation and a single reference into the index; the three diagrams (relate, foundation-tree, synthesis) are hand-authored vector SVGs under `diagrams/`.

Key calls preserved through review: the agentm/crickets **primary-home banding** in the synthesis diagram (agentm carries P1/P2/P3/P9, jointly-held P6/P7/P8, crickets carries P4/P5); and the honesty flags — **P7** (simplest thing) is thinly-established, **P8** (re-check scaffolding) is manual discipline with no enforcing CI gate, and **P3**'s gate count is reconciled to **22** against `check-all.sh` (16 `check-*` + 4 `verify-*` + unit tests + adapter validation). The generalized voice lessons from the operator's rewrite were captured in the always-load `docs-prose-style.md` and carried into the agentm + crickets passes.

**Approved 2026-06-20** (frontmatter `approved: 2026-06-20`); `status` stays `proposed` until the Phase-1 lift into tracked `wiki/designs/` flips it to `launched`. **Re-audit triggers:** flip `status` at the lift; re-confirm the primary-home banding against the agentm + crickets HLDs (they must not contradict it); re-count P3's gates if `check-all.sh` changes; the references are deliberately thin and expected to be replaced as the code moves.
