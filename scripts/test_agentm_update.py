#!/usr/bin/env python3
"""agentm-update (scripts/agentm_update.py) and `install.sh --release`.

Real packages from build_release.py, served by a local file server to a scratch
HOME. The hosts are stubs on PATH (`claude`, `agy`, `launchctl`, `systemctl`),
and the daemon is a script that answers `version`; the clone-free CI job runs the
real one, and service_install_test.py the real login service.

Run: python3 scripts/test_agentm_update.py
"""
from __future__ import annotations

import contextlib
import functools
import hashlib
import http.server
import io
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import yaml

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
sys.path.insert(0, str(_HERE))

import build_release  # noqa: E402

if os.name != "nt":
    import agentm_update as au  # noqa: E402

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


@unittest.skipIf(os.name == "nt", "no package install on Windows")
class _Case(unittest.TestCase):
    """A file server with releases 1.0.0 to 1.3.0, the last one `latest`."""

    _site = None
    master: Path

    @classmethod
    def setUpClass(cls) -> None:
        if _Case._site is None:  # one build for the whole module
            _Case._site = tempfile.TemporaryDirectory(prefix="agentm-update-site-")
            _Case.master = Path(os.path.realpath(_Case._site.name))
            for v in _NAMES:
                d = cls.master / "download" / f"v{v}"
                build_release.build(_REPO, v, d, allow_dirty=True)
                cls.daemon_archive(d, v)
            shutil.copytree(cls.master / "download" / f"v{_V4}", cls.master / "latest" / "download")

    @classmethod
    def daemon_archive(cls, d: Path, v: str, said: str | None = None) -> None:
        name = f"agentm-{v}-{au.host_target()}"
        with tarfile.open(d / f"{name}.tar.gz", "w:gz") as tar:
            for b in au.BINARIES:
                data = f"#!/bin/sh\necho '{b} v{said or v}'\n".encode()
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
                  mock.patch.object(Path, "home", return_value=self.home),
                  # The daemon step is launchd's; only its own tests ask for it.
                  mock.patch.object(au, "on_mac", return_value=False)):
            p.start()
            self.addCleanup(p.stop)
        self.share = self.home / ".local" / "share" / "agentm"

    def run_it(self, *argv: str) -> tuple:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = au.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def ok(self, *argv: str) -> str:
        rc, out, err = self.run_it(*argv)
        self.assertEqual(rc, 0, out + err)
        return out

    def state(self) -> tuple:
        b = self.home / ".local" / "bin" / "agentmd"
        return (au.pointed_at(self.share / "current"), au.pointed_at(self.share / "previous"),
                b.read_text().split("'")[1] if b.exists() else None)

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
        self.assertEqual((self.home / ".local" / "bin" / "agentm-update").read_bytes(),
                         (_HERE / "agentm_update.py").read_bytes())
        cfg = json.loads((self.home / ".claude" / ".agentm-config.json").read_text())
        self.assertEqual(cfg["harness_version"], f"v{_V4}")
        # The runner reads its own home from now on, and has no jobs yet.
        self.assertTrue((self.home / ".agentm" / "runner" / "jobs").is_dir())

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

    def test_where_the_latest_is_asked(self) -> None:
        del os.environ["AGENTM_RELEASES_URL"]
        self.assertEqual(au.latest_api_url(), "https://api.github.com/repos/alexherrero/agentm/releases/latest")
        os.environ["AGENTM_RELEASES_URL"] = "https://mirror.example/agentm/releases"
        self.assertIsNone(au.latest_api_url(), "a server that is not GitHub has no releases API")
        os.environ["AGENTM_RELEASES_API_URL"] = "http://example.com/latest"
        with self.assertRaisesRegex(au.UpdateError, "not an https address"):
            au.latest_api_url()

    def test_the_launcher_works_by_itself(self) -> None:
        self.ok("--version", _V1)
        r = subprocess.run([sys.executable, str(self.home / ".local" / "bin" / "agentm-update"), "--version", _V2],
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state()[0], _V2)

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
        with tarfile.open(d / _NAMES[_V2]) as tar:
            tar.extractall(self.root / "x")
        (self.root / "x" / f"agentm-{_V2}" / "NOTICE").write_text("candidate two\n")
        with tarfile.open(d / _NAMES[_V2], "w:gz") as tar:
            tar.add(self.root / "x" / f"agentm-{_V2}", arcname=f"agentm-{_V2}")
        build_release.add_checksum(d, d / _NAMES[_V2])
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

    def test_a_redirect_off_https_is_refused(self) -> None:
        r = au._Redirects()
        for there in ("http://example.com/x", "http://127.0.0.1:9/x"):
            with self.assertRaisesRegex(au.urllib.error.URLError, "not an https address"):
                r.redirect_request(au.urllib.request.Request("https://github.com/x"), None, 302, "", {}, there)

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


class TestRefusedUntouched(_Case):
    """A failure before the switch: exit 1, `current` and the binaries as they were."""

    def setUp(self) -> None:
        super().setUp()
        self.ok("--version", _V1)
        self.dl = self.site / "latest" / "download"

    def test_bad_checksum(self) -> None:
        for name in (_NAMES[_V4], f"agentm-{_V4}-{au.host_target()}.tar.gz"):
            good = (self.dl / name).read_bytes()
            (self.dl / name).write_bytes(good[:-1] + bytes([good[-1] ^ 1]))
            self.refused(saying=f"{name} does not match its checksum")
            (self.dl / name).write_bytes(good)

    def test_cut_off_download(self) -> None:
        self.handler.cut = {_NAMES[_V4]}
        self.refused(saying="cut off|IncompleteRead")

    def test_no_line_for_this_machine(self) -> None:
        sums = self.dl / "SHA256SUMS.txt"
        sums.write_text("\n".join(l for l in sums.read_text().splitlines() if au.host_target() not in l) + "\n")
        self.refused(saying="no line for")

    def test_nothing_published(self) -> None:
        self.refused("--version", "9.9.9", saying="could not download")

    def test_failed_health_check(self) -> None:
        d = self.site / "download" / f"v{_V2}"
        self.daemon_archive(d, _V2, said="0.0.1")
        self.refused("--version", _V2, saying="health check of 1.1.0 failed: bin/agentmd version said")

    def test_a_package_missing_a_hook_script(self) -> None:
        d = self.site / "download" / f"v{_V2}"
        with tarfile.open(d / _NAMES[_V2]) as tar:
            tar.extractall(self.root / "x")
        (self.root / "x" / f"agentm-{_V2}" / "claude/agentm/hooks/verify-dispatch/verify-dispatch.sh").unlink()
        with tarfile.open(d / _NAMES[_V2], "w:gz") as tar:
            tar.add(self.root / "x" / f"agentm-{_V2}", arcname=f"agentm-{_V2}")
        build_release.add_checksum(d, d / _NAMES[_V2])
        self.refused("--version", _V2, saying="hooks.json runs .*verify-dispatch")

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

    def test_full_disk_while_unpacking(self) -> None:
        with mock.patch.object(au.shutil, "copyfileobj", side_effect=OSError(28, "No space left on device")):
            self.refused(saying="No space left")

    def test_full_disk_while_copying_the_binaries(self) -> None:
        self.ok("--version", _V2)
        real = au.shutil.copyfile

        def fail(src, dst, **kw):
            if "agentmdream" in str(dst):
                raise OSError(28, "No space left on device")
            return real(src, dst, **kw)
        with mock.patch.object(au.shutil, "copyfile", side_effect=fail):
            self.refused("--version", _V1, saying="No space left")

    def test_full_disk_while_downloading(self) -> None:
        def full(path, *a, **kw):
            if ".download-" in str(path) and "tar.gz" in str(path) and a[:1] == ("wb",):
                raise OSError(28, "No space left on device")
            return open(path, *a, **kw)
        with mock.patch.object(au, "open", side_effect=full, create=True):
            self.refused(saying="could not download .*No space left")

    def test_the_binaries_failing_after_the_switch_are_named(self) -> None:
        real = au.os.replace

        def fail(src, dst):
            if str(dst).endswith("agentmdream"):
                raise OSError(1, "Operation not permitted")
            return real(src, dst)
        with mock.patch.object(au.os, "replace", side_effect=fail):
            rc, _, err = self.run_it()
        self.assertEqual((rc, self.state()[0]), (3, _V4))
        self.assertIn("agentmdream was not replaced", err)
        self.ok()

    def test_a_previous_that_cannot_be_recorded_is_named(self) -> None:
        self.ok("--version", _V2)
        real = au.point

        def fail(link, name):
            if link.name == "previous":
                raise OSError(28, "No space left on device")
            return real(link, name)
        with mock.patch.object(au, "point", side_effect=fail):
            rc, _, err = self.run_it("--version", _V3)
        self.assertEqual((rc, self.state()[:2]), (3, (_V3, _V1)), err)
        self.ok("--version", _V3)  # the next run records it
        self.assertEqual(self.state()[:2], (_V3, _V2))

    def test_the_switch_itself_failing(self) -> None:
        with mock.patch.object(au.os, "symlink", side_effect=OSError(28, "No space left on device")):
            rc, _, err = self.run_it()
        self.assertEqual((rc, self.state()[0], self.state()[2]), (1, _V1, f"agentmd v{_V1}"), err)
        self.ok("--version", _V1)
        self.assertEqual(self.state()[:2], (_V1, None), "the release in use is never its own rollback")

    def test_two_at_once(self) -> None:
        held = au.lock()
        self.refused(saying="another agentm-update")
        held.close()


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
        au.point(self.share / "previous", _V2)
        self.refused("--rollback", saying="no earlier release")


class TestAReleaseThatUpdatesItself(_Case):
    """A release with no Python updater: its own agentmd is run to install it. The
    stand-in here says how it was called, and whether the update lock was free."""

    LOCKED = ("import fcntl, sys\ntry: fcntl.flock(open(sys.argv[1], 'w'), fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
              "except OSError: print('held')\nelse: print('free')")

    def setUp(self) -> None:
        super().setUp()
        self.ok("--version", _V1)
        d, top = self.site / "download" / f"v{_V2}", f"agentm-{_V2}"
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            with tarfile.open(d / _NAMES[_V2]) as tar:
                tar.extractall(tmp)
            (Path(tmp) / top / "scripts" / "agentm_update.py").unlink()
            with tarfile.open(d / _NAMES[_V2], "w:gz") as tar:
                tar.add(Path(tmp) / top, arcname=top)
        build_release.add_checksum(d, d / _NAMES[_V2])
        self.agentmd(f"""[ "$1" = update ] || {{ echo 'agentmd v{_V2}'; exit 0; }}
[ "$2" != -h ] || exit 0
{{ echo "$@"; echo "home=${{AGENTM_HOME:-unset}} $HOME"; "{sys.executable}" -c "{self.LOCKED}" "{self.share}/.update.lock"
[ "$2" != --from ] || ls "$(dirname "$3")"; }} >> "{self.calls}"
[ -z "${{SWITCHES:-}}" ] || ln -sfn "releases/$SWITCHES" "{self.share}/current"
[ -z "${{KILLED:-}}" ] || kill -9 $$
exit "${{ENDS:-0}}"
""")

    def agentmd(self, body: str) -> None:
        d, name = self.site / "download" / f"v{_V2}", f"agentm-{_V2}-{au.host_target()}"
        with tarfile.open(d / f"{name}.tar.gz", "w:gz") as tar:
            for b in au.BINARIES:
                data = ("#!/bin/sh\n" + body).encode()
                info = tarfile.TarInfo(f"{name}/{b}")
                info.size, info.mode = len(data), 0o755
                tar.addfile(info, io.BytesIO(data))
        build_release.add_checksum(d, d / f"{name}.tar.gz")

    def keep(self) -> None:
        """The new release as its own updater leaves it: kept, and the one before."""
        d, kept = self.site / "download" / f"v{_V2}", self.share / "releases" / _V2
        au.extract(d / _NAMES[_V2], kept, f"agentm-{_V2}")
        au.extract(d / f"agentm-{_V2}-{au.host_target()}.tar.gz", kept / "bin", f"agentm-{_V2}-{au.host_target()}")
        au.point(self.share / "previous", _V2)

    def test_a_download_is_handed_over_whole(self) -> None:
        os.environ["AGENTM_HOME"] = "/nowhere"
        del os.environ["HOME"]  # agentmd does not look any further for it
        folder = self.root / "my notes"
        self.ok("--version", _V2, "--memory-folder", str(folder))
        called, home, lock, *beside = self.calls.read_text().splitlines()
        self.assertRegex(called, rf"^update --from \S+/{_NAMES[_V2]} --memory-folder {folder}$")
        self.assertEqual((home, lock), (f"home=unset {self.home}", "free"))
        self.assertLessEqual({"SHA256SUMS.txt", _NAMES[_V2], f"agentm-{_V2}-{au.host_target()}.tar.gz"}, set(beside))
        self.assertEqual(self.state(), (_V1, None, f"agentmd v{_V1}"), "the switch is the new updater's")
        self.assertEqual(list(self.share.glob(".download-*")), [])

    def test_a_file_already_downloaded_is_handed_over(self) -> None:
        package = self.site / "download" / f"v{_V2}" / _NAMES[_V2]
        self.ok("--from", str(package))
        self.assertEqual(self.calls.read_text().splitlines()[0], f"update --from {package}")

    def test_how_it_ended_is_how_this_ends(self) -> None:
        for code in ("1", "3"):
            os.environ["ENDS"] = code
            self.assertEqual(self.run_it("--version", _V2)[0], int(code))

    def test_one_stopped_by_a_signal_says_so_and_whether_it_had_switched(self) -> None:
        os.environ["KILLED"] = "1"
        self.refused("--version", _V2, saying="updater was stopped by signal 9")
        os.environ["SWITCHES"] = _V2
        rc, _, err = self.run_it("--version", _V2)
        self.assertEqual(rc, 3, err)
        self.assertIn("not finished: the new release's updater was stopped by signal 9", err)

    def test_a_download_that_does_not_match_is_not_run(self) -> None:
        for name in (_NAMES[_V2], f"agentm-{_V2}-{au.host_target()}.tar.gz"):
            f = self.site / "download" / f"v{_V2}" / name
            good = f.read_bytes()
            f.write_bytes(good[:-1] + bytes([good[-1] ^ 1]))
            self.refused("--version", _V2, saying=f"{name} does not match its checksum")
            f.write_bytes(good)
        self.assertFalse(self.calls.exists(), "it ran an agentmd it had not checked")

    def test_one_that_does_not_start_changes_nothing(self) -> None:
        self.agentmd("")
        d, name = self.site / "download" / f"v{_V2}", f"agentm-{_V2}-{au.host_target()}"
        with tarfile.open(d / f"{name}.tar.gz", "w:gz") as tar:
            info = tarfile.TarInfo(f"{name}/agentmd")
            info.size, info.mode = 4, 0o755
            tar.addfile(info, io.BytesIO(b"\x7fELF"))
        build_release.add_checksum(d, d / f"{name}.tar.gz")
        self.refused("--version", _V2, saying=f"health check of {_V2} failed: bin/agentmd version said")

    def test_going_back_to_one_that_is_kept(self) -> None:
        self.keep()
        shutil.rmtree(self.site / "download")
        self.ok("--rollback")
        self.ok("--version", _V2)
        self.assertEqual([line for line in self.calls.read_text().splitlines() if line.startswith("update")],
                         ["update --rollback", f"update --version {_V2}"])

    def test_a_kept_one_that_does_not_work_is_refused_or_downloaded_again(self) -> None:
        self.keep()
        agentmd = self.share / "releases" / _V2 / "bin" / "agentmd"
        older = "#!/bin/sh\n[ \"$1\" = version ] || exit 2\necho 'agentmd v%s'\n" % _V2
        for damage in ("", "#!/bin/sh\nkill -9 $$\n", "#!/bin/sh\necho 'agentmd v9.9.9'\n", older, None):
            with self.subTest(damage=damage):
                self.calls.unlink(missing_ok=True)
                agentmd.unlink() if damage is None else agentmd.write_text(damage)
                self.refused("--rollback", saying=f"health check of {_V2} failed")
                self.ok("--version", _V2)
                self.assertRegex(self.calls.read_text(), "^update --from ")

    def test_a_sound_copy_is_used_when_the_newest_is_damaged(self) -> None:
        self.keep()
        other = self.share / "releases" / f"{_V2}-0123abcd"
        shutil.copytree(self.share / "releases" / _V2, other)
        (other / "bin" / "agentmd").write_text("")
        os.utime(self.share / "releases" / _V2, (1, 1))
        self.ok("--version", _V2)
        self.assertRegex(self.calls.read_text(), f"^update --version {_V2}\n")

    def test_a_release_that_ships_the_updater_under_another_spelling_is_not_handed_over(self) -> None:
        d = self.site / "download" / f"v{_V3}"
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            with tarfile.open(d / _NAMES[_V3]) as tar:
                tar.extractall(tmp)
            with tarfile.open(d / _NAMES[_V3], "w:gz") as tar:
                tar.add(Path(tmp) / f"agentm-{_V3}", arcname=f"./agentm-{_V3}")
        build_release.add_checksum(d, d / _NAMES[_V3])
        self.ok("--version", _V3)
        self.assertEqual(self.state()[0], _V3)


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
        (self.prefix / "scripts" / "telemetry.sh").symlink_to(_REPO / "templates" / "scripts" / "telemetry.sh")
        (self.prefix / "hooks" / "mine").mkdir()
        (self.prefix / "skills" / "mine").mkdir()
        (self.prefix / "settings.json").write_text(json.dumps({"model": "opus", "hooks": self.settings_hooks()}))

    def settings_hooks(self) -> dict:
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

    def test_each_hook_is_registered_once_afterwards(self) -> None:
        self.old_install()
        self.ok()
        plugin = json.loads((self.share / "current/claude/agentm/hooks/hooks.json").read_text())["hooks"]
        ran = [h["command"] for gs in plugin.values() for g in gs for h in g["hooks"]] + self.commands()
        for n in self.hooks:
            if n != "lib":
                self.assertEqual(sum(f"/{n}.sh" in c for c in ran), 1, n)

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
        self.assertIn(f"{self.share}/current/claude/agentm/hooks/", hooks)
        self.assertNotIn(".claude/hooks", hooks)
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


class TestLaunchd(_Case):
    """The mac step, against a stub launchctl."""

    def setUp(self) -> None:
        super().setUp()
        os.environ["CALLS"] = str(self.calls)
        os.environ["AGENTM_SERVICE_MANAGER"] = "launchd"
        _stub(self.bin / "launchctl", _LAUNCHCTL)
        au.on_mac.return_value = True
        patch = mock.patch.object(au, "answers", return_value=True)
        patch.start()
        self.addCleanup(patch.stop)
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

    def test_a_runner_already_on_current_is_left_running(self) -> None:
        self.plist(f"{self.share}/current/scripts/agentm-runner.sh")
        self.load("com.agentm.runner")
        shutil.rmtree(self.old_state)
        self.ok()
        self.assertNotIn("bootout", self.calls.read_text())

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

    def test_a_tree_with_no_jobs_stops_it_too(self) -> None:
        self.plist(f"{self.root}/elsewhere/scripts/agentm-runner.sh")
        rc, _, err = self.run_it()
        self.assertEqual((rc, self.state()[0]), (1, None))
        self.assertIn("no jobs found", err)

    def test_jobs_that_do_not_move_leave_the_old_trigger(self) -> None:
        p = self.plist(f"{self.clone}/scripts/agentm-runner.sh")
        self.load("com.agentm.runner")
        before = p.read_bytes()
        real = au.migrate

        def late(root, trigger, *argv):
            return real(root, trigger, *argv) if "--check" in argv else subprocess.CompletedProcess([], 1, "", "disk full")
        with mock.patch.object(au, "migrate", side_effect=late):
            rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn(f"it still runs {self.clone}: disk full", err)
        self.assertEqual(p.read_bytes(), before)
        self.assertTrue((self.home / "loaded" / "com.agentm.runner").exists(), "the old job runs again")
        self.ok()
        self.assertIn("current", plistlib.loads(p.read_bytes())["ProgramArguments"][1])

    def test_a_job_that_does_not_load_again_is_said(self) -> None:
        self.plist(f"{self.clone}/scripts/agentm-runner.sh")
        self.load("com.agentm.runner")
        with mock.patch.dict(os.environ, {"BOOTSTRAP_FAILS": "1"}), mock.patch.object(au.time, "sleep"):
            rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("launchctl bootstrap", err)
        self.assertFalse((self.home / "loaded" / "com.agentm.runner").exists())
        self.ok()  # the next run loads it
        self.assertTrue((self.home / "loaded" / "com.agentm.runner").exists())
        self.calls.unlink()
        self.ok()
        self.assertNotIn("bootstrap", self.calls.read_text())

    def test_a_cycle_launchd_is_running_stops_it(self) -> None:
        self.plist(f"{self.clone}/scripts/agentm-runner.sh")
        self.load("com.agentm.runner")
        with mock.patch.dict(os.environ, {"RUNNER_STATE": "running"}):
            rc, _, err = self.run_it()
        self.assertEqual((rc, self.state()[0]), (1, None))
        self.assertIn("a runner cycle is running", err)

    def test_a_cycle_that_starts_later_is_not_killed(self) -> None:
        p = self.plist(f"{self.clone}/scripts/agentm-runner.sh")
        self.load("com.agentm.runner")
        before = p.read_bytes()
        real = au.ensure_service

        def meanwhile(changed, problems):
            os.environ["RUNNER_STATE"] = "running"
            return real(changed, problems)
        with mock.patch.object(au, "ensure_service", side_effect=meanwhile):
            rc, _, err = self.run_it()
        self.assertEqual((rc, self.state()[0]), (3, _V4))
        self.assertIn("a runner cycle is running", err)
        self.assertNotIn("bootout", self.calls.read_text())
        self.assertEqual(p.read_bytes(), before)
        self.assertFalse((self.home / ".agentm" / "runner").exists())
        del os.environ["RUNNER_STATE"]
        self.ok()
        self.assertIn("current", plistlib.loads(p.read_bytes())["ProgramArguments"][1])

    def test_the_jobs_move_from_where_launchd_keeps_them_not_the_shell(self) -> None:
        self.plist(f"{self.clone}/scripts/agentm-runner.sh")
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.root / "xdg"),
                                          "AGENTM_RUNNER_HOME": str(self.root / "elsewhere")}):
            self.ok()
        new = self.home / ".agentm" / "runner"
        self.assertEqual(json.loads((new / "state" / "a.json").read_text())["last_run"], 100)
        self.assertFalse((self.root / "elsewhere").exists())

    def test_a_rollback_restarts_the_daemon(self) -> None:
        self.load("com.agentm.daemon")
        shutil.rmtree(self.clone)
        shutil.rmtree(self.old_state)
        self.ok("--version", _V1)
        self.ok("--version", _V2)
        self.calls.unlink()
        self.ok("--rollback")
        self.assertIn("kickstart -k", self.calls.read_text())

    def test_a_daemon_that_does_not_come_back_is_said(self) -> None:
        self.load("com.agentm.daemon")
        au.answers.return_value = False
        shutil.rmtree(self.clone)
        shutil.rmtree(self.old_state)
        rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("does not answer", err)

    def fresh(self) -> None:
        """No runner to move: the daemon's job alone."""
        shutil.rmtree(self.clone)
        shutil.rmtree(self.old_state)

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
        with mock.patch.object(au.time, "sleep"):
            rc, _, err = self.run_it()
        self.assertEqual(rc, 3)
        self.assertIn("the memory daemon: its launchd job did not load", err)

    def test_removing_it_unloads_and_deletes_the_job(self) -> None:
        self.fresh()
        self.ok()
        problems: list = []
        au.remove_service(problems)
        self.assertEqual(problems, [])
        self.assertIn(f"bootout gui/{os.getuid()}/com.agentm.daemon", self.calls.read_text())
        self.assertFalse((self.agents / "com.agentm.daemon.plist").exists())
        self.assertFalse((self.home / "loaded" / "com.agentm.daemon").exists())
        au.remove_service(problems)  # a second time finds nothing to do
        self.assertEqual(problems, [])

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


class TestSystemd(_Case):
    """The Linux step, against a stub systemctl."""

    def setUp(self) -> None:
        super().setUp()
        os.environ.update(CALLS=str(self.calls), AGENTM_SERVICE_MANAGER="systemd")
        _stub(self.bin / "systemctl", _SYSTEMCTL)
        patch = mock.patch.object(au, "answers", return_value=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.unit = self.home / ".config" / "systemd" / "user" / "agentmd.service"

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

    def test_removing_it_disables_and_deletes_the_unit(self) -> None:
        self.ok()
        problems: list = []
        au.remove_service(problems)
        self.assertEqual(problems, [])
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
        patch = mock.patch.object(au, "answers", return_value=True)
        patch.start()
        self.addCleanup(patch.stop)

    def test_both_hosts_get_the_tools_once(self) -> None:
        self.ok()
        self.ok()
        url = "http://127.0.0.1:7821/mcp"
        self.assertEqual((self.home / ".claude-mcp").read_text().strip(), url)
        self.assertEqual((self.home / ".agy-mcp").read_text().strip(), url)
        self.assertEqual(self.calls.read_text().count("claude mcp add"), 1)

    def test_a_registration_at_another_address_is_replaced(self) -> None:
        (self.home / ".claude-mcp").write_text("http://127.0.0.1:9999/mcp\n")
        self.ok()
        self.assertEqual((self.home / ".claude-mcp").read_text().strip(), "http://127.0.0.1:7821/mcp")

    def test_a_daemon_that_does_not_answer_registers_nothing(self) -> None:
        au.answers.return_value = False
        self.ok()
        self.assertFalse((self.home / ".claude-mcp").exists())
        self.assertFalse((self.home / ".agy-mcp").exists())

    def test_unregistering_takes_them_out_of_both(self) -> None:
        self.ok()
        problems: list = []
        au.unregister_tools(problems)
        self.assertEqual(problems, [])
        self.assertFalse((self.home / ".claude-mcp").exists())
        self.assertFalse((self.home / ".agy-mcp").exists())
        au.unregister_tools(problems)  # nothing left to take out
        self.assertEqual(problems, [])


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
        with mock.patch.object(os, "getcwd", return_value=str(self.root)):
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


@unittest.skipIf(shutil.which("curl") is None, "curl")
class TestPrerequisites(_Case):
    """install.sh --release checks python3, curl and an agent before it fetches
    anything, and names every missing piece at once. PyYAML is not checked:
    TestInstallSh.test_no_pyyaml_on_the_machine installs without it."""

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
            (only / t).write_text("#!/bin/sh\n" + body)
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

    def test_no_python3_stops_the_install(self) -> None:
        r = self.install(self.path_of("curl", claude="exit 0\n"))
        self.stopped(r, "python3, 3.8 or newer")
        self.assertNotIn("curl,", r.stderr)
        self.assertNotIn("an agent", r.stderr)
        self.assertNotIn("AGENTM_NO_HOST", r.stderr)

    def test_every_missing_piece_is_named_at_once(self) -> None:
        r = self.install(self.path_of())
        self.stopped(r, "python3, 3.8 or newer", "curl, to download the release",
                     "Claude Code (`claude`) or Antigravity (`agy`)", "AGENTM_NO_HOST=1")
        self.assertEqual(r.stderr.count("\n  - "), 3, r.stderr)

    def test_a_python3_that_does_not_run_or_is_too_old(self) -> None:
        stub = 'echo "xcode-select: note: No developer tools were found, requesting install." >&2; exit 1\n'
        r = self.install(self.path_of("curl", python3=stub, claude="exit 0\n"))
        self.stopped(r, "a python3 that runs", "xcode-select --install")
        shutil.rmtree(self.root / "only")
        r = self.install(self.path_of("curl", python3="echo 3.7; exit 1\n", claude="exit 0\n"))
        self.stopped(r, "python3 3.8 or newer: this one is 3.7")

    def test_agy_counts_once_it_has_its_folder(self) -> None:
        path = self.path_of("python3", "curl", agy="exit 0\n")
        self.stopped(self.install(path), "agy is on PATH but has no ~/.gemini yet")
        (self.home / ".gemini").mkdir()
        self.assertNotIn("Missing:", self.install(path).stderr)

    def test_no_agent_on_purpose(self) -> None:
        os.environ["AGENTM_NO_HOST"] = "1"
        self.assertNotIn("Missing:", self.install(self.path_of("python3", "curl")).stderr)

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
        patch = mock.patch.object(au, "answers", return_value=True)
        patch.start()
        self.addCleanup(patch.stop)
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
        copy = self.claudes_copy()
        _stub(self.bin / "claude", "exit 0\n")  # on PATH; its answers are given below

        def claude(markets: str, plugins: str, rc: int = 0):
            def run(argv, **_kw):
                out = markets if "marketplace" in argv else plugins
                return subprocess.CompletedProcess(argv, rc, out, "")
            return mock.patch.object(au, "run", side_effect=run)

        with claude("[]", "[]"):
            self.assertEqual(au.claude_copy(), copy)
        for markets, plugins, rc in (
                ('[{"name":"agentm"}]', "[]", 0),               # a marketplace of that name
                ("[]", '[{"id":"agentm@agentm","scope":"project"}]', 0),  # the plugin, in one project
                ("[]", '[{"id":"other@agentm"}]', 0),           # another plugin from that marketplace
                ("[]", "[]", 1),                                # Claude failed
                ("not json", "[]", 0), ("[]", "not json", 0),
                ('{"name":"x"}', "[]", 0)):                     # not a list
            with self.subTest(markets=markets, plugins=plugins, rc=rc), claude(markets, plugins, rc):
                self.assertIsNone(au.claude_copy())
        with claude("[]", "[]"), mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.root / "work")}):
            self.assertIsNone(au.claude_copy())  # Claude would answer for another settings folder
        with claude("[]", "[]"), mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.home / ".claude")}):
            self.assertEqual(au.claude_copy(), copy)
        shutil.rmtree(copy)
        with claude("[]", "[]"):
            self.assertIsNone(au.claude_copy())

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
        """crontab is the login user's: in a scratch HOME, its $HOME is not this one."""
        _stub(self.bin / "crontab", f"echo '*/30 * * * * /bin/bash $HOME/{au.CRON_TAIL} run'\n")
        self.assertNotIn("crontab", self.ok("--uninstall"))
        with mock.patch.object(au.pwd, "getpwuid", return_value=mock.Mock(pw_dir=str(self.home))):
            self.assertIn("crontab -e", self.ok("--uninstall"))

    def test_its_arguments(self) -> None:
        for argv in (["--purge"], ["--uninstall", "--version", _V1], ["--uninstall", "--rollback"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                au.main(argv)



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
        name = self.site / "latest" / "download" / _NAMES[_V4]
        name.write_bytes(name.read_bytes() + b"x")
        r = self.sh("--release")
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not match its checksum", r.stderr)
        self.assertFalse(self.share.exists())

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
