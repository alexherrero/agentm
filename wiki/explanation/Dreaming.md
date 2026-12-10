# Dreaming

Dreaming is the work M does while you are away. It is optional, and it is off until you turn it on. It runs as background jobs that your computer starts on a schedule.

## What it does

**It tidies the vault.** M collapses exact copies of a card, refiles a card that sits in the wrong folder, and redraws the vault's maps. It archives a card nobody has recalled in five years, and deletes it after seven. The short records M keeps of each session go sooner: archived after a year, deleted after three. Preferences, conventions and your project records are never archived. This part calls no model. M writes down each change before it makes it, and makes only a few of each kind a night, so a mistake shows up in the morning note before it has gone far.

**It writes up lessons.** M reads the day's Claude Code sessions and writes down what was learned in them, up to five lessons for each project. A lesson becomes a new unfiled card, or a few lines added to a card you already have.

**It improves existing cards.** M gives a card a better title, tags, a one-line summary and links to related cards. What it adds to the text goes under a dated "Added by dreaming" heading. The words the session wrote are never changed. A card it is confident about becomes active.

**It leaves a morning note.** The note says what ran, what needs you, how the vault is doing and what the night spent. It is rewritten each night at `diagnostics/morning/latest_morning_note.md` in the vault.

## What it costs

Tidying and the morning note call no model, so they cost nothing.

Lessons and improving cards call Claude through the `claude` command, signed in as you, so they spend from your own plan. Lessons stop at $0.60 for a project and $4 for a night. Improving cards stays off until you turn it on by name. The jobs that spend also share one daily ceiling, $30 unless you set another in `~/.agentm/runner/budget.yaml`.

## What it needs

- PyYAML, for the Python that runs the jobs.
- The `claude` command, signed in, for lessons and for improving cards.

Lessons come from Claude Code sessions. Antigravity sessions are not written up yet.

## Turning it on

[Run the background jobs](Run-The-Background-Jobs) shows how to start the scheduler and choose the jobs you want. Each job is a small file, and the file says whether the job is live.

## Related

- [Cards and the vault](Cards-And-The-Vault): what Dreaming works on.
- [Recall](Recall): how the cards it improves reach your agent.
- [Setup guide](Setup-Guide): installing M and its optional parts.
