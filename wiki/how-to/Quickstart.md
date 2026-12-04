<!-- mode: tutorial -->
# Quickstart

> [!NOTE]
> **Goal:** Install AgentM, give it a folder for its memories, and watch a second session remember something the first one was told.
> **Time:** About 10 minutes.
> **Prereqs:** macOS or Linux; Claude Code or Antigravity installed and signed in; `bash`, `curl`, and `python3` with PyYAML. No Obsidian and no Google Drive.

This page takes a machine with no AgentM on it to a working memory. Nothing here touches your projects: AgentM installs once for the whole machine, and every project you open gets it.

To check for PyYAML, run `python3 -c "import yaml"`. If it prints an error, `python3 -m pip install --user pyyaml` installs it.

## Step 1 — Install AgentM

```bash
curl -fsSL https://raw.githubusercontent.com/alexherrero/agentm/main/install.sh | bash -s -- --release
```

The installer downloads the latest release and checks it against its published checksum before anything runs. It unpacks the release into `~/.local/share/agentm/`, puts two commands in `~/.local/bin` (`agentmd`, the memory service, and `agentm-update`, which updates AgentM later), and adds AgentM's plugin to Claude Code, and to Antigravity when it finds the `agy` command.

If your shell can't find `agentmd` afterwards, add `~/.local/bin` to your `PATH` and open a new terminal.

## Step 2 — Give AgentM a folder for its memories

AgentM keeps each memory as a Markdown file in one folder. Any empty folder will do:

```bash
mkdir -p ~/agentm-memory
python3 ~/.local/share/agentm/current/scripts/agentm_config.py --vault-path ~/agentm-memory
```

The folder stays on this machine. You can open it later in Obsidian, or sync it with Google Drive, but neither is needed.

## Step 3 — Start the memory service

The memory service, `agentmd`, keeps a search index of the folder and answers your agent when it saves or looks for a memory. Start it in a terminal you can leave open:

```bash
agentmd serve
```

In another terminal, check that it answers:

```bash
curl -s http://127.0.0.1:7821/health
```

The reply includes `"ok": true`. On Linux, [Run the memory daemon on Linux](Run-The-Memory-Daemon-On-Linux) sets the service up to start at login, so it no longer needs a terminal. On a Mac, a release install doesn't start it at login yet, so leave this terminal open while you work and start the service again after a restart.

## Step 4 — Connect your agent to the service

This gives your agent the two memory tools, one to save a memory and one to search for one. Run the line for each agent you use:

```bash
claude mcp add --scope user --transport http agentmemory http://127.0.0.1:7821/mcp
```

```bash
agy mcp add agentmemory http://127.0.0.1:7821/mcp
```

## Step 5 — Session one: tell it something

Open any project folder and start a new session there (`claude` for Claude Code, or a new conversation in Antigravity). Ask it to remember something it couldn't guess:

```text
Please remember this for later: in this project the staging database is called heron-7, and we never run database migrations on a Friday.
```

The agent saves the fact with its memory tool. Claude Code may ask before it uses the tool the first time; allow it. When it is done, the fact is a file in your memory folder:

```bash
grep -rl heron-7 ~/agentm-memory
```

That prints the path of one Markdown note. Open it if you like: it is the agent's own wording of what you said, with a short header. Now end the session (`/exit` in Claude Code, or close the conversation in Antigravity).

## Step 6 — Session two: ask about it

Start a brand-new session in the same project, and ask:

```text
What is the staging database called, and on which day do we never run migrations?
```

Before the agent reads your message, AgentM searches the memory folder for notes that match it and adds them to the message. The agent answers `heron-7` and Friday, though nothing in this session told it either one.

## What you learned

- **Memories are plain files.** Each one is a Markdown note in a folder you chose, and you can read, edit or delete it by hand.
- **Recall happens before each message.** AgentM looks for matching notes at the start of a session and before every message, so the agent doesn't have to remember to ask.
- **The memory service does the searching.** Your agent saves and finds memories through `agentmd`, which runs on your machine and nowhere else.

## Next

- Keep the service running on Linux: [Run the memory daemon on Linux](Run-The-Memory-Daemon-On-Linux).
- Update AgentM, or go back to an earlier release: [Install, update and roll back a release](Install-Update-And-Roll-Back).
- Let AgentM tidy its notes overnight: [Run the background jobs](Run-The-Background-Jobs).
- Sync the memory folder across machines: [Back the vault with Google Drive](Back-The-Vault-With-Drive).
- See what each operating system gets: [Compatibility](Compatibility).
