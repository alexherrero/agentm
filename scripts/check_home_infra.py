#!/usr/bin/env python3
"""check_home_infra.py — home-infrastructure names in shipped files.

The second half of check-no-pii.sh, which runs it. The first half looks for
data shapes (emails, personal paths, keys, phone numbers); this half looks for
names of home infrastructure — a NAS, a homelab, a self-hosted git server, a
VPN mesh, a private dotfiles repository — in what the repo ships. Such names
describe one person's house, and a stranger who installs the project has no
use for them.

The names live in a term file beside the script (`home-infra-terms.json`), so
another repo copies the script unchanged and keeps its own list. The term file
also says what "shipped" means for its repo:

- `shipped`: path globs (fnmatch, `*` crosses folders) that always count;
- `not_shipped`: globs taken back out of `shipped`;
- `release_package`: a script with a `packaged(path) -> bool` function, whose
  answer also counts (agentm's `build_release.py`);
- `skip`: paths that ship but are allowed a match, each with its reason.

Exit 0 clean, 1 on findings (`file:line: home-infra match: <name>: <text>` on
stderr), 2 when the term file will not read or holds a bad pattern. A repo
with no term file has nothing to check and exits 0.

Usage: check_home_infra.py [--all | --staged | --diff <range> | --files F...]
"""
from __future__ import annotations

import argparse
import fnmatch
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TERM_FILE = "home-infra-terms.json"


class TermFileError(Exception):
    pass


def load_terms(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TermFileError(f"{path}: {exc}") from exc
    terms = []
    for t in data.get("terms") or []:
        try:
            terms.append((t["name"], re.compile(t["pattern"])))
        except (KeyError, TypeError, re.error) as exc:
            raise TermFileError(f"{path}: bad term {t!r}: {exc}") from exc
    if not terms:
        raise TermFileError(f"{path}: no terms")
    return {
        "terms": terms,
        "shipped": list(data.get("shipped") or []),
        "not_shipped": list(data.get("not_shipped") or []),
        "release_package": data.get("release_package"),
        "skip": [s["path"] for s in data.get("skip") or []],
    }


def _packaged(repo: Path, script: str | None):
    if not script:
        return lambda p: False
    spec = importlib.util.spec_from_file_location("_release_package", repo / script)
    if spec is None or spec.loader is None:
        raise TermFileError(f"release_package {script} will not load")
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
        return mod.packaged
    except Exception as exc:
        raise TermFileError(f"release_package {script}: {exc}") from exc


def shipped_test(repo: Path, cfg: dict):
    packaged = _packaged(repo, cfg["release_package"])

    def shipped(path: str) -> bool:
        if any(fnmatch.fnmatchcase(path, g) for g in cfg["skip"]):
            return False
        if any(fnmatch.fnmatchcase(path, g) for g in cfg["not_shipped"]):
            return False
        return any(fnmatch.fnmatchcase(path, g) for g in cfg["shipped"]) or bool(packaged(path))
    return shipped


def scan(repo: Path, files: list[str], cfg: dict) -> list[str]:
    shipped = shipped_test(repo, cfg)
    findings = []
    for rel in files:
        rel = rel.replace("\\", "/")
        if not shipped(rel):
            continue
        try:
            text = (repo / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for name, rx in cfg["terms"]:
                m = rx.search(line)
                if m:
                    findings.append(f"{rel}:{n}: home-infra match: {name}: {m.group(0)}")
    return findings


def git_files(repo: Path, mode: str, rng: str | None) -> list[str]:
    argv = {"all": ["ls-files"],
            "staged": ["diff", "--cached", "--name-only", "--diff-filter=ACMR"],
            "diff": ["diff", "--name-only", "--diff-filter=ACMR", rng or ""]}[mode]
    r = subprocess.run(["git", "-C", str(repo), *argv], capture_output=True, text=True)
    return r.stdout.split("\n") if r.returncode == 0 else []


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--all", action="store_true")
    g.add_argument("--staged", action="store_true")
    g.add_argument("--diff", metavar="RANGE")
    g.add_argument("--files", nargs="+")
    ap.add_argument("--repo", type=Path, default=HERE.parent)
    ap.add_argument("--terms", type=Path, default=None, help=f"default: {TERM_FILE} beside this script")
    a = ap.parse_args(argv)
    repo = a.repo.resolve()
    term_path = a.terms or HERE / TERM_FILE
    if not term_path.is_file():
        print("check-home-infra: no term file; nothing to check")
        return 0
    try:
        cfg = load_terms(term_path)
        if a.files:
            files = a.files
        else:
            files = git_files(repo, "staged" if a.staged else "diff" if a.diff else "all", a.diff)
        findings = scan(repo, [f for f in files if f], cfg)
    except TermFileError as exc:
        print(f"check-home-infra: {exc}", file=sys.stderr)
        return 2
    for f in findings:
        print(f, file=sys.stderr)
    if findings:
        print(f"check-home-infra: {len(findings)} finding(s) in shipped files", file=sys.stderr)
        return 1
    print("check-home-infra: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
