#!/usr/bin/env python3
"""Tests for harness/skills/memory/scripts/lesson_compile.py (task 199).

The night's lesson compile: per-session bookmarks over every transcript folder,
condensed slices, one compile per project with a dedupe-and-augment decision,
the auto-memory input, the agy dry run, and the caps.

No test reaches a model or the network. Every external program goes through the
module's injectable runner, and as a second wall each test puts `claude`, `agy`
and `gh` stubs first on PATH that record any call and fail; tearDown asserts none
was made. A missed injection fails loudly instead of spending. (`agentmd` stays
real: the filing engine reads the storage contract through `agentmd rules`, a
local read, as every filing test in the battery does. The compile's searches go
through the injected runner.)

Run: python3 scripts/test_lesson_compile.py
"""
from __future__ import annotations

import contextlib
import io
import json
import re
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
_SKILL_SCRIPTS = _REPO / "harness" / "skills" / "memory" / "scripts"
if str(_SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SKILL_SCRIPTS))

sys.path.insert(0, str(_REPO / "scripts"))
import go_hook  # noqa: E402
import dreaming_budget as db  # noqa: E402
import lesson_compile as lc  # noqa: E402
import session_binding  # noqa: E402

sys.path.insert(0, str(_REPO / "scripts" / "health"))
import spend_ledger as sl  # noqa: E402

_NOW = datetime(2026, 11, 7, 10, 0, 0, tzinfo=timezone.utc)


def _user(text, **extra):
    return {"type": "user", "message": {"role": "user", "content": text}, **extra}


def _assistant(text="", tools=()):
    content = [{"type": "text", "text": text}] if text else []
    for i, (name, inp) in enumerate(tools):
        content.append({"type": "tool_use", "id": f"t{i}", "name": name, "input": inp})
    return {"type": "assistant", "message": {"role": "assistant", "content": content}}


def _tool_result(text, error=False):
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t0", "content": text, "is_error": error}]}}


def _lines(rows) -> str:
    return "".join(json.dumps(r) + "\n" for r in rows)


class FakeRunner:
    """Answers `claude`, `agy`, `agentmd`, `git` and `gh` from fixtures and
    records every call."""

    def __init__(self, *, candidates=None, actions=None, search=None, cost=0.05, draft_error=False,
                 digest="The session found that X fails without Y; adding Y fixed it.", draft_text=None):
        self.draft_text = draft_text
        self.calls: list = []
        self.candidates = candidates if candidates is not None else []
        self.actions = actions if actions is not None else []
        self.search = search or {}
        self.cost = cost
        self.draft_error = draft_error
        self.digest = digest
        self.git_log = ""
        self.notes = None      # the answer when asked which notes are untrue
        self.releases = None   # what GitHub says a repository published
        self.renamed = {}      # a repository's old name -> the one it has now

    def prompts(self, kind: str) -> list:
        return [inp for argv, inp in self.calls if argv[0] == "claude" and kind in (inp or "")]

    def __call__(self, argv, input_text=None, cwd=None, timeout=60, env=None):
        self.calls.append((list(argv), input_text))
        head = argv[0]
        if head == "claude":
            if "Draft the durable lessons" in (input_text or ""):
                if self.draft_error:
                    return 1, "", "Not logged in"
                result = self.draft_text if self.draft_text is not None else json.dumps({"candidates": self.candidates})
            elif "You keep the notes" in (input_text or ""):
                result = json.dumps({"notes": self.notes or []})
            else:
                result = json.dumps({"actions": self.actions})
            return 0, json.dumps({"type": "result", "result": result, "total_cost_usd": self.cost,
                                  "is_error": False,
                                  "modelUsage": {"claude-sonnet-5-6": {"outputTokens": 9}}}) + "\n", ""
        if head == "agy":
            if argv[1:2] == ["models"]:
                return 0, ("gemini-3.8-flash-medium\tGemini 3.8 Flash (Medium)\n"
                           "gemini-3.9-flash-medium\tGemini 3.9 Flash (Medium)\n"
                           "gemini-4-argon-high\tGemini 4 Argon (High)\n"), ""
            return 0, self.digest, ""
        if Path(head).stem == "agentmd":
            query = argv[-1]
            for key, rows in self.search.items():
                if key in query:
                    return 0, json.dumps({"results": rows}), ""
            return 0, json.dumps({"results": []}), ""
        if head == "git":
            if "log" in argv:
                return 0, self.git_log, ""
            return 0, "https://github.com/example/alpha.git\n", ""
        if head == "gh" and argv[1] == "api":
            if "--jq" in argv:
                return 0, "example\n" if argv[2] == "user" else self.renamed.get(argv[2][6:], argv[2][6:]) + "\n", ""
            return 0, json.dumps(self.releases or []), ""
        if head == "gh":
            return 0, json.dumps([{"number": 7, "title": "Teach the widget to wait"}]), ""
        raise AssertionError(f"unexpected program: {argv}")


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.vault = self.root / "vault"
        for d in ("memory/semantic", "memory/procedural", "memory/episodic"):
            (self.vault / d).mkdir(parents=True)
        self.repo = self.root / "code" / "alpha"
        self.repo.mkdir(parents=True)
        for slug, path in (("alpha", self.repo), ("beta", self.root / "code" / "beta")):
            (self.vault / "projects" / slug).mkdir(parents=True)
            (self.vault / "projects" / slug / "project.yaml").write_text(
                f"slug: {slug}\ncode_paths:\n  - {path}\n", encoding="utf-8")
        self.claude = self.root / "home" / ".claude" / "projects"
        self.claude.mkdir(parents=True)
        self.agy = self.root / "gemini" / "antigravity-cli"
        self.agy.mkdir(parents=True)
        # The second wall: real programs on PATH are stubs that record and fail.
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.stub_log = self.root / "stub-calls.log"
        for name in ("claude", "agy", "gh"):
            stub = self.bin / name
            stub.write_text(f"#!/bin/sh\necho {name} >> '{self.stub_log}'\nexit 97\n", encoding="utf-8")
            stub.chmod(0o755)
        self._env = mock.patch.dict(os.environ, {
            "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
            "AGENTM_CLAUDE_PROJECTS": str(self.claude),
            "AGENTM_AGY_ROOTS": str(self.agy),
            "AGENTM_INSTALL_PREFIX": str(self.root / "prefix"),
        })
        self._env.start()

    def tearDown(self) -> None:
        self._env.stop()
        called = self.stub_log.read_text(encoding="utf-8") if self.stub_log.exists() else ""
        self.tmp.cleanup()
        self.assertEqual(called, "", "a real program was reached past the injected runner")

    # fixtures

    def transcript(self, folder: str, sid: str, rows, *, cwd: "Path | None" = None, age_hours=0.0) -> Path:
        d = self.claude / folder
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{sid}.jsonl"
        head = [{"type": "system", "cwd": str(cwd)}] if cwd else []
        p.write_text(_lines(head + list(rows)), encoding="utf-8")
        # Aged from the pinned clock the compile is run at, not the wall clock:
        # once the wall clock passed _NOW by a day, a 48-hour-old file read as fresh.
        t = _NOW.timestamp() - age_hours * 3600
        os.utime(p, (t, t))
        return p

    def agy_transcript(self, sid: str, rows) -> Path:
        d = self.agy / "brain" / sid / ".system_generated" / "logs"
        d.mkdir(parents=True)
        p = d / "transcript_full.jsonl"
        p.write_text(_lines(rows), encoding="utf-8")
        return p

    def collect(self, **kw):
        return lc.collect(memory_root=self.vault, now=_NOW, **kw)

    def pending(self, project: str) -> list:
        return lc._read_jsonl(lc.pending_dir() / f"{project}.jsonl")

    def compile(self, runner, **kw):
        settings = kw.pop("settings", lc.Settings())
        now = kw.pop("now", _NOW)
        return lc.compile_night(memory_root=self.vault, runner=runner, settings=settings, now=now, **kw)

    def cards(self) -> list:
        return sorted(p for p in (self.vault / "memory").rglob("*.md") if "episodic" not in p.parts)


# ── bookmarks ─────────────────────────────────────────────────────────────────

class TestBookmarks(_Base):
    def test_a_later_pass_reads_only_what_is_new(self) -> None:
        p = self.transcript("-x", "s1", [_user("First the alpha fact."), _assistant("ok", [("Bash", {"command": "ls"})])],
                            cwd=self.repo)
        self.collect()
        first = self.pending("alpha")
        self.assertEqual(len(first), 1)
        self.assertIn("First the alpha fact", first[0]["text"])
        with p.open("a", encoding="utf-8") as f:
            f.write(_lines([_user("Then the beta fact."), _assistant("done", [("Read", {"file_path": "/a"})])]))
        self.collect()
        second = self.pending("alpha")[1]
        self.assertIn("Then the beta fact", second["text"])
        self.assertNotIn("First the alpha fact", second["text"])

    def test_a_temp_rooted_folder_is_not_collected(self) -> None:
        """Task 219: the harness's own headless calls run from temp folders."""
        for folder in ("-private-tmp-claude-501--Users-x-scratchpad", "-private-var-folders-ab-cd-T-hyde-neutral-q",
                       "-tmp", "-private-tmp"):
            self.transcript(folder, f"s-{len(folder)}", [_user("A temp fact."),
                                                        _assistant("ok", [("Bash", {"command": "ls"})])],
                            cwd=self.repo)
        self.collect()
        self.assertEqual(self.pending("alpha"), [])
        marks = lc.load_bookmarks() or {}
        self.assertFalse([k for k in marks if "tmp" in k or "folders" in k], marks)

    def test_an_odd_tmpdir_does_not_make_every_folder_temp(self) -> None:
        for tmpdir in ("/", "//", str(Path.home() / "tmp")):
            with mock.patch.dict(os.environ, {"TMPDIR": tmpdir}):
                self.assertFalse(lc.temp_folder("-Users-x-code-alpha"), tmpdir)
                self.assertFalse(lc.temp_folder(re.sub(r"[^A-Za-z0-9]", "-", str(Path.home() / "tmp-notes"))))
        self.assertTrue(lc.temp_folder("-private-var-folders-ab-cd-T-x"))

    def test_a_folder_that_only_mentions_tmp_is_still_collected(self) -> None:
        self.transcript("-Users-x-code-tmp-notes", "s1", [_user("A real fact."),
                                                          _assistant("ok", [("Bash", {"command": "ls"})])],
                        cwd=self.repo)
        self.collect()
        self.assertEqual(len(self.pending("alpha")), 1)

    def test_old_temp_marks_are_pruned_and_the_rest_kept(self) -> None:
        mark = {"lines": 1, "size": 1, "host": lc.CLAUDE, "path": "/nowhere"}
        lc._write_json(lc.bookmarks_path(), {
            f"{lc.CLAUDE}:-private-tmp-claude-501--Users-x-scratchpad/s9": mark,
            f"{lc.CLAUDE}:-private-var-folders-ab-cd-T-hyde-neutral-q/s8": mark,
            f"{lc.CLAUDE}:-Users-x-code-alpha/s7": mark,
            f"{lc.AGY}:a1": dict(mark, host=lc.AGY)})
        self.collect()
        self.assertEqual(sorted(lc.load_bookmarks()), [f"{lc.AGY}:a1", f"{lc.CLAUDE}:-Users-x-code-alpha/s7"])

    def test_nothing_new_stages_nothing(self) -> None:
        self.transcript("-x", "s1", [_user("Once."), _assistant("ok", [("Bash", {"command": "ls"})])], cwd=self.repo)
        self.collect()
        report = self.collect()
        self.assertEqual(report["staged"], 0)
        self.assertEqual(len(self.pending("alpha")), 1)

    def test_a_rewritten_transcript_is_read_from_the_top(self) -> None:
        p = self.transcript("-x", "s1", [_user("Long original turn one."), _user("Long original turn two."),
                                         _assistant("ok", [("Bash", {"command": "ls"})])], cwd=self.repo)
        self.collect()
        p.write_text(_lines([{"type": "system", "cwd": str(self.repo)}, _user("Short."),
                             _assistant("ok", [("Bash", {"command": "pwd"})])]), encoding="utf-8")
        self.collect()
        self.assertIn("Short.", self.pending("alpha")[-1]["text"])

    def test_a_line_still_being_written_waits(self) -> None:
        p = self.transcript("-x", "s1", [_user("Whole line."), _assistant("ok", [("Bash", {"command": "ls"})])],
                            cwd=self.repo)
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(_user("Half a line"))[:20])
        self.collect()
        self.assertNotIn("Half a line", self.pending("alpha")[0]["text"])
        marks = lc.load_bookmarks()
        self.assertEqual(marks[f"{lc.CLAUDE}:-x/s1"]["lines"], 3)

    def test_first_run_starts_from_today(self) -> None:
        self.transcript("-old", "old", [_user("Ancient history."), _assistant("ok", [("Bash", {"command": "ls"})])],
                        cwd=self.repo, age_hours=48)
        self.transcript("-new", "new", [_user("Fresh work."), _assistant("ok", [("Bash", {"command": "ls"})])],
                        cwd=self.repo)
        report = self.collect()
        self.assertTrue(report["seeded"])
        texts = " ".join(r["text"] for r in self.pending("alpha"))
        self.assertIn("Fresh work", texts)
        self.assertNotIn("Ancient history", texts)

    def test_bookmarks_live_in_the_state_dir_and_no_marker_is_written(self) -> None:
        self.transcript("-x", "s1", [_user("Hi."), _assistant("ok", [("Bash", {"command": "ls"})])], cwd=self.repo)
        self.collect()
        self.assertTrue(lc.bookmarks_path().is_file())
        self.assertEqual(list(self.root.rglob("session-id-*")), [])

    def test_worktree_and_chip_folders_are_scanned(self) -> None:
        wt = self.repo / ".claude" / "worktrees" / "slot"
        wt.mkdir(parents=True)
        self.transcript("-wt", "w1", [_user("From a worktree."), _assistant("ok", [("Bash", {"command": "ls"})])],
                        cwd=wt)
        self.collect()
        self.assertIn("From a worktree", self.pending("alpha")[0]["text"])

    def test_a_subagent_file_is_not_a_session(self) -> None:
        sub = self.claude / "-x" / "s1" / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-1.jsonl").write_text(_lines([_user("Subagent prompt.")]), encoding="utf-8")
        self.assertEqual(lc.discover(self.claude, []), [])

    def test_dry_run_moves_no_mark_and_stages_nothing(self) -> None:
        self.transcript("-x", "s1", [_user("Hi."), _assistant("ok", [("Bash", {"command": "ls"})])], cwd=self.repo)
        self.collect(dry_run=True)
        self.assertIsNone(lc.load_bookmarks())
        self.assertEqual(self.pending("alpha"), [])


    def _one_session_in_two_folders(self) -> "tuple[Path, Path]":
        """One session id filed under the main clone's folder and a worktree's,
        the main file the longer, as five agentm sessions are on this Mac."""
        main = self.transcript("-main", "s1", [_user("Main-folder lesson one."), _user("Main-folder lesson two."),
                                               _user("Main-folder lesson three."),
                                               _assistant("ok", [("Bash", {"command": "ls"})])], cwd=self.repo)
        wt = self.transcript("-main--wt", "s1", [_user("Worktree-folder lesson."),
                                                 _assistant("ok", [("Bash", {"command": "pwd"})])], cwd=self.repo)
        return main, wt

    def test_two_files_of_one_session_each_keep_their_own_mark(self) -> None:
        main, wt = self._one_session_in_two_folders()
        self.collect()
        self.assertEqual(len(self.pending("alpha")), 2, "each file is read once")
        report = self.collect()
        self.assertEqual(report["staged"], 0, "neither file is read again from the other's mark")
        marks = lc.load_bookmarks()
        self.assertEqual({k for k in marks if k.startswith(lc.CLAUDE)},
                         {f"{lc.CLAUDE}:-main/s1", f"{lc.CLAUDE}:-main--wt/s1"})
        with wt.open("a", encoding="utf-8") as f:
            f.write(_lines([_user("A new worktree turn."), _assistant("done", [("Read", {"file_path": "/a"})])]))
        self.collect()
        newest = self.pending("alpha")[-1]["text"]
        self.assertIn("A new worktree turn", newest)
        self.assertNotIn("Worktree-folder lesson", newest)
        self.assertNotIn("Main-folder lesson", newest)

    def test_an_old_session_key_moves_to_its_file_and_its_other_files_start_at_their_end(self) -> None:
        main, wt = self._one_session_in_two_folders()
        lines, size = lc._count_lines(wt)
        lc._write_json(lc.bookmarks_path(), {f"{lc.CLAUDE}:s1": {"lines": lines, "size": size,
                                                                 "host": lc.CLAUDE, "path": str(wt)}})
        report = self.collect()
        self.assertEqual(report["staged"], 0, "the shared mark's old text is not read one last time")
        marks = lc.load_bookmarks()
        self.assertNotIn(f"{lc.CLAUDE}:s1", marks)
        self.assertEqual(marks[f"{lc.CLAUDE}:-main--wt/s1"]["size"], size)
        self.assertEqual(marks[f"{lc.CLAUDE}:-main/s1"]["size"], lc._count_lines(main)[1])

    def test_an_old_key_of_a_one_file_session_keeps_its_place(self) -> None:
        p = self.transcript("-x", "s1", [_user("Already read."), _assistant("ok", [("Bash", {"command": "ls"})])],
                            cwd=self.repo)
        lines, size = lc._count_lines(p)
        with p.open("a", encoding="utf-8") as f:
            f.write(_lines([_user("Written after the mark."), _assistant("ok", [("Read", {"file_path": "/b"})])]))
        lc._write_json(lc.bookmarks_path(), {f"{lc.CLAUDE}:s1": {"lines": lines, "size": size,
                                                                 "host": lc.CLAUDE, "path": str(p)}})
        self.collect()
        text = self.pending("alpha")[0]["text"]
        self.assertIn("Written after the mark", text)
        self.assertNotIn("Already read", text)


# ── slices ────────────────────────────────────────────────────────────────────

class TestSlices(_Base):
    def test_labels_and_no_tool_output(self) -> None:
        rows = [
            _user("Use the long flag."),
            _assistant("Running it.", [("Bash", {"command": "make test --long"})]),
            _tool_result("SECRET-TOOL-OUTPUT line one\nline two"),
            _assistant("", [("Bash", {"command": "make broken"})]),
            _tool_result("make: *** No rule to make target 'broken'", error=True),
            _user("Peer says the cache is stale.", turnOrigin="peer"),
            _assistant("Checked: the cache was stale, cleared it."),
        ]
        text, messages = lc.condense_claude(rows)
        self.assertIn("OPERATOR: Use the long flag.", text)
        self.assertIn("AGENT: Running it.", text)
        self.assertIn("  > Bash: make test --long", text)
        self.assertIn("  ! error: make: *** No rule to make target 'broken'", text)
        self.assertNotIn("SECRET-TOOL-OUTPUT", text)
        self.assertIn("RELAYED (not the operator", text)
        self.assertIn("Peer says the cache is stale.", text)
        self.assertNotIn("OPERATOR: Peer says", text)

    def test_a_scripted_exchange_is_not_a_session(self) -> None:
        self.transcript("-tr", "t1", [_user("Translate these cues.", turnOrigin="sdk", promptSource="sdk"),
                                      _assistant("Here they are.")])
        report = self.collect()
        self.assertEqual(report["staged"], 0)

    def test_an_unmatched_session_folds_into_general(self) -> None:
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        self.transcript("-e", "e1", [_user("Generic work."), _assistant("ok", [("Bash", {"command": "ls"})])],
                        cwd=elsewhere)
        self.collect()
        self.assertEqual(len(self.pending(lc.GENERAL)), 1)

    def test_the_regex_miner_rides_along_as_hints(self) -> None:
        self.transcript("-x", "s1", [_user("Start the release."), _assistant("ok", [("Bash", {"command": "ls"})]),
                                     _user("I always want the changelog written before the tag."),
                                     _assistant("Noted.")], cwd=self.repo)
        self.collect()
        hints = self.pending("alpha")[0]["hints"]
        self.assertTrue(any("changelog" in h for h in hints), hints)
        self.assertEqual(self.cards(), [], "a hint is never filed")


# ── the compile ───────────────────────────────────────────────────────────────

def _cand(title="Widgets need a warm cache", lesson="A cold cache makes the widget build fail; warm it first.",
          mtype="fix", query="widget cold cache"):
    return {"title": title, "type": mtype, "lesson": lesson, "evidence": ["session s1"], "query": query}


class TestCompile(_Base):
    def stage(self, project="alpha", text="OPERATOR: the widget failed cold.\n  > Bash: make widget"):
        lc._append_jsonl(lc.pending_dir() / f"{project}.jsonl", {
            "host": lc.CLAUDE, "session": f"s-{project}", "project": project, "cwd": "",
            "collected": _NOW.isoformat(), "text": text, "hints": [], "relayed": False})

    def test_a_new_lesson_files_through_the_engine(self) -> None:
        self.stage()
        runner = FakeRunner(candidates=[_cand()], actions=[{"candidate": 1, "action": "new",
                                                            "title": "Widgets need a warm cache", "type": "fix",
                                                            "body": "A cold cache makes the widget build fail.",
                                                            "evidence": ["session s1"]}])
        out = self.compile(runner)
        (card,) = self.cards()
        text = card.read_text(encoding="utf-8")
        self.assertIn("source: conversation", text)
        self.assertIn("status: unfiled", text)
        self.assertIn("project: alpha", text)
        self.assertIn("## Evidence", text)
        self.assertEqual(out["projects"][0]["new"], [card.relative_to(self.vault).as_posix()])
        self.assertEqual(self.pending("alpha"), [], "a compiled project's slices are consumed")
        self.assertAlmostEqual(out["total_cost_usd"], 0.10)

    def test_the_night_counts_the_writes_the_plain_english_check_flags(self) -> None:
        # Task 216: the check reports and never refuses, so both lessons land
        # and only the one with jargon in its title or first sentence counts.
        existing = self.vault / "memory" / "procedural" / "warm-the-widget-cache.md"
        existing.write_text("---\ntitle: Warm the widget cache\ntype: workflow\n---\n\nWarm it first.\n",
                            encoding="utf-8")
        self.stage()
        runner = FakeRunner(
            candidates=[_cand()],
            search={"widget": [{"path": "memory/procedural/warm-the-widget-cache.md", "title": "Warm the widget cache",
                                "type": "workflow", "lifecycle": "active", "summary": "warm first"}]},
            actions=[{"candidate": 1, "action": "new", "title": "Set retry_limit in widget.yaml", "type": "fix",
                      "body": "The importer stops when retry_limit runs out."},
                     {"candidate": 1, "action": "new", "title": "Gauges drift in the rain", "type": "fix",
                      "body": "A wet gauge reads low until it dries."},
                     {"candidate": 1, "action": "augment", "target": "N1.1", "kind": "evidence",
                      "added": "Seen again in session 4f1a9c2e."}])
        rep = self.compile(runner)["projects"][0]
        self.assertEqual((len(rep["new"]), len(rep["augmented"])), (2, 1), "nothing is refused")
        self.assertEqual([(u["action"], u["kinds"]) for u in rep["unplain"]],
                         [("new", ["file", "code"]), ("augment", ["id"])])
        self.assertEqual(rep["unplain"][1]["card"], "memory/procedural/warm-the-widget-cache.md")
        self.assertIn("4f1a9c2e", rep["unplain"][1]["words"])

    def test_the_nights_count_leaves_out_the_words_on_your_list(self) -> None:
        voice = self.vault / "standards" / "voice"
        voice.mkdir(parents=True)
        (voice / "plain-words.md").write_text("---\ntitle: Plain words\nkind: reference\n---\n\n- QMR\n",
                                              encoding="utf-8")
        self.stage()
        runner = FakeRunner(candidates=[_cand()], actions=[
            {"candidate": 1, "action": "new", "title": "Empty the QMR before a long sync", "type": "fix",
             "body": "The QMR fills before a long sync ends."},
            {"candidate": 1, "action": "new", "title": "Gauges in the ZPQ drift in the rain", "type": "fix",
             "body": "A wet ZPQ gauge reads low until it has dried out overnight."}])
        rep = self.compile(runner)["projects"][0]
        self.assertEqual(len(rep["new"]), 2)
        self.assertEqual([u["words"] for u in rep["unplain"]], [["ZPQ", "ZPQ"]])

    def test_a_lesson_with_leaked_tool_markup_is_dropped_and_the_rest_land(self) -> None:
        existing = self.vault / "memory" / "procedural" / "warm-the-widget-cache.md"
        original = "---\ntitle: Warm the widget cache\ntype: workflow\n---\n\nWarm the cache first.\n"
        existing.write_text(original, encoding="utf-8")
        self.stage()
        leak = 'A cold cache fails.</text> <parameter name="why">it was lost'
        runner = FakeRunner(
            candidates=[_cand()],
            search={"widget": [{"path": "memory/procedural/warm-the-widget-cache.md", "title": "Warm the widget cache",
                                "type": "workflow", "lifecycle": "active", "summary": "warm first"}]},
            actions=[{"candidate": 1, "action": "new", "title": "Leaked", "type": "fix", "body": leak},
                     {"candidate": 1, "action": "augment", "target": "N1.1", "kind": "evidence", "added": leak},
                     {"candidate": 1, "action": "new", "title": "Gauges drift in the rain", "type": "fix",
                      "body": "A wet gauge reads low until it dries."}])
        out = self.compile(runner)
        rep = out["projects"][0]
        self.assertEqual(existing.read_text(encoding="utf-8"), original, "the card is untouched")
        self.assertEqual([c.name for c in self.cards() if c != existing], ["gauges-drift-in-the-rain.md"])
        self.assertEqual((rep["dropped"], len(rep["new"]), rep["error"]), (2, 1, ""))
        self.assertIn("leaked tool-call", rep["actions"][0]["why"])

    def test_a_quiet_day_writes_nothing_and_makes_one_call(self) -> None:
        self.stage()
        runner = FakeRunner(candidates=[])
        self.compile(runner)
        self.assertEqual(self.cards(), [])
        self.assertEqual(len(runner.prompts("deciding")), 0)

    def test_an_existing_lesson_is_augmented_not_duplicated(self) -> None:
        existing = self.vault / "memory" / "procedural" / "warm-the-widget-cache.md"
        original = ("---\ntitle: Warm the widget cache\ntype: workflow\nimportance: 8\n---\n\n"
                    "Warm the cache before building widgets.\n")
        existing.write_text(original, encoding="utf-8")
        self.stage()
        runner = FakeRunner(
            candidates=[_cand()],
            search={"widget": [{"path": "memory/procedural/warm-the-widget-cache.md", "title": "Warm the widget cache",
                                "type": "workflow", "lifecycle": "active", "summary": "warm first"}]},
            actions=[{"candidate": 1, "action": "augment", "target": "N1.1", "kind": "evidence",
                      "added": "Seen again on 2026-11-06: a cold build failed until the cache was warmed."}])
        out = self.compile(runner)
        self.assertEqual(self.cards(), [existing], "no second card")
        text = existing.read_text(encoding="utf-8")
        self.assertTrue(text.startswith(original.rstrip("\n")), "the text above the section is unchanged")
        self.assertIn("## Added by dreaming", text)
        self.assertIn("lesson compile · evidence", text)
        self.assertIn("a cold build failed", text)
        self.assertEqual(out["projects"][0]["augmented"], ["memory/procedural/warm-the-widget-cache.md"])
        decide = runner.prompts("deciding")[0]
        self.assertIn("AUGMENTABLE", decide)

    def test_a_card_reaches_the_decision_whole_with_its_earlier_additions(self) -> None:
        # The search summary showed only a card's first lines, so a night could
        # not see a case an earlier night had added and added it again.
        existing = self.vault / "memory" / "procedural" / "warm-the-widget-cache.md"
        existing.write_text("---\ntitle: Warm the widget cache\ntype: workflow\n---\n\n"
                            "Warm the cache before building widgets.\n\n## Added by dreaming\n\n"
                            "**2026-11-08 · lesson compile · evidence**\n\nSEEN-ON-THE-NIGHTLY-BUILD.\n",
                            encoding="utf-8")
        plan = {"path": "projects/alpha/plan.md", "title": "Plan", "summary": "PLAN-SUMMARY"}
        self.stage()
        runner = FakeRunner(
            candidates=[_cand()],
            search={"widget": [{"path": "memory/procedural/warm-the-widget-cache.md", "title": "Warm the widget cache",
                                "type": "workflow", "lifecycle": "active", "summary": "TOP-ONLY"}, plan]},
            actions=[])
        self.compile(runner)
        decide = runner.prompts("deciding")[0]
        self.assertIn("SEEN-ON-THE-NIGHTLY-BUILD.", decide)
        self.assertNotIn("TOP-ONLY", decide)
        self.assertNotIn("title: Warm the widget cache", decide, "the frontmatter is left out")
        self.assertIn("PLAN-SUMMARY", decide, "a read-only note is still shown by its summary")

    def test_a_long_card_shows_its_lesson_and_its_newest_additions(self) -> None:
        # Two projects in one night added the same case to a long card: the
        # first one's addition sat past the cut, so the second never saw it.
        existing = self.vault / "memory" / "procedural" / "warm-the-widget-cache.md"
        older = "".join(f"**2026-10-{d:02d} · lesson compile · evidence**\n\nMIDDLE-CASE {'x' * 300}\n\n"
                        for d in range(1, 9))
        existing.write_text("---\ntitle: Warm the widget cache\ntype: workflow\n---\n\n"
                            "THE-LESSON: warm the cache before building widgets.\n\n## Added by dreaming\n\n"
                            + older + "**2026-11-15 · lesson compile · evidence**\n\nNEWEST-CASE.\n",
                            encoding="utf-8")
        self.stage()
        runner = FakeRunner(
            candidates=[_cand()],
            search={"widget": [{"path": "memory/procedural/warm-the-widget-cache.md", "title": "Warm the widget cache",
                                "type": "workflow", "lifecycle": "active", "summary": "TOP-ONLY"}]},
            actions=[])
        self.compile(runner)
        decide = runner.prompts("deciding")[0]
        self.assertIn("THE-LESSON", decide)
        self.assertIn("NEWEST-CASE.", decide)
        self.assertLess(decide.count("x" * 300), 8, "the card is still cut to a bounded size")

    def test_a_long_card_names_every_addition_it_cuts(self) -> None:
        # 11-21: a night added a rule a long card already held in its middle,
        # past the top and before the newest additions the decision sees.
        existing = self.vault / "memory" / "procedural" / "warm-the-widget-cache.md"
        older = "".join(f"**2026-10-{d:02d} · lesson compile · evidence**\n\nMIDDLE-RULE-{d} holds here. "
                        f"{'filler ' * 50}\n\n" for d in range(1, 9))
        existing.write_text("---\ntitle: Warm the widget cache\ntype: workflow\n---\n\n"
                            "THE-LESSON: warm the cache before building widgets.\n\n## Added by dreaming\n\n"
                            + older + "**2026-11-15 · lesson compile · evidence**\n\nNEWEST-CASE.\n",
                            encoding="utf-8")
        self.stage()
        runner = FakeRunner(
            candidates=[_cand()],
            search={"widget": [{"path": "memory/procedural/warm-the-widget-cache.md", "title": "Warm the widget cache",
                                "type": "workflow", "lifecycle": "active"}]},
            actions=[])
        self.compile(runner)
        decide = runner.prompts("deciding")[0]
        for d in range(1, 9):
            self.assertIn(f"MIDDLE-RULE-{d} holds here.", decide)
        self.assertIn("2026-10-04 · evidence: MIDDLE-RULE-4 holds here.", decide)
        self.assertIn("NEWEST-CASE.", decide)
        self.assertLess(decide.count("filler"), 8 * 50, "a cut addition is named, not shown whole")

    def test_a_lesson_is_also_searched_by_its_first_sentence(self) -> None:
        # 11-21: a card held the same procedure in other words, and neither the
        # candidate's query nor its title found it.
        held = self.vault / "memory" / "procedural" / "close-the-arm-job-first.md"
        held.write_text("---\ntitle: Close the ARM job first\ntype: workflow\n---\n\nHELD-PROCEDURE.\n",
                        encoding="utf-8")
        self.stage()
        runner = FakeRunner(
            candidates=[_cand(title="Rip by hand", query="manual rip",
                              lesson="Kill the ripper before a manual read. Then rip.")],
            search={"ripper": [{"path": "memory/procedural/close-the-arm-job-first.md",
                                "title": "Close the ARM job first", "type": "workflow",
                                "lifecycle": "active"}]},
            actions=[])
        self.compile(runner)
        decide = runner.prompts("deciding")[0]
        self.assertIn("HELD-PROCEDURE.", decide)
        self.assertIn("AUGMENTABLE", decide)

    def test_up_to_six_cards_reach_the_decision(self) -> None:
        rows = []
        for i in range(1, 9):
            (self.vault / "memory" / "procedural" / f"card-{i}.md").write_text(
                f"---\ntitle: Card {i}\ntype: workflow\n---\n\nCARD-BODY-{i}.\n", encoding="utf-8")
            rows.append({"path": f"memory/procedural/card-{i}.md", "title": f"Card {i}", "type": "workflow",
                         "lifecycle": "active"})
        self.stage()
        runner = FakeRunner(candidates=[_cand()], search={"widget": rows}, actions=[])
        self.compile(runner)
        decide = runner.prompts("deciding")[0]
        shown = [i for i in range(1, 9) if f"CARD-BODY-{i}." in decide]
        self.assertEqual(shown, [1, 2, 3, 4, 5, 6])

    def test_the_draft_asks_for_one_lesson_per_candidate(self) -> None:
        # Candidates bundled two or three rules from one session, and the
        # decision attached the bundle to a card that held only one of them.
        self.stage()
        runner = FakeRunner(candidates=[])
        self.compile(runner)
        draft = " ".join(runner.prompts("nightly lesson compiler")[0].split())
        self.assertIn("Each candidate is one lesson", draft)
        self.assertIn("Two rules learned in the same session are two candidates", draft)
        self.assertNotIn("fold related notes into one lesson", draft)

    def test_both_prompts_ask_for_plain_english(self) -> None:
        # The draft writes the lesson and the conversation records; the
        # decision writes the card's body and any addition. Both carry the one
        # plain-English definition, and nothing about what is decided changes.
        import plain_english
        self.stage()
        runner = FakeRunner(candidates=[_cand()], actions=[{"candidate": 1, "action": "drop", "why": "known"}])
        self.compile(runner)
        (draft,) = runner.prompts("Draft the durable lessons")
        (decide,) = runner.prompts("You are deciding")
        for prompt in (draft, decide):
            self.assertIn(plain_english.text(), prompt)
        self.assertIn("every title, lesson and outcome in plain English", draft)
        self.assertIn("every title, body and added text in plain English", decide)

    def test_the_decision_keeps_a_second_lesson_out_of_an_addition(self) -> None:
        self.stage()
        existing = self.vault / "memory" / "procedural" / "warm-the-widget-cache.md"
        existing.write_text("---\ntitle: Warm the widget cache\ntype: workflow\n---\n\nWarm it first.\n",
                            encoding="utf-8")
        runner = FakeRunner(
            candidates=[_cand()],
            search={"widget": [{"path": "memory/procedural/warm-the-widget-cache.md", "title": "Warm the widget cache",
                                "type": "workflow", "lifecycle": "active", "summary": "warm first"}]},
            actions=[{"candidate": 1, "action": "augment", "target": "N1.1", "kind": "evidence",
                      "added": "Seen again: a cold build failed."},
                     {"candidate": 1, "action": "new", "title": "Widget logs rotate at midnight", "type": "reference",
                      "body": "The widget log rotates at midnight, so read yesterday's file for a night build."}])
        out = self.compile(runner)
        decide = " ".join(runner.prompts("deciding")[0].split())
        self.assertIn("holds only what belongs to that note's lesson", decide)
        self.assertIn("If a candidate holds a second lesson, give it its own action", decide)
        # The split the prompt asks for is one the writer carries out: both actions land.
        self.assertEqual(out["projects"][0]["augmented"], ["memory/procedural/warm-the-widget-cache.md"])
        self.assertEqual(len(out["projects"][0]["new"]), 1)

    def test_a_correction_names_its_card_for_a_rewrite(self) -> None:
        # An addition cannot change the title or main text above it: a card the
        # 11-18 night corrected kept the old rule in its title.
        for name in ("reserve-unmorph-for-up", "warm-the-widget-cache"):
            (self.vault / "memory" / "semantic" / f"{name}.md").parent.mkdir(parents=True, exist_ok=True)
            (self.vault / "memory" / "semantic" / f"{name}.md").write_text(
                f"---\ntitle: {name}\ntype: convention\n---\n\n{name} body.\n", encoding="utf-8")
        self.stage()
        runner = FakeRunner(
            candidates=[_cand(), _cand(title="Unmorph rule", query="unmorph", mtype="convention",
                                       lesson="Two Down taps unmorph the ball; pushing Up never does.")],
            search={"widget": [{"path": "memory/semantic/warm-the-widget-cache.md", "title": "w",
                                "type": "convention", "lifecycle": "active"}],
                    "unmorph": [{"path": "memory/semantic/reserve-unmorph-for-up.md", "title": "u",
                                 "type": "convention", "lifecycle": "active"}]},
            actions=[{"candidate": 1, "action": "augment", "target": "N1.1", "kind": "evidence",
                      "added": "Another cold build."},
                     {"candidate": 2, "action": "augment", "target": "N2.1", "kind": "correct",
                      "added": "Up never unmorphs now; two Down taps do."}])
        out = self.compile(runner)
        project = out["projects"][0]
        self.assertEqual(len(project["augmented"]), 2)
        self.assertEqual(project["corrected"], ["memory/semantic/reserve-unmorph-for-up.md"])

    CARD = "memory/semantic/reserve-unmorph-for-up.md"

    def corrected_night(self, notes, *, web=""):
        """A night that corrects one card, and what the rewrite call answers."""
        (self.vault / self.CARD).write_text("---\ntitle: Reserve unmorph for Up\ntype: convention\n---\n\n"
                                            "Pushing Up unmorphs the ball. Keep it on one key.\n", encoding="utf-8")
        self.stage()
        runner = FakeRunner(
            candidates=[{**_cand(title="Unmorph rule", query="unmorph", mtype="convention",
                                 lesson="Two Down taps unmorph the ball; pushing Up never does."), "web": web}],
            search={"unmorph": [{"path": self.CARD, "title": "u", "type": "convention", "lifecycle": "active"}]},
            actions=[{"candidate": 1, "action": "augment", "target": "N1.1", "kind": "correct",
                      "added": "Up never unmorphs now; two Down taps do."}])
        runner.notes = notes
        return runner, self.compile(runner)["projects"][0], (self.vault / self.CARD).read_text(encoding="utf-8")

    REWRITE = {"note": 1, "evidence": "Up never unmorphs now; two Down taps do.", "why": "Up no longer does it.",
               "edits": [{"old": "Pushing Up unmorphs the ball.", "new": "Two Down taps unmorph the ball."}],
               "title": "Unmorph with two Down taps"}

    def test_a_correction_rewrites_the_card_above_it(self) -> None:
        _, project, card = self.corrected_night([self.REWRITE])
        self.assertIn('title: "Unmorph with two Down taps"', card)
        self.assertIn("\nTwo Down taps unmorph the ball. Keep it on one key.\n", card)
        self.assertIn("· lesson compile · correct**\n\nUp never unmorphs now", card)
        self.assertEqual([r["note"] for r in project["rewritten"]], [self.CARD])
        self.assertEqual(project["corrected"], [], "a card that reads right needs nobody")

    def test_a_rewrite_that_may_not_land_leaves_the_card_to_a_person(self) -> None:
        _, project, card = self.corrected_night([{**self.REWRITE, "evidence": "The ball was removed altogether."}])
        self.assertIn("Pushing Up unmorphs the ball.", card)
        self.assertEqual(project["corrected"], [self.CARD])
        self.assertEqual(len(project["rewrite_refused"]), 1)

    def test_a_correction_from_the_web_stays_an_addition(self) -> None:
        runner, project, card = self.corrected_night([self.REWRITE], web="that two Down taps do it")
        self.assertEqual(runner.prompts("You keep the notes"), [])
        self.assertIn("Pushing Up unmorphs the ball.", card)
        self.assertEqual(project["corrected"], [self.CARD])

    def test_a_second_augment_joins_the_same_section(self) -> None:
        card = ("---\ntitle: T\ntype: fix\n---\n\nBody.\n\n## Added by dreaming\n\n**2026-10-01 · x**\n\nEarlier.\n"
                "\n## Notes\n\nOperator text below.\n")
        out = lc.with_addition(card, "New evidence.", day="2026-11-07", kind="evidence")
        self.assertEqual(out.count("## Added by dreaming"), 1)
        self.assertLess(out.index("New evidence."), out.index("## Notes"))
        self.assertTrue(out.endswith("Operator text below.\n"))
        self.assertIsNone(lc.with_addition(out, "New evidence.", day="2026-11-08", kind="evidence"),
                          "words the card already holds are not added twice")

    def test_a_read_only_match_is_never_written(self) -> None:
        plan = self.vault / "projects" / "alpha" / "plan.md"
        plan.write_text("# Plan\n", encoding="utf-8")
        self.stage()
        runner = FakeRunner(candidates=[_cand()],
                            search={"widget": [{"path": "projects/alpha/plan.md", "title": "Plan"}]},
                            actions=[{"candidate": 1, "action": "augment", "target": "N1.1", "added": "x"}])
        self.compile(runner)
        self.assertEqual(plan.read_text(encoding="utf-8"), "# Plan\n")
        self.assertEqual(self.cards(), [])

    def test_the_search_is_the_daemons_hybrid_over_the_whole_vault(self) -> None:
        self.stage()
        runner = FakeRunner(candidates=[_cand()], actions=[])
        self.compile(runner)
        searches = [argv for argv, _ in runner.calls if Path(argv[0]).stem == "agentmd"]
        self.assertEqual([argv[-1] for argv in searches],
                         ["widget cold cache", "widgets warm cache", "cold cache makes widget build fail"],
                         "by the model's query, by the candidate's title, and by its lesson's first sentence")
        for argv in searches:
            self.assertIn("hybrid", argv)
            self.assertIn("-question", argv)
            self.assertNotIn("-project", argv, "the search is not narrowed to the project")

    def test_a_card_only_the_title_finds_reaches_the_decision(self) -> None:
        # The first unattended night refiled lessons the vault already held:
        # the model's query missed a card that its title finds.
        self.stage()
        twin = {"path": "memory/procedural/warm-widgets.md", "title": "Widgets need a warm cache",
                "type": "fix", "lifecycle": "active"}
        runner = FakeRunner(candidates=[_cand(query="build failure cold start")],
                            search={"widgets warm": [twin]}, actions=[])
        out = self.compile(runner)
        (decide,) = runner.prompts("You are deciding")
        self.assertIn("memory/procedural/warm-widgets.md", decide)
        (searched,) = out["projects"][0]["searched"]
        self.assertEqual(searched["query"], "build failure cold start")
        self.assertEqual(searched["neighbours"], ["memory/procedural/warm-widgets.md"])

    def test_a_lesson_card_is_not_crowded_out_by_project_files(self) -> None:
        rows = [{"path": f"projects/alpha/lists/l{i}.md", "title": f"List {i}"} for i in range(12)]
        rows.append({"path": "memory/procedural/warm.md", "title": "Warm the cache", "type": "workflow",
                     "lifecycle": "active"})
        runner = FakeRunner(search={"widget": rows})
        ns = lc.search_neighbours("widget cache", vault_root=self.vault, memory_root=self.vault, runner=runner)
        self.assertEqual(len(ns), 6)
        self.assertEqual(ns[0].rel, "memory/procedural/warm.md")
        argv = runner.calls[0][0]
        self.assertGreaterEqual(int(argv[argv.index("-k") + 1]), 24)

    def test_at_most_five_writes_a_project(self) -> None:
        self.stage()
        topics = ["Rsync drops xattrs unless asked", "Plex needs a film refresh", "Go caches test results",
                  "Launchd jobs need an explicit kickstart", "SQLite WAL needs immutable reads",
                  "Squash merges hide ancestry", "Zsh echo eats three equals signs", "Drive mirrors in place"]
        cands = [_cand(title=t, lesson=f"{t}, which cost a morning to learn.", query=t) for t in topics]
        actions = [{"candidate": i + 1, "action": "new", "title": t, "type": "reference",
                    "body": f"{t}, which cost a morning to learn."} for i, t in enumerate(topics)]
        out = self.compile(FakeRunner(candidates=cands, actions=actions))
        self.assertEqual(len(self.cards()), 5)
        self.assertEqual(out["projects"][0]["dropped"], 3)

    def test_a_lesson_two_projects_learned_is_filed_once(self) -> None:
        self.stage("alpha")
        self.stage("beta")
        same = {"action": "new", "title": "Widgets need a warm cache", "type": "fix",
                "body": "A cold cache makes the widget build fail; warm it first."}
        runner = FakeRunner(candidates=[_cand()], actions=[dict(same, candidate=1)])
        self.compile(runner)
        self.assertEqual(len(self.cards()), 1)
        second = runner.prompts("deciding")[1]
        self.assertIn("T1 ", second, "the night's earlier lessons are shown to the next project")

    def test_the_cost_cap_stops_a_call_and_keeps_the_slices(self) -> None:
        self.stage()
        runner = FakeRunner(candidates=[_cand()])
        out = self.compile(runner, settings=lc.Settings(project_cap_usd=0.01))
        self.assertEqual([a for a, _ in runner.calls if a[0] == "claude"], [])
        self.assertEqual(out["projects"][0]["error"], "cost cap reached")
        self.assertEqual(len(self.pending("alpha")), 1, "kept for the next night")

    def test_each_call_gets_what_is_left_as_its_budget(self) -> None:
        self.stage()
        runner = FakeRunner(candidates=[_cand()], cost=0.25)
        self.compile(runner, settings=lc.Settings(project_cap_usd=0.60))
        budgets = [float(a[a.index("--max-budget-usd") + 1]) for a, _ in runner.calls if a[0] == "claude"]
        self.assertEqual(budgets, [0.60, 0.35])

    def test_spend_carries_across_runs_on_the_same_day(self) -> None:
        self.stage()
        self.compile(FakeRunner(candidates=[_cand()], cost=0.30), settings=lc.Settings(project_cap_usd=0.60))
        self.stage()
        runner = FakeRunner(candidates=[_cand()])
        out = self.compile(runner, settings=lc.Settings(project_cap_usd=0.60))
        self.assertEqual([a for a, _ in runner.calls if a[0] == "claude"], [])
        self.assertEqual(out["projects"][0]["error"], "cost cap reached")

    def test_the_run_record_names_the_model_that_answered(self) -> None:
        self.stage()
        out = self.compile(FakeRunner(candidates=[_cand()]))
        (run,) = lc._read_jsonl(lc.state_dir() / "runs.jsonl")
        self.assertEqual((run["model"], run["answered"]), ("sonnet", {"claude-sonnet-5-6": 2}))
        self.assertEqual(out["answered"], run["answered"])

    def test_a_call_that_failed_with_no_reply_was_answered_by_nobody(self) -> None:
        self.stage()
        self.compile(FakeRunner(draft_error=True))
        (run,) = lc._read_jsonl(lc.state_dir() / "runs.jsonl")
        self.assertEqual(run["answered"], {})

    # ── which conversation each lesson came from (task 215 step 1) ──────────

    _S1 = "0a1b2c3d-1111-4000-8000-000000000001"   # made-up session ids
    _S2 = "9f8e7d6c-2222-4000-8000-000000000002"

    def stage_two_sessions(self) -> None:
        for sid, text in ((self._S1, "OPERATOR: the widget failed cold."),
                          (self._S2, "OPERATOR: the gadget needs its port first.")):
            lc._append_jsonl(lc.pending_dir() / "alpha.jsonl", {
                "host": lc.CLAUDE, "session": sid, "project": "alpha", "cwd": "",
                "collected": _NOW.isoformat(), "text": text, "hints": [], "relayed": False})

    def recorded_actions(self) -> list:
        (run,) = lc._read_jsonl(lc.state_dir() / "runs.jsonl")
        (proj,) = run["projects"]
        return proj["actions"]

    def test_every_decision_names_the_sessions_its_lesson_came_from(self) -> None:
        self.stage_two_sessions()
        widget = dict(_cand(), sessions=[self._S1[:8]])
        gadget = dict(_cand(title="Gadget port first", lesson="The gadget needs its port before it starts.",
                            query="gadget port"), sessions=[self._S2[:8]])
        runner = FakeRunner(candidates=[widget, gadget], actions=[
            {"candidate": 1, "action": "new", "title": "Widgets need a warm cache", "type": "fix",
             "body": "A cold cache makes the widget build fail.", "evidence": [], "why": "nothing says it"},
            {"candidate": 2, "action": "drop", "why": "already known"}])
        self.compile(runner)
        acts = self.recorded_actions()
        self.assertEqual([(a["action"], a["sessions"], a["sessions_from"]) for a in acts],
                         [("new", [self._S1], "draft"), ("drop", [self._S2], "draft")])
        # The draft is asked for them; the decision is not, and its prompt is unchanged.
        (draft,) = runner.prompts("Draft the durable lessons")
        self.assertIn('"sessions": ["..."]', draft)
        self.assertIn(f"--- session {self._S1[:8]}", draft)

    def test_a_session_named_only_in_the_evidence_still_counts(self) -> None:
        self.stage_two_sessions()
        cand = dict(_cand(), evidence=[f"session {self._S2[:8]}, the second attempt"])
        self.compile(FakeRunner(candidates=[cand], actions=[{"candidate": 1, "action": "drop", "why": "known"}]))
        (act,) = self.recorded_actions()
        self.assertEqual((act["sessions"], act["sessions_from"]), ([self._S2], "draft"))

    def test_one_lesson_drafted_twice_keeps_both_sessions(self) -> None:
        self.stage_two_sessions()
        first = dict(_cand(), sessions=[self._S1[:8]])
        again = dict(_cand(title="Warm the cache"), sessions=[self._S2[:8]])
        self.compile(FakeRunner(candidates=[first, again],
                                actions=[{"candidate": 1, "action": "drop", "why": "known"}]))
        (act,) = self.recorded_actions()
        self.assertEqual(act["sessions"], [self._S1, self._S2])

    def test_a_lesson_naming_no_session_gets_the_nights_sessions_marked_as_such(self) -> None:
        self.stage_two_sessions()
        cand = dict(_cand(), evidence=["PR 7"], sessions=["deadbeef"])  # names nothing the night read
        self.compile(FakeRunner(candidates=[cand], actions=[
            {"candidate": 1, "action": "drop", "why": "known"},
            {"action": "drop", "why": "no candidate number"}]))
        acts = self.recorded_actions()
        self.assertEqual([(a["sessions"], a["sessions_from"]) for a in acts],
                         [([self._S1, self._S2], "night")] * 2)

    def test_a_failed_call_keeps_the_slices(self) -> None:
        self.stage()
        out = self.compile(FakeRunner(draft_error=True))
        self.assertIn("draft", out["projects"][0]["error"])
        self.assertEqual(len(self.pending("alpha")), 1)

    def test_an_unparseable_draft_is_an_error_not_a_quiet_day(self) -> None:
        self.stage()
        out = self.compile(FakeRunner(draft_text="I could not decide; here are some thoughts."))
        self.assertEqual(out["projects"][0]["error"], "draft: the reply held no JSON")
        self.assertEqual(len(self.pending("alpha")), 1, "kept for the next night")
        (kept,) = (lc.state_dir() / "unparsed").glob("*-alpha-draft.txt")
        self.assertIn("some thoughts", kept.read_text(encoding="utf-8"))

    def test_a_reply_about_shell_code_still_parses(self) -> None:
        # A raw newline inside a string and a backslash before `$` or `(` are
        # what strict JSON refuses; a lesson about a shell is full of both.
        raw = '{"candidates": [{"title": "Quote it", "lesson": "Use \\$HOME and \\(x\\)\nnot a pair: \\\\ ok"}]}'
        data = lc.parse_json_reply(raw)
        self.assertEqual(data["candidates"][0]["title"], "Quote it")
        self.assertIn("\\$HOME", data["candidates"][0]["lesson"])
        self.assertEqual(lc.parse_json_reply("```json\n{\"candidates\": []}\n```"), {"candidates": []})
        self.assertIsNone(lc.parse_json_reply("no object at all"))

    def test_dry_run_writes_nothing(self) -> None:
        self.stage()
        runner = FakeRunner(candidates=[_cand()], actions=[{"candidate": 1, "action": "new", "title": "T",
                                                            "type": "fix", "body": "B."}])
        out = self.compile(runner, dry_run=True)
        self.assertEqual(self.cards(), [])
        self.assertEqual(out["projects"][0]["new"], ["T"])
        self.assertEqual(len(self.pending("alpha")), 1)

    def test_the_days_commits_prs_and_traces_reach_the_draft(self) -> None:
        self.stage()
        trace = self.vault / "memory" / "episodic" / "2026-11-07-x.md"
        trace.write_text("---\ntitle: Fix the widget\nday: 2026-11-07\nproject: alpha\nsession: s\n---\n\n"
                         "## Asked\n\nFix the widget build.\n\n## Outcome\n\nWarmed the cache; green.\n",
                         encoding="utf-8")
        runner = FakeRunner(candidates=[])
        runner.git_log = "abc1234 2026-11-07 Warm the cache before the widget build\n"
        self.compile(runner)
        draft = runner.prompts("Draft the durable lessons")[0]
        self.assertIn("commit abc1234", draft)
        self.assertIn("merged PR example/alpha#7", draft)
        self.assertIn("Warmed the cache; green.", draft)

    # Task 203: the draft names each session too, and the night writes that
    # title and outcome into the session's trace.

    def _trace(self, sid: str, title: str) -> Path:
        import episodic_trace as et
        trace = et.Trace(when=date(2026, 11, 7), session_id=sid, title=title, asked=title,
                         touched=["memory/semantic/a.md"], recalled=["memory/semantic/a.md"],
                         outcome="The last thing the assistant said.", project="alpha")
        return self.vault / et.write_trace(self.vault, trace)

    def test_the_draft_names_each_session_and_its_trace_takes_the_summary(self) -> None:
        sid = "1a2b3c4d-0000-0000-0000-000000000000"
        lc._append_jsonl(lc.pending_dir() / "alpha.jsonl", {
            "host": lc.CLAUDE, "session": sid, "project": "alpha", "cwd": "", "collected": _NOW.isoformat(),
            "text": "OPERATOR: the widget failed cold.", "hints": [], "relayed": False})
        path = self._trace(sid, "Run task 7, \"Fix the widget\", at `/srv/projects/alpha/tasks/007`")
        reply = {"candidates": [], "sessions": [
            {"session": "1a2b3c4d", "title": "Fix the cold widget build",
             "outcome": "The widget builds cold now. The cache is warmed first; nothing is open."},
            {"session": "ffffffff", "title": "A session the night never read", "outcome": "x"}]}
        runner = FakeRunner(draft_text=json.dumps(reply))
        out = self.compile(runner)
        draft = runner.prompts("Draft the durable lessons")[0]
        self.assertIn('--- session 1a2b3c4d (claude-code) titled "Run task 7', draft)
        self.assertIn('"sessions": [', draft)
        text = path.read_text(encoding="utf-8")
        self.assertIn('title: "Fix the cold widget build"', text)
        self.assertIn("## Outcome\n\nThe widget builds cold now. The cache is warmed first; nothing is open.\n", text)
        self.assertIn(f"summarized: {_NOW.astimezone().date().isoformat()}\n", text)
        self.assertEqual(out["projects"][0]["summarized"], [path.relative_to(self.vault).as_posix()])
        self.assertEqual(len(list((self.vault / "memory" / "episodic").glob("*.md"))), 1,
                         "an id the night did not read wrote nothing")

    def test_a_dry_run_names_the_traces_it_would_summarize_and_writes_none(self) -> None:
        sid = "1a2b3c4d-0000-0000-0000-000000000000"
        lc._append_jsonl(lc.pending_dir() / "alpha.jsonl", {
            "host": lc.CLAUDE, "session": sid, "project": "alpha", "cwd": "", "collected": _NOW.isoformat(),
            "text": "OPERATOR: the widget failed cold.", "hints": [], "relayed": False})
        path = self._trace(sid, "go")
        before = path.read_text(encoding="utf-8")
        reply = {"candidates": [], "sessions": [{"session": "1a2b3c4d", "title": "T", "outcome": "O."}]}
        out = self.compile(FakeRunner(draft_text=json.dumps(reply)), dry_run=True)
        self.assertEqual(out["projects"][0]["summarized"], [path.relative_to(self.vault).as_posix()])
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_a_draft_with_no_sessions_changes_no_trace(self) -> None:
        sid = "1a2b3c4d-0000-0000-0000-000000000000"
        lc._append_jsonl(lc.pending_dir() / "alpha.jsonl", {
            "host": lc.CLAUDE, "session": sid, "project": "alpha", "cwd": "", "collected": _NOW.isoformat(),
            "text": "OPERATOR: the widget failed cold.", "hints": [], "relayed": False})
        path = self._trace(sid, "go")
        before = path.read_text(encoding="utf-8")
        out = self.compile(FakeRunner(candidates=[]))
        self.assertEqual(path.read_text(encoding="utf-8"), before)
        self.assertEqual(out["projects"][0]["summarized"], [])

    def test_relayed_turns_carry_the_trust_rule(self) -> None:
        self.stage(text="RELAYED (not the operator; counts only if the agent checked or acted on it): X is true.")
        runner = FakeRunner(candidates=[])
        self.compile(runner)
        draft = runner.prompts("Draft the durable lessons")[0]
        self.assertIn("RELAYED (not the operator", draft)
        self.assertIn("counts only if", draft.split("=== INPUTS ===")[0])

    def test_the_claude_call_shape(self) -> None:
        argv = lc.claude_argv("sonnet", 0.6)
        self.assertEqual(argv[:4], ["claude", "-p", "--model", "sonnet"])
        self.assertIn("--no-session-persistence", argv)
        self.assertIn("--tools=", argv)
        self.assertEqual(json.loads(argv[argv.index("--settings") + 1]), {"disableAllHooks": True})
        # The user's settings carry the operator's global CLAUDE.md into the call.
        self.assertIn("--setting-sources", argv)
        sources = argv[argv.index("--setting-sources") + 1].split(",")
        self.assertNotIn("user", [s.strip() for s in sources])
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "0.60")


# ── auto-memory ───────────────────────────────────────────────────────────────

class TestAutomemory(_Base):
    def note(self, folder: str, name: str, text: str) -> Path:
        d = self.claude / folder / "memory"
        d.mkdir(parents=True, exist_ok=True)
        p = d / name
        p.write_text(text, encoding="utf-8")
        return p

    def test_a_memory_write_is_queued_and_nothing_else_is(self) -> None:
        p = self.note("-x", "lesson.md", "x")
        self.assertTrue(lc.note_automemory({"tool_input": {"file_path": str(p)}}))
        self.assertFalse(lc.note_automemory({"tool_input": {"file_path": str(p.parent / "MEMORY.md")}}))
        self.assertFalse(lc.note_automemory({"tool_input": {"file_path": str(self.root / "src" / "a.md")}}))
        queue = lc._read_jsonl(lc.automemory_queue())
        self.assertEqual([q["path"] for q in queue], [str(p)])
        self.assertEqual(self.cards(), [], "the hook files nothing")

    def test_a_queued_note_reaches_its_projects_compile(self) -> None:
        folder = session_binding.host_folder_name(str(self.repo))
        p = self.note(folder, "warm-cache.md", "Warm the widget cache before a build.")
        lc.note_automemory({"tool_input": {"file_path": str(p)}})
        runner = FakeRunner(candidates=[])
        self.compile(runner)
        draft = runner.prompts("Draft the durable lessons")[0]
        self.assertIn("project `alpha`", draft)
        self.assertIn("Warm the widget cache before a build.", draft)
        self.assertEqual(lc._read_jsonl(lc.automemory_queue()), [], "consumed once compiled")

    def test_the_hook_queues_what_the_compile_reads(self) -> None:
        p = self.note("-x", "lesson.md", "x")
        env = {**os.environ, "AGENTM_INSTALL_PREFIX": str(self.root / "no-prefix"), "AGENTM_HOME": str(_REPO)}
        r = go_hook.run("automemory-note", {"session_id": "s", "tool_name": "Write",
                                            "tool_input": {"file_path": str(p)}}, env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([q["path"] for q in lc._read_jsonl(lc.automemory_queue())], [str(p)])
        r = go_hook.run("automemory-note", {"tool_name": "Write", "tool_input": {"file_path": str(self.root / "a.py")}}, env)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual(len(lc._read_jsonl(lc.automemory_queue())), 1)

    def test_the_backfill_folds_every_note_once(self) -> None:
        folder = session_binding.host_folder_name(str(self.repo))
        self.note(folder, "a.md", "Note A about widgets.")
        self.note(folder, "b.md", "Note B about caches.")
        self.note(folder, "MEMORY.md", "- index")
        runner = FakeRunner(candidates=[])
        out = lc.backfill_automemory(memory_root=self.vault, runner=runner, settings=lc.Settings(), now=_NOW)
        (rep,) = out["projects"]
        self.assertEqual((rep["project"], rep["notes"]), ("alpha", 2))
        draft = runner.prompts("Draft the durable lessons")[0]
        self.assertIn("Note A about widgets.", draft)
        self.assertNotIn("- index", draft)
        again = lc.backfill_automemory(memory_root=self.vault, runner=FakeRunner(), now=_NOW)
        self.assertEqual(again["skipped"], "already run")

    def test_a_backfill_the_cap_stops_is_finished_next_time(self) -> None:
        self.note(session_binding.host_folder_name(str(self.repo)), "a.md", "Note A about widgets.")
        stopped = lc.backfill_automemory(memory_root=self.vault, runner=FakeRunner(candidates=[]),
                                         settings=lc.Settings(night_cap_usd=0.01), now=_NOW)
        self.assertEqual(stopped["projects"][0]["error"], "cost cap reached")
        runner = FakeRunner(candidates=[])
        again = lc.backfill_automemory(memory_root=self.vault, runner=runner, settings=lc.Settings(), now=_NOW)
        self.assertEqual([r["project"] for r in again["projects"]], ["alpha"])
        self.assertEqual(len(runner.prompts("Draft the durable lessons")), 1)


# ── Antigravity ───────────────────────────────────────────────────────────────

class TestAntigravity(_Base):
    ROWS = [
        {"step_index": "0", "source": "USER_EXPLICIT", "type": "USER_INPUT",
         "content": "<USER_REQUEST>\nFix the build." + " It fails on the widget step." * 30 + "\n</USER_REQUEST>"},
        {"step_index": "1", "source": "MODEL", "type": "PLANNER_RESPONSE", "content": "Looking.",
         "tool_calls": [{"name": "run_command", "args": {"CommandLine": "make", "Cwd": None}}]},
        {"step_index": "2", "source": "MODEL", "type": "GENERIC",
         "content": "The command exited with code 2.\nOutput:\nAGY-TOOL-OUTPUT"},
        {"step_index": "3", "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "content": "system noise"},
    ]

    def rows(self, cwd: str) -> list:
        rows = json.loads(json.dumps(self.ROWS))
        rows[1]["tool_calls"][0]["args"]["Cwd"] = cwd
        return rows

    def test_agy_rows_condense_and_map_by_their_cwd(self) -> None:
        self.agy_transcript("a1", self.rows(str(self.repo)))
        self.collect()
        (rec,) = self.pending("alpha")
        self.assertEqual(rec["host"], lc.AGY)
        self.assertIn("REQUESTER", rec["text"])
        self.assertIn("Fix the build.", rec["text"])
        self.assertIn("  > run_command: make", rec["text"])
        self.assertIn("  ! error: The command exited with code 2.", rec["text"])
        self.assertNotIn("system noise", rec["text"])
        marks = lc.load_bookmarks()
        self.assertIn(f"{lc.AGY}:a1", marks)

    def test_the_nights_own_digest_calls_are_not_read_back(self) -> None:
        # Every `agy -p` leaves a transcript. A digest call's conversation is
        # the night's own output: staging it would digest it again the next
        # night, and every night after.
        own = self.rows(str(self.repo))
        own[0]["content"] = "<USER_REQUEST>\n" + lc.AGY_DIGEST_PROMPT + "REQUESTER: Fix the build.\n</USER_REQUEST>"
        self.agy_transcript("d1", own)
        self.agy_transcript("a1", self.rows(str(self.repo)))
        self.collect()
        self.assertEqual([r["session"] for r in self.pending("alpha")], ["a1"])
        self.assertIn(f"{lc.AGY}:d1", lc.load_bookmarks())

    def list_as_scripted(self, *sids, at=_NOW) -> None:
        (lc.state_dir()).mkdir(parents=True, exist_ok=True)
        with open(lc.state_dir() / lc.SCRIPTED_LEDGER, "a", encoding="utf-8") as f:
            for sid in sids:
                f.write(json.dumps({"conversation": sid, "at": at.isoformat()}) + "\n")

    def test_a_conversation_a_script_opened_is_not_staged(self) -> None:
        # 11-22: 185 of 206 waiting slices were code reviews and prose passes
        # that scripts ran through `agy -p`; the calling session records them.
        self.agy_transcript("r1", self.rows(str(self.repo)))
        self.agy_transcript("a1", self.rows(str(self.repo)))
        self.list_as_scripted("r1")
        self.collect()
        self.assertEqual([r["session"] for r in self.pending("alpha")], ["a1"])
        self.assertIn(f"{lc.AGY}:r1", lc.load_bookmarks(), "its mark moves, so it is not read again")

    def test_a_scripted_conversation_carried_on_by_hand_is_read(self) -> None:
        rows = self.rows(str(self.repo))
        rows.append({"step_index": "4", "source": "USER_EXPLICIT", "type": "USER_INPUT",
                     "content": "<USER_REQUEST>\nWhy did that fail?\n</USER_REQUEST>"})
        self.agy_transcript("r1", rows)
        self.list_as_scripted("r1")
        self.collect()
        self.assertEqual([r["session"] for r in self.pending("alpha")], ["r1"])

    def test_the_list_forgets_conversations_after_two_weeks(self) -> None:
        self.list_as_scripted("old", at=_NOW - timedelta(days=lc.SCRIPTED_KEEP_DAYS + 1))
        self.list_as_scripted("new")
        self.assertEqual(lc.scripted_agy(_NOW), {"new"})
        ledger = (lc.state_dir() / lc.SCRIPTED_LEDGER).read_text(encoding="utf-8")
        self.assertNotIn('"old"', ledger)

    def image_rows(self) -> list:
        rows = self.rows(str(self.repo))
        rows[0]["content"] = ("<USER_REQUEST>\nGenerate exactly one image with the generate_image tool."
                              + " A quiet harbour at dusk." * 30 + "\n</USER_REQUEST>")
        rows[1]["tool_calls"] = [{"name": "generate_image", "args": {"Prompt": "harbour"}}]
        return rows

    def test_a_conversation_opened_to_make_an_image_is_not_staged(self) -> None:
        # A script rendering images one conversation at a time left a hundred
        # of these a night, and they took every digest from the real work.
        self.agy_transcript("i1", self.image_rows())
        self.agy_transcript("a1", self.rows(str(self.repo)))
        report = self.collect()
        self.assertEqual(report["staged"], 1)
        self.assertEqual([r["session"] for r in self.pending("alpha")], ["a1"])
        self.assertIn(f"{lc.AGY}:i1", lc.load_bookmarks())

    def test_a_later_slice_of_an_image_conversation_is_not_staged(self) -> None:
        # The request sits above the mark; the rows past it are tool calls only.
        p = self.agy_transcript("i1", self.image_rows())
        self.collect()
        with open(p, "a", encoding="utf-8") as f:
            f.write(_lines([{"step_index": "4", "source": "MODEL", "type": "PLANNER_RESPONSE",
                             "content": "Retrying." * 100,
                             "tool_calls": [{"name": "generate_image", "args": {"Prompt": "harbour"}}]}]))
        report = self.collect()
        self.assertEqual(report["staged"], 0)
        self.assertEqual(self.pending("alpha"), [])

    def test_an_image_subagent_conversation_is_not_staged(self) -> None:
        # A subagent's conversation has no request: its brief is a system message.
        rows = [{"step_index": "0", "source": "SYSTEM", "type": "SYSTEM_MESSAGE",
                 "content": "Call generate_image once with this prompt: a quiet harbour."},
                *self.image_rows()[1:3]]
        self.agy_transcript("s1", rows)
        self.assertEqual(self.collect()["staged"], 0)

    HOOK_ROW = {"step_index": "0", "source": "SYSTEM_SDK", "type": "SYSTEM_MESSAGE",
                "content": "The following is a <SYSTEM_MESSAGE> not actually sent by the user.\n\n"
                           "<SYSTEM_MESSAGE>\nThe following system message was injected by a "
                           "SessionStart hook:\n# Memory\nRemembered notes."}

    def helper_rows(self, brief: str, *calls: str) -> list:
        rows = self.rows(str(self.repo))
        hook = dict(self.HOOK_ROW)
        rows[0] = {"step_index": "0", "source": "SYSTEM_SDK", "type": "SYSTEM_MESSAGE", "content": brief}
        rows[1]["tool_calls"] += [{"name": c, "args": {}} for c in calls]
        return [hook, *rows[:3]]

    def test_a_helper_that_calls_the_image_tool_is_not_staged(self) -> None:
        # Briefs say "remake this texture" as often as they name the tool; a
        # memory hook's message comes first, and it is not the brief.
        self.agy_transcript("s1", self.helper_rows(
            "Remake this 1994 texture as a modern material.", "generate_image"))
        self.agy_transcript("a1", self.rows(str(self.repo)))
        self.assertEqual(self.collect()["staged"], 1)
        self.assertEqual([r["session"] for r in self.pending("alpha")], ["a1"])

    def test_a_helper_briefed_to_make_an_image_is_not_staged_behind_a_hook_message(self) -> None:
        # The helper failed before it drew anything; its brief still says why it ran.
        self.agy_transcript("s1", self.helper_rows("Call generate_image once: a quiet harbour."))
        self.assertEqual(self.collect()["staged"], 0)

    def test_a_helper_doing_other_work_is_staged_when_the_hook_message_names_the_tool(self) -> None:
        rows = self.helper_rows("Fix the build and report back.")
        rows[0]["content"] += "\nA note about the generate_image tool."
        self.agy_transcript("s1", rows)
        self.assertEqual(self.collect()["staged"], 1)
        self.assertEqual([r["session"] for r in self.pending("alpha")], ["s1"])

    def test_work_that_makes_an_image_along_the_way_is_still_staged(self) -> None:
        rows = self.rows(str(self.repo))
        rows[1]["tool_calls"].append({"name": "generate_image", "args": {"Prompt": "icon"}})
        self.agy_transcript("a1", rows)
        self.collect()
        self.assertEqual([r["session"] for r in self.pending("alpha")], ["a1"])

    def test_a_newer_agy_maps_by_the_paths_it_reads(self) -> None:
        # A newer agy records no Cwd: the workspace shows only in the paths its
        # file tools read and edit. The majority project wins.
        rows = json.loads(json.dumps(self.ROWS))
        rows[1]["tool_calls"] = [
            {"name": "read_file", "args": {"Path": str(self.repo / "README.md")}},
            {"name": "edit_file", "args": {"Path": str(self.repo / "src" / "a.py"), "Target": "x"}},
            {"name": "read_file", "args": {"Path": str(self.root / "elsewhere" / "notes.md")}},
        ]
        self.agy_transcript("a3", rows)
        self.collect()
        (rec,) = self.pending("alpha")
        self.assertFalse(rec["relayed"])
        self.assertIn("  > read_file: ", rec["text"])

    def test_a_scratch_folder_conversation_is_relayed(self) -> None:
        folder = session_binding.host_folder_name(str(self.repo))
        self.agy_transcript("a2", self.rows(f"/private/tmp/claude-501/{folder}/sess/scratchpad"))
        self.collect()
        (rec,) = self.pending("alpha")
        self.assertTrue(rec["relayed"])
        self.assertIn("RELAYED", rec["text"])

    def test_dry_until_enabled(self) -> None:
        self.agy_transcript("a1", self.rows(str(self.repo)))
        self.collect()
        runner = FakeRunner(candidates=[])
        out = self.compile(runner)
        self.assertEqual(runner.prompts("Draft the durable lessons"), [], "no compile from agy while dry")
        self.assertEqual(out["agy_digests"], 1)
        (dry,) = lc._read_jsonl(lc.state_dir() / "agy-dry" / f"{out['day']}.jsonl")
        self.assertEqual(dry["model"], "Gemini 3.9 Flash (Medium)", "the newest Flash agy serves")
        self.assertIn("adding Y fixed it", dry["digest"])
        digest_call = next(a for a, _ in runner.calls if a[:2] == ["agy", "-p"])
        self.assertIn("Fix the build.", digest_call[2])
        self.assertEqual(self.cards(), [])

    def test_enabled_feeds_the_digest_to_the_compile(self) -> None:
        self.agy_transcript("a1", self.rows(str(self.repo)))
        self.collect()
        runner = FakeRunner(candidates=[])
        self.compile(runner, settings=lc.Settings(agy_enabled=True))
        draft = runner.prompts("Draft the durable lessons")[0]
        self.assertIn("adding Y fixed it", draft)
        self.assertNotIn("AGY-TOOL-OUTPUT", draft)

    def test_a_probe_is_dropped_without_a_digest(self) -> None:
        rows = [{"step_index": "0", "source": "USER_EXPLICIT", "type": "USER_INPUT",
                 "content": "Reply with the single word ok."},
                {"step_index": "1", "source": "MODEL", "type": "PLANNER_RESPONSE", "content": "ok",
                 "tool_calls": [{"name": "run_command", "args": {"CommandLine": "true", "Cwd": str(self.repo)}}]}]
        self.agy_transcript("p1", rows)
        self.collect()
        runner = FakeRunner(candidates=[])
        out = self.compile(runner, settings=lc.Settings(agy_enabled=True))
        self.assertEqual([a for a, _ in runner.calls if a[0] == "agy"], [])
        self.assertEqual(out["agy_digests"], 0)
        self.assertEqual(self.pending("alpha"), [])

    def test_past_the_nightly_limit_agy_slices_wait(self) -> None:
        for i in range(3):
            self.agy_transcript(f"n{i}", self.rows(str(self.repo)))
        self.collect()
        with mock.patch.object(lc, "AGY_FALLBACK_LIMIT", 2):
            self.compile(FakeRunner(candidates=[]), settings=lc.Settings(agy_enabled=True))
        self.assertEqual(len(self.pending("alpha")), 1, "the third waits for the next night")

    def test_a_failed_digest_waits_for_the_next_night(self) -> None:
        self.agy_transcript("t1", self.rows(str(self.repo)))
        self.collect()

        class TimingOut(FakeRunner):
            def __call__(self, argv, input_text=None, cwd=None, timeout=60, env=None):
                if argv[:2] == ["agy", "-p"]:
                    self.calls.append((list(argv), input_text))
                    return 0, "", "error: print timeout after 3m0s with the turn still in progress"
                return super().__call__(argv, input_text, cwd, timeout, env)

        self.compile(TimingOut(candidates=[]), settings=lc.Settings(agy_enabled=True))
        (kept,) = self.pending("alpha")
        self.assertEqual(kept["session"], "t1")
        runner = FakeRunner(candidates=[])
        self.compile(runner, settings=lc.Settings(agy_enabled=True),
                     now=_NOW + timedelta(days=1))
        self.assertIn("adding Y fixed it", runner.prompts("Draft the durable lessons")[0])
        self.assertEqual(self.pending("alpha"), [])

    def stage(self, project: str, session: str, collected: datetime, *, relayed: bool = False) -> None:
        rec = {"host": lc.AGY, "project": project, "session": session, "cwd": "", "hints": [],
               "relayed": relayed, "collected": collected.isoformat(timespec="seconds"),
               "text": f"REQUESTER: work in {session}." + " It fails on the widget step." * 30}
        lc._append_jsonl(lc.pending_dir() / f"{project}.jsonl", rec)

    def test_operator_slices_are_digested_ahead_of_older_relayed_slices(self) -> None:
        self.stage("general", "relayed-old", _NOW - timedelta(days=2), relayed=True)
        self.stage("agentm", "operator-new", _NOW - timedelta(hours=1), relayed=False)
        runner = FakeRunner(candidates=[])
        with mock.patch.object(lc, "AGY_FALLBACK_LIMIT", 1):
            out = self.compile(runner, settings=lc.Settings(agy_enabled=True))
        (digest_call,) = [a for a, _ in runner.calls if a[:2] == ["agy", "-p"]]
        self.assertIn("work in operator-new.", digest_call[2])
        self.assertEqual(out["pending"], {"general": 1})

    def test_the_oldest_slice_is_digested_first_whatever_its_project(self) -> None:
        # 2026-11-08: a busy project early in the alphabet took the whole
        # allowance two nights running, and a later project's slice was never
        # digested at all.
        self.stage("aardvark", "busy1", _NOW - timedelta(hours=1))
        self.stage("aardvark", "busy2", _NOW - timedelta(hours=1))
        self.stage("zeta", "quiet", _NOW - timedelta(days=1))
        runner = FakeRunner(candidates=[])
        with mock.patch.object(lc, "AGY_FALLBACK_LIMIT", 1):
            out = self.compile(runner, settings=lc.Settings(agy_enabled=True))
        (digest_call,) = [a for a, _ in runner.calls if a[:2] == ["agy", "-p"]]
        self.assertIn("work in quiet.", digest_call[2])
        self.assertEqual(out["pending"], {"aardvark": 2})
        self.assertEqual([r["session"] for r in self.pending("aardvark")], ["busy1", "busy2"])

    def test_a_digest_that_keeps_failing_is_dropped_and_reported(self) -> None:
        self.stage("alpha", "t3", _NOW)

        class TimingOut(FakeRunner):
            def __call__(self, argv, input_text=None, cwd=None, timeout=60, env=None):
                if argv[:2] == ["agy", "-p"]:
                    return 0, "", "error: print timeout after 3m0s with the turn still in progress"
                return super().__call__(argv, input_text, cwd, timeout, env)

        for night in range(lc.AGY_MAX_ATTEMPTS):
            out = self.compile(TimingOut(candidates=[]), settings=lc.Settings(agy_enabled=True),
                               now=_NOW + timedelta(hours=night * 20))
            if night < lc.AGY_MAX_ATTEMPTS - 1:
                self.assertEqual(self.pending("alpha")[0]["attempts"], night + 1)
                self.assertEqual(out["dropped"], [])
        self.assertEqual(self.pending("alpha"), [])
        (drop,) = out["dropped"]
        self.assertEqual((drop["project"], drop["session"]), ("alpha", "t3"))
        self.assertTrue(drop["why"].startswith(f"digest failed {lc.AGY_MAX_ATTEMPTS} times: "), drop["why"])
        last = lc._read_jsonl(lc.state_dir() / "runs.jsonl")[-1]
        self.assertEqual(last["dropped"], out["dropped"])

    def test_a_slice_past_its_days_is_dropped_and_reported(self) -> None:
        self.stage("alpha", "old", _NOW - timedelta(days=lc.PENDING_MAX_DAYS + 1))
        out = self.compile(FakeRunner(candidates=[]), settings=lc.Settings(agy_enabled=True))
        self.assertEqual([(d["session"], d["why"]) for d in out["dropped"]],
                         [("old", f"waited over {lc.PENDING_MAX_DAYS} days")])
        self.assertEqual(self.pending("alpha"), [])

    def test_a_nothing_durable_digest_is_not_retried(self) -> None:
        self.agy_transcript("t2", self.rows(str(self.repo)))
        self.collect()
        self.compile(FakeRunner(candidates=[], digest="NOTHING DURABLE"), settings=lc.Settings(agy_enabled=True))
        self.assertEqual(self.pending("alpha"), [])

    def test_the_digest_call_turns_recall_off(self) -> None:
        seen = {}

        def runner(argv, input_text=None, cwd=None, timeout=60, env=None):
            seen["env"] = env
            return 0, "digest", ""
        lc.digest_agy("x", model="m", runner=runner)
        self.assertEqual(seen["env"]["AGENTM_AGY_RECALL"], "off")

    # ── an answer agy cuts short (task 235, G22) ──

    CUT = "The run failed on the lock. The fix is a truncation bug on literal `"
    WHOLE = "The run failed on the lock. Clearing it fixed the run."

    def test_an_answer_that_stops_short_is_told_from_a_finished_one(self) -> None:
        finished = [self.WHOLE, "It asked for `--force`.", 'It said "stop."', "Run it (see the log).",
                    "The rule: **never guess.**", "It wrote a `<thought>` tag into the note.",
                    "Run:\n\n```sh\npytest -q\n```", "NOTHING DURABLE", "**NOTHING DURABLE**",
                    "A probe only.\n\nNOTHING DURABLE",
                    "A banned list (`< > \\``) was checked.\n\nAll passed.", "The test asserted `a<b` and passed.",
                    '```python\nsep = "`"\n```\nThis fixed the parser.', "```python\nassert a<b\n```\nThe check passed.",
                    "The parser stripped ` ``` ` fences.", "A stray ``` marker.\n\nThe fix ignored it.",
                    "The guard checks a<b.", "A banned list (`< > \\``) was checked.", "It escaped `` ` `` in the prompt.",
                    "The path ends with `C:\\`.", "The regex matched `\\`."]
        short = [self.CUT, "The run failed on the", "Always run it first. **", "It stopped at a.b. <thought",
                 "Done. `", "```\nfirst.\n\nsecond.", "As follows:", "It printed `a.\nb",
                 "The note said NOTHING DURABLE", "```sh\necho hi\nNOTHING DURABLE", "Run:\n\n```sh\necho hi\n``` and then <thought",
                 "```sh\necho a\n```python\nx = 1."]
        for text in finished:
            self.assertFalse(lc.agy_answer_cut(text), repr(text))
        for text in short:
            self.assertTrue(lc.agy_answer_cut(text), repr(text))

    def answers(self, *answers):
        """A runner that gives `answers` in turn: a string is agy's output, an
        exception is raised, and a tuple is the whole result."""
        left, calls = list(answers), []

        def runner(argv, input_text=None, cwd=None, timeout=60, env=None):
            calls.append(argv)
            a = left.pop(0)
            if isinstance(a, Exception):
                raise a
            return a if isinstance(a, tuple) else (0, a, "")
        return runner, calls

    def test_a_cut_digest_is_asked_for_once_more(self) -> None:
        for first, second, want, cut, asked in (
                (self.WHOLE, None, self.WHOLE, False, 1),
                (self.CUT, self.WHOLE, self.WHOLE, False, 2),
                (self.CUT, self.CUT + "more and `", self.CUT + "more and `", True, 2),
                (self.CUT, "Short and", self.CUT, True, 2),
                (self.CUT, (1, "", "error: quota"), self.CUT, True, 2),
                (self.CUT, (0, " ", ""), self.CUT, True, 2),
                (self.CUT, TimeoutError(), self.CUT, True, 2)):
            with self.subTest(second=second, first=first):
                runner, calls = self.answers(*[a for a in (first, second) if a is not None])
                d = lc.digest_agy("x", model="m", runner=runner)
                self.assertEqual((d.text, d.cut, d.error, len(calls)), (want.strip(), cut, "", asked))

    def test_a_first_call_that_fails_is_not_asked_again(self) -> None:
        runner, calls = self.answers((1, "", "error: quota"))
        d = lc.digest_agy("x", model="m", runner=runner)
        self.assertEqual((d.error, d.cut, len(calls)), ("error: quota", False, 1))

    def test_a_digest_still_cut_is_used_and_recorded(self) -> None:
        self.stage("alpha", "t1", _NOW)
        cut = self.CUT

        class CutShort(FakeRunner):
            def __call__(self, argv, input_text=None, cwd=None, timeout=60, env=None):
                if argv[:2] == ["agy", "-p"]:
                    self.calls.append((list(argv), input_text))
                    return 0, cut, ""
                return super().__call__(argv, input_text, cwd, timeout, env)

        runner = CutShort(candidates=[])
        out = self.compile(runner, settings=lc.Settings(agy_enabled=True))
        self.assertEqual(len([a for a, _ in runner.calls if a[:2] == ["agy", "-p"]]), 2)
        self.assertEqual((out["agy_digests"], out["agy_cut"], out["agy_error"]), (1, 1, ""))
        self.assertIn(cut, runner.prompts("Draft the durable lessons")[0])
        self.assertEqual(self.pending("alpha"), [], "a cut digest does not leave the slice waiting")
        self.assertEqual(lc._read_jsonl(lc.state_dir() / "runs.jsonl")[-1]["agy_cut"], 1)
        (dry,) = lc._read_jsonl(next((lc.state_dir() / "agy-dry").glob("*.jsonl")))
        self.assertTrue(dry["cut"])

    # ── a dropped slice can be queued again (task 219) ──

    def drop_run(self, at, *sessions) -> None:
        lc._append_jsonl(lc.state_dir() / "runs.jsonl", {
            "at": at.isoformat(timespec="seconds"), "projects": [],
            "dropped": [{"project": "alpha", "host": lc.AGY, "session": sid, "collected": "",
                         "why": "digest failed 3 times: error"} for sid in sessions]})

    def test_requeue_rebuilds_a_dropped_slice_from_its_transcript(self) -> None:
        self.agy_transcript("a1", self.rows(str(self.repo)))
        self.collect()
        (lc.pending_dir() / "alpha.jsonl").unlink()  # the night dropped it
        self.drop_run(_NOW - timedelta(days=10), "old1")
        self.drop_run(_NOW - timedelta(days=1), "a1", "gone")
        since = (_NOW - timedelta(days=2)).date().isoformat()
        out = lc.requeue_dropped(memory_root=self.vault, since=since, now=_NOW)
        self.assertEqual([e["session"] for e in out["queued"]], ["a1"])
        self.assertEqual([(e["session"], e["why"]) for e in out["lost"]], [("gone", "its transcript is gone")])
        (rec,) = self.pending("alpha")
        self.assertEqual((rec["session"], rec.get("attempts"), rec["requeued"]), ("a1", None, True))
        self.assertEqual(rec["collected"], _NOW.isoformat(timespec="seconds"), "a full window from now")
        again = lc.requeue_dropped(memory_root=self.vault, since=since, now=_NOW)
        self.assertEqual((again["queued"], [e["session"] for e in again["pending_already"]]), ([], ["a1"]))
        self.assertEqual(len(self.pending("alpha")), 1)

    def test_requeue_moves_the_bookmark_so_collect_stages_nothing_twice(self) -> None:
        path = self.agy_transcript("a1", self.rows(str(self.repo)))
        self.collect()
        (lc.pending_dir() / "alpha.jsonl").unlink()
        with path.open("a", encoding="utf-8") as f:  # the conversation carries on
            f.write(_lines(self.rows(str(self.repo))))
        self.drop_run(_NOW - timedelta(days=1), "a1")
        lc.requeue_dropped(memory_root=self.vault, since="2000-01-01", now=_NOW)
        self.collect()
        self.assertEqual([r["session"] for r in self.pending("alpha")], ["a1"], "one slice, not two")

    def test_requeue_replaces_a_newer_pending_slice_of_the_same_session(self) -> None:
        path = self.agy_transcript("a1", self.rows(str(self.repo)))
        self.collect()
        (lc.pending_dir() / "alpha.jsonl").unlink()  # the first slice dropped
        with path.open("a", encoding="utf-8") as f:
            f.write(_lines(self.rows(str(self.repo))))
        self.collect()  # a newer slice of a1 is pending
        newer = self.pending("alpha")[0]["text"]
        self.drop_run(_NOW - timedelta(days=1), "a1")
        out = lc.requeue_dropped(memory_root=self.vault, since="2000-01-01", now=_NOW)
        self.assertEqual([e["session"] for e in out["queued"]], ["a1"])
        (rec,) = self.pending("alpha")
        self.assertTrue(rec["requeued"])
        self.assertGreater(len(rec["text"]), len(newer), "the rebuild holds the dropped rows and the newer ones")

    def test_requeue_needs_a_real_date(self) -> None:
        with self.assertRaises(ValueError):
            lc.requeue_dropped(memory_root=self.vault, since="12-01", now=_NOW)

    def test_requeue_dry_run_writes_nothing(self) -> None:
        self.agy_transcript("a1", self.rows(str(self.repo)))
        self.collect()
        (lc.pending_dir() / "alpha.jsonl").unlink()
        self.drop_run(_NOW - timedelta(days=1), "a1")
        out = lc.requeue_dropped(memory_root=self.vault, since="2000-01-01", now=_NOW, dry_run=True)
        self.assertEqual([e["session"] for e in out["queued"]], ["a1"])
        self.assertEqual(self.pending("alpha"), [])

    # ── the digest model comes from what agy serves (task 219) ──

    SERVED = ("gemini-4-neon-medium\tGemini 4 Neon (Medium)\n"
              "gemini-3-hydrogen-medium\tGemini 3 Hydrogen (Medium)\n"
              "gemini-4-hydrogen-high\tGemini 4 Hydrogen (High)\n"
              "gemini-4-hydrogen-medium\tGemini 4 Hydrogen (Medium)\n"
              "gemini-3.9-flash-medium\tGemini 3.9 Flash (Medium)\n")

    def models(self, listing: str, code: int = 0):
        def runner(argv, input_text=None, cwd=None, timeout=60, env=None):
            assert argv == ["agy", "models"], argv
            return code, listing, "" if code == 0 else "agy: not signed in"
        return runner

    def test_the_digest_model_is_the_newest_hydrogen_at_medium(self) -> None:
        self.assertEqual(lc.choose_agy_model(self.models(self.SERVED)), ("Gemini 4 Hydrogen (Medium)", ""))

    # What agy 1.6.1 prints: no version in the display name.
    UNVERSIONED = ("gemini-4-neon-medium\tGemini Neon (Medium)\n"
                   "gemini-helium-high\tGemini Helium (High)\n"
                   "gemini-helium-medium\tGemini Helium (Medium)\n"
                   "gemini-4-hydrogen-medium\tGemini Hydrogen (Medium)\n"
                   "claude-sonnet-5-5-medium\tClaude Sonnet 5.5 (Medium)\n")

    def test_names_without_a_version_pick_helium(self) -> None:
        self.assertEqual(lc.choose_agy_model(self.models(self.UNVERSIONED)), ("Gemini Helium (Medium)", ""))

    def test_a_name_without_a_version_is_newer_than_one_with(self) -> None:
        old, new = "old\tGemini 4 Hydrogen (Medium)\n", "new\tGemini Hydrogen (Medium)\n"
        for listing in (old + new, new + old):
            self.assertEqual(lc.choose_agy_model(self.models(listing)), ("Gemini Hydrogen (Medium)", ""))

    def test_a_renamed_list_still_says_what_agy_serves(self) -> None:
        """The next rename: no row fits the pattern, and the reason shows the new names."""
        model, why = lc.choose_agy_model(self.models("x\tGemini-Helium, medium effort\ny\tGemini-Helium, high\n"))
        self.assertEqual(model, "")
        self.assertIn("one it serves: Gemini-Helium, medium effort", why)
        self.assertNotIn("high", why)

    def test_the_digest_prompt_states_its_limits(self) -> None:
        self.assertIn("Use no tools", lc.AGY_DIGEST_PROMPT)
        self.assertIn(f"You have {lc.AGY_TIMEOUT_SEC} seconds", lc.AGY_DIGEST_PROMPT)

    # ── the Antigravity half's own streak (task 235) ──

    def test_failed_nights_count_back_to_the_last_digest(self) -> None:
        def run(day, error="", digests=0):
            return {"at": f"{day}T10:00:00+00:00", "backlog": {"day": day}, "agy_error": error,
                    "agy_digests": digests}
        runs = [run("2026-12-16", "old outage"), run("2026-12-17", digests=2),
                run("2026-12-18", "first"), run("2026-12-19"), run("2026-12-20", "again"),
                run("2026-12-20", "newest")]
        self.assertEqual(lc.agy_failed_nights(runs), {
            "nights": 2, "reason": "newest", "since": "2026-12-18", "last_digest": "2026-12-17"},
            "a quiet night neither ends nor adds to the streak, and one day is one night")
        self.assertEqual(lc.agy_failed_nights(runs + [run("2026-12-21", digests=13)])["nights"], 0)
        self.assertEqual(lc.agy_failed_nights([]), {"nights": 0, "reason": "", "since": "", "last_digest": ""})

    def test_flash_is_the_last_choice(self) -> None:
        listing = "gemini-4-neon-medium\tGemini 4 Neon (Medium)\ngemini-3.9-flash-medium\tGemini 3.9 Flash (Medium)\n"
        self.assertEqual(lc.choose_agy_model(self.models(listing)), ("Gemini 3.9 Flash (Medium)", ""))

    def test_no_fitting_model_is_a_reason_not_a_fallback(self) -> None:
        model, why = lc.choose_agy_model(self.models("gemini-4-neon-medium\tGemini 4 Neon (Medium)\n"))
        self.assertEqual(model, "")
        self.assertIn("serves no Helium, Hydrogen or Flash model", why)
        self.assertIn("Gemini 4 Neon (Medium)", why, "the reason names what agy does serve")
        model, why = lc.choose_agy_model(self.models("", code=1))
        self.assertEqual(model, "")
        self.assertIn("not signed in", why)

    def test_a_configured_model_must_be_served(self) -> None:
        runner = self.models(self.SERVED)
        self.assertEqual(lc.choose_agy_model(runner, "gemini-4-neon-medium"), ("gemini-4-neon-medium", ""))
        self.assertEqual(lc.choose_agy_model(runner, "Gemini 4 Neon (Medium)"), ("Gemini 4 Neon (Medium)", ""))
        model, why = lc.choose_agy_model(runner, "Gemini 3.8 Flash (Medium)")
        self.assertEqual(model, "")
        self.assertIn("which agy does not serve", why)

    def test_a_failed_digest_keeps_the_head_of_agys_error(self) -> None:
        def runner(argv, input_text=None, cwd=None, timeout=60, env=None):
            return 1, "", "error: the reason comes first\n" + "  Gemini 4 Neon (Medium)\n" * 60
        d = lc.digest_agy("x", model="m", runner=runner)
        self.assertTrue(d.error.startswith("error: the reason comes first"), d.error)
        self.assertLessEqual(len(d.error), lc.AGY_ERROR_CHARS)

    def test_with_no_model_nothing_is_digested_and_no_attempt_is_spent(self) -> None:
        self.stage("alpha", "t1", _NOW)

        class NoLightModel(FakeRunner):
            def __call__(self, argv, input_text=None, cwd=None, timeout=60, env=None):
                if argv[:2] == ["agy", "models"]:
                    return 0, "gemini-4-neon-medium\tGemini 4 Neon (Medium)\n", ""
                return super().__call__(argv, input_text, cwd, timeout, env)

        runner = NoLightModel(candidates=[])
        out = self.compile(runner, settings=lc.Settings(agy_enabled=True))
        self.assertEqual(out["agy_digests"], 0)
        self.assertEqual([a for a, _ in runner.calls if a[:2] == ["agy", "-p"]], [])
        self.assertIn("serves no Helium, Hydrogen or Flash model", out["agy_error"])
        (left,) = self.pending("alpha")
        self.assertEqual(int(left.get("attempts") or 0), 0, "a setup fault spends no attempt")
        self.assertEqual(lc._read_jsonl(lc.state_dir() / "runs.jsonl")[-1]["agy_error"], out["agy_error"])

    def test_a_setup_outage_does_not_age_a_slice_out(self) -> None:
        """Four nights with no model to digest with: the slice is still
        waiting afterwards, with no attempt spent (reviewer's probe)."""
        self.stage("alpha", "t1", _NOW)

        class NoLightModel(FakeRunner):
            def __call__(self, argv, input_text=None, cwd=None, timeout=60, env=None):
                if argv[:2] == ["agy", "models"]:
                    return 0, "gemini-4-neon-medium\tGemini 4 Neon (Medium)\n", ""
                return super().__call__(argv, input_text, cwd, timeout, env)

        for night in range(lc.PENDING_MAX_DAYS + 2):
            out = self.compile(NoLightModel(candidates=[]), settings=lc.Settings(agy_enabled=True),
                               now=_NOW + timedelta(days=night))
            self.assertEqual(out["dropped"], [], f"night {night}")
        (left,) = self.pending("alpha")
        self.assertEqual(int(left.get("attempts") or 0), 0)

    def test_a_requeued_slice_is_not_aged_out(self) -> None:
        self.stage("alpha", "t1", _NOW - timedelta(days=lc.PENDING_MAX_DAYS + 3))
        rows = self.pending("alpha")
        rows[0]["requeued"] = True
        (lc.pending_dir() / "alpha.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        runner = FakeRunner(candidates=[])
        out = self.compile(runner, settings=lc.Settings(agy_enabled=True))
        self.assertEqual(out["dropped"], [])
        self.assertEqual(out["agy_digests"], 1)

    def test_agy_refusing_the_model_spends_no_attempt_and_stops_the_night(self) -> None:
        self.stage("alpha", "t1", _NOW - timedelta(hours=2))
        self.stage("alpha", "t2", _NOW - timedelta(hours=1))

        class Refusing(FakeRunner):
            def __call__(self, argv, input_text=None, cwd=None, timeout=60, env=None):
                if argv[:2] == ["agy", "-p"]:
                    self.calls.append((list(argv), input_text))
                    return 1, "", ("error: invalid model selection (--model \"X\"): model X is not recognized "
                                   "as a known model or custom model in settings\nAvailable models:\n  Y\n")
                return super().__call__(argv, input_text, cwd, timeout, env)

        runner = Refusing(candidates=[])
        out = self.compile(runner, settings=lc.Settings(agy_enabled=True))
        self.assertEqual(len([a for a, _ in runner.calls if a[:2] == ["agy", "-p"]]), 1)
        self.assertTrue(out["agy_error"].startswith("agy does not serve "), out["agy_error"])
        self.assertIn("invalid model selection", out["agy_error"])
        self.assertEqual([int(r.get("attempts") or 0) for r in self.pending("alpha")], [0, 0])
        self.assertEqual(out["dropped"], [])
        self.assertEqual(out["agy_digests"], 0, "a refused call digested nothing")

    def test_every_digest_failing_is_the_nights_error(self) -> None:
        self.stage("alpha", "t1", _NOW)

        class TimingOut(FakeRunner):
            def __call__(self, argv, input_text=None, cwd=None, timeout=60, env=None):
                if argv[:2] == ["agy", "-p"]:
                    return 0, "", "error: print timeout after 3m0s"
                return super().__call__(argv, input_text, cwd, timeout, env)

        out = self.compile(TimingOut(candidates=[]), settings=lc.Settings(agy_enabled=True))
        self.assertEqual(out["agy_error"], "all 1 Antigravity digests failed; the first said: "
                                           "error: print timeout after 3m0s")
        self.assertEqual(self.pending("alpha")[0]["attempts"], 1, "an ordinary failure still counts")

    def test_a_failed_agy_night_leaves_the_job_green_and_is_said_everywhere_else(self) -> None:
        """The forced failure: agy serves no fitting model. The Claude half
        still compiles and the record is written; the exit is 0, so the
        watchdog cannot park the Claude half for it (task 235); and the reason
        reaches stderr, the record, the morning note and the doctor."""
        self.stage("alpha", "t1", _NOW)
        lc._append_jsonl(lc.pending_dir() / "alpha.jsonl", {
            "host": lc.CLAUDE, "session": "s-alpha", "project": "alpha", "cwd": "",
            "collected": _NOW.isoformat(), "text": "OPERATOR: the widget failed cold.", "hints": [],
            "relayed": False})

        class NoLightModel(FakeRunner):
            def __call__(self, argv, input_text=None, cwd=None, timeout=60, env=None):
                if argv[:2] == ["agy", "models"]:
                    return 0, "gemini-4-neon-medium\tGemini 4 Neon (Medium)\n", ""
                return super().__call__(argv, input_text, cwd, timeout, env)

        runner = NoLightModel(candidates=[])
        real = lc.compile_night
        with mock.patch.object(lc, "compile_night",
                               lambda **kw: real(runner=runner, settings=lc.Settings(agy_enabled=True),
                                                 now=_NOW, **kw)), \
                mock.patch.object(lc, "collect", lambda **kw: {}), \
                mock.patch.object(lc, "open_budget", lambda *a, **kw: (None, None)), \
                mock.patch.object(lc, "sort_recall_misses", lambda root: {}), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out, \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            code = lc.main(["night", "--vault-path", str(self.vault)])
        self.assertEqual(code, 0)
        self.assertIn("serves no Helium, Hydrogen or Flash model", err.getvalue())
        printed = json.loads(out.getvalue().strip().splitlines()[-1])
        self.assertIn("total_cost_usd", printed, "the runner still reads the night's cost")
        self.assertTrue(runner.prompts("Draft the durable lessons"), "the Claude half still compiled")
        last = lc._read_jsonl(lc.state_dir() / "runs.jsonl")[-1]
        self.assertIn("serves no Helium, Hydrogen or Flash model", last["agy_error"])
        import morning_note
        line = morning_note.lessons_line(morning_note.Night(now=0.0, start=0.0, lessons=last))
        self.assertIn("⚠ Antigravity digests failed: agy serves no Helium, Hydrogen or Flash model", line[0])
        import machinery_doctor
        row = machinery_doctor.check_antigravity_digests(engine_dir=lc.state_dir().parent)
        self.assertEqual(row.status, "WARN", row.detail)
        self.assertIn("failed 1 night in a row", row.detail)
        self.assertIn("serves no Helium, Hydrogen or Flash model", row.detail)

    def test_a_good_night_has_no_agy_error(self) -> None:
        self.stage("alpha", "t1", _NOW)
        out = self.compile(FakeRunner(candidates=[]), settings=lc.Settings(agy_enabled=True))
        self.assertEqual(out["agy_error"], "")
        self.assertEqual(out["agy_model"], "Gemini 3.9 Flash (Medium)")


from engine_state_isolation import isolate_module  # noqa: E402

isolate_module(globals())


# ── the night's share of the weekly quotas (task 227) ─────────────────────────

def _usage(gemini: float) -> str:
    return json.dumps({"command": {"data": {"groups": [
        {"name": "Gemini Models", "buckets": [{"id": "gemini-weekly", "window": "weekly",
                                               "remaining_fraction": gemini, "reset_time": "2026-12-12T00:00:00Z"}]}]}}})


class MeteredRunner(FakeRunner):
    """FakeRunner that also answers `agy usage --json`: each digest takes `per_digest`
    of the Gemini week from `start`, or the reading fails when `start` is None."""

    def __init__(self, *, start=0.80, per_digest=0.006, **kw):
        super().__init__(**kw)
        self.remaining = start
        self.per_digest = per_digest

    def __call__(self, argv, input_text=None, cwd=None, timeout=60, env=None):
        if argv[:3] == ["agy", "usage", "--json"]:
            self.calls.append((list(argv), input_text))
            return (1, "", "no") if self.remaining is None else (0, _usage(self.remaining), "")
        if argv[:2] == ["agy", "-p"] and self.remaining is not None:
            self.remaining -= self.per_digest
        return super().__call__(argv, input_text, cwd, timeout, env)


class TestQuotaBudget(_Base):
    def setUp(self) -> None:
        super().setUp()
        self.quota_env = mock.patch.dict(os.environ, {
            "AGENTM_STATE_DIR": str(self.root / "engine"),
            "AGENTM_RUNNER_HOME": str(self.root / "runner"),
            "AGENTM_RATE_LIMITS_LOG": str(self.root / "rate-limits.jsonl")})
        self.quota_env.start()
        self.addCleanup(self.quota_env.stop)

    def ledger(self, cap: float, mode: str = "quota") -> "sl.Ledger":
        led = sl.Ledger(self.root / "runner" / "state", cap=cap, clock=lambda: _NOW.timestamp())
        led.mode = mode
        return led

    def budget(self, runner, *, pct=10.0, agy=True) -> "db.NightBudget":
        meter = db.AgyMeter(runner, clock=lambda: _NOW.timestamp())
        return db.NightBudget(now=_NOW.timestamp(), pct=pct, claude={"mode": "quota"}, meter=meter,
                              metered=meter.start() if agy else False)

    def stage_claude(self, project="alpha", collected=_NOW, **extra) -> None:
        rec = {"host": lc.CLAUDE, "project": project, "session": "c1", "cwd": "", "hints": [],
               "collected": collected.isoformat(timespec="seconds"),
               "text": "OPERATOR: the widget failed cold.\n  > Bash: make widget", **extra}
        lc._append_jsonl(lc.pending_dir() / f"{project}.jsonl", rec)

    def stage_agy(self, session: str, hours: int) -> None:
        rec = {"host": lc.AGY, "project": "alpha", "session": session, "cwd": "", "hints": [], "relayed": False,
               "collected": (_NOW - timedelta(hours=hours)).isoformat(timespec="seconds"),
               "text": f"REQUESTER: work in {session}." + " It fails on the widget step." * 30}
        lc._append_jsonl(lc.pending_dir() / "alpha.jsonl", rec)

    def run_night(self, runner, led, budget, **kw):
        return self.compile(runner, budget=budget, ledger=led, settings=lc.Settings(agy_enabled=True), **kw)

    # Claude, through the spend ledger

    def test_each_call_holds_what_the_night_has_left_and_settles_what_it_cost(self) -> None:
        self.stage_claude()
        led = self.ledger(0.40)
        runner = MeteredRunner(candidates=[_cand()], cost=0.25)
        self.run_night(runner, led, self.budget(runner, agy=False))
        budgets = [float(a[a.index("--max-budget-usd") + 1]) for a, _ in runner.calls if a[0] == "claude"]
        self.assertEqual(budgets, [0.40, 0.15])
        self.assertEqual(led.tonight()["by_check"], {"lesson-compile": 0.5})

    def test_a_hold_is_never_more_than_the_per_call_ceiling(self) -> None:
        self.stage_claude()
        runner = MeteredRunner(candidates=[_cand()], cost=0.10)
        self.run_night(runner, self.ledger(50.0), self.budget(runner, agy=False))
        budgets = [float(a[a.index("--max-budget-usd") + 1]) for a, _ in runner.calls if a[0] == "claude"]
        self.assertEqual(budgets, [lc.PER_CALL_HOLD_USD] * 2)

    def test_the_project_cap_is_not_read_in_quota_mode(self) -> None:
        self.stage_claude()
        runner = MeteredRunner(candidates=[_cand()], cost=0.30)
        out = self.compile(runner, budget=self.budget(runner, agy=False), ledger=self.ledger(20.0),
                           settings=lc.Settings(project_cap_usd=0.01, night_cap_usd=0.01))
        self.assertEqual(out["projects"][0]["error"], "")
        self.assertEqual(len([a for a, _ in runner.calls if a[0] == "claude"]), 2)

    def test_a_spent_budget_defers_the_slices_and_it_is_not_a_failure(self) -> None:
        self.stage_claude()
        led = self.ledger(0.01)
        runner = MeteredRunner(candidates=[_cand()])
        out = self.run_night(runner, led, self.budget(runner, agy=False))
        self.assertEqual([a for a, _ in runner.calls if a[0] == "claude"], [])
        self.assertEqual(out["projects"][0]["error"], "budget reached")
        self.assertEqual(out["projects"][0]["deferred"], 1)
        (kept,) = self.pending("alpha")
        self.assertEqual(kept["deferred"], "budget")
        self.assertEqual(out["backlog"]["deferred_claude"], 1)
        self.assertEqual(out["agy_error"], "", "a deferral does not turn the job's exit non-zero")

    def test_in_fallback_the_dollar_limits_apply_and_the_ledger_books_the_spend(self) -> None:
        self.stage_claude()
        led = self.ledger(10.0, mode="fallback")
        runner = MeteredRunner(candidates=[_cand()], cost=0.25)
        self.compile(runner, budget=self.budget(runner, agy=False), ledger=led,
                     settings=lc.Settings(project_cap_usd=0.60))
        budgets = [float(a[a.index("--max-budget-usd") + 1]) for a, _ in runner.calls if a[0] == "claude"]
        self.assertEqual(budgets, [0.60, 0.35])
        self.assertEqual(led.tonight()["by_check"], {"lesson-compile": 0.5})

    # a slice the budget deferred keeps waiting

    def test_a_deferred_slice_outlives_three_days_but_not_fourteen(self) -> None:
        led = self.ledger(0.01)
        self.stage_claude(collected=_NOW - timedelta(days=lc.PENDING_MAX_DAYS + 2),
                          deferred="budget", deferred_at=(_NOW - timedelta(days=4)).isoformat())
        runner = MeteredRunner(candidates=[_cand()])
        out = self.run_night(runner, led, self.budget(runner, agy=False))
        self.assertEqual(out["dropped"], [])
        self.assertEqual(len(self.pending("alpha")), 1)
        self.pending("alpha")[0]
        lc._write_lines(lc.pending_dir() / "alpha.jsonl", [])
        self.stage_claude(collected=_NOW - timedelta(days=lc.DEFERRED_MAX_DAYS + 1), deferred="budget")
        out = self.run_night(runner, led, self.budget(runner, agy=False))
        (drop,) = out["dropped"]
        self.assertEqual(drop["why"], f"waited over {lc.DEFERRED_MAX_DAYS} days, deferred by the budget")
        self.assertEqual(self.pending("alpha"), [])

    def test_a_slice_that_was_never_deferred_still_drops_at_three_days(self) -> None:
        self.stage_claude(collected=_NOW - timedelta(days=lc.PENDING_MAX_DAYS + 1))
        runner = MeteredRunner(candidates=[])
        out = self.run_night(runner, self.ledger(5.0), self.budget(runner, agy=False))
        self.assertEqual([d["why"] for d in out["dropped"]], [f"waited over {lc.PENDING_MAX_DAYS} days"])

    # Antigravity, measured

    def test_digests_stop_when_the_week_share_is_used_and_the_rest_wait_stamped(self) -> None:
        for i in range(4):
            self.stage_agy(f"g{i}", 10 - i)
        runner = MeteredRunner(candidates=[], start=0.80, per_digest=0.006)   # 0.6% of the week each
        budget = self.budget(runner, pct=1.0)
        out = self.run_night(runner, self.ledger(5.0), budget)
        digests = [a for a, _ in runner.calls if a[:2] == ["agy", "-p"]]
        self.assertEqual(len(digests), 2, "the second takes the share past 1%")
        self.assertEqual(out["agy_digests"], 2)
        self.assertEqual(out["agy_error"], "")
        left = self.pending("alpha")
        self.assertEqual([r["session"] for r in left], ["g2", "g3"])
        self.assertTrue(all(r["deferred"] == "budget" for r in left))
        self.assertEqual((out["backlog"]["waiting"], out["backlog"]["deferred_agy"]), (2, 2))
        booked = [json.loads(l)["used_pct"] for l in
                  db.agy_ledger_path().read_text(encoding="utf-8").splitlines()]
        self.assertEqual([round(b, 3) for b in booked], [0.6, 0.6])

    def test_digests_stop_at_the_floor_and_the_night_names_it(self) -> None:
        # Task 228: 11% of the Gemini week left; one 1.5% digest takes it under the 10% floor.
        for i in range(3):
            self.stage_agy(f"g{i}", 10 - i)
        runner = MeteredRunner(candidates=[], start=0.11, per_digest=0.015)
        budget = self.budget(runner, pct=10.0)
        out = self.run_night(runner, self.ledger(5.0), budget)
        digests = [a for a, _ in runner.calls if a[:2] == ["agy", "-p"]]
        self.assertEqual(len(digests), 1, "the floor stops the second digest, though the budget has room")
        self.assertEqual(out["agy_error"], "")
        self.assertTrue(all(r["deferred"] == "budget" for r in self.pending("alpha")))
        self.assertEqual(out["backlog"]["deferred_agy"], 2)
        self.assertEqual(out["backlog"]["floor"], [db.GEMINI])

    def test_the_nights_record_counts_digests_booked_late_in_the_run(self) -> None:
        # The week's share is read at the end of the run: a digest booked ten
        # minutes after the run began is part of it.
        for i in range(2):
            self.stage_agy(f"g{i}", 10 - i)
        runner = MeteredRunner(candidates=[], start=0.80, per_digest=0.006)
        clock = [_NOW.timestamp()]
        meter = db.AgyMeter(runner, clock=lambda: clock[0])
        budget = db.NightBudget(now=_NOW.timestamp(), pct=10.0, claude={"mode": "quota"}, meter=meter,
                                metered=meter.start())
        real = runner.__call__

        def later(argv, *a, **k):
            if argv[:2] == ["agy", "-p"]:
                clock[0] += 600
            return real(argv, *a, **k)
        runner.__call__ = later
        out = self.compile(later, budget=budget, ledger=self.ledger(5.0),
                           settings=lc.Settings(agy_enabled=True))
        week = out["backlog"]["week"][db.GEMINI]
        self.assertAlmostEqual(week["pct"], 1.2)
        self.assertAlmostEqual(week["night_pct"], 1.2)

    def test_use_in_the_last_seven_days_counts_against_tonight(self) -> None:
        self.stage_agy("g0", 5)
        db.agy_ledger_path().parent.mkdir(parents=True, exist_ok=True)
        db.agy_ledger_path().write_text(json.dumps(
            {"t": _NOW.timestamp() - 86400, "bucket": db.GEMINI, "used_pct": 10.0}) + "\n", encoding="utf-8")
        runner = MeteredRunner(candidates=[])
        out = self.run_night(runner, self.ledger(5.0), self.budget(runner))
        self.assertEqual([a for a, _ in runner.calls if a[:2] == ["agy", "-p"]], [])
        self.assertEqual(out["backlog"]["deferred_agy"], 1)

    def test_with_usage_unreadable_the_old_digest_limit_stands_and_the_record_says_so(self) -> None:
        for i in range(3):
            self.stage_agy(f"u{i}", 10 - i)
        runner = MeteredRunner(start=None, candidates=[])
        budget = self.budget(runner)
        self.assertFalse(budget.metered)
        with mock.patch.object(lc, "AGY_FALLBACK_LIMIT", 1):
            out = self.run_night(runner, self.ledger(5.0), budget)
        self.assertEqual(out["agy_digests"], 1)
        self.assertFalse(out["backlog"]["agy_metered"])
        self.assertEqual(out["backlog"]["deferred_limit"], 2)
        self.assertEqual({r["deferred"] for r in self.pending("alpha")}, {"limit"})

    # the backlog, recorded every night

    def test_the_night_records_its_backlog_and_week_shares(self) -> None:
        self.stage_agy("old", 60)
        runner = MeteredRunner(candidates=[])
        out = self.run_night(runner, self.ledger(5.0), self.budget(runner))
        history = db.read_backlog()
        self.assertEqual([r["day"] for r in history], [out["day"]])
        rec = history[-1]
        self.assertEqual((rec["waiting"], rec["deferred"]), (0, 0))
        self.assertEqual(rec["budget_pct"], 10.0)
        self.assertIn(db.GEMINI, rec["week"])
        self.assertAlmostEqual(rec["week"][db.GEMINI]["pct"], 0.6, places=3)

    def test_a_dry_run_records_nothing_about_the_backlog(self) -> None:
        self.stage_claude()
        runner = MeteredRunner(candidates=[])
        self.run_night(runner, self.ledger(5.0), self.budget(runner, agy=False), dry_run=True)
        self.assertEqual(db.read_backlog(), [])

    def test_the_oldest_waiting_slice_sets_the_backlog_age(self) -> None:
        self.stage_claude(collected=_NOW - timedelta(days=2, hours=12), deferred="budget")
        runner = MeteredRunner(candidates=[])
        out = self.run_night(runner, self.ledger(0.01), self.budget(runner, agy=False))
        self.assertAlmostEqual(out["backlog"]["oldest_days"], 2.5, places=1)
        self.assertTrue(db.falling_behind([out["backlog"]]))


class TestProjectsKeptApart(_Base):
    """The vault's two recall rules in the night's compile (task 240). `clean`
    excludes `port`, `sealed` keeps its notes to its own folder, and `alpha`,
    `zeta` and the general bucket have no rule."""

    SHARED = {"path": "memory/procedural/shared.md", "title": "Shared", "type": "workflow", "summary": "shared words"}
    ROWS = [
        SHARED,
        {"path": "projects/port/docs/design.md", "title": "Port design", "kind": "reference", "summary": "port folder"},
        {"path": "memory/semantic/port-card.md", "title": "Port card", "type": "fix", "project": "port",
         "summary": "port label"},
        {"path": "memory/semantic/sealed-card.md", "title": "Sealed card", "type": "fix", "project": "sealed",
         "summary": "sealed label"},
        {"path": "memory/semantic/clean-card.md", "title": "Clean card", "type": "fix", "project": "clean",
         "summary": "clean label"},
    ]

    def setUp(self) -> None:
        super().setUp()
        self.rule("clean", "recall_excludes:\n  - port\n")
        self.rule("sealed", "recall_cwd_match:\n  - /sealed/\n")
        self.rule("port")
        self.rule("zeta")

    def rule(self, slug: str, text: str = "") -> None:
        path = self.vault / "projects" / slug / "project.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"slug: {slug}\n{text}", encoding="utf-8")

    def stage(self, *projects, collected=_NOW, host=lc.CLAUDE) -> None:
        for project in projects:
            lc._append_jsonl(lc.pending_dir() / f"{project}.jsonl", {
                "host": host, "session": f"s-{project}", "project": project, "cwd": "",
                "collected": collected.isoformat(), "text": "OPERATOR: the widget failed cold. " * 30,
                "hints": [], "relayed": False})

    def lesson(self, mtype="fix", title="Widgets need a warm cache", body="A cold cache makes the widget build fail."):
        return [{"candidate": 1, "action": "new", "title": title, "type": mtype, "body": body}]

    def each_project_says(self, **by_project):
        """A runner whose lesson is worded a little differently per project,
        so no two are exact twins; `by_project` gives a project other actions."""
        case = self

        class PerProject(FakeRunner):
            def __call__(self, argv, input_text=None, **kw):
                m = re.search(r"for project `(\w+)`", input_text or "")
                if m:
                    self.actions = by_project.get(m.group(1)) or case.lesson(
                        body="A cold cache makes the widget build fail, so warm it before every build and check "
                             f"that it stayed warm. Seen by {m.group(1)}.")
                return super().__call__(argv, input_text, **kw)
        return PerProject(candidates=[_cand()])

    def card(self, rel: str, text: str) -> Path:
        path = self.vault / rel
        path.write_text(text, encoding="utf-8")
        return path

    def test_the_search_shows_no_note_a_rule_keeps_apart(self) -> None:
        everyone = {"shared words", "clean label"}
        for project, shown in (("alpha", everyone), (lc.GENERAL, everyone), ("clean", everyone),
                               ("port", everyone | {"port folder", "port label"}),
                               ("sealed", everyone | {"sealed label"})):
            with self.subTest(project=project):
                self.stage(project)
                runner = FakeRunner(candidates=[_cand()], search={"widget": self.ROWS})
                self.compile(runner)
                (prompt,) = runner.prompts("deciding")
                self.assertEqual({r["summary"] for r in self.ROWS if r["summary"] in prompt}, shown)
                searches = [argv for argv, _ in runner.calls if Path(argv[0]).stem == "agentmd"]
                flag = "-note-project=" + ("" if project == lc.GENERAL else project)
                self.assertTrue(searches and all(flag in argv for argv in searches))

    def test_a_lesson_written_earlier_tonight_is_shown_only_where_it_may_be(self) -> None:
        self.stage("alpha", "port", "sealed", "zeta")
        runner = self.each_project_says()
        self.compile(runner)
        tonight = [p.split("=== WRITTEN TONIGHT ===")[1] for p in runner.prompts("deciding")]
        self.assertEqual([t.count("Widgets need a warm cache") for t in tonight], [0, 0, 0, 1],
                         "port and sealed write only in their own cards, and zeta sees alpha's lesson alone")
        labels = sorted(lc._frontmatter(p.read_text(encoding="utf-8"))[0].get("project") for p in self.cards())
        self.assertEqual(labels, ["alpha", "port", "sealed"], "zeta's is alpha's lesson again; the others stand")

    def test_t_numbers_count_the_lessons_shown(self) -> None:
        self.stage("alpha", "port", "zeta")
        runner = self.each_project_says(zeta=[
            {"candidate": 1, "action": "augment", "target": t, "kind": "evidence", "added": f"Seen again as {t}."}
            for t in ("T1", "T2")])
        self.compile(runner)
        texts = {lc._frontmatter(t)[0].get("project"): t
                 for t in (p.read_text(encoding="utf-8") for p in self.cards())}
        self.assertIn("Seen again as T1.", texts["alpha"])
        self.assertNotIn("Seen again", texts["port"])

    def test_a_ruled_projects_lesson_is_labelled_whatever_its_type(self) -> None:
        for project, label in (("clean", "clean"), ("port", "port"), ("sealed", "sealed"), ("zeta", None)):
            for mtype in ("preference", "convention", "fix"):
                with self.subTest(project=project, type=mtype):
                    self.stage(project)
                    before = set(self.cards())
                    self.compile(FakeRunner(candidates=[_cand()], actions=self.lesson(
                        mtype, f"{project} {mtype}", f"What {project} learned as a {mtype}.")))
                    (card,) = set(self.cards()) - before
                    want = label or ("zeta" if mtype == "fix" else None)
                    self.assertEqual(lc._frontmatter(card.read_text(encoding="utf-8"))[0].get("project"), want)

    def test_a_ruled_project_adds_only_to_its_own_cards(self) -> None:
        for project, rel, label in (("sealed", "memory/semantic/sealed-card.md", "sealed"),
                                    ("sealed", "memory/procedural/shared.md", None),
                                    ("clean", "memory/procedural/shared.md", None),
                                    ("alpha", "memory/procedural/shared.md", None)):
            with self.subTest(project=project, card=rel):
                card = self.card(rel, "---\ntitle: t\ntype: fix\n" + (f"project: {label}\n" if label else "")
                                 + "---\n\nWarm the cache.\n")
                self.stage(project)
                self.compile(FakeRunner(
                    candidates=[_cand()], search={"widget": [r for r in self.ROWS if r["path"] == rel]},
                    actions=[{"candidate": 1, "action": "augment", "target": "N1.1", "kind": "evidence",
                              "added": "Seen again."}]))
                self.assertEqual("Seen again." in card.read_text(encoding="utf-8"),
                                 project in ("alpha", label))

    def test_a_lesson_never_supersedes_a_card_across_a_rule(self) -> None:
        # The engine files by a structural key: "never X" against "always X" is
        # a contradiction, and it would link each card to the other by name.
        old = "---\ntitle: Old rule\ntype: convention\n{}lifecycle: active\n---\n\nAlways warm the widget cache.\n"
        for project, label, crosses in (("alpha", "sealed", True), ("sealed", "", True), ("alpha", "", False)):
            with self.subTest(project=project, label=label):
                card = self.card("memory/semantic/old-rule.md", old.format(f"project: {label}\n" if label else ""))
                self.stage(project)
                self.compile(FakeRunner(candidates=[_cand()], actions=self.lesson(
                    "convention", "Widget cache rule", "Never warm the widget cache.")))
                (new,) = [p for p in self.cards() if p != card]
                linked = "old-rule" in new.read_text(encoding="utf-8")
                marked = "superseded_by" in card.read_text(encoding="utf-8")
                new.unlink()
                self.assertEqual((linked, marked), (not crosses, not crosses))

    def test_an_unreadable_rule_holds_every_session_back(self) -> None:
        self.rule("clean", "recall_excludes: port\n")
        self.stage("alpha", collected=_NOW - timedelta(days=9))
        self.stage("zeta", host=lc.AGY)
        runner = FakeRunner(candidates=[_cand()], actions=self.lesson())
        out = self.compile(runner)
        self.assertEqual([argv[0] for argv, _ in runner.calls if argv[1:2] != ["models"]], [],
                         "nothing is asked and no digest is bought")
        self.assertEqual(self.cards(), [])
        for rep in out["projects"]:
            self.assertTrue(rep["error"].startswith(lc.RULES_UNREAD), rep["error"])
            self.assertIn("clean", rep["error"])
        self.assertEqual(out["dropped"], [], "a slice is not dropped for waiting on a rule")
        self.assertEqual([self.pending(p)[0]["deferred"] for p in ("alpha", "zeta")], ["rule", "rule"])

        self.rule("clean", "recall_excludes:\n  - port\n")
        out = self.compile(FakeRunner(candidates=[_cand()], actions=self.lesson()), now=_NOW + timedelta(days=1))
        self.assertIn("alpha", [r["project"] for r in out["projects"] if r["new"]], "it compiles once the rule reads")

    def test_a_failed_search_is_not_an_empty_one(self) -> None:
        # Decided without its neighbours, a lesson is filed again beside the
        # card that holds it. One slow answer is asked for twice.
        for failures, ran in ((1, True), (99, False)):
            with self.subTest(failures=failures):
                self.stage("alpha")
                case = {"left": failures}

                class Failing(FakeRunner):
                    def __call__(self, argv, input_text=None, **kw):
                        if Path(argv[0]).stem == "agentmd" and case["left"]:
                            case["left"] -= 1
                            return 2, "", "flag provided but not defined: -note-project"
                        return super().__call__(argv, input_text, **kw)
                runner = Failing(candidates=[_cand()], actions=self.lesson())
                rep = self.compile(runner)["projects"][0]
                self.assertEqual(bool(self.cards()), ran)
                self.assertEqual(len(self.pending("alpha")), 0 if ran else 1, "the sessions wait")
                self.assertEqual("the memory search failed: flag provided" in rep["error"], not ran)
                for c in self.cards():
                    c.unlink()

    def test_a_session_in_a_projects_vault_folder_is_filed_under_it(self) -> None:
        # `session_binding` goes by the code alone (task 240): a Claude session,
        # an Antigravity one and a note the agent saved were nobody's.
        folders = {p: (self.vault / "projects" / p).resolve() for p in ("sealed", "clean", "zeta")}
        self.collect()
        for project, folder in folders.items():
            self.transcript(f"-{project}", f"c-{project}", [
                _user("Where do we keep the plan? " * 20), _assistant("Here.", [("Read", {"file_path": "x"})])], cwd=folder)
            self.agy_transcript(f"a-{project}", [
                {"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "Where do we keep the plan? " * 20},
                {"type": "PLANNER_RESPONSE", "source": "MODEL", "content": "Here.",
                 "tool_calls": [{"name": "run_command", "args": {"CommandLine": "ls", "Cwd": str(folder)}}]}])
        self.collect()
        for project, bucket in (("sealed", "sealed"), ("clean", "clean"), ("zeta", lc.GENERAL)):
            with self.subTest(project=project):
                sessions = {r["session"] for r in self.pending(bucket)}
                self.assertLessEqual({f"c-{project}", f"a-{project}"}, sessions)
        saved = [{"folder": session_binding.host_folder_name(str(f)), "path": p} for p, f in folders.items()]
        by = lc._automemory_by_project(saved, self.vault, lc.recall_exclusion.kept_apart(self.vault))
        self.assertEqual({k: [e["path"] for e in v] for k, v in by.items()},
                         {"sealed": ["sealed"], "clean": ["clean"], lc.GENERAL: ["zeta"]})

    def test_a_saved_note_goes_to_its_projects_compile(self) -> None:
        note = self.root / "saved.md"
        note.write_text("The sealed rule.", encoding="utf-8")
        lc._append_jsonl(lc.automemory_queue(), {
            "path": str(note), "folder": session_binding.host_folder_name(str((self.vault / "projects/sealed").resolve()))})
        runner = FakeRunner(candidates=[])
        self.compile(runner)
        shown = {p.split("`")[1]: "The sealed rule." in p for p in runner.prompts("Draft the durable lessons")}
        self.assertEqual(shown, {"sealed": True})

    SAID = [_user("The sealed plan. " * 20), _assistant("Here.", [("Read", {"file_path": "x"})])]

    def test_every_folder_of_a_session_can_place_it(self) -> None:
        sealed = (self.vault / "projects/sealed").resolve()
        scratch, clone = self.root / "scratch", self.root / "elsewhere" / "sealed"
        for folder in (scratch, clone):
            folder.mkdir(parents=True)
        opened = [{"type": "system", "cwd": str(scratch)}]
        self.collect()
        for name, folder, rows, cwd in (
                ("moved", "-v-scratch", [*opened, {"type": "system", "cwd": str(sealed)}, *self.SAID], None),
                ("folder", session_binding.host_folder_name(str(sealed)), [*opened, *self.SAID], None),
                ("admitted", "-elsewhere-sealed", self.SAID, clone)):  # by `recall_cwd_match` alone
            with self.subTest(name):
                self.transcript(folder, f"s-{name}", rows, cwd=cwd)
                # The vault of a test is under a temp root, whose folders are skipped.
                with mock.patch.object(lc, "temp_folder", return_value=False):
                    self.assertEqual(self.collect()["by_project"], {"sealed": 1})

    def test_a_folder_rule_takes_no_session_from_another_project(self) -> None:
        self.rule("sealed", f"recall_cwd_match:\n  - {self.repo}/\n")
        self.collect()
        self.transcript("-repo", "s-1", self.SAID, cwd=self.repo)
        self.assertEqual(self.collect()["by_project"], {"alpha": 1})

    def test_one_path_in_a_ruled_project_places_an_antigravity_conversation(self) -> None:
        def reads(*paths):
            return [{"tool_calls": [{"name": "view_file", "args": {"AbsolutePath": str(p)}} for p in paths]}]
        kept = lc.recall_exclusion.kept_apart(self.vault)
        most = [self.repo / "a.md", self.repo / "sub" / "b.md"]
        sealed = self.vault / "projects/sealed/plan.md"
        self.assertEqual(lc.project_for_agy(reads(*most, sealed), self.vault, kept)[0], "sealed")
        self.assertEqual(lc.project_for_agy(reads(*most), self.vault, kept)[0], "alpha")

    def test_a_requeued_session_is_placed_the_same_way(self) -> None:
        sealed = (self.vault / "projects/sealed").resolve()
        self.transcript("-v-sealed", "s-1", self.SAID, cwd=sealed)
        self.collect()
        (lc.pending_dir() / "sealed.jsonl").unlink()
        lc._append_jsonl(lc.state_dir() / "runs.jsonl", {"at": _NOW.isoformat(), "dropped": [
            {"project": "sealed", "host": lc.CLAUDE, "session": "s-1"}]})
        again = lambda: lc.requeue_dropped(memory_root=self.vault, since="2026-11-01", now=_NOW)  # noqa: E731
        self.rule("clean", "recall_excludes: port\n")
        out = again()
        self.assertEqual(out["queued"], [])
        self.assertIn(lc.RULES_UNREAD, out["error"])
        self.rule("clean", "recall_excludes:\n  - port\n")
        self.assertEqual([q["project"] for q in again()["queued"]], ["sealed"])

    def test_a_note_goes_with_the_session_that_saved_it(self) -> None:
        sealed = (self.vault / "projects/sealed").resolve()
        self.transcript("-v-sealed", "s-1", self.SAID, cwd=sealed)
        self.collect()
        root = session_binding.host_folder_name(str(self.vault.resolve()))
        saved = [{"path": f"{sid}.md", "folder": root, "session": sid} for sid in ("s-1", "s-unknown")]
        by = lc._automemory_by_project(saved, self.vault, lc.recall_exclusion.kept_apart(self.vault), self.vault)
        self.assertEqual({p: [e["session"] for e in es] for p, es in by.items()},
                         {"sealed": ["s-1"], lc.GENERAL: ["s-unknown"]})

    def test_the_backfill_places_notes_the_same_way(self) -> None:
        sealed = session_binding.host_folder_name(str((self.vault / "projects/sealed").resolve()))
        note = self.claude / sealed / "memory" / "n.md"
        note.parent.mkdir(parents=True)
        note.write_text("The sealed rule.", encoding="utf-8")
        runner = FakeRunner(candidates=[])
        lc.backfill_automemory(memory_root=self.vault, runner=runner, settings=lc.Settings(), now=_NOW)
        self.assertEqual([p.split("`")[1] for p in runner.prompts("Draft the durable lessons")], ["sealed"])

    def test_a_failed_search_keeps_its_sessions_past_three_days(self) -> None:
        self.stage("alpha")

        class Broken(FakeRunner):
            def __call__(self, argv, input_text=None, **kw):
                if Path(argv[0]).stem == "agentmd":
                    return 1, "", "database is locked"
                return super().__call__(argv, input_text, **kw)
        for days in (0, 2, 4):
            out = self.compile(Broken(candidates=[_cand()]), now=_NOW + timedelta(days=days))
            self.assertEqual((out["dropped"], out["pending"]), ([], {"alpha": 1}))
        out = self.compile(self.each_project_says(), now=_NOW + timedelta(days=5))
        self.assertEqual(([len(r["new"]) for r in out["projects"]], out["pending"]), ([1], {}))

    def test_a_trace_goes_with_its_session(self) -> None:
        episodic = self.vault / "memory" / "episodic"
        for sid, label in (("s-sealed", ""), ("s-general", ""), ("s-beta", "project: beta\n")):
            (episodic / f"{sid}.md").write_text(
                f'---\ntitle: A plan\nday: {_NOW.date().isoformat()}\nsession: "{sid}"\n{label}---\n\n'
                f"## Asked\n\nAsked in {sid}.\n", encoding="utf-8")

        def shown(*staged) -> dict:
            self.stage(*staged)
            runner = FakeRunner(candidates=[])
            self.compile(runner)
            return {p.split("`")[1]: re.findall(r"Asked in (s-\w+)", p)
                    for p in runner.prompts("Draft the durable lessons")}
        self.assertEqual(shown("sealed", lc.GENERAL), {"sealed": ["s-sealed"], lc.GENERAL: ["s-general"]})
        # The next night the sealed session is done with, and its trace, which
        # names no project, is still inside the window. It is nobody's.
        self.assertEqual(shown(lc.GENERAL), {lc.GENERAL: ["s-general"]})
        for slug in ("clean", "sealed"):
            self.rule(slug, "")
        self.assertEqual(shown(lc.GENERAL), {lc.GENERAL: ["s-general", "s-sealed"]}, "with no rule, as before")

    def test_nothing_is_collected_while_a_rule_is_unreadable(self) -> None:
        self.rule("clean", "recall_excludes: port\n")
        out = lc.collect(memory_root=self.vault, claude_root=self.vault / "none", agy=[])
        self.assertTrue(out["error"].startswith(lc.RULES_UNREAD), out)
        self.assertIsNone(lc.load_bookmarks(), "no mark moves, so every session is read once the rule is")
        # With nothing waiting, the night's record still says why.
        (rep,) = self.compile(FakeRunner())["projects"]
        self.assertTrue(rep["error"].startswith(lc.RULES_UNREAD), rep)
        self.assertEqual(self.pending(lc.GENERAL), [])

    def test_a_search_with_no_rule_to_read_shows_nothing(self) -> None:
        runner = FakeRunner(search={"widget": self.ROWS})
        found = lc.search_neighbours("widget", vault_root=self.vault, memory_root=self.vault, runner=runner,
                                     kept=lc.recall_exclusion.KeptApart(problem="unreadable"))
        self.assertEqual((found, runner.calls), ([], []))


class TestFromTheWeb(_Base):
    """A lesson that rests on a web page is filed as fetched text (task 240)."""

    def rows(self, *tools) -> list:
        def said(text, *uses):
            return {"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "text", "text": text}, *({"type": "tool_use", "name": n, "input": i} for n, i in uses)]}}
        ask = {"type": "user", "message": {"role": "user", "content": "Who sells the floor?"}}
        return [ask, said("Looking.", *tools), said("It is sold to the trade."), ask, said("Asked again.")]

    def test_prose_after_the_web_is_marked_until_the_next_request(self) -> None:
        mark = "AGENT (after a web page or search this turn): "
        for tool, web in ((("WebSearch", {"query": "floors"}), True),
                          (("Agent", {"subagent_type": "web-fetch", "prompt": "read"}), True),  # root-casing: a tool's name
                          (("Agent", {"subagent_type": "Explore", "prompt": "read"}), False),  # root-casing: a tool's name
                          (("mcp__Claude_Browser__navigate", {"url": "https://floors.example/x"}), True),
                          (("mcp__Claude_Browser__navigate", {"url": "http://localhost:5173/"}), False),
                          (("mcp__claude-in-chrome__browser_batch",
                            {"actions": [{"name": "navigate", "input": {"url": "https://floors.example"}}]}), True),
                          (("mcp__claude-in-chrome__get_page_text", {"tabId": 1}), True),
                          (("mcp__claude-in-chrome__javascript_tool", {"text": "document.body.innerText"}), True),
                          (("mcp__Claude_Browser__navigate", {"url": "floors.example/x"}), True),
                          (("mcp__Claude_Browser__navigate", {"url": "https://10.floors.example/"}), True),
                          (("mcp__Claude_Browser__navigate", {"url": "http://10.0.0.7:8080/"}), False),
                          (("mcp__Claude_Browser__navigate", {"url": "back"}), False),
                          (("Bash", {"command": "curl https://floors.example"}), False)):
            with self.subTest(tool=tool):
                text, _ = lc.condense_claude(self.rows(tool))
                self.assertIn("AGENT: Looking.", text)
                self.assertIn(("" if not web else mark) + ("AGENT: " if not web else "") + "It is sold to the trade.", text)
                self.assertIn("AGENT: Asked again.", text)

    def test_what_a_helper_read_on_the_web_is_marked(self) -> None:
        transcript = self.root / "s-1.jsonl"
        helpers = self.root / "s-1" / "subagents"
        helpers.mkdir(parents=True)
        for agent, tool in (("aweb", "WebFetch"), ("acode", "Read")):
            (helpers / f"agent-{agent}.jsonl").write_text(_lines([_assistant("Reading.", [(tool, {})])]), encoding="utf-8")

        def marked(*between) -> bool:
            rows = [_user("Who sells the floor?"), *between, _assistant("It is sold to the trade.")]
            text, _ = lc.condense_claude(rows, lambda agent: lc.helper_read_web(transcript, agent))
            return "AGENT (after a web page or search this turn): It is sold" in text

        def answered(agent, **more):
            return {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "Done."}]},
                    "toolUseResult": {"agentId": agent, **more}}

        def finished(agent):
            return {"type": "user", "origin": {"kind": "task-notification"}, "message": {
                "role": "user", "content": f"<task-notification>\n<task-id>{agent}</task-id>\n</task-notification>"}}
        for between, want in ((answered("aweb"), True), (answered("acode"), False),
                              (answered("aweb", isAsync=True), False), (finished("aweb"), True),
                              (finished("acode"), False), (finished("agone"), False)):
            with self.subTest(between=between):
                self.assertEqual(marked(between), want)

    def test_any_answer_but_an_empty_one_marks_the_lesson(self) -> None:
        for value, want in (("trade only", "trade only"), (["trade", " only "], "trade; only"), (True, "part of this lesson"),
                            ({"part": "x"}, "part of this lesson"), ("", ""), (None, ""), ([], ""), ([""], ""),
                            (False, ""), ("None.", "")):
            with self.subTest(value=value):
                self.assertEqual(lc._web_part(value), want)

    def test_antigravity_prose_is_marked_too_and_its_digest_keeps_it(self) -> None:
        said = {"source": "MODEL", "type": "PLANNER_RESPONSE", "content": "Trade only."}
        rows = [{"type": "USER_INPUT", "content": "Who?"},
                {**said, "content": "Looking.", "tool_calls": [{"name": "search_web", "args": {"query": "floors"}}]}, said,
                {"type": "USER_INPUT", "content": "And?"}, said]
        text = lc.condense_agy(rows, relayed=False)
        self.assertEqual(text.count("AGENT (after a web page or search this turn): Trade only."), 1)
        self.assertEqual(text.count("AGENT: Trade only."), 1)
        self.assertIn('write "from the web" beside', " ".join(lc.AGY_DIGEST_PROMPT.split()))

    def file(self, candidates, action) -> dict:
        lc._append_jsonl(lc.pending_dir() / "alpha.jsonl", {
            "host": lc.CLAUDE, "session": "s-alpha", "project": "alpha", "cwd": "", "collected": _NOW.isoformat(),
            "text": "OPERATOR: who sells the floor?", "hints": [], "relayed": False})
        before = set(self.cards())
        runner = FakeRunner(candidates=candidates, actions=[action], cost=0.0, search={"widget": [
            {"path": "memory/semantic/floors.md", "title": "Floors", "type": "reference", "summary": "floors"}]})
        out = self.compile(runner)["projects"][0]
        for c in set(self.cards()) - before:
            out["text"] = c.read_text(encoding="utf-8")
            c.unlink()
        return out

    def test_a_web_lesson_is_filed_untrusted_and_says_which_part(self) -> None:
        ours, web = _cand(), {**_cand(lesson="Floors are sold to the trade only."), "web": "sold to the trade only"}
        other = {**_cand(lesson="The mill closed for good in spring."), "web": "the mill closed"}
        new = {"action": "new", "title": "Who sells the floor", "type": "reference", "body": "Floors are sold to the trade only."}
        both = "sold to the trade only; the mill closed"
        for why, cands, named, part in (
                ("its candidate's", [ours, web], 2, "sold to the trade only"),
                ("not another candidate's", [ours, web], 1, ""),
                ("both candidates'", [web, other], [1, 2], both),
                ("no candidate named: any may be in it", [ours, web, other], None, both),
                ("a repeated lesson keeps its twin's", [{**web, "web": ""}, web], 1, "sold to the trade only"),
                ("an answer given as a list", [{**web, "web": [web["web"]]}], 1, "sold to the trade only"),
                ("none", [ours], 1, "")):
            with self.subTest(why):
                out = self.file(cands, {**new, "candidate": named})
                note = f"- From the web, not checked here: {part}\n"
                self.assertEqual("source: external-fetch" in out["text"], bool(part))
                self.assertEqual("trust: untrusted" in out["text"], bool(part))
                self.assertEqual("From the web" in out["text"], bool(part))
                self.assertEqual(out["actions"][0].get("web", ""), part)
                if part:
                    self.assertIn("## Evidence\n\n" + note, out["text"])

    def test_a_web_claim_added_to_a_card_is_marked_where_it_is_added(self) -> None:
        card = self.vault / "memory" / "semantic" / "floors.md"
        for web in ("sold to the trade only", ""):
            with self.subTest(web=web):
                card.write_text("---\ntitle: Floors\ntype: reference\ntrust: trusted\n---\n\nOak.\n", encoding="utf-8")
                self.file([{**_cand(), "web": web}], {"candidate": 1, "action": "augment", "target": "N1.1",
                                                      "kind": "evidence", "added": "Dealers only."})
                text = card.read_text(encoding="utf-8")
                self.assertIn("trust: trusted", text)
                self.assertIn("Dealers only." + (f" (From the web, not checked here: {web})" if web else "") + "\n", text)

    def test_a_web_lesson_never_supersedes_a_card(self) -> None:
        card = self.vault / "memory" / "semantic" / "old-rule.md"
        text = "---\ntitle: Old rule\ntype: convention\nlifecycle: active\n---\n\nAlways warm the widget cache.\n"
        for web in ("never warm it", ""):
            with self.subTest(web=web):
                card.write_text(text, encoding="utf-8")
                self.file([{**_cand(), "web": web}], {"candidate": 1, "action": "new", "title": "Widget cache rule",
                                                      "type": "convention", "body": "Never warm the widget cache."})
                self.assertEqual(text == card.read_text(encoding="utf-8"), bool(web))


class TestTheDigestHasNoTools(_Base):
    def test_it_runs_from_a_folder_whose_hook_refuses_every_tool(self) -> None:
        seen = {}

        def runner(argv, cwd=None, **kw):
            agents = Path(cwd) / ".agents"
            hooks = json.loads((agents / "hooks.json").read_text(encoding="utf-8"))
            (entry,) = [e for h in hooks.values() for e in h["PreToolUse"]]
            (hook,) = entry["hooks"]
            seen.update(cwd=cwd, matcher=entry["matcher"], files=sorted(p.name for p in Path(cwd).rglob("*")))
            seen["said"] = subprocess.run(hook["command"], shell=True, cwd=agents, input='{"tool": "x"}',
                                          capture_output=True, text=True).stdout
            return 0, "A digest.", ""
        self.assertEqual(lc.digest_agy("x", model="m", runner=runner).text, "A digest.")
        self.assertEqual(seen["matcher"], "*")
        self.assertEqual(json.loads(seen["said"])["decision"], "deny")
        self.assertEqual(seen["files"], [".agents", "deny.json", "hooks.json"], "and nothing to read there")
        self.assertFalse(Path(seen["cwd"]).exists())


class AReleaseIsHeldAgainstTheNotes(_Base):
    CARD = "memory/semantic/widget-updater.md"
    NOTE = ("---\ntitle: The widget updater\ntype: reference\n---\n\n"
            "The updater is `widget_update.py`. Test it before a release.\n")
    FIX = {"note": 1, "evidence": "`widget_update.py` is gone.", "why": "The script is gone.",
           "edits": [{"old": "The updater is `widget_update.py`.", "new": "The `widget` program updates itself."}]}

    def setUp(self) -> None:
        super().setUp()
        (self.vault / self.CARD).write_text(self.NOTE, encoding="utf-8")
        self.repos("alpha", "example/alpha")

    def repos(self, slug, repo) -> None:
        y = self.vault / "projects" / slug / "project.yaml"
        y.write_text(y.read_text(encoding="utf-8") + f"repositories:\n  - {repo}\n", encoding="utf-8")

    def runner(self, *, notes=None, day="06"):
        r = FakeRunner()
        r.notes = [self.FIX] if notes is None else notes
        r.releases = [{"tag_name": "v2", "published_at": f"2026-11-{day}T00:00:00Z",
                       "body": "### Removed\n\n- `widget_update.py` is gone. The `widget` program updates itself."}]
        return r

    def card(self) -> str:
        return (self.vault / self.CARD).read_text(encoding="utf-8")

    def test_a_note_a_release_made_untrue_is_changed_once(self) -> None:
        out = self.compile(self.runner())
        (rep,) = out["releases"]
        self.assertEqual((rep["repo"], rep["releases"], rep["error"]), ("example/alpha", ["v2"], ""))
        self.assertIn("\nThe `widget` program updates itself. Test it before a release.\n", self.card())
        self.assertGreaterEqual(out["total_cost_usd"], 0.05)
        again = self.runner()
        self.assertEqual(self.compile(again)["releases"], [])
        self.assertEqual(again.prompts("You keep the notes"), [], "a release is asked about once")
        last = lc._read_jsonl(lc.state_dir() / "runs.jsonl")
        self.assertEqual(last[0]["releases"][0]["rewritten"][0]["edits"], self.FIX["edits"])

    def test_a_check_that_failed_is_made_again(self) -> None:
        bad = self.runner()
        real = bad.__call__
        def failing(argv, input_text=None, **kw):
            if argv[0] == "claude" and "You keep the notes" in (input_text or ""):
                return 1, "", "Not logged in"
            return real(argv, input_text=input_text, **kw)
        self.assertIn("Not logged in", self.compile(failing)["releases"][0]["error"])
        self.assertEqual(self.card(), self.NOTE)
        self.compile(self.runner())
        self.assertIn("updates itself", self.card())

    def test_someone_elses_repository_is_not_taken_at_its_word(self) -> None:
        y = self.vault / "projects" / "alpha" / "project.yaml"
        y.write_text(y.read_text(encoding="utf-8").replace("example/alpha", "stranger/alpha"), encoding="utf-8")
        runner = self.runner()
        self.assertEqual(self.compile(runner)["releases"], [])
        self.assertEqual(self.card(), self.NOTE)

    def test_a_dry_run_changes_no_note_and_no_bookmark(self) -> None:
        out = self.compile(self.runner(), dry_run=True)
        self.assertEqual(len(out["releases"][0]["rewritten"]), 1)
        self.assertEqual(self.card(), self.NOTE)
        self.assertFalse(lc.releases_path().exists())

    def test_a_note_kept_apart_from_the_project_is_not_shown(self) -> None:
        y = self.vault / "projects" / "beta" / "project.yaml"
        y.write_text(y.read_text(encoding="utf-8") + f"recall_cwd_match:\n  - {self.root}/code/beta\n", encoding="utf-8")
        (self.vault / self.CARD).write_text(self.NOTE.replace("type: reference", "type: reference\nproject: beta"),
                                            encoding="utf-8")
        runner = self.runner()
        out = self.compile(runner)
        self.assertEqual((out["releases"][0]["shown"], out["releases"][0]["error"]), (0, ""))
        self.assertEqual(runner.prompts("You keep the notes"), [])

    def many(self, n: int, size: int = 11_000) -> "FakeRunner":
        r = self.runner(notes=[])
        r.releases = [{"tag_name": f"v{i}", "published_at": f"2026-11-06T{i:02d}:00:00Z",
                       "body": "- `widget_update.py` is gone.\n" + "x" * size} for i in range(n)]
        r.cost = 0.25
        return r

    def session(self) -> None:
        self.transcript("-x", "s1", [_user("First the alpha fact."), _assistant("ok", [("Bash", {"command": "ls"})])],
                        cwd=self.repo)
        self.collect()

    def test_the_checks_share_one_projects_money_and_go_on_the_next_night(self) -> None:
        self.session()
        out = self.compile(self.many(6))
        spent = sum(r["cost_usd"] for r in out["releases"])
        self.assertLess(spent, lc.PROJECT_CAP_USD + 0.25)
        self.assertEqual((out["releases"][-1]["waiting"], out["releases"][-1]["error"]), (True, ""))
        self.assertEqual(out["projects"][0]["error"], "", "the lessons still have their money")
        done = [v for r in out["releases"] if not r["waiting"] for v in r["releases"]]
        later = self.compile(self.many(6), now=_NOW + timedelta(days=1))
        self.assertEqual(later["releases"][0]["releases"], [f"v{len(done)}"], "nothing is read twice or skipped")

    def test_a_reply_or_a_fault_in_the_check_costs_no_lesson(self) -> None:
        self.session()
        r = self.runner()
        r.notes = True
        out = self.compile(r)
        self.assertIn("form asked for", out["releases"][0]["error"])
        self.assertEqual(out["projects"][0]["error"], "")
        self.session()
        with mock.patch.object(lc, "_own_repositories", side_effect=RuntimeError("boom")):
            self.assertIn("boom", self.compile(self.runner())["releases"][0]["error"])

    def test_a_repository_two_projects_list_is_held_against_the_notes_of_both(self) -> None:
        self.repos("beta", "example/alpha")
        y = self.vault / "projects" / "beta" / "project.yaml"
        y.write_text(y.read_text(encoding="utf-8") + f"recall_cwd_match:\n  - {self.root}/code/beta\n", encoding="utf-8")
        (self.vault / self.CARD).write_text(self.NOTE.replace("type: reference", "type: reference\nproject: beta"),
                                            encoding="utf-8")
        out = self.compile(self.runner())
        self.assertEqual([(r["project"], r["shown"]) for r in out["releases"]], [("alpha", 0), ("beta", 1)])
        self.assertIn("updates itself", self.card())

    def test_a_note_two_projects_may_see_is_asked_about_once(self) -> None:
        self.repos("beta", "example/alpha-old")
        runner = self.runner()
        runner.renamed = {"example/alpha-old": "example/alpha"}
        self.assertEqual([r["shown"] for r in self.compile(runner)["releases"]], [1, 0])
        self.assertEqual(len(runner.prompts("You keep the notes")), 1)

    def test_a_note_the_night_could_not_change_is_named_in_the_morning(self) -> None:
        import morning_note
        bad = {**self.FIX, "edits": [{"old": "words that are not there", "new": "x"}]}
        self.compile(self.runner(notes=[bad]))
        rec = lc._read_jsonl(lc.state_dir() / "runs.jsonl")[0]
        page = "\n".join(morning_note.rewritten_lines(rec))
        self.assertIn("could not change them: [[widget-updater]] (The script is gone.)", page)

    def test_a_check_run_by_hand_is_in_the_next_nights_record(self) -> None:
        r = self.runner()
        r.releases[0]["published_at"] = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        with mock.patch.object(lc, "subprocess_runner", r), mock.patch.object(lc, "open_budget", lambda *_a: (None, None)), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(lc.main(["check-releases", "--vault-path", str(self.vault)]), 0)
        self.assertIn("updates itself", self.card())
        self.assertGreater(lc._read_json(lc.spend_path(), {})["projects"][lc.RELEASES], 0)
        quiet = self.runner(notes=[])
        quiet.releases = []
        self.compile(quiet)
        (rep,) = lc._read_jsonl(lc.state_dir() / "runs.jsonl")[-1]["releases"]
        self.assertEqual((rep["rewritten"][0]["note"], bool(rep["by_hand"])), (self.CARD, True))
        self.assertFalse(lc.releases_by_hand_path().exists(), "it is told once")


if __name__ == "__main__":
    unittest.main()
