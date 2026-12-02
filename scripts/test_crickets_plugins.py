#!/usr/bin/env python3
"""Tests for crickets_plugins.py: agentm finds a crickets plugin where a host
installed it (crickets task 107).

Every case runs in a scratch HOME with no CLAUDE_CONFIG_DIR, so the real
~/.claude and ~/.gemini are never read. The fixtures stand in for:
  - a GitHub marketplace (installPath recorded in installed_plugins.json);
  - a folder marketplace, which this Mac uses until agentm task 211 (Claude
    Code loads the plugin from the folder; its installed_plugins.json record
    is an old cache copy);
  - Antigravity's copies under ~/.gemini/config/plugins.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("crickets_plugins_under_test", HERE / "crickets_plugins.py")
cp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cp)


class Hosts(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        env["HOME"] = str(self.home)
        for p in (mock.patch.dict(os.environ, env, clear=True),
                  mock.patch.object(Path, "home", return_value=self.home)):
            p.start()
            self.addCleanup(p.stop)
        self.plugins = self.home / ".claude" / "plugins"
        self.plugins.mkdir(parents=True)

    def plugin(self, root: Path, *files: str) -> Path:
        for f in files:
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            (root / f).write_text("# stub\n", encoding="utf-8")
        root.mkdir(parents=True, exist_ok=True)
        return root

    def marketplace(self, source: dict) -> None:
        (self.plugins / "known_marketplaces.json").write_text(
            json.dumps({"crickets": {"source": source, "installLocation": "x"}}))

    def installed(self, **paths: Path) -> None:
        (self.plugins / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {
            f"{name}@crickets": [{"scope": "user", "installPath": str(path), "version": "1.0.0"}]
            for name, path in paths.items()}}))

    def folder_marketplace(self, *names: str) -> Path:
        root = self.home / "crickets-live" / "dist" / "claude-code"
        (root / ".claude-plugin").mkdir(parents=True)
        (root / ".claude-plugin" / "marketplace.json").write_text(json.dumps({
            "name": "crickets",
            "plugins": [{"name": n, "source": f"./plugins/{n}"} for n in names]}))
        self.marketplace({"source": "directory", "path": str(root)})
        return root

    def agy(self, name: str, *files: str) -> Path:
        d = self.plugin(self.home / ".gemini" / "config" / "plugins" / name, "plugin.json", *files)
        return d


class TheRecordedPath(Hosts):
    def test_a_github_marketplace_uses_the_recorded_install_path(self):
        rec = self.plugin(self.plugins / "cache" / "crickets" / "tokens" / "0.10.1", "scripts/analyzer.py")
        self.marketplace({"source": "github", "repo": "alexherrero/crickets", "ref": "stable"})
        self.installed(tokens=rec)
        self.assertEqual(cp.find("tokens", "scripts/analyzer.py"), rec / "scripts/analyzer.py")

    def test_a_stale_cached_version_is_never_picked(self):
        # A newer and an older version sit in the cache; the record names neither.
        rec = self.plugin(self.plugins / "cache" / "crickets" / "obsidian-vault" / "0.4.2",
                          "scripts/storage_vault.py")
        self.plugin(self.plugins / "cache" / "crickets" / "obsidian-vault" / "0.9.0", "scripts/storage_vault.py")
        self.plugin(self.plugins / "cache" / "crickets" / "obsidian-vault" / "0.3.4", "scripts/storage_vault.py")
        self.marketplace({"source": "github", "repo": "alexherrero/crickets", "ref": "stable"})
        self.installed(**{"obsidian-vault": rec})
        self.assertEqual(cp.plugin_dirs("obsidian-vault"), [rec])

    def test_a_folder_marketplace_uses_the_folder_not_the_old_record(self):
        # This Mac until 211: the record says cache/0.3.4; Claude Code loads the folder.
        stale = self.plugin(self.plugins / "cache" / "crickets" / "obsidian-vault" / "0.3.4",
                            "scripts/storage_vault.py")
        root = self.folder_marketplace("obsidian-vault")
        live = self.plugin(root / "plugins" / "obsidian-vault", "scripts/storage_vault.py")
        self.installed(**{"obsidian-vault": stale})
        self.assertEqual(cp.find("obsidian-vault", "scripts/storage_vault.py"),
                         live.resolve() / "scripts/storage_vault.py")

    def test_a_folder_marketplace_entry_with_an_object_source_uses_the_record(self):
        root = self.folder_marketplace()
        (root / ".claude-plugin" / "marketplace.json").write_text(json.dumps({"plugins": [
            {"name": "x", "source": {"source": "github", "repo": "o/r"}}]}))
        rec = self.plugin(self.plugins / "cache" / "crickets" / "x" / "1.0.0")
        self.installed(x=rec)
        self.assertEqual(cp.claude_dir("x"), rec)

    def test_a_folder_marketplace_honours_plugin_root(self):
        root = self.folder_marketplace()
        (root / ".claude-plugin" / "marketplace.json").write_text(json.dumps({
            "metadata": {"pluginRoot": "./plugins"},
            "plugins": [{"name": "wiki", "source": "wiki"}]}))
        live = self.plugin(root / "plugins" / "wiki")
        self.assertEqual(cp.claude_dir("wiki"), live.resolve())

    def test_a_folder_marketplace_with_an_absolute_source(self):
        elsewhere = self.plugin(self.home / "elsewhere" / "tokens")
        root = self.folder_marketplace()
        (root / ".claude-plugin" / "marketplace.json").write_text(json.dumps({
            "plugins": [{"name": "tokens", "source": str(elsewhere)}]}))
        self.assertEqual(cp.claude_dir("tokens"), elsewhere.resolve())

    def test_a_folder_marketplace_without_the_plugin_is_none_for_claude(self):
        self.folder_marketplace("tokens")
        self.assertIsNone(cp.claude_dir("wiki"))

    def test_claude_comes_before_antigravity(self):
        rec = self.plugin(self.plugins / "cache" / "crickets" / "wiki" / "1.0.2", "scripts/wiki_watch_cycle.py")
        self.marketplace({"source": "github", "repo": "alexherrero/crickets"})
        self.installed(wiki=rec)
        agy = self.agy("wiki", "scripts/wiki_watch_cycle.py")
        self.assertEqual(cp.plugin_dirs("wiki"), [rec, agy])
        self.assertEqual(cp.find("wiki", "scripts/wiki_watch_cycle.py"), rec / "scripts/wiki_watch_cycle.py")

    def test_antigravity_alone(self):
        agy = self.agy("tokens", "scripts/event_log.py")
        self.assertEqual(cp.find("tokens", "scripts/event_log.py"), agy / "scripts/event_log.py")

    def test_a_file_only_antigravity_has(self):
        rec = self.plugin(self.plugins / "cache" / "crickets" / "tokens" / "0.8.2", "scripts/analyzer.py")
        self.marketplace({"source": "github", "repo": "alexherrero/crickets"})
        self.installed(tokens=rec)
        agy = self.agy("tokens", "scripts/handoff_pack.py")
        self.assertEqual(cp.find("tokens", "scripts/handoff_pack.py"), agy / "scripts/handoff_pack.py")

    def test_a_record_whose_folder_is_gone_is_skipped(self):
        self.marketplace({"source": "github", "repo": "alexherrero/crickets"})
        self.installed(tokens=self.home / "gone")
        self.assertEqual(cp.plugin_dirs("tokens"), [])

    def test_the_config_dir_moves_claude_codes_records(self):
        cfg = self.home / "cfg"
        (cfg / "plugins").mkdir(parents=True)
        rec = self.plugin(self.home / "rec" / "tokens", "scripts/analyzer.py")
        (cfg / "plugins" / "known_marketplaces.json").write_text(
            json.dumps({"crickets": {"source": {"source": "github", "repo": "o/n"}}}))
        (cfg / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"plugins": {"tokens@crickets": [{"installPath": str(rec)}]}}))
        os.environ["CLAUDE_CONFIG_DIR"] = str(cfg)
        self.assertEqual(cp.claude_dir("tokens"), rec)

    def test_odd_json_is_read_as_nothing(self):
        for known, installed in (("[]", "[]"), ('{"crickets": 3}', '{"plugins": {"tokens@crickets": "x"}}'),
                                 ('{"crickets": {"source": {"source": "directory", "path": 5}}}', "{}")):
            with self.subTest(known=known):
                (self.plugins / "known_marketplaces.json").write_text(known)
                (self.plugins / "installed_plugins.json").write_text(installed)
                self.assertEqual(cp.plugin_dirs("tokens"), [])


class AMissingPlugin(Hosts):
    def test_is_named_with_the_fix(self):
        msg = cp.missing("tokens", "scripts/analyzer.py")
        self.assertIn("crickets plugin tokens is not installed", msg)
        self.assertIn("claude plugin install tokens@crickets", msg)

    def test_an_installed_plugin_without_the_file_says_which(self):
        agy = self.agy("maintenance")
        msg = cp.missing("maintenance", "scripts/content_refresh.py")
        self.assertIn("has no scripts/content_refresh.py", msg)
        self.assertIn(str(agy), msg)

    def test_the_cli(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(cp.main(["find", "tokens", "scripts/analyzer.py"]), 1)
            self.assertEqual(cp.main(["dir", "tokens"]), 1)
            self.assertEqual(cp.main([]), 2)
        self.assertIn("not installed", err.getvalue())
        agy = self.agy("tokens", "scripts/analyzer.py")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cp.main(["dir", "tokens"]), 0)
        self.assertEqual(out.getvalue().strip(), str(agy))


class TheCallers(Hosts):
    """Each agentm runtime lookup of crickets goes through this module."""

    def test_no_runtime_file_names_a_crickets_clone_or_the_plugin_cache(self):
        import subprocess
        root = HERE.parent
        files = ["scripts/backend_selection.py", "scripts/docs_drift_job.py",
                 "scripts/machinery_doctor.py", "scripts/runner/aggregator.py",
                 "harness/skills/console/scripts/console.py",
                 *(f"scripts/control_plane/{n}.py" for n in ("board_sync", "dispatch", "grade", "handoff"))]
        for rel in files:
            text = (root / rel).read_text(encoding="utf-8")
            with self.subTest(file=rel):
                self.assertNotIn('"Antigravity" / "crickets"', text)
                self.assertNotIn('"cache" / "crickets"', text)
                self.assertNotIn('/ "crickets" / "src"', text)
                self.assertIn("crickets_plugins", text)

    def test_the_aggregator_names_the_missing_tokens_plugin(self):
        spec = importlib.util.spec_from_file_location("aggregator_cp_test", HERE / "runner" / "aggregator.py")
        agg = importlib.util.module_from_spec(spec)
        sys.modules.pop("agentm_crickets_plugins", None)
        self.addCleanup(sys.modules.pop, "agentm_crickets_plugins", None)
        spec.loader.exec_module(agg)
        os.environ["CRICKETS_SCRIPTS_DIR"] = ""
        with self.assertRaises(RuntimeError) as cm:
            agg.build_rollup([], self.home / "rollup.db")
        self.assertIn("crickets plugin tokens is not installed", str(cm.exception))

    def test_the_vault_backend_reads_the_installed_plugin(self):
        spec = importlib.util.spec_from_file_location("backend_selection_cp_test", HERE / "backend_selection.py")
        bs = importlib.util.module_from_spec(spec)
        sys.modules.pop("agentm_crickets_plugins", None)
        self.addCleanup(sys.modules.pop, "agentm_crickets_plugins", None)
        spec.loader.exec_module(bs)
        os.environ.pop("OBSIDIAN_VAULT_SCRIPTS", None)
        root = self.folder_marketplace("obsidian-vault")
        live = self.plugin(root / "plugins" / "obsidian-vault", "scripts/storage_vault.py")
        self.plugin(self.plugins / "cache" / "crickets" / "obsidian-vault" / "0.3.4", "scripts/storage_vault.py")
        self.assertEqual(list(bs._vault_plugin_candidates()), [live.resolve() / "scripts"])
        self.assertEqual(bs._vault_plugin_scripts_dir(), live.resolve() / "scripts")


if __name__ == "__main__":
    unittest.main()
