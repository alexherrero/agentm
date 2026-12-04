<!-- mode: index -->
# How-to

Task-focused recipes for learning how to use the AgentM harness. For field-level detail like flags and config keys, see [Reference](Reference).

## Get started

| How-to | What it does |
|---|---|
| [Quickstart](Quickstart) | Install, give AgentM a memory folder, and watch a second session remember the first. |
| [Install machine-wide (recommended)](Install-Machine-Wide) | The recommended setup — user scope, hooks, Drive vault. |
| [Your first install](01-First-Install) | Fresh clone to a working scratch project. |
| [Your first Agent View dispatch](02-First-Agent-View-Dispatch) | The one-time auth setup a new machine needs before background dispatch works. |
| [Configure a new project](Configure-A-New-Project) | First-session detect, propose, approve, then persist. |
| [Re-detect a configured project](Re-Detect-A-Configured-Project) | Re-scan a configured repo and diff against the stored config. |
| [Install, update and roll back a release](Install-Update-And-Roll-Back) | Run AgentM from a released package, with no clone. |
| [Try a change before it is released](Develop-And-Release) | A dev session in one folder, then a release candidate, before the installed copy changes. |
| [Update an installed harness](Update-Installed-Harness) | Pull a newer AgentM version onto your machine. |

## Configure your Vault

| How-to | What it does |
|---|---|
| [Run without a vault](Run-Without-A-Vault) | Run the harness with no vault configured. |
| [Choose a storage backend](Choose-A-Storage-Backend) | Pick the storage backend, confirm its plugin. |
| [Back the vault with Google Drive](Back-The-Vault-With-Drive) | Sync the vault across devices with Drive. |
| [Set up Obsidian on the vault](Use-Obsidian-With-The-Vault) | Add the optional Obsidian layer over the vault. |
| [Find your way around the vault](Find-Your-Way-Around-The-Vault) | The seven root spaces and what each holds, the memory root, and the four checks that confirm every tool agrees. |
| [Run the memory-root trims migration](Run-The-Memory-Root-Trims-Migration) | Move an existing vault onto the post-plan-05 shape — `standards/`, `Projects/agentm/`, and the engine's own files out of the vault. |
| [Run the card backfill](Run-The-Card-Backfill) | Bring every surviving note in the class directories to the card's shape — locked field order, required fields stamped, retired fields dropped, counter slugs renamed. |
| [Run the maps and root notes migration](Run-The-Maps-And-Root-Notes-Migration) | Retire `Home.md` and `Filing.md` for the generated root map, collapse numbered map pages into pages that paginate in place, and map each calendar year. |
| [Run the root casing migration](Run-The-Root-Casing-Migration) | Rename the four vault root spaces to their lowercase form — `agent`, `calendar`, `personal`, `projects` beside `standards` — to match the code that already spells them that way. |
| [Run the projects migration](Run-The-Projects-Migration) | Dissolve every project's `_harness/` into `tasks/NNN-<verb-slug>/` directories, trackers written or moved, and the rest of the harness folder into the project skeleton. |

## Use it anywhere

| How-to | What it does |
|---|---|
| [Use AgentMemory in any agent](Use-AgentMemory-In-Any-Agent) | Read the vault from Claude.ai, Gemini, or Antigravity. |

## Keep it smart and efficient

| How-to | What it does |
|---|---|
| [Use auto-context in phases](Use-Auto-Context-In-Harness-Phases) | Recall budgets, save modes, thresholds per phase. |
| [Tune auto-orchestration](Tune-Auto-Orchestration) | Toggles and thresholds behind the briefing and idle chain. |
| [Audit the vault](Audit-The-Vault) | Run the read-only vault lint, apply fixes. |
| [Read the morning note and the nightly scorecard](Read-The-Nightly-Scorecards) | Read what last night did in the morning note, then the corpus scorecard in the order that makes it mean something. |
| [Read the weekly field brief](Read-The-Weekly-Field-Brief) | Read the week's note on what is new in agent harnesses, memory, automation and skills, steer what it looks for, ask it a question, and keep the items worth keeping (pending). |
| [Capture from your phone](Capture-From-Your-Phone) | Forward a link or a thought from the Claude app on your phone; it becomes a processed, recallable memory within about two sweep cycles. |
| [Ingest an article](Ingest-An-Article) | Turn a web page or a local file into a searchable memory — one intact full-document note plus reading-order-linked chunks. |
| [Run the background jobs](Run-The-Background-Jobs) | Have macOS (launchd) or Linux (systemd or cron) run AgentM's scheduled jobs every 30 minutes. |
| [Run the memory daemon on Linux](Run-The-Memory-Daemon-On-Linux) | Keep the memory daemon running under systemd and connect it to Claude Code and Antigravity. |
| [Enable the daily email](Enable-Email-Digest-Delivery) | Opt in to a daily email carrying the morning note, whose headline the SessionStart brief shows. |
| [Enable the on-device notification](Enable-On-Device-Notifications) | Opt in to a once-daily native notification with the brief's headline, for days you never open a session. |
| [Persist a morning report to disk](Persist-A-Morning-Report) | Write an overnight run's morning report to a file, so it survives the terminal that produced it. |
| [Review flagged memories](Review-Flagged-Memories) | Work through the needs-review page's duplicates, contradictions, unfiled captures, low-confidence notes, and the dream cycle's twins and proposed facets. |
| [Find missing note links](Find-Missing-Note-Links) | Discover and add the missing note links. |
| [Tune the archive](Tune-The-Archive) | Understand what ages a memory, where the thresholds and the cap live, and how to archive or revive one. |
| [Archive a finished project](Archive-A-Finished-Project) | Retire a finished project's vault directory without losing anything load-bearing. |
| [Use the daily calendar](Use-The-Daily-Calendar) | Record a diary line or facet entry for today, and correct one logged wrong on a closed day. |

## See also

[Reference](Reference) · [Architecture](Architecture) · [Home](Home)
