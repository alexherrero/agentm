---
title: AgentM — High Level Design
status: launched
seeded: 2026-06-19
approved: 2026-06-20
kind: design
scope: arc
area: agentm/architecture
governs:
  - scripts/**
succeeds: memory-os-architecture.md  # the V5 HLD, vault-archived 2026-06-24 (AG Wave 2); see References → Evolution arc
children:
  - agentm-memory-system.md
  - memory-storage-seam.md
  - agentm-experience-and-dreaming.md
  - agentm-opinions-and-gates.md
  - agentm-opinion-registry.md
  - agentm-personas.md
  - persona-tier.md
  - agentm-persona-activation.md
  - agentm-model-effort-routing.md
  - agentm-runner.md
  - agentm-goal-contract.md
  - agentm-memory-index.md
  - agentm-recall-trace.md
  - agentm-autonomy.md
---

> [!NOTE]
> **LAUNCHED (2026-06-20) · locked 2026-06-28 (final AG design sweep).** The live agentm parent HLD, lifted into tracked `wiki/designs/` in AG Phase 2, **succeeding** the former `memory-os-architecture.md` V5 HLD (vault-archived 2026-06-24, AG Wave 2; crickets' up-links repointed here — see References → Evolution arc). Framed around the four [Foundations](agentm-foundations-hld.md) pillars; the deep mechanics of each live in the child designs (all **content-final 2026-06-24**, lifted AG Phase 3). Built on design-doc Appendix B. Diagrams are hand-authored vector images under `diagrams/`, matching Foundations.

# AgentM — the part of the assistant that's yours

A useful assistant feels like an extension of you — it remembers, it has opinions, it knows how you like to work (the [Foundations](agentm-foundations-hld.md) make that case). agentm is the part that makes it true. It's the **person**: the stateful core that carries the memory, builds experience, forms opinions, and wears different hats for different jobs. Everything that persists lives here. The capabilities it uses to get work done — planning, building, reviewing — are tools ([crickets](https://github.com/alexherrero/crickets/wiki/crickets-hld)); agentm is who picks them up, and who remembers what happened once they're set down.

This doc is about agentm's insides: the four pillars it's built from, the components that make each one real, and how they fit together. The beliefs underneath it live up in the [Foundations](agentm-foundations-hld.md).

## What agentm is for

agentm carries the goals the whole system shares — continuity, trust, control, durability (see the [Foundations](agentm-foundations-hld.md)) — and adds one that's its own:

- **Growth** — agentm doesn't only persist, it accumulates. Today that means more memory: the corpus grows into a usable record. Sharper opinions and more hats to wear are the designed next step, not today's truth. The tools stay fixed; the person compounds with use — first by remembering more, in time by sharpening how it works.

Everything below serves that: a durable place to keep what's learned, sound judgment about how to use it, and a way to get better with every session.

## The four pillars

agentm-the-person is built from four pillars — the same four the [Foundations](agentm-foundations-hld.md) name: **Experience**, **Memory**, **Opinions**, and **Personas**. Each is an idea, and each is made real by a handful of named components. This doc names those components, shows how they fit, and flags where each touches crickets; the deep mechanics of each pillar live in a child design, linked at the end of its section so this stays readable.

The shape of it — the person and its four pillars, the tools, and the foundation they share:

![How agentm and crickets relate: the stateful person — its four pillars Experience, Memory, Opinions, Personas — running on the shared foundation, with the stateless tools drawing on Memory, following Opinions, and wielded by Personas](diagrams/agentm-relate.svg)

Each pillar, and the components that make it real:

![The four pillars and the components that make each one real: Experience (reflection, scheduled learning, heat policy, idea incubation, import watchlist, the runner, dreaming), Memory (memory engine, storage seam, resolution plane, backends, write protocol, recall loop, harness-state I/O, MCP server), Opinions (what done/good/efficient looks like, how we engineer), Personas (the persona tier, brain + the roster, the persona gate)](diagrams/agentm-pillars.svg)

*The four pillars and the components that make each one real. (How each pillar relates to crickets is described per pillar below.)*

### Memory — what it has learned

The durable record: everything agentm knows, kept on disk so it survives a session ending. This is the largest pillar and the ground the other three stand on. Its discipline is **one port** — every caller reaches storage the same way, through a single seam. *(As-built: **V5-14** shipped 2026-07-06 — memory entries and the MCP server now route through the seam too, closing the two write paths that used to reach around it.)*

**Components:**
- **Memory engine** — the verbs (`save` · `recall` · `forget`) and the cross-cutting logic that lives exactly once (idempotency, content-hash CAS, soft-delete, token-budgeted recall, link integrity).
- **Storage seam** — the one port to disk: a `StorageBackend` contract, a registry, an opaque `Locator`, and a three-tier storage taxonomy (source / shared-abstracts / local-index).
- **Resolution plane** — finds the store without naming it: the config, the `vault_path()` resolver, the selector, and two independent capability mechanisms (a request-guard and an availability-query).
- **Backends** — interchangeable adapters behind the seam: **device-local** (agentm's default) and **obsidian-vault** (a crickets plugin — the live vault). The seam is open: **more backends can be added** by implementing the same contract (a different store, or a different sync layer), with nothing above the seam changing.
- **Write protocol** — concurrency-safe writes: atomic-write + a per-vault mutex + content-hash compare-and-swap, coordinated by primitives with no daemon.
- **Recall loop** — two hooks (session-start always-load + a per-prompt five-step search), token-budgeted, over a device-local vector index.
- **Harness-state I/O** — plan/progress/feature state, backend-aware, reaching disk the same way memory does.
- **MCP server** — an opt-in inbound adapter so external clients can reach the same engine.

**How they fit:** everything points inward to the seam — engine → resolution → seam → backend — and nothing in the substrate depends on a backend or a tool below it.

**Where it touches crickets:** the `obsidian-vault` backend ships as a crickets plugin, depending one-way *up* on the seam; harness-state is shared with crickets' phase tools; and the availability-query is the runtime half of crickets' `enhances:` composition.

*Detail — the seam contract, the write protocol, the recall loop, the storage-serving layers, and the memory layers — in the [Memory System design](agentm-memory-system.md).*

### Experience — what's worked before, and what's worth knowing

How the person learns, in two directions. **Backward:** it learns from its own past — every finished session leaves something behind. **Forward:** on a schedule (when configured), it goes out and learns from the world — the sources you favour, the web — and surfaces what's worth knowing back to you.

**Components:**
- **Reflection** *(backward)* — mines a finished session's transcript for durable preferences, workflows, and fixes (the night's lesson compile, over the day's transcripts and the traces a Stop-event hook keeps).
- **Scheduled learning** *(forward — built as the weekly field brief)* — once a week it searches the web and the sources you favour for what is new in agent harnesses, memory, automation and skills, ranks it against the work in flight, and writes one note, and an email, for you to read; you keep what is worth keeping. It replaced the first version, forward learning, on 2026-10-03. Beside it, the **import watchlist** (adapt-don't-import: a rubric plus a judge sub-agent) screens external *skills* worth borrowing.
- **The runner** *(the background-job executor)* — what lets the weekly field brief, and other upkeep, run on a schedule (fired by the host's scheduler) rather than only as in-session hooks. *(Its own [Runner design](agentm-runner.md).)*
- **Heat policy** — curates which memories load every session, promoting frequently-hit ones and demoting cold ones.
- **Idea incubation** — captures a half-formed idea as a skeleton a researcher sub-agent later fills.
- **Dreaming** *(designed, not built)* — a scheduled whole-corpus consolidation pass; the design is locked, the build is still ahead.

**How they fit:** backward learning runs at night, over the day's sessions (reflection → Memory / incubation / watchlist); the weekly field brief runs on the runner (out to the sources you favour → surfaced to you); heat curation keeps the always-load set lean; dreaming (future) would consolidate the whole corpus.

**Where it touches crickets:** lightly — the sub-agents run inside the harness, and the field brief reaches *out* to sources rather than into crickets. The Experience pillar keeps working on a bare agentm.

*Detail — backward vs. forward experience, the runner, the weekly field brief, the import watchlist, the heat thresholds, incubation, and the full dream-mode design — in the [Experience & Dreaming design](agentm-experience-and-dreaming.md).*

### Opinions — how things should go

agentm's opinions are **abstract, named buckets of opinionated knowledge** — what good work looks like, captured once and given a name. They stay deliberately abstract: an opinion doesn't reach into any tool. A capability **asks for an opinion by name** and uses it to inform what it does. One opinion can serve many tools, and an opinion can sharpen over time without touching a single tool.

**The surfaces** — the named opinions agentm holds today, or means to:
- **What "done" looks like** — completeness: *is the work actually finished?* The most deterministic surface; it confirms against a checklist. Its implementation is the **check battery** — the gates that must pass — plus the written conventions for shape.
- **What "good" looks like** — quality: *is the work well done?* Confirmed by **adversarial review** — a fresh, skeptical pass that assumes there are flaws and goes looking for them.
- **What's efficient** — cost: *do the work cheaply when you can,* without giving up too much quality. Don't spend tokens (or time) the job doesn't need.
- **How we engineer** — process: the **phase discipline**, how **bugs get fixed** (the bugfix track), and how to **size the approach to the work** — a small change needs only a plan, a large one needs a design, a huge one needs an architecture pass before any design.

Beyond these four, the catalog also holds **recoverable** (can it be undone?), **private** (safe to commit/share?), **ready** (ready to ship to real users?), **simple** (the simplest thing that works?), and **worth-knowing** (worth remembering or surfacing?) — same shape, each a named standard a tool asks for; the full set is in the [Opinions design](agentm-opinions-and-gates.md).

**How they fit:** each surface is a named bucket a capability can ask for; together they answer "should this proceed, and is it good enough?" at the moments that matter. The buckets are independent — a tool might consult *done* and *efficient* but not *good*.

**Where it touches crickets:** by request, not by wiring. A crickets tool **names the opinion it needs** — `done`, `good`, `efficient`, the engineering process — and the substrate hands back the opinionated knowledge; the tool stays free to act on it. (The check battery does run inside crickets' review/release phases, and the phase commands are crickets — but those are one surface's implementation, not the pillar.)

*Detail — each surface, the request-by-name model, the gate inventory behind "done," the adversarial-review contract behind "good," the efficiency budget, and the system-sizing ladder (plan → design → architecture) — in the [Opinions design](agentm-opinions-and-gates.md).*

### Personas — the hats it wears

The top tier: a persona is a **stance the person takes for a job** — a named "who" that composes capabilities, leans on the Opinions it needs, and stands on the memory underneath. Define it once; launch it several ways.

**A persona declares:**
- **its stance** — the cross-capability judgment it makes (this is also what tells a persona apart from a plain tool);
- **what it composes** — the capabilities (crickets tools) it wields, named by `enhances:`;
- **which Opinions it leans on** — the Engineer leans on *what "done" looks like*; the Reviewer on *what "good" looks like*;
- **how it's adopted** — a persona is either **explicitly launched** in a mode it declares (not all support all), or **automatically adopted** when the work calls for it. The launch modes: **sub-agent** (scoped, returns a result), **interactive session** (you talk to it in that stance), **loop** (a cadence, `/loop`), **goal** (autonomous toward a goal, `/goal`). Automatic adoption means a crickets workflow puts the fitting persona on for a step (the work phase adopts the Engineer, the review phase the Reviewer), or agentm detects the need mid-conversation and adopts it on the spot.
- **its tier** — the model + reasoning-effort tier it runs at (T0 Mechanical … T4 Deep), from the [model + effort routing](agentm-model-effort-routing.md) scale (research/audit → T4, roadmap → T3, planning/design → T2, the worker → T1). The `tier:` manifest axis is what makes the right model run each job automatically.

**Memory is the pseudo-persona beneath them all.** `brain` isn't a peer in the roster — it sits *under* every persona, giving each one the memory it stands on. Every other persona is, in effect, "Memory + a stance."

**The roster** (the person's hats — Memory and the Planner seed exist today; the rest are designed):

| Persona | Stance | Leans on | Natural modes |
|---|---|---|---|
| *Memory* (pseudo) | keep the record true, under all personas | — | always-on |
| **Planner** (TPM) | turn intent into a plan and a board | how we engineer | loop · sub-agent |
| **Architect** | shape the broad picture *across* systems — the HLD/architecture pass | how we engineer | interactive · goal |
| **Designer** | design a *single* system in depth before it's built | how we engineer | interactive · goal |
| **Tech-Lead** | hold the technical bar across the work | done · good | interactive · sub-agent |
| **Engineer** (worker) | build the thing | done · efficient | goal · interactive |
| **Reviewer** | assume it's broken, find the flaw | good | sub-agent |
| **Operator** | run things and report — makes no changes | — | loop · sub-agent |
| **Troubleshooter / SRE** | diagnose failures in complex systems | good · how we engineer | interactive · sub-agent |
| **Researcher** | go learn what we don't know | what's worth knowing | goal · loop |
| **Maintainer** | keep the house clean (deps, docs, drift) | done | loop |

*Scope separates **Architect** from **Designer**: the Architect zooms out (the broad picture across systems — an HLD/architecture pass), the Designer zooms in (one system's design). They are the top two rungs of the engineering-sizing ladder — plan → design → architecture.*

**There is no separate "role."** A role *is* a persona. crickets provides the **tools** and the **packages** that bundle them; a package named after the persona that usually wields it (a "worker" bundle) can *look* like a role, but it's only a correlation of tools. The stance lives in the agentm persona; the tools live in crickets. *(This resolves the persona-vs-role question deferred in design-doc §9.6.)*

**The persona gate** (`check-personas.py`) keeps a persona honest: it hard-requires only substrate-native primitives (`requires ⊆ substrate`) and carries no always-load weight — so it composes capabilities without becoming a layer everything else depends on.

**Where it touches crickets:** a persona composes crickets tools by name (`enhances:`) — lighting up richer behavior when a tool is present and degrading gracefully when it's absent — while hard-requiring only the substrate. And a crickets workflow can **adopt** a persona for a step (the Engineer for the work phase, the Reviewer for review), so the right stance and the right tool meet at the moment of use.

*Detail — each persona's composition, the launch-mode mechanics, the role-is-a-persona resolution, and the cross-capability-judgment discriminator — in the [Personas design](agentm-personas.md).*

## How the pillars fit together

The four feed each other. **Experience** writes into **Memory** and, over time, sharpens **Opinions**; **Opinions** inform what Experience keeps and what any tool does, on request; **Personas** sit on top and wield all three plus the tools. **Memory** is the ground the other three stand on — lose it and the person forgets, and the rest has nothing to act on.

One rule holds across all four: the dependency arrow points one way. The pillars and their components rest on the substrate; crickets tools reach *up* into the pillars — drawing on Memory, asking Opinions by name, wielded by Personas — and the substrate reaches for nothing below it. A bare agentm — all four pillars, no tools bolted on — is whole on its own.

## How it is installed

agentm runs from a released package, never from the clone it was built in. A release is one archive, checked against its checksum and unpacked to `~/.local/share/agentm/releases/<version>/`. The package also carries `AGENTS.md`, the rules an agent works under, so a project that runs on agentm imports them from `current`, where an update reaches them. `current` is a link to the release in use, and everything reads through it:

- **Hooks, skills and jobs** find the engine with one lookup: `AGENTM_HOME`, then `current`. The hooks run in `agentmd`, which has the rule in Go. The skills, the jobs and crickets' plugins use `harness/hooks/lib/locate-agentm.sh` or its Python and PowerShell twins. One set of cases holds all four. An `AGENTM_HOME` that is wrong is an error, and there is no third place: the installer records no clone, and nothing looks for one.
- **Claude Code** reads the `agentm` plugin from a directory marketplace at `current/claude`. The plugin holds the hooks, the skills and the agent, and no engine code. Pointing `current` at another release moves all of them together.
- **Antigravity** gets a plugin whose handlers run the same hooks, `agentmd hook <name>`, through `current`. The plugin and AgentM's section of `~/.gemini/GEMINI.md` are made when the release is built and sit in it at `antigravity/`; the updater hands over the first and writes the second.
- **The daemon** is copied out of the release into `~/.local/bin`, so a rollback takes it back too. It runs as a login service, a launchd agent on macOS and the release's systemd user unit on Linux, which every install and update writes where there is none, starts where it is not running and restarts when its binary changed. They then wait for `/health` and register the memory tools with Claude Code and Antigravity. `agentm-update --uninstall` undoes both.
- **The memory folder** is `~/agentm-memory`, or the one `--memory-folder` names, set only where no folder is. An existing setting is never changed. Nothing on the install path needs PyYAML.
- **The runner's** jobs and history are this machine's, in `~/.agentm/runner` ([Runner](agentm-runner.md)).
- **What is running** is the release `current` names. `agentmd status`, the doctor's `install-release` row and each runner cycle report its version from its `VERSION` file.

`agentm-update` installs, selects, rolls back and uninstalls. It is `agentmd update`, and starts no Python on a machine that runs no background jobs, and nor does the one-line install that fetches it: `~/.local/bin/agentm-update` is a short `sh` file that calls it. An older release that ships its own `scripts/agentm_update.py` takes that one back with it. The one in v10.30.1 is the way here from the releases before: it checks this release's downloads and runs its `agentmd update`. A candidate and the release it becomes are the same files: the version inside is plain, and only the git tag carries a candidate number. CI installs the package into a fresh HOME with no clone, on macOS and Linux, and runs every hook, a runner pass and a memory round trip.

A change is tried before it is released, in two places that are not the installed copy ([Try a change before it is released](../how-to/Develop-And-Release.md)):

- **A dev session** (`scripts/dev_session.py`) runs working copies in one folder: Claude Code's local-scope plugin settings load the dev plugins there and the released ones everywhere else, and the session's environment points at a vault, index, daemon port and engine state of its own. Antigravity, which has no per-folder setting, gets the dev plugins in a scratch HOME. The resolvers themselves refuse the live vault, index and port whenever `AGENTM_HOME` names a working copy (a tree with `.git`), in Python and in the daemon's config loader alike, so a command typed by hand in that shell is covered as well as a hook.
- **A candidate** (`scripts/candidate_test.py`) is the tagged package, installed into scratch HOMEs and checked: a clean install, every hook, every job once, plan resolution, a memory round trip, an upgrade from the current release and a rollback. launchd is stubbed throughout, because it is per user, not per HOME.

CI also runs each repository's change against the other's latest release: here, the suites that drive crickets' code, with crickets `stable` beside the checkout.

## References

The component-level sources now live in each pillar's child design (linked above). This parent keeps the high-level map.

**Child designs**
- [Memory System](agentm-memory-system.md) — the seam, backends, write protocol, recall loop, storage layers, V5-14
- [Memory↔Storage Seam](memory-storage-seam.md) — the storage contract (seam verbs, `Locator` guards, tiers), backends, V5-0 write protocol, routing plane, backend-aware harness state
- [Experience & Dreaming](agentm-experience-and-dreaming.md) — reflection, heat, incubation, adapt-watchlist, dreaming
- [Opinions & Gates](agentm-opinions-and-gates.md) — the check battery, conventions, phase discipline
- [Opinion registry](agentm-opinion-registry.md) — the request-by-name resolver, the nine-opinion catalog, the entry schema
- [Personas](agentm-personas.md) — the persona tier, the gate, the full ~11-persona roster
- [The persona tier](persona-tier.md) — the third classification above the substrate/plugin binary (the decision lives in its amendment log)
- [Persona activation](agentm-persona-activation.md) — selecting + adopting a persona at runtime; persona-tier's build-part 3
- [Model + effort routing](agentm-model-effort-routing.md) — the model × effort tier scale (T0…T4, Claude + Gemini), the persona→tier map, the `tier:` manifest axis
- [Runner](agentm-runner.md) — the standalone background-job executor: rides the hosts' built-in scheduled tasks, routes writes by ownership tier, reports to the digest
- [Goal contract](agentm-goal-contract.md) — the contract a persona rides the host's autonomous run under: done-determination, anti-gaming, the convergence bound, the four exits
- [Memory index](agentm-memory-index.md) — the V6-11 SQLite metadata table for hybrid SQL+vector recall, plus the build-from-source (cold-start) path
- [Recall trace](agentm-recall-trace.md) — why a memory surfaced: the score breakdown behind each recall hit, kept in the ledger after the session ends
- [Autonomy — observability ledger and console](agentm-autonomy.md) — the Autonomy arc's telemetry substrate: a device-local spend ledger, a deterministic console, and a digest ladder; evolved from the budget-governor draft after enforcement was dropped in favor of the subscription window's own rate limit

**Anchors**
- design-doc **Appendix B** — the ratified agentm Overview this HLD expands (the input spec, not a sibling HLD)
- [Foundations HLD](agentm-foundations-hld.md) — the four pillars and shared beliefs, inherited by reference
**Evolution arc (V1→V8)** — the version ladder, retained here as the live spine (the standalone `agent-memory-evolution.md`, `memory-os-architecture.md`, and `device-wide-architecture.md` HLDs were vault-archived 2026-06-24, AG Wave 2; full text in `<vault>/_vault-archive/ag-design-history/`):

- **V1 — ContextVault (local, manual):** hand-written markdown pasted into prompts; the agent started blank each session.
- **V2 — Harness workflow state:** per-project `.harness/` (PLAN / progress / features); cross-project knowledge still had no home.
- **V3 — Vault + auto-recall + controlled write:** a synced vault, per-phase recall + offered saves (shipped agentm v3.0.0 / crickets v1.0.0); exposed the local-to-one-machine + reactive-recall limits.
- **V4 — Device-wide harness + vault as knowledge database:** install once to `~/.claude/`, state moves to `<vault>/projects/<slug>/_harness/`, cwd-default project resolution — the device-wide substrate ([Foundations](agentm-foundations-hld.md)). Authored outputs (READMEs, wiki pages, release notes) are **promoted from the vault outward to the repo**, not created directly in it — the configured backing stays canonical and retains the context (the principle behind the documenter-context resolver; under V5 it narrows from a kernel rule to an obsidian-vault-plugin + documenter-context concern).
- **V5 — The unbundling (this HLD's baseline):** agentm becomes a storage-agnostic memory engine + plugin host; every non-memory capability unbundles into crickets; storage pluggable (device-local default, obsidian-vault plugin) via the two seams. The Memory pillar above + [memory-storage-seam](memory-storage-seam.md) hold the mechanics.
- **V6 — Indexed, graph-linked, tiered retrieval (designed):** vector + BM25 + RRF hybrid recall, a typed entity graph, constitutional/indexed tiers — designed-for in [memory-system](agentm-memory-system.md).
- **V7 — Dreaming, multi-surface, self-improving (designed):** offline consolidation cycles on a scheduled sidecar + read-only multi-surface access — [experience-and-dreaming](agentm-experience-and-dreaming.md).
- **V8 — Collective memory, multi-agent concurrency (speculative tail):** a multi-agent dispatcher over one shared vault (queue/lease coordination, briefing/unblock flows, worktree-per-claim).

## Amendment log

**2026-12-31 — the package carries the rules file (crickets task 124).** crickets read agentm's `AGENTS.md` from a development clone, the one place task 211 missed, so a released rule did nothing until that clone moved. *Why not keep the clone current at each release:* that is a second thing to update, and it is how this went unnoticed. *Re-audit trigger:* another file that projects read isn't in the package.

**2026-12-23 — a call to Python fails CI (task 214 step 15).** `scripts/verify-no-python.sh --strict` runs in the battery and in the clone-free workflow, on macOS and Linux. Both plugin builders refuse a hook whose command is not exactly `agentmd hook <name>`, so a release whose hooks start something else cannot be built. The body says which of the lookup's four forms each caller uses, and that reflection runs at night: it still named the idle hook, which retired on 2026-12-12. *Why the shell and Python lookups stay:* the skills and jobs are Python and shell, and crickets reads the Python one. *Why the census counts calls by name only:* a stand-in on `PATH` cannot see a full path; the builders' refusal covers the hooks. Re-audit when a skill a session runs on its own needs Python.

**2026-12-23 — the one-line install needs no Python (task 214 step 14).** `install.sh --release` reads the newest version out of the releases API's answer, checks both archives with `shasum` or `sha256sum`, takes `agentmd` out of the daemon's one with `tar`, and runs `agentmd update --from`. It asks for Python only to install a release that still ships its own Python updater. *Why the shell checks what the updater checks again:* the updater it is about to run came in one of those files. *Why not `jq` or an API client:* neither is on a new Mac. `scripts/verify-no-python.sh` runs the journey, two releases, both agents' hooks and `agentmd config`, with a `python3` that only logs. Re-audit when no release that ships `agentm_update.py` is worth installing.

**2026-12-23 — the rest of the updater is in the binary, and the Python one is gone (task 214 step 13).** `agentmd update` now also does what follows the switch, the Claude and Antigravity plugins, the older install's removal, the runner's move, the rules, the vault's save-time check and the memory tools, and it uninstalls. `build_release.py` makes the Antigravity plugin and the rules, so an install runs neither `emit_agy_hooks.py` nor `payload_render.py`. With recall turned off for a script's own `agy` run, the plugin starts `agentmd hook scripted-run`, which lists the conversation for the nightly lesson compile. `install.sh --release` takes `agentmd` out of the release's daemon archive, once its checksum matches, and runs it. *Why make them at build time and not port the two scripts:* a source install still needs them, and one program that writes a plugin is easier to keep right than two. *Why the runner's move stays a script:* it moves jobs, jobs are Python, and a machine with none never starts it. *What it costs:* an installed updater from before this change refuses the new package, whose hooks it does not know, and changes nothing. Re-audit when the last release with a Python updater is no longer one anybody runs.

**2026-12-23 — the updater's core is in the binary (task 214 step 12).** `agentmd update` (`daemon/internal/update/`) gets a release, checks it, switches to it and rolls back, sets the memory folder and keeps the login service, with no Python. It asks for Python only where something needs it: to import the engine when this machine runs background jobs, or when the release's own hooks are scripts, as those before this change are. *Why the release chooses the updater:* a rollback to an older release must take back the updater that knows it, and a package that still ships the Python file keeps the whole of today's update until the Go does all of it. *Why not one updater that hands over to the next:* two programs would then share one switch, and a failure between them has no owner. `scripts/test_agentm_update.py` runs one set of cases on both. Re-audit when no kept release ships `agentm_update.py`.

**2026-12-23 — the updater hands a release that updates itself to that release (task 214).** The next release's hooks are commands of `agentmd` and its updater is part of it, so the Python updater refused it twice: its health check knows only script hooks, and it copies `scripts/agentm_update.py` out of every package. It now checks both downloads, gives up its lock and runs the new `agentmd update` with `--from`, `--version` or `--rollback`, and ends with that command's exit code. The whole job goes over before anything is switched, so one program still owns the switch. *Why not teach the health check the new hooks:* the copy of the Python file would still fail, and every later change to a package would need another release like this one. *Re-audit when* no supported release ships the Python updater.

**2026-12-11 — stale text cleared (task 224, findings U17, U20, U26, U27).** The retired `/review` phase is gone from the session-start and compaction hooks (`.sh`, `.ps1` and `hook.md`), `CLAUDE.md`, the doctor skill (whose expected crickets command set is now the nine real ones), `principles.md`, `verification.md`, `hooks.md` and `documentation.md`; the documenter table for phases that no longer dispatch it is one line. `/memory save` and its `save.py` now say what the code does: the vault is `--vault-path` then `MEMORY_ROOT`, no config file, default group `memory`, and `--always-load` stamps `lifecycle: pinned` since the `_always-load/` pen retired. `adapt-evaluator` names `standards/` as the always-load tier and the real design path. The Antigravity rule file links this design instead of a removed ADR and stops citing `.agents/` paths. `AGENTS.md` rule 6 names the `worker` as the one edit-capable sub-agent, which resolves its conflict with the Antigravity worktree spawn, and the squash-merge, worktree and chip doctrine moves in from the global `CLAUDE.md`. *Why not delete the doctrine from the global file outright:* a repo with no `AGENTS.md` import still needs the two short rules (rebase, no `-d`), so those stay there. *Re-audit trigger:* a new phase command or a new Antigravity rules path.

**2026-12-04 — the one-line install leaves a working memory (task 211 step 6).** `install.sh --release` and `agentm-update` set a memory folder where none is (`~/agentm-memory`, or `--memory-folder`). They write the daemon's login service where there is none (launchd on macOS, the shipped `agentmd.service` on Linux), start or restart it, wait for `/health`, and register the memory tools; a second run changes nothing. `AGENTM_SERVICE_MANAGER=none` leaves the daemon to its owner, and the scratch-HOME tests set it. *Why a service or folder already there is left as it is:* both may be the operator's own, and the install cannot tell its own from theirs; a re-install that rewrote them would undo a choice silently. *Why restart only on a changed binary:* a re-install must be a no-op, and a restart drops the index's warm state for nothing. *Why the removal helpers and no uninstall command:* task 213 owns uninstall (operator, 2026-12-04); it calls these. *Re-audit trigger:* a release whose service file must change on machines that already have one, which needs a way to tell the release's file from the operator's.

**2026-12-04 — nothing falls back to a clone (task 211 step 5).** The lookup is `AGENTM_HOME`, then `current`, and nothing else. The installer only copies: its symlink mode, its `source_clones` and `installer_source` records and the `agentm-update` launcher that re-ran a clone's installer are gone, and a re-install deletes the old records. `agentmd status`, the doctor and the runner report the installed release's version where they used to say how the primary clone stood against main, and the morning note's line about jobs running older code goes with it. `check-no-clone-path` fails CI on a shipped file that names a clone, `source_clones` or `installer_source`; a line whose subject is a clone carries `clone-path-ok:` and says why. *Why not keep the clone as a last resort:* a fallback that is never taken on a healthy machine picks up a working copy on a broken one, and a test that hides the clones is the only way to know it is unused. *Why the developer overrides stay:* `CRICKETS_SCRIPTS_DIR` and `CRICKETS_REPO_ROOT` name a tree on purpose, for one command; they are not a lookup. *Re-audit trigger:* a runtime need for a clone that `AGENTM_HOME` cannot meet.

**2026-11-30 — agentm installs from a package (task 209).** The body gains *How it is installed*. The package is an explicit list of runtime files, built to the same bytes twice; a test fails when a packaged file needs one that is not listed. Why not only a Claude plugin: the runner, the daemon and Antigravity need the engine outside Claude. Why a plugin read through `current` and not bare files in `~/.claude`: one link flip moves hooks, skills and engine together, and a user-level skill cannot be replaced for one folder, so its development copy could not be tried. The skills are `/agentm:memory`, `/agentm:doctor` and `/agentm:console` there. Why the updater is one standard-library file copied out of the release: it has to run when the release `current` names does not. Why an older install's files are moved to a backup only after the plugin that replaces them is in: a failed plugin install must leave the hooks that were running. Why the clone's lookups and the installer's source mode stay: task 211 switches the machine and removes them. *Re-audit triggers:* a Claude Code release that stops reading a directory marketplace in place; a runtime file that the package test does not see because its name is computed; a Windows package.

**2026-12-01 — changes are tried before they are released (task 210).** *How it is installed* gains the dev session, the candidate test and the mixed-version CI job. Why the live-data refusal sits in the resolvers and not in `dev_session.py`: a script run by hand in a dev shell never passes through the session tool. Why "live" is read only from `~/.claude`'s config: `AGENTM_INSTALL_PREFIX`, `AGENTM_STATE_DIR` and the cache variables are how a session moves its own data, so they cannot also say where the live data is. Why the dev plugins go in with `claude plugin … --scope local` rather than a hand-written settings file: the CLI is the only writer of `installed_plugins.json`, and a sandbox run showed the local scope loads the dev copy in its folder only and passes the session's `env` to the hooks. Why the crickets dev marketplace is a copy, not links: Claude refuses a marketplace entry that leaves its folder. Why the candidate test stubs launchd: `launchctl` addresses the user's domain whatever HOME says, so a scratch install's daemon restart would otherwise restart the machine's own daemon. *Re-audit triggers:* a Claude Code change to local-scope plugins or to `env` reaching hooks; Antigravity gaining a per-folder plugin setting; the first published candidate, which is the candidate test's first download.

**2026-10-03 — forward learning's retirement is reconciled into this body (task 185, step 1).** Wording only; the decision and its reasons are in the [Experience design](agentm-experience-and-dreaming.md)'s amendment log. *Re-audit trigger:* none of its own.

**2026-07-25 — Recall trace seeds a new small child (Loose Ends Release 8 of 8).** Added **[Recall trace](agentm-recall-trace.md)** to `children:` and the References child block — widens the existing per-recall JSONL ledger (`recall_counter.py`) with the score breakdown behind each surfaced hit (`sim`/`keyword`/`combined`/rank/lifecycle tier) and ships its first reader, `memory-recall trace <slug>`, so a bad recall stays auditable after the session that produced it ends. The child's own frontmatter sets `governs: []` and names [Memory System](agentm-memory-system.md) as the file-governing design instead (`recall.py`/`recall_counter.py` are already stamped there) — this addition is the structural parent-pointer only, not a governance change.

**2026-07-07 — Autonomy arc seeds a new cross-cutting child (AA2).** Added **[Autonomy — observability ledger and console](agentm-autonomy.md)** to `children:` and the References child block — a device-local telemetry ledger + deterministic console for the Autonomy arc, evolved from the arc's front-loaded budget-governor draft after operator review dropped its enforcement machinery in favor of the subscription plan's own window rate limit. Why not a fifth pillar: same reasoning as model+effort routing — it is cross-cutting infrastructure (a `run-start` event field, a runner job, a console page), not a stance the person holds.

**2026-07-06 — AG Wave B lands four of five substrate leaders.** Flipped the **one-port** caveat to as-built (V5-14 shipped — memory entries + the MCP server now route through the seam) and reconciled the Honesty-calls line: the runner, the Opinion registry, and persona activation shipped alongside V5-14. Forward learning is the sole item still designed, not built, from the original five. See [Runner](agentm-runner.md), [Opinion Registry](agentm-opinion-registry.md), [Persona Activation](agentm-persona-activation.md), [Memory System](agentm-memory-system.md) for per-component detail.

**2026-06-28 — lock-down sweep (operator review).** Sized the two diagrams (`width`/`height` so they render large); reworked the **References** persona-tier line to point at the living design rather than the retired ADR number; reordered this log newest-first. *Presentation + citation hygiene — no change to the four-pillar model.*

**2026-06-28 — AG critique revisions (R7 · W4 · scheduler→runner).** Softened the **Growth** framing so memory-accumulation reads as today's truth and opinion-sharpening as the explicit designed next step (ruling 7 / critique §4). Added the **one-port** as-built caveat — direct entry writes + the MCP server still reach around the seam (the V5-14 convergence is designed, not built; W4). Renamed the agentm background-job primitive **scheduler → runner** through the Memory/Experience prose, pointing to the [Runner design](agentm-runner.md) (the host's scheduler stays the cron that fires it); the historical 2026-06-20 entry keeps its original wording. *Re-audit triggers:* flip the V5-14 + runner flags to as-built as each ships.

**2026-06-24 — archived the arc-trio predecessors (AG Wave 2, landmarks — vault-archived, not deleted).** The three historical HLDs this parent grew out of — `agent-memory-evolution.md` (the V1→V8 arc), `memory-os-architecture.md` (the V5 HLD this doc `succeeds:`), and `device-wide-architecture.md` (the V4 device-wide substrate) — are moved to `<vault>/_vault-archive/ag-design-history/` (HISTORICAL banners; git retains them). Their still-live value is held here: the **V1→V8 evolution spine** is now a retained subsection in References (it had been outsourced to the now-archived `agent-memory-evolution.md` via a bare anchor); the V5 framing was already fully carried (this HLD was authored to succeed `memory-os-architecture.md`); the V4 device-wide framing lives in [Foundations](agentm-foundations-hld.md) + the Memory pillar. The `succeeds:` frontmatter + banner are updated to name the archive, and crickets' cross-repo up-links (which the basename-preservation note had protected) are repointed to this HLD. No-loss verified per design before archiving. *Why archive, not delete:* the trio are named landmarks — the arc's historical record — worth preserving for context.

**2026-06-24 — folded ADRs 0001 / 0011 / 0014 / 0015 into this design (AG Phase 4, move-and-retire).**

**0001 — Phase-gated workflow (2026-03-01; amended 2026-06-10).** Six phases — Setup / Plan / Work / Review / Release / Bugfix — with fresh context per session and on-disk state as the persistence substrate. Amended 2026-06-10: `/work` now runs the full task list autonomously, halting only when a per-task safety pre-check fails (hard-to-reverse / ambiguous / scope-drifting). Why not continuous context: models rubber-stamp decisions made in the same conversation; fresh context forces re-evaluation against the on-disk plan. Why not per-task approval: routine tasks don't need gating; the safety pre-check is the chokepoint. *Re-audit trigger:* if models demonstrably improve sequential-task judgment without fresh context, re-examine the fresh-context assumption.

**0011 — V5 unbundling: dev-loop deleted from agentm (2026-06-11).** The phase loop and its slash commands were removed from agentm; the crickets **development-lifecycle** plugin is canonical. No backward-compat pointer added. Why not pointer: a pointer re-creates the chain-read problem the living-design model is designed to eliminate; a clean delete forces the host to update their plugin install. *Cross-repo:* crickets side of this decision lives in the [Crickets HLD](https://github.com/alexherrero/crickets/wiki/crickets-hld). *Re-audit triggers:* DC-1 through DC-4 (multi-host, Gemini, command-collision).

**0014 — Tier-2 SDK-fork gate (2026-06-14).** Do not fork through the Agent SDK for context editing; defer behind measurement. Cache-served sessions run at 95–97% hit rate; the 1 h TTL already captures the dominant latency band; only context-editing adds measurable value, and that requires an SDK capability not yet available. Why not fork now: no evidence gains exceed SDK-coupling cost at current scale; premature optimization against a moving API. *Re-audit triggers:* DC-1 through DC-6 (measure context-editing share, SDK ships context-editing, cache hit drops below 90%, multi-host, Gemini, >5 k sessions/day).

**0015 — Capability discovery via `capability_resolver.py` (2026-06-15).** Capability-keyed registry in agentm; single version-range check; Antigravity `capabilities.json` sidecar; graceful degrade (empty capability set, never error). Why not host enumeration: capability IDs are stable across hosts; range checks let the host evolve without agentm changes. Why not error on missing: graceful degrade keeps phases functional when the plugin is absent. *Re-audit triggers:* DC-1 through DC-6 (multi-host, ID collision, range-check ambiguity, sidecar burden, masked mismatch, startup latency).

**2026-06-24 — reconciled to the now-final children + added the model+effort-routing child (AG Phase 3 lift).** All AG child designs are content-final; this parent is brought current. A new cross-cutting child **[model + effort routing](agentm-model-effort-routing.md)** (a model × effort tier scale T0…T4 with Claude + Gemini equivalents, a persona→tier map, and a new **`tier:`** persona-manifest axis) is added to the frontmatter `children`, the Personas "a persona declares" list, and the References child block. The Personas gloss is corrected ("the two personas" → the full ~11-persona roster). Why not a fifth pillar: it is cross-cutting — it adds a `tier:` axis to Personas and realizes the `efficient` opinion's model-routing lever, not a standalone pillar. `diagrams/agentm-pillars.svg` regenerated at the lift to show the tier axis under Personas. *Re-audit trigger:* re-pin the SVG tier axis label on the next persona model change.

**2026-06-20 — lifted + launched (AG Phase 2, A0/A1).** Lifted into tracked `wiki/designs/`, flipped `status: proposed → launched`, and superseded the predecessor `memory-os-architecture.md` with a forward-pointer (its basename was preserved so crickets' up-links resolved; since vault-archived 2026-06-24, AG Wave 2, with those up-links repointed here). Stamped the AG governance frontmatter: `kind: design`, `scope: arc`, `area: agentm/architecture`, `governs: [scripts/**]` — the broad agentm-substrate fallback; the children lift narrower `governs:` globs in Phase 3 (and the seam fold adds `agentm/storage`), at which point most-specific-wins refines resolution automatically. Now resolvable by [`governs_resolver.py`](Design-Governance). *Re-audit trigger satisfied:* status flipped at the lift. (Area + governs reconciled 2026-06-21 to the canonical two-level taxonomy: `agentm` → `agentm/architecture`, `[scripts, harness]` → `[scripts/**]`.)

**2026-06-20 — authored, reviewed, and finalized.**

Authored 2026-06-19 from the ratified Overview (design-doc Appendix B) and a read-only grounding sweep (components, memory-layers, lifecycle, storage-serving), then restructured through operator review around the four [Foundations](agentm-foundations-hld.md) pillars — **Experience · Memory · Opinions · Personas**. The parent stays high-level: each pillar names its components and where it touches crickets, and the in-the-weeds mechanics were **migrated, not deleted**, into four seeded child designs (memory-system · experience-and-dreaming · opinions-and-gates · personas). Diagrams are hand-authored vector SVGs.

The review rounds settled the model. **Opinions** = four named, abstract surfaces a tool requests by name — what *done* looks like (the check battery is its implementation), what *good* looks like (adversarial review), what's *efficient* (a budget with a quality floor), and *how we engineer* (the phase discipline + the plan→design→architecture sizing ladder). **Experience** = **backward** (reflection from past sessions) + **forward** (scheduled, opt-in learning from approved sources), with a **scheduler**. **Personas** = a full model: a persona declares a stance + composition + the Opinions it leans on + its launch modes (sub-agent / interactive / loop / goal), and may be adopted explicitly or automatically; **Memory** is the pseudo-persona beneath all; the Coordinator is renamed **Planner**; the roster includes the **Architect/Designer split by scope**. **"Role" is retired** — a role *is* a persona, while crickets provides tools + packages — resolving design-doc §9.6.

**Honesty calls:** at approval (2026-06-20), forward learning (scrapped 2026-10-03; the weekly field brief replaces it), the scheduler (renamed runner), the request-by-name Opinion registry, the persona roster + adoption modes, and the MCP-server-as-seam-client storage convergence (**V5-14**) were **designed, not built**. **As of 2026-07-06 (AG Wave B), four of the five shipped:** the runner, the Opinion registry, persona activation (the roster's build-part 3 — on-demand load + the six-step `adopt()` pipeline + per-host launch compile), and V5-14 storage convergence. **The forward pass, now the weekly field brief, was the last of the five still designed, not built; it was built on 2026-10-03 (task 185), ran its first brief by hand the same day, and awaits its first run on the runner (Saturday 2026-10-10).** Children content-final 2026-06-24 + lifted AG Phase 3. **Re-audit triggers:** confirm the weekly field brief's first run on the runner; give every child its own voice/structure pass.
