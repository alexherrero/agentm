#!/usr/bin/env python3
"""The session-start hook end to end: `agentmd hook session-start`, as a host starts it.

It must actually fire (the V4 #39 class of bug — a hook that lands but silently
no-ops): emit the always-load entries, skip quietly with exit 0 when the engine
or the vault is absent, and NEVER block session boot. It writes no
`.harness/session-id-*.start` marker: the markers retired with task 199, when
mining moved to the night.

The binary runs on every OS, so this is one suite where a bash and a PowerShell
one were (task 214). Hermetic: a scratch HOME, an engine named by AGENTM_HOME,
and a fixture vault named by MEMORY_VAULT_PATH.

Run: python3 scripts/test_memory_recall_hook.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
sys.path.insert(0, str(_HERE))

import go_hook  # noqa: E402

_SENTINEL = "ALWAYS_LOAD_SENTINEL_BODY"


class TestMemoryRecallSessionStartHook(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.vault = self.root / "vault"
        (self.vault / "desk/projects").mkdir(parents=True)
        self.proj = self.root / "proj"
        (self.proj / ".harness").mkdir(parents=True)
        self.fake_home = self.root / "home"
        (self.fake_home / ".claude").mkdir(parents=True)
        (self.fake_home / ".claude" / ".agentm-config.json").write_text(
            json.dumps({"schema_version": 2}), encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _seed_always_load(self) -> None:
        al = self.vault / "memory" / "_always-load"
        al.mkdir(parents=True, exist_ok=True)
        (al / "conv.md").write_text(
            "---\nname: conv\ndescription: a test convention\nmetadata:\n  type: reference\n---\n\n"
            + _SENTINEL + "\n",
            encoding="utf-8",
        )

    def _env(self, with_vault: bool = True, **over) -> dict:
        env = {**os.environ, "HOME": str(self.fake_home), "USERPROFILE": str(self.fake_home),
               "AGENTM_HOME": str(_REPO), "AGENTM_STATE_DIR": str(self.root / "state"), "RECALL_BUDGET_MS": "60000"}
        for k in ("AGENTM_INSTALL_PREFIX", "AGENTM_HOST", "MEMORY_ROOT"):
            env.pop(k, None)
        if with_vault:
            env["MEMORY_VAULT_PATH"] = str(self.vault)
        else:
            env.pop("MEMORY_VAULT_PATH", None)
        env.update(over)
        return env

    def _run_hook(self, env: dict, sid: str = "sess-1", cwd: Path | None = None,
                  raw_payload: str | None = None, transcript_path: str | None = None,
                  source: str | None = None):
        cwd = cwd or self.proj
        if raw_payload is None:
            payload = {"session_id": sid, "cwd": str(cwd)}
            if transcript_path is not None:
                payload["transcript_path"] = transcript_path
            if source is not None:
                payload["source"] = source
            raw_payload = json.dumps(payload)
        return go_hook.run("session-start", raw_payload, env, cwd=cwd)

    # ── fires ────────────────────────────────────────────────────────────────

    def test_fires_recall_emits_always_load_entry(self) -> None:
        self._seed_always_load()
        r = self._run_hook(self._env())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(_SENTINEL, r.stdout)              # recall actually ran (not silently skipped)
        self.assertIn("Loaded 1", r.stderr)             # transparency line

    def test_writes_no_session_marker(self) -> None:
        # Task 199: nothing reads a session marker any more, so SessionStart
        # writes none — on startup, resume or compact, with or without a
        # payload transcript path.
        for sid, src, tp in (("abc123", None, None), ("p1", "compact", str(self.root / "t.jsonl")),
                             ("p2", "resume", None)):
            kwargs = {"sid": sid}
            if src:
                kwargs["source"] = src
            if tp:
                kwargs["transcript_path"] = tp
            r = self._run_hook(self._env(), **kwargs)
            self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(list((self.proj / ".harness").glob("session-id-*")), [])

    # ── graceful-skip / non-blocking (both modes) ─────────────────────────────

    def test_no_vault_recall_silent(self) -> None:
        # Repo-local / no-vault mode: recall has nothing to load, and the hook
        # never blocks.
        self._seed_always_load()  # present, but unreachable without MEMORY_VAULT_PATH
        r = self._run_hook(self._env(with_vault=False))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(_SENTINEL, r.stdout)           # no vault → nothing emitted

    def test_graceful_skip_when_no_engine_is_installed(self) -> None:
        # No AGENTM_HOME and a HOME with no release in it: the hook exits 0
        # before recall and emits nothing.
        self._seed_always_load()
        env = self._env()
        del env["AGENTM_HOME"]
        r = self._run_hook(env)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "")

    # ── what the payload decides ──────────────────────────────────────────────

    def test_a_projects_recall_excludes_reaches_the_session_start_hook(self) -> None:
        """The payload's `cwd` says which project this is, so a stamped entry
        of a project it excludes stays out."""
        self._seed_always_load()
        for slug, extra in (("clean", f"code_paths:\n  - {self.proj}\nrecall_excludes:\n  - port\n"),
                            ("port", "code_paths: []\n")):
            d = self.vault / "projects" / slug
            d.mkdir(parents=True)
            (d / "project.yaml").write_text(f"slug: {slug}\n{extra}", encoding="utf-8")
        (self.vault / "memory" / "_always-load" / "pin.md").write_text(
            "---\ntitle: pin\nproject: port\n---\n\nPINNED-PORT-DETAIL\n", encoding="utf-8")
        r = self._run_hook(self._env())
        self.assertIn(_SENTINEL, r.stdout)
        self.assertNotIn("PINNED-PORT-DETAIL", r.stdout)

    # ── the briefing is Claude Code's: another host's session must not use up
    #    its one showing (scripts/test_agy_recall_hooks.py has the agy chain) ──

    def _pile(self) -> Path:
        """Ten notes waiting for a judgment, and where showing them is recorded."""
        d = self.vault / "memory" / "semantic"
        d.mkdir(parents=True)
        for i in range(10):
            (d / f"w{i}.md").write_text("---\nstatus: unfiled\n---\n\nwaiting\n", encoding="utf-8")
        return self.root / "state" / "auto-orchestration-state.json"

    def test_a_declared_non_claude_host_runs_no_briefing(self) -> None:
        shown = self._pile()
        r = self._run_hook(self._env(AGENTM_HOST="antigravity"), sid="agy1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("inbox entries", r.stdout)
        self.assertFalse(shown.exists())

    def test_a_transcript_under_gemini_runs_no_briefing_even_with_no_host_variable(self) -> None:
        shown = self._pile()
        gemini = str(self.root / "home" / ".gemini" / "antigravity-cli" / "c1" / "transcript_full.jsonl")
        r = self._run_hook(self._env(), sid="agy2", transcript_path=gemini)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("inbox entries", r.stdout)
        self.assertFalse(shown.exists())

    def test_claude_code_still_gets_its_briefing(self) -> None:
        shown = self._pile()
        r = self._run_hook(self._env(AGENTM_HOST="claude-code"), sid="cc1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("10 inbox entries to sort", r.stdout)
        self.assertTrue(shown.exists(), "nothing records a showing, so the not-shown checks above prove nothing")

    def test_malformed_stdin_is_nonblocking(self) -> None:
        r = self._run_hook(self._env(), raw_payload="this is not json{")
        self.assertEqual(r.returncode, 0, r.stderr)
        # Unparseable payload → the hook still exits 0.

    def test_empty_stdin_is_nonblocking(self) -> None:
        r = self._run_hook(self._env(), raw_payload="")
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
