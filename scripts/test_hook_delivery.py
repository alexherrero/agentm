#!/usr/bin/env python3
"""test_hook_delivery.py — the counter behind the `memory-reached-model` health row.

Two parts: the counter on its own (one bounded JSONL, hashed session ids, a
grade of OK, WARN or UNVERIFIED), and the two recall hooks writing a row at the
point they print, including when the clamp cuts their output. Every test builds
its own vault and runs under `engine_state_isolation`, so nothing here touches
the operator's state.
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parent.parent
_MEMORY = _REPO / "harness" / "skills" / "memory" / "scripts"
sys.path.insert(0, str(_REPO / "scripts"))
sys.path.insert(0, str(_MEMORY))

import hook_delivery  # noqa: E402
import hook_output_cap  # noqa: E402
import recall  # noqa: E402
import recall_counter  # noqa: E402
from engine_state_isolation import isolate_module  # noqa: E402

NOW = 1_800_000_000.0


def _row(hook="prompt-submit", session="s1", chars=500, injected=3, cut=False, ago=60.0):
    over = chars > hook_output_cap.HOST_LIMIT
    return {"ts": NOW - ago, "hook": hook, "session": session, "chars": chars,
            "injected": injected, "cut": cut, "over": over}


class TheCounter(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.file = Path(self._td.name) / "hook-delivery.jsonl"

    def test_a_row_carries_a_hash_of_the_session_never_the_id(self):
        hook_delivery.record("session-start", "secret-session-id-123", chars=9_100, injected=4,
                             cut=True, now=NOW, file=self.file)
        text = self.file.read_text(encoding="utf-8")
        self.assertNotIn("secret-session-id-123", text)
        (row,) = [json.loads(line) for line in text.splitlines()]
        self.assertEqual((row["hook"], row["chars"], row["injected"], row["cut"], row["over"]),
                         ("session-start", 9_100, 4, True, False))
        self.assertEqual(len(row["session"]), 12)

    def test_a_row_over_the_hosts_limit_is_flagged_even_when_the_clamp_did_not_cut_it(self):
        hook_delivery.record("prompt-submit", None, chars=10_001, injected=1, cut=False, now=NOW, file=self.file)
        (row,) = hook_delivery.read(now=NOW, file=self.file)
        self.assertTrue(row["over"])
        self.assertEqual(row["session"], "")

    def test_was_cut_recognises_the_clamps_note(self):
        cut = hook_output_cap.clamp("\n".join("x" * 100 for _ in range(200)))
        self.assertTrue(hook_delivery.was_cut(cut))
        self.assertFalse(hook_delivery.was_cut("short"))
        self.assertFalse(hook_delivery.was_cut(""))

    def test_a_file_never_written_reads_as_none_and_an_empty_day_as_a_list(self):
        self.assertIsNone(hook_delivery.read(now=NOW, file=self.file))
        hook_delivery.record("prompt-submit", "a", chars=1, injected=0, cut=False, now=NOW - 5 * 86400, file=self.file)
        self.assertEqual(hook_delivery.read(now=NOW, file=self.file), [])

    def test_the_file_stays_bounded_and_drops_rows_past_retention(self):
        old = NOW - (hook_delivery.RETENTION_DAYS + 1) * 86400
        for i in range(300):
            hook_delivery.record("prompt-submit", f"old{i}", chars=1, injected=0, cut=False, now=old, file=self.file)
        for i in range(3000):
            hook_delivery.record("prompt-submit", f"s{i}", chars=1, injected=1, cut=False, now=NOW - i, file=self.file)
        self.assertLessEqual(self.file.stat().st_size, hook_delivery.MAX_BYTES)
        rows = hook_delivery._read_all(self.file)
        self.assertFalse([r for r in rows if r["ts"] < NOW - hook_delivery.RETENTION_DAYS * 86400])
        self.assertTrue(rows, "the newest rows survive the trim")

    def test_an_unwritable_path_costs_the_row_and_raises_nothing(self):
        blocker = Path(self._td.name) / "a-file"
        blocker.write_text("x", encoding="utf-8")
        hook_delivery.record("prompt-submit", "a", chars=1, injected=0, cut=False, file=blocker / "sub" / "x.jsonl")

    def test_a_torn_line_is_skipped(self):
        self.file.write_text("{not json\n" + json.dumps(_row()) + "\n[1]\n", encoding="utf-8")
        self.assertEqual(len(hook_delivery.read(now=NOW, file=self.file)), 1)


class TheGrade(unittest.TestCase):
    def test_nothing_recorded_yet_is_unverified_and_says_why(self):
        status, detail = hook_delivery.grade(None)
        self.assertEqual(status, "UNVERIFIED")
        self.assertIn("no hook-delivery record yet", detail)

    def test_a_quiet_day_is_unverified_not_ok(self):
        self.assertEqual(hook_delivery.grade([])[0], "UNVERIFIED")

    def test_a_healthy_day_is_ok_and_reports_its_counts(self):
        rows = [_row("session-start", "a", 6000, 4), _row("prompt-submit", "a", 900, 3),
                _row("session-start", "b", 6000, 4), _row("prompt-submit", "b", 400, 2)]
        status, detail = hook_delivery.grade(rows)
        self.assertEqual(status, "OK")
        self.assertIn("2 session(s)", detail)
        self.assertIn("2 got always-load text, 2 got recall", detail)
        self.assertIn("13 injection(s) sent (5 recall pointers)", detail)
        self.assertIn("0 cut", detail)
        self.assertIn("recall's own output only", detail)

    def test_output_that_was_cut_is_a_warn(self):
        status, detail = hook_delivery.grade([_row("session-start", "a", 9_000, 5, cut=True)])
        self.assertEqual(status, "WARN")
        self.assertIn("1 output(s) were cut to fit", detail)

    def test_output_over_the_hosts_limit_is_a_warn(self):
        status, detail = hook_delivery.grade([_row("prompt-submit", "a", 10_500, 5)])
        self.assertEqual(status, "WARN")
        self.assertIn("passed 10,000 characters", detail)

    def test_sessions_that_were_sent_nothing_are_a_warn(self):
        rows = [_row("session-start", "a", 0, 0), _row("prompt-submit", "a", 0, 0)]
        status, detail = hook_delivery.grade(rows)
        self.assertEqual(status, "WARN")
        self.assertIn("no memory reached any session", detail)

    def test_always_load_alone_is_not_the_no_memory_warning(self):
        self.assertEqual(hook_delivery.grade([_row("session-start", "a", 5000, 3),
                                              _row("prompt-submit", "a", 0, 0)])[0], "OK")

    def test_a_day_of_prompts_that_found_no_recall_hit_is_a_warn(self):
        rows = [_row("session-start", "a", 5000, 3)] + [
            _row("prompt-submit", "a", 0, 0) for _ in range(hook_delivery.MIN_PROMPTS_FOR_SILENCE)]
        status, detail = hook_delivery.grade(rows)
        self.assertEqual(status, "WARN")
        self.assertIn("recall sent nothing for 10 prompts", detail)

    def test_a_few_prompts_with_no_hit_are_not_a_finding(self):
        rows = [_row("session-start", "a", 5000, 3)] + [_row("prompt-submit", "a", 0, 0) for _ in range(3)]
        self.assertEqual(hook_delivery.grade(rows)[0], "OK")


def _vault(root: Path, prefs: int = 800) -> Path:
    std = root / "standards"
    std.mkdir(parents=True)
    (std / "user-preferences.md").write_text(
        "---\nname: user-preferences\nkind: reference\npriority: high\n---\n\n" + ("word " * prefs),
        encoding="utf-8")
    agent = root / "agent"
    agent.mkdir()
    return agent


class TheHooksWriteARow(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.root = Path(self._td.name)
        self.vault = _vault(self.root)

    def rows(self):
        return hook_delivery.read(hours=1)

    def start(self, **kw):
        out = io.StringIO()
        recall.session_start(vault=self.vault, stdout=out, stderr=io.StringIO(), session_id="sess-1",
                             source="startup", **kw)
        return out.getvalue()

    def test_session_start_records_what_it_printed(self):
        out = self.start()
        (row,) = self.rows()
        self.assertEqual(row["hook"], "session-start")
        self.assertEqual(row["chars"], len(out))
        self.assertGreaterEqual(row["injected"], 1)
        self.assertFalse(row["cut"])

    def test_a_clamped_always_load_text_is_recorded_as_cut(self):
        with mock.patch.object(recall, "ALWAYS_LOAD_CAP", 300):
            out = self.start()
        (row,) = self.rows()
        self.assertTrue(row["cut"])
        self.assertLessEqual(row["chars"], 301)
        self.assertTrue(out.rstrip().endswith(hook_output_cap.CUT_NOTE))

    def test_a_vault_with_no_always_load_files_still_records_a_zero(self):
        empty = self.root / "empty" / "agent"
        empty.mkdir(parents=True)
        recall.session_start(vault=empty, stdout=io.StringIO(), stderr=io.StringIO(), session_id="s2")
        (row,) = self.rows()
        self.assertEqual((row["chars"], row["injected"]), (0, 0))

    def _hits(self, n):
        (self.vault / "memory").mkdir(exist_ok=True)
        out = []
        for i in range(n):
            rel = f"memory/n{i:03d}.md"
            (self.vault / rel).write_text(f"---\nname: n{i}\nkind: reference\n---\n\nbody {i}\n", encoding="utf-8")
            out.append({"path": rel, "slug": f"n{i:03d}", "sim": 0.0, "keyword": 0, "combined": 0.03,
                        "score": 0.03, "source": "daemon", "mode": "hybrid", "title": f"Note {i}",
                        "summary": f"about {i}"})
        return out

    def prompt(self, hits, clamp_to=None):
        out = io.StringIO()
        real = hook_output_cap.clamp
        patches = [mock.patch.object(recall_counter, "record_recall", lambda *a, **kw: {}),
                   mock.patch.object(recall, "_daemon_search", lambda **kw: hits)]
        if clamp_to:
            patches.append(mock.patch.object(hook_output_cap, "clamp", lambda text, *a, **k: real(text, clamp_to)))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        recall.prompt_submit(vault=self.vault, prompt="what do we know about widgets", k=10,
                             budget_ms=10_000, session_id="sess-1", stdout=out, stderr=io.StringIO())
        return out.getvalue()

    def test_prompt_submit_records_the_pointers_that_reached_the_output(self):
        out = self.prompt(self._hits(3))
        (row,) = self.rows()
        self.assertEqual(row["hook"], "prompt-submit")
        self.assertEqual((row["injected"], row["chars"], row["cut"]), (3, len(out), False))

    def test_a_prompt_that_found_nothing_still_records_a_zero(self):
        self.prompt([])
        (row,) = self.rows()
        self.assertEqual((row["injected"], row["chars"]), (0, 0))

    def test_pointers_lost_to_the_clamp_are_not_counted_as_delivered(self):
        out = self.prompt(self._hits(8), clamp_to=500)
        (row,) = self.rows()
        self.assertTrue(row["cut"])
        self.assertEqual(row["injected"], sum(1 for i in range(8) if f"`memory/n{i:03d}.md`" in out))
        self.assertLess(row["injected"], 8)

    def test_a_machine_generated_prompt_is_not_a_recall_attempt_and_writes_no_row(self):
        with mock.patch.object(recall, "_machine_prompt_marker", lambda prompt: "scheduled"):
            recall.prompt_submit(vault=self.vault, prompt="x", stdout=io.StringIO(), stderr=io.StringIO())
        self.assertFalse(self.rows(), "a skipped prompt is not a recall attempt")


isolate_module(globals())

if __name__ == "__main__":
    unittest.main()
