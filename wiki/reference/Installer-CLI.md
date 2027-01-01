# Installer reference

Every command, flag, file and setting of the one-line installer and of `agentm-update`, the program it leaves behind. The [setup guide](Setup-Guide) walks through the common cases.

## ⚡ Quick Reference

| Task | Command |
|---|---|
| Install the latest release | `curl -fsSL https://raw.githubusercontent.com/alexherrero/agentm/main/install.sh \| bash -s -- --release` |
| Install with the vault somewhere else | the same, ending `--release --memory-folder DIR` |
| Install a release you choose | the same, ending `--release X` |
| Update to the latest release | `agentm-update` |
| Move to a release you choose | `agentm-update --version X` |
| Go back to the release before | `agentm-update --rollback` |
| Remove AgentM, keeping settings | `agentm-update --uninstall` |
| Remove AgentM and its settings | `agentm-update --uninstall --purge` |
| Read or change a setting | `agentmd config` |

## The one-line install

```
install.sh --release [X] [--memory-folder DIR]
```

`install.sh --release` needs no clone and works piped from `curl`. There are packages for macOS and Linux, on Intel and ARM.

Before it downloads anything, it checks for what it needs and names every missing piece at once:

| Needs | Why |
|---|---|
| `curl` | To download the release |
| `tar` | To unpack it |
| `gzip` | On Linux, where `tar` runs it. The `tar` on a Mac doesn't need it |
| `shasum` or `sha256sum` | To check it against its checksum |
| A harness | `claude` on your `PATH`, or `agy` on your `PATH` with a `~/.gemini` folder. Run `agy` once to make that folder |

Then it downloads the release and its checksum file, checks one against the other, and hands the release to the updater inside it.

It needs no Python, and neither does `agentm-update`. The [background jobs](Run-The-Background-Jobs) do, and turning them on checks for it. So does a release you name that is from before the updater became part of `agentmd`; the installer tells you.

| Flag | Effect |
|---|---|
| `--release` | Install the latest release that is not a prerelease |
| `--release X` | Install release `X`, written as a plain `X.Y.Z` |
| `--memory-folder DIR` | Keep the vault in `DIR` instead of `~/agentm-memory`. Only where no folder is set yet; an existing setting never changes |

## `agentm-update`

| Command | What it does |
|---|---|
| `agentm-update` | Installs the latest release that is not a prerelease |
| `agentm-update --version X` | Installs `X`; no download when it is one of the three kept |
| `agentm-update --rollback` | Goes back to the release in use before this one |
| `agentm-update --from FILE` | Installs a downloaded `agentm-X.tar.gz`, with `SHA256SUMS.txt` and the service's archive beside it |
| `agentm-update --memory-folder DIR` | As the installer's flag |
| `agentm-update --uninstall` | Removes the plugins, the memory tools' registration, the memory service's login service, the background jobs' trigger, the release and the three programs in `~/.local/bin`. Settings and state stay |
| `agentm-update --uninstall --purge` | The same, and also `~/.claude/.agentm-config.json`, the background jobs' folder, the search index, logs and caches, and the copy of the plugin Claude Code keeps after an uninstall. The vault and `~/.agentm/vault-git` are never removed |

Nothing is switched until the release has been checked: the checksums match, it unpacks, and its own health check passes.

Every install, update and rollback then does the same things, and a second run changes nothing:

- It sets a vault folder where none is set.
- It adds the plugin to Claude Code and to Antigravity, whichever is there.
- On a Mac with Antigravity, it puts [AgentM Watch](Switch-On-AgentM-Watch) in the app, switched off. An update never changes whether it's on.
- It writes the memory service's login service where there is none: a launchd agent on macOS, a systemd user unit on Linux. One already there is left as it is.
- It starts the memory service if it isn't running, and restarts it when its program changed.
- It waits up to 45 seconds for the service to answer, then connects the memory tools to Claude Code and to `agy`.

| Exit | Meaning |
|---|---|
| `0` | Done |
| `1` | Nothing was switched: a checksum, a download, the release's own health check, or a background job that was running |
| `3` | The release is in use, and a later step named on screen did not finish. Run the command again |

## Where things go

| Path | Contents |
|---|---|
| `~/.local/share/agentm/releases/<X>/` | One unpacked release. The last three are kept |
| `~/.local/share/agentm/current` | Link to the release in use; `previous` links to the one before |
| `~/.local/bin/` | `agentmd`, `agentmdream`, `agentmwatch` and `agentm-update`, copied from the release |
| `~/agentm-memory/` | The vault, unless `--memory-folder` or an existing setting names another folder |
| `~/.claude/.agentm-config.json` | AgentM's settings |
| `~/Library/LaunchAgents/com.agentm.daemon.plist` | The memory service's login service on macOS. Its log is `~/Library/Logs/agentm/daemon.log` |
| `~/.config/systemd/user/agentmd.service` | The memory service's login service on Linux, under `$XDG_CONFIG_HOME` when that is set |
| `~/Library/Application Support/agentm/` | The search index on macOS. On Linux it is `~/.local/state/agentm/` |
| `~/.agentm/runner/` | The background jobs you turned on, and their history |
| `~/.agentm/backups/` | What a first package install took out of `~/.claude` on a machine that had a clone install |

## Environment variables

| Variable | Effect |
|---|---|
| `AGENTM_NO_HOST` | Set to `1`, installs only the memory service, with no harness |
| `AGENTM_SERVICE_MANAGER` | `launchd`, `systemd` or `none`. `none` sets up no login service, for a machine where you run `agentmd serve` yourself. Unset, it is launchd on macOS, and systemd on Linux where `systemctl` is there |
| `AGENTM_DAEMON_HEALTH_TIMEOUT` | Seconds to wait for the memory service to answer; 45 by default |
| `AGENTM_RELEASES_URL` | Where releases are downloaded from: an https address, or a server on this machine |
| `AGENTM_RELEASES_API_URL` | Where to ask which release is the latest. Unset, it is GitHub's releases API when `AGENTM_RELEASES_URL` is on github.com. Another server has none, and its `latest/download` link is used |
| `AGENTM_HOME` | The AgentM folder that hooks, skills and jobs use instead of `current`. Naming a folder that is not one is an error |
| `AGENTM_RUNNER_HOME` | The background jobs' folder, instead of `~/.agentm/runner` |

## Settings

AgentM's settings are in `~/.claude/.agentm-config.json`. Updating AgentM keeps what you set. `agentmd config` reads and changes them:

| Option | Effect |
|---|---|
| `--get <field>` | Print one setting. Exits `1`, printing nothing, when it is not set |
| `--unset <field>` | Clear one setting. Exits `1` when it is not set |
| `--vault-path <path>` | Set the vault folder, which must exist. It also sets `storage.backend` to `vault`; clear that with `--unset storage.backend` unless you chose a backend. Restart the memory service afterwards |
| `--set state_mode=<local\|backend>` | `local` keeps a project's plans and progress inside its repository; `backend` keeps them in the vault |
| `--set storage.backend=<name>` | Choose a storage backend by name: `device-local`, `vault`, or one a plugin adds. Unset, AgentM picks from what is there |
| `--set memory_root=<folder>` | The folder inside the vault where AgentM's own notes begin. Unset, it is the vault itself |
| `--set daemon.enrich_enabled=<true\|false>` | Let the nightly pass that improves cards run on its own. Off by default, because it spends money on model calls |
| `--install-prefix <path>` | With any of these: use the settings under this folder. Unset, it is `$AGENTM_INSTALL_PREFIX`, else `~/.claude` |

`agentmd config -h` lists the other settings `--set` takes. It refuses one it does not know. It also refuses to change a settings file that is not valid JSON, so that nothing in it is lost.

The other settings need Python 3, as the jobs that read most of them do. `agentm_config.py` sets them. On a release install it is at `~/.local/share/agentm/current/scripts/agentm_config.py`.

| Option | Effect |
|---|---|
| `--list` | Print every setting as JSON, with the mail password hidden |
| `--set-space <name> <folder>` | Set the folder inside the vault that one kind of note is written to: `memory`, `projects` or `diagnostics` |
| `--notify-enabled <true\|false>` | Turn the daily on-device notification on or off |
| `--email-to <address>` | Who the daily email goes to |
| `--email-smtp-url <url>` | Your own mail relay, as `smtp://[user[:password]@]host[:port]` |
| `--email-from <address>` | The sending address, for a relay that needs one different from its login |

## Installing from a clone

A clone install is for working on AgentM itself, and for Windows, which has no one-command install yet. On macOS and Linux, use the release.

```
install.sh [--local-state] [--daemon|--no-daemon] [--no-embedder]
install.ps1 [-LocalState]
```

There is no target path. A clone install copies AgentM into `$AGENTM_INSTALL_PREFIX`, `~/.claude/` by default, and it is then available in every project on the machine. Running it again is the refresh. It refuses to run on a machine that has a release installed.

| Needs | Why |
|---|---|
| `bash` 4 or newer, or `pwsh` 7 or newer | To run the installer |
| `git` | To read the version |
| `python3` | This installer and the background jobs |
| Go | `agentmd`, which runs the session-start and prompt hooks, is built from the clone. Without Go, `install.sh` stops before it changes anything, and `install.ps1` downloads `agentmd.exe` from the release |

| Flag (bash) | Flag (pwsh) | Effect |
|---|---|---|
| `--local-state` | `-LocalState` | Keep each project's plans and progress inside its repository, with no vault. The same as `agentm_config.py --state-mode local` |
| `--daemon` | bash only | Build the memory service and install it as a launchd agent. macOS only. Needed once; afterwards every run rebuilds and reloads it |
| `--no-daemon` | bash only | Skip that rebuild for this run |
| `--no-embedder` | bash only | Don't fetch the embedding model, about 330 MB. Search then matches words only |
| `-h`, `--help` | none | Print the installer's own header and exit |

Four older flags now stop with a message that names what replaced them: `--scope`, `--update` and `--hooks`, with their PowerShell twins, and `--mcp-server`, which exits `2`.

### Installed tree

| Path | Contents |
|---|---|
| `<prefix>/agents/` | AgentM's own sub-agent |
| `<prefix>/skills/` | The shared skills: doctor, memory, console and design |
| `<prefix>/bin/agentmd` | AgentM's own program, which the session-start and prompt hooks run. `agentmd.exe` on Windows |
| `<prefix>/hooks/<name>/` | Each hook as a folder, with its entry merged into `<prefix>/settings.json` |
| `<prefix>/scripts/` | Helper scripts used across projects |
| `<prefix>/settings.json` | Hook entries. Yours are kept |
| `<prefix>/.agentm-config.json` | AgentM's settings |
| `~/.gemini/GEMINI.md` | A managed section telling Antigravity how to use the vault, when `~/.gemini/` exists |
| `~/.gemini/config/sidecars/agentm-watch/` | [AgentM Watch](Switch-On-AgentM-Watch), on a Mac where `~/.gemini/config/` exists. The app starts it switched off |

### What a re-run touches

| Path | Behavior on re-run |
|---|---|
| `<prefix>/agents/`, `skills/`, `hooks/` | Copied again |
| `<prefix>/scripts/` | Refreshed |
| `<prefix>/settings.json` | Merged, not overwritten. Hook entries are matched by command, so a refresh adds nothing twice, and entries you wrote yourself are kept |
| `<prefix>/.agentm-config.json` | The installer updates only the keys it owns (`harness_version`, `mode`, `installed_at`, `installed_shas`, `fragments`, `vault_path`, `state_mode`) and carries everything else forward, including every setting made with `agentm_config.py` |
| `~/.gemini/GEMINI.md` | Its managed section is refreshed; the rest of your file is untouched |
| The memory service | Rebuilt and reloaded if already installed. Skip it for one run with `--no-daemon` |

Project records (`PLAN.md`, `progress.md`, `features.json`) live in the vault, or in `<repo>/.harness/` when `--state-mode` is `local`. A refresh never touches them.

### What moves the first time

On a machine installed from a clone, the first release install also moves what the clone was holding:

| What | Where it goes |
|---|---|
| AgentM's hook entries in `~/.claude/settings.json` | Removed; the plugin registers the same hooks. Your own entries stay |
| AgentM's hooks, skills and agent under `~/.claude` | `~/.agentm/backups/package-install-<time>/` |
| Background jobs and their history | Copied to `~/.agentm/runner/`; the clone's copies are left alone |
| The background jobs' launchd job on macOS | Runs `current` instead of the clone |

The skills are called by the plugin's name afterwards: `/agentm:memory`, `/agentm:doctor` and `/agentm:console`.

### Exit codes

| Code | Meaning |
|---|---|
| `0` | Success |
| `1` | An argument error: an unknown flag, a retired flag, or an unexpected argument |
| `2` | `--mcp-server` was passed |
| other | A file could not be written or merged. The message on screen says which |

## Files

| Path | Purpose |
|---|---|
| [`install.sh`](https://github.com/alexherrero/agentm/blob/main/install.sh) | The installer for macOS and Linux |
| [`install.ps1`](https://github.com/alexherrero/agentm/blob/main/install.ps1) | The installer for Windows |
| [`daemon/internal/update/`](https://github.com/alexherrero/agentm/tree/main/daemon/internal/update) | `agentm-update`, which is `agentmd update` |
| [`scripts/agentm_config.py`](https://github.com/alexherrero/agentm/blob/main/scripts/agentm_config.py) | The settings that `agentmd config` does not take |

## Related

- [Setup guide](Setup-Guide): installing a release, choosing the vault, updating and uninstalling.
- [Compatibility](Compatibility): what each harness and operating system gets.
