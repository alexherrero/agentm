"""The committed hook goldens are whole: every case has its inputs and what the
hook answered, every hook has a skip path, and nothing names this machine.
Whether a golden still matches the Python hook is `capture_hook_goldens.py
--check`, which runs all ten hooks and is not a unit test.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import capture_hook_goldens as cap

HOOKS = sorted(p.name for p in cap.GOLDENS.iterdir() if p.is_dir() and not p.name.startswith("_"))


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


class TheCommittedGoldens(unittest.TestCase):
    def test_all_ten_hooks_are_here(self) -> None:
        self.assertEqual(len(HOOKS), 10, HOOKS)

    def test_every_case_is_whole(self) -> None:
        for hook in HOOKS:
            for case in (cap.GOLDENS / hook).iterdir():
                with self.subTest(case=f"{hook}/{case.name}"):
                    for name in ("env", "stdout", "stderr"):
                        self.assertTrue((case / name).is_file(), name)
                    self.assertRegex(read(case / "exit"), r"\A\d+\n\Z")
                    self.assertIn(json.loads(read(case / "case.json"))["host"], ("claude", "antigravity"))
                    payloads = [n for n in ("payload.json", "payload.txt") if (case / n).is_file()]
                    self.assertEqual(len(payloads), 1)

    def test_every_hook_has_a_skip_and_something_it_said_or_wrote(self) -> None:
        for hook in HOOKS:
            quiet = spoke = 0
            for case in (cap.GOLDENS / hook).iterdir():
                said = read(case / "stdout").strip() not in ("", "{}")
                acted = said or (case / "after").is_dir() or read(case / "exit") == "2\n"
                quiet += not acted
                spoke += acted
            self.assertGreaterEqual(quiet, 1, hook)
            self.assertGreaterEqual(spoke, 1, hook)
            self.assertGreaterEqual(quiet + spoke, 3, hook)

    def test_nothing_names_this_machine(self) -> None:
        # A capture that missed a scrub leaves a home folder or a scratch path behind.
        leak = re.compile(r"/(Users|home/[a-z]+|var/folders)/|hg\.[a-z0-9_]{8}")
        for p in cap.GOLDENS.rglob("*"):
            if p.is_file():
                self.assertIsNone(leak.search(read(p).replace("{{ROOT}}/home", "")), p)


@unittest.skipUnless(os.name == "posix", "the capture script is POSIX only")
class AHookThatIsGo(unittest.TestCase):
    def test_a_script_that_is_gone_is_left_alone(self) -> None:
        self.assert_left_alone(None)

    def test_a_script_that_calls_the_go_hook_is_left_alone(self) -> None:
        for line in ("exec agentmd hook x", 'exec "$AGENTMD" hook x', '"${AGENTMD}" hook x', "agentmd.exe hook x"):
            with self.subTest(line=line):
                self.assert_left_alone(f"#!/usr/bin/env bash\n{line}\n")

    def test_every_hook_with_a_script_today_is_the_python_side(self) -> None:
        for script in cap.HOOKS.glob("*/*.sh"):
            if script.stem == script.parent.name:
                self.assertTrue(cap.is_python(script.stem), script)

    def assert_left_alone(self, script: "str | None") -> None:
        said = io.StringIO()
        with tempfile.TemporaryDirectory() as hooks, \
                mock.patch.object(cap, "HOOKS", Path(hooks)), \
                mock.patch.object(cap, "make_tools"), \
                mock.patch.object(cap, "capture") as capture, \
                contextlib.redirect_stdout(said):
            if script is not None:
                folder = Path(hooks) / HOOKS[0]
                folder.mkdir()
                (folder / f"{HOOKS[0]}.sh").write_text(script, encoding="utf-8")
            rc = cap.main(["--only", HOOKS[0]])
        self.assertEqual(rc, 0)
        self.assertIn("its Python side is gone", said.getvalue())
        capture.assert_not_called()


class TheSpelling(unittest.TestCase):
    def test_a_dot_name_survives_the_round_trip(self) -> None:
        for rel in ("proj/.harness/active-plan", "home/.claude/.agentm-config.json", "vault/a.md"):
            self.assertEqual(cap.undot(cap.dot(rel)), rel)
            self.assertNotIn("/.", cap.dot(rel))


if __name__ == "__main__":
    unittest.main()
