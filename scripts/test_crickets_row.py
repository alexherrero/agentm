#!/usr/bin/env python3
"""Tests for crickets_row.py — the proof page's "crickets" row (task 212 step 9).

Every test builds its own transcripts, loop records and doctor result in a
scratch directory; nothing reads this machine's own.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
_SKILL = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
for p in (_SKILL, _HERE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import crickets_row as cr  # noqa: E402
import machinery_doctor as md  # noqa: E402
import metrics_push as mp  # noqa: E402

TODAY = date(2026, 12, 17)
DAY = TODAY - timedelta(days=1)
NOW = datetime(2026, 12, 17, 6, 15).timestamp()

COST = "bash ${CLAUDE_PLUGIN_ROOT}/hooks/session-cost-capture/session-cost-capture.sh"
REFLECT_SH = 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/memory-reflect-stop/memory-reflect-stop.sh"'
REFLECT_GO = '"${AGENTM_HOME:-$HOME/.local/share/agentm/current}/bin/agentmd" hook memory-reflect-stop'


def at(hour: float, day: date = DAY) -> float:
    return datetime(day.year, day.month, day.day).timestamp() + hour * 3600


def stamp(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.250Z")


def rec(when: float, **fields) -> dict:
    return {"uuid": str(uuid.uuid4()), "timestamp": stamp(when), **fields}


def hook(when: float, kind="hook_success", event="Stop", command="command hook 1", turn=None, **over) -> dict:
    a = {"type": kind, "hookEvent": event, "hookName": event, "command": command, "exitCode": 0,
         "stderr": "", "stdout": "", "toolUseID": turn or str(uuid.uuid4())}
    a.update(over)
    return rec(when, type="attachment", attachment=a)


def turn_end(when: float, commands, turn="turn-1") -> dict:
    return rec(when, type="system", subtype="stop_hook_summary", toolUseID=turn, hookCount=len(commands),
               hookInfos=[{"command": c, "durationMs": 5} for c in commands])


def result(when: float, text: str, tool="toolu_1", is_error=True) -> dict:
    return rec(when, type="user", message={"content": [
        {"type": "tool_result", "tool_use_id": tool, "is_error": is_error, "content": text}]})


def loop(when: float, **passes) -> dict:
    """`correctness=[["real", "noise"], []]` is a pass of two rounds."""
    return {"version": 1, "created": stamp(when - 60), "updated": stamp(when)[:19] + "Z", "passes": [
        {"name": n.replace("_", "-"), "rounds": [
            {"n": i + 1, "findings": [{"class": c, "line": "a.py:1", "text": "private words"} for c in found]}
            for i, found in enumerate(rounds)]} for n, rounds in passes.items()]}


class Scratch:
    def __init__(self, td: Path):
        self.transcripts, self.projects = td / "transcripts", td / "vault" / "projects"
        self.repo, self.state = td / "repo", td / "state"
        for d in (self.transcripts, self.projects, self.repo):
            d.mkdir(parents=True)

    def session(self, *records, name="s1", folder="proj", raw=None, mtime=None) -> Path:
        p = self.transcripts / folder / f"{name}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(raw if raw is not None else "".join(json.dumps(r) + "\n" for r in records).encode())
        t = mtime if mtime is not None else at(23)
        os.utime(p, (t, t))
        return p

    def loop(self, body, name="loop-step-1.json", task="projects/demo/tasks/001-a", when=None) -> Path:
        base = self.repo if task == ".harness" else self.projects.parent
        p = base / task / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body if isinstance(body, str) else json.dumps(body))
        t = when if when is not None else at(23)
        os.utime(p, (t, t))
        return p

    def doctor(self, fail=0, when=NOW - 300, **over):
        body = {"at": when, "summary": {"OK": 54, "WARN": 1, "FAIL": fail, "UNVERIFIED": 3},
                "failing": ["backup-push"][:fail]}
        body.update(over)
        p = self.state.joinpath(*cr.DOCTOR_RECORD)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(body))

    def good_day(self, **doctor):
        """One turn ending with two hooks, one of them crickets', and one loop record."""
        self.session(turn_end(at(10), [REFLECT_SH, COST, "callback"]))
        self.loop(loop(at(11), correctness=[["real", "misread"], []], done_check=[["real"], []]))
        self.doctor(**doctor)

    def row(self, now=NOW, **kw):
        return cr.row(now=now, transcripts=self.transcripts, projects=self.projects, repos=[self.repo],
                      state=self.state, **kw)


@contextlib.contextmanager
def scratch():
    with tempfile.TemporaryDirectory() as td:
        yield Scratch(Path(td))


class TheState(unittest.TestCase):
    def test_a_day_of_use_with_nothing_broken_reads_proven_with_its_date_and_counts(self):
        with scratch() as s:
            s.good_day()
            r = s.row()
        self.assertEqual((r["state"], r["day"], r["evidence"]), (cr.PROVEN, "2026-12-16", "2026-12-16"))
        self.assertEqual({k: r["hooks"][k] for k in ("runs", "failed", "refused")},
                         {"runs": 2, "failed": 0, "refused": 0})
        self.assertEqual(r["loops"], {"records": 1, "passed": 1, "needs_work": 1, "findings": 2, "real": 1})
        self.assertEqual(r["doctor"]["counts"], {"OK": 54, "WARN": 1, "FAIL": 0, "UNVERIFIED": 3})

    def test_a_day_with_no_use_reads_stale_and_names_the_last_one(self):
        with scratch() as s:
            s.session(turn_end(at(10, DAY - timedelta(days=3)), [COST]))
            s.doctor()
            r = s.row()
        self.assertEqual((r["state"], r["used"], r["evidence"]), (cr.STALE, False, "2026-12-13"))
        self.assertIn("last used on 2026-12-13", r["why"])

    def test_an_empty_machine_reads_stale_even_with_a_healthy_or_failing_doctor(self):
        for fail in (0, 1):
            with scratch() as s:
                s.doctor(fail=fail)
                r = s.row()
            self.assertEqual((r["state"], r["evidence"]), (cr.STALE, None))

    def test_hooks_of_agentm_alone_are_not_crickets_use(self):
        for command in (REFLECT_SH, REFLECT_GO, "command hook 1"):
            with scratch() as s:
                s.session(turn_end(at(10), [command]), hook(at(10), command=command))
                s.doctor()
                self.assertEqual(s.row()["state"], cr.STALE, command)

    def test_a_recalled_note_that_names_a_crickets_hook_is_not_crickets_use(self):
        with scratch() as s:
            s.session(hook(at(10), event="UserPromptSubmit", command="command hook",
                           stdout="[session-cost-capture] a note about it",
                           stderr="[memory-recall-prompt-submit] Loaded [session-cost-capture]"))
            s.doctor()
            self.assertFalse(s.row()["used"])

    def test_a_masked_crickets_hook_is_known_by_how_it_signs_its_log_line(self):
        with scratch() as s:
            s.session(hook(at(10), command="command hook 3", stderr="[session-cost-capture] wrote 1 event(s)\n"))
            s.doctor()
            self.assertEqual(s.row()["state"], cr.PROVEN)

    def test_a_loop_record_alone_is_use(self):
        with scratch() as s:
            s.loop(loop(at(11), done_check=[[]]))
            s.doctor()
            self.assertEqual(s.row()["state"], cr.PROVEN)

    def test_a_hook_that_broke_fails_the_row_and_is_named(self):
        with scratch() as s:
            s.good_day()
            s.session(hook(at(12), "hook_non_blocking_error", command="command hook 1", exitCode=127),
                      hook(at(12), "hook_cancelled", event="PreToolUse", command=COST, timedOut=True),
                      hook(at(12), "hook_error_during_execution", event="PreToolUse", command="command hook 2"),
                      hook(at(12), "hook_cancelled", event="PreToolUse", command=COST), name="s2")
            r = s.row()
        self.assertEqual((r["state"], r["hooks"]["failed"]), (cr.FAILED, 3))
        self.assertEqual(r["hooks"]["failures"], {"command hook 1 at Stop, exit 127": 1,
                                                  "command hook 2 at PreToolUse, did not run": 1,
                                                  "session-cost-capture at PreToolUse, out of time": 1})
        self.assertIn("3 hook runs failed", r["why"])

    def test_a_refusal_more_work_and_findings_do_not_fail_the_row(self):
        with scratch() as s:
            s.good_day()
            s.session(result(at(12), "PreToolUse:Bash hook error: [command hook 2]: no"), name="s2")
            r = s.row()
        self.assertEqual((r["state"], r["hooks"]["refused"], r["loops"]["needs_work"]), (cr.PROVEN, 1, 1))

    def test_a_doctor_failure_fails_the_row_and_is_named(self):
        with scratch() as s:
            s.good_day(fail=1)
            r = s.row()
        self.assertEqual(r["state"], cr.FAILED)
        self.assertIn("backup-push", r["why"])

    def test_a_doctor_result_past_its_limit_or_missing_reads_stale(self):
        with scratch() as s:
            s.good_day(when=NOW - cr.DOCTOR_MAX_AGE + 60)
            self.assertEqual(s.row()["state"], cr.PROVEN)
            s.doctor(when=NOW - cr.DOCTOR_MAX_AGE - 60, fail=1)
            r = s.row()
            self.assertEqual((r["state"], r["doctor_current"]), (cr.STALE, False))
            s.state.joinpath(*cr.DOCTOR_RECORD).unlink()
            self.assertEqual(s.row()["state"], cr.STALE)


class Unreadable(unittest.TestCase):
    """A record that can't be read is FAILED, and its counts are never zero."""

    def failed(self, s, source):
        r = s.row()
        self.assertEqual(r["state"], cr.FAILED)
        self.assertGreaterEqual(r["unreadable"][source], 1)
        return r, cr.numbers(r)

    def test_a_torn_transcript_line(self):
        good = json.dumps(turn_end(at(10), [COST])).encode()
        for torn in (good[:-40] + b"\n" + good + b"\n", good + b"\n" + b'{"x": "hook error",,}\n', good[:-40]):
            with scratch() as s:
                s.good_day()
                s.session(raw=torn, name="torn")
                r, n = self.failed(s, "transcripts")
            self.assertIsNone(r["hooks"])
            self.assertFalse([k for k in n if k.startswith("hook_")])
            self.assertEqual(n["review_findings_1d"], 2)

    def test_a_torn_line_from_another_day_or_one_still_being_written_is_not_a_fault(self):
        old = json.dumps(turn_end(at(10, DAY - timedelta(days=2)), [COST])).encode()
        now = json.dumps(turn_end(at(10), [COST])).encode()
        with scratch() as s:
            s.good_day()
            s.session(raw=old[:-3] + b"\n", name="old")
            s.session(raw=now[:-3], name="live", mtime=NOW - 5)
            self.assertEqual(s.row()["state"], cr.PROVEN)

    def test_no_transcripts_folder(self):
        with scratch() as s:
            s.good_day()
            s.transcripts = s.transcripts / "gone"
            r, _ = self.failed(s, "transcripts")
        self.assertIsNone(r["hooks"])

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0, "needs file modes")
    def test_a_file_or_folder_that_may_not_be_opened(self):
        with scratch() as s:
            s.good_day()
            for p, source in ((s.session(name="shut"), "transcripts"),
                              (s.transcripts / "proj", "transcripts"),
                              (s.projects / "demo" / "tasks" / "001-a", "loop records")):
                mode = p.stat().st_mode
                p.chmod(0)
                try:
                    self.failed(s, source)
                finally:
                    p.chmod(mode)

    def test_a_loop_record_of_the_day_that_is_not_one(self):
        for body in ("{", "[]", '{"passes": 3}', '{"passes": [{"name": "correctness"}]}',
                     '{"passes": [{"name": "done-check", "rounds": [{"n": 1}]}]}', "[" * 200_000,
                     '{"passes": [], "updated": "soon"}',
                     '{"passes": [{"name": "done-check", "rounds": [{"findings": ["real", null]}]}]}',
                     '{"passes": [{"name": "done-check", "rounds": [{"findings": [{"line": "a:1"}]}]}]}'):
            with scratch() as s:
                s.good_day()
                s.loop(body, name="loop-bad.json")
                r, n = self.failed(s, "loop records")
            self.assertIsNone(r["loops"])
            self.assertFalse([k for k in n if k.startswith(("done_", "review_"))])
            self.assertEqual(n["hook_runs_1d"], 2)

    def test_a_hooks_record_that_cannot_say_when_or_which(self):
        undated = hook(at(10), "hook_non_blocking_error")
        undated["timestamp"] = "soon"
        short = turn_end(at(10), [COST], "t9")
        for bad in (undated, {**short, "hookInfos": None}, {**short, "hookCount": 3}):
            with scratch() as s:
                s.good_day()
                s.session(bad, name="s2")
                r, _ = self.failed(s, "transcripts")
            self.assertIsNone(r["hooks"])

    def test_the_vault_or_the_registry_that_cannot_be_found(self):
        with scratch() as s:
            s.good_day()
            engine, prefix = s.state / "engine", s.state / "prefix"
            engine.mkdir()
            prefix.mkdir()

            def row(root="", config=None, registry=None, daemon=""):
                for p, body in ((prefix / ".agentm-config.json", config), (engine / "repos.json", registry)):
                    p.unlink(missing_ok=True)
                    if body is not None:
                        p.write_text(body)
                env = {"AGENTM_STATE_DIR": str(engine), "AGENTM_INSTALL_PREFIX": str(prefix),
                       "MEMORY_ROOT": root, "MEMORY_VAULT_PATH": ""}
                import corpus_scorecard
                with mock.patch.dict(os.environ, env), \
                        mock.patch.object(corpus_scorecard, "memory_root_from_daemon", return_value=daemon):
                    return cr.row(now=NOW, transcripts=s.transcripts, state=s.state)

            vault, named = str(s.projects.parent), '{"vault_path": "/somewhere"}'
            for bad in (row(root=vault + "-gone"), row(config=named), row(config="{"), row(root=vault, registry="{")):
                self.assertEqual((bad["state"], bad["loops"]), (cr.FAILED, None))
            for good, records in ((row(root=vault), 1), (row(daemon=vault, config=named), 1), (row(), 0),
                                  (row(root=vault, registry=json.dumps(
                                      {"repos": [{"slug": "x", "root_path": str(s.repo / "gone")}]})), 1)):
                self.assertEqual((good["state"], good["loops"]["records"]), (cr.PROVEN, records))

    def test_a_broken_loop_record_from_another_day_is_not_this_days_fault(self):
        with scratch() as s:
            s.good_day()
            s.loop("{", name="loop-old.json", when=at(3, DAY - timedelta(days=4)))
            s.loop("{", name="loop-new.json", when=NOW - 60)
            self.assertEqual(s.row()["state"], cr.PROVEN)

    def test_a_doctor_result_that_is_not_one(self):
        for over in ({"summary": None}, {"summary": {"OK": 1}}, {"at": "today"}, {"at": NOW + 86400}, {"at": True},
                     {"summary": {"OK": -1, "WARN": 0, "FAIL": 0, "UNVERIFIED": 0}},
                     {"summary": {"OK": 0, "WARN": 0, "FAIL": 0, "UNVERIFIED": 0}}):
            with scratch() as s:
                s.good_day(**over)
                _, n = self.failed(s, "doctor result")
            self.assertFalse([k for k in n if k.startswith("doctor_")], over)

    def test_an_unreadable_day_never_says_crickets_was_not_used(self):
        with scratch() as s:
            s.session(raw=b"garbage\n")
            s.doctor()
            _, n = self.failed(s, "transcripts")
        self.assertNotIn("crickets_used_1d", n)
        self.assertEqual(n["crickets_unreadable_1d"], 1)


class TheHookCounts(unittest.TestCase):
    def hooks(self, *records, **kw):
        with scratch() as s:
            s.session(*records, **kw)
            return s.row()["hooks"]

    def test_the_end_of_a_turn_counts_its_silent_hooks_once_and_no_callbacks(self):
        got = self.hooks(hook(at(9), command="command hook 2", turn="t1"),
                         turn_end(at(9), ["command hook 1", "command hook 2", "command hook 3", "callback"], "t1"),
                         hook(at(9.5), turn="no-summary"))
        self.assertEqual(got["runs"], 4)

    def test_other_hooks_count_one_by_one_and_added_context_is_not_a_run(self):
        got = self.hooks(hook(at(9), event="SessionStart"), hook(at(9), event="PostToolUse"),
                         hook(at(9), "hook_additional_context", event="SessionStart"))
        self.assertEqual(got["runs"], 2)

    def test_a_refused_call_is_a_run_and_counts_once(self):
        text = "PreToolUse:Bash hook error: push-guard says no"
        got = self.hooks(result(at(9), text), result(at(9), text),
                         result(at(9), [{"type": "text", "text": text}], tool="toolu_2"),
                         hook(at(9), "hook_blocking_error", event="PostToolUse", turn="toolu_3"),
                         result(at(9), text, tool="toolu_3"))
        self.assertEqual((got["refused"], got["runs"], got["failed"]), (3, 3, 0))

    def test_output_that_only_talks_about_a_hook_error_is_not_a_refusal(self):
        text = "PreToolUse:Bash hook error: x"
        got = self.hooks(result(at(9), "Exit code 1\n" + text), result(at(9), text, tool="t2", is_error=False))
        self.assertEqual((got["refused"], got["runs"]), (0, 0))

    def test_a_record_copied_into_a_resumed_session_counts_once(self):
        with scratch() as s:
            r = hook(at(9), "hook_non_blocking_error", event="PostToolUse", exitCode=1)
            s.session(r, name="s1")
            s.session(r, name="s2")
            got = s.row()["hooks"]
        self.assertEqual((got["runs"], got["failed"]), (1, 1))

    def test_only_the_days_records_count_and_a_subagents_do_too(self):
        with scratch() as s:
            s.session(hook(at(-0.01), event="SessionStart"), hook(at(0), event="SessionStart"),
                      hook(at(23.99), event="SessionStart"), hook(at(24), event="SessionStart"), mtime=NOW)
            s.session(hook(at(5), event="SessionStart"), folder="proj/s1/subagents")
            self.assertEqual(s.row()["hooks"]["runs"], 3)

    def test_hooks_run_from_bash_and_from_agentmd_count_the_same(self):
        """agentm's hooks moved from Python to `agentmd hook <name>` (task 214)."""
        got = [self.hooks(turn_end(at(9), [c, COST]),
                          hook(at(9), "hook_non_blocking_error", command=c, turn="turn-1", exitCode=1))
               for c in (REFLECT_SH, REFLECT_GO)]
        self.assertEqual(got[0], got[1])
        self.assertEqual(got[0]["failures"], {"memory-reflect-stop at Stop, exit 1": 1})

    def test_a_failures_name_holds_no_path(self):
        got = self.hooks(hook(at(9), "hook_non_blocking_error", command="sh /opt/hidden/secret.sh", exitCode=2))
        self.assertEqual(got["failures"], {"a hook with no name at Stop, exit 2": 1})


class TheLoopCounts(unittest.TestCase):
    def test_every_place_a_record_lives_is_read_and_only_the_days(self):
        with scratch() as s:
            one = {"correctness": [["real"]]}
            s.loop(loop(at(1), **one))
            s.loop(loop(at(2), **one), task="projects/demo/completed/tasks/000-z")
            s.loop(loop(at(3), **one), task=".harness")
            s.loop(loop(at(4), **one), task=".harness", name="spec.json")
            s.loop(loop(at(-1), **one), name="loop-before.json")
            s.loop(loop(at(25), **one), name="loop-after.json", when=NOW)
            wt = s.repo / ".claude" / "worktrees" / "w" / ".harness" / "loop-w.json"
            wt.parent.mkdir(parents=True)
            wt.write_text(json.dumps(loop(at(5), **one)))
            os.utime(wt, (at(5), at(5)))
            got = s.row()["loops"]
        self.assertEqual((got["records"], got["findings"]), (4, 4))

    def test_a_record_from_before_crickets_wrote_times_goes_by_its_file(self):
        old = loop(at(1), correctness=[["real"]])
        del old["updated"]
        with scratch() as s:
            s.loop(old)
            s.loop(old, name="loop-later.json", when=NOW)
            self.assertEqual(s.row()["loops"]["records"], 1)

    def test_a_done_check_passes_when_no_finding_is_real(self):
        with scratch() as s:
            s.loop(loop(at(1), direction=[["tradeoff"]], done_check=[["real", "noise"], ["noise"], []]))
            got = s.row()["loops"]
        self.assertEqual((got["passed"], got["needs_work"], got["findings"], got["real"]), (2, 1, 1, 0))


class TheNumbers(unittest.TestCase):
    def test_only_listed_names_and_numbers_leave(self):
        with scratch() as s:
            s.good_day(fail=1)
            s.session(hook(at(12), "hook_non_blocking_error", command="sh /opt/hidden/secret.sh", exitCode=1),
                      name="s2")
            n = cr.numbers(s.row())
        self.assertEqual(n, {
            "crickets_unreadable_1d": 0, "crickets_used_1d": 1, "hook_runs_1d": 3, "hook_failed_1d": 1,
            "hook_refused_1d": 0, "done_check_passed_1d": 1, "done_check_needs_work_1d": 1,
            "review_findings_1d": 2, "review_findings_real_1d": 1, "doctor_ok": 54, "doctor_warn": 1,
            "doctor_fail": 1, "doctor_unverified": 3, "doctor_at": int(NOW - 300)})
        for name, value in n.items():
            self.assertRegex(mp.line(name, value, int(NOW)), r"^agentm [a-z0-9_]+=-?[0-9.e+]+ [0-9]+$")

    def test_a_day_with_no_use_sends_no_counts(self):
        with scratch() as s:
            s.session(hook(at(9), command="command hook 1"))
            s.doctor(when=NOW - cr.DOCTOR_MAX_AGE - 60)
            n = cr.numbers(s.row())
        self.assertEqual(n, {"crickets_unreadable_1d": 0, "crickets_used_1d": 0})


class ManyDaysAtOnce(unittest.TestCase):
    """One pass over the transcripts gives each day what `read_hooks` gives it."""

    DAYS = [DAY - timedelta(days=i) for i in range(4)]

    def both_ways(self, s, now=NOW) -> dict:
        got = cr.hooks_by_day(s.transcripts, self.DAYS, now)
        self.assertEqual(sorted(got), sorted(self.DAYS))
        for d in self.DAYS:
            alone = cr.read_hooks(s.transcripts, at(0, d), at(0, d + timedelta(days=1)), now)
            self.assertEqual((got[d].counts(), got[d].unreadable), (alone.counts(), alone.unreadable), d)
        return {d: (got[d].counts()["runs"], got[d].counts()["failed"]) for d in self.DAYS}

    def test_each_day_gets_its_own_hooks(self):
        d0, d1, d2, d3 = self.DAYS
        with scratch() as s:
            missing = dict(kind="hook_non_blocking_error", exitCode=127)
            # A session that ran over midnight, copied when it was resumed, and one before the days asked for.
            over = [hook(at(23.9, d1), event="SessionStart", **missing), turn_end(at(0.1, d0), [COST, REFLECT_GO], turn="t")]
            s.session(*over, name="a")
            s.session(*over, hook(at(9, d0), event="SessionStart"), name="b")
            s.session(hook(at(5, d3), event="PreToolUse", **missing), hook(at(5, d3 - timedelta(days=1)), event="SessionStart"),
                      name="c", mtime=at(6, d3))
            self.assertEqual(self.both_ways(s), {d0: (3, 0), d1: (1, 1), d2: (0, 0), d3: (1, 1)})

    def test_a_torn_line_counts_on_its_own_day_or_on_every_day_it_could_be_from(self):
        d0, d1, d2, d3 = self.DAYS
        timed = json.dumps(hook(at(9, d2))).encode()[:-9] + b"\n"
        with scratch() as s:
            s.session(raw=timed, name="a")
            self.both_ways(s)
            self.assertEqual({d for d, h in cr.hooks_by_day(s.transcripts, self.DAYS, NOW).items() if h.unreadable}, {d2})
            # This one can't say when: written on d1, it is from d1 or before.
            s.session(raw=b'{"attachment": {"type": "hook_succ\n', name="b", mtime=at(12, d1))
            self.both_ways(s)
            self.assertEqual({d for d, h in cr.hooks_by_day(s.transcripts, self.DAYS, NOW).items() if h.unreadable}, {d1, d2, d3})

    def test_an_id_that_is_not_one_spoils_only_its_own_day(self):
        d0, d1 = self.DAYS[:2]
        for odd in ({"uuid": ["x"]}, {"attachment": {**hook(0)["attachment"], "toolUseID": {}}}):
            with scratch() as s:
                s.session({**hook(at(9, d1)), **odd}, hook(at(9, d0), event="SessionStart"))
                self.both_ways(s)
                got = cr.hooks_by_day(s.transcripts, self.DAYS, NOW)
                self.assertEqual([got[d].unreadable for d in self.DAYS], [0, 1, 0, 0])
                self.assertEqual(got[d0].counts()["runs"], 1)

    def test_a_hook_that_failed_did_run(self):
        """A turn's summary can leave out a hook that has a record of its own."""
        with scratch() as s:
            s.session(hook(at(9), kind="hook_non_blocking_error", exitCode=127, turn="t"), turn_end(at(9), ["callback"], turn="t"))
            c = s.row()["hooks"]
        self.assertEqual((c["runs"], c["failed"]), (1, 1))

    def test_no_folder_is_no_answer_for_any_day(self):
        with scratch() as s:
            got = cr.hooks_by_day(s.transcripts / "gone", self.DAYS, NOW)
        self.assertTrue(all(h.unreadable for h in got.values()))
        self.assertEqual(cr.hooks_by_day(Path("/nowhere"), [], NOW), {})


class FailuresUnderFixedNames(unittest.TestCase):
    def test_only_names_from_the_lists_and_other(self):
        bad = "hook_non_blocking_error"
        with scratch() as s:
            s.session(hook(at(1), kind=bad, event="Stop", exitCode=127), hook(at(2), kind=bad, event="PreToolUse", exitCode=1),
                      hook(at(3), kind=bad, event="AnEventNobodyKnows", exitCode=77),
                      hook(at(4), kind=bad, event=["odd"], exitCode="127"), hook(at(5), kind=bad, event="Stop", exitCode=True),
                      hook(at(6), kind="hook_error_during_execution", event="SessionStart"),
                      hook(at(7), kind="hook_cancelled", event="SessionEnd", timedOut=True))
            c = s.row()["hooks"]
        self.assertEqual(c["failed"], 7)
        self.assertEqual(c["by_event"], {"stop": 2, "other": 2, "pre_tool_use": 1, "session_start": 1, "session_end": 1})
        self.assertEqual(c["by_exit"], {"other": 3, "127": 1, "1": 1, "not_started": 1, "out_of_time": 1})


class TheCommandLine(unittest.TestCase):
    def test_it_reads_the_configured_folders_and_prints_the_row(self):
        with scratch() as s:
            now = time.time()
            yesterday = date.fromtimestamp(now) - timedelta(days=1)
            s.session(turn_end(at(10, yesterday), [COST]), mtime=at(10, yesterday))
            env = {"AGENTM_CLAUDE_PROJECTS": str(s.transcripts), "MEMORY_ROOT": str(s.projects.parent),
                   "AGENTM_STATE_DIR": str(s.state / "engine"), "AGENTM_RUNNER_HOME": str(s.state / "runner")}
            out = io.StringIO()
            with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out):
                self.assertEqual(cr.main([]), 0)
                self.assertEqual(cr.main(["--json", "--day", yesterday.isoformat()]), 0)
        text, as_json = out.getvalue().splitlines()
        self.assertTrue(text.startswith(f"crickets: STALE ({yesterday}). 1 hook run recorded, 0 failed"), text)
        self.assertEqual(json.loads(as_json)["hooks"]["runs"], 1)

    @unittest.skipUnless(hasattr(time, "tzset"), "needs tzset")
    def test_the_day_is_the_local_one(self):
        self.addCleanup(time.tzset)  # after the environment is back
        for tz in ("Pacific/Kiritimati", "Pacific/Pago_Pago"):
            with mock.patch.dict(os.environ, {"TZ": tz}), scratch() as s:
                time.tzset()
                s.session(hook(at(0.5), event="SessionStart"), hook(at(23.5), event="SessionStart"))
                now = datetime(2026, 12, 17, 6, 15).timestamp()
                self.assertEqual(s.row(now=now)["hooks"]["runs"], 2, tz)


class TheDoctorsRecord(unittest.TestCase):
    def test_what_the_doctor_keeps_is_what_the_row_reads(self):
        checks = [md.Check("runner-cycle", "OK", "x"), md.Check("backup-push", "FAIL", "/opt/hidden/x: stale")]
        with scratch() as s:
            s.good_day()
            p = md.write_record(checks, state_root=s.state, now=NOW - 60)
            text = p.read_text()
            r = s.row()
        self.assertEqual(p, s.state.joinpath(*cr.DOCTOR_RECORD))
        self.assertNotIn("hidden", text)
        self.assertEqual(r["doctor"], {"at": int(NOW - 60), "failing": ["backup-push"],
                                       "counts": {"OK": 1, "WARN": 0, "FAIL": 1, "UNVERIFIED": 0}})
        self.assertEqual(r["state"], cr.FAILED)

    def test_only_the_flag_keeps_a_record(self):
        checks = [md.Check("runner-cycle", "OK", "x")]
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, {"AGENTM_RUNNER_HOME": td}), \
                mock.patch.object(md, "run_inventory", return_value=checks), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(md.main([]), 0)
            self.assertFalse(md.record_path().exists())
            self.assertEqual(md.main(["--record"]), 0)
            self.assertTrue(md.record_path().is_file())
            self.assertTrue(str(md.record_path()).startswith(td))


if __name__ == "__main__":
    unittest.main()
