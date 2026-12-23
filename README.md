<!--
  The wiki Home (wiki/Home.md) is built from this README: change this page, then
  run scripts/home-from-readme.py --fix. Everything above
  "Contributing" is the same on both pages; only the links differ. Here,
  links into the wiki are full https://github.com/alexherrero/agentm/wiki/<Page>
  addresses, because the README renders on the repo page, not inside the wiki.
  Contributing and License appear only here.
-->
<p align="center">
  <img src="assets/agent-m/banner-1600.png" alt="AgentM — It remembers.">
</p>

<p align="center"><em>AgentM remembers.</em></p>

<p align="center">
  <a href="https://github.com/alexherrero/agentm/actions/workflows/ci-all.yml"><img src="https://img.shields.io/github/actions/workflow/status/alexherrero/agentm/ci-all.yml?branch=main&style=for-the-badge&label=CI&labelColor=0a0a0a&logo=github&logoColor=f4efe6" alt="CI"></a>
  <a href="https://github.com/alexherrero/agentm/releases/latest"><img src="https://img.shields.io/github/v/release/alexherrero/agentm?label=LATEST&labelColor=0a0a0a&logo=github&logoColor=f4efe6&style=for-the-badge" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/CODE-Apache--2.0-f4efe6?labelColor=0a0a0a&style=for-the-badge" alt="Code license: Apache-2.0"></a>
  <a href="LICENSE-CONTENT"><img src="https://img.shields.io/badge/DOCS-CC--BY--4.0-f4efe6?labelColor=0a0a0a&style=for-the-badge" alt="Docs license: CC-BY-4.0"></a>
</p>

AgentM is long-term memory and record-keeping. It provides a compatible multi-harness solution for long-term storage of memories, project files, records and preferences. It learns how you like to work, how each project is built, and what was decided and why, and helps you keep track of it all. Whenever you interact with your agent, M makes sure your agent has the right context by providing that context directly to your agent conversation.

M stores records and memories as 'cards'. These plain Markdown notes are stored in a vault (folder) on your machine. Every agent you use can read and write to the vault, so what Claude Code learned is there when you open Antigravity. The vault is made to be useful to agents **and** humans. You can read, edit or delete any note by hand, or even use it to keep track of your personal notes. AgentM is self-hosted and uses no cloud services of its own, unless you choose to use them to sync your vault to more than one machine. It runs on macOS and Linux. Windows support is [experimental](https://github.com/alexherrero/agentm/wiki/Compatibility).

## What's different with a long-term memory?

**Without AgentM**, your agent works only with its built-in memory, which doesn't last very long, fades, and gives you little control over how it works. It might remember something you did in June, or have that spec you built in March handy, or it might not. If you switch to another harness or agent, you won't have those memories, or you'll have to teach it what to do, so you spend a lot of time retraining your agents.

**With AgentM**, your March spec from Claude is saved as a memory card. In June, when you switch to Antigravity to add a feature, AgentM finds that card and passes it along. Your agents then build on each other's work, seamlessly. Each knows how to use the vault, so they can read and write to the same long term memory. As AgentM dreams and learns about you, both your harnesses pick up what it learned at the same time.

## Install

One command will install AgentM using default settings. Works with Claude Code or Antigravity, and requires macOS or Linux and Python 3.
```bash
curl -fsSL https://raw.githubusercontent.com/alexherrero/agentm/main/install.sh | bash -s -- --release
```

The installer downloads the release, checks that what it needs is there, and adds AgentM to Claude Code and/or Antigravity. For more information, including how to sync your memory vault to multiple machines, see the [setup guide](https://github.com/alexherrero/agentm/wiki/Setup-Guide).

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

A small memory service runs on your machine and keeps a search index of the memory folder. The agent saves notes through it, and AgentM's hooks ask it for the notes that match what is happening in the session. With the optional background jobs turned on, AgentM dreams at night, going through sessions, learning from its experiences, and creating and updating memory cards as needed. You can interact directly with your vault using markdown tools like Obsidian, and if you choose, you can sync your vault across multiple machines with Google Drive.

Want workflows that know about and understand how to use the vault? The companion [crickets](https://github.com/alexherrero/crickets) toolkit adds development workflows that work with AgentM. It keeps project plans, progress and decisions that are always available to every session and agent you work with.

## Learn more

- [Setup guide](https://github.com/alexherrero/agentm/wiki/Setup-Guide): setting up a memory folder, syncing it, updating, and removing AgentM.
- [How-to guides](https://github.com/alexherrero/agentm/wiki/How-To): updating, running the background jobs, syncing the folder with Google Drive, and more.
- [Compatibility](https://github.com/alexherrero/agentm/wiki/Compatibility): what works on which harness and OS.
- [Reference](https://github.com/alexherrero/agentm/wiki/Reference): commands, settings and specifications.

---

## Contributing

Contributions are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) explains how to propose a change.

## License

Code is under [Apache-2.0](LICENSE), and content (docs, prompts and other prose, including prompt text inside code files) is under [CC-BY-4.0](LICENSE-CONTENT). The "AgentM" name and brand are covered by the [trademark notice](TRADEMARK.md). Both licenses allow commercial use and derivative works with attribution; [NOTICE](NOTICE) has the attribution text.
