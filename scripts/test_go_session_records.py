#!/usr/bin/env python3
"""test_go_session_records.py — what agentmd's session hooks write, read by Python.

The hook moved to Go (task 214) and the scripts that read its records did not:
the phase dispatch shares its state file, the console counts the same queue. Go's
own tests hold what the hook writes; these hold that the other side reads it.
(`hook_delivery.read` and `recall_session.seen` are held the same way, in
test_hook_delivery.py and test_recall_pointers_and_always_load.py.) The prompt
hook's three records are here: the recall ledger, the hit counts and the access
dates. So is its closing line, which the recall health report reads out of
transcripts.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from datetime import datetime, timezone
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
for _p in (_REPO / "scripts", _REPO / "scripts" / "health", _REPO / "harness" / "skills" / "memory" / "scripts"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import auto_orchestration as ao  # noqa: E402
import go_hook  # noqa: E402
import heat_policy  # noqa: E402
import lifecycle  # noqa: E402
import recall  # noqa: E402
import recall_counter  # noqa: E402
import recall_traffic  # noqa: E402
import vault_layout  # noqa: E402
from engine_state_isolation import isolate_module  # noqa: E402


class SharedRecords(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Path(tmp.name)

    def waiting(self, cls: str, name: str, line: str) -> None:
        d = self.vault / "memory" / cls
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(f"---\nkind: reference\n{line}\n---\n\nbody\n", encoding="utf-8")

    def start(self) -> str:
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(go_hook.session_start(vault=self.vault, stdout=out, stderr=err), 0, err.getvalue())
        return out.getvalue()

    def test_the_briefing_counts_what_the_console_counts(self) -> None:
        for i in range(9):
            self.waiting("semantic", f"w{i}.md", "status: unfiled")
        self.waiting("procedural", "low.md", "filing_confidence: low")
        self.waiting("entities", "dup.md", "review_flags: [near-duplicate]")
        self.waiting("semantic", "settled.md", "status: active")
        self.waiting("_inbox", "staged.md", "status: unfiled")
        spec = importlib.util.spec_from_file_location(
            "console_for_count", _REPO / "harness" / "skills" / "console" / "scripts" / "console.py")
        console = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(console)
        self.assertEqual(console.count_inbox(self.vault), 11)
        self.assertIn("- 11 inbox entries to sort", self.start())

    def test_python_reads_the_showing_the_hook_recorded(self) -> None:
        for i in range(10):
            self.waiting("semantic", f"w{i}.md", "status: unfiled")
        state = ao.load_state(self.vault)
        ao.record_fire(state, "phase:work", datetime(2026, 6, 1, tzinfo=timezone.utc))
        ao.save_state(self.vault, state)
        before = json.loads(ao.state_path(self.vault).read_text(encoding="utf-8"))

        self.assertIn("10 inbox entries", self.start())
        got = ao.load_state(self.vault)
        self.assertEqual(got["last_shown"], {"inbox": 10})
        self.assertEqual(got["last_fire"]["phase:work"], before["last_fire"]["phase:work"])  # Python's own row
        self.assertFalse(ao.should_fire(got, "briefing", datetime.now(timezone.utc), 8))
        self.assertEqual(self.start(), "")

    def test_the_hook_reads_the_settings_and_the_state_python_writes(self) -> None:
        ao.seed_config(self.vault)
        note = ao.config_path(self.vault)
        note.write_text(note.read_text(encoding="utf-8").replace("inbox_threshold = 10", "inbox_threshold = 1"),
                        encoding="utf-8")
        self.waiting("semantic", "w.md", "status: unfiled")
        state = {**ao.load_state(self.vault), "last_shown": {"inbox": 1}}
        ao.save_state(self.vault, state)
        self.assertEqual(self.start(), "", "the hook did not read the showing Python recorded")
        ao.save_state(self.vault, {**state, "last_shown": {"inbox": 2}})
        self.assertIn("- 1 inbox entry to sort", self.start())


class WhatAPromptLeaves(unittest.TestCase):
    """The prompt hook's records, each through the Python that reads it."""

    REL = "memory/semantic/widgets.md"
    KEY = REL  # its name in the hit and date files, from the vault root
    BODY = "The quokkaflange protocol governs widget alignment."

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = self.memory_root(Path(tmp.name))
        self.fm = {"title": "Widget alignment", "kind": "reference", "created": "2020-01-01"}
        self.note = note = self.vault / self.REL
        note.parent.mkdir(parents=True)
        note.write_text("---\n" + "".join(f"{k}: {v}\n" for k, v in self.fm.items()) + f"---\n\n{self.BODY}\n",
                        encoding="utf-8")

    def memory_root(self, folder: Path) -> Path:
        return folder

    def ask(self, prompt: str = "how does the quokkaflange protocol work", session: str = "s-1") -> str:
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(go_hook.prompt_submit(vault=self.vault, prompt=prompt, session_id=session,
                                               stdout=out, stderr=err), 0, err.getvalue())
        return out.getvalue()

    def test_the_ledger_is_one_the_trace_and_the_counter_read(self) -> None:
        self.assertIn(self.REL, self.ask())
        self.ask("zzzz yyyy xxxx", session="s-2")
        path = recall_counter.default_history_path()
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["hit_slugs"] for r in rows], [["widgets"], []])
        self.assertEqual(rows[0]["surface"], "prompt-submit")
        self.assertFalse([r for r in rows if recall_counter.unanswered(r)])
        out = io.StringIO()
        self.assertEqual(recall.trace(slug="widgets", history_path=path, stdout=out), 0)
        self.assertIn(f"path: {self.REL}", out.getvalue())
        self.assertIn("rank=1", out.getvalue())

    def test_the_health_report_reads_the_line_the_hook_prints(self) -> None:
        """`mode` joined the line on 2026-08-14, and until 2026-12-22 the report
        read no engine at all."""
        err = io.StringIO()
        go_hook.prompt_submit(vault=self.vault, prompt="how does the quokkaflange protocol work",
                              stdout=io.StringIO(), stderr=err)
        got = recall_traffic.parse_stderr(err.getvalue())
        self.assertEqual(got.get("engine"), "daemon", err.getvalue())
        self.assertIsInstance(got.get("elapsed_ms"), int)
        self.assertEqual(got.get("terms"), "quokkaflange protocol work")

    def test_python_counts_on_from_the_hooks_count(self) -> None:
        self.ask()
        self.ask(session="s-2")
        heat_policy.record_hits(self.vault, [(self.REL, "widgets")])
        heat = json.loads(vault_layout.sidecar_path(self.vault, ".heat.json").read_text(encoding="utf-8"))
        self.assertEqual(heat["entries"][self.KEY]["hits"], 3)
        self.assertEqual(heat["entries"][self.KEY]["hit_sessions"], 1, "one day is one session, whoever counts it")
        self.assertEqual(heat["total_sessions"], 1)

    def test_the_date_the_hook_leaves_resets_the_decay_and_carries_the_fingerprint(self) -> None:
        today = datetime.now(timezone.utc).date().isoformat()
        fades = mock.patch.object(lifecycle.storage_rules, "fades", return_value=True)  # not the operator's rules
        fades.start()
        self.addCleanup(fades.stop)

        def score():
            return lifecycle.compute_decay_score(self.vault, "widgets", self.fm, self.REL, now=today)

        self.assertLess(score(), 1.0)
        self.ask()
        self.assertEqual(score(), 1.0)
        entry = json.loads(vault_layout.sidecar_path(self.vault, ".lifecycle.json").read_text(
            encoding="utf-8"))["entries"][self.KEY]
        self.assertEqual(entry["fingerprint"], lifecycle.fingerprint_of(self.note))

    @unittest.skipIf(os.name == "nt", "Windows ends a process with no signal to it")
    def test_a_hook_stopped_while_it_writes_leaves_no_lock(self) -> None:
        """A host stops a hook that is over its time. The next writer, in either
        language, must not wait out the stale window for it."""
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTM_", "MEMORY_", "RECALL_"))}
        env.update(HOME=str(root), AGENTM_HOME=str(_REPO), MEMORY_ROOT=str(self.vault), RECALL_BUDGET_MS="60000",
                   AGENTM_STATE_DIR=str(root / "state"), XDG_CACHE_HOME=str(root / "cache"))
        (root / "state").mkdir()
        go_hook.reindex(env)
        os.mkfifo(root / "state" / ".heat.json")  # opening it to read waits for a writer that never comes
        hook = subprocess.Popen([go_hook.agentmd(), "hook", "prompt-submit"], env=env, text=True,
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(hook.wait)
        self.addCleanup(hook.kill)
        hook.stdin.write(json.dumps({"prompt": "how does the quokkaflange protocol work", "cwd": str(root)}))
        hook.stdin.close()
        locks = root / "cache" / "agentm" / "locks"
        deadline = time.monotonic() + 30
        while not list(locks.glob("*/lock")):
            self.assertLess(time.monotonic(), deadline, "the hook never took the lock")
            time.sleep(0.01)
        hook.terminate()
        hook.wait(timeout=30)
        self.assertEqual(list(locks.iterdir()), [])


class WhatAPromptLeavesInsideAnObsidianVault(WhatAPromptLeaves):
    """The older setup: the configured folder is the memory root, one level inside
    the vault. The search names a note from the first and Python from the second."""

    KEY = "agent/" + WhatAPromptLeaves.REL

    def memory_root(self, folder: Path) -> Path:
        (folder / ".obsidian").mkdir()
        return folder / "agent"


isolate_module(globals())


if __name__ == "__main__":
    unittest.main()
