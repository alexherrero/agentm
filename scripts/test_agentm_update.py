#!/usr/bin/env python3
"""agentm-update, which is `agentmd update`, and `install.sh --release`.

A fault that only its own code can be given (a full disk, say) is in
daemon/internal/update.

Real packages from build_release.py, served by a local file server to a scratch
HOME. The hosts are stubs on PATH (`claude`, `agy`, `launchctl`, `systemctl`),
and the daemon is a script that answers `version`; the clone-free CI job runs the
real one, and service_install_test.py the real login service.

Run: python3 scripts/test_agentm_update.py
"""
from __future__ import annotations

import functools
import hashlib
import http.server
import io
import json
import os
import platform
import plistlib
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import yaml

if os.name != "nt":
    import fcntl

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
sys.path.insert(0, str(_HERE))

import build_release  # noqa: E402
import go_hook  # noqa: E402

_TARGET = (("darwin" if sys.platform == "darwin" else "linux") + "-"
           + ("arm64" if platform.machine() in ("arm64", "aarch64") else "amd64"))
_BINARIES = ("agentmd", "agentmdream", "agentmwatch")
_HOME, _PATH = os.environ.get("HOME", ""), os.environ.get("PATH", "")
_V1, _V2, _V3, _V4 = "1.0.0", "1.1.0", "1.2.0", "1.3.0"
_NAMES = {v: f"agentm-{v}.tar.gz" for v in (_V1, _V2, _V3, _V4)}


# Slow, so run_unit_suite.py gives each class here a process of its own.
RUN_CLASSES_APART = True


class _Quiet(http.server.SimpleHTTPRequestHandler):
    cut: set = set()

    def log_message(self, *a) -> None:
        pass

    def copyfile(self, source, outputfile) -> None:
        data = source.read()
        if os.path.basename(self.path) in self.cut:
            data = data[: len(data) // 2]
        outputfile.write(data)


def _stub(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    path.chmod(0o755)


def _pointed_at(link: Path) -> str | None:
    """The release folder a link names."""
    return os.path.basename(os.readlink(link)) if link.is_symlink() else None


def _a_script_hook(top: Path) -> None:
    """No hook here is a script since task 214; an older release's are."""
    hooks = top / "claude/agentm/hooks/hooks.json"
    data = json.loads(hooks.read_text(encoding="utf-8"))
    data["hooks"]["Stop"][0]["hooks"][0]["command"] = (
        'bash "${CLAUDE_PLUGIN_ROOT}/hooks/memory-reflect-stop/memory-reflect-stop.sh"')
    hooks.write_text(json.dumps(data), encoding="utf-8")


@unittest.skipIf(os.name == "nt", "no package install on Windows")
class _Case(unittest.TestCase):
    """A file server with releases 1.0.0 to 1.3.0, the last one `latest`."""

    _site = None
    master: Path
    agentmd: str

    @classmethod
    def setUpClass(cls) -> None:
        if _Case._site is None:  # one build for the whole module
            _Case._site = tempfile.TemporaryDirectory(prefix="agentm-update-site-")
            _Case.master = Path(os.path.realpath(_Case._site.name))
            _Case.agentmd = go_hook.agentmd()  # before a case's own PATH, which has no Go
            for v in _NAMES:
                d = cls.master / "download" / f"v{v}"
                build_release.build(_REPO, v, d, allow_dirty=True)
                cls.daemon_archive(d, v)
            shutil.copytree(cls.master / "download" / f"v{_V4}", cls.master / "latest" / "download")

    @classmethod
    def daemon_archive(cls, d: Path, v: str, said: str | None = None, binaries: tuple = _BINARIES, hooks: str = "session-start prompt-submit harness-context compaction-marker compaction-reanchor project-brief vault-worktree-guard verify-dispatch reflect-stop automemory-note read-only-sessions") -> None:
        name = f"agentm-{v}-{_TARGET}"
        with tarfile.open(d / f"{name}.tar.gz", "w:gz") as tar:
            for b in binaries:
                # `agentmd hook` alone names the hooks it runs, as the real one does, and
                # `agentmd update` is the real one.
                data = (f"#!/bin/sh\n[ \"$1\" = update ] && exec '{cls.agentmd}' \"$@\"\n[ \"$1\" = hook ] && {{ echo 'usage: hook <name>, one of: {hooks}' >&2; exit 2; }}\n"
                        f"echo '{b} v{said or v}'\n").encode()
                info = tarfile.TarInfo(f"{name}/{b}")
                info.size, info.mode = len(data), 0o755
                tar.addfile(info, io.BytesIO(data))
        build_release.add_checksum(d, d / f"{name}.tar.gz")

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="agentm-update-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        self.site = self.root / "site"
        shutil.copytree(self.master, self.site)
        self.home = self.root / "home"
        self.home.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for tool in ("claude", "agy"):  # never the real ones
            _stub(self.bin / tool, "exit 99\n")
        (self.bin / "claude").unlink()
        (self.bin / "agy").unlink()
        _stub(self.bin / "crontab", "echo 'no crontab' >&2; exit 1\n")  # never the login user's own
        self.calls = self.root / "calls.log"
        handler = type("H", (_Quiet,), {"cut": set()})
        self.handler = handler
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=str(self.site)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("AGENTM", "CLAUDE", "MEMORY", "XDG_"))}
        env.update(HOME=str(self.home), PATH=os.pathsep.join([str(self.bin), "/usr/bin", "/bin"]),
                   AGENTM_RELEASES_URL=f"http://127.0.0.1:{server.server_port}",
                   AGENTM_LAUNCHCTL=str(self.bin / "launchctl"), AGENTM_DAEMON_HEALTH_TIMEOUT="0",
                   # The login service is its own tests' (TestLaunchd, TestSystemd).
                   AGENTM_SERVICE_MANAGER="none", AGENTM_SYSTEMCTL=str(self.bin / "systemctl"),
                   AGENTM_CRONTAB=str(self.bin / "crontab"),
                   PYTHONPATH=str(Path(yaml.__file__).parents[1]), PYTHONDONTWRITEBYTECODE="1")
        for p in (mock.patch.dict(os.environ, env, clear=True),
                  mock.patch.object(Path, "home", return_value=self.home)):
            p.start()
            self.addCleanup(p.stop)
        self.share = self.home / ".local" / "share" / "agentm"

    def run_it(self, *argv: str) -> tuple:
        r = subprocess.run([self.agentmd, "update", *argv], capture_output=True, text=True, timeout=300)
        return r.returncode, r.stdout, r.stderr

    def ok(self, *argv: str) -> str:
        rc, out, err = self.run_it(*argv)
        self.assertEqual(rc, 0, out + err)
        return out

    def state(self) -> tuple:
        b = self.home / ".local" / "bin" / "agentmd"
        return (_pointed_at(self.share / "current"), _pointed_at(self.share / "previous"),
                b.read_text().split("'")[-2] if b.exists() else None)

    def refused(self, *argv: str, saying: str) -> None:
        before = self.state()
        kept = sorted(p.name for p in (self.share / "releases").iterdir()) if (self.share / "releases").is_dir() else []
        rc, _, err = self.run_it(*argv)
        self.assertEqual(rc, 1, err)
        self.assertRegex(err, saying)
        self.assertEqual(self.state(), before)
        after = sorted(p.name for p in (self.share / "releases").iterdir()) if (self.share / "releases").is_dir() else []
        self.assertEqual(after, kept, "a refused install left something behind")
        self.assertEqual(list((self.home / ".local" / "bin").glob(".*.new-*")) if (self.home / ".local" / "bin").is_dir() else [], [])


    def repack(self, v: str, change) -> None:
        """Release `v` with its files changed: `change` is given their folder."""
        d, top = self.site / "download" / f"v{v}", f"agentm-{v}"
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            with tarfile.open(d / _NAMES[v]) as tar:
                tar.extractall(tmp)
            change(Path(tmp) / top)
            with tarfile.open(d / _NAMES[v], "w:gz") as tar:
                tar.add(Path(tmp) / top, arcname=top)
        build_release.add_checksum(d, d / _NAMES[v])

    def daemon_answers(self) -> None:
        """A memory daemon that is up, on the port this home's settings name."""
        class Up(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200 if self.path == "/health" else 404)
                self.end_headers()

            def log_message(self, *a) -> None:
                pass
        up = http.server.HTTPServer(("127.0.0.1", 0), Up)
        threading.Thread(target=up.serve_forever, daemon=True).start()
        self.addCleanup(up.server_close)
        self.addCleanup(up.shutdown)
        self.port = up.server_port
        cfg = self.home / ".claude" / ".agentm-config.json"
        cfg.parent.mkdir(exist_ok=True)
        cfg.write_text(json.dumps({"schema_version": 2, "daemon.port": self.port}))

    def daemon_is_down(self) -> None:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            free = s.getsockname()[1]
        cfg = self.home / ".claude" / ".agentm-config.json"
        cfg.write_text(json.dumps({**json.loads(cfg.read_text()), "daemon.port": free}))

    def stale_latest(self, tag: str = f"v{_V4}") -> None:
        """The download link still serves the release before, as GitHub's did a
        minute after v10.13.0 was published; the releases API names `tag`."""
        shutil.rmtree(self.site / "latest" / "download")
        shutil.copytree(self.site / "download" / f"v{_V3}", self.site / "latest" / "download")
        (self.site / "api").mkdir()
        (self.site / "api" / "latest.json").write_text(json.dumps({"tag_name": tag, "assets": []}))
        os.environ["AGENTM_RELEASES_API_URL"] = os.environ["AGENTM_RELEASES_URL"] + "/api/latest.json"


def tearDownModule() -> None:
    if _Case._site is not None:
        _Case._site.cleanup()
        _Case._site = None


class TestInstall(_Case):
    def test_a_machine_with_nothing_gets_the_latest(self) -> None:
        self.ok()
        self.assertEqual(self.state(), (_V4, None, f"agentmd v{_V4}"))
        self.assertEqual(os.readlink(self.share / "current"), f"releases/{_V4}")
        root = self.share / "current"
        self.assertTrue((root / "scripts" / "harness_memory.py").is_file())
        self.assertTrue(os.access(root / "harness" / "hooks" / "lib" / "locate-agentm.sh", os.X_OK))
        self.assertIn("agentmd\" update \"$@\"", (self.home / ".local" / "bin" / "agentm-update").read_text())
        cfg = json.loads((self.home / ".claude" / ".agentm-config.json").read_text())
        self.assertEqual((cfg["harness_version"], cfg["mode"]), (f"v{_V4}", "release"))

    def test_the_latest_is_asked_of_the_api_not_the_download_link(self) -> None:
        self.stale_latest()
        self.ok()
        self.assertEqual(self.state(), (_V4, None, f"agentmd v{_V4}"))

    def test_an_api_that_does_not_answer_falls_back_to_the_download_link(self) -> None:
        os.environ["AGENTM_RELEASES_API_URL"] = os.environ["AGENTM_RELEASES_URL"] + "/api/missing.json"
        out = self.ok()
        self.assertEqual(self.state()[0], _V4)
        self.assertIn("could not ask", out)

    def test_an_api_answer_that_names_no_version_falls_back(self) -> None:
        self.stale_latest(tag="nightly")
        self.ok()
        self.assertEqual(self.state()[0], _V3, "the download link is all there is to go on")

    def test_a_release_the_api_names_before_its_files_are_up_is_refused(self) -> None:
        self.stale_latest(tag="v1.4.0")
        self.refused(saying="could not download .*/download/v1.4.0/SHA256SUMS.txt")

    def test_the_launcher_works_by_itself(self) -> None:
        self.ok("--version", _V1)
        r = subprocess.run([str(self.home / ".local" / "bin" / "agentm-update"), "--version", _V2],
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state()[0], _V2)

    def test_what_the_updater_of_10_30_1_asks_of_a_release(self) -> None:
        """agentm-update 10.30.1 runs these before it hands a release over, and is
        on people's machines as it is: a change here strands them there."""
        for ask in (["version"], ["update", "-h"]):
            r = subprocess.run([self.agentmd, *ask], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state(), (None, None, None), "asking for help installed something")
        self.assertFalse((_REPO / "scripts" / "agentm_update.py").exists(), "that file is how it tells an older release")

    def test_updating_again_changes_nothing(self) -> None:
        self.ok()
        before = os.stat(self.share / "releases" / _V4).st_ino
        self.ok()
        self.assertEqual(self.state()[:2], (_V4, None))
        self.assertEqual(os.stat(self.share / "releases" / _V4).st_ino, before)

    def test_the_install_config_keeps_what_it_held(self) -> None:
        cfg = self.home / ".claude" / ".agentm-config.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"schema_version": 2, "source_clones": {"agentm": "/x"}, "plugins.x": 1}))
        cfg.chmod(0o600)
        self.ok()
        data = json.loads(cfg.read_text())
        # Task 211: the retired clone record goes; everything else stays.
        self.assertNotIn("source_clones", data)
        self.assertEqual((data["plugins.x"], data["harness_version"]), (1, f"v{_V4}"))
        self.assertEqual(cfg.stat().st_mode & 0o777, 0o600)

    def test_from_a_file(self) -> None:
        self.ok("--from", str(self.site / "download" / f"v{_V2}" / _NAMES[_V2]))
        self.assertEqual(self.state(), (_V2, None, f"agentmd v{_V2}"))

    def test_a_later_candidate_of_the_same_version_goes_beside_it(self) -> None:
        self.ok("--version", _V1)
        self.ok("--version", _V2)
        d = self.site / "download" / f"v{_V2}"
        self.repack(_V2, lambda top: (top / "NOTICE").write_text("candidate two\n"))
        self.ok("--from", str(d / _NAMES[_V2]))
        self.assertEqual((self.share / "current" / "NOTICE").read_text(), "candidate two\n")
        self.assertNotEqual((self.share / "releases" / _V2 / "NOTICE").read_text(), "candidate two\n")
        self.assertRegex(self.state()[0], rf"^{_V2}-[0-9a-f]{{8}}$")
        self.assertEqual(self.state()[1], _V2)
        self.assertEqual((self.share / "current" / "VERSION").read_text().splitlines()[0], _V2)
        self.ok("--from", str(d / _NAMES[_V2]))  # again: the same folder
        self.assertEqual(self.state()[1], _V2)
        self.ok("--version", _V2)  # by version: the one in use
        self.assertRegex(self.state()[0], rf"^{_V2}-")
        self.ok("--rollback")
        self.assertEqual(self.state()[0], _V2)

    def test_a_damaged_copy_is_replaced_and_never_under_its_readers(self) -> None:
        self.ok("--version", _V1)
        (self.share / "current" / "scripts" / "harness_memory.py").unlink()
        self.ok("--version", _V1)
        self.assertRegex(self.state()[0], rf"^{_V1}-[0-9a-f]{{8}}$")
        self.assertTrue((self.share / "current" / "scripts" / "harness_memory.py").is_file())

    def test_what_a_killed_run_left_is_cleared(self) -> None:
        (self.share / "releases" / f".{_V1}.partial-x").mkdir(parents=True)
        (self.share / ".download-x").mkdir()
        self.ok()
        self.assertFalse((self.share / ".download-x").exists())
        self.assertEqual([p.name for p in (self.share / "releases").iterdir()], [_V4])

    def test_a_config_that_is_a_link_stays_one(self) -> None:
        real = self.root / "dotfiles.json"
        real.write_text(json.dumps({"schema_version": 2, "plugins.x": 1}))
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / ".agentm-config.json").symlink_to(real)
        self.ok()
        self.assertTrue((self.home / ".claude" / ".agentm-config.json").is_symlink())
        self.assertEqual(json.loads(real.read_text())["harness_version"], f"v{_V4}")

    def test_a_custom_prefix_is_refused(self) -> None:
        with mock.patch.dict(os.environ, {"AGENTM_INSTALL_PREFIX": str(self.root / "prefix")}):
            self.refused(saying="AGENTM_INSTALL_PREFIX is set")
        self.assertFalse(self.share.exists())

    def test_only_https_or_this_machine(self) -> None:
        for url in ("http://example.com/x", "file:///etc", "ftp://example.com"):
            with mock.patch.dict(os.environ, {"AGENTM_RELEASES_URL": url}):
                self.refused(saying="not an https address")

    def test_its_arguments(self) -> None:
        for argv in (("--rollback", "--version", _V1), ("--rollback", "--from", "x"), ("--version", "v1.0.0"),
                     ("--version", "latest"), ("extra",), ("--no-such",)):
            with self.subTest(argv=argv):
                rc, out, err = self.run_it(*argv)
                self.assertEqual((rc, out), (2, ""), err)
        self.assertFalse(self.share.exists())


class TestRefusedUntouched(_Case):
    """A failure before the switch: exit 1, `current` and the binaries as they were."""

    def setUp(self) -> None:
        super().setUp()
        self.ok("--version", _V1)
        self.dl = self.site / "latest" / "download"

    def test_bad_checksum(self) -> None:
        for name in (_NAMES[_V4], f"agentm-{_V4}-{_TARGET}.tar.gz"):
            good = (self.dl / name).read_bytes()
            (self.dl / name).write_bytes(good[:-1] + bytes([good[-1] ^ 1]))
            self.refused(saying=f"{name} does not match its checksum")
            (self.dl / name).write_bytes(good)

    def test_cut_off_download(self) -> None:
        self.handler.cut = {_NAMES[_V4]}
        self.refused(saying="cut off|IncompleteRead")

    def test_no_line_for_this_machine(self) -> None:
        sums = self.dl / "SHA256SUMS.txt"
        sums.write_text("\n".join(l for l in sums.read_text().splitlines() if _TARGET not in l) + "\n")
        self.refused(saying="no line for")

    def test_another_versions_files_published_under_this_one(self) -> None:
        shutil.copy(self.site / "download" / f"v{_V3}" / "SHA256SUMS.txt", self.site / "download" / f"v{_V2}")
        self.refused("--version", _V2, saying=f"asked for {_V2} and found {_V3}")

    def test_nothing_published(self) -> None:
        self.refused("--version", "9.9.9", saying="could not download")

    def test_failed_health_check(self) -> None:
        d = self.site / "download" / f"v{_V2}"
        self.daemon_archive(d, _V2, said="0.0.1")
        self.refused("--version", _V2, saying="health check of 1.1.0 failed: bin/agentmd version said")

    def test_a_package_missing_a_hook_script(self) -> None:
        self.repack(_V2, _a_script_hook)
        self.refused("--version", _V2, saying="hooks.json runs .*memory-reflect-stop")

    def test_a_hook_its_binary_does_not_have(self) -> None:
        self.daemon_archive(self.site / "download" / f"v{_V2}", _V2,
                            hooks="prompt-submit harness-context compaction-marker compaction-reanchor project-brief vault-worktree-guard verify-dispatch reflect-stop automemory-note read-only-sessions")
        self.refused("--version", _V2, saying="session-start, a hook bin/agentmd does not have")

    def test_another_version_inside(self) -> None:
        d = self.site / "download" / f"v{_V2}"
        shutil.copy(self.site / "download" / f"v{_V3}" / _NAMES[_V3], d / _NAMES[_V2])
        build_release.add_checksum(d, d / _NAMES[_V2])
        self.refused("--version", _V2, saying="outside agentm-1.1.0/")

    def test_a_package_that_leaves_its_folder(self) -> None:
        d = self.site / "download" / f"v{_V2}"
        for name, kind in ((f"agentm-{_V2}/../../evil", tarfile.REGTYPE), ("/evil", tarfile.REGTYPE),
                           (f"agentm-{_V2}/link", tarfile.SYMTYPE)):
            with tarfile.open(d / _NAMES[_V2], "w:gz") as tar:
                info = tarfile.TarInfo(name)
                info.type, info.linkname = kind, "/etc/passwd"
                tar.addfile(info)
            build_release.add_checksum(d, d / _NAMES[_V2])
            self.refused("--version", _V2, saying="outside|not a plain file")

    def test_the_binaries_failing_after_the_switch_are_named(self) -> None:
        live = self.home / ".local" / "bin" / "agentmdream"
        live.unlink()
        live.mkdir()  # a file is not renamed over a folder
        rc, _, err = self.run_it()
        self.assertEqual((rc, self.state()[0]), (3, _V4))
        self.assertIn("agentmdream was not replaced", err)
        live.rmdir()
        self.ok()
        self.assertTrue(live.is_file())

    def test_a_previous_that_cannot_be_recorded_is_named(self) -> None:
        self.ok("--version", _V2)
        previous = self.share / "previous"
        previous.unlink()
        previous.mkdir()
        rc, _, err = self.run_it("--version", _V3)
        self.assertEqual((rc, self.state()[0]), (3, _V3), err)
        self.assertIn("the release to roll back to was not recorded", err)
        previous.rmdir()
        self.ok("--version", _V3)  # the next run records it
        self.assertEqual(self.state()[:2], (_V3, _V2))

    def test_two_at_once(self) -> None:
        with open(self.share / ".update.lock", "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.refused(saying="another agentm-update")

    def test_binaries_of_a_prerelease(self) -> None:
        d, name = self.site / "download" / f"v{_V2}", f"agentm-{_V2}-{_TARGET}"
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            for b in _BINARIES:
                (Path(tmp) / name).mkdir(exist_ok=True)
                _stub(Path(tmp) / name / b, f"echo '{b} v{_V2}-rc.1 (abc, 2026-12-01)'\n")
            with tarfile.open(d / f"{name}.tar.gz", "w:gz") as tar:
                tar.add(f"{tmp}/{name}", arcname=name)
        build_release.add_checksum(d, d / f"{name}.tar.gz")
        self.refused("--version", _V2, saying="bin/agentmd version said: ")


class TestRollback(_Case):
    def test_it_takes_the_link_and_the_binaries_back(self) -> None:
        self.ok("--version", _V1)
        self.ok("--version", _V2)
        self.assertEqual(self.state(), (_V2, _V1, f"agentmd v{_V2}"))
        self.ok("--rollback")
        self.assertEqual(self.state(), (_V1, _V2, f"agentmd v{_V1}"))
        cfg = json.loads((self.home / ".claude" / ".agentm-config.json").read_text())
        self.assertEqual(cfg["harness_version"], f"v{_V1}")
        self.ok("--rollback")
        self.assertEqual(self.state()[0], _V2)

    def test_with_nothing_to_go_back_to(self) -> None:
        self.refused("--rollback", saying="no earlier release")
        self.ok("--version", _V1)
        self.refused("--rollback", saying="no earlier release")

    def test_a_kept_version_is_selected_without_a_download(self) -> None:
        for v in (_V1, _V2, _V3):
            self.ok("--version", v)
        shutil.rmtree(self.site / "download")
        self.ok("--version", _V1)
        self.assertEqual(self.state(), (_V1, _V3, f"agentmd v{_V1}"))

    def test_the_last_three_are_kept(self) -> None:
        for v in (_V1, _V2, _V3, _V4):
            self.ok("--version", v)
        self.assertEqual(sorted(p.name for p in (self.share / "releases").iterdir()), [_V2, _V3, _V4])

    def test_the_running_one_and_the_one_before_are_never_dropped(self) -> None:
        for v in (_V1, _V2, _V3):
            self.ok("--version", v)
        self.ok("--version", _V1)
        os.utime(self.share / "releases" / _V1, (1, 1))
        self.ok("--version", _V4)
        kept = {p.name for p in (self.share / "releases").iterdir()}
        self.assertTrue({_V4, _V1} <= kept, kept)
        self.assertEqual(len(kept), 3)

    def test_a_kept_release_that_no_longer_works_is_refused(self) -> None:
        self.ok("--version", _V1)
        self.ok("--version", _V2)
        (self.share / "releases" / _V1 / "bin" / "agentmd").unlink()
        self.refused("--rollback", saying="bin/agentmd is missing")
        self.ok("--version", _V1)  # downloaded again
        self.assertEqual(self.state()[2], f"agentmd v{_V1}")

    def test_a_previous_that_is_the_one_in_use_is_no_rollback(self) -> None:
        self.ok("--version", _V1)
        self.ok("--version", _V2)
        (self.share / "previous").unlink()
        (self.share / "previous").symlink_to(f"releases/{_V2}")
        self.refused("--rollback", saying="no earlier release")

    def test_a_rollback_not_yet_recorded_is_not_dropped(self) -> None:
        for v in (_V1, _V2, _V3, _V1):
            self.ok("--version", v)
        os.utime(self.share / "releases" / _V1, (1, 1))  # the first to go, by age
        previous = self.share / "previous"
        previous.unlink()
        previous.mkdir()
        rc, _, err = self.run_it("--version", _V4)
        self.assertEqual(rc, 3, err)
        previous.rmdir()
        self.ok("--rollback")  # at once, with no run in between to record it
        self.assertEqual(self.state()[:2], (_V1, _V4))

    def test_a_note_of_the_rollback_that_was_cut_off_is_ignored(self) -> None:
        self.ok("--version", _V1)
        self.ok("--version", _V2)
        note = self.share / ".previous-pending"
        note.write_text("")
        self.ok("--version", _V2)
        self.assertEqual(self.state()[:2], (_V2, _V1))
        self.assertFalse(note.exists())

    def test_an_old_release_that_cannot_be_removed_is_said(self) -> None:
        for v in (_V1, _V2, _V3):
            self.ok("--version", v)
        held = self.share / "releases" / _V1 / "bin"
        held.chmod(0o555)
        self.addCleanup(lambda: held.exists() and held.chmod(0o755))
        rc, _, err = self.run_it("--version", _V4)
        self.assertEqual((rc, self.state()[0]), (3, _V4), err)
        self.assertIn("older releases: ", err)


_CLAUDE = r'''
echo "claude $*" >> "$CALLS"
S="$HOME/.claude-plugins"
case "$*" in
  "plugin list --json") if [[ -f "$S" ]]; then printf '[{"id":"agentm@agentm","scope":"project"},{"id":"agentm@agentm","scope":"user","enabled":%s,"readFromFolder":"%s/agentm"}]\n' "${CLAUDE_ENABLED:-true}" "$(cat "$S")"; else echo '[]'; fi ;;
  "plugin marketplace add "*) echo "$4" > "$S.market" ;;
  "plugin install agentm@agentm") [[ -n "${CLAUDE_FAILS:-}" ]] && { echo "no network" >&2; exit 1; }; cp "$S.market" "$S" ;;
  "plugin update "*) ;;
  "plugin marketplace list --json") if [[ -f "$S.market" ]]; then printf '[{"name":"agentm","source":"directory","path":"%s"}]\n' "$(cat "$S.market")"; else echo '[]'; fi ;;
  "plugin uninstall --scope user agentm@agentm") [[ -f "$S" ]] || exit 1; rm "$S" ;;
  "plugin marketplace remove agentm") [[ -f "$S.market" ]] || exit 1; rm -f "$S.market" "$S" ;;
  "mcp get agentmemory") [[ -f "$HOME/.claude-mcp" ]] && cat "$HOME/.claude-mcp" ;;
  "mcp add --scope user --transport http agentmemory "*) [[ -f "$HOME/.claude-mcp" ]] && { echo "already exists" >&2; exit 1; }; echo "$8" > "$HOME/.claude-mcp" ;;
  "mcp remove --scope user agentmemory") [[ -f "$HOME/.claude-mcp" ]] || exit 1; rm "$HOME/.claude-mcp" ;;
  *) exit 98 ;;
esac
'''


class TestWithoutPython(_Case):
    """The Go asks for Python only where something here runs on it."""

    def test_an_install_an_update_and_an_uninstall_never_start_it(self) -> None:
        ran = self.root / "python.log"
        for name in ("python3", "python"):
            _stub(self.bin / name, f"echo \"{name} $*\" >> '{ran}'\nexit 127\n")
        os.environ["CALLS"] = str(self.calls)
        _stub(self.bin / "claude", _CLAUDE)
        _stub(self.bin / "agy", _AGY)
        (self.home / ".gemini").mkdir()
        self.daemon_answers()
        self.ok("--version", _V1)
        self.ok()
        self.assertEqual(self.state()[:2], (_V4, _V1))
        self.assertIn("agy plugin install", self.calls.read_text())
        self.assertIn("AGENTMEMORY", (self.home / ".gemini" / "GEMINI.md").read_text())
        self.assertTrue((self.home / "agentm-memory" / ".harness" / "verify.sh").is_file())
        self.ok("--uninstall", "--purge")
        self.assertFalse(ran.exists(), ran.read_text() if ran.exists() else "")

    def test_what_asks_for_the_engine(self) -> None:
        self.ok("--version", _V1)

        def broken(top: Path) -> None:
            (top / "scripts" / "harness_memory.py").write_text("import nothing_of_that_name\n")
        self.repack(_V2, broken)
        moved = self.root / "runner"
        for var, path in (("", ".agentm/runner/jobs/a.yaml"), ("", ".agentm/runner/jobs/b.yml"),
                          ("AGENTM_RUNNER_HOME", "../runner/jobs/a.yaml"),
                          ("", "Library/LaunchAgents/com.agentm.runner.plist"),
                          ("", ".config/systemd/user/agentm-runner.timer")):
            with self.subTest(path=path), mock.patch.dict(os.environ, {var: str(moved)} if var else {}):
                there = self.home / path
                there.parent.mkdir(parents=True, exist_ok=True)
                there.write_text("x")
                self.refused("--version", _V2, saying="its engine does not import: .*nothing_of_that_name")
                there.unlink()

        def by_script(top: Path) -> None:
            _a_script_hook(top)
            script = top / "claude/agentm/hooks/memory-reflect-stop/memory-reflect-stop.sh"
            script.parent.mkdir(exist_ok=True)
            script.write_text("exit 0\n")
        self.repack(_V2, by_script)
        self.refused("--version", _V2, saying="its engine does not import: .*nothing_of_that_name")
        self.repack(_V3, broken)
        self.ok("--version", _V3)


class TestTheWatcher(_Case):
    """agentmwatch came after the updater did, so a release here may lack it."""

    def setUp(self) -> None:
        super().setUp()
        self.live = self.home / ".local" / "bin" / "agentmwatch"

    def before_the_watcher(self, v: str) -> None:
        self.repack(v, lambda top: (top / "templates" / "jobs" / "agentmwatch.yaml").unlink())
        self.daemon_archive(self.site / "download" / f"v{v}", v, binaries=("agentmd", "agentmdream"))

    def test_it_comes_with_a_release_and_goes_with_a_rollback(self) -> None:
        self.before_the_watcher(_V1)
        self.ok("--version", _V1)
        self.assertFalse(self.live.exists())
        self.ok("--version", _V2)
        self.assertIn(f"agentmwatch v{_V2}", self.live.read_text())
        self.assertTrue(os.access(self.live, os.X_OK))
        self.ok("--rollback")
        self.assertEqual(self.state(), (_V1, _V2, f"agentmd v{_V1}"))
        self.assertFalse(self.live.exists(), "the newer release's watcher stayed")
        self.ok("--rollback")
        self.assertIn(f"agentmwatch v{_V2}", self.live.read_text())
        self.ok("--uninstall")
        self.assertFalse(self.live.exists())

    def test_the_run_after_an_older_updaters_brings_it(self) -> None:
        """An updater from before the watcher unpacks the two binaries it knows. The
        next run is the new one's, on a release that is already in use."""
        for again in ((), ("--version", _V4)):
            with self.subTest(again=again):
                self.ok("--version", _V3)
                self.ok("--version", _V4)
                kept = self.share / "releases" / _V4 / "bin" / "agentmwatch"
                kept.unlink()
                self.live.unlink()
                self.ok(*again)
                self.assertEqual(self.state()[:2], (_V4, _V3))
                self.assertTrue(kept.is_file())
                self.assertIn(f"agentmwatch v{_V4}", self.live.read_text())
                self.assertEqual(sorted(p.name for p in (self.share / "releases").iterdir()), [_V3, _V4])

    def test_no_install_or_update_switches_its_job_on(self) -> None:
        jobs = self.home / ".agentm" / "runner" / "jobs"
        self.ok("--version", _V1)
        self.ok("--version", _V2)
        self.assertEqual(list(jobs.glob("*")) if jobs.exists() else [], [], "an install registered a job")
        for folder in ("jobs", "state", "telemetry"):  # as Run-The-Background-Jobs.md says
            (jobs.parent / folder).mkdir(parents=True, exist_ok=True)
        mine = jobs / "agentmwatch.yaml"
        shutil.copy(self.share / "current" / "templates" / "jobs" / "agentmwatch.yaml", mine)
        self.assertIn("\nenabled: false\n", mine.read_text())
        before = mine.read_bytes()
        for argv in (("--version", _V3), ("--rollback",), ()):
            self.ok(*argv)
            self.assertEqual(mine.read_bytes(), before, argv)
            self.assertEqual([p.name for p in jobs.iterdir()], [mine.name])


class TestTheRealBinary(_Case):
    """agentmd compiled from this tree."""

    def test_it_installs_itself_and_then_updates_itself(self) -> None:
        if shutil.which("go", path=_PATH) is None:
            self.skipTest("go is not on this machine")
        for v in (_V1, _V2):
            self.real_archive(v)
        self.ok("--version", _V1)
        bins = self.home / ".local" / "bin"
        # As a word of its own: agentm-update 10.30.1 looks for it so before it hands a release over.
        self.assertIn(f"v{_V1}", subprocess.check_output([bins / "agentmd", "version"], text=True).split())
        r = subprocess.run([bins / "agentm-update", "--version", _V2], capture_output=True, text=True, timeout=300)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertEqual((_pointed_at(self.share / "current"), _pointed_at(self.share / "previous")), (_V2, _V1))
        self.assertIn(f"v{_V2}", subprocess.check_output([bins / "agentmd", "version"], text=True))
        # An earlier release, which ships its own updater in Python.
        own = "#!/usr/bin/env python3\nprint('its own')\n"
        self.repack(_V3, lambda top: (top / "scripts" / "agentm_update.py").write_text(own))
        self.ok("--version", _V3)
        self.assertEqual((bins / "agentm-update").read_text(), own)

    def real_archive(self, v: str) -> None:
        flags = subprocess.check_output(["bash", _HERE / "daemon-ldflags.sh", _REPO, f"v{v}"], text=True).strip()
        d, name = self.site / "download" / f"v{v}", f"agentm-{v}-{_TARGET}"
        real = {**os.environ, "HOME": _HOME, "PATH": _PATH}  # Go's own cache
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            for b in _BINARIES:
                subprocess.run(["go", "build", "-ldflags", flags, "-o", f"{tmp}/{name}/{b}", f"./cmd/{b}"],
                               cwd=_REPO / "daemon", env=real, check=True)
            with tarfile.open(d / f"{name}.tar.gz", "w:gz") as tar:
                tar.add(f"{tmp}/{name}", arcname=name)
        build_release.add_checksum(d, d / f"{name}.tar.gz")


class TestHosts(_Case):
    def setUp(self) -> None:
        super().setUp()
        os.environ["CALLS"] = str(self.calls)
        _stub(self.bin / "claude", _CLAUDE)
        self.clone = self.root / "clone"
        for d in ("harness/hooks", "harness/skills", "adapters/claude-code/skills"):
            shutil.copytree(_REPO / d, self.clone / d, ignore=shutil.ignore_patterns("scripts", "__pycache__"))
        self.prefix = self.home / ".claude"
        self.hooks = sorted(p.name for p in (_REPO / "harness" / "hooks").iterdir() if p.is_dir())

    def old_install(self) -> None:
        """What install.sh's source mode leaves, beside the operator's own things."""
        for d in ("hooks", "skills", "agents", "scripts"):
            (self.prefix / d).mkdir(parents=True)
        for h in self.hooks:
            (self.prefix / "hooks" / h).symlink_to(self.clone / "harness" / "hooks" / h)
        for s, root in (("memory", "harness/skills"), ("console", "harness/skills"), ("doctor", "adapters/claude-code/skills")):
            (self.prefix / "skills" / s).symlink_to(self.clone / root / s)
        # The old install's link to the agent that retired with skill discovery
        # (GH #840); the file it pointed at is gone from the release.
        (self.prefix / "agents" / "adapt-evaluator.md").symlink_to(self.clone / "harness/agents/adapt-evaluator.md")
        (self.prefix / "scripts" / "telemetry.sh").symlink_to(self.clone / "templates/scripts/telemetry.sh")
        (self.prefix / "hooks" / "mine").mkdir()
        (self.prefix / "skills" / "mine").mkdir()
        (self.prefix / "settings.json").write_text(json.dumps({"model": "opus", "hooks": self.settings_hooks()}))

    def settings_hooks(self) -> dict:
        # Before task 214 every hook of a source install ran its script.
        out: dict = {}
        for p in sorted((_REPO / "harness" / "hooks").glob("*/settings-fragment-bash.json")):
            n = p.parent.name
            for event, groups in json.loads(p.read_text())["hooks"].items():
                for g in groups:
                    out.setdefault(event, []).append(
                        {**g, "hooks": [{**h, "command": f"bash {self.prefix}/hooks/{n}/{n}.sh"} for h in g["hooks"]]})
        out["Stop"][0]["hooks"].append({"type": "command", "command": "bash ~/.claude/hooks/mine/mine.sh"})
        out["Notification"] = [{"hooks": [{"type": "command", "command": "say done"}]}]
        return out

    def commands(self) -> list:
        data = json.loads((self.prefix / "settings.json").read_text())
        return [h["command"] for gs in data.get("hooks", {}).values() for g in gs for h in g["hooks"]]

    def test_a_copied_retired_agent_moves_and_the_operators_own_stays(self) -> None:
        # A copy install left a plain file of the retired agent (GH #840). It
        # names its pipeline, so it is agentm's and moves to the backup.
        self.old_install()
        agent = self.prefix / "agents" / "adapt-evaluator.md"
        agent.unlink()
        agent.write_text("---\nname: adapt-evaluator\n---\nJudges what `adapt_skills.py` staged for agentm.\n")
        self.ok()
        self.assertFalse(os.path.lexists(agent))
        backup = next((self.home / ".agentm" / "backups").iterdir())
        self.assertIn("adapt_skills.py", (backup / "agents" / "adapt-evaluator.md").read_text())

    def test_an_agent_the_operator_wrote_with_the_retired_name_stays(self) -> None:
        self.old_install()
        agent = self.prefix / "agents" / "adapt-evaluator.md"
        agent.unlink()
        mine = "---\nname: adapt-evaluator\ndescription: my own judge for ideas I keep in agentm\n---\nmine\n"
        agent.write_text(mine)
        self.ok()
        self.assertEqual(agent.read_text(), mine)

    def test_a_retired_hooks_copy_and_entry_go_too(self) -> None:
        # memory-reflect-idle retired on 2026-12-12: the release has no copy to
        # name it, so the update has to know it by name.
        self.old_install()
        old = self.prefix / "hooks" / "memory-reflect-idle"
        old.mkdir()
        (old / "hook.md").write_text("---\nname: memory-reflect-idle\n---\n")
        (old / "memory-reflect-idle.sh").write_text("exit 0\n")
        data = json.loads((self.prefix / "settings.json").read_text())
        data["hooks"]["SessionStart"].append({"matcher": ".*", "hooks": [
            {"type": "command", "command": f"bash {old}/memory-reflect-idle.sh"}]})
        (self.prefix / "settings.json").write_text(json.dumps(data))
        self.ok()
        self.assertFalse(os.path.lexists(old))
        self.assertFalse(any("memory-reflect-idle" in c for c in self.commands()), self.commands())
        backup = next((self.home / ".agentm" / "backups").iterdir())
        self.assertTrue((backup / "hooks" / "memory-reflect-idle" / "hook.md").is_file())

    def test_the_plugin_replaces_the_old_install(self) -> None:
        self.old_install()
        self.ok()
        calls = self.calls.read_text()
        self.assertIn(f"claude plugin marketplace add {self.share}/current/claude", calls)
        self.assertIn("claude plugin install agentm@agentm", calls)
        self.assertEqual(self.commands(), ["bash ~/.claude/hooks/mine/mine.sh", "say done"])
        self.assertEqual(json.loads((self.prefix / "settings.json").read_text())["model"], "opus")
        self.assertEqual(sorted(p.name for p in (self.prefix / "hooks").iterdir()), ["mine"])
        self.assertEqual(sorted(p.name for p in (self.prefix / "skills").iterdir()), ["mine"])
        self.assertEqual(list((self.prefix / "agents").iterdir()), [])
        self.assertEqual(list((self.prefix / "scripts").iterdir()), [])
        # Nothing was deleted: the clone's files are all there, and so is a copy.
        self.assertTrue((self.clone / "harness" / "hooks" / "lib" / "locate-agentm.sh").is_file())
        backup = next((self.home / ".agentm" / "backups").iterdir())
        self.assertEqual(len(list((backup / "hooks").iterdir())), len(self.hooks))
        # The old link to the retired agent went to the backup too (GH #840).
        self.assertTrue(os.path.lexists(backup / "agents" / "adapt-evaluator.md"))
        self.assertIn("recall", (backup / "settings.json").read_text())

    def test_the_rest_of_settings_json_is_exactly_as_it_was(self) -> None:
        self.old_install()
        ours = {"type": "command", "command": f"bash {self.prefix}/hooks/verify-dispatch/verify-dispatch.sh"}
        mine = {"type": "command", "command": "say café <&> done", "timeout": 5}
        kept = {"zeta": 1.0, "alpha": [2 ** 70, 1e-7, None, True], "env": {"B": "2", "A": " "}}
        was = {**kept, "hooks": {
            "Stop": [{"hooks": [ours]}], "PostToolUse": [
                {"matcher": "Edit", "hooks": [ours, mine]}, {"matcher": "Write", "hooks": [ours]},
                {"matcher": "mine and empty", "hooks": []}],
            "Notification": [], "SessionStart": [{"hooks": [mine]}]}, "model": "opus"}
        path = self.prefix / "settings.json"
        path.write_text(json.dumps(was))
        path.chmod(0o640)
        self.ok()
        left = {**kept, "hooks": {
            "PostToolUse": [{"matcher": "Edit", "hooks": [mine]}, {"matcher": "mine and empty", "hooks": []}],
            "Notification": [], "SessionStart": [{"hooks": [mine]}]}, "model": "opus"}
        self.assertEqual(path.read_text(), json.dumps(left, indent=2) + "\n")
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        path.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [ours]}]}, "model": "opus"}))
        self.ok()
        self.assertEqual(json.loads(path.read_text()), {"model": "opus"}, "no empty list stays behind")

    def test_no_plugin_leaves_the_old_files_even_with_no_old_hook_left(self) -> None:
        self.old_install()
        (self.prefix / "settings.json").write_text('{"model": "opus"}')
        (self.bin / "claude").unlink()
        self.ok()
        self.assertTrue((self.prefix / "skills" / "memory" / "SKILL.md").is_file())
        self.assertFalse((self.home / ".agentm" / "backups").exists())

    def test_a_plugin_claude_reads_from_elsewhere_is_said(self) -> None:
        self.ok()
        (self.home / ".claude-plugins").write_text("/elsewhere/claude\n")
        rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("Claude reads agentm@agentm from /elsewhere/claude/agentm, not", err)

    def test_each_hook_is_registered_once_afterwards(self) -> None:
        self.old_install()
        self.ok()
        plugin = json.loads((self.share / "current/claude/agentm/hooks/hooks.json").read_text())["hooks"]
        ran = [h["command"] for gs in plugin.values() for g in gs for h in g["hooks"]] + self.commands()
        for n in self.hooks:
            if n != "lib":
                moved = {"memory-recall-session-start": "session-start", "memory-recall-prompt-submit": "prompt-submit",
                         "harness-context-session-start": "harness-context", "compaction-marker": "compaction-marker",
                         "compaction-reanchor": "compaction-reanchor", "project-brief-session-start": "project-brief",
                         "vault-worktree-guard": "vault-worktree-guard", "verify-dispatch": "verify-dispatch",
                         "memory-reflect-stop": "reflect-stop", "memory-automemory-note": "automemory-note",
                         "read-only-sessions": "read-only-sessions"}
                runs = f"agentmd\" hook {moved[n]}" if n in moved else f"/{n}.sh"
                self.assertEqual(sum(runs in c for c in ran), 3 if n == "read-only-sessions" else 1, n)  # for three events

    def test_a_source_installs_own_binary_and_its_entry_go(self) -> None:
        # A source install since task 214: a copied hook folder with no script,
        # and an entry that runs the binary it built into the prefix.
        self.old_install()
        folder = self.prefix / "hooks" / "memory-recall-session-start"
        folder.unlink()
        shutil.copytree(_REPO / "harness" / "hooks" / folder.name, folder)
        (self.prefix / "bin").mkdir()
        (self.prefix / "bin" / "agentmd").write_text("built here")
        data = json.loads((self.prefix / "settings.json").read_text())
        for g in data["hooks"]["SessionStart"]:
            for h in g["hooks"]:
                if folder.name in h["command"]:
                    h["command"] = f"{self.prefix}/bin/agentmd hook session-start"
        (self.prefix / "settings.json").write_text(json.dumps(data))
        self.ok()
        self.assertEqual(self.commands(), ["bash ~/.claude/hooks/mine/mine.sh", "say done"])
        self.assertFalse(os.path.lexists(folder))
        self.assertFalse((self.prefix / "bin" / "agentmd").exists())
        backup = next((self.home / ".agentm" / "backups").iterdir())
        self.assertEqual((backup / "bin" / "agentmd").read_text(), "built here")

    def test_a_second_run_has_nothing_to_move(self) -> None:
        self.old_install()
        self.ok()
        self.ok()
        self.assertEqual(len(list((self.home / ".agentm" / "backups").iterdir())), 1)

    def test_a_plugin_that_does_not_install_leaves_the_old_hooks_running(self) -> None:
        self.old_install()
        before = self.commands()
        with mock.patch.dict(os.environ, {"CLAUDE_FAILS": "1"}):
            rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("the Claude plugin was not installed: no network", err)
        self.assertEqual(self.commands(), before)
        self.assertTrue((self.prefix / "hooks" / "lib").is_symlink())
        self.ok()  # and the next run finishes it
        self.assertEqual(len(self.commands()), 2)

    def test_no_claude_leaves_the_old_install_alone(self) -> None:
        (self.bin / "claude").unlink()
        self.old_install()
        before = self.commands()
        rc, out, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("Claude Code: skipped", out)
        self.assertIn("the Claude plugin is not installed", err)
        self.assertEqual(self.commands(), before)
        self.assertTrue((self.prefix / "hooks" / "lib").is_symlink())

    def test_no_claude_and_no_old_install_is_fine(self) -> None:
        (self.bin / "claude").unlink()
        self.ok()

    def test_a_disabled_plugin_leaves_the_old_hooks_running(self) -> None:
        self.old_install()
        before = self.commands()
        with mock.patch.dict(os.environ, {"CLAUDE_ENABLED": "false"}):
            rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("claude plugin enable agentm@agentm", err)
        self.assertEqual(self.commands(), before)
        self.assertTrue((self.prefix / "hooks" / "lib").is_symlink())

    def test_a_plugin_disabled_later_is_the_operators_choice(self) -> None:
        self.old_install()
        self.ok()
        with mock.patch.dict(os.environ, {"CLAUDE_ENABLED": "false"}):
            self.ok()

    def test_the_operators_own_skill_is_not_taken(self) -> None:
        (self.prefix / "skills" / "memory").mkdir(parents=True)
        (self.prefix / "skills" / "memory" / "SKILL.md").write_text("---\nname: memory\n---\nmy own\n")
        self.ok()
        self.assertTrue((self.prefix / "skills" / "memory" / "SKILL.md").is_file())

    def test_the_operators_own_hook_folders_are_not_taken(self) -> None:
        for d in ("lib", "verify-dispatch"):
            (self.prefix / "hooks" / d).mkdir(parents=True)
            (self.prefix / "hooks" / d / "mine.sh").write_text("x\n")
        (self.prefix / "scripts").mkdir()
        (self.prefix / "scripts" / "telemetry.sh").write_text("my own\n")
        self.ok()
        self.assertEqual(sorted(p.name for p in (self.prefix / "hooks").iterdir()), ["lib", "verify-dispatch"])
        self.assertTrue((self.prefix / "scripts" / "telemetry.sh").is_file())

    def test_a_copied_install_is_moved_like_a_linked_one(self) -> None:
        for h in self.hooks:
            shutil.copytree(_REPO / "harness" / "hooks" / h, self.prefix / "hooks" / h)
        self.ok()
        self.assertEqual(list((self.prefix / "hooks").iterdir()), [])

    def test_a_settings_file_that_is_a_link_stays_one(self) -> None:
        self.old_install()
        real = self.root / "dotfiles-settings.json"
        shutil.move(str(self.prefix / "settings.json"), real)
        (self.prefix / "settings.json").symlink_to(real)
        self.ok()
        self.assertTrue((self.prefix / "settings.json").is_symlink())
        self.assertEqual(len(self.commands()), 2)

    def test_an_unreadable_settings_file_is_left_and_said(self) -> None:
        self.old_install()
        (self.prefix / "settings.json").write_text("{not json")
        rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("would run beside the plugin's", err)
        self.assertEqual((self.prefix / "settings.json").read_text(), "{not json")
        self.assertTrue((self.prefix / "hooks" / "lib").is_symlink())

    def test_antigravity_runs_from_current_before_the_old_hooks_go(self) -> None:
        self.old_install()
        (self.home / ".gemini").mkdir()
        _stub(self.bin / "agy", 'echo "agy $*" >> "$CALLS"\n[[ "$1 $2" == "plugin install" ]] && cp -R "$3" "$HOME/agy-plugin"\nexit 0\n')
        rc, _, err = self.run_it()
        self.assertNotIn("Antigravity plugin", err)
        hooks = (self.home / "agy-plugin" / "hooks.json").read_text()
        self.assertIn('/.local/share/agentm/current}/bin/agentmd\\" hook verify-dispatch', hooks)
        self.assertNotIn(".claude/", hooks)
        self.assertEqual(sorted(p.name for p in (self.prefix / "hooks").iterdir()), ["mine"])

    def test_antigravity_failing_keeps_the_hooks_it_still_runs(self) -> None:
        self.old_install()
        (self.home / ".gemini").mkdir()
        _stub(self.bin / "agy", "echo refused >&2; exit 1\n")
        rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("the Antigravity plugin was not installed", err)
        self.assertTrue((self.prefix / "hooks" / "lib").is_symlink())
        self.assertEqual(len(self.commands()), 2, "Claude's own move is done")

    def test_no_agy_on_path_keeps_the_hooks_its_plugin_still_runs(self) -> None:
        self.old_install()
        plugin = self.home / ".gemini" / "config" / "plugins" / "agentm"
        plugin.mkdir(parents=True)
        (plugin / "hooks.json").write_text(f"bash {self.prefix}/hooks/verify-dispatch/verify-dispatch.sh")
        rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("`agy` is not on PATH", err)
        self.assertTrue((self.prefix / "hooks" / "lib").is_symlink())
        self.assertEqual(len(self.commands()), 2)


_LAUNCHCTL = r'''
echo "$*" >> "$CALLS"
L="$HOME/loaded"; mkdir -p "$L"
case "$1" in
  print) [[ -e "$L/${2##*/}" ]] && { echo "	path = $(cat "$L/${2##*/}")"; echo "	state = ${RUNNER_STATE:-not running}"; true; } ;;
  bootout) [[ -n "${BOOTOUT_FAILS:-}" ]] && exit 5; rm -f "$L/${2##*/}" ;;
  bootstrap) [[ -n "${BOOTSTRAP_FAILS:-}" ]] && exit 5; echo "$3" > "$L/$(basename "$3" .plist)" ;;
  kickstart) exit 0 ;;
esac
'''


class _Launchd(_Case):
    """The mac step, against a stub launchctl."""

    def setUp(self) -> None:
        super().setUp()
        os.environ["CALLS"] = str(self.calls)
        os.environ["AGENTM_SERVICE_MANAGER"] = "launchd"
        _stub(self.bin / "launchctl", _LAUNCHCTL)
        self.daemon_answers()
        self.agents = self.home / "Library" / "LaunchAgents"
        self.agents.mkdir(parents=True)
        self.clone = self.home / "Antigravity" / "agentm"
        (self.clone / ".harness" / "jobs").mkdir(parents=True)
        (self.clone / ".harness" / "jobs" / "a.yaml").write_text(
            "schedule: daily\nlookback: 3d\ncommand: echo hi\ndry_run: false\n")
        self.old_state = self.home / ".cache" / "agentm" / "runner"
        self.old_state.mkdir(parents=True)
        (self.old_state / "a.json").write_text(json.dumps({"status": "done", "last_run": 100}))
        (self.old_state / "last-cycle.json").write_text(json.dumps({"at": 100}))

    def plist(self, script: str) -> Path:
        p = self.agents / "com.agentm.runner.plist"
        p.write_bytes(plistlib.dumps({"Label": "com.agentm.runner", "StartInterval": 3600, "RunAtLoad": True,
                                      "EnvironmentVariables": {"PATH": "/x"},
                                      "ProgramArguments": ["/bin/bash", script, "run"]}))
        return p

    def load(self, *labels: str, path: str = "") -> None:
        """Loaded in launchd, from this HOME's agent file unless `path` names another."""
        (self.home / "loaded").mkdir(exist_ok=True)
        for label in labels:
            (self.home / "loaded" / label).write_text((path or str(self.agents / f"{label}.plist")) + "\n")

    def fresh(self) -> None:
        """No runner to move: the daemon's job alone."""
        shutil.rmtree(self.clone)
        shutil.rmtree(self.old_state)


class TestLaunchdDaemon(_Launchd):
    def test_a_rollback_restarts_the_daemon(self) -> None:
        self.load("com.agentm.daemon")
        self.fresh()
        self.ok("--version", _V1)
        self.ok("--version", _V2)
        self.calls.unlink()
        self.ok("--rollback")
        self.assertIn("kickstart -k", self.calls.read_text())

    def test_a_daemon_that_does_not_come_back_is_said(self) -> None:
        self.load("com.agentm.daemon")
        self.daemon_is_down()
        self.fresh()
        rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("does not answer", err)

    def test_the_daemons_job_is_written_and_started(self) -> None:
        self.fresh()
        out = self.ok()
        self.assertEqual(sorted(p.name for p in self.agents.iterdir()), ["com.agentm.daemon.plist"])
        data = plistlib.loads((self.agents / "com.agentm.daemon.plist").read_bytes())
        self.assertEqual(data["ProgramArguments"], [str(self.home / ".local" / "bin" / "agentmd"), "serve"])
        self.assertEqual((data["RunAtLoad"], data["KeepAlive"], data["ThrottleInterval"]), (True, True, 10))
        self.assertTrue((self.home / "Library" / "Logs" / "agentm").is_dir())
        calls = self.calls.read_text()
        self.assertIn(f"bootstrap gui/{os.getuid()} {self.agents}/com.agentm.daemon.plist", calls)
        self.assertIn(f"kickstart gui/{os.getuid()}/com.agentm.daemon", calls)
        self.assertIn("memory daemon started (launchd)", out)

    def test_the_job_is_the_one_a_clones_installer_writes(self) -> None:
        """This one and install.sh --daemon's plist, field for field."""
        self.fresh()
        self.ok()
        text = (_REPO / "install.sh").read_text(encoding="utf-8")
        body = text.split('cat > "$DAEMON_PLIST" << PLISTEOF\n', 1)[1].split("\nPLISTEOF\n", 1)[0]
        for name, value in (("DAEMON_LABEL", "com.agentm.daemon"), ("DAEMON_BIN_DIR", f"{self.home}/.local/bin"),
                            ("DAEMON_BIN", f"{self.home}/.local/bin/agentmd"),
                            ("DAEMON_LOG_DIR", f"{self.home}/Library/Logs/agentm")):
            self.assertIn(f'{name}="', text)  # install.sh still sets it
            body = body.replace(f"${name}", value)
        self.assertEqual(plistlib.loads((self.agents / "com.agentm.daemon.plist").read_bytes()), plistlib.loads(body.encode()))

    def test_a_second_run_leaves_the_daemon_alone(self) -> None:
        self.fresh()
        self.ok()
        path = self.agents / "com.agentm.daemon.plist"
        before = (path.read_bytes(), path.stat().st_mtime_ns)
        self.calls.unlink()
        out = self.ok()
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)
        self.assertNotIn("bootstrap", self.calls.read_text())
        self.assertNotIn("kickstart", self.calls.read_text())
        self.assertIn("memory daemon running (launchd)", out)

    def test_a_new_daemon_binary_restarts_it(self) -> None:
        self.fresh()
        self.ok("--version", _V1)
        self.calls.unlink()
        self.ok("--version", _V2)
        self.assertIn("kickstart -k", self.calls.read_text())

    def test_the_operators_own_job_is_kept(self) -> None:
        self.fresh()
        mine = plistlib.dumps({"Label": "com.agentm.daemon", "ProgramArguments": ["/opt/agentmd", "serve", "-x"]})
        (self.agents / "com.agentm.daemon.plist").write_bytes(mine)
        self.ok()
        self.assertEqual((self.agents / "com.agentm.daemon.plist").read_bytes(), mine)
        self.assertIn("bootstrap", self.calls.read_text())

    def test_a_job_that_does_not_load_is_said(self) -> None:
        self.fresh()
        os.environ["BOOTSTRAP_FAILS"] = "1"
        rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("the memory daemon: its launchd job did not load", err)

    def test_no_service_manager_leaves_the_daemon_to_its_owner(self) -> None:
        self.fresh()
        os.environ["AGENTM_SERVICE_MANAGER"] = "none"
        out = self.ok()
        self.assertEqual(list(self.agents.iterdir()), [])
        self.assertNotIn("com.agentm.daemon", self.calls.read_text() if self.calls.exists() else "")
        self.assertIn("run `agentmd serve` yourself", out)

    def test_an_unknown_service_manager_is_said(self) -> None:
        self.fresh()
        os.environ["AGENTM_SERVICE_MANAGER"] = "runit"
        rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("is not launchd, systemd or none", err)

    def test_an_update_moves_everything_together(self) -> None:
        self.fresh()
        bins, service = self.home / ".local" / "bin", self.agents / "com.agentm.daemon.plist"

        def here() -> tuple:
            cfg = json.loads((self.home / ".claude" / ".agentm-config.json").read_text())
            return (_pointed_at(self.share / "current"), (bins / "agentmd").read_text(), (bins / "agentmdream").read_text(),
                    cfg["harness_version"], service.read_bytes())
        self.ok("--version", _V1)
        before = here()
        # As plistlib writes it, so a source install's and this one's read the same.
        self.assertEqual(before[4], plistlib.dumps(plistlib.loads(before[4])))
        self.ok("--version", _V2)
        after = here()
        self.assertEqual((after[0], after[3], after[4]), (_V2, f"v{_V2}", before[4]))
        for old, new in zip(before[1:3], after[1:3]):
            self.assertEqual(new, old.replace(_V1, _V2))
        latest = self.site / "latest" / "download" / _NAMES[_V4]
        latest.write_bytes(latest.read_bytes()[:-1])
        self.refused(saying="does not match its checksum")
        self.assertEqual(here(), after)

    def test_a_wait_that_is_no_number_is_said(self) -> None:
        self.fresh()
        for set_to in ("Inf", "-5"):
            os.environ["AGENTM_DAEMON_HEALTH_TIMEOUT"] = set_to
            rc, _, err = self.run_it("--version", _V1)
            self.assertEqual(rc, 3, err)
            self.assertIn(f"AGENTM_DAEMON_HEALTH_TIMEOUT={set_to} is not a whole number of seconds", err)

    def test_a_restart_that_failed_is_tried_again(self) -> None:
        self.fresh()
        self.ok("--version", _V1)
        _stub(self.bin / "launchctl", '[ "$1" = kickstart ] && exit 1\n' + _LAUNCHCTL)
        rc, _, err = self.run_it("--version", _V2)
        self.assertEqual((rc, self.state()[0]), (3, _V2), err)
        _stub(self.bin / "launchctl", _LAUNCHCTL)
        self.calls.unlink()
        self.ok("--version", _V2)
        self.assertIn("kickstart -k", self.calls.read_text())
        self.calls.unlink()
        self.ok("--version", _V2)  # and not a third time
        self.assertNotIn("kickstart", self.calls.read_text())


class TestLaunchd(_Launchd):
    """The runner's job, and taking both away."""

    def test_the_runner_reads_its_own_home(self) -> None:
        self.fresh()
        self.ok()
        self.assertTrue((self.home / ".agentm" / "runner" / "jobs").is_dir())

    @unittest.skipUnless(sys.platform == "darwin", "launchd is the Mac's")
    def test_the_runner_moves_its_jobs_then_runs_current(self) -> None:
        p = self.plist(f"{self.clone}/scripts/agentm-runner.sh")
        self.load("com.agentm.runner", "com.agentm.daemon")
        self.ok()
        data = plistlib.loads(p.read_bytes())
        self.assertEqual(data["ProgramArguments"], ["/bin/bash", f"{self.share}/current/scripts/agentm-runner.sh", "run"])
        self.assertEqual((data["StartInterval"], data["EnvironmentVariables"]), (3600, {"PATH": "/x"}))
        new = self.home / ".agentm" / "runner"
        self.assertTrue((new / "jobs" / "a.yaml").is_file())
        self.assertEqual(json.loads((new / "state" / "a.json").read_text())["last_run"], 100)
        calls = [c for c in self.calls.read_text().splitlines() if not c.startswith("print")]
        uid = os.getuid()
        self.assertEqual(calls, [f"kickstart -k gui/{uid}/com.agentm.daemon", f"bootout gui/{uid}/com.agentm.runner",
                                 f"bootstrap gui/{uid} {p}"])
        self.assertTrue((self.clone / ".harness" / "jobs" / "a.yaml").is_file())

    @unittest.skipUnless(sys.platform == "darwin", "launchd is the Mac's")
    def test_a_runner_already_on_current_is_left_running(self) -> None:
        self.plist(f"{self.share}/current/scripts/agentm-runner.sh")
        self.load("com.agentm.runner")
        shutil.rmtree(self.old_state)
        self.ok()
        self.assertNotIn("bootout", self.calls.read_text())

    @unittest.skipUnless(sys.platform == "darwin", "launchd is the Mac's")
    def test_a_job_made_from_the_template_already_runs_current(self) -> None:
        body = (_REPO / "templates" / "triggers" / "com.agentm.runner.plist").read_bytes()
        (self.agents / "com.agentm.runner.plist").write_bytes(body.replace(b"__HOME__", str(self.home).encode()))
        self.load("com.agentm.runner")
        shutil.rmtree(self.old_state)
        self.ok()
        self.assertNotIn("bootout", self.calls.read_text())

    @unittest.skipUnless(sys.platform == "darwin", "launchd is the Mac's")
    def test_a_running_cycle_stops_the_update_before_anything_moves(self) -> None:
        self.plist(f"{self.clone}/scripts/agentm-runner.sh")
        self.load("com.agentm.runner")
        (self.old_state / "a.json").write_text(json.dumps({"status": "start", "started_at": 200}))
        rc, _, err = self.run_it()
        self.assertEqual(rc, 1)
        self.assertIn("a cycle is running (a)", err)
        self.assertEqual(self.state()[0], None)
        self.assertFalse((self.home / ".agentm").exists())
        self.assertNotIn("bootout", self.calls.read_text())

    @unittest.skipUnless(sys.platform == "darwin", "launchd is the Mac's")
    def test_a_tree_with_no_jobs_stops_it_too(self) -> None:
        self.plist(f"{self.root}/elsewhere/scripts/agentm-runner.sh")
        rc, _, err = self.run_it()
        self.assertEqual((rc, self.state()[0]), (1, None))
        self.assertIn("no jobs found", err)

    @unittest.skipUnless(sys.platform == "darwin", "launchd is the Mac's")
    def test_jobs_that_do_not_move_leave_the_old_trigger(self) -> None:
        p = self.plist(f"{self.clone}/scripts/agentm-runner.sh")
        self.load("com.agentm.runner")
        before = p.read_bytes()

        def late(top: Path) -> None:
            script = top / "scripts" / "agentm-runner.sh"
            first, rest = script.read_text().split("\n", 1)
            script.write_text(f'{first}\n[[ -n "${{MOVE_FAILS:-}}" && "$*" != *--check* ]] && {{ echo "disk full" >&2; exit 1; }}\n{rest}')
        self.repack(_V2, late)
        with mock.patch.dict(os.environ, {"MOVE_FAILS": "1"}):
            rc, _, err = self.run_it("--version", _V2)
        self.assertEqual(rc, 3)
        self.assertIn(f"it still runs {self.clone}: disk full", err)
        self.assertEqual(p.read_bytes(), before)
        self.assertTrue((self.home / "loaded" / "com.agentm.runner").exists(), "the old job runs again")
        self.ok()
        self.assertIn("current", plistlib.loads(p.read_bytes())["ProgramArguments"][1])

    @unittest.skipUnless(sys.platform == "darwin", "launchd is the Mac's")
    def test_a_job_that_does_not_load_again_is_said(self) -> None:
        self.plist(f"{self.clone}/scripts/agentm-runner.sh")
        self.load("com.agentm.runner")
        with mock.patch.dict(os.environ, {"BOOTSTRAP_FAILS": "1"}):
            rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("launchctl bootstrap", err)
        self.assertFalse((self.home / "loaded" / "com.agentm.runner").exists())
        self.ok()  # the next run loads it
        self.assertTrue((self.home / "loaded" / "com.agentm.runner").exists())
        self.calls.unlink()
        self.ok()
        self.assertNotIn("bootstrap", self.calls.read_text())

    @unittest.skipUnless(sys.platform == "darwin", "launchd is the Mac's")
    def test_a_cycle_launchd_is_running_stops_it(self) -> None:
        self.plist(f"{self.clone}/scripts/agentm-runner.sh")
        self.load("com.agentm.runner")
        with mock.patch.dict(os.environ, {"RUNNER_STATE": "running"}):
            rc, _, err = self.run_it()
        self.assertEqual((rc, self.state()[0]), (1, None))
        self.assertIn("a runner cycle is running", err)

    @unittest.skipUnless(sys.platform == "darwin", "launchd is the Mac's")
    def test_a_cycle_that_starts_later_is_not_killed(self) -> None:
        p = self.plist(f"{self.clone}/scripts/agentm-runner.sh")
        self.load("com.agentm.runner")
        before = p.read_bytes()
        # From the moment `current` is there, which is after the first look.
        _stub(self.bin / "launchctl", f'[[ -L "{self.share}/current" ]] && RUNNER_STATE="${{LATER:-}}"\n' + _LAUNCHCTL)
        os.environ["LATER"] = "running"
        rc, _, err = self.run_it()
        self.assertEqual((rc, self.state()[0]), (3, _V4))
        self.assertIn("a runner cycle is running", err)
        self.assertNotIn("bootout", self.calls.read_text())
        self.assertEqual(p.read_bytes(), before)
        self.assertFalse((self.home / ".agentm" / "runner").exists())
        del os.environ["LATER"]
        self.ok()
        self.assertIn("current", plistlib.loads(p.read_bytes())["ProgramArguments"][1])

    @unittest.skipUnless(sys.platform == "darwin", "launchd is the Mac's")
    def test_the_jobs_move_from_where_launchd_keeps_them_not_the_shell(self) -> None:
        self.plist(f"{self.clone}/scripts/agentm-runner.sh")
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.root / "xdg"),
                                          "AGENTM_RUNNER_HOME": str(self.root / "elsewhere")}):
            self.ok()
        new = self.home / ".agentm" / "runner"
        self.assertEqual(json.loads((new / "state" / "a.json").read_text())["last_run"], 100)
        self.assertFalse((self.root / "elsewhere").exists())

    @unittest.skipUnless(sys.platform == "darwin", "launchd is the Mac's")
    def test_a_runner_folder_the_job_itself_names_is_the_one_used(self) -> None:
        at = self.plist(f"{self.clone}/scripts/agentm-runner.sh")
        job = plistlib.loads(at.read_bytes())
        job["EnvironmentVariables"]["AGENTM_RUNNER_HOME"] = str(self.root / "own")
        at.write_bytes(plistlib.dumps(job))
        self.ok()
        self.assertEqual(json.loads((self.root / "own" / "state" / "a.json").read_text())["last_run"], 100)

    def test_removing_it_unloads_and_deletes_the_job(self) -> None:
        self.fresh()
        self.ok()
        self.ok("--uninstall")
        self.assertIn(f"bootout gui/{os.getuid()}/com.agentm.daemon", self.calls.read_text())
        self.assertFalse((self.agents / "com.agentm.daemon.plist").exists())
        self.assertFalse((self.home / "loaded" / "com.agentm.daemon").exists())
        self.ok("--uninstall")  # a second time finds nothing to do

    def test_uninstall_unloads_and_deletes_both_jobs(self) -> None:
        self.fresh()
        runner = self.plist(f"{self.share}/current/scripts/agentm-runner.sh")
        self.load("com.agentm.runner")
        self.ok()
        self.ok("--uninstall")
        self.assertEqual(list(self.agents.iterdir()), [])
        calls = self.calls.read_text()
        uid = os.getuid()
        self.assertIn(f"bootout gui/{uid}/com.agentm.daemon", calls)
        self.assertIn(f"bootout gui/{uid}/com.agentm.runner", calls)
        self.assertEqual(list((self.home / "loaded").iterdir()), [])
        self.assertFalse(runner.exists())

    def test_uninstall_leaves_a_job_loaded_from_another_home(self) -> None:
        """A scratch HOME's install writes its own agent file but finds the
        machine's job already loaded; its uninstall must not unload that job."""
        self.fresh()
        self.load("com.agentm.daemon", path=str(self.root / "other-home" / "com.agentm.daemon.plist"))
        self.ok()
        self.assertTrue((self.agents / "com.agentm.daemon.plist").is_file())
        out = self.ok("--uninstall")
        self.assertNotIn("bootout", self.calls.read_text())
        self.assertTrue((self.home / "loaded" / "com.agentm.daemon").exists())
        self.assertFalse((self.agents / "com.agentm.daemon.plist").exists())
        self.assertIn("that job stays loaded", out)

    def test_a_job_that_will_not_unload_keeps_what_it_runs(self) -> None:
        self.fresh()
        self.ok()
        os.environ["BOOTOUT_FAILS"] = "1"
        rc, _, err = self.run_it("--uninstall")
        self.assertEqual(rc, 3)
        self.assertIn("the memory daemon's launchd job did not unload", err)
        self.assertTrue((self.agents / "com.agentm.daemon.plist").is_file())
        self.assertTrue((self.home / ".local" / "bin" / "agentmd").is_file())
        self.assertTrue((self.share / "current").exists())
        del os.environ["BOOTOUT_FAILS"]
        self.ok("--uninstall")
        self.assertFalse(self.share.exists())

    def test_uninstall_leaves_a_job_whose_file_is_not_in_this_home(self) -> None:
        """launchd's jobs are the login user's: a scratch HOME's uninstall must
        not unload the machine's own."""
        self.fresh()
        self.load("com.agentm.daemon", "com.agentm.runner")
        self.ok("--uninstall")
        self.assertNotIn("bootout", self.calls.read_text() if self.calls.exists() else "")
        self.assertEqual(sorted(p.name for p in (self.home / "loaded").iterdir()),
                         ["com.agentm.daemon", "com.agentm.runner"])



_SYSTEMCTL = r'''
echo "systemctl $*" >> "$CALLS"
[[ -n "${NO_USER_MANAGER:-}" ]] && { echo "Failed to connect to bus: No medium found" >&2; exit 1; }
S="$HOME/systemd-state"; mkdir -p "$S"
[[ "$1" == "--user" ]] || exit 97
case "$2" in
  daemon-reload) ;;
  is-enabled) [[ -e "$S/enabled" ]] ;;
  is-active) [[ -e "$S/active" ]] ;;
  enable) touch "$S/enabled" ;;
  start|restart) touch "$S/active" ;;
  disable) rm -f "$S/enabled"; [[ "$3" == "--now" ]] && rm -f "$S/active"; true ;;
  show) f="${FRAGMENT_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user}/$6"; [[ -e "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$6" ]] && echo "$f"; true ;;
  *) exit 98 ;;
esac
'''


class _Systemd(_Case):
    """The Linux step, against a stub systemctl."""

    def setUp(self) -> None:
        super().setUp()
        os.environ.update(CALLS=str(self.calls), AGENTM_SERVICE_MANAGER="systemd")
        _stub(self.bin / "systemctl", _SYSTEMCTL)
        self.daemon_answers()
        self.unit = self.home / ".config" / "systemd" / "user" / "agentmd.service"


class TestSystemdDaemon(_Systemd):
    def test_the_unit_is_written_enabled_and_started(self) -> None:
        out = self.ok()
        self.assertEqual(self.unit.read_bytes(), (_REPO / "templates" / "services" / "agentmd.service").read_bytes())
        calls = self.calls.read_text().splitlines()
        self.assertEqual([c for c in calls if " is-" not in c], [
            "systemctl --user daemon-reload", "systemctl --user enable agentmd.service",
            "systemctl --user start agentmd.service"])
        self.assertIn("memory daemon started (systemd)", out)

    def test_a_second_run_changes_nothing(self) -> None:
        self.ok()
        before = self.unit.stat().st_mtime_ns
        self.calls.unlink()
        self.ok()
        self.assertEqual(self.unit.stat().st_mtime_ns, before)
        self.assertEqual([c for c in self.calls.read_text().splitlines() if " is-" not in c], [])

    def test_a_new_daemon_binary_restarts_it(self) -> None:
        self.ok("--version", _V1)
        self.calls.unlink()
        self.ok("--version", _V2)
        self.assertIn("systemctl --user restart agentmd.service", self.calls.read_text())

    def test_the_unit_follows_xdg_config_home(self) -> None:
        os.environ["XDG_CONFIG_HOME"] = str(self.root / "xdg")
        self.ok()
        self.assertTrue((self.root / "xdg" / "systemd" / "user" / "agentmd.service").is_file())
        self.assertFalse(self.unit.exists())

    def test_no_user_manager_is_said(self) -> None:
        os.environ["NO_USER_MANAGER"] = "1"
        rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("is a systemd user manager running?", err)


class TestSystemd(_Systemd):
    """Taking it away."""

    def test_removing_it_disables_and_deletes_the_unit(self) -> None:
        self.ok()
        self.ok("--uninstall")
        self.assertIn("systemctl --user disable --now agentmd.service", self.calls.read_text())
        self.assertFalse(self.unit.exists())
        self.assertFalse((self.home / "systemd-state" / "active").exists())
        self.assertTrue(self.calls.read_text().rstrip().endswith("systemctl --user daemon-reload"))

    def test_uninstall_leaves_a_unit_run_from_another_home(self) -> None:
        self.ok()
        os.environ["FRAGMENT_DIR"] = str(self.root / "other-home")
        self.calls.unlink()
        out = self.ok("--uninstall")
        self.assertNotIn("disable", self.calls.read_text())
        self.assertFalse(self.unit.exists())
        self.assertIn("that unit stays", out)

    def test_uninstall_takes_the_runner_units_too(self) -> None:
        self.ok()
        for u in ("agentm-runner.service", "agentm-runner.timer"):
            (self.unit.parent / u).write_text("[Unit]\n")
        self.ok("--uninstall")
        self.assertEqual(list(self.unit.parent.iterdir()), [])
        calls = self.calls.read_text()
        self.assertIn("systemctl --user disable --now agentmd.service", calls)
        self.assertIn("systemctl --user disable --now agentm-runner.timer", calls)


_AGY = r'''
echo "agy $*" >> "$CALLS"
case "$*" in
  "plugin install "*) mkdir -p "$HOME/.gemini/config/plugins/agentm" ;;
  "plugin list --json") if [[ -d "$HOME/.gemini/config/plugins/agentm" ]]; then echo '[{"name":"agentm"},{"name":"other"}]'; else echo '[{"name":"other"}]'; fi ;;
  "plugin uninstall agentm") rm -rf "$HOME/.gemini/config/plugins/agentm" ;;
  "mcp list") [[ -f "$HOME/.agy-mcp" ]] && echo "agentmemory  $(cat "$HOME/.agy-mcp")"; true ;;
  "mcp add agentmemory "*) echo "$4" > "$HOME/.agy-mcp" ;;
  "mcp remove agentmemory") [[ -f "$HOME/.agy-mcp" ]] || exit 1; rm "$HOME/.agy-mcp" ;;
  *) exit 98 ;;
esac
'''


class TestMemoryTools(_Case):
    """Registration with each host, once the daemon answers."""

    def setUp(self) -> None:
        super().setUp()
        os.environ["CALLS"] = str(self.calls)
        _stub(self.bin / "claude", _CLAUDE)
        _stub(self.bin / "agy", _AGY)
        (self.home / ".gemini").mkdir()
        self.daemon_answers()
        self.url = f"http://127.0.0.1:{self.port}/mcp"

    def test_both_hosts_get_the_tools_once(self) -> None:
        self.ok()
        self.ok()
        url = self.url
        self.assertEqual((self.home / ".claude-mcp").read_text().strip(), url)
        self.assertEqual((self.home / ".agy-mcp").read_text().strip(), url)
        self.assertEqual(self.calls.read_text().count("claude mcp add"), 1)

    def test_a_registration_at_another_address_is_replaced(self) -> None:
        (self.home / ".claude-mcp").write_text("http://127.0.0.1:9999/mcp\n")
        self.ok()
        self.assertEqual((self.home / ".claude-mcp").read_text().strip(), self.url)

    def test_a_daemon_that_does_not_answer_registers_nothing(self) -> None:
        self.daemon_is_down()
        self.ok()
        self.assertFalse((self.home / ".claude-mcp").exists())
        self.assertFalse((self.home / ".agy-mcp").exists())

    def test_unregistering_takes_them_out_of_both(self) -> None:
        self.ok()
        self.ok("--uninstall")
        self.assertFalse((self.home / ".claude-mcp").exists())
        self.assertFalse((self.home / ".agy-mcp").exists())
        self.ok("--uninstall")  # nothing left to take out


class TestAnEarlierRelease(_Case):
    """One whose package holds nothing made for Antigravity, as a rollback can reach."""

    def test_its_own_script_makes_the_plugin(self) -> None:
        (self.home / ".gemini").mkdir()
        _stub(self.bin / "agy", '[[ "$1 $2" == "plugin install" ]] && cp -R "$3" "$HOME/agy-plugin"\nexit 0\n')

        def earlier(top: Path) -> None:
            shutil.rmtree(top / "antigravity")
            shutil.copy2(_HERE / "emit_agy_hooks.py", top / "scripts")
        self.repack(_V2, earlier)
        self.ok("--version", _V2)
        self.assertIn("agentmd", (self.home / "agy-plugin" / "hooks.json").read_text())
        self.assertFalse((self.home / ".gemini" / "GEMINI.md").exists())
        self.ok("--version", _V3)
        rules = self.home / ".gemini" / "GEMINI.md"
        rules.write_text("# Mine\n\n" + rules.read_text())
        os.utime(rules, (1, 1))
        shutil.rmtree(self.home / "agy-plugin")
        self.ok("--version", _V2)  # back: the rules stay as they are
        self.assertTrue((self.home / "agy-plugin" / "hooks.json").is_file())
        self.ok("--version", _V3)
        self.assertEqual(rules.stat().st_mtime, 1, "rules that say the same are not written again")


@unittest.skipUnless(sys.platform == "darwin", "AgentM Watch works on a Mac")
class TestAgentMWatchInAntigravity(_Case):
    """The event watcher's helper, as a file the app reads. Nothing here switches it on."""

    def setUp(self) -> None:
        super().setUp()
        self.config = self.home / ".gemini" / "config"
        self.helper = self.config / "sidecars" / "agentm-watch" / "sidecar.json"

    def test_it_comes_with_the_release_and_goes_with_it(self) -> None:
        self.config.mkdir(parents=True)
        mine = self.config / "sidecars" / "mine" / "sidecar.json"
        mine.parent.mkdir(parents=True)
        mine.write_text("{}")
        settings = self.config / "config.json"
        settings.write_text('{"sidecars":{}}')
        self.assertIn("AgentM Watch", self.ok("--version", _V2))
        its = json.loads(self.helper.read_text())
        self.assertEqual(its["display_name"], "AgentM Watch")
        self.assertNotIn("agent_permissions", its)
        os.utime(self.helper, (1, 1))
        self.assertNotIn("AgentM Watch", self.ok("--version", _V3))
        self.assertEqual(self.helper.stat().st_mtime, 1, "one that says the same is not written again")

        self.repack(_V2, lambda top: shutil.rmtree(top / "templates" / "antigravity"))
        shutil.rmtree(self.share / "releases" / _V2, ignore_errors=True)
        self.ok("--version", _V2)  # back to a release whose program has no helper
        self.assertFalse(self.helper.parent.exists())
        self.ok("--version", _V3)
        self.assertTrue(self.helper.is_file())
        self.ok("--uninstall")
        self.assertFalse(self.helper.parent.exists())
        self.assertEqual(mine.read_text(), "{}")
        self.assertEqual(settings.read_text(), '{"sidecars":{}}', "only the person switches it on")

    def test_without_antigravity_there_is_none(self) -> None:
        self.ok()
        self.assertFalse((self.home / ".gemini").exists())


class TestTheVaultsCheck(_Case):
    def test_a_link_to_nowhere_is_not_written_through(self) -> None:
        self.ok()
        check, planted = self.home / "agentm-memory" / ".harness" / "verify.sh", self.home / "planted"
        check.unlink()
        check.symlink_to(planted)
        self.assertIn("is not AgentM's", self.ok())
        self.assertFalse(planted.exists())

    def test_a_release_with_one_of_the_two_gives_that_one(self) -> None:
        for v, gone in ((_V1, "vault-verify.ps1"), (_V2, "vault-verify.sh")):
            self.repack(v, lambda top: (top / "templates" / gone).unlink())
            vault = self.home / "agentm-memory"
            for _ in range(4):  # whichever is looked at first
                shutil.rmtree(vault / ".harness", ignore_errors=True)
                self.ok("--version", v)
                self.assertEqual([p.name for p in (vault / ".harness").iterdir()],
                                 ["verify.sh" if gone.endswith("ps1") else "verify.ps1"])


class TestOneAnswerWithThePython(_Case):
    """What the update writes, against the script a source install runs for it."""

    def test_antigravitys_rules(self) -> None:
        import payload_render
        body = payload_render.render_local((_REPO / "templates" / "agentmemory-context.md").read_text())
        (self.root / "body.md").write_text(body)
        section = "<!-- AGENTMEMORY:BEGIN — an older line -->\n\nold\n\n<!-- AGENTMEMORY:END -->"
        self.ok("--version", _V1)
        (self.home / ".gemini").mkdir()
        mine, theirs = self.home / ".gemini" / "GEMINI.md", self.root / "theirs.md"
        for was in (None, "", "\n", "# Mine\n", "# Mine", "# Mine\n\n", "# Mine\r\n", section, section + "\n",
                    f"# Mine\n\n{section}\n\nafter\n", f"{section}\nx\n{section}\n", "<!-- AGENTMEMORY:BEGIN\n",
                    "caf\u00e9 \\1 \\g<0>\n", f"# Mine\n\n{section}\n\\2\n"):
            with self.subTest(was=was):
                for f in (mine, theirs):
                    f.unlink(missing_ok=True)
                    if was is not None:
                        f.write_bytes(was.encode())
                for _ in range(2):  # and again, over its own
                    self.ok("--version", _V1)
                    subprocess.run([sys.executable, str(_HERE / "merge-managed-section.py"), str(theirs),
                                    str(self.root / "body.md")], check=True, capture_output=True)
                    self.assertEqual(mine.read_bytes(), theirs.read_bytes())

    def test_the_vaults_save_time_check(self) -> None:
        self.ok("--version", _V1)
        ours, theirs = self.home / "agentm-memory" / ".harness", self.root / "vault" / ".harness"
        for was in (None, "", "# vault-verify (AgentM)\nold\n", "#!/bin/bash\n# mine\n", "1\n2\n3\nvault-verify (AgentM)\n"):
            for name in ("verify.sh", "verify.ps1"):
                with self.subTest(was=was, name=name):
                    for d in (ours, theirs):
                        shutil.rmtree(d, ignore_errors=True)
                        d.parent.mkdir(exist_ok=True)
                        if was is not None:
                            d.mkdir()
                            (d / name).write_text(was)
                    self.ok("--version", _V1)
                    subprocess.run([sys.executable, str(_HERE / "vault_note_check.py"), "--install", "--vault",
                                    str(theirs.parent)], check=True, capture_output=True)
                    self.assertEqual(*({f.name: (f.read_text(), f.stat().st_mode & 0o777) for f in d.iterdir()}
                                       for d in (ours, theirs)))


class TestMemoryFolder(_Case):
    def config(self) -> dict:
        return json.loads((self.home / ".claude" / ".agentm-config.json").read_text())

    def test_a_new_machine_gets_one_in_home(self) -> None:
        out = self.ok()
        folder = self.home / "agentm-memory"
        self.assertTrue(folder.is_dir())
        self.assertEqual(self.config()["plugins.obsidian-vault.vault_path"], str(folder))
        # The backend stays unchosen: `vault` needs crickets' obsidian-vault
        # plugin, and without it every plan lookup refuses to run.
        self.assertNotIn("storage.backend", self.config())
        self.assertIn(f"memory folder: {folder}", out)

    def test_a_chosen_vault_backend_is_kept(self) -> None:
        cfg = self.home / ".claude" / ".agentm-config.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"schema_version": 2, "storage.backend": "vault"}))
        self.ok()
        self.assertEqual(self.config()["storage.backend"], "vault")
        self.assertEqual(self.config()["plugins.obsidian-vault.vault_path"], str(self.home / "agentm-memory"))

    def test_plans_still_resolve_without_the_vault_plugin(self) -> None:
        """The clone-free failure: an explicit vault backend with no plugin refuses."""
        self.ok()
        project = self.root / "project"
        (project / ".harness").mkdir(parents=True)
        (project / ".harness" / "PLAN.md").write_text("# Plan: x\n")
        # A project that names its vault project resolves the storage backend.
        (project / ".harness" / "project.json").write_text(json.dumps({"vault_project": "x"}))
        (project / ".harness" / ".project-mode").write_text("local\n")
        env = {**os.environ, "OBSIDIAN_VAULT_SCRIPTS": str(self.root / "no-plugin")}
        r = subprocess.run([sys.executable, str(_REPO / "scripts" / "harness_memory.py"), "list-plans",
                            "--project-root", str(project)], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_the_flag_names_another(self) -> None:
        self.ok("--memory-folder", str(self.root / "notes" / "mine"))
        self.assertEqual(self.config()["plugins.obsidian-vault.vault_path"], str(self.root / "notes" / "mine"))
        self.assertTrue((self.root / "notes" / "mine").is_dir())
        self.assertFalse((self.home / "agentm-memory").exists())

    def test_a_relative_flag_is_made_whole(self) -> None:
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        self.ok("--memory-folder", "rel")
        self.assertEqual(self.config()["plugins.obsidian-vault.vault_path"], str(self.root / "rel"))

    def test_an_existing_setting_is_never_changed(self) -> None:
        mine = self.root / "vault"
        mine.mkdir()
        cfg = self.home / ".claude" / ".agentm-config.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"schema_version": 2, "plugins.obsidian-vault.vault_path": str(mine)}))
        out = self.ok("--memory-folder", str(self.root / "other"))
        self.assertEqual(self.config()["plugins.obsidian-vault.vault_path"], str(mine))
        self.assertFalse((self.root / "other").exists())
        self.assertFalse((self.home / "agentm-memory").exists())
        self.assertIn("changes no existing setting", out)

    def test_another_storage_backend_is_left(self) -> None:
        cfg = self.home / ".claude" / ".agentm-config.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"schema_version": 2, "storage.backend": "device-local"}))
        self.ok()
        self.assertNotIn("plugins.obsidian-vault.vault_path", self.config())
        self.assertFalse((self.home / "agentm-memory").exists())

    def test_a_second_run_changes_nothing(self) -> None:
        self.ok()
        cfg = self.home / ".claude" / ".agentm-config.json"
        before = cfg.read_bytes()
        out = self.ok()
        self.assertEqual(cfg.read_bytes(), before)
        self.assertNotIn("memory folder:", out)

    def test_a_folder_that_cannot_be_made_is_said(self) -> None:
        (self.home / "agentm-memory").write_text("a file")
        rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("the memory folder", err)

    def test_settings_that_cannot_be_read_get_no_folder(self) -> None:
        cfg = self.home / ".claude" / ".agentm-config.json"
        cfg.parent.mkdir(exist_ok=True)
        cfg.write_text("{broken")
        rc, _, err = self.run_it()
        self.assertEqual((rc, cfg.read_text()), (3, "{broken"), err)
        self.assertIn("the memory folder: ", err)
        self.assertFalse((self.home / "agentm-memory").exists())


@unittest.skipIf(shutil.which("curl") is None, "curl")
class TestPrerequisites(_Case):
    """install.sh --release checks for curl, tar, a SHA-256 program and an agent
    before it fetches anything, and names every missing piece at once. Python is
    not one of them."""

    # What install.sh, the updater and the stand-in hosts run, besides what a case leaves out.
    SYSTEM = ("awk", "bash", "cat", "chmod", "cp", "mkdir", "mktemp", "rm", "sed", "sh", "uname")

    def path_of(self, *tools: str, **stubs: str) -> str:
        only = self.root / "only"
        only.mkdir(exist_ok=True)
        for t in tools:
            if t == "python3":  # by its real path: a link would lose its own library
                (only / t).write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
                (only / t).chmod(0o755)
            else:
                (only / t).symlink_to(shutil.which(t))
        for t, body in stubs.items():
            (only / t).write_text(f"#!{shutil.which('bash')}\n" + body)  # not sh: on Linux that is dash
            (only / t).chmod(0o755)
        return str(only)

    def install(self, path: str) -> subprocess.CompletedProcess:
        # bash by its own path, so PATH holds only what the test gives it.
        return subprocess.run([shutil.which("bash"), "-s", "--", "--release"], input=(_REPO / "install.sh").read_text(),
                              capture_output=True, text=True, cwd=self.root, timeout=180,
                              env={**os.environ, "PATH": path})

    def stopped(self, r: subprocess.CompletedProcess, *missing: str) -> None:
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Missing:", r.stderr)
        for m in missing:
            self.assertIn(m, r.stderr)
        self.assertIn("Nothing was changed.", r.stderr)
        self.assertEqual([p.name for p in self.home.iterdir() if p.name != ".gemini"], [])

    def test_no_python3_or_one_that_does_not_run_installs(self) -> None:
        os.environ["CALLS"] = str(self.calls)
        ran = self.root / "python.log"
        apple = f'echo ran >> "{ran}"; echo "xcode-select: note: No developer tools were found" >&2; exit 1\n'
        for stubs in ({}, {"python3": apple, "python": apple}):
            with self.subTest(python=sorted(stubs)):
                shutil.rmtree(self.root / "only", ignore_errors=True)
                shutil.rmtree(self.home)
                self.home.mkdir()
                r = self.install(self.path_of("curl", "tar", "gzip", "shasum", *self.SYSTEM, claude=_CLAUDE, **stubs))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(self.state()[0], _V4)
                self.assertFalse(ran.exists(), "it asked for Python")

    def test_sha256sum_does_where_there_is_no_shasum(self) -> None:
        os.environ["CALLS"] = str(self.calls)
        real = shutil.which("sha256sum") or f"{shutil.which('shasum')} -a 256"
        only = {"claude": _CLAUDE, "sha256sum": f'exec {real} "$@"\n'}
        r = self.install(self.path_of("curl", "tar", "gzip", *self.SYSTEM, **only))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.state()[0], _V4)

    def test_every_missing_piece_is_named_at_once(self) -> None:
        r = self.install(self.path_of())
        self.stopped(r, "curl, to download the release", "tar, to unpack it", "shasum or sha256sum",
                     "Claude Code (`claude`) or Antigravity (`agy`)", "AGENTM_NO_HOST=1")
        self.assertEqual(r.stderr.count("\n  - "), 4, r.stderr)

    def test_one_missing_piece_is_the_only_one_named(self) -> None:
        r = self.install(self.path_of("curl", "shasum", claude="exit 0\n"))
        self.stopped(r, "tar, to unpack it")
        self.assertEqual(r.stderr.count("\n  - "), 1, r.stderr)
        self.assertNotIn("AGENTM_NO_HOST", r.stderr)

    def test_gzip_is_needed_only_by_a_tar_that_runs_it(self) -> None:
        os.environ["AGENTM_NO_HOST"] = "1"
        r = self.install(self.path_of("curl", "shasum", tar='echo "tar (GNU tar) 1.35"\n'))
        self.stopped(r, "gzip, which this tar runs to unpack it")
        self.assertEqual(r.stderr.count("\n  - "), 1, r.stderr)
        shutil.rmtree(self.root / "only")
        r = self.install(self.path_of("curl", "shasum", tar='echo "bsdtar 3.5.3 - libarchive 3.7.4 zlib/1.2.12"\n'))
        self.assertNotIn("Missing:", r.stderr)

    def test_agy_counts_once_it_has_its_folder(self) -> None:
        path = self.path_of("curl", "tar", "gzip", "shasum", agy="exit 0\n")
        self.stopped(self.install(path), "agy is on PATH but has no ~/.gemini yet")
        (self.home / ".gemini").mkdir()
        self.assertNotIn("Missing:", self.install(path).stderr)

    def test_no_agent_on_purpose(self) -> None:
        os.environ["AGENTM_NO_HOST"] = "1"
        self.assertNotIn("Missing:", self.install(self.path_of("curl", "tar", "gzip", "shasum")).stderr)

    def test_with_claude_on_path_it_installs(self) -> None:
        os.environ["CALLS"] = str(self.calls)
        _stub(self.bin / "claude", _CLAUDE)
        r = subprocess.run(["bash", "-s", "--", "--release"], input=(_REPO / "install.sh").read_text(),
                           capture_output=True, text=True, cwd=self.root, timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("claude plugin install agentm@agentm", self.calls.read_text())


_OWN_RULES = "# My rules\n\nAlways answer in English.\n"


class TestUninstall(_Case):
    """agentm-update --uninstall [--purge], against the host stubs."""

    def setUp(self) -> None:
        super().setUp()
        os.environ["CALLS"] = str(self.calls)
        _stub(self.bin / "claude", _CLAUDE)
        _stub(self.bin / "agy", _AGY)
        (self.home / ".gemini").mkdir()
        self.rules = self.home / ".gemini" / "GEMINI.md"
        self.rules.write_text(_OWN_RULES)
        self.daemon_answers()
        self.marks = [self.home / n for n in (".claude-plugins", ".claude-plugins.market", ".claude-mcp", ".agy-mcp")]

    def files(self) -> list:
        """Every file and link in HOME, outside the memory folder."""
        memory = [self.home / "agentm-memory", self.home / ".agentm" / "memory"]
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*")
                      if (p.is_symlink() or not p.is_dir()) and not any(m in p.parents for m in memory))

    def test_it_removes_what_the_install_put_down(self) -> None:
        self.ok()
        self.assertIn("AGENTMEMORY", self.rules.read_text())
        for m in self.marks:
            self.assertTrue(m.exists(), m)
        out = self.ok("--uninstall")
        for m in self.marks:
            self.assertFalse(m.exists(), m)
        self.assertFalse((self.home / ".gemini" / "config" / "plugins" / "agentm").exists())
        self.assertEqual(self.rules.read_text(), _OWN_RULES)
        self.assertFalse(self.share.exists())
        self.assertEqual(list((self.home / ".local" / "bin").iterdir()), [])
        calls = self.calls.read_text()
        self.assertLess(calls.index("claude plugin uninstall --scope user agentm@agentm"),
                        calls.index("claude plugin marketplace remove agentm"))
        self.assertIn("agy plugin uninstall agentm", calls)
        # Settings and state stay without --purge; the memory folder always does.
        self.assertTrue((self.home / ".claude" / ".agentm-config.json").is_file())
        self.assertTrue((self.home / "agentm-memory").is_dir())
        self.assertIn(f"kept {self.home / 'agentm-memory'}", out)
        self.assertIn("--purge removes them", out)

    def test_purge_leaves_nothing_but_the_memory_folder(self) -> None:
        self.ok()
        note = self.home / "agentm-memory" / "n.md"
        note.write_text("a note\n")
        for p in (".agentm/runner/state/a.json", ".local/state/agentm/index.db", ".cache/agentm/telemetry/r.jsonl"):
            (self.home / p).parent.mkdir(parents=True, exist_ok=True)
            (self.home / p).write_text("x")
        self.ok("--uninstall", "--purge")
        self.assertEqual(self.files(), [".gemini/GEMINI.md"])
        self.assertEqual(self.rules.read_text(), _OWN_RULES)
        self.assertEqual(note.read_text(), "a note\n")

    def test_purge_keeps_device_local_notes_and_the_vaults_git(self) -> None:
        self.ok()
        for p in (".agentm/memory/n.md", ".agentm/vault-git/HEAD", ".agentm/backups/b/settings.json"):
            (self.home / p).parent.mkdir(parents=True, exist_ok=True)
            (self.home / p).write_text("x")
        out = self.ok("--uninstall", "--purge")
        self.assertEqual(sorted(p.name for p in (self.home / ".agentm").iterdir()), ["memory", "vault-git"])
        self.assertTrue((self.home / ".agentm" / "memory" / "n.md").is_file())
        self.assertTrue((self.home / ".agentm" / "vault-git" / "HEAD").is_file())
        self.assertIn(f"kept {self.home / '.agentm' / 'memory'}", out)

    def test_rules_on_both_sides_of_the_section_stay_as_they_were(self) -> None:
        self.ok()
        self.rules.write_text(self.rules.read_text() + "\n# More of mine\n")
        self.ok("--uninstall")
        self.assertEqual(self.rules.read_text(), _OWN_RULES + "\n# More of mine\n")

    def test_a_host_that_cannot_say_what_it_has_is_not_passed_over(self) -> None:
        for name, asked in (("claude", "plugin list"), ("claude", "marketplace list"), ("agy", "plugin list")):
            self.ok()
            real = (self.bin / name).read_text()
            _stub(self.bin / name, f'case "$*" in *"{asked} "*) echo "[]"; echo "no such luck" >&2; exit 1 ;; esac\n' + real.split("\n", 1)[1])
            rc, _, err = self.run_it("--uninstall")
            self.assertEqual(rc, 3, name)
            self.assertIn("could not say which plugins", err)
            (self.bin / name).write_text(real)
        self.ok("--uninstall")
        self.assertFalse((self.home / ".gemini" / "config" / "plugins" / "agentm").exists())

    def test_a_marketplace_with_no_path_is_not_this_installs(self) -> None:
        """Whatever folder the uninstall is run from."""
        self.ok()
        _stub(self.bin / "claude", """echo "claude $*" >> "$CALLS"
[[ "$*" == "plugin marketplace list --json" ]] && echo '[{"name":"agentm","source":"github"}]'
[[ "$*" == "plugin list --json" ]] && echo '[{"id":"agentm@agentm","scope":"user","enabled":true}]'
true
""")
        self.calls.unlink()
        r = subprocess.run([self.agentmd, "update", "--uninstall"], capture_output=True, text=True, cwd=self.share, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("a place Claude does not name", r.stdout)
        self.assertNotIn("claude plugin uninstall", self.calls.read_text())
        self.assertNotIn("marketplace remove", self.calls.read_text())

    def test_a_section_alone_in_gemini_md_takes_the_file(self) -> None:
        self.rules.unlink()
        self.ok()
        self.assertTrue(self.rules.is_file())
        self.ok("--uninstall")
        self.assertFalse(self.rules.exists())

    def test_a_memory_folder_inside_agentms_state_is_kept(self) -> None:
        folder = self.home / ".agentm" / "notes"
        self.ok("--memory-folder", str(folder))
        (folder / "n.md").write_text("a note\n")
        rc, _, err = self.run_it("--uninstall", "--purge")
        self.assertEqual(rc, 3)
        self.assertIn(f"{folder} was left in place", err)
        self.assertEqual((folder / "n.md").read_text(), "a note\n")
        self.assertFalse(self.share.exists())

    def test_whatever_holds_the_memory_or_sits_in_it_is_kept(self) -> None:
        state = self.home / ".local" / "state" / "agentm"
        for memory, stays in ((state / "deep" / "notes", state), (state.parent, state),
                              (self.home / ".local" / "bin", self.home / ".local" / "bin" / "agentmd")):
            with self.subTest(memory=memory):
                self.ok()
                (memory).mkdir(parents=True, exist_ok=True)
                (memory / "n.md").write_text("a note\n")
                state.mkdir(exist_ok=True)
                (state / "index.db").write_text("x")
                with mock.patch.dict(os.environ, {"MEMORY_ROOT": str(memory)}):
                    rc, _, err = self.run_it("--uninstall", "--purge")
                self.assertEqual(rc, 3)
                self.assertIn(f"{stays} was left in place", err)
                self.assertEqual((memory / "n.md").read_text(), "a note\n")
                self.assertTrue(stays.exists())

    def test_settings_that_cannot_be_read_stop_it(self) -> None:
        """They say where the memory is."""
        self.ok()
        before = self.files()
        (self.home / ".claude" / ".agentm-config.json").write_text('{"plugins.obsidian-vault.vault_path": ')
        rc, _, err = self.run_it("--uninstall", "--purge")
        self.assertEqual(rc, 1)
        self.assertIn(".agentm-config.json", err)
        self.assertEqual(self.files(), before)

    def test_a_memory_folder_behind_a_link_is_kept(self) -> None:
        self.ok()
        real = self.home / ".cache" / "agentm" / "notes"
        real.mkdir(parents=True)
        (real / "n.md").write_text("a note\n")
        link = self.home / "my-notes"
        link.symlink_to(real)
        with mock.patch.dict(os.environ, {"MEMORY_ROOT": str(link)}):
            rc, _, err = self.run_it("--uninstall", "--purge")
        self.assertEqual(rc, 3)
        self.assertEqual((real / "n.md").read_text(), "a note\n", err)

    def test_a_linked_config_loses_the_link_only(self) -> None:
        self.ok()
        config = self.home / ".claude" / ".agentm-config.json"
        kept = self.root / "dotfiles" / "agentm-config.json"
        kept.parent.mkdir()
        shutil.move(str(config), kept)
        config.symlink_to(kept)
        self.ok("--uninstall", "--purge")
        self.assertFalse(os.path.lexists(config))
        self.assertTrue(kept.is_file())
        # And one kept beside the notes: the link is AgentM's, the file is the memory's.
        self.ok()
        kept = self.home / "agentm-memory" / "agentm-config.json"
        shutil.move(str(config), kept)
        config.symlink_to(kept)
        self.ok("--uninstall", "--purge")
        self.assertFalse(os.path.lexists(config))
        self.assertTrue(kept.is_file())

    def test_a_plugin_from_another_place_stays(self) -> None:
        self.ok()
        (self.home / ".claude-plugins.market").write_text(str(self.root / "clone" / "claude") + "\n")
        out = self.ok("--uninstall")
        self.assertNotIn("claude plugin uninstall", self.calls.read_text())
        self.assertIn("not this install; left as it is", out)
        self.assertTrue((self.home / ".claude-plugins").exists())

    def claudes_copy(self) -> Path:
        """What Claude Code keeps of an uninstalled plugin: its own copy, marked
        for its later sweep. The stand-in `claude` keeps none, so a test makes it."""
        copy = self.home / ".claude" / "plugins" / "cache" / "agentm"
        (copy / "agentm" / _V1).mkdir(parents=True)
        (copy / "agentm" / _V1 / ".orphaned_at").write_text("0")
        (copy / "agentm" / _V1 / "hooks.json").write_text("{}")
        return copy

    def test_uninstall_names_the_copy_claude_keeps(self) -> None:
        self.ok()
        copy = self.claudes_copy()
        out = self.ok("--uninstall")
        self.assertTrue(copy.is_dir())
        line = next((l for l in out.splitlines() if str(copy) in l), "")
        self.assertIn("Claude Code", line)
        self.assertIn("--uninstall --purge removes it", line)

    def test_purge_removes_the_copy_claude_keeps(self) -> None:
        self.ok()
        copy = self.claudes_copy()
        out = self.ok("--uninstall", "--purge")
        self.assertFalse(copy.exists())
        self.assertIn(f"removed {copy}", out)
        self.assertEqual(self.files(), [".gemini/GEMINI.md"])

    def test_purge_after_a_plain_uninstall_removes_the_copy(self) -> None:
        self.ok()
        copy = self.claudes_copy()
        self.ok("--uninstall")
        self.ok("--uninstall", "--purge")
        self.assertFalse(copy.exists())

    def test_the_copy_of_a_plugin_from_another_place_stays(self) -> None:
        self.ok()
        copy = self.claudes_copy()
        (self.home / ".claude-plugins.market").write_text(str(self.root / "clone" / "claude") + "\n")
        out = self.ok("--uninstall", "--purge")
        self.assertTrue((copy / "agentm" / _V1 / "hooks.json").is_file())
        self.assertNotIn(str(copy), out)

    def test_the_copy_stays_unmentioned_when_claude_cannot_be_asked(self) -> None:
        self.ok()
        copy = self.claudes_copy()
        (self.bin / "claude").unlink()
        out = self.ok("--uninstall", "--purge")
        self.assertTrue(copy.is_dir())
        self.assertNotIn(str(copy), out)

    def test_the_copy_stays_while_claude_still_lists_the_plugin(self) -> None:
        """The marketplace gone and the plugin still listed: the uninstall says
        so and stops short, and the copy that plugin runs from is not touched."""
        self.ok()
        copy = self.claudes_copy()
        (self.home / ".claude-plugins.market").unlink()
        rc, out, err = self.run_it("--uninstall", "--purge")
        self.assertNotEqual(rc, 0)
        self.assertIn("no agentm marketplace", out + err)
        self.assertTrue((copy / "agentm" / _V1 / "hooks.json").is_file())
        self.assertNotIn(f"removed {copy}", out + err)

    def test_what_claude_answers_decides_whether_the_copy_is_spare(self) -> None:
        _stub(self.bin / "claude", 'case "$*" in *marketplace*) echo "$MARKETS"; exit "$RC" ;; *) echo "$PLUGINS"; exit "$RC_LIST" ;; esac\n')

        def kept(markets: str = "[]", plugins: str = "[]", rc: int = 0, rc_list: int = 0, **env: str) -> bool:
            copy = self.home / ".claude" / "plugins" / "cache" / "agentm"
            if not copy.exists():
                self.claudes_copy()
            with mock.patch.dict(os.environ, {"MARKETS": markets, "PLUGINS": plugins, "RC": str(rc), "RC_LIST": str(rc_list), **env}):
                self.run_it("--uninstall", "--purge")
            return copy.exists()

        self.assertFalse(kept())
        for markets, plugins, *rcs in (
                ('[{"name":"agentm"}]', "[]"),                  # a marketplace of that name
                ("[]", '[{"id":"agentm@agentm","scope":"project"}]'),  # the plugin, in one project
                ("[]", '[{"id":"other@agentm"}]'),              # another plugin from that marketplace
                ("[]", "[]", 1, 1), ("[]", "[]", 1), ("[]", "[]", 0, 1),  # Claude failed, at both or at one
                ("not json", "[]"), ("[]", "not json"),
                ('{"name":"x"}', "[]")):                        # not a list
            with self.subTest(markets=markets, plugins=plugins, rcs=rcs):
                self.assertTrue(kept(markets, plugins, *rcs))
        # Claude would answer for another settings folder.
        self.assertTrue(kept(CLAUDE_CONFIG_DIR=str(self.root / "work")))
        self.assertFalse(kept(CLAUDE_CONFIG_DIR=str(self.home / ".claude")))

    def test_a_second_uninstall_finds_nothing_to_do(self) -> None:
        self.ok()
        self.ok("--uninstall")
        self.calls.unlink()
        self.ok("--uninstall", "--purge")
        self.assertNotIn("uninstall", self.calls.read_text() if self.calls.exists() else "")

    def test_a_crontab_line_is_said_not_edited(self) -> None:
        line = f"*/30 * * * * /bin/bash {self.share}/current/scripts/agentm-runner.sh run"
        _stub(self.bin / "crontab", f"echo '{line}'\n")
        out = self.ok("--uninstall")
        self.assertIn("crontab -e", out)
        _stub(self.bin / "crontab", f"echo '# {line}'\n")
        self.assertNotIn("crontab", self.ok("--uninstall"))

    def test_a_crontab_line_of_the_login_users_own_home_is_not_this_homes(self) -> None:
        """crontab is the login user's: in a scratch HOME, its $HOME is not this one.
        daemon/internal/update has the case where it is."""
        _stub(self.bin / "crontab", f"echo '*/30 * * * * /bin/bash $HOME/.local/share/agentm/current/scripts/agentm-runner.sh run'\n")
        self.assertNotIn("crontab", self.ok("--uninstall"))

    def test_its_arguments(self) -> None:
        for argv in (["--purge"], ["--uninstall", "--version", _V1], ["--uninstall", "--rollback"]):
            rc, out, err = self.run_it(*argv)
            self.assertEqual((rc, out), (2, ""), err)
            self.assertIn("agentm-update: --", err)



@unittest.skipIf(shutil.which("curl") is None, "curl")
class TestInstallSh(_Case):
    def sh(self, *argv: str, piped: bool = False) -> subprocess.CompletedProcess:
        if piped:
            return subprocess.run(["bash", "-s", "--", *argv], input=(_REPO / "install.sh").read_text(),
                                  capture_output=True, text=True, cwd=self.root, timeout=180)
        return subprocess.run(["bash", str(_REPO / "install.sh"), *argv], capture_output=True, text=True,
                              cwd=self.root, timeout=180)

    def setUp(self) -> None:
        super().setUp()
        # A real process: no launchd, and no host on PATH, on purpose.
        _stub(self.bin / "launchctl", "exit 1\n")
        os.environ["AGENTM_NO_HOST"] = "1"

    def test_piped_with_nothing_on_the_machine(self) -> None:
        r = self.sh("--release", piped=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.state(), (_V4, None, f"agentmd v{_V4}"))

    def test_piped_asks_the_api_for_the_latest(self) -> None:
        self.stale_latest()
        r = self.sh("--release", piped=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.state()[0], _V4)

    def test_piped_falls_back_when_the_api_does_not_answer(self) -> None:
        os.environ["AGENTM_RELEASES_API_URL"] = os.environ["AGENTM_RELEASES_URL"] + "/api/missing.json"
        r = self.sh("--release", piped=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.state()[0], _V4)

    def test_the_version_is_read_out_of_the_apis_answer(self) -> None:
        self.stale_latest()
        api = self.site / "api" / "latest.json"
        quoted = {"body": f'say "tag_name": "v{_V2}" here', "tag_name": f"v{_V4}"}
        for answer, want in ((json.dumps(quoted), _V4), (json.dumps(quoted, indent=2), _V4),
                             (json.dumps({"tag_name": _V4}, indent=2).replace(": ", " :\n  "), _V4),
                             (json.dumps({"tag_name": "nightly"}), None), (json.dumps({"tag_name": f"v{_V4}-rc.1"}), None),
                             (json.dumps({"tag_name": None}), None), ("<html>", None), ("", None)):
            with self.subTest(answer=answer):
                api.write_text(answer)
                r = self.sh("--release", piped=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(self.state()[0], want or _V3)  # the download link still serves the one before
                self.assertEqual("names no release version" in r.stderr, want is None, r.stderr)
                shutil.rmtree(self.home)
                self.home.mkdir()

    def with_its_own_updater(self, v: str) -> None:
        """Release `v` as one from before the updater was part of agentmd."""
        own = "import sys; print('the old updater, given', *sys.argv[1:])\n"
        self.repack(v, lambda top: (top / "scripts" / "agentm_update.py").write_text(own))

    def test_a_release_with_a_python_updater_is_installed_by_it(self) -> None:
        self.with_its_own_updater(_V2)
        r = self.sh("--release", _V2, "--memory-folder", str(self.root / "a b"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, rf"the old updater, given --from \S+/{re.escape(_NAMES[_V2])} --memory-folder {self.root}/a b")

    def test_and_says_so_where_there_is_no_python_to_run_it(self) -> None:
        self.with_its_own_updater(_V2)
        for body in ("exit 1\n", "exit 127\n"):
            _stub(self.bin / "python3", body)
            r = self.sh("--release", _V2)
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn(f"agentm-{_V2} is from before", r.stderr)
            self.assertIn("the latest release needs none", r.stderr)
            self.assertEqual(list(self.home.iterdir()), [])

    def test_a_named_release(self) -> None:
        r = self.sh("--release", _V2)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.state()[0], _V2)

    def config(self) -> dict:
        return json.loads((self.home / ".claude" / ".agentm-config.json").read_text())

    def test_a_memory_folder_piped(self) -> None:
        for argv in (["--release", "--memory-folder", str(self.root / "a")],
                     ["--release", _V2, f"--memory-folder={self.root / 'b'}"]):
            shutil.rmtree(self.home)
            self.home.mkdir()
            r = self.sh(*argv, piped=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(self.config()["plugins.obsidian-vault.vault_path"], argv[-1].split("=")[-1])

    def test_a_bad_argument_installs_nothing(self) -> None:
        for argv in (["--release", "--memory-folder"], ["--release", "--memory-folder", ""], ["--release", "--daemon"]):
            r = self.sh(*argv)
            self.assertEqual(r.returncode, 2, argv)
            self.assertIn("Error:", r.stderr)
        self.assertFalse(self.share.exists())

    def test_no_pyyaml_on_the_machine(self) -> None:
        hidden = self.root / "no-yaml"
        (hidden / "yaml").mkdir(parents=True)
        (hidden / "yaml" / "__init__.py").write_text("raise ImportError('PyYAML is not installed here')\n")
        with mock.patch.dict(os.environ, {"PYTHONPATH": str(hidden)}):
            self.assertNotEqual(subprocess.run(["python3", "-c", "import yaml"], capture_output=True).returncode, 0)
            r = self.sh("--release", piped=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.state()[0], _V4)
        self.assertEqual(self.config()["plugins.obsidian-vault.vault_path"], str(self.home / "agentm-memory"))

    def test_only_https_or_this_machine(self) -> None:
        for url in ("http://example.com", "http://127.0.0.1.example.com", "file:///tmp", "ftp://x"):
            with mock.patch.dict(os.environ, {"AGENTM_RELEASES_URL": url}):
                r = self.sh("--release")
            self.assertEqual(r.returncode, 1, url)
            self.assertIn("not an https address", r.stderr)

    def test_a_bad_checksum_runs_nothing(self) -> None:
        at = self.site / "latest" / "download"
        sums = (at / "SHA256SUMS.txt").read_text()
        for name in (_NAMES[_V4], f"agentm-{_V4}-{_TARGET}.tar.gz"):
            good, line = (at / name).read_bytes(), next(l for l in sums.splitlines(True) if l.split()[1] == name)
            for what, data, said in (("a changed file", good + b"x", sums),
                                     ("another file's line", good, sums.replace(line, line.replace(name, "x" + name))),
                                     ("two lines", good, sums + line)):
                with self.subTest(name=name, what=what):
                    (at / name).write_bytes(data)
                    (at / "SHA256SUMS.txt").write_text(said)
                    r = self.sh("--release")
                    self.assertEqual(r.returncode, 1)
                    self.assertRegex(r.stderr, "does not match its checksum|does not name one agentm package")
                    self.assertFalse(self.share.exists())
            (at / name).write_bytes(good)
            (at / "SHA256SUMS.txt").write_text(sums)

    def test_an_empty_updater_or_daemon_is_no_install(self) -> None:
        """A member that is a link comes out of tar as nothing, and an empty file runs without a word."""
        at, name = self.site / "latest" / "download", f"agentm-{_V4}-{_TARGET}"
        with tarfile.open(at / f"{name}.tar.gz", "w:gz") as tar:
            link = tarfile.TarInfo(f"{name}/agentmd")
            link.type, link.linkname = tarfile.SYMTYPE, "elsewhere"
            tar.addfile(link)
        build_release.add_checksum(at, at / f"{name}.tar.gz")
        r = self.sh("--release")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("holds no agentmd", r.stderr)
        self.assertFalse(self.share.exists())
        self.repack(_V2, lambda top: (top / "scripts" / "agentm_update.py").write_text(""))
        r = self.sh("--release", _V2)
        self.assertEqual((r.returncode, self.state()[0]), (0, _V2), r.stdout + r.stderr)

    def test_a_scratch_folder_with_a_quote_in_its_name_is_cleared(self) -> None:
        odd = self.root / "it's; touch ran; 'here"
        odd.mkdir()
        r = subprocess.run(["bash", str(_REPO / "install.sh"), "--release"], capture_output=True, text=True,
                           cwd=self.root, timeout=180, env={**os.environ, "TMPDIR": str(odd)})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(list(odd.iterdir()), [])
        self.assertFalse((self.root / "ran").exists())

    def test_the_census_without_a_scratch_folder_touches_nothing(self) -> None:
        """scripts/verify-no-python.sh removes its folder at the end: never the one it was run from."""
        kept = self.root / "work"
        kept.mkdir()
        (kept / "mine").write_text("x")
        _stub(self.bin / "go", "exit 1\n")  # asked for first
        # macOS's own bash, 3.2, is the one where `cd ""` stays where it is and says nothing.
        r = subprocess.run(["/bin/bash", str(_REPO / "scripts" / "verify-no-python.sh"), "--strict"], capture_output=True, text=True,
                           cwd=kept, timeout=60, env={**os.environ, "TMPDIR": str(self.root / "missing")})
        self.assertTrue((kept / "mine").exists(), "the folder it was run from was removed")
        self.assertEqual((r.returncode, [p.name for p in kept.iterdir()]), (1, ["mine"]), r.stdout + r.stderr)
        self.assertIn("no scratch folder could be made", r.stdout)

    def test_a_bare_run_is_refused_where_a_release_is_installed(self) -> None:
        self.ok()
        before = hashlib.sha256((self.home / ".local/bin/agentm-update").read_bytes()).hexdigest()
        r = self.sh("--no-daemon")
        self.assertEqual(r.returncode, 1)
        self.assertIn("agentm-update", r.stderr)
        self.assertFalse((self.home / ".claude" / "hooks").exists())
        self.assertEqual(hashlib.sha256((self.home / ".local/bin/agentm-update").read_bytes()).hexdigest(), before)


if __name__ == "__main__":
    unittest.main()
