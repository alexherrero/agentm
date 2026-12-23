#!/usr/bin/env python3
"""Tests for always-load priority ordering + truncation visibility (R0.8 / voice#0).

Pre-fix, `session_start` sorted `_always-load/*.md` alphabetically and
`_apply_token_budget` stopped at the FIRST entry that overflowed the budget,
dropping the entire alphabetical tail. On the operator's real corpus this
dropped 19 of 37 entries — including `pii-guardrails-public-repo` and
`vault-memory-overrides-default` — because three large "voice" style-guide
files sorted early and consumed the whole 20k-token budget before essential
guardrails further down the alphabet ever got a chance.

Covers:
  1. A large entry that would fill the budget doesn't crowd out smaller,
     higher-priority entries that alphabetically sort after it.
  2. `priority: low` entries sort last (opt-out demotion, used by the heavy
     voice files) and `priority: high` sort first.
  3. The stdout truncation NOTE names the omitted slugs explicitly.

Pure-Python (no bash subprocess, no vec index required).

Run: python3 scripts/test_always_load_priority.py
"""
from __future__ import annotations

import io
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
_RECALL_SCRIPTS = _REPO / "harness" / "skills" / "memory" / "scripts"
if str(_RECALL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_RECALL_SCRIPTS))

import recall  # noqa: E402


def _write_entry(vault: Path, slug: str, body: str, *, priority: str | None = None) -> Path:
    """Write a minimal always-load entry, optionally with `priority:` frontmatter."""
    al_dir = vault / "memory" / "_always-load"
    al_dir.mkdir(parents=True, exist_ok=True)
    fm_lines = ["---", f"name: {slug}", f"description: test entry {slug}"]
    if priority:
        fm_lines.append(f"priority: {priority}")
    fm_lines.append("---")
    content = "\n".join(fm_lines) + "\n\n" + body
    path = al_dir / f"{slug}.md"
    path.write_text(content, encoding="utf-8")
    return path


class TestAlwaysLoadPriorityOrdering(unittest.TestCase):

    def test_small_high_priority_entries_survive_a_large_early_entry(self) -> None:
        """Entry `a-large` sorts first alphabetically and alone would fill the
        budget; `b-small` and `c-small` are marked high-priority. Both small
        entries must still load — the exact voice#0 failure mode: pre-fix,
        `a-large` alone consumed the whole budget and `b-small`/`c-small`
        never got a chance because they sort AFTER it alphabetically."""
        with tempfile.TemporaryDirectory() as d:
            vault = Path(d)
            # ~200 tokens (800 chars) — big enough to fill most of a small budget.
            _write_entry(vault, "a-large", "x" * 800)
            _write_entry(vault, "b-small", "y" * 40, priority="high")
            _write_entry(vault, "c-small", "z" * 40, priority="high")

            stdout = io.StringIO()
            stderr = io.StringIO()
            # Budget fits b-small + c-small (~10 tokens each) comfortably but
            # NOT a-large (~200 tokens) — old code (alphabetical + break-at-
            # first-overflow) would drop everything once a-large overflowed.
            recall.session_start(
                vault=vault, token_budget=40, stdout=stdout, stderr=stderr,
            )
            out = stdout.getvalue()
            self.assertIn("### b-small", out)
            self.assertIn("### c-small", out)
            self.assertNotIn("### a-large", out)
            # Named in the truncation NOTE as omitted, not silently dropped.
            self.assertIn("a-large", out)

    def test_low_priority_entry_sorts_last_even_when_alphabetically_first(self) -> None:
        """A `priority: low` entry that sorts first alphabetically must not
        crowd out a normal-priority entry that sorts after it."""
        with tempfile.TemporaryDirectory() as d:
            vault = Path(d)
            _write_entry(vault, "a-heavy-voice-file", "x" * 800, priority="low")
            _write_entry(vault, "z-essential-guardrail", "y" * 40)

            stdout = io.StringIO()
            stderr = io.StringIO()
            recall.session_start(
                vault=vault, token_budget=40, stdout=stdout, stderr=stderr,
            )
            out = stdout.getvalue()
            self.assertIn("### z-essential-guardrail", out)
            self.assertNotIn("### a-heavy-voice-file", out)
            self.assertIn("a-heavy-voice-file", out)  # named in the NOTE

    def test_priority_rank_mapping(self) -> None:
        self.assertEqual(recall._always_load_priority_rank({"priority": "high"}), 0)
        self.assertEqual(recall._always_load_priority_rank({}), 1)
        self.assertEqual(recall._always_load_priority_rank({"priority": "unknown"}), 1)
        self.assertEqual(recall._always_load_priority_rank({"priority": "low"}), 2)

    def test_truncation_note_names_omitted_slugs(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            vault = Path(d)
            _write_entry(vault, "kept-entry", "y" * 40)
            _write_entry(vault, "dropped-entry", "x" * 800)

            stdout = io.StringIO()
            stderr = io.StringIO()
            recall.session_start(
                vault=vault, token_budget=40, stdout=stdout, stderr=stderr,
            )
            out = stdout.getvalue()
            self.assertIn("recall truncated", out)
            self.assertIn("dropped-entry", out)


class StandardsUnionTests(unittest.TestCase):
    """Filing-v2 part 2a: standards/ is the always-load surface, read in
    union with the legacy holding pen, generated MOCs skipped."""

    def test_standards_files_load_beside_legacy_entries(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vault = root / "agent"
            _write_entry(vault, "legacy-entry", "the legacy pen still loads")
            standards = root / "standards"
            standards.mkdir(parents=True)
            (standards / "storage-rules.md").write_text(
                "---\ntitle: Storage rules\n---\n\nthe contract prose loads\n",
                encoding="utf-8")
            stdout = io.StringIO()
            recall.session_start(vault=vault, stdout=stdout, stderr=io.StringIO())
            out = stdout.getvalue()
            self.assertIn("the contract prose loads", out)
            self.assertIn("the legacy pen still loads", out)

    def test_generated_mocs_are_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vault = root / "agent"
            vault.mkdir(parents=True)
            standards = root / "standards"
            standards.mkdir(parents=True)
            (standards / "moc-standards.md").write_text(
                "---\nkind: moc\n---\n\nnavigation links only\n", encoding="utf-8")
            (standards / "user-preferences.md").write_text(
                "---\ntitle: prefs\n---\n\na real standing rule\n", encoding="utf-8")
            stdout = io.StringIO()
            recall.session_start(vault=vault, stdout=stdout, stderr=io.StringIO())
            out = stdout.getvalue()
            self.assertIn("a real standing rule", out)
            self.assertNotIn("navigation links only", out)

    def test_duplicate_slug_injects_once_standards_wins(self) -> None:
        """A slug present on both surfaces (the normal transition while the
        pen is still the `--always-load` save target) must inject exactly
        once, and the standards copy is the one that loads."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vault = root / "agent"
            _write_entry(vault, "token-discipline", "STALE pen copy")
            standards = root / "standards"
            standards.mkdir(parents=True)
            (standards / "token-discipline.md").write_text(
                "---\ntitle: Token discipline\n---\n\nCURRENT standards copy\n",
                encoding="utf-8")
            stdout = io.StringIO()
            recall.session_start(vault=vault, stdout=stdout, stderr=io.StringIO())
            out = stdout.getvalue()
            self.assertIn("CURRENT standards copy", out)
            self.assertNotIn("STALE pen copy", out)
            self.assertEqual(out.count("### token-discipline"), 1)

    def test_flat_layout_probe_finds_standards_inside_the_vault(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vault = Path(td)  # flat: standards inside the memory root's parentless vault
            (vault / "standards").mkdir(parents=True)
            (vault / "standards" / "rules.md").write_text(
                "---\ntitle: r\n---\n\nflat-layout rule\n", encoding="utf-8")
            stdout = io.StringIO()
            recall.session_start(vault=vault, stdout=stdout, stderr=io.StringIO())
            self.assertIn("flat-layout rule", stdout.getvalue())


# A hand run has no runner to move live state aside, so without this the tests
# here appended fixture rows to the machine's own hook-delivery log.
import os.path as _osp  # noqa: E402
import sys as _sys  # noqa: E402

if _osp.dirname(_osp.abspath(__file__)) not in _sys.path:
    _sys.path.insert(0, _osp.dirname(_osp.abspath(__file__)))
from engine_state_isolation import isolate_module  # noqa: E402

isolate_module(globals())


if __name__ == "__main__":
    unittest.main()
