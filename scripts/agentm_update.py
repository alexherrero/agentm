#!/usr/bin/env python3
"""agentm-update — install, update, roll back and remove agentm's release package.

    agentm-update                 the latest release (never a prerelease)
    agentm-update --version X     release X, downloaded unless it is still kept
    agentm-update --rollback      the release before this one
    agentm-update --from FILE     a downloaded agentm-X.tar.gz, with its
                                  SHA256SUMS.txt and daemon archive beside it
    --memory-folder DIR           where the memory is kept, when nothing has
                                  set it yet (default ~/agentm-memory)
    agentm-update --uninstall     remove what the install put down: the Claude
                                  and Antigravity plugins, the memory tools'
                                  registration, the daemon's login service,
                                  the runner's trigger, the release under
                                  ~/.local/share/agentm and agentmd,
                                  agentmdream and agentm-update in ~/.local/bin
    --purge                       (with --uninstall) also agentm's settings
                                  and state: ~/.claude/.agentm-config.json,
                                  ~/.agentm, the daemon's index, logs and caches

The memory folder is never removed by either: it holds the notes.

A release is unpacked to ~/.local/share/agentm/releases/X and `current` points at
one of them; the last three are kept. A release on disk is never changed: another
candidate of a version already there goes beside it, at X-<checksum>. The daemon binaries are copied from the
release into ~/.local/bin, so a rollback takes them back with it.

A release may have an updater of its own and no copy of this file. Its agentmd is
that updater: once both downloads match their checksums it is run to do the rest,
and this command ends as it ends.

Nothing is switched until the release has been checked: the checksums match, it
unpacks, and its own health check passes. Until then a failure exits 1 and
`current` is untouched. Once `current` has moved, the hosts follow it: the Claude
plugin, the Antigravity plugin, the memory daemon, and the runner's trigger and
jobs. A step of those that does not finish is named and the exit is 3; run the
command again and it resumes. What an older install left in ~/.claude is moved to
~/.agentm/backups, after the plugin that replaces it is in.

The memory daemon runs as a login service: a launchd agent on macOS, the
release's systemd user unit on Linux. Each run writes the service where there is
none, starts it where it is not running, restarts it when its binary changed, and
waits for it to answer; then it registers the memory tools with Claude Code and
Antigravity. A memory folder is set only where none is; an existing setting is
never changed. AGENTM_SERVICE_MANAGER=none leaves the daemon to you.

This is one standard-library file on purpose. It is copied to ~/.local/bin, so it
still runs when the release `current` names does not. Python 3.8+.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import http.client
import json
import os
import platform
import plistlib
import pwd
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, TextIO, Tuple, Union

RELEASES_URL = "https://github.com/alexherrero/agentm/releases"
KEEP = 3
BINARIES = ("agentmd", "agentmdream")
DIGEST_FILE = ".package-sha256"
UPDATER = "scripts/agentm_update.py"
DAEMON_LABEL = "com.agentm.daemon"
RUNNER_LABEL = "com.agentm.runner"
RUNNER_SCRIPT = "scripts/agentm-runner.sh"
DAEMON_UNIT = "agentmd.service"
MEMORY_FOLDER = "agentm-memory"
_VERSION = re.compile(r"\d+\.\d+\.\d+")
_FOLDER = re.compile(r"\d+\.\d+\.\d+(-[0-9a-f]{8}(-\d+)?)?")
_PACKAGE = re.compile(r"agentm-(\d+\.\d+\.\d+)\.tar\.gz")
_SUM_LINE = re.compile(r"([0-9a-f]{64})  ([\w.-]+)")


class UpdateError(Exception):
    """Stop before `current` moves; nothing has been switched."""


def say(text: str) -> None:
    print(f"agentm-update: {text}", flush=True)


# ── where things are ─────────────────────────────────────────────────────────

def share() -> Path:
    return Path.home() / ".local" / "share" / "agentm"


def releases() -> Path:
    return share() / "releases"


def current() -> Path:
    return share() / "current"


def bin_dir() -> Path:
    return Path.home() / ".local" / "bin"


def claude_prefix() -> Path:
    return Path.home() / ".claude"


def version_in(name: str) -> str:
    """The version of a folder in releases/."""
    return name.split("-", 1)[0]


def pointed_at(link: Path) -> Optional[str]:
    """The folder in releases/ a `current` or `previous` link names, or None."""
    try:
        return os.path.basename(os.readlink(link))
    except OSError:
        return None


def child_env(**extra: str) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("AGENTM_HOME", "AGENTM_ROOT")}
    return {**env, "PYTHONDONTWRITEBYTECODE": "1", **extra}


def run(argv: List[str], timeout: float = 120, **kw) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([str(a) for a in argv], capture_output=True, text=True, timeout=timeout,
                              env=kw.pop("env", child_env()), **kw)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(argv, 127, "", str(e))


def last_line(r: subprocess.CompletedProcess) -> str:
    lines = (r.stderr.strip() or r.stdout.strip()).splitlines()
    return lines[-1] if lines else f"exit {r.returncode}"


# ── getting a release ────────────────────────────────────────────────────────

def allowed_url(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost"))


def releases_url() -> str:
    url = os.environ.get("AGENTM_RELEASES_URL", RELEASES_URL).rstrip("/")
    if not allowed_url(url):
        raise UpdateError(f"{url} is not an https address")
    return url


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect to https, or from a server on this machine to one."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed_url(newurl) or (req.full_url.startswith("https:") and not newurl.startswith("https:")):
            raise urllib.error.URLError(f"sent on to {newurl}, which is not an https address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url: str, dest: Path) -> None:
    # Built by hand: the default opener also reads file: and ftp: addresses.
    opener = urllib.request.OpenerDirector()
    for handler in (urllib.request.HTTPHandler, urllib.request.HTTPSHandler, _Redirects,
                    urllib.request.HTTPDefaultErrorHandler, urllib.request.HTTPErrorProcessor,
                    urllib.request.ProxyHandler):
        opener.add_handler(handler())
    try:
        with opener.open(urllib.request.Request(url, headers={"User-Agent": "agentm-update"}), timeout=60) as r:
            want = r.headers.get("Content-Length")
            got = 0
            with open(dest, "wb") as fh:
                for block in iter(lambda: r.read(1 << 16), b""):
                    fh.write(block)
                    got += len(block)
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
        raise UpdateError(f"could not download {url}: {e}")
    if want is not None and got != int(want):
        raise UpdateError(f"{url} was cut off at {got} of {want} bytes")


def latest_api_url() -> Optional[str]:
    """Where to ask which release is the latest: `AGENTM_RELEASES_API_URL`, or
    GitHub's releases API for a github.com releases address. Another server has
    no API, and its `latest/download` link is all there is."""
    url = os.environ.get("AGENTM_RELEASES_API_URL", "").strip()
    if url:
        if not allowed_url(url):
            raise UpdateError(f"{url} is not an https address")
        return url
    m = re.fullmatch(r"https://github\.com/([\w.-]+)/([\w.-]+)/releases", releases_url())
    return f"https://api.github.com/repos/{m.group(1)}/{m.group(2)}/releases/latest" if m else None


def latest_version(tmp: Path) -> Optional[str]:
    """The latest release's version, from the releases API. GitHub's
    `latest/download` link can go on serving the release before for a while
    after a new one is published; the API names the new one at once. None when
    the API cannot be asked or names no version: the download link is used."""
    url = latest_api_url()
    if url is None:
        return None
    try:
        fetch(url, tmp / "latest.json")
        tag = json.loads((tmp / "latest.json").read_text(encoding="utf-8")).get("tag_name")
    except (UpdateError, ValueError, OSError, AttributeError) as e:
        say(f"could not ask {url} for the latest release ({e}); using the latest download link")
        return None
    version = str(tag or "")
    version = version[1:] if version.startswith("v") else version
    if not _VERSION.fullmatch(version):
        say(f"{url} names no release version ({tag!r}); using the latest download link")
        return None
    return version


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_sums(path: Path) -> Dict[str, str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as e:
        raise UpdateError(f"{path.name}: {e}")
    out = {}
    for line in lines:
        m = _SUM_LINE.fullmatch(line.strip())
        if m:
            out[m.group(2)] = m.group(1)
    return out


def host_target() -> str:
    arch = {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}.get(platform.machine().lower())
    system = {"Darwin": "darwin", "Linux": "linux"}.get(platform.system())
    if not arch or not system:
        raise UpdateError(f"no release package for {platform.system()} {platform.machine()}")
    return f"{system}-{arch}"


def version_of(sums: Dict[str, str]) -> str:
    found = [m.group(1) for m in map(_PACKAGE.fullmatch, sums) if m]
    if len(found) != 1:
        raise UpdateError("SHA256SUMS.txt does not name one agentm package")
    return found[0]


def obtain(version: Optional[str], from_file: Optional[Path], tmp: Path) -> Tuple[str, Path, Path, Dict[str, str]]:
    """(version, package, daemon archive, checksums), every file verified."""
    if from_file is not None:
        folder = from_file.resolve().parent
        sums = read_sums(folder / "SHA256SUMS.txt")
        m = _PACKAGE.fullmatch(from_file.name)
        if not m:
            raise UpdateError(f"{from_file.name} is not an agentm-X.Y.Z.tar.gz")
        got = m.group(1)
    else:
        folder = tmp
        version = version or latest_version(tmp)
        base = releases_url() + (f"/download/v{version}" if version else "/latest/download")
        fetch(f"{base}/SHA256SUMS.txt", tmp / "SHA256SUMS.txt")
        sums = read_sums(tmp / "SHA256SUMS.txt")
        got = version_of(sums)
    if version and got != version:
        raise UpdateError(f"asked for {version} and found {got}")
    names = (f"agentm-{got}.tar.gz", f"agentm-{got}-{host_target()}.tar.gz")
    for name in names:
        if name not in sums:
            raise UpdateError(f"SHA256SUMS.txt has no line for {name}")
        if from_file is None:
            say(f"downloading {name}")
            fetch(f"{base}/{name}", folder / name)
        if not (folder / name).is_file():
            raise UpdateError(f"{name} is missing beside the package")
        if sha256(folder / name) != sums[name]:
            raise UpdateError(f"{name} does not match its checksum")
    return got, folder / names[0], folder / names[1], sums


# ── unpacking and checking ───────────────────────────────────────────────────

def extract(archive: Path, dest: Path, top: str, only: Optional[Tuple[str, ...]] = None) -> None:
    """Unpack `top`/ of `archive` into dest. Plain files only: a link, or a path
    that leaves `top`, stops the install."""
    try:
        with tarfile.open(archive, "r:gz") as tar:
            for m in tar:
                parts = PurePosixPath(m.name).parts
                if m.name.startswith("/") or ".." in parts or not parts or parts[0] != top:
                    raise UpdateError(f"{archive.name} holds {m.name}, outside {top}/")
                if m.isdir():
                    continue
                if not m.isfile():
                    raise UpdateError(f"{archive.name} holds {m.name}, which is not a plain file")
                rel = PurePosixPath(*parts[1:])
                if only is not None and str(rel) not in only:
                    continue
                out = dest / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                src = tar.extractfile(m)
                with open(out, "wb") as fh:
                    shutil.copyfileobj(src, fh)
                out.chmod(0o755 if m.mode & 0o100 else 0o644)
    except (tarfile.TarError, EOFError, OSError) as e:
        raise UpdateError(f"{archive.name} did not unpack: {e}")


def health(root: Path, version: str) -> None:
    """Can this tree run agentm? Raises with the first thing that says no."""
    def need(ok: bool, what: str) -> None:
        if not ok:
            raise UpdateError(f"health check of {version} failed: {what}")

    try:
        said = (root / "VERSION").read_text(encoding="utf-8").splitlines()[0]
    except (OSError, IndexError):
        said = ""
    need(said == version, f"its VERSION says {said or 'nothing'}")
    locator = root / "harness" / "hooks" / "lib" / "locate-agentm.sh"
    r = run(["bash", locator], env=child_env(AGENTM_HOME=str(root)))
    need(r.returncode == 0 and r.stdout.strip() == str(root), f"its locator said: {last_line(r)}")
    r = run([sys.executable, "-c", "import harness_memory, project_brief, runner.cli"], cwd=root / "scripts",
            env=child_env(PYTHONPATH=os.pathsep.join(filter(None, [str(root / "scripts"), os.environ.get("PYTHONPATH")]))))
    need(r.returncode == 0, f"its engine does not import: {last_line(r)}")
    plugin = root / "claude" / "agentm"
    try:
        events = json.loads((plugin / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        commands = [h["command"] for groups in events.values() for g in groups for h in g["hooks"]]
    except (OSError, ValueError, KeyError, TypeError) as e:
        commands = []
        need(False, f"hooks.json: {e!r}")
    need(bool(commands), "hooks.json registers nothing")
    for command in commands:
        m = re.fullmatch(r'bash "\$\{CLAUDE_PLUGIN_ROOT\}/(.+)"', command)
        script = plugin / m.group(1) if m else None
        need(script is not None and script.is_file(), f"hooks.json runs {command}")
        r = run(["bash", "-n", script])
        need(r.returncode == 0, f"{script.name}: {last_line(r)}")
    for name in BINARIES:
        need(os.access(root / "bin" / name, os.X_OK), f"bin/{name} is missing")
    r = run([root / "bin" / "agentmd", "version"], timeout=30)
    need(r.returncode == 0 and f"v{version}" in r.stdout, f"bin/agentmd version said: {last_line(r)}")


def stage(version: str, package: Path, daemon: Path, sums: Dict[str, str]) -> str:
    """Put a verified, healthy release in releases/, and return its folder. One
    already there is left as it is, so `current` never changes under its readers."""
    digest = f"{sums[package.name]} {sums[daemon.name]}\n"
    try:
        releases().mkdir(parents=True, exist_ok=True)
        partial = Path(tempfile.mkdtemp(dir=releases(), prefix=f".{version}.partial-"))
    except OSError as e:
        raise UpdateError(f"cannot write {releases()}: {e}")
    try:
        root = partial / version  # its own name, so nothing sees a half-made release
        extract(package, root, f"agentm-{version}")
        extract(daemon, root / "bin", daemon.name[:-len(".tar.gz")], BINARIES)
        (root / DIGEST_FILE).write_text(digest, encoding="utf-8")
        health(root, version)
        in_use = {pointed_at(current()), pointed_at(share() / "previous")}
        short = digest[:8]
        for name in [version, f"{version}-{short}"] + [f"{version}-{short}-{n}" for n in range(2, 100)]:
            target = releases() / name
            if target.exists():
                if _digest(target) != digest:
                    continue  # the same version from other files: another candidate
                try:
                    health(target, version)
                    return name
                except UpdateError:
                    if name in in_use:
                        continue
                    shutil.rmtree(target)
            os.rename(root, target)
            return name
        raise UpdateError(f"too many copies of {version} in {releases()}")
    except OSError as e:
        raise UpdateError(f"could not unpack {version}: {e}")
    finally:
        shutil.rmtree(partial, ignore_errors=True)


def _digest(root: Path) -> str:
    try:
        return (root / DIGEST_FILE).read_text(encoding="utf-8")
    except OSError:
        return ""


# ── switching ────────────────────────────────────────────────────────────────

def point(link: Path, version: str) -> None:
    """Swap a link in one rename."""
    tmp = link.with_name(f".{link.name}.{os.getpid()}")
    try:
        os.symlink(os.path.join("releases", version), tmp)
        os.replace(tmp, link)
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)


def same_file(a: Path, b: Path) -> bool:
    try:
        return b.is_file() and sha256(a) == sha256(b)
    except OSError:
        return False


def stage_binaries(root: Path) -> List[Tuple[Path, Path]]:
    """Copies beside the live binaries, so the copy that can fail is made before
    `current` moves and the swap after it is a rename."""
    out = []
    try:
        bin_dir().mkdir(parents=True, exist_ok=True)
        for src, name in [(root / "bin" / b, b) for b in BINARIES] + [(root / "scripts" / "agentm_update.py", "agentm-update")]:
            tmp = bin_dir() / f".{name}.new-{os.getpid()}"
            out.append((tmp, bin_dir() / name))
            shutil.copyfile(src, tmp)
            tmp.chmod(0o755)
    except OSError as e:
        for tmp, _ in out:
            tmp.unlink(missing_ok=True)
        raise UpdateError(f"could not copy the binaries: {e}")
    return out


def activate(name: str, folder: Optional[Path] = None) -> List[str]:
    """Make a staged, healthy release the installed one. Returns what did not finish."""
    root, version = releases() / name, version_in(name)
    trigger = runner_trigger()
    if trigger is not None:
        check_move(root, trigger)
    before = pointed_at(current())
    pending = share() / ".previous-pending"  # so a run that cannot record it is finished by the next
    binaries = stage_binaries(root)
    daemon_changed = any(final.name == "agentmd" and not same_file(tmp, final) for tmp, final in binaries)
    try:
        if before is not None and before != name:
            pending.write_text(before, encoding="utf-8")
        point(current(), name)
    except OSError as e:
        for tmp, _ in binaries:
            tmp.unlink(missing_ok=True)
        raise UpdateError(f"could not point current at {version}: {e}")
    say(f"current is {version}")

    # `current` has moved: from here a failure is named, and nothing stops the rest.
    problems: List[str] = []

    def step(what: str, fn, *args):
        try:
            return fn(*args)
        except (OSError, UpdateError, ValueError) as e:
            problems.append(f"{what}: {e}")
            return None

    def record_previous() -> None:
        if pending.exists():
            old = pending.read_text(encoding="utf-8")
            if old != name:  # a switch that failed left `current` where it was
                point(share() / "previous", old)
            pending.unlink()

    step("the release to roll back to was not recorded", record_previous)
    for tmp, final in binaries:
        step(f"{final} was not replaced", os.replace, tmp, final)
        tmp.unlink(missing_ok=True)
    step("the installed version was not recorded", record_version, version, problems)
    step("the memory folder", memory_folder, folder)
    claude = step("the Claude plugin", claude_plugin, problems)
    agy_ok = step("the Antigravity plugin", agy_plugin, version, problems)
    step("the older install", retire_old_install, root, claude, bool(agy_ok), problems)
    step("the memory daemon", ensure_service, daemon_changed, problems)
    step("the runner", move_runner, trigger, problems)
    step("the hosts' context", refresh_context, problems)
    step("older releases", prune)
    return problems


def prune() -> None:
    """Keep the running release, the one before it, and the newest of the rest."""
    kept = {v for v in (pointed_at(current()), pointed_at(share() / "previous")) if v}
    for p in [*releases().glob(".*.partial-*"), *share().glob(".download-*")]:  # a killed run's; the lock is held
        shutil.rmtree(p, ignore_errors=True)
    found = sorted((p for p in releases().iterdir() if p.is_dir() and _FOLDER.fullmatch(p.name)),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    for p in found:
        if p.name not in kept and len(kept) < KEEP:
            kept.add(p.name)
    for p in found:
        if p.name not in kept:
            shutil.rmtree(p, ignore_errors=True)


def record_version(version: str, problems: List[str]) -> None:
    """The installed version, in the install config other tools read."""
    path = claude_prefix() / ".agentm-config.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
            "schema_version": 2, "mode": "release"}
        if not isinstance(data, dict):
            raise ValueError("not an object")
        data["harness_version"] = f"v{version}"
        for retired in ("source_clones", "installer_source"):  # clone-path-ok: drops the records task 211 retired
            data.pop(retired, None)
        write_json(Path(os.path.realpath(path)), data)  # a link to a dotfiles repo keeps being one
    except (OSError, ValueError) as e:
        problems.append(f"{path}: {e}")


def write_json(path: Path, data: dict) -> None:
    """Replace a JSON file whole, keeping its mode."""
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, indent=2) + "\n")
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


# ── Claude Code ──────────────────────────────────────────────────────────────

def claude_row() -> Optional[dict]:
    r = run(["claude", "plugin", "list", "--json"])
    try:
        return next((p for p in json.loads(r.stdout)
                     if p.get("id") == "agentm@agentm" and p.get("scope", "user") == "user"), None)
    except (ValueError, AttributeError, TypeError):
        return None


def claude_plugin(problems: List[str]) -> Optional[str]:
    """Install the plugin through `current`. "on" when Claude runs it, "off" when
    the operator has it disabled, None when it is not there."""
    if not shutil.which("claude"):
        say("Claude Code: skipped, `claude` is not on PATH")
        return None
    market = current() / "claude"
    if claude_row() is None:
        added = run(["claude", "plugin", "marketplace", "add", market])
        got = run(["claude", "plugin", "install", "agentm@agentm"])
        if got.returncode != 0:
            problems.append("the Claude plugin was not installed: "
                            + last_line(got if added.returncode == 0 else added))
            return None
    else:
        # It is read through `current`; this only refreshes the recorded version.
        run(["claude", "plugin", "update", "agentm@agentm"])
    row = claude_row()
    if row is None:
        problems.append("Claude does not list agentm@agentm after installing it")
        return None
    folder = row.get("readFromFolder")
    # Through the link, whichever way this machine spells the home directory.
    if folder and Path(folder) not in (market / "agentm", Path(os.path.realpath(share())) / "current" / "claude" / "agentm"):
        problems.append(f"Claude reads agentm@agentm from {folder}, not {market / 'agentm'}")
        return None
    on = row.get("enabled", True) is not False
    say("Claude Code: plugin agentm@agentm" + ("" if on else " (disabled)"))
    return "on" if on else "off"


# Hooks agentm shipped and no longer does. The plugin has no copy to name them,
# so an older install's copy and settings.json entry would otherwise stay:
# memory-reflect-idle's last job, clearing session markers nothing has written
# since task 199, ended with it on 2026-12-12. A folder of one of these names is
# agentm's by the same test as any hook's (its hook.md and script).
_RETIRED_HOOKS = ("memory-reflect-idle",)


def hook_names(root: Path) -> List[str]:
    hooks = root / "claude" / "agentm" / "hooks"
    return sorted(p.name for p in hooks.iterdir() if p.is_dir() and p.name != "lib")


def old_hook_command(command: object, names: List[str]) -> bool:
    """Whether a settings entry is one an earlier agentm install merged."""
    return isinstance(command, str) and any(
        re.search(rf"\.claude/hooks/(?:{re.escape(n)}/)?{re.escape(n)}\.sh\b", command)
        or re.search(rf"{re.escape(str(claude_prefix()))}/hooks/{re.escape(n)}/{re.escape(n)}\.sh\b", command)
        for n in names)


def without_old_hooks(settings: dict, names: List[str]) -> Tuple[dict, int]:
    """settings.json without agentm's own hook entries, and how many went."""
    gone = 0
    events = {}
    for event, groups in (settings.get("hooks") or {}).items():
        kept = []
        for g in groups if isinstance(groups, list) else [groups]:
            hooks = g.get("hooks") if isinstance(g, dict) else None
            if not isinstance(hooks, list):
                kept.append(g)
                continue
            left = [h for h in hooks if not old_hook_command(h.get("command") if isinstance(h, dict) else None, names)]
            gone += len(hooks) - len(left)
            if left or not hooks:
                kept.append(dict(g, hooks=left))
        if kept:
            events[event] = kept
    out = dict(settings)
    if gone:
        out["hooks"] = events
        if not events:
            del out["hooks"]
    return out, gone


# Agents agentm shipped and no longer does. A plain file of one of these names
# is agentm's only when it carries every marker each version of it carried;
# with no copy left in the plugin to compare, a looser test would take an agent
# the operator wrote and named the same.
_RETIRED_AGENTS = {"adapt-evaluator.md": ("name: adapt-evaluator", "adapt_skills.py")}


def _ours(path: Path, plugin: Path) -> bool:
    """A file of agentm's that an older install put in ~/.claude, and not one of
    the operator's with its name."""
    if path.is_symlink():
        target = os.readlink(path)
        return any(part in target for part in ("/harness/", "/adapters/claude-code/", "/templates/scripts/"))
    markers = _RETIRED_AGENTS.get(path.name) if path.parent.name == "agents" else None
    if markers is not None:
        try:
            body = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return False
        return all(m in body for m in markers)
    if path.parent.name == "hooks":
        if path.name == "lib":
            known = {p.name for p in (plugin / "hooks" / "lib").iterdir()} | {"__pycache__"}
            return path.is_dir() and {p.name for p in path.iterdir()} <= known
        return (path / "hook.md").is_file() and (path / f"{path.name}.sh").is_file()
    if path.parent.name == "scripts":
        return path.is_file() and "harness is pulling its weight" in path.read_text(encoding="utf-8", errors="replace")
    text = path / "SKILL.md" if path.is_dir() else path
    try:
        body = text.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return "agentm" in body or "MemoryVault" in body


def retire_old_install(root: Path, claude: Optional[str], agy_ok: bool, problems: List[str]) -> None:
    """Take an older install's entries out of ~/.claude, into ~/.agentm/backups,
    once what replaces each of them runs."""
    prefix = claude_prefix()
    names = hook_names(root) + list(_RETIRED_HOOKS)
    plugin = root / "claude" / "agentm"
    backup = Path.home() / ".agentm" / "backups" / time.strftime("package-install-%Y%m%dT%H%M%S")
    settings = prefix / "settings.json"
    try:
        if settings.is_file():
            data = json.loads(settings.read_text(encoding="utf-8"))
            new, gone = without_old_hooks(data, names)
            if gone and claude != "on":
                problems.append("the older install's hooks were left in settings.json: the Claude plugin is "
                                + ("disabled (claude plugin enable agentm@agentm)" if claude == "off" else "not installed"))
                return
            if gone:
                backup.mkdir(parents=True, exist_ok=True)
                shutil.copy2(settings, backup / "settings.json")
                # A settings.json that is a link (a dotfiles repo's) keeps being one.
                write_json(Path(os.path.realpath(settings)), new)
                say(f"took {gone} hook entries out of settings.json")
    except (OSError, ValueError, AttributeError) as e:
        problems.append(f"{settings}: {e}; its old hook entries would run beside the plugin's")
        return

    if claude != "on":
        return
    old = [prefix / "skills" / p.name for p in (plugin / "skills").iterdir()]
    # The plugin carries no agent since the adapt-evaluator retired with skill
    # discovery (GH #840); an older install's link to it is still taken out.
    agents = {p.name for p in (plugin / "agents").iterdir()} if (plugin / "agents").is_dir() else set()
    old += [prefix / "agents" / n for n in sorted(agents | set(_RETIRED_AGENTS))]
    old.append(prefix / "scripts" / "telemetry.sh")
    hooks = [prefix / "hooks" / n for n in names + ["lib"]]
    if agy_ok:
        old += hooks
    elif any(os.path.lexists(p) for p in hooks):
        problems.append(f"{prefix / 'hooks'} was left in place: the Antigravity plugin still runs it")
    moved = 0
    for p in old:
        if not os.path.lexists(p) or not _ours(p, plugin):
            continue
        dest = backup / p.parent.name / p.name
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if p.is_symlink():  # a link moves as a link
                os.symlink(os.readlink(p), dest)
                os.unlink(p)
            else:
                os.rename(p, dest)
            moved += 1
        except OSError as e:
            problems.append(f"{p}: {e}")
    if moved:
        say(f"moved {moved} older agentm files from {prefix} to {backup}")


# ── Antigravity ──────────────────────────────────────────────────────────────

def agy_present() -> bool:
    return (Path.home() / ".gemini").is_dir() and shutil.which("agy") is not None


def agy_plugin(version: str, problems: List[str]) -> bool:
    """Rebuild the Antigravity plugin on `current`. True when nothing of
    Antigravity's runs the hooks an older install left."""
    gemini = Path.home() / ".gemini"
    if not agy_present():
        for pattern in ("plugins/agentm", "*/plugins/agentm", "*/*/plugins/agentm"):
            for p in gemini.glob(f"{pattern}/hooks.json"):
                if ".claude/hooks" in p.read_text(encoding="utf-8", errors="replace"):
                    problems.append(f"the Antigravity plugin at {p.parent} was not rebuilt: `agy` is not on PATH")
                    return False
        return True
    with tempfile.TemporaryDirectory(prefix="agentm-agy-") as tmp:
        out = Path(tmp) / "agentm"
        r = run([sys.executable, current() / "scripts" / "emit_agy_hooks.py", "--prefix", current() / "claude" / "agentm",
                 "--out", out, "--version", version])
        if r.returncode == 0:
            r = run(["agy", "plugin", "install", out])
    if r.returncode != 0:
        problems.append(f"the Antigravity plugin was not installed: {last_line(r)}")
        return False
    say("Antigravity: plugin agentm")
    return True


def refresh_context(problems: List[str]) -> None:
    """What install.sh also keeps fresh: Antigravity's global rules, the vault's
    save-time check, and the memory tools' registration with each host."""
    scripts = current() / "scripts"
    if (Path.home() / ".gemini").is_dir():
        r = run([sys.executable, scripts / "payload_render.py", "--write", "--gemini-only"])
        if r.returncode != 0:
            problems.append(f"~/.gemini/GEMINI.md was not refreshed: {last_line(r)}")
    r = run([sys.executable, scripts / "vault_note_check.py", "--install"])
    if r.returncode != 0:
        problems.append(f"the vault's save-time check was not installed: {last_line(r)}")
    url = f"http://127.0.0.1:{daemon_port()}"
    if not answers(f"{url}/health"):
        return
    if shutil.which("claude"):
        got = run(["claude", "mcp", "get", "agentmemory"])
        if f"{url}/mcp" not in got.stdout:
            if got.returncode == 0:  # registered at another address: a port that changed
                run(["claude", "mcp", "remove", "--scope", "user", "agentmemory"])
            r = run(["claude", "mcp", "add", "--scope", "user", "--transport", "http", "agentmemory", f"{url}/mcp"])
            if r.returncode != 0:
                problems.append(f"the memory tools were not registered with claude: {last_line(r)}")
    if agy_present():
        r = run(["agy", "mcp", "add", "agentmemory", f"{url}/mcp"])  # adds or updates
        if r.returncode != 0:
            problems.append(f"the memory tools were not registered with agy: {last_line(r)}")


def unregister_tools(problems: List[str]) -> None:
    """Take the memory tools' registration out of Claude Code and Antigravity.
    Uninstall calls it."""
    if shutil.which("claude") and run(["claude", "mcp", "get", "agentmemory"]).returncode == 0:
        r = run(["claude", "mcp", "remove", "--scope", "user", "agentmemory"])
        if r.returncode != 0:
            problems.append(f"the memory tools are still registered with claude: {last_line(r)}")
    if agy_present() and "agentmemory" in run(["agy", "mcp", "list"]).stdout:
        r = run(["agy", "mcp", "remove", "agentmemory"])
        if r.returncode != 0:
            problems.append(f"the memory tools are still registered with agy: {last_line(r)}")


# ── the memory folder ────────────────────────────────────────────────────────

def config_value(field: str) -> str:
    r = run([sys.executable, current() / "scripts" / "agentm_config.py", "--get", field])
    return r.stdout.strip() if r.returncode == 0 else ""


def memory_folder(chosen: Optional[Path]) -> None:
    """Name a memory folder where nothing names one. An existing setting stays."""
    held = config_value("vault_path")
    backend = config_value("storage.backend")
    if held or backend not in ("", "vault"):
        if chosen is not None and chosen != Path(held or "."):
            say(f"the memory folder stays {held or backend}: --memory-folder changes no existing setting "
                f"(agentm_config.py --vault-path does)")
        return
    folder = chosen or Path.home() / MEMORY_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    config = [sys.executable, current() / "scripts" / "agentm_config.py"]
    r = run([*config, "--vault-path", folder])
    if r.returncode != 0:
        raise UpdateError(f"{folder} was not set: {last_line(r)}")
    # --vault-path also makes the storage backend `vault`, which needs crickets'
    # obsidian-vault plugin: without it every plan lookup refuses to run. The
    # daemon needs only the folder, so a backend nobody chose stays unchosen.
    if not backend:
        r = run([*config, "--unset", "storage.backend"])
        if r.returncode != 0:
            raise UpdateError(f"storage.backend was not cleared: {last_line(r)}")
    say(f"memory folder: {folder}")


# ── launchd ──────────────────────────────────────────────────────────────────

def launchctl(*argv: str) -> subprocess.CompletedProcess:
    return run([os.environ.get("AGENTM_LAUNCHCTL", "launchctl"), *argv])


def domain(label: str = "") -> str:
    return f"gui/{os.getuid()}" + (f"/{label}" if label else "")


def plist(label: str) -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"


def on_mac() -> bool:
    return platform.system() == "Darwin"


def daemon_port() -> int:
    r = run([sys.executable, current() / "scripts" / "agentm_config.py", "--get", "daemon.port"])
    out = r.stdout.strip()
    return int(out) if out.isdigit() else 7821


def answers(url: str) -> bool:
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=2) as r:
            return r.status == 200
    except (OSError, ValueError):
        return False


def service_manager() -> Optional[str]:
    """launchd, systemd, or None for a machine whose daemon its owner runs."""
    chosen = os.environ.get("AGENTM_SERVICE_MANAGER", "")
    if chosen in ("launchd", "systemd"):
        return chosen
    if chosen == "none":
        return None
    if chosen:
        raise ValueError(f"AGENTM_SERVICE_MANAGER={chosen} is not launchd, systemd or none")
    if on_mac():
        return "launchd"
    if platform.system() == "Linux" and shutil.which(os.environ.get("AGENTM_SYSTEMCTL") or "systemctl"):
        return "systemd"
    return None


def systemctl(*argv: str) -> subprocess.CompletedProcess:
    return run([os.environ.get("AGENTM_SYSTEMCTL") or "systemctl", "--user", *argv])


def unit_path() -> Path:
    config = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(config) / "systemd" / "user" / DAEMON_UNIT


def daemon_job() -> dict:
    """The launchd agent, as a clone's install.sh --daemon writes it."""
    log = str(Path.home() / "Library" / "Logs" / "agentm" / "daemon.log")
    return {"Label": DAEMON_LABEL, "ProgramArguments": [str(bin_dir() / "agentmd"), "serve"],
            "EnvironmentVariables": {"PATH": f"/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:{bin_dir()}"},
            "RunAtLoad": True, "KeepAlive": True, "ProcessType": "Standard", "ThrottleInterval": 10,
            "StandardOutPath": log, "StandardErrorPath": log}


def launchd_service(changed: bool) -> Optional[str]:
    path = plist(DAEMON_LABEL)
    if not path.exists():  # one that is there is the operator's, and stays as it is
        path.parent.mkdir(parents=True, exist_ok=True)
        (Path.home() / "Library" / "Logs" / "agentm").mkdir(parents=True, exist_ok=True)
        path.write_bytes(plistlib.dumps(daemon_job()))
        say(f"wrote {path}")
    if launchctl("print", domain(DAEMON_LABEL)).returncode != 0:
        # bootout returns before the job is gone, so one refusal is not the answer.
        for _ in range(5):
            if (launchctl("bootstrap", domain(), str(path)).returncode == 0
                    or launchctl("print", domain(DAEMON_LABEL)).returncode == 0):
                break
            time.sleep(1)
        else:
            raise UpdateError(f"its launchd job did not load: launchctl bootstrap {domain()} {path}")
        launchctl("kickstart", domain(DAEMON_LABEL))  # a loaded job launchd has not spawned yet
        return "started"
    if changed:
        r = launchctl("kickstart", "-k", domain(DAEMON_LABEL))
        if r.returncode != 0:
            raise UpdateError(f"it was not restarted: {last_line(r)}")
        return "restarted"
    return None


def systemd_service(changed: bool) -> Optional[str]:
    unit = unit_path()
    if not unit.exists():  # one that is there is the operator's, and stays as it is
        unit.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(current() / "templates" / "services" / DAEMON_UNIT, unit)
        say(f"wrote {unit}")
        r = systemctl("daemon-reload")
        if r.returncode != 0:
            raise UpdateError(f"systemd did not read {unit}: {last_line(r)} (is a systemd user manager running?)")
    if systemctl("is-enabled", "--quiet", DAEMON_UNIT).returncode != 0:
        r = systemctl("enable", DAEMON_UNIT)
        if r.returncode != 0:
            raise UpdateError(f"systemctl --user enable {DAEMON_UNIT}: {last_line(r)}")
    if systemctl("is-active", "--quiet", DAEMON_UNIT).returncode != 0:
        r = systemctl("start", DAEMON_UNIT)
        if r.returncode != 0:
            raise UpdateError(f"systemctl --user start {DAEMON_UNIT}: {last_line(r)}")
        return "started"
    if changed:
        r = systemctl("restart", DAEMON_UNIT)
        if r.returncode != 0:
            raise UpdateError(f"systemctl --user restart {DAEMON_UNIT}: {last_line(r)}")
        return "restarted"
    return None


def ensure_service(changed: bool, problems: List[str]) -> None:
    """The memory daemon as a login service, running the binary just installed."""
    manager = service_manager()
    if manager is None:
        say("no login service here for the memory daemon: run `agentmd serve` yourself")
        return
    did = (launchd_service if manager == "launchd" else systemd_service)(changed)
    url = f"http://127.0.0.1:{daemon_port()}/health"
    deadline = time.time() + float(os.environ.get("AGENTM_DAEMON_HEALTH_TIMEOUT", "45"))
    while not answers(url):
        if time.time() > deadline:
            problems.append(f"the memory daemon does not answer on {url}")
            return
        time.sleep(0.5)
    say(f"memory daemon {did or 'running'} ({manager})")


# launchd's jobs and the systemd user manager are the login user's, not this
# HOME's. A job is stopped only when the one loaded is this HOME's own file: a
# scratch HOME's uninstall must never stop the machine's own daemon.

def loaded_from(label: str) -> Optional[str]:
    """"here" when launchd runs this HOME's agent file for `label`, "elsewhere"
    when it runs another, None when no job of that name is loaded."""
    r = launchctl("print", domain(label))
    if r.returncode != 0:
        return None
    m = re.search(r"^\s*path = (.+)$", r.stdout, re.M)
    return "here" if m and os.path.realpath(m.group(1).strip()) == os.path.realpath(plist(label)) else "elsewhere"


def unload_launchd(label: str, what: str, problems: List[str]) -> None:
    """Unload this HOME's job for `label` and delete its agent file."""
    path = plist(label)
    if not path.exists():
        return
    whose = loaded_from(label)
    if whose == "here":
        r = launchctl("bootout", domain(label))
        if r.returncode != 0:
            problems.append(f"{what}'s launchd job did not unload: {last_line(r)}")
            return
    elif whose == "elsewhere":
        say(f"{label} is loaded from another file than {path}; that job stays loaded")
    path.unlink()
    say(f"removed {path}")


def disable_systemd(files: List[Path], problems: List[str]) -> None:
    """Stop and disable the first of `files`, this HOME's units, and delete them all."""
    files = [f for f in files if f.exists()]
    if not files:
        return
    r = systemctl("show", "-p", "FragmentPath", "--value", files[0].name)
    loaded = r.stdout.strip() if r.returncode == 0 else ""
    mine = bool(loaded) and os.path.realpath(loaded) == os.path.realpath(files[0])
    if mine:
        r = systemctl("disable", "--now", files[0].name)
        if r.returncode != 0:
            problems.append(f"systemctl --user disable --now {files[0].name}: {last_line(r)}")
            return
    elif loaded:
        say(f"{files[0].name} runs from {loaded}, not {files[0]}; that unit stays")
    for f in files:
        f.unlink()
        say(f"removed {f}")
    if mine:
        systemctl("daemon-reload")


def remove_service(problems: List[str]) -> None:
    """Stop the memory daemon's login service and delete what ensure_service
    wrote. Uninstall calls it."""
    manager = service_manager()
    if manager == "launchd":
        unload_launchd(DAEMON_LABEL, "the memory daemon", problems)
    elif manager == "systemd":
        disable_systemd([unit_path()], problems)


class Trigger:
    """The runner's launchd job, when it runs a tree other than `current`."""

    def __init__(self, path: Path, data: dict, index: int) -> None:
        self.path, self.data, self.index = path, data, index

    @property
    def tree(self) -> Path:
        return Path(self.data["ProgramArguments"][self.index][:-len(RUNNER_SCRIPT)].rstrip("/"))


def runner_trigger() -> Optional[Trigger]:
    """None when there is no runner job, or it already runs `current`."""
    path = plist(RUNNER_LABEL)
    if not on_mac() or not path.is_file():
        return None
    try:
        data = plistlib.loads(path.read_bytes())
        argv = data["ProgramArguments"]
        index = next(i for i, a in enumerate(argv) if str(a).endswith("/" + RUNNER_SCRIPT))
    except (OSError, ValueError, KeyError, TypeError, StopIteration, plistlib.InvalidFileException):
        raise UpdateError(f"{path} does not run {RUNNER_SCRIPT}; fix or remove it first")
    if Path(argv[index]) == current() / RUNNER_SCRIPT:
        return None
    return Trigger(path, data, index)


def migrate(root: Path, trigger: Optional[Trigger], *argv: str) -> subprocess.CompletedProcess:
    env = child_env()
    if trigger is not None:
        # The launchd job's own places, whatever this shell has set.
        for name in ("XDG_CACHE_HOME", "AGENTM_RUNNER_HOME"):
            env.pop(name, None)
        env.update({k: str(v) for k, v in trigger.data.get("EnvironmentVariables", {}).items()
                    if k in ("XDG_CACHE_HOME", "AGENTM_RUNNER_HOME")})
        argv += ("--from", str(trigger.tree))
    return run(["bash", root / RUNNER_SCRIPT, "migrate", *argv], env=env)


def check_move(root: Path, trigger: Trigger) -> None:
    """Before anything switches: would the jobs move, with no cycle in the middle?"""
    if re.search(r"^\s*state = running$", launchctl("print", domain(RUNNER_LABEL)).stdout, re.M):
        raise UpdateError("a runner cycle is running; run this again when it has finished")
    r = migrate(root, trigger, "--check")
    if r.returncode != 0:
        raise UpdateError(f"the runner's jobs cannot move now: {last_line(r)}")


def move_runner(trigger: Optional[Trigger], problems: List[str]) -> None:
    """Move the jobs out of the tree the trigger ran, then point it at `current`.
    Its job is stopped first, so no cycle starts in the middle, and goes back as
    it was if the jobs do not move."""
    stopped = share() / ".runner-stopped"  # so a run that was cut short loads it again
    if trigger is None:
        r = migrate(current(), None)
        if r.returncode != 0:
            problems.append(f"the runner's jobs did not move: {last_line(r)}")
        if stopped.exists():
            load_runner(stopped, problems)
        return
    # Minutes may have passed since the first look.
    check_move(current(), trigger)
    if launchctl("print", domain(RUNNER_LABEL)).returncode == 0:
        stopped.touch()
        launchctl("bootout", domain(RUNNER_LABEL))
        for _ in range(60):
            if launchctl("print", domain(RUNNER_LABEL)).returncode != 0:
                break
            time.sleep(0.5)
    r = migrate(current(), trigger)
    if r.returncode != 0:
        problems.append(f"the runner's jobs did not move, so it still runs {trigger.tree}: {last_line(r)}")
    else:
        try:
            new = dict(trigger.data, ProgramArguments=list(trigger.data["ProgramArguments"]))
            new["ProgramArguments"][trigger.index] = str(current() / RUNNER_SCRIPT)
            tmp = trigger.path.with_suffix(".new")
            tmp.write_bytes(plistlib.dumps(new))
            os.replace(tmp, trigger.path)
            say("the runner's launchd job runs current")
        except OSError as e:
            problems.append(f"{trigger.path}: {e}")
    if stopped.exists():
        load_runner(stopped, problems)


def load_runner(stopped: Path, problems: List[str]) -> None:
    path = plist(RUNNER_LABEL)
    for _ in range(5):
        if (launchctl("bootstrap", domain(), str(path)).returncode == 0
                or launchctl("print", domain(RUNNER_LABEL)).returncode == 0):
            stopped.unlink()
            return
        time.sleep(1)
    problems.append(f"the runner's launchd job did not load again: launchctl bootstrap {domain()} {path}")


# ── uninstall ────────────────────────────────────────────────────────────────

RUNNER_UNITS = ("agentm-runner.timer", "agentm-runner.service")
CRON_TAIL = ".local/share/agentm/current/scripts/agentm-runner.sh"
# Inside ~/.agentm and never agentm's to remove: the device-local storage
# backend's notes, and a Drive-backed vault's git folder.
AGENTM_KEPT = ("memory", "vault-git")
GEMINI_SECTION = re.compile(r"\n*<!-- AGENTMEMORY:BEGIN.*?<!-- AGENTMEMORY:END -->\n?", re.S)


def config_path() -> Path:
    return claude_prefix() / ".agentm-config.json"


def memory_folders() -> List[Path]:
    """Every folder that may hold the memory, resolved. Nothing under one of
    them is removed, and nothing that holds one."""
    found = [Path.home() / MEMORY_FOLDER, *(Path.home() / ".agentm" / k for k in AGENTM_KEPT)]
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
        found += [Path(os.path.expanduser(data[k])) for k in ("plugins.obsidian-vault.vault_path", "vault_path")
                  if isinstance(data, dict) and isinstance(data.get(k), str) and data[k]]
    except (OSError, ValueError):
        pass
    found += [Path(os.path.expanduser(os.environ[k])) for k in ("MEMORY_ROOT", "MEMORY_VAULT_PATH",
                                                                 "AGENTM_DEVICE_LOCAL_ROOT") if os.environ.get(k)]
    return [Path(os.path.realpath(p)) for p in found]


def holds_memory(target: Path, memory: List[Path]) -> Optional[Path]:
    """The memory folder `target` is, holds or sits in, or None."""
    t = os.path.realpath(target)
    for m in memory:
        if os.path.commonpath([t, str(m)]) in (t, str(m)):
            return m
    return None


def remove_path(path: Path, memory: List[Path], problems: List[str]) -> bool:
    """Delete a file, link or folder of agentm's. A link goes, never what it names."""
    if not os.path.lexists(path):
        return False
    if not path.is_symlink():
        kept = holds_memory(path, memory)
        if kept is not None:
            problems.append(f"{path} was left in place: it is, holds or sits in the memory folder {kept}")
            return False
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
    except OSError as e:
        problems.append(f"{path}: {e}")
        return False
    say(f"removed {path}")
    return True


def remove_claude_plugin(problems: List[str]) -> None:
    """The plugin and the marketplace the install added, through Claude's own CLI.
    One that reads from somewhere other than this install is someone else's."""
    if not shutil.which("claude"):
        return
    r = run(["claude", "plugin", "marketplace", "list", "--json"])
    try:
        market = next((m for m in json.loads(r.stdout) if m.get("name") == "agentm"), None)
    except (ValueError, AttributeError, TypeError):
        market = None
    if market is None:
        if claude_row() is not None:
            problems.append("Claude has agentm@agentm but no agentm marketplace; remove it with "
                            "`claude plugin uninstall agentm@agentm`")
        return
    where = os.path.realpath(market.get("path") or market.get("installLocation") or "")
    if os.path.commonpath([where, os.path.realpath(share())]) != os.path.realpath(share()):
        say(f"Claude Code: agentm@agentm comes from {where}, not this install; left as it is")
        return
    if claude_row() is not None:
        r = run(["claude", "plugin", "uninstall", "--scope", "user", "agentm@agentm"])
        if r.returncode != 0:
            problems.append(f"the Claude plugin was not uninstalled: {last_line(r)}")
            return
    r = run(["claude", "plugin", "marketplace", "remove", "agentm"])
    if r.returncode != 0:
        problems.append(f"the agentm marketplace was not removed from Claude: {last_line(r)}")
        return
    say("Claude Code: plugin agentm@agentm and its marketplace removed")


def claude_copy() -> Optional[Path]:
    """Claude Code's own copy of the plugin, once the plugin is gone from it.
    Claude keeps the copy for the sessions still open, marks it, and clears it
    in a later sweep. None while Claude still has an agentm plugin or
    marketplace, whoever's: that copy is in use. The folder is the marketplace's,
    so it holds every plugin installed from one named agentm. None when Claude
    can't be asked, or would answer for another settings folder than this one."""
    copy = claude_prefix() / "plugins" / "cache" / "agentm"
    if not copy.is_dir() or not shutil.which("claude"):
        return None
    elsewhere = os.environ.get("CLAUDE_CONFIG_DIR")
    if elsewhere and os.path.realpath(os.path.expanduser(elsewhere)) != os.path.realpath(claude_prefix()):
        return None
    r = run(["claude", "plugin", "marketplace", "list", "--json"])
    try:
        if r.returncode != 0 or any(m.get("name") == "agentm" for m in json.loads(r.stdout)):
            return None
    except (ValueError, AttributeError, TypeError):
        return None
    r = run(["claude", "plugin", "list", "--json"])
    try:
        if r.returncode != 0 or any(str(p.get("id", "")).endswith("@agentm") for p in json.loads(r.stdout)):
            return None
    except (ValueError, AttributeError, TypeError):
        return None
    return copy


def remove_agy_plugin(problems: List[str]) -> None:
    gemini = Path.home() / ".gemini"
    if agy_present():
        r = run(["agy", "plugin", "list", "--json"])
        try:
            listed = any(p.get("name") == "agentm" for p in json.loads(r.stdout))
        except (ValueError, AttributeError, TypeError):
            listed = False
        if listed:
            r = run(["agy", "plugin", "uninstall", "agentm"])
            if r.returncode != 0:
                problems.append(f"the Antigravity plugin was not uninstalled: {last_line(r)}")
            else:
                say("Antigravity: plugin agentm removed")
    elif gemini.is_dir() and any(True for pattern in ("plugins", "*/plugins", "*/*/plugins")
                                     for _ in gemini.glob(f"{pattern}/agentm")):
        problems.append("the Antigravity plugin was left in place: `agy` is not on PATH (agy plugin uninstall agentm)")
    rules = gemini / "GEMINI.md"
    try:
        text = rules.read_text(encoding="utf-8")
    except OSError:
        return
    left = GEMINI_SECTION.sub("\n\n", text).strip("\n")
    if left == text.strip("\n"):
        return
    try:
        if left.strip():
            rules.write_text(left + "\n", encoding="utf-8")
        else:
            rules.unlink()
    except OSError as e:
        problems.append(f"{rules}: {e}")
        return
    say(f"took agentm's section out of {rules}")


def remove_runner(problems: List[str]) -> None:
    """The runner's trigger, set up by hand from templates/triggers: the launchd
    job or the systemd units. A crontab line is said, not edited: crontab is the
    login user's, whichever HOME this runs in."""
    unload_launchd(RUNNER_LABEL, "the runner", problems)
    disable_systemd([unit_path().parent / u for u in RUNNER_UNITS], problems)
    # The template's line spells HOME as $HOME, which is this HOME only when
    # this is the login user's own.
    marks = [str(share() / "current" / "scripts" / "agentm-runner.sh")]
    try:
        if os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir) == os.path.realpath(Path.home()):
            marks += [f"$HOME/{CRON_TAIL}", f"${{HOME}}/{CRON_TAIL}", f"~/{CRON_TAIL}"]
    except KeyError:
        pass
    r = run([os.environ.get("AGENTM_CRONTAB") or "crontab", "-l"])
    if r.returncode == 0 and any(m in l and not l.lstrip().startswith("#")
                                 for l in r.stdout.splitlines() for m in marks):
        say("your crontab still runs agentm-runner.sh: take that line out with `crontab -e`")


def state_paths() -> List[Path]:
    """What agentm writes while it runs: its settings, the runner's jobs and
    state, backups, the daemon's index, logs and caches. In ~/.agentm, all but
    AGENTM_KEPT."""
    home = Path.home()
    kept = home / ".agentm"
    out = [config_path(), *(p for p in (sorted(kept.iterdir()) if kept.is_dir() else []) if p.name not in AGENTM_KEPT),
           home / ".local" / "state" / "agentm", home / ".cache" / "agentm"]
    for var, leaf in (("XDG_STATE_HOME", "agentm"), ("XDG_CACHE_HOME", "agentm")):
        if os.environ.get(var):
            out.append(Path(os.environ[var]) / leaf)
    if on_mac():
        out += [home / "Library" / "Application Support" / "agentm", home / "Library" / "Logs" / "agentm"]
    return list(dict.fromkeys(out))


def uninstall(purge: bool) -> List[str]:
    """Remove what an install put down; with `purge`, what agentm wrote since.
    The memory folder stays, always."""
    if os.environ.get("AGENTM_INSTALL_PREFIX"):
        raise UpdateError("AGENTM_INSTALL_PREFIX is set; unset it to uninstall the release")
    problems: List[str] = []
    memory = memory_folders()
    with lock():
        def step(what: str, fn) -> bool:
            before = len(problems)
            try:
                fn(problems)
            except (OSError, ValueError, UpdateError) as e:
                problems.append(f"{what}: {e}")
            return len(problems) == before

        step("the memory tools", unregister_tools)
        step("the Claude plugin", remove_claude_plugin)
        step("the Antigravity plugin", remove_agy_plugin)
        stopped = step("the memory daemon", remove_service)
        stopped = step("the runner", remove_runner) and stopped
        if not stopped:
            # A job still loaded would start a binary or script that is gone, again and again.
            problems.append("the release and its binaries were kept, for the job that is still loaded; "
                            "run agentm-update --uninstall again once it unloads")
            return problems
        for name in (*BINARIES, "agentm-update"):
            remove_path(bin_dir() / name, memory, problems)
        for stale in bin_dir().glob(".*.new-*") if bin_dir().is_dir() else []:
            stale.unlink(missing_ok=True)
        remove_path(share(), memory, problems)
        copy = claude_copy()
        if purge:
            for p in (*state_paths(), *([copy] if copy else [])):
                remove_path(p, memory, problems)
            try:
                (Path.home() / ".agentm").rmdir()  # only once nothing is kept in it
            except OSError:
                pass
    for m in dict.fromkeys(memory):
        if m.is_dir():
            say(f"kept {m}")
    if not purge:
        left = [p for p in state_paths() if os.path.lexists(p)]
        if left:
            say("kept agentm's settings and state (--uninstall --purge removes them): "
                + ", ".join(str(p) for p in left))
        if copy:
            say(f"Claude Code keeps its own copy of the plugin for the sessions still open, and clears it "
                f"later by itself (--uninstall --purge removes it now): {copy}")
    return problems


# ── the command ──────────────────────────────────────────────────────────────

def lock() -> TextIO:
    """Held until it is closed, or the process ends."""
    share().mkdir(parents=True, exist_ok=True)
    fh = open(share() / ".update.lock", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        raise UpdateError("another agentm-update is running")
    return fh


def own_updater(root: Path, version: str) -> Optional[Path]:
    """The agentmd of an unpacked release that is its own updater, or None for a
    release that ships this file. From task 214 on none does, and health() refuses
    their hooks. Raises when neither is there to use."""
    if (root / UPDATER).exists():
        return None
    agentmd = root / "bin" / "agentmd"
    r = run([agentmd, "version"], timeout=30)
    if r.returncode != 0 or f"v{version}" not in r.stdout.split():
        raise UpdateError(f"health check of {version} failed: bin/agentmd version said: {last_line(r)}")
    if run([agentmd, "update", "-h"], timeout=30).returncode != 0:
        raise UpdateError(f"health check of {version} failed: {UPDATER} is missing")
    return agentmd


def hand_over(held: TextIO, agentmd: Path, args: argparse.Namespace, *what: object) -> Union[int, List[str]]:
    """Let a release's own updater do the rest, and give back how it ended. It
    takes the lock this run holds, and makes every check this one would."""
    before = pointed_at(current())
    held.close()
    argv = [agentmd, "update", *what]
    if args.memory_folder is not None:
        argv += ["--memory-folder", args.memory_folder]
    try:
        # HOME by name: Python finds the home without it, and agentmd does not.
        code = subprocess.run([str(a) for a in argv], env=child_env(HOME=str(Path.home()))).returncode
    except OSError as e:
        raise UpdateError(f"{agentmd} does not run: {e}")
    if code >= 0:
        return code
    stopped = f"the new release's updater was stopped by signal {-code}"
    if pointed_at(current()) == before:
        raise UpdateError(stopped)
    return [stopped]


def kept_release(version: str) -> Optional[str]:
    """A healthy copy of `version` already here: the one in use, else the newest.
    One with an updater of its own is left for that to check further."""
    found = [p for p in releases().glob(f"{version}*") if _FOLDER.fullmatch(p.name) and version_in(p.name) == version]
    found.sort(key=lambda p: (p.name == pointed_at(current()), p.stat().st_mtime), reverse=True)
    for p in found:
        try:
            if own_updater(p, version) is None:
                health(p, version)
            return p.name
        except UpdateError as e:
            say(f"{p}: {e}")
    return None


def update(args: argparse.Namespace) -> Union[int, List[str]]:
    """What did not finish, or the exit code of the updater it was handed to."""
    if os.environ.get("AGENTM_INSTALL_PREFIX"):
        raise UpdateError("AGENTM_INSTALL_PREFIX is set, and a release is installed for the whole machine; "
                          "unset it, or try one in a scratch HOME")
    with lock() as held:
        if args.rollback:
            back = pointed_at(share() / "previous")
            if back is None or back == pointed_at(current()) or not (releases() / back).is_dir():
                raise UpdateError("there is no earlier release to go back to")
            agentmd = own_updater(releases() / back, version_in(back))
            if agentmd is not None:
                return hand_over(held, agentmd, args, "--rollback")
            health(releases() / back, version_in(back))
            return activate(back, args.memory_folder)
        if args.version and not args.from_file:
            kept = kept_release(args.version)
            if kept is not None:
                agentmd = own_updater(releases() / kept, args.version)
                if agentmd is not None:
                    return hand_over(held, agentmd, args, "--version", args.version)
                return activate(kept, args.memory_folder)
        with tempfile.TemporaryDirectory(dir=share(), prefix=".download-") as tmp:
            version, package, daemon, sums = obtain(args.version, args.from_file, Path(tmp))
            root = Path(tmp) / "new"  # stage() unpacks its own, for a release that ships this file
            extract(package, root, f"agentm-{version}")
            if not (root / UPDATER).exists():
                extract(daemon, root / "bin", daemon.name[:-len(".tar.gz")], ("agentmd",))
                return hand_over(held, own_updater(root, version), args, "--from", package)
            name = stage(version, package, daemon, sums)
        return activate(name, args.memory_folder)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="agentm-update", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", metavar="X")
    ap.add_argument("--rollback", action="store_true")
    ap.add_argument("--from", dest="from_file", metavar="FILE", type=Path)
    ap.add_argument("--memory-folder", metavar="DIR", type=lambda v: Path(os.path.abspath(os.path.expanduser(v))))
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--purge", action="store_true")
    args = ap.parse_args(argv)
    if args.uninstall and (args.rollback or args.version or args.from_file or args.memory_folder):
        ap.error("--uninstall takes only --purge")
    if args.purge and not args.uninstall:
        ap.error("--purge goes with --uninstall")
    if args.rollback and (args.version or args.from_file):
        ap.error("--rollback takes no release")
    if args.version and not _VERSION.fullmatch(args.version):
        ap.error("--version is a plain X.Y.Z")
    try:
        problems = uninstall(args.purge) if args.uninstall else update(args)
    except (UpdateError, OSError) as e:
        print(f"agentm-update: {e}", file=sys.stderr)
        return 1
    if isinstance(problems, int):  # another updater did it, and said how it went
        return problems
    for p in problems:
        print(f"agentm-update: not finished: {p}", file=sys.stderr)
    return 3 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
