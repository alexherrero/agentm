#!/usr/bin/env python3
"""test_model_release_watch.py — the daily check for a new Claude or Gemini model.

No model call and no network: the two sources are injected, and every state and
vault path is a scratch directory. The page and `agy models` texts below are
trimmed copies of what the live sources print.
"""
from __future__ import annotations

import itertools
import json
import os
import plistlib
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "scripts"))
sys.path.insert(0, str(_REPO / "harness" / "skills" / "memory" / "scripts"))

import model_release_watch as mrw  # noqa: E402
from engine_state_isolation import isolate_module  # noqa: E402

AGY = (
    "Fetching available models...\n"
    "gemini-4-neon-high\tGemini 4 Neon (High)\n"
    "gemini-4-neon-low\tGemini 4 Neon (Low)\n"
    "gemini-4-carbon-medium\tGemini 4 Carbon (Medium)\n"
    "gemini-pro-orchestrator-neon\tOrchestrator (Neon)\n"
    "claude-opus-5-5-high\tClaude Opus 5.5 (High)\n"
    "claude-sonnet-5-5-low\tClaude Sonnet 5.5 (Low)\n"
)

PAGE = (
    "---\ntitle: Models overview\n---\n\n# Models overview\n\n"
    "| Feature | Claude Fable 5.2 | Claude Opus 5.5 | Claude Sonnet 5.5 | Claude Haiku 5.5 |\n"
    "| :---- | :---- | :---- | :---- | :---- |\n"
    "| Description | a | b | c | d |\n"
    "| Claude API ID | `claude-fable-5-2` | `claude-opus-5-5` | `claude-sonnet-5-5` | `claude-haiku-5-5` |\n"
    "| Claude API alias | `claude-fable-5-2` | `claude-opus-5-5` | `claude-sonnet-5-5` | `claude-haiku-5-5` |\n"
)

# The two sentences of Claude Code's model page, and lines near them that say nothing about a model.
CLAUDE_CODE_PAGE = (
    "> Use Claude Code v2.1.354 or later with Opus 5.5 and Sonnet 5.5. Run `claude update` to upgrade.\n"
    "> Fable 5.2 requires Claude Code v2.1.321 or later, and Fable 5.1 requires v2.1.257 or later. If a request\n"
    "use Claude Code v2.1.340 or later with [feature flags](x). Requires Claude Code v2.1.400 or later.\n"
    "* v2.1.399 or later, on Fable 5.1 or later, or on version 5.5 or later of Opus\n"
)

DAY1 = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
DAY2 = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def page_with(*extra_ids: str) -> str:
    """The overview page with more ids in its `Claude API ID` row."""
    cells = "".join(f" `{i}` |" for i in extra_ids)
    return PAGE.replace("`claude-haiku-5-5` |\n| Claude API alias",
                        "`claude-haiku-5-5` |" + cells + "\n| Claude API alias", 1)


class Scratch(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        root = Path(self._td.name)
        self.state = root / "state"
        self.tasks = root / "vault" / "projects" / "agentm" / "tasks"
        (self.tasks / "218-an-old-task").mkdir(parents=True)
        (root / "vault" / "projects" / "agentm" / "completed" / "tasks" / "229-a-done-task").mkdir(parents=True)
        self.page, self.agy = PAGE, AGY
        self.pins, self.pins_note = [], ""
        self.claude_page, self.installed = CLAUDE_CODE_PAGE, ("2.1.356", "")
        self.no_row, self.tables_note = {"price": [], "routing": []}, ""

    def tables(self, keys):
        return {t: [k for k in keys if k not in missing] for t, missing in self.no_row.items()}, self.tables_note

    def run_check(self, now=DAY1, **kw):
        return mrw.run_check(
            now=now, state_dir=self.state, tasks_dir=kw.pop("tasks_dir", self.tasks),
            fetch=lambda url: self.claude_page if url == mrw.CLAUDE_CODE_URL else self.page, agy=lambda: self.agy,
            preferences=lambda: (self.pins, self.pins_note), tables=self.tables, claude=lambda: self.installed, **kw)

    def lineup(self) -> dict:
        """`{(family, version): (first seen, removed)}` for the Gemini models."""
        return {(family, version): (e["first_seen"], e.get("removed")) for family, versions in
                mrw.read_seen(self.state)["gemini"]["lineup"].items() for version, e in versions.items()}


class KeyAndDiff(unittest.TestCase):
    def test_a_redated_snapshot_and_an_effort_level_are_the_same_model(self):
        self.assertEqual(mrw.model_key("claude-opus-4-5-20251101"), "claude-opus-4-5")
        self.assertEqual(mrw.model_key("claude-opus-4-5"), "claude-opus-4-5")
        self.assertEqual(mrw.model_key("claude-sonnet-5-5-LOW"), "claude-sonnet-5-5")
        self.assertEqual(mrw.model_key("gemini-4-neon-xhigh"), "gemini-4-neon")
        self.assertEqual(mrw.model_key("claude-opus-4-5-20251101-high"), "claude-opus-4-5")
        self.assertEqual(mrw.model_key("gemini-pro-orchestrator-argon"), "gemini-pro-orchestrator-argon")

    def test_a_new_version_and_a_new_family_are_new_models(self):
        self.assertNotEqual(mrw.model_key("claude-opus-5-5"), mrw.model_key("claude-opus-5-6"))
        self.assertNotEqual(mrw.model_key("gemini-4-neon-high"), mrw.model_key("gemini-4-xenon-high"))

    def test_first_run_is_a_seed_not_a_bump(self):
        self.assertEqual(mrw.model_bumped(None, {"a", "b"}), [])
        self.assertEqual(mrw.model_bumped({"a"}, {"a", "c", "b"}), ["b", "c"])
        self.assertEqual(mrw.model_bumped({"a", "b"}, {"a"}), [])

    def test_pretty_names(self):
        self.assertEqual(mrw.pretty("claude-opus-5-5"), "Claude Opus 5.5")
        self.assertEqual(mrw.pretty("gemini-4-neon"), "Gemini 4 Neon")


class Parsers(unittest.TestCase):
    def test_agy_models_groups_by_provider_and_drops_effort(self):
        out = mrw.parse_agy_models(AGY)
        self.assertEqual(sorted(out["gemini"]), ["gemini-4-carbon", "gemini-4-neon", "gemini-pro-orchestrator-neon"])
        self.assertEqual(out["gemini"]["gemini-4-neon"], "Gemini 4 Neon")
        self.assertEqual(out["gemini"]["gemini-pro-orchestrator-neon"], "Orchestrator (Neon)")
        self.assertEqual(sorted(out["claude"]), ["claude-opus-5-5", "claude-sonnet-5-5"])

    def test_the_overview_page_gives_the_current_lineup_with_names(self):
        out = mrw.parse_claude_overview(PAGE)
        self.assertEqual(sorted(out), ["claude-fable-5-2", "claude-haiku-5-5", "claude-opus-5-5", "claude-sonnet-5-5"])
        self.assertEqual(out["claude-fable-5-2"], "Claude Fable 5.2")

    def test_a_redesigned_page_raises_rather_than_returning_nothing(self):
        with self.assertRaises(ValueError):
            mrw.parse_claude_overview("# Models\n\nNo table here.\n")
        with self.assertRaises(ValueError):
            mrw.parse_claude_overview("| Feature | A |\n| Claude API ID | none |\n")


class TheCheck(Scratch):
    def test_the_first_run_seeds_both_lists_and_fires_nothing(self):
        report = self.run_check()
        self.assertEqual(sorted(report["seeded"]), ["claude", "gemini"])
        self.assertEqual(report["new"], [])
        self.assertEqual(mrw.read_releases(self.state), [])
        seen = mrw.read_seen(self.state)
        self.assertIn("claude-fable-5-2", seen["claude"]["models"])
        self.assertEqual(seen["claude"]["models"]["claude-opus-5-5"]["first_seen"], "2026-12-12")
        # nothing was staged
        self.assertEqual(sorted(p.name for p in self.tasks.iterdir()), ["218-an-old-task"])

    def test_the_same_lists_again_fire_nothing(self):
        self.run_check()
        report = self.run_check(now=DAY2)
        self.assertEqual((report["new"], report["seeded"]), ([], []))

    def test_a_new_claude_model_records_a_release_and_stages_a_queued_task(self):
        self.run_check()
        self.page = page_with("claude-fable-5-3")
        report = self.run_check(now=DAY2)
        (rel,) = report["new"]
        self.assertEqual((rel["provider"], rel["first_seen"], rel["due"]), ("claude", "2026-12-13", "2026-12-20"))
        self.assertEqual(rel["task"], "re-audit-the-harness-for-claude-fable-5-3")
        # numbered past both tasks/ and completed/tasks/
        self.assertEqual(rel["task_dir"], "230-re-audit-the-harness-for-claude-fable-5-3")
        folder = self.tasks / rel["task_dir"]
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["plan.md", "progress.md", "spec.md", "tracker.md"])
        self.assertEqual(mrw.tracker_status(self.tasks, rel["task_dir"]), "queued")
        spec = (folder / "spec.md").read_text(encoding="utf-8")
        self.assertIn("218-audit-the-harness-for-hobbling", spec)
        self.assertIn("/claude-api prompt-audit", spec)
        self.assertLess(spec.index("1. Release bookkeeping"), spec.index("2. Prompt audit"))
        self.assertIn("```text", spec)
        self.assertEqual(mrw.read_releases(self.state)[0]["task_dir"], rel["task_dir"])
        # the next run, with the page unchanged, stages nothing more
        again = self.run_check(now=DAY2)
        self.assertEqual(again["new"], [])
        self.assertEqual(len([p for p in self.tasks.iterdir() if "re-audit" in p.name]), 1)
        self.assertEqual(len(mrw.read_releases(self.state)), 1)

    def test_a_new_gemini_family_fires_and_an_effort_level_does_not(self):
        self.run_check()
        self.agy = AGY + "gemini-4-neon-xhigh\tGemini 4 Neon (XHigh)\n"
        self.assertEqual(self.run_check(now=DAY2)["new"], [])
        self.agy += "gemini-4-xenon-high\tGemini 4 Xenon (High)\n"
        (rel,) = self.run_check(now=DAY2)["new"]
        self.assertEqual((rel["provider"], rel["name"]), ("gemini", "Gemini 4 Xenon"))

    def test_a_redated_snapshot_of_a_known_model_fires_nothing(self):
        self.run_check()
        self.page = page_with("claude-opus-5-5-20261215")
        self.assertEqual(self.run_check(now=DAY2)["new"], [])

    def test_agy_alone_can_fire_a_claude_model_once_the_page_has_seeded(self):
        self.run_check()
        self.agy += "claude-opus-5-6-high\tClaude Opus 5.6 (High)\n"
        self.page = "<html>unreachable</html>"  # the page no longer parses
        report = self.run_check(now=DAY2)
        (rel,) = report["new"]
        self.assertEqual(rel["name"], "Claude Opus 5.6")
        self.assertFalse(report["status"]["claude"]["ok"])

    def test_two_models_the_same_day_are_one_release_one_task(self):
        self.run_check()
        self.page = page_with("claude-opus-5-6", "claude-sonnet-5-6")
        report = self.run_check(now=DAY2)
        (rel,) = report["new"]
        self.assertEqual(len(rel["models"]), 2)
        self.assertEqual(rel["name"], "Claude Opus 5.6 and Claude Sonnet 5.6")
        self.assertEqual(len([p for p in self.tasks.iterdir() if "re-audit" in p.name]), 1)

    def test_an_unreadable_claude_page_is_data_and_never_seeds_a_partial_list(self):
        self.page = "<html>no table</html>"
        report = self.run_check()
        self.assertEqual(report["seeded"], ["gemini"])
        self.assertFalse(report["status"]["claude"]["ok"])
        self.assertIn("Claude API ID", report["status"]["claude"]["error"])
        self.assertNotIn("claude", mrw.read_seen(self.state))
        # the page comes back: it seeds then, and nothing fires for its models
        self.page = PAGE
        report = self.run_check(now=DAY2)
        self.assertEqual((report["seeded"], report["new"]), (["claude"], []))

    def test_a_source_that_raises_does_not_raise_out_of_the_check(self):
        def boom(*_a, **_k):
            raise OSError("network is down")
        report = mrw.run_check(now=DAY1, state_dir=self.state, tasks_dir=self.tasks, fetch=boom, agy=boom,
                               preferences=lambda: ([], ""), tables=self.tables, claude=lambda: self.installed)
        self.assertFalse(report["status"]["claude"]["ok"])
        self.assertFalse(report["status"]["gemini"]["ok"])
        self.assertEqual(report["seeded"], [])

    def test_a_missing_agy_reads_as_data(self):
        def missing():
            raise FileNotFoundError("agy")
        report = mrw.run_check(now=DAY1, state_dir=self.state, tasks_dir=self.tasks,
                               fetch=lambda u: PAGE, agy=missing, preferences=lambda: ([], ""),
                               tables=self.tables, claude=lambda: self.installed)
        self.assertEqual(report["status"]["gemini"]["error"], "agy is not installed")
        self.assertEqual(report["seeded"], ["claude"])

    def test_a_flood_of_new_models_is_a_changed_source_and_fires_nothing(self):
        self.run_check()
        self.page = page_with(*[f"claude-newname-{i}" for i in range(mrw.MAX_AT_ONCE + 1)])
        report = self.run_check(now=DAY2)
        self.assertEqual(report["new"], [])
        self.assertEqual(report["source_change"], ["claude"])
        self.assertIn("changed source", report["status"]["claude"]["error"])
        # and they are not announced a day later either
        self.assertEqual(self.run_check(now=DAY2)["new"], [])

    def test_dry_run_writes_nothing(self):
        report = self.run_check(dry_run=True)
        self.assertEqual(sorted(report["seeded"]), ["claude", "gemini"])
        self.assertFalse(self.state.exists())
        self.run_check()
        self.page = page_with("claude-fable-5-3")
        self.run_check(now=DAY2, dry_run=True)
        self.assertEqual(mrw.read_releases(self.state), [])
        self.assertEqual(sorted(p.name for p in self.tasks.iterdir()), ["218-an-old-task"])

    def test_no_vault_records_the_release_without_a_task(self):
        self.run_check()
        self.page = page_with("claude-fable-5-3")
        (rel,) = self.run_check(now=DAY2, tasks_dir=None)["new"]
        self.assertIsNone(rel["task_dir"])
        self.assertEqual(mrw.read_releases(self.state)[0]["name"], "Claude Fable 5.3")

    def test_staging_is_idempotent(self):
        self.run_check()
        self.page = page_with("claude-fable-5-3")
        (rel,) = self.run_check(now=DAY2)["new"]
        again = mrw.stage_task(self.tasks, rel)
        self.assertEqual(again, rel["task_dir"])
        self.assertEqual(len([p for p in self.tasks.iterdir() if "re-audit" in p.name]), 1)

    def test_the_staged_tracker_passes_the_tracker_schema_shape(self):
        self.run_check()
        self.page = page_with("claude-fable-5-3")
        (rel,) = self.run_check(now=DAY2)["new"]
        text = (self.tasks / rel["task_dir"] / "tracker.md").read_text(encoding="utf-8")
        for field in ("kind: tracker", "status: queued", f"task: {rel['task_dir']}", "project: agentm"):
            self.assertIn(field, text)
        for heading in ("## Objective", "## State", "## Next", "## Outcome"):
            self.assertIn(heading, text)


DAY3 = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
NEON = "gemini-4-neon-high\tGemini 4 Neon (High)\ngemini-4-neon-low\tGemini 4 Neon (Low)\n"


class ARename(Scratch):
    """Crickets task 113: a new id for a model already seen is not a release."""

    def quiet(self, report):
        self.assertEqual((report["new"], report["removed"], report["source_change"]), ([], [], []))

    def test_an_id_that_drops_its_version_is_neither_a_release_nor_a_removal(self):
        self.run_check()
        self.agy = AGY.replace(NEON, "gemini-neon-high\tGemini Neon (High)\n")
        self.quiet(self.run_check(now=DAY2))
        self.quiet(self.run_check(now=DAY3))
        self.assertEqual(self.lineup()[("gemini neon", "4")], ("2026-12-12", None))
        self.assertNotIn(("gemini neon", ""), self.lineup())
        self.assertEqual(mrw.read_releases(self.state), [])
        self.assertEqual(sorted(p.name for p in self.tasks.iterdir()), ["218-an-old-task"])

    def test_the_next_version_after_a_rename_is_still_a_release(self):
        # The rename drops the 4; the entry has to remember it, or 5 looks like the same model.
        self.run_check()
        self.agy = AGY.replace(NEON, "gemini-neon-high\tGemini Neon (High)\n")
        self.run_check(now=DAY2)
        self.agy = AGY.replace(NEON, "gemini-5-neon-high\tGemini 5 Neon (High)\n")
        report = self.run_check(now=DAY3)
        self.assertEqual([r["name"] for r in report["new"]], ["Gemini 5 Neon"])
        self.assertEqual([r["key"] for r in report["removed"]], ["gemini-neon"])
        self.assertTrue(report["new"][0]["task_dir"])

    def test_a_new_version_beside_or_instead_of_the_old_one_is_a_release(self):
        for left in (NEON, ""):
            with self.subTest(old_still_listed=bool(left)):
                self.setUp()
                self.run_check()
                self.agy = AGY.replace(NEON, left + "gemini-5-neon-high\tGemini 5 Neon (High)\n")
                self.assertEqual([r["name"] for r in self.run_check(now=DAY2)["new"]], ["Gemini 5 Neon"])

    def test_a_version_on_a_model_that_never_had_one_is_a_release(self):
        self.agy = AGY + "gemini-helium-high\tGemini Helium (High)\n"
        self.run_check()
        self.agy = AGY + "gemini-5-helium-high\tGemini 5 Helium (High)\n"
        self.assertEqual([r["name"] for r in self.run_check(now=DAY2)["new"]], ["Gemini 5 Helium"])

    def test_a_name_that_drops_its_version_under_the_same_id_fires_nothing(self):
        # What agy 1.6.1 did. The later id change is still the same model, and the version is kept.
        self.run_check()
        self.agy = AGY.replace("Gemini 4 Neon", "Gemini Neon")
        self.quiet(self.run_check(now=DAY2))
        self.agy = AGY.replace(NEON, "gemini-neon-high\tGemini Neon (High)\n")
        self.quiet(self.run_check(now=DAY3))

    def test_a_second_id_for_a_live_model_and_the_first_one_leaving_later_fire_nothing(self):
        self.agy = AGY.replace("Gemini 4 Neon", "Gemini Neon")
        self.run_check()
        self.agy += "gemini-neon-high\tGemini Neon (High)\n"
        self.quiet(self.run_check(now=DAY2))
        self.agy = AGY.replace(NEON, "gemini-neon-high\tGemini Neon (High)\n")
        self.quiet(self.run_check(now=DAY3))
        self.assertEqual(self.lineup()[("gemini neon", "4")], ("2026-12-12", None))

    def test_the_newest_of_two_versions_is_the_one_renamed(self):
        self.agy = AGY + "gemini-3-neon-high\tGemini 3 Neon (High)\n"
        self.run_check()
        self.agy = AGY.replace(NEON, "gemini-neon-high\tGemini Neon (High)\n")
        report = self.run_check(now=DAY2)
        self.assertEqual((report["new"], [r["key"] for r in report["removed"]]), ([], ["gemini-3-neon"]))

    def test_a_model_with_no_version_beside_the_newest_one_is_a_release(self):
        # An older version leaving in the same read is a removal, not what the new id was.
        self.agy = AGY + "gemini-3-neon-high\tGemini 3 Neon (High)\n"
        self.run_check()
        self.agy = AGY + "gemini-neon-high\tGemini Neon (High)\n"
        report = self.run_check(now=DAY2)
        self.assertEqual(([r["name"] for r in report["new"]], [r["key"] for r in report["removed"]]),
                         (["Gemini Neon"], ["gemini-3-neon"]))

    def test_a_model_with_no_version_is_newer_than_one_with_a_version(self):
        old3, plain = "gemini-3-neon-high\tGemini 3 Neon (High)\n", "gemini-neon-high\tGemini Neon (High)\n"
        again = "gemini-next-neon-high\tGemini Neon (High)\n"
        for after, gone in ((old3 + again, []), (plain + again, ["gemini-3-neon"])):
            with self.subTest(after=after):
                self.setUp()
                self.agy = AGY.replace(NEON, old3 + plain)
                self.run_check()
                self.agy = AGY.replace(NEON, after)
                report = self.run_check(now=DAY2)
                self.assertEqual((report["new"], [r["key"] for r in report["removed"]]), ([], gone))

    def test_a_new_version_and_a_model_with_no_version_together_are_two_releases(self):
        self.run_check()
        self.agy = AGY.replace(NEON, "gemini-5-neon-high\tGemini 5 Neon (High)\ngemini-neon-high\tGemini Neon (High)\n")
        report = self.run_check(now=DAY2)
        self.assertEqual([m["name"] for m in report["new"][0]["models"]], ["Gemini 5 Neon", "Gemini Neon"])
        self.assertEqual([r["key"] for r in report["removed"]], ["gemini-4-neon"])

    def test_a_version_that_returns_counts_as_the_newest_again(self):
        old3 = "gemini-3-neon-high\tGemini 3 Neon (High)\n"
        self.agy = AGY + old3
        self.run_check()
        self.agy = AGY.replace(NEON, old3)
        self.run_check(now=DAY2)
        self.agy = AGY + "gemini-neon-high\tGemini Neon (High)\n"
        report = self.run_check(now=DAY3)
        self.assertEqual(([r["name"] for r in report["new"]], [r["key"] for r in report["removed"]]),
                         (["Gemini Neon"], ["gemini-3-neon"]))

    def test_a_version_that_left_long_ago_is_not_the_one_renamed(self):
        self.agy = AGY + "gemini-3-neon-high\tGemini 3 Neon (High)\n"
        self.run_check()
        self.agy = AGY
        self.assertEqual(len(self.run_check(now=DAY2)["removed"]), 1)
        self.agy = AGY.replace(NEON, "gemini-neon-high\tGemini Neon (High)\n")
        self.quiet(self.run_check(now=DAY3))
        self.assertEqual(self.lineup()[("gemini neon", "4")], ("2026-12-12", None))
        self.assertEqual(self.lineup()[("gemini neon", "3")], ("2026-12-12", "2026-12-13"))

    # The next nine came from the review's brute force over sequences of listings.
    def days(self, *neons):
        """One check per day, each day listing the rest of AGY and that day's Neon rows."""
        out = []
        for day, rows in enumerate(neons):
            self.agy = AGY.replace(NEON, "".join(f"{i}-high\t{n} (High)\n" for i, n in rows))
            out.append(self.run_check(now=DAY1 + timedelta(days=day)))
        return out

    V4, NAMED4 = ("gemini-4-neon", "Gemini Neon"), ("gemini-4-neon", "Gemini 4 Neon")
    PLAIN, V5 = ("gemini-neon", "Gemini Neon"), ("gemini-5-neon", "Gemini Neon")

    def test_one_of_two_ids_leaving_is_no_removal_whichever_came_first(self):
        for days in (([self.V4], [self.V4, self.PLAIN], [self.V4]), ([self.V4, self.PLAIN], [self.PLAIN]),
                     ([self.V4, self.PLAIN], [self.V4])):
            with self.subTest(days=days):
                self.setUp()
                self.quiet(self.days(*days)[-1])

    def test_a_new_version_under_two_ids_is_one_release_and_the_old_one_leaves(self):
        for old in (self.V4, self.NAMED4):
            with self.subTest(old=old):
                self.setUp()
                _, report, later = self.days([old], [self.V5, self.PLAIN], [self.PLAIN])
                self.assertEqual([m["key"] for m in report["new"][0]["models"]], ["gemini-5-neon"])
                self.assertEqual([(r["key"], r["version"]) for r in report["removed"]], [("gemini-4-neon", "4")])
                self.quiet(later)

    def test_a_version_listed_again_beside_its_rename_is_no_release(self):
        for report in self.days([self.NAMED4], [self.PLAIN], [self.NAMED4, self.PLAIN], [self.PLAIN],
                                [self.NAMED4, self.PLAIN]):
            self.quiet(report)

    def test_a_new_version_under_an_id_already_seen_is_a_release(self):
        report = self.days([self.V4], [self.PLAIN], [("gemini-neon", "Gemini 5 Neon")])[-1]
        self.assertEqual([r["name"] for r in report["new"]], ["Gemini 5 Neon"])

    def test_the_newest_drops_its_number_beside_an_older_version_of_the_same_name(self):
        # The plain id is the 5, though it now shares its name with the 4 alone.
        self.quiet(self.days([self.V4, self.V5], [self.V4, self.PLAIN])[-1])
        self.assertEqual(self.lineup()[("gemini neon", "5")][1], None)

    def test_two_ids_of_one_model_leaving_are_one_line(self):
        self.days([self.V4, self.PLAIN], [])
        self.assertEqual(len(mrw.recent_removals(self.state, date(2026, 12, 13), 2)), 1)

    def test_a_version_behind_an_id_that_moved_on_is_remembered(self):
        moved, back = self.days([self.V4], [self.PLAIN], [self.PLAIN, self.V5], [self.V4, self.PLAIN, self.V5])[-2:]
        self.assertEqual([r["version"] for r in moved["removed"]], ["4"])
        self.quiet(back)

    def test_a_number_a_family_never_had_is_a_release_even_under_a_known_name(self):
        for after in ([self.PLAIN, self.V5], [self.V5]):
            with self.subTest(after=after):
                self.setUp()
                report = self.days([self.PLAIN], after)[-1]
                self.assertEqual([m["key"] for m in report["new"][0]["models"]], ["gemini-5-neon"])
                self.assertEqual(report["removed"], [])       # "Gemini Neon" is still listed
                self.assertEqual(mrw.recent_removals(self.state, date(2026, 12, 13), 2), [])

    def test_a_number_that_appears_in_the_name_of_a_known_id_is_a_release_and_no_removal(self):
        report = self.days([self.PLAIN], [("gemini-neon", "Gemini 5 Neon")])[-1]
        self.assertEqual(([r["name"] for r in report["new"]], report["removed"]), (["Gemini 5 Neon"], []))

    def test_an_id_whose_name_changes_stays_the_same_model(self):
        self.quiet(self.days([self.V4], [("gemini-4-neon", "Gemini Neon Ultra")])[-1])
        self.assertEqual(self.lineup()[("gemini neon ultra", "4")], ("2026-12-12", None))

    def test_a_name_that_changes_on_one_of_two_ids_leaves_the_other_model_alone(self):
        ultra = ("gemini-neon", "Gemini Neon Ultra")
        self.assertEqual(self.days([self.V4, self.PLAIN], [self.V4, ultra])[-1]["removed"], [])
        self.assertEqual(self.lineup()[("gemini neon", "4")], ("2026-12-12", None))
        # both change at once: one entry moves, and nothing raises
        self.setUp()
        self.days([self.V4, self.PLAIN], [("gemini-4-neon", "Gemini Neon Pro"), ultra])
        self.assertEqual(self.lineup()[("gemini neon pro", "4")], ("2026-12-12", None))

    def test_an_id_renamed_to_another_listed_model_leaves_a_removal(self):
        ultra = ("gemini-4-ultra", "Gemini Ultra")
        report = self.days([self.V4, ultra], [self.V4, ("gemini-4-ultra", "Gemini Neon")])[-1]
        self.assertEqual((report["new"], [r["name"] for r in report["removed"]]), ([], ["Gemini Ultra"]))

    def test_every_sequence_of_listings_reports_what_really_came_and_went(self):
        """Two and three days of 3, 4 and 5, today's names or numbered ones, the
        newest listed by its own id, by one with no number, or by both."""
        def listings(numbered):
            yield (), []
            for r in range(1, 4):
                for up in itertools.combinations("345", r):
                    top = up[-1]
                    rows = [(f"gemini-{v}-neon", f"Gemini {v} Neon" if numbered and v != top else "Gemini Neon")
                            for v in up]
                    yield up, rows
                    yield up, rows + [self.PLAIN]
                    yield up, rows[:-1] + [self.PLAIN]

        checked = 0
        for numbered in (False, True):
            every = list(listings(numbered))
            for days in itertools.chain(itertools.product(every, repeat=2), itertools.product(every, repeat=3)):
                have, ever, before, plain, listed, told = {"models": {}}, set(), set(), "", False, True
                for up, rows in days:
                    ids = [k for k, _ in rows]
                    # What a listing cannot say: that the plain id now stands for an older model than
                    # the newest there was, or for a newer one with no number listed beside it.
                    newest = plain if listed else max(before | {plain})
                    if "gemini-neon" in ids and (up[-1] < newest or (
                            up[-1] != newest and f"gemini-{up[-1]}-neon" not in ids)):
                        told = False
                        break
                    now = set(up)
                    new, gone = mrw.note_read(have, dict(rows), date(2026, 12, 12), complete=True)
                    self.assertEqual((new, sorted(v for _, v in gone)),
                                     (sorted(k for k in ids if k[7:8] in now - ever and k != "gemini-neon"),
                                      sorted(before - now)), days)
                    listed = "gemini-neon" in ids
                    plain = up[-1] if listed else plain
                    ever, before = ever | now, now
                checked += told
        self.assertGreater(checked, 4000)

    # From the last review, which walked both sources and days one was unread.
    CARBON, ONEON = ("gemini-pro-orchestrator", "Orchestrator (Carbon)"), ("gemini-pro-orchestrator-neon", "Orchestrator (Neon)")
    OPUS, SONNET = ("claude-opus-5-6", "Claude Opus 5.6"), ("claude-sonnet-5-6", "Claude Sonnet 5.6")

    def both(self, *days, show=lambda name, version: name):
        """`(names released, names gone)` for each day of `(agy rows, page models)`;
        None is a source that did not read. Every read lists Gemini 4 Neon too."""
        out = []
        with tempfile.TemporaryDirectory() as state:
            for day, (rows, models) in enumerate(days):
                agy = "" if rows is None else "gemini-4-neon-high\tGemini Neon (High)\n" + "".join(
                    f"{i}\t{n}\n" for i, n in rows)
                page = "no table" if models is None else (
                    "| Feature | " + " | ".join(n for _, n in models) + " |\n| Claude API ID | "
                    + " | ".join(f"`{i}`" for i, _ in models) + " |\n")
                r = mrw.run_check(now=DAY1 + timedelta(days=day), state_dir=Path(state), fetch=lambda url: page,
                                  agy=lambda: agy, preferences=lambda: ([], ""), tables=lambda keys: ({}, ""),
                                  claude=lambda: ("", ""))
                out.append(([show(m["name"], mrw.version_of(m["key"], m["name"])) for rel in r["new"] for m in rel["models"]],
                            [show(g["name"], g["version"]) for g in r["removed"]]))
        return out

    def test_a_model_with_no_number_whose_id_now_names_another_model_is_gone(self):
        moved = (self.CARBON[0], "Orchestrator (Neon)")
        self.assertEqual(self.both(([self.CARBON, self.ONEON], [self.OPUS]), ([moved, self.ONEON], [self.OPUS]))[1],
                         ([], ["Orchestrator (Carbon)"]))

    def test_an_agy_id_that_drops_its_number_beside_the_page_is_no_release(self):
        page = [self.OPUS, self.SONNET]
        numbered, plain = [("claude-sonnet-5-6-low", "Claude Sonnet (Low)")], [("claude-sonnet-low", "Claude Sonnet (Low)")]
        self.assertEqual(self.both((numbered, page), (plain, page), (plain, None), (plain, page))[1:], [([], [])] * 3)
        # and it follows the page to the next version, so the old one can leave
        newer = [self.OPUS, ("claude-sonnet-5-7", "Claude Sonnet 5.7")]
        self.assertEqual(self.both((numbered, page), (plain, page), (plain, page + newer[1:]), (plain, newer))[2:],
                         [(["Claude Sonnet 5.7"], []), ([], ["Claude Sonnet 5.6"])])

    def test_a_day_a_source_was_unread_changes_nothing_that_is_reported_later(self):
        gemini = [[self.CARBON], [(self.CARBON[0], "Orchestrator (Carbon Pro)")], [self.CARBON, self.ONEON],
                  [(self.CARBON[0], "Orchestrator (Neon)"), self.ONEON], [("gemini-pro-orchestrator", "Orchestrator 5 (Carbon)")],
                  [self.V5], [self.PLAIN], [self.V4, self.PLAIN], [self.V4, self.V5]]
        rows = [[], [("claude-sonnet-5-6", "Claude Sonnet 5.6")], [("claude-sonnet-5-6", "Claude Sonnet")],
                [("claude-sonnet", "Claude Sonnet")]]
        pages = [[self.OPUS, self.SONNET], [self.OPUS, ("claude-sonnet-5-7", "Claude Sonnet 5.7")], [self.OPUS]]
        relabelled = [self.OPUS, (self.SONNET[0], "Claude Sonnet 5.6 (latest)")]
        cases = [((a, [self.OPUS]), (None, [self.OPUS]), (b, [self.OPUS])) for a in gemini for b in gemini]
        cases += [((a, p), (a, None), (b, q)) for a in rows for b in rows for p in pages for q in pages]
        cases += [((a, p), (None, p), (b, q)) for a in rows for b in rows for p in pages for q in pages]
        cases += [(([], p), ([], None), ([], q)) for p in pages + [relabelled] for q in pages + [relabelled]]

        def model(name, version):       # the two sources label one model differently
            return mrw.family_of(name), version
        for before, unread, after in cases:
            with self.subTest(before=before, unread=unread, after=after):
                self.assertEqual(self.both(before, unread, after, show=model)[1:],
                                 [([], []), self.both(before, after, show=model)[1]])

    def test_a_plain_id_back_beside_a_newer_numbered_name_is_the_version_it_had(self):
        self.quiet(self.days([self.V4], [self.PLAIN], [("gemini-5-neon", "Gemini 5 Neon")],
                             [("gemini-5-neon", "Gemini 5 Neon"), self.PLAIN])[-1])

    def test_the_line_for_an_old_version_does_not_read_as_the_served_one(self):
        self.pins = [{"use": "high reviews", "families": ["Gemini Neon"], "effort": "High"}]
        report = self.days([self.V4], [self.V5])[-1]
        self.assertEqual(mrw.removal_line(report["removed"][0], report["status"]["pins"]["checks"]),
                         "Gemini Neon (version 4) is no longer listed (gone 2026-12-13)")

    def test_a_model_with_no_version_after_its_family_had_left_is_a_release(self):
        self.run_check()
        self.agy = AGY.replace(NEON, "")
        self.run_check(now=DAY2)
        self.agy = AGY.replace(NEON, "gemini-neon-high\tGemini Neon (High)\n")
        self.assertEqual([r["name"] for r in self.run_check(now=DAY3)["new"]], ["Gemini Neon"])


class ARemoval(Scratch):
    """Crickets task 113: a model that leaves the list is reported, once."""

    def test_a_model_that_leaves_is_reported_once_and_is_no_release_when_it_returns(self):
        self.run_check()
        self.agy = AGY.replace("gemini-4-carbon-medium\tGemini 4 Carbon (Medium)\n", "")
        (gone,) = self.run_check(now=DAY2)["removed"]
        self.assertEqual(gone, {"provider": "gemini", "key": "gemini-4-carbon", "name": "Gemini 4 Carbon",
                                "version": "4", "removed": "2026-12-13"})
        self.assertEqual(self.run_check(now=DAY3)["removed"], [])
        self.assertEqual(self.lineup()[("gemini carbon", "4")][1], "2026-12-13")
        self.agy = AGY
        back = self.run_check(now=DAY3)
        self.assertEqual((back["new"], back["removed"]), ([], []))
        self.assertIsNone(self.lineup()[("gemini carbon", "4")][1])

    def test_a_claude_model_is_gone_only_when_both_sources_were_read(self):
        self.page = page_with("claude-opus-4-8")
        self.run_check()
        self.page = PAGE
        agy = self.agy
        self.agy = ""            # agy lists nothing: it might still serve the model
        self.assertEqual(self.run_check(now=DAY2)["removed"], [])
        self.agy, self.page = agy, "<html>no table</html>"
        self.assertEqual(self.run_check(now=DAY2)["removed"], [])
        self.page = PAGE
        self.assertEqual([r["name"] for r in self.run_check(now=DAY2)["removed"]], ["Claude Opus 4.8"])

    def test_an_unreadable_agy_removes_nothing(self):
        self.run_check()
        self.agy = "Fetching available models...\n"
        report = self.run_check(now=DAY2)
        self.assertEqual(report["removed"], [])
        self.assertIsNone(self.lineup()[("gemini neon", "4")][1])

    def test_a_flood_of_removals_is_a_changed_source(self):
        many = "".join(f"gemini-4-old{i}-high\tGemini 4 Old{i} (High)\n" for i in range(mrw.MAX_AT_ONCE + 1))
        self.agy = AGY + many
        self.run_check()
        self.agy = AGY
        report = self.run_check(now=DAY2)
        self.assertEqual((report["removed"], report["source_change"]), ([], ["gemini"]))
        self.assertIn("9 models gone at once", report["status"]["gemini"]["error"])
        self.assertEqual(mrw.recent_removals(self.state, date(2026, 12, 13), 7), [])
        self.assertEqual(self.run_check(now=DAY3)["source_change"], [])
        # one of them returns and leaves by itself: that is news
        self.agy = AGY + many.splitlines(keepends=True)[0]
        self.assertEqual(self.run_check(now=DAY3)["new"], [])
        self.agy = AGY
        self.assertEqual(len(self.run_check(now=DAY3)["removed"]), 1)
        self.assertEqual(len(mrw.recent_removals(self.state, date(2026, 12, 14), 1)), 1)

    def test_the_limit_is_more_than_max_and_new_models_over_it_silence_the_removals(self):
        def rows(n):
            return "".join(f"gemini-4-more{i}-high\tGemini 4 More{i} (High)\n" for i in range(n))
        self.run_check()
        self.agy = AGY + rows(mrw.MAX_AT_ONCE)
        self.assertEqual(len(self.run_check(now=DAY2)["new"][0]["models"]), mrw.MAX_AT_ONCE)
        self.agy = AGY
        self.assertEqual(len(self.run_check(now=DAY3)["removed"]), mrw.MAX_AT_ONCE)
        self.setUp()
        self.agy = AGY + "gemini-4-old-high\tGemini 4 Old (High)\n"
        self.run_check()
        self.agy = AGY + rows(mrw.MAX_AT_ONCE + 1)
        report = self.run_check(now=DAY2)
        self.assertEqual((report["new"], report["removed"], report["source_change"]), ([], [], ["gemini"]))

    def test_a_flood_of_removals_does_not_swallow_a_release(self):
        many = "".join(f"gemini-4-old{i}-high\tGemini 4 Old{i} (High)\n" for i in range(mrw.MAX_AT_ONCE + 1))
        self.agy = AGY + many
        self.run_check()
        self.agy = AGY + "gemini-5-neon-high\tGemini 5 Neon (High)\n"
        report = self.run_check(now=DAY2)
        self.assertEqual(([r["name"] for r in report["new"]], report["removed"]), (["Gemini 5 Neon"], []))

    def test_a_damaged_seen_file_does_not_stop_the_check(self):
        self.state.mkdir(parents=True)
        (self.state / mrw.SEEN).write_text(json.dumps({"providers": {"claude": None, "gemini": {"models": {
            "gemini-4-neon": None, "gemini-4-carbon": {"name": 7, "version": 4}, "gemini-4-old": []}}}}), encoding="utf-8")
        report = self.run_check()
        self.assertEqual([m["key"] for m in report["new"][0]["models"]], ["gemini-pro-orchestrator-neon"])
        self.assertEqual([r["key"] for r in report["removed"]], ["gemini-4-old"])

    def test_recent_removals_are_the_last_days_only(self):
        self.run_check()
        self.agy = AGY.replace(NEON, "")
        self.run_check(now=DAY2)
        on = lambda day: [r["name"] for r in mrw.recent_removals(self.state, date(2026, 12, day), 2)]  # noqa: E731
        self.assertEqual((on(12), on(13), on(14), on(15)), ([], ["Gemini 4 Neon"], ["Gemini 4 Neon"], []))

    def test_a_dry_run_reports_a_removal_and_writes_nothing(self):
        self.run_check()
        before = (self.state / mrw.SEEN).read_text(encoding="utf-8")
        self.agy = AGY.replace(NEON, "")
        self.assertEqual(len(self.run_check(now=DAY2, dry_run=True)["removed"]), 1)
        self.assertEqual((self.state / mrw.SEEN).read_text(encoding="utf-8"), before)

    def test_a_seen_file_from_before_removals_were_kept_reads_on(self):
        self.state.mkdir(parents=True)
        (self.state / mrw.SEEN).write_text(json.dumps({"version": 1, "providers": {"gemini": {"models": {
            "gemini-4-neon": {"name": "Gemini 4 Neon", "first_seen": "2026-12-01"},
            "gemini-4-carbon": {"name": "Gemini 4 Carbon", "first_seen": "2026-12-01"},
            "gemini-pro-orchestrator-neon": {"name": "Orchestrator (Neon)", "first_seen": "2026-12-01"},
            "gemini-pro-orchestrator-argon": {"name": "Orchestrator (Argon)", "first_seen": "2026-12-01"}}}}}),
            encoding="utf-8")
        self.agy = AGY.replace(NEON, "gemini-neon-high\tGemini Neon (High)\n")
        report = self.run_check()
        self.assertEqual((report["new"], [r["name"] for r in report["removed"]]), ([], ["Orchestrator (Argon)"]))


class ThePreferences(Scratch):
    """Crickets task 113: the families agentm and crickets ask for, against what agy serves."""

    TIERS = ("default\tGemini Neon\tMedium\nhigh\tGemini Neon\tHigh\nwording\tGemini Helium,Gemini Hydrogen\tHigh\n"
             "antigravity default\tClaude Sonnet\tMedium\n")

    def states(self, *served, tiers=None):
        return {c["use"]: (c["state"], c["using"]) for c in (
            mrw.check_pin(p, list(served)) for p in mrw.parse_tiers(tiers or self.TIERS))}

    def test_the_tier_rows_read_and_anything_else_is_skipped(self):
        self.assertEqual(mrw.parse_tiers("cross-review: unknown argument\n\ndefault\t\tHigh\n"), [])
        self.assertEqual([p["use"] for p in mrw.parse_tiers(self.TIERS)], [
            "default reviews", "high reviews", "wording reviews and prose passes", "default reviews from Antigravity"])
        self.assertEqual(mrw.parse_tiers(self.TIERS)[2]["families"], ["Gemini Helium", "Gemini Hydrogen"])

    def test_a_preference_is_ok_on_a_later_choice_or_missing_by_family_and_effort(self):
        got = self.states("Gemini Neon (Medium)", "Gemini 4 Hydrogen (High)", "Gemini Helium (Medium)",
                          "Claude Sonnet 5.5 (Medium)")
        self.assertEqual(got, {
            "default reviews": ("ok", "Gemini Neon (Medium)"),
            "high reviews": ("missing", ""),
            "wording reviews and prose passes": ("fallback", "Gemini Hydrogen (High)"),
            "default reviews from Antigravity": ("ok", "Claude Sonnet (Medium)")})

    def test_the_problems_read_as_sentences_and_uses_with_one_wish_share_a_line(self):
        checks = [mrw.check_pin({"use": u, "families": f, "effort": "High"}, ["Gemini Hydrogen (High)"])
                  for u, f in (("a", ["Gemini Helium", "Gemini Hydrogen"]), ("b", ["Gemini Helium", "Gemini Hydrogen"]),
                               ("c", ["Gemini Neon"]))]
        self.assertEqual(mrw.pin_problems(checks), [
            {"state": "fallback", "line": "agy serves no Gemini Helium (High); a and b use Gemini Hydrogen (High) instead"},
            {"state": "missing", "line": "agy serves no Gemini Neon (High), which c ask for"}])

    def test_the_check_records_them_and_a_removal_names_who_asks_for_the_model(self):
        self.pins = [{"use": "high reviews", "families": ["Gemini Neon"], "effort": "High"}]
        report = self.run_check()
        self.assertTrue(report["status"]["pins"]["ok"])
        # a second choice that goes is worth a word too, though the preference is still met
        second = mrw.check_pin({"use": "wording", "families": ["Gemini Helium", "Gemini Neon"], "effort": "High"},
                               ["Gemini Helium (High)"])
        self.assertEqual((second["state"], second["unserved"]), ("ok", ["Gemini Neon"]))
        self.agy = AGY.replace(NEON, "")
        report = self.run_check(now=DAY2)
        self.assertFalse(report["status"]["pins"]["ok"])
        checks = mrw.read_pins(self.state)
        self.assertEqual([c["state"] for c in checks], ["missing"])
        self.assertEqual(mrw.removal_line(report["removed"][0], checks),
                         "Gemini 4 Neon is no longer listed (gone 2026-12-13); asked for by high reviews")
        # agy cannot be read: the last answer stands, and says it was not checked again
        self.agy = ""
        report = self.run_check(now=DAY3)
        self.assertEqual([c["state"] for c in mrw.read_pins(self.state)], ["missing"])
        self.assertIn("not checked", report["status"]["pins"]["error"])

    def read_with(self, script_body=None, flash_model=""):
        """`read_preferences()` with a stand-in plugin script and digest setting."""
        script = None
        if script_body is not None:
            script = Path(self._td.name) / "cross-review.sh"
            script.write_bytes(script_body.encode("utf-8"))      # no \r\n on Windows: bash reads it
        plugins = mock.Mock(find=lambda plugin, rel: script)
        cfg = {"flash_model": flash_model}
        import lesson_compile
        with mock.patch.object(mrw, "_crickets_plugins", return_value=plugins), \
                mock.patch.object(lesson_compile, "load_config", return_value=cfg):
            return mrw.read_preferences()

    def test_the_preferences_come_from_the_digest_and_the_installed_plugin(self):
        pins, note = self.read_with('[ "$1" = --tiers ] || exit 2\n' + f"printf '{self.TIERS}'\n".replace("\n", "\\n", 4)
                                    .replace("\t", "\\t"))
        self.assertEqual(note, "")
        self.assertEqual(pins[0], {"use": "the nightly Antigravity digests", "effort": "Medium",
                                   "families": ["Gemini Helium", "Gemini Hydrogen", "Gemini Flash"]})
        self.assertEqual([p["use"] for p in pins[1:]], [p["use"] for p in mrw.parse_tiers(self.TIERS)])

    def test_windows_runs_gits_bash_and_not_the_one_that_starts_wsl(self):
        root = Path(self._td.name) / "Git"
        for d in ("bin", "cmd"):
            (root / d).mkdir(parents=True)
        (root / "bin" / "bash.exe").write_text("")
        with mock.patch.object(mrw, "os", mock.Mock(name="os")) as fake, \
                mock.patch.object(mrw.shutil, "which", return_value=str(root / "cmd" / "git.exe")):
            fake.name = "nt"
            self.assertEqual(mrw._bash(), str(root / "bin" / "bash.exe"))
            fake.name = "posix"
            self.assertEqual(mrw._bash(), "bash")

    def test_a_missing_or_old_plugin_is_a_note(self):
        pins, note = self.read_with(None)
        self.assertEqual(len(pins), 1)
        self.assertIn("not installed", note)
        pins, note = self.read_with("echo 'unknown argument' >&2; exit 2\n")
        self.assertEqual(len(pins), 1)
        self.assertIn("does not print its tiers", note)

    def test_a_digest_model_set_by_name_is_checked_by_that_exact_name_or_id(self):
        (pin,), _ = self.read_with(None, flash_model="Gemini 4 Helium (Medium)")
        self.assertEqual((pin["families"], pin["effort"]), (["Gemini 4 Helium (Medium)"], ""))
        listed = mrw.served_names("gemini-helium-medium\tGemini Helium (Medium)\n")
        self.assertEqual(mrw.pin_problems([mrw.check_pin(pin, listed)]), [{"state": "missing", "line":
            "agy serves no Gemini 4 Helium (Medium), which the nightly Antigravity digests "
            "(`lesson_compile.flash_model`) ask for"}])
        for named in ("Gemini Helium (Medium)", "gemini-helium-medium"):
            (pin,), _ = self.read_with(None, flash_model=named)
            self.assertEqual(mrw.check_pin(pin, listed)["state"], "ok")
        gone = {"name": "Gemini 4 Helium", "removed": "2026-12-13"}
        (pin,), _ = self.read_with(None, flash_model="Gemini 4 Helium (Medium)")
        self.assertIn("asked for by the nightly Antigravity digests", mrw.removal_line(gone, [mrw.check_pin(pin, listed)]))


class TheReminder(Scratch):
    def release(self):
        self.run_check()
        self.page = page_with("claude-fable-5-3")
        return self.run_check(now=DAY2)["new"][0]

    def test_the_line_names_the_model_the_date_and_the_due_date(self):
        rel = self.release()
        r = mrw.reminder(rel, date(2026, 12, 13))
        self.assertEqual(r["line"], "Claude Fable 5.3 shipped on 2026-12-13: re-run the hobbling audit by 2026-12-20")
        self.assertFalse(r["headline"])
        self.assertFalse(r["overdue"])

    def test_the_headline_from_day_five_and_overdue_after_day_seven(self):
        rel = self.release()
        self.assertFalse(mrw.reminder(rel, date(2026, 12, 17))["headline"])   # day 4
        self.assertTrue(mrw.reminder(rel, date(2026, 12, 18))["headline"])    # day 5
        day7 = mrw.reminder(rel, date(2026, 12, 20))
        self.assertTrue(day7["headline"] and not day7["overdue"])
        day8 = mrw.reminder(rel, date(2026, 12, 21))
        self.assertTrue(day8["overdue"])
        self.assertIn("overdue by 1 day", day8["line"])
        self.assertIn("overdue by 3 days", mrw.reminder(rel, date(2026, 12, 23))["line"])

    def test_the_reminder_stops_when_the_task_leaves_queued(self):
        rel = self.release()
        today = date(2026, 12, 14)
        self.assertEqual(len(mrw.open_reminders(self.state, self.tasks, today)), 1)
        tracker = self.tasks / rel["task_dir"] / "tracker.md"
        tracker.write_text(tracker.read_text(encoding="utf-8").replace("status: queued", "status: active"),
                           encoding="utf-8")
        self.assertEqual(mrw.open_reminders(self.state, self.tasks, today), [])

    def test_a_release_with_no_task_stops_nagging_after_three_weeks(self):
        self.run_check()
        self.page = page_with("claude-fable-5-3")
        self.run_check(now=DAY2, tasks_dir=None)
        self.assertEqual(len(mrw.open_reminders(self.state, None, date(2026, 12, 30))), 1)
        self.assertEqual(mrw.open_reminders(self.state, None, date(2027, 1, 20)), [])


class WhatAReleaseNeeds(Scratch):
    """Vault task 244: a new Claude model needs a price, a routing row and a new enough `claude`."""

    NEW = "claude-fable-5-3"
    SENTENCE = "Fable 5.3 requires Claude Code v2.1.360 or later.\n"

    def after_a_release(self, day=DAY2, **kw):
        self.run_check()
        self.page = page_with(self.NEW)
        self.claude_page = CLAUDE_CODE_PAGE + self.SENTENCE
        return self.run_check(now=day, **kw)["status"]["claude_code"]

    def test_the_page_says_which_version_each_model_needs(self):
        self.assertEqual(mrw.parse_needed_claude(CLAUDE_CODE_PAGE), {
            "claude-opus-5-5": "2.1.354", "claude-sonnet-5-5": "2.1.354",
            "claude-fable-5-2": "2.1.321", "claude-fable-5-1": "2.1.257"})
        three = "Use Claude Code v3.0 or later with Opus 6, Sonnet 6, and Haiku 6.1."
        self.assertEqual(sorted(mrw.parse_needed_claude(three)), ["claude-haiku-6-1", "claude-opus-6", "claude-sonnet-6"])
        with self.assertRaises(ValueError):
            mrw.parse_needed_claude("Requires Claude Code v2.1.400 or later.")

    def test_each_thing_a_new_model_lacks_is_a_line(self):
        self.no_row = {"price": [self.NEW], "routing": [self.NEW]}
        got = self.after_a_release()
        self.assertEqual([b["what"] for b in got["behind"]], ["price", "routing", "claude"])
        self.assertIn("recorded as $0", got["behind"][0]["line"])
        self.assertIn("needs claude 2.1.360 or later; the runner has 2.1.356", got["behind"][2]["line"])
        self.assertEqual(mrw.read_claude_code(self.state)["behind"], got["behind"])

    def test_a_line_goes_when_it_is_fixed_and_a_release_is_followed_for_three_weeks(self):
        self.no_row = {"price": [self.NEW], "routing": []}
        self.assertEqual(len(self.after_a_release()["behind"]), 2)
        self.installed = ("2.1.360", "")
        lacks = lambda days: [b["what"] for b in self.run_check(  # noqa: E731
            now=DAY2 + timedelta(days=days))["status"]["claude_code"]["behind"]]
        self.assertEqual((lacks(1), lacks(21), lacks(22)), (["price"], ["price"], []))

    def test_versions_compare_as_numbers(self):
        self.assertTrue(mrw.older("2.1.99", "2.1.354"))
        self.assertFalse(mrw.older("2.2.0", "2.1.354"))
        self.assertFalse(mrw.older("2.1.354", "2.1.354"))

    def test_an_unread_table_is_an_error_and_never_a_missing_row(self):
        self.no_row, self.tables_note = {"routing": [self.NEW]}, "pricing.py did not load"
        got = self.after_a_release()
        self.assertEqual([b["what"] for b in got["behind"]], ["routing", "claude"])
        self.assertEqual((got["ok"], got["error"]), (False, "pricing.py did not load"))

    def test_an_unread_page_or_claude_is_an_error_and_the_tables_are_still_checked(self):
        self.no_row["price"] = [self.NEW]
        self.after_a_release()
        for page, installed, why in (("<html>", ("2.1.356", ""), "no longer says"),
                                     (CLAUDE_CODE_PAGE, ("2.1.356", ""), "names no version for Claude Fable 5.3"),
                                     (self.claude_page, ("", "no `claude` there"), "no `claude` there")):
            with self.subTest(why=why):
                self.claude_page, self.installed = page, installed
                got = self.run_check(now=DAY2)["status"]["claude_code"]
                self.assertEqual([b["what"] for b in got["behind"]], ["price"])
                self.assertIn(why, got["error"])

    def test_only_a_claude_release_is_followed_and_only_a_known_model_counts(self):
        self.run_check()
        self.agy += "gemini-4-xenon-high\tGemini 4 Xenon (High)\n"
        self.claude_page += "Python 3.14 requires Claude Code v2.1.999 or later.\n"
        self.no_row["price"], self.tables_note, self.installed = ["gemini-4-xenon"], "not asked", ("", "not asked")
        got = self.run_check(now=DAY2)["status"]["claude_code"]
        self.assertEqual((got["behind"], got["error"]), ([], ""))
        self.assertEqual(sorted(got["needs"]), ["claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5"])


class TheInstalledTables(unittest.TestCase):
    def read(self, **files):
        with tempfile.TemporaryDirectory() as d:
            for name, text in files.items():
                (Path(d) / f"{name}.py").write_text(text, encoding="utf-8")
            found = lambda plugin, rel: next((p for p in [Path(d) / Path(rel).name] if p.is_file()), None)  # noqa: E731
            plugins = mock.Mock(find=found, missing=lambda plugin, rel: f"no {plugin} {rel}")
            with mock.patch.object(mrw, "_crickets_plugins", lambda: plugins):
                return mrw.read_tables(["a", "b"])

    ROUTES = "def all_recognized_model_ids():\n    return frozenset({'b'})\n"

    def test_each_table_says_which_models_it_has(self):
        priced = ("from __future__ import annotations\nfrom dataclasses import dataclass\n\n@dataclass(frozen=True)\n"
                  "class P:\n    x: float\n\ndef lookup_pricing(m):\n    return P(1.0) if m == 'a' else None\n")
        self.assertEqual(self.read(pricing=priced, routing_table=self.ROUTES), ({"price": ["a"], "routing": ["b"]}, ""))

    def test_a_table_that_is_missing_or_broken_is_left_out_and_named(self):
        tables, error = self.read(routing_table=self.ROUTES)
        self.assertEqual((tables, error), ({"routing": ["b"]}, "no tokens scripts/pricing.py"))
        tables, error = self.read(pricing="raise RuntimeError('half written')\n", routing_table=self.ROUTES)
        self.assertEqual(tables, {"routing": ["b"]})
        self.assertIn("scripts/pricing.py did not load: half written", error)


@unittest.skipIf(os.name == "nt", "the runner is a launchd or systemd job")
class TheRunnersClaude(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.plist = self.root / "runner.plist"

    def claude(self, folder, says):
        """A `claude` in its own folder whose interpreter is found on PATH, as an npm install's is."""
        d = self.root / folder
        d.mkdir()
        for name, text in (("claude", "#!/usr/bin/env says-version\n"), ("says-version", f"#!/bin/sh\necho '{says}'\n")):
            (d / name).write_text(text, encoding="utf-8")
            (d / name).chmod(0o755)
        return f"{d}:/usr/bin:/bin"

    def ask(self, shell_path="/usr/bin:/bin"):
        with mock.patch.dict(os.environ, {"PATH": shell_path}):
            return mrw.runner_claude(self.plist)

    def test_it_is_the_one_on_the_runners_own_path_whatever_the_shell_has(self):
        runner, shell = self.claude("runner", "2.1.339 (Claude Code)"), self.claude("shell", "2.1.356 (Claude Code)")
        self.assertEqual(self.ask(shell), ("2.1.356", ""))       # no launchd file: this process's PATH
        self.plist.write_bytes(plistlib.dumps({"EnvironmentVariables": {"PATH": runner}}))
        self.assertEqual(self.ask(shell), ("2.1.339", ""))

    def test_a_file_with_no_path_gets_launchds_default(self):
        shell = self.claude("shell", "2.1.356 (Claude Code)")
        self.plist.write_bytes(plistlib.dumps({"Label": "x"}))
        with mock.patch.object(mrw, "LAUNCHD_PATH", str(self.root / "empty")):
            self.assertEqual(self.ask(shell), ("", "no `claude` on the runner's PATH"))

    def test_what_cannot_be_read_is_unknown_and_says_why(self):
        shell = self.claude("shell", "2.1.356 (Claude Code)")
        self.plist.write_text("not a plist", encoding="utf-8")
        version, why = self.ask(shell)
        self.assertEqual(version, "")
        self.assertIn("did not read", why)
        self.plist.write_bytes(plistlib.dumps({"EnvironmentVariables": {"PATH": self.claude("odd", "hello")}}))
        self.assertIn("gave no version", self.ask(shell)[1])


class TheCommandLine(Scratch):
    def test_status_and_a_dry_check_print_without_writing(self):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = mrw._main(["status", "--state-dir", str(self.state)])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(buf.getvalue())["releases"], [])
        self.assertFalse(self.state.exists())


class AnEmptyStatus(unittest.TestCase):
    def test_the_line_below_is_not_the_status(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "218-a-task").mkdir()
            (Path(td) / "218-a-task" / "tracker.md").write_bytes(b"---\nstatus:\nqueued: no\n---\n")
            self.assertEqual(mrw.tracker_status(Path(td), "218-a-task"), "")


isolate_module(globals())

if __name__ == "__main__":
    unittest.main()
