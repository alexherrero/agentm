#!/usr/bin/env python3
"""crickets_plugins.py — find an installed crickets plugin, the way its host loads it.

    crickets_plugins.py dir PLUGIN          print the plugin's folder
    crickets_plugins.py find PLUGIN REL     print REL inside it, when it is a file

agentm runs a few crickets files (the tokens analyzer, the github-projects
board sync, the obsidian-vault storage backend, the wiki watch cycle, ...).
It finds them where a host installed them, never in a clone of crickets
(crickets task 107). In order, first hit wins:

  1. Claude Code. The `crickets` marketplace in
     ${CLAUDE_CONFIG_DIR:-~/.claude}/plugins/known_marketplaces.json says where
     its plugins come from:
       - a folder source: the plugin's folder inside it, as the folder's own
         .claude-plugin/marketplace.json names it (a relative `source`, under the
         catalog's `metadata.pluginRoot` when it gives a bare name). Claude Code
         loads a folder marketplace from there, so its record in
         installed_plugins.json can be an old copy and is not read. A plugin the
         folder's catalog does not place in the folder (no entry, or an object
         source such as GitHub) falls to the record below.
       - any other source (GitHub, git): the installPath Claude Code recorded
         for <plugin>@crickets in installed_plugins.json.
  2. Antigravity: ~/.gemini/config/plugins/<plugin>, agy's copy.

Nothing else: no listing of a plugin cache, so a stale cached version is never
picked up, and no clone. When neither host has the plugin, `missing()` gives
the message callers print, naming the plugin and the fix.

Standard library only. Callers load this file by path from agentm's scripts/.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Optional

MARKETPLACE = "crickets"


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _obj(value) -> dict:
    return value if isinstance(value, dict) else {}


def claude_plugins_dir() -> Path:
    env = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    return (Path(env).expanduser() if env else Path.home() / ".claude") / "plugins"


def agy_plugins_dir() -> Path:
    return Path.home() / ".gemini" / "config" / "plugins"


def _folder_source(root: Path, plugin: str) -> "tuple[bool, Optional[Path]]":
    """(placed, folder): whether the folder marketplace at `root` places
    `plugin` in a folder of its own, and that folder when it exists."""
    catalog = _json(root / ".claude-plugin" / "marketplace.json")
    plugin_root = _obj(catalog.get("metadata")).get("pluginRoot")
    entries = catalog.get("plugins")
    for entry in entries if isinstance(entries, list) else []:
        entry = _obj(entry)
        rel = entry.get("source")
        if entry.get("name") != plugin or not isinstance(rel, str) or not rel:
            continue
        if not rel.startswith(("./", "../", "/")) and isinstance(plugin_root, str) and plugin_root:
            rel = f"{plugin_root.rstrip('/')}/{rel}"
        found = (root / rel).resolve()
        return True, (found if found.is_dir() else None)
    return False, None


def claude_dir(plugin: str) -> Optional[Path]:
    """The folder Claude Code loads `plugin` from, or None."""
    plugins = claude_plugins_dir()
    source = _obj(_obj(_json(plugins / "known_marketplaces.json").get(MARKETPLACE)).get("source"))
    if source.get("source") == "directory" and isinstance(source.get("path"), str):
        placed, found = _folder_source(Path(source["path"]).expanduser(), plugin)
        if placed:
            return found
    entries = _obj(_json(plugins / "installed_plugins.json").get("plugins")).get(f"{plugin}@{MARKETPLACE}")
    for entry in entries if isinstance(entries, list) else []:
        path = _obj(entry).get("installPath")
        if isinstance(path, str) and path and Path(path).is_dir():
            return Path(path)
    return None


def agy_dir(plugin: str) -> Optional[Path]:
    """agy's copy of `plugin`, or None."""
    d = agy_plugins_dir() / plugin
    return d if (d / "plugin.json").is_file() else None


def plugin_dirs(plugin: str) -> "list[Path]":
    """Each host's folder for `plugin`, Claude Code first."""
    return [d for d in (claude_dir(plugin), agy_dir(plugin)) if d is not None]


def find(plugin: str, rel: str) -> Optional[Path]:
    """<plugin folder>/<rel> from the first host whose copy has it, or None."""
    for d in plugin_dirs(plugin):
        candidate = d / rel
        if candidate.is_file():
            return candidate
    return None


def missing(plugin: str, rel: str) -> str:
    """The message for a plugin (or one of its files) no host has."""
    where = ", ".join(str(d) for d in plugin_dirs(plugin))
    if where:
        return (f"the installed crickets plugin {plugin} has no {rel} (looked in {where}); "
                f"update it: crickets-update, or claude plugin update {plugin}@crickets")
    return (f"the crickets plugin {plugin} is not installed for Claude Code or Antigravity; "
            f"install it: crickets-update, or claude plugin install {plugin}@crickets")


def main(argv: "list[str]") -> int:
    if len(argv) == 2 and argv[0] == "dir":
        dirs = plugin_dirs(argv[1])
        if dirs:
            print(dirs[0])
            return 0
        print(missing(argv[1], "."), file=sys.stderr)
        return 1
    if len(argv) == 3 and argv[0] == "find":
        found = find(argv[1], argv[2])
        if found:
            print(found)
            return 0
        print(missing(argv[1], argv[2]), file=sys.stderr)
        return 1
    print("usage: crickets_plugins.py dir PLUGIN | find PLUGIN REL", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
