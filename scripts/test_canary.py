#!/usr/bin/env python3
"""Tests for scripts/health/canary.py (task 212 step 7), and for the three
changes it leans on: the lesson compile's add-only stamps, recall's canary
wall, and the canary's ask recording nothing.

Every stage is broken in turn in a scratch vault, and the record must name that
stage. The session, trace and card stages run the real reader, trace writer and
compile (the model calls answered by a fake runner); the ask and the ordinary
session's ask run the real recall.py prompt-submit in a subprocess, which falls
back to its in-process walk because the `agentmd` on its PATH is a stub that
fails. Only the daemon's search is simulated, by a fake index over the files.

No test reaches a model, the live daemon or the live vault: `claude` on PATH is
a stub that records any call and fails, and tearDown asserts it was never run.

Run: python3 scripts/test_canary.py
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
_SKILL = _REPO / "harness" / "skills" / "memory" / "scripts"
for p in (str(_SKILL), str(_REPO / "scripts" / "health"), str(_REPO / "scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)

import canary  # noqa: E402
import episodic_trace  # noqa: E402
import lesson_compile as lc  # noqa: E402
import recall  # noqa: E402
import spend_ledger as sl  # noqa: E402

WORD = "canarybcdfghjk"


def stage(rec: dict, name: str) -> dict:
    return next(s for s in rec["stages"] if s["stage"] == name)


def _envelope(result: str, cost: float = 0.05) -> str:
    return json.dumps({"type": "result", "result": result, "total_cost_usd": cost, "is_error": False,
                       "usage": {"input_tokens": 100, "output_tokens": 50}}) + "\n"


class World:
    """The canary's outside: a model that drafts the planted lesson, a fake
    index over the vault's files, and the real recall.py. Each switch breaks
    one link."""

    def __init__(self, root: Path, memory: Path, vault: Path):
        self.root, self.memory, self.vault = root, memory, vault
        self.draft_lessons = True     # the model drafts the lesson
        self.indexes = True           # the index sees new files
        self.forgets = True           # the index drops deleted files
        self.recall_works = True      # the recall hook answers
        self.wall_holds = True        # an ordinary session is kept from the card
        self.embeds = True            # the embedder gives the card its vector
        self.indexed: set = set()
        self.embedded: set = set()
        self.embed_calls: list = []
        self.claude_calls = 0
        self.stub_bin = root / "ask-bin"
        self.stub_bin.mkdir(exist_ok=True)
        stub = self.stub_bin / "agentmd"
        stub.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        stub.chmod(0o755)

    # the compile's runner: the model and the compile's neighbour search
    def compile_runner(self, argv, input_text=None, cwd=None, timeout=60, env=None):
        if argv[0] == "claude":
            self.claude_calls += 1
            if "Draft the durable lessons" in (input_text or ""):
                cands = [] if not self.draft_lessons else [{
                    "title": f"Drain the {WORD} relay's queue before a restart", "type": "preference",
                    "lesson": f"Always drain the {WORD} relay's queue before restarting it; a restart "
                              "with a full queue drops every waiting job.",
                    "evidence": ["the operator said so"], "query": f"{WORD} relay queue restart",
                    "sessions": []}]
                return 0, _envelope(json.dumps({"candidates": cands, "sessions": []})), ""
            return 0, _envelope(json.dumps({"actions": [{
                "candidate": 1, "action": "new", "title": f"Drain the {WORD} relay's queue before a restart",
                "type": "preference",
                "body": f"Always drain the {WORD} relay's queue before you restart it. A restart with a "
                        "full queue drops every waiting job.",
                "evidence": ["the operator said so"]}]})), ""
        if Path(argv[0]).stem == "agentmd":
            return 0, json.dumps({"results": []}), ""
        raise AssertionError(f"unexpected program in the compile: {argv}")

    def _scan(self) -> list:
        out = []
        for p in sorted(self.vault.rglob("*.md")):
            rel = p.relative_to(self.vault).as_posix()
            if WORD in p.read_text(encoding="utf-8", errors="replace"):
                out.append(rel)
        return out

    # the canary's runner: the daemon's search and the recall hook
    def runner(self, argv, input_text=None, timeout=60, env=None):
        if Path(argv[0]).stem == "agentmd" and argv[1] == "embed":
            self.embed_calls.append(list(argv))
            scope = argv[argv.index("-embed-scope") + 1].split(",")
            hit = sorted(p for p in self.indexed - self.embedded
                         if p in scope or any(p.startswith(s.rstrip("/") + "/") for s in scope))
            if not self.embeds:
                return 0, json.dumps({"embedded": 0, "remaining": len(hit), "failed": len(hit),
                                      "failed_paths": hit}), ""
            self.embedded |= set(hit)
            return 0, json.dumps({"embedded": len(hit), "remaining": 0, "failed": 0, "scope": scope}), ""
        if Path(argv[0]).stem == "agentmd":
            assert "-surface" in argv and argv[argv.index("-surface") + 1] == "measure", argv
            now = set(self._scan())
            if self.indexes:
                self.indexed |= now
            if self.forgets:
                self.indexed &= now
            return 0, json.dumps({"results": [{"path": p} for p in sorted(self.indexed)]}), ""
        if argv[1].endswith("recall.py"):
            if not self.recall_works:
                return 0, "", "[memory-recall-prompt-submit] Loaded 0 relevant entries: (none)\n"
            # The daemon's hybrid ranking: a card with words and no embedding
            # loses to older notes that have both, so it is not handed over.
            if env.get(canary.ASK_ENV) == WORD and not (self.embedded & set(self._scan())):
                return 0, "", "[memory-recall-prompt-submit] Loaded 5 relevant entries: older notes\n"
            env = dict(env)
            env["PATH"] = f"{self.stub_bin}{os.pathsep}{env.get('PATH', '')}"
            if not self.wall_holds and env.get(canary.ASK_ENV) == canary.NO_WORD:
                env[canary.ASK_ENV] = WORD
            p = subprocess.run(argv, input=input_text, capture_output=True, text=True, timeout=timeout, env=env)
            return p.returncode, p.stdout, p.stderr
        raise AssertionError(f"unexpected program: {argv}")


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(os.path.realpath(self.tmp.name))
        self.vault = self.root / "vault"
        self.memory = self.vault / "agent"
        for d in ("memory/semantic", "memory/procedural", "memory/episodic"):
            (self.memory / d).mkdir(parents=True)
        (self.vault / "standards").mkdir()  # the mark of a vault the memory root sits inside
        self.state = self.root / "runner-state"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.stub_log = self.root / "stub-calls.log"
        stub = self.bin / "claude"
        stub.write_text(f"#!/bin/sh\necho claude >> '{self.stub_log}'\nexit 97\n", encoding="utf-8")
        stub.chmod(0o755)
        prefix = self.root / "prefix"
        prefix.mkdir()
        (prefix / ".agentm-config.json").write_text(json.dumps({
            "schema_version": 2, "plugins.obsidian-vault.vault_path": str(self.vault),
            "plugins.obsidian-vault.memory_root": "agent"}), encoding="utf-8")
        self._env = mock.patch.dict(os.environ, {
            "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
            "AGENTM_INSTALL_PREFIX": str(prefix),
            "AGENTM_STATE_DIR": str(self.root / "engine-state"),
            "AGENTM_RUNNER_HOME": str(self.root / "runner"),
            "AGENTM_RECALL_HISTORY": str(self.root / "recall-history.jsonl"),
            "XDG_CACHE_HOME": str(self.root / "cache"),
            "MEMORY_ROOT": str(self.memory),
        })
        self._env.start()
        os.environ.pop(canary.ASK_ENV, None)
        self.world = World(self.root, self.memory, self.vault)
        self.ledger = sl.Ledger(self.state, cap=10.0)

    def tearDown(self) -> None:
        self._env.stop()
        called = self.stub_log.read_text(encoding="utf-8") if self.stub_log.exists() else ""
        self.tmp.cleanup()
        self.assertEqual(called, "", "the real claude was reached past the injected runner")

    def canary(self, **kw) -> canary.Canary:
        kw.setdefault("ledger", self.ledger)
        kw.setdefault("runner", self.world.runner)
        return canary.Canary(memory_root=self.memory, state_dir=self.state,
                             compile_runner=self.world.compile_runner, word=WORD, wait_s=0.0,
                             sleep=lambda s: None, **kw)

    def run_canary(self, **kw) -> dict:
        return self.canary(**kw).run()

    def leftovers(self) -> list:
        return [p.relative_to(self.memory).as_posix() for p in self.memory.rglob("*.md")
                if WORD in p.read_text(encoding="utf-8", errors="replace")]

    def assertStoppedAt(self, rec: dict, stage: str) -> None:
        self.assertFalse(rec["passed"])
        self.assertEqual(rec["stopped_at"], stage, json.dumps(rec["stages"], indent=1))
        self.assertEqual(rec["stages"][-1]["stage"], "removal", "removal always runs")
        self.assertEqual(self.leftovers(), [], "nothing is left in the vault")


class TestAPassingNight(_Base):
    def test_every_stage_passes_and_nothing_is_left(self) -> None:
        rec = self.run_canary()
        self.assertTrue(rec["passed"], json.dumps(rec["stages"], indent=1))
        self.assertIsNone(rec["stopped_at"])
        self.assertEqual([s["stage"] for s in rec["stages"]], list(canary.STAGES))
        self.assertTrue(rec["removed"])
        self.assertEqual(len(rec["cards"]), 1)
        self.assertEqual(self.leftovers(), [])
        self.assertFalse(any(self.memory.rglob("episodic/*.md")), "the trace never reaches the live vault")
        self.assertAlmostEqual(rec["cost_usd"], 0.10)
        self.assertEqual(self.world.claude_calls, 2)

    def test_the_record_is_kept_and_the_work_folder_is_gone(self) -> None:
        rec = self.run_canary()
        saved = json.loads((self.state / "canary" / f"{rec['night']}.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, rec)
        self.assertEqual([p.name for p in (self.state / "canary").iterdir()], [f"{rec['night']}.json"])
        self.assertEqual(canary.last_record(self.state), rec)

    def test_the_spend_is_booked_under_canary_and_asked_for_first(self) -> None:
        self.run_canary()
        night = json.loads((self.state / "spend-ledger.json").read_text(encoding="utf-8"))
        (n,) = night["nights"].values() if "nights" in night else [night[k] for k in night if k[:2] == "20"]
        self.assertAlmostEqual(n["spent_usd"], 0.10)
        self.assertEqual(n["holds"], {}, "every hold was settled")
        self.assertIn("canary", json.dumps(n))

    def test_the_card_is_born_marked_and_the_ask_records_nothing(self) -> None:
        seen: list = []
        real = canary.Canary.stage_index

        def look(c):
            (card,) = c.cards
            seen.append((self.memory / card).read_text(encoding="utf-8"))
            return real(c)
        with mock.patch.object(canary.Canary, "stage_index", look):
            self.assertTrue(self.run_canary()["passed"])
        head = seen[0].split("\n---", 1)[0]
        self.assertIn("instrument: canary", head)
        self.assertIn(f"canary: {WORD}", head)
        for name in ("recall-history.jsonl",):
            self.assertFalse((self.root / name).exists(), "the ask wrote the recall ledger")
        es = self.root / "engine-state"
        self.assertFalse((es / "hook-delivery.jsonl").exists(), "the ask logged a delivery")
        self.assertFalse((es / "recall-sessions").exists(), "the ask remembered a session")
        self.assertFalse(any(es.rglob(".heat.json")) or any(self.memory.rglob(".heat.json")),
                         "the ask warmed a note")


class TestEachBrokenStageIsNamed(_Base):
    def test_session(self) -> None:
        with mock.patch.object(lc, "condense_claude", lambda rows: ("", [])):
            self.assertStoppedAt(self.run_canary(), "session")
        self.assertEqual(self.world.claude_calls, 0)

    def test_trace(self) -> None:
        with mock.patch.object(episodic_trace, "write_trace", lambda *a, **k: None):
            self.assertStoppedAt(self.run_canary(), "trace")
        self.assertEqual(self.world.claude_calls, 0)

    def test_card(self) -> None:
        self.world.draft_lessons = False
        rec = self.run_canary()
        self.assertStoppedAt(rec, "card")
        self.assertIn("no card holding the fact", rec["stages"][2]["detail"])

    def test_card_when_the_ledger_refuses(self) -> None:
        rec = self.run_canary(ledger=sl.Ledger(self.state, cap=0.0))
        self.assertStoppedAt(rec, "card")
        self.assertIn("cap", rec["stages"][2]["detail"])
        self.assertEqual(self.world.claude_calls, 0, "no call is made past a refusal")

    def test_index(self) -> None:
        self.world.indexes = False
        rec = self.run_canary()
        self.assertStoppedAt(rec, "index")
        self.assertEqual(len(rec["cards"]), 1, "the card was filed, and removal took it away")
        self.assertTrue(rec["stages"][-1]["ok"])

    def test_embed(self) -> None:
        self.world.embeds = False
        rec = self.run_canary()
        self.assertStoppedAt(rec, "embed")
        self.assertIn(f"refused agent/{rec['cards'][0]}", stage(rec, "embed")["detail"])

    def test_ask(self) -> None:
        self.world.recall_works = False
        self.assertStoppedAt(self.run_canary(), "ask")

    def test_hidden(self) -> None:
        self.world.wall_holds = False
        rec = self.run_canary()
        self.assertStoppedAt(rec, "hidden")
        self.assertIn("ordinary session", stage(rec, "hidden")["detail"])

    def test_removal(self) -> None:
        self.world.forgets = False
        rec = self.canary().run()
        self.assertFalse(rec["passed"])
        self.assertEqual(rec["stopped_at"], "removal")
        self.assertFalse(rec["removed"])
        self.assertIn("still returns", rec["stages"][-1]["detail"])

    def test_a_crashing_stage_is_named_with_its_error(self) -> None:
        with mock.patch.object(canary.Canary, "stage_trace", side_effect=OSError("disk gone")):
            rec = self.run_canary()
        self.assertStoppedAt(rec, "trace")
        self.assertIn("disk gone", rec["stages"][1]["detail"])


class TestSweep(_Base):
    def test_an_earlier_nights_card_is_removed_first(self) -> None:
        old = self.memory / "memory" / "semantic" / "old-canary.md"
        old.write_text("---\ntitle: old\ninstrument: canary\ncanary: canaryxxxxxxxx\n---\n\nThe canaryxxxxxxxx relay.\n",
                       encoding="utf-8")
        mention = self.memory / "memory" / "semantic" / "a-note-about-canaries.md"
        mention.write_text("---\ntitle: about\n---\n\nThe canary word canaryxxxxxxxx is in the body only.\n",
                           encoding="utf-8")
        rec = self.run_canary()
        self.assertTrue(rec["passed"])
        self.assertEqual(rec["swept"], ["memory/semantic/old-canary.md"])
        self.assertFalse(old.exists())
        self.assertTrue(mention.exists(), "a note that only mentions a word is not a canary card")


class TestReviewFindings(_Base):
    """The three defects the first review found, each failing on the code before."""

    def test_the_sweep_spares_a_real_note_with_no_frontmatter(self) -> None:
        doc = self.memory / "memory" / "semantic" / "how-the-canary-marks-its-card.md"
        doc.write_text("# How the canary marks its card\n\nEvery test card is born with:\n\n"
                       "instrument: canary\ncanary: canaryxxxxxxxx\n", encoding="utf-8")
        self.run_canary()
        self.assertTrue(doc.exists(), "the sweep deleted a real note that has no frontmatter")

    def test_a_card_filed_before_the_compile_crashes_is_still_removed(self) -> None:
        card = self.memory / "memory" / "semantic" / "drain-the-relay.md"

        def compile_then_crash():
            card.write_text(f"---\ntitle: Drain\ninstrument: canary\ncanary: {WORD}\n---\n\n"
                            f"Drain the {WORD} relay first.\n", encoding="utf-8")
            raise ValueError("raised after file_new wrote the card")
        rec = self.run_canary(compile_card=compile_then_crash)
        self.assertEqual(rec["stopped_at"], "card")
        self.assertFalse(card.exists())
        self.assertTrue(rec["removed"])

    def test_a_note_holding_the_word_without_the_mark_is_reported_not_deleted(self) -> None:
        note = self.memory / "memory" / "semantic" / "unmarked.md"

        def compile_unmarked():
            note.write_text(f"---\ntitle: Drain\n---\n\nDrain the {WORD} relay first.\n", encoding="utf-8")
            return {"new": [], "cost_usd": 0.0, "error": ""}
        rec = self.run_canary(compile_card=compile_unmarked)
        self.assertEqual(rec["stopped_at"], "card")
        self.assertTrue(note.exists(), "only a note carrying tonight's mark is deleted")
        self.assertFalse(rec["removed"])
        self.assertIn("still holds the word", rec["stages"][-1]["detail"])
        note.unlink()

    def test_hidden_fails_when_the_ordinary_recall_never_ran(self) -> None:
        real = self.world.runner

        def runner(argv, input_text=None, timeout=60, env=None):
            if argv[1].endswith("recall.py") and env.get(canary.ASK_ENV) == canary.NO_WORD:
                return 1, "", "Traceback (most recent call last):\n  ...\nTypeError: boom\n"
            return real(argv, input_text=input_text, timeout=timeout, env=env)
        c = canary.Canary(memory_root=self.memory, state_dir=self.state, runner=runner,
                          compile_runner=self.world.compile_runner, word=WORD, wait_s=0.0,
                          sleep=lambda s: None, ledger=self.ledger)
        rec = c.run()
        self.assertStoppedAt(rec, "hidden")
        self.assertIn("boom", stage(rec, "hidden")["detail"])


class TestReviewRoundTwo(_Base):
    def test_sweep_survives_a_non_utf8_note_holding_a_canary_word(self):
        bad = self.memory / "memory" / "semantic" / "latin1-note.md"
        bad.write_bytes(b"---\ntitle: caf\xe9\n---\n\nThe old word canaryxxxxxxxx.\n")
        try:
            rec = self.run_canary()
        except UnicodeDecodeError as e:
            self.fail(f"run() crashed in the sweep, no record saved: {e!r}")
        self.assertTrue(rec["passed"])
        self.assertTrue(bad.exists())

    def test_an_undeletable_old_card_is_not_reported_as_a_pass(self):
        old = self.memory / "memory" / "semantic" / "old-canary.md"
        old.write_text("---\ninstrument: canary\ncanary: canaryxxxxxxxx\n---\n\nThe canaryxxxxxxxx relay.\n",
                       encoding="utf-8")
        real = canary.Canary.remove

        def remove(c, rels):
            return [r for r in rels if r.endswith("old-canary.md")] + real(c, [r for r in rels if not r.endswith("old-canary.md")])
        with mock.patch.object(canary.Canary, "remove", remove):
            rec = self.run_canary()
        self.assertTrue(old.exists())
        self.assertFalse(rec["removed"])
        self.assertFalse(rec["passed"], "a card left in the vault is recorded as passed: True")
        self.assertEqual(rec["stopped_at"], "removal")

    def test_sweep_spares_a_note_opening_with_a_thematic_break(self):
        doc = self.memory / "memory" / "semantic" / "canary-card-format.md"
        doc.write_text("---\n\nWhat a canary test card carries:\n\n```yaml\ninstrument: canary\n"
                       "canary: canaryxxxxxxxx\n```\n\n---\n\nMore prose.\n", encoding="utf-8")
        self.run_canary()
        self.assertTrue(doc.exists(), "the sweep deleted a note that has no frontmatter")



class TestReviewRoundThree(_Base):
    def words_left(self) -> list:
        out = []
        for d, _dirs, files in os.walk(self.memory, followlinks=True):
            for f in files:
                p = Path(d) / f
                if f.endswith(".md") and WORD in p.read_text(encoding="utf-8", errors="replace"):
                    out.append(str(p))
        return out

    def test_a_known_card_is_deleted_even_if_the_scan_fails(self):
        real = canary.Canary.notes_holding
        calls = {"n": 0}

        def scan(c, pattern):
            if isinstance(pattern, str):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise PermissionError(13, "a folder could not be read")
            return real(c, pattern)
        with mock.patch.object(canary.Canary, "notes_holding", scan):
            rec = self.run_canary()
        self.assertTrue(rec["cards"])
        self.assertEqual(self.words_left(), [], "tonight's known card was left in the vault")
        self.assertEqual(rec["stopped_at"], "removal")
        self.assertIn("could not look through every folder", rec["stages"][-1]["detail"])
        self.assertFalse(rec["removed"])

    def test_a_card_under_a_symlinked_folder_is_found_and_removed(self):
        elsewhere = self.root / "real-memory"
        (self.memory / "memory").rename(elsewhere)
        (self.memory / "memory").symlink_to(elsewhere, target_is_directory=True)
        rec = self.run_canary()
        self.assertEqual(self.words_left(), [], "a card under a symlinked folder was left")
        if rec["removed"]:
            self.assertEqual(rec["stages"][-1]["ok"], True)

    def test_an_unreadable_folder_fails_removal_instead_of_passing(self):
        # The walk meets a folder it can't list (chmod can't make one on
        # Windows, so the error is reported the way os.walk reports it).
        real_walk = os.walk

        def walk(top, *a, **kw):
            onerror = kw.get("onerror")
            if onerror is not None:
                onerror(PermissionError(13, "Permission denied", str(Path(top) / "memory" / "locked")))
            return real_walk(top, *a, **kw)
        with mock.patch.object(canary.os, "walk", walk):
            rec = self.run_canary()
        self.assertFalse(rec["passed"])
        self.assertEqual(rec["stopped_at"], "removal")
        self.assertFalse(rec["removed"])
        self.assertEqual(self.words_left(), [], "tonight's known card was left in the vault")


class TestEmbedStage(_Base):
    """The live night of 2026-12-20 stopped at ask: the daemon had the card's
    words but no embedding, and its hybrid ranking put five older notes first.
    The embed stage gives the card its vector before the ask."""

    def answer(self, code: int, out: str, err: str = ""):
        world = self.world.runner

        def runner(argv, input_text=None, timeout=60, env=None):
            if Path(argv[0]).stem == "agentmd" and argv[1] == "embed":
                return code, out, err
            return world(argv, input_text=input_text, timeout=timeout, env=env)
        return runner

    def test_the_embed_names_the_card_alone_and_comes_before_the_ask(self) -> None:
        rec = self.run_canary()
        self.assertTrue(rec["passed"], json.dumps(rec["stages"], indent=1))
        self.assertEqual(len(self.world.embed_calls), 1)
        argv = self.world.embed_calls[0]
        card = "agent/" + rec["cards"][0]
        self.assertEqual(argv[argv.index("-embed-scope") + 1], card, "the scope is the card's own path")
        self.assertIn("-json", argv)
        self.assertNotIn("-surface", argv)
        names = [s["stage"] for s in rec["stages"]]
        self.assertLess(names.index("embed"), names.index("ask"))

    def test_without_the_embed_the_ask_fails_as_it_did_live(self) -> None:
        with mock.patch.object(canary.Canary, "stage_embed", return_value=(True, "skipped")):
            rec = self.run_canary()
        self.assertStoppedAt(rec, "ask")

    def test_a_failed_embed_run_is_named_with_its_error(self) -> None:
        rec = self.run_canary(runner=self.answer(1, "", "no embedder to run the backfill with\n"))
        self.assertStoppedAt(rec, "embed")
        self.assertIn("exited 1: no embedder", stage(rec, "embed")["detail"])

    def test_an_embed_that_cannot_be_started_is_named(self) -> None:
        world = self.world.runner

        def runner(argv, input_text=None, timeout=60, env=None):
            if Path(argv[0]).stem == "agentmd" and argv[1] == "embed":
                raise subprocess.TimeoutExpired(argv, timeout)
            return world(argv, input_text=input_text, timeout=timeout, env=env)
        rec = self.run_canary(runner=runner)
        self.assertStoppedAt(rec, "embed")
        self.assertIn("TimeoutExpired", stage(rec, "embed")["detail"])

    def test_reports_that_prove_nothing_fail(self) -> None:
        cases = {
            "not json": "embedded 1 notes",
            "not a dict": "[1]",
            "no counts": json.dumps({"model": "m"}),
            "a count that is not a number": json.dumps({"embedded": "1", "remaining": 0, "failed": 0}),
            "a true for a count": json.dumps({"embedded": True, "remaining": 0, "failed": 0}),
            "left to embed": json.dumps({"embedded": 0, "remaining": 1, "failed": 0}),
            "nothing embedded": json.dumps({"embedded": 0, "remaining": 0, "failed": 0}),
            "stalled": json.dumps({"embedded": 0, "remaining": 0, "failed": 0, "stalled": True}),
            "refused": json.dumps({"embedded": 0, "remaining": 1, "failed": 1}),
            "one embedded, one still pending": json.dumps({"embedded": 1, "remaining": 1, "failed": 0}),
        }
        for name, out in cases.items():
            with self.subTest(name):
                rec = self.run_canary(runner=self.answer(0, out))
                self.assertStoppedAt(rec, "embed")


    def test_a_refusal_names_the_note_the_daemon_refused(self) -> None:
        out = json.dumps({"embedded": 1, "remaining": 1, "failed": 1,
                          "failed_paths": ["agent/memory/semantic/b-card.md"]})
        rec = self.run_canary(runner=self.answer(0, out))
        self.assertStoppedAt(rec, "embed")
        self.assertIn("refused agent/memory/semantic/b-card.md", stage(rec, "embed")["detail"])

    def test_no_card_or_a_comma_never_widens_the_scope(self) -> None:
        for cards in ([], ["memory/semantic/a,b.md"]):
            with self.subTest(cards=cards):
                self.world.embed_calls.clear()
                c = self.canary()
                c.cards = list(cards)
                ok, _detail = c.stage_embed()
                self.assertFalse(ok)
                self.assertEqual(self.world.embed_calls, [], "no embed is run with an unsafe scope")


class TestSlowAsk(_Base):
    """The scheduled night of 2026-12-21 stopped at ask with the card embedded:
    the daemon needed longer than a session waits, and the search recall fell
    back to missed the card."""

    LATE = (f"{canary.LOADED_LINE} 0 relevant entries: (none) (engine: in-process — daemon declined: "
            "agentmd did not answer within 500ms)\n")

    def night(self, *served: bool) -> dict:
        """A night whose asks are handed the card or not, in turn."""
        world, left = self.world.runner, list(served)
        self.asks: list = []

        def runner(argv, input_text=None, timeout=60, env=None):
            if argv[1].endswith("recall.py") and env.get(canary.ASK_ENV) == WORD:
                self.asks.append(env.get("RECALL_BUDGET_MS"))
                if not left.pop(0):
                    return 0, "", self.LATE
                return 0, f"- `{self.world._scan()[0]}`\n", (
                    f"{canary.LOADED_LINE} 1 relevant entries: x (engine: daemon, 90ms, mode=hybrid, "
                    f"scope=vault, terms: '{WORD}')\n")
            return world(argv, input_text=input_text, timeout=timeout, env=env)
        with mock.patch.dict(os.environ, {"RECALL_BUDGET_MS": "9999"}):
            return self.run_canary(runner=runner)

    def test_a_card_handed_over_in_a_sessions_time_is_a_clean_pass(self) -> None:
        rec = self.night(True)
        self.assertTrue(rec["passed"], json.dumps(rec["stages"], indent=1))
        self.assertIs(rec["ask_needed_longer"], False)
        self.assertEqual(self.asks, [None], "asked once, with the hook's own limits")
        self.assertIn("(engine: daemon, 90ms, mode=hybrid)", stage(rec, "ask")["detail"])
        self.assertNotIn(WORD, stage(rec, "ask")["detail"], "the line's searched terms are left out")
        self.assertNotIn("a real session", canary.describe(rec))

    def test_a_card_only_the_longer_ask_got_passes_and_says_so(self) -> None:
        rec = self.night(False, True)
        self.assertTrue(rec["passed"], json.dumps(rec["stages"], indent=1))
        self.assertIs(rec["ask_needed_longer"], True)
        self.assertEqual(self.asks, [None, str(canary.ASK_BUDGET_MS)])
        self.assertIn("a real session would have missed it", canary.describe(rec))
        self.assertIn("agentmd did not answer within 500ms", canary.describe(rec), "and why")

    def test_a_card_neither_ask_got_stops_the_night(self) -> None:
        rec = self.night(False, False)
        self.assertStoppedAt(rec, "ask")
        self.assertIsNone(rec["ask_needed_longer"])
        self.assertIn("first ask: in-process", stage(rec, "ask")["detail"])

    def test_a_night_that_never_asked_does_not_say(self) -> None:
        self.world.indexes = False
        self.assertIsNone(self.run_canary()["ask_needed_longer"])

    def test_the_ordinary_ask_has_the_longer_time_too(self) -> None:
        seen = []
        world = self.world.runner

        def runner(argv, input_text=None, timeout=60, env=None):
            if argv[1].endswith("recall.py") and env.get(canary.ASK_ENV) == canary.NO_WORD:
                seen.append(env.get("RECALL_BUDGET_MS"))
            return world(argv, input_text=input_text, timeout=timeout, env=env)
        self.assertTrue(self.run_canary(runner=runner)["passed"])
        self.assertEqual(seen, [str(canary.ASK_BUDGET_MS)])

    def test_an_ordinary_ask_that_searched_nothing_proves_nothing(self) -> None:
        # The words are recall's own: a daemon that hangs for the whole budget
        # leaves the slower search no time, and the hook still says "Loaded 0".
        err = io.StringIO()

        def hang(argv, **kw):
            # Well past the limit: a coarse clock (Windows) can end an exact
            # sleep a few milliseconds early, and the walk then finishes.
            time.sleep(kw["timeout"] + 0.3)
            raise subprocess.TimeoutExpired(argv, kw["timeout"])
        (self.memory / "memory/semantic/a.md").write_text("---\ntitle: a\n---\nThe relay.\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {recall.CANARY_ASK_ENV: canary.NO_WORD}), \
                mock.patch.object(recall.subprocess, "run", hang):
            recall.prompt_submit(vault=self.memory, prompt="what about the relay queue",
                                 budget_ms=recall.PROMPT_SUBMIT_BUDGET_MS + 100,
                                 stdout=io.StringIO(), stderr=err)
        self.assertIn(canary.UNSEARCHED, err.getvalue())
        world = self.world.runner

        def runner(argv, input_text=None, timeout=60, env=None):
            if argv[1].endswith("recall.py") and env.get(canary.ASK_ENV) == canary.NO_WORD:
                return 0, "", err.getvalue()
            return world(argv, input_text=input_text, timeout=timeout, env=env)
        rec = self.run_canary(runner=runner)
        self.assertStoppedAt(rec, "hidden")
        self.assertTrue(rec["removed"])

    def test_what_answered_is_read_whole(self) -> None:
        for line, want in (
                (" (engine: in-process — daemon declined: agentmd could not be run (PermissionError))",
                 "in-process — daemon declined: agentmd could not be run (PermissionError)"),
                (f" (engine: daemon, 9ms, mode=lexical, scope=vault, terms: '{WORD}') [note]\nmore",
                 "daemon, 9ms, mode=lexical"),
                (" (engine: in-process — daemon declined: x) (NOTHING WAS SEARCHED — y)\n",
                 "in-process — daemon declined: x")):
            with self.subTest(line=line):
                self.assertEqual(canary._ANSWER.search(canary.LOADED_LINE + line).group(1), want)

    def daemon_limit(self, budget_ms: int, ask: str) -> float:
        """How long recall would let the daemon take, in seconds."""
        seen = []

        def run(argv, **kw):
            seen.append(kw["timeout"])
            return subprocess.CompletedProcess(argv, 0, json.dumps({"results": []}), "")
        with mock.patch.dict(os.environ, {recall.CANARY_ASK_ENV: ask}), \
                mock.patch.object(recall.subprocess, "run", run):
            recall.prompt_submit(vault=self.memory, prompt="what about the relay queue", budget_ms=budget_ms,
                                 stdout=io.StringIO(), stderr=io.StringIO())
        return seen[0]

    def test_only_the_canarys_longer_ask_outlasts_a_sessions_limit(self) -> None:
        limit = recall.DAEMON_BUDGET_MS / 1000
        longer = self.daemon_limit(canary.ASK_BUDGET_MS, WORD)
        self.assertGreater(longer, limit * 4)
        self.assertLessEqual(longer, canary.ASK_BUDGET_MS / 1000)
        self.assertEqual(self.daemon_limit(canary.ASK_BUDGET_MS, ""), limit, "a session, whatever its budget")
        self.assertLessEqual(self.daemon_limit(recall.PROMPT_SUBMIT_BUDGET_MS, WORD), limit, "the first ask")


class TestCli(_Base):
    def test_the_last_line_is_the_cost_and_a_failure_exits_1(self) -> None:
        self.world.indexes = False
        made = self.canary()
        buf = io.StringIO()
        with mock.patch.object(canary, "Canary", lambda **kw: made), redirect_stdout(buf):
            code = canary.main(["run"])
        self.assertEqual(code, 1)
        last = json.loads(buf.getvalue().strip().splitlines()[-1])
        self.assertEqual(last["stopped_at"], "index")
        self.assertAlmostEqual(last["total_cost_usd"], 0.10)
        self.assertIn("stopped at index", buf.getvalue())

    def test_a_pass_exits_0(self) -> None:
        made = self.canary()
        buf = io.StringIO()
        with mock.patch.object(canary, "Canary", lambda **kw: made), redirect_stdout(buf):
            self.assertEqual(canary.main(["run"]), 0)
        self.assertIn("passed every stage", buf.getvalue())

    def test_no_memory_root_exits_2_and_spends_nothing(self) -> None:
        buf = io.StringIO()
        with mock.patch.object(canary, "memory_root", lambda: None), redirect_stdout(buf):
            self.assertEqual(canary.main(["run"]), 2)
        self.assertEqual(json.loads(buf.getvalue().strip().splitlines()[-1]), {"total_cost_usd": 0.0})


class TestRecallWall(unittest.TestCase):
    CARD = {"instrument": "canary", "canary": WORD, "title": "x"}

    def test_a_canary_card_is_hidden_from_any_other_process(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(recall.CANARY_ASK_ENV, None)
            self.assertTrue(recall._unserved(self.CARD))
            os.environ[recall.CANARY_ASK_ENV] = "-"
            self.assertTrue(recall._unserved(self.CARD))
            os.environ[recall.CANARY_ASK_ENV] = "canaryzzzzzzzz"
            self.assertTrue(recall._unserved(self.CARD), "another night's word does not lift it")
            os.environ[recall.CANARY_ASK_ENV] = WORD
            self.assertFalse(recall._unserved(self.CARD))

    def test_a_card_with_no_word_is_hidden_from_everyone(self) -> None:
        with mock.patch.dict(os.environ, {recall.CANARY_ASK_ENV: ""}):
            self.assertTrue(recall._unserved({"instrument": "canary"}))

    def test_other_notes_are_untouched(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(recall.CANARY_ASK_ENV, None)
            self.assertFalse(recall._unserved({"title": "x"}))
            self.assertFalse(recall._unserved({"instrument": "eval-canary", "lifecycle": "pinned"}))

    def test_the_ask_searches_as_a_measurement(self) -> None:
        seen = {}

        def run(argv, **kw):
            seen["argv"] = argv
            return subprocess.CompletedProcess(argv, 0, json.dumps({"results": []}), "")
        for value, want in (("", False), (WORD, True)):
            with mock.patch.dict(os.environ, {recall.CANARY_ASK_ENV: value}), \
                    mock.patch.object(recall.subprocess, "run", run):
                recall._daemon_search(vault=Path(tempfile.gettempdir()), query_text="relay queue")
            got = "-surface" in seen["argv"] and seen["argv"][seen["argv"].index("-surface") + 1] == "measure"
            self.assertEqual(got, want, seen["argv"])


class TestCompileStamps(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)
        for d in ("memory/semantic", "memory/procedural"):
            (self.vault / d).mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_stamps_refuse_every_decision_but_a_new_card(self) -> None:
        for op in ("update", "supersede", "noop"):
            decision = mock.Mock(op=op)
            with mock.patch("filing_engine.decide", return_value=decision), \
                    mock.patch("filing_engine.apply") as apply:
                got = lc.file_new(self.vault, project=lc.GENERAL, title="T", mtype="fix", body="B",
                                  evidence=[], day="2026-12-20", stamps={"instrument": "canary"})
            self.assertIsNone(got, op)
            apply.assert_not_called()

    def test_stamps_ride_on_the_new_card(self) -> None:
        decision = mock.Mock(op="add")
        with mock.patch("filing_engine.decide", return_value=decision), \
                mock.patch("filing_engine.apply", return_value=self.vault / "x.md") as apply:
            lc.file_new(self.vault, project=lc.GENERAL, title="T", mtype="fix", body="B", evidence=[],
                        day="2026-12-20", stamps={"instrument": "canary", "canary": WORD})
        extra = apply.call_args.kwargs["extra"]
        self.assertEqual((extra["instrument"], extra["canary"]), ("canary", WORD))

    def test_a_stamped_night_never_augments_or_retitles(self) -> None:
        target = self.vault / "memory" / "procedural" / "drain-relays.md"
        target.write_text("---\ntitle: Drain relays\ntype: workflow\n---\n\nDrain first.\n", encoding="utf-8")
        before = target.read_text(encoding="utf-8")

        def runner(argv, input_text=None, cwd=None, timeout=60, env=None):
            if argv[0] == "claude":
                if "Draft the durable lessons" in (input_text or ""):
                    body = {"candidates": [{"title": "Drain", "type": "workflow", "lesson": "Drain first.",
                                            "query": "drain relay", "sessions": ["abcd1234"]}],
                            "sessions": [{"session": "abcd1234", "title": "New title", "outcome": "x"}]}
                else:
                    body = {"actions": [{"candidate": 1, "action": "augment", "target": "N1",
                                         "kind": "evidence", "added": "Seen again."}]}
                return 0, _envelope(json.dumps(body)), ""
            return 0, json.dumps({"results": [{"path": "memory/procedural/drain-relays.md", "title": "Drain relays",
                                               "type": "workflow", "lifecycle": "active"}]}), ""
        night = lc.Night(settings=lc.Settings(), runner=runner, memory_root=self.vault, vault_root=self.vault,
                         day="2026-12-20", stamps={"instrument": "canary", "canary": WORD})
        with mock.patch.object(lc, "apply_session_summaries") as summaries:
            rep = lc.compile_project(night, lc.GENERAL, slices=[{"host": lc.CLAUDE, "session": "abcd1234-x",
                                                                 "text": "OPERATOR: drain"}],
                                     automemory=[], history=[], traces=[])
        summaries.assert_not_called()
        self.assertEqual(rep["augmented"], [])
        self.assertEqual(rep["dropped"], 1)
        self.assertEqual(target.read_text(encoding="utf-8"), before)

    def test_a_named_check_always_asks_the_ledger(self) -> None:
        ledger = mock.Mock(mode="fixed")
        ledger.left.return_value = 5.0
        ledger.ask.side_effect = sl.Stopped(sl.CAP, "stopped at cap")

        def never(*a, **k):
            raise AssertionError("a refused call was made")
        night = lc.Night(settings=lc.Settings(), runner=never, memory_root=self.vault, vault_root=self.vault,
                         day="2026-12-20", ledger=ledger, check="canary", always_ask=True)
        self.assertTrue(night.claude("prompt", 0.0).stopped)
        self.assertEqual(ledger.ask.call_args.args[0], "canary")
        ledger.record.assert_not_called()

    def test_without_always_ask_a_fixed_ledger_only_books(self) -> None:
        ledger = mock.Mock(mode="fixed")
        night = lc.Night(settings=lc.Settings(), runner=lambda *a, **k: (0, _envelope("x", 0.02), ""),
                         memory_root=self.vault, vault_root=self.vault, day="2026-12-20", ledger=ledger)
        night.claude("prompt", 0.0)
        ledger.ask.assert_not_called()
        self.assertEqual(ledger.record.call_args.args[0], lc.CHECK)


if __name__ == "__main__":
    unittest.main()
