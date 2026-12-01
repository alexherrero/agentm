#!/usr/bin/env python3
"""promote_release.py — put a candidate's exact files on its release.

    promote_release.py --candidate vX.Y.Z-rc.N --release vX.Y.Z

Downloads the candidate's files, checks them, and uploads the same bytes to the
release, whose tag and GitHub release must already exist. Nothing is built here,
so what was tried is what is released. It refuses when:

  - the two tags do not name the same version, or not the same commit
  - a file does not match the candidate's SHA256SUMS.txt, or is not listed in it
  - the package says it was built as another version or from another commit
  - the release already holds a different file under one of the names

Exit: 0 the release holds the candidate's files; 1 refused; 2 argument error.
Needs `gh`. Stdlib only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

SUMS = "SHA256SUMS.txt"
TARGETS = ("darwin-arm64.tar.gz", "darwin-amd64.tar.gz", "linux-amd64.tar.gz", "linux-arm64.tar.gz",
           "windows-amd64.zip")
_CANDIDATE = re.compile(r"v(\d+\.\d+\.\d+)-rc\.\d+")
_RELEASE = re.compile(r"v(\d+\.\d+\.\d+)")


class Refused(Exception):
    """The candidate and the release do not agree; nothing more was uploaded."""


def gh(*argv: str) -> str:
    r = subprocess.run(["gh", *argv], capture_output=True, text=True)
    if r.returncode != 0:
        raise Refused(f"gh {' '.join(argv[:2])}: {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def names(version: str) -> list[str]:
    return [f"agentm-{version}.tar.gz", *(f"agentm-{version}-{t}" for t in TARGETS)]


def check_files(folder: Path, version: str, commit: str) -> None:
    """The candidate is whole, says what it is, and is what its checksums say."""
    sums = {}
    for line in (folder / SUMS).read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r"([0-9a-f]{64})  ([\w.-]+)", line)
        if not m:
            raise Refused(f"{SUMS} has a line that is not a checksum: {line!r}")
        sums[m.group(2)] = m.group(1)
    want = set(names(version))
    have = {p.name for p in folder.iterdir()} - {SUMS}
    if have != want or set(sums) != want:
        raise Refused(f"the candidate holds {sorted(have)} and lists {sorted(sums)}; a {version} release is {sorted(want)}")
    for name, digest in sorted(sums.items()):
        if sha256(folder / name) != digest:
            raise Refused(f"{name} does not match {SUMS}")
    with tarfile.open(folder / f"agentm-{version}.tar.gz") as tar:
        said = tar.extractfile(f"agentm-{version}/VERSION").read().decode().splitlines()
    if said != [version, commit]:
        raise Refused(f"the package says it is {said}, not {[version, commit]}")


def commit_of(tag: str) -> str:
    return gh("api", f"repos/{{owner}}/{{repo}}/commits/{tag}", "--jq", ".sha").strip()


def view(tag: str) -> dict:
    return json.loads(gh("release", "view", tag, "--json", "isPrerelease,assets"))


def download(tag: str, folder: Path) -> None:
    folder.mkdir()
    gh("release", "download", tag, "--dir", str(folder))


def promote(candidate: str, release: str) -> list[str]:
    version = _CANDIDATE.fullmatch(candidate).group(1)
    if _RELEASE.fullmatch(release).group(1) != version:
        raise Refused(f"{candidate} is not a candidate of {release}")
    commit = commit_of(candidate)
    if commit_of(release) != commit:
        raise Refused(f"{release} is not the commit {candidate} was built from")
    if not view(candidate)["isPrerelease"]:
        raise Refused(f"{candidate} is not a prerelease")
    if view(release)["isPrerelease"]:
        raise Refused(f"{release} is a prerelease")
    with tempfile.TemporaryDirectory(prefix="agentm-promote-") as tmp:
        cand, there, after = (Path(tmp) / d for d in ("candidate", "there", "after"))
        download(candidate, cand)
        check_files(cand, version, commit)
        # The checksums go last, so a release that lists its files has them all.
        files = [*names(version), SUMS]
        on_release = {a["name"] for a in view(release)["assets"]}
        if on_release & set(files):
            download(release, there)
            for name in sorted(on_release & set(files)):
                if sha256(there / name) != sha256(cand / name):
                    raise Refused(f"{release} already holds a different {name}")
        uploaded = [n for n in files if n not in on_release]
        for name in uploaded:
            gh("release", "upload", release, str(cand / name))
        download(release, after)
        for name in files:
            if sha256(after / name) != sha256(cand / name):
                raise Refused(f"{release}'s {name} is not the candidate's")
        return uploaded


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--candidate", required=True, help="vX.Y.Z-rc.N")
    ap.add_argument("--release", required=True, help="vX.Y.Z")
    args = ap.parse_args(argv)
    if not _CANDIDATE.fullmatch(args.candidate):
        ap.error(f"--candidate {args.candidate!r} is not vX.Y.Z-rc.N")
    if not _RELEASE.fullmatch(args.release):
        ap.error(f"--release {args.release!r} is not vX.Y.Z")
    try:
        uploaded = promote(args.candidate, args.release)
    except (Refused, OSError, tarfile.TarError, KeyError) as e:
        print(f"promote_release: refused: {e}", file=sys.stderr)
        return 1
    print(f"promote_release: {args.release} holds {args.candidate}'s files ({len(uploaded)} uploaded)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
