#!/usr/bin/env python3
"""The dev-session guard (task 210 step 1): with AGENTM_HOME on a working copy,
the vault, index and daemon-port resolvers in harness_memory.py refuse the live
install's values and the CLI exits non-zero. The Go twin is
daemon/internal/config/devguard_test.go.

Every case runs in a scratch HOME holding a fake live install, so the real one
on the machine running the suite is never read.

Run: python3 scripts/test_dev_guard.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(_SCRIPTS))
import harness_memory  # noqa: E402

_CLEARED = ("AGENTM_HOME", "AGENTM_INSTALL_PREFIX", "AGENTM_STATE_DIR", "XDG_STATE_HOME",
            "MEMORY_ROOT", "MEMORY_VAULT_PATH")


class _Fixture(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        self.home = self.root / "home"
        self.live_vault = self.root / "LiveVault"
        self.worktree = self.root / "worktree"
        self.release = self.root / "release"
        self.scratch = self.root / "scratch-vault"
        for d in (self.home / ".claude", self.live_vault / "agent", self.worktree,
                  self.release, self.scratch):
            d.mkdir(parents=True)
        # A worktree's .git is a file; a clone's is a directory. Both count.
        (self.worktree / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        self._write(self.home / ".claude" / ".agentm-config.json", {
            "plugins.obsidian-vault.vault_path": str(self.live_vault),
            "plugins.obsidian-vault.memory_root": "agent",
        })
        env = {k: v for k, v in os.environ.items() if k not in _CLEARED}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home))
        self.env = env
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def _write(path: Path, data: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def dev_prefix(self, **keys) -> Path:
        prefix = self.root / "dev-prefix"
        data = {"plugins.obsidian-vault.vault_path": str(self.scratch)}
        data.update(keys)
        self._write(prefix / ".agentm-config.json", data)
        return prefix

    def cli(self, what: str, **env) -> subprocess.CompletedProcess:
        full = dict(self.env)
        full.update(env)
        return subprocess.run(
            [sys.executable, str(_SCRIPTS / "harness_memory.py"), "resolve", what],
            capture_output=True, text=True, env=full, timeout=60)


class TheLiveVaultIsRefused(_Fixture):
    def test_through_the_live_config(self) -> None:
        os.environ["AGENTM_HOME"] = str(self.worktree)
        with self.assertRaises(harness_memory.LiveDataRefusedError):
            harness_memory.vault_path()

    def test_through_an_export_naming_the_live_memory_root(self) -> None:
        os.environ["AGENTM_HOME"] = str(self.worktree)
        os.environ["MEMORY_ROOT"] = str(self.live_vault / "agent")
        with self.assertRaises(harness_memory.LiveDataRefusedError):
            harness_memory.memory_root()
        with self.assertRaises(harness_memory.LiveDataRefusedError):
            harness_memory.vault_path()

    def test_the_cli_exits_non_zero_and_says_why(self) -> None:
        for what in ("vault", "memory-root", "port", "index"):
            p = self.cli(what, AGENTM_HOME=str(self.worktree))
            self.assertEqual(p.returncode, 3, (what, p.stdout, p.stderr))
            self.assertIn("refusing the live", p.stderr)
            self.assertEqual(p.stdout, "", what)


class TheLiveIndexAndPortAreRefused(_Fixture):
    def test_the_default_port_and_index(self) -> None:
        os.environ["AGENTM_HOME"] = str(self.worktree)
        os.environ["AGENTM_INSTALL_PREFIX"] = str(self.dev_prefix())
        with self.assertRaises(harness_memory.LiveDataRefusedError):
            harness_memory.daemon_port()
        with self.assertRaises(harness_memory.LiveDataRefusedError):
            harness_memory.index_path()

    def test_a_configured_live_port_and_index(self) -> None:
        live_index = self.root / "live-state" / "index.db"
        self._write(self.home / ".claude" / ".agentm-config.json", {
            "plugins.obsidian-vault.vault_path": str(self.live_vault),
            "daemon.port": 7900, "daemon.index_path": str(live_index)})
        os.environ["AGENTM_HOME"] = str(self.worktree)
        os.environ["AGENTM_INSTALL_PREFIX"] = str(self.dev_prefix(
            **{"daemon.port": 7900, "daemon.index_path": str(live_index)}))
        with self.assertRaises(harness_memory.LiveDataRefusedError):
            harness_memory.daemon_port()
        with self.assertRaises(harness_memory.LiveDataRefusedError):
            harness_memory.index_path()


class AScratchVaultIsAllowed(_Fixture):
    def test_scratch_vault_index_and_port(self) -> None:
        dev_index = self.root / "dev-state" / "index.db"
        os.environ["AGENTM_HOME"] = str(self.worktree)
        os.environ["AGENTM_INSTALL_PREFIX"] = str(self.dev_prefix(
            **{"daemon.port": 17999, "daemon.index_path": str(dev_index)}))
        self.assertEqual(harness_memory.vault_path(), self.scratch)
        self.assertEqual(harness_memory.daemon_port(), 17999)
        self.assertEqual(harness_memory.index_path(), dev_index)

    def test_through_an_export_and_the_state_dir(self) -> None:
        os.environ["AGENTM_HOME"] = str(self.worktree)
        os.environ["MEMORY_ROOT"] = str(self.scratch)
        os.environ["AGENTM_STATE_DIR"] = str(self.root / "dev-state")
        os.environ["AGENTM_INSTALL_PREFIX"] = str(self.dev_prefix(**{"daemon.port": 17999}))
        self.assertEqual(harness_memory.memory_root(), self.scratch)
        self.assertEqual(harness_memory.index_path(), self.root / "dev-state" / "index.db")
        p = self.cli("vault", AGENTM_HOME=str(self.worktree), MEMORY_ROOT=str(self.scratch))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(Path(p.stdout.strip()), self.scratch)


class InstalledModeIsUntouched(_Fixture):
    def test_no_agentm_home(self) -> None:
        self.assertEqual(harness_memory.vault_path(), self.live_vault)
        self.assertEqual(harness_memory.daemon_port(), 7821)
        harness_memory.index_path()

    def test_agentm_home_on_a_release(self) -> None:
        os.environ["AGENTM_HOME"] = str(self.release)
        self.assertEqual(harness_memory.vault_path(), self.live_vault)
        self.assertEqual(harness_memory.daemon_port(), 7821)
        p = self.cli("vault", AGENTM_HOME=str(self.release))
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_no_live_install_nothing_to_protect(self) -> None:
        (self.home / ".claude" / ".agentm-config.json").unlink()
        os.environ["AGENTM_HOME"] = str(self.worktree)
        os.environ["MEMORY_ROOT"] = str(self.scratch)
        self.assertEqual(harness_memory.memory_root(), self.scratch)
        self.assertEqual(harness_memory.daemon_port(), 7821)


if __name__ == "__main__":
    unittest.main()
