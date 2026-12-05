#!/usr/bin/env python3
"""check-no-clone-path fails on a shipped file that names a development clone.

Task 211: everything runs from installed releases, so a shipped file that names
a clone is a fallback waiting to pick up a working copy. Each case plants one
file in a scratch tree and runs the real gate against it with `--root`.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
_GATE = _REPO / "scripts" / "check-no-clone-path.py"

# One line per form the gate exists to catch. Built from pieces so this file,
# which is not scanned, still reads plainly.
_AG = "Antigravity"
FORMS = [
    f'CLONE = Path.home() / "{_AG}/agentm"',
    f'root = Path.home() / "{_AG}" / "crickets"',
    "plugins = '~/.local/share/" + "crickets" + "-live/dist'",
    'cfg.get("' + "source" + '_clones")',
    'cfg["' + "installer" + '_source"]',
    'sibling = repo / "..' + '/crickets"',
    'sibling = here.parent / "' + 'agentm"',
]


def _gate(root: Path, *extra: str) -> "subprocess.CompletedProcess[str]":
    return subprocess.run([sys.executable, str(_GATE), "--root", str(root), *extra],
                          capture_output=True, text=True, timeout=60)


def _plant(root: Path, rel: str, line: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"# a shipped file\n{line}\n", encoding="utf-8")


class AShippedFileNamingACloneFails(unittest.TestCase):

    def test_each_form_fails_where_it_ships(self):
        for rel in ("scripts/harness_memory.py", "harness/hooks/lib/locate_agentm.py",
                    "lib/install/python/install_state.py", "install.sh", "daemon/internal/config/config.go"):
            for line in FORMS:
                with self.subTest(rel=rel, line=line), tempfile.TemporaryDirectory() as td:
                    _plant(Path(td), rel, line)
                    r = _gate(Path(td))
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertIn(f"{rel}:2:", r.stdout)

    def test_the_marker_allows_a_line_whose_subject_is_a_clone(self):
        with tempfile.TemporaryDirectory() as td:
            _plant(Path(td), "scripts/harness_memory.py",
                   FORMS[3] + "  # clone-path-ok: deletes the retired record")
            r = _gate(Path(td))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            inv = _gate(Path(td), "--inventory")
            self.assertIn("(allowed)", inv.stdout)

    def test_development_material_is_not_scanned(self):
        with tempfile.TemporaryDirectory() as td:
            for rel in ("scripts/test_harness_memory.py", "wiki/Home.md", "CHANGELOG.md",
                        "daemon/internal/config/config_test.go", "daemon/README.md"):
                _plant(Path(td), rel, FORMS[0])
            r = _gate(Path(td))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_an_unrelated_antigravity_path_is_not_a_clone(self):
        with tempfile.TemporaryDirectory() as td:
            _plant(Path(td), "scripts/harness_memory.py",
                   f'skills = Path.home() / ".gemini" / "{_AG.lower()}" / "skills"')
            self.assertEqual(_gate(Path(td)).returncode, 0)

    def test_this_repo_is_clean(self):
        r = _gate(_REPO)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
