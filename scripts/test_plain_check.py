#!/usr/bin/env python3
"""The plain-English check for memory cards
(harness/skills/memory/scripts/plain_check.py): one test per kind of jargon,
plain cards it must pass, the card's parts it reads, a vault scan, and a
fixed-seed property test over generated sentences. Every card is made up."""
from __future__ import annotations

import random
import sys
import tempfile
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
_SKILL_SCRIPTS = _REPO / "harness" / "skills" / "memory" / "scripts"
if str(_SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SKILL_SCRIPTS))

import plain_check as pc  # noqa: E402


def kinds(title: str = "", opening: str = "") -> list:
    return pc.kinds(pc.check(title, opening))


class EachKind(unittest.TestCase):
    def test_a_file_name(self) -> None:
        self.assertEqual(kinds(opening="Edit sync_rules.yaml before the first import."), ["file"])
        self.assertEqual(kinds(opening="The settings live in .widgetrc in the project folder."), ["file"])
        self.assertEqual(kinds(title="Run tidy.sh and then fetch.py"), ["file"])

    def test_a_path(self) -> None:
        self.assertEqual(kinds(opening="The photos land in /srv/photos/inbox until they are sorted."), ["path"])
        self.assertEqual(kinds(opening="Copy the keys into ~/.widget before the first run."), ["path"])
        self.assertEqual(kinds(opening="Open the importer at http://10.0.0.5:8080 to start it."), ["path"])
        self.assertEqual(kinds(opening="The photos land on the share under /Volumes today."), ["path"])
        found = pc.check("", "The rules come from a script (tools/sort/rules.py).")
        self.assertEqual([(f.kind, f.word) for f in found], [("path", "tools/sort/rules.py")],
                         "the full stop and the bracket are not part of the path")

    def test_a_name_from_the_code(self) -> None:
        self.assertEqual(kinds(opening="The import stops when retry_limit runs out."), ["code"])
        self.assertEqual(kinds(opening="The page calls loadSettings before it draws."), ["code"])
        self.assertEqual(kinds(opening="Set WIDGET_HOME to move the cache."), ["code"])
        self.assertEqual(kinds(opening="Run the build again with --fresh to skip the cache."), ["code"])
        self.assertEqual(kinds(opening="Run /tidy before the import."), ["code"], "a slash command")

    def test_a_reference_code(self) -> None:
        self.assertEqual(kinds(opening="The fix landed in PR #88 last week."), ["ref"])
        self.assertEqual(kinds(title="Task 12 step 3: the importer reads twice"), ["ref"])
        self.assertEqual(kinds(opening="This is what plan item Q7 asked for."), ["ref"])
        self.assertEqual(kinds(opening="The second phase, called WX-4, moved the cache."), ["ref"])

    def test_a_conversation_id_or_a_commit_hash(self) -> None:
        self.assertEqual(kinds(opening="It happened again in session 4f1a9c2e."), ["id"])
        self.assertEqual(kinds(opening="The change is in commit a3f9c21."), ["id"])
        self.assertEqual(kinds(opening="Seen in 0b1c2d3e-4f50-6172-8394-a5b6c7d8e9f0 too."), ["id"])

    def test_an_unexplained_abbreviation(self) -> None:
        self.assertEqual(kinds(opening="The QMR fills before the sync finishes."), ["abbr"])
        self.assertEqual(kinds(title="Empty the QMR before a long sync"), ["abbr"])


class PlainCardsPass(unittest.TestCase):
    PLAIN = [
        ("Stopping the photo sync mid-upload leaves a half-written file list",
         "If you stop the photo sync while it uploads, the list of files it keeps is cut short."),
        ("Delete the leftover lock file when the database will not start after a crash",
         "After a crash the database leaves a lock file behind, and it will not start until you delete it."),
        ("Restart the router when the printer drops off the network",
         "The printer loses its address after a power cut, and a router restart gives it one back."),
        ("Name the release in the changelog before you publish it",
         "The release page reads its notes from the changelog, so an unnamed release goes out empty."),
        ("Run the backup by hand when the nightly job is late",
         "The nightly backup skips a night when the Mac is asleep at its start time."),
    ]

    def test_plain_titles_and_openings_pass(self) -> None:
        for title, opening in self.PLAIN:
            with self.subTest(title=title):
                self.assertEqual(pc.check(title, opening), [])

    def test_the_definitions_own_after_examples_pass(self) -> None:
        self.assertEqual(pc.check_text("", "The tool reads its settings from your home folder before the "
                                           "project's own `.toolrc`, so changes to `.toolrc` seem to do nothing. "
                                           "Setting `TOOL_LOCAL=1` makes it read the project's file instead."), [])
        self.assertEqual(pc.check_text("", "It happened again with the website build. Running the build again "
                                           "with `--no-cache`, which makes it ignore what it saved last time, "
                                           "got past it."), [])

    def test_the_definitions_before_examples_are_flagged(self) -> None:
        self.assertIn("ref", pc.kinds(pc.check("sync_worker: SIGTERM during flush -> partial manifest (#412)", "")))
        self.assertEqual(pc.kinds(pc.check_text("", "Same again 12-03 (session 4f1a9c2e); workaround = rerun "
                                                    "w/ --no-cache.")), ["code", "id"])

    def test_a_name_in_backticks_is_fine_in_the_first_sentence(self) -> None:
        self.assertEqual(kinds(opening="Edit `sync_rules.yaml`, which holds the import rules."), [])
        self.assertEqual(kinds(opening="Edit sync_rules.yaml, which holds the import rules."), ["file"])

    def test_an_id_is_flagged_even_in_backticks(self) -> None:
        self.assertEqual(kinds(opening="The change is in `a3f9c21`."), ["id"])

    def test_a_title_may_name_one_command_file_or_setting(self) -> None:
        self.assertEqual(kinds(title="Set WIDGET_HOME to move the cache"), [])
        self.assertEqual(kinds(title="Delete .widgetrc when the widget will not start"), [])
        self.assertEqual(kinds(title="Set WIDGET_HOME and WIDGET_TMP to move the cache"), ["code"])

    def test_a_name_from_the_code_is_flagged_alone_in_a_title(self) -> None:
        self.assertEqual(kinds(title="The importer stops when retry_limit runs out"), ["code"])

    def test_an_abbreviation_spelled_out_in_the_card_passes(self) -> None:
        self.assertEqual(pc.check("Empty the QMR before a long sync", "",
                                  card_text="The quick message ring (QMR) fills during a sync."), [])
        self.assertEqual(kinds(opening="The QMR (quick message ring) fills first."), [])

    def test_everyday_abbreviations_and_products_pass(self) -> None:
        self.assertEqual(kinds("Plug the printer into the PC over USB",
                               "The API returns JSON over HTTPS, and the CI run checks it on every PR."), [])
        self.assertEqual(kinds("Install Node.js before the iPhone build on macOS",
                               "The read/write switch is on the left, and Read/Glob/Grep are its tools."), [])
        self.assertEqual(kinds(opening="Files are saved as UTF-8 on the M2 Mac at example.com."), [])

    def test_stop_signals_read_as_plain(self) -> None:
        # Marked plain on 2026-12-19: a title naming two stop signals.
        self.assertEqual(kinds("Escalate from SIGTERM to SIGKILL when a child ignores the first",
                               "A watchdog that only sends SIGINT does not stop a child that ignores it."), [])

    def test_shorthand_is_not_a_path(self) -> None:
        self.assertEqual(kinds(opening="Rerun it w/ a warm cache, and/or restart it."), [])

    def test_numbers_and_dates_are_not_ids(self) -> None:
        self.assertEqual(kinds(opening="It ran 1234567 times between 2026-12-03 and 12/09."), [])
        self.assertEqual(kinds(opening="The decade of the facade cafe."), [])


class TheCardsParts(unittest.TestCase):
    CARD = ("---\ntitle: \"Warm the widget cache before a build\"\ntype: fix\n---\n\n"
            "A cold cache makes the widget build fail. Warm it first.\n\n"
            "## Evidence\n\n- session 4f1a9c2e\n\n"
            "## Added by dreaming\n\n"
            "**2026-11-08 · lesson compile · evidence**\n\nSeen again in commit a3f9c21. It passed after.\n\n"
            "**2026-11-09 · lesson compile · sharpen**\n\nThe cache needs about a minute to warm.\n")

    def test_it_reads_the_title_the_main_text_and_each_addition(self) -> None:
        title, main, adds = pc.card_parts(self.CARD)
        self.assertEqual(title, "Warm the widget cache before a build")
        self.assertEqual(main, "A cold cache makes the widget build fail. Warm it first.")
        self.assertEqual(adds, ["Seen again in commit a3f9c21. It passed after.",
                                "The cache needs about a minute to warm."])
        self.assertEqual(pc.first_sentence(main), "A cold cache makes the widget build fail.")
        self.assertEqual(pc.first_sentence("Name extras after the disc (e.g. Trailer 1). Then sort them."),
                         "Name extras after the disc (e.g. Trailer 1).")

    def test_evidence_is_not_checked_but_an_addition_is(self) -> None:
        card, adds = pc.check_card(self.CARD)
        self.assertEqual(card, [], "the session id sits in the evidence, where it belongs")
        self.assertEqual([pc.kinds(a) for a in adds], [["id"], []])

    def test_an_older_addition_without_entry_headers_is_one_addition(self) -> None:
        md = "---\ntitle: A\n---\n\nPlain text.\n\n## Added by dreaming (2026-12-18)\n\nSee PR #40. More.\n"
        _, _, adds = pc.card_parts(md)
        self.assertEqual(adds, ["See PR #40. More."])


class YourOwnWords(unittest.TestCase):
    NOTE = ("---\ntitle: Plain words\nkind: reference\n---\n\n"
            "Words the plain-English check never flags.\n\n"
            "- QMR — the quick message ring\n- `ZEN`\n* retry_limit\n\nNot a bullet: XYZ\n")

    def test_a_note_lists_one_word_per_bullet(self) -> None:
        self.assertEqual(pc.parse_words(self.NOTE), frozenset({"QMR", "ZEN", "retry_limit"}))

    def test_a_listed_word_is_never_flagged_and_others_still_are(self) -> None:
        words = pc.parse_words(self.NOTE)
        self.assertEqual(pc.check("Empty the QMR before a long sync", "The ZEN fills; the QMRs too.",
                                  words=words), [])
        self.assertEqual(kinds(title="Empty the QMR before a long sync"), ["abbr"], "without the list")
        self.assertEqual(pc.kinds(pc.check("", "The XYZ fills and retry_limit runs out.", words=words)),
                         ["abbr"])

    def test_the_note_lives_in_the_voice_folder_and_a_missing_one_is_no_list(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            vault = Path(d)
            (vault / ".obsidian").mkdir()
            (vault / "agent" / "memory").mkdir(parents=True)
            self.assertEqual(pc.vault_words(vault / "agent"), frozenset())
            voice = vault / "standards" / "voice"
            voice.mkdir(parents=True)
            (voice / "plain-words.md").write_text(self.NOTE, encoding="utf-8")
            self.assertEqual(pc.words_note(vault / "agent"), voice / "plain-words.md")
            self.assertEqual(pc.vault_words(vault / "agent"), frozenset({"QMR", "ZEN", "retry_limit"}))


class AVaultScan(unittest.TestCase):
    def test_it_counts_cards_and_additions_in_the_card_folders_only(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            mem = Path(d) / "memory"
            for sub in ("semantic", "procedural", "episodic"):
                (mem / sub).mkdir(parents=True)
            (mem / "semantic" / "plain.md").write_text(
                "---\ntitle: Warm the cache first\n---\n\nA cold cache fails the build.\n", encoding="utf-8")
            (mem / "procedural" / "jargon.md").write_text(
                "---\ntitle: Set retry_limit to 3\n---\n\nThe importer reads widget.yaml.\n\n"
                "## Added by dreaming\n\n**2026-11-08 · lesson compile · evidence**\n\nSee PR #40.\n",
                encoding="utf-8")
            (mem / "episodic" / "trace.md").write_text(
                "---\ntitle: session 4f1a9c2e trace\n---\n\nRan fetch.py.\n", encoding="utf-8")
            out = pc.scan(Path(d), examples=5)
            (mem / "semantic" / "plain.md").write_text(
                "---\ntitle: Warm the QMR first\n---\n\nA cold cache fails the build.\n", encoding="utf-8")
            listed = pc.scan(Path(d), words=frozenset({"QMR"}))
            unlisted = pc.scan(Path(d), words=frozenset())
        self.assertEqual((out["cards"], out["cards_flagged"]), (2, 1), "a session trace is not a card")
        self.assertEqual((out["additions"], out["additions_flagged"]), (1, 1))
        self.assertEqual(out["cards_by_kind"]["code"], 1)
        self.assertEqual(out["cards_by_kind"]["file"], 1)
        self.assertEqual(out["additions_by_kind"]["ref"], 1)
        self.assertEqual([e["card"] for e in out["flagged_examples"]], ["jargon.md"])
        self.assertEqual([e["card"] for e in out["clean_examples"]], ["plain.md"])
        self.assertEqual((listed["cards_flagged"], unlisted["cards_flagged"]), (1, 2),
                         "a word on your list is not counted")


class EveryGeneratedSentence(unittest.TestCase):
    """The property: a sentence of everyday words is never flagged; the same
    sentence with one generated piece of jargon outside backticks is flagged
    with that piece's kind; and in backticks a file, path or code name is
    not flagged in the first sentence."""

    WORDS = ("the cache build fails when you start it after a crash and the photos sync slowly "
             "before morning so restart router backup folder list keeps waits until night runs "
             "again file reads settings from home").split()

    @staticmethod
    def jargon(rng: random.Random) -> "tuple[str, str]":
        stem = "".join(rng.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(rng.randint(3, 8)))
        other = "".join(rng.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(rng.randint(3, 8)))
        hexid = "".join(rng.choice("0123456789abcdef") for _ in range(rng.choice((7, 8, 12))))
        hexid = hexid[:-2] + rng.choice("abcdef") + rng.choice("0123456789")
        return rng.choice([
            ("file", f"{stem}.{rng.choice(['py', 'yaml', 'json', 'sh', 'toml'])}"),
            ("path", f"/{stem}/{other}"),
            ("path", f"~/{stem}/{other}"),
            ("code", f"{stem}_{other}"),
            ("code", f"{stem}{other[0].upper()}{other[1:]}"),
            ("code", f"--{stem}"),
            ("code", f"{stem.upper()}_{other.upper()}"),
            ("ref", f"#{rng.randint(1, 9999)}"),
            ("ref", f"task {rng.randint(1, 400)}"),
            ("id", hexid),
        ])

    @staticmethod
    def join(words: list) -> str:
        """The words as a sentence; only the first letter is raised, so a
        generated name keeps its own capitals."""
        s = " ".join(words)
        return s[0].upper() + s[1:] + "."

    def sentence(self, rng: random.Random, n: int) -> list:
        return [rng.choice(self.WORDS) for _ in range(n)]

    def test_the_property_holds_over_a_thousand_sentences(self) -> None:
        rng = random.Random(216)
        for i in range(1000):
            words = self.sentence(rng, rng.randint(4, 14))
            plain = self.join(words)
            self.assertEqual(pc.check("", plain), [], plain)
            kind, token = self.jargon(rng)
            at = rng.randint(1, len(words))
            flagged = self.join(words[:at] + [token] + words[at:])
            self.assertEqual(pc.kinds(pc.check("", flagged)), [kind], flagged)
            if kind in ("file", "path", "code"):
                ticked = self.join(words[:at] + [f"`{token}`"] + words[at:])
                self.assertEqual(pc.check("", ticked), [], ticked)


class AnEmptyTitle(unittest.TestCase):
    def test_the_line_below_is_not_the_title(self) -> None:
        for ending in ("\n", "\r\n"):
            with self.subTest(ending=ending):
                md = ending.join(["---", "title:", "type: fix", "---", "", "Plain text.", ""])
                self.assertEqual(pc.card_parts(md)[0], "")


if __name__ == "__main__":
    unittest.main()
