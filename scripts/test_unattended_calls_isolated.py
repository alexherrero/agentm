#!/usr/bin/env python3
"""Every unattended model call agentm makes runs without hooks, MCP servers or a saved transcript.

The contracts (task 225, audit U31):
  - an `agy -p` call sets CRICKETS_HOOKS=off (agy has no flag that turns hooks off) and
    AGENTM_AGY_RECALL=off;
  - `alias_backfill` passes --strict-mcp-config with no servers, beside --no-session-persistence;
  - the two graders (answerhood labeller, completeness grade) pass --no-session-persistence;
  - every Python caller of `claude -p` leaves the operator's own settings and instructions out,
    runs in an empty folder and states its effort (vault task 244). `CALLERS` lists them and
    `caller_functions` finds them, so a new one fails here until it is listed and passes.
"""
from __future__ import annotations

import ast
import json
import os
import re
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
import field_brief as fb  # noqa: E402
import lesson_compile as lc  # noqa: E402


class _Proc:
    returncode = 0
    stdout = "{}"
    stderr = ""


def _capture_subprocess(fn):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"], seen["env"], seen["cwd"] = list(cmd), kw.get("env"), kw.get("cwd")
        seen["folder"] = os.listdir(seen["cwd"]) if seen["cwd"] else None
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


def _through_a_runner(call):
    """A caller that takes its runner as an argument, seen as `_capture_subprocess` sees one."""
    seen = {}

    def runner(argv, *args, cwd=None, **kw):
        cwd = cwd or args[1]  # field_brief passes (argv, prompt, cwd, timeout)
        seen.update(cmd=list(argv), cwd=cwd, folder=os.listdir(cwd))
        return 0, "{}", ""

    call(runner)
    return seen


SKILL = "harness/skills/memory/scripts/"

# Every Python function that runs `claude -p` unattended, and how to make it call.
CALLERS = {
    (SKILL + "lesson_compile.py", "run_claude"):
        lambda: _through_a_runner(lambda r: lc.run_claude("p", model="m", budget=1.0, runner=r)),
    (SKILL + "field_brief.py", "run_claude"):
        lambda: _through_a_runner(lambda r: fb.run_claude("p", model="m", budget=1.0, runner=r)),
    ("scripts/health/completeness_grade.py", "_call_claude_json"):
        lambda: _capture_subprocess(lambda: cg._call_claude_json("p")),
    ("scripts/answerhood_labeller.py", "call_model"):
        lambda: _capture_subprocess(lambda: al.call_model("p")),
    ("scripts/alias_backfill.py", "call_model"):
        lambda: _capture_subprocess(lambda: ab.call_model("p", "m", 5)),
}

# Functions that only build the command for a caller above. Whoever uses one is a caller.
BUILDERS = {(SKILL + "lesson_compile.py", "claude_argv"), (SKILL + "field_brief.py", "claude_argv")}

# Found by the same search, and right not to pass the flags.
EXCEPTIONS = {
    ("scripts/health/week1_retrieval_experiment.py", "run_driver_claude"): "an experiment whose runs need hooks",
    ("scripts/health/week3_daemon_retest.py", "run_driver"): "an experiment whose runs need hooks",
    ("scripts/health/proof_drills.py", "refused_hook"): "a drill of a hook that can't run, with no login",
    ("scripts/health/proof_drills.py", "session_then_row"): "the same drill's session",
    (SKILL + "lesson_compile.py", "digest_agy"): "agy's -p",
    ("scripts/health/sufficient_context.py", "_call_agy"): "agy's -p",
    ("scripts/dev_session.py", "_pid_is"): "ps's -p",
    ("scripts/service_install_test.py", "pid"): "systemctl's -p",
}


def caller_functions(source: str, builders: frozenset) -> set:
    """The functions in `source` that may run `claude -p`.

    In a file that says "claude", any function (or the module's own level) that says "-p" or
    "--print"; in any file, any function that uses one of `builders` or holds the command as one
    string. Read loosely on purpose: a command can be built from a variable or over several lines."""
    def words(nodes):
        return {n.value for n in nodes if isinstance(n, ast.Constant) and isinstance(n.value, str)}

    def uses(nodes):
        return {getattr(n, "id", getattr(n, "attr", "")) for n in nodes if isinstance(n, (ast.Name, ast.Attribute))}

    tree = ast.parse(source)
    says_claude = any(re.fullmatch(r"(.*/)?claude", w) for w in words(ast.walk(tree)))
    functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    within = {id(n) for f in functions for n in ast.walk(f)}
    scopes = [(f.name, list(ast.walk(f))) for f in functions]
    scopes.append(("<module>", [n for n in ast.walk(tree) if id(n) not in within]))
    return {name for name, nodes in scopes
            if (says_claude and words(nodes) & {"-p", "--print"}) or uses(nodes) & builders
            or any(re.match(r"(\S*/)?claude (-p|--print)( |$)", w) for w in words(nodes))}


class EveryClaudeCallerIsIsolated(unittest.TestCase):
    def test_each_caller_leaves_the_operators_setup_out_and_states_its_effort(self):
        for (path, name), call in CALLERS.items():
            with self.subTest(caller=f"{path}:{name}"):
                seen = call()
                cmd = seen["cmd"]

                def value(flag):
                    self.assertEqual(cmd.count(flag), 1, flag)
                    return cmd[cmd.index(flag) + 1]

                self.assertEqual(cmd[:2], ["claude", "-p"])
                self.assertEqual(value("--setting-sources"), "project,local")
                self.assertEqual(value("--effort"), "medium")
                self.assertTrue(json.loads(value("--settings"))["disableAllHooks"])
                self.assertEqual(seen["folder"], [], "not run from an empty folder")

    def test_no_caller_is_missing_from_the_list(self):
        files = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "*.py"], cwd=REPO,
                               capture_output=True, text=True, check=True).stdout.splitlines()
        builders = frozenset(name for _, name in BUILDERS)
        found = {(f, name) for f in files if not Path(f).name.startswith("test_") and (REPO / f).is_file()
                 for name in caller_functions((REPO / f).read_text(encoding="utf-8"), builders)}
        self.assertEqual(found, set(CALLERS) | BUILDERS | set(EXCEPTIONS))

    def test_the_search_finds_a_caller_however_it_is_written(self):
        for how, source in {
            "one list": 'def new(p):\n    run(["claude", "-p", p])\n',
            "a variable": 'def new(p):\n    exe = which("claude") or "claude"\n    run([exe, "--print", p])\n',
            "several lines": 'def new(p):\n    cmd = ["claude"]\n    cmd.extend(["-p", p])\n    run(cmd)\n',
            "beside another program": 'def new(p, b):\n    run(["agy", "-p", p] if b else ["claude", "-p", p])\n',
            "the name kept apart": 'EXE = "claude"\n\ndef new(p):\n    run([EXE, "-p", p])\n',
            "a full path": 'def new(p):\n    run(["/usr/local/bin/claude", "-p", p])\n',
            "one string": 'def new(p):\n    run(f"claude -p {p}", shell=True)\n',
            "a shared builder": "def new(p):\n    run(lesson_compile.claude_argv(p, 1))\n",
        }.items():
            self.assertEqual(caller_functions(source, frozenset({"claude_argv"})), {"new"}, how)
        self.assertEqual(caller_functions('run(["claude", "-p", "x"])\n', frozenset()), {"<module>"})
        self.assertEqual(caller_functions('def other():\n    run(["ps", "-p", "1"])\n', frozenset()), set())


if __name__ == "__main__":
    unittest.main()
