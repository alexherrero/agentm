#!/usr/bin/env python3
"""check-insider-words.py — find what a newcomer would stumble on in the docs.

A newcomer reading the README or the published wiki should not meet the
project's private shorthand: arc names (V5, AG, Loose Ends), plan and task
numbers, amendment logs, or names only the maintainers know. This gate lists
every such word on the user-facing pages, with its file and line, and prints
a one-line count.

It also warns about two things that make a page hard to read: a very long
sentence, and a word the project uses in its own way that the page never explains.

What it reads: the repo's `README.md` and every `.md` page under `wiki/`, except
the folders wiki/wiki.json marks `contributor` or `unpublished` (see
wiki_config.py). Design records and maintainer pages may name plans and arcs;
they are not written for a newcomer.

What it skips on a page: fenced code blocks, HTML comments and link targets
(the part in round brackets). Link text and inline code are read, because a
reader sees both.

Insider words, in four kinds. The lists are the repo's own, under
`insider_words` in wiki/wiki.json:
  arc               the `arcs` list
  plan-or-task      "task 193", "plan 07", "plans 10-16", and the repo's
                    work-item ids (the `work_item_ids` list)
  amendment-log     "amendment log(s)" and any heading starting "Amendment"
  internal-name     the `internal_names` list

Reading warnings, in prose only (no heading, table, code or image text):
  long-sentence     more than 40 words
  unexplained-term  a word from `terms` in wiki/wiki.json whose first use on the
                    page is not explained. Explained means it is a link, stands
                    in brackets after its full name ("Full Name (TERM)"), or is
                    followed at once by a bracket, a dash, a colon, a comma then
                    a/an/the, or is/are/means.

Exit: 0 by default (report-only). With --strict, 1 when an insider word is
found; a reading warning never changes the exit code. A wiki.json that cannot be
used exits 2.

Stdlib only. agentm and crickets keep byte-identical copies.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wiki_config  # noqa: E402  (beside this script, wherever it was copied)

# The rules every repo shares. A repo's own words live in its wiki.json.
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


def load_rules(wiki_root: Path) -> dict[str, re.Pattern]:
    data = wiki_config.insider_words(wiki_root)
    sources = {
        "arc": data["arcs"],
        "plan-or-task": BUILT_IN["plan-or-task"] + data["work_item_ids"],
        "amendment-log": list(BUILT_IN["amendment-log"]),
        "internal-name": data["internal_names"],
    }
    try:
        return {
            kind: re.compile("|".join(_whole_word(p) for p in pats))
            for kind, pats in sources.items() if pats
        }
    except re.error as exc:  # each is valid alone; together they are not
        raise wiki_config.ConfigError(
            f"{wiki_root / wiki_config.CONFIG_NAME}: the `insider_words` patterns can't be used "
            f"together: {exc}. For any letter case, write (?i:word), not (?i)word") from exc


def user_facing_pages(repo_root: Path) -> list[Path]:
    pages = []
    wiki = repo_root / "wiki"
    skip = {f.name for f in wiki_config.folders(wiki) or () if f.audience != "user"}
    if wiki.is_dir():
        for path in sorted(wiki.rglob("*.md")):
            # Compare POSIX parts so the skip reads the same on every OS.
            rel = PurePosixPath(path.relative_to(wiki).as_posix())
            if len(rel.parts) > 1 and rel.parts[0] in skip:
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


# ── reading warnings ───────────────────────────────────────────────────────

MAX_SENTENCE_WORDS = 40
FRONTMATTER_RE = re.compile(r"\A---\n.*?\n---\n", re.DOTALL)
IMAGE_RE = re.compile(r"!\[[^\]]*\]\(\)")
INLINE_CODE_RE = re.compile(r"(`+).+?\1")
QUOTE_RE = re.compile(r"^(?:>\s?)+")
ITEM_RE = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
SENTENCE_END_RE = re.compile(r"""[.!?][)"'*_\]]*\s+(?=["'(*_\[]*[A-Z0-9`])""")
LINK_TEXT_RE = re.compile(r"\[[^\]]*\]")
NAMED_BEFORE_RE = re.compile(r"\w[*_\"']*\s+\([*_\"']*$")
EXPLAINED_AFTER_RE = re.compile(
    r"^[*_\"')]*(?:\s*[(:—–]|\s+-\s|,\s+(?:an?|the)\b|\s+(?:is|are|means)\b)")


def prose_blocks(text: str):
    """Yield each paragraph or list item as [(line number, text)]: what is left
    once headings, tables, code and images are taken out."""
    front = FRONTMATTER_RE.match(text)
    if front:
        text = "\n" * front.group(0).count("\n") + text[front.end():]
    block, last = [], 0
    for number, line in readable_lines(text):
        line = QUOTE_RE.sub("", line.strip())
        prose = not line.startswith(("#", "|", "<", "[!"))
        if block and (not prose or number != last + 1 or ITEM_RE.match(line)):
            yield block
            block = []
        last = number
        if prose:
            line = INLINE_CODE_RE.sub("`x`", IMAGE_RE.sub("", ITEM_RE.sub("", line)))
            if line.strip():
                block.append((number, line.strip()))
    if block:
        yield block


def _is_explained(text: str, start: int, end: int) -> bool:
    if any(m.start() < start and end < m.end() for m in LINK_TEXT_RE.finditer(text)):
        return True
    before, after = text[:start], text[end:]
    if NAMED_BEFORE_RE.search(before) and re.match(r"[*_\"']*\)", after):
        return True
    return bool(EXPLAINED_AFTER_RE.match(after))


def reading_warnings(page_text: str, terms: tuple[str, ...]) -> list[tuple[int, str, str]]:
    """Return (line, kind, detail) for every reading warning on the page."""
    # A term in lower case matches in any case; one with a capital matches as written.
    waiting = {t: re.compile(rf"(?<![\w-]){re.escape(t)}(?:e?s)?(?![\w-])",
                             re.IGNORECASE if t == t.lower() else 0) for t in terms}
    found = []
    for block in prose_blocks(page_text):
        text = " ".join(line for _, line in block)

        def line_at(offset: int) -> int:
            for number, line in block:
                offset -= len(line) + 1
                if offset < 0:
                    return number
            return block[-1][0]

        start = 0
        for end in [m.end() for m in SENTENCE_END_RE.finditer(text)] + [len(text)]:
            sentence = text[start:end].strip()
            words = sum(1 for w in sentence.split() if re.search(r"\w", w))
            if words > MAX_SENTENCE_WORDS:
                opening = " ".join(sentence.replace("]()", "]").split()[:8])
                found.append((line_at(start), "long-sentence", f"{words} words: {opening} ..."))
            start = end
        for term, pattern in list(waiting.items()):
            use = pattern.search(text)
            if use:
                del waiting[term]
                if not _is_explained(text, use.start(), use.end()):
                    found.append((line_at(use.start()), "unexplained-term", term))
    return sorted(found)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="check-insider-words", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo-root", default=".",
                        help="the repo to read (default: the current directory)")
    parser.add_argument("--strict", action="store_true",
                        help="exit 1 when any insider word is found")
    parser.add_argument("--summary", action="store_true",
                        help="print only the count line")
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root).resolve()
    try:
        rules = load_rules(repo_root / "wiki")
        terms = wiki_config.terms(repo_root / "wiki")
        pages = user_facing_pages(repo_root)
    except wiki_config.ConfigError as exc:
        print(f"check-insider-words: {exc}", file=sys.stderr)
        return 2

    by_kind: Counter[str] = Counter()
    pages_hit = warnings = 0
    for page in pages:
        for number, kind, detail in reading_warnings(page.read_text(encoding="utf-8"), terms):
            warnings += 1
            if not args.summary:
                print(f"{page.relative_to(repo_root).as_posix()}:{number}: warning [{kind}] {detail}")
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
          f"{len(pages)} user-facing pages ({breakdown}); {posture}; {warnings} reading warnings")
    return 1 if args.strict and total else 0


if __name__ == "__main__":
    raise SystemExit(main())
