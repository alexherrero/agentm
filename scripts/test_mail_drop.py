"""Tests for the mail drop: another machine sends AgentM's mail (task 212).

Nothing here reaches a real mail server or a real host. The relay is a small
SMTP server on this machine that keeps what it is sent; `ssh` is a script on a
scratch PATH that keeps its arguments and its message.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
_SKILL = _REPO / "harness" / "skills" / "memory" / "scripts"
for p in (_SKILL, _HERE / "health", _HERE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import field_brief  # noqa: E402
import mail_drop as md  # noqa: E402
import runner_pulse  # noqa: E402
import scorecard_delivery  # noqa: E402
import session_brief  # noqa: E402
import session_email  # noqa: E402
import weekly_email as w  # noqa: E402
import weekly_render  # noqa: E402

CASES = json.loads((_HERE / "fixtures" / "mail-drop-cases.json").read_text(encoding="utf-8"))["cases"]
POSIX = unittest.skipIf(os.name == "nt", "the stand-in ssh is a shell script")
HOST = "drop@example.com"
LAPSE = "Failed to authenticate: OAuth session expired and could not be refreshed"
# Monday 7 December 2026, noon local, wherever the test runs.
MONDAY = datetime(2026, 12, 7, 12, 0).timestamp()
DAY = 86400


def quiet(fn, *a, **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = fn(*a, **kw)
    return code, out.getvalue()


class Drop:
    """Stands in for `mail_drop.push`: keeps each message, answers as scripted."""

    def __init__(self, *answers):
        self.answers, self.messages = list(answers), []

    def __call__(self, drop, message):
        self.messages.append(message)
        return md.Result(self.answers.pop(0) if self.answers else md.ACCEPTED)


class Relay(socketserver.ThreadingTCPServer):
    """A mail relay that accepts everything and keeps the messages."""
    allow_reuse_address = True
    daemon_threads = True

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            say = lambda s: self.wfile.write(s.encode() + b"\r\n")  # noqa: E731
            say("220 relay.invalid")
            while True:
                line = self.rfile.readline().decode("utf-8", "replace").strip()
                verb = line[:4].upper()
                if not line or verb == "QUIT":
                    if line:
                        say("221 bye")
                    return
                if verb == "DATA":
                    say("354 go on")
                    body = []
                    while (row := self.rfile.readline()) not in (b".\r\n", b""):
                        body.append(row.decode("utf-8", "replace"))
                    self.server.messages.append("".join(body))
                say("250 ok")

    def __init__(self):
        super().__init__(("127.0.0.1", 0), self.Handler)
        self.messages: list = []
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"smtp://127.0.0.1:{self.server_address[1]}"


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mail-drop-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = self.tmp / "vault"
        self.mem = self.root / "agent"
        self.engine = self.tmp / "engine"
        self.prefix = self.tmp / "claude"
        self.runner = self.tmp / "runner"
        for d in (self.mem, self.engine, self.prefix, self.runner):
            d.mkdir(parents=True)
        self.relay = Relay()
        self.addCleanup(self.relay.server_close)
        self.addCleanup(self.relay.shutdown)
        self.configure({"host": HOST})
        for p in (
            mock.patch.dict(os.environ, {"AGENTM_STATE_DIR": str(self.engine),
                                         "AGENTM_INSTALL_PREFIX": str(self.prefix),
                                         "AGENTM_RUNNER_HOME": str(self.runner),
                                         "MEMORY_ROOT": str(self.mem)}),
            mock.patch.object(w.corpus_scorecard, "_agentmd", lambda a: {"health": {"alerts": []}}),
            mock.patch.object(w.runner_pulse, "grade", return_value=runner_pulse.Pulse("OK", "on time")),
            mock.patch.object(w.morning_note, "vault_offenders", return_value=[]),
            mock.patch.object(w.needs_review, "collect", return_value=[]),
        ):
            p.start()
            self.addCleanup(p.stop)

    def configure(self, drop, **weekly):
        cfg = {"plugins.autonomy.email_to": "me@example.com",
               "plugins.autonomy.email_smtp_url": self.relay.url,
               "plugins.autonomy.weekly": weekly}
        if drop is not None:
            cfg[md.CONFIG_KEY] = drop
        (self.prefix / ".agentm-config.json").write_text(json.dumps(cfg), encoding="utf-8")

    def lapse(self, at: str = "2026-12-07T10:30:00Z"):
        (self.engine / "enrich-runs.jsonl").write_text(
            json.dumps({"at": at, "model_calls": 1, "errors": [LAPSE]}) + "\n", encoding="utf-8")

    def notes(self) -> list:
        d = self.mem / w.WEEKLY_DIR
        return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


class TheConfiguration(unittest.TestCase):
    def test_both_python_readers_agree_on_every_case(self):
        for case in CASES:
            data = {"plugins.autonomy.email_to": "me@example.com", md.CONFIG_KEY: case["config"]}
            if case["name"] == "no drop":
                del data[md.CONFIG_KEY]
            with self.subTest(case["name"]):
                drop, why = md.parse(data)
                self.assertEqual(drop is not None, case["usable"])
                self.assertEqual(not (drop is not None and drop.only_sender), case["mac_mails"])
                self.assertEqual(not session_email.drop_is_only_sender(data), case["mac_mails"])
                self.assertEqual(bool(why), not case["usable"] and case["name"] != "no drop")

    def test_a_drop_with_no_recipient_is_not_the_sender(self):
        data = {md.CONFIG_KEY: {"host": HOST, "only_sender": True}}
        self.assertIsNone(md.parse(data)[0])
        self.assertFalse(session_email.drop_is_only_sender(data))


class TheHandOver(unittest.TestCase):
    drop = md.Drop(host=HOST, to="me@example.com", identity_file="~/.ssh/a_key")

    def answer(self, code, out="", err=""):
        self.seen = {}

        def run(argv, **kw):
            self.seen.update(kw, argv=argv)
            return subprocess.CompletedProcess(argv, code, out.encode(), err.encode())
        message = md.report(self.drop, built_at=1.9, subject="A\nB", text="t")
        return md.push(self.drop, message, run=run)

    def test_an_accepted_message_is_json_on_stdin_and_the_kind_is_the_command(self):
        self.assertEqual(self.answer(0, "accepted 1.json\n").outcome, md.ACCEPTED)
        argv, sent = self.seen["argv"], json.loads(self.seen["input"])
        self.assertEqual(argv[0], "ssh")
        self.assertEqual(argv[-2:], [HOST, "report"])
        self.assertIn("BatchMode=yes", argv)
        self.assertIn("StrictHostKeyChecking=yes", argv)
        self.assertEqual(argv[argv.index("-i") + 1], os.path.expanduser("~/.ssh/a_key"))
        self.assertEqual(sent, {"format": 1, "kind": "report", "source": "agentm", "to": "me@example.com",
                                "built_at": 1, "subject": "A B", "text": "t"})

    def test_what_each_answer_means(self):
        for code, out, err, want in (
            (1, "", "refused: addressed to someone else\n", md.REFUSED),
            (1, "", "failed: it could not be written\n", md.UNREACHABLE),
            (255, "", "ssh: connect to host mail.example.com port 22: Operation timed out\n", md.UNREACHABLE),
            (255, "", "Permission denied (publickey).\n", md.REFUSED),
            (255, "", "Host key verification failed.\n", md.REFUSED),
            (0, "Welcome\n", "", md.REFUSED),
            (0, "", "", md.REFUSED),
        ):
            with self.subTest(err or out):
                self.assertEqual(self.answer(code, out, err).outcome, want)

    def test_a_timeout_is_out_of_reach_and_a_missing_ssh_is_a_fault(self):
        def late(argv, **kw):
            raise subprocess.TimeoutExpired(argv, 1)

        def gone(argv, **kw):
            raise FileNotFoundError("ssh")
        message = md.report(self.drop, built_at=1, subject="s", text="t")
        self.assertEqual(md.push(self.drop, message, run=late).outcome, md.UNREACHABLE)
        self.assertEqual(md.push(self.drop, message, run=gone).outcome, md.REFUSED)


class TheDailyBuild(Fixture):
    def daily(self, now, push):
        return quiet(w.run_daily, self.mem, now=now, push=push)

    def test_with_nothing_configured_it_does_nothing_and_exits_0(self):
        self.configure(None)
        with mock.patch.object(w, "collect", side_effect=AssertionError("built a report")), \
                mock.patch.object(md.subprocess, "run", side_effect=AssertionError("ran a command")), \
                mock.patch.object(w.corpus_scorecard, "memory_root_from_daemon",
                                  side_effect=AssertionError("asked the daemon")):
            code, out = quiet(w.main, ["--daily"])
        self.assertEqual(code, 0)
        self.assertIn("nothing to do", out)
        self.assertEqual((self.notes(), list(self.engine.iterdir()), self.relay.messages), ([], [], []))

    def test_seven_daily_builds_leave_one_note_and_reach_the_drop_each_day(self):
        drop = Drop()
        for i in range(7):
            self.assertEqual(self.daily(MONDAY + i * DAY, drop)[0], 0)
        self.assertEqual(self.notes(), ["2026-12-13.md"])
        self.assertEqual([m["built_at"] for m in drop.messages], [int(MONDAY + i * DAY) for i in range(7)])
        self.assertTrue(all("week ending Sun 13 Dec 2026" in m["text"] and "<" in m["html"] for m in drop.messages))
        self.assertEqual(self.relay.messages, [])
        self.daily(MONDAY + 7 * DAY, drop)
        self.assertEqual(self.notes(), ["2026-12-13.md", "2026-12-20.md"])

    def test_it_leaves_out_the_outside_report_and_never_asks_for_it(self):
        self.configure({"host": HOST}, report={"title": "Servers", "name": "Server", "wait_until": "23:59",
                                               "report_url": "https://status.example/{date}.md"})
        drop, sunday = Drop(), MONDAY + 6 * DAY
        with mock.patch.object(w, "_fetch", side_effect=AssertionError("asked for the outside report")):
            code, _ = self.daily(sunday, drop)
        self.assertEqual(code, 0)
        self.assertNotIn("Server", drop.messages[0]["text"])

    def test_a_drop_out_of_reach_keeps_the_report_and_sends_that_one_later(self):
        drop = Drop(md.UNREACHABLE)
        self.assertEqual(self.daily(MONDAY, drop)[0], w.NOT_READY)
        kept = self.engine / w.PENDING_REPORT
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(kept.stat().st_mode), 0o600)
        with mock.patch.object(w, "collect", side_effect=AssertionError("built it again")):
            self.assertEqual(self.daily(MONDAY + 3600, drop)[0], 0)
        self.assertEqual(drop.messages[0], drop.messages[1])
        self.assertFalse(kept.exists())

    def test_a_report_kept_from_yesterday_is_built_afresh(self):
        drop = Drop(md.UNREACHABLE)
        self.daily(MONDAY, drop)
        self.daily(MONDAY + DAY, drop)
        self.assertEqual(drop.messages[1]["built_at"], int(MONDAY + DAY))

    def test_a_kept_report_for_another_recipient_is_built_afresh(self):
        drop = Drop(md.UNREACHABLE)
        self.daily(MONDAY, drop)
        self.configure({"host": HOST, "to": "other@example.com"})
        self.daily(MONDAY + 3600, drop)
        self.assertEqual(drop.messages[1]["to"], "other@example.com")

    def test_a_refused_report_fails_the_job(self):
        self.assertEqual(self.daily(MONDAY, Drop(md.REFUSED))[0], 1)
        self.assertFalse((self.engine / w.PENDING_REPORT).exists())

    def test_the_week_so_far_ends_on_the_sunday_to_come(self):
        for i in range(7):
            start, end = w.week_of(datetime.fromtimestamp(MONDAY + i * DAY, tz=timezone.utc), so_far=True)
            self.assertEqual((start.date().isoformat(), end.date().isoformat()), ("2026-12-07", "2026-12-13"))
        start, end = w.week_of(datetime.fromtimestamp(MONDAY, tz=timezone.utc))
        self.assertEqual((start.date().isoformat(), end.date().isoformat()), ("2026-11-30", "2026-12-06"))


class TheSundayEmail(Fixture):
    SUNDAY = MONDAY + 6 * DAY

    def weekly(self, now, push, **kw):
        return quiet(w.run_weekly, self.mem, now=now, push=False, hand_over=push, **kw)

    def test_both_send_the_same_report(self):
        drop = Drop()
        self.assertEqual(self.weekly(self.SUNDAY, drop)[0], 0)
        self.assertEqual(len(drop.messages), 1)
        self.assertEqual(len(self.relay.messages), 1)
        week = w.collect(w.build_sources(self.mem, {}), now=self.SUNDAY)
        self.assertEqual(drop.messages[0]["subject"], w.subject(week))
        self.assertEqual(drop.messages[0]["text"], weekly_render.text(week))

    def test_a_catch_up_on_a_later_day_is_mailed_here_and_not_handed_over(self):
        drop = Drop()
        self.weekly(self.SUNDAY + DAY, drop)
        self.assertEqual(drop.messages, [])
        self.assertEqual(len(self.relay.messages), 1)

    def test_a_drop_out_of_reach_does_not_stop_this_machines_mail(self):
        self.assertEqual(self.weekly(self.SUNDAY, Drop(md.UNREACHABLE))[0], 0)
        self.assertEqual(len(self.relay.messages), 1)

    def test_without_a_drop_nothing_changes(self):
        self.configure(None)
        drop = Drop()
        self.assertEqual(self.weekly(self.SUNDAY, drop)[0], 0)
        self.assertEqual((drop.messages, len(self.relay.messages)), ([], 1))

    def test_with_the_drop_the_only_sender_nothing_is_mailed_whatever_it_answers(self):
        """The daily run waits or fails over the drop; this job never does."""
        self.configure({"host": HOST, "only_sender": True})
        for answer in (md.ACCEPTED, md.UNREACHABLE, md.REFUSED):
            self.assertEqual(self.weekly(self.SUNDAY, Drop(answer))[0], 0)
        self.assertEqual(self.relay.messages, [])


class TheUrgentLane(Fixture):
    def down(self, a):
        raise RuntimeError("no answer")

    def urgent(self, push, *, now=MONDAY, ask=None, **kw):
        return quiet(w.run_urgent, self.mem, now=now, ask=ask or (lambda a: {}), push=push, **kw)

    def test_a_lapse_and_a_dead_daemon_are_one_message_each_and_once(self):
        self.lapse()
        drop = Drop()
        for i in range(3):
            self.assertEqual(self.urgent(drop, now=MONDAY + i * DAY, ask=self.down)[0], 0)
        self.assertEqual([m["key"] for m in drop.messages], ["claude-login", "daemon-down"])
        self.assertIn("1 of its 1 call(s) refused", drop.messages[0]["text"])
        self.assertEqual(len(self.relay.messages), 1)      # and this machine mails once, as before
        self.assertEqual(len(w.read_jsonl(self.engine / w.URGENT_LOG)), 1)

    def test_a_message_that_did_not_arrive_goes_again_unchanged(self):
        self.lapse()
        drop = Drop(md.UNREACHABLE, md.REFUSED)
        codes = [self.urgent(drop, now=MONDAY + i * DAY)[0] for i in range(4)]
        self.assertEqual(codes, [0, 0, 0, 0])              # the check itself must run again tomorrow
        self.assertEqual(len(drop.messages), 3)
        self.assertEqual(drop.messages[0], drop.messages[2])
        self.assertEqual(len(self.relay.messages), 1)      # and this machine's mail went the first time

    def test_the_daily_run_hands_over_what_the_check_could_not(self):
        self.lapse()
        self.urgent(Drop(md.UNREACHABLE))
        logged = len(w.read_jsonl(self.engine / w.URGENT_LOG))
        for answers, code in (([md.UNREACHABLE, md.UNREACHABLE], w.NOT_READY),
                              ([md.UNREACHABLE, md.ACCEPTED], w.NOT_READY),
                              ([md.REFUSED, md.UNREACHABLE], 1),       # a fault outranks a wait
                              ([md.UNREACHABLE, md.REFUSED], 1),
                              ([md.ACCEPTED, md.ACCEPTED], 0)):
            drop = Drop(*answers)
            self.assertEqual(quiet(w.run_daily, self.mem, now=MONDAY + 3600, push=drop)[0], code)
            self.assertEqual([m["kind"] for m in drop.messages], ["urgent", "report"])
        drop = Drop()
        quiet(w.run_daily, self.mem, now=MONDAY + 7200, push=drop)
        self.assertEqual([m["kind"] for m in drop.messages], ["report"])
        self.assertEqual(len(w.read_jsonl(self.engine / w.URGENT_LOG)), logged + 1)

    def test_a_drop_step_that_breaks_does_not_stop_this_machines_mail(self):
        self.lapse()
        with mock.patch.object(w, "_drop_urgent", side_effect=RuntimeError("broken")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.urgent(Drop())[0], 0)
        self.assertEqual(len(self.relay.messages), 1)

    def test_a_record_that_cannot_be_written_stops_neither_route(self):
        self.lapse()
        drop = Drop()
        with mock.patch.object(w, "_write_private", side_effect=OSError("no space left")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.urgent(drop)[0], 0)
        self.assertEqual((len(drop.messages), len(self.relay.messages)), (1, 1))

    def test_the_id_is_on_disk_before_the_message_goes(self):
        """A machine that stops between the two sends the same id again."""
        self.lapse()

        def push(drop, message):
            kept = json.loads((self.engine / w.URGENT_DROPPED).read_text(encoding="utf-8"))
            self.assertEqual(kept["claude-login"]["message"]["id"], message["id"])
            return md.Result(md.ACCEPTED)
        self.urgent(push)

    def test_an_outage_nobody_heard_of_is_still_told_after_it_clears(self):
        self.urgent(Drop(md.UNREACHABLE), ask=self.down)
        drop = Drop()
        self.urgent(drop, now=MONDAY + DAY)
        self.assertEqual(drop.messages, [])                 # the check hands over only what holds now
        quiet(w.run_daily, self.mem, now=MONDAY + DAY, push=drop)
        self.assertEqual([m["kind"] for m in drop.messages], ["urgent", "report"])
        self.assertEqual(drop.messages[0]["at"], int(MONDAY))
        self.urgent(drop, now=MONDAY + 2 * DAY)
        self.assertEqual(w._read_state(self.engine / w.URGENT_DROPPED), {})

    def test_a_message_too_old_to_be_news_is_dropped(self):
        self.urgent(Drop(md.UNREACHABLE), ask=self.down)
        self.urgent(Drop(), now=MONDAY + 8 * DAY)
        self.assertEqual(w._read_state(self.engine / w.URGENT_DROPPED), {})

    def test_a_damaged_record_blocks_neither_the_message_nor_the_report(self):
        for damage in ({"handed": False, "message": {}}, {"handed": False}, {"handed": "x", "message": 3}, 7, None):
            with self.subTest(damage=damage):
                (self.engine / w.URGENT_DROPPED).write_text(json.dumps({"daemon-down": damage}), encoding="utf-8")
                drop = Drop()
                quiet(w.run_daily, self.mem, now=MONDAY, push=drop)
                self.assertEqual([m["kind"] for m in drop.messages], ["report"])
                self.urgent(drop, ask=self.down)
                self.assertEqual(drop.messages[-1]["key"], "daemon-down")
        self.assertEqual(md.push(md.load(), {}).outcome, md.REFUSED)

    def test_a_cleared_condition_can_go_again_under_a_new_id(self):
        drop = Drop()
        self.urgent(drop, ask=self.down)
        self.urgent(drop, now=MONDAY + DAY)
        self.urgent(drop, now=MONDAY + 2 * DAY, ask=self.down)
        self.assertEqual(len({m["id"] for m in drop.messages}), 2)

    def test_the_drop_alone_is_logged_for_the_weekly_report(self):
        self.configure({"host": HOST, "only_sender": True})
        self.lapse()
        self.urgent(Drop())
        self.assertEqual(self.relay.messages, [])
        self.assertEqual(w.read_jsonl(self.engine / w.URGENT_LOG)[-1]["codes"], ["claude-login"])

    def test_switching_back_mails_a_condition_the_drop_carried(self):
        self.configure({"host": HOST, "only_sender": True})
        self.lapse()
        self.urgent(Drop())
        self.configure({"host": HOST})
        self.urgent(Drop(), now=MONDAY + DAY)
        self.assertEqual(len(self.relay.messages), 1)

    def test_a_test_says_so_uses_its_own_key_and_mails_nothing_here(self):
        self.lapse()
        drop = Drop()
        self.urgent(drop, ask=self.down, test=True)
        self.urgent(drop, ask=self.down, test=True, now=MONDAY + 60)        # and it can be run again
        self.assertEqual(len({m["id"] for m in drop.messages}), 4)
        self.assertEqual([m["key"] for m in drop.messages[:2]],
                         [f"test-claude-login-{int(MONDAY)}", f"test-daemon-down-{int(MONDAY)}"])
        self.assertEqual(len({m["key"] for m in drop.messages}), 4)
        for m in drop.messages:
            self.assertTrue(m["subject"].startswith("TEST · "))
            self.assertTrue(m["text"].startswith("This is a test"))
        self.assertEqual(self.relay.messages, [])

    def test_a_test_needs_a_scratch_state_folder(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            with mock.patch.dict(os.environ, {"AGENTM_STATE_DIR": ""}):
                self.assertEqual(w.main(["--urgent", "--test"]), 2)
            with mock.patch.dict(os.environ, {"AGENTM_STATE_DIR": "~/.local/state/agentm"}):
                self.assertEqual(w.main(["--urgent", "--test"]), 2)
            self.assertEqual(w.main(["--test"]), 2)

    def test_a_test_needs_no_vault_and_fails_when_nothing_arrives(self):
        self.lapse()
        with mock.patch.dict(os.environ), \
                mock.patch.object(w.corpus_scorecard, "memory_root_from_daemon", return_value=None):
            del os.environ["MEMORY_ROOT"]
            with mock.patch.object(w.run_urgent, "__kwdefaults__", dict(w.run_urgent.__kwdefaults__, push=Drop())):
                self.assertEqual(quiet(w.main, ["--urgent", "--test"])[0], 0)
            with mock.patch.object(w.run_urgent, "__kwdefaults__",
                                   dict(w.run_urgent.__kwdefaults__, push=Drop(md.UNREACHABLE))):
                self.assertEqual(quiet(w.main, ["--urgent", "--test"])[0], 1)


@unittest.skipUnless(hasattr(time, "tzset"), "this machine cannot change its time zone in a test")
class TheClockChange(unittest.TestCase):
    def setUp(self):
        old = os.environ.get("TZ")

        def back():
            os.environ.pop("TZ", None) if old is None else os.environ.update(TZ=old)
            time.tzset()
        self.addCleanup(back)
        os.environ["TZ"] = "America/Los_Angeles"
        time.tzset()

    def test_a_week_with_a_clock_change_runs_from_midnight_to_midnight(self):
        """Clocks went back on Sunday 1 November 2026, inside that week."""
        want = (datetime(2026, 10, 26, 7, 0, tzinfo=timezone.utc),
                datetime(2026, 11, 2, 7, 59, 59, tzinfo=timezone.utc))
        for at, so_far in ((datetime(2026, 10, 28, 19, 0, tzinfo=timezone.utc), True),
                           (datetime(2026, 11, 1, 20, 0, tzinfo=timezone.utc), True),
                           (datetime(2026, 11, 1, 20, 0, tzinfo=timezone.utc), False),
                           (datetime(2026, 11, 3, 20, 0, tzinfo=timezone.utc), False)):
            with self.subTest(at=at, so_far=so_far):
                self.assertEqual(w.week_of(at, so_far=so_far), want)


class TheRunner(unittest.TestCase):
    def test_days_with_the_drop_away_never_cost_either_job_a_later_run(self):
        """The real templates through the real runner: the drop is away from
        Tuesday to Thursday, so the daily build exits 75 on every try."""
        from runner import cycle
        with tempfile.TemporaryDirectory() as td:
            home, jobs = Path(td), Path(td) / "jobs"
            jobs.mkdir()
            for n in ("urgent-lane", "weekly-report"):
                shutil.copy(_REPO / "templates" / "jobs" / f"{n}.yaml", jobs)
            runs, away = [], (1, 2, 3)

            def run(command, **kw):
                name = "weekly-report" if "--daily" in command else "urgent-lane"
                runs.append((name, self.day))
                code = 75 if name == "weekly-report" and self.day in away else 0
                return subprocess.CompletedProcess(command, code, "", "")
            with mock.patch.object(cycle.subprocess, "run", run):
                for tick in range(5 * 48):
                    at = datetime(2026, 12, 7) + timedelta(minutes=30 * tick + 5)
                    self.day = at.day - 7
                    cycle.run_cycle(jobs, now=at.timestamp(), state_root=home / "state", harness_dir=home,
                                    report_path=home / "digest.jsonl")
        for name in ("urgent-lane", "weekly-report"):
            days = [d for n, d in runs if n == name]
            for day in (0, 4) if name == "weekly-report" else range(5):
                self.assertEqual(days.count(day), 1, f"{name} on day {day}")
        self.assertGreater(runs.count(("weekly-report", 2)), 20)     # asked again all day


class NoMailFromThisMachine(Fixture):
    """With the drop as the only sender, no scheduled job sends mail. Each path
    runs twice against a real SMTP server on this machine: once with both
    sending, which proves the path does mail here, and once with the switch on.
    The daemon's half is `alert_drop_test.go`."""

    ONLY = {"host": HOST, "only_sender": True}

    def both_ways(self, name, run):
        for drop, mails in (({"host": HOST}, True), (self.ONLY, False)):
            with self.subTest(name, only_sender=not mails):
                self.configure(drop)
                self.relay.messages.clear()
                run()
                self.assertEqual(bool(self.relay.messages), mails, name)

    def bin(self) -> Path:
        d = self.tmp / "bin"
        d.mkdir(exist_ok=True)
        ssh = d / "ssh"
        ssh.write_text(f'#!/bin/sh\nfor a; do k=$a; done\ncat >> "{self.tmp}/ssh-$k.json"\necho accepted 1.json\n',
                       encoding="utf-8")
        ssh.chmod(0o755)
        return d

    @POSIX
    def test_the_scheduled_commands(self):
        """The job templates' own commands, run the way the runner runs them."""
        morning = self.mem / session_brief.MORNING_DIR / session_brief.MORNING_STABLE
        morning.parent.mkdir(parents=True)
        morning.write_text(f"---\nkind: report\ndate: {datetime.now():%Y-%m-%d}\nheadline: All well\n---\n\nx\n",
                           encoding="utf-8")
        self.lapse()
        env = dict(os.environ, PATH=f"{self.bin()}{os.pathsep}{os.environ['PATH']}", HOME=str(self.tmp / "home"),
                   AGENTMD=str(self.tmp / "no-daemon"), PYTHONDONTWRITEBYTECODE="1")
        ran = []
        for template in sorted((_REPO / "templates" / "jobs").glob("*.yaml")):
            command = re.search(r"^command:\s*(.+)$", template.read_text(encoding="utf-8"), re.MULTILINE).group(1)
            if "weekly_email.py" not in command and "session_email" not in command:
                continue
            ran.append(template.stem)

            def run():
                for f in ("urgent-sent.json", "urgent-dropped.json"):
                    (self.engine / f).unlink(missing_ok=True)
                shutil.rmtree(self.tmp / "home", ignore_errors=True)
                self.out = subprocess.run([sys.executable, *command.split()[1:]], cwd=_HERE, env=env,
                                          capture_output=True, text=True, timeout=120)
            if template.stem == "weekly-report":     # never mails, whoever sends
                for drop in ({"host": HOST}, self.ONLY):
                    self.configure(drop)
                    run()
                    self.assertEqual(self.out.returncode, 0, self.out.stderr)
                self.assertEqual(self.relay.messages, [])
            else:
                self.both_ways(template.stem, run)
        self.assertEqual(ran, ["observability-email-daily", "urgent-lane", "weekly-email", "weekly-report"])
        self.assertIn('"kind": "urgent"', (self.tmp / "ssh-urgent.json").read_text(encoding="utf-8"))
        self.assertIn('"kind": "report"', (self.tmp / "ssh-report.json").read_text(encoding="utf-8"))

    @POSIX
    def test_the_older_tests_never_reach_a_drop_this_machine_has(self):
        """They run the urgent check with made-up faults. On a machine with a
        drop configured, a real `ssh` from one of them is a real false alarm."""
        home = self.tmp / "home"
        (home / ".claude").mkdir(parents=True)
        shutil.copy(self.prefix / ".agentm-config.json", home / ".claude")
        env = dict(os.environ, HOME=str(home), PATH=f"{self.bin()}{os.pathsep}{os.environ['PATH']}",
                   PYTHONDONTWRITEBYTECODE="1")
        for name in ("AGENTM_INSTALL_PREFIX", "AGENTM_STATE_DIR", "AGENTM_RUNNER_HOME", "MEMORY_ROOT"):
            env.pop(name)
        out = subprocess.run([sys.executable, str(_HERE / "test_weekly_email.py")], env=env, cwd=_REPO,
                             capture_output=True, text=True, timeout=300)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        self.assertEqual(sorted(self.tmp.glob("ssh-*.json")), [])
        self.assertEqual(self.relay.messages, [])

    def test_the_field_brief(self):
        note = self.root / "resources" / "briefs" / "2026-12-12-field-brief.md"
        note.parent.mkdir(parents=True)
        note.write_text("---\nkind: brief\n---\n\n# Brief\n", encoding="utf-8")

        def run():
            state = self.tmp / "mailed.jsonl"
            state.unlink(missing_ok=True)
            field_brief.deliver_mail(note, datetime(2026, 12, 12).date(), enabled=True, mailer=None,
                                     mailed_state=state, delays=())
        self.both_ways("field-brief-weekly", run)

    def test_the_scorecard(self):
        card = self.tmp / "2026-12-12-scorecard.md"
        card.write_text("# Scorecard\n", encoding="utf-8")
        self.both_ways("scorecard", lambda: scorecard_delivery.deliver(card, install_prefix=self.prefix))

    def test_nothing_else_that_ships_can_send_mail(self):
        """The tests above cover every sender there is. A new one fails here,
        and needs a case above before it is added to the list."""
        import build_release
        files = [Path(f) for f in subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=_REPO, text=True,
                                                 capture_output=True, check=True).stdout.splitlines()]
        shipped = [f for f in files if (_REPO / f).is_file() and not f.name.endswith("_test.go")
                   and (build_release.packaged(f.as_posix()) or f.parts[0] == "daemon")]
        sends = re.compile(r"\bsmtplib\b|\"net/smtp\"|\bsendmail\b|\bmsmtp\b|/usr/bin/mail\b|api\.resend\.com")
        uses = re.compile(r"\bsession_email\b")
        found, users = set(), set()
        for f in shipped:
            if f.suffix not in (".py", ".go", ".sh", ".ps1", ".yaml", ".yml"):
                continue
            text = (_REPO / f).read_text(encoding="utf-8", errors="replace")
            if sends.search(text):
                found.add(f.as_posix())
            if uses.search(text) and f.name != "session_email.py":
                users.add(f.as_posix())
        self.assertEqual(found, {"scripts/health/session_email.py", "daemon/internal/notify/notify.go"})
        self.assertEqual(users, {
            "harness/skills/memory/scripts/weekly_email.py", "harness/skills/memory/scripts/field_brief.py",
            "harness/skills/memory/scripts/mail_drop.py",       # names it in a comment
            "scripts/health/session_brief.py",                  # and so does this
            "scripts/health/scorecard_delivery.py", "scripts/machinery_doctor.py",   # reads the config only
            "daemon/internal/notify/notify.go", "daemon/internal/config/config.go",  # name it in comments
            "templates/jobs/field-brief-weekly.yaml", "templates/jobs/observability-email-daily.yaml",
            "templates/jobs/weekly-email.yaml"})


if __name__ == "__main__":
    unittest.main()
