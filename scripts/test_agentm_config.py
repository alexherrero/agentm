#!/usr/bin/env python3
"""Unit tests for scripts/agentm_config.py — stdlib unittest.

Run directly:

    python3 -m unittest scripts.test_agentm_config

Or:

    python3 scripts/test_agentm_config.py

Covers (per v4.5.1 task 3 verification):
  - --vault-path with existing directory writes the field + rc=0
  - --vault-path with nonexistent directory refuses + rc=2
  - --get vault_path after a successful write returns the path + rc=0
  - --list emits the full JSON
  - --unset vault_path clears the field + rc=0
  - --get on missing config returns rc=1 silently
  - atomic write contract — partial writes don't corrupt existing config
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
import warnings
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import agentm_config as ac  # noqa: E402


def _capture_main(argv: list[str]) -> tuple[int, str, str]:
    """Invoke `ac.main(argv)`, returning (rc, stdout, stderr).

    ResourceWarning is suppressed for the duration of the call. `redirect_stderr`
    swaps the process-wide stream, so a cyclic-GC finalization that happens to
    fire while `ac.main` is running writes into the same buffer — and CPython
    reports such a warning against whatever frame was executing at collection
    time, not against the object's origin, so it can never be attributed to the
    code under test. Filtering it here is what lets every caller keep asserting
    `err == ""` exactly, rather than loosening to a substring check that a
    genuine new diagnostic could slip past.

    Concretely: `health/test_week1_retrieval_experiment.py` leaked seven sqlite
    connections from `SearchDaemon`, that module sorts ahead of this one under
    `unittest discover`, and the collection landed inside this call — failing
    `test_notify_enabled_absent_by_default` on macOS/Python 3.14 (3.13+ added
    `ResourceWarning: unclosed database`; Linux CI runs the suite on 3.11 and
    never saw it). Releasing that connection is a separate fix, in flight as of
    this commit. This guard is the part that belongs here: whether some other
    module leaks a handle is not something a config test can police, and it
    should not be able to decide whether one passes.
    """
    out, err = io.StringIO(), io.StringIO()
    with warnings.catch_warnings():
        # Inserted at the front of the filter list — every other category keeps
        # whatever behavior the test runner configured and still reaches `err`.
        warnings.simplefilter("ignore", ResourceWarning)
        with redirect_stdout(out), redirect_stderr(err):
            rc = ac.main(argv)
    return rc, out.getvalue(), err.getvalue()


class _ClearEnv:
    """Context manager: set + unset env vars cleanly across the test."""

    def __init__(self, set_vars: dict | None = None, unset_keys: list[str] | None = None):
        self.set_vars = set_vars or {}
        self.unset_keys = unset_keys or []
        self._saved: dict[str, str | None] = {}

    def __enter__(self):
        for k in list(self.set_vars.keys()) + self.unset_keys:
            self._saved[k] = os.environ.get(k)
        for k in self.unset_keys:
            os.environ.pop(k, None)
        for k, v in self.set_vars.items():
            os.environ[k] = v
        return self

    def __exit__(self, *exc):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class TestAgentmConfig(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="agentm-config-cli-test-")
        self.prefix = Path(self.tmp) / "prefix"
        self.prefix.mkdir(parents=True, exist_ok=True)
        # Sandbox AGENTM_INSTALL_PREFIX so we never touch the operator's
        # real ~/.claude/.
        self.env = _ClearEnv(set_vars={"AGENTM_INSTALL_PREFIX": str(self.prefix)})
        self.env.__enter__()

    def tearDown(self) -> None:
        self.env.__exit__(None, None, None)
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *argv: str) -> tuple[int, str, str]:
        """Invoke ac.main(argv) capturing stdout + stderr."""
        return _capture_main(list(argv))

    def test_the_restated_merge_switch_is_written_refused_and_idempotent(self) -> None:
        # Task 178 step 8: the night merges restated rules only once this is on.
        rc, out, err = self._run("--restated-merge-enabled", "true")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertIs(config["daemon.restated_merge_enabled"], True)
        rc, out, _err = self._run("--restated-merge-enabled", "true")
        self.assertEqual((rc, out), (0, ""), "an unchanged switch writes nothing")
        rc, _out, err = self._run("--restated-merge-enabled", "maybe")
        self.assertEqual(rc, 2)
        self.assertIn("restated_merge_enabled", err)

    def test_the_idea_judge_switch_is_written_refused_and_idempotent(self) -> None:
        # Task 192 step 5: the night's idea judge writes only once this is on.
        rc, out, err = self._run("--idea-judge-enabled", "true")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertIs(config["daemon.idea_judge_enabled"], True)
        rc, out, _err = self._run("--idea-judge-enabled", "true")
        self.assertEqual((rc, out), (0, ""), "an unchanged switch writes nothing")
        rc, _out, err = self._run("--idea-judge-enabled", "maybe")
        self.assertEqual(rc, 2)
        self.assertIn("idea_judge_enabled", err)

    def test_the_people_email_evidence_switch_is_written_refused_and_idempotent(self) -> None:
        # Task 179 step 7: a mail thread counts as shared work only once this is on.
        rc, out, err = self._run("--people-email-evidence-enabled", "true")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertIs(config["daemon.people_email_evidence_enabled"], True)
        rc, out, _err = self._run("--people-email-evidence-enabled", "true")
        self.assertEqual((rc, out), (0, ""), "an unchanged switch writes nothing")
        rc, _out, err = self._run("--people-email-evidence-enabled", "maybe")
        self.assertEqual(rc, 2)
        self.assertIn("people_email_evidence_enabled", err)

    def test_the_task_mover_switch_is_written_refused_and_idempotent(self) -> None:
        # Task 177: the night moves closed tasks only once this is on.
        rc, out, err = self._run("--task-mover-enabled", "true")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertIs(config["daemon.task_mover_enabled"], True)
        rc, out, _err = self._run("--task-mover-enabled", "true")
        self.assertEqual((rc, out), (0, ""), "an unchanged switch writes nothing")
        rc, _out, err = self._run("--task-mover-enabled", "maybe")
        self.assertEqual(rc, 2)
        self.assertIn("task_mover_enabled", err)

    # -----------------------------------------------------------------------
    # --vault-path: happy path + validation + idempotency
    # -----------------------------------------------------------------------

    def test_set_vault_path_writes_field_rc0(self) -> None:
        vault = Path(self.tmp) / "my-vault"
        vault.mkdir()
        rc, out, err = self._run("--vault-path", str(vault))
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        # V5-7: written to plugin-namespaced key, not the legacy flat key.
        self.assertEqual(config[ac._PLUGIN_VAULT_PATH_KEY], str(vault.resolve()))
        self.assertEqual(config["storage.backend"], "vault")
        self.assertEqual(config["schema_version"], 2)
        # Legacy flat key must NOT be written by the new code path.
        self.assertNotIn("vault_path", config)

    @unittest.skipIf(os.name == "nt", "a symlink needs privileges on Windows")
    def test_a_config_that_is_a_link_stays_one(self) -> None:
        # A config kept in a dotfiles repo: the write lands in the file, the link stays.
        kept = Path(self.tmp) / "dotfiles" / "agentm-config.json"
        kept.parent.mkdir()
        kept.write_text(json.dumps({"schema_version": 2, "daemon.port": 7999}))
        (self.prefix / ".agentm-config.json").symlink_to(kept)
        vault = Path(self.tmp) / "my-vault"
        vault.mkdir()
        rc, _out, err = self._run("--vault-path", str(vault))
        self.assertEqual(rc, 0, err)
        self.assertTrue((self.prefix / ".agentm-config.json").is_symlink())
        config = json.loads(kept.read_text())
        self.assertEqual((config["daemon.port"], config[ac._PLUGIN_VAULT_PATH_KEY]), (7999, str(vault.resolve())))

    def test_set_vault_path_refuses_nonexistent_dir(self) -> None:
        rc, out, err = self._run("--vault-path", "/no/such/dir/at/all")
        self.assertEqual(rc, 2)
        self.assertIn("not an existing directory", err)
        # Config file MUST NOT have been written on refusal.
        self.assertFalse((self.prefix / ".agentm-config.json").is_file())

    def test_set_vault_path_refuses_file_not_dir(self) -> None:
        file_path = Path(self.tmp) / "not-a-dir.txt"
        file_path.write_text("hi", encoding="utf-8")
        rc, out, err = self._run("--vault-path", str(file_path))
        self.assertEqual(rc, 2)
        self.assertIn("not an existing directory", err)

    def test_set_vault_path_idempotent_on_same_value(self) -> None:
        vault = Path(self.tmp) / "vault"
        vault.mkdir()
        rc1, _, _ = self._run("--vault-path", str(vault))
        # Capture mtime after first write
        mtime1 = (self.prefix / ".agentm-config.json").stat().st_mtime_ns
        # Re-run with same value
        rc2, _, _ = self._run("--vault-path", str(vault))
        mtime2 = (self.prefix / ".agentm-config.json").stat().st_mtime_ns
        self.assertEqual(rc1, 0)
        self.assertEqual(rc2, 0)
        # mtime unchanged → no re-write happened
        self.assertEqual(mtime1, mtime2)

    # Skipped on Windows: os.path.expanduser uses USERPROFILE, not HOME, so
    # the env-override pattern is POSIX-only. Production --vault-path delegates
    # to os.path.expanduser() which handles the platform difference correctly.
    @unittest.skipIf(os.name == "nt", "tilde-via-HOME override is POSIX-only test setup")
    def test_set_vault_path_expands_tilde(self) -> None:
        vault = Path(self.tmp) / "tilde-vault"
        vault.mkdir()
        with _ClearEnv(set_vars={
            "AGENTM_INSTALL_PREFIX": str(self.prefix),
            "HOME": self.tmp,
        }):
            rc, _, _ = self._run("--vault-path", "~/tilde-vault")
        self.assertEqual(rc, 0)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        # V5-7: plugin-namespaced key, not legacy flat key.
        self.assertEqual(config[ac._PLUGIN_VAULT_PATH_KEY], str(vault.resolve()))

    # -----------------------------------------------------------------------
    # --get
    # -----------------------------------------------------------------------

    def test_get_after_write_returns_value(self) -> None:
        vault = Path(self.tmp) / "v"
        vault.mkdir()
        self._run("--vault-path", str(vault))
        rc, out, _ = self._run("--get", "vault_path")
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), str(vault.resolve()))

    def test_get_missing_field_rc1_silent(self) -> None:
        # Write a config without vault_path
        (self.prefix / ".agentm-config.json").write_text(
            json.dumps({"schema_version": 2, "mode": "source"}), encoding="utf-8",
        )
        rc, out, err = self._run("--get", "vault_path")
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "")

    def test_get_no_config_file_rc1_silent(self) -> None:
        rc, out, err = self._run("--get", "vault_path")
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "")

    def test_read_config_non_utf8_returns_none(self) -> None:
        # A non-UTF-8 config (a Windows editor's UTF-16/BOM save) is "malformed"
        # per the _read_config contract. read_text(utf-8) raises UnicodeDecodeError
        # — a ValueError, not an OSError/JSONDecodeError — so a guard naming only
        # those two leaks it and crashes the CLI instead of staying rc1-silent.
        (self.prefix / ".agentm-config.json").write_bytes(
            b'\xff\xfe{"vault_path": "/v"}',
        )
        self.assertIsNone(ac._read_config(self.prefix))
        rc, out, err = self._run("--get", "vault_path")
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "")

    # -----------------------------------------------------------------------
    # --list
    # -----------------------------------------------------------------------

    def test_list_dumps_full_config(self) -> None:
        payload = {
            "schema_version": 2,
            "mode": "source",
            "vault_path": str(Path(self.tmp)),
            "harness_version": "v4.5.1",
        }
        (self.prefix / ".agentm-config.json").write_text(
            json.dumps(payload), encoding="utf-8",
        )
        rc, out, _ = self._run("--list")
        self.assertEqual(rc, 0)
        parsed = json.loads(out)
        self.assertEqual(parsed, payload)

    def test_list_no_config_rc1(self) -> None:
        rc, out, _ = self._run("--list")
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")

    # -----------------------------------------------------------------------
    # --unset
    # -----------------------------------------------------------------------

    def test_unset_removes_field_rc0(self) -> None:
        vault = Path(self.tmp) / "v"
        vault.mkdir()
        self._run("--vault-path", str(vault))
        rc, _, _ = self._run("--unset", "vault_path")
        self.assertEqual(rc, 0)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        # V5-7: both the plugin-namespaced key and the legacy flat key must be absent.
        self.assertNotIn(ac._PLUGIN_VAULT_PATH_KEY, config)
        self.assertNotIn("vault_path", config)

    # V5-7 backward-compat: --get vault_path reads legacy flat key when plugin key absent.
    def test_get_vault_path_reads_legacy_flat_key(self) -> None:
        (self.prefix / ".agentm-config.json").write_text(
            json.dumps({"schema_version": 2, "vault_path": "/some/path"}), encoding="utf-8",
        )
        rc, out, _ = self._run("--get", "vault_path")
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "/some/path")

    # V5-7 backward-compat: --unset vault_path also clears legacy flat key.
    def test_unset_vault_path_clears_both_keys(self) -> None:
        (self.prefix / ".agentm-config.json").write_text(
            json.dumps({
                "schema_version": 2,
                ac._PLUGIN_VAULT_PATH_KEY: "/p",
                "vault_path": "/l",
            }),
            encoding="utf-8",
        )
        rc, _, _ = self._run("--unset", "vault_path")
        self.assertEqual(rc, 0)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertNotIn(ac._PLUGIN_VAULT_PATH_KEY, config)
        self.assertNotIn("vault_path", config)

    # V5-7: --unset vault_path on legacy-only config returns rc=0 + clears it.
    def test_unset_vault_path_clears_legacy_only(self) -> None:
        (self.prefix / ".agentm-config.json").write_text(
            json.dumps({"schema_version": 2, "vault_path": "/legacy"}),
            encoding="utf-8",
        )
        rc, _, _ = self._run("--unset", "vault_path")
        self.assertEqual(rc, 0)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertNotIn("vault_path", config)
        self.assertNotIn(ac._PLUGIN_VAULT_PATH_KEY, config)

    def test_unset_missing_field_rc1_silent(self) -> None:
        (self.prefix / ".agentm-config.json").write_text(
            json.dumps({"schema_version": 2}), encoding="utf-8",
        )
        rc, out, err = self._run("--unset", "vault_path")
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "")

    def test_unset_no_config_rc1_silent(self) -> None:
        rc, _, _ = self._run("--unset", "vault_path")
        self.assertEqual(rc, 1)

    def test_unset_schema_version_refused(self) -> None:
        (self.prefix / ".agentm-config.json").write_text(
            json.dumps({"schema_version": 2, "vault_path": "/v"}), encoding="utf-8",
        )
        rc, _, err = self._run("--unset", "schema_version")
        self.assertEqual(rc, 2)
        self.assertIn("structural field", err)

    # -----------------------------------------------------------------------
    # Install prefix resolution
    # -----------------------------------------------------------------------

    def test_install_prefix_cli_arg_overrides_env(self) -> None:
        other = Path(self.tmp) / "other-prefix"
        other.mkdir()
        vault = Path(self.tmp) / "v"
        vault.mkdir()
        rc, _, _ = self._run(
            "--install-prefix", str(other),
            "--vault-path", str(vault),
        )
        self.assertEqual(rc, 0)
        # Should write into the CLI-specified prefix, NOT the env-set one
        self.assertTrue((other / ".agentm-config.json").is_file())
        self.assertFalse((self.prefix / ".agentm-config.json").is_file())

    # -----------------------------------------------------------------------
    # Mutual exclusion
    # -----------------------------------------------------------------------

    def test_no_operation_required(self) -> None:
        # With required=True on the mutually-exclusive group, argparse exits 2
        with self.assertRaises(SystemExit) as ctx:
            with redirect_stderr(io.StringIO()):
                ac.main([])
        self.assertEqual(ctx.exception.code, 2)

    def test_mutually_exclusive_ops_refused(self) -> None:
        with self.assertRaises(SystemExit) as ctx:
            with redirect_stderr(io.StringIO()):
                ac.main(["--get", "vault_path", "--list"])
        self.assertEqual(ctx.exception.code, 2)

    # -----------------------------------------------------------------------
    # Round-trip: write → get → list → unset → get
    # -----------------------------------------------------------------------

    def test_round_trip(self) -> None:
        vault = Path(self.tmp) / "rt-vault"
        vault.mkdir()
        rc, _, _ = self._run("--vault-path", str(vault))
        self.assertEqual(rc, 0)

        # --get vault_path reads the plugin-namespaced key (V5-7 backward-compat alias).
        rc, out, _ = self._run("--get", "vault_path")
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), str(vault.resolve()))

        rc, out, _ = self._run("--list")
        self.assertEqual(rc, 0)
        parsed = json.loads(out)
        # V5-7: plugin-namespaced key in the config; legacy flat key absent.
        self.assertEqual(parsed[ac._PLUGIN_VAULT_PATH_KEY], str(vault.resolve()))
        self.assertNotIn("vault_path", parsed)
        self.assertEqual(parsed["schema_version"], 2)

        rc, _, _ = self._run("--unset", "vault_path")
        self.assertEqual(rc, 0)

        rc, _, _ = self._run("--get", "vault_path")
        self.assertEqual(rc, 1)

    # Skipped on Windows: os.chmod only toggles the read-only attribute
    # there, not POSIX owner/group/other bits — nothing meaningful to assert.
    @unittest.skipIf(os.name == "nt", "POSIX permission bits only")
    def test_write_config_sets_owner_only_permissions(self) -> None:
        vault = Path(self.tmp) / "perm-vault"
        vault.mkdir()
        rc, _, _ = self._run("--vault-path", str(vault))
        self.assertEqual(rc, 0)
        mode = (self.prefix / ".agentm-config.json").stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)

    @unittest.skipIf(os.name == "nt", "POSIX permission bits only")
    def test_the_temporary_file_is_private_before_anything_is_written(self) -> None:
        seen = []

        def opened(fd, *args, **kwargs):
            st = os.fstat(fd)
            names = [p for p in self.prefix.iterdir() if p.stat().st_ino == st.st_ino]
            seen.append((st.st_mode & 0o777, st.st_size, names[0].name))
            return real(fd, *args, **kwargs)

        real, was = os.fdopen, os.umask(0)  # the loosest umask there is
        try:
            with mock.patch.object(ac.os, "fdopen", opened):
                for i in range(2):
                    ac._write_config(self.prefix, {"i": i})
        finally:
            os.umask(was)
        self.assertEqual([(mode, size) for mode, size, _ in seen], [(0o600, 0)] * 2)
        self.assertNotEqual(seen[0][2], seen[1][2], "the name can be guessed")
        self.assertEqual([p.name for p in self.prefix.iterdir()], [".agentm-config.json"])

    def test_a_write_that_fails_leaves_the_settings_and_no_other_file(self) -> None:
        path = ac._write_config(self.prefix, {"kept": 1})
        before = path.read_bytes()
        with mock.patch.object(ac.os, "replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                ac._write_config(self.prefix, {"kept": 2})
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual([p.name for p in self.prefix.iterdir()], [path.name])


class TestStateMode(unittest.TestCase):
    """Hardening I #44 task 4: the `--state-mode` setter — the post-install /
    `/setup` way to opt a machine into repo-local (vault-less) harness state, or
    back to vault-resident, without re-running the installer (DC-8)."""

    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="agentm-config-statemode-test-")
        self.prefix = Path(self.tmp) / "prefix"
        self.prefix.mkdir(parents=True, exist_ok=True)
        self.env = _ClearEnv(set_vars={"AGENTM_INSTALL_PREFIX": str(self.prefix)})
        self.env.__enter__()

    def tearDown(self) -> None:
        self.env.__exit__(None, None, None)
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *argv: str) -> tuple[int, str, str]:
        return _capture_main(list(argv))

    def test_set_state_mode_local_writes_field_rc0(self) -> None:
        rc, out, err = self._run("--state-mode", "local")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertEqual(config["state_mode"], "local")
        self.assertEqual(config["schema_version"], 2)
        self.assertEqual(out.strip(), "state_mode = local")

    def test_set_state_mode_backend_writes_field_rc0(self) -> None:
        rc, out, err = self._run("--state-mode", "backend")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertEqual(config["state_mode"], "backend")
        self.assertEqual(out.strip(), "state_mode = backend")

    def test_set_state_mode_vault_normalizes_to_backend(self) -> None:
        """LC-5: --state-mode vault is accepted but written as 'backend' (deprecated alias)."""
        rc, out, err = self._run("--state-mode", "vault")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertEqual(config["state_mode"], "backend")
        self.assertEqual(out.strip(), "state_mode = backend")

    def test_set_state_mode_rejects_invalid(self) -> None:
        # argparse `choices` rejects at parse time → SystemExit(2), no write.
        with self.assertRaises(SystemExit) as ctx:
            with redirect_stderr(io.StringIO()):
                ac.main(["--state-mode", "bogus"])
        self.assertEqual(ctx.exception.code, 2)
        self.assertFalse((self.prefix / ".agentm-config.json").is_file())

    def test_set_state_mode_idempotent_on_same_value(self) -> None:
        rc1, _, _ = self._run("--state-mode", "local")
        mtime1 = (self.prefix / ".agentm-config.json").stat().st_mtime_ns
        rc2, _, _ = self._run("--state-mode", "local")
        mtime2 = (self.prefix / ".agentm-config.json").stat().st_mtime_ns
        self.assertEqual(rc1, 0)
        self.assertEqual(rc2, 0)
        self.assertEqual(mtime1, mtime2)

    def test_set_state_mode_preserves_vault_path(self) -> None:
        # Setting state_mode must not clobber a pre-existing vault_path.
        vault = Path(self.tmp) / "coexist-vault"
        vault.mkdir()
        self._run("--vault-path", str(vault))
        rc, _, err = self._run("--state-mode", "local")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        # V5-7: plugin-namespaced key preserved by --state-mode.
        self.assertEqual(config[ac._PLUGIN_VAULT_PATH_KEY], str(vault.resolve()))
        self.assertEqual(config["state_mode"], "local")

    def test_state_mode_round_trips_via_get(self) -> None:
        self._run("--state-mode", "local")
        rc, out, _ = self._run("--get", "state_mode")
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "local")

    def test_state_mode_mutually_exclusive_with_vault_path(self) -> None:
        vault = Path(self.tmp) / "v"
        vault.mkdir()
        with self.assertRaises(SystemExit) as ctx:
            with redirect_stderr(io.StringIO()):
                ac.main(["--state-mode", "local", "--vault-path", str(vault)])
        self.assertEqual(ctx.exception.code, 2)


class TestStorageBackend(unittest.TestCase):
    """V5-1 part 5 task 1: the `--storage-backend` setter — writes the literal flat
    `storage.backend` key the selection resolver reads. Validates non-empty only
    (NOT against the registry): fail-loud philosophy requires being able to
    configure an as-yet-uninstalled backend."""

    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="agentm-config-storage-test-")
        self.prefix = Path(self.tmp) / "prefix"
        self.prefix.mkdir(parents=True, exist_ok=True)
        self.env = _ClearEnv(set_vars={"AGENTM_INSTALL_PREFIX": str(self.prefix)})
        self.env.__enter__()

    def tearDown(self) -> None:
        self.env.__exit__(None, None, None)
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *argv: str) -> tuple[int, str, str]:
        return _capture_main(list(argv))

    def test_set_storage_backend_writes_flat_key_rc0(self) -> None:
        rc, out, err = self._run("--storage-backend", "device-local")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        # Literal flat key, dot in the name — NOT a nested object.
        self.assertEqual(config["storage.backend"], "device-local")
        self.assertEqual(config["schema_version"], 2)
        self.assertEqual(out.strip(), "storage.backend = device-local")

    def test_set_storage_backend_accepts_uninstalled_name(self) -> None:
        # No registry validation — an as-yet-uninstalled backend is configurable.
        rc, _, err = self._run("--storage-backend", "some-future-plugin")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertEqual(config["storage.backend"], "some-future-plugin")

    def test_set_storage_backend_refuses_empty(self) -> None:
        rc, _, err = self._run("--storage-backend", "   ")
        self.assertEqual(rc, 2)
        self.assertIn("non-empty", err)
        self.assertFalse((self.prefix / ".agentm-config.json").is_file())

    def test_set_storage_backend_idempotent_on_same_value(self) -> None:
        rc1, _, _ = self._run("--storage-backend", "vault")
        mtime1 = (self.prefix / ".agentm-config.json").stat().st_mtime_ns
        rc2, _, _ = self._run("--storage-backend", "vault")
        mtime2 = (self.prefix / ".agentm-config.json").stat().st_mtime_ns
        self.assertEqual(rc1, 0)
        self.assertEqual(rc2, 0)
        self.assertEqual(mtime1, mtime2)

    def test_set_storage_backend_preserves_vault_path(self) -> None:
        vault = Path(self.tmp) / "coexist-vault"
        vault.mkdir()
        self._run("--vault-path", str(vault))
        rc, _, err = self._run("--storage-backend", "vault")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        # V5-7: plugin-namespaced key preserved by --storage-backend.
        self.assertEqual(config[ac._PLUGIN_VAULT_PATH_KEY], str(vault.resolve()))
        self.assertEqual(config["storage.backend"], "vault")

    def test_storage_backend_round_trips_via_get(self) -> None:
        self._run("--storage-backend", "device-local")
        rc, out, _ = self._run("--get", "storage.backend")
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "device-local")

    def test_storage_backend_unset_clears_field(self) -> None:
        self._run("--storage-backend", "device-local")
        rc, _, _ = self._run("--unset", "storage.backend")
        self.assertEqual(rc, 0)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertNotIn("storage.backend", config)

    def test_storage_backend_mutually_exclusive_with_get(self) -> None:
        with self.assertRaises(SystemExit) as ctx:
            with redirect_stderr(io.StringIO()):
                ac.main(["--storage-backend", "vault", "--get", "vault_path"])
        self.assertEqual(ctx.exception.code, 2)


class TestCaptureMainStderrIsolation(unittest.TestCase):
    """`_capture_main` filters GC noise and nothing else.

    Every `assertEqual(err, "")` in this file rests on that split: a
    ResourceWarning collected mid-call is not the CLI's output and must not
    fail the test, while anything the CLI actually writes must still land in
    `err`. The filter is narrow on purpose — widen it and these assertions stop
    catching the diagnostics they exist to catch.
    """

    def _fake_main(self, fn) -> None:
        real = ac.main
        ac.main = fn
        self.addCleanup(setattr, ac, "main", real)

    def test_resource_warning_during_the_call_is_not_reported_as_output(self) -> None:
        def fake(argv):
            warnings.warn("unclosed database in <sqlite3.Connection>", ResourceWarning)
            return 1

        self._fake_main(fake)
        self.assertEqual(_capture_main([]), (1, "", ""))

    def test_a_diagnostic_the_cli_writes_still_reaches_stderr(self) -> None:
        def fake(argv):
            print("agentm-config: --get needs a field name", file=sys.stderr)
            return 2

        self._fake_main(fake)
        rc, out, err = _capture_main([])
        self.assertEqual(rc, 2)
        self.assertEqual(out, "")
        self.assertEqual(err.strip(), "agentm-config: --get needs a field name")

    def test_a_warning_that_is_not_a_resource_warning_still_reaches_stderr(self) -> None:
        # Proves the filter is scoped to ResourceWarning rather than silencing
        # the warnings machinery wholesale.
        def fake(argv):
            warnings.warn("--vault-path is going away")
            return 0

        self._fake_main(fake)
        _, _, err = _capture_main([])
        self.assertIn("--vault-path is going away", err)

    def test_the_filter_does_not_outlive_the_call(self) -> None:
        before = list(warnings.filters)
        self._fake_main(lambda argv: 0)
        _capture_main([])
        self.assertEqual(warnings.filters, before)


class TestMaskSmtpUrlPassword(unittest.TestCase):
    """Unit tests for `_mask_smtp_url_password` — the display-only redaction
    helper used by `--email-smtp-url`'s confirmation echo and `--list`."""

    def test_masks_password_when_present(self) -> None:
        self.assertEqual(
            ac._mask_smtp_url_password("smtp://resend:re_apikey123@example.com:587"),
            "smtp://resend:***@example.com:587",
        )

    def test_no_password_returned_unchanged(self) -> None:
        self.assertEqual(
            ac._mask_smtp_url_password("smtp://relay@localhost:587"),
            "smtp://relay@localhost:587",
        )

    def test_no_userinfo_returned_unchanged(self) -> None:
        self.assertEqual(
            ac._mask_smtp_url_password("smtp://localhost:25"),
            "smtp://localhost:25",
        )

    def test_malformed_no_scheme_returned_unchanged(self) -> None:
        self.assertEqual(ac._mask_smtp_url_password("not-a-url"), "not-a-url")

    def test_password_containing_at_sign_masked_correctly(self) -> None:
        # rpartition on "@" ensures a password containing "@" doesn't get
        # mis-split — the LAST "@" is the userinfo/host boundary.
        self.assertEqual(
            ac._mask_smtp_url_password("smtp://user:p@ss@example.com:587"),
            "smtp://user:***@example.com:587",
        )


class TestAutonomyDeliveryConfig(unittest.TestCase):
    """FRIDAY feature 1 ("Reports that reach you") — the two opt-in delivery-
    channel keys: `--notify-enabled` (bool) and `--email-to` / `--email-smtp-url`
    (strings). Absent-by-default is the load-bearing contract: both channels
    graceful-skip until the operator explicitly opts in."""

    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="agentm-config-autonomy-test-")
        self.prefix = Path(self.tmp) / "prefix"
        self.prefix.mkdir(parents=True, exist_ok=True)
        self.env = _ClearEnv(set_vars={"AGENTM_INSTALL_PREFIX": str(self.prefix)})
        self.env.__enter__()

    def tearDown(self) -> None:
        self.env.__exit__(None, None, None)
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *argv: str) -> tuple[int, str, str]:
        return _capture_main(list(argv))

    # -- absent-by-default ----------------------------------------------------

    def test_notify_enabled_absent_by_default(self) -> None:
        rc, out, err = self._run("--get", "plugins.autonomy.notify_enabled")
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "")

    def test_email_to_absent_by_default(self) -> None:
        rc, out, err = self._run("--get", "plugins.autonomy.email_to")
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "")

    # -- --enrich-enabled ------------------------------------------------------

    def test_enrich_enabled_absent_by_default(self) -> None:
        # The daemon reads this key and ships without it, which is what keeps a
        # fresh install from spending on every capture. A default that arrives
        # by accident is the failure this asserts against.
        rc, out, err = self._run("--get", "daemon.enrich_enabled")
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "")

    def test_set_enrich_enabled_true_writes_bool_rc0(self) -> None:
        rc, out, err = self._run("--enrich-enabled", "true")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertIs(config[ac._DAEMON_ENRICH_ENABLED_KEY], True,
                      "the daemon reads a bool; a string here reads as unset")
        self.assertEqual(out.strip(), "daemon.enrich_enabled = True")

    def test_set_enrich_enabled_false_writes_bool_rc0(self) -> None:
        rc, out, err = self._run("--enrich-enabled", "false")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertIs(config[ac._DAEMON_ENRICH_ENABLED_KEY], False)

    def test_set_enrich_enabled_rejects_invalid(self) -> None:
        rc, _, err = self._run("--enrich-enabled", "yes")
        self.assertEqual(rc, 2)
        self.assertIn("not 'true' or 'false'", err)
        self.assertFalse((self.prefix / ".agentm-config.json").exists(),
                         "a refused value still wrote a config")

    def test_set_enrich_enabled_idempotent_on_same_value(self) -> None:
        self._run("--enrich-enabled", "true")
        rc, out, _ = self._run("--enrich-enabled", "true")
        self.assertEqual(rc, 0)
        self.assertEqual(out, "", "a no-op announced itself as a write")

    def test_enrich_enabled_preserves_vault_path(self) -> None:
        vault = Path(self.tmp) / "enrich-vault"
        vault.mkdir()
        self._run("--vault-path", str(vault))
        rc, _, err = self._run("--enrich-enabled", "true")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertEqual(config[ac._PLUGIN_VAULT_PATH_KEY], str(vault.resolve()),
                         "arming enrichment dropped the vault path")
        self.assertIs(config[ac._DAEMON_ENRICH_ENABLED_KEY], True)

    # -- --notify-enabled ------------------------------------------------------

    def test_set_notify_enabled_true_writes_bool_rc0(self) -> None:
        rc, out, err = self._run("--notify-enabled", "true")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertIs(config[ac._AUTONOMY_NOTIFY_ENABLED_KEY], True)
        self.assertEqual(out.strip(), "plugins.autonomy.notify_enabled = True")

    def test_set_notify_enabled_false_writes_bool_rc0(self) -> None:
        rc, out, err = self._run("--notify-enabled", "false")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertIs(config[ac._AUTONOMY_NOTIFY_ENABLED_KEY], False)

    def test_set_notify_enabled_case_insensitive(self) -> None:
        rc, _, err = self._run("--notify-enabled", "TRUE")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertIs(config[ac._AUTONOMY_NOTIFY_ENABLED_KEY], True)

    def test_set_notify_enabled_rejects_invalid(self) -> None:
        rc, _, err = self._run("--notify-enabled", "yes")
        self.assertEqual(rc, 2)
        self.assertIn("'true' or 'false'", err)
        self.assertFalse((self.prefix / ".agentm-config.json").is_file())

    def test_set_notify_enabled_idempotent_on_same_value(self) -> None:
        rc1, _, _ = self._run("--notify-enabled", "true")
        mtime1 = (self.prefix / ".agentm-config.json").stat().st_mtime_ns
        rc2, _, _ = self._run("--notify-enabled", "true")
        mtime2 = (self.prefix / ".agentm-config.json").stat().st_mtime_ns
        self.assertEqual(rc1, 0)
        self.assertEqual(rc2, 0)
        self.assertEqual(mtime1, mtime2)

    def test_notify_enabled_round_trips_via_get_and_unset(self) -> None:
        self._run("--notify-enabled", "true")
        rc, out, _ = self._run("--get", "plugins.autonomy.notify_enabled")
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "True")
        rc, _, _ = self._run("--unset", "plugins.autonomy.notify_enabled")
        self.assertEqual(rc, 0)
        rc, _, _ = self._run("--get", "plugins.autonomy.notify_enabled")
        self.assertEqual(rc, 1)

    # -- --email-to --------------------------------------------------------

    def test_set_email_to_writes_field_rc0(self) -> None:
        rc, out, err = self._run("--email-to", "me@example.com")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertEqual(config[ac._AUTONOMY_EMAIL_TO_KEY], "me@example.com")
        self.assertEqual(out.strip(), "plugins.autonomy.email_to = me@example.com")

    def test_set_email_to_refuses_empty(self) -> None:
        rc, _, err = self._run("--email-to", "   ")
        self.assertEqual(rc, 2)
        self.assertIn("non-empty", err)
        self.assertFalse((self.prefix / ".agentm-config.json").is_file())

    def test_email_to_round_trips_via_get(self) -> None:
        self._run("--email-to", "me@example.com")
        rc, out, _ = self._run("--get", "plugins.autonomy.email_to")
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "me@example.com")

    # -- --email-smtp-url ----------------------------------------------------

    def test_set_email_smtp_url_writes_field_rc0(self) -> None:
        rc, out, err = self._run("--email-smtp-url", "smtp://me@localhost:587")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertEqual(config[ac._AUTONOMY_EMAIL_SMTP_URL_KEY], "smtp://me@localhost:587")

    def test_set_email_smtp_url_refuses_empty(self) -> None:
        rc, _, err = self._run("--email-smtp-url", "  ")
        self.assertEqual(rc, 2)
        self.assertIn("non-empty", err)

    def test_set_email_smtp_url_with_password_masks_echo_not_storage(self) -> None:
        rc, out, err = self._run("--email-smtp-url", "smtp://resend:re_apikey123@localhost:587")
        self.assertEqual(rc, 0, err)
        # Terminal echo is masked...
        self.assertNotIn("re_apikey123", out)
        self.assertIn("resend:***@localhost:587", out)
        # ...but the real credential is written to the config file untouched.
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertEqual(config[ac._AUTONOMY_EMAIL_SMTP_URL_KEY], "smtp://resend:re_apikey123@localhost:587")

    def test_list_masks_email_smtp_url_password(self) -> None:
        self._run("--email-smtp-url", "smtp://resend:re_apikey123@localhost:587")
        rc, out, _ = self._run("--list")
        self.assertEqual(rc, 0)
        self.assertNotIn("re_apikey123", out)
        parsed = json.loads(out)
        self.assertEqual(parsed[ac._AUTONOMY_EMAIL_SMTP_URL_KEY], "smtp://resend:***@localhost:587")

    def test_get_email_smtp_url_still_returns_real_password(self) -> None:
        # --get is a deliberate single-field fetch, unlike the broad --list
        # dump or the --set confirmation echo — it still returns the real
        # value, since a caller asking for this field specifically needs it.
        self._run("--email-smtp-url", "smtp://resend:re_apikey123@localhost:587")
        rc, out, _ = self._run("--get", ac._AUTONOMY_EMAIL_SMTP_URL_KEY)
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "smtp://resend:re_apikey123@localhost:587")

    # -- coexistence with the vault-path key ---------------------------------

    def test_notify_enabled_preserves_vault_path(self) -> None:
        vault = Path(self.tmp) / "coexist-vault"
        vault.mkdir()
        self._run("--vault-path", str(vault))
        rc, _, err = self._run("--notify-enabled", "true")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertEqual(config[ac._PLUGIN_VAULT_PATH_KEY], str(vault.resolve()))
        self.assertIs(config[ac._AUTONOMY_NOTIFY_ENABLED_KEY], True)

    def test_notify_enabled_mutually_exclusive_with_email_to(self) -> None:
        with self.assertRaises(SystemExit) as ctx:
            with redirect_stderr(io.StringIO()):
                ac.main(["--notify-enabled", "true", "--email-to", "me@example.com"])
        self.assertEqual(ctx.exception.code, 2)

    # -- --email-from (optional verified sending address) --------------------

    def test_set_email_from_writes_field_rc0(self) -> None:
        rc, out, err = self._run("--email-from", "digest@example.com")
        self.assertEqual(rc, 0, err)
        config = json.loads((self.prefix / ".agentm-config.json").read_text())
        self.assertEqual(config[ac._AUTONOMY_EMAIL_FROM_KEY], "digest@example.com")
        self.assertEqual(out.strip(), "plugins.autonomy.email_from = digest@example.com")

    def test_set_email_from_refuses_empty(self) -> None:
        rc, _, err = self._run("--email-from", "   ")
        self.assertEqual(rc, 2)
        self.assertIn("non-empty", err)
        self.assertFalse((self.prefix / ".agentm-config.json").is_file())

    def test_email_from_absent_by_default(self) -> None:
        rc, out, err = self._run("--get", "plugins.autonomy.email_from")
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")

    def test_email_from_round_trips_via_get_and_unset(self) -> None:
        self._run("--email-from", "digest@example.com")
        rc, out, _ = self._run("--get", "plugins.autonomy.email_from")
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "digest@example.com")
        rc, _, _ = self._run("--unset", "plugins.autonomy.email_from")
        self.assertEqual(rc, 0)
        rc, _, _ = self._run("--get", "plugins.autonomy.email_from")
        self.assertEqual(rc, 1)


class TestSetDaemonSpace(unittest.TestCase):
    """`--set-space NAME REL` writes `daemon.spaces.NAME` (agentm-vault plan 08):
    the nested key the root casing changes, through the tool rather than a
    hand edit of a file that also holds a credential."""

    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="agentm-config-space-test-")
        self.prefix = Path(self.tmp) / "prefix"
        self.prefix.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *argv: str) -> tuple[int, str, str]:
        return _capture_main(["--install-prefix", str(self.prefix), *argv])

    def _config(self) -> dict:
        return json.loads((self.prefix / ".agentm-config.json").read_text(encoding="utf-8"))

    def test_sets_a_space_and_keeps_the_others(self) -> None:
        rc, _, _ = self._run("--set-space", "memory", "agent/memory")
        self.assertEqual(rc, 0)
        rc, out, _ = self._run("--set-space", "projects", "projects")
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "daemon.spaces.projects = projects")
        self.assertEqual(self._config()["daemon.spaces"], {"memory": "agent/memory", "projects": "projects"})
        # A second write of the same value is a silent no-op.
        rc, out, _ = self._run("--set-space", "projects", "projects")
        self.assertEqual((rc, out), (0, ""))

    def test_other_keys_survive_the_write(self) -> None:
        (Path(self.tmp) / "v").mkdir()
        rc, _, _ = self._run("--vault-path", str(Path(self.tmp) / "v"))
        self.assertEqual(rc, 0)
        self._run("--set-space", "memory", "agent/memory")
        cfg = self._config()
        self.assertIn("plugins.obsidian-vault.vault_path", cfg)
        self.assertEqual(cfg["daemon.spaces"]["memory"], "agent/memory")

    def test_refuses_an_absolute_path_and_an_upward_traversal(self) -> None:
        for bad in ("/abs/memory", "../memory", "c:/memory"):
            rc, _, err = self._run("--set-space", "memory", bad)
            self.assertEqual(rc, 2, bad)
            self.assertIn("refusing", err)
        self.assertFalse((self.prefix / ".agentm-config.json").exists())

    def test_get_reads_the_nested_object_back(self) -> None:
        self._run("--set-space", "memory", "agent/memory")
        rc, out, _ = self._run("--get", "daemon.spaces")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out), {"memory": "agent/memory"})


if __name__ == "__main__":
    unittest.main()
