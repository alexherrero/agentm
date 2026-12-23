#!/usr/bin/env python3
"""vault_lock — the Phase-0 vault-write protocol (R4 concurrency floor).

The write-safety library that lets N≥2 concurrent agent sessions write the
shared Google-Drive-synced MemoryVault without lost updates or torn files.
This is the floor `harness_memory.py` and the `/memory save`/`evolve` scripts
route their vault writes through (V5-0); the future Phase-1 singleton broker
(V5-9) must also route through *this* module (writer #2), so the protocol has
exactly one implementation.

Public surface:

    atomic_write(path, content, *, fsync=True) -> Path
        The ONE canonical writer. Write bytes to a per-writer-unique temp file
        in the same directory, ``os.fsync`` the temp fd, then ``os.replace``
        onto the target. The temp name carries pid + uuid4 precisely because
        the writer is shared: a fixed ``<path>.tmp`` is one name that every
        concurrent writer aimed at the same target competes for, so the first
        ``os.replace`` renames it away and the second dies with
        ``FileNotFoundError``. Uniqueness per writer is what makes "ONE
        canonical writer" safe to call from N sessions at once.
        Bytes-mode (str is encoded utf-8) so LF-only line endings are
        preserved byte-for-byte across Mac/Linux/Windows (the V4 Windows-CI
        fix). Plain ``fsync``, NOT ``F_FULLFSYNC`` (DC-5): macOS fsync is not
        a durability guarantee, but it keeps each Drive-uploaded snapshot
        internally consistent, which is the property we need — the cloud copy
        is the durability backstop.

    content_hash(data) -> str
        sha256 hex of bytes/str. The compare-and-swap (CAS) currency that
        replaces the V4 mtime check (R4 rule 4: Drive re-downloads make mtime
        weak; content hash does not lie).

    vault_mutex(vault_path, *, timeout=10.0, stale=10.0, lock_root=None)
        One global per-vault advisory mutex as a context manager. The lockdir
        lives on a LOCAL, non-synced path — ``<lock_root or
        ~/.cache/agentm/locks>/<sha256(realpath(vault))>/lock`` — NEVER inside
        the synced vault (R4 rule 1). Acquisition is ``mkdir`` (atomic /
        O_EXCL-equivalent) with bounded block-and-backoff up to ``timeout``,
        then ``LockTimeout``. Liveness is an mtime heartbeat (the lockdir's own
        mtime, touched every ``stale``/2 s by a daemon thread) — NO PIDs in the
        lock (R4 rule 3). A lock whose heartbeat is older than ``stale`` is
        declared crashed and taken over. ``atexit`` + SIGINT/SIGTERM handlers
        remove any still-held lockdirs on process death. ``lock_root`` is
        injectable so tests never pollute the real ``~/.cache``. The
        per-vault key folder (``<sha256(realpath(vault))>``) is made on
        acquire and removed again on release once it is empty, so a lock on a
        short-lived vault leaves nothing behind.

Errors:

    LockTimeout                  — vault_mutex could not acquire within timeout.
    ConcurrentModificationError  — CAS mismatch: the file changed between read
                                   and write (re-read, re-apply, retry). Canonical
                                   home for the error `harness_memory` re-exports.

Stdlib-only. POSIX-first (the lock works on Windows too — mkdir is atomic
there — but signal-driven cleanup is best-effort off POSIX). No third-party
deps. See agentm ROADMAP § V5-0, ADR 0012, and [[research-concurrent-vault-writes]]
(R4 — the five hard rules + hazards table).
"""
from __future__ import annotations

import atexit
import errno
import hashlib
import os
import signal
import stat
import threading
import time
import uuid
from pathlib import Path

__all__ = [
    "atomic_write",
    "content_hash",
    "vault_mutex",
    "LockTimeout",
    "ConcurrentModificationError",
]


# -----------------------------------------------------------------------------
# Errors (the one vault-write error vocabulary)
# -----------------------------------------------------------------------------

class LockTimeout(RuntimeError):
    """Raised by `vault_mutex` when the per-vault lock could not be acquired
    within `timeout` seconds and the holder's heartbeat is still fresh (not
    stale → not a takeover candidate). The caller should back off and retry,
    or surface the contention; it must NOT write the vault un-serialized."""


class ConcurrentModificationError(RuntimeError):
    """Raised when a content-hash CAS check fails: the file changed between the
    caller's read and its write — another agent or device modified it. The
    caller is expected to re-read, re-apply its change, and retry.

    Canonical home for the error type; `harness_memory.safe_write_replace_style`
    re-exports it so the codebase keeps one error vocabulary (V5-0 DC-3)."""


# -----------------------------------------------------------------------------
# Canonical atomic writer + hash
# -----------------------------------------------------------------------------

# How long `_replace` retries a Windows rename-contention PermissionError
# before giving up and re-raising. Contention clears in milliseconds; this
# only needs to outlast a burst of concurrent writers, not a wedged file.
_REPLACE_RETRY_TIMEOUT = 2.0


def _replace(tmp: Path, path: Path) -> None:
    """`os.replace(tmp, path)`, retrying a Windows contention PermissionError.

    On Windows `os.replace` is `MoveFileEx`, which needs a delete handle on the
    destination. Two renames landing on one destination at the same moment
    don't serialize there — the loser fails with `PermissionError` (WinError 5,
    "Access is denied"). POSIX `rename` has no such window.

    This is the same Windows race `_acquire` already documents for `os.mkdir`,
    and it is bounded the same way and for the same reason: contention clears
    in milliseconds, while a genuine permission problem — a read-only target,
    an ACL denial, a file another process holds open — never does. So retry
    until the deadline, then re-raise the original error, which surfaces with
    its own accurate message rather than as a spurious success or a made-up
    error type.

    Found by CI, not reasoned about in advance: the 8-writer contention test
    below passed on Mac and Linux and failed 6-of-8 writers on Windows.
    """
    deadline = time.monotonic() + _REPLACE_RETRY_TIMEOUT
    backoff = 0.001
    while True:
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(min(backoff, max(0.0, deadline - time.monotonic())))
            backoff = min(backoff * 2, 0.05)


def atomic_write(path: Path | str, content: str | bytes, *, fsync: bool = True) -> Path:
    """Atomically write `content` to `path` via temp→fsync→rename (R4 rule 2).

    Bytes-mode: `str` is encoded utf-8 with no newline translation, so LF-only
    endings survive byte-for-byte. The temp file is created in the SAME
    directory as the target (so `os.replace` is a same-filesystem atomic
    rename) under a name unique to this writer, its fd is fsync'd (unless
    `fsync=False`), then renamed onto the target. The parent directory is
    created if absent. Returns the target path.

    The temp name must be per-writer, not `<name>.tmp`: one shared temp name
    means concurrent writers of the same target all write the same file and
    then race to rename it, so the first `os.replace` succeeds and every later
    one raises `FileNotFoundError` — the name it was about to rename is
    already gone. That bug shipped, and surfaced as a nondeterministic
    Linux-only CI flake in the 8-way concurrent `memory_forget` test.

    `os.open` with `O_EXCL` rather than `tempfile.mkstemp` so the temp file
    keeps the umask-derived 0o666 mode plain `open(tmp, "wb")` gave it —
    `mkstemp` forces 0o600, and `os.replace` carries the temp file's mode onto
    the target, which would silently tighten every vault file it rewrote.

    A unique temp name fixes the rename's *source*; `_replace` handles the
    contention Windows still has on its *destination*. Both are needed for N
    concurrent writers of one target to all come back clean.

    `fsync` uses plain `os.fsync`, never `F_FULLFSYNC` (DC-5).
    """
    path = Path(path)
    data = content.encode("utf-8") if isinstance(content, str) else content
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            if fsync:
                os.fsync(f.fileno())
        _replace(tmp, path)
    except BaseException:
        # A unique temp name is only half the contract — the other half is
        # that a failed write leaves no `.tmp` remnant behind for a vault
        # walker (or the concurrency tests' `rglob("*.tmp")` assertion) to
        # trip over. `os.replace` consumed the name on the success path, so
        # this unlink only ever fires on a genuine failure.
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def content_hash(data: str | bytes) -> str:
    """Return the sha256 hex digest of `data` (str encoded utf-8). The CAS
    currency — stable across processes/devices, unlike mtime (R4 rule 4)."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


# -----------------------------------------------------------------------------
# Per-vault advisory mutex (local lockdir + mtime heartbeat, no PIDs)
# -----------------------------------------------------------------------------

def _default_lock_root() -> Path:
    """`~/.cache/agentm/locks`, honoring `XDG_CACHE_HOME` when set (so the lock
    base is overridable and CI/dev machines have a second escape valve beyond
    the injectable `lock_root`). NEVER inside the synced vault (R4 rule 1)."""
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else Path.home() / ".cache"
    return base / "agentm" / "locks"


def _lockdir_for(vault_path: Path | str, lock_root: Path | str | None) -> Path:
    """Resolve the local lockdir for `vault_path`: ``<root>/<sha256(realpath
    vault)>/lock``. `realpath` so different symlink aliases to the same physical
    vault collide on one lock (which is what mutual exclusion requires).
    Pure path computation — does not touch the filesystem."""
    root = Path(lock_root) if lock_root is not None else _default_lock_root()
    key = content_hash(os.path.realpath(str(vault_path)))
    return root / key / "lock"


# Process-global registry of currently-held lockdirs, so atexit / signal
# handlers can remove them on abnormal exit. No PIDs live *in* the lock (R4
# rule 3); this is purely in-process bookkeeping for cleanup.
_held_lockdirs: set[str] = set()
_held_lock = threading.Lock()
_atexit_installed = False
_signals_installed = False


def _mark_held(lockdir: Path) -> None:
    with _held_lock:
        _held_lockdirs.add(str(lockdir))


def _unmark_held(lockdir: Path) -> None:
    with _held_lock:
        _held_lockdirs.discard(str(lockdir))


# Windows can answer PermissionError for a directory another process is
# removing at that instant; POSIX never does. A module constant so a test can
# stand in for the Windows runner.
_WINDOWS = os.name == "nt"


def _drop_key_dir(lockdir: Path | str) -> None:
    """Remove the lock's parent — the per-vault key folder `<root>/<key>` —
    if it is empty.

    `os.rmdir` refuses a folder with anything in it, so this never removes a
    key folder whose `lock` another holder has made since: it only removes
    one nobody holds. Until 2026-12-22 nothing removed these. Every vault
    path that ever took a lock left an empty folder for good, and a scratch
    vault (a test, a one-off check) is a new path each time, so one machine
    collected 188,000 of them. An acquirer that finds its key folder gone
    makes it again (see `_acquire`)."""
    try:
        os.rmdir(os.path.dirname(str(lockdir)))
    except OSError:
        pass  # not empty (held, or being taken), already gone, or not removable


def _make_key_dir(lockdir: Path, deadline: float) -> None:
    """Make the lock's parent, the per-vault key folder.

    On Windows a key folder that a releasing holder is removing at this
    instant (`_drop_key_dir`) can answer PermissionError — the same transient
    the lockdir's own mkdir shows there. It clears in milliseconds, so it is
    retried for up to a second (never past `deadline`); a PermissionError
    that outlives that is a real one and is re-raised. POSIX has no such
    transient, so there a PermissionError is raised at once, as before.

    FileExistsError here means one of two things. A file sits where the
    folder should be: raised at once. Or the folder was there for the mkdir
    and gone by the time `Path.mkdir` checked it was a folder: go round."""
    give_up = min(deadline, time.monotonic() + 1.0)
    backoff = 0.01
    while True:
        try:
            lockdir.parent.mkdir(parents=True, exist_ok=True)
            return
        except PermissionError:
            if not _WINDOWS or time.monotonic() >= give_up:
                raise
            time.sleep(min(backoff, max(0.0, give_up - time.monotonic())))
            backoff = min(backoff * 2, 0.2)
        except FileExistsError:
            # One stat, not exists() then is_dir(): the folder can vanish
            # between two looks.
            try:
                mode = os.stat(lockdir.parent).st_mode
            except FileNotFoundError:
                continue
            if stat.S_ISDIR(mode):
                return  # made again by another acquirer
            raise


def _cleanup_all(*_args: object) -> None:
    """Remove every lockdir this process still holds, and each one's key
    folder if that leaves it empty. Registered with `atexit` and chained from
    the SIGINT/SIGTERM handlers."""
    with _held_lock:
        dirs = list(_held_lockdirs)
        _held_lockdirs.clear()
    for d in dirs:
        try:
            os.rmdir(d)
        except OSError:
            pass  # already taken over, or gone — best-effort
        _drop_key_dir(d)


def _make_signal_handler(prev: object):
    def _handler(signum: int, frame: object) -> None:
        _cleanup_all()
        if callable(prev):
            # A real previous handler (e.g. SIGINT's default raises
            # KeyboardInterrupt) — chain to it so app semantics survive.
            prev(signum, frame)  # type: ignore[operator]
        elif prev == signal.SIG_DFL:
            # Restore the default action and re-raise so the process still
            # terminates as it would have without our handler.
            signal.signal(signum, signal.SIG_DFL)
            os.kill(os.getpid(), signum)
        # prev is SIG_IGN or None → swallow after cleanup.
    return _handler


def _install_cleanup_once() -> None:
    """Idempotently register `atexit` + (main-thread-only) SIGINT/SIGTERM
    cleanup. Signal handlers can only be installed from the main thread, so a
    first acquisition on a worker thread installs `atexit` only; a later
    main-thread acquisition still installs the signal handlers."""
    global _atexit_installed, _signals_installed
    with _held_lock:
        need_atexit = not _atexit_installed
        need_signals = (
            not _signals_installed
            and threading.current_thread() is threading.main_thread()
        )
        if need_atexit:
            _atexit_installed = True
        if need_signals:
            _signals_installed = True
    if need_atexit:
        atexit.register(_cleanup_all)
    if need_signals:
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                prev = signal.getsignal(sig)
                signal.signal(sig, _make_signal_handler(prev))
            except (ValueError, OSError, RuntimeError):
                pass  # unsupported on this platform / not installable


def _lock_age(lockdir: Path) -> float | None:
    """Seconds since the lockdir's heartbeat (its mtime), or None if it's gone."""
    try:
        st = os.stat(lockdir)
    except FileNotFoundError:
        return None
    return max(0.0, time.time() - st.st_mtime)


def _heartbeat(lockdir: Path, stop: threading.Event, stale: float) -> None:
    """Touch the lockdir mtime every `stale`/2 s until `stop` is set. Stops
    early (returns) if the lockdir vanishes — i.e. it was taken over."""
    interval = max(0.001, stale / 2.0)
    while not stop.wait(interval):
        try:
            os.utime(lockdir, None)
        except OSError:
            return


def _acquire(lockdir: Path | str, *, timeout: float, stale: float) -> None:
    """Acquire the lockdir via `mkdir` with bounded block-and-backoff. Takes
    over a stale lock (heartbeat older than `stale`). Raises `LockTimeout` if
    the lock is held-and-fresh past `timeout`."""
    _install_cleanup_once()
    lockdir = Path(lockdir)
    try:
        _take(lockdir, timeout=timeout, stale=stale)
    except BaseException:
        # The key folder may have been made here and the lock then not taken.
        # Dropping it is safe whoever holds the lock: `os.rmdir` only removes
        # an empty folder, so a live holder's (or a waiter's new) lock keeps it.
        _drop_key_dir(lockdir)
        raise


def _take(lockdir: Path, *, timeout: float, stale: float) -> None:
    """The acquire loop behind `_acquire`."""
    deadline = time.monotonic() + timeout
    _make_key_dir(lockdir, deadline)
    backoff = 0.01
    misses = 0
    while True:
        try:
            os.mkdir(lockdir)
        except (FileExistsError, PermissionError) as e:
            # Windows can raise PermissionError (WinError 5, "Access is
            # denied") instead of FileExistsError for the identical race --
            # two threads' os.mkdir calls landing close enough together
            # that the loser sees the directory mid-creation/deletion
            # rather than cleanly already-existing. Found by CI, not
            # reasoned about in advance: an 8-thread contention test
            # (ingest_sweep's own concurrency regression suite) reliably
            # triggered it on the Windows runner; the same race never
            # surfaces on POSIX, where mkdir's FileExistsError is the only
            # outcome.
            #
            # A genuine permission problem (the lock root itself isn't
            # writable) must still raise. Discriminating it by whether the
            # lockdir exists *right now* does not work: that check is
            # time-of-check-to-time-of-use, and the holder can release
            # between our failed mkdir and the check -- making `exists()`
            # False for what was pure contention, so the loser raised a
            # spurious PermissionError. That was this loop's own recurring
            # Windows failure, and the same hole a caller under contention
            # could hit in production. Note the FileExistsError path below
            # already treats "vanished in between" as retry-worthy (`age is
            # None`); this path now agrees with it.
            #
            # Instead, bound the ambiguity by the deadline we already have:
            # contention clears in milliseconds, an unwritable lock root
            # never does. Re-raise the original error once the deadline
            # passes, so a real permission problem still surfaces -- with
            # its own accurate message rather than a LockTimeout.
            if isinstance(e, PermissionError):
                if time.monotonic() >= deadline:
                    raise
                time.sleep(min(backoff, max(0.0, deadline - time.monotonic())))
                backoff = min(backoff * 2, 0.2)
                continue
            age = _lock_age(lockdir)
            if age is None:
                continue  # released between our mkdir-fail and the stat — retry now
            if age > stale:
                # Crashed holder (heartbeat went silent past `stale`): take over.
                # mkdir's atomicity below is the real guard if two waiters race here.
                try:
                    os.rmdir(lockdir)
                except OSError:
                    pass
                continue
            if time.monotonic() >= deadline:
                raise LockTimeout(
                    f"could not acquire vault lock at {lockdir} within {timeout}s "
                    f"(held; heartbeat age={age:.2f}s ≤ stale={stale}s)"
                )
            time.sleep(min(backoff, max(0.0, deadline - time.monotonic())))
            backoff = min(backoff * 2, 0.2)
            continue
        except OSError as e:
            # The key folder went away under us: a holder released between our
            # making that folder and this mkdir, and its release removed the
            # then-empty folder (`_drop_key_dir`). Usually ENOENT; macOS says
            # EINVAL when the folder is removed while the mkdir is running.
            # Make it again and go round. The first miss is always retried, so
            # a zero timeout still gets its attempt. Past the deadline this is
            # contention like any other, so it ends in LockTimeout: a lock root
            # that can't be made raises its own error from `_make_key_dir`.
            if e.errno not in (errno.ENOENT, errno.EINVAL):
                raise
            misses += 1
            if misses > 1:
                if time.monotonic() >= deadline:
                    raise LockTimeout(
                        f"could not acquire vault lock at {lockdir} within {timeout}s "
                        f"(its folder kept being removed by releasing holders)"
                    ) from e
                time.sleep(min(backoff, max(0.0, deadline - time.monotonic())))
                backoff = min(backoff * 2, 0.2)
            _make_key_dir(lockdir, deadline)
            continue
        else:
            _mark_held(lockdir)
            try:
                os.utime(lockdir, None)  # initial heartbeat = now
            except OSError:
                pass
            return


def _release(lockdir: Path) -> None:
    _unmark_held(lockdir)
    try:
        os.rmdir(lockdir)
    except OSError:
        pass  # taken over (we were stale) or already gone — best-effort
    _drop_key_dir(lockdir)


class vault_mutex:  # noqa: N801 — used as a callable context manager, reads as a verb
    """Context manager for the one global per-vault advisory mutex.

    Usage::

        with vault_mutex(vault_path):
            # all shared-vault writes here are serialized against other
            # holders of the same vault's lock
            atomic_write(target, new_content)

    The lockdir is local (never in the synced vault). A daemon thread heartbeats
    the lockdir mtime every `stale`/2 s while held; `__exit__` stops it and
    removes the lockdir. `timeout`≈`stale`=10s by default (DC-6): short/rare
    writes make brief blocking fine, bounding prevents a wedged holder from
    deadlocking the fleet, and stale-takeover recovers crashed writers.

    `lock_root` overrides the lock base (tests inject a temp dir so the real
    `~/.cache` is never touched). Yields the resolved lockdir Path.
    """

    def __init__(
        self,
        vault_path: Path | str,
        *,
        timeout: float = 10.0,
        stale: float = 10.0,
        lock_root: Path | str | None = None,
    ) -> None:
        self.vault_path = vault_path
        self.timeout = timeout
        self.stale = stale
        self.lockdir = _lockdir_for(vault_path, lock_root)
        self._stop: threading.Event | None = None
        self._hb: threading.Thread | None = None

    def __enter__(self) -> Path:
        _acquire(self.lockdir, timeout=self.timeout, stale=self.stale)
        self._stop = threading.Event()
        self._hb = threading.Thread(
            target=_heartbeat,
            args=(self.lockdir, self._stop, self.stale),
            daemon=True,
        )
        self._hb.start()
        return self.lockdir

    def __exit__(self, *_exc: object) -> bool:
        if self._stop is not None:
            self._stop.set()
        if self._hb is not None:
            self._hb.join(timeout=max(1.0, self.stale))
        _release(self.lockdir)
        return False
