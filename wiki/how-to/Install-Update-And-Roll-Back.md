# How to install, update and roll back a released AgentM

> [!NOTE]
> **Goal:** Run AgentM from a released package, with no clone of the repository on the machine, and move between releases.
> **Prereqs:** macOS or Linux, `python3` with PyYAML, `bash` and `curl`. Windows has no package install; see [Install AgentM](Install-Machine-Wide).

A released AgentM lives in `~/.local/share/agentm/`. Each release is unpacked to `releases/<version>/`, and `current` is a link to the one in use. Claude Code, Antigravity, the scheduled jobs and the memory daemon all read the release through that link.

> [!IMPORTANT]
> A machine installed from a clone keeps working as it does today, and is refreshed the way [Refresh an installed harness](Update-Installed-Harness) says. It moves to a package the first time you run one of the commands below.

## Steps

1. Install on a machine that has nothing:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/alexherrero/agentm/main/install.sh | bash -s -- --release
   ```

   It downloads the latest release, checks it against its checksum, and unpacks it. It also copies the daemon and the `agentm-update` command into `~/.local/bin`, installs the `agentm` plugin into Claude Code, and rebuilds the Antigravity plugin when `agy` is there.

2. Update to the latest release:

   ```bash
   agentm-update
   ```

   Prereleases are never picked. Nothing updates by itself.

3. Choose a release, or go back to the one before:

   ```bash
   agentm-update --version 10.12.0
   ```

   ```bash
   agentm-update --rollback
   ```

   The last three releases are kept, so going back needs no download. A rollback takes the daemon binaries back too. It does not undo changes to your notes; the vault's own git history does that.

4. Open a new Claude Code session. A session that was already open keeps the hooks it started with.

## What moves the first time

On a machine installed from a clone, the first package install also moves what the clone was holding:

| What | Where it goes |
|---|---|
| AgentM's hook entries in `~/.claude/settings.json` | Removed; the plugin registers the same hooks. Your own entries stay |
| AgentM's hooks, skills and agent under `~/.claude` | `~/.agentm/backups/package-install-<time>/` |
| Scheduled jobs and their history | Copied to `~/.agentm/runner/`; the clone's copies are left alone |
| The runner's launchd job on macOS | Runs `current` instead of the clone |

The skills are called by the plugin's name afterwards: `/agentm:memory`, `/agentm:doctor` and `/agentm:console`.

## Verify

`agentmd version` prints the release you installed, and `readlink ~/.local/share/agentm/current` names it.

## When it stops

| Exit | Meaning |
|---|---|
| `0` | Done |
| `1` | Nothing was switched: a checksum, a download, the release's own health check, or a scheduled job that was running |
| `3` | The release is in use, and a later step named on screen did not finish. Run the command again |

Flags and files are in the [Installer CLI reference](Installer-CLI).
