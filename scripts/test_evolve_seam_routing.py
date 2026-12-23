#!/usr/bin/env python3
"""evolve.py: the core round trips through the storage seam (V5-14,
agentm-memory-index.md / agentm-memory-system.md), and what an evolution
carries over from the old card (task 242).

Run directly:
    cd scripts && python3 -m unittest test_evolve_seam_routing
"""
from __future__ import annotations

import contextlib
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
_SKILL_SCRIPTS = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
if str(_SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SKILL_SCRIPTS))

import yaml  # noqa: E402

import card_shape  # noqa: E402
import evolve  # noqa: E402
import fingerprint  # noqa: E402
import save  # noqa: E402


class TestEvolveInPlace(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self._tmp.name) / "vault"
        self.vault.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def test_in_place_evolve_archives_old_and_writes_new(self):
        original = save.save_entry(self.vault, "reference", "my-note", "original body", group="memory")
        new_path, archive_path = evolve.evolve_entry(
            self.vault, original, "evolved body", "testing the seam-routed write path",
        )
        self.assertEqual(new_path, original)
        self.assertTrue(archive_path.is_file())
        new_content = new_path.read_text(encoding="utf-8")
        self.assertIn("evolved body", new_content)
        self.assertIn("status: active", new_content)
        archive_content = archive_path.read_text(encoding="utf-8")
        self.assertIn("original body", archive_content)
        self.assertIn("lifecycle: superseded", archive_content)
        self.assertIn("superseded_by:", archive_content)
        # Task 204: the archived copy's status says superseded too.
        self.assertIn("status: superseded", archive_content)
        self.assertNotIn("status: active", archive_content)

    def test_renamed_evolve_writes_new_slug_and_removes_old(self):
        original = save.save_entry(self.vault, "reference", "old-slug", "original body", group="memory")
        new_path, archive_path = evolve.evolve_entry(
            self.vault, original, "evolved body", "renaming", new_slug="new-slug",
        )
        self.assertTrue(new_path.is_file())
        self.assertEqual(new_path.stem, "new-slug")
        self.assertFalse(original.is_file(), "old path should be unlinked after a renamed evolve")
        self.assertTrue(archive_path.is_file())

    def test_evolved_entry_bytes_are_lf_only(self):
        """The seam-routed write must preserve the same LF-only, byte-exact
        guarantee atomic_write always gave — no accidental newline
        translation introduced by the DeviceLocalBackend indirection."""
        original = save.save_entry(self.vault, "reference", "my-note", "line one\nline two", group="memory")
        new_path, _ = evolve.evolve_entry(self.vault, original, "line a\nline b", "reason")
        raw = new_path.read_bytes()
        self.assertNotIn(b"\r\n", raw)


# A card with one of everything evolve must not lose: the card's own fields, a
# quoted link, a list over several lines, a hold on its lifecycle, enrichment
# stamps, and a field no script here names.
CARD = """---
title: "Colons: and a # in a title"
type: convention
summary: "One line."
importance: 7
status: active
lifecycle: pinned
lifecycle_since: 2026-08-01
filing_confidence: high
source: conversation
trust: trusted
created: 2026-08-01
updated: 2026-08-02
tags: [a-tag, b-tag]
related: ["[[another-card]]"]
supersedes:
  - "[[an-older-card]]"
project: agentm
people:
  - Jane Doe
house_note: 'kept: as written'
slug: a-card
confidence: 0.9
enriched_by: enrich/1+prompt/x
enriched_at: "2026-09-12T09:00:00Z"
fingerprint: {fingerprint}
aliases: ["one, two", three]
---

The old body.
"""


def _fields(text: str) -> dict:
    return yaml.safe_load(text.split("---\n")[1])


def _keys(text: str) -> list:
    return [line.split(":")[0] for line in text.split("---\n")[1].splitlines()
            if line[:1].isalpha()]


class TestEvolveKeepsTheCard(unittest.TestCase):
    CHANGED = {"created", "updated", "supersedes", "fingerprint"}
    REASON = 'the "old" rule: wrong since #12\nand a second line'

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "agent"
        self.card = self.root / "memory" / "semantic" / "a-card.md"
        self.card.parent.mkdir(parents=True)
        self.original = CARD.format(fingerprint=fingerprint.compute_fingerprint("The old body.\n"))
        self.card.write_text(self.original, encoding="utf-8")

    def assert_kept(self, new_text: str, changed: set):
        old, new = _fields(self.original), _fields(new_text)
        self.assertEqual(sorted(new), sorted(old))
        for key in old:
            if key not in changed:
                self.assertEqual(new[key], old[key], key)
        # As written, not only as parsed.
        for line in ('related: ["[[another-card]]"]', "  - Jane Doe", "house_note: 'kept: as written'",
                     'aliases: ["one, two", three]', 'enriched_at: "2026-09-12T09:00:00Z"'):
            self.assertIn(line + "\n", new_text)
        self.assertEqual(len(_keys(new_text)), len(set(_keys(new_text))))

    def test_in_place_keeps_every_field(self):
        new_path, archive_path = evolve.evolve_entry(self.root, self.card, "The new body.", self.REASON)
        text = new_path.read_text(encoding="utf-8")
        self.assert_kept(text, self.CHANGED)
        new = _fields(text)
        self.assertEqual(str(new["created"]), evolve._today_iso())
        self.assertEqual(str(new["updated"]), evolve._today_iso())
        self.assertIn(archive_path.name[:-3], new["supersedes"])
        self.assertNotIn("an-older-card", text)
        self.assertEqual(new["fingerprint"], fingerprint.compute_fingerprint("The new body."))
        self.assertTrue(text.endswith("---\n\nThe new body.\n"))

    def test_renamed_keeps_every_field_but_the_slug(self):
        new_path, _ = evolve.evolve_entry(self.root, self.card, "The new body.", self.REASON, new_slug="b-card")
        text = new_path.read_text(encoding="utf-8")
        self.assert_kept(text, self.CHANGED | {"slug"})
        self.assertEqual(_fields(text)["slug"], "b-card")

    def test_a_fingerprint_that_is_not_the_old_texts_hash_is_kept(self):
        self.original = CARD.format(fingerprint="the-callers-own")
        self.card.write_text(self.original, encoding="utf-8")
        new_path, _ = evolve.evolve_entry(self.root, self.card, "The new body.", self.REASON)
        self.assert_kept(new_path.read_text(encoding="utf-8"), self.CHANGED - {"fingerprint"})

    def test_the_archived_copy_is_the_old_card_marked_superseded(self):
        _, archive_path = evolve.evolve_entry(self.root, self.card, "The new body.", self.REASON)
        self.assertEqual(archive_path, self.root / "archive" / "memory" / "semantic"
                         / f"a-card.md.{evolve._today_compact()}.md")
        text = archive_path.read_text(encoding="utf-8")
        old, archived = _fields(self.original), _fields(text)
        marks = {"status", "lifecycle", "lifecycle_since"}
        self.assertEqual(set(archived) - set(old), {"superseded_by", "superseded_at", "superseded_reason"})
        for key in set(old) - marks:
            self.assertEqual(archived[key], old[key], key)
        self.assertEqual((archived["status"], archived["lifecycle"]), ("superseded", "superseded"))
        self.assertEqual(archived["superseded_reason"], self.REASON)
        self.assertEqual(len(_keys(text)), len(set(_keys(text))))
        self.assertTrue(text.endswith("---\n\nThe old body.\n"))

    def test_both_notes_stay_in_the_cards_order_when_a_key_is_new(self):
        block = 'supersedes:\n  - "[[an-older-card]]"\n'
        self.assertIn(block, self.original)
        self.card.write_text(self.original.replace(block, "").replace("slug: a-card\n", ""), encoding="utf-8")
        for path in evolve.evolve_entry(self.root, self.card, "The new body.", self.REASON, new_slug="b-card"):
            text = path.read_text(encoding="utf-8")
            self.assertEqual(card_shape.order_findings(card_shape.keys(text)), [], path.name)

    def test_a_field_agentm_would_not_write_survives_beside_one_that_changes(self):
        # Each sits right after a key evolve sets, where it was read as part of it.
        for after in ("status", "lifecycle", "lifecycle_since", "created", "updated", "slug", "fingerprint"):
            for field, key in (("reviewed by: Jane", "reviewed by"), ("my.key: 1", "my.key"),
                               ("caf\u00e9: yes please", "caf\u00e9"), ('"a quoted key": [x, y]', "a quoted key")):
                with self.subTest(after=after, key=key):
                    text = re.sub(rf"(?m)^{after}: .*\n", lambda m: m.group(0) + field + "\n", self.original, count=1)
                    self.assertNotEqual(text, self.original)
                    self.card.write_text(text, encoding="utf-8")
                    want = _fields(text)[key]
                    for path in evolve.evolve_entry(self.root, self.card, "The new body.", self.REASON):
                        self.assertEqual(_fields(path.read_text(encoding="utf-8")).get(key), want, path.name)

    def test_frontmatter_whose_fields_cannot_be_kept_is_refused(self):
        # Every field on one line: setting one would take the others with it.
        self.original = "---\n{status: active, type: fix, note: kept}\n---\n\nThe old body.\n"
        self.card.write_text(self.original, encoding="utf-8")
        self.before = list(self.root.rglob("*.md"))
        with self.assertRaises(ValueError):
            evolve.evolve_entry(self.root, self.card, "The new body.", self.REASON)
        self.assert_nothing_written()

    def test_an_empty_tag_list_is_left_out(self):
        self.card.write_text(self.original.replace("tags: [a-tag, b-tag]", "tags: []"), encoding="utf-8")
        for path in evolve.evolve_entry(self.root, self.card, "The new body.", self.REASON):
            self.assertNotIn("tags", _fields(path.read_text(encoding="utf-8")), path.name)

    def while_waiting(self, act):
        """evolve's lock, held by another session that does `act` before letting go."""
        real = evolve.vault_mutex

        @contextlib.contextmanager
        def held(vault):
            act()
            with real(vault):
                yield
        return mock.patch.object(evolve, "vault_mutex", held)

    def test_what_another_session_saved_while_it_waited_is_kept(self):
        def edit():
            self.card.write_text(self.original.replace("importance: 7", "importance: 9"), encoding="utf-8")
        with self.while_waiting(edit):
            new_path, _ = evolve.evolve_entry(self.root, self.card, "The new body.", self.REASON)
        self.assertEqual(_fields(new_path.read_text(encoding="utf-8"))["importance"], 9)

    def test_a_name_another_session_took_while_it_waited_is_refused(self):
        other = self.card.with_name("b-card.md")
        with self.while_waiting(lambda: other.write_text("another card\n", encoding="utf-8")):
            with self.assertRaises(FileExistsError):
                evolve.evolve_entry(self.root, self.card, "The new body.", self.REASON, new_slug="b-card")
        self.assertEqual(other.read_text(encoding="utf-8"), "another card\n")
        self.assertEqual(self.card.read_text(encoding="utf-8"), self.original)

    def assert_nothing_written(self):
        self.assertEqual([p for p in self.root.rglob("*.md")], self.before)
        self.assertEqual(self.card.read_text(encoding="utf-8"), self.original)

    def test_a_card_that_is_not_active_is_refused(self):
        self.original = self.original.replace("status: active", "status: unfiled")
        self.card.write_text(self.original, encoding="utf-8")
        self.before = list(self.root.rglob("*.md"))
        with self.assertRaises(ValueError):
            evolve.evolve_entry(self.root, self.card, "The new body.", self.REASON)
        self.assert_nothing_written()

    def test_a_rename_onto_another_card_is_refused(self):
        other = self.card.with_name("b-card.md")
        other.write_text("another card\n", encoding="utf-8")
        self.before = list(self.root.rglob("*.md"))
        with self.assertRaises(FileExistsError):
            evolve.evolve_entry(self.root, self.card, "The new body.", self.REASON, new_slug="b-card")
        self.assert_nothing_written()
        self.assertEqual(other.read_text(encoding="utf-8"), "another card\n")


if __name__ == "__main__":
    unittest.main()
