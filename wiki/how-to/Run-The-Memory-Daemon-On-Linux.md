# How to run the memory daemon on Linux

> [!NOTE]
> **Goal:** Keep AgentM's memory daemon running on Linux, so your agents can search and save memories, and connect it to Claude Code and Antigravity.
> **Prereqs:** Linux with systemd, and AgentM installed from a release (it puts `agentmd` in `~/.local/bin`). On macOS the installer sets the daemon up for you; you don't need this page.

The memory daemon, `agentmd`, is the small program your agents talk to when they search or save a memory. It keeps a search index of your memory folder and answers on `http://127.0.0.1:7821`. On Linux you start it once with systemd, and systemd keeps it running.

## Steps

### 1. Pick a folder for your memories

The daemon needs a folder to keep memories in. Any folder works, even an empty one, and it never leaves your machine unless you sync it yourself:

```bash
mkdir -p ~/agentm-vault
python3 ~/.local/share/agentm/current/scripts/agentm_config.py --vault-path ~/agentm-vault
```

### 2. Install and start the service

```bash
mkdir -p ~/.config/systemd/user
cp ~/.local/share/agentm/current/templates/services/agentmd.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now agentmd
```

It starts now and at every login, and systemd restarts it within 10 seconds if it stops. A user service only runs while you are logged in. On a server, keep it running all the time:

```bash
sudo loginctl enable-linger "$USER"
```

### 3. Connect your agents

The installer connects the memory tools only when the daemon is already running, so connect them now:

```bash
claude mcp add --scope user --transport http agentmemory http://127.0.0.1:7821/mcp
agy mcp add agentmemory http://127.0.0.1:7821/mcp
```

Run the line for each agent you use. If you have changed `daemon.port` in `~/.claude/.agentm-config.json`, use that port instead of 7821.

### 4. Check it works

```bash
curl -s http://127.0.0.1:7821/health
```

It answers with `"ok": true`.

## After an update

`agentm-update` installs a new `agentmd` but does not restart it on Linux. Restart it yourself:

```bash
systemctl --user restart agentmd
```

## Troubleshooting

- **`no vault path`** in the log. Step 1 was skipped; the daemon reads the folder from your config at every start.
- **The log.** `journalctl --user -u agentmd` shows what the daemon printed.
- **`git DEGRADED`** in the log is a warning, not a failure. The daemon keeps a history of changes only when the memory folder is a git repository.
- **Lexical-only search.** With no embedding model installed, search matches words rather than meaning. It still works.

## See also

- [Compatibility](Compatibility): what each operating system gets.
- [Run the background jobs](Run-The-Background-Jobs)
