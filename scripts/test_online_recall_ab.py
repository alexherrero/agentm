#!/usr/bin/env python3
"""The paired run: the same prompts through an old and a new retrieval.

What has to hold: both sides are asked as measurements, a side whose search was
cut short is never compared, a deliberately worse retrieval reads as worse, a
small net gain does not read as better, and no prompt reaches disk.
"""
from __future__ import annotations

import json
import os
import pathlib
import contextlib
import io
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

_REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "scripts" / "health"))
sys.path.insert(0, str(_REPO / "scripts"))

import go_hook  # noqa: E402
import online_recall_ab as ab  # noqa: E402

DAEMON = "(engine: daemon, 90ms, mode=hybrid, scope=vault, terms: 'header blue')"
LATE = DAEMON + f" [{ab.recall._DAEMON_HYBRID_DEGRADE_MARK}, so this is lexical]"


def output(paths, engine=DAEMON):
    out = "# MemoryVault — recall hits for your prompt\n\n" + "\n".join(
        f"### {pathlib.PurePosixPath(p).stem} (kind: note, score=0.03 daemon-hybrid)\n\n"
        f"**A title** — `{p}` — a summary with `code` in it" for p in paths)
    err = (f"[memory-recall-prompt-submit] Loaded {len(paths)} relevant entries: "
           f"{', '.join(paths) or '(none)'} {engine}\n")
    return (out if paths else ""), err


def answer(*paths, short=""):
    return {"paths": list(paths), "answered_by": "daemon-hybrid", "short": short}


class FakeArm:
    """An arm that answers from a function, and counts its asks."""

    def __init__(self, name, answers, memory_root="."):
        self.name, self.answers, self.asked = name, answers, []
        self.tree = self.agentmd = name
        self.memory_root = pathlib.Path(memory_root)

    def ask(self, prompt):
        self.asked.append(prompt["uuid"])
        got = self.answers(prompt)
        return got if isinstance(got, dict) else answer(*got)


class Vault(unittest.TestCase):
    """A made-up vault, and sessions whose prompts one of its notes answers."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name).resolve()
        self.memory = self.root / "vault" / "agent"
        (self.memory / "memory").mkdir(parents=True)
        self.note("memory/unrelated.md", "Bake the loaf for forty minutes.")
        self.projects = self.root / "sessions"

    def note(self, rel, text):
        (self.memory / rel).write_text(f"---\ntitle: t\n---\n{text}\n", encoding="utf-8")
        return rel

    def questions(self, n):
        path = self.projects / "p" / "s.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        recs = []
        for i in range(n):
            self.note(f"memory/fact{i}.md", f"ANSWER-{i}. The colour is number {i}.")
            recs.append({"type": "assistant", "uuid": f"a{i}", "message": {
                "content": [{"type": "text", "text": f"We are on page {i}."}]}})
            recs.append({"type": "user", "uuid": f"q{i}", "timestamp": f"2026-05-01T10:{i:02d}:00Z",
                         "origin": {"kind": "human"}, "cwd": "/work",
                         "message": {"content": f"PRIVATE which colour is page {i}?"}})
        path.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")

    @staticmethod
    def reads_the_notes(prompt):
        """A judge that finds the notes enough when they hold the page's answer."""
        request = prompt.split("\nREQUEST:\n")[-1].split("\nNOTES:\n")[0]
        page = request.split("which colour is page ")[1].split("?")[0]
        enough = f"ANSWER-{page}." in prompt.split("\nNOTES:\n")[-1]
        return (json.dumps({"verdict": "sufficient"} if enough else
                           {"verdict": "insufficient", "missing": ["the colour"]}), 0.04, "")

    def paired(self, old, new, **kw):
        arms = [FakeArm(name, fn, self.memory) for name, fn in (("old", old), ("new", new))]
        kw.setdefault("judge", self.reads_the_notes)
        return ab.run(*arms, projects=self.projects, **{"judging": True, **kw})


def right(prompt):
    return ["memory/fact{}.md".format(prompt["uuid"][1:]), "memory/unrelated.md"]


def wrong(_prompt):
    return ["memory/unrelated.md"]


class WhatTheRunSays(Vault):
    def test_a_worse_retrieval_reads_as_worse(self):
        self.questions(20)
        got = self.paired(right, wrong)
        self.assertEqual(got["reading"], "the new retrieval is worse")
        self.assertEqual((got["enough_only_with_old"], got["enough_only_with_new"]), (20, 0))
        self.assertLess(got["p"], 0.001)

    def test_a_better_one_reads_as_better(self):
        self.questions(20)
        self.assertEqual(self.paired(wrong, right)["reading"], "the new retrieval is better")

    def test_a_small_net_gain_is_not_a_difference(self):
        # Three prompts better and none worse: a net gain, and p is 0.25.
        self.questions(20)
        got = self.paired(wrong, lambda p: right(p) if int(p["uuid"][1:]) < 3 else wrong(p))
        self.assertEqual(got["enough_only_with_new"], 3)
        self.assertEqual(got["reading"], "no difference shown")

    def test_the_same_retrieval_twice_costs_nothing(self):
        self.questions(12)
        judge = mock.Mock(side_effect=AssertionError("nothing differs, so nothing is judged"))
        got = self.paired(right, lambda p: list(reversed(right(p))), judge=judge)
        self.assertEqual((got["same_notes"], got["judge_calls"], got["cost_usd"]), (12, 0, 0))
        self.assertEqual(got["reading"], "no difference shown")

    def test_each_prompt_goes_through_both(self):
        self.questions(15)
        old, new = FakeArm("old", right, self.memory), FakeArm("new", wrong, self.memory)
        ab.run(old, new, projects=self.projects, sample=9)
        self.assertEqual(len(old.asked), 9)
        self.assertEqual(sorted(old.asked), sorted(new.asked))

    def test_no_model_is_called_without_being_told_to(self):
        self.questions(10)
        judge = mock.Mock(side_effect=AssertionError("not asked to judge"))
        got = self.paired(right, wrong, judging=False, judge=judge)
        self.assertEqual((got["judge_calls_at_most"], got["price_at_most_usd"]),
                         (20, round(20 * ab.CALL_COST_USD, 2)))
        self.assertIn("--judge", got["reading"])

    def test_the_cap_holds_however_dear_a_call_is(self):
        self.questions(40)
        dearest = ab.JUDGE_CALL_CAP_USD
        for name, judge in {
            "a usual call": self.reads_the_notes,
            "the dearest call": lambda p: (self.reads_the_notes(p)[0], dearest, ""),
            "the dearest, and always retried": lambda _p: ("no json", dearest, ""),
            "calls that time out with no price": lambda _p: ("", 0.0, "claude timed out after 600 s"),
        }.items():
            with self.subTest(name):
                got = self.paired(right, wrong, cap=2.0, judge=judge)
                self.assertLessEqual(got["cost_usd"], 2.0)
                self.assertGreater(got["judged"], 0)
                self.assertEqual(got["judged"] + got["not_judged"], 40)
                self.assertIn(f"({got['judged']} of 40 pairs judged)", got["reading"])

    def test_a_judge_that_gives_out_is_not_a_result(self):
        # It answers a few and then hits its limit. The few must not be read
        # as the whole, and the rest must not all be asked.
        self.questions(40)
        left = {"n": 6}

        def gives_out(prompt):
            left["n"] -= 1
            return self.reads_the_notes(prompt) if left["n"] >= 0 else ("", 0.0, "usage limit reached")
        got = self.paired(right, wrong, judge=gives_out)
        self.assertIn("not readable", got["reading"])
        self.assertLess(got["judged"], 20)

    def test_flips_against_a_side_that_sent_nothing_are_counted(self):
        self.questions(20)
        got = self.paired(right, lambda p: [] if int(p["uuid"][1:]) < 4 else wrong(p))
        self.assertEqual((got["enough_only_with_old"],
                          got["enough_only_because_the_other_side_sent_nothing"]), (20, 4))

    def test_a_side_that_never_returns_a_note_stops_the_run(self):
        # What an agentmd does to an index whose schema it does not know.
        self.questions(12)
        with self.assertRaisesRegex(ab.RunError, "new retrieval returned no notes"):
            self.paired(right, lambda _p: [])

    def test_nothing_private_reaches_the_file(self):
        self.questions(6)
        written = json.dumps(self.paired(right, wrong))
        for private in ("PRIVATE", "which colour", "ANSWER", "memory/", "unrelated"):
            self.assertNotIn(private, written)
        self.assertIn('"answered_by": "daemon-hybrid"', written)


class ACutShortSearch(Vault):
    def test_it_is_asked_again(self):
        tries = {"n": 0}

        def slow_once(_p):
            tries["n"] += 1
            return answer(short="late") if tries["n"] == 1 else answer("a.md")
        pairs = ab.ask_both(FakeArm("old", lambda _p: ["a.md"]), FakeArm("new", slow_once),
                            [{"uuid": "q0"}], seed=1, workers=1)
        self.assertEqual(pairs[0]["new"], answer("a.md"))

    def test_a_pair_that_stays_short_is_set_aside_not_scored(self):
        self.questions(20)
        got = self.paired(right, lambda p: answer(short="late") if p["uuid"] == "q3" else right(p))
        self.assertEqual((got["set_aside"], got["same_notes"], got["different_notes"]), (1, 19, 0))
        self.assertEqual(got["set_aside_why"], {"new: late": 1})
        self.assertEqual(got["enough_only_with_old"], 0)

    def test_too_many_stop_the_run_before_it_spends(self):
        self.questions(20)
        judge = mock.Mock(side_effect=AssertionError("must not spend"))
        got = self.paired(right, lambda p: answer(short="late") if int(p["uuid"][1:]) < 5 else wrong(p),
                          judge=judge)
        self.assertIn("not judged", got["reading"])


class ReadingRecallsAnswer(unittest.TestCase):
    def test_notes_and_who_answered(self):
        got = ab.read_answer(*output(["memory/a.md", "../projects/x/plan.md"]))
        self.assertEqual(got, answer("memory/a.md", "../projects/x/plan.md"))

    def test_matching_nothing_is_an_answer(self):
        self.assertEqual(ab.read_answer(*output([])), answer())

    def test_a_vector_that_was_not_ready_is_short(self):
        self.assertTrue(ab.read_answer(*output(["memory/a.md"], LATE))["short"])

    def test_a_daemon_that_did_not_answer_is_short(self):
        got = ab.read_answer(*output(["memory/a.md"], "(engine: in-process — daemon declined: "
                                                       "agentmd did not answer within 500ms)"))
        self.assertEqual(got["answered_by"], "in-process")
        self.assertTrue(got["short"])

    def test_nothing_to_search_for_is_nothing_found(self):
        # Given five seconds the words-only engine finds something for "yes".
        # A session's budget never lets it, so it must not count here.
        got = ab.read_answer(*output(["memory/a.md"], "(engine: in-process — daemon declined: "
                                                       "prompt carried no content words to search for)"))
        self.assertEqual((got["paths"], got["short"]), ([], ""))

    def test_a_recall_that_did_not_finish_is_short(self):
        self.assertTrue(ab.read_answer("", "Traceback")["short"])

    def test_notes_that_cannot_be_read_stop_the_run(self):
        out, err = output(["memory/a.md"])
        with self.assertRaises(ab.RunError):
            ab.read_answer(out.replace("**", "__"), err)


class TheJudge(Vault):
    def pair(self, old=("memory/fact0.md",), new=("memory/unrelated.md",)):
        self.questions(3)
        prompt = {"uuid": "q0", "file": str(self.projects / "p" / "s.jsonl"),
                  "text": "PRIVATE which colour is page 0?"}
        return {"prompt": prompt, "old": answer(*old), "new": answer(*new)}

    def judged(self, pair, judge, seed=1):
        return ab.judge_pair(pair, memory_root=self.memory, seed=seed, judge=judge)

    def test_it_reads_the_conversation_the_prompt_and_one_sides_notes(self):
        seen = []
        self.judged(self.pair(), lambda p: seen.append(p) or self.reads_the_notes(p))
        self.assertEqual(len(seen), 2)
        for text in seen:
            self.assertIn("ASSISTANT: We are on page 0.", text)
            self.assertNotIn("We are on page 1.", text)
            self.assertIn("which colour is page 0?", text)
        self.assertEqual(sum("ANSWER-0." in t for t in seen), 1)
        self.assertEqual(sum("Bake the loaf" in t for t in seen), 1)

    def test_it_is_not_told_which_side_it_has(self):
        same = ("memory/fact0.md", "memory/unrelated.md")
        seen = []
        self.judged(self.pair(same, same[::-1]), lambda p: seen.append(p) or self.reads_the_notes(p))
        self.assertEqual(seen[0], seen[1])

    def test_either_side_can_go_first(self):
        pair, first = self.pair(), set()
        for seed in range(12):
            seen = []
            self.judged(pair, lambda p: seen.append("ANSWER-0." in p) or self.reads_the_notes(p), seed)
            first.add(seen[0])
        self.assertEqual(first, {True, False})

    def test_a_side_with_no_notes_is_not_enough_and_not_paid_for(self):
        got = self.judged(self.pair(new=()), self.reads_the_notes)
        self.assertEqual((got["old"], got["new"], got["calls"]), ("sufficient", "insufficient", 1))

    def test_notes_could_not_help_settles_the_pair_in_one_call(self):
        got = self.judged(self.pair(), lambda _p: ('{"verdict": "n/a"}', 0.04, ""))
        self.assertEqual(got["calls"], 1)
        row = {"old_verdict": got["old"], "new_verdict": got["new"]}
        self.assertEqual(ab.compare([row])["notes_could_not_help"], 1)

    def test_a_failed_call_is_made_once_more(self):
        replies = [("", 0.0, "overloaded")] + [('{"verdict": "sufficient"}', 0.04, "")] * 2
        got = self.judged(self.pair(), lambda _p: replies.pop(0))
        self.assertEqual((got["old"], got["new"], got["calls"], got["error"]),
                         ("sufficient", "sufficient", 3, ""))

    def test_a_pointer_out_of_the_vault_is_not_read(self):
        (self.root / "secret.md").write_text("SECRET", encoding="utf-8")
        self.assertEqual(ab.note_text(self.memory, "../../secret.md"), "")


class TheArm(Vault):
    def tree(self, source):
        path = self.root / "tree" / ab.RECALL_PY
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
        return self.root / "tree"

    GOOD = "patient = canary_asking()\n"

    def setUp(self):
        super().setUp()
        self.index = self.root / "live index" / "index.db"
        self.index.parent.mkdir()
        with contextlib.closing(sqlite3.connect(self.index)) as db:
            db.execute("CREATE TABLE notes (path TEXT)")
            db.execute("INSERT INTO notes VALUES ('fact')")
            db.commit()

    def binary(self, name="agentmd-stub", script="#!/bin/sh\n"):
        path = self.root / name
        path.write_text(script, encoding="utf-8")
        path.chmod(0o755)
        return path

    def arm(self, tree, agentmd=None, name="old"):
        return ab.Arm(name, tree, agentmd=agentmd or self.binary(), index=self.index,
                      memory_root=self.memory, work=self.root / "work")

    def test_a_recall_that_would_record_the_ask_or_cut_it_off_is_refused(self):
        for source in ("def prompt_submit(): pass\n", "def canary_asking(): pass\n"):
            with self.assertRaisesRegex(ab.RunError, "older than v10.25.0"):
                self.arm(self.tree(source))

    def test_a_checkout_must_say_which_binary_it_means(self):
        # Falling back to the installed one measures a daemon change against
        # itself: every pair ties, and the change reads as harmless.
        with self.assertRaisesRegex(ab.RunError, "--new-agentmd"):
            ab.Arm("new", self.tree(self.GOOD), index=self.index, memory_root=self.memory,
                   work=self.root / "work")

    def test_a_folder_that_is_not_a_tree_is_refused(self):
        with self.assertRaisesRegex(ab.RunError, "not an agentm tree"):
            self.arm(self.root)

    @unittest.skipIf(os.name == "nt", "the shim is a shell script")
    def test_each_side_has_its_own_binary_and_its_own_index(self):
        """The binary each side runs here wipes the index it is given, as one
        with another schema does. Neither the live index nor the other side's
        copy may feel it."""
        tree = self.tree(self.GOOD)
        for name in ("old", "new"):
            log = self.root / f"{name} log"
            wipes = self.binary(f"agentmd {name}", f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{log}'\n: > \"$3\"\n")
            arm = self.arm(tree, wipes, name)
            other = self.root / "work" / "old" / "index.db"
            self.assertEqual(shutil.which("agentmd", path=arm.env()["PATH"]), str(arm.bin / "agentmd"))
            if name == "new":
                other.write_text("old side's copy", encoding="utf-8")
            subprocess.run([str(arm.bin / "agentmd"), "search", "-json", "two words"], check=True)
            self.assertEqual(log.read_text(encoding="utf-8").splitlines(),
                             ["search", "-index", str(arm.index), "-json", "two words"])
            self.assertEqual(arm.index.read_bytes(), b"")
        self.assertEqual(other.read_text(encoding="utf-8"), "old side's copy")
        with contextlib.closing(sqlite3.connect(self.index)) as db:
            self.assertEqual(db.execute("SELECT path FROM notes").fetchall(), [("fact",)])

    def test_the_copy_holds_what_the_live_index_holds(self):
        with contextlib.closing(sqlite3.connect(self.arm(self.tree(self.GOOD)).index)) as db:
            self.assertEqual(db.execute("SELECT path FROM notes").fetchall(), [("fact",)])

    def test_the_real_recall_hook_is_asked_as_a_measurement(self):
        """This checkout's own hook over an index of the scratch vault: its output
        is readable here, it searches the arm's copy, and it leaves nothing behind."""
        self.note("memory/fact.md", "The header is blue because the theme says so.")
        home = self.root / "home"
        current = home / ".local" / "share" / "agentm" / "current"
        current.parent.mkdir(parents=True)
        try:
            current.symlink_to(_REPO, target_is_directory=True)
        except OSError:
            self.skipTest("no links here")
        config = {"schema_version": 2, "plugins.obsidian-vault.vault_path": str(self.memory.parent),
                  "plugins.obsidian-vault.memory_root": self.memory.name, "daemon.port": 7999,
                  "plugins.autonomy.email_smtp_url": "smtp://not-for-a-work-folder"}
        clean = {k: v for k, v in os.environ.items()
                 if not k.startswith(("AGENTM_", "MEMORY_", "RECALL_", "XDG_"))}
        clean.update(HOME=str(home), USERPROFILE=str(home), AGENTM_STATE_DIR=str(self.root / "state"),
                     AGENTM_INSTALL_PREFIX=str(self.root / "prefix"))
        (self.root / "prefix").mkdir()
        (self.root / "prefix" / ".agentm-config.json").write_text(json.dumps(config), encoding="utf-8")
        go_hook.reindex(clean)
        self.index = self.root / "state" / "index.db"
        before = sorted(self.memory.parent.rglob("*"))
        # Named by a dev session, a working copy is refused the live vault.
        with mock.patch.dict(os.environ, {**clean, "AGENTM_HOME": str(_REPO)}, clear=True), \
                contextlib.closing(sqlite3.connect(self.index)) as daemon:
            daemon.execute("SELECT count(*) FROM sqlite_master").fetchone()  # the live one is always open
            arm = ab.Arm("new", _REPO, agentmd=go_hook.agentmd(), index=self.index, memory_root=self.memory,
                         work=self.root / "work", config=config)
            daemon.execute("DELETE FROM docs")  # so only the copy can answer
            daemon.commit()
            state = {p.name for p in self.index.parent.iterdir()}
            got = arm.ask({"uuid": "q", "cwd": str(self.root), "text": "why is the header blue on the page?"})
        self.assertEqual(got["paths"], ["memory/fact.md"], got)
        self.assertEqual(got["answered_by"], "daemon-lexical")  # no model in a scratch home
        self.assertLessEqual({p.name for p in self.index.parent.iterdir()}, state, "the ask left a record")
        self.assertEqual([p for p in home.rglob("*") if p.is_file() and current not in p.parents], [])
        self.assertEqual(sorted(self.memory.parent.rglob("*")), before)
        written = json.loads((arm.work / ".agentm-config.json").read_text(encoding="utf-8"))
        self.assertEqual(written["daemon.index_path"], str(arm.index))
        self.assertNotIn("smtp", " ".join(written))

    def test_a_tree_from_before_the_move_is_asked_through_its_own_script(self):
        arm = self.arm(self.tree(self.GOOD))
        arm.runner = mock.Mock(side_effect=subprocess.TimeoutExpired("recall", 60))
        arm.ask({"uuid": "q", "text": "why?"})
        self.assertEqual(arm.runner.call_args.args[0], [sys.executable, str(arm.recall_py), "prompt-submit"])

    def test_the_copy_is_opened_off_the_clock_and_a_binary_that_cannot_is_a_stop(self):
        arm = self.arm(self.tree(self.GOOD))
        arm.runner = mock.Mock(return_value=mock.Mock(returncode=0, stderr=""))
        arm.settle()
        argv = arm.runner.call_args.args[0]
        self.assertEqual(argv[argv.index("-index") + 1], str(arm.index))
        self.assertGreaterEqual(arm.runner.call_args.kwargs["timeout"], 60)
        arm.runner.return_value = mock.Mock(returncode=1, stderr="no such index")
        with self.assertRaisesRegex(ab.RunError, "no such index"):
            arm.settle()

    def test_a_hook_whose_search_failed_is_short(self):
        got = ab.read_answer("", "[memory-recall-prompt-submit] Loaded 0 relevant entries: (none) (engine: none — "
                                 "search declined: the search did not answer within 4900ms) (NOTHING WAS SEARCHED)\n")
        self.assertEqual((got["paths"], got["answered_by"], bool(got["short"])), ([], "nothing", True))

    def test_a_recall_that_hangs_is_short_not_empty(self):
        arm = self.arm(self.tree(self.GOOD))
        arm.runner = mock.Mock(side_effect=subprocess.TimeoutExpired("recall", 60))
        self.assertTrue(arm.ask({"uuid": "q", "text": "why?"})["short"])

    def test_a_result_file_that_cannot_be_written_stops_it_first(self):
        with mock.patch.object(ab, "run", side_effect=AssertionError("asked before checking")), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(OSError):
            ab.main(["--old", ".", "--new", ".", "--out", str(self.root)])


if __name__ == "__main__":
    unittest.main()
