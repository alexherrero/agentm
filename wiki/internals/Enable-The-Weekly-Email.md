<!-- mode: how-to -->
# How to enable the weekly email

> [!NOTE]
> **Status: implemented** — agentm task 200.
> **Goal:** Get one summary email every Sunday morning in place of the daily email, the field brief's email and the non-urgent alert emails.
> **Prereqs:** The mail path from [Enable the daily email](Enable-Email-Digest-Delivery) (steps 1 and 2: `email_to` and `email_smtp_url`), the runner, and `gh` signed in if you want the GitHub card.

`harness/skills/memory/scripts/weekly_email.py` builds the email from the week's records: the morning notes and scorecards, the run logs, project trackers, the latest field brief, GitHub, and any project's own feed. Each card carries a green, yellow or red pill. A green card shrinks to a chip; only cards that need a look are drawn in full. The full report is written to `diagnostics/weekly/<date>.md` under the memory root.

## Steps

1. **Add the weekly settings.** They live under one key, `plugins.autonomy.weekly`, in `~/.claude/.agentm-config.json`. Every field is optional:

   ```json
   "plugins.autonomy.weekly": {
     "link_base": "https://git.example/you/vault/src/branch/main/",
     "push_command": ["/path/to/your-vault-push"],
     "github_owner": "your-github-name",
     "project_cards": [
       {"project": "blog", "title": "Blog and readership", "icon": "✍️"},
       {"project": "home", "title": "House move", "icon": "🏠", "private": true}
     ],
     "exclude_projects": ["sandbox"],
     "report": {"title": "Servers", "name": "Backup server", "report_url": "https://…/{year}/{date}.md",
                "link": "https://…/{date}", "token_command": ["security", "find-generic-password", "-s", "your-token", "-w"],
                "wait_until": "12:30"}
   }
   ```

   - `link_base` is a web view of your vault's repository. Mail clients strip `obsidian://` links, so the email links there; without it the email has no links.
   - `push_command` runs before the send, so the report's page exists when you tap it.
   - A `private` project card shows only steps and dates, never the words in its notes.
   - `report` is optional. It quotes, in one line, a weekly status page that another system of yours writes as Markdown: a `**All good.**`, `**Needs a look.**` or `**Needs action.**` line, and table rows starting `| ACT | [area]` or `| LOOK | [area]`. `{date}` and `{year}` in the addresses become the week's Sunday. Leave it out and the email has no such line.
   - `token_command` prints a token to stdout. The token goes straight into the request and is never stored.
   - `wait_until` is how long the email waits on Sunday for a report that has not landed. Until then the job exits 75 and the runner tries again next cycle; after it, the email goes out with the line saying "not in yet". Without it, the email never waits.

2. **Register the two jobs.** Copy `templates/jobs/weekly-email.yaml` and `templates/jobs/urgent-lane.yaml` into `~/.agentm/runner/jobs/`. The weekly job runs on Sunday between 07:00 and 13:00, as soon as it can (or, with `wait_until`, as soon as the outside report is in); the urgent lane checks daily between 06:00 and 09:00.

3. **Turn the old emails off.** Set `enabled: false` in `~/.agentm/runner/jobs/observability-email-daily.yaml`, and add `--no-mail` to the command in `~/.agentm/runner/jobs/field-brief-weekly.yaml`. The morning note and the field brief keep being written; the weekly email reads them.

## Verify

```bash
python3 harness/skills/memory/scripts/weekly_email.py --no-mail --no-push
```

It prints where it wrote the report and the week's verdict. Open the report to see every card. Run without `--no-mail` to send one; add `--no-wait` to send before the outside report is in.

## Let another machine send it

A laptop that sleeps on Sunday morning sends late or not at all. If you have a machine that is always on, this one can build the report and hand it over to be sent.

1. **Give the other machine a door.** Make an SSH key for this alone, and limit it there to one forced command that takes a message on stdin and does nothing else. The command it is asked for is `report` or `urgent`. It prints `accepted` when it has stored the message, or `refused: <why>` and exits 1. The script's own header, `harness/skills/memory/scripts/mail_drop.py`, documents both messages. Sending them is that machine's job: the newest report on Sunday, an urgent message straight away.

2. **Configure the drop** in `~/.claude/.agentm-config.json`, then restart the daemon so its alerts go there too:

   ```json
   "plugins.autonomy.mail_drop": {
     "host": "drop@example.com",
     "identity_file": "~/.ssh/id_ed25519_drop",
     "only_sender": false
   }
   ```

   `to` is optional and defaults to `email_to`. Connect to the host once by hand first: the jobs never accept a host key they haven't met.

3. **Register the daily build.** Copy `templates/jobs/weekly-report.yaml` into `~/.agentm/runner/jobs/`. Once a day it builds the week so far, writes it over the same week's note, and hands it over. If the other machine is out of reach, the job keeps the report, and any urgent message that could not go, and tries again each cycle. If the other machine refuses, the job fails; after eight failures in a row the runner stops it until you clear it, as it does any job.

4. **Prove it.** Hand over an urgent message marked TEST, with the fault made up in a scratch folder:

   ```bash
   mkdir -p /tmp/drop-test
   echo '{"at": "2026-12-23T10:00:00Z", "model_calls": 1, "errors": ["Not logged in"]}' > /tmp/drop-test/enrich-runs.jsonl
   AGENTM_STATE_DIR=/tmp/drop-test AGENTMD=/usr/bin/false \
     python3 harness/skills/memory/scripts/weekly_email.py --urgent --test
   ```

5. **Compare, then switch.** Both machines send for now, and Sunday's email here hands over the very report it mails, so the two should match. When they do, set `only_sender` to `true` and restart the daemon. No scheduled job, nor the daemon, mails from this machine after that. Set it back to `false` to undo it.

While a drop is configured, the report leaves out the `report` line from step 1 and never waits for it.

## A project's own card

A project's tooling can write `projects/<project>/weekly-feed.json` in the vault, and its card shows it alongside the project's trackers:

```json
{"generated": "2026-11-08T07:00:00Z", "status": "look", "chip": "212 added",
 "numbers": [{"value": "212", "label": "episodes added", "rel": "projects/media/progress.md"}],
 "items": [{"text": "2 rips to triage", "mark": "look", "rel": "projects/media/rips.md"}]}
```

A feed older than the week is ignored.

## The urgent lane

The daemon emails straight away only for a stopped runner, a backup not landing, a stale index, a failed self-probe or a stalled committer. The daily check emails for a lapsed `claude` login or a daemon that does not answer, once until it clears. With a [mail drop](#let-another-machine-send-it), each of these is handed over as well. Every urgent send is logged to `urgent-log.jsonl` in the engine state dir, and the weekly email shows "Emailed you …" on the matching tile.

## See also

- [Autonomy — Delivery](agentm-autonomy#delivery--getting-it-in-front-of-you) — the design, and its amendment log.
- [Enable the daily email](Enable-Email-Digest-Delivery) — the mail path the weekly email rides.
- [Memory daemon reference](Memory-Daemon) — the daemon's status and alert codes the agent-health card reads.
