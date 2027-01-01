<!-- mode: index -->
# Internals

This area holds the pages written for the people who maintain AgentM rather than the people who use it. It lives in the repository beside the rest of the wiki, and nothing in it is published to the GitHub wiki. Readers find it by browsing the `wiki/` folder in the repository.

## What lives here

- **[Designs](../designs/Designs.md)** — the design records: what each part of AgentM is meant to do and why it was built that way, with a dated log of later changes. They stay in `wiki/designs/`, because the planning tools and gates read them from that path, and they are part of this area even though they sit in their own folder.
- **Architecture, part by part** — six pages that go deeper than the published [Architecture](../architecture/Architecture.md) page.
- **Migrations** — one-time runbooks that brought an older vault to today's layout. A new install never needs them.
- **Older guides** — how-to pages for M's features whose commands assume a copy of the source, not a release install. A guide goes back to the published wiki once it has been checked against a release.
- **Reference** — the CI gates, the release history, the file formats and the contracts between parts of the code.
- **Explanation** — the reasoning behind the design, for someone changing it.

Every page sits in this one folder. The lists below group them and link each one.

## How it stays private

The publish step drops `wiki/designs/` and `wiki/internals/` before it writes the GitHub wiki, and it points any published link to one of these pages at the file in the repository instead. `check-wiki` refuses a user-facing sidebar that links into either folder, so a page here cannot drift back into the reader's navigation by accident. The insider-words check skips both folders, so these pages can name plans, tasks and arcs.

## Architecture, part by part

| Page | What it covers |
|---|---|
| [AgentMemory](AgentMemory.md) | The MemoryVault substrate — durable, file-based agent memory that persists preferences, project state, and learned lessons across sessions and projects. |
| [Device-Wide Substrate](Device-Wide-Substrate.md) | The device-wide layer — how the harness and its memory span every project on the machine, not just the current repo. |
| [Host adapters](Host-Adapters.md) | How agentm adapts to each supported agent host (Claude Code · Antigravity 2.0 · Antigravity CLI) and where each phase entrypoint lands per host. |
| [Orchestration and Auto-Detection](Orchestration-And-Auto-Detection.md) | How the harness auto-orchestrates the right phase wiring + context injection by detecting a project's shape — no manual configuration. |
| [Phases](Phases.md) | The phase-gated workflow — Setup · Plan · Work · Review · Release · Bugfix — with hard boundaries and on-disk state carried between sessions. |
| [Toolkit interface ↔ crickets](Toolkit-Interface.md) | The seam with the sibling crickets toolkit — what the harness owns (phases · state) vs. what crickets owns (skills · agents · hooks), and how they compose without depending on each other. |

## Migrations

| Runbook | What it covers |
|---|---|
| [Run the card backfill](Run-The-Card-Backfill.md) | Bring every surviving note in the class directories to the card's shape — locked field order, required fields stamped, retired fields dropped, counter slugs renamed. |
| [Run the maps and root notes migration](Run-The-Maps-And-Root-Notes-Migration.md) | Retire `Home.md` and `Filing.md` for the generated root map, collapse numbered map pages into pages that paginate in place, and map each calendar year. |
| [Run the memory-root trims migration](Run-The-Memory-Root-Trims-Migration.md) | Move an existing vault onto the post-plan-05 shape — `standards/`, `Projects/agentm/`, and the engine's own files out of the vault. |
| [Run the projects migration](Run-The-Projects-Migration.md) | Dissolve every project's `_harness/` into `tasks/NNN-<verb-slug>/` directories, trackers written or moved, and the rest of the harness folder into the project skeleton. |
| [Run the root casing migration](Run-The-Root-Casing-Migration.md) | Rename the four vault root spaces to their lowercase form — `agent`, `calendar`, `personal`, `projects` beside `standards` — to match the code that already spells them that way. |

## Older guides

| Guide | What it covers |
|---|---|
| [Archive a finished project](Archive-A-Finished-Project.md) | Retire a finished project's vault directory without losing anything load-bearing. |
| [Audit the MemoryVault for off-spec entries](Audit-The-Vault.md) | Run the read-only vault lint, apply fixes. |
| [Capture from your phone](Capture-From-Your-Phone.md) | Forward a link or a thought from the Claude app on your phone; it becomes a processed, recallable memory within about two sweep cycles. |
| [Choose and configure the storage backend](Choose-A-Storage-Backend.md) | Pick the storage backend, confirm its plugin. |
| [Configure a new project on first session](Configure-A-New-Project.md) | First-session detect, propose, approve, then persist. |
| [Drop a card in the inbox](Drop-A-Card-In-The-Inbox.md) | Write a card by hand, or from another tool, and have the inbox file it. |
| [Enable the daily email](Enable-Email-Digest-Delivery.md) | Opt in to a daily email carrying the morning note, whose headline the SessionStart brief shows. |
| [Enable the on-device notification](Enable-On-Device-Notifications.md) | Opt in to a once-daily native notification with the brief's headline, for days you never open a session. |
| [Enable the weekly email](Enable-The-Weekly-Email.md) | Opt in to the weekly email. |
| [Find missing links among your personal notes](Find-Missing-Note-Links.md) | Discover and add the missing note links. |
| [Find your way around the vault](Find-Your-Way-Around-The-Vault.md) | The seven root spaces and what each holds, the memory root, and the four checks that confirm every tool agrees. |
| [Ingest an article](Ingest-An-Article.md) | Turn a web page or a local file into a searchable memory — one intact full-document note plus reading-order-linked chunks. |
| [Manage your ideas list](Manage-Your-Ideas-List.md) | Add to, review and prune the ideas list. |
| [Persist a morning report to disk](Persist-A-Morning-Report.md) | Write an overnight run's morning report to a file, so it survives the terminal that produced it. |
| [Re-detect a configured project](Re-Detect-A-Configured-Project.md) | Re-scan a configured repo and diff against the stored config. |
| [Read the morning note and the nightly scorecard](Read-The-Nightly-Scorecards.md) | Read what last night did in the morning note, then the corpus scorecard in the order that makes it mean something. |
| [Read the weekly field brief](Read-The-Weekly-Field-Brief.md) | Read the week's note on what is new in agent harnesses, memory, automation and skills, steer what it looks for, ask it a question, and keep the items worth keeping (pending). |
| [Review flagged memories](Review-Flagged-Memories.md) | Work through the needs-review page's duplicates, contradictions, unfiled captures, low-confidence notes, and the dream cycle's twins and proposed facets. |
| [Try a change before it is released](Develop-And-Release.md) | A dev session in one folder, then a release candidate, before the installed copy changes. |
| [Tune auto-orchestration](Tune-Auto-Orchestration.md) | Toggles and thresholds behind the session-start briefing and the post-phase dispatch. |
| [Tune the archive](Tune-The-Archive.md) | Understand what ages a memory, where the thresholds and the cap live, and how to archive or revive one. |
| [Use AgentMemory in any agent](Use-AgentMemory-In-Any-Agent.md) | Read the vault from Claude.ai, Gemini, or Antigravity. |
| [Use auto-context in harness phases](Use-Auto-Context-In-Harness-Phases.md) | Recall budgets, save modes, thresholds per phase. |
| [Use the daily calendar](Use-The-Daily-Calendar.md) | Record a diary line or facet entry for today, and correct one logged wrong on a closed day. |

## Reference

| Page | What it covers |
|---|---|
| [AgentMemory context payload reference](AgentMemory-Context-Payload.md) | The paste-anywhere memory payload, and what's in it. |
| [Auto-orchestration config reference](Auto-Orchestration-Config.md) | Every setting behind auto-orchestration — the toggles, thresholds, and cooldowns — and its default. |
| [Capability resolver reference](Capability-Resolver.md) | How the harness works out which capabilities are available, on each host. |
| [CI gates reference](CI-Gates.md) | What each CI workflow proves, and the script behind it. |
| [Completed Features](Completed-Features.md) | The log of shipped work, newest first. |
| [Design governance reference — governs: frontmatter + resolver](Design-Governance.md) | The frontmatter convention that ties a design to what it governs, and the resolver behind it. |
| [Detection rules reference](Detection-Rules.md) | The built-in rules that spot what a project needs, and why each one fires. |
| [GitHub Projects board sync (agentm side)](GitHub-Projects-Sync.md) | The board-sync surface agentm exposes — the config it reads, when phases emit updates, and the graceful-skip. |
| [Kind-taxonomy registry + frontmatter validator reference](Kind-Taxonomy-Registry.md) | The registry of card kinds and the validator that checks a card's fields against it. |
| [Memory daemon (agentmd) reference](Memory-Daemon.md) | The resident Go daemon: index, search, capture, commit. |
| [Event watcher (agentmwatch) reference](Event-Watcher.md) | The program that finds events on GitHub from an installed list, and starts or wakes a Claude or Antigravity session for each. |
| [MOC generator reference](MOC-Generator.md) | The generator behind the vault's map pages. |
| [Note relatedness signals reference](Note-Relatedness-Signals.md) | The signals used to suggest links between notes. |
| [Orchestration bridge reference](Orchestration-Bridge.md) | The read-only bridge that surfaces orchestration state to another process. |
| [Persona tier — schema and gate reference](persona-tier-schema.md) | The `kind: persona` manifest fields and the `check-personas` gate that enforces them. |
| [PII Guardrail](PII.md) | What to keep out of the public repo, and how the scan enforces it. |
| [Process seam reference](Process-Seam.md) | The small read-only interface another process uses to reach memory, instead of calling the engine directly. |
| [Project config reference](Project-Config.md) | The `project.json` schema that turns features on and off. |
| [Queue status lite](Queue-Status-Lite.md) | The read-only coordinator dashboard that lists every active plan and its status. |
| [Repo layout](Repo-Layout.md) | The top-level directory map, and how the host adapters line up. |
| [Retrieval Eval Contract](Retrieval-Eval-Contract.md) | What the retrieval evaluation measures, and the bar a change has to clear. |
| [Storage seam reference](Storage-Seam.md) | The interface the engine uses to read and write storage, and its two backends: the device-local store and the synced vault. |
| [Supported configurations](Supported-Configurations.md) | The install-scope, vault-storage, and state-mode choices, with a pointer to each. |
| [Vault lint checks reference](Vault-Lint-Checks.md) | The read-only checks the vault audit runs, and what each one looks for. It also covers the orphan census, a read-only count of the notes with no links in or out. |
| [Vault project.yaml reference](Vault-Project-Yaml.md) | The grounding config at every vault project's root. |
| [Vault write protocol](Vault-Write-Protocol.md) | How the vault stays safe when more than one session writes at once, and the habits that help. |

## Explanation

| Page | What it covers |
|---|---|
| [Auto-detect and auto-configure](Auto-Detect-Configure.md) | Why the first session proposes a config and waits for your approval, and why it lives in `project.json`. |
| [Auto-orchestration](Auto-Orchestration.md) | Why the memory skills became something automatic instead of explicitly requested, and how the briefing, idle work, and phase dispatch stay quiet until they are needed. |
| [GitHub Projects integration](GitHub-Projects-Integration.md) | Why and how the harness mirrors your work onto a GitHub board. |
| [Health Scorecard](Health-Scorecard.md) | The nightly health-tier scorecard's own reasoning: why it's advisory-only, and why a dark check counts for neither the family score nor against it. |
| [Named plans (multi-plan state)](Named-Plans.md) | Why the harness can hold more than one active plan in a single shared vault. |
| [Single-repo (vault-less) state mode](Single-Repo-State-Mode.md) | Why AgentM falls back to repo-local state when there is no vault accessible. |
| [Soft composition and hard composition](Soft-Composition.md) | Why in plugins `enhances:` and `requires:` stay separate, and what the capability resolver does. |
| [The memory↔process seam](Memory-Process-Seam.md) | Why a process reaches the engine through a client, and why that dependency is one way. |
| [The memory↔storage seam](Storage-Seam-Concepts.md) | Why the engine uses an interface for generalized storage access, and why the default store is plain markdown. |
