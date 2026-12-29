#!/usr/bin/env python3
"""Gate: every vault project carries a `project.yaml` in its one schema (task 176).

A project's root holds five files since the operator's rulings of 2026-09-24,
and `project.yaml` is the one a session reads to tell which project it is in:
the repositories the project owns, the folders its code lives in, and the board
it syncs to. A copy that is missing, does not parse, or names a different
project is worse than none, because a session would trust it — so each of
those is a finding:

  - every live project directory under `projects/` has a `project.yaml`
    (`completed/`, `_`-prefixed and hidden directories are not projects);
  - it parses as YAML, to a mapping;
  - it carries the required keys, each with the right shape: `slug` (equal to
    the directory's name), `title`, `status` (one of the tracker's five),
    `repositories` (a list of `owner/repo`), `code_paths` (a list of
    home-relative paths, `~/…`);
  - the optional keys are well formed: `board` (`owner` and a positive
    `number`), `sensitivity` (a word) and `former_names` (a list of
    `owner/repo`, the names a renamed repository had, for a project that lists
    one repository; task 186) and `bare_issue_floor` (a positive whole number,
    for a project that lists a repository: below it a bare `#NN` in the
    project's notes is not read as one of its issues; task 187) and
    `map_folders` (a list of project-relative folders the project's map lists
    beyond `research/`, `drafts/` and `desk/`, each a plain path with no
    `..` and no hidden or `_`-prefixed part; task 193) and `recall_excludes`
    (a list of the projects whose notes this project's sessions must not be
    served: each a slug, not the project itself, naming a project the vault
    has) and `recall_cwd_match` (a list of folder fragments: the project's own
    notes are served only to a session whose folder contains one; each a
    string naming a folder, not a bare separator) and `page_checks` (true or
    false; false leaves the project's pages out of the stale-page checks);
    nothing else is allowed, so
    a typo in a key name is caught rather than ignored.

The template the files are seeded from, `standards/templates/project.yaml`, is
checked the same way except for the slug, which it does not have.

It reads the live vault, resolved at runtime, and skips cleanly when none
resolves — CI has no vault. `--self-test` runs it against built-in fixtures
and asserts the findings, so the gate is proven able to fail.

Usage:
  python3 scripts/check-project-yaml.py              # the resolved vault
  python3 scripts/check-project-yaml.py --vault DIR
  python3 scripts/check-project-yaml.py --self-test
Exit: 0 clean (or no vault); 1 on a finding; 2 when PyYAML is missing.
"""
from __future__ import annotations

import argparse
import re
import sys
import tempfile
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_TOOLKIT = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
for _p in (str(_HERE), str(_TOOLKIT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

FILENAME = "project.yaml"
TEMPLATE_REL = ("standards", "templates", FILENAME)
REQUIRED = ("slug", "title", "status", "repositories", "code_paths")
OPTIONAL = ("board", "sensitivity", "former_names", "bare_issue_floor", "map_folders",
            "recall_excludes", "recall_cwd_match", "page_checks")
STATUSES = ("queued", "active", "parked", "done", "dropped")
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_WORD = re.compile(r"^[a-z][a-z0-9-]*$")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def live_projects(vault: Path) -> list:
    space = vault / "projects"
    if not space.is_dir():
        return []
    return sorted(p for p in space.iterdir()
                  if p.is_dir() and not p.name.startswith((".", "_")) and p.name != "completed")


def check_mapping(data, rel: str, *, slug: "str | None", known: "frozenset | None" = None) -> list:
    """Findings for one parsed file. `slug` is the directory's name, or None
    for the template, which carries no slug of its own. `known` is every
    project the vault has, for a rule that names one."""
    out = []
    if not isinstance(data, dict):
        return [f"{rel}: does not parse to a mapping"]
    required = REQUIRED if slug is not None else tuple(k for k in REQUIRED if k != "slug")
    for key in required:
        if key not in data:
            out.append(f"{rel}: missing required key `{key}`")
    for key in data:
        if key not in REQUIRED + OPTIONAL:
            out.append(f"{rel}: unknown key `{key}` (allowed: {', '.join(REQUIRED + OPTIONAL)})")
    if slug is not None and "slug" in data and data["slug"] != slug:
        out.append(f"{rel}: slug `{data['slug']}` does not match its directory `{slug}`")
    if "title" in data and not (isinstance(data["title"], str) and data["title"].strip()):
        out.append(f"{rel}: `title` must be a non-empty string")
    if "status" in data and data["status"] not in STATUSES:
        out.append(f"{rel}: status `{data['status']}` is not one of {', '.join(STATUSES)}")
    repos = data.get("repositories")
    if "repositories" in data:
        if not isinstance(repos, list):
            out.append(f"{rel}: `repositories` must be a list (empty when the project has none)")
        else:
            for r in repos:
                if not (isinstance(r, str) and _REPO.match(r)):
                    out.append(f"{rel}: repository `{r}` is not `owner/repo`")
    paths = data.get("code_paths")
    if "code_paths" in data:
        if not isinstance(paths, list):
            out.append(f"{rel}: `code_paths` must be a list (empty when the project has no code)")
        else:
            for p in paths:
                if not (isinstance(p, str) and p.startswith("~/") and ".." not in p):
                    out.append(f"{rel}: code path `{p}` is not home-relative (`~/…`)")
    if "board" in data:
        b = data["board"]
        if not (isinstance(b, dict) and set(b) == {"owner", "number"}
                and isinstance(b.get("owner"), str) and b["owner"]
                and isinstance(b.get("number"), int) and not isinstance(b.get("number"), bool)
                and b["number"] > 0):
            out.append(f"{rel}: `board` must be `owner` and a positive `number`, nothing else")
    if "sensitivity" in data and not (isinstance(data["sensitivity"], str) and _WORD.match(data["sensitivity"])):
        out.append(f"{rel}: `sensitivity` must be one lowercase word")
    if "former_names" in data:
        former = data["former_names"]
        if not isinstance(former, list):
            out.append(f"{rel}: `former_names` must be a list of `owner/repo`")
        else:
            for r in former:
                if not (isinstance(r, str) and _REPO.match(r)):
                    out.append(f"{rel}: former name `{r}` is not `owner/repo`")
            if former and not (isinstance(repos, list) and len(repos) == 1):
                out.append(f"{rel}: `former_names` needs exactly one repository to belong to")
    if "bare_issue_floor" in data:
        floor = data["bare_issue_floor"]
        if not (isinstance(floor, int) and not isinstance(floor, bool) and floor > 0):
            out.append(f"{rel}: `bare_issue_floor` must be a positive whole number")
        elif not (isinstance(repos, list) and repos):
            out.append(f"{rel}: `bare_issue_floor` needs a repository to belong to")
    if "map_folders" in data:
        folders = data["map_folders"]
        if not isinstance(folders, list):
            out.append(f"{rel}: `map_folders` must be a list of project-relative folders")
        else:
            for f in folders:
                parts = f.strip("/").split("/") if isinstance(f, str) else []
                if not parts or f.startswith(("/", "~")) or any(
                        p in ("", "..") or p.startswith((".", "_")) for p in parts):
                    out.append(f"{rel}: map folder `{f}` is not a plain project-relative folder")
    if "recall_excludes" in data:
        excludes = data["recall_excludes"]
        if not isinstance(excludes, list):
            out.append(f"{rel}: `recall_excludes` must be a list of project slugs")
        else:
            for name in excludes:
                if not (isinstance(name, str) and _SLUG.match(name)):
                    out.append(f"{rel}: `recall_excludes` entry `{name}` is not a project slug")
                elif name == slug:
                    out.append(f"{rel}: `recall_excludes` names the project itself")
                elif known is not None and name not in known:
                    out.append(f"{rel}: `recall_excludes` names `{name}`, and the vault has no such project")
    if "page_checks" in data and not isinstance(data["page_checks"], bool):
        out.append(f"{rel}: `page_checks` must be true or false")
    if "recall_cwd_match" in data:
        fragments = data["recall_cwd_match"]
        if not isinstance(fragments, list):
            out.append(f"{rel}: `recall_cwd_match` must be a list of folder fragments")
        else:
            for frag in fragments:
                if not (isinstance(frag, str) and frag.strip("/\\ ")):
                    out.append(f"{rel}: `recall_cwd_match` entry `{frag}` names no folder")
    return out


def scan(vault: Path, yaml) -> tuple:
    findings, checked = [], 0
    root = vault / "projects"
    known = frozenset(d.name for parent in (root, root / "completed") if parent.is_dir()
                      for d in parent.iterdir() if d.is_dir())
    for project in live_projects(vault):
        path = project / FILENAME
        rel = f"projects/{project.name}/{FILENAME}"
        if not path.is_file():
            findings.append(f"{rel}: missing — every project root carries one")
            continue
        checked += 1
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except Exception as exc:  # yaml.YAMLError and decoding errors alike
            findings.append(f"{rel}: does not parse ({str(exc).splitlines()[0]})")
            continue
        findings.extend(check_mapping(data, rel, slug=project.name, known=known))
    template = vault.joinpath(*TEMPLATE_REL)
    if template.is_file():
        try:
            data = yaml.safe_load(template.read_text(encoding="utf-8"))
            findings.extend(check_mapping(data, "/".join(TEMPLATE_REL), slug=None))
        except Exception as exc:
            findings.append(f"{'/'.join(TEMPLATE_REL)}: does not parse ({str(exc).splitlines()[0]})")
    return findings, checked


def resolve_vault(arg: "str | None") -> "Path | None":
    if arg:
        return Path(arg)
    try:
        import harness_memory as hm  # noqa: E402
        return Path(hm.vault_path())
    except Exception:
        return None


def run_self_test(yaml) -> int:
    good = ("slug: alpha\ntitle: Alpha\nstatus: active\nrepositories:\n  - owner/alpha\n"
            "code_paths:\n  - ~/code/alpha\nboard:\n  owner: owner\n  number: 2\n")
    cases = {
        "alpha": (good, []),
        "beta": ("slug: gamma\ntitle: B\nstatus: active\nrepositories: []\ncode_paths: []\n", ["does not match"]),
        "delta": ("title: D\nstatus: live\nrepositories: owner/d\ncode_paths: [/abs/path]\nboard: {owner: o}\ncolour: red\n",
                  ["missing required key `slug`", "not one of", "must be a list", "unknown key `colour`", "`board` must"]),
        "epsilon": ("slug: epsilon\ntitle: [unclosed\n", ["does not parse"]),
        "zeta": (None, ["missing"]),
        "eta": ("slug: eta\ntitle: E\nstatus: active\nrepositories: [o/eta]\ncode_paths: []\nbare_issue_floor: '48'\n",
                ["`bare_issue_floor` must be a positive whole number"]),
        "theta": ("slug: theta\ntitle: T\nstatus: active\nrepositories: []\ncode_paths: []\nrecall_excludes: alpha\n",
                  ["`recall_excludes` must be a list"]),
        "iota": ("slug: iota\ntitle: I\nstatus: active\nrepositories: []\ncode_paths: []\n"
                 "recall_excludes: [iota, nowhere, 'Not A Slug']\n",
                 ["names the project itself", "`nowhere`", "not a project slug"]),
        "lambda": ("slug: lambda\ntitle: L\nstatus: active\nrepositories: []\ncode_paths: []\n"
                   "recall_cwd_match: /lambda-mono/\n", ["`recall_cwd_match` must be a list"]),
        "mu": ("slug: mu\ntitle: M\nstatus: active\nrepositories: []\ncode_paths: []\n"
               "recall_cwd_match: ['/', 3]\n", ["entry `/` names no folder", "entry `3` names no folder"]),
        "nu": ("slug: nu\ntitle: N\nstatus: active\nrepositories: []\ncode_paths: []\n"
               "recall_cwd_match: [/nu-mono/]\n", []),
        "xi": ("slug: xi\ntitle: X\nstatus: active\nrepositories: []\ncode_paths: []\npage_checks: never\n",
               ["`page_checks` must be true or false"]),
        "omicron": ("slug: omicron\ntitle: O\nstatus: active\nrepositories: []\ncode_paths: []\npage_checks: false\n", []),
        "kappa": ("slug: kappa\ntitle: K\nstatus: active\nrepositories: []\ncode_paths: []\nrecall_excludes: [alpha, old]\n", []),
    }
    with tempfile.TemporaryDirectory() as td:
        vault = Path(td)
        for slug, (text, _) in cases.items():
            d = vault / "projects" / slug
            d.mkdir(parents=True)
            if text is not None:
                (d / FILENAME).write_text(text, encoding="utf-8")
        (vault / "projects" / "completed" / "old").mkdir(parents=True)
        findings, _ = scan(vault, yaml)
    failed = False
    for slug, (_, wants) in cases.items():
        mine = [f for f in findings if f.startswith(f"projects/{slug}/")]
        if not wants and mine:
            print(f"self-test: {slug} should be clean, got {mine}", file=sys.stderr)
            failed = True
        for w in wants:
            if not any(w in f for f in mine):
                print(f"self-test: {slug} should report {w!r}, got {mine}", file=sys.stderr)
                failed = True
    if any("completed" in f for f in findings):
        print("self-test: completed/ was checked as a project", file=sys.stderr)
        failed = True
    print("check-project-yaml: self-test " + ("FAILED" if failed else "passed"))
    return 1 if failed else 0


def main(argv: "list | None" = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--vault", default=None, help="vault root (default: resolved at runtime)")
    ap.add_argument("--self-test", action="store_true", help="prove the gate can fail")
    args = ap.parse_args(argv)
    try:
        import yaml
    except ImportError:
        print("check-project-yaml: PyYAML is not installed — python3 -m pip install -r requirements.txt",
              file=sys.stderr)
        return 2
    if args.self_test:
        return run_self_test(yaml)
    vault = resolve_vault(args.vault)
    if vault is None or not (vault / "projects").is_dir():
        print("check-project-yaml: no vault projects space resolves; nothing to check")
        return 0
    findings, checked = scan(vault, yaml)
    for f in findings:
        print(f"FINDING: {f}")
    print(f"check-project-yaml: {len(findings)} finding(s) across {checked} of "
          f"{len(live_projects(vault))} projects")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
