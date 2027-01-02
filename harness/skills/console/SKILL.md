---
name: console
description: Terminal-first (with an --html mode) report that composes agentm's existing observability surfaces — the health index + family table, queue-status-lite, the board-drift one-liner, spend from the observability rollup, and a memory-activity section (inbox, newest curated entries, heat-policy decay report) — behind one entry point. Builds nothing new underneath; every section reads or shells out to a surface that already exists and is independently invocable on its own.
kind: skill
supported_hosts: [claude-code, antigravity]
version: 0.1.0
---

# console — the unified observability report

`/console` answers "what is agentm doing right now?" in one read — instead of running `scripts/status.py`, `scripts/queue_status_lite.py`, a board-drift check, an observability-console render, and a memory-vault glance separately. It is a **static, on-demand report, not a live dashboard service** — the same "static derived data needs no daemon" call the Autonomy arc's design already made for the observability console this skill extends (`wiki/designs/agentm-autonomy.md`, "Out of scope").

**Not for:** a live/continuously-refreshing view (there is no daemon behind this — re-run the skill to refresh), or a substitute for any of the deeper commands it composes (`/doctor` for install-health, `/memory` for the memory engine's own sub-commands, `/report-board-drift` for the operator-confirmed drift-correction cycle). `/console` is the glance; the composed commands are where you go deeper.

## Where agentm is

Put this line first in every shell call that uses `$AGENTM`, since a variable set in one call is gone in the next. It follows the rule every hook does, as `harness/hooks/lib/locate-agentm.sh` has it: `AGENTM_HOME` when set, else the installed release, and nothing else. If `AGENTM_HOME` names a folder that isn't an agentm tree, stop and say so; don't use another copy.

```bash
AGENTM="${AGENTM_HOME:-$HOME/.local/share/agentm/current}"
```

## Modes

| Mode | What it does |
|---|---|
| `python3 "$AGENTM/harness/skills/console/scripts/console.py"` | Terminal report: ten sections (Latest brief, Health, Plans, Board drift, Spend, Runner jobs, Memory activity, Machinery, Vault doctor, Vault lint), each under its own heading, then where the HTML pages are. |
| `python3 .../console.py --html [--output PATH]` | Writes the same ten sections as one static HTML page. The default path is `~/.cache/agentm/telemetry/console.html`. |

## The HTML page

Run it when you want to see what needs a look. The page is one file and loads nothing. It follows your system's light or dark setting.

- The top says how many sections need a look, how many have no data, and when the page was made. It names the sections that need a look, worst first. Each name opens its section and goes to it. The line is green only when nothing needs a look and no section lacks data.
- Five numbers follow: health, total spend, active plans, late jobs and vault check errors.
- Each section folds. Its closed row shows a status (Act, Look, OK, Info or No data), a count and its main figure. Sections marked Act or Look start open. A section with no data says why.
- Every table sorts on every column. A table with more than 10 rows also has a filter box and a "Show all" button, and starts with 10 rows. Without scripts, every row shows.
- Every table fits a phone. There the plans, checks and lint tables show each row as a block, with the column headings above as sort buttons. A table that is wider than its window says so and fades at the cut edge.
- A job switched off in its manifest says "Switched off". It counts as neither late nor on time.
- The vault lint section lists the findings of the latest lint report. It is marked Act when the report has an error. Warnings and info alone leave it OK. A finding takes three lines at most. Open it, by mouse or keyboard, to read the whole fix or the other paths. A line it can't read is shown as it is.
- A health family that had no checks says "no checks", and the closed Health row says how many had none. When the history can't tell that apart from a score of 0, you see the 0.

`console.py` reads each source once and `console_page.py` draws the page. Both ship in this skill's folder.

Both modes are read-only: nothing here mutates the repo, the vault, or the GitHub project board. The board-drift section calls the read-only drift *detector* only (one `gh issue list` read) — never the comment-posting `/report-board-drift` cycle. The heat-policy section always runs in dry-run mode (never passes `--apply`).

## What each section composes (and where to look if a section says "n/a")

- **Latest brief** — the morning note's date and headline, from `<vault>/diagnostics/morning/latest_morning_note.md`. With no morning note, the digest written last under `<vault>/diagnostics/digests/`.
- **Health** — `scripts/status.py`, which reads `scripts/health/health_score.py`'s health-history ledger (the vault, when one resolves, else a device-local fallback — `resolve_history_path()`). Says "n/a" outside an agentm dev checkout, or if no scorecard has ever been recorded (run `bash scripts/health/run-fast-tier.sh | python3 $AGENTM/scripts/health/health_score.py --history` once).
- **Plans** — `scripts/queue_status_lite.py`, the coordinator's read-only glance over every active plan: a project's open tasks, or a repo-local `.harness/` pair for a project with no vault.
- **Board drift** — crickets' github-projects plugin's `scripts/check_project_sync.py`, from wherever a host installed it (the plugin's own `.harness/project.json` must resolve a `github.repo`). Says "n/a", naming the missing plugin, if it is not installed, or reports the detector's own graceful-skip line if this repo isn't board-synced.
- **Spend** — `scripts/runner/aggregator.py` refreshes the SQLite rollup (best-effort; a missing tokens plugin means no refresh, not a failure) and `scripts/health/observability_console.py` reads it. **Total spend** covers every recorded session and equals the sum of the model table. **Spend in named plans** is the part that carries a plan's name.
- **Runner jobs** — each registered job's last real run, from the runner's own markers, flagged when it is overdue.
- **Memory activity** — the count of memories waiting for review, the five most recently changed entries under `<vault>/memory/`, and the heat-based always-load report (a dry run, which changes nothing). Says "n/a" if no vault resolves (`$MEMORY_ROOT` or `plugins.obsidian-vault.vault_path`).
- **Machinery** — `scripts/machinery_doctor.py`.
- **Vault doctor** — crickets' obsidian-vault plugin's `scripts/doctor_vault.py`, run live.
- **Vault lint** — the latest report under `<vault>/diagnostics/lint/`, which the weekly `vault-lint` job writes.

## Known scope limits (v1)

- No recall-trace substrate — "why did entry Y get recalled into this session" is out of scope for v1 (it needs machinery this skill does not build; see `CONSOLIDATION-VERDICT.md` Ruling 7).
- The Health, Plans, Spend, Runner jobs and Machinery sections need an agentm development copy, because they read its `scripts/`. Outside one they report "n/a".
- Latest brief, Memory activity and Vault lint need only a vault. Board drift and Vault doctor need a crickets plugin: github-projects and obsidian-vault.
