"""Regression tests for wiki_publish_transform.py's asset-link rewriting.

Confirmed live 2026-07-16: a bare, extension-less page link inside
wiki/designs/agentm-hld.md — `[governs_resolver.py](Design-Governance)`,
GitHub Wiki's other page-link convention alongside the `.md`-suffixed
form — was rewritten into a broken raw.githubusercontent.com URL by an
overly broad "any non-.md relative href is an asset" rule, caught by
wiki-sync's own post-publish smoke check (a 404 on the fabricated URL).
"""
from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import wiki_publish_transform as wpt
from wiki_publish_transform import rewrite_asset_links


class RewriteAssetLinksTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.wiki_root = Path(self._tmp.name)
        (self.wiki_root / "designs").mkdir()
        (self.wiki_root / "diagrams").mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def _rewrite(self, text: str, page_rel: str) -> str:
        page_path = self.wiki_root / page_rel
        page_path.parent.mkdir(parents=True, exist_ok=True)
        return rewrite_asset_links(text, "alexherrero", "agentm", page_path, self.wiki_root)

    def test_bare_page_link_is_left_alone(self):
        # The real failure shape: a bare page-name link inside a
        # wiki/designs/ page, no extension, no directory prefix.
        text = "See [governs_resolver.py](Design-Governance) for the resolver."
        out = self._rewrite(text, "designs/agentm-hld.md")
        self.assertEqual(out, text)

    def test_md_suffixed_page_link_is_left_alone(self):
        text = "See [Design governance](Design-Governance.md) for the resolver."
        out = self._rewrite(text, "designs/agentm-hld.md")
        self.assertEqual(out, text)

    def test_relative_svg_asset_is_rewritten(self):
        text = "![diagram](diagrams/foo.svg)"
        out = self._rewrite(text, "architecture/Architecture.md")
        self.assertEqual(
            out,
            "![diagram](https://raw.githubusercontent.com/wiki/alexherrero/agentm/architecture/diagrams/foo.svg)",
        )

    def test_relative_png_asset_is_rewritten(self):
        text = "![shot](images/screenshot.png)"
        out = self._rewrite(text, "how-to/Guide.md")
        self.assertEqual(
            out,
            "![shot](https://raw.githubusercontent.com/wiki/alexherrero/agentm/how-to/images/screenshot.png)",
        )

    def test_absolute_http_link_is_left_alone(self):
        text = "[repo](https://github.com/alexherrero/agentm)"
        out = self._rewrite(text, "designs/agentm-hld.md")
        self.assertEqual(out, text)

    def test_link_inside_fenced_code_block_is_left_alone(self):
        text = "```\n![diagram](diagrams/foo.svg)\n```\n"
        out = self._rewrite(text, "architecture/Architecture.md")
        self.assertEqual(out, text)

    def test_href_escaping_wiki_tree_is_left_alone(self):
        text = "![x](../../../etc/passwd.png)"
        out = self._rewrite(text, "designs/agentm-hld.md")
        self.assertEqual(out, text)


class UnpublishedFoldersTests(unittest.TestCase):
    """designs/ and internals/ stay in the repo but never reach the
    published wiki; a published link into them points at the repo source."""

    BLOB = "https://github.com/alexherrero/agentm/blob/main/wiki/"

    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.root = Path(self._tmp.name)
        files = {
            "Home.md": "# Home\n\nSee [the personas design](agentm-personas#roster).\n",
            "_Sidebar.md": "[Home](Home)\n",
            "reference/Known-Issues.md": (
                "# Known issues\n\n[runner](../designs/agentm-runner) and "
                "[CI gates](CI-Gates.md) and [Install](Install)\n\n"
                "![flow](../designs/diagrams/flow.svg)\n\n"
                "```\n[fenced](agentm-runner)\n```\n"),
            "reference/Install.md": "# Install\n",
            "designs/agentm-personas.md": "---\ntitle: x\n---\n# Personas\n",
            "designs/agentm-runner.md": "# Runner\n",
            "designs/_Sidebar.md": "[Runner](agentm-runner)\n",
            "designs/diagrams/flow.svg": "<svg/>",
            "internals/Internals.md": "# Internals\n",
            "internals/CI-Gates.md": "# CI gates\n",
        }
        for rel, body in files.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(body, encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self):
        rc = wpt.main([str(self.root), "--repo", "alexherrero/agentm"])
        self.assertEqual(rc, 0)

    def test_no_design_or_internals_page_is_published(self):
        self._run()
        self.assertFalse((self.root / "designs").exists())
        self.assertFalse((self.root / "internals").exists())
        published = sorted(p.relative_to(self.root).as_posix()
                           for p in self.root.rglob("*") if p.is_file())
        self.assertEqual(published, ["Home.md", "_Sidebar.md",
                                     "reference/Install.md", "reference/Known-Issues.md"])

    def test_links_into_unpublished_pages_point_at_the_source(self):
        self._run()
        home = (self.root / "Home.md").read_text()
        self.assertIn(f"]({self.BLOB}designs/agentm-personas.md#roster)", home)
        issues = (self.root / "reference/Known-Issues.md").read_text()
        self.assertIn(f"[runner]({self.BLOB}designs/agentm-runner.md)", issues)
        self.assertIn(f"[CI gates]({self.BLOB}internals/CI-Gates.md)", issues)
        self.assertIn("![flow](https://raw.githubusercontent.com/alexherrero/agentm/main/"
                      "wiki/designs/diagrams/flow.svg)", issues)
        self.assertIn("[Install](Install)", issues)          # published page: untouched
        self.assertIn("[fenced](agentm-runner)", issues)     # fenced: untouched

    def test_running_twice_changes_nothing_more(self):
        self._run()
        before = {p: p.read_text() for p in self.root.rglob("*.md")}
        self._run()
        self.assertEqual({p: p.read_text() for p in self.root.rglob("*.md")}, before)


if __name__ == "__main__":
    unittest.main()
