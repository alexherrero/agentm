#!/usr/bin/env python3
"""vault_lint — read-only lint over MemoryVault entries (V4 #33).

Validates every *agent-shaped* entry against the `save.py` frontmatter schema,
resolves `[[wikilinks]]` vault-wide, checks supersede integrity, and flags
schema drift. It is **strictly read-only** — it never writes to a memory entry
or mutates the vault. It surfaces candidate fixes for operator review (A3
permeable boundary, DC-1); auto-repair is V5-5.

Agent-shaped = a file whose YAML frontmatter carries the core trio
`kind` + `status` + `created` (DC-3). The operator's intermixed free-form
personal notes (no such frontmatter) are skipped, not flagged.

Schema source of truth is `save.py` — this module imports its validators
(`_validate_kebab`, `_GROUP_SEGMENT`, …) + `FRONTMATTER_FIELD_ORDER` /
`REQUIRED_FRONTMATTER_FIELDS`, so the two can't drift (DC-2).

v1 covered `save.py`-shaped entries + vault-wide wikilink resolution, and
skipped the idea-incubator `_summary.md` + `Ideas.md` bespoke shapes (DC-4).
The separate pass that later linted those two (`incubator_lint.py`, agentm
#278) retired in agentm-vault part 13: `Ideas.md` is generated over the idea
cards in `personal/ideas/` now, and its shape is the generator's to hold, with
its own tests. The `_EXCLUDE_DIRS` walk filter still excludes
`_idea-incubator` here, because the exclusion means "not a save.py-shaped entry
tree" — which stays true.

Stdlib-only. Cross-platform.

CLI:
    python3 vault_lint.py [--vault PATH] [--format json|text] [--scope SCOPE]
    # SCOPE ∈ {all, always-load, projects, memory}; default all.

(The `audit` report mode lands in V4 #33 task 2.)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import save  # noqa: E402  (schema source of truth — same skill dir)
import card_shape  # noqa: E402  (card field orders — same skill dir)
import arc_registry  # noqa: E402  (2026-07-18 arc-as-metadata convention)
import kind_registry  # noqa: E402  (the vocabulary registry, read from the storage rules)
import storage_rules  # noqa: E402  (the filing contract, asked of the daemon)
import note_links  # noqa: E402  (the link-valued keys' one parser, task 193 LD-5)
import report_history  # noqa: E402  (the report's history beside its one page, task 201)
from kind_registry import is_known  # noqa: E402  (auto-organization part 3 task 7 — kind-taxonomy check)

# Directories that are NOT memory-entry trees — skipped during the walk.
# `_idea-incubator` carries a bespoke shape — it stays excluded HERE because
# these checks are save.py-schema checks and that tree is not save.py-shaped
# (its own lint retired with the hand-kept Ideas.md, agentm-vault part 13); `_meta`
# holds machine files (repos.json, cursors); `tasks` holds a project's plan
# state (plan.md/progress.md/tracker.md — not entries); `_inbox`/`_dream-staging` are
# transient staging areas. `_archive` (any depth) holds retired entries —
# recall.py and frontmatter_validator.py already skip it; L7 closes the gap
# where vault_lint.py was the one walker still descending into it.
# `_opinions` holds the accumulate loop's supplement lanes + served
# supplements — a bespoke `opinion-supplement` shape (timestamp `created:`,
# no `updated`/`tags`/`group`) that would flood the lint, and a served
# supplement is text the agent reads as its own standards, so no lint stage
# may touch it (same rationale as dream.py's own exclusion, accumulate
# locked call 6). dream.py and frontmatter_validator.py keep deliberate
# standalone copies of this set (same-dir convention — see moc_generator.py's
# precedent note); test_vault_lint.py's parity tests pin all three together.
_EXCLUDE_DIRS = frozenset(
    # NOTE: matched per path SEGMENT, so this holds the last component of the
    # scratch space ("scratch"), not its "desk/scratch" spelling — a
    # two-segment entry here silently matches nothing.
    {"_idea-incubator", "_meta", "_inbox", "scratch", "_archive",
     "_opinions", "_crystallize-staging",
     # A project's session-owned plan, progress and tracker, in
     # `tasks/<slug>/` (agentm-vault plans 09 and 15).
     "tasks"}
)

# Core frontmatter trio that marks a file as an agent-shaped entry (DC-3).
_CORE_TRIO = ("kind", "status", "created")

# Sanctioned anchor-file slugs (leading-underscore by convention) — project /
# domain index files + idea-incubator summaries. Exempt from the kebab-slug
# check; they're anchors, not regular save.py-created entries.
_ANCHOR_SLUGS = frozenset({"_index", "_summary"})

# A day, or an ISO timestamp on that day (the capture door writes the instant).
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$")
_WIKILINK_RE = re.compile(r"\[\[([^\]]+)\]\]")
# `aliases: [a, b]` — the only form present in the live vault (56 files use
# it; the YAML block-list form appears in none). Read straight off the raw
# text so the index doesn't depend on a note being agent-shaped.
_ALIASES_RE = re.compile(r"^aliases:\s*\[([^\]]*)\]\s*$", re.M)

# --scope → directory subset under the vault root.
_SCOPE_DIRS = {
    "all": ["memory", "desk/projects"],
    # Resolved at walk time (vault_layout.always_load_dirs): standards/ at
    # the vault root, then the retired pen while it exists.
    "always-load": [],
    "projects": ["desk/projects"],
    "memory": ["memory"],
}


# -----------------------------------------------------------------------------
# Data shapes
# -----------------------------------------------------------------------------

@dataclass
class Finding:
    check_id: str
    severity: str  # "error" | "warn" | "info"
    entry_path: str  # relative to vault root (POSIX)
    message: str
    suggestion: str

    def to_dict(self) -> dict:
        return {
            "check_id": self.check_id,
            "severity": self.severity,
            "entry_path": self.entry_path,
            "message": self.message,
            "suggestion": self.suggestion,
        }


@dataclass
class Entry:
    """A parsed agent-shaped entry."""
    path: Path
    rel: str            # POSIX path relative to vault root
    frontmatter: dict   # ordered: key -> raw string value
    fm_keys: list       # keys in file order
    body: str


@dataclass
class VaultModel:
    """The corpus the checks run against."""
    vault: Path
    entries: list = field(default_factory=list)      # list[Entry] — IN the lint scope
    skipped: int = 0                                  # non-entry files skipped (in scope)
    slugs: set = field(default_factory=set)           # linted-entry slugs
    by_slug: dict = field(default_factory=dict)       # slug -> Entry
    # Link-target index is VAULT-WIDE (every .md, incl. excluded-from-lint dirs
    # like _idea-incubator) — a wikilink to a real file must resolve even when
    # that file isn't itself linted. Excluding a dir from schema-linting ≠
    # excluding it as a valid link target.
    link_stems: set = field(default_factory=set)      # filename stems, vault-wide
    link_paths: set = field(default_factory=set)      # rel posix paths (no .md), vault-wide
    # Obsidian resolves `[[x]]` against a note's `aliases:` frontmatter as well
    # as its filename, so an alias-blind resolver reports real links as broken.
    # It did: 55 of this check's 72 findings on the live vault were targets
    # that resolve purely by alias (`[[docs-prose-style]]` ->
    # projects/_global/wiki-style/2026-07-05-docs-prose-style.md, and so on).
    link_aliases: set = field(default_factory=set)     # alias strings, vault-wide


# -----------------------------------------------------------------------------
# Minimal frontmatter parser (stdlib — no PyYAML per ADR 0001)
# -----------------------------------------------------------------------------

def parse_frontmatter(text: str) -> tuple[Optional[dict], list, str]:
    """Return (frontmatter dict | None, key-order list, body).

    Frontmatter is the leading `---\\n … \\n---` block. Returns (None, [], text)
    when absent. Values are kept as raw trimmed strings (the checks interpret
    them). Tags `[a, b]` and booleans stay as their raw string form.
    """
    if not text.startswith("---"):
        return None, [], text
    # Find the closing fence on its own line.
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, [], text
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return None, [], text
    fm: dict = {}
    order: list = []
    for raw in lines[1:end]:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if ":" not in raw:
            continue
        key, _, value = raw.partition(":")
        key = key.strip()
        if not key:
            continue
        fm[key] = value.strip()
        order.append(key)
    body = "\n".join(lines[end + 1:])
    return fm, order, body


# -----------------------------------------------------------------------------
# Corpus build
# -----------------------------------------------------------------------------

# Filing-v2 2b: the vault-root `projects/` generation is a SIBLING of the memory
# root; whenever a scope names the project space, the root sibling joins the
# walk (union across the merge window). Root-space entries are keyed relative
# to the vault root.
_ROOT_PROJECTS_DIRNAME = "projects"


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


def _scope_roots(vault: Path, roots, scope: str = "") -> list:
    out = [vault / r for r in roots]
    if scope == "always-load":
        import vault_layout  # noqa: E402 — same-dir convention

        out.extend(vault_layout.always_load_dirs(vault))
    if "desk/projects" in roots:
        root_space = _root_projects_dir(vault)
        if root_space is not None and root_space not in out:
            out.append(root_space)
    return [r for r in out if _is_dir_exact(r)]


def _vault_rel(path: Path, vault: Path) -> str:
    try:
        return path.relative_to(vault).as_posix()
    except ValueError:
        return path.relative_to(vault.parent).as_posix()


def _iter_md_files(vault: Path, scope: str):
    roots = _SCOPE_DIRS.get(scope, _SCOPE_DIRS["all"])
    for root in _scope_roots(vault, roots, scope):
        for dirpath, dirnames, filenames in os.walk(root):
            # Prune excluded dirs in-place so os.walk doesn't descend.
            dirnames[:] = [d for d in dirnames if d not in _EXCLUDE_DIRS]
            for fn in filenames:
                if fn.endswith(".md"):
                    yield Path(dirpath) / fn


def _obsidian_root(vault: Path) -> Path:
    """Return the enclosing Obsidian vault root (the dir containing `.obsidian/`),
    walking up from `vault` (bounded). Obsidian resolves wikilinks against the
    WHOLE vault, so an AgentMemory entry can link to a note outside AgentMemory
    (e.g. `Ideas.md` at the Obsidian root). Falls back to `vault` if no
    `.obsidian/` is found within 4 levels."""
    cur = vault.resolve()
    for _ in range(5):
        if (cur / ".obsidian").is_dir():
            return cur
        if cur.parent == cur:
            break
        cur = cur.parent
    return vault


def _walled_areas() -> list:
    """The contract's `recall_exempt_areas`, read once per walk.

    Once, never per file: the contract lives in Go and Python reaches it by
    spawning `agentmd rules --json`, so a per-file read is a subprocess per
    file. Falls back closed to the shipped list when the contract cannot be
    read at all.
    """
    try:
        return list(storage_rules.rules().recall_exempt_areas())
    except Exception:
        return list(storage_rules._FALLBACK_RECALL_EXEMPT_AREAS)


def _index_link_targets(vault: Path, model: VaultModel) -> None:
    """Index EVERY .md file in the enclosing Obsidian vault as a valid wikilink
    target (stem + relative path). Obsidian-root-wide — schema-linting stays
    AgentMemory-only, but link RESOLUTION must see the whole Obsidian vault so
    cross-vault references (e.g. `[[Ideas]]`) don't false-positive.

    A file the contract walls from recall is named but never opened. The name is
    what link resolution needs and it is already in the directory entry, so a
    `[[Recovery Codes]]` written elsewhere still resolves rather than linting as
    broken, while nothing inside the file is read. The cost is that a walled
    note's `aliases:` are not link targets, since finding them means reading it;
    a link by alias into that folder lints as unresolved, which is the cheaper of
    the two wrong answers.
    """
    root = _obsidian_root(vault)
    walled = _walled_areas()

    def _is_walled(p: Path) -> bool:
        try:
            return storage_rules.in_area(p.relative_to(root).as_posix(), walled)
        except ValueError:
            return False

    for dirpath, dirnames, filenames in os.walk(root):
        # Skip Obsidian's config dir; not a note source.
        dirnames[:] = [d for d in dirnames if d != ".obsidian"]
        for fn in filenames:
            p = Path(dirpath) / fn
            if not fn.endswith(".md"):
                # A picture or a PDF is linked by its whole name, extension
                # included (`![[floor-plan.png]]`).
                model.link_stems.add(fn)
                continue
            model.link_stems.add(p.stem)
            try:
                model.link_paths.add(p.relative_to(root).with_suffix("").as_posix())
            except ValueError:
                pass
            if _is_walled(p):
                continue
            # Index `aliases:` too — Obsidian treats them as link targets.
            # Only the frontmatter block can carry them, so read just the head
            # of the file rather than the whole note.
            try:
                head = p.read_text(encoding="utf-8", errors="replace")[:4096]
            except OSError:
                continue
            if not head.startswith("---"):
                continue
            m = _ALIASES_RE.search(head)
            if not m:
                continue
            for alias in m.group(1).split(","):
                alias = alias.strip().strip("\"'")
                if alias:
                    model.link_aliases.add(alias)


def build_model(vault: Path, scope: str = "all") -> VaultModel:
    """Walk the vault, parse agent-shaped entries, index slugs + link targets.
    Read-only."""
    vault = Path(vault)
    model = VaultModel(vault=vault)
    _index_link_targets(vault, model)
    for path in _iter_md_files(vault, scope):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        fm, order, body = parse_frontmatter(text)
        # Filing-v2 part 3: the accumulate loop's supplements live under
        # `memory/crystallized/` now (lanes as subdirectories, served files
        # beside the memories) — the bespoke shape `_opinions`'s exclusion kept
        # out of the lint is told by its kind rather than its directory.
        if fm and str(fm.get("kind", "")).strip() == "opinion-supplement":
            model.skipped += 1
            continue
        # Agent-entry gate (DC-3): require the core trio.
        if not fm or not all(k in fm for k in _CORE_TRIO):
            model.skipped += 1
            continue
        rel = _vault_rel(path, vault)
        entry = Entry(path=path, rel=rel, frontmatter=fm, fm_keys=order, body=body)
        model.entries.append(entry)
        slug = fm.get("slug", "").strip() or path.stem
        model.slugs.add(slug)
        model.slugs.add(path.stem)  # also resolve by filename stem
        # Index by_slug by BOTH slug and stem — must match `slugs`'s key-space so
        # check_supersede's "still active" lookup resolves a stem reference too.
        model.by_slug.setdefault(slug, entry)
        model.by_slug.setdefault(path.stem, entry)
    # The idea cards (agentm-vault part 13) are the operator's, in `personal/`,
    # and are not linted as entries. But a duplicate idea left superseded in
    # `memory/semantic/` names its survivor there, so their names resolve as a
    # successor would — added to `slugs` only, never to `by_slug`, which is the
    # set of entries this lint actually holds.
    ideas = _obsidian_root(vault) / "personal" / "ideas"
    if _is_dir_exact(ideas):
        for card in ideas.glob("*.md"):
            if not card.name.startswith("."):
                model.slugs.add(card.stem)
    return model


# -----------------------------------------------------------------------------
# Checks — each (entry, model) -> list[Finding]
# -----------------------------------------------------------------------------

def check_required_fields(entry: Entry, model: VaultModel) -> list:
    out = []
    for fname in save.REQUIRED_FRONTMATTER_FIELDS:
        if fname not in entry.frontmatter:
            out.append(Finding(
                "required-field", "error", entry.rel,
                f"missing required frontmatter field `{fname}`",
                f"add `{fname}: <value>` to the frontmatter (locked order: "
                f"{', '.join(save.FRONTMATTER_FIELD_ORDER)})",
            ))
    return out


def check_kebab_case(entry: Entry, model: VaultModel) -> list:
    out = []
    fm = entry.frontmatter
    for fname in ("kind", "slug"):
        val = fm.get(fname, "")
        if fname == "slug" and val in _ANCHOR_SLUGS:
            continue  # sanctioned anchor-file name (_index / _summary)
        if val and not save._KEBAB_SEGMENT.match(val):
            out.append(Finding(
                "kebab-case", "error", entry.rel,
                f"`{fname}: {val}` is not kebab-case (^[a-z0-9-]+$)",
                f"rename `{fname}` to kebab-case",
            ))
    grp = fm.get("group", "")
    if grp and not save._GROUP_SEGMENT.match(grp):
        out.append(Finding(
            "kebab-case", "error", entry.rel,
            f"`group: {grp}` is not a valid group path (^[a-z0-9-]+(/[a-z0-9-]+)*$)",
            "use one or more kebab-case segments joined by /",
        ))
    # tags: `[a, b, c]` → each kebab.
    tags_raw = fm.get("tags", "")
    for t in _parse_tags(tags_raw):
        if not save._KEBAB_SEGMENT.match(t):
            out.append(Finding(
                "kebab-case", "error", entry.rel,
                f"tag `{t}` is not kebab-case",
                f"rename tag `{t}` to kebab-case",
            ))
    return out


def check_field_order(entry: Entry, model: VaultModel) -> list:
    # The present known fields must appear in the locked relative order.
    known = [k for k in entry.fm_keys if k in save.FRONTMATTER_FIELD_ORDER]
    expected = [k for k in save.FRONTMATTER_FIELD_ORDER if k in known]
    if known != expected:
        return [Finding(
            "field-order", "warn", entry.rel,
            f"frontmatter fields out of locked order: {known} (expected {expected})",
            "reorder frontmatter to the locked order: "
            + ", ".join(save.FRONTMATTER_FIELD_ORDER),
        )]
    return []


def check_slug_filename(entry: Entry, model: VaultModel) -> list:
    slug = entry.frontmatter.get("slug", "").strip()
    if slug and slug != entry.path.stem:
        return [Finding(
            "slug-filename", "warn", entry.rel,
            f"`slug: {slug}` doesn't match filename stem `{entry.path.stem}`",
            f"rename the file to `{slug}.md` or fix the `slug` field",
        )]
    return []


def check_dates(entry: Entry, model: VaultModel) -> list:
    out = []
    fm = entry.frontmatter
    created = fm.get("created", "").strip()
    updated = fm.get("updated", "").strip()
    for fname, val in (("created", created), ("updated", updated)):
        if val and not _DATE_RE.match(val):
            out.append(Finding(
                "date-format", "error", entry.rel,
                f"`{fname}: {val}` is not a YYYY-MM-DD date or an ISO timestamp",
                f"set `{fname}` to a YYYY-MM-DD date",
            ))
    # Compared by day: `created` carries the capture instant where a writer knew
    # it (`captured` folded into it with the card backfill, agentm-vault plan 06).
    if _DATE_RE.match(created) and _DATE_RE.match(updated) and updated[:10] < created[:10]:
        out.append(Finding(
            "date-format", "warn", entry.rel,
            f"`updated` ({updated}) is before `created` ({created})",
            "fix `updated` to be on or after `created`",
        ))
    return out


def check_placeholder_values(entry: Entry, model: VaultModel) -> list:
    # An unfilled template option-list left in frontmatter, e.g.
    # `status: active | resolved | superseded`.
    out = []
    for k, v in entry.frontmatter.items():
        if " | " in v:
            out.append(Finding(
                "placeholder-value", "warn", entry.rel,
                f"`{k}: {v}` looks like an unfilled template option-list (`a | b | c`)",
                f"replace `{k}` with the single chosen value",
            ))
    return out


_TRACE_SCHEMA_KEYS = ("day", "session", "touched", "summarized")
# What agentm's own writers stamp on the pages they generate (the maps, the
# rollups, the night's log), and the marking a project's trackers carry over
# from its `project.yaml`. Flagging these told the reader to undo agentm's own
# work, and buried the findings that needed a person.
_GENERATED_SCHEMA_KEYS = ("generated_by", "members", "type_of_members", "sensitivity")
_KNOWN_SCHEMA_KEYS = (
    frozenset(save.FRONTMATTER_FIELD_ORDER)
    | frozenset(card_shape.READ_ORDER)
    | frozenset(card_shape.MACHINE_ORDER)
    | frozenset(_TRACE_SCHEMA_KEYS)
    | frozenset(_GENERATED_SCHEMA_KEYS)
)
# A field agentm once wrote on every note and has since retired. On a memory
# card it is drift, and the card-shape gate refuses it. On a project's document
# nothing reads it and nothing rewrites the document, so it is history.
_RETIRED_IN_PROJECTS = frozenset({"always_load"})


def check_schema_drift(entry: Entry, model: VaultModel) -> list:
    out = []
    in_projects = "projects" in Path(entry.rel).parts
    for k in entry.fm_keys:
        if in_projects and k in _RETIRED_IN_PROJECTS:
            continue
        if k not in _KNOWN_SCHEMA_KEYS:
            out.append(Finding(
                "schema-drift", "warn", entry.rel,
                f"unknown frontmatter key `{k}` (not in the locked schema)",
                f"remove `{k}` or confirm it's an intentional schema addition",
            ))
    return out


def _wikilink_resolves(target: str, model: VaultModel) -> bool:
    """Obsidian-faithful resolution: a path-style `[[dir/name]]` resolves by
    exact relative path; a bare `[[name]]` resolves by filename stem anywhere
    in the vault. Strips an optional `.md` and a leading `#`/`^` anchor."""
    t = target.split("#", 1)[0].split("^", 1)[0].strip()
    t = t.replace("\\", "").strip().strip("/")  # drop markdown-escaped brackets (\]])
    if t.endswith(".md"):
        t = t[:-3]
    if not t:
        return True  # pure anchor link ([[#heading]]) — not a file ref
    if "/" in t:
        if t in model.link_paths or t.rsplit("/", 1)[-1] in model.link_stems:
            return True
        return t.rsplit("/", 1)[-1] in model.link_aliases
    return t in model.link_stems or t in model.link_aliases


_FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})")
_CODE_SPAN_RE = re.compile(r"(`+)(?:(?!\1).)+?\1")


def _outside_code(body: str) -> str:
    """The body with fenced blocks and inline code spans blanked out.

    Obsidian draws no link inside code, and that is where a page writes a link
    as an example: a design showing `[[wikilink]]` syntax, a template's
    `related: [[...]]` line in a fence. Counting those as broken links filled
    the report with errors no edit could fix short of deleting the example.
    """
    out, fence = [], None
    for line in body.split("\n"):
        m = _FENCE_RE.match(line)
        if fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            out.append("")
            continue
        if m:
            fence = m.group(1)
            out.append("")
            continue
        out.append(_CODE_SPAN_RE.sub("", line))
    return "\n".join(out)


def check_wikilinks(entry: Entry, model: VaultModel) -> list:
    out = []
    for m in _WIKILINK_RE.finditer(_outside_code(entry.body)):
        target = m.group(1).split("|", 1)[0].strip()  # strip [[target|alias]]
        if not target:
            continue
        if not _wikilink_resolves(target, model):
            out.append(Finding(
                "wikilink-resolution", "error", entry.rel,
                f"wikilink `[[{target}]]` doesn't resolve to any file in the vault",
                f"fix the target, create the `{target}` note, or remove the link",
            ))
    return out


def _is_source_reference(value: str) -> bool:
    """The sources layer's successor is a source version, not a note:
    `<source id> at <version>` (PLAN-superseded-vocabulary keeps that one)."""
    return " at " in value


def check_superseded_by(entry: Entry, model: VaultModel) -> list:
    """`superseded_by:` names the successor — a note (path or slug) or a
    source version. A note it names must exist; a superseded memory that
    names nothing is `check_dangling_supersession_status`'s."""
    by = entry.frontmatter.get("superseded_by", "").strip().strip("'\"")
    if not by or _is_source_reference(by):
        return []
    target_slug = _supersede_target_slug(by)
    if not target_slug:
        return []
    if target_slug not in model.slugs:
        return [Finding(
            "supersede-integrity", "error", entry.rel,
            f"`superseded_by: {by}` doesn't resolve to any entry",
            "fix the successor reference or remove it",
        )]
    return []


def check_supersede(entry: Entry, model: VaultModel) -> list:
    out = []
    sup = entry.frontmatter.get("supersedes", "").strip()
    if not sup:
        return out
    # `supersedes` may be a path, a slug or a wikilink; resolve by stem/slug.
    target_slug = _supersede_target_slug(sup)
    if not target_slug:
        return out
    if target_slug not in model.slugs:
        out.append(Finding(
            "supersede-integrity", "error", entry.rel,
            f"`supersedes: {sup}` doesn't resolve to any entry",
            "fix the supersedes reference or remove it",
        ))
        return out
    target = model.by_slug.get(target_slug)
    if target is not None:
        tstatus = target.frontmatter.get("status", "").strip()
        tlifecycle = target.frontmatter.get("lifecycle", "").strip().strip("'\"").lower()
        # The contract's shape leaves `status` alone and moves the note on the
        # lifecycle axis, so a target that is `lifecycle: superseded` is not
        # "still active" whatever its status says.
        if tstatus == "active" and tlifecycle != "superseded":
            out.append(Finding(
                "supersede-integrity", "warn", entry.rel,
                f"supersedes `{target_slug}` but that entry is still active on the lifecycle axis",
                f"set `{target_slug}`'s `lifecycle: superseded` and name the successor in its `superseded_by:`",
            ))
    return out


def _supersede_target_slug(sup: str) -> str:
    """The slug a supersede value names, in every form it is written in (task
    193 LD-5): a path's file name, a bare slug, or a wikilink's target, alone
    or first in a list. "" when it names no note."""
    named = note_links.first(sup)
    return named.stem if named is not None else ""


def check_supersede_cycle(entry: Entry, model: VaultModel) -> list:
    """A `supersedes` chain that loops back on itself — A supersedes B
    supersedes ... supersedes A — is a genuine contradiction: nothing can
    both supersede and be superseded by its own lineage (auto-organization
    part 3, task 7). Surfaced only, never auto-resolved — breaking a cycle
    is an editorial call about which entry is actually the head."""
    sup = entry.frontmatter.get("supersedes", "").strip()
    if not sup:
        return []
    start_slug = entry.frontmatter.get("slug", "").strip() or entry.path.stem
    visited = {start_slug}
    cur = _supersede_target_slug(sup)
    for _ in range(len(model.entries) + 1):  # bounded — never an infinite loop
        if cur == start_slug:
            return [Finding(
                "supersede-cycle", "error", entry.rel,
                f"`supersedes` chain starting here loops back to itself via `{cur}`",
                "break the cycle — one entry in the chain has the wrong `supersedes` target",
            )]
        if cur in visited:
            return []  # loops into a DIFFERENT cycle, not one this entry is part of
        visited.add(cur)
        target = model.by_slug.get(cur)
        if target is None:
            return []  # unresolved — check_supersede already flags this
        nxt = target.frontmatter.get("supersedes", "").strip()
        if not nxt:
            return []  # chain ends cleanly
        cur = _supersede_target_slug(nxt)
    return []


def check_supersede_fork(entry: Entry, model: VaultModel) -> list:
    """Two or more DIFFERENT entries both claim `supersedes:` the same
    target — which one is the real successor is an editorial call, not
    something this check resolves. Reports once per forking entry (not
    once per fork), matching every other check's per-entry contract."""
    sup = entry.frontmatter.get("supersedes", "").strip()
    if not sup:
        return []
    target_slug = _supersede_target_slug(sup)
    claimants = [
        e for e in model.entries
        if e.frontmatter.get("supersedes", "").strip()
        and _supersede_target_slug(e.frontmatter.get("supersedes", "").strip()) == target_slug
    ]
    if len(claimants) < 2:
        return []
    others = sorted(c.rel for c in claimants if c.rel != entry.rel)
    return [Finding(
        "supersede-fork", "warn", entry.rel,
        f"also claimed as superseded by {', '.join(others)} — multiple entries supersede `{target_slug}`",
        "keep exactly one successor and reconcile the others (merge, retarget, or remove the extra `supersedes`)",
    )]


def check_dangling_supersession_status(entry: Entry, model: VaultModel) -> list:
    """A superseded memory — `lifecycle: superseded`, or the pre-contract
    `status: superseded` — with no lineage: no `superseded_by:` of its own
    and no entry's `supersedes:` pointing here. The note claims to have been
    replaced but nothing says by what. Surfaced only; deciding the real
    lineage (or reverting the state) is an editorial call, never
    auto-resolved."""
    superseded = (entry.frontmatter.get("status", "").strip() == "superseded"
                  or entry.frontmatter.get("lifecycle", "").strip().strip("'\"").lower() == "superseded")
    if not superseded:
        return []
    if entry.frontmatter.get("superseded_by", "").strip():
        return []  # the note names its successor: that is the lineage
    slug = entry.frontmatter.get("slug", "").strip() or entry.path.stem
    stem = entry.path.stem
    for other in model.entries:
        if other.rel == entry.rel:
            continue
        sup = other.frontmatter.get("supersedes", "").strip()
        if sup and _supersede_target_slug(sup) in (slug, stem):
            return []  # some entry's lineage explains this one's superseded status
    return [Finding(
        "dangling-supersession", "warn", entry.rel,
        "superseded, but it names no successor and no entry's `supersedes:` points here",
        "add `superseded_by: <successor>` on this note (and `supersedes:` on the successor), "
        "or revert the state if nothing replaced it",
    )]


def check_kind_taxonomy(entry: Entry, model: VaultModel) -> list:
    """The note's vocabulary value is one the storage rules recognize.

    Reuses `kind_registry` directly rather than reimplementing the lookup —
    narrowly scoped to the taxonomy question, not a duplicate of
    `check_kebab_case`'s format check or `check_required_fields`'s presence
    check.

    Three outcomes, not two. A **retired** value is one the collapse has a
    replacement for and has not reached yet: that is a running migration, so it
    reports at `info` and names the replacement. An **unrecognized** value is one
    no register carries and no deprecation maps — that is the genuine "nobody
    knows what this is" case, and it stays a `warn`. Collapsing the two would
    have made every mid-migration note look like a taxonomy failure.
    """
    value = entry.frontmatter.get("type", "").strip() or entry.frontmatter.get("kind", "").strip()
    if not value:
        return []
    if is_known(value):
        return []
    if kind_registry.is_retired(value):
        return [Finding(
            "kind-taxonomy", "info", entry.rel,
            f"`{value}` is retired — the collapse replaces it with "
            f"`{kind_registry.replacement_for(value)}`",
            "the type-collapse migration rewrites this; nothing to do by hand",
        )]
    return [Finding(
        "kind-taxonomy", "warn", entry.rel,
        f"`{value}` is in neither register in the storage rules",
        "use a registered value, or add it to `standards/storage-rules.md` — a "
        "memory type if it asserts something, a record kind if it records something",
    )]


def check_arc_registry(entry: Entry, model: VaultModel) -> list:
    # arc: is optional (most entries carry none) — only checked when present.
    arc = entry.frontmatter.get("arc", "").strip()
    if not arc:
        return []
    if not arc_registry.is_kebab(arc):
        return [Finding(
            "arc-registry", "error", entry.rel,
            f"`arc: {arc}` is not kebab-case (^[a-z0-9-]+$)",
            "rename `arc` to kebab-case",
        )]
    if not arc_registry.is_known(arc):
        return [Finding(
            "arc-registry", "error", entry.rel,
            f"`arc: {arc}` is not a recognized arc slug",
            f"add `{arc}` to arc_registry.py's KNOWN_ARCS, or fix the typo "
            "against an existing arc slug",
        )]
    return []


CHECKS = (
    check_required_fields,
    check_kebab_case,
    check_field_order,
    check_slug_filename,
    check_dates,
    check_placeholder_values,
    check_schema_drift,
    check_wikilinks,
    check_supersede,
    check_superseded_by,
    check_supersede_cycle,
    check_supersede_fork,
    check_dangling_supersession_status,
    check_kind_taxonomy,
    check_arc_registry,
)


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------

def _parse_tags(raw: str) -> list:
    raw = raw.strip()
    if not raw or raw == "[]":
        return []
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    return [t.strip() for t in raw.split(",") if t.strip()]


def lint_model(model: VaultModel) -> list:
    """Run every check over every entry. Returns a flat list[Finding].

    The taxonomy check reads the filing contract, and when that is unavailable —
    an unparseable rules file, a daemon that is not installed — there is no
    vocabulary to check anything against. Reporting the rest of the findings and
    quietly dropping that one would be the worst outcome: a lint that says
    "clean" while the check most likely to catch a taxonomy problem never ran. So
    the whole pass reports the contract failure as an error and stops.
    """
    try:
        storage_rules.rules()
    except storage_rules.StorageRulesError as exc:
        return [Finding(
            "storage-rules", "error", "<vault>",
            f"the filing contract is unavailable, so the taxonomy cannot be "
            f"checked: {exc}",
            "fix `standards/storage-rules.md`, or make the daemon reachable — "
            "lint reports nothing else until the vocabulary resolves",
        )]

    findings = []
    for entry in model.entries:
        for chk in CHECKS:
            findings.extend(chk(entry, model))
    return findings


def _vault_root_of(vault: Path) -> Path:
    """The vault root a memory root sits in: its parent when Obsidian's
    folder is there, itself in a flat layout."""
    vault = Path(vault)
    if (vault.parent / ".obsidian").is_dir() and not (vault / ".obsidian").is_dir():
        return vault.parent
    return vault


def status_word_findings(vault: Path, statuses=None) -> list:
    """Task 204: every note under the vault root whose `status` is off the
    contract's list (a warning, with the nearest word) or contradicts its own
    state (an error: archived, merged, superseded or dismissed and still
    `active`). Vault-wide, because a status word is not a memory-only field.
    Paths are vault-root relative. `statuses` defaults to the contract's list,
    asked of the daemon; a daemon that predates the list checks only the
    contradictions."""
    import status_words  # noqa: E402  (same skill dir)
    root = _vault_root_of(vault)
    out = []
    for rel, f in status_words.vault_findings(root, statuses):
        out.append(Finding("status-word", f.severity, rel, f.message, f.suggestion))
    return out


def lint_vault(vault: Path, scope: str = "all") -> tuple[VaultModel, list]:
    model = build_model(vault, scope)
    findings = lint_model(model)
    if scope == "all":
        findings += status_word_findings(vault)
    return model, findings


# -----------------------------------------------------------------------------
# Audit report (task 2) — group findings into a skimmable operator-review doc
# -----------------------------------------------------------------------------

_SEV_ORDER = ("error", "warn", "info")


def _counts(findings: list) -> tuple[int, int, int]:
    return (
        sum(1 for f in findings if f.severity == "error"),
        sum(1 for f in findings if f.severity == "warn"),
        sum(1 for f in findings if f.severity == "info"),
    )


def build_report(model: VaultModel, findings: list, *, today: str) -> str:
    """Render an operator-review markdown audit report. Findings are grouped by
    severity → check → identical-message, so high-count patterns (e.g. an
    unknown `domain` key across 30 entries) collapse to one line + an entry
    list rather than 30 repeated lines. Suggestions are advisory — nothing is
    applied."""
    errs, warns, infos = _counts(findings)
    out = [
        f"# MemoryVault lint audit — {today}",
        "",
        f"**Summary:** {errs} error · {warns} warn · {infos} info across "
        f"{len(model.entries)} entries ({model.skipped} non-entry file(s) skipped).",
        "",
        "> Read-only audit. Each finding has a suggested fix — apply at your "
        "discretion; nothing here was changed automatically.",
        "",
    ]
    if not findings:
        out.append("Clean — no findings. 🎉")
        return "\n".join(out) + "\n"

    sev_label = {"error": "Errors", "warn": "Warnings", "info": "Info"}
    for sev in _SEV_ORDER:
        sev_findings = [f for f in findings if f.severity == sev]
        if not sev_findings:
            continue
        out.append(f"## {sev_label[sev]} ({len(sev_findings)})")
        out.append("")
        # Group by check_id (stable order of first appearance).
        checks: dict = {}
        for f in sev_findings:
            checks.setdefault(f.check_id, []).append(f)
        for check_id, items in checks.items():
            out.append(f"### `{check_id}` ({len(items)})")
            # Sub-group by identical message → collapse repeats.
            by_msg: dict = {}
            for f in items:
                by_msg.setdefault(f.message, []).append(f)
            for msg, group in by_msg.items():
                if len(group) == 1:
                    g = group[0]
                    out.append(f"- `{g.entry_path}` — {g.message}")
                    out.append(f"  → {g.suggestion}")
                else:
                    out.append(f"- **{len(group)}×** {msg}")
                    out.append(f"  → {group[0].suggestion}")
                    paths = [g.entry_path for g in group]
                    shown = ", ".join(f"`{p}`" for p in paths[:8])
                    more = f" (+{len(paths) - 8} more)" if len(paths) > 8 else ""
                    out.append(f"  Entries: {shown}{more}")
            out.append("")
    return "\n".join(out) + "\n"


REPORT_NAME = "latest_vault_lint.md"
HISTORY_REPORT = "vault-lint"


def default_report_path(vault: Path, today: str = "") -> Path:
    # An operator-review report is a diagnostics record, not machine state —
    # it lives where the human reads health surfaces (filing-v2 part 2a).
    # One page, rewritten each run (task 201): it was a new 200 KB note a
    # week, each indexed. `today` is accepted and no longer part of the name.
    return vault / "diagnostics" / "lint" / REPORT_NAME


def report_page(report: str, *, today: str) -> str:
    """The audit report as the vault keeps it: the report under a header that
    says what the page is and which run it shows."""
    return ("---\n"
            "title: Vault lint\n"
            "kind: report\n"
            f"date: {today}\n"
            "generated_by: vault_lint.py\n"
            "---\n\n" + report)


_SUMMARY_RE = re.compile(
    r"\*\*Summary:\*\* (\d+) error · (\d+) warn · (\d+) info across (\d+) entries "
    r"\((\d+) non-entry")
_CHECK_HEAD_RE = re.compile(r"^### `([^`]+)` \((\d+)\)\s*$")
_SEV_HEAD_RE = re.compile(r"^## (Errors|Warnings|Info) \(\d+\)\s*$")
_SEV_OF_HEAD = {"Errors": "error", "Warnings": "warn", "Info": "info"}


def backfill_history(lint_dir: Path) -> tuple:
    """Copy the counts of the dated lint reports on disk into the history.
    Returns (rows added, reports read). The reports are read and never
    changed; a day the history already has is left as it is."""
    lint_dir = Path(lint_dir)
    have = {r["date"] for r in report_history.read_rows(lint_dir, HISTORY_REPORT)}
    added = read = 0
    for note in sorted(lint_dir.glob("vault-lint-????-??-??.md")):
        try:
            text = note.read_text(encoding="utf-8")
        except OSError:
            continue
        read += 1
        day = note.stem[len("vault-lint-"):]
        if day in have:
            continue
        fields: dict = {"at": f"{day}T00:00:00Z", "backfilled_from": note.name}
        m = _SUMMARY_RE.search(text)
        if m:
            errs, warns, infos, entries, skipped = (int(g) for g in m.groups())
            fields.update(errors=errs, warnings=warns, info=infos, entries=entries, skipped=skipped)
        by_check: dict = {}
        sev = ""
        for line in text.splitlines():
            head = _SEV_HEAD_RE.match(line)
            if head:
                sev = _SEV_OF_HEAD[head.group(1)]
                continue
            check = _CHECK_HEAD_RE.match(line)
            if check and sev:
                by_check.setdefault(check.group(1), {})[sev] = int(check.group(2))
        fields["by_check"] = by_check
        report_history.record(lint_dir, HISTORY_REPORT, day, fields, keep_existing=True)
        added += 1
    return added, read


def history_fields(model: VaultModel, findings: list) -> dict:
    """What one run adds to the history: the counts, by severity and by
    check. The findings themselves are in the page; a 200 KB listing a week
    is what the history exists to stop keeping."""
    errs, warns, infos = _counts(findings)
    by_check: dict = {}
    for f in findings:
        per = by_check.setdefault(f.check_id, {})
        per[f.severity] = per.get(f.severity, 0) + 1
    return {"errors": errs, "warnings": warns, "info": infos,
            "entries": len(model.entries), "skipped": model.skipped,
            "by_check": by_check}


# -----------------------------------------------------------------------------
# CLI
# -----------------------------------------------------------------------------

def _resolve_vault(arg: Optional[str]) -> Path:
    if arg:
        return Path(arg).expanduser()
    env = (os.environ.get("MEMORY_ROOT") or os.environ.get("MEMORY_VAULT_PATH", "")).strip()
    if env:
        return Path(env).expanduser()
    raise FileNotFoundError("no vault path — set --vault or MEMORY_ROOT")


def _render_text(model: VaultModel, findings: list) -> str:
    errs = sum(1 for f in findings if f.severity == "error")
    warns = sum(1 for f in findings if f.severity == "warn")
    infos = sum(1 for f in findings if f.severity == "info")
    out = [
        f"vault-lint: {errs} error · {warns} warn · {infos} info "
        f"across {len(model.entries)} entries ({model.skipped} non-entry files skipped)",
        "",
    ]
    for f in findings:
        out.append(f"  [{f.severity}] {f.check_id}  {f.entry_path}")
        out.append(f"      {f.message}")
        out.append(f"      -> {f.suggestion}")
    if not findings:
        out.append("  clean — no findings.")
    return "\n".join(out) + "\n"


def main(argv: Optional[list] = None) -> int:
    # Windows stdout defaults to cp1252, which can't encode `→` etc. Force UTF-8
    # (best-effort) so the CLI's stdout never UnicodeEncodeErrors. The report
    # FILE is already written encoding="utf-8" — this is only for stdout.
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass
    p = argparse.ArgumentParser(prog="vault_lint", description="Read-only MemoryVault lint (V4 #33).")
    p.add_argument("--vault", default=None, help="vault root (else MEMORY_ROOT)")
    p.add_argument("--format", choices=("json", "text"), default="text")
    p.add_argument("--scope", choices=tuple(_SCOPE_DIRS), default="all")
    p.add_argument("--audit", action="store_true",
                   help="write a grouped operator-review report (to --out, or to the lint's one page, "
                        "<vault>/diagnostics/lint/latest_vault_lint.md, with the run's counts added to history.jsonl)")
    p.add_argument("--out", default=None, help="audit report output path (with --audit)")
    args = p.parse_args(argv)
    try:
        vault = _resolve_vault(args.vault)
    except FileNotFoundError as e:
        print(f"vault_lint: {e}", file=sys.stderr)
        return 2
    if not vault.is_dir():
        print(f"vault_lint: vault not found: {vault}", file=sys.stderr)
        return 2

    model, findings = lint_vault(vault, args.scope)

    if args.audit:
        today = date.today().isoformat()
        report = build_report(model, findings, today=today)
        out_path = Path(args.out).expanduser() if args.out else default_report_path(vault, today)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if args.out:
            out_path.write_text(report, encoding="utf-8")
        else:
            out_path.write_text(report_page(report, today=today), encoding="utf-8")
            report_history.record(out_path.parent, HISTORY_REPORT, today,
                                  history_fields(model, findings))
        errs, warns, infos = _counts(findings)
        print(f"vault-lint audit: {errs} error / {warns} warn / {infos} info "
              f"across {len(model.entries)} entries -> {out_path}")
        return 0

    if args.format == "json":
        print(json.dumps({
            "entries": len(model.entries),
            "skipped": model.skipped,
            "findings": [f.to_dict() for f in findings],
        }, indent=2, ensure_ascii=False))
    else:
        print(_render_text(model, findings), end="")
    # Exit 0 always — the lint reports; it never fails a build (it's advisory).
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
