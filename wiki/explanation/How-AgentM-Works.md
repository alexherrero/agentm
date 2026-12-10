# How AgentM works

AgentM is long-term memory and record-keeping for agents. Here's why we built it and how it works.

## Why AgentM

Coding agents are capable, and their own memory is getting better. That memory still has three limits.

- **It lives inside one harness.** What Claude Code remembers, Antigravity doesn't know.
- **It fades.** A harness's built-in memory usually ages by its own rules, which you don't control, so what it remembers changes over time.
- **You have little say over it.** You can't easily read what the agent thinks it knows, or correct it.

M's answer is to record memories in a place that belongs to you. A conversation ends, and a harness can be swapped for another, but a file stays where it was put.

M doesn't replace your harness's own memory. It complements it. The two work side by side: M provides context, plans and records as they are needed, and keeps related records connected so they are easy to find and search.

## The parts

```mermaid
flowchart TB
    subgraph harness["Your harness (Claude Code or Antigravity)"]
        agent["Your agent"]
        plugin["AgentM plugin"]
    end
    service["Memory service"]
    vault[("Vault<br/>(a folder of Markdown notes)")]
    jobs["Background jobs"]
    crickets["crickets"]
    you["You, in Obsidian<br/>or any editor"]
    drive["Google Drive"]

    plugin -- "adds matching notes" --> agent
    agent -- "saves and searches" --> service
    plugin -- "asks for matching notes" --> service
    service -- "reads and writes" --> vault
    jobs -. "learn and tidy" .-> vault
    crickets -. "keep project records" .-> vault
    you -. "read and edit" .-> vault
    drive -. "copies to your other machines" .-> vault
```

The solid arrows are what every install does. The dotted arrows are the parts you can add.

### Base functionality

**The vault** is a folder of plain Markdown notes on your machine. It is the place your memories live. M files each memory there as a short note called a card, and manages it automatically. You can still read, edit or delete any of them by hand if you wish, using a tool like Obsidian.

**The memory service** is a small program that runs in the background. It finds the cards that match what you are working on, and it saves new ones.

**The plugin** connects M to your agent, inside Claude Code or Antigravity. When a session starts, and again before each message you send, it asks the memory service for the cards that match and adds them to the conversation. It also gives the agent the tools to save a card or search for one.

### What you can add

None of these is needed to start, and each can be added on its own.

**Background jobs** let M dream. Overnight it goes through finished sessions, writes up lessons learned, improves existing memories, and tidies the vault.

**crickets** adds development workflows that keep each project's plans, progress and decisions in the vault.

**Obsidian**, or any editor, is a comfortable way to read and edit the vault yourself.

**Google Drive** keeps the same vault on more than one machine. If the vault is also a Git repository, the memory service commits each change, so you have a history you can back up.

## Related

- [Architecture](Architecture): each part in more detail, what happens in a session, and what stays on your machine.
- [Memory](Memory-Cards), [Recall](Recall) and [Dreaming](Dreaming): how M keeps cards, brings them back, and looks after them.
- [Setup guide](Set-Up-AgentM): installing AgentM and keeping it up to date.
- [Compatibility](Compatibility): what each harness and operating system gets.
