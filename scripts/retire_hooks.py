#!/usr/bin/env python3
"""retire_hooks.py — take a retired hook out of an install prefix.

    retire_hooks.py <prefix>

install.sh and install.ps1 copy every folder under harness/hooks into
<prefix>/hooks and register each one they find there. A hook that left the
repo is no longer copied, but the copy an earlier run left behind would still
be found and registered again, and its settings.json entry would keep firing.
This takes both out, for the hooks named in RETIRED_HOOKS:

  - <prefix>/hooks/<name>, when it is agentm's: a link into a harness/hooks
    tree, or a folder whose hook.md carries `name: <name>`. A folder of the
    operator's with the same name stays.
  - every <prefix>/settings.json hook entry whose command runs
    hooks/<name>.sh, hooks/<name>.ps1 or hooks/<name>/<name>.{sh,ps1}.

agentm-update does the same for a package install (its own copy of the list,
since it is one standard-library file). Standard library only; never fails an
install: a problem is printed and the exit is still 0.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path

# memory-reflect-idle: its last job, clearing session markers nothing has
# written since task 199, ended with the hook (2026-12-12).
RETIRED_HOOKS = ("memory-reflect-idle",)


def runs_retired(command: object, names=RETIRED_HOOKS) -> bool:
    return isinstance(command, str) and any(
        re.search(rf"hooks[\\/](?:{re.escape(n)}[\\/])?{re.escape(n)}\.(?:sh|ps1)\b", command)
        for n in names)


def without_retired(settings: dict, names=RETIRED_HOOKS) -> tuple:
    """settings without the retired hooks' entries, and how many went."""
    gone = 0
    events = {}
    for event, groups in (settings.get("hooks") or {}).items():
        kept = []
        for g in groups if isinstance(groups, list) else [groups]:
            hooks = g.get("hooks") if isinstance(g, dict) else None
            if not isinstance(hooks, list):
                kept.append(g)
                continue
            left = [h for h in hooks
                    if not runs_retired(h.get("command") if isinstance(h, dict) else None, names)]
            gone += len(hooks) - len(left)
            if left or not hooks:
                kept.append(dict(g, hooks=left))
        if kept:
            events[event] = kept
    if not gone:
        return settings, 0
    out = dict(settings)
    if events:
        out["hooks"] = events
    else:
        out.pop("hooks", None)
    return out, gone


def ours(path: Path, name: str) -> bool:
    if path.is_symlink():
        return re.search(r"[\\/]harness[\\/]hooks[\\/]", os.readlink(path)) is not None
    try:
        return f"name: {name}" in (path / "hook.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False


def retire(prefix: Path) -> list:
    """Remove the retired hooks from prefix; what was done, one line each."""
    done = []
    for name in RETIRED_HOOKS:
        p = prefix / "hooks" / name
        if os.path.lexists(p) and ours(p, name):
            if p.is_symlink() or p.is_file():
                p.unlink()
            else:
                shutil.rmtree(p)
            done.append(f"removed the retired hook {name}")
    settings = prefix / "settings.json"
    if settings.is_file():
        data = json.loads(settings.read_text(encoding="utf-8"))
        new, gone = without_retired(data)
        if gone:
            # A settings.json that is a link (a dotfiles repo's) keeps being one.
            Path(os.path.realpath(settings)).write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8")
            done.append(f"took {gone} retired hook entries out of settings.json")
    return done


def main(argv: list) -> int:
    if len(argv) != 2:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    try:
        for line in retire(Path(argv[1])):
            print(f"    hooks: {line}")
    except (OSError, ValueError, AttributeError) as e:
        print(f"    WARN: retired hooks were not cleared: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
