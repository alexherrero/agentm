<!-- mode: index -->
# Host adapters

_One harness, three hosts — the same phases reach Claude Code, Antigravity 2.0, and the Antigravity CLI through host-shaped entrypoints, and where a host can't follow, the gap is named._

The phase workflow is host-agnostic, but each host invokes it differently. An adapter per host maps the six phases onto that host's native surface — slash commands on Claude Code, prompted entrypoints on Antigravity — while the canonical phase specs stay in one place: the crickets **development-lifecycle** plugin, since the V5 unbundling (the [AgentM HLD](agentm-hld)). Supported hosts are **Claude Code · Antigravity 2.0 · Antigravity CLI**.

## How it works

The installer emits one adapter tree per supported host; the host's own loader reads it:

| Host | Adapter tree | Phase entrypoint |
|---|---|---|
| **Claude Code** | `.claude/` | `/plan` · `/work` · `/review` · `/release` · `/bugfix` |
| **Antigravity 2.0 / CLI** | `.agents/` (+ global `~/.gemini/GEMINI.md` at user scope) | prompted "run the &lt;phase&gt; phase" entrypoints |

Each adapter points back to the canonical spec rather than restating it, so a phase's contract is defined once and honored everywhere. Antigravity reads the same on-host config as Claude Code, so state resolution doesn't change with the host.

## How it fits

- **[Phases](Phases)** — the workflow the adapters expose. Adapters define *how a host invokes* a phase; Phases defines *what the phase does*.
- **[Toolkit interface ↔ crickets](Toolkit-Interface)** — crickets primitives install per host through the same adapter destinations.
- **[Device-Wide Substrate](Device-Wide-Substrate)** — every host reads one on-host config, so state is device-wide regardless of which host runs.

## Host gaps

- **Antigravity authoring gaps.** Scheduling/triggers and multi-agent orchestration have no file-based authoring path on Antigravity, so some automation is Claude-first; the gap is named rather than worked around silently.
- **Antigravity hooks.** `agy` 1.4 added a file-based hook surface, and agentm uses it: `install.sh` builds an `agy` plugin named `agentm` from the installed hooks and registers five of them there, each as `agentmd hook <name> --host antigravity`: the session-start recall, the project brief, the per-message recall, the worktree guard and the verify hook. What stays Claude Code's is reflection, and the two things the session-start hook does for it: the crash-recovery marker (it names the host's transcript, which the idle job reads in Claude Code's format) and the shown-once briefing. Two limits come from `agy`. It cuts one injected message at 49,309 characters, so the recall hooks cut their text at 40,000 there, which leaves room for the whole security note at session start. And it runs the command when a hook times out after 15 seconds, so the worktree guard refuses after 10 when it could not tell where the worktree would go. [The adapter README](https://github.com/alexherrero/agentm/blob/main/adapters/antigravity/README.md#automatic-recall-on-antigravity) has the detail.
- **Vestigial `.gemini/` adapter.** The installer still emits a `.gemini/` tree for the Gemini CLI — a **dropped** host (v2.4.0). It is not a supported surface; it remains pending reconciliation, not active maintenance. (`~/.gemini/GEMINI.md` is unrelated — that's Antigravity 2.0's global rules file, a supported surface.)

## See also

Detail:

- [Compatibility](Compatibility) — which surfaces are supported and what each host can honor.
- [Foundations HLD — drop Codex + crickets split](agentm-foundations-hld) — the decisions that shaped the host set.

[Architecture](Architecture) · [Reference](Reference) · [Home](Home)
