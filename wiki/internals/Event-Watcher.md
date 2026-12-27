<!-- mode: reference -->
# Event watcher (`agentmwatch`) reference

`agentmwatch` watches GitHub for events that an installed list names, and hands over a job for each new one. A job says which session to start or wake, and the exact prompt. This page covers the list format, where lists go, and what the watcher remembers.

**It can't start a session yet.** This version writes each job to a file and stops there. Its background job also ships switched off.

Source: [`daemon/internal/eventwatch`](https://github.com/alexherrero/agentm/tree/main/daemon/internal/eventwatch) and [`daemon/cmd/agentmwatch`](https://github.com/alexherrero/agentm/tree/main/daemon/cmd/agentmwatch). Design: [AgentM Runner](agentm-runner).

## ⚡ Quick reference

| | |
|---|---|
| Program | `~/.local/bin/agentmwatch`, beside `agentmd` and `agentmdream` |
| Runs | One check, then it exits. The runner's job `agentmwatch.yaml` starts it at every 30-minute cycle |
| Asks GitHub | github.com only, through the `gh` command and the sign-in `gh` already has. It never reads the token |
| Calls to a model | None |
| Its folder | `~/.agentm/watch`; `$AGENTM_WATCH_HOME` names another |

```bash
agentmwatch check     # one check; -dry-run prints the jobs as JSON and remembers nothing
agentmwatch status    # what the last check found, and what is waiting; -json for a program
agentmwatch version
```

`check` exits `0` when it did its work, which includes having no list to read. It exits `75` when GitHub couldn't be read or the check was stopped, which asks the runner to try again at its next cycle. It exits `1` when its own folder can't be read or written, and then starts nothing.

## Turning the job on

No install or update registers the job or switches it on. [Run the background jobs](Run-The-Background-Jobs) sets up the runner and its folders. Then copy `templates/jobs/agentmwatch.yaml` to `~/.agentm/runner/jobs/` and set `enabled: true` in the copy.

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
limits:
  new_sessions_a_day: 2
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
| `limits.new_sessions_a_day` | From 1 to 3, and 3 when left out. The count is one for the whole machine, across every list |
| `apps` | The app that each kind of event opens in. `github` is the only kind, and `claude` the only app |
| `ending` | Text added after a blank line to the end of every prompt |
| `prompts` | Each prompt, by name |
| `events[].find` | The question to ask, from the table below |
| `events[].where` | What narrows the question |
| `events[].group` | `repository` puts all that one check finds in a repository into one job |
| `events[].words` | How a prompt says what happened, for `{did}` |
| `events[].wake` | The prompt for the session that already has the pull request. Only `comments-on-my-pull-requests` takes it |
| `events[].start` | A new session: its `prompt`, its `name`, `name_for_one` for a group of one, and `read_only`, which must be given |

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

**A prompt never carries what other people wrote.** It gets links, numbers, usernames, and repository, workflow and branch names. Each link is rebuilt and compared, and workflow and branch names are cut to 80 plain characters.

## What is handled once

| Found | Handled again when |
|---|---|
| Something that happened: a pull request opened, a comment, a review, a request, a tag | Never |
| A failing workflow | A run at or after the handled one passed, and it fails again |
| A pull request with a failed check | Its checks finished with none failed, and one fails again |
| A pull request that waited | A check on it failed, and it is clear again for the whole time |

- Something that happened counts only from when its event was first looked for. A failing workflow or pull request counts whenever it is found.
- A job over the daily limit, or one whose app can't take it, waits. The longest waiting goes first. Waking a session doesn't count towards the limit.
- However many comments a pull request gets, one check sends one message about it.
- A job is written down before it is handed over. After a check that was cut off, the app is asked whether it got the job. If it can't say, the job isn't sent again, and the log names it.
- Two checks can't run at once: the second does nothing.
- After a long sleep, events up to 30 days old are still found.

## Its folder

| File | Contents |
|---|---|
| `watch.log` | One line for each check: what it found, started or woke, and what is waiting. Past a megabyte, the older half goes |
| `state.json` | What was handled, what is waiting, today's count, and the last check's status. If it can't be read, nothing starts |
| `jobs.jsonl` | The jobs this version writes down in place of starting them |
| `lock` | Held while a check runs |

## Trying a list

`-list` reads a list that isn't installed, and `-since` counts older events as new. Both need `-dry-run`, which hands nothing over. It still asks GitHub.

```bash
agentmwatch check -dry-run -list ./watch.yaml -since 2026-01-31T00:00:00Z
```

## See also

- [AgentM Runner](agentm-runner): the design that governs this, and why it works this way.
- [Memory daemon reference](Memory-Daemon): the other two programs.
- [Installer CLI](Installer-CLI): how the programs get to `~/.local/bin`.
