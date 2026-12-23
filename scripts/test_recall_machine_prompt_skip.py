#!/usr/bin/env python3
"""The traffic reader can tell a skipped prompt from a recall that found nothing.

The prompt hook runs no search for a prompt nobody typed (a background-task
notice, a system reminder, a slash-command envelope) and says so on its closing
line. `scripts/health/recall_traffic.py` parses that line. Which prompts are
skipped is held by TestOnlyAPromptThatOpensWithAMarkerIsAMachines in
daemon/internal/recallhook, where the rule lives.

Run: python3 scripts/test_recall_machine_prompt_skip.py
"""
from __future__ import annotations

import io
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
sys.path.insert(0, str(_REPO / "scripts" / "health"))
sys.path.insert(0, str(_HERE))

import go_hook  # noqa: E402
import recall_traffic as rt  # noqa: E402


def _write(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"---\nname: {path.stem}\nkind: fix\ntags: []\n---\n\n{body}\n",
        encoding="utf-8",
    )
    return path


class TheTrafficReaderCanTellASkipFromAnEmptyRecall(unittest.TestCase):
    """The hook still fires and still writes an attachment on a skip. Without a
    field for it, `recall_traffic.py` would file those as ordinary injections
    that loaded nothing — the exact "found nothing" versus "never searched"
    conflation the module exists to keep visible."""

    _SKIP_LINE = (
        "[memory-recall-prompt-submit] skipped: <task-notification> prompt is "
        "machine-generated, not an information need — no recall run"
    )
    _LOADED_LINE = (
        "[memory-recall-prompt-submit] Loaded 3 relevant entries: alpha, beta, "
        "gamma (engine: daemon, 68ms, scope=memory-root, terms: 'a b')"
    )

    def test_a_skip_line_parses_as_skipped_and_names_its_marker(self):
        got = rt.parse_stderr(self._SKIP_LINE)
        self.assertEqual(got.get("skipped"), "<task-notification>")
        self.assertNotIn("loaded", got)

    def test_a_real_recall_is_not_marked_skipped(self):
        got = rt.parse_stderr(self._LOADED_LINE)
        self.assertNotIn("skipped", got)
        self.assertEqual(got["loaded"], 3)

    def test_the_reader_matches_the_line_the_hook_actually_writes(self):
        """Not a hand-copied string: the line is produced by running the hook,
        so a reworded skip message fails here instead of silently unparsing
        every future row."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        vault = Path(tmp.name) / "Vault" / "agent"
        _write(vault / "memory" / "zorbulax.md", "The zorbulax subsystem.")
        err = io.StringIO()
        go_hook.prompt_submit(
            vault=vault,
            prompt="<task-notification>pass: 15</task-notification>",
            stdout=io.StringIO(),
            stderr=err,
        )
        self.assertEqual(
            rt.parse_stderr(err.getvalue()).get("skipped"), "<task-notification>"
        )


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
    unittest.main(verbosity=2)
