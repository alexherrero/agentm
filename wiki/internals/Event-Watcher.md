<!-- mode: reference -->
# Event watcher (`agentmwatch`) reference

`agentmwatch` watches GitHub for events that an installed list names, and starts or wakes a session for each new one, in Claude Code or in Antigravity. This page covers the list format, where lists go, how sessions start and wake, and what the watcher remembers.

It ships switched off, and works on a Mac with the Claude desktop app. For Antigravity it also needs [AgentM Watch](#sessions-in-antigravity) switched on.

Source: [`daemon/internal/eventwatch`](https://github.com/alexherrero/agentm/tree/main/daemon/internal/eventwatch), [`daemon/internal/claudeapp`](https://github.com/alexherrero/agentm/tree/main/daemon/internal/claudeapp), [`daemon/internal/antigravityapp`](https://github.com/alexherrero/agentm/tree/main/daemon/internal/antigravityapp), [`daemon/internal/handoff`](https://github.com/alexherrero/agentm/tree/main/daemon/internal/handoff), [`daemon/internal/readonly`](https://github.com/alexherrero/agentm/tree/main/daemon/internal/readonly) and [`daemon/cmd/agentmwatch`](https://github.com/alexherrero/agentm/tree/main/daemon/cmd/agentmwatch). Design: [AgentM Runner](agentm-runner).

## ⚡ Quick reference

| | |
|---|---|
| Program | `~/.local/bin/agentmwatch`, beside `agentmd` and `agentmdream` |
| Runs | One check, then it exits. The runner's job `agentmwatch.yaml` starts it at every 30-minute cycle |
| Asks GitHub | github.com only, through the `gh` command and the sign-in `gh` already has. It never reads the token |
| Calls to a model | None of its own. The sessions it starts use your Claude or Antigravity plan |
| Starts sessions with | The `claude` command, only while the Claude app is open. In Antigravity, AgentM Watch does it from inside the app |
| Its folder | `~/.agentm/watch`; `$AGENTM_WATCH_HOME` names another |

```bash
agentmwatch check     # one check; -dry-run prints the jobs as JSON and remembers nothing
agentmwatch status    # what the last check found, and what is waiting; -json for a program
agentmwatch sidecar   # AgentM Watch: only the Antigravity app can start it
agentmwatch version
```

`check` exits `0` when it did its work, which includes having no list to read. It exits `75` when GitHub couldn't be read or the check was stopped, which asks the runner to try again at its next cycle. It exits `1` when its own folder can't be read or written, and then starts nothing.

## Turning the job on

No install or update registers the job or switches it on. [Run the background jobs](Run-The-Background-Jobs) sets up the runner and its folders. Then copy `templates/jobs/agentmwatch.yaml` to `~/.agentm/runner/jobs/` and set `enabled: true` in the copy.

**Then let Claude Code trust the watcher's folder.** Run `claude` once in `~/.agentm/watch` and accept. The watcher opens a session there when a repository has no folder on this Mac. Until you do, such a job waits, and the log says so.

A rollback to a release from before the watcher takes `agentmwatch` away. Switch the job off first, or it fails until the runner stops it.

An updater from before the watcher (10.35.1 and earlier) leaves `agentmwatch` out of the release it installs. Run `agentm-update` a second time to bring it.

## Where lists go

A list is a file named `watch.yaml` at the top of a Claude Code plugin. The watcher reads it when the plugin is both:

- installed for you, so its scope in `~/.claude/plugins/installed_plugins.json` is `user`;
- switched on in `enabledPlugins` in `~/.claude/settings.json`.

So installing, updating or removing the plugin does the same to its list. Where `$CLAUDE_CONFIG_DIR` is set, both files are read from there.

A list can start sessions, so it is never looked for anywhere else. A repository can name plugins for whoever opens it. Those have the scope `project` or `local`, and their lists are ignored.

## The list format

```yaml
format: 1
name: harbour-lights
apps:
  github: claude
ending: |
  Keep it under 100 words.
prompts:
  broken: |
    The workflow {name} failed on {branch} in {repo}: {link}. Find out why.
  answer: |
    {person} {did} your pull request {link}. Tell me what they need.
  weigh: |
    {person} {did} my pull request {link}. Draft a reply for me.
events:
  - name: broken-workflow
    kind: github
    find: failed-workflows
    start:
      prompt: broken
      name: "{repository}: {name} failed"
      read_only: false
  - name: said-on-mine
    kind: github
    find: comments-on-my-pull-requests
    words:
      comment: commented on
      review: reviewed
    wake:
      prompt: answer
    start:
      prompt: weigh
      name: "{repository}: {person} {did} a pull request"
      read_only: true
```

| Key | Meaning |
|---|---|
| `format` | `1` |
| `name` | The list's own name, in small letters, digits and hyphens. Changing it, or an event's name, makes the watcher forget what it handled |
| `limits.new_sessions_a_day` | Ignored. Lists for AgentM 10.38.2 and earlier could set it, so it's still accepted. Any other key under `limits` refuses the list |
| `apps` | The app that each kind of event opens in. `github` is the only kind. The apps are `claude` and `antigravity`. What only reads [always opens in Claude](#sessions-in-antigravity) |
| `scripts` | Scripts that its read-only sessions may run, each as `<plugin>@<marketplace>/<path>`. The plugin must be installed for you and switched on. A session can give a script any arguments, so name only ones that change nothing |
| `ending` | Text added after a blank line to the end of every prompt |
| `prompts` | Each prompt, by name |
| `events[].find` | The question to ask, from the table below |
| `events[].where` | What narrows the question |
| `events[].group` | `repository` puts all that one check finds in a repository into one job |
| `events[].words` | How a prompt says what happened, for `{did}` |
| `events[].wake` | The prompt for the session that already has the pull request. Only `comments-on-my-pull-requests` takes it, and only [people with access](#who-can-wake-a-session) set it off |
| `events[].start` | A new session: its `prompt`, its `name`, `name_for_one` for a group of one, and `read_only`, which must be given. For `comments-on-my-pull-requests` it must be `true` |

A list is used whole or not at all. An unknown key, question, app, filter or `{part}` refuses it, and the log says why. Other lists still work.

## The questions

"Your repositories" are the ones the signed-in account owns. They are looked up at every check, without forks and archived ones.

| `find` | Finds | `where` | Parts |
|---|---|---|---|
| `new-pull-requests` | Pull requests opened in your repositories | `author` (needed) | `{person}` `{did}` `{link}` `{number}` |
| `pull-request-checks` | Open pull requests in your repositories, by how their checks stand | `author` and `checks` (needed), `waited`, `merges_itself` | `{link}` `{number}` |
| `failed-workflows` | Workflows whose latest finished run on the default branch failed. Skipped and cancelled runs don't count, nor do runs that a pull request, an issue, a comment or another workflow set off | none | `{link}` `{name}` `{branch}` |
| `requests-for-me` | People who asked for your review or tagged you, on any open pull request on GitHub | `asked` (needed), `author` | `{person}` `{did}` `{link}` `{number}` |
| `comments-on-my-pull-requests` | People who commented on or reviewed your pull requests, anywhere on GitHub | none | `{person}` `{did}` `{link}` `{number}` |

- Every prompt and session name can also use `{repo}` (`owner/name`) and `{repository}` (`name`).
- With `group: repository`, the parts are `{repo}`, `{repository}`, `{links}` and `{count}`. Only `pull-request-checks` and `failed-workflows` can be grouped.
- `author` is `people`, `not-me` or `app/<name>`. `people` leaves out bots and your own account.
- `checks: failed` means a check failed and none is still running. `checks: clear` means nothing failed and nothing is running, which includes having no checks.
- `waited: 24h` goes with `checks: clear`. The time counts from the last push or the last finished check, whichever is later.
- `merges_itself: false` leaves out pull requests with auto-merge on or in a merge queue.
- `asked` is a list of `review-request`, `mention` or both.
- `words` can name `opened`, `review-request`, `mention`, `comment` and `review`, whichever the question can find.

Two events that would give a new session the same prompt about the same pull request in one check share one job.

## Who can wake a session

A woken session can change code and push, and anyone can comment on a public pull request. So only people with access to the repository can wake one. No list can change that.

GitHub says how each person stands to the repository. `OWNER`, `MEMBER` (of the organization that owns it) and `COLLABORATOR` have access. Every other answer counts as no access, and so does a missing one or one the watcher doesn't know.

| Who commented or reviewed | A session has the pull request | It has one, with Auto-fix on | None has it |
|---|---|---|---|
| Someone with access | It is woken | Nothing is sent: the app tells it | A new read-only session |
| Someone without | A new read-only session | A new read-only session | A new read-only session |
| Both, in one check | It is woken about the first, and one new read-only session gets the second | One new read-only session gets the second | One new read-only session gets both |

- The app only passes on comments from people who can push, so Auto-fix doesn't silence anyone else here.
- If one of the two has to wait, the other still goes.
- Comments and reviews are read newest first, back to the last check, so a flood doesn't hide what someone else said. Two gaps are left. By a rough estimate, about 60,000 comments on one pull request would use up the 10 minutes a check may take, and then nothing is handed over. And a review that was sent more than 30 days after it was started can be missed, if over 100 newer ones came after it.
- How someone stands is read again at every check, so a comment that waits goes by the latest answer.

**A prompt never carries what other people wrote.** It gets links, numbers, usernames, and repository, workflow and branch names. Each link is rebuilt and compared, and workflow and branch names are cut to 80 plain characters.

## What is handled once

| Found | Handled again when |
|---|---|
| Something that happened: a pull request opened, a comment, a review, a request, a tag | Never |
| A failing workflow | A run at or after the handled one passed, and it fails again |
| A pull request with a failed check | Its checks finished with none failed, and one fails again |
| A pull request that waited | A check on it failed, and it is clear again for the whole time |

- Something that happened counts only from when its event was first looked for. A failing workflow or pull request counts whenever it is found.
- There's no limit on how many sessions start in a day.
- A job whose app can't take it waits, and the longest waiting goes first.
- A check may take 10 minutes. Jobs it doesn't get to wait for the next check, and the log and `status` name them.
- However many comments a pull request gets, one check sends at most one message about it and starts at most one session.
- A job is written down before it is handed over. After a check that was cut off, the app is asked whether it got the job. If it can't say, the job isn't sent again, and the log names it.
- Two checks can't run at once: the second does nothing.
- After a long sleep, events up to 30 days old are still found.

## How a session starts in Claude

1. The session opens with a harmless first prompt, so that its ID is known before it has work.
2. The watcher stops the session's process, and waits until Claude Code has let go of the session. A session resumed before that becomes a copy. It usually takes about a second. After half a minute the watcher gives up: nothing is sent and the job waits.
3. For a read-only job, the watcher checks that the hook holds the session. The first prompt asks it to read its start file, and the hook's answer to that read is the proof. Without the proof the session is removed and gets no work.
4. The real prompt goes in.
5. Once the session has finished, the next check shows it in the Claude app, and it [goes to Now](#how-its-sessions-get-to-now).

No session is opened to read in a folder whose own settings turn hooks off or set environment variables.

When the proof is missing, the log says which of these it was:

| The log says | What happened | What the watcher does |
|---|---|---|
| The hook that holds a session to reading isn't working | The hook didn't run, or didn't judge the read | The job waits |
| A new Claude session answered without opening its start file | The model skipped the file, so the hook had nothing to judge | It tries one more new session in the same check. If that one skips the file too, the job waits |
| What it did can't be read | The session's saved file is missing or can't be read, so neither can be told | The job waits |

It opens in one of these folders:

| The repository | A read-only job | A job that changes code |
|---|---|---|
| Has a folder here that Claude Code trusts | That folder | A worktree of its own |
| Has none | An empty folder in `rooms/` | A fresh copy in `copies/` |

A session that changes code starts in the permission mode you set for new sessions.

## How its sessions get to Now

If your sidebar in the Claude app has a section named Now, the sessions the watcher starts go there. So do the ones it wakes with the `claude` command. Without that section, nothing moves.

Only an open session can use the app's tools, so the watcher leaves a request in `now/`. The [module that passes on messages](#how-a-session-is-found-and-woken) looks there every 15 seconds, in every open session, and the first one to claim the request moves the session.

- **It moves once for each start or wake.** If you then drag the session somewhere else, it stays there.
- **It only moves from no section, Soon, Later or Whenever.** In any other section it stays. So does a session that is pinned, nested under another one, a side chat or archived.
- **A new session moves once the app lists it.** The app can't list it while it runs in the background. The next check after it finishes shows it in the app, so that can be 30 minutes after the start, or longer for a long job.
- **It waits for what is missing.** If the app doesn't list the session yet, or no open session has the app's tools, the request stays for a day. After that it's ignored.
- **A session that was already open gets no request.** Its message goes in from inside the app.
- A move that fails changes nothing about the job, and isn't tried again. No model is called.

## How a session is found and woken

The watcher looks in both apps, whichever one the list names. Antigravity's sessions count for a list that names `claude` only if AgentM Watch is switched on. With the app closed, the watcher goes by the choice that Antigravity saved. If both have a session for the pull request, the one used last is woken, in its own app. The table below is about Claude; [Antigravity](#sessions-in-antigravity) has its own way.

In Claude, the session for a pull request is the one whose own create command returned its link. Failing that, it is one that pushed to its branch, if the push went to the pull request's repository or Claude Code itself ties the session to the pull request. A session that only mentions the link is never picked. Where Auto-fix is on for the pull request, the app already tells the session, so the watcher sends it nothing. [Who can wake a session](#who-can-wake-a-session) says whose comments get this far.

| The session | How the message gets there |
|---|---|
| Isn't open anywhere | The `claude` command resumes it, in the permission mode it was last in |
| Is open, or the app has it ready | A small module that runs in open Claude sessions passes it on. A session tells itself; if it isn't running, another session in the app sends it on |
| Would come back in another mode than it was last in | The same module, never the command. A session last in the mode that allows everything is resumed as it is |

- The module ships in AgentM's Claude plugin, so an install from a clone doesn't have it. It needs a session that you have used since the app opened.
- A session's message can't be both given up and sent: whoever writes the job's file in `fate/` first has the last word.
- A session that runs in the background is stopped first, and is resumed only once Claude Code has let go of it, as [for a new one](#how-a-session-starts-in-claude). If that takes too long, the job waits.
- If the `claude` command still makes a copy of a session, the copy is stopped and the log says so. The job isn't sent again.

## Sessions in Antigravity

Only a program that the Antigravity app runs itself can start or wake the app's sessions. So the watcher leaves an order in `antigravity/orders/`, and the helper AgentM Watch carries it out with the app's own `agentapi` command. The helper is `agentmwatch sidecar`, the same program. [Switch on AgentM Watch](Switch-On-AgentM-Watch) says how to turn it on and off.

**What opens there.** A list with `github: antigravity` sends its events there, with the same prompts. What only reads opens in Claude instead, and the log says so. Antigravity has no mode that holds a session to reading, and it lets a change through if the hook that should stop it breaks. A job in a repository that isn't yours opens in Claude too, because its own files would speak to a session that nothing limits.

**How a session starts.**

1. The watcher picks the repository's folder. It uses one of yours only if Claude Code trusts it. Otherwise it makes one copy in `antigravity/copies/` and keeps it for later jobs, also when Antigravity has a project for a folder of yours. That folder could be a download whose `.git` somebody else prepared, and no check finds everything that can be hidden in there. To have jobs open in your own folder, open it in Claude Code once and trust it.
   - **The watcher's copy:** if a session changed its git settings so that they could run a program or fetch from another server, the job waits and the log says why.
   - **Submodules:** the watcher never runs git inside one, because it has settings of its own.
   - **Big files that git-lfs keeps elsewhere:** the watcher doesn't download them, because the repository says which server to ask. A session that needs them runs `git lfs pull`.
2. It uses the Antigravity project that has only that folder. Where there is none, it writes one in `~/.gemini/config/projects/`, in the form that `agy --new-project` writes.
3. It makes the job a git worktree in the folder, at `.claude/worktrees/watch-<job>`, from the newest commit on the default branch. If `.claude` or `.claude/worktrees` is a link, it makes none and the job waits.
4. AgentM Watch starts the session with a first message that names the worktree and asks for nothing. Then it sends the real prompt, unchanged.

If the app refused to start the session, the worktree is removed and the job waits.

**How a session is found.** In Antigravity, the watcher wakes only sessions that it started itself. AgentM Watch writes down which session got each job, in `antigravity/sessions/`. A session has a pull request in two cases:

- The job it got was about that pull request.
- The pull request's branch is the one that the watcher made for the session, `watch-<job>`, in the same repository. A branch of that name in a fork doesn't count, because anyone can make one.

If several sessions have it, the one used last is woken. A note is kept for 90 days, and each wake writes a new one. A session you deleted isn't woken.

A session that you started in Antigravity yourself is never woken, also when it made the pull request. A new session starts instead. All that Antigravity saves of a command is what it printed, and git, its helpers and servers also print what other people wrote. So nothing in there proves who pushed.

**What a session may do.** It runs with your own Antigravity permissions. Antigravity's guide says that it refuses a command you haven't allowed when nobody is there to approve it.

| What happened | What the watcher does |
|---|---|
| A list names `claude`, and AgentM Watch is off | Claude gets the job, as it would without Antigravity |
| Antigravity is closed, or AgentM Watch is off | The job waits. You get one notification, and no other until AgentM Watch has run again |
| AgentM Watch is on and doesn't take the order within a minute | The watcher takes the order back, and the job waits |
| A new session opened, and Antigravity refused to give it the job | The job waits, and no new session is tried for 6 hours. The empty session stays in the app |
| It took the order and didn't say how it went | The job counts as sent, and the log names it |
| Two checks, or two helpers, at once | The first to create the job's file in `fate/` sends it. The other does nothing |
| Antigravity isn't installed | Jobs for it wait, and the log says why. Everything for Claude works as before |
| The notes of which sessions it started can't be read | A new session starts where one would have been woken. The log and the morning note say so |

The worktrees and their branches stay until you remove them, because a session may still need its own. `git worktree remove` takes one away.

## Sessions that only read

The hook `read-only-sessions` holds them, with their sub-agents and any copies, until you type a message in one in the Claude app. Until then they can read files, run `gh` commands that only read, run the scripts their list names, and write notes in `notes/<job>/`. Everything else is refused, and so is a call that the hook can't judge. Waking one changes nothing.

After your message, the session can do what you ask, such as merge the pull request or run tests, under the permission mode shown below the message box. Sub-agents that were already running stay held. Only words you type in the app count. A slash command doesn't, and neither does a suggested reply you click or what the app sends by itself after an error. Two things can still count: a few of the app's buttons that send ready-made words, and text that a link filled in, once you send it. A message from another session, a notice, a scheduled task or a terminal doesn't. [The hook's page](https://github.com/alexherrero/agentm/blob/main/harness/hooks/read-only-sessions/hook.md) has the exact limits.

## When something doesn't work

- **The app is closed.** The jobs for it wait. You get one notification, however many checks pass, and the next check with the app open hands them over.
- **GitHub can't be read, or no session can start, for a day.** The morning note says since when, and why.
- **Saved sessions can't be read.** A new session starts where one would have been woken. The log says so, and so does the next morning note.

`agentmwatch status -json` has all three, as `cannot_read_github`, `cannot_start_sessions` and `cannot_read_sessions`.

## Its folder

| File | Contents |
|---|---|
| `watch.log` | One line for each check: what it found, started or woke, and what is waiting. Past a megabyte, the older half goes |
| `state.json` | What was handled, what is waiting, and the last check's status. If it can't be read, nothing starts |
| `lock` | Held while a check runs |
| `held/`, `offers/` | The sessions held to reading, and the start file each one reads first |
| `rooms/`, `copies/` | Folders for repositories that have none on this Mac |
| `notes/` | What read-only sessions wrote |
| `outbox/`, `fate/` | Messages for open sessions, and what became of each job |
| `sessions/` | Sessions to show in the app once they finish |
| `now/` | Sessions to move to Now, and which of those were dealt with |
| `antigravity/` | The orders for AgentM Watch, which session got each job (`sessions/`), when it last ran (`alive`), and copies of repositories |

Don't delete `held/`: a session it lists would no longer be held.

## Trying a list

`-list` reads a list that isn't installed, and `-since` counts older events as new. Both need `-dry-run`, which hands nothing over. It still asks GitHub. It doesn't look for sessions, so a job's `if` says when it would go: a comment from someone without access has only a `start`, with no `if`.

```bash
agentmwatch check -dry-run -list ./watch.yaml -since 2026-01-31T00:00:00Z
```

## See also

- [AgentM Runner](agentm-runner): the design that governs this, and why it works this way.
- [Memory daemon reference](Memory-Daemon): the other two programs.
- [Switch on AgentM Watch](Switch-On-AgentM-Watch): the steps in the Antigravity app.
- [Installer CLI](Installer-CLI): how the programs get to `~/.local/bin`.
