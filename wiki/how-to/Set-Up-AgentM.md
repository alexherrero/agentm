# Setup guide

> [!NOTE]
> **Goal:** Install AgentM, choose where the vault lives, add the optional parts, and keep it up to date or remove it.
> **Prereqs:** macOS or Linux, Python 3.8 or newer, `curl`, and Claude Code or Antigravity. Windows is experimental; see [Compatibility](Compatibility).

This guide installs AgentM on a machine and connects it to Claude Code, Antigravity, or both. Every agent session on the machine then shares one memory. The first section is all most people need; the rest is optional.

## Steps

### 1. Install

```bash
curl -fsSL https://raw.githubusercontent.com/alexherrero/agentm/main/install.sh | bash -s -- --release
```

Before it downloads anything, the installer checks for Python 3, `curl`, and an agent to install into. If something is missing it names all of it and stops, with nothing changed.

Then it does five things:

- downloads the latest release and checks it against its checksum;
- unpacks it into `~/.local/share/agentm`, and puts three programs in `~/.local/bin`: `agentmd` (the memory service), `agentmdream` (Dreaming) and `agentm-update`;
- makes the vault, a plain folder at `~/agentm-memory`, unless one is already set;
- starts the memory service, now and at every login: as a launchd agent on macOS, and as a systemd user service on Linux;
- adds the AgentM plugin and the memory tools to Claude Code, and to Antigravity when `agy` and `~/.gemini` are there.

Open a new session afterwards. A session that was already open keeps what it started with.

**Options.** Put them after `--release`:

| Option | What it does |
|---|---|
| `--release 10.14.0` | Installs that release instead of the latest. |
| `--memory-folder DIR` | Keeps the vault in `DIR` instead of `~/agentm-memory`. A folder that is already set is never changed. |

Setting `AGENTM_NO_HOST=1` in front of `bash` installs only the memory service, with no agent.

**Check it worked.**

```bash
agentmd version
curl -s http://127.0.0.1:7821/health
claude mcp list
```

The first names the release. The second answers `"ok": true` while the memory service runs. The third lists `agentmemory` as connected.

### 2. Where the vault lives

The vault is a plain folder of Markdown files. Nothing else is needed to use it: no Obsidian, no Google Drive, no account. To move it, move the folder and tell AgentM where it went:

```bash
python3 ~/.local/share/agentm/current/scripts/agentm_config.py --vault-path ~/notes/agentm
```

Then restart the memory service (see [Restart the memory service](#restart-the-memory-service)).

The search index is kept outside the vault, in `~/Library/Application Support/agentm` on macOS and `~/.local/state/agentm` on Linux. It can be deleted at any time; the memory service rebuilds it from the folder.

**Keep a history of changes.** When the vault is a Git repository, the memory service commits every change to it, which gives a history you can look back through and back up. The installer doesn't make the repository, so make it yourself and restart the memory service:

```bash
git -C ~/agentm-memory init
```

### 3. Sync the vault with Google Drive

Google Drive keeps the same vault on more than one machine, with nothing to run. Install Google Drive for desktop and sign in, then move the vault into your Drive folder and point AgentM at it. On macOS the Drive folder is under `~/Library/CloudStorage`:

```bash
mv ~/agentm-memory "$HOME/Library/CloudStorage/GoogleDrive-<your account>/My Drive/"
python3 ~/.local/share/agentm/current/scripts/agentm_config.py --vault-path "$HOME/Library/CloudStorage/GoogleDrive-<your account>/My Drive/agentm-memory"
```

Restart the memory service. On each other machine, install AgentM with `--memory-folder` set to the same synced folder.

Drive keeps no history of its own. For one, make the vault a Git repository and keep the repository's own files out of Drive, so only the notes sync:

```bash
cd "$HOME/Library/CloudStorage/GoogleDrive-<your account>/My Drive/agentm-memory"
git init --separate-git-dir ~/.agentm/vault-git
```

Edit on one machine at a time. When the same note changes on two machines before Drive catches up, Drive keeps both as a `(conflicted copy)`; merge them by hand and delete the copy.

### 4. Read the vault in Obsidian

Obsidian is a comfortable way to read and edit the vault yourself. AgentM already writes the links and properties Obsidian reads, so there is nothing to set up: in Obsidian, choose *Open folder as vault* and pick the vault folder. The *Backlinks* and *Outgoing links* panes show how the cards connect.

The vault can also sit inside a larger Obsidian vault of your own. AgentM reads and writes only its own folder, and ignores everything around it.

### 5. Turn on Dreaming

Dreaming is M's overnight work: it goes through finished sessions, writes up what they taught, and tidies the vault. It runs as background jobs, and none are on after an install. They need PyYAML for the `python3` on your path, and some need the `claude` command signed in.

A small program, the runner, starts the jobs. Make its folders and copy in the jobs you want from the release's `templates/jobs`. Read each file before you copy it: it says what the job does, and whether it calls a model through `claude`, which costs money. A job with `dry_run: true` only reports what it would do; one with `dry_run: false` makes its changes. The example below, the vault check, only reports.

```bash
mkdir -p ~/.agentm/runner/jobs ~/.agentm/runner/state ~/.agentm/runner/telemetry
cp ~/.local/share/agentm/current/templates/jobs/vault-lint.yaml ~/.agentm/runner/jobs/
```

Then have the system start the runner every 30 minutes.

On macOS:

```bash
sed "s|__HOME__|$HOME|g" ~/.local/share/agentm/current/templates/triggers/com.agentm.runner.plist \
  > ~/Library/LaunchAgents/com.agentm.runner.plist
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.agentm.runner.plist
```

On Linux with systemd:

```bash
mkdir -p ~/.config/systemd/user
cp ~/.local/share/agentm/current/templates/triggers/agentm-runner.service \
   ~/.local/share/agentm/current/templates/triggers/agentm-runner.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now agentm-runner.timer
```

On Linux without systemd, add the line in `templates/triggers/agentm-runner.crontab` with `crontab -e`.

To run one round by hand, and to list any job the runner has paused after repeated failures:

```bash
bash ~/.local/share/agentm/current/scripts/agentm-runner.sh run
bash ~/.local/share/agentm/current/scripts/agentm-runner.sh health
```

### 6. Update, or go back

```bash
agentm-update
```

This moves to the latest release. Nothing updates by itself, and test releases are never picked. To choose a release, or to go back to the one before:

```bash
agentm-update --version 10.13.1
agentm-update --rollback
```

The last three releases stay on disk, so going back needs no download. Going back doesn't undo changes to the vault; its Git history does that.

### 7. Remove AgentM

```bash
agentm-update --uninstall
```

This removes the plugin and the memory tools from both agents, the memory service and its login entry, the release, and the three programs. It keeps the vault, the vault's Git history, and AgentM's settings, so a later install carries on where this one left off. To remove the settings and the index as well, run `agentm-update --uninstall --purge` instead. The vault is never removed.

A crontab line for the runner is named, not edited; take it out with `crontab -e`.

## Restart the memory service

After moving the vault or making it a Git repository, restart the memory service so it picks up the change.

On macOS:

```bash
launchctl kickstart -k "gui/$(id -u)/com.agentm.daemon"
```

On Linux:

```bash
systemctl --user restart agentmd
```

## Troubleshooting

- **Linux: the memory service stops when you log out.** A user service runs only while you are logged in. On a server, run `sudo loginctl enable-linger "$USER"`.
- **Linux: no systemd user manager**, as in many containers. The install stops and names the step. Run it again with `AGENTM_SERVICE_MANAGER=none` in front of `bash`, start the service yourself with `agentmd serve`, then connect your agents: `claude mcp add --scope user --transport http agentmemory http://127.0.0.1:7821/mcp`, and `agy mcp add agentmemory http://127.0.0.1:7821/mcp`.
- **The memory service's log.** `~/Library/Logs/agentm/daemon.log` on macOS; `journalctl --user -u agentmd` on Linux.
- **Search matches words, not meaning.** That is how search works until an embedding model is installed. It still finds what the words match.
- **`PyYAML not available` from a job.** Install it for the `python3` on your path: `sudo apt install python3-yaml` on Debian and Ubuntu, `python3 -m pip install --user pyyaml` elsewhere.
- **`agentm-update` exits 3.** The new release is in place, but a later step named on screen did not finish. Run it again.

Every flag is in the [Installer reference](Installer-CLI). To work on AgentM itself from a clone, see [Try a change before it is released](Develop-And-Release).
