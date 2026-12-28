#!/usr/bin/env python3
"""build_claude_plugin.py — agentm's Claude Code surface as one plugin.

Writes a directory marketplace named `agentm` holding one plugin, `agentm`:

    <out>/.claude-plugin/marketplace.json
    <out>/agentm/.claude-plugin/plugin.json
    <out>/agentm/hooks/hooks.json        from each hook's settings fragment
    <out>/agentm/hooks/<name>/, hooks/lib/
    <out>/agentm/skills/<name>/SKILL.md

The release package carries it as `claude/`, and an installed machine adds
`~/.local/share/agentm/current/claude` as the marketplace, so pointing `current`
at another release moves hooks, skills and engine together.

The plugin holds no engine code. Every hook's fragment says `agentmd hook <name>`,
which runs the release's own binary (AGENTMD below), and one that says anything else
is an error; the skills find the engine with hooks/lib/locate-agentm.sh.
`<out>/agentm` has the layout of an install prefix
(hooks/, skills/), which is what emit_agy_hooks.py reads to build the
Antigravity plugin.

Usage:
    build_claude_plugin.py --version X --out DIR

Exit: 0 written; 1 a source is unusable; 2 argument error. Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import re
import shlex
import shutil
import sys
from pathlib import Path
from typing import Optional

REPO = Path(__file__).resolve().parent.parent
NAME = "agentm"
DESCRIPTION = "agentm: memory recall and capture hooks, and the memory, console and doctor skills."
OWNER = {"name": "alexherrero", "url": "https://github.com/alexherrero/agentm"}
# Directories whose children are skills (a directory with a SKILL.md).
SKILL_ROOTS = ("harness/skills", "adapters/claude-code/skills")
# What a fragment's `agentmd` becomes in a release: the binary of the tree the
# engine is found in, by the same one lookup (hosts run a hook with a shell). As
# with hooks/lib/locate-agentm.sh, no agentm is a quiet skip, and a wrong
# AGENTM_HOME is an error the host shows, never a fall-back to `current`.
AGENTMD = (
    'agentmd="${AGENTM_HOME:-$HOME/.local/share/agentm/current}/bin/agentmd"; '
    '[ -x "$agentmd" ] || { [ -n "$AGENTM_HOME" ] || exit 0; '
    'echo "agentm: AGENTM_HOME is set to $AGENTM_HOME, which has no bin/agentmd" >&2; exit 1; }; '
    '"$agentmd"')


# The one part that runs inside Claude Code: it passes the event watcher's messages to
# open sessions. Only the plugin can carry it, so a clone's install doesn't have it.
WAKE = "harness/watch/wake.ts"


class BuildError(Exception):
    """A source the plugin is built from is missing or malformed."""


def hook_dirs(repo: Path) -> list[Path]:
    return sorted(p for p in (repo / "harness" / "hooks").iterdir() if p.is_dir() and p.name != "lib")


def command(d: Path, said: str, agentmd: str = AGENTMD) -> str:
    if not re.fullmatch(r"agentmd hook [a-z-]+", said):
        raise BuildError(f"{d.name}: runs {said!r}, not `agentmd hook <name>`")
    return agentmd + said[len("agentmd"):]


def hooks_json(repo: Path, agentmd: str = AGENTMD) -> dict:
    """Every settings fragment's entries, each event's in hook-name order, with
    the command naming the release's binary."""
    events: dict[str, list] = {}
    for d in hook_dirs(repo):
        fragment = d / "settings-fragment-bash.json"
        if not fragment.is_file():
            raise BuildError(f"{d.name}: needs settings-fragment-bash.json")
        try:
            entries = json.loads(fragment.read_text(encoding="utf-8"))["hooks"]
        except (ValueError, KeyError) as e:
            raise BuildError(f"{d.name}: settings-fragment-bash.json: {e!r}")
        for event, groups in entries.items():
            for group in groups:
                hooks = [dict(h, command=command(d, h["command"], agentmd)) for h in group["hooks"]]
                events.setdefault(event, []).append(dict(group, hooks=hooks))
    return {"hooks": events}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _copy_tree(repo: Path, src: Path, dest: Path, only: Optional[frozenset], skip: tuple = ()) -> None:
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src)
        if not p.is_file() or p.name in (".DS_Store",) or p.suffix == ".pyc" or {*skip} & {*rel.parts}:
            continue
        if only is None or p.relative_to(repo).as_posix() in only:
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest / rel)


def build(repo: Path, out: Path, version: str, only: Optional[frozenset] = None, agentmd: str = AGENTMD) -> None:
    """`only` names the repository files that may go in (a release's list);
    without it, whatever is in the source directories does."""
    plugin = out / NAME
    if plugin.exists():
        shutil.rmtree(plugin)
    _write_json(out / ".claude-plugin" / "marketplace.json", {
        "name": NAME, "owner": OWNER, "metadata": {"description": DESCRIPTION},
        "plugins": [{"name": NAME, "source": f"./{NAME}", "description": DESCRIPTION, "version": version}],
    })
    _write_json(plugin / ".claude-plugin" / "plugin.json", {
        "name": NAME, "version": version, "description": DESCRIPTION, "author": OWNER,
    })
    hooks = repo / "harness" / "hooks"
    _copy_tree(repo, hooks, plugin / "hooks", only)
    if only is not None and WAKE not in only:
        raise BuildError(f"{WAKE} isn't on the release's list")
    shutil.copy2(repo / WAKE, plugin / "hooks" / Path(WAKE).name)
    _write_json(plugin / "hooks" / "hooks.json", dict(hooks_json(repo, agentmd), modules=[f"./{Path(WAKE).name}"]))
    for root in SKILL_ROOTS:
        for src in sorted((repo / root).iterdir()):
            if (src / "SKILL.md").is_file():
                _copy_tree(repo, src, plugin / "skills" / src.name, only, skip=("scripts",))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--agentmd", metavar="PATH", help="the binary the hooks run, for a dev session: "
                    "a working copy has none at bin/agentmd (default: the release's own)")
    args = ap.parse_args(argv)
    try:
        build(REPO, Path(args.out), args.version, agentmd=shlex.quote(args.agentmd) if args.agentmd else AGENTMD)
    except (BuildError, OSError) as e:
        print(f"build_claude_plugin: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
