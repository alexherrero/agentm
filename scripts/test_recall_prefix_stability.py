#!/usr/bin/env python3
"""Regression GUARD for recall prefix-stability + floor-dedup (#46 Part A tasks 1-2).

Context — this is a GUARD, not a fail-first bugfix test. The /bugfix Analyze step
(2026-06-13) found the cache-poison signature described in #46 Part A is NOT live:
the recall engine already emits a prefix-stable SessionStart block and already
dedups the always-load floor out of UserPromptSubmit, so tasks 1-2 prescribe no
code change. These tests therefore PASS against current code. Their value is
forward-looking: they fail if a future edit REINTRODUCES the per-turn mutation
that would bust the Anthropic prompt cache — a timestamp/counter in the
SessionStart output, a non-deterministic entry order, or dropping the floor-dedup.

The properties pinned (all proven to be mutation-detectable — see the file's
companion mutation notes in the bugfix PLAN.md):

  Task 1 — prefix-stable SessionStart emission:
    * Two consecutive `agentmd hook session-start` runs against the same vault are
      byte-identical (no per-turn-varying token at a fixed early position).
    * Entries are emitted in deterministic sorted() order, not raw glob order
      (stable across process restarts / filesystems, where glob order is not).

  Task 2 — no floor re-emission at UserPromptSubmit:
    * query() excludes always-load paths passed in dedup_paths — proven by the
      paired with/without assertion (the entry IS a grep candidate; dedup is
      what removes it, not a no-match).
    * `agentmd hook prompt-submit` never re-emits an always-load slug, even when
      the prompt text matches that entry's body.

Task 1 runs the binary (go_hook.py), a process per run, as a host does. That the
output does not change with the day is TestTheOutputDoesNotFollowTheClock in
daemon/internal/recallhook, which can set the clock. Task 2 runs the binary for
the hook and calls recall.py's `query`, which `/memory search` still uses.

Run: python3 scripts/test_recall_prefix_stability.py
"""
from __future__ import annotations

import io
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
_RECALL_SCRIPTS = _REPO / "harness" / "skills" / "memory" / "scripts"
if str(_RECALL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_RECALL_SCRIPTS))

sys.path.insert(0, str(_HERE))

import go_hook  # noqa: E402 — after sys.path injection
import recall  # noqa: E402 — after sys.path injection
from engine_state_isolation import isolate_module  # noqa: E402


# Distinctive body token (len >= _MIN_TOKEN_LEN, lowercase alnum) so the
# always-load entry is an unambiguous grep match for a query that contains it.
_FLOOR_TOKEN = "zorptackle"

class _VaultFixture(unittest.TestCase):
    """Builds a tempfile vault with always-load entries under
    personal/_always-load/. No vec index → recall is grep-only +
    deterministic."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)
        self.always_load = self.vault / "memory" / "_always-load"
        self.always_load.mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _write_entry(self, slug: str, body: str, *, kind: str = "convention",
                     tags: str = "[test]") -> None:
        (self.always_load / f"{slug}.md").write_text(
            f"---\nname: {slug}\ndescription: guard fixture\nkind: {kind}\n"
            f"tags: {tags}\nmetadata:\n  type: reference\n---\n\n{body}\n",
            encoding="utf-8",
        )

    def _session_start(self) -> str:
        out, err = io.StringIO(), io.StringIO()
        rc = go_hook.session_start(vault=self.vault, stdout=out, stderr=err)
        self.assertEqual(rc, 0, err.getvalue())
        return out.getvalue()


class TestSessionStartPrefixStable(_VaultFixture):

    def test_session_start_emits_byte_identical_prefix_across_runs(self) -> None:
        # Task 1 — catches per-RUN variance: a counter, a PID, random(), or a
        # stamp down to the second injected at this fixed early position would
        # bust the KV-cache; this fails when two runs diverge by a single byte.
        self._write_entry("alpha-pref", f"first body with {_FLOOR_TOKEN}")
        self._write_entry("zeta-pref", "second body")
        first = self._session_start()
        time.sleep(1.1)
        second = self._session_start()
        self.assertTrue(first.strip(), "session_start emitted nothing — fixture broken")
        self.assertEqual(first, second, "SessionStart output is not byte-identical "
                         "across runs — a per-turn-varying token would poison the cache")

    def test_session_start_emits_entries_in_deterministic_sorted_order(self) -> None:
        # Task 1 — order must be sorted(), not raw glob order, so the prefix is
        # stable across process restarts / filesystems where glob order can vary.
        # zeta written first; sorted() must still place alpha before zeta.
        self._write_entry("zeta-pref", "zeta body")
        self._write_entry("alpha-pref", "alpha body")
        out = self._session_start()
        i_alpha, i_zeta = out.index("alpha-pref"), out.index("zeta-pref")
        self.assertLess(i_alpha, i_zeta, "entries not in deterministic sorted order "
                        "(creation order leaked into the emitted prefix)")

    def test_session_start_output_has_no_timestamp_like_tokens(self) -> None:
        # Task 1 — belt-and-suspenders beside the clock test in Go. The fixture
        # bodies/framing contain NO digits and NO `HH:MM`, so
        # any 4+ digit run (ISO date, year, epoch) or clock-time pattern in the
        # output is a smell — almost certainly an injected timestamp.
        self._write_entry("alpha-pref", f"body {_FLOOR_TOKEN}")
        out = self._session_start()
        self.assertIsNone(re.search(r"\d{4,}", out),
                          "SessionStart output contains a 4+ digit run — possible "
                          f"timestamp/date token (cache-poison): {out!r}")
        self.assertIsNone(re.search(r"\b\d{1,2}:\d{2}\b", out),
                          "SessionStart output contains an HH:MM clock pattern — "
                          f"possible timestamp token (cache-poison): {out!r}")


class TestPromptSubmitNoFloorReemission(_VaultFixture):

    def _always_load_rel(self, slug: str) -> str:
        return (self.always_load / f"{slug}.md").relative_to(self.vault).as_posix()

    def test_query_dedups_always_load_paths(self) -> None:
        # Task 2 — the rigorous core. The always-load entry IS a grep candidate
        # (its body contains the query token, and _always-load/ is in the grep
        # walk). Proven by the paired assertion: present without dedup, absent
        # with it. This rules out "absent for the wrong reason (no match at all)".
        self._write_entry("floor-entry", f"durable note about {_FLOOR_TOKEN}")
        rel = self._always_load_rel("floor-entry")

        without = recall.query(vault=self.vault, query_text=_FLOOR_TOKEN,
                               dedup_paths=set())
        slugs_without = {r["slug"] for r in without}
        self.assertIn("floor-entry", slugs_without,
                      "fixture broken: always-load entry is not even a grep match")

        with_dedup = recall.query(vault=self.vault, query_text=_FLOOR_TOKEN,
                                  dedup_paths={rel})
        slugs_with = {r["slug"] for r in with_dedup}
        self.assertNotIn("floor-entry", slugs_with,
                         "query() re-surfaced an always-load path despite dedup — "
                         "the floor would be re-emitted per turn (cache-poison)")

    def test_prompt_submit_does_not_reemit_always_load_floor(self) -> None:
        # Task 2 — end-to-end. Even when the prompt matches the floor entry's
        # body, the hook must not send it again (it was sent once at session
        # start). The second note proves the prompt found something.
        self._write_entry("floor-entry", f"durable note about {_FLOOR_TOKEN}")
        (self.vault / "memory" / "other.md").write_text(f"Also about {_FLOOR_TOKEN}.\n", encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        rc = go_hook.prompt_submit(vault=self.vault, prompt=f"tell me about {_FLOOR_TOKEN}",
                                   stdout=out, stderr=err)
        self.assertIn("`memory/other.md`", out.getvalue())
        self.assertEqual(rc, 0, err.getvalue())
        self.assertNotIn("floor-entry", out.getvalue(),
                         "UserPromptSubmit re-emitted an always-load entry — "
                         "the floor is being re-injected per turn (cache-poison)")


isolate_module(globals())

if __name__ == "__main__":
    unittest.main()
