#!/usr/bin/env python3
"""`agentmd config` and scripts/agentm_config.py leave the same settings file.

The Python tool stays for its importers and the maintainer scripts, so the two
write one file. Each starting file meets each command in both programs, and the
file's bytes, its mode, what was printed and the exit code are compared. What
the Go refuses on purpose is in daemon/internal/settings/settings_test.go."""
from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "scripts"))

import agentm_config  # noqa: E402
import go_hook  # noqa: E402

VAULT = "plugins.obsidian-vault.vault_path"
ROOT = "plugins.obsidian-vault.memory_root"
SWITCHES = {"daemon.enrich_enabled": "--enrich-enabled", "daemon.decay_enabled": "--decay-enabled",
            "daemon.crystallize_enabled": "--crystallize-enabled", "daemon.task_mover_enabled": "--task-mover-enabled",
            "daemon.restated_merge_enabled": "--restated-merge-enabled", "daemon.idea_judge_enabled": "--idea-judge-enabled",
            "daemon.people_email_evidence_enabled": "--people-email-evidence-enabled"}

# The file before the command. {R} is the scratch folder.
FILES = {
    "none": None,
    "nothing in it": b"",
    "an empty object": b"{}",
    "what the installer writes": b'{\n  "harness_version": "11.0.0",\n  "mode": "copy",\n  "schema_version": 1,\n  "installed_at": "2026-12-01"\n}\n',
    "the old vault key": b'{"vault_path": "/old", "schema_version": 1}',
    "both vault keys": b'{"vault_path": "/old", "' + VAULT.encode() + b'": "{R}/vault", "storage.backend": "vault"}',
    "an empty vault key over the old one": b'{"' + VAULT.encode() + b'": "", "vault_path": "/old"}',
    "every kind of value": '{"z": null, "daemon.port": 7821, "a": {"y": [1, 2.50, 1e3, -0, -0.0, 1E-7, 100000000000000000001], "x": {}}, "e": [], '
                           '"daemon.spaces": {"projects": "projects", "memory": "agent/memory"}, "caf\u00e9": "\U0001f600 \\u2028 \\"\\\\/ \\t<&>\x7f", "off": false}'.encode(),
    "a key twice": b'{"storage.backend": "a", "k": 1, "storage.backend": "vault", "k": {"b": 1, "b": 2}}',
    "all set": ('{"state_mode": "local", "' + ROOT + '": "agent", "daemon.decay_enabled": true, "daemon.enrich_enabled": false}').encode(),
}
BROKEN = {"not JSON": b'{"a": 1,}', "a list": b"[1]", "not UTF-8": b'{"a": "\xff"}', "two values": b'{"a": 1} {}'}

READS = [("--get", f) for f in ("vault_path", "memory_root", "storage.backend", "state_mode", "daemon.port", "daemon.spaces",
                                "daemon.decay_enabled", "a", "z", "e", "k", "off", "caf\u00e9", "vault_path.x", "")]
CLEARS = [("--unset", f) for f in ("vault_path", "memory_root", "storage.backend", "schema_version", "a", "nowhere", "")]
# Each as agentm_config.py takes it, and as `agentmd config` does.
WRITES = (
    [((flag, v), ("--set", f"{key}={v}")) for key, flag in SWITCHES.items() for v in ("true", " FALSE ", "yes")]
    + [(("--memory-root", v), ("--set", f"{key}={v}")) for key in ("memory_root", ROOT)
       for v in ("agent", " a/b/ ", "a\\b", "/abs", "a/../b", "c:/x", " ", "..", "\u00e9")]
    + [(("--state-mode", v), ("--set", f"state_mode={v}")) for v in ("local", "backend", "vault", "Local", "")]
    + [(("--storage-backend", v), ("--set", f"storage.backend={v}")) for v in ("vault", " device-local ", "a=b", " ")]
    + [((("--vault-path", v),) * 2) for v in ("{R}/vault", "{R}/link", "{R}/link/../beside", "link/../beside", "vault", "./vault/", "..", "{R}/file", "{R}/none", "~")]
)


def by_go(args: list, env: dict, cwd: Path) -> tuple:
    r = subprocess.run([go_hook.agentmd(), "config", *args], cwd=cwd, env=env, capture_output=True, timeout=60)
    return r.returncode, r.stdout.decode("utf-8")


def by_python(args: list, env: dict, cwd: Path) -> tuple:
    """In this process: a thousand interpreters would take a minute to start."""
    out, was = io.StringIO(), os.getcwd()
    os.chdir(cwd)
    try:
        with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            return agentm_config.main(args), out.getvalue()
    except SystemExit as e:  # argparse
        return e.code, out.getvalue()
    finally:
        os.chdir(was)


class OneFile(unittest.TestCase):
    def one(self, program, args: tuple, before: "bytes | None", at: str, named: "str | None") -> dict:
        """What one command prints, how it exits and every settings file it leaves, in a scratch folder of its
        own. `at` is the folder the file starts in, and `named` what $AGENTM_INSTALL_PREFIX holds."""
        with tempfile.TemporaryDirectory(prefix="agentm-config-") as td:
            root = Path(td).resolve()
            for d in ("vault", "elsewhere/inner", "elsewhere/beside", "home", "prefix"):
                (root / d).mkdir(parents=True)
            (root / "file").write_text("", encoding="utf-8")
            (root / "link").symlink_to(root / "elsewhere" / "inner", target_is_directory=True)
            if before is not None:
                (root / at).mkdir(parents=True, exist_ok=True)
                (root / at / ".agentm-config.json").write_bytes(before.replace(b"{R}", root.as_posix().encode()))
            env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTM", "MEMORY_"))}
            env.update(HOME=str(root / "home"), USERPROFILE=str(root / "home"))
            if named is not None:
                env["AGENTM_INSTALL_PREFIX"] = named.replace("{R}", root.as_posix())
            code, printed = program([a.replace("{R}", root.as_posix()) for a in args], env, root)

            def plain(text: str) -> str:
                quoted = str(root).replace("\\", "\\\\")  # as JSON writes a Windows path
                # A mark of its own for the path with "/", so writing one for the other is a difference.
                return text.replace(quoted, "{R}").replace(str(root), "{R}").replace(root.as_posix(), "{R/}").replace("\r\n", "\n")
            return {"exit": code, "printed": plain(printed),
                    "files": {p.relative_to(root).as_posix(): (plain(p.read_bytes().decode("utf-8", "surrogateescape")), oct(p.stat().st_mode & 0o777))
                              for p in root.rglob(".agentm-config.json*")}}

    def alike(self, files: dict, commands: list, at="prefix", named: "str | None" = "{R}/prefix") -> None:
        for name, before in files.items():
            for theirs, ours in commands:
                with self.subTest(file=name, command=theirs):
                    self.assertEqual(self.one(by_go, ours, before, at, named), self.one(by_python, theirs, before, at, named))

    def test_reading_and_clearing(self) -> None:
        self.alike({**FILES, **BROKEN}, [(c, c) for c in READS + CLEARS])

    def test_changing(self) -> None:
        self.alike(FILES, WRITES)

    def test_the_prefix(self) -> None:
        for option, at in (("{R}/other", "other"), ("~/deep/er", "home/deep/er"), ("here", "here"), (None, "home/.claude")):
            for named in (("{R}/prefix", None) if option else (None, "", " ")):
                args = ("--install-prefix", option) if option else ()
                with self.subTest(option=option, named=named):
                    self.alike({"none": None, "all set": FILES["all set"]},
                               [((*args, *c),) * 2 for c in (("--vault-path", "{R}/vault"), ("--get", "state_mode"), ("--unset", "state_mode"))], at, named)
                    # The table above proves nothing when neither program looks where the file is.
                    self.assertEqual(self.one(by_go, (*args, "--get", "state_mode"), FILES["all set"], at, named)["printed"], "local\n")

    def test_one_thing_at_a_time(self) -> None:
        self.alike({"all set": FILES["all set"]},
                   [((),) * 2, (("--get", "a", "--unset", "a"),) * 2, (("--get", "a", "b"),) * 2, (("--get",),) * 2, (("--no-such",),) * 2])

    def test_a_setting_with_no_value_is_refused(self) -> None:
        for field in ("state_mode", "storage.backend", "memory_root", *SWITCHES):
            with self.subTest(field=field):
                got = self.one(by_go, ("--set", field), FILES["all set"], "prefix", "{R}/prefix")
                self.assertEqual((got["exit"], got["printed"], got["files"]["prefix/.agentm-config.json"][0].encode()), (2, "", FILES["all set"]))


if __name__ == "__main__":
    unittest.main()
