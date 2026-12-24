#!/usr/bin/env python3
"""test_metrics_push.py — the numbers pusher (agentm task 212, step 4).

Nothing configured does nothing; only listed names and numbers leave; what
could not be sent goes later with its own times; the token goes only into the
request's header."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_SKILL = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
for p in (_SKILL, _HERE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import metrics_push as mp  # noqa: E402

_ISOLATE = None


def setUpModule():
    # The recall and crickets numbers read the engine state, the install's
    # config, the transcripts, the vault and the runner's records; keep every
    # test here off this machine's own.
    global _ISOLATE
    import os
    from unittest import mock
    td = tempfile.mkdtemp()
    _ISOLATE = mock.patch.dict(os.environ, {"AGENTM_STATE_DIR": str(Path(td) / "state"),
                                            "AGENTM_INSTALL_PREFIX": str(Path(td) / "prefix"),
                                            "AGENTM_CLAUDE_PROJECTS": str(Path(td) / "transcripts"),
                                            "AGENTM_RUNNER_HOME": str(Path(td) / "runner"),
                                            "MEMORY_ROOT": str(Path(td) / "memory")})
    _ISOLATE.start()


def tearDownModule():
    _ISOLATE.stop()

CFG = {"url": "http://door.invalid:8186", "keychain_item": "test-item"}
TOKEN = "tok-5f1e-not-a-real-token"
NIGHT1 = 1796700000
NIGHT2 = NIGHT1 + 86400
STRICT = re.compile(r"^agentm ([a-z0-9_]+)=(-?[0-9.]+(?:e[+-]?[0-9]+)?) ([0-9]+)$")

# A daemon status as `agentmd status --json` gives it, its text fields full of
# things that must never leave: paths, a remote, a model name, a title.
STATUS = {
    "build": {"commit": "abc123", "modified": False, "stamp": "2026-12-07"},
    "config": "~/.claude/.agentm-config.json",
    "health": {
        "level": "red",
        "alerts": [{"code": "backup-stale", "detail": "3 commit(s) on main have not reached gitea"}],
        "queue": {"unfiled": 4, "refused": 3, "oldest_age": "2h", "baseline": "2026-12-01"},
        "index": {"documents": 3832, "errors": 0, "fresh": True, "last_at": "2026-12-08T10:00:00Z"},
        "git": {"state": "ok", "commit_failures": 0},
        "embedder": {"state": "ok", "model": "secret-model-name", "stale": 83, "detail": "Private Note Title"},
        "backup": {"state": "current", "remote": "backup-host:owner/notes.git", "pending": 17,
                   "last_push_at": "2026-12-08T09:00:00-08:00"},
        "probe": {"ok": True, "at": "2026-12-08T08:00:00Z", "path": "~/notes/probe-card.md"},
    },
}
SECRETS = ("~/", "backup-host", "probe-card", "secret-model-name", "Private Note Title", "abc123",
           "backup-stale", TOKEN)


def _state(td: Path) -> Path:
    state = td / "state"
    state.mkdir()
    (state / "last-cycle.json").write_text(json.dumps({
        "at": NIGHT1 - 600, "loaded": 28, "refused": [],
        "outcomes": [{"job": "dream"}, {"job": "morning-note"}, {"job": "../../etc/passwd"}]}))
    (state / "dream.json").write_text(json.dumps({"status": "done", "failed": True, "last_run": 1}))
    (state / "morning-note.json").write_text(json.dumps({"status": "done", "last_run": 1}))
    (state / "missed-runs.json").write_text(json.dumps({"gaps": [
        {"job": "dream", "due_at": NIGHT1 - 86400}, {"job": "old", "due_at": NIGHT1 - 30 * 86400}]}))
    return state


class Door:
    """Stands in for the door: records each POST and answers with the next
    scripted status, or as unreachable (None)."""

    def __init__(self, *answers):
        self.answers, self.bodies, self.urls, self.tokens = list(answers), [], [], []

    def __call__(self, url, body, token):
        self.urls.append(url)
        self.tokens.append(token)
        status = self.answers.pop(0) if self.answers else 204
        if status in (200, 204):
            self.bodies.append(body.decode("utf-8"))
        return status

    def lines(self):
        return [ln for b in self.bodies for ln in b.splitlines()]


def run(state, *argv, now=NIGHT1, cfg=CFG, door=None, token=lambda cfg: TOKEN, ask=lambda: STATUS):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = mp.main(list(argv), now=now, cfg=cfg, ask=ask, state=state, token=token,
                       post=door if door is not None else Door())
    return code, out.getvalue()


class NothingConfigured(unittest.TestCase):
    def test_no_configuration_reads_queues_and_sends_nothing(self):
        def boom(*a, **k):
            raise AssertionError("touched with nothing configured")
        for cfg in ({}, {"url": "http://x:1"}, {"keychain_item": "i"}, {"url": " ", "keychain_item": "i"},
                    {"url": "file:///etc/passwd", "keychain_item": "i"}, {"url": 5, "keychain_item": "i"}):
            with self.subTest(cfg=cfg), tempfile.TemporaryDirectory() as td:
                state = Path(td) / "state"
                code, out = run(state, cfg=cfg, door=boom, token=boom, ask=boom)
                self.assertEqual(code, 0)
                self.assertIn("not configured", out)
                self.assertFalse(state.exists(), "it wrote a queue with nothing configured")

    def test_a_missing_config_file_reads_as_nothing_configured(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(mp.load_config(Path(td)), {})
            (Path(td) / ".agentm-config.json").write_text("{not json")
            self.assertEqual(mp.load_config(Path(td)), {})
            (Path(td) / ".agentm-config.json").write_text(json.dumps({mp.CONFIG_KEY: CFG}))
            self.assertEqual(mp.load_config(Path(td)), CFG)


class OnlyNumbersLeave(unittest.TestCase):
    def test_an_unlisted_name_is_refused(self):
        for name in ("note_title", "agentm", "daemon_up ", "daemon_up,host=x", "", None, 3):
            with self.subTest(name=name), self.assertRaises(mp.Refused):
                mp.line(name, 1, NIGHT1)

    def test_the_job_names_are_the_shipped_jobs_and_no_others(self):
        """A missed run is named only for a job AgentM ships. A template added
        or removed has to be added to or taken off the list by hand."""
        shipped = {p.stem for p in (_HERE.parent / "templates" / "jobs").glob("*.yaml")}
        self.assertEqual(set(mp.JOBS), shipped)
        self.assertEqual({n for n in mp.NAMES if n.startswith("missed_at_")}, {mp.missed_name(j) for j in shipped})
        for name in mp.NAMES:
            self.assertRegex(name, r"^[a-z0-9_]+$")

    def test_any_text_value_is_refused(self):
        for value in ("1", "ok", "", b"1", None, [1], {"v": 1}, float("nan"), float("inf"), -float("inf")):
            with self.subTest(value=value), self.assertRaises(mp.Refused):
                mp.line("unfiled", value, NIGHT1)

    def test_a_time_that_is_not_epoch_seconds_is_refused(self):
        for ts in ("1796700000", 1796700000.5, 0, -1, True, None):
            with self.subTest(ts=ts), self.assertRaises(mp.Refused):
                mp.line("unfiled", 1, ts)

    def test_one_refused_number_queues_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            q = Path(td) / "q.jsonl"
            with self.assertRaises(mp.Refused):
                mp.enqueue(q, {"unfiled": 1, "title": 2}, NIGHT1)
            with self.assertRaises(mp.Refused):
                mp.enqueue(q, {"unfiled": "a path"}, NIGHT1)
            self.assertFalse(q.exists())

    def test_every_pushed_line_is_a_listed_name_a_number_and_a_time(self):
        with tempfile.TemporaryDirectory() as td:
            state = _state(Path(td))
            door = Door(204)
            code, out = run(state, door=door)
            self.assertEqual(code, 0, out)
            lines = door.lines()
            self.assertGreater(len(lines), 15)
            for ln in lines:
                m = STRICT.match(ln)
                self.assertIsNotNone(m, ln)
                self.assertIn(m.group(1), mp.NAMES, ln)
                self.assertEqual(int(m.group(3)), NIGHT1, ln)
            body = "\n".join(door.bodies)
            for secret in SECRETS:
                self.assertNotIn(secret, body)
                self.assertNotIn(secret, out)

    def test_a_queue_edited_by_hand_carries_nothing_else_out(self):
        with tempfile.TemporaryDirectory() as td:
            state = _state(Path(td))
            q = state / mp.QUEUE_NAME
            q.write_text("\n".join([
                json.dumps({"n": "unfiled", "v": 2, "t": NIGHT1 - 5}),
                json.dumps({"n": "note_title", "v": 1, "t": NIGHT1}),
                json.dumps({"n": "unfiled", "v": "~/notes", "t": NIGHT1}),
                json.dumps({"n": "unfiled", "v": 1, "t": "yesterday"}),
                "agentm unfiled=1 1796700000",
                "{not json",
            ]) + "\n")
            door = Door(204)
            code, _ = run(state, "--send-only", door=door)
            self.assertEqual(code, 0)
            self.assertEqual(door.lines(), [f"agentm unfiled=2.0 {NIGHT1 - 5}"])
            self.assertEqual(q.read_text(), "")

    def test_the_read_numbers(self):
        with tempfile.TemporaryDirectory() as td:
            got = mp.collect(NIGHT1, ask=lambda: STATUS, state=_state(Path(td)))
        self.assertLessEqual(set(got), mp.NAMES)
        self.assertEqual(got["daemon_up"], 1)
        self.assertEqual(got["health_alerts"], 1)
        self.assertEqual(got["unfiled"], 4)
        self.assertEqual(got["index_fresh"], 1)
        self.assertEqual(got["backup_pending"], 17)
        self.assertEqual(got["backup_last_push_at"], 1796749200)  # 09:00 at -08:00
        self.assertEqual(got["runner_jobs_loaded"], 28)
        self.assertEqual(got["runner_jobs_failed"], 1)
        self.assertEqual(got["runner_missed_7d"], 1)

    def test_the_recall_numbers_go_out_through_the_same_gate(self):
        recall = lambda now: {"recall_nights_7d": 7, "recall_bad_nights_7d": 0, "recall_missed_7d": 21,
                              "recall_given_unused_7d": 4, "recall_unknown_7d": 53}
        with tempfile.TemporaryDirectory() as td:
            got = mp.collect(NIGHT1, ask=lambda: STATUS, state=_state(Path(td)), recall=recall)
        self.assertLessEqual(set(got), mp.NAMES)
        self.assertEqual(got["recall_missed_7d"], 21)
        for name, value in got.items():
            mp.check(name, value, NIGHT1)

    def test_a_recall_row_that_breaks_leaves_the_rest_of_the_push(self):
        import recall_row
        from unittest import mock
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(recall_row, "row", side_effect=RuntimeError("boom")):
            got = mp.collect(NIGHT1, ask=lambda: STATUS, state=_state(Path(td)))
        self.assertFalse([k for k in got if k.startswith("recall_")])
        self.assertEqual(got["unfiled"], 4)

    def test_the_crickets_numbers_go_out_through_the_same_gate(self):
        crickets = lambda now: {"crickets_used_1d": 1, "hook_runs_1d": 3268, "doctor_at": NIGHT1}
        with tempfile.TemporaryDirectory() as td:
            got = mp.collect(NIGHT1, ask=lambda: STATUS, state=_state(Path(td)), crickets=crickets)
        self.assertEqual((got["hook_runs_1d"], got["daemon_up"]), (3268, 1))

    def test_a_crickets_row_that_breaks_or_says_too_much_leaves_the_rest_of_the_push(self):
        import crickets_row
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            state = _state(Path(td))
            with mock.patch.object(crickets_row, "row", side_effect=RuntimeError("boom")):
                got = mp.collect(NIGHT1, ask=lambda: STATUS, state=state)
            self.assertFalse([k for k in got if k.startswith(("crickets_", "hook_", "doctor_"))])
            self.assertEqual(got["daemon_up"], 1)
            said = {"hook_runs_1d": 4, "hook_failed_1d": "command hook 1", "hook_name": 1}
            with mock.patch.object(crickets_row, "row", return_value={}), \
                    mock.patch.object(crickets_row, "numbers", return_value=said):
                self.assertEqual(mp.crickets_numbers(NIGHT1), {"hook_runs_1d": 4})

    def test_a_recall_number_the_gate_refuses_is_dropped_and_the_push_goes_on(self):
        import recall_row
        from unittest import mock
        bad = {"recall_nights_7d": 7, "recall_bad_nights_7d": 0, "recall_missed_7d": 10 ** 400,
               "recall_given_unused_7d": float("nan"), "recall_unknown_7d": 3}
        with mock.patch.object(recall_row, "row", return_value={}), \
                mock.patch.object(recall_row, "numbers", return_value=bad):
            got = mp.recall_numbers(NIGHT1)
        self.assertEqual(got, {"recall_nights_7d": 7, "recall_bad_nights_7d": 0, "recall_unknown_7d": 3})

    def test_a_daemon_that_does_not_answer_is_daemon_up_0(self):
        def down():
            raise RuntimeError("no socket")
        with tempfile.TemporaryDirectory() as td:
            got = mp.collect(NIGHT1, ask=down, state=_state(Path(td)))
        self.assertEqual(got["daemon_up"], 0)
        self.assertNotIn("unfiled", got)
        self.assertIn("runner_jobs_loaded", got)


class LaterWithItsOwnTimes(unittest.TestCase):
    def test_an_offline_night_arrives_the_next_night_with_its_own_times(self):
        with tempfile.TemporaryDirectory() as td:
            state = _state(Path(td))
            offline = Door(None)
            code, out = run(state, now=NIGHT1, door=offline)
            self.assertEqual(code, 0, out)  # an offline night is normal
            self.assertIn("out of reach", out)
            self.assertEqual(offline.lines(), [])
            first = len(mp.read_queue(state / mp.QUEUE_NAME)[0])
            self.assertGreater(first, 15)

            home = Door()
            code, out = run(state, now=NIGHT2, door=home)
            self.assertEqual(code, 0, out)
            stamps = [int(STRICT.match(ln).group(3)) for ln in home.lines()]
            self.assertEqual(stamps.count(NIGHT1), first)
            self.assertGreater(stamps.count(NIGHT2), 15)
            self.assertEqual(stamps, sorted(stamps), "oldest first")
            self.assertIn(f"agentm push_queued={float(first)!r} {NIGHT2}", home.lines())
            self.assertEqual(mp.read_queue(state / mp.QUEUE_NAME), ([], 0))

    def test_batches_stop_at_the_first_refusal_and_keep_the_rest(self):
        with tempfile.TemporaryDirectory() as td:
            q = Path(td) / "q.jsonl"
            mp.write_queue(q, [("unfiled", float(i), NIGHT1 + i) for i in range(mp.BATCH * 2 + 5)])
            door = Door(204, None)
            sent, kept, rejected, status = mp.send(q, "http://x", TOKEN, door)
            self.assertEqual((sent, kept, rejected, status), (mp.BATCH, mp.BATCH + 5, 0, None))
            self.assertEqual(len(door.lines()), mp.BATCH)
            left = mp.read_queue(q)[0]
            self.assertEqual(left[0], ("unfiled", float(mp.BATCH), NIGHT1 + mp.BATCH))

    def test_a_full_queue_drops_its_oldest(self):
        with tempfile.TemporaryDirectory() as td:
            q = Path(td) / "q.jsonl"
            mp.write_queue(q, [("unfiled", 1.0, NIGHT1 + i) for i in range(mp.MAX_QUEUE)])
            queued, dropped = mp.enqueue(q, {"unfiled": 2, "probe_ok": 1}, NIGHT2)
            self.assertEqual((queued, dropped), (mp.MAX_QUEUE, 2))
            recs = mp.read_queue(q)[0]
            self.assertEqual(recs[0][2], NIGHT1 + 2)
            self.assertEqual(recs[-1][2], NIGHT2)


class TheQueueCannotJam(unittest.TestCase):
    def test_a_time_past_2100_or_before_2000_is_refused(self):
        for ts in (mp.MAX_TS * 30, mp.MAX_TS + 1, mp.MIN_TS - 1):
            with self.subTest(ts=ts), self.assertRaises(mp.Refused):
                mp.line("unfiled", 1, ts)

    def test_a_huge_number_in_the_queue_is_dropped_and_the_night_still_queues(self):
        with tempfile.TemporaryDirectory() as td:
            state = _state(Path(td))
            q = state / mp.QUEUE_NAME
            q.write_text('{"n": "unfiled", "v": ' + "9" * 400 + ', "t": 1796699995}\n'
                         + json.dumps({"n": "unfiled", "v": 1, "t": mp.MAX_TS * 30}) + "\n")
            with self.assertRaises(mp.Refused):
                mp.line("unfiled", int("9" * 400), NIGHT1)
            door = Door(204)
            code, out = run(state, door=door)
            self.assertEqual(code, 0, out)
            self.assertGreater(len(door.lines()), 15)
            self.assertTrue(all(int(STRICT.match(ln).group(3)) == NIGHT1 for ln in door.lines()))

    def test_a_malformed_batch_is_set_aside_and_the_rest_still_goes(self):
        for status in (400, 413):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as td:
                state = _state(Path(td))
                q = state / mp.QUEUE_NAME
                mp.write_queue(q, [("unfiled", float(i), NIGHT1 + i) for i in range(mp.BATCH + 3)])
                door = Door(status, 204, 204)
                code, out = run(state, now=NIGHT2, door=door)
                self.assertEqual(code, 1, out)  # someone should look
                self.assertIn("set aside", out)
                set_aside = mp.read_queue(state / mp.REJECTED_NAME)[0]
                self.assertEqual(len(set_aside), mp.BATCH)
                self.assertEqual(set_aside[0], ("unfiled", 0.0, NIGHT1))
                stamps = {int(STRICT.match(ln).group(3)) for ln in door.lines()}
                self.assertIn(NIGHT1 + mp.BATCH, stamps)
                self.assertIn(NIGHT2, stamps)
                self.assertEqual(mp.read_queue(q), ([], 0))

    @unittest.skipIf(importlib.util.find_spec("fcntl") is None, "no fcntl: the run goes unlocked here")
    def test_a_second_run_while_one_holds_the_queue_does_nothing(self):
        def never(*a):
            raise AssertionError("ran while the queue was held")
        with tempfile.TemporaryDirectory() as td:
            state = _state(Path(td))
            held = mp.hold_queue(state)
            try:
                self.assertIsNotNone(held)
                self.assertIsNone(mp.hold_queue(state))
                code, out = run(state, door=never, token=never, ask=never)
            finally:
                held.close()
            self.assertEqual(code, 0)
            self.assertIn("another run holds the queue", out)
            self.assertFalse((state / mp.QUEUE_NAME).exists())


class TheToken(unittest.TestCase):
    def test_a_refused_request_fails_the_run_and_keeps_the_queue(self):
        for status in (403, 404, 0):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as td:
                state = _state(Path(td))
                code, out = run(state, door=Door(status))
                self.assertEqual(code, 1, out)
                self.assertGreater(len(mp.read_queue(state / mp.QUEUE_NAME)[0]), 15)

    def test_a_refused_token_fails_the_run_keeps_the_queue_and_prints_no_token(self):
        with tempfile.TemporaryDirectory() as td:
            state = _state(Path(td))
            code, out = run(state, door=Door(401))
            self.assertEqual(code, 1)
            self.assertIn("refused the token", out)
            self.assertNotIn(TOKEN, out)
            self.assertGreater(len(mp.read_queue(state / mp.QUEUE_NAME)[0]), 15)

    def test_no_token_in_the_keychain_fails_the_run_and_sends_nothing(self):
        def never(*a):
            raise AssertionError("posted with no token")
        with tempfile.TemporaryDirectory() as td:
            state = _state(Path(td))
            code, out = run(state, door=never, token=lambda cfg: None)
            self.assertEqual(code, 1)
            self.assertIn("no token", out)
            self.assertTrue((state / mp.QUEUE_NAME).is_file())

    def test_a_busy_or_broken_door_is_not_a_failed_run(self):
        for status in (429, 500, 503):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as td:
                code, _ = run(_state(Path(td)), door=Door(status))
                self.assertEqual(code, 0)

    def test_a_dry_run_reads_and_prints_but_queues_and_sends_nothing(self):
        def never(*a):
            raise AssertionError("dry run touched the keychain or the door")
        with tempfile.TemporaryDirectory() as td:
            state = _state(Path(td))
            code, out = run(state, "--dry-run", door=never, token=never)
            self.assertEqual(code, 0)
            self.assertFalse((state / mp.QUEUE_NAME).exists())
            printed = out.strip().splitlines()
            self.assertTrue(printed and all(STRICT.match(ln) for ln in printed), out)

    def test_the_keychain_is_asked_for_the_configured_item(self):
        calls = []

        class Proc:
            returncode, stdout = 0, TOKEN + "\n"

        def fake_run(argv, **kw):
            calls.append(argv)
            return Proc()
        orig_run, orig_platform = mp.subprocess.run, mp.sys.platform
        mp.subprocess.run, mp.sys.platform = fake_run, "darwin"
        try:
            got = mp.keychain_token({"keychain_item": "item-a", "keychain_account": "acct"})
            none = mp.keychain_token({"keychain_item": "item-a"})
        finally:
            mp.subprocess.run, mp.sys.platform = orig_run, orig_platform
        self.assertEqual(got, TOKEN)
        self.assertEqual(none, TOKEN)
        self.assertEqual(calls[0], ["security", "find-generic-password", "-s", "item-a", "-a", "acct", "-w"])
        self.assertEqual(calls[1], ["security", "find-generic-password", "-s", "item-a", "-w"])


class OverHttp(unittest.TestCase):
    """The real POST, against a door on loopback."""

    def test_the_request_the_door_receives(self):
        seen = {}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                seen["path"] = self.path
                seen["auth"] = self.headers.get("Authorization")
                seen["body"] = self.rfile.read(int(self.headers["Content-Length"])).decode()
                self.send_response(204)
                self.end_headers()

            def log_message(self, *a):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            cfg = {"url": f"http://127.0.0.1:{server.server_port}/", "keychain_item": "i"}
            status = mp.http_post(mp.write_url(cfg), b"agentm unfiled=1.0 1796700000\n", TOKEN)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(status, 204)
        self.assertEqual(seen["path"], "/api/v2/write?bucket=agentm&precision=s")
        self.assertEqual(seen["auth"], "Token " + TOKEN)
        self.assertEqual(seen["body"], "agentm unfiled=1.0 1796700000\n")

    def test_an_answer_that_is_not_http_is_a_fault_not_a_delay(self):
        import socket
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)

        def answer():
            # Read the whole request and close gently, so the client sees the
            # wrong answer rather than a reset (Windows resets on an early close).
            conn, _ = srv.accept()
            got = b""
            while not (b"\r\n\r\n" in got and got.endswith(b"x")):
                chunk = conn.recv(65536)
                if not chunk:
                    break
                got += chunk
            conn.sendall(b"SSH-2.0-OpenSSH_9.0\r\n")
            conn.shutdown(socket.SHUT_WR)
            conn.settimeout(5)
            try:
                while conn.recv(65536):
                    pass
            except OSError:
                pass
            conn.close()
        threading.Thread(target=answer, daemon=True).start()
        try:
            status = mp.http_post(f"http://127.0.0.1:{srv.getsockname()[1]}/api/v2/write", b"x", TOKEN)
        finally:
            srv.close()
        self.assertEqual(status, 0)

    def test_a_token_that_cannot_go_in_a_header_is_a_fault(self):
        self.assertEqual(mp.http_post("http://127.0.0.1:9/api/v2/write", b"x", "a\r\nX-Evil: 1"), 0)

    def test_an_unreachable_door_and_a_file_url_send_nothing(self):
        self.assertIsNone(mp.http_post("http://127.0.0.1:9/api/v2/write", b"x", TOKEN))
        self.assertIsNone(mp.http_post("file:///etc/hosts", b"x", TOKEN))


if __name__ == "__main__":
    unittest.main()
