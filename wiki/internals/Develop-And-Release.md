<!-- mode: how-to -->
# How to try a change before it is released

> [!NOTE]
> **Goal:** Try a change to AgentM or crickets live in one folder, then as a release candidate, without touching the installed copy or your vault.
> **Prereqs:** A working copy (a clone or worktree) of the repository you changed, `python3` with PyYAML, and the `claude` command. Go builds the dev daemon. `agy` is needed only for the Antigravity step.

A change goes through five stages after it is written: a dev session, the pull request's checks, a candidate, an optional trial, and the release. Each stage runs the change somewhere the one before could not, and none of them runs it on your real data until the release. The release puts out the same files the candidate was tested as.

## Steps

1. Turn a dev session on in the folder you are working in:

   ```bash
   python3 scripts/dev_session.py on --agentm . --crickets ../crickets
   ```

   Either working copy may be given alone. Claude Code sessions started in this folder now load the dev plugins, and sessions anywhere else keep the installed ones. The agentm working copy's `agentmd`, which runs its session hooks, is built into the session's data folder, so this needs Go. Run the command again after you change a hook's Go code. The session gets a vault, an index and a daemon port of its own. `--vault scratch`, the default, is a small sample vault; `--vault copy` is a snapshot of your vault with no git history, remote or plugin settings. The folder's `.claude/settings.local.json` holds the switch, and it is kept out of git.

2. Start the dev daemon, so the session's memory tools have something to talk to:

   ```bash
   python3 scripts/dev_session.py daemon start
   ```

3. Run a scheduled job once against the dev vault:

   ```bash
   python3 scripts/dev_session.py job vault-lint
   ```

   Mail and notifications are off, and nothing is added to the schedule.

4. For Antigravity, install the dev plugins into a scratch home and open `agy` there:

   ```bash
   python3 scripts/dev_session.py agy --open
   ```

   The first time, Antigravity asks you to sign in. That sign-in is yours to do, and it stays in the scratch home.

5. Turn the session off. The settings file goes back to exactly what it was, and the dev daemon stops:

   ```bash
   python3 scripts/dev_session.py off
   ```

6. Open the pull request. Besides the usual suites, CI installs the built package in an empty home and tests this change against the other repository's latest release.

7. After the candidate is tagged (`vX.Y.Z-rc.N`), test it:

   ```bash
   python3 scripts/candidate_test.py v10.12.0-rc.1
   ```

   It prints one PASS or FAIL line per check: download, clean install, every hook, a memory round trip, every job once, plan and tracker resolution, an upgrade from the current release, and a rollback. `--dist DIR` tests a candidate built on your own machine instead.

8. Optionally, run the candidate for a day on your own machine with `agentm-update --from`. Skip this only for a small fix. Then promote it: the release gets the candidate's exact files, so their checksums match.

## Take a restore point before an update

A rollback restores code, not notes. Before you update, tag your vault, so you can return a note to how it was:

```bash
vault="$(python3 ~/.local/share/agentm/current/scripts/harness_memory.py resolve vault)"
git -C "$vault" tag "before-$(date +%Y%m%d)"
```

Afterwards, `git -C "$vault" diff before-<date>` shows what changed, and `git -C "$vault" restore --source=before-<date> -- <note>` brings one note back.

## Limits

| What | Why |
|---|---|
| A dev session refuses your live vault, index and daemon port | With `AGENTM_HOME` on a working copy, every resolver refuses them and exits non-zero. Point the session at its own data instead |
| Antigravity has no per-folder plugin setting | Its dev copy lives in a scratch home, not in the folder |
| Hooks installed in `~/.claude/settings.json` still fire in the dev folder | Until a machine runs AgentM as a plugin, there is no per-folder switch for them |
| Dev code never runs on the schedule | `job` runs one job once, with a runner home of its own |
| A rollback does not undo vault changes | Use a restore point, as above |

Each script's `--help` lists its options. `agentm-update`'s flags are in the [Installer CLI reference](Installer-CLI), and installing and moving between releases is in the [setup guide](Setup-Guide#update-and-roll-back).
