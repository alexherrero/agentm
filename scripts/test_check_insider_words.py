#!/usr/bin/env python3
"""Tests for check-insider-words.py: it finds planted insider words on the
pages a user reads, skips the unpublished folders, and passes a clean page."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent


def _load():
    spec = importlib.util.spec_from_file_location("check_insider_words", _SCRIPTS / "check-insider-words.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_insider_words"] = mod
    spec.loader.exec_module(mod)
    return mod


iw = _load()

CLEAN = """# How to remember something

AgentM keeps what a session learns and brings it back in the next one.
Version 2 of the installer asks before it changes anything.

```bash
# Code is shown as written, so a V5 or task 12 in here is not counted.
agentm-update --check
```

<!-- mode: how-to -->
See [the design](../designs/agentm-v5-plan-15.md) for the details.
"""


class _Repo:
    """A throwaway repo with a wiki, a README and the real term file."""

    def __init__(self, tmp: str):
        self.root = Path(tmp)
        (self.root / "wiki").mkdir()

    def page(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def run(self, *extra: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = iw.main(["--repo-root", str(self.root), *extra])
        return rc, out.getvalue()


class TestFindsPlantedWords(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = _Repo(self._tmp.name)
        self.rules = iw.load_rules(_SCRIPTS / "insider-words.json")

    def tearDown(self):
        self._tmp.cleanup()

    def test_each_kind_is_found_on_a_user_page(self):
        page = self.repo.page("wiki/how-to/Planted.md", "\n".join([
            "# How to plant",
            "This shipped in V5-3 during Loose Ends.",
            "It closed task 193 and plans 10-16.",
            "Work item LC-2 settled it.",
            "The amendment log has the rest.",
            "## Amendment 2026-09-01",
            "Read ROADMAP-MASTER.md for the order.",
        ]))
        hits = iw.scan_page(page, self.rules)
        found = {(kind, word) for _, kind, word in hits}
        self.assertIn(("arc", "V5-3"), found)
        self.assertIn(("arc", "Loose Ends"), found)
        self.assertIn(("plan-or-task", "task 193"), found)
        self.assertIn(("plan-or-task", "plans 10-16"), found)
        self.assertIn(("plan-or-task", "LC-2"), found)
        self.assertIn(("amendment-log", "amendment log"), found)
        self.assertIn(("amendment-log", "Amendment 2026-09-01"), found)
        self.assertIn(("internal-name", "ROADMAP-MASTER.md"), found)
        self.assertEqual(len(hits), 8)

    def test_readme_is_read(self):
        self.repo.page("README.md", "# AgentM\n\nBuilt during the AG arc.\n")
        rc, out = self.repo.run()
        self.assertEqual(rc, 0)
        self.assertIn("README.md:3: [arc] AG", out)
        self.assertIn("1 insider words on 1 of 1 user-facing pages", out)

    def test_report_only_exits_zero_and_strict_exits_one(self):
        self.repo.page("wiki/Home.md", "# Home\n\nShipped in V6.\n")
        rc, _ = self.repo.run()
        self.assertEqual(rc, 0)
        rc, out = self.repo.run("--strict")
        self.assertEqual(rc, 1)
        self.assertIn("blocking", out)


class TestSkipsUnpublishedPages(unittest.TestCase):
    def test_designs_and_internals_are_not_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            repo.page("wiki/designs/agentm-plan.md", "# Design\n\nV5-3, task 193, amendment log.\n")
            repo.page("wiki/internals/Internals.md", "# Internals\n\nLoose Ends and plan 15.\n")
            repo.page("wiki/how-to/Clean.md", CLEAN)
            rc, out = repo.run("--strict")
            self.assertEqual(rc, 0, out)
            # Paths print in POSIX form on every OS, so these cannot pass on
            # Windows just because it would have printed backslashes.
            self.assertNotIn("designs", out)
            self.assertNotIn("internals", out)
            self.assertIn("0 insider words on 0 of 1 user-facing pages", out)

    def test_a_section_page_named_like_a_hidden_folder_is_still_read(self):
        # Only the top-level folders are hidden; a page elsewhere is read.
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            repo.page("wiki/reference/designs/Odd.md", "# Odd\n\nShipped in V7.\n")
            _, out = repo.run()
            self.assertIn("wiki/reference/designs/Odd.md:3: [arc] V7", out)


class TestPrintsPosixPaths(unittest.TestCase):
    def test_paths_are_repo_relative_with_forward_slashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            repo.page("wiki/how-to/Deep.md", "# Deep\n\nShipped in V6.\n")
            _, out = repo.run()
            self.assertIn("wiki/how-to/Deep.md:3: [arc] V6", out.splitlines()[0])
            self.assertNotIn("\\", out)

    def test_hidden_folders_are_skipped_by_their_posix_parts(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            repo.page("wiki/designs/sub/Deep.md", "# D\n\nV5.\n")
            repo.page("wiki/how-to/Ok.md", "# Ok\n\nFine.\n")
            pages = [p.relative_to(repo.root).as_posix() for p in iw.user_facing_pages(repo.root)]
            self.assertEqual(pages, ["wiki/how-to/Ok.md"])


class TestPassesACleanPage(unittest.TestCase):
    def test_clean_page_has_no_hits(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            page = repo.page("wiki/how-to/Clean.md", CLEAN)
            rules = iw.load_rules(_SCRIPTS / "insider-words.json")
            self.assertEqual(iw.scan_page(page, rules), [])
            rc, out = repo.run("--strict")
            self.assertEqual(rc, 0, out)

    def test_link_text_is_read_but_its_target_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            page = repo.page("wiki/how-to/Links.md",
                             "# Links\n\nSee [the V8 notes](../designs/v8-plan-3.md).\n")
            rules = iw.load_rules(_SCRIPTS / "insider-words.json")
            self.assertEqual([w for _, _, w in iw.scan_page(page, rules)], ["V8"])

    def test_multi_line_comment_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            page = repo.page("wiki/how-to/Comment.md",
                             "# C\n\nBefore <!-- V5\nstill task 3\n--> after AG.\n")
            rules = iw.load_rules(_SCRIPTS / "insider-words.json")
            self.assertEqual([(n, w) for n, _, w in iw.scan_page(page, rules)], [(5, "AG")])

    def test_words_inside_longer_words_are_not_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            page = repo.page("wiki/how-to/Words.md",
                             "# W\n\nUUIDv4 values, AGENTS.md, multitask 3x and a SAG are fine.\n")
            rules = iw.load_rules(_SCRIPTS / "insider-words.json")
            self.assertEqual(iw.scan_page(page, rules), [])

    def test_a_license_name_is_not_a_work_item(self):
        # CC-BY-4.0 is the docs license, named on the README and Home; a
        # BY-N work item on its own is still counted.
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            page = repo.page("wiki/how-to/License.md",
                             "# L\n\nDocs are under CC-BY-4.0. BY-4 is still open.\n")
            rules = iw.load_rules(_SCRIPTS / "insider-words.json")
            self.assertEqual([w for _, _, w in iw.scan_page(page, rules)], ["BY-4"])


class TestTermFile(unittest.TestCase):
    def test_a_bad_pattern_exits_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            bad = Path(tmp) / "terms.json"
            bad.write_text(json.dumps({"arcs": ["V(\\d+"]}), encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc, _ = repo.run("--terms", str(bad))
            self.assertEqual(rc, 2)
            self.assertIn("cannot use the term file", err.getvalue())

    def test_a_repo_term_list_adds_its_own_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            terms = Path(tmp) / "terms.json"
            terms.write_text(json.dumps({"internal_names": ["Project Kestrel"]}), encoding="utf-8")
            repo.page("wiki/how-to/K.md", "# K\n\nBuilt for Project Kestrel.\n")
            _, out = repo.run("--terms", str(terms))
            self.assertIn("[internal-name] Project Kestrel", out)


if __name__ == "__main__":
    unittest.main()
