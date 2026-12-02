#!/usr/bin/env python3
"""harness_memory — auto-context dispatcher for harness phases.

Wires MemoryVault read + write into each harness phase command
(`/setup`, `/plan`, `/work`, `/review`, `/release`, `/bugfix`). Phase specs
invoke this CLI unconditionally; the dispatcher graceful-skips when
MemoryVault is not installed (`$MEMORY_ROOT` env unset AND no
`plugins.obsidian-vault.vault_path` in `<install-prefix>/.agentm-config.json`
OR directory missing), so the harness runs the same on systems with or without
the sibling `crickets` install.

Sub-commands:

    recall              — phase-specific context-load for the agent's prompt
    offer-save          — preview + ask + dispatch to /memory save (self-modulating
                          by --confidence: ≥ threshold auto-saves silently)
    plan-done-promotion — dumps progress.md tail past a byte cursor; advances cursor
    available           — exit 0 if vault accessible, 1 otherwise
    list-plans          — V5-5 bridge: enumerate active plans + active-plan
                          binding for a project root (feeds session-start hook;
                          routes through state_dir for V5-6 compat)
    phase-dispatch      — V5-5 orchestration bridge (LC-3): fire a named phase
                          chain through the kernel core; always non-blocking;
                          the importable ``phase_dispatch()`` function is the
                          contract, the CLI verb is the shell shim over it
    append-progress     — append to the active plan's progress log (backend-aware:
                          a task's log in the vault, else the repo-local pair's)
    documenter-context  — V4 #35: doc-write-time recall bundle (operator conventions
                          + project decisions + wiki-style) for the documenter
                          sub-agent + wiki-author skills

Stdlib-only. Cross-platform via pathlib + subprocess. No third-party deps.

Env vars consulted:

    MEMORY_ROOT                             — the memory root (the directory holding
                                              memory/, personal/, projects/, desk/);
                                              vault_path() derives the vault root from it
    MEMORY_VAULT_PATH                       — deprecated alias of MEMORY_ROOT, same meaning
    HARNESS_AUTO_SAVE_MODE                  — ask | silent | off (default: ask)
    HARNESS_AUTO_SAVE_CONFIDENCE_THRESHOLD  — float 0–1 (default: 0.8)
    HARNESS_RECALL_BUDGET_<PHASE>           — int tokens per-phase (defaults below)
    HARNESS_MEMORY_TOOLKIT_PATH             — override toolkit memory scripts dir
                                              (used by tests; auto-detect otherwise)

Default recall budgets (tokens, approximate by chars/4):

    setup      = 4000
    plan       = 6000
    work       = 6000
    review     = 4000
    release    = 6000
    bugfix     = 6000
    documenter = 10000  (V4 #35; raised from 4k after task-5 dogfood +
                         project-first ordering; HARNESS_RECALL_BUDGET_DOCUMENTER override)

Per-phase recall query templates live in `_RECALL_QUERIES`. Per-phase
permanence rules live in `_PERMANENT_ONLY_DIRS`.

See agentm ROADMAP #8 + ADR 0009 (lands in plan #8 task 9).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

# Allow direct import of vault_project (same scripts/ dir).
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import vault_project as vp  # noqa: E402

# V5-0: the vault-write protocol lives in vault_lock (the Phase-0 concurrency
# floor). harness_memory routes its writes through it and re-exports the error
# vocabulary so the codebase keeps ONE ConcurrentModificationError.
from vault_lock import (  # noqa: E402
    ConcurrentModificationError,
    atomic_write,
    content_hash,
    vault_mutex,
)


class StorageBackendNotInstalledError(RuntimeError):
    """Raised when `storage.backend=vault` is explicitly configured but the vault
    is not accessible (V5-3 fail-loud guard). Never a silent demotion to device-local:
    a configured backend that silently goes missing is an operator mistake that must
    be surfaced, not papered over.
    """


# -----------------------------------------------------------------------------
# Constants
# -----------------------------------------------------------------------------

# The six lifecycle phases plus `documenter` — a recall-context pseudo-phase
# (V4 #35). `documenter` is NOT a lifecycle phase the operator invokes; it's the
# context-load surface the documenter sub-agent + wiki-author
# skills consume at doc-write time so they don't re-litigate settled style calls.
# It rides the same recall machinery (budget env, project-dir scope) as the real
# phases, which is why it lives in this tuple — `phase_recall("documenter", ...)`
# must validate.
_VALID_PHASES = (
    "setup", "plan", "work", "review", "release", "bugfix", "documenter",
)

_DEFAULT_BUDGETS = {
    "setup": 4000,
    "plan": 6000,
    "work": 6000,
    "review": 4000,
    "release": 6000,
    "bugfix": 6000,
    # V4 #35: documenter-time context budget. Originally 4k (locked DC-3), but
    # the task-5 dogfood showed 4k truncated away the project decisions + the
    # doc-relevant conventions (31 always-load entries total ~27k tokens). Raised
    # to 10k (DC-3 revised 2026-05-28) + the documenter recall now emits project
    # context FIRST (see phase_recall `project_first`), so the project decisions
    # always survive the budget and the conventions fill the remainder.
    # Overrideable via HARNESS_RECALL_BUDGET_DOCUMENTER.
    "documenter": 10000,
}

# Phase-specific subdirectory mappings under `projects/<slug>/` (or legacy
# `personal-projects/<slug>/` pre-V4 #26 rename — resolved via
# `_vault_projects_dir()`). Used by recall to scope the per-project read.
_PHASE_PROJECT_DIRS = {
    "setup": ("_index.md",),  # bootstrap signal only
    "plan": ("_index.md", "decisions", "open-questions"),
    "work": ("decisions", "known-issues"),
    "review": (),  # review reads global conventions, not per-project
    "release": ("decisions",),
    "bugfix": ("known-issues",),
    # V4 #35: documenter-time context. `_index.md` anchors the project; settled
    # `decisions/` keep the documenter from re-litigating ADR-recorded calls;
    # `wiki-style/` (optional — graceful-skip if absent) carries per-project doc
    # conventions (heading shape, page-length norms, mode preferences). Operator
    # globals from `personal/_always-load/` are not listed here (V5-3: direct
    # vault reads removed; context via V5-9 MCP memory server).
    "documenter": ("_index.md", "decisions", "wiki-style"),
}

# Per-phase recall query templates. Used for the toolkit-side `recall.py query`
# subprocess call (when the toolkit is available).
_RECALL_QUERIES = {
    "setup": "operator conventions coding style tools setup",
    "plan": "decisions open questions roadmap design",
    "work": "decisions known-issues gotchas conventions",
    "review": "conventions code review patterns",
    "release": "decisions changelog what-shipped",
    "bugfix": "known-issues gotchas recurring root-cause",
    "documenter": "documentation conventions decisions wiki style mode",
}

# Always-load conventions live at personal/_always-load/.
_ALWAYS_LOAD_REL = ("memory", "_always-load")

# Cursor file relative to project root.
_CURSOR_REL = (".harness", ".promoted-progress-cursor")
_PROGRESS_REL = (".harness", "progress.md")


# -----------------------------------------------------------------------------
# Vault + toolkit discovery
# -----------------------------------------------------------------------------

def _agentm_install_prefix() -> Path:
    """Resolve install prefix per established convention: $AGENTM_INSTALL_PREFIX → ~/.claude."""
    raw = os.environ.get("AGENTM_INSTALL_PREFIX", "").strip()
    if raw:
        return Path(os.path.expanduser(raw))
    return Path.home() / ".claude"


# Flat key used to store vault_path under the obsidian-vault plugin's namespace.
# Stored as a literal string key in the JSON (same flat-with-dots convention as
# "storage.backend") so it round-trips through agentm_config --get/--unset.
_PLUGIN_VAULT_PATH_KEY = "plugins.obsidian-vault.vault_path"

# Vault-relative prefix at which the agent's OWN tree begins — personal/,
# projects/, _meta/, _moc/, _briefs/, _dream/, _idea-incubator/. Same flat
# dotted-key convention as the vault path above.
#
# Distinct from the vault path, which is the tree to index and the git root the
# corpus-write gate resolves against. Before the 2026-08-10 git-transport
# cutover the two were the same directory, which is why so much of this module
# derives its layout straight off `vault_path()`. They are not the same now: the
# repository root has to be the whole Obsidian vault so wikilinks resolve across
# the operator's folders, while the agent's tree is one level down inside it.
#
# Unset means "the memory root IS the vault root" — the pre-cutover topology,
# and still correct for every install whose vault_path points at a memory tree.
_PLUGIN_MEMORY_ROOT_KEY = "plugins.obsidian-vault.memory_root"

# The per-invocation override, and the one meaning it has (operator ruling,
# 2026-09-11): the value IS the memory root — the directory holding `memory/`,
# `personal/`, `projects/` and `desk/` — never the vault root. Every consumer
# that reads it joins those spaces onto it, so it has named the memory root in
# practice since the 2026-08-10 split; what this pins down is that `vault_path()`
# no longer reads the same value as the vault root. `MEMORY_VAULT_PATH` is the
# deprecated alias with the same meaning, honoured for at least one release; the
# new name wins when both are set. The hooks and the runner export both for now,
# because readers outside this repo (crickets' installed plugins) still know only
# the old name.
MEMORY_ROOT_ENV = "MEMORY_ROOT"
MEMORY_ROOT_ENV_DEPRECATED = "MEMORY_VAULT_PATH"


def memory_root_override() -> str:
    """The memory-root export, stripped: `$MEMORY_ROOT`, else the deprecated
    `$MEMORY_VAULT_PATH`, else "". Existence is the caller's check."""
    for name in (MEMORY_ROOT_ENV, MEMORY_ROOT_ENV_DEPRECATED):
        raw = os.environ.get(name, "").strip()
        if raw:
            return raw
    return ""


def _vault_root_from_memory_root(root: Path) -> Path:
    """The vault root an exported memory root sits in.

    When the configured `plugins.obsidian-vault.memory_root` is the export's
    trailing path — the shipped layout, `<vault>/agent` under `memory_root:
    Agent` — the vault root is what remains above it. Otherwise the layout is
    flat and the export is both roots at once: a scratch vault, or an install
    whose config names no prefix. The export never falls through to the
    config's own `vault_path`: an override is hermetic, and a scratch run whose
    suffix happens not to match must not land in the operator's real vault.
    """
    rel = _read_config_memory_root()
    if not rel:
        return root
    parts = rel.split("/")
    if len(root.parts) > len(parts) and list(root.parts[-len(parts):]) == parts:
        return Path(*root.parts[:-len(parts)])
    return root


# One-time migration warning flag (reset by _reset_warn_state() in tests).
_warned_vault_path_migration: bool = False


def _migrate_config_vault_path(config_path: Path, vault_path_str: str) -> None:
    """Atomically migrate the legacy flat `vault_path` key to the plugin namespace.

    Writes `plugins.obsidian-vault.vault_path` into the config; also writes
    `storage.backend=vault` when no explicit backend is already configured, so
    `choose_protocol()` sees an explicit selection on the same call chain.
    Preserves an existing non-vault `storage.backend` setting. Graceful-skips on
    any I/O error — migration failure never breaks the read path; the caller
    already has the value from the legacy key.
    """
    global _warned_vault_path_migration
    if not _warned_vault_path_migration:
        _warned_vault_path_migration = True
        print(
            "[harness_memory] migrating legacy 'vault_path' config key to "
            f"'{_PLUGIN_VAULT_PATH_KEY}' + 'storage.backend=vault'. "
            "This runs once per install. Re-audit when all known installs have migrated.",
            file=sys.stderr,
        )
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return
        data[_PLUGIN_VAULT_PATH_KEY] = vault_path_str
        # Only set storage.backend=vault when no explicit backend is already configured.
        # An explicit non-vault backend (e.g. device-local) must be preserved.
        if not data.get("storage.backend"):
            data["storage.backend"] = "vault"
        tmp = config_path.with_suffix(config_path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        tmp.replace(config_path)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        pass


def _read_config_vault_path(install_prefix: Optional[Path] = None) -> Optional[Path]:
    """Read vault root path from `<install-prefix>/.agentm-config.json`.

    Reads `plugins.obsidian-vault.vault_path` first; falls back to the legacy
    flat `vault_path` key. On the first legacy-key read (plugin key absent), fires
    `_migrate_config_vault_path()` which writes both the new key and
    `storage.backend=vault` so the next `choose_protocol()` call resolves the
    backend explicitly.

    Returns the parsed Path if the field is set + the directory exists.
    Graceful-skips silently on any I/O or parse error — never raises.
    """
    if install_prefix is None:
        install_prefix = _agentm_install_prefix()
    config_path = install_prefix / ".agentm-config.json"
    if not config_path.is_file():
        return None
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        return None
    if not isinstance(data, dict):
        return None

    raw_plugin = data.get(_PLUGIN_VAULT_PATH_KEY)
    raw_legacy = data.get("vault_path")

    if isinstance(raw_plugin, str) and raw_plugin.strip():
        raw = raw_plugin.strip()
    elif isinstance(raw_legacy, str) and raw_legacy.strip():
        raw = raw_legacy.strip()
        p = Path(os.path.expanduser(raw))
        if not p.is_dir():
            return None
        # Legacy key present, plugin key absent, vault accessible — migrate.
        _migrate_config_vault_path(config_path, raw)
        return p
    else:
        return None

    p = Path(os.path.expanduser(raw))
    if not p.is_dir():
        return None
    return p


def _read_config_memory_root(install_prefix: Optional[Path] = None) -> str:
    """Read the vault-relative memory root from the install config.

    Returns "" when the key is absent, empty, or unusable — meaning the memory
    root is the vault root itself. There is deliberately no fallback to a
    default like "memory": a wrong sub-root silently relocates the whole
    corpus, and an absent key must mean "unchanged", never a guess.

    Graceful-skips silently on any I/O or parse error — never raises.
    """
    if install_prefix is None:
        install_prefix = _agentm_install_prefix()
    config_path = install_prefix / ".agentm-config.json"
    if not config_path.is_file():
        return ""
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        return ""
    if not isinstance(data, dict):
        return ""
    raw = data.get(_PLUGIN_MEMORY_ROOT_KEY)
    if not isinstance(raw, str):
        return ""
    # Normalize to a bare relative POSIX prefix. An absolute value is a
    # configuration error rather than an alternate spelling: it would escape the
    # vault, and the whole point of this key is that it names a place inside it.
    candidate = raw.strip().replace("\\", "/")
    # Absoluteness is judged BEFORE separators are stripped: "/etc" would
    # otherwise strip down to "etc" and be honoured as a vault-relative prefix,
    # quietly relocating the corpus to <vault>/etc.
    if not candidate or candidate.startswith("/") or ":" in candidate:
        return ""
    rel = candidate.strip("/")
    if not rel or ".." in rel.split("/"):
        return ""
    return rel


# The agent tree's own sub-spaces, named rather than spelled at 172 call sites.
#
# Before this existed the layout was hardcoded — `vault / "memory"`, and a
# `group` argument whose value was also a directory name — so moving a space
# meant editing every caller and any miss silently split the corpus in two. That
# is not hypothetical: it happened on 2026-08-10, twice, and the second time
# left 102 files shadowing same-named entries with different bodies while both
# halves looked healthy in isolation.
#
# The defaults below describe the PRE-stage-2 layout, so an install that never
# sets the key behaves exactly as it did. `plugins.obsidian-vault.spaces`
# overrides them per space; unknown names fall through to their own name, which
# is what keeps a space nobody has migrated yet resolving to where it already is.
_PLUGIN_SPACES_KEY = "plugins.obsidian-vault.spaces"

_DEFAULT_SPACES = {
    "memory": "memory",
    # Filing-v2 2b: the project space is the vault-root projects/, a sibling of
    # the memory root this table is joined onto — hence the `..`.
    "projects": "../projects",
    # Filing-v2 part 2a: diagnostics is first-class under the memory root, and
    # the daily digests live inside it — records in the area they serve.
    "briefs": "diagnostics/digests",
    "diagnostics": "diagnostics",
    "scratch": "desk/scratch",
}


def _read_config_spaces(install_prefix: Optional[Path] = None) -> dict:
    """Read the space-name overrides. Graceful-skips to {} on anything unusable."""
    if install_prefix is None:
        install_prefix = _agentm_install_prefix()
    config_path = install_prefix / ".agentm-config.json"
    if not config_path.is_file():
        return {}
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    raw = data.get(_PLUGIN_SPACES_KEY)
    if not isinstance(raw, dict):
        return {}
    out = {}
    for name, value in raw.items():
        if not isinstance(name, str) or not isinstance(value, str):
            continue
        candidate = value.strip().replace("\\", "/")
        # Same absoluteness rule as the memory root, and for the same reason: a
        # value that escapes the tree is a configuration error, not an alternate
        # spelling of a place inside it.
        if not candidate or candidate.startswith("/") or ":" in candidate:
            continue
        rel = candidate.strip("/")
        if not rel or ".." in rel.split("/"):
            continue
        out[name] = rel
    return out


def engine_state_dir() -> Path:
    """Where machine state lives — caches, cursors, snapshots, journals.

    Filing-v2 part 2a moved this out of the vault: the vault is the knowledge
    surface both audiences read, and opaque engine state serves neither
    audience in Obsidian while costing Drive sync. The field's own pattern
    (R1, the research bundle) requires durable *disk*, not the vault
    specifically — so this is the XDG state directory, beside the models the
    install already keeps under `~/.local/share/agentm`.

    `$AGENTM_STATE_DIR` is the per-invocation override tests and CI use to
    point at a scratch directory — the same contract `$MEMORY_ROOT`
    holds for the memory root. Always returns a path (state has a home whether or
    not a vault resolves); creation is the caller's mkdir, not this
    resolver's side effect.
    """
    override = os.environ.get("AGENTM_STATE_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".local" / "state" / "agentm"


# -----------------------------------------------------------------------------
# The dev-session guard (task 210)
# -----------------------------------------------------------------------------
#
# A dev session sets AGENTM_HOME to a working copy, so hooks, jobs and the daemon
# run code that has not been released. That code must never resolve the live
# install's data: its vault, the index the live daemon keeps, or the port the
# live daemon listens on. The guard sits in the resolvers, so a script run by
# hand in a dev shell is refused as well as one a hook runs. The Go twin is
# daemon/internal/config/devguard.go; both read "live" the same way:
#
#   - live is the install whose kernel config sits at ~/.claude, never the
#     AGENTM_INSTALL_PREFIX a dev session points at its own config;
#   - with no live config there is no live install and nothing to protect;
#   - with AGENTM_HOME unset, or naming an unpacked release (no .git), the
#     guard is off and installed mode is untouched.

DEFAULT_DAEMON_PORT = 7821


class LiveDataRefusedError(RuntimeError):
    """A dev session resolved the live install's vault, index or port."""


def dev_home() -> Optional[Path]:
    """The working copy AGENTM_HOME names, or None outside a dev session.

    A working copy has a `.git` entry: a directory in a clone, a file in a
    worktree. An unpacked release has neither."""
    raw = os.environ.get("AGENTM_HOME", "").strip()
    if not raw:
        return None
    home = Path(os.path.expanduser(raw))
    return home if (home / ".git").exists() else None


def _platform_index_default(home: Path) -> Path:
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "agentm" / "index.db"
    return home / ".local" / "state" / "agentm" / "index.db"


def _real(p: Path) -> Path:
    return Path(os.path.realpath(os.path.expanduser(str(p))))


def live_install() -> Optional[dict]:
    """The live install's vault, index and port, or None with no live config.

    Only HOME is read: AGENTM_INSTALL_PREFIX, AGENTM_STATE_DIR and
    XDG_STATE_HOME are how a dev session moves its own data, so they cannot
    also say where the live data is."""
    home = Path.home()
    cfg = home / ".claude" / ".agentm-config.json"
    if not cfg.is_file():
        return None
    try:
        data = json.loads(cfg.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    vault = data.get(_PLUGIN_VAULT_PATH_KEY) or data.get("vault_path")
    index = data.get("daemon.index_path")
    port = data.get("daemon.port")
    return {
        "config": cfg,
        "vault": _real(Path(vault.strip())) if isinstance(vault, str) and vault.strip() else None,
        "index": _real(Path(index.strip())) if isinstance(index, str) and index.strip()
        else _real(_platform_index_default(home)),
        "port": port if isinstance(port, int) and not isinstance(port, bool) else DEFAULT_DAEMON_PORT,
    }


def _fold(p: Path) -> Path:
    return Path(str(p).casefold()) if sys.platform in ("darwin", "win32") else p


def _holds(outer: Path, inner: Path) -> bool:
    """True when `inner` is `outer` or sits under it."""
    try:
        _fold(inner).relative_to(_fold(outer))
        return True
    except ValueError:
        return False


def _refuse(what: str, value: object, dev: Path) -> None:
    raise LiveDataRefusedError(
        f"agentm: refusing the live {what} ({value}) in a dev session: AGENTM_HOME "
        f"is the working copy {dev}. Point the session at a vault, index and "
        "port of its own (a dev session does), or unset AGENTM_HOME")


def refuse_live_vault(path: Optional[Path]) -> Optional[Path]:
    """Return `path`, or raise when a dev session resolved the live vault, a
    folder inside it, or a folder holding it."""
    dev = dev_home()
    if path is None or dev is None:
        return path
    live = live_install()
    if not live or live["vault"] is None:
        return path
    real = _real(path)
    if _holds(live["vault"], real) or _holds(real, live["vault"]):
        _refuse("vault", path, dev)
    return path


def _install_config() -> dict:
    cfg = _agentm_install_prefix() / ".agentm-config.json"
    try:
        data = json.loads(cfg.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def daemon_port() -> int:
    """The port agentmd serves on: `daemon.port` in the install config, else
    7821. Refused in a dev session when it is the live daemon's port."""
    raw = _install_config().get("daemon.port")
    port = raw if isinstance(raw, int) and not isinstance(raw, bool) else DEFAULT_DAEMON_PORT
    dev = dev_home()
    if dev is not None:
        live = live_install()
        if live and port == live["port"]:
            _refuse("daemon port", port, dev)
    return port


def index_path() -> Path:
    """The daemon's index file, resolved as agentmd resolves it:
    `daemon.index_path`, else `$AGENTM_STATE_DIR/index.db`, else the per-user
    default. Refused in a dev session when it is the live daemon's index."""
    raw = _install_config().get("daemon.index_path")
    state = os.environ.get("AGENTM_STATE_DIR", "").strip()
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    if isinstance(raw, str) and raw.strip():
        p = Path(os.path.expanduser(raw.strip()))
    elif state:
        p = Path(os.path.expanduser(state)) / "index.db"
    elif sys.platform != "darwin" and xdg:
        p = Path(xdg) / "agentm" / "index.db"
    else:
        p = _platform_index_default(Path.home())
    p = p.absolute()
    dev = dev_home()
    if dev is not None:
        live = live_install()
        if live and _fold(_real(p)) == _fold(live["index"]):
            _refuse("index", p, dev)
    return p


def space(name: str) -> str:
    """Return the memory-root-relative path of a named space.

    Callers addressing the agent's own sub-trees should ask for them by name —
    `space("memory")` — rather than spelling the directory. What the name
    resolves to is then one config key rather than a sweep across the codebase.
    """
    return _read_config_spaces().get(name) or _DEFAULT_SPACES.get(name, name)


def space_dir(name: str) -> Optional[Path]:
    """The absolute path of a named space, or None when no vault resolves.

    Returns None on the same condition as `memory_root()`, so every existing
    graceful-skip on a falsy vault keeps working unchanged.
    """
    root = memory_root()
    if root is None:
        return None
    return root.joinpath(*space(name).split("/"))


def memory_root() -> Optional[Path]:
    """Return the root of the agent's own tree, or None when no vault resolves.

    This is `vault_path()` joined with `plugins.obsidian-vault.memory_root`.
    Callers addressing the agent's own content — personal/, projects/, _meta/,
    and the rest of the layout — want this. Callers addressing the repository or
    the operator's own notes want `vault_path()`: the corpus-write gate (which
    must see the git root), `notes_link_discovery` (which audits the operator's
    folders by design), and `vault_lint._obsidian_root` (which walks up for
    `.obsidian/` and lands correctly from either).

    An export — `$MEMORY_ROOT`, or its deprecated alias `$MEMORY_VAULT_PATH` —
    is returned as-is, WITHOUT joining the configured prefix. The variable names
    the memory tree to every consumer that reads it — `recall.py`, `reflect.py`
    and `capture.py` all join `personal/`, `projects/` and `_meta/` to it — so
    an export is already a memory root and joining a second prefix onto it would
    address `<vault>/agent/agent`. The hooks are what supply it, and they supply
    this. `vault_path()` derives the vault root from the same export.

    Returns None when no vault is accessible, matching `vault_path()`, so every
    existing graceful-skip on a falsy vault keeps working unchanged.
    """
    raw = memory_root_override()
    if raw:
        # Same fail-quiet-on-broken-export semantics as vault_path()'s env
        # branch: a set-but-wrong export is reported as "no vault", never
        # silently repaired into a different directory.
        p = Path(os.path.expanduser(raw))
        return refuse_live_vault(p) if p.is_dir() else None
    v = vault_path()
    if v is None:
        return None
    rel = _read_config_memory_root()
    if not rel:
        return v
    return v.joinpath(*rel.split("/"))


def _read_config_storage_backend(install_prefix: Optional[Path] = None) -> Optional[str]:
    """Read `storage.backend` from `<install-prefix>/.agentm-config.json`.

    Returns the stripped backend name when explicitly set; None otherwise.
    Graceful-skips silently on I/O or parse errors — never raises.
    Used by vault_path() to implement the V5-3 fail-loud guard.
    """
    if install_prefix is None:
        install_prefix = _agentm_install_prefix()
    config_path = install_prefix / ".agentm-config.json"
    if not config_path.is_file():
        return None
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        return None
    if not isinstance(data, dict):
        return None
    raw = data.get("storage.backend")
    if not isinstance(raw, str) or not raw.strip():
        return None
    return raw.strip()


def _read_config_state_mode(install_prefix: Optional[Path] = None) -> Optional[str]:
    """Read `state_mode` from `<install-prefix>/.agentm-config.json`.

    Returns the stripped-lowercase value ("local" / "backend") or None when the
    field is absent / empty / unreadable. This is the **device-level** run-mode
    config — read **vault-free** (mirrors `_read_config_vault_path`), so it works
    on a machine with no vault. Honors `$AGENTM_INSTALL_PREFIX`.

    Per Hardening I #44 task 3 / locked DC-8: config is on-host only; the vault
    holds data, never configuration. This is the second resolution layer in
    `_read_project_mode()` (under the per-repo `.harness/.project-mode` marker).

    V5-6 LC-5: legacy `state_mode: vault` aliases to `backend` at read time —
    no operator migration or config rewrite required.
    """
    if install_prefix is None:
        install_prefix = _agentm_install_prefix()
    config_path = install_prefix / ".agentm-config.json"
    if not config_path.is_file():
        return None
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        return None
    if not isinstance(data, dict):
        return None
    raw = data.get("state_mode")
    if not isinstance(raw, str):
        return None
    mode = raw.strip().lower() or None
    # LC-5: "vault" aliases to "backend" — no migration, no rewrite.
    if mode == "vault":
        return "backend"
    return mode


def vault_path() -> Optional[Path]:
    """Return the MemoryVault root if accessible, else None.

    Resolution order (first hit wins):
      1. The memory-root export — `$MEMORY_ROOT`, or its deprecated alias
         `$MEMORY_VAULT_PATH` — preserved as override for CI / debugging /
         per-session use. The export names the MEMORY root, so the vault root
         is derived from it: the configured `plugins.obsidian-vault.memory_root`
         is taken off its end when it is there (`<vault>/agent` → `<vault>`),
         and otherwise the layout is flat and the export is the vault root too
         (see `_vault_root_from_memory_root`). Before this, the same value was
         read as the vault root outright, so under any live export
         `vault_path() == memory_root()` and every vault-relative path — the
         corpus-write gate, `notes_link_discovery`, `vault_lint._obsidian_root`
         — was rooted one level too deep. Even when set to a non-existent
         path, env takes precedence: this branch returns None rather than
         falling through, so operators can detect + fix a broken export.
         (v4.5.1 locked DC-2.)
      2. `<install-prefix>/.agentm-config.json::plugins.obsidian-vault.vault_path`
         — the plugin-namespaced key written by `agentm_config --vault-path` (V5-7).
         Falls back to the legacy flat `vault_path` key; on first legacy-key read
         (plugin key absent) fires `_migrate_config_vault_path()` to write both
         the new key and `storage.backend=vault`. Install prefix honors
         `$AGENTM_INSTALL_PREFIX` for non-default setups.
      3. `None` — graceful-skip; same semantics as pre-v4.5.1 but now fires
         only when BOTH paths are empty.

    V5-3 fail-loud guard (LC-6): if `storage.backend=vault` is explicitly
    configured in the install config AND neither resolution path finds an
    accessible vault, raises `StorageBackendNotInstalledError`. A silent None
    return here would let the caller silently demote to device-local, which
    could mis-write or orphan the vault — that is the one failure this must
    never permit when the operator has explicitly requested vault storage.
    The env override (`$MEMORY_ROOT`) is excluded from the guard: it is
    a per-session escape hatch, so a missing-path env is treated as a
    broken export (still graceful-skip on the env branch).

    The directory must exist for the path to be returned.
    """
    raw = memory_root_override()
    if raw:
        p = Path(os.path.expanduser(raw))
        if not p.is_dir():
            return None
        refuse_live_vault(p)
        return refuse_live_vault(_vault_root_from_memory_root(p))
    result = refuse_live_vault(_read_config_vault_path())
    if result is None and _read_config_storage_backend() == "vault":
        raise StorageBackendNotInstalledError(
            "storage.backend is set to 'vault' in the install config but no "
            "vault_path is accessible. Set vault_path (run "
            "`agentm_config --vault-path <dir>`) or install the obsidian-vault "
            "plugin — never silently demoting to device-local (V5-3 LC-6)."
        )
    return result


def is_available() -> bool:
    """True iff MemoryVault is accessible."""
    return vault_path() is not None


# -----------------------------------------------------------------------------
# Project resolution (V4 #26 — vault-backed state)
# -----------------------------------------------------------------------------

# Canonical project-tree subdir under <vault>. V4 #26 renames
# `personal-projects/` → `projects/`. During the transition window (operators
# who haven't yet run rename-vault-personal-projects.sh), the legacy name
# remains as a fallback — see `_vault_projects_dir()` below.
_VAULT_PROJECTS_REL_NEW = "desk/projects"
_VAULT_PROJECTS_REL_LEGACY = "personal-projects"
# Filing-v2 2b: the newest generation is the vault-ROOT `projects/`, a sibling
# of the memory root. It is outside the memory-root backend (Locators are
# root-confined), so it resolves on a backend rooted at the vault root — the
# same backend when the layout is flat (memory root == vault root).
_VAULT_ROOT_PROJECTS_REL = "projects"


def _root_projects_dir(vault):
    """The vault-root `projects/` space, discovered never conjured (filing-v2
    2b). Flat layout: `<memory-root>/projects`. Nested layout — the memory
    root sits inside an Obsidian vault, witnessed by `.obsidian/` at the
    parent and none at the memory root itself: the sibling
    `<vault-root>/projects`. A memory root at the top of its own vault has no
    sibling, whatever directory named `Projects` sits beside it (its parent
    is the operator's home or a sync folder, where one is common and is not
    the vault's). None when no root space exists. Both rungs match the
    directory's exact case."""
    vault = Path(vault)
    flat = vault / "projects"
    if _is_dir_exact(flat):
        return flat
    parent = vault.parent
    if (parent / ".obsidian").is_dir() and not (vault / ".obsidian").is_dir():
        sibling = parent / "projects"
        if _is_dir_exact(sibling):
            return sibling
    return None


def _is_dir_exact(path):
    """`path` is a directory whose name matches exactly — on a case-insensitive
    filesystem a directory still spelled the retired way, `Projects` with the capital, would otherwise answer for it, and a vault the casing rename has not reached would read as renamed."""
    try:
        return path.is_dir() and any(p.name == path.name for p in path.parent.iterdir())
    except OSError:
        return False


def _project_group_segment(vault: Path, project: str) -> str:
    """The group segment a writer stamps for `project`, from where it lives:
    `projects` (the vault-root space, which save.py maps onto projects/) when
    that space holds it or exists with nothing older holding it;
    `desk/projects` when desk holds it; else the legacy name."""
    root = _root_projects_dir(vault)
    if root is not None and (root / project).is_dir():
        return "projects"
    if (Path(vault) / _VAULT_PROJECTS_REL_NEW / project).is_dir():
        return _VAULT_PROJECTS_REL_NEW
    if root is not None:
        return "projects"
    if (Path(vault) / _VAULT_PROJECTS_REL_NEW).is_dir():
        return _VAULT_PROJECTS_REL_NEW
    return _VAULT_PROJECTS_REL_LEGACY


def _root_projects_candidates(backend: "StorageBackend") -> list:
    """(backend, locator-parts) pairs where the root `projects/` space may sit,
    derived from the BACKEND's own root — never from global config — so a
    test fixture probes its own tree and the live machine probes the vault.

    Flat layout: `<backend-root>/projects` on the primary backend. Nested
    layout (the designed one — memory root `agent/` beside `projects/`): a
    second instance of the same synced backend class rooted one level up.
    The sibling is offered only in the nested layout, witnessed by `.obsidian/`
    at the parent and none at the root itself: a flat vault's parent is the
    operator's home or a sync folder, where a directory named `Projects` is
    common and is not the vault's — probing it would resolve every project
    into the operator's own tree. Never raises; a probe that cannot be built
    is simply absent.
    """
    out = []
    try:
        broot = Path(getattr(backend, "root"))
    except Exception:
        return out
    # The flat rung, only when the directory exists with exactly that name —
    # a case-insensitive filesystem would otherwise answer for a directory
    # still spelled the retired way, `Projects` with the capital, and read a
    # vault the casing rename has not reached as renamed.
    if _is_dir_exact(broot / _VAULT_ROOT_PROJECTS_REL):
        out.append((backend, (_VAULT_ROOT_PROJECTS_REL,)))
    try:
        if not bool(backend.capabilities.sync):
            return out
    except Exception:
        return out
    if (broot / ".obsidian").is_dir() or not (broot.parent / ".obsidian").is_dir():
        return out
    if not _is_dir_exact(broot.parent / _VAULT_ROOT_PROJECTS_REL):
        return out
    try:
        try:
            sibling = type(backend)(broot.parent, lock_root=getattr(backend, "_lock_root", None))
        except TypeError:
            sibling = type(backend)(broot.parent)
    except Exception:
        return out
    out.append((sibling, (_VAULT_ROOT_PROJECTS_REL,)))
    return out


def _vault_projects_dir(backend: "StorageBackend") -> "Locator":
    """Return a Locator for projects/ (or personal-projects/ as legacy fallback).

    Prefers the new (post-V4 #26) namespace. Falls back to the legacy name
    when the backend holds that layout. Returns the new Locator even if
    neither exists — callers that need to write should target the new layout.

    V5-6 de-vaulting: changed from vault: Path → backend: StorageBackend,
    returns Locator instead of Path, so the routing layer learns no filesystem
    assumption and the no-path-leak gate remains satisfied.
    """
    from storage_seam import Locator  # already registered at import; lazy avoids issues
    new = backend.resolve(_VAULT_PROJECTS_REL_NEW)
    if backend.exists(new):
        return new
    legacy = backend.resolve(_VAULT_PROJECTS_REL_LEGACY)
    if backend.exists(legacy):
        return legacy
    # Neither exists — return new (preferred) for caller to mkdir as needed.
    return new


def resolve_project(context: Optional[dict] = None) -> dict:
    """Return a resolution dict: {slug, project_locator, backend, project_root, layout}.

    Resolution chain (V5-6 de-vaulting — routing plane onto the storage seam):
      1. Read the project slug via `vault_project.read_vault_project(cwd)` —
         or take it from `context["project"]` for a project with no repo
         checkout, where `project_root` is None. An unsafe slug raises
         ``ValueError``.
      2. Obtain the active StorageBackend via backend_selection.select_backend().
      3. Resolve `backend.resolve("desk/projects", slug)` (new) or
         `backend.resolve("personal-projects", slug)` (legacy fallback).
      4. Build the resolution dict.

    Returns dict fields:
      - `slug`: project slug string, or None if unresolvable.
      - `project_locator`: Locator into the active backend at projects/<slug>/
                           (or legacy fallback), or None if unavailable.
      - `backend`: the active StorageBackend instance, or None if unavailable.
      - `project_root`: Path to the cwd / context-provided project root.
      - `layout`: "root" | "new" | "legacy" | "none" — which namespace layout
                  was used ("root" = the vault-root `projects/` generation).

    Pure function; no side effects. Safe to call from any phase / hook.

    Behavior-preserving (LC-1): on the obsidian-vault backend, project_locator
    maps to the same bytes at the same vault path as the pre-V5-6 vault_path
    field did — only the return type changes (Locator, not Path).
    """
    if context is None:
        context = {}

    named = context.get("project")
    if named is not None:
        # A project named by its slug, with no repo checkout (`--project SLUG`,
        # agentm-vault's resolve-the-project-homes): `project_root` is None, so
        # no repo-local `.project-mode` marker applies, and the process's own
        # cwd — possibly some other repo — is never read for one.
        slug = str(named).strip()
        if not slug or not _is_safe_plan_slug(slug):
            raise ValueError(
                f"unsafe project slug {named!r}: a slug must be a single path "
                f"component (no '/', '\\', or '..')."
            )
        project_root = None
    else:
        project_root = Path(context.get("cwd", Path.cwd()))

        # Defer vault_project import to here to avoid circular imports if any.
        sys.path.insert(0, str(_HERE)) if str(_HERE) not in sys.path else None
        import vault_project  # noqa: E402

        slug = vault_project.read_vault_project(project_root)
    if slug is None:
        return {
            "slug": None,
            "project_locator": None,
            "backend": None,
            "project_root": project_root,
            "layout": "none",
        }

    # Lazy import backend_selection to avoid the circular-import that would
    # result from a top-level import (backend_selection imports harness_memory).
    try:
        import backend_selection as _bs  # noqa: E402
    except Exception:
        # backend_selection itself unavailable — the genuinely unconfigured
        # device-local case; silent None is correct here.
        backend = None
    else:
        try:
            backend = _bs.select_backend()
        except (StorageBackendNotInstalledError, _bs.StorageSelectionError):
            # V5-3 fail-loud guard (LC-6): an explicitly-configured backend
            # that can't be produced must never silently demote to
            # device-local — propagate so the caller (a phase / hook /
            # writer) surfaces it instead of quietly writing to the wrong
            # place. This is the exact bug agentmEngine#1 named: the prior
            # bare `except Exception` swallowed both error types here.
            raise
        except Exception:
            backend = None

    if backend is None:
        return {
            "slug": slug,
            "project_locator": None,
            "backend": None,
            "project_root": project_root,
            "layout": "none",
        }

    for root_backend, parts in _root_projects_candidates(backend):
        root_loc = root_backend.resolve(*parts, slug)
        if root_backend.exists(root_loc):
            return {
                "slug": slug,
                "project_locator": root_loc,
                "backend": root_backend,
                "project_root": project_root,
                "layout": "root",
            }

    new_loc = backend.resolve(_VAULT_PROJECTS_REL_NEW, slug)
    if backend.exists(new_loc):
        return {
            "slug": slug,
            "project_locator": new_loc,
            "backend": backend,
            "project_root": project_root,
            "layout": "new",
        }

    legacy_loc = backend.resolve(_VAULT_PROJECTS_REL_LEGACY, slug)
    if backend.exists(legacy_loc):
        return {
            "slug": slug,
            "project_locator": legacy_loc,
            "backend": backend,
            "project_root": project_root,
            "layout": "legacy",
        }

    # Project not yet present — a new project is created in the root space
    # when that space exists (filing-v2 2b), else on the memory-root layout.
    # Callers that need to mkdir do so explicitly.
    for root_backend, parts in _root_projects_candidates(backend):
        if root_backend.exists(root_backend.resolve(*parts)):
            return {
                "slug": slug,
                "project_locator": root_backend.resolve(*parts, slug),
                "backend": root_backend,
                "project_root": project_root,
                "layout": "root",
            }
    return {
        "slug": slug,
        "project_locator": new_loc,
        "backend": backend,
        "project_root": project_root,
        "layout": "new",
    }


def _state_backend_target(resolution: dict) -> Optional[tuple]:
    """Resolve the synced-backend project directory that holds this project's
    state, or ``None`` when state lives device-local in ``<project_root>/.harness/``.

    The project directory itself is the state root (agentm-vault § Projects and
    tasks): tasks under ``tasks/``, machine files under ``desk/``. The
    discriminator (ADR 0020 — amends the V5-3 device-local cutover, ADR 0018
    DC-1):

      - **explicit force-local** — ``_read_project_mode(resolution) == "local"``
        (a repo-local ``.harness/.project-mode`` marker or device-level
        ``state_mode=local``) → ``None``: the per-repo / per-device opt-out wins
        over any backend (preserves DC-2 / DC-8).
      - **synced backend present** — the resolution carries a ``backend`` whose
        ``capabilities.sync`` is ``True`` (the obsidian-vault backend) plus a
        ``project_locator`` → return ``(backend, project_locator, backend_root)``
        so reads/writes route through the backend verbs (vault_mutex + content-hash
        CAS + atomic_write) and discovery resolves the real project directory.
      - **otherwise** — no backend, a device-local (``sync=False``) backend, or a
        backend missing a ``root`` → ``None``: device-local fallback. This is the
        graceful degradation a vault-absent machine relies on (``select_backend``
        yields ``None`` or a device-local backend there).

    Duck-typed on ``capabilities.sync`` + ``root`` (never ``isinstance``), so the
    engine never imports the vault plugin and the process-seam import-direction
    gate stays green. ``_read_project_mode`` is defined below; module-level late
    binding makes the forward reference safe (resolved at call time, not import).
    """
    if _read_project_mode(resolution) == "local":
        return None
    backend = resolution.get("backend")
    locator = resolution.get("project_locator")
    if backend is None or locator is None:
        return None
    try:
        if not backend.capabilities.sync:
            return None
    except Exception:
        # A backend that can't answer its capabilities is not a vault we trust —
        # degrade to device-local rather than risk a wrong-tree write.
        return None
    backend_root = getattr(backend, "root", None)
    if backend_root is None:
        return None
    return backend, locator, Path(backend_root)


# The repo-local state directory: a project with no vault keeps its plans here
# as a flat pair, `PLAN.md` or `PLAN-<slug>.md` beside its progress log ([LC-3]).
_LOCAL_STATE_DIRNAME = ".harness"


def state_dir(resolution: dict) -> Optional[Path]:
    """Where this project's plans live: its own vault directory on a synced
    backend, else the repo-local ``.harness/``.

    On a synced backend (the obsidian vault) this is the project directory —
    ``<vault>/projects/<slug>/`` — and its plans are the tasks under ``tasks/``.
    Otherwise — no vault, a device-local backend, or a ``.project-mode=local``
    opt-out — it is ``<project_root>/.harness/``, where a project with no vault
    keeps a flat pair ([LC-3]). ``None`` only when neither a synced backend nor
    a ``project_root`` is available.

    Used by `list-plans`, `queue_status_lite` and the coordinator scripts to find
    every plan. Pure path construction; does not check existence.
    """
    root = project_state_root(resolution)
    if root is not None:
        return root
    return local_state_dir(resolution)


def local_state_dir(resolution: dict) -> Optional[Path]:
    """The repo-local ``<project_root>/.harness/`` of a project with no vault,
    or ``None`` on a synced backend (whose state is its vault directory) or
    with no ``project_root``."""
    if _state_backend_target(resolution) is not None:
        return None
    root = resolution.get("project_root")
    return Path(root) / _LOCAL_STATE_DIRNAME if root else None


def project_state_root(resolution: dict) -> Optional[Path]:
    """The project's own directory in the vault — its state root — or None off a
    synced backend.

    Since the projects migration a project keeps its state in its skeleton:
    tasks under `tasks/`, machine files (the board mirror, `features.json`,
    session markers, packs) under `desk/`, designs under `designs/`
    (agentm-vault § Projects and tasks). A writer composes its path from here,
    never from a directory beside it. None — no vault, a device-local backend,
    or a `.project-mode=local` opt-out — means the project has no vault
    directory, and the caller keeps its state somewhere of its own."""
    target = _state_backend_target(resolution)
    locator = resolution.get("project_locator")
    if target is None or locator is None:
        return None
    _backend, _state_loc, backend_root = target
    return backend_root.joinpath(*locator.parts)


def list_plan_files(state: Path) -> list:
    """Every plan file under `state`, the directory `state_dir` answers.

    A project directory in the vault holds its plans as tasks: each
    `tasks/<name>/plan.md`, finished or not, sorted by name. The ``list-plans``
    verb leaves the finished tasks out (``_task_is_finished``); the dashboards
    that call this want them. A repo-local ``.harness/`` — a project with no
    vault ([LC-3]) — holds a flat pair instead: the singleton ``PLAN.md`` first,
    then ``PLAN-<slug>.md`` alphabetically; the repo's own ``tasks/`` is not plan
    state. Archived plans (``PLAN.archive.*`` — the ``PLAN-*`` glob skips them)
    and GDrive conflict copies (``_conflict_family``) are left out.
    Used by the ``list-plans`` CLI verb and the coordinator scripts.
    """
    state = Path(state)
    files = []
    if state.name == _LOCAL_STATE_DIRNAME:
        singleton = state / "PLAN.md"
        if singleton.is_file():
            files.append(singleton)
        for p in sorted(state.glob("PLAN-*.md")):
            if p.is_file() and _conflict_family(p.name) is None:
                files.append(p)
        return files
    for p in sorted((state / _TASKS_DIRNAME).glob("*/plan.md")):
        if p.is_file() and _is_safe_plan_slug(p.parent.name):
            files.append(p)
    return files


def _task_is_finished(plan_path: Path) -> bool:
    """True when `plan_path` is a task's plan and the tracker beside it is final
    (`done` or `dropped`).

    Before the projects migration a finished plan left the listing by moving
    into `archive/`. A task never moves, so its tracker is the only thing that
    says it is over, and the `list-plans` verb reads it: without this, every
    session start in agentm listed 172 tasks, 164 of them done, as active plans
    (2026-09-17). A flat plan is never judged here, and a missing tracker or
    one that does not parse leaves the task listed: an unreadable tracker is
    `check-tracker-schema`'s to report, not a reason to hide the work."""
    if plan_path.name != "plan.md" or plan_path.parent.parent.name != _TASKS_DIRNAME:
        return False
    tracker_path = plan_path.parent / "tracker.md"
    if not tracker_path.is_file():
        return False
    try:
        import tracker  # the one tracker schema (agentm-vault plan 09)
        return tracker.read(tracker_path)[0].status in tracker.FINAL
    except Exception:
        return False


# -----------------------------------------------------------------------------
# State-mode resolution and machine files
# -----------------------------------------------------------------------------


def _reset_warn_state() -> None:
    """Test-only: clear the vault-path migration warning flag. Not part of the
    public API."""
    global _warned_vault_path_migration
    _warned_vault_path_migration = False


def _read_mode_marker(path: Path) -> Optional[str]:
    """Return the stripped-lowercase contents of a `.project-mode` marker file,
    or None when the file is absent / unreadable / empty.

    An empty (whitespace-only) marker is treated as absent so a stray blank
    file doesn't accidentally override a meaningful marker elsewhere.
    """
    if path.is_file():
        try:
            text = path.read_text(encoding="utf-8").strip().lower()
        except OSError:
            return None
        return text or None
    return None


def _read_project_mode(resolution: dict) -> Optional[str]:
    """Resolve the effective state mode for this project.

    Returns the mode value (e.g. "local") or None when nothing resolves
    (the default, vault-backed mode).

    Resolution — **two on-host layers, no vault involved** (locked DC-2/DC-8;
    config is on-host only, the vault holds data not configuration):

      1. Repo-local marker ``<project_root>/.harness/.project-mode`` — the
         optional **per-repo override**, in the repo so it is reachable with no
         vault. Wins when present.
      2. ``state_mode`` in ``<install-prefix>/.agentm-config.json`` — the
         **device-level default** ("how agentm runs on this machine"), read
         vault-free via ``_read_config_state_mode``.

    There is **no in-vault marker layer** — configuration never lives in the
    vault. The mode is never inferred from a missing ``vault_path`` (DC-3:
    that is ambiguous and would split-brain a transiently-unreachable vault).

    A project named by slug has no checkout (`project_root` present and None),
    so only the device-level layer applies to it; another repo's marker in the
    process's cwd is never read in its place.
    """
    if "project_root" in resolution and resolution["project_root"] is None:
        return _read_config_state_mode()
    project_root = resolution.get("project_root") or Path.cwd()

    # 1. Repo-local marker — per-repo override, on-host, vault-independent.
    repo_local = _read_mode_marker(Path(project_root) / ".harness" / ".project-mode")
    if repo_local is not None:
        # LC-5: "vault" in .project-mode aliases to "backend" at read time.
        return "backend" if repo_local == "vault" else repo_local

    # 2. Device-level default — state_mode in .agentm-config.json (on-host).
    # _read_config_state_mode() already normalizes "vault" → "backend" (LC-5).
    return _read_config_state_mode()


# The project directory's home for the files a session does not open — the
# board mirror, `project.json`, `features.json`, session markers, packs
# (agentm-vault § Projects and tasks).
_DESK_DIRNAME = "desk"


def _read_repo_local_state_file(project_root: Path, filename: str) -> str:
    """Read ``<project_root>/.harness/<filename>``, the repo-local home of a
    project with no vault ([LC-3]); "" when absent or unreadable."""
    local = Path(project_root) / _LOCAL_STATE_DIRNAME / filename
    if local.is_file():
        try:
            return local.read_text(encoding="utf-8")
        except OSError as exc:
            print(
                f"[harness_memory] failed to read {local}: {exc}",
                file=sys.stderr,
            )
    return ""


def read_machine_file(resolution: dict, filename: str) -> str:
    """Read one of the project's machine files (``project.json`` and its kind),
    honoring the active storage backend.

    On a synced backend not opted out via ``.project-mode=local`` the file is in
    the project directory's ``desk/``, read through the backend verb, so the
    engine does no raw vault path I/O; a missing file reads as "". Otherwise it
    is ``<project_root>/.harness/<filename>``, "" when absent ([LC-3]).
    """
    target = _state_backend_target(resolution)
    if target is not None:
        backend, project_loc, _backend_root = target
        try:
            return backend.read(project_loc.child(_DESK_DIRNAME, filename))
        except FileNotFoundError:
            return ""
        except Exception as exc:  # a backend read error degrades to absent, not crash
            print(
                f"[harness_memory] failed to read {filename} from backend: {exc}",
                file=sys.stderr,
            )
            return ""
    project_root = resolution.get("project_root") or Path.cwd()
    return _read_repo_local_state_file(project_root, filename)


def write_machine_file(resolution: dict, filename: str, content: str) -> Path:
    """Write one of the project's machine files, honoring the active storage
    backend, and return the path written.

    On a synced backend the write routes through ``backend.write()`` — the full
    V5-0 stack (vault_mutex + content-hash CAS + atomic_write) — and lands in the
    project directory's ``desk/``. Otherwise it writes
    ``<project_root>/.harness/<filename>`` (atomic_write only — each checkout owns
    its own ``.harness/``, nothing to lock). ``read_machine_file`` reads the same
    place, so a read-modify-write never splits across two homes.
    """
    target = _state_backend_target(resolution)
    if target is not None:
        backend, project_loc, backend_root = target
        loc = project_loc.child(_DESK_DIRNAME, filename)
        backend.write(loc, content)
        return backend_root.joinpath(*loc.parts)
    project_root = resolution.get("project_root") or Path.cwd()
    return _write_repo_local_state_file(project_root, filename, content)


def _write_repo_local_state_file(project_root: Path, filename: str, content: str) -> Path:
    """Local-mode write path: write to <project_root>/.harness/<filename>.

    Used when the effective `.project-mode` = "local" (DC-2/DC-3). Same
    atomic-write semantics as the vault path. Works with no vault configured.
    """
    target = Path(project_root) / _LOCAL_STATE_DIRNAME / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    # V5-0: repo-local path (not the shared GDrive vault) — partitioned by
    # construction (each checkout owns its own .harness/), so NO vault mutex.
    # Still route through atomic_write to gain the fsync + bytes-mode LF the
    # bare write_text lacked (DC-2: torn-write safety without needless locking).
    return atomic_write(target, content)


def append_progress(resolution: dict, text: str, *, plan_arg: Optional[str] = None) -> Optional[Path]:
    """Append `text` to the active plan's progress log; return the log's path,
    or None when the log is absent or empty — a plan that has not started one.

    The plan is the one ``resolve_active_plan`` answers, so a task's
    ``tasks/<name>/progress.md`` and a repo-local flat pair's log are both
    reached, and a bare call on a project that keeps its plans in tasks raises
    ``TaskNameRequired`` rather than guessing. On a synced backend the append is
    a read and a ``backend.write()`` under the vault's lock; off it, an atomic
    write of the repo-local file. Used by the compaction marker.
    """
    active = resolve_active_plan(resolution, plan_arg=plan_arg)
    target = _state_backend_target(resolution)
    if active.layout == "task" and target is not None:
        backend, project_loc, backend_root = target
        loc = project_loc.child(
            *_task_home_parts(resolution, active.slug), active.slug, "progress.md")
        try:
            current = backend.read(loc)
        except FileNotFoundError:
            return None
        if not (current or "").strip():
            return None
        backend.write(loc, current + text)
        return backend_root.joinpath(*loc.parts)
    local = local_state_dir(resolution)
    if local is None:
        return None
    path = local / active[1]
    current = _read_repo_local_state_file(local.parent, active[1])
    if not current.strip():
        return None
    return atomic_write(path, current + text)


# -----------------------------------------------------------------------------
# Active-plan resolution (V5-10 part 1: named multi-plan state)
# -----------------------------------------------------------------------------

# A worker session works exactly one plan. On a synced backend every plan is a
# task, `tasks/NNN-<verb-slug>/` in the project directory; a project with no
# vault keeps a flat pair in its repo-local `.harness/` ([LC-3]). *Which* plan a
# session owns is resolved here: explicit arg → a sticky worktree-local marker →
# a bare call, which only a project with no vault can answer. The marker is
# WRITTEN by the worktree-spawn helper; this is the READER plus its loud-error
# contract.

_PLAN_PREFIX = "PLAN-"
_PROGRESS_PREFIX = "progress-"
_SINGLETON_PLAN = ("PLAN.md", "progress.md")


class ActivePlanError(RuntimeError):
    """The `.harness/active-plan` marker exists but does not resolve to a present,
    non-empty plan — a task's `plan.md`, or `PLAN-<name>.md` in a repo-local
    `.harness/` — or a name matches two tasks.

    Raised instead of silently falling back to some other plan. A worktree bound
    to plan "foo" whose plan file vanished must NOT quietly run another one —
    that is exactly the worker→plan mis-binding the V5-10 design calls out (Risk
    #7). Fail loud so the operator fixes the binding rather than letting two
    workers stomp one plan.
    """


def _read_active_plan_marker(project_root: Path) -> tuple[bool, Optional[str]]:
    """Read `<project_root>/.harness/active-plan`.

    Returns `(present, raw)`:
      - `(False, None)` — the marker file is absent (→ singleton default).
      - `(True, "<text>")` — the file exists; `raw` is its stripped contents
        ("" if blank). **Case-preserving** (unlike `_read_mode_marker`, which
        lowercases for `.project-mode`) — plan slugs may be case-sensitive.

    The present-vs-absent distinction is load-bearing: an *absent* marker is the
    back-compat singleton path, but a *present-but-blank* marker is a dangling
    binding the caller must treat as an error, not as "no marker".
    """
    path = Path(project_root) / ".harness" / "active-plan"
    if not path.is_file():
        return (False, None)
    try:
        return (True, path.read_text(encoding="utf-8").strip())
    except OSError as exc:
        raise ActivePlanError(
            f"cannot read {path}: {exc}. Refusing to fall back to the singleton "
            f"PLAN.md while an active-plan marker is present."
        ) from exc


def _normalize_plan_name(raw: str) -> Optional[str]:
    """Reduce a plan reference to its bare slug.

    Accepts the slug ("foo"), the filename ("PLAN-foo.md"), or the stem
    ("PLAN-foo") — all yield "foo". Returns None for an empty string or an
    explicit singleton reference ("PLAN" / "PLAN.md"), signalling "no named plan"
    so the caller falls through to the unnamed default.
    """
    s = (raw or "").strip()
    if s.endswith(".md"):
        s = s[: -len(".md")]
    if s.startswith(_PLAN_PREFIX):
        s = s[len(_PLAN_PREFIX):]
    if not s or s == "PLAN":
        return None
    return s


def _is_safe_plan_slug(slug: str) -> bool:
    """A plan slug must be a single path component so it can't escape the
    directory it is joined onto — `tasks/<slug>/` or `PLAN-<slug>.md`. Rejects
    separators, parent refs and a colon: on Windows `D:evil` joined onto the
    vault is a drive-relative path that leaves it."""
    return (
        slug not in (".", "..")
        and "/" not in slug
        and "\\" not in slug
        and ":" not in slug
        and "\x00" not in slug
    )


def _plan_pair(slug: Optional[str]) -> tuple[str, str]:
    """Map a normalized slug to its `(plan_filename, progress_filename)` pair.
    `None` → the singleton; "foo" → ("PLAN-foo.md", "progress-foo.md")."""
    if slug is None:
        return _SINGLETON_PLAN
    return (f"{_PLAN_PREFIX}{slug}.md", f"{_PROGRESS_PREFIX}{slug}.md")


_TRACKER_PREFIX = "tracker-"
_SINGLETON_TRACKER = "tracker.md"
# The task layout (agentm-vault § Projects and tasks): a task is a directory
# under its project, `tasks/<name>/`, holding `plan.md`, `progress.md` and
# `tracker.md`. On a synced backend it is the only layout; the resolver reads
# nothing else there.
_TASKS_DIRNAME = "tasks"
_TASK_FILES = ("plan.md", "progress.md", "tracker.md")
# A closed task's directory moves, whole and under its own name, to the
# project's `completed/tasks/` two weeks after its tracker reads `done` or
# `dropped` (agentm-vault, the 2026-09-24 rulings, section 2). Every reader that
# finds a task by its name looks there too, so a moved task still resolves and
# its number and slug stay taken. The listers of live work stay on `tasks/`.
_COMPLETED_TASKS_PARTS = ("completed", _TASKS_DIRNAME)
# A task's name is its directory name, number included — `NNN-<verb-slug>`. The
# number is its place in creation order; the slug is the part you remember. Both
# forms find it, and `--name <verb-slug>` refuses by name when two tasks share
# the slug (agentm-vault plan 10, the operator's ruling 9).
_TASK_DIR = re.compile(r"^(\d{3})-(.+)$")


class TaskNameRequired(RuntimeError):
    """A bare call on a project that keeps its plans in numbered tasks.

    Every project on a synced backend does: each plan lives in its own
    `tasks/NNN-<verb-slug>/`, and there is no singleton `PLAN.md` to fall back
    to. Answering with one would name a file that will never exist, so the
    resolver refuses and the caller asks which task. Both entry points map it to
    exit 4, which is the code the crickets development-lifecycle release handles.
    """


def _tracker_name(slug: Optional[str]) -> str:
    """The tracker beside a repo-local flat pair: `tracker-<slug>.md`, or
    `tracker.md` beside the singleton."""
    return _SINGLETON_TRACKER if slug is None else f"{_TRACKER_PREFIX}{slug}.md"


class ActivePlan(tuple):
    """The active `(plan, progress)` pair, with the tracker beside it.

    It unpacks and compares as the pair `resolve_active_plan` has always
    returned, so every caller written against that pair — the process seam, the
    `resolve-active-plan` verb, and crickets through both — reads what it read
    before. The tracker, the layout and the slug ride along as attributes.

    `layout` is ``"task"`` for `tasks/<name>/` on a synced backend, where all
    three are absolute paths, and ``"local"`` for `PLAN-<slug>.md` beside
    `progress-<slug>.md` in a repo-local `.harness/`, where all three are bare
    filenames. `active_plan_paths` composes both into paths.
    """

    def __new__(cls, plan: str, progress: str, *, tracker: str, layout: str,
                slug: Optional[str]) -> "ActivePlan":
        self = super().__new__(cls, (plan, progress))
        self.tracker = tracker
        self.layout = layout
        self.slug = slug
        return self

    def __repr__(self) -> str:
        return (f"ActivePlan(plan={self[0]!r}, progress={self[1]!r}, "
                f"tracker={self.tracker!r}, layout={self.layout!r})")


def _local_plan(slug: Optional[str]) -> ActivePlan:
    """The repo-local flat pair for `slug` — a project with no vault ([LC-3])."""
    plan, progress = _plan_pair(slug)
    return ActivePlan(plan, progress, tracker=_tracker_name(slug), layout="local", slug=slug)


def _dir_names(d: Optional[Path]) -> set:
    """The task-shaped directory names in `d`. `tasks/` is the vault's projects
    shape; a device-local `.harness/` sits in a repo, and the repo's own
    `tasks/` is not plan state, so a caller off a synced backend passes None."""
    if d is None or not d.is_dir():
        return set()
    return {p.name for p in d.iterdir() if p.is_dir() and _is_safe_plan_slug(p.name)}


def _task_dir_names(resolution: dict) -> list:
    """Every task directory under the project, open and completed, sorted — the
    names as they are. A completed task keeps its name, so its number and its
    verb slug stay taken: `/plan` numbers past it and refuses a name that would
    share either."""
    root = project_state_root(resolution)
    if root is None:
        return []
    return sorted(_dir_names(root / _TASKS_DIRNAME)
                  | _dir_names(root.joinpath(*_COMPLETED_TASKS_PARTS)))


def _task_home_parts(resolution: dict, name: str) -> tuple:
    """The folder task `name` sits in, as parts under the project directory:
    `tasks/` while it is open, `completed/tasks/` once the night has moved it.
    A name in neither is a task still to be placed, and it goes under `tasks/`."""
    root = project_state_root(resolution)
    if (root is not None and not (root / _TASKS_DIRNAME / name).is_dir()
            and root.joinpath(*_COMPLETED_TASKS_PARTS, name).is_dir()):
        return _COMPLETED_TASKS_PARTS
    return (_TASKS_DIRNAME,)


def _match_task_dirs(names: list, slug: str) -> list:
    """Every task directory `slug` names: its own directory name when it is one,
    else every directory whose number the slug is the remainder of. An exact
    directory name is never ambiguous, so it short-circuits."""
    if slug in names:
        return [slug]
    matched = []
    for name in names:
        m = _TASK_DIR.match(name)
        if m is not None and m.group(2) == slug:
            matched.append(name)
    return matched


def _resolve_task_dir(resolution: dict, slug: str) -> Optional[str]:
    """The one task directory `slug` names, None when no task carries it.

    Raises `ActivePlanError` when two do: two tasks sharing a verb slug is a real
    ambiguity, and guessing which one a session meant is the mis-binding the
    marker's loud-error contract exists to prevent. The message names both, so
    the numbered form is there to copy."""
    names = _task_dir_names(resolution)
    matched = _match_task_dirs(names, slug)
    if len(matched) > 1:
        raise ActivePlanError(
            f"{len(matched)} tasks share the slug {slug!r}: "
            + ", ".join(matched)
            + ". A task's name is its directory name, number included — name the "
            "one you mean."
        )
    return matched[0] if matched else None


def _task_at(resolution: dict, name: str) -> ActivePlan:
    """The `ActivePlan` for the task directory `name`, in whichever of `tasks/`
    and `completed/tasks/` holds it. Composes paths and writes nothing."""
    task = project_state_root(resolution).joinpath(*_task_home_parts(resolution, name), name)
    plan, progress, tracker = (str(task / leaf) for leaf in _TASK_FILES)
    return ActivePlan(plan, progress, tracker=tracker, layout="task", slug=name)


def _task_plan(resolution: dict, slug: str) -> Optional[ActivePlan]:
    """The task `slug` names, or None when no task with a plan carries it.

    `slug` is a task's own directory name (`042-build-the-brief`) or the verb
    slug inside it (`build-the-brief`); either finds the one task, and two tasks
    sharing a verb slug raise rather than resolve. A task whose `plan.md` is
    absent or blank is not there. Read through the backend verb, like every other
    state read here."""
    backend, project_loc, _backend_root = _state_backend_target(resolution)
    name = _resolve_task_dir(resolution, slug)
    if name is None:
        return None
    try:
        body = backend.read(project_loc.child(
            *_task_home_parts(resolution, name), name, "plan.md"))
    except Exception:  # absent, unreadable or refused: not a task
        return None
    if not (body or "").strip():
        return None
    return _task_at(resolution, name)


def _next_task_number(names: list) -> str:
    """The next free three-digit prefix: one past the highest a task carries, or
    `001` on a project whose tasks are all unnumbered or absent."""
    used = []
    for name in names:
        m = _TASK_DIR.match(name)
        if m is not None:
            used.append(int(m.group(1)))
    return f"{(max(used) + 1) if used else 1:03d}"


def _keeps_plans_in_tasks(resolution: dict) -> bool:
    """Whether this project keeps its plans in numbered tasks: every project on
    a synced backend does. A repo with no vault, a device-local backend and a
    `.project-mode=local` opt-out read False and keep the repo-local flat pair.

    Nothing on disk is consulted. The migration once left this keyed on a
    directory's absence, and a writer that recreated that directory silently
    turned a migrated project's bare call back into the retired singleton
    (agentm-vault plan 15)."""
    return _state_backend_target(resolution) is not None


def _placed_task(resolution: dict, slug: str) -> ActivePlan:
    """Where a new plan for `slug` goes: a new `tasks/NNN-<verb-slug>/` with the
    next free number.

    Composes the path and writes nothing — `/plan` writes the plan there, and the
    directory is what makes the task exist.

    A directory the name already finds, with no plan in it yet (an interrupted
    `/plan`), is reused rather than joined by a second one. A numbered name whose
    number or verb slug another task holds is refused: placing it would make two
    tasks answer one name, the ambiguity the lookup refuses."""
    names = _task_dir_names(resolution)
    existing = _match_task_dirs(names, slug)
    if len(existing) == 1:
        return _task_at(resolution, existing[0])
    m = _TASK_DIR.match(slug)
    if m is None:
        return _task_at(resolution, f"{_next_task_number(names)}-{slug}")
    # A slug the operator typed with its number already on it keeps that number;
    # re-prefixing it would make `001-042-build-the-brief`.
    for name in names:
        held = _TASK_DIR.match(name)
        if held is not None and (held.group(1) == m.group(1) or held.group(2) == m.group(2)):
            raise ActivePlanError(
                f"{slug!r} would share {'its number' if held.group(1) == m.group(1) else 'its verb slug'} "
                f"with {name}. Name that task, or a new name with neither."
            )
    return _task_at(resolution, slug)


def resolve_active_plan(
    resolution: dict, *, plan_arg: Optional[str] = None
) -> ActivePlan:
    """Resolve which plan this session owns.

    On a synced backend every plan is a task, and a call answers one of three
    ways: the task a name finds, a new numbered task for a name that finds none,
    or ``TaskNameRequired`` (exit 4) for a bare call. A project with no vault —
    no backend, a device-local one, or a ``.project-mode=local`` opt-out — keeps
    a flat pair in its repo-local ``.harness/`` ([LC-3]) and resolves it by the
    same precedence.

    Precedence — first hit wins:

      1. **explicit `plan_arg`** — the caller named a plan (e.g. `/work foo`).
         Normalized, so "foo" / "PLAN-foo.md" / "PLAN-foo" all name the same
         plan. On a synced backend it is a task's own directory name
         (`042-build-the-brief`) or the verb slug inside it (`build-the-brief`);
         two tasks sharing a verb slug raise ``ActivePlanError`` naming both, and
         a name no task carries is **placed**: `tasks/NNN-<verb-slug>/` with the
         next free number, composed and never written. A name that normalizes to
         the singleton ("PLAN" / "PLAN.md" / "") is a bare call there. With no
         vault it names the pair `PLAN-<slug>.md`, unchecked — naming a plan is
         the caller's deliberate choice. Raises ``ValueError`` on a slug that is
         not a single path component (traversal guard).
      2. **worktree-local `<project_root>/.harness/active-plan`** — the sticky
         binding written by the worktree-spawn helper. If the file is
         **present**, it MUST resolve to a present, non-empty plan — the task it
         names, or `PLAN-<name>.md` in the repo-local `.harness/`; otherwise
         ``ActivePlanError``. A present-but-blank, malformed, or dangling marker
         never degrades to another plan (Risk #7).
      3. **a bare call** — no arg, no marker. ``TaskNameRequired`` on a synced
         backend; the singleton ``("PLAN.md", "progress.md")`` with no vault.

    Reader only: never writes the marker. Returns an ``ActivePlan``: the
    `(plan, progress)` pair — absolute paths for a task, bare filenames for a
    repo-local pair — with `.tracker` beside it. Compose paths with
    ``active_plan_paths``.
    """
    tasks = _keeps_plans_in_tasks(resolution)

    # 1. Explicit arg — highest precedence, the caller's deliberate choice.
    if plan_arg is not None:
        slug = _normalize_plan_name(plan_arg)
        if slug is not None and not _is_safe_plan_slug(slug):
            raise ValueError(
                f"unsafe plan name {plan_arg!r}: a plan slug must be a single "
                f"path component (no '/', '\\', or '..')."
            )
        if not tasks:
            return _local_plan(slug)
        if slug is None:
            raise TaskNameRequired(_task_name_message(resolution))
        return _task_plan(resolution, slug) or _placed_task(resolution, slug)

    # 2. Worktree-local sticky binding. Present ⇒ must resolve, else raise loud.
    project_root = Path(resolution.get("project_root") or Path.cwd())
    present, raw = _read_active_plan_marker(project_root)
    if present:
        slug = _normalize_plan_name(raw or "")
        if slug is None or not _is_safe_plan_slug(slug):
            raise ActivePlanError(
                f".harness/active-plan exists in {project_root} but is blank or "
                f"names no usable plan (raw={raw!r}). A present-but-dangling "
                f"binding must not silently fall back to another plan "
                f"(V5-10 Risk #7). Write a plan name into the marker, or remove it."
            )
        if tasks:
            task = _task_plan(resolution, slug)
            if task is None:
                raise ActivePlanError(
                    f".harness/active-plan binds this session to {slug!r}, but no "
                    f"task of {resolution.get('slug')!r} carries that name with a "
                    f"plan (tasks/{slug}/plan.md or tasks/NNN-{slug}/plan.md). "
                    f"Refusing to guess another plan — that would mis-bind this "
                    f"worker. Restore the task's plan or fix the marker."
                )
            return task
        active = _local_plan(slug)
        if not _read_repo_local_state_file(project_root, active[0]).strip():
            raise ActivePlanError(
                f".harness/active-plan binds this session to {active[0]!r}, but "
                f"that plan is absent or empty in {project_root / _LOCAL_STATE_DIRNAME}. "
                f"Refusing to fall back to the singleton PLAN.md — that would "
                f"mis-bind this worker to another plan. Restore {active[0]!r} or "
                f"fix the marker."
            )
        return active

    # 3. A bare call. A project that keeps its plans in tasks has no singleton,
    #    so it refuses and the caller names the task (agentm-vault plan 10).
    if tasks:
        raise TaskNameRequired(_task_name_message(resolution))
    return _local_plan(None)


def _task_name_message(resolution: dict) -> str:
    return (
        f"{resolution.get('slug') or 'this project'} keeps its plans in numbered "
        f"tasks and has no singleton PLAN.md. Name the task: "
        f"`--plan <NNN-verb-slug>` or `--plan <verb-slug>`."
    )


def task_paths(resolution: dict, name: str) -> Optional[tuple[Path, Path, Path]]:
    """An existing task's `(plan, progress, tracker)`, found by its directory
    name or the verb slug inside it; None when no task with a plan carries the
    name, or the project keeps no tasks (it has no synced backend).

    A reader for a caller that has a project and a name but no checkout — the
    `resolve-active-plan --project` form (agentm-vault, crickets task 101's
    ruling 9). Unlike `resolve_active_plan` it reads no `.harness/active-plan`
    marker and never places a new task: a name no task carries is no such plan.
    The paths are composed the way `list_plan_files` composes a task's plan, so
    a caller can pair the two.

    Raises ``ValueError`` on an unsafe or empty name, and ``ActivePlanError``
    when two tasks share the verb slug.
    """
    slug = _normalize_plan_name(name)
    if slug is None or not _is_safe_plan_slug(slug):
        raise ValueError(
            f"{name!r} names no task: a task's name is its directory name or the "
            f"verb slug inside it, a single path component."
        )
    if not _keeps_plans_in_tasks(resolution):
        return None
    active = _task_plan(resolution, slug)
    if active is None:
        return None
    return (Path(active[0]), Path(active[1]), Path(active.tracker))


def active_plan_paths(
    resolution: dict, *, plan_arg: Optional[str] = None
) -> Optional[tuple[Path, Path, Path]]:
    """The active plan's `(plan, progress, tracker)` as paths.

    A task's are absolute already; a repo-local pair's names join
    `<project_root>/.harness/`. None when a repo-local pair has no project root
    to join. Raises whatever `resolve_active_plan` raises, before that check, so
    a dangling marker is loud even then.
    """
    active = resolve_active_plan(resolution, plan_arg=plan_arg)
    if active.layout == "task":
        return (Path(active[0]), Path(active[1]), Path(active.tracker))
    local = local_state_dir(resolution)
    if local is None:
        return None
    return (local / active[0], local / active[1], local / active.tracker)


# -----------------------------------------------------------------------------
# Concurrency primitives (V4 #26 task 4; V5-0 content-hash CAS + atomic_write)
# -----------------------------------------------------------------------------

# `ConcurrentModificationError` is imported from vault_lock (above) — the
# canonical home since V5-0. Re-exported here so existing callers that catch
# `harness_memory.ConcurrentModificationError` keep working unchanged.


def safe_write_replace_style(
    path: Path,
    new_content: str,
    *,
    expected_hash: Optional[str] = None,
    expected_mtime: Optional[float] = None,
) -> Path:
    """Write `new_content` to `path` atomically with an optional CAS check.

    Compare-and-swap modes (mutually exclusive — `expected_hash` wins if both
    are given):
      - `expected_hash is not None` (V5-0, preferred): pre-write check — re-read
        `path`, sha256 it, and raise ConcurrentModificationError if it differs
        from `expected_hash` (or if the file vanished since read). This is the
        R4 rule-4 currency: content hash does not lie, whereas mtime is weak on
        a GDrive-synced vault (re-downloads rewrite mtimes). Caller pattern:

            current_hash = content_hash(path.read_bytes()) if path.exists() else None
            # ... compute new_content ...
            safe_write_replace_style(path, new_content, expected_hash=current_hash)

      - `expected_mtime is not None` (DEPRECATED, retained for back-compat):
        pre-write check — re-stat `path`; raise if its mtime differs from
        expected. Superseded by `expected_hash`; kept working so any
        out-of-tree caller has a deprecation path.
      - neither set (default): plain atomic write, no concurrent-mod check.

    The write itself goes through `vault_lock.atomic_write` — bytes-mode
    temp→fsync→rename (LF preserved; gains the fsync the V4 inline writer
    lacked). Creates parent dir if absent. Returns the written path.

    Race window: between the CAS re-read and the rename another process could
    write. In V5-0 the per-vault `vault_mutex` closes that window for callers
    that hold it; standalone, the window is the rename interval (sub-ms).
    Suitable for replace-style files (PLAN.md, _index.md, features.json,
    FOLLOWUPS.md); NOT for append-only files (progress.md) — those use
    natural-merge via GDrive's append-handling.
    """
    path = Path(path)
    if expected_hash is not None:
        if path.exists():
            actual = content_hash(path.read_bytes())
            if actual != expected_hash:
                raise ConcurrentModificationError(
                    f"{path} was modified since read (expected hash={expected_hash[:12]}…, "
                    f"actual={actual[:12]}…). Another agent or device wrote to it. "
                    f"Re-read and re-apply changes."
                )
        else:
            # We held a content hash (file existed at read) but it's gone now —
            # a concurrent deletion is itself a conflict.
            raise ConcurrentModificationError(
                f"{path} was deleted since read (expected hash={expected_hash[:12]}…). "
                f"Another agent or device removed it. Re-read and re-apply changes."
            )
    elif expected_mtime is not None and path.exists():
        actual_mtime = path.stat().st_mtime
        if abs(actual_mtime - expected_mtime) > 1e-6:  # float-tolerance
            raise ConcurrentModificationError(
                f"{path} was modified since read (expected mtime={expected_mtime}, "
                f"actual={actual_mtime}). Another agent or device wrote to it. "
                f"Re-read and re-apply changes."
            )
    return atomic_write(path, new_content)


# Conflict / duplicate file-name classifier (V4 #26 → broadened V5-0 task 4).
#
# GDrive + DriveFS produce several distinct "this file collided" naming styles.
# `_conflict_family` classifies a name into one of four families (or None for a
# clean name); it is a pure, storage-agnostic primitive — the kernel's own
# named-plan dashboard (queue_status_lite.py) uses it to skip conflict copies
# when listing plans. The four families (all case-insensitive, extra-space
# tolerant):
#
#   1. "(conflicted copy …)" — GDrive's classic cross-device conflict marker,
#                              with/without a trailing "- <device>" / "from
#                              <device>" segment.
#         e.g.  PLAN (conflicted copy 2026-05-27) - Mac.md
#   2. "[Conflict]" / "[Conflict N]" — bracketed conflict marker.
#         e.g.  PLAN [Conflict].md , PLAN [Conflict 2].md
#   3. "Copy of <name>"      — GDrive "make a copy" / duplicate-on-collision.
#         e.g.  Copy of PLAN.md
#   4. "<name> (N).<ext>"    — numbered duplicate (DriveFS appends (1),(2),… when
#                              a same-named file already exists). Name-only here;
#                              the year-like false-positive guard (only flag when
#                              the de-numbered base co-exists) lives in the sweep,
#                              which needs the directory.
#         e.g.  PLAN (1).md   (only when PLAN.md is present alongside)
#
# The vault *sweep* that walks these families across a vault — plus the DriveFS
# `lost_and_found/` scan and base-path inference — was re-homed out of this kernel
# into the crickets `obsidian-vault` plugin (V5-2 task 2). `_conflict_family`
# stays kernel-side; the plugin imports it. See the removal note below.
_CONFLICT_MARKER = "(conflicted copy"  # retained: the family-1 substring


def _conflict_family(name: str) -> Optional[str]:
    """Classify `name` into one of the four conflict/duplicate marker families,
    or None for a clean (non-colliding) name. Name-only — the co-existence guard
    for the numbered family is applied by the caller (it needs the directory)."""
    low = name.lower()
    if _CONFLICT_MARKER in low:
        return "conflicted-copy"
    if "[conflict" in low:
        return "bracket-conflict"
    if low.startswith("copy of "):
        return "copy-of"
    if re.search(r"\s+\(\d+\)(\.[^.]+)?$", name):
        return "numbered"
    return None


# ── re-homed: the vault conflict sweep (V5-2 task 2) ─────────────────────────
# `_infer_conflict_base_path`, `default_lost_and_found_root`, and
# `detect_conflict_files` were moved out of this kernel into the crickets
# `obsidian-vault` plugin (scripts/vault_conflicts.py) — vault-specific machinery
# that belongs beside the backend it serves, not in the storage-agnostic engine.
# `_conflict_family` (above) stays kernel-side because queue_status_lite.py
# consumes it; the plugin imports it rather than vendoring a copy. The sweep's
# tests moved with it (crickets test_obsidian_vault_conflicts.py +
# test_conflict_merger_hook.py). A guard in this repo
# (test_harness_memory_named_plans.py) asserts the three symbols stay gone, so a
# kernel re-introduction can't drift back in unnoticed.


def toolkit_scripts_dir() -> Optional[Path]:
    """Locate the memory skill scripts dir, or None if not installed.

    Resolution order (V4 #36 / v4.0.0+):
      1. HARNESS_MEMORY_TOOLKIT_PATH env (override, used by tests)
      2. <harness_repo>/harness/skills/memory/scripts/      (v4.0.0+ canonical:
                                                              memory skill
                                                              ships with agentm)
      3. <harness_repo>/../crickets/skills/memory/scripts/  (legacy v3.x sibling
                                                              clone — kept for
                                                              backward-compat
                                                              with operators on
                                                              old crickets
                                                              v1.x catalogs)
      4. ~/Antigravity/crickets/skills/memory/scripts/      (legacy v3.x
                                                              canonical install)
    """
    override = os.environ.get("HARNESS_MEMORY_TOOLKIT_PATH", "").strip()
    if override:
        p = Path(override).expanduser()
        return p if p.is_dir() else None

    # v4.0.0+ canonical: memory skill lives at harness/skills/memory/ in agentm.
    harness_root = _HERE.parent
    local = harness_root / "harness" / "skills" / "memory" / "scripts"
    if local.is_dir():
        return local

    # Legacy v3.x sibling clone (memory skill was in crickets).
    sibling = harness_root.parent / "crickets" / "skills" / "memory" / "scripts"
    if sibling.is_dir():
        return sibling

    # Legacy v3.x canonical install path.
    canonical = Path.home() / "Antigravity" / "crickets" / "skills" / "memory" / "scripts"
    if canonical.is_dir():
        return canonical

    return None


# -----------------------------------------------------------------------------
# recall
# -----------------------------------------------------------------------------

def phase_budget(phase: str, arg_budget: Optional[int] = None) -> int:
    """Resolve recall budget for `phase`.

    Order: --budget arg > HARNESS_RECALL_BUDGET_<PHASE> env > default.
    """
    if arg_budget is not None and arg_budget > 0:
        return arg_budget
    env_key = f"HARNESS_RECALL_BUDGET_{phase.upper()}"
    raw = os.environ.get(env_key, "").strip()
    if raw:
        try:
            v = int(raw)
            if v > 0:
                return v
        except ValueError:
            pass
    return _DEFAULT_BUDGETS.get(phase, 4000)


def _approx_token_count(text: str) -> int:
    """Approximate token count (chars / 4). Deterministic, cheap, no model needed."""
    return max(1, len(text) // 4)


def _truncate_to_budget(parts: list[str], budget: int) -> list[str]:
    """Pop entries off the end until total approx-tokens ≤ budget."""
    total = sum(_approx_token_count(p) for p in parts)
    while parts and total > budget:
        dropped = parts.pop()
        total -= _approx_token_count(dropped)
    return parts


def _format_entry(label: str, body: str) -> str:
    return f"### {label}\n\n{body.rstrip()}\n"


def phase_recall(
    phase: str,
    project: Optional[str],
    *,
    budget: Optional[int] = None,
    permanent_only: bool = False,
    project_first: bool = False,
) -> str:
    """Return recall context for `phase` + `project`.

    V5-3: vault backend removed. Always returns empty string; context is now
    provided by the V5-9 MCP memory server. Phase validation is preserved so
    callers relying on ValueError for unknown phases are unaffected.
    """
    if phase not in _VALID_PHASES:
        raise ValueError(f"unknown phase: {phase!r}")
    return ""


# -----------------------------------------------------------------------------
# documenter-context (V4 #35)
# -----------------------------------------------------------------------------

def _load_md_dir(directory: Path) -> list[dict]:
    """Return `[{"name": <stem>, "body": <text>}]` for every readable `*.md`
    under `directory`, sorted by name. Empty list if the dir is absent.
    Unreadable files are skipped silently (graceful — never raises)."""
    out: list[dict] = []
    if not directory.is_dir():
        return out
    for path in sorted(directory.glob("*.md")):
        try:
            body = path.read_text(encoding="utf-8")
        except OSError:
            continue
        out.append({"name": path.stem, "body": body})
    return out


def resolve_documenter_context(slug: str) -> Optional[dict]:
    """Structured documenter-time recall bundle for `slug` (V4 #35).

    V5-3: vault backend removed. Always returns None (vault-unavailable signal)
    so callers fall back to repo-local context. Context is provided by the
    V5-9 MCP memory server.
    """
    return None


def documenter_context(slug: str, *, budget: Optional[int] = None, fmt: str = "text") -> tuple[str, int]:
    """Render the documenter-context bundle for `slug`; return `(output, exit_code)`.

    Exit-code contract (per V4 #35 plan task 2):

    - ``1`` — vault unavailable. Output is empty.
    - ``2`` — vault reachable but `slug` not registered. Output still carries any
      operator-global conventions (text via `phase_recall`, or the JSON bundle);
      the non-zero code tells the caller the *project-specific* context was absent
      so it can layer repo-local fallback on top.
    - ``0`` — success; bundle rendered.

    `fmt="text"` reuses `phase_recall("documenter", ...)` for the flat markdown
    rendering (so the documenter sub-agent gets the same shape every other phase
    emits). `fmt="json"` emits `resolve_documenter_context()`'s structured dict.
    """
    bundle = resolve_documenter_context(slug)
    if bundle is None:
        return "", 1

    if fmt == "json":
        output = json.dumps(bundle, indent=2, ensure_ascii=False) + "\n"
    else:
        # project_first=True (V4 #35 task-5 dogfood fix): emit project decisions
        # before always-load so they survive the budget when conventions are many.
        output = phase_recall("documenter", slug, budget=budget, project_first=True)

    return output, (0 if bundle["registered"] else 2)


# -----------------------------------------------------------------------------
# offer-save
# -----------------------------------------------------------------------------

def confidence_threshold() -> float:
    """Resolve HARNESS_AUTO_SAVE_CONFIDENCE_THRESHOLD env (default 0.8)."""
    raw = os.environ.get("HARNESS_AUTO_SAVE_CONFIDENCE_THRESHOLD", "").strip()
    if not raw:
        return 0.8
    try:
        v = float(raw)
    except ValueError:
        return 0.8
    if not 0.0 <= v <= 1.0:
        return 0.8
    return v


def auto_save_mode() -> str:
    """Resolve HARNESS_AUTO_SAVE_MODE env (default 'ask'). Returns one of ask|silent|off."""
    raw = (os.environ.get("HARNESS_AUTO_SAVE_MODE") or "ask").strip().lower()
    if raw not in ("ask", "silent", "off"):
        return "ask"
    return raw


def should_prompt(
    confidence: Optional[float],
    *,
    mode: Optional[str] = None,
    threshold: Optional[float] = None,
) -> bool:
    """Decide whether `offer-save` should fire an interactive prompt.

    - mode == 'off' → save never happens (caller checks separately)
    - mode == 'silent' → never prompt (always save)
    - mode == 'ask' (default) → confidence-modulated:
        * confidence is None OR < threshold → prompt
        * confidence >= threshold → no prompt (silent save with stderr notice)
    """
    m = (mode or auto_save_mode()).lower()
    if m == "silent":
        return False
    if m == "off":
        # Caller should short-circuit before reaching here, but treat as no-prompt.
        return False
    # ask mode
    thr = threshold if threshold is not None else confidence_threshold()
    if confidence is None:
        return True
    return confidence < thr


def _invoke_toolkit_save(
    *,
    vault: Path,
    project: str,
    kind: str,
    slug: str,
    body: str,
) -> int:
    """Shell out to toolkit `save.py`. Returns the subprocess return code.

    Returns 127 (POSIX convention) if the toolkit is not installed.
    """
    tk = toolkit_scripts_dir()
    if tk is None:
        return 127
    save_py = tk / "save.py"
    if not save_py.is_file():
        return 127
    # The group follows the project's home (filing-v2 2b): `projects` for the
    # vault-root space, desk/projects for a project still there, else legacy.
    projects_segment = _project_group_segment(vault, project)
    group = f"{projects_segment}/{project}"
    cmd = [
        sys.executable,
        str(save_py),
        "--vault-path", str(vault),
        "--group", group,
        "--body-file", "-",
        kind,
        slug,
    ]
    try:
        result = subprocess.run(
            cmd,
            input=body,
            text=True,
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"[harness_memory] toolkit save invocation failed: {exc}", file=sys.stderr)
        return 1
    if result.returncode != 0:
        # Surface toolkit-side error to operator.
        if result.stderr:
            sys.stderr.write(result.stderr)
    return result.returncode


def offer_save(
    *,
    phase: str,
    project: str,
    kind: str,
    slug: str,
    body: str,
    confidence: Optional[float] = None,
    confidence_reason: Optional[str] = None,
    stdin=None,
    stdout=None,
    stderr=None,
) -> int:
    """Implement `offer-save`. Returns 0 always on graceful-skip / op-skipped /
    success; non-zero only on a toolkit-save error.
    """
    stdin = stdin if stdin is not None else sys.stdin
    stdout = stdout if stdout is not None else sys.stdout
    stderr = stderr if stderr is not None else sys.stderr

    v = memory_root()
    if v is None:
        return 0  # graceful-skip

    mode = auto_save_mode()
    if mode == "off":
        print(f"[harness_memory] HARNESS_AUTO_SAVE_MODE=off — skip save: {kind}/{slug}", file=stderr)
        return 0

    if should_prompt(confidence, mode=mode):
        # Preview + prompt
        thr = confidence_threshold()
        projects_segment = _project_group_segment(v, project)
        preview_lines = [
            f"--- offer-save preview ({phase} → {projects_segment}/{project}) ---",
            f"kind: {kind}",
            f"slug: {slug}",
        ]
        if confidence is not None:
            preview_lines.append(f"confidence: {confidence:.2f} (threshold: {thr:.2f})")
            if confidence_reason:
                preview_lines.append(f"reason: {confidence_reason}")
        preview_lines.append("body:")
        preview_lines.append("---")
        preview_lines.append(body.rstrip())
        preview_lines.append("---")
        preview_lines.append("")
        for line in preview_lines:
            print(line, file=stdout)

        # Non-TTY default: skip (never-silent-action contract).
        if not stdin.isatty():
            print(
                f"[harness_memory] non-TTY stdin — defaulting to SKIP for {kind}/{slug}",
                file=stderr,
            )
            return 0
        try:
            print("save this entry? [y/N] ", end="", file=stdout, flush=True)
            answer = stdin.readline().strip().lower()
        except (EOFError, KeyboardInterrupt):
            print(f"[harness_memory] skipped {kind}/{slug}", file=stderr)
            return 0
        if answer not in ("y", "yes"):
            print(f"[harness_memory] skipped {kind}/{slug}", file=stderr)
            return 0
    else:
        # High-confidence or silent mode — proceed without prompt.
        if confidence is not None and mode == "ask":
            thr = confidence_threshold()
            print(
                f"[auto-saved high-confidence] {kind}/{slug} "
                f"(confidence={confidence:.2f} ≥ threshold={thr:.2f})",
                file=stderr,
            )
        else:
            print(f"[harness_memory] silent save: {kind}/{slug}", file=stderr)

    rc = _invoke_toolkit_save(
        vault=v, project=project, kind=kind, slug=slug, body=body,
    )
    if rc == 127:
        # Toolkit absent — treat like graceful-skip on the save path.
        print(
            f"[harness_memory] toolkit not installed — recorded intent only "
            f"for {kind}/{slug}",
            file=stderr,
        )
        return 0
    return rc


# -----------------------------------------------------------------------------
# plan-done-promotion
# -----------------------------------------------------------------------------

def _cursor_path(project_root: Path) -> Path:
    return project_root / _CURSOR_REL[0] / _CURSOR_REL[1]


def _progress_path(project_root: Path) -> Path:
    return project_root / _PROGRESS_REL[0] / _PROGRESS_REL[1]


def read_cursor(project_root: Path) -> int:
    cp = _cursor_path(project_root)
    if not cp.is_file():
        return 0
    try:
        return int(cp.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0


def write_cursor(project_root: Path, offset: int) -> None:
    cp = _cursor_path(project_root)
    cp.parent.mkdir(parents=True, exist_ok=True)
    # V5-0: the promotion cursor is repo-local (<project_root>/.harness/), never
    # in the shared GDrive vault — partitioned by construction, so NO vault
    # mutex (mirrors _write_repo_local_state_file; DC-2). atomic_write gives the
    # fsync + atomic rename a bare write_bytes lacked.
    atomic_write(cp, str(int(offset)) + "\n")


def plan_done_promotion(
    project_root: Path,
    *,
    advance_cursor: bool = True,
) -> str:
    """Return the unpromoted tail of progress.md (past the cursor).

    Advances the cursor on success (unless advance_cursor=False, for dry-run).
    Graceful-skip on vault absent OR progress.md absent → returns empty string.

    Idempotent: re-invoking after a full read returns empty string (cursor
    at end-of-file).
    """
    if vault_path() is None:
        return ""
    prog = _progress_path(project_root)
    if not prog.is_file():
        return ""
    try:
        raw = prog.read_bytes()
    except OSError:
        return ""
    cursor = read_cursor(project_root)
    if cursor >= len(raw):
        return ""  # idempotent: already promoted up to end-of-file
    tail = raw[cursor:]
    if advance_cursor:
        write_cursor(project_root, len(raw))
    try:
        return tail.decode("utf-8")
    except UnicodeDecodeError:
        return tail.decode("utf-8", errors="replace")


# -----------------------------------------------------------------------------
# CLI
# -----------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harness_memory",
        description=(
            "Auto-context dispatcher for harness phases. Graceful-skips when "
            "MemoryVault is not installed (MEMORY_ROOT unset or missing)."
        ),
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    # resolve (task 210): one resolver, printed; refused in a dev session when
    # the value is the live install's.
    p_resolve = sub.add_parser(
        "resolve",
        help="print the vault, memory root, daemon port or index this process resolves",
    )
    p_resolve.add_argument("what", choices=["vault", "memory-root", "port", "index"])

    # recall
    p_recall = sub.add_parser(
        "recall",
        help="emit phase-specific recall context to stdout",
    )
    p_recall.add_argument("--phase", required=True, choices=list(_VALID_PHASES))
    p_recall.add_argument("--project", required=False, default=None)
    p_recall.add_argument("--budget", type=int, default=None)
    p_recall.add_argument("--permanent-only", action="store_true")

    # offer-save
    p_save = sub.add_parser(
        "offer-save",
        help="preview + ask + save (self-modulating by --confidence)",
    )
    p_save.add_argument("--phase", required=True, choices=list(_VALID_PHASES))
    p_save.add_argument("--project", required=True)
    p_save.add_argument("--kind", required=True)
    p_save.add_argument("--slug", required=True)
    p_save.add_argument("--content-file", required=True,
                        help="path to file containing the entry body, or '-' for stdin")
    p_save.add_argument("--confidence", type=float, default=None)
    p_save.add_argument("--confidence-reason", type=str, default=None)

    # plan-done-promotion
    p_pdp = sub.add_parser(
        "plan-done-promotion",
        help="dump progress.md tail past cursor; advance cursor",
    )
    p_pdp.add_argument("--project-root", default=None,
                       help="path to project root (default: cwd)")
    p_pdp.add_argument("--dry-run", action="store_true",
                       help="emit tail without advancing the cursor")

    # available
    sub.add_parser("available", help="exit 0 iff vault is accessible")

    # V4 #23 task 5: phase-integration auto-dispatch. Shells out to the
    # auto-orchestration phase dispatcher (orchestration_phase.py). Always
    # exits 0 (graceful-skip / non-blocking) so a phase never wedges on it.
    p_phase = sub.add_parser(
        "phase-dispatch",
        help="auto-orchestration phase dispatch (post-work reflect / post-release refresh)",
    )
    p_phase.add_argument("phase", choices=["post-work", "post-release"],
                         help="which phase boundary fired")
    p_phase.add_argument("--project-root", default=None,
                         help="path to project root (default: cwd)")
    p_phase.add_argument("--dry-run", action="store_true",
                         help="print the resolved dispatch plan without executing")

    # append-progress (agentm-vault plan 15): the compaction marker's write. It
    # replaces read-state + write-state, which took a bare filename and could
    # only name a flat pair; this appends to whichever progress log the active
    # plan resolves to, a task's included.
    p_append = sub.add_parser(
        "append-progress",
        help="append to the active plan's progress log (a task's, or the "
             "repo-local pair's); nothing when the log is absent or empty",
    )
    p_append.add_argument(
        "--project-root", default=None,
        help="path to project root (default: cwd)",
    )
    p_append.add_argument(
        "--plan", default=None,
        help="the plan or task to append to; omit to use the .harness/active-plan marker",
    )
    p_append.add_argument(
        "--content-file", default="-",
        help="path to a file holding the text to append, or '-' for stdin (default)",
    )

    # resolve-active-plan (V5-10 part 1): emit the active (PLAN, progress) path
    # pair so the crickets development-lifecycle phase specs can target named
    # plans without reimplementing resolution — they shell to this verb (the
    # function `resolve_active_plan` itself is not otherwise reachable from a
    # bash spec). Precedence is owned here: explicit --plan → worktree
    # active-plan marker → a bare call (exit 4 on a project that keeps tasks).
    p_rap = sub.add_parser(
        "resolve-active-plan",
        help="emit the active (plan, progress) on-disk path pair for a task, or "
             "for a repo-local plan on a project with no vault (V5-10 part 1)",
    )
    p_rap.add_argument(
        "--plan", default=None,
        help="explicit plan or task name ('042-foo', 'foo', 'PLAN-foo.md'); omit "
             "to resolve via the .harness/active-plan marker",
    )
    rap_where = p_rap.add_mutually_exclusive_group()
    rap_where.add_argument(
        "--project-root", default=None,
        help="path to project root (default: cwd)",
    )
    rap_where.add_argument(
        "--project", default=None, metavar="SLUG",
        help="a project named by slug, for one with no repo checkout; needs "
             "--plan, reads no marker, and never places a task",
    )
    p_rap.add_argument(
        "--with-tracker", action="store_true",
        help="append the tracker path as a third tab-separated field: "
             "tasks/<name>/tracker.md for a task, tracker-<slug>.md beside a "
             "repo-local pair (agentm-vault plan 09)",
    )

    # list-plans (V5-5 task 3): enumerate active plan files + active-plan binding
    # for a project root — used by the harness-context-session-start hook so plan
    # discovery routes through state_dir (V5-6 compat) instead of inline shell
    # path construction.
    p_lp = sub.add_parser(
        "list-plans",
        help="list active plan files (each task not yet done or dropped, or a "
             "repo-local PLAN.md + PLAN-*.md) for a project root; also emits the "
             "active-plan binding when set (V5-5 task 3)",
    )
    lp_where = p_lp.add_mutually_exclusive_group()
    lp_where.add_argument(
        "--project-root", default=None,
        help="path to project root (default: cwd)",
    )
    lp_where.add_argument(
        "--project", default=None, metavar="SLUG",
        help="a project named by slug, for one with no repo checkout; no "
             "active-plan binding is printed, since a binding lives in a checkout",
    )

    # documenter-context (V4 #35): doc-write-time recall bundle for the
    # documenter sub-agent + wiki-author skills. Composes
    # `recall` under the hood with phase=documenter; one subcommand for all
    # three primitives (locked design call #2 — not three separate verbs).
    p_dc = sub.add_parser(
        "documenter-context",
        help="emit doc-write-time recall bundle (operator conventions + project decisions)",
    )
    p_dc.add_argument("--slug", required=True,
                      help="project slug whose context to load")
    p_dc.add_argument("--budget", type=int, default=None,
                      help="recall budget in tokens (default: "
                           "HARNESS_RECALL_BUDGET_DOCUMENTER env or 4000)")
    p_dc.add_argument("--format", dest="fmt", choices=("text", "json"), default="text",
                      help="output format: flat markdown (text, default) or "
                           "structured JSON for programmatic callers")

    return parser


# V5-5 orchestration bridge ([LC-3]) — the valid phase set is the contract;
# the CLI argparse ``choices=`` mirrors this constant so they stay in sync.
_BRIDGE_PHASES: frozenset = frozenset({"post-work", "post-release"})


def phase_dispatch(
    *, phase: str, project_root: Optional[str] = None, dry_run: bool = False
) -> int:
    """Orchestration bridge — fire a named phase chain through the kernel core.

    This function IS the V5-5 write-capable sibling bridge ([LC-3]).  It is the
    only path a plugin should use to fire a phase-triggered orchestration chain;
    the plugin asks the kernel to fire-and-record, the plugin never touches the
    state file.

    Contract properties:
    - **Non-blocking.** Always returns 0.  A phase is never wedged by
      orchestration errors.
    - **Graceful-skip.** Returns 0 with no side-effects when the vault is
      unavailable or the memory toolkit is not installed.
    - **Kernel-single-writer.** The state write happens inside the kernel
      (``orchestration_phase.py`` → ``ao.save_state``); the bridge does not
      touch ``auto-orchestration-state.json`` directly.
    - **Write-capable sibling** (not the read-only process seam).  The bridge
      fires writes through the kernel; V5-4's ``process_seam`` is read-only.

    ``phase`` must be a member of ``_BRIDGE_PHASES``; ``ValueError`` is raised
    for anything else.  The argparse ``choices=`` at the CLI layer mirrors this
    set, so only a direct Python call with a bad value would reach this guard.

    ``project_root`` defaults to cwd when ``None``.
    ``dry_run=True`` prints the resolved dispatch plan without executing.
    """
    if phase not in _BRIDGE_PHASES:
        raise ValueError(
            f"phase_dispatch: unknown phase {phase!r}; "
            f"valid: {sorted(_BRIDGE_PHASES)}"
        )
    v = memory_root()
    if v is None:
        return 0  # graceful-skip: no vault configured
    tk = toolkit_scripts_dir()
    if tk is None:
        return 0  # graceful-skip: memory toolkit not installed
    disp = tk / "orchestration_phase.py"
    if not disp.is_file():
        return 0
    cmd = [
        sys.executable, str(disp),
        "--vault-path", str(v),
        "--project-root", project_root or ".",
    ]
    if dry_run:
        cmd.append("--dry-run")
    cmd.append(phase)
    try:
        result = subprocess.run(cmd, text=True, capture_output=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"[harness_memory] phase-dispatch invocation failed: {exc}", file=sys.stderr)
        return 0  # non-blocking
    if result.stdout:
        sys.stdout.write(result.stdout)
    if result.returncode != 0 and result.stderr:
        sys.stderr.write(result.stderr)
    return 0  # always non-blocking


def _read_content_file(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    return Path(path).read_text(encoding="utf-8")


def main(argv: Optional[list[str]] = None) -> int:
    try:
        return _main(argv)
    except LiveDataRefusedError as exc:
        print(exc, file=sys.stderr)
        return 3


def _main(argv: Optional[list[str]] = None) -> int:
    args = _build_parser().parse_args(argv)

    if args.cmd == "resolve":
        value = {
            "vault": vault_path,
            "memory-root": memory_root,
            "port": daemon_port,
            "index": index_path,
        }[args.what]()
        if value is None:
            return 1
        print(value)
        return 0

    if args.cmd == "available":
        return 0 if is_available() else 1

    if args.cmd == "phase-dispatch":
        return phase_dispatch(
            phase=args.phase,
            project_root=args.project_root,
            dry_run=args.dry_run,
        )

    if args.cmd == "recall":
        out = phase_recall(
            args.phase,
            args.project,
            budget=args.budget,
            permanent_only=args.permanent_only,
        )
        if out:
            sys.stdout.write(out)
        return 0

    if args.cmd == "offer-save":
        try:
            body = _read_content_file(args.content_file)
        except OSError as exc:
            print(f"[harness_memory] cannot read --content-file: {exc}", file=sys.stderr)
            return 2
        return offer_save(
            phase=args.phase,
            project=args.project,
            kind=args.kind,
            slug=args.slug,
            body=body,
            confidence=args.confidence,
            confidence_reason=args.confidence_reason,
        )

    if args.cmd == "plan-done-promotion":
        root = Path(args.project_root).expanduser() if args.project_root else Path.cwd()
        tail = plan_done_promotion(root, advance_cursor=not args.dry_run)
        if tail:
            sys.stdout.write(tail)
        return 0

    if args.cmd == "append-progress":
        # agentm-vault plan 15: append to the active plan's progress log. Exit
        # codes match resolve-active-plan's:
        #   0 — appended, the log's path printed; or nothing to append to (the log
        #       is absent or empty: a plan that has not started one), nothing printed.
        #   2 — LOUD error: a dangling marker, an unsafe slug, two tasks sharing a
        #       slug, or an unreadable --content-file.
        #   4 — NAME THE TASK: a bare call on a project that keeps its plans in tasks.
        root = Path(args.project_root).expanduser() if args.project_root else Path.cwd()
        resolution = resolve_project({"cwd": root})
        try:
            text = _read_content_file(args.content_file)
        except OSError as exc:
            print(f"[harness_memory] cannot read --content-file: {exc}", file=sys.stderr)
            return 2
        try:
            path = append_progress(resolution, text, plan_arg=args.plan)
        except TaskNameRequired as exc:
            print(f"[harness_memory] {exc}", file=sys.stderr)
            return 4
        except (ActivePlanError, ValueError) as exc:
            print(f"[harness_memory] {exc}", file=sys.stderr)
            return 2
        if path is not None:
            print(str(path))
        return 0

    if args.cmd == "resolve-active-plan":
        # V5-10 part 1: emit the active (plan, progress) on-disk path pair as a
        # single tab-separated line — "<plan_path>\t<progress_path>". On a synced
        # backend the pair is a task's (agentm-vault plans 09 and 15); with no
        # vault it is the repo-local flat pair ([LC-3]). `--with-tracker` appends
        # the tracker as a third field; without it the line is the pair, unchanged.
        # Exit codes:
        #   0 — resolved; pair printed.
        #   1 — a repo-local pair with no project root to join it to (unreachable
        #       from here: resolve_project always sets one).
        #   2 — LOUD error: a dangling .harness/active-plan marker (Risk #7), an
        #       unsafe plan slug, or two tasks sharing one verb slug. Never a
        #       silent fallback to another plan.
        #   4 — NAME THE TASK: a bare call on a project that keeps its plans in
        #       numbered tasks, which has no singleton (agentm-vault plan 10).
        #       Nothing on stdout; the caller asks which task, or proposes a name.
        # With `--project SLUG` (a project with no repo checkout; crickets task
        # 101's ruling 9) it answers an existing task only: the same line, exit
        # 0, or exit 2 with nothing on stdout for an unsafe slug, a missing
        # `--plan`, or no such plan — never a placement, never a marker.
        if args.project is not None:
            if args.plan is None:
                print("[harness_memory] --plan is required with --project: a binding "
                      "lives in a checkout, so a slug lookup reads no marker.", file=sys.stderr)
                return 2
            try:
                resolution = resolve_project({"project": args.project})
                paths = task_paths(resolution, args.plan)
            except (ActivePlanError, ValueError) as exc:
                print(f"[harness_memory] {exc}", file=sys.stderr)
                return 2
            if paths is None:
                print(f"[harness_memory] {args.project} has no task named {args.plan!r} "
                      f"(or keeps no tasks: it has no vault home).", file=sys.stderr)
                return 2
            fields = paths if args.with_tracker else paths[:2]
            print("\t".join(str(p) for p in fields))
            return 0
        root = Path(args.project_root).expanduser() if args.project_root else Path.cwd()
        resolution = resolve_project({"cwd": root})
        try:
            paths = active_plan_paths(resolution, plan_arg=args.plan)
        except TaskNameRequired as exc:
            print(f"[harness_memory] {exc}", file=sys.stderr)
            return 4
        except (ActivePlanError, ValueError) as exc:
            print(f"[harness_memory] {exc}", file=sys.stderr)
            return 2
        if paths is None:
            print("", end="")
            return 1
        fields = paths if args.with_tracker else paths[:2]
        print("\t".join(str(p) for p in fields))
        return 0

    if args.cmd == "list-plans":
        # V5-5 task 3: enumerate active plan files for the project root and
        # emit the active-plan binding when present. Used by the
        # harness-context-session-start hook so plan discovery routes through
        # state_dir (V5-6 compat). Output format (one per line):
        #   <absolute-path-to-tasks/<name>/plan.md> (a project's tasks, sorted;
        #                                         a task whose tracker is done or dropped is left out)
        #   <absolute-path-to-PLAN.md>           (repo-local singleton, first if present)
        #   <absolute-path-to-PLAN-<slug>.md>    (repo-local named plans, sorted)
        #   active-binding=<slug>                (only when .harness/active-plan set)
        # With `--project SLUG` (a project with no repo checkout) it lists that
        # project's tasks and prints no binding, since a binding lives in a
        # checkout. Exits 0 — graceful-skip when no state directory or no plans —
        # or 2 on an unsafe slug.
        if args.project is not None:
            try:
                resolution = resolve_project({"project": args.project})
            except ValueError as exc:
                print(f"[harness_memory] {exc}", file=sys.stderr)
                return 2
            state = project_state_root(resolution)
            if state is not None:
                for p in list_plan_files(state):
                    if not _task_is_finished(p):
                        print(p)
            return 0
        root = Path(args.project_root).expanduser() if args.project_root else Path.cwd()
        resolution = resolve_project({"cwd": root})
        state = state_dir(resolution)
        # Not gated on the directory existing: the globs are safe on an absent
        # one, and a guard here once hid every task of a migrated project.
        if state is not None:
            for p in list_plan_files(state):
                if not _task_is_finished(p):
                    print(p)
        try:
            present, raw = _read_active_plan_marker(root)
            if present and raw:
                print(f"active-binding={raw}")
        except ActivePlanError:
            pass  # graceful-skip: marker unreadable
        return 0

    if args.cmd == "documenter-context":
        # V4 #35: rc 0 = bundle; rc 1 = vault unavailable; rc 2 = slug not registered.
        output, rc = documenter_context(args.slug, budget=args.budget, fmt=args.fmt)
        if output:
            sys.stdout.write(output)
        return rc

    # argparse should prevent this branch.
    return 2


if __name__ == "__main__":
    # R1.3 / verify-state-routing.sh discovery: when this file is executed
    # directly (`python3 harness_memory.py ...` — the CLI invocation pattern
    # used throughout the repo), Python registers this running module as
    # `__main__`, NOT as `harness_memory`. `backend_selection.py`'s top-level
    # `import harness_memory` then imports a SEPARATE module instance under
    # that name — same source, different class objects. An exception raised
    # from that second instance (e.g. `StorageBackendNotInstalledError`) no
    # longer `isinstance`-matches this module's own except clauses, so
    # `resolve_project()`'s never-demote guard (V5-3 LC-6 / agentmEngine#1)
    # silently falls through to its broad `except Exception: backend = None`
    # — reintroducing the exact silent-demotion bug the guard exists to
    # prevent, but only when invoked as a script. Aliasing sys.modules here
    # (the standard fix for this class of dual-import) makes any later
    # `import harness_memory` reuse this already-running instance instead of
    # re-executing the file, so exception identity holds across the boundary.
    sys.modules.setdefault("harness_memory", sys.modules["__main__"])
    sys.exit(main())
