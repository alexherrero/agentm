# See memory work across two sessions

> [!NOTE]
> **Goal:** Tell your agent a fact in one session, and see a new session answer with it.
> **Prereqs:** AgentM installed with the [Setup guide](Setup-Guide), and Claude Code or Antigravity signed in.

You'll see a new session answer with a fact you told the session before it. Without M, every session starts knowing nothing of the last. The fact is one no agent could guess, so the answer can only come from memory.

## Steps

1. **Start a session.** In a project folder, start Claude Code:

   ```bash
   claude
   ```

   A new session opens, waiting for your message; in Antigravity, start a new conversation instead.

2. **Tell it something it couldn't guess.** Type:

   ```text
   Save this with the agentmemory tool: our staging database is called heron-7, and we never run migrations on a Friday.
   ```

   The agent saves the fact as a note in your vault.

3. **Check the note is there.** In a terminal:

   ```bash
   grep -rl heron-7 ~/agentm-memory
   ```

   It prints the note's path; if you chose your own vault folder when you installed, search that one.

4. **Start a new session.** In a new terminal, start Claude Code again:

   ```bash
   claude
   ```

   A second session opens with nothing from the first one in it; in Antigravity, start another new conversation.

5. **Ask about it.** Type:

   ```text
   What is our staging database called, and when do we avoid migrations?
   ```

   The agent answers heron-7 and Friday. M hands it the note with your question, or the agent searches your vault for it.

## If nothing comes back

Work through [Nothing comes back from memory](Troubleshooting#nothing-comes-back-from-memory) in Troubleshooting.

## Related

- [Setup guide](Setup-Guide): install M and check it worked.
- [Recall](Recall): how M finds notes for each message.
- [Memory tools](Memory-MCP-Tools): the two tools your agent saves and searches with.
- [Compatibility](Compatibility): what each harness gets.
