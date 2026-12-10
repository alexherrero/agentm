# Recall

Recall is how cards get back into a session. Most of it happens without anyone asking: M hands the agent what it should know before the agent starts work. Here's when that happens, how cards are picked, and what is left out.

## When

- **At the start of a session.** M hands over your standing rules: every card in the vault's `standards/` folder, whole. This is the place for things that should always apply, such as how you like commits written. On Claude Code, a short briefing on the project you are in comes with them.
- **Before each message you send.** M searches the vault for your message and hands over the five best cards, each in full, leaving out any it already gave at the start. It has under a third of a second to do it, so a slow search never holds you up.
- **When the agent asks.** The agent can search the vault itself with the `memory_search` tool, as often as it likes, when it needs more than it was given.

The first two work the same on Claude Code and Antigravity. Prompts sent by scripts and other programs get no recall.

## How cards are picked

Search matches words: the search before each message looks for cards that share words with your message, and the agent's own searches, by default, need every word in the same card. A card's title and its alternate phrasings count for more than its body. A card that has never been judged, or that was marked unimportant, ranks lower, but nothing is hidden for that reason: the best match still comes first.

With an embedding model installed, search can also match by meaning, which finds a card written in different words from the question. A release install doesn't include one, so out of the box recall matches words only. That is why two or three distinctive words find more than a whole sentence, and why a card with a good title and a few alternate phrasings is easier to find.

## What is left out

- Cards that have been replaced by a newer one, and cards in the archive. The agent can still ask for archived cards when it searches.
- Session records, unless the message asks about a time ("what did we do last Tuesday?").
- Cards a project has asked to keep out. A project can keep another project's cards out of its sessions, or keep its own cards to its own folders.

## See also

- [Memory](Memory-Cards), for what a card is and who writes them.
- [Memory tools reference](Memory-MCP-Tools), for every search option.
