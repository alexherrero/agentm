#!/usr/bin/env python3
"""The parts of agy_install_test.py that need no agy and no release.

agy_install_test.py runs in CI against a real `agy` and a built release (the
`antigravity` job in clone-free.yml). Its own check, that each hook command's
release script exists, reads the plugin `emit_agy_hooks.py` writes. These tests
hold that reading to the real generator's output, so a change to how a handler
is written cannot leave a hook's script unchecked without failing here. They
also check that each `--break` kind does the damage it names.

Skipped on Windows: the generator writes `sh -c` lines, and the PowerShell
installer builds no Antigravity plugin.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_HOOKS = _HERE.parent / "harness" / "hooks"
sys.path.insert(0, str(_HERE))

import agy_install_test as t  # noqa: E402
import emit_agy_hooks as emit  # noqa: E402


@unittest.skipIf(os.name == "nt", "the generator writes `sh -c` lines; no Antigravity plugin on Windows")
class HookScriptsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="agentm-agy-install-test-"))
        self.home = self.root / "home"
        prefix = self.home / ".local" / "share" / "agentm" / "current" / "claude" / "agentm"
        shutil.copytree(_HOOKS, prefix / "hooks", symlinks=True)
        self.plugin = self.root / "plugin"
        self.assertEqual(emit.emit(prefix, self.plugin, "9.9.9"), 0)
        self.hooks = json.loads((self.plugin / "hooks.json").read_text(encoding="utf-8"))

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_every_hook_names_its_own_release_script(self) -> None:
        self.assertTrue(self.hooks)
        for name, spec in self.hooks.items():
            scripts = t.hook_scripts({name: spec}, self.home)
            self.assertTrue(scripts, f"{name}: no script found in {spec}")
            self.assertIn(Path(f"hooks/{name}/{name}.sh"), [s.relative_to(s.parents[2]) for s in scripts])
            for s in scripts:
                self.assertTrue(s.is_file(), s)

    def test_matcher_groups_are_read_too(self) -> None:
        grouped = {n: s for n, s in self.hooks.items() if "PreToolUse" in s or "PostToolUse" in s}
        self.assertTrue(grouped, "no tool-event hook to read; the test proves nothing")
        for name, spec in grouped.items():
            self.assertTrue(t.hook_scripts({name: spec}, self.home), name)

    def test_hooks_json_break_leaves_it_unreadable(self) -> None:
        t.damage(self.plugin, self.home, "hooks-json")
        with self.assertRaises(ValueError):
            json.loads((self.plugin / "hooks.json").read_text(encoding="utf-8"))

    def test_hook_script_break_removes_a_script_a_hook_runs(self) -> None:
        first = t.hook_scripts(self.hooks, self.home)[0]
        t.damage(self.plugin, self.home, "hook-script")
        self.assertFalse(first.exists())

    def test_every_break_kind_is_handled(self) -> None:
        for kind in t.BREAKS:
            shutil.rmtree(self.plugin)
            prefix = self.home / ".local" / "share" / "agentm" / "current" / "claude" / "agentm"
            shutil.rmtree(prefix / "hooks")
            shutil.copytree(_HOOKS, prefix / "hooks", symlinks=True)
            emit.emit(prefix, self.plugin, "9.9.9")
            t.damage(self.plugin, self.home, kind)
        with self.assertRaises(ValueError):
            t.damage(self.plugin, self.home, "no-such-kind")


if __name__ == "__main__":
    unittest.main()
