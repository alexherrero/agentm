#!/usr/bin/env python3
"""Tests for harness/skills/memory/scripts/recall_misses.py (task 215, step 2).

The night's matches — a lesson the compile tied to a card already on file —
sorted into missed, given but unused, and unknown, with no model call. Every
session, card and transcript here is made up. Card birth times are injected,
so no test reads a real git history; `claude` and `agy` on PATH are stubs that
record any call and fail, and tearDown asserts none was made.

Run: python3 scripts/test_recall_misses.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parent.parent
_SKILL = _REPO / "harness" / "skills" / "memory" / "scripts"
sys.path.insert(0, str(_SKILL))

import lesson_compile  # noqa: E402
import recall_misses as rm  # noqa: E402

# Noon UTC keeps every night on one local date in any zone but the far edges;
# the tests read the date back through the module's own `night_of`.
T0 = datetime(2026, 3, 10, 12, 0, tzinfo=timezone.utc)
SID_A = "aaaaaaaa-0000-4000-8000-000000000001"
SID_B = "bbbbbbbb-0000-4000-8000-000000000002"
SID_AGY = "cccccccc-0000-4000-8000-000000000003"


def _iso(t: datetime) -> str:
    return t.isoformat().replace("+00:00", "Z")


def _prompt(t, text="how do I make the widget wait"):
    return {"type": "user", "timestamp": _iso(t), "uuid": f"u{t.timestamp()}",
            "message": {"role": "user", "content": text}}


def _injection(t, slugs):
    stderr = (f"[memory-recall-prompt-submit] Loaded {len(slugs)} relevant entries: {', '.join(slugs)} "
              f"(engine: daemon, 40ms, scope=memory-root, terms: 'widget wait')")
    return {"type": "attachment", "timestamp": _iso(t), "uuid": f"a{t.timestamp()}",
            "attachment": {"type": "hook_success", "hookName": "UserPromptSubmit", "stderr": stderr,
                           "stdout": "# recall hits (top 3 by daemon hybrid rank)", "exitCode": 0}}


def _instructions(text):
    return {"type": "attachment", "attachment": {"type": "instructions",
                                                 "files": [{"path": "/x/CLAUDE.md", "content": text}]}}


def _session_start(stdout):
    return {"type": "attachment", "attachment": {"type": "hook_success", "hookName": "SessionStart:startup",
                                                 "hookEvent": "SessionStart", "stdout": stdout, "content": ""}}


def _reply(t, text="done"):
    return {"type": "assistant", "timestamp": _iso(t), "message": {"role": "assistant", "content": text}}


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.memory = root / "vault" / "agent"
        (self.memory / "memory" / "procedural").mkdir(parents=True)
        self.vault = root / "vault"
        self.claude = root / "claude" / "projects"
        self.claude.mkdir(parents=True)
        self.agy = root / "gemini" / "antigravity-cli"
        self.agy.mkdir(parents=True)
        self.out = root / "state" / "recall-misses"
        self.births: dict = {}
        self.bin = root / "bin"
        self.bin.mkdir()
        self.stub_log = root / "stub-calls.log"
        for name in ("claude", "agy"):
            stub = self.bin / name
            stub.write_text(f"#!/bin/sh\necho {name} >> '{self.stub_log}'\nexit 97\n", encoding="utf-8")
            stub.chmod(0o755)
        self._env = mock.patch.dict(os.environ, {
            "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
            "AGENTM_STATE_DIR": str(root / "state"),
            "AGENTM_CLAUDE_PROJECTS": str(self.claude),
            "AGENTM_AGY_ROOTS": str(self.agy),
        })
        self._env.start()

    def tearDown(self):
        self._env.stop()
        called = self.stub_log.read_text(encoding="utf-8") if self.stub_log.exists() else ""
        self.tmp.cleanup()
        self.assertEqual(called, "", "a model program was reached")

    # fixtures

    def card(self, stem, *, born=None, created="2026-01-05", title=None):
        rel = f"memory/procedural/{stem}.md"
        p = self.memory / rel
        title = title or stem.replace("-", " ").capitalize()
        p.write_text(f"---\ntitle: {title}\ncreated: {created}\n---\n\nA made-up lesson.\n", encoding="utf-8")
        if born is not None:
            self.births[p.resolve()] = born
        return rel

    def transcript(self, sid, rows, folder="-code-alpha"):
        d = self.claude / folder
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{sid}.jsonl"
        p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return p

    def ctx(self, always_load=()):
        return {"memory_root": self.memory, "vault_root": self.vault, "claude_root": self.claude,
                "agy_roots": [self.agy], "traffic": rm.load_traffic(),
                "born": lambda p: self.births.get(Path(p).resolve()), "always_load": set(always_load)}

    def run_rec(self, at, actions, searched, project="alpha"):
        return {"at": at.isoformat(), "projects": [{"project": project, "searched": searched,
                                                     "actions": actions}]}

    def sort(self, run, *, since, counted=None, **kw):
        return rm.sort_run(run, since=since, counted={} if counted is None else counted, **self.ctx(**kw))

    def one_match(self, card_rel, sessions=(SID_A,), action="augment"):
        """A run at T0 whose one decision matched `card_rel` as N1.1."""
        searched = [{"title": "Make the widget wait", "neighbours": [card_rel]}]
        act = {"action": action, "target": "N1.1" if action == "augment" else "",
               "why": "N1.1 already says it." if action == "drop" else "Adds a case.",
               "title": "", "sessions": list(sessions), "sessions_from": "draft"}
        return self.run_rec(T0, [act], searched)

    def worked_session(self, sid=SID_A, injected=(), head=()):
        """A session the night read: it started an hour before the run."""
        start = T0 - timedelta(hours=3)
        rows = list(head) + [_prompt(start)]
        if injected:
            rows.append(_injection(start + timedelta(seconds=1), list(injected)))
        rows += [_reply(start + timedelta(minutes=30))]
        return self.transcript(sid, rows)


class TheTargets(_Base):
    def test_an_augment_names_its_card_by_target_and_a_drop_by_its_reason(self):
        searched = [{"neighbours": ["memory/a.md", "memory/b.md"]}, {"neighbours": ["memory/c.md"]}]
        self.assertEqual(rm.targets({"action": "augment", "target": "N1.2"}, searched), ["memory/b.md"])
        self.assertEqual(rm.targets({"action": "drop", "target": "", "why": "N2.1 and N1.1 say it"}, searched),
                         ["memory/c.md", "memory/a.md"])

    def test_a_lesson_from_tonight_a_bad_ref_and_a_new_lesson_name_no_card(self):
        searched = [{"neighbours": ["memory/a.md"]}]
        self.assertEqual(rm.targets({"action": "augment", "target": "T1"}, searched), [])
        self.assertEqual(rm.targets({"action": "drop", "why": "N4.1 and N1.9 say it"}, searched), [])
        self.assertEqual(rm.targets({"action": "drop", "why": "over the five-action limit"}, searched), [])
        self.assertEqual(rm.targets({"action": "new", "target": "N1.1"}, searched), [])


class TheTwoKinds(_Base):
    def test_a_card_on_file_and_not_injected_is_missed(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=20))
        self.worked_session(injected=["something-else"])
        rec = self.sort(self.one_match(rel), since=T0 - timedelta(days=1))
        self.assertEqual([m["stem"] for m in rec[rm.MISSED]], ["make-the-widget-wait"])
        self.assertEqual(rec[rm.UNUSED], [])
        self.assertEqual(rec[rm.MISSED][0]["session"], SID_A)

    def test_a_card_injected_and_worked_out_again_is_given_but_unused(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=20))
        self.worked_session(injected=["make-the-widget-wait"])
        rec = self.sort(self.one_match(rel, action="drop"), since=T0 - timedelta(days=1))
        self.assertEqual([m["stem"] for m in rec[rm.UNUSED]], ["make-the-widget-wait"])
        self.assertEqual(rec[rm.MISSED], [])

    def test_an_injection_after_the_compile_ran_does_not_count(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=20))
        p = self.worked_session()
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(_injection(T0 + timedelta(hours=2), ["make-the-widget-wait"])) + "\n")
        rec = self.sort(self.one_match(rel), since=T0 - timedelta(days=1))
        self.assertEqual(len(rec[rm.MISSED]), 1)


class TheExclusions(_Base):
    def test_an_always_load_card_is_not_missed(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=20))
        self.worked_session()
        rec = self.sort(self.one_match(rel), since=T0 - timedelta(days=1), always_load={"make-the-widget-wait"})
        self.assertEqual(rec[rm.MISSED], [])
        self.assertEqual([e["reason"] for e in rec["excluded"]], [rm.ALWAYS_LOAD])

    def test_a_card_in_the_project_s_instructions_is_not_missed(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=20))
        self.worked_session(head=[_instructions("Rules: see make-the-widget-wait before touching it.")])
        rec = self.sort(self.one_match(rel), since=T0 - timedelta(days=1))
        self.assertEqual(rec[rm.MISSED], [])
        self.assertEqual([e["reason"] for e in rec["excluded"]], [rm.STANDING])

    def test_a_card_a_session_start_hook_loaded_by_title_is_not_missed(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=20),
                        title="Always make the widget wait for its lock")
        self.worked_session(head=[_session_start("### Always make the widget wait for its lock\n...")])
        rec = self.sort(self.one_match(rel), since=T0 - timedelta(days=1))
        self.assertEqual([e["reason"] for e in rec["excluded"]], [rm.STANDING])

    def test_a_card_written_during_the_session_is_not_counted(self):
        # Written between the session's first record (T0-3h) and its last (T0-2h30).
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(hours=2, minutes=45))
        self.worked_session()
        rec = self.sort(self.one_match(rel), since=T0 - timedelta(days=1))
        self.assertEqual(rec[rm.MISSED], [])
        self.assertEqual([e["reason"] for e in rec["excluded"]], [rm.DURING])

    def test_a_card_made_from_the_same_session_s_earlier_part_is_not_counted(self):
        # The conversation began weeks ago; a compile made the card from an
        # earlier part, and the card's evidence names the session.
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=9))
        p = self.memory / rel
        p.write_text(p.read_text(encoding="utf-8") + f"\n## Evidence\n\n- session {SID_A[:8]}\n", encoding="utf-8")
        start = T0 - timedelta(days=30)
        self.transcript(SID_A, [_prompt(start), _reply(start + timedelta(minutes=5)),
                                _prompt(T0 - timedelta(hours=3)), _reply(T0 - timedelta(hours=2))])
        rec = self.sort(self.one_match(rel), since=T0 - timedelta(days=1))
        self.assertEqual(rec[rm.MISSED], [])
        self.assertEqual([e["reason"] for e in rec["excluded"]], [rm.DURING])

    def test_a_long_session_can_still_miss_a_card_another_session_wrote(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=9))
        start = T0 - timedelta(days=30)
        self.transcript(SID_A, [_prompt(start), _reply(start + timedelta(minutes=5)),
                                _prompt(T0 - timedelta(hours=3)), _reply(T0 - timedelta(hours=2))])
        rec = self.sort(self.one_match(rel), since=T0 - timedelta(days=1))
        self.assertEqual(len(rec[rm.MISSED]), 1)

    def test_a_card_written_after_the_session_is_not_counted_either(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(hours=1))
        self.worked_session()
        rec = self.sort(self.one_match(rel), since=T0 - timedelta(days=1))
        self.assertEqual([e["reason"] for e in rec["excluded"]], [rm.AFTER])

    def test_a_card_dated_only_by_the_session_s_own_day_is_not_counted(self):
        # No git time; the frontmatter's day is the session's day, so it may
        # have been written in it.
        day = (T0 - timedelta(hours=3)).astimezone().date().isoformat()
        rel = self.card("make-the-widget-wait", born=None, created=day)
        self.worked_session()
        rec = self.sort(self.one_match(rel), since=T0 - timedelta(days=1))
        self.assertEqual([e["reason"] for e in rec["excluded"]], [rm.DURING])

    def test_a_card_dated_by_an_earlier_day_counts_without_a_git_time(self):
        rel = self.card("make-the-widget-wait", born=None, created="2026-01-05")
        self.worked_session()
        rec = self.sort(self.one_match(rel), since=T0 - timedelta(days=1))
        self.assertEqual(len(rec[rm.MISSED]), 1)

    def test_a_card_counts_once_in_seven_days(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=60))
        searched = [{"neighbours": [rel]}]

        def night(days, sid):
            at = T0 + timedelta(days=days)
            start = at - timedelta(hours=3)
            self.transcript(sid, [_prompt(start), _reply(start + timedelta(minutes=5))])
            act = {"action": "augment", "target": "N1.1", "why": "", "sessions": [sid]}
            run = self.run_rec(at, [act], searched)
            ctx = self.ctx()
            rec = rm.sort_run(run, since=at - timedelta(days=1),
                              counted=rm.counted_before(self.out, rm.night_of(at), run["at"]), **ctx)
            rm.write_record(self.out, rec)
            return rec

        first = night(0, "s0000000-0000-4000-8000-000000000000")
        again = night(3, "s3000000-0000-4000-8000-000000000003")
        week_on = night(7, "s7000000-0000-4000-8000-000000000007")
        self.assertEqual(len(first[rm.MISSED]), 1)
        self.assertEqual(again[rm.MISSED], [])
        self.assertTrue(again["excluded"][0]["reason"].startswith(rm.COUNTED))
        self.assertEqual(len(week_on[rm.MISSED]), 1)

    def test_two_sessions_in_one_night_count_the_card_once(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=20))
        self.worked_session(SID_A)
        self.worked_session(SID_B)
        rec = self.sort(self.one_match(rel, sessions=(SID_A, SID_B)), since=T0 - timedelta(days=1))
        self.assertEqual(len(rec[rm.MISSED]), 1)
        self.assertEqual(rec["counts"]["excluded"], {rm.COUNTED: 1})


class TheUnknowns(_Base):
    def test_an_antigravity_session_is_unknown_never_missed(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=20))
        (self.agy / "brain" / SID_AGY / ".system_generated" / "logs").mkdir(parents=True)
        rec = self.sort(self.one_match(rel, sessions=(SID_AGY,)), since=T0 - timedelta(days=1))
        self.assertEqual(rec[rm.MISSED], [])
        self.assertEqual(len(rec[rm.UNKNOWN]), 1)
        self.assertIn("Antigravity", rec[rm.UNKNOWN][0]["reason"])

    def test_a_transcript_gone_from_disk_is_unknown(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=20))
        rec = self.sort(self.one_match(rel), since=T0 - timedelta(days=1))
        self.assertEqual(rec[rm.MISSED], [])
        self.assertEqual(rec["counts"][rm.UNKNOWN], 1)

    def test_an_unknown_does_not_use_up_the_week(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=20))
        (self.agy / "brain" / SID_AGY).mkdir(parents=True)
        self.worked_session(SID_A)
        rec = self.sort(self.one_match(rel, sessions=(SID_AGY, SID_A)), since=T0 - timedelta(days=1))
        self.assertEqual((rec["counts"][rm.UNKNOWN], rec["counts"][rm.MISSED]), (1, 1))


class OlderNights(_Base):
    def test_a_night_without_session_ids_is_matched_by_project_and_date(self):
        (self.vault / "projects" / "alpha").mkdir(parents=True)
        code = Path(self.tmp.name) / "code" / "alpha"
        code.mkdir(parents=True)
        (self.vault / "projects" / "alpha" / "project.yaml").write_text(
            f"slug: alpha\ncode_paths:\n  - {code}\n", encoding="utf-8")
        import session_binding
        folder = session_binding.host_folder_name(str(code))
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=20))
        start = T0 - timedelta(hours=3)
        self.transcript(SID_A, [_prompt(start), _injection(start, ["make-the-widget-wait"])], folder=folder)
        self.transcript(SID_B, [_prompt(T0 - timedelta(days=5))], folder=folder)  # not that night
        run = self.one_match(rel)
        del run["projects"][0]["actions"][0]["sessions"]
        rec = self.sort(run, since=T0 - timedelta(days=1))
        self.assertEqual(len(rec[rm.UNUSED]), 1)
        self.assertEqual(rec[rm.UNUSED][0]["matched_by"], "project and date")
        self.assertEqual(rec[rm.UNUSED][0]["session"], "1 sessions of alpha")


class TheRecord(_Base):
    def test_a_second_run_the_same_night_adds_and_a_rerun_replaces(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=20))
        rel2 = self.card("keep-the-lock-short", born=T0 - timedelta(days=20))
        self.worked_session()
        first = self.sort(self.one_match(rel), since=T0 - timedelta(days=1))
        rm.write_record(self.out, first)
        later = self.one_match(rel2)
        later["at"] = (T0 + timedelta(minutes=30)).isoformat()
        second = self.sort(later, since=T0)
        rm.write_record(self.out, second)
        again = self.sort(later, since=T0)
        path = rm.write_record(self.out, again)
        rec = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(sorted(m["stem"] for m in rec[rm.MISSED]), ["keep-the-lock-short", "make-the-widget-wait"])
        self.assertEqual(len(rec["runs"]), 2)
        self.assertEqual(rec["counts"][rm.MISSED], 2)

    def test_the_night_sorts_the_latest_compile_run_and_writes_its_dated_record(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=20))
        self.worked_session()
        runs = Path(os.environ["AGENTM_STATE_DIR"]) / "lesson-compile" / "runs.jsonl"
        runs.parent.mkdir(parents=True)
        older = {"at": (T0 - timedelta(days=1)).isoformat(), "projects": []}
        runs.write_text(json.dumps(older) + "\n" + json.dumps(self.one_match(rel)) + "\n", encoding="utf-8")
        out = rm.sort_latest(memory_root=self.memory, ctx=self.ctx())
        self.assertEqual(out["counts"][rm.MISSED], 1)
        night = rm.night_of(T0).isoformat()
        self.assertTrue((rm.state_dir() / f"{night}.json").is_file())

    def test_the_compile_reports_a_sort_failure_and_carries_on(self):
        with mock.patch.object(rm, "sort_latest", side_effect=RuntimeError("boom")):
            out = lesson_compile.sort_recall_misses(self.memory)
        self.assertIn("boom", out["error"])

    def test_the_compile_s_night_writes_the_sort(self):
        rel = self.card("make-the-widget-wait", born=T0 - timedelta(days=20))
        self.worked_session()
        runs = Path(os.environ["AGENTM_STATE_DIR"]) / "lesson-compile" / "runs.jsonl"
        runs.parent.mkdir(parents=True)
        runs.write_text(json.dumps(self.one_match(rel)) + "\n", encoding="utf-8")
        with mock.patch.object(rm, "git_born", lambda _root: lambda p: self.births.get(Path(p).resolve())):
            out = lesson_compile.sort_recall_misses(self.memory)
        self.assertEqual(out["counts"][rm.MISSED], 1, out)


if __name__ == "__main__":
    unittest.main()
