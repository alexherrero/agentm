#!/usr/bin/env python3
"""check-no-clone-path — no file agentm ships names a development clone.

Since task 211 everything runs from installed releases: agentm from
`$AGENTM_HOME` or `~/.local/share/agentm/current`, crickets from the path the
host installed each plugin at. The clones are only for development, so a
shipped file that names one is a fallback waiting to pick up a working copy, or
to break when the clone is renamed. crickets carries the same gate under the
same name, with the same patterns and marker.

What counts as a hit, on any line, comments included:

  - the conventional clones: `Antigravity/agentm`, `Antigravity/crickets`, and
    the joined forms (`"Antigravity", "agentm"`, `"Antigravity" / "crickets"`);
  - `crickets-live`, the old clone-backed plugin folder;
  - the installer's retired clone records, `source_clones` and
    `installer_source`;
  - a sibling-clone lookup: `../agentm`, `../crickets`, or
    `.parent / "agentm"` / `.parent / "crickets"`.

Scanned: every tracked file the release package carries (`build_release.py`
decides, so the two never disagree), the installers (`install.sh`,
`install.ps1`, `lib/install/`), and the daemon's Go source outside its tests.
Tests, `wiki/`, `CHANGELOG.md` and the developer scripts the package leaves out
are development material and are not scanned.

What is allowed: a line carrying the marker `clone-path-ok:` with the reason,
for a file that works on a clone as its subject (a job whose input is a
checkout) or a refusal that has to name what it refuses.

  --inventory   print every hit, allowed ones marked. Exit 0.
  --root DIR    scan DIR instead of this repo (the test plants a path there).
  (default)     print the unallowed hits and exit 1 on any; 0 when clean.

Exit: 0 clean · 1 violations · 2 setup error.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

MARKER = "clone-path-ok:"
PATTERN = re.compile(
    r"Antigravity[/\\\"', ]+(?:agentm|crickets)\b"
    r"|[\"']Antigravity[\"']\s*[,/]\s*[\"'](?:agentm|crickets)[\"']"
    r"|crickets-live"
    r"|source_clones|installer_source"
    r"|\.\.[/\\](?:agentm|crickets)\b"
    r"|\.parent\s*/\s*[\"'](?:agentm|crickets)[\"']")
_SCOPE_DIRS = ("lib/install/", "daemon/")
_SCOPE_FILES = frozenset({"install.sh", "install.ps1"})
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_release import packaged  # noqa: E402  (the package's own include list)


def _in_scope(rel: str) -> bool:
    if rel.endswith("_test.go") or "/testdata/" in rel:
        return False
    if rel.startswith("daemon/") and not rel.endswith(".go"):
        return False
    return rel in _SCOPE_FILES or rel.startswith(_SCOPE_DIRS) or packaged(rel)


def _tracked(root: Path) -> "list[str] | None":
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-files", "-z"],
                           capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return sorted(p for p in r.stdout.decode("utf-8", "replace").split("\0") if p)


def _walked(root: Path) -> "list[str]":
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*")
                  if p.is_file() and ".git" not in p.relative_to(root).parts)


def scan(root: Path) -> "list[tuple[str, int, str, bool]]":
    """(path, line number, line, allowed) for every hit under `root`."""
    files = _tracked(root)
    if files is None:
        files = _walked(root)
    hits = []
    for rel in files:
        if not _in_scope(rel):
            continue
        try:
            text = (root / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if PATTERN.search(line):
                hits.append((rel, n, line.strip(), MARKER in line))
    return hits


def main(argv: "list[str] | None" = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--inventory", action="store_true")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = ap.parse_args(argv)
    if not args.root.is_dir():
        print(f"check-no-clone-path: {args.root} is not a directory", file=sys.stderr)
        return 2
    hits = scan(args.root)
    bad = [h for h in hits if not h[3]]
    for rel, n, line, allowed in (hits if args.inventory else bad):
        print(f"{rel}:{n}: {'(allowed) ' if allowed else ''}{line[:160]}")
    if args.inventory:
        print(f"check-no-clone-path: {len(hits)} hits, {len(bad)} not allowed")
        return 0
    if bad:
        print(f"check-no-clone-path: {len(bad)} line(s) name a development clone; "
              "find agentm through locate_agentm and crickets through the installed "
              f"plugin, or mark a line whose subject is a clone with `{MARKER} <reason>`",
              file=sys.stderr)
        return 1
    print("check-no-clone-path: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
