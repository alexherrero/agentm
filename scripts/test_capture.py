#!/usr/bin/env python3
"""Unit tests for harness/skills/memory/scripts/capture.py — the front door
that files a capture at its class directory as an `unfiled` note (filing v2,
the write path; originally the staging-only writer of capture-front-door
plan task 2)."""
from __future__ import annotations

import concurrent.futures
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
_SKILL_SCRIPTS = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
if str(_SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SKILL_SCRIPTS))

import capture as cap  # noqa: E402

_NOW = datetime(2026, 7, 18, 12, 0, 0, tzinfo=timezone.utc)


class CaptureBasicsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_capture_kind_writes_note(self) -> None:
        result = cap.capture(self.vault, "a thought worth keeping", kind="capture", now=_NOW)
        self.assertTrue(result.success)
        self.assertTrue(result.path.is_file())
        content = result.path.read_text(encoding="utf-8")
        self.assertIn("status: unfiled", content)
        self.assertIn("filing_confidence: low", content)
        self.assertIn("source: operator-direct", content)
        # `captured` folds into `created` (agentm-vault § The card): the capture's
        # instant is the day the note came into existence, in the one field.
        self.assertIn("created: 2026-07-18T12:00:00", content)
        self.assertNotIn("captured:", content)
        self.assertIn("a thought worth keeping", content)

    def test_idea_kind_writes_note(self) -> None:
        result = cap.capture(self.vault, "an idea worth keeping", kind="idea", now=_NOW)
        self.assertTrue(result.success)
        content = result.path.read_text(encoding="utf-8")
        self.assertIn("type: idea", content)
        self.assertIn("status: unfiled", content)

    def test_unknown_kind_fails_explicitly(self) -> None:
        result = cap.capture(self.vault, "x", kind="bogus", now=_NOW)
        self.assertFalse(result.success)
        self.assertIsNone(result.path)
        self.assertIn("unknown kind", result.error)

    def test_empty_content_fails_explicitly(self) -> None:
        result = cap.capture(self.vault, "   ", now=_NOW)
        self.assertFalse(result.success)
        self.assertIn("non-empty", result.error)

    def test_nonexistent_vault_fails_explicitly(self) -> None:
        result = cap.capture(self.vault / "does-not-exist", "x", now=_NOW)
        self.assertFalse(result.success)
        self.assertIn("does not exist", result.error)

    def test_files_at_the_class_directory_never_a_staging_dir(self) -> None:
        # The contract routes the default type to a class; the capture lands
        # there marked unfiled, and no staging directory comes into being.
        result = cap.capture(self.vault, "x", now=_NOW)
        self.assertTrue(result.success)
        rel = result.path.relative_to(self.vault).as_posix()
        self.assertTrue(rel.startswith("memory/") and rel.count("/") == 2, rel)
        self.assertNotIn("_inbox", rel)
        self.assertFalse((self.vault / "memory" / "_inbox").exists())

    def test_optional_fields_written_when_provided(self) -> None:
        result = cap.capture(
            self.vault, "x", source="cli", surface="desktop", tags=["a", "b"],
            instructions="add to my ideas ledger", source_url="https://example.com/article",
            now=_NOW,
        )
        content = result.path.read_text(encoding="utf-8")
        self.assertIn("via: cli", content)
        self.assertIn("surface: desktop", content)
        self.assertIn("tags: [a, b]", content)
        self.assertIn("source_url: https://example.com/article", content)
        self.assertIn("instructions:", content)
        self.assertIn("add to my ideas ledger", content)

    def test_optional_fields_omitted_when_absent(self) -> None:
        result = cap.capture(self.vault, "x", now=_NOW)
        content = result.path.read_text(encoding="utf-8")
        self.assertIn("source: operator-direct", content)  # the transport is always stamped
        self.assertNotIn("via:", content)
        self.assertNotIn("tags:", content)  # an empty tag list is omitted, never written (the card)
        self.assertNotIn("surface:", content)
        self.assertNotIn("source_url:", content)
        self.assertNotIn("instructions:", content)

    def test_write_failure_returns_explicit_error_not_silent(self) -> None:
        with mock.patch("filing_engine.apply", side_effect=OSError("disk full")):
            result = cap.capture(self.vault, "x", now=_NOW)
        self.assertFalse(result.success)
        self.assertIn("disk full", result.error)


class SlugCollisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_explicit_slug_collision_grows_a_name(self) -> None:
        r1 = cap.capture(self.vault, "first", slug="my-slug", now=_NOW)
        r2 = cap.capture(self.vault, "second", slug="my-slug", now=_NOW)
        self.assertTrue(r1.success)
        self.assertTrue(r2.success)
        self.assertNotEqual(r1.path, r2.path)
        # The collision rule (agentm-vault § The card): the second note keeps
        # its slug and grows it by the next meaningful word of its own text —
        # never a `~dup` or `-2` counter.
        self.assertEqual(r2.slug, "my-slug-second")
        # Both files survive with their own distinct content.
        self.assertIn("first", r1.path.read_text(encoding="utf-8"))
        self.assertIn("second", r2.path.read_text(encoding="utf-8"))

    def test_three_way_collision_names_each_note_by_its_text(self) -> None:
        r1 = cap.capture(self.vault, "alpha note", slug="dup", now=_NOW)
        r2 = cap.capture(self.vault, "bravo note", slug="dup", now=_NOW)
        r3 = cap.capture(self.vault, "charlie note", slug="dup", now=_NOW)
        self.assertEqual({r1.slug, r2.slug, r3.slug}, {"dup", "dup-bravo", "dup-charlie"})


class ConcurrencyTests(unittest.TestCase):
    # capture()'s lock is per-vault, not per-slug, so every writer below --
    # distinct-slug or same-slug -- queues on the one mutex. 20 writers on
    # an 8-worker pool means up to ~2.5 writers deep behind the lock at
    # once; on a slow CI runner (observed on windows-latest) that queueing
    # can outrun vault_mutex's 10s default acquisition timeout even though
    # no writer is actually stuck -- a false-negative LockTimeout, not a
    # correctness failure. A generous per-test timeout gives slow runners
    # headroom without touching the lock's real-world default (still 10s
    # for every other caller) or diluting the contention these tests exist
    # to exercise.
    _LOCK_TIMEOUT = 60.0

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_concurrent_writes_do_not_corrupt_files(self) -> None:
        # Distinct slugs, concurrent writers -- each atomic_write call is
        # independent (temp-in-same-dir + fsync + rename), so no shared
        # mutex is needed for CORRECTNESS on non-colliding targets. Confirms
        # no torn writes. (capture()'s lock is still per-vault in practice --
        # see _LOCK_TIMEOUT above -- so these writers do serialize on it.)
        def _write(i):
            return cap.capture(self.vault, f"content-{i}", slug=f"slug-{i}", now=_NOW, lock_timeout=self._LOCK_TIMEOUT)

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            results = list(ex.map(_write, range(20)))

        self.assertTrue(all(r.success for r in results))
        for i, r in enumerate(results):
            content = r.path.read_text(encoding="utf-8")
            self.assertIn(f"content-{i}", content)
            self.assertTrue(content.startswith("---\n"))
            self.assertIn("\n---\n", content[3:])

    def test_concurrent_writes_same_slug_never_clobber(self) -> None:
        # Same slug, concurrent writers -- this is the TOCTOU case a
        # retroactive /review caught before release: without a lock held
        # across resolve+write, two callers can both observe the target as
        # free and the second's atomic_write silently overwrites the
        # first's file (both report success, one candidate is gone with no
        # error anywhere). Every writer must survive with distinct content.
        def _write(i):
            return cap.capture(self.vault, f"content-{i}", slug="same-slug", now=_NOW, lock_timeout=self._LOCK_TIMEOUT)

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            results = list(ex.map(_write, range(20)))

        self.assertTrue(all(r.success for r in results))
        paths = {r.path for r in results}
        self.assertEqual(len(paths), 20, "every writer must land on a distinct path")
        seen_contents = set()
        for i, r in enumerate(results):
            content = r.path.read_text(encoding="utf-8")
            seen_contents.add(content)
        self.assertEqual(len(seen_contents), 20, "no file's content was overwritten by another writer")



class SameSourceUpdatesItsNoteTests(unittest.TestCase):
    """The same outside source updates its note (agentm-vault § Capture,
    amended 2026-09-28): the same source and title, captured again, rewrite the
    card in place; a different source, a different title, a session id and a
    superseded card each get a new file."""

    URL = "https://example.com/always-on-agent"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.vault = Path(self._tmp.name)

    def _files(self):
        return sorted(p for p in (self.vault / "memory").rglob("*.md"))

    def test_the_same_source_id_captured_again_updates_the_note(self) -> None:
        first = cap.capture(self.vault, "The retention thread\nThe first reading.", source_id="gmail:thread-1234",
                            why="kept for the ruling", now=_NOW)
        self.assertTrue(first.success, first.error)
        text = first.path.read_text(encoding="utf-8")
        self.assertIn("source_id: gmail:thread-1234\n", text)
        first.path.write_text(text.replace("slug: ", "importance: 9\nslug: ", 1), encoding="utf-8")
        files = self._files()
        again = cap.capture(self.vault, "The retention thread\nRead again after the last reply.",
                            source_id="gmail:thread-1234", now=_NOW)
        self.assertTrue(again.success, again.error)
        self.assertTrue(again.updated)
        self.assertEqual(again.path, first.path)
        self.assertEqual(self._files(), files, "an update in place creates no file")
        text = again.path.read_text(encoding="utf-8")
        self.assertIn("Read again after the last reply.", text)
        self.assertNotIn("The first reading.", text)
        self.assertIn("importance: 9\n", text, "the operator's importance is kept")
        self.assertIn('why: "kept for the ruling"\n', text, "a field the new capture lacks is kept as written")
        import card_shape
        self.assertEqual(card_shape.reorder(text), text, "the card stays in the card's order")

    def test_the_same_page_captured_again_updates_the_note(self) -> None:
        first = cap.capture(self.vault, "Always-on memory agent\nv1", source_url=self.URL, now=_NOW)
        again = cap.capture(self.vault, "Always-on memory agent\nv2", source_url=self.URL, now=_NOW)
        self.assertTrue(again.updated)
        self.assertEqual(again.path, first.path)
        self.assertEqual(len(self._files()), 1)

    def test_an_exact_resend_is_still_a_reinforcement(self) -> None:
        first = cap.capture(self.vault, "Always-on memory agent\nv1", source_url=self.URL, now=_NOW)
        again = cap.capture(self.vault, "Always-on memory agent\nv1", source_url=self.URL, now=_NOW)
        self.assertTrue(again.deduplicated)
        self.assertFalse(again.updated)
        self.assertEqual(again.path, first.path)

    def test_a_different_source_or_title_files_a_new_note(self) -> None:
        a = cap.capture(self.vault, "The retention thread\nOne.", source_id="gmail:thread-1", now=_NOW)
        b = cap.capture(self.vault, "The retention thread\nTwo.", source_id="gmail:thread-2", now=_NOW)
        c = cap.capture(self.vault, "A fact from the same thread\nThree.", source_id="gmail:thread-1", now=_NOW)
        self.assertFalse(b.updated or c.updated)
        self.assertEqual(len({a.path, b.path, c.path}), 3)

    def test_a_session_id_is_no_source_identity(self) -> None:
        a = cap.capture(self.vault, "Same title\nOne.", source_id="session:9b9d740e", now=_NOW)
        b = cap.capture(self.vault, "Same title\nTwo.", source_id="session:9b9d740e", now=_NOW)
        self.assertFalse(b.updated)
        self.assertNotEqual(a.path, b.path)
        self.assertNotIn("source_id:", a.path.read_text(encoding="utf-8"))

    def test_a_superseded_card_is_never_updated(self) -> None:
        a = cap.capture(self.vault, "The page\nOld.", source_url=self.URL, now=_NOW)
        a.path.write_text(a.path.read_text(encoding="utf-8").replace("lifecycle: active", "lifecycle: superseded"),
                          encoding="utf-8")
        b = cap.capture(self.vault, "The page\nNew.", source_url=self.URL, now=_NOW)
        self.assertFalse(b.updated)
        self.assertNotEqual(a.path, b.path)

    def test_an_update_carries_the_callers_project_and_instructions(self) -> None:
        import card_shape
        first = cap.capture(self.vault, "The page\nv1", source_url=self.URL, project="old-project",
                            instructions="file it under reading", now=_NOW)
        said = 'add to my ideas: "the ledger", now'
        again = cap.capture(self.vault, "The page\nv2", source_url=self.URL, project="new-project",
                            instructions=said, now=_NOW)
        self.assertTrue(again.updated, again.error)
        self.assertEqual(again.path, first.path)
        entries, _ = card_shape.split_note(again.path.read_text(encoding="utf-8"))
        self.assertEqual(card_shape.scalar(card_shape.raw_value(entries, "project")), "new-project")
        self.assertEqual(card_shape.scalar(card_shape.raw_value(entries, "instructions")), said)
        # Quoted as the writer quotes them on a new card.
        fresh = cap.capture(self.vault, "Another page\nv1", source_url=self.URL + "/2", project="new-project",
                            instructions=said, now=_NOW)
        new_entries, _ = card_shape.split_note(fresh.path.read_text(encoding="utf-8"))
        for key in ("project", "instructions"):
            self.assertEqual(card_shape.raw_value(entries, key), card_shape.raw_value(new_entries, key))

    def test_an_update_that_gives_neither_keeps_the_cards_own(self) -> None:
        first = cap.capture(self.vault, "The page\nv1", source_url=self.URL, project="old-project",
                            instructions="file it under reading", now=_NOW)
        again = cap.capture(self.vault, "The page\nv2", source_url=self.URL, now=_NOW)
        self.assertTrue(again.updated, again.error)
        text = first.path.read_text(encoding="utf-8")
        self.assertIn("v2", text)
        self.assertIn("project: old-project\n", text)
        self.assertIn('instructions: "file it under reading"\n', text)

    def test_a_first_line_with_no_slug_matches_no_card(self) -> None:
        for n, (had, said) in enumerate((("```", "***"), ("日本語のメモ", "別のメモ"))):
            url = f"{self.URL}/{n}"
            first = cap.capture(self.vault, f"{had}\nThe first card.", source_url=url, now=_NOW)
            before = first.path.read_text(encoding="utf-8")
            again = cap.capture(self.vault, f"{said}\nSomething else entirely.", source_url=url, now=_NOW)
            self.assertTrue(again.success, again.error)
            self.assertFalse(again.updated, said)
            self.assertEqual(first.path.read_text(encoding="utf-8"), before)

class NoFieldAddsALineTests(unittest.TestCase):
    """A line break of any kind in a field a caller fills in never adds a line
    to a card's frontmatter."""

    BREAKS = ("\n", "\r", "\r\n", "\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029")
    FIELDS = {"why": "alpha", "source": "alpha", "surface": "alpha", "transport": "alpha", "project": "alpha",
              "instructions": "alpha", "source_url": "https://example.com/alpha", "source_id": "gmail:alpha",
              "tags": "alpha", "type_hint": "reference", "slug": "alpha"}
    URL = "https://example.com/p"

    def _cases(self):
        # One value holds every line break, so one save per field covers them
        # all, and a single character that gets through adds a line.
        row = "".join(self.BREAKS)
        for field, value in self.FIELDS.items():
            # (where, what the caller says, the same without the line breaks)
            yield (field, "middle", value + "".join(brk + "planted: yes" for brk in self.BREAKS),
                   value + " planted: yes" * len(self.BREAKS))
            # Without a colon too: an update quotes a value that has one, which
            # escapes most of these characters whether or not the code does.
            yield (field, "middle, no colon", value + "".join(brk + "planted" for brk in self.BREAKS),
                   value + " planted" * len(self.BREAKS))
            yield field, "end", value + row, value
            yield field, "twice at the end", value + row + row, value

    def _save(self, field, said, *, kind, update):
        """The card's frontmatter after the save, or None when it is refused."""
        with tempfile.TemporaryDirectory() as tmp:
            kwargs = {"source_url": self.URL, "now": _NOW}
            given = [said] if field == "tags" else said
            if update:
                # The address and the id are what the card is found by, so the
                # first save carries them too.
                if field in ("source_url", "source_id"):
                    kwargs[field] = given
                first = cap.capture(tmp, "The page\nv1", **kwargs)
                self.assertTrue(first.success, first.error)
            kwargs[field] = given
            result = cap.capture(tmp, "The page\nv2", kind=kind, **kwargs)
            if not result.success:
                return None
            # A transport or type of the caller's own may file a second card.
            if update and field not in ("type_hint",):
                self.assertTrue(result.updated, f"{field} {said!r}: the card was not found")
            return self._front(result.path)

    def _front(self, path):
        text = path.read_bytes().decode("utf-8")
        self.assertTrue(text.startswith("---\n"), text)
        return text[4:].split("\n---\n", 1)[0]

    def _check(self, got, want, label):
        self.assertEqual(len(got.splitlines()), len(want.splitlines()), f"{label}: {got!r}")
        for line in got.split("\n") + got.splitlines():
            self.assertFalse(line.startswith("planted"), f"{label}: {got!r}")

    def _run(self, *, kind, update):
        for field, where, broken, clean in self._cases():
            with self.subTest(field=field, said=broken):
                got = self._save(field, broken, kind=kind, update=update)
                if got is None:
                    self.assertIn(field, ("tags", "type_hint"), "only a checked field is refused")
                    continue
                want = self._save(field, clean, kind=kind, update=update)
                if want is None:
                    want = self._save(field, self.FIELDS[field], kind=kind, update=update)
                self._check(got, want, f"{field} {where}")

    def test_on_a_new_card(self) -> None:
        self._run(kind="capture", update=False)

    def test_on_an_updated_card(self) -> None:
        self._run(kind="capture", update=True)

    def test_on_a_new_idea_card(self) -> None:
        self._run(kind="idea", update=False)

    def test_in_a_direct_update(self) -> None:
        for field, where, broken, clean in self._cases():
            if field not in ("why", "tags", "project", "instructions", "source_url", "source_id"):
                continue
            with self.subTest(field=field, said=broken):
                fronts = []
                for said in (broken, clean):
                    with tempfile.TemporaryDirectory() as tmp:
                        found = {"source_url": self.URL}
                        if field in ("source_url", "source_id"):
                            found[field] = said
                        first = cap.capture(tmp, "The page\nv1", now=_NOW, **found)
                        self.assertTrue(first.success, first.error)
                        given = {**found, field: [said] if field == "tags" else said}
                        path = cap.update_same_source(Path(tmp), "The page\nv2", title="The page", now=_NOW,
                                                      **given)
                        self.assertEqual(path, first.path)
                        fronts.append(self._front(path))
                self._check(fronts[0], fronts[1], f"{field} {where}")

    def test_project_and_instructions_keep_the_callers_words(self) -> None:
        import card_shape
        said = "file it\u2028under\nreading"
        with tempfile.TemporaryDirectory() as tmp:
            for text, ends in (("The page\nv1", "\n"), ("The page\nv2", "\r\n\u2028")):
                result = cap.capture(tmp, text, source_url=self.URL, project=said + ends,
                                     instructions=said + ends, now=_NOW)
                entries, _ = card_shape.split_note(result.path.read_text(encoding="utf-8"))
                for key in ("project", "instructions"):
                    self.assertEqual(card_shape.scalar(card_shape.raw_value(entries, key)), said)

    def test_a_tag_that_is_not_kebab_case_is_still_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = cap.capture(tmp, "x", tags=["alpha\nbravo"], now=_NOW)
            self.assertFalse(result.success)
            self.assertEqual(list(Path(tmp).rglob("*.md")), [])

    def test_a_tag_ending_in_a_newline_is_refused(self) -> None:
        # On its own: a value holding every break is refused for the others.
        with tempfile.TemporaryDirectory() as tmp:
            result = cap.capture(tmp, "x", tags=["alpha\n"], now=_NOW)
            self.assertFalse(result.success)
            self.assertEqual(list(Path(tmp).rglob("*.md")), [])


if __name__ == "__main__":
    unittest.main()
