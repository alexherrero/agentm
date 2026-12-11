#!/usr/bin/env python3
"""recall_session.py — which notes a session has already been sent by recall.

A recall hook fires on every prompt, and the notes that match one prompt often
match the next (a third of recall's injected bytes repeated an earlier injection
in the same session). A note already in the conversation is context the model
has; sending it again is cost with nothing in return. This keeps one small
record per session — the paths recall has sent — in the engine's state
directory, so the next prompt can leave them out.

The record is the session's, and it describes the conversation: when the
conversation's context is discarded (a compaction, a `/clear`, a new start) what
the notes said is gone, so the SessionStart hook resets it.

Every function fails open. A session id of `None` or an unwritable state
directory means "nothing recorded", which is recall exactly as it was.
Stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path

# A foreign loader file-path-loads this module with none of this directory on
# sys.path (see dream.py); bootstrap it before the sibling import.
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import engine_state  # noqa: E402

# SessionStart's `source` values that mean the model's context starts fresh.
# `resume` keeps the conversation, so it keeps the record.
RESET_SOURCES = frozenset({"startup", "clear", "compact"})

# A record untouched this long belongs to a session that is not coming back.
_STALE_SECONDS = 14 * 24 * 3600
_MAX_PATHS = 500


def _dir() -> Path:
    return engine_state.engine_state_dir() / "recall-sessions"


def _file(session_id: str) -> Path:
    key = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:24]
    return _dir() / f"{key}.json"


def seen(session_id: str | None) -> set[str]:
    """The paths recall has sent this session; empty when unknown."""
    if not session_id:
        return set()
    try:
        data = json.loads(_file(session_id).read_text(encoding="utf-8"))
        paths = data.get("paths")
        return {p for p in paths if isinstance(p, str)} if isinstance(paths, list) else set()
    except (OSError, ValueError, AttributeError):
        return set()


def remember(session_id: str | None, paths) -> None:
    """Add `paths` to the session's record."""
    if not session_id:
        return
    new = [p for p in paths if isinstance(p, str)]
    if not new:
        return
    try:
        have = sorted(seen(session_id))
        merged = (have + [p for p in new if p not in have])[-_MAX_PATHS:]
        f = _file(session_id)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"paths": merged}), encoding="utf-8")
        os.replace(tmp, f)
        _prune()
    except OSError:
        pass


def reset(session_id: str | None) -> None:
    """Forget what the session has been sent."""
    if not session_id:
        return
    try:
        _file(session_id).unlink()
    except OSError:
        pass


def _prune() -> None:
    cutoff = time.time() - _STALE_SECONDS
    try:
        for f in _dir().glob("*.json"):
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
            except OSError:
                continue
    except OSError:
        pass
