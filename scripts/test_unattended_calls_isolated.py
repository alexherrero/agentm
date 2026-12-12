#!/usr/bin/env python3
"""Every unattended model call agentm makes runs without hooks, MCP servers or a saved transcript.

The contracts (task 225, audit U31):
  - an `agy -p` call sets CRICKETS_HOOKS=off (agy has no flag that turns hooks off) and
    AGENTM_AGY_RECALL=off;
  - `alias_backfill` passes --strict-mcp-config with no servers, beside --no-session-persistence;
  - the two graders (answerhood labeller, completeness grade) pass --no-session-persistence.
"""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
for p in (HERE, HERE / "health", REPO / "harness" / "skills" / "memory" / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import alias_backfill as ab  # noqa: E402
import answerhood_labeller as al  # noqa: E402
import completeness_grade as cg  # noqa: E402
import lesson_compile as lc  # noqa: E402


class _Proc:
    returncode = 0
    stdout = "{}"
    stderr = ""


def _capture_subprocess(fn):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"], seen["env"] = list(cmd), kw.get("env")
        return _Proc()

    real = subprocess.run
    subprocess.run = fake_run
    try:
        try:
            fn()
        except Exception:
            pass  # only the argv and env the call was made with matter here
    finally:
        subprocess.run = real
    return seen


class UnattendedCallsAreIsolated(unittest.TestCase):
    def test_the_lesson_compile_digest_turns_crickets_hooks_off(self):
        seen = {}

        def runner(argv, timeout=None, env=None, **kw):
            seen["env"] = env
            return 0, "digest", ""

        lc.digest_agy("text", model="m", runner=runner)
        self.assertEqual(seen["env"]["CRICKETS_HOOKS"], "off")
        self.assertEqual(seen["env"]["AGENTM_AGY_RECALL"], "off")

    def test_alias_backfill_passes_strict_mcp_config_with_no_servers(self):
        seen = _capture_subprocess(lambda: ab.call_model("p", "m", 5))
        cmd = seen["cmd"]
        self.assertIn("--strict-mcp-config", cmd)
        self.assertEqual(cmd[cmd.index("--mcp-config") + 1], '{"mcpServers":{}}')
        self.assertIn("--no-session-persistence", cmd)

    def test_the_answerhood_labeller_keeps_no_session_transcript(self):
        seen = _capture_subprocess(lambda: al.call_model("p"))
        self.assertIn("--no-session-persistence", seen["cmd"])

    def test_the_completeness_grader_keeps_no_session_transcript(self):
        seen = _capture_subprocess(lambda: cg._call_claude_json("p"))
        self.assertIn("--no-session-persistence", seen["cmd"])


if __name__ == "__main__":
    unittest.main()
