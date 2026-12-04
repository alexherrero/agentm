<!--
  This README mirrors the wiki Home (wiki/Home.md). Everything above
  "Contributing" is the same on both pages; only the links differ. Here,
  links into the wiki are full https://github.com/alexherrero/agentm/wiki/<Page>
  addresses, because the README renders on the repo page, not inside the wiki.
  Contributing and License appear only here.
-->
<p align="center">
  <img src="assets/agent-m/banner-1600.png" alt="AgentM — the memory your coding agent wished it had">
</p>

<p align="center"><em>The memory that follows your coding agent from one session to the next.</em></p>

<p align="center">
  <a href="https://github.com/alexherrero/agentm/actions/workflows/ci-all.yml"><img src="https://img.shields.io/github/actions/workflow/status/alexherrero/agentm/ci-all.yml?branch=main&style=for-the-badge&label=CI&labelColor=0a0a0a&logo=github&logoColor=f4efe6" alt="CI"></a>
  <a href="https://github.com/alexherrero/agentm/releases/latest"><img src="https://img.shields.io/github/v/release/alexherrero/agentm?label=LATEST&labelColor=0a0a0a&logo=github&logoColor=f4efe6&style=for-the-badge" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/CODE-Apache--2.0-f4efe6?labelColor=0a0a0a&style=for-the-badge" alt="Code license: Apache-2.0"></a>
  <a href="LICENSE-CONTENT"><img src="https://img.shields.io/badge/DOCS-CC--BY--4.0-f4efe6?labelColor=0a0a0a&style=for-the-badge" alt="Docs license: CC-BY-4.0"></a>
</p>

**AgentM gives a coding agent a memory that lasts between sessions.** When the agent learns something worth keeping, such as how a project is built or how its owner likes to work, AgentM saves it as a short note. When a new session starts, and again before each message, AgentM finds the notes that matter and hands them to the agent, so it picks up where the last session left off.

The notes are plain Markdown files in a folder on your machine. They can be read, edited or deleted by hand, and they never leave the machine unless that folder is synced somewhere. AgentM works with Claude Code and Antigravity, on macOS and Linux. Windows support is experimental; [Compatibility](https://github.com/alexherrero/agentm/wiki/Compatibility) has the details.

## What changes

**Without AgentM**, every session starts blank. On Monday a developer explains that the staging database is called `heron-7` and that migrations never run on a Friday. On Tuesday a new session has forgotten both, and it plans a migration for Friday afternoon.

**With AgentM**, Monday's explanation is saved as a note. On Tuesday, before the agent reads the first message, AgentM finds that note and passes it along, so the agent already knows the database's name and the Friday rule.

## Install

One command installs the latest release. It needs `bash`, `curl` and `python3`, and either Claude Code or Antigravity already installed:

```bash
curl -fsSL https://raw.githubusercontent.com/alexherrero/agentm/main/install.sh | bash -s -- --release
```

The installer downloads the release, checks it against its published checksum, and adds AgentM to Claude Code, and to Antigravity when it finds it. It also makes a folder for the memories, `~/agentm-memory`, starts the memory service, and connects it to your agent. Nothing is written into your projects.

To check it worked, start a session in any project and ask the agent to remember something it couldn't guess, such as the name of your staging database. Then start a new session and ask about it: the new session already knows.

To keep the memories somewhere else, sync them with Google Drive, or run the optional background jobs, see the [setup guide](https://github.com/alexherrero/agentm/wiki/Install-Update-And-Roll-Back).

## How it works

```mermaid
flowchart LR
    agent["Coding agent<br/>(Claude Code or Antigravity)"]
    hooks["AgentM hooks<br/>(at session start and before each message)"]
    service["Memory service<br/>(agentmd)"]
    folder[("Memory folder<br/>(plain Markdown notes)")]
    agent -- "saves a note" --> service
    hooks -- "asks for matching notes" --> service
    service -- "reads and writes" --> folder
    hooks -- "adds them to the message" --> agent
```

A small memory service runs on your machine and keeps a search index of the memory folder. The agent saves notes through it, and AgentM's hooks ask it for the notes that match what is happening in the session. Optional background jobs can tidy the notes overnight, and the folder can be backed by Google Drive or opened in Obsidian; neither is needed to start.

AgentM works on its own. The companion [crickets](https://github.com/alexherrero/crickets) toolkit adds plugins on top of it, such as a plan-then-build workflow for larger changes.

## Learn more

- [Setup guide](https://github.com/alexherrero/agentm/wiki/Install-Update-And-Roll-Back): choosing the memory folder, syncing it, updating, and removing AgentM.
- [How-to guides](https://github.com/alexherrero/agentm/wiki/How-To): updating, running the background jobs, syncing the folder with Google Drive, and more.
- [Compatibility](https://github.com/alexherrero/agentm/wiki/Compatibility): what each operating system and each agent gets.
- [Reference](https://github.com/alexherrero/agentm/wiki/Reference): commands, settings and file formats.

---

## Contributing

Contributions are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) explains how to propose a change.

## License

Code is under [Apache-2.0](LICENSE), and content (docs, prompts and other prose, including prompt text inside code files) is under [CC-BY-4.0](LICENSE-CONTENT). The "AgentM" name and brand are covered by the [trademark notice](TRADEMARK.md). Both licenses allow commercial use and derivative works with attribution; [NOTICE](NOTICE) has the attribution text.
