#!/usr/bin/env python3
"""The event watcher's parts that Go's own tests can't see: its words, against the
plain-English check that memory cards are held to, and its place in the release.

The lines and session names are the ones Go's tests hold the watcher to
(daemon/internal/eventwatch/testdata).

Run: python3 scripts/test_agentmwatch.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

import yaml

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "harness" / "skills" / "memory" / "scripts"))

import plain_check  # noqa: E402

_DATA = _REPO / "daemon" / "internal" / "eventwatch" / "testdata"


class TestPlainEnglish(unittest.TestCase):
    def test_every_kind_of_log_line_is_plain(self) -> None:
        lines = [line for f in ("log-lines.txt", "log-lines-both-apps.txt")
                 for line in (_DATA / f).read_text(encoding="utf-8").splitlines()]
        self.assertGreater(len(lines), 13)
        for line in lines:
            # Sentence by sentence: the check reads only the first of a text.
            for sentence in line.replace(". ", ".\n").splitlines():
                self.assertEqual(plain_check.check("", sentence), [], line)

    def test_every_session_name_is_plain(self) -> None:
        names = [c["name"] for c in yaml.safe_load((_DATA / "cases.yaml").read_text(encoding="utf-8"))["cases"]]
        self.assertEqual(len(names), 11)
        for name in names:
            self.assertEqual(plain_check.check(name, ""), [], name)

    def test_the_check_does_flag_jargon(self) -> None:
        self.assertTrue(plain_check.check("", "Ran eventwatch.Check() on PR_kwDO1234 per task 123."))


@unittest.skipIf(os.name == "nt", "the release is built on a POSIX shell")
class TestTheReleaseHoldsIt(unittest.TestCase):
    def test_every_archive_has_the_three_programs(self) -> None:
        """With a `go` that only makes the file it was asked for: the real builds are
        the release's own, and the daemon workflow's on each system."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            go = tmp / "bin" / "go"
            go.parent.mkdir()
            go.write_text('#!/bin/sh\nfor a; do [ "$was" = -o ] && out=$a; was=$a; done\n'
                          'echo "$a for $GOOS/$GOARCH" >"$out"; chmod +x "$out"\n', encoding="utf-8")
            go.chmod(0o755)
            env = {**os.environ, "PATH": f"{go.parent}{os.pathsep}{os.environ['PATH']}"}
            r = subprocess.run(["bash", str(_REPO / "scripts" / "build-daemon-release.sh"), "--version", "9.9.9", "--out", str(tmp / "out")],
                               capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            held = {}
            for a in (tmp / "out").glob("agentm-*"):
                if a.suffix == ".zip":
                    with zipfile.ZipFile(a) as z:
                        held[a.name] = {n: z.read(n).decode() for n in z.namelist() if not n.endswith("/")}
                else:
                    with tarfile.open(a) as t:
                        held[a.name] = {m.name: t.extractfile(m).read().decode() for m in t.getmembers() if m.isfile()}
        want = {}
        for target in ("darwin/arm64", "darwin/amd64", "linux/amd64", "linux/arm64", "windows/amd64"):
            top = "agentm-9.9.9-" + target.replace("/", "-")
            ext = ".exe" if "windows" in target else ""
            want[top + (".zip" if ext else ".tar.gz")] = {
                f"{top}/{b}{ext}": f"./cmd/{b} for {target}\n" for b in ("agentmd", "agentmdream", "agentmwatch")}
        self.assertEqual(held, want)


if __name__ == "__main__":
    unittest.main()
