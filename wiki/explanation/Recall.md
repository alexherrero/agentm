# Recall

Recall is how the right cards reach your agent without you asking. It happens at two moments: when a session starts, and before each message you send. The agent can also search for itself.

## When a session starts

M adds every note in the vault's `standards/` folder to the conversation, whole. That folder is for the few rules you want every session to know, such as how you like commits written or what must never be touched.

A new vault has no `standards/` folder, so nothing is added until you make one. Keep it small. Notes are added whole or not at all, up to a budget of about 20,000 tokens on Claude Code and half that on Antigravity.

If the folder you are working in belongs to a project that [crickets](https://github.com/alexherrero/crickets) has set up, M also adds a short brief: where the project stands, the next step, and the last few lines of its progress log.

## Before each message

M picks the distinctive words out of what you typed and asks the memory service for the cards that match them. It adds up to five to your message. A card too long to add whole is added as an excerpt.

Your agent is told what these are: candidates matched by their words, not checked answers. It is expected to judge them, not repeat them.

## When the agent searches for itself

The plugin gives the agent two tools, one to search the vault and one to save a card. The search tool tells the agent to use two or three distinctive words, and to try another wording before it decides that nothing is there. The [memory tools reference](Memory-MCP-Tools) has the details.

## What ranks lower, and what is left out

Not every card has the same standing.

- **Unfiled cards rank lower.** A card nobody has judged is still found, below the ones that have been.
- **Archived and replaced cards are left out.** They stay on disk, and a search finds them only when it asks for them.
- **Projects keep to themselves.** In a session that belongs to a project, cards from other projects rank lower. A project can also keep its cards to its own folders, or keep another project's cards out.

Search matches words today, not meaning. [Known issues](Known-Issues) says why.

## Related

- [Cards and the vault](Cards-And-The-Vault): what a card is and where it goes.
- [Dreaming](Dreaming): the nightly work that judges unfiled cards.
- [How AgentM works](How-AgentM-Works): the parts, and how they fit.
