#!/usr/bin/env python3
"""home-from-readme.py — keep the wiki's Home page in step with the README.

The README is the source. Home is the README's body with its links rewritten:

  <repo>/wiki/Page     becomes  Page, a link inside the wiki
  a file in the repo   becomes  its full address, because the wiki can't reach it

The body leaves out what only the README carries: a comment at the very top, and
everything from "## Contributing" or "## License" on, with the rule above it.
Link definitions and footnotes below that point stay, because the body may use them.

A repo opts in by naming itself in wiki/wiki.json (see wiki_config.py):

    "home_from_readme": "https://github.com/you/your-repo"

Usage: home-from-readme.py [--repo-root DIR] [--fix]
Exit:  0 in step, or the repo has not opted in; 1 when Home has drifted, with a
       diff; 2 when wiki.json or either page can't be used. --fix rewrites Home
       and exits 0, printing the same diff so nothing is replaced unseen.

Stdlib only. agentm and crickets keep byte-identical copies.
"""
from __future__ import annotations

import argparse
import difflib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wiki_config  # noqa: E402  (beside this script, wherever it was copied)

TOP_COMMENT_RE = re.compile(r"\A\s*<!--.*?-->\s*", re.DOTALL)
DEFINITION_RE = re.compile(r" {0,3}\[[^\]]+\]:\s")
README_ONLY_RE = re.compile(r"## (?:Contributing|License)\b")
TRAILING_RULE_RE = re.compile(r"\s*(?:\n---[ \t]*)?\s*\Z")
BLOCK_RE = re.compile(r"\s*(?:$|[-*+]\s|\d+[.)]\s|#{1,6}\s|\|)")  # starts a new block, or is blank
FENCE_RE = re.compile(r"^\s*(`{3,}(?=[^`]*$)|~{3,})")  # ```x``` is inline code
# A markdown link or image, an HTML href or src, a reference definition. Inline
# code is matched too, so what it holds is stepped over and left as written.
LINK_RE = re.compile(r"""(?P<ticks>(?<!`)`+(?!`))(?s:.+?)(?<!`)(?P=ticks)(?!`)
                         |(?P<open>(?P<image>!)?\[(?:[^\[\]]|\[[^\[\]]*\](?:\([^()]*\))?)*\]\(
                         |\b(?:href|(?P<src>src))="
                         |^[ ]{0,3}\[[^\]^][^\]]*\]:[ ]+)(?P<target>[^\s)"]+)""", re.VERBOSE | re.MULTILINE)
INNER_IMAGE_RE = re.compile(r"(!\[[^\]]*\]\()([^\s)\"]+)")
ELSEWHERE_RE = re.compile(r"(?:[a-z][a-z0-9+.-]*:|#|/)", re.IGNORECASE)


def outside_fences(lines: "list[str]"):
    """(index, line) for each line that isn't in a code block."""
    fence = ""
    for i, line in enumerate(lines):
        mark = FENCE_RE.match(line)
        if mark and not fence:
            fence = mark.group(1)
        elif mark and line.strip().startswith(fence) and not line.strip().strip(fence[0]):
            fence = ""
        elif not fence:
            yield i, line


def blocks_of_text(lines: "list[str]"):
    """(start, end) of each paragraph, list item and table row outside code blocks:
    the lines a link or inline code may wrap across."""
    start = end = 0
    for i, line in outside_fences(lines):
        if i != end or BLOCK_RE.match(line):
            if start < end:
                yield start, end
            start = i
        end = i + 1
    if start < end:
        yield start, end


def _rewrite(target: str, repo: str, image: bool) -> str:
    wiki = repo + "/wiki"
    if target == wiki or target.startswith((wiki + "/", wiki + "#")):
        page = target[len(wiki):].lstrip("/")
        return page if page and not page.startswith("#") else "Home" + page
    if ELSEWHERE_RE.match(target):
        return target
    path = target[2:] if target.startswith("./") else target
    if image:
        return f"{repo.replace('https://github.com/', 'https://raw.githubusercontent.com/')}/HEAD/{path}"
    return f"{repo}/blob/HEAD/{path}"


def _rewrite_link(m: "re.Match[str]", repo: str) -> str:
    if m.group("ticks"):
        return m.group(0)
    opening = INNER_IMAGE_RE.sub(
        lambda i: i.group(1) + _rewrite(i.group(2), repo, True), m.group("open"))
    return opening + _rewrite(m.group("target"), repo, bool(m.group("image") or m.group("src")))


def home_from(readme: str, repo: str) -> str:
    """The Home page the README calls for."""
    body = TOP_COMMENT_RE.sub("", readme, count=1)
    lines = body.strip("\n").split("\n")
    for start, end in blocks_of_text(lines):
        block = "\n".join(lines[start:end])
        lines[start:end] = LINK_RE.sub(lambda m: _rewrite_link(m, repo), block).split("\n")
    cut = next((i for i, line in outside_fences(lines) if README_ONLY_RE.match(line)), None)
    definitions = [line for i, line in outside_fences(lines)
                   if cut is not None and i >= cut and DEFINITION_RE.match(line)]
    home = "\n".join(lines[:cut])
    if cut is not None:
        home = TRAILING_RULE_RE.sub("", home, count=1)
    return "\n".join([home, "", *definitions] if definitions else [home]) + "\n"


def main(argv: "list[str] | None" = None) -> int:
    parser = argparse.ArgumentParser(prog="home-from-readme", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo-root", default=".",
                        help="the repo to read (default: the current directory)")
    parser.add_argument("--fix", action="store_true", help="rewrite wiki/Home.md from the README")
    args = parser.parse_args(argv)

    root = Path(args.repo_root).resolve()
    home = root / "wiki" / "Home.md"
    try:
        repo = wiki_config.home_from_readme(root / "wiki")
        if not repo:
            print("home-from-readme: wiki/wiki.json names no `home_from_readme`; nothing to check")
            return 0
        want = home_from((root / "README.md").read_text(encoding="utf-8"), repo)
        have = home.read_text(encoding="utf-8") if home.exists() else ""
    except (wiki_config.ConfigError, OSError, UnicodeDecodeError) as exc:
        print(f"home-from-readme: {exc}", file=sys.stderr)
        return 2

    if have == want:
        print("home-from-readme: Home matches the README")
        return 0
    sys.stdout.writelines(line if line.endswith("\n") else line + "\n" for line in difflib.unified_diff(
        have.splitlines(keepends=True), want.splitlines(keepends=True),
        "wiki/Home.md", "wiki/Home.md, as the README has it"))
    if args.fix:
        try:
            with open(home, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(want)
        except OSError as exc:
            print(f"home-from-readme: {exc}", file=sys.stderr)
            return 2
        print("home-from-readme: Home rewritten from the README")
        return 0
    print("home-from-readme: Home has drifted from the README. The README is the source: make "
          "the change there, then run this with --fix")
    return 1


if __name__ == "__main__":
    sys.exit(main())
