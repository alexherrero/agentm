# How to run the background jobs

> [!NOTE]
> **Goal:** Have your computer run AgentM's background jobs on a schedule, every 30 minutes, without a session open.
> **Prereqs:** macOS or Linux, with AgentM installed from a release (it lives in `~/.local/share/agentm/current`), and `python3` (3.8 or newer) with PyYAML on your `PATH`. Windows has no scheduler set-up; see [Compatibility](Compatibility).

AgentM's background jobs (the nightly email, the scorecards, the vault checks) are started by one small program, the runner. Each time it runs, it reads the jobs you have turned on, runs the ones that are due, and stops. Your operating system's scheduler starts it every 30 minutes. AgentM ships a ready-made scheduler file for each system in `templates/triggers/`.

## Steps

### 1. Make the runner's folders and turn on a job

The runner keeps your jobs and its records in `~/.agentm/runner`. Make the folders, then copy in a job you want from the shipped templates:

```bash
mkdir -p ~/.agentm/runner/jobs ~/.agentm/runner/state ~/.agentm/runner/telemetry
cp ~/.local/share/agentm/current/templates/jobs/vault-lint.yaml ~/.agentm/runner/jobs/
```

Each job's file says whether the job is live. With `dry_run: true`, as in `vault-lint.yaml`, the runner records the command it would run and changes nothing; set it to `false` once you trust the job. Many of the other files ship with `dry_run: false`, and a few of those call the `claude` command, so read a job's file before you copy it in.

### 2. Run one cycle by hand

```bash
bash ~/.local/share/agentm/current/scripts/agentm-runner.sh run
```

It prints what it loaded and ran, and exits 0. The jobs need Python and PyYAML. If either is missing, the runner says what to install, exits 1 and writes nothing. Install it and run the command again before you go on.

### 3. Turn on the scheduler

Pick the one for your system.

#### Linux, with systemd

Copy the two unit files, then turn the timer on:

```bash
mkdir -p ~/.config/systemd/user
cp ~/.local/share/agentm/current/templates/triggers/agentm-runner.service \
   ~/.local/share/agentm/current/templates/triggers/agentm-runner.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now agentm-runner.timer
```

The first run comes a minute later, then 30 minutes after each run ends. A user timer only runs while you are logged in. On a server, let it run all the time:

```bash
sudo loginctl enable-linger "$USER"
```

#### Linux, with cron

If you have no systemd, add the line in `templates/triggers/agentm-runner.crontab` to your crontab with `crontab -e`. It runs the same command every 30 minutes.

#### macOS, with launchd

Fill in your home folder and load the agent:

```bash
sed "s|__HOME__|$HOME|g" ~/.local/share/agentm/current/templates/triggers/com.agentm.runner.plist \
  > ~/Library/LaunchAgents/com.agentm.runner.plist
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.agentm.runner.plist
```

#### From a clone instead of a release

The scheduler files name the release install. If you run AgentM from a clone of the repo, put the clone's path in place of `~/.local/share/agentm/current` in the copied file.

### 4. Check the scheduler runs it

After the first scheduled run, `~/.agentm/runner/state/last-cycle.json` holds the latest cycle, and `~/.agentm/runner/telemetry/runner-launchd.log` holds its output. This lists any job the runner has stopped after repeated failures:

```bash
bash ~/.local/share/agentm/current/scripts/agentm-runner.sh health
```

### 5. See whether it all works

Turn on the page that checks the rest, and the weekly drills that check the page:

```bash
cd ~/.local/share/agentm/current
cp templates/jobs/proof-page.yaml templates/jobs/proof-drills.yaml ~/.agentm/runner/jobs/
```

The page is rebuilt every hour. Once it has been built, open it:

```bash
python3 ~/.local/share/agentm/current/scripts/health/proof_page.py open
```

The page follows the path a memory takes, from capture to recall. Each link is a card that reads Proven, Failed, Out of date or Unchecked, with the date of its evidence and, when it isn't proven, the reason. Out of date means there is nothing recent enough to say; a link whose job you haven't turned on has no proof. The charts show the last two weeks to a month, and leave a gap for a day with no record.

The same folder holds `view.json`, the page as numbers alone, for another program to draw. It holds no note's name, no path and no reason. `scripts/health/proof_view.py` lists every field.

## Troubleshooting

See [A background job fails](Troubleshooting#a-background-job-fails) in Troubleshooting.

## See also

- [Compatibility](Compatibility): what each operating system gets.
- [Setup guide](Setup-Guide)
