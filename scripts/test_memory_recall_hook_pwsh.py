#!/usr/bin/env python3
"""Hook-firing tests for harness/hooks/memory-recall-session-start/memory-recall-session-start.ps1 (GH #72).

pwsh twin of test_memory_recall_hook.py. The fixture is an engine tree holding
the real memory scripts, named by AGENTM_HOME.

Skipped when pwsh isn't on PATH (runs on macOS CI too, not Windows-only).

Run: python3 scripts/test_memory_recall_hook_pwsh.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
_HOOK = _REPO / "harness" / "hooks" / "memory-recall-session-start" / "memory-recall-session-start.ps1"
_MEMORY_SCRIPTS_SRC = _REPO / "harness" / "skills" / "memory" / "scripts"
_PWSH = shutil.which("pwsh")

_SENTINEL = "ALWAYS_LOAD_SENTINEL_BODY"


def _engine(root: Path, memory_scripts: Path) -> Path:
    """A tree the shared lookup accepts (AGENTM_HOME), holding the real memory scripts."""
    engine = root / "engine"
    shutil.copytree(memory_scripts, engine / "harness" / "skills" / "memory" / "scripts")
    (engine / "scripts").mkdir()
    shutil.copy2(_REPO / "scripts" / "harness_memory.py", engine / "scripts" / "harness_memory.py")
    return engine

@unittest.skipIf(_PWSH is None, "pwsh not on PATH")
class TestMemoryRecallSessionStartHookPwsh(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        cls._cls_tmp = tempfile.TemporaryDirectory()
        cls._skills_dst = Path(cls._cls_tmp.name) / "skills-fixture" / ".claude" / "skills" / "memory" / "scripts"
        cls._skills_dst.mkdir(parents=True)
        for item in _MEMORY_SCRIPTS_SRC.iterdir():
            if item.is_file():
                shutil.copy2(item, cls._skills_dst / item.name)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._cls_tmp.cleanup()

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.vault = self.root / "vault"
        (self.vault / "desk/projects").mkdir(parents=True)
        self.proj = self.root / "proj"
        (self.proj / ".harness").mkdir(parents=True)
        self.engine = _engine(self.root, self._skills_dst)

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
        env = {**os.environ}
        env.pop("AGENTM_INSTALL_PREFIX", None)
        env["AGENTM_HOME"] = str(self.engine)
        if with_vault:
            env["MEMORY_VAULT_PATH"] = str(self.vault)
        else:
            env.pop("MEMORY_ROOT", None)
            env.pop("MEMORY_VAULT_PATH", None)
        env.update(over)
        return env

    def _run_hook(self, env: dict, sid: str = "sess-1", raw_payload: str | None = None,
                  transcript_path: str | None = None, source: str | None = None):
        if raw_payload is None:
            payload = {"session_id": sid, "cwd": str(self.proj)}
            if transcript_path is not None:
                payload["transcript_path"] = transcript_path
            if source is not None:
                payload["source"] = source
            raw_payload = json.dumps(payload)
        return subprocess.run(
            [_PWSH, "-NoProfile", "-File", str(_HOOK)],
            input=raw_payload, env=env, cwd=str(self.proj), capture_output=True, text=True,
        )

    def test_fires_recall_emits_always_load_entry(self) -> None:
        self._seed_always_load()
        r = self._run_hook(self._env())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(_SENTINEL, r.stdout)

    def test_a_projects_recall_excludes_reaches_the_session_start_hook(self) -> None:
        """The hook hands recall.py the payload for its `cwd`, as the bash one
        does, so a stamped entry of an excluded project stays out."""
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

    def test_writes_no_session_marker(self) -> None:
        # Task 199: the markers retired with Stop-hook mining; nothing reads one.
        for sid, src, tp in (("abc123", None, None), ("p1", "compact", str(self.root / "t.jsonl"))):
            kwargs = {"sid": sid}
            if src:
                kwargs["source"] = src
            if tp:
                kwargs["transcript_path"] = tp
            r = self._run_hook(self._env(), **kwargs)
            self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(list((self.proj / ".harness").glob("session-id-*")), [])

    # ── the Antigravity registration: no briefing ───────────────────────────
    # Parity with the bash twin (scripts/test_agy_recall_hooks.py has the full proof):
    # a non-Claude host's session must not use up the briefing's one showing.

    def _plant_briefing_stub(self) -> Path:
        calls = self.root / "briefing-calls.log"
        scripts = self.engine / "harness" / "skills" / "memory" / "scripts"
        (scripts / "orchestration_briefing.py").write_text(
            "open(%r, 'a').write('ran\\n')\nprint('BRIEFING_STUB_RAN')\n" % str(calls),
            encoding="utf-8")
        return calls

    def test_a_declared_non_claude_host_runs_no_briefing(self) -> None:
        calls = self._plant_briefing_stub()
        r = self._run_hook(self._env(AGENTM_HOST="antigravity"), sid="agy1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("BRIEFING_STUB_RAN", r.stdout)
        self.assertFalse(calls.exists())

    def test_a_transcript_under_gemini_runs_no_briefing_even_with_no_host_variable(self) -> None:
        calls = self._plant_briefing_stub()
        gemini = str(self.root / "home" / ".gemini" / "antigravity-cli" / "c1" / "transcript_full.jsonl")
        r = self._run_hook(self._env(), sid="agy2", transcript_path=gemini)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(calls.exists())

    def test_claude_code_still_gets_its_briefing(self) -> None:
        calls = self._plant_briefing_stub()
        r = self._run_hook(self._env(AGENTM_HOST="claude-code"), sid="cc1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(calls.exists(), "the stub is unreachable, so the not-run checks above prove nothing")

    def test_no_vault_recall_silent(self) -> None:
        self._seed_always_load()
        r = self._run_hook(self._env(with_vault=False))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(_SENTINEL, r.stdout)

    def test_malformed_stdin_is_nonblocking(self) -> None:
        r = self._run_hook(self._env(), raw_payload="this is not json{")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_empty_stdin_is_nonblocking(self) -> None:
        r = self._run_hook(self._env(), raw_payload="")
        self.assertEqual(r.returncode, 0, r.stderr)


# A hand run has no runner to move live state aside, so without this the hook
# these tests start appended fixture rows to the machine's own hook-delivery log.
import os.path as _osp  # noqa: E402
import sys as _sys  # noqa: E402

if _osp.dirname(_osp.abspath(__file__)) not in _sys.path:
    _sys.path.insert(0, _osp.dirname(_osp.abspath(__file__)))
from engine_state_isolation import isolate_module  # noqa: E402

isolate_module(globals())


if __name__ == "__main__":
    unittest.main()
