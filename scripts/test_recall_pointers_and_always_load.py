#!/usr/bin/env python3
"""What recall and always-load send, now that it has to fit under 10,000 characters.

Operator decision D2 and Plan 2 of the unhobbling audit (vault task 218):

- Recall sends a pointer per hit (title, path, score, a one-line summary), drops
  a hit below its score floor, and does not send a note this session already has;
  a compaction, a clear or a fresh start resets that.
- Always-load sends `user-preferences` whole, a digest of the secret rules and a
  pointer to each long note.

Every test builds its own vault and runs under `engine_state_isolation`.
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "scripts"))
sys.path.insert(0, str(_REPO / "harness" / "skills" / "memory" / "scripts"))

import recall  # noqa: E402
import recall_counter  # noqa: E402
import recall_session  # noqa: E402

# Built from pieces so the PII scanner does not read this fixture as a token.
_FAKE = "gh" + "p_" + "FAKEVALUE" + "1234567890"
BODY_SENTINEL = "DEEP_BODY_SENTINEL_NEVER_SENT"


def _note(vault: Path, rel: str, *, title: str = "", summary: str = "", body: str = "") -> None:
    fm = "---\nkind: reference\n"
    if title:
        fm += f"title: {title}\n"
    if summary:
        fm += f"summary: {summary}\n"
    fm += "---\n\n"
    path = vault / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(fm + (body or f"Opening line of {rel}.\n\nSecond paragraph.\n\n{BODY_SENTINEL}\n"), encoding="utf-8")


def _pad(vault: Path, count: int, folder: str = "memory/padding") -> None:
    """`count` filler notes, enough to lift a vault out of the small-vault rule."""
    for i in range(count):
        _note(vault, f"{folder}/filler-{i}.md")


def _hit(rel: str, score: float, mode: str = "hybrid", **extra) -> dict:
    return {"path": rel, "slug": Path(rel).stem, "sim": 0.0, "keyword": 0, "combined": score,
            "score": score, "source": "daemon", "mode": mode, **extra}


class _Recall:
    """Runs prompt_submit with a fake daemon that honours the drop list, as the real one does."""

    def __init__(self, vault: Path, hits: list[dict]):
        self.vault, self.hits, self.ledger = vault, hits, []

    def __call__(self, session_id=None, prompt="what about widgets") -> str:
        def fake(**kw):
            left_out = set(kw.get("dedup_paths", ())) | set(kw.get("sent_paths", ()))
            return [h for h in self.hits if h["path"] not in left_out]

        def record(prompt_, slugs, hits=None, **kw):
            self.ledger.append({"slugs": list(slugs), "drops": kw.get("drops")})
            return {}

        out = io.StringIO()
        with mock.patch.object(recall_counter, "record_recall", record), \
                mock.patch.object(recall, "_daemon_search", fake):
            recall.prompt_submit(vault=self.vault, prompt=prompt, budget_ms=10_000,
                                 session_id=session_id, stdout=out, stderr=io.StringIO())
        return out.getvalue()


class RecallSendsPointers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_hit_is_a_title_a_path_a_score_and_a_summary_without_the_body(self):
        _note(self.vault, "memory/widgets.md", title="Widget alignment", summary="How widgets are aligned.")
        out = _Recall(self.vault, [_hit("memory/widgets.md", 0.0328)])()
        self.assertIn("**Widget alignment** — `memory/widgets.md` — How widgets are aligned.", out)
        self.assertIn("score=0.03", out)
        self.assertNotIn(BODY_SENTINEL, out)
        self.assertNotIn("Second paragraph", out)

    def test_the_daemons_own_title_and_summary_win_and_a_bare_note_still_gets_a_line(self):
        _note(self.vault, "memory/bare.md")
        out = _Recall(self.vault, [_hit("memory/bare.md", 0.03, title="From daemon", summary="Daemon summary")])()
        self.assertIn("**From daemon** — `memory/bare.md` — Daemon summary", out)
        _note(self.vault, "memory/plain.md")
        out = _Recall(self.vault, [_hit("memory/plain.md", 0.03)])()
        self.assertIn("**plain** — `memory/plain.md` — Opening line of memory/plain.md.", out)

    def test_a_summary_is_one_line_and_cut_to_a_limit(self):
        _note(self.vault, "memory/long.md", summary=("word " * 200).strip())
        out = _Recall(self.vault, [_hit("memory/long.md", 0.03)])()
        line = next(ln for ln in out.splitlines() if ln.startswith("**long**"))
        self.assertLess(len(line), 400)
        self.assertTrue(line.endswith("…"))

    def test_the_header_says_where_paths_are_relative_to(self):
        _note(self.vault, "memory/widgets.md")
        out = _Recall(self.vault, [_hit("memory/widgets.md", 0.03)])()
        self.assertIn(f"relative to `{self.vault}`", out)


class RecallDropsWeakHits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)
        for n in ("strong", "weak"):
            _note(self.vault, f"memory/{n}.md")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_hybrid_hit_under_its_floor_is_dropped_and_counted(self):
        r = _Recall(self.vault, [_hit("memory/strong.md", 0.0300), _hit("memory/weak.md", 0.0100)])
        out = r()
        self.assertIn("`memory/strong.md`", out)
        self.assertNotIn("`memory/weak.md`", out)
        self.assertEqual(r.ledger[-1]["drops"], {"below_score_floor": 1})

    def test_a_lexical_hit_has_its_own_floor(self):
        _pad(self.vault, recall.SMALL_VAULT_NOTES)
        r = _Recall(self.vault, [_hit("memory/strong.md", 9.0, mode="lexical"),
                                 _hit("memory/weak.md", 1.0, mode="lexical")])
        out = r()
        self.assertIn("`memory/strong.md`", out)
        self.assertNotIn("`memory/weak.md`", out)

    def test_everything_below_the_floor_prints_nothing(self):
        self.assertEqual(_Recall(self.vault, [_hit("memory/weak.md", 0.001)])(), "")

    def test_the_scale_knob_turns_the_floor_off(self):
        with mock.patch.dict(os.environ, {"RECALL_SCORE_FLOOR_SCALE": "0"}):
            out = _Recall(self.vault, [_hit("memory/weak.md", 0.001)])()
        self.assertIn("`memory/weak.md`", out)

    def test_the_in_process_engine_has_no_floor(self):
        self.assertEqual(recall._score_floor({"source": "grep", "score": 0.0}), 0.0)


class RecallKeepsWordMatchesInASmallVault(unittest.TestCase):
    """Issue 1051: in a vault of a note or two every word score is near zero.

    The memory service scores word matches with BM25, whose weight for a word
    falls to almost nothing when the word is in half the notes or more. In a
    vault of one or two notes that is every word, so the lexical floor dropped
    every match, and a newcomer's first cards were never recalled.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)
        _note(self.vault, "memory/widgets.md")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_new_vaults_word_match_is_sent(self):
        r = _Recall(self.vault, [_hit("memory/widgets.md", 0.0, mode="lexical")])
        out = r()
        self.assertIn("`memory/widgets.md`", out)
        self.assertFalse(r.ledger[-1]["drops"])

    def test_the_word_floor_returns_once_the_vault_has_grown(self):
        _pad(self.vault, recall.SMALL_VAULT_NOTES)
        self.assertEqual(_Recall(self.vault, [_hit("memory/widgets.md", 0.0, mode="lexical")])(), "")

    def test_the_hybrid_floor_still_holds_in_a_small_vault(self):
        self.assertEqual(_Recall(self.vault, [_hit("memory/widgets.md", 0.001)])(), "")

    def test_hidden_folders_and_other_files_do_not_count_as_notes(self):
        for i in range(recall.SMALL_VAULT_NOTES):
            _note(self.vault, f".trash/old-{i}.md")
            (self.vault / "memory" / f"image-{i}.png").write_bytes(b"")
        r = _Recall(self.vault, [_hit("memory/widgets.md", 0.0, mode="lexical")])
        self.assertIn("`memory/widgets.md`", r())

    def test_the_root_projects_space_counts(self):
        # A memory root inside an Obsidian vault: the daemon indexes from the
        # Obsidian root, so its sibling `projects/` counts toward the size.
        root = self.vault / "agent"
        (self.vault / ".obsidian").mkdir()
        _note(root, "memory/widgets.md")
        _pad(self.vault / "projects", recall.SMALL_VAULT_NOTES, folder="demo")
        self.assertEqual(_Recall(root, [_hit("memory/widgets.md", 0.0, mode="lexical")])(), "")

    def test_the_operators_own_folders_count(self):
        # A new install inside an Obsidian vault that already holds the
        # operator's notes: the daemon scores against all of them, so its
        # scores are on the usual scale and the floor holds.
        root = self.vault / "agent"
        (self.vault / ".obsidian").mkdir()
        _note(root, "memory/widgets.md")
        _pad(self.vault, recall.SMALL_VAULT_NOTES, folder="Journal")
        self.assertEqual(_Recall(root, [_hit("memory/widgets.md", 0.4, mode="lexical")])(), "")
        self.assertEqual(_Recall(root, [_hit("../Journal/filler-3.md", 0.4, mode="lexical")])(), "")

    def test_the_count_walks_the_root_the_daemon_reports(self):
        # A layout with no `.obsidian` to go by: the daemon's own root decides.
        root = self.vault / "agent"
        _note(root, "memory/widgets.md")
        _pad(self.vault, recall.SMALL_VAULT_NOTES, folder="Journal")
        self.assertTrue(recall._is_small_vault(root))
        self.assertFalse(recall._is_small_vault(root, str(self.vault)))


class RecallSkipsWhatTheSessionHas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)
        _note(self.vault, "memory/widgets.md")
        self.recall = _Recall(self.vault, [_hit("memory/widgets.md", 0.03)])

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_second_prompt_in_the_same_session_does_not_resend_the_note(self):
        self.assertIn("`memory/widgets.md`", self.recall("s1"))
        self.assertEqual(self.recall("s1"), "")

    def test_another_session_gets_it(self):
        self.recall("s1")
        self.assertIn("`memory/widgets.md`", self.recall("s2"))

    def test_no_session_id_skips_nothing(self):
        self.assertIn("`memory/widgets.md`", self.recall(None))
        self.assertIn("`memory/widgets.md`", self.recall(None))

    def test_a_compaction_clear_or_fresh_start_resets_and_a_resume_does_not(self):
        for source, resets in (("compact", True), ("clear", True), ("startup", True), ("resume", False)):
            with self.subTest(source=source):
                recall_session.reset("s1")
                self.recall("s1")
                recall.session_start(vault=self.vault, session_id="s1", source=source,
                                     stdout=io.StringIO(), stderr=io.StringIO())
                again = self.recall("s1")
                self.assertEqual(bool(again), resets)

    def test_an_unwritable_state_directory_leaves_recall_working(self):
        blocked = Path(self.tmp.name) / "a-file"
        blocked.write_text("not a directory", encoding="utf-8")
        with mock.patch.dict(os.environ, {"AGENTM_STATE_DIR": str(blocked)}):
            self.assertIn("`memory/widgets.md`", self.recall("s1"))
            self.assertIn("`memory/widgets.md`", self.recall("s1"))  # nothing was remembered

    def test_the_hook_payload_carries_the_session_id_and_source(self):
        got = recall._read_hook_payload(io.StringIO(json.dumps(
            {"prompt": "p", "cwd": "/w", "session_id": "abc", "source": "compact"})))
        self.assertEqual(got, {"prompt": "p", "cwd": "/w", "session_id": "abc", "source": "compact"})
        self.assertEqual(recall._read_hook_payload(io.StringIO("not json"))["session_id"], None)

    def test_the_record_is_per_session_and_forgets_on_reset(self):
        recall_session.remember("a", ["x.md", "y.md"])
        recall_session.remember("a", ["y.md", "z.md"])
        self.assertEqual(recall_session.seen("a"), {"x.md", "y.md", "z.md"})
        self.assertEqual(recall_session.seen("b"), set())
        recall_session.reset("a")
        self.assertEqual(recall_session.seen("a"), set())


_PREFS = ("---\nslug: user-preferences\nkind: reference\npriority: high\n---\n\n# User preferences\n\n"
          "Sound like the operator.\n\n## How I want things done\n\n- Explain in plain words.\n"
          "- Nothing is deleted without a list I have approved first.\n")
_SECURITY = (
    "---\nslug: security-and-secret-governance\nkind: reference\npriority: high\n---\n\n"
    "# Security and secret governance\n\nPreamble that is not the first section.\n\n"
    "## Where secrets live, and the one rule about them\n\n"
    "This document names where a secret is kept. It never holds one.\n\n"
    "- `~/.claude/.agentm-config.json` holds the SMTP credential every outgoing mail uses\n"
    "  — the daily email and the alert — under `plugins.autonomy.email_smtp_url`. Never print it.\n"
    "- `gh` keeps the GitHub token in the keychain. Agents use `gh`; they never read the token.\n\n"
    "## What an agent may change in the vault, and where\n\n"
    "- DEEP_SECTION_SENTINEL lives in the second section and is not in the digest.\n")
_RULES = ("---\nslug: storage-rules\nkind: reference\npriority: high\n---\n\n# Storage rules\n\n"
          "The filing contract.\n\n```storage-rules\nclasses:\n  semantic: facts\n```\n\n"
          "RULES_BODY_SENTINEL\n")


class AlwaysLoadSendsWhatD2Says(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.std = root / "standards"
        self.std.mkdir()
        (self.std / "user-preferences.md").write_text(_PREFS, encoding="utf-8")
        (self.std / "security-and-secret-governance.md").write_text(_SECURITY, encoding="utf-8")
        (self.std / "storage-rules.md").write_text(_RULES, encoding="utf-8")
        self.vault = root / "agent"
        self.vault.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _start(self, **kw) -> str:
        out = io.StringIO()
        recall.session_start(vault=self.vault, stdout=out, stderr=io.StringIO(), **kw)
        return out.getvalue()

    def test_user_preferences_arrives_whole(self):
        out = self._start()
        _, body = recall._parse_frontmatter(_PREFS)
        self.assertIn(body.strip(), out)

    def test_the_secrets_digest_says_where_and_never_to_print(self):
        out = self._start()
        self.assertIn("Where secrets live, and the one rule about them", out)
        self.assertIn("`~/.claude/.agentm-config.json` holds the SMTP credential every outgoing mail uses", out)
        self.assertIn("`gh` keeps the GitHub token in the keychain", out)
        self.assertIn("Never print, quote, echo or reproduce a secret's value", out)
        # A digest, not the section: the continuation of a long bullet and the
        # second section are not in it.
        self.assertNotIn("the daily email and the alert", out)
        self.assertNotIn("DEEP_SECTION_SENTINEL", out)

    def test_the_two_long_notes_arrive_as_one_pointer_each_with_their_paths(self):
        out = self._start()
        self.assertIn(f"- **storage-rules** — `{self.std / 'storage-rules.md'}`", out)
        self.assertIn(f"- **security-and-secret-governance** — `{self.std / 'security-and-secret-governance.md'}`", out)
        self.assertNotIn("RULES_BODY_SENTINEL", out)
        self.assertEqual(out.count("- **storage-rules**"), 1)

    def test_a_token_shaped_value_in_the_note_is_not_carried_into_the_digest(self):
        (self.std / "security-and-secret-governance.md").write_text(
            "---\nslug: security-and-secret-governance\n---\n\n## Where\n\n"
            "Intro " + _FAKE + " here.\n\n"
            "- GitHub PAT `" + _FAKE + "abcdef` in the keychain\n", encoding="utf-8")
        out = self._start()
        self.assertNotIn("FAKEVALUE", out)
        self.assertIn("[redacted]", out)

    def test_a_note_cut_by_the_clamp_is_not_remembered_as_sent(self):
        _note(self.vault, "memory/widgets.md")
        r = _Recall(self.vault, [_hit("memory/widgets.md", 0.03)])
        with mock.patch.object(recall.hook_output_cap, "clamp", lambda t, *a, **k: "cut"):
            r("s9")
        self.assertEqual(recall_session.seen("s9"), set())
        self.assertIn("`memory/widgets.md`", r("s9"))

    def test_a_reworded_security_note_still_carries_the_rule(self):
        (self.std / "security-and-secret-governance.md").write_text(
            "---\nslug: security-and-secret-governance\n---\n\nNo headings at all.\n", encoding="utf-8")
        out = self._start()
        self.assertIn("Never print, quote, echo or reproduce a secret's value", out)

    def test_a_user_preferences_too_large_to_send_becomes_a_pointer_and_says_so(self):
        (self.std / "user-preferences.md").write_text(_PREFS + ("more preferences here\n" * 3_000), encoding="utf-8")
        out = self._start()
        self.assertLess(len(out), recall.hook_output_cap.CAP)
        self.assertIn("**user-preferences**", out)
        self.assertIn("too large to send whole", out)
        self.assertIn("recall truncated", out)

    def test_the_tier_reads_well_under_the_cap_and_is_smaller_than_it_was(self):
        out = self._start()
        self.assertLess(len(out), 3_000)
        self.assertNotIn("```storage-rules", out)

    def test_the_stderr_line_names_what_was_loaded(self):
        err = io.StringIO()
        recall.session_start(vault=self.vault, stdout=io.StringIO(), stderr=err)
        line = err.getvalue()
        self.assertIn("Loaded 3 MemoryVault always-load entries", line)
        for slug in ("user-preferences", "storage-rules", "security-and-secret-governance"):
            self.assertIn(slug, line)


from engine_state_isolation import isolate_module  # noqa: E402

isolate_module(globals())

if __name__ == "__main__":
    unittest.main()
