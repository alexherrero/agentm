#!/usr/bin/env python3
"""What recall and always-load send, now that it has to fit under 10,000 characters.

Operator decision D2 and Plan 2 of the unhobbling audit (vault task 218):

- Recall does not send a note this session already has; a compaction, a clear or
  a fresh start resets that. What a pointer holds and the score floor are held by
  `daemon/internal/recallhook/promptsubmit_test.go`.
- Always-load sends `user-preferences` whole, a digest of the secret rules and a
  pointer to each long note.

Every test builds its own vault and runs under `engine_state_isolation`.
"""
from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "scripts"))
sys.path.insert(0, str(_REPO / "harness" / "skills" / "memory" / "scripts"))

import go_hook  # noqa: E402
import hook_output_cap  # noqa: E402
import recall  # noqa: E402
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


class RecallSkipsWhatTheSessionHas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)
        _note(self.vault, "memory/widgets.md")

    def tearDown(self):
        self.tmp.cleanup()

    def recall(self, session) -> str:
        out = io.StringIO()
        go_hook.prompt_submit(vault=self.vault, prompt="what about the widgets", session_id=session,
                              stdout=out, stderr=io.StringIO())
        return out.getvalue()

    def test_a_second_prompt_in_the_same_session_does_not_resend_the_note(self):
        self.assertIn("`memory/widgets.md`", self.recall("s1"))
        self.assertEqual(self.recall("s1"), "")

    def test_another_session_gets_it(self):
        self.recall("s1")
        self.assertIn("`memory/widgets.md`", self.recall("s2"))

    def test_a_note_cut_to_fit_the_cap_is_not_remembered_as_sent(self):
        (self.vault / "memory/widgets.md").unlink()
        for i in range(5):
            path = self.vault / f"memory/w{i}.md"
            path.write_text(f"---\nkind: reference\ntags: [{'a tag, ' * 500}]\n---\n\nWidgets, part {i}.\n", encoding="utf-8")
        every = {f"memory/w{i}.md" for i in range(5)}
        with tempfile.TemporaryDirectory() as state, mock.patch.dict(os.environ, {"AGENTM_STATE_DIR": state}):
            first = self.recall("s9")
            sent = {rel for rel in every if f"`{rel}`" in first}
            self.assertEqual(recall_session.seen("s9"), sent)
            self.assertTrue(sent and every - sent, sent)
            again = self.recall("s9")
        self.assertTrue([rel for rel in every - sent if f"`{rel}`" in again], again[:300])
        self.assertFalse([rel for rel in sent if f"`{rel}`" in again], again[:300])

    def test_no_session_id_skips_nothing(self):
        self.assertIn("`memory/widgets.md`", self.recall(None))
        self.assertIn("`memory/widgets.md`", self.recall(None))

    def test_a_compaction_clear_or_fresh_start_resets_and_a_resume_does_not(self):
        for source, resets in (("compact", True), ("clear", True), ("startup", True), ("resume", False)):
            with self.subTest(source=source):
                self.recall(source)
                go_hook.session_start(vault=self.vault, session_id=source, source=source,
                                      stdout=io.StringIO(), stderr=io.StringIO())
                again = self.recall(source)
                self.assertEqual(bool(again), resets)

    def test_a_sent_list_that_cannot_be_written_leaves_recall_working(self):
        with tempfile.TemporaryDirectory() as state, mock.patch.dict(os.environ, {"AGENTM_STATE_DIR": state}):
            (Path(state) / "recall-sessions").write_text("not a directory", encoding="utf-8")
            self.assertIn("`memory/widgets.md`", self.recall("s1"))
            self.assertIn("`memory/widgets.md`", self.recall("s1"))  # nothing was remembered

    def test_the_record_is_per_session(self):
        recall_session.remember("a", ["x.md", "y.md"])
        recall_session.remember("a", ["y.md", "z.md"])
        self.assertEqual(recall_session.seen("a"), {"x.md", "y.md", "z.md"})
        self.assertEqual(recall_session.seen("b"), set())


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
        go_hook.session_start(vault=self.vault, stdout=out, stderr=io.StringIO(), **kw)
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

    def test_a_reworded_security_note_still_carries_the_rule(self):
        (self.std / "security-and-secret-governance.md").write_text(
            "---\nslug: security-and-secret-governance\n---\n\nNo headings at all.\n", encoding="utf-8")
        out = self._start()
        self.assertIn("Never print, quote, echo or reproduce a secret's value", out)

    def test_a_user_preferences_too_large_to_send_becomes_a_pointer_and_says_so(self):
        (self.std / "user-preferences.md").write_text(_PREFS + ("more preferences here\n" * 3_000), encoding="utf-8")
        out = self._start()
        self.assertLess(len(out), hook_output_cap.CAP)
        self.assertIn("**user-preferences**", out)
        self.assertIn("too large to send whole", out)
        self.assertIn("recall truncated", out)

    def test_the_tier_reads_well_under_the_cap_and_is_smaller_than_it_was(self):
        out = self._start()
        self.assertLess(len(out), 3_000)
        self.assertNotIn("```storage-rules", out)

    def test_the_stderr_line_names_what_was_loaded(self):
        err = io.StringIO()
        go_hook.session_start(vault=self.vault, stdout=io.StringIO(), stderr=err)
        line = err.getvalue()
        self.assertIn("Loaded 3 MemoryVault always-load entries", line)
        for slug in ("user-preferences", "storage-rules", "security-and-secret-governance"):
            self.assertIn(slug, line)


from engine_state_isolation import isolate_module  # noqa: E402

isolate_module(globals())

if __name__ == "__main__":
    unittest.main()
