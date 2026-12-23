#!/usr/bin/env python3
"""install_state — persist the install config.

Used by `install.sh` + `install.ps1`. An install copies agentm's
customizations into the install prefix; nothing is linked to a clone, and no
clone is recorded (task 211: the installer's source mode, which symlinked a
detected clone, is gone).

Schema (v2; v4.5.1+) — written to `<install-prefix>/.agentm-config.json`:

    {
      "schema_version": 2,
      "mode": "release",                             // the one mode left
      "installed_at": "2026-05-27T18:00:00Z",
      "harness_version": "v4.5.1",                   // semver string
      "vault_path": "/path/to/Obsidian/MyVault",     // null when unset; the
                                                      // on-device source of truth
                                                      // for the MemoryVault root
                                                      // (env MEMORY_ROOT wins
                                                      // as override per locked DC-2)
      "state_mode": "local" | "vault"                // optional (Hardening I #44);
                                                      // how the harness runs / where
                                                      // state lives. Device-level run
                                                      // config; on-host only. Omitted
                                                      // ⇒ vault default. A repo-local
                                                      // .harness/.project-mode marker
                                                      // overrides per-repo.
    }

**The installer is not the only writer of this file.** `agentm_config.py`
owns the plugin-namespaced families that live alongside the fields above —
`plugins.obsidian-vault.vault_path`, `storage.backend`, the
`plugins.autonomy.*` notification/email settings — stored as flat keys with
literal dots in the name, not nested objects. So `persist_install_state()`
**merges**: it starts from the pre-existing config, overwrites only the keys
listed in the schema block above, and carries every other key forward
untouched. It never rebuilds the file from a list of keys it knows about;
a key the installer doesn't recognize belongs to a writer that does.

Pre-v4.5.1 installs may have a legacy `.agentm-install-state.json` file with
schema v1 (`"version": 1`, no `vault_path` field). `persist_install_state()`
auto-migrates: reads the legacy file (if new file absent), merges its contents
forward, removes the legacy file, and writes schema v2 under the new name. The
read side is `read_install_state()` below.

Stdlib-only (ADR 0001). Cross-platform via pathlib + os.path.expanduser.

Per V4 #30 plan #22 task 3.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Optional

# v4.5.1 task 4+5 fold: bumped to schema v2 + renamed config file.
# `_LEGACY_FILENAME` is read at persist-time to migrate pre-v4.5.1 installs:
# if the legacy file exists at the install prefix and the new file doesn't,
# we read the legacy contents + persist them under the new name + remove the
# legacy. Atomic via `os.replace()`. The read side is `read_install_state()`
# below (resolves new → legacy filename without rewriting on disk).
_SCHEMA_VERSION = 2
_STATE_FILENAME = ".agentm-config.json"
_LEGACY_FILENAME = ".agentm-install-state.json"

# Keys a persist actively DELETES from the pre-existing config.
#
# Because persist merges rather than rebuilds, dropping a write site no longer
# drops the key — it makes the key immortal in every config that already has
# it. Retiring a field therefore takes an entry here, deliberately, rather than
# happening as a side effect of deleting code.
#
# `version` is schema v1's field, which `schema_version` replaced in v4.5.1.
# Without this, migrating a legacy `.agentm-install-state.json` would carry
# `"version": 1` forward into the v2 config forever. The other two recorded
# the clone a source-mode install linked, retired with that mode in task 211.
_RETIRED_KEYS = frozenset({"version", "source_clones", "installer_source"})  # clone-path-ok: deletes the retired records


# -----------------------------------------------------------------------------
# Persist + read primitives
# -----------------------------------------------------------------------------

def state_path(install_prefix: Path | str) -> Path:
    """Return the install-state JSON path under the given install prefix."""
    return Path(install_prefix) / _STATE_FILENAME


def persist_install_state(
    install_prefix: Path | str,
    harness_version: str,
    *,
    installed_at: Optional[str] = None,
    installed_shas: Optional[dict[str, str]] = None,
    fragments: Optional[list[dict]] = None,
    state_mode: Optional[str] = None,
    agentmd: Optional[str] = None,
) -> Path:
    """Write `<install-prefix>/.agentm-install-state.json` atomically.

    Atomic via tmp+rename. Creates the install-prefix dir if absent.

    Returns the written path.

    Fields:
      - `mode` is always 'release': an install copies, it never links a clone.
      - `installed_at` defaults to current UTC ISO8601 timestamp.
      - `installed_shas` (optional): {rel_path: sha256, ...} map of
        customizations as last installed. Used by `install_copy.py` for
        divergence detection on subsequent updates.
      - `fragments` (optional): list of `{path, sha256}` records describing
        the settings.json fragments that were merged at install time.
        Retained as install-time metadata (records which hook fragments were
        merged + their SHA at install).
      - `state_mode` (optional): 'local' | 'vault' — how the harness runs, i.e.
        where project state lives (Hardening I #44). On-host run config; the
        single device-level source of truth for vault-vs-local mode (a repo-local
        `.harness/.project-mode` marker can still override per-repo). Preserved
        across re-persist like `vault_path`; omitted when unset (absent ⇒ vault
        default). NOT the same axis as `mode`.
      - `agentmd` (optional): where the Windows install put the binary the
        session hooks run from. A run that placed none leaves the recorded one.

    Merge contract: the pre-existing config (new filename, else legacy) is the
    base. Only the fields documented above are overwritten; every other key —
    `agentm_config.py`'s `plugins.*` / `storage.*` families, anything a future
    writer adds — is carried forward byte-for-byte. Two deliberate exceptions:
    keys in `_RETIRED_KEYS` are deleted, and a `state_mode` whose prior value
    is outside the `local|vault` domain is dropped rather than propagated.
    """
    if state_mode is not None and state_mode not in ("local", "vault"):
        raise ValueError(f"state_mode must be 'local' or 'vault', got: {state_mode!r}")
    prefix = Path(install_prefix)
    prefix.mkdir(parents=True, exist_ok=True)
    if installed_at is None:
        installed_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    # v4.5.1: carry the pre-existing config forward across re-install + handle
    # the legacy filename. Resolution: read new file → fall back to legacy
    # filename if present (and remove legacy after harvest; mirrors the
    # read side in read_install_state()).
    new_path = prefix / _STATE_FILENAME
    legacy_path = prefix / _LEGACY_FILENAME
    source_for_preserve: Optional[Path] = None
    if new_path.is_file():
        source_for_preserve = new_path
    elif legacy_path.is_file():
        source_for_preserve = legacy_path
    # The merge base: everything the prior config held. An unreadable or
    # non-dict prior degrades to {} — same as a first install.
    data: dict = {}
    if source_for_preserve is not None:
        try:
            prior = json.loads(source_for_preserve.read_text(encoding="utf-8"))
            if isinstance(prior, dict):
                data = dict(prior)
        except (json.JSONDecodeError, OSError):
            pass
    for retired in _RETIRED_KEYS:
        data.pop(retired, None)
    # Only carry forward a VALID prior state_mode — a hand-corrupted / unknown
    # value is dropped (self-heals to the omitted ⇒ vault default on this
    # re-persist, rather than propagating garbage forward). Scrubbed in place
    # so a valid value keeps its position in the file.
    if data.get("state_mode") not in ("local", "vault"):
        data.pop("state_mode", None)
    # Drop the legacy file if it exists — the persist below writes the new
    # path; leaving the legacy around would create a split-brain state until
    # the next SessionStart hook fires.
    if legacy_path.is_file() and legacy_path != new_path:
        try:
            legacy_path.unlink()
        except OSError:
            pass

    # Overwrite the fields this installer owns. Assignment is the ownership
    # statement — there is no allowlist of keys to preserve, because anything
    # not assigned here is already in `data` and stays there.
    data["schema_version"] = _SCHEMA_VERSION
    data["mode"] = "release"
    data["installed_at"] = installed_at
    data["harness_version"] = harness_version
    # Field is always present in schema v2; null when unset. A prior value
    # (including an explicit null) survives untouched.
    data.setdefault("vault_path", None)
    # state_mode: explicit arg wins; else the scrubbed prior stands; else the
    # key stays absent (⇒ vault default — keeps pre-#44 configs untouched
    # until the operator opts in).
    if state_mode is not None:
        data["state_mode"] = state_mode
    if agentmd is not None:
        data["agentmd"] = agentmd
    if installed_shas is not None:
        data["installed_shas"] = installed_shas
    if fragments is not None:
        data["fragments"] = fragments
    path = state_path(prefix)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def read_install_state(install_prefix: Path | str) -> Optional[dict]:
    """Read the install-state JSON; return None if absent or malformed.

    Resolution: prefer `.agentm-config.json` (v4.5.1+ canonical); fall back
    to legacy `.agentm-install-state.json` if only the legacy file exists.
    This is a READ — does not migrate the file on disk. Migration happens
    on the next `persist_install_state()` call.

    None semantics: caller treats no-state as "first install / pre-#30
    install"; the next persist will create the file.
    """
    prefix = Path(install_prefix)
    path = prefix / _STATE_FILENAME
    if not path.is_file():
        legacy = prefix / _LEGACY_FILENAME
        if not legacy.is_file():
            return None
        path = legacy
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(data, dict):
        return None
    return data


# -----------------------------------------------------------------------------
# CLI
# -----------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Persist the install config.",
    )
    sub = parser.add_subparsers(dest="cmd")

    p_persist = sub.add_parser(
        "persist",
        help="persist install state to <install-prefix>/.agentm-config.json",
    )
    p_persist.add_argument("install_prefix", help="install destination (e.g. ~/.claude or <target>/.claude)")
    p_persist.add_argument("--harness-version", required=True, help="harness version string (e.g. v4.3.0)")
    p_persist.add_argument("--fragments-file", default=None, help="path to a JSON file containing a list of {path, sha256} records for settings.json fragments merged at install time (written to the .fragments install-time metadata field)")
    p_persist.add_argument("--state-mode", default=None, choices=("local", "vault"), help="how the harness runs: where project state lives (local = <repo>/.harness/, vault = MemoryVault). Written to .agentm-config.json state_mode; preserved across re-persist. Omitted when unset (absent ⇒ vault default).")

    p_persist.add_argument("--agentmd", default=None, metavar="PATH", help="where the agentmd binary was placed; the recorded path stays when omitted")

    p_read = sub.add_parser(
        "read", help="emit current install state JSON, or empty if absent",
    )
    p_read.add_argument("install_prefix", help="install destination")

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.cmd is None:
        parser.print_help()
        return 2

    if args.cmd == "persist":
        try:
            prefix = Path(os.path.expanduser(args.install_prefix))
            fragments = None
            if args.fragments_file is not None:
                frag_path = Path(os.path.expanduser(args.fragments_file))
                loaded = json.loads(frag_path.read_text(encoding="utf-8"))
                if not isinstance(loaded, list):
                    raise ValueError("--fragments-file must contain a JSON list")
                fragments = loaded
            path = persist_install_state(
                prefix, args.harness_version,
                fragments=fragments,
                state_mode=args.state_mode,
                agentmd=args.agentmd,
            )
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            print(f"[install_state] {exc}", file=sys.stderr)
            return 2
        sys.stdout.write(str(path) + "\n")
        return 0

    if args.cmd == "read":
        prefix = Path(os.path.expanduser(args.install_prefix))
        data = read_install_state(prefix)
        if data is None:
            sys.stdout.write("{}\n")
            return 0
        sys.stdout.write(json.dumps(data, indent=2) + "\n")
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
