#!/usr/bin/env python3
"""The always-load tier as it reaches a session: the block strip and the ceiling.

Two changes, one subject (agentm-vault plan 12 task 2).

**The strip.** The filing contract is 22 KB and three fifths of it is a fenced
`storage-rules` block the Go daemon parses out of the file at runtime. Injecting
it spends eleven kilobytes of every session's first prompt on a machine surface
no reader reads. The loader strips it the way it strips frontmatter.

**The ceiling.** 40,000 tokens, the operator's number. The battery gate holds the
*packaged* set to it; the live tier gets a visible line instead, because the
files there are the operator's own and the ceiling is against creep rather than
against them. The line comes from the brief hook and not the loader, for the
reason the design names outright: the loader's output is large and the host
collapses it unread, so a warning printed there is a warning nobody sees.
"""
from __future__ import annotations

import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "scripts"))
sys.path.insert(0, str(_REPO / "harness" / "skills" / "memory" / "scripts"))

import go_hook  # noqa: E402
import recall  # noqa: E402
from engine_state_isolation import isolate_module  # noqa: E402


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, _REPO / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


alb = _load("_alb", "scripts/check-always-load-budget.py")


class TheMachineBlockIsStripped(unittest.TestCase):
    def test_a_storage_rules_fence_leaves_the_injection(self):
        body = ("Prose the reader wants.\n\n"
                "## The block\n\n"
                "```storage-rules\nclasses:\n  semantic: facts\n```\n\n"
                "More prose.\n")
        out = recall._strip_machine_blocks(body)
        self.assertNotIn("```storage-rules", out)
        self.assertNotIn("semantic: facts", out)
        self.assertIn("Prose the reader wants.", out)
        self.assertIn("More prose.", out)

    def test_the_absence_is_named_rather_than_silent(self):
        """A hole where two hundred lines were reads as a truncation bug. The
        line says the daemon reads the block from the file, which is true and
        is what a session needs to know."""
        out = recall._strip_machine_blocks("```storage-rules\nx: 1\n```\n")
        self.assertIn("storage-rules", out)
        self.assertIn("not injected", out)

    def test_the_heading_above_it_stays(self):
        out = recall._strip_machine_blocks("## The block\n\n```storage-rules\nx: 1\n```\n")
        self.assertIn("## The block", out)

    def test_an_ordinary_fence_is_left_alone(self):
        """Only a fence whose info string names a machine surface. A python
        example in a preferences file is prose the operator wrote."""
        body = "```python\nprint('hello')\n```\n"
        self.assertEqual(recall._strip_machine_blocks(body), body)
        body = "```\nplain\n```\n"
        self.assertEqual(recall._strip_machine_blocks(body), body)

    def test_an_unclosed_fence_is_left_alone(self):
        """A body with one is malformed, and guessing where it ended would cut
        prose out of the injection with nothing to get it back from."""
        body = "before\n```storage-rules\nx: 1\nno close\n"
        self.assertEqual(recall._strip_machine_blocks(body), body)

    def test_two_blocks_both_go(self):
        body = "a\n```storage-rules\n1\n```\nb\n```storage-rules\n2\n```\nc\n"
        out = recall._strip_machine_blocks(body)
        self.assertNotIn("```storage-rules", out)
        for kept in ("a", "b", "c"):
            self.assertIn(kept, out)

    def test_the_loader_injects_a_stripped_body(self):
        """End to end through `agentmd hook session-start`, because the strip existing is
        not the same claim as the loader calling it."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "standards").mkdir()
            (root / "standards" / "storage-rules.md").write_text(
                "---\nkind: reference\n---\nThe contract.\n\n"
                "```storage-rules\nclasses:\n  semantic: facts\n```\n",
                encoding="utf-8")
            buf = io.StringIO()
            go_hook.session_start(vault=root, stdout=buf, stderr=io.StringIO())
            out = buf.getvalue()
        self.assertIn("The contract.", out)
        self.assertNotIn("semantic: facts", out)


class TheCeiling(unittest.TestCase):
    def test_the_packaged_set_is_under_it(self):
        total, rows = alb.tier_tokens(alb.PACKAGED)
        self.assertTrue(rows, "the packaged tier resolved to no files")
        self.assertLessEqual(total, alb.CEILING_TOKENS)

    def test_the_gate_measures_the_injected_body_not_the_stored_file(self):
        """Counting the machine block would gate on bytes nobody is charged
        for, and would hide real creep behind a number that was already mostly
        fenced block."""
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "contract.md"
            filler = "machine line\n" * 2_000
            f.write_text(f"prose\n\n```storage-rules\n{filler}```\n", encoding="utf-8")
            counted, _ = alb.tier_tokens([f])
            raw = recall._estimate_tokens(f.read_text(encoding="utf-8"))
        self.assertLess(counted, raw // 10)

    def test_the_gate_self_test_passes(self):
        self.assertEqual(alb.self_test(out=io.StringIO()), 0)

    def test_an_oversized_packaged_set_fails(self):
        with tempfile.TemporaryDirectory() as d:
            big = Path(d) / "huge.md"
            big.write_text("x " * (alb.CEILING_TOKENS * 3), encoding="utf-8")
            total, _ = alb.tier_tokens([big])
        self.assertGreater(total, alb.CEILING_TOKENS)


class TheVisibleLine(unittest.TestCase):
    """Which hook prints it is the design call: a large SessionStart output is
    collapsed unread, so the line comes from the small hook and not the loader."""

    def _brief(self, body: str) -> str:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "standards").mkdir()
            (root / "standards" / "rules.md").write_text(body, encoding="utf-8")
            out = io.StringIO()
            go_hook.project_brief(vault=root, stdout=out, stderr=io.StringIO())
        return out.getvalue()

    def test_the_brief_hook_says_so_when_the_live_tier_is_over(self):
        line = self._brief("x " * (alb.CEILING_TOKENS * 4))
        # The hook's own number is Go's; it is the gate's.
        self.assertIn(f"over the {alb.CEILING_TOKENS:,} ceiling", line)
        self.assertEqual(line.count("\n"), 1)

    def test_it_counts_the_tier_as_the_gate_does(self):
        body = "x " * (alb.CEILING_TOKENS * 4) + "\n\n```storage-rules\n" + "machine\n" * 9_000 + "```\n"
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "rules.md"
            f.write_text(body, encoding="utf-8")
            total, _ = alb.tier_tokens([f])
        self.assertIn(f"always-load tier is {total:,} tokens", self._brief(body))

    def test_it_is_silent_when_the_tier_is_under(self):
        self.assertEqual(self._brief("a rule\n"), "")

    def test_the_loader_does_not_print_it(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "standards").mkdir()
            (root / "standards" / "huge.md").write_text(
                "x " * (alb.CEILING_TOKENS * 4), encoding="utf-8")
            out = io.StringIO()  # both streams
            go_hook.session_start(vault=root, stdout=out, stderr=out)
        self.assertIn("huge", out.getvalue())
        self.assertNotIn(f"{alb.CEILING_TOKENS:,}", out.getvalue(),
                         "the loader prints the ceiling line; it is collapsed there")


isolate_module(globals())

if __name__ == "__main__":
    unittest.main()
