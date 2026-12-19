# Troubleshooting

> [!NOTE]
> **Goal:** Find what is wrong from what you see, and fix it.
> **Prereqs:** AgentM installed from a release with the [Setup guide](Setup-Guide).

Find what you see below, then work through its checks in order: the first one that fails tells you what to fix.

## Nothing comes back from memory

You saved a note, and a new session doesn't use it. These commands search for heron-7, the fact from [See memory work across two sessions](See-Memory-Across-Two-Sessions). Use a word from your note instead.

1. **The memory service answers.** `curl -s http://127.0.0.1:7821/health` replies with `"ok": true`. If you changed the port, use yours.
2. **The memory tools are connected.** `claude mcp list` shows `agentmemory` as connected, and `agy mcp list` shows it as enabled. If it is missing, run the install command again.
3. **Both sessions started after the install.** A session that was already open when you installed runs without M. Ask the question in a session you started after the note was saved.
4. **The note is on disk.** `grep -rl heron-7 ~/agentm-memory` prints the note's path. If it prints nothing, the first session didn't save the fact. If you chose your own vault folder when you installed, search that one.
5. **Search finds the note.** `agentmd search heron-7` prints the note and the fact in it. This is the index the second session searches.
6. **The question shares words with the note.** Search matches words, not meaning, because a release install has no embedding model yet. A question with none of the note's words, such as "Which server holds our test data?", brings nothing back. Use words the note has.

## Find the memory service's log or port

- **The log on macOS.** The memory service writes to `~/Library/Logs/agentm/daemon.log`.
- **The port.** The memory service answers on port 7821. If you changed `daemon.port` in `~/.claude/.agentm-config.json`, use that port in the commands on this page.

## A background job fails

- **`PyYAML not available`.** The scheduler found a `python3` without PyYAML. Install it for that Python (`sudo apt install python3-yaml` on Debian and Ubuntu, `python3 -m pip install --user pyyaml` elsewhere).
- **The service fails at once on Linux.** Its log folder, `~/.agentm/runner/telemetry`, is missing. Make it with the `mkdir` line in step 1 of [Run the background jobs](Run-The-Background-Jobs).
- **A job needs `agentmd`.** Jobs such as the nightly enrichment call the AgentM binaries in `~/.local/bin`. The release install puts them there. The scheduler files already add that folder to `PATH`.

## Related

- [Setup guide](Setup-Guide): install M and check it worked.
- [See memory work across two sessions](See-Memory-Across-Two-Sessions): save a note and see it come back.
- [Run the background jobs](Run-The-Background-Jobs): have your computer run the scheduled jobs.
- [Known issues](Known-Issues): limits in the current release, and what to do about each.
