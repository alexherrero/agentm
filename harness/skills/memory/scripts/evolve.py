#!/usr/bin/env python3
# evolve.py — canonical /memory evolve primitive.
#
# Archives an existing entry + writes a new entry in its place (in-place
# or with --new-slug rename). Both files cross-link via supersedes /
# superseded_by frontmatter so the supersession graph is queryable. Every other
# field of the old entry is carried over to the new one, line for line.
# Recall walls lifecycle: superseded entries by default (the explicit query brings them back demoted).
#
# Used by:
#   - `/memory evolve`, and the reflection review's "supersede existing entry X"
#   - A hand run (`python3 evolve.py ...`)
#   - Smoke install fixture tests
#
# This script is the one implementation: `/memory evolve` (see SKILL.md) runs it.
#
# v0.9.0+ — gemini-cli host removed per ROADMAP item #15.
# Vec-index update deferred to plan #7a part 1 task 4.

from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

# vault_lock.py is a byte-identical vendored sibling in THIS scripts/ dir
# (DC-9): top-level scripts/vault_lock.py is NOT on sys.path in a real install,
# so the memory skill carries its own copy; scripts/check-vault-lock-parity.sh
# enforces byte-identity between the two. Inject this dir so the sibling import
# resolves however evolve.py is invoked (subprocess or imported-by-hook).
# Mirrors recall.py's own sys.path injection.
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from vault_lock import vault_mutex  # noqa: E402
import card_shape  # noqa: E402  (same skill dir; the card's order and its line-level edits)
import fingerprint  # noqa: E402  (same skill dir)
import lifecycle_transitions  # noqa: E402  (same skill dir; where an archived note lives)
import stem_links  # noqa: E402  (same skill dir; the link-valued keys' form, task 193 LD-5)
from storage_device_local import DeviceLocalBackend  # noqa: E402

try:
    import yaml  # PyYAML is already a toolkit dep via validate-manifests.py
except ImportError:  # pragma: no cover
    print(
        "ERROR: PyYAML not installed. Run `pip install pyyaml`.",
        file=sys.stderr,
    )
    raise

_KEBAB_SEGMENT = re.compile(r"^[a-z0-9-]+$")
_FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n", re.DOTALL)


def _today_iso() -> str:
    """Today's date in YYYY-MM-DD (ISO 8601) for frontmatter created/updated fields."""
    return date.today().isoformat()


def _today_compact() -> str:
    """Today's date in YYYYMMDD (no hyphens) for archive filename suffix.

    The archive path is archive/<original-path>.YYYYMMDD.md; hyphens are
    omitted to keep filenames readable.
    """
    return date.today().strftime("%Y%m%d")


def _now_iso_utc() -> str:
    """ISO-8601 UTC timestamp with second precision."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_frontmatter(content: str) -> tuple[dict, str]:
    """Parse YAML frontmatter from entry content. Returns (frontmatter, body).

    Raises ValueError if frontmatter is missing or unparseable.
    """
    m = _FRONTMATTER_RE.match(content)
    if not m:
        raise ValueError("frontmatter missing or malformed (expected leading --- ... --- block)")
    fm_text = m.group(1)
    body = content[m.end():]
    try:
        fm = yaml.safe_load(fm_text)
    except yaml.YAMLError as e:
        raise ValueError(f"frontmatter YAML parse failed: {e}") from e
    if not isinstance(fm, dict):
        raise ValueError(f"frontmatter is not a mapping (got: {type(fm).__name__})")
    return fm, body


def _entries(content: str) -> list:
    """The frontmatter as `[(key, lines)]`: each top-level key with its lines.

    Where each key starts is the YAML parser's answer. `card_shape.split_note`
    reads only the keys agentm writes, so a hand-added `reviewed by:` counts
    there as part of the field above it, and goes when that field is set."""
    fm_text = _FRONTMATTER_RE.match(content).group(1)
    lines = fm_text.split("\n")
    starts = [(key.start_mark.line, str(key.value)) for key, _ in yaml.compose(fm_text).value]
    out = [(None, lines[:starts[0][0]])] if starts[0][0] else []
    for (line, key), (end, _) in zip(starts, starts[1:] + [(len(lines), "")]):
        out.append((key, lines[line:end]))
    return out


def _carry_over(entries: list, changes: dict[str, str], body: str) -> str:
    """The old entry's frontmatter with `changes` applied, over `body`.

    `entries` is `_entries`' reading of the old entry. A line this does not change is written back as it was,
    so a quoted link, a block list or a field this script has never heard of
    survives. The values in `changes` are already rendered as YAML."""
    for key, rendered in changes.items():
        entries = card_shape.set_value(entries, key, rendered)
    # An empty tag list is omitted, never written: check-no-empty-tags fails a
    # card that carries one.
    if (card_shape.raw_value(entries, "tags") in ("", "[]")
            and not card_shape.has_continuation(entries, "tags")):
        entries = card_shape.drop_keys(entries, "tags")
    body_stripped = body.lstrip("\n").rstrip("\n")
    return card_shape.reorder(card_shape.join_note(entries, f"---\n\n{body_stripped}\n"))


def _compute_archive_path(vault: Path, old_relative: Path, today: str) -> Path:
    """Compute archive path; append -N suffix if collision (same-day re-evolve)."""
    archive_base = vault / lifecycle_transitions.archive_destination(old_relative.as_posix())
    candidate = archive_base.with_suffix(f"{archive_base.suffix}.{today}.md")
    suffix_n = 2
    while candidate.exists():
        candidate = archive_base.with_suffix(f"{archive_base.suffix}.{today}-{suffix_n}.md")
        suffix_n += 1
        if suffix_n > 99:  # pragma: no cover
            raise FileExistsError(
                f"Archive collision: {candidate} already exists "
                f"and -2 through -99 all taken. Manual cleanup needed."
            )
    return candidate


def evolve_entry(
    vault_path: Path | str,
    old_path: Path | str,
    new_body: str,
    reason: str,
    *,
    new_slug: str | None = None,
) -> tuple[Path, Path]:
    """Evolve an existing entry: archive old + write new in its place.

    Args:
        vault_path: MemoryVault root.
        old_path: Path to old entry (absolute, or relative to vault root).
        new_body: New entry body content.
        reason: Free-text rationale for the evolution.
        new_slug: If set, new entry lands at <old-parent>/<new-slug>.md
            (renamed evolution). If None, new entry takes old's slot.

    Returns:
        Tuple of (new_entry_path, archive_path), both absolute.

    Raises:
        FileNotFoundError: if vault_path or old_path missing.
        ValueError: validation failure (empty reason, status≠active, malformed
            frontmatter, _always-load entry with --new-slug, invalid slug).
        FileExistsError: --new-slug names another entry, or an archive
            collision after max retries (rare).
    """
    vault = Path(vault_path)
    if not vault.exists() or not vault.is_dir():
        raise FileNotFoundError(f"vault path does not exist or is not a directory: {vault}")

    # Resolve old_path relative to vault if not absolute.
    old = Path(old_path)
    if not old.is_absolute():
        old = vault / old
    if not old.exists():
        raise FileNotFoundError(f"old entry does not exist: {old}")
    if not old.is_file():
        raise ValueError(f"old path is not a file: {old}")

    # Validate reason.
    reason = reason.strip()
    if not reason:
        raise ValueError("reason must be non-empty (captures WHY this evolution happened)")

    # Validate new_slug if provided.
    if new_slug is not None:
        if not _KEBAB_SEGMENT.match(new_slug):
            raise ValueError(f"new_slug {new_slug!r}: must be kebab-case (^[a-z0-9-]+$)")
        # _always-load entries can't be renamed via --new-slug.
        old_relative = old.relative_to(vault)
        if "_always-load" in old_relative.parts:
            raise ValueError(
                "cannot rename _always-load/ entries via --new-slug; "
                "evolve in place only (omit --new-slug)"
            )

    # Everything from the first read to the last write happens under ONE
    # per-vault advisory mutex, so the text, the free archive name and the free
    # rename target that were checked are still true when the notes are written.
    # The writes go through the storage seam's `write` verb
    # (agentm-memory-index.md / agentm-memory-system.md), which is atomic per
    # file. The rename-path unlink is deliberately NOT routed through the seam:
    # it is not one of save/recall/forget (memory_forget is a soft-delete status
    # flip, never an unlink), only this script's own rename bookkeeping.
    backend = DeviceLocalBackend(root=vault)
    with vault_mutex(vault):
        # Read + parse old entry.
        old_content = old.read_text(encoding="utf-8")
        fm, body = _parse_frontmatter(old_content)

        # Refuse to evolve non-active entries.
        status = fm.get("status")
        if status != "active":
            raise ValueError(
                f"old entry status is {status!r}, not 'active'. "
                f"Cannot evolve a non-active entry. Manual fix path: edit status "
                f"field if you really want to evolve it."
            )

        # Compute paths.
        old_relative = old.relative_to(vault)
        today = _today_iso()
        today_compact = _today_compact()
        archive_path = _compute_archive_path(vault, old_relative, today_compact)

        if new_slug is not None:
            new_path = old.parent / f"{new_slug}.md"
            if new_path != old and new_path.exists():
                raise FileExistsError(
                    f"{new_path} already exists; a rename never overwrites another entry. "
                    f"Pick a different --new-slug."
                )
        else:
            new_path = old  # in-place

        entries = _entries(old_content)

        # The archived copy: the old entry as it was, plus what superseded it. The
        # relation lives on the lifecycle axis, and the status says so too (task 204).
        now = _now_iso_utc()
        marks = {
            "lifecycle": "superseded",
            "status": "superseded",
            "superseded_by": stem_links.link_value_for(new_path.relative_to(vault).as_posix(), vault),
            "superseded_at": card_shape.quote(now),
            "lifecycle_since": now[:10],
            "superseded_reason": card_shape.quote(reason),
        }
        archive_content = _carry_over(entries, marks, body)

        # The new entry: every field of the old one, with only what this evolution
        # changes set again.
        changes = {
            "status": "active",
            "created": today,
            "updated": today,
            "supersedes": stem_links.link_value_for(archive_path.relative_to(vault).as_posix(), vault),
        }
        if new_slug is not None:
            changes["slug"] = new_slug
        # A fingerprint that is the hash of the old text is wrong for the new one.
        # Any other value was the caller's own, and stays.
        if card_shape.scalar(card_shape.raw_value(entries, "fingerprint")) == fingerprint.compute_fingerprint(body):
            changes["fingerprint"] = fingerprint.compute_fingerprint(new_body)
        new_content = _carry_over(entries, changes, new_body)

        # Both notes must read back, with every field evolve did not set as it
        # was, before either is written. An empty tag list is the one it drops.
        for content, was_set in ((archive_content, marks), (new_content, changes)):
            written = _parse_frontmatter(content)[0]
            lost = [key for key, value in fm.items() if key not in was_set
                    and written.get(key, ...) != value and not (key == "tags" and not value)]
            if lost:
                raise ValueError(f"evolving would change {sorted(map(str, lost))}; nothing was written")

        # Archive first (additive), then the new entry.
        backend.write(backend.resolve(*archive_path.relative_to(vault).parts), archive_content)
        if new_path == old:
            # In-place: overwrite the old path with the new entry.
            backend.write(backend.resolve(*new_path.relative_to(vault).parts), new_content)
        else:
            # Renamed: write the new path, then delete the old.
            backend.write(backend.resolve(*new_path.relative_to(vault).parts), new_content)
            old.unlink()

    return (new_path, archive_path)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="memory-evolve",
        description=(
            "Archive an existing entry + write a new entry in its place. "
            "Canonical Python implementation behind /memory evolve (see SKILL.md)."
        ),
    )
    parser.add_argument("old_path", help="path to entry being superseded (relative to vault root, or absolute)")
    parser.add_argument("reason", help="rationale for the evolution (captured in archive's superseded_reason frontmatter)")
    parser.add_argument(
        "--new-slug",
        default=None,
        help="if set, new entry lands at <old-parent>/<new-slug>.md (renamed); else in-place",
    )
    parser.add_argument(
        "--body-file",
        default="-",
        help="path to file with new entry body, or '-' for stdin (default: stdin)",
    )
    parser.add_argument(
        "--vault-path",
        required=False,
        help="path to MemoryVault root (overrides MEMORY_ROOT env var)",
    )
    return parser.parse_args(argv)


def _resolve_vault_path(arg_vault_path: str | None) -> Path:
    if arg_vault_path:
        return Path(arg_vault_path).expanduser()
    env_path = (os.environ.get("MEMORY_ROOT") or os.environ.get("MEMORY_VAULT_PATH", "")).strip()
    if env_path:
        return Path(env_path).expanduser()
    raise FileNotFoundError(
        "No vault path resolved. Set --vault-path or the MEMORY_ROOT "
        "environment variable."
    )


def _read_body(body_file: str) -> str:
    if body_file == "-":
        return sys.stdin.read()
    return Path(body_file).expanduser().read_text(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    try:
        vault = _resolve_vault_path(args.vault_path)
        new_body = _read_body(args.body_file)
        new_path, archive_path = evolve_entry(
            vault_path=vault,
            old_path=args.old_path,
            new_body=new_body,
            reason=args.reason,
            new_slug=args.new_slug,
        )
    except (FileNotFoundError, FileExistsError, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    # Stdout: <new-path>\t<archive-path> (tab-separated; script-pipeable).
    print(f"{new_path}\t{archive_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
