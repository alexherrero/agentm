# How to refresh an installed harness

> [!NOTE]
> **Goal:** Pull a newer AgentM version onto a machine that already has one installed, without losing anything you configured.
> **Prereqs:** AgentM installed (see [Install AgentM](Install-Machine-Wide)), and the agentm repo or an unpacked tree on your machine.

This page is for a machine installed from a clone or an unpacked tree. A machine that runs a released package is refreshed by [agentm-update](Install-Update-And-Roll-Back), and the installer refuses to run there.

Re-running the installer **is** the refresh. There is no separate update flag: `--update` was retired along with the per-project install, and passing it now fails rather than being silently ignored.

## Steps

1. Pull the latest AgentM:

   ```bash
   git -C /path/to/agentm pull
   ```

2. Re-run the installer. It takes no target path:

   ```bash
   bash /path/to/agentm/install.sh
   ```

   Or on Windows:

   ```powershell
   pwsh -NoProfile -File C:\path\to\agentm\install.ps1
   ```

3. Confirm the recorded version:

   ```bash
   python3 -c "import json,os; print(json.load(open(os.path.expanduser('~/.claude/.agentm-config.json')))['harness_version'])"
   ```

## Why there is no update flag

The installer copies everything it installs, every run, so re-running it is already a refresh. There used to be a source mode that symlinked the customizations into a clone, and a launcher that re-ran the installer it recorded; both went in task 211, and a re-run deletes the records they kept (`source_clones`, `installer_source`).

## What a refresh touches

| Path | Behavior on re-run |
|---|---|
| `<prefix>/agents/`, `skills/`, `hooks/` | Re-copied |
| `<prefix>/scripts/` | Refreshed |
| `<prefix>/settings.json` | **Merged, not overwritten.** Hook registrations are deduped by command, so a refresh adds nothing twice — and entries you wrote yourself are preserved |
| `<prefix>/.agentm-config.json` | The installer updates only the keys it owns (`harness_version`, `mode`, `installed_at`, `installed_shas`, `fragments`, `vault_path`, `state_mode`), deletes the retired `source_clones` and `installer_source`, and carries everything else forward — including every `plugins.*` key set via `agentm_config.py` |
| `~/.gemini/GEMINI.md` | Its managed AgentMemory section is refreshed; the rest of your file is untouched |
| The memory daemon | Rebuilt and reloaded if already installed, so a harness refresh is also a daemon refresh. Skip it for one run with `--no-daemon` |

Your project state — `PLAN.md`, `progress.md`, `features.json` — lives in the vault (or `<repo>/.harness/` under [single-repo state mode](Single-Repo-State-Mode)), not in the install prefix. A refresh never touches it.

## Verify

Running the installer twice back-to-back should be a no-op the second time: same exit code, and the same number of hook registrations in `settings.json`. If a second run keeps adding entries, the merge is broken — that's what `smoke-install-bash.sh` asserts on every CI run.

See [Installer CLI reference](Installer-CLI) for every flag. See the [Foundations HLD](agentm-foundations-hld) for why the installer boundary exists.
