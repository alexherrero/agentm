# Memory

M keeps what it learns as cards: small Markdown files in the vault, one idea each. Here's what a card is, who writes them, and what happens to them over time.

## A card

A card is a plain text file you can open in any editor. A short header holds its properties, and the body says the thing worth remembering:

```markdown
---
title: Staging database
type: convention
summary: the staging database name and the Friday rule
why: A migration on a Friday broke staging over a weekend.
status: active
lifecycle: active
created: 2026-12-10T04:29:53Z
updated: 2026-12-10T04:29:53Z
slug: staging-database
---

The staging database is heron-7, and nothing migrates on a Friday.
```

Every card has one of six types. Preferences, conventions, references and ideas are facts, and go in `memory/semantic/`. Workflows and fixes say how to do something, and go in `memory/procedural/`. A card with no type given is a preference.

Small cards are the point. Search finds a short card about one thing far more easily than a long summary about many.

## Who writes them

- **Your agent**, through the `memory_capture` tool, when you ask it to remember something or it decides a fact is worth keeping. Saving a card is instant: no model call, nothing sent anywhere.
- **Claude Code's hooks**, which write a short record of each finished session to `memory/episodic/`. Antigravity doesn't write these yet.
- **[Dreaming](Dreaming)**, the optional overnight work, which writes up lessons from the day's sessions and files the cards that need it.
- **You.** A card is a file, so you can write one, change one or delete one by hand. The memory service notices within a second and updates its index.

## Judged and unfiled

A card that says its type and why it was kept is **active**: someone judged it worth keeping. A card that doesn't is **unfiled**: a candidate. Both can be found straight away, but an unfiled card ranks lower in search until it is filed. Filing is a job for Dreaming's nightly enrichment, which is off unless you turn it on.

A card can also carry an importance from 1 to 10. A low one ranks the card lower. When you set it by hand, M never overwrites it.

## Over time

The cards M observes for itself, the facts, how-tos and session records, have a lifecycle. A card nobody has recalled for five years is moved to an `archive/` folder, out of everyday search, and is deleted once seven years have passed since anything recalled it. Session records move faster: they go quiet after 90 days, are archived after a year, and are deleted after three. A real recall before a card is archived resets its clock. These moves are made by Dreaming, so without it nothing moves at all.

Everything you keep in your own folders, such as `projects/`, `personal/` and `standards/`, is never archived or deleted by M.

## Where it all is

The vault is the folder the cards live in, `~/agentm-memory` unless you chose another. The memory service keeps a search index of it outside the vault, which can be deleted at any time and is rebuilt from the files. If the vault is a Git repository, the memory service commits each change, so nothing it does is lost. The [setup guide](Set-Up-AgentM#2-where-the-vault-lives) shows how to move the vault, sync it, and keep its history.

## See also

- [Recall](Recall), for how cards get back into a session.
- [Memory tools reference](Memory-MCP-Tools), for every field a capture takes.
