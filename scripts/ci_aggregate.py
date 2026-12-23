#!/usr/bin/env python3
"""ci_aggregate.py — wait for the gated workflows on one commit, then pass or fail.

`.github/workflows/ci-all.yml` runs this as `aggregate`, the one check a merge
needs. It passes only when every workflow in WORKFLOWS finished with `success`.

One request a minute reads every workflow at once. The shell loop this replaced
made twelve requests every half minute. GitHub allows a repository's workflows
1,000 an hour between them, so a few open pull requests used that up, and the
first refused request failed the check (2026-12-22). A refused or failed request
is now waited out. The check fails when a workflow did not pass, when one is
unfinished at the deadline, or when GitHub keeps giving a refusal that waiting
cannot mend, such as a bad token.

Environment: REPO, SHA, EVENT, WORKFLOWS (names without `.yml`, space-separated)
and GH_TOKEN for `gh`. Exit 0 when all passed, else 1. Stdlib only.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time

POLL_SECONDS = 60
MAX_BACKOFF_SECONDS = 300
# macOS jobs queue behind each other when several pull requests are open. The
# job's own `timeout-minutes` must be longer, or it ends without saying why.
DEADLINE_SECONDS = 90 * 60
# A bad token or a wrong name won't mend. An outage or the rate limit will.
_LASTING = re.compile(r"HTTP (401|403|404|422)\b|gh auth login|GH_TOKEN environment variable")
MAX_LASTING_REFUSALS = 10


class Unread(Exception):
    """GitHub gave no usable answer. `lasting` is True when waiting cannot mend it."""

    def __init__(self, why: str):
        super().__init__(why)
        self.lasting = bool(_LASTING.search(why)) and "rate limit" not in why.lower()


def read_runs(repo: str, sha: str, event: str, *, run=subprocess.run) -> dict:
    """`{workflow name: (status, conclusion) of its newest run}`, in one request.

    A run counts only by its whole path, so nothing else that shares a file's
    name can stand in for a gated workflow.
    Runs of another event are left out: a branch a bot pushed also carries a
    stale `pull_request` run beside the dispatched one."""
    path = f"repos/{repo}/actions/runs?head_sha={sha}&event={event}&per_page=100"
    try:
        res = run(["gh", "api", path], capture_output=True, encoding="utf-8", errors="replace",
                  timeout=60, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Unread(str(exc)) from exc
    if res.returncode != 0:
        raise Unread((res.stderr or res.stdout).strip() or f"gh exited {res.returncode}")
    try:
        newest: dict = {}
        for r in json.loads(res.stdout)["workflow_runs"]:
            found = re.fullmatch(r"\.github/workflows/([^/@]+)\.yml(@.*)?", r["path"] or "")
            if found and (found[1] not in newest or r["run_number"] > newest[found[1]][0]):
                newest[found[1]] = (r["run_number"], r["status"], r["conclusion"])
        return {name: (status, conclusion) for name, (_, status, conclusion) in newest.items()}
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Unread(f"an answer that did not parse: {exc!r}") from exc


def wait(repo: str, sha: str, event: str, workflows: list, *, run=subprocess.run,
         sleep=time.sleep, clock=time.monotonic, say=print) -> int:
    end = clock() + DEADLINE_SECONDS
    state = {w: ("missing", None) for w in workflows}
    errors = lasting = 0
    last_error = ""
    while True:
        pause = POLL_SECONDS
        try:
            runs = read_runs(repo, sha, event, run=run)
        except Unread as exc:
            errors, last_error = errors + 1, str(exc)[:200]
            lasting = lasting + 1 if exc.lasting else 0
            pause = min(POLL_SECONDS * 2 ** min(errors, 8), MAX_BACKOFF_SECONDS)
            say(f"  GitHub did not answer ({last_error}); asking again in {pause}s")
            if lasting >= MAX_LASTING_REFUSALS:
                say(f"FAIL: GitHub refused {lasting} requests in a row, not for the rate limit: {last_error}")
                return 1
        else:
            errors = lasting = 0
            last_error = ""
            state = {w: runs.get(w, ("missing", None)) for w in workflows}
            say("  " + ", ".join(f"{w}: {result if s == 'completed' else s}" for w, (s, result) in state.items()))
        failed = [f"{w} ({result})" for w, (s, result) in state.items() if s == "completed" and result != "success"]
        waiting = [f"{w} ({s})" for w, (s, _) in state.items() if s != "completed"]
        if not waiting:
            say(f"FAIL: did not pass on {sha}: {', '.join(failed)}" if failed
                else f"PASS: every gated workflow succeeded on {sha}")
            return int(bool(failed))
        left = end - clock()
        if left <= 0:
            say(f"FAIL: not finished after {DEADLINE_SECONDS // 60} minutes: {', '.join(waiting)}"
                + (f". Did not pass: {', '.join(failed)}" if failed else "")
                + (f". The last request was refused: {last_error}" if last_error else ""))
            return 1
        sleep(min(pause, left))


def main() -> int:
    env = os.environ
    workflows = env.get("WORKFLOWS", "").split()
    missing = [k for k in ("REPO", "SHA", "EVENT") if not env.get(k)] + ([] if workflows else ["WORKFLOWS"])
    if missing:
        print(f"FAIL: not set: {', '.join(missing)}")
        return 1
    return wait(env["REPO"], env["SHA"], env["EVENT"], workflows, say=lambda s: print(s, flush=True))


if __name__ == "__main__":
    sys.exit(main())
