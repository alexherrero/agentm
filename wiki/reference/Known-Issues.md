<!-- mode: reference -->
# Known issues

Limits and rough edges in the current release, and what to do about each.

| What you see | Why | What to do |
|---|---|---|
| Search finds a card only when your words are in it | The installer doesn't fetch an embedding model yet, so search matches words, not meaning | Search with two or three distinctive words, and try a second wording. Agents are told to do the same |
| `agentmd status` says `git degraded: not a repository` | A new vault is a plain folder, and a history is kept only when the vault is a Git repository | [Keep a history with Git](Setup-Guide#keep-a-history-with-git), or leave it. Saving and searching work either way |
| A session that was open during an install or an update carries on as before | A session keeps the plugin it started with | Open a new session |
| An Antigravity session leaves no session record | The record of a session is written on Claude Code only, for now | Nothing. Cards, search and the opening brief work the same on both |
| On Windows there are no memory tools and no background jobs | The memory service and the scheduler set-up don't run on Windows yet | [Compatibility](Compatibility) lists what Windows gets today |
| Two copies of a note after editing it on two machines | Google Drive copies files, and nothing merges two edits of the same note | Edit from one machine at a time. Merge the two copies by hand and delete the extra one |

## Reporting a problem

If you hit something that isn't here, [open an issue](https://github.com/alexherrero/agentm/issues). The output of `agentmd status` and `agentmd version` helps.

## See also

[Reference](Reference) · [Compatibility](Compatibility) · [Setup guide](Setup-Guide)
