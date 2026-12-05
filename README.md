<!--
  This README mirrors the wiki Home (wiki/Home.md). Everything above
  "Contributing" is the same on both pages; only the links differ. Here,
  links into the wiki are full https://github.com/alexherrero/agentm/wiki/<Page>
  addresses, because the README renders on the repo page, not inside the wiki.
  Contributing and License appear only here.
-->
<p align="center">
  <img src="assets/agent-m/banner-1600.png" alt="AgentM — the long-term record your coding agents keep">
</p>

<p align="center"><em>The long-term record your coding agents keep, and read before they start.</em></p>

<p align="center">
  <a href="https://github.com/alexherrero/agentm/actions/workflows/ci-all.yml"><img src="https://img.shields.io/github/actions/workflow/status/alexherrero/agentm/ci-all.yml?branch=main&style=for-the-badge&label=CI&labelColor=0a0a0a&logo=github&logoColor=f4efe6" alt="CI"></a>
  <a href="https://github.com/alexherrero/agentm/releases/latest"><img src="https://img.shields.io/github/v/release/alexherrero/agentm?label=LATEST&labelColor=0a0a0a&logo=github&logoColor=f4efe6&style=for-the-badge" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/CODE-Apache--2.0-f4efe6?labelColor=0a0a0a&style=for-the-badge" alt="Code license: Apache-2.0"></a>
  <a href="LICENSE-CONTENT"><img src="https://img.shields.io/badge/DOCS-CC--BY--4.0-f4efe6?labelColor=0a0a0a&style=for-the-badge" alt="Docs license: CC-BY-4.0"></a>
</p>

**AgentM is long-term memory and record-keeping for coding agents.** Claude Code and Antigravity already remember recent things well, each inside its own tool. AgentM keeps what should outlast that: how you like to work, how each project is built, and what was decided and why. When a session starts, and again before each message, it finds the notes that matter and hands them to the agent.

Everything is kept as plain Markdown notes in one folder on your machine. Every agent you use reads from that folder and writes to it, so what Claude Code learned is there when you open Antigravity. You can read, edit or delete any note by hand. AgentM has no account and no cloud service of its own, and the notes stay in that folder unless you sync it somewhere. It runs on macOS and Linux. Windows support is experimental; [Compatibility](https://github.com/alexherrero/agentm/wiki/Compatibility) has the details.

## What changes

**Without AgentM**, what an agent knows stays inside one tool, and it fades. In March you and Claude Code settle that the billing service keeps its own database, and why. In June you open Antigravity to add a feature. It proposes sharing the main database, because the March decision was never written anywhere it can see.

**With AgentM**, the March decision is saved as a note, with its reason. In June, before Antigravity reads your first message, AgentM finds that note and passes it along. The agent builds on the decision and doesn't reopen it.

## Install

One command installs the latest release. It needs macOS or Linux, Python 3, and either Claude Code or Antigravity:

```bash
curl -fsSL https://raw.githubusercontent.com/alexherrero/agentm/main/install.sh | bash -s -- --release
```

The installer downloads the release, checks it against its published checksum, and adds AgentM to Claude Code, and to Antigravity when it finds it. It also makes a folder for the memories, `~/agentm-memory`, starts the memory service, and connects it to your agent. Nothing is written into your projects.

To check it worked, start a session in any project and ask the agent to remember something it couldn't guess, such as why your project uses the database it does. Then start a new session, in the other tool if you use both, and ask about it: the new session already knows.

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

A small memory service runs on your machine and keeps a search index of the memory folder. The agent saves notes through it, and AgentM's hooks ask it for the notes that match what is happening in the session. In Claude Code, each session also leaves a short record of what was done. Optional background jobs go through finished sessions overnight, write up the lessons in them, and tidy the notes. The folder can be backed by Google Drive or opened in Obsidian. None of that is needed to start.

AgentM works on its own. The companion [crickets](https://github.com/alexherrero/crickets) toolkit adds a plan-then-build workflow on top. It keeps each project's plan, progress and decisions in the same folder, so a new session opens on where the project stands.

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
