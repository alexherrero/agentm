#!/usr/bin/env python3
"""dev_session.py — try a change live in one folder, on data of its own.

A dev session runs agentm and crickets from working copies in one folder while
every other folder keeps the installed release, and points them at a vault, an
index and a daemon port that are not the live ones. The resolvers refuse the
live values whenever AGENTM_HOME names a working copy (harness_memory.py's
dev-session guard, and its Go twin in daemon/internal/config/devguard.go), so a
mistake here stops instead of writing to the real vault.

    dev_session.py vault scratch|copy --out DIR
        Make a dev vault on its own: `scratch` is a small sample built from the
        test fixtures; `copy` snapshots the live vault without its git history,
        remote or plugin settings. The source is only read.

Stdlib only; Python 3.8+.
"""
from __future__ import annotations

import argparse
import base64
import fnmatch
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SAMPLE = HERE / "fixtures" / "dreaming-parity" / "vault"
MEMORY_ROOT = "agent"

sys.path.insert(0, str(HERE))
import harness_memory  # noqa: E402


class DevSessionError(RuntimeError):
    """A dev-session command could not do what it was asked."""


# ── dev vaults ───────────────────────────────────────────────────────────────

# What a copy leaves behind. `.git` holds the history, the remote and any
# credential in its URL; an Obsidian plugin's settings can hold a token of
# its own. Neither belongs in a dev vault, and the daemon needs neither.
COPY_SKIP = (".git", ".obsidian/plugins", ".trash", ".env", ".env.*")


def _git(vault: Path, *args: str) -> subprocess.CompletedProcess:
    """git in the dev vault only, with this machine's hooks and identity kept
    out: a scratch repository inherits a global core.hooksPath otherwise."""
    return subprocess.run(
        ["git", "-C", str(vault), "-c", "core.hooksPath=" + os.devnull,
         "-c", "user.name=agentm dev", "-c", "user.email=t@example.com",
         "-c", "commit.gpgsign=false", *args],
        capture_output=True, text=True, check=False)


def _init_repo(vault: Path) -> None:
    for args in (("init", "-q"), ("add", "-A"), ("commit", "-q", "--allow-empty", "-m", "dev vault")):
        r = _git(vault, *args)
        if r.returncode != 0:
            raise DevSessionError(f"git {args[0]} in {vault} failed: {r.stderr.strip()}")


def _fresh(out: Path) -> Path:
    out = out.expanduser().absolute()
    if out.exists() and any(out.iterdir()):
        raise DevSessionError(f"{out} is not empty; a dev vault is made in an empty folder")
    live = harness_memory.live_install()
    if live and live["vault"] is not None:
        real = Path(os.path.realpath(out))
        if harness_memory._holds(live["vault"], real) or harness_memory._holds(real, live["vault"]):
            raise DevSessionError(f"{out} overlaps the live vault; pick a folder outside it")
    out.mkdir(parents=True, exist_ok=True)
    return out


def make_scratch_vault(out: Path) -> Path:
    """A small sample vault: the test fixtures' memory tree under `agent/`, a
    projects folder, and a git repository with one commit. Returns the vault
    root; the memory root is `<vault>/agent`."""
    vault = _fresh(out)
    (vault / ".obsidian").mkdir()
    shutil.copytree(SAMPLE, vault / MEMORY_ROOT)
    for d in ("projects", MEMORY_ROOT + "/projects", MEMORY_ROOT + "/desk"):
        (vault / d).mkdir(parents=True, exist_ok=True)
    (vault / "README.md").write_text(
        "# Dev vault\n\nA scratch sample made by `dev_session.py`. Nothing here is live.\n",
        encoding="utf-8")
    _init_repo(vault)
    return vault


def _skipped(rel: str) -> bool:
    return any(rel == p or rel.startswith(p + "/") or fnmatch.fnmatchcase(rel.rsplit("/", 1)[-1], p)
               for p in COPY_SKIP)


def make_copy_vault(source: Path, out: Path) -> Path:
    """A snapshot of `source`: every file but COPY_SKIP's, symlinks kept as
    links, in a new git repository with no remote. `source` is only read."""
    source = source.expanduser().absolute()
    if not source.is_dir():
        raise DevSessionError(f"no vault at {source}")
    vault = _fresh(out)

    def ignore(d: str, names: list) -> set:
        rel_dir = Path(d).relative_to(source).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir + "/"
        return {n for n in names if _skipped(rel_dir + n)}

    shutil.copytree(source, vault, symlinks=True, ignore=ignore, dirs_exist_ok=True)
    _init_repo(vault)
    return vault


def live_vault() -> Path:
    live = harness_memory.live_install()
    if not live or live["vault"] is None:
        raise DevSessionError("no live vault on this machine to copy; use --vault scratch")
    return live["vault"]


def live_memory_root_prefix() -> str:
    live = harness_memory.live_install()
    if not live:
        return MEMORY_ROOT
    try:
        data = json.loads(live["config"].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return MEMORY_ROOT
    raw = data.get("plugins.obsidian-vault.memory_root") if isinstance(data, dict) else None
    return raw.strip().strip("/") if isinstance(raw, str) and raw.strip() else ""


def make_vault(kind: str, out: Path) -> tuple:
    """(vault root, memory-root prefix) for `--vault scratch|copy`."""
    if kind == "scratch":
        return make_scratch_vault(out), MEMORY_ROOT
    if kind == "copy":
        return make_copy_vault(live_vault(), out), live_memory_root_prefix()
    raise DevSessionError(f"--vault is scratch or copy, not {kind}")


# ── the session: one folder's local settings ─────────────────────────────────
#
# Claude Code reads `<folder>/.claude/settings.local.json` for sessions started
# in that folder and nowhere else. `on` uses `claude plugin` in local scope to
# add the dev marketplaces, install the dev plugins and disable the released
# ones there, then adds the session's `env`. Only `claude plugin` commands touch
# ~/.claude/plugins (installed_plugins.json gains local-scope entries and loses
# them again on `off`; its user-scope entries are never changed), and `off`
# writes the settings file back byte for byte, or removes it if there was none.

SETTINGS = Path(".claude") / "settings.local.json"
SESSION_ENV = "AGENTM_DEV_SESSION"
AGENTM_DEV = "agentm-dev"
CRICKETS_DEV = "crickets-dev"
DEV_VERSION = "0.0.0-dev"


def claude_bin() -> str:
    """The `claude` CLI; AGENTM_DEV_CLAUDE names another (the tests' stand-in)."""
    found = os.environ.get("AGENTM_DEV_CLAUDE") or shutil.which("claude")
    if not found:
        raise DevSessionError("the `claude` command is not on PATH")
    return found


MCP_NAME = "agentmemory"


def claude_cmd(folder: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    exe = claude_bin()
    argv = [sys.executable, exe] if exe.endswith(".py") else [exe]
    r = subprocess.run([*argv, *args], cwd=folder, capture_output=True,
                       text=True, stdin=subprocess.DEVNULL, timeout=300)
    if check and r.returncode != 0:
        raise DevSessionError(f"claude {' '.join(args)} failed: {(r.stderr or r.stdout).strip()}")
    return r


def claude(folder: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return claude_cmd(folder, "plugin", *args, check=check)


def plugin_list(folder: Path) -> list:
    r = claude(folder, "list", "--json")
    try:
        data = json.loads(r.stdout)
    except ValueError as e:
        raise DevSessionError(f"claude plugin list --json gave no JSON: {e}")
    return data if isinstance(data, list) else []


def default_data(folder: Path) -> Path:
    import hashlib
    import tempfile
    tag = hashlib.sha256(str(folder).encode("utf-8")).hexdigest()[:8]
    return Path(tempfile.gettempdir()) / "agentm-dev" / f"{folder.name}-{tag}"


def free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _is_tree(p: Path, marker: str) -> bool:
    return (p / marker).exists()


def build_agentm_marketplace(agentm: Path, data: Path) -> Path:
    """The working copy's Claude plugin, built into a marketplace named
    agentm-dev (the released one is `agentm`). Its hooks run the session's own
    agentmd, which `agentmd_binary` builds: a working copy holds none."""
    out = data / "marketplaces" / AGENTM_DEV
    if out.exists():
        shutil.rmtree(out)
    r = subprocess.run([sys.executable, str(agentm / "scripts" / "build_claude_plugin.py"),
                        "--version", DEV_VERSION, "--out", str(out),
                        "--agentmd", (data / "bin" / _exe("agentmd")).as_posix()],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise DevSessionError(f"building the dev agentm plugin failed: {r.stderr.strip()}")
    mf = out / ".claude-plugin" / "marketplace.json"
    m = json.loads(mf.read_text(encoding="utf-8"))
    m["name"] = AGENTM_DEV
    mf.write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")
    return out


def crickets_marketplace(crickets: Path, data: Path) -> tuple:
    """A marketplace named crickets-dev holding a copy of the working copy's
    built plugins (dist/claude-code). Its own name keeps it from replacing the
    released `crickets` marketplace. A copy, not links: Claude refuses a
    marketplace entry that leaves the marketplace's folder. Run `on` again
    after rebuilding dist/ to pick the change up."""
    src = crickets / "dist" / "claude-code"
    manifest = src / ".claude-plugin" / "marketplace.json"
    if not manifest.is_file():
        raise DevSessionError(f"{crickets} has no dist/claude-code marketplace")
    m = json.loads(manifest.read_text(encoding="utf-8"))
    out = data / "marketplaces" / CRICKETS_DEV
    if out.exists():
        shutil.rmtree(out)
    (out / ".claude-plugin").mkdir(parents=True)
    (out / "plugins").mkdir()
    names = []
    for p in m.get("plugins", []):
        name = p["name"]
        shutil.copytree((src / p["source"]).resolve(), out / "plugins" / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        names.append(name)
        p["source"] = f"./plugins/{name}"
    m["name"] = CRICKETS_DEV
    m.pop("renames", None)
    (out / ".claude-plugin" / "marketplace.json").write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")
    return out, names


def write_dev_config(data: Path, vault: Path, prefix: str, port: int) -> Path:
    """The dev session's own kernel config: its vault, index and port, and no
    email, notification or remote settings at all."""
    cfg_dir = data / "prefix"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg = {
        "schema_version": 2,
        "storage.backend": "vault",
        "plugins.obsidian-vault.vault_path": str(vault),
        "daemon.index_path": str(data / "state" / "index.db"),
        "daemon.port": port,
        "plugins.autonomy.notify_enabled": False,
    }
    if prefix:
        cfg["plugins.obsidian-vault.memory_root"] = prefix
    (data / "state").mkdir(parents=True, exist_ok=True)
    (cfg_dir / ".agentm-config.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return cfg_dir


def session_env(data: Path, agentm: Optional[Path], memory_root: Path) -> dict:
    """The session's environment. Every engine-state variable the test suites
    redirect (engine_state_isolation.GOVERNED) is moved here too, so locks,
    caches, the recall ledger and the runner's state stay off the live ones."""
    env = {
        SESSION_ENV: str(data),
        "AGENTM_INSTALL_PREFIX": str(data / "prefix"),
        "AGENTM_STATE_DIR": str(data / "state"),
        "XDG_CACHE_HOME": str(data / "cache"),
        "AGENTM_RECALL_HISTORY": str(data / "cache" / "agentm" / "telemetry" / "recall-history.jsonl"),
        "AGENTM_DEVICE_LOCAL_ROOT": str(data / "device-local"),
        "AGENTM_RUNNER_HOME": str(data / "runner"),
        "MEMORY_ROOT": str(memory_root),
        "MEMORY_VAULT_PATH": str(memory_root),
        # The dev daemon binary first: the hooks call `agentmd` by name.
        "PATH": str(data / "bin") + os.pathsep + os.environ.get("PATH", ""),
    }
    if agentm is not None:
        env["AGENTM_HOME"] = str(agentm)
    for d in ("state", "cache", "device-local", "runner", "bin"):
        (data / d).mkdir(parents=True, exist_ok=True)
    return env


def _read_settings(folder: Path) -> dict:
    p = folder / SETTINGS
    if not p.is_file():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        raise DevSessionError(f"{p} is not valid JSON: {e}")
    return d if isinstance(d, dict) else {}


def _write_settings(folder: Path, data: dict) -> None:
    p = folder / SETTINGS
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _git_exclude(folder: Path) -> Optional[Path]:
    """The folder's info/exclude when settings.local.json is not yet ignored
    there; None when it already is, or the folder is not a git checkout."""
    def git(*a: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(folder), *a], capture_output=True, text=True)
    if shutil.which("git") is None or git("rev-parse", "--git-dir").returncode != 0:
        return None
    if git("check-ignore", "-q", SETTINGS.as_posix()).returncode == 0:
        return None
    r = git("rev-parse", "--git-path", "info/exclude")
    p = Path(r.stdout.strip())
    return p if p.is_absolute() else folder / p


# Added to info/exclude only when nothing already ignores the file, so `off`
# removing this exact line removes only what `on` added. (A gitignore line
# cannot carry a trailing comment.)
EXCLUDE_LINE = "/.claude/settings.local.json"


def session_state(data: Path) -> dict:
    p = data / "session.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def on(folder: Path, agentm: Optional[Path], crickets: Optional[Path], vault_kind: str = "scratch",
       data: Optional[Path] = None, port: Optional[int] = None) -> dict:
    """Turn a dev session on in `folder`. Running it again rebuilds the dev
    plugins and keeps the first run's record of what to restore."""
    if agentm is None and crickets is None:
        raise DevSessionError("name a working copy: --agentm A, --crickets C, or both")
    folder = folder.expanduser().resolve()
    if agentm is not None:
        agentm = agentm.expanduser().resolve()
        if not _is_tree(agentm, "scripts/harness_memory.py") or not (agentm / ".git").exists():
            raise DevSessionError(f"{agentm} is not an agentm working copy")
    if crickets is not None:
        crickets = crickets.expanduser().resolve()
        if not (crickets / ".git").exists():
            raise DevSessionError(f"{crickets} is not a crickets working copy")
    existing = _read_settings(folder).get("env", {}).get(SESSION_ENV)
    data = Path(existing) if existing else (data or default_data(folder)).expanduser().absolute()
    state = session_state(data)
    first = not state
    if first:
        p = folder / SETTINGS
        state = {
            "folder": str(folder),
            "settings_existed": p.is_file(),
            # Bytes, base64: a text round trip would translate newlines on Windows.
            "settings_b64": base64.b64encode(p.read_bytes()).decode("ascii") if p.is_file() else None,
            "claude_dir_existed": (folder / ".claude").is_dir(),
            "exclude": None,
        }
        data.mkdir(parents=True, exist_ok=True)
        vault, prefix = make_vault(vault_kind, data / "vault")
        state.update(vault=str(vault), prefix=prefix, port=port or free_port())
        exclude = _git_exclude(folder)
        if exclude is not None:
            exclude.parent.mkdir(parents=True, exist_ok=True)
            with exclude.open("a", encoding="utf-8") as f:
                f.write(("\n" if exclude.is_file() and exclude.read_text(encoding="utf-8")
                         and not exclude.read_text(encoding="utf-8").endswith("\n") else "") + EXCLUDE_LINE + "\n")
            state["exclude"] = str(exclude)
    vault = Path(state["vault"])
    memory_root = vault / state["prefix"] if state["prefix"] else vault
    write_dev_config(data, vault, state["prefix"], state["port"])
    _save(data, state)
    try:
        _switch_plugins(folder, data, state, agentm, crickets, memory_root)
    except Exception:
        if first:  # leave the folder as it was found
            off(folder, data)
        raise
    return state


def _save(data: Path, state: dict) -> None:
    (data / "session.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def _switch_plugins(folder: Path, data: Path, state: dict, agentm: Optional[Path],
                    crickets: Optional[Path], memory_root: Path) -> None:
    """Every change is recorded in session.json as it is made, so `off` (or the
    roll-back of a failed `on`) undoes exactly what was done."""
    released = {p["id"]: p for p in plugin_list(folder)}
    for key in ("installed", "disabled", "markets"):
        state.setdefault(key, [])
    state.update(agentm=str(agentm) if agentm else state.get("agentm"),
                 crickets=str(crickets) if crickets else state.get("crickets"))

    def add_market(path: Path, name: str) -> None:
        if name in state["markets"]:  # a re-run: the folder was rebuilt in place
            claude(folder, "marketplace", "update", name, "--json", check=False)
            return
        state["markets"].append(name)
        _save(data, state)
        claude(folder, "marketplace", "add", str(path), "--scope", "local", "--json")

    def swap(name: str, dev_market: str, released_market: str) -> None:
        dev_id = f"{name}@{dev_market}"
        if dev_id in state["installed"]:
            claude(folder, "uninstall", dev_id, "--scope", "local", "--json", check=False)
        else:
            state["installed"].append(dev_id)
            _save(data, state)
        claude(folder, "install", dev_id, "--scope", "local", "--json")
        rel = f"{name}@{released_market}"
        if rel in released and rel not in state["disabled"]:
            state["disabled"].append(rel)
            _save(data, state)
            claude(folder, "disable", rel, "--scope", "local", "--json")

    if agentm is not None:
        agentmd_binary(data, state)
        add_market(build_agentm_marketplace(agentm, data), AGENTM_DEV)
        swap("agentm", AGENTM_DEV, "agentm")
    if crickets is not None:
        mkt, names = crickets_marketplace(crickets, data)
        add_market(mkt, CRICKETS_DEV)
        # The released crickets plugins this machine runs; all of them when
        # none is installed (a fresh HOME).
        enabled = {pid.split("@")[0] for pid, p in released.items()
                   if pid.endswith("@crickets") and (p.get("enabled") or pid in state["disabled"])}
        for name in names:
            if not enabled or name in enabled:
                swap(name, CRICKETS_DEV, "crickets")

    # The session's memory tools: the agentmemory MCP server at the dev
    # daemon's port, in this folder's local scope, ahead of the user-scope one.
    if not state.get("mcp"):
        state["mcp"] = True
        _save(data, state)
        claude_cmd(folder, "mcp", "add", "--scope", "local", "--transport", "http",
                   MCP_NAME, f"http://127.0.0.1:{state['port']}/mcp")

    settings = _read_settings(folder)
    env = dict(settings.get("env") or {})
    env.update(session_env(data, agentm, memory_root))
    settings["env"] = env
    _write_settings(folder, settings)
    _save(data, state)


def _folder_data(folder: Path, data: Optional[Path]) -> Path:
    folder = folder.expanduser().resolve()
    named = _read_settings(folder).get("env", {}).get(SESSION_ENV)
    if named:
        return Path(named)
    if data is not None:
        return data.expanduser().absolute()
    return default_data(folder)


def off(folder: Path, data: Optional[Path] = None) -> bool:
    """Turn the session off: the dev plugins out, the released ones back, the
    settings file as it was. False when no session was on."""
    folder = folder.expanduser().resolve()
    data = _folder_data(folder, data)
    state = session_state(data)
    if not state:
        return False
    daemon_stop(data)
    if state.get("mcp"):
        claude_cmd(folder, "mcp", "remove", "--scope", "local", MCP_NAME, check=False)
    for pid in state.get("installed", []):
        claude(folder, "uninstall", pid, "--scope", "local", "--json", check=False)
    for name in state.get("markets", []):
        claude(folder, "marketplace", "remove", name, "--json", check=False)
    p = folder / SETTINGS
    if state["settings_existed"]:
        p.write_bytes(base64.b64decode(state["settings_b64"]))
    else:
        if p.exists():
            p.unlink()
        if not state["claude_dir_existed"] and p.parent.is_dir() and not any(p.parent.iterdir()):
            p.parent.rmdir()
    if state.get("exclude"):
        ex = Path(state["exclude"])
        if ex.is_file():
            lines = ex.read_text(encoding="utf-8").splitlines(keepends=True)
            ex.write_text("".join(l for l in lines if l.rstrip("\n") != EXCLUDE_LINE), encoding="utf-8")
    (data / "session.json").unlink()
    return True


def status(folder: Path, data: Optional[Path] = None) -> dict:
    folder = folder.expanduser().resolve()
    data = _folder_data(folder, data)
    state = session_state(data)
    if not state:
        return {"on": False, "folder": str(folder)}
    env = _read_settings(folder).get("env", {})
    return {"on": True, "folder": str(folder), "data": str(data), "vault": state["vault"],
            "memory_root": env.get("MEMORY_ROOT"), "port": state["port"],
            "daemon": daemon_status(data).get("running", False),
            "agentm": state.get("agentm"), "crickets": state.get("crickets"),
            "dev_plugins": state.get("installed", []), "released_off_here": state.get("disabled", [])}


# ── the dev daemon ───────────────────────────────────────────────────────────
#
# Its own binary (built from the working copy), config, vault, index and port.
# It is started detached and remembered by pid file; stop signals only a
# process that is still that binary, so a reused pid — the live daemon's
# included — is never touched.

def _exe(name: str) -> str:
    return name + (".exe" if os.name == "nt" else "")


def _need(data: Path) -> dict:
    state = session_state(data)
    if not state:
        raise DevSessionError("no dev session here; run `dev_session.py on` first")
    return state


def agentmd_binary(data: Path, state: dict) -> Path:
    """The dev session's agentmd: built from the agentm working copy into
    <data>/bin (on the session's PATH), or AGENTM_DEV_AGENTMD when set (a
    binary built already). Without an agentm working copy, the installed one."""
    target = data / "bin" / _exe("agentmd")
    target.parent.mkdir(parents=True, exist_ok=True)
    prebuilt = os.environ.get("AGENTM_DEV_AGENTMD", "").strip()
    if prebuilt:
        new = target.with_name(target.name + ".new")
        shutil.copy2(prebuilt, new)
        os.replace(new, target)  # never written over: the session's daemon may be running it
        return target
    if not state.get("agentm"):
        found = shutil.which("agentmd")
        if not found:
            raise DevSessionError("no agentm working copy in this session and no agentmd on PATH")
        return Path(found)
    if shutil.which("go") is None:
        raise DevSessionError("building the dev agentmd needs Go; or set AGENTM_DEV_AGENTMD to a built binary")
    r = subprocess.run(["go", "build", "-o", str(target), "./cmd/agentmd"],
                       cwd=Path(state["agentm"]) / "daemon", capture_output=True, text=True,
                       env={**os.environ, "CGO_ENABLED": "0"}, timeout=900)
    if r.returncode != 0:
        raise DevSessionError(f"go build of the dev agentmd failed: {r.stderr.strip()}")
    return target


def run_env(data: Path, state: dict) -> dict:
    vault = Path(state["vault"])
    memory_root = vault / state["prefix"] if state["prefix"] else vault
    env = dict(os.environ)
    env.update(session_env(data, Path(state["agentm"]) if state.get("agentm") else None, memory_root))
    if not state.get("agentm"):
        env.pop("AGENTM_HOME", None)
    return env


def _health(port: int) -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


def _pid_is(pid: int, binary: Path) -> bool:
    """True when `pid` is alive and is `binary` (POSIX: its command line)."""
    try:
        os.kill(pid, 0)
    except (OSError, ValueError):
        return False
    if os.name == "nt":
        return True
    r = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True)
    return str(binary) in r.stdout


def daemon_status(data: Path) -> dict:
    p = data / "daemon.json"
    if not p.is_file():
        return {"running": False}
    d = json.loads(p.read_text(encoding="utf-8"))
    d["running"] = _pid_is(d["pid"], Path(d["binary"])) and _health(d["port"])
    return d


def daemon_start(data: Path, timeout: float = 120) -> dict:
    state = _need(data)
    st = daemon_status(data)
    if st["running"]:
        return st
    live = harness_memory.live_install()
    if live and state["port"] == live["port"]:
        raise DevSessionError(f"port {state['port']} is the live daemon's")
    binary = agentmd_binary(data, state)
    env = run_env(data, state)
    vault = Path(state["vault"])
    rules = vault / "standards" / "storage-rules.md"
    if not rules.is_file():
        r = subprocess.run([str(binary), "rules", "-init", str(rules)], env=env,
                           capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise DevSessionError(f"agentmd rules -init failed: {r.stderr.strip()}")
    config = data / "prefix" / ".agentm-config.json"
    log = (data / "daemon.log").open("ab")
    kw = {"start_new_session": True} if os.name != "nt" else \
        {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    proc = subprocess.Popen([str(binary), "serve", "-no-embedder", "-config", str(config),
                             "-port", str(state["port"])],
                            cwd=data, env=env, stdout=log, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, **kw)
    log.close()
    record = {"pid": proc.pid, "port": state["port"], "binary": str(binary), "vault": str(vault),
              "index": str(data / "state" / "index.db")}
    (data / "daemon.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise DevSessionError("the dev daemon exited: " +
                                  (data / "daemon.log").read_text(encoding="utf-8", errors="replace")[-1500:])
        if _health(state["port"]):
            record["running"] = True
            return record
        time.sleep(0.5)
    daemon_stop(data)
    raise DevSessionError(f"the dev daemon did not answer on port {state['port']} in {timeout:.0f}s")


def daemon_stop(data: Path) -> bool:
    p = data / "daemon.json"
    if not p.is_file():
        return False
    d = json.loads(p.read_text(encoding="utf-8"))
    stopped = False
    if _pid_is(d["pid"], Path(d["binary"])):
        import signal
        import time
        os.kill(d["pid"], signal.SIGTERM)
        for _ in range(100):
            if not _pid_is(d["pid"], Path(d["binary"])):
                break
            time.sleep(0.1)
        stopped = True
    p.unlink()
    return stopped


# ── one job, once ────────────────────────────────────────────────────────────
#
# A job runs through the runner, from the working copy, against the dev vault,
# with a runner home of its own under the session's data: nothing is written
# to ~/.agentm/runner, and nothing is scheduled. The dev config has no mail or
# notification settings, and stand-ins for the commands that notify go first
# on PATH, logging what they were asked to do instead of doing it.

STUBS = ("osascript", "terminal-notifier", "notify-send", "sendmail", "mail")


def _stubs(data: Path) -> Path:
    d = data / "stubs"
    d.mkdir(parents=True, exist_ok=True)
    log = data / "stubbed.log"
    for name in STUBS:
        p = d / name
        p.write_text(f'#!/bin/sh\necho "{name} $*" >> "{log}"\nexit 0\n', encoding="utf-8")
        p.chmod(0o755)
    # The job's python3 is the one running this script, which has what the
    # runner needs (PyYAML); the first python3 on PATH may not.
    py = d / "python3"
    py.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    py.chmod(0o755)
    return d


def agentm_tree(state: dict) -> Path:
    if state.get("agentm"):
        return Path(state["agentm"])
    sys.path.insert(0, str(REPO / "harness" / "hooks" / "lib"))
    import locate_agentm
    found = locate_agentm.locate()
    if found is None:
        raise DevSessionError("no agentm to run the job with")
    return found


def run_job(data: Path, name: str, timeout: float = 1800) -> tuple:
    """(exit code, the job's marker) for one run of `name`."""
    state = _need(data)
    tree = agentm_tree(state)
    manifest = tree / "templates" / "jobs" / f"{name}.yaml"
    if not manifest.is_file():
        raise DevSessionError(f"no job named {name} in {tree / 'templates' / 'jobs'}")
    home = data / "runner"
    jobs = home / "jobs"
    if jobs.exists():
        shutil.rmtree(jobs)
    jobs.mkdir(parents=True)
    # Run now, and for real: the manifest as the working copy has it, less its
    # time window and with dry_run off — it runs against the dev vault only.
    text = manifest.read_text(encoding="utf-8")
    lines = [l for l in text.splitlines() if not l.startswith(("window:", "dry_run:"))]
    (jobs / manifest.name).write_text("\n".join(lines + ["dry_run: false"]) + "\n", encoding="utf-8")
    marker = home / "state" / f"{name}.json"
    if marker.exists():
        marker.unlink()  # so the job is due now
    env = run_env(data, state)
    env["PATH"] = str(_stubs(data)) + os.pathsep + env["PATH"]
    env["AGENTM_RUNNER_HOME"] = str(home)
    r = subprocess.run(["bash", str(tree / "scripts" / "agentm-runner.sh"), "run"], env=env,
                       cwd=data, capture_output=True, text=True, timeout=timeout)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    got = json.loads(marker.read_text(encoding="utf-8")) if marker.is_file() else {}
    return r.returncode, got


# ── Antigravity in a scratch HOME ────────────────────────────────────────────
#
# Antigravity has no per-folder plugin setting, so its dev copy lives in a
# HOME of its own: the session's dev plugins are installed there with `agy
# plugin install`, its memory tools point at the dev daemon, and `agy` is
# opened there. The sign-in that scratch HOME needs once is the operator's:
# this never reads, copies or types a credential, and says when one is due.

def real_agy_plugins() -> Path:
    return Path.home() / ".gemini" / "config" / "plugins"


def tree_digest(root: Path) -> dict:
    """Every file under root by relative path, with its checksum (a link by
    its target). {} when root does not exist."""
    import hashlib
    out = {}
    if not root.is_dir():
        return out
    for dirpath, dirnames, filenames in os.walk(root):
        for name in filenames + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]:
            p = Path(dirpath) / name
            rel = p.relative_to(root).as_posix()
            try:
                out[rel] = ("link:" + os.readlink(p)) if p.is_symlink() else \
                    hashlib.sha256(p.read_bytes()).hexdigest()
            except OSError as e:
                out[rel] = f"unreadable: {e.__class__.__name__}"
    return out


def agy_signed_in(home: Path) -> bool:
    """Whether the scratch HOME has an Antigravity sign-in on record. The CLI
    keeps it in antigravity-cli/antigravity-oauth-token, whose existence is
    all that is checked: the file is never opened. The IDE's account list is
    read only for whether an account name is active."""
    if (home / ".gemini" / "antigravity-cli" / "antigravity-oauth-token").is_file():
        return True
    p = home / ".gemini" / "google_accounts.json"
    try:
        return bool(json.loads(p.read_text(encoding="utf-8")).get("active"))
    except (OSError, ValueError, AttributeError):
        return False


def agy_install(data: Path, home: Optional[Path] = None) -> dict:
    """Install the session's dev plugins into a scratch HOME's Antigravity.
    Raises if the real plugin folder changed while it ran."""
    state = _need(data)
    agy = os.environ.get("AGENTM_DEV_AGY") or shutil.which("agy")
    if not agy:
        raise DevSessionError("the `agy` command is not on PATH")
    agy_argv = [sys.executable, agy] if agy.endswith(".py") else [agy]
    home = (home or data / "agy-home").expanduser().absolute()
    real_home = Path(os.path.realpath(Path.home()))
    real_home_resolved = Path(os.path.realpath(home))
    if real_home_resolved == real_home or harness_memory._holds(real_home / ".gemini", real_home_resolved):
        raise DevSessionError(f"{home} is the real HOME or inside its .gemini; pick a scratch folder")
    (home / ".gemini").mkdir(parents=True, exist_ok=True)
    real = real_agy_plugins()
    before = tree_digest(real)
    env = run_env(data, state)
    env.update(HOME=str(home), USERPROFILE=str(home))

    def agy_run(*args: str, check: bool = True) -> subprocess.CompletedProcess:
        r = subprocess.run([*agy_argv, *args], env=env, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=300)
        if check and r.returncode != 0:
            raise DevSessionError(f"agy {' '.join(args)} failed: {(r.stderr or r.stdout).strip()}")
        return r

    installed = []
    if state.get("agentm"):
        agentm = Path(state["agentm"])
        prefix = build_agentm_marketplace(agentm, data) / "agentm"
        out = data / "agy-build" / "agentm"
        r = subprocess.run([sys.executable, str(agentm / "scripts" / "emit_agy_hooks.py"), "--prefix", str(prefix),
                            "--out", str(out), "--version", DEV_VERSION,
                            "--agentmd", str(data / "bin" / _exe("agentmd"))], capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            raise DevSessionError(f"building the dev Antigravity plugin failed: {r.stderr.strip()}")
        agy_run("plugin", "install", str(out))
        installed.append("agentm")
    if state.get("crickets"):
        plugins = Path(state["crickets"]) / "dist" / "antigravity" / "plugins"
        for d in sorted(p for p in plugins.iterdir() if p.is_dir()) if plugins.is_dir() else []:
            agy_run("plugin", "install", str(d))
            installed.append(d.name)
    agy_run("mcp", "add", MCP_NAME, f"http://127.0.0.1:{state['port']}/mcp", check=False)
    if tree_digest(real) != before:
        raise DevSessionError(f"the real Antigravity plugin folder {real} changed during the install")
    state["agy_home"] = str(home)
    _save(data, state)
    return {"home": str(home), "installed": installed, "signed_in": agy_signed_in(home),
            "real_plugins_unchanged": True}


def agy_open(data: Path) -> int:
    """Open `agy` in the scratch HOME, attached to this terminal. The operator
    signs in there the first time; nothing here sees that."""
    state = _need(data)
    if not state.get("agy_home"):
        raise DevSessionError("run `dev_session.py agy` first")
    env = run_env(data, state)
    env.update(HOME=state["agy_home"], USERPROFILE=state["agy_home"])
    return subprocess.call([os.environ.get("AGENTM_DEV_AGY") or "agy"], env=env)


# ── the command line ─────────────────────────────────────────────────────────

def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dev_session.py", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("vault", help="make a dev vault on its own")
    v.add_argument("kind", choices=["scratch", "copy"])
    v.add_argument("--out", required=True, type=Path)
    o = sub.add_parser("on", help="turn a dev session on in a folder")
    o.add_argument("--agentm", type=Path, help="an agentm working copy")
    o.add_argument("--crickets", type=Path, help="a crickets working copy")
    o.add_argument("--vault", choices=["scratch", "copy"], default="scratch")
    o.add_argument("--port", type=int, help="the dev daemon's port (default: a free one)")
    for name, help_ in (("off", "turn the folder's dev session off"),
                        ("status", "show the folder's dev session")):
        sub.add_parser(name, help=help_)
    d = sub.add_parser("daemon", help="start or stop the session's own agentmd")
    d.add_argument("action", choices=["start", "stop", "status"])
    j = sub.add_parser("job", help="run one job once against the dev vault, mail and notifications off")
    j.add_argument("name", help="a job in the agentm tree's templates/jobs/, e.g. vault-lint")
    a = sub.add_parser("agy", help="install the session's dev plugins into a scratch HOME's Antigravity")
    a.add_argument("--home", type=Path, help="the scratch HOME (default: under the session's data)")
    a.add_argument("--open", action="store_true", help="then open agy there (you sign in the first time)")
    for s in sub.choices.values():
        if s.prog.split()[-1] in ("on", "off", "status", "daemon", "job", "agy"):
            s.add_argument("--folder", type=Path, default=Path.cwd(),
                           help="the folder the session is for (default: here)")
            s.add_argument("--data", type=Path, help="where the session keeps its data")
    return p


def main(argv: Optional[list] = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.cmd == "vault":
            vault, prefix = make_vault(args.kind, args.out)
            print(vault / prefix if prefix else vault)
            return 0
        if args.cmd == "on":
            st = on(args.folder, args.agentm, args.crickets, args.vault, args.data, args.port)
            print(f"dev session on in {st['folder']}: vault {st['vault']}, port {st['port']}; "
                  "start a new Claude session there to use it")
            return 0
        if args.cmd == "off":
            print("dev session off" if off(args.folder, args.data) else "no dev session here")
            return 0
        if args.cmd == "status":
            print(json.dumps(status(args.folder, args.data), indent=2))
            return 0
        data = _folder_data(args.folder, args.data)
        if args.cmd == "daemon":
            if args.action == "start":
                d = daemon_start(data)
                print(f"dev daemon on port {d['port']} (pid {d['pid']}), vault {d['vault']}")
            elif args.action == "stop":
                print("dev daemon stopped" if daemon_stop(data) else "no dev daemon running")
            else:
                print(json.dumps(daemon_status(data), indent=2))
            return 0
        if args.cmd == "agy":
            got = agy_install(data, args.home)
            print(f"Antigravity dev plugins in {got['home']}: {', '.join(got['installed']) or 'none'}; "
                  "the real plugin folder is unchanged")
            if not got["signed_in"]:
                print("This scratch HOME has no Antigravity sign-in yet. The first `agy` there asks for it; "
                      "that sign-in is yours to do, and it stays in the scratch HOME:\n"
                      f"    HOME={got['home']} agy")
            return agy_open(data) if args.open else 0
        if args.cmd == "job":
            code, marker = run_job(data, args.name)
            print(f"job {args.name}: exit {code}, marker {json.dumps(marker)}")
            return 0 if code == 0 and marker.get("status") == "done" and not marker.get("failed") else 1
    except (DevSessionError, harness_memory.LiveDataRefusedError) as e:
        print(f"dev_session: {e}", file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
