# Compatibility

This page lists the hosts and surfaces AgentM is verified to run with.

## Supported hosts

| Host | Adapter dir | Phase commands | Status |
|---|---|---|---|
| **Claude Code** (Anthropic CLI / IDE extension) | [`adapters/claude-code/`](https://github.com/alexherrero/agentm/tree/main/adapters/claude-code) | `/setup` `/plan` `/work` `/review` `/release` `/bugfix` | ✅ first-class — primary development surface, CI-verified on every PR |
| **Antigravity** (Google IDE + Antigravity CLI) | [`adapters/antigravity/`](https://github.com/alexherrero/agentm/tree/main/adapters/antigravity) | Equivalent entrypoints invoked via `AGENTS.md`-aware prompts | ✅ supported — the vault rule, the `memory_search` / `memory_capture` tools, and automatic recall (the session-start brief and a recall before each message, from the same hooks Claude Code runs) work. Reflection (`memory-reflect-stop`, `memory-reflect-idle`) stays Claude Code's. CI checks the install writes the rule, registers the daemon and installs the hooks plugin, using a stand-in `agy`; the tests run the real hook scripts through the real adapter on `agy`'s documented payloads; nothing in CI runs the real `agy` |

Both adapters act as thin shims for agentm's own surfaces. These surfaces include always-on rules and utility skills. The phase loop these commands invoke ships in the crickets **development-lifecycle** plugin. This began with the V5 unbundling per the [AgentM HLD](agentm-hld). AgentM no longer vendors the phase specs. To add a host, you add an adapter directory. You verify the canonical specs still apply. You do not rewrite the harness.

## Supported operating systems

macOS and Linux are fully supported. Windows is **experimental**: the installer and the hooks work, but the memory daemon and the background jobs do not run there, and its tests are narrower.

| | macOS | Linux | Windows (experimental) |
|---|---|---|---|
| Install | Release package, one command | Release package, one command | `install.ps1` from a clone; no release package |
| Claude Code and Antigravity hooks | ✅ | ✅ | ✅ (PowerShell) |
| Memory daemon (search and capture tools) | ✅ set up by the install as a launchd agent, tested in CI | ✅ set up by the install as a systemd user service, tested in CI | ❌ |
| Background jobs | ✅ launchd agent | ✅ systemd user timer or a cron line, tested in CI | ❌ no scheduler set-up |
| Memory folder | `~/agentm-memory`, made by the install, or the folder `--memory-folder` names (a Google Drive vault, say) | the same | ❌ set the path by hand |
| Daily on-device notification | ✅ | ❌ | ❌ |
| Tests on every pull request | Full suite ([`tests-mac.yml`](https://github.com/alexherrero/agentm/blob/main/.github/workflows/tests-mac.yml)), plus a real launchd run of the install ([`clone-free.yml`](https://github.com/alexherrero/agentm/blob/main/.github/workflows/clone-free.yml)) | Full suite, plus real systemd runs of the jobs, the daemon and the install ([`tests-linux.yml`](https://github.com/alexherrero/agentm/blob/main/.github/workflows/tests-linux.yml), [`clone-free.yml`](https://github.com/alexherrero/agentm/blob/main/.github/workflows/clone-free.yml)) | A narrower suite ([`tests-windows.yml`](https://github.com/alexherrero/agentm/blob/main/.github/workflows/tests-windows.yml), PowerShell 7+) |

[Run the background jobs](Run-The-Background-Jobs) has the scheduler set-up for macOS and Linux, and the [setup guide](Setup-Guide#the-memory-service-on-linux) covers the memory service on Linux.

The single aggregate `CI` badge in the README and wiki Home rolls up all three OS workflows into one status. To drill into a failure, you click the badge. You open the Actions tab. You pick the failing OS.

Every OS runs its own workflow on every pull request, with check depth varying by platform. Windows runs a narrower check suite than Linux and macOS. The deeper engine, hook-resolution, and phase-lifecycle `verify-*.sh` gates run on Linux and macOS only. See [CI-Gates](CI-Gates) for a gate-by-gate breakdown of what runs where.

## Vault storage & sync

The MemoryVault is a folder of markdown. You can place it anywhere on your machine. To back it up and sync it across devices, you pick a transport:

| Option | Status | Best for |
|---|---|---|
| **Google Drive** | ✅ recommended right now | the simplest setup — background sync across devices with nothing to run. See [Sync with Google Drive](Setup-Guide#sync-with-google-drive). |
| **git** | forthcoming (turnkey via [vault-git](https://github.com/alexherrero/crickets/wiki/crickets-vault-git)) | version history, off-device backup, and a safe chat-write path. Doable manually today; turnkey once `vault-git` ships. |
| **Device-local (no sync)** | ✅ supported | one machine, zero vault/Drive dependency. See [Single-repo state mode](Single-Repo-State-Mode). |

The search index stays device-local (`~/.agentm/memory/_meta/`). It never syncs.

## Sibling repo

AgentM pairs with **[Crickets (`crickets`)](https://github.com/alexherrero/crickets)**. Crickets provides the customization surface. This includes skills, hooks, sub-agents, bundles, MCP servers, and slash commands. CI tests Crickets on the same OS matrix. Both repos ship paired releases per the [Foundations HLD](agentm-foundations-hld).

## Out-of-scope hosts

Hosts that previously had adapters but were dropped:

- **Codex** — dropped in v1.0.0 (2026-05-11) per the [Foundations HLD](agentm-foundations-hld). The surface diverged from `AGENTS.md`-aware tooling. Maintaining parity took too much effort.
- **Gemini CLI** — dropped in v2.4.0 (2026-05-17). Google replaced Gemini CLI with the new Antigravity CLI. AgentM follows the upstream consolidation. Antigravity CLI adapter work is roadmap item #17.

## When a host stops working

If a host's CI starts failing or an adapter goes stale:

1. You check the host's release notes for surface changes (`.claude/` shape, `.agents/` shape — formerly `.agent/`, command syntax, etc.).
2. You verify the adapter's per-host paths still match. You reference each customization's `supported_hosts` in its manifest.
3. You run `bash scripts/smoke-install-bash.sh` locally. A failure on the affected host reproduces the bug.
4. You patch the adapter shim or the canonical spec. You choose the layer that resolves the surface change.

For new hosts, you read the [Foundations HLD](agentm-foundations-hld) for the adapter contract.
