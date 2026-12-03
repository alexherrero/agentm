<!-- mode: index -->
# Internals

This area holds the pages written for the people who maintain AgentM rather than the people who use it. It lives in the repository beside the rest of the wiki, and nothing in it is published to the GitHub wiki. Readers find it by browsing the `wiki/` folder in the repository.

## What lives here

- **[Designs](Designs)** — the design records: what each part of AgentM is meant to do and why it was built that way, with a dated log of later changes. They stay in `wiki/designs/`, because the planning tools and gates read them from that path, and they are part of this area even though they sit in their own folder.
- **Maintainer pages** — the CI gates, migrations, release history and the governance and contract notes that only matter when changing AgentM itself. They move into this folder as the user-facing wiki is rewritten.

## How it stays private

The publish step drops `wiki/designs/` and `wiki/internals/` before it writes the GitHub wiki, and it points any published link to one of these pages at the file in the repository instead. `check-wiki` refuses a user-facing sidebar that links into either folder, so a page here cannot drift back into the reader's navigation by accident.
