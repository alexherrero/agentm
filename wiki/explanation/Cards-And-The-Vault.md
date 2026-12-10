# Cards and the vault

M keeps what it knows as cards in your vault. Here's what a card is, where it goes, and what you can do with one.

## A card is one note about one thing

A card is a Markdown file with a short block of properties at the top and the text below. An agent saved this one during a session:

```markdown
---
title: Billing uses Postgres 16
type: convention
why: Decided in the March spec; later work must not assume MySQL.
status: active
created: 2026-12-10T04:42:32Z
---

The billing service stores its data in Postgres 16, in a database called billing_main.
```

A real card carries a few more properties that M looks after, such as when it was last updated and other words someone might search for.

Each card holds one idea. A long afternoon of work becomes several small cards, not one long summary, because a small card is easier to find again.

## The six types

Every card has a type, and the type says what kind of thing it holds.

- **Preference:** how you want things done.
- **Convention:** a rule that has been decided and is expected to hold.
- **Reference:** a fact worth keeping.
- **Workflow:** how to do a thing, step by step.
- **Fix:** a specific problem and what resolved it.
- **Idea:** something worth doing that nobody has done yet.

## Where a card goes

M files each card for you, by its type. Preferences, conventions and references go in `memory/semantic/`. Workflows and fixes go in `memory/procedural/`. A new idea goes to `inbox/`, where it waits for you to look at it. The file is named after the card's title.

## Active and unfiled

A card's `status` says whether anyone has judged it. When the agent names the type and says why the card matters, the card is `active`. When it doesn't, the card is `unfiled`. An unfiled card is still found by search. It ranks lower, and it waits for a judgment, from you or from [Dreaming](Dreaming).

## The vault is yours

The vault is an ordinary folder, and every card in it is an ordinary file. Open one in any editor and change it. The memory service notices within a few seconds and searches the new text from then on. You can delete a card, and you can keep notes of your own beside M's.

If the vault is a Git repository, the memory service commits each change, so every card has a history. The [setup guide](Setup-Guide#keep-a-history-with-git) shows how to turn that on.

## Related

- [Recall](Recall): how cards reach your agent.
- [Dreaming](Dreaming): the optional nightly work that judges and improves cards.
- [Memory tools reference](Memory-MCP-Tools): every field an agent can set when it saves a card.
- [How AgentM works](How-AgentM-Works): the parts, and how they fit.
