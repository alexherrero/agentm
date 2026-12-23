# Compatibility

What AgentM runs on, and what each harness and operating system gets.

## Harnesses

| | Claude Code | Antigravity |
|---|---|---|
| The AgentM plugin, added by the installer | ✅ | ✅ |
| The memory tools, `memory_search` and `memory_capture` | ✅ | ✅ |
| A brief of what matters, added when a session starts | ✅ | ✅ |
| Matching cards, added before each message you send | ✅ | ✅ |
| A record of each session, written when it ends | ✅ | ❌ not yet |
| Checked on every pull request | ✅ | ✅ the install, with the real `agy` |

Both harnesses read and write the same vault, so what one learns is there for the other.

Codex and Gemini CLI are not supported. Antigravity's own CLI, `agy`, took Gemini CLI's place.

## Operating systems

macOS and Linux are fully supported. Windows is **experimental**: the installer and the hooks work, but the memory service and the background jobs don't run there yet.

| | macOS | Linux | Windows (experimental) |
|---|---|---|---|
| Install | One command, from a release | One command, from a release | `install.ps1` from a clone; no one-command install yet |
| The plugin's hooks | ✅ | ✅ | ✅ (PowerShell 7 or newer) |
| Memory service, with the search and capture tools | ✅ started by the installer, as a launchd agent | ✅ started by the installer, as a systemd user service | ❌ not yet |
| Background jobs | ✅ launchd agent | ✅ systemd user timer, or a cron line | ❌ not yet |
| The vault | `~/agentm-memory`, made by the installer, or the folder you name with `--memory-folder` | The same | Set the path by hand |
| Daily on-device notification | ✅ | ❌ | ❌ |
| Tests on every pull request | The full suite, and a real install under launchd | The full suite, and real installs under systemd | A narrower suite |

The [setup guide](Setup-Guide) covers the install on macOS and Linux, including [the memory service on Linux](Setup-Guide#the-memory-service-on-linux). [Run the background jobs](Run-The-Background-Jobs) has the scheduler set-up for both. On Windows, the [installer reference](Installer-CLI#installing-from-a-clone) has the `install.ps1` route.

## Where the vault can live

The vault is a folder of Markdown notes, and it can sit anywhere on your machine.

| Where | What you get | How |
|---|---|---|
| A folder on this machine | The default. One machine, nothing to set up | The installer makes it |
| A folder inside Google Drive | The same vault on more than one machine | [Sync with Google Drive](Setup-Guide#sync-with-google-drive) |
| A Git repository | A history of every change, which you can undo and back up. The memory service commits; it doesn't push or pull | [Keep a history with Git](Setup-Guide#keep-a-history-with-git) |

Git works together with either of the first two. The search index is not part of the vault. It stays on each machine, in `~/Library/Application Support/agentm` on macOS and `~/.local/state/agentm` on Linux, and can be rebuilt from the vault at any time.

## crickets

AgentM pairs with [crickets](https://github.com/alexherrero/crickets), a toolkit of development workflows that keep each project's plans, progress and decisions in the vault. Neither needs the other. crickets is tested on the same three operating systems.
