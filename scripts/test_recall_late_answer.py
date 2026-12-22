#!/usr/bin/env python3
"""A recall that runs out of time still answers, and the ledger says who did.

Until 2026-12-21 the prompt hook gave the daemon 250ms. The dense arm embeds
the whole prompt, so a long prompt, or two sessions asking at once, went past
it. A late answer was thrown away and the hook showed nothing, and the ledger
wrote the same row it writes when nothing matched. These tests pin the three
changes that fixed it: the dense arm has its own deadline and the words answer
when it is missed, the limits are longer, and each ledger row says which engine
answered or why none did.
"""
from __future__ import annotations

import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

_REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "harness" / "skills" / "memory" / "scripts"))
sys.path.insert(0, str(_REPO / "scripts"))
sys.path.insert(0, str(_REPO / "scripts" / "health"))

import recall  # noqa: E402
import recall_counter  # noqa: E402
import recall_traffic  # noqa: E402
from engine_state_isolation import isolate_module  # noqa: E402

LATE_NOTE = ("hybrid was requested but no query vector was available; "
             "this is the lexical arm alone (check `agentmd status` for the embedder); "
             "the query vector was not ready within 300ms")
NO_MODEL_NOTE = ("hybrid was requested but no query vector was available; "
                 "this is the lexical arm alone (check `agentmd status` for the embedder)")
PROMPT = "what about widgets alignment"


def answer(paths: list, note: str = "") -> str:
    doc: dict = {"results": [{"path": p, "score": 5.0} for p in paths]}
    if note:
        doc["note"] = note
    return json.dumps(doc)


class Daemon:
    """Stands in for `subprocess.run`. Each search gets the next of `replies`,
    the last one repeating; an exception among them is raised. `calls` holds
    the searches only: recall also asks the daemon for the filing contract,
    and that call gets an empty answer and is not counted."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls: list = []
        self.timeouts: list = []

    def __call__(self, argv, **kw):
        if list(argv[1:2]) != ["search"]:
            return subprocess.CompletedProcess(argv, 0, stdout=answer([]), stderr="")
        self.calls.append(list(argv))
        self.timeouts.append(kw.get("timeout"))
        reply = self.replies[min(len(self.calls) - 1, len(self.replies) - 1)]
        if isinstance(reply, BaseException):
            raise reply
        if isinstance(reply, subprocess.CompletedProcess):
            return reply
        return subprocess.CompletedProcess(argv, 0, stdout=reply, stderr="")


def refusing(flag: str) -> subprocess.CompletedProcess:
    """What a binary built before `flag` says to it."""
    return subprocess.CompletedProcess(
        [], 2, stdout="", stderr=f"flag provided but not defined: {flag}\nUsage of search:")


class _Vault(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.vault = self.root / "vault"
        (self.vault / "agent" / "memory").mkdir(parents=True)
        (self.vault / "agent" / "memory" / "widgets.md").write_text(
            "---\nslug: widgets\n---\n\nWidgets are aligned.\n", encoding="utf-8")
        self.ledger = self.root / "recall-history.jsonl"

    def search(self, daemon, **kw):
        status: dict = {}
        with mock.patch.object(recall.subprocess, "run", daemon):
            got = recall._daemon_search(vault=self.vault, query_text=PROMPT, status=status, **kw)
        return got, status

    def submit(self, daemon, prompt: str = PROMPT, **kw) -> tuple:
        """One prompt through the hook's own function. Returns (stdout, row)."""
        out = io.StringIO()
        env = {"AGENTM_RECALL_HISTORY": str(self.ledger)}
        with mock.patch.dict(os.environ, env), mock.patch.object(recall.subprocess, "run", daemon):
            recall.prompt_submit(vault=self.vault, prompt=prompt, session_id="s-1",
                                 stdout=out, stderr=io.StringIO(), **kw)
        rows = [json.loads(ln) for ln in self.ledger.read_text(encoding="utf-8").splitlines()]
        return out.getvalue(), rows[-1]


class TheLimits(unittest.TestCase):
    def test_the_hook_has_600ms_and_the_daemon_500_of_it(self):
        self.assertEqual(recall.PROMPT_SUBMIT_BUDGET_MS, 600)
        self.assertEqual(recall.DAEMON_BUDGET_MS, 500)
        self.assertLess(recall.DAEMON_BUDGET_MS, recall.PROMPT_SUBMIT_BUDGET_MS)

    def test_the_word_search_keeps_room_inside_the_daemons_share(self):
        # Measured 60-97ms for the lexical arm alone, process start included.
        self.assertGreaterEqual(recall.DAEMON_WORD_RESERVE_MS, 150)
        self.assertLess(recall.DAEMON_WORD_RESERVE_MS, recall.DAEMON_BUDGET_MS)


class TheDenseArmsDeadline(_Vault):
    def sent(self, flag: str, **kw) -> str:
        daemon = Daemon(answer([]))
        self.search(daemon, **kw)
        argv = daemon.calls[0]
        return argv[argv.index(flag) + 1]

    def test_the_call_gives_the_vector_the_budget_less_the_words_share(self):
        self.assertEqual(self.sent("-embed-budget-ms"),
                         str(recall.DAEMON_BUDGET_MS - recall.DAEMON_WORD_RESERVE_MS))
        self.assertEqual(self.sent("-embed-budget-ms", budget_ms=10_000), "9800")

    def test_a_budget_smaller_than_the_words_share_still_names_a_deadline(self):
        # Zero would mean "wait as long as it takes" to the daemon.
        self.assertEqual(self.sent("-embed-budget-ms", budget_ms=120), "1")

    def test_the_flag_sits_before_the_search_terms(self):
        daemon = Daemon(answer([]))
        self.search(daemon)
        argv = daemon.calls[0]
        self.assertLess(argv.index("-embed-budget-ms"), len(argv) - 1)
        self.assertEqual(argv[-1], "widgets alignment")

    def test_a_late_vector_is_an_answer_from_the_words(self):
        got, status = self.search(Daemon(answer(["agent/memory/widgets.md"], LATE_NOTE)))
        self.assertEqual([h["path"] for h in got], ["agent/memory/widgets.md"])
        self.assertTrue(status["ran"])
        self.assertEqual(status["mode"], "lexical")
        self.assertTrue(status["vector_late"])

    def test_no_model_is_lexical_and_not_late(self):
        got, status = self.search(Daemon(answer(["agent/memory/widgets.md"], NO_MODEL_NOTE)))
        self.assertEqual(len(got), 1)
        self.assertEqual(status["mode"], "lexical")
        self.assertFalse(status["vector_late"])

    def test_a_vector_in_time_is_hybrid_and_not_late(self):
        _got, status = self.search(Daemon(answer(["agent/memory/widgets.md"])))
        self.assertEqual(status["mode"], "hybrid")
        self.assertFalse(status["vector_late"])


class AnOlderBinary(_Vault):
    def test_one_that_refuses_the_flag_is_asked_again_without_it(self):
        daemon = Daemon(refusing("-embed-budget-ms"), answer(["agent/memory/widgets.md"]))
        got, status = self.search(daemon, project="demo", session_cwd="/tmp/x")
        self.assertEqual(len(got), 1)
        self.assertEqual(len(daemon.calls), 2)
        self.assertIn("-embed-budget-ms", daemon.calls[0])
        self.assertNotIn("-embed-budget-ms", daemon.calls[1])
        # The retry keeps everything else the first call carried.
        for flag in ("-project", "-cwd", "-question", "-mode"):
            self.assertIn(flag, daemon.calls[1], flag)
        self.assertTrue(status["ran"])

    def test_one_missing_two_flags_is_asked_a_third_time_without_both(self):
        daemon = Daemon(refusing("-embed-budget-ms"), refusing("-project"),
                        answer(["agent/memory/widgets.md"]))
        got, _status = self.search(daemon, project="demo", session_cwd="/tmp/x")
        self.assertEqual(len(got), 1)
        self.assertEqual(len(daemon.calls), 3)
        self.assertNotIn("-embed-budget-ms", daemon.calls[2])
        self.assertNotIn("-project", daemon.calls[2])
        self.assertIn("-cwd", daemon.calls[2])

    def test_a_refusal_that_is_not_about_a_flag_is_not_retried(self):
        broken = subprocess.CompletedProcess([], 1, stdout="", stderr="agentmd: index is locked")
        daemon = Daemon(broken)
        got, status = self.search(daemon)
        self.assertIsNone(got)
        self.assertEqual(len(daemon.calls), 1)
        self.assertEqual(status["no_answer"], recall.NO_ANSWER_FAILED)

    def test_a_prompt_that_is_the_name_of_a_flag_is_not_taken_for_one(self):
        argv = ["agentmd", "search", "-question", "-cwd", "-embed-budget-ms", "300",
                "-cwd", "/tmp/x", "terms"]
        self.assertEqual(recall._daemon_flag_at(argv, "-cwd"), 6)
        self.assertEqual(recall._daemon_flag_at(argv, "-embed-budget-ms"), 4)
        self.assertIsNone(recall._daemon_flag_at(argv, "-project"))


class WhyTheDaemonGaveNoAnswer(_Vault):
    def code(self, daemon, **kw) -> str:
        got, status = self.search(daemon, **kw)
        self.assertIsNone(got)
        return status["no_answer"]

    def test_cut_off(self):
        late = subprocess.TimeoutExpired(cmd="agentmd", timeout=0.5)
        self.assertEqual(self.code(Daemon(late)), "timeout")

    def test_cut_off_on_the_retry(self):
        late = subprocess.TimeoutExpired(cmd="agentmd", timeout=0.5)
        self.assertEqual(self.code(Daemon(refusing("-embed-budget-ms"), late)), "timeout")

    def test_not_installed(self):
        self.assertEqual(self.code(Daemon(FileNotFoundError("agentmd"))), "not_installed")

    def test_it_ran_and_printed_no_answer(self):
        self.assertEqual(self.code(Daemon("not json")), "failed")

    def test_nothing_to_search_for(self):
        daemon = Daemon(answer([]))
        status: dict = {}
        with mock.patch.object(recall.subprocess, "run", daemon):
            got = recall._daemon_search(vault=self.vault, query_text="ok do it", status=status)
        self.assertIsNone(got)
        self.assertEqual(daemon.calls, [])
        self.assertEqual(status["no_answer"], "no_terms")


class TheLedgerSaysWhoAnswered(_Vault):
    def test_an_answer_from_the_daemon(self):
        out, row = self.submit(Daemon(answer(["agent/memory/widgets.md"])), budget_ms=10_000)
        self.assertIn("widgets.md", out)
        self.assertEqual(row["engine"], "daemon")
        self.assertEqual(row["mode"], "hybrid")
        self.assertIsInstance(row["elapsed_ms"], int)
        self.assertNotIn("no_answer", row)
        self.assertNotIn("vector_late", row)

    def test_a_late_vector_is_shown_and_marked(self):
        out, row = self.submit(Daemon(answer(["agent/memory/widgets.md"], LATE_NOTE)),
                               budget_ms=10_000)
        self.assertIn("widgets.md", out, "the words' answer was not shown")
        self.assertEqual(row["hit_count"], 1)
        self.assertEqual(row["mode"], "lexical")
        self.assertIs(row["vector_late"], True)

    def test_a_daemon_that_was_cut_off_and_a_fallback_that_was_too(self):
        # What a real vault does: the in-process walk cannot finish in what is
        # left, so it is thrown away and nothing is shown.
        late = subprocess.TimeoutExpired(cmd="agentmd", timeout=0.5)

        def cut_short(*, status, **_kw):
            status.update({"searched": False,
                           "lexical": {"complete": False, "walked": 70, "total": 1745}})
            return []

        with mock.patch.object(recall, "query", cut_short):
            out, row = self.submit(Daemon(late), budget_ms=10_000)
        self.assertEqual(out, "")
        self.assertEqual(row["hit_count"], 0)
        self.assertEqual(row["engine"], "in-process")
        self.assertEqual(row["no_answer"], "timeout")
        self.assertIs(row["searched"], False)
        self.assertNotIn("drops", row, "a recall nobody answered recorded drop counts")
        self.assertTrue(recall_counter.unanswered(row))

    def test_a_daemon_that_was_cut_off_and_a_fallback_that_answered(self):
        # A vault this small is walked in time. The row still says the daemon
        # was cut off, and it is not an unanswered recall: something was shown.
        late = subprocess.TimeoutExpired(cmd="agentmd", timeout=0.5)
        out, row = self.submit(Daemon(late), budget_ms=10_000)
        self.assertIn("widgets.md", out)
        self.assertEqual(row["engine"], "in-process")
        self.assertEqual(row["no_answer"], "timeout")
        self.assertNotIn("searched", row)
        self.assertFalse(recall_counter.unanswered(row))

    def test_a_prompt_with_nothing_to_search_for(self):
        _out, row = self.submit(Daemon(answer([])), prompt="ok do it", budget_ms=10_000)
        self.assertEqual(row["no_answer"], "no_terms")
        self.assertFalse(recall_counter.unanswered(row), "a prompt that asked nothing is not a miss")

    def test_a_search_that_matched_nothing_is_an_answer(self):
        _out, row = self.submit(Daemon(answer([])), budget_ms=10_000)
        self.assertEqual(row["hit_count"], 0)
        self.assertEqual(row["engine"], "daemon")
        self.assertNotIn("no_answer", row)
        self.assertFalse(recall_counter.unanswered(row))

    def test_the_row_holds_codes_and_never_a_reasons_words(self):
        # A failing binary's stderr can quote a path or a prompt.
        leaky = subprocess.CompletedProcess(
            [], 1, stdout="", stderr="agentmd: cannot open /srv/data/secret-plans.db")
        _out, row = self.submit(Daemon(leaky), budget_ms=10_000)
        self.assertEqual(row["no_answer"], "failed")
        self.assertNotIn("secret-plans", json.dumps(row))
        self.assertNotIn("widgets alignment", json.dumps(row))


class TheLedgerRow(unittest.TestCase):
    def row(self, **kw) -> dict:
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "h.jsonl"
            recall_counter.record_recall("some prompt", [], history_path=path, **kw)
            return json.loads(path.read_text(encoding="utf-8").strip())

    def test_a_caller_that_passes_no_answer_writes_the_old_row(self):
        self.assertEqual(sorted(self.row()), ["hit_count", "hit_slugs", "query_hash", "ts"])

    def test_only_the_known_fields_are_written(self):
        row = self.row(answer={"engine": "daemon", "mode": "lexical", "elapsed_ms": 412.7,
                               "vector_late": True, "reason": "agentmd exited 1: /srv/x",
                               "terms": "secret words"})
        self.assertEqual(row["engine"], "daemon")
        self.assertEqual(row["elapsed_ms"], 412)
        self.assertIs(row["vector_late"], True)
        self.assertNotIn("reason", row)
        self.assertNotIn("terms", row)

    def test_searched_false_is_written_and_an_absent_field_is_not(self):
        row = self.row(answer={"engine": "in-process", "no_answer": "timeout", "searched": False})
        self.assertIs(row["searched"], False)
        self.assertNotIn("mode", row)
        self.assertNotIn("elapsed_ms", row)


class TheTrafficSummary(unittest.TestCase):
    ROWS = [
        {"ts": "2026-12-21T01:00:00+00:00", "hit_count": 2, "engine": "daemon", "mode": "hybrid"},
        {"ts": "2026-12-21T01:01:00+00:00", "hit_count": 1, "engine": "daemon", "mode": "lexical",
         "vector_late": True},
        {"ts": "2026-12-21T01:02:00+00:00", "hit_count": 0, "engine": "daemon", "mode": "hybrid",
         "drops": {"returned": 0}},
        {"ts": "2026-12-21T01:03:00+00:00", "hit_count": 0, "engine": "in-process",
         "no_answer": "timeout", "searched": False},
        {"ts": "2026-12-21T01:04:00+00:00", "hit_count": 0, "engine": "in-process",
         "no_answer": "timeout", "searched": False},
        {"ts": "2026-12-21T01:05:00+00:00", "hit_count": 0, "engine": "in-process",
         "no_answer": "no_terms"},
        # A row from before the reason was recorded.
        {"ts": "2026-12-20T01:00:00+00:00", "hit_count": 0},
    ]

    def test_a_recall_nobody_answered_is_not_counted_as_matching_nothing(self):
        s = recall_traffic.summarize(self.ROWS, [])
        self.assertEqual(s["unanswered"], 2)
        self.assertEqual(s["no_answer"], {"no_terms": 1, "timeout": 2})
        self.assertEqual(s["vector_late"], 1)
        # Matched nothing: the answered empty, the prompt with nothing to search
        # for, and the old row that cannot be told apart.
        self.assertEqual(s["zero_hit"], 3)
        self.assertEqual(s["unanswered_rate"], round(2 / 7, 4))

    def test_both_modules_agree_on_which_codes_mean_unanswered(self):
        self.assertEqual(recall_traffic.UNANSWERED_CODES, recall_counter.UNANSWERED_CODES)
        for row in self.ROWS:
            self.assertEqual(recall_traffic.unanswered(row), recall_counter.unanswered(row), row)

    def test_every_code_the_hook_writes_is_one_the_readers_know(self):
        written = {recall.NO_ANSWER_NO_TERMS, recall.NO_ANSWER_TIMEOUT, recall.NO_ANSWER_NOT_INSTALLED,
                   recall.NO_ANSWER_BUDGET_SPENT, recall.NO_ANSWER_FAILED}
        self.assertEqual(written - {recall.NO_ANSWER_NO_TERMS}, set(recall_counter.UNANSWERED_CODES))


class TheDaemonsWordsMatch(unittest.TestCase):
    """The late mark is a contract between two languages. Read the Go source,
    so a reworded note fails here and not in the field."""

    def test_the_mark_is_in_the_daemons_note(self):
        src = (_REPO / "daemon" / "cmd" / "agentmd" / "main.go").read_text(encoding="utf-8")
        line = next(ln for ln in src.splitlines() if ln.startswith("const noteVectorLate"))
        self.assertIn(recall._DAEMON_VECTOR_LATE_MARK, line)
        self.assertIn('fs.Int("embed-budget-ms"', src)

    def test_the_degrade_mark_is_in_the_index(self):
        src = (_REPO / "daemon" / "internal" / "index" / "search.go").read_text(encoding="utf-8")
        self.assertIn(recall._DAEMON_HYBRID_DEGRADE_MARK, src)


isolate_module(globals())

if __name__ == "__main__":
    unittest.main()
