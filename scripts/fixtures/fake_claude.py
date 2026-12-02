#!/usr/bin/env python3
"""A stand-in for `claude plugin`, for test_dev_session.py on machines without
Claude Code (CI). It keeps the same two files the real CLI does for the
commands dev_session.py runs: the folder's .claude/settings.local.json and
$HOME/.claude/plugins/installed_plugins.json. The suite's sandbox case runs the
real CLI wherever it is installed, so the two are held to the same behaviour.

FAKE_CLAUDE_FAIL=<subcommand> makes that subcommand fail.
"""
import json
import os
import sys
from pathlib import Path

HOME = Path(os.environ["HOME"])
INSTALLED = HOME / ".claude" / "plugins" / "installed_plugins.json"
LOCAL = Path.cwd() / ".claude" / "settings.local.json"
USER = HOME / ".claude" / "settings.json"


def load(p: Path, default):
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else default


def save(p: Path, d) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, indent=2), encoding="utf-8")


def mcp(argv):
    """`mcp add --scope local --transport http NAME URL` / `mcp remove --scope local NAME`,
    kept where the real CLI keeps local scope: ~/.claude.json, under the folder."""
    state_path = HOME / ".claude.json"
    st = load(state_path, {})
    servers = st.setdefault("projects", {}).setdefault(str(Path.cwd()), {}).setdefault("mcpServers", {})
    args = [a for a in argv if a not in ("--scope", "local", "--transport", "http")]
    if args[0] == "add":
        servers[args[1]] = {"type": "http", "url": args[2]}
    elif args[0] == "remove":
        if args[1] not in servers:
            print(f"no local server {args[1]}", file=sys.stderr)
            return 1
        del servers[args[1]]
    save(state_path, st)
    return 0


def main(argv):
    if argv[0] == "mcp":
        return mcp(argv[1:])
    assert argv[0] == "plugin", argv
    args = [a for a in argv[1:] if a not in ("--json", "--scope", "local")]
    cmd = args[0] if args[0] != "marketplace" else "marketplace " + args[1]
    if os.environ.get("FAKE_CLAUDE_FAIL") == cmd.split()[-1]:
        print(f"fake failure of {cmd}", file=sys.stderr)
        return 1
    local = load(LOCAL, {})
    inst = load(INSTALLED, {"version": 2, "plugins": {}})
    if cmd == "list":
        user_on = load(USER, {}).get("enabledPlugins", {})
        out = []
        for pid, entries in sorted(inst["plugins"].items()):
            for e in entries:
                here = e["scope"] == "user" or e.get("projectPath") == str(Path.cwd())
                on = local.get("enabledPlugins", {}).get(pid, user_on.get(pid, e["scope"] == "user"))
                out.append({"id": pid, "scope": e["scope"], "enabled": bool(here and on)})
        print(json.dumps(out))
        return 0
    if cmd == "marketplace add":
        path = Path(args[2])
        name = json.loads((path / ".claude-plugin" / "marketplace.json").read_text())["name"]
        local.setdefault("extraKnownMarketplaces", {})[name] = {"source": {"source": "directory", "path": str(path)}}
        save(LOCAL, local)
        return 0
    if cmd == "marketplace update":
        return 0
    if cmd == "marketplace remove":
        local.get("extraKnownMarketplaces", {}).pop(args[2], None)
        save(LOCAL, local)
        return 0
    pid = args[1]
    if cmd == "install":
        inst["plugins"].setdefault(pid, []).append({"scope": "local", "projectPath": str(Path.cwd())})
        local.setdefault("enabledPlugins", {})[pid] = True
    elif cmd == "uninstall":
        inst["plugins"][pid] = [e for e in inst["plugins"].get(pid, [])
                                if not (e["scope"] == "local" and e.get("projectPath") == str(Path.cwd()))]
        if not inst["plugins"][pid]:
            del inst["plugins"][pid]
        local.get("enabledPlugins", {}).pop(pid, None)
    elif cmd == "disable":
        local.setdefault("enabledPlugins", {})[pid] = False
    else:
        print(f"fake claude: no {cmd}", file=sys.stderr)
        return 2
    save(INSTALLED, inst)
    save(LOCAL, local)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
