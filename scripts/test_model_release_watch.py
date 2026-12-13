#!/usr/bin/env python3
"""test_model_release_watch.py — the daily check for a new Claude or Gemini model.

No model call and no network: the two sources are injected, and every state and
vault path is a scratch directory. The page and `agy models` texts below are
trimmed copies of what the live sources print.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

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

    def run_check(self, now=DAY1, **kw):
        return mrw.run_check(
            now=now, state_dir=self.state, tasks_dir=kw.pop("tasks_dir", self.tasks),
            fetch=lambda url: self.page, agy=lambda: self.agy, **kw)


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
        report = mrw.run_check(now=DAY1, state_dir=self.state, tasks_dir=self.tasks, fetch=boom, agy=boom)
        self.assertFalse(report["status"]["claude"]["ok"])
        self.assertFalse(report["status"]["gemini"]["ok"])
        self.assertEqual(report["seeded"], [])

    def test_a_missing_agy_reads_as_data(self):
        def missing():
            raise FileNotFoundError("agy")
        report = mrw.run_check(now=DAY1, state_dir=self.state, tasks_dir=self.tasks,
                               fetch=lambda u: PAGE, agy=missing)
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


isolate_module(globals())

if __name__ == "__main__":
    unittest.main()
