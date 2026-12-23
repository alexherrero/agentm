#!/usr/bin/env python3
"""test_verify_template.py — the Go example in `templates/verify.sh` works once un-commented.

The hook passes the edited file's absolute path, from whatever folder the session
is in. The line used to build `./<absolute folder>/...`, which names no package, so
every Go edit failed (vault task 244).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "verify.sh"


@unittest.skipIf(os.name == "nt" or shutil.which("go") is None, "needs bash and go")
class TheGoExample(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        text = TEMPLATE.read_text(encoding="utf-8")
        block = re.search(r"(?m)^  # \*\.go\)\n(?:  #.*\n)+?  #   ;;\n", text).group(0)
        self.hook = self.root / "verify.sh"
        self.hook.write_text(text.replace(block, block.replace("  # ", "  ")), encoding="utf-8")
        self.package = self.root / "a module" / "inner"
        self.package.mkdir(parents=True)
        (self.root / "a module" / "go.mod").write_text("module example\n\ngo 1.21\n", encoding="utf-8")

    def vet(self, body):
        f = self.package / "x.go"
        f.write_text(f'package inner\n\nimport "fmt"\n\nfunc X() {{ {body} }}\n', encoding="utf-8")
        return subprocess.run(["bash", str(self.hook), str(f)], cwd=self.root, capture_output=True, text=True, check=False)

    def test_a_clean_file_passes_and_a_faulty_one_is_reported(self):
        clean = self.vet('fmt.Println("x")')
        self.assertEqual((clean.returncode, clean.stdout), (0, ""), clean.stderr)
        faulty = self.vet('fmt.Printf("%d", "x")')
        self.assertEqual(faulty.returncode, 1)
        self.assertIn("Printf", faulty.stdout)


if __name__ == "__main__":
    unittest.main()
