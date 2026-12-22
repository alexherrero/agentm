#!/usr/bin/env python3
"""Unit tests for scripts/vault_lock.py — stdlib unittest, cross-platform.

Run directly:

    python3 scripts/test_vault_lock.py

Covers (V5-0 task 1 verification):
  - atomic_write: byte-exact, LF preserved, no .tmp remnant, fsync invoked
  - content_hash: stability + str/bytes equivalence + collision-freedom
  - vault_mutex: two-thread mutual exclusion (no interleave)
  - stale-takeover after a forced-old heartbeat
  - LockTimeout on a held, non-stale lock within `timeout`
  - atexit + signal cleanup removes the lockdir
  - lockdir resolves under the injected lock_root, never under the vault
"""
from __future__ import annotations

import errno
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import vault_lock as vl  # noqa: E402


class AtomicWriteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="vault-lock-aw-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def test_str_content_byte_exact(self) -> None:
        target = self.dir / "note.md"
        ret = vl.atomic_write(target, "hello\nworld\n")
        self.assertEqual(ret, target)
        self.assertEqual(target.read_bytes(), b"hello\nworld\n")

    def test_bytes_content_verbatim(self) -> None:
        target = self.dir / "raw.bin"
        payload = b"\x00\x01\x02\xffabc\n"
        vl.atomic_write(target, payload)
        self.assertEqual(target.read_bytes(), payload)

    def test_lf_preserved_no_crlf_translation(self) -> None:
        target = self.dir / "lf.md"
        vl.atomic_write(target, "a\nb\nc\n")
        # Byte-for-byte LF — the centralized writer must not reintroduce the
        # write_text CRLF translation the V4 Windows-CI fix removed.
        self.assertNotIn(b"\r\n", target.read_bytes())
        self.assertEqual(target.read_bytes(), b"a\nb\nc\n")

    def test_no_tmp_remnant(self) -> None:
        target = self.dir / "x.md"
        vl.atomic_write(target, "content")
        self.assertFalse((self.dir / "x.md.tmp").exists())
        self.assertEqual(list(self.dir.iterdir()), [target])

    def test_creates_parent_dir(self) -> None:
        target = self.dir / "nested" / "deep" / "f.md"
        vl.atomic_write(target, "ok")
        self.assertTrue(target.exists())

    def test_overwrite_replaces_atomically(self) -> None:
        target = self.dir / "o.md"
        vl.atomic_write(target, "first")
        vl.atomic_write(target, "second")
        self.assertEqual(target.read_text(encoding="utf-8"), "second")
        self.assertFalse((self.dir / "o.md.tmp").exists())

    def test_fsync_invoked_by_default(self) -> None:
        target = self.dir / "s.md"
        with mock.patch.object(vl.os, "fsync") as spy:
            vl.atomic_write(target, "data")
        spy.assert_called_once()
        # fsync is called on an integer fd.
        self.assertIsInstance(spy.call_args[0][0], int)

    def test_fsync_skipped_when_disabled(self) -> None:
        target = self.dir / "n.md"
        with mock.patch.object(vl.os, "fsync") as spy:
            vl.atomic_write(target, "data", fsync=False)
        spy.assert_not_called()
        self.assertEqual(target.read_text(encoding="utf-8"), "data")


class AtomicWriteFailurePathTests(unittest.TestCase):
    """A unique temp name is only half the contract; the other half is that a
    failed write leaves nothing behind. Vault walkers and the concurrency
    suites both assert `rglob("*.tmp") == []`, and a remnant now carries a
    pid+uuid name that no later run would ever overwrite."""

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="vault-lock-fail-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def test_no_tmp_remnant_when_the_write_fails(self) -> None:
        target = self.dir / "f.md"
        with mock.patch.object(vl.os, "fsync", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                vl.atomic_write(target, "data")
        self.assertEqual(list(self.dir.rglob("*.tmp")), [])
        self.assertFalse(target.exists())

    def test_no_tmp_remnant_when_the_rename_fails(self) -> None:
        target = self.dir / "f.md"
        with mock.patch.object(vl.os, "replace", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                vl.atomic_write(target, "data")
        self.assertEqual(list(self.dir.rglob("*.tmp")), [])

    @unittest.skipIf(platform.system() == "Windows", "POSIX mode bits")
    def test_target_mode_matches_a_plain_open(self) -> None:
        # `os.replace` carries the temp file's mode onto the target, so the
        # temp file must be created exactly as `open(p, "wb")` would create
        # it — 0o666 with the umask applied by the kernel. A `mkstemp`-based
        # fix would force 0o600 and silently tighten every vault file it
        # rewrote, which is why this writer uses `os.open(..., O_EXCL, 0o666)`.
        written = self.dir / "via-atomic-write.md"
        vl.atomic_write(written, "data")

        reference = self.dir / "via-plain-open.md"
        with open(reference, "wb") as f:
            f.write(b"data")

        self.assertEqual(
            written.stat().st_mode & 0o777,
            reference.stat().st_mode & 0o777,
        )


class ReplaceRetryTests(unittest.TestCase):
    """`_replace` retries the Windows rename-contention PermissionError but
    must not swallow a real one. Driven with an injected `os.replace` so the
    behavior is checked on every OS, not only the one that produces it."""

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="vault-lock-retry-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def test_transient_permission_error_is_retried(self) -> None:
        target = self.dir / "contended.md"
        real_replace = os.replace
        attempts = []

        def flaky_replace(src: object, dst: object) -> None:
            attempts.append(1)
            if len(attempts) <= 3:
                raise PermissionError(13, "Access is denied")
            return real_replace(src, dst)  # type: ignore[arg-type]

        with mock.patch.object(vl.os, "replace", flaky_replace):
            vl.atomic_write(target, "landed\n")

        self.assertEqual(len(attempts), 4)
        self.assertEqual(target.read_text(encoding="utf-8"), "landed\n")
        self.assertEqual(list(self.dir.rglob("*.tmp")), [])

    def test_persistent_permission_error_surfaces_after_the_deadline(self) -> None:
        # A read-only target or an ACL denial never clears, so the caller must
        # still see the real error rather than an unbounded retry loop.
        target = self.dir / "denied.md"
        boom = PermissionError(13, "Access is denied")
        with mock.patch.object(vl, "_REPLACE_RETRY_TIMEOUT", 0.05):
            with mock.patch.object(vl.os, "replace", side_effect=boom):
                with self.assertRaises(PermissionError) as caught:
                    vl.atomic_write(target, "never lands")
        self.assertIs(caught.exception, boom)
        self.assertEqual(list(self.dir.rglob("*.tmp")), [])

    def test_non_permission_errors_are_not_retried(self) -> None:
        target = self.dir / "other.md"
        attempts = []

        def failing_replace(src: object, dst: object) -> None:
            attempts.append(1)
            raise OSError("boom")

        with mock.patch.object(vl.os, "replace", failing_replace):
            with self.assertRaises(OSError):
                vl.atomic_write(target, "data")
        self.assertEqual(len(attempts), 1)


class AtomicWriteConcurrencyTests(unittest.TestCase):
    """N writers aimed at ONE path, deterministically interleaved.

    `os.replace` is gated on a barrier, so every writer has finished its temp
    file before any rename lands. That is precisely the interleaving a shared
    `<name>.tmp` cannot survive: the first rename moves the one shared temp
    away and every later writer raises `FileNotFoundError` renaming a name
    that no longer exists. Forcing the interleaving is the point — the same
    race reached production and only ever showed up as a nondeterministic
    Linux-only CI flake in the 8-way concurrent `memory_forget` test, which
    passed 8 consecutive local runs on macOS while the bug was live.
    """

    WRITERS = 8

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="vault-lock-race-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.target = self.dir / "hot.md"

    def _payloads(self) -> set[str]:
        return {f"payload-{i}\n" for i in range(self.WRITERS)}

    @staticmethod
    def _windows_style_replace():
        """An `os.replace` that fails the loser of a destination collision the
        way `MoveFileEx` does, so Windows' rename semantics are exercised on
        every platform rather than only on the Windows runner.

        POSIX `rename` serializes concurrent renames onto one destination;
        Windows needs a delete handle on the destination and fails the loser
        with `PermissionError` (WinError 5). Emulating it here is what makes
        that failure reproducible locally — the real thing was only visible
        after a CI round-trip."""
        real_replace = os.replace
        in_flight = threading.Lock()

        def windows_replace(src: object, dst: object) -> None:
            if not in_flight.acquire(blocking=False):
                raise PermissionError(13, "Access is denied")
            try:
                return real_replace(src, dst)  # type: ignore[arg-type]
            finally:
                in_flight.release()

        return windows_replace

    def _run_gated_writers(self, replace_impl=None) -> tuple[list[BaseException], list[str]]:
        """Fire WRITERS threads at one target, each with its own payload, and
        release them all into `os.replace` together. Returns the exceptions
        they raised and the temp paths they tried to rename."""
        barrier = threading.Barrier(self.WRITERS)
        real_replace = replace_impl or os.replace
        sources: list[str] = []
        errors: list[BaseException] = []
        bookkeeping = threading.Lock()
        gate = threading.local()

        def gated_replace(src: object, dst: object) -> None:
            # Gate each thread's FIRST rename attempt only. `_replace` retries
            # Windows contention, and a barrier is single-use per generation —
            # re-entering it on a retry would hang waiting for 8 parties that
            # already went through.
            if not getattr(gate, "passed", False):
                gate.passed = True
                with bookkeeping:
                    sources.append(str(src))
                # Every writer's temp file now exists; hold them here so the
                # renames contend rather than happening to serialize.
                barrier.wait(timeout=30)
            return real_replace(src, dst)  # type: ignore[arg-type]

        def write(i: int) -> None:
            try:
                vl.atomic_write(self.target, f"payload-{i}\n")
            except BaseException as e:  # noqa: BLE001 — "none of these" is the assertion
                with bookkeeping:
                    errors.append(e)

        with mock.patch.object(vl.os, "replace", gated_replace):
            threads = [
                threading.Thread(target=write, args=(i,)) for i in range(self.WRITERS)
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=60)
            self.assertEqual([t.name for t in threads if t.is_alive()], [])
        return errors, sources

    def test_concurrent_writers_none_raise(self) -> None:
        errors, _ = self._run_gated_writers()
        self.assertEqual(errors, [], f"concurrent atomic_write raised: {errors!r}")

    def test_concurrent_writers_never_share_a_temp_name(self) -> None:
        _, sources = self._run_gated_writers()
        self.assertEqual(len(sources), self.WRITERS)
        self.assertEqual(
            len(set(sources)),
            self.WRITERS,
            f"writers shared a temp name: {sorted(set(sources))!r}",
        )

    def test_concurrent_writers_leave_one_whole_payload(self) -> None:
        self._run_gated_writers()
        # Last-write-wins is fine; a torn or blended file is not.
        self.assertIn(self.target.read_text(encoding="utf-8"), self._payloads())

    def test_concurrent_writers_leave_no_tmp_remnant(self) -> None:
        self._run_gated_writers()
        self.assertEqual(list(self.dir.rglob("*.tmp")), [])
        self.assertEqual(list(self.dir.iterdir()), [self.target])

    def test_concurrent_writers_survive_windows_rename_contention(self) -> None:
        # The unique temp name fixes the rename's source; this covers the
        # destination, which Windows fails rather than serializes. Ran green on
        # Mac and Linux and failed 6-of-8 writers on the Windows runner before
        # `_replace` bounded-retried it.
        errors, _ = self._run_gated_writers(self._windows_style_replace())
        self.assertEqual(errors, [], f"concurrent atomic_write raised: {errors!r}")
        self.assertIn(self.target.read_text(encoding="utf-8"), self._payloads())
        self.assertEqual(list(self.dir.rglob("*.tmp")), [])


class ContentHashTests(unittest.TestCase):
    def test_stable(self) -> None:
        self.assertEqual(vl.content_hash("abc"), vl.content_hash("abc"))

    def test_str_bytes_equivalence(self) -> None:
        self.assertEqual(vl.content_hash("abc"), vl.content_hash(b"abc"))

    def test_distinct_inputs_distinct_hashes(self) -> None:
        self.assertNotEqual(vl.content_hash("abc"), vl.content_hash("abd"))

    def test_is_sha256_hex(self) -> None:
        h = vl.content_hash("abc")
        self.assertEqual(len(h), 64)
        int(h, 16)  # raises ValueError if not hex


class LockdirResolutionTests(unittest.TestCase):
    def test_lockdir_under_injected_root_never_under_vault(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="vault-lock-root-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        vault = Path(tempfile.mkdtemp(prefix="vault-lock-vault-"))
        self.addCleanup(shutil.rmtree, vault, ignore_errors=True)

        lockdir = vl._lockdir_for(vault, root)
        # Resolves under the injected root...
        self.assertEqual(Path(os.path.commonpath([lockdir, root])), root)
        # ...and the vault is never an ancestor of the lock (R4 rule 1).
        self.assertNotIn(Path(os.path.realpath(vault)), lockdir.parents)
        self.assertNotIn(str(vault), str(lockdir))
        # Pure computation: nothing created on disk yet.
        self.assertFalse(lockdir.exists())

    def test_default_root_is_dot_cache_agentm_locks(self) -> None:
        vault = "/some/vault/path"
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("XDG_CACHE_HOME", None)
            lockdir = vl._lockdir_for(vault, None)
        expected_base = Path.home() / ".cache" / "agentm" / "locks"
        self.assertEqual(Path(os.path.commonpath([lockdir, expected_base])), expected_base)

    def test_xdg_cache_home_honored(self) -> None:
        vault = "/some/vault/path"
        fake_xdg = "/tmp/xdg-cache-test-vault-lock"
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": fake_xdg}):
            lockdir = vl._lockdir_for(vault, None)
        # Path-aware ancestor check: str.startswith breaks on Windows back-slash
        # separators, but the lockdir is rooted under XDG_CACHE_HOME on every
        # platform. Mirrors test_default_root_is_dot_cache_agentm_locks above.
        self.assertEqual(Path(os.path.commonpath([lockdir, Path(fake_xdg)])), Path(fake_xdg))

    def test_symlink_aliases_collide_on_same_lock(self) -> None:
        # Two paths pointing at the same physical vault must hash to one lock.
        real = Path(tempfile.mkdtemp(prefix="vault-lock-real-"))
        self.addCleanup(shutil.rmtree, real, ignore_errors=True)
        link = Path(tempfile.mkdtemp(prefix="vault-lock-ln-")) / "alias"
        self.addCleanup(shutil.rmtree, link.parent, ignore_errors=True)
        try:
            os.symlink(real, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unsupported on this platform")
        root = Path(tempfile.mkdtemp(prefix="vault-lock-root2-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        self.assertEqual(vl._lockdir_for(real, root), vl._lockdir_for(link, root))


class VaultMutexTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="vault-lock-mtx-root-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.vault = Path(tempfile.mkdtemp(prefix="vault-lock-mtx-vault-"))
        self.addCleanup(shutil.rmtree, self.vault, ignore_errors=True)

    def test_mutual_exclusion_no_interleave(self) -> None:
        events: list[tuple[str, int]] = []

        def worker(tid: int) -> None:
            with vl.vault_mutex(self.vault, lock_root=self.root, timeout=10.0):
                events.append(("enter", tid))
                time.sleep(0.05)
                events.append(("exit", tid))

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(events), 8)
        # If the mutex serializes, each thread's enter is immediately followed
        # by its own exit — no two enters in a row.
        for i in range(0, len(events), 2):
            self.assertEqual(events[i][0], "enter", f"interleave at {events}")
            self.assertEqual(events[i + 1][0], "exit", f"interleave at {events}")
            self.assertEqual(events[i][1], events[i + 1][1], f"interleave at {events}")

    def test_lock_released_after_block(self) -> None:
        # Sequential acquisitions succeed (release actually frees the lock).
        for _ in range(3):
            with vl.vault_mutex(self.vault, lock_root=self.root, timeout=5.0):
                pass
        lockdir = vl._lockdir_for(self.vault, self.root)
        self.assertFalse(lockdir.exists())

    def test_permission_error_on_existing_lockdir_is_treated_as_contention(self) -> None:
        # Windows can raise PermissionError (WinError 5) instead of
        # FileExistsError for the identical mkdir-race a POSIX runner
        # always reports as FileExistsError -- found by a real Windows CI
        # failure (an 8-thread concurrency test in a sibling module,
        # ingest_sweep.py, triggered it reliably; never reproduces on
        # POSIX). This simulates that race directly: os.mkdir raises
        # PermissionError once, while the lockdir already exists (another
        # thread got there first) -- must retry, not propagate the error.
        lockdir = vl._lockdir_for(self.vault, self.root)
        lockdir.parent.mkdir(parents=True, exist_ok=True)
        os.mkdir(lockdir)
        os.utime(lockdir, None)  # fresh heartbeat, so the retry path (not takeover) is exercised

        # Scoped to the exact lockdir path only -- pathlib.Path.mkdir()
        # delegates to os.mkdir internally (confirmed against this Python's
        # own pathlib source), so an unscoped patch would also intercept
        # _acquire's earlier `lockdir.parent.mkdir(parents=True,
        # exist_ok=True)` call, which must go through untouched here.
        call_count = {"n": 0}
        real_mkdir = os.mkdir
        real_rmdir = os.rmdir

        def _intercept(path, *args, **kwargs):
            if Path(path) != lockdir:
                return real_mkdir(path, *args, **kwargs)
            call_count["n"] += 1
            if call_count["n"] == 1:
                raise PermissionError(5, "Access is denied")
            real_rmdir(lockdir)  # the "other holder" releases before the second attempt
            return real_mkdir(path, *args, **kwargs)

        with mock.patch("os.mkdir", side_effect=_intercept):
            with vl.vault_mutex(self.vault, lock_root=self.root, timeout=2.0, stale=10.0):
                pass
        self.assertGreaterEqual(call_count["n"], 1)

    def test_permission_error_on_nonexistent_lockdir_still_raises(self) -> None:
        # A genuine permission problem creating the lockdir itself -- NOT
        # the Windows mkdir-race case -- must still raise, not be silently
        # retried forever. _acquire discriminates the two by the deadline
        # rather than by a filesystem probe: contention clears in
        # milliseconds, an unwritable lock root never does, so a
        # PermissionError that outlives `timeout` is re-raised as itself
        # (with its own accurate message, not a LockTimeout). Scoped to the
        # exact lockdir path (see the sibling test's own comment) so the
        # earlier, unrelated `lockdir.parent.mkdir(parents=True,
        # exist_ok=True)` call succeeds normally and this genuinely
        # exercises _acquire's own except-block, not a different failure
        # point entirely.
        lockdir = vl._lockdir_for(self.vault, self.root)
        real_mkdir = os.mkdir

        def _intercept(path, *args, **kwargs):
            if Path(path) != lockdir:
                return real_mkdir(path, *args, **kwargs)
            raise PermissionError(13, "Permission denied")

        with mock.patch("os.mkdir", side_effect=_intercept):
            with self.assertRaises(PermissionError):
                with vl.vault_mutex(self.vault, lock_root=self.root, timeout=0.5, stale=10.0):
                    pass
        self.assertFalse(lockdir.exists())

    def test_permission_error_when_holder_releases_before_check_is_contention(self) -> None:
        # The regression this test pins. _acquire used to discriminate a
        # genuine permission problem from the Windows mkdir-race by asking
        # whether the lockdir existed right after the failed mkdir. That
        # check is time-of-check-to-time-of-use: the holder can RELEASE
        # between our mkdir failing and the check running, so `exists()`
        # reads False for what was pure contention -- and the loser raised
        # a spurious PermissionError. It was this loop's own recurring
        # Windows CI failure, and the same hole a caller under contention
        # could hit in production.
        #
        # Simulate exactly that interleaving: mkdir raises PermissionError
        # once, and the lockdir does NOT exist afterwards (the winner
        # already released). The acquisition must succeed on retry.
        lockdir = vl._lockdir_for(self.vault, self.root)
        call_count = {"n": 0}
        real_mkdir = os.mkdir

        def _intercept(path, *args, **kwargs):
            if Path(path) != lockdir:
                return real_mkdir(path, *args, **kwargs)
            call_count["n"] += 1
            if call_count["n"] == 1:
                # Lockdir deliberately absent here — the winner released
                # in the window between our mkdir and any existence check.
                raise PermissionError(5, "Access is denied")
            return real_mkdir(path, *args, **kwargs)

        acquired = False
        with mock.patch("os.mkdir", side_effect=_intercept):
            with vl.vault_mutex(self.vault, lock_root=self.root, timeout=2.0, stale=10.0):
                acquired = True
        self.assertTrue(acquired, "a released-in-between race must retry, not raise")
        self.assertEqual(call_count["n"], 2, "expected exactly one retry after the raced mkdir")
        self.assertFalse(lockdir.exists(), "lock not released on exit")

    def test_stale_takeover(self) -> None:
        lockdir = vl._lockdir_for(self.vault, self.root)
        lockdir.parent.mkdir(parents=True, exist_ok=True)
        os.mkdir(lockdir)
        # Force the heartbeat 100s old (>> stale=10) → crashed-holder takeover.
        old = time.time() - 100.0
        os.utime(lockdir, (old, old))

        t0 = time.monotonic()
        acquired = False
        with vl.vault_mutex(self.vault, lock_root=self.root, timeout=5.0, stale=10.0):
            acquired = True
        elapsed = time.monotonic() - t0
        self.assertTrue(acquired)
        self.assertLess(elapsed, 2.0, "takeover should be near-immediate, not a timeout wait")

    def test_lock_timeout_on_held_fresh_lock(self) -> None:
        lockdir = vl._lockdir_for(self.vault, self.root)
        lockdir.parent.mkdir(parents=True, exist_ok=True)
        os.mkdir(lockdir)
        os.utime(lockdir, None)  # fresh heartbeat → not a takeover candidate
        try:
            t0 = time.monotonic()
            with self.assertRaises(vl.LockTimeout):
                with vl.vault_mutex(self.vault, lock_root=self.root, timeout=0.5, stale=10.0):
                    pass
            elapsed = time.monotonic() - t0
            # It actually waited ~timeout before giving up (didn't fail fast,
            # didn't hang).
            self.assertGreaterEqual(elapsed, 0.4)
            self.assertLess(elapsed, 3.0)
        finally:
            os.rmdir(lockdir)

    def test_atexit_cleanup_removes_held_lockdir(self) -> None:
        # Simulate a process that acquired but never released (crash before
        # __exit__): the atexit-registered cleanup must remove the lockdir.
        lockdir = vl._lockdir_for(self.vault, self.root)
        vl._acquire(lockdir, timeout=5.0, stale=10.0)
        try:
            self.assertTrue(lockdir.exists())
            self.assertIn(str(lockdir), vl._held_lockdirs)
            vl._cleanup_all()  # the function registered with atexit
            self.assertFalse(lockdir.exists())
            self.assertNotIn(str(lockdir), vl._held_lockdirs)
        finally:
            vl._unmark_held(lockdir)
            try:
                os.rmdir(lockdir)
            except OSError:
                pass

    @unittest.skipIf(platform.system() == "Windows", "POSIX signal semantics")
    def test_signal_cleanup_removes_lockdir_in_subprocess(self) -> None:
        # Real proof: a child acquires the lock, we SIGTERM it, and the signal
        # handler must remove the lockdir before the process dies.
        root = Path(tempfile.mkdtemp(prefix="vault-lock-sig-root-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        vault = Path(tempfile.mkdtemp(prefix="vault-lock-sig-vault-"))
        self.addCleanup(shutil.rmtree, vault, ignore_errors=True)
        ready = root / "ready.txt"

        child = textwrap.dedent(
            f"""
            import os, sys, time
            sys.path.insert(0, {str(_HERE)!r})
            import vault_lock as vl
            lockdir = vl._lockdir_for({str(vault)!r}, {str(root)!r})
            vl._acquire(lockdir, timeout=5.0, stale=10.0)
            with open({str(ready)!r}, "w") as f:
                f.write(str(lockdir))
            time.sleep(30)
            """
        )
        proc = subprocess.Popen([sys.executable, "-c", child])
        try:
            # Wait for the child to acquire + announce the lockdir.
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and not ready.exists():
                time.sleep(0.02)
            self.assertTrue(ready.exists(), "child never acquired the lock")
            lockdir = Path(ready.read_text().strip())
            self.assertTrue(lockdir.exists(), "lockdir missing after child acquired")

            proc.terminate()  # SIGTERM
            proc.wait(timeout=5.0)

            # The signal handler should have removed the lockdir on the way out.
            gone_deadline = time.monotonic() + 2.0
            while time.monotonic() < gone_deadline and lockdir.exists():
                time.sleep(0.02)
            self.assertFalse(lockdir.exists(), "signal handler did not clean up the lockdir")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5.0)


class KeyFolderTests(unittest.TestCase):
    """The per-vault folder that holds `lock` goes when the lock does.

    Until 2026-12-22 nothing removed it, so every scratch vault that ever took
    a lock left an empty folder for good (188,000 on one machine). Removing it
    means an acquirer can find it gone at any moment, which is what the race
    tests here cover."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="vault-lock-key-root-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.vault = self.root.parent / (self.root.name + "-vault")
        self.lockdir = vl._lockdir_for(self.vault, self.root)

    def _fail_lock_mkdir(self, code: int, times: int | None = None):
        """os.mkdir(lockdir) fails with `code`, its key folder removed first."""
        real = os.mkdir
        self.calls = 0

        def _mkdir(path, *args, **kwargs):
            if Path(path) == self.lockdir:
                self.calls += 1
                if times is None or self.calls <= times:
                    os.rmdir(self.lockdir.parent)
                    raise OSError(code, os.strerror(code), str(path))
            return real(path, *args, **kwargs)

        return mock.patch("os.mkdir", side_effect=_mkdir)

    def test_many_vaults_leave_nothing_in_the_lock_root(self) -> None:
        for i in range(10):
            with vl.vault_mutex(self.root / f"vault-{i}", lock_root=self.root) as held:
                self.assertTrue(held.is_dir())
        self.assertEqual(os.listdir(self.root), [])

    def test_cleanup_at_exit_removes_the_key_folder_too(self) -> None:
        vl._acquire(self.lockdir, timeout=5.0, stale=10.0)
        vl._cleanup_all()
        self.assertEqual(os.listdir(self.root), [])

    def test_a_waiter_that_gives_up_leaves_the_holders_lock_alone(self) -> None:
        with vl.vault_mutex(self.vault, lock_root=self.root):
            with self.assertRaises(vl.LockTimeout):
                with vl.vault_mutex(self.vault, lock_root=self.root, timeout=0.05):
                    pass
            self.assertTrue(self.lockdir.is_dir())

    def test_a_key_folder_removed_before_the_lock_is_made_is_made_again(self) -> None:
        # macOS answers EINVAL when the folder goes while the mkdir is running.
        for code in (errno.ENOENT, errno.EINVAL):
            with self.subTest(errno.errorcode[code]):
                with self._fail_lock_mkdir(code, times=1):
                    # A zero timeout still gets its one honest attempt.
                    with vl.vault_mutex(self.vault, lock_root=self.root, timeout=0.0):
                        self.assertTrue(self.lockdir.is_dir())
                self.assertEqual(self.calls, 2)

    def test_a_key_folder_that_keeps_going_ends_in_a_lock_timeout(self) -> None:
        with self._fail_lock_mkdir(errno.ENOENT):
            with self.assertRaises(vl.LockTimeout):
                with vl.vault_mutex(self.vault, lock_root=self.root, timeout=0.2):
                    pass
        self.assertEqual(os.listdir(self.root), [])

    def _fail_key_mkdir(self, exc: OSError):
        """The first Path.mkdir of the key folder raises `exc`."""
        real = Path.mkdir
        key = self.lockdir.parent
        self.calls = 0

        def _mkdir(path, *args, **kwargs):
            if path == key:
                self.calls += 1
                if self.calls == 1:
                    raise exc
            return real(path, *args, **kwargs)

        return mock.patch.object(Path, "mkdir", _mkdir)

    def test_a_key_folder_that_goes_during_its_own_mkdir_is_retried(self) -> None:
        # Path.mkdir(exist_ok=True) raises FileExistsError when the folder was
        # there for the mkdir and gone for the is_dir() check after it.
        with self._fail_key_mkdir(FileExistsError(errno.EEXIST, "File exists")):
            with vl.vault_mutex(self.vault, lock_root=self.root, timeout=2.0):
                self.assertTrue(self.lockdir.is_dir())
        self.assertEqual(self.calls, 2)

    def test_a_file_where_the_key_folder_should_be_raises_at_once(self) -> None:
        self.lockdir.parent.write_text("in the way", encoding="utf-8")
        t0 = time.monotonic()
        with self.assertRaises(FileExistsError):
            with vl.vault_mutex(self.vault, lock_root=self.root, timeout=10.0):
                pass
        self.assertLess(time.monotonic() - t0, 2.0)

    def test_permission_denied_on_the_key_folder_is_retried_only_on_windows(self) -> None:
        for windows in (True, False):
            with self.subTest(windows=windows), mock.patch.object(vl, "_WINDOWS", windows), \
                    self._fail_key_mkdir(PermissionError(errno.EACCES, "Access is denied")):
                mutex = vl.vault_mutex(self.vault, lock_root=self.root, timeout=2.0)
                if windows:
                    with mutex:
                        self.assertTrue(self.lockdir.is_dir())
                else:
                    with self.assertRaises(PermissionError):
                        mutex.__enter__()

    def test_contention_loses_no_lock_and_leaves_nothing(self) -> None:
        # Every release removes the folder the other threads are about to use.
        errors: list[str] = []
        inside = 0
        taken = 0

        def worker() -> None:
            nonlocal inside, taken
            try:
                for _ in range(60):
                    with vl.vault_mutex(self.vault, lock_root=self.root, timeout=60.0, stale=60.0):
                        inside += 1
                        if inside != 1:
                            errors.append("two holders at once")
                        taken += 1
                        inside -= 1
            except Exception as e:  # noqa: BLE001 — reported below
                errors.append(repr(e))

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(taken, 8 * 60)
        self.assertEqual(os.listdir(self.root), [])


if __name__ == "__main__":
    unittest.main()
