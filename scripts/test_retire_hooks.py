#!/usr/bin/env python3
"""Tests for scripts/retire_hooks.py: an install takes a retired hook's old copy
and settings entry out, and leaves the operator's own things alone.

Run: python3 scripts/test_retire_hooks.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "scripts"))
import retire_hooks as rh  # noqa: E402

_NAME = "memory-reflect-idle"


class TestRetireHooks(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.prefix = Path(self._tmp.name) / ".claude"
        (self.prefix / "hooks").mkdir(parents=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def old_copy(self) -> Path:
        d = self.prefix / "hooks" / _NAME
        d.mkdir()
        (d / "hook.md").write_text(f"---\nname: {_NAME}\n---\n")
        (d / f"{_NAME}.sh").write_text("exit 0\n")
        return d

    def settings(self, hooks: dict) -> Path:
        p = self.prefix / "settings.json"
        p.write_text(json.dumps({"model": "opus", "hooks": hooks}))
        return p

    def run_it(self) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(_REPO / "scripts" / "retire_hooks.py"), str(self.prefix)],
                              capture_output=True, text=True)

    def test_the_old_copy_and_its_entries_go(self) -> None:
        d = self.old_copy()
        p = self.settings({
            "SessionStart": [
                {"matcher": ".*", "hooks": [{"type": "command", "command": f"bash {d}/{_NAME}.sh"}]},
                {"matcher": ".*", "hooks": [
                    {"type": "command", "command": f"pwsh -NoProfile -File .claude/hooks/{_NAME}.ps1"},
                    {"type": "command", "command": "bash ~/.claude/hooks/mine/mine.sh"}]},
            ],
            "Stop": [{"hooks": [{"type": "command", "command": "say done"}]}],
        })
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(d.exists())
        data = json.loads(p.read_text())
        self.assertEqual(data["model"], "opus")
        commands = [h["command"] for gs in data["hooks"].values() for g in gs for h in g["hooks"]]
        self.assertEqual(commands, ["bash ~/.claude/hooks/mine/mine.sh", "say done"])
        self.assertIn("took 2 retired hook entries", r.stdout)

    def test_a_link_into_a_harness_tree_goes(self) -> None:
        target = Path(self._tmp.name) / "clone" / "harness" / "hooks" / _NAME
        target.mkdir(parents=True)
        link = self.prefix / "hooks" / _NAME
        link.symlink_to(target)
        self.run_it()
        self.assertFalse(os.path.lexists(link))
        self.assertTrue(target.is_dir())  # the link goes, never what it names

    def test_the_operators_folder_of_the_same_name_stays(self) -> None:
        d = self.prefix / "hooks" / _NAME
        d.mkdir()
        (d / "hook.md").write_text("---\nname: my-own-idle-hook\n---\n")
        self.run_it()
        self.assertTrue(d.is_dir())

    def test_nothing_to_do_changes_nothing(self) -> None:
        p = self.settings({"Stop": [{"hooks": [{"type": "command", "command": "say done"}]}]})
        before = p.read_bytes()
        r = self.run_it()
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertEqual(p.read_bytes(), before)

    def test_only_a_hook_command_matches(self) -> None:
        self.assertTrue(rh.runs_retired(f"bash /x/.claude/hooks/{_NAME}/{_NAME}.sh"))
        self.assertTrue(rh.runs_retired(f"pwsh -File C:\\u\\.claude\\hooks\\{_NAME}.ps1"))
        self.assertFalse(rh.runs_retired(f"echo {_NAME}"))
        self.assertFalse(rh.runs_retired("bash .claude/hooks/memory-reflect-stop.sh"))

    def test_bad_settings_never_fail_the_install(self) -> None:
        (self.prefix / "settings.json").write_text("{not json")
        r = self.run_it()
        self.assertEqual(r.returncode, 0)
        self.assertIn("WARN", r.stderr)


if __name__ == "__main__":
    unittest.main()
