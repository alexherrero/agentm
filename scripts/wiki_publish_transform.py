#!/usr/bin/env python3
"""wiki_publish_transform.py — publish-time transform for the GitHub Wiki
sync step (.github/workflows/wiki-sync.yml), run on the freshly-rsynced
wiki-repo checkout AFTER rsync and BEFORE commit.

Fixes two confirmed GitHub Wiki rendering gaps (dispatch findings F10/F11):

  F10 — GitHub Wiki does not render YAML frontmatter. Every design page's
        `--- title/status/governs... ---` block would otherwise display as
        raw text above the H1. The frontmatter is load-bearing IN-REPO
        (governs_resolver.py reads it), so it can't be removed at source —
        it is stripped here, at publish time only.

  F11 — GitHub Wiki serves pages at flat URLs
        (github.com/<owner>/<repo>/wiki/<Page-Name>), so a tree-relative
        asset reference that resolves fine in a git checkout (e.g.
        `diagrams/foo.svg` from architecture/Architecture.md) 404s once
        published. This rewrites relative, non-.md, non-http(s) asset
        references to the GitHub Wiki raw-asset URL:
        https://raw.githubusercontent.com/wiki/<owner>/<repo>/<path>
        (format confirmed live with curl against both agentm's and
        crickets' published wikis before this script was wired into CI).

  Internals — the maintainer area stays in the repo but is not published.
        Every folder in UNPUBLISHED_DIRS (`designs/`, `internals/`) is
        removed from the publish tree, and a published page's link to one
        of their pages (or assets) is rewritten to the file's source on
        GitHub (github.com/<owner>/<repo>/blob/<branch>/wiki/<path>), so
        it keeps working instead of turning into a dead wiki link. The
        removal happens here rather than as an rsync --exclude: rsync's
        --delete leaves excluded paths alone on the receiving side, so an
        exclude would strand every page already published there.

All transforms are idempotent — safe to run more than once on the same
tree (already-stripped frontmatter, already-absolute URLs and already-
removed folders are left alone). Wiki-internal links between published
pages ([text](Other-Page.md)) and [[wikilink]]-style references are never
touched — those resolve fine via GitHub's own page-name routing.

Usage:
  python3 wiki_publish_transform.py <wiki-repo-dir> --repo <owner>/<repo> [--branch main]
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

# Top-level wiki folders kept in the repo but never published: design
# records (tools read them at wiki/designs/, so they stay put) and the
# Internals home for maintainer pages. check-wiki.py carries the same list.
UNPUBLISHED_DIRS = ("designs", "internals")

# Non-greedy, first-occurrence-only leading frontmatter block.
FRONTMATTER_RE = re.compile(r"\A---\n.*?\n---\n", re.DOTALL)

# Real, rewritable wiki assets this transform has ever actually needed to
# handle (diagrams and images embedded in a design page). A bare, extension-
# less relative href — e.g. `[Design governance](Design-Governance)` — is
# GitHub Wiki's OTHER page-link convention (same flat-namespace routing as
# the `.md`-suffixed form, just without the suffix) and is pervasive
# throughout this wiki; it must never be treated as an asset path. Confirmed
# live 2026-07-16: an unqualified "any non-.md relative href is an asset"
# rule rewrote `(Design-Governance)` inside agentm-hld.md into a broken
# raw.githubusercontent.com URL, since it has no extension to exempt it —
# caught by wiki-sync's own post-publish smoke check.
ASSET_EXTENSIONS = {".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf"}

# A fenced code block delimiter line (``` or ~~~) — toggles fence state.
FENCE_RE = re.compile(r"^\s*(```|~~~)")

# ![alt](href "title")  or  [text](href "title"). [[wikilink]] has no
# parenthesized href, so it never matches this pattern.
LINK_RE = re.compile(r'(!?)\[([^\]]*)\]\(([^)\s]+)((?:\s+"[^"]*")?)\)')


def strip_frontmatter(text: str) -> str:
    """Remove a single leading YAML frontmatter block, if present. A no-op
    if the file has already been transformed (idempotent)."""
    return FRONTMATTER_RE.sub("", text, count=1)


def _is_external(href: str) -> bool:
    return href.startswith(("http://", "https://", "//", "mailto:", "#"))


def _raw_asset_url(owner: str, repo: str, page_path: Path, href: str,
                    wiki_root: Path) -> str | None:
    """Resolve a relative asset href against the page's own directory and
    return the GitHub Wiki raw-asset URL, or None if it doesn't need
    rewriting (already absolute, a page link — .md-suffixed or bare — or
    escapes the wiki tree)."""
    href_no_frag = href.split("#", 1)[0]
    if not href_no_frag or _is_external(href):
        return None
    if Path(href_no_frag).suffix.lower() not in ASSET_EXTENSIONS:
        return None  # wiki-internal page link (.md or bare) — GH's own routing handles it

    base = wiki_root if href_no_frag.startswith("/") else page_path.parent
    target = (base / href_no_frag.lstrip("/")).resolve()
    try:
        rel = target.relative_to(wiki_root.resolve())
    except ValueError:
        return None  # escapes the wiki tree — leave alone, don't guess
    return f"https://raw.githubusercontent.com/wiki/{owner}/{repo}/{rel.as_posix()}"


def _rewrite_links(text: str, new_href_for) -> str:
    """Apply `new_href_for(is_image, href) -> str | None` to every markdown
    link outside fenced code blocks (mirrors check-wiki.py's own
    fence-awareness — illustrative markup inside a fence is not a
    navigable reference). None leaves the link as it is."""
    out_lines: list[str] = []
    in_fence = False
    for line in text.splitlines(keepends=True):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            out_lines.append(line)
            continue
        if in_fence:
            out_lines.append(line)
            continue

        def repl(m: "re.Match[str]") -> str:
            bang, alt, href, title = m.group(1), m.group(2), m.group(3), m.group(4)
            new_href = new_href_for(bool(bang), href)
            if new_href is None:
                return m.group(0)
            return f"{bang}[{alt}]({new_href}{title})"

        out_lines.append(LINK_RE.sub(repl, line))
    return "".join(out_lines)


def rewrite_asset_links(text: str, owner: str, repo: str, page_path: Path,
                         wiki_root: Path) -> str:
    """Rewrite relative non-.md asset references to absolute raw-asset
    URLs, skipping fenced code blocks."""
    return _rewrite_links(
        text, lambda _img, href: _raw_asset_url(owner, repo, page_path, href, wiki_root))


def collect_unpublished(wiki_root: Path) -> dict[str, str]:
    """Map each page stem under an unpublished folder to its wiki-relative
    path (`designs/agentm-hld.md`). GitHub Wiki routes page links by stem,
    and check-wiki keeps stems unique, so the stem is the link's key."""
    pages: dict[str, str] = {}
    for top in UNPUBLISHED_DIRS:
        folder = wiki_root / top
        if not folder.is_dir():
            continue
        for md in sorted(folder.rglob("*.md")):
            pages[md.stem] = md.relative_to(wiki_root).as_posix()
    return pages


def _unpublished_target(page_path: Path, href: str, wiki_root: Path,
                        unpublished: dict[str, str]) -> tuple[str, str] | None:
    """If `href` points at an unpublished page or asset, return
    (wiki-relative path, fragment); otherwise None."""
    if _is_external(href):
        return None
    path_part, _, frag = href.partition("#")
    if not path_part:
        return None
    if "/" not in path_part:
        stem = path_part[:-3] if path_part.endswith(".md") else path_part
        if stem in unpublished:
            return unpublished[stem], frag
        if Path(path_part).suffix.lower() not in ASSET_EXTENSIONS:
            return None
    base = wiki_root if path_part.startswith("/") else page_path.parent
    target = (base / path_part.lstrip("/")).resolve()
    try:
        rel = target.relative_to(wiki_root.resolve())
    except ValueError:
        return None
    if not rel.parts or rel.parts[0] not in UNPUBLISHED_DIRS:
        return None
    if rel.suffix.lower() not in ASSET_EXTENSIONS and rel.suffix != ".md":
        rel = rel.with_name(rel.name + ".md")  # bare relative page link
    return rel.as_posix(), frag


def rewrite_unpublished_links(text: str, owner: str, repo: str, branch: str,
                              page_path: Path, wiki_root: Path,
                              unpublished: dict[str, str]) -> str:
    """Point links at unpublished pages to their source on GitHub, and
    images from unpublished folders to their raw file in the repo."""
    def new_href(is_image: bool, href: str) -> str | None:
        hit = _unpublished_target(page_path, href, wiki_root, unpublished)
        if hit is None:
            return None
        rel, frag = hit
        if is_image or Path(rel).suffix.lower() in ASSET_EXTENSIONS:
            return f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/wiki/{rel}"
        url = f"https://github.com/{owner}/{repo}/blob/{branch}/wiki/{rel}"
        return f"{url}#{frag}" if frag else url

    return _rewrite_links(text, new_href)


def drop_unpublished(wiki_root: Path) -> list[str]:
    """Remove every unpublished top-level folder from the publish tree.
    Returns the folders removed."""
    removed = []
    for top in UNPUBLISHED_DIRS:
        folder = wiki_root / top
        if folder.is_dir():
            shutil.rmtree(folder)
            removed.append(top)
    return removed


def transform_file(path: Path, owner: str, repo: str, wiki_root: Path,
                   unpublished: dict[str, str] | None = None,
                   branch: str = "main") -> bool:
    """Transform one .md file in place. Returns True if it changed."""
    original = path.read_text(encoding="utf-8")
    text = strip_frontmatter(original)
    if unpublished is not None:
        # Before the asset pass: an image from an unpublished folder must
        # point at the repo, not at a wiki file this run deletes.
        text = rewrite_unpublished_links(text, owner, repo, branch, path,
                                         wiki_root, unpublished)
    text = rewrite_asset_links(text, owner, repo, path, wiki_root)
    if text != original:
        path.write_text(text, encoding="utf-8")
        return True
    return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("wiki_dir", type=Path, help="the freshly-rsynced wiki-repo checkout")
    ap.add_argument("--repo", required=True, help="owner/repo, e.g. alexherrero/agentm")
    ap.add_argument("--branch", default="main",
                    help="branch the source links point at (default: main)")
    args = ap.parse_args(argv)

    if "/" not in args.repo:
        print(f"wiki_publish_transform: --repo must be owner/repo, got {args.repo!r}",
              file=sys.stderr)
        return 2
    owner, repo = args.repo.split("/", 1)

    wiki_root = args.wiki_dir.resolve()
    if not wiki_root.is_dir():
        print(f"wiki_publish_transform: not a directory: {wiki_root}", file=sys.stderr)
        return 2

    unpublished = collect_unpublished(wiki_root)
    removed = drop_unpublished(wiki_root)

    changed = 0
    total = 0
    for md in sorted(wiki_root.rglob("*.md")):
        if ".git" in md.parts:
            continue
        total += 1
        if transform_file(md, owner, repo, wiki_root, unpublished, args.branch):
            changed += 1

    if removed:
        print(f"wiki_publish_transform: left unpublished: {', '.join(removed)} "
              f"({len(unpublished)} page(s))")
    print(f"wiki_publish_transform: {changed}/{total} file(s) transformed under {wiki_root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
