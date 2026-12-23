<!-- mode: reference -->
# Memory tools reference

The memory service gives an agent two tools: one to search the vault and one to save a card. They are served over MCP at `http://127.0.0.1:7821/mcp`, which answers only requests from this machine. The installer connects them to Claude Code and Antigravity under the name `agentmemory`.

## ⚡ Quick Reference

| Tool | Needs | What it does |
|---|---|---|
| `memory_search` | `query`, `cwd` | Finds the cards that match a few words |
| `memory_capture` | `text` | Saves one card, at once |

There are two tools on purpose. An agent searches, reads what comes back, and searches again in other words.

## `memory_search`

| Parameter | Type | Default | Notes |
|---|---|---|---|
| `query` | string | required | Two to five distinctive words, not a sentence |
| `cwd` | string | required | The absolute path of the folder the agent is working in. A project can keep its notes to its own folders, and this is how the search knows which rules apply |
| `k` | integer | `5` | How many results to return, from 1 to 50 |
| `mode` | string | `and` | `and` needs every word of `query` in one note. `fusion` matches any part of them. `hybrid` adds search by meaning, which needs an embedding model |
| `question` | string | none | The full question in plain words. Read only when `mode` is `hybrid` |
| `after` | string | none | Only notes captured on or after this date, as `YYYY-MM-DD` or RFC 3339 |
| `before` | string | none | Only notes captured before this date |
| `include_archived` | boolean | `false` | Also return cards that have been archived |

It returns `results`, a `note`, and counts of what was matched and what was held back. Each result has the note's `path`, a `score` where larger is better, when it was `captured`, and a `snippet`. `note` is set when the caller should know something, such as an empty result.

Results are candidates matched by their words, not checked answers. The tool's own description tells the agent to judge them, and to try two or three wordings before it answers "nothing found".

## `memory_capture`

| Parameter | Type | Default | Notes |
|---|---|---|---|
| `text` | string | required | The fact, in plain prose. One idea per card |
| `title` | string | from the text | Counts for more than the body in search, so a good one is worth writing |
| `type` | string | `preference` | One of `preference`, `convention`, `reference`, `workflow`, `fix` or `idea` |
| `summary` | string | none | One line: what this is and when it applies |
| `why` | string | none | Why this was kept, in a sentence or two. Written only when the agent knows |
| `importance` | integer | none | From 1 to 10 |
| `tags` | list of strings | none | |
| `aliases` | list of strings | none | Other wordings someone might search for later |
| `related` | list of strings | none | Notes this one sits beside |
| `project`, `task` | string | none | The project and task the session is working on, when it has them |
| `cwd` | string | none | The folder the session runs in. Used to find the project when `project` is not given |
| `source` | string | asked for | How this arrived: `operator-direct`, `conversation`, `external-fetch` or `inbox`. It decides whether the card is marked trusted. A call without it still lands, with no mark |
| `source_id` | string | none | Where it came from, as `<namespace>:<ref>`. Capturing the same source under the same title again updates that card |
| `source_url` | string | none | The address of the page it was fetched from |
| `space` | string | `memory` | Which part of the vault to write into |

A capture writes the file and updates the index in one step. It makes no model call and needs no network, so it works offline.

A card that names its `type` and gives a `why` is filed as `active`. One that doesn't is filed as `unfiled`: it is fully searchable, ranks lower, and waits for the nightly pass to judge it. The agent can't set the status itself.

## Related

- [Memory service reference](Memory-Daemon): everything the service does, in depth. It is written for maintainers and kept in the repository.
- [How AgentM works](How-AgentM-Works): where the memory service fits.
