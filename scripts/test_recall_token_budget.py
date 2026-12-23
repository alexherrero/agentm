#!/usr/bin/env python3
"""Tests for the per-recall token budget (#46 Part A task 3).

RECALL_TOKEN_BUDGET on `agentmd hook session-start`: over it, whole entries are
left out by priority and named, never silently; 0 is no budget. The prompt hook's
fit is held by TestThePointersThatFitTheTokenBudget in daemon/internal/recallhook.
`recall._estimate_tokens` sizes the tier for `check-always-load-budget.py`.

Run: python3 scripts/test_recall_token_budget.py
"""
from __future__ import annotations

import io
import os
import sys
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
_RECALL_SCRIPTS = _REPO / "harness" / "skills" / "memory" / "scripts"
if str(_RECALL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_RECALL_SCRIPTS))

sys.path.insert(0, str(_HERE))

import go_hook  # noqa: E402
import recall  # noqa: E402


def _write_always_load_entry(
    vault: Path,
    slug: str,
    body: str,
    *,
    kind: str = "feedback",
    tags: str = "[test]",
    status: str = "",
) -> Path:
    """Write a minimal always-load entry to <vault>/personal/_always-load/<slug>.md."""
    al_dir = vault / "memory" / "_always-load"
    al_dir.mkdir(parents=True, exist_ok=True)
    fm_lines = [
        "---",
        f"name: {slug}",
        f"description: test entry {slug}",
        "metadata:",
        f"  kind: {kind}",
        f"  tags: {tags}",
    ]
    if status:
        fm_lines.append(f"status: {status}")
    fm_lines.append("---")
    content = "\n".join(fm_lines) + "\n\n" + body
    path = al_dir / f"{slug}.md"
    path.write_text(content, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Unit tests for _estimate_tokens
# ---------------------------------------------------------------------------

class TestEstimateTokens(unittest.TestCase):
    def test_empty_string(self):
        self.assertEqual(recall._estimate_tokens(""), 1)  # max(1, 0//4)

    def test_short_string(self):
        # 40 chars → 10 tokens
        self.assertEqual(recall._estimate_tokens("a" * 40), 10)

    def test_long_string(self):
        # 4000 chars → 1000 tokens
        self.assertEqual(recall._estimate_tokens("x" * 4000), 1000)

    def test_minimum_one(self):
        # Even a 3-char string returns at least 1
        self.assertGreaterEqual(recall._estimate_tokens("abc"), 1)


# ---------------------------------------------------------------------------
# Integration tests for `agentmd hook session-start` with RECALL_TOKEN_BUDGET
# ---------------------------------------------------------------------------

class TestSessionStartTokenBudget(unittest.TestCase):
    def _make_vault(self, tmp_path: Path, n: int, body_size: int = 400) -> Path:
        vault = tmp_path
        for i in range(n):
            _write_always_load_entry(
                vault,
                f"entry-{i:02d}",
                "z" * body_size,
            )
        return vault

    def test_no_truncation_marker_when_under_budget(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            vault = self._make_vault(Path(d), n=3, body_size=100)
            stdout = io.StringIO()
            stderr = io.StringIO()
            go_hook.session_start(
                vault=vault,
                token_budget=10_000,
                stdout=stdout,
                stderr=stderr,
            )
            out = stdout.getvalue()
            self.assertNotIn("recall truncated", out)
            # All 3 entries appear.
            for i in range(3):
                self.assertIn(f"entry-{i:02d}", out)

    def test_truncation_marker_visible_when_over_budget(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            # 5 entries × 400 chars each → ~100 tokens each. Budget = 150 → fits ~1.
            vault = self._make_vault(Path(d), n=5, body_size=400)
            stdout = io.StringIO()
            stderr = io.StringIO()
            go_hook.session_start(
                vault=vault,
                token_budget=150,
                stdout=stdout,
                stderr=stderr,
            )
            out = stdout.getvalue()
            self.assertIn("recall truncated", out)
            self.assertIn("> [!NOTE]", out)
            self.assertIn("token budget", out)

    def test_truncation_marker_includes_count(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            # 4 entries × 400 chars → ~100 tokens each. Budget = 120 → fits 1 entry.
            vault = self._make_vault(Path(d), n=4, body_size=400)
            stdout = io.StringIO()
            stderr = io.StringIO()
            go_hook.session_start(
                vault=vault,
                token_budget=120,
                stdout=stdout,
                stderr=stderr,
            )
            out = stdout.getvalue()
            # The marker should mention how many were omitted.
            self.assertIn("entries omitted", out)

    def test_budget_zero_means_unlimited_no_marker(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            vault = self._make_vault(Path(d), n=5, body_size=400)
            stdout = io.StringIO()
            stderr = io.StringIO()
            go_hook.session_start(
                vault=vault,
                token_budget=0,
                stdout=stdout,
                stderr=stderr,
            )
            out = stdout.getvalue()
            self.assertNotIn("recall truncated", out)
            for i in range(5):
                self.assertIn(f"entry-{i:02d}", out)

    def test_stderr_transparency_mentions_token_omit(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            vault = self._make_vault(Path(d), n=3, body_size=400)
            stdout = io.StringIO()
            stderr = io.StringIO()
            go_hook.session_start(
                vault=vault,
                token_budget=110,  # fits ~1 entry; 2 omitted
                stdout=stdout,
                stderr=stderr,
            )
            err = stderr.getvalue()
            self.assertIn("token budget", err)


# Every test here gets its own engine state directory. A served recall records
# its hits in `.heat.json` and `.lifecycle.json`, which have lived there since
# the memory-root trims (agentm-vault plan 05), so a hand run wrote fixture
# hits into the machine's own sidecars.
import os.path as _osp  # noqa: E402
import sys as _sys  # noqa: E402

if _osp.dirname(_osp.abspath(__file__)) not in _sys.path:
    _sys.path.insert(0, _osp.dirname(_osp.abspath(__file__)))
from engine_state_isolation import isolate_module  # noqa: E402

isolate_module(globals())


if __name__ == "__main__":
    unittest.main()
