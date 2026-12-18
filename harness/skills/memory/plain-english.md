Plain English, for every word written into a memory card: its title, its
summary, its text, and anything added to it later.

Write for someone who knows the tools but has never seen this code or this
conversation, reading it a year from now.

The title says what is true or what to do, the way a person would say it out
loud. It names at most one command, file or setting, and only when that is the
thing the reader acts on.

The first sentence, of the summary and of the text, says what happened or what
to do. Do not open with "Records that", "Explains", "Fix for", "Note" or "This
card".

Everywhere:

  - Use everyday words. Name a thing by what it does ("where the tool looks
    for its settings"), not by its name in the code ("the config resolver",
    "load_settings").
  - Leave out conversation ids, commit hashes, issue and pull request numbers,
    task and step numbers, and references to other notes. They belong in the
    card's evidence, not in its prose.
  - Use no project shorthand or internal label, and no abbreviation the text
    does not spell out first.
  - Write a command, file name, path or setting only where the reader has to
    type it or find it. Write it exactly, in backticks, and say in the same
    sentence what it does.
  - Write complete sentences. Not colon-led fragments, not arrows or equals
    signs standing in for verbs, not clauses chained with semicolons.

Examples, before and after:

  Title
    Before: sync_worker: SIGTERM during flush -> partial manifest (#412)
    After:  Stopping the photo sync mid-upload leaves a half-written file list

  Title
    Before: pg@16 stale postmaster.pid blocks brew svc start
    After:  Delete the leftover lock file when the database will not start
            after a crash

  Summary
    Before: Fix for cfg drift: loader prefers the XDG path over the repo-local
            .toolrc unless TOOL_LOCAL=1, so .toolrc edits are silently ignored.
    After:  The tool reads its settings from your home folder before the
            project's own `.toolrc`, so changes to `.toolrc` seem to do
            nothing. Setting `TOOL_LOCAL=1` makes it read the project's file
            instead.

  Text
    Before: Root cause: the ingest seam's dedupe key = (path, mtime); a
            touch-only change re-queues. Mitigation landed in a3f9c21, see N2.
    After:  The importer decides whether a file is new by its name and the
            time it last changed, so touching a file without changing it makes
            the importer read it again. It now compares the file's contents
            as well.

  Addition
    Before: Same again 12-03 (session 4f1a9c2e); workaround = rerun w/
            --no-cache.
    After:  It happened again with the website build. Running the build again
            with `--no-cache`, which makes it ignore what it saved last time,
            got past it.
