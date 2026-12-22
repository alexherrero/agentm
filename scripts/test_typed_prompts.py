#!/usr/bin/env python3
"""What the paired run may draw: prompts a person typed, and nothing else.

Every session here is made up. The kinds of machine text are the ones a survey
of real transcripts found (2026-12-22), in the shape the host records them.
"""
from __future__ import annotations

import json
import pathlib
import random
import sys
import tempfile
import unittest

_REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "scripts" / "health"))

import typed_prompts as tp  # noqa: E402

HUMAN = {"kind": "human"}
BRIEF = ("In the widget repo, `parse_colour()` accepts a hex string with five digits and "
         "returns black for it. Make it refuse the string and name the bad length.\n\n") + "Detail. " * 30


def user(uid, text, *, ts="2026-05-01T10:00:00Z", origin=HUMAN, **extra):
    rec = {"type": "user", "uuid": uid, "timestamp": ts, "cwd": "/work/widget",
           "message": {"role": "user", "content": text}, **extra}
    if origin is not None:
        rec["origin"] = origin
    return rec


def assistant(*blocks, ts="2026-05-01T09:00:00Z"):
    return {"type": "assistant", "uuid": f"a{ts}", "timestamp": ts,
            "message": {"role": "assistant", "content": list(blocks)}}


def said(text, **kw):
    return assistant({"type": "text", "text": text}, **kw)


class Corpus(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)

    def session(self, name, *recs):
        path = self.root / "proj" / f"{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
        return path

    def typed(self, **kw):
        prompts, dropped = tp.typed_prompts(self.root, workers=1, **kw)
        return {p["uuid"]: p for p in prompts}, dropped


class MachineTextIsNeverDrawn(Corpus):
    MACHINE = {
        "a background task reporting": user("m", "<task-notification>done</task-notification>",
                                            origin={"kind": "task-notification"}),
        "another session's message": user("m", "please rebase first", origin={"kind": "peer"}, isMeta=True),
        "a peer message the host did not mark meta": user("m", "please rebase", origin={"kind": "peer"}),
        "a peer message with the word human in another field": user(
            "m", "please rebase", origin={"kind": "peer"}, turnOrigin="human"),
        "a kind of origin nobody has met": user("m", "tick", origin={"kind": "something-new"}),
        "a scripted call, which has no origin": user("m", "Translate this page", origin=None),
        "a scheduled task launched by hand": user("m", '<scheduled-task name="tide">Check it</scheduled-task>'),
        "a slash command's envelope": user("m", "<command-message>work</command-message>"),
        "a shell command": user("m", "<bash-input>ls</bash-input>"),
        "a handoff note": user("m", "<!-- handoff — agent-authored -->\nRun this plan"),
        "a message that is all paste": user("m", '<pasted_content id="1">\nlog line\n</pasted_content>'),
        "text the host says was not typed": user("m", "Build the next step", textNotTyped=True),
        "text the host is unsure of": user("m", "Build the next step", mayNotBeTyped=True),
        "a summary of the conversation so far": user("m", "This session continues", isCompactSummary=True),
        "a tool's result": user("m", "42 files", toolUseResult={"ok": True}),
        "a sub-agent's prompt": user("m", "Look for callers", isSidechain=True),
        "an interrupted request": user("m", "[Request interrupted by user]"),
        "only the host's reminders": user("m", "<system-reminder>be brief</system-reminder>\n"),
        "text too long to have been typed": user("m", "word " * 500),
    }

    def test_each_kind(self):
        for name, record in self.MACHINE.items():
            with self.subTest(name):
                self.session("s", user("typed", "why is the header blue?"), record)
                got, _ = self.typed()
                self.assertEqual(set(got), {"typed"})

    def test_no_seed_and_no_size_reaches_them(self):
        self.session("s", *[{**r, "uuid": f"m{i}"} for i, r in enumerate(self.MACHINE.values())],
                     *[user(f"t{i}", f"question {i}") for i in range(20)])
        prompts = list(self.typed()[0].values())
        for seed in range(25):
            for p in tp.draw(prompts, 300, seed):
                self.assertTrue(p["uuid"].startswith("t"), p)

    def test_a_brief_an_agent_wrote_into_a_tool_call(self):
        self.session("parent", assistant({"type": "tool_use", "name": "start_session",
                                          "input": {"prompt": BRIEF}}, ts="2026-05-01T09:00:00Z"))
        self.session("child", user("brief", BRIEF), user("typed", "is it done?"))
        got, dropped = self.typed()
        self.assertEqual(set(got), {"typed"})
        self.assertEqual(dropped, {"an agent wrote it first": 1})

    def test_a_prompt_copied_out_of_an_agents_reply(self):
        self.session("parent", said("Paste this into a new session:\n\n```\n" + BRIEF + "\n```"))
        self.session("child", user("t0", "hello"), user("brief", BRIEF))
        self.assertEqual(set(self.typed()[0]), {"t0"})

    def test_a_prompt_an_agent_showed_as_a_quote(self):
        self.session("parent", said("Send it this:\n\n> " + BRIEF))
        self.session("child", user("t0", "hello"), user("brief", BRIEF))
        self.assertEqual(set(self.typed()[0]), {"t0"})

    def test_a_suggested_reply_that_was_clicked(self):
        reply = "Yes, paint the shed and order the hinges."
        self.session("s", assistant({"type": "tool_use", "name": "suggest", "input": {"replies": [reply]}}),
                     user("clicked", reply), user("typed", "how is the shed going today?"))
        self.assertEqual(set(self.typed()[0]), {"typed"})

    def test_a_person_an_agent_quoted_later_is_kept(self):
        self.session("s", user("typed", BRIEF, ts="2026-05-01T08:00:00Z"),
                     said("You asked:\n" + BRIEF, ts="2026-05-01T09:00:00Z"))
        self.assertEqual(set(self.typed()[0]), {"typed"})

    def test_an_opening_brief_whose_author_is_gone(self):
        self.session("s", user("brief", "In ~/code/widget, " + BRIEF), user("typed", "is it done?"))
        self.assertEqual(set(self.typed()[0]), {"typed"})

    def test_a_subagents_transcript_is_not_a_session(self):
        path = self.root / "proj" / "s" / "subagents" / "agent-1.jsonl"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(user("m", "Look for callers")) + "\n", encoding="utf-8")
        self.assertEqual(self.typed()[0], {})


class TypedPromptsAreKept(Corpus):
    def test_what_a_person_types(self):
        kept = {
            "short": "yes",
            "about_a_tag": "why does <task-notification> show up in the log?",
            "with_a_paste": 'what is this?\n<pasted_content id="1">\nlog line\n</pasted_content>',
            "long_opener": "I would like to rethink how the garden is laid out. " * 8,
            "names_a_path_later": "look at ~/notes/garden.md and " + "tell me what is missing " * 12,
        }
        self.session("s", *[user(k, v) for k, v in kept.items()])
        # An opener may name a path when it is short, or when the host wrote it.
        self.session("s2", user("short_path", "open ~/notes/garden.md"))
        self.session("s3", user("attached", '@"~/plans/plan.pdf" ' + "what does this say about drains " * 10))
        got, dropped = self.typed()
        self.assertEqual(set(got), set(kept) | {"short_path", "attached"})
        self.assertEqual(dropped, {})

    def test_the_hosts_reminders_are_not_part_of_the_prompt(self):
        self.session("s", user("typed", [
            {"type": "text", "text": "<system-reminder>be brief</system-reminder>\n"},
            {"type": "text", "text": "why is the header blue?"}]))
        self.assertEqual(self.typed()[0]["typed"]["text"], "why is the header blue?")

    def test_a_forked_session_does_not_count_a_prompt_twice(self):
        self.session("s", user("typed", "why?"))
        self.session("fork", user("typed", "why?"), user("more", "and now?"))
        self.assertEqual(len(tp.typed_prompts(self.root, workers=1)[0]), 2)

    def test_until_leaves_out_what_came_later(self):
        self.session("s", user("before", "one", ts="2026-05-01T00:00:00Z"),
                     user("after", "two", ts="2026-06-01T00:00:00Z"))
        self.assertEqual(set(self.typed(until="2026-05-15T00:00:00Z")[0]), {"before"})


class TheDraw(unittest.TestCase):
    PROMPTS = [{"uuid": f"u{i}", "text": f"question {i}"} for i in range(400)]

    def ids(self, prompts, n=50, seed=1):
        return [p["uuid"] for p in tp.draw(prompts, n, seed)]

    def test_a_fixed_seed_draws_the_same_sample(self):
        shuffled = list(self.PROMPTS)
        random.Random(9).shuffle(shuffled)
        self.assertEqual(self.ids(self.PROMPTS), self.ids(shuffled))

    def test_another_seed_draws_another(self):
        self.assertNotEqual(set(self.ids(self.PROMPTS)), set(self.ids(self.PROMPTS, seed=2)))

    def test_it_is_not_file_order(self):
        got = [int(u[1:]) for u in self.ids(self.PROMPTS, n=100)]
        self.assertNotEqual(got, sorted(got))
        self.assertGreater(max(got), 300)
        self.assertLess(min(got), 100)

    def test_a_smaller_sample_is_the_start_of_a_larger_one(self):
        self.assertEqual(self.ids(self.PROMPTS, n=80)[:30], self.ids(self.PROMPTS, n=30))

    def test_new_transcripts_do_not_reshuffle_the_old(self):
        before = self.ids(self.PROMPTS[:200], n=200)
        after = [u for u in self.ids(self.PROMPTS, n=400) if u in set(before)]
        self.assertEqual(before, after)


class TheConversation(Corpus):
    def before(self, *recs, uid="now", **kw):
        path = self.session("s", *recs, user(uid, "and the footer?"), said("LATER"))
        return tp.conversation_before({"uuid": uid, "file": str(path)}, **kw)

    def test_it_is_what_was_said_before_the_prompt(self):
        got = self.before(
            user("u1", "why is the header blue?"),
            assistant({"type": "thinking", "thinking": "SECRET THOUGHT"},
                      {"type": "text", "text": "The theme sets it."},
                      {"type": "tool_use", "name": "Bash", "input": {"command": "TOOL INPUT"}}),
            user("r1", [{"type": "tool_result", "content": "TOOL OUTPUT"}], origin=None,
                 toolUseResult={"stdout": "TOOL OUTPUT"}))
        self.assertEqual(got, "PERSON: why is the header blue?\n\nASSISTANT: The theme sets it.")

    def test_the_newest_messages_are_the_ones_kept(self):
        got = self.before(*[said(f"message {i} " + "x" * 80) for i in range(30)], limit=300)
        self.assertIn("message 29", got)
        self.assertNotIn("message 5 ", got)
        self.assertLessEqual(len(got), 320)

    def test_a_first_prompt_has_none(self):
        self.assertEqual(self.before(), "")


if __name__ == "__main__":
    unittest.main()
