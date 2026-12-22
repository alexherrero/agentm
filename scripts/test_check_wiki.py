#!/usr/bin/env python3
"""Tests for check-wiki.py's --jsonl-out flag (AA5 C7 — docs+voice health axis)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

_SCRIPTS = Path(__file__).resolve().parent
_REPO = _SCRIPTS.parent


def _load():
    spec = importlib.util.spec_from_file_location("check_wiki_jsonl", _SCRIPTS / "check-wiki.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_wiki_jsonl"] = mod
    spec.loader.exec_module(mod)
    return mod


cw = _load()


class TestJsonlOut(unittest.TestCase):
    def test_clean_wiki_emits_live_pass_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            wiki_root = Path(tmp) / "wiki"
            wiki_root.mkdir()
            (wiki_root / "Home.md").write_text("# Home\n\n[[Home]]\n")
            (wiki_root / "_Sidebar.md").write_text("[[Home]]\n")
            out = Path(tmp) / "out.jsonl"
            argv = ["check-wiki.py", "--strict", "--no-readme",
                    "--root", str(wiki_root), "--jsonl-out", str(out)]
            with patch.object(sys, "argv", argv):
                rc = cw.main()
            self.assertEqual(rc, 0)
            lines = out.read_text().splitlines()
            self.assertEqual(len(lines), 1)
            record = json.loads(lines[0])
            self.assertEqual(record["suite"], "check-wiki")
            self.assertEqual(record["axis"], "docs+voice health")
            self.assertEqual(record["check"], "structural-cleanliness")
            self.assertIs(record["pass"], True)
            self.assertEqual(record["weight"], 5)

    def test_hard_issue_under_strict_emits_failing_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            wiki_root = Path(tmp) / "wiki"
            wiki_root.mkdir()
            # Two files with the same stem in different dirs trips rule g
            # (unique basenames) -- a hard issue.
            (wiki_root / "how-to").mkdir()
            (wiki_root / "reference").mkdir()
            (wiki_root / "how-to" / "Dup.md").write_text("# Dup\n")
            (wiki_root / "reference" / "Dup.md").write_text("# Dup\n")
            out = Path(tmp) / "out.jsonl"
            argv = ["check-wiki.py", "--strict", "--no-readme",
                    "--root", str(wiki_root), "--jsonl-out", str(out)]
            with patch.object(sys, "argv", argv):
                rc = cw.main()
            self.assertEqual(rc, 1)
            record = json.loads(out.read_text().splitlines()[0])
            self.assertIs(record["pass"], False)

    def test_no_jsonl_out_is_a_silent_no_op(self):
        with tempfile.TemporaryDirectory() as tmp:
            wiki_root = Path(tmp) / "wiki"
            wiki_root.mkdir()
            (wiki_root / "Home.md").write_text("# Home\n\n[[Home]]\n")
            (wiki_root / "_Sidebar.md").write_text("[[Home]]\n")
            argv = ["check-wiki.py", "--strict", "--no-readme", "--root", str(wiki_root)]
            with patch.object(sys, "argv", argv):
                rc = cw.main()
            self.assertEqual(rc, 0)  # no --jsonl-out, no file, no crash


class TestRuleRImagesResolve(unittest.TestCase):
    """An image path is resolved relative to the page, the way the publish
    step resolves it. crickets shipped seventeen broken diagrams for months
    after ten pages moved sections and their images stayed behind; the rule
    is the same in both repos."""

    def _issues(self, page_rel: str, text: str, files: tuple = ()):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for f in files:
                (root / f).parent.mkdir(parents=True, exist_ok=True)
                (root / f).write_text("<svg/>", encoding="utf-8")
            page = root / page_rel
            page.parent.mkdir(parents=True, exist_ok=True)
            issues = []
            cw.rule_r_images_resolve(page, text, issues)
            return issues

    def test_an_image_the_page_moved_away_from_fires(self):
        issues = self._issues("explanation/Page.md", "![flow](diagrams/flow.svg)\n",
                              files=("reference/diagrams/flow.svg",))
        self.assertEqual([i.rule for i in issues], ["r"])

    def test_a_path_that_resolves_from_the_page_passes(self):
        issues = self._issues("explanation/Page.md", "![flow](../reference/diagrams/flow.svg)\n",
                              files=("reference/diagrams/flow.svg",))
        self.assertEqual(issues, [])

    def test_external_images_code_spans_and_fences_are_exempt(self):
        text = ("![badge](https://img.shields.io/x.svg)\n"
                "`![not an image](missing.svg)`\n"
                "```\n![example](also-missing.svg)\n```\n")
        self.assertEqual(self._issues("explanation/Page.md", text), [])


class TestInternalsArea(unittest.TestCase):
    """The Internals home is a known folder (rule a), and a user-facing
    sidebar may not link into the folders wiki.json marks unpublished (rule j).
    The design and Internals sidebars list their own pages."""

    def _wiki(self, tmp: str, root_sidebar: str) -> Path:
        root = Path(tmp) / "wiki"
        (root / "designs").mkdir(parents=True)
        (root / "internals").mkdir()
        (root / "explanation").mkdir()
        (root / "wiki.json").write_text(json.dumps({"folders": {
            "explanation": "user", "designs": "unpublished", "internals": "unpublished"}}))
        (root / "Home.md").write_text("# Home\n")
        (root / "_Sidebar.md").write_text(root_sidebar)
        (root / "explanation" / "Why.md").write_text("# Why\n\nProse.\n")
        (root / "designs" / "a-design.md").write_text("# A design\n\nProse.\n")
        (root / "designs" / "_Sidebar.md").write_text("[A design](a-design)\n")
        (root / "internals" / "Internals.md").write_text(
            "<!-- mode: index -->\n# Internals\n\n[A design](a-design)\n")
        (root / "internals" / "_Sidebar.md").write_text("[Internals](Internals)\n")
        return root

    def _hard(self, root: Path) -> list:
        return [i for i in cw.collect_issues(root) if i.severity == "hard"]

    def test_internals_folder_and_hidden_sidebars_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._wiki(tmp, "[Home](Home)\n[Why](Why)\n")
            self.assertEqual(self._hard(root), [])

    def test_root_sidebar_linking_a_design_fires_rule_j(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._wiki(tmp, "[Why](Why)\n[A design](a-design)\n")
            hard = self._hard(root)
            self.assertEqual([i.rule for i in hard], ["j"])
            self.assertIn("a-design", hard[0].message)

    def test_section_sidebar_linking_internals_fires_rule_j(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._wiki(tmp, "[Why](Why)\n")
            (root / "explanation" / "_Sidebar.md").write_text("[Internals](Internals)\n")
            self.assertEqual([i.rule for i in self._hard(root)], ["j"])

    def test_a_folder_outside_the_list_still_fails_rule_a(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._wiki(tmp, "[Why](Why)\n[Stray](Stray)\n")
            (root / "misc").mkdir()
            (root / "misc" / "Stray.md").write_text("# Stray\n")
            self.assertIn("a", [i.rule for i in self._hard(root)])

    def test_with_no_config_every_folder_is_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._wiki(tmp, "[Why](Why)\n[A design](a-design)\n")
            (root / "wiki.json").unlink()
            self.assertEqual(self._hard(root), [])

    def test_a_declared_folder_passes_and_its_mode_is_the_page_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._wiki(tmp, "[Why](Why)\n[Setup](Setup)\n")
            (root / "contributing").mkdir()
            (root / "contributing" / "Setup.md").write_text("# Setup\n\nProse.\n")
            self.assertEqual([i.rule for i in self._hard(root)], ["a"])
            conf = json.loads((root / "wiki.json").read_text())
            conf["folders"]["contributing"] = "contributor"
            (root / "wiki.json").write_text(json.dumps(conf))
            self.assertEqual(self._hard(root), [])
            conf["folders"]["contributing"] = {"audience": "contributor", "mode": "how-to"}
            (root / "wiki.json").write_text(json.dumps(conf))
            self.assertIn("b", [i.rule for i in self._hard(root)])

    def test_an_unusable_config_stops_the_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._wiki(tmp, "[Why](Why)\n")
            (root / "wiki.json").write_text('{"folders": {"designs": "secret"}}')
            r = subprocess.run([sys.executable, str(_SCRIPTS / "check-wiki.py"), "--root", str(root)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn("audience 'secret'", r.stderr)


if __name__ == "__main__":
    unittest.main()
