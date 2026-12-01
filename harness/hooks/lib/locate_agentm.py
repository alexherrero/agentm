#!/usr/bin/env python3
"""Find the agentm tree that runtime code should use: the Python twin of
locate-agentm.sh, which states the rule and its reasons. Held to the same cases
by scripts/test_locate_agentm.py. Stdlib only; Python 3.8+.

    python3 locate_agentm.py      prints the path; exits 0, 1 or 2 as the sh twin
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Mapping, Optional


class AgentmHomeError(RuntimeError):
    """AGENTM_HOME is set and does not name an agentm tree."""


def _is_tree(root: Path) -> bool:
    return (root / "scripts" / "harness_memory.py").is_file()


def _home(env: Mapping[str, str]) -> Path:
    return Path(env["HOME"]) if env.get("HOME") else Path.home()


def _recorded_clone(env: Mapping[str, str]) -> Optional[Path]:
    """Until task 211: the clone the installer recorded."""
    prefix = env.get("AGENTM_INSTALL_PREFIX")
    cfg = (Path(prefix) if prefix else _home(env) / ".claude") / ".agentm-config.json"
    try:
        d = json.loads(cfg.read_text(encoding="utf-8"))
        roots = [(d.get("source_clones") or {}).get("agentm"),
                 os.path.dirname(d.get("installer_source") or "")]
    except (OSError, ValueError, AttributeError, TypeError):
        return None
    for r in roots:
        root = os.path.expanduser(r.strip()) if isinstance(r, str) else ""
        if root and _is_tree(Path(root)):
            return Path(root)
    return None


def locate(env: Optional[Mapping[str, str]] = None) -> Optional[Path]:
    """The agentm tree, or None when there is none. Raises AgentmHomeError when
    AGENTM_HOME is set and wrong."""
    env = os.environ if env is None else env
    override = env.get("AGENTM_HOME")
    if override:
        if _is_tree(Path(override)):
            return Path(override)
        raise AgentmHomeError(
            f"agentm: AGENTM_HOME is set to {override}, which is not an agentm tree; "
            "unset it or point it at one")
    current = _home(env) / ".local" / "share" / "agentm" / "current"
    if _is_tree(current):
        return current
    return _recorded_clone(env)


def main() -> int:
    try:
        root = locate()
    except AgentmHomeError as e:
        print(e, file=sys.stderr)
        return 2
    if root is None:
        return 1
    print(root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
