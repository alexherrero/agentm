# How to run the memory daemon on Linux

> [!NOTE]
> **Goal:** Check that AgentM's memory daemon is running on Linux, keep it running on a server, and run it yourself where there is no systemd.
> **Prereqs:** Linux, and AgentM installed from a release. The release install sets the daemon up for you on Linux and on macOS.

The memory daemon, `agentmd`, is the small program your agents talk to when they search or save a memory. It keeps a search index of your memory folder and answers on `http://127.0.0.1:7821`.

On Linux the release install copies the release's `agentmd.service` to `~/.config/systemd/user/`, then enables and starts it. It waits until the daemon answers and connects the memory tools to Claude Code and `agy`. Your memories go in `~/agentm-memory`, unless you named another folder with `--memory-folder`. Every `agentm-update` restarts the daemon when its binary changed.

## Steps

### 1. Check it works

```bash
systemctl --user status agentmd
curl -s http://127.0.0.1:7821/health
```

The service is `active (running)`, and the daemon answers with `"ok": true`. If you have changed `daemon.port` in `~/.claude/.agentm-config.json`, use that port instead of 7821.

### 2. Keep it running on a server

A user service only runs while you are logged in. On a server, keep it running all the time:

```bash
sudo loginctl enable-linger "$USER"
```

### 3. Without systemd

Where there is no `systemctl`, the install says it set up no service and leaves the daemon to you. Where `systemctl` is there but no user manager runs, as in many containers and on WSL without systemd, the install exits 3, naming the step that failed. Run it again with `AGENTM_SERVICE_MANAGER=none` in front. Then start the daemon however you start programs there:

```bash
agentmd serve
```

Then connect your agents to it:

```bash
claude mcp add --scope user --transport http agentmemory http://127.0.0.1:7821/mcp
agy mcp add agentmemory http://127.0.0.1:7821/mcp
```

## Troubleshooting

- **`no vault path`** in the log. No memory folder is set; run `agentm-update` again, or set one with `python3 ~/.local/share/agentm/current/scripts/agentm_config.py --vault-path <folder>`.
- **The log.** `journalctl --user -u agentmd` shows what the daemon printed.
- **Your own unit.** A `~/.config/systemd/user/agentmd.service` that is already there is left as it is; delete it and run `agentm-update` to get the release's.
- **`git DEGRADED`** in the log is a warning, not a failure. The daemon keeps a history of changes only when the memory folder is a git repository.
- **Lexical-only search.** With no embedding model installed, search matches words rather than meaning. It still works.

## See also

- [Compatibility](Compatibility): what each operating system gets.
- [Install, update and roll back](Install-Update-And-Roll-Back)
- [Run the background jobs](Run-The-Background-Jobs)
