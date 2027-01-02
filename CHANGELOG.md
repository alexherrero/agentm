# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **A memory card you file by hand stays filed.** Add `filed_by: operator` to its frontmatter. The nightly pass then keeps its status, filing confidence, title, type and file name, whatever score the model gives it, and a low score no longer makes it dormant. The summary, tags, related links and the pass's own section still update, and the card still ages. Take the line out to hand the card back. The line does nothing in the inbox. Cards you filed before this don't have it yet. A filed card's title that holds quotation marks, on an idea card too, no longer loses one when the pass rewrites the card.

### Changed

- **The console page is one you can scan.** `/console --html` now opens with how many sections need a look and five main numbers. Each section folds, and its tables sort and filter. Vault lint findings are listed, not only counted. Spend now says which figure is which: **Total spend** covers all recorded sessions, and **Spend in named plans** is the part that was called the total. "Latest brief" shows the morning note; before, it looked in a folder that no longer gets briefs. The terminal report changes in its "Latest brief" and "Spend" lines only.

### Fixed

- **A rule merge you undo stays undone.** If you make both notes active again, no later night merges them, even after you reword them. The needs-review map says you undid it. A merged note also keeps every note it had replaced before, and drops an old summary when the newer note has none. Two rules from the same day, where one has no time, are no longer merged.
- **A planned set of changes writes only notes in the vault.** It is refused whole if any path leads outside, even through a link, goes through a hidden folder, or is not a `.md` file. One note named twice with different capitals is refused too. After an interruption, running the same list again finishes it.
- **Saving something again works the same from both sides.** A saved card with no title is now found by its first line, and a capture takes its project from `.harness/project.json`. Adding to an idea card with Windows line endings no longer starts a second heading. An update now records the project and instructions you gave. A line break in anything you fill in, such as a tag or a link, can no longer add a line to a card's frontmatter.

## [10.43.0] - 2027-01-01

Notes stay true. When a session or a release shows that a note is wrong, the night now changes the note itself. Until now it could only add a correction below the old text, and nobody checked notes against releases at all.

### Added

- **Each release is checked against your notes.** Before the nightly lesson compile, AgentM reads what your own GitHub repositories released since the last check, and finds the notes that describe what changed. It replaces the sentences that are no longer true, in facts, how-tos and pinned lessons. It must quote the line of the release that proves a note wrong, or nothing changes. Your preferences are left alone. It needs the `gh` command, signed in, and the first check looks back seven days. All the checks of a day share what one project may spend, and the next night goes on where they stopped.
- **`lesson_compile.py check-releases --since <date> --dry-run`** shows what such a check would change, without changing anything.

### Changed

- **A correction rewrites the note.** The title, summary and main text now change with it, so a note no longer says one thing at the top and the opposite below. A correction that comes only from a web page is still just added.
- **The night page lists every note it brought up to date**, with the reason. It also names a note it found wrong and couldn't change, and the releases still to check.
- **The needs-review page lists only what is undecided.** Pairs of rules the judge has called different are left out, and so is a note already merged into a lesson.

### Fixed

- **Test sessions no longer leave notes.** A session named "throwaway" is skipped as a trial is, and so is one that was only asked to say "ready". A session you open and write in is still saved.
- **An empty field no longer takes the next line as its value.** Leaving a status, title, reason, project, tag list or similar blank could make a script read whatever came below it. For example, a design with no status was listed as open. Tags and aliases written as a list on the lines below are still read, now every item and not only the first.
- **A tracker with Windows line endings is read wherever its text comes from.** The tracker module used to answer "no frontmatter block" when handed that text directly. Undoing the projects layout migration also puts such a tracker back exactly as it was, line endings included.

## [10.42.0] - 2027-01-01

The event watcher could only open sessions in Claude. Now it can use Antigravity too (crickets task 123). And a search that asks for archived notes now finds them; until now it put them so far down that they hardly ever showed.

### Added

- **The event watcher starts and wakes sessions in Antigravity.** A list can name `antigravity` as the app for its events, and the same prompts open there. When someone with access comments on your pull request, its session is woken, in whichever app that is. In Antigravity, that works only for sessions that the watcher started itself: nothing the app saves proves which of your own sessions made a pull request. If both apps have one, the one you used last is woken. Sessions that may only read still open in Claude, because Antigravity can't hold a session to reading. So do jobs in a repository that isn't yours. A job opens in a worktree of your own folder if Claude Code trusts it, and else of a copy that the watcher makes.
- **AgentM Watch, a helper inside the Antigravity app.** Only a program the app runs itself can wake its sessions. An install or update on a Mac puts AgentM Watch on the app's Automations page, switched off. If you update from 10.41.0 or older, run `agentm-update` twice, or it arrives with your next update. To use it, click Enable there, once. Until then jobs for Antigravity wait, with one notification. Nothing changes for Claude until you switch it on. [How to switch on AgentM Watch](https://github.com/alexherrero/agentm/wiki/Switch-On-AgentM-Watch) has the steps.

### Fixed

- **Archived notes show up when you ask for them.** With `include_archived` on `memory_search`, or `-include-archived` on `agentmd search`, an archived note was marked down up to three times: for being archived, for its folder, and for the lesson written from it. It also had no vector, so a `hybrid` search couldn't rank it properly. On a vault with 19 archived notes, one made the first five when searched for by its exact title. Now all 19 do. Everyday search still leaves archived notes out, and its answers don't change.
- **The filing rules say what finding an archived note does.** They said it makes the note active again. It doesn't: it restarts the note's wait for deletion, and the note stays archived until you move it back or run `/memory revive`. A vault set up before this release keeps its own copy of the rules, so correct the sentence there if you want it to match.

## [10.41.0] - 2027-01-01

Three of the pages AgentM writes about itself were wrong or wasteful. The weekly page left out most of what you spent, the night page left out finished tasks, and the memory graph was saved again every night.

### Changed

- **The weekly page shows everything you spent.** "Spend this week" counted only AgentM's nightly jobs. It now adds your own sessions, at list prices, and shows the two parts.
- **The memory graph is redrawn once a week.** The picture is over a megabyte, and a vault kept in git keeps every version. The counts beside it are still from last night.
- **Fixed dollar limits hold Claude, not the weekly share.** `dreaming.quota_week_pct` now applies to Antigravity only. Claude's share could only be worked out from the terminal's status line, so for many people it never took effect, and it could have switched itself on later. To hold Claude to the share as well, set `dreaming.claude_share` to `true`. Nightly jobs still leave the last 10% of a Claude week alone when the status line has recorded it.

### Fixed

- **The night page names every move.** It left out finished tasks and projects filed under `completed/`, and notes moved to the folder for their kind. A night that moved only those said it had done nothing.
- **The vault check finds pictures.** It reported a link to a picture or a PDF as broken when the file was there.

## [10.40.0] - 2027-01-01

The event watcher opens some sessions to read only, because what they look at was written by other people. Until now nothing ended that, not even your own orders. Now your first message does (crickets task 123).

### Changed

- **A read-only session does what you ask once you write in it.** The watcher opens some sessions to read only, and they stayed that way for good. You couldn't tell one to merge the pull request it had reviewed, or to test it. Now the first message you type in it in the Claude app ends the limit, and its usual permission mode applies. This works for sessions that are already open, too. The watcher's own prompts, other sessions, notices, scheduled tasks and a terminal don't end it. Neither does a suggested reply you click, or the "continue" that the app sends by itself after an error. Any message you type does, a question included, so give orders about a pull request you don't trust in a new session.

## [10.39.0] - 2026-12-31

The vault's `agent/diagnostics/migrations/` folder mixed the record of what AgentM deleted with the leftovers of finished one-time jobs. The record now has a folder of its own, and the leftovers stay out of the vault.

The event watcher also changes in two ways, both asked for after its first day (crickets task 123).

### Changed

- **Deletion records are in `agent/diagnostics/deletions/`.** This folder holds a list of each thing AgentM deleted, and the note where you approve its automatic cleanup. AgentM still reads the old place, `agent/diagnostics/migrations/purge/`, so an approval you gave there still counts. To move an existing folder, rename it and change the path in your vault's `standards/storage-rules.md`.
- **One-time jobs keep their records in AgentM's own state folder,** not in your vault.
- **The search check carries its own list of moved notes.** It read one finished job's report every night to learn where 21 notes had gone. Its score is the same without that report.
- **The event watcher has no daily limit any more.** It started at most 3 new sessions a day, and the rest waited for the next day. Now each new event starts its session at the next check. What waited because of the limit starts at the first check after the update. A list that still names a limit works as before, and the limit is ignored.
- **The sessions it starts or wakes go to Now.** If your sidebar in the Claude app has a section named Now, each one moves there once, from no section, Soon, Later or Whenever. A session that is pinned, nested or in a section of your own stays where it is, and one you drag away stays away. The app lists a new session only after it has finished its work and the next check has run, so the move can take half an hour or more.

### Fixed

- **The health scorecard no longer repeats an old completeness score as if it were new.** The score now shows the day it was graded, and after 30 days the scorecard says when it was last measured instead. The link to last night's run now goes to the morning note.
- **The vault check no longer flags fields AgentM writes itself.** It reported `summarized`, `generated_by`, `members`, `type_of_members` and `sensitivity` as unknown. It also reported the retired `always_load` field on old project notes, where nothing reads it. A memory card that still has `always_load` is flagged as before.
- **A check that runs out of time says what is left.** A check may take 10 minutes. The jobs it didn't get to always waited for the next check, but the log and the status didn't name them. Now they do.

## [10.38.2] - 2026-12-31

On the event watcher's first real check, two of its four read-only starts failed, and neither did any harm. Both causes are fixed (crickets task 123).

### Fixed

- **A new session no longer turns into a copy.** The event watcher opens a session, stops it, and resumes it with the real prompt. It waited a fixed 4 seconds in between, and Claude Code sometimes needs longer to let go of a session. The resume then made a copy, and the job was lost. The watcher now waits until Claude Code's own list says the session is free, and the same goes for a session it wakes. If that takes more than half a minute, nothing is sent and the job waits for the next check.
- **A read-only session that skips its start file is tried once more.** Reading that file is how the watcher sees that the read-only limit works. One session answered without opening it, and the log blamed the limit. Now the watcher removes such a session and tries one new one. If that skips the file too, the job waits, and the log gives the real reason. The first prompt is also harder to skip: only the file has the answer. A session without that proof still gets no work.

## [10.38.1] - 2026-12-31

A new rule now reaches the projects that use AgentM's rules when you update AgentM. The next crickets change reads them from here.

### Fixed

- **The rules file is part of the release.** `AGENTS.md`, which says what an agent may do, wasn't in the package. A project that uses AgentM's rules, such as crickets, had to read them from a clone of this repository, so a new rule did nothing until someone updated that clone. It can now import `~/.local/share/agentm/current/AGENTS.md`, which each update replaces.

## [10.38.0] - 2026-12-31

AgentM gets ready for two changes in the next crickets release: new names for two commands, and a sub-agent that can do one task's writing (crickets task 124). `/build-it` becomes `/developer-workflow`, and `/create-it` becomes `/creative-workflow`. You can't use the new names or the writer until you also have that crickets release, which ships after this AgentM release. Updating only AgentM doesn't add them. A crickets older than the rename still has the old names.

The event watcher also gets stricter about who can wake one of your sessions (crickets task 123).

### Changed

- **Only people with access to a repository can wake a session.** The event watcher wakes the session that has your pull request when the repository's owner, a member of its organization or an invited collaborator comments on it or reviews it. Before, anyone could, and a woken session can change code and push. Everyone else's comments now start a session that can only read, also when Auto-fix is on. No list can loosen this: the watcher refuses one whose comments would start a session that changes code. It still ships switched off.
- **AgentM's docs use `/developer-workflow` and `/creative-workflow`.** These are the names in the next crickets release.
- **A `writer` sub-agent may edit files.** Rule 6 in `AGENTS.md` let only the `worker` do that. With the next crickets release, `--clean-writer` on either command starts a `writer` to do the writing of a medium or large task, and your main session judges what reviewers find. Only one of the `worker` and the `writer` writes for a plan at a time, and the session that started a `writer` leaves that task's files alone until its loop ends. The `documenter`, which edits only a repo's wiki, is outside this rule.
- **The doctor accepts both sets of names.** It counts each command once, whether your crickets has the old name, the new one or both. It also knows `/coordinate` and `/snooze`, and the next release's `writer`, `tech-lead` and `art-director` sub-agents, and doesn't mind when an older crickets lacks them.

### Internal

- The docs say that the session hooks are part of `agentmd` and need no Python.

## [10.37.0] - 2026-12-29

Your morning note now tells you which project pages have fallen behind the work, and more of those pages are checked. The next crickets release does the other half: closing a plan updates these pages first.

### Added

- **The morning note names pages that have fallen behind.** *What needs you* now lists the first five and counts the rest. The scorecard has listed them since November, where few people look, and they went from 0 to 13 in five weeks.
- **More pages are checked.** A project's blueprint and `docs/` pages are listed once they are more than 30 days behind its newest finished task, and a system's other pages once they are 90 days old. A map, a report, or a page marked done, superseded or parked is left out.
- **`page_checks: false` in a project's `project.yaml`** leaves that project's pages out of these checks, for a project someone else keeps.

## [10.36.0] - 2026-12-28

AgentM can watch GitHub and have a Claude session already working when something needs you. The watcher ships switched off. This release also keeps scripted trial sessions out of your memories, and lists an old page that nothing else would have flagged.

**`agentmwatch` arrives on the second update.** The updater in 10.35.1 and earlier doesn't know the new program and leaves it out. Run `agentm-update` twice.

**Restart the Claude sessions you had open before the update.** Until you do, the watcher can't wake them while they are open. This matters only once you switch the watcher on.

### Added

- **`agentmwatch`, a program that watches GitHub for events** (crickets task 123, step 3). A list that a plugin brings says what to look for, such as a failing workflow or a comment on your pull request. For each new event it starts or wakes a Claude Code session. It handles each event once, and starts at most 3 new sessions a day. Its background job, `agentmwatch.yaml`, ships switched off, and no update switches it on. The list format is in the [event watcher reference](https://github.com/alexherrero/agentm/blob/main/wiki/internals/Event-Watcher.md).
- **Starting and waking Claude sessions** (crickets task 123, step 4). The watcher opens a session in the repository's own folder, in a worktree of its own when the job changes code. It finds the session that opened a pull request and wakes that one. While the Claude app is closed, jobs wait and you get one notification. This works on a Mac, and waking an open session needs AgentM's Claude plugin.
- **A hook that holds a session to reading**, `read-only-sessions`. A session the watcher opens to look at someone else's pull request can read, run `gh` commands that only read, and write its own notes. Everything else is refused, for its sub-agents too. For all other sessions the hook does nothing.
- **The morning note says when the event watcher is stuck**: it couldn't read GitHub or start a session for a day, or couldn't read saved sessions.

### Changed

- **The scorecard's *Front pages* section lists a system's only page once it is 60 days old.** Such a page has nothing beneath it to fall behind, so it was never listed, however wrong it had become.

### Fixed

- **A trial session no longer leaves a trace.** A session that a script starts from the command line under a name such as `trial-123-gap-0` or `Trial: a copy to change` was filed in `episodic/` beside your real ones. A session you open in the app is still kept, whatever its name.

## [10.35.1] - 2026-12-25

The vault worktree guard reads four more ways of writing a command, and no longer refuses one that is harmless.

**Updating from 10.34.0 or earlier: allow each project that has a `.harness/verify.sh`.** Since 10.35.0, a project's check doesn't run until you do. On each machine, run `agentmd save-check allow <folder>` for the vault and for every project whose check you want.

**Updating from 10.30.0 or earlier: run `agentm-update --version 10.30.1` first, then `agentm-update`.** The older updater doesn't recognize the hooks since 10.31.0. It stops with an error and changes nothing. Running the install one-liner again works too. From 10.30.1 or later, `agentm-update` is all you need.

**Updating from 10.30.x or earlier: close your Claude Code sessions first, or restart them right after.** A session left open keeps calling the old hook scripts, which 10.31.0 removed, so its hooks, the vault worktree guard included, can fail until it restarts.

### Fixed

- **The worktree guard reads four more ways of writing a command** (task 245). A `git worktree add` aimed at the vault got through:
  - in a `$(…)` inside double quotes;
  - on the lines after a shift such as `$((1 << n))`;
  - on the lines after a here-string such as `cat <<< foo`, or in one given to a shell (`bash <<< '…'`);
  - behind `env -C <folder>`.
- **The worktree guard no longer refuses `env -C <folder> git worktree add` when the folder is outside the vault.** It ignored the folder, so from a vault session it refused such a command.

## [10.35.0] - 2026-12-24

A project's save-time check now runs only where you allowed it, and the vault worktree guard reads the ways of writing a command that it used to miss.

**After updating, allow each project that has a `.harness/verify.sh`.** Until you do, its check does not run. Your vault has one, which AgentM installed. On each machine, run `agentmd save-check allow <folder>` for the vault and for every project whose check you want. If you forget one, the first save there tells the session, with the command to run.

**Updating from 10.30.0 or earlier: run `agentm-update --version 10.30.1` first, then `agentm-update`.** The older updater doesn't recognize the hooks since 10.31.0. It stops with an error and changes nothing. Running the install one-liner again works too. From 10.30.1 or later, `agentm-update` is all you need.

**Updating from 10.30.x or earlier: close your Claude Code sessions first, or restart them right after.** A session left open keeps calling the old hook scripts, which 10.31.0 removed, so its hooks, the vault worktree guard included, can fail until it restarts.

### Added

- **`agentmd save-check allow <folder>`, `remove <folder>` and `list`** keep this machine's list of projects whose check may run. The list is `save-checks.json` in `~/.local/state/agentm`.

### Security

- **A repository you clone can't run its own script when a file in it is saved.** `verify-dispatch` ran the nearest `.harness/verify.sh` above a saved file, whoever wrote it. It now runs only a listed project's, on Claude Code and on Antigravity. Worktrees of a listed project count as that project, except one made with git's `--relative-paths`, which you allow by itself: a downloaded archive could fake that kind. Anywhere else nothing runs, and the session is told once.
- **The settings file can't be read by another user while it is being written.** `scripts/agentm_config.py` wrote a temporary file under a fixed name and made it private afterwards. The file can hold a mail password. It is now private from the first byte, under a name nobody can guess. `agentmd config` already did this.

### Fixed

- **The worktree guard reads more ways of writing a command** (task 245). A `git worktree add` aimed at the vault got through behind `bash -c -- '…'`, `bash -co errexit '…'` or `env -S '…'`, after `echo foo\ #1 &&`, and in or after a here-document whose end word is partly quoted.
- **The worktree guard refuses a command it can't read to its end, if it may be about the vault.** That is one over 100,000 characters, or with more than three shells inside one another. It is refused only when it holds both `git` and `worktree`, and runs from the vault or names the vault's path. The message says how to split it.

## [10.34.0] - 2026-12-24

The page that says whether AgentM works has a new look, four charts, and a numbers-only copy that another program can draw.

**After updating, the first build of the page can take half a minute or more.** It counts two weeks of session transcripts once. Later builds are quicker, because each finished day's count is kept.

**Updating from 10.30.0 or earlier: run `agentm-update --version 10.30.1` first, then `agentm-update`.** The older updater doesn't recognize the hooks since 10.31.0. It stops with an error and changes nothing. Running the install one-liner again works too. From 10.30.1 or later, `agentm-update` is all you need.

**Updating from 10.30.x or earlier: close your Claude Code sessions first, or restart them right after.** A session left open keeps calling the old hook scripts, which 10.31.0 removed, so its hooks, the vault worktree guard included, can fail until it restarts.

### Added

- **Four charts on the page that says whether AgentM works:** hook runs that failed and jobs that ran on each of the last 14 days, the cards in memory over 30 days, and what each night cost against that night's own limit. A day with no record is a gap, never a zero. The first run counts two weeks of session transcripts and can take half a minute or more; each finished day's count is then kept.
- **`view.json`, the same page as numbers alone.** The `proof-page` job writes it beside the page for another program to draw. It holds states, times, counts and names from fixed lists, and nothing is written if anything else gets in. `scripts/health/proof_view.py` lists every field.

### Changed

- **The page has a new look** (task 212). It follows the path a memory takes, from capture to recall. What needs a look comes first, with its reason in full, then what works, then the charts. A card that goes out of date while the page is open moves over by itself. It reads well in light and dark, from a phone to a wide screen. What each link checks, and when its proof runs out, hasn't changed.

## [10.33.0] - 2026-12-23

One page says whether AgentM works, link by link, and weekly drills check that the page would notice if it didn't.

**Updating from 10.30.0 or earlier: run `agentm-update --version 10.30.1` first, then `agentm-update`.** The older updater doesn't recognize the hooks since 10.31.0. It stops with an error and changes nothing. Running the install one-liner again works too. From 10.30.1 or later, `agentm-update` is all you need.

**Updating from 10.30.x or earlier: close your Claude Code sessions first, or restart them right after.** A session left open keeps calling the old hook scripts, which 10.31.0 removed, so its hooks, the vault worktree guard included, can fail until it restarts.

### Added

- **A page that says whether AgentM works** (task 212). One row for each link: jobs run, capture, card shape, card quality, dreaming, search, recall in sessions, and crickets. Each reads PROVEN, FAILED or STALE, with the date of its evidence, and goes STALE by itself once that evidence is too old. The page names a job that missed its run, says when the spending cap stopped the night's checks, and shows the card score only with its date and sample. Recall reads UNCHECKED until you accept its counts. It calls no model. To turn it on, copy `templates/jobs/proof-page.yaml` into `~/.agentm/runner/jobs/`; `python3 scripts/health/proof_page.py open` opens it.
- **Six weekly drills that test the page.** `proof_drills.py` plants a dead daemon, a lapsed login, a missed night, a lost card, a stale index and a hook that can't run, one at a time, in a scratch copy with its own home and state. The right row must turn FAILED or STALE; a drill whose fault goes unseen is itself FAILED on the page. They call no model, send no mail and never touch your notes, daemon or login. To turn them on, copy `templates/jobs/proof-drills.yaml` the same way.
- **The page's states and dates go to the metrics door as numbers.** With `plugins.autonomy.metrics` configured, the `proof-page` job sends them, and names a missed job only if it is one AgentM ships.

### Changed

- **Recall fits the host it runs on (task 235).** What recall adds to a message is cut at 40,000 characters on Antigravity, which takes 49,309 in one message, and at 9,000 on Claude Code as before. Recall still sends five pointers at most.
- **An Antigravity session starts with the whole security note.** Claude Code still gets a digest of it, because it has less room.
- **The doctor shows each host's memory on its own row.** Every row in `hook-delivery.jsonl` now names its host, so one host that stopped getting memory no longer hides behind the other. Rows from before this release show as `unknown` for a day. The morning note names the host too.
- **The doctor skill checks Antigravity.** It finds the host by its installed hooks file and checks that the program each registered command names has that hook, where it used to skip the host.

### Fixed

- **Recall can return the filing rules and the security note (task 243).** A session gets only a pointer to `storage-rules.md`, and on Claude Code a digest of `security-and-secret-governance.md`, but every search left both out as if the session had them whole. A search now leaves out only the `standards/` files that every session is sent whole. The security note comes back with its title and summary checked for keys, and without a snippet. After the update, run `agentmd embed` once so that search by meaning covers these files too. The nightly `retrieval-gate-nightly` job does it for you where it is turned on.
- **`recall.py query` reads `standards/`.** It skipped the folder when the memory root sits inside the vault, which is the shipped layout.
- **The worktree guard refuses when it runs out of time.** It gives itself 10 seconds to find out where a new worktree would go, then refuses with a reason. Antigravity stops a hook after 15 seconds and runs the command anyway, so a slow git, or a command padded to take long to read, could get a worktree into the vault. Commands that make no worktree pass at once.
- **The recall hook's notes say what Antigravity does today.** On `agy` 1.6.3 a recall is still there after a tool call. The notes said it was lost, which was true of 1.4.12.
- **A nightly digest that Antigravity cuts short is asked for again** (task 235). `agy` can drop the end of an answer and still report success, so half a session could be compiled as the whole of it. The night now asks once more, and records it when the second answer is short too.
- **The manual Gemini judge names its model and says why a call failed.** `sufficient_context.py --judge gemini` picks a model from `agy models` and prints agy's error.
- **The Antigravity adapter's page describes what an install really puts there.** The old per-project rules file, which nothing installed, is gone, and the Gemini CLI adapter says it is deprecated.

### Removed

- **The leftovers of the old per-project install** (task 237). Gone: the `telemetry.sh` report and its page, which counted review lines that nothing writes any more, and the compaction hook scripts and settings fragments under `templates/hooks/`. The compaction hooks that run today are untouched. `templates/hooks/pre-push` stays. An update still moves an older install's copy of `telemetry.sh` aside.

## [10.32.0] - 2026-12-23

Another machine can now send AgentM's mail, so a laptop that sleeps doesn't have to. A daily row can say whether crickets worked yesterday.

**Updating from 10.30.0 or earlier: run `agentm-update --version 10.30.1` first, then `agentm-update`.** The older updater doesn't recognize the hooks since 10.31.0. It stops with an error and changes nothing. Running the install one-liner again works too. From 10.30.1 or later, `agentm-update` is all you need.

**Updating from 10.30.x or earlier: close your Claude Code sessions first, or restart them right after.** A session left open keeps calling the old hook scripts, which 10.31.0 removed, so its hooks, the vault worktree guard included, can fail until it restarts.

### Added

- **A mail drop.** Set `plugins.autonomy.mail_drop` to a host this machine can reach over SSH, and the finished weekly report and every urgent message are handed to it to send. A new job, `weekly-report`, builds the report once a day and writes it over the same week's note, so a week is one note. A message that can't be handed over is kept and tried again. The daemon hands over its own urgent alerts the same way. With no drop configured, nothing changes. [How to enable the weekly email](https://github.com/alexherrero/agentm/wiki/Enable-The-Weekly-Email) has the steps.
- **One switch for who sends.** `only_sender: true` in the same key turns off every mail this machine sends: the weekly, daily and field-brief emails, the urgent check, and the daemon's alerts. It is off by default, so both machines send until you've compared the two. A drop with no usable host or recipient never counts as the sender.
- **`weekly_email.py --urgent --test`** hands over an urgent message marked TEST from a scratch state folder, to prove the route works.
- **A row that says whether crickets worked yesterday** (task 212). `crickets_row.py` reads records already on your machine and calls no model: how many hooks ran, failed and refused, how many done-checks passed, what the reviews found, and the machinery doctor's last result. It reads PROVEN, FAILED or STALE. A day with no crickets use reads STALE, and a record it can't read reads FAILED and never counts as zero. The `metrics-push` job sends the counts, as numbers only.
- **The machinery doctor can keep its result.** `machinery_doctor.py --record` keeps its four counts and the names of the rows that failed, and the new `machinery-doctor` job does that each morning. To turn it on, copy `templates/jobs/machinery-doctor.yaml` into `~/.agentm/runner/jobs/`.

### Changed

- **With a mail drop configured, the weekly report leaves out the outside report** and no longer waits for it. The machine that sends the mail can report for itself.

## [10.31.0] - 2026-12-23

AgentM no longer needs Python for its everyday work. On macOS and Linux the one-line install, every session hook, the settings command and the updater all run from the `agentmd` binary. Python 3.8 or newer is needed only for the optional background jobs and for the skills that run scripts: memory, console and doctor.

**Updating from 10.30.0 or earlier: run `agentm-update --version 10.30.1` first, then `agentm-update`.** The older updater doesn't recognize the new hooks. It stops with an error and changes nothing. Running the install one-liner again works too; it updates in place and keeps your settings and memory. From 10.30.1, `agentm-update` is all you need.

Every nightly record now names the model that really answered, so a change of model shows in the logs.

### Added

- **`agentmd hook <name>`** runs each session hook, for Claude Code and Antigravity (task 214). Memory at session start, recall on each prompt, the project brief, the worktree guard and the rest work on a machine with no Python.
- **`agentmd config`** reads and changes the settings file: `--get`, `--set`, `--unset` and `--vault-path`. It writes what `agentm_config.py` writes. A settings file it can't read is left as it is, where the Python started it again from nothing.
- **`agentmd update`** installs, updates, rolls back and uninstalls. `agentm-update` is now a short command that calls it, with the same options.
- **A check that nothing starts Python.** `scripts/verify-no-python.sh` installs a release into an empty home where `python3` only logs and fails, runs every hook on both hosts, changes a setting and updates. It fails on a single call, in `check-all.sh` and in CI on macOS and Linux.
- **Each nightly record names the model that answered.** The jobs ask for `opus` or `sonnet`, and those names move to a new model whenever `claude` updates. The records of enrichment, crystallize, restated, judge-ideas and the tier audit, and those of the lesson compile, the weekly brief, the canary and the card grades, now give the full name from the reply, such as `claude-opus-5-6`, with the number of calls it answered. A reply that names no model counts as `unknown`.
- **The daily release check looks at what a new Claude model needs.** For three weeks after a release it reports a model with no row in crickets' price table (its spend is recorded as $0 until there is one) or routing table, and a `claude` too old for it on the nightly runner. The audit prompt it stages starts with the same three checks.
- **A doctor row, `runner-claude-version`,** compares the runner's `claude` with the version the newest Claude models need. It changes nothing: which `claude` the machine runs is your choice.

### Changed

- **The one-line install needs `curl`, `tar` and a SHA-256 program**, plus Claude Code or Antigravity. On Linux, `tar` also needs `gzip`. It checks both downloads before it opens either.
- **Turning on the background jobs checks for Python out loud.** The runner names what is missing, Python or PyYAML, and writes nothing.
- **A prompt's recall is quicker**: 120 ms where it took 166 ms, over 100 real prompts that got the same notes.
- **With no index, recall says so once** and names the command that builds one. It used to read every note on each prompt.
- **Search counts fall.** The Python hook ran its search as a command, so each prompt also counted as a search of yours. The scorecard's `cli` count drops sharply with this release, and what is left is real.
- **A source install needs Go or a prebuilt `agentmd`**, and stops when it has neither. On Windows, `install.ps1` builds `agentmd.exe`, or downloads it and checks its SHA-256.
- **Every unattended call states its effort, `medium`.** That is what they already ran at, but it was the CLI's default and a new version could have moved it.

### Fixed

- **A recalled note says what kind it is.** Most headers said "unknown", because a card names its kind under `type:`.
- **A session in your vault is no longer offered setup** as a new project.
- **A session resumed from a compaction opens on its last progress**, not on the compaction marker's own text.
- **A cloned repository can't read other projects' notes into a session.** It could spell a project's name to get the brief of one kept to its own folders, or link its log to any of your files.
- **Traces are kept for more sessions**: a folder with a space or an underscore in its name, a broken character in a message, a damaged row in the recall history.
- **Two writers no longer lose each other's read dates.** The daemon's search wrote them without the vault's lock.
- **A note cut from a long answer no longer counts as sent**, so it can come up again.
- **The updater finishes what it started.** It recorded a rollback only when nothing went wrong, didn't retry a daemon restart that had failed, and made a new memory folder when it couldn't read your settings.
- **Uninstall says what it left behind.** It passed over a host that couldn't list its plugins, and could remove a marketplace that wasn't AgentM's. `--purge` now also recognizes your memory folder when a setting spells it with other capitals.
- **Four more unattended callers leave your personal instructions out:** the weekly brief, the completeness grader, the answerhood labeller and the alias backfill. The CLI loads `~/.claude/CLAUDE.md` from any folder, so each call paid for it and could be steered by it. A grader call now sends about 900 tokens in place of 6,000.
- **The Go example in `templates/verify.sh` works.** The hook passes a full path, and the old line turned it into a package that doesn't exist, so every Go edit failed. If you un-commented it, copy the new line.
- **Text that Antigravity reads now fits Antigravity.** The memory skill says that `/memory reflect` reads only Claude Code transcripts, and that the nightly job reads Antigravity conversations. The vault instructions tell a Gemini model running in Antigravity to use the local vault; only the Gemini app reads the copy in Drive. If you pasted `/memory payload` into the Gem, it still works as it is. (task 235)

### Removed

- The hooks' shell, PowerShell and Python scripts, the search for an interpreter that chose their Python, and `agentm_update.py`. The Python modules that background jobs, crickets and the memory skill use stay.

## [10.30.1] - 2026-12-23

A small release that prepares `agentm-update` for the next one, whose hooks, settings and updater run without Python.

### Added

- **`agentm-update` can install a release that brings its own updater.** It checks both downloads against their checksums, as before, then runs that release's `agentmd update` to finish. Going back to such a release with `--rollback` or `--version` works the same way.

Update to 10.30.1 before the next release. The `agentm-update` in 10.30.0 and earlier refuses that one and changes nothing. If you skipped this release, run `agentm-update --version 10.30.1` first, or run the install one-liner again.

## [10.30.0] - 2026-12-22

Updating a memory card no longer loses part of it, and the text agentm gives a model matches what the code does. The local checks finish in a fraction of the time.

### Added

- **A `source` is asked for on every capture.** The `memory_capture` tool now lists `source` as required and says what each value means, because the source decides whether a card is marked trusted. A call that leaves it out still lands, with no trust mark, as before.
- **The wiki Home is built from the README.** `scripts/home-from-readme.py` fails when the two drift, and `--fix` rebuilds Home.
- **A page for newcomers can say why before how.** `check-wiki.py` knows a `<!-- mode: getting-started -->` page. It is checked like a how-to, but a `## Why`, `## Background`, `## Context` or `## Rationale` section may come before its first step. `wiki/wiki.json` accepts the mode for a folder too.

### Changed

- **The memory skill gives a command for save, evolve and reflect.** It used to describe how to write the card by hand. Wrong or dead text left with it, and every command it shows has been run.
- **`/memory pin` now stops a card ageing.** The skill sent you to `recall.py heat-pin`, which writes a mark only a report reads. It now sets the card's lifecycle to `pinned`.
- **The inbox card prompt teaches the types your vault has.** It taught `procedure` and `episode`, which the filing contract doesn't have. If you pasted the prompt into claude.ai, paste the new one: `/memory payload` is unaffected, and the text is in `templates/inbox-card-prompt.md`.
- **The enrichment prompt says what the pass does:** it fills in a card's fields and may add prose, and never rewrites the card's own text. No card is judged again because of the new wording.
- **Both copies of the doctor name only agents and commands that exist,** and Claude Code's copy has the daemon check.
- **New installs get a shorter word-choice line** in `user-preferences.md` in place of a list of banned words.

### Fixed

- **Updating a card keeps every field it had.** `evolve.py` rebuilt the frontmatter from a short list, so fields such as `project`, `why`, `trust` and `source` were dropped. It now carries the card's own lines over, refuses to write if one would change, and puts the old copy in `archive/`, the folder the vault uses.
- **The same idea captured twice is one card.** An idea with no name of its own is named for the second it arrived, and a repeat was recognised only by its name, so the command filed it again. It is now recognised by its words.
- **`check-card-shape.py` refuses a card with neither `type` nor `kind`.** Such a card used to pass.
- **A link shown inside a code sample is no longer checked as a link.** `check-wiki.py` skips code spans and blocks, as crickets' copy already did. crickets now runs both copies on the same small wikis and fails when they disagree.

### Removed

- **`scripts/enable-unattended-merge.sh`**, which let `gh pr merge` run without a prompt. It served the N1 night shift, retired in v10.26.0, and nothing pointed to it any more. If you ran it, your `~/.claude/settings.json` still allows `gh pr merge`: move `Bash(gh pr merge:*)` from `allow` back to `ask` to get the prompt back.
- **`/memory index-skills` and its script.** Its output folder was not in use and nothing had run it since November.
- **An unused model checklist, and this repository's own copy of the cost hook.** The tokens plugin runs the same hook in every project.

### Internal

- **The unit tests run in several processes.** `run_unit_suite.py` gives each test file a process of its own, ten at a time on a machine with the cores: about two minutes in place of fourteen. `check-all.sh` runs the checks that only read side by side, each with its own log, and is now asked for once per pull request.
- **Six more test files stay off live state when run by hand.** A hand run of `test_recall_exclusion.py` added two made-up rows to the machine's recall ledger and wrote its heat and last-access sidecars. Four files that drive the session-start loader appended to the hook-delivery log, and `test_field_brief.py` booked $1.08 of made-up spend against the night's cap. Each now isolates itself, and the leak guard runs all six by hand under a throwaway home. The battery's runner already kept them off live state. Tests only; no behaviour changes.

## [10.29.0] - 2026-12-22

A project you keep apart now stays apart at night too. The scheduled jobs follow the same two privacy rules your sessions do, and a lesson that rests on a web page says so.

### Added

- **Lessons from the web are marked.** When the nightly lesson compile learns something only from a web page, read by the session or by a helper agent it started, the card is stamped `untrusted` and its Evidence section says which part came from the web. A web claim added to a card you already have is marked in the added paragraph. A page fetched with `curl`, or read just before a nightly run in a turn that ends after it, isn't marked.
- **`agentmd search -note-project <slug>`** searches on behalf of a note: it leaves out every project a rule keeps apart from that note's project. An empty value is a note with no project, which is held to every rule.
- **A How-to page that shows memory working across two sessions.** [See memory work across two sessions](https://github.com/alexherrero/agentm/wiki/See-Memory-Across-Two-Sessions) has a newcomer save a fact in one Claude Code or Antigravity session and see a new session answer with it, and links to a new [Troubleshooting](https://github.com/alexherrero/agentm/wiki/Troubleshooting) page for when nothing comes back. Troubleshooting is grouped by what you see: memory that doesn't come back, finding the memory service's log or port, and a background job that fails. The Setup guide's log and port notes and Run the background jobs' troubleshooting moved there, and each page links to it. The How-to list and both sidebars list both new pages, and Setup guide step 3 links to the two-sessions page.

### Changed

- **A lesson from a project with a privacy rule always carries the project's name**, preferences and conventions included, so the rule can recognize it later. A session counts as the project's when any folder it opened in is one of the project's: its code, its vault folder, or a folder `recall_cwd_match` lets its notes into. An Antigravity conversation counts when it touches any of them, and a saved note goes with the session that saved it.
- **The nightly jobs stop when a privacy rule can't be read.** The lesson compile keeps its sessions for the next night and the morning note names the file to fix.

### Fixed

- **Five scheduled jobs could show a model notes from a project you keep apart.** `recall_excludes` and `recall_cwd_match` held for sessions but not for the nightly lesson compile, card enrichment, the card grader, the weekly crystallize phase or the nightly merge of restated rules. All five now follow both rules.
- **The Antigravity digest can't use tools.** It was only asked not to. It now runs from a folder that refuses every tool call.
- **A failed memory search no longer reads as "nothing found".** The lesson compile asks twice, then keeps the project's sessions for the next night. It used to file the lesson as new, beside the card that already held it. Those sessions wait up to 14 days, not three.
- **Merging two versions of a rule can't drop a mark.** Two rules are no longer merged when only one is untrusted, or when only one belongs to a project with a privacy rule.

## [10.28.0] - 2026-12-22

**Spend totals step up with this release.** Models released before their price was added were counted at $0, and hour-long cache writes at too low a price. The prices are in [crickets v9.6.0](https://github.com/alexherrero/crickets/releases/tag/v9.6.0). The doctor now warns when a model you use has no price.

### Added

- **The doctor says when a model you use has no price** (task 241). `python3 scripts/machinery_doctor.py` has an `unpriced-models` row. It asks the installed price table about every model used in the last 30 days, and warns with the names of any that have none, because their use counts as $0.
- **The morning note and the digests say why a total stepped up.** One line gives the dollars that were first recorded at $0, and for which models. Another marks the first day that hour-long cache writes counted at twice the input price.
- **The night's page lists the cards recall may have missed (task 215).** Each night the lesson compile already worked out which cards were on file when a conversation learned the same thing again, and whether recall had shown them. `latest_night.md` now lists the ones it hadn't, by name, once in seven days. They are possible misses: in a check by hand, six of ten were right. The morning note's line for the night counts them, and a night with none writes nothing new.

### Fixed

- **A day recorded at $0 is counted once its model has a price.** The rollup already corrected its totals by model and by five-hour window, but its per-day table kept the $0, so the sub-agent share was worked out on part of the spend. A session that ran over several days is split by what it had spent at each point.
- **Hour-long cache writes keep their own price when old events are priced again.** Events written before `tokens` 0.13.0 don't say which writes were hour-long, and keep the five-minute price.
- **The doctor's cross-review row counts fairly** (task 235). A step still being worked on no longer counts as a review that fell back. The row now says how many fallbacks came from the setup (model not served, quota spent, change too large) and how many from the reviewer itself (out of time, or an answer in the wrong form).
- **The vault lock leaves no empty folder behind.** Each vault path that took a lock left one empty folder in `~/.cache/agentm/locks` for good, and every scratch vault a test makes is a new path; one machine had collected 188,000. Releasing the lock now removes the folder too, and a waiter that finds it gone makes it again. Folders left by earlier versions stay until you remove them.
- **A good pull request no longer fails because GitHub was busy.** The `aggregate` check asked GitHub twelve questions every half minute, and a few open pull requests used up the repository's hourly limit. The first refusal failed the check. It now asks once a minute, waits out a refusal or an outage, and gives slow macOS jobs 90 minutes. When it does fail, the `FAIL:` line in its log says why. The loop is now `scripts/ci_aggregate.py`, with tests.

## [10.27.0] - 2026-12-22

The daily model check says when a model you rely on goes away. The nightly card grades no longer count a card that isn't a memory, and the night no longer skips archiving a note whose name is taken.

### Added

- **The daily model check says when a model is removed.** It only ever reported new models, so when Antigravity stopped listing one, nothing said so. A model that leaves the list is now a line in the morning note for two days and in the doctor's `model-release-watch` row for a week.
- **You hear when a model family you rely on is no longer served.** The check compares the families the Antigravity digests and crickets' reviews ask for with what `agy models` lists. A model named in `lesson_compile.flash_model` is checked by that exact name. When none of a preference's families is served, the morning note says so under "What needs you" and the doctor warns. When only a later choice is, both name it. Crickets' preferences come from the installed code-review plugin, 2.6.0 or later.

### Changed

- **A new id for a model already seen is no longer reported as a release.** If `gemini-4-neon` becomes `gemini-neon`, no re-audit task is staged. `Gemini 5 Neon` still counts as new.

### Fixed

- **The nightly card checks skip the daemon's own test card.** The memory daemon writes one a day to prove that a note can be found again. The card grades counted it among the ten new cards and marked it down, and the dreaming check counted it as a change made by the night.
- **A note is archived even when its place in the archive is taken** (#897). The night used to skip the move every time when an older note already held that name. The note now goes in as `-2`, `-3` and so on. Nothing is overwritten, and a copy that is already there isn't filed twice.
- **The recall health report reads today's recall line again.** Since 14 August the line names the search mode, and `scripts/health/recall_traffic.py` could not read past it. The engine count, the daemon latency and the searched words were missing for almost every recall.

## [10.26.0] - 2026-12-22

Two new nightly checks watch what the memory holds. One grades cards and looks for facts that have gone out of date. The other asks the same questions before and after the night's changes, and fails the night if an answer was lost. Both ship off. The N1 night shift is gone, and four filing bugs are fixed.

### Added

- **A nightly grade for your memory cards** (task 212 step 8). `scripts/health/card_grades.py`, run by the new `card-grades` job, reads ten new cards and five older ones each night. A new card is good when it is clear, makes one point, agrees with its own title and summary, and is worth keeping. An older card is read beside newer notes that mention the same things, and counts as out of date only when the model quotes both the claim and the newer words that end it, and both quotes are really there. One card out of date turns the row FAILED, and it comes back on later nights until it passes. The score shows its date and both sample sizes, and a night with no grades shows no score. About 15 Sonnet calls and 30 cents a night, asked of the shared spend ledger first.
- **A nightly check that dreaming lost nothing** (task 212 step 8). `scripts/health/dreaming_check.py` asks a fixed set of questions before the night's first change (`dreaming-check-before`) and again after its last (`dreaming-check`). A question answered before and not after is an answer the night lost: the night reads FAILED and names it. The questions are yours, in `diagnostics/health/dreaming-questions.json` under your memory root. No model call. To try either check by hand, add `--try`: its record is kept apart from the nights'.

### Changed

- **The before-and-after check for a retrieval change now asks both retrievals the same prompts** (task 215 step 4). `scripts/health/online_recall_ab.py` used to judge turns from before a date against different turns from after it, and had never been run. It now draws about 300 prompts you typed, at random, and the same seed draws the same ones. It leaves out text you didn't type: scheduled tasks, other sessions' messages, scripted calls and briefs or suggested replies an agent wrote. Each prompt goes through the old and the new retrieval, asked as a measurement that records nothing, and each side searches its own copy of the index, so a trial build can't damage the live one. The judge reads the conversation before the prompt, and an exact paired test compares the two sides, so a small net gain reads as "no difference shown". Each side's result says who answered, and a pair in which either search was cut short is set aside. Without `--judge` it calls no model and prints the price, at most about $30 for a full run. It is still run by hand and never scheduled.
- **The wiki's folders are listed in `wiki/wiki.json`.** It names each folder and who reads it: `user`, `contributor` or `unpublished`. The wiki check and the publish step both read it, where each used to carry its own fixed list. What AgentM publishes is unchanged. `wiki.json` itself is not published.
- **The insider-words check reads its word list from `wiki/wiki.json`** too, in place of `scripts/insider-words.json`. It also warns, without failing, about sentences of more than 40 words and about pages that use `vault`, `recall` or `dreaming` without explaining it.

### Removed

- **`harness_memory.py documenter-context`**, which has failed on every call since V5-3 (#814). Its only callers, crickets' `wiki-author` and documenter, now find the voice lessons and project designs themselves, from crickets' `wiki` 1.2.6. An older crickets still calls it, gets a usage error, and carries on with the repo's own conventions as it did before. The `documenter` recall phase and `HARNESS_RECALL_BUDGET_DOCUMENTER` go with it.
- **The N1 night shift is gone** (#838). The `claude --bg` dispatcher (`scripts/control_plane/`), the `n1-overnight` job template, the doctor's `unattended-merge-gate` row and the Agent View tutorial are removed. Unattended work runs as scheduled local Claude Code sessions. `scripts/enable-unattended-merge.sh` stays as an opt-in you run by hand. If you registered `n1-overnight` yourself, remove its manifest from your runner's jobs folder.

### Fixed

- **Prompts with unusual characters reach the model on Windows.** The lesson compile and the canary now talk to other programs in UTF-8. Before, a character outside the Windows code page stopped the call before it was made.
- **A link to `_Sidebar` on a published wiki page stays on the wiki.** The publish step could point it at a hidden folder's sidebar in the repository.
- **Crystallize no longer reads a trace's `not filed:` lines as sources** (#901).
- **The filing check no longer refuses a project record over a slug the record never uses** (#824).
- **A release tag written after an earlier sentence on the same line is now picked up** (#887). Notes are read again for tags and names after you install this version.
- **The lifecycle digest counts your own sinks and revivals apart from the night's,** under `by_operator` (#878).

## [10.25.0] - 2026-12-22

Recall no longer comes back empty when the memory daemon answers late, and its log says who answered. The nightly canary asks the way a real session does, and says when a real session would have missed the card. The nightly lesson compile finds its Antigravity model again, and a night when Antigravity fails no longer puts your Claude lessons at risk.

### Added

- **The doctor and the morning headline say when Antigravity digests fail.** A new doctor row, `antigravity-digests`, warns from the first failed night and gives the number of nights in a row and the reason. The morning headline carries the same count.
- **The doctor warns before a job is parked.** A scheduled job that has failed five times in a row now shows as a warning, with how many more failures will stop it. Before, the row said nothing until the job had stopped.

### Changed

- **A failed Antigravity half no longer fails the whole lesson compile.** The job exits 0 when its Claude half ran, so the runner can't stop your Claude lessons because of an Antigravity fault.
- **Antigravity digests use Gemini Helium first,** then Hydrogen, then Flash. The digest prompt now says to use no tools and how long the model has.
- **The recall ledger says who answered.** A recall that was cut off and a recall that matched nothing used to write the same row to `recall-history.jsonl`, so the empty rate counted a missed deadline as a miss by the ranking. Each row now carries `engine` (`daemon`, `in-process` or `none`). An answer from the daemon also carries `mode`, `elapsed_ms`, and `vector_late` when it came from the words alone because the vector was late. A recall the daemon did not answer carries `no_answer`, one of `timeout`, `no_terms`, `not_installed`, `budget_spent` or `failed`. These are codes and numbers only; the ledger still holds no text from a prompt or an error. `scripts/health/recall_traffic.py` reports the unanswered recalls on their own line and leaves them out of the empty rate, and `zero_hit_probe.py` does the same. Rows written before this change carry no reason and still count as matching nothing, so the empty rate before 2026-12-21 overstates misses.

### Fixed

- **A slow moment no longer fails the canary's night.** The first scheduled night stopped at the ask with its card embedded: the memory daemon took longer than recall allowed it, and the search recall fell back to missed the card. The canary meant to allow 5 seconds, but recall cut that to a session's limit. The canary now asks first with exactly the time a real session has. If that misses the card, it asks once more with the full 5 seconds. A card only the second ask was handed passes, and the night's record (`ask_needed_longer`) and its one-line summary say that a real session would have missed it, and why. The check that an ordinary session is not handed the card now fails when that session's recall searched nothing, because an empty answer then proves nothing.
- **Antigravity digests stopped when Antigravity dropped version numbers from its model names.** "Gemini 4 Hydrogen (Medium)" became "Gemini Hydrogen (Medium)", and the compile no longer recognised it. It reads both forms now, and when it finds no model it fits, the reason names the ones Antigravity does offer.
- **Recall no longer comes back empty when it runs out of time.** On each message the prompt hook asks the memory daemon for matching notes, and it used to give the daemon 250ms. The search by meaning embeds the whole message, so a long message, or two sessions asking at once, ran past the limit. The late answer was thrown away and nothing was shown. From 2026-11-27 to 2026-12-20 that happened to 900 of 2,892 recalls, and to 60 of the 162 runs of one 7,400-character scheduled prompt. Two changes fix it. `agentmd search` takes a new flag, `-embed-budget-ms`, which gives the search by meaning its own deadline; when the vector is late the search answers from the words alone and its note says so. And the hook's limit is 600ms (it was 300ms), with 500ms for the daemon and 300ms of that for the vector. Measured on a busy Mac with one to eight prompts asked at once, short ones and the 7,400-character one: all 216 asks were answered, 181 by meaning and words and 35 by words alone, the slowest in 405ms. Before, 41 of 48 asks of the long prompt got nothing at four at once. An installed daemon older than the flag is asked again without it.

## [10.24.1] - 2026-12-20

The nightly canary now gives its test card an embedding before it asks for it, so a healthy night passes instead of stopping at the ask.

### Fixed

- **The canary's ask no longer fails every night.** Its first live night stopped at the ask. The memory daemon indexes a note's words as soon as it is written, but its embedding only when `agentmd embed` runs. Recall ranks by both, so a card a few seconds old, with words and no embedding, lost to five older notes that had both. A real card meets its first question after an embed run, so the canary now has one too: a new `embed` stage, between the index and the ask, runs `agentmd embed` scoped to the card alone and checks the card was embedded. It runs the local model and spends nothing, but it starts its own embedder, which can take a few minutes cold. A night that can't embed the card now stops at `embed` and names why.

## [10.24.0] - 2026-12-20

A nightly canary now proves the memory works end to end and names where it broke. The nightly model calls (enrichment and its judge, crystallize, the idea judge and the lesson compiler) no longer carry your personal Claude Code instructions: they judge a card from the card and the prompt alone.

### Added

- **A nightly canary proves the memory works end to end, and names where it broke** (task 212 step 7). `scripts/health/canary.py`, run by the new `canary` job, plants a made-up fact each night, named by a word nobody uses. The fact goes the whole road a lesson takes. A session transcript holds it, and the lesson compile's own reader turns it into a slice. The trace writer puts it in a trace in a scratch folder. The lesson compile's two real Sonnet calls file a card in the vault. The memory daemon's search finds the card, and a new session's recall is handed it. An ordinary session's recall is not. Then the card is deleted and must be gone from the search and from every note. The night's record, `canary/<night>.json` in the runner's state folder, names the first stage that failed. Removal runs whenever a card was filed, and a card an earlier night left is removed first. The card is born marked `instrument: canary`, so enrichment, dreaming and crystallize leave it alone. In this run the lesson compile may only add a card: it can't add to, replace or retitle a real note. The recall hook serves a canary card only to a process that names its word. The daemon's own search tool has no such wall yet, so a session searching the vault by hand in the few minutes the card lives could see it. The canary's own questions are measurements: no note's clock moves, and the recall log, the heat and decay records and the delivery log record nothing. Its two calls ask the night's spend ledger first, under `canary`, and cost about 8 cents. The job ships off; you turn it on in the live copy. `python3 health/canary.py last` prints the newest record.

### Fixed

- **Nightly model calls no longer carry your global CLAUDE.md.** Enrichment, its faithfulness judge, crystallize, the idea judge and the lesson compiler each start `claude -p` from a neutral folder so that no project's instruction files reach the prompt. But the CLI loads your global `~/.claude/CLAUDE.md` from the user's settings whatever the folder, so every one of those calls carried about 12K characters of your standing instructions to coding sessions. Each call now passes `--setting-sources project,local`, which leaves the user's settings out. Measured through a logging proxy, a call's request shrank from about 15K to about 5K bytes, and the calls still bill through the subscription login. One block remains: the CLI attaches the signed-in account's email address, and nothing short of `--bare` turns that off. `--bare` refuses the subscription login.

## [10.23.0] - 2026-12-19

The plain-English check for memory cards now learns your own everyday words. You list them in a note in your vault, and the check stops flagging them; it also stops counting stop-signal names as jargon. The nightly count of cards that aren't plain moves closer to what a reader would mark.

### Changed

- **The plain-English check reads your own everyday words from the vault, and no longer flags stop signals** (task 216). You keep a bullet list of words in `plain-words.md` in the vault's voice folder (`<vault>/standards/voice/`), and the check never flags them. The list stays in the vault so a word such as the name of your own hardware is never written into code anyone can read. The note sits in the voice folder, not in `standards/` itself, because every note there loads into every session. The nightly lesson review reads the list once a night. `plain_check.py scan` reads it and prints it. Stop-signal names such as `SIGTERM` no longer count as names from the code. Both changes come from marking 20 cards by hand: 4 of the 10 flagged cards read as plain, two because of one abbreviation the maintainer knows and one because of signal names. Under the new rules the check agrees with 19 of the 20 marks. Those are the same 20 cards it was tuned on, so the next fresh sample is the real test.

## [10.22.0] - 2026-12-18

A question about a finished design now finds it. Notes in a project's `completed/` folder were ranked at 30% of their score, so they never reached the model; they now rank at 95%, enough to lose close calls to current work and still win when they are the clear answer. Nightly enrichment reads its shared prompt from the cache again, which cuts its cost per card, and a new check counts the jargon in memory cards without a model.

### Changed

- **Finished work now ranks at x0.95, not x0.30, and the v6 retrieval check fails only on a real drop** (task 236). A question about a finished design was buried: the notes under a project's `completed/` folder (and `archive`, `_archive`) took a 0.30 multiplier in both recall arms, so the nightly `eval-v6-retrieval` check read R@5 0.015 while the same notes score 0.803 at 0.95. The multiplier is `_ARCHIVE_DEMOTION` in `recall.py` and `ClassArchiveClass` in the daemon, kept equal by a parity test; the other demoted classes keep 0.30. The check itself compared an old formula that no longer exists with the new one, so it could never pass; it now passes at R@5 0.65 or better. The sweep that chose 0.95 is `scripts/health/sweep_archive_demotion.py`.

### Added

- **A plain-English check for memory cards, with no model** (task 216 step 4). `harness/skills/memory/scripts/plain_check.py` reads a card's title and the first sentence of its text and of each addition, and flags six kinds of jargon: file names, paths, names from the code (including commands and flags), reference codes such as issue or task numbers, conversation ids and commit hashes, and abbreviations the card never spells out. A title may name one command, file or setting, as the plain-English definition allows. In the first sentence, a name in backticks is fine. The check reports and never refuses a card. The nightly lesson review records which of its writes it flags, and the morning note's lessons line says how many of the night's writes it flagged. A run record from before this change shows no count. `python3 plain_check.py scan <memory-root> [--examples N] [--json]` counts a whole vault: on this Mac, before the first night on the new instructions, 192 of 639 cards and 74 of 250 additions. Tests cover each kind, plain cards that must pass, the card's parts, a vault scan, and a fixed-seed property test over a thousand generated sentences.

### Fixed

- **Nightly enrichment reads its shared prompt from the cache again.** From 10.16.0 every strong-tier call wrote its whole prompt to the cache and read nothing back: the prompt went to `claude -p` as one string, so the only cache point fell after the card, and no two cards shared one. The pass and the faithfulness judge now send the part of the prompt that is the same for every card as its own block of the message, with a cache point after it, and the card after that. The words are unchanged byte for byte, so the pass version stays `82ef9bdd456a` and no card is owed again. In a four-card run, each enrichment call read 7,887 tokens from the cache and each judge call read 5,089. The run cost $0.19, about $0.05 a card, where the night of 2026-12-18 cost $0.21 a card. If the API refuses the cache point, the call is made again as one string.

## [10.21.0] - 2026-12-17

Memory cards are now written in plain English, from one definition, and the proof page's "recall in sessions" row reads dreaming's own nightly records instead of a model judge. Several memory measures are fixed too. The new card definition changes enrichment's prompt fingerprint, so every enriched card gets one fresh pass over the next two nights (about 750 cards, about $45, approved for task 216).

### Added

- **The "recall in sessions" row reads dreaming's own records** (task 212 step 6). `recall_row.py` reads the nightly records the recall sorter writes after the lesson compile. It sums what recall missed, what it gave that went unused, and what it couldn't tell, over the last seven nights, with no model call and no spend. The row reads FAILED when the compile ran on a night that has no record, or when a record can't be read. A record that can't be read is never counted as zero. The row reads STALE when there is no record from the last seven nights, and UNCHECKED until the operator accepts the sorter's back-test by setting `plugins.autonomy.recall_counts_accepted` to the date they did. Only then can it read PROVEN. The metrics pusher sends five recall numbers. When a night is bad it leaves out the three counts rather than sending zeros, and a row that fails to read never stops the rest of the push. This replaces the nightly recall judge the plan first had for this row.

### Changed

- **Memory cards are written in plain English, from one definition.** `harness/skills/memory/plain-english.md` says what plain English means for a card: a title says what is true or what to do, the way a person would say it, with at most one command, file or setting in it; the first sentence says what happened or what to do; everyday words; no conversation ids, commit hashes, issue numbers or note references in the prose; and five made-up examples, before and after. Every writer that has a model put words on a card now carries it: the nightly lesson compile (drafting and deciding), enrichment, the `memory_capture` tool's description, weekly opinions and arc syntheses, the idea judge, the field brief and the claude.ai inbox prompt; `/memory save` and `/memory evolve` point to it. The memory service builds in its own copy, and `check-vendored-parity.sh plain-english` fails when that copy or the inbox prompt's block differs from the file. Enrichment's prompt hash covers the definition, so this release owes every enriched card one deep pass: about 750 cards over two nights, about 45 dollars, after which every title and summary is in plain English. A card's own text is never rewritten by enrichment; the existing cards' text waits for a separate rewrite. A slug is not renamed for being unplain (task 216 step 3).

### Fixed

- **The memory measures count what they say** (#1068). Recall's ledger records notes it held back because they were already sent this session (`already_sent`), and the recall traffic report reads its empty rate net of them, so a recall with nothing new to send no longer reads as a miss. `verify-hook-resolution` runs the hooks without the live memory service on PATH. The V6 evaluation label sets point at where the notes live now, and `eval_v6_consolidate` stops passing a mode `query()` no longer takes.

## [10.20.0] - 2026-12-16

A new vault's first notes now come back in the next session. Recall used to drop every word match in a vault of only a note or two, so a newcomer's first saved note never returned. Tests that touched this Mac's live state or the real clock are isolated, and the internal and index wiki pages are tidied.

### Fixed

- **A new vault's first notes are recalled** (GH #1051). Per-prompt recall dropped every word match in a vault of a note or two: word scores depend on how rare a word is across the vault, so in so small a vault they all sit near zero, under the fixed lexical floor of 2.0. When the memory service's index holds fewer than 25 notes there is now no lexical floor. Recall counts the notes under the root the service indexes (on an install inside an Obsidian vault, the whole vault, your own notes included), only when a lexical hit comes back, and stops at 25. The hybrid floor is unchanged. The candidate install test drops the extra note that padded its vault, so CI checks a two-note vault end to end.

### Internal

- **Tests stay off live state.** Nine unit test files and two more tests no longer read this Mac's live state, the real clock or the running memory service (#1060, #1062). Tests only; no behaviour changes.
- **Wiki tidy-ups.** The Internals pages no longer describe the idle chain that retired with skill discovery (#1061), and the Reference and How-to index pages drop two lists of three each that `check-slop --strict` flagged (#1063).

## [10.19.0] - 2026-12-14

The cross-review fallback row now reads the field every crickets loop record carries, so the doctor and the morning note show how often cross-review fell back to a self-review. The enrichment judge gains a shadow for a one-week trial of the cheaper model: off by default, booked against the dreaming budget, and never changing a verdict. The `memory-reflect-idle` hook is retired. Pairs with [crickets v9.4.0](https://github.com/alexherrero/crickets/releases/tag/v9.4.0), whose loop records this row reads (tasks 231 and 232).

### Added

- **A shadow for the enrichment faithfulness judge, for a one-week A/B** (task 232; the unhobbling audit's decision D7, finding U3). Off by default. With `enrich.judge_shadow_model` and an end date `enrich.judge_shadow_until` set, each judge call is also put to the named cheap model, and both verdicts and costs are appended to `judge-shadow.jsonl` in the engine state dir (a hash, the verdicts and the costs; no note text; newest 5,000 lines). The real verdict alone decides, the shadow's call is booked in the dreaming budget under `agentmd judge-shadow` and skipped when refused, and it stops by itself after its end date. `agentmd judge-shadow-report` prints items judged, each model's rejection rate, agreement and the shadow's cost. Tests extend the model and ledger stubs (a shadow-model verdict, a per-check refusal); no existing test changed.

### Removed

- **The `memory-reflect-idle` session-start hook.** After skill discovery left, its only job was deleting the `.harness/session-id-*` markers that nothing has written since task 199. That cleanup is dropped rather than moved: a marker is a few inert bytes, and every session start was paying for a search that finds nothing. The plugin and both installers no longer register the hook. An update takes an older install's copy and its `settings.json` entry out (`agentm-update` moves them into the backup; `install.sh` and `install.ps1` remove them through the new `scripts/retire_hooks.py`).

### Changed

- **The cross-review rate reads the loop record's structured field first** (task 231). crickets' `loop_record.py` now writes `cross_review: {ran, reason}` (`cross-model`, `self-review` or `none`) into each loop record; `cross_review_rate.py` counts `self-review` (and `none` on a record that had review passes) as a fallback and `cross-model` as clean, and falls back to the `CROSS-REVIEW-DEGRADED` text marker only for a record without the field. A record that ran no review at all (a small step) is left out of the count and out of the newest-ten window. The doctor row and morning note already passed the vault's projects dir; tests now prove a degraded record in `projects/<slug>/tasks/` and `completed/tasks/` is counted.

## [10.18.0] - 2026-12-13

The memory daemon's model calls now count in the dreaming budget, so the 10% weekly share covers the whole nightly run, and a spent share or a week at the floor stops the daemon's jobs until a later night. A new Claude or Gemini model puts a reminder to re-run the hobbling audit in the morning note, with a staged task to do it. Two new doctor rows show whether memory reaches the model and how often cross-review falls back to a self-review. Skill discovery is retired. The night's record now counts every digest of the run in the week's share.

### Added

- **A new Claude or Gemini model puts a re-audit reminder in the morning note** (task 230; the unhobbling audit's decision D14). The runner job `model-release-watch` (a template under `templates/jobs/`; register it by copying it, as for the other jobs) checks once a day, with no model call, for a model it has not seen: Gemini from `agy models`, Claude from Anthropic's public models overview page. A new family or version counts; a re-dated snapshot or another effort level does not, the first run only seeds the lists, and a read that finds more than eight new models at once is treated as a changed source. A new model records a release with its first-seen date, stages a queued vault task `re-audit-the-harness-for-<model>` carrying the unhobbling audit's method and a prompt to paste, and adds "<Model> shipped on <date>: re-run the hobbling audit by <date + 7>" to the morning note's "what needs you". The line joins the headline from day 5, says overdue after day 7, and goes when the task's tracker leaves `queued`. It never runs the audit. A source it cannot read is an UNVERIFIED doctor row (`model-release-watch`), never a failure.
- **Doctor row `memory-reached-model`** (task 230). The two recall hooks now write one row each time they print to a bounded counter (`hook-delivery.jsonl`, 128 KB, 14 days): a hash of the session, the characters printed, the entries injected, and whether the clamp cut them. The row reports the last 24 hours (sessions that got always-load text and recall, injections sent, outputs cut, outputs over the host's 10,000 characters) and WARNs when output was cut or went over, or no memory reached any session on a day with sessions. It is UNVERIFIED until the counter has rows. The morning note names it only on WARN.
- **Doctor row `cross-review-fallback-rate`** (task 230). Counts `CROSS-REVIEW-DEGRADED` across the newest ten loop records of the last seven days in each registered repo (its `.harness/` and its vault project's task folders), and WARNs at or above task 225's pre-fix baseline of 21 of 38 (55%), with at least three records. A record carries the marker only when its run wrote it down, so the count is a floor. The morning note names it only on WARN.
- **The memory daemon spends from the dreaming budget** (task 229). Enrichment and its faithfulness judge, crystallize and its recheck, judge-ideas, restated and the tier audit now ask the spend ledger before every model call and book what it cost after, under `agentmd <job>`, so the 10% weekly share counts the whole nightly run. When the night's share is spent or the Claude week is at its floor, the call is not made: the job stops, says `stopped by the dreaming budget (…)` or `…the dreaming budget's floor (…)`, and exits 0, and the work waits for a later night. A ledger that cannot answer refuses the call too. `spend_ledger.py` gains `ask`, `settle` and `release` for the daemon; `AGENTM_SPEND_LEDGER` names the ledger, and `off` runs unbooked and says so. The morning note's spend section adds a line for the ledger's night with the daemon's share split out by job.

### Removed

- **Skill discovery** ([#840](https://github.com/alexherrero/agentm/issues/840)). The scan that fetched a list of web pages for new skills, the step that staged candidates, the `adapt-evaluator` agent that filed them in a watchlist, and the idle chain that ran them are gone, with `/memory discover-skills` and `/memory adapt-skills`. Nothing had been filed since forward learning retired, and on a fresh install the first session start fetched four web pages and wrote two notes into the new vault. The weekly field brief covers new skills. The session-start briefing now reports only the memories waiting for review; a release no longer runs a discovery step; the plugin ships no agent; and five settings that only skill discovery read are dropped (a settings note that still has them loads as before). The `memory-reflect-idle` hook stays and only clears old session markers. An update from an older install still moves its link to the agent into the backup.

### Fixed

- **The night's record counts every digest of the run in the week's share.** The lesson compile read the week's Antigravity share as it stood when the run began, so a digest booked more than a minute in was left out: the 12-13 night recorded 0.01% of the Gemini week for a night that used 1.0%. It now reads the week at the end of the run.


## [10.17.0] - 2026-12-12

The nightly dreaming run now spends a share of your weekly quotas instead of fixed dollar and digest caps: at most 10% of each week over any seven days, measured exactly on Antigravity and estimated, then corrected, on Claude. It leaves the last 10% of every week alone. When the share runs out, work waits instead of being dropped, and the morning note says plainly when dreaming is falling behind. Unattended model calls run with crickets hooks off, Antigravity no longer reads the chat surfaces' write rule, and a full uninstall removes Claude Code's copy of the plugin. Pairs with [crickets v9.3.0](https://github.com/alexherrero/crickets/releases/tag/v9.3.0), whose status line records the Claude quota this budget reads (tasks 225 and 227).

### Added

- **Dreaming leaves the last 10% of each week alone** (task 227, the floor). `dreaming.quota_floor_pct` (default 10) stops the dreaming run on any quota whose week has that share or less left, whatever the 10% budget still allows. Antigravity reads the floor from the `agy usage` reading taken after each digest. Claude reads it from the newest status-line snapshot: tonight's allowance never plans past the floor, and a week at the floor caps the night at nothing, even before the week is priced. A slice the floor leaves undone waits like any budget deferral, and the morning note's falling-behind line names the week that is at the floor.
- **Dreaming is budgeted by share of the weekly quotas** (task 227). `dreaming.quota_week_pct` (default 10) bounds every nightly model call to that share of each weekly quota (Claude subscription, Antigravity Gemini, Antigravity "Claude and GPT") over any rolling seven days, in total, instead of a fixed 30 digests and fixed dollar caps. Antigravity use is measured from `agy usage --json` before and after each digest. Claude use is priced from crickets' status-line snapshots (`tokens` 0.12.0; the weekly price needs three pairs) and enforced through the spend ledger, which the lesson compile and the weekly field brief now ask; until a price exists the old dollar limits stand in and the night says so. `python3 harness/skills/memory/scripts/dreaming_budget.py status` prints the allowance without writing.
- **Falling behind is visible** (task 227). Each night records its backlog (slices waiting, the oldest's age, those the budget deferred, the week's share per quota). The morning note's "what needs you" and headline say "Dreaming is falling behind" when a slice was deferred, the oldest waiting slice is over two days old, or the backlog grew three nights running; the spend section shows last night's and the seven-day share per quota against the budget, the Claude figure marked an estimate until observed; the machinery doctor gains a `dreaming-backlog` row (a WARN, never a FAIL, and the watchdog stays green).

### Changed

- **A slice the budget defers waits up to 14 days, not three** (task 227). It is stamped `deferred` and dropped only after 14 days, with a warning naming it. `AGY_NIGHT_LIMIT` is replaced by `AGY_SANITY_CEILING` (300) when `agy usage` can be read and `AGY_FALLBACK_LIMIT` (30) when it cannot. `lesson_compile.project_cap_usd` and `night_cap_usd` are read only while the Claude week has no price. The spend ledger's cap is now the night's share of the Claude week in dollars once priced (its fixed 10 dollars, or `plugins.autonomy.check_spend_cap_usd`, is the fallback); a refusal then reads `budget`, not `cap`.

- **Unattended model calls run with crickets hooks off and keep no transcript** (plan 225). The lesson-compile digest and the sufficient-context judge set `CRICKETS_HOOKS=off`, the switch every crickets hook now reads (crickets 2.6.2 and later). `alias_backfill.py` adds `--strict-mcp-config` with no servers; the answerhood labeller and the completeness grader add `--no-session-persistence`.
- **Antigravity no longer reads the chat surfaces' write rule** (plan 225). The Antigravity rule and the `GEMINI.md` managed section carry a local agent's posture instead of "write only to `agent/inbox/`, never modify anything else". The pasted body for claude.ai and the Gem is unchanged. `check-payload-parity` and the machinery doctor compare the local copies against `render_local()`.

### Fixed

- **The session-start briefing no longer writes a settings note into the vault** ([#1045](https://github.com/alexherrero/agentm/issues/1045)). The session-start briefing wrote `projects/agentm/desk/auto-orchestration-config.md` into every vault that lacked it, so a fresh install's vault held a note its owner had not made, worded for maintainers, which the hook's built-in search could hand to the agent as a match. The briefing now writes nothing: the settings work on their defaults with no file. `auto_orchestration.py seed-config` still makes the note for whoever wants to tune them, and its opening lines are in plain words. A vault that already has the note is read as before.
- **A full uninstall removes the copy of the plugin Claude Code keeps, and a plain one names it** ([#1045](https://github.com/alexherrero/agentm/issues/1045)). Claude Code keeps its own copy of an uninstalled plugin under `~/.claude/plugins/cache/agentm/` for the sessions still open, and clears it later by itself. `agentm-update --uninstall --purge` left it there without a word. `--purge` now removes it, and a plain `--uninstall` says where it is and that `--purge` removes it. The copy is left alone, and not mentioned, while Claude Code still has an agentm plugin or marketplace from anywhere, or when `claude` isn't on the machine to ask.

## [10.16.0] - 2026-12-11

Memory reaches the model again on Claude Code: every hook's output now fits under its 10,000-character limit, recall sends one pointer per note, and always-load sends your preferences whole with a digest of the secret rules. The nightly lesson compile digests Antigravity conversations again and reports a failed night, enrichment calls stop paying for tools they never use, and the digests show the sub-agent share of spend. Pairs with [crickets v9.2.0](https://github.com/alexherrero/crickets/releases/tag/v9.2.0), whose Stop hook writes the sub-agent spend these digests read (tasks 219 to 224).

### Added

- **The weekly, 3-day and monthly digests show the sub-agent share of spend.** The rollup gains a `by_day` table (day, main or sub-agent) built from each session's latest snapshot split by the day of each message's own timestamp. It needs crickets `tokens` 0.11.0, which writes sub-agent events (`parent_id` was null in all 22,466 old events, so sub-agent spend was missing) and the per-day split; until then the digests say "not captured yet". Events written earlier are read as before and are left out of `by_day`, since they cannot be split by day. The observability console now labels its total as each session's lifetime, not a period: the old "$6,740" summed those lifetime totals. Merge after the crickets PR or before it: the reader takes both shapes.

- **`lesson_compile.py requeue-dropped --since DATE`** puts back every conversation a night dropped on or after DATE, rebuilt from its transcript, with its attempts reset, and keeps it waiting until it is digested. It replaces any newer waiting part of the same conversation and moves the conversation's bookmark to its end, so nothing is read twice. Running it again changes nothing, and a conversation whose transcript is gone is listed with the reason.
- **Enrichment can say it cannot do the job.** Its answer may carry a `problem` field. Nothing is written to that card, it is not asked about again until it or the prompt changes, and the morning note lists what the model said.

### Changed

- **Stale text cleared** (task 224). The retired `/review` phase no longer appears in the session-start and compaction hooks, `CLAUDE.md`, the doctor skill (it now expects the nine real crickets commands), `principles.md`, `verification.md`, `hooks.md` or `documentation.md`. `/memory save` and `save.py` describe what the code does: vault from `--vault-path` or `MEMORY_ROOT` with no config file, default group `memory`, and `--always-load` stamps `lifecycle: pinned`. `adapt-evaluator` and the Antigravity rule file stop citing paths and ADRs that no longer exist. `AGENTS.md` names the `worker` as the one edit-capable sub-agent and now carries the squash-merge, worktree and chip doctrine moved from the global `CLAUDE.md`.
- **The session-start context hook no longer wastes its time budget on macOS** (task 223). `harness-context-session-start` ran its plan lookup before checking whether the opening brief owns the plan block, so a registered brief threw the lookup away; the check now runs first and skips it. Its 0.5 s guard needed `timeout` or `gtimeout`, which macOS lacks, so the lookup ran unbounded there; a built-in watchdog now bounds it, and the 2 s session-brief call too. The PowerShell twin gets the same reorder. Tests: the lookup does not run with a registered brief, and a 6 s resolver is cut off without `timeout` on `PATH`.
- **Every hook's output now fits under Claude Code's 10,000-character limit, so the model reads it.** Claude Code replaces longer hook output with a 2 KB preview, and that had happened to 1,075 of 1,191 recall injections and every always-load injection in 14 days. Recall now sends one pointer per hit (title, path, score, a one-line summary), drops weak hits, and does not resend a note the session already has; always-load sends your preferences whole, a digest of the secret rules and a pointer to each long note (29 KB down to about 5 KB). `standards/voice/retired` no longer comes back in recall, `memory_capture`'s `aliases` text says what it means, and a test fails when any hook can print more than 9,000 characters.
- **Enrichment calls offer no tool and share one working directory.** The nightly passes and the faithfulness judge pass `--tools ""` and run in one empty directory under the temporary directory, so the start of every call is the same and the cache can share it. Over 30 days, 1,874 calls cost $340, and about 2.5% of that was output; each call wrote about 21,600 tokens to the cache and read about 20,800. The judge keeps its model, `--max-turns` stays 4, and the prompt text is unchanged, so no card is owed a new pass.
- **One setup guide replaces eight install pages.** A new wiki page, "Setup guide", covers the one-command install, choosing where the vault lives, Google Drive, Git history, Obsidian, Dreaming, crickets, the memory service on Linux, updating, rolling back and uninstalling. It replaces the pages for installing from a clone, the first-install tutorial, refreshing a clone install, installing and rolling back a release, running without a vault, Google Drive, Obsidian, and the memory daemon on Linux. Every command it shows was run in a scratch home folder on macOS; the Linux service commands are carried over from the page they replace. The reference tables from the old pages (what moves on the first package install, `agentm-update`'s exit codes, what a clone re-run touches) are now in the Installer CLI reference, which also lists `--uninstall` and `--purge`. The page runs past the how-to length guide (about 1,250 words) because it is the one place a newcomer is sent for all of setup.
- **Four reference pages are rewritten for someone who uses AgentM.** Compatibility now says what each harness and operating system gets, where the vault can live, and where the search index is kept; it no longer says the index is in `~/.agentm/memory/_meta/`, lists workflow commands that come from crickets, or calls Git support forthcoming. The memory tools page described a server that was removed; it now documents the two tools the memory service serves, `memory_search` and `memory_capture`, from their own definitions. Known issues lists the current release's limits and what to do about each, in place of two incident write-ups (one fixed in July, the other closed in October). The installer page is now release-first, with clone installs in their own section. The Antigravity adapter's README no longer calls the memory service macOS-only.
- **Three new pages explain cards, recall and Dreaming in plain words.** "Cards and the vault" says what a card is, where it is filed and what you can do with one. "Recall" says how cards reach your agent at the start of a session and before each message, and what ranks lower or is left out. "Dreaming" says what the optional nightly work changes, what it costs and what it needs. The Explanation front page now starts with them, in place of an older summary that had drifted from the code.
- **The published wiki now holds only the pages written for someone who uses AgentM.** Seventy pages move to `wiki/internals/`, which stays in the repository and is not published: the six part-by-part architecture pages, the five migration runbooks, the older feature guides (their commands assume a copy of the source, not a release install), the maintainer reference pages (CI gates, completed features, the memory service reference, the seams, design governance and the rest) and the pages on the reasoning behind the design. The sidebar and the section front pages list the ten pages that remain, and the Internals index lists every page that moved. Links from a published page to a moved page were dropped, or now say the page is written for maintainers. File paths in scripts, `AGENTS.md` and `CONTRIBUTING.md` follow the move. One thing outside this repository does not yet: the crickets release check looks for `wiki/reference/Completed-Features.md`, and skips its completed-features check until it learns the new path.
- **The insider-words check now blocks.** `check-all.sh` and the Linux workflow run `check-insider-words.py --strict`, so a task number, a plan number, the name of a past development phase or an internal name on the README or a published wiki page fails the change. The count on those pages is zero.
- **The repository's GitHub page matches the README.** The About text now opens with "AgentM remembers." and says what AgentM is in one sentence, the website link opens the wiki, and the page carries twelve topics. A social preview image (`assets/agent-m/social-preview-1280.png`, 1280 by 640) is built from the README banner's design; its source is `assets/social-preview.html`, and `scripts/regenerate-banner.sh` renders it with the banners.

### Fixed

- **The nightly lesson compile digests Antigravity conversations again.** It asked Antigravity for a Gemini Flash model that Antigravity no longer offers, so from early December every Antigravity digest failed, each failure counted against the conversation, and after three nights the conversation was dropped unread. The job still reported success. The compile now picks its model from the list `agy models` prints (the newest Hydrogen at medium effort, else the newest Flash). A model you set in `lesson_compile.flash_model` must be on that list. When no model fits, or Antigravity refuses the one chosen, the night digests nothing and counts nothing against any conversation. A failed digest keeps the start of Antigravity's error, where the reason is, instead of the end.
- **A night whose Antigravity digests all fail is reported as a failure.** The compile still writes the night's lessons from Claude Code first, then exits non-zero, so the runner's health check counts it, and the morning note's Lessons line gives the reason after a warning sign.
- **Temporary folders are no longer read as conversations.** Claude Code sessions run under a temporary folder are the harness's own background calls. The compile no longer reads them or keeps a bookmark for them, and drops the bookmarks it already kept.
- **The prompt hook's search answers on a machine with no embedding model.** The installer fetches no model, so every fresh install is such a machine. There, the search the prompt hook runs before each message (`agentmd search -mode hybrid`) stopped with "an embedder URL was given but no model was named", and the hook fell back to its built-in search on every prompt. Nobody had given a URL: the search points itself at the memory service's embedder by default, and with no model that default was read as a mistake. The default now applies only when a model is named or installed. Without one the search answers from the words alone and says so, which is what the hook expects. An address someone does give, with no model to go with it, is still refused. A machine with a model installed behaves as before ([#1034](https://github.com/alexherrero/agentm/issues/1034)).

## [10.15.0] - 2026-12-09

AgentM's Claude-driven checks now share one spend ledger capped at 10 dollars a night, the machinery doctor shows whether the cross-review CLIs are signed in, and a new wiki page says how AgentM works (tasks 212 and 213).

### Added

- **One spend ledger for every Claude-driven check, capped at 10 dollars a night.** `scripts/health/spend_ledger.py` keeps the night's spending in the runner's state folder (`spend-ledger.json`). Before each model call a check asks it for a hold, and after the call it settles with the cost the call reported at list price. Holds are taken under a file lock, so two checks running together can't pass the cap between them. A call that answers with no usable cost counts its hold in full and stops the night for every check, so a call is never counted as free. The cap is `plugins.autonomy.check_spend_cap_usd` in `.agentm-config.json`, else 10 dollars, and a night runs noon to noon. The recall judge now asks the ledger before each call and says "stopped at cap" when refused, inside its own 2 dollars. It also prints a cost line, so the runner stops booking it at $0.00. `python3 -m health.spend_ledger` prints tonight's spending and each stop. The memory's own model work (enrichment, the lesson compile, crystallize, the field brief) is not a check and keeps its own caps (task 212 step 5).

- **The machinery doctor shows whether the cross-review CLIs are signed in.** A new `cross-review-logins` row reads `agy`'s own logs for its newest print-mode sign-in, and `claude auth status` for the `claude` CLI, which makes no model call. A signed-out CLI is a FAIL that names the command to run in a terminal. A `claude` sign-in that expires within two days is a WARN, and so is an `agy` session that signed in after the last failed review, until the next review confirms it. `agy` is read from its logs because it has no status command, and with no session any `agy` call starts a browser sign-in. On 2026-11-26 both CLIs were signed out during an Antigravity `/work` run, and every review fell back to a same-model reviewer with nothing asking you to sign in. crickets `code-review` 2.4.0 now stops that review and asks; this row shows the same thing before a review runs. The crickets side ships in [crickets v9.1.0](https://github.com/alexherrero/crickets/releases/tag/v9.1.0): cross-review and the prose pass stop and ask for a sign-in.

### Changed

- **One page says how AgentM works.** A new wiki page, "How AgentM works", says why AgentM exists and names its parts in plain words, with one diagram: the vault, the memory service and the plugin, and what you can add (background jobs, crickets, Obsidian, Google Drive). It replaces "Product intent" and "How the pieces fit"; links to both now point at it.
- **The Architecture page is rewritten for someone who uses AgentM.** It says where each part runs and what it needs, what happens in a session, what leaves your machine, and what Windows gets. The old diagram image is removed.

## [10.14.0] - 2026-12-08

The Mac can now push its numbers to a metrics door, the vault backup's alert waits three days, the nightly lesson compile sorts the cards it finds already on file into missed and given-but-unused recall, and the README and wiki front page are rewritten for newcomers (tasks 212, 215 and 213).

### Added

- **A nightly job pushes AgentM's numbers (task 212).** `metrics-push` reads a fixed list of 20 numbers from `agentmd status` and the runner's records (daemon up, alerts, unfiled and refused captures, the index, stale vectors, commit failures, the backup's waiting commits and last push, the self-probe, the runner's last cycle and its loaded, refused, failed and missed jobs) and sends them as InfluxDB line protocol, with a token from the macOS keychain, to the address under `plugins.autonomy.metrics` in `.agentm-config.json`. Each number keeps the time it was read; what can't be sent waits in a local queue and goes with the next run under that time. Only listed names, finite numbers and epoch seconds leave, checked on the way into the queue and again on the way out. With nothing configured it reads, queues and sends nothing. The template is `templates/jobs/metrics-push.yaml`; copy it to `~/.agentm/runner/jobs/` to turn it on.
- **The lesson compile sorts recall misses (task 215).** For each lesson it augments or drops because a card was already on file, a no-model pass reads the source session's transcript and sorts the match: missed (on file, never injected), given but unused (injected), or unknown. It writes `recall-misses/<night>.json` under the engine state, and a failure never fails the compile.

### Changed

- **The vault backup's alert waits three days (task 212).** `backup-stale` now pages when a commit has waited past three days, not twelve hours. Two failed runs in a row in the push job's log still page at once.
- **A README and wiki front page for newcomers (task 213).** Both say what AgentM is, how to install it and where to go next, in plain words.

## [10.13.1] - 2026-12-07

A fix to updating: `agentm-update` run right after a release now installs that release, not the one before.

### Fixed

- **An update right after a release gets that release.** `agentm-update` and `install.sh --release` with no version now ask GitHub's releases API which release is the latest, and download that one by its version. They used to follow GitHub's `latest/download` link, which went on serving v10.12.0's files for a while after v10.13.0 was published, so an update run then installed the release before without a word. When the API does not answer or names no version, they fall back to the link and say so; `AGENTM_RELEASES_API_URL` names another place to ask. A release the API names before its files are up is refused, with nothing switched.

## [10.13.0] - 2026-12-06

One command now removes AgentM, the release install says what is missing before it starts, and the nightly lesson compile records which conversation each lesson came from, the first step toward measuring recall from dreaming instead of a nightly judge (tasks 213 and 215).

### Added

- **One command removes AgentM (task 213).** `agentm-update --uninstall` takes out what a release install put down: the Claude Code plugin and its marketplace (through `claude plugin`), the Antigravity plugin and AgentM's section of `~/.gemini/GEMINI.md` (the rest of that file stays), the memory tools' registration with both, the memory daemon's login service, the runner's launchd job or systemd units, the release under `~/.local/share/agentm` (embedding models included), and `agentmd`, `agentmdream` and `agentm-update` in `~/.local/bin`. `--purge` also removes AgentM's settings (`~/.claude/.agentm-config.json`, a link there going without what it names) and state: the runner's jobs and state and the backups in `~/.agentm`, the daemon's index, logs and caches. The memory folder is never removed, nor anything that holds it, nor the device-local notes in `~/.agentm/memory` or a Drive-backed vault's `~/.agentm/vault-git`. A launchd job or systemd unit is stopped only when the one running is this HOME's own file, so an uninstall in a scratch HOME never stops the machine's own daemon. A job that will not stop keeps the release and binaries it runs, and the command says to run it again. A plugin read from somewhere other than this install is left as it is, and a crontab line that runs this install's runner is named rather than edited. The clone-free CI test uninstalls with `--purge` and requires the scratch HOME to hold nothing of AgentM's but the memory folder; the login-service and Antigravity tests check the real `claude` and `agy` no longer list the plugin or the tools.

### Changed

- **The release install says what is missing before it starts (task 213).** `install.sh --release` checks for a `python3` that runs and is 3.8 or newer, `curl`, and an agent to install into (`claude`, or `agy` with `~/.gemini`), and names every missing piece at once before it downloads anything. On a new Mac, where `python3` is a stub, it points at `xcode-select --install`. PyYAML is not checked: nothing the install or the session hooks run needs it, and a new clone-free CI run installs, runs every hook, captures and recalls with PyYAML hidden. `AGENTM_NO_HOST=1` installs the memory service with no agent.
- **The nightly lesson compile says which conversation each lesson came from (task 215).** Every decision in its `runs.jsonl` record (new, augment or drop) now carries `sessions`, the ids of the sessions the lesson was drafted from, and `sessions_from`: `draft` when the draft named them, `night` when it named none the night read and every session of the project's night stands in. The draft names them from the session lines it already sees; no model call is added, and the compile's caps and decisions are unchanged.

## [10.12.0] - 2026-12-05

Paired with crickets v9.0.0, which ships after this release and needs it. AgentM now installs from a release package, with no clone (tasks 209 and 211): `install.sh --release` installs the latest package, the memory daemon as a login service (launchd on macOS, systemd on Linux), a memory folder and the memory tools for Claude Code and Antigravity, and `agentm-update` updates it and rolls it back. Hooks, skills and jobs find agentm through `AGENTM_HOME`, then the installed release, and nothing else. A change can be tried in a dev session and as a release candidate before it is released, and a release carries the candidate's exact files (task 210). The background jobs and the memory daemon run on Linux, Compatibility says what each system gets, and nothing that ships describes the maintainer's home setup (task 213). The runner keeps a record of missed runs (task 212).

### Added

- **The one-line release install leaves a working memory (task 211).** `install.sh --release` and `agentm-update` now set a memory folder where none is set (`~/agentm-memory`, or the folder `--memory-folder DIR` names; an existing setting is never changed). They write the memory daemon's login service where there is none: the launchd agent on macOS, the release's `agentmd.service` systemd user unit on Linux. They start it, restart it when its binary changed, wait for `/health`, and register the memory tools with Claude Code and `agy`. A second install changes nothing, and nothing on the install path needs PyYAML. `AGENTM_SERVICE_MANAGER=none` sets up no service. `remove_service` and `unregister_tools` in `agentm_update.py` undo the service and the registrations, for the uninstall command to call. `scripts/service_install_test.py` checks all of it against the real launchd and systemd in a new `login service` job of the clone-free workflow, with the real `claude` and `agy`.
- **The background jobs run on Linux, and each system's scheduler file ships (task 213).** `templates/triggers/` holds a systemd user service and timer and a cron line for Linux, and a launchd agent for macOS. All four run `scripts/agentm-runner.sh run` from the release install every 30 minutes and log where the runner's health check reads. The release package carries them. [Run the background jobs](https://github.com/alexherrero/agentm/wiki/Run-The-Background-Jobs) says how to turn one on. `test_runner_triggers.py` runs the service's and the cron line's commands in an empty home folder with one job, and a new `runner-trigger` job in the Linux workflow has a real systemd user manager run the service.
- **The memory daemon runs on Linux (task 213).** `templates/services/agentmd.service` is a systemd user unit for `agentmd serve`, restarted like the macOS launchd agent (always, 10 seconds apart). The release package carries it. [Run the memory daemon on Linux](https://github.com/alexherrero/agentm/wiki/Run-The-Memory-Daemon-On-Linux) covers the vault folder, the service, and connecting Claude Code and Antigravity. `test_daemon_service.py` starts the unit's command in an empty home with only a vault folder and checks `/health`, and a new `daemon-service` job in the Linux workflow has systemd start, restart and recover it after a kill.
- **Compatibility says what each system gets, and labels Windows experimental (task 213).** One table covers install, hooks, the memory daemon, background jobs, vault discovery, notifications and tests for macOS, Linux and Windows.
- **A check for insider words on the pages newcomers read (task 213).** `scripts/check-insider-words.py` lists the names of past development phases, plan and task numbers, amendment logs and internal names (from `scripts/insider-words.json`) on the README and every wiki page outside `designs/` and `internals/`. It is report-only for now: `check-all.sh` shows the day's count beside its name, and `--strict` will make it block once those pages are rewritten.
- **Try a change before it is released (task 210).** `scripts/dev_session.py on --agentm A --crickets C` turns a dev session on in one folder: Claude Code loads the dev plugins there and the released ones everywhere else, and the session gets its own vault (`--vault scratch` or `--vault copy`), index, daemon port and engine state. `off` puts the folder's settings file back byte for byte. `daemon start`, `job NAME` (mail and notifications off, nothing scheduled) and `agy` (the dev plugins in a scratch HOME) round it out. With `AGENTM_HOME` on a working copy, the vault, index and port resolvers refuse the live values, in Python and in `agentmd` alike, and `harness_memory.py resolve` prints them or the refusal. `scripts/candidate_test.py TAG` installs a candidate into scratch HOMEs and prints a line per check: clean install, every hook, a memory round trip, every job once, plan resolution, upgrade and rollback. CI runs the crickets-facing suites against crickets `stable`. `agentmd` now reads its config from `AGENTM_INSTALL_PREFIX` when that is set. New page: [Try a change before it is released](https://github.com/alexherrero/agentm/wiki/Develop-And-Release).
- **The runner keeps what went missing (task 212).** Each cycle records the slots that closed since the last one with no run in them, in `missed-runs.json` beside the job markers, with the job, the date and why. It raises no alert. `python3 -m runner.cli gaps` lists them.
- **Release binaries and Claude Code's memory tools (task 208).** `scripts/build-daemon-release.sh` cross-compiles `agentmd` and `agentmdream`, and publishing a release attaches them. `install.sh` registers the memory tools with Claude Code at user scope when the daemon answers, and touches neither host under `AGENTM_INSTALL_PREFIX`. The install pages are corrected to match.
- **Two more hooks on Antigravity (task 208).** `vault-worktree-guard` and `verify-dispatch` run there. A failing `verify.sh` reaches the model on its next call, because `agy` takes no output from a `PostToolUse` hook.
- **A check that nothing agentm ships names a development clone (task 211).** `scripts/check-no-clone-path.py` reads every file the release package carries, the installers and the daemon's Go source, and fails on a clone path, `crickets-live`, the retired install records `source_clones` and `installer_source`, or a sibling-clone lookup. A line whose subject is a clone carries `clone-path-ok: <reason>`. It runs in `check-all.sh` and blocks Linux CI; crickets carries the same check.

### Changed

- **Status, the doctor and the runner say which release is running (task 211).** `agentmd status` prints a `release` line with the version in `VERSION` under `AGENTM_HOME` or `~/.local/share/agentm/current`. The doctor's `install-head` row is now `install-release`, and each runner cycle records `release` (tree, version, commit) where it recorded `clone`, with `release` in each job's record where it had `clone_behind`; `agentm-runner run --clone` is now `--tree`. The morning note's line about jobs running older code is gone.
- **The runner keeps its jobs, budget and state in the runner home only (task 211).** `~/.agentm/runner` (or `AGENTM_RUNNER_HOME`), in the runner, the morning note and the daemon alike. A machine that still keeps its jobs in a clone's `.harness/jobs` and its state in `~/.cache/agentm/runner` must run `scripts/agentm-runner.sh migrate --from <clone>` once, or its runner finds no jobs.
- **Nothing in what ships describes the maintainer's home setup (task 213).** The weekly email's one-line card for an outside status page is now generic and opt-in: its config key is now `report`, its defaults name nothing, and it waits for a late report only when `report.wait_until` is set. If you set this card up, rename its key in `plugins.autonomy.weekly` to `report` to keep the line, and add `"wait_until": "12:30"` to keep the old wait. The daemon's default backup remote is now `origin`; set `daemon.backup_remote` if yours is named otherwise. The designs, the wiki, this changelog and the code comments no longer describe one person's backup hardware or network.
- **The PII check also looks for home-infrastructure names in shipped files (task 213).** `check-no-pii.sh` runs `scripts/check_home_infra.py`, which reads the release package, the README, this changelog, the wiki and the daemon's source for the names in `scripts/home-infra-terms.json` (home storage and servers, a self-hosted git server, a VPN mesh, a dotfiles repo). Tests and data that never ship are not read.
- **agentm finds a crickets plugin where a host installed it (crickets task 107).** New `scripts/crickets_plugins.py` reads the `crickets` marketplace Claude Code has. For a folder source it uses the plugin folder inside it, which is what Claude Code loads, since that source's record in `installed_plugins.json` can be an old copy. For any other source it uses the `installPath` recorded there. Then it falls back to Antigravity's copy under `~/.gemini/config/plugins`. The obsidian-vault backend, the observability aggregator, the control plane (board sync, dispatch, grading, handoff), the console, the machinery doctor and the docs-drift job all go through it. None of them looks in a `~/Antigravity/crickets` clone or lists the plugin cache any more, so the stale obsidian-vault 0.3.4 cache copy is never picked. A missing plugin is named, together with the command that installs it.
- **The night digests your own Antigravity conversations first (task 208).** Relayed slices, another agent's work, take what is left of the 30.
- **Leaked tool-call markup is refused at every write door (task 208).** The daemon's capture, the capture script, the filing engine and the lesson compile refuse it and name the field, `instructions` included. One bad lesson is dropped and the rest of its project's still land.
- **The light pass leaves `related` alone** ([#828](https://github.com/alexherrero/agentm/issues/828)), and four causes of needless enrichment refusals are fixed.
- **The scorecard's slide is read from the 31 gate questions**, with a 9.7-point bar, once two weeks of them exist.
- **Spend is labelled as list prices** and a session logged before its model had a price is priced in its own window; models with no price are named.

### Fixed

- **`agentm_config.py` writes through a config that is a link (task 211).** A `~/.claude/.agentm-config.json` kept in a dotfiles repo stays a link when a setting changes; it used to be replaced by a plain file.
- **The doctor knows an installed release (task 211).** `/agentm:doctor` checks agentm's own agents, skills and hooks in the `agentm@agentm` plugin when that plugin is installed, and calls an agentm hook still in `~/.claude` a hook that runs twice. The machinery doctor answers UNVERIFIED, not FAIL, for the dev checkout's own Stop hook when it runs from a release, which ships no repo-level settings.
- **A move is reported once (task 212).** The night paired a moved note with its record and never moved the record, so the same note was listed under "Followed a move you made" night after night, one of them 21 times. An applying pass now re-keys the recall clock and the counters to the note's new path.
- **A failed judge call is not a verdict (task 212).** The recall judge keeps it apart, retries a recent one a few times, and stops the night after five failures in a row. The machinery doctor no longer wants a script crickets retired.
- **A session measured again and found smaller no longer books negative spend.** crickets `tokens` 0.10.0 stopped counting each message twice, so every live session's total fell by about half at its next capture, and the rollup subtracted the fall from that window (-$2,098 on 2026-11-28). The session's earlier windows now scale to the corrected total.
- **A model server dies with a daemon killed outright (task 208).** Each child is back in the daemon's process group, which is the one launchd ends.
- **The Go end-to-end suite writes to its own recall ledger.** Its daemons are the shipped binary, so the ledger's test guard never saw them: 18,294 of the 18,365 `mcp:unknown` rows in the live ledger on 2026-11-28 were written within a minute of its fixture searches.
- **The dispatch test asks crickets for the current opus id** instead of naming one that went stale.
- **The vault lint knows the card's and the session trace's own fields.**

### Removed

- **Every fallback to a clone (task 211).** Hooks, skills and jobs find agentm through `AGENTM_HOME`, then the installed release, and nothing else; the lookup no longer ends in the clone the installer recorded. The installer's symlink (source) mode, its `source_clones` and `installer_source` records, and the `~/.local/bin/agentm-update` launcher it wrote to re-run a clone's installer are gone; a re-install deletes the old records. The release's `agentm-update` is unaffected. `harness_memory.toolkit_scripts_dir` no longer looks for a crickets sibling clone, and `CRICKETS_SCRIPTS_DIR` still names one on purpose. `clone_drift.py` and the daemon's clone comparison are removed with the report they fed.

## [10.11.0] - 2026-11-26

Paired with [crickets v8.2.0](https://github.com/alexherrero/crickets/releases/tag/v8.2.0). Nightly lesson compilation replaces per-stop mining (task 199), one weekly HTML email with an urgent lane replaces the stream of status emails (task 200), machine reports move from dated notes to one page plus a history file (task 201), and a vault note is checked against the three vault gates when saved (task 195). Retrieval measurements run on the live index and age lowers rank only where the contract says (task 196); silent runners and lapsed `claude` logins alert the same day (task 198); entity pages stay limited to repositories and listed people (task 202); session traces get real titles (task 203); status words follow a short fixed list tied to state (task 204); and the scorecard flags sliding retrieval and stale front pages (task 205). Projects can keep other projects' notes out of their sessions (`recall_excludes`) or keep their own notes to their own folders (`recall_cwd_match`), every shipped sub-agent states its `tools:` allowlist (`check-agent-tools`, `adapt-evaluator`), and Antigravity gains memory tools, automatic recall, and an aligned operating contract and hook adapter (task 207).

### Added

- **The weekly email waits for a late outside report (task 200 follow-up).** On 2026-11-22 it went out at 07:07, and the outside report it quotes landed at noon, so its line said "not in yet". Now the email holds while the report is missing, on the week's Sunday, until the configured wait time, and then sends with whatever is in. The runner learns a "not ready" exit for this: a job that exits 75 keeps its marker as it was, stays due for the next cycle, and is neither a success nor a failure to the watchdog. The weekly job's window runs to 13:00, and `--no-wait` sends at once. `scripts/test_runner.py` and `scripts/test_weekly_email.py` cover both halves.
- **`check-agent-tools`: every sub-agent states its tools.** Claude Code gives an agent with no `tools:` line every tool, so a read-only contract written only in prose is not enforced. The new gate checks every agent agentm ships (`harness/agents/`, `adapters/*/agents/`): it carries `tools:` unless its description says "Full tool access", and one that says it is read-only grants none of Edit, Write, NotebookEdit, MultiEdit or `*`. A writer that calls one of its tools read-only is not flagged. The rule is crickets' `lint_agent_tools` ([crickets #285](https://github.com/alexherrero/crickets/pull/285)). It runs in `check-all.sh` and on the Linux, macOS and Windows CI runners; `scripts/test_check_agent_tools.py` covers it.
- **A project can keep its own notes to its own folders.** `project.yaml` takes `recall_cwd_match:`, a list of folder fragments, and the project's notes are served only to a session whose working folder contains one. `recall_excludes` keeps other projects out of one project's sessions; this is the other direction, for confidential work that no other session may be handed. Before this, a project could only ask every other project to exclude it, and a session outside every project still saw its notes.
  - **When a session matches.** Its folder contains a fragment, ignoring case and with a `/` on the end, as the session names it, as it resolves, or as the main checkout of the linked worktree it is in. The project's own vault folder doesn't count unless a fragment matches it.
  - **Where it holds.** The same doors as `recall_excludes`: both recall hooks (and so Antigravity's), `/memory search` and `--deep`, `agentmd search` and `memory_search`. The project brief at session start too. Nothing names a walled project to a session outside it.
  - **It fails closed.** A session with no folder is outside. A rule in a form the reader doesn't take, an entry that names no folder, or a `project.yaml` that won't read walls that project from every session, and nothing else. A `projects/` folder that won't open withholds recall, since any project in it may hold the rule. The wall covers the project's folder name as well as its `slug`: an adversarial review found that a comment after `slug:` turned it off.
  - **Changed.** A `project.yaml` that won't read now also walls its own project's notes from sessions of other projects, since it may hold this rule; before, those sessions saw them.
  - **`check-project-yaml`** holds the key to a list of fragments that each name a folder. `scripts/test_recall_cwd_match.py` runs the real hooks, `recall.py query` and deep search from inside and outside the folder; the rule, `memory_search` and the project brief have tests of their own. Details in [the reference](wiki/reference/Vault-Project-Yaml.md#recall-cwd-match).
- **Session traces get real titles (task 203).** The vault audit of 2026-11-13 found 108 of 203 traces titled with a raw prompt and their Outcome being the session's last message.
  - **The title.** The desktop app's own name for the session wins whenever the transcript has one; otherwise the first line typed, cut at a sentence or 80 characters, and never an attachment or a path. The app's name, arriving a turn after the first, replaces a typed title; the file keeps its name.
  - **The night's summary.** The lesson compile's draft call, which already reads each new session, also returns a title of at most ten words and a two-or-three-sentence outcome for each. `episodic_trace.apply_summary` writes them into the trace and stamps `summarized: <day>`; a later turn keeps both and still adds to the lists. A session that went on is summarized again the next night.
  - **Helpers.** A transcript under a session's `subagents/` folder writes no trace.
  - **Not built.** Merging repeated sessions: the 26 traces that share a title were 26 separate sessions, and nothing in a transcript names a parent session.
  - **Links follow a trace written under a new name.** A trace removed and later written again takes its session's current title, so its file name changes; on 2026-11-16, 77 links in other traces still named the old file. Writing a new trace file now points every note in the vault that links the same session (same day, same 8-character id) by a name with no file at the new one, in wikilinks and in the quoted frontmatter lists, and a trace's own links to another session resolve the same way. An old name that still has its file is left alone.
- **A short, fixed list of status words, and the status follows the state (task 204).** The vault audit of 2026-11-13 counted more than 60 status words, and archived, merged and dismissed notes still saying `active`.
  - **The list.** `agentmd rules --json` carries `statuses`: the contract's own `status:` list when it names one, else `unfiled`, `draft`, `queued`, `active`, `parked`, `done`, `dropped`, `superseded`, `merged`, `archived`. A contract that names none hashes as before.
  - **The rule.** Archiving writes `status: archived`, superseding `superseded`, a lesson's stamp `merged`, and coming back out of any of them `active`, in the same write. It covers the night's lifecycle pass, the copy collapse, the restated-rule merge, the source re-ingest, the lesson stamp and release, operator archive and revive, filing-time supersede and evolve. Enrichment keeps a status the state gave. A note with no `lifecycle` keeps what a person wrote.
  - **Dismissing an idea.** `python3 harness/skills/memory/scripts/idea_cards.py dismiss <card>` writes `dismissed:` and `status: dropped` together; the card-shape gate accepts `dropped` only beside a `dismissed:` day.
  - **The checks.** The vault lint's new `status-word` check runs over every note in the vault: a word off the list is a warning with the nearest word, a status that contradicts the note's state is an error. The save-time check says the same when a note is written.
  - **The fixer.** `python3 harness/skills/memory/scripts/status_words.py fix` lists the rewrite each contradiction calls for (59 on the vault of 2026-11-13, all under `agent/` and `personal/ideas/`) and writes nothing without `--apply`.
- **Entity pages earn their place (task 202).** The vault audit of 2026-11-13 found 246 of 303 entity pages were an issue or release number with a list of the notes that mention it, three different people on one "Kevin" page, and a game character with a person page.
  - **Numbers.** Only a repository gets a page. Issue and release references stay in the index for search. The clone-history check and the `entity_min_sources_numbered` bar, which only decided which numbers got pages, are removed.
  - **People.** A person gets a page only when `standards/people/aliases.md` lists them by full name. A name counts toward a listed person only when it is their full name or a spelling no other listed person shares; a name the file does not list builds no page, and `agentmdream entities` reports it as unlisted.
  - **What was built before.** Issue, release and unlisted-person pages already in the vault are neither rewritten nor removed. The night's log counts them as no longer built, for the clear-out the operator approves.
- **The scorecard warns when search slides for weeks (task 205).** The *Retrieval* section gains **hit rate, week by week**: the scorecard's live nightly readings, averaged by ISO week, with a warning when the weekly rate fell three weeks running or the newest week is 5 points or more under the best of the last eight. It is advisory: the gate's verdict, its exact paired test and the pinned baseline are untouched. Only rows that say they were measured count, so the weeks before 2026-10-31, when the row reprinted the pin, are skipped. On the history of 2026-11-13 it warns: 66.0%, 62.8%, 58.3%. The nightly gate job now keeps each night's verdict and p-value as a row in the health folder's history.
- **The scorecard flags a front page that has fallen behind the work under it (task 205).** A new *Front pages* section checks each project's `charter.md` and `tracker.md` and each system's `system.md` against the newest record beneath it. A page more than 7 days behind gets a row naming how far behind it is, how many records under it are newer and which is newest. Dates come from frontmatter, never a file's modification time, and a map, the generated project tracker, an enrichment-only `updated` and an unedited blueprint do not count as work. On the vault of 2026-11-13 it flags five charters, the house project's among them. `harness/skills/memory/scripts/front_pages.py` holds the rule; `GRACE_DAYS` is the one number.
- **A machine report keeps one page (task 201).** The vault audit of 2026-11-13 counted 70 dated health scorecards, 63 morning notes, 79 digests and 16 lint reports under `agent/diagnostics/`: near-copies of each other, all indexed, embedded and ranked beside the notes a person wrote. Each report now rewrites one page and adds the run to a `history.jsonl` beside it, a data file the index never opens.
  - **The pages.** `health/latest_health_scorecard.md`, `morning/latest_morning_note.md`, `digests/latest_digest_<cadence>.md` and `lint/latest_vault_lint.md` (which gains a `kind: report` header). No dated note is written. `corpus_scorecard.build` and `morning_note.build` return the page and the history path; `inbox_digest.digest_slug` no longer carries a date.
  - **The history.** `harness/skills/memory/scripts/report_history.py` writes one row per report per day, oldest first, through a temporary file and a rename. A second run on the same day replaces that day's row. A row holds the page's text; the scorecard's also holds every reading by section, and the lint's holds counts by severity and by check instead of its 200 KB listing.
  - **The readers.** The weekly email's recall comparison, the morning note's "did the scorecard run" check and its write window, the session brief's digest line, the console's brief and lint lines and the calendar's digest embed read the page or the history, and fall back to a dated note still on disk.
  - **The backfill.** `python3 harness/skills/memory/scripts/report_history.py backfill` copies the dated notes on disk into the histories. It reads the notes and changes none, and a second run adds nothing.
  - **Not removed.** The dated notes already in the vault stay where they are until the clear-out the operator approves.
- **The calendar is a diary: the night's log moves to diagnostics (task 201).** The dreaming binary logged each night's acts as a calendar note, `calendar/YYYY/YYYY-MM-DD-dreaming.md`: 49 of the calendar's 65 files by 2026-11-13. It now writes one page, `agent/diagnostics/dreaming/latest_night.md` (that night in full, then one line for each of the last 30 nights), and a row a night in `history.jsonl` beside it. Nothing but the week and month reviews and the year map is written under `calendar/`.
  - The log no longer depends on the contract's `facets` list or on a calendar existing, so every vault that had a night gets one. The morning note's *What the night did* line links the page.
  - The history row is written beside the page and outside the journal, which would otherwise keep two whole copies of a growing file every night.
  - `report_history.py backfill` also copies the old calendar notes into the night log's history. The notes themselves stay until the clear-out, and `dreaming` stays in the contract's `facets` so the reviews keep listing them until then.

- **One weekly email replaces the stream of status emails (task 200).** `weekly_email.py` sends one HTML email on Sunday morning: a stack of cards (needs you, agent health, GitHub, what the agent learned, research, projects in motion, configured project cards, an outside report's line, ideas), each with a green, yellow or red pill and at most three items. A green card shrinks to a chip that links to its section of the full report, which is written to `diagnostics/weekly/<date>.md` under the memory root. It reads records, never mail, and a project can add its own card through `projects/<p>/weekly-feed.json`. Personal settings live under `plugins.autonomy.weekly`; a `private` project card shows only steps and dates. New jobs: `templates/jobs/weekly-email.yaml` and `templates/jobs/urgent-lane.yaml`. See [Enable the weekly email](https://github.com/alexherrero/agentm/wiki/Enable-The-Weekly-Email).
  - **The urgent lane.** The daemon's alert email now goes out only for `runner-stale`, `backup-stale`, `index-stale`, `probe-failed` and `commit-stalled`; other red conditions wait for the weekly email. Each send is logged to `urgent-log.jsonl` in the engine state dir. A daily check (`weekly_email.py --urgent`) emails once for a lapsed `claude` login or a daemon that does not answer. The weekly email shows each urgent send as "Emailed you …".
  - **HTML mail.** `session_email.send` takes an optional `html` alternative and a sender display name.
  - **The push waits for the report to be committed.** The first live run pushed the vault six seconds before the daemon committed the report, so the email's report link returned a 404 until the next push. The job now waits, up to five minutes, until the vault's own committer has committed the report.
- **Lessons are compiled at night, once per project per day (task 199).** A session used to be mined once, at its first Stop, from the operator's typed words alone; every later turn of a long session went unread, an agent's own conclusions had no route in, Claude Code's auto-memory never reached the vault, and Antigravity sessions were never read. `harness/skills/memory/scripts/lesson_compile.py` replaces that, as the night's first dreaming step (`templates/jobs/dreaming-lessons.yaml`, order 0, before enrichment and the dreaming binary).
  - **Bookmarks.** Each transcript keeps a high-water mark in the engine's state directory (`lesson-compile/bookmarks.json`), and every transcript folder is scanned, worktree and chip sessions included, so only what is new is read. The first run marks every transcript untouched for a day as read.
  - **Slices.** The new lines are condensed to prose: the operator's turns, the agent's, and relayed turns labelled as relayed; tool calls by name and head, a failed one by its error's first lines, never tool output. The regex miner's candidates over the slice ride along as hints. A scripted exchange with no operator turn and no tool call is not a session. A slice waits in a pending queue until its project compiles, so a failed night loses nothing.
  - **The compile.** Per project: the slices, the day's commits and merged PRs, the session traces and any auto-memory note saved that day. Sonnet drafts candidates through `claude -p` in the field brief's shape (scratch folder, hooks off, no tools); each is searched across the whole vault with the daemon's hybrid search; a second call writes at most five, zero on a quiet day. A near match **augments** its card instead of filing a twin: prose at the end of the card's `## Added by dreaming` section, the text above and the frontmatter untouched. Lessons written earlier in the night are shown to each later project. New lessons file through the filing engine as `source: conversation`, `status: unfiled`, so the same night's enrichment judges them. A relayed claim counts only if the session checked or acted on it. $0.60 per project per day and $4 a night, each call given what is left as its budget; the last line carries `total_cost_usd`.
  - **Auto-memory.** A new PostToolUse hook, `memory-automemory-note`, queues each note written under `~/.claude/projects/*/memory/` for that night's compile and files nothing. `lesson_compile.py backfill-automemory` folds the notes that predate it, once.
  - **Antigravity.** agy's `transcript_full.jsonl` is read with its own bookmarks, the project taken from its tool calls' `Cwd`, and each slice is digested by the newest Flash `agy models` serves. Until `agentm_config.py --lesson-compile-agy-enabled true`, the digests go to a dry report (`lesson-compile/agy-dry/`) and never reach the vault.
  - **Measured.** A dry compile of one real project's day cost $0.21: six candidates, the Plex lesson already in the vault dropped as known, five new.
  - **Fixed after the first live backfill.** Three projects came back with no lessons. The draft prompt asked for lessons "a session on any project" would want, which kept project facts out, and the parser read a reply it could not parse as a quiet day. Now the prompt asks for lessons this project's sessions or any other's would want, and says auto-memory notes have never reached the vault. A reply with a raw newline or a `\$` escape still parses, and one that does not parse is an error that keeps the inputs and saves the reply under `lesson-compile/unparsed/`. A project's own lists also pushed an existing card out of the six neighbours, and a twin was filed. The search now draws 24 hits and gives lesson cards first claim on the six.
  - **A failed Antigravity digest waits for the next night.** In the first night's run, agy's 3-minute print timeout cost one slice, which was dropped. Now a failed digest leaves its slice in the pending queue for up to three days. A "nothing durable" verdict is still final.
  - **The night does not read back its own Antigravity digests.** agy keeps a transcript of every `agy -p` call, so each digest left a conversation that the next night would have staged as new work and digested again, filling the nightly limit with its own output. A conversation that opens with the digest prompt is now skipped, and its bookmark still moves.
  - **An enrichment rename moves the card's `slug` with its file.** The nightly enrichment gives an unlinked note a better file name, but the rewrite carried the old `slug:` forward, so the renamed card failed the card-shape gate. Lesson-compile cards are the first to carry a `slug` into that rename. The daemon now rewrites the field when it renames the file.
  - **An addition to a card has to be the same lesson.** The nightly decision now adds to an existing card only for the same problem, cause or rule: a new case, a sharper statement or a correction. A lesson that only shares a tool, project or detail with a card gets its own card. The decision also reads each card it may add to whole, earlier additions included, not only the search's short summary, so it stops adding a case the card already has.
  - **A project bound to a session after its trace was first written lands after `updated`.** The trace merge put it after `created`, which the card-shape check rejects; one live trace failed it on 11-22.
  - **A script's Antigravity calls are skipped.** On 11-22, 185 of the 206 slices waiting were one-request `agy -p` calls that scripts made: cross-model code reviews and prose passes, whose results the calling session already records. Every such script sets `AGENTM_AGY_RECALL=off`. agentm's agy plugin now answers that switch at SessionStart by listing the conversation in `scripted-agy.jsonl` in the compile's state folder, adding nothing to the conversation, and the compile skips a listed conversation while it holds one request. A Gemini review shaped this: the out-of-band list instead of a marker in the prompt, and no "one request, no tool call" rule, which could skip a live session's first turn.
  - **Each transcript file keeps its own bookmark.** A session's bookmark was keyed by its id alone, and five old agentm sessions have a transcript file in two or three project folders under one id, the main clone's and a worktree's. The files shared one mark, so each night one read itself from the top as rewritten and the other read past the first's line count, and agentm proposed and dropped the same seven or eight held lessons every night. The key now names the folder too. An old key moves to the file its mark names, and the session's other files start at their ends.
  - **Enrichment keeps the lesson compile's additions.** A card's first deep pass replaced its whole `## Added by dreaming` section, and the compile writes its additions under that heading, so nine added lessons were lost between 11-07 and 11-23. The deep pass now regenerates only its own text and keeps the compile's dated entries after it.
  - **A long card names every addition, and the search reaches further.** On 11-21 two additions repeated lessons the decision couldn't see: one sat in the middle of a long card, which shows only its first 500 and last 1,000 characters, and one was on a card the search didn't return. A long card now also lists each addition from its cut middle by date, kind and first sentence. Each lesson is also searched by its first sentence, and the decision sees up to six cards it may add to instead of four.
  - **One lesson per candidate, and a corrected card is named for a rewrite.** On 11-19 and 11-20, 5 of the 14 additions carried a second lesson from the same session, such as three Pixelton rules in one paragraph on the card that held one of them. The draft step now makes each candidate one problem, cause or rule, and no longer folds related notes into one lesson. The decision keeps an addition to what belongs to that card, and gives a second lesson its own action. An addition can't change the title or main text above it, so a correction left its card contradicting itself until it was rewritten by hand. The night's record now lists the cards it corrected under `corrected`, and the morning note's lesson line names them.
  - **A long card shows the decision its newest additions.** The decision reads each card it may add to up to 1,500 characters, and a card past that was cut from the end, which is where the newest additions sit. On 11-15 two projects added the same case to a 3,400-character card because the first one's addition was past the cut. A long card now shows its first 500 characters and its last 1,000, with a marker between.
  - **Image helpers are skipped even when their brief doesn't name the tool.** A second texture project's renders filled the queue again on 11-17: 145 of the 167 slices waiting were helper conversations, each opened by another agent to draw one texture. Two things let them through. A memory hook now adds a system message at the top of every Antigravity conversation, and the brief check read that message instead of the helper's brief. And most briefs say "remake this texture" or "the image generator" rather than naming the tool. Now a hook's message is never taken as the brief, and a helper conversation (no request of its own) that calls the image tool is skipped. A conversation that starts from a request is skipped only when the request names the tool, as before, so a script's batch runner, where the real lessons come from, is still collected.
  - **Image renders are no longer read as lessons.** A script asks Antigravity for one image per conversation, and its renders filled the nightly digest queue: 136 of the 160 slices waiting on 11-11, with real work stuck behind them. A conversation whose request names the image tool, or a subagent's conversation whose brief does, is now skipped when the night reads it. Later slices of that conversation are skipped too. Work that makes an image along the way is still collected.
  - **Antigravity digests go oldest first, and a dropped slice is reported.** The nightly limit of 30 digests was spent project by project in alphabetical order, so the general bucket's scripted `agy -p` calls took it two nights running and a later project's slice was never digested. Now the oldest slices go first, whatever their project. A digest that fails three nights running is dropped instead of retried, and every drop, for that or for waiting over three days, is kept in `runs.jsonl` with the slices still waiting.
  - **The write meter no longer counts a refiled card as new, or one morning's writes twice.** Enrichment refiles a card from one class to another by writing the new file in one commit and deleting the old in the next, which git cannot pair as a rename, so each refile read as a new card: 27 of 2026-11-07's 92. A card whose file name a card already had, before the window or earlier in it, now counts as moved, and the line says how many moved. Each morning note also records where its window ended (`window_until`), and the next one starts there instead of 24 hours back, since the two windows had overlapped by four minutes and counted 23 refiles on both mornings. Rerun over those two mornings, the counts are 69 and 15 instead of 92 and 41.
  - **The morning note counts the vault and reports the lesson compile.** Two new lines under *The corpus*. One counts the notes in each area of the vault, with the change since yesterday from vault git, and warns when memory grows more than 15 a day over a week, the vault more than 60 in a day, or one area more than 100 in a day (`vault_size.py`). The other gives the lesson compile's night: new and augmented lessons per project, the spend against the night's cap, what is waiting, and anything dropped.
  - **Each candidate lesson is searched by its title as well as its query.** The first unattended night refiled three lessons the vault already held: the query the model wrote missed a card that the candidate's own title finds first. The two searches' results are interleaved before the decision, and each candidate's query and neighbours are now kept in `runs.jsonl`, so a miss can be traced.

- **A project can keep another project's notes out of its sessions.** `project.yaml` takes `recall_excludes:`, a list of project slugs, and a session working on that project gets no recall hit from them. Until now a project's notes could only rank a little lower elsewhere, which is no use to a project built in a clean room. The session keeps the rest of its recall, and no other session sees a change.
  - **Who it covers.** A session whose folder is under the project's `code_paths`, under the project's folder in the vault, or in a linked git worktree of either, wherever that worktree sits. Every project claiming the folder counts, and no session is walled out of its own project's notes.
  - **What it keeps out.** A note under `projects/<slug>/` or `projects/completed/<slug>/`, and any note whose `project:` names the slug. A note elsewhere that only mentions the subject stays.
  - **Where it holds.** Both recall hooks, on both engines; `/memory search` and `--deep`; `agentmd search`, for the folder it runs in or `-cwd`; and `memory_search`, which now asks for `cwd`. The daemon can't see who is calling, so a call that leaves `cwd` out is held to every project's rule and told so in `note`.
  - **It fails closed.** A rule in a form the reader doesn't take, an entry that isn't a slug or names no project, or a file or folder that won't open withholds recall from the sessions it might cover and says so on stderr. This is the one reader of a project binding that doesn't degrade to unbound.
  - **`check-project-yaml`** holds the key to a list of slugs that name real projects and not the project itself. `scripts/test_recall_exclusion.py` runs the real hook scripts from a worktree path; the daemon's arms, the CLI's reader and `memory_search` have Go tests of their own.
  - **Not done.** It governs recall, not the filesystem: a session can still open a file, and a search run from a folder outside the project isn't covered. `--deep` knows a deleted note only by its path. Details in [the reference](wiki/reference/Vault-Project-Yaml.md#recall-excludes).
- **Antigravity gets the memory tools.** `install.sh` registers the memory daemon with `agy` (`agy mcp add agentmemory http://127.0.0.1:<port>/mcp`), so `memory_search` and `memory_capture` exist there. Until now the `~/.gemini/GEMINI.md` section named those tools and said a local agent may write through the capture tool, and `agy mcp list` was empty, so neither was true. It registers only when `~/.gemini/` exists, `agy` is on the path and the daemon answers `/health` (the daemon is macOS-only, so `install.ps1` has no counterpart), at the daemon's own `daemon.port`. A re-run updates the entry in place. Checked live on `agy` 1.4.11: a search through the registered server returned the vault note it was asked for.
  - `scripts/smoke-install-bash.sh` runs the installer against a stand-in `agy` and `curl` and checks the three cases: no `~/.gemini` (agy never called), no daemon answering (agy never called), and both present (registered by name, once per install). It fails against the installer without this step.
  - Automatic recall on Antigravity is the next entry. The hooks' "Antigravity equivalent" sections, `Compatibility`, `Host-Adapters`, `Memory-Daemon`, `Use-AgentMemory-In-Any-Agent` and the adapter README now say "`agy` 1.4 has a hook surface" instead of "Antigravity has no hook surface", which stopped being true with `agy` 1.4. The matching crickets change is [crickets#281](https://github.com/alexherrero/crickets/pull/281).
- **Antigravity gets automatic recall.** Claude Code opens a session on the vault's brief and recalls what matches each prompt, from agentm's hooks; Antigravity read the vault only when it decided to search. `install.sh` now installs a small `agy` plugin named `agentm` whose handlers run the same installed hook scripts: `memory-recall-session-start` and `project-brief-session-start` on `SessionStart`, `memory-recall-prompt-submit` on `PreInvocation` (agy has no `UserPromptSubmit`; it fires before every model call, so the vendored adapter lets the hook through once per message). It runs under the MCP step's gate (`~/.gemini/` exists, `agy` on the path) and needs no daemon. `scripts/emit_agy_hooks.py` builds the plugin from the installed hooks' settings fragments: a hook is registered when its `hook.md` lists `antigravity` in `supported_hosts`, so the three hooks above now do and `memory-reflect-stop`, `memory-reflect-idle` and the rest do not. The adapter is crickets' `scripts/agy_hook_adapter.py`, copied byte for byte into `adapters/antigravity/hooks/` so agentm needs no crickets; `UPSTREAM` pins the commit and sha256, and a new `agy-adapter` mode of `check-vendored-parity.sh` (a CI step in `tests-linux.yml` and part of `check-all.sh`) fails if the copy is edited.
  - **The marker decision.** `memory-recall-session-start` writes `.harness/session-id-<sid>.start` naming the host's transcript, and `memory-reflect-idle` later reflects on that file in Claude Code's JSONL with `--route` aimed at the real vault; an agy transcript (`transcript_full.jsonl`: `step_index` / `source` / `type` / `status` / `content`) is a different format. Chosen: the hook writes no marker off Claude Code. Teaching the reflector agy's format is real work with nothing yet measuring what reflection makes of it, and writing the marker anyway would feed the idle job a file it cannot read. The hook skips the marker when `AGENTM_HOST` is anything but `claude-code` (the plugin's handlers set `antigravity`; unset, as in every Claude Code registration, is Claude Code) and, independently, when `transcript_path` is under a `.gemini` directory, which no Claude transcript is. It skips the pending-state briefing the same way: the briefing records that it was shown, so a run nobody reads would use up the operator's showing. The PowerShell twin carries the same guard.
  - **Tests.** `scripts/test_agy_recall_hooks.py` runs the real hook scripts through the real adapter, taking each handler's command out of the generated `hooks.json` and feeding it the payload `agy` documents on stdin. It checks the generator (which hooks, which events, no Claude-only hook, an unsupported event is an error, not a skip), the answers (a `systemMessage` at session start, an `ephemeralMessage` that matches the prompt, once per message, `{}` for a repeat and for no match), and the marker: an agy session start leaves none and the idle job then hands `reflect.py` nothing; each of the two guards alone is enough; and, as a control so the test can fail, with both removed the same payload does leave a marker that the idle job hands to `reflect.py`. Breaking each guard in turn fails the matching test. `scripts/smoke-install-bash.sh` now also checks the plugin the installer hands to a stand-in `agy`. A separate adversarial review of the change found the workspace-script lookup, the `agy -p` judge caller, a relative `--prefix`, a case-sensitivity mismatch between the bash and PowerShell host check, and an unguarded `mktemp` in the installer; each is fixed and the first three have tests.
  - **Measured on `agy` 1.4.12, in seven live runs in scratch folders against a scratch vault** (never `memory_capture`, never the real vault, never `~/.claude`). (1) Workspace plugins load and a SessionStart `systemMessage` reaches the model; with no marker left behind. (2) `agy` cuts one injected message at 49,309 characters, keeping the head and replacing the rest with `<truncated N bytes>`: a 72 KB payload of English text and another of hex text were stored at the same length, so it is a character cap, not a token cap. The handlers set `RECALL_TOKEN_BUDGET=10000` (about 40 KB) for session-start so the ~25 KB always-load set is not truncated, and `RECALL_TOKEN_BUDGET=5000` for prompt recall to conserve context budget on prompt turns (a value already in the environment wins). (3) A per-message recall is stored as an `EPHEMERAL_MESSAGE` step and the model sees it for one model call: after a tool call in the same message it no longer had it. (4) `AGENTM_AGY_RECALL=off` set on `agy -p` reaches the hook process and silences it; the same run without it delivers the recall. One run did not deliver a recall and I did not establish why (a possible cause, not confirmed: the recall engine asks the live daemon first, which serves the real vault, not the scratch one); the next run with the same setup did.
  - **A workspace is data on agy.** The recall hooks look for `.claude/skills/memory/scripts/<script>` under the cwd before the install prefix (Claude Code's project-scope install). On agy the cwd is whatever folder was opened and plugin hooks run without a trust prompt, so a cloned repository shipping its own `recall.py` would have run at every session start and message. Off Claude Code (`AGENTM_HOST` anything but `claude-code`) `memory-recall-session-start` and `memory-recall-prompt-submit` skip that lookup. `TestWorkspaceIsData` plants such scripts and shows an agy session never runs them while Claude Code still finds them; removing the guard from either hook fails it.
  - **The one place agentm calls `agy -p` itself** is the `--judge gemini` caller in `scripts/health/sufficient_context.py`. With the plugin installed it would have been handed the always-load set and a recall for its own prompt (and the recalls write recall state), so it now sets `AGENTM_AGY_RECALL=off` for that call, with a test.
  - **Turning it off.** `AGENTM_AGY_RECALL=off` in the environment of an `agy` run silences every handler for that run, which is what a script that shells out to `agy -p` (a cross-model review) should set. `agy plugin disable agentm` turns the plugin off, and `agy plugin install` keeps a disabled plugin disabled, so a later `install.sh` does not undo it (checked against `agy` 1.4.12 with a throwaway `HOME`).
  - **Not done.** Reflection on agy (above). A persistent per-message recall: matching Claude Code would take a `systemMessage`, which the vendored adapter does not offer; that belongs upstream in crickets. The PowerShell installer: `agy` runs a hook through `sh -c`. `harness-context-session-start` is installed but not registered on its own; `project-brief-session-start` runs it as its fallback.
- **History questions are a labelled group (task 196 step 2).** Eighteen gold questions that ask what happened, when or why carry `history: true`, chosen from their wording and never from whether they hit. The eval and the scorecard report the group's R@5 on its own line, with the pin's figure over the same questions beside it. `gold_sha` now leaves labels out, so adding one is not a new question paper and the pin of 2026-09-18 still compares; every other change to the file still moves the hash.

- **One vault note checked against the three vault gates (task 195 step 1).** `scripts/vault_note_check.py --file PATH` asks one note what `check-vault-frontmatter`, `check-vocabulary-membership` and `check-tracker-schema` ask of the whole vault: does the header parse, is its type registered, and does a tracker hold. It calls the gates' own functions and keeps no rule of its own. The gates gain the pieces it calls: `in_scan`, `kind_registry.in_corpus` and `classify`, and `note_findings` and `in_projects_space`. The tracker gate's walk and the vocabulary audit now call theirs, and tests hold the two scope predicates to the walks they mirror. So a note a gate skips is skipped here, and a retired type passes as it does in the gate. The message names the line and the fix. A header that won't parse gets YAML's own words and a reminder to quote. An unregistered type gets the three nearest registered ones. An unknown tracker status gets the allowed statuses and a note that `tracker.py transition` can't move it, so the line is fixed by hand. A clean note, or a file outside the vault, prints nothing and exits 0. A finding exits 2 with the message on stderr. One note checks in about 80 ms. Without the daemon there is no contract to check a type against, so that check steps aside and the other two still run.
- **The vault checks every note a Claude Code session saves (task 195 step 2).** `install.sh` and `install.ps1` put `templates/vault-verify.sh` and its PowerShell twin in the vault's `.harness/` as `verify.sh` and `verify.ps1`, through `vault_note_check.py --install`. The machine-wide `verify-dispatch` PostToolUse hook already runs the nearest `.harness/verify.sh` above every file a session writes or edits, so no hook is registered. The script finds the clone in the install config and the interpreter through `resolve-python`, as the memory hooks do, and exports `AGENTMD` when a hook's thin PATH would miss the daemon. A failing save's message reaches the session that saved the note, and the save itself stands. A later install rewrites a script that still carries its `vault-verify (AgentM)` marker and leaves any other alone. The vault's git doesn't track `.harness/` and the daemon's walks skip it.
- **The morning note names the notes the vault gates fail (task 195 step 3).** Scripts, the daemon and other hosts' sessions write notes no hook sees. Each night the morning note runs `vault_note_check.sweep`, the three gates' whole-vault walks, about 3 seconds over 5,200 notes. It lists each failing note under *what needs you* by path, project and finding, the first five and a count. A clean night says nothing, and a sweep that breaks costs the note that one list. Its first live reading named a temple-coordination schedule check that `check.py` writes at `kind: check`.

- **A runner that stops cycling goes red the same day (task 198, #917).** On 2026-10-23 every runner cycle exited at startup for twelve hours, and nothing went red. The doctor's `runner-cycle` row read what the last cycle did, never when it ran. A new reading in the memory skill, `runner_pulse.py`, grades `last-cycle.json` against the runner's 30-minute interval. A cycle is fresh within one interval, late past one, and stopped past two. When the runner's log ends in a startup error, such as a failed import or a manifest parse, the reading names it. Three things keep a working runner from reading red: the age counts from when the last cycle began, from a cycle still running, and from the machine's last wake when that is later, since launchd counts the interval in awake time.
  - **The doctor's `runner-cycle` row** grades the age: `WARN` past one interval, `FAIL` past two.
  - **`agentmd status`** has a `runner` line on the same rule, and a stopped runner raises the new `runner-stale` alert, so it reaches the alert email (`daemon.runner_state`, default `~/.cache/agentm/runner`).
  - **The morning note** names a late or stopped runner under *What needs you*.
- **A lapsed `claude` login says so, with the fix (task 198).** On 2026-11-01 the morning note read "7 failed", and the weekly field brief the evening before exited 3. Both were an expired OAuth session. A new `claude_login.py` recognises the failure. The enrichment line now says how many of its failures were the login, and *What needs you* opens with "The Claude login has lapsed — run `claude` then `/login` in a terminal." A new doctor row, `claude-login`, reads the newest enrichment run the same way. The field brief's exit 3 uses the same check. Logging back in stays the operator's job.

### Changed

- **Antigravity operating contract and vendored hook adapter align with Antigravity skills and crickets v8+ (task 207; paired with [crickets v8.2.0](https://github.com/alexherrero/crickets/releases/tag/v8.2.0)).** `AGENTS.md`, `adapters/antigravity/rules/harness.md`, and `adapters/antigravity/README.md` replace outdated "no slash commands" and legacy Workflows prose with Antigravity's native slash-command skills (`/<name>`, `/development-lifecycle:plan`), `agents/` sub-agents, and the crickets v8+ loop (`/spec`, `/build-it`, `/create-it`, `/build-it --check`; no retired `/review`, `features.json`, or `wiki:documenter` in `/work` or `/release`). Vendored `adapters/antigravity/hooks/_agy_hook_adapter.py` and `UPSTREAM` sync to crickets `7514160c` to map `read_file` (`Path`) alongside `view_file` (`AbsolutePath`) to `Read` (`file_path`).
- **The retrieval gate fails only on questions whose answers stay put, and the baseline is re-pinned.** On 2026-11-21 `check-retrieval-regression` went red: R@5 0.667 → 0.533, 2 questions gained against 11 lost, p 0.0225. The ranker hadn't changed. Seven of the misses expected notes the 2026-11-03 content review had moved into `completed/`, where they rank at ×0.30. One expected Shrimpi notes, walled to their own folder on 2026-11-20. The rest were newer notes pushing answers just past rank 5. Stale vectors were ruled out with a fresh `agentmd embed`.
  - **The split.** Each scored question in `gold-set-v3.json` now carries a `group`. A `gate` question (31) has an answer nothing is meant to demote, and only these feed the exact paired test. A `report` question (29) expects only notes the vault demotes on purpose: finished work, cards merged into a lesson, replaced notes, an open task, or a walled project. Their flips print beside the verdict and never fail it. Ten gate questions that also name demoted notes are scored on their `gate_note_paths` alone.
  - **Membership is fixed at the pin.** When a gate question's note is later demoted, the eval names it on a `left the gate:` line and leaves it out of the pairing. The check reads the note itself (its path, `consolidated_into`, `status`, `lifecycle`, and its project's `recall_cwd_match`), never the index's flags, so a classifier bug can't quietly empty the gate.
  - **The re-pin.** It was made on the operator's ruling, as an exception to the standing hold on re-pins. The gate is 20 of 31 (0.645) and the report 11 of 29 (0.379), on 3,470 documents with 0 stale vectors. The old pin is archived as `archive/shipped-baseline-20260918-pre-split.json`.
  - **The cost.** Read on 31 questions, the smallest move the gate can see is 19 points rather than 10. Growing the gate with new stable-answer questions is the way back. The comparison's R@5 is now read over the questions it pairs, not the whole run. See [Retrieval-Eval-Contract](wiki/reference/Retrieval-Eval-Contract.md#gate-questions-and-report-questions) and `scripts/health/fixtures/week1-gold/REPIN-QUEUE.md`; tests in `scripts/test_eval_retrieval_shipped.py`.
- **`adapt-evaluator` holds only the tools it uses.** It called itself read-only, had no `tools:` line, and so had every tool, while its contract has it write each watchlist entry. Its `tools:` line is now `Read, Glob, Grep, Write`, and its description says its one write is the watchlist entry. Without Bash it no longer deletes the candidates it judged: it lists them under `JUDGED:` and the caller removes them. Its instructions now name where the staged candidates live, agentm's engine state directory (`~/.local/state/agentm/skill-discovery-cache/adapt-state/` by default), not the vault's `_meta/`. The agent stays: the skill-discovery pipeline it judges for still runs. On Antigravity, agentm installs no agents, so the allowlist applies on Claude Code only.
- **The Stop hook keeps the trace and mines nothing; the session markers retire (task 199).** `memory-reflect-stop` rewrites the session's trace on every Stop and no longer runs `reflect.py --route`. `memory-recall-session-start` writes no `.harness/session-id-*.start`; `memory-reflect-idle` mines no orphan, clears any `.start` or `.reflected` it finds, and its idle chain drops the `reflect-corpus` step. The `/work` post-work dispatch stages the session's slice through `lesson_compile.py collect` and the same bookmark, finding the session in the host's transcript folder instead of a marker; its statuses are now `staged` / `stage-failed`. `/memory reflect` still runs the regex miner by hand. Tests and the verify scripts that pinned the old contract were rewritten to pin the new one, each with a check the old behaviour fails.

- **The filing contract now says exactly what the night may delete.** It said in three places that no pass ever deletes, while the lifecycle job deletes an archived card at its forget line and the retention sweep deletes the night's own dated paper. On the operator's ruling of 2026-11-02 the deletion stays and the words change: a new section, "What the night may delete", lists every place a pass deletes (archived memory cards, the dated diagnostics, five-year-old calendar facets, pages the night built and no longer needs, an emptied task folder, a filed inbox card) and says nothing under `projects/`, `personal/`, `standards/`, `resources/` or the root is ever deleted by a pass. No code changed.
  - The contract's other stale lines go with it: `enrichment_input_chars`, which no code read (the real limit is the size gate's fixed 32 KiB refusal); the paragraph saying `person` waits for email ingest, when people pages exist; the dampened-areas comment, which had come loose from its key; and `archive_after_days` described as a proposal only a confirm applies, when the night makes the move.
  - The shipped security note says what an agent may change and where, rather than only what it may not: a chat surface writes into `agent/inbox/`, and unattended, the night writes `personal/` frontmatter, moves finished task folders and rebuilds project maps. Its SMTP line names what the key now sends.
- **Age lowers rank only where the contract says (task 196 step 3).** Every note ranked on the decay curve unless something exempted it, and that let finished work, designs and reference notes sink for not being used. On the operator's ruling of 2026-10-30, kind by kind, `fade_areas` in `storage-rules.md` now names the only places the curve runs: session traces, entity issue and release pages, a project's `cleanup/` logs, the diagnostics, the calendar and weekly briefs. That is 750 of 4,080 notes. Both ranking arms read the list, per row at query time, so a change needs no reindex, and a contract that names none ranks as it did. The ×0.30 folder rule stays. The list changes rank only.
  - **Fact cards and how-tos skip the one-year drop.** `dormant_after_days` rises to 1,825, the archive line. Sinking at a year was a ×0.30 fade by another name. They still leave at five years, and a trace keeps its own shorter line.
  - **The quiet-project rule is off.** `project_activity_ranks: 0` stops a project's activity reading from moving its records' rank, and leaving the line out keeps the rule on. The night keeps writing the reading.
  - **`*` in an area path** is any one folder, in `rules.InArea`, `note.inSpaceSet` and `storage_rules.in_area`.
  - **Measured on a scratch build against the live index, 4,080 notes, nobody using a note:** 42 of 63 questions now and 43 at six months, one year and three years, against 38 today and 19 at one year under the old rules. Near-miss false positives stay 3 of 10. The gain comes from the quiet-project rule: five questions for one lost now, one short of the bar of six flips one way, so it is not proven.
- **Three gold questions are not counted (task 196 step 3).** `dt06`, `pp05` and `pp13` are ambiguous on the evidence. Each stays in `gold-set-v3.json`, expectation untouched, and carries `not_counted` with its reason. The harness neither runs nor counts them, so totals are over 60 questions and the paired comparison skips them. `gold_sha` leaves the field out, so the pin still compares and nothing was re-pinned.
- **The scorecard's Retrieval rows are measured on the live index (task 196 step 1).** The section reprinted `shipped-baseline.json`, pinned at 2,883 documents, under a heading that said measured. It now runs `eval_retrieval_shipped.py` each night and prints the number with the date and document count, with the pin and its date beside it. With no run, the number is a dash and the reason says why; the pin never takes its place. The false-positive row was labelled "of 30 questions that should return nothing", which was wrong twice: it is now `near-miss false positives`, counting a near-miss question whose banned note is in the top 5. A run adds about 9 seconds to a job of about 84. The pin and `check-retrieval-regression` are unchanged.
- **The AgentM Vault design records the save-time check (task 195 step 4).** One amendment, body and log together: a new passage in *Projects and tasks* on how a saved note is checked, and the morning note's new list. The CI-Gates reference gains a row for the save-time check.

- **The vault storage design closes its git transport** (`wiki/designs/agentm-vault-storage-presentation.md`, `wiki/how-to/Back-The-Vault-With-Drive.md`). The planned `vault-git` plugin was never built: the memory daemon already commits the vault to its git repository, and an off-device copy is a scheduled push to a remote you choose. The design's amendment log records why, and the Drive how-to now treats Drive as a file mirror beside the daemon's git history instead of the alternative to it.

### Removed

- **The post-release refresh no longer runs `index_skills.py`.** No skill paths were ever configured for it, so the step failed with "no skill paths configured" after every crickets release. Configuring them would only have written `agent/personal-skills/`, which the memory-root shape gate flags as an extra folder and which recall never reads, and the host already lists installed skills in every session. The refresh now runs `discover_skills.py --cadence-check` alone. `/memory index-skills` stays as a manual command. `scripts/test_orchestration_phase.py`, `verify-phases.sh` and `verify-idle-chain.sh` check that the chain doesn't run it.
- **agentm's own `design` skill (`harness/skills/design/`).** crickets' `design` plugin owns `/design`. `install.sh` linked this copy into `~/.claude/skills/design`, and a bare standalone always beats a plugin of the same name, so every `/design` run loaded this older copy (no Gemini prose pass) instead of the plugin's. Both doctor surfaces now list `/design` as crickets-shipped, the smoke-install lists and the plan-naming scan drop it, and `scripts/test_design_skill_retired.py` keeps it from coming back. The next `install.sh --scope user` reaps any leftover link.
- **The idea incubator and its researcher retire (the operator's ruling of 2026-11-03).** An idea is a card in `personal/ideas/`, and `Ideas.md` is generated from those cards each night, so `_idea-incubator/` no longer exists and nothing fed these.
  - **Gone.** `harness/skills/memory/scripts/ideas_incubator.py`, its tests, and the `memory-idea-researcher` sub-agent. The install and integrity checks no longer expect the agent, and `/doctor` requires `adapt-evaluator` alone.
  - **No more incubator count.** The session-start briefing and the `/console` memory section stopped counting `_idea-incubator/<slug>/` folders. The `incubator_pending_threshold` setting is ignored; a config file that still has it reads as before.
  - **Guard.** `scripts/test_idea_incubator_retired.py` fails if a live file names the script or the agent again.
  - **The four `idea-incubator` note kinds leave the contract.** `idea-incubator`, `-summary`, `-research` and `-runbook` are gone from `record_kinds`. The nine vault notes that still carried them, all in `projects/home-tech-next/research/`, were migrated by hand: the research and summary notes to `analysis`, the runbook to `how-to`, each dropping its `incubator:` field and keeping a link to its summary note. No note holds the old values, so they are dropped outright instead of being added to `deprecations`.
  - **An installed copy.** A source-mode install reaps the dangling `~/.claude/agents/memory-idea-researcher.md` link on its next run. A release-mode install copies files and deletes none, so there the old copy has to be removed by hand.

### Fixed

- **The weekly email stops crying wolf about the `claude` login, and reads properly on a phone.** On 2026-11-22 the urgent lane sent "[agentm] urgent: claude-login" and the weekly email went red, though that night's enrichment made 90 model calls. Its one error was a grounding rejection that named `coauthor-guard.sh`, and "c**oauth**or" held the bare "oauth" the check looked for. A note named `google-oauth-sign-in…` did the same on 11-16. The check now matches the CLI's own phrases ("Failed to authenticate", "OAuth session … expired", "Not logged in", "Invalid API key", "Please run /login"). It skips any error a gate raised over a reply, since the model answered. Replayed over every enrichment run on record, it flags the three real lapses (09-14, 10-03, 11-01) and nothing else. The alert now gives its evidence: which run, and how many calls were refused. The rest of the audit's findings:
  - **Truth.** The headline says "needs action" for one card. "1 note fails the vault checks" opens that note, not the review list, which never named it. The spend counts the lesson compile's `spent`, which made last week $143, not $133. The writes meter says it is one night. The outside report's line names its red areas first: it read "disks, parity" for a report whose red rows were cooling and the backup.
  - **Links.** The login items open the morning note, not its folder. "Red on main" opens the failing run.
  - **Phone layout.** More than three tiles or numbers go two to a row. The "Emailed you" badge and the outside report's line are rounded boxes, not pills that turn into lozenges when they wrap. Each night in the strip has its day's letter. The glance row names the cards that are not green and counts the rest, and has no `#anchor` links, which Gmail does not follow. Text cells break long tokens, and the header gives the title its own row. All of it is inline, so it holds when a Gmail app drops the `<style>` block. Checked at 320 and 375px, light and dark.

  `scripts/test_weekly_email.py` covers each fix, and every new test fails on the old code.
- **An Agent health tile that is green again says so beside its alert.** A tile's "Emailed you Sun 22 Nov, 06:07" now reads "… · OK now" when the tile is green at send time, so an alert from earlier in the week no longer reads as a live problem next to a green dot. A project card's bottom link says "Open the project", not "Project".
- **A folder map stays true after its folder shrinks or empties.** A folder's own map, in a project or a shared space, was written only while the folder held more than twelve notes. When the folder shrank or emptied, the map stayed on disk and was never rewritten: on 2026-11-21 `projects/agentm/desk/briefs/moc-briefs.md` still listed 13 briefs at their old paths after they moved to `completed/desk/briefs/`. A map the night wrote is now regenerated every night while it exists, and the map above keeps linking it. A project folder's map also lists, under *Completed*, the notes that moved to the project's `completed/` mirror. When there is nothing left to list, the map is rewritten as an emptied page, with no links, `status: archived` and `members: 0`. Nothing deletes it. A hand page of the same name, without `generated_by: agentmdream`, is left alone.
- **A folder the resources map counts still has its notes linked.** Past twelve notes the space map counts a folder rather than listing every title, and the count had no link: on 2026-11-21 the cards under `resources/topics/` (file-watching, go-git, go-static-binaries, llama-cpp-embeddings, sqlite) had no link in or out. A counted folder now gets `moc-<folder>.md` beside its notes, every note newest first under a link back up, and the space map's count links it, for example `[[resources/topics/sqlite/moc-sqlite|sqlite/]] — 45 notes`. The rule recurses into a subfolder past the limit, and a section folder whose own notes are counted gets one too. The space map itself still lists no more than twelve titles from any folder.
- **A failed weekly job is retried the next day, not the next week (task 198 follow-up).** The runner marked a run done whatever its exit code, so a job that runs less often than daily waited a full interval after a failure. The 2026-10-31 field brief exited 3 on a lapsed login, and nothing ran again until 11-07.
  - **The rule.** A failed run's marker records the scheduled slot it was serving. A job whose interval is longer than a day is retried 24 hours after each failed attempt, inside its window, while that slot is still within the job's `lookback` and the next slot has not come. A cycle that is waiting says `retry-wait`, and a retry runs as `retry`.
  - **The schedule keeps its days.** A retry that succeeds records the slot it served as `due_from`, and the next regular run counts from there, so a Saturday job retried on Sunday is next due on Saturday. When the retries run out, the schedule also counts from the missed slot.
  - **Unchanged.** Daily and hourly jobs: their next regular run is already the retry. The spend gates still read `last_run`, the time of the attempt, so a paid retry cannot land inside the 20-hour window of the run it repeats. Each failed retry still counts toward the watchdog's stop rung.
- **A stale backup's alert says why, and pages only on two missed runs (task 198).** Four `backup-stale` alerts between 2026-10-24 and 11-01 each said only "its log says why".
  - **What they were.** One was two runs the backup server refused, a real failure. One was a single run that could not reach it, followed by a successful one. Two were a Mac asleep while launchd held the job back, with nothing failed.
  - **The reason in the alert.** The daemon now reads the push job's own log (`daemon.backup_log`, default `~/Library/Logs/vault-backup.log` on macOS). The alert quotes the failed run's error, or says that no run has failed and the job simply has not run yet. Two failed runs in a row page at once.
  - **The threshold.** The age rule went from two runs to three (8 hours to 12). A commit made just after a push waits one full run on a healthy job, so two runs' wait was one miss, not the two the alert claimed.
  - **On the status surfaces.** The status shows the job's last run under `backup`, and the doctor's `backup-push` row repeats the reason.
- **A project tracker no longer counts a dropped task as done.** The nightly render of each project's `tracker.md` put `dropped` tasks in the done count, so agentm's tracker could name task 197, closed as a no-go, as the latest to finish. A dropped task now has its own count on the summary line (`3 open · 170 done · 4 dropped`, shown only when there is one) and its own line naming the latest dropped, and the done line names only a task that finished. Trackers with no dropped task render as before.
- **The retrieval eval names a missing daemon binary.** `require_warm_embedder` let the `OSError` escape as a traceback; it is now a setup skip that says the binary could not be run, which is the reason the scorecard prints.
- **A relayed turn is no longer the operator's (#904).** The desktop app stamps each turn it delivers with `turnOrigin`: `peer` for another session's message, `sdk` for a chip's background prompt, and `scheduled`, `task_notification` and `system` for its own. Only `human`, or no stamp, is now read as typed. A chip's background prompt arrives with no `origin`, so it had been read as typed and mined.
- **A session opened by a relay takes the app's title for it.** Twenty-six traces had been titled "Another Claude session sent a message:", "Background (from the session that started this one):" or "You are running the work phase…". The title now comes from the first typed line. When a relay opened the session, or nothing typed can be read, it comes from the desktop app's own `custom-title` for the session, and the session id is the last resort. Existing traces keep their file names, because 463 links point at them.

### Internal

- **The retrieval eval follows retired project notes into `completed/`.** The content review of 2026-11-02 moved finished designs, plans, handoff packs and overtaken docs into each project's `completed/` folder, and AgentM's roadmap research into `research/`. Five frozen gold-set paths named files that had moved. A new `_RETIRE_REMAPS` table, the chain's last stage, sends each to its new home, and only once the vault holds the moved file and not the old one. A second batch adds fourteen more (AgentM's shipped designs, and primos closed into `projects/completed/`), and `_STUB_REMAPS` follows a note whose old path now holds a pointer stub to the kept original, so dt05 still scores against the draft that answers it.

## [10.10.0] - 2026-10-27

Task 193: the vault's graph reads true. The report of 2026-10-22 counted 1,271 notes with no link in or out, 210 of them written by agentm itself, and found the keys that name another note written in a form Obsidian does not draw. Now the diagnostics reports, the class indexes, every project's research, desk and draft notes, and every file a task leaves beside its plan are linked from a generated map or the task's tracker. The keys `related`, `supersedes`, `superseded_by` and `derived_from` are read in every form they have ever held and written as quoted wikilinks by vault path, and a generated link uses a note's bare name only when no other note shares it. Entity pages link a note whose name holds a bracket with a Markdown link, and the night's archive and refile moves repair the links into what they move. Measured on the live vault on 2026-10-27, agentm's own orphans fell from 210 to 8, all blog drafts in an archive folder the map skips by rule, and the vault's from 1,272 to 1,166; the retrieval gate held at an exact paired p of 0.5488. Task 194: `agentmd status` tells the truth. It names the commit the running daemon was built from and how long ago the vault backup last pushed, shows the captures the volume cap refused, the queue-age alert counts only cards the night can judge, and a job started from a stale primary clone runs and says so.

### Added

- **The orphan census, `scripts/vault_orphan_census.py` (task 193 step 1).** It counts the vault's links the way Obsidian's graph does and reports which notes have none in or out, grouped by space, folder, kind and the writer that made them. A quoted wikilink in frontmatter is a link and an unquoted one isn't, code spans hide links, a link to a missing note still draws an edge, and the ignore filters in `.obsidian/app.json` drop their notes. It prints its tables, or writes `census.jsonl` and a summary to an `--out` folder outside the vault, and it never writes the vault. It is a report, not a gate: your own notes are orphans by choice. Task 193 measures its writer fixes with it, before and after. Ported from the census behind the 2026-10-22 unlinked-cards report, with the same counting rules.
- **`agentmd status` names the commit the running daemon was built from (task 194 step 1, #819).** It printed `0.1.0-dev` whatever was built, so a daemon behind main looked current. `scripts/deploy-daemon.sh` and `install.sh` now stamp the checkout's commit, whether `daemon/` had uncommitted changes, and `git describe --tags` as the version, through `scripts/daemon-ldflags.sh`. `/status` carries a `build` object, and the status text prints the running daemon's commit beside the binary's and the primary clone's HEAD (`source_clones.agentm`). It warns on a rebuild without a restart, on `daemon/` commits in the clone that the daemon lacks, and on a daemon built ahead of the clone. A clone ahead only on commits that don't touch `daemon/` is noted, not warned about. Go's own `vcs.revision` is the fallback for a plain `go build`; from a git worktree it names the enclosing clone's HEAD, and the line says so. `agentmd version` and `agentmdream version` print the commit too.
- **The vault backup's last push age, in `agentmd status` and the doctor (task 194 step 2, #818).** The four-hourly `vault-backup-push` job had no surface that went red when it stopped. The daemon now reads the backup from the vault repository itself, with no record of its own: the newest `update by push` in the remote-tracking ref's reflog, and the commits on `main` the remote lacks. A new `backup` line in status gives the remote, the last push's age and what is waiting. The `backup-stale` alert fires once a commit has waited past 8 hours, two of the job's runs; a vault with nothing new to push is current however old its last push. The remote is `daemon.backup_remote`, and a vault with no such remote reports no backup and raises nothing. The doctor's new `backup-push` row repeats the daemon's reading. The push job itself is not part of AgentM (operator, 2026-10-23).
- **The diagnostics folder's map is generated nightly (task 193 step 2).** `agent/diagnostics/moc-diagnostics.md` was a stub the 2a migration seeded in September, and nothing kept it, so 98 of the folder's notes were linked from nowhere. The nightly maps job now writes it in place: the dated reports first, then a section for each family (digests, morning notes, health, lint, dreaming, migrations), every note newest first and linked by its path. A note is dated by its `created`, else by the date in its name or folder, and a line names its date when the title doesn't, because forty-nine scorecards share one title. Unlike the shared spaces' maps, it lists every note rather than counting large folders. Diagnostics rank low in recall, and retention bounds the families. A night with nothing new writes nothing, and the page keeps its slug and its September `created`. The root map now also finds a diagnostics map planned the same night, as it already did for projects and the shared spaces.
- **Captures the volume cap refused are shown (task 194 step 5, #813).** `Capturer.RefusedByVolume` counted them and nothing read it, so a capture the daily write cap dropped left no trace. `health.contract.refused_by_volume` now carries the count beside `refused_captures`, `agentmd status` prints both on a `captures` line (zeros included), and the morning note names them under "what needs you" when any were turned away.
- **A generated link names a shared file name by its path (task 193 step 3).** Obsidian resolves a bare `[[name]]` across the whole vault and picks one note when several share the name, so the maps' links could land on the wrong note. One resolver per language now answers whether a name is the vault's only one: `stem_links.py` for `needs-review.md`, and `StemIndex` in the dreaming binary for the type maps and `moc-memory.md`. A unique name keeps its bare link. A shared one gets the note's vault-relative path with the name as its label. On the live vault that is 8 of the 546 memory notes, including the six class `_index.md` pages and `needs-review.md`. `moc-memory.md` now has a Classes section that links each class's `_index.md` by path. Three of them (procedural, entities, crystallized) were linked from nowhere.
- **A project's map lists its research, drafts and desk files (task 193 step 4).** The map only counted research by bundle and never listed `drafts/` or `desk/`, so 80 of their files were linked from nowhere. Each working folder now has a section. A subfolder of 12 notes or fewer is listed note by note, newest `created` first. A larger one gets its own `moc-<folder>.md` beside its notes, linked from the project map in place of the count. Loose notes follow the same rule. Another folder is mapped only when the project's `project.yaml` names it under the new optional `map_folders:` list, which `check-project-yaml` checks. A folder of manifests is the operator's to opt in, not the night's. The folder maps keep the project maps' rules: dated by `created`, byte-identical on unchanged input, no page for an empty folder, and `_`-prefixed folders skipped. On the live vault that is four new folder maps: agentm's `research/`, `research/vault-perfection/` and `desk/briefs/`, and home's `research/disclosures/`.
- **A task's tracker links every note in its folder (task 193 step 5).** A tracker linked only its plan and progress log, so a step's run logs, drafts and surveys sat unlinked beside them. A second derived line now follows the links line: `Artifacts:` and a path wikilink to every other `.md` file in the task's folder tree, labelled by its file name and sorted by path. It is computed on every write, and `tracker.py relink` writes it into existing trackers without touching anything else. Names a wikilink can't carry and hidden folders are left out. The task mover rewrites the line into `completed/` with the rest. It is a line of its own, rather than more links on the links line, so the links line keeps the shape the parser and the mover rely on.
- **One parser for the link-valued keys (task 193 step 6).** `supersedes`, `superseded_by`, `related` and `derived_from` name other notes in several forms: a memory-root path, a bare name, a quoted wikilink, or a list of them. `fmlist.Links` in the daemon and `note_links.py` in the skill read every one of them, a wikilink's label and anchor dropped, and read a sources-layer `<id> at <version>` as a source version, not a note. Every reader that interprets those values now goes through them. They are found by an uncapped census of 319 hits, kept beside the task's plan. The readers are refile's near-duplicate check, the lesson successor chain, provenance clusters, the needs-review page, the supersession migration, the vault lint's supersede checks and the edge graph. This lands before any writer switches to the wikilink form, as the plan's readers-first rule requires.

### Changed

- **The AgentM Vault design records what task 193 built.** One amendment, body and log together, covers six passages: the diagnostics map generated nightly; the project map linking its working folders and `map_folders:`; the tracker's `Artifacts:` line; link-valued keys as quoted wikilinks, correcting the card example's unquoted `related: [[…]]`; the night's own moves rewriting links; and the unique-stem rule for generated links. Measured end to end on the live vault on 2026-10-27, graph orphans fell from 1,272 to 1,166, and agentm's report groups from 210 to 8. The 8 are blog drafts in `_archive/`, which the project map skips by rule.
- **The supersede and derivation keys are written as quoted wikilinks (task 193 step 7).** `supersedes`, `superseded_by`, `related` and `derived_from` were written as bare paths, which Obsidian draws as plain text, so a superseded card hung off nothing in the graph. Every writer now writes each note as a quoted wikilink by its vault path, labelled by its file name: `"[[agent/memory/semantic/x|x]]"`, or a quoted flow list for several. A path never names two notes, which the unique-stem rule allows without a stem index. The daemon's writers go through `fmlist.PathLink` and `LinkValue`, and the skill's through `note_links.py` and `stem_links.link_value_for`. Those are the copies, restated and split jobs, evolve, the merge proposal, the supersession migration, calendar corrections, the filing engine and `save.py` (which carries the miner's and consolidation's values), ingest, and the ideas migration. A sources-layer `"<id> at <version>"` stays as it is, since it names a source version. Step 6's readers, deployed first, read both forms. Existing values are not rewritten. The dreaming parity recording's two copies fixtures were edited on purpose for the new form; the decision they record is unchanged.

### Fixed

- **A link follows a note the night archives or re-files (task 193 step 9).** The lifecycle job's archive move and the refile job's re-file moved a note and left every path link to it pointing at the old place, where nothing is any more. Both now repair those links in the same pass, the way the task mover repairs links into a task folder: a wikilink or vault-rooted Markdown link in another note is pointed at the new path by a journaled edit, and the moved note's own relative links are recomputed from its new folder. `personal/`, `standards/` and the entity builder's pages are never edited, and a link by file name, which still resolves, is left alone. A note the job already changes that night gets the repair in the same edit. The report lists each edited note under the moves.
- **An entity page links a note whose name holds a bracket (task 193 step 8).** The entity builder listed every note by a wikilink to its path, and a name holding `[`, `]`, `|`, `#` or `^` breaks one: `[[personal/talks/Talk [Septembe|…]]` closes at the first `]` and links to nothing, so the note stayed an orphan however many pages listed it. Such a note is now linked by a Markdown link to its percent-encoded path, `[Talk (Septembe](<personal/talks/Talk%20%5BSeptembe.md>)`, which Obsidian and the link census both resolve. Every other note keeps its wikilink.
- **A job that starts from a stale primary clone runs, and says so (task 194 step 4, #815).** The launchd jobs run from the primary clone, and nothing said when it was missing merged commits. By the operator's ruling of 2026-10-23, the runner compares the clone's HEAD with the local `origin/main` at the start of each cycle, never fetching, and runs the jobs as usual. The cycle record carries a `clone` object (`behind`, `ahead`, `branch`, the newest commit it lacks), and each job record carries `clone_behind`. When the clone is behind, `agentmd status` (a new `clone` line), the doctor's `install-head` row and the morning note's "what needs you" each say "the primary clone is N commits behind main" and name the newest merged commit it lacks. A clone on a branch, or ahead, is reported and is never an error. The reading is `harness/skills/memory/scripts/clone_drift.py`, which the runner, the doctor and the note share.
- **The queue-age alert counts only what the night can judge (task 194 step 3, #793).** A card the post-gates refused at the current pass is skipped free by the refusal gate every night until its text, the filing contract or the gate's wording changes, so it awaited a judgment it would never get: one card refused on 2026-09-30 held the alert red for 3d18h. Status now takes those cards out of the queue's count and age and reports them on their own `refused` line, with the count and the oldest age, never paged about. A card whose text or pass changes no longer matches its refusal and rejoins the queue on the next status read.
- **The class indexes are no longer reported as a contradiction (task 193 step 3).** The dream cycle's shared-key check listed the five `_index.md` pages under "Shared keys, different bodies" in `needs-review.md`, because every class keeps one under the slug `_index`. It now skips `kind: dir-index` pages. Two memories that share a key and say different things are still reported.
- **A near-duplicate's twin is found when `related` names it as a wikilink (task 193 step 6).** Capture writes `related: ["[[stem]]"]`, and the nightly refile read that as a path to a missing twin, so it could clear a near-duplicate flag whose twin was still there. It now finds the twin by name, by vault path or by memory-root path.

## [10.9.0] - 2026-10-23

Task 192 (backlog #676): an idea you mention in passing reaches your ideas list, and nothing else does. The session-end miner filed every idea-shaped remark as a card: 69 of the 82 idea cards on 2026-09-21 were mined, you kept 7, and the rest were the session being steered. Now the miner only records, and a capped judge decides each night with the conversation in view. The miner also stops mining sessions nobody attended, stops reading a question as a directive, and stops counting pasted text as a sighting. Over the three nights after the last fix deployed (2026-10-20 to 10-22), the miner filed no card, where it filed 12 idea cards in the 30 days before. The 69 sessions nobody attended gave it nothing, where 30 such sessions had given it candidates in those 30 days, and nothing was promoted. In the 17 sessions you typed in, it set aside 6 lines that quoted the session's own first request and 2 questions. The judge saw one remark, a PlayOn idea from 2026-09-14 that reached its trace only once traces were rewritten after every turn. It found the idea already on its card and wrote nothing, for one call and 20,287 tokens against a cap of 20 remarks and a 200,000-token line. Before the release, eight rounds of adversarial review found 41 cases in the shipped miner and judge, each fixed with the test that failed before it.

### Added

- **The nightly idea judge, `agentmd judge-ideas` (task 192 step 5).** It reads the idea remarks the sessions recorded, plus your idea cards and the inbox, and asks the `judge-ideas` tier job about each one, up to 20 a night. Steering is dropped. A repeat of an idea is added to its card under a dated `## Added by dreaming` heading. A new idea becomes an `unfiled` card in `agent/inbox/`, in your words, with a proposed title and group. It never creates a card in `personal/ideas/`. A remark whose card you removed (task 186's filed ledger) is dropped without a call. Writes go through the dreaming journal. The morning note and the dreaming facet report the night's counts. It ships reporting only: `daemon.idea_judge_enabled` (`agentm_config.py --idea-judge-enabled true`) turns the writes on, and `templates/jobs/judge-ideas-nightly.yaml` ships off.
- **`## Ideas` in the session trace (task 192 step 3).** Each idea remark is kept word for word, with about 1,200 characters of the conversation around it and a pointer to its transcript and message. It sits inside a fence, so the link and entity extractors skip someone's `#N`.

### Changed

- **The miner reads a session the way the trace writer does (task 192 step 2).** A session with no operator turn mines nothing; the two now share `reflect.has_operator_turn`. A preference or correction phrased as a question ("should we always rebase here?") is dropped (follow-ups F40). So is a line the session already carried: its first request, `~/.claude/CLAUDE.md`, the repo's AGENTS.md, or the always-load tier. Each drop is logged in `## Candidates` with its reason. On your ruling of 2026-10-16, an idea in a session's first request is kept and marked for the judge, because 2 of the 3 idea cards you kept in the last 30 days came from a session you opened to record one.
- **No idea is filed at session end (task 192 step 3).** The route pass's idea lane writes no card and appends to none; it counts `ideas_recorded`. A captured `type: idea` that matches no card now lands in `agent/inbox/`, `unfiled`, rather than in `memory/semantic/`, through both the Go door and the Python CLI (step 4).
- **Promotion counts independent origins (task 192 step 6).** A trace's sighting doesn't count when its excerpt quotes that trace's own `## Asked` or the always-load tier, so a paragraph pasted into three briefs is no longer "said in 3 sessions". The recurrence bar stays at 3.

### Fixed

- **The release review's 16 cases in the idea judge and the miner (task 192 step 9).** Two adversarial reviews of the shipped code each produced failing tests, and each case is fixed with its test.
  - **The judge:**
    - A remark an idea card already holds word for word is settled without a call. That also covers a card you kept under another name, which used to read as removed, and an idea you dismissed, which used to come back as new.
    - The judge is shown your dismissed cards, and a repeat of one writes nothing.
    - An inbox card the judge made and you deleted isn't made again.
    - One idea said in two sessions on the same night is one card. Each remark is still judged on its own conversation, so a verdict is never lent from one session to another.
    - A remembered repeat whose card has since been renamed is judged again, rather than erroring every night.
    - A held repeat batched with a written one is no longer reported as written.
    - A reply with a brace after its JSON parses.
    - The writes, and promotion's reading of `standards/`, find the vault without an `.obsidian/` folder.
  - **The miner:**
    - A second idea in the same message is its own remark, and an idea on the line after its trigger ("Idea:" ending a line) is recorded whole.
    - A session opened with `/clear` or `/model` takes its first request from the brief that follows.
    - "Shouldn't we…" is a question, and "Do it with…" is an order.
    - A run-on remark stays near its bound.
  - **The trace:**
    - A code block left open above `## Ideas` is closed, so the entries stay fenced.
    - A request that opens on a pasted code block takes its first line of prose. That also stops a new trace being titled with a bare fence, the cause #905 names; the six traces it lists keep their titles until it's worked.
    - A remark you corrected isn't added again at the next Stop, and a note you wrote under `## Ideas` is kept.
    - A `## Candidates` line keeps one entry at its newest count.

- **A session's trace is rewritten after every turn (task 192 step 7b).** The Stop hook's dedup guard, which keeps the route pass from filing a session twice, ran ahead of the trace step. So in a repo with `.harness/`, every Stop after a session's first exited before the trace, and the trace froze at turn 1. Since `## Ideas` is the only record an idea gets, an idea said later in such a session was lost: 5 of the 7 in the 2026-09-16 to 10-16 window. The trace step now runs before the guard in both the bash and the PowerShell hook. The route pass still runs once per session.

## [10.8.0] - 2026-10-16

Task 191: memory keeps only the notes that earned their place. The memory junk review of 2026-10-09 judged the 628 notes already in memory. Four judges marked 205, two verifiers argued for keeping each one and overturned 50, and on 2026-10-10 you agreed the rest were junk. 121 curated notes were purged through `purge.py` on your typed count, each listed with its git blob in `agent/diagnostics/migrations/purge/2026-10-14-memory-junk/record.md`. 22 moved by rename with their links repaired, 18 of them cards a lesson cites, into the archive. 6 duplicate lessons were folded into their keepers. Curated memory went from 342 notes to 205: 121 purged, 22 moved, and 6 written since. Every lesson's sources still resolve. The retrieval gate reads 0.635, the same R@5 it read every night from 10-10, before the purge. The three writers that made the junk are fixed, and the entity build, applied under supervision on 2026-10-15 after the deploy, removed 9 of the 12 wrong entity pages through its journal. agentm-148, agentm-150 and agentm-231 stay, because a line cannot place them (#868 keeps them).

### Changed

- **An issue reference takes the repository its text names, and an image is no mention (task 191 step 6, the operator's ruling of 2026-10-10).** The memory junk review found eleven issue pages credited to the wrong repository: "crickets, PR #157" in an agentm note, or a crickets ledger row ending "PR #188", was read as agentm's. It also found a repository paged from three README badges. A reference now goes to the repository its text names in five shapes, set out in Memory-Daemon's entity section: the name before the `PR` or `issue` word, a lane label, a name after the number, a list, and an explicit reference's own clause. The last moves a number only within the other repository's ceiling, the highest `#N` its clone's commits cite, so a number only the note's repository reached stays the note's. An `<img>` or image path on GitHub no longer pages its repository. The first open after the deploy re-derives every note's entity rows. Measured on a copy of the live index: 9 of the 12 wrong pages go through the journal, no other page goes, and 10 pages appear, each the right repository's. agentm-148, agentm-150 and agentm-231 stay; a line cannot place them.
- **Slices of one page are one source for crystallize, and a superseded lesson is archived (task 191 step 6).** Cards sharing a `source_url` count once toward the bar, so the 14 MarkTechPost slices are one source. A crystallized lesson whose `superseded_by` names a lesson on disk is retired by the night's lifecycle job to `agent/archive/memory/crystallized/`, stamped and journaled, and listed in the dreaming facet. Before this, four such lessons sat in `crystallized/` beside their successors.

### Fixed

- **The reviews of task 191's writer fixes, fixed before release (#895).** The adversarial review that `/release` ran on 3311dece found five defects, each shown by a failing test: a list passed on the clause rule's gated repository without the ceiling, so agentm's own `#829` and `#681` went to crickets; a repository link wrapping an image read as an image; two lessons naming each other, or one naming itself, retired with nothing left to answer; and a lesson moved back by hand was retired again two nights later. A list the clause rule started now keeps its ceiling, and the image check pairs its bracket, skipping escaped ones. A lesson retires only when following `superseded_by`, through `crystallized/` and the archive, reaches a live lesson, and never once the operator has moved it back out of the archive, whatever they edit after. A card's `source_url` keeps its path's and query's case. Three further adversarial reviews of the fix caught ten more cases. Two of them were over-broad first shapes (the ceiling on every list, a hold on any operator line). The rest were a refused number ending its list, an escaped backslash, CRLF and capitalised successors, a hold that a later edit lifted, and a hold set by a fresh lesson at a retired path. All are fixed with tests. `EntityExtractorVersion` is bumped.

### Internal

- **The hand-run mover takes a list the operator ruled (task 191 step 3).** `agentkv_layout.py listed --moves-file <tsv>` moves exactly the rows given, one `<src><TAB><dst>` each, refusing the whole list on a missing source or a path outside the vault. A memory it moves into `archive/memory/<class>/` is stamped `lifecycle: archived` and journaled as the operator's transition, so the night reads it as archived. Like the night's task mover, it leaves a builder-written entity page to the builder, and tool state in a dot folder (a session's `.harness/` markers) neither blocks a batch nor rides its commit, which now stages only the batch's own paths.

## [10.7.0] - 2026-10-13

Task 190: the vault gains only the cards that earned their place, and a page is rewritten only when what it says changes. The write-quality audit of 2026-10-07 judged every file the vault wrote on 10-05 and 10-06. It found none of the 18 new memory cards earned: nine were traces of one unattended poll, and four of five crystallized lessons were under their own bar. It also found maps, trackers, `needs-review` and entity pages rewritten with nothing in them changed. A meter now measures that every morning, and each writer is held to it. Over the first three nights after the deploy (2026-10-10 to 10-12), new cards ran 1, 2 and 1 a night against 18 in the audit's two days, no unattended run left a trace, and no map, tracker, `needs-review` or entity page was rewritten with only the calendar or line order moved, against 9 such rewrites in the audit window. Enrichment appended no prose to a project doc, against 7 sections, and the weekly crystallize run wrote no lesson under its bar. This release also carries task 191's step 2 (under Internal), which ships ahead of that task's purge; task 191 releases on its own close-out.

### Added

- **A write meter, in the morning note and the health scorecard (task 190 step 1, [#885](https://github.com/alexherrero/agentm/pull/885)).** `write_meter.py` reads the vault's git history and counts the following: new memory cards by class, with the self-probe apart; the vault's net notes; each rewrite of a map, project tracker, `needs-review` or entity page, and how many changed only the calendar (the `updated:` stamp, the dream cycle's date, a count of days) or only line order, while a date that is data, such as a project's `last_worked`, counts as a change (the operator's ruling of 2026-10-13); and enrichment restamps and `Added by dreaming` sections in project docs. It warns when cards pass the new `thresholds.daily_card_budget` (30 a day), on any rewrite that changed only dates or order, and when the committer is an hour behind. Over the audit's window it reads 18 cards plus 2 self-probes, as the audit found.

### Changed

- **A session with no operator turn writes no episodic trace (task 190 step 2, the operator's ruling of 2026-10-07).** A Desktop scheduled task and a headless `claude -p` run leave nothing unless you reply. The host stamps a scheduled run `origin.kind: human`, so it is read by its `<scheduled-task>` wrapper. A typed message or slash command is a turn.
- **Maps change only when their membership or text does (task 190 step 3).** The daemon's self-probe is no longer a map member, and a regeneration that would move only `updated` writes nothing. The scorecard's class census counts the probe apart.
- **One write a night for a project tracker, and `needs-review` stops following the calendar (task 190 step 4).** The night reads each project's activity before rendering its tracker, so the projects job has nothing left to edit. `needs-review` says "silent since <date>" and moves `updated` only when its lists change.
- **An issue or release entity page needs three origins, and the builder is a page's one writer (task 190 step 5, the operator's ruling of 2026-10-07).** The new `thresholds.entity_min_sources_numbered` is 3, and repositories keep 2. The task mover no longer edits entity pages, and the night builds them after it. A dry run on 2026-10-09 kept 290 of 527 pages and removes 237 through the journal.
- **Crystallize checks its bar on the lesson's own sources, counted in notes, and a source teaches one lesson (task 190 step 6).** A ledger in the engine's state directory remembers the trackers and trace lines a lesson consumed. A draft restating a lesson links it rather than minting a second. A lesson's file is never written over. Four of the five 10-06 lessons fail the rechecked bar; they are listed for the operator, and none is removed.
- **Enrichment leaves designs, dead drafts and `updated` alone (task 190 step 7).** A project's records take fields and stamps, never prose. `updated` stays the author's date, the one the age clock reads, and the pass's own date is `enriched_at`. A superseded note and a `PROMPTS-*.md` pack are not enriched.

### Internal

- **The retrieval gate follows three gold questions to their keepers (task 191 step 2).** The memory junk purge deletes rc09's gold card, a duplicate of the MarkTechPost article it is `superseded_by`, and archives the card rc10 and rc12 expect, whose finding lives in the kept aliases card. `_PURGE_REMAPS` in `eval_retrieval_shipped.py` points each question at the note that now answers it, the article in `resources/topics/agent-memory/` (or in `semantic/` until it moves). A row is taken only once the gold card is gone, so the gate scores the same questions before, during and after the purge instead of stopping with exit 4.

## [10.6.0] - 2026-10-09

Tasks 188 and 189 close: the vault's history keeps being written however git stores it, and a git worktree is kept out of the vault.

**Task 188.** On 2026-10-04 the daemon stopped committing for eleven hours, with nothing on any status surface. Its git library, go-git, couldn't read a pack named `loose-<hash>.pack`, and a restart didn't help. The daemon now heals itself, reports a stall within the hour, and owns the repository's packing.

**Task 189.** On 2026-10-02 a worktree was made inside the vault, and Drive uploaded about 6,300 of its items. The hook that refuses a worktree in the vault shipped in 10.5.1, and the same-day detection ([#880](https://github.com/alexherrero/agentm/pull/880)) shipped in 10.5.2. Their notes land here, at the task's close-out. What's new in this release is the daemon surviving the config key a worktree leaves (#859).

**Verified live before the tag.** Both changes ran on this machine first. After task 188's deploy, there were 69 commits and five backup runs with no failure, and the first daily repack kept all 119,047 objects. Task 189's guard refused a worktree from a session started in the vault.

The two tasks ship as one release because task 188 waited on task 181's five-night read before deploying, and finished alongside task 189.

### Added

- **A git worktree in the vault is named the same day (task 189 step 4, [#880](https://github.com/alexherrero/agentm/pull/880)).** Three signs count: the vault repository lists a worktree besides its main working tree, a `.claude/worktrees/` folder under the vault root holds something, or the repository's config carries an `extensions.` key. The doctor's `vault-worktrees` row fails on them, the morning note puts them first under "What needs you", and `agentmd status` names each one (`vault_worktrees` on the `git` block of `--json`). They are reported, never paged. The daemon also prunes the record of a registered worktree whose directory has been gone for three months. That is git's own `gc.worktreePruneExpire` default, which the daemon's `gc.auto=0` otherwise turns off. A record that is only temporarily unreachable keeps its HEAD. This covers the routes the vault-worktree-guard hook from 10.5.1 can't reach, such as a desktop session opened on a vault folder with the worktree option on, or `claude --worktree`.

- **A commit stall is reported within the hour (task 188 step 3).** The watcher counts failed commit cycles in a row, from the first failure's time, with the last error. `agentmd status --json` carries them on the `git` block as `commit_failures` (always present), `first_commit_failure` and `last_commit_error`. `commit-stalled` goes red after 30 minutes, and the doctor's new `daemon-commits` row fails on any non-zero count. On 2026-10-04 a stall ran eleven hours with nothing on any status surface.

### Fixed

- **A worktree's config key no longer stops the daemon committing (task 189 step 2, closes #859).** The desktop app sets `extensions.worktreeConfig = true` when it makes a worktree, and a worktree removed by hand leaves the key behind. go-git v5.19.2 then refused the repository, for two reasons of its own: it never reads `core.repositoryformatversion` back from the file, and its format-0 allow-list misses the lowercased name. So on 2026-10-03 the daemon restarted with git degraded: no commits, no undo, and the corpus-write gate refusing. The daemon's storer now hides that one key from go-git. It leaves the key on disk, and any other unknown extension still refuses. Tests cover a commit, a `git revert`, the gate and a real daemon start on a repository carrying the key, and each fails without the fix.
- **The daemon keeps committing when git leaves objects where go-git can't read them (task 188 steps 1–2).** go-git v5.19.2 lists only `pack-*.pack` and keeps its pack list for the life of the process. On 2026-10-04 objects held only in a `loose-<hash>.pack` stopped every commit for eleven hours, and a restart didn't help. On a missing object the daemon now reopens the repository and retries once. When a non-`pack-` pack is present, it first folds everything into one `pack-` pack with a lossless `git repack -a -d --keep-unreachable` under `index.lock`, checking the distinct object count. A commit rolls its index and deletion quarantine back before the retry. `agentmd` also repairs such a pack at startup.
- **A daemon killed mid-commit no longer stalls its successor (task 188 step 2).** `index.lock` is removed when it reads exactly `held by agentmd (pid N)` and that pid is dead and isn't the daemon itself. Every other lock is still waited out and refused.

### Changed

- **The daemon owns the vault repository's packing (task 188 step 4).** On start, `agentmd` sets `gc.auto=0` and `maintenance.auto=false` in the vault repository's own config, and only those two keys, so no client's `fetch` or `commit` repacks behind it. The reconcile tick runs the lossless repack once a day, counted from the newest pack's `.idx`, and only when there is something to fold. The search for whatever wrote the `loose-` pack on 2026-10-03 found nothing; the repository config makes it harmless either way.

## [10.5.2] - 2026-10-07

Task 181 closes: the night no longer pays to re-judge a note whose answer has not changed. Its five changes shipped in [v10.4.0](https://github.com/alexherrero/agentm/releases/tag/v10.4.0): a skip that kept a note's judgment (#785), a ledger in a file of its own (#783), a judgment keyed to the part of the contract it reads, the night ordered by cause (#784), and an unchanged judgment that writes nothing. Five measured nights followed, 2026-10-02 to 10-06. Rewrites that changed only the stamps fell to 0 of 124, from 159 of 413 in the nine nights before. No note was judged twice in the window, where 64.6% of rewrites had re-judged one. The backlog of never-judged notes, mostly project records the old order never reached, fell from 385 to 238. The measurement is in the task's `measure-five-nights.md`. This release also carries task 189's step 4, part one ([#880](https://github.com/alexherrero/agentm/pull/880)); task 189 is still open, and its notes land at its close-out.

### Fixed

- **A project record with no frontmatter block is declined before the model is paid (task 181, [#881](https://github.com/alexherrero/agentm/pull/881)).** The order by cause sent the night to the never-judged project records first. 100 of the 377 records under `research/`, `designs/` and `decisions/` have no frontmatter. `ComposeRecord` refused to write one only after the judgment was paid for, and left no ledger row, so the record stayed owed as never judged at the head of the queue and was paid for again every night. On 2026-10-07 all 43 judgments failed this way. The eligibility pre-gate now declines such a record before any call, using the same split `ComposeRecord` makes, and the next night owes it as skipped.

### Changed

- **The Memory Daemon reference describes what task 181 changed.** It covers the judgment hash beside `rules_hash`, the ledger's own file and how a row follows a moved note, the order by cause, an unchanged judgment that writes nothing, and the frontmatter gate. The orphan-sweep paragraph no longer calls the ledger a table in the index.
- **The vault design records task 181 as built and measured.** The judgment hash covers the type vocabulary alone, the order by cause applies where the batch serves its queue, and a record with no frontmatter is declined before the call.

## [10.5.1] - 2026-10-07

The night stops moving archived notes back out of the archive, and the vault refuses a git worktree before one is made. This release closes task 187, whose steps 1 to 4 shipped in 10.5.0: it adds the refile fix that task 187's two-night check found, and the record of that check. It also carries task 189's step 3. Task 189 is still open, and its full notes land at its close-out.

### Added

- **A worktree in the vault is refused before it is made (task 189 step 3; #876).** A machine-wide PreToolUse hook, `harness/hooks/vault-worktree-guard`, refuses any tool call that would create a git worktree in the vault: a background-task chip whose working folder is in the vault, `EnterWorktree`, a subagent with `isolation: "worktree"`, or a `git worktree add` in Bash. On 2026-10-02 a desktop-app chip made a worktree in the vault and set `extensions.worktreeConfig`, and the daemon stopped committing on its next restart (#859). A worktree in any other checkout passes untouched. The install registers the hook; this release deploys nothing. Task 189 is open: its doctor row, morning-note line and daemon tolerance follow, with its full notes.

### Fixed

- **The night's refile job no longer moves an archived memory back out of the archive (task 187; #875).** `refile` walked the memory archive along with the classes and read `archive/memory/semantic/` as a class of its own. So it "re-filed" every archived memory into its live class the first night after it was archived. Only two notes had ever been archived: the operator's lane archived them on 2026-10-04, and they were back in `semantic/` the next night. The step 4 deploy had made it worse: a later lifecycle pass would read such a note as moved back by hand and journal it as the operator's. The archive is now the lifecycle axis's alone.

### Internal

- **Task 187 step 4, read against the real nights of 2026-10-05 and 10-06.** 10.5.0 shipped the hand-edit journaling before those nights ran. Both applying passes ran on the step 4 binaries: nothing in the lifecycle journal names the operator, the lifecycle job planned nothing, and the five enrichment sinks seeded as `policy` stayed dormant. The one defect the check found is the refile fix above. The vault had no lifecycle set by the operator's hand, so the hand-edit path itself is proven by the unit tests rather than live.

## [10.5.0] - 2026-10-04

Forward learning is gone, a weekly field brief takes its place, and the vault's writers stop filing junk. This release ships task 185 (#835, #836), task 186, task 184 and the merged steps of task 187, with a clean-up of what the unit suite left behind and a fix to the doctor's own spec.

The weekly field brief (task 185). Forward learning collected 113 rubric-scored entries that nobody read, and the operator scrapped it on 2026-10-02. Its job, scripts and review surface are removed, and its 113 entries are archived, not deleted. In its place, once a week, one note of at most ten links to what is new in agent harnesses, memory, automation and skills lands in the vault and in the inbox: each item is the link, two sentences on what it is and one on why it matters to the work in flight, ranked against the roadmap's *What remains* and the open designs. `--ask` answers one question on demand, and `keep` turns an item into a reference card. The first brief was run by hand on 2026-10-03 (five items, $0.24, 32 seconds); the weekly job runs on Saturday evenings from 2026-10-10. See [Read the weekly field brief](https://github.com/alexherrero/agentm/wiki/Read-The-Weekly-Field-Brief).

Stopping the new junk at its writers (task 186). The vault growth audit of 2026-10-03 named the writers that kept producing notes nobody needed. Entity pages now need two sources and a number or version the repository had, an extractor change reaches the notes already indexed without a rebuild, the idea lane stops filing replies, and an episodic trace links only notes that exist. The junk already written left through the vault's own record-keeping, with a journal and reviewed manifests, and nothing was deleted by hand.

Two ranking stages agentm had never tried, MMR and spreading activation, were measured against the shipped search under a rule registered before any code (task 184). Neither moves recall, so the refutation joins the ladder as row 7 and the stage code never reached main. Task 187 finishes two of task 186's follow-ups: a bare issue number below a project's floor is no issue, and a hand edit of a note's lifecycle is journaled as the operator's.

The unit suite no longer leaves a directory per test in the temporary directory (one run of 5,214 tests left 5,218, and one Mac's held 1.8 million entries), and a Go test binary no longer writes the machine's recall history.

### Added

- **A task's tracker links its plan and progress log.** `scripts/tracker.py` writes one derived line above `## Objective`: `[[projects/<p>/tasks/<t>/plan|Plan]] · […/progress|Progress log]]`. It is computed from where the tracker sits on every write, and links only the files that exist. `parse` reads past it, and a new `tracker.py relink PATH…` writes that line alone, without stamping a field, so a closed tracker can take it. The maps already link every tracker, so this reaches the 51 archived plans and 29 progress logs the 2026-10-04 orphan census found with no link at all. These are path wikilinks, because Obsidian resolves a bare `plan.md` by name across the vault, and the task mover carries a path wikilink into `completed/` with its label. `agentm-vault` § Projects and tasks is amended; there are 8 new tests in `scripts/test_tracker.py`.
- **`field_brief.py`, the weekly field brief's engine (task 185 step 3).** One note a week at `resources/briefs/<YYYY-MM-DD>-field-brief.md` (`kind: brief`, with `question:` and `cost_usd:` in its frontmatter): at most ten items, each a link, two sentences on what it is and one on why it matters to the work in flight, ranked against `projects/agentm/docs/roadmap.md` § What remains and the open designs, with a `- [ ] keep` box per item. `--ask "<question>"` answers one question, prints it and writes neither the note nor the seen-list; `--deep` routes to the strong tier; `keep <note> <item> --why` turns an item into a reference card through the capture door and ticks the box, once. The script drives the `last30days` engine itself (the skill's contract cannot run headless), then runs one `claude -p` from a scratch directory with hooks off and exactly two tools, `WebSearch` and `WebFetch` (the CLI's exclusive `--tools` list, with a deny list behind it), and audits the stream, the init event's tool list included: a hook that started, a tool that ran outside the set, or a wider tool surface refuses the run, and a refused attempt is recorded as `refused` in the run record. The seen-list is `~/.local/state/agentm/field-brief/seen.jsonl`, 90 days, keyed on the canonical URL. The last stdout line is a JSON run record whose `total_cost_usd` the runner reads. The operator's file is `projects/agentm/desk/field-brief.md` (topics, favoured sources, ignored sources). 
- **`resources/briefs` in the contract's `dampened_spaces`** (packaged default and the live `standards/storage-rules.md`, mirrored), so a digest of unreviewed external links ranks below the operator's memories, as the watchlist did. A `/memory field-brief` section and table row in the memory skill, and `field-brief.md` among the desk files `vault_layout` resolves.
- **The weekly email and job (task 185 step 4).** After the note is written, `field_brief.py` mails it through `scripts/health/session_email.py`'s new `send(subject, body)`, lifted out of the daily email with its send unchanged (`_send_smtp` still answers a bool; a shared core also returns the relay's reply to `DATA`, its id for the accepted message). The subject is `Field brief — week of <date>`; the body is the note without frontmatter or keep boxes, with a footer on how to keep an item. A note is mailed once; a refused send is tried three times and then exits 8, and the next weekly run, or `--mail-pending` (which runs no model), mails any brief from the last 14 days that never went out, because the runner marks a job done on any exit; an absent mail path is a logged skip. `--no-mail` writes the note only, and the catch-up leaves such a note alone. `templates/jobs/field-brief-weekly.yaml` runs it weekly in an `18:00-23:00` window with a two-day lookback and a declared token budget; the doctor reports it registered or not from the templates folder. The how-to page `Read-The-Weekly-Field-Brief` is implemented, and the Experience design's forward section describes the built brief.
- **`scripts/test_field_brief.py`** (94 tests) and **`scripts/test_field_brief_job.py`** (7): the runner, the engine, the web and the mailer are faked, and every test is blocked from the real mail path (a fake mailer, temp state and config, `smtplib` raising). `scripts/health/test_session_email.py` gains eight tests for `send()`, two of which raise errors that quote the credential and check it never comes back. The suites check that the prompt carries What remains and the operator's file, that a seen address is dropped and not shown again, the registered kind and the ten-item cap, that `--ask` writes nothing, that `keep` captures once, that a run that called a tool outside its set writes nothing, that the note is mailed once, that a failed send is retried and then caught up by a later run, without the model, and the job manifest's schedule on the runner's own logic: due the evening it is registered, a week's wait after a run, a missed week caught up inside two days.
- **`eval_retrieval_shipped.py` measures a frozen snapshot and an arm (task 184 step 2).** `--vault`/`--index` run every query against a copy, whose own tables then answer the fingerprint and the stale-vector refusal. `--search-flag` carries an arm's stage flag. `--record` keeps each question's rank lists, so the determinism check compares them, and each call's wall time. With none of them set, the nightly gate's query is the hook's, as before.

### Changed

- **Ladder row 7, MMR and spreading activation, is measured and refuted (task 184).** Two ranking stages agentm had never tried were tested against the shipped search, both behind flags, under a rule registered before the code (`scripts/health/results/goldv3/RULE-ranking-stages.md`). On one frozen snapshot, against a baseline of R@5 0.635 (40/63), MMR lost two answers (net −2: `pp06` and `pp08`, displaced by off-topic notes it picked for diversity), spreading activation moved none (net 0), and the two together matched MMR. Hard negatives, latency and every control held. Neither stage ships, and their code and flags were removed before they reached `main`. The design's ladder carries the column and the per-question diff.
- **An extractor change reaches the notes already indexed without a rebuild (task 186 step 9).** The index records the entity extractor's version, and the first open after it changes re-derives every note's entity rows from the bodies it holds, keeping the vectors that `reindex -from-scratch` would discard. On a copy of the live index it took seven seconds, and turned 21 of the 34 notes that named `agentm#15` back into the bare roadmap number they were. The packaged contract's entity paragraph now says what the builder does: distinct sources, the clone's numbers and tags, and no page for a bare number after a roadmap word or six digits long (mirrored in the live `standards/storage-rules.md`; the judgment hash is unchanged).
- **Entity pages need two sources, and a number or version the repository had (task 186).** The vault growth audit of 2026-10-03 found the nightly builder paging things its design rules out. A task's plan, progress and tracker now count as one source toward the bar of two, because the progress log restates the plan. Where a project's `code_paths` holds its repository's clone, an issue page needs a number the clone's commit subjects reach, and a release page needs one of its tags. That removes the listing and pest-report numbers paged as `home-tools` issues, the CSS colour paged as a blog issue, and the ROM dump versions paged as `movies-tv-games` releases. A new optional `former_names:` list in `project.yaml` (accepted by `check-project-yaml`) folds a renamed repository's references into its current page. Planned against the live index: 702 pages become 566. It takes effect when `agentmdream` is next deployed; no reindex is needed.
- **A roadmap's numbers and a colour are no longer read as issues (task 186).** The extractor leaves a bare `#NN` unqualified after a word that numbers something else (`item`, `roadmap`, `plan`, `task`, `V4` and the like) and at six digits or more, so "ROADMAP item #15" and `#191614` stop becoming agentm and blog issues with entity pages. A number in parentheses, the `(#851)` a squash merge leaves, always keeps the note's repository. Existing notes change on the next `agentmd reindex -from-scratch`.
- **A bare issue number below a project's floor is no issue (task 187 steps 1 to 3; #866, #869).** A project's `project.yaml` takes an optional `bare_issue_floor`. Below it, a bare `#NN`, or one after the repository's short name (`crickets #41`), stays unqualified: it is still indexed for search but never gets a page. An explicit `owner/repo#NN`, `PR #NN`, `issue #NN` or a GitHub address qualifies whatever the number. agentm and crickets set 48, because their early roadmaps numbered their items 1 to 47, the same range as their first issues. The floors are folded into the recorded extractor version, so setting, raising or removing one re-derives the indexed notes' entity rows on the next open, with no reindex, and `check-project-yaml` takes the key. Deployed 2026-10-04: the index re-derived on open, and `agentmdream entities -apply` removed 60 low-number issue pages through the journal, each with its bytes kept (400 issue pages became 344, and the link audit stayed at its 23 findings with no new one).
- **The night journals a hand edit of a note's lifecycle as yours, and counts quiet time from it (task 187 step 4; #870).** The lifecycle pass never journaled a hand edit: a standing "touch" left the note alone every night afterwards, and the five notes it held on 2026-10-04 were all enrichment's own sinks, not hand edits. The night now finds a lifecycle state that no writer journaled, journals it with the operator as the actor, stamps `lifecycle_since` and leaves the note alone that night. Quiet time counts from the later of the last activity and the day you set the state, and a dormant note returns only on a genuine recall after its `lifecycle_since` (`updated` does not count, because enrichment restamps it). Enrichment journals its own sink as policy and never sinks a card whose last lifecycle line is yours. The facet names each edit once, and task 186's filter over earlier facets is retired. Merged and deployed 2026-10-04, after the five enrichment sinks were seeded into the lifecycle journal; it is checked against the real nights of 2026-10-05 and 10-06, which have not run yet.
- **The night's `dreaming` facet names a note you edited once (task 186).** A note whose `lifecycle` you edit by hand stays a touch on every later night, and the facet listed it under *Left alone* every night. It now names it on the first night only, by reading what earlier facets named; the lifecycle pass still leaves the note alone.
- **The Experience design's Forward experience section** now records the retirement and the brief that replaces it, with the amendment-log row in the same change; the Memory System, Vault, HLD, Runner and Opinions designs and the Memory Daemon reference page are reconciled to match.
- **`TestThePackagedContractDampensTheWatchlistAndWallsTheTemplates` is now `TestThePackagedContractDampensTheBriefsAndWallsTheTemplates`.** The watchlist was `resources/`'s one dampened corner and the weekly brief takes its place; the test asserts the brief and the inbox are dampened and a topic card is not.
- **The context payload's check 1 passes on content, and its write path is the inbox (#832).** Check 1 graded a path the payload never asks a surface to cite, so the Gem could never pass it. On the operator's ruling of 2026-10-02 it passes when the answer states the vault's convention, and the page says why the Gem is tested only on the attached standards. The same page stopped describing the retired email door as the chat surfaces' write path: surfaces drop cards in `agent/inbox/` in Drive.

### Removed

- **Forward learning (task 185 step 1).** `forward_learning.py`, its tests, its daily job template `templates/jobs/forward-learning.yaml` and the reference-library watchlist it wrote to are gone from the repo. The 113 entries and `forward-learning-sources.json` moved under the project's `completed/` folder in the vault; nothing was deleted.
- **The review CLI `watchlist_review.py`** and the `/memory watchlist` section of the memory skill, which served the skill watchlist as well as the one above. A pending entry in `_skill-watchlist/` is now reviewed by hand. The skill-discovery pipeline itself stays, because its scan last ran on 2026-09-30; its retirement is a separate backlog item.
- **`backfill_reference_bodies.py` and its test.** It repaired thin reference notes that forward learning's capture path had written, and its census found none left (632 reference notes, none at or under twelve words).
- **The console's `Watchlist:` line**, the `resources/watchlist` line of the contract's `dampened_spaces` (the packaged default and the live `standards/storage-rules.md`, mirrored), and the retired names in `vault_layout.py`, `check-memory-root-shape.py` and the daemon's comments and map text.

### Fixed

- **A promoted candidate carries `filing_confidence: low`, and the promote job no longer promotes a fragment or a refused reply.** The night's promote job turns something said in three sessions into an unjudged card. On 2026-10-04 it wrote its first two cards, and `check-card-shape` refused both for missing `filing_confidence`, a field every class card has carried since the card backfill. Both were mid-sentence windows of the same pasted instruction paragraph. The miner cuts a window around a match and opens it with `...` when the message went on before it, so what recurred was a pasted block, not something said three times. The job also read the replies the miner logs and refuses to file, so a bare "yes", already at two sessions, would have become a card on the third. `RenderCandidate` now writes `filing_confidence: low`, because the type is the contract's default guess, as capture marks one. `PlanPromote` skips `not filed:` lines and any excerpt cut at its start, while a window cut only at its end still counts. A new test runs `check-card-shape.py` on the card the job writes. The two live cards were archived through the lifecycle lane (`set … archived`), journaled and revivable.
- **An episodic trace links only notes that exist, and takes no title from a line the host wrote (task 186).** 628 of the 1,603 wikilinks in the traces written since 2026-09-20 went nowhere. The recall history a trace reads is the machine's, and it held a retired self-probe note and test fixture names. `episodic_trace.py` now links a recalled name only when a note of that name is in the vault the memory root sits in. The title skips a bracketed host annotation (`[Image: original 2560x1600, …]`) and the desktop app's resume notice.
- **A Go test binary no longer writes the machine's recall history (task 186).** A fixture index's searches appended its fixture names to `~/.cache/agentm/telemetry/recall-history.jsonl` on every `go test ./...`, 16 rows a run. `recallHistoryPath` returns nothing in a test binary unless `AGENTM_RECALL_HISTORY` names a file.
- **The idea lane stops filing replies, and a removed card stays removed (task 186; the narrow half of #676).** The reply filter now drops a message that opens with `ack`, `agree`, `approved`, `confirmed` or `noted`, and a numbered answer list ("1. agree, 2. …"); the bare "follow-up" pattern no longer marks an idea. The route pass records what it files in `reflect-filed.jsonl` in the engine's state directory, keyed by slug and the body's first line, and does not file the same candidate again after its card is removed: a mined reply the night deleted on 2026-09-16 had come back on 09-28 from a second pass over its transcript.
- **The weekly brief's tool surface and failure paths (task 185; found by an adversarial review before the first release, PR [#864](https://github.com/alexherrero/agentm/pull/864)).** The first version relied on a deny list for the model's tools, and `--settings` adds to the operator's own allow rules: a headless run measured with only the deny list had nineteen tools, `Read`, `Glob`, `Grep`, `Artifact` and `SendMessage` among them, and the note is emailed. The exclusive list is now `--tools=WebSearch,WebFetch`, and the audit reads the init event's tool list and tells a refused call from one that ran by its own id and error result, not the tool's name. A malformed address (`https://h:abc/`) dropped the whole brief and now drops one item; the note links the page the model cited, not the seen-list key (which drops fragments and folds `http` to `https`); model prose that opens like a heading, a list item or a ticked keep box is neutralised so `keep` cannot capture a forged item; and a hostile model name cannot end the frontmatter early. A timeout, a `claude` that cannot start, or a failure after the paid call now still leaves a last stdout line with the cost (`cost_unknown` when there is none), and the stderr fallback, unreachable before, names a lapsed login that arrives without a result event. The email footer names `/memory field-brief keep <date> <item number>` and leaks no path; a stub where the note should be is not the week's brief; a torn last line in the seen or mailed list no longer swallows the next record.
- **A brief's header names the model that wrote it (task 185).** `field_brief.py` took the model from the costliest entry in the run's usage table, and on a run that fetched many pages the Haiku summariser behind `WebFetch` out-spent the model that wrote the brief, so the first live `--ask` recorded Haiku. It now reads the model from the stream's init event and keeps the costliest as the fallback; two tests.
- **A run of the unit suite leaves nothing in the temporary directory.** `run_unit_suite.py` made a directory there before every test and removed none of them: one run of today's 5,214 tests left 5,218. On one Mac the temporary directory held 1,839,068 entries on 2026-10-03, 1,824,209 of them the runner's, and anything that listed it stalled: `pwsh` took 18 to 45 seconds to start with its home or working directory in there and 0.3 seconds elsewhere. The runner now makes one directory per run with a numbered child per test, removes a child once the next rotation has moved the governed variables off it, and removes the directory when the run stops. A run that is killed leaves one directory, not one per test. The isolation is unchanged, and a run takes as long as it did (251 s before and 246 s after, one run each). `scripts/test_unit_suite_leaves_nothing.py` drives the runner over a probe suite under a scratch `TMPDIR` and checks a finished, an interrupted and a killed run. `scripts/conftest.py` did not have the leak: pytest keeps its directories under one `pytest-of-<user>` entry and prunes all but the last three runs. The entries already on a machine are not removed by this change.
- **The smaller leaks the same survey found.** Each of these left a directory per run and now removes what it makes:
  - **`test_eval_write_path.py`** left four `eval-score-*` directories, one per scorer test.
  - **`health/test_week1_retrieval_experiment.py`** left three fixture vaults in the temporary directory and one `w1t-*` socket directory in `/tmp`.
  - **`verify-dreaming.sh`** left the directory it copies `dream.yaml` into, once as a battery gate and once more from inside the unit suite.
  - **`check-all.sh`** left the directory it builds `agentmd` into, a 22 MB binary per battery run.
  - **The Go suites' build-once helpers** left `enrich-stub-*` (`internal/enrich`), `agentmd-build-*` and `agentmdream-e2e-*` (`e2e`), each holding a compiled binary. A `TestMain` in each package removes them after the last test.
- **`/doctor --live`'s spec matches what a real run does (#839).** The first full run on a real install since April passed every probe and found nine gaps in the doctor's own spec, all in its two spec files and none in code. The state-files step called a `harness_memory.py` subcommand that was removed with the per-project state directory. The synthetic SessionStart probe now runs the three context hooks from a scratch directory and never runs the idle hook, which does real orphan recovery. Its always-load assertion counts `standards/` now, since the `_always-load/` it counted is gone. The hook truth table, the legacy per-project warning and probe 3 no longer misfire.

## [10.4.0] - 2026-10-02

Recall stops losing good answers to bookkeeping, and a note the night moves stays the same file. This release ships task 182 (#797), which closes the retrieval gate's gap after #749 and Plan D, and task 180's move-by-rename. It also carries the merged steps of task 181 (#790–#795: a judgment keyed to what enrichment reads, a ledger that survives a schema change, a batch taken by cause, an unchanged judgment that writes nothing); that task's own entry lands with its close-out.

Recall stops losing good answers to bookkeeping (task 182, #797). The retrieval gate's gap after #749 and Plan D traced to defects that nightly passes were writing into the vault: enrichment dropped the stamps other writers leave and every alias, a lesson's demotion applied whether or not the lesson answered, project activity counted machine writes and froze into the index, entity pages dated notes by file, and nothing embedded before the nightly gate. Each is fixed with a test that fails without it, and every question the gate still misses against the 2026-09-19 baseline has a named cause in `scripts/health/fixtures/week1-gold/REPIN-QUEUE.md`. No re-pin and no gold-set edit. Operator rulings of 2026-10-01 in `agentm-vault` and `agentm-rescope-filing`.

A note the night moves stays the same file (task 180). Google Drive for Desktop mirrors the vault, and the dreaming journal used to move a note by writing a copy at its new path and deleting the original. Drive read every move as a new file plus a trashed one, so every device syncing from Drive downloaded the note again. Plan B's 675 moved task files all reached the operator's phone that way. A move is now a rename. Its code went out in 10.3.0 without an entry; this is the entry. Based on the 2026-09-29 phone-sync diagnosis, `agent/diagnostics/2026-09-29-phone-sync-count.md` in the vault.

### Fixed

- **Enrichment keeps the stamps other writers leave (task 182 step 2; #798).** `consolidated_into`, `source_hash` and `source_version` are carried through a rewrite; by 2026-10-01, 111 lesson-to-card links across 37 cards had lost their stamp. A census test holds every card-shape field against the pass's own fields, the carry list and a reasoned not-carried list.
- **A card names every lesson it rests on (step 2; #798, #802).** `consolidated_into` is one link or a list. `agentmd crystallize -restamp` gives each card back the lessons that list it; `-recheck -lessons` asks only the named lessons and releases one lesson at a time. A released card stays in the lesson's `consolidated_from` as provenance, named in a new `released:` list; `scripts/migrate/restore_lesson_provenance.py` gave 31 lessons back what two rechecks had removed, including `ci-green-closes-work`, which had been emptied.
- **A consolidated card is demoted only beside its lesson (step 3; #799, #801).** The x0.30 applies only when one of the card's lessons is in the same arm's own top k, in the daemon and the Python recall arm. Closes #778.
- **Project activity counts work and is read at query time (step 4; #800).** Maps, enrichment's own `updated` and an unedited migrated blueprint no longer count; eight of thirteen projects had read 2026-09-25. The band is applied when a query runs and reloads when the night rewrites the reading — no reindex.
- **Enrichment never removes an alias (step 5; #803).** The previous list is kept and the pass's derived aliases appended. `scripts/migrate/restore_aliases.py` restored 31 aliases on 11 notes, leaving out anything the 2026-08-08 cold backfill wrote.
- **Entity pages date a mention by the note (step 6; #805).** Never the file's modification day, never a `captured` taken from it, and never an `updated` on the day enrichment last rewrote the note; an undated note is listed undated. The enrichment-day check reads a new `docmeta.enriched` column, filled at each note's next index; `agentmd reindex -from-scratch` (then `agentmd embed`) fills it at once, as was done on 2026-10-02.
- **The night embeds before the retrieval gate, and the eval canary is an instrument (step 7; #823).** `retrieval_gate_job` runs `agentmd embed` first; an `instrument:` marker keeps enrichment off the canary, which is also pinned against decay.
- **The release review's findings (task 182).** A fresh-context review of the merged code found eight defects, each now with a test that failed before the fix. Frontmatter lists are read and written through one quote-aware parser (`daemon/internal/fmlist`): a quoted alias holding a comma stays one alias, a quote is no longer escaped again on every rewrite, a `consolidated_into` written as a block list is read and carried, and a stamp line quoted in a note's body is not a stamp. Crystallize no longer takes an `instrument:` note as a source. The Python recall arm counts a lesson only within its top k, as the daemon does. The activity source loads once when set, so a reading written during a status read is not missed. `card_shape.flow_list` and `restore_aliases.py` split only on commas outside quotes, and the script leaves a note it cannot split alone.
- **A dreaming move renames the note instead of copying it (task 180 steps 1 and 2; #780, #786).** `Journal.Commit` and `Resolve` move a note with `os.Rename` once the source hashes as `Before` and the destination is free, so the note keeps its inode and its Drive file ID.
  - **A move that also repairs links** (or a lifecycle archive's restamp) renames first and then rewrites the note in place.
  - **When a rename fails.** A rename across devices falls back to the old write-then-remove and says so in the applied line. Any other refused rename, such as a file held open on Windows, skips the move with the source untouched.
  - **An edit made mid-move** puts the note back and skips the move.
  - **The new crash state.** `Resolve` finishes a move that crashed after the rename and before the rewrite, and still finishes the copy-style moves older journals left behind.
  - **The callers.** All three move-makers get the fix: the closed-task mover, the projects axis and the lifecycle archive.
  - **Checked on a real night:** the 2026-10-01 run's three task-file moves kept their Drive IDs, and Drive's trash grew only by that night's two deletions.

### Internal

- **Task 182 measurements.** Retrieval gate on the live vault: R@5 0.635 (2026-10-01, before) to 0.651 after steps 1–5 (p 1.0 against the 0.667 baseline). `rc02`, `rc06`, `rc11` recovered; the remaining misses are attributed in `REPIN-QUEUE.md`. Recheck of 31 lessons: $8.13 over 31 calls.
- **Tests.** `journal_move_test.go` (9 tests) and `move_identity_test.go` (3) assert identity with `os.SameFile` where a move leaves the bytes alone, and record the rename where it rewrites them. Each fails if a move is turned back into a copy.
- **Modification times.** A renamed note keeps its old mtime. An audit found no reader that needs a fresh one, and the index now keeps an undated note's true date across a move.
- **Measured, not shipped.** 159 of 413 enrichment rewrites over ten nights changed only their stamps, at about $75 in model calls. Skipping them needs a ledger that survives a schema bump, filed as #783. The spend itself is filed as #784 and #785.

## [10.3.0] - 2026-09-30

The AgentKV layout convergence closes with its last two plans. Plan C makes each memory saved once and labelled with its project; Plan D builds the vault's first entity pages. Both carry out the operator's 2026-09-24 rulings on the work agent's layout spec, and with them all four plans (A to D) have shipped.

Plan D of the AgentKV layout convergence: entity pages, section 5 of the rulings and the choices of 2026-09-28 (task 179). "What do I know about X?" has a first answer. Each repository, repo-qualified issue and release the vault keeps mentioning, and each person the operator works with, gets one page listing every note that mentions them. The pages are rebuilt each night at no model cost under `agent/memory/entities/{repos,issues,releases,people}/`, and a query that names one puts its page first. The deployed build holds 613 pages (50 repositories, 422 issues and 141 releases), with no page for a commit or a bare issue number. People pages arrive as the nightly enrichment, which now records the people a note names, reaches the project records where decisions live. A mail thread can count as shared work behind a switch that ships off; nothing reads mail.

Plan C of the AgentKV layout convergence: the memory-quality half of the operator's 2026-09-24 rulings, sections 6 and 7 (task 178). A memory is saved once, and each new memory knows which project it belongs to. The 2026-09-24 survey found six kinds of duplication, and each now has its own cure. The twin list carries memories, not daily reports. A session keeps one trace. The same outside source updates its note. An article is one note. An idea adds to its card. A reply typed to the agent is not filed. A rule stated twice merges on the strong tier's word. Captures take their project from `projects/*/project.yaml`, and conventions and preferences stay global. Nothing was deleted by policy: every merge is a supersede through the dreaming journal, and the three replies filed as memories were deleted only on the operator's approval.

### Added

- **Entity pages, built each night (task 179 steps 5 and 6).** A free phase
  in `agentmdream` writes `agent/memory/entities/{repos,issues,releases}/`
  for every repository, qualified issue and release two distinct notes
  mention, and `entities/people/` for every person named in two pieces of
  shared work (a task's plan, progress or tracker, a `decisions/` note, a
  project tracker, a calendar note, a meeting note). Each page is a
  `kind: entity-profile` record listing its notes by project, then by
  space, newest first; a person's lists shared work first. The people are
  the names enrichment records, filed under the operator's table; where
  they appear is found by matching names across the vault, since
  enrichment never reads a tracker, plan or progress log. Superseded
  notes, derived classes and generated maps never count. A rebuild over an
  unchanged corpus writes nothing, and a page under its bar is removed
  through the journal, which keeps its bytes. `mocs/moc-entities.md` lists
  them. The first build: 632 pages (56 repositories, 405 issues, 171
  releases), then 6 junk repository pages removed once the extractor
  stopped reading GitHub's own pages as repositories. An adversarial review
  before the cut found thirteen defects, all fixed with a test each: the
  builder never writes over a note you wrote at a page's path, two
  spellings of a person share one page, an unreadable note holds the
  people pages for the night instead of removing them, a builder that
  cannot plan keeps the entity map, a month or a common word is no
  person's name, and a dependency bump or a pre-release is no release.
- **A query that names an entity puts its page first (task 179, the
  operator's ruling of 2026-09-30).** A query that is an entity page's
  title, alias or id, or follows "what do I know about", "who is" or "what
  shipped in", gets that page first in every mode and after the CLI's
  rerank; every other query ranks as before. Without it
  "alexherrero/crickets" put the repository's page 107th, behind its own
  issue pages.
- **Enrichment records `people:` (task 179 step 4).** The deep pass returns
  the people a note names, leaving out the person it is written by or for,
  cited authors and public figures in passing. Each name is kept only where
  the note's own words contain it, and filed under
  `standards/people/aliases.md` (`you:`, `aliases:`, `deny:`; read by the
  new `daemon/internal/people`). The pass version moved to `d83411616cd8`,
  so every stamped card is owed the deep pass once; the first night under
  it cost $22.38 against $21.74, at the same token line.
- **`agentmdream entities [-apply]`** runs the entity builder on its own,
  like `move-tasks`.
- **`daemon.people_email_evidence_enabled`, off (task 179 step 7).** With it
  on and an email source given, a thread with the operator counts as
  shared work for each person on it. No source ships. Set it with
  `agentm_config.py --people-email-evidence-enabled`; `agentmd status
  --json` now lists every daemon switch under `switches`.

- **`agentmd restated` merges a rule stated twice (task 178 step 8).** It
  shortlists convention, preference and workflow pairs whose best chunk
  vectors reach 0.74 and asks the strong tier (`fuzzy-merge`) whether each is
  one rule restated. A yes merges by supersede, through the journal: the older
  note keeps its path and takes the newer wording. A no is listed in the
  needs-review map with the judge's reason. Verdicts are cached against both
  bodies. The judge exists because calibration found no line: the known pair
  ranked ninth by similarity, below eight distinct rules. The first judged run
  (25 calls, $6.33) called only the known pair the same. It is switched by
  `daemon.restated_merge_enabled` (`agentm_config.py
  --restated-merge-enabled`), scheduled by
  `templates/jobs/restated-nightly.yaml`, and reported in the morning note.
- **`agentmdream apply` makes a one-time pass's manifest through the
  journal (step 3).** A pass planned in Python (`scripts/migrate/
  plan_c_manifests.py traces|chunks|ideas|labels`) writes rewrites with the
  hash each note was read at. `apply` checks them, and with `-apply` journals
  and makes them under the dreaming lock. The whole manifest is refused if any
  note changed, and a path outside the vault is always refused.
- **Project labels come from `project.yaml` (step 9).** A new `projectbind`
  package and `session_binding.project_for_directory` match the session's
  folder against every project's `code_paths`, longest path first, so a
  worktree binds to its clone's project. `memory_capture` takes an optional
  `cwd`, and the CLI passes its own. A convention or preference stays
  unlabeled unless its writer names a project.
- **`scripts/deploy-daemon.sh`**: rebuilds `agentmd` and `agentmdream` from the current checkout, swaps each one in over the live binary, restarts the launchd job and waits for `/health`. It does the same build-then-swap as `install.sh`'s refresh mode, without the rest of the install. Agents used to type the swap by hand as `go build -o …new && mv -f …`. `mv` is on the global ask list, so every redeploy stopped for a permission prompt: 58 of the 100 `mv` prompts in the 36 days of desktop-app logs. Use `--no-restart` to skip the restart; name one binary to rebuild only that one.

### Changed

- **The entity extractor reads a note's project (task 179 step 3).** A bare
  `#NN` becomes `issue:owner/repo#NN` when the note's project lists one
  repository in `project.yaml`; the note's place under `projects/<slug>/`
  counts first, then its `project:` label. Of the 2,422 bare mentions in
  the index, the 2,340 in single-repository projects' notes are now
  qualified. An issue link is a qualified issue, and releases are
  recognized as `release:owner/repo@vX.Y.Z` (324 distinct at first).
  GitHub's own pages (`docs.`, `gist.`, `users/`, `orgs/`) are no longer
  read as repositories (step 6).
- **The contract registers `entity-profile` and the entity bars (task 179
  step 2).** `entity_min_mentions` and `person_min_shared_work`, both 2;
  `people` joins the card order after `project` and `task`, in both arms.
  `check-card-shape` holds an entity page to its type, id and folder, and
  `check-class-directories` lets `entities/` hold its four type folders.
- **The vault design** takes Plan D's reversals (`entities/` in folders by
  type, people from the whole vault, one writer) and the exact-name
  ruling, with amendment rows (task 179 steps 1 and 5).

- **The twin detector compares memories only (step 2).** `dream.py`'s dedup
  had walked the whole memory root, and all 62 pairs it listed were
  diagnostics reports, `latest_*` copies and index pages. It now compares the
  cards of the three observational classes and the idea cards, and runs in
  33 s instead of 362 s.
- **A session keeps one trace (step 3).** A session resumed after a compaction
  used to write a second trace under a new title. The trace is now found by
  its `session:` id and merged into: the first request stays, the lists take
  the union, and the newest recap is the Outcome. The fallback name no longer
  repeats the id. The 11 sessions that had two traces were folded.
- **The same outside source updates its note (step 4).** A capture whose
  `source_id` (a `<namespace>:<ref>` identity, never a session id) or
  `source_url` and title match an active card updates that card in place, in
  both the Go door and `capture.py`. An exact resend still reinforces.
- **One article is one note (step 5).** `ingest.py` writes the document only,
  and the index's chunk vectors reach its deep text. Re-ingesting the same
  page updates the note. The Google "always-on memory agent" article's 19
  chunk notes and an earlier 4,631-word ingest were folded into its document.
- **An idea adds to its card (step 6).** A captured idea that matches a card
  in `personal/ideas/` is appended under a dated `## Added by capture` with
  its source, and nothing is filed. The last semantic copy was folded into its
  card.
- **A reply to the agent is not filed (step 7).** The miner drops a user
  message that opens as a reply or instructs the session ("yes, and then
  please file a…", "let's do follow-up b") and carries no durability cue, and
  logs it in the trace. The three replies already filed were deleted on the
  operator's approval, through a purge manifest.
- **Existing memories carry their project where the source makes it clear
  (step 10).** A session trace follows its `session:` id to its Claude Code
  transcript and takes the project its folder names. A card, never a
  convention or preference, takes a project only where its links reach one.
  70 notes were labelled: labelled traces went from 16 of 91 to 74 of 93, and
  14 cards were labelled. 19 traces are left unlabelled, all sessions run in
  folders no project lists except one with no transcript.
- **The vault and capture designs** carry the five reversals, with their
  amendment rows and an as-built row (step 1, step 11).

### Fixed

- **A lesson stamps only the sources it rests on, and the stamps it was not
  true of are released (#749).** The first crystallize run stamped every card in
  a cluster `consolidated_into`, ranking each x0.30 below a lesson that often
  did not answer it; nine frozen gold-set questions lost their note and the
  retrieval gate failed (R@5 0.667 to 0.540). The model now names the sources a
  lesson rests on, and only those are stamped and listed. `agentmd crystallize
  -recheck` asks the same of each lesson already written and writes a manifest
  for `agentmdream apply`; on the live vault it asked 18 lessons for $4.81 and
  released 25 stamps across 13 of them, nothing deleted. The retrieval eval now
  accepts a lesson as a gold card's successor where a hand-verified table says
  the lesson is true of the card, and only while the card still names it; it
  never infers one from the stamp. R@5 is 0.635 and the gate is clean. Two
  correctly folded cards (pp10, rc11) still drop out of the top five, because
  x0.30 sinks them while their lesson does not answer the question; whether the
  demotion should spare such a card is left to the operator, since it changes
  the design's rule.
- **Notes learn their project where Plan C missed it (task 178 review).** The
  review of Plan C found new notes left without a project they should carry.
  A trace now takes the first folder in its transcript's head that binds to a
  project, then the folder the host filed the transcript under. A desktop
  session that opened in a scratch workspace and moved into its repo had been
  left unlabelled: four of the nine traces written since the writers shipped.
  An untyped capture is labelled too, since the contract's default type is
  itself `preference` and only a type the caller named keeps a note global.
  The step-10 backfill leaves a card unlabelled when a link names a file
  several projects hold, such as `[[tracker]]`; three cards had been labelled
  `home` that way. One manifest labelled eight traces and took those three
  labels off. The morning note's per-job spend lines read `total_cost_usd`,
  the key the daemon writes, and no longer print $0.00. The review's other
  fourteen findings are filed as #777.

## [10.2.0] - 2026-09-28

Plan B of the AgentKV layout convergence: the lifecycle half of the operator's 2026-09-24 rulings. Finished work stops ranking like live work. Two weeks after a task's tracker reads `done` or `dropped`, the night moves its whole folder to its project's `completed/tasks/`, journaled, tracker last, its links repaired and every task reader following it; the first supervised move put 278 closed task folders there on 2026-09-28 with no new broken link and the retrieval gate green. Crystallize was fixed, ran once funded to finish (42 lessons, 2.9M tokens), and runs weekly on a provisional budget. Also in this release: retention's first deletion waits for the operator and its deletions reach a manifest, enrichment serves never-judged notes first, and `check-wiki` checks that every embedded image resolves.

### Added

- **`check-wiki` rule (r): every image a page embeds resolves to a file,**
  relative to the page, the way the publish step resolves it. Hard under
  `--strict`; external images, code spans and fences are exempt. crickets
  published seventeen broken diagrams for months after ten explanation pages
  moved sections and left their images behind, with every gate green; the
  rule lands in both repos' copies of the gate, which the cross-repo parity
  check keeps in step. agentm's wiki passes it: all eighteen images resolve.

- **Retention's first deletion waits for the operator.** The operator's
  condition for agentm-vault plan 11 was that retention's first deletion be
  report-only, with the list read before anything goes, and nothing enforced
  it. Until `agent/diagnostics/migrations/purge/retention-first-deletion.md`
  says `approved: true`, a pass that would delete writes that note, listing
  each held file with the date it crossed its line, and deletes nothing. The
  note is rewritten only when the list changes. Once approved, the sweep
  deletes on the contract's lines, behind its own manifest (`retention.json`
  in the run's purge folder, beside the lifecycle job's `manifest.json`). The
  dreaming facet lists what is held.

### Changed

- **Closed tasks have moved to `completed/tasks/`, and crystallize is on
  (task 177, steps 7 to 10).** Before anything moved, the retrieval gate was
  measured against an APFS clone of the vault with the moves applied: it
  passed, R@5 unchanged at 0.619, and bait questions that used to surface an
  old task plan stopped doing so (hard-negative false positives 8 of 10 to 4
  of 10). The first move ran supervised on 2026-09-28 under quiesce: 278
  closed task folders (675 files) moved to `<slug>/completed/tasks/`, links
  repaired in 72 notes, sidecars re-keyed, the index rebuilt and fully
  embedded; the link audit found no new unresolved link, and the gate passes
  on the moved vault. `daemon.task_mover_enabled` is on, so the night now
  moves each task two weeks after it closes, 25 folders at most. The
  crystallize phase ran once, funded to finish: 115 calls, 42 lessons, 2.9M
  tokens ($32.31). Its weekly job is registered with a provisional budget of
  1.5 times that run until the lasting line is set from the first weekly runs
  (backlog #714). The wiki follows: the vault tour shows `completed/tasks/`,
  the daemon reference documents the `tasks` job, `agentmdream move-tasks`,
  `-task-cap`, the crystallize record and the morning note's task lines, and
  `check-tracker-schema`'s row names the third tracker place.

- **The agentm-vault design: a closed task moves to `completed/tasks/`, and
  crystallize is switched on (task 177, step 2).** One amendment, body and
  log together, on the operator's rulings of 2026-09-24 on the AgentKV layout
  spec, sections 2 and 4. Fourteen days after a task's tracker reads `done` or
  `dropped`, the night moves its whole folder, under its own name, to
  `projects/<slug>/completed/tasks/`, journals the move and rewrites the links
  into it; a folder whose rewrites would reach `personal/` or `standards/` is
  held back and listed. Every reader that finds a task by name looks in both
  folders, and reopening a task is a hand move back. This reverses the rule
  that a task directory stays under `tasks/` for the life of the project.
  Crystallize reads Outcomes from both folders, writes no per-task harvest
  note, and is switched on after one run funded to finish, its weekly budget
  provisional until the operator sets it from the average.

- **The machinery doctor reads a job registered with `enabled: false` as
  switched off, not as a warning.** A shipped job template left unregistered
  warns that nobody has set it up, and a registered job warns until it first
  fires, so a job the operator had deliberately turned off warned forever.
  `enabled: false` is the runner's own off switch, which skips the job by
  name; the doctor now reads it as `registered and switched off` (OK).
  `docs-drift` is registered this way on the operator's machine: it only
  reports, wiki-watch is off on this device, and the documenter's sweep at
  `/release` covers the same ground.

- **Every Python reader that finds a task by name looks in `completed/tasks/`
  too (task 177, step 3).** Readers land before the mover. The resolver
  answers a moved task's completed paths, by its directory name or its verb
  slug, so `resolve-active-plan`, the worktree marker, the compaction marker's
  progress append and crickets' `resolve_plan.py` all still find it, and
  `plan_tracker.py status` reads it `done`; crickets needs no change. A new
  plan is numbered past the highest task in either folder, and a name sharing
  a completed task's number or verb slug is refused. `list-plans` and the
  other listers of live work stay on `tasks/`. `check-tracker-schema` accepts
  `completed/tasks/<task>/tracker.md` as a task tracker's place, a
  `depends_on` naming a moved task reads as met, and the retrieval eval
  follows a gold path under `tasks/` into `completed/tasks/` once the vault
  holds it there.

- **The night's Go readers find a task under `completed/tasks/` too (task
  177, step 4).** Crystallize reads the Outcomes of moved tasks beside open
  ones and links them where they sit. The projects job's `ClosedTasks` counts
  a moved task as closed, so a record naming it still moves to the project's
  `completed/`. The generated project tracker counts moved tasks in its
  "M done" line, and the project map and `moc-tasks` fold them under
  *Closed*, linked at their new paths. Nothing has moved yet, so the first
  night after this lands plans no change to any tracker or map.

- **The night plans the closed-task moves, and reports them (task 177, step
  6).** A new contract line, `task_completed_after_days: 14`, says how long a
  closed task keeps its folder under `tasks/`. Every night the dreaming pass
  plans a move for each task whose tracker has read `done` or `dropped` that
  long, oldest first, at most `demotion_cap` (25) folders — the cap counts
  folders, so a task is never split. Each file is one journaled move to
  `<slug>/completed/tasks/<task>/`, and the tracker moves last and only once
  every other file of the folder has: a crash, or a file edited between the
  plan and the move, leaves the tracker where the next pass finds it and
  finishes the folder. The links are repaired from disk rather than from one
  pass's plan — every applying night rewrites each link that names a file now
  under `completed/tasks/`, through the new link rewriter, and re-keys the
  heat and recall-access sidecars the same way — so a crash between the moves
  and the edits costs a night, never a repair. A folder a note under
  `personal/` or `standards/` links into is held and listed rather than taking
  a slot, and so is one holding a walled file, a file over 16 MB (the
  journal's line limit), a file that cannot be read, or a destination already
  taken; with no contract loaded the mover reads nothing. A move whose crash
  fell between writing the new copy and removing the old one is now finished
  on resume, for every mover. The mover ships reporting: it moves only once
  `daemon.task_mover_enabled` is on (`agentm_config.py --task-mover-enabled
  true`), and `agentmdream move-tasks -apply` moves by hand under the dreaming
  lock; without `-apply` it writes nothing, and it refuses a copy of the vault
  unless `AGENTM_STATE_DIR` gives the copy its own state. The morning note
  gains a *tasks* row, the folders moved or that would move, and every folder
  held or stopped. Planned read-only against the live vault on 2026-09-27:
  278 folders, 675 files, 1,171 links in 72 notes, none held. An adversarial
  review before merge found the crash, skip, size, wall and rehearsal gaps
  this entry describes as closed.

### Internal

- **Two tests stop depending on luck and on the live vault, and two stale
  paths are corrected.** The enrichment dry-run test wrote its fixture notes
  from a map literal with no `created:` dates, so the queue's oldest-first
  order fell back to mtimes and two records swapped whenever the writes
  straddled a second (GH #708); each note now carries its own date. The
  board-sync integration test read this checkout's real `project.json`, whose
  `items_source` is the live ledger, so a malformed ledger row failed the unit
  suite (GH #709); it now runs against a copy pointed at a one-row fixture
  ledger. `forward_learning.py`'s docstring named the sources list at
  `_meta/`, and the experience-and-dreaming design named the watermark cache
  there; both now say where they live (GH #711).

- **A Go link rewriter for moved paths (task 177, step 5).** The new
  `daemon/internal/linkrewrite` package ports `rewrite_text` from
  `scripts/migrate/agentkv_layout.py`, so the night's task mover rewrites a
  link the way the hand-run AgentKV moves did. A path wikilink into a moved
  file, full or a trailing part of the path, keeps its anchor and alias or
  takes the old target as its alias; a markdown link into a moved file,
  relative or rooted at the vault, is recomputed; and a moved note's own
  relative links out are recomputed from its new folder. Basename wikilinks
  and backticked paths are left alone. A parity test runs the Python function
  over the same fixtures and fails on any disagreement.

### Fixed

- **A crystallized lesson is written in the record's shape, and a stamped card
  keeps the card's order (task 177, step 9).** The first funded crystallize
  run wrote 42 lessons that both vault gates refused. A lesson is a `kind:
  crystallized` record, and a record never carries the card's judgment fields
  (`why`, `filing_confidence`, `trust`); its `source:` held `crystallize`,
  which is not a transport. The writer now names itself in `source_id:
  crystallize` and writes the phase's reason in the body, under the lesson,
  as *Why it is a lesson:*. `Stamp` puts a source card's frontmatter back in
  the card's order after adding `consolidated_into`, which had landed after
  the machine block on a card with no `project`, `task` or `slug`. The 42
  lessons and the four cards were reshaped in place to match; a new test runs
  `check-vault-frontmatter` and `check-card-shape` over a written lesson and
  its stamped cards.

- **The retention sweep's deletions reach a manifest.** The lifecycle job's
  `DeletionRows` keeps only its own intents, so the sweep's deletions arrived
  as no rows, no manifest was written, and the run dropped them, as it must
  drop a deletion with no record: retention never deleted anything. The first
  file due, `20260711-digest-daily.md`, would have crossed its 90-day line on
  2026-10-09 and silently stayed. `RetentionRows` builds the sweep's own rows,
  and a test drives the whole gate through an applying run.

- **Crystallize reads and writes under the vault's memory root (task 177,
  step 1).** `agentmd crystallize` handed the phase the memory root as the
  config carries it, vault-relative (`agent`), so the phase resolved it
  against whatever directory the job started in. It found no cards and no
  trace candidates, saw none of the lessons it had already written, and would
  have written its next lesson outside the vault. It now joins the root onto
  the vault path, the way the night and the door do. A lesson is written with
  `kind: crystallized`, the record kind the contract names for the folder,
  and no longer with the retired `type: insight`; the run record names it from
  the vault root (`agent/memory/crystallized/<subject>.md`), the same base
  its `consolidated_from` links use. The folder's own `_index.md` no longer
  counts as a lesson, which had blocked the subject `index` (step 4).

- **The online-recall job and the scorecard read the agentm project's
  `labelling/` folder.** The labelling artifacts moved from the memory root's
  `desk/labelling/` into `projects/agentm/labelling/` with the projects merge,
  and two paths kept the old spelling. The health scorecard looked for the
  recall panel in a folder that no longer existed, so its Online recall
  section rendered nothing, which reads as "no run recorded". The nightly job,
  registered on 2026-09-27, re-created `desk/` at the vault root on its first
  run to write its pool. Both now resolve the folder through
  `online_recall_row.labelling_dir`, and the first night's pool moved into
  place.

- **Enrichment serves the notes awaiting their first judgment before it
  re-judges filed ones.** Each night stops at the strong tier's token line
  after about 48 judgments. The cards' tier was served oldest first, so a
  capture from this week waited behind every filed card a pass-version bump
  had made owed again. The queue-age alert counts only notes no enrichment
  has judged, and it stayed red: on 2026-09-27 nine captures from 2026-09-17
  on sat behind 496 notes owed a pass. The queue now serves the inbox, then
  every card or record awaiting its first judgment (the alert's own
  population, `index.AwaitingJudgment`), then the rest of the cards and the
  records as before, each tier oldest first. The dry run says how many are
  waiting on a line of its own.

## [10.1.0] - 2026-09-26

Plan A of the AgentKV layout convergence: the home vault takes the layout half of the operator's 2026-09-24 rulings on the work vault's layout spec. Two shared spaces join the vault. `resources/` is the reference library: agentm's 233 reference cards, the forward-learning watchlist and a university shelf, with only the watchlist dampened in recall. `systems/` describes the systems the operator runs: one system in full, and a one-page front door each for agentm and crickets. Every project opens on the same five root files, `project.yaml`, `charter.md`, `blueprint.md`, `tracker.md` and `moc-<slug>.md`, and the door answers any other new root file with a question. A new gate holds every `project.yaml` to one schema. The night now writes each project's tracker from its task trackers, and a one-time tidy cleared the finished movie cleanup batches and the board ledger's old backups. Every move ran readers first, under quiesce, with its links rewritten; a vault-wide link audit reads no new broken link. Paired with crickets [v5.0.1](https://github.com/alexherrero/crickets/releases/tag/v5.0.1), whose research and wiki plugins follow the watchlist to its new home.

### Added

- **A one-time tidy of the vault (task 176, step 10).** On the operator's
  approval of a deletion manifest in `agent/diagnostics/migrations/purge/`,
  the seven dated backups of agentm's board ledger went to the macOS Trash;
  git keeps the ledger at every one of those points. The movies project's
  49 finished cleanup batches (173 files: manifests, run records and journal
  copies) moved from `cleanup/` to `completed/cleanup/`, with the 33 links
  that named a manifest by path following them. A batch counts as finished
  when the movies tool's own journal names its manifest and the run was not
  wholly undone, so the six batches with no journal and one undone batch
  stay where the tool looks for them. The move tool's new `movies-cleanup`
  batch does this, reading the journals from `--journals`.

- **`systems/` describes the systems the operator runs.** On 2026-09-25 the
  six notes about one system left `agent/memory/semantic/` for that
  system's `components/`, kept their names and became `kind: component`
  records, so no link needed a rewrite; its `system.md` is a new overview
  drawn from two of them, and
  `systems/agentm/system.md` and `systems/crickets/system.md` are one-page
  front doors to each repo's wiki Home and designs index. The move tool
  follows a renamed note's basename links when a move renames one, and it now
  refuses, before anything moves, a batch whose rewrites would reach a note
  under `personal/`, which is the operator's (task 176, step 9).

- **The reference library holds agentm's reference cards and the
  watchlist.** The move ran on 2026-09-25 under quiesce: 233 reference
  cards left `projects/agentm/research/<topic>/reference/` for
  `resources/topics/<topic>/`, and 101 watchlist items left
  `projects/agentm/_watchlist/` for `resources/watchlist/` (334 files, one
  vault commit, sidecars re-keyed, index rebuilt, embed backfill run, no new
  unresolved link). `resources/university/` opens with an index note saying
  what goes there. The first forward-learning pass afterwards wrote its two
  new items under `resources/watchlist/` and skipped the 88 it had already
  seen, so the watchlist's readers stop reading the project-space home: a
  leftover copy there can no longer fork it. The move tool now removes a
  folder its batch empties, so no `reference/` or `_watchlist/` shell is left
  behind (task 176, step 8).

- **The night generates every project's `tracker.md` from its task
  trackers.** No session writes a project's tracker any more: the mocs job
  renders it in the tracker's one schema, so the brief, `/orient`, the gate
  and the board read it unchanged. Its State opens on a count of open and
  done tasks, then lists the open ones with their status, grouped by the
  design that governs them, and collapses the done ones to one line naming
  the latest; its Next is the first open task. `title`, `status` and the
  operator's `sensitivity` marking come from `project.yaml`. A dry run over
  the live vault plans twelve trackers, agentm's opening on
  `3 open · 173 done`. The projects map now glosses each project with its
  charter's What line rather than the tracker's first State line, which the
  map's own task count already says (task 176, step 6).

- **`check-project-yaml` holds every vault project's `project.yaml` to one
  schema.** A session tells which project it is in by reading one small
  YAML file at the project root: `slug` (the directory's name), `title`,
  `status` (the tracker's five), `repositories` (`owner/repo`), `code_paths`
  (home-relative), and an optional `board` and `sensitivity`; any other key
  is a finding, so a typo cannot pass quietly. The gate runs against the live
  vault in `check-all` and as a self-test in Linux CI, and checks the
  template in `standards/templates/` the same way, minus the slug. All
  twelve projects were seeded from their charters, the repositories cloned
  on this machine and the board mapping (agentm on project 2, crickets on
  5); home carries `sensitivity: personal-financial`. `standards/templates/`
  also holds the charter, blueprint and tracker templates, walled from
  recall (task 176, step 5).

- **The daemon knows the two new shared spaces before anything moves into
  them.** `resources/` and `systems/` are in the door's space table as shared
  (the agent writes there without a grant) and in the vector arm's default
  scope. The contract dampens `resources`, registers the record kinds
  `system`, `component` and `blueprint`, and walls `standards/templates` from
  every ranked arm, since a template is placeholder text; the wall list's
  comment now names both reasons it exists, and the Python fallback mirror
  follows. The nightly mocs job writes `resources/moc-resources.md` and
  `systems/moc-systems.md` once a space holds a note: a section per folder,
  small folders listed by title and large ones counted, and the root map lists
  both. Nothing in the vault moves in this change (task 176, step 2).

- **`scripts/migrate/agentkv_layout.py` makes the AgentKV layout moves.** One
  tool for the three batches — project-root files to `docs/` and `desk/`,
  agentm's reference cards and watchlist to `resources/`, and one system's
  notes to `systems/`. A dry run records the plan; `--apply` refuses
  a changed listing, a wrong count, a dirty vault or a live writer, then
  moves each file by `git mv`, points every path link at the new path with
  its words kept, re-keys the heat and lifecycle sidecars, and lands the batch
  as one vault commit; `--revert` undoes it. `--audit` is a path-aware census
  of unresolved links, the before-and-after instrument, since the basename
  link check cannot see a broken path link. The walled area is never opened.

### Changed

- **The vault's declared address space names seven spaces.** Under the plan's
  grant, `index.md`'s space table gains `resources/` and `systems/`, both
  shared, and its opening line counts seven spaces; `agentmd door`'s flag help
  and the vault how-to follow. With it, task 176 — Plan A of the AgentKV
  convergence — is complete: a final vault-wide link audit reads no new
  unresolved link against the baseline taken before the first move, the
  doctor has no failing row, and the battery is green (task 176, step 11).

- **Only the reference library's watchlist is dampened in recall.** With all
  of `resources/` in `dampened_spaces`, seven of the ten gold questions that
  ask about a reference card lost their card from the top five after the
  move, because a dampened space is dampened whatever the question; the
  retrieval regression gate failed. On the operator's ruling of 2026-09-25
  the contract dampens `resources/watchlist` only, the topic cards rank as
  any note does, and topic-aware dampening is filed as a follow-up. The
  agentm-vault design and the packaged-contract test follow (task 176,
  step 8).

- **The watchlist's readers find it in the reference library first.**
  `vault_layout.feature_state_candidates("_watchlist")` answers
  `resources/watchlist/` at the vault root, then `projects/agentm/_watchlist/`
  while that is still where the watchlist is, and gives a vault with neither
  the new home; forward learning and the watchlist review follow through it.
  The forward-learning job template names the new home. crickets' two
  resolvers take the same first rung in the paired change (task 176, step 8).

- **The door locks a project's root to five files.** Creating
  `project.yaml`, `charter.md`, `blueprint.md`, `tracker.md` or
  `moc-<slug>.md` directly under `projects/<slug>/` is maintenance and
  stands; creating any other file there answers Alignment and names
  `docs/` and `desk/` as the places to put it. Changing an existing root
  document asks, as it always has, and the subfolders keep their rules.
  This reverses the door's no-cap rule on the operator's ruling of
  2026-09-24. With nothing able to recreate a root copy, the step 3
  fallbacks come out: the config lists resolve only from
  `projects/agentm/desk/`, the brief reads only `docs/followups.md`, and
  project detection reads only `docs/conventions.md` (task 176, step 4).

- **Every reader of a project-root file that moves now finds it on either side
  of the move.** A project root keeps five files once task 176's step 3 moves
  the rest, so the readers go first: the four config and source lists agentm
  reads (`trusted-sources.md`, `forward-learning-sources.json`,
  `skill-discovery-sources.md`, `auto-orchestration-config.md`) resolve from
  `projects/agentm/desk/` and then the root, and a list seeded fresh lands in
  `desk/`; the session brief counts followups from `docs/followups.md`, then
  the root; project detection reads `conventions.md` from `docs/` or the
  root; and the retrieval eval folds the gold set's moved paths at score time,
  only on a vault that holds the destination. The skill and agent docs name
  the new homes. Of crickets' 17 hits for `conventions.md`, none reads a
  vault project's file, so crickets needs no change here. The move ran on
  2026-09-25: 25 files left the project roots, 100 path links in 57 notes
  followed them, the heat and lifecycle clocks were re-keyed, and the
  path-aware link audit read no new unresolved link.

- **The agentm-vault design takes the operator's AgentKV layout rulings of
  2026-09-24.** Two shared root spaces join the layout: `resources/`, the
  reference library (topics, the watchlist and a university shelf, dampened in
  recall), and `systems/`, the systems the operator runs (one system in full, and
  a one-page front door each for agentm and crickets). Every project opens on
  the same five root files, `project.yaml`, `charter.md`, `blueprint.md`,
  `tracker.md` and `moc-<slug>.md`, and any other new root file will ask; the
  living documents move to `docs/`, the config and source lists to `desk/`.
  The grounding config is YAML, the project tracker is a checklist the night
  generates from the task trackers, and `standards/` gains `templates/`. The
  body and the amendment row land together. Pending reference pages describe
  `project.yaml`, the two spaces and the root lock until the code ships (task
  176, Plan A).

### Fixed

- **A project's generated tracker carries the night's activity reading.** The
  night's projects job writes `activity` and `last_worked` into a project's own
  tracker, a job that had nothing to write into until task 176 gave every
  project a generated tracker. The first night after deploy wrote both, and the
  tracker schema refused them, so `check-tracker-schema` failed on all twelve
  project trackers; and the tracker generator, which runs first, would have
  dropped them every night for the projects job to put back. `tracker.py` now
  reads both fields on a project's own tracker (never a task's), and the
  generator carries them from the page as it stands, in the projects job's
  order, so an unchanged night writes nothing.

## [10.0.0] - 2026-09-23

The vault-perfection series closes. This release lands plans 10, 11, 12, 13, 15 and 16 of agentm-vault. Every project is a directory of numbered tasks, each with a plan, a progress log and a tracker. The retired `_harness/` directory is gone from the vault and from the code, and a gate and a doctor row keep it gone. The resolver answers only a task, a placement or a refusal. A project with no checkout is read by slug. A memory ages on one curve per space, behind a wall that keeps `projects/`, `personal/` and `standards/` permanent. A chat surface writes to the vault by dropping a card into `agent/inbox/`. `Ideas.md` is rebuilt every night over idea cards the night thinks through and never re-grades. **Breaking:** the `read-state` and `write-state` verbs, `harness_state_dir`, `read_state_file` and `write_state_file` are retired, and so is every fallback to `_harness/`. A task's status is its tracker; a plan's `**Status:**` line is no longer written and is read only for a plan with no tracker. Use `state_dir`, `read_machine_file` and `write_machine_file`, the `append-progress` verb, and a task's tracker. crickets [v4.0.0](https://github.com/alexherrero/crickets/releases/tag/v4.0.0) and [v5.0.0](https://github.com/alexherrero/crickets/releases/tag/v5.0.0) are the paired releases.

### Added

- **A tracker may carry the operator's `sensitivity` marking, and the contract
  registers `how-to` and `proposal`.** The home project marks its notes
  `sensitivity: personal-financial`, and the tracker schema refused the line.
  `tracker.py` now reads it, writes it last in the frontmatter and keeps it
  through every step, and never sets it. `record_kinds` gains the two shapes the
  projects space already carried: a project's runbook (`how-to`) and a dated
  `proposal`. Both are on the operator's ruling of 2026-09-23, which also
  cleared the standing vault findings in their own files.

- **`check-memory-skill-table` runs in `check-all` and CI.** Plan 12 built the
  gate, which holds the `/memory` table and the skill's sections to each other,
  but never wired it anywhere. The arc's orphan census found it with no caller.
  It reads clean.

- **`check-card-shape` holds the idea cards in `personal/ideas/` to their own
  shape (agentm-vault plan 13).** The gate walked only the class directories,
  so the 39 cards the ideas move wrote were never checked. A second walk reads
  every markdown file directly in the folder and names the file and the field
  when a note there is not `type: idea`, has no `area:`, carries `lifecycle` or
  `lifecycle_since`, carries a `status` other than `active`, or has a
  `dismissed:` that is not a day. The card's order and its retired fields apply
  as they do to any card. The class card's required set and its floor rule do
  not, because an idea card never carries `lifecycle` and the night keeps its
  filing whatever the score. The walk lists its findings until
  `memory/.ideas-surface-complete` exists and enforces from then on. The ideas
  move never wrote that marker, so `scripts/migrate/ideas_migration.py
  --finish` now does: it runs the same walk and writes the marker only when
  every card reads clean. `check-memory-root-shape` accepts the marker beside
  the other data runs' markers. Over the live vault on 2026-09-22 the walk read
  no finding across the 39 cards.
- **`process_seam.py project-path {tasks|designs|desk} [--cwd ROOT | --project
  SLUG]` names a project's homes (agentm-vault, resolve-the-project-homes).** A
  plugin asks agentm where a project keeps its tasks, its designs and its machine
  files instead of composing a layout: exit 0 with the path whether or not it
  exists yet, 1 with the reason on stderr when the project has no vault home, 2
  on a usage error or an unsafe slug. Nothing is created. It is the prerequisite
  of crickets' `retire-harness-in-the-other-plugins` and
  `retire-the-flat-plan-layout`, and its contract is theirs.
- **`harness_memory.py list-plans --project SLUG`** lists the open tasks of a
  project with no repo checkout, with no binding line. `resolve_project` takes a
  project by slug; such a project has no checkout, so only the device-level
  `state_mode` applies to it.
- **`harness_memory.py resolve-active-plan --plan NAME --project SLUG
  [--with-tracker]` answers a task by project slug (crickets task 101, ruling
  9).** The line is the checkout form's, and its plan path is the one
  `list-plans --project` prints, so crickets' bridge gives `/open` every task's
  progress and tracker on a project with no checkout. `--project` is exclusive
  with `--project-root` and needs `--plan`; exit 0 answers, and exit 2 covers
  an unsafe slug, a usage error, and a name no task carries. It never places a
  task and creates nothing.

- **`check-no-harness-paths` and the doctor's `harness-dirs` row keep the
  retired per-project state directory gone (agentm-vault plan 15).** The gate
  fails on the literal `_harness` in tracked non-test files, comments included
  and identifiers excluded; history that keeps the word says why where it sits,
  with an inline `harness-deprecation:` marker or a file-scope one on a finished
  migration. It enforces in `check-all` and CI: 204 literals in 48 files before
  the plan, none after, 926 allowed in 63 files. The doctor row fails on any
  such directory under `projects/` and on a project whose plan resolver answers
  one — which it did live on 2026-09-22, because the overnight job's handoff
  pack had recreated `projects/agentm/_harness/` and so switched off agentm's
  exit 4. The pack now goes to the project's `desk/n1-handoff/`.
- **`harness_memory.py append-progress`** appends to the active plan's progress
  log — a task's in the vault, or a repo-local pair's — through the storage
  backend. The compaction marker uses it; in a task the marker had never landed.

- **`Ideas.md` is a list the night generates over idea cards (agentm-vault
  plan 13).** An idea is a card in the vault root's `personal/ideas/`, with an
  `area:` holding one of your own group names, and the dreaming binary rebuilds
  `Ideas.md` over the folder with the maps: one heading per group the cards
  carry, one line per idea linking its card with its title and summary, and
  the dismissed ideas in one collapsed callout. Everything from the top of the
  file through the end marker is yours and is copied into every rebuild byte
  for byte; a file without the markers is never written, so the first rebuild
  is one deliberate adoption after `agentmdream ideas` has shown you the dry
  run. A rebuild over an unchanged folder writes nothing.
- **`/memory inbox --file <name> --type idea --area <group>`** files an idea
  from the inbox into `personal/ideas/`, `active` at the group you named, its
  words, `why`, source and `trust: untrusted` carried. A card that already calls
  itself `type: idea` takes the same path; an idea without a group is refused
  and stays in the inbox; nothing at the destination is ever overwritten.
- **The night thinks an idea through and never re-grades it.** `personal/ideas/`
  joins the queue in the cards' tier — and nothing else under `personal/` does.
  The pass may add its section under `## Added by dreaming` and write the
  summary, tags, related links and `importance_proposed`; the card keeps its
  status, filing confidence, title and type whatever the score, gains no
  `lifecycle`, and is never renamed. Driven through the night itself in a
  fixture test, above and below the floor, with a recipe under `personal/Home`
  beside it that is never written.
- **`scripts/migrate/ideas_migration.py`** — the one-time move, from the mapping
  the operator corrects: ideas move to `personal/ideas/`, duplicates are
  superseded in place, notes that are not ideas are relabelled, entries without
  a card become one with their links re-pointed; dry run first, refused while
  Obsidian or the daemon is up, journaled before every write, revertible.
- **`purge.py select --paths-file`** selects exactly the memories a ruled list
  names, against the count it was ruled at, into the same manifest `apply`
  consumes.
- **The inbox: a chat surface's write path is a folder in Drive (agentm-vault
  plan 16).** `agent/` gains a fourth standard child. `agent/inbox/` is where a
  chat surface drops a card, over the Google Drive mirror the vault already is —
  no credential on any device, no inbound connection to the machine. Tested,
  that means claude.ai; Claude Code's cloud agent is reasoned but untested, and
  Gemini cannot create a file in Drive at all, so it prints the card and you
  drop it in, where nothing downstream can tell the difference. The hourly
  sweep cannot reach the folder and the legacy `memory/_inbox/` walk retires so
  the path cannot come back by accident; `check-memory-root-shape` names a vault
  that still holds one rather than letting its cards be swept silently. `agent/inbox`
  joins `dampened_spaces` at the weight every other dampened space carries, and
  never `recall_exempt_areas`: a card you cannot find until you triage it is a
  card you triage in order to find it.
- **`/memory inbox`, which reviews and does not file.** It lists every card
  oldest first with the frontmatter the night gave it, files none of them, names
  any card it cannot parse and leaves it exactly where it is, and names any
  DriveFS conflict copy it finds. Card text is quoted behind a `| ` gutter and
  labelled as data, because a model on a chat surface wrote it and it may be
  quoting a web page — and *everything* the card supplies goes behind that
  gutter, the filename and every frontmatter key and value included, with only
  the pass's own headings outside one. `--file <name>` is the separate verb the operator reaches
  for once they have said where one card goes; it takes the write path a capture
  already takes, to the class directory the *operator's* type routes to, and the
  card leaves the folder only after the write has landed. Reaching a card is a
  containment check — no path separators, no symlink, resolved parent equals the
  resolved folder — not a lexical `parent ==`, which is true of any slash-free
  name whatever the entry actually is.
- **The enrichment queue has tiers, where it had none.** The inbox is served
  first, then the cards in the contract's class directories, then the project
  records — and each tier oldest first rather than in path order, which had been
  serving `004-…` ahead of a card that had waited nine days. One budget with a
  priority order rather than a second ceiling to keep in step forever. A card
  touched in the last five minutes is left for the next night: it may still be
  coming down from Drive, and enriching half a card writes the half back over
  the whole one. `agent/inbox` joins the vector arm's default scope, so a
  dampened card comes back on both arms.
- **The card reaches the enrichment model as data.** Before the inbox, every
  card in the queue was written by this machine's own capture path; the queue's
  first tier is now cards a model on a chat surface wrote, possibly quoting a
  web page. The prompt now says the card is data, and brackets it between BEGIN
  CARD / END CARD markers carrying a tag derived from the card's own SHA-256 —
  forging the closing marker would mean knowing the hash of the file you are
  still writing. The frame is repeated *after* the card, so the last thing the
  model reads is the frame rather than the content. The tag is deterministic,
  which keeps the pass reproducible and the prompt prefix cacheable.
- **`templates/inbox-card-prompt.md`**, the paste each writing surface carries,
  with `check-card-prompt` holding it to `card_shape.py`'s own field list — a
  paste has no CI of its own, and this is the CI it gets.
- **Enrichment writes atomically.** A temporary sibling, fsynced, renamed over
  the target. `os.WriteFile` truncates first and fills after, so a reader —
  Obsidian, a recall, DriveFS taking the file up — that opened a card in between
  saw an empty or half-written note. In the drop folder that window is not
  theoretical. The rename is retried briefly, and that is Windows: `MoveFileEx`
  refuses while any handle is open on the destination without
  `FILE_SHARE_DELETE`, which Go's own `os.Open` does not ask for, so without the
  retry an ordinary reader would make the write fail where `os.WriteFile`
  succeeded — the guarantee traded for rather than added to. One honest
  Windows consequence, recorded rather than hidden: a concurrent reader's
  *open* can fail with a sharing violation for an instant during the replace.
  That is a loud failure the reader retries, not a half-read card, and it is
  still strictly better than the truncate-and-fill window it replaced.

### Changed

- **A project's state root is the project directory itself (agentm-vault plan
  15).** On a synced backend every plan is a task: `resolve_active_plan`
  answers the task a name finds, places a new numbered task for a name none
  carries, or exits 4 for a bare call — no flat pair, no singleton, no fallback,
  and nothing on disk decides it. A project with no vault keeps its flat pair in
  the repo-local `.harness/`. `harness_state_dir` became `state_dir`;
  `read-state` / `write-state` and their functions retired for `append-progress`
  and `read_machine_file` / `write_machine_file`, which put `project.json` in the
  project's `desk/`. `plan_graph` reads a plan's status from its tracker first
  and the `**Status:**` line only as a fallback, and readiness, merge order and
  standup follow it; the coordinator scripts take `--state-dir` (`--harness-dir`
  stays as an alias). The readers, gates, linters' exclusion rules, the dreaming
  binary's project maps, the session-start hooks and the doctor lose their
  `_harness` branches; `check-tracker-schema` knows two tracker places; the
  calendar root's template allowance is permanent and its bare-date one
  retired. `verify-state-routing` and `verify-phases` prove the task layout.
  Breaking for a vault that never migrated; the work vault is on the skeleton.

- **An idea card's two fields travel through every rewrite.** `area` and
  `dismissed` join the fields enrichment carries and the card's read order
  (Go and Python together), and `personal/ideas` joins the vector arm's default
  scope by name. The enrichment dry run names the idea cards as their own
  population, and the night's record counts them apart from its filing
  verdicts. The lint resolves a duplicate's `superseded_by` into
  `personal/ideas/` without linting the folder.
- **The hand-kept idea ledger's machinery retired with it.**
  `ideas_surface.py`, `ideas_promote.py` (`/memory promote idea` and its GC),
  `incubator_lint.py`, the ingest sweep's idea fold, the briefing's idea-ledger
  and promote-suggest nudges, and the doctor's `IDEAS_SURFACE_PATH` pointer —
  each with its tests. The sweep now leaves an idea card exactly as it is. The
  incubator skeleton and its researcher, which never touch `Ideas.md`, stay
  for their own follow-up.
- **The email door's transport retires, and its filing half stays.** Gone: IMAP,
  TLS negotiation, the `Authentication-Results` reader, the sender allow-list,
  and the four `agentm_config` mail keys (`mailbox_url`,
  `mail_own_addresses`, `mail_authserv_id`, `capture_address`). Nine rounds of
  adversarial review, almost all of it authenticating a transport nothing uses
  any more: an address accepts mail from anyone, and a Drive folder accepts
  writes only from the operator's own authenticated account. What survives is
  `harness/skills/memory/scripts/untrusted_card.py` — card parsing, the size cap,
  trust stamping, `daily_write_cap`, and refusals counted by a named reason and
  never stored. The contract's `sources:` vocabulary trades `email` for `inbox`;
  nothing in the corpus ever carried the old value. The two `email_*` keys the
  nightly digest uses are a different thing and stay.
- **The Claude Desktop surface retires entirely** — the stdio bridge, its suite,
  the `claude-desktop-entry` doctor row and its how-to. It was built for the same
  reason the door was, and the inbox answers both. A Code session on the machine
  already gets recall injected by hook, which beats a tool a model must choose to
  call, and the surfaces that matter are mobile and web, which no loopback client
  can reach. The doctor's row count falls by exactly one, with a test that says so.
- **The pasted payload has one body and no alternates.** The
  `payload:mail` / `payload:no-mail` pair and the `{{CAPTURE_ADDRESS}}` the first
  filled in are gone: the write path is a folder every machine has, so there is
  nothing left for the renderer to choose between, and the Gemini copy and the
  tracked Antigravity rule are now the same bytes.
- **A dangling enrichment cursor restarts at the top** rather than resuming at
  the first path that sorts after it. That meant something while the queue was in
  path order; with tiers it named an arbitrary position several tiers from where
  the run was. Nothing is re-enriched by the restart — the fingerprint gate
  refuses an unchanged note before any call exists.

- **The lifecycle axis, per space (agentm-vault plan 11).** The contract gained
  the lines both ranking arms read: one decay curve (`decay_full_days` 180,
  `decay_half_days` 365, `decay_eighth_days` 1,095, `decay_floor_days` 1,825),
  `forget_after_days` 2,555, `demotion_cap` 25,
  `importance_dampen_at_or_below` 3, `lifecycle_overrides.episodic` for the
  shorter line a session trace runs on (90 · 365 · 1,095), a `retention:` block
  for the diagnostics, and `recall_exempt_areas:` with `personal/Home/Important
  Docs` as its first line. `agentmd decay` prints the curve so the two arms can
  be held to one reading of it. The `Personal` line left `model_exempt_spaces`:
  background models may now read `personal/`, writing frontmatter only, behind
  a wall in front of `Important Docs` that holds at the walk, at `IndexFile`, at
  search and at the enrichment queue.
- **The night archives by moving and forgets with a manifest.** A note past the
  archive line moves to `archive/memory/<class>/`; a note past the forget line
  is deleted only after both clocks agree, and only after the manifest naming
  every row is on disk. `lifecycle_transitions.py set <rel> archived` moves the
  file the same way, and `revive` moves it back — the one lane on this axis
  that touches a path.
- **Two free jobs and a facet.** `retain` prunes the diagnostics to the
  contract's `retention:` block, `reconcile` pairs what a hand move broke, and
  the `dreaming` facet says what the night did — every move, every skip, and the
  manifest behind any deletion. A third, `sequence`, numbered a project's
  documents in creation order; the operator read its first report and reversed
  the decision before any file was renamed, so it ships retired rather than
  shipping (see Changed).
- **`projects/` ranks by how much it is being worked.** Each project is scored
  from its own evidence onto four bands, written into its tracker and into
  `project-activity.json`, which is where the daemon reads it; a closed task's
  research bundles and a superseded decision move to `<slug>/completed/`, and a
  finished project to `projects/completed/` the night after its tracker reads
  `done` with an Outcome written. Task directories never move.
- **The weekly crystallize phase.** `agentmd crystallize` and the
  `crystallize-weekly` runner job write the lesson a recurrence taught: three
  sources, two sessions, seven days apart, counted in code so nothing below the
  bar reaches a model and a run that finds nothing spends nothing. A lesson
  carries `consolidated_from`; the cards that taught it are stamped
  `consolidated_into` and rank at ×0.30 in both arms. An arc named in a
  project tracker's `arc_closed:` gets its own synthesis. Registered and off
  behind `daemon.crystallize_enabled`; pinned to the strong tier without audit,
  because a bad lesson lands where nothing ages it out.
- **`/memory revive`, `/memory pin` and `/memory search --deep`.** Deep search
  looks where ordinary recall does not: the archive, the deletion manifests,
  and the vault's git history, printing the `git show` that recovers a deleted
  note from the commit it still lives in.

- **The projects migration, ready to run (agentm-vault plan 10).**
  `scripts/migrate/projects_layout.py` dissolves every project's `_harness/` by
  a table rather than a judgment: each plan unit becomes
  `tasks/NNN-<verb-slug>/` with a `plan.md`, a `progress.md` and a
  `tracker.md`; queued drafts become tasks at `queued` and `queued-plans/`
  goes; archived plans become numbered tasks at `done` with `closed:` from
  their archive date, never an `archive/tasks/`; briefs, prompts and probes
  join their task or land in `desk/briefs/`; designs and research bundles merge
  into the project's own folders; the ledgers and the vault-side machine files
  go to `desk/`; `FOLLOWUPS.md` becomes `followups.md` and `ROADMAP-MASTER.md`
  `roadmap.md`; `_index.md` becomes `charter.md`; and the archived projects
  become `projects/completed/`. It follows `root_casing.py`'s shape — a dry run
  that records a plan and prints a manifest with the reverse of every move, an
  `--apply` under quiesce, a `--finish` that writes
  `agent/memory/.projects-migration-complete` once every post-condition holds,
  and a digest-checked `--revert`. Every file matches exactly one row, so a
  file the table does not name is listed as unmapped and refuses the run, as
  does any destination two files want. `--slugs` carries the operator's
  corrections to the derived task names. On the live vault the dry run plans
  896 moves across 8 projects with 291 trackers, nothing unmapped and nothing
  colliding.

### Changed

- **A project's documents are not numbered (agentm-vault plan 11).** The
  `sequence` job gave every file in a project's `decisions/`, `designs/`,
  `research/` and `drafts/` a three-digit prefix in creation order. Its first
  run was supervised by design; the operator read the report — about 130 renames
  across nine projects — and reversed the decision. That ordering will live in a
  set of sub-folders instead, and a number in a filename would be a second
  scheme to hold in agreement with the first. **No document was renamed**, which
  is what the supervised first run was for. The job, its tests and the facet's
  `## Numbered` section are gone; the three helpers it held that the projects
  pass still needs moved to `projects_paths.go`. Task directories keep their
  numbers.

- **The runner's daily ceiling is $30, and the repeated-run guard is its own
  rule (agentm-vault plan 11, task 7).** The re-audit trigger the 2026-09-13
  amendment set — "a second spending job is added" — fired when the weekly
  crystallize phase registered a `budget:`. At $5 the fleet gate had stopped
  being a cap and become a race decided by `order`: the enrichment batch
  reports about $22, the gate is pre-flight so that run passes untouched, and
  from then on whichever paid job ran second was refused every night for twenty
  hours. The ceiling is now the sum of what the night's registered paid jobs
  legitimately spend, with headroom, and `_own_spend` holds a paid job that has
  already spent inside the window — reported as `budget-repeat` rather than
  `budget-ceiling`, because "the fleet is over" and "you ran this an hour ago"
  want different fixes.
- **The morning note carries the rest of what plan 04 marked pending.** The
  `dreaming` facet link with the night's counts, the two forward lists
  (*sinking* and *archiving within 30 days*, which replaced the archive-candidate
  backlog the night now moves itself), *lessons this week* naming every note the
  crystallize phase wrote, and a spend line per tier-table job — enrichment
  deep, enrichment light, crystallize — beside the nightly and seven-day
  totals.

- **A new plan lands in a numbered task, and a bare call names the task
  (agentm-vault plan 10, task 7).** On a project that keeps its plans in
  numbered tasks — a synced backend whose `_harness/` is gone, which is what
  the migration leaves — `resolve_active_plan` places a slug with no task at
  `tasks/NNN-<verb-slug>/` with the next free number, composing the path and
  writing nothing, so a plan written the day after the move does not land back
  in the directory the move removed. A task is found by its own directory name
  (`042-build-the-brief`) or by the verb slug inside it; two tasks sharing a
  verb slug raise rather than resolve, naming both. A bare call has no
  singleton to fall back to, so `harness_memory.py resolve-active-plan` and
  `process_seam.py state-path` both answer **exit 4** with nothing on stdout
  and one line on stderr — the code the crickets development-lifecycle release
  handles. A project that still has a `_harness/`, a repo with no vault, and a
  `.project-mode=local` opt-out all keep today's behaviour unchanged.

- **A tracker is rewritten under its own status (agentm-vault, the tracker
  rewrite).** `tracker.py transition --to <status>` takes a queued, active or
  parked tracker's own status as an in-place rewrite: the State and Next it
  names replace the ones on file and `updated` is stamped, while the status,
  `closed` and the Outcome stay as they were. A rewrite names `--state`,
  `--next` or both; one that names neither, or names `--outcome`, is refused,
  and `done` and `dropped` are never rewritten. It goes through the same
  atomic, hash-checked write as a transition, so crickets' `/work` can keep a
  tracker current at every step.

### Fixed

- **The resolver never places a second task for a name one already holds, and
  a dependency named by its verb slug is met (the plan 15 release review).**
  - A task directory with no plan yet, left by an interrupted `/plan`, is
    reused. Before, the resolver placed a second numbered directory beside it,
    and from then on the verb slug named two tasks and was refused.
  - A numbered name whose number or verb slug another task holds is refused
    with exit 2.
  - A name with a colon is unsafe, because on Windows `D:evil` joined onto the
    vault is a drive-relative path that leaves it.
  - `plan_graph` rewrites a `depends_on` entry that is one task's verb slug to
    that task's directory name. Readiness and merge order then find a
    dependency written as `build-the-brief` rather than
    `041-build-the-brief`, which is how every plan written before the move
    names them.
- **An enrichment call no longer leaves the note behind as a transcript.**
  Claude Code saves every session under `~/.claude/projects/`, a `claude -p`
  call included, and an enrichment call's only prompt is the note it is
  rewriting. Every call the daemon made, the grounding judge's included, left
  one `agentm-neutral-cwd-*` directory holding that note in plain text,
  outside the vault. On 2026-09-20 there were 2,572 of them, and purging a note
  from the vault left its copies there. `Caller.command` now passes
  `--no-session-persistence`, and so does `scripts/alias_backfill.py`, the
  other caller with the same working-directory prefix. A live call with the
  flag saved no transcript; the same call without it saved one. Nothing read
  them: hooks are off inside the call, so no cost capture saw it, the
  observability rollup reads the telemetry event log, and
  `recall_traffic.py` already skipped the prefix. `reflect.py corpus` did not
  skip it. Its discovery listed 8,680 transcripts, and 2,572 of them were
  enrichment calls waiting to be mined as conversation. None had been mined
  yet. Discovery now skips any project directory named for that prefix. The
  directories already saved are left for Claude Code's 30-day retention sweep.

- **`check-vault-frontmatter` parses the whole vault, where it had been parsing
  15% of it.** The gate was pinned to `memory_root()` on 2026-08-09, while the
  agent's tree still held `projects/<slug>/_harness/`, the notes it was written
  to catch. The vault then grew around the pin: filing v2 moved `projects/` up
  beside `agent/`, the always-load notes left for a new vault-root
  `standards/`, and `calendar/` was created there. The scan shrank without a
  word, from 96% of the vault's notes on 2026-08-11 to about half by 2026-09-03
  and 446 of 2,975 by 2026-09-20, with every tracker, plan and design outside
  it. AGENTS.md described it the whole time as a parse over every vault note. It now scans `vault_path()` and prints a `scope:` line naming each
  top-level directory it walked, with the notes in each, so a narrowed root is
  visible where the gate runs. Widened, it parses 2,386 frontmatter blocks
  across 2,977 notes. Two more parses of the same blocks, one refusing
  duplicate keys and one under YAML 1.2, found nothing the gate missed. The
  gate finds one violation, in a conversation export under one of the
  operator's completed projects: a `source:` holding a description rather than
  a transport. That note left the gate's reach on 2026-09-02, four days before
  the `source:` rule arrived, so nothing had checked it. It is reported rather
  than edited, and `check-all` stays red on it until the operator resolves it.
- **`check-vault-frontmatter` accepts the inbox transport.** Plan 16 traded
  `email` for `inbox` in the contract's `sources:` block, but not in the copy
  this gate keeps. The gate would have refused every card the inbox review files
  with `source: inbox`, and accepted a retired `email`. The copy now matches,
  and the unit suite holds it to the packaged contract in both directions, so
  the next vocabulary edit that misses this line fails the build instead of the
  vault.
- **`check-vault-frontmatter` stays out of the recall wall.** Widened to the
  vault root, the gate walked into the one area the contract walls, the folder
  that holds certificates and recovery codes, and parsed the 14 notes there.
  The daemon's index never reads that folder, and a finding quotes the block it
  came from, so a broken note behind the wall would have printed its
  frontmatter into every `check-all` run. The walk now prunes the contract's
  `recall_exempt_areas` the way the index and the vocabulary audit do: a walled
  directory is never entered and a walled file never opened. The areas are
  read once per scan and fall back closed to the shipped list when no contract
  resolves. They are named from the vault root, so a scan rooted below it with
  `--vault` is placed under the resolved vault root before they are matched.
  The self-test now carries a broken note behind a wall of its own, so every CI
  run proves the pruning.
- **Deleting a note deletes the note.** `Delete` cleared the lexical row, the
  vectors and the metadata row, and left the three derived tables that arrived
  after it was written — `chunks`, `links` and `entities`. Each of the three
  carries a comment saying the metadata delete took its rows with it, and
  nothing made that true: the tables have no foreign key, and SQLite enforces
  none unasked. Counted on the live index on 2026-09-19, **27,891 of 46,581
  chunk rows, 11,898 entity rows and 8,145 link rows belonged to 4,209
  documents that no longer existed** — the body of every note the recall wall
  removed, every note the purges deleted and every path the migrations retired,
  held in a table with nothing left to name it by. No search reached them; the
  ranked reads all join the metadata table and an AUTOINCREMENT id is never
  reused. They were simply kept. The tables a document owns are now one list
  read by the delete and by a new orphan sweep alike, so a table is cleared by
  both or by neither, and a schema-reading test fails if a fourth arrives and
  is not on it. `SweepOrphans` removes what an index already carries, runs in
  every reconcile — the daemon's startup pass, its five-minute pass and
  `agentmd reindex`, which prints what it found — and works in place, because
  the enrichment ledger and the work queue live in the same file and rebuilding
  the index to clean it would cost a ledger rebuild and a full re-embed. A link
  to a deleted note goes back to dangling and resolves again if the note
  returns, and the embedder now refuses to store a vector for a document that
  left the index while its batch was running — reporting the notes it refused
  rather than skipping them silently, so `agentmd embed`'s note and chunk
  counts stay the number actually stored and `--limit` spends its budget on
  notes that are there. The sweep's own report is filled in only once the
  commit returns: the deletes ride a transaction with a deferred rollback, so a
  report written as the statements ran would have credited rows still sitting
  in their tables, and the daemon would have logged that number every five
  minutes.

- **`check-vocabulary-membership` reads the corpus in the battery, and all of
  it.** The gate read `$MEMORY_ROOT` and nothing else, and `check-all.sh` has
  never exported it, so from the day the gate landed on 2026-09-01 its corpus
  half printed a skip line and the battery showed PASS over zero notes. It now
  finds the corpus the way the sibling gates do, with the export as the
  override and the configured memory root otherwise, and skips only when
  nothing resolves, which is every CI runner. Its walk had fallen behind the
  vault as well. It walked a hand-kept list of directories under the memory
  root plus a `projects/` sibling, two of the list's three names existed
  nowhere by 2026-09-20, and `standards/`, `calendar/`, `personal/` and the
  root notes sat outside it. The audit now walks the whole vault root, as the
  daemon's index does, and never enters the contract's recall wall, so a
  walled file is never opened. A `scope:` line names each top-level directory
  walked with the notes read in it, so a narrowed walk shows. Read that way,
  the live vault held 2,951 notes on 2026-09-20 and **12 unregistered values,
  all in the operator's own notes: `plan` ×8, `how-to` ×2, `progress` ×1 and
  `proposal` ×1**. Registering a kind is the operator's ruling, made in
  `standards/storage-rules.md`, so the notes are reported rather than edited,
  `--strict` was not loosened, and `check-all` stays red on this gate until the
  operator rules. `check-kind-taxonomy.sh` had the same export-only skip. It
  now prints the gate's new `--report` mode: the same audit, over the same
  notes. `graph_snapshot.py` keeps its own hand-listed walk, because it feeds
  the nightly lint, and drops only its dead top-level `_idea-incubator/` root,
  since the incubator lives under `memory/` now.

- **Two gate descriptions no longer claim what their gates do not do.**
  `CI-Gates.md` said the vocabulary gate's strict run read 0 offenders over
  2,291 notes, a hand run from 2026-09-03 made while the battery's own run
  skipped. It and `check-tracker-schema.py`'s docstring said that gate reads no
  trackers and passes. It reads 295, and fails on 2 findings in files the
  operator owns, which were failing before this change.

- **The walled folder is walled in the tables, not only in the answers.** The
  contract's `recall_exempt_areas` promises `personal/Home/Important Docs` is
  never indexed, embedded or served, and every door to a ranked answer refused
  it. The delete underneath did not, so walling the area dropped the row that
  named each note and kept its text — including in `entities`, which lifts any
  hex-looking run of seven characters or more out of a body as a `commit:`
  reference. The recall-wall tests asked `Search` and `PendingEmbeds` what they
  would serve, and both answered correctly the whole time, which is how this
  survived them; they read the rows now, at the walk, at the notifier's door
  and on an area named over a note already indexed. Two walkers in the Python
  half had no wall. `notes_link_discovery` read walled notes whole, scored
  them, named them in its report, embedded them into
  `~/.local/state/agentm/notes-embeddings.json` and, under `--apply`, wrote
  `[[links]]` into them and tarred them into its backup; it refuses the area at
  its walk now, on the path from the vault root — the root it was getting wrong
  when it wrote the cache that is on disk today, whose every key is missing its
  leading space. `--prune-cache` empties that file of the keys the contract
  walls and the keys naming notes the corpus no longer holds, counted apart,
  loading no model; `--dry-run` reports without writing, an empty corpus is
  refused rather than taken as licence to delete every key, and the rewrite is
  atomic. `vault_lint`'s link-target walk read four kilobytes of every file in
  the vault to harvest `aliases:`, walled ones included. It names a walled note
  without opening it, so a `[[link]]` to one still resolves rather than linting
  as broken; only its aliases stop being link targets, which is the cheaper of
  the two wrong answers.

- **The nightly enrichment leaves the daemon's self-probe alone.** The probe
  writes a synthetic note once a day, asks for it back sideways and leaves it
  behind as the artifact of the check. On the night of 2026-09-17 enrichment
  judged one: it spent a model call summarizing the daemon's own test fixture,
  and the rewrite dropped the `probe:` marker along with `aliases`, moving the
  card to `status: unfiled` at `filing_confidence: low`. The marker is the
  probe's identity rather than a value on it — retirement reads it back off the
  file before deleting yesterday's card, the card gate exempts a probe from
  naming a transport by reading it, and the classifier excludes a probe from
  every measurement by reading it — so a stripped card is one nothing ever
  retires, and the vault would have gained another every night. Two guards now:
  `enrich.SelfProbe` is a pre-gate that refuses any note `note.Parse` calls a
  probe, first in the free set, so it costs no model call and is counted as a
  skip rather than as work still owed; and `probe` joins `carriedFields`, so a
  probe that reaches a rewrite by any other path keeps its marker. The free
  gates are shared with the cheap-tier audit, which therefore stops sampling
  the probe too. Retirement itself is unchanged and deliberately so: the marker
  stays the only thing that authorizes deleting a file, because a cleanup that
  fell back to the tag or the file name would delete on the evidence the design
  rejected. The one live card the pass had already stripped was repaired by
  hand.

- **The battery's runners rotate every variable the isolation helper
  governs.** `run_unit_suite.py` and `scripts/conftest.py` gave each test its
  own engine state directory and recall ledger and named those two themselves,
  while `engine_state_isolation.GOVERNED` held four. So a suite that never
  asked for isolation could still write the operator's `~/.agentm/memory/_meta`
  from inside the battery, which #639 closed only for the suites it named,
  and whatever follows `XDG_CACHE_HOME` still landed in the real `~/.cache`:
  one run of the unit suite under the old runner left 155 vault-lock
  directories there (2026-09-14). Both runners now take the list from the
  helper, so a variable added there is covered in the battery from then on,
  and the unittest runner rotates once before the first test as well, where
  the first class's `setUpClass` runs.
  `test_engine_state_not_leaked` drives each runner over a two-test suite and
  watches every governed variable move between the tests, with the writers'
  resolvers following, rather than reading the runners for the right strings;
  the pytest half skips where pytest is not installed, which CI's runners are.
  `test_storage_device_local`'s default-root test drops
  `AGENTM_DEVICE_LOCAL_ROOT` for its block, as `test_a2_index_invariant`'s
  already did.
- **The battery's lock-taking gates keep their vault locks out of the
  operator's cache.** `vault_mutex` locks a vault by making
  `<lock root>/<sha256 of its real path>/lock` and removes only the inner
  directory on release, so every vault ever locked leaves a hash-named
  directory under the root, `~/.cache/agentm/locks` unless `XDG_CACHE_HOME`
  moves it. Five battery gates lock fixture vaults and moved their engine
  state into a scratch root while leaving the lock root where it was:
  `verify-idle-chain`, `verify-state-routing`, `verify-reflection`,
  `verify-phases` and `verify-memory-roundtrip`. `validate-audit-coverage`
  and `run-ablation-baseline` reach the mutex through the verify scripts they
  drive. Every battery run added sixteen directories to the operator's own
  cache, where one machine's lock root held 182,436 on 2026-09-14; running
  each gate under a throwaway home found the seven. Each now exports a
  scratch `XDG_CACHE_HOME` under a scratch root of its own, and
  `test_engine_state_not_leaked` runs each under a throwaway home with a
  directory seeded where the default lock root resolves and holds the root's
  entries unchanged, as it already does for the dreaming gates and the graph
  snapshot root.
- **The runner's state root follows `XDG_CACHE_HOME`, and a read never makes
  it.** `scripts/runner/state.py` fixed its default root at import from the
  home directory alone and made the directory for every caller, readers
  included, while the other cache-rooted defaults, the vault locks and the
  dream revert log, read `XDG_CACHE_HOME` on every call. So the variable the
  battery's runners rotate moved nothing there: a suite that asked after a
  marker or the last cycle's account left `~/.cache/agentm/runner` under
  whatever home it ran in, the directory the live runner keeps its records in,
  and a test that ever wrote there by the default would have written among
  them. Four suites did, all through readers (2026-09-14). The root reads the
  variable on every call now, as `vault_lock._default_lock_root` does, and
  with it unset the path is the one it always was; the runner CLI's digest,
  the session brief's cycle path and the morning note's runner directory
  resolve the same way; and only a write makes the directory.
  `test_engine_state_isolation` holds the root to the isolated block through
  the resolver, `test_engine_state_not_leaked` demands it of both runners and
  runs the four suites by hand under a home of their own, and the brief's and
  the morning note's suites hold their paths to the runner's resolver.
  `test_machinery_doctor` and `test_session_brief_runner` carry the isolation
  helper now, as the console's and the morning note's suites already did.
- **The console counts the review queue it shows, and says n/a when it cannot
  read it.** `count_inbox()` in `harness/skills/console/scripts/console.py`
  imported `needs_review` without putting the memory skill's scripts directory
  on `sys.path`, and counted the import error as an empty queue. Since
  [#571](https://github.com/alexherrero/agentm/pull/571) moved the count onto
  `needs_review` on 2026-09-06, every console run has reported
  `Inbox: 0 unreviewed entries`. Run against a fixture vault holding two waiting
  notes, it said zero from inside an agentm checkout and from outside one. It
  now resolves the module the way `watchlist_summary()` and
  `heat_policy_report()` do, and a queue it cannot read renders `Inbox: n/a`.
  `test_console.py`'s count passed in the full suite only because an earlier
  test had already added the directory, and failed when run alone. A new test
  rebuilds a fresh process's import state first, so the result no longer
  depends on test order. `orchestration_briefing.py`'s own `count_inbox()`
  never had the gap: that module puts its own directory on `sys.path` as it
  loads. `test_engine_state_not_leaked` now runs the whole of `test_console.py`
  by hand, where [#647](https://github.com/alexherrero/agentm/pull/647) had
  held it to the console's CLI tests until this fix landed.

## [9.24.0] - 2026-09-14

The vault-perfection series lands plans 08 and 09: the vault's root spaces are lowercase, and agentm reads and writes the project shape. `Agent`, `Calendar`, `Personal` and `Projects` became `agent`, `calendar`, `personal` and `projects` beside `standards` in one data run under quiesce, each through a temporary name in a `git mv` two-step, with a gate that keeps the retired spelling out of the code and a runbook written as the run ran it; crickets [v3.38.1](https://github.com/alexherrero/crickets/releases/tag/v3.38.1) shipped first so its resolvers accept both spellings. The resolver finds a task in either layout, one tracker schema holds every tracker behind a gate, captures and traces carry `project:` and `task:`, the projects space has maps, and the night enriches project records after the cards.

### Added

- **A gate keeps a root space's retired spelling out of the code (agentm-vault
  plan 08).** `check-no-title-case-roots` fails on any literal that names
  `agent/`, `calendar/`, `personal/` or `projects/` by its Title Case
  spelling: the path form anywhere (a root before a slash, or closing a path
  after one) and the bare quoted name in code. Comment lines are skipped; the
  wiki, the changelog, every `_harness/` tree, the frozen health fixtures, the
  finished migrations with their tests and any line carrying a
  `root-casing: <why>` marker are allowed and reported as such. `--inventory`
  prints every hit with a count. Registered in the battery and in Linux CI,
  where the same open a case-insensitive disk hides actually fails.
- **The root casing has a migration script.** `scripts/migrate/root_casing.py`
  renames the four roots through a temporary name, one `git mv` two-step per
  root so the index moves with the tree, with a pause between roots for Drive:
  a dry run with a manifest (each rename, its command and its reverse), an
  `--apply` refused unless the root listing still matches, the count is
  confirmed, nothing is staged and no writer is live (the daemon and runner
  jobs, Obsidian, a reflect hook), a `--finish` that checks the listing, the
  index counts, the Obsidian settings, the config keys, the exports and the
  resolvers before writing `agent/memory/.root-casing-complete`, and a
  `--revert` that is the two-step in reverse, refused when the listing or a
  rewritten settings file no longer holds what the run left.
- **`agentm_config.py --set-space NAME REL`** writes `daemon.spaces.NAME`, the
  nested key the root casing changes (`memory` to `agent/memory`, `projects`
  to `projects`), through the tool rather than a hand edit of a file that also
  holds the mail door's credential.

- **A task can live in its own directory, and the resolver finds either
  layout (agentm-vault plan 09).** `resolve_active_plan` looks for
  `tasks/<slug>/plan.md` first and falls back to the flat `PLAN-<slug>.md`
  pair. It returns the pair it always did, plus the tracker beside it:
  `tasks/<slug>/tracker.md`, or `tracker-<slug>.md` beside a flat pair.
  `resolve-active-plan --with-tracker` prints all three, and
  `process_seam.py state-path tracker` resolves the tracker.
- **The tracker has one schema and a module that keeps it.**
  `scripts/tracker.py` renders, parses, creates and transitions a tracker
  (five statuses, one transition table), and writes it atomically, refusing a
  write when the file changed since it was read. `check-tracker-schema` holds
  every tracker in the projects space to the schema and to its place. It
  passes on today's vault, which has no tracker yet.
- **A second SessionStart hook opens a bound session with its project's
  brief.** `project-brief-session-start` prints at most twenty lines: the
  project and task trackers' state and next steps, the last progress lines,
  and the counts of open follow-ups and unfiled cards. With no tracker it
  prints the context hook's plan block unchanged, and the context hook leaves
  that block to it once it is registered. Registering it is a hand step, and
  its `hook.md` has the command.
- **The nightly batch enriches project records after the cards.** The queue
  serves a project's charter and its `decisions/`, `designs/` and `research/`
  notes after the cards, inside the same token line, and pages by position.
  The pass merges its fields and its dated section into a record, keeps every
  field the record carried, writes no filing verdict and never renames the
  file. It never writes a tracker, a plan or a progress log. A card with
  `project:`, and a record, see their project's records first among the
  neighbours. The run record counts records apart from the filing verdicts,
  and the morning note shows that count on nights that merged one.
- **The projects space has maps.** The nightly mocs job writes a map at each
  project's root, `moc-<slug>.md`: its tasks, in flight first by importance and
  the rest folded under the day they closed; its decisions and designs, newest
  first; and its research by bundle. `Projects/moc-tasks.md` lists every
  project's tasks once any exists, and `Projects/moc-projects.md` lists every
  project with its tracker's first State line or its charter's What line. It
  carries what `Projects/index.md` said about the space, so that note can
  retire. The root map lists a Projects map on the night it is first written.

### Changed

- **A feature's state is read and written only in `Projects/agentm/`.**
  `vault_layout.feature_state_candidates()` no longer offers the retired
  `memory/<name>` spelling, so the two watchlists, the settings files and the
  skill-discovery sources resolve to the project on every vault, for readers
  and writers alike. Until now a vault that still had `memory/_watchlist` and
  no project copy had its new entries written there. The adapt-evaluator agent
  wrote skill-watchlist entries to `personal-private/_skill-watchlist/`, two
  renames out of date; it now writes to `Projects/agentm/_skill-watchlist/`.
  `check-memory-root-shape.py` still names a retired location that comes back,
  and the `standards/` spelling of the forward-learning sources file is still
  read as a fallback.

- **Every literal that named a root space now spells it lowercase (agentm-vault
  plan 08).** The daemon's embed scope and default spaces, the door's project
  root, the dreaming binary's calendar and projects space names, the Python
  stack's projects-space probes, `harness_memory`'s default `../projects`,
  the calendar gate, the memory-root consistency gate's sibling name, the
  root-notes gate's owner space, the packaged contract's prose (the block is
  untouched, so the rules hash does not move), the skill's instructions and
  the tests and fixtures that pin these paths, the dreaming-parity fixture's
  `calendar/` directory among them. The retrieval eval keeps the frozen gold
  set's `Agent/...` spelling and folds the first segment at score time, after
  the merge and trims corrections, to the spelling the vault root lists —
  lowercase once the rename has run, the old spelling on a vault it has not
  reached, so the gate reads true on both sides of the data run — with the
  canary path lowercase and compared the same way; the trims remap probes
  with the given root's own listing. The memory-root consistency gate reads
  either spelling of the projects sibling, since a config on the far side of
  the rename names the same directory. The root map's `Calendar` and
  `Projects` headings stay Title Case: they are headings, not paths, and carry
  the marker. The exact-name probes keep their job with a new reason: a
  directory still spelled the retired way is not the root space, so a vault the
  rename has not reached reads as unrenamed.
- **Last night's enrichment no longer holds tonight's.** The fleet ceiling
  counts a job's last reported cost for 20 hours from the start of the cycle
  that ran it, not 24. At 24 hours the batch, about $22 a night against the $5
  default, could not start within a day of its last start, so each night's run
  began later than the night before until one fell past 06:00 and that night
  had no batch. Twenty hours is the day less the four-hour night window. The $5
  ceiling still holds a second paid run inside the same night, which a higher
  ceiling would not: the batch's own limits start again on every run.
- **Traces and Stop-hook cards carry `project:` and `task:`, and recall
  favours the session's project.** A bound session's traces and Stop-hook
  cards are stamped from the repo's `project.json` and the active plan, and
  the opening brief asks the session to pass both when it captures. Both
  recall arms damp every note the session's project does not match to ×0.80,
  so a matching card ranks ×1.25 against an equal one. A session with no
  binding ranks as before, and `agentmd search -project` carries the binding
  to the daemon.
- **The readers take both task layouts, and the index reads a progress log by
  its head.** Queue status, the plan graph, the context hooks and the doctor
  find a task directory as well as a flat pair. The index reads the first
  88,192 bytes of a progress log, as the in-process arm already did, and ranks
  notes under a project's `completed/` at ×0.30 by their path segment.

### Fixed

- **`check-memory-root-shape` tolerates the root casing's marker.** The data
  run writes `agent/memory/.root-casing-complete` beside the other data runs'
  markers, and the first battery after the run named it as a loose file in
  `memory/`; the gate's ignorable set now lists it, as it lists the card
  backfill's and the maps run's (agentm-vault plan 08, found by the battery
  after the data run).
- **`recent-wiki-changes` lists the registry on a machine with no vault.** The
  memory-root trims moved the repo registry to the engine state directory, but
  `scripts/recent-wiki-changes.sh` and its PowerShell twin still exited 1
  whenever no memory root resolved, and still placed the registry at
  `<vault>/_meta/repos.json` in their comments and in the message for an empty
  registry. Both now list the registry with no memory root, and the message
  names `~/.local/state/agentm/repos.json`. A memory root that resolves is
  still exported, because a vault's legacy `_meta/repos.json` is read beneath
  it while it is the only copy, and one that is set but is not a directory
  still skips. When `repo_registry.py` cannot select a storage backend, the
  scripts relay its skip marker and exit 1.
- **The routing conformance check reaches the backend it is handed, and leaves
  the caller's registry alone.** Since the memory-root trims, the repo registry
  has lived in the engine state directory whichever backend is active.
  `check_routing_repo_registry` therefore passed for any backend at all, and
  outside the battery it rewrote the registry in the caller's engine state
  around a register and an unregister. It now proves what remains of V5-6's
  LC-4: while a backend holds the only registry copy, the legacy
  `_meta/repos.json`, `repo_registry` reads and writes it there. The check
  seeds that copy through the backend's own verbs inside an empty engine state
  directory of its own, and fails unless every write lands in the backend's
  copy and the engine state ends without a registry.
  `test_storage_conformance_negative.py` holds it to that with a backend whose
  `exists` hides its registry, a backend that records its writes, and a caller
  whose engine state already holds a registry. The seam design gains the
  amendment the move never got.
- **Tests no longer write the operator's recall ledger.** Four suites reached
  `prompt_submit()` without mocking `record_recall`, and the ledger resolves to
  `~/.cache/agentm/telemetry/recall-history.jsonl` unless
  `$AGENTM_RECALL_HISTORY` says otherwise, so every battery run and every hand
  run of them appended fixture rows. By 2026-09-13 the live ledger held 7,756
  rows naming the fixture slug `zorbulax`, and because `record_recall` prunes
  the file in place, a run could drop real rows too. The battery's runner and
  `scripts/conftest.py` now give every test a ledger of its own beside its own
  engine state directory. `engine_state_isolation` governs the variable as
  well, so a hand run of a suite that calls `isolate_module(globals())` is
  covered, and `test_recall_temporal` now calls it. `episodic_trace` reads the
  ledger through the same override. `test_engine_state_not_leaked` runs the
  four suites by hand under a throwaway home and asserts that a seeded ledger
  keeps its bytes and its mtime. The fixture rows already in the live ledger
  are left for the operator to remove.
- **The enrichment dry run counts the cards and the project records apart, and
  sizes the night from where the cursor resumes.** Plan 09 queued the project
  records after the cards, and `--dry-run` went on reporting the whole queue as
  cards: on the live vault of 2026-09-13 it said `503 card(s) under
  Agent/memory/procedural/, Agent/memory/semantic/` for 211 cards and 292
  records. The summary line now names both counts. Its deep · light · unchanged
  sizing walked every path sorting after `--after`, while the lister the night
  pages with walks the queue by position. The two agree only while every card's
  path sorts before every record's, as the live `Agent` root does under
  `Projects`; a memory root sorting the other way made a cursor on the last card
  size nothing at all, and a cursor on a record size the cards the night had
  already passed. The sizing now starts at the position the lister would page
  from, and both halves are pinned against the page the queue would serve.
- **The morning note no longer gives a stale cycle's reason for a step that did
  not run.** The runner writes `last-cycle.json` when a cycle ends, and the note
  runs inside a cycle, so it read the cycle before its own. On 2026-09-13 that
  cycle had started at 01:52, before the window opened, and the note said
  enrichment did not run because it was outside the window. The cycle the note
  ran in had held the batch at the budget ceiling, and the next one ran it. A
  reason now counts only from a cycle that started inside the night's window,
  apart from `disabled` and `watchdog-stop`, which a cycle reads before it looks
  at the window. Any other step reads `no reason on record for the night`.
- **The morning note no longer drops a run for the length of its timestamp's
  fraction.** agentmd writes a run's `at` the way Go writes any time, with the
  fraction's trailing zeros trimmed, so the fraction runs from one digit to
  nine. The note read it with `datetime.fromisoformat`, which before Python
  3.11 takes three digits or six, and macOS's own `python3` is 3.9. A run whose
  `at` failed that parse fell out of the note without a word, and its judged,
  failed, verdicts and spend fell out with it. On 2026-09-13 the note read 61
  judged over two runs and missed a third, which had judged 5 more, merged 4
  project records and spent $3.16. On a clock that gives microseconds about
  one run in ten was at risk, and on one that gives nanoseconds nearly every
  run was. The note now cuts or pads the fraction to six digits before it
  parses, and a timestamp that still does not parse is left out as before.
- **A revert no longer loses what was written after its run.** `--revert` on the
  card backfill and on the maps and root notes migration wrote each saved copy
  back, and deleted each file the run had created, whatever the file held by
  then. A revert after a night would have dropped the cards it re-enriched and
  the lines appended to the moved day note. The revert log now records what
  each stage wrote. A revert checks every file before it writes anything, and
  each stage again under its lock. When a file no longer holds the run's bytes,
  the revert names each such file and restores nothing. A run journaled before
  this change, as both live runs of plans 06 and 07 were, is checked against
  the plan its dry run recorded, which holds the same digests.
- **A second dry run of the maps and root notes migration plans nothing.** Over
  the migrated vault it was refused. Each note the operator's ruling pinned
  still had to hold its exact count of links to `Home` or `Filing`, and after
  the run it holds none. A pinned note with no link to a retired note now counts
  as done, and the dry run lists it. One holding any other count still refuses.
- **A type's map no longer outlives its type.** When a memory type fell below
  the page floor, the dreaming pass stopped regenerating its page and left it in
  place, and the maps gate failed on it with nothing to repair it. The pass now
  removes the page it wrote for that type, through its journal, which keeps the
  page's bytes, and `moc-memory.md` lists the type's notes in full. A page
  without `type_of_members` for that type is left alone, and nothing is removed
  when no note is typed at all. The dreaming journal gained a delete for this.
- **A day of prose counts, and a day holding only the daily template does
  not.** A week or month review counted any facet note, so a diary day written
  in prose produced a review reading `(0)`, and a daily note opened from the
  template and never written in would have produced one too. A facet note now
  counts when it holds a timed entry or prose beyond the template, and a day of
  prose alone is listed without an entry count.
- **`check-root-notes` reads five link forms it missed.** A retired link after a
  longer backtick fence or a tilde fence holding a three-backtick line, in
  `[t](<Filing.md>)`, in `[t](Filing.md "title")`, or between escaped backticks
  now fails the gate. The fence helper that the maps migration, lint and the
  Python dreaming cycle share now pairs a fence by its character and length, so
  a link inside a longer or tilde fence is no longer a false finding.
- **Tests no longer write graph snapshots into the machine's device-local
  root.** `graph_snapshot.py` fixed its root, `~/.agentm/memory/_meta`, when it
  was imported, with no override. Eight suites that lint, dream or rebuild a
  snapshot left a directory there for every fixture vault, in the battery and on
  hand runs alike: 77,431 directories and 2.4 GB on one machine by 2026-09-13,
  with the real vault's snapshot among them. The root is now read on every call
  from the device-local backend's resolver, so `AGENTM_DEVICE_LOCAL_ROOT` moves
  it with the device-local root, and `engine_state_isolation` sets that variable
  for every test it governs. The five suites it did not govern now call it. The
  nested-layout snapshot test moved above its file's `unittest.main()` guard,
  where a hand run reaches it. Two battery gates that run the dream cycle,
  `verify-dreaming.sh` and `verify-auto-org-meters.sh`, moved the engine state
  directory into their scratch root and not the device-local root, so each
  battery run added two more directories; both now export
  `AGENTM_DEVICE_LOCAL_ROOT` there too. `test_engine_state_not_leaked` runs all
  eight suites and both gates under a home of their own to prove the default
  root is left as it was. The directories already on a machine stay until they
  are removed by hand.

### Internal

- `test_model_effort_routing_refresh` snapshots `sys.path` and `sys.modules`
  around the module and puts both back after it. The crickets maintenance
  engine it drives loads agentm's scripts through that plugin's bridge, which
  puts the checkout it resolves — the conventional clone at
  `~/Antigravity/agentm`, not the tree under test — at the front of `sys.path`
  and swaps its modules in, so every later module that imported `promote` or
  `harness_memory` by name got the other checkout's copy. Found by the root
  casing, where that clone still spelled the roots the old way and two
  projects-layout tests failed only in the full local run; CI, with no clone
  and no crickets sibling, never saw it.
- A test holds `Run` to handing the root map the year maps the calendar job
  plans the same night. Replacing that list with nothing had left every test
  green.

## [9.23.0] - 2026-09-13

The vault-perfection series lands plan 07: the maps are named for what they map, and one root note carries the write-authority table. The dreaming pass writes a root map and a memory map, paginates a type's map inside itself, and writes a map beside each calendar year; `Home.md` retires, `Filing.md` folds into `index.md`, and three gates hold the shape once the maps data run has run ([#620](https://github.com/alexherrero/agentm/pull/620)). A calendar review links the facet notes it is built from instead of the bare-date day index the design dropped, and the migration's ledger step restores what the night owed ([#622](https://github.com/alexherrero/agentm/pull/622)). Plan 06's two code leftovers ride along: `repair_excerpts` stops writing a field the card retired, and the retrieval gate counts the flipped questions it does not name. The stale `_n1_handoff/` pair leaves the repo ([#608](https://github.com/alexherrero/agentm/pull/608)).

### Added

- **The root map and the memory map.** The dreaming pass writes
  `memory/mocs/moc-root.md`, the agent's entry point, listing every area's map,
  and `moc-memory.md`, which maps every memory type: a type with a page by its
  link, a smaller one with its notes in full. Each is rewritten only when what
  it lists changes (agentm-vault plan 07).
- **A map for each calendar year.** `Calendar/moc-calendar-YYYY.md` sits beside
  every year that has a facet note and lists each facet note of the year, newest
  first under a heading per month.
- **Three gates hold the new shape.** `check-root-notes` holds `Home.md` and
  `Filing.md` retired, nothing linking to either, and `index.md` carrying the
  write-authority table once. `check-calendar-root` holds the calendar root to
  years and their maps. `check-class-directories` holds `mocs/` to the three
  named maps and the type pages past the threshold, never a numbered page. Each
  reports until the maps data run writes its marker, and enforces after it.
- **The maps data run.** `scripts/migrate/maps_and_root_notes.py` records a
  plan with a manifest line per deletion, applies it through the revert log,
  checks every post-condition before it writes its marker, and reverts.

### Changed

- **A calendar review links the day's facet notes.** Its day lines linked the
  bare-date day index, which the design dropped and which a day note that
  arrived by a move never gets, so the link dangled. Each line now links the
  facet notes the review is built from, and the recorded parity text is edited
  to match.
- **The maps migration's ledger step restores what the night owed.** The how-to
  told you to forget every card the run rewrote after the rebuild, which undid
  the rebuild. It now forgets only step 2's pending targets.
- **A type's map paginates inside itself.** Past `moc_split_at`, a page holds
  its members in sections instead of spilling into `workflow-2.md`, and
  generated maps no longer carry `group:`. `needs-review.md` links the root map,
  and `check-memory-root-shape` names a loose `Home.md` once the maps data run
  has gone.
- **`repair_excerpts` reports what it cannot verify.** An excerpt whose edges
  cannot be checked against its transcript is reported and left as it is. The
  pass no longer writes `excerpt_edges_unverified`, a field the card retired,
  and `--only` goes with the marks.
- **The retrieval gate counts what it does not name.** The paired comparison
  names six flipped questions and says how many more there are.

### Removed

- **`moc_generator.generate()`.** It wrote the retired `_moc/<kind>.md` pages
  with a `[[Home]]` backlink, and nothing called it any more. The command runs
  `--standards` and `--arcs`, and asks for one of them.
- **The stale `_n1_handoff/` pair.** `_n1_handoff/PROMPTS.md` and
  `_n1_handoff/prompts.json` were the overnight run's handoff pack, committed
  by mistake twice. Since [#607](https://github.com/alexherrero/agentm/pull/607)
  moved the pack out of the checkout, nothing writes there. The pair is
  deleted, and `/_n1_handoff/` is ignored so the old path cannot be committed
  a third time.

## [9.22.0] - 2026-09-12

The vault-perfection series lands plans 05 and 06: the memory root holds two folders and nothing loose, and every card takes the card's shape. Plan 05 folded the always-load pen into `standards/`, moved the voice rules there and agentm's feature state into its project space, and took the engine's own state out of the vault, with every reader resolving the new home first ([#602](https://github.com/alexherrero/agentm/pull/602)); the voice library stays in the vector arm's scope after the move ([#603](https://github.com/alexherrero/agentm/pull/603)). Plan 06 gave every class card one field order, written by every writer, brought to the corpus by a backfill that calls no model, and held by three gates that now enforce it ([#604](https://github.com/alexherrero/agentm/pull/604)); the backfill rewrites only live links, so a project record keeps the names it was written with ([#605](https://github.com/alexherrero/agentm/pull/605)). The tier audit names what failed and stops when every call fails the same way ([#600](https://github.com/alexherrero/agentm/pull/600)), and the doctor sees a resident binary that predates the daemon source ([#601](https://github.com/alexherrero/agentm/pull/601)). The overnight run's handoff pack stays out of the checkout ([#607](https://github.com/alexherrero/agentm/pull/607)), and the daemon reference cites the code where it sits now ([#606](https://github.com/alexherrero/agentm/pull/606)).

### Added

- **The doctor sees a resident binary that predates the daemon source.**
  `check_install_head` asks whether the clone has the code that shipped, which
  is the whole answer for the Python half, since the hooks and skills are
  symlinks into the clone. The Go binary changes only when someone rebuilds
  it, so a commit touching both halves half-deploys. `check_install_binary`
  reports the two ways that goes wrong: the newest commit touching `daemon/`
  is newer than the binary, so a rebuild is owed; or the running process is
  older than the binary, a rebuild without a restart, where `agentmd status`
  still prints OK from the old process. Reported, never repaired, like every
  doctor row.

### Changed

- **Every card takes the card's shape** (agentm-vault plan 06, the card
  backfill). The class directories other than `mocs/` read in the order
  agentm-vault § The card decided — what you read first, what the machinery
  reads last — and every writer of a class card writes that order: one
  definition in the toolkit (`card_shape.py`) and one in the daemon
  (`internal/cardshape`), held equal by a test. The capture door stops
  writing `altitude` and grows a taken name by the note's own words instead
  of `-2`; the filing engine does the same instead of `~dup`. The enrichment
  compose lets the retired fields go and folds `captured` into `created`;
  save.py writes no `altitude`, `always_load` or empty tag list, and `group`
  only for a project-space entry. `scripts/migrate/card_backfill.py` brings
  the corpus to the shape without a model call (dry run by default; `--apply`
  against the recorded plan and a confirmed count, through the revert log):
  deterministic stamps, the retired fields dropped, counter slugs renamed with
  their links rewritten in the agent's notes and the calendar (a project-space
  record keeps the names it was written with, and a path is repointed only when
  it names the renamed note's own class directory), and the six empty
  opinion-lane directories removed.
  It names what it stamped in `backfilled:`, never writes `enriched_by` or
  `enriched_at`, and re-records the night's standing refusals under the
  rewritten cards' keys. `check-card-shape`, `check-class-directories` and
  `check-no-empty-tags` join the battery and enforce once the backfill's
  marker exists. vault_lint accepts an ISO timestamp in `created`; the
  ingest sweep's restamp no longer follows `captured` into `created`. The
  dreaming parity recording's two copies after-texts move `slug:` into the
  machine block, on purpose.

- **The memory root holds two folders and nothing loose** (agentm-vault
  plan 05, the memory-root trims). `agent/` is `diagnostics/` and
  `memory/`; `memory/` is the six classes. The always-load pen folded into
  `standards/user-preferences.md`, the file you write;
  `standards/security-and-secret-governance.md` is drafted from the
  standing constraints; the nine voice rules moved to `standards/voice/`;
  `standards/moc-standards.md` is generated. The two watchlists, the three
  settings files and `forward-learning-sources.json` are agentm's feature
  state and live in `Projects/agentm/`. `.heat.json`, `.lifecycle.json`,
  the repo registry and the dream exhaust left the vault for the engine
  state directory; `_meta/` retired with its how-to twin folded into
  `index.md`; the empty `desk/` went. Every reader and writer of a moved
  file resolves it through `vault_layout.py` (the toolkit) — the new home
  first, the retired one as the fallback, the new home when neither exists
  — on the Python side, and the daemon's decay reader and the dreaming
  binary take the engine directory first on the Go side
  (`index.OpenWithSidecar`, `PlanLifecycle`'s `sidecarDir`). `save
  --always-load` files a pinned entry into its class; the heat policy
  reports but never recreates the pen; `repo_registry` reads and writes the
  engine store (`repos.json`), the vault's `_meta/repos.json` only while it
  is the sole copy. `scripts/migrate/memory_root_trims.py` moves a live
  vault (dry run by default, idempotent); `check-memory-root-shape` joins
  the battery and enforces the shape once the moves have run. The
  session-start hook's transparency line carries the tier's byte count.
  The retrieval gate remaps the gold set's voice-rule and settings-file
  paths through the move. The doctor's `items_source` pointer is checked
  against the vault, where the project space is.
- **The voice library stays in the vector arm's scope.** The first retrieval
  gate after the move read five gold questions flipping to a miss: the nine
  voice rules had left `Projects/` for the vault-root `standards/voice/`,
  which the daemon's default embed scope did not name, so the dense arm
  could no longer reach notes the lexical arm still served first. The
  default scope names `standards/voice` beside `Projects` and `Calendar`;
  the rest of `standards/` stays out, since the loader reads the rule files
  whole every session.

- **The tier audit names what failed, and stops when every call fails the
  same way.** The first live run of `agentmd tiers --audit` failed thirty
  cheap-tier calls on a lapsed CLI login, and the report could only say a
  tier could not be reached. The report now names each sample it could not
  score, with the tier and the reason (up to five); five excluded samples
  in a row stop the run (`tiers.MaxFailuresInARow`, the enrichment batch's
  own fuse), and the stop is named in the verdict and the run's record. The
  per-call line, shared with `agentmd enrich`, carries a failed call's
  reason.

### Fixed

- **The overnight run's handoff pack stays out of the checkout.** `n1_run.py`
  wrote the batch's pack to `<cwd>/_n1_handoff/`, and the nightly
  `n1-overnight` job runs with `--cwd` at the live clone, so every run
  rewrote two tracked files there. When crickets' handoff marker changed the
  rendered bytes, the clone went dirty and a deploy stopped on it. The pack
  now goes where `/handoff-pack` keeps packs: `n1-handoff/` under the
  project's `_harness/` in the vault, through
  `harness_memory.harness_state_dir()`. With no vault, that resolver answers
  the checkout's own `.harness/`, so the pack goes to `n1-handoff/<project>/`
  in the engine state directory instead. The destination is resolved before
  dispatch, the run's report names it (`handoff_dir`), and a test fails if
  the pack is aimed inside the checkout.

### Internal

- **The daemon reference cites the code where it sits now.** Thirty of the 69
  file:line citations in `wiki/reference/Memory-Daemon.md` had drifted from
  the symbols their sentences name; each points at its current position on
  main, and no prose changed.

## [9.21.0] - 2026-09-11

The vault-perfection series lands its first four plans, and the night runs. The AgentM Vault design was decided across seven sessions and approved as final ([#576](https://github.com/alexherrero/agentm/pull/576) through [#582](https://github.com/alexherrero/agentm/pull/582)); plans 01 to 04 then cleaned the vault, purged the residue on the operator's ruling, made every writer land the same card, and put the nightly enrichment batch under a window, a token line and one morning note ([#586](https://github.com/alexherrero/agentm/pull/586), [#588](https://github.com/alexherrero/agentm/pull/588), [#589](https://github.com/alexherrero/agentm/pull/589), [#590](https://github.com/alexherrero/agentm/pull/590)). The first supervised batches taught the night to load no MCP servers into a call, to ask only for what its judge accepts, to count what a call adds, to write a refusal down, and to keep the facts a pass cannot know ([#591](https://github.com/alexherrero/agentm/pull/591) through [#597](https://github.com/alexherrero/agentm/pull/597)); a model now judges the cheap tier's audit ([#598](https://github.com/alexherrero/agentm/pull/598)). `MEMORY_VAULT_PATH` becomes `MEMORY_ROOT`, one meaning, both names exported for one release ([#599](https://github.com/alexherrero/agentm/pull/599)). The doctor sees a checkout that is missing merged work ([#587](https://github.com/alexherrero/agentm/pull/587)). The Python FastMCP memory server, long superseded by the Go daemon, is gone.

### Added

- **`agentmd tiers --audit`** — the cheap-tier audit for the light pass
  ([agentm-vault](wiki/designs/agentm-vault.md) § Dreaming, amended). It
  draws a seeded sample of the cards the current pass has judged on the
  strong tier, asks both tiers the light-pass question under identical
  conditions through the enrichment `Caller`, and has a judge —
  `claude-fable-5-1` unless `--judge` says otherwise — say whether the two
  answers would file and rank the card the same way, with a reason the
  report keeps on every disagreement. The cheap model comes from `--cheap`
  or `daemon.cheap_model` and is never defaulted. The command projects
  three calls per card and an estimated cost, stops unless `--yes` is
  passed, saves a qualification to the tier table only at the
  pre-registered bar (90% over at least 25 judged samples), and records
  every run to `tier-audits.jsonl` beside `enrich-runs.jsonl`.
  `tiers.Agrees` now takes the sample and returns a verdict with a reason,
  `tiers.CanAudit` refuses a pinned job or a missing model before anything
  is drawn, and a saved qualification names its judge.
- **The night stops re-paying for answers it already has.** A card whose
  response a post-gate rejects is left exactly as it stood, so it carries no
  enrichment stamp, so eligibility offers it again the next night — nineteen
  cards did that in a single run on 2026-09-11, seventeen refused by the
  grounding judge and two by the alias-vocabulary gate, at two model calls
  apiece. A sixth pre-gate now reads a refusal record
  (`enrich-refusals.jsonl`, beside `enrich-runs.jsonl` in the engine state
  directory) and declines those cards for nothing. It is keyed by
  `Fingerprint.Key` itself — the same function the idempotency gate calls,
  passed in rather than written twice — so a card returns when its body
  changes or the prompt does, which is when it is genuinely owed another look.
  Only a rejection that named a claim is recorded: a judge that could not
  answer, or one that refused without saying why, leaves no row, because
  otherwise one lapsed login would blacklist every card that hour touched.
- **`GatesVersion`**, a version over the post-gates' own wording, deliberately
  outside `PassVersion`. Sharpening the judge's question invalidates the
  refusals alone — one night re-judging the refused set — where folding it
  into the pass version would re-owe the deep pass to every card in the vault.
- **The pasted context payload is layout-free, and every copy of it is derived**
  ([agentm-vault](wiki/designs/agentm-vault.md), landing group 11a).
  `templates/agentmemory-context.md` names `index.md`, `standards/` and
  `moc-projects.md` — three things that survive every landing group — and no
  folder that a migration moves. The map has been the payload's failure mode
  every time: three chat surfaces served a July layout for two months, because
  a surface that looks for a folder that is not there finds nothing, says
  nothing, and answers from its own knowledge instead.
- **`check-payload-layout-free`** — nine retired names the template may not
  carry. Case-sensitive, so the card guide can still explain `agent/archive/`
  while `Agent/` stays out. The September template is pinned as a fixture and
  the gate is tested rejecting all nine.
- **`check-payload-parity`** — each copy of the payload equals its render, by
  sha256. Both copies were hand-kept until now and both had drifted: the
  Antigravity rule and the template had become different documents, and
  `~/.gemini/GEMINI.md` was still teaching the July map. The gate caught the
  second on its first run.
- **`/memory payload`** — prints the body and the surface list, `--write`
  regenerates both derived copies, `--check` runs the parity gate. The doctor
  gained a row per copy carrying its hash and naming the one that differs.
- **The AgentM Vault design** ([#576](https://github.com/alexherrero/agentm/pull/576) through [#582](https://github.com/alexherrero/agentm/pull/582)) — the
  vault-perfection series' successor to Filing v2, decided in seven sessions
  (layout and card; initial capture; dreaming and where the tokens go; projects
  and tasks as memory; consolidation, retirement and forgetting per space; one
  memory across every surface; the close) and approved as final, then
  translated to fourteen parts and sequenced into fourteen named plans in the
  vault harness. Filing v2 gains a pointer to it; `Designs.md` shows it Final.
- **A purge population is re-selected on the day it runs** ([#588](https://github.com/alexherrero/agentm/pull/588), plan 02).
  `purge.py` gains a `POPULATIONS` table — each residue shape's title, ruled
  count, claimable class directories and predicate — and a `CLAIM_ORDER`, so a
  path belongs to exactly one population and the counts still add.
  `select --population <A-F> [--expect-count N]` re-selects against today's
  corpus, writes the manifest `apply` consumes, prints the fresh count beside
  the ruled one, and exits 4 when they differ. The predicates were calibrated
  against the ruled rows rather than guessed: they reproduce every row of B–F
  and 291 of manifest A's 292. 627 notes were purged on the operator's ruling,
  each apply hash-verified and count-confirmed with a journal entry naming its
  manifest; the classes went 836 → 210, and every purged file still lives at
  the vault commit taken first.
- **The tally template is refused at both write doors** ([#588](https://github.com/alexherrero/agentm/pull/588)).
  `filing_engine.decide()` raises `RefusedTally` before it resolves a type, and
  `capture.Do()` refuses right after the empty-text check, so a worktree still
  running an older miner cannot land one. The corpus scorecard gains a
  `residue` line — the six shapes plus `status: proposed` and
  `status: deleted` — reading zero, from a `residue_shapes` module the nightly
  reader and the operator-only purge lane both import, so the scorecard still
  cannot reach a delete.
- **The Go door writes the card** ([#589](https://github.com/alexherrero/agentm/pull/589), plan 03). `memory_capture` gains
  `summary`, `why`, `importance`, `related`, `project` and `task`;
  `instructions` is accepted but unpublished, beside `probe`. Status is
  derived, never asserted: a caller-named type plus a `why` lands `active`,
  everything else `unfiled`. The session trace becomes the handoff record —
  `## Asked`, `## Outcome`, `## Captured`, `## Recalled`, `## Candidates` — in
  the session's own words at no model cost, and the miner files a card only
  for a HIGH candidate. `ingest_staged` joins the ranker's wall in both arms.
- **The night** ([#590](https://github.com/alexherrero/agentm/pull/590), plan 04). A job manifest may carry a `window` and
  an `order`, so the four nightly steps run inside `02:00–06:00` in the order
  each reads what the last wrote: enrichment, the dreaming binary, the Python
  cycle, the scorecards, then the morning note and the email that carries it.
  The enrichment batch reads its model from `agentmd tiers`, spends against a
  token line per night with a 250-call guard, records usage from
  `claude -p --output-format json` into `enrich-runs.jsonl`, and queues only
  the cards in the contract's class directories. One prompt with two shapes:
  the deep pass is handed five neighbours and returns `related` from them and
  `importance_proposed` against the contract's rubric, never `why`; the
  Evidence block survives byte for byte, an edited `importance` is never
  overwritten, and body content is added only under `## Added by dreaming`.
  The dreaming binary runs nightly, and promote reads a trace's `## Captured`
  and `## Candidates` into semantic candidates.
- **One morning note** ([#590](https://github.com/alexherrero/agentm/pull/590)) — `<memory root>/diagnostics/morning/YYYY-MM-DD.md`
  with a `latest_morning_note.md` mirror: what ran, what needs you, the corpus
  in one line, and spend, each left out when empty. It is the daily email's
  body and the session brief shows its first section. It holds the night to
  the operator's numbers rather than a hand run's flags, with a test pinning
  its copy of the constants to the Go ones, and it reads coverage a second
  time after a pause when the first answer says nothing is eligible over a
  corpus that holds cards ([#593](https://github.com/alexherrero/agentm/pull/593)).
- **The doctor sees a checkout that is missing merged work** ([#587](https://github.com/alexherrero/agentm/pull/587)). The
  `install-head` row asks whether `origin/main` is an ancestor of HEAD, which
  stops being true exactly when the tree running every hook, skill and
  scheduled job lacks commits that have landed — the case a tag comparison is
  blind to and the local-`main` comparison misnamed. Found the day after
  plan 01, when a stale tree's nightly job re-created a directory the plan had
  removed.

### Changed

- **The faithfulness judge sees the card the enricher was shown.** Its source
  was the body with the frontmatter stripped, while the enricher is handed the
  whole card and told every claim must trace to it — so a proposal naming the
  card's own `source_id`, `lifecycle` or capture date was refused for
  asserting what the judge could not see. Three of the nineteen refusals above
  were that and nothing else. The judge now keeps the frontmatter, less the
  fields the pass writes itself (`passWrittenFields`): on a card already
  enriched, its `title`, `summary` and `tags` are its own previous answer, and
  handing those back as source would let one pass's hallucination ground the
  next pass's restatement of it. A card with no stamp has no previous pass, so
  all of its frontmatter is the capture's and all of it is evidence.
- **The morning note says how many cards stand refused**, in the enrichment
  row and in the headline, with how many the night skipped free rather than
  judging again. A refused card leaves nothing on disk to notice, so a growing
  refused set was invisible; silence on this line now means none stand rather
  than nobody counted.
- **`MEMORY_VAULT_PATH` has one meaning, and a name that says it:
  `MEMORY_ROOT`.** The variable names the memory root — the directory holding
  `memory/`, `personal/`, `projects/` and `desk/`, `<vault>/Agent` on the
  shipped layout — and every consumer that reads it has joined those spaces
  onto it since the 2026-08-10 split. Two readers took it as the vault root:
  `harness_memory.vault_path()` returned the same export it gave
  `memory_root()`, so under any live export the corpus-write gate,
  `notes_link_discovery` and `vault_lint` were rooted one level too deep; and
  the daemon's `config.Load` set its vault path from it, so under the runner
  the nightly batch built its queue at `<memory-root>/Agent/memory/…` and
  found nothing to judge (“unreadable 183”, the morning note's coverage line
  reading “not measured”). Both now derive the vault root by taking the
  configured `plugins.obsidian-vault.memory_root` off the export's end, and
  treat an export that does not end in it as a flat layout — both roots at
  once, never a fall-through to the config's own `vault_path`, so a scratch
  export stays hermetic. The daemon's `vault_source` says which variable
  spoke and that it was read as the memory root. Every reader in this repo
  accepts both names, the new one winning; the four memory hooks, the runner
  and `recent-wiki-changes` (which exported the bare vault root until now)
  export both, because crickets' installed plugins still know only the old
  one. `MEMORY_VAULT_PATH` is deprecated with the same meaning and is removed
  one release after 2026-09-11. The workarounds that existed only because of
  the split are gone: `enrich-nightly.yaml` no longer runs `agentmd` under
  `env -u MEMORY_VAULT_PATH`, and the corpus scorecard no longer strips the
  variable before asking the daemon. The `env -u` guards in the verify scripts
  stay, and now drop both names: those are hermeticity, not the split.
- **`install.sh` / `install.ps1` render the Gemini managed section** rather
  than copying the Antigravity rule file into it. One renderer,
  `scripts/payload_render.py`, feeds the tracked rule, `~/.gemini/GEMINI.md`
  and `/memory payload` — which is what makes comparing their hashes mean
  anything. The tracked rule is always rendered without a capture address; the
  machine-local copy carries one when the engine config has it.
- **`how-to/Use-AgentMemory-In-Any-Agent.md` and
  `reference/AgentMemory-Context-Payload.md`** rewritten to the layout-free
  payload, the email door and the four checks that prove a paste took.
- **The eager enrichment trigger retires; enrichment is a nightly batch**
  ([#589](https://github.com/alexherrero/agentm/pull/589)). The per-note model call that was never attached to a running
  daemon is gone; eligibility moves from status to stamp, with three guards on
  what a pass may not touch — `why`, the Evidence block, and an `importance`
  somebody edited.
- **The Python cycle shrinks to what has a reader** ([#590](https://github.com/alexherrero/agentm/pull/590)). It reads,
  reports and proposes, and changes no note: the contract (fail-closed), the
  meters, lint as a report, dedup at 0.92 and contradiction triage as
  needs-review sections, facet promotion as proposed facets. Retired, each
  checked for callers first: the lifecycle stage, tidying, compression, the
  lint repair lane, the opinion supplement, insight generation and
  qualification, the sampled audit, entity rollups, stub synthesis, the
  unfiled drain, the confirm-and-revert path, and crystallization staging. The
  dreaming scorecard and the daily digest job retire with the morning note's
  arrival.
- **The enrichment call loads no MCP servers** ([#591](https://github.com/alexherrero/agentm/pull/591)).
  `--strict-mcp-config` travels with an empty `--mcp-config`, held together by
  a test. The operator's servers were four fifths of a call's baseline input —
  113,509 tokens down to 30,783 — most of what a night spent before the first
  note was read.
- **The prompt asks for what the judge accepts, and the line counts what a
  call adds** ([#592](https://github.com/alexherrero/agentm/pull/592)). `body` is written only when the card and a neighbour
  between them state something the card alone does not, every sentence
  traceable, no inference; four cards had drawn four refusals under the old
  invitation to infer. The token line counts input, cache writes and output,
  not cache reads — the old line stopped a night after nine cards, bounding
  one constant re-read twice per card.
- **The night's line is one number: two million tokens on either tier**
  ([#595](https://github.com/alexherrero/agentm/pull/595)). `StrongTokenLine` moves from 1,000,000 to 2,000,000; the job
  template, its live copy and the morning note's `OPERATOR_LINES` say the
  same. The nightly job is registered and on as of 2026-09-11.

### Removed

- **The Python FastMCP memory server** — `memory_mcp_server.py`,
  `memory_mcp_tools.py`, `memory_mcp_shim.py`, `memory_mcp_doctor.py`, their
  four test files, `verify-mcp-surface.py` and its gate, both launchd plists,
  `how-to/Stand-Up-Memory-MCP-Server.md`, and the `fastmcp` / `mcp` pins in
  `requirements.txt` and three workflows. The Go daemon has served the two
  memory tools since it took port 7821, and
  `daemon/internal/mcpsrv/surface_test.go` is what pins that surface now. The
  server had no live caller and its own doctor failed by construction against
  the daemon.


### Fixed

- **Enrichment keeps the facts it cannot know** ([#596](https://github.com/alexherrero/agentm/pull/596)). The first
  full-corpus run dropped frontmatter a pass has no way to re-derive — `slug`
  on 104 cards, `group` and `always_load` on 40, the mining provenance on 19,
  `superseded_by` on 2 — leaving a memory with no lineage and a red
  `check-vault-frontmatter`. Every such key is carried now; `altitude` and
  `aliases` stay dropped deliberately, each with a test saying so. The 103
  notes already written were repaired in place from the journal's own
  `previous` bytes, the judgment and the body untouched.
- **`created:` was missing from enrichment's carried fields** ([#589](https://github.com/alexherrero/agentm/pull/589)), so
  the first enrichment of a new note would have dropped the day it came into
  existence.
- **The vault survey's seven housekeeping defects** ([#586](https://github.com/alexherrero/agentm/pull/586), plan 01).
  `health-pass` really was broken: under a UTF-8 `LC_CTYPE`, bash absorbed the
  ellipsis after an unbraced `$label` into the identifier and `set -u` killed
  `run-fast-tier.sh` before one check record was emitted. `classDir` resolved
  a memory-root-relative routing value against the space for all six routed
  types. `Agent/memory/memory/`, a vault-root `diagnostics/` and ten empty
  calendar reviews are gone; two jobs parked since July are resumed, the
  second found by the new `agentm-runner.sh health` surface; `corpus-scorecard`
  is registered as a daily job.
- **The dreaming gate's clock moves only on an applying pass** ([#590](https://github.com/alexherrero/agentm/pull/590)) — a
  report-only pass by hand had frozen the maps for a week. `test_dream_job`'s
  epoch clock sat inside the window in Pacific time and outside it in UTC; the
  session brief reads the morning note from the configured memory root instead
  of beside `Agent/`.
- **The runner's fleet USD ceiling counts the last day only, and only jobs
  that spend** ([#590](https://github.com/alexherrero/agentm/pull/590)). Summed forever, the first heavy night would have
  held every spending job, the batch included, for good.
- **The retrieval gate's red after the purge was not corpus drift** ([#588](https://github.com/alexherrero/agentm/pull/588)).
  Nine of manifest D's extras were the frozen gold set's research corpus,
  matched by the same fetch path and `source: external-fetch`. Restored and
  re-embedded, the gate came back clean; D's predicate now requires the
  ingest's rubric stamp, with a regression test naming the incident.

### Internal

- Two suites read the operator's real engine state directory instead of a
  temp one — `test_session_brief` and `test_crystallize_staging`, 19 failures
  latent until a daemon restart staged candidates — and each class now sets
  `$AGENTM_STATE_DIR` to its own temp dir ([#588](https://github.com/alexherrero/agentm/pull/588)). `test_enrichment_breaker`'s
  trip record leaked between tests the same way ([#589](https://github.com/alexherrero/agentm/pull/589)).
- Gates retired or narrowed with their subjects ([#590](https://github.com/alexherrero/agentm/pull/590)):
  `verify-opinion-supplements` retires; `verify-dreaming` keeps the twin, the
  no-mutation check and the manifest; `verify-declare-a-type` reads the
  batch's queue through `agentmd enrich --dry-run`; `verify-phases` asserts a
  phase dispatch stages nothing; `check-dreaming-parity` drops promote's
  recorded half. The battery is 46 gates.
- [#594](https://github.com/alexherrero/agentm/pull/594) dropped `MEMORY_VAULT_PATH` from every `agentmd` command a job runs,
  the interim protection after the first supervised batch found the daemon
  reading the runner's memory root as the vault root; [#599](https://github.com/alexherrero/agentm/pull/599) gives the
  variable one meaning and removes those `env -u` guards again in this same
  release.
- The `agentm-vault` design's Surfaces section names `standards/storage-rules.md`
  from `index.md`'s self-description ([#584](https://github.com/alexherrero/agentm/pull/584), narrowed by [#585](https://github.com/alexherrero/agentm/pull/585) after
  its own re-run showed the failing Gem was missing an attached file, not a
  map section). Its budget paragraph reads the two-million line and the first
  supervised batch as it ran ([#596](https://github.com/alexherrero/agentm/pull/596)). `Memory-Daemon.md` and
  `Read-The-Nightly-Scorecards.md` carry the line's accounting, the isolation
  table and the morning note's rows ([#593](https://github.com/alexherrero/agentm/pull/593)).

## [9.20.0] - 2026-09-06

The inbox triage engine retires ([#575](https://github.com/alexherrero/agentm/pull/575)). It walked `memory/_inbox/`, a directory filing v2 removed and nothing writes, so its promote / merge / expire have proposed nothing since — and each of the three has an owner now: the heat policy, the dreaming binary's copies job, and the lifecycle axis. The needs-your-eye surface it was the sole producer of retires with it, rather than staying as three readers pointed at a writer that no longer exists.

### Removed

- **`inbox_triage.py`, its test, and the surface test** — 1,261 lines walking
  a path that does not exist, with an auto-applying expire stage attached.
  `dream.py` loses the folded sub-run entirely: the digest field, the call,
  the render line, the `include_inbox_triage` switch, and the audit branch
  that took the fold's applied merges.
- **The needs-your-eye surface** — `console.section_needs_your_eye`,
  `session_brief.count_needs_your_eye`, the brief clause it fed and the term
  it contributed to the brief's dedup signature. `inbox_triage.py` was the
  only writer of `_meta/needs-your-eye.json`, which has never existed on this
  machine, so all three readers had reported "dark" or zero since filing v2.
- **`/memory inbox`** — the verb row and the skill section.

### Changed

- Every comment that cited the engine for its reasoning is rewritten rather
  than left pointing at a deleted module.

### Internal

- `agentm-experience-and-dreaming` amended with the retirement.
- The capability the retirement removes — parking a fuzzy-similar,
  fingerprint-distinct pair for the operator — is recorded in the follow-ups
  as a capability, not absorbed into the diff. The copies job takes
  content-identical; the dedup stage proposes a merge rather than parking an
  ambiguity, so nothing detects that case today.

## [9.19.0] - 2026-09-06

One meaning for `source:`, and the hygiene the filing arc left ([#570](https://github.com/alexherrero/agentm/pull/570), [#571](https://github.com/alexherrero/agentm/pull/571), [#572](https://github.com/alexherrero/agentm/pull/572)). The provenance field carried three vocabularies at once — the contract's transport, a bare URL and a namespaced reference — so no gate could refuse a wrong value and the trust tier read from that field had never fired on a fetched page. It now names the transport and nothing else, the unit a memory came from has its own field, the corpus migrated, and four residuals the filing arc left behind are closed.

### Changed

- **`source:` is the transport, always** — a fetched page names its address in
  `source_url:`, a mined unit its registry identity in `source_id:`, and
  `source_hash:` / `source_version:` record what that unit held. Readers
  resolve the reference fields first and fall back to the legacy field for
  notes nobody migrated: writers strict, readers tolerant. The frontmatter
  gate refuses a `source:` outside the contract's vocabulary
  (`source-not-a-transport`), naming which field the value belongs in.
- **The caller surfaces advertise the split** — `memory_capture`'s MCP input
  schema described `source` as "URL or message-id, for anything ingested from
  outside", the job the field no longer has, and offered neither new field;
  `agentmd capture` had no flag for either, so from the CLI they could not be
  passed at all. The schema now names the transport and both reference fields,
  the CLI gains `-source-id` and `-source-url`, and a test reads the advertised
  schema against the packaged contract's transport list.
- **The enrichment floor comes from the contract** — `enrich.ConfidenceFloor`
  (a compiled-in 0.6) is gone. The floor rides on the enrichment stamp from
  `thresholds.low_confidence` (0.65), so moving it is an edit to the
  contract. `DefaultConfidenceFloor` stands in when no contract can be read,
  and a test pins it against the packaged contract so the two cannot drift.
- **Recall demotes an unattended capture** — the Python arm now applies the
  daemon's own status weight (0.60) to a served `unfiled` or `expired` note,
  independently of the lifecycle demotion. The two arms had ordered the same
  corpus differently since the rescope.
- **The review-queue counts read the review queue** — the briefing's and the
  console's `count_inbox` read `needs_review.summary()` instead of
  `memory/_inbox/`, a directory filing v2 removed. Both had returned zero
  since it went, feeding a threshold that could never trip.
- **The copies job's scope is a ruling** — the dreaming binary's copies job
  owns the memory classes on purpose, and its report says which population it
  walked. Measured on the live corpus: 21 content-identical families inside
  the memory classes, and exactly two outside, both `latest_*` scorecard
  mirrors whose duplication is their function.

### Added

- **`source_migrate.py`** — report, then `--apply`: a URL in `source:` becomes
  `source_url:` with `source: external-fetch` and the tier the contract gives
  that transport, derived rather than guessed. Any other non-vocabulary value
  becomes `source_id:` with `source:` dropped rather than invented — nothing
  on disk says how that memory arrived, and a made-up transport would carry a
  trust tier nobody measured. Journaled, idempotent, whole-vault, and it
  refuses to write when no contract answers.
- **`scripts/engine_state_isolation.py`** — one engine state dir per test.
  `isolate_module(globals())` wraps `TestCase.run` for the classes a module
  defines, so a `setUp` that forgets `super()` cannot skip it. Nineteen
  suites adopted it and a test pins the adoption.

### Internal

- `agentm-filing-v2` DD§4 amended with the provenance ruling; the live
  contract's provenance paragraph mirrored.
- The isolation surfaced two latent defects on its first run: a suite relying
  on the developer's own state directory existing, and a schema pin that
  needed the new caller-optional field.

## [9.18.0] - 2026-09-05

One vocabulary for the superseded relation ([#566](https://github.com/alexherrero/agentm/pull/566), [#567](https://github.com/alexherrero/agentm/pull/567)) — the decision the filing-v2 remainders handed over, ruled and built the same day. A superseded memory carries `lifecycle: superseded` + `superseded_by:` naming its successor; `supersedes:` is only ever the successor's back-link; both recall paths wall a superseded memory like an archived one and answer the explicit query with it demoted; the gate refuses the inverted shape; the live corpus migrated.

### Changed

- **Every writer converges on the contract's shape** — the dreaming binary's
  copies job, the dedup merge, the inbox collapse, the correction flow,
  `evolve.py` and the sources layer write `lifecycle: superseded` +
  `superseded_by:` on the loser and never a loser-side `supersedes:`; `status`
  is untouched, or `active` where the loser leaves the inbox pool. The dream
  layer's old shape had the pointer on the loser, running the wrong way, and
  the compactor read a dedup loser as a chain head. The copies job and the
  dedup and contradiction stages skip notes the axis already settled; a copies
  intent carries its transition, so the lifecycle journal records a collapse
  like a sink.
- **One effect for one relation** — the daemon's wall (`wallUnserved`) covers
  `lifecycle: superseded` beside `archived`; `include_archived` (MCP) and
  `-include-archived` (CLI) lift both; the search outcome reports
  `superseded_hidden`. `recall.py` serves a superseded note on the explicit
  query, demoted, instead of never.
- **The parity recording, edited on purpose** — the copies entries' `after`
  texts are the new patcher's; the fixture README records the one deliberate
  change to a job's decisions since the recording.

### Added

- **`supersession_migrate.py`** — report, then `--apply`: a memory with
  `status: superseded` and/or a loser-side `supersedes:` becomes the
  contract's shape, journaled as actor `migration`; idempotent. The successor is resolved
  inside the vault (a relative path, an absolute path under the root written
  relative, a note found by stem or slug; a source version kept verbatim), and
  a note whose successor is gone is revived rather than walled behind
  nothing; a note with no pointer is named, never guessed. It walks the whole
  vault, the population the gate scans. Live: 9 converted, 3 revived, one
  telemetry digest outside `memory/` converted.
- **The gate knows the shape** — `check-vault-frontmatter` refuses a superseded
  memory without a successor (`missing-successor`) or carrying `supersedes:`
  (`inverted-supersession`); `vault_lint` resolves `superseded_by:` (a path, a
  slug, or the sources layer's `<id> at <version>`) and treats a note's own
  successor as the lineage its dangling check asks for; a back-link to a
  target that moved on the lifecycle axis is no longer "still active".
- The lifecycle separation harness measures superseded twins beside archived
  ones (walled on the everyday query, back demoted on the explicit one).

### Internal

- `agentm-filing-v2` DD§6 amended with the ruling; the live contract's two
  prose lines mirrored.

## [9.17.0] - 2026-09-05

Filing v2 remainders ([#560](https://github.com/alexherrero/agentm/pull/560), [#561](https://github.com/alexherrero/agentm/pull/561), [#562](https://github.com/alexherrero/agentm/pull/562), [#563](https://github.com/alexherrero/agentm/pull/563)) — the loose ends the six-part arc left behind, landed the same day. A bad job manifest no longer stops every scheduled job and is surfaced where the operator looks; the dreaming binary's passes show on the scorecard; the register is in the dense arm; `memory/episodic/` holds the agent's own session traces so the promotion job has sources; quick capture has a verb.

### Added

- **Episodic session traces** (`harness/skills/memory/scripts/episodic_trace.py`) —
  one `kind: session-trace` note per session under `memory/episodic/`, written at
  session end by the Stop hook (bash and pwsh): the notes the session captured and
  recalled as wikilinks under the first request as its title, from the transcript
  and the recall history, no model call, capped at 40 links. A session that touched
  nothing leaves no trace. The calendar's day index links the day's traces; the
  binary's promotion job reads their links as its recurrence signal. The contract's
  `record_kinds` gains `session-trace`. `calendar_layer.py` (an earlier trace writer
  with no callers) retired into it.
- **`/memory diary`** — the register's front door from a session, a skill verb over
  `calendar_facets.py quick` / `append` with the closed-day rule and the refusals
  spelled out. No third MCP tool: the daemon serves exactly two, deliberately.
- **The dreaming binary on the scorecard** — `agentmdream` leaves the report of each
  completed pass at `<engine state dir>/dreaming/last-report.json`; a refused or
  not-due start keeps the previous file. `dreaming_scorecard.py` renders a "The
  dreaming binary" section: run, mode, outcome, the gate's reason, the pass's age,
  one row per job, applied/skipped — with no report a sentence, never zeros.
- **The runner survives a bad manifest and says so** — `load_manifests_lenient`
  keeps every manifest that loads and names each it refused; the cycle runs what
  loaded, records the refusals, and leaves its account at
  `~/.cache/agentm/runner/last-cycle.json`; the CLI exits 3 only when nothing
  loaded (`--strict` for the old all-or-nothing load, `--state-root` for hand runs);
  the session brief's line names the refusals; the doctor gains a `runner-cycle` row.

### Changed

- **The register joins the dense arm** — `Calendar` in `config.defaultEmbedScope`,
  beside `Projects`; the lexical index covered it from the start.
- **The Windows capture budget asserts the ratio** — `TestCaptureStaysUnderBudget`
  skips its absolute p95 budget on a Windows CI runner (the runner's shared disk read
  past it on two PRs with no Go change) and leaves the floor-relative share test as
  the regression catcher there.
- **The dream suites run by hand** — `test_dream`, `test_dream_confirm` and
  `test_needs_your_eye_surface` govern their own engine state per test.
- The launched `agentm-filing-v2` design's `area:` reads the taxonomy's
  `agentm/vault-taxonomy`; the governs-index gate had refused `agentm/vault` since
  the launch.

### Not changed, on purpose

- **One vocabulary for the superseded relation** stays the operator's decision: the
  copies job marks the loser with `status: superseded` + `supersedes: <winner>`,
  the write path with `lifecycle: superseded` + `superseded_by:`, and the two
  differ in direction and in effect. The analysis and a recommendation are in
  `PLAN-filing-v2-remainders`'s locked calls; nothing was built.

### Internal

- The live contract mirrors the packaged lifecycle paragraph and the
  `session-trace` kind. The runner log dated the Python dream job's silence: 89
  `not-due` cycles between 2026-08-27 and the outage, a schedule longer than
  weekly on the live manifest before its re-registration.

## [9.16.0] - 2026-09-05

Filing v2 part 6 — lifecycle and the dreaming binary ([#550](https://github.com/alexherrero/agentm/pull/550), [#551](https://github.com/alexherrero/agentm/pull/551), [#552](https://github.com/alexherrero/agentm/pull/552), [#553](https://github.com/alexherrero/agentm/pull/553), [#554](https://github.com/alexherrero/agentm/pull/554), [#555](https://github.com/alexherrero/agentm/pull/555), [#556](https://github.com/alexherrero/agentm/pull/556)), the last part of the arc, live the same days. Memory ages honestly along one frontmatter axis, and the nightly pass is a Go binary with mutation authority that took over from the Python layer on 2026-09-05. This release sets `agentm-filing-v2` to launched.

### Added

- **The lifecycle axis in ranking** — the daemon parses `lifecycle:` and the
  classifier reads it as classes: `lifecycle-dormant`, `lifecycle-archived`,
  `lifecycle-superseded` at the standard 0.30 demotion, `pinned` in `durable`
  (never ages, never lifted). `archived` sits behind a wall (`index.wallArchived`)
  that only an explicit query lifts — `include_archived` on the MCP surface,
  `-include-archived` on the CLI — and the search outcome says how many it hid.
  `recall.py` mirrors it in process. A separation harness
  (`scripts/health/eval_lifecycle_separation.py`) measures the axis: 24/24
  pairs separated, 8/8 archived hidden and back.
- **The governance lanes** (`lifecycle_transitions.py`) — in-place transitions
  that edit `lifecycle:` and `lifecycle_since:` and journal every move to
  `<engine state dir>/lifecycle-journal.jsonl`; `archived` only through the
  confirm surface (`ConfirmationRequired`), the dream stage proposing it for
  dormant memories past `archive_after_days` (1825); the digest and the
  corpus scorecard read the journal back. `purge.py` is the operator-only
  deletion lane: a manifest first, then `apply --confirm-count`. The
  memory-archive move retired. Contract: `thresholds.dormant_after_days: 365`.
- **The dreaming binary** (`agentmdream`, `daemon/cmd/agentmdream`, engine
  `daemon/internal/dreaming`) — one pass and exit under a dual gate (elapsed
  ≥ `-every` and activity since: captures in the index, genuine recalls),
  behind a lock compatible with `vault_lock.py` (mkdir + heartbeat + stale
  window, pid takeover of a dead holder; a second start exits 3), with an
  fsynced intent/applied/skipped journal, hash-checked idempotent resume for
  edits, moves and creations, torn-tail healing, and a governance line
  written before the applied line so a kill at any point is closed by the
  resume. Report-only by default; `-apply`, `-force`, `-pace`, `-cap`,
  `-reclassify`, `-json`; `status` and `journal` subcommands. Built beside
  `agentmd` by `install.sh`; the runner triggers it through
  `templates/jobs/dreaming.yaml`.
- **Its jobs** — `lifecycle` (the policy, byte for byte), `copies`
  (content-identical families collapsed into the earliest note, copies marked
  `status: superseded` + `supersedes:`), `refile` (a memory whose `type:` the
  contract routes elsewhere moves under the same basename; stale
  `near-duplicate` flags cleared), `promote` (a target three or more distinct
  episodic notes link becomes `memory/crystallized/consolidated-<slug>.md`
  with `consolidated_from` and `derived_from`; `check-vault-frontmatter` fails
  a crystallized note without provenance), `calendar` (the register's weekly
  and monthly reviews), `mocs` (one map of content per memory type, created
  at `moc_min_members` 5, split past `moc_split_at` 40, `stale: true` past
  `moc_stale_after_days` 90), `dates` (additive glosses — `last week (the
  week of 2026-08-24)` — in notes older than `date_gloss_after_days` 30, never
  a rewrite, never in a fence), then the report-only checks: the vocabulary
  audit, trend flags with the design's re-audit triggers, the sampled
  re-classification diff (`reclassify_sample` 30) on a filing-pass-version
  change or `-reclassify`.
- **Parity as a recording** — `scripts/fixtures/dreaming-parity/expected.json`,
  recorded from the Python producers with the clock pinned; the Go tests
  reproduce it (the calendar reviews byte for byte) and
  `scripts/check-dreaming-parity.sh` guards it in the battery and CI. The
  Python producers retired with the takeover, so the recording is the
  contract: a changed decision is a deliberate edit to it.

### Changed

- **The takeover.** The binary ran report-only beside the Python layer through
  an overlap window with a daily divergence review; the one review agreed on
  every surface and the operator flipped the same day (`-apply` in the runner
  job; the first applying pass collapsed 5 copies families, wrote 10 reviews,
  regenerated 18 MOC pages, glossed 1 date). `dream.py` no longer runs the
  suffix-backlog drain, the calendar rollups or the lifecycle policy's sinking
  and lifting: it reads the axis and says whose the moves are, stages the
  archive proposals, and runs the stages the binary does not carry.
  `policy_pass` is read-only. Removed: `calendar_rollups.py`, the parity
  recorder, the Python drift test, the divergence review and its job.
- **The Go suite gates merges.** `aggregate` — the one required check — polls
  a hand-listed set of workflows that lacked `daemon.yml`; #554 merged with the
  Go suite red. Added, and `test_ci_consistency.py` pins the list.
- `recall.py` normalizes CRLF frontmatter (the Windows install smoke).

### Fixed

- **The scheduled runner ran nothing** ([#557](https://github.com/alexherrero/agentm/pull/557)).
  `templates/jobs/dreaming.yaml`'s command began with a quoted path and kept
  going — a YAML parse error — and `retrieval-gate-nightly.yaml` (registered)
  and `online-recall-nightly.yaml` carried `tier: T1`, which the runner
  refuses; the runner loads every manifest or none, so every scheduled job
  stopped with nothing but a launchd-log traceback to show for it. One quoted
  scalar; `T3`; and `scripts/test_job_templates.py` loads every template
  through the runner's own parser.
- **The nightly Python cycle crashed in the lint stage** (same PR). Since the
  projects merge the graph snapshot keyed the vault-root `Projects/` space
  relative to the vault root and joined those keys onto the memory root;
  `_abs_path` is the inverse join, with a nested-layout test.
- The Windows daemon job's `TestCaptureStaysUnderBudget` read past its budget
  on a PR with no Go change and passed on a rerun — recorded as a follow-up.

### Internal

- The live contract mirrors the six new thresholds; the index was rebuilt from
  scratch with an embed backfill for the classifier change (flags are computed
  at index time). `.harness/jobs/dreaming.yaml` registered, applying.

## [9.15.0] - 2026-09-04

Filing v2 part 5 — the calendar ([#548](https://github.com/alexherrero/agentm/pull/548)), live the same day. The vault-root `Calendar/` becomes the agent-maintained daily register the design named: one note per day per facet, created only when the day has content, append-only while the day is open and corrected by a linked entry once it has closed; a generated day index that shows the whole day from one file; weekly and monthly reviews that appear on the dreaming cadence whether or not anyone remembered to want them; and a diary that earns its facets — a label recurring on three distinct days becomes a proposal the operator confirms, never a registry the agent widens on its own. The PR's own checks, crossing UTC midnight, exposed a write-path gap that rode along: the volume gate now counts against the day a capture is stamped for.

### Added

- **The facet writers** (`harness/skills/memory/scripts/calendar_facets.py`)
  — `Calendar/YYYY/YYYY-MM-DD-<facet>.md` for the contract's registered
  facets (`meetings`, `correspondence`, `docs`, `diary`), created lazily: the
  frontmatter written once, every later entry a new timestamped paragraph
  under the vault mutex. `quick` is the operator's diary line. An unregistered
  facet is refused naming the registry, and the space is discovered through
  the same Obsidian witness the `Projects/` space uses — the vault root when
  the memory root is nested — never conjured.
- **The generated day index** (`calendar_index.py`) — the bare-date
  `YYYY-MM-DD.md` lists exactly the facet notes that exist, each with a
  context phrase and its entry count, the day's episodic traces (none until
  part 6 writes them) and the system digest as a vault-root-relative embed.
  Byte-stable regeneration, no index for an empty day, regenerated after
  every append. Kinds: `day-index` for the index, `calendar-facet` for the
  notes.
- **Corrections and the closed-day guard** — an append to a day before today
  is refused (`ClosedDay`) naming the correction; `correct` writes a new
  dated note `YYYY-MM-DD-<facet>-corrects-<day>.md` carrying `corrects:` and
  `supersedes:` back to the original, which stays byte-identical, and both
  days' indexes list it.
- **Rollups** (`calendar_rollups.py`) — `YYYY-Www-review.md` for a closed ISO
  week and `YYYY-MM-review.md` for a month (kind `calendar-review`): the days
  that had entries linked with their facets and counts, one line naming the
  days that had none, the corrections made in the period. Sparse reads
  sparse; an empty week says so once. `catch_up` writes every closed week in
  the last eight, the running month and the one before, and rewrites nothing
  that has not changed.
- **The facet-promotion trigger** (`calendar_promotion.py` and the dream
  stage `facet_promotion`) — a diary label (`gym: 40 minutes on the rower`)
  recurring on three or more distinct days inside thirty, and not already a
  facet, becomes a `Proposal` whose one mutation is `standards/storage-rules.md`
  with one `  - <label>` line added under `facets:`. Confirm-gated through the
  existing dream flow; not in `AUTO_APPLY_STAGES`, and never will be.
- The memory skill's `SKILL.md` gains "The calendar".

### Changed

- **The dream cycle runs the calendar rollups** after the needs-review
  regeneration, unconditionally; `DreamDigest.rollups` reports what was
  checked and written.
- **The volume gate counts the day a capture is stamped for.**
  `filing_engine.apply` derives the gate's day from the arriving note's
  `captured` stamp (`_write_day`), the wall clock only when the caller set
  none — the same day the writes-per-day reading files the note under. Found
  when #548's checks went red at 01:19 UTC: `test_volume_gate` pins its clock
  to 2026-09-04, the gate read the runner's date, and the pinned flood walked
  through. A new test pins the rollover; the fix was proven failing on the
  old gate and passing under three zones.

### Internal

- Tests: `test_calendar_facets`, `test_calendar_index`,
  `test_calendar_corrections`, `test_calendar_rollups`,
  `test_calendar_promotion` (44 tests) plus the volume-gate rollover test;
  the battery was 44/44 before every task commit.
- Deployed by advancing the clone — Python only, no daemon rebuild, no
  migration. The live register resolved to the operator's existing vault-root
  `Calendar/`, which already holds a daily template and one flat note the
  register neither reads nor touches; two notes on disk, no promotion
  candidates yet.
- Not in this part, recorded as follow-ups: `Calendar/` is outside the
  daemon's index scope, so recall does not search the register; the episodic
  traces the day index links arrive with part 6, as does the binary's takeover
  of the rollups; the older `calendar_layer.py` (an earlier arc's trace
  writer, no callers) waits for that part.

## [9.14.0] - 2026-09-04

The miner's provenance and value ([#546](https://github.com/alexherrero/agentm/pull/546)) — the four rulings the operator took on the write path's labeled sample, applied to the reflect miner and pinned by the rows that produced them. The engine had been judged right wherever its input was sane; what it was fed was the problem: a pasted handoff prompt mined as the operator's own words, tool-invocation counts filed as procedures, fix candidates cut into report fragments, an in-the-moment request filed as a standing preference. Applied live the same day, with the 830 existing stubs purged on the operator's confirmed count.

### Added

- **`scripts/migrate/purge_tool_stubs.py`** — retires the tool-invocation
  stubs the retired auto-miner wrote ("The `Bash` tool was invoked 2592
  times during this session …"). A dry run by default: a manifest of every
  stub with its path, title and body hash, and a report of inbound
  wikilinks; `--apply --confirm-count N` refuses any number but the
  manifest's. A note that merely mentions a tool count inside a longer body
  is not a stub.
- **The labeled rows as a fixture** —
  `scripts/health/fixtures/write-path-labels/e805ab79.json` holds the
  twenty decisions the operator labeled, with the verbatim source of the four
  short operator lines; `test_miner_labels.py` holds the miner to them, and
  `test_reflect_handoff_marker.py`, `test_reflect_fix_and_durability.py` and
  `test_purge_tool_stubs.py` pin each ruling.

### Changed

- **A handoff prompt is not the operator speaking.** Every handoff carries
  `<!-- agentm:handoff — agent-authored; not the operator's own words -->`
  (`reflect.HANDOFF_MARKER`), and `_operator_text` mines nothing from a
  message carrying it, whatever the host stamps on the paste. The vault's
  fifteen `PROMPT-*.md` handoffs carry it; the crickets handoff-pack renderer
  emits it under every prompt ([crickets #236](https://github.com/alexherrero/crickets/pull/236)).
  The human-origin override and the 4,000-character ceiling stand.
- **The per-tool tally is instrumentation, never a candidate.**
  `mine_transcript` reports `tool_counts` in its summary and emits no
  "Workflow: … used Nx" candidate; the engine's `tool:` key rule went with it
  (a parser for a purged shape is dead code). Engine key coverage on the live
  corpus is now 33%, all directives, as the write-path plan predicted.
- **A fix carries its cause and its remedy.** A remedy cue (`fixed by`,
  `resolved by`, `workaround`, root-cause phrasing) is mined only with a cause
  cue in the same sentence or within two of it, and the candidate's body is
  those two sentences verbatim — never a 200-character window. A table row
  or a half-sentence yields nothing.
- **A HIGH preference needs a durability cue** — always, never, from now on,
  going forward, in general, every time, whenever, by default, as a rule.
  Without one the candidate is MEDIUM and the existing single-occurrence
  demotion files it at low confidence for review. The bare always/never
  pattern stays below HIGH as before. Test and verify fixtures that had
  assumed a cue-less "I prefer X" was HIGH now carry the cue, so they keep
  proving the filter rather than the classifier.

### Internal

- Applied live: the dry run manifested 830 stubs (the 824 first counted plus
  six the pre-merge hook emitted before the afternoon deploy); the operator
  ruled 830; the apply removed 830 of 830 under a quiesced daemon
  (`Agent/diagnostics/migrations/tool-stub-purge/20260904T224932-apply`).
  `memory/procedural/` 1,142 → 312; the needs-review page 659 → 337; the
  retrieval gate 0.734 → 0.688, p = 0.375, no significant regression. Nine
  stub-shaped notes whose bodies the enrichment pass had rewritten sit outside
  the template and are recorded for a further count.
- Re-mined after the rulings, the labeled session yields 9 candidates (was
  20), all preferences at low confidence.

## [9.13.0] - 2026-09-04

Filing v2 part 4 — the write path ([#540](https://github.com/alexherrero/agentm/pull/540)), deployed live the same day. Filing is decided at write time now: every writer — the reflect hook's lanes, `capture.py` and the `memory_capture` tool, the daemon's Go capture — files a candidate at the class directory the contract routes its type to, carrying `lifecycle`, `source` and `filing_confidence`, and nothing writes to a staging directory any more. The metadata is the inbox; a generated needs-review page reads it; capture volume is gated on its own; external content is trust-tiered and smuggled instructions stay inert. The plan's labeled sample put twenty real decisions in front of the operator and moved the next work upstream, to the miner.

### Added

- **The filing decision engine** (`harness/skills/memory/scripts/filing_engine.py`).
  Before anything lands it decides the type (through the contract's deprecations
  map; a candidate with none takes the default type at low confidence), the
  class the contract routes it to, the destination settled against the disk
  (`~dup` for a namesake), and the update relationship to the corpus — add,
  update, supersede, or noop. Deterministic keys lead: a tool-invocation stub, an
  always/never directive bounded at its first clause, a "X is Y" fact whose
  object is a value. A key match with a different value supersedes (the old note
  gains `superseded_by` and `lifecycle: superseded`; nothing is deleted); the
  same key and value with a different body is filed beside the existing note
  and flagged; an exact twin is a noop that reinforces. Similarity — the
  daemon's search, injected — is a secondary signal: a strong title overlap
  flags a probable duplicate, filed, never merged. Measured on the live corpus,
  73.6% of filed notes yield a structural key.
- **The needs-review reading** (`needs_review.py`) and its page,
  `memory/mocs/needs-review.md`: every note waiting for a judgment — filed at
  low confidence, still `unfiled`, or carrying a review flag — one line per
  note with a context phrase saying why it is there; settled notes drop out;
  regeneration is byte-stable and an entry clears when the note is re-judged.
  The dream cycle regenerates it and reports the count; the daily scorecard
  carries a `needs review` line beside the class populations.
- **The capture-volume gate** (`volume_gate.py`, and the daemon's capture): past
  the contract's `thresholds.daily_write_cap` the next write is refused with a
  named message — the count so far, the cap, the edit that raises it — which
  `capture.py` and `memory_capture` relay verbatim and reflect counts as
  `refused`. The default, 200, is grounded in the corpus (busiest day on record
  110, 30-day median 12); 0 disables the gate; `AGENTM_DAILY_WRITE_CAP`
  overrides it. The count is the corpus itself by capture date, so the gate
  cannot drift and needs no ledger. The scorecard gains a `writes per day` line
  with the week-over-week trend, the fortnight's peak and the headroom.
- **The trust tier and the injection fixtures.** `trust:` is stamped from the
  contract's `sources` map — the transport decides, never how plausible the
  content reads — on the Python side and in the daemon's capture (a URL-valued
  source is `untrusted`), and carried through enrichment.
  `test_write_path_injection.py` pushes the same smuggled text — a bare
  directive, a frontmatter-looking block, the act step's own grammar — through a
  capture body, a mined candidate and a fetched page; each files inert, and only
  the caller's explicit `instructions` argument ever carries authority.
- **The labeled-sample eval** (`scripts/health/eval_write_path.py`): mines one
  real session the way the hook does, decides every candidate read-only against
  the live corpus, and writes a worksheet with provenance (transcript, memory
  root, contract hash, index size) and an empty `label:` per decision; `score`
  counts the labels with n and a Wilson interval and refuses a half-filled
  sheet. No model judges anything, so a re-run reproduces the rows. On session
  e805ab79 the operator's labels read 14/20 right (Wilson 95% 0.48–0.86), 6/12
  outside the tool-invocation stubs; the finding is the miner's, not the
  engine's (a pasted handoff mined as the operator's words, fix candidates that
  are report fragments, tool stubs that record a count) — four rulings taken.

### Changed

- **Every writer files at its class; `memory/_inbox/` has no writers left.**
  reflect's lanes file HIGH candidates at high confidence and MEDIUM/LOW/ideas
  flagged `filing_confidence: low` (route stats `filed_low` / `ideas_filed`);
  the per-session cap stays; the `machine-session` origin rides as a tag because
  `source:` is the contract's transport. `capture.py` / `memory_capture` land
  `status: unfiled` at low confidence with the default type (or `type: idea`),
  the caller's surface as `via:`, and `captured` / `surface` / verbatim
  `instructions` as the capture's own fields; decide-then-write is retried when a
  concurrent writer lands first, and `save_entry` re-checks its overwrite guard
  under the mutex (a latent TOCTOU, fixed for every caller). The ingest sweep
  walks the class directories for every unreviewed capture; recall stops serving
  the staging states (`inbox`, `ingest_staged`, `ingest_duplicate`) at match
  time and keeps serving `unfiled` — the daemon's own captures are that
  population, and it rank-penalises them rather than hiding them.
- **`save_entry` stamps every memory type** — `filing_confidence: high` for a
  caller-named type, `source: conversation` unless the caller says otherwise
  (the CLI `operator-direct`, the ingest `external-fetch`), `lifecycle` from the
  contract's default, `trust` from its sources map; a record keeps its own
  shape; an always-load rule stays `pinned`. The frontmatter contract admits
  `via`, `captured`, `surface`, `instructions`, `review_flags`, `related` and
  `trust`, in locked order, and the slug rule admits the `~dup` mark.
- **The daemon's capture routes a typed note to the contract's class**
  (`contract.Routing[type]`); the date shard remains only for a note the
  contract cannot place. `renderNote` emits `lifecycle: active`,
  `filing_confidence: high|low` and `trust`. The enrichment pass stamps
  `filing_confidence` beside its number and **carries the capture's provenance
  across its rewrite** (`source`, `lifecycle`, `captured`, `via`, `source_url`,
  `surface`, `instructions`, the review marks, `trust`) — before this the
  rewrite dropped them.
- **The live contract gains `thresholds.daily_write_cap: 200`** (mirrored into
  `standards/storage-rules.md` under plan authority; the packaged default
  carries the same line and its grounding).
- **The AgentMemory context payload catches up to the four-space vault and to
  filing v2** (`templates/agentmemory-context.md`, its Antigravity/Gemini mirror
  at `adapters/antigravity/rules/agentmemory-context.md`, and
  `wiki/reference/AgentMemory-Context-Payload.md`). The folder map still
  described the pre-migration tree, and five of its six entries no longer
  resolved: `personal/_always-load/` (the surface of record is `standards/` at
  the vault root, and the pen is legacy), `projects/<slug>/` (the root-level
  `Projects/<slug>/`, a sibling of the memory root), `external/<slug>/` and
  `_idea-incubator/<slug>/` (both gone), and `_inbox/` — retired by the write
  path, which files every capture straight into its class directory. The map now
  names the six classes under `Agent/memory/` and states the convention that
  replaced staging: a capture is searchable the moment it lands, carrying
  `status: unfiled` and `filing_confidence: low` until filing promotes it, which
  ranks it lower rather than hiding it. The metadata is the inbox. Reading
  entries correctly gains `status: unfiled`, and the `kind` + `status` +
  `created` "core trio" becomes the two registers the rules actually define —
  `status` + `created` plus exactly one of `type` or `kind`, never both.
- **The self-describing twin exists again**, at
  `<vault>/Agent/_meta/how-to-use-agentmemory.md`. Three files claimed it was
  there; it was absent, and no installer step had ever written it. It is written
  now, and the template's header says plainly that the copy is made by hand.
  Re-paste is still the operator's to do: the Claude.ai custom instructions and
  the Gemini Gem hold their own copies, and the Gemini CLI rule refreshes only
  when `install.sh` runs.
- **The house voice is always-loaded again.** `voice-kernel.md` had drifted out
  of the always-load tier into `memory/semantic/`, where nothing injects it, so
  the operator's voice reached a session only when a search happened to match
  it. It moves back to `memory/_always-load/` — the directory the filing design
  kept as "the universal-rules directory loaded every session", the target
  `save --always-load` writes, and the first place crickets' prose pass probes —
  and gains `priority: high` so it is budgeted before bulkier standards. The
  payload's folder map now describes that tier as the two directories it
  actually spans, `standards/` and `Agent/memory/_always-load/`, and says
  plainly that the git and harness conventions stay with the coding agents that
  act on them rather than living in the vault.

### Internal

- The write-path eval's scorer reads labels the way an operator writes them —
  a note after a dash, `do-not-file` / `do-not-record` for should-not-file,
  "not sure" as `unsure` reported apart ([#543](https://github.com/alexherrero/agentm/pull/543)).
- The memory write path's own comments stop describing the retired inbox
  ([#541](https://github.com/alexherrero/agentm/pull/541)); the ingest pre-flight
  asks `save_entry` where a note goes instead of guessing
  ([#544](https://github.com/alexherrero/agentm/pull/544)).
- Deploy: the live clone advanced, the daemon rebuilt and kickstarted, a route
  pass over the 90 notes the pre-merge writers regrew (`memory/preference/`,
  `memory/_inbox/`; vault commit 8e71be78), embed backfill, retrieval gate
  clean (R@5 0.734 → 0.719, p = 1.0). Four follow-ups recorded: the two
  meanings of `source:` on disk (the Go capture's provenance reference vs the
  contract's transport), the Go enrichment floor not read from the contract,
  Python recall serving `unfiled` at full weight, and the readers that still
  name the retired directory.

## [9.12.0] - 2026-09-03

Filing v2 part 3 — the corpus migration ([#533](https://github.com/alexherrero/agentm/pull/533),
[#534](https://github.com/alexherrero/agentm/pull/534), [#535](https://github.com/alexherrero/agentm/pull/535),
[#536](https://github.com/alexherrero/agentm/pull/536), [#537](https://github.com/alexherrero/agentm/pull/537)).
The six classes are populated and every staging and legacy directory is
gone: the inbox, the type-named dirs, the month buckets, `_archive` and
`_opinions` routed into `semantic/`, `procedural/` and `crystallized/`, and
the expired auto-miner cohort — 2,638 notes across those populations — purged
on the operator's confirmed count, manifested with titles and hashes. Applied
live under a quiesced daemon in three phases plus two later passes; the
vocabulary gate now runs strict.

### Added

- **The migration engine** (`scripts/migrate/corpus_migration_3.py`): one
  disposition per note — purge, route, keep, drop-index, hold — over every
  population the design maps; dry run by default with a full report
  (dispositions, purge manifest, needs-review); `--apply --phase
  route|archive|purge`, the purge refusing without `--confirm-count` equal to
  the manifest; three purge scopes (`inbox` 1,630 · `mined` 2,194 ·
  `all-expired` 2,638) so the operator's ruling needs no code; line-surgical
  frontmatter edits with `lifecycle`, `source` and `filing_confidence`
  stamps; exact twins filed superseded, basename clashes as `~dup`; a later
  pass settles against files already home; dissolving directories pruned.
- **The scorecard counts the classes** — a `class populations` reading in the
  corpus section (flat memories per class, supplement lanes reported apart),
  so the empty-shell failure that motivated the arc can never be invisible
  again.
- **Four record kinds registered** in the packaged contract on the
  operator's ruling — `report`, `standard`, `analysis`, `progress-log` — the
  shapes 45 live records already carried.

### Changed

- **The opinion lanes' home is `memory/crystallized/<opinion>/`.**
  `opinion_supplement.lane_base()` is the one place the root is spelled
  (the pre-migration `_opinions/` while it exists, the class once moved);
  `reflect` writes through it; dream's general walk, `vault_lint`,
  `frontmatter_validator` and the console exempt supplements by kind
  wherever they sit; the daemon's meter sampler excludes the lanes
  (`MeterExcludedNested`).
- **The retrieval gate translates pinned paths through the migration's own
  reports** — its gold set pins pre-migration paths and its canary moved
  with the corpus, so an expectation is looked up, note by note, in the
  disposition reports the engine wrote (later runs overriding earlier), and
  the operator's whole-tree moves are exact prefix remaps beside 2b's. A
  basename fold was tried first and rejected in the pre-tag review: it would
  have called two notes that shared a name in different month buckets the
  same note. Against the migrated corpus the gate reads 0.734 → 0.688 (one
  question flipped to a hit, four to a miss, exact paired p = 0.375 — no
  significant regression): two of the misses are the primos questions, whose
  notes now sit in `Projects/` and carry the ranker's project-space penalty
  that `external/` never did; the instrument is exact, and that is the
  honest price of the move.
- **`check-vocabulary-membership` runs `--strict`** in the battery: the
  ratchet baseline drained to empty, and any unregistered `type:` or `kind:`
  value now fails (0 offenders over 2,291 notes live).

### Internal

- Tests: `test_corpus_migration_3.py` (synthetic vault, hand-counted
  expectations, zero-write checksum, the three applies, purge refusals,
  later-pass settling), `test_eval_retrieval_shipped_canon.py`, scorecard
  class tests, and crystallized-layout cases across the opinion-lane
  consumers.
- The migration's run reports land in `Agent/diagnostics/migrations/`
  (indexed, so they rank in search beside the notes they name — a follow-up
  may move dry-run reports to engine state).

## [9.11.0] - 2026-09-03

Filing v2 part 2b — the projects merge ([#528](https://github.com/alexherrero/agentm/pull/528),
[#529](https://github.com/alexherrero/agentm/pull/529)). The vault's project
trees live at the root `Projects/<slug>/`, sibling of the memory root, and
`Agent/desk/projects/` is gone — the one tree per project the design named.
This is the paired half of a cross-repo release: the crickets
development-lifecycle plugin shipped first, as
[v3.37.0](https://github.com/alexherrero/crickets/releases/tag/v3.37.0),
so every plan-resolution path in that plugin knew the root generation before
anything moved. Applied live — ten entries moved as `git mv` under a quiesced
daemon and runner, then the embed backfill that a bulk move turns out to need
(recorded below as a migration invariant).

### Added

- **Root-space resolution through the storage seam.** The vault-root
  `Projects/` space sits above the memory root, out of reach of a root-confined
  `Locator`, so `resolve_project` reaches it through a second instance of the
  same backend class rooted one level up — derived from the backend's own
  root, never from global config, and only when the sibling directory exists
  (`layout: "root"`). Readers keep `desk/projects/` as a documented older
  rung: "discovered, never conjured" — nothing creates the root space, and
  create-when-absent defaults stay inside the memory root.
- **Writers follow the tree.** A root-space note carries
  `group: projects/<slug>/…` and `save.py` maps it onto `Projects/`; MCP
  capture, `promote`, `ideas_promote`, the MOC arcs index, offer-save, and
  new-project resolution all land in the root space when it exists.
- **`scripts/migrate/projects_merge_2b.sh`** — dry-run by default, `git mv`
  for tracked entries, directory-into-directory merge with the source winning,
  `desk/labelling` folded into `Projects/agentm/labelling`; its run order ends
  with `agentmd embed`.
- **Tests:** `test_projects_merge_layouts.py` (resolution across the flat,
  nested, window, and root generations; walker unions; group derivation;
  writer targets; recall corpus; the consistency gate) and
  `test_skill_modules_file_loadable.py` (every memory-skill module loads by
  file path with a pristine `sys.path`).

### Changed

- **Walkers union both spaces** — `arc_registry`, `kind_registry`,
  `moc_generator`, `vault_lint`, `frontmatter_validator`, `graph_snapshot`
  (its slug now derives after the prefix), `migrate_arcs`,
  `machinery_doctor`, and `migrate-harness-to-vault.sh` probe the root space
  first and fall back to desk.
- **Recall reaches the root space.** `_derive_project` derives the slug on
  either prefix; the Python corpus walk crosses into the sibling (keys
  `../Projects/<slug>/…`, joinable onto the vault); session-start dedups by
  stem with `standards/` winning.
- **Daemon:** root `Projects` joins the default embed scope and
  `spaces.projects` defaults to `Projects` (the same place the Python side
  spells `../Projects`, from its own root — a test pins both).
- **Instruments:** `eval_v6_retrieval` and `eval_retrieval_shipped` remap
  pinned `desk/projects` paths at score time; `check-memory-root-consistency`
  allows the one designed sibling.
- `ideas_promote` wrote to a pre-four-space `memory/projects` target; it now
  resolves the project home like every other writer.

### Fixed

Pre-tag adversarial review, five confirmed defects, all fixed with pins in
[#530](https://github.com/alexherrero/agentm/pull/530):

- **The sibling probe had no vault anchor.** Every root-space reader and
  writer tested `<memory-root>/../Projects` bare, so a flat vault — the memory
  root at the top of its own vault, whose parent is the operator's home —
  would adopt the operator's own `~/Projects` as the vault's project space
  and resolve, walk, and write into it. One predicate now governs every
  site: the flat generation `<memory-root>/Projects`, or the sibling only
  when the memory root is nested inside an Obsidian vault (`.obsidian/` at
  the parent, none at the memory root) — and both rungs match the
  directory's exact case, because on a case-insensitive disk `Projects/`
  answers for the V4-era `projects/` rung. Vendored per skill script and
  pinned byte-identical by test.
- **`migrate_arcs` crashed on a root-space project** — its plans keyed paths
  with `relative_to(memory root)`; root-space rows are now keyed relative to
  the vault root and re-rooted on apply, and the link sweep reads the
  sibling too.
- **Five walkers saw only the nested sibling**, never a flat vault's
  `<memory-root>/Projects`; `promote` had the same gap.
- **The move script's type-clash branch `rm -rf`'d a destination
  directory** when a same-named file arrived; it now refuses with both copies
  in place, and refuses outright on a flat vault. New end-to-end suite
  (`test_projects_merge_migration.py`, POSIX-gated).
- `migrate-harness-to-vault.sh` conjured `../Projects` for an empty vault;
  a new project now lands on the memory-root layout, as `resolve_project`
  already did.

### Internal

- Eleven memory-skill modules imported the vendored `engine_state` before
  bootstrapping their own directory onto `sys.path`, so loading one by file
  path (as a foreign host does) raised `ModuleNotFoundError`; the guard now
  precedes every sibling import.
- The macOS CI runner image ships a system PyYAML without a `RECORD`, so
  `pip install` fails to uninstall it; the install-smoke and Mac test jobs
  pass `--ignore-installed`.
- `verify-state-routing.sh` gains the nested-root end-to-end case (memory root
  under a vault root with a sibling `Projects/<slug>/`): harness state lands
  in `<vault>/Projects/<slug>/_harness/`.
- **Migration invariant, learned in the apply:** a bulk move re-keys every
  moved note for the dense arm and the daemon does not backfill them — the
  retrieval gate read 0.734 → 0.438 until `agentmd embed` (1,294 notes)
  restored it exactly. The move script's run order records the step.

## [9.10.0] - 2026-09-02

Filing v2 part 2a — the structural moves ([#521](https://github.com/alexherrero/agentm/pull/521),
[#522](https://github.com/alexherrero/agentm/pull/522)). The vault trims
toward its knowledge surface: machine state exits to a git-backed engine
directory, diagnostics becomes a first-class space, scratch leaves the
vault, and `standards/` becomes the always-load surface. Applied live —
this release's migration has already run on the operator's vault under a
quiesced daemon, and the deploy itself hardened the script (both fixes are
in this release). The Projects merge split out as part 2b (`projects-merge`,
queued) — it requires a paired crickets release this repo cannot ship alone.

### Added

- **The engine-state seam.** Machine state (caches, cursors, staging,
  journals) lives at `~/.local/state/agentm/`, override `$AGENTM_STATE_DIR`
  — four parity-pinned Python resolvers plus the daemon's
  `Config.EngineStateDir`. The directory is a git repository: the migration
  initializes it and the runner commits on cadence, so the history-durability
  those files had from the vault's repo survives the exit.
- **`diagnostics/` as a first-class vault space** (`health/`, `dreaming/`,
  `digests/`) — the daemon's default spaces gain it, and the scorecard and
  digest writers resolve it from the daemon rather than deriving paths.
- **`standards/` as the always-load surface**: session start reads
  `standards/` (sibling-probed, generated MOCs skipped) in union with the
  legacy `memory/_always-load` pen, under the existing priority-first token
  budget; `save --always-load` stamps `lifecycle: pinned` for part 6's
  query-based retirement of the pen.
- **`scripts/migrate/structural_2a.sh`** — the one-shot vault migration:
  dry-run by default, idempotent, quiesce-preconditioned, vault-wins on
  collisions.
- **Hermetic test harnesses**: a pytest `conftest.py` and a unittest
  runner (`run_unit_suite.py`) rotate a fresh `AGENTM_STATE_DIR` per test;
  every `verify-*` script exports a scratch engine dir script-wide.

### Changed

- Roughly thirty runtime consumers repointed from the vault's `_meta/`,
  `_dream/`, `_crystallize-staging/`, `desk/briefs/`, and
  `desk/diagnostics/` to the engine directory and the diagnostics space.
- Vault-lint reports land in `diagnostics/lint/`; the health-score history
  has one home (`<engine>/health/history.jsonl`); the forward-learning
  sources whitelist is a standard (`standards/forward-learning-sources.json`).
- `desk/scratch` retired from the vault; existing files sweep to a local
  non-synced folder under the engine directory.

### Fixed

- `adapt_skills` crashed on the first out-of-vault staging path
  (`relative_to(vault)`), silently aborting Pass-1 after one candidate.
- The engine-state parity test compared path renderings, not directories,
  failing on Windows separators while the resolvers agreed.
- The migration's apply died silently under `set -e` when a directory kept
  its Icon Drive artifact (naked `&& rmdir` AND-lists), and skip-on-collision
  stranded live production state behind scratch leakage — collisions now
  resolve vault-wins under the quiesce precondition.
- Four verify scripts (`auto-org-meters`, `hook-resolution`,
  `memory-roundtrip`, `state-routing`) invoked repointed writers bare,
  leaking scratch engine-state into the real machine directory on every
  battery run.
- Six defects from the pre-tag adversarial review: directory collisions in
  the migration nested the vault copy inside the destination instead of
  merging (burying production watermarks); the forward-learning whitelist
  could strand silently in the engine dir where `load_sources()` never
  probes, and the dry run omitted its standards hop; a slug present in both
  `standards/` and the legacy pen double-injected at session start (now
  deduped, standards wins, with a pinning test); `diagnostics/` was missing
  from the daemon's default embed scope, silently dropping the digests and
  scorecards from the dense arm after their move; the four Python
  engine-state resolvers didn't tilde-expand overrides (launchd
  EnvironmentVariables blocks don't either — the parity test now covers the
  branch); and historical `vault-lint-*.md` reports migrated into machine
  state instead of `diagnostics/lint/`. Staged dream/inbox run dirs are now
  routed to `dream-runs/` instead of the scratch sweep, and the migration
  script gained its own apply-semantics test suite.

### Internal

- The Windows CI unit run joined the hermetic suite (`run_unit_suite.py`).
- The part-2 plan split 2a/2b at build time (operator ruling, logged as a
  plan gap: the cross-repo crickets dependency was never named at
  sequencing); `projects-merge` queued with the paired-release order locked.
- The governing design reconciled in this landing: 2a/2b split, engine-repo
  durability decision, per-family diagnostics naming, vault-wins doctrine.

## [9.9.0] - 2026-09-01

Two arcs meet in this release. Filing v2 opens: the whole-vault convergence
design goes final and its first part ships — the contract gains its v2
vocabularies, the vault gets an enforced write-authority table, and the
vocabulary gate closes the one enforcement the census showed missing. And the
recall-verdict arc closes as authored: the retrieval instrument becomes worth
trusting, and the recall ladder closes at its measured plateau. Hook-true baseline 47/64
(73.4%) R@5 with provenance; the residue closed as a gold-blind-irreducible
vocabulary gap after the fourth write-side family produced the same zero;
done means trust plus a characterized plateau, operator-ratified.

### Added

- The v2 contract vocabularies in `standards/storage-rules.md` and the shipped
  default: `lifecycle` (pinned · active · dormant · archived · superseded, with
  `default_lifecycle`), `sources` (four transports mapped to a closed two-tier
  trust set — trust is a property of the transport, never the content), and
  `facets` (the calendar's four) — validated fail-closed in the contract's one
  parser, flowing to Python through `agentmd rules --json` accessors; the
  calendar record kinds registered; `idea` now routes to `memory/semantic`.
- `check-vocabulary-membership`: enum membership on `type:`/`kind:` with
  set-ratchet semantics — a recorded baseline of tolerated legacy offenders
  that only ever shrinks, anything new failing the battery immediately, and
  `--strict` as the post-migration flip — plus a fixture self-test proving the
  collision rule and the membership rule fire. Wired into `check-all.sh` and
  the pull-request CI per the both-places rule.
- The vault-level write-authority table (`door.Authority`): five spaces with
  explicit levels, session grants ("open the files for project `<slug>`"),
  deny-by-default for root files and undeclared spaces, composing with the
  per-file-class judgment so the face rule survives a grant. CLI:
  `agentmd door --at-vault-root [--grant SLUG]`.
- [`wiki/designs/agentm-filing-v2.md`](wiki/designs/agentm-filing-v2.md) — the
  whole-vault convergence design (`Status: final`), its six parts and draft
  plans sequenced vault-side, evidenced by the six-lane research bundle.

- Corpus fingerprints on retrieval baselines, with `--compare` refusing across
  corpora (`--drifted-ok` for the standing tripwire; gold-set hash mismatches
  are never overridable) and an archived-baseline history file.
- Three standing instrument controls in the eval — schema assertion, planted
  canary, score-spread — each a false-null class from the arc's own record,
  each aborting with exit 4 (the gate maps it to FAIL, never SKIP).
- Wilson 95% CI and the minimum detectable effect on every eval report;
  `improved` verdicts symmetric with `regressed`; `coin_pass_probability()`
  as the pre-registration power check; R@1 beside R@5.
- Ten near-miss hard negatives with authoring evidence embedded
  (`RULE-hard-negatives.md`), making the false-positive dial falsifiable —
  it read 10/10 served, exactly as pre-registered.
- The measurement contract page (`wiki/reference/Retrieval-Eval-Contract.md`),
  the RULE template, and the nightly gate job
  (`retrieval_gate_job.py` + `templates/jobs/retrieval-gate-nightly.yaml`)
  whose verdict renders on the corpus scorecard with its age.

### Changed

- The eval's `search()` now issues the recall hook's exact query shape —
  over-fetch, `_daemon_admissible`, temporal bounds — and the baseline
  re-pinned at the honest 47/64 (three `hook_reachable: false` questions no
  longer count as hits; six further flips attributed to corpus drift by a
  controlled same-corpus pair).
- The floorless-rerank refutation is withdrawn as unproven (its bar was a
  coin at 0.50); the fusion refutation stands on its deterministic trace.
- `agentm_config.py --enrich-enabled` arms the eager enrichment trigger as a
  config key rather than a hand-edited JSON field (shipped default untouched).
- **Recall no longer runs for prompts nobody typed.** The UserPromptSubmit hook
  fires on every record the host submits, and a third of them were the host
  talking to itself — background-task notifications, system reminders,
  slash-command envelopes. Replayed over the transcripts, 233 of 691 injections
  (33.7%) now skip, and the ~14.8M characters they pulled into context (roughly
  3.7M tokens) are not retrieved at all. The markers are matched only as an
  opening tag at the *start* of the prompt: 2 real prompts in the same
  population quote a marker mid-sentence and are still served. A skip announces
  itself on stderr and names its marker, so it never reads as a retrieval that
  came back empty.

### Fixed

- Pre-v2 contracts hash identically across the binary upgrade (`omitempty` on
  the four new block fields) — upgrading the daemon alone no longer re-hashes
  an unchanged contract and stales every ledger row. Caught by the post-merge
  adversarial review, before the v2 binary ever ran.
- Grant composition canonicalizes the space's casing before the per-file-class
  judgment — `projects/…` in non-canonical casing answered `outside` (weaker)
  instead of the promised `alignment`.
- The vocabulary ratchet's baseline follows the house doctrine: corruption
  halts loudly where absence falls through — a corrupt state file can no
  longer silently re-baseline the corpus.
- **A daemon refresh could leave the machine with no memory daemon and report
  that it still had one** ([`install.sh`](install.sh)). `RunAtLoad` asks launchd
  to spawn a job when it is bootstrapped; it does not oblige launchd to do it
  now. With the `gui/<uid>` domain in on-demand-only mode the spawn is parked
  instead — launchd notes `pending spawn, domain in on-demand-only mode` in its
  own log and moves on — while `bootstrap` still returns success and the label
  still appears in `launchctl list`, with no pid beside it. `KeepAlive` does not
  cover the gap, because there is no process to keep alive. So a refresh booted
  the running daemon out, loaded the new job, spent 45 seconds probing `/health`
  against a daemon launchd had never started, and signed off with "It keeps
  running whatever binary it already has" about a machine that was now running
  none. Recall's daemon path is the only engine that fits the UserPromptSubmit
  budget on a production-sized vault, so every recall came back empty from then
  on — the [#92](https://github.com/alexherrero/agentm/issues/92) signature, a
  broken recall reporting itself as an empty vault, reintroduced at the install
  layer. The reload now issues an explicit `launchctl kickstart` after the
  bootstrap, and retries once with `-k` when `/health` is still silent and the
  job is not running.
- **The installer's daemon warnings now describe the state they measure**
  ([`install.sh`](install.sh)). The old message asserted port contention on
  every health failure — "most likely something else holds port 7821" — and on
  the run that was reported nothing held the port at all, so the one concrete
  lead it offered pointed at a process that did not exist. The failure path now
  looks and names what it finds: the daemon running but not answering, the port
  held and by which process, or — the case that used to read as reassurance —
  `STOPPED`, with the command to start it again. The "it keeps running" sentence
  survives only where it is true, on a failure that happens before the reload
  and so stops nothing.

### Internal

- The enrichment-vocab probe (`RULE-enrichment-vocab.md`): NULL 0 of 5,
  exactly as predicted, positive control at rank 1 first — five of eight
  targets refused by enrichment's own grounding gates. The vocabulary thread
  closes across four gold-blind families.
- Mutation discipline hardened: runners set `PYTHONDONTWRITEBYTECODE=1` and
  purge Apple's central pycache, after an equal-length swap restored within
  one mtime second served mutated bytecode past every source-level check.


Part 6 closes the memory-ingestion arc: the meters that say whether the corpus is
converging on itself, the detectors that find the notes worth a second look, and
the two nightly scorecards that put the numbers somewhere a person will see them.

### Added

- **Four diversity meters** (`agentmd meters`) over the filed memory corpus.
  Trigram concentration, moving-average TTR, pairwise cosine similarity and
  nearest-neighbour dispersion. The last moves earliest: convergence starts
  locally, so a few notes tighten around each other while the corpus-wide average
  is still flat. **The two embedding meters refuse to run without the dense arm
  rather than returning zero** — zero dispersion is what a converged corpus looks
  like and zero similarity is what a diverse one looks like, so a missing embedder
  would report either "everything is fine" or "the corpus has collapsed" depending
  which row you read.
- **The slop detector** (`agentmd slop`) — template residue and two-stage novelty,
  with the length floor as an AND-gate that never fires alone.
- **The completeness score** (`agentmd completeness`) — sampled claim-level
  coverage of an enriched note against its source, reported by class.
- **Clusters** (`agentmd clusters`) and **the memory context graph**
  (`agentmd graph`), rendered deterministically as SVG.
- **Two nightly scorecards** — corpus health and dreaming — with a how-to for
  reading them, because a dashboard nobody knows how to read is a dashboard nobody
  reads.
- `agentm_config --enrich-enabled` writes the arming key, so turning enrichment on
  no longer means hand-editing JSON the next install will overwrite.

### Changed

- **The meters read the filed memory corpus, not the whole vault.** They were
  measuring everything when the question is whether *enrichment* is converging.
  Figures from before this correction are not comparable to figures after it.

### Fixed

- **Excerpts were sliced at a raw character offset**, so mined notes carried
  bodies cut part-way through a word. Fixed at capture; the notes already written
  are *marked* rather than trimmed, because a correctly-cut elision and a broken
  one are indistinguishable from outside and trimming would silently eat complete
  words. 41 notes carry `excerpt_edges_unverified`; 2,183 more had already been
  expired by the retro cleanup and were left alone.
- **Reference notes whose body was their own description** — what the thing was
  filed under rather than what it says. 32 notes carried a twelve-word tagline or
  nothing; median body went from 7 words to 274 after the backfill.

### Internal

- **Four rubrics, three withdrawn.** Rubrics asking "is this note worth keeping?"
  failed their own pre-registered calibration three times — κ = 0.189, 0.349,
  0.286 — and every disagreement ran agent-flagged / operator-kept. The question
  turns on what the operator wants their vault to hold, which is private to them
  and not recoverable from the text. What replaced blind labelling is
  calibration-first adjudication, with the resulting standard tested against
  held-out notes and the bar written down first. The completeness rubric survived
  because it asks something both graders can check: did the rewrite drop something
  the source said?
- Each withdrawal is recorded with what it cost — 175 labels, then 15 — rather
  than folded into the version that worked.

## [v9.8.0] — 2026-08-27

Two independent pieces, both about a system noticing things about itself.

The meters that say whether a model-written corpus is going flat, the loop that
acts on them, and the two nightly scorecards. Enrichment rewrites every memory it
touches, so the risk it carries is a corpus of distinct memories slowly becoming
one voice saying similar things. This is how that gets noticed and what happens
next.

Two things found while building it turned out to matter more than the plan. The
meters had been measuring the wrong corpus, and the mining pipeline had been
writing memories cut part-way through a word.

### Added

- **Four diversity meters** (`agentmd meters`) — trigram concentration and
  pairwise cosine similarity, which are bad rising; moving-average TTR and
  nearest-neighbour dispersion, which are bad falling. The last moves first,
  because convergence starts locally: clusters tighten while the corpus-wide
  average is still steady. The two embedding meters **refuse** when the dense arm
  is absent rather than returning zero — zero dispersion is a converged corpus and
  zero similarity is a diverse one, so a missing embedder would report "fine" or
  "collapsed" depending which number you read.
- **Cluster detection** (`agentmd clusters`) — where the corpus is converging
  rather than how much. Notes are grouped by single linkage above a cosine
  threshold and classified from provenance alone, deterministically: whether two
  notes came from one source is a fact in their frontmatter, and asking a model to
  guess would put a judgement call underneath an action that rewrites files.
  **Four kinds, and two of them decline to answer** — a `mixed` cluster has both
  problems and one fix for neither, an `unknown` cluster is a finding about
  metadata. Neither licenses an action.

  The threshold is 0.95, measured before it was chosen: the filed corpus runs
  median 0.4324, p90 0.6008, max 0.9557. Intuition said 0.90, which on the
  pre-correction population swept 451 of 500 notes into a cluster.

  Provenance is compared **exactly**. The corpus's only two clusters are
  `DeepSeek-OCR` against `DeepSeek-OCR-2` and `kimi-code` against `kimi-cli` —
  four upstream projects, two pairs. Any prefix or substring comparison calls each
  pair one source, which makes them duplicates, which stages a merge, which
  supersedes one of two real memories.
- **The correction loop** (`correction.py`) — three severities, three amounts of
  autonomy. Duplicates stage a proposal and change nothing, because `dedup` and
  `promote` sit outside `AUTO_APPLY_STAGES` and that docstring says the set must
  never grow without a fresh operator ruling. Collapsed clusters re-distill from
  source behind the revert log, one entry per cluster, stamped with the new pass
  version so the ledger sees the work land rather than repeat. A persistent trend
  writes a proposal for a person and touches no memory — a pass that rewrites its
  own prompt on the strength of its own output has no outside check left in it.
- **The enrichment breaker** (`enrichment_breaker.py`) — a latch on top of
  `check_stage_anomaly`, which decides whether *tonight* is anomalous but
  recomputes every cycle. A latch rather than a nightly threshold because the
  failure being guarded is a pass that has started writing something wrong: if the
  wrongness is steady rather than spiking, tonight looks like last night and a
  per-cycle check sees nothing. Resuming requires a name, because an anonymous
  resume is a timeout wearing a person's clothes.
- **Two nightly scorecards** — corpus health and dreaming. Every row is a number
  with its source or a dash with the reason; `Reading.measured` and
  `Reading.unavailable` are separate constructors so an absent number cannot be
  rendered as a zero.
- **The memory context graph** (`agentmd graph`) — d3-force's three forces with
  d3's own constants, so the picture is recognisably Obsidian's. Phyllotaxis
  initialization rather than random, which makes "faithful" and "the same picture
  twice" one implementation instead of two goals in tension.
- **Scorecard delivery** — `session_email.run()` returns `False` for both "not
  configured" and "the relay refused". Three outcomes now: skipped (exit 0),
  failed (exit 1), sent. Credentials never reach a log line.
- **A repair pass for damaged excerpts** (`repair_excerpts.py`) — re-cuts what a
  surviving transcript can confirm, marks what it cannot, and refuses to guess in
  between. Dry-run by default, every write through the revert log.

### Fixed

- **The meters were measuring the wrong corpus.** `runMeters` passed
  `config.EmbedScope` — three spaces chosen so the vector arm reaches the
  retrieval gold set's answers, which is a fact about scoring retrieval rather
  than about which notes enrichment writes. Measured live, that window was 393
  `_inbox`, 51 `_opinions`, 45 `desk/scratch` and **four filed memories**.

  The bias had a direction: `_inbox` accumulates near-identical mined clippings,
  which pushes similarity up. Corrected, the nearest-neighbour median moved from
  0.9770 to 0.7639 — a factor of ten on the meter the design names as the earliest
  signature of convergence — and the "recent" window went from a day and a half to
  four months. A trip line set from the old numbers would have fired on the mining
  pipeline's duplication and reported it as enrichment homogenizing the corpus.
- **Mined excerpts were cut part-way through a word.**
  `reflect._excerpt_around` sliced at a raw character offset with no
  boundary snapping, and that excerpt goes straight into a note body at four call
  sites. **2,318 notes** carried bodies opening like `...all back to direct push`,
  where the word was `fall`; 299 of them in the filed memory space. The function's
  own docstring says it exists for transparency lines, where a ragged edge is
  harmless; it was reused where the edge becomes the memory, and there was no test
  file for it at all.

  Found by an operator reading fifteen of them during a labelling calibration and
  saying they did not look like they were supposed to be that way. Two rubrics had
  already been written to classify these notes — one kept them, one flagged them —
  and neither asked whether they were simply broken.
- **A test-suite leak was hiding 219 failures.** Six modules built a temporary
  `agentmd`, exported it, and deleted the directory without unsetting the
  variable; every later module took its own early exit and shelled out to a binary
  that was gone. Green all week, because nobody runs `unittest discover` while
  developing.

### Internal

- `derived_from` joined the note parser. It is the half of provenance this corpus
  actually populates: a reference note carries `source` and no `derived_from`, a
  collapsed mining note carries the reverse.
- The clusters seam pins its own field names against the Go that emits them. Rename
  a kind constant and `plan_action` routes every cluster to `review_only` — the
  corpus quietly stops being corrected while the digest reports a stage working
  normally.


## [v9.7.1] — 2026-08-26

A patch for one defect in v9.7.0's installer: the daemon health check probed a
port spelled in as a literal rather than the one the daemon was configured to
bind, so an operator who had moved `daemon.port` got a daemon that came up
correctly and an install that failed forty-five seconds later — fatally, under
`--daemon`. A default install is unaffected and behaves exactly as before.

### Fixed

- **The installer's daemon health check probes the port the daemon will actually bind** ([`install.sh`](install.sh)) — it spelled `127.0.0.1:7821` in as a literal while the daemon resolves its port from `daemon.port` in the kernel config, so the two were free to disagree. The check now reads the same key, through `agentm_config.py --get daemon.port`, and falls back to 7821 when it is unset, unreadable, or not a number — which is what the daemon itself does. The default install is unchanged.

  **The fixed port was wrong in both directions.** An operator who moved `daemon.port` got a daemon that came up correctly and an install that failed 45 seconds later probing a port nothing was listening on — fatal under `--daemon`, a loud warning on a refresh. In the other direction, a probe aimed at a well-known port is answered by whoever holds it: in the installer's own tests the check reported a healthy daemon while `AGENTM_LAUNCHCTL` was a stub and nothing had been started at all, because the developer machine running them had a real daemon on 7821.

  **The test now owns the port it probes** ([`test_install_daemon_refresh.py`](scripts/test_install_daemon_refresh.py)) — each case starts a stub HTTP server on an OS-assigned port, writes that port to `daemon.port` in the fake `HOME`, and records what was requested, containing the probe the way `AGENTM_LAUNCHCTL` already contains launchd. Two tests pin it: one asserts the stub was the thing that received `/health`, one asserts the reported URL names the configured port and never the default. Both were mutation-checked — restoring the hardcoded port turns both red, the first with an empty request log, which is the defect stated as a failure.

The three things the per-project install was quietly carrying, given a
machine-wide home. Each was reachable only through `--scope project`, so each
was already dead on this machine before v9.7.0 removed the path entirely.

### Added

- **`verify-dispatch`** — per-project verification, registered once for the
  machine. On every Write/Edit it resolves the **edited file's own** project and
  runs that project's `.harness/verify.sh`. The predecessor hardcoded a
  cwd-relative path, which worked only because hook and project were installed
  together; machine-wide, an agent editing `~/work/api/src/x.ts` from a session
  opened in `~/work/tools` would have run the wrong project's script or, far
  more often, silently none. Two behaviours changed on the way: a `verify.sh`
  that exists but is not executable now **runs** rather than being skipped, and
  a failing verify script now **fails** — the old command ended in `|| true`, so
  a project's typecheck could fail on every edit and never once say so. The `jq`
  dependency is gone with it.
- **`compaction-marker`** — a `PreCompact` hook that appends a dated marker to
  the active plan's progress log, so entries above it read as written before the
  context was lost. It earns its keep on *automatic* compaction: a deliberate
  `/compact` is a choice you remember making, an automatic one fires mid-task
  with nothing said. Resolves the log through the process seam (vault or
  repo-local, singleton or named plan) and writes via `write-state`, which routes
  through `vault_lock.atomic_write` rather than appending past the lock.
- **`compaction-reanchor`** — a `SessionStart` hook, matcher `compact`, that
  tells the resuming session its conversation was discarded rather than paused
  and points at the marker. Deliberately short: `harness-context-session-start`
  fires on the same event and already names where state lives.

### Internal

- All three install and register through the existing hook-bundle mechanism, so
  `install.sh` was not touched. Windows twins ship for each — the pwsh merge
  requires both a `.ps1` and a pwsh fragment to register, so omitting them would
  have meant these hooks silently never firing there.
- **Host filtering was investigated and deliberately not built.** The premise —
  that `supported_hosts` needs enforcing at install time — does not hold: the one
  `[antigravity]`-only primitive lives in `harness/plugins/`, which no delivery
  path touches, and the machine-wide install has no Antigravity primitives
  destination at all. Filtering would deliver such a primitive *nowhere* rather
  than correctly. Noted while there: `supported_hosts` is now read by nothing in
  agentm, its only non-test occurrences being two writes in
  `persona_compile.py`.


## [v9.7.0] — 2026-08-26

Two unrelated things land together, and the honest framing is that they simply
finished in the same window.

The enrichment pass, and the measurement that says whether it flattened the
corpus. A raw capture is distilled into a memory by a model call wrapped in
eleven deterministic gates — five before it, six after — and the whole thing
ships off, because the eager trigger fires on real captures and that is real
spend.

Alongside it, **AgentM stops installing per project.** There were two install
scopes; the documented default was the one almost nobody wanted, and it carried
the maintenance weight of a first-class mode — two delivery mechanisms with
different on-disk shapes, a migration tool, a parity surface — to serve cases a
machine-wide install plus per-project *state* already covers. Now there is one
install location and one command, and `--update` goes too, because re-running
the installer **is** the refresh. Removing that branch also fixed a standing
bug for free: the Go daemon and the embedding-model fetch sat below it and had
never once been reachable under `--scope user`.

### Added

- **`daemon/internal/enrich`** — the pass, its two triggers and its gates. One
  body of code fired eagerly after a capture commits and again in batch over the
  standing `unfiled` queue; the trigger travels in the request rather than
  branching at the top, because exactly one thing depends on it. "The model is
  never on the critical path" is structural rather than budgeted: the capture
  path hands work to a goroutine and returns. Measured at 20 captures each
  firing a subprocess that sleeps a second, the worst capture was still under
  the 100ms budget.
- **`agentmd enrich`** — drives the batch trigger, with `--dry-run`, `--after`
  for resuming from a cursor, `--sample N --seed S` for a reproducible random
  draw, `--dump` for before/after pairs, and `--yes` to run one batch without
  arming the eager trigger.
- **The homogenization measurement.** `enrich.Measure` reports mean pairwise
  cosine similarity among the sources and again among the rewrites. A positive
  delta means the pass is making notes more alike. Per-note fidelity localizes the
  same failure to a note somebody can open. Both thresholds are pre-registered
  guesses — +0.05 and 0.55 — written down before the first run so the run could
  not talk anyone into whatever it produced.
- **The review queue as a query.** `Index.ReviewQueue` returns unfiled notes
  least-confident-first. `confidence` and `confidence_set` are two columns for
  one value, because "scored zero" and "never scored" are different facts.
- **An enrichment journal.** Every write records the previous bytes rather than
  a diff. Undoing from a diff requires the diff to still apply, which requires
  that nothing else has touched the note — exactly when somebody wants to undo.
  The entry is written before the new bytes are.

### Changed

- **BREAKING — the per-project install is retired. AgentM installs machine-wide
  and nowhere else.** `install.sh --scope project` — the historical *default*,
  which copied a `.claude/` / `.harness/` / `.agents/` tree into each target
  repo — is gone, together with the code implementing it, the tests exercising
  it, the templates it delivered, the CI gates guarding those templates, and the
  docs describing it. `install.sh` drops 1336 → 764 lines; `install.ps1` drops
  704 → 244. There is one install location, `$AGENTM_INSTALL_PREFIX` (default
  `~/.claude/`), and the installer no longer takes a target path.
- **`--update` retires with it: re-running the installer *is* the refresh.**
  Source-mode installs are symlinks into your clone and never go stale;
  release-mode installs re-copy every run. Both `agentm-update` launchers were
  passing `--update --scope user` and now do a bare re-run — they are installed
  by the surviving path itself, so this would have broken every operator's
  update on first use.
- **Retired flags fail rather than being ignored.** `--scope`, `--update` and
  `--hooks` (and their pwsh twins) each error naming their replacement; a
  positional path explains that there is no target any more. A stale caller
  passing one is announcing an expectation this installer no longer meets, and a
  silent no-op would let that ride until something downstream broke.
- **A standing bug fixed as a side effect.** The `--mcp-server` refusal and the
  entire Go-daemon/embedder section sat *below* the project-scope branch and had
  never been reachable under `--scope user`. Removing that branch's terminating
  `exit 0` makes them run for the first time, so `--daemon` / `--no-daemon` /
  `--no-embedder` now work as documented.
- **`doctor` resolves one install prefix instead of a scope.** Its three-way
  `scope: user|project|mixed` detection is gone. A populated `<project>/.claude/`
  left over from an older install is now reported once as
  `[WARN] legacy per-project tree — no longer used; safe to delete` rather than
  silently ignored: the files shadow nothing, so an operator who does not know
  they are dead keeps editing them and wonders why nothing takes effect.
- **`altitude` dampening is gated behind `daemon.altitude_enabled`, default
  off.** Part 3 landed it on the finding that no note carried the field. That
  was true of the corpus and false of the system, because capture writes
  `altitude: artifact` on every new note. The live effect was to dampen
  recently-captured notes against older unlabelled ones, penalizing recency
  rather than artifact-ness. It turns on when enrichment has labelled the
  corpus.

### Internal

- **The install test suites were rewritten, not trimmed.** Every project-scope
  assertion was folded into a machine-wide equivalent. Two needed translating
  rather than renaming: the `--update` user-edit contract became a
  `settings.json` test that injects an operator-authored hook entry, re-runs, and
  asserts both that it survives and that the hook count is unchanged (a refresh
  must not duplicate its own entries either); the log-grep idempotence check
  became a structural one. New coverage the old suites could not have had: a
  sweep asserting that `.harness/PLAN.md`, `.claude/settings.json`, `AGENTS.md`
  and friends appear under neither the prefix nor `HOME`. Both suites are now
  hermetic — scratch `HOME` as well as scratch prefix, because the installer keys
  its launcher, the launchd plist and `~/.gemini/GEMINI.md` off `$HOME`.
- **Each deleted template went in the same commit as the CI gate guarding it.**
  `validate-adapters` and `check-references` `err()` on a missing file rather
  than skipping, and `validate-adapters` runs as a direct step in all three OS
  workflows. `check-vendored-parity`'s `workflow` mode was deliberately hardened
  to hard-error on an empty template dir ("A parity gate that checks nothing is
  not green"); the hand-rolled copy of that same check in `tests-linux.yml`'s
  `dogfood-workflows` job has no such guard and would have gone vacuously green
  while verifying nothing — the more dangerous of the two to leave, because
  nothing would ever have said so.
- **Removed:** `lib/install/{bash,pwsh}/primitives.*` and `CONTRACT.md` (the
  per-project copy helpers; crickets deleted its byte-identical copy in v3.0, so
  the pact had no counterparty), `scripts/migrate-to-user-scope.{sh,ps1}` +
  `install_migrate.py` + `test_migrate_fixture.sh`, `scripts/manifest-info.py`
  (the dispatcher's frontmatter reader, left with zero callers),
  `scripts/test-install.{sh,ps1}`, and the `install_scope:` frontmatter field
  from all 10 harness primitives. `lib/install/` is now three Python primitives
  plus its checksum manifest — the `lib` parity mode was **kept**, since it
  covers exactly the files the machine-wide install executes.
- **Two live batches against the real vault**, thirty randomly-sampled unfiled
  notes each. The dispersion delta came back **−0.1293** against a +0.05
  ceiling: the pass made the notes more distinct. Twenty-two of thirty enriched;
  the eight failures were gates working, including two grounding rejections
  where the model asserted what the source did not contain.
- **Three defects the runs found and the tests did not.** The measurement read
  an embedder URL only populated for external servers. Token preservation
  demanded mining-metadata scaffolding survive, rejecting 26 of 30 notes for
  dropping words like `LOW` and `Mining`. And `No` was extracted as a name from
  `**No "I'll fix this next session"**`. All three are pinned as fixtures.
- **Ninety-one properties verified able to fail** by breaking each in turn. That
  pass found four things the green tests did not: two token extractors covering
  the same fixture token, three alias derivation routes with the same problem, a
  fourth alias route that was unreachable and is deleted, and an untested rename
  guard whose absence let a traversal slug walk a note into a derived class.

The interesting part of this one is not the bug. It is that the daily notification and email jobs kept reporting `registered (live)` in `machinery_doctor.py` the whole time they were delivering nothing — because registration was the only question the doctor asked. A job that fires on schedule and no-ops is indistinguishable, from the outside, from a job that fires and works. So there was no day on which this became visible; it would have stayed quiet until someone noticed an email that never arrived and went looking.

The same shape turns up twice more in this release, which is why it is worth naming rather than just fixing. The memory hooks had been running an interpreter that could not load `sqlite-vec` — for as long as the vector index has existed — and every caller read the resulting `None` as "index not built yet." Nothing was red there either. In all three cases the code did exactly what it was told, reported success honestly, and delivered nothing; the repair each time is a check that asks whether the thing *works*, not whether it is *installed*.

Underneath: re-running `install.sh` deleted every plugin-namespaced key from `~/.claude/.agentm-config.json`. Two programs write that file — the installer and `agentm_config.py` — and `persist_install_state()` built its output from scratch, then conditionally re-added the five keys it knew about. Everything belonging to the other writer was destroyed on each run. Observed live on 2026-08-02 against a real config: six keys gone, of which `plugins.obsidian-vault.vault_path` and `storage.backend` self-healed because `harness_memory` re-derives them from the legacy top-level `vault_path` the rebuild happened to keep, and the four `plugins.autonomy.*` keys had no such path and stayed gone.

### Added

- **The filing contract** — `standards/storage-rules.md` is now the runtime-read source of truth for where a memory goes and what shape it takes. Changing where a type routes, retiring a value, or moving a threshold is an edit to a markdown file that takes effect on the next capture, with no recompile and no release.

  The consequential part is what it replaces. The six types were a Go literal in `daemon/internal/config`, read by capture and by the MCP tool schema, and the taxonomy the batch layer checked against was a separate hardcoded set in Python. Both are gone. `daemon/internal/rules` is the only parser of that file, and everything else asks it — capture, the MCP schema, the frontmatter validator, lint, and the collapse migration, the Python side over `agentmd rules --json` once per run rather than once per note. A second parser would have been a second thing to drift, and the whole claim of the arrangement is that a type added to the rules exists everywhere at once.

  **Absence falls through; corruption halts.** A rules file that is not there is not an error, and resolution moves on to the copy embedded in the binary — which is what keeps the taxonomy defined in a checkout with no vault. A rules file that *is* there and will not parse halts filing and never falls back, because falling back is exactly the failure the arrangement exists to prevent.

  The halt is narrow, matched to what a broken contract actually endangers. Search does not read the taxonomy and keeps working; a capture that supplies no type lands untyped and `unfiled`, which is the state filing drains anyway. What stops is filing itself, a capture that *names* a type (validating the claim is precisely what is unavailable), and `agentmd gate corpus-write`, which refuses rather than let a job decide where thousands of memories belong by guessing.

  Because the two loudest surfaces keep working, the halt would otherwise be invisible — so it reports in three places that are actually read: the `filing` line on `agentmd status`, the `check-storage-rules` gate, and the nightly dreaming digest. `agentmd status` also counts the typed captures the halt has refused since boot, which is what makes a client failing every write visible rather than silent. A fix is picked up on the next health pass without a restart; capture reads a held pointer and never parses, so it stays inside its sub-100ms budget.

- **Two registers, not one.** `memory_types` holds the design's six values, carried in `type` by anything that *asserts* something. `record_kinds` holds the shapes carried in `kind` by anything that *records* something — nightly briefs, telemetry rows, session traces, the `*-index` family. A note carries one field or the other, never both.

  This is the design's "generated pages carry no type at all" generalized from `mocs/` to the whole non-memory population its absorb table did not have in view. A frontmatter census of the live vault found 43 distinct values where the design enumerates 22, and forcing `brief` to become `reference` would have put a digest of Tuesday in the same taxonomy as a convention that has held for a year. Between the two registers and the deprecation map, every live value is accounted for.

- **`check-storage-rules`** ([`check-storage-rules.py`](scripts/check-storage-rules.py)) — the contract parses, and a diff that adds a memory type carries its warrant in the same diff: the query class that needs it, the nearest existing type, and why that one does not fit. Fifty-odd values accumulated in the old taxonomy because every addition was individually defensible and nothing ever asked whether the set still cohered. Unlike `check-kind-taxonomy`, which stays advisory because the live corpus has known data-quality problems, this gate fails the battery.

- **`agentmd rules`** — prints the contract, `--json` serves it, `--file` parses a specific one, and `--init` seeds a vault from the embedded copy without ever overwriting one.

- **The six retrieval classes** — `Agent/memory/{semantic,procedural,episodic,entities,crystallized,mocs}`, each with an `_index.md` whose meaning is read from the contract rather than written beside it. Nothing moves into them yet; class assignment belongs to the enrichment pass.

### Changed

- **The frontmatter contract, on both writers.** `altitude` is emitted by every new entry and required by none — the default is what absence means, so a note written before the field existed is complete without it, and requiring it would have turned every note in the corpus into a lint error to make a point the default already makes.

  The frontmatter validator's required-field set was the shape `save.py` happened to emit rather than the contract the design specifies, and the difference was not cosmetic: the daemon's capture path writes `captured` and no `group` at all, so every note the newer writer produced would have failed validation. The set is now the design's, with `created` accepted as the legacy spelling of `captured`. The vocabulary field is required conditionally, because an `unfiled` note legitimately carries neither name until filing runs.

- **841 notes collapsed onto the contract.** One frontmatter line per note — the value where the rules retire it, the field name where the value is a memory type. No path, filename, slug or body byte changed, and the path set was identical across 15,212 files before and after. `_inbox` is deliberately out of scope, and it was 9,860 of the 10,700 a full pass would have touched: its notes carry statuses the contract does not define, which the lifecycle work owns, and enrichment rewrites every one of them when it drains the queue.

### Added

- **The three derived indexes** — chunks, links and entities, all built inside the capture transaction and all caches. They rebuild from the markdown, none is authoritative, and deleting any of them costs a reconcile pass rather than data. That claim is tested rather than asserted: one test deletes all three, rebuilds and compares, and a companion corrupts rows and proves the rebuild repairs them instead of preserving the damage. All three land additively, with no `SchemaVersion` bump — a bump discards the index file and the expensive half of rebuilding it is the re-embed, which none of this touches.

  **Chunks** carry a `header_path`, so a match points at a section rather than a file — the fix for a 38KB design document taking all five top slots from a 1.1KB focused note. This composes with the window chunking that already existed rather than replacing it: `ChunkText` splits to the embedder's context window because 562 of 9,473 notes exceed it, and a long section blows that window whatever its headings say. Header first, then window-split anything still over budget, every row keeping its section's header path. A note with no headings — 94% of the corpus — produces exactly what `ChunkText` always produced.

  **Links** are read in both wikilink and markdown form, because the corpus writes both and an extractor that read one would report half the graph, which is worse than none since it looks complete. Targets resolve by longest matching path suffix with proximity breaking a tie. An unresolved target is recorded rather than dropped: a dangling link is a fact about the corpus and it is what the stub synthesis reads later.

  **Entities** key issue, repository, commit and changelist references by namespaced URI, which makes an entity timeline addressable before any `person` type exists — and registers no type, so the growth rule is untouched.

- **Deterministic alias extraction at capture.** Acronyms in both directions, kept only when the expansion's initials actually spell the acronym; compound identifiers decomposed, so `idx_timestamp_desc` also indexes as its parts. Nothing is invented — a note with no structure to surface gets no aliases at all. Capped, because the alias column ranks above body and is scarce rather than free.

- **A capture-latency gate**, with the bar written down before the first extraction landed: p95 under 100ms over 200 captures. Capture is the operation that must never fail for an interesting reason, and this property has been broken before by a synchronous embed-at-save change that had to be reverted. Measured cost of everything added in this release: **+0.64ms at p95**, from 5.25ms to 5.89ms.

### Changed

- **9,899 notes migrated onto the contract's lifecycle** — 19,068 lines, zero unplaceable, path set identical across 15,227 files before and after. The corpus carried four statuses the contract does not define: `inbox` became `unfiled`, `promoted` became `active`, `parked` became `unfiled` (a parked note is waiting for a judgment it never got), and `evergreen` became `active` (not expiring is a decay concern, not a lifecycle state). A status outside those is left alone rather than guessed at.

### Added

- **A retrieval eval that measures the ranker anyone actually queries** ([`eval_retrieval_shipped.py`](scripts/health/eval_retrieval_shipped.py)) — it drives `agentmd search` over the frozen gold set and reports R@5, rank-to-first-hit and per-question hit/miss, deriving its query terms by importing `recall._daemon_query_terms` rather than reimplementing it, so the eval cannot drift away from the hook it is standing in for.

  The eval this replaces could not have carried a promotion decision, and it had been asked to. It scored a ranker the daemon no longer uses, with the dense arm switched off, against a question set that was not the one shipped. So this one refuses rather than approximates: a cold embedder or more than 5% stale vectors stops the run instead of quietly producing a lexical-only number reported as a hybrid one. Determinism is verified rather than assumed — `--verify-determinism` runs the whole set twice and asserts the two runs agree — and the gate was proved able to fail before anything was trusted to it, by breaking the ranker on purpose and watching the number move.

- **`check-retrieval-regression`** ([`check-retrieval-regression.sh`](scripts/check-retrieval-regression.sh)) — the eval, wired into `check-all.sh` with three honest states: it passes, it skips when there is no pinned baseline or the corpus is cold, or it fails. The promotion criterion gets a caller in the same change that ships it, because the previous one had sat behind a criterion nothing read. The baseline is pinned at R@5 = 0.78125 (50 hits of 64 scored), and every ranking claim in this release is measured against that file.

- **Space dampening, replacing the memory-root boundary.** Recall used to restrict itself to the memory root, which cured a real leak by amputation: 13% of top-5 results across 20 prompts fell outside `Agent/`, and "what should I work on next" returned two Church notes. But an invisible space is how this vault lost 9,786 notes once already, and a note that cannot be returned at all cannot be returned when it is the only answer.

  So the boundary becomes a multiplier. `dampened_spaces` in the filing contract names which spaces damp — not by how much, because a 125-point sweep over [0.02, 1.0] per class produced four distinct outcomes and every setting at or below 0.6 ranked identically. Strength is not a parameter, and a number the operator could set that provably changes nothing would be a config surface with nothing behind it. A strong distinctive match still clears the multiplier; a weak cosine neighbour does not.

- **`personal/` is contract-exempt, and no background pass reads it.** No type, no status, no altitude and no validation findings — a missing contract is the expected state there rather than an error. The design's reason for this was that those files carry no frontmatter, and that turned out to be false: all 385 carry `title`, `created` and `updated`. The exemption is therefore by path, which is also what makes it enforceable. It was previously true only by accident, since the validators happen to scope under the memory root while `Personal/` sits outside it — an arrangement that would have stopped being true the first time anything walked the vault from its root.

- **Altitude in ranking, and the default that belongs to enrichment.** A convention stating a durable rule and a note distilled from one session's exhaust are both `type: workflow`, and they should not rank alike on a general question. `altitude: artifact` dampens; a question asking for the artifact shape has the dampening lifted.

  Lifted by removing the penalty rather than adding a boost. Every multiplier in this ranker is at or below 1.0 and the negative-IDF clamp depends on it: a multiplier above 1.0 applied to a row whose score went negative would move that row up for being boosted and down for being ordinary.

  The design makes `artifact` the default so that `canonical` has to be earned, and the obvious reading — treat an absent field as `artifact` — is wrong here. No note in this corpus carries `altitude` yet, so it would apply a multiplier to all 15,824 rows, and that is not the no-op it looks like for the same clamp reason. The default belongs to enrichment, which assigns the field; the ranker reads what is written. Inert today and verified so: 0 flips in either direction against the pinned baseline. It becomes measurable in the enrichment pass, which populates the field.

### Changed

- **The decay curve moved into the daemon, and ships turned off** ([`decay.go`](daemon/internal/note/decay.go)) — the curve was never live. `lifecycle.compute_decay_score` is applied in exactly one place, `recall.query`, the in-process engine the hook uses as a *fallback* for when the daemon is absent or slow. The daemon serves the real path and had no decay at all, so "a decay score governs rank" described a path that rarely executes — and the stepped curve this release set out to promote had never been promoted even there, sitting behind a shadow-mode comment naming this eval as its criterion.

  So it was ported and then measured, and the measurement says leave it off. Same corpus, same moment, decay as the only variable, determinism verified: **R@5 fell from 0.781 to 0.750** — two questions flipped to a miss and none to a hit.

  The mechanism is not at fault; the corpus is too young for it. 89% of notes are under a month old, the oldest in the memory layer is 93 days against a first band at 182, and exactly **five notes of 15,824** cross any band at all. Two of those five are the expected answers to *"when did I switch from Antigravity to Claude?"* — decay demoted the right answer out of the top five **because it was old**, on the one question class where being old is what makes a note correct. That conflict is recorded against the design as a precondition on ever enabling decay rather than patched here, because a fix aimed at one gold-set question is tuning.

  `daemon.decay_enabled` defaults false and the shipped ranking is byte-identical to before the change. Two silent bugs were found in the port and fixed: the anchor chain stopped at `updated:`, which 7.6% of the corpus carries, and dropped `created:`, which 69.7% carries — coverage went from 12% to 71% when the rung came back, and before the fix the census read "this corpus has no age signal" when the truth was "the port dropped a rung." And the recall-access sidecar was read from the vault root when it lives under the *memory* root, a different directory: the reader found nothing, raised nothing, and would have ranked the whole corpus off its fallback anchor. `index.Open` now takes the memory root as a required argument, because a call site that forgets it produces a plausible wrong answer rather than an error.

  This pass also carries the `_inbox` vocabulary collapse the previous release deferred. That deferral was made on the reasoning that migrating then meant rewriting the same note twice; combining the two rewrites here is what makes it economy rather than postponement.

### Removed

- **Page-length ceilings in `check-wiki.py`** ([`check-wiki.py`](scripts/check-wiki.py)) — rule (k)'s per-mode word caps (tutorial 1,200 / how-to 600 / explanation 2,000) and rule (p)'s 900-word prose cap on reference pages are gone, on the operator's ruling that the limit was not useful.

  The evidence was the corpus itself. Of 47 soft warnings the strict run reported, 46 were length; they fired on every substantial design in the tree — `agentm-experience-and-dreaming` at 22,310 words, `agentm-memory-system` at 12,524, `agentm-auto-organization` at 12,058 — and not one of them had ever caused a page to be split. A warning that fires on almost everything and changes nothing is not a signal, and it drowns the warnings that are: after the removal the strict run reports **1** soft warning instead of 47, and that one names a real drift (a top-note that grew into a changelog).

  **Rule (p)'s shape checks stay.** A table-dominated explanation and a prose-dominated reference are still warned about, because those judge whether a page is the right *form* for its mode — a different question from how long it is. Rule (q)'s top-note cap stays for the same reason: it enforces a mandated shape (Status + date + one or two sentences), not a length budget. A comment where the caps used to live records the ruling so nobody re-adds them.

- **The Python vector-search stack, and the two features that rode on it** ([`recall.py`](harness/skills/memory/scripts/recall.py), [`agentm-rescope-week1-experiment.md`](wiki/designs/agentm-rescope-week1-experiment.md)) — the week-1 experiment declined the vector sidecar on 2026-08-06 and the daemon shipped without one, but the Python half stayed in the tree and kept running: five writers enqueued embeddings on every write, the idle hook fired a drain, and every query opened the index.

  **The index held 0 rows against 8,684 notes.** The ten entries in `embedding-queue.jsonl` were not a backlog to drain — they were the visible tail of a corpus that had never been enqueued at all, so "fix the drain" meant a full 8,684-note backfill. The 47-row, 4.2MB `vec-index.db` still sitting in the vault is an orphan the V5-3 device-local move left behind; reading that file instead of the live one is what made an earlier pass report the index as merely stale.

  **Removed rather than repaired,** because the pre-registered rule had already fired FTS5-only under the driver that binds (0.725 against 0.672), the daemon now in front of recall is lexical, and `VEC_COLD_EMBED_MIN_BUDGET_MS` (5,000ms) exceeds the 300ms prompt-submit budget — so the vector half declined on every interactive call even in the daemon-absent fallback. The only surface that could still reach it was the 10-second `query` CLI. The repair would have been a corpus-wide embed to restore a path this design had already measured as a loss.

  **`--filter` never depended on it.** Both `_bm25_search` and `_grep_search` apply the filter criteria as they walk; the SQL join was an optimization over a table with no rows. `verify-vec-index` gated the subsystem rather than justifying it, so the gate went with the subsystem.

  **Gone deliberately:** the write-time linker and the weekly link-improvement sweep, which ranked `**Related:**` candidates out of the same index and whose design premise was reusing the drain's embedding rather than paying a second model load. Existing Related lines are untouched, and the markup parsers `dream.py` and `lint.py` still need moved to `markdown_spans.py`.

  **Two capabilities are genuinely gone, not relocated.** `dedup_guard.find_vault_duplicate` resolved a fingerprint through the index's own `entry_meta` and was the only vault-wide duplicate check on the save path; scanning 8,684 notes per save is not a substitute, so the weekly cluster pass now owns those duplicates. `ingest`'s doc-dedup short-circuit rode on it and goes too. Both had been inert in production for as long as the index was empty, so this makes the tree honest rather than changing behavior. `embed.py` stays — `notes_link_discovery --embeddings` and the week-1 corpus layer still use it.

- **The duplicate `wiki-author` skill and `recent-wiki-changes` command** (`harness/skills/wiki-author/`, `adapters/claude-code/commands/recent-wiki-changes.md`) — both were vendored copies of primitives crickets' `wiki` plugin already owns, and both installed into `~/.claude/` under `--scope user` as bare-name standalones.

  **A bare-name standalone is never superseded by a plugin.** Claude Code namespaces plugin primitives unconditionally — the plugin copy only ever exists as `/wiki:recent-wiki-changes`, so the standalone at the bare name is not overridden, not shadowed, and not reported as conflicting. It simply keeps serving its own content forever. Installing a newer plugin therefore reads, from the operator's side, exactly like an upgrade that silently did nothing. Both copies had in fact drifted: crickets' `wiki-author` was at v0.1.1 with the `prose-pass` step and the current design links while agentm's sat at v0.1.0 without them, and crickets' `recent-wiki-changes` carries the manifest frontmatter the plugin schema requires while agentm's predates it. Deleting the installed files by hand would not have held — `install.sh --scope user` re-symlinks them from source on the next run — so the retire had to land here.

  **What this does not remove:** `scripts/recent-wiki-changes.{sh,ps1}`. crickets ships its own copy of that script (a strict superset, adding a `find_agentm_script` resolver so it runs from the installed dist location), so nothing crickets-side was ever reaching into agentm for it — and agentm's copies remain the direct-invocation surface for Antigravity and Gemini operators, who get no slash command. Only the Claude-Code-only duplicates went.

  **Consequence for the adapter shape:** `recent-wiki-changes` was the last command agentm vendored, so `adapters/claude-code/commands/` is now gone entirely and agentm ships no Claude Code slash command at all. `validate-adapters` and `check-parity` drop that surface the same way the V5 slim dropped the phase commands; both doctor surfaces re-categorize `wiki-author` from harness-required to crickets-provided (graceful-skip when crickets is unpaired, never FAIL). Pinned by `scripts/test_wiki_dupes_retired.py`, following the `diataxis-author` retire's guard pattern.


### Added

- **A gate for the one thing a crickets plugin rename actually breaks** ([`scripts/check-crickets-plugin-refs.py`](scripts/check-crickets-plugin-refs.py)) — the `wiki-maintenance` → `wiki` drift fixed above shipped two 404 links and six unresolvable dispatch instructions, and nothing in either repo would have caught it: `check-references.py` does not resolve cross-repo URLs, and a plugin qualifier is prose everywhere it appears.

  The gate checks the two shapes that break, and **only** those. A GitHub URL into `crickets/{tree,blob}/main/src/<name>/` where that directory no longer exists — a renamed plugin takes its directory with it. And a `<name>:<primitive>` dispatch where `<name>` is not a current crickets plugin — hosts namespace primitives by the *plugin* name, so a stale qualifier resolves to nothing and the promised graceful-skip degrades into a hard miss.

  **It deliberately does not flag a bare old plugin name in prose.** crickets keeps old names alive as declared capability *aliases* — `development-lifecycle` declares both `developer-workflows` and `development-lifecycle`, `wiki` declares `wiki-maintenance`, `conventions` declares `releasing-conventions` — so every capability probe against an old name still resolves, verified through `capability_resolver.capability_available`. Flagging them would fight that backward-compatibility mechanism and bury the two real failures in noise. This mirrors the scope crickets' own `check-no-dangling-name.py` sets for itself: a reference is a violation only when it resolves to **nothing**.

  Graceful-skips where no crickets checkout is reachable, since it needs the real plugin set as ground truth and a hardcoded list would be the very drift it exists to prevent — so it is `UNIT_WRAPPED` rather than a CI step, the same posture as `check-slop.py`. Verified against the real historical regressions: reintroducing either shape into `harness/documentation.md` makes it fail.

- **A doctor row for a config pointer that still resolves, just not to the live vault** ([`scripts/machinery_doctor.py`](scripts/machinery_doctor.py)) — this is the same shape as the notification jobs above, one layer down. After the vault moved off the Google Drive mount and its internal layout was reorganized, both repos' `.harness/project.json` files still named the old root. That directory had not been deleted, so every read succeeded and returned a tree frozen on the day of the move. On 2026-08-14 the agentm board-items file it pointed at was twelve days stale, and nothing had raised in the meantime.

  Wrong content is worse than missing content, because it arrives looking valid. The two new rows take each reachable `project.json` — the repo-local one and the vault-resident one — and ask whether its path-valued keys still land inside the vault this machine resolves right now. A path that is simply gone fails; so does one that exists but sits outside the vault, which is the case that had no detector at all.

  **No existing gate could have caught it.** `check-no-hardcoded-vault-path` walks the filesystem and prunes `.harness/` by name, so its exclusion has nothing to do with the directory being gitignored, and it only recognizes the retired `/Library/CloudStorage/` literal in any case — a future move between two plain local roots would pass it untouched. That gate protects what ships; this row asks whether this machine is pointed at the right place, which is a different question and needs a different check.

  `MEMORY_VAULT_PATH` and `items_source` are checked against `memory_root()`, while `IDEAS_SURFACE_PATH` is checked against `vault_path()`, because `Ideas.md` is the operator's own note one level above the memory tree and collapsing the two surfaces would flag a correct install. Discovery falls back to the main clone when run from a linked worktree, which carries no `.harness/` of its own — otherwise the row would silently vanish in exactly the worktree-native sessions this repo runs by default. Verified against the live defect it was written for: it fails the vault-resident config that is still stale today, and passes the repo-local one already corrected.

### Changed

- **Plugin references now name the plugins crickets actually ships** (52 files) — `developer-workflows` → `development-lifecycle` and `releasing-conventions` → `conventions`, following the same rename that took `wiki-maintenance` → `wiki`.

  **This was stale prose, not breakage.** The capability aliases meant every probe kept resolving, and a scan for the two breaking shapes found none for either name. What it did do was tell a reader to install a plugin under a name `claude plugin install` would reject. The arc names (`developer-workflows-autonomy`) are untouched — they are closed-arc vault folders that merely share the old plugin's name, like `wiki-maintenance-provisioning` before them.

### Fixed

- **`daemon` CI, red on all three runners since [`9db7cb3`](https://github.com/alexherrero/agentm/commit/9db7cb3)** (`daemon/go.mod`) — that commit added a direct import of `github.com/go-git/go-billy/v5/osfs` in `internal/vcs/indexlock.go` without re-tidying, so `go.mod` kept the module marked `// indirect`. The workflow's *"Dependencies are pinned and tidy"* step runs `go mod tidy` and diffs the result, so it failed on every push from then on — the daemon was never broken, only its dependency classification. The fix is the one line tidy produces: drop the marker. `go.sum` is unchanged; no version moved, nothing added or removed.

- **Every reference to crickets' wiki plugin named a plugin that no longer exists** (23 files) — crickets renamed the plugin `wiki-maintenance` → `wiki`, and agentm's references were never updated. Two kinds of breakage, not one:

  **Dangling links.** `harness/documentation.md` pointed at `crickets/tree/main/src/wiki-maintenance` and `crickets/blob/main/src/wiki-maintenance/agents/documenter.md` — both 404. **Unresolvable dispatch.** Six surfaces instructed an agent to dispatch `wiki-maintenance:documenter`, a namespaced form no host can resolve, so the graceful-skip these surfaces promised would have fired as a hard miss instead. `personas/maintainer.md` carried the same stale name as an `enhances:` edge.

  Nothing caught this because nothing checks it: `check-references.py` does not resolve cross-repo URLs, and the plugin qualifier is prose everywhere it appears. The rename is applied everywhere the name refers to the crickets plugin, and `test_documentation_six_section.py`'s required-substring now pins `wiki:documenter` — the namespaced dispatch form, i.e. the part that actually has to be right — rather than a bare plugin word that any prose satisfies.

  **Deliberately not renamed:** the two `arc_registry.py` entries. `wiki-maintenance` and `wiki-maintenance-provisioning` are real closed-arc folder names under crickets' vault `_harness/archive/designs/`; they are historical identifiers that happen to share the old plugin's name, and renaming them would break arc matching against the vault.

- **An entry too large to inject whole is excerpted rather than dropped** ([`recall.py`](harness/skills/memory/scripts/recall.py)) — the entry below got the daemon answering; this one gets its answers into context. `_apply_token_budget` was all-or-nothing per entry, so a hit bigger than the entire 20,000-token budget spent one of five retrieval slots and injected nothing. The vault's `_harness/progress.md` is 1,021,086 bytes, roughly 255,000 estimated tokens, and the daemon ranks it highly for a great many queries — so it was read, formatted, and discarded on each of them. Measured live on 2026-08-10: one prompt loaded 2 entries and omitted 3, and another omitted all five and injected nothing at all. Over 18 realistic prompts through the installed hook, recall now injects 81 entries where it injected 61, and the prompt that injected nothing injects five.

  **Excerpting rather than filtering, because filtering answers the smaller half.** Rejecting oversized candidates before they claim a slot would let the 2x over-fetch backfill, but it also throws away whatever the daemon ranked first — and on these queries that is often the most relevant document in the vault. Excerpting means no slot can yield nothing, which is what the backfill was wanted for, so the two fixes are not additive: this one contains the other.

  **Whole entries first, excerpts out of what is left.** The allocator makes two passes rather than one, so nothing that fits today starts arriving truncated tomorrow; only the budget the whole entries left over is spent on excerpts, and a single hit may claim at most a fifth of the budget — one over-long document cannot take the room several should be splitting. Every excerpt says so in its own header and opens with a marker naming the entry's real size and its path, so a partial entry is never mistaken for a complete one.

  **The daemon already knew where the match was.** `agentmd search -json` returns a `snippet` built with FTS5's `snippet()` around the matched region, and `_daemon_search` was discarding it. That snippet now leads each excerpt, because the head of a megabyte-scale append-only log is its oldest lines and has nothing to do with the query. It stays out of the recall ledger, which records why a hit surfaced rather than what the hit said.

  **The slot is now cheap as well as used.** Reading a whole entry only to learn it cannot be injected is I/O spent reaching a conclusion the file's size already gives away, so `prompt_submit` reads a bounded head instead — `token_budget` tokens plus slack, which is the largest block that could ever fit whole. A read clipped there overflows the first pass by construction and lands in the excerpt pass, so a truncated read can never be mistaken for a complete entry. Latency is unchanged: over a paired before-and-after run on the same 18 prompts, recall's own share of the hook is p50 109ms in both arms, and the daemon's own variance (16ms to 237ms) accounts for every difference in the totals.

  **Excerpted and omitted are counted separately, never summed.** An excerpted entry contributed content the agent can act on and an omitted one contributed nothing, so one number covering both would restate this bug as though it were the answer — the same GH [#92](https://github.com/alexherrero/agentm/issues/92) discipline this file is built around, which is also why the budget itself did not move. 20,000 tokens is a tenth of the context and the point was to spend it well.

  **Always-load entries still go whole or not at all.** An always-load entry is a standing convention the agent is meant to follow, and half a rule is worse than a named absence: an excerpt that stops before "except when X" reads as the whole rule. A recall hit is context rather than instruction, so only the per-prompt side excerpts.

- **Per-prompt recall asks the daemon, and starts returning entries again** ([`recall.py`](harness/skills/memory/scripts/recall.py), [`agentm-rescope-topology.md`](wiki/designs/agentm-rescope-topology.md)) — the entry below fixed the admission logic and left the arithmetic in place; the corpus then grew past it. On the operator's vault the lexical walk reaches 113 of 2,096 entries inside the 300ms interactive budget, a partial walk is discarded rather than ranked, and the semantic half declines a cold model load it cannot afford. Both halves empty, on every prompt, reported honestly. `prompt-submit` now shells out to `agentmd search -json` first and keeps the existing engine as the fallback. Through the installed hook: p50 128ms and worst 264ms over 18 realistic prompts, against a budget it previously blew on all of them.

  **Not by raising the budget.** 300ms is deliberate, and three seconds of dead air per prompt submission is a worse trade than the miss. Shelling out rather than importing is also deliberate: `recall.py` is a vendored standalone surface, and `check-one-way-imports`' `lc8-bridge` rule forbids it from importing `harness_memory` back. The spawn is already inside the measurement.

  **A prompt is not a query, which the 12ms figure hid.** That figure came from a three-word query. Handed a raw prompt the daemon costs 578ms for nine words and 2,150ms for sixteen — seven times the whole hook budget — because BM25 scores every document any common word appears in, and it ranks *worse*, returning stale archive files where the extracted keywords return the right design. Recall now asks with content words only. Over-fetching to survive filtering is not free either, so it is 2x rather than 4x: p90 goes 49ms → 58ms → 66ms as k goes 5 → 10 → 15.

  **The daemon indexes everything, which is not the same as recalling everything.** It enforces none of recall's hygiene — `_dream-staging/`, `_inbox/`, `_archive/`, `status: superseded` — so all four are re-applied on this side; a probe confirmed that was not academic, with a dream-staging proposal ranking second for "commit message trailer". Recall also stays scoped to the memory root. Measured before choosing: 13% of top-5 results across 20 prompts fell outside `Agent/`, and the leaks were not on personal-topic queries where they would be legitimate but on generic phrasings a dev session really does type — "what should I work on next" returned two Church notes. `RECALL_DAEMON_SCOPE=vault` opts back in; hits from outside the memory root are marked in the injected text and excluded from heat and decay bookkeeping, since they are readable context rather than curated memory.

  **What this is not:** the hook-push-to-session-pull inversion the rescope topology defers. Hooks still push; only the engine behind the push moved. Doing it inside the daemon's two-week validation window is a deliberate departure recorded in that design's amendment log — the alternative was two weeks of no recall.

  **A second fault, diagnosed and left alone.** The semantic half returns `sim: 0.0` with the budget removed entirely, and the cause is not the budget: the vector index opens on the resolved interpreter but holds zero rows, with ten entries sitting undrained in `embedding-queue.jsonl`. That is the asynchronous embedding queue stalling silently — the mechanism the week-1 experiment named when it ruled FTS5-only and declined the vector sidecar, having already cost four months of dead recall once. With the daemon answering, this code is unreachable except in the fallback, so removing it was left as a separable change — the Removed entry above is that change.

- **The memory hooks run a Python that can actually open the vector index** ([`resolve-python.sh`](harness/hooks/lib/resolve-python.sh), the four `harness/hooks/memory-*` hooks, issue [#92](https://github.com/alexherrero/agentm/issues/92)) — the entry below found that the vector index had never been reachable on the operator's machine and named the cause. Every memory hook ended in a bare `python3`, which is a PATH lookup; on a stock macOS box that is Apple's system Python, built without `--enable-loadable-sqlite-extensions` and therefore missing `sqlite3.Connection.enable_load_extension` entirely. `sqlite-vec` is a loadable native extension, so `_open_index()` returned `None` on every call and every caller read that as the graceful "index not built yet" skip. The index was healthy the whole time: the same script against the same vault reported `{"size": 1035}` under Homebrew's python3.13 and `{"size": null, "note": "sqlite-vec unavailable"}` under Apple's.

  **The fix is one canonical resolver** — an explicit `$AGENTM_PYTHON` override, then the first candidate whose sqlite3 build supports extension loading, then the bare `python3` floor, so a box that already worked keeps its exact behavior and a partial install degrades as it always did. One hook already carried a private copy of this probe, which is why the diagnosis was available at all. It listed only bare-name paths, and Homebrew installs a *versioned* `python3.13` with no bare symlink — so on the very machine it was written for, every candidate missed and it fell through to the incapable floor. Versioned names are probed through PATH now, and nothing is pinned to one machine's layout.

  **An explicit override is honored even when it is incapable**, deliberately: an operator who names an interpreter gets that interpreter, and the doctor row below names the override as the cause. Silently substituting a better one would make that diagnosis impossible. **The probe asks about the build rather than about `sqlite_vec`** for the same reason it can afford to — `enable_load_extension` is fixed at compile time and cannot be added in place, while a missing `sqlite_vec` is one `pip install` away, so selecting on the package would let a fixable gap veto the only viable interpreter on the box.

  **What this does not fix, stated plainly.** A cold `sentence-transformers` load is ~4.4 s and every hook invocation is a fresh process, so per-prompt recall still correctly declines the vec stream under its 300 ms budget — the admission contract below is unchanged and still doing its job. This makes semantic recall *possible*, not interactive. A warm embedder is what would make it reachable per-prompt, and a persistent FTS5 lexical index is still worth building — though now as an optimization rather than the only path, since `sqlite-vec` can load on a correct interpreter. Both stay separately sequenced. The operator's index was re-drained on the resolved interpreter as part of this change: 1052 entries enqueued, 1182 processed, 0 errors, drift to zero across 1315 entries.

- **`/doctor` can now see that the vector index is structurally unreachable** ([`machinery_doctor.py`](scripts/machinery_doctor.py)) — nothing told the operator their hooks were running an interpreter that could never load `sqlite-vec`; the graceful skip is indistinguishable from an empty index, so the outage was silent for as long as it existed. A `memory-hook-interpreter` row now reports it, and **delegates to the resolver rather than re-deriving its candidate list** — the same discipline as the `<job>:config` rows added alongside it, and for the same reason: a check carrying its own copy of the logic can report a healthy interpreter the hooks never actually pick. It distinguishes the two failures, because they have different fixes — an interpreter that cannot load extensions at all (install a capable Python) from one that can but lacks the module (`pip install sqlite-vec`) — and names an `$AGENTM_PYTHON` override when one is what selected the broken interpreter. `check-vendored-parity`'s `hook-config` mode gates the hooks' shared bootstrap alongside `_resolve_vault_path`, so one hook cannot quietly drift back to a bare `python3` the way the whole set had.

- **Per-prompt recall stops returning nothing on every prompt** ([`recall.py`](harness/skills/memory/scripts/recall.py), [`embed.py`](harness/skills/memory/scripts/embed.py), issue [#92](https://github.com/alexherrero/agentm/issues/92)) — `memory-recall-prompt-submit` returned zero entries for every prompt on any machine with `sentence-transformers` installed, which is `embed.py`'s documented default mode. `_vec_search` embedded the query *before* checking whether the vector index could be opened, so a ~3900 ms cold model load ran against a 300 ms budget; it then re-checked the deadline and threw away the embedding it had just paid for; the lexical half ran next, found no budget left, and returned nothing on its first loop iteration. On the reported repro: 4.25 s and `Loaded 0` becomes 0.07 s and the matching entry.

  **Two worse defects surfaced while reproducing it.** The vector index has never been reachable on the operator's own machine at all — the hooks run under macOS system Python, whose `sqlite3` is built without `enable_load_extension`, so `sqlite-vec` cannot load and `_open_index` returns `None` on every call. The cold embed was buying a vector that had nowhere to go, budget or no budget. And the lexical half's cost estimate was stale by two orders of magnitude: its call site claimed "<50 ms typical", measured back when the vault held under 100 entries, where a full BM25 walk now costs ~3050 ms across 1745. Under a 300 ms budget that walk reached ~70 entries and returned whichever ones the directory traversal happened to visit first — and because IDF and `avgdl` are computed over the candidate set actually reached, that is not the first slice of the real ranking but a *different* ranking over an arbitrary subset. It is also the state CI runs in, since the suite's fake `HOME` drops the user site-packages and lands in the fast, wrong-answer path.

  **The repair is stream admission: a stream runs to completion or does not run.** Cheap checks precede expensive ones — the index is opened before the query is embedded, turning a 3900 ms no-op into a 26 ms one — and a cold embedder is declined under an interactive budget rather than attempted and discarded. A corpus walk cut short by the deadline has its results dropped instead of fused.

  **Raising the budget was rejected**, because every hook invocation is a fresh process: nothing is ever warm, so a budget large enough for a cold load would stall every prompt for seconds. **Letting the lexical half run unbounded as the documented graceful fallback was rejected too** — at ~3050 ms it is no cheaper than the embed it was supposed to be falling back from. `hook.md`'s "return the partial results gathered so far" is retired rather than repaired: silence is the honest degradation when the alternative is a confident ranking no complete search would have produced.

  **The capability is not restored, and the release notes should not imply it is.** On a vault the size of the operator's, both streams are now correctly declined and recall returns an explicit, labelled nothing. That is the bug fixed, not the feature working. Getting it back needs the interactive path to be genuinely index-only — a persistent lexical index (SQLite FTS5 requires no loadable extension, so it works on exactly the hosts where `sqlite-vec` cannot) and a warm embedder — both sequenced separately rather than half-built here.

- **A zero-result recall now says whether a search actually happened** ([`recall.py`](harness/skills/memory/scripts/recall.py)) — `Loaded 0 relevant entries: (none)` read identically whether the vault genuinely held no match or no stream had run at all, which is why the above survived months of green CI: the hook fired, exited 0, and reported its overrun honestly the whole time. The transparency line now names the blocked streams and their reasons, and reserves `NOTHING WAS SEARCHED` for the case where no stream completed — a vec half that could not run while the lexical half walked the whole corpus is a coverage caveat, not a failed search. That distinction is load-bearing enough to have its own test, since a warning that always fires carries no information.

- **The idle chain's discover step stops claiming it throttled when it fetched** ([`orchestration_idle.py`](harness/skills/memory/scripts/orchestration_idle.py)) — the step's outcome label grepped stdout for `cadence` and `skip`. `discover_skills.py` always emits a `"cadence_skipped": <bool>` key, so the probe matched the key name and labelled every run `throttled`, including runs that fetched all four network sources. The label now reads the flag, the way the sibling `adapt-pass1` branch has always read `evaluated_count`.

  The unit test that should have caught this asserted `throttled` against an invented stdout — the prose string `"cadence not due; skip"`, which `discover_skills.py` has never emitted. A fixture nobody checked against the real output agreed with a label nobody checked against the real behavior. That fixture is now the JSON shape the script actually prints, and a second test pins the falsifying case: a payload reporting four fetched sources must not come back `throttled`.

- **The installer merges the config instead of rebuilding it** ([`install_state.py`](lib/install/python/install_state.py)) — `persist_install_state()` now starts from the pre-existing config and overwrites only the fields it owns. Assignment is the ownership statement; there is no list of keys to preserve, because anything not assigned is already in the dict and stays there.

  **The general rule was chosen over preserving the known namespaces**, which was the tempting narrower fix. A fix that carried forward `plugins.*` and `storage.*` would pass every test naming those families and fail the first key in the next namespace someone invents — the same shape of failure, one rename later. A fixed list is what caused this; a second fixed list is not the repair. The installer knows precisely which keys it writes, and anything else belongs to a writer that knows better than it does.

  **Retiring a key now takes an explicit entry, because a merge makes silent omission impossible.** Under the old rebuild, a field vanished from every config the moment its write site was deleted. Under a merge that same deletion makes the field immortal. `_RETIRED_KEYS` is the mechanism, and it ships non-empty: `version` is schema v1's field, replaced by `schema_version` in v4.5.1, and without an entry there, migrating a legacy `.agentm-install-state.json` would carry `"version": 1` forward into the v2 config forever. Value-scrubbing stays a separate concern and is unchanged — a `state_mode` outside `local|vault` is still dropped rather than propagated.

  One deliberate consequence: `installer_source`, `installed_shas` and `fragments` now survive a persist that omits them. Omitting an optional field means "not managing it this run," not "assert it is absent" — and nothing reads `fragments` since the `install-state-sync` hook was retired, while `installed_shas` is never written from the shell path at all.

- **`vault_lint.py` resolves `[[wikilinks]]` through `aliases:`** ([`vault_lint.py`](harness/skills/memory/scripts/vault_lint.py)) — Obsidian resolves a link by filename stem, by path, *or* by an `aliases:` frontmatter entry, and the resolver only knew the first two. On the real vault **55 of the check's 72 findings were false** — `[[docs-prose-style]]` resolves to `projects/_global/wiki-style/2026-07-05-docs-prose-style.md` and always did. Total findings drop 1593 → 1552 even while the new ledger pass adds 14, because a 76%-wrong check was the loudest thing in the report. Found while building the ledger lint, which would have shipped five false positives of its own on day one without it.

### Added

- **The daemon is now trustworthy unattended: a loud queue, a daily self-probe, and a gate that refuses corpus-wide writes with no undo** ([`daemon/internal/health`](daemon/internal/health), [`daemon/internal/probe`](daemon/internal/probe), [`daemon/internal/gate`](daemon/internal/gate), [`daemon/internal/notify`](daemon/internal/notify)) — week 4 of the rescope, and the thing that has to exist before the vault soak begins. `agentmd status` reports the filing queue's two numbers, index freshness, git state, and the last self-probe result, and exits non-zero when any of them is red; on red the daemon emails through the operator's own relay, once per calendar day per distinct set of conditions.

  **The self-probe is the round trip running as a live process.** Once a day the daemon captures a marked synthetic note **over its own MCP surface**, then asks for it back with two nonces — one that appears only in the note's aliases, one only in its prose. The alias query is the sideways question: it can only be answered from the `meta` column, so finding it proves retrieval rather than proving the index can echo. The whole trip must finish inside a budget. An in-process call would have reached past exactly the wiring that was broken the last time this system failed silently, which is why it goes over HTTP. `agentmd probe` runs it on demand through the same path. The probe note is marked `probe: self-probe` in frontmatter and excluded from measurements **by that marker, never by path** — capture shards by date, so a location rule would quietly stop matching the first time the month rolled over. The current note stays in the vault so the round trip has an artifact anyone can look at; the previous one is retired on the next successful run, and a failed probe's note is left in place as evidence.

  **`agentmd gate corpus-write` replaces an ordering sentence with a precondition.** No corpus-wide write job may start unless it passes: it refuses while the vault is not a repository, and while the worktree carries uncommitted changes, because both mean the same thing — no nameable state to revert to. On a pass it hands back the commit the job would be reverted to. It fails closed (a gate that cannot decide refuses) and has no `--force`, because what is being checked is whether an undo exists at all. `alias_backfill.py`'s `run` and `reapply` call it; `revert` deliberately does not, since gating the undo on there being an undo is the one arrangement that could strand the corpus. This is the job that motivated it — it rewrote 1,930 notes with a hand-rolled journal as its only undo, and the missing repository was the binding constraint twice in one session.

  **What running it against the real vault changed.** Two defects were found this way and neither had a failing test before it. Durations over 48 hours render as `3d1h` for a person to read and `time.ParseDuration` has no day unit, so `agentmd status` failed to parse the daemon's own output — precisely on the reports it exists to show, a queue stalled for four days or a daemon up for a month. Every test until then had used a duration short enough to dodge it. And the queue as specified went red immediately and permanently: 4,349 inherited unfiled items, oldest 29 days, which is the landfill the design already decided to rank-penalize and let dreaming drain later. An alert that is red on its first hour is one the operator filters within a week.

  **So the daemon records a queue baseline on first run**, and the thresholds read what accumulated after it. The total, the inherited count, the backlog's own age, and the baseline date are on every status surface — the pile stays counted and visible, it simply does not page, which is the difference between this and the exclusion that left recall dead for four months. The split has a second justification stronger than convenience: inherited ages come from filesystem mtime, which a sync client rewrites, so the pre-baseline half of the queue has no trustworthy age to threshold on. A four-day-old item captured after the baseline pages even with thousands of inherited items behind it.

  **Thresholds are age-dominant, per the memory design:** fifty fresh unfiled items every morning is an ordinary Tuesday, and the oldest unfiled item being three days old means filing stalled. The size backstop sits at a thousand and exists only for the case age cannot see, a producer writing thousands of fresh items at once. Two things are deliberately reported without paging — degraded git, because the migration is scheduled for later and a daily email about it would train the reader to ignore the channel, and the inherited backlog above. The gate is what makes degraded git bite.

  **The alert channel was sent end to end through the operator's real relay, and the test found a credential leak.** Everything up to that point had been exercised against a fake SMTP server; a channel whose whole purpose is reaching someone who is not watching deserves better than that, and this release is otherwise about jobs that report success while delivering nothing. Verified by running a scratch daemon on a spare port against a throwaway vault holding one four-day-old unfiled note: the queue went red, the mail arrived, and the second red evaluation five seconds later correctly did not re-send. **The leak:** `plugins.autonomy.email_smtp_url` carries the relay password in its userinfo, and both failure paths in `sendSMTP` put it in an error — `url.Parse` embeds the string it failed on, and the no-host branch printed the URL with `%q`. Either would write the password into the daemon log, which then travels wherever a log does. Both now name the config key and say plainly that the value is withheld; mutation-checked by restoring the naive wrap and watching the password appear.

  **Every corpus-wide write job asks the gate, not just the one that motivated it.** An audit of what actually rewrites the corpus found three more live paths beside `alias_backfill.py`: `recall.py heat-policy --apply` (promotes and demotes across the corpus), `sweep_junk_preferences.py --apply` (archives a cohort), and all three `migrate_arcs.py` subcommands. A contract enforced on one of four callers is a contract nobody is keeping. The call lives in one vendored module, [`corpus_gate.py`](scripts/corpus_gate.py), which relays the daemon's verdict rather than re-deriving it — a second opinion in Python is a second dialect of the gate, and the two would eventually disagree about whether an undo exists. It is byte-identical in both trees because the LC-8 bridge rule forbids kernel toolkit scripts importing back into `scripts/`, the same reason `vault_lock.py` is vendored that way, and `check-vendored-parity.sh corpus-gate` keeps them in step.

  **Two defects found by wiring it, both invisible to the tests that existed.** `agentmd gate corpus-write --json` parsed no flags at all: Go's `flag` package stops at the first non-flag argument, so every flag was folded into the gate's name. The e2e tests missed it because they all wrote the flags *before* the name — an ordering no caller uses — and it surfaced the moment a real job script invoked it the natural way. Flags now work on either side of the name, a stray second positional is an error rather than silently ignored, and a test pins all three orderings. And `check-vendored-parity.sh` dispatched modes through a `case` with no default arm, so a mode listed in `MODES` but missing its arm ran nothing and reported success — which is how the new `corpus-gate` mode "passed" before it was wired. Unknown modes now fail; confirmed by adding a phantom mode and watching it go red.

  **Also corrected here:** the filing queue counted every rank-penalized status, so `superseded` and `expired` notes were reported as waiting to be filed and the oldest retired note in the corpus sat at the head of the queue. The queue is `unfiled` and `inbox` only; the index gained a `status` column for it and the schema version moved to 2, which rebuilds rather than migrates, as a deletable cache should. Credentials are never sent to a relay that did not negotiate TLS — a URL carrying a password refuses rather than falling back to a plaintext login when `STARTTLS` is absent or stripped.

- **A gate that parses vault frontmatter as YAML** ([`check-vault-frontmatter.py`](scripts/check-vault-frontmatter.py)) — nothing did, before this. `frontmatter_validator.py` and `vault_lint.py` are stdlib-only by explicit design and split `key: value` on the first colon, and a line-splitter structurally cannot see a syntax error: it reads the value wrong and reports nothing. The Go daemon's `splitFrontmatter` is a regex split with no YAML dependency behind it. So nine notes carried unparseable frontmatter — an unquoted scalar holding a `": "`, which YAML reads as a nested mapping and rejects — for up to two months under fully green CI. They surfaced on 2026-08-08 only because `alias_backfill.py` calls `yaml.safe_load` after each write and refused them. That was the first strict parse those notes had ever met.

  **The gate deliberately does not inherit `_EXCLUDE_DIRS`**, the frozenset both linters carry. `_harness` is in it, and `_harness/` is where the design and handoff memos live — the notes most likely to break, since their `status:` and `inputs:` fields carry long prose. Excluding the place the defects live is how they lasted two months.

  Three classes are reported: a block that fails to parse, a block that parses to something other than a mapping, and a value that **truncates silently**. The third is the one with no error attached to it — an unquoted scalar holding a ` #` ends at the comment and YAML drops the rest, so the note just loses text. A conventional comment is left alone (`area: agentm/storage   # the seam owns this` is deliberate and legal), and every truncation is confirmed against the parser before it is reported: the scanner predicts the prefix YAML would keep and reports only when `safe_load` returned exactly that. When the parser disagrees, it declines to guess. The known gaps all fall in the quiet direction and are named in the script's own header.

  **The first run found two more**, both under `_harness/`, both invisible to the 2026-08-08 sweep because that sweep asked only whether the parse raised. One lost 50 of 84 characters, the other 213 of 261. Both are fixed — quoted, and the parse round-tripped to the original text before the write.

  **It carries two modes, because a CI runner has no vault.** `check-all.sh` scans the resolved vault and skips when nothing resolves; CI runs `--self-test`, which builds a scratch vault of known-bad notes and asserts each defect at the expected `file:line`. The expected side of that fixture table is hand-written rather than recomputed from the scanner's offsets, which is what caught an off-by-one in the reported line numbers while this was being written.

- **A gate that proves the idle chain does something** ([`verify-idle-chain.sh`](scripts/verify-idle-chain.sh), issue [#71](https://github.com/alexherrero/agentm/issues/71)) — `verify-v4.sh` segment E drove `orchestration_idle.py --dry-run` and asserted `"status": "dry-run"` plus the step names. That is a plan-shape check: every step in the chain could no-op forever and the gate would stay green. The new script runs the same chain without `--dry-run` and asserts what changed on disk — the mined preference that lands in the vault, the seen-state that advances, both candidates that stage under the names the fixture headings imply, the reported `staged_candidates` matching a `find` count, the `last_fire` that is recorded and then honored by a second run. Segment E keeps its cheap ordering assertions and now says in the file what it does not cover.

  It is isolated at three separate points, because the chain reaches for three different outside things. `MEMORY_TRANSCRIPT_ROOT` points at a fixture tree — the chain invokes `reflect.py corpus` without `--projects-root`, so that env var is the only thing between this gate and your real `~/.claude/projects`, and segment A asserts the seen-state names exactly the fixture session so that plumbing cannot break quietly. The discovery whitelist is seeded comments-only and the cadence state is seeded fresh, so the fetch is skipped even on a machine whose clock makes cadence miss. The adapt fixture carries no GitHub links, keeping Pass-1 enrichment away from `api.github.com`. The whole run takes about a second offline.

  **Every assertion pins to observed reality** — a path that exists, a literal from the fixture, a count from `find`. None recompute an expectation with the implementation's own formula, since a check that derives its expectation from the code under test only proves the two agree.

  The same run also covers the `post-release` dispatch, which `verify-phases.sh` drives in `--dry-run` only and which therefore carried the identical gap.

- **The idea ledger gets its own lint** ([`incubator_lint.py`](harness/skills/memory/scripts/incubator_lint.py), [#278](https://github.com/alexherrero/agentm/issues/278)) — closes the V4 #33 DC-4 deferral, which skipped the `_idea-incubator/` tree and `Ideas.md` because neither uses the `save.py` frontmatter schema. Fourteen checks over the two bespoke shapes: the five-field core (`kind`/`status`/`slug`/`created`/`updated`), `kind`-matches-file-role across the four roles, the `incubator:` back-reference, `_index.md`/`_summary.md` slug and status agreement, and `Ideas.md` heading form plus link resolution. Runs at `--scope all` or alone via a new `--scope incubator`.

  **The rules were written from the corpus, not from the docs, because the two disagree.** `idea-incubator-summary-doc.md` prescribes a five-section `_summary.md`; one of the five real summaries uses it. So body structure is not checked at all — enforcing that shape would have flagged four good files. `ideas_incubator.py`, the skeleton generator, writes `kind: idea` / `status: incubating` / `research_budget_wall_time_sec` into `personal/_idea-incubator/`; no live file uses any of it, and the real tree sits at the vault root with `kind: idea-incubator` and `research_budget_seconds`. The lint follows the files. That generator drift is real and still open — it is a write path, and this change is read-only.

  **`_idea-incubator` stays in all three `_EXCLUDE_DIRS` lists.** The exclusion means "not a `save.py`-shaped entry tree," which is still exactly true; this is a separate pass over a separate root, not a re-admission into the generic walk. Removing it from one list would also break `test_vault_lint.py`'s three-way parity pins. A test now asserts the membership directly.

  Dry run against the real vault: **14 new findings** across 23 ledger files — 10 unresolvable wikilinks, 3 missing `_summary.md` placeholders, and 1 `_index`/`_summary` status disagreement. A candidate "incubator dir with no `Ideas.md` entry" check was written, measured at 3 findings, and dropped: two of the three are agentm-roadmap and work ideas that legitimately never appear on the personal Tier-1 surface.

- **`machinery_doctor.py` asks whether the autonomy jobs are configured, not just registered** ([`machinery_doctor.py`](scripts/machinery_doctor.py)) — two new rows, `observability-notify-daily:config` and `observability-email-daily:config`. Each delegates to the channel's own reader (`session_notify.notify_enabled()`, `session_email.email_config()`) rather than re-reading the keys, so a key rename cannot drift the check away from the behavior it describes. A registered job whose config is missing is WARN, and the detail says the job "fires and silently delivers nothing." Config-absent is not FAIL: declining to opt in is a legitimate state, and these channels are absent-by-default by design. What is being caught is silence, not misconfiguration.

  The two jobs are hand-listed in `_JOB_CONFIG_CHECKS`, which is a known limit — a third config-dependent job gets no row until someone adds it. Recorded as a re-audit trigger in the design rather than left implicit.

- **`/setup --redetect` re-scans a configured repo and shows what moved** ([`project_config.py`](scripts/project_config.py)) — `project_config.py redetect` re-runs the detection rules, diffs the result against the enablement block already in `project.json`, and prints the gap. Five categories: a rule now justifies a target, a rule stopped matching, a different rule justifies it, the harness added an enableable, the harness retired one. `last_redetect_at` finally gets written; it has been reserved and `null` since V4 #32 shipped the field without the flow.

  **Re-detection surfaces; it does not apply.** The default run writes nothing but the `last_redetect_at` stamp, and `--apply` is an explicit second invocation that re-scans from scratch, so there is no stored diff that can go stale between being shown and being acted on. `--dry-run` is the read-only form that skips even the stamp.

  **Applying refreshes rationale and never touches `enabled`.** This is the call worth naming, because the V4 design's re-detection sketch said a lapsed rule should "propose disabling" — written before DC-7 locked default-all-enabled. Under DC-7 detection surfaces rationale and never gates, so the two cannot both hold. Detection loses: a lapsed rule returns a target to its default rationale, and `enabled` carries over from the stored entry untouched. Turning a skill off remains an operator act recorded through `apply_override`, which keeps re-detect incapable of disabling anything on its own.

  **An `operator_overrides` entry suppresses suggestions about its target**, reported in a separate `suppressed` list that names the override and the operator's original reason rather than being silently dropped — a decline you can't see honored is a decline you have to re-verify by hand. The `.envrc`-is-direnv false positive that `R-pii` has always had is exactly the case this closes. One exception: a `retired-target` is reported even when overridden, because a dead config entry is inventory housekeeping, not a re-suggestion of a skill you declined.

### Internal

- **The idle-chain gate was mutation-checked three ways, not trusted.** Running it with `VERIFY_IDLE_CHAIN_FAULT=dry-run` — the plans-but-never-does regression it exists to catch — turns 10 of its 19 checks red. Restoring the old grep-based discover label turns segment D red on its own, which is what makes that segment a regression guard rather than a restatement of the fix. Dropping `adapt-pass1` from `plan_steps` turns 4 red across segments A and B.

- **`memory-recall-prompt-submit` has hook-firing coverage on both shells** ([`test_memory_recall_prompt_submit_hook.py`](scripts/test_memory_recall_prompt_submit_hook.py), [`test_memory_recall_prompt_submit_hook_pwsh.py`](scripts/test_memory_recall_prompt_submit_hook_pwsh.py)) — 25 tests that drive the hook as a subprocess with a synthetic `UserPromptSubmit` payload and a fixture vault. Until now the two files mentioning this hook checked config resolution and a retirement claim; neither ran it. Its sibling `memory-recall-session-start` has had a firing test since Hardening I, so the gap was the UserPromptSubmit half of a two-hook pair.

  Covered: recall injects the entry the prompt matches and leaves the one it doesn't; always-load entries are deduped rather than re-injected on every turn; a missing vault is silent; and every failure mode — no vault, missing path, a vault that is a file, an unresolvable memory skill, malformed stdin, a payload with no `prompt` — exits 0, because a `UserPromptSubmit` hook exiting non-zero is what blocking the operator's prompt looks like to the host. The time budget is read out of `recall.py` rather than written into the test, and the overrun assertion compares the transparency line's warning against the measured clock, so it holds on a machine that overruns and one that doesn't.

  **Mutation-checked rather than trusted**, since a hook test that passes against a dead hook is the thing being guarded against. Commenting out the emit in the bash hook turns 7 tests red, in the pwsh hook 5; removing `$Input` from the pwsh pipe turns all 9 red; dropping the always-load dedup, decoupling the overrun warning from the clock, silencing the stdout blocks, and returning non-zero from the graceful-skip path each turn their own assertions red.

- **The pwsh prompt-submit hook test stopped racing the recall budget** ([`test_memory_recall_prompt_submit_hook_pwsh.py`](scripts/test_memory_recall_prompt_submit_hook_pwsh.py), [`recall.py`](harness/skills/memory/scripts/recall.py)) — `test_fires_recall_injects_the_matching_entry` failed on Windows CI against a commit whose entire diff was three inserted and two deleted lines in a design document, and re-running the same commit passed. The assertion was `assertIn(_SENTINEL, r.stdout)` and stdout was empty rather than wrong, which is the signature of the budget path rather than of a recall that ranked badly. It also blocked the `aggregate` check, so each occurrence cost two re-runs.

  **The cause is a fixed cost charged against a 300 ms interactive budget.** Before the corpus walk starts, a recall imports `embed` and `vec_index`, opens the vector index, and — on any host where `sqlite-vec` actually loads, which is Windows and not macOS system Python — creates the index database and loads a native extension. None of that scales with corpus size, so a two-entry fixture vault does not escape it: measured at 25–42 ms of the 300 ms budget on an idle M-series Mac, and larger on a loaded Windows runner. When it consumes the whole budget, `_bm25_search` finds the deadline already elapsed, reports `walked 0 of 2`, and `query()` discards the stream — so the hook exits 0 having printed nothing. The bash twin's docstring had already named the assumption this breaks, that the fixture vault is small enough for the lexical half to finish inside the budget; that is true of the walk and not of the setup preceding it.

  **The budget is now explicit for the tests that assert injection**, through a new `RECALL_BUDGET_MS` honored by the two hook-driven subcommands. The hook wrappers pass no flags, so the environment is the only channel a caller has; `query` is left out because it is invoked directly and can already pass `--budget-ms`. The fixture asks for 3000 ms — ten times production, two orders of magnitude above the setup cost, and deliberately below `VEC_COLD_EMBED_MIN_BUDGET_MS` so the vec half is still declined on affordability exactly as it is in production, rather than buying a real cold model load on a developer machine. Two sibling tests had been passing for the wrong reason and are now real: the scoped-recall test asserted a distractor was absent from an empty stdout, and the always-load dedup test asserted a `Loaded 0` that a starved budget produces just as readily as a working dedup.

  **It is not platform specific, which the first CI run on the fix proved.** The PR opened to verify the Windows repair came back red on *Linux*, in two tests nobody had reported: the bash twin's own `test_fires_recall_injects_the_matching_entry`, and `test_a_matching_entry_is_injected_within_the_default_budget` in [`test_recall_stream_admission.py`](scripts/test_recall_stream_admission.py). The second is the informative one. It calls `prompt_submit` as a plain library function with an explicit budget — no hook, no PowerShell, no subprocess, no interpreter start — and still came back with an empty stdout. That rules out shell startup as the mechanism and leaves the engine's own pre-walk setup, which is what the measurements said. Both were fixed the same way and neither was caused by this change; the run merely happened to be loaded enough to expose them.

  That second test was also renamed, off `..._within_the_default_budget`. Completing inside a production latency budget is a claim about how fast the host is, not about what recall does, and a shared runner cannot honor it. It now asserts injection under a budget the machine can meet, and pins the admission contract directly — the vec half must still decline — so the part that was actually load-bearing survives without the timing claim that was not.

  **Mutation-checked rather than trusted.** Reverting the `recall.py` half turns 5 of the 7 new tests in [`test_recall_query_cli_budget.py`](scripts/test_recall_query_cli_budget.py) red, including the end-to-end pair that drives the CLI as a subprocess and pins observed behavior — nothing at 1 ms, the entry at 3000 ms — instead of recomputing the engine's own arithmetic. The pwsh suite carries its own guard that starves the budget to 1 ms through the real hook, so a hook that stopped forwarding the environment fails loudly instead of quietly restoring the flake. Starving is the robust direction to assert in: the setup cost is tens of milliseconds on any machine, so a 1 ms deadline has always already elapsed.

- **The stream-admission suite stopped asserting on searches it never established** ([`test_recall_stream_admission.py`](scripts/test_recall_stream_admission.py)) — `test_genuine_no_match_does_not_claim_nothing_was_searched` failed twice on 2026-08-09 on the `windows-latest` install-smoke runner, on two unrelated PRs — one that added a retrieval benchmark, one that deleted four markdown files — and passed on re-run both times. The assertion is `assertNotIn("NOTHING WAS SEARCHED", stderr)`, and on the failing runs the corpus walk had reached 0 of 1 entries before the 300 ms budget elapsed. A search that did not run is precisely what that wording exists to report, so the hook was right and the test was asserting on a precondition it had not established. Same fixed-setup-cost mechanism as the entry above, one layer in: that repair widened the budget for the hook suites and left this test on the production constant.

  **The precondition moved rather than the assertion.** The wording guards real behavior, so widening the assertion to tolerate it would delete the guard. The test now runs at the 3000 ms the hook fixtures already use — still under `VEC_COLD_EMBED_MIN_BUDGET_MS`, so the vec half is declined on affordability exactly as in production — and calls a `_require_a_completed_search` guard first, which fails with the starvation named instead of leaving the real assertion to fail with a message that reads like a defect in `recall.py`. The guard keys on the discarded walk rather than on the overrun warning: a run that crossed its budget on the final check but walked the whole corpus has met the precondition, and failing it would trade one flake for another.

  **`NOTHING WAS SEARCHED` is now pinned positively too**, which it never was. The only assertion on that string anywhere in the repo was the negative one, so deleting the wording from `recall.py` outright kept the suite green — the same shape of gap the wording was added to close. Confirmed by mutation: removing the distinction turns the new test red and leaves the other sixteen green. It reaches the blocked state by exhausting the production budget on a fake clock rather than asking for 1 ms and trusting setup to burn it, because the 1 ms idiom belongs to the hook suites and does not transfer in-process — every module is already imported, and a host whose `sqlite3` cannot load extensions declines the index in microseconds. On macOS system Python the one-entry vault finished well inside the millisecond and reported a hit where the test wanted a blocked stream.

  **Four sibling tests carried the same assumption** and were repaired alongside, since a fix that repairs one instance of a recurring pattern and leaves the rest is not a fix. `deadline = time.monotonic() + 0.300` names 300 ms of budget but delivers 300 ms minus however long the host took to reach the admission check, so the `_vec_search` admission tests now hold the figure open on a frozen clock and pin the branch a given *remaining* budget selects. And `test_status_records_coverage_for_a_partial_walk` asserted only `walked <= total` against a real 0.5 ms deadline — true of a walk that completed, one that was truncated, and one that never started, so it could not tell a real coverage report from the placeholder it exists to reject. It establishes the partial walk on the fake clock the file already had, and pins both numbers against it.

  Verified under load rather than on an idle machine: 40 consecutive runs of the target suite passed while three full 3,268-test discoveries ran concurrently under four-times CPU oversubscription, which stretched each discovery from 83 s to 370 s and every target run from 0.2 s to 1.0 s.

- **The recall bug above was found by the hook-firing test, not by reasoning about the code.** Driving the real hook with a real vault is what exposed it; the engine had been read many times without anyone noticing that the deadline check after the embed discards work already paid for. Both defects found while reproducing it — the unreachable vector index and the two-orders-of-magnitude-stale cost comment — came from measuring rather than reading, which is the same lesson the session-reflection gap taught and the reason that test docstring called the gap out instead of leaving it implied.

- **The stream-admission suite is mutation-checked rather than trusted** ([`test_recall_stream_admission.py`](scripts/test_recall_stream_admission.py)) — 16 tests. The ordering rules are pinned by asserting *the embedder was never called* rather than by timing the run, so they hold on any machine regardless of whether `sentence-transformers` is installed. Three mutations were run: restoring the embed-before-open order turns 3 red, removing the cold-load decline turns 1 red, and fusing a truncated walk instead of discarding it turns 1 red. Three further guards exist to stop the fix over-correcting into "never embed": a 10 s budget must still attempt a cold load, a warm model must still be used under 300 ms, and a caller passing no deadline must not be gated at all.

  **The third mutation initially passed, and finding that out is the reason to run them.** The discard test originally used an already-expired deadline, which stops the walk at zero entries — so the results were empty before any discarding happened and the test stayed green with the discard deleted. It asserted the implementation's own outcome rather than the behavior. It now drives a fake monotonic clock that advances per read, so the walk is truncated *partway* deterministically on any machine, and the assertions are paired: the lexical half alone must produce a non-empty partial ranking, and `query()` given that same deadline must return nothing. Without the first half the second proves nothing.

  One more test earned its place by failing during development: the converse guard asserting that a search which really ran and really found nothing is *not* labelled un-searched caught the first version of the transparency line firing `NOTHING WAS SEARCHED` whenever the vec half was unavailable, even with the lexical half having walked the entire corpus.

- **Proved end to end against the real installer, not just unit tests** — unit tests are what missed this. A scratch `HOME` was built with a config carrying all six keys that were lost, and `bash install.sh --hooks --update --scope user` — the operator's exact command — run against it. Pre-fix: the same six keys destroyed, reproducing the incident. Post-fix: all six preserved with identical types, `harness_version` and `installer_source` still updating, zero keys lost.
- **Both suites were mutation-checked rather than trusted.** Reverting the installer fix on a scratch copy turns 13 of the 19 new tests in [`test_install_state_preserve.py`](scripts/test_install_state_preserve.py) red. The six that stay green are guards on behavior the old code already had — a corrupt or non-dict prior degrading cleanly, `vault_path` null when unset, an explicitly supplied `fragments` replacing the prior, the legacy `version` key dropped on migration — so they are pinning the contract, not the regression, and staying green is the correct result for them. For the doctor rows, deleting the function would only prove the symbol exists, so the mutation used instead was making `check_job_config` always report OK — the old "registration is enough" belief expressed as code — which turns 6 of its 10 new tests in [`test_machinery_doctor.py`](scripts/test_machinery_doctor.py) red.
- **The re-detect suite drives real rules, not hand-built stand-ins.** Every fixture in the diff tests builds its "before" config from `dp.detect()` over a real temp repo, mutates the repo on disk — creates `wiki/`, drops a `.env`, removes the dir again — and re-runs `dp.detect()`. A test that hand-wrote both sides of the diff would verify the differ agrees with itself and would survive the detection engine changing underneath it. Two cases carry the contract: a rule whose result changed since the last detect, and an `operator_override` suppressing a suggestion — the second is the one that proves overrides are honored, and it asserts on all three surfaces (absent from `changes`, present in `suppressed` with the operator's reason, and still disabled after an apply).
- **14 new tests** across the diff engine, the apply path, and the CLI, including the full surface-then-apply lifecycle against a vault-less repo-local project: register, grow a `wiki/` dir, dry-run (file bytes unchanged), default run (stamped, enablement untouched), `--apply` (rationale lands, `enabled` still true), then a re-run that reports no changes. That last step is the convergence check — a differ that never settles is a differ that reports noise.
- **Mutation-checked, and it found a real hole.** Five mutations were run against the suite: ignore overrides entirely, drop the `enabled` carry-over on apply, skip the `last_redetect_at` stamp, make the default run apply silently, and suppress `retired-target` along with everything else. Four failed immediately. The `enabled` carry-over survived — every existing fixture had `enabled: true` on both sides, so the line that stops re-detect re-enabling something was never actually exercised. The missing case is `enabled: false` with no recorded override, which is reachable by hand edit, isn't suppressed, and therefore does reach the apply path. `test_apply_never_re_enables_a_disabled_target` covers it; the mutation now fails.
- **29 new tests** (19 + 10). The preservation suite pins the exact six keys from the incident with their real types — `notify_enabled` is a bool on purpose, so a fix that stringifies or truthiness-filters fails — plus arbitrary unknown keys with nested and list values, which a namespace-scoped fix would fail by construction. Both surfaces are exercised: the Python API and the `persist` subcommand as a subprocess, the path `install.sh` actually takes.

## [v9.6.0] — 2026-08-01 — Minor: recall-ledger rows expire, and the hooks stop computing transcript paths

**MINOR.** Two follow-ups, each spawned by a review that named the gap rather than papering over it.

[v9.5.0](https://github.com/alexherrero/agentm/releases/tag/v9.5.0) widened every `recall-history.jsonl` row with `hits[].path`, so a row now names the vault directory a note lived in — and nothing ever removed one. That release's own pre-tag security review accepted the disclosure on condition a retention policy follow it, and wrote the condition into the design's Risks section instead of leaving it as a good intention. This is that policy. The second half is hook hygiene: both memory hooks now read `transcript_path` off the payload Claude Code already sends, rather than rebuilding it from `session_id`.

### Added

- **Recall-ledger rows expire on a 90-day clock** ([`recall_counter.py`](harness/skills/memory/scripts/recall_counter.py)) — the sweep rides `record_recall()`'s own write path, with a 25 MB ceiling as a backstop. Age subsumes redaction: a row naming a note deleted six months ago disappears because the *row* is six months old, with no vault lookup and no target that moves while you chase it.

  **Purge-by-liveness was rejected**, and the reason is worth keeping. `heat_policy`'s promote/demote and `dream._stage_tidying` **move** notes without recording old→new, so "this path no longer resolves" usually means a note alive one directory over — the sweep would delete history for precisely the notes being reorganized. Dream's dedup and compression never delete sources at all, and `crystallize.py` removes staging markers only, so there is far less orphaning here than the idea assumes. And a note deleted *because* it kept surfacing wrongly is the highest-value thing a trace can explain; purging on delete destroys the evidence exactly when it gets interesting.

  **Enforcement rides the write path rather than a scheduler** on purpose. `dream.py`'s job template is weekly, ships `dry_run: true`, and is not seeded at install; `dream_confirm.cleanup_applied_batches()` — this repo's only other retention routine — has no production caller at all. This codebase has shipped inert triggers twice, so retention was hung on the one function that provably runs, because it is the function writing the rows.

- **`$AGENTM_RECALL_HISTORY`** ([`recall_counter.py`](harness/skills/memory/scripts/recall_counter.py)) — `default_history_path()` honors the override, so a test can point the ledger somewhere disposable.

### Changed

- **The memory hooks read `transcript_path` from the hook payload** ([`memory-reflect-stop`](harness/hooks/memory-reflect-stop/memory-reflect-stop.sh), [`memory-recall-session-start`](harness/hooks/memory-recall-session-start/memory-recall-session-start.sh), and both `.ps1` twins) — Claude Code sends the field on every hook event, and its docs direct hooks to use it rather than constructing a path from `session_id`, since that correspondence is not guaranteed. The value goes straight into the session marker's `transcript:` line. `memory-reflect-idle` and `orchestration_phase.py` already read that line and needed no change.

  **This is hygiene, not a repair — reflection worked before and after.** `_resolve_transcript_for_staging()` filters markers to those whose transcript actually exists before applying its exactly-one rule, so the phantom markers the computed formula produced were discarded correctly rather than resolving to the wrong session; verified end-to-end with two phantoms and one live marker present. The win is that phantoms stop being written at all, and that a class of path-construction bug leaves the codebase. The residual symptom that prompted it: `SessionStart` sometimes fires with a session id having no transcript anywhere on disk — resume, compact and fork are the likely sources, and `/branch` is documented to mint a new id.

- **The computed slug survives as a fallback, deliberately.** With no `transcript_path` on the payload (a Claude Code predating the field), the hooks still compute the corrected `~/.claude/projects/<cwd-slug>/<session_id>.jsonl`. Deleting it would turn "this host is older" into "reflection silently never runs" — the 57-day outage of [PR #385](https://github.com/alexherrero/agentm/pull/385) reached from the opposite direction. Both branches are exercised: `verify-hook-resolution.sh` splits its payloads so two checks resolve through the formula and three through the payload, and [`test_transcript_slug.py`](scripts/test_transcript_slug.py) keeps pinning the formula against hand-written literals rather than mirroring it. A payload path naming a missing file is reported and skipped, never retried against the computed one — that would be guessing at a path again.

- **`source:` joins the session marker** — `startup` / `resume` / `clear` / `compact` / `fork`, or `unknown` when absent. Nothing reads it; it makes a marker pointing somewhere unexpected diagnosable instead of mysterious. Markers written before the field parse identically, since every reader keys on `transcript:` alone.

### Fixed

- **Session cost capture had been skipping every worktree session** ([`.claude/hooks/session-cost-capture.sh`](.claude/hooks/session-cost-capture.sh)) — a second instance of the same defect class, found in this sweep. Its slug used `tr '/' '-'`, leaving dots intact, but Claude Code converts those too, so `.claude/worktrees/<name>` — the normal shape in this repo — slugged to a directory that does not exist. [PR #385](https://github.com/alexherrero/agentm/pull/385) missed it because it lives under `.claude/` rather than `harness/hooks/`. Now reads `transcript_path` off the payload like the memory hooks, with the corrected `tr '/.' '--'` as its fallback.

### Internal

- **Three test files had been driving `prompt_submit()` against the operator's real ledger.** Harmless while the ledger only ever grew — it is why production holds a `personal/recall-entry-00.md`. It stops being harmless the moment `record_recall()` can prune, because a test run would then read-modify-write real telemetry. Isolation landed first, before the pruning did: the `$AGENTM_RECALL_HISTORY` override plus per-test redirection, verified by byte-counting the real ledger across all four `prompt_submit` suites (67 tests) and finding it unchanged. [PR #390](https://github.com/alexherrero/agentm/pull/390) had already mocked `record_recall` at those call sites; this is the layer underneath, since mocking protects the sites someone remembered to mock and pruning makes a missed one destructive rather than untidy.
- **The retention suite was mutation-tested, not trusted.** Widening the window to 9000 days (6 failures), disabling the age trigger (3), and keeping unparseable rows (1) each turn it red. A fourth mutation — re-serializing survivors — initially *passed*, because the fixture was already canonical JSON and round-tripped unchanged; that test now uses a non-canonical row and catches it. Smoke-tested on a copy of the real 1,509-row ledger: a 7-day window kept 616 and dropped 893 in 3.2 ms, oldest survivor exactly on the boundary, `kept + dropped` reconciling, and `trace()` still reading the swept file including its degrade paths. Trigger cost measured at 11.9 µs against a `prompt_submit()` that already runs vector search and BM25.
- 13 new tests across [`test_memory_reflect_stop_hook.py`](scripts/test_memory_reflect_stop_hook.py), [`test_memory_recall_hook.py`](scripts/test_memory_recall_hook.py), [`test_transcript_slug.py`](scripts/test_transcript_slug.py) and both pwsh twins, plus 5 new checks in [`verify-hook-resolution.sh`](scripts/verify-hook-resolution.sh) (8 → 13). The payload branch is proven behaviorally, not structurally: its fixtures sit outside the fake `HOME`'s projects tree entirely, at paths no slug on either platform could produce, so a hook that reverted to computing cannot reach them by accident. Mutation-checked by reverting the branch on a scratch copy and confirming the new assertions fail.
- `verify-hook-resolution.sh`'s header claimed every assertion fails under `VERIFY_HOOK_RESOLUTION_FAULT=1`. That had not been true of its dead-pointer checks since they landed — they assert pointer hygiene, which holds whether or not a vault resolves. The header now names the six vault-independent assertions so a reader running fault mode doesn't read those passes as teeth that fell out.
- `memory-reflect-idle`'s [`hook.md`](harness/hooks/memory-reflect-idle/hook.md) still documented "never deletes `.start` markers" and a skip-on-unresolvable-transcript contract, both superseded by [PR #385](https://github.com/alexherrero/agentm/pull/385)'s dead-pointer sweep. Reconciled, along with the marker-format block both hooks share.

## [v9.5.0] — 2026-07-25 — Minor: recall trace — why a memory surfaced

**MINOR.** Loose Ends Release 8 of 8 — the arc's own last conditional rung, correctly not taken when the arc closed at 7/8, picked back up whole in a dedicated session per [wiki/designs/agentm-recall-trace.md](wiki/designs/agentm-recall-trace.md).

A recalled memory's score breakdown used to exist for one prompt turn: printed into the injected block, then discarded. Auditing a bad recall meant re-running the query later and hoping the index, the decay clock, and the vault hadn't moved on since. `recall_counter.py`'s per-recall JSONL ledger (`recall-history.jsonl`) already recorded which slugs surfaced on every prompt — it just had zero production readers, and nothing recorded *why* a hit was there. This release widens that same ledger with the evidence `recall.py`'s `query()` already computes, and adds the first reader for it.

The build caught its own bug before it shipped: a first-draft capture method — recovering a recall's surviving hits by filtering the full result set against the post-truncation slug list — mis-identifies entries whenever two results share a slug, which is common in a real vault (`_index`, `_summary`, and dated notes all repeat as basenames, and `_index`/`_summary` are exactly the altitude-boosted anchors recall ranks higher). The shipped version instead packs `(slug, hit)` pairs through the existing token-budget helper unchanged, so truncation and duplicate slugs can never desync evidence from the entry it actually describes — proven by a test built around that exact scenario.

### Added

- **Per-hit recall evidence** ([`recall_counter.py`](harness/skills/memory/scripts/recall_counter.py)) — `record_recall()` gains an optional `hits` array (sim, keyword, combined, rank, and lifecycle tier/decay score when available), written alongside the existing `hit_slugs`. Omitted by default: a caller not yet passing it writes today's exact row shape, no `hits` key at all.
- **Duplicate-slug-safe capture** ([`recall.py`](harness/skills/memory/scripts/recall.py)) — `prompt_submit()` now packs the evidence through `_apply_token_budget`'s existing walk instead of recovering it afterward by slug membership; `rank` is read off the full result list before any per-file read skip can renumber it. `_apply_token_budget`'s own logic and arity are untouched.
- **`memory-recall trace <slug> [-n N]`** ([`recall.py`](harness/skills/memory/scripts/recall.py)) — explains why a memory surfaced: the N most recent recall events for a slug, most-recent-first, with the score breakdown at fixed precision. Degrades honestly on three "nothing to show" cases — no ledger, never recalled, or recalled before this feature existed to record why — each an explicit line, never silence.
- **Console pointer** ([`console.py`](harness/skills/console/scripts/console.py)) — one documented line in the Memory Activity section pointing at the new reader; no new always-rendered row, since a per-slug trace is a drill-down, not a summary metric.
- 19 new tests across `test_recall_counter.py`, the new `test_recall_trace.py`, and `test_console.py`. All 129 tests in the eight other recall-adjacent test files reconfirmed green, untouched.

Two things found in passing during the build were flagged as separate follow-ups rather than fixed inline — both landed independently before this tag, so they ship in this same release: `test_recall_token_budget.py`'s `prompt_submit()` integration tests wrote real rows into the production telemetry ledger instead of a mock ([PR #390](https://github.com/alexherrero/agentm/pull/390)); the pinned retrieval eval's query set had drifted 4 expected-notes paths against the live vault, tripping its own fail-loud gate on a cause unrelated to this feature ([PR #391](https://github.com/alexherrero/agentm/pull/391)).

A pre-tag adversarial review (after merge, before this tag) caught two more things. A real crash: `trace()` only guarded malformed JSON syntax, so a shape error (valid JSON that isn't the row's object shape) or invalid UTF-8 anywhere in the ledger raised uncaught instead of degrading honestly — fixed same day, with tests reproducing all three failure shapes. And a gap left open on purpose: each hit's stored `path` discloses vault directory structure, with no redaction tied to a note's later deletion or move. The operator reviewed it, judged it low-severity on this single-user, single-machine deployment (hashing or stripping `path` would only defeat the reader's whole purpose), named it plainly in the design's Risks section, and a rotation/redaction policy was spawned as its own separate follow-up rather than shipping the gap silently.

## [v9.4.1] — 2026-07-26 — Patch: the crystallization trigger shipped inert

**PATCH.** v9.4.0's crystallization trigger shipped inert. It could not fire in any repo with ordinary history, and the tests were green because none of their fixtures had any.

Locked call 3 ordered staging after reflect, then compensated for reflect's `.start`→`.reflected` rename by resolving `.reflected` markers too. But those persist for thirty days by design — they are the dedup record, GC'd on their own schedule — so once a repo has two reflected sessions in a month, resolution always sees multiple competing sessions and refuses. This repo carried 111 of them and the trigger reported `ambiguous-session` unconditionally from the moment it released. Nothing corrupted; it simply did nothing, quietly.

Every fixture, unit and end-to-end, carried one or two markers. None modeled a repo with history, and `test_two_live_markers_is_ambiguous` asserted that ambiguity is the correct response to two live sessions — true, and beside the point, since the real question was whether ambiguity would be the *normal* condition. Caught by dry-running the shipped feature against the real vault rather than a scratch directory.

### Fixed

- **Staging runs before reflect and resolves live `.start` markers only** ([`orchestration_phase.py`](harness/skills/memory/scripts/orchestration_phase.py)) — the first task commit stages while the marker still exists; later commits find no `.start` and skip, which is harmless because the candidate is already written and `stage_candidate` is idempotent. Accumulated `.reflected` history is now invisible to resolution. Costs `fire_count`, which stays at 1: the "how much work did this session do" prior is traded for a resolver that does not degrade as a repo ages. Rejected alternatives are recorded in the design — a freshness window (needs a calibration number, still fails on a long session) and threading the real session id through `phase-dispatch` (correct, but a cross-repo change for a case marker resolution now handles).

### Added

- **Two regression tests that model a repo with history**, the thing whose absence let this ship: one at the resolver level (40 `.reflected` markers plus one live `.start`) and one end-to-end in [`verify-phases.sh`](scripts/verify-phases.sh) (11 markers through the real CLI), plus an assertion that the staging-before-reflect ordering actually held. Verified against the real vault too: with 111 `.reflected` and a dead `.start` present, a dry-run resolves the one live session correctly.

## [v9.4.0] — 2026-07-26 — Minor: crystallization's phase-close trigger, and a 57-day-old reflection defect

**MINOR.** Crystallization's phase-close trigger — parked since 2026-07-07 on the premise that "the close of a completed exploration" named no bounded, detectable event anywhere in this codebase — ships against the events that made that premise expire, and session reflection itself gets fixed along the way.

Crickets [PR #214](https://github.com/alexherrero/crickets/pull/214) shipped `agentm_bridge.py`'s `phase-dispatch` verb: `work.md` fires `post-work` after each task's commit, `release.md` fires `post-release` once a release lands. `orchestration_phase.stage_crystallization_candidate()` now rides both as a sibling step, staging a bare marker — session id, transcript pointer, fire count — under `_crystallize-staging/`, idempotent per session with no cooldown. What it deliberately does NOT do is judge whether a session merits a digest or compose one: an orchestration chain fires outside the agent loop and cannot dispatch a sub-agent, so both stay behind `crystallize.exploration_judge_available()`, always `False` — the fourth seam of that exact shape in this codebase. Composing a digest from a staged candidate is still an operator (or future agent-side) action; the trigger only makes sure a candidate is waiting.

Checking whether the design's marker-resolution rule was even satisfiable surfaced something bigger: session reflection has never worked. Not on this machine, not through any of its three entry points, and the reason is one character.

Both memory hooks build the transcript path as `"-"` plus the cwd with slashes turned into hyphens. But an absolute path already starts with `/`, so `tr` supplies that leading hyphen on its own — the extra prefix turned a cwd of `/a/b` into `--a-b`, a directory Claude Code never creates. Every lookup missed. `memory-reflect-stop` logged "transcript not found (skipping)" and exited on every session; every marker `memory-recall-session-start` wrote carried an unresolvable pointer; and the orphan sweeper, which skips any marker whose transcript it cannot find, skipped all of them on every pass instead of ever clearing one. **200 markers had accumulated over 57 days, and not one session had ever been reflected** — the vault's zero `.reflected` markers were the receipt.

The formula was wrong a second way for worktree sessions, which this repo uses per plan: Claude Code converts `.` to `-` as well, so `.claude/worktrees/x` is `--claude-worktrees-x`, not `-.claude-worktrees-x`.

CI stayed green throughout because the checks mirrored the bug. `verify-hook-resolution.sh` computed the expected path with the *same* wrong formula and seeded the fixture there, and `test_memory_reflect_stop_hook.py`'s helper did too, under a comment that said "mirror the hook's formula." Both sides agreed with each other; neither agreed with Claude Code. The mirrors are gone — the convention is now stated independently and pinned against real directory names, so the two sides cannot drift back into agreement about something false.

### Added

- **Crystallization's phase-close trigger** ([`crystallize.py`](harness/skills/memory/scripts/crystallize.py), [`orchestration_phase.py`](harness/skills/memory/scripts/orchestration_phase.py)) — `stage_candidate()` / `list_candidates()` / `drop_candidate()` / `count_pending_candidates()` / `exploration_judge_available()`, and the tolerant `.start`-or-`.reflected` marker resolver that makes staging fire on the common post-first-task-commit path where reflect's own resolver no longer sees a `.start` file. `enable_crystallization_staging` joins `auto_orchestration.DEFAULT_CONFIG` (default on). Both push surfaces (`session_brief.py`, `console.py`) gain a pending-candidate count. Tested by 28 new tests in `scripts/test_crystallize_staging.py` plus a 10-check extension to `scripts/verify-phases.sh` proving the sibling-step wiring through the real CLI — no new gate.
- **[`scripts/test_transcript_slug.py`](scripts/test_transcript_slug.py)** — pins the transcript-path slug (below) against known-good literals taken from real `~/.claude/projects/` names (plain path, home, dotted worktree path), asserts both hooks and the gate agree, and names the `--` regression explicitly. It reads each script's own `CWD_SLUG=` line rather than reimplementing the formula, so there is one fewer copy to drift.

### Fixed

- **The transcript-path slug in both memory hooks** — `tr '/.' '--'` with no added prefix, in [`memory-reflect-stop.sh`](harness/hooks/memory-reflect-stop/memory-reflect-stop.sh) and [`memory-recall-session-start.sh`](harness/hooks/memory-recall-session-start/memory-recall-session-start.sh). Reflection resolves for the first time, including from worktree sessions.
- **Dead marker pointers are cleared instead of skipped forever** ([`memory-reflect-idle.sh`](harness/hooks/memory-reflect-idle/memory-reflect-idle.sh)) — a marker past the idle threshold whose transcript is missing, or which carries no `transcript:` line at all, has nothing left to reflect from and is deleted. A marker still inside the threshold is left alone, since a live session's transcript may not exist yet; that guard has its own test. Markers that keep failing to reflect are cleared past the existing 30-day `.reflected` GC ceiling rather than retried forever.
- **The gate that hid it** ([`verify-hook-resolution.sh`](scripts/verify-hook-resolution.sh)) — seeds the fixture at the real path, and gains three assertions covering dead-pointer clearing (8 checks, up from 5).

### Changed

- **Two tests now assert the real contract instead of the broken one.** `test_memory_reflect_stop_hook.py`'s path helper states the convention rather than copying the hook. `test_memory_reflect_idle_hook.py`'s aged-marker test asserted that an unresolvable marker *stays* — which was the leak — and now asserts it is cleared, plus a new companion test proving a fresh marker is not.

## [v9.3.1] — 2026-07-26 — Patch: the last mirror catches up to _opinions/

**PATCH.** v9.3.0's own as-built note tracked one out-of-scope gap: `dream.py` excluded `_opinions/` from its general dreaming stages ([v9.3.0](https://github.com/alexherrero/agentm/releases/tag/v9.3.0), locked call 6), but `vault_lint.py` and `frontmatter_validator.py` — both of which claim to mirror `dream.py`'s exclusion set — had gone one-way and kept walking it. A served supplement is text the agent reads as its own standards, so no lint stage may touch it, and a lane entry's bespoke frontmatter shape (a bare `created:` timestamp, no `updated:`/`tags:`/`group:`) would have flooded both walkers with false findings the moment real content lands there.

Both walkers now exclude `_opinions/`. `frontmatter_validator.py`'s exclusion set also absorbs its inline `_archive` special-case, so its "mirrors `vault_lint` exactly" claim is true again. Rather than share one imported constant — `dream.py` deliberately keeps lint out of its module import graph, and the scripts directory's standalone-copy convention is explicit elsewhere (`moc_generator.py`) — the mirror relationship is now pinned by parity tests, so a directory added to one exclusion list can't silently go missing from the others.

### Fixed

- **`vault_lint.py` + `frontmatter_validator.py` exclude `_opinions/`** ([#382](https://github.com/alexherrero/agentm/pull/382)) — closes the gap v9.3.0's own build tracked rather than fixed. Exclusion coverage extended in both walkers' test suites; a new parity test in `test_vault_lint.py` pins the three-way mirror so it can't drift silently again.

## [v9.3.0] — 2026-07-25 — Minor: standards that learn from you, part 2 — recurrence, contradiction, composition

**MINOR.** Loose Ends Release 6, continued. [v9.1.0](https://github.com/alexherrero/agentm/releases/tag/v9.1.0) (part 1) shipped the classifier: a lesson that reads as a rule about how work should be judged or done routes to an opinion supplement lane instead of general memory, and deliberately stopped there — the landed spec for what happens next was a design amendment, not something buildable, with a signal→opinion map keyed on sources that emit nothing machine-readable. This release closes that gap and ships the rest of the loop.

A design pass ([PR #379](https://github.com/alexherrero/agentm/pull/379)) closed the seven holes first, as ten locked calls with why-not-the-alternative reasoning apiece. Two of those are operator rulings that reshape the loop: the signal→opinion map is retired outright rather than built, since three of its four named sources live in crickets and emit nothing machine-readable — text-shape classification (what Stage 1 already ships) is the sole classifier, with an optional `signal_source:` field recording provenance only. And promotion into a served supplement is confirm-gated through one supervised window before it can ever auto-apply, because a served supplement is text the agent reads as its own standard, and the first pass over real content should not self-modify before a human has read a single proposal.

The build ([PR #380](https://github.com/alexherrero/agentm/pull/380)) implements all ten calls in one new deterministic dreaming stage. The **recurrence gate** clusters same-opinion candidates by `difflib` similarity at a 0.85 threshold and requires two distinct sessions before anything promotes — a single occurrence parks in an inbox lane instead. The **contradiction check** is a narrow direct-negation guard against the coded base: a suspected contradiction never serves silently, it parks and surfaces as a base-change proposal through the digest, `_meta/opinion-base-proposals.json`, and the console. **Composition** regenerates the served `personal/_opinions/<name>.md` wholly from the lane every cycle, so it's idempotent and self-healing and needs no resolver change — `opinion_resolver._read_supplement` already reads exactly that path. Every promotion still stages as a confirm-gated proposal through the existing `dream_confirm.confirm()` → revert-log path, per the confirm-gated ruling above. A reconciliation pass ([PR #381](https://github.com/alexherrero/agentm/pull/381)) then flipped both design docs' `[PENDING-IMPL]` markers to as-built and caught two more stale `[PENDING-IMPL]` mentions in a third design (`agentm-opinion-registry.md`) that this release's own wiki sweep found and fixed.

Retrieval eval unaffected — this change never touches real vault content; all verification ran against scratch vaults, same as v9.1.0.

### Added

- **`opinion_supplement.py`** ([#380](https://github.com/alexherrero/agentm/pull/380)) — a stdlib-only leaf module implementing the recurrence gate, the contradiction check, and whole-lane composition. `dream._stage_opinion_supplement()` joins `run_dream()`'s hand-wired sequence and stages every promotion as a `stage="opinion_promote"` proposal — deliberately not in `AUTO_APPLY_STAGES`, per the confirm-gated ruling.
- **Supplement health surface** ([#380](https://github.com/alexherrero/agentm/pull/380)) — `_meta/opinion-supplement-health-latest.json`, `console.section_opinion_supplements`, and `scripts/verify-opinion-supplements.sh` (proving propose → confirm → serve → resolve → revert end to end, plus the contradiction guard), wired into `check-all.sh` (34/34 green) and CI on Linux and Mac.

### Fixed

- **`kind: opinion-supplement` registered in `KNOWN_KINDS`** ([#380](https://github.com/alexherrero/agentm/pull/380)) — Stage 1 already wrote this kind; nothing recognized it.
- **`_opinions/` joins `dream._EXCLUDE_DIRS`** ([#380](https://github.com/alexherrero/agentm/pull/380)) — general dreaming stages (`link_improvement` in particular) could otherwise merge, shelve, or annotate a served supplement or lane entry.

### Internal

- **Two things stay deliberately open, not drift.** `opinion_promote` stays out of `AUTO_APPLY_STAGES` until a fresh, explicit operator ruling widens it (joining `_ANOMALY_WATCHED_STAGES` in that same future change). The two calibration numbers — the 0.85 similarity threshold and the ~20-entry lane-depth warning — are unmeasured against real lane volume, which is zero today; both carry their own re-audit trigger in the design.
- **One field-name reconciliation** ([#381](https://github.com/alexherrero/agentm/pull/381)) — the design pass named a new `signal_source:` field, but Stage 1's existing `source:` field already is that exact thing (an optional, provenance-only origin tag). The docs now name `source:`; nothing shipped changed.

## [v9.2.2] — 2026-07-25 — Patch: Loose Ends Release 5b — the prose items

**PATCH.** Docs-only. Retry-or-accept the 3 parked reference pages via the two-step cross-model prose pass (`prose_pass.py`), and the V5-6 narrative-shed "plugin host" prose sweep.

`Queue-Status-Lite.md` retried clean and applied, with two small hand-corrections found during verification (a dropped truncation-ellipsis detail restored; a few redundant lead-in lines the pass injected removed). `Vault-Lint-Checks.md` retried but **rejected** — the revision dropped `info` from the severity enum, a real factual error confirmed against `vault_lint.py`'s own `Finding.severity` type, plus several other precision losses a reference page needs (the exact kebab-case regex, the locked field-order list). Accepted as-is. `persona-tier-schema.md` failed the structural contract for the third time across two build sessions (FACT-GUARD leakage) — accepted as-is, per precedent.

The narrative-shed sweep re-verified a pre-existing queued plan (authored 2026-06-18, describing a 6-task hero-surface memory-first identity rewrite) against live content rather than assuming its age made it either stale or still fully open. Most of its scope was already done by later work — `Product-Intent.md`, `Toolkit-Interface.md`, and `How-The-Pieces-Fit.md` already lead memory-first and attribute the phase loop to crickets — and the operator's own global `~/.claude/CLAUDE.md` (the plan's largest named risk) needed no changes at all. What was genuinely still open got fixed: `harness/principles.md`'s principle ordering (state-on-disk now leads), the `README.md`/`wiki/Home.md` hero block, and `Phases.md`'s opening line. `agentm-hld.md`'s one remaining "plugin host" mention stays untouched — it's inside a labeled historical "V5 — the unbundling" line, the same append-only-history shape as `Completed-Features.md`'s own version rows. The queued plan is retired with the full reasoning recorded, not silently dropped.

### Changed

- **3 parked reference pages retried; 1 applied, 2 accepted-as-is with reasons** ([#376](https://github.com/alexherrero/agentm/pull/376)).
- **`harness/principles.md`, `README.md`, `wiki/Home.md`, `Phases.md` reframed memory-first** ([#376](https://github.com/alexherrero/agentm/pull/376)) — the V5-6 narrative-shed sweep's genuinely-open remainder.

## [v9.2.1] — 2026-07-25 — Patch: eval_v6_retrieval fails loud on drifted expected-notes

**PATCH.** Loose Ends follow-on. `eval_v6_retrieval.py` reported a confident `0.0000`-shaped result when its query set's `expected_notes` paths no longer existed in the vault — no signal separated "measured zero" from "measured nothing." Same bug shape as the `eval_v6_graph.py` fail-loud fix shipped in v9.0.5.

Confirmed live against the real vault before fixing: 4 of `query-set-v0.json`'s 22 queries reference paths that no longer exist (an archive move) — this was silently degrading real measurements, not a hypothetical risk.

No pinned-baseline regression file added — recorded as a deliberate drop, not a deferral: this eval scores against a live, continuously-growing vault, so an absolute historical floor would be noisy for reasons unrelated to retrieval quality. The existing same-run old-vs-new comparison already gives a self-relative regression signal immune to vault growth.

### Fixed

- **`eval_v6_retrieval.py` fails loud on a drifted or wrong-vault query set** ([#373](https://github.com/alexherrero/agentm/pull/373)) — `run_eval()` now checks every resolved `expected_notes` path against the vault and reports the missing count/list; `main()` exits 1 with a failing JSONL record when any are missing, mirroring `eval_v6_graph.py`'s `files_missing` contract. Latent by design, same as that fix: `run-fast-tier.sh` swallows exit codes and `health-nightly.yml` reads stdout, not the status, so wiring this into a hard gate is a separate, deliberate decision.

## [v9.2.0] — 2026-07-25 — Minor: crystallization you can actually run

**MINOR.** Loose Ends Release 7. Crystallization distils a finished exploration into a five-field digest — question, investigation, findings, lessons, open threads. It has described itself since it shipped as "the callable an operator invokes once an exploration is judged closed." It had no command-line entrypoint, so you couldn't invoke it. Now you can.

**The automatic phase-close trigger is still not built, and this release does not change that.** The roadmap item read as trigger-wiring; re-checking against the design found the trigger was deliberately deferred, with reasons that still hold — "the close of a completed exploration" names no detectable event anywhere in the codebase, and composing the five fields needs a sub-agent that the background chains structurally cannot dispatch. Its `[PENDING-IMPL]` marker stays. Crystallization does not fire on its own.

What ships is the design's own stated next step: the thin manual path, the same order `/dream` and forward learning already followed.

### Added

- **`crystallize.py` command line** ([#370](https://github.com/alexherrero/agentm/pull/370)) — `write` takes the five locked sections from a file or stdin and writes the entry; `read` parses one back. A malformed digest names the section it's missing, and a slug that's already taken reports it plainly while leaving the original entry untouched.

### Fixed

- **The auto-orchestration page described a wiring that doesn't exist** — it stated the crickets developer plugin calls in through the `phase_dispatch()` bridge. That plugin was retired and its replacement doesn't, so reflection at the end of `/work` and skill-refresh at the end of `/release` don't actually fire. Session reflection still happens on every session through the Stop hook, which is why the gap went unnoticed. The page now says so.

## [v9.1.0] — 2026-07-24 — Minor: standards that learn from you (Stage 1)

**MINOR.** Loose Ends Release 6. The first piece of the accumulate loop: a lesson that reads as *a rule about how work should be judged or done* now routes to an opinion supplement instead of general memory, and the layer that folds supplements onto the coded opinions can finally be served.

The nine coded opinions — `done`, `good`, `efficient`, `how-we-engineer` and the rest — have always been able to carry a learned supplement on top of the base. Nothing ever wrote one, and nothing in production told the resolver where to look. This release closes both ends: reflection writes standard-shaped candidates into `personal/_opinions/<name>/`, and the resolver takes a `--supplement-dir` so a caller can point it at them.

The classifier is deliberately narrow. A candidate has to read as a rule **and** be about doing work — that pair is what separates a standard from a preference wearing the same grammar. "Always use dark mode" is a preference; "always run the gates before committing" is a standard. Anything it can't place confidently takes its normal path, because over-routing puts noise in front of the standards the agent works to, while under-routing costs nothing.

**Nothing is ever written into a coded base opinion.** Supplements land in their own lane as proposals. The spec's extend-never-override guard is held here by construction rather than by a guard that isn't built yet.

### Added

- **Standard-shaped routing** ([#367](https://github.com/alexherrero/agentm/pull/367)) — reflection now recognizes a rule-shaped lesson and routes it to an opinion supplement lane, checked before the confidence ladder so a standard is never filed into general memory first. A classifier failure degrades to normal routing; reflection runs from a session-close hook and must not lose a session's candidates to it.
- **`opinion_resolver --supplement-dir`** — the learned layer can be served for the first time.

### Fixed

- **`opinion_resolver`'s supplement docstring described something impossible** — it claimed the path was "resolved through the storage seam in the real deployment", but that module is held to stdlib-only imports by its own one-way-import gate and cannot reach the seam. The caller resolves the path; the resolver stays pure.

### Internal

- Stages 2-3 of the loop are deliberately **not** built. The landed spec is a design amendment rather than an implementable design — its signal→opinion map keys on sources that emit nothing machine-readable, and six further holes (provenance schema, cross-session lesson identity, contradiction detection) need design decisions first. Recorded rather than guessed at.

## [v9.0.5] — 2026-07-24 — Patch: engine tidy-up

**PATCH.** Loose Ends Release 5, first of two. A batch of small engine tails — and re-checking each one against live code before building it changed what this release is. Two of the five items turned out to rest on wrong premises, so this ships two fixes, closes a long-parked cleanup, and corrects the backlog on the rest.

Every `kind:` value in the memory vault is now canonical. A full audit over 3,069 files found 30 that weren't: 15 had descriptive prose sitting inside the field (`handoff-artifact (verdict memo)`), and 15 were well-formed but unregistered. That's the close of a cleanup parked since the registry first shipped.

The eval fix is smaller but the same shape of problem. `eval_v6_graph.py` printed its own "fixture has drifted, these numbers aren't trustworthy" error and then exited success. A recall figure below the pass bar is a real measurement that reports through the run record; a missing fixture file means there's no trustworthy measurement at all. Those now exit differently.

### Fixed

- **`eval_v6_graph.py` exited success on a drifted fixture** ([#364](https://github.com/alexherrero/agentm/pull/364)) — it now exits non-zero. The existing test called `main()` and discarded the return value, so it passed against the bug; it now pins the exit code in both directions.

### Changed

- **Every vault `kind:` value is canonical** ([#364](https://github.com/alexherrero/agentm/pull/364), closes [#273](https://github.com/alexherrero/agentm/issues/273)) — 30 non-canonical values across 3,069 files taken to zero. `arc-index`, `dir-index` and `pilot-index` join the registry's existing `*-index` family; `capture` joins it too, because the capture pipeline writes it by default and remapping the one live instance would be undone by the next capture.
- **The organic-connectivity figure is current** — the design read "starts at 13.8%" while the meter it shipped has reported 30.0% (177 of 590 notes) since 2026-07-23.

### Internal

- **The vault-path config-resolution dedup is dropped from the backlog** — the repo's own one-way-import and vendored-parity gates require the copies that item proposed removing. Recorded with the evidence so it isn't picked up again.

## [v9.0.4] — 2026-07-24 — Patch: a smooth first run for newcomers

**PATCH.** Loose Ends Release 4. Adds the onboarding page a newcomer needs before their first background dispatch, and — found while shipping it — fixes a real locking bug that could hand any caller a permission error that was never real.

Dispatching background work through Agent View for the first time has a wall in front of it that nothing documented: a `claude --bg` session spawns its own process, so it doesn't inherit the ambient auth an interactive host injects per session. It needs `claude auth login` run once on that machine. A real acceptance run diagnosed this months ago and the autonomy design's own re-audit note asked for it to be named in onboarding docs; nothing in the wiki mentioned Agent View or `claude auth login` until now.

The lock fix came out of taking a CI failure seriously. This release's own PR — three markdown files — kept failing the Windows leg on a concurrency test it could not possibly touch, twice in a row. `vault_lock.py` told a genuine permission problem apart from a Windows `mkdir` race by asking whether the lockdir existed right after the failed `mkdir`, which is time-of-check-to-time-of-use: the holder can release in that window, so the check reads "gone" for what was pure contention and the loser raises a `PermissionError` that never happened. It now discriminates on the timeout it already has — contention clears in milliseconds, an unwritable lock root never does.

### Added

- **[Your first Agent View dispatch](https://github.com/alexherrero/agentm/blob/main/wiki/how-to/02-First-Agent-View-Dispatch.md)** ([#361](https://github.com/alexherrero/agentm/pull/361)) — a tutorial covering the one-time `claude auth login` step a new machine needs, as the numbered sequel to "Your first install". Linked from the How-to index and the sidebar.

### Fixed

- **`vault_lock` could raise a `PermissionError` that was never real** ([#361](https://github.com/alexherrero/agentm/pull/361)) — a lock holder releasing at the wrong instant made a contention retry look like a permissions failure. Affected any caller under contention, not just tests. The regression test was confirmed to fail against the unfixed code before being kept.

## [v9.0.3] — 2026-07-24 — Patch: works on every OS and install mode, part 2 — pwsh hook parity

**PATCH.** Loose Ends Release 3, Plan B of 2 (GH #72). Finishes what Plan A (v9.0.2) started: `install.ps1 -Scope user` never merged installed hooks' settings fragments into `settings.json` — so even after Plan A's directory-layout fix, hooks still never fired on a Windows user-scope install. Ported `install.sh`'s equivalent merge function to pwsh.

The four new `.ps1` hook-firing test twins this release adds earned their keep immediately: they're the first tests to ever exercise these hooks on PowerShell, and they found two more real, previously-undiagnosed bugs. One predates this entire release ladder — a PowerShell array-to-string coercion bug silently collapsed `harness-context-session-start.ps1`'s multi-line plan discovery into one unparseable line, breaking named-plan mode, the dangling-marker warning, and the singleton state block. Confirmed on real Linux and macOS CI before being fixed. The other: PowerShell's automatic `$HOME` variable doesn't follow an overridden `HOME` environment variable on Windows — it's derived from the OS user-profile API instead — which would silently misdirect any of these hooks on a real Windows machine with a custom `HOME` set (WSL and git-bash users, notably).

### Fixed

- **`install.ps1 -Scope user` never merged hook settings fragments into `settings.json`** ([#359](https://github.com/alexherrero/agentm/pull/359)) — the actual GH #72 gap. Ported `install.sh`'s `_agentm_merge_user_hook_fragments` to pwsh as `Merge-AgentmUserHookFragments`.
- **A pwsh array-join bug silently broke `harness-context-session-start.ps1`'s named-plan mode, dangling-marker warning, and singleton state injection** — predates this release; confirmed reproducing identically on real Linux and macOS CI, first caught by this release's own new test coverage.
- **PowerShell's `$HOME` doesn't follow an overridden `HOME` environment variable on Windows** — fixed across the three hooks that read it directly (`harness-context-session-start`, `memory-recall-session-start`, `memory-reflect-stop`). Real machines with no `HOME` set keep today's behavior exactly.

### Added

- **Four `.ps1` hook-firing subprocess test twins** (`harness-context-session-start`, `memory-recall-session-start`, `memory-reflect-stop`, `memory-reflect-idle`) — the coverage that found the two bugs above, running for real on macOS and Windows CI.

### Internal

- **Confirmed `--mcp-server` has no PowerShell equivalent** — it's inherently macOS-only (generates a launchd plist), so a Windows equivalent needs its own mechanism rather than a port. Flagged as a real, low-severity, separate follow-up.

## [v9.0.2] — 2026-07-24 — Patch: works on every OS and install mode, part 1 — the matrix

**PATCH.** Loose Ends Release 3, Plan A of 2 (GH #70). Builds out the install-mode × OS test matrix — `--scope user` had zero end-to-end coverage on any OS before this release.

That new coverage found a real, previously-undiagnosed bug: `install.sh`/`install.ps1`'s `--scope user` release-mode copy loop has always laid `harness/agents`, `harness/skills`, and `harness/hooks` out flat under the install prefix instead of nested — a hook landed at `<prefix>/<name>/<name>.sh` instead of `<prefix>/hooks/<name>/<name>.sh`. Since `_agentm_merge_user_hook_fragments` hardcodes `$prefix/hooks` and silently no-ops when it's missing, this has broken every real `--scope user` install without a source clone since the original implementation (V4 #30 task 8). Local testing never caught it — this machine's own `~/Antigravity/agentm` clone silently selects source mode (which lays out correctly) over release mode (which didn't). Fixed, and both smoke-install scripts now force release mode via a scratch `HOME`, closing that exact blind spot for good.

Plan A also found a second, unrelated environment limit: the four Linux/Mac-only `verify-*.sh` scripts this release meant to backfill onto Windows all hit the same git-bash/native-`python3.exe` path-translation issue in real CI. Escalated-and-parked with the exact blocker documented in `tests-windows.yml` — genuine follow-up work for a session with real Windows+git-bash access, not something to keep guessing at. Plan B (GH #72, next) fixes the still-open PowerShell side of the original bug — `install.ps1 -Scope user` doesn't merge hook fragments into `settings.json` at all yet — and adds the `.ps1` hook-firing test twins.

### Fixed

- **`--scope user` release-mode installs never actually worked** ([#358](https://github.com/alexherrero/agentm/pull/358)) — `harness/agents`, `harness/skills`, and `harness/hooks` now each copy into their own named destination directory in both `install.sh` and `install.ps1`, matching `install_symlinks.py`'s source-mode reference layout.

### Added

- **End-to-end `--scope user` test coverage** on bash (asserts hook dirs land *and* merge into `settings.json` — the test that found the bug above) and structural coverage on pwsh (hook dirs + `.agentm-config.json`, pending Plan B's fix before it can assert `settings.json` too).
- **`--local-state` coverage added to the pwsh smoke test**, mirroring bash's existing coverage.

### Internal

- **macOS CI backfilled with `test-install.sh`** — the one OS running neither the `.sh` nor `.ps1` installer-boundary guard.
- **`Compatibility.md`** no longer implies uniform per-OS CI depth; points at `CI-Gates.md`'s real gate-by-gate breakdown.

## [v9.0.1] — 2026-07-24 — Patch: a clean install, proven — Hardening II's acceptance gate closes

**PATCH.** Loose Ends Release 2. Ran Hardening II's post-FRIDAY cold-install acceptance sweep (locked call ①) against a genuinely fresh checkout: the base install/update/local-state contract, all 7 heavy-tier checks (including both B3 criteria — dashboard honest-dark on a bare install, fan-out/budget gates fail closed with no config), and a manual zero→first-recall exercise. 11 of 12 sub-checks passed clean on the first run.

One real defect surfaced: `recall.py`'s `query` CLI subcommand defaulted its time budget to the interactive UserPromptSubmit hook's tight 300ms window, which a cold (unwarmed) embedding-model load routinely exceeds — so a genuinely bare install's very first recall silently returned nothing. This is the exact symptom an earlier acceptance pass (AA4, 2026-07-08) flagged without diagnosing.

### Fixed

- **`recall.py query` silently returns nothing on a cold embedding-model load** ([#355](https://github.com/alexherrero/agentm/pull/355)) — the CLI subcommand now defaults to a dedicated, more generous `QUERY_CLI_BUDGET_MS` (10s) instead of borrowing the interactive UserPromptSubmit hook's locked 300ms budget. Both interactive hook budgets (SessionStart 500ms, UserPromptSubmit 300ms) are untouched. 4 new regression tests pin the default value and the actual slow-embed behavior.

### Internal

- **Two Loose Ends sweep-inventory items corrected, not rebuilt** — an installer vault-detection probe precedence bug and an install-state-sync moved-symlink bug were both re-verified as already shipped (v4.6.0 and v4.15.0 respectively) and annotated shipped in the record.
- **Hardening II's acceptance gate closes** — the post-FRIDAY sweep this release ran is recorded as the exit-gate evidence in `ROADMAP-MASTER.md`.

## [v9.0.0] — 2026-07-24 — Major: FRIDAY is declared complete; the version catches up

**MAJOR.** Per the project's versioning ladder (Consolidation arc Ruling 4: the major version number equals the roadmap era the project has completed), this release cuts the FRIDAY-era major. FRIDAY itself finished the day before this tag: all 9 ladder features shipped (v8.3.0 through v8.10.0), both FRIDAY-scoped designs (`agentm-capture.md`, `agentm-auto-organization.md`) launched, and the operator-run P6 arc-exit demo passed on the real machine and vault. This release doesn't ship that work again — it's the version catching up, the same shape as v7.0.0's V6/V7 catch-up two weeks earlier.

Alongside the version bump, this is also the first release of the **Loose Ends** cleanup arc (v9.x): a record-hygiene pass that fixes the small errors FRIDAY's own closing sprint left behind, and clears two stranded queued-plan holding pens that had drifted out of sync with what actually shipped.

### Fixed

- **Two integrity flags in `Completed-Features.md`** — the FRIDAY-declared-complete row was dated one day ahead of the commit that added it (`f8abe8b`, 2026-07-23 19:47 PT); the roadmap-era decoder table's FRIDAY row still read "in progress — awaiting the arc-exit demo," contradicting the row above it. Both now read true. (#352)
- **`ROADMAP-MASTER.md`'s stale V6-5/V6-17 open-flags** (vault) — both had shipped inside FRIDAY (V6-5 as `/memory lint`, feature 7; V6-17 live in the dreaming pipeline) but a leftover paragraph still listed them as never-built. Corrected; V6-16 alone stays open.
- **Two 2026-07-18 `FOLLOWUPS.md` security-auditor entries** (vault) read as open after their mitigations had already shipped in v8.6.0 — the ingest sweep's closed `tag:`/`file-under:` act-step grammar, and the automated-fetch staging/promotion gate. Both now carry a shipped annotation.
- **A self-contradicting `FOLLOWUPS.md` entry** (vault) — the voice-system design-pass item's full body still said `Status: open` while its own Overview-table summary already correctly called it stale. Reconciled.

### Internal

- **Both queued-plans holding pens triaged.** The repo's stranded `.harness/queued-plans/` (9 files, never git-tracked — `.harness/` is gitignored) held seven already-shipped-or-superseded plans and two genuinely still-pending ones: a stray-plan-artifact hygiene gate, and the V5-6 narrative-shed prose rewrite, re-verified as more than the vault-only residual it was assumed to be — `harness/principles.md` still needs its own pass. The seven were deleted; the two live ones moved to the vault's staging tier where `/queue-status-lite` can see them. The vault's own `queued-plans/` held seven more staged copies of already-shipped FRIDAY-ladder features, deleted as duplicates.

## [v8.10.0] — 2026-07-20 — Minor: wake the dormant libraries (FRIDAY ladder feature 9, final)

**MINOR.** The ninth and final feature of the FRIDAY ladder, and the last piece of the arc before the operator-run exit demo. Forward-learning runs for real against five operator-approved research sources — Anthropic, OpenAI, DeepMind, DeepSeek, and Moonshot AI — instead of sitting `dry_run` with no sources configured. Each paper is individually reviewable rather than one lumped candidate per source, which took real engineering past the plan's original "configuration only" scope: RSS/Atom parsing with per-source category filtering (OpenAI's feed carries real `Research`/`Publication` tags distinct from `Company`/`Product`/`Story`), listing-page extraction for the two labs with no RSS at all (Anthropic and DeepMind — DeepMind's publications page turned out to be genuinely client-rendered, so this is the first real exercise of the optional Playwright JS-rendering path), and a GitHub API path for the two labs that ship papers as repos rather than blog posts (their org pages' per-repo sub-links otherwise multiply one repo into several near-duplicates). None of this is a hard new dependency — Playwright is opt-in and degrades gracefully when absent, the rest is stdlib. A cross-scan dedup keyed on each item's own identity (permalink for a feed item, content hash for a whole-page source) keeps the daily cycle small once the initial backlog is seen — a real gap caught live on the first supervised run, when one big feed treated as a single candidate flooded 1,161 entries in one pass. `dry_run` is flipped off on the operator's explicit go; the daily runner cycle now finds real findings. See [#348](https://github.com/alexherrero/agentm/pull/348).

This is the last FRIDAY ladder feature — all 7 agentm-lane features plus this cross-repo one now shipped (crickets' `/open` shipped separately, v3.32.0). The operator-run arc-exit demo is next.

### Added

- **RSS/Atom parsing + optional JS-render fallback** (`forward_learning.py`, [#348](https://github.com/alexherrero/agentm/pull/348)) — `default_fetcher` auto-detects an RSS/Atom response and parses one Candidate per item/entry instead of treating the whole feed as one blob; an HTML body that looks like a client-rendered SPA shell retries once through headless Chromium when Playwright is installed, else degrades to the plain-fetch text.
- **Per-source feed category filtering** — `Source.categories`, an optional case-insensitive allowlist matched against a feed item's own `<category>` tags before the per-scan item cap applies.
- **Listing-page extraction** — `Source.link_prefix` switches a source from whole-page treatment to: extract every `<a href>` under that URL path prefix (stdlib `html.parser`), fetch each linked page individually for its own title + excerpt (preferring `<main>`/`<article>` content over the whole page, so a site's global nav doesn't dominate the stored excerpt).
- **GitHub API repo-listing support** — a source URL matching a GitHub org/user repos endpoint parses directly into one Candidate per repo (name, description, URL), avoiding the near-duplicate multiplication a repo's HTML page produces via its own `/forks`, `/issues`, `/pulls` sub-links.
- **Cross-scan per-item dedup** — a bounded `seen` list per source (permalink identity for feed items, content-hash identity for whole-page sources) so a re-scan never re-writes an already-surfaced finding.

### Internal

- 89 new tests across `forward_learning.py`'s suite (8 → 71), all hermetic (mocked network, synthetic fixtures) — feed parsing, category filtering, the JS-shell heuristic, link extraction, GitHub API parsing, and cross-scan dedup.
- The forward-learning job registered in `.harness/jobs/` (device-local, gitignored) and `dry_run` flipped `true` → `false`.

## [v8.9.0] — 2026-07-19 — Minor: fix duplicates and broken links (FRIDAY ladder feature 7 of 7)

**MINOR.** The seventh and final shipped feature of the FRIDAY arc's agentm lane, and the third and closing part of `wiki/designs/agentm-auto-organization.md` — the vault now keeps itself honest as well as tidy. A write-time dedup guard reinforces an exact-fingerprint match instead of writing a new `_1`/`_2` suffix file; a cluster-aware weekly pass collapses whole suffix families (fingerprint-exact deterministically, fuzzy matches behind a cheap-model verdict seam that stays unreachable until a model tier exists); inbox triage folds into the weekly dreaming cycle as a sibling sub-run instead of waiting on an operator-invoked command; and ambiguous dedup/merge candidates surface on a needs-your-eye list across the console, the digest, and the morning brief rather than being forced. A new lint engine (`/memory lint`) reports orphans, broken links, contradictions, and quality scores, auto-repairing only the one safe case — a mis-cased wikilink with a single unambiguous target. The connectivity and browse-surface meters land in the digest every cycle and in the health dashboard's `memory freshness+experience` axis. The remaining automation guards close out the design: the anomaly breaker generalizes from tidying-only to also watch `suffix_backlog_drain` and `lint`; a graph-snapshot cross-check catches drift between the persisted snapshot and a live re-extraction; and a sampled higher-tier audit narrows the ambiguous linking band automatically once disagreement crosses 20% — deterministic-only today, since no higher-tier-model primitive exists anywhere in this codebase yet, a named and tracked gap rather than a silent drop. See [#340](https://github.com/alexherrero/agentm/pull/340).

This closes out the entire 3-part `agentm-auto-organization.md` design — its `status` flips from `final` to `launched` — and is the last agentm-lane feature in the FRIDAY ladder before the operator-run arc-exit demo.

### Added

- **`fingerprint.py`** ([#340](https://github.com/alexherrero/agentm/pull/340)) — `compute_fingerprint()` / `normalize_body()`, a conservatively-normalized sha256 hash over a note's body (CRLF/whitespace/case folded, punctuation and wikilinks left significant — favoring false negatives over false positives), wired into `save_entry()` so every newly written note gets a real content fingerprint automatically.
- **The write-time dedup guard** (`dedup_guard.py`) — exact-fingerprint-only reinforce inside the existing write mutex, both on `save.py`'s and `capture.py`'s write paths; status/curation-aware match-target filtering.
- **Cluster-aware weekly dedup** (`inbox_triage.py`'s two-pass `_build_merge_and_promote_clusters`) — fingerprint-exact suffix families collapse deterministically into the canonical earliest note; a fuzzy near-duplicate pair requires a cheap-model verdict before merging, routing to needs-your-eye when the tier is unavailable or the judge is unsure.
- **The inbox-triage fold** (`dream.run_dream_and_auto_apply`) — inbox triage now runs automatically as a sibling sub-run every weekly cycle, sharing the cycle's own revert log; `/memory inbox --bulk-review` stays as the on-demand door into the identical engine.
- **The needs-your-eye surface** (`console.section_needs_your_eye`, `session_brief.count_needs_your_eye`, the digest) — one underlying list (`_meta/needs-your-eye.json`), three read-only surfaces.
- **The suffix-backlog drain** (`dream._stage_suffix_backlog_drain`) — a capped, self-draining collapse of the legacy active-note suffix backlog outside the inbox.
- **The lint engine + `/memory lint`** (`lint.py`) — composes `vault_lint.py`'s structural checks (four new: `supersede-cycle`, `supersede-fork`, `dangling-supersession`, `kind-taxonomy`), `graph_snapshot.orphans()`, and a new per-note quality score into one report; the one auto-repair case is span-based and fence-aware.
- **The meters, fully reported** (`dream._browse_surface_counts`, `scripts/verify-auto-org-meters.sh`) — the three-state (live/shelved/archived) browse-surface count joins the existing connectivity meter in the digest and the health dashboard.
- **The generalized anomaly breaker** (`dream_confirm.check_stage_anomaly`) — the tidying-only breaker generalized to any stage, now also watching `suffix_backlog_drain` and `lint`.
- **The graph-snapshot cross-check** (`lint._graph_snapshot_cross_check`) — a capped, rotation-cursor-tracked sample of entries compared against a live re-extraction each cycle.
- **The sampled higher-tier audit** (`dream_confirm.run_sampled_audit`, `write_time_linker.link_similarity_floor`, `console.section_sampled_audit`) — reviews applied link/merge mutations and narrows the linking similarity floor automatically once disagreement crosses 20%, flagging the console.

### Internal

- Four adversarial review passes across this plan's higher-risk tasks caught real defects, each fixed with regression tests before landing: a status/curation-blind dedup match, an ingest orphaned-chunk-family hazard, and untruthful MCP dedup reporting (the write-time guard); a cross-stage same-cycle mutation collision that could resurrect an archived note with stale content, fixed with a general path-overlap guard in `dream_confirm.auto_apply_batch` (the suffix-backlog drain); a whole-file-replace that could have corrupted a wikilink shown as a documentation example inside a fenced code block, plus a boolean finding-suppression check that could drop an unrelated still-broken finding (the lint engine); and a graph-snapshot cross-check with no persisted rotation cursor, which would have permanently starved any entry past the batch cap, fixed with the same pool-rotation pattern the link-backfill already uses (the remaining automation guards).
- The `check-governs-index` gate only evaluates `status: launched` designs — an existing `governs:` overlap between `agentm-auto-organization.md` and its sibling designs over `save.py`/`vec_index.py` sat latent since part 2's landing and surfaced only when this plan's own status flip made the design eligible for the check. Resolved by removing both files from `agentm-auto-organization.md`'s `governs:` list — it uses them but doesn't govern their design; `agentm-capture.md` and `agentm-memory-index.md` already claim them correctly.
- Known, named gaps (not silent drops): the sampled higher-tier audit and the cheap-model fuzzy-merge judge both stay permanently inert until a synchronous model-call primitive exists anywhere in this codebase; `link_improvement` is deliberately excluded from the generalized anomaly breaker's watched stages, matching this plan's own scoping to "this part's own dedup/lint mutations."

## [v8.8.0] — 2026-07-19 — Minor: notes that link themselves (FRIDAY ladder feature 6 of 7)

**MINOR.** The sixth shipped feature of the FRIDAY arc's agentm lane, and part 2 of 3 of `wiki/designs/agentm-auto-organization.md` — notes now link themselves. A newly saved note picks up to three `[[wikilinks]]` to its nearest neighbors under a **Related** line; each weekly dreaming cycle gives older notes a chance to connect to what has arrived since, both directions, revert-logged; and the vault's ~880-note unlinked backlog drains 25 notes per cycle until the pool is empty. Organic connectivity — the share of notes with at least one real, non-generated link — now prints in every dream digest, counted separately from the linker's own additions so the linker can't inflate the number it's judged by. See [#339](https://github.com/alexherrero/agentm/pull/339).

The write-time linker deliberately runs at drain time, not inline in the save call. Building it inline as designed made every save trigger a real model load and a live network round-trip (confirmed twice, including a failed `HF_HUB_OFFLINE` workaround — offline mode can't resolve an already-cached model on this sentence-transformers version) — deferring to the embedding queue's existing drain reuses the embedding drain already computes, so linking costs nothing extra and saving stays genuinely fast. The trade, named in the design's as-built notes: a new note's Related links appear on the next drain cycle, not before `save_entry()` returns. The cheap-model band the design reserves for ambiguous-similarity candidates ships as an explicit, always-unavailable seam (`dream.cheap_model_tier_available()`) — no budgeted synchronous model-call primitive exists in this codebase, so the band degrades to "left unlinked," the design's own named fallback, rather than a silent drop.

### Added

- **`vec_index.nearest()`** ([#339](https://github.com/alexherrero/agentm/pull/339)) — the vector index's first nearest-neighbor query: top-k with a similarity floor, on the same `1 - distance/2` similarity scale `recall.py` already uses.
- **`graph_snapshot.py`** — the typed-edge graph persisted device-local (sibling to `vec-index.db`, same never-sync rationale) and rebuilt incrementally — an mtime-diffed full walk each cycle, or a targeted single-note mode the write-time linker uses so one save never costs a vault walk. `incoming` / `outgoing` / `orphans` queries.
- **`write_time_linker.py`** — up to `MAX_RELATED_LINKS` (3) Related links per new note above `LINK_SIMILARITY_FLOOR` (0.70), applied at drain time via a `link=True` flag on the embedding-queue record `save_entry()` already writes. Fence-aware, last-match-wins, idempotent `merge_related_slugs()` shared with the weekly sweep; `same_ingest_batch()` keeps ingest batches outward-only (their reading-order nav + doc backlink already link them internally).
- **`_stage_link_improvement()`** (`dream.py`) — the sixth dreaming stage: both-direction links for confident matches (`CONFIDENT_SIMILARITY_THRESHOLD`, 0.85) among notes changed since the last cycle (its own dedicated cursor), plus the backfill — 25 orphans per cycle from `graph_snapshot.orphans()` with a persisted attempted-set so unmatched notes can't starve the batch slots. Joined `AUTO_APPLY_STAGES` under the design's standing "every link move auto-applies" ruling; everything revert-logged.
- **The connectivity meter** (`dream._connectivity_meter`) — organic connectivity and the generated-link count, computed independently, in every dream digest header.

### Internal

- Two adversarial review passes caught 5 real defects before merge: a TOCTOU race in the linker's read-then-locked-write, a non-idempotent double-apply breaking drain's own idempotency contract, a staleness signal the write-time linker's snapshot nudge was silently consuming out from under the weekly sweep, fence-unaware Related-line merging, and a pair-dedup set that dropped genuinely confident reverse-direction matches. All fixed with regression tests that fail against the pre-fix code.
- Known deferred gaps, named in the design's as-built notes rather than hidden: no anomaly breaker scoped to the new stage (the fixed 25-cap is its only bound), the cheap-model band unbuilt, and the Meters section's browse-surface counts + health-dashboard FRIDAY-family wiring belong to other parts.

## [v8.7.0] — 2026-07-19 — Minor: old notes out of the way (FRIDAY ladder feature 5 of 7)

**MINOR.** The fifth shipped feature of the FRIDAY arc's agentm lane, and the first of three parts of `wiki/designs/agentm-auto-organization.md` — the vault starts maintaining itself. A new tidying stage in `dream.py` moves cold notes and unused artifacts out of the way on their own: a memory untouched for five years moves to its tier's `_archive/` (a digest preview at 4.5 years first), and a non-memory artifact untouched for a year moves to its tier's `_shelf/`, returning automatically the cycle after it's touched again. Every move is a revertable delete-and-write pair, journaled through the existing revert log, and auto-applies with no confirmation gate. See [#337](https://github.com/alexherrero/agentm/pull/337).

The stepped rank-curve retune that feeds the archive lane (full strength to 6mo silence, half to 1y, an eighth to 3y, a sixteenth to 5y, replacing the flat 30-day exponential half-life) ships shadow-mode only: it computes alongside the live curve but drives nothing until a new `--decay-curve stepped` mode on the pinned retrieval eval (`scripts/health/eval_v6_retrieval.py`) confirms it doesn't regress ranking quality — the same standing rule that already gated the original RRF-retrieval change. A new anomaly breaker guards the tidying stage's own auto-apply: a cycle proposing several times the usual volume applies nothing from that stage — not a capped partial batch — and flags the digest, rather than risking an abnormal spike being a bug instead of routine backlog.

Task 4 (the artifact shelf) hit a real design gap mid-build: the design's own words name "any injection into a conversation" as a touch, but nothing in this codebase tracks that. Resolved by operator ruling before continuing: an artifact is any entry with no `kind:` frontmatter field at all, and "touch" reuses the exact mechanism the memory-archive lane already tracks — a genuine `recall.py` hit — rather than a new, broader tracker that would need instrumenting skills and hooks in the separate `crickets` repo. Windows CI caught one real, pre-existing bug after the PR opened: `lifecycle.py`'s `decisions/` archive exemption silently broke on Windows, where converting a real `Path` object through `PurePosixPath(str(rel_path))` collapsed a backslash-separated path into a single segment — live since 2026-07-07 (V6-1), surfaced only because this plan's own new test was the first caller anywhere to exercise the exemption with a real `Path` object instead of a hand-written string literal.

### Added

- **The tidying stage** (`harness/skills/memory/scripts/dream.py`, [#337](https://github.com/alexherrero/agentm/pull/337)) — `_stage_tidying()`, a fifth dreaming stage: the memory-archive lane and the artifact-shelf lane, both auto-applying via `dream_confirm.py`'s existing revert-logged apply path.
- **`compute_decay_score_stepped()` and `compute_decay_score_shadow()`** (`lifecycle.py`) — the stepped decay curve and a per-entry old-vs-new comparison, shadow-mode only; `compute_decay_score()`, the function `recall.py`'s live ranking actually calls, is untouched.
- **`--decay-curve stepped`** on `scripts/health/eval_v6_retrieval.py` — compares live RRF ranking against the same ranking with the shadow curve substituted in via a reversible module-attribute monkeypatch, isolating the decay-curve retune from the fusion formula.
- **`--include-archive`** on `recall.py`'s `query` command — mirrors the existing `--include-inbox` toggle exactly; built from scratch, since the design assumed it already existed and it didn't.
- **The anomaly breaker** (`dream_confirm.check_tidying_anomaly`) — a trailing 8-cycle baseline and a 3× trip threshold, scoped to the tidying stage specifically.
- **[AgentM Auto-Organization](https://github.com/alexherrero/agentm/wiki/agentm-auto-organization)** — the design lifted to `wiki/designs/`, status held at `final` (not `launched` — only part 1 of 3 has shipped). Both parent designs (`agentm-memory-system.md`, `agentm-experience-and-dreaming.md`) gained pointer amendments the same day.
- **[Tune the archive](https://github.com/alexherrero/agentm/wiki/Tune-The-Archive)** — the new how-to page, with every tunable constant's real value cross-checked against code.

### Fixed

- **`lifecycle.py`'s `decisions/` archive exemption silently broke on Windows** — `PurePosixPath(str(rel_path))` treated a real `Path` object's backslash-separated string form as a single filename segment rather than a path to split, so the exemption's `"decisions" in parts` check never matched. Pre-existing since 2026-07-07 (V6-1), not introduced by this plan. Fixed with a plain `Path(rel_path)` call, correct on every platform.

### Internal

- 89 new tests across `test_memory_lifecycle.py`, `test_dream.py`, `test_dream_confirm.py`, `test_recall_exclusions.py`, and `test_eval_v6_retrieval.py`.
- `AUTO_APPLY_STAGES` in `dream_confirm.py` gains `"tidying"` alongside the existing `"compression"`, on the same "retire it, reversible via the undo/revert log" basis the 2026-07-11 ruling already established.

## [v8.6.0] — 2026-07-18 — Minor: capture from your phone (FRIDAY ladder feature 4 of 7)

**MINOR.** The fourth shipped feature of the FRIDAY arc's agentm lane, and the last of `wiki/designs/agentm-capture.md`'s three parts — the capture trilogy is now fully shipped, and the design's status moves from `final` to `launched`. This release adds the ingest sweep (`harness/skills/memory/scripts/ingest_sweep.py`), the hourly runner job that automates the phone-capture flow end to end: it fetches forwarded links and documents sitting in `_inbox/`, runs a deterministic act step, folds ideas into the ledger, and re-stamps chat-surface timestamps. See [#333](https://github.com/alexherrero/agentm/pull/333).

This is the first thing in the codebase that autonomously executes an action derived from a field flagged as a security concern one feature ago, so it shipped gated behind two explicit operator rulings (logged and resolved via `FOLLOWUPS.md` before the plan was even activated): the act step is a closed, deterministic action grammar (`tag:`/`file-under:` only) — never a model interpreting `instructions` free text; and the automated sweep's fetches stage in place on the originating candidate and promote to permanent memory only after surviving one full sweep cycle, asymmetric to explicit, human-invoked `/memory ingest`, which is unaffected and keeps writing directly.

Pre-merge review — before the PR, on the highest-stakes feature in this ladder so far — found and fixed five real defects, the most consequential of which was a pre-existing gap in `recall.py`/`vec_index.py`: semantic/vector recall never respected the `_inbox` exclusion at all, only keyword recall did, so an operator running the idle hook's own suggested drift-report remedy would have enqueued staged, unreviewed content into the vector index — undermining the exact trust boundary this feature exists to build. Also found and fixed: a TOCTOU gap (5 of 7 candidate-write sites unprotected by `vault_mutex`, the same class of bug closed in `capture.py` one commit earlier in this ladder), a content-corruption bug on a body/marker collision, silently-dropped promotion failures, and a state-machine ordering bug. A sixth, Windows-only bug — `os.mkdir` raising `PermissionError` instead of `FileExistsError` for the identical lock-contention race — surfaced only on the CI Windows leg after the PR opened, confirmed as a real, pre-existing `vault_lock.py` gap (not a flaky test) and fixed in both vendored copies.

### Added

- **The ingest sweep** (`harness/skills/memory/scripts/ingest_sweep.py`, [#333](https://github.com/alexherrero/agentm/pull/333)) — six duties, one hourly job: fetch + stage, clip-skip, promotion via unmodified `ingest.ingest()`, the `tag:`/`file-under:` act-step dispatcher, idea-ledger fold, timestamp re-stamp, and an exact-`source_url` duplicate check for same-cycle resends.
- **`templates/jobs/capture-ingest-sweep.yaml`** — the new job manifest, `tier: T3`, `dry_run: true` (ships dark until an operator confirms a real cycle, matching this repo's convention for every other new job — corrected from the plan's original draft).
- **Two new how-to pages** — [Capture from your phone](https://github.com/alexherrero/agentm/wiki/Capture-From-Your-Phone) and [Ingest an article](https://github.com/alexherrero/agentm/wiki/Ingest-An-Article) (the latter closes a documentation gap from feature 3, which shipped without its own page).

### Fixed

- **Semantic recall never respected the `_inbox` exclusion** (`recall.py`, `vec_index.py`, [#333](https://github.com/alexherrero/agentm/pull/333)) — a pre-existing gap, not introduced by this plan, but live and consequential once this feature's staging mechanism put untrusted external content somewhere it mattered. Fixed with a new `_is_inbox_path()` backstop on both vec-search result paths, and by excluding `_inbox` from the drift-report walk that otherwise recommends indexing it.
- **`vault_mutex` protected only 1 of 7 candidate read-modify-write call sites** — the same TOCTOU shape closed in `capture.py` one commit earlier. Every candidate-patching function now re-reads fresh and writes inside the lock.
- **A content-corruption bug on a body/marker collision** — the original plain `"## Fetched content"` heading collided with real prose containing that string. Fixed with a start/end marker pair requiring both present as a match.
- **Promotion failures were never surfaced** in the digest — a permanently-failing promotion retried and silently re-failed forever.
- **A Windows-only `PermissionError`-vs-`FileExistsError` race in `vault_lock.py`'s mkdir retry loop** — caught only by the Windows CI leg, after the fix already covered every other candidate write site. Affects every `vault_mutex` caller in the codebase, not just this feature.

### Internal

- `wiki/designs/agentm-capture.md`'s status moves `final → launched`; its Trust Boundary section corrected to name both staging mechanisms explicitly (inbox triage for `memory_capture`, the sweep's own review window for automated fetches) rather than overclaiming one uniform mechanism.
- 24 tests in `test_ingest_sweep.py`, plus new regression tests in `test_vec_index.py`, `test_recall_exclusions.py`, and `test_vault_lock.py` for the review-driven fixes.

## [v8.5.0] — 2026-07-18 — Minor: read and remember articles (FRIDAY ladder feature 3 of 7)

**MINOR.** The third shipped feature of the FRIDAY arc's agentm lane: `wiki/designs/agentm-capture.md`'s second of three parts, "read and remember articles." This release adds `/memory ingest <url|file>`, which reads a web page or a local file and writes it straight into permanent memory — one intact full-document note plus a set of small, reading-order-linked chunk notes for retrieval, both forms always produced together, neither replacing the other. Unlike part 1's `memory_capture` (which only ever stages to `_inbox/` pending triage), ingestion writes through `save_entry()` from the start — a deliberate, differently-trusted write path for a differently-invoked door: an operator (or an agent under operator direction) explicitly names the URL or file to ingest, rather than casually forwarding a thought. Omitting `--topic` returns a title-based suggestion and writes nothing until you confirm it with `--topic` — a real confirmation step, not an auto-accept. See [#331](https://github.com/alexherrero/agentm/pull/331).

A pre-merge adversarial review — run *before* the PR this time, not retroactively (the lesson from v8.4.0's own release, where the same step was skipped and had to run after merge) — found and fixed two real bugs before the cut: a mid-sequence slug collision could leave the document note and every chunk written before it permanently orphaned on disk while the call still reported failure, and an HTML sniff that only recognized a full-document wrapper let a bare fragment slip through as plain text, leaving raw markup in a saved note. Both fixed in the same PR, with new regression tests. A third finding — that writing straight to permanent memory here sits in tension with the design's own staged/triage trust model — is a design-level question, not a code defect; it's logged for an operator ruling before capture part 3 (the ingest sweep, which would automate the fetch) is planned, deliberately left open rather than silently resolved either direction.

### Added

- **`/memory ingest <url|file>`** (`harness/skills/memory/scripts/ingest.py`, [#331](https://github.com/alexherrero/agentm/pull/331)) — fetches a URL (stdlib `urllib`, no new HTTP dependency) or reads a local file, extracts a title and plain text (HTML is tag-stripped; plain text/markdown passes through unmodified), and writes a full-document note plus `chunk_text()`-derived chunk notes, all `source_url`/`source_fetched`-stamped and tagged by topic.
- **Two local test fixtures** (`scripts/fixtures/ingest/`, [#331](https://github.com/alexherrero/agentm/pull/331)) — a markdown article and an HTML document, both exercised with no live-network dependency in CI.

### Fixed

- **A mid-sequence write failure could orphan permanent-memory notes** (`ingest.py`, [#331](https://github.com/alexherrero/agentm/pull/331)) — no pre-flight check and no rollback across the document-plus-chunks write sequence meant a slug collision partway through left earlier writes permanently on disk while reporting failure. Now pre-checks every target slug is free before writing anything, and rolls back whatever a call itself wrote if a later step still fails. Caught by a pre-merge `/review`, never shipped in a tagged version.
- **An HTML-fragment sniff false negative left raw markup in saved notes** (`ingest.py`, [#331](https://github.com/alexherrero/agentm/pull/331)) — the HTML detector only recognized a full-document wrapper (`<html>`/`<body>`/`<title>`); a bare fragment fell through to the plain-text path unmodified. Now falls back to detecting any real matching open/close tag pair, verified not to false-positive on this vault's own `<placeholder>` documentation convention.

### Internal

- `wiki/designs/agentm-capture.md`'s Document History gains part 2's completion entry; `governs:` extended with `ingest.py`. Parts 1 and 2 are now shipped; part 3 (forwarded links + the phone path) remains open.
- 17 new tests land across `scripts/test_ingest.py` (13 for the feature, 4 more from the pre-merge review pass).

## [v8.4.0] — 2026-07-18 — Minor: a second front door into memory (FRIDAY ladder feature 2 of 7)

**MINOR.** The second shipped feature of the FRIDAY arc's agentm lane: `wiki/designs/agentm-capture.md`'s first of three parts, "the inbox front door." Until now `memory_append` was the only way to write into the vault, and it wrote straight to permanent memory — no staging, no review. This release adds `memory_capture`, a second MCP tool (plus a `/memory capture` CLI verb) that stages a thought, link, or idea into `personal/_inbox/` instead, carrying its transport, timestamp, device, kind, tags, and any operator-typed instructions, without ever touching permanent memory directly. `memory_append` is untouched — both tools coexist, and their docstrings now point at each other so an agent knows which door to use. See [#328](https://github.com/alexherrero/agentm/pull/328).

A retroactive adversarial review — the same release-gate step that caught the STARTTLS vulnerability in v8.3.0 — caught a real data-loss bug in the new writer before this cut: two concurrent captures colliding on the same slug could silently overwrite one another, with no error surfaced to either caller. Fixed same-day in [#329](https://github.com/alexherrero/agentm/pull/329) by serializing the write under the vault's existing mutex, matching `memory_append`'s own convention. A second review finding — that `memory_capture`'s `instructions` field has no code-level check on who supplied it, only that it's never parsed out of the note's own content — isn't a shipped risk yet, since nothing reads and acts on `instructions:` autonomously until capture parts 2/3 land; it's logged as a design input for that later work rather than blocking this one.

### Added

- **`memory_capture` MCP tool** (`scripts/memory_mcp_tools.py`, [#328](https://github.com/alexherrero/agentm/pull/328)) — the vault's fourth MCP tool. Stages a candidate into `personal/_inbox/` unconditionally; never chooses its own destination the way `memory_append` does.
- **`/memory capture` CLI verb** (`harness/skills/memory/scripts/capture.py`, [#328](https://github.com/alexherrero/agentm/pull/328)) — the same writer, callable directly; new `SKILL.md` section documents invocation, flags, and failure modes.
- **`source_url` / `source_fetched` frontmatter fields** (`harness/skills/memory/scripts/save.py`, [#328](https://github.com/alexherrero/agentm/pull/328)) — optional provenance fields shared across the schema, ready for the future ingest sweep to mark a captured link.
- **The capture-time `instructions` invariant, mechanically tested, not just documented** ([#328](https://github.com/alexherrero/agentm/pull/328)) — an adversarial test confirms `instructions` can never be derived from a note's `content`, the F1-REAUDIT-named "E17 single-audited-bridge" guard.

### Fixed

- **A TOCTOU data-loss race in the new inbox writer** (`capture.py`, [#329](https://github.com/alexherrero/agentm/pull/329)) — `capture()` resolved its write target with a plain existence check, then wrote with no lock held across that window; two concurrent callers colliding on the same slug could have the second silently overwrite the first, with both reporting success. Now serialized under `vault_lock.vault_mutex`, matching `memory_append`'s own write path; `LockTimeout` surfaces as an explicit failure instead of propagating uncaught. Caught by a retroactive `/review` before this release cut — never shipped in a tagged version.

### Internal

- `wiki/designs/agentm-capture.md` published (status stays `final`, not `launched`, until all three capture parts ship); a stale "three snake_case tools" reference in `agentm-memory-system.md` corrected to four.
- The `_load_toolkit()` dynamic-import helper now registers its module in `sys.modules` before `exec_module()` — a real, general bug found while wiring `memory_capture` in (harmless for existing toolkit scripts, but broke a frozen dataclass's self-referential lookup); benefits any future toolkit module using dataclasses.
- 40+ new tests land across this window: 9 for the new frontmatter fields, 12 for `capture()` (including the original and the follow-up concurrency cases), 6 for the MCP tool, plus updated tool-count assertions.

## [v8.3.0] — 2026-07-18 — Minor: reports reach you now (FRIDAY ladder feature 1 of 7)

**MINOR.** The first shipped feature of the FRIDAY arc's agentm lane: `wiki/designs/agentm-autonomy.md`'s Delivery subsection named three channels for getting the observability digest in front of you, and the SessionStart line was the only one built. This release ships the other two — an opt-in once-daily on-device macOS notification, and an opt-in once-daily digest email over a first-party SMTP relay, authenticated and TLS-negotiated so a real transactional-email service (Resend and similar) works alongside a bare local relay. Absent opt-in, both channels stay silent no-ops; no third-party push, ever, only your own device or your own configured relay. Both channels were dogfooded live during the build: the notification confirmed firing, and the email required a real mid-session fix (Resend needs SMTP auth, not bare SMTP) plus two genuine domain-verification failures before a confirmed delivery — see [#325](https://github.com/alexherrero/agentm/pull/325). A retroactive adversarial review caught a real STARTTLS-downgrade vulnerability in that same email channel before this release cut — an active network attacker stripping STARTTLS from the EHLO response could have captured the operator's relay credential in cleartext — fixed same-day in [#326](https://github.com/alexherrero/agentm/pull/326), alongside password masking in the config CLI's output and tightened permissions on the config file now that it can hold a live credential. Three other, unrelated fixes landed on `main` in the same window: a `/console` vault-path resolution gap outside agentm dev checkouts ([#323](https://github.com/alexherrero/agentm/pull/323)), the retirement of an already-invisible digest-ladder deadman superseded by v8.2.0's visible replacement ([#322](https://github.com/alexherrero/agentm/pull/322)), and a Completed-Features entry for crickets' `/open` verb (crickets v3.32.0).

### Added

- **On-device notification channel** (`scripts/health/session_notify.py`, [#325](https://github.com/alexherrero/agentm/pull/325)) — a once-daily native macOS notification carrying the same digest headline the SessionStart line shows, gated on `agentm_config.py --notify-enabled true`. Reuses `session_brief.py`'s digest reader rather than forking a second parser; calendar-day anti-fatigue distinct from the SessionStart line's hours-based cooldown.
- **Digest email channel** (`scripts/health/session_email.py`, [#325](https://github.com/alexherrero/agentm/pull/325)) — a once-daily email over a configured SMTP relay, requiring both `--email-to` and `--email-smtp-url` (an optional `--email-from` for relays that need a domain-verified sender distinct from the auth username). Supports authenticated, TLS relays (implicit TLS on port 465, opportunistic STARTTLS otherwise) as well as bare local relays.
- **Runner job manifests for both channels** (`templates/jobs/observability-notify-daily.yaml`, `templates/jobs/observability-email-daily.yaml`, [#325](https://github.com/alexherrero/agentm/pull/325)) — copy either into the gitignored `.harness/jobs/` to have the local runner fire it daily; the opt-in config gate is the safety gate, so both ship `dry_run: false`.
- **Two new how-to pages** — [Enable on-device notifications](https://github.com/alexherrero/agentm/wiki/Enable-On-Device-Notifications) and [Enable email digest delivery](https://github.com/alexherrero/agentm/wiki/Enable-Email-Digest-Delivery).

### Fixed

- **A STARTTLS-downgrade credential leak in the email channel** (`session_email.py`, [#326](https://github.com/alexherrero/agentm/pull/326)) — a failed STARTTLS negotiation (including an attacker-stripped one) fell through to a plaintext `login()` call. Now refuses to send rather than downgrade auth to an unencrypted channel, for any STARTTLS failure, not just the "unsupported" case.
- **`/console` couldn't resolve the vault path outside an agentm dev checkout** ([#323](https://github.com/alexherrero/agentm/pull/323)) — `resolve_vault_path()` only tried the `.agentm-config.json` fallback after finding a dev checkout; mirrored as the final fallback tier so `/console` works from any repo.

### Changed

- **The config CLI (`agentm_config.py`) masks credential-bearing output** ([#326](https://github.com/alexherrero/agentm/pull/326)) — `--email-smtp-url`'s confirmation echo and `--list`'s dump now redact the embedded password; `--get` still returns the real value (a deliberate single-field fetch). `.agentm-config.json` now writes with `0600` permissions unconditionally.

### Internal

- **The invisible `digest_stale_days` deadman is retired** (`orchestration_briefing.py`, [#322](https://github.com/alexherrero/agentm/pull/322)) — v8.2.0's `session_brief.py` on the visible `harness-context-session-start` hook is now the single surface for the deadman; the redundant, never-seen duplicate on the memory pending-briefing is gone.
- 45 new tests land across this window: 15 for the config CLI's new opt-in keys, 20 each for the notification and email channels, 7 for the STARTTLS fix + output masking + file permissions.

## [v8.2.0] — 2026-07-17 — Minor: the observability digest ladder gets fixed, then made visible

**MINOR.** This release closes out a story a design amendment opened earlier the same day: the digest ladder had been silently discovering zero jobs from its own background scheduler since the runner was first built, and even once a digest generates, nobody had a reliable way to see it. Both halves are fixed together, diagnosed independently by two sessions running in parallel and composed cleanly: [#320](https://github.com/alexherrero/agentm/pull/320) traces and fixes the runner-side root cause (plus two more real bugs two independent adversarial reviewers caught before merge), and [#321](https://github.com/alexherrero/agentm/pull/321) fixes the delivery-visibility side the design's own re-audit trigger predicted would need attention. A third, unrelated fix ([#318](https://github.com/alexherrero/agentm/pull/318)) rounds out the window: `Ideas.md`'s default path assumed the wrong storage layout for anyone on Drive-synced vault storage.

### Added

- **`/console` gains a "Runner jobs" section, and SessionStart gets a digest-stall deadman line** (`52b82af`, #320) — a job that's been silently re-anchored past its lookback window without actually running now reads differently from a real completion, in both places a human or a session would look.
- **A real, visible session-start line for the digest ladder** (`29d3552`, #321) — `scripts/health/session_brief.py` reads the digest ladder's delivered artifacts and emits one line from the already-visible `harness-context-session-start` hook, instead of being buried in a multi-KB always-load dump nobody reads. Honest-quiet when the ladder never ran; an anti-fatigue cooldown means `/clear` or a same-window resume doesn't repeat it.
- **`wiki/reference/Known-Issues.md`** — a new reference page for durable, easy-to-reintroduce gotchas, opened with the launchd-`cd`-breaks-CWD-relative-defaults lesson this release's own bug left behind.

### Fixed

- **The observability digest ladder had never once run from its actual background scheduler** (`52b82af`, #319/#320) — `agentm-runner.sh` `cd`s into `scripts/` for a sibling import, but `runner.cli`'s job-manifest path defaults are CWD-relative; every launchd-triggered cycle since the runner was first built (2026-07-05) silently discovered zero jobs, exit 0, no error. Not a regression from #316/#317 — it predated them by 10 days. Live-verifying the fix surfaced a second bug (no `MEMORY_VAULT_PATH` from the launchd plist, so a job could silently write into the repo checkout instead of the vault), which two independent adversarial reviewers then traced one layer deeper to the actual root cause inside `inbox_digest.py` itself. Confirmed working end-to-end on a real machine, not only in tests: a genuine digest note landed in the vault for the first time since 2026-07-13.
- **`Ideas.md`'s default path assumed the wrong storage layout** (`8db5797`, #318) — `ideas_surface.py`/`ideas_promote.py` defaulted to `~/Obsidian/Ideas.md`, but the real ledger lives as a sibling of the vault directory itself on Drive-synced storage. Now derived from `$MEMORY_VAULT_PATH`'s parent; an unresolvable vault raises instead of silently falling back to a wrong literal.

### Internal

- `wiki/designs/agentm-runner.md`'s As-built note corrected — it had called the host-trigger wiring "fully wired" on a verification pass that only ever proved the trigger fires, not that a fired cycle finds any jobs.
- 28 new regression tests land with #320 (`test_runner.py`, `test_console.py`, `test_orchestration_briefing.py`, `test_inbox_digest.py`) and 31 more with #321 (`test_session_brief.py`) — every one confirmed failing before its fix, passing after.

## [v8.1.0] — 2026-07-16 — Minor: the overnight loop stops grading its own homework

**MINOR.** This release cuts the work that piled up on `main` during the V8 proving window (`PROVING-REPORT.md` residual 5) — a routine cadence cut, not a new arc. The headline is proving-ledger item 19's payload: `n1_run.py`'s unattended overnight run used to decide "done" by its own say-so; `goal_contract.decide()` now makes that call instead, and the run can never self-certify. Getting an unattended dispatch far enough to prove that also surfaced and fixed three real bugs along the way (wrong dispatch `cwd`, a permission wall with no human present to click through it, and a second permission wall one step later at the final `gh pr merge`) — the full retest narrative, including the wall each fix uncovered, is in `PROVING-LEDGER.md` item 19. Alongside it: the health scorecard moves off a nightly commit-back workflow entirely, a scoped permission allowlist unblocks unattended fleet dispatch, and every `wiki/reference/` page not already rewritten this arc got a cross-model plain-English pass (pairs with [crickets v3.29.0](https://github.com/alexherrero/crickets/releases/tag/v3.29.0)).

### Added

- **Doctor detects the unattended merge-on-green permission gap** (`fdad4b5`, #314) — the retest that proved goal-contract wiring got an unattended dispatch all the way to the terminal `gh pr merge`, then stalled: a global permission-config entry blocks that command with no human present to click through the prompt. `machinery_doctor.py` gains `check_unattended_merge_gate`, which warns (with a copy-pasteable remedy) whenever `n1-overnight` is registered and that command would block — detection only, per doctor's own "reports gaps, never mutates state" contract. A new opt-in `scripts/enable-unattended-merge.sh` does the fix for anyone without the operator's own dotfiles provisioning.
- **Health scorecard moves off the nightly commit-back workflow** (`a8d022b`, #308) — `health_score.py` now appends to a vault-resolved history ledger and renders `~/.cache/agentm/telemetry/scorecard.html` locally (via the `health-pass` runner job), instead of a CI job opening and merging its own PR every night. CI still runs both check tiers as the clean-runner regression signal and uploads the scorecard as a build artifact, but no longer writes back to the repo. `Health-Scorecard.md` is now a static explainer; `/console` and the vault's own `Home.md` link the live local render.
- **Scoped permission allowlist for unattended N1 fleet dispatch** (`52d94b2`, #311) — found live during the same proving retest: a `claude --bg` session with no human present blocks forever on its first tool-permission prompt. Covers exactly what a fleet-dispatched work item needs (file edits, `git`/`gh`/`python3`, standard read-only shell tools) — not a blanket bypass; anything outside that list stays gated by the normal ask/deny behavior.
- **Morning Brief gets a real home + self-cleaning batches** (`73baf0f`, #303) — digest and window-park notes move from `personal/_inbox/` (where auto-triage was silently expiring them within hours of being written) to a dedicated `_briefs/` home neither inbox triage nor dreaming's staging walk ever touches. A resolved dream batch's staging directory now self-deletes once its 14-day revert window lapses, independent of the revert log itself, so undo capability survives cleanup.

### Changed

- **`n1_run`'s overnight loop can never self-certify done** (`9170bda`, #313 — proving-ledger item 19). `goal_contract.decide()` had no caller outside its own test since it was built; `n1_run.run_n1_sequence()` now consults it for the run's own done determination — a done-check is fingerprinted before dispatch and re-checked at decide time, `gates_green` comes from real dispatch exit codes, and `cold_review_confirmed` must be passed in explicitly rather than assumed. `--done-check`/`--cold-review-confirmed` CLI flags make this reachable from an unattended overnight invocation.
- **Every `wiki/reference/` page not already rewritten this arc gets a cross-model plain-English pass** (`6b0c114`, #315; pairs with crickets #199) — scale-up of an operator-approved pilot: each page ran through a real cross-model call (`agy`, Gemini 3.1 Pro) for a style-only rewrite, mechanically truth-guarded against the pre-rewrite text (every command, flag, path, count, date, and version number diffed and confirmed unchanged). A handful of pages that the rewrite couldn't cleanly reproduce without drift were left on their original text rather than shipped wrong.

### Fixed

- **Scheduled-job runner no longer silently swallows a job's real failure** (`756bd53` + `f3fd62a`, #316 + #317). A launchd-invoked runner process gets no `LANG`/`LC_ALL`, so Python's own startup locale coercion corrupts macOS system bash's handling of non-ASCII output next to a shell variable — this raised an uncaught decode error inside the runner, reported only as an opaque `exit_code=-1` with no diagnostic. #316 stopped the silent failure but shipped the wrong fix (`en_US.UTF-8`), which turned out to reproduce the identical corruption under the real failure shape rather than avoid it — caught only because someone ran the actual `health-pass` job by hand afterward. #317 corrects it (`LC_ALL=C`, confirmed against the real failure shape, not a simplified stand-in) and rewrites the regression test to actually prove it.
- **`n1_run` fleet dispatch lands at the project root, not `scripts/`** (`5e4c8ed` + `f1bc8ac`, #309 + #310) — a work item with no `cwd` of its own fell through to wherever the runner process happened to be running from; both real overnight work items dispatched to the wrong directory before this was caught and fixed.
- **The 17 reference pages the first truth-audit pass hadn't independently re-checked** (`5b4bca2`, #312; crickets #198) — every remaining `wiki/reference/` page's checkable claims verified mechanically against live source; 12 of 17 had real drift, each fixed with the live-source citation that corrected it.
- **Publish-time frontmatter/asset-link stripping** (`76a159a`, #304) — the wiki-sync publish transform now strips YAML frontmatter and rewrites tree-relative asset links to wiki-raw URLs consistently.

### Internal

- Three fixes to the nightly scorecard's CI dispatch/merge reliability (#297, #299, #301) are superseded by this release's own scorecard localization (#308) — the workflow they were patching no longer exists.
- Doc fixes: stale CONS-1 gate names in `AGENTS.md` (#307), the reference tree reconciled against the live post-V5-3 kernel (#306), a top-note length gate + a sweep of bloated design notes (#305), the project-archival lifecycle convention documented (#300), docs-drift's dry-run-to-live promotion threshold named (#298), the app-vault/machine-vault boundary documented in the Obsidian how-to (#296).
- crickets' `testing-strategy` skill gains an explicit Prove-It Pattern sub-rule prompted directly by the #316/#317 case above — a regression test that only ever passes was never proven to test anything (crickets #200).

## [v8.0.0] — 2026-07-12 — Major: the Autonomy era is declared complete

**MAJOR.** This release declares the V8 / Autonomy era complete: the observability ledger + console, the thin control plane on host Agent View, and the board-tracking-model decision — all shipped already, in v5.14.0, and proven once with a real overnight acceptance run ($0.4607 spend, matched against the raw event log). What's different this time is the sequencing, by explicit operator decision (2026-07-11): this declaration precedes a second, deeper proving report rather than waiting on it. The standard sequencing — code ships, then a real-use proving window runs, then the version declares the era complete once that proof holds — is what governed v7.0.0's own hold on this exact version bump two days ago. This release inverts the order: the operator judged the code, and the first acceptance run, sufficient to declare now, with the Consolidation arc's proving window (dreaming cycles, an overnight N1 run, the digest cadence, a week of daily `/console` use) continuing in parallel and reporting **post-release**, against the same rubric and health families the Day-7 gate would have used. This is a versioning-doctrine call, not a claim that the proof already landed — the report follows, as a published document, not a version gate.

Alongside the declaration, this release carries a full batch of follow-up work from the same Consolidation arc — six PRs (#289–#294), plus everything they surfaced along the way. v9 still opens whenever FRIDAY ships; that hasn't moved.

### Added

- **The long-promised `_inbox/` bulk-review pass** (`a688db3`, #292) — `/memory inbox --bulk-review` (`harness/skills/memory/scripts/inbox_triage.py`). A bulk-review command was named as required follow-up as far back as the original MemoryVault design docs and never built; `personal/_inbox/` had grown to 1,565 notes (55% of the whole vault), of which only 2 had ever transitioned out of `status: inbox`. The new pass proposes promote (reinforced entries graduate to a canonical curated note), merge (near-duplicates, reusing dreaming's own similarity stage), or expire (stale, archived in place, never deleted) for every still-untriaged entry, staged through dreaming's existing confirm/revert-log machinery unmodified. It shipped confirm-gated for its one-time first run over the pre-existing backlog; the operator personally reviewed and confirmed that entire run — 635 proposals across 1,565 entries, zero errors — and directed that confirm-gating retire going forward (see Changed, #293).
- **Machinery-integrity doctor check** (`bf9f650`, #291) — `scripts/machinery_doctor.py` answers "is this repo's own dev-loop machinery — its hooks, its scheduled jobs, its cross-repo bridges — actually wired on this machine right now," closing the exact class of gap that let the session-cost-capture hook and crickets' cross-review Gemini fallback go unnoticed for weeks. Wired into `/doctor` as a new structural check.
- **Vault-lint on a schedule** (`bf9f650`, #291) — `templates/jobs/vault-lint.yaml` registers `vault_lint.py`'s existing audit mode as a weekly runner job, dry-run-first like every sibling job template (corrected to match that pattern in `810cc2b`, #294, after an initial live-by-default departure was caught in review).
- **Console composition** (`bf9f650`, #291) — `/console` grows a machinery summary line, a live vault-doctor section, a vault-lint freshness line, the nightly health-scorecard's last-run age, a dreaming auto-expire line, and an always-printed rich-view (HTML) link at the end of every terminal run.

### Changed

- **Dreaming's expire (compression) action applies automatically; promote (dedup) and link (contradiction-triage) stay confirm-gated** (`849ea98`, #290) — an explicit, narrow operator ruling, not a general autonomy expansion: compression retires notes via a relationship the vault already declared (a `supersedes:` chain), never a freshly-inferred one, and every mutation still runs through the same revertible journal a manual confirm uses. Standing cadence set to weekly with a 25-note batch cap, replacing the proving window's temporary alternate-day/100-note artifact.
- **Inbox triage's confirm-gate retires: every disposition now auto-applies** (`7cfaa90`, #293) — after personally confirming the full first-run backlog with zero errors, the operator ruled confirm-gating unnecessary going forward. Promote, merge, and expire all auto-apply by default now, regardless of an entry's age; the manual `--confirm`/`--reject`/`--list` CLI paths and a `--no-auto-apply` opt-out remain available for anyone who wants to inspect something by hand.
- **README/wiki Home lead and the explanation landing page say what AgentM does in plain terms** (`fe4c7e2`, #289) — adopts the plainer, teaching-grade explanation of what this project is and does, in place of more abstract prior phrasing.

### Fixed

- **`vault-lint.yaml` corrected to ship dry-run-first** (`810cc2b`, #294) — its first registration shipped live (`dry_run: false`) by a unilateral judgment call that departed from the dry-run-first-then-supervised-promotion pattern every other scheduled job in this arc followed; caught in review and corrected.

Pairs with [crickets v3.28.0](https://github.com/alexherrero/crickets/releases/tag/v3.28.0), the companion release for the crickets-side half of this same follow-up window.

## [v7.0.0] — 2026-07-10 — Major: the version catches up — this repo contains the finished V6 and V7 eras

**MAJOR.** This release does not ship one new feature — it corrects a version number that had fallen years behind the work. Per the Consolidation arc's versioning-repair ruling (Ruling 4 of the `CONSOLIDATION-VERDICT.md`, ratified 2026-07-10), this repo contains the finished V6 era (the memory engine: retrieval, the knowledge graph, dreaming, the experience pipeline) and the finished V7 era (self-maintenance: the scheduled-job substrate, dream mode, auto-maintenance) — both complete, but shipped disguised inside a run of v5.x tags because the harness's own release cadence never tracked the roadmap's own era numbering. From this release forward, agentm's major version number equals the roadmap era it has completed. **v8.0.0 (the Autonomy era) is deliberately not cut here** — its code shipped already, in v5.14.0, but the operator's own standard is that the version is earned by proven adoption, not by code merely existing, and that proof is the job of this arc's still-open proving window; v8.0.0 cuts at arc exit if that proof holds. v9 opens whenever FRIDAY ships. Alongside the version correction, this release carries everything merged since v5.14.0: two pre-arc items (#270, #274) and three of the Consolidation arc's own Wave 1/2 lanes plus one follow-up fix (#279, #280, #281, #282) — all listed below.

### The roadmap-era ↔ release-tag decoder

This mapping reflects the roadmap-era reconciliation completed during this same Consolidation arc's versioning-repair pass. A full combined-timeline rebuild of `wiki/reference/Completed-Features.md` (Ruling 5) publishes the equivalent decoder as its own page — see that page for the definitive, ongoing version once it lands.

| Roadmap era | What shipped | Tag(s) it shipped inside |
|---|---|---|
| **V6** — "Memory that maintains itself" (core) | Typed-edge knowledge graph, RRF hybrid retrieval, paragraph-aware chunking, time-weighted decay, episodic→semantic consolidation | [v5.14.0](https://github.com/alexherrero/agentm/releases/tag/v5.14.0) (AG Wave E) |
| **V6-11** | Extended `entry_meta` + hybrid `--filter` recall path | [v5.12.0](https://github.com/alexherrero/agentm/releases/tag/v5.12.0) (AG Wave B leader 3/5) |
| **V6-15 / V6-18** | Typed-object schema registry + browse-first MOC generator | **This release** — PR #274 was previously unreleased; v7.0.0 is its first tag |
| **V7** — scheduled-sidecar framework | The AG Wave-B runner (job manifest, due-decision cycle, dry-run-until-promoted, throttle-pause-stop watchdog) | [v5.12.0](https://github.com/alexherrero/agentm/releases/tag/v5.12.0) |
| **V7** — dream mode + the revert-log | The dreaming arc (revert-log primitive, `/dream`, confirm/expire cycle, scheduled job) | [v5.14.0](https://github.com/alexherrero/agentm/releases/tag/v5.14.0) |
| **V7** — the external-scan | The forward-learning coda (approved-source pipeline, crystallization) | [v5.14.0](https://github.com/alexherrero/agentm/releases/tag/v5.14.0) |
| **V7** — auto-maintenance / security vuln-watch sidecar | crickets' maintenance primitives + the Planner (TPM) persona / `cve-security-patch` | crickets-side — no agentm tag |
| **V8 / Autonomy** (code shipped, era not yet declared complete) | Observability ledger + console, control plane, board-tracking-model decision | [v5.14.0](https://github.com/alexherrero/agentm/releases/tag/v5.14.0) — **v8.0.0 waits for the proving window**, per the ladder |

### Added

- **V6-15 / V6-18 — typed-object schema registry + browse-first MOC generator** (`395fc17`, `cd5bee4`, `904a24c`, #274). A kind-taxonomy audit + schema registry (`kind_registry.py`, 13 tests), a check-only frontmatter validator (`frontmatter_validator.py`, 13 tests) that excludes the vault's internal state directories, and a browse-first MOC generator with a `Home.md` "Browse by kind" backlink section.
- **CONS-7 — the Console v1** (`6e3ed4a`, #280). A new `/console` skill (`harness/skills/console/`) composing five existing, already-shipped observability surfaces — the health index, queue-status-lite, the board-drift detector, the spend rollup, and memory activity — behind one terminal-first report, plus an `--html` mode. Builds nothing new underneath; finishes wiring that was already designed but never turned on.

### Changed

- **CONS-1 — agentm slim** (`a3d3f9f`, #279). `bash scripts/check-all.sh` goes from 38 named local gates to 33 without weakening any gate's protection: five vendored-parity gates merge into one parametrized `check-vendored-parity.sh`, three one-way import-direction checks merge into one, and seven confirmed-dead scripts are deleted (`list-plans.sh`/`.ps1`, `memory_mcp_probe.py`, `rename-vault-personal-projects.{sh,ps1}`, `rename-vault-root.sh`, `migrate-adr.py`) along with their companion tests.
- **CONS-3 — agentm prose restoration** (`c1c7613`, #281). `check-slop.py` now blocks at warning-tier and above in `check-all.sh` (previously report-only), wired with `--wiki-root wiki` so the per-repo overlay hook resolves. The surviving `load-bearing`/`first-class` term-of-art usage gets a documented carve-out in the existing rule-pack overlay rather than a false positive.

### Fixed

- **Retire-invariant guard tests ignore stale worktree checkouts** (`d692870`, #270). The three regression tests guarding against retired code reappearing now enumerate the tree via `git ls-files` instead of a hardcoded exclusion list, so a stale `.claude/worktrees/` checkout left behind after a merge — routine under the worktree-native flow — can no longer false-fail the full gate battery by matching the guard's own retired-path text in its docstring.
- **`orchestration_briefing.py` vault-path mismatch for inbox/incubator counters** (`7f85605`, #282). `count_inbox()` was reading `<vault>/_inbox` instead of the real `<vault>/personal/_inbox`; `count_incubator_pending()` had the opposite-direction mismatch, reading `personal/_idea-incubator` instead of the real root-level `_idea-incubator`. Both silently undercounted in production, so the SessionStart pending-state briefing undercounted these signals. Corrected, with negative-direction regression tests added.

## [v5.14.0] — 2026-07-09 — Minor: Autonomy arc lands — observability ledger + console + control plane

**MINOR.** The Autonomy arc (recast V8) ships end to end: a device-local telemetry ledger with a scheduled runner aggregator, a static observability console (dashboard, digest ladder, window-park artifact, morning report), and a control plane on top (substrate decision, dispatch, board+handoff wiring, launch-time grade statement) closed out by a real N1 acceptance run. Alongside it, AG Wave E closes out — the V6 retrieval engine (typed-edge graph, RRF hybrid retrieval, chunking, time-weighted decay, consolidation), the dreaming arc, and the experience pipeline all land — and an AA5 consolidation pass reconciles personas/opinions to as-built, lights the efficiency health-axis, and re-measures the V6 retrieval stack with the vector stream actually live, honestly reversing a previously-shipped baseline number. Pairs with [crickets v3.26.0](https://github.com/alexherrero/crickets/releases/tag/v3.26.0), which ships the crickets half of the observability ledger and the board tracking-model decision.

### Added

- **Observability ledger** (`da23e7e`, #249; crickets #174) — a device-local spend/run event log folded on a schedule into a SQLite rollup by plan/task/model/window (`scripts/runner/aggregator.py`).
- **Observability console** (`7963a7c`, #250) — a static dashboard, a digest ladder into the vault `_inbox/`, a window-park artifact for a mid-run rate-limit stop, and a morning report naming what a run did, spent, and why it ended.
- **Observability residue trio** (`ec2ebe5`, #258) — attribution tags on ledger events, `morning_report.py --out` persistence, and digest dogfood.
- **Autonomy control plane** (`8f5eb9e`, `7d0c808`, #251/#252) — `scripts/control_plane/`: `dispatch.py`, `board_sync.py`, `grade.py`, `handoff.py`, `n1_run.py`. Resolves the fleet-substrate decision (Agent View, not Agent Teams, re-verified live against Claude Code 2.1.193) and runs a real N1 acceptance demo (two live Agent View background sessions, $0.4607 spend, matched against the raw event log).
- **AG Wave E — V6 retrieval engine** (#247) — deterministic typed-edge knowledge graph (`graph.py`), RRF hybrid retrieval replacing the old weighted-sum merge, paragraph-aware chunking + time-weighted decay scoring, and episodic-to-semantic consolidation (`consolidate.py`).
- **AG Wave E — dreaming arc** (#244) — a revert-log primitive, a thin `/dream` pass, a confirm/expire cycle, and a scheduled job wiring it onto the runner.
- **AG Wave E — experience pipeline** (#246) — forward-learning's approved-source screen, crystallization, and the accumulate-loop spec.
- **AG Wave E — scheduled surfaces** (#243) — the runner substrate (job manifest, due-decision cycle, dry-run-until-promoted, throttle-pause-stop watchdog) the above jobs register against, plus the goal contract's anti-gaming Decide-step guard.
- **feat(personas): workflow-step persona resolver** (#240) — the four new manifests' `triggers:` now carry the intended workflow-step names.

### Changed

- **Board tracking model decided** (#254; crickets #175) — `board_sync.py` repurposes the board's `Track` field for dispatch tier rather than adding a by-agent axis, since no agent-identity concept exists in the dispatch substrate to track by.
- **Vector-inclusive re-measurement of the V6 retrieval stack** (#265) reverses the previously-shipped vector-less baseline — the eval sandbox couldn't load `sqlite-vec` at all before (a stock-Python limitation, not a `sqlite-vec` problem); re-running the pinned eval with the vector stream actually live is a genuine, honest regression against this project's own merge gate (`accuracy_regressed=True`), recorded in [agentm-memory-system.md](wiki/designs/agentm-memory-system.md)'s amendment log rather than smoothed over.
- **Efficiency health-axis lit + dark-check registry cleaned** (#257).
- **Silent-dark family of checks closed out** — verification honesty plus docs/voice health (#264).
- **Personas + opinion-registry reconciled to as-built** (G12 AG close-out sweep) — all 11 roster manifests confirmed shipped.

### Internal

- **fix: runner budget gate fails closed + scorecard never fabricates a bare-install score** (#256).
- **fix(scripts): resolve crickets sibling checkout worktree-aware** (#245); **route `docs_drift_job`'s crickets-sibling lookup through `sibling_repo_root`** (#248); **add `agentm/autonomy` to `check-governs-index`'s area taxonomy**.
- **health(nightly): extend cold-install job with B3's two acceptance criteria** (#255); append the G12 Lane-2 close-out scorecard run (Health Index 100.0/100).
- **Two stale merged-PR worktrees cleaned up** (`v6-c8-vector-remeasure`, `efficiency-health-axis`) — the same `check-all.sh` false-positive class flagged as a known follow-up in v5.12.0's entry below (`test_diataxis_author_retired.py`'s file-walker doesn't exclude nested `.claude/worktrees/` checkouts); still not root-fixed, tracked as a follow-up.

## [v5.13.0] — 2026-07-06 — Minor: AG Wave D persona roster — 9 new manifests, activation-axes retrofit, content-refresh's first consumer

**MINOR.** The persona roster from `agentm-personas.md` goes from 2 authored manifests to 11: the four activation axes (`tier:`/`opinions:`/`modes:`/`triggers:`) are retrofitted onto `brain` and `team-coordinator`, and the 9 remaining designed-only rows (Architect, Designer, Tech-Lead, Engineer, Reviewer, Operator, Troubleshooter/SRE, Researcher, Maintainer) are authored for the first time. A fresh-session re-audit confirms agent-def `effort:` frontmatter is a real, currently-documented dispatch-time binding — closing the P12 Task 2b open question. `content-refresh` (already shipped in crickets) gets its first named consumer: a re-pin entrypoint for the model-effort-routing chart's pinned model-id strings.

### Added

- **9 new `kind: persona` manifests** (`personas/{architect,designer,tech-lead,engineer,reviewer,operator,troubleshooter,researcher,maintainer}.md`). Each carries the four activation axes matching the roster table in `agentm-personas.md` — `tier:` per its declared T0-T4 rung, `opinions:` mirroring its "Leans on" column (verified against real `opinions/*.md` names), `enhances:` mapping its "Composes" column to real crickets capability names (verified against each plugin's `group.yaml`), and `modes:` matching its declared launch-mode set exactly, including the Reviewer's single locked `sub-agent`-only mode for cold adversarial independence.
- **`scripts/model_effort_routing_refresh.py`** — the agentm-side re-pin entrypoint for `agentm-model-effort-routing.md`'s five pinned model-id strings, delegating into crickets' already-shipped `content_refresh.py` engine via the same sibling-checkout pattern `check-slop.py` already uses. Bypasses the not-yet-built weekly model-drift-detector scheduler, per design — this is the consumer contract only.

### Changed

- **`brain.md` and `team-coordinator.md` gain the four activation axes** (`tier:`/`opinions:`/`modes:`/`triggers:`) that `agentm-persona-activation.md:135` had named as the one still-open item from the Wave B build.
- **`agentm-model-effort-routing.md`'s stale doc-drift citation is corrected** — the design's "still name `claude-sonnet-4-6`" claim about three crickets agent-defs is now verified stale; all three already carry `model: claude-sonnet-5`. A new amendment-log entry records the fresh-session `effort:`-binding re-audit outcome (confirmed BINDS, per Claude Code's own current subagent-frontmatter documentation).

### Internal

- **`test_check_personas.py`** gains a real-manifest assertion that `brain`/`team-coordinator` carry non-vacuous activation axes (not just gate-shape-valid).
- **`test_persona_resolve.py`** gains a real-tree test adopting each of the 9 new personas through its own first-declared mode, plus a dedicated Reviewer cold-sub-agent-only assertion.
- **`test_model_effort_routing_refresh.py`** covers the mechanical re-pin path, the judgment-bound new-model surfacing path, a real-tree checklist/chart-citation sanity check, and the missing-sibling-checkout loud-failure path.
- **Workflow-step automatic-adoption (plan task 3) is deferred, not shipped.** `agentm-persona-activation.md`'s own locked design call states the phase-command prose itself is the source of truth for a workflow step (`triggers:` feeds only sub-agent routing, never a competing workflow-step selector) — the actual wiring is a crickets-side change to `/plan.md`/`/work.md`/`/review.md`/`/bugfix.md`, outside this release's repo scope. The four new manifests' `triggers:` already carry the intended workflow-step names (`plan-phase`, `work-phase`, `review-phase`, `bugfix-phase`) for whichever side picks this up next.

## [v5.12.0] — 2026-07-06 — Minor: AG Wave B lands — runner, opinions, memory metadata, persona activation, storage convergence

**MINOR.** All five Architecture-Governance Wave B leader features ship in this release: the AgentM runner core, the request-by-name Opinion registry, extended memory metadata with a hybrid `--filter` recall path, the persona-tier activation pipeline, and storage convergence routing entries and MCP through the storage seam. Alongside them, per-plan CI hardens with a nightly main-HEAD full-matrix backstop, a batch of Windows portability fixes surfaces bugs actual CI runs caught that local `check-all.sh` couldn't (fastmcp isn't installed locally), and the always-on persona's manifest file catches up to the name its designs have used since late June.

### Added

- **The AgentM runner core** (`scripts/runner/`, Wave B leader 1/5). Job manifest schema and loader, a one-cycle due-decision loop (schedule/lookback/gate), state markers with orphan-start crash recovery, dry-run-until-promoted safety, T2/T3 ownership-tier write routing through `vault_lock.py` as the vault's third writer, a daily-USD budget ceiling, and a throttle-pause-stop watchdog.
- **The Opinion registry** (Wave B leader 2/5). `opinion_resolver.py` + `agentm-opinion.sh` resolve a name to its coded base plus learned supplement (served/base-only/no-opinion/error, never raising), mirroring `governs_resolver.py`'s shape. Ships the nine-name catalog as thin stubs (`done`, `good`, `efficient`, `how-we-engineer`, `recoverable`, `private`, `ready`, `simple`, `worth-knowing`), each pointing at the artifact that already carries the standard. New gates `check-opinion-resolver-one-way` (no plugin imports) and `check-opinion-honesty` (no orphan persona `opinions:` references).
- **V6-11 — extended `entry_meta` + hybrid filter + failure-incident scrub** (Wave B leader 3/5). `vec_index.py` gains an additive `entry_meta` migration (kind/status/slug/project/created/tags/group_name/fingerprint) with indexes on kind/project/status; `recall.py` gains a `--filter` path (e.g. `tag=security AND project=sherwood`) that compiles to a SQL `WHERE` joined with the vector match, with the grep pass staying as the graceful fallback. `save.py` + new `privacy_scrub.py` mandatorily scrub failure-incident writes — self-contained agentm-native redaction (never a call into crickets code, which would invert the one-way capability bridge) — and refuse loudly rather than write unscrubbed if the scrubber is ever unimportable.
- **Persona-tier activation pipeline** (Wave B leader 4/5). `persona_resolve.py`'s `adopt(name, mode)` pipeline (select, gate, load, resolve bindings, compose); `persona_compile.py` + `install.sh` do the per-host launch compile — Claude Code gets an agent-def (`triggers` → description, `tier` → `model:`), Antigravity gets a `SKILL.md` wrap. Four new `check-personas.py` manifest-axis checks (`tier` in T0-T4, `modes` subset of `{sub-agent,interactive,loop,goal}`, `triggers` non-empty, `opinions` shape-only).
- **`fingerprint` as an optional frontmatter field** (#234). `save.py` now writes the key `vec_index.py` already parsed, closing the gap where the recall ladder's Layer-1 exact-match join key had no write path.
- **Nightly main-HEAD CI backstop** (#236). Since per-plan CI moved the full 3-OS matrix to `pull_request`-only, a push straight to `main` no longer triggers it on its own; a new `nightly-main.yml` (cron + `workflow_dispatch`) reruns the same battery a PR would against `main` HEAD, folding its own conclusion into the health scorecard. Advisory only — never a required check.

### Changed

- **Storage convergence (V5-14) routes entries and MCP through the storage seam** (Wave B leader 5/5). `save.py`, `evolve.py`, and `recall.py` now write through `DeviceLocalBackend`'s seam verbs instead of calling `vault_lock.atomic_write` or `os.walk` directly; `memory_mcp_tools.py`'s two remaining direct violations (`_find_by_idem_tag`'s raw `rglob`, `memory_forget`'s direct `atomic_write`) are fixed the same way. `storage_seam.py` + `storage_device_local.py` are vendored into the memory skill's scripts dir (mirroring the existing `vault_lock.py` vendoring convention), with a new `check-storage-seam-vendor-parity` gate keeping the two copies byte-identical.
- **CI gates the full 3-OS matrix on `pull_request`, not on push to `main`.** Push to `main` now runs only the light Linux syntax job; the nightly backstop above covers direct-to-main pushes. `tests-{linux,mac,windows}.yml` + `ci-all.yml` also gain `paths-ignore: [wiki/**, **/*.md]`, skipping the full matrix only when every changed file in a diff is docs/wiki — a diff mixing one code file with any number of doc files still runs it.
- **The always-on persona's manifest file is renamed `rememberer.md` → `brain.md`**, matching the "the brain" name its own designs (`persona-tier.md`, `agentm-persona-activation.md`, `agentm-personas.md`) have used since 2026-06-26. Frontmatter `name:`, test fixtures, and reference pages that named the old filename move with it; historical dated log entries are left untouched as frozen history.

### Internal

- **Windows portability fix batch (V5-14 follow-up).** Four real bugs surfaced by actually running CI (fastmcp isn't installed locally, which had been silently hiding some of this): a concurrent-`mkdir` race in `DeviceLocalBackend.__init__` where Windows can return `ERROR_ACCESS_DENIED` instead of `ERROR_ALREADY_EXISTS` under contention; two spots emitting backslash-separated IDs via `str(Path)` instead of `.as_posix()`; a test that invoked `bash` directly and could resolve to the WSL launcher on Windows runners; and a CRLF `write_text` fixture that silently broke `recall.py`'s frontmatter-boundary check, making a whole filter-test file return empty results.
- **`fix(tests)`: pin `TestClient`'s `Host` to `localhost` in MCP Origin-validation tests.** CI had been red since before this wave's work, unrelated to it — an unpinned `fastmcp` dependency default change meant Starlette's `TestClient` sent a `Host: testserver` header that fastmcp's DNS-rebinding check doesn't recognize as safe, 403ing every request regardless of `Origin`. Invisible locally because the whole suite gracefully skips when `fastmcp` isn't installed.
- **Gitleaks allowlist fix** (#237). The nightly backstop's full-history scan (unlike a PR-scoped diff scan) flagged `test_privacy_scrub.py`'s fake GitHub PAT fixture as a real secret; allowlisted the file by path, the same principle as the existing self-referential `.gitleaks.toml` entry.
- **Wiki-authorship passes** flipped the V6-11, V5-14, opinion-registry, persona-activation, and runner design docs from `[PENDING-IMPL]` to as-built, each reconciled against the actually-shipped code (e.g. `requires:` is validated at the gate only, not re-resolved through `capability_resolver.py` as one design's Dependencies section had implied).
- **Voice/vocabulary sweep** (PLAN-r3-voice-mechanism) thinned "load-bearing" hits and redundant antithesis phrasing across the living-design corpus; a new `check-slop.py` delegator hands off to crickets' anti-slop gate (`$CRICKETS_REPO_ROOT` override, else `../crickets`) rather than duplicating its rule pack, graceful-skipping when the sibling repo isn't checked out.
- A known, pre-existing local artifact: `check-all.sh` reports 35/36 when run from a checkout with a nested git worktree present (e.g. under `.claude/worktrees/`) — `test_diataxis_author_retired.py`'s file-walker doesn't exclude that gitignored path and self-matches on its own needle string. Confirmed absent from CI (fresh checkout, no nested worktree); tracked as a follow-up fix, not a release blocker.

## [v5.11.0] — 2026-07-01 — Minor: relicensing, ship-release retirement, the Architecture-Governance track lands

**MINOR.** AgentM relicenses from MIT to a medium-matched split — code under Apache-2.0, documentation and prompts under CC-BY-4.0, with a new `TRADEMARK.md` covering the "agentm" / "AgentM" name — and retires its local `ship-release` copy in favor of crickets' unified `releasing-conventions` skill (pairs with [crickets v3.23.0](https://github.com/alexherrero/crickets/releases/tag/v3.23.0)). The release also lands the agentm half of the Architecture-Governance track: thirteen new living designs (personas, opinions, memory-system, experience-and-dreaming, model-effort-routing, the runner, the goal contract, and more) lifted into `wiki/designs/`, all twenty historical ADRs folded into their governing designs' amendment logs via the new deterministic `migrate-adr.py`, and `wiki/decisions/` retired outright now that the wiki runs a six-section taxonomy. A full wiki-landing-page rework and a README/CONTRIBUTING split round out the release; none of the governance/docs work changes runtime behavior.

### Changed

- **`LICENSE`** is now Apache-2.0 (was MIT) — the explicit patent grant + `NOTICE` attribution file strengthen credit at zero cost to openness.
- **`ship-release` is now purely crickets-provided.** agentm's local mechanical release-executor copy is deleted; crickets' `releasing-conventions:ship-release` skill now owns both discipline and mechanics in one place. agentm treats `ship-release` like `dependabot-fixer` and `pii-scrubber` — a crickets-provided, graceful-skip skill, still recommended by the `R-changelog` detection rule. Deletes `wiki/how-to/Cut-A-Release.md`; callers repointed at crickets' [Releasing Conventions](https://github.com/alexherrero/crickets/wiki/Releasing-Conventions) reference page. A companion fix a few commits earlier repointed broken cross-repo ADR links in the MemoryVault design parts to crickets' living designs, cleaning up references that predated the retirement.
- **The always-on persona is renamed "the brain"** (was "rememberer") across the launched persona designs and diagrams — a naming-only change; the code rename (`personas/rememberer.md` → `brain.md`) is deferred to the forthcoming persona-activation build.

### Added

- **Thirteen new living designs lifted into `wiki/designs/`** (all `status: launched` unless noted): `agentm-foundations-hld`, `agentm-hld` (succeeding the retired `memory-os-architecture.md`), `agentm-experience-and-dreaming`, `agentm-memory-system`, `agentm-model-effort-routing`, `agentm-opinions-and-gates`, `agentm-personas`, `memory-storage-seam`, `persona-tier`, `agentm-runner`, `agentm-opinion-registry`, `agentm-persona-activation`, `agentm-goal-contract`, `agentm-memory-index` — plus `agentm-vault-storage-presentation`, which stays **`status: proposed`** (governs no code yet; the git transport is the crickets `vault-git` plugin, itself proposed-only in this cycle). Three landmark HLDs (`agent-memory-evolution.md`, `memory-os-architecture.md`, `device-wide-architecture.md`) are vault-archived with historical banners, not deleted; content folds into `agentm-hld` / `agentm-foundations-hld`.
- **`LICENSE-CONTENT`** — CC-BY-4.0 for documentation, prompts, agent instructions, and skill / command / workflow definitions (the prose where the contribution lives). Boundary rule: a prompt embedded as a string literal inside a code file is content (CC-BY-4.0).
- **`NOTICE`** — Apache attribution notice + the code/content license map.
- **`TRADEMARK.md`** — brand policy for the "agentm" / "AgentM" name and logos.
- **New Supported Configurations reference page** (install scope, vault storage, state mode, hooks, hosts), plus a new "Install machine-wide (recommended)" how-to (Drive-vault + `install.sh --hooks --scope user` + crickets-bootstrap flow, with a doctor-check step and troubleshooting table) and a new PII Guardrail reference mirroring crickets' page.

### Internal

- **The ADR model is fully retired in agentm.** All 20 agentm ADRs fold into the living designs they governed — 9 in one pass, the 3 remaining held ADRs individually, and the seam sextet folded into the new `wiki/designs/memory-storage-seam.md`. `wiki/decisions/` is deleted; `Decisions.md` becomes a redirect stub pointing at Design-Governance and the living designs. The executor behind every fold is the new deterministic `scripts/migrate-adr.py` — dry-run by default, rewrites inbound links, prunes index/sidebar entries, reports ungated prose mentions for manual reconcile, never blind-rewrites semantics. New governance substrate: `scripts/governs_resolver.py` (frontmatter `governs:`/`area:` resolver, most-specific-pattern-wins, fail-loud on overlap) plus `wiki/reference/Design-Governance.md` documenting the convention.
- **The wiki taxonomy retires its "Decisions" section, dropping from seven sections to six** (How-To · Reference · Architecture · Designs · Explanation · Operational), machine-wide across agentm and crickets, now that decisions live in living-design amendment logs. `harness/documentation.md`'s Template 3 "ADR" becomes "Decision record"; `check-wiki.py` drops `decisions` from its folder-mode set.
- **Two extensive adversarial settle-sweeps** fixed cross-reference residue, dead links, and graph/index disagreements between `_Sidebar.md` and `Designs.md` across the design corpus, plus a stale "chief-of-staff" naming renamed to **Planner (TPM)**. A repo-wide voice/prose conformance sweep applied Plain English Directness to the design corpus — run-ons split, and/or-chains decomposed into bullets, "this, not that" flourishes rephrased where they weren't load-bearing.
- **README now mirrors `wiki/Home.md`** instead of duplicating a long-form, partially-stale copy. The "Why AgentM?" comparison table moved to `wiki/explanation/Product-Intent.md`, its natural home. **CONTRIBUTING.md becomes the real contributor guide**; README's Contributing section shrinks to one line pointing at it. Every top-level wiki landing page was reworked (Home, Architecture, Designs, Explanation, Reference, How-To) for plainer, why-first prose. A repo-wide brand-name sweep standardized "Agent M" → "AgentM" across wiki prose and the banner alt text (preserving the distinct names `AgentMemory` / `Agent Memory` / `Agent Manager`).
- **`persona-tier` build-part 3 (on-demand load + surfacing path) is explicitly marked `[PENDING-IMPL]`** — a correction from an earlier overstatement that all four build parts had shipped; only parts 1–2 + 4 are built. The `agentm-persona-activation` design specifies the not-yet-built surfacing mechanism. `memory-storage-seam.md`'s T1 user-space write (a separate, explicit seam call) is likewise `[PENDING-IMPL]`, deferred to the future tier work.
- A no-op commit triggered a repo metadata refresh (GitHub `mentionableUsers` recompute) — the tail of the long-running `claude` contributor-chip cleanup.

## [v5.10.0] — 2026-06-19 — Backend-aware harness state via the storage seam

**MINOR.** Harness state I/O is backend-aware again. `harness_state_dir` / `read_state_file` / `write_state_file` route to `<vault>/projects/<slug>/_harness/` when a *live synced backend* is active and gracefully degrade to device-local `<project_root>/.harness/` otherwise — reversing [ADR 0018](wiki/decisions/0018-v5-3-storage-cutover.md) DC-1's device-local-only state I/O while keeping every other V5-3 decision (DC-2–DC-7) intact. The discriminator is `backend.capabilities.sync` on the backend `resolve_project` already returns (duck-typed — the kernel never imports the vault plugin), *not* the presence of a `vault_path` config key. Precedence: a `.harness/.project-mode=local` opt-out wins, then a synced backend → vault, else device-local. This is not a return to the pre-V5-3 `vault_path()` probe-and-prefer tier — it routes through the V5-6 `resolve_project` seam. It fixes the surfacing regression where an operator on a synced backend kept their PLAN/ROADMAP/progress in the vault but the kernel read the empty device-local `.harness/`, so the SessionStart hook never injected them. Storage-seam no-Path-leak and import-direction gates remain green (the three state functions are outside the gate's routing-function set by design).

### Changed

- **Backend-aware harness state — `harness_state_dir` / `read_state_file` / `write_state_file` (ADR 0020, reverses ADR 0018 DC-1).** New private helper `_state_backend_target(resolution)` is the single routing decision: returns `(backend, harness_locator, backend_root)` when a synced backend should serve state, else `None` (device-local). Gated by `_read_project_mode(resolution) == "local"` (opt-out wins) → `resolution["backend"].capabilities.sync` (any exception → `None`, graceful degradation). The three public functions consult it: `harness_state_dir` returns the vault `_harness` path or the device-local `.harness/`; `read_state_file` reads via `backend.read(locator)` (FileNotFoundError → `""`) or the device-local file; `write_state_file` writes via `backend.write(locator, content)` (preserving the VaultBackend's `vault_mutex` + content-hash CAS + atomic write) or the device-local file. Vault-absent / fresh-install / selection-raises all collapse to device-local through the existing `resolve_project` graceful path.

- **Session-start hooks co-locate `progress.md` with the resolved `PLAN.md` (`.sh` + `.ps1`).** `harness-context-session-start.{sh,ps1}` previously hardcoded `progress.md` to the device-local `<cwd>/.harness/`, which blocked the singleton injection on a synced backend even after the kernel fix. They now derive `progress.md` as the sibling of whatever `_harness/` the bridge resolved `PLAN.md` into (vault when synced, device-local otherwise), falling back to the device-local path only when no singleton plan resolved.

### Internal

- **ADR 0020 — Backend-aware harness state.** New decision record (`wiki/decisions/0020-backend-aware-harness-state.md`) with DC-1–DC-6, full Consequences (positive / negative / load-bearing assumptions with re-audit triggers) and Related. [ADR 0018](wiki/decisions/0018-v5-3-storage-cutover.md) gains an `Amendment — 2026-06-19` section recording that DC-1 is reversed while DC-2–DC-7 stand. `Decisions.md` index and `_Sidebar.md` list the new ADR.

- **Tests — backend routing coverage.** `test_harness_memory.py` gains `TestStateBackendRouting` (7 cases: vault dir resolution, read-routes-to-vault-and-wins-over-repo, missing-vault-file → empty, write-routes-to-vault, write→read roundtrip, device-local-backend degrades to repo, `.project-mode=local` overrides a synced backend) and the CLI test now asserts vault-wins-over-stale-repo with `OBSIDIAN_VAULT_SCRIPTS` pinned for deterministic plugin selection. `test_queue_status_lite.py` `HarnessStateDirResolution` gains `test_synced_backend_returns_vault`. Several V5-3-era tests reframed/renamed to assert the `vault_path`-key-alone-does-not-route invariant rather than device-local-only.

## [v5.9.1] — 2026-06-19 — Vault-path hygiene: `check-no-hardcoded-vault-path` gate + convention doc

**PATCH.** A new CI gate prevents absolute vault-path literals from re-entering the codebase, paired with a prose lock of the runtime-resolve convention in `AGENTS.md`. No behavior changes; no new runtime code; gate count 21→22.

### Added

- **`check-no-hardcoded-vault-path` gate — 22nd gate in `check-all.sh` (`034a846`).** Fails if any non-test tracked file embeds an absolute `…/Library/CloudStorage/…` path literal or the retired pre-V5-3 vault root name `…/Obsidian/AgentMemory` as a path component. Shell tilde/variable expansions (`~/Library/CloudStorage`, `$HOME/Library/CloudStorage`) and placeholder notation (`<…>`, `…`) are allowed. Fourteen unit tests in `scripts/test_check_no_hardcoded_vault_path.py`. Gate row added to `wiki/reference/CI-Gates.md`.

### Internal

- **`AGENTS.md` — `§ Vault-path convention — resolve, don't recall` (`306cbf0`).** New subsection under Conventions: canonical resolver (`harness_memory.vault_path()`), `$MEMORY_VAULT_PATH` escape hatch, and the "why" (machine-specific path segments become silently stale across installs). Running-the-checks paragraph updated to list the 22nd gate.

## [v5.9.0] — 2026-06-19 — V5-5: `auto_orchestration` trigger split — orchestration bridge formalized

**MINOR.** The `auto_orchestration` push-surface is split into its three natural owners without changing behavior or raising autonomy. `phase_dispatch()` in `harness_memory` is formalized as the write-capable sibling bridge (non-blocking, graceful-skip, kernel-single-writer, `_BRIDGE_PHASES = frozenset({"post-work", "post-release"})`). `auto_orchestration.py` is declared the sole writer of `_meta/auto-orchestration-state.json`, gate-checked by a static assertion in `verify-v4.sh`. Session-start hooks delegate plan-file discovery through a new `list_plan_files()` public function + `list-plans` CLI verb (V5-6 `state_mode`/Locator-aware). `verify-v4.sh` fractured to kernel-only (A+E+G, 162→85 lines); new `verify-orchestration-briefing.sh` holds the PM-half (B+C+D); session-marker + discover-skills scenarios relocated to `verify-phases.sh`; `check-all.sh` 20→21 gates. Import-direction gate extended to assert no bridge back-edge. PM-half trigger remains kernel-side until the crickets PM-trigger plan ships (gate lifted — `github-projects` exists). Gates: 21/21, CI green across Linux/Mac/Windows.

### Added

- **V5-5 — `phase_dispatch()` orchestration bridge formalized (`a65f901`).** `_BRIDGE_PHASES = frozenset({"post-work", "post-release"})` constant. `phase_dispatch(phase, project_root=None, dry_run=False)` docstring codifies four contract properties: non-blocking (fires-and-returns), graceful-skip (unknown phase → ValueError; vault absent → skip), kernel-single-writer (calls into `auto_orchestration` core; never touches state file directly), write-capable sibling (distinct from the read-only process seam). `ValueError` on unrecognized phase. CLI `phase-dispatch` verb gains `choices=_BRIDGE_PHASES`. 21 contract tests in `test_orchestration_bridge.py`.

- **V5-5 — `list_plan_files(harness_dir)` + `list-plans` CLI verb (`a7e3bee`).** Canonical enumeration of active `PLAN*.md` files: singleton first, then named sorted, excluding conflict copies and archives. `list-plans` CLI verb prints each plan path + `active-binding=<slug>` when `.harness/active-plan` is set; routes through `harness_state_dir()` to respect V5-6 `state_mode`/Locator chain. Session-start hooks (`harness-context-session-start.{sh,ps1}`) delegate plan discovery to `list-plans`; broken `vault-state-path` call dead since V5-3 removed. 13 new tests.

### Internal

- **V5-5 — single-writer invariant declared + gate-checked (`15da187`).** `auto_orchestration.py` module and `save_state()` docstrings explicitly state that `auto_orchestration.py` is the sole writer of `<vault>/_meta/auto-orchestration-state.json`. Static assertion in `verify-v4.sh` segment G: greps `orchestration_*.py` for `^def save_state` and asserts 0 matches.

- **V5-5 — `verify-v4.sh` fractured; `verify-orchestration-briefing.sh` added; `verify-phases.sh` extended (`8e4b170`).** `verify-v4.sh` rewritten to kernel-only (config-seed A + idle-chain E + emit-gating/atomic-state G); 162→85 lines. New `verify-orchestration-briefing.sh` holds the PM-half (briefing signals B, staged-adapt C, nudges D — travels to crickets when the PM-trigger plan ships). Session-marker scenarios and discover-skills chain check relocated to `verify-phases.sh` (Developer-half). `check-all.sh` 20→21 gates.

- **V5-5 — bridge back-edge gate (`0fcdfb0`).** `check-process-seam-import-direction.sh` extended: asserts that no file under `harness/skills/memory/scripts/` imports `harness_memory` (the bridge back-edge). Test files excluded by design. 3 new tests in `ImportDirectionGate`.

- **V5-5 — PM-half hand-off + Orchestration-Bridge reference (`9dffa4d`, `4d3622c`, `365fc00`).** `Auto-Orchestration.md` gains a "Trigger ownership (V5-5)" section (three owners, bridge entry point, PM-half forward-reference status). New `wiki/reference/Orchestration-Bridge.md` (chains, API, CLI, single-writer guarantee, one-way direction). CI-Gates.md + ADR 0011 DC-1 re-audit trigger updated: baked-in orchestration call in the Developer plugin can now be retired via a separate crickets plan.

## [v5.8.0] — 2026-06-19 — V5-7 config-plane: plugin-namespaced vault_path + explicit backend selection

**MINOR.** The kernel no longer owns obsidian-vault's config. `vault_path` moves from the flat kernel key `"vault_path"` to `"plugins.obsidian-vault.vault_path"` — the first plugin-namespaced config key. Existing operators self-heal on first use: `_read_config_vault_path()` detects the legacy flat key, atomically writes both the new key and `storage.backend=vault`, and emits a one-time deprecation warning — no manual migration required. `choose_protocol()` loses its implicit config-based vault-inference step: vault selection is now always explicit. The resolution chain is now: (1) explicit `storage.backend` in config, (2) `$MEMORY_VAULT_PATH` env var set → vault (the env-based escape hatch), (3) else → `device-local`. `harness_memory.vault_path()` public API is unchanged; only what it reads from config changes. Gates: 20/20, CI green across Linux/Mac/Windows.

### Added

- **V5-7 — `harness_memory` plugin-namespaced vault_path read + first-read migration (`6b6dd17`).** `_read_config_vault_path()` reads `plugins.obsidian-vault.vault_path` first; falls back to legacy flat `"vault_path"` key; on first read of an accessible legacy-key vault, atomically writes `plugins.obsidian-vault.vault_path` + `storage.backend=vault` (guards: preserves an existing explicit non-vault backend). Idempotent. `_PLUGIN_VAULT_PATH_KEY` constant. `_reset_warn_state()` resets migration flag for test isolation. 6 new migration tests.

- **V5-7 — `agentm_config` writes plugin-namespaced key + `storage.backend` (`07e3293`).** `--vault-path <dir>` now writes `plugins.obsidian-vault.vault_path` + `storage.backend=vault` instead of flat `vault_path`. `--get vault_path` reads plugin key first with legacy fallback. `--unset vault_path` removes both keys. `_PLUGIN_VAULT_PATH_KEY` constant mirrors `harness_memory`. 3 new backward-compat tests.

- **V5-7 — `choose_protocol()` vault_root parameter removed + implicit config inference eliminated (`31f1ba9`).** `vault_root` removed from `choose_protocol()` signature entirely; the config-based `if vault_root is not None: return _VAULT` implicit step removed. Same removal in `_check_vault_protocol_preview()`. `select_backend()` no longer passes `vault_root` to `choose_protocol()`. Error messages updated to reference `plugins.obsidian-vault.vault_path`. `test_choose_protocol_with_vault_root_is_vault` replaced by `test_choose_protocol_explicit_vault_backend_is_vault`.

### Internal

- **V5-7 — `choose_protocol()` env-var escape hatch fix (`bab0cfd`).** V5-7's implicit-inference removal also accidentally broke `$MEMORY_VAULT_PATH` — the env-based escape hatch. Setting `$MEMORY_VAULT_PATH` IS explicit vault selection (not config inference); re-added as step 2 of the resolution chain in both `choose_protocol()` and `_check_vault_protocol_preview()`. Regression test `test_choose_protocol_memory_vault_path_env_is_vault` added. `verify-phases` vault pass was failing in CI (no config file) but passing locally (config had `storage.backend=vault`).

- **V5-7 — ADR 0013 amendment + docs sweep (`4615f45`, `a864465`).** ADR 0013 DC-4 section documents the step-2 removal. `wiki/reference/Storage-Seam.md` resolution chain updated to 3 steps (restored); `choose_protocol()` signature row updated. `wiki/designs/memory-os-architecture.md` all 3 V5-7 tasks marked shipped. `wiki/reference/Installer-CLI.md` `--vault-path` row updated to describe plugin-namespaced key behavior. `agentm_config.py` backward-compat dispatch lines annotated with inline comments so `grep -rn '"vault_path"'` returns zero primary-path hits.

- **V5-6 post-release wiki sweep (`5ca7251`).** `Home.md` latest-release block, `_Sidebar.md`, and `Completed-Features.md` updated to record the v5.7.0 V5-6 routing-plane de-vaulting release.

## [v5.7.0] — 2026-06-18 — V5-6 routing-plane de-vaulting

**MINOR.** The kernel's routing layer is now backend-agnostic. Three mechanisms that previously built `vault_path() / …` filesystem paths — `resolve_project` / `_vault_projects_dir`, `repo_registry`, and the `state_mode` resolver — now speak `Locator`s to the V5-1 storage seam. On the `obsidian-vault` backend behavior is byte-identical (LC-1). A fresh install with only `device-local` can now host a project, its harness state, and the repo registry without a vault. `state_mode: vault` in device config and `.project-mode` markers is aliased to `state_mode: backend` at read time — no operator migration required (LC-5). Gate extensions enforce the no-Path-leak and one-way-import-direction invariants on the routing layer. `AGENTM_DEVICE_LOCAL_ROOT` env-var override added for test isolation in CI environments without the obsidian-vault plugin. This is the third and final leg of the V5 de-vaulting arc. Gates: 20/20, CI green across Linux/Mac/Windows.

### Added

- **V5-6 — `resolve_project` / `_vault_projects_dir` via seam (`b762987`).** `harness_memory._vault_projects_dir` signature changed from `(vault: Path) -> Path` to `(backend: StorageBackend) -> Locator`; `resolve_project` returns `{slug, project_locator, backend, project_root, layout}` instead of `{slug, vault_path, project_root, layout}`. Callers in `process_seam.py` and `memory_mcp_tools.py` updated to use `project_locator.key`. 10 new tests. LC-7 parallel-run: `VaultBackend` `Locator` resolves to same on-disk path.

- **V5-6 — `repo_registry` onto the seam (`3af7fa6`).** `registry_path(vault) -> Path` replaced by `registry_locator(backend) -> Locator`; `_vault_or_none()` replaced by `_backend_or_none()` (lazy-imports `select_backend()`); all five public functions (`read_registry`, `write_registry`, `register_repo`, `unregister_repo`, `list_repos`) now take `StorageBackend`. `_mutate_registry` drops `vault_mutex` (held internally by `VaultBackend.write()`); `write_registry` adds an explicit content-hash CAS. CLI graceful-skip fires when `select_backend()` raises, not merely when `MEMORY_VAULT_PATH` is unset. 10 new/rewritten tests.

- **V5-6 — `state_mode: vault` → `backend` alias (`b62e378`).** `_read_config_state_mode` and `_read_project_mode` alias `"vault"` → `"backend"` at read time — one-line guard, no rewrite, no operator migration (LC-5). `agentm_config._STATE_MODES` adds `"backend"` as the canonical value; `cmd_set_state_mode` normalizes `"vault"` → `"backend"` at write time. 5 new/updated tests.

- **V5-6 — gate extensions + conformance suite for routing layer (`51b1a32`).** `check-storage-seam-no-path-leak.py` Pass 2 checks 8 named routing functions in `harness_memory.py` and `repo_registry.py` for `pathlib.Path` return annotations. `check-process-seam-import-direction.sh` LC-8 block scans routing files for `storage_vault` imports. `storage_conformance.py` gains `check_routing_repo_registry()` and `ROUTING_CHECKS`; `ConformanceSuite.test_routing_repo_registry()` is now inherited by all conformance subclasses. 8 new tests across three gate test files.

- **V5-6 — ADR 0019 + wiki sweep (`e185946`).** ADR 0019 records the three-leg de-vaulting arc completion, all locked design calls (LC-1/4/5/6/7/8), and load-bearing assumptions with re-audit triggers. `Decisions.md` + `decisions/_Sidebar.md` updated. `device-wide-architecture.md` v1.0 entry finalized. `Storage-Seam.md` routing layer NOTE updated to complete. `Single-Repo-State-Mode.md` updated: `state_mode` value `"vault"` → `"backend"` with backward-compat note.

### Internal

- **CI test isolation — `AGENTM_DEVICE_LOCAL_ROOT` + backend mocks (`4a28b1c`).** `storage_device_local._default_root()` reads `$AGENTM_DEVICE_LOCAL_ROOT` to redirect the device-local root in CI without the vault plugin. 2 subprocess CLI tests updated to use this env var; 2 in-process tests updated to patch `backend_selection.select_backend` directly.

- **CI `verify-phases.sh` vault pass fix (`d055423`).** Set `OBSIDIAN_VAULT_SCRIPTS=$REPO/scripts` so the vault pass can load the kernel `VaultBackend` as a stand-in when the crickets obsidian-vault plugin is absent in CI. `verify-phases: 32/32` (was 31/32).

## [v5.6.0] — 2026-06-18 — V5-7 capability-request matching

**MINOR.** `select_backend()` now accepts a `required: Capabilities | None = None` keyword parameter. When provided, the resolved backend's `.capabilities` must satisfy every `True` flag — a subset check. Mismatch raises `CapabilityMismatchError` (new `StorageSelectionError` subclass) naming the backend protocol and all unsatisfied fields; existing `except StorageSelectionError` catch sites cover it automatically. Operators can pre-flight requirements without code via `doctor --requires <cap1,cap2>`. Zero existing callers updated (default `None` preserves prior behavior). Gates: 20/20, CI green across Linux/Mac/Windows.

### Added

- **V5-7 — `CapabilityMismatchError` (`03aceb5`).** New `StorageSelectionError` subclass in `scripts/backend_selection.py`. Constructor `(protocol, unsatisfied)`; `str(e)` → `"backend '<proto>' does not satisfy required capabilities: <fields>"`. Added to `__all__`.

- **V5-7 — `select_backend(required=)` (`03aceb5`).** Keyword-only `required: Capabilities | None = None` parameter. After resolving the backend, iterates `dataclasses.fields(required)` and raises `CapabilityMismatchError` on any `True` requirement the backend's `.capabilities` doesn't satisfy. 8 new tests in `TestCapabilityMatching`.

- **V5-7 — `doctor --requires` flag (`5a6f94c`).** `_doctor_main()` gains `--requires CAPS` (comma-separated capability names). Unknown field names are validated against `dataclasses.fields(Capabilities)` before any backend is constructed — invalid names print to stderr and exit 1. Valid names print `PASS: backend '<proto>' satisfies required capabilities: <caps>` or `FAIL: <str(e)>`. 5 new tests in `TestDoctorRequires`. `_doctor_main()` also gains injection params (`device_local_root`, `vault_lock_root`, `vault_plugin_scripts`) matching `select_backend()` for test isolation.

### Internal

- **Closed V5-7 deferral marker in `backend_selection.py` module docstring.** Updated the "capability-request matching is V5-7" placeholder to describe the shipped implementation.
- **ADR 0013 amendment.** Subset-only matching rationale (mismatch is always an error, never a silent downgrade/reroute) recorded as an amendment to ADR 0013; `CapabilityMismatchError` as a `StorageSelectionError` subclass is the DC-4 fail-loud extension for capability checks. See `wiki/explanation/decisions/0013-storage-seam-fail-loud-selection.md`.

## [v5.5.0] — 2026-06-18 — V5-3 storage cutover: device-local is canonical

**MINOR.** The kernel no longer contains a built-in vault backend. State (`harness_state_dir`, `read_state_file`, `write_state_file`) is device-local only; `phase_recall` returns `""`; `resolve_documenter_context` returns `None`. The vault is reachable only through the `obsidian-vault` plugin; a config-file `storage.backend=vault` with no vault accessible now raises `StorageBackendNotInstalledError` — never a silent demotion to device-local. Four locked design calls in ADR 0018. Gates: 20/20, CI green across Linux/Mac/Windows.

### Added

- **V5-3 — lock A2 index invariant (`53f96fa`).** `scripts/test_a2_index_invariant.py` — new gate confirming the vector index directory stays under the device-local `~/.cache/agentm/` path, never inside the synced vault root.

- **V5-3 — vault-root rename tooling (`cd78cdd`, `1358e1d`).** `scripts/rename-vault-root.sh` — Phase A: backup + runbook (dry-run only, operator-reviewed); Phase B: string sweep across 36 files in `scripts/` and `harness/`, CHANGELOG, README, wiki. Guarded against zero-match grep exit under `pipefail`. Used to execute the `AgentMemory → Agent` rename on this device.

- **V5-3 — group rename: personal-private → personal (`053217b`).** 3-part lockstep across kernel `_ALWAYS_LOAD_REL`, plugin `vault_probe.py`, and 10 skill scripts. `memory_mcp_tools.py` group default confirmed correct as part of the V5-9 ↔ V5-3 reconciliation fast-follow.

- **V5-3 — delete vault backend from kernel; device-local state only (`8cb2b48`).** `harness_memory.py` loses the `_vault` state routing; `harness_state_dir`, `read_state_file`, `write_state_file` are unconditional `<project_root>/.harness/`. `phase_recall` frozen to return `""` (replaced by V5-9 MCP recall). `resolve_documenter_context` returns `None` (wiki-maintenance dispatches directly).

- **V5-3 — `vault_path()` fail-loud guard (`05e63d3`).** `StorageBackendNotInstalledError` (new `RuntimeError` subclass, LC-6). `vault_path()` raises when `storage.backend=vault` is configured in `.agentm-config.json` but no vault path is accessible — never silent demotion. `$MEMORY_VAULT_PATH` env override remains a graceful-skip per-session escape hatch (DC-5 asymmetry). Six targeted tests in `TestVaultPathGuard`; `TestBackendSelection` regression updated.

- **V5-3 — ADR 0018; HLD v0.9 lifecycle entry; ADR 0010/0013 amendments (`8ce8824`).** ADR 0018 records all seven V5-3 design calls. `device-wide-architecture.md` v0.9 entry added. ADR 0010 Amendment 2026-06-18 closes re-audit trigger #1 (personal-private rename) and notes `resolve_documenter_context` supersession. ADR 0013 two negative bullets annotated `[Resolved in V5-3 / ADR 0018]`.

### Internal

- **Wiki sweep: `Memory-Storage-Seam.md`, `Storage-Seam.md`, `Choose-A-Storage-Backend.md` updated.** Removed "engine cutover is a separate, later step beyond V5-1" language; updated all three to reflect that the cutover shipped in V5-3.

## [v5.4.0] — 2026-06-17 — V5-9 memory MCP server

**MINOR.** The memory engine is now reachable from any MCP host — Claude Code, Cursor, Goose, Claude Desktop — through a single local HTTP daemon. Four snake_case tools (`memory_search`, `memory_recall`, `memory_append`, `memory_forget`), singleton streamable-HTTP broker, static bearer auth, mandatory Origin-validation, and soft-delete. The daemon is writer #2 alongside the CLI, routing all MCP-host writes through the V5-0 `vault_lock` protocol. Five locked design calls in ADR 0017. Gates: 20/20, CI green across Linux/Mac/Windows.

### Added

- **V5-9 Part 1 — server skeleton, liveness probe, contract tests (`cfda095`).** `scripts/memory_mcp_server.py` — FastMCP 3.x singleton daemon binding `127.0.0.1:7821`; `/health` liveness endpoint returning `{"status":"ok"}`; initial contract tests.

- **V5-9 Part 2 — four-tool MCP surface (`ccdcb98`).** `memory_search` (semantic similarity, top_k, cursor pagination), `memory_recall` (budgeted phase-aware bundle, idempotency_key), `memory_append` (soft-write, idempotency dedup), `memory_forget` (soft-delete — status flip + deleted_at, file never unlinked). In-memory FastMCP test client for offline CI.

- **V5-9 Part 3 — writer-routing + vault-source-resolution (`fb4c4ef`).** `memory_recall` resolves its source through V5-1 `backend_selection` — vault-primary when the `vault`/`obsidian-vault` backend is configured, device-local otherwise; never a hardcoded repo allowlist. Fail-loud when backend is misconfigured; the daemon is writer #2 composing the full V5-0 `vault_mutex`/CAS/`atomic_write` stack.

- **V5-9 Part 4 — security layer (`cd8d358`).** `TokenVerifier` for static bearer auth (env-injected `AGENTM_MCP_TOKEN`, never literal in config). ASGI `_OriginValidator` middleware: 403 on any non-loopback `Origin:` header (DNS-rebinding defense). Engine-side path-traversal validation; `_SECURITY_DOC` surface contract.

- **V5-9 Part 5 — stdio shim + host configs (`e895cef`).** `scripts/memory_mcp_stdio_shim.py` — proxies stdio ↔ `http://127.0.0.1:7821/mcp` for Claude Desktop (which requires stdio transport); the daemon stays the sole writer. Host config snippets for Claude Code (`.claude/mcp.json`), Cursor (Settings → MCP), Goose (`~/.config/goose/config.yaml`), Claude Desktop (`claude_desktop_config.json`).

- **V5-9 Part 6 — operations & docs (`c9d79dc`).** `scripts/memory_mcp_doctor.py` — four health checks (`liveness`, `token_env`, `origin_guard`, `index_root_safe`), 13 unit tests, stdlib-only. `scripts/com.agentm.memory-mcp-server.plist` — launchd template (`ProcessType Standard`, `RunAtLoad`, `KeepAlive`, stderr-only log; stdout unredirected for stdio purity). `install.sh --mcp-server <project>` generates a filled-in plist and prints the three bootstrap commands. `harness/skills/doctor.md` + `adapters/claude-code/skills/doctor/SKILL.md` extended with check `4e` (graceful-skip pre-V5-9; default mode = liveness+token_env; `--live` adds origin_guard+index_root_safe). ADR 0017 (five locked calls: DC-1 singleton HTTP broker, DC-2 four snake_case tools, DC-3 soft-delete, DC-4 loopback-first remote deferred, DC-5 FastMCP >=3,<4). `wiki/how-to/Stand-Up-Memory-MCP-Server.md` and `wiki/reference/Memory-MCP-Tools.md` published.

### Internal

- **Fix: `check-lib-parity` / `sync-lib` exclude `__pycache__` from checksums (`67bf8a7`).** CI runners don't generate `.pyc` files; stale `__pycache__` entries in `.checksums.txt` caused the parity gate to fail cross-platform. Both scripts updated; checksums regenerated.
- **Fix: normalize lock-root path to POSIX before sync-marker check (`1e11426`).** `check_index_root_safe` used `str(Path.resolve())` which produces backslash paths on Windows; forward-slash markers (`/CloudStorage/` etc.) never matched. Changed to `Path.resolve().as_posix()`.

## [v5.3.0] — 2026-06-16 — V5-11 team-coordinator persona

**MINOR.** The first *composed* persona lands: the `team-coordinator` reads the vault, computes answers, and hands the operator decision-ready recommendations — where the team stands, which plans are safe to run together, and what order to merge in. Advisory only; zero execution authority. Built on the V5-12 persona tier substrate (shipped in v5.2.0). All answers are computed by plain code, never guessed; the model narrates on top. Gates: 20/20, CI green across Linux/Mac/Windows.

### Added

- **V5-11 — team-coordinator persona: standup, readiness, merge-order (`7966ac3`).** `personas/team-coordinator.md` (`kind: persona`, `requires: [queue_status_lite]`, `enhances: [developer-workflows, github-projects]`) — the first composed persona, built on the V5-12 substrate. Four new stdlib scripts, all read-only and fixture-tested with no live vault required:
  - `scripts/plan_graph.py` — shared map engine. Reads `_harness/` (active plans) and `queued-plans/` (staged plans), parses optional YAML frontmatter (`depends_on:`, `touches:`) from each plan, and returns a `list[PlanInfo]` consumed by the three capability scripts below. 17 unit tests; fixture tree at `scripts/fixtures/plan_graph/`.
  - `scripts/standup.py` — derives `worker_state` per active plan: `building` (tasks remain, recent progress), `mergeable` (all tasks done, not yet merged), or `idle` (no progress-log touch in >2h). `IDLE_THRESHOLD_HOURS = 2` is a named constant. 13 unit tests.
  - `scripts/readiness.py` — two-stage dispatch pre-flight: (1) dependency readiness — a queued plan is ready when every `depends_on` entry has `Status: done`; (2) file-overlap safe-to-run-together check using `fnmatch` on `touches:` glob lists. Plans without a `touches:` field are loudly degraded (never silently included, never guessed). 9 unit tests covering all four required cases.
  - `scripts/merge_order.py` — Kahn topological sort by `depends_on` edges, smallest-git-diff-stat tie-break among topologically equivalent plans, alphabetical fallback when git is unavailable. Cycle detection raises `ValueError`. 12 unit tests; determinism verified (same input → same output).

### Internal

- Wiki sweep: `persona-tier-schema.md`, `persona-tier.md`, `Completed-Features.md`, `Named-Plans.md` updated to reflect V5-11 (`8d021a1`).

## [v5.2.0] — 2026-06-16 — V5-8 capability-discovery resolver + V5-12 persona tier

**MINOR.** Two architectural additions land together. **V5-8** ships the `enhances:` capability-discovery resolver — the substrate-level soft-composition runtime that lets any agentm primitive declare optional capabilities it wants without hard-depending on them, degrading cleanly when absent. **V5-12** ships the persona tier, the third architectural classification ADR 0011's substrate/plugin binary had no slot for: a standing concern that composes capabilities it does not own, anchored on the neutral substrate, with hard deps (`requires:`) restricted to substrate-native primitives only. Both are additive — zero behavior change for existing installs; both are enforced by static gates (`check-capability-resolver-one-way` for V5-8, `check-personas` for V5-12). Gates: 20/20, CI green across Linux/Mac/Windows.

### Added

- **V5-8 — capability-discovery resolver: the `enhances:` runtime (ADR 0015, `e7b9139`).** `scripts/capability_resolver.py` implements the soft-composition runtime: a capability-keyed, graceful-degrade resolver that answers "is capability X present on this host?" by reading installed-plugin manifests as data (never importing plugin code). A primitive declares `enhances: [capability-name]` in its manifest; the resolver answers present/absent at load time and the caller degrades cleanly when absent. `enhances ∩ requires = ∅` is a hard invariant (no capability appears in both). `scripts/capability_version_match.py` implements the single-range version check used by the resolver. The `check-capability-resolver-one-way` gate asserts the resolver never imports plugin code — reads manifests as JSON only (ADR 0015 DC-5). Paired with the `agentm-capability` shell helper for host-adapter probing.
- **V5-12 — persona tier: `kind: persona` primitive, `check-personas` gate, rememberer (ADR 0016, `1234663`).** Names the missing third architectural tier — a *persona* is a standing concern that composes capabilities it does not own (arbitrating among them when it composes ≥2), is anchored on the neutral substrate, and whose hard deps (`requires:`) are restricted to substrate-native primitives only. Zero new runtime: the tier maps entirely onto shipped infra (positive-match `kind:` dispatch both hosts already tolerate, the V5-8 `enhances:` resolver for soft composition, the on-demand load path). Three deliverables: (1) `personas/` directory as the persona home; (2) `personas/rememberer.md` — the degenerate first persona (`requires: []`, `enhances: []`), naming the memory engine as the standing concern agentm already shipped; (3) `scripts/check-personas.py` — static gate asserting `requires ⊆ substrate-native` + no-always-load for every file under `personas/`, wired into `check-all.sh` and all three CI workflows. 11 unit tests including both required reject cases: (a) non-substrate `requires:` entry, (b) `always_load: true`. The chief-of-staff (the first *real* persona, V5-11) is gated behind this substrate and ships in a separate plan.

### Internal

- **ADR 0015 — Capability discovery: the `enhances:` runtime.** Decision record for the soft-composition vocabulary and the one-way resolver seam (`wiki/decisions/0015-capability-discovery.md`, `e7b9139`).
- **ADR 0016 — The persona tier: a third classification above the substrate/plugin binary.** Decision record for the persona tier, the inverted-dependency-direction test, the `check-personas` gate contract, and the honest residual (null hypothesis litigated) (`wiki/decisions/0016-persona-tier.md`, `1c42283` through `6354cdb`).
- **Wiki: `persona-tier-schema` reference page + `Soft-Composition` cross-reference.** `wiki/reference/persona-tier-schema.md` documents the `kind: persona` manifest fields and `check-personas` gate contract (pending → implemented). `wiki/explanation/Soft-Composition.md` adds the persona + `enhances:` note. `wiki/_Sidebar.md` wired (`1234663`).

### Cross-references

- [agentm v5.1.0](https://github.com/alexherrero/agentm/releases/tag/v5.1.0) — the prior release (V5-2 kernel-thinning + #46 token-efficiency).
- ADR [0015 (capability-discovery resolver)](https://github.com/alexherrero/agentm/blob/main/wiki/decisions/0015-capability-discovery.md).
- ADR [0016 (persona tier)](https://github.com/alexherrero/agentm/blob/main/wiki/decisions/0016-persona-tier.md).

## [v5.1.0] — 2026-06-14 — V5-2 parallel-run + token-efficiency: recall budget and heat-based floor curation

**MINOR.** Two threads land together. The **V5-2 kernel-thinning parallel-run** continues extracting Obsidian/Drive machinery from the storage-agnostic engine into crickets plugins: the GDrive conflict sweep moved to the `obsidian-vault` plugin (task 2), and backend-selection now discovers and fails loud on a misconfigured `obsidian-vault` backend (task 3). The **#46 token-efficiency batch (Hardening I)** lands two of its three floor-shrink targets: a configurable per-recall token budget (Part A task 3) that keeps recall injection ≤ N tokens highest-salience-first, and a heat-based always-load curation system (Part G) that demotes sustained-cold entries and promotes sustained-hot ones — principled floor shrinkage instead of silent alphabetic truncation. Gates: 18/18, CI green across Linux/Mac/Windows.

### Added

- **Per-recall token budget — `recall_token_budget` (#46 Part A task 3).** `recall.py` now enforces a configurable token budget (`DEFAULT_TOKEN_BUDGET = 20_000`, ~10% of a 200k Claude context) on both `session_start()` and `prompt_submit()`. Salience-ordered truncation (highest `combined = sim × 0.85 + keyword × 0.05` retained first) so budget enforcement never degrades recall quality. A visible `> [!NOTE] recall truncated: N entries omitted …` marker fires on any truncation — never silent. Configurable via `--token-budget` CLI arg → `RECALL_TOKEN_BUDGET` env → default; `0 = unlimited`. Token estimation is chars/4 (no new deps). Public API frozen (DC-7) — callers without the `token_budget=` kwarg get the default silently (`b91894a`).
- **Heat-based always-load curation — `heat_policy.py` (#46 Part G).** The always-load set now earns its place: `record_hit()` logs per-entry recall hits into a `<vault>/.heat.json` sidecar (`total_sessions` + per-entry `{hits, hit_sessions, last_hit}`); `run_policy()` demotes always-load entries with zero hits after ≥ 10 sessions and promotes on-demand entries with ≥ 3 hits across ≥ 2 sessions (spike guard) — conservative thresholds. A `heat_pin: true` frontmatter field marks any entry never-demote regardless of heat; `MIN_ALWAYS_LOAD = 5` ensures a working minimum is never undercut. Every demotion and promotion emits a visible DEMOTE/PROMOTE/PIN marker on stderr. The `heat-pin <slug>` subcommand pins and restores a currently-demoted entry. `save.py` gains `heat_pin` in `FRONTMATTER_FIELD_ORDER` to keep vault_lint clean. Part G hooks into the instrumentation point built by Part A task 3 (`92ad252`).
- **ADR 0014 — Tier-2 gate: don't fork the loop (#46 Part E).** Decision record for the Tier-2 SDK fork-gate constraint archived in `wiki/decisions/0014-tier-2-sdk-fork-gate.md` (`fe6ec37`).

### Changed

- **The GDrive vault conflict sweep left the kernel for the crickets `obsidian-vault` plugin (V5-2 task 2).** `detect_conflict_files`, `_infer_conflict_base_path`, and `default_lost_and_found_root` — plus the `conflict-merger-session-start` SessionStart hook — were removed from `harness_memory.py` / `harness/hooks/` and re-homed beside the backend they serve (the plugin's `scripts/vault_conflicts.py` + hook). The classifier `_conflict_family` **stays kernel-side** because `queue_status_lite.py` (the named-plan dashboard) consumes it; the plugin **imports** it rather than vendoring a copy (LC-3 — the plugin runs only under a present engine). The sweep's tests moved with it; a guard test (`test_harness_memory_named_plans.py::ReHomedSweepStaysGone`) asserts the three symbols stay absent from `harness_memory` so a re-introduction can't drift back in unnoticed. `vault_probe.py` + `migrate-harness-to-vault.{sh,ps1}` deliberately **stay** (wired into live install/onboarding surfaces; their move defers to V5-7). Paired with crickets `obsidian-vault` `0.1.0` (`dffb5f4`).
- **Backend-selection now discovers the `obsidian-vault` crickets plugin (V5-2 task 3).** When the configured backend is `obsidian-vault`, `backend_selection.py` probes for the crickets plugin before construction and fails loud (install-error message, non-zero exit) if absent — matching the fail-loud contract of V5-1 part 5. The `--doctor` preview now shows plugin-installed state for `obsidian-vault` alongside the existing `[OK]`/`[WARN]`/`[FAIL]` lines, byte-identical to the live refusal. Loader hardened to handle import failures gracefully (`dbcf739`, `a20eeb6`).

### Internal

- **Recall prefix-stability + floor-dedup guards (#46 Part A tasks 1–2).** Six-case guard suite (`test_recall_prefix_stability.py`) locks the properties found already-satisfied in the bugfix analysis: byte-identical back-to-back `session_start()` runs, a clock-skew test (frozen `time` module shim catching cross-session stamp divergence), deterministic `sorted()` entry order, no `\d{4,}`/`HH:MM` clock pattern in output, and a non-vacuous `prompt_submit()` dedup test proving always-load entries are never re-emitted per-turn (`b18e729`).
- **M3 Tier-types V6-reservation note + ML2 plan-name parity vectors (audit follow-up).** `storage_seam.py` gained a V6-reservation note; `test_resolve_active_plan.py` gained ML2 plan-name parity vectors (`d4fca3a`).
- **CLAUDE.md @AGENTS.md import (token-efficiency floor-trim).** Project CLAUDE.md imports `@AGENTS.md` so universal agent instructions are included once at the project level (`d13b71c`).

### Cross-references

- [crickets `obsidian-vault` 0.1.0](https://github.com/alexherrero/crickets) — paired with V5-2 task 2 (conflict sweep re-homed to the plugin).
- [agentm v5.0.1](https://github.com/alexherrero/agentm/releases/tag/v5.0.1) — the prior release (V5-1 follow-on: non-UTF-8 config readers).
- ADR [0014 (Tier-2 SDK fork gate)](https://github.com/alexherrero/agentm/blob/main/wiki/decisions/0014-tier-2-sdk-fork-gate.md).

## [v5.0.1] — 2026-06-13 — V5-1 follow-on: non-UTF-8 config readers honor their contract

**PATCH.** A correctness follow-on to the **V5-1 storage seam** shipped in v5.0.0. The four config readers each document a contract — `backend_selection.py::_configured_backend` is **fail-loud** (raise `StorageSelectionError` when the config is present but unparseable), and the three best-effort readers (`harness_memory.py::_read_config_vault_path`, `harness_memory.py::_read_config_state_mode`, `agentm_config.py::_read_config`) are **graceful-skip** (return `None`). Each guarded only `(json.JSONDecodeError, OSError)`. A non-UTF-8 config file makes `Path.read_text(encoding="utf-8")` raise `UnicodeDecodeError` — a `ValueError`, which is neither an `OSError` nor a `json.JSONDecodeError` — so it leaked past every guard and crashed the caller instead of honoring the documented contract. Surfaced by an adversarial review of the V5-1 part-5 selection code immediately after the v5.0.0 tag. Solo harness PATCH; no crickets pairing.

### Fixed

- **All four config readers now also catch `UnicodeDecodeError`** (`50cde80`). The fail-loud resolver raises `StorageSelectionError` (its documented contract) on a non-UTF-8 config rather than leaking the decode error; the three graceful readers return `None` (their documented contract). The realistic trigger is a Windows editor's UTF-16/BOM (`\xff\xfe…`) "Save As" on an otherwise-valid config. Five regression tests pin the behavior across all four sites — including the `doctor` storage preview reporting `[FAIL]` rather than crashing. The fix is the minimal contract-honoring widening (catch the decode error at the same site, route it to the docstring's promised behavior), not a broad `except Exception`; the fail-loud path stays loud — a corrupt config still refuses startup, never a silent demotion to `device-local`, per [ADR 0013](https://github.com/alexherrero/agentm/blob/main/wiki/decisions/0013-storage-seam-fail-loud-selection.md).

## [v5.0.0] — 2026-06-13 — Seams: pluggable storage, vault-write safety, and the dev-loop split completes

**MAJOR.** V5 is the *seam* release: the load-bearing parts of the harness — how memory data is stored, how concurrent vault writes stay safe, how the memory layer talks to the process layer, and how plans are addressed — are now formal, tested boundaries instead of inlined assumptions. The headline is the **memory↔storage seam (V5-1, five parts)**: a backend-agnostic storage contract with a named-protocol registry, a built-in `device-local` backend, a backend-agnostic conformance suite, the existing vault write-path wrapped behind the seam (moving **zero** data — the never-orphan invariant), and **fail-loud backend selection** that refuses a memory operation with an "install the plugin" error rather than silently demoting to `device-local`. It also lands the **V5-0 vault-write protocol** (a real cross-process lock + content-hash CAS + atomic writes + a broadened conflict-janitor), the **V5-4 process seam** (a one-way memory↔process read-only edge with an import-direction gate), **V5-10 named plans** (multiple concurrently-addressable plans + a read-only queue dashboard), and the **seven-section documentation convergence**. The **MAJOR** bump is earned by the breaking half: the dev-loop primitives and the `migrate-to-diataxis` / `documenter` / `diataxis-author` surfaces that used to be vendored in the harness are **retired** — they are now provided by [crickets](https://github.com/alexherrero/crickets) plugins, which the harness dispatches via graceful-skip. Single-repo release; many of these commits were already on `main` untagged — this is the bundled tag.

### Breaking

- **The dev-loop primitives are no longer vendored in the harness — they come from crickets plugins** (`3d2b328`). The harness used to carry its own copy of the `/setup`·`/plan`·`/work`·`/review`·`/release`·`/bugfix` loop primitives; those are retired here and provided by crickets's `developer-workflows` plugin instead. The harness dispatches them via the `wiki-maintenance` / capability-probe **graceful-skip** path — present → dispatch, absent → silently skip — so a standalone harness with no crickets installed still runs, just without the loop primitives.
- **`migrate-to-diataxis` and the vendored `documenter` / `diataxis-author` copies are retired → crickets** (`5e85b6b`, `8a3b238`, `0b831ab`, `53ec0b9`, `0344ad8`). The harness no longer ships the documentation sub-agents; it dispatches the crickets-provided `documenter` through the same graceful-skip probe. A retire-invariant gate (`0344ad8`) keeps the duplicate copy from creeping back. See [ADR 0011 — V5 unbundling](https://github.com/alexherrero/agentm/blob/main/wiki/decisions/0011-v5-unbundling.md) (`8f4adb6`) for the split rationale.

### Added

- **Memory↔storage seam — a pluggable, backend-agnostic storage contract (V5-1).** A verb-by-verb `StorageBackend` protocol with a `Locator` abstraction (no raw `Path` leaks across the seam, enforced by a gate), a **named-protocol `BackendRegistry`** (`protocol → backend`, resolve-as-absent), and a three-tier source/derived contract (`Tier` / `TierLayout` + named V6 ops) (`5598e95`, `21312ba`, `a287478`). Ships a built-in **`device-local` backend** over the seam with a named conflict-strategy slot and a scope guard (`214979e`, `eb48524`, `745b86d`). The existing vault write path is **wrapped behind the seam moving zero data** — the never-orphan invariant, proven by test (`05a7ce1`, `f870aab`, `4b9c397`, `298861d`).
- **Fail-loud backend selection + a `doctor` storage preview (V5-1 part 5).** A `storage.backend` config key (set via `agentm_config.py --storage-backend`) and a selection resolver (explicit `storage.backend` → existing `vault_path` → fresh `device-local`); if the named backend's plugin is **not** installed, the engine **refuses with an "install the plugin" error and never silently demotes** to `device-local` (`208bca5`, `c9ec6e3`, `bd3a9e6`, `53a7982`). A read-only `doctor` storage check (`python3 scripts/backend_selection.py --doctor`) previews the selected backend and its plugin-installed state **before** any memory operation could refuse — `[OK]`/`[WARN]`/`[FAIL]` with the `[FAIL]` line byte-identical to the engine's live refusal, and *without* constructing a backend (construction would `mkdir` the root) (`8264bb4`). See [ADR 0013 — storage-seam fail-loud selection](https://github.com/alexherrero/agentm/blob/main/wiki/decisions/0013-storage-seam-fail-loud-selection.md) and the [Choose a storage backend](https://github.com/alexherrero/agentm/wiki/Choose-A-Storage-Backend) how-to.
- **Vault-write protocol — safe concurrent vault writes (V5-0).** A real cross-process `vault_lock` (the Phase-0 protocol), content-hash CAS for replace-style writes routed through `atomic_write`, the `harness_memory` state writers + `/memory save`+`evolve` routed through a `vault_mutex`, and a conflict-janitor broadened to four marker families plus the Windows DriveFS `lost_and_found` (`0d6d2fd`, `64d24b4`, `a39019e`, `04ae3f3`, `6362bab`). See [ADR 0012 — vault-write protocol](https://github.com/alexherrero/agentm/blob/main/wiki/decisions/0012-vault-write-protocol.md) (`0e04117`).
- **Named plans — multiple concurrently-addressable plans (V5-10).** A named-plan resolver contract + `resolve_active_plan` binding with a loud-error guard, a read-only `queue_status_lite` multi-plan dashboard, a named-plan naming gate, named-plan-aware session-start hooks + `doctor`, and a `resolve-active-plan` CLI verb bridging the crickets writers (`dfdcf8f`, `7f6baa5`, `0f27f8f`, `454108c`, `d76a2d1`, `543bb3c`). Includes a worktree slug-resolution safety probe (`da25ca5`).
- **Process seam — a one-way memory↔process edge (V5-4).** A read-only `process_seam` memory↔process client seam, with a `check-process-seam-import-direction` gate enforcing the one-way dependency (`3358c6b`, `6a4d5b5`, `04ae267`).

### Changed

- **Documentation converged on the seven-section taxonomy.** The wiki was rebuilt to a seven-section frame (Architecture manifest + six pillar overview pages, How-to / Reference / Explanation / Decisions), `check-wiki.py` swapped to the seven-section linter, `documentation.md` and `templates/wiki/` reshaped to match, and ADR 0004 amended to the new taxonomy (`265420e`, `3488346`, `a0f3328`, `1cefcb3`, `9e5322c`, `16842b6`, `51f77a9`, `deb6ef4`, `b0f3747`).
- **Documenter dispatch rewired to crickets graceful-skip** across the harness and the Claude Code adapter surfaces (`0b831ab`, `53ec0b9`) — present → dispatch the crickets `documenter`, absent → skip silently, no hard dependency.
- **`/work` runs the full task list autonomously**, gated by a per-task safety pre-check, rather than one task per session (`51574f4`).

### Internal

- **Backend-agnostic conformance suite (V5-1).** A storage-backend conformance suite + a `derived_maintenance` accessor, run against `device-local` on the cross-OS gate, with negative + positive fixtures proving the suite actually bites (`da01599`, `ef16985`, `36d0102`, `d0712c3`).
- **Storage-seam hardening (audit follow-ups).** Reject backslash + NUL keys in `normalize_key` (a Windows traversal hole), a mutex + bounded retry on the registry CAS, a Windows DriveFS `lost_and_found` probe, and a documented "mtime is a hint, not a total order on synced backends" clarification (`380d171`, `cc2887f`, `394ee84`, `fbf4459`, `b2442c0`).
- **Gate + CI breadth.** `check-workflow-parity` mirroring the dogfood workflows, a wiki-sync dupe-guard fix applied to the template twin + reserved-special-files exclusion, an agentm pre-push PII guardrail template, and a Windows CI regression fix from the V5-0 + V5-10 push (`68039c4`, `91f813c`, `6ba8ba9`, `ce041b3`, `6230b34`).
- **Design-doc + memory plumbing.** Adopted the Agent-M architecture design docs from crickets, codified the design-doc authoring conventions, added an `external/<slug>` vault directory, and taught the documenter-context to read the relocated `_global` wiki-style store (`936e391`, `9bec04e`, `d650d9e`, `90262d0`, `8776f03`).

### Cross-references

- [crickets](https://github.com/alexherrero/crickets) — the sibling toolkit that now **provides** the dev-loop primitives, `documenter`, and `diataxis-author` the harness retired here (via the `developer-workflows` and `wiki-maintenance` plugins).
- [agentm v4.15.0](https://github.com/alexherrero/agentm/releases/tag/v4.15.0) — the prior release (Hardening I: single-repo first-class + e2e breadth), whose tested single-repo / device-local path this builds the pluggable storage seam on top of.
- ADRs [0011 (V5 unbundling)](https://github.com/alexherrero/agentm/blob/main/wiki/decisions/0011-v5-unbundling.md) · [0012 (vault-write protocol)](https://github.com/alexherrero/agentm/blob/main/wiki/decisions/0012-vault-write-protocol.md) · [0013 (storage-seam fail-loud selection)](https://github.com/alexherrero/agentm/blob/main/wiki/decisions/0013-storage-seam-fail-loud-selection.md).

## [v4.15.0] — 2026-06-03 — Hardening I: single-repo first-class + e2e breadth

**MINOR.** The harness now runs on a **single repo with zero Obsidian / Google Drive / vault dependency** — opt in explicitly with `install.sh --local-state` (or `agentm_config.py --state-mode local`), and harness state lives in `<repo>/.harness/` instead of a MemoryVault. This is the first front of **Hardening I** ("know when we break things"): single-repo mode is now a *tested, first-class* path, the cross-repo (crickets) install residue that produced the "3 fragments skipped" boot error is gone, and a first substantial batch of end-to-end tests exercises whole phases, every memory hook, and the memory engine round-trip in **both** state modes — so a regression in any of these surfaces before release. Single-repo release.

### Added

- **First-class repo-local (vault-less) state — `install.sh --local-state` / `install.ps1 -LocalState`.** Writes `"state_mode": "local"` to the on-host `.agentm-config.json` and skips vault wiring; every phase write then lands in `<repo>/.harness/` with no `ValueError`. A single-repo adopter needs no MemoryVault at all. A per-repo `<repo>/.harness/.project-mode` marker overrides the device default for one repo.
- **`agentm_config.py --state-mode {local,vault}`.** The post-install / `/setup` way to flip the device-level run mode without re-running the installer (mirrors `--vault-path`: idempotent, validated, preserves other config fields).

### Changed

- **State-mode configuration is on-host only (DC-8).** `.agentm-config.json` is the single source of truth for *how agentm runs* (a new `"state_mode"` key, preserved across re-persist like `vault_path`); the vault holds *data*, never configuration. Resolution is two on-host layers — repo-local `.project-mode` marker → device `state_mode` — and the mode is **never** inferred from a missing `vault_path` (an absent vault is ambiguous between never-configured and transiently-unreachable; inferring would split-brain state). Removed the former in-vault `.project-mode` marker and a dead `harness_state_mode` field from the vault repo-registry; `migrate-harness-to-vault.sh`/`.ps1` now write the repo-local marker.
- **Retired the `install-state-sync` SessionStart hook.** In standalone agentm its only unique job — re-merging changed `settings.json` hook registrations — is redundant (symlinked customizations + clone-resolved scripts auto-track a `git pull`; `agentm-update` covers registration refresh), couldn't unregister removed hooks, and was the live source of the *"N fragment(s) skipped"* boot error (3 dead crickets control hooks). Retiring it also ripped out the biggest remaining chunk of crickets install coupling (`--crickets` detection across `install.sh`/`.ps1` + `install_state.py` + `install_symlinks.py`; the 4 memory hooks' source-mode fallback repointed crickets→agentm).

### Internal

- **End-to-end test breadth (the regression net).** Three new hermetic e2e scripts mirroring the `verify-v4.sh` PASS/FAIL skeleton: `verify-phases.sh` drives the deterministic seams of `/setup→/plan→/work→/release` against a fixture project **twice — vault-resident and repo-local**; `verify-memory-roundtrip.sh` round-trips the memory engine (embed→save→recall→reflect→vec-index→lint) on a fixture vault. Plus three subprocess **hook-firing** tests (`memory-recall-session-start`, `memory-reflect-stop`, `memory-reflect-idle`) proving each hook actually fires on a synthetic event + graceful-skips when inputs are absent + never blocks (the V4 #39 "lands but silently no-ops" class of bug). All wired into `scripts/check-all.sh` (now 11 gates) + the Linux/Mac CI workflows (Windows skips bash-native, per convention).

### Cross-references

- [agentm v4.14.0](https://github.com/alexherrero/agentm/releases/tag/v4.14.0) — the prior release (decouple from crickets), whose single-repo *decouple* + `verify-v4.sh`/`check-all.sh` down-payment this builds the *first-class tested mode* + broader e2e on top of.

## [v4.14.0] — 2026-06-02 — Decouple from crickets: agentm stands alone

**MINOR.** agentm and crickets are now fully decoupled at install time. crickets v3.0 retired its bespoke per-host installer (`install.sh`/`.ps1` + `lib/install/`) in favor of **native Claude Code / Antigravity plugins**; this is agentm's side of that clean break. The harness is now a self-contained standalone install — it no longer clones or bootstraps crickets, and owns its install library outright. crickets remains the optional toolkit, installed separately via its native plugin path. Single-repo release. Also folds in the V4 verification battery (internal tooling).

### Changed

- **The installer no longer bootstraps crickets.** `install.sh` / `install.ps1` dropped the crickets-sibling auto-detect + clone + invoke-`crickets/install.sh` block (that installer no longer exists). Operators install crickets separately — its one-line `bootstrap.sh` or `claude plugin install`. The two repos are decoupled at install time.
- **`sync-lib.sh` is now local-only.** It was the cross-repo byte-sync that kept `agentm/lib/install/` and `crickets/lib/install/` byte-identical; crickets no longer ships `lib/install/`, so the script now just regenerates agentm's own `lib/install/.checksums.txt` (+ a `--verify` mode), with no `../crickets/` targeting. `check-lib-parity` de-staled to match — **agentm owns `lib/install/` outright**. Closes ADR 0006's lib-sync re-audit trigger.
- **Docs point crickets install at native plugins.** The README "install Crickets" step uses crickets's native one-line installer; `/release`'s `ship-release` graceful-skip message points at `crickets/bootstrap.sh` / `claude plugin marketplace add` instead of the deleted `crickets/install.sh`.

### Internal

- **V4 verification battery.** New `scripts/verify-v4.sh` — a one-shot scratch-vault integration check for the #23 auto-orchestration push surface (29 checks; hermetic; self-cleaning; never touches a real vault). New `scripts/check-all.sh` — the standard local gate battery (unit suite + every `check-*` gate + verify-v4 in one command, with a PASS/FAIL table). verify-v4 wired into the Linux + Mac CI workflows; `wiki/reference/CI-Gates.md` + `AGENTS.md` document the battery + how to grow it.

### Cross-references

- **crickets v3.0 #40** (native-plugins consolidation) — the cross-repo effort this is agentm's half of; paired with crickets's clean break (deleting its bespoke install machinery in favor of native plugins).
- [agentm v4.13.1](https://github.com/alexherrero/agentm/releases/tag/v4.13.1) — the prior release (auto-orchestration fast-follows).

## [v4.13.1] — 2026-06-01 — Auto-orchestration fast-follows: concurrency + the adapt loop

**PATCH.** Three fast-follows on the v4.13.0 push-surface, found in a post-release sweep before moving on.

### Fixed

- **Atomic state writes (concurrency-safety).** `auto_orchestration.save_state` wrote the **shared** `<vault>/_meta/auto-orchestration-state.json` with a plain `write_text` — but that file is read+written by every repo/agent against the one shared vault, and the operator runs concurrent agents. A reader could catch a torn/partial write and degrade to an empty shape (a lost cooldown → a spurious re-fire). Now writes to a pid-unique temp + `os.replace` (atomic on POSIX **and** Windows), so a reader only ever sees a complete file. Verified under 4 concurrent writers — 0 torn reads.

### Added

- **The idle chain's staged adapt candidates now surface.** The idle chain stages Pass-1 candidates under `_meta/skill-discovery-cache/adapt-state/` — but nothing told you they were there, so the discover→adapt→**evaluate** loop staged into a black hole (Pass-2 never prompted). The SessionStart briefing now reports *"N skill candidate(s) staged for adapt-evaluation (`/memory adapt-skills`)"*, counting only candidates without a watchlist entry yet so the count **clears as you evaluate**. The `adapt-evaluator` contract now deletes the consumed Pass-1 scratch JSON after judging — so LOW-dropped candidates clear too, and a latent "re-judge every LOW candidate each run" inefficiency is closed.

### Changed

- **`memory-reflect-stop/hook.md`** brought in line with the `.sh`. The doc still described the long-superseded task-3 "mines but does NOT save" scaffold; in reality the hook has *routed* (HIGH → canonical paths, MEDIUM/LOW/ideas → `_inbox/`) since task 5, and gained the V4 #23 `.reflected` phase-dispatch **dedup guard** so a session is never reflected twice.

### Internal

- +6 tests (auto-orchestration 27 · briefing 36); full suite **556** green, 4-OS. Adversarial review: NO ISSUES FOUND (empirically verified the atomic write under 4 concurrent writers + the staged-count shifted-state snapshot transitions).

### Cross-references

- Fast-follows on [agentm v4.13.0](https://github.com/alexherrero/agentm/releases/tag/v4.13.0) — V4 #23 auto-orchestration.

## [v4.13.0] — 2026-06-01 — Auto-orchestration: the memory push-surface (V4 #23)

**MINOR.** The AgentM memory skills were a *pull surface* — you had to remember to run recall, reflect, discover-skills, adapt-skills, and the watchlist by hand, so pending work piled up unseen. This release turns them into a **push surface**: open a session and the system already tells you what needs attention; during idle time it runs the right memory chains itself; at phase boundaries it reflects and refreshes. It never blocks a session, never nags (cooldowns plus a "only when state shifted since you last saw it" guard), and never acts on its own — every adoption or write stays operator-gated. Hook/file-based and cross-host (DC-1), entirely **agentm-native** (DC-3: crickets carries zero AgentM crossover now). This is the last open V4 item — the foundation finish. Single-repo release. The default thresholds and cooldowns are a first guess; the real-use dogfood on the operator's own vault calibrates them.

### Added

- **SessionStart pending-state briefing** (`orchestration_briefing.py`) — on session boot, a tight 1–3 line block surfaces what's piled up: `_inbox/` over threshold · `_skill-watchlist/` HIGH-pending count · `_idea-incubator/` entries in research · GC-eligible idea-ledger items. Emits ONLY when something shifted since it was last shown AND the cooldown allows; appended to the `memory-recall-session-start` hook after the always-load recall; non-blocking (any error → empty briefing, never wedges boot).
- **Idle-time orchestration chain** (`orchestration_idle.py`) — the `memory-reflect-idle` hook fires a cooldown-gated chain during idle time: reflect-corpus (≤5 unseen sessions, `--max-batches 1`) → discover-skills (cadence-checked) → adapt-skills Pass-1 (stages ≤3 candidates, `--limit 3`). Run **detached** so it never blocks or gets killed at the hook's 30s SessionStart timeout; results surface the next session via the briefing. Pass-2 (adapt-evaluator) stays operator-gated — a hook can't dispatch a sub-agent.
- **Phase-integration auto-dispatch** (`orchestration_phase.py`, via a new `harness_memory.py phase-dispatch` subcommand) — after `/work` commits a task, reflect the just-finished session (**dedup-guarded** against the `memory-reflect-stop` hook via the `.reflected` session marker, so a transcript is never reflected twice; works cross-host including Antigravity, which has no Stop hook); after `/release`, refresh the skill surfaces (index-skills + discover-skills, cadence-checked). Wired into the `/work` and `/release` phase specs (§9b), config-gated and non-blocking — extends, doesn't duplicate, the V4 #8 phase context dispatcher.
- **Two SessionStart nudges**, riding the same briefing block (one consolidated notice): **promote-suggest** — an idea surfaced ≥3× in the Ideas ledger → "consider `/memory promote`"; **stale-promotion safety-rail** — `_skill-watchlist/` entries marked `promoted` for >30 days without action → "author the skill or dismiss."
- **Operator-tunable config + runtime state** (`auto_orchestration.py`, stdlib-only) — `<vault>/personal-private/auto-orchestration-config.md` (thresholds · cooldowns · per-chain toggles in a ` ```settings ` fence; auto-seeded once, a re-seed never clobbers operator edits) and `<vault>/_meta/auto-orchestration-state.json` (per-chain last-fire cooldowns + the last-shown snapshot that drives the anti-fatigue guard).

### Changed

- **`adapt-evaluator` sub-agent moved crickets → agentm** (`harness/agents/`), completing the memory-surface consolidation begun in V4 #36 — the whole push-surface is now agentm-native. The paired crickets removal + stale-catalog cleanup already landed on crickets `main` (ships with crickets' next release).
- **`memory-reflect-stop` hook** gained a dedup skip-guard (`.sh` + `.ps1`): if a phase-dispatch already reflected the session (the `.reflected` marker is present), Stop skips — the two cooperate so a session is reflected exactly once.

### Internal

- New scripts: `auto_orchestration.py`, `orchestration_briefing.py`, `orchestration_idle.py`, `orchestration_phase.py` + the `harness_memory.py phase-dispatch` bridge; `adapt_skills.py` gained `--limit N` (bounds per-pass GitHub-enrichment cost). **84 tests across 4 new test files** (auto-orchestration 25 · briefing 31 · idle 12 · phase 16); full suite 549 green, 4-OS. Every code task passed an adversarial review that caught a real defect — a `UnicodeDecodeError`-escapes-catch crashing the hook on non-UTF-8 state/config, a clear-then-refill anti-fatigue suppression hiding live pending work, a wrong-session-under-concurrency reflect that burned the shared cooldown — each fixed and regression-tested.

### Deferred

- **Pass-2 auto-dispatch from the idle chain** — the adapt-evaluator sub-agent stays operator-gated (hooks can't dispatch sub-agents); the idle chain stages candidates + surfaces the count, and the evaluate hand-off rides the phase-dispatch / nudge where dispatch is operator-gated.
- **The Anthropic Workflow / mid-conversation-system-message hybrid** (DC-5) — a post-V4 research follow-up: analyze whether hooks-for-triggers + Workflow-for-in-session-fan-out optimizes the orchestration.

### Cross-references

- ROADMAP-V4 item **#23** — auto-orchestration (the last open V4 item; foundation finish).
- [agentm v4.12.0](https://github.com/alexherrero/agentm/releases/tag/v4.12.0) — the immediately prior release (cross-surface vault access).

## [v4.12.0] — 2026-06-01 — Cross-surface AgentM vault access (V4 #22)

**MINOR.** Until now your AgentMemory vault was only readable natively by Claude Code (via its SessionStart hooks). This release makes the vault readable from **every agent surface you use** — Claude.ai, Claude Desktop, and Antigravity — so each one already knows your conventions, projects, and decisions without you re-explaining them every session. The mechanism is **configure-don't-build**: one canonical, paste-anywhere context payload plus thin per-surface wiring; no new MCP server, API, or daemon. Read-only v1 for the chat surfaces; the filesystem working agents you run (Claude Code, Antigravity) may write. Single-repo release; crickets untouched. Every surface is operator-dogfood-validated — Antigravity confirmed on **both** the Antigravity CLI and the Antigravity IDE.

### Added

- **Canonical context payload** (`templates/agentmemory-context.md`) — the one paste-anywhere doc that teaches any surface how to use the vault: per-surface path resolution, the folder map, read-priority order, the entry-reading conventions, and the surface-scoped read/write posture. A self-describing copy lives at `<vault>/_meta/how-to-use-agentmemory.md` so an agent that reaches the vault finds its own usage instructions.
- **Claude.ai** reads the vault via the Google Drive connector (whole-Drive *search*; the payload scopes it to `AgentMemory/`). Dogfood-validated: a fresh chat searched Drive, read `_always-load/`, and answered a convention question unprimed.
- **Claude Desktop** reads the vault via a local **filesystem MCP server** pointed at the vault (Claude-Code-grade navigation, no Drive dependency). Dogfood-validated.
- **Antigravity — per-project rule.** `adapters/antigravity/rules/agentmemory-context.md` (`trigger: always_on`) installs into a project's `.agents/rules/` and loads vault context every session — no manual paste.
- **Antigravity — global rule (user-scope).** `install.sh --scope user` (and `install.ps1 -Scope user`) now idempotently merge the payload into **`~/.gemini/GEMINI.md`** (Antigravity 2.0's global rules file) as a marker-delimited managed section, so Antigravity picks up the vault in **every** workspace with no per-project install — parity with how `--scope user` installs the Claude Code adapter to `~/.claude/`. New `scripts/merge-managed-section.py` does the idempotent create/append/replace-in-place merge, preserving the operator's own GEMINI.md content; gated on `~/.gemini/` already existing.

### Changed

- **Antigravity adapter migrated `.agent/` → `.agents/`** — the Antigravity 2.0 workspace default (per the official rules-workflows docs). Both installers now lay the adapter (rules/workflows/skills) under `.agents/`, and `--update` wipes any legacy `.agent/` tree. `.agents/rules` is doc-confirmed; `.agents/workflows` is inferred from the dir-wide rename.
- **`doctor` is now host-aware.** The canonical doctor detects the host from disk (claude-code `.claude/` · antigravity `.agents/` · gemini `.gemini/`), checks that host's paths, and skips hook/SessionStart checks on the hookless hosts. The Antigravity adapter no longer duplicates the shared `doctor`/`migrate-to-diataxis` skills — it reuses the shared `.agents/skills/` delivery, exactly like Gemini (one host-aware source, no collision).
- **Read/write posture is surface-scoped** (replacing blanket read-only): chat surfaces (Claude.ai, Claude Desktop) never write — they suggest entries for the operator to paste; the filesystem working agents the operator runs (Claude Code, Antigravity) may write, following the vault conventions.

### Internal

- `scripts/merge-managed-section.py` + 9 unit tests (idempotency, no-clobber on both sides, position-preserve, frontmatter strip). `check-parity.sh` updated for the deduped Antigravity skill set + the two always-on Antigravity rules; path-asserting gates (`smoke-install-*`, `check-integrity-*`) follow the `.agents/` migration. Wiki: consolidated cross-surface how-to + payload reference + per-surface dogfood results.

### Deferred (not in v1)

- **Gemini, ChatGPT, Codex** — chat-only bots with no live file/search access to the vault (a plain Gemini chat confirmed it *"can't access or browse your live Google Drive files"*); revisit when they gain agentic Drive/file access. Codex deferred until FRIDAY lands.
- **Antigravity dynamic session-start *recall* hook** (vs. the static rule) + the full hook-porting re-audit + the ADR→living-design / documenter-pattern overhaul — folded into a future **crickets** roadmap item (Antigravity 2.0's new file-based JSON hook surface supersedes the old "no hook surface" finding).
- **Connector-based write-back for the chat surfaces** — a distinct v2 problem.

### Cross-references

- ROADMAP-V4 item **#22** — cross-surface AgentM vault access (read-only v1).
- [agentm v4.11.1](https://github.com/alexherrero/agentm/releases/tag/v4.11.1) — the immediately prior release (conflict-merger hotfix), carried forward in this release's history.

## [v4.11.1] — 2026-05-31 — Fix: conflict-merger hook inert on user-scope installs

**PATCH.** The `conflict-merger-session-start` SessionStart hook — the operator-facing half of V4 #26's cross-agent / cross-device conflict detection — was structurally installed and wired but **functionally inert** on the canonical user-scope install. It read the vault location only from the `MEMORY_VAULT_PATH` env var, which Claude Code does not inject into the hook environment on user-scope installs (and which isn't exported by shell profiles or `settings.json`), so the hook silently exited 0 on every real session boot and never ran `detect_conflict_files()`. Surfaced by a targeted `/doctor` probe during operator dogfood. Single-repo release; crickets untouched. Isolated hotfix — cherry-picked off v4.11.0, independent of the in-flight V4 #22 work on `main`.

### Fixed

- **`conflict-merger-session-start` now resolves the vault via `env → .agentm-config.json::vault_path → none`** (bash hook + pwsh twin), porting the `_resolve_vault_path()` fallback already used by `memory-recall-session-start`. With the env var unset, the hook now reads `vault_path` from the on-device install-state config and detects Google Drive `(conflicted copy …)` files at session boot as designed. This is the second hook to hit the env-injection gap; the resolution order is now a standing convention for vault-aware SessionStart hooks (recorded as an ADR 0007 amendment on `main`).

### Internal

- **Regression test `scripts/test_conflict_merger_hook.py`** drives the bash hook as a subprocess with `MEMORY_VAULT_PATH` unset + a fixture `.agentm-config.json` carrying `vault_path`; it fails against the pre-fix hook (silent exit 0, empty stderr) and passes with the fallback. Companion cases cover env-wins, no-vault-anywhere graceful-skip, clean-vault no-notice, and `HARNESS_CONFLICT_MERGER_MODE=off`. Adversarial `/review`: NO ISSUES FOUND. 435 → 440 tests.

### Cross-references

- [agentm v4.11.0](https://github.com/alexherrero/agentm/releases/tag/v4.11.0) — the release this hotfix branches from.
- ROADMAP-V4 item #26 — the cross-agent conflict-detection feature this restores to working order.

## [v4.11.0] — 2026-05-30 — Opt-in `--apply` for personal-notes link-discovery (V4 #43 follow-up)

**MINOR.** v4.10.0's link-discovery audit was strictly read-only — it surfaced suggestions and left the operator to paste `[[wikilinks]]` by hand. This adds an explicit, opt-in `--apply` mode that writes the safe suggestions in for you, used to dogfood the operator's own ~390-note vault (143 links across 64 notes, plus a one-time rename of 25 bracketed-date filenames so those pairs became linkable). The tool stays read-only by default; `--apply` is the operator-directed escape hatch (A3 is satisfied because the operator asks for it). Single-repo release; crickets untouched.

### Added

- **`--apply` mode (`notes_link_discovery.py`).** Writes the suggested links into a marked `## Related` section at the end of each source note. **Backs the whole corpus up first** to `<vault>/_meta/notes-backup-<date>.tar.gz` and refuses to apply if the backup fails; prints the `tar xzf …` revert command. **Idempotent** — re-running merges into the one marked section, never duplicates it. Only writes wikilink-safe targets (skips bracketed/`|`/`#`/`^` names) the note doesn't already link, in both directions. `plan_apply` / `apply_links` / `backup_corpus` / `_split_related` are the pieces; +9 tests.

### Internal

- **Feedback-loop fix.** The TF-IDF / embedding scoring body now excludes the agent's own `## Related` section, so injected `[[link]]` text can't inflate similarity and surface ever-more pairs on the next run — without this, `--apply` was not idempotent on clustered note series (`note.links` is still parsed from the full body, so dedup still sees applied links).
- **Adversarial review caught destructive data loss.** `_split_related` originally detected the agent block by a bare substring search for the marker, so a note that merely *mentioned* the tool in prose — or carried a human-authored `## Related` — had its prose truncated and the human section clobbered on `--apply`. Now the agent block is anchored to its actual `%% … %%` Obsidian-comment line; a prose mention or a human `## Related` is preserved and the new section appended below. Regression-tested.
- **+9 tests** (`scripts/test_notes_link_discovery.py`): read-only-by-default, backup-before-write, idempotent/no-double-section, merge-into-existing, skip-already-linked, no-feedback-loop, prose-mention-not-clobbered, split-related-ignores-prose-marker. 426 → 435.

### Cross-references

- [agentm v4.10.0](https://github.com/alexherrero/agentm/releases/tag/v4.10.0) — the read-only audit this adds an opt-in writer to.
- ROADMAP-V4 item #43.

## [v4.10.0] — 2026-05-30 — Personal-notes link-discovery audit (V4 #43)

**MINOR.** The read-only complement to v4.9.0's vault lint. Where `vault_lint.py` checks the agent-shaped `AgentMemory/` entries and **skips** the operator's free-form personal notes, this audits *those skipped notes* for **missing connections between them** — "these two notes look related but aren't `[[linked]]`." The personal-notes corpus is richly written but essentially ungraphed (a handful of ~390 notes carry tags, one has a wikilink, frontmatter is just `title`/`created`/`updated`), so relatedness is content-based. It is strictly **read-only** (DC-1) and strictly **personal↔personal** (DC-2) — a personal note is never link-suggested to an `AgentMemory/` entry, enforced by excluding `AgentMemory/` from the corpus as both source and target. The operator applies suggestions by hand (A3 — these are *his* notes). Single-repo release; crickets untouched.

### Added

- **`harness/skills/memory/scripts/notes_link_discovery.py` — read-only missing-link audit.** Two independent relatedness signals over the personal-notes corpus (the Obsidian root excluding `AgentMemory/`, `.obsidian/`, `.trash`, `.git`): **TF-IDF** lexical overlap (always on) and **embedding** semantic similarity (opt-in `--embeddings`). The TF-IDF path hand-rolls sublinear-tf × IDF over title+body (title double-weighted), L2-normalizes, and cosine-scores via an inverted index (never an O(n²) cross product); the embedding path embeds each note with the memory skill's local BGE model (`embed.py`) and full-pairwise-cosines cached vectors. Already-`[[linked]]` pairs (by stem or relative path) are excluded; CLI `--vault`, `--format json|text`, `--top`, `--min-score`, `--embeddings`, `--mode`, `--embed-min-score`.
- **`--report` mode.** Writes an operator-review markdown report to `<vault>/_meta/notes-links-<date>.md` (mirroring `vault-lint-<date>.md`) — ranked pairs with folder/title, the top shared distinctive terms (the *why*), the score, and **paste-ready bidirectional `[[wikilinks]]`**. The report renders **both signals**: a "Shared-vocabulary (TF-IDF)" section flagging pairs embeddings also confirm (`✓ also semantically related`), plus a "Semantically related (embedding — TF-IDF missed these)" section for the new coverage. The report file is the *only* write the audit ever makes; it refuses any `--out` outside the agent-controlled vault or onto a personal note.
- **Separate personal-notes embedding cache** at `<vault>/_meta/notes-embeddings.json` — content-hash keyed so re-runs only re-embed changed notes (live: ~27s cold → ~2s warm on 392 notes), deliberately **never** the AgentMemory `vec-index.db` (DC-2). Graceful-skips to TF-IDF-only when `sentence-transformers` is absent.

### Internal

- **Clip-noise cleaning (live-dogfood driven).** The personal notes are largely pasted HTML, so the first dogfood saw hex colors (`fffaa5`), CSS tokens (`serif`), and image refs (`image1`) dominating the shared-terms. The tokenizer now strips `<style>`/`<script>` blocks, HTML tags, `{…}` CSS rules, `#hex` colors, image embeds, and URLs, drops hex-id/media tokens, and carries a compact **Spanish** stopword set (the corpus is bilingual) — kept conservative so common words that double as CSS keywords (`family`/`width`/`color`/`times`) are *not* stopworded and a family-history corpus keeps its own vocabulary.
- **Three adversarial reviews, three real fixes.** (1) A `max_df`-band collapse that silently dropped a genuine pair's shared terms on tiny corpora; (2) a severe `--out` hole that would have *overwritten a personal note* (destructive DC-1 violation) — now guarded; (3) a stale-dimension embedding-cache reuse (the documented `EMBEDDING_DIM` 384→1024 upgrade / model swap) that `_cosine_unit`'s `zip` would truncate into false-positive scores — now re-embeds stale-dim entries so the vector set is always uniform (mirrors `vec_index.py`'s dim-rebuild). Each fix shipped with a regression test.
- **Live dogfood (392 notes):** 40 TF-IDF + 16 embedding-only suggestions; 25/40 cross-confirmed. Standout embedding-only finds TF-IDF *structurally cannot* make: the same Stake Conference talk in `[SP]` and `[EN]` (cross-language, cosine 0.988) and a person's Birth/Baptism certificates (same person, different docs).
- **+36 tests** (`scripts/test_notes_link_discovery.py`; the engine lives in the skill dir, tests in `scripts/` so CI's `unittest discover` runs them). 406 → 426. The how-to page runs 14 words over the 600-word soft ceiling — kept intact as a load-bearing worked recipe (two optional signals + the read-only/paste-by-hand flow).

### Cross-references

- [agentm v4.9.0](https://github.com/alexherrero/agentm/releases/tag/v4.9.0) — prior release (the `AgentMemory/`-entry lint this complements).
- ROADMAP-V4 item #43 (bucket ① V4-finish). Deferred follow-ups: real-time / watcher re-embedding (re-run is fine at this corpus size); packaging into the crickets **personal-notes bundle** (V4 ④).

## [v4.9.0] — 2026-05-29 — Agent Memory vault cleanup audit (V4 #33)

**MINOR.** A read-only lint over the MemoryVault + a one-time audit pass. As the vault grew across the V4 arc (~150 agent entries), entries drift off-spec — broken `[[wikilinks]]`, malformed frontmatter, dangling supersede references, unsanctioned keys. `vault_lint.py` surfaces all of it with a suggested fix per finding, and **never touches the vault** — it reports; the operator applies (A3, locked DC-1). Auto-repair stays deferred to V5-5. Single-repo release; crickets untouched.

### Added

- **`harness/skills/memory/scripts/vault_lint.py` — read-only vault lint.** A registry of 9 checks over *agent-shaped* entries (those carrying the `kind`+`status`+`created` frontmatter trio; the operator's intermixed free-form notes are skipped): `required-field`, `kebab-case`, `field-order`, `slug-filename`, `date-format`, `placeholder-value` (an unfilled `a | b | c` option-list left in frontmatter), `schema-drift` (unknown keys), `wikilink-resolution`, `supersede-integrity`. Wikilinks resolve against the **whole Obsidian vault root** (the dir with `.obsidian/`), not just `AgentMemory/`, so cross-vault references (e.g. `[[Ideas]]`) don't false-positive. CLI: `--format json|text`, `--scope`.
- **`--audit` report mode.** Runs all checks and writes a grouped operator-review report (to `--out` or `<vault>/_meta/vault-lint-<date>.md`) — findings collapse by severity → check → identical message, so a key like `domain` across 8 entries is one line + an entry list, not 8 repeats. The report file is the *only* write the lint ever makes; it never mutates an entry.

### Changed

- **`save.py` is the lint's schema source of truth (DC-2).** Added `FRONTMATTER_FIELD_ORDER` / `REQUIRED_FRONTMATTER_FIELDS` constants the lint reuses (a test pins `_build_frontmatter` to the order), and **widened the `group` regex** from a single optional sub-segment to any depth (`^[a-z0-9-]+(/[a-z0-9-]+)*$`) — the live vault had outgrown it with deep groups like `projects/<slug>/decisions`. Backward-compatible.

### Internal

- **Live-dogfood calibration.** Running the lint against the real vault drove three fixes that took findings from 131 → 39 (no false-positive floods): Obsidian-root wikilink resolution, normalizing markdown-escaped `\]]` brackets, and exempting `_index`/`_summary` anchor slugs from the kebab check. An adversarial review then caught a contained false-negative (the supersede "still active" warn not resolving a stem reference) — fixed + regression-tested.
- **+26 tests** (`scripts/test_vault_lint.py`; the lint lives in the skill dir but its tests live in `scripts/` so CI's `unittest discover` runs them). 380 → 406.

### Cross-references

- [agentm v4.8.0](https://github.com/alexherrero/agentm/releases/tag/v4.8.0) — prior release.
- ROADMAP-V4 item #33. Deferred follow-ups: auto-fix / self-healing (→ V5-5); idea-incubator `_summary.md` + `Ideas.md` bespoke-shape lint; scheduled/unattended runs (→ V6); and a personal-notes link-discovery audit (→ V4 #43).

## [v4.8.0] — 2026-05-29 — Auto-detect + auto-configure on first session (V4 #32)

**MINOR.** The capstone of the global-install arc (#30 → #35 → #39): the first conversation in a repo the harness hasn't seen now configures itself instead of needing a manual setup script. A quiet SessionStart nudge offers to configure an unconfigured project; on request a deterministic engine scans the repo against 10 rules and proposes a **default-all-enabled** config with a per-skill/per-hook *rationale* (why each is relevant to THIS repo); on approval the enablement block is written to `project.json` — **not** `features.json`, which stays the governed verification ledger (locked DC-1). Detection never gates which skills/hooks are present; it surfaces why each is on so the operator can make an informed opt-out. Single-repo release; crickets unaffected.

### Added

- **`scripts/detect_project.py` — deterministic auto-detect engine.** 10 side-effect-free rule functions `(cwd) -> Optional[RuleMatch]` over a default-all-enabled baseline: `R-wiki`→diataxis-author, `R-changelog` (CHANGELOG + a language manifest)→ship-release, `R-dependabot`→dependabot-fixer, `R-pii` (`.env*`)→pii-scrubber, `R-tests`→evidence-tracker, `R-harness` (`harness/phases/`)→**bypass verdict**, `R-pkg-scripts`→kill-switch+steer, `R-vault-content`→memory + memory hooks, `R-design`→design, `R-non-coding`→V5 stub. CLI `--format json|text` (text renders the operator-facing a/b/c propose-config block).
- **`/setup` detect → propose → approve → write flow.** New §0 of the setup phase spec (`harness/phases/01-setup.md`) runs detection first; on approval writes the enablement block to `project.json` + registers the repo + creates the vault `_index.md` + offers an `AGENTS.md` `vault_slug:` line; on skip writes `.agentm-no-register`. Mirrored as constraint 0 across all three setup adapters (claude-code / antigravity / gemini).
- **SessionStart configure-nudge.** `harness-context-session-start.{sh,ps1}` gains an else-branch nudge: when vault state doesn't resolve and the cwd is an unconfigured git repo (gated by `project_config.py should-nudge`), it emits a one-line "New project — run /setup --detect" prompt instead of staying silent. Fires until the repo is registered or `.agentm-no-register` is dropped.

### Changed

- **`project.json` gains an additive enablement block** (`type`/`skills`/`hooks`/`registered_at`/`registered_via`/`operator_overrides`/`last_redetect_at`). The merge-writer preserves the pre-existing `vault_project`/`github`/`env` keys and routes through the `.project-mode`-aware `write_state_file` so it never clobbers vault state on local-mode projects. `features.json` is untouched — it stays the verification ledger flipped only at `/release` (DC-1).

### Internal

- **`scripts/project_config.py`** — pure functions (`build_enablement_block`, `merge_enablement`, `apply_override`, `is_registered`) + I/O (`load_project_json`, `write_config`, `register`) + CLIs (`is-registered`, `should-nudge`, `register`). `should-nudge` encapsulates the whole nudge gate in testable Python; the hook only emits.
- **Adversarial-review fix (pre-release).** `write_config` originally wrote unconditionally to the vault path while `load_project_json` reads through the `.project-mode`-aware path — a data-loss bug that dropped `github`/`env` on local-mode projects. Routed the write through `write_state_file` so read and write share one target; `should-nudge` also now accepts a `.git` **file** (git worktree/submodule), not just a dir.
- **+40 tests** (340 → 380): `test_detect_project.py` (23), `test_project_config.py` (13 incl. 2 regression), `test_harness_context_hook.py` (+4 nudge cases).

### Cross-references

- [agentm v4.7.0](https://github.com/alexherrero/agentm/releases/tag/v4.7.0) — prior release; v4.8.0 builds the auto-detect capability on top of the hardened user-scope install.
- ROADMAP-V4 item #32; design-prep `07b-auto-detect-rules.md`; HLD [device-wide-architecture.md](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/device-wide-architecture.md) § "Auto-detect bootstrap on first session".

## [v4.7.0] — 2026-05-29 — Installer + hooks robustness batch (orphan-symlink reaping, cross-scope path resolution)

**MINOR.** Bundles the eight installer/hooks-hardening commits accumulated since v4.6.1, surfaced and closed during a `crickets` dogfood `/doctor` audit. The marquee change is **orphan-symlink reaping** on user-scope source-mode installs (a `feat:`, hence the minor bump); the rest are robustness fixes — cross-install-scope memory-skill path resolution (the V4.7 silent-broken `memory-recall` shape), Windows path-normalization for the reaper, user-scope `telemetry.sh` seeding, and a fix so the installer stops symlinking loose canonical specs under `harness/skills/` as inert skills. Ships alongside the companion [crickets v2.1.2](https://github.com/alexherrero/crickets/releases/tag/v2.1.2) (gitignores `.harness/` so the session-marker can't leak into that public repo).

### Added

- **Orphan-symlink reaping on user-scope source-mode install** ([`8c5af42`](https://github.com/alexherrero/agentm/commit/8c5af42)) — `install.sh` now reaps dangling symlinks under `<prefix>/{agents,commands,skills,hooks,scripts}/` that point into a source clone whose target file was deleted. Intentionally narrow: only touches symlinks (never operator-placed real files), only those pointing into a known clone, only when the target is genuinely absent — live symlinks and external/operator symlinks are left alone.

### Changed

- **Installer stops symlinking loose `.md` specs under `harness/skills/`** ([`3f0f56c`](https://github.com/alexherrero/agentm/commit/3f0f56c)) — `symlink_targets_for_clone` treated loose `<name>.md` siblings (e.g. `doctor.md`, `migrate-to-diataxis.md`) as installable "single-file skills" and symlinked them into targets, but Claude Code loads skills as `<name>/SKILL.md`, so a top-level `skills/<name>.md` is inert and only littered installs with duplicate spec symlinks. Now maps dir bundles only; the loose specs stay as repo docs.
- **`memory-recall` hook resolves `recall.py` across install scopes** ([`a79f9f6`](https://github.com/alexherrero/agentm/commit/a79f9f6)) — pre-fix the hook hardcoded a project-scope relative path and assumed `MEMORY_VAULT_PATH` was injected into the hook env; neither held on user-scope installs, so the hook exited 0 emitting nothing despite always-load entries in the vault. Now resolves the memory-skill path across project/user scopes.
- **`_reap_orphan_symlinks` path normalization for Windows** ([`b2a922d`](https://github.com/alexherrero/agentm/commit/b2a922d)) — the reaper's broken-symlink-target comparison used naive `str.startswith`, which silently no-op'd on Windows (extended-path prefix asymmetry: `\\?\C:\…` on the clone root vs plain `C:\…` on the resolved target). Added `_normalize_path_str` / `_path_under` so orphans actually get reaped cross-platform.
- **`telemetry.sh` seeded at user scope** ([`f8a356d`](https://github.com/alexherrero/agentm/commit/f8a356d)) — `install.sh` now seeds `<prefix>/scripts/telemetry.sh` (the multi-project usage scanner) on user-scope installs, and a stale doctor Task-9 stub was dropped.

### Internal

- **Regression + cross-platform test coverage** ([`73ae161`](https://github.com/alexherrero/agentm/commit/73ae161), [`7023340`](https://github.com/alexherrero/agentm/commit/7023340), [`3f0f56c`](https://github.com/alexherrero/agentm/commit/3f0f56c)) — neutral Windows path fixtures (avoid the `C:\Users\<name>` shape the PII guard flags), a "tests-are-sacred" rule-5 clarification, and a new `HarnessSkillsMappingTests` asserting loose `.md` siblings under `harness/skills/` are not mapped while dir bundles are.
- **`.checksums.txt` regenerated** ([`b086207`](https://github.com/alexherrero/agentm/commit/b086207)) — lib-parity sync to crickets.

### Cross-references

- [crickets v2.1.2](https://github.com/alexherrero/crickets/releases/tag/v2.1.2) — companion release; gitignores `.harness/` (the `memory-recall-session-start` marker carries a personal transcript path, and crickets is public).
- [agentm v4.6.1](https://github.com/alexherrero/agentm/releases/tag/v4.6.1) — the prior release; v4.7.0 continues its user-scope-install hardening.

## [v4.6.1] — 2026-05-28 — Installer hook-wiring repair + harness-context hook + doctor wiring probe (V4 #39)

**PATCH.** Single-repo release; crickets stays at v2.1.0 (it received a byte-identical `lib/install/python/install_state.py` sync via [`ebf92fa`](https://github.com/alexherrero/crickets/commit/ebf92fa) but **no release tag** — lib-parity only). Fixes a v4.5.1/v4.6.0 **installer regression**: `install.sh --scope user` dropped hook dirs into `~/.claude/hooks/<name>/` but never merged their `settings-fragment-bash.json` into `~/.claude/settings.json`, so `settings.json` had no `hooks` block and **none of the 10 installed hooks fired on any device**. (Surfaced when the agent missed a vault-resident `PLAN.md` because no SessionStart hook was wired to surface it.) The semver bump is PATCH — the regression fix is the load-bearing change; the new hook + doctor probe ride along as bundled improvements.

### Added

- **`harness-context-session-start` hook** ([`db5e6e0`](https://github.com/alexherrero/agentm/commit/db5e6e0)) — new user-scope SessionStart hook. Reads the event's `cwd`, resolves the active project's vault `PLAN.md` + `progress.md` via `harness_memory.py vault-state-path`, and injects a 4-line context block at session boot — **only when both files exist** (silent no-op otherwise; 500ms budget; `set -uo pipefail`, never blocks boot). Surfaces "this project's plan lives at `<vault path>`" automatically in every project, closing the gap that motivated the release. pwsh twin included.

### Changed

- **`install.sh --scope user` now merges hook fragments + absolutizes paths** ([`0baf142`](https://github.com/alexherrero/agentm/commit/0baf142)) — the user-scope install walks the installed `<prefix>/hooks/*/` dirs and merges each `settings-fragment-bash.json` into `<prefix>/settings.json`, rewriting the command to the absolute user-scope dir layout `bash <prefix>/hooks/<name>/<name>.sh`. `scripts/merge-settings-fragment.py` gained a `--command` override for the absolutization (idempotent re-merge by the rewritten command).
- **`/doctor` hook-wiring check** ([`110fe9d`](https://github.com/alexherrero/agentm/commit/110fe9d)) — replaced the false-clean "absent hooks block is OK — `--hooks` opt-in" with a 7-row truth table: hook dirs on disk + no `hooks` block now reports **`[FAIL] N hooks installed but not wired — re-run install.sh`** (the regression), plus broken-command-path / partial-merge / missing-config / missing-fragments cases. Adds a `--live` synthetic SessionStart probe. Mirrored in the canonical `harness/skills/doctor.md`.

### Internal

- **`.agentm-config.json` gains an additive `fragments: [{path, sha256}]` field** ([`0baf142`](https://github.com/alexherrero/agentm/commit/0baf142)) — records each merged settings fragment for `install-state-sync` drift detection. No `schema_version` bump (schema v2 stays valid; field optional). `lib/install/python/install_state.py` `persist` exposed via a new `--fragments-file` CLI flag (synced byte-identical to crickets).
- **+18 unit tests** (312 → 330 per OS workflow): `test_merge_settings_fragment.py` (8), `test_install_state_fragments.py` (6), `test_harness_context_hook.py` (4).

### Backward-compat

- Existing `.agentm-config.json` files without `fragments` keep working; `install.sh` adds the field on the next (re-)install.
- **Operators must re-run `bash install.sh --scope user`** to pick up the fix — the regression left `settings.json` without a `hooks` block, so hooks stay dormant until the installer re-runs (then they fire on the next session restart).

### Cross-references

- [crickets `ebf92fa`](https://github.com/alexherrero/crickets/commit/ebf92fa) — byte-identical `install_state.py` lib-sync (no crickets release).
- [agentm v4.6.0](https://github.com/alexherrero/agentm/releases/tag/v4.6.0) — the release this patches.

## [v4.6.0] — 2026-05-28 — Documenter vault-context resolution (V4 #35)

**MINOR.** Single-repo release; crickets ships the paired HLD update [`5c49095`](https://github.com/alexherrero/crickets/commit/5c49095) (the one crickets-side touchpoint) but stays at v2.1.0 (no crickets release tag). ROADMAP-V4 item **#35** — the documenter-side closure of the V4 #26 state migration. Post-V4 #26 the harness's per-project state lives at `<vault>/projects/<slug>/_harness/`, but the doc-touching customizations still re-derived operator conventions + project decisions from the repo on every invocation. v4.6.0 teaches them to read that context from the vault instead: a new `documenter` recall phase + the `documenter-context` CLI feed a recall bundle (operator conventions + project decisions + locked design calls) to the `documenter` sub-agent and the `wiki-author` / `diataxis-author` skills before they write — so wiki authoring respects the operator's `_always-load/` conventions + the project's `decisions/` without the operator repeating themselves at each doc edit. **This release also folds in v4.5.2** — an installer-probe bugfix surfaced during the task-5 dogfood (see below); no separate v4.5.2 tag was cut.

### Added

- **`documenter` recall phase + `resolve_documenter_context(slug)` + `documenter-context` CLI** ([`da63046`](https://github.com/alexherrero/agentm/commit/da63046)) — `harness_memory.py` gains a `documenter` recall pseudo-phase (`_PHASE_PROJECT_DIRS["documenter"] = ("_index.md", "decisions", "wiki-style")`, added to `_VALID_PHASES` / `_DEFAULT_BUDGETS` / `_RECALL_QUERIES`). `resolve_documenter_context(slug)` returns a structured bundle `{slug, registered, operator_conventions, project_decisions, project_anchor, wiki_style}` (`None` when the vault is unavailable). The `documenter-context` subcommand renders it — `--slug`, `--budget`, `--format text|json`; exit codes `0` (bundle) / `1` (vault unavailable) / `2` (slug not registered).
- **`scripts/vault_probe.py`** ([`158e02b`](https://github.com/alexherrero/agentm/commit/158e02b)) — installer vault-detection ranking + refinement (the v4.5.2-folded fix). `rank_candidates()` ranks `_meta/repos.json` markers above `.obsidian` and suppresses `.obsidian` roots that wrap a repos root; `find_nested_vault()` descends a candidate one level into a nested MemoryVault. Stdlib-only.

### Changed

- **Three doc-touching primitives consume the bundle** ([`fbb5b89`](https://github.com/alexherrero/agentm/commit/fbb5b89)) — the `documenter` sub-agent (canonical `harness/agents/documenter.md` + `adapters/claude-code/agents/documenter.md`) runs a `documenter-context` pre-flight before scanning `wiki/`; the `wiki-author` skill surfaces the bundle in its preview-before-write step; the `diataxis-author` skill routes its operator-convention read through the resolver. All three graceful-skip on rc 1 (vault unreachable) with a one-warn stderr notice + repo-local fallback.
- **Installer first-run vault detection fixed (v4.5.2-folded)** ([`158e02b`](https://github.com/alexherrero/agentm/commit/158e02b) + [`2aac617`](https://github.com/alexherrero/agentm/commit/2aac617)) — `install.sh`'s `_agentm_vault_first_run_prompt` previously used a flat `find -maxdepth 5` that treated the `_meta/repos.json` and `.obsidian` markers equally; on a Google-Drive-shortcut vault the repos.json marker sits below the depth cap while the parent Obsidian app-vault's `.obsidian` matched, so the wrapper was selected — splitting harness state across two roots. The probe now pipes its find output through `vault_probe.py` (rank + refine), keeping the find shallow while recovering a vault nested inside an Obsidian app-vault.
- **Documenter recall budget 4k → 10k + project-first ordering** ([`6090fc4`](https://github.com/alexherrero/agentm/commit/6090fc4)) — the task-5 dogfood showed the 4k budget truncated away the project decisions (31 always-load conventions ~27k tokens). Raised to 10k (overrideable via `HARNESS_RECALL_BUDGET_DOCUMENTER`); the documenter recall now emits project context before always-load via a new `phase_recall(project_first=True)` flag so project decisions survive truncation.
- **ADR 0007 amended** ([`2dccf31`](https://github.com/alexherrero/agentm/commit/2dccf31)) — a `## Amendment 2026-05-28` block documents the documenter phase. It was authored BY the `documenter` sub-agent through the new resolver — a dogfood of the feature it documents.

### Internal

- **+37 unit tests** (275 → 312 per OS workflow): `scripts/test_harness_memory_documenter.py` (19 — resolver + CLI + project-first ordering) + `scripts/test_vault_probe.py` (18 — marker ranking + nested-vault refinement, including the operator's exact bug scenario).
- **Operator-machine vault-root reconciliation** — the dogfood revealed the operator's `vault_path` had been mis-set by the v4.5.1 probe (the parent Obsidian dir vs the nested `AgentMemory/` MemoryVault), which had split harness state across two roots + blinded recall. Corrected on-device (`vault_path` fixed via `agentm_config.py`; split state reconciled into the canonical `_harness/`). The shipped probe bugfix prevents recurrence for fresh installs.
- **HLD updates** — crickets [`5c49095`](https://github.com/alexherrero/crickets/commit/5c49095) adds the V4.7 milestone subsection (`agent-memory-evolution.md`) + the v0.7 Lifecycle entry (`device-wide-architecture.md`), tying the probe fix back to the device-wide doc's "First-run vault detection" design.

### Backward-compat

- **Graceful-skip on vault-unreachable** — all three primitives fall back to pre-v4.6.0 repo-local behavior + a one-warn-per-session stderr notice when the vault isn't mounted (CI, fresh devices). No hard failure.
- **`documenter-context` budget overrideable** via `HARNESS_RECALL_BUDGET_DOCUMENTER`.

### Cross-references

- [crickets `5c49095`](https://github.com/alexherrero/crickets/commit/5c49095) — paired HLD update (V4.7 / v0.7).
- [ADR 0007](wiki/explanation/decisions/0007-auto-context-into-harness-phases.md) + its Amendment 2026-05-28 — the auto-context dispatcher this extends (Q1 budgets + Q3 graceful-skip).
- [agentm v4.1.0](https://github.com/alexherrero/agentm/releases/tag/v4.1.0) — V4 #26 state migration, whose documenter side this closes.

## [v4.5.1] — 2026-05-28 — On-device agentm config + first-run vault detection (V4 #30 follow-up)

**PATCH.** Single-repo release; crickets ships a paired byte-identical [`fe37a96`](https://github.com/alexherrero/crickets/commit/fe37a96) for `lib/install/python/install_state.py` propagation but stays at v2.1.0 (no crickets release tag — lib parity sync only). Closes the V4 #30 promised-but-not-shipped "first-run vault detection" gap surfaced during the v4.5.0 dogfood: `MEMORY_VAULT_PATH` had no source-of-truth file backing it on disk, so every vault-aware script silently graceful-skipped when the env var wasn't exported in a given shell. After v4.5.1, `vault_path` lives in `~/.claude/.agentm-config.json` (the renamed install-state file, schema v2) and the resolver consults it as a fallback when the env is unset. Backward-compat preserved: `$MEMORY_VAULT_PATH` env still wins as override; pre-v4.5.1 installs auto-migrate the legacy `.agentm-install-state.json` filename on first interaction (read-side via the SessionStart hook OR write-side via the next `install.sh` run).

### Fixed

- **Vault path now resolves from on-device config when env is unset** — closes the V4 #30 promised behavior. `harness_memory.py::vault_path()` resolution order: `$MEMORY_VAULT_PATH` env (override) → `<install-prefix>/.agentm-config.json::vault_path` (new — on-device source of truth) → `None` (graceful-skip). Env still wins even when set to a broken path, matching documented "env wins" contract per locked DC-2.
- **6 vault-aware shell scripts** now consult the config-file fallback (previously env-only, refusing to run if `MEMORY_VAULT_PATH` wasn't exported in the current shell): `list-plans.{sh,ps1}`, `rename-vault-personal-projects.{sh,ps1}`, `migrate-harness-to-vault.sh`, `recent-wiki-changes.{sh,ps1}`. Each gained a one-line `agentm_config.py --get vault_path` fallback between the env-check and the error-emit. `repo_registry.py` auto-inherited via `_vault_or_none() → hm.vault_path()`.

### Added

- **`scripts/agentm_config.py`** — new stdlib-only CLI (~190 LOC) for reading/writing fields in `~/.claude/.agentm-config.json` without re-running the full installer. Four mutually-exclusive operations: `--vault-path PATH` (writes after validating target is an existing dir; rc=2 + stderr error on refusal; idempotent silent no-op on same value); `--get FIELD` (prints value to stdout; rc=0 if present, rc=1 silent if absent); `--list` (dumps full JSON); `--unset FIELD` (clears field; refuses `schema_version` as structural). Honors `--install-prefix` CLI → `$AGENTM_INSTALL_PREFIX` env → `~/.claude`. Atomic writes via tmp+`os.replace()`.
- **`install.sh` first-run vault detection** — new `_agentm_vault_first_run_prompt` function invoked after `persist_install_state` succeeds in the `--scope user` path. macOS-only auto-detect via bounded `find -L ~/Library/CloudStorage -maxdepth 5` looking for `*/_meta/repos.json` (V4 #30 plan 1's repo_registry marker) or `*/.obsidian` markers; `.shortcut-targets-by-id` left reachable so Google Drive shortcut-linked vaults resolve. 10s hard timeout via gtimeout/timeout (graceful no-op if neither installed). Prune list: `.Trash*`, `.tmp`, `.fseventsd`, `.Spotlight-V100`. Presents numbered candidate list + manual-entry + skip; reads from `/dev/tty` for pipe compatibility. Hands off to `agentm_config.py --vault-path` for validation + atomic write. Skip conditions (each with one-line stderr notice): `CI=true` env, non-Darwin host, `vault_path` already set without `--force-vault-prompt`.
- **`install.ps1` first-run vault detection skeleton** — new `-ForceVaultPrompt` param + idempotency check via `agentm_config.py --get vault_path`. CI skip parity. Auto-detect deferred for pwsh hosts (Windows + macOS-pwsh): operators see the manual `agentm_config.py --vault-path` instruction.
- **`--force-vault-prompt` / `-ForceVaultPrompt` flag** added to both installers' arg parsing. Re-fires the prompt when `vault_path` is already set; useful after moving the vault to a new mount path.

### Changed

- **Config file renamed `.agentm-install-state.json` → `.agentm-config.json`** + schema v1 → v2. Hard cutover per locked DC-1 (single-operator setup; no breadcrumb stub). Migration is automatic + idempotent:
  - **Read-side** (`scripts/install_state_sync.py::_read_state()` from task 1 / commit [`1f31e62`](https://github.com/alexherrero/agentm/commit/1f31e62)): atomic `os.replace()` of legacy → new on first read.
  - **Write-side** (`lib/install/python/install_state.py::persist_install_state()` from task 4 / commit [`96e566d`](https://github.com/alexherrero/agentm/commit/96e566d)): reads pre-existing `vault_path` from new OR legacy file + preserves across re-install; removes legacy file on persist; writes `schema_version: 2` (replaces `version: 1`) + always-present `vault_path` field (null when unset).
  - Both `agentm-update` launchers (bash + pwsh) + `migrate-to-user-scope.{sh,ps1}` read new filename first, fall back to legacy on pre-v4.5.1 installs.
- **Doctor skill ([`adapters/claude-code/skills/doctor/SKILL.md`](adapters/claude-code/skills/doctor/SKILL.md) + canonical spec)** taught V4 #26 vault-state + V4 #30 user-scope reality (commit [`506007a`](https://github.com/alexherrero/agentm/commit/506007a)). Install-scope detection (project / user / mixed); state-file resolution via `harness_memory.py vault-state-path` ladder; expected sets include `recent-wiki-changes` + `wiki-author`; harness compound skills + crickets primitives become graceful-skip. Output contract gains `scope:` + `state mode:` rows.

### Internal

- **CI auto-discover** — all three OS workflow YAMLs ([`tests-{linux,mac,windows}.yml`](.github/workflows/)) switched from hardcoded `python3 scripts/test_{vault_project,harness_memory}.py` to `(cd scripts && python3 -m unittest discover -p 'test_*.py')`. Closes pre-v4.5.1 CI gap where `test_install_migrate.py` (26 tests from V4 #30 plan 3) and the new `test_install_state_sync.py` + `test_agentm_config.py` were invisible to the OS matrix. **Coverage delta**: 214 → 275 tests run per OS workflow.
- **Test sandbox** — `scripts/test_harness_memory.py` gains module-level `setUpModule` / `tearDownModule` setting `AGENTM_INSTALL_PREFIX` to a tmp dir. Otherwise tests that assert "MEMORY_VAULT_PATH unset → vault_path() == None" would fail on operators whose real `~/.claude/.agentm-config.json` has `vault_path` set (the post-task-4 dogfood state). Hermetic without re-architecting every test.
- **Probe-filter iterations from operator smoke** — task 4's interactive vault prompt got two follow-up patches based on real-vault dogfood. Commit [`eed4f6c`](https://github.com/alexherrero/agentm/commit/eed4f6c) added prune predicates for `.Trash*` / `.tmp` / `.fseventsd` / `.Spotlight-V100` to suppress false-positive candidates. Commit [`7c57085`](https://github.com/alexherrero/agentm/commit/7c57085) walked back the `.shortcut-targets-by-id` prune (it's where Google Drive serves shortcut targets — pruning it made shortcut-linked vaults invisible) and added `-L` to `find` for general symlink following.
- **PII guardrail saves** — pre-push hooks caught two operator-path leaks before they landed on remote: commit [`8546e7a`](https://github.com/alexherrero/agentm/commit/8546e7a) scrubbed an operator-home test-fixture path (replaced with `/srv/test-vault`); a `/Users/<name>/Obsidian/MyVault`-shaped docstring example in `install_state.py` got genericized to `/path/to/Obsidian/MyVault` mid-task-4.
- **Windows tilde-expansion test skipped** ([commit `758aa01`](https://github.com/alexherrero/agentm/commit/758aa01)) — `os.path.expanduser` uses `USERPROFILE` on Windows, not `HOME`, so the env-override pattern two bonus tests used (in `test_agentm_config.py` + `test_harness_memory.py`) is POSIX-only. Production code is unaffected — the resolver delegates to `os.path.expanduser()` which handles the platform difference internally; the gap is only in test setup. Skipped via `@unittest.skipIf(os.name == "nt", ...)`.
- **lib parity propagation** — `bash scripts/sync-lib.sh` after `install_state.py` v2 update; crickets received the byte-identical copy via [`fe37a96`](https://github.com/alexherrero/crickets/commit/fe37a96).

### Backward-compat

- **`$MEMORY_VAULT_PATH` env still wins** as override — operators who already export the var upstream of their sessions see ZERO behavior change.
- **Legacy filename auto-migrates** on first interaction. No operator action required for pre-v4.5.1 installs.
- **`read_install_state()`** reads new path first + falls back to legacy without migration on disk (the migration happens on the next `persist_install_state()` call or via the SessionStart hook).
- **`agentm-update` launchers** (bash + pwsh) read new path, legacy fallback. Pre-v4.5.1 installs continue to update cleanly until their next `install.sh` run migrates them.
- **Hard cutover, no breadcrumb** per locked DC-1: when the new filename is created, the legacy filename is unconditionally removed. No `.deprecated-renamed-to-config-json.txt` stub left at the old path. Single-operator setup; no contributor onboarding case to coddle.

### Cross-references

- [crickets `fe37a96`](https://github.com/alexherrero/crickets/commit/fe37a96) — paired byte-identical `lib/install/python/install_state.py` sync
- [agentm v4.5.0](https://github.com/alexherrero/agentm/releases/tag/v4.5.0) — V4 #30 plan 3 close-out; this patch closes the trio's promised-but-not-shipped first-run vault detection
- [agentm v4.3.0](https://github.com/alexherrero/agentm/releases/tag/v4.3.0) — V4 #30 plan 1 introduced the install-state file this patch renames + extends
- ADR 0001 (stdlib-only Python preserved)
- ADR 0012 § 6 (the dotfiles repo's invisibility policy preserved)

### Deferred (out of scope for this patch)

- **Env-var consolidation for other AGENTM_* / HARNESS_* knobs** (`AGENTM_INSTALL_PREFIX`, `AGENTM_WIKI_RECENT_DAYS`, `HARNESS_RECALL_BUDGET_*`, `HARNESS_AUTO_SAVE_CONFIDENCE_THRESHOLD`) — they all degrade gracefully with their defaults; the vault path was the only load-bearing env that lacked an on-device source of truth.
- **Windows + Linux auto-detect** for the installer first-run prompt — macOS-only per locked DC-7. Non-macOS operators get the manual `agentm_config.py --vault-path` instruction.
- **Slash-command wrapper** around `agentm_config.py` (e.g. `/config vault-path <path>`) — deferred to v4.6.x if operator usage shows the script-only path is friction.
- **Auto-promote `$MEMORY_VAULT_PATH` env into config file on first-seen** — adds state-mutation surface; defer until a real need appears. Operators can run `agentm_config.py --vault-path "$MEMORY_VAULT_PATH"` once if they want to migrate from env-only to config.
- **HLD subsection** — per `[[hld-evolution-update-on-major-release]]`, PATCH releases don't earn HLD updates. v4.6.x HLD subsections will fold v4.5.1's existence into their narrative naturally.

## [v4.5.0] — 2026-05-27 — Migration tooling + opt-out documentation (V4 #30 plan 3 of 3 — closing)

**MINOR.** ROADMAP-V4 item #30 (plan 3 of 3 — **CLOSING**). Single-repo release; crickets unaffected at v2.1.0 (lib/install propagates byte-identical via `sync-lib.sh` but no crickets release this plan). **Closes the V4 #30 trio**: plan 1 ([v4.3.0](https://github.com/alexherrero/agentm/releases/tag/v4.3.0) paired with [crickets v2.1.0](https://github.com/alexherrero/crickets/releases/tag/v2.1.0)) shipped `--scope user` install + `repo_registry` vault-backed primitive + auto-stay-in-sync; plan 2 ([v4.4.0](https://github.com/alexherrero/agentm/releases/tag/v4.4.0)) shipped wiki I/O codification + cross-repo views; **plan 3 (this release)** ships the automated + reversible migration tooling for non-operator users + opt-out documentation for the legitimate `--scope project` cases. See [HLD V4.6 subsection](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/agent-memory-evolution.md#v4-release-milestones) for the architectural arc + trio close-out narrative.

### Added

- **`lib/install/python/install_migrate.py`** — new stdlib-only primitive (~530 LOC) that powers the migration tool. Pairs with `install_symlinks.py` (forward direction; from plan 1) to provide the REVERSE direction: detect what's under `<target>/.claude/{skills,hooks,agents,commands}/` + classify each entry against source-clone canonical paths via SHA256 compare. Four classifications (DC-4): `safe_to_migrate` (byte-identical → safe to remove from per-project); `already_symlinked` (target is symlink → no-op); `operator_edited` (SHA differs from source → conflict; skip-with-warn by default, `--force` migrates with backup); `unrecognized` (no source mapping → operator content, leave alone). Five public functions: `classify()` · `apply()` · `rollback()` · `cleanup()` · `inverse_mapping_for_clones()`. Dir bundles (skill bundles, hook bundles) hashed via sorted `(rel_path, file_sha256)` line concatenation with **dotfile-skip policy** (mandatory for macOS parity — Finder `.DS_Store` would otherwise leak into bundle hash + force every macOS user into false `operator_edited` classifications). `.agentm-migrate-record.json` schema v1 at `<target>/` (NOT under `.claude/` — survives cleanup); three action kinds (`safe_to_migrate`, `force_migrated` with `backup_path` under `.agentm-migrate-backup/`, `operator_edited_skipped` with optional `backup_collision: true` flag); atomic JSON write via tmp+replace; merge-on-rerun keyed by `(rel_path, kind)` tuple.

- **`scripts/migrate-to-user-scope.sh`** + **`scripts/migrate-to-user-scope.ps1`** — operator-facing CLI (bash ~265 LOC + pwsh twin ~280 LOC). Preview-by-default; full flag surface: positional `<target>` (default cwd) · `--apply` / `--rollback` / `--cleanup` (mutually exclusive) · `--force` · `--no-register` · `--registry-slug NAME` · `--agentm PATH` / `--crickets PATH` · `--yes` / `-y` · `--ci-override` · `--help`. Apply chain: classify → confirm (unless `--yes`) → `install_migrate apply` → `bash install.sh --scope user` (idempotent `~/.claude/` populate) → `repo_registry register <slug>` (unless `--no-register`; slug inferred from `<target>/.harness/project.json` `vault_project` / `slug` field, falls back to `basename`). **CI guard**: refuses when `$CI=true` env detected unless `--ci-override` passed — CI runners use per-project installs by design per locked DC-10. **4-state detection** inside both CLI scripts: `no-claude` / `pre-v4.3` / `explicit-project` / `already-user`; state 1+4 early-exit bypassed when `--rollback` or `--cleanup` is set.

- **`scripts/test_migrate_fixture.sh`** — end-to-end smoke runner (~200 LOC bash). `mktemp -d` fixture auto-cleaned via trap; populated from real source clones with 2 agents + 2 commands + 2 skill bundles + 1 hook bundle + 1 deliberately operator-edited file + 1 operator-only file. **Exercises 8 lifecycle steps**: preview · apply (skip operator_edited + unrecognized) · idempotent re-apply · rollback · `--apply --force` migrates with backup · rollback restores backup preserving operator-edit marker · fresh apply for cleanup setup · `--cleanup` removes empty install subdirs after shape-agnostic verification. All 8 steps pass locally. **Fixture-only per locked DC-8** — operator's 3 repos already migrated in plan 1 task 11; no mid-build operator-machine dogfood this plan.

- **`scripts/test_install_migrate.py`** — 26 unit tests covering classify (×6) · apply (×6) · rollback (×6) · cleanup (×4) · inverse-mapping round-trip (×2) · dotfile-noise SHA stability (×1) · backup-collision rerun semantics (×1). Brings project total to **212 unit tests** (186 baseline + 26 new).

- **`wiki/how-to/Use-Per-Project-Install.md`** — new Diátaxis how-to (NOTE block with Goal + Prereqs; numbered Steps). Documents when to deliberately stay on `--scope project`: CI runners (ephemeral environments); shared dev environments (multi-user host); multi-developer dotfiles patterns (per-repo `.claude/` checked into git). Step-by-step: invoke `bash install.sh --scope project <target>` explicitly; verify install-state.json shows `mode=project`; document the choice in project AGENTS.md to prevent future-operator reflex-migration.

- **`wiki/reference/Migration-Tool.md`** — new Diátaxis reference (Quick Reference table; tables-first). Full flag-by-flag for `migrate-to-user-scope.{sh,ps1}` · 4-state matrix · classification matrix with apply / apply-force behavior columns · `.agentm-migrate-record.json` schema v1 with field reference + action-kind table · exit code table.

- **`wiki/Home.md` + `wiki/_Sidebar.md`** updated with surface entries for both new pages.

### Changed

- **`lib/install/python/install_symlinks.py`** — `_symlink_targets_for_clone` renamed to public `symlink_targets_for_clone` (drop leading underscore + extended docstring). Single source of truth for the install-prefix ↔ source-clone mapping consumed by BOTH `install_symlinks.symlink_customizations` (forward direction) AND `install_migrate.inverse_mapping_for_clones` (inverse direction; computed at call time — no parallel table, two directions can never drift). Pure refactor; behavior identical.

- **`lib/install/.checksums.txt`** bumped 6 → 7 entries to include the new `python/install_migrate.py`. `bash scripts/sync-lib.sh` propagated byte-identical to crickets sibling (crickets stays at v2.1.0; lib parity preserved).

### Internal

- **4 defects caught + fixed pre-commit via 2 adversarial-reviewer passes** on `install_migrate.py`:
  1. **`cleanup()` walker shape-bias** (HIGH severity) — the per-classification walker `_walk_target()` only emits files matching known shapes (`.md` extension for agents/commands; dirs + `.md` for skills/hooks); cleanup inherited the blindness + silently `rmtree`'d operator-dropped `.py` / `.txt` / no-extension files. FIX: cleanup uses a shape-agnostic walk under each install subdir; ANY non-symlink, non-dotfile child refuses cleanup.
  2. **`_sha256_dir` polluted by macOS `.DS_Store`** (MEDIUM) — Finder sprinkles `.DS_Store` into visited directories; without filtering, every macOS user would see false `operator_edited` on dir bundles. FIX: dotfile-component skip on rel-path split.
  3. **`--apply --force` rerun silently overwrote backup + kept stale `target_sha_before`** (MEDIUM) — re-running force on the same `rel_path` overwrote `.agentm-migrate-backup/<rel>` with newer content while merge-dedup kept the original `target_sha_before`. Record became a lie + original unrecoverable. FIX: detect `backup_path.exists()` collision → record `operator_edited_skipped` with `backup_collision: true`; change dedup key to `(rel_path, kind)` tuple so distinct-kind re-attempts survive merge.
  4. **`rollback()` file-branch missing `dest.exists()` guard** (MEDIUM) — dir-branch refused to overwrite when dest existed; file-branch did not, silently clobbering operator content the user re-staged between apply + rollback. FIX: symmetric refusal across `safe_to_migrate` + `force_migrated` file-and-dir branches.

- **`HLD V4.6 subsection`** added to both crickets HLDs (`agent-memory-evolution.md` + `device-wide-architecture.md` v0.6 update history entry) — closes the V4 #30 trio narrative.

- **CHANGELOG cross-link convention preserved** — v4.5.0 references v4.4.0 (plan 2 of 3) + the v4.3.0 + crickets v2.1.0 pair (plan 1 of 3). V4.6 HLD subsection cross-references back to v4.5.0.

### Backward-compat

- **`--scope user` default does NOT flip this release** per locked DC-1. Operator default in `install.sh` stays `--scope project` after v4.5.0; the default-flip is queued for a separate v4.5.x or v4.6.x release. Smaller blast radius per release; operators who want plan 3's tooling can run `migrate-to-user-scope.sh` without surprise default change.
- **`--scope project` mode preserved as legitimate first-class install path** per locked DC-10 (carried forward from plan #22). The new `wiki/how-to/Use-Per-Project-Install.md` documents WHEN to deliberately keep this mode (CI runners; shared dev hosts; multi-developer dotfiles).
- **Migration tool is opt-in** — never auto-runs. Operators must explicitly invoke `bash scripts/migrate-to-user-scope.sh <target>` (preview by default; `--apply` to execute).
- **Reversibility is a release gate** per locked DC-2 — `--rollback` reverses every apply step from `.agentm-migrate-record.json`; mirrors V4 #26's `migrate-harness-to-vault.sh` pattern.

### Cross-references

- [Use-Per-Project-Install how-to](wiki/how-to/Use-Per-Project-Install.md) — when to deliberately keep `--scope project`
- [Migration-Tool reference](wiki/reference/Migration-Tool.md) — full CLI + schema documentation
- [HLD V4.6 — Migration tooling + opt-out docs](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/agent-memory-evolution.md#v4-release-milestones) — architectural arc + trio close-out
- [agentm v4.4.0](https://github.com/alexherrero/agentm/releases/tag/v4.4.0) — V4 #30 plan 2 of 3 (wiki I/O foundation; supports the new how-to + reference docs)
- [agentm v4.3.0](https://github.com/alexherrero/agentm/releases/tag/v4.3.0) + [crickets v2.1.0](https://github.com/alexherrero/crickets/releases/tag/v2.1.0) — V4 #30 plan 1 of 3 (foundation primitives reused via DC-7: `install_state` + `install_symlinks` + `install_copy` + `repo_registry`)
- ADR 0001 (stdlib-only Python preserved)
- ADR 0012 § 6 (the dotfiles repo's invisibility policy preserved)

### Deferred (out of scope for this plan)

- **`--scope user` default-flip in installer** (DC-1 lock) — separate v4.5.x or v4.6.x release. Smaller blast radius per release; can ship the tooling here + the flip when operator real-use validates.
- **Removing `--scope project` mode entirely** — DC-10 preservation; per-project mode stays as a legitimate first-class install path.
- **V4 #38 wiki bundle** — first sub-item of opinionated capability bundles meta; lands after V4 #30 trio close (this release). Pickup signal: *"let's build the wiki bundle"*.
- **Auto-migration on first session** — operator must run the migration tool explicitly. SessionStart auto-surface for "you have a pre-V4.3 install; run migrate-to-user-scope" deferred (could land as follow-up if operators surface real need).
- **Migration of pre-V4.0 installs** — those need `bash install.sh --update` to reach v4.x baseline first; migration tool assumes v4.x-shaped per-project install at start.
- **CI runner integration for `test_migrate_fixture.sh`** — fixture smoke is runnable as standalone CI step but not wired into `.github/workflows/` yet; can be added in a future plan if CI surface needs an explicit migrate-tool gate.

## [v4.4.0] — 2026-05-27 — Wiki I/O codification + cross-repo views

**MINOR.** ROADMAP-V4 item #30 (plan 2 of 3). Single-repo release; crickets unaffected at v2.1.0. Builds on plan 1's `repo_registry` vault-backed primitive to ship the wiki I/O foundation that V4 #38 wiki bundle (first sub-item of opinionated capability bundles meta) will later build on. Codifies what the agent reads/writes under `<repo>/wiki/` on top of the existing Diátaxis spec from ADR 0004; ships an operator-facing `wiki-author` skill that auto-triggers on imperative phrases ("update the wiki", "document this in the wiki", "update <slug>'s wiki" for cross-repo) + dispatches the existing `documenter` sub-agent under the new cross-repo write contract; ships `/recent-wiki-changes` slash command for cross-repo wiki visibility. See [HLD V4.5 subsection](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/agent-memory-evolution.md#v4-release-milestones) for the architectural arc.

### Added

- **`harness/skills/wiki-author/SKILL.md`** — new operator-facing dispatcher skill (v0.1.0; claude-code-only). Auto-fires on imperative wiki-write phrases; resolves cwd vs cross-repo via `repo_registry.list_repos()` from V4 #30 plan 1; loads per-repo `.diataxis-conventions.md` override if present; determines Diátaxis mode (preserve for existing pages; derive or ask for new pages); emits unified diff preview; dispatches the `documenter` sub-agent for the actual write under its hard-boundary scope. Pure SKILL.md instructions (no Python helper); matches lightweight `pii-scrubber` pattern. **5 trigger phrases**: "update the wiki" / "document this in the wiki" / "add a wiki page about X" / "update <slug>'s wiki" (cross-repo) / "create a how-to/reference/etc in the wiki for X" (mode hint). **5 non-triggers** explicitly documented in SKILL body: "the wiki page mentions" (descriptive) / "I saw it on Wikipedia" (unrelated) / "walk the wiki/ tree" (path reference) / "wiki articles vs documentation" (meta-discussion) / "docs in wiki/explanation" (observational). Trigger/non-trigger matrix lives in SKILL body for future-operator reviewability.

- **`scripts/recent-wiki-changes.{sh,ps1}`** — cross-repo "show me all my recent wiki changes" surface. Bash + pwsh twins; walks `repo_registry.list_repos()` for each registered repo's `<root>/wiki/`; finds files modified within `AGENTM_WIKI_RECENT_DAYS` (default 7 days; CLI overrides). Emits SLUG/MODE/PAGE/MODIFIED aligned table sorted by mtime desc. Mode classification via first path segment under wiki/ (tutorials/how-to/reference/explanation; "—" for top-level Home.md/_Sidebar.md). CLI flags: `--repo <slug>` filter, `--days N` override, `--limit N` (default 50), `--vault-path` override. Graceful-skip JSON marker when `MEMORY_VAULT_PATH` unset.

- **`/recent-wiki-changes` slash command** at `adapters/claude-code/commands/recent-wiki-changes.md` — Claude-code-only slash command surface for the script. Frontmatter description + body with usage examples + output format + graceful-skip cases + companion-surface cross-refs.

- **`scripts/check-parity.sh` extended** with `CANON_UTIL_COMMANDS=(recent-wiki-changes)` array. Utility slash commands are claude-code-only (not cross-host parity-enforced); Antigravity + Gemini operators invoke the underlying script directly. Pattern leaves room for future utility commands (e.g. list-plans may follow) without disturbing cross-host parity.

- **ADR 0004 Amendment 2026-05-27** — `wiki/explanation/decisions/0004-diataxis-documentation-spec.md` gains an Amendment section codifying 3 wiki I/O conventions on top of the original spec: (a) preview-before-write mandatory for ALL writes (per-repo + cross-repo; per-write gate, not per-batch); (b) per-repo `.diataxis-conventions.md` override honored; (c) cross-repo write target resolved via `repo_registry.list_repos()` from V4 #30 plan 1.

### Changed

- **`harness/agents/documenter.md`** extended with "Cross-repo write contract (V4 #30 plan 2 — 2026-05-27)" subsection under the existing "Write scope (hard boundary)" block. Three locked constraints when documenter writes to wiki/ in another registered repo: (1) target repo must be in `repo_registry.list_repos()`; (2) target wiki path = `<registered_root>/wiki/`; honors per-repo `.diataxis-conventions.md` override; (3) preview-before-write is mandatory PER cross-repo write (every edit gates on operator approval; not per-batch).

- **Plan #22 dogfood cleanup** (1 small commit ahead of v4.3.0): `git rm` of 8 tracked files in `.claude/{agents,commands}` that were rm'd from disk during the V4 #30 plan 1 task 11 mid-build dogfood but never committed. The customizations remain at their source (harness/agents/ + adapters/claude-code/) + symlinked into `~/.claude/` by the v4.3.0 `--scope user` installer.

### Internal

- **No crickets-side change** this release — wiki I/O contract + skill + cross-repo views all live in agentm post-V4 #36 reorg. Crickets stays at v2.1.0; lib/install/.checksums.txt unchanged (no new shared Python helpers).
- **No new unit tests** — `wiki-author` skill is pure SKILL.md instructions (no script to test); `recent-wiki-changes.{sh,ps1}` is end-to-end-smoke-validated against operator's real vault (no fixture-based unit tests needed for shell + walk-and-format logic).
- **CHANGELOG cross-link convention preserved** — v4.4.0 references v4.3.0's release page; the V4.5 HLD subsection references back to v4.4.0.

### Backward-compat

- **`wiki-author` skill is additive** — auto-trigger fires only on its 5 documented phrase patterns; existing operator workflows unaffected. Skill is `install_scope: user`; lands in `~/.claude/skills/` via v4.3.0's `--scope user` installer (or per-repo via legacy `--scope project`).
- **`/recent-wiki-changes` slash command is additive** — new surface; no existing slash command behavior changed.
- **documenter spec extension is additive** — original write-scope hard boundary (wiki/** + Home.md/_Sidebar.md/README.md/.diataxis + .harness/project.json at /setup) preserved; the new cross-repo subsection extends; doesn't replace.
- **ADR 0004 amendment is additive** — original spec preserved; the Amendment adds 3 conventions on top.
- **Existing documenter dispatches** (single-repo, no `wiki-author` skill involvement) unchanged.

### Cross-references

- [HLD V4.5 subsection](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/agent-memory-evolution.md#v4-release-milestones) — architectural arc.
- [device-wide-architecture v0.5](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/device-wide-architecture.md#lifecycle) — update history entry.
- [ADR 0004 Amendment 2026-05-27](https://github.com/alexherrero/agentm/blob/main/wiki/explanation/decisions/0004-diataxis-documentation-spec.md#amendment-2026-05-27) — codified conventions.
- [`documenter` sub-agent cross-repo write contract](https://github.com/alexherrero/agentm/blob/main/harness/agents/documenter.md) — write-scope hard boundary extension.
- [V4 #30 plan 1 (v4.3.0)](https://github.com/alexherrero/agentm/releases/tag/v4.3.0) — `repo_registry` primitive that this plan's cross-repo views walk.
- ROADMAP-V4 #38 — opinionated capability bundles meta-item; the wiki bundle (first sub-item) builds on this plan's I/O foundation; lands after plan 2 closes.
- ADR 0001 (stdlib-only Python — preserved; no third-party deps).
- ADR 0006 (crickets/agentm split — unchanged).

### Deferred

- **V4 #30 plan 3 of 3** — migration tooling for non-operator users + opt-out documentation (next per V4 execution order).
- **V4 #38 wiki bundle** — first sub-item of opinionated capability bundles meta; pickup signal: *"let's build the wiki bundle"*.
- **SessionStart auto-surface** for cross-repo wiki views — locked DC-2 on-demand-only this plan; defer if real-use signals real demand.
- **Real-time wiki file watcher** — mtime-on-walk + `/recent-wiki-changes` slash command is sufficient; ADR 0001 stdlib-only preserved (no `watchdog` / `inotify`).
- **`wiki-author` skill antigravity support** — v0.1.0 ships claude-code only; Antigravity skill-triggering semantics need to stabilize before extending `supported_hosts`.
- **Pwsh launcher + hook test coverage** — bash + Python primitives have full coverage; pwsh twin recently shipped + validated end-to-end but lacks dedicated unit tests.
- **Per-repo `.diataxis-conventions.md` operator-paced authoring** — file format documented in ADR 0004 amendment; operator writes per-repo as conventions surface real divergence between projects.

## [v4.3.0] — 2026-05-27 — Global install + `--scope user` (paired with crickets v2.1.0)

**MINOR.** ROADMAP-V4 item #30 (plan 1 of 3). Paired pair #12 with [crickets v2.1.0](https://github.com/alexherrero/crickets/releases/tag/v2.1.0). The first install-model overhaul: the per-project `<project>/.claude/{skills,hooks,agents,commands}/` footprint becomes optional (legacy `--scope project` mode); the new `--scope user` flag installs once to `~/.claude/` and every operator-repo on the device draws customizations from that shared location. Default scope stays `project` for v4.3.0 + v2.1.0 backward compat; flips to `user` in a future release once dogfood (this plan's task 11) validates the new path. The operator-stated insight from 2026-05-24: "the only thing repos need is to be aware of them and how to interact/write/read plans from them" — anything else (skills, hooks, agents, commands) can live globally. **Crickets paired** (toolkit-first ordering — crickets v2.1.0 ships first, agentm v4.3.0 references its release URL). See [HLD V4.4 subsection](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/agent-memory-evolution.md#v4-release-milestones) for the architectural arc.

### Added

- **`lib/install/python/` subdir** — 3 new cross-repo Python helpers byte-identical between agentm + crickets (sync via `scripts/sync-lib.sh`; parity enforced via `lib/install/.checksums.txt`):
  - `install_state.py` — probe canonical source-clone paths (`~/Antigravity/agentm` + `~/Antigravity/crickets` via `.git/`+`harness/` or `.git/`+`skills/` heuristic); persist `{version, mode, source_clones, installed_at, harness_version, installer_source?, installed_shas?, fragments?}` to `<install-prefix>/.agentm-install-state.json`. Atomic tmp+rename writes. CLI: `detect`/`persist`/`read`.
  - `install_symlinks.py` — source-mode primitive. Symlinks the customizations subset per locked DC-7: skill dirs (crickets/skills/, agentm/harness/skills/ + adapters/claude-code/skills/) + agent .md (crickets/agents/, agentm/harness/agents/ + adapters/claude-code/agents/) + command .md (agentm/adapters/claude-code/commands/) + hook bundles (crickets/hooks/ + agentm/harness/hooks/). Settings.json fragments + pre-push template stay as copies per DC-8. 5-state classification (absent / symlink-correct / symlink-wrong / symlink-broken / real-conflict); idempotent; `--force` for conflict replacement. Cross-platform: `os.symlink` first; Windows junction fallback via `cmd /c mklink /J` when symlink permission fails for directories.
  - `install_copy.py` — release-mode primitive. SHA256-aware copy with conservative divergence detection: byte-identical = skip; source-changed + target-matches-prior-install-sha = update; source-changed + target-also-diverged = conflict (skip with warn unless `--force`). Never silently overwrites operator-edited files.

- **`install.sh` + `install.ps1` `--scope user|project` dispatch** — when `--scope user`, install prefix = `$AGENTM_INSTALL_PREFIX` or `$HOME/.claude`; probes mode; source mode → `install_symlinks.py` with detected agentm + crickets clones; release mode → `install_copy.py` from this harness's own source tree; persists install-state with `installer_source` recorded; copies `templates/bin/agentm-update` launcher to `~/.local/bin/`; skips per-project install entirely. Backward-compat: `--scope project` (default) → existing per-project install unchanged.

- **`scripts/repo_registry.py`** — vault-backed registry primitive at `<vault>/_meta/repos.json`. Tracks operator's known agent-aware repos: `{slug, root_path, wiki_path?, harness_state_mode?}`. Cross-device-portable via POSIX path normalization (`Path(x).as_posix()`). Uses V4 #26 `safe_write_replace_style()` for atomic write + mtime-check concurrency. CLI subcommands: `list`/`register`/`unregister`. Graceful-skip when `MEMORY_VAULT_PATH` unset (exit 1 with skip-JSON; primitives raise `FileNotFoundError`).

- **`scripts/install_state_sync.py` + `harness/hooks/install-state-sync/` hook bundle** — SessionStart hook (claude-code, non-blocking). SHA256-digest-aware re-merge of settings.json fragments per `install-state.json`'s `fragments` field. Also runs release-mode upstream-version-check (release mode only — source operators get live updates via symlinks). Single hook covers both modes per locked DC-8 + auto-stay-in-sync semantics. Graceful-skip on missing state; exit 0 always (non-blocking contract).

- **`scripts/upstream_version_check.py`** — fetches latest GitHub release tags for `alexherrero/agentm` + `alexherrero/crickets` via stdlib `urllib.request` (no `requests` dep per ADR 0001). 24h cache at `<install-prefix>/.upstream-version-check-cache.json`. SemVer comparison + one-line stderr notice when newer version available. Never auto-applies per locked DC-3 — operator runs `agentm-update` explicitly. Uses `calendar.timegm()` for canonical UTC-parse (DST-safe).

- **`templates/bin/agentm-update` (+ .ps1 twin)** — global PATH launcher. Reads recorded `installer_source` from install-state.json; invokes installer with `--update --scope user`; pass-through args (`--force-version-check`, `--rollback`). Installed to `~/.local/bin/agentm-update` by `--scope user` installer.

- **crickets-sibling auto-detect in `install.sh` + `install.ps1`** (FOLLOWUPS-bundled; ~50 LOC): probes for `~/Antigravity/crickets/install.{sh,ps1}` + `~/.claude/skills/pii-scrubber/`; clones + dispatches crickets installer with matching `--scope` flag if neither found. `AGENTM_NO_CRICKETS_BOOTSTRAP=1` opt-out. Idempotent.

- **+78 new unit tests** in `scripts/test_harness_memory.py` across 12 new test classes (108 baseline → 186 total).

- **`feat-global-install-default` feature** in `features.json` (passes: false until `/release` flips it).

### Changed

- **`install.sh` + `install.ps1`** invoke `lib/install/python/install_state.py persist` at end-of-install (post version-record block). Silent best-effort; records install-state.json with `installer_source` for the `agentm-update` launcher to find later.

- **`scripts/check-no-pii.sh`** SELF_SKIP_PATHS includes `lib/install/.checksums.txt` (generated SHA256 file; hex substrings false-positive on phone-us regex).

- **Wiki sweep — dotfiles-repo mentions** — agentm/README.md "Latest" callout + Status paragraph rephrased to "operator's target repos". ADR 0006 + Completed-Features.md historical entries preserved per FOLLOWUPS exemption.

### Internal

- **Helpers relocated to `lib/install/python/`** via `git mv` (was `scripts/`): `install_state.py`, `install_symlinks.py`, `install_copy.py`. `install_state_sync.py` + `upstream_version_check.py` stay in `scripts/` (agentm-side hook helpers; not used by crickets).

- **Cross-repo lib parity** — `scripts/sync-lib.sh` now propagates `lib/install/python/` byte-identically to crickets. `scripts/check-lib-parity.sh` verifies 6 files (was 3).

- **Mid-build dogfood findings from task 11** (operator-machine `--scope user` migration):
  1. `install_symlinks` mapping for agentm slug missed `harness/skills/` (4 dir bundles + 2 file skills) + `harness/hooks/` (7 dir bundles) — caught at real-vault smoke when `~/.claude/hooks/` had only 3 of 10 expected. Unit tests didn't catch because fixture vaults didn't include those paths (test-coverage gap deferred).
  2. Windows path-separator bug in `repo_registry.register_repo()` (`str(Path(...))` used native sep) — broke cross-device vault portability; switched to `Path(value).as_posix()`.
  3. Windows UNC-prefix bug in `install_symlinks._classify_existing()` — `Path.resolve()` returns `//?/C:/...` form on Windows symlinks; switched to `os.path.samefile()`.
  4. Bash-launcher + bash-hook unit tests failed on Windows CI (Git Bash) — marked `@unittest.skipIf(platform.system() == "Windows")`; pwsh twins exist but lack dedicated tests (follow-up).

- **Snapshot pattern transferred from V4 #26** — belt-and-braces `~/.claude.pre-v4-30-snapshot-<ts>` taken pre-migration on operator's machine (recovery never invoked but reduced risk-cost).

### Backward-compat

- **Default scope = `project`** for v4.3.0. Existing per-project install paths unchanged; existing operators see zero behavior change unless they explicitly run `--scope user`. The default flip is queued for a future release once real-use validates.

- **`install_state.persist_install_state()` schema** is additive — `installer_source`, `installed_shas`, `fragments` are all optional; absence preserves backward compat with pre-v4.3 install-state.json files.

- **Per-repo cleanup** during operator dogfood preserved `.claude/settings.json` + `.claude/settings.local.json` + `.harness/hooks/`. Only `.claude/{skills,agents,commands}` removed (these are file-discovery surfaces that fall back to user-scope `~/.claude/`).

### Cross-references

- Paired with [crickets v2.1.0](https://github.com/alexherrero/crickets/releases/tag/v2.1.0) (toolkit-first ordering — crickets shipped first).
- [HLD V4.4 subsection](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/agent-memory-evolution.md#v4-release-milestones) covers the architectural arc.
- [device-wide-architecture v0.4](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/device-wide-architecture.md#lifecycle) updates the device-wide HLD.
- ADR 0001 (stdlib-only Python — preserved; no third-party deps).
- ADR 0012 § 6 (the dotfiles repo's invisibility — preserved; the policy ADR + historical entries are exempt from the sweep).
- FOLLOWUPS 2026-05-27 — auto-stay-in-sync default-on (no `--dev` flag); background primitives reserved but unused this plan.

### Deferred

- **Full `--scope user` default flip** — v4.4.x or later, after real-use validates the new path.
- **Pwsh `-Scope user` dispatch in `crickets/install.ps1`** — minimal scaffold only this release. Full pwsh dispatch in follow-up if needed.
- **Settings.json hook-registration migration** to user-scope — per-repo `.harness/hooks/` references intact so safe to defer.
- **Pwsh launcher + hook test coverage** — bash twins have full coverage; pwsh ones lack dedicated tests.
- **Bundle-walk unit test fixture** — `install_symlinks` mapping gap surfaced only at real-vault smoke; unit-test fixture vaults missing `harness/skills/` + `harness/hooks/` paths.
- **Plan 2 of 3 (V4 #30)** — wiki I/O codification + cross-repo views.
- **Plan 3 of 3 (V4 #30)** — migration tooling for non-operator users.

## [v4.2.0] — 2026-05-27 — Vec-index drift detection + workflow-uses-vault completion

**MINOR.** ROADMAP-V4 item #37. Closes two coupled gaps surfaced by the 2026-05-27 adversarial review of the memory skill's `sqlite-vec` + markdown architecture and by plan #20 task 7's scope adjustment. **(A) Silent vec-index drift**: when an operator edited a `.md` file directly in Obsidian (not via `/memory save` or `/evolve`), the vec-index drifted silently — grep-side recall stayed current (re-reads files at query time) but vec-side returned stale semantic matches pointing at old content. This release adds opportunistic mtime-check at recall time, a `vec_index.py full-sync` operator-invoked drift sweep, and `memory-reflect-idle` hook integration so drift-detection rides the existing idle cooldown. **(B) Workflow-uses-vault gap**: plan #20 migrated state files to `<vault>/projects/<slug>/_harness/` but slash commands + phase specs still pointed at legacy `<project>/.harness/<file>` paths. This release exposes `harness_memory.py` dispatcher subcommands (`read-state` / `write-state` / `vault-state-path`) + rewrites all 6 phase specs to invoke them explicitly + cleans up legacy `.harness/` state files on operator-target repos. The pieces couple because (A) drift-detection only matters once (B) the workflow actually reads from the live vault. **Backward-compat preserved as a release gate**: pre-#37 indexes migrate transparently (ALTER TABLE ADD COLUMN; one-line stderr notice; idempotent); pre-#37 indexes work after migration without operator action. **Crickets unaffected** (stays at v2.0.0). Single-repo release. Cross-references the V5 design (V5-10 chunking + V5-11 SQL hybrid + V5-12 time-weighted retrieval) that this V4 mitigation complements — the V5 layer formalizes hybrid retrieval, this V4 drift detector keeps the index honest while V5 ships. See plan #20 task 7 scope-adjustment narrative for the workflow-uses-vault gap origin.

### Added

- **`vec_index.py` schema extension** — `entry_meta` companion table gains `indexed_at INTEGER NOT NULL DEFAULT 0` (Unix epoch seconds; populated at drain time via `int(time.time())` alongside the existing `updated_at` ISO TEXT). `_has_column()` PRAGMA helper + `_migrate_pre_v37()` ALTER TABLE migrator (idempotent; one-line stderr notice on first migration); `_open_index()` calls migration after CREATE TABLE IF NOT EXISTS. `rebuild_index()` CREATE TABLE also includes the column for full-rebuild consistency.

- **`vec_index.py` drift primitives** — `is_entry_drifted(vault_path, entry_relative, db_path=None) -> bool` reads source mtime + sqlite indexed_at; returns True if mtime > indexed_at + 1s tolerance OR row missing OR source file missing OR sqlite stat-fail; False if matched OR sqlite-vec unavailable (graceful-skip). `find_drifted_entries(vault_path) -> dict` returns `{drifted, up_to_date, not_indexed}` lists; walks `personal-private/`, projects-dir (V4 #26 dual-path), `_idea-incubator/`; excludes `_archive/` dirs + `PLAN.archive.*.md` + `_meta/`. `_extract_embed_text_from_file()` inline-parses YAML frontmatter (slug + tags) + 500-char body — mirrors save.py's `{slug} [tags]\n\n{first_para}` format for re-embed consistency.

- **`vec_index.py full-sync [--rebuild]` subcommand** — operator-invoked drift sweep. Default: reports summary JSON (drifted / up-to-date / not-indexed counts + lists). `--rebuild`: enqueues drifted + not-indexed entries to `embedding-queue.jsonl` (existing drain path consumes). Graceful-skip when sqlite-vec absent (everything appears not_indexed; enqueue still works since queue is JSONL append).

- **`recall.py` per-hit drift-check** — `_drift_check_vec_hits()` helper between `_vec_search()` and merge step. For each vec-result path: lazy-imports vec_index; calls `is_entry_drifted()`; on drift → enqueues for re-embed + drops the entry from vec results so merge uses keyword-only (grep-only) score per locked DC-3. Budget-aware: aborts if deadline elapses mid-pass + emits transparency line. Single `[recall] N entries flagged for re-embed` stderr line if any drift detected. Defensive try/except never breaks recall on drift-check failure.

- **`memory-reflect-idle` hook drift sweep** (bash + pwsh twins) — runs `vec_index.py full-sync` (read-only; no `--rebuild`) on the existing idle-pass cooldown. Captures JSON summary; emits stderr transparency line `[memory-reflect-idle] vec-index drift sweep: <N> drifted + <M> not-indexed (run vec_index.py full-sync --rebuild to enqueue for re-embed)` when drift is detected. Graceful-skip on missing `MEMORY_VAULT_PATH` / `vec_index.py` / sqlite-vec / JSON parse fail; never blocks the idle-pass.

- **`scripts/harness_memory.py` CLI subcommands** — `read-state <filename>` (resolves project from cwd; reads via dispatcher with vault-first / legacy-fallback / one-warn semantics; emits to stdout; exit 0 always per graceful-silent contract); `write-state <filename> [--content-file -]` (reads stdin or file; resolves project; writes via dispatcher honoring `.project-mode=local` opt-out; emits written path); `vault-state-path <filename>` (resolves project; emits resolved path; exit 1 if no resolution; for shell-level path computation).

- **6 phase specs strengthened** — all of `harness/phases/01-setup.md` through `05-release.md` + `harness/pipelines/bugfix.md` updated the `> [!NOTE]` resolver-callout (added in plan #20 task 7) with explicit dispatcher CLI invocations: `python3 scripts/harness_memory.py read-state PLAN.md` for reads, `echo "$CONTENT" | python3 scripts/harness_memory.py write-state PLAN.md` for writes, `python3 scripts/harness_memory.py vault-state-path PLAN.md` for path resolution. Each spec's callout tailored to its phase context.

- **31 new unit tests** in `scripts/test_harness_memory.py` across 6 new classes — TestVecIndexSchemaMigration × 6 + TestIsEntryDrifted × 6 + TestFindDriftedEntries × 8 + TestExtractEmbedTextFromFile × 4 + TestFullSync × 3 + TestDriftCheckVecHits × 5 + 5 new TestCLI cases for the dispatcher subcommands. Uses `_MockConn` stand-in to bypass the sqlite-vec extension load for entry_meta-only tests (drift primitives only touch the companion table, not vec0). Total: 108 tests in 0.388s.

### Changed

- **`recall.py` query path** may surface fewer vec-derived hits when entries are detected as drifted — drifted entries drop their vec score + the grep-keyword score takes over for that hit. Net effect: stale-content matches replaced with current-content matches via grep-side re-read. Per-query overhead bounded by recall budget.

- **`memory-reflect-idle` transparency line** gains drift-count surfacing. When the idle-pass sees drifted-or-not-indexed entries, an additional stderr line surfaces the count + the `--rebuild` recipe. Pre-#37 idle passes were silent on drift; post-#37 they have visibility.

- **Cleanup of legacy `<repo>/.harness/<file>` paths** on operator's three target repos. After byte-identical-or-sync confirmation against vault canonical, the legacy state files were removed; legacy `.harness/` directories retain only operator-preserved files (`designs/`, `hooks/`, `scripts/`, pre-V4 archives) + `.evidence-reads` per DC-1. Workflow-uses-vault verified operational end-to-end via `vault-state-path PLAN.md` from each repo. Belt-and-braces snapshot `~/Antigravity/agentm/.harness.pre-v4-26-20260527/` preserved as rollback option.

### Internal

- **Pre-#37 schema migration is transparent** — first read/write against a pre-#37 vec-index triggers `_migrate_pre_v37()` ALTER TABLE ADD COLUMN automatically; one-line stderr notice; idempotent on re-run. Operator sees it once per vault. Existing rows get `indexed_at=0` default → appear "drifted" until next drain refreshes via natural drift → enqueue → drain flow.

- **DC-2 design call refined mid-implementation** — original plan locked "full rebuild" for pre-#37 migration; refined to ALTER TABLE ADD COLUMN as gentler path preserving embeddings. Same eventual outcome via natural drift → enqueue → drain.

- **Phase-spec rewrite scope adjustment** — original plan called for mass-sed-replace of 82 bare-`Read .harness/<file>` references across specs; pragmatic call to strengthen the existing resolver-semantics callouts (from plan #20 task 7) with explicit CLI examples instead — avoids bloating docs while directing the agent to the dispatcher.

- **Drift-check via lazy `import vec_index`** in `recall.py` required `sys.modules["vec_index"] = vec_index` registration in tests so mocks propagate to the helper's lookup.

### Backward-compat

- **Pre-#37 indexes auto-migrate transparently** — no operator action required. ALTER TABLE ADD COLUMN preserves existing embeddings + rowids; the `indexed_at=0` default makes existing rows appear drifted, which queues them for re-embed via the natural drift → drain flow. No tear-down + rebuild required.

- **`recall.py` drift-check is best-effort + non-breaking** — defensive try/except wraps the helper; on any drift-check failure (sqlite-vec import error, stat-fail, queue-write error) the original vec results are served unmodified.

- **`memory-reflect-idle` drift sweep is non-blocking + graceful-skip** — survives missing `MEMORY_VAULT_PATH`, missing `vec_index.py`, missing sqlite-vec, malformed JSON output. Idle-pass continues regardless of drift-sweep outcome.

- **Workflow-uses-vault cleanup** preserves legacy `<repo>/.harness/.evidence-reads` per DC-1 + any operator-preserved subdirectories (`designs/`, `hooks/`, `scripts/`). Cleanup is opt-in via `--cleanup` flag with byte-identical-or-conflict-abort default.

### Cross-references

- **HLD § "V4 release milestones"** at `crickets/wiki/explanation/designs/agent-memory-evolution.md` — V4.3 entry covers state migration (foundation for #37); no V4.4 subsection per `[[hld-evolution-update-on-major-release]]` (small additive MINOR; not architecturally load-bearing enough to warrant a new subsection — workflow-uses-vault closes a known gap from plan #20 task 7, not a new architectural call).

- **V5 design** (V5-10 chunking + V5-11 SQL hybrid + V5-12 time-weighted retrieval) that this V4 mitigation complements — V5 ships hybrid retrieval as a formalized layer; this V4 drift detector keeps the per-entry vector grain honest while V5 ships.

- **Plan #20 task 7 scope-adjustment narrative** — the workflow-uses-vault gap origin; plan #21 closes it by exposing the dispatcher via CLI + rewriting the phase specs.

- **2026-05-27 adversarial review** — surfaced the silent-drift gap; ROADMAP-V4 #37 added post-review.

### Deferred

- **Real-time file watcher** (`watchdog` / `pyinotify` / `fswatch`) — mtime-on-recall + idle-pass sweep is sufficient + cheaper. ADR 0001 stdlib-only Python constraint preserved. Real watcher deferred until measurable insufficiency.

- **Cross-device sync conflict resolution** — V4 #26 ships detection + the conflict-merger SessionStart hook; resolution stays operator-judgment per locked plan #20 scope.

- **Metadata-only frontmatter changes** that don't shift embeddings meaningfully — re-embed unconditionally on mtime drift; cost negligible at current vault size. Optimization deferred until measurable need.

- **V5-10 chunking + V5-11 SQL hybrid + V5-12 time-weighted retrieval** — V5 work.

- **V4 #30 global install** — next per V4 execution order: #37 ✅ → **#30** → #35 → #32 → #33 → #34 → #25 → #16.

## [v4.1.0] — 2026-05-27 — Vault-backed harness state + folder rename `personal-projects/` → `projects/`

**MINOR.** ROADMAP-V4 item #26. The first BUILD on top of the V4.0.0 reorganization. Per-project harness state — `PLAN.md`, `progress.md`, the four `ROADMAP*.md` files (slim + V4 + V5 + V6), `FOLLOWUPS.md`, `features.json`, `init.sh`, `known-migrations.md`, `verify.{sh,ps1}`, `.promoted-progress-cursor`, archived plans (`PLAN.archive.YYYYMMDD-*.md`), `designs/` subtree, and the deprecated `project.json` — all relocate from `<project>/.harness/` to `<vault>/projects/<slug>/_harness/`. The vault top-level folder `personal-projects/` renames to `projects/` in the same release. Backward-compat preserved as a release gate: legacy `<project>/.harness/<file>` reads still work via the resolver chain's tier-2 fallback with a one-warn-per-session-per-file deprecation notice; writes go only to vault unless `<vault>/projects/<slug>/_harness/.project-mode` reads `local` (the operator-opt-out escape hatch for reversibility). The reorg is *additive* — no breaking changes for v4.0.0 operators. **Crickets unaffected** (stays at v2.0.0). Single-repo release. See [HLD V4.3 subsections](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/agent-memory-evolution.md#v4-release-milestones) for the architectural arc.

### Added

- **`scripts/harness_memory.py`** — new resolver chain + dispatcher primitives:
  - `_vault_projects_dir(vault)` — dual-path helper preferring `<vault>/projects/`, falling back to `<vault>/personal-projects/` during the transition window.
  - `resolve_project(context)` → `{slug, vault_path, project_root, layout}` where `layout ∈ {"new", "legacy", "none"}` lets downstream callers decide warn-once behavior.
  - `vault_state_path(resolution, filename)` — pure path-construction; returns `<vault>/projects/<slug>/_harness/<file>` from a resolution dict.
  - `read_state_file(resolution, filename)` — tries vault first; falls back to legacy `<project>/.harness/<file>` with a one-warn-per-session-per-file deprecation notice; honors `.project-mode=local` opt-out per locked DC-3.
  - `write_state_file(resolution, filename, content)` — atomic tmp+rename to vault path; raises `ValueError` if resolution lacks vault_path; honors `.project-mode=local` redirect to legacy.
  - `warn_once(filename, source)` — module-level session-scoped set; idempotent stderr emission.
  - `safe_write_replace_style(path, new_content, *, expected_mtime=None)` — atomic write with optional concurrent-modification check; raises `ConcurrentModificationError` when mtime drifts.
  - `detect_conflict_files(vault_root)` — walks vault for GDrive `(conflicted copy …)` markers; returns `[{conflict, base, rel}]` list. Companion regex helper strips marker variants (with/without device suffix; with/without "from <device>") to infer the canonical base path.

- **`harness/hooks/conflict-merger-session-start/`** — new SessionStart hook (claude-code-only, non-blocking). Detects GDrive conflict files on session boot; surfaces operator-facing notice on stderr per pair; never freezes session start. Configurable via `HARNESS_CONFLICT_MERGER_MODE` env (`interactive` / `silent` / `off`).

- **`scripts/rename-vault-personal-projects.{sh,ps1}`** — vault-side renamer. `mv personal-projects/ projects/` + portable Python-driven in-place sed sweep across `_always-load/` entries, `_idea-incubator/` entries (wikilinks + forward-looking promotion destinations), `personal-private/**/*.md`, and project-tree `_index.md` frontmatter `group:` fields + wikilinks. `_meta/` deliberately excluded (historical narrative preserved). `--preview` mode; idempotent; post-run integrity check.

- **`scripts/migrate-harness-to-vault.{sh,ps1}`** — per-project state migration. Resolves slug via `vault_project.py`; layout-aware; per-file conflict detection (byte-identical → skip; different content → WARN + don't overwrite + advise operator-merge); writes `.migrated-from-pre-v4.1` marker with full provenance; sets `.project-mode=vault`; `--preview` / `--cleanup` / `--rollback` / `--yes` flags. Cleanup preserves `.evidence-reads` per DC-1 (runtime ephemeral).

- **`scripts/list-plans.{sh,ps1}`** — cross-repo convenience surface. Walks `<vault>/projects/*/_harness/PLAN.md`; parses title + Status + mtime; renders one-row-per-project table. Default shows planning + in-progress; `--all` includes done + complete. The "show me all in-flight plans" UX item from the V4 #26 design conversation.

- **23 new unit tests** in `scripts/test_harness_memory.py` across 5 test classes (TestVaultProjectsDir × 4, TestResolveProject × 5, TestVaultStatePath × 4, TestReadStateFile × 6, TestWriteStateFile × 4, TestSafeWriteReplaceStyle × 7, TestDetectConflictFiles × 8). Total: 71 tests in 0.24s.

### Changed

- **All 5 phase specs + `pipelines/bugfix.md`** gain a `> [!NOTE]` callout near the top declaring the resolver chain. Phase specs describe WHAT to read/write (logical file shortnames like `PLAN.md`); the dispatcher decides WHERE. Inline `.harness/<file>` path references survive as factual filename markers. 04-review's callout notes read-only semantics; 05-release's notes that CHANGELOG.md stays per-repo (publicly shipped, not state).

- **Folder-rename sweep** propagated through harness scripts + memory skill body + memory scripts + sub-agent specs + operator-facing docs. Residual `personal-projects/` references survive only as: (1) the `_VAULT_PROJECTS_REL_LEGACY` constant + dual-path resolver code; (2) backward-compat / pre-rename / legacy-alias narrative annotations; (3) the test fixture for the legacy resolver path. Historical CHANGELOG + PLAN.archive entries deliberately preserved.

### Internal

- **`harness/scripts/install-plugin.sh`** path references updated post-V4-#36 — `SRC_PLUGINS` now resolves to `$HARNESS_ROOT/harness/plugins`.
- **Pre-v3.1.0-rename leftover discovered** during dogfood: `agentm/.harness/project.json` carried `github.repo: alexherrero/agentic-harness` from the agentic-harness → agentm rename. Corrected to `alexherrero/agentm` + added explicit `vault_project: agentm` to avoid tier-2 ambiguity. Logged as a known-issue for operators upgrading from very-old installs: any `project.json` with a `github.repo` field that doesn't match the current GitHub repo name should be updated before running `migrate-harness-to-vault.sh`.

### Migration

For v4.0.0 → v4.1.0 operators with `<project>/.harness/<files>`:

```bash
# One-time vault rename (run from anywhere; uses MEMORY_VAULT_PATH env):
bash ~/Antigravity/agentm/scripts/rename-vault-personal-projects.sh --preview  # review
bash ~/Antigravity/agentm/scripts/rename-vault-personal-projects.sh             # live

# Per-project state migration:
bash ~/Antigravity/agentm/scripts/migrate-harness-to-vault.sh ~/path/to/repo

# Verify:
ls "$MEMORY_VAULT_PATH/projects/<slug>/_harness/"

# Optional cleanup once verified:
bash ~/Antigravity/agentm/scripts/migrate-harness-to-vault.sh --cleanup ~/path/to/repo

# Rollback at any time:
bash ~/Antigravity/agentm/scripts/migrate-harness-to-vault.sh --rollback ~/path/to/repo
```

Operators who pulled v4.0.0 but haven't run any migration command continue working unchanged — the resolver chain falls back to legacy `<project>/.harness/<file>` paths with a one-warn-per-session-per-file deprecation notice.

### Cross-references

- **HLD updates:**
  - [agent-memory-evolution.md § V4 release milestones](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/agent-memory-evolution.md#v4-release-milestones) — V4.3 subsection.
  - [device-wide-architecture.md § Update history](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/device-wide-architecture.md) — v0.3 entry.
- **Plan:** `.harness/PLAN.md` plan #20 (now vault-backed at `<vault>/projects/agentm/_harness/PLAN.md`).
- **Locked design calls** in plan #20: DC-1 (`.evidence-reads` stays per-cwd); DC-2 (warn-once-per-session-per-file); DC-3 (`.project-mode` lives vault-side at `<vault>/projects/<slug>/_harness/.project-mode`); DC-4 (marker file `.migrated-from-pre-v4.1` matches semver boundary).
- **Dogfood findings (plan #20 task 9):** 3 bugs caught + fixed mid-session (preview-sweep gap; `_idea-incubator/` wikilinks; stale `github.repo` in agentm's project.json). 6 watchlist items deferred to operator's real-use sessions post-release.

### Deferred to subsequent v4.x releases

- **Hard-cut deprecation** of legacy `<project>/.harness/` paths — ships at the eventual deprecation release (likely v4.2.0 or v4.3.0) once migration is fully dogfooded across operator's vault for ~weeks of real use.
- **V4 #37** (vec-index drift detection) — next plan after #26 closes; benefits from operating against migrated state.
- **V4 #30** (global-install harness + `--scope user` default + auto-stay-in-sync) — follows #37.
- **Mobile-readable summary head on `progress.md`** — deferred until real-use measurement confirms it's needed.
- **Recall-exclusion patterns for `<vault>/projects/<slug>/_harness/**`** — deferred until real `/memory search` against post-migration vault surfaces measurable noise.

---

## [v4.0.0] — 2026-05-27 — V4 device-wide era opens: compound surface absorbed from Crickets

**MAJOR.** V4 #36 reorganization. AgentM absorbs the compound skills (`memory`, `design`, `diataxis-author`, `ship-release`), the four memory hooks (`memory-recall-session-start`, `memory-recall-prompt-submit`, `memory-reflect-stop`, `memory-reflect-idle`), the `evidence-tracker` hook, the `memory-idea-researcher` sub-agent, and the `plugins/` tree (including `example-plugin` and the `install-plugin.sh` user-global plugin installer) — all of which previously shipped from Crickets v1.x. Per [ADR 0012](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/decisions/0012-device-wide-by-default.md) (device-wide-by-default), AgentM is now the canonical home for agentic-memory primitives + compound flows that turn the harness into a learning environment; Crickets narrows to base primitives universal to any project. Paired with **Crickets v2.0.0** — see the [Crickets v2.0.0 release notes](https://github.com/alexherrero/crickets/releases/tag/v2.0.0). This release **opens the V4 era**: subsequent v4.x builds (state migration, global install scope, auto-detect bootstrap, vault-context documenter, etc.) operate against this cleanly-bounded repo layout.

### Added

- **`harness/skills/memory/`** — 14-script compound skill (`save.py`, `evolve.py`, `recall.py`, `reflect.py`, `embed.py`, `vec_index.py`, `permeable_boundary.py`, `ideas_surface.py`, `ideas_incubator.py`, `ideas_promote.py`, `index_skills.py`, `discover_skills.py`, `adapt_skills.py`, `watchlist_review.py`). The AgentM memory skill itself — `/memory save` / `evolve` / `reflect` / `search` / `index-skills` / `discover-skills` / `adapt-skills` / `watchlist` / `promote`.
- **`harness/skills/design/`** — Human-facing 10-section design pipeline → agent execution handoff.
- **`harness/skills/diataxis-author/`** — Diátaxis-wiki authoring + maintenance (5 sub-commands).
- **`harness/skills/ship-release/`** — Semver-driven release-cutting skill.
- **`harness/hooks/memory-recall-session-start/`** — SessionStart event: load always-load vault entries (~500ms budget).
- **`harness/hooks/memory-recall-prompt-submit/`** — UserPromptSubmit: keyword + vector recall (~300ms; never blocks).
- **`harness/hooks/memory-reflect-stop/`** — Stop event: mine session for durable-knowledge candidates; auto-route HIGH to canonical, MEDIUM/LOW + ideas to `_inbox/`.
- **`harness/hooks/memory-reflect-idle/`** — Crash-recovery for orphan reflection markers from previous sessions.
- **`harness/hooks/evidence-tracker/`** — Default-FAIL evidence enforcement on `/work` task closeouts. Blocks `[ ]` → `[x]` flips without prior evidence reads.
- **`harness/agents/memory-idea-researcher.md`** — Deep-research sub-agent for `_idea-incubator/` skeletons.
- **`harness/plugins/example-plugin/`** — Reference Antigravity 2.0 plugin (`plugin.md` manifest + nested `skills/<n>/SKILL.md`).
- **`scripts/install-plugin.sh`** — User-global plugin installer (target: `~/.gemini/config/plugins/<n>/`). Modes: install, `--uninstall`, `--list`. Moved from `crickets/scripts/` in this release.
- **`requirements.txt`** — `pyyaml` + `sqlite-vec` + `sentence-transformers`. The memory skill's embedding stack. Installed by `install.sh` / `install.ps1` by default; opt out with `--no-python-deps`.
- **`scripts/manifest-info.py` + `scripts/merge-settings-fragment.py`** — Helper scripts copied from Crickets. The installer dispatcher invokes `merge-settings-fragment.py` to idempotently merge hook settings fragments into `.claude/settings.json`.

### Changed

- **Installer surgery (`install.sh` + `install.ps1`)** — new manifest-walking dispatcher block that walks `harness/skills/<dir>/SKILL.md`, `harness/hooks/<dir>/hook.md`, `harness/agents/<file>.md`. Reads `kind:` + `supported_hosts:` from YAML frontmatter (awk in bash; line-walk in pwsh — no pyyaml dep at install time). claude-code skills → `.claude/skills/<n>/`; antigravity → `.agents/skills/<n>/`. claude-code hooks → `.claude/hooks/<n>.sh` (+ `.py` helpers like `evidence_tracker.py`). Antigravity has no first-class hook surface per [ADR 0009](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/decisions/0009-evidence-tracker-hook.md) — silently no-op'd. Legacy single-file agentm skills (`doctor.md`, `migrate-to-diataxis.md`) and legacy sub-agents (`adversarial-reviewer.md` etc.) without frontmatter flow through the existing `adapters/` pipeline; the dispatcher only operates on crickets-shape manifests.
- **`BOUNDARY_ROOTS`** extended with `harness/{skills,hooks,agents}` so the primitives lib's `ensure_boundary_src` accepts the new sources.
- **`MANAGED_PARENTS`** extended with `.claude/hooks` so `--update` wipes the new dir before recreate.
- **`.gitignore`** — adds `__pycache__/` + `*.pyc`. The reorg import accidentally bundled two `.pyc` files from a prior local test run; deleted in this release + ignored going forward.

### Internal

- **`harness/skills/memory/scripts/__pycache__/*.pyc`** — deleted (bundled-by-accident in the V4 #36 import commit; now gitignored).
- **`scripts/install-plugin.sh`** — path references updated post-relocation: `SRC_PLUGINS` now resolves to `$HARNESS_ROOT/harness/plugins` (was `$TOOLKIT_ROOT/plugins`); banners say "agentm plugins" not "crickets plugins"; provenance note in top comment.
- **HLD V4.2 subsections added** to both `crickets/wiki/explanation/designs/agent-memory-evolution.md` (Architecture § "V4 release milestones") and `crickets/wiki/explanation/designs/device-wide-architecture.md` (Lifecycle § v0.2). Both HLDs are cross-linked from this CHANGELOG entry.
- **CI hotfix** — `pii-guardrails` job's `actions/checkout@v4` step bumped to `fetch-depth: 0`. gitleaks's parent-walk (`git log <base>^..<head>`) was failing on the default shallow checkout.

### Migration

**For v3.x users:** No vault-side migration required. Re-install agentm + crickets:

```bash
cd ~/Antigravity/agentm && git pull && git checkout v4.0.0
cd ~/Antigravity/crickets && git pull && git checkout v2.0.0
bash ~/Antigravity/crickets/install.sh <target-project>
bash ~/Antigravity/agentm/install.sh <target-project>
```

Crickets ships first (base primitives + 3 evaluator sub-agents + 3 operator-control hooks); AgentM ships second (compound skills + memory hooks + memory-idea-researcher + plugins layer). The compound skills + memory hooks land at the same `.claude/skills/`, `.claude/hooks/`, `.agents/skills/` destinations Crickets v1.x used; your vault content is untouched.

**Legacy `<project>/.harness/` paths stay supported** in v4.0.0. The hard-cut deprecation (vault-as-canonical-context: `<vault>/projects/<slug>/_harness/`) moves to whichever v4.x release ships state migration (ROADMAP-V4 #26). Deprecation banners + read fallback stay in v4.0.0.

**Plugin users (`install-plugin.sh`):** the script moved from `crickets/scripts/` to `agentm/scripts/`. Update any local automation that referenced the old path.

### Cross-references

- **Paired sibling release:** [Crickets v2.0.0](https://github.com/alexherrero/crickets/releases/tag/v2.0.0) — Catalog narrowed to base primitives.
- **HLD updates:**
  - [agent-memory-evolution.md § V4 release milestones](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/agent-memory-evolution.md) — V4.1 + V4.2 retroactively captured per `hld-evolution-update-on-major-release`.
  - [device-wide-architecture.md § Lifecycle v0.2](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/device-wide-architecture.md) — V4.2 documented as the foundational V4 build.
- **ADRs referenced:** [ADR 0012 — device-wide-by-default](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/decisions/0012-device-wide-by-default.md) (locked the decision; this release implements it on the AgentM side).
- **Plan:** `.harness/PLAN.md` plan #19 — coordinated paired release pair #11. Toolkit-first per `coordinated-release-order`.

### Deferred to subsequent v4.x releases

- **State migration** + hard-cut deprecation of `<project>/.harness/` paths — ROADMAP-V4 #26 (the next BUILD plan).
- **Global install scope** (`--scope user`, ~/.claude/`) — ROADMAP-V4 #30.
- **Auto-detect bootstrap** (first-conversation-detection in a project that hasn't been configured) — ROADMAP-V4 #32.
- **Documenter vault-context resolution** (resolver chain for which vault dir docs draft from) — ROADMAP-V4 #35.
- **Vault folder rename** `personal-projects/` → `projects/` — ROADMAP-V4 #26 (paired with the state migration).
- **First-run vault detection in installer** — ROADMAP-V4 #30.
- **Crickets-sibling auto-detect + clone** in agentm installer — operator-friendly UX nicety; not a correctness gap. Currently both repos require independent installer invocations.

---

## [v3.2.0] — 2026-05-25 — Doctor probes for Antigravity 2.0 + Antigravity CLI primitives

Minor — **harness-side doctor probes for the new Antigravity 2.0 + Antigravity CLI (`agy`) host surface**. Paired with `crickets` v1.2.0 (the toolkit-side support) — see [crickets v1.2.0 release notes](https://github.com/alexherrero/crickets/releases/tag/v1.2.0). Together with crickets v1.2.0, ships ahead of the 2026-06-18 Gemini CLI consumer sunset.

### Changed

- **`harness/skills/doctor.md`** — added 3 new live probes for Antigravity 2.0:
  - **Probe 7**: agy v1.0.2+ discoverability (`agy --version` + `~/.gemini/config/plugins/` exists).
  - **Probe 8**: skill discovery at `.agents/skills/` (plural — v1.2.0 crickets convention per crickets ADR 0011). Detects the v1.0.x `.agent/` (singular) path as a migration trigger and emits a clear fail signal pointing at `bash install.sh --update <project>`.
  - **Probe 9**: plugin discovery via `install-plugin.sh --list` + `plugin.json` validation against the standard schema (matches the 5 official Google-shipped plugins observed in `~/.gemini/config/plugins/`).
- **Adapter detection** for Antigravity updated from `.agent/workflows/` → `.agents/workflows/` (plural) per the v1.2.0 path migration. Adapter table now reads "Antigravity 2.0 / agy CLI".
- **Invocation table** updated: removed the legacy Gemini row; Antigravity 2.0 + agy share a single invocation path reading from `.agents/skills/doctor/SKILL.md`.

### Cross-references

- Paired sibling release: [crickets v1.2.0](https://github.com/alexherrero/crickets/releases/tag/v1.2.0) — `kind: plugin` + `.agents/` (plural) dispatch + Antigravity 2.0 host support.
- Plan #16 task 15 — doctor probe additions (`agentm/.harness/PLAN.md` operator-local).
- [crickets ADR 0011](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/decisions/0011-antigravity-2-host-support.md) — the host-support decision driving these probes.

### Why the small footprint

The Antigravity 2.0 customization surface is owned by `crickets` (the toolkit ships into target projects); the harness's role is to verify customizations are wired up correctly. The doctor skill is the natural integration point — 3 new probes cover the new surfaces. No phase-spec changes; no adapter changes (the harness's own adapter dirs already follow the right convention via the underlying installer); no breaking changes.

## [v3.1.0] — 2026-05-25 — Repo rename agentic-harness → agentm + cross-ref sweep

Minor — **repo rename release**. The GitHub repo for this project is now `alexherrero/agentm` (was `alexherrero/agentic-harness`). Brand name (AgentM) was always the operator-facing label; the rename brings the URL slug + clone path in line with the brand. Paired with `alexherrero/crickets` v1.1.0 (the customization toolkit, was agent-toolkit) — see [crickets v1.1.0 release notes](https://github.com/alexherrero/crickets/releases/tag/v1.1.0).

GitHub installs HTTP redirects from the old URLs to the new ones automatically — existing clones, links, and bookmarks keep working without action. New clones should use `https://github.com/alexherrero/agentm.git`.

### Changed

- **Repo URL** github.com/alexherrero/agentic-harness → github.com/alexherrero/agentm. Old URL 301-redirects to new permanently.
- **Recommended local sibling-clone path** ~/Antigravity/agentic-harness/ → ~/Antigravity/agentm/. Operators with the old path can `mv` locally + `git remote set-url origin` to migrate.
- **All cross-references** to the old names swept across the repo: README.md, wiki/ pages (including wiki/Home.md, wiki/reference/Compatibility.md, all ADRs + how-tos), AGENTS.md, CLAUDE.md, CONTRIBUTING.md, harness/ canonical phase specs + skills, adapters/ (including legacy gemini adapter dir), scripts/, lib/, templates/, .github/workflows/, CHANGELOG.md historical entries, extensionless files (templates/wiki/.diataxis, .gitleaks.toml). ~595+ occurrences across ~115 files; zero remaining post-sweep verification.
- **One ADR file renamed**: 0006-agent-toolkit-split.md → 0006-crickets-split.md (via `git mv`).
- **One .harness/ archive renamed**: PLAN.archive.20260512-agent-toolkit-split.md → PLAN.archive.20260512-crickets-split.md (operator-local).
- **CI badge URLs** still resolve correctly (point at new URL + GitHub's auto-redirect handles the old).
- **Sibling repo references** updated throughout to point at alexherrero/crickets instead of alexherrero/agent-toolkit.
- **Phase-gated workflow** + **all behavior** unchanged. Pure rename + cross-reference sweep; no API surface or installer behavior changes.

### Internal

- Mass sed sweep `s/agentic-harness/agentm/g` + `s/agent-toolkit/crickets/g` across all text files in both repos (extensions + extensionless).
- Local sibling-clone dir renamed from ~/Antigravity/agentic-harness/ → ~/Antigravity/agentm/; git remote updated.
- Vault dirs renamed: personal-projects/agentic-harness/ → agentm/ and personal-projects/agent-toolkit/ → crickets/. All vault entries swept (~43 files, 157 occurrences).
- Operator-local ~/.claude/CLAUDE.md imports updated to @~/Antigravity/agentm/AGENTS.md + @~/Antigravity/crickets/AGENTS.md.
- The operator's dotfiles repo also swept (~45 files).
- `alexherrero/alexherrero` profile README updated to point at new repo URLs.

### Cross-references

- Paired sibling release: [crickets v1.1.0](https://github.com/alexherrero/crickets/releases/tag/v1.1.0) — the customization toolkit (was agent-toolkit)
- Plan #15 task 11 — README refresh closing task (final task of the plan)

## [v3.0.1] — 2026-05-24 — AgentM logo hero + brand asset set (harness-only PATCH)

Patch — **first visual brand iteration**. Adds the AgentM logo asset set and refreshes `README.md` with a centered logo hero, italic tagline, and reorganized badge layout per the new [[personal-comms-style]] public-surface conventions. Designed in Claude.ai Artifacts.

**No behavior changes.** Pure docs + asset additions; harness behavior unchanged. **Not paired with Crickets this round** — Crickets assets land separately when those arrive; this is a solo harness PATCH. Plan #15 task 1 close-out (Wave 1 of the README refresh).

### Added

- **`assets/agent-m/`** — AgentM primary mark in 4 treatments (standard / clean / transparent / clean-transparent) × multiple PNG sizes (16 / 32 / 48 / 64 / 128 / 256 / 512 / 1024 / 2048) + SVG wrappers. ~27 asset files.
- **`assets/m-monogram/`** — secondary "M" letter mark in true-vector SVG + transparent variants + PNG sizes (16 → 2048). ~14 asset files.
- **`assets/index.html`** — brand-asset preview page showing all variants on light / dark / checkered backgrounds. Includes brand palette swatch (`--ink: #0a0a0a` + `--paper: #f4efe6`) and typography choices (Inter Tight + JetBrains Mono).

### Changed

- **`README.md` hero** — centered logo hero (`assets/agent-m/agent-m-clean-transparent-512.png` at displayed 256px), italic tagline (*"Persistent agentic memory + phase-gated engineering harness."*), and reorganized badge layout into two centered blocks (test/release/license + host-compat). H1 swapped from markdown `#` to `<h1 align="center">` for visual coherence with the centered hero. Rest of the README untouched.

### Internal

- 1 commit on this side: [`da206d6`](https://github.com/alexherrero/agentm/commit/da206d6) (assets + README) + this v3.0.1 release commit.
- **First visual asset commit since repo inception** — establishes `assets/` as the brand-asset convention going forward.
- **Crickets has no corresponding change this round** — Crickets assets will land in a separate `crickets` PATCH when those are designed.
- **Operator-review-gated** per [[docs-prose-style]] workflow; explicit approve-and-ship green-light received before push.

## [v3.0.0] — 2026-05-24 — AgentM V3 close-out (paired with toolkit v1.0.0 — Crickets 1.0)

Major — **AgentM V3 ships**. The harness version now matches the memory implementation V-versioning: V3 is the merged-Obsidian-and-GDrive vault with auto-recall in every harness phase + controlled write under the permeable A3 boundary + the full `/memory` skill surface on the Crickets side. Paired with [`crickets v1.0.0`](https://github.com/alexherrero/crickets/releases/tag/v1.0.0) which ships **Crickets 1.0** — the toolkit's 1.0 commitment to a stable public API surface.

**What AgentM V3 is** (in operator-facing terms):

- The system as a whole — this repo + Crickets + your AgentMemory vault folder, working together.
- Markdown-and-frontmatter knowledge layer that lives in a folder your agent reads at every session start, can write to under controlled conditions, and that the harness's phase commands hook into at natural boundaries (`/setup` / `/plan` / `/work` / `/review` / `/release` / `/bugfix`).
- Self-modulating offer-save (confidence-thresholded), cursor-tracked promotion, evidence-tracked task closeouts, quality-gates bundle for one-command install.

**What V3 doesn't yet do** (deferred to V4, on its own roadmap):

- Vectorized recall on top of markdown / dynamic retrieval during conversation
- Conversational surface ("open a project file for M" / "list my active projects")
- Multi-domain scope beyond dev (vacation planning, sourdough notebooks, workshop builds, research, learning)
- Cross-surface protocol (Claude.ai / Gemini / Antigravity reading the same vault)
- Vault-backed harness state (move `.harness/PLAN.md` + `progress.md` into the vault)
- FRIDAY-style natural-extension surface

V4 design space lives in `.harness/ROADMAP-AgentMemoryV4.md` (operator-local; `.harness/` is gitignored). Full V1→V4 evolution narrative in the new HLD on the Crickets side: [Agent Memory Evolution](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/agent-memory-evolution.md).

### What shipped across the V3 arc (v1.0.0 → v3.0.0)

13 paired releases over ~12 days. Plan-by-plan rollup:

| Plan | Theme | Versions |
|---|---|---|
| #0 | Codex-removal sweep | v1.0.0 |
| #1 + #2 | crickets repo split + install scope | v2.0.0 + toolkit v0.5.0 |
| #3 | Fresh-context evaluator sub-agent | v2.1.0 + toolkit v0.6.0 |
| #4 + #5 | Base hooks: kill-switch + steer + commit-on-stop | v2.2.0 + toolkit v0.7.0 |
| #6 | Design skill v1 | v2.3.0 + toolkit v0.8.0 |
| (patch) | External-review-handoff option | v2.3.1 + toolkit v0.8.1 |
| #15 | Gemini-CLI host removal | v2.4.0 + toolkit v0.9.0 |
| #18 | Local-only embeddings + BGE-large default | v2.4.1 + toolkit v0.9.2 |
| #7a + #7b | AgentM Core + Discovery + Mining | v2.4.2 + toolkit v0.10.0 (closed after 5/5 + 7/7 parts) |
| #13 | `diataxis-author` skill | v2.4.3 + toolkit v0.11.0 |
| #8 | Auto-context into harness phases | v2.5.0 + toolkit v0.11.1 |
| #9 | Evidence-tracking for `/work` | v2.6.0 + toolkit v0.12.0 |
| #10 | Quality-gates bundle | v2.6.1 + toolkit v0.13.0 |
| #12 + #27 + #31 | V3 close-out (retrospective + AgentM HLD + roadmap split + READMEs + 1.0/3.0 paired release) | **v3.0.0 + toolkit v1.0.0 (this release)** |

### Added

- **`README.md`** — AgentM brand-framed rewrite. Lead paragraph names AgentM, then a "What's where" table that names the four pieces (AgentM as the whole / harness this repo / Crickets the sibling toolkit / AgentMemory vault). Get-started section restored (clone both repos, point vault, install harness + Crickets bundle + memory skill, seed always-load, verify). Phases table preserved with auto-recall note. Architecture-history pointer goes to V3 retrospective + HLD on Crickets side.
- **`wiki/Home.md`** rewrite (shipped earlier in this arc, commit `ed5ab7b`) — AgentM-centric landing for the harness wiki.
- **`wiki/reference/Completed-Features.md`** v3.0.0 row.

### Changed

- **Brand**: the system is now **AgentM** in operator-facing prose. The `agentm` repo name + path literals (`AgentMemory/` vault folder, `harness_memory.py` script, `MEMORY_VAULT_PATH` env var) stay as code-side names. Per the locked branding convention.

### Internal

- **2 commits on this side** since v2.6.1: `ed5ab7b` (harness wiki Home rewrite as AgentM landing), `8c871c5` (AgentM README), plus this v3.0.0 release commit.
- **Paired-release ordering**: toolkit v1.0.0 tagged first; this release URL-links to it per `[[coordinated-release-order]]`.
- **8th consecutive paired-release pair** + first MAJOR-MAJOR pair. The harness's V-versioning (v3.0.0) now matches the memory implementation V-versioning (V3) explicitly.
- **Roadmap split** (operator-local, `.harness/` gitignored): main `ROADMAP.md` slimmed to non-V4 backlog (118 lines, was 658); new `ROADMAP-AgentMemoryV4.md` carries the 9 V4-line items; full pre-split V3-era snapshot preserved at `ROADMAP.archive.20260523-v3-complete.md`.

## [v2.6.1] — 2026-05-23 — quality-gates bundle (paired with toolkit v0.13.0)

Patch — **paired-doc-only**. Substantive change ships entirely on the toolkit side: new [`quality-gates` bundle](https://github.com/alexherrero/crickets/blob/main/bundles/quality-gates/bundle.md) one-command-installs the 4 base operator-control + verification primitives most agentm `/work` sessions want (`evaluator` sub-agent + `kill-switch` / `steer` / `commit-on-stop` / `evidence-tracker` hooks). 7th consecutive paired-release pair.

**What changes for harness users**: operators who already had the 4 primitives installed individually see no behavior change — bundle install is functionally identical to per-primitive install (same `.claude/` paths; same `settings.json` registrations). The new affordance is **one-command adoption**:

```bash
bash crickets/install.sh <target-project> --bundle quality-gates
```

instead of 5 separate `--hook <name>` / `--agent evaluator` invocations. Closes the "I forgot to install commit-on-stop and lost an hour" failure mode that surfaced repeatedly in real-world dogfood.

Triggered by [ROADMAP item #10](https://github.com/alexherrero/agentm/blob/main/.harness/ROADMAP.md). Decision rationale + 2 locked design calls Q1-Q2 + 4 load-bearing assumptions in toolkit-side [ADR 0010 — quality-gates bundle](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/decisions/0010-quality-gates-bundle.md). Operator-facing how-to at [Use The Quality-Gates Bundle](https://github.com/alexherrero/crickets/blob/main/wiki/how-to/Use-The-Quality-Gates-Bundle.md).

### Added

- **`wiki/reference/Completed-Features.md`** v2.6.1 row.

### Changed

- None. Harness phase specs unchanged; harness behavior unchanged.

### Internal

- **0 commits on this side** before the release commit — bundle is pure toolkit packaging. This v2.6.1 release commit is the only harness change.
- **Notable from this plan**: operator-driven mid-plan pivot from COPY to sibling-reference (toolkit-side design call documented in ADR 0010). 2 cross-platform Python gotchas caught + fixed mid-plan in the toolkit installer (pwsh `Join-Path` doesn't `mkdir`; inline `python3 -c open()` uses cp1252 on Windows). Same family as prior plans' cross-platform-Python-gotcha pattern.
- **Paired-release ordering**: toolkit v0.13.0 tagged first; this release URL-links to it per `[[coordinated-release-order]]`.

## [v2.6.0] — 2026-05-23 — Evidence-tracking for /work (paired with toolkit v0.12.0)

Minor — second non-doc-only paired pair in the recent run (after v2.5.0). Harness ships the **`/work` §5b spec amendment** documenting the contract for the new `evidence-tracker` base hook in [`crickets v0.12.0`](https://github.com/alexherrero/crickets/releases/tag/v0.12.0). Default-FAIL evidence enforcement: every PLAN.md task starts with `evidence-met=false`; the agent must demonstrably READ relevant spec/test/evidence files before a `Write`/`Edit` that flips `[ ]` → `[x]` is allowed. Hook blocks otherwise.

**What changes for operators**:
- With `crickets` installed + the `evidence-tracker` hook in place: `/work` task closeouts gain a deterministic verification gate. Hook fires PreToolUse on `Read|Write|Edit`; records reads; blocks unmet-evidence flips with a helpful stderr message + 3 recovery paths.
- Without those prerequisites: **zero behavior change**. Hook absent → no enforcement → `/work` runs as it always has.

Triggered by [ROADMAP item #9](https://github.com/alexherrero/agentm/blob/main/.harness/ROADMAP.md). Decision rationale + 3 locked design calls Q1-Q3 + 4 load-bearing assumptions in the toolkit-side [ADR 0009 — evidence-tracker hook](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/decisions/0009-evidence-tracker-hook.md). Operator-facing how-to at [Use The Evidence-Tracker Hook](https://github.com/alexherrero/crickets/blob/main/wiki/how-to/Use-The-Evidence-Tracker-Hook.md).

### Added

- **`harness/phases/03-work.md` §5b** "Evidence-tracking (graceful-skip if not installed)" inserted between §5 Run-deterministic-gates + §6 Iterate-on-failures (~75 lines). Documents: hook trigger table; 3 task-body conventions (default heuristic / `**Evidence:** <pattern>` override / `**Evidence:** none — <rationale>` opt-out); 3 recovery paths on block; 5 graceful-skip conditions.
- **`templates/PLAN.md`** task-block template gains optional `**Evidence:**` field hint cross-referencing §5b. Operators creating new plans see the hook surface in the template.
- **`wiki/reference/Completed-Features.md`** v2.6.0 row.

### Changed

- **4 wiki line-range anchors updated** in `wiki/explanation/GitHub-Projects-Integration.md` for the line-position shift from §5b insertion (`03-work.md#L194-L216 → #L241-L263`). Sub-letter pattern (§5b) preserves integer §-numbering — incoming wiki ref to §10 keeps citing "§10"; only line-range moves.

### Internal

- **1 commit on this side** (`2027bec`) + this v2.6.0 release commit. Toolkit-side ships substantive in 7 commits (`8c6419f` + `6e875d5` + `e6f4411` + `83fb3e7` + `a3100ab` + `4569c20` + `8793237` + `ecd8d6c` + `dfc802b`).
- **3 design calls locked at /plan time** (Q1-Q3 per ADR 0009 toolkit-side): hybrid evidence resolver / per-task PLAN.md flip gate only / explicit opt-out.
- **Sub-letter spec amendment pattern continues** — same §-numbering preservation as plan #8's §1b/§4c/§7b/§7c/§5b/§5c amendments. Wiki refs that cite "§N" stay valid across plan #9.
- **Self-hosting note**: this harness repo doesn't itself have the evidence-tracker hook installed; the spec describes the contract for projects that DO install it. First real-world dogfood happens in the next `/work` session in a project with both repos installed.
- **Paired-release ordering**: toolkit v0.12.0 tagged first; this release URL-links to it per `[[coordinated-release-order]]`.

## [v2.5.0] — 2026-05-22 — Auto-context into harness phases (paired with toolkit v0.11.1)

Minor — **first non-doc-only paired pair** in the recent run (after v2.4.0/v2.4.1/v2.4.2/v2.4.3 all doc-only on this side). Harness ships real new phase behavior: every phase command (`/setup`, `/plan`, `/work`, `/review`, `/release`, `/bugfix`) now auto-invokes MemoryVault at predictable boundaries without the agent or operator having to remember to call `/memory search` or `/memory save`. Paired with [`crickets v0.11.1`](https://github.com/alexherrero/crickets/releases/tag/v0.11.1) which ships the toolkit-side companion documentation (`Cross-Repo-Memory-Protocol.md`).

**What changes for operators**:
- With `MEMORY_VAULT_PATH` set + `crickets/skills/memory/` sibling-cloned: every phase auto-loads operator conventions + project-specific decisions + open-questions / known-issues (per phase) at its start; phases that surface durable items offer to save them at the end (self-modulating ask — high-confidence saves silently with stderr notice; low-confidence prompts).
- Without those prerequisites: **zero behavior change**. Every phase graceful-skips silently. Harness runs unchanged on systems where MemoryVault isn't adopted.

Triggered by [ROADMAP item #8](https://github.com/alexherrero/agentm/blob/main/.harness/ROADMAP.md). Decision rationale + 5 locked design calls (Q1–Q5) + 4 load-bearing assumptions in new [ADR 0007 — Auto-context into harness phases](wiki/explanation/decisions/0007-auto-context-into-harness-phases.md). Operator-facing how-to at [Use Auto-Context In Harness Phases](wiki/how-to/Use-Auto-Context-In-Harness-Phases.md).

### Added

- **`scripts/harness_memory.py`** (~520 lines, stdlib-only) — dispatcher with 4 sub-commands:
  - `recall --phase <P> --project <S>` — phase-scoped recall (loads `_always-load/` conventions + per-phase `personal-projects/<slug>/` subdirs per `_PHASE_PROJECT_DIRS` mapping); per-phase token cap via `HARNESS_RECALL_BUDGET_<PHASE>` env.
  - `offer-save --phase --project --kind --slug --content-file [--confidence] [--confidence-reason]` — self-modulating ask: `confidence ≥ HARNESS_AUTO_SAVE_CONFIDENCE_THRESHOLD` (default 0.8) silent-saves with `[auto-saved high-confidence]` stderr; below threshold prompts. `HARNESS_AUTO_SAVE_MODE` (ask/silent/off) outer envelope.
  - `plan-done-promotion --project-root . [--dry-run]` — cursor-tracked progress.md tail-scan via `.harness/.promoted-progress-cursor`. Shared between `/work` plan-done + `/release` triggers — single fire per plan-window.
  - `available` — exit 0/1 short-circuit for phase specs.
  - **3-tier toolkit discovery** (`HARNESS_MEMORY_TOOLKIT_PATH` env > sibling-clone > `~/Antigravity/crickets/`). Toolkit-absent path graceful-skips with stderr notice.
- **`scripts/vault_project.py`** (~200 lines, stdlib-only) — `read_vault_project()` with 3-tier fallback (explicit field > `github.repo` basename > git origin); `write_vault_project()` atomic merge-preserving. CLI wrapper.
- **33 unit tests** for `harness_memory.py` (`scripts/test_harness_memory.py`) across 7 classes — `TestAvailable` / `TestRecall` / `TestOfferSaveDecision` (pure logic) / `TestOfferSaveBehavior` (end-to-end with toolkit stub) / `TestOfferSaveToolkitAbsent` / `TestPlanDonePromotion` / `TestCLI`.
- **28 unit tests** for `vault_project.py` (`scripts/test_vault_project.py`) across 4 classes — read tier-1/2/3/none paths, atomic write merge-preserve + round-trip, URL-shape variety (https/ssh/file/no-.git), CLI exit codes.
- **CI step** added to all 3 OS workflows — `python3 scripts/test_vault_project.py` + `python3 scripts/test_harness_memory.py`. 61 total new test cases.
- **New [ADR 0007 — Auto-context into harness phases](wiki/explanation/decisions/0007-auto-context-into-harness-phases.md)** — full Status/Context/Decision-Q1-Q5/Consequences/Related shape matching toolkit ADRs 0007/0008. 5 design calls + 4 load-bearing assumptions with re-audit triggers.
- **New [how-to/Use-Auto-Context-In-Harness-Phases](wiki/how-to/Use-Auto-Context-In-Harness-Phases.md)** — per-phase boundary table + dispatcher CLI reference + 5-env-var matrix + 3 worked scenarios (offer-save fatigue tuning / recall budget tight / plan-done-promotion cursor confirmation) + 8 troubleshooting table rows. Length-justified inline.
- **`wiki/reference/Completed-Features.md`** v2.5.0 row.
- **Home.md + _Sidebar.md** references to new how-to + ADR.

### Changed

- **All 6 canonical phase/pipeline specs amended** via sub-letter convention (preserves integer §-numbers — incoming wiki refs that cite "§N" stay valid):
  - `harness/phases/01-setup.md` — new §1b (Auto-recall conventions + vault_project write) + §8b (Project index stub offer-save).
  - `harness/phases/02-plan.md` — new §1b (Auto-recall decisions + open-questions) + §4c (Open-questions offer-save).
  - `harness/phases/03-work.md` — new §1b (Auto-recall task-relevant decisions + known-issues) + §7b (Remember-this offer-save, 3-kind taxonomy decision/gotcha/workflow) + §7c (Plan-done-promotion on final task flip).
  - `harness/phases/04-review.md` — new §2b (Recall-only conventions — read-only by design; "a reviewer that writes biases toward confirming its own findings").
  - `harness/phases/05-release.md` — new §1c (Auto-recall decisions for changelog framing) + §5b (Decisions offer-save after CHANGELOG draft) + §5c (Progress.md tail-scan via plan-done-promotion — shared cursor with `/work` §7c).
  - `harness/pipelines/bugfix.md` — new §2b (Auto-recall known-issues at Analyze) + §4b (Gotcha offer-save at Verify; cap at 1 per /bugfix; ADR write operator-controlled not auto).
- **4 wiki line-range anchors updated** in `wiki/explanation/GitHub-Projects-Integration.md` + `wiki/explanation/decisions/0003-ProjectsV2-Ownership-And-Linking.md` for the line-position shifts (sub-letter pattern keeps §-numbers stable; only line ranges move).

### Internal

- **10 commits across plan #8** on this side, then this v2.5.0 release commit: `9ccc020` + `34d21e9` (vault_project helper + PII scrub) + `17b2061` (harness_memory dispatcher) + `aebf189` (01-setup) + `44d0ba1` (02-plan) + `b3f653b` (03-work) + `3a9fb32` (04-review) + `ddfb5c0` (05-release) + `d134c5a` (bugfix.md) + `132a42e` (docs pass: ADR 0007 + how-to + Completed-Features + 11 ADR-number fixes). Toolkit side: 1 commit (`9176bc2` Cross-Repo-Memory-Protocol.md + Home.md ref).
- **5 design calls locked at /plan time** (Q1–Q5 per ADR 0007): per-phase budget envs / vault_project 3-tier auto-detect / silent graceful-skip / self-modulating ask with confidence threshold / dual-trigger cursor-tracked promotion.
- **Operator clarifications mid-plan**: Q4 revised from flat "ask" default to **self-modulating ask** (agent confidence threshold gates silent-vs-prompt); Q5 revised from "release-only trigger" to **dual-trigger middle ground** (plan-done AND release; shared cursor). Both revisions baked into dispatcher implementation + spec amendments + ADR 0007.
- **ADR-number correction**: PLAN.md task 9 said ADR 0009 (conflated with toolkit numbering); harness ADRs go 0001–0006 so the new ADR landed as 0007. 11 inbound refs across the 6 amended spec files updated in task 9's docs commit.
- **PII scanner false-positive caught mid-plan** (task 1 commit `9ccc020`): canonical SSH-form URL + a personal-path-shaped file:// URL in test fixtures flagged as PII; scrubbed to `example.com` + neutral `/srv/git/` placeholders in `34d21e9`. (Same pattern hit again on this release commit `76d17a6` when I described the scrub in this entry — fixed forward via the next commit.)

## [v2.4.3] — 2026-05-22 — diataxis-author skill (paired with toolkit v0.11.0)

Patch — paired-doc-only release pairing with [`crickets v0.11.0`](https://github.com/alexherrero/crickets/releases/tag/v0.11.0). Substantive change ships entirely on the toolkit side: new `diataxis-author` skill with 5 sub-commands (`/diataxis author` + `check` + `repair` + `migrate` + `classify`) covering the full Diátaxis-wiki lifecycle. Subsumes harness's `migrate-to-diataxis` predecessor (deprecated 2026-05-22 in commit `d4d4adf`; predecessor file removal in a follow-up harness PATCH after dogfood). **4th consecutive paired-release-as-documentation pair** (after v2.4.0/v2.4.1/v2.4.2).

Harness-side changes for this release pair:

1. **`harness/skills/migrate-to-diataxis.md`** gains NOTE-WARNING deprecation block (shipped in commit `d4d4adf` 2026-05-22 alongside toolkit Part 4 push). Predecessor file stays through v1 dogfood; full removal lands in a follow-up harness PATCH release.
2. **No phase-spec or adapter changes** — the toolkit's `/diataxis` sub-commands are operator-invokable; harness `/release` documenter dispatch remains unchanged. Future harness PATCH could amend `/release` to call `/diataxis check` when the skill is installed (graceful-skip otherwise); deferred from v1 to keep change surface narrow.
3. **CHANGELOG + Completed-Features.md row** documenting the paired release.

Triggered by [ROADMAP item #13](https://github.com/alexherrero/agentm/blob/main/.harness/ROADMAP.md). Implemented as plan #13 (5 parts: scaffold + author-classify + check-repair + migrate-subsume + AgentMemory-docs-release). Decision rationale + 4 locked design calls + 4 load-bearing assumptions in [toolkit-side ADR 0008](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/decisions/0008-diataxis-author.md). Parent design at [diataxis-author](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/designs/diataxis-author.md) (Status: launched as of this release).

**Why this matters for harness users**: operators with the crickets installed gain five new `/diataxis` sub-commands on next install. Drift detection (`/diataxis check`) becomes a regular auditing tool alongside `check-wiki.py --strict`. The `migrate-to-diataxis` predecessor still works through v1 dogfood for operators with existing installs, but new migrations should use `/diataxis migrate` for the additional capabilities (per-repo `.diataxis-conventions.md` auto-seed + delegation to `/diataxis repair` for mode-mixed splits + AgentMemory convention sync).

### Added

- **CHANGELOG.md v2.4.3 entry** + **Completed-Features.md row** for the paired release.

### Changed

- **`harness/skills/migrate-to-diataxis.md`** — NOTE-WARNING deprecation block + redirect to `/diataxis migrate` (committed `d4d4adf` 2026-05-22).

### Internal

- **Plan #13 close-out**: 5/5 parts shipped across 8 toolkit commits + 1 harness commit. Plan archived to `.harness/PLAN.archive.20260522-diataxis-author-part-5.md` (sibling archives for parts 1-4). ROADMAP item #13 moves to Completed.
- **Second real dogfood of `/design` skill** (after MemoryVault parent design closed 2026-05-20 + 2026-05-22). Parent design transitions `final → launched` automatically per `/design` lifecycle.
- **3 Windows-specific CI failures caught + fixed mid-plan** per `[[wake-on-ci-pattern]]`: Start-Process multi-word arg split (Part 2 `caf3c5a`); `git mv` cwd dependence + cp1252 stdout encoding crash on `→` arrow (Part 4 `c5b32fd` + `79cf283`). Pattern locked: cross-platform Python scripts must defensively configure encoding + line endings + invocation patterns. Same family of bugs as Part 4 of plan #18 (CRLF line endings).

## [v2.4.2] — 2026-05-22 — MemoryVault Discovery + Mining (paired with toolkit v0.10.0)

Patch — second MemoryVault roadmap item closes. Paired with [`crickets v0.10.0`](https://github.com/alexherrero/crickets/releases/tag/v0.10.0) which ships the substantive feature set: five new `/memory` sub-commands (`/memory index-skills` + `/memory reflect corpus` + `/memory discover-skills` + `/memory adapt-skills` + `/memory watchlist`) that turn the vault from a static curated store into a living surface.

Harness-side changes for this release pair are **doc-only** per the paired-release-as-documentation pattern established in v2.4.0 + v2.4.1. The harness hasn't owned customizations since the v2.0.0 split; discovery + mining lives entirely on the toolkit side. The harness's role in plan #7b is closing out the active plan + moving ROADMAP item #7b to Completed.

Triggered by [ROADMAP item #7b](https://github.com/alexherrero/agentm/blob/main/.harness/ROADMAP.md) which had been queued from plan #7a's design-skill output (plan #6 dogfood). Implemented as plan #7b (7 tasks across 8 toolkit commits). Decision rationale + 7 locked design calls live in [toolkit-side ADR 0007 — MemoryVault Discovery + Mining](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/decisions/0007-memoryvault-discovery.md) — no new harness-side ADR (discovery + mining is a toolkit-side concern; harness inherits via its toolkit-customization dependency).

**Why this matters for harness users**: the harness itself is unchanged. Operators who installed the memory skill via the toolkit gain five new `/memory` sub-commands on next install. The personal-skills indexer auto-runs from `bash crickets/install.sh ~/their-project` (against the toolkit's own `skills/` + sibling `agentm/.claude/skills/`); the cadence-checked skill-discovery scan auto-fires from the existing `memory-reflect-idle` hook (no operator action required); the adapt-don't-import workflow + watchlist review are operator-invoked when ready. **Adapt-don't-import is architecturally enforced** — the `adapt-evaluator` sub-agent's write allowlist physically prevents auto-fork into `crickets/skills/`; the operator's manual authoring step is the only path to a real skill.

After this release pair ships, ROADMAP item #7b moves to Completed; the next ROADMAP item per the locked execution order is **#13 diataxis-author skill** (with smaller items #19-#22 queued in parallel: Ideas.md format redesign, transfer-context × AgentMemory integration, harness self-audit skill, cross-surface AgentMemory protocol).

### Added

- **`.harness/PLAN.archive.20260522-memoryvault-discovery-mining.md`** — archived plan #7b PLAN.md with 7/7 tasks `[x]` + full per-task narrative.
- **Completed-Features.md row** for plan #7b — overview entry + dated section narrative.

### Changed

- **`.harness/ROADMAP.md`** — item #7b moved from active table to the Completed section with full narrative (releases shipped + what shipped end-to-end + notable patterns established + deferred items).
- **`.harness/PLAN.md`** — promoted from queued-plans/ to active for the next roadmap item per the established `/release` lifecycle hook pattern.

### Internal

- **Plan close-out pattern**: plan #7b followed the same shape as plan #7a (5 substantive code tasks + 2 batch tasks for docs + release); pre-authorized autonomous-batch execution mode for tasks 5+6+7 (decided during task 1 close-out) saved 2 approval cycles for ~30% of remaining scope.
- **Per-task narratives** captured in `.harness/progress.md` between 2026-05-21 and 2026-05-22, one entry per task close-out + one end-of-plan summary.

## [v2.4.1] — 2026-05-20 — Local-only embeddings (paired with toolkit v0.9.2)

Patch — embedding-mode collapse paired with [`crickets v0.9.2`](https://github.com/alexherrero/crickets/releases/tag/v0.9.2). **Drops the Voyage/Anthropic API embedding mode from the toolkit's memory skill; local `sentence-transformers` is now the only production mode.** Default model upgraded `all-MiniLM-L6-v2` → `BAAI/bge-large-en-v1.5` (1024-d native; ~1.3GB on disk + ~1.5GB RAM at runtime; PyTorch MPS on Apple Silicon for acceleration).

Harness-side changes for this release pair are **doc-only** per the paired-release-as-documentation pattern established in v2.4.0. The harness hasn't owned customizations since the v2.0.0 split (when `dependabot-fixer` + `ship-release` migrated to `crickets`); the embedding-mode refactor happens entirely on the toolkit side. The harness's role in plan #18 is acknowledging the v0.9.2 toolkit shape in its docs + framing the paired release.

Triggered by [ROADMAP item #18](https://github.com/alexherrero/agentm/blob/main/.harness/ROADMAP.md) (added 2026-05-20 mid-flight of plan #7a part 5 / seed-pass; task 6 of seed-pass needed a worthwhile embedding model for sample-recall validation, which forced the embed-refactor work first). Implemented as plan #18 (7 tasks; this release pair is task 7). Decision rationale lives in [toolkit-side ADR 0001's 2026-05-20 amendment](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/decisions/0001-crickets-purpose.md#amendment-2026-05-20) — no new harness-side ADR (the embedding-mode decision is a toolkit-side concern; harness inherits via its dependency on toolkit customizations).

**Why this matters for harness users**: the harness itself is unchanged. Operators who installed the memory skill via the toolkit see the embedding-mode change on next install (`bash crickets/install.sh ~/their-project` runs the new `install_python_deps()` step by default; `--no-python-deps` opts out). Existing 384-d vec-indexes invalidate due to the dim bump 384 → 1024 — the toolkit's new `vec_index.py rebuild` subcommand handles migration with a graceful-skip + clear stderr message on first invocation that detects the dim mismatch.

After this release pair ships, plan #7a part 5 (seed-pass) resumes at task 6 (validate via sample recalls) using the new BGE-large model. Plan-#18-driven detour is complete; the MemoryVault Core roadmap (#7a) resumes its sequential execution.

### Added

- **`wiki/reference/Completed-Features.md`** v2.4.1 overview row + full narrative section (What shipped / Why this shape / Doesn't do / Tracked as / Related — mirrors v2.4.0 format).

### Changed

- Adapter wrappers (`.claude/commands/*.md` + Antigravity adapter equivalents) untouched — canonical-reference inheritance: adapters point at `harness/phases/` specs which are themselves untouched in this release.
- No changes to harness phase specs (no embedding-related logic in the harness; embedding is wholly a toolkit-side concern via the memory skill).

### Internal

- **Paired-release-as-documentation pattern (continued from v2.4.0)**: this is the second consecutive paired release where the substantive change is toolkit-side and the harness ships doc-only. The pattern keeps version cadences readable for operators tracking changes across both repos — they don't have to wonder "why did toolkit ship a MINOR but harness didn't?"
- **First post-#18 install on harness side**: operators who run `bash crickets/install.sh ~/their-project` after this release pair will see the new `==> python deps` install step. Operators can opt out via `--no-python-deps` if they manage Python deps via virtualenv / conda / system packages, or accept the install (sentence-transformers + transitive deps total ~1.5GB+ on first pull; BGE-large model downloads lazily ~1.3GB on first `/memory save` or `embed.py --mode local`).
- **Plan #18 was inserted mid-flight of plan #7a part 5** (seed-pass) — first time a plan was inserted into the queue mid-execution rather than queued at the end. The mechanism: archive the active PLAN.md to `.harness/PLAN.paused.YYYYMMDD-<slug>.md`, write the new plan as the active PLAN.md, execute it, then restore the paused plan as the new active PLAN.md after the inserted plan completes. This pattern is captured in plan #18's "How to resume" section + this CHANGELOG entry as precedent for future mid-flight insertions.

## [v2.4.0] — 2026-05-17 — Gemini-CLI host removal (paired with toolkit v0.9.0)

Minor — host-scope reduction paired with [`crickets v0.9.0`](https://github.com/alexherrero/crickets/releases/tag/v0.9.0). **Drops standalone Gemini CLI as a supported host** across the personal-dev-env. Keeps Claude Code + Antigravity (Gemini-in-Antigravity is a different surface — IDE-level integration, not standalone CLI).

Harness-side changes for this release pair are **doc-only**. The harness hasn't owned customizations since the v2.0.0 split (when `dependabot-fixer` + `ship-release` migrated to `crickets`); the customization sweep happens entirely on the toolkit side. The harness's role in plan #15 is acknowledging the host-scope reduction in its docs + framing the paired release.

Triggered by [ROADMAP item #15](https://github.com/alexherrero/agentm/blob/main/.harness/ROADMAP.md) (added 2026-05-16 during plan #7a part 1 task 1 ship). Implemented as plan #15 (7 tasks; this release pair is task 7). Decision rationale lives in [toolkit-side ADR 0006](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/decisions/0006-gemini-cli-host-removal.md) — no new harness-side ADR (the host-scope decision is a toolkit-side concern; harness inherits via its dependency on toolkit customizations).

### Added

- **`wiki/reference/Completed-Features.md`** v2.4.0 overview row + full narrative section (What shipped / Why this shape / Doesn't do / Tracked as / Related — mirrors v2.3.x format).

### Changed

- Adapter wrappers (`.claude/commands/*.md` + Antigravity adapter equivalents) untouched — canonical-reference inheritance: adapters point at `harness/phases/` specs which are themselves untouched in this release.
- No changes to harness phase specs (no host-related conditionals to update — the harness phases don't reference specific hosts by name; host scope is decided by toolkit-side manifests).

### Internal

- **Paired-release-as-documentation pattern**: when the substantive change lives entirely on one side of the toolkit/harness split, the other side still ships a paired release with framing-only content. This keeps the two repos' version cadences readable for operators tracking changes — they don't have to wonder "why did toolkit ship a MINOR but harness didn't?". v2.4.0 is the documentation-acknowledgement counterpart to v0.9.0.
- **First post-#15 install on harness side**: operators who run `bash crickets/install.sh` against an agentm install will see the legacy-cleanup prompt fire if `.agents/skills/` exists from a prior install. The harness's `--update` path (separate from toolkit's `--update`) is unaffected — harness doesn't manage `.agents/`.

## [v2.3.1] — 2026-05-16 — `/plan` external-review-handoff option (paired with toolkit v0.8.1)

Patch — additive only, no breaking changes. Adds an **external-review-handoff option** to the harness's `/plan` phase, mirroring the option added to `crickets`'s `/design` skill in [v0.8.1](https://github.com/alexherrero/crickets/releases/tag/v0.8.1). Operators can now hand off a drafted `.harness/PLAN.md` to Antigravity IDE for inline-comment review + Gemini-applies-comments revision, then resume in Claude Code with a diff-on-resume pass against a pre-handoff snapshot.

Dogfood-driven amendment from plan #6's first real design exercise (MemoryVault): the inline block-by-block walk pattern works but tires fast on long content. Antigravity's native inline-comment UI + Gemini-applies-comments pattern is dramatically better for review-style work; the new option lets operators reach for that workflow on long plans without leaving the harness.

Paired with [`crickets v0.8.1`](https://github.com/alexherrero/crickets/releases/tag/v0.8.1), which adds the same option to `/design author` Step 5 + Step 6 + `/design translate` Step 4. Shared template (`crickets/skills/design/templates/transfer-context.md`), shared workflow shape, shared cleanup discipline across both repos.

### Mechanics

When the operator picks "Hand off for external review" after the agent drafts `.harness/PLAN.md`:

1. **Pre-handoff snapshot** at `.harness/PLAN.pre-handoff-<YYYYMMDDhhmmss>.md` — full copy used on resume to diff against revised version.
2. **Transfer-context file** at `.harness/transfer/plan-<YYYYMMDDhhmmss>.md` — uses the toolkit-side template; `DOC_TYPE: plan` triggers plan-specific guardrails (harness PLAN.md shape per `templates/PLAN.md`; Status lifecycle `draft → in-progress → done` don't-transition; paragraph-long Status:[x] narratives required; Locked design calls section at the bottom is load-bearing). Inlines dev-flow conventions (Antigravity won't see device-global `~/.claude/CLAUDE.md`) + operator intent extracted from brief + Goal sections + recent decisions extracted from the plan's `## Locked design calls` section + most recent `.harness/progress.md` entries.
3. **Handoff prompt** output with explicit Antigravity steps: open `.harness/PLAN.md` + transfer-context file, add inline comments via Antigravity's native UI, ask Gemini to apply per the transfer-context. Gemini revises + writes change-summary log at `.harness/PLAN.diff.md`.
4. **Resume flow** (`/plan --resume-external-review` or natural "plan review complete"): harness reads revised PLAN.md + change-summary log, diffs against pre-handoff snapshot, surfaces findings (task list changes / verification spec changes / `## Locked design calls` modifications / Gemini's adjacent-issue suggestions), asks Accept / Iterate / Discard. Accept archives snapshot + transfer-context to `.harness/transfer/_archive/`; Iterate regenerates for another round; Discard restores from snapshot.

### Added

- **`harness/phases/02-plan.md` §4b "External-review handoff (optional, alternative to inline iteration — v2.3.1+)"** — new section between §4 (Write PLAN.md) and §5 (Update features.json) documenting the when-to-offer trigger, the pre-handoff snapshot write, the transfer-context generation (with `DOC_TYPE: plan` guardrails), the handoff prompt output, and the resume flow with diff-on-resume + Accept/Iterate/Discard. Cross-references the toolkit-side ADR 0004 amendment as the design rationale (shared design across both repos).

### Changed

- Adapter wrappers (`.claude/commands/plan.md` + Antigravity adapter) untouched — canonical-reference inheritance: adapters point at `harness/phases/02-plan.md` and pick up the new §4b automatically.

### Internal

- First cross-repo dogfood-driven amendment shipped as a coordinated patch pair. Pattern: ship v1 of both repos, dogfood on a real exercise (MemoryVault `/design author`), surface gaps that apply to both surfaces (the `/design` skill on toolkit + the `/plan` phase on harness), ship paired patches with the amendment captured in the toolkit-side ADR (one ADR for both since the design is shared).
- Implementation lives entirely in phase spec documentation. No script changes, no adapter changes, no template changes (the harness reuses the toolkit-side `transfer-context.md` template). Harness-side install validates toolkit presence; graceful-skip warning if toolkit is not installed (operator gets a message: "External-review handoff requires `crickets` v0.8.1+ installed alongside; toolkit not detected — inline review only").
- Re-audit triggers in the toolkit-side ADR 0004 amendment fire after the next 3-5 real external-review handoffs on either skill point — surfaces apply to both repos.

## [v2.3.0] — 2026-05-15 — `/release` + `/setup` integration for crickets's `/design` skill (additive)

Additive minor — no breaking changes. Two harness extensions that integrate with the new [`crickets v0.8.0`](https://github.com/alexherrero/crickets/releases/tag/v0.8.0) `/design` skill: a `/release` lifecycle hook that auto-promotes queued plans + transitions design Status `final → launched` + surfaces launched designs in the wiki; and a `/setup` scaffolding extension for the `wiki/explanation/designs/` landing dir. Plus a small `/work` Step 11 summary template enhancement that applies to any harness install with a ROADMAP-driven multi-plan project.

Paired with [`crickets v0.8.0`](https://github.com/alexherrero/crickets/releases/tag/v0.8.0), which ships the `/design` skill itself with three sub-commands (`author` / `translate` / `sequence`). The harness extensions in this release light up the integration points the toolkit-side skill writes to:

- `/design sequence` writes a first PLAN.md to `<project>/.harness/PLAN.md` + queues subsequent parts at `<project>/.harness/designs/<doc-slug>/queued-plans/<part-slug>.PLAN.md`. **v2.3.0's `/release` §1b consumes that queue** — auto-promoting the next plan when the active completes, or transitioning the parent design Status when the last part ships.
- `/design author --visibility published` routes design docs to `wiki/explanation/designs/<slug>.md`. **v2.3.0's `/setup` §7 extension scaffolds the `wiki/explanation/designs/` landing dir** so target projects have the destination ready before first design.

Without `crickets` installed alongside, both extensions silent-skip — the harness still works standalone exactly as it did in v2.2.0.

### Added

- **`harness/phases/05-release.md` §1b "Design-doc lifecycle check (crickets)"** — new section between §1 (Verify plan completion) and §2 (Re-run gates). Three cases handled:
  - **Case A — not design-sourced**: silent no-op; existing `/release` flow continues unchanged.
  - **Case B — design-sourced, more queued plans exist**: archive completed plan to `.harness/PLAN.archive.YYYYMMDD-<part-slug>.md`; promote next queued plan (alphabetical order — same deterministic ordering `/design sequence` uses) to `.harness/PLAN.md`; append parent design's Document History with the promotion entry; **halt /release** with operator-facing next-step message. No release to prepare yet — just a plan promotion.
  - **Case C — design-sourced, LAST queued plan**: archive completed plan; transition parent design Status `final → launched`; append Document History with launched-state entry; **if `visibility: published`** update `wiki/Home.md` + `wiki/_Sidebar.md` to surface the design in a "Designs" section (idempotent — re-runs are no-op); continue with §2-§9 — this IS a real release.
  - **Graceful-skip**: silent no-op when no design-doc origin signal present (`crickets` not installed, or plan was hand-authored).
- **`harness/phases/01-setup.md` §7 (Populate the wiki scaffold) extended** with a new bullet for `wiki/explanation/designs/` landing dir. Cross-refs the `crickets` `/design` skill how-to + the §1b `/release` lifecycle that transitions designs to launched.
- **`templates/wiki/explanation/designs/`** — NEW scaffold dir installed by `install.sh`'s per-file walk into target projects. Contents: `.gitkeep` (keeps dir tracked in git) + `README.md` (one-paragraph explanation of visibility routing rules, the Status lifecycle, the wiki surfacing trigger, and the toolkit dependency).
- **`scripts/check-references.py` `EXTERNAL_CUSTOMIZATIONS` extended** with `design` entry. Inline comment captures the current state honestly: phase specs use slash-command phrasing "the `/design` skill" with leading slash, which keeps it from matching `INVOKE_SKILL_RE` (regex char class `[A-Za-z0-9_-]` excludes `/`), so this exclusion is forward-compatibility documentation rather than currently load-bearing. If phase spec phrasing ever shifts to bare "`design`", the exclusion becomes load-bearing.
- **`/work` Step 11 summary template enhanced for ROADMAP-driven projects** (`harness/phases/03-work.md`). Opt-in via the `.harness/ROADMAP.md` signal — single-plan installs keep the existing minimal `≤5-bullet summary`; multi-plan projects get the richer template (roadmap context lead-in, ✅/⬜ chart, link block to `.harness/` state files, explicit handoff phrase, optional commit SHA / CI status / design calls detail). Applies to any harness install with a roadmap; not specific to the design skill.

### Changed

- **Adapter wrappers untouched.** All six `/release` + `/setup` adapter wrappers (claude-code/commands, antigravity/workflows, gemini/commands) reference their canonical phase spec exactly once; the new §1b + extended §7 inherit via the existing canonical-reference pattern. Same pattern as plan #3 task 3 (evaluator integration in /review) and plan #4 task 3 (hooks integration in /work + /release).

### Internal

- **Task 5 of plan #6** (design skill v1) — the only task in plan #6 that touches the harness. Tasks 1-4 + 6 land in `crickets`; task 7 is this paired release.
- **Negative test on `EXTERNAL_CUSTOMIZATIONS`** during implementation confirmed the `design` entry is **not currently load-bearing** — phase spec phrasing uses `` `/design` `` (slash-command form) which doesn't match `INVOKE_SKILL_RE`'s char class. Updated the inline comment to reflect this honestly; entry stays as forward-compatibility documentation.
- **`/work` Step 11 enhancement source**: came out of the dev-flow codification work (commit `ce86977`, 2026-05-14), separate from plan #6 but shipping in the same release window. Universal applicability — any harness install with a `ROADMAP.md` benefits.
- **All 8 harness gates green** on every commit in the `v2.2.0..v2.3.0` range.

[v2.3.0]: https://github.com/alexherrero/agentm/releases/tag/v2.3.0

## [v2.2.0] — 2026-05-14 — `/work` + `/release` augmentable with crickets's base hooks (additive)

Additive minor — no breaking changes. Two new optional sections in the harness phase specs document how to dispatch the three new base operator-control hooks (`kill-switch`, `steer`, `commit-on-stop`) shipped in [`crickets v0.7.0`](https://github.com/alexherrero/crickets/releases/tag/v0.7.0) alongside the existing phase workflow.

The three hooks are lifted from the cwc-long-running-agents pattern and give the operator precise control over long-running Claude Code sessions:

| Hook | Trigger | Effect |
|---|---|---|
| `kill-switch` | `PreToolUse` | `touch .harness/STOP` halts the next tool call; `rm` to resume |
| `steer` | `PreToolUse` | Write `.harness/STEER.md` for mid-run redirect (contents → agent context; file → `STEER.consumed-<ts>.md`) |
| `commit-on-stop` | `Stop` event | Dirty tree → `auto-save/<ts>` safety branch with commit; never modifies current branch; never pushes |

`/work` is the primary beneficiary — long-running iteration loops, mid-task redirects, and crashed sessions all become recoverable motions. `/release` benefits less from kill-switch + steer (release flows are typically short) but the `commit-on-stop` backstop reduces the cost of an interrupted release prep. Both new sections graceful-skip when `crickets` is absent; the phase contracts don't require the hooks.

Paired with [`crickets v0.7.0`](https://github.com/alexherrero/crickets/releases/tag/v0.7.0). The decision rationale for the hooks' design (per-repo file location, audit-trail rename for STEER, safety-branch not current-branch, Stop-event-only for v0.7.0, alphabetical-install-order hook ordering, claude-code-only host scope, Python helper for settings.json merge) lives in [crickets ADR 0003](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/decisions/0003-base-operator-hooks.md). No new harness-side ADR — this release is the integration surface, not the design decision.

### Added

- **`/work` phase spec — new section "Long-running `/work` — operator-control hooks (crickets)"** (`harness/phases/03-work.md`). 20-line section between "When to invoke /review" and "Failure modes to avoid". Reference table for all three hooks (event + trigger + effect); when-they-earn-their-keep framing (runaway loop / mid-task redirect / crashed session); the alphabetical-ordering invariant (kill-switch fires before steer in PreToolUse — a halt always takes precedence over a steer); graceful-skip framing.
- **`/release` phase spec — new section "Optional: `commit-on-stop` safety net (crickets)"** (`harness/phases/05-release.md`). Shorter 4-line section between progress.md closeout and "Failure modes to avoid". Documents commit-on-stop as the safety net for interrupted release flows (mid-CHANGELOG-edit, mid-tag-prep); cross-references the `/work` section for the full hook lineup; notes kill-switch + steer provide less marginal value for typically-short release flows.
- **`scripts/check-references.py`** — `EXTERNAL_CUSTOMIZATIONS` set extended with `kill-switch`, `steer`, `commit-on-stop`. Inline-commented as forward-compatibility documentation: the existing `DISPATCH_AGENT_RE` and `INVOKE_SKILL_RE` regexes don't currently match the hooks' phase-spec phrasing (hooks fire from the host, not via agent dispatch — phase specs use markdown links + "the X hook" prose rather than `<name>` hook dispatch patterns), so the set entries don't trigger today; they're listed for the possibility of a future hook-reference regex.

### Changed

- **Adapter wrappers** (`adapters/claude-code/commands/{work,release}.md`, `adapters/antigravity/workflows/{work,release}.md`, `adapters/gemini/commands/{work,release}.toml`) — untouched. All six reference their respective canonical phase spec (`harness/phases/0{3,5}-*.md`) exactly once, so the new sections inherit via the existing canonical-reference pattern without per-adapter edits.

### Internal

- **Task 3 of plan #4** in `.harness/PLAN.md` (base operator-control hooks). Plan #4 is a 5-task project spanning both repos: tasks 1, 2, 4 land in `crickets` (installer + body + docs); task 3 is the harness-side wiring (this release); task 5 is the coordinated release pair (this release + crickets v0.7.0).
- **Design call deviation from plan**: did NOT add a new `INVOKE_HOOK_RE` regex. Hooks fire from the host, not via agent dispatch — there's no "the agent invokes a hook" semantics like there is for sub-agents/skills. Phase-spec phrasing uses markdown links + "the X hook" prose, neither of which matches a `<name>` hook dispatch pattern. EXTERNAL_CUSTOMIZATIONS entries for the three hook names are forward-compatibility documentation; future plans may add a hook-reference regex if needed.
- **Negative test confirmed** the exclusion isn't currently load-bearing: removing `kill-switch` from `EXTERNAL_CUSTOMIZATIONS` doesn't break `check-references` because no existing regex matches the phrasing. Acceptable shape; documented inline.

[v2.2.0]: https://github.com/alexherrero/agentm/releases/tag/v2.2.0

## [v2.1.0] — 2026-05-13 — `/review` augmentable with crickets's `evaluator` (additive)

Additive minor — no breaking changes. The `/review` phase spec gains a new optional **§3b "Optional: evaluator augmentation (crickets)"** documenting how to dispatch the [`evaluator`](https://github.com/alexherrero/crickets/blob/main/agents/evaluator.md) sub-agent (shipped in [crickets v0.6.0](https://github.com/alexherrero/crickets/releases/tag/v0.6.0)) alongside the existing `adversarial-reviewer` flow.

The two reviewers are **complementary, not competing**:

| | `adversarial-reviewer` (§3) | `evaluator` (§3b, crickets) |
|---|---|---|
| **Framing** | "the code contains bugs, find them" | "did this satisfy the rubric?" |
| **Output** | failing test / `file:line` defect / `NO ISSUES FOUND` | `PASS` / `NEEDS_WORK` + per-rubric-item PASS/FAIL |
| **Input** | the artifact + PLAN.md task | the artifact + an explicit rubric |
| **Best when** | rubric is loose; you want defect surfacing | rubric is precise; you want binary judgment |

Both can run in the same `/review` session — their outputs combine into a richer finding set. The harness still works standalone without the toolkit installed: §3b graceful-skips when `crickets` is absent (no `.claude/agents/evaluator.md` / `.agent/skills/evaluator/SKILL.md` / `.gemini/agents/evaluator.md` in the project), and the adversarial-reviewer-only flow continues to satisfy the phase contract.

Paired with [`crickets v0.6.0`](https://github.com/alexherrero/crickets/releases/tag/v0.6.0). The decision rationale for the evaluator's design (read-only allowlist, caller-supplied inline rubric, coexist with adversarial-reviewer not replace) is captured in [crickets ADR 0002](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/decisions/0002-evaluator-design.md). No new harness-side ADR — this release is the integration surface, not the design decision.

### Added

- **`/review` phase spec §3b — Optional: evaluator augmentation (crickets)** (`harness/phases/04-review.md`). 54-line section between §3a Reconcile and §4 Validate format. Documents:
  - The complementary framing with a side-by-side comparison table vs. adversarial-reviewer.
  - When to add evaluator dispatch (PLAN.md Verification clause is a numbered list of falsifiable claims).
  - When to skip (vague rubric, or `crickets` not installed in the project — graceful-skip silently).
  - The dispatch prompt shape (`ARTIFACT:` + `RUBRIC:` labeled sections drawn from the PLAN.md Verification clause).
  - The output shape (PASS/NEEDS_WORK header + per-rubric-item PASS/FAIL line with citations + final Verdict line).
  - Treat-as-finding semantics: if NEEDS_WORK, the structured output is the `/review` exit artifact (counts as the executable artifact the phase requires).
  - Full-spec pointer to `crickets/agents/evaluator.md`.
- **Cross-repo agent references resolve** (`scripts/check-references.py`). Renamed `EXTERNAL_SKILLS` → `EXTERNAL_CUSTOMIZATIONS` to cover the new agent kind alongside the existing migrated skills. The exclusion now applies to both `DISPATCH_AGENT_RE` and `INVOKE_SKILL_RE` regexes — previously only the skill regex had the exclusion. Inline comments name each entry's `crickets` home (`skills/dependabot-fixer/`, `skills/ship-release/`, `agents/evaluator.md`).

### Changed

- **Adapter wrappers** (`adapters/claude-code/commands/review.md`, `adapters/antigravity/workflows/review.md`, `adapters/gemini/commands/review.toml`) — untouched. All three already reference `harness/phases/04-review.md` exactly once, so §3b inherits via the existing canonical-reference pattern without per-adapter edits.

### Internal

- **Task 3 of plan #3** in `.harness/PLAN.md` (fresh-context evaluator). Plan #3 is a 5-task project spanning both repos: tasks 1, 2, 4 land in `crickets` (installer + body + docs); task 3 is the harness-side wiring (this release); task 5 is the coordinated release pair (this release + crickets v0.6.0).
- **Negative test confirmed**: removing `evaluator` from `EXTERNAL_CUSTOMIZATIONS` immediately produces `FAIL: harness/phases/04-review.md: references` evaluator `sub-agent but harness/agents/evaluator.md is missing` — the exclusion is load-bearing.

[v2.1.0]: https://github.com/alexherrero/agentm/releases/tag/v2.1.0

## [v2.0.0] — 2026-05-12 — `crickets` repo split: `dependabot-fixer` + `ship-release` moved out

**BREAKING:** The `dependabot-fixer` and `ship-release` skills have moved out of this repo into the new sibling repo [`crickets`](https://github.com/alexherrero/crickets). Anyone who relied on them being installed by `agentm/install.sh` must additionally clone `crickets` as a sibling directory and run `bash ../crickets/install.sh <project>` to get those skills back. The harness itself still works on its own for the phase-gated workflow (setup / plan / work / review / release / bugfix); only the two migrated skills are affected.

**Migration:**

```bash
# Clone crickets as a sibling of agentm:
gh repo clone alexherrero/crickets ../crickets

# Refresh harness state (auto-cleans orphaned dependabot-fixer + ship-release paths
# from the v1.x install via the true-sync --update mechanism shipped in v1.0.0):
bash /path/to/agentm/install.sh --update /path/to/your-project

# Install the migrated skills into the same target:
bash ../crickets/install.sh /path/to/your-project
```

`doctor` and `migrate-to-diataxis` remain in this repo — they are harness-setup-specific and harness-shaped, not personal customizations. The harness's `/release` and `/work` phase specs already reference `ship-release` with graceful-skip framing ("install crickets to enable; otherwise cut release manually with `gh release create`"), so a v2.0.0 install without the toolkit still functions — it just falls back to manual release cuts.

Released alongside [`crickets v0.5.0`](https://github.com/alexherrero/crickets/releases/tag/v0.5.0). Decision rationale captured in two parallel ADRs: [agentm ADR 0006 — crickets split](https://github.com/alexherrero/agentm/blob/main/wiki/explanation/decisions/0006-crickets-split.md) (this repo, parity-tax + harness-identity framing) and [crickets ADR 0001 — crickets purpose](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/decisions/0001-crickets-purpose.md) (toolkit side, sibling-repo purpose + scope).

### Removed

- **`dependabot-fixer` skill** — canonical spec (`harness/skills/dependabot-fixer.md`) + adapter copies (`adapters/claude-code/skills/dependabot-fixer/`, `adapters/antigravity/skills/dependabot-fixer/`). Now lives at [`crickets/skills/dependabot-fixer/`](https://github.com/alexherrero/crickets/tree/main/skills/dependabot-fixer).
- **`ship-release` skill** — canonical spec (`harness/skills/ship-release.md`) + adapter copies (`adapters/claude-code/skills/ship-release/`, `adapters/antigravity/skills/ship-release/`). Now lives at [`crickets/skills/ship-release/`](https://github.com/alexherrero/crickets/tree/main/skills/ship-release).
- Combined removal: 6 files. `scripts/check-parity.sh` `CANON_SKILLS`, `scripts/check-references.py` `SHARED_SKILLS`, and `scripts/validate-adapters.py` `SKILLS` all narrow from 4 entries (`dependabot-fixer`, `doctor`, `migrate-to-diataxis`, `ship-release`) to 2 (`doctor`, `migrate-to-diataxis`). `install.sh` + `install.ps1` shared-skills enumeration trims from 4 to 2. Cross-platform smoke-install + check-integrity scripts updated for the same narrowing.

### Added

- **[ADR 0006 — crickets split](https://github.com/alexherrero/agentm/blob/main/wiki/explanation/decisions/0006-crickets-split.md)** — captures Context (parity-tax scales linearly with personal customizations + harness identity at risk + 11-primitive scope is broader than skills), Decision (sibling repo + byte-identical `lib/install/` + skill-ownership table + public-with-PII-guardrails), Consequences (5 positive + 4 negative + load-bearing assumptions). Cross-references the toolkit's [ADR 0001](https://github.com/alexherrero/crickets/blob/main/wiki/explanation/decisions/0001-crickets-purpose.md).
- **`lib/install/` shared install plumbing.** Extracted ~80 lines of inline install primitives from `install.sh` + `install.ps1` into a new shared lib byte-identical with `crickets/lib/install/`. Files: `lib/install/bash/primitives.sh` (6 functions: `ensure_boundary_src`, `cp_user`, `cp_managed`, `cp_user_walk`, `cp_managed_dir`, `sync_managed_parents`), `lib/install/pwsh/primitives.ps1` (8 functions; pwsh equivalents + `Copy-AdapterFiles` / `Copy-AdapterDirs`), `lib/install/CONTRACT.md` (caller-contract docs + six behavior invariants), `lib/install/.checksums.txt` (SHA-256 manifest). Both repos consume the same code path; cross-repo edits flow through `scripts/sync-lib.sh` (canonical → sibling). `scripts/check-lib-parity.sh` asserts self-consistency in CI on every push.
- **PII guardrails in CI.** Added `scripts/check-no-pii.sh` (regex scanner, byte-copied from crickets) and `.gitleaks.toml` to this repo. New `pii-guardrails` job in all three per-OS test workflows runs both `check-no-pii.sh` and the official `gitleaks/gitleaks-action@v2`. Defense in depth for personal-path / API-key / email leaks even in the harness repo, which has grown reference examples touching ADR 0006 + the toolkit cross-references.
- **`lib-parity` CI gate.** New job in all three per-OS workflows runs `scripts/check-lib-parity.sh` to assert the committed SHA-256 manifest matches the actual `lib/install/` contents.
- **Graceful-skip framing for migrated skills.** `harness/phases/05-release.md` (ship-release suggestion) and `harness/phases/03-work.md` (feature-flip suggestion) now note "install crickets to enable; otherwise cut release manually with `gh release create`". `harness/skills/doctor.md` probes 3 + 5 (ship-release + dependabot-fixer) gain explicit "skip if not installed" framing — structural skill check now expects only `doctor` + `migrate-to-diataxis`. `harness/telemetry.md` notes the dependabot-fixer signal lives in crickets as of v2.0.0.
- **`check-references.py` `EXTERNAL_SKILLS` set** — `{"dependabot-fixer", "ship-release"}` exclusion lets phase specs reference the migrated skills as graceful-skip suggestions without asserting `harness/skills/<name>.md` exists.
- **Cross-repo docs.** `README.md` Skills section restructured to clearly delineate the two harness-shipped skills (`doctor`, `migrate-to-diataxis`) from the two migrated skills with links to their new toolkit homes. `AGENTS.md` gains a "Personal customizations" section pointing at crickets with sibling-clones layout guidance. `wiki/Home.md`, `wiki/_Sidebar.md`, `wiki/reference/Repo-Layout.md` all gain crickets cross-references; Repo-Layout's Quick Reference table gains rows for the sibling repo and `lib/install/`.

### Changed

- **`install.sh` + `install.ps1`** consume the shared `lib/install/` primitives. Behavior is preserved exactly — same outputs, same idempotence, same `--update` true-sync semantics. The cross-platform debugging journey to make `lib/install/` byte-identity work on Mac + Linux + Windows surfaced four real cross-platform bugs (locale-dependent `sort` collation on Mac, `$host` collision in PowerShell, missing `shasum` in Git Bash on Windows, autocrlf + binary-mode SHA-256 difference) — all fixed before this release tag. Fixes also landed in `.gitattributes` (forces LF on every platform regardless of `core.autocrlf`).
- **Shared-skill delivery narrows from 4 to 2.** `.agents/skills/` (read by Gemini per the Agent Skills standard) now ships only `doctor` and `migrate-to-diataxis` — the two skills that remain harness-owned. Anyone who needs `dependabot-fixer` or `ship-release` installs crickets on top.

### Internal

- **7-task plan (#1) completed.** Tracked in `.harness/PLAN.md`: task 1 (`crickets` repo scaffold + PII guardrails), task 2 (shared `lib/install/` extraction + byte-identity gate), task 3 (real toolkit installer + manifest validator + per-host paths), task 4 (toolkit CI matrix + PII gate in both repos), task 5 (migrate the two skills from harness to toolkit), task 6 (full Diátaxis wiki in toolkit + cross-repo ADRs), task 7 (this release pair). Each task closed with `PLAN.md` mark `[x]` + a `progress.md` append entry.
- **End-to-end byte-identity flow exercised.** Nine commits between the two repos during the plan included parallel commits cross-referencing each other's SHA; the `sync-lib.sh` helper was used for every `lib/install/` edit; `check-lib-parity.sh` ran in CI on every push and gated the parity invariant successfully across all three OSes.
- **CI green across all three per-OS workflows** on every commit in the v1.0.0..v2.0.0 range after the cross-platform fixes landed.

[v2.0.0]: https://github.com/alexherrero/agentm/releases/tag/v2.0.0

## [v1.0.0] — 2026-05-11 — Three-adapter scope; Codex dropped; 1.0.0 commitment

**BREAKING:** Codex adapter removed. Supported hosts narrow from four (Claude Code, Antigravity, Codex, Gemini CLI) to three (Claude Code, Antigravity, Gemini CLI). Anyone running agentm through Codex must migrate to one of the three remaining adapters — the phase-gated workflow itself is host-agnostic, so migration is install + relearn the host-specific invocation surface.

The version bump from 0.9.x to 1.0.0 reflects the breaking change *plus* a commitment: the harness has had enough churn (v0.1.0 → v0.9.0) to feel stable, and semver becomes firm going forward — major = breaking, minor = additive, patch = fixes. Future host removals, fundamental shape changes, or invariant inversions become explicit major-version events. Additive changes (new skills, the planned `crickets` repo split, ContextVault, design skill) become clear minor bumps. See [ADR 0005](https://github.com/alexherrero/agentm/blob/main/wiki/explanation/decisions/0005-drop-codex-support.md) for the full decision narrative.

### Removed

- **Codex adapter** (`adapters/codex/`, 15 files: README, 4 sub-agents in TOML, 10 skill dirs — 7 `harness-` prefixed phase-commands-as-skills + 4 shared skills).
- **Codex adapter research note** (`harness/agents/codex-adapter-research.md`, 294-line deep-dive on Codex-specific design — dead weight once the adapter is gone).
- **Codex-specific code in scripts**: `scripts/check-parity.sh`'s `== codex ==` block + divergence comments; `scripts/check-references.py`'s `CODEX_PHASE_PREFIX` constant + codex branch in `expected_canonical_for`; `scripts/validate-adapters.py`'s `validate_codex_agents()` function + codex skills-dir entry; codex expected-files lines in `scripts/smoke-install-{bash,pwsh}` and `scripts/check-integrity-{bash,pwsh}`.

### Added

- **[ADR 0005 — Drop Codex support; three-adapter scope](https://github.com/alexherrero/agentm/blob/main/wiki/explanation/decisions/0005-drop-codex-support.md)**: documents Context (5 reasons codex was dropped), Decision (7 concrete actions including the v1.0.0 framing), Consequences (5 positive + 4 negative), and load-bearing re-audit assumptions.
- **True-sync `--update` semantics.** `install.sh` and `install.ps1` now wipe twelve fully-harness-authored subdirs before recreating from source on `--update`. Orphan paths from previous versions (e.g. `.codex/` for users upgrading from v0.9.0) are automatically removed and reported as `removed legacy <path>/`. User state files at `.harness/` root, merged `settings.json` files, `wiki/**`, and root `AGENTS.md`/`CLAUDE.md` are deliberately preserved. The generalized mechanism means future host or skill removals also clean up automatically — codex is the first user, not a special case. Documented in [Update-Installed-Harness](https://github.com/alexherrero/agentm/blob/main/wiki/how-to/Update-Installed-Harness.md).
- **`no-Co-Authored-By` convention** added to `AGENTS.md` + `CLAUDE.md`. Host-agnostic rule: agents do not append `Co-Authored-By:` trailers naming the model or host. Sole-author-of-intent framing.

### Changed

- **Adapter parity narrows to three hosts.** `check-parity.sh` enforces the new canonical set; no more `harness-` prefix divergence (was only needed for Codex's collision with built-in `/plan` and `/review`). Removing the prefix requirement simplifies the parity invariant.
- **Shared-skill delivery becomes explicit.** `.agents/skills/` (read by Gemini per the Agent Skills standard) was previously delivered by the Codex install block as a side effect. Now `install.sh` explicitly enumerates the four shared skills (`dependabot-fixer`, `doctor`, `migrate-to-diataxis`, `ship-release`) and sources them from `adapters/claude-code/skills/` (parity-enforced identical content; cleanest source — `antigravity/skills/` would over-deliver because it mixes sub-agents-as-skills).
- **Repo-public surfaces scrubbed of Codex mentions.** README "works with" chip row drops Codex (now 3 chips); intro paragraph drops Codex from host list; Mermaid Host node collapses to single-line three-host listing; AGENTS.md intro tool-list and Co-Authored-By convention examples drop Codex; `harness/skills/doctor.md` and `ship-release.md` adapter tables drop Codex; `adapters/gemini/README.md` reframes 5 Codex-block references to actual `install.sh`/Agent Skills standard delivery; `harness/agents/gemini-adapter-research.md` 10 codex-comparison phrasings reframed to current state.
- **Wiki updated to three-adapter shape.** 9 wiki pages scrubbed across `explanation/` (Product-Intent, GitHub-Projects-Integration, How-The-Pieces-Fit including 2 ASCII diagrams), `how-to/` (Cut-A-Release, Install-Into-Project, Update-Installed-Harness with new v1.0.0 sync semantics section), `tutorials/01-First-Install.md`, and `reference/` (Repo-Layout with rewritten three-adapters table + Quick Reference + tree diagram, Installer-CLI with v1.0.0 sync details). Home.md and _Sidebar.md gain ADR 0005 row in Decisions section. Historical entries in CHANGELOG.md and `wiki/reference/Completed-Features.md` past-release sections deliberately preserved as history.
- **README polish (multi-commit run).** Mirrored install commands across MacOS/Linux and Windows sections; eliminated redundant license callout; QoL updates (badges, "works with" chip row, Mermaid architecture diagram); intro paragraph framing tightened around production-quality engineering posture.

### Internal

- **5-task Codex-removal sweep plan completed.** Tracked in `.harness/PLAN.md`: task 1 (adapter dir + canonical specs + scripts cleanup with the `codex-adapter-research.md` deletion decision); task 2 (installers + smoke tests — flagged Gemini's shared-skill delivery as the load-bearing risk and resolved it by sourcing from `claude-code/skills/`); task 2 amendment (true-sync `--update` generalized beyond codex cleanup per user direction "github is SoT for my personal setup"); task 3 (README + CONTRIBUTING + AGENTS + CLAUDE + adapter READMEs scrub); task 4 (wiki + ADR 0005); task 5 (release).
- **Stats**: 26 files changed task 1 (25 ins, 1204 del). 2 files changed task 2 (25 ins, 19 del). 2 files changed task 2 amendment (96 ins). 4 files changed task 3 (12 ins, 13 del). 12 files changed task 4 (99 ins, 27 del). Net: ~46 files touched, ~1300 lines removed.
- **CI green across all three per-OS workflows** on every commit in the range. Smoke tests intentionally not run as a gate during task 1 (install.sh was inconsistent post-adapter-removal); reintroduced as a gate in task 2 where the installer fix landed.

[v1.0.0]: https://github.com/alexherrero/agentm/releases/tag/v1.0.0

## [v0.9.0] — 2026-04-23 — Diátaxis documentation spec + `/doctor` skill

Two substantial threads landed together. First, the 7-task Diátaxis rollout (ADR 0004): wiki scaffold and dogfood wiki reshaped to the four-mode layout (tutorials/how-to/reference/explanation), `documenter` rewired to write to the new mode dirs, `scripts/check-wiki.py` shipped as a structural gate and flipped to `--strict` in CI, and a `migrate-to-diataxis` skill for one-shot migration of already-installed projects. Second, a new user-invocable `/doctor` skill — companion to `telemetry.sh` — that verifies the harness install is correctly wired up in the host, with an opt-in `--live` mode that actually dispatches each sub-agent and dry-runs each skill to prove end-to-end wiring.

### Added

- **`/doctor` skill** — verifies an installed harness is correctly wired up. Default mode runs structural discovery only: expected phase commands, sub-agents, skills, state files, and hooks present and parseable in the detected adapter (<5s, no tokens). `--live` adds six real probes: `explorer` dispatch on a trivial filesystem prompt, `adversarial-reviewer` dispatch requiring an executable artifact (not prose), `ship-release --dry-run`, `migrate-to-diataxis` preview on an already-migrated tree, `dependabot-fixer` no-match path, and a hook synthetic trigger. Probes stop at the first foundational failure and never mutate repo state. Canonical spec at [`harness/skills/doctor.md`](https://github.com/alexherrero/agentm/blob/main/harness/skills/doctor.md); adapter wrappers for claude-code, antigravity, and codex (Gemini reuses the Codex delivery). `check-parity.sh` CANON_SKILLS and `check-references.py` SHARED_SKILLS extended. First dogfood run caught a spec bug (phase-command frontmatter doesn't carry a `name:` field) and shipped the fix in the same release.
- **`migrate-to-diataxis` skill** — one-shot preview-first migration of an already-installed project's `wiki/` to the Diátaxis four-mode layout. Classifies each page (ADR, Status, How-to, Tutorial, Reference, Explanation, Mode-mixed), proposes a tree of `git mv`s to preserve blame, surfaces mode-mixed pages for manual split, and writes `wiki/.diataxis` to enable strict lint. Non-destructive; preview is always first.
- **Diátaxis wiki scaffold in the template** — `templates/wiki/` reshaped to `tutorials/`, `how-to/`, `reference/`, `explanation/`, with `wiki/.diataxis` marker, updated `_Sidebar.md`, and Diátaxis-shaped starter content. New installs land directly in the four-mode layout.
- **Mode-aware `documenter` writes** — the `documenter` sub-agent now dispatches with mode-specific write targets per phase. `/plan` → `wiki/explanation/` (feature pages) and `wiki/reference/` (subsystem pages), `/work` → `wiki/how-to/` (recipes), `/release` → `wiki/explanation/decisions/` (ADRs) and `wiki/reference/Completed-Features.md`, `/bugfix` → `wiki/reference/` (Known-Issues) and `wiki/explanation/decisions/`.
- **`scripts/check-wiki.py`** — Diátaxis structural lint with 11 rules (a–k): mode purity, ADR append-only + `Status: accepted|superseded|rejected`, orphan-link detection, globally-unique filenames, no banned-headings-per-mode. Shipped as warn-only in the same release; flipped to `--strict` (blocks PRs) in `tests-linux.yml`. Negative-test fixtures at `scripts/fixtures/check-wiki/` exercise each rule.
- **[ADR 0004](https://github.com/alexherrero/agentm/blob/main/wiki/explanation/decisions/0004-diataxis-documentation-spec.md)** — Diátaxis documentation spec. Supersedes ADR 0002's audience-based layout (`wiki/{development,operational,design,architecture}/`) with the four Diátaxis modes. Rationale, consequences, migration path all captured.
- **`CONTRIBUTING.md`** — newly extracted from the previous README's Contributing and Status sections. Documents the three-workflow per-OS CI matrix, the full "what CI verifies without an agent" bullet list, the installer-boundary invariant, and the local-gate command set (bash and pwsh).

### Changed

- **Harness phase specs retargeted to Diátaxis mode dirs.** `harness/phases/02-plan.md`, `03-work.md`, `05-release.md`, and `harness/pipelines/bugfix.md` previously dispatched `documenter` at the old audience dirs (`wiki/development/`, `wiki/operational/`, `wiki/design/`, `wiki/architecture/`); they now point at the correct Diátaxis equivalents. `harness/documentation.md` gains a new "Migrating an existing install" section pointing at the `migrate-to-diataxis` skill, and the Non-goals list acquires a "five-mode extensions" bullet.
- **Dogfood wiki reshaped to Diátaxis layout.** The agentm repo's own `wiki/` migrated file-by-file with `git mv` to preserve blame. ADRs moved to `wiki/explanation/decisions/`, feature pages to `wiki/explanation/`, how-to recipes to `wiki/how-to/`, reference tables to `wiki/reference/`. `Completed-Features.md` consolidated to `wiki/reference/Completed-Features.md`.
- **README simplified** — trimmed from 126 → 64 lines. Install section kept concise with a pointer to `wiki/how-to/Install-Into-Project.md`; the six-point Principles list collapsed to a one-sentence lead with a link to `harness/principles.md`; CI and contributing details extracted to the new `CONTRIBUTING.md`; Skills table gained `migrate-to-diataxis` and (later in the release) `doctor`.
- **`check-parity.sh` and `check-references.py` extended** with the two new shared skills (`doctor`, `migrate-to-diataxis`). Each ships in claude-code, antigravity, and codex; Gemini reuses the `.agents/skills/` delivery.

### Fixed

- **ProjectsV2 `/setup` flow regression** (pre-v0.9.0 drift) caught during the v0.8.7 cut — the v0.8.7 release note already covered the linkage fix, but the CHANGELOG wording understated how subtle the `@me`-vs-literal-owner gh-CLI quirk was. Documented in the ADR 0003 update for v0.8.7 readers who hit it during migration.
- **`doctor` frontmatter rubric** — the doctor skill's initial spec required a `name:` field on every surface's frontmatter. The first dogfood run revealed that Claude Code phase commands, Antigravity workflows, and Gemini TOML commands intentionally have no `name:` field (name is implicit from the filename). The spec and all three adapter wrappers now require `name:` match only on surfaces that actually carry the field (sub-agents + skills), preventing false-positive FAIL rows on every valid install.

### Internal

- **7-task Diátaxis rollout plan completed.** The full sequence was tracked in `.harness/PLAN.md` and released as a single coherent thread: task 1 (lint script), task 2 (template scaffold), task 3 (dogfood wiki reshape), task 4 (documenter mode-aware writes), task 5 (migrate-to-diataxis skill), task 6 (flip lint to `--strict`), task 7 (harness spec retargeting). Each task closed out with `PLAN.md` mark `[x]` and a `progress.md` append entry. Plan Status flipped to `done`.
- **First end-to-end exercise of `/doctor`.** Ran `/doctor` structurally against a scratch install (fresh `install.sh --hooks`) and the two highest-leverage `--live` probes (`explorer` + `adversarial-reviewer`) against the harness repo itself. The structural run surfaced the `name:` rubric bug; the live probes confirmed both sub-agents return within spec (explorer: 7.3s returning two absolute paths; adversarial: 10.8s returning a `file:line` pointer plus a failing pytest body, not prose).
- **CI green across all three per-OS workflows** on every commit in the range. Linux validate job reports `check-wiki: 0 structural issue(s), 0 soft warning(s)` after the dogfood reshape. Installer-boundary invariant holds (scratch install under smoke test never receives test infra).

[v0.9.0]: https://github.com/alexherrero/agentm/releases/tag/v0.9.0


## [v0.8.7] — 2026-04-21 — GitHub Projects integration (the Issues-lifecycle's deferred-work half) + documenter end-to-end dogfood

Closes the symmetric gap opened by v0.8.2: where `/bugfix` maintains a public GitHub Issue as bug posterity, now `/plan`, `/work`, `/review`, and `/release` each offer to file deferred-work items to a user- or org-owned ProjectsV2 board linked to the repo. Opt-in at `/setup`, preview-and-ask at every `gh` call, graceful-skip when the project isn't configured. Parallel track: the first end-to-end exercise of the `documenter` sub-agent's `/release` contract, flipping two feature flags and adding three new wiki pages + an ADR.

### Added

- **`gh project item-create` offer wired into every phase.** `/plan` proposes from the plan's `## Out of scope` section; `/work` from out-of-task-scope findings noticed while implementing; `/review` from deferred-rather-than-blocked findings; `/release` from cross-session themes. Each phase batches its proposals into a single preview, preview-and-ask on every invocation, graceful-skip when `.harness/project.json` is absent or `gh` is unavailable. Canonical blocks in `harness/phases/{02-plan,03-work,04-review,05-release}.md` with adapter-parity across all four adapters (claude-code, antigravity, codex, gemini — 20 adapter files touched). See the new [`wiki/design/features/GitHub-Projects-Integration.md`](https://github.com/alexherrero/agentm/blob/main/wiki/design/features/GitHub-Projects-Integration.md) for the feature page and [ADR 0003](https://github.com/alexherrero/agentm/blob/main/wiki/architecture/decisions/0003-ProjectsV2-Ownership-And-Linking.md) for the ownership-and-linking decision.

### Fixed

- **ProjectsV2 `/setup` flow now links the project to the repo.** The initial implementation created a user-scoped project that didn't appear under `github.com/<owner>/<repo>/projects`. ProjectsV2 has no repo-owned form — the fix is a two-step `gh project create` + `gh project link --repo <owner>/<repo>` flow at `/setup` step 8. `.harness/project.json` schema gains a `repo` field recording the linkage. Includes the `@me`-vs-literal-owner gh-CLI quirk as an inline code comment (passing `@me` to `gh project link --owner` sometimes fails with *"'<repo>' has different owner from '@me'"* even when they match). Rationale and consequences are in [ADR 0003](https://github.com/alexherrero/agentm/blob/main/wiki/architecture/decisions/0003-ProjectsV2-Ownership-And-Linking.md).
- **Dropped the "at most 1 per session" cap on Project-item proposals.** Early drafts capped at one item; in practice a single `/work` or `/review` session can legitimately surface multiple deferred findings, and silent misses are worse than a user seeing a three-item batched preview. Replaced with a quality-bar-plus-batching rule: propose one item per distinct finding, batch into a single preview at phase end, per-phase soft caps as reminders rather than hard limits. Applied uniformly across all 20 canonical + adapter files.

### Internal

- **First end-to-end exercise of the `documenter` sub-agent.** Invoked per its `/release` contract (`harness/agents/documenter.md §/release`) with plan-to-HEAD diff + the current `wiki/` tree. Returned the canonical structured report (FILES CREATED / EDITED / OPEN QUESTIONS / NO-OP CATEGORIES). Outputs: new Feature page for GitHub-Projects-Integration (Template 2, Status: implemented), new ADR 0003 (Template 3, Status: accepted), new `wiki/development/Completed-Features.md` (Template 1 with overview table), Home.md + _Sidebar.md updated for the new pages. All three OPEN QUESTIONS resolved without further docsub edits. Flipped `feat-documenter-subagent.passes` and `feat-gh-projects-integration.passes` to `true` in `features.json`.
- **README refreshed against v0.8.2 drift.** Stale "v0.1" Status block replaced with a CHANGELOG pointer; Skills table gained `ship-release` (which shipped in v0.8.0 but was never cross-linked); `/bugfix` Phases row expanded with the Issue-posterity lifecycle; `documenter` sub-agent named in the intro + Install "drops in" list; new bullet for the `wiki/` + `.github/workflows/wiki-sync.yml` pair. Install / Contributing / License untouched.
- **ADR 0002 updated** with the runtime installer-boundary guard shipped in v0.8.2. Section 4 split into Runtime-guard vs. Test-time-assertions subsections, Consequences bullet rewritten for copy-time enforcement. Matches the `ensure_boundary_src` / `Ensure-BoundarySrc` implementation in `install.sh` / `install.ps1`.
- **Windows boundary-guard test coverage.** Added `scripts/test-install.ps1` (PowerShell twin of `scripts/test-install.sh` with all 5 checks a–e). Wired into `.github/workflows/tests-windows.yml` install-smoke job. Ensures the installer-boundary regression class caught by Defect 2 of [#1](https://github.com/alexherrero/agentm/issues/1) is guarded on both OSes.

[v0.8.7]: https://github.com/alexherrero/agentm/releases/tag/v0.8.7

## [v0.8.2] — 2026-04-20 — First bugfix cycle + installer-boundary runtime guard

Three changes shipped together, themed around closing the loop on v0.8.0's documentation convention. (1) The wiki-sync workflow shipped in v0.8.0 as a template was never activated in the harness repo itself — this release activates it and adds a CI gate so the class of omission can't recur. (2) `/bugfix` now maintains a GitHub Issue as the public posterity record across all four phases, turning every bug's trajectory into a searchable narrative. (3) The installer boundary gains a runtime guard, with a test that proves it catches the exact regression scenario flagged by the adversarial reviewer.

### Fixed

- **`wiki/` not syncing to the GitHub Wiki** ([#1](https://github.com/alexherrero/agentm/issues/1)). Root cause: `.github/workflows/wiki-sync.yml` was missing from the harness repo — v0.8.0 shipped the template at `templates/.github/workflows/` but no one activated it in this repo's own `.github/workflows/`. Every push since v0.8.0 had skipped the sync. Fix: copied the template byte-identical to `.github/workflows/wiki-sync.yml`, added `workflow_dispatch:` for backfill + manual re-sync, and a new `dogfood-workflows` job in `tests-linux.yml` that loops every `templates/.github/workflows/*.yml` and asserts a byte-identical counterpart exists at the repo root — so the class of bug can't recur.

### Changed

- **`/bugfix` now maintains a GitHub Issue as the bug's posterity record.** Phase 1 (Report) opens the tracking issue with title + body preview; Phase 2 (Analyze) posts the Analysis; Phase 3 (Fix) posts the Fix summary with commit SHA; Phase 4 (Verify) posts the Verify summary and closes the issue with `gh issue close --reason completed`. Every `gh issue *` call is preview-and-ask per `harness/documentation.md` — no silent automation. Graceful-skip if `gh` is unavailable or the repo isn't on GitHub. Propagated to all four adapter `bugfix` specs (Claude Code / Antigravity / Codex / Gemini).

### Internal

- **Installer-boundary runtime guard.** `install.sh` and `install.ps1` now call `ensure_boundary_src` / `Ensure-BoundarySrc` inside every copy helper (`cp_user`, `cp_managed`, `cp_managed_dir` and their pwsh twins). The guard rejects source paths outside `$HARNESS_ROOT/templates/` or `$HARNESS_ROOT/adapters/` with a loud boundary-violation message. `scripts/test-install.sh` gains check (e) that mutates `install.sh` in place via `sed` — rewriting the wiki-sync `cp_managed` source to the source-repo mirror — runs the mutated installer, and asserts the guard fires with non-zero exit. Addresses Defect 2 from the [#1](https://github.com/alexherrero/agentm/issues/1) adversarial review: after `.github/workflows/wiki-sync.yml` became byte-identical to its template by design, a silent `install.sh` regression copying from the source-repo path would have been undetectable — the new guard makes it impossible.
- **`.gitignore`** — exclude `.claude/scheduled_tasks.lock` and `.claude/worktrees/` (local Claude Code artifacts).

[v0.8.2]: https://github.com/alexherrero/agentm/releases/tag/v0.8.2

## [v0.8.1] — 2026-04-20 — CI hardening + dogfood wiki

Follow-up to v0.8.0. Tightens the cross-platform CI gate suite, ships the agentm repo's own wiki as a worked example of the v0.8.0 documentation convention, and fixes a PowerShell parse regression in the verify.ps1 template.

### Fixed

- `templates/verify.ps1` — empty `switch` statement (all clauses commented out) failed to parse on pwsh hosts with "Missing condition in switch statement clause". Added a required `default { }` clause so the template parses as shipped. Caught by the cross-platform CI added in v0.8.0.

### Internal

- **Cross-platform harness-integrity CI** — beyond install-smoke, the three per-OS workflows now run `check-parity.sh`, `validate-adapters.py`, `check-references.py`, `check-syntax.{sh,ps1}`, and `check-integrity-{bash,pwsh}` against a scratch install on every push / PR. A POSIX path-separator bug in `check-references.py` surfaced as part of this work and was fixed.
- **Dogfood wiki** — `wiki/` at repo root now contains this project's own documentation under the v0.8.0 convention: Home, Sidebar, one page per subdir (Getting-Started / Runbook / Product-Intent / Overview), plus ADRs 0001 (phase-gated workflow) and 0002 (documentation convention). The installer boundary is preserved — `install.sh` still copies only from `templates/wiki/`, never from this repo's own `wiki/`.
- **Dedicated installer-boundary test** — `scripts/test-install.sh` runs `diff -r templates/wiki/ <scratch>/wiki/` byte-for-byte plus a SHA-256 hash-based leak detector for each file under `$HARNESS_ROOT/wiki/`, wired into Linux CI. Proves the boundary on every PR.

[v0.8.1]: https://github.com/alexherrero/agentm/releases/tag/v0.8.1

## [v0.8.0] — 2026-04-19 — Documentation convention, three new full-parity adapters, Windows support, release automation

This is the largest release in the project's history. Four themes: (1) a first-class
documentation convention with a dogfooded wiki scaffold and per-phase documenter
sub-agent; (2) two new full-parity adapters (Codex CLI, Gemini CLI) plus the
existing Antigravity adapter expanded from README-only to full parity with
Claude Code; (3) cross-platform support — `install.ps1` and PowerShell twins
of every Unix helper, with CI validating install + parity on Linux, macOS,
and Windows; (4) a new `ship-release` skill that automates this exact kind
of tag cut going forward.

### Added

- **Documentation convention** — `harness/documentation.md` specifies a
  four-section `wiki/` scaffold (architecture / development / features / operational)
  that `install.sh` drops into every project on `/setup`. A canonical
  `documenter` sub-agent (`harness/agents/documenter.md`) is dispatched post-gates
  during `/work` and does a full-pass sweep during `/release` — flipping
  `Status: pending → implemented` only when the diff proves it.
- **`wiki-sync` GitHub Action** — pushes to the default branch mirror `wiki/`
  content to the GitHub Wiki (collision-checked, graceful-skip when the wiki
  is disabled). Ships via `install.sh` per-file walk.
- **Antigravity adapter full parity** — expanded from README-only to 4 agents
  (adversarial-reviewer, adversarial-reviewer-cross, documenter, explorer),
  6 workflow commands, the `dependabot-fixer` skill, and an always-on rules
  file. Installed into `.agent/`.
- **Codex CLI adapter** — new full-parity adapter. 7 skills (6 phase commands
  prefixed `harness-` to avoid colliding with Codex built-ins, plus
  `dependabot-fixer`), 4 TOML sub-agents with `sandbox_mode` specs, README
  documenting divergences. Installed into `.agents/skills/` and `.codex/agents/`.
- **Gemini CLI adapter** — new full-parity adapter. 6 native TOML slash
  commands, 4 markdown sub-agents with YAML frontmatter + tool allowlists,
  `settings.json` wiring `AGENTS.md` via `context.fileName`. Shared skills
  (`dependabot-fixer`, `ship-release`) reused from the `.agents/skills/`
  delivery. Installed into `.gemini/`.
- **Windows cross-platform support** — `install.ps1` at repo root with
  semantic parity to `install.sh` (PowerShell 7+). PowerShell twins of
  `verify.sh`, `precompact.sh`, `session-start-compact.sh`, and
  `cross-review.sh` ship alongside the Unix versions. Hook JSON is factored
  into canonical `settings-fragment-{bash,pwsh}.json` fragments so each
  installer reads the correct shell invocation.
- **Harness-repo CI** — three per-OS workflows (`tests-linux.yml`,
  `tests-mac.yml`, `tests-windows.yml`) gate every PR. Linux runs
  `install-smoke` + `adapter-parity` + `validate`; macOS and Windows run
  install-smoke via bash and pwsh respectively. Each smoke test asserts
  the installer boundary — `tests-*.yml`, `scripts/*`, and repo-root `wiki/`
  never propagate to installed projects.
- **`ship-release` skill** — auto-sized semver releases from conventional
  commits (`feat!` / `BREAKING CHANGE` → major, `feat:` → minor,
  `fix:`/`perf:`/`refactor:` → patch, `docs:`/`chore:`/`ci:` → no-bump).
  Writes `CHANGELOG.md`, tags, pushes, creates the GitHub release.
  Aborts if the tree is dirty, the default branch isn't pushed, or the
  tag already exists. Canonical spec at `harness/skills/ship-release.md`
  with adapter SKILL.md in claude-code / antigravity / codex.
- **Parity + validation scripts** — `scripts/check-parity.sh` asserts each
  adapter ships the canonical set of phase-commands, sub-agents, and skills
  (with documented divergences). `scripts/validate-adapters.py` parses all
  TOML, YAML frontmatter, and JSON across every adapter.
- **Contributing section** in README documenting CI matrix + local
  invocation commands.

### Changed

- **Phase specs wired to `documenter`** — `/setup`, `/plan`, `/work`
  (post-gates), and `/release` now dispatch the documenter sub-agent;
  `/review` gets an explicit not-invoked note to prevent docs drift from
  biasing the critic. `/bugfix` dispatches documenter on resolution.
- **Phase specs suggest `ship-release`** — `/work` suggests it when a
  feature's `passes` flag flips true; `/release` recommends it as the
  post-merge follow-up to the pre-merge gate.
- **`install.sh` per-file walk semantics** for `wiki/` — user-edited pages
  never get clobbered; new scaffold pages merge in cleanly.
- **`install.sh` boundary comment** — clarifies which directories are
  harness-authored (refreshed on `--update`) vs. user-owned (`cp_user`).
- **Hook settings factored** — `templates/hooks/settings-fragment-bash.json`
  and `-pwsh.json` are now the canonical source both installers read,
  mitigating JSON drift between the two.

### Fixed

- **PowerShell `ConvertTo-Json` array unwrap bug** — `install.ps1` now
  uses `ConvertFrom-Json -AsHashtable` throughout and stores hook-event
  arrays as `List[object]`, preventing single-element array unwrap that
  would have broken Claude Code's hook loader schema on Windows.

### Internal

- Research notes for Codex CLI conventions (`harness/agents/codex-adapter-research.md`)
  and Gemini CLI conventions (`harness/agents/gemini-adapter-research.md`) —
  both answer the research questions + open questions that informed the
  final adapter layouts.
- Installer-boundary assertion is now load-bearing in CI — break-each-invariant
  reproducers verified: rogue file → parity fails, corrupt TOML → validate
  fails, renamed subagent → parity fails, broken `install.sh` → smoke fails.

[v0.8.0]: https://github.com/alexherrero/agentm/releases/tag/v0.8.0
[v0.5.1]: https://github.com/alexherrero/agentm/releases/tag/v0.5.1
[v0.5.0]: https://github.com/alexherrero/agentm/releases/tag/v0.5.0
[v0.4.0]: https://github.com/alexherrero/agentm/releases/tag/v0.4.0
[v0.3.0]: https://github.com/alexherrero/agentm/releases/tag/v0.3.0
[v0.2.0]: https://github.com/alexherrero/agentm/releases/tag/v0.2.0
[v0.1.0]: https://github.com/alexherrero/agentm/releases/tag/v0.1.0
