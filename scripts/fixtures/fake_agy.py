#!/usr/bin/env python3
"""A stand-in for `agy plugin install DIR` and `agy mcp add NAME URL`, for
test_dev_session.py where Antigravity is not installed. Like the real CLI it
writes under $HOME/.gemini/config. Anything else exits 2."""
import json
import os
import shutil
import sys
from pathlib import Path

config = Path(os.environ["HOME"]) / ".gemini" / "config"
args = sys.argv[1:]
if args[:2] == ["plugin", "install"]:
    src = Path(args[2])
    manifest = src / "plugin.json"
    name = json.loads(manifest.read_text())["name"] if manifest.is_file() else src.name
    dest = config / "plugins" / name
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)
    sys.exit(0)
if args[:2] == ["mcp", "add"]:
    p = config / "mcp_config.json"
    d = json.loads(p.read_text()) if p.is_file() else {"mcpServers": {}}
    d["mcpServers"][args[2]] = {"serverUrl": args[3]}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d))
    sys.exit(0)
print(f"fake agy: no {' '.join(args)}", file=sys.stderr)
sys.exit(2)
