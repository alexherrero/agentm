#!/usr/bin/env python3
"""agentm's Claude plugin (scripts/build_claude_plugin.py) and the Antigravity
plugin built from it.

Run: python3 scripts/test_build_claude_plugin.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
sys.path.insert(0, str(_HERE))

import build_claude_plugin as bcp  # noqa: E402
import go_hook  # noqa: E402

_CLAUDE = shutil.which("claude")
_BASH = shutil.which("bash")
# The hooks agentmd runs, by the name it knows them under (task 214).
_IN_AGENTMD = {
    "session-start": "memory-recall-session-start", "prompt-submit": "memory-recall-prompt-submit",
    "harness-context": "harness-context-session-start", "compaction-marker": "compaction-marker",
    "compaction-reanchor": "compaction-reanchor", "project-brief": "project-brief-session-start",
    "vault-worktree-guard": "vault-worktree-guard", "verify-dispatch": "verify-dispatch",
    "reflect-stop": "memory-reflect-stop", "automemory-note": "memory-automemory-note",
    "read-only-sessions": "read-only-sessions",
}


class _Built(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="agentm-plugin-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        self.home = self.root / "home"
        self.release = self.home / ".local" / "share" / "agentm" / "releases" / "1.2.3"
        self.out = self.release / "claude"
        bcp.build(_REPO, self.out, "1.2.3")
        self.plugin = self.out / "agentm"
        self.hooks = json.loads((self.plugin / "hooks" / "hooks.json").read_text())["hooks"]

    def current(self) -> Path:
        link = self.home / ".local" / "share" / "agentm" / "current"
        link.symlink_to(self.release, target_is_directory=True)
        return link

    def env(self, **extra: str) -> dict:
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("CLAUDE", "AGENTM_HOME", "AGENTM_INSTALL"))}
        return {**env, "HOME": str(self.home), "USERPROFILE": str(self.home),
                "CLAUDE_CONFIG_DIR": str(self.root / "cfg"), **extra}


class TestPlugin(_Built):
    def fragments(self) -> list[tuple]:
        """(event, matcher, timeout, hook) for every entry the fragments register."""
        out = []
        for p in sorted((_REPO / "harness" / "hooks").glob("*/settings-fragment-bash.json")):
            for event, groups in json.loads(p.read_text())["hooks"].items():
                for g in groups:
                    for h in g["hooks"]:
                        out.append((event, g.get("matcher"), h.get("timeout"), p.parent.name))
        return out

    def test_every_fragment_entry_is_there_exactly_once(self) -> None:
        got = []
        for event, groups in self.hooks.items():
            for g in groups:
                for h in g["hooks"]:
                    self.assertTrue(h["command"].startswith(f"{bcp.AGENTMD} hook "), h["command"])
                    name = _IN_AGENTMD[h["command"].removeprefix(f"{bcp.AGENTMD} hook ")]
                    got.append((event, g.get("matcher"), h.get("timeout"), name))
        want = self.fragments()
        self.assertEqual(len(want), 13)  # one of the eleven hooks is there for three events
        self.assertEqual(Counter(got), Counter(want))

    def test_a_failure_of_the_hook_that_holds_sessions_blocks_the_call(self) -> None:
        held = [h for e in ("PreToolUse", "PreSkillShellCommand") for g in self.hooks[e] for h in g["hooks"]
                if h["command"].endswith("read-only-sessions")]
        self.assertEqual([h.get("onFailure") for h in held], ["block", "block"])
        self.assertTrue(all("onFailure" not in h for gs in self.hooks.values() for g in gs for h in g["hooks"] if h not in held))

    def test_the_module_that_wakes_open_sessions_is_there(self) -> None:
        said = json.loads((self.plugin / "hooks" / "hooks.json").read_text())
        self.assertEqual(said["modules"], ["./wake.ts"])
        self.assertEqual((self.plugin / "hooks" / "wake.ts").read_bytes(), (_REPO / "harness" / "watch" / "wake.ts").read_bytes())

    def test_every_hook_dir_is_registered(self) -> None:
        self.assertEqual({d.name for d in bcp.hook_dirs(_REPO)}, {f[3] for f in self.fragments()})

    def test_the_lookup_is_the_only_code_among_the_hooks(self) -> None:
        """No file under harness/hooks/ starts Python for a hook: there is no script, and
        every fragment, both shells', runs a hook the binary has and nothing else."""
        code = {p.relative_to(self.plugin / "hooks").as_posix() for p in (self.plugin / "hooks").rglob("*")
                if p.is_file() and p.suffix not in (".md", ".json")}
        self.assertEqual(code, {"lib/locate-agentm.sh", "lib/locate-agentm.ps1", "lib/locate_agentm.py", "wake.ts"})
        known = subprocess.run([go_hook.agentmd(), "hook", "--help"], capture_output=True, text=True).stderr.split("Hooks:")[1].split()
        said = [h["command"] for p in (_REPO / "harness" / "hooks").glob("*/settings-fragment-*.json")
                for groups in json.loads(p.read_text(encoding="utf-8"))["hooks"].values() for g in groups for h in g["hooks"]]
        self.assertEqual(sorted(said), sorted([f"agentmd hook {n}" for n in (*_IN_AGENTMD, "read-only-sessions", "read-only-sessions")] * 2))
        self.assertLessEqual(set(_IN_AGENTMD), set(known))
        for name in ("locate-agentm.sh", "locate_agentm.py"):
            self.assertTrue((self.plugin / "hooks" / "lib" / name).is_file())

    def test_skills_and_no_agent(self) -> None:
        self.assertEqual(sorted(p.parent.name for p in self.plugin.glob("skills/*/SKILL.md")),
                         ["console", "doctor", "memory"])
        # The last agent, adapt-evaluator, retired with skill discovery (GH #840).
        self.assertFalse((self.plugin / "agents").exists())
        # The engine is found by the locator; a second copy would drift from it.
        self.assertEqual(list(self.plugin.rglob("recall.py")), [])

    def test_manifests(self) -> None:
        market = json.loads((self.out / ".claude-plugin" / "marketplace.json").read_text())
        plugin = json.loads((self.plugin / ".claude-plugin" / "plugin.json").read_text())
        self.assertEqual((market["name"], market["plugins"][0]["name"]), ("agentm", "agentm"))
        self.assertEqual((market["plugins"][0]["version"], plugin["version"]), ("1.2.3", "1.2.3"))
        self.assertEqual((self.out / market["plugins"][0]["source"]).resolve(), self.plugin)

    def test_a_rebuild_drops_what_is_gone(self) -> None:
        (self.plugin / "hooks" / "stale").mkdir()
        bcp.build(_REPO, self.out, "1.2.4")
        self.assertFalse((self.plugin / "hooks" / "stale").exists())

    def test_a_hook_without_a_fragment_is_an_error(self) -> None:
        repo = self.root / "repo"
        shutil.copytree(_REPO / "harness" / "hooks", repo / "harness" / "hooks")
        (repo / "harness" / "hooks" / "verify-dispatch" / "settings-fragment-bash.json").unlink()
        with self.assertRaisesRegex(bcp.BuildError, "verify-dispatch"):
            bcp.hooks_json(repo)

    def test_a_hook_that_runs_anything_but_agentmd_is_an_error(self) -> None:
        repo = self.root / "repo"
        shutil.copytree(_REPO / "harness" / "hooks", repo / "harness" / "hooks")
        fragment = repo / "harness" / "hooks" / "memory-reflect-stop" / "settings-fragment-bash.json"
        # A script that is there makes no difference.
        (fragment.parent / "memory-reflect-stop.sh").write_text("exit 0\n", encoding="utf-8")
        good = fragment.read_text(encoding="utf-8")
        for command in ("bash .claude/hooks/memory-reflect-stop.sh", "agentmd hook reflect-stop && python3 x.py",
                        "agentmd hook reflect-stop --host x", "agentmd hook reflect-stop\\n"):
            with self.subTest(command=command):
                fragment.write_text(good.replace("agentmd hook reflect-stop", command), encoding="utf-8")
                with self.assertRaisesRegex(bcp.BuildError, "memory-reflect-stop: runs "):
                    bcp.hooks_json(repo)

    @unittest.skipIf(_BASH is None or os.name == "nt", "hosts run a hook's command with sh")
    def test_the_command_runs_the_releases_own_binary(self) -> None:
        """Through `current`, or the tree AGENTM_HOME names, with a home that has
        a space in it."""
        command = next(h["command"] for g in self.hooks["SessionStart"] for h in g["hooks"]
                       if h["command"].endswith(" hook session-start"))
        for env in ({"HOME": str(self.root / "a home")}, {"HOME": "/nowhere", "AGENTM_HOME": str(self.root / "a tree")}):
            root = Path(env.get("AGENTM_HOME") or f"{env['HOME']}/.local/share/agentm/current")
            (root / "bin").mkdir(parents=True)
            (root / "bin" / "agentmd").write_text('#!/bin/sh\necho "$0 $*"\n')
            (root / "bin" / "agentmd").chmod(0o755)
            r = subprocess.run(["sh", "-c", command], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", **env})
            self.assertEqual(r.stdout, f"{root}/bin/agentmd hook session-start\n", r.stderr)

    # The plugin, the Antigravity plugin and the updater each write or read this
    # command, and none can import another. That the updater knows it is
    # test_agentm_update.py's: a release whose hooks it does not is refused.
    def test_antigravitys_copy_of_the_command_agrees(self) -> None:
        import emit_agy_hooks
        self.assertTrue(bcp.AGENTMD.startswith(f"agentmd={emit_agy_hooks.AGENTMD}; "), bcp.AGENTMD)



@unittest.skipIf(_BASH is None or os.name == "nt", "bash hooks")
class TestPlanBlockPrintsOnce(_Built):
    def test_the_context_hook_leaves_the_block_to_the_brief_in_its_own_plugin(self) -> None:
        cwd = self.root / "work"
        cwd.mkdir()
        run = lambda: go_hook.run(  # noqa: E731
            "harness-context", {"cwd": str(cwd)}, cwd=cwd,
            env=self.env(AGENTM_HOME=str(_REPO), MEMORY_ROOT=str(self.root / "m"), CLAUDE_PLUGIN_ROOT=str(self.plugin),
                         AGENTM_STATE_DIR=str(self.root / "s")))
        self.assertIn("plan block left to project-brief-session-start", run().stderr)
        (self.plugin / "hooks" / "hooks.json").unlink()
        self.assertNotIn("plan block left to", run().stderr)


@unittest.skipIf(os.name == "nt", "agy runs hooks with sh")
class TestAntigravity(_Built):
    def test_its_handlers_run_from_current_and_none_from_dot_claude(self) -> None:
        current = self.current()
        out = self.root / "agy"
        r = subprocess.run([sys.executable, str(_HERE / "emit_agy_hooks.py"), "--prefix", str(current / "claude" / "agentm"),
                            "--out", str(out), "--version", "1.2.3"], capture_output=True, text=True, env=self.env())
        self.assertEqual(r.returncode, 0, r.stderr)
        text = (out / "hooks.json").read_text()
        for name in ("session-start", "prompt-submit", "project-brief", "vault-worktree-guard", "verify-dispatch",
                     "post-tool-feedback"):
            self.assertIn(f'/.local/share/agentm/current}}/bin/agentmd\\" hook {name} --host antigravity', text)
        self.assertNotIn(".sh", text)  # every hook registered here is in agentmd
        self.assertNotIn(".claude/hooks", text)
        self.assertEqual(sorted(p.name for p in (out / "skills").iterdir()), ["console", "doctor", "memory"])


@unittest.skipIf(_CLAUDE is None or os.name == "nt", "claude is not on PATH")
class TestClaudeLoadsIt(_Built):
    """The real `claude`, in a scratch HOME and config dir."""

    def claude(self, *argv: str) -> str:
        r = subprocess.run([_CLAUDE, "plugin", *argv], capture_output=True, text=True, env=self.env(),
                           cwd=self.root, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_validates_installs_and_reads_through_current(self) -> None:
        self.assertIn("Validation passed", self.claude("validate", str(self.out)))
        provides = self.claude("validate", str(self.plugin))
        for name in _IN_AGENTMD:
            self.assertEqual(provides.count(f"$agentmd\\\" hook {name}"), 3 if name == "read-only-sessions" else 1, name)
        for part in ("agentm:console", "agentm:doctor", "agentm:memory"):
            self.assertIn(part, provides)
        self.assertNotIn("adapt-evaluator", provides)

        # The module's own tests, by Claude Code's kit. They ship with nothing.
        tried = self.root / "tried"
        shutil.copytree(self.plugin, tried)
        shutil.copy2(_REPO / "harness" / "watch" / "wake.test.ts", tried / "hooks")
        self.claude("test", str(tried))

        current = self.current()
        self.claude("marketplace", "add", str(current / "claude"))
        self.claude("install", "agentm@agentm")
        row = next(p for p in json.loads(self.claude("list", "--json")) if p["id"] == "agentm@agentm")
        self.assertEqual((row["enabled"], row["version"]), (True, "1.2.3"))
        self.assertEqual(row["readFromFolder"], str(current / "claude" / "agentm"))
        details = self.claude("details", "agentm@agentm")
        for line in ("Skills (3)", "Agents (0)", "Hooks (7)"):
            self.assertIn(line, details)


if __name__ == "__main__":
    unittest.main()
