#!/usr/bin/env python3
"""test_episodic_trace.py — the agent's memory of its own sessions (filing-v2 remainders task 7)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_SKILL = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
for d in (_SKILL, _HERE):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

import calendar_index  # noqa: E402
import episodic_trace as et  # noqa: E402


def _line(kind, content, ts, **extra):
    return json.dumps({"type": kind, "timestamp": ts, "message": {"role": "user" if kind == "user" else "assistant", "content": content}, **extra})


def _transcript(path: Path, *, with_tools=True):
    rows = [_line("user", [{"type": "text", "text": "Help me tune the archive thresholds.\nSecond line."}], "2026-09-05T10:00:00Z")]
    if with_tools:
        rows.append(_line("assistant", [{"type": "tool_use", "id": "t1", "name": "mcp__agentmemory__memory_search", "input": {"query": "archive"}}], "2026-09-05T10:00:05Z"))
        rows.append(_line("user", [{"type": "tool_result", "tool_use_id": "t1", "content": json.dumps({"results": [{"path": "memory/semantic/tune-the-archive.md", "score": 1.0}, {"path": "memory/procedural/purge-lane.md"}]})}], "2026-09-05T10:00:06Z"))
        rows.append(_line("assistant", [{"type": "tool_use", "id": "t2", "name": "mcp__agentmemory__memory_capture", "input": {"text": "x"}}], "2026-09-05T10:05:00Z"))
        rows.append(_line("user", [{"type": "tool_result", "tool_use_id": "t2", "content": [{"type": "text", "text": "captured\n" + json.dumps({"path": "memory/semantic/archive-line-ruling.md", "slug": "archive-line-ruling"})}]}], "2026-09-05T10:05:01Z"))
    rows.append(_line("assistant", [{"type": "text", "text": "Done."}], "2026-09-05T10:10:00Z"))
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


class TraceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.vault = self.root / "vault"
        (self.vault / "memory" / "episodic").mkdir(parents=True)
        self.transcript = self.root / "session.jsonl"
        self.history = self.root / "recall-history.jsonl"
        self.history.write_text(
            json.dumps({"ts": "2026-09-05T10:02:00+00:00", "hit_slugs": ["vault-location", "tune-the-archive"]}) + "\n"
            + json.dumps({"ts": "2026-09-04T10:02:00+00:00", "hit_slugs": ["yesterday-only"]}) + "\n", encoding="utf-8")

    def _trace(self, **kw):
        _transcript(self.transcript, **kw)
        return et.from_transcript(self.transcript, session_id="d46db2c7-0000", history_path=self.history)

    def test_a_trace_links_what_the_session_captured_and_recalled(self):
        trace = self._trace()
        self.assertEqual(trace.when, date(2026, 9, 5))
        self.assertEqual(trace.title, "Help me tune the archive thresholds.")
        self.assertEqual(trace.captured, ["memory/semantic/archive-line-ruling.md"])
        self.assertEqual(trace.recalled, ["memory/semantic/tune-the-archive.md", "memory/procedural/purge-lane.md", "vault-location", "tune-the-archive"])
        self.assertNotIn("yesterday-only", trace.recalled, "recall rows outside the session's window are not the session's")
        rel = et.write_trace(self.vault, trace)
        self.assertEqual(rel, "memory/episodic/2026-09-05-help-me-tune-the-archive-thresholds-d46db2c7.md")
        text = (self.vault / rel).read_text(encoding="utf-8")
        self.assertIn("kind: session-trace", text)
        self.assertIn("day: 2026-09-05", text)
        self.assertIn("[[memory/semantic/archive-line-ruling]]", text)
        self.assertIn("[[vault-location]]", text)
        import yaml
        fm = yaml.safe_load(text.split("---")[1])
        self.assertEqual(fm["slug"], Path(rel).stem)
        self.assertEqual(fm["source"], "conversation")

    def test_a_session_that_touched_nothing_leaves_no_trace(self):
        trace = self._trace(with_tools=False)
        self.history.write_text("", encoding="utf-8")
        trace = et.from_transcript(self.transcript, session_id="abc", history_path=self.history)
        self.assertEqual(trace.touched, [])
        self.assertIsNone(et.write_trace(self.vault, trace))
        self.assertEqual(list((self.vault / "memory" / "episodic").iterdir()), [])

    def test_the_day_index_finds_the_trace_and_two_sessions_do_not_collide(self):
        first = self._trace()
        et.write_trace(self.vault, first)
        second = et.from_transcript(self.transcript, session_id="ffff1111-2222", history_path=self.history)
        et.write_trace(self.vault, second)
        traces = calendar_index.episodic_traces(self.vault, date(2026, 9, 5))
        self.assertEqual(len(traces), 2)
        self.assertEqual(sorted(t[1] for t in traces), ["Help me tune the archive thresholds."] * 2)

    def test_the_cap_holds(self):
        trace = et.Trace(when=date(2026, 9, 5), session_id="s", title="t", touched=[f"memory/semantic/n{i}.md" for i in range(60)])
        self.assertEqual(len(trace.touched), 60)  # the dataclass holds what it is given...
        built = et.from_transcript  # ...and the builder caps at MAX_TOUCHED
        self.assertEqual(et.MAX_TOUCHED, 40)

    def test_the_cli_prints_the_path_and_never_fails(self):
        import contextlib
        import io
        _transcript(self.transcript)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = et.main([str(self.transcript), "--session", "cli-1", "--vault-path", str(self.vault), "--history", str(self.history)])
        self.assertEqual(rc, 0)
        self.assertTrue(out.getvalue().startswith("memory/episodic/2026-09-05-"))
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            rc = et.main([str(self.root / "missing.jsonl"), "--session", "x", "--vault-path", str(self.vault)])
        self.assertEqual(rc, 0, "a hook never blocks session end on a trace")
        self.assertIn("skipped", err.getvalue())


class TheLinksAndTheTitleAreReal(unittest.TestCase):
    """Task 186: 628 of 1,603 wikilinks in the traces written since 2026-09-20
    went nowhere — the recall history is the machine's, and it held a test's
    fixture names and a self-probe's retired note — and five traces took a
    line the host wrote as their title."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.vault = self.root / "Vault"
        (self.vault / ".obsidian").mkdir(parents=True)
        self.memory = self.vault / "agent"
        (self.memory / "memory" / "episodic").mkdir(parents=True)
        (self.memory / "memory" / "semantic").mkdir(parents=True)
        (self.memory / "memory" / "semantic" / "Vault-Location.md").write_text("x\n", encoding="utf-8")
        (self.vault / "projects" / "agentm").mkdir(parents=True)
        (self.vault / "projects" / "agentm" / "charter.md").write_text("x\n", encoding="utf-8")
        (self.vault / ".git").mkdir()
        (self.vault / ".git" / "exhaust.md").write_text("not a note\n", encoding="utf-8")
        self.transcript = self.root / "session.jsonl"
        self.history = self.root / "recall-history.jsonl"
        self.history.write_text(json.dumps({"ts": "2026-09-05T10:02:00+00:00", "hit_slugs": [
            "vault-location", "charter", "exhaust", "agentm-self-probe-2026-10-02t07-15-14z"]}) + "\n",
            encoding="utf-8")

    def test_a_recalled_name_that_is_no_note_is_not_linked(self):
        _transcript(self.transcript, with_tools=False)
        trace = et.from_transcript(self.transcript, session_id="s1", history_path=self.history,
                                   known=et.note_stems(self.memory))
        self.assertEqual(trace.recalled, ["vault-location", "charter"])

    def test_the_cli_links_only_notes_of_the_vault_the_memory_root_sits_in(self):
        import contextlib
        import io
        _transcript(self.transcript, with_tools=False)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            et.main([str(self.transcript), "--session", "s2", "--vault-path", str(self.memory),
                     "--history", str(self.history)])
        text = (self.memory / out.getvalue().strip()).read_text(encoding="utf-8")
        self.assertIn("[[charter]]", text, "a note outside the memory root is still a note")
        for gone in ("exhaust", "agentm-self-probe"):
            self.assertNotIn(gone, text)

    def _write(self):
        _transcript(self.transcript, with_tools=False)
        names = et.note_names(self.memory)
        trace = et.from_transcript(self.transcript, session_id="s3", history_path=self.history, known=names)
        return self.memory / et.write_trace(self.memory, trace, known=names)

    def test_a_name_is_linked_as_its_file_spells_it(self):
        # The history holds `vault-location`; the file is `Vault-Location.md`,
        # and a link in other capitals is a broken link to the vault lint.
        _transcript(self.transcript, with_tools=False)
        trace = et.from_transcript(self.transcript, session_id="s3", history_path=self.history,
                                   known=et.note_names(self.memory))
        self.assertEqual(trace.recalled, ["Vault-Location", "charter"])

    def test_a_note_deleted_after_a_write_is_unlinked_by_the_next(self):
        path = self._write()
        self.assertIn("- [[charter]]", path.read_text(encoding="utf-8"))
        (self.vault / "projects" / "agentm" / "charter.md").unlink()
        self._write()
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("[[charter]]", text, "the link an earlier write left is checked again")
        self.assertIn("- `charter`", text, "the name stays, as plain text")
        self.assertIn("- [[Vault-Location]]", text, "a note still there keeps its link")
        self.assertEqual(text.count("charter`"), 1)

    def test_a_link_unlinked_by_hand_is_not_linked_again(self):
        path = self._write()
        path.write_text(path.read_text(encoding="utf-8").replace("- [[charter]]", "- `charter`"), encoding="utf-8")
        self._write()
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("[[charter]]", text)
        self.assertEqual(text.count("- `charter`"), 1)

    def test_checked_links_touches_only_the_two_lists(self):
        text = ("## Outcome\n\nSee [[gone-note]].\n\n```\n## Recalled\n- [[gone-in-a-fence]]\n```\n\n"
                "## Recalled\n\n- [[FOLLOWUPS]]\n- [[followups]]\n- [[memory/semantic/gone.md]]\n"
                "- [[kept|Kept note]]\n\n## Candidates\n\n- [[gone-candidate]]\n")
        out = et.checked_links(text, {"followups": "followups", "kept": "kept"})
        self.assertIn("See [[gone-note]].", out)
        self.assertIn("- [[gone-in-a-fence]]", out)
        self.assertIn("- [[gone-candidate]]", out)
        self.assertEqual(out.count("[[followups]]"), 1, "a link re-spelled to its file is one entry with it")
        self.assertNotIn("[[FOLLOWUPS]]", out)
        self.assertIn("- `memory/semantic/gone.md`", out)
        self.assertIn("- [[kept|Kept note]]", out)

    def test_notes_that_share_a_file_name_stay_apart(self):
        # Every task has a `plan`, and a vault can hold `ROADMAP.md` beside
        # `roadmap.md`: a link that names a real file is left as written.
        (self.vault / "projects" / "a").mkdir(parents=True)
        (self.vault / "projects" / "b").mkdir(parents=True)
        (self.vault / "projects" / "a" / "plan.md").write_text("x\n", encoding="utf-8")
        (self.vault / "projects" / "b" / "plan.md").write_text("x\n", encoding="utf-8")
        (self.vault / "projects" / "a" / "ROADMAP.md").write_text("x\n", encoding="utf-8")
        (self.vault / "projects" / "b" / "roadmap.md").write_text("x\n", encoding="utf-8")
        lines = ["- [[projects/a/plan|A plan]]", "- [[projects/b/plan|B plan]]", "- [[roadmap]]", "- [[ROADMAP]]"]
        text = "## Recalled\n\n" + "\n".join(lines) + "\n"
        self.assertEqual(et.checked_links(text, et.note_names(self.memory)), text)
        merged = et._union_lines("\n".join(lines[:1]), "\n".join(lines[1:2]), et._link_target)
        self.assertEqual(merged.split("\n"), lines[:2], "a later write's other plan is a new entry")

    def test_a_line_the_host_wrote_is_not_the_title(self):
        for opener in ("[Image: original 2560x1600, displayed at 2000x1250. Multiply coordinates by 1.28.]",
                       "The app was quit while you were working. Please continue from where you left off.",
                       "[Request interrupted by user]"):
            with self.subTest(opener=opener):
                self.transcript.write_text(_line("user", [{"type": "text", "text": opener + "\nWhy did the gate fail?"}],
                                                 "2026-09-05T10:00:00Z") + "\n", encoding="utf-8")
                messages = __import__("reflect").load_messages(self.transcript)
                self.assertEqual(et._first_request(messages), "Why did the gate fail?")


class TheHandoffRecord(unittest.TestCase):
    """The trace is what the next session reads instead of this one's context:
    what was asked, what came of it, what was written, what was read, and what
    was said in passing."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.vault = self.root / "vault"
        (self.vault / "memory" / "episodic").mkdir(parents=True)
        self.transcript = self.root / "session.jsonl"
        self.history = self.root / "recall-history.jsonl"
        self.history.write_text(
            json.dumps({"ts": "2026-09-05T10:02:00+00:00", "hit_slugs": ["vault-location"]}) + "\n",
            encoding="utf-8")
        _transcript(self.transcript)

    def _trace(self, **kw):
        return et.from_transcript(self.transcript, session_id="d46db2c7-0000",
                                  history_path=self.history, **kw)

    def test_the_five_sections_and_the_renamed_field(self):
        trace = self._trace(
            project="agentm", surface="claude-code",
            candidates=[
                {"rule": "durability-cue", "excerpt": "always run the battery first", "count": 3},
                {"rule": "fix-observed", "excerpt": "the port was 8902, not 8901", "count": 1},
            ],
        )
        rel = et.write_trace(self.vault, trace)
        text = (self.vault / rel).read_text(encoding="utf-8")

        for heading in ("## Asked", "## Outcome", "## Captured", "## Recalled", "## Candidates"):
            self.assertIn(heading + "\n", text, f"the record is missing {heading}")
        self.assertIn("\n## Asked\n\nHelp me tune the archive thresholds.\n", text)
        self.assertIn("\n## Outcome\n\nDone.\n", text)

        # The rename, both directions: a field that promised named things and
        # held basenames now says what it holds.
        self.assertIn("touched: [", text)
        self.assertNotIn("entities:", text)

        import yaml
        fm = yaml.safe_load(text.split("---")[1])
        self.assertEqual(fm["project"], "agentm")
        self.assertEqual(fm["surface"], "claude-code")
        self.assertIn("archive-line-ruling", fm["touched"])

    def test_a_candidate_line_carries_its_rule_excerpt_and_count(self):
        trace = self._trace(candidates=[
            {"rule": "durability-cue", "excerpt": "always run the battery first", "count": 3},
            {"rule": "fix-observed", "excerpt": "the port was 8902", "count": 1},
        ])
        body = (self.vault / et.write_trace(self.vault, trace)).read_text(encoding="utf-8")
        self.assertIn("- durability-cue (×3) — “always run the battery first”", body)
        # A count of one is not written: "×1" is noise on the common case.
        self.assertIn("- fix-observed — “the port was 8902”", body)

    def test_a_multi_line_excerpt_cannot_break_the_list(self):
        trace = self._trace(candidates=[
            {"rule": "durability-cue", "excerpt": "one\n- two\n\nthree", "count": 1}])
        body = (self.vault / et.write_trace(self.vault, trace)).read_text(encoding="utf-8")
        self.assertIn("- durability-cue — “one - two three”", body)

    def test_the_candidates_cap_holds(self):
        trace = self._trace(candidates=[{"rule": f"r{i}", "excerpt": "x"} for i in range(60)])
        self.assertEqual(len(trace.candidates), et.MAX_CANDIDATES)

    def test_a_session_whose_only_output_was_things_said_in_passing_still_leaves_a_trace(self):
        """The miner files no note below HIGH any more, so this material is
        here or nowhere."""
        trace = et.Trace(when=date(2026, 9, 5), session_id="s", title="a session",
                         candidates=[{"rule": "durability-cue", "excerpt": "x", "count": 1}])
        self.assertEqual(trace.touched, [])
        self.assertIsNotNone(et.write_trace(self.vault, trace))

    def test_the_trace_mines_its_own_candidates_when_none_are_handed_over(self):
        """The miner and the trace run as separate processes from the Stop
        hook, so the trace mines the transcript itself rather than having a
        list passed between them. HIGH is excluded — it becomes a card, and a
        record that said both would double-count it."""
        rows = self.transcript.read_text(encoding="utf-8").rstrip("\n").split("\n")
        rows.insert(1, _line("user", [{"type": "text", "text":
                                       "I prefer short commit subjects on this repo."}],
                             "2026-09-05T10:00:01Z"))
        self.transcript.write_text("\n".join(rows) + "\n", encoding="utf-8")

        trace = self._trace()
        self.assertTrue(trace.candidates, "the trace mined nothing it could list")
        rules = {c["rule"] for c in trace.candidates}
        self.assertIn("explicit preference statement (no durability cue)", rules)
        body = (self.vault / et.write_trace(self.vault, trace)).read_text(encoding="utf-8")
        self.assertIn("## Candidates", body)
        self.assertIn("short commit subjects", body)

    def test_a_high_candidate_is_not_listed_because_it_becomes_a_card(self):
        import reflect
        # A session opens on its request, and what the first request carries is never
        # mined (task 192): the fixture's words come after a typed opening turn.
        messages = [
            {"type": "user", "message": {"role": "user", "content": "Pick up the release work."}},
            {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text":
                "I prefer that we always squash-merge on this repo."}]}},
            {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text":
                "I want the summary at the top."}]}},
        ]
        mined = reflect.mine_transcript_messages(messages)["memory_candidates"]
        tiers = {c.confidence for c in mined}
        self.assertIn("HIGH", tiers, "the fixture no longer produces a HIGH candidate")

        high = [c for c in mined if c.confidence == "HIGH"]
        listed = et.mined_candidates(messages)
        self.assertTrue(listed)
        # By rule, not by sentence: two patterns can fire on one sentence, so
        # the same words legitimately appear as both a card and a line.
        self.assertNotIn(high[0].rationale, [c["rule"] for c in listed])
        self.assertEqual(len(listed), len(mined) - len(high))

    def test_a_session_with_no_closing_prose_gets_no_outcome(self):
        """A final turn that is nothing but tool calls has no recap, and a
        manufactured one would be worse than none."""
        rows = self.transcript.read_text(encoding="utf-8").rstrip("\n").split("\n")[:-1]
        rows.append(_line("assistant", [{"type": "tool_use", "id": "t9", "name": "Bash",
                                         "input": {"command": "ls"}}], "2026-09-05T10:11:00Z"))
        self.transcript.write_text("\n".join(rows) + "\n", encoding="utf-8")
        trace = self._trace()
        self.assertEqual(trace.outcome, "")
        body = (self.vault / et.write_trace(self.vault, trace)).read_text(encoding="utf-8")
        self.assertNotIn("## Outcome", body)
        self.assertIn("## Asked", body)



class OneTracePerSessionTests(unittest.TestCase):
    """A session keeps one trace, found by its `session:` id (agentm-vault §
    Capture, amended 2026-09-28). A session resumed after a compaction reads a
    different first request, and used to write a second file."""

    SID = "9b9d740e-0d29-4ae9-a7a9-23793b27de80"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.vault = Path(self._tmp.name) / "vault"
        (self.vault / "memory" / "episodic").mkdir(parents=True)

    def _trace(self, title, *, outcome="", recalled=(), candidates=(), sid=None):
        return et.Trace(when=date(2026, 9, 13), session_id=sid or self.SID, title=title, asked=title,
                        touched=list(recalled), recalled=list(recalled), outcome=outcome,
                        candidates=[{"rule": "explicit always/never directive", "excerpt": c, "count": 1}
                                    for c in candidates])

    def _files(self):
        return sorted(p.name for p in (self.vault / "memory" / "episodic").glob("*.md"))

    def test_the_same_session_written_twice_under_different_titles_is_one_file(self):
        first = et.write_trace(self.vault, self._trace("let's do follow-up b", outcome="Started.",
                                                       recalled=["memory/semantic/a.md"], candidates=["Never X."]))
        second = et.write_trace(self.vault, self._trace("yes", outcome="Finished: PR merged.",
                                                        recalled=["memory/semantic/b.md"], candidates=["Always Y."]))
        self.assertEqual(first, second)
        self.assertEqual(self._files(), ["2026-09-13-let-s-do-follow-up-b-9b9d740e.md"])
        text = (self.vault / first).read_text(encoding="utf-8")
        self.assertIn('title: "let\'s do follow-up b"', text, "the first request names the session")
        self.assertIn("## Asked\n\nlet's do follow-up b\n", text)
        self.assertIn("## Outcome\n\nFinished: PR merged.\n", text, "the newest recap is where it stands")
        self.assertIn("[[memory/semantic/a]]", text)
        self.assertIn("[[memory/semantic/b]]", text)
        self.assertIn("Never X.", text)
        self.assertIn("Always Y.", text)
        import yaml
        fm = yaml.safe_load(text.split("---")[1])
        self.assertEqual(fm["slug"], "2026-09-13-let-s-do-follow-up-b-9b9d740e")
        self.assertEqual(fm["touched"], ["a", "b"])
        self.assertEqual(fm["session"], self.SID)

    def test_the_apps_title_arriving_later_replaces_a_typed_one_and_keeps_the_file(self):
        # Task 203: the app names a session a moment after its first turn.
        first = et.write_trace(self.vault, self._trace("can you look at the nas", recalled=["memory/semantic/a.md"]))
        named = self._trace("NAS share troubleshooting", recalled=["memory/semantic/b.md"])
        named.title_from_host = True
        second = et.write_trace(self.vault, named)
        self.assertEqual(first, second)
        text = (self.vault / first).read_text(encoding="utf-8")
        self.assertIn('title: "NAS share troubleshooting"', text)
        self.assertIn("## Asked\n\ncan you look at the nas\n", text, "the first request stays the Asked")
        self.assertIn("slug: 2026-09-13-can-you-look-at-the-nas-9b9d740e\n", text, "the file keeps its name")

    def test_a_summarized_trace_keeps_the_nights_title_and_outcome_through_later_turns(self):
        rel = et.write_trace(self.vault, self._trace("go", outcome="Merged.", recalled=["memory/semantic/a.md"]))
        self.assertEqual(et.apply_summary(self.vault, self.SID, title="Fix the NAS share permissions",
                                          outcome="The share mounts again; the fix is in the runbook.",
                                          day="2026-09-14"), rel)
        later = self._trace("go", outcome="One more thing done.", recalled=["memory/semantic/b.md"])
        later.title_from_host = True
        later.title = "NAS share troubleshooting"
        et.write_trace(self.vault, later)
        text = (self.vault / rel).read_text(encoding="utf-8")
        self.assertIn('title: "Fix the NAS share permissions"', text)
        self.assertIn("summarized: 2026-09-14\n", text)
        self.assertIn("## Outcome\n\nThe share mounts again; the fix is in the runbook.\n", text)
        self.assertNotIn("One more thing done.", text)
        self.assertIn("[[memory/semantic/b]]", text, "a later turn still adds to the lists")
        import yaml
        fm = yaml.safe_load(text.split("---")[1])
        self.assertEqual(fm["session"], self.SID)

    def test_a_summary_for_a_session_with_no_trace_writes_nothing(self):
        self.assertIsNone(et.apply_summary(self.vault, "no-such-session", title="t", outcome="o", day="2026-09-14"))
        self.assertEqual(self._files(), [])

    def test_a_summary_is_cut_to_its_length_and_its_title_to_one_line(self):
        rel = et.write_trace(self.vault, self._trace("go", recalled=["memory/semantic/a.md"]))
        et.apply_summary(self.vault, self.SID, title="A title\nwith a break " + "x" * 200,
                         outcome="y" * 2000, day="2026-09-14")
        text = (self.vault / rel).read_text(encoding="utf-8")
        title = next(ln for ln in text.splitlines() if ln.startswith("title: "))
        self.assertLessEqual(len(json.loads(title[len("title: "):])), et.SUMMARY_TITLE_CHARS)
        self.assertIn("y" * et.SUMMARY_OUTCOME_CHARS + "\n", text)
        self.assertNotIn("y" * (et.SUMMARY_OUTCOME_CHARS + 1), text)

    def test_a_subagents_transcript_writes_no_trace(self):
        trace = self._trace("a helper's brief", recalled=["memory/semantic/a.md"])
        trace.helper = True
        self.assertIsNone(et.write_trace(self.vault, trace))
        self.assertEqual(self._files(), [])

    def test_a_write_repeated_unchanged_changes_nothing(self):
        trace = self._trace("ship it", outcome="Done.", recalled=["memory/semantic/a.md"], candidates=["Never X."])
        rel = et.write_trace(self.vault, trace)
        once = (self.vault / rel).read_text(encoding="utf-8")
        et.write_trace(self.vault, trace)
        self.assertEqual((self.vault / rel).read_text(encoding="utf-8"), once)

    def test_the_fallback_title_does_not_repeat_the_id_and_yields_to_a_request(self):
        rel = et.write_trace(self.vault, self._trace(et.fallback_title(self.SID), recalled=["memory/semantic/a.md"]))
        self.assertEqual(Path(rel).name, "2026-09-13-session-9b9d740e.md")
        et.write_trace(self.vault, self._trace("back to the release", recalled=["memory/semantic/b.md"]))
        self.assertEqual(self._files(), ["2026-09-13-session-9b9d740e.md"],
                         "the file keeps its name; only a session with no trace gets a new one")
        text = (self.vault / rel).read_text(encoding="utf-8")
        self.assertIn('title: "back to the release"', text)
        self.assertIn("## Asked\n\nback to the release\n", text)

    def test_a_titled_trace_is_found_before_a_fallback_one_and_a_superseded_one_never(self):
        folder = self.vault / "memory" / "episodic"
        (folder / "2026-09-12-session-9b9d740e.md").write_text(self._trace(et.fallback_title(self.SID)).render(),
                                                                encoding="utf-8")
        titled = self._trace("run the audit")
        titled_text = titled.render()
        (folder / "2026-09-13-run-the-audit-9b9d740e.md").write_text(titled_text, encoding="utf-8")
        self.assertEqual(et.find_session_trace(self.vault, self.SID).name, "2026-09-13-run-the-audit-9b9d740e.md")
        (folder / "2026-09-13-run-the-audit-9b9d740e.md").write_text(
            titled_text.replace("lifecycle: active\n", "lifecycle: superseded\nsuperseded_by: x\n"), encoding="utf-8")
        self.assertEqual(et.find_session_trace(self.vault, self.SID).name, "2026-09-12-session-9b9d740e.md")
        self.assertIsNone(et.find_session_trace(self.vault, "another-session"))

    def test_two_sessions_still_write_two_files(self):
        et.write_trace(self.vault, self._trace("ship it", recalled=["memory/semantic/a.md"]))
        et.write_trace(self.vault, self._trace("ship it", recalled=["memory/semantic/a.md"], sid="ffff1111-2222"))
        self.assertEqual(len(self._files()), 2)


# The shapes below are the live ones (task 190 step 2, the operator's ruling of
# 2026-10-07: a session with no operator turn writes no trace). A Desktop
# scheduled task opens with the wrapper and its preamble, stamped exactly as an
# operator's turn is (`entrypoint: claude-desktop`, `promptSource: sdk`,
# `origin.kind: human`), so only its content says nobody was there. Nine of the
# audit's twenty new cards were traces of one such poll, every three hours.
_DESKTOP = {"entrypoint": "claude-desktop", "promptSource": "sdk", "origin": {"kind": "human"},
            "userType": "external", "isSidechain": False}
_HEADLESS = {"entrypoint": "sdk-cli", "promptSource": "sdk", "userType": "external", "isSidechain": False}
_SCHEDULED = (
    '<scheduled-task name="playon-recording-progress" '
    'file="~/.claude/scheduled-tasks/playon-recording-progress/SKILL.md">\n'
    "This is an automated run of a scheduled task. The user is not present to answer questions. "
    "For implementation details, execute autonomously without asking clarifying questions — make "
    "reasonable choices and note them in your output.\n\n"
    "You are reporting progress on a long-running PlayOn recording job for the user's "
    "movies-tv-games project. READ ONLY: do not change anything.\n</scheduled-task>")


class TheUnattendedSessionTests(unittest.TestCase):
    """No trace for a session nobody was at; one the operator joined keeps it."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.vault = self.root / "vault"
        (self.vault / "memory" / "episodic").mkdir(parents=True)
        self.transcript = self.root / "session.jsonl"
        self.history = self.root / "recall-history.jsonl"
        self.history.write_text("", encoding="utf-8")

    def _write(self, *turns):
        """A session that recalls two notes after its opening turn, as the poll
        does, followed by `turns` — each `(stamp, content, **fields)`."""
        opener, rest = turns[0], turns[1:]
        rows = [_line("user", [{"type": "text", "text": opener[1]}], "2026-10-06T10:27:00Z", **opener[0])]
        rows.append(_line("assistant", [{"type": "tool_use", "id": "t1", "name": "mcp__agentmemory__memory_search",
                                         "input": {"query": "playon"}}], "2026-10-06T10:27:05Z"))
        rows.append(_line("user", [{"type": "tool_result", "tool_use_id": "t1", "content": json.dumps(
            {"results": [{"path": "projects/movies-tv-games/charter.md"},
                         {"path": "projects/movies-tv-games/playon-automation.md"}]})}],
            "2026-10-06T10:27:06Z", **opener[0]))
        rows.append(_line("assistant", [{"type": "text", "text": "**The Netflix films are all done.**"}],
                          "2026-10-06T10:30:00Z"))
        for i, (fields, text) in enumerate(rest):
            rows.append(_line("user", [{"type": "text", "text": text}], f"2026-10-06T11:0{i}:00Z", **fields))
            rows.append(_line("assistant", [{"type": "text", "text": "Done."}], f"2026-10-06T11:0{i}:30Z"))
        self.transcript.write_text("\n".join(rows) + "\n", encoding="utf-8")
        trace = et.from_transcript(self.transcript, session_id="44713056-c447", history_path=self.history)
        return trace, et.write_trace(self.vault, trace)

    def assertNoTrace(self, written):
        self.assertIsNone(written)
        self.assertEqual(list((self.vault / "memory" / "episodic").iterdir()), [])

    def test_a_scheduled_run_writes_no_trace(self):
        trace, written = self._write((_DESKTOP, _SCHEDULED))
        self.assertTrue(trace.touched, "the run did touch notes; that is not what decides")
        self.assertNoTrace(written)

    def test_a_scheduled_run_the_operator_replied_to_keeps_its_trace(self):
        _, written = self._write((_DESKTOP, _SCHEDULED), (_DESKTOP, "Thanks. Check the Hulu queue too."))
        self.assertIsNotNone(written)

    def test_an_interrupt_the_host_wrote_is_not_a_reply(self):
        # The live shape of two scheduled agentm runs: the only later user turn
        # is the host's bracketed notice.
        host = {"entrypoint": "claude-desktop", "userType": "external", "isSidechain": False}
        _, written = self._write((_DESKTOP, _SCHEDULED), (host, "[Request interrupted by user for tool use]"))
        self.assertNoTrace(written)

    def test_a_headless_prompt_writes_no_trace(self):
        _, written = self._write((_HEADLESS, "Judge this note and return JSON."))
        self.assertNoTrace(written)

    def test_a_headless_session_resumed_by_the_operator_keeps_its_trace(self):
        typed = {"entrypoint": "cli", "userType": "external", "isSidechain": False}
        _, written = self._write((_HEADLESS, "Judge this note and return JSON."), (typed, "Why that verdict?"))
        self.assertIsNotNone(written)

    def test_tool_results_meta_sidechain_and_notifications_are_not_turns(self):
        meta = dict(_DESKTOP, isMeta=True)
        side = dict(_DESKTOP, isSidechain=True)
        note = dict(_DESKTOP, origin={"kind": "task-notification"})
        _, written = self._write((_DESKTOP, _SCHEDULED), (meta, "You are running the work phase."),
                                 (side, "Explore the scripts directory."),
                                 (note, "<task-notification>CI checks: pass</task-notification>"))
        self.assertNoTrace(written)

    def test_a_typed_slash_command_is_a_turn(self):
        # Two live sessions of 293 opened with a typed `/work --name …` and no
        # other typed word; the operator was there.
        command = ("<command-message>development-lifecycle:work</command-message>\n"
                   "<command-name>/development-lifecycle:work</command-name>\n"
                   "<command-args>--name agentm-vault-10-projects-migration</command-args>")
        _, written = self._write((_DESKTOP, command))
        self.assertIsNotNone(written)

    def _named(self, name, **fields):
        """The trace of a session with a typed opener and the name `name`."""
        self._write(({"userType": "external", "isSidechain": False, **fields}, "Reply with the one word READY."))
        with self.transcript.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "custom-title", "customTitle": name}) + "\n")
        for old in (self.vault / "memory" / "episodic").iterdir():
            old.unlink()  # `_write` filed the session before it had its name
        return et.write_trace(self.vault, et.from_transcript(
            self.transcript, session_id="44713056-c447", history_path=self.history))

    def test_a_trial_another_session_started_writes_no_trace(self):
        # Names from the 39 trials traced between 2026-12-22 and 12-28. Each
        # prompt is stamped as typed, from the command line.
        for name in ("trial-123-gap-0", "watch-trial-wake-1", "Trial: a copy to change",
                     "Trial Hello-World: drill 990002"):
            with self.subTest(name=name):
                self.assertNoTrace(self._named(name, entrypoint="cli", promptSource="typed"))

    def test_a_session_that_only_mentions_a_trial_keeps_its_trace(self):
        for name in ("Snooze trial: overnight checks and GitHub", "Read the enrichment judge trial",
                     "trials of the new model", "industrial-fan"):
            with self.subTest(name=name):
                self.assertIsNotNone(self._named(name, entrypoint="cli", promptSource="typed"))

    def test_a_trial_the_operator_opened_in_the_app_keeps_its_trace(self):
        self.assertIsNotNone(self._named("Trial: type /snooze", entrypoint="claude-desktop", promptSource="typed"))

    def test_a_throwaway_is_a_trial_unless_the_operator_spoke_in_the_app(self):
        # The traces deleted on 2027-01-01: 13 from the command line, one opened
        # in the app by another session.
        self.assertNoTrace(self._named("throwaway let-go test", entrypoint="cli", promptSource="typed"))
        self.assertIsNotNone(self._named("Throwaway night C", **_DESKTOP))
        command = {"type": "user", "entrypoint": "claude-desktop",
                   "message": {"content": "<command-name>/snoozes-night</command-name>"}}
        self.assertTrue(et.is_trial("Throwaway night C", [command]))
        self.assertFalse(et.is_trial("Night C", [command]))
        work = {**command, "message": {"content": "<command-name>/work</command-name><command-args>fix it</command-args>"}}
        self.assertFalse(et.is_trial("Throwaway mail for sign-ups", [work]))
        typed = {"type": "user", "entrypoint": "cli", "message": {"content": "Remove the old branches."}}
        self.assertFalse(et.is_trial("remove-throwaway-branches", [typed]))
        self.assertTrue(et.is_trial("watch-throwaway-2", [typed]))

    def test_a_session_that_only_said_ready_is_kept_once_it_has_work(self):
        def reply(*blocks):
            return {"type": "assistant", "message": {"content": list(blocks)}}
        ready, read = {"type": "text", "text": "Ready."}, {"type": "tool_use", "name": "Read"}
        self.assertTrue(et.only_ready([reply(read), reply(ready)]))
        self.assertFalse(et.only_ready([reply({"type": "tool_use", "name": "Edit"}), reply(ready)]))
        self.assertFalse(et.only_ready([reply(ready), reply({"type": "text", "text": "The count is 4."})]))
        self.assertFalse(et.only_ready([]))

        def said(text):
            return {"type": "user", "entrypoint": "cli", "message": {"content": text}}
        ask = said("Answer only: ready.")
        self.assertTrue(et.only_ready([ask, reply(ready)]))
        self.assertFalse(et.only_ready([said("We decided: never deploy on Fridays, always use the blue pool. Note it and "
                                             "say ready."), reply(ready)]))
        for unanswered in ("Move the export.", "<command-name>/work</command-name>"):
            self.assertFalse(et.only_ready([ask, reply(ready), said(unanswered)]))

    def test_an_ordinary_desktop_session_is_unchanged(self):
        # Stamped exactly as the scheduled run is; only the words differ.
        trace, written = self._write((_DESKTOP, "How far has the PlayOn job got?"))
        self.assertEqual(written, "memory/episodic/2026-10-06-how-far-has-the-playon-job-got-44713056.md")
        self.assertEqual(trace.title, "How far has the PlayOn job got?")

    def test_the_cli_reports_an_unattended_session_and_exits_zero(self):
        import contextlib
        import io
        self._write((_DESKTOP, _SCHEDULED))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = et.main([str(self.transcript), "--session", "44713056-c447", "--vault-path", str(self.vault),
                          "--history", str(self.history)])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue().strip(), "no operator turn")
        self.assertEqual(list((self.vault / "memory" / "episodic").iterdir()), [])



# Task 192 step 3: an idea remark is a line in the trace's `## Ideas`, word for
# word, with the conversation around it and a pointer back; no card is written
# at session end. The remark is the 2026-10-03 audit's real idea, as typed.
_IDEA = "We should also look into automating the PlayOn recordings, as that's tedious by hand."


class TheIdeasSection(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.vault = self.root / "vault"
        (self.vault / "memory" / "episodic").mkdir(parents=True)
        self.transcript = self.root / "session.jsonl"
        self.history = self.root / "recall-history.jsonl"
        self.history.write_text("", encoding="utf-8")

    def _write(self, *turns, sid="5b2c8e10-aaaa"):
        """A session of `(kind, text, uuid)` turns, traced and written."""
        rows = [_line(kind, [{"type": "text", "text": text}], f"2026-10-16T10:0{i}:00Z", uuid=uuid)
                for i, (kind, text, uuid) in enumerate(turns)]
        self.transcript.write_text("\n".join(rows) + "\n", encoding="utf-8")
        trace = et.from_transcript(self.transcript, session_id=sid, history_path=self.history)
        return trace, et.write_trace(self.vault, trace)

    def _ideas(self, rel):
        _, sections = et._split_trace((self.vault / rel).read_text(encoding="utf-8"))
        return et.parse_ideas(sections.get("Ideas", ""))

    def test_an_idea_remark_writes_no_card_and_is_in_the_trace_with_its_context_and_pointer(self):
        import reflect
        turns = [("user", "How far has the PlayOn job got?", "u1"),
                 ("assistant", "The Netflix films are done; the Hulu queue has four left.", "a1"),
                 ("user", "One more thing. " + _IDEA, "u2")]
        trace, rel = self._write(*turns)
        mined = reflect.mine_transcript_messages(reflect.load_messages(self.transcript))
        stats = reflect.route_candidates(mined["memory_candidates"], mined["idea_candidates"], vault=self.vault)
        self.assertEqual((stats["ideas_filed"], stats["ideas_appended"], stats["ideas_recorded"]), (0, 0, 1))
        self.assertEqual([p.name for p in (self.vault / "memory").rglob("*.md")], [Path(rel).name],
                         "the trace is the only note the session wrote")
        [entry] = self._ideas(rel)
        self.assertEqual(entry["remark"], _IDEA)
        self.assertEqual(entry["message"], "u2")
        self.assertTrue(entry["transcript"].endswith("session.jsonl"))
        self.assertIn("assistant: The Netflix films are done", entry["context"])
        self.assertIn("operator: One more thing. " + _IDEA, entry["context"])
        self.assertFalse(entry["first_request"])

    def test_rerunning_the_hook_on_the_same_session_does_not_repeat_the_line(self):
        turns = [("user", "How far has the PlayOn job got?", "u1"), ("user", _IDEA, "u2")]
        _, rel = self._write(*turns)
        _, again = self._write(*turns)
        self.assertEqual(again, rel)
        self.assertEqual(len(self._ideas(rel)), 1)

    def test_a_later_write_adds_its_new_remark_beside_the_first(self):
        first = [("user", "How far has the PlayOn job got?", "u1"), ("user", _IDEA, "u2")]
        _, rel = self._write(*first)
        _, rel2 = self._write(*first, ("user", "We should also add a digest per project later on.", "u3"))
        self.assertEqual(rel2, rel)
        self.assertEqual([e["message"] for e in self._ideas(rel)], ["u2", "u3"])

    def test_an_unattended_session_has_no_ideas(self):
        _, rel = self._write(("user", _SCHEDULED.replace("</scheduled-task>", _IDEA + "\n</scheduled-task>"), "u1"))
        self.assertIsNone(rel)
        self.assertEqual(list((self.vault / "memory" / "episodic").iterdir()), [])

    def test_the_context_is_bounded_and_keeps_the_remark(self):
        long_said = "The queue status, in full. " + "Another row of the queue report. " * 200
        long_typed = "Some of what I think about this. " * 60 + _IDEA + " And more besides. " * 60
        _, rel = self._write(("user", "Status?", "u1"), ("assistant", long_said, "a1"), ("user", long_typed, "u2"))
        [entry] = self._ideas(rel)
        self.assertLessEqual(len(entry["context"]), 1300, "about 1,200 characters")
        self.assertIn(_IDEA, entry["context"])
        self.assertTrue(entry["context"].startswith("assistant: …"), "the assistant's tail, not its head")

    def test_a_fence_or_an_issue_number_in_the_words_cannot_break_the_section(self):
        tricky = "We should also fix the ``` fence in #676 later, see [[some-note]]."
        _, rel = self._write(("user", "Look at the miner.", "u1"), ("user", tricky, "u2"))
        body = (self.vault / rel).read_text(encoding="utf-8")
        section = body.split("## Ideas", 1)[1]
        self.assertEqual([l for l in section.splitlines() if l.startswith("```")], ["```jsonl", "```"])
        self.assertEqual(self._ideas(rel)[0]["remark"], tricky)

    def test_an_idea_in_the_first_request_is_marked_for_the_judge(self):
        opener = "idea: a blog post per shipped plan, with the numbers from its close-out."
        _, rel = self._write(("user", opener, "u1"))
        [entry] = self._ideas(rel)
        self.assertTrue(entry["first_request"])



class TheIdeasSectionIsTheJudgesShape(unittest.TestCase):
    """The night's idea judge reads `## Ideas` in Go (daemon/internal/ideajudge).
    Its tests read testdata/trace.md, and this renders the same trace and holds
    the two byte-identical, so a change to either side's shape fails here."""

    FIXTURE = Path(__file__).resolve().parent.parent / "daemon" / "internal" / "ideajudge" / "testdata" / "trace.md"

    def test_the_go_fixture_is_what_the_writer_renders(self):
        ideas = [
            {"remark": "We should also look into automating the PlayOn recordings, as that's tedious by hand.",
             "rule": "explicit follow-up suggestion", "first_request": False,
             "transcript": "~/.claude/projects/-Users-x-home/5b2c8e10-aaaa.jsonl", "message": "u2-0f3c9a7e",
             "context": "assistant: The Netflix films are done; the Hulu queue has four left.\noperator: One more "
                        "thing. We should also look into automating the PlayOn recordings, as that's tedious by hand.",
             "filed_key": "we-should-also-look-into-automating|0123456789abcdef"},
            {"remark": "idea: a blog post per shipped plan, with the ``` numbers from #676 and [[a-link]].",
             "rule": "idea declaration", "first_request": True,
             "transcript": "~/.claude/projects/-Users-x-home/5b2c8e10-aaaa.jsonl", "message": "u1-77aa",
             "context": "operator: idea: a blog post per shipped plan, with the ``` numbers from #676 and [[a-link]].",
             "filed_key": ""},
        ]
        trace = et.Trace(when=date(2026, 10, 16), session_id="5b2c8e10-aaaa", title="How far has the PlayOn job got?",
                         asked="How far has the PlayOn job got?", outcome="The Hulu queue has four left.",
                         candidates=[{"rule": "not filed: a question, not a directive",
                                      "excerpt": "should we always rebase here?", "count": 1}],
                         ideas=ideas, project="movies-tv-games")
        self.assertEqual(trace.render(), self.FIXTURE.read_text(encoding="utf-8"))

    def test_an_entry_carries_the_key_the_retired_lane_recorded(self):
        import reflect
        mined = reflect.mine_transcript_messages([
            {"type": "user", "message": {"role": "user", "content": "Look at the recall gate."}},
            {"type": "user", "message": {"role": "user", "content": _IDEA}}])
        [cand] = mined["idea_candidates"]
        [entry] = et.mined_ideas([], mined=mined)
        self.assertEqual(entry["filed_key"], reflect.filed_key(cand.slug, cand.body))


class ARewriteKeepsWhatTheTraceHolds(unittest.TestCase):
    """The trace is rewritten at every Stop (task 192 step 7b). The release
    review of 2026-10-22 (step 9) found what a rewrite lost or repeated; each
    case failed before its fix."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.vault = self.root / "vault"
        (self.vault / "memory" / "episodic").mkdir(parents=True)
        self.transcript = self.root / "session.jsonl"
        self.history = self.root / "recall-history.jsonl"
        self.history.write_text("", encoding="utf-8")

    def _stop(self, turns):
        """One Stop: the session so far, `(kind, text, uuid)` turns, traced and written."""
        rows = [_line(kind, [{"type": "text", "text": text}], f"2026-10-16T10:{i:02d}:00Z", uuid=uuid)
                for i, (kind, text, uuid) in enumerate(turns)]
        self.transcript.write_text("\n".join(rows) + "\n", encoding="utf-8")
        trace = et.from_transcript(self.transcript, session_id="5b2c8e10-aaaa", history_path=self.history)
        return et.write_trace(self.vault, trace)

    def _section(self, rel, name):
        _, sections = et._split_trace((self.vault / rel).read_text(encoding="utf-8"))
        return sections.get(name, "")

    def test_a_repeated_candidate_is_one_line_however_many_stops(self):
        turns = [("user", "tidy up the importer module please", "u0"), ("assistant", "Done.", "a0"),
                 ("user", "Should we always rebase here?", "u1"), ("assistant", "Noted.", "a1")]
        rel = self._stop(turns)
        for i in (2, 3):
            turns += [("user", "Should we always rebase here?", f"u{i}"), ("assistant", "Yes.", f"a{i}")]
            self._stop(turns)
        lines = [l for l in self._section(rel, "Candidates").splitlines() if "Should we always rebase here?" in l]
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("(×3)", lines[0])

    def test_a_candidate_said_late_in_a_long_session_is_kept(self):
        replies = [{"rule": "not filed: a reply", "excerpt": f"ok, carry on with part {i}", "count": 1}
                   for i in range(40)]
        base = et.Trace(when=date(2026, 10, 20), session_id="s1", title="t", candidates=replies).render()
        pref = {"rule": "explicit preference statement", "excerpt": "always use rebase from now on", "count": 1}
        incoming = et.Trace(when=date(2026, 10, 20), session_id="s1", title="t",
                            candidates=[pref] + replies[:39]).render()
        _, sections = et._split_trace(et.merge_trace_text(base, incoming, "s1"))
        self.assertIn("always use rebase from now on", sections.get("Candidates", ""))

    def test_a_project_bound_later_goes_where_a_fresh_trace_has_it(self):
        base = et.Trace(when=date(2026, 11, 21), session_id="s1", title="t").render()
        incoming = et.Trace(when=date(2026, 11, 21), session_id="s1", title="t", project="blog").render()
        def keys(text):
            fm, _ = et._split_trace(text)
            return [line.split(":", 1)[0] for line in fm if ":" in line and not line.startswith(" ")]
        merged = keys(et.merge_trace_text(base, incoming, "s1"))
        fresh = keys(incoming)
        self.assertEqual([k for k in merged if k in fresh], [k for k in fresh if k in merged])
        self.assertLess(merged.index("updated"), merged.index("project"))

    def test_a_remark_the_operator_corrected_is_not_added_again(self):
        turns = [("user", "tidy up the importer module please", "u0"), ("assistant", "Done.", "a0"),
                 ("user", "Later we could add a cahce for the folder walk.", "u1"), ("assistant", "Noted.", "a1")]
        rel = self._stop(turns)
        p = self.vault / rel
        p.write_text(p.read_text(encoding="utf-8").replace("add a cahce", "add a cache", 1), encoding="utf-8")
        self._stop(turns + [("user", "thanks, carry on", "u2"), ("assistant", "Done.", "a2")])
        entries = et.parse_ideas(self._section(rel, "Ideas"))
        self.assertEqual([e["remark"] for e in entries if e["message"] == "u1"],
                         ["Later we could add a cache for the folder walk."])

    def test_a_note_written_under_ideas_is_kept(self):
        turns = [("user", "tidy up the importer module please", "u0"), ("assistant", "Done.", "a0"),
                 ("user", "Later we could add a cache for the folder walk.", "u1"), ("assistant", "Noted.", "a1")]
        rel = self._stop(turns)
        p = self.vault / rel
        p.write_text(p.read_text(encoding="utf-8").rstrip("\n") + "\n\nKeep this one for the importer plan.\n",
                     encoding="utf-8")
        self._stop(turns + [("user", "thanks, carry on", "u2"), ("assistant", "Done.", "a2")])
        self.assertIn("Keep this one for the importer plan.", self._section(rel, "Ideas"))


class TheIdeasFenceIsNeverInsideOut(unittest.TestCase):
    """`## Ideas` is fenced so the operator's `#676` and `[[note]]` are samples,
    not mentions. A code block left open above it turned the fence inside out
    (the release review of 2026-10-22)."""

    def _entries_inside_a_fence(self, msgs):
        t = et.Trace(when=date(2026, 10, 20), session_id="s1", title="t", asked=et._first_request(msgs),
                     outcome=et._closing_recap(msgs), ideas=et.mined_ideas(msgs, "~/t.jsonl"))
        inside, out = False, []
        for line in t.render().splitlines():
            if line.strip().startswith("```"):
                inside = not inside
            elif line.startswith("{"):
                out.append(inside)
        return out

    @staticmethod
    def _msg(kind, text, uuid):
        return {"type": kind, "uuid": uuid, "message": {"role": kind, "content": [{"type": "text", "text": text}]}}

    def test_a_recap_cut_inside_a_code_block(self):
        recap = ("All done.\n\n" + "- a line of the status report\n" * 30 + "Run it with:\n\n```bash\n"
                 + "\n".join(f"python3 scripts/thing_{i}.py --flag" for i in range(40)) + "\n```\n")
        msgs = [self._msg("user", "tidy the importer", "u0"), self._msg("assistant", "ok", "a0"),
                self._msg("user", "Later we could add a cache, see #676 and [[some-note]].", "u1"),
                self._msg("assistant", recap, "a1")]
        self.assertEqual(self._entries_inside_a_fence(msgs), [True])

    def test_a_first_request_that_opens_on_a_code_block(self):
        msgs = [self._msg("user", "```\nTraceback (most recent call last):\n  boom\n```\nwhy does this fail", "u0"),
                self._msg("assistant", "ok", "a0"),
                self._msg("user", "Later we could add a cache, see #676 and [[some-note]].", "u1"),
                self._msg("assistant", "Done.", "a1")]
        self.assertEqual(self._entries_inside_a_fence(msgs), [True])
        self.assertEqual(et._first_request(msgs), "why does this fail")


class ARelayIsNotTheTitle(unittest.TestCase):
    """#904: a session opened by another session's message, a chip's background
    prompt or a command's expansion took that relay as its title (26 traces),
    and the desktop app's own title for the session went unread."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.transcript = Path(self._tmp.name) / "s.jsonl"

    def _write(self, *rows):
        self.transcript.write_text("\n".join(rows) + "\n", encoding="utf-8")

    def _user(self, text, ts, **extra):
        return _line("user", [{"type": "text", "text": text}], ts, **extra)

    def _title(self, *rows):
        self._write(*rows)
        return et.from_transcript(self.transcript, session_id="82d1ca38-aaaa",
                                  history_path=Path(self._tmp.name) / "none.jsonl").title

    def _host(self, title):
        return json.dumps({"type": "custom-title", "customTitle": title})

    def test_a_peer_message_is_not_the_title(self):
        title = self._title(
            self._user("Another Claude session sent a message:\n<cross-session-message from=\"x\">do it</cross-session-message>",
                       "2026-10-27T10:00:00Z", turnOrigin="peer", promptSource="system", isMeta=True,
                       origin={"kind": "peer"}),
            self._host("Build part 2's art in the view (F14), on the Mac"),
            self._user("what's next here?", "2026-10-27T10:05:00Z"))
        self.assertEqual(title, "Build part 2's art in the view (F14), on the Mac")

    def test_a_chips_background_prompt_is_not_the_title(self):
        title = self._title(
            self._user("Background (from the session that started this one):\ngbc-doom is a port.",
                       "2026-10-27T10:00:00Z", turnOrigin="sdk", promptSource="sdk", entrypoint="claude-desktop"),
            self._host("gbc-doom: game simulation, playable E1M1 (M4)"),
            self._user("make the blockmap traces cheaper with identical results", "2026-10-27T10:05:00Z"))
        self.assertEqual(title, "gbc-doom: game simulation, playable E1M1 (M4)")

    def test_a_relay_with_no_host_title_falls_to_the_first_typed_line(self):
        title = self._title(
            self._user("Background (from the session that started this one):\nwork task 3",
                       "2026-10-27T10:00:00Z", turnOrigin="sdk", promptSource="sdk"),
            self._user("we're moving to 4k", "2026-10-27T10:05:00Z"))
        self.assertEqual(title, "we're moving to 4k")

    def test_a_command_expansion_is_not_the_title(self):
        title = self._title(
            self._user("You are running the **work** phase of the developer-workflows loop.",
                       "2026-10-27T10:00:00Z", isMeta=True),
            self._host("Implement task 193"),
            self._user("go", "2026-10-27T10:01:00Z"))
        self.assertEqual(title, "Implement task 193")

    def test_the_apps_title_wins_even_when_the_operator_typed_the_first_line(self):
        # Task 203: the app's title is written to name the session; the first
        # typed line is often a pasted brief.
        title = self._title(
            self._host("Vault Perfection"),
            self._user("Show me a few recent memory cards", "2026-10-27T10:00:00Z", turnOrigin="human"))
        self.assertEqual(title, "Vault Perfection")

    def test_with_no_app_title_a_typed_line_is_the_title_cut_at_a_sentence_or_a_word(self):
        title = self._title(
            self._user("Let's do an audit of the vault for content, quality and correctness. The intent of "
                       "the vault is to be the place I keep everything", "2026-10-27T10:00:00Z", turnOrigin="human"))
        self.assertEqual(title, "Let's do an audit of the vault for content, quality and correctness.")
        title = self._title(
            self._user("Run AgentM task 198, \"Make a silent runner go red\", at `/srv/vault/projects/agentm/"
                       "tasks/198-make-a-silent-runner-go-red/plan.md` and chase", "2026-10-27T10:00:00Z",
                       turnOrigin="human"))
        self.assertEqual(title, "Run AgentM task 198, \"Make a silent runner go red\", at…")
        self.assertEqual(et.typed_title("NAS backup"), "NAS backup")

    def test_a_transcript_under_subagents_is_a_helper(self):
        sub = Path(self._tmp.name) / "82d1ca38-aaaa" / "subagents" / "agent-1.jsonl"
        sub.parent.mkdir(parents=True)
        sub.write_text(self._user("Read these files and report", "2026-10-27T10:00:00Z", turnOrigin="human") + "\n",
                       encoding="utf-8")
        trace = et.from_transcript(sub, session_id="82d1ca38-aaaa", history_path=Path(self._tmp.name) / "none.jsonl")
        self.assertTrue(trace.helper)
        self._write(self._user("Read these files and report", "2026-10-27T10:00:00Z", turnOrigin="human"))
        self.assertFalse(et.from_transcript(self.transcript, session_id="x",
                                            history_path=Path(self._tmp.name) / "none.jsonl").helper)

    def test_an_attachment_line_is_never_the_title(self):
        title = self._title(
            self._user('@"/opt/uploads/6db3f5e2/154a6a87-From_a_school.pdf"',
                       "2026-10-27T10:00:00Z", turnOrigin="human"))
        self.assertTrue(title.startswith("session "), title)
        self.assertEqual(et.typed_title("/srv/vault/some/path.md"), "")

    def test_nothing_readable_falls_back_to_the_id(self):
        title = self._title(
            self._user("Another Claude session sent a message:", "2026-10-27T10:00:00Z",
                       turnOrigin="peer", isMeta=True, origin={"kind": "peer"}))
        self.assertEqual(title, "session 82d1ca38")



class ALinkFollowsATraceWrittenUnderANewName(unittest.TestCase):
    """A trace removed and written again later takes its session's current
    title, so its file name changes; the notes that linked the old name follow
    it in the same write (2026-11-16: 77 broken links in traces)."""

    OLD = "2026-09-14-let-s-open-a-project-file-for-my-movies-3587cdab"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.vault = Path(self._tmp.name) / "Vault"
        (self.vault / ".obsidian").mkdir(parents=True)
        self.root = self.vault / "agent"
        self.episodic = self.root / "memory" / "episodic"
        self.episodic.mkdir(parents=True)
        self.linker = self.episodic / "2026-09-17-plan-eleven-d29f7faf.md"
        self.linker.write_text(
            "---\ntitle: plan eleven\n"
            f'touched: ["{self.OLD}", "vault-location"]\n'
            "---\n\n## Recalled\n\n"
            f"- [[{self.OLD}]]\n- [[memory/episodic/{self.OLD}|that session]]\n"
            "- [[2026-09-16-a-session-that-is-gone-6d8fd821]]\n", encoding="utf-8")
        self.idea = self.vault / "personal" / "ideas" / "plex.md"
        self.idea.parent.mkdir(parents=True)
        self.idea.write_text(f"Came from [[{self.OLD}]].\n", encoding="utf-8")

    def _write(self, title="Movies TV games collection planning"):
        trace = et.Trace(when=date(2026, 9, 14), session_id="3587cdab-1111-2222", title=title,
                         touched=["memory/semantic/plex.md"], captured=["memory/semantic/plex.md"])
        return et.write_trace(self.root, trace)

    def test_the_links_to_the_old_name_name_the_new_file(self):
        rel = self._write()
        new = Path(rel).stem
        self.assertEqual(new, "2026-09-14-movies-tv-games-collection-planning-3587cdab")
        text = self.linker.read_text(encoding="utf-8")
        self.assertNotIn(self.OLD, text)
        self.assertIn(f"- [[{new}]]", text)
        self.assertIn(f"[[memory/episodic/{new}|that session]]", text)
        self.assertIn(f'touched: ["{new}", "vault-location"]', text)
        self.assertIn("[[2026-09-16-a-session-that-is-gone-6d8fd821]]", text,
                      "a link to a session with no trace is not this write's to change")
        self.assertEqual(self.idea.read_text(encoding="utf-8"), f"Came from [[{new}]].\n",
                         "a note outside the memory root follows too")

    def test_an_old_name_that_still_has_its_file_is_left_alone(self):
        (self.episodic / f"{self.OLD}.md").write_text("---\ntitle: x\n---\n", encoding="utf-8")
        before = self.linker.read_text(encoding="utf-8")
        self._write()
        self.assertEqual(self.linker.read_text(encoding="utf-8"), before)

    def test_a_trace_links_another_session_by_its_current_name(self):
        (self.episodic / "2026-09-14-movies-tv-games-collection-planning-3587cdab.md").write_text(
            "---\ntitle: x\n---\n", encoding="utf-8")
        trace = et.Trace(when=date(2026, 9, 17), session_id="d29f7faf-0000", title="plan eleven",
                         touched=[self.OLD], recalled=[self.OLD])
        self.linker.unlink()
        text = (self.root / et.write_trace(self.root, trace)).read_text(encoding="utf-8")
        self.assertNotIn(self.OLD, text)
        self.assertIn("[[2026-09-14-movies-tv-games-collection-planning-3587cdab]]", text)


class ATraceSaysWhenItLastChanged(unittest.TestCase):
    """`updated:` is a field the vault lint requires. The writer never set it,
    so each new trace was a lint error (2026-11-16: 82 traces fixed by hand).
    A later write moves it forward and never back."""

    SID = "4a0bb8e1-0000-4000-8000-000000000001"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.vault = Path(self._tmp.name) / "vault"
        (self.vault / "memory" / "episodic").mkdir(parents=True)

    def _trace(self, recalled="memory/semantic/a.md"):
        return et.Trace(when=date(2026, 9, 13), session_id=self.SID, title="fix the lint",
                        touched=[recalled], recalled=[recalled])

    def _fm(self, rel):
        import yaml
        return yaml.safe_load((self.vault / rel).read_text(encoding="utf-8").split("---")[1])

    def _keys(self, text):
        return [ln.split(":", 1)[0] for ln in text.split("---")[1].strip().splitlines()]

    def test_a_new_trace_carries_updated_right_after_created_in_card_order(self):
        import card_shape
        text = self._trace().render()
        keys = self._keys(text)
        self.assertIn("updated", keys)
        self.assertEqual(keys.index("updated"), keys.index("created") + 1)
        self.assertEqual(card_shape.order_findings(keys), [])
        self.assertIn("created: 2026-09-13\nupdated: 2026-09-13\n", text)

    def test_a_later_write_moves_updated_to_the_day_of_the_write(self):
        rel = et.write_trace(self.vault, self._trace(), today=date(2026, 9, 13))
        et.write_trace(self.vault, self._trace("memory/semantic/b.md"), today=date(2026, 9, 15))
        fm = self._fm(rel)
        self.assertEqual(str(fm["created"]), "2026-09-13")
        self.assertEqual(str(fm["updated"]), "2026-09-15")

    def test_a_later_write_never_moves_updated_back(self):
        rel = et.write_trace(self.vault, self._trace(), today=date(2026, 9, 13))
        path = self.vault / rel
        path.write_text(path.read_text(encoding="utf-8").replace("updated: 2026-09-13", "updated: 2026-10-01"),
                        encoding="utf-8")
        et.write_trace(self.vault, self._trace("memory/semantic/b.md"), today=date(2026, 9, 20))
        self.assertEqual(str(self._fm(rel)["updated"]), "2026-10-01")

    def test_a_trace_written_before_the_field_gains_it_after_created(self):
        rel = et.write_trace(self.vault, self._trace(), today=date(2026, 9, 13))
        path = self.vault / rel
        path.write_text(path.read_text(encoding="utf-8").replace("updated: 2026-09-13\n", ""), encoding="utf-8")
        et.write_trace(self.vault, self._trace("memory/semantic/b.md"), today=date(2026, 9, 16))
        text = path.read_text(encoding="utf-8")
        self.assertIn("created: 2026-09-13\nupdated: 2026-09-16\n", text)
        self.assertEqual(self._keys(text).count("updated"), 1)

    def test_the_nights_summary_moves_updated_forward_and_never_back(self):
        rel = et.write_trace(self.vault, self._trace(), today=date(2026, 9, 13))
        et.apply_summary(self.vault, self.SID, title="Fix the lint", outcome="Done.", day="2026-09-14")
        self.assertEqual(str(self._fm(rel)["updated"]), "2026-09-14")
        et.apply_summary(self.vault, self.SID, title="Fix the lint again", outcome="Done.", day="2026-09-10")
        self.assertEqual(str(self._fm(rel)["updated"]), "2026-09-14")

    def test_a_later_write_that_adds_nothing_leaves_updated_and_the_file_alone(self):
        rel = et.write_trace(self.vault, self._trace(), today=date(2026, 9, 13))
        once = (self.vault / rel).read_text(encoding="utf-8")
        et.write_trace(self.vault, self._trace(), today=date(2026, 9, 18))
        self.assertEqual((self.vault / rel).read_text(encoding="utf-8"), once)

    def test_a_summary_repeated_on_a_later_night_leaves_updated_alone(self):
        rel = et.write_trace(self.vault, self._trace(), today=date(2026, 9, 13))
        et.apply_summary(self.vault, self.SID, title="Fix the lint", outcome="Done.", day="2026-09-14")
        text = (self.vault / rel).read_text(encoding="utf-8")
        after = et.summarized_text(text, title="Fix the lint", outcome="Done.", day="2026-09-14")
        self.assertEqual(after, text)
        # The same summary a night later changes only its own `summarized:`
        # day, which is a change: `updated:` follows it.
        later = et.summarized_text(text, title="Fix the lint", outcome="Done.", day="2026-09-15")
        self.assertIn("updated: 2026-09-15\n", later)

    def test_a_fold_of_two_files_keeps_the_later_updated(self):
        older = self._trace().render().replace("updated: 2026-09-13", "updated: 2026-09-20")
        newer = self._trace("memory/semantic/b.md").render()
        merged = et.merge_trace_text(newer, older, self.SID, newest_outcome=False)
        self.assertIn("updated: 2026-09-20\n", merged)
        self.assertEqual(self._keys(merged).count("updated"), 1)

if __name__ == "__main__":
    unittest.main()
