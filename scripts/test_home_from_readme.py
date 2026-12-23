#!/usr/bin/env python3
"""Tests for home-from-readme.py: planted drift fails, the fixer clears it, and
each link rule turns a README link into the one Home needs."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parent.parent
_SCRIPT = next(p for p in (_REPO / "src/wiki/scripts/home-from-readme.py",
                           _REPO / "scripts/home-from-readme.py") if p.is_file())
_spec = importlib.util.spec_from_file_location("home_from_readme", _SCRIPT)
hr = importlib.util.module_from_spec(_spec)
sys.modules["home_from_readme"] = hr
_spec.loader.exec_module(hr)

REPO = "https://github.com/you/tool"
README = f"""<!--
  Home is built from this page.
-->
# Tool

It helps. See the [setup guide]({REPO}/wiki/Setup-Guide#start).

---

More.

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Apache-2.0.
"""
HOME = """# Tool

It helps. See the [setup guide](Setup-Guide#start).

---

More.
"""


class TestCheckAndFix(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "wiki").mkdir()
        self.home = self.root / "wiki" / "Home.md"
        self._write(self.root / "README.md", README)
        self._write(self.home, HOME)
        self._config({"home_from_readme": REPO})

    def _write(self, path: Path, text: str) -> None:
        path.write_bytes(text.encode("utf-8"))

    def _config(self, data: dict) -> None:
        self._write(self.root / "wiki" / "wiki.json", json.dumps(data))

    def _run(self, *extra: str) -> "tuple[int, str]":
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = hr.main(["--repo-root", str(self.root), *extra])
        return rc, out.getvalue()

    def test_pages_in_step_pass(self):
        self.assertEqual(self._run()[0], 0)

    def test_drift_fails_and_the_fixer_clears_it(self):
        for page, old, new in ((self.home, "It helps.", "It hinders."),
                               (self.root / "README.md", "More.", "Much more.")):
            with self.subTest(page=page.name):
                self._write(page, page.read_text(encoding="utf-8").replace(old, new))
                before = self.home.read_bytes()
                rc, out = self._run()
                self.assertEqual(rc, 1)
                self.assertIn("@@", out)
                self.assertEqual(self.home.read_bytes(), before, "the check must not write")
                rc, out = self._run("--fix")
                self.assertEqual(rc, 0)
                self.assertIn("@@", out)
                self.assertEqual(self._run()[0], 0)
        self.assertEqual(self.home.read_bytes(), HOME.replace("More.", "Much more.").encode())

    def test_a_missing_home_is_drift(self):
        self.home.unlink()
        self.assertEqual(self._run()[0], 1)
        self._run("--fix")
        self.assertEqual(self.home.read_bytes(), HOME.encode())

    def test_a_repo_that_has_not_opted_in_is_left_alone(self):
        self._write(self.home, "# Mine\n")
        for config in ({}, {"terms": ["x"]}):
            self._config(config)
            self.assertEqual(self._run("--fix")[0], 0)
        self.assertEqual(self.home.read_text(encoding="utf-8"), "# Mine\n")

    def test_what_cannot_be_used_exits_two(self):
        for bad in ("you/tool", "https://github.com/you", REPO + "/", REPO + "/wiki", "", 3, None):
            with self.subTest(bad=bad):
                self._config({"home_from_readme": bad})
                rc, out = self._run("--fix")
                self.assertEqual(rc, 2)
                self.assertIn("wiki.json", out)
        self._config({"home_from_readme": REPO})
        (self.root / "README.md").unlink()
        self.assertEqual(self._run("--fix")[0], 2)
        self.assertEqual(self.home.read_bytes(), HOME.encode())

    def test_a_home_that_cannot_be_read_or_written_exits_two(self):
        self._write(self.root / "README.md", README.replace("More.", "Much more."))
        with mock.patch.object(hr, "open", side_effect=PermissionError("no"), create=True):
            self.assertEqual(self._run("--fix")[0], 2)
        self.home.unlink()
        self.home.mkdir()
        for extra in ((), ("--fix",)):
            self.assertEqual(self._run(*extra)[0], 2)


class TestBody(unittest.TestCase):
    def test_what_only_the_readme_carries_is_left_out(self):
        for name, given, wanted in (
            ("top comment", "<!-- a\nb -->\n\n# T\n", "# T\n"),
            ("later comment", "# T\n\n<!-- a -->\n", "# T\n\n<!-- a -->\n"),
            ("contributing", "# T\n\nx\n\n---\n\n## Contributing\n\ny\n", "# T\n\nx\n"),
            ("license", "# T\n\nx\n\n## License\n\ny\n", "# T\n\nx\n"),
            ("only the last rule", "# T\n\n---\n\nx\n\n---\n\n## License\n", "# T\n\n---\n\nx\n"),
            ("other headings", "# T\n\n## Licenses we like\n\n### License\n",
             "# T\n\n## Licenses we like\n\n### License\n"),
            ("in a fence", "# T\n\n```md\n## Contributing\n```\n\n## Use\n",
             "# T\n\n```md\n## Contributing\n```\n\n## Use\n"),
            ("definitions below", "# T\n\nSee [a][i] and [b][].[^1]\n\n---\n\n## License\n\nMIT\n\n"
             f"[i]: {REPO}/wiki/Install\n[b]: docs/b.md\n[^1]: Mostly.\n",
             "# T\n\nSee [a][i] and [b][].[^1]\n\n"
             f"[i]: Install\n[b]: {REPO}/blob/HEAD/docs/b.md\n[^1]: Mostly.\n"),
            ("a definition in a fence below", "# T\n\n## License\n\n```\n[a]: b\n```\n", "# T\n"),
            ("neither", "# T\n\nx", "# T\n\nx\n"),
        ):
            with self.subTest(name):
                self.assertEqual(hr.home_from(given, REPO), wanted)


class TestLinkRules(unittest.TestCase):
    RAW = "https://raw.githubusercontent.com/you/tool/HEAD"

    def test_each_kind_of_link(self):
        for given, wanted in (
            (f"[a]({REPO}/wiki/Page)", "[a](Page)"),
            (f"[a]({REPO}/wiki/Page#b)", "[a](Page#b)"),
            (f"[a]({REPO}/wiki)", "[a](Home)"),
            (f"[a]({REPO}/wiki/#b)", "[a](Home#b)"),
            (f"[a]({REPO}/wikis)", f"[a]({REPO}/wikis)"),
            ("[a](LICENSE)", f"[a]({REPO}/blob/HEAD/LICENSE)"),
            ("[a](./docs/x.md#b)", f"[a]({REPO}/blob/HEAD/docs/x.md#b)"),
            ('[a](x.md "t")', f'[a]({REPO}/blob/HEAD/x.md "t")'),
            ("![a](img/a.png)", f"![a]({self.RAW}/img/a.png)"),
            ("[![a](a.png)](LICENSE)", f"[![a]({self.RAW}/a.png)]({REPO}/blob/HEAD/LICENSE)"),
            ('<a href="LICENSE"><img src="a.png"></a>',
             f'<a href="{REPO}/blob/HEAD/LICENSE"><img src="{self.RAW}/a.png"></a>'),
            ("[`a`](LICENSE)", f"[`a`]({REPO}/blob/HEAD/LICENSE)"),
            ("[`a[0]`](LICENSE) [`--b [c]`](d)",
             f"[`a[0]`]({REPO}/blob/HEAD/LICENSE) [`--b [c]`]({REPO}/blob/HEAD/d)"),
            ("[ ] [a](LICENSE)", f"[ ] [a]({REPO}/blob/HEAD/LICENSE)"),
            ("`x` then [a](LICENSE)", f"`x` then [a]({REPO}/blob/HEAD/LICENSE)"),
            ("[a]: LICENSE", f"[a]: {REPO}/blob/HEAD/LICENSE"),
            ("[a](#part) [b](https://x.org/y) [c](mailto:a@example.com)",) * 2,
            ("[a](one) and [b](two)", f"[a]({REPO}/blob/HEAD/one) and [b]({REPO}/blob/HEAD/two)"),
        ):
            with self.subTest(given=given):
                self.assertEqual(hr.home_from(given + "\n", REPO), wanted + "\n")

    def test_inline_code_in_triple_backticks_opens_no_fence(self):
        self.assertEqual(hr.home_from("```x``` runs.\n\n[a](LICENSE)\n\n## License\n", REPO),
                         f"```x``` runs.\n\n[a]({REPO}/blob/HEAD/LICENSE)\n")

    def test_a_link_or_code_may_wrap_onto_the_next_line(self):
        for text, want in (
                ("See the [setup\nguide](docs/a.md).", f"See the [setup\nguide]({REPO}/blob/HEAD/docs/a.md)."),
                ("`code\n[x](docs/a.md)` [y](docs/b.md)", f"`code\n[x](docs/a.md)` [y]({REPO}/blob/HEAD/docs/b.md)"),
                ("- a ` b\n- [x](docs/a.md) ` c", f"- a ` b\n- [x]({REPO}/blob/HEAD/docs/a.md) ` c"),
                ("a ` b\n\n[x](docs/a.md) ` c", f"a ` b\n\n[x]({REPO}/blob/HEAD/docs/a.md) ` c")):
            with self.subTest(text=text):
                self.assertEqual(hr.home_from(text + "\n", REPO), want + "\n")

    def test_code_is_left_as_written(self):
        text = "```md\n[a](LICENSE)\n## License\n```\n\nUse `[a](LICENSE)`, ``<img src=\"a.png\"> ` `` or `[a]: b` here.\n"
        self.assertEqual(hr.home_from(text, REPO), text)


if __name__ == "__main__":
    unittest.main()
