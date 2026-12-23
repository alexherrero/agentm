#!/usr/bin/env python3
"""test_ci_aggregate.py — the one required check waits for the others and survives a refused request.

`gh` and the clock are stand-ins: no network, and no real waiting.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import ci_aggregate as agg

NAMES = ["tests-linux", "daemon"]
DENIED = "gh: Resource not accessible by integration (HTTP 403)"
LIMITED = "gh: API rate limit exceeded for installation. (HTTP 403)"


def runs(*rows):
    """An answer listing `(workflow, status, conclusion)` rows, or `(..., run number)`."""
    return json.dumps({"workflow_runs": [
        {"path": f".github/workflows/{r[0]}.yml", "status": r[1], "conclusion": r[2],
         "run_number": r[3] if len(r) > 3 else 1} for r in rows]})


DONE = runs(("tests-linux", "completed", "success"), ("daemon", "completed", "success"))
BUSY = runs(("tests-linux", "completed", "success"), ("daemon", "queued", None))


class Refused(str):
    """An answer `gh` gives by failing."""


class Aggregate(unittest.TestCase):
    def wait(self, *answers):
        """Run `wait` on these answers, the last one repeated. Returns `(exit, output)`."""
        self.calls, self.now, self.slept, said = [], 0.0, [], []

        def run(cmd, **kw):
            a = answers[min(len(self.calls), len(answers) - 1)]
            self.calls.append(cmd)
            if isinstance(a, Exception):
                raise a
            bad = isinstance(a, Refused)
            return subprocess.CompletedProcess(cmd, int(bad), "" if bad else a, str(a) if bad else "")

        def sleep(s):
            self.now += s
            self.slept.append(s)
        code = agg.wait("o/r", "abc", "pull_request", NAMES, run=run, sleep=sleep, clock=lambda: self.now,
                        say=said.append)
        return code, "\n".join(said)

    def test_it_waits_for_all_of_them_and_passes(self):
        code, out = self.wait(runs(), BUSY, DONE)
        self.assertEqual((code, len(self.calls)), (0, 3))
        self.assertIn("PASS", out)

    def test_one_request_reads_every_workflow(self):
        self.wait(DONE)
        self.assertEqual(self.calls, [["gh", "api", "repos/o/r/actions/runs?head_sha=abc&event=pull_request&per_page=100"]])

    def test_it_stays_far_inside_the_hourly_limit(self):
        # 1,000 requests an hour, shared by every open pull request and every other workflow.
        self.wait(BUSY)
        self.assertLessEqual(len(self.calls) / (agg.DEADLINE_SECONDS / 3600), 61)

    def test_a_rate_limit_is_waited_out(self):
        code, out = self.wait(BUSY, *[Refused(LIMITED)] * 12, DONE)
        self.assertEqual(code, 0)
        self.assertIn("rate limit", out)
        self.assertEqual(max(self.slept), agg.MAX_BACKOFF_SECONDS)

    def test_a_dropped_or_garbled_answer_is_asked_for_again(self):
        for bad in (OSError("no gh"), subprocess.TimeoutExpired("gh", 60), "<html>", "[]", '{"workflow_runs": [{}]}',
                    json.dumps({"workflow_runs": [{"path": ".github/workflows/daemon.yml", "run_number": 1}]}),
                    Refused("gh: HTTP 502")):
            with self.subTest(bad=str(bad)):
                self.assertEqual(self.wait(bad, DONE)[0], 0)

    def test_a_long_outage_is_waited_out(self):
        for down in (Refused("gh: HTTP 502"), Refused("error connecting to api.github.com"), OSError("reset")):
            with self.subTest(down=str(down)):
                self.assertEqual(self.wait(*[down] * 14, DONE)[0], 0)

    def test_an_answer_that_is_not_text_does_not_stop_it(self):
        with mock.patch.dict(os.environ, {"PATH": ""}):
            with self.assertRaises(agg.Unread):
                agg.read_runs("o/r", "abc", "pull_request", run=lambda cmd, **kw: subprocess.run(
                    [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'\\xff\\xfe')"], **kw))

    def test_a_refusal_that_will_not_mend_fails_before_the_deadline(self):
        code, out = self.wait(Refused(DENIED))
        self.assertEqual((code, len(self.calls)), (1, agg.MAX_LASTING_REFUSALS))
        self.assertIn("not accessible", out)
        self.assertLess(self.now, agg.DEADLINE_SECONDS)
        for said in ("gh: Bad credentials (HTTP 401)", "gh: Not Found (HTTP 404)", "gh: Validation Failed (HTTP 422)",
                     "please run:  gh auth login", "set the GH_TOKEN environment variable"):
            with self.subTest(said=said):
                self.wait(Refused(said))
                self.assertEqual(len(self.calls), 10)

    def test_only_refusals_in_a_row_count_and_the_wait_starts_over(self):
        nine = [Refused(DENIED)] * (agg.MAX_LASTING_REFUSALS - 1)
        for between in (BUSY, Refused(LIMITED)):
            with self.subTest(between=str(between)[:20]):
                self.assertEqual(self.wait(*nine, between, *nine, DONE)[0], 0)
        self.wait(Refused(LIMITED), Refused(LIMITED), BUSY, Refused(LIMITED), DONE)
        self.assertEqual(self.slept, [120, 240, 60, 120])
        # an error that has passed is not blamed at the deadline
        self.assertNotIn("refused", self.wait(Refused(LIMITED), BUSY)[1].splitlines()[-1])

    def test_a_workflow_that_did_not_pass_fails_and_is_named(self):
        for conclusion in ("failure", "cancelled", "skipped", "timed_out", "action_required", "neutral", "stale", None):
            with self.subTest(conclusion=conclusion):
                code, out = self.wait(runs(("tests-linux", "completed", "success"), ("daemon", "completed", conclusion)))
                self.assertEqual(code, 1)
                self.assertIn(f"did not pass on abc: daemon ({conclusion})", out)

    def test_running_out_of_time_fails_and_says_what_was_missing(self):
        for answer, want in ((BUSY, "daemon (queued)"), (runs(("daemon", "completed", "success")), "tests-linux (missing)")):
            with self.subTest(want=want):
                code, out = self.wait(answer)
                self.assertEqual((code, self.now), (1, agg.DEADLINE_SECONDS))
                self.assertIn(f"not finished after 90 minutes: {want}", out)

    def test_a_failure_is_named_even_when_another_never_started(self):
        _, out = self.wait(runs(("tests-linux", "completed", "failure")))
        self.assertIn("daemon (missing). Did not pass: tests-linux (failure)", out.splitlines()[-1])

    def test_a_run_with_no_path_is_passed_over(self):
        answer = json.loads(DONE)
        answer["workflow_runs"].append({"path": None, "run_number": 1})
        self.assertEqual(self.wait(json.dumps(answer))[0], 0)

    def test_only_the_workflow_file_itself_counts(self):
        def answer(path, conclusion):
            both = json.loads(runs(("tests-linux", "completed", "success"), ("daemon", "completed", "failure")))
            both["workflow_runs"].append({"path": path, "status": "completed", "conclusion": conclusion, "run_number": 9})
            return json.dumps(both)
        for other in ("dynamic/x/daemon", "dynamic/x/daemon.yml", ".github/workflows/sub/daemon.yml", ".github/workflows/daemon.yaml"):
            with self.subTest(other=other):
                self.assertEqual(self.wait(answer(other, "success"))[0], 1)
        self.assertEqual(self.wait(answer(".github/workflows/daemon.yml@refs/heads/main", "success"))[0], 0)

    def test_a_limit_that_outlasts_the_deadline_fails_and_says_so(self):
        code, out = self.wait(BUSY, Refused(LIMITED))
        self.assertEqual((code, self.now), (1, agg.DEADLINE_SECONDS))
        self.assertIn("daemon (queued). The last request was refused: gh: API rate limit", out)

    def test_the_newest_run_of_a_workflow_counts(self):
        linux = ("tests-linux", "completed", "success")
        old, new = ("daemon", "completed", "failure", 7), ("daemon", "completed", "success", 8)
        for rows in ((linux, old, new), (linux, new, old)):
            self.assertEqual(self.wait(runs(*rows))[0], 0)

    def test_a_setting_left_out_fails(self):
        with mock.patch.dict(os.environ, {"REPO": "o/r", "SHA": "", "EVENT": "x", "WORKFLOWS": ""}):
            with mock.patch("builtins.print") as said:
                self.assertEqual(agg.main(), 1)
        self.assertIn("SHA, WORKFLOWS", said.call_args[0][0])


class TheJob(unittest.TestCase):
    def test_the_job_outlasts_the_script_and_runs_it(self):
        text = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "ci-all.yml").read_text(encoding="utf-8")
        self.assertGreater(int(re.search(r"timeout-minutes: (\d+)", text).group(1)) * 60, agg.DEADLINE_SECONDS)
        self.assertRegex(text, r'WORKFLOWS="[^"]+" python3 scripts/ci_aggregate\.py')


if __name__ == "__main__":
    unittest.main()
