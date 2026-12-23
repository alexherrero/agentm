#!/usr/bin/env python3
"""capture_hook_goldens.py — record what agentm's Python hooks printed, as fixtures.

Every hook runs in `agentmd` now, so in this checkout there is nothing left to
record and each run says so. A new case can still be recorded from Python: copy
this file and the fixture folder below into a checkout of v10.30.0, the last
release whose hooks are Python, run it there with `--only`, and bring the case
back. The prompt hook is the exception, since its search needs an `agentmd` this
no longer builds. Checked there, every other case comes out as recorded but two,
whose answers were changed on purpose later: a note with no kind says none
(memory-recall-session-start/crlf-and-no-frontmatter), and a resumed session's
last progress leaves the compaction's own marker out
(project-brief-session-start/compacted).

Task 214 ports ten hooks from bash and Python to `agentmd hook <name>`. A port
is right when it prints what the hook printed, so this runs each hook over the
cases stored in its folder and writes what came out beside them:

    scripts/fixtures/hook-goldens/
      _world/                    the home, vault and project every case starts from
      <hook>/<case>/
        payload.json             stdin, as sent (or payload.txt when it is not JSON)
        env                      NAME=value lines on top of the base environment
        case.json                the host, and the knobs in CASE KNOBS below
        files/                   what this case lays over the world
        stdout  stderr  exit     what the hook answered
        after/                   the files the hook wrote or changed

The first four are written by hand and never touched here: to add a case, make
its folder and capture it. The rest are this script's.

A golden is only ever captured from the Python hook, never from the Go one.
When a hook is cut over its Python side is deleted, or its script starts
calling `agentmd hook`; this script then leaves its goldens alone and says so.

What is pinned, so two captures are byte-identical:

- The clock is NOW, for Python (a `sitecustomize` module on PYTHONPATH) and for
  the shell's `date`. Every fixture file's mtime is NOW less three hours.
- The scratch root is always ROOT_LEN characters long, because some output is
  cut or counted by length and most of it names a path. In a stored file the
  root is written `{{ROOT}}`; a reader makes a root of the same length and puts
  it back.
- A search's milliseconds, a process id, this user's id, and the time and day
  the search itself stamps are `{{MS}}`, `{{PID}}`, `{{UID}}`, `{{REAL-NOW}}`
  and `{{REAL-TODAY}}`. The root as Claude Code spells it in a folder name is
  `{{ROOT-SLUG}}`.
- A score in a file the hook wrote keeps six decimals; the rest is the
  machine's own rounding.

In the fixture tree a leading dot is spelled `dot-`, because `.harness/` is
ignored by git here. `current` (the installed release) and git repositories
(`case.json`'s `git`) are made at run time.

CASE KNOBS (`case.json`): `host` (claude or antigravity), `event`, `git` (folders
to make a repository in, each with one empty commit on `main`), `without` (paths
taken out of the world), `no_release` (nothing installed), `prelude` (payloads
the hook answers first, unrecorded), `cwd` (where the hook is started; `proj` by
default).

Usage:  python3 scripts/capture_hook_goldens.py [--only HOOK[/CASE]] [--check]
  --check   capture into a scratch folder and compare; exit 1 on a difference.
Needs bash and git.
POSIX only. Stdlib only.
"""
from __future__ import annotations

import argparse
import filecmp
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
GOLDENS = REPO / "scripts" / "fixtures" / "hook-goldens"
HOOKS = REPO / "harness" / "hooks"
ADAPTER = REPO / "adapters" / "antigravity" / "hooks" / "_agy_hook_adapter.py"
NOW = 1781524800  # 2026-06-15T12:00:00Z
MTIME = NOW - 3 * 3600
ROOT_LEN = 120
ROOT_MARK = "{{ROOT}}"
SLUG_MARK = "{{ROOT-SLUG}}"  # the root as Claude Code names a folder's transcripts

# Never recorded: the search index, git's own files, the release link, and the
# adapter's once-per-message record, which the Go runtime keeps elsewhere.
SKIP = re.compile(r"(^|/)\.git(/|$)|^home/index\.db|^home/\.local/share/|^tmp/crickets-agy-hooks/|\.lock(/|$)")

SITECUSTOMIZE = '''\
"""The pinned clock (capture_hook_goldens.py)."""
import datetime as _d, time as _t
_NOW = %d
_RealDate, _RealDatetime = _d.date, _d.datetime

class _DateMeta(type):
    def __instancecheck__(cls, obj):
        return isinstance(obj, _RealDate)

class _DatetimeMeta(type):
    def __instancecheck__(cls, obj):
        return isinstance(obj, _RealDatetime)

class date(_RealDate, metaclass=_DateMeta):
    @classmethod
    def today(cls):
        t = _t.gmtime(_NOW)
        return cls(t.tm_year, t.tm_mon, t.tm_mday)

class datetime(_RealDatetime, metaclass=_DatetimeMeta):
    @classmethod
    def now(cls, tz=None):
        return cls.fromtimestamp(_NOW, tz) if tz else cls.utcfromtimestamp(_NOW)
    @classmethod
    def utcnow(cls):
        return cls.utcfromtimestamp(_NOW)
    @classmethod
    def today(cls):
        return cls.now()

_d.date, _d.datetime = date, datetime
_t.time = lambda: float(_NOW)
_t.time_ns = lambda: _NOW * 10**9
''' % NOW


def undot(rel: str) -> str:
    return "/".join("." + p[4:] if p.startswith("dot-") else p for p in rel.split("/"))


def dot(rel: str) -> str:
    return "/".join("dot-" + p[1:] if p.startswith(".") else p for p in rel.split("/"))


def slug(root: Path) -> str:
    return re.sub(r"[/.]", "-", str(root))


def lay(tree: Path, root: Path) -> None:
    """Copy a fixture tree into `root`: dots restored, the root's name filled in."""
    for src in sorted(p for p in tree.rglob("*") if p.is_file()):
        dst = root / undot(src.relative_to(tree).as_posix()).replace(SLUG_MARK, slug(root))
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(src.read_bytes().replace(ROOT_MARK.encode(), str(root).encode()))
        shutil.copymode(src, dst)


def make_root(base: Path) -> Path:
    """A fresh scratch root whose path is exactly ROOT_LEN characters."""
    pad = ROOT_LEN - len(str(base)) - 1
    if pad < 1:
        raise SystemExit(f"capture_hook_goldens: {base} is too long for a {ROOT_LEN}-character root; set TMPDIR")
    root = base / ("r" * pad)
    if root.exists():
        shutil.rmtree(root)
    root.mkdir()
    return root


def write_tool(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)


def make_tools(tools: Path) -> None:
    """What the hooks find on PATH: this Python under the pinned clock, `date`,
    and a `timeout` that never fires (a slow machine must not change a golden)."""
    tools.mkdir()
    (tools / "sitecustomize.py").write_text(SITECUSTOMIZE, encoding="utf-8")
    write_tool(tools / "python3", f"exec '{sys.executable}' \"$@\"\n")
    write_tool(tools / "gtimeout", 'shift\nexec "$@"\n')
    # The vault's storage backend is a crickets plugin; the repo's own stand-in
    # answers for it, as it does in test_plan_state_differential.py.
    (tools / "storage_vault.py").write_text("from vault_backend_stub import VaultBackend\nPROTOCOL = 'vault'\n", encoding="utf-8")
    flag = "-r " if sys.platform == "darwin" else "-d @"
    write_tool(tools / "date", f'exec /bin/date {flag}{NOW} "$@"\n')


def base_env(root: Path, tools: Path) -> dict:
    return {
        "HOME": str(root / "home"), "TMPDIR": str(root / "tmp"), "TZ": "UTC", "LANG": "en_US.UTF-8",
        "PATH": f"{tools}:/usr/bin:/bin:/usr/sbin:/sbin",
        "PYTHONPATH": str(tools), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1",
        "AGENTM_PYTHON": str(tools / "python3"),
        "OBSIDIAN_VAULT_SCRIPTS": str(tools), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
    }


def git_repo(folder: Path, env: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    who = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_AUTHOR_DATE": f"{NOW} +0000"}
    who.update({k.replace("AUTHOR", "COMMITTER"): v for k, v in who.items()})
    for args in (["-c", "init.defaultBranch=main", "init", "-q"], ["commit", "-q", "--allow-empty", "-m", "start"]):
        subprocess.run(["git", *args], cwd=folder, env={**env, **who}, check=True, capture_output=True)


def snapshot(root: Path) -> dict:
    out = {}
    for top in ("home", "vault", "proj", "tmp"):
        for p in (root / top).rglob("*"):
            rel = p.relative_to(root).as_posix()
            if p.is_file() and not p.is_symlink() and not SKIP.search(rel):
                out[rel] = p.read_bytes()
    return out


def scrub(text: str, root: Path) -> str:
    text = text.replace(str(root), ROOT_MARK).replace(slug(root), SLUG_MARK)
    # The search's own ledger row and access stamps, written by Go under the real clock.
    text = re.sub(r'\{"ts":"[^"]+"', '{"ts":"{{REAL-NOW}}"', text)
    text = re.sub(r'"last_access": "%s"' % time.strftime("%Y-%m-%d", time.gmtime()), '"last_access": "{{REAL-TODAY}}"', text)
    text = re.sub(r'"elapsed_ms": \d+', '"elapsed_ms": {{MS}}', text)
    return re.sub(r"\(engine: daemon, \d+ms", "(engine: daemon, {{MS}}ms", text)


def scrub_file(text: str, root: Path) -> str:
    return re.sub(r"\b\d+\.\d{7,}\b", lambda m: str(round(float(m.group()), 6)), scrub(text, root))


def scrub_name(rel: str) -> str:
    rel = re.sub(r"^(tmp/crickets-agy-feedback-)\d+/", r"\1{{UID}}/", rel)
    return re.sub(r"/(\d{19})-\d+\.msg$", r"/\1-{{PID}}.msg", rel)


def is_python(hook: str) -> bool:
    """Whether the hook's script is still the Python side, not gone or a call to the Go hook."""
    script = HOOKS / hook / f"{hook}.sh"
    return script.is_file() and not re.search(r"agentmd(\.exe)?\W+hook\b", script.read_text(encoding="utf-8"), re.I)


def invoke(hook: str, case: dict, payload: str, root: Path, env: dict) -> subprocess.CompletedProcess:
    script = HOOKS / hook / f"{hook}.sh"
    argv = ["bash", str(script)]
    if case["host"] == "antigravity":
        argv = ["python3", str(ADAPTER), case["event"], *argv]
    return subprocess.run(argv, input=payload.encode("utf-8"), env=env, capture_output=True,
                          cwd=root / case.get("cwd", "proj"))


def capture(hook: str, d: Path, world: Path, base: Path, tools: Path) -> None:
    """Run the case in folder `d` and write what came out beside its inputs."""
    for name in ("stdout", "stderr", "exit"):
        (d / name).unlink(missing_ok=True)
    shutil.rmtree(d / "after", ignore_errors=True)
    [stdin] = d.glob("payload.*")
    raw = stdin.read_text(encoding="utf-8")
    case = json.loads((d / "case.json").read_text(encoding="utf-8"))
    extra = dict(line.split("=", 1) for line in (d / "env").read_text(encoding="utf-8").splitlines())

    root = make_root(base)
    for top in ("home", "vault", "proj", "tmp"):
        (root / top).mkdir()
    lay(world, root)
    for rel in case.get("without", []):
        target = root / rel
        shutil.rmtree(target) if target.is_dir() else target.unlink()
    if (d / "files").is_dir():
        lay(d / "files", root)
    if not case.get("no_release"):
        (root / "home/.local/share/agentm").mkdir(parents=True)
        (root / "home/.local/share/agentm/current").symlink_to(REPO, target_is_directory=True)
    fill = lambda s: s.replace(ROOT_MARK, str(root))  # noqa: E731
    env = {**base_env(root, tools), **{k: fill(v) for k, v in extra.items()}}
    if case["host"] == "antigravity":
        env["AGENTM_HOST"] = "antigravity"
    for folder in case.get("git", []):
        git_repo(root / folder, env)
    for p in root.rglob("*"):
        if p.is_file() and not p.is_symlink():
            os.utime(p, (MTIME, MTIME))

    for early in case.get("prelude", []):
        invoke(hook, case, fill(json.dumps(early, ensure_ascii=False)), root, env)
    before = snapshot(root)
    r = invoke(hook, case, fill(raw), root, env)
    after = snapshot(root)

    (d / "stdout").write_text(scrub(r.stdout.decode("utf-8"), root), encoding="utf-8")
    (d / "stderr").write_text(scrub(r.stderr.decode("utf-8"), root), encoding="utf-8")
    (d / "exit").write_text(f"{r.returncode}\n", encoding="utf-8")
    for rel, body in after.items():
        if before.get(rel) != body:
            f = d / "after" / dot(scrub_name(rel))
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(scrub_file(body.decode("utf-8"), root), encoding="utf-8")
    gone = sorted(set(before) - set(after))
    if gone:
        (d / "after").mkdir(exist_ok=True)
        (d / "after" / "DELETED").write_text("".join(f"{g}\n" for g in gone), encoding="utf-8")


def tree_diff(a: Path, b: Path) -> list:
    def names(t):
        return {p.relative_to(t).as_posix() for p in t.rglob("*") if p.is_file()} if t.is_dir() else set()
    na, nb = names(a), names(b)
    return sorted((na ^ nb) | {n for n in na & nb if not filecmp.cmp(a / n, b / n, shallow=False)})


def main(argv: "list | None" = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", default="", help="one hook, or one hook/case")
    ap.add_argument("--check", action="store_true", help="compare with the stored goldens; write nothing there")
    args = ap.parse_args(argv)
    if os.name != "posix":
        print("capture_hook_goldens: POSIX only", file=sys.stderr)
        return 2
    want_hook, _, want_case = args.only.partition("/")

    with tempfile.TemporaryDirectory(prefix="hg.") as t:
        base = Path(os.path.realpath(t))
        make_tools(base / "tools")
        out = GOLDENS
        if args.check:
            out = base / "out"
            shutil.copytree(GOLDENS, out)
        found = ran = 0
        differ = []
        for case in sorted(out.glob("[a-z]*/*/")):
            hook = case.parent.name
            if (want_hook and hook != want_hook) or (want_case and case.name != want_case):
                continue
            found += 1
            if not is_python(hook):
                print(f"{hook}/{case.name}: its Python side is gone, so its golden stays as it is")
                continue
            capture(hook, case, out / "_world", base, base / "tools")
            ran += 1
            if args.check:
                differ += [f"{hook}/{case.name}/{n}" for n in tree_diff(GOLDENS / hook / case.name, case)]
        if not found:
            print(f"capture_hook_goldens: no case matches {args.only!r}", file=sys.stderr)
            return 2
        for line in differ:
            print(f"differs: {line}")
        print(f"{ran} cases {'checked' if args.check else 'captured'}" + (f", {len(differ)} files differ" if args.check else ""))
        return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
