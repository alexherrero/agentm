# Setup guide

> [!NOTE]
> **Goal:** Install AgentM, choose where your vault lives, add options, and keep it all up to date.
> **Prereqs:** macOS or Linux, Python 3, and Claude Code or Antigravity. Windows is [experimental](Compatibility) and has no one-command install yet.

One command installs M with its default settings. Each section stands alone, so skip to the one you need.

## Steps

1. **Install.**

   ```bash
   curl -fsSL https://raw.githubusercontent.com/alexherrero/agentm/main/install.sh | bash -s -- --release
   ```

   The installer first checks that Python 3, `curl` and a harness are on the machine. If anything is missing, it names every missing piece and changes nothing. Then it:

   - downloads the latest release and checks it against its checksum;
   - adds the AgentM plugin to Claude Code and to Antigravity, whichever you have;
   - makes your vault at `~/agentm-memory`, unless one is already set;
   - starts the memory service, and sets it to start again at every login;
   - connects the memory tools to your harness.

   If a later step doesn't finish, the installer names it. Run the same command again and it carries on from there.

2. **Open a new session.** A session that was already open keeps running without M.

3. **Check it worked.**

   ```bash
   agentmd version
   ```

   ```bash
   curl -s http://127.0.0.1:7821/health
   ```

   The first prints the release you installed. The second answers `"ok": true` when the memory service is running. In Claude Code, `claude mcp list` shows `agentmemory` as connected. To see a saved note come back in a new session, follow [See memory work across two sessions](See-Memory-Across-Two-Sessions).

## Choose where the vault lives

The vault is the folder that holds your cards. The easiest time to choose it is when you install. Name the folder and the installer uses it instead of `~/agentm-memory`:

```bash
curl -fsSL https://raw.githubusercontent.com/alexherrero/agentm/main/install.sh | bash -s -- --release --memory-folder ~/Documents/agentm
```

The installer sets the folder only when none is set yet. Running it again with a different folder changes nothing, and it says so.

To move the vault later, move the folder, tell M where it went, and restart the memory service:

```bash
mv ~/agentm-memory ~/Documents/agentm
```

```bash
python3 ~/.local/share/agentm/current/scripts/agentm_config.py --vault-path ~/Documents/agentm
```

```bash
python3 ~/.local/share/agentm/current/scripts/agentm_config.py --unset storage.backend
```

The last command leaves the storage setting the way the installer had it. Restart with `launchctl kickstart -k "gui/$(id -u)/com.agentm.daemon"` on macOS, or `systemctl --user restart agentmd` on Linux.

## Sync with Google Drive

Google Drive keeps the same vault on more than one machine. M needs nothing special for it: put the vault inside your Drive folder, and Drive does the rest.

1. Install [Google Drive for desktop](https://www.google.com/drive/download/) and sign in. On macOS your Drive appears at `~/Library/CloudStorage/GoogleDrive-<your-account>/My Drive`.
2. Put the vault there. On a new install, pass that folder to `--memory-folder`, in quotes because the path has a space in it. On an existing install, move the vault as shown above.
3. On each other machine, install Drive, wait for the folder to finish syncing, then install M with `--memory-folder` pointing at the same folder.

The search index stays outside the vault on each machine, so Drive never copies it.

Edit from one machine at a time. If the same note changes on two machines before Drive catches up, you can end up with two copies of it. Merge them by hand and delete the extra one.

## Keep a history with Git

Drive copies your notes, but it keeps no history you can go back through. Git does. When the vault is a Git repository, the memory service commits each change it sees, so every card has a history you can undo and back up.

For a vault in an ordinary folder:

```bash
cd ~/agentm-memory && git init
```

For a vault inside Drive, keep Git's own files out of the synced folder:

```bash
cd "<your vault>" && git init --separate-git-dir ~/.agentm/vault-git
```

Then restart the memory service, as shown under [Choose where the vault lives](#choose-where-the-vault-lives). To keep a copy of the history somewhere else, add a private remote and push to it whenever you like. M doesn't push for you.

## Read the vault in Obsidian

The vault is plain Markdown, so any editor can open it. [Obsidian](https://obsidian.md) is a comfortable one: choose *Open folder as vault* and pick your vault folder. M already writes the properties and links that Obsidian reads, so the cards show up linked to each other.

The vault can also sit inside a bigger Obsidian vault of your own. M reads and writes only its own folder, and leaves the notes beside it alone.

## Turn on Dreaming

Dreaming is the work M does while you are away. It goes through finished sessions, writes up lessons learned, improves existing memories, and tidies the vault. It runs as background jobs, which are off until you turn them on. [Run the background jobs](Run-The-Background-Jobs) shows how, on macOS and Linux.

## Add crickets

[crickets](https://github.com/alexherrero/crickets) adds development workflows that keep each project's plans, progress and decisions in the vault. Its README has the install command.

If you would sooner keep those records inside each repository, say so once:

```bash
python3 ~/.local/share/agentm/current/scripts/agentm_config.py --state-mode local
```

After that, the records go in a `.harness/` folder inside each repository, not in the vault.

## The memory service on Linux

On Linux the memory service runs under systemd, as a user service called `agentmd`:

```bash
systemctl --user status agentmd
```

- **On a server.** A user service runs only while you are logged in. Run `sudo loginctl enable-linger "$USER"` to keep it running all the time.
- **Without systemd.** Where there is no `systemctl`, the installer sets up no service and says so. Where `systemctl` is there but no user manager runs, as in many containers, the install stops and names the step. Run it again with `AGENTM_SERVICE_MANAGER=none` in front of `bash`. Either way, start the service yourself with `agentmd serve`, then connect your harness with `claude mcp add --scope user --transport http agentmemory http://127.0.0.1:7821/mcp` or `agy mcp add agentmemory http://127.0.0.1:7821/mcp`.
- **The log.** `journalctl --user -u agentmd` shows what the service printed.

## Update and roll back

Nothing updates by itself. To move to the latest release:

```bash
agentm-update
```

To choose a release, or to go back to the one you had before:

```bash
agentm-update --version 10.14.0
```

```bash
agentm-update --rollback
```

The last three releases are kept on the machine, so going back needs no download. A rollback changes the software only. It doesn't undo changes to your notes.

Each run also adds the plugin to a harness you have installed since, and restarts the memory service when it changed. Open a new session afterwards.

## Uninstall

```bash
agentm-update --uninstall
```

This removes the plugin from Claude Code and Antigravity, the memory service, and the release itself. It keeps your settings, so a later install carries on where this one left off. If you scheduled the background jobs with cron, it names the crontab line for you to take out. Claude Code keeps its own copy of the plugin for a while after an uninstall, and clears it by itself. To remove that copy, the settings, the search index and the logs too, use this command instead:

```bash
agentm-update --uninstall --purge
```

Neither command ever removes your vault, or the Git history kept beside it. Both list what they kept.

## Good to know

- **Search matches words.** The installer doesn't fetch an embedding model yet, so the memory service finds cards by the words in them, not by their meaning.
- **The log on macOS.** The memory service writes to `~/Library/Logs/agentm/daemon.log`.
- **The port.** The memory service answers on port 7821. If you changed `daemon.port` in `~/.claude/.agentm-config.json`, use that port in the commands above.

## Related

- [How AgentM works](How-AgentM-Works): the parts this guide sets up, and what each one does.
- [Compatibility](Compatibility): what each harness and operating system gets.
- [Installer reference](Installer-CLI): every flag, file and exit code.
- [Run the background jobs](Run-The-Background-Jobs): the scheduler set-up behind Dreaming.
