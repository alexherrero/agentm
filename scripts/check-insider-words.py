#!/usr/bin/env python3
"""check-insider-words.py — list internal vocabulary on pages a user reads.

A newcomer reading the README or the published wiki should not meet the
project's private shorthand: arc names (V5, AG, Loose Ends), plan and task
numbers, amendment logs, or names only the maintainers know. This gate lists
every such word on the user-facing pages, with its file and line, and prints
a one-line count.

What it reads: every `.md` page under `wiki/` except the two unpublished
folders, `designs/` and `internals/` (the same list check-wiki.py and
wiki_publish_transform.py carry), plus the repo's `README.md`. Design records
and maintainer pages may name plans and arcs; they never reach a newcomer.

What it skips on a page: fenced code blocks, HTML comments and link targets
(the part in round brackets). Link text and inline code are read, because a
reader sees both.

What it looks for, in four kinds:
  arc               the `arcs` list in insider-words.json
  plan-or-task      "task 193", "plan 07", "plans 10-16", and the repo's
                    work-item ids (`work_item_ids` in insider-words.json)
  amendment-log     "amendment log(s)" and any heading starting "Amendment"
  internal-name     the `internal_names` list in insider-words.json

Exit: 0 by default (report-only). With --strict, 1 when anything is found;
check-all.sh and CI run it that way, so an insider word blocks a change.
A term file that cannot be read or holds a bad pattern exits 2.

Stdlib only, one file plus its term list, so crickets can copy it as is.
Task 213 step 2; blocking since step 11.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path, PurePosixPath

_HERE = Path(__file__).resolve().parent

# Folders kept in the repo but never published. check-wiki.py and
# wiki_publish_transform.py carry the same list.
UNPUBLISHED_DIRS = ("designs", "internals")

# The rules every repo shares. A repo's own words live in its term file.
BUILT_IN = {
    "plan-or-task": [
        r"[Tt]asks?\s+#?\d+",
        r"[Pp]lans?\s+#?\d+(?:\s*[-–]\s*\d+)?",
    ],
    "amendment-log": [
        r"(?i:amendment\s+logs?)",
    ],
}
AMENDMENT_HEADING_RE = re.compile(r"^#{1,6}\s+Amendment\b", re.IGNORECASE)
KINDS = ("arc", "plan-or-task", "amendment-log", "internal-name")

FENCE_RE = re.compile(r"^\s*(```|~~~)")
LINK_TARGET_RE = re.compile(r"\]\([^)]*\)")


def _whole_word(pattern: str) -> str:
    return rf"(?<!\w)(?:{pattern})(?!\w)"


def load_rules(terms_path: Path) -> dict[str, re.Pattern]:
    data = json.loads(terms_path.read_text(encoding="utf-8"))
    sources = {
        "arc": list(data.get("arcs", [])),
        "plan-or-task": BUILT_IN["plan-or-task"] + list(data.get("work_item_ids", [])),
        "amendment-log": list(BUILT_IN["amendment-log"]),
        "internal-name": list(data.get("internal_names", [])),
    }
    return {
        kind: re.compile("|".join(_whole_word(p) for p in pats))
        for kind, pats in sources.items() if pats
    }


def user_facing_pages(repo_root: Path) -> list[Path]:
    pages = []
    wiki = repo_root / "wiki"
    if wiki.is_dir():
        for path in sorted(wiki.rglob("*.md")):
            # Compare POSIX parts so the skip reads the same on every OS.
            rel = PurePosixPath(path.relative_to(wiki).as_posix())
            if len(rel.parts) > 1 and rel.parts[0] in UNPUBLISHED_DIRS:
                continue
            pages.append(path)
    readme = repo_root / "README.md"
    if readme.is_file():
        pages.append(readme)
    return pages


def readable_lines(text: str):
    """Yield (line number, text a reader sees) with code, comments and link targets removed."""
    in_fence = False
    in_comment = False
    for number, line in enumerate(text.splitlines(), start=1):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        kept = []
        rest = line
        while rest:
            if in_comment:
                end = rest.find("-->")
                if end < 0:
                    rest = ""
                else:
                    rest = rest[end + 3:]
                    in_comment = False
            else:
                start = rest.find("<!--")
                if start < 0:
                    kept.append(rest)
                    rest = ""
                else:
                    kept.append(rest[:start])
                    rest = rest[start + 4:]
                    in_comment = True
        visible = LINK_TARGET_RE.sub("]()", "".join(kept))
        if visible.strip():
            yield number, visible


def scan_page(path: Path, rules: dict[str, re.Pattern]) -> list[tuple[int, str, str]]:
    """Return (line, kind, word) for every insider word on the page."""
    hits = []
    for number, line in readable_lines(path.read_text(encoding="utf-8")):
        if AMENDMENT_HEADING_RE.match(line):
            hits.append((number, "amendment-log", line.strip().lstrip("#").strip()))
            continue
        for kind in KINDS:
            rule = rules.get(kind)
            if rule is None:
                continue
            for match in rule.finditer(line):
                hits.append((number, kind, match.group(0)))
    return hits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="check-insider-words", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo-root", default=str(_HERE.parent))
    parser.add_argument("--terms", default=str(_HERE / "insider-words.json"))
    parser.add_argument("--strict", action="store_true",
                        help="exit 1 when any insider word is found")
    parser.add_argument("--summary", action="store_true",
                        help="print only the count line")
    args = parser.parse_args(argv)

    try:
        rules = load_rules(Path(args.terms))
    except (OSError, ValueError, re.error) as exc:
        print(f"check-insider-words: cannot use the term file {args.terms}: {exc}", file=sys.stderr)
        return 2

    repo_root = Path(args.repo_root).resolve()
    pages = user_facing_pages(repo_root)
    by_kind: Counter[str] = Counter()
    pages_hit = 0
    for page in pages:
        hits = scan_page(page, rules)
        if not hits:
            continue
        pages_hit += 1
        for number, kind, word in hits:
            by_kind[kind] += 1
            if not args.summary:
                print(f"{page.relative_to(repo_root).as_posix()}:{number}: [{kind}] {word}")

    total = sum(by_kind.values())
    breakdown = ", ".join(f"{kind} {by_kind[kind]}" for kind in KINDS)
    posture = "blocking" if args.strict else "report-only"
    print(f"check-insider-words: {total} insider words on {pages_hit} of "
          f"{len(pages)} user-facing pages ({breakdown}); {posture}")
    return 1 if args.strict and total else 0


if __name__ == "__main__":
    raise SystemExit(main())
