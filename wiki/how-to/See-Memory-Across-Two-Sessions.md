# See memory work across two sessions

> [!NOTE]
> **Goal:** Tell your agent a fact in one session, and see a new session answer with it.
> **Prereqs:** AgentM installed with the [Setup guide](Setup-Guide), and Claude Code or Antigravity signed in.

You'll see a new session answer with a fact you told the session before it. Without M, every session starts knowing nothing of the last. The fact is one no agent could guess, so the answer can only come from memory.

## Steps

1. **Start a session.** Open a project folder and run `claude` for Claude Code, or start a new conversation in Antigravity.

2. **Tell it something it couldn't guess.** Type:

   ```text
   Save this with the agentmemory tool: our staging database is called heron-7, and we never run migrations on a Friday.
   ```

   The agent saves the fact as a note in your vault.

3. **Check the note is there.** In a terminal:

   ```bash
   grep -rl heron-7 ~/agentm-memory
   ```

   It prints the path of the note. If you chose another vault folder when you installed, search that folder instead.

4. **Start a new session.** End this one with `/exit` in Claude Code, or close the conversation in Antigravity. Then start a new one, as in step 1.

5. **Ask about it.** Type:

   ```text
   What is our staging database called, and when do we avoid migrations?
   ```

   The agent answers heron-7 and Friday, though nothing in this session told it either. Before your question reached the agent, M searched your vault, found the note, and handed it to the agent along with your question.

## If nothing comes back

- **The memory service answers.** `curl -s http://127.0.0.1:7821/health` replies with `"ok": true`. If you changed the port, use yours.
- **The memory tools are connected.** `claude mcp list` shows `agentmemory` as connected, and `agy mcp list` shows it as enabled. If it is missing, run the install command again.
- **Both sessions started after the install.** A session that was already open when you installed runs without M. Ask the question in a session you started after the note was saved.
- **The note is on disk.** If `grep` in step 3 printed nothing, the first session didn't save the fact. Ask it again, and keep the words "with the agentmemory tool".
- **Search finds the note.** `agentmd search heron-7` prints the note and the fact in it. This is the index the second session searches.
- **The question shares words with the note.** Search matches words, not meaning, because a release install has no embedding model yet. A question with none of the note's words, such as "Which server holds our test data?", brings nothing back. Use words the note has, like *staging database*.

## Related

- [Setup guide](Setup-Guide): install M and check it worked.
- [Recall](Recall): how M finds notes for each message.
- [Memory tools](Memory-MCP-Tools): the two tools your agent saves and searches with.
- [Compatibility](Compatibility): what each harness gets.
