#!/usr/bin/env python3
"""agentm_config — read/write fields in `~/.claude/.agentm-config.json`.

The on-device source of truth for the agentm install. V5-7 moved vault_path
from the kernel's flat `vault_path` key to the plugin-namespaced key
`plugins.obsidian-vault.vault_path` (stored flat with dots, same convention as
`storage.backend`). Hardening I #44 added `state_mode` (local|vault) — the
on-host run mode (DC-8): `.agentm-config.json` is the single config file, the
vault holds data only. This CLI is the operator-facing way to set / read / unset
those fields without re-running the full installer.

Operations:

    agentm_config.py --vault-path <path>   # write plugins.obsidian-vault.vault_path
                                            #   + storage.backend=vault (validates dir exists)
    agentm_config.py --state-mode local    # write state_mode (local|vault); opt a
                                            #   vault-less machine into repo-local state
    agentm_config.py --storage-backend <name>  # write storage.backend (the selected
                                            #   storage backend protocol name; V5-1 part 5)
    agentm_config.py --enrich-enabled true # let the nightly enrichment batch run
                                            #   (daemon.enrich_enabled; it spends)
    agentm_config.py --decay-enabled true  # let the ranker run the contract's decay
                                            #   curve (daemon.decay_enabled; ranking only)
    agentm_config.py --crystallize-enabled true # let the weekly crystallize phase run
                                            #   (daemon.crystallize_enabled; it spends)
    agentm_config.py --task-mover-enabled true  # let the night move closed tasks to
                                            #   completed/tasks/ (daemon.task_mover_enabled)
    agentm_config.py --restated-merge-enabled true  # let the night merge restated rules
                                            #   its judge calls the same (daemon.restated_merge_enabled)
    agentm_config.py --idea-judge-enabled true  # let the night's idea judge write its
                                            #   verdicts (daemon.idea_judge_enabled; it spends either way)
    agentm_config.py --lesson-compile-agy-enabled true  # let the night's lesson compile use
                                            #   Antigravity sessions (lesson_compile.agy_enabled; dry until then)
    agentm_config.py --people-email-evidence-enabled true  # let a mail thread count as
                                            #   shared work for a people page (daemon.people_email_evidence_enabled)
    agentm_config.py --notify-enabled true # opt in to the daily on-device notification
                                            #   (plugins.autonomy.notify_enabled; FRIDAY feature 1)
    agentm_config.py --email-to <address>  # opt in to the daily digest email
                                            #   (plugins.autonomy.email_to)
    agentm_config.py --email-smtp-url <url> # first-party SMTP/mail-agent target
                                            #   (plugins.autonomy.email_smtp_url)
    agentm_config.py --email-from <address> # optional verified sending address
                                            #   (plugins.autonomy.email_from; some relays
                                            #   require this distinct from the auth username)
    agentm_config.py --get vault_path      # read plugins.obsidian-vault.vault_path (with
                                            #   legacy vault_path fallback); rc=0 if present
    agentm_config.py --list                # dump full config as JSON
    agentm_config.py --unset vault_path    # clear plugins.obsidian-vault.vault_path field

Common flags:

    --install-prefix <path>   # override default; honored before $AGENTM_INSTALL_PREFIX
                                env which is honored before ~/.claude

Exit codes:

    0   success (operation completed; --get found the field)
    1   silent graceful-skip (--get field absent, --list config missing, --unset
        of a missing field) — no stderr noise
    2   user error (invalid path for --vault-path, missing required arg)

Atomic writes via tmp+os.replace() per the established convention from
install_state.py + V4 #26's safe_write_replace_style().

Stdlib-only per ADR 0001. Per v4.5.1 task 3.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Optional


_CONFIG_FILENAME = ".agentm-config.json"
_SCHEMA_VERSION = 2
_STATE_MODES = ("local", "backend", "vault")  # "vault" is a deprecated alias; normalized to "backend" at write time

#: The literal flat key for the selected storage backend protocol name (V5-1
#: part 5). Flat (with a dot in the name, not a nested object) so it round-trips
#: through the existing `--get`/`--unset` field lookup, and named to match the
#: V5-7 config-model target so there is no later rename.
_STORAGE_BACKEND_KEY = "storage.backend"

#: Plugin-namespaced vault path key (V5-7). Stored flat with dots — same
#: convention as _STORAGE_BACKEND_KEY — so it round-trips through --get/--unset.
#: Must match harness_memory._PLUGIN_VAULT_PATH_KEY exactly.
_PLUGIN_VAULT_PATH_KEY = "plugins.obsidian-vault.vault_path"

#: Must match harness_memory._PLUGIN_MEMORY_ROOT_KEY exactly.
_PLUGIN_MEMORY_ROOT_KEY = "plugins.obsidian-vault.memory_root"

#: Autonomy-plugin delivery-channel opt-in keys (FRIDAY feature 1, "Reports
#: that reach you" — `wiki/designs/agentm-autonomy.md`'s Delivery subsection).
#: Flat with dots, same namespacing convention as the vault-path key above.
#: Absent by default: both channels graceful-skip until the operator opts in.
_AUTONOMY_NOTIFY_ENABLED_KEY = "plugins.autonomy.notify_enabled"
_DAEMON_ENRICH_ENABLED_KEY = "daemon.enrich_enabled"
_DAEMON_DECAY_ENABLED_KEY = "daemon.decay_enabled"
_DAEMON_CRYSTALLIZE_ENABLED_KEY = "daemon.crystallize_enabled"
_DAEMON_TASK_MOVER_ENABLED_KEY = "daemon.task_mover_enabled"
_DAEMON_RESTATED_MERGE_ENABLED_KEY = "daemon.restated_merge_enabled"
_DAEMON_IDEA_JUDGE_ENABLED_KEY = "daemon.idea_judge_enabled"
_DAEMON_PEOPLE_EMAIL_EVIDENCE_KEY = "daemon.people_email_evidence_enabled"
_LESSON_COMPILE_AGY_ENABLED_KEY = "lesson_compile.agy_enabled"
_AUTONOMY_EMAIL_TO_KEY = "plugins.autonomy.email_to"
_AUTONOMY_EMAIL_SMTP_URL_KEY = "plugins.autonomy.email_smtp_url"
# The mail door's four keys — the mailbox URL, the sender allow-list, the
# server-identity token and the published capture address — retired with its
# transport (agentm-vault plan 16). A chat surface writes by dropping a card into
# `agent/inbox/` over Google Drive, which needs no credential on any device and
# no inbound connection to this machine, so there is nothing here to configure.
# The two `email_*` keys below are a different thing and stay: they send the
# operator a nightly digest.
#: Optional — the verified sending address for relays (e.g. Resend) that
#: require a domain-verified From distinct from the SMTP auth username.
#: Absent → the sender falls back to email_to (mail-to-self, fine for a
#: local/on-device relay with no domain-verification requirement).
_AUTONOMY_EMAIL_FROM_KEY = "plugins.autonomy.email_from"


def _resolve_install_prefix(cli_arg: Optional[str] = None) -> Path:
    """Resolve install prefix: --install-prefix → $AGENTM_INSTALL_PREFIX → ~/.claude."""
    if cli_arg:
        return Path(os.path.expanduser(cli_arg))
    env = os.environ.get("AGENTM_INSTALL_PREFIX", "").strip()
    if env:
        return Path(os.path.expanduser(env))
    return Path.home() / ".claude"


def _config_path(prefix: Path) -> Path:
    return prefix / _CONFIG_FILENAME


def _read_config(prefix: Path) -> Optional[dict]:
    """Return parsed config dict or None if file missing/malformed."""
    path = _config_path(prefix)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def _write_config(prefix: Path, config: dict) -> Path:
    """Write config atomically; ensure schema_version present + bumped to v2.

    Sets owner-only permissions (0600) on every write — this file has
    carried non-secret settings for most of its life, but `--email-smtp-url`
    can now embed a live credential (an SMTP/relay password or API key), so
    the file is private unconditionally rather than only when a secret
    happens to be present. It is so from the first byte: `mkstemp` makes the
    temporary file 0600, under a name nobody can guess, and refuses one that is
    there already, so no other user can read it, or plant a link in its place,
    while it is being written. Windows has no such mode bits; the file has its
    folder's permissions there.
    """
    prefix.mkdir(parents=True, exist_ok=True)
    config = dict(config)
    config["schema_version"] = _SCHEMA_VERSION
    # Through a link, so a config kept in a dotfiles repo keeps being one.
    path = Path(os.path.realpath(_config_path(prefix)))
    body = json.dumps(config, indent=2) + "\n"
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(body)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise
    return path


# -----------------------------------------------------------------------------
# Operations
# -----------------------------------------------------------------------------

def cmd_set_vault_path(prefix: Path, raw_path: str) -> int:
    """Write vault path to the plugin-namespaced key + set storage.backend=vault.

    Writes `plugins.obsidian-vault.vault_path` (V5-7) and `storage.backend=vault`
    so the selection resolver sees an explicit backend. Validates the target is an
    existing directory. Idempotent: silent no-op when the value is unchanged.
    """
    candidate = Path(os.path.expanduser(raw_path)).resolve()
    if not candidate.is_dir():
        print(
            f"[agentm_config] refusing to set vault_path: {candidate} is not an existing directory",
            file=sys.stderr,
        )
        return 2
    config = _read_config(prefix) or {}
    if config.get(_PLUGIN_VAULT_PATH_KEY) == str(candidate) and config.get(_STORAGE_BACKEND_KEY) == "vault":
        # Idempotent — silent no-op when both values are already correct.
        return 0
    config[_PLUGIN_VAULT_PATH_KEY] = str(candidate)
    config[_STORAGE_BACKEND_KEY] = "vault"
    written = _write_config(prefix, config)
    print(f"{_PLUGIN_VAULT_PATH_KEY} = {candidate}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def cmd_set_state_mode(prefix: Path, mode: str) -> int:
    """Set the device-level `state_mode` field (the on-host run mode; DC-8).

    Accepts 'local' or 'backend'. 'vault' is a deprecated alias for 'backend'
    that is accepted for backward compat and normalized at write time (LC-5).
    This is the post-install / `/setup` way to opt a machine into repo-local
    (vault-less) harness state without re-running the full installer. Idempotent:
    a silent no-op when the value is already set. The repo-local
    `<repo>/.harness/.project-mode` marker stays the higher-precedence per-repo
    override (DC-2).
    """
    if mode not in _STATE_MODES:
        print(
            f"[agentm_config] refusing to set state_mode: {mode!r} is not 'local', 'backend', or 'vault'",
            file=sys.stderr,
        )
        return 2
    # LC-5: normalize deprecated "vault" alias to "backend" at write time.
    if mode == "vault":
        mode = "backend"
    config = _read_config(prefix) or {}
    if config.get("state_mode") == mode:
        # Idempotent — silent no-op when value unchanged.
        return 0
    config["state_mode"] = mode
    written = _write_config(prefix, config)
    print(f"state_mode = {mode}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def cmd_set_memory_root(prefix: Path, raw: str) -> int:
    """Set `plugins.obsidian-vault.memory_root` — where the agent's own tree begins.

    A **vault-relative** prefix (e.g. `Agent`), not an absolute path: the key
    names a place inside the vault, and an absolute value would escape it. The
    empty string is a legitimate value meaning "the memory root is the vault
    root" — that is the pre-cutover topology and the default when the key is
    absent — so clearing it goes through `--unset` rather than being spelled as
    an empty `--memory-root`.

    Does NOT validate that the directory exists. The vault may be on a mount
    that is offline at configuration time, and refusing here would make the
    config unwritable exactly when an operator is trying to repair it; the
    resolver in `harness_memory.memory_root()` skips gracefully instead.
    Idempotent: a silent no-op when the value is already set.
    """
    rel = raw.strip().replace("\\", "/").strip("/")
    if not rel:
        print(
            "[agentm_config] refusing to set memory_root: value must be a "
            "non-empty vault-relative prefix (use --unset memory_root to clear "
            "it, which means the memory root is the vault root)",
            file=sys.stderr,
        )
        return 2
    if raw.strip().startswith("/") or ":" in rel or ".." in rel.split("/"):
        print(
            f"[agentm_config] refusing to set memory_root to {raw.strip()!r}: it "
            "must be a relative prefix inside the vault, not an absolute path "
            "and not an upward traversal",
            file=sys.stderr,
        )
        return 2
    config = _read_config(prefix) or {}
    if config.get(_PLUGIN_MEMORY_ROOT_KEY) == rel:
        # Idempotent — silent no-op when value unchanged.
        return 0
    config[_PLUGIN_MEMORY_ROOT_KEY] = rel
    written = _write_config(prefix, config)
    print(f"{_PLUGIN_MEMORY_ROOT_KEY} = {rel}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


_DAEMON_SPACES_KEY = "daemon.spaces"


def cmd_set_daemon_space(prefix: Path, name: str, raw: str) -> int:
    """Set `daemon.spaces.<name>` — the vault-relative directory the daemon
    writes a logical space to (`memory`, `projects`, `diagnostics`).

    The key is a nested object under the literal flat key `daemon.spaces`, so
    `--get daemon.spaces.memory` finds nothing and a hand edit is the only
    other way in; this setter is what the root casing (agentm-vault plan 08)
    changes `agent/memory` and `projects` through, since that file also holds
    the mail door's credential and is never rewritten by hand. The value is a
    vault-relative prefix like `memory_root`'s: no absolute path, no upward
    traversal. Idempotent: a silent no-op when the value is already set.
    """
    name = name.strip()
    rel = raw.strip().replace("\\", "/").strip("/")
    if not name or not rel:
        print("[agentm_config] refusing to set a daemon space: both the space name and a "
              "non-empty vault-relative directory are required", file=sys.stderr)
        return 2
    if raw.strip().startswith("/") or ":" in rel or ".." in rel.split("/"):
        print(f"[agentm_config] refusing to set daemon.spaces.{name} to {raw.strip()!r}: it "
              "must be a relative directory inside the vault, not an absolute path "
              "and not an upward traversal", file=sys.stderr)
        return 2
    config = _read_config(prefix) or {}
    spaces = config.get(_DAEMON_SPACES_KEY)
    if not isinstance(spaces, dict):
        spaces = {}
    if spaces.get(name) == rel:
        return 0
    spaces = dict(spaces)
    spaces[name] = rel
    config[_DAEMON_SPACES_KEY] = spaces
    written = _write_config(prefix, config)
    print(f"{_DAEMON_SPACES_KEY}.{name} = {rel}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def cmd_set_storage_backend(prefix: Path, name: str) -> int:
    """Set the device-level `storage.backend` field — the selected backend protocol name (V5-1 part 5).

    Validates a **non-empty** string only — deliberately NOT against the backend
    registry. The fail-loud philosophy of the selection resolver
    (`backend_selection.py`) requires being able to *configure* a backend whose
    plugin is not yet installed: the loud refusal happens at selection time (the
    resolver raises an install-the-plugin error), never here, and never as a
    silent demotion. Stored under the literal flat key `"storage.backend"` so it
    round-trips through `--get`/`--unset`. Idempotent: a silent no-op when the
    value is already set.
    """
    backend = name.strip()
    if not backend:
        print(
            "[agentm_config] refusing to set storage.backend: name must be a non-empty string",
            file=sys.stderr,
        )
        return 2
    config = _read_config(prefix) or {}
    if config.get(_STORAGE_BACKEND_KEY) == backend:
        # Idempotent — silent no-op when value unchanged.
        return 0
    config[_STORAGE_BACKEND_KEY] = backend
    written = _write_config(prefix, config)
    print(f"storage.backend = {backend}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def cmd_set_enrich_enabled(prefix: Path, value: str) -> int:
    """Let the nightly enrichment batch run (`daemon.enrich_enabled`).

    Off in the shipped configuration for a reason the daemon's own comment
    states plainly: this flag *spends*. Armed, the nightly batch makes
    `claude -p` calls on this machine under its budget, so it is set by an
    operator deciding for their own install and never by a binary update.

    It no longer arms anything on the capture path. The eager trigger — a
    model call per note as the note landed — retired with the vault series'
    capture-writers landing; capture makes no model call at all now.

    `agentmd enrich --yes` runs one batch without this — the flag is for the
    standing behaviour, not for trying it once. Idempotent: silent no-op when
    unchanged.
    """
    normalized = value.strip().lower()
    if normalized not in ("true", "false"):
        print(
            f"[agentm_config] refusing to set enrich_enabled: {value!r} is not "
            "'true' or 'false'",
            file=sys.stderr,
        )
        return 2
    enabled = normalized == "true"
    config = _read_config(prefix) or {}
    if config.get(_DAEMON_ENRICH_ENABLED_KEY) == enabled:
        return 0
    config[_DAEMON_ENRICH_ENABLED_KEY] = enabled
    written = _write_config(prefix, config)
    print(f"{_DAEMON_ENRICH_ENABLED_KEY} = {enabled}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def cmd_set_crystallize_enabled(prefix: Path, value: str) -> int:
    """Let the weekly crystallize phase run (`daemon.crystallize_enabled`).

    The second switch that arms spending, and its own rather than a share of
    `--enrich-enabled`, because the two are decided at different times: the
    batch was armed once the operator had read a supervised run, and this phase
    earns the same reading of its own. One switch for two spenders would mean
    arming the second by turning on the first.

    What it arms is small and rare — one model call per recurrence that cleared
    the bar of three sources across two sessions seven days apart, capped at
    five lessons a run, once a week — and what it writes is permanent: a lesson
    lands in the decay-exempt layer, where nothing ages it out. That is why the
    tier table pins the job strong without audit and why nothing but a person
    turns it on.

    `agentmd crystallize --yes` runs one pass without this, and
    `--dry-run` finds the recurrences for free. Idempotent: silent no-op when
    unchanged.
    """
    normalized = value.strip().lower()
    if normalized not in ("true", "false"):
        print(
            f"[agentm_config] refusing to set crystallize_enabled: {value!r} is "
            "not 'true' or 'false'",
            file=sys.stderr,
        )
        return 2
    enabled = normalized == "true"
    config = _read_config(prefix) or {}
    if config.get(_DAEMON_CRYSTALLIZE_ENABLED_KEY) == enabled:
        return 0
    config[_DAEMON_CRYSTALLIZE_ENABLED_KEY] = enabled
    written = _write_config(prefix, config)
    print(f"{_DAEMON_CRYSTALLIZE_ENABLED_KEY} = {enabled}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def cmd_set_people_email_evidence_enabled(prefix: Path, value: str) -> int:
    """Let a mail thread with you count as shared work for a people page
    (`daemon.people_email_evidence_enabled`, task 179 step 7).

    A person gets an entity page once named in two pieces of shared work. On,
    a thread with you from an email source counts as one for each person on
    it. It ships off, and nothing reads mail yet: the switch waits for an
    email ingest. Idempotent: silent no-op when unchanged.
    """
    normalized = value.strip().lower()
    if normalized not in ("true", "false"):
        print(
            f"[agentm_config] refusing to set people_email_evidence_enabled: {value!r} is "
            "not 'true' or 'false'",
            file=sys.stderr,
        )
        return 2
    enabled = normalized == "true"
    config = _read_config(prefix) or {}
    if config.get(_DAEMON_PEOPLE_EMAIL_EVIDENCE_KEY) == enabled:
        return 0
    config[_DAEMON_PEOPLE_EMAIL_EVIDENCE_KEY] = enabled
    written = _write_config(prefix, config)
    print(f"{_DAEMON_PEOPLE_EMAIL_EVIDENCE_KEY} = {enabled}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def cmd_set_restated_merge_enabled(prefix: Path, value: str) -> int:
    """Let the night merge restated rules (`daemon.restated_merge_enabled`).

    The restated-rules pass shortlists convention, preference and workflow
    pairs by embedding similarity and asks the strong tier whether each is the
    same rule restated (task 178, step 8). Off, it judges and reports without
    merging; on, a pair judged the same merges by supersede, the older note
    keeping its path and taking the newer wording. `agentmd restated -apply
    -yes` merges by hand without this. Idempotent: silent no-op when unchanged.
    """
    normalized = value.strip().lower()
    if normalized not in ("true", "false"):
        print(
            f"[agentm_config] refusing to set restated_merge_enabled: {value!r} is "
            "not 'true' or 'false'",
            file=sys.stderr,
        )
        return 2
    enabled = normalized == "true"
    config = _read_config(prefix) or {}
    if config.get(_DAEMON_RESTATED_MERGE_ENABLED_KEY) == enabled:
        return 0
    config[_DAEMON_RESTATED_MERGE_ENABLED_KEY] = enabled
    written = _write_config(prefix, config)
    print(f"{_DAEMON_RESTATED_MERGE_ENABLED_KEY} = {enabled}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def cmd_set_idea_judge_enabled(prefix: Path, value: str) -> int:
    """Let the night's idea judge write (`daemon.idea_judge_enabled`).

    The sessions record their idea-shaped remarks in their traces and file
    nothing; `agentmd judge-ideas -apply` asks the judge what each one was —
    steering, a repeat of an idea card, or a new idea (task 192). Off, it
    judges and reports what it would write; on, a repeat is added to its card
    under `## Added by dreaming` and a new idea is carded in the inbox. It
    never creates a card in `personal/ideas/`. Idempotent: silent no-op when
    unchanged.
    """
    normalized = value.strip().lower()
    if normalized not in ("true", "false"):
        print(
            f"[agentm_config] refusing to set idea_judge_enabled: {value!r} is "
            "not 'true' or 'false'",
            file=sys.stderr,
        )
        return 2
    enabled = normalized == "true"
    config = _read_config(prefix) or {}
    if config.get(_DAEMON_IDEA_JUDGE_ENABLED_KEY) == enabled:
        return 0
    config[_DAEMON_IDEA_JUDGE_ENABLED_KEY] = enabled
    written = _write_config(prefix, config)
    print(f"{_DAEMON_IDEA_JUDGE_ENABLED_KEY} = {enabled}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def cmd_set_lesson_compile_agy_enabled(prefix: Path, value: str) -> int:
    """Let the night's lesson compile read Antigravity sessions
    (`lesson_compile.agy_enabled`, task 199).

    Off, each agy slice is still digested by a model `agy models` serves, and
    the digest is written to the dry report in the engine's state directory
    (`lesson-compile/agy-dry/`) and goes no further. On, the digests join their project's compile. Read the
    dry report against a few sessions you remember before turning it on.
    Idempotent: silent no-op when unchanged.
    """
    normalized = value.strip().lower()
    if normalized not in ("true", "false"):
        print(
            f"[agentm_config] refusing to set lesson_compile.agy_enabled: {value!r} is "
            "not 'true' or 'false'",
            file=sys.stderr,
        )
        return 2
    enabled = normalized == "true"
    config = _read_config(prefix) or {}
    if config.get(_LESSON_COMPILE_AGY_ENABLED_KEY) == enabled:
        return 0
    config[_LESSON_COMPILE_AGY_ENABLED_KEY] = enabled
    written = _write_config(prefix, config)
    print(f"{_LESSON_COMPILE_AGY_ENABLED_KEY} = {enabled}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def cmd_set_task_mover_enabled(prefix: Path, value: str) -> int:
    """Let the night move closed tasks (`daemon.task_mover_enabled`).

    Two weeks after a task's tracker reads `done` or `dropped`, the night moves
    its whole folder to the project's `completed/tasks/` and rewrites the links
    into it (task 177). Off, the night plans those moves every night and lists
    them in the morning note without making one; the operator turns it on once
    the first supervised move has been read. `agentmdream move-tasks -apply`
    moves by hand without this. Idempotent: silent no-op when unchanged.
    """
    normalized = value.strip().lower()
    if normalized not in ("true", "false"):
        print(
            f"[agentm_config] refusing to set task_mover_enabled: {value!r} is "
            "not 'true' or 'false'",
            file=sys.stderr,
        )
        return 2
    enabled = normalized == "true"
    config = _read_config(prefix) or {}
    if config.get(_DAEMON_TASK_MOVER_ENABLED_KEY) == enabled:
        return 0
    config[_DAEMON_TASK_MOVER_ENABLED_KEY] = enabled
    written = _write_config(prefix, config)
    print(f"{_DAEMON_TASK_MOVER_ENABLED_KEY} = {enabled}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def cmd_set_decay_enabled(prefix: Path, value: str) -> int:
    """Let the ranker run the contract's decay curve (`daemon.decay_enabled`).

    Off in the shipped configuration because of what it was measured to cost on
    a corpus with no age spread: scored against the frozen gold set with decay
    as the only variable, R@5 fell 0.781 to 0.750 and two questions flipped to a
    miss, because 89% of the corpus was under a month old and exactly five notes
    of 15,824 crossed any band. That is a reason to wait for age, not a reason
    to ship a curve nobody reads.

    Unlike `--enrich-enabled`, this spends nothing and writes nothing: it
    changes the order of results and nothing else, and turning it off puts the
    order back. What it does change is every ranking at once, which is why the
    retrieval gate is run on both sides of the flip.

    Idempotent: silent no-op when unchanged.
    """
    normalized = value.strip().lower()
    if normalized not in ("true", "false"):
        print(
            f"[agentm_config] refusing to set decay_enabled: {value!r} is not "
            "'true' or 'false'",
            file=sys.stderr,
        )
        return 2
    enabled = normalized == "true"
    config = _read_config(prefix) or {}
    if config.get(_DAEMON_DECAY_ENABLED_KEY) == enabled:
        return 0
    config[_DAEMON_DECAY_ENABLED_KEY] = enabled
    written = _write_config(prefix, config)
    print(f"{_DAEMON_DECAY_ENABLED_KEY} = {enabled}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def cmd_set_notify_enabled(prefix: Path, value: str) -> int:
    """Set the on-device notification opt-in (`plugins.autonomy.notify_enabled`).

    Accepts 'true'/'false' (case-insensitive). Absent by default — the
    notification channel (`session_notify.py`) graceful-skips until this is
    explicitly set true. Idempotent: silent no-op when unchanged.
    """
    normalized = value.strip().lower()
    if normalized not in ("true", "false"):
        print(
            f"[agentm_config] refusing to set notify_enabled: {value!r} is not 'true' or 'false'",
            file=sys.stderr,
        )
        return 2
    enabled = normalized == "true"
    config = _read_config(prefix) or {}
    if config.get(_AUTONOMY_NOTIFY_ENABLED_KEY) == enabled:
        return 0
    config[_AUTONOMY_NOTIFY_ENABLED_KEY] = enabled
    written = _write_config(prefix, config)
    print(f"{_AUTONOMY_NOTIFY_ENABLED_KEY} = {enabled}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def cmd_set_email_to(prefix: Path, address: str) -> int:
    """Set the daily-digest-email recipient (`plugins.autonomy.email_to`).

    Validates a non-empty string only — no email-format validation, matching
    `cmd_set_storage_backend`'s fail-loud-at-use-time philosophy rather than a
    silent demotion here. Idempotent: silent no-op when unchanged.
    """
    address = address.strip()
    if not address:
        print(
            "[agentm_config] refusing to set email_to: address must be a non-empty string",
            file=sys.stderr,
        )
        return 2
    config = _read_config(prefix) or {}
    if config.get(_AUTONOMY_EMAIL_TO_KEY) == address:
        return 0
    config[_AUTONOMY_EMAIL_TO_KEY] = address
    written = _write_config(prefix, config)
    print(f"{_AUTONOMY_EMAIL_TO_KEY} = {address}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def cmd_set_email_from(prefix: Path, address: str) -> int:
    """Set the verified sending address (`plugins.autonomy.email_from`).

    Optional. Some relays (Resend and similar transactional-email services)
    require a domain-verified From distinct from the SMTP auth username —
    this field carries that address. Absent, the sender falls back to
    email_to. Validates a non-empty string only. Idempotent.
    """
    address = address.strip()
    if not address:
        print(
            "[agentm_config] refusing to set email_from: address must be a non-empty string",
            file=sys.stderr,
        )
        return 2
    config = _read_config(prefix) or {}
    if config.get(_AUTONOMY_EMAIL_FROM_KEY) == address:
        return 0
    config[_AUTONOMY_EMAIL_FROM_KEY] = address
    written = _write_config(prefix, config)
    print(f"{_AUTONOMY_EMAIL_FROM_KEY} = {address}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def _mask_smtp_url_password(url: str) -> str:
    """Mask a `smtp://[user[:password]@]host[:port]` URL's password for
    display — the config file and the writer's return value still carry the
    real credential; only terminal/log-facing output goes through this.
    Malformed input (no `://`, no `@`) is returned unchanged rather than
    guessed at."""
    if "://" not in url or "@" not in url:
        return url
    scheme, rest = url.split("://", 1)
    creds, _, hostpart = rest.rpartition("@")
    if ":" not in creds:
        return url
    user, _, _password = creds.partition(":")
    return f"{scheme}://{user}:***@{hostpart}"


def cmd_set_email_smtp_url(prefix: Path, url: str) -> int:
    """Set the first-party SMTP/mail-agent target (`plugins.autonomy.email_smtp_url`).

    The operator's own mail relay or on-device mail agent — never a
    third-party push service. Validates a non-empty string only. Idempotent:
    silent no-op when unchanged. The confirmation echo masks any embedded
    password (`_mask_smtp_url_password`) — the real value is still written
    to the config file untouched; only the terminal-facing echo is redacted.
    """
    url = url.strip()
    if not url:
        print(
            "[agentm_config] refusing to set email_smtp_url: url must be a non-empty string",
            file=sys.stderr,
        )
        return 2
    config = _read_config(prefix) or {}
    if config.get(_AUTONOMY_EMAIL_SMTP_URL_KEY) == url:
        return 0
    config[_AUTONOMY_EMAIL_SMTP_URL_KEY] = url
    written = _write_config(prefix, config)
    print(f"{_AUTONOMY_EMAIL_SMTP_URL_KEY} = {_mask_smtp_url_password(url)}")
    print(f"(written to {written})", file=sys.stderr)
    return 0


def cmd_get(prefix: Path, field: str) -> int:
    """Read a single field; rc=0 if present, rc=1 silent if absent.

    For `vault_path`: checks `plugins.obsidian-vault.vault_path` first (V5-7
    plugin-namespaced key), then falls back to the legacy flat `vault_path` key,
    so shell scripts that call `--get vault_path` work before and after migration.
    """
    config = _read_config(prefix)
    if not config:
        return 1
    if field == "vault_path":  # CLI field name — reads plugin key (legacy fallback)
        value = config.get(_PLUGIN_VAULT_PATH_KEY) or config.get("vault_path")  # legacy fallback
    elif field == "memory_root":  # CLI shorthand for the plugin-namespaced key
        value = config.get(_PLUGIN_MEMORY_ROOT_KEY)
    else:
        value = config.get(field)
    if value is None:
        return 1
    if isinstance(value, (dict, list)):
        print(json.dumps(value))
    else:
        print(value)
    return 0


def cmd_list(prefix: Path) -> int:
    """Dump the full config as JSON. rc=1 silent if config missing.

    Masks `plugins.autonomy.email_smtp_url`'s embedded password (via
    `_mask_smtp_url_password`) — a `--list` dump is a broad, casual view of
    the whole config, not a deliberate single-field fetch, so a
    credential-bearing field defaults to redacted here. Use
    `--get plugins.autonomy.email_smtp_url` to read the real value when you
    specifically need it.
    """
    config = _read_config(prefix)
    if config is None:
        return 1
    display = dict(config)
    raw_smtp_url = display.get(_AUTONOMY_EMAIL_SMTP_URL_KEY)
    if isinstance(raw_smtp_url, str):
        display[_AUTONOMY_EMAIL_SMTP_URL_KEY] = _mask_smtp_url_password(raw_smtp_url)
    print(json.dumps(display, indent=2))
    return 0


def cmd_unset(prefix: Path, field: str) -> int:
    """Clear a field. rc=0 if removed; rc=1 silent if config or field missing.

    For `vault_path`: removes `plugins.obsidian-vault.vault_path` (V5-7) AND the
    legacy flat `vault_path` key if present, so a single `--unset vault_path`
    fully clears the vault configuration regardless of which key format is in use.
    Returns rc=0 if either key was removed; rc=1 only when neither is present.
    """
    config = _read_config(prefix)
    if not config:
        return 1
    if field == "schema_version":
        # schema_version is structural — refuse to remove via --unset.
        print(
            "[agentm_config] refusing to --unset schema_version (structural field)",
            file=sys.stderr,
        )
        return 2
    if field == "vault_path":  # CLI field name — clears plugin + legacy keys
        removed = False
        if _PLUGIN_VAULT_PATH_KEY in config:
            del config[_PLUGIN_VAULT_PATH_KEY]
            removed = True
        if "vault_path" in config:  # legacy key — remove both on unset
            del config["vault_path"]  # legacy key
            removed = True
        if not removed:
            return 1
        _write_config(prefix, config)
        return 0
    if field == "memory_root":  # CLI shorthand — clearing means "the vault root"
        if _PLUGIN_MEMORY_ROOT_KEY not in config:
            return 1
        del config[_PLUGIN_MEMORY_ROOT_KEY]
        _write_config(prefix, config)
        return 0
    if field not in config:
        return 1
    del config[field]
    _write_config(prefix, config)
    return 0


# -----------------------------------------------------------------------------
# CLI
# -----------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read/write fields in ~/.claude/.agentm-config.json.",
    )
    parser.add_argument(
        "--install-prefix",
        default=None,
        help="override install prefix; default: $AGENTM_INSTALL_PREFIX or ~/.claude",
    )
    op = parser.add_mutually_exclusive_group(required=True)
    op.add_argument("--vault-path", metavar="PATH", help="set vault_path field")
    op.add_argument("--memory-root", metavar="REL",
                    help="set plugins.obsidian-vault.memory_root — the "
                         "vault-relative prefix where the agent's own tree "
                         "begins (e.g. 'agent'); unset means the vault root")
    op.add_argument("--set-space", nargs=2, metavar=("NAME", "REL"),
                    help="set daemon.spaces.NAME — the vault-relative directory the "
                         "daemon writes that space to (e.g. memory agent/memory)")
    op.add_argument("--state-mode", metavar="MODE", choices=_STATE_MODES,
                    help="set state_mode field (how harness state is stored: local|backend; 'vault' is a deprecated alias for 'backend')")
    op.add_argument("--storage-backend", metavar="NAME",
                    help="set storage.backend field (the selected storage backend protocol name)")
    op.add_argument("--notify-enabled", metavar="{true,false}",
                    help="set plugins.autonomy.notify_enabled — opt in/out of the daily on-device notification")
    op.add_argument("--enrich-enabled", metavar="{true,false}",
                    help="set daemon.enrich_enabled — let the nightly enrichment "
                         "batch run; it makes model calls, under its budget")
    op.add_argument("--decay-enabled", metavar="{true,false}",
                    help="set daemon.decay_enabled — let the ranker run the "
                         "contract's decay curve; it changes ranking, never a file")
    op.add_argument("--crystallize-enabled", metavar="{true,false}",
                    help="set daemon.crystallize_enabled — let the weekly "
                         "crystallize phase run; it makes model calls, under its budget")
    op.add_argument("--task-mover-enabled", metavar="{true,false}",
                    help="set daemon.task_mover_enabled — let the night move a closed "
                         "task's folder to completed/tasks/ two weeks after it closes")
    op.add_argument("--restated-merge-enabled", metavar="{true,false}",
                    help="set daemon.restated_merge_enabled — let the night merge convention, "
                         "preference and workflow pairs its judge calls the same rule restated")
    op.add_argument("--idea-judge-enabled", metavar="{true,false}",
                    help="set daemon.idea_judge_enabled — let the night's idea judge add a repeat "
                         "to its idea card and card a new idea in the inbox (off: it reports only)")
    op.add_argument("--lesson-compile-agy-enabled", metavar="{true,false}",
                    help="set lesson_compile.agy_enabled — let the night's lesson compile use "
                         "Antigravity sessions (off: their digests go to a dry report only)")
    op.add_argument("--people-email-evidence-enabled", metavar="{true,false}",
                    help="set daemon.people_email_evidence_enabled — let a mail thread with you "
                         "count as shared work for a people page (ships off; nothing reads mail yet)")
    op.add_argument("--email-to", metavar="ADDRESS",
                    help="set plugins.autonomy.email_to — opt in to the daily digest email")
    op.add_argument("--email-smtp-url", metavar="URL",
                    help="set plugins.autonomy.email_smtp_url — the first-party SMTP/mail-agent target")
    op.add_argument("--email-from", metavar="ADDRESS",
                    help="set plugins.autonomy.email_from — the verified sending address (optional; some relays require this distinct from the SMTP auth username)")
    op.add_argument("--get", metavar="FIELD", help="read single field to stdout")
    op.add_argument("--list", action="store_true", help="dump full config as JSON")
    op.add_argument("--unset", metavar="FIELD", help="clear a field")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    prefix = _resolve_install_prefix(args.install_prefix)

    if args.vault_path is not None:
        return cmd_set_vault_path(prefix, args.vault_path)
    if args.memory_root is not None:
        return cmd_set_memory_root(prefix, args.memory_root)
    if args.set_space is not None:
        return cmd_set_daemon_space(prefix, args.set_space[0], args.set_space[1])
    if args.state_mode is not None:
        return cmd_set_state_mode(prefix, args.state_mode)
    if args.storage_backend is not None:
        return cmd_set_storage_backend(prefix, args.storage_backend)
    if args.notify_enabled is not None:
        return cmd_set_notify_enabled(prefix, args.notify_enabled)
    if args.enrich_enabled is not None:
        return cmd_set_enrich_enabled(prefix, args.enrich_enabled)
    if args.decay_enabled is not None:
        return cmd_set_decay_enabled(prefix, args.decay_enabled)
    if args.crystallize_enabled is not None:
        return cmd_set_crystallize_enabled(prefix, args.crystallize_enabled)
    if args.task_mover_enabled is not None:
        return cmd_set_task_mover_enabled(prefix, args.task_mover_enabled)
    if args.restated_merge_enabled is not None:
        return cmd_set_restated_merge_enabled(prefix, args.restated_merge_enabled)
    if args.idea_judge_enabled is not None:
        return cmd_set_idea_judge_enabled(prefix, args.idea_judge_enabled)
    if args.lesson_compile_agy_enabled is not None:
        return cmd_set_lesson_compile_agy_enabled(prefix, args.lesson_compile_agy_enabled)
    if args.people_email_evidence_enabled is not None:
        return cmd_set_people_email_evidence_enabled(prefix, args.people_email_evidence_enabled)
    if args.email_to is not None:
        return cmd_set_email_to(prefix, args.email_to)
    if args.email_smtp_url is not None:
        return cmd_set_email_smtp_url(prefix, args.email_smtp_url)
    if args.email_from is not None:
        return cmd_set_email_from(prefix, args.email_from)
    if args.get is not None:
        return cmd_get(prefix, args.get)
    if args.list:
        return cmd_list(prefix)
    if args.unset is not None:
        return cmd_unset(prefix, args.unset)
    # argparse should prevent this branch via required=True.
    parser.print_help(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
