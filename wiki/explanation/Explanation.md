<!-- mode: index -->
# Explanation

These pages explain *why* AgentM works the way it does — the choices behind it and the trade-offs each one accepts. If you are looking for technical specifications, see [Reference](Reference). To see why AgentM exists and what its parts are, read [How AgentM works](How-AgentM-Works); [Architecture](Architecture) goes into detail on each part.

## Start here

Four pages cover how M works, in plain words. Read them in this order.

- **[How AgentM works](How-AgentM-Works)**: why M exists, and what each of its parts does.
- **[Cards and the vault](Cards-And-The-Vault)**: what a card is, where it goes, and what you can do with one.
- **[Recall](Recall)**: how the right cards reach your agent, and what ranks lower or is left out.
- **[Dreaming](Dreaming)**: the optional nightly work, what it changes, and what it costs.

## Going deeper

These pages explain the choices behind the design. They are written for people who work on M.

- **[Memory↔storage seam](Storage-Seam-Concepts)** — why the engine uses an interface for generalized storage access, and why the default store is plain markdown.
- **[Memory↔process seam](Memory-Process-Seam)** — why a process reaches the engine through a client, and why that dependency is one way.
- **[Soft composition and hard composition](Soft-Composition)** — why in plugins `enhances:` and `requires:` stay separate, and what the capability resolver does.
- **[Auto-detect + Auto-configure](Auto-Detect-Configure)** — why the first session proposes a config and waits for your approval, and why it lives in `project.json`.
- **[Auto-orchestration](Auto-Orchestration)** — why the memory skills became something automatic instead of explicitly requested, and how the briefing, idle work, and phase dispatch stay quiet until they are needed.
- **[Single-repo state mode](Single-Repo-State-Mode)** — why AgentM falls back to repo-local state when there is no vault accessible.
- **[GitHub Projects integration](GitHub-Projects-Integration)** — why and how the harness mirrors your work onto a GitHub board.
- **[Named plans](Named-Plans)** — why the harness can hold more than one active plan in a single shared vault.
- **[Health scorecard](Health-Scorecard)** — the nightly health-tier scorecard's own reasoning: why it's advisory-only, and why a dark check counts for neither the family score nor against it.

## See also

[Designs](Designs) · [Architecture](Architecture) · [Reference](Reference) · [Home](Home)
