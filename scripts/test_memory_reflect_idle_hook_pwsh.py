#!/usr/bin/env python3
"""Hook-firing tests for harness/hooks/memory-reflect-idle/memory-reflect-idle.ps1 (GH #72).

pwsh twin of test_memory_reflect_idle_hook.py. Same relative-path resolution
divergence as the other three pwsh hooks tested this plan: orchestration_idle.py
is resolved relative to cwd
(.claude/skills/memory/scripts/...), not the source_clones.agentm bridge the
bash hook's own fixture uses — so this fixture copies the real memory
scripts tree into place instead of faking HOME's .agentm-config.json.

Since task 199 the hook mines nothing and deletes every retired
`.harness/session-id-*.start` / `.reflected` marker, whatever its age. The
vault's auto-orchestration-config.md disables the detached idle chain so it
can't race test teardown, matching the bash fixture's own neutralization.

Skipped when pwsh isn't on PATH (runs on macOS CI too, not Windows-only).

Run: python3 scripts/test_memory_reflect_idle_hook_pwsh.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
_HOOK = _REPO / "harness" / "hooks" / "memory-reflect-idle" / "memory-reflect-idle.ps1"
_MEMORY_SCRIPTS_SRC = _REPO / "harness" / "skills" / "memory" / "scripts"
_PWSH = shutil.which("pwsh")

_IDLE = 3600       # default MEMORY_IDLE_THRESHOLD_SEC (1h)
_GC = 2592000      # default MEMORY_REFLECTED_GC_SEC (30d)


def _engine(root: Path, memory_scripts: Path) -> Path:
    """A tree the shared lookup accepts (AGENTM_HOME), holding the real memory scripts."""
    engine = root / "engine"
    shutil.copytree(memory_scripts, engine / "harness" / "skills" / "memory" / "scripts")
    (engine / "scripts").mkdir()
    shutil.copy2(_REPO / "scripts" / "harness_memory.py", engine / "scripts" / "harness_memory.py")
    return engine

@unittest.skipIf(_PWSH is None, "pwsh not on PATH")
class TestMemoryReflectIdleHookPwsh(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        cls._cls_tmp = tempfile.TemporaryDirectory()
        cls._skills_dst = Path(cls._cls_tmp.name) / "skills-fixture"
        cls._skills_dst.mkdir(parents=True)
        for item in _MEMORY_SCRIPTS_SRC.iterdir():
            if item.is_file():
                shutil.copy2(item, cls._skills_dst / item.name)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._cls_tmp.cleanup()

    def setUp(self) -> None:
        # rmtree(ignore_errors=True), not TemporaryDirectory: the hook launches
        # detached vec-index/orchestration processes (neutralized below, but a
        # strict cleanup could still race a slow spawn on a loaded CI box).
        self.root = Path(tempfile.mkdtemp(prefix="agentm-idle-hook-pwsh-test-"))
        self.vault = self.root / "vault"
        (self.vault / "memory").mkdir(parents=True)
        (self.vault / "_inbox").mkdir(parents=True)
        (self.vault / "projects" / "agentm" / "desk").mkdir(parents=True, exist_ok=True)
        (self.vault / "projects" / "agentm" / "desk" / "auto-orchestration-config.md").write_text(
            "```settings\nenable_idle_chain = false\n```\n", encoding="utf-8",
        )
        self.proj = self.root / "proj"
        self.hdir = self.proj / ".harness"
        self.hdir.mkdir(parents=True)
        self.engine = _engine(self.root, self._skills_dst)
        self.fake_home = self.root / "home"
        (self.fake_home / ".claude").mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def _env(self, with_vault: bool = True, **over) -> dict:
        env = {**os.environ, "HOME": str(self.fake_home)}
        env.pop("AGENTM_INSTALL_PREFIX", None)
        env["AGENTM_HOME"] = str(self.engine)
        if with_vault:
            env["MEMORY_VAULT_PATH"] = str(self.vault)
        else:
            env.pop("MEMORY_ROOT", None)
            env.pop("MEMORY_VAULT_PATH", None)
        env.update(over)
        return env

    def _make_marker(self, sid: str, transcript: str, kind: str = ".start",
                      age_sec: int = 0) -> Path:
        m = self.hdir / f"session-id-{sid}{kind}"
        m.write_text(
            f"session_id: {sid}\nstarted_at: 2026-01-01T00:00:00Z\ntranscript: {transcript}\n",
            encoding="utf-8",
        )
        if age_sec:
            t = time.time() - age_sec
            os.utime(m, (t, t))
        return m

    def _transcript(self) -> str:
        tp = self.root / "t.jsonl"
        tp.write_text('{"type":"user","message":{"role":"user","content":"Always put the summary at the top."}}\n',
                      encoding="utf-8")
        return str(tp)

    def _run_hook(self, env: dict, cwd: Path | None = None):
        return subprocess.run(
            [_PWSH, "-NoProfile", "-File", str(_HOOK)],
            input="{}", env=env, cwd=str(cwd or self.proj), capture_output=True, text=True,
        )

    def test_clears_every_retired_marker_whatever_its_age(self) -> None:
        markers = [
            self._make_marker("fresh", "x", ".start"),
            self._make_marker("aged", self._transcript(), ".start", age_sec=_IDLE + 1000),
            self._make_marker("recent", "x", ".reflected", age_sec=86400),
            self._make_marker("old", "x", ".reflected", age_sec=_GC + 86400),
        ]
        r = self._run_hook(self._env())
        self.assertEqual(r.returncode, 0, r.stderr)
        for m in markers:
            self.assertFalse(m.exists(), f"{m.name} not cleared")
        self.assertIn("cleared 4 retired session markers", r.stderr)

    def test_never_mines_an_orphan(self) -> None:
        self._make_marker("orphan1", self._transcript(), ".start", age_sec=_IDLE + 1000)
        r = self._run_hook(self._env())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(list((self.vault / "memory").rglob("*.md")), [])

    def test_leaves_the_rest_of_harness_alone(self) -> None:
        keep = [self.hdir / "PLAN.md", self.hdir / "session-id-notes.txt"]
        for k in keep:
            k.write_text("x", encoding="utf-8")
        self._make_marker("s", "x", ".start")
        r = self._run_hook(self._env())
        self.assertEqual(r.returncode, 0, r.stderr)
        for k in keep:
            self.assertTrue(k.is_file(), k.name)

    def test_no_markers_is_nonblocking(self) -> None:
        r = self._run_hook(self._env())
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_graceful_when_the_memory_skill_is_absent(self) -> None:
        bare_proj = self.root / "bareproj"
        (bare_proj / ".harness").mkdir(parents=True)
        m = bare_proj / ".harness" / "session-id-orphan2.start"
        m.write_text("session_id: orphan2\ntranscript: x\n", encoding="utf-8")
        env = self._env()
        del env["AGENTM_HOME"]
        r = self._run_hook(env, cwd=bare_proj)
        self.assertEqual(r.returncode, 0)
        self.assertFalse(m.exists(), "a retired marker is cleared without the memory skill too")

    def test_hook_does_not_invoke_the_removed_vector_index(self) -> None:
        """Mirrors the bash twin: this pinned the drain's wiring until the
        vector stack was removed, and now pins its absence — a surviving call
        would resolve to a missing script and fail quietly every idle pass."""
        source = _HOOK.read_text(encoding="utf-8")
        self.assertNotIn("VecIndexPy", source)
        self.assertNotIn("vec_index", source)

    def test_hook_still_exits_clean_without_the_drain(self) -> None:
        r = self._run_hook(self._env())
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
