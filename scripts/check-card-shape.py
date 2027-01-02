#!/usr/bin/env python3
"""Gate: every note in the class directories has the card's shape, and every
idea card in `personal/ideas/` has the idea card's.

agentm-vault § The card fixes what a memory holds and the order Obsidian's
properties panel shows it in; the card backfill (agentm-vault plan 06) brought
the corpus to it, and every writer of a class card now emits it. This gate reads
the live vault, resolved at runtime, over the class directories other than
`mocs/` (generated pages; agentm-vault plan 07 owns their shape).

  a card (`type:`)    carries `title`, `status`, `lifecycle`,
                      `filing_confidence`, `source`, `trust`, `created` and
                      `updated`. A card no pass has judged yet (no
                      `enriched_at`) may wait for the deep pass to write its
                      title, and the daemon's self-probe names no transport.
                      Its fields are in the card's order; it carries no retired
                      field; `trust` is the contract's tier for its `source`;
                      `filing_confidence` is `high` exactly where `confidence`
                      is at or above the contract's floor, except on a card
                      marked `filed_by: operator`, which keeps the operator's
                      filing whatever the score; it is not `active` at `low`,
                      marked or not; `lifecycle` is on the contract's axis (`pinned`
                      included); `slug` equals the file name; and the file name
                      is a name, not a counter (the naming rule).
  a record (`kind:`)  keeps the card's order for the fields it shares, carries
                      no retired field, never carries `importance`, `why`,
                      `filing_confidence` or `trust`, and names what a trace
                      touched as `touched:`.
  neither             a note with no value in `type` or in `kind` fails. An
                      empty value and a null (`null`, `~`, Python's `None`) are
                      no value. So does a `kind` that names one of the
                      contract's memory types: that is a card whose type was
                      written in the record's field.
  an entity page      is the record `kind: entity-profile` the nightly builder
                      writes under `memory/entities/<folder>/` (task 179). It
                      carries `entity_type` (repo, issue, release or person)
                      and `entity_id`, sits in its type's folder, and carries
                      `shared_work` only on a person.
  `people:`           on any note, is a list of names: a flow list or a block
                      of `- name` lines, never a bare scalar.

The idea cards are a second walk with a shape of their own (agentm-vault plan
13, the operator's rulings of 2026-09-20). Every markdown file directly in the
vault root's `personal/ideas/`, no dotfile and nothing in a subfolder, is one:

  an idea card        is `type: idea` and carries an `area:`, the operator's
                      group name (an open set: any value is theirs). A
                      `status`, when it carries one, is `active`; a card with
                      none is read as active and the night writes it. A
                      `dismissed:`, when it carries one, is a YYYY-MM-DD day.
                      It never carries `lifecycle` or `lifecycle_since`. Its
                      fields are in the card's order, and it carries no
                      retired field.

The class card's rules stop there on purpose. Its required set names
`lifecycle`, which an idea card never carries, and it holds `filing_confidence`
to the contract's floor, while the night keeps an idea's filing whatever the
score (ruling 6). A card the operator makes by hand needs only `type: idea` and
an `area:`, so nothing else is required of one.

Two states for each walk. Until the applied card backfill writes
`memory/.card-backfill-complete` the class walk reports how many findings the
backfill will clear and exits 0: a gate that failed every build until the
operator's deploy ran would gate nothing. Once the marker exists, every finding
fails. The idea walk has its own marker, `memory/.ideas-surface-complete`, which
the ideas move writes from `scripts/migrate/ideas_migration.py --finish` once
every card reads clean. Until it exists the walk lists each finding and exits 0;
once it exists, every finding fails.

Usage:
  python3 scripts/check-card-shape.py                 # the resolved memory root
  python3 scripts/check-card-shape.py --memory-root DIR
Exit: 0 clean, before a walk's marker exists, or nothing to check; 1 on a finding.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_TOOLKIT = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
for _p in (str(_HERE), str(_TOOLKIT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import card_shape as cs  # noqa: E402
import idea_cards as ic  # noqa: E402

IGNORABLE = {".DS_Store", "Icon\r", "Icon", ".gitkeep", cs.MARKER_NAME}
IDEAS_REL = "/".join(ic.IDEAS_DIR_REL)


class Contract:
    """What the gate reads from the filing contract."""

    def __init__(self, sources: dict, floor: float, lifecycles, memory_types=()):
        self.sources = dict(sources)
        self.floor = float(floor)
        self.lifecycles = set(lifecycles)
        self.memory_types = set(memory_types)


def load_contract() -> Contract | None:
    try:
        import storage_rules  # noqa: E402
        rules = storage_rules.load()
    except Exception:  # the daemon did not answer; the contract checks are skipped, loudly
        return None
    return Contract(rules.sources(), rules.thresholds().get("low_confidence", 0.65), rules.lifecycles(),
                    rules.memory_types())


def _has_value(value: str | None) -> bool:
    """Whether a frontmatter value says anything. A writer that had no value for
    a key has left it empty, or written `null`, or Python's `None`."""
    return value is not None and value.strip().lower() not in ("", "null", "~", "none")


def _filed_by_operator(entries) -> bool:
    """The card says the operator filed it: its top-level `filed_by`, read as
    YAML, is exactly `operator`, as the daemon reads it (`FiledByOperator`,
    `daemon/internal/enrich/render.go`)."""
    block = next(("\n".join(lines) for key, lines in entries if key == "filed_by"), "")
    if not block:
        return False
    import yaml  # only a card carrying the key needs it

    try:
        fields = yaml.safe_load(block)  # `filed_by:operator` is a string, not a field
    except yaml.YAMLError:
        return False
    return isinstance(fields, dict) and fields.get("filed_by") == "operator"


def note_findings(rel: str, text: str, contract: Contract | None) -> list[str]:
    parsed = cs.split_note(text)
    if parsed is None:
        return [f"{rel}: no frontmatter block"]
    entries, _rest = parsed
    keys = [k for k, _ in entries if k]

    def get(key):
        value = cs.scalar(cs.raw_value(entries, key))
        return value if value not in ("",) else None

    out = [f"{rel}: {f}" for f in cs.order_findings(keys)]
    retired = [k for k in keys if k in cs.RETIRED_FIELDS]
    if retired:
        out.append(f"{rel}: retired field(s) {retired}")
    stem = Path(rel).stem
    if get("slug") is not None and get("slug") != stem:
        out.append(f"{rel}: `slug: {get('slug')}` is not the file name")

    if not _has_value(get("type")) and not _has_value(get("kind")):
        out.append(f"{rel}: carries neither `type` nor `kind`")
    elif "type" in keys:
        if "kind" in keys:
            out.append(f"{rel}: carries both `type` and `kind`")
        judged = get("enriched_at") is not None
        probe = cs.raw_value(entries, cs.PROBE_KEY) is not None
        for name in cs.REQUIRED_CARD_FIELDS:
            if get(name) is not None:
                continue
            if name == "title" and not judged:
                continue  # waits for the deep pass, which writes it
            if name in ("source", "trust") and probe:
                continue  # synthetic; names no transport
            out.append(f"{rel}: missing `{name}`")
        if cs.is_counter_slug(stem, get("title")):
            out.append(f"{rel}: the name `{stem}` ends in a counter (the naming rule)")
        tier = get("filing_confidence")
        if get("status") == "active" and tier == "low":
            out.append(f"{rel}: `status: active` at `filing_confidence: low`")
        if contract is not None:
            source, trust = get("source"), get("trust")
            if source in contract.sources and trust is not None and trust != contract.sources[source]:
                out.append(f"{rel}: `trust: {trust}` but the contract gives `{source}` "
                           f"`{contract.sources[source]}`")
            try:
                confidence = float(get("confidence")) if get("confidence") is not None else None
            except ValueError:
                confidence = None
            if confidence is not None and tier is not None and not _filed_by_operator(entries):
                want = "high" if confidence >= contract.floor else "low"
                if tier != want:
                    out.append(f"{rel}: `filing_confidence: {tier}` at `confidence: {confidence}` "
                               f"(the floor is {contract.floor})")
            lifecycle = get("lifecycle")
            if lifecycle is not None and contract.lifecycles and lifecycle not in contract.lifecycles:
                out.append(f"{rel}: `lifecycle: {lifecycle}` is not on the contract's axis")
    else:
        if contract is not None and get("kind") in contract.memory_types:
            out.append(f"{rel}: `kind: {get('kind')}` is a memory type; a card names it in `type`")
        never = [k for k in keys if k in cs.RECORD_NEVER]
        if never:
            out.append(f"{rel}: a record carries {never}")
        renamed = [k for k in keys if k in cs.RENAMED_RECORD_FIELDS]
        if renamed:
            out.append(f"{rel}: {renamed} is named {[cs.RENAMED_RECORD_FIELDS[k] for k in renamed]} now")
        if get("kind") == cs.ENTITY_PROFILE_KIND:
            out += [f"{rel}: {f}" for f in entity_findings(rel, keys, get)]
    if "people" in keys and not people_is_a_list(entries):
        out.append(f"{rel}: `people` is not a list of names")
    return out


def entity_findings(rel: str, keys: list[str], get) -> list[str]:
    """What keeps one `kind: entity-profile` record from being an entity page."""
    out = [f"missing `{name}`" for name in cs.ENTITY_REQUIRED_FIELDS if get(name) is None]
    entity_type = get("entity_type")
    if entity_type is not None and entity_type not in cs.ENTITY_FOLDERS:
        out.append(f"`entity_type: {entity_type}` is not one of {sorted(cs.ENTITY_FOLDERS)}")
    parts = rel.split("/")
    if entity_type in cs.ENTITY_FOLDERS and "entities" in parts:
        folder = parts[parts.index("entities") + 1] if parts.index("entities") + 2 < len(parts) else ""
        if folder != cs.ENTITY_FOLDERS[entity_type]:
            out.append(f"an entity page of `entity_type: {entity_type}` belongs in "
                       f"entities/{cs.ENTITY_FOLDERS[entity_type]}/")
    if entity_type is not None and entity_type != "person":
        out += [f"carries `{name}`, which only a person's page carries"
                for name in cs.ENTITY_PERSON_ONLY if name in keys]
    return out


def people_is_a_list(entries) -> bool:
    """`people:` holds a flow list, or an empty value followed by `- name` lines."""
    raw = cs.raw_value(entries, "people")
    if raw is None:
        return True
    if raw.startswith("["):
        return raw.endswith("]")
    if raw:
        return False
    for key, group in entries:
        if key == "people":
            items = [line.strip() for line in group[1:] if line.strip()]
            return all(line.startswith("- ") or line.startswith("#") for line in items)
    return True


def notes(memory_root: Path):
    for cls in cs.SCOPE_CLASSES:
        d = memory_root / "memory" / cls
        if not d.is_dir():
            continue
        dirs = [d]
        if cls == "entities":
            # The builder's pages sit one folder down, one folder per type.
            dirs += [d / folder for folder in sorted(cs.ENTITY_FOLDERS.values())]
        for base in dirs:
            if not base.is_dir():
                continue
            for p in sorted(base.iterdir()):
                if p.name in IGNORABLE or p.is_dir() or p.suffix != ".md":
                    continue
                yield p


def idea_findings(rel: str, text: str) -> list[str]:
    """What keeps one note in `personal/ideas/` from being an idea card, per
    field; empty when it is one."""
    parsed = cs.split_note(text)
    if parsed is None:
        return [f"{rel}: no frontmatter block"]
    entries, _rest = parsed
    keys = [k for k, _ in entries if k]

    def get(key):
        value = cs.scalar(cs.raw_value(entries, key))
        return value if value not in ("",) else None

    out = [f"{rel}: {f}" for f in cs.order_findings(keys)]
    retired = [k for k in keys if k in cs.RETIRED_FIELDS]
    if retired:
        out.append(f"{rel}: retired field(s) {retired}")
    card_type = get("type")
    if card_type != ic.IDEA_TYPE:
        if card_type is not None:
            what = f"`type: {card_type}`"
        elif get("kind") is not None:
            what = f"a record (`kind: {get('kind')}`)"
        else:
            what = "no `type`"
        out.append(f"{rel}: {what}; {IDEAS_REL}/ holds only `type: {ic.IDEA_TYPE}`")
        return out
    out += [f"{rel}: missing `{name}`" for name in ic.REQUIRED_FIELDS if get(name) is None]
    status = get("status")
    # Task 204: a dismissed idea is `dropped`, and only a dismissed one. A
    # dismissed card still saying `active` predates the dismiss command; the
    # status lint lists those, and this gate does not fail on them.
    if status == ic.IDEA_DISMISSED_STATUS and get("dismissed") is None:
        out.append(f"{rel}: `status: {status}` with no `dismissed:` day; "
                   f"dismiss an idea with `idea_cards.py dismiss`, which writes both")
    elif status is not None and status not in (ic.IDEA_STATUS, ic.IDEA_DISMISSED_STATUS):
        out.append(f"{rel}: `status: {status}`; an idea card is `{ic.IDEA_STATUS}` whatever the score, "
                   f"or `{ic.IDEA_DISMISSED_STATUS}` once dismissed")
    out += [f"{rel}: carries `{name}`; an idea card has no aging axis"
            for name in ic.DROPPED_KEYS if name in keys]
    dismissed = get("dismissed")
    if dismissed is not None and not ic.DAY_RE.match(dismissed):
        out.append(f"{rel}: `dismissed: {dismissed}` is not a YYYY-MM-DD day")
    return out


def ideas_walk(memory_root: Path) -> tuple[list[str], int]:
    """Every finding over the idea cards, named from the vault root, and how many
    cards were read. `scripts/migrate/ideas_migration.py --finish` reads this
    too, so the marker and the gate agree about what "in shape" means."""
    vault = ic.vault_root(memory_root)
    cards = ic.card_paths(memory_root)
    findings: list[str] = []
    for p in cards:
        findings += idea_findings(p.relative_to(vault).as_posix(),
                                  p.read_text(encoding="utf-8", errors="replace"))
    return findings, len(cards)


def check_ideas(memory_root: Path, out=sys.stdout) -> int:
    """The idea walk: listed until the ideas move's `--finish` writes its
    marker, enforced once it has."""
    if not ic.ideas_dir(memory_root).is_dir():
        print(f"check-card-shape: no {IDEAS_REL}/ at the vault root; no idea card to check", file=out)
        return 0
    findings, count = ideas_walk(memory_root)
    if not ic.marker_path(memory_root).exists():
        print(f"check-card-shape: idea cards report only — {len(findings)} finding(s) over {count} card(s) "
              f"in {IDEAS_REL}/; enforced once memory/{ic.MARKER_NAME} exists, which "
              "scripts/migrate/ideas_migration.py --finish writes once every card reads clean", file=out)
        for f in findings:
            print(f"  pending: {f}", file=out)
        return 0
    if findings:
        print(f"check-card-shape: {len(findings)} finding(s) over {count} idea card(s) in {IDEAS_REL}/", file=out)
        for f in findings:
            print(f"  {f}", file=out)
        return 1
    print(f"check-card-shape: clean — {count} idea card(s) in {IDEAS_REL}/ have the idea card's shape", file=out)
    return 0


def check(memory_root: Path, contract: Contract | None, out=sys.stdout) -> int:
    findings: list[str] = []
    count = 0
    for p in notes(memory_root):
        count += 1
        findings += note_findings(p.relative_to(memory_root).as_posix(),
                                  p.read_text(encoding="utf-8", errors="replace"), contract)
    if contract is None:
        print("check-card-shape: the filing contract did not load; the trust, floor and lifecycle "
              "checks are skipped", file=out)
    rc = 0
    if not (memory_root / "memory" / cs.MARKER_NAME).exists():
        print(f"check-card-shape: pre-backfill — {len(findings)} finding(s) over {count} notes, which "
              "scripts/migrate/card_backfill.py brings to shape (dry run first, --apply under quiesce); "
              f"enforced once memory/{cs.MARKER_NAME} exists", file=out)
    elif findings:
        print(f"check-card-shape: {len(findings)} finding(s) over {count} notes under {memory_root}", file=out)
        for f in findings:
            print(f"  {f}", file=out)
        rc = 1
    else:
        print(f"check-card-shape: clean — {count} notes have the card's shape", file=out)
    return max(rc, check_ideas(memory_root, out))


def resolve_memory_root(arg: str | None) -> Path | None:
    if arg:
        return Path(arg)
    import vault_layout  # noqa: E402
    root = vault_layout.env_memory_root()
    if root is None:
        try:
            import harness_memory as hm  # noqa: E402
            root = hm.memory_root()
        except ImportError:
            root = None
    return Path(root) if root else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--memory-root", default=None,
                    help="memory root to check (default: $MEMORY_ROOT, else the configured one)")
    args = ap.parse_args(argv)
    root = resolve_memory_root(args.memory_root)
    if root is None or not (root / "memory").is_dir():
        print("check-card-shape: no memory root resolves; nothing to check")
        return 0
    return check(root, load_contract())


if __name__ == "__main__":
    raise SystemExit(main())
