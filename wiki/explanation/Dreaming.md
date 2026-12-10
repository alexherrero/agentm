# Dreaming

M dreams. While you're away, it goes through the day's sessions, writes up what they taught, and tidies the vault, so the cards get better instead of messier. Here's what happens in a night, what it costs, and how to keep an eye on it.

Dreaming is optional. It runs as background jobs, and none are on after an install; the [setup guide](Set-Up-AgentM#5-turn-on-dreaming) shows how to turn them on. Without it, everything else works: cards are saved and recalled the same way, they just aren't filed or tidied.

## A night, in order

1. **Lessons.** For each project worked on that day, M reads the sessions and writes up to five lessons as cards. This calls a model through your `claude` command.
2. **Filing.** The nightly enrichment gives each unfiled card a type, a summary and a score, and files the ones worth keeping. This calls a model too, and ships turned off.
3. **Judging.** Two more jobs that call a model, also off when shipped: one sorts the ideas you mentioned in passing, and one merges a rule that has been stated twice.
4. **The dreaming pass.** A program, `agentmdream`, tidies the vault with no model at all. It moves cards along their lifecycle (see [Memory](Memory-Cards#over-time)), collapses exact copies, refiles cards in the wrong folder, turns candidates that keep coming up into cards, and redraws the maps that link the vault together: a calendar, a map of each folder, and each project's tracker.
5. **The report.** A last check lists what needs your judgment, such as cards that may say the same thing, and changes nothing.
6. **The morning note.** One page, `diagnostics/morning/latest_morning_note.md` in the vault, says what ran, what needs you, and what the night spent. It can also be sent as a notification or an email.

Once a week, another job, off when shipped, writes a lesson that has turned up in three or more places.

## Safe by design

- **It runs only when there is something to do.** The dreaming pass waits until enough time has passed and something has happened since the last one: a card saved, or a real recall.
- **Every change is written down.** Each pass is recorded in a journal, and a card is never deleted without a record of it written first. With the vault in Git, every change is also a commit you can undo.
- **Your own folders are left alone.** `projects/`, `personal/` and `standards/` are never archived or deleted.
- **You choose what spends money.** Only the jobs that call a model cost anything, and the ones that cost most ship turned off. A job file can be set to report what it would do without doing it.

## See also

- [Memory](Memory-Cards), for what a card is and how it ages.
- [Read the morning note and the nightly scorecard](Read-The-Nightly-Scorecards).
