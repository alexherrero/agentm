"""wiki_config.py: how a repo's wiki/wiki.json is read.

Run: python3 scripts/test_wiki_config.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import wiki_config as wc

SIX = {"how-to", "reference", "architecture", "designs", "explanation", "operational"}


class WikiConfigTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.wiki = Path(self._tmp.name)

    def _write(self, data) -> None:
        text = data if isinstance(data, str) else json.dumps(data)
        (self.wiki / "wiki.json").write_text(text, encoding="utf-8")

    def test_no_file_and_no_folders_key_mean_the_usual_layout(self):
        for data in (None, {}):
            with self.subTest(data=data):
                if data is not None:
                    self._write(data)
                self.assertIsNone(wc.folders(self.wiki))
                self.assertEqual(set(wc.folder_modes(self.wiki)), SIX | {"internals"})
                self.assertEqual(wc.unpublished(self.wiki), ())

    def test_declared_folders_keep_order_audience_and_mode(self):
        self._write({"folders": {
            "how-to": "user", "contributing": {"audience": "contributor", "mode": "how-to"},
            "notes": "contributor", "internals": "unpublished"}})
        self.assertEqual(wc.folders(self.wiki), (
            wc.Folder("how-to", "user", "how-to"),
            wc.Folder("contributing", "contributor", "how-to"),
            wc.Folder("notes", "contributor", "explanation"),
            wc.Folder("internals", "unpublished", "explanation")))
        self.assertEqual(wc.unpublished(self.wiki), ("internals",))

    def test_the_command_line_list_wins_even_when_empty(self):
        self._write({"folders": {"designs": "unpublished"}})
        self.assertEqual(wc.unpublished(self.wiki, "internals/, notes"), ("internals", "notes"))
        self.assertEqual(wc.unpublished(self.wiki, ""), ())
        for bad in ("/", "designs,//", "../designs", "a/b"):
            with self.subTest(bad=bad), self.assertRaises(wc.ConfigError):
                wc.unpublished(self.wiki, bad)

    def test_what_cannot_be_used_is_refused(self):
        bad = ["{nope", "[]", {"folder": {}}, {"folders": {}}, {"folders": ["designs"]},
               {"folders": {"..": "unpublished"}}, {"folders": {"a/b": "user"}},
               {"folders": {"": "user"}}, {"folders": {".git": "unpublished"}},
               {"folders": {"designs": "hidden"}}, {"folders": {"designs": None}},
               {"folders": {"designs": {"mode": "how-to"}}},
               {"folders": {"designs": {"audience": "user", "mode": "essay"}}},
               {"folders": {"designs": {"audience": "user", "note": "x"}}}]
        for data in bad:
            with self.subTest(data=data):
                self._write(data)
                with self.assertRaises(wc.ConfigError):
                    wc.unpublished(self.wiki)
                with self.assertRaises(wc.ConfigError):  # the flag does not hide it
                    wc.unpublished(self.wiki, "designs")

    def test_an_unhashable_audience_or_mode_is_refused_too(self):
        for value in ({"audience": ["user"]}, {"audience": "user", "mode": ["how-to"]}):
            self._write({"folders": {"designs": value}})
            with self.assertRaises(wc.ConfigError):
                wc.folders(self.wiki)

    def test_the_two_scripts_find_the_reader_when_loaded_by_path(self):
        code = ("import importlib.util as u, sys; s = u.spec_from_file_location('m', sys.argv[1]); "
                "m = u.module_from_spec(s); sys.modules['m'] = m; s.loader.exec_module(m)")
        for name in ("check-wiki.py", "wiki_publish_transform.py"):
            script = Path(wc.__file__).with_name(name)
            r = subprocess.run([sys.executable, "-c", code, str(script)], cwd=self.wiki,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
