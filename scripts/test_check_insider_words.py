#!/usr/bin/env python3
"""Tests for check-insider-words.py: it finds planted insider words on the
pages a user reads, skips the folders not written for users, warns about hard
reading, and passes a clean page."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
_SCRIPT = next(p for p in (_REPO / "src/wiki/scripts/check-insider-words.py",
                           _REPO / "scripts/check-insider-words.py") if p.is_file())


def _load():
    spec = importlib.util.spec_from_file_location("check_insider_words", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_insider_words"] = mod
    spec.loader.exec_module(mod)
    return mod


iw = _load()

CONFIG = {
    "folders": {"how-to": "user", "reference": "user", "contributing": "contributor",
                "designs": "unpublished", "internals": "unpublished"},
    "insider_words": {
        "arcs": [r"V\d+(?:-\d+)*", r"AG(?:-\d+)?", "Loose Ends"],
        "work_item_ids": [r"(?:LC|(?<!CC-)BY)-\d+"],
        "internal_names": [r"ROADMAP(?:-[A-Z]+)*\.md"],
    },
}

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
    """A throwaway repo with a wiki, a README and its own wiki.json."""

    def __init__(self, tmp: str):
        self.root = Path(tmp)
        (self.root / "wiki").mkdir()
        self.config(CONFIG)

    def config(self, data) -> None:
        text = data if isinstance(data, str) else json.dumps(data)
        (self.root / "wiki" / "wiki.json").write_text(text, encoding="utf-8")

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
        self.rules = iw.load_rules(self.repo.root / "wiki")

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
            rules = iw.load_rules(repo.root / "wiki")
            self.assertEqual(iw.scan_page(page, rules), [])
            rc, out = repo.run("--strict")
            self.assertEqual(rc, 0, out)

    def test_link_text_is_read_but_its_target_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            page = repo.page("wiki/how-to/Links.md",
                             "# Links\n\nSee [the V8 notes](../designs/v8-plan-3.md).\n")
            rules = iw.load_rules(repo.root / "wiki")
            self.assertEqual([w for _, _, w in iw.scan_page(page, rules)], ["V8"])

    def test_multi_line_comment_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            page = repo.page("wiki/how-to/Comment.md",
                             "# C\n\nBefore <!-- V5\nstill task 3\n--> after AG.\n")
            rules = iw.load_rules(repo.root / "wiki")
            self.assertEqual([(n, w) for n, _, w in iw.scan_page(page, rules)], [(5, "AG")])

    def test_words_inside_longer_words_are_not_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            page = repo.page("wiki/how-to/Words.md",
                             "# W\n\nUUIDv4 values, AGENTS.md, multitask 3x and a SAG are fine.\n")
            rules = iw.load_rules(repo.root / "wiki")
            self.assertEqual(iw.scan_page(page, rules), [])

    def test_a_license_name_is_not_a_work_item(self):
        # CC-BY-4.0 is the docs license, named on the README and Home; a
        # BY-N work item on its own is still counted.
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            page = repo.page("wiki/how-to/License.md",
                             "# L\n\nDocs are under CC-BY-4.0. BY-4 is still open.\n")
            rules = iw.load_rules(repo.root / "wiki")
            self.assertEqual([w for _, _, w in iw.scan_page(page, rules)], ["BY-4"])


class TestConfig(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = _Repo(self._tmp.name)

    def test_a_config_that_cannot_be_used_exits_two(self):
        for bad in ("{nope", {"insider_words": {"arcs": ["V(\\d+"]}}, {"insider_words": ["V5"]},
                    {"insider_words": {"arc": ["V5"]}}, {"insider_words": {"arcs": "V5"}},
                    {"insider_words": {"arcs": [""]}}, {"terms": "vault"}, {"terms": [3]}):
            with self.subTest(bad=bad):
                self.repo.config(bad)
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc, _ = self.repo.run()
                self.assertEqual(rc, 2)
                self.assertIn("wiki.json", err.getvalue())

    def test_patterns_that_only_fail_together_exit_two(self):
        # Each compiles alone, so wiki_config lets it through.
        self.repo.config({"insider_words": {"arcs": ["(?P<x>a)", "(?P<x>b)"]}})
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc, _ = self.repo.run()
        self.assertEqual(rc, 2)
        self.assertIn("wiki.json", err.getvalue())

    def test_a_repo_list_adds_its_own_names(self):
        self.repo.config({"insider_words": {"internal_names": ["Project Kestrel"]}})
        self.repo.page("wiki/how-to/K.md", "# K\n\nBuilt for Project Kestrel, in V5.\n")
        _, out = self.repo.run()
        self.assertIn("[internal-name] Project Kestrel", out)
        self.assertNotIn("V5", out)

    def test_with_no_config_only_the_built_in_kinds_run_on_every_folder(self):
        (self.repo.root / "wiki" / "wiki.json").unlink()
        self.repo.page("wiki/designs/D.md", "# D\n\nV5 closed task 12.\n")
        rc, out = self.repo.run("--strict")
        self.assertEqual(rc, 1)
        self.assertIn("wiki/designs/D.md:3: [plan-or-task] task 12", out)
        self.assertNotIn("V5", out)

    def test_a_contributor_folder_is_not_read(self):
        self.repo.page("wiki/contributing/Setup.md", "# S\n\nSee task 12.\n")
        self.assertIn("on 0 of 0", self.repo.run("--strict")[1])

    def test_the_repo_defaults_to_the_current_directory(self):
        self.repo.page("README.md", "# R\n\nSee task 12.\n")
        r = subprocess.run([sys.executable, str(_SCRIPT), "--strict"], cwd=self.repo.root,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("README.md:3: [plan-or-task] task 12", r.stdout)


class TestReadingWarnings(unittest.TestCase):
    LONG = " ".join(["word"] * 41) + "."

    def _warn(self, text: str, *terms: str) -> list:
        return [(line, kind) for line, kind, _ in iw.reading_warnings(text, terms)]

    def test_a_sentence_over_the_limit_is_found_where_it_starts(self):
        text = "---\ntitle: x\n---\n# T\n\nShort one.\n" + self.LONG.replace("word", "Word", 1) + "\n"
        self.assertEqual(self._warn(text), [(7, "long-sentence")])
        wrapped = "# T\n\n" + self.LONG.replace("word word", "word\nword", 1) + "\n"
        self.assertEqual(self._warn(wrapped), [(3, "long-sentence")])

    def test_what_is_not_one_long_sentence_passes(self):
        forty = " ".join(["word"] * 40) + "."
        half = " ".join(["word"] * 25)
        for text in (forty, f"- {half}\n- {half}", f"{half}\n\n{half}", f"{half}. Then {half}.",
                     f"# {self.LONG}", f"| {self.LONG} |", f"```\n{self.LONG}\n```",
                     f"![{self.LONG}](a.svg)", f"`{self.LONG}` runs.", f"<!-- {self.LONG} -->"):
            with self.subTest(text=text[:30]):
                self.assertEqual(self._warn(text), [])

    def test_a_term_used_before_it_is_explained_is_found(self):
        text = "# Vault\n\nFirst line.\nSaved to the vault every night. A vault is a folder.\n"
        self.assertEqual(self._warn(text, "vault"), [(4, "unexplained-term")])

    def test_an_explained_term_passes(self):
        for text in ("# Vault\n\nA vault is a local folder.", "The vault (a folder) holds it.",
                     "**Vaults** are folders.", "The *vault* — a folder — holds it.",
                     "Vault: a folder.", "The vault, a folder, holds it.",
                     "Open [your vault](Vault) first.", "| vault |\n\nA vault is a folder.",
                     "`vault` runs. A vault is a folder.", "Nothing here."):
            with self.subTest(text=text):
                self.assertEqual(self._warn(text, "vault"), [])
        self.assertEqual(self._warn("Model Context Protocol (MCP) connects tools.", "MCP"), [])

    def test_a_term_is_a_whole_word_and_keeps_its_capitals(self):
        self.assertEqual(self._warn("A vaulted roof and a vault-git job.", "vault"), [])
        self.assertEqual(self._warn("The mcp folder.", "MCP"), [])

    def test_warnings_are_printed_and_counted_but_never_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _Repo(tmp)
            repo.config({"terms": ["vault"]})
            repo.page("README.md", f"# R\n\n{self.LONG}\n\nSaved to the vault.\n")
            rc, out = repo.run("--strict")
            self.assertEqual(rc, 0, out)
            self.assertIn("README.md:3: warning [long-sentence] 41 words", out)
            self.assertIn("README.md:5: warning [unexplained-term] vault", out)
            self.assertIn("; 2 reading warnings", out)
            self.assertEqual(len(repo.run("--strict", "--summary")[1].splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
