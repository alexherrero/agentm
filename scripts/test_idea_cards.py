#!/usr/bin/env python3
"""test_idea_cards.py — an idea card in `personal/ideas/`, and the inbox's path
there (agentm-vault part 13).

What "filed as an idea" means, on the operator's rulings of 2026-09-20, and the
tempting violation beside each:

  - the card is `type: idea`, at the operator's group, `active` — not whatever
    the filing contract would route an idea to (`memory/semantic`, `unfiled`);
  - it loses `lifecycle` and `lifecycle_since` and keeps everything else it
    carried, its body byte for byte and its untrusted transport included;
  - an idea filed without a group is refused, not parked;
  - nothing already in the folder is overwritten, and nothing else under
    `personal/` is touched.
"""
from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_TOOLKIT = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
for _p in (str(_HERE), str(_TOOLKIT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import card_shape  # noqa: E402
import idea_cards  # noqa: E402
import inbox_review  # noqa: E402

_SEMANTIC_IDEA = """---
title: Doom NPCs with a local Gemma brain
type: idea
summary: NPCs that act real on 8 GB local.
importance: 6
status: unfiled
lifecycle: dormant
lifecycle_since: 2026-09-11
filing_confidence: low
source: conversation
trust: trusted
created: 2026-06-07
updated: "2026-09-11"
tags: [games, local-llm]
slug: doom-llm-npcs
enriched_by: enrich/1+prompt/5d3a4cca1b02
enriched_at: "2026-09-11T23:55:49Z"
---

Take Doom and give its monsters a brain.

## Added by dreaming (2026-09-11)

The night's own section stays where it was.
"""

_INBOX_CARD = """---
title: Automate the PlayOn recordings
type: reference
summary: Recording by hand is tedious; the library could do it.
why: said while planning the movies library
importance: 5
status: unfiled
trust: untrusted
source: inbox
created: 2026-09-20
updated: 2026-09-20
tags: [movies]
---

We record streaming titles first to get them into the library early.
Look into automating PlayOn so it stops being a chore.
"""


def _body(text: str) -> str:
    return text.split("\n---\n", 1)[1]


def _fields(text: str) -> dict:
    entries, _ = card_shape.split_note(text)
    return {k: card_shape.scalar(card_shape.raw_value(entries, k)) for k, _g in entries if k}


class AsIdeaCardTests(unittest.TestCase):
    def test_a_semantic_card_becomes_an_active_idea_at_its_group(self) -> None:
        out = idea_cards.as_idea_card(_SEMANTIC_IDEA, area="coding", today="2026-09-21")
        f = _fields(out)
        self.assertEqual(f["type"], "idea")
        self.assertEqual(f["area"], "coding")
        self.assertEqual(f["status"], "active")
        self.assertEqual(f["filing_confidence"], "high")
        self.assertEqual(f["updated"], "2026-09-21")
        self.assertNotIn("lifecycle", f)
        self.assertNotIn("lifecycle_since", f)
        self.assertNotIn("dismissed", f)
        # Everything else travels: the title, the provenance, the night's stamps.
        for key in ("title", "summary", "importance", "source", "trust", "created",
                    "tags", "slug", "enriched_by", "enriched_at"):
            self.assertIn(key, f, key)
        self.assertEqual(f["trust"], "trusted")
        # The body, byte for byte — the night's section included.
        self.assertEqual(_body(out), _body(_SEMANTIC_IDEA))
        # And in the card's order, so the gate reading the order is satisfied.
        self.assertEqual(card_shape.order_findings(card_shape.keys(out)), [])

    def test_a_struck_entry_carries_its_dismissal(self) -> None:
        # Task 204: a dismissed idea says so in its status too.
        out = idea_cards.as_idea_card(_SEMANTIC_IDEA, area="home-tech", dismissed="2026-05-24")
        self.assertEqual(_fields(out)["dismissed"], "2026-05-24")
        self.assertEqual(_fields(out)["status"], "dropped")
        self.assertEqual(_fields(idea_cards.as_idea_card(_SEMANTIC_IDEA, area="home-tech"))["status"], "active")

    def test_dismissing_a_card_writes_the_day_and_the_status_together(self) -> None:
        card = idea_cards.as_idea_card(_SEMANTIC_IDEA, area="home-tech")
        out = idea_cards.dismissed_text(card, day="2026-11-13")
        f = _fields(out)
        self.assertEqual((f["dismissed"], f["status"], f["updated"]), ("2026-11-13", "dropped", "2026-11-13"))
        self.assertEqual(_body(out), _body(card))
        self.assertEqual(card_shape.order_findings(card_shape.keys(out)), [])
        with self.assertRaises(ValueError):
            idea_cards.dismissed_text(card, day="13 Nov")
        with self.assertRaises(ValueError):
            idea_cards.dismissed_text("no frontmatter\n", day="2026-11-13")

    def test_the_dismiss_command_changes_one_card_once(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "an-idea.md"
            path.write_text(idea_cards.as_idea_card(_SEMANTIC_IDEA, area="home-tech"), encoding="utf-8")
            self.assertTrue(idea_cards.dismiss(path, day="2026-11-13"))
            self.assertFalse(idea_cards.dismiss(path, day="2026-11-13"))
            self.assertEqual(_fields(path.read_text(encoding="utf-8"))["status"], "dropped")
            self.assertEqual(idea_cards.main(["dismiss", str(Path(d) / "missing.md")]), 2)

    def test_why_and_project_fill_only_an_empty_field(self) -> None:
        out = idea_cards.as_idea_card(_INBOX_CARD, area="home-tech",
                                      why="the operator's reason", project="movies-tv-games")
        f = _fields(out)
        self.assertEqual(f["why"], "said while planning the movies library",
                         "the room's why was replaced by the review's")
        self.assertEqual(f["project"], "movies-tv-games")
        bare = idea_cards.as_idea_card("---\ntitle: t\n---\n\nbody\n", area="coding", why="kept because")
        self.assertEqual(_fields(bare)["why"], "kept because")

    def test_a_group_is_one_lower_case_word(self) -> None:
        for bad in ("", "Home Tech", "home tech", "-home", "home/tech", "HOME"):
            with self.assertRaises(ValueError, msg=bad):
                idea_cards.as_idea_card(_INBOX_CARD, area=bad)
        for good in ("home-tech", "coding", "agentm", "blog", "other", "work2"):
            self.assertEqual(_fields(idea_cards.as_idea_card(_INBOX_CARD, area=good))["area"], good)

    def test_a_dismissal_is_a_day(self) -> None:
        with self.assertRaises(ValueError):
            idea_cards.as_idea_card(_INBOX_CARD, area="coding", dismissed="last spring")

    def test_a_card_with_no_block_gets_one_and_keeps_its_text(self) -> None:
        out = idea_cards.as_idea_card("A thought pasted in by hand.\n", area="other")
        self.assertEqual(_fields(out)["title"], "A thought pasted in by hand.")
        self.assertTrue(out.endswith("\n\nA thought pasted in by hand.\n"), out)


class FileAnIdeaFromTheInboxTests(unittest.TestCase):
    """The live layout: an Obsidian vault with the memory root at `agent/`."""

    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.vault = Path(self._td.name)
        (self.vault / ".obsidian").mkdir()
        self.root = self.vault / "agent"
        self.inbox = self.root / "inbox"
        self.inbox.mkdir(parents=True)
        (self.root / "memory" / "semantic").mkdir(parents=True)
        self.recipe = self.vault / "personal" / "Home" / "stew.md"
        self.recipe.parent.mkdir(parents=True)
        self.recipe.write_text("---\ntitle: Stew\n---\n\nBrown the meat.\n", encoding="utf-8")
        self.recipe_hash = hashlib.sha256(self.recipe.read_bytes()).hexdigest()

    def _drop(self, name: str, text: str) -> Path:
        p = self.inbox / name
        p.write_text(text, encoding="utf-8")
        return p

    def _nothing_else_moved(self) -> None:
        self.assertEqual(hashlib.sha256(self.recipe.read_bytes()).hexdigest(), self.recipe_hash,
                         "a note under personal/Home was written")
        self.assertEqual(list((self.root / "memory" / "semantic").iterdir()), [],
                         "the idea went where the contract routes an idea")

    def test_an_idea_is_filed_into_personal_ideas_under_its_group(self) -> None:
        self._drop("playon.md", _INBOX_CARD)
        out = inbox_review.file_one(self.root, "playon.md", type_hint="idea", area="home-tech")
        self.assertTrue(out["filed"], out["reason"])
        landed = self.vault / "personal" / "ideas" / "playon.md"
        self.assertEqual(Path(out["path"]), landed)
        text = landed.read_text(encoding="utf-8")
        f = _fields(text)
        self.assertEqual((f["type"], f["area"], f["status"], f["filing_confidence"]),
                         ("idea", "home-tech", "active", "high"))
        # The transport's stamps are the card's, and they travel.
        self.assertEqual((f["trust"], f["source"]), ("untrusted", "inbox"))
        self.assertNotIn("lifecycle", f)
        self.assertEqual(_body(text), _body(_INBOX_CARD))
        self.assertFalse((self.inbox / "playon.md").exists(), "the card stayed in the inbox")
        self._nothing_else_moved()

    def test_a_card_that_calls_itself_an_idea_goes_to_personal_ideas_too(self) -> None:
        self._drop("self-typed.md", _INBOX_CARD.replace("type: reference", "type: idea"))
        out = inbox_review.file_one(self.root, "self-typed.md", area="coding")
        self.assertTrue(out["filed"], out["reason"])
        self.assertTrue((self.vault / "personal" / "ideas" / "self-typed.md").is_file())
        self._nothing_else_moved()

    def test_an_idea_without_a_group_is_refused_and_stays_where_it_was(self) -> None:
        card = self._drop("playon.md", _INBOX_CARD)
        before = card.read_bytes()
        out = inbox_review.file_one(self.root, "playon.md", type_hint="idea")
        self.assertFalse(out["filed"])
        self.assertIn("--area", out["reason"])
        self.assertEqual(card.read_bytes(), before)
        self.assertFalse((self.vault / "personal" / "ideas").exists())
        self._nothing_else_moved()

    def test_a_group_on_a_card_that_is_not_an_idea_is_refused(self) -> None:
        card = self._drop("ref.md", _INBOX_CARD)
        out = inbox_review.file_one(self.root, "ref.md", type_hint="reference", area="coding")
        self.assertFalse(out["filed"])
        self.assertTrue(card.exists())

    def test_an_idea_already_in_the_folder_is_never_overwritten(self) -> None:
        existing = self.vault / "personal" / "ideas" / "playon.md"
        existing.parent.mkdir(parents=True)
        existing.write_text("---\ntitle: mine\ntype: idea\narea: blog\n---\n\nMine.\n", encoding="utf-8")
        mine = existing.read_bytes()
        card = self._drop("playon.md", _INBOX_CARD)
        out = inbox_review.file_one(self.root, "playon.md", type_hint="idea", area="home-tech")
        self.assertFalse(out["filed"])
        self.assertIn("never overwritten", out["reason"])
        self.assertEqual(existing.read_bytes(), mine)
        self.assertTrue(card.exists(), "the inbox card was removed without landing")

    def test_the_cli_files_an_idea_with_its_group(self) -> None:
        self._drop("playon.md", _INBOX_CARD)
        rc = inbox_review.main(["--memory-root", str(self.root), "--file", "playon.md",
                                "--type", "idea", "--area", "home-tech"])
        self.assertEqual(rc, 0)
        self.assertTrue((self.vault / "personal" / "ideas" / "playon.md").is_file())



class AnIdeaAddsToItsCardTests(unittest.TestCase):
    """An idea that already has a card adds to it (agentm-vault § Capture,
    amended 2026-09-28): appended under a dated `## Added by capture`, with its
    source, and no semantic note written. A new idea is filed as before."""

    CARD = ("---\ntitle: \"Streaming, but not 4K Blu-ray yet\"\ntype: idea\narea: home-tech\nstatus: active\n"
            "slug: streaming-but-not-4k-bluray-yet\n---\n\nStream the everyday catalogue, keep buying 4K discs "
            "for the films worth the bitrate, and revisit once streaming bitrates catch up.\n")

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.vault = Path(self._tmp.name) / "vault"
        self.root = self.vault / "agent"
        (self.vault / ".obsidian").mkdir(parents=True)
        (self.root / "memory").mkdir(parents=True)
        self.ideas = self.vault / "personal" / "ideas"
        self.ideas.mkdir(parents=True)
        self.card = self.ideas / "streaming-but-not-4k-bluray-yet.md"
        self.card.write_text(self.CARD, encoding="utf-8")

    def _semantic(self):
        return sorted((self.root / "memory").rglob("*.md"))

    def test_an_idea_matching_a_card_is_appended_and_files_nothing(self):
        import capture
        text = ("Stream the everyday catalogue, keep buying 4K discs for the films worth the bitrate, "
                "and revisit once streaming bitrates catch up. Also: the Apple TV handles Dolby Vision now.")
        res = capture.capture(self.root, text, kind="idea", source="cli")
        self.assertTrue(res.success, res.error)
        self.assertTrue(res.appended)
        self.assertEqual(res.path, self.card)
        self.assertEqual(self._semantic(), [], "no semantic note is written for a carded idea")
        after = self.card.read_text(encoding="utf-8")
        self.assertTrue(after.startswith(self.CARD.rstrip("\n")), "nothing above the section changes")
        self.assertIn("\n## Added by capture\n", after)
        self.assertIn("· operator-direct · via cli**", after)
        self.assertIn("Dolby Vision", after)

    def test_the_same_words_twice_are_added_once(self):
        for _ in range(2):
            idea_cards.add_to_matching_card(self.root, "The Apple TV handles Dolby Vision now.",
                                            slug="streaming-but-not-4k-bluray-yet", source="conversation",
                                            day="2026-09-28")
        self.assertEqual(self.card.read_text(encoding="utf-8").count("Dolby Vision"), 1)

    def test_a_second_capture_joins_the_section_and_the_night_s_section_stays(self):
        self.card.write_text(self.CARD + "\n## Added by dreaming\n\nThe night's thought.\n", encoding="utf-8")
        idea_cards.append_capture(self.card, "First addition.", source="conversation", day="2026-09-27")
        idea_cards.append_capture(self.card, "Second addition.", source="conversation", day="2026-09-28")
        text = self.card.read_text(encoding="utf-8")
        self.assertEqual(text.count("## Added by capture"), 1)
        self.assertLess(text.index("First addition."), text.index("Second addition."))
        self.assertIn("## Added by dreaming\n\nThe night's thought.\n", text)

    def test_a_new_idea_lands_in_the_inbox(self):
        # Task 192 (#676): a new idea waits in `agent/inbox/` for review, the
        # words verbatim and its source kept, `unfiled`; never `memory/semantic/`.
        # The Go door's twin is capture.TestANewIdeaLandsInTheInbox.
        import capture
        words = "Drip lines on a timer for the tomato beds this spring."
        res = capture.capture(self.root, words, kind="idea", source="cli")
        self.assertTrue(res.success, res.error)
        self.assertFalse(res.appended)
        self.assertEqual(res.path.parent, self.root / "inbox")
        self.assertEqual(self._semantic(), [], "nothing is written under memory/")
        text = res.path.read_text(encoding="utf-8")
        for line in ("type: idea\n", "status: unfiled\n", "source: operator-direct\n", "via: cli\n"):
            self.assertIn(line, text)
        self.assertIn(words, text)
        self.assertNotIn("Added by capture", self.card.read_text(encoding="utf-8"))
        # Later, so the name it would be given is another one.
        later = datetime.now(timezone.utc) + timedelta(seconds=5)
        again = capture.capture(self.root, words, kind="idea", source="cli", now=later)
        self.assertTrue(again.deduplicated, "the same words already in the inbox are that card")
        self.assertEqual(again.path, res.path)
        self.assertEqual(len(list((self.root / "inbox").glob("*.md"))), 1)

    def test_the_review_pass_files_the_inbox_card_into_personal_ideas_with_its_group(self):
        import capture
        import inbox_review
        res = capture.capture(self.root, "Drip lines on a timer for the tomato beds this spring.", kind="idea")
        out = inbox_review.file_one_idea(self.root, res.path.name, area="garden")
        self.assertTrue(out["filed"], out)
        filed = self.ideas / Path(out["path"]).name
        self.assertTrue(filed.is_file())
        self.assertIn("area: garden\n", filed.read_text(encoding="utf-8"))
        self.assertIn("Drip lines on a timer", filed.read_text(encoding="utf-8"))
        self.assertFalse(res.path.exists(), "the card left the inbox once it was filed")

    def test_a_mined_repeat_reaches_its_card_at_night_not_at_session_end(self):
        # Task 192: the route pass no longer matches a mined idea to its card.
        # It records the remark in the trace, and the night's judge, which sees
        # the conversation around it, appends a repeat under a dated `## Added
        # by dreaming` heading (daemon/internal/ideajudge, `TestARepeat…`).
        # Here, at session end, the card and the semantic class stay untouched.
        import io
        import reflect
        cand = reflect.Candidate(category="idea", confidence="LOW", slug="streaming",
                                 title="Stream the everyday catalogue, keep buying 4K discs",
                                 body="Stream the everyday catalogue, keep buying 4K discs for the films worth the "
                                      "bitrate, and revisit once streaming bitrates catch up",
                                 rationale="idea declaration", excerpts=[])
        stats = reflect.route_candidates([], [cand], vault=self.root, mode=reflect.ROUTE_MODE_AUTO,
                                         session_id="9b9d740e-0000", stdin=io.StringIO(),
                                         stdout=io.StringIO(), stderr=io.StringIO())
        self.assertEqual((stats["ideas_appended"], stats["ideas_filed"], stats["ideas_recorded"]), (0, 0, 1))
        self.assertEqual(self.card.read_text(encoding="utf-8"), self.CARD)
        self.assertEqual(self._semantic(), [])

    def test_the_match_line_holds_against_a_long_unrelated_card(self):
        long_card = self.ideas / "doom-llm-npcs.md"
        long_card.write_text("---\ntitle: Doom with LLM NPCs\ntype: idea\narea: coding\n---\n\n"
                             + " ".join(f"word{i}" for i in range(400)) + " tomato beds timer spring\n",
                             encoding="utf-8")
        self.assertIsNone(idea_cards.matching_card(self.root, title="Drip lines",
                                                   body="Drip lines on a timer for the tomato beds this spring."))


if __name__ == "__main__":
    unittest.main()
