#!/usr/bin/env python3
"""Find the agentm tree that runtime code should use: the Python twin of
locate-agentm.sh, which states the rule and its reasons. Held to the same cases
by scripts/test_locate_agentm.py. Stdlib only; Python 3.8+.

    python3 locate_agentm.py      prints the path; exits 0, 1 or 2 as the sh twin
"""
from __future__ import annotations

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
    return current if _is_tree(current) else None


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
