#!/usr/bin/env python3
"""Leaked tool-call markup is refused at every Python write door (task 208 B4).

The daemon's door has the same check in Go; the last test holds the two sets of
patterns together."""
from __future__ import annotations

import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_SCRIPTS = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import capture as cap  # noqa: E402
import filing_engine  # noqa: E402
import markup_gate  # noqa: E402

_NOW = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)
# The summary as it reached the vault on 2026-11-27, shortened.
LEAK = 'Skills are the mechanism.</summary> <parameter name="why">An older belief was wrong.'


class TheMarkupGate(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.vault = Path(self._tmp.name)

    def files(self) -> list:
        return sorted(p for p in self.vault.rglob("*") if p.is_file())

    def test_the_leak_is_refused_in_a_field_and_the_field_is_named(self) -> None:
        with self.assertRaisesRegex(markup_gate.RefusedMarkup, "^summary "):
            markup_gate.check("clean", summary=LEAK)
        with self.assertRaisesRegex(markup_gate.RefusedMarkup, "^tags "):
            markup_gate.check("clean", tags=["ok", "x</tags> <parameter"])

    def test_notes_about_markup_and_plain_html_still_land(self) -> None:
        for body in ("Ordinary <div>HTML</div> and <body>x</body> stay valid.",
                     'Inline `</summary> <parameter name="why">` is a quotation.',
                     '```xml\n</summary> <parameter name="why">\n```\nReal prose.',
                     "A parameter name= in prose, and <invoke> in a sentence."):
            markup_gate.check(body, title="A note about tool calls", why="it came up")

    def test_the_filing_engine_refuses_it(self) -> None:
        for title, body in (("Clean", LEAK), (LEAK, "clean body")):
            with self.assertRaises(markup_gate.RefusedMarkup):
                filing_engine.decide(self.vault, title=title, body=body, slug="x")
        self.assertEqual(self.files(), [])

    def test_the_capture_door_refuses_it_in_every_lane(self) -> None:
        for kind, content, extra in (("capture", LEAK, {}), ("idea", LEAK, {}),
                                     ("capture", "clean", {"why": LEAK}),
                                     ("capture", "clean", {"instructions": LEAK}),
                                     ("capture", LEAK, {"source_url": "https://example.com/a"})):
            got = cap.capture(self.vault, content, kind=kind, now=_NOW, **extra)
            self.assertFalse(got.success, (kind, extra))
            self.assertIn("leaked tool-call", got.error)
        self.assertEqual(self.files(), [])

    def test_the_patterns_are_the_daemons(self) -> None:
        go = (_HERE.parent / "daemon" / "internal" / "capture" / "capture.go").read_text(encoding="utf-8")

        def literal(name: str) -> str:
            m = re.search(rf'{name}\s*=\s*regexp\.MustCompile\((?:`([^`]+)`|"((?:[^"\\]|\\.)+)")\)', go)
            self.assertIsNotNone(m, name)
            return m.group(1) if m.group(1) is not None else m.group(2).replace("\\\\", "\\").replace("\\n", "\n")

        for name, ours in (("toolCallShortRe", markup_gate.SHORT), ("toolCallBodyRe", markup_gate.BODY),
                           ("fencedCodeRe", markup_gate.FENCED), ("inlineCodeRe", markup_gate.INLINE)):
            self.assertEqual(literal(name).replace("\n", "\\n"), ours.replace("\n", "\\n"), name)


if __name__ == "__main__":
    unittest.main()
