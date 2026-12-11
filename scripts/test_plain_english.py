#!/usr/bin/env python3
"""The one definition of plain English for memory cards, as the Python writers
read it (harness/skills/memory/scripts/plain_english.py)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parent.parent
_SKILL_SCRIPTS = _REPO / "harness" / "skills" / "memory" / "scripts"
if str(_SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SKILL_SCRIPTS))

import plain_english  # noqa: E402


class PlainEnglishTests(unittest.TestCase):
    def test_it_reads_the_definition_beside_the_scripts(self) -> None:
        self.assertEqual(plain_english.PATH, _REPO / "harness" / "skills" / "memory" / "plain-english.md")
        got = plain_english.text()
        for want in ("Plain English, for every word written into a memory card",
                     "The title says what is true or what to do",
                     "Examples, before and after:"):
            self.assertIn(want, got)
        self.assertEqual(got, got.strip())

    def test_a_section_names_what_it_covers_and_carries_the_text(self) -> None:
        got = plain_english.section("every title")
        self.assertTrue(got.startswith("Write every title in plain English, as this says:"))
        self.assertIn(plain_english.text(), got)

    def test_a_missing_definition_raises_rather_than_going_quiet(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(plain_english, "PATH", Path(d) / "plain-english.md"):
                with self.assertRaises(FileNotFoundError):
                    plain_english.text()


if __name__ == "__main__":
    unittest.main()
