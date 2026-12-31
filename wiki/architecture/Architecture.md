<!-- mode: index -->
# Architecture

This page goes into detail on the parts of the system named in [How AgentM works](How-AgentM-Works). Here you will find where each part runs, what it needs, what happens in a session, and what stays on your machine.

## The parts every install gets

| Part | What it does | Where it lives |
|---|---|---|
| **The plugin** | Connects M to your agent, through hooks and memory tools. | Inside Claude Code, and inside Antigravity when it is installed. |
| **The memory service** | Finds the notes that match, and saves new ones. | A small background program, `agentmd`, that starts when you log in. |
| **The vault** | Holds every memory and record as a Markdown note. | A folder: `~/agentm-memory`, unless you choose another. |
| **The updater** | Updates AgentM, rolls it back, and removes it. | A command, `agentm-update`. |

### The plugin

The plugin is how M reaches your agent. It adds two things to the harness.

- **Hooks** are small commands the harness runs at set moments. When a session starts, a hook loads the notes that always apply, such as your standing preferences. Before each message you send, another hook asks the memory service for the notes that match it, and adds them to the conversation. The agent reads them along with your message.
- **Memory tools** let the agent search the vault, or save a new note, whenever it decides to in the middle of a session.

A hook never holds a session up. If the memory service doesn't answer in a fraction of a second, the message goes ahead without the notes.

Claude Code gets a little more than Antigravity today. There, a hook also keeps a short record of each session as it goes, and the plugin adds three commands: `/agentm:memory` to work with memories by hand, `/agentm:doctor` to check the install, and `/agentm:console` to see how the vault is doing. [Compatibility](Compatibility) lists what each harness gets.

The hooks are part of `agentmd`, the memory service's own program, so they need no Python.

### The memory service

`agentmd` is one small program. The installer sets it to start when you log in, using launchd on macOS and systemd on Linux. It answers only to programs on your own machine.

The service keeps a search index of the vault, for quick note retrieval during conversations. The index is disposable: it lives outside the vault and can be rebuilt from it at any time. Out of the box, search matches on words. It can also match on meaning if you set up a local embedding model, which is optional. The [memory service reference](Memory-Daemon), a page written for maintainers, has the details.

The service also does the writing. When the agent saves a note, the service writes the file and indexes it deterministically. If the vault is a git repository, the service commits the changes too.

### The vault

The vault is a folder of plain Markdown notes, and it is the only place your memories live. M files each memory as a *card*: a note with a few labelled fields at the top, such as its title and when it was made, followed by the text.

A new vault starts empty and fills up as you work. What M learns goes under `memory/`, and each project's records go under `projects/`. Every agent you use reads and writes to the same vault, which is how something learned in Claude Code is there when you open Antigravity.

### Updates

`agentm-update` moves you to the latest release, or to one you choose. It can also remove AgentM, leaving the vault in place. The [setup guide](Setup-Guide#update-and-roll-back) covers usage.

## The parts you can add

None of these is needed to start, and each can be added on its own.

| Part | What it adds | What it needs |
|---|---|---|
| **Dreaming** | M dreams. Overnight it goes through finished sessions, writes up the lessons in them, and tidies the vault. It can also leave a morning note, or email it. | The background jobs, turned on by hand and run by your system's scheduler. They need PyYAML, and the lessons job uses your `claude` command. See [Run the background jobs](Run-The-Background-Jobs). |
| **crickets** | Development workflows that keep each project's plans, progress and decisions in the vault. | The [crickets](https://github.com/alexherrero/crickets) toolkit. |
| **Obsidian** | A comfortable way to read and edit the vault yourself. | Nothing from AgentM: open the folder in Obsidian. See [Read the vault in Obsidian](Setup-Guide#read-the-vault-in-obsidian). |
| **Google Drive** | The same vault on more than one machine. | Keep the vault in a folder Drive syncs. See [Sync with Google Drive](Setup-Guide#sync-with-google-drive). |

## What happens in a session

1. **A session starts.** A hook loads the notes that always apply.
2. **You send a message.** A hook asks the memory service for the cards that match, and adds them to the conversation.
3. **The agent learns something worth keeping.** It saves a card through the memory tools. The service writes the file and indexes it.
4. **You switch harness, or come back next month.** The new session reads the same vault, so the card is there.
5. **Overnight, if the background jobs are on,** M goes through the day's sessions and writes up what it learned.

## What stays on your machine

AgentM has no account and no cloud service of its own. The vault, the index and the memory service all live on your machine. Two things do leave it, and both go where your agent already goes:

- **Notes M adds to a conversation** are sent to your agent's model with the rest of that conversation, like anything you type.
- **The lessons job** uses your own `claude` command to read finished sessions.

If you keep the vault in Google Drive, Drive holds a copy too.

## On Windows

Windows support is experimental. The installer and the hooks work there, but the memory service and the background jobs don't run yet. [Compatibility](Compatibility) has the full picture.

## Want more detail?

These pages go further into each area. They are written for people who work on AgentM, so expect a steep learning curve. They are kept in the repository, not on this wiki.

- [AgentMemory](AgentMemory): the memory engine, from the top down.
- [Device-Wide Substrate](Device-Wide-Substrate): how one install serves every project on the machine.
- [Host adapters](Host-Adapters): how the same hooks reach each harness.
- [Orchestration and Auto-Detection](Orchestration-And-Auto-Detection): how a session decides what to load and run by itself.
- [Toolkit interface ↔ crickets](Toolkit-Interface): where AgentM stops and crickets starts.
- [Phases](Phases): the workflow crickets runs on top of AgentM.
