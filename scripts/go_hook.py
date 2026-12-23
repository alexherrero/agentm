#!/usr/bin/env python3
"""go_hook.py — run `agentmd hook <name>` in a test, from the binary of this tree.

The session hooks moved out of bash and Python into `agentmd` (task 214). Their
tests moved with them, and this is the one way a Python suite starts one. The
binary is `$AGENTMD`, which check-all.sh and CI build from this tree, else one
built here once for the process. A machine with neither it nor Go skips.
"""
from __future__ import annotations

import atexit
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_built: "str | None" = None


def agentmd() -> str:
    """The binary under test, or SkipTest where none can be had."""
    global _built
    named = os.environ.get("AGENTMD", "").strip()
    # A suite that ran earlier may have left $AGENTMD naming a build it deleted,
    # or the installed release, which runs older hooks than this tree's.
    if named and named != shutil.which("agentmd") and os.access(named, os.X_OK):
        return named
    if _built is None:
        if shutil.which("go") is None:
            raise unittest.SkipTest("go is not on this machine; set $AGENTMD to a built binary")
        folder = tempfile.mkdtemp(prefix="agentm-go-hook-")
        atexit.register(shutil.rmtree, folder, ignore_errors=True)
        out = Path(folder) / ("agentmd.exe" if os.name == "nt" else "agentmd")
        subprocess.run(["go", "build", "-o", str(out), "./cmd/agentmd"], cwd=REPO / "daemon", check=True)
        _built = str(out)
    return _built


def run(name: str, payload, env: dict, *, cwd=None, args=()) -> subprocess.CompletedProcess:
    """One run of a hook, as a host starts it: JSON on stdin, `env` and nothing else."""
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run([agentmd(), "hook", name, *args], input=text, env=env, cwd=str(cwd) if cwd else None,
                          capture_output=True, text=True, encoding="utf-8", timeout=60)


def reindex(env: dict) -> None:
    """Index the vault `env` names, which the prompt hook searches and never does itself."""
    r = subprocess.run([agentmd(), "reindex"], env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
    if r.returncode != 0:
        raise AssertionError(f"agentmd reindex exited {r.returncode}: {r.stderr}")


def session_start(*, vault, stdout, stderr, session_id=None, source=None, token_budget=None,
                  budget_ms: int = 60_000) -> int:
    """What session start prints for `vault`, on a scratch home and with the
    engine state the calling test already has. `budget_ms` is long by default,
    so a loaded machine cannot make a test read half a tier."""
    return _in_a_scratch_home("session-start", {"session_id": session_id, "source": source}, vault=vault,
                              stdout=stdout, stderr=stderr, token_budget=token_budget, budget_ms=budget_ms)


def prompt_submit(*, vault, prompt, stdout, stderr, session_id=None, token_budget=None,
                  budget_ms: int = 60_000) -> int:
    """What the prompt hook prints for `prompt`, with `vault` indexed first. No
    model is in reach of a scratch home, so the search is by words."""
    return _in_a_scratch_home("prompt-submit", {"prompt": prompt, "session_id": session_id}, vault=vault,
                              stdout=stdout, stderr=stderr, token_budget=token_budget, budget_ms=budget_ms)


def project_brief(*, vault, stdout, stderr) -> int:
    """What the opening brief prints for a folder that is no project's, with `vault` in use."""
    return _in_a_scratch_home("project-brief", {"session_id": "s"}, vault=vault, stdout=stdout, stderr=stderr,
                              token_budget=None, budget_ms=60_000)


def _in_a_scratch_home(name, payload, *, vault, stdout, stderr, token_budget, budget_ms) -> int:
    with tempfile.TemporaryDirectory(prefix="agentm-go-hook-home-") as home:
        env = {k: v for k, v in os.environ.items()
               if k not in ("MEMORY_VAULT_PATH", "AGENTM_INSTALL_PREFIX", "AGENTM_HOST", "RECALL_TOKEN_BUDGET")}
        env.update(HOME=home, USERPROFILE=home, AGENTM_HOME=str(REPO), MEMORY_ROOT=str(vault),
                   RECALL_BUDGET_MS=str(budget_ms))
        # Its own state, unless the test already has some: never the operator's.
        env.setdefault("AGENTM_STATE_DIR", str(Path(home) / "state"))
        if token_budget is not None:
            env["RECALL_TOKEN_BUDGET"] = str(token_budget)
        if name == "prompt-submit":
            reindex(env)
        payload = dict(payload, cwd=home)
        r = run(name, {k: v for k, v in payload.items() if v is not None}, env, cwd=home)
    stdout.write(r.stdout)
    stderr.write(r.stderr)
    return r.returncode
