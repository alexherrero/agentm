#!/usr/bin/env python3
"""The opening brief (agentm-vault plan 09, task 6).

A bound project opens on its trackers' State and Next, the last three progress
lines and two counts, in at most twenty lines. With no tracker there is no brief.
This is the script crickets' `/open` runs. The hook a session opens on is Go's
(task 214), tested in daemon/internal/planhook/brief_test.go and held to this one
by test_plan_state_differential.py.

Run directly:

    python3 scripts/test_project_brief.py
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
_TOOLKIT = _REPO / "harness" / "skills" / "memory" / "scripts"
for _p in (str(_HERE), str(_TOOLKIT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import project_brief as pb  # noqa: E402
import tracker as tk  # noqa: E402

# Sandbox the install prefix so the in-process resolver never reads the operator's
# real ~/.claude/.agentm-config.json (a state_mode there would move plan state).
_TEST_PREFIX = tempfile.mkdtemp(prefix="agentm-test-brief-prefix-")
_SAVED_ENV: dict = {}


def setUpModule() -> None:  # noqa: N802 — unittest convention
    for key in ("AGENTM_INSTALL_PREFIX", "MEMORY_ROOT", "MEMORY_VAULT_PATH"):
        _SAVED_ENV[key] = os.environ.pop(key, None)
    os.environ["AGENTM_INSTALL_PREFIX"] = _TEST_PREFIX


def tearDownModule() -> None:  # noqa: N802
    os.environ.pop("AGENTM_INSTALL_PREFIX", None)
    for key, value in _SAVED_ENV.items():
        if value is not None:
            os.environ[key] = value
    shutil.rmtree(_TEST_PREFIX, ignore_errors=True)


def _tracker(**over) -> tk.Tracker:
    fields = dict(title="Build the brief", project="agentm", task="build-the-brief", status="active",
                  opened="2026-09-10", updated="2026-09-12", objective="A session opens on twenty lines.",
                  state="The renderer exists.", next_steps="Write the hook.")
    fields.update(over)
    return tk.Tracker(**fields)


class TheRender(unittest.TestCase):
    def test_a_full_brief_fits_twenty_lines(self) -> None:
        many = "\n".join(f"state line {i}" for i in range(10))
        lines = pb.render(
            project="agentm", task="build-the-brief",
            project_tracker=_tracker(task=None, state=many, next_steps="first\nsecond"),
            task_tracker=_tracker(state=many, next_steps="\n".join(f"next {i}" for i in range(9))),
            progress=["p1", "p2", "p3"], open_followups=4, unfiled=2,
            plan_path=Path("/v/tasks/build-the-brief/plan.md"),
        )
        self.assertLessEqual(len(lines), pb.MAX_LINES)
        text = "\n".join(lines)
        for part in ("[agentm] agentm · task build-the-brief", "Project state: state line 0",
                     "Project next: first", "Task state (active): state line 0", "Task next: next 0",
                     "  next 2", "Recent progress:", "  p3",
                     "Open follow-ups: 4 · unfiled captures with project agentm: 2",
                     "Plan: /v/tasks/build-the-brief/plan.md"):
            self.assertIn(part, text)
        self.assertNotIn("state line 4", text, "the task's State is capped at four lines")
        self.assertNotIn("next 3", text, "the task's Next is capped at three lines")
        self.assertNotIn("Project next: second", text)

    def test_the_generated_project_tracker_renders_in_the_budget(self) -> None:
        """Since task 176 the night generates the project tracker: its State
        opens on a count and then lists the open tasks, its Next names the
        first. The brief reads it through the same schema, inside twenty
        lines, with a long checklist cut rather than spilled."""
        text = ("---\nkind: tracker\ntitle: AgentM\nproject: agentm\nstatus: active\n"
                "opened: 2026-04-20\nupdated: 2026-09-25\nclosed:\n---\n\n## Objective\n\n"
                "Phase-gated harness.\n\nGenerated nightly from this project's task trackers; "
                "change those, not this file.\n\n## State\n\n3 open · 173 done\n"
                + "".join(f"- [ ] {n:03d}-task — active\n" for n in range(1, 13))
                + "- [x] done: 173 — the latest 175-x, closed 2026-09-23\n\n## Next\n\n"
                "001-task (active)\n\n## Outcome\n")
        project = tk.parse(text)
        self.assertEqual(tk.findings(project), [])
        lines = pb.render(
            project="agentm", task="build-the-brief", project_tracker=project,
            task_tracker=_tracker(state="\n".join(f"s{i}" for i in range(9)),
                                  next_steps="\n".join(f"n{i}" for i in range(9))),
            progress=["p1", "p2", "p3"], open_followups=4, unfiled=2,
            plan_path=Path("/v/tasks/build-the-brief/plan.md"))
        self.assertLessEqual(len(lines), pb.MAX_LINES)
        out = "\n".join(lines)
        self.assertIn("Project state: 3 open · 173 done", out)
        self.assertIn("  - [ ] 001-task — active", out)
        self.assertIn("Project next: 001-task (active)", out)
        self.assertNotIn("002-task", out, "the project checklist is capped at two State lines")

    def test_no_tracker_is_no_brief(self) -> None:
        self.assertIsNone(pb.render(project="agentm", task="x", project_tracker=None, task_tracker=None,
                                    progress=["p"], open_followups=0, unfiled=0, plan_path=None))

    def test_a_long_line_is_clipped(self) -> None:
        lines = pb.render(project="agentm", task=None, project_tracker=_tracker(task=None, state="x" * 500),
                          task_tracker=None, progress=[], open_followups=0, unfiled=0, plan_path=None)
        self.assertTrue(all(len(line) <= pb.LINE_WIDTH for line in lines))
        self.assertTrue(lines[1].endswith("…"))

    def test_the_plan_path_reads_with_forward_slashes_on_every_platform(self) -> None:
        from pathlib import PureWindowsPath
        lines = pb.render(project="agentm", task="build-the-brief", project_tracker=None,
                          task_tracker=_tracker(), progress=[], open_followups=0, unfiled=0,
                          plan_path=PureWindowsPath(r"C:\v\tasks\build-the-brief\plan.md"))
        self.assertIn("Plan: C:/v/tasks/build-the-brief/plan.md", lines)


class TheCounts(unittest.TestCase):
    def test_open_followups_are_unchecked_boxes_and_unfinished_rows(self) -> None:
        text = ("| Item | From | On | Status |\n|---|---|---|---|\n"
                "| A | x | y | ✅ done |\n| B | x | y | still-open |\n| C | x | y | ❓ awaiting |\n\n"
                "An entry's own table is content, not a list of items:\n\n"
                "| Face | Count |\n|---|---|\n| a row inside an entry | 3 |\n\n"
                "- [ ] an unchecked one\n- [x] a checked one\n")
        self.assertEqual(pb.count_open_followups(text), 3)

    def test_followups_are_read_from_docs_and_never_the_root(self) -> None:
        """The root holds five files (task 176): `followups.md` lives in
        `docs/`, and a stray copy at the root is not counted."""
        with tempfile.TemporaryDirectory() as td:
            project = Path(td)
            self.assertIsNone(pb.followups_path(project))
            self.assertIsNone(pb.followups_path(None))
            (project / "followups.md").write_text("- [ ] a\n", encoding="utf-8")
            self.assertIsNone(pb.followups_path(project))
            (project / "docs").mkdir()
            (project / "docs" / "followups.md").write_text("- [ ] b\n", encoding="utf-8")
            self.assertEqual(pb.followups_path(project), project / "docs" / "followups.md")

    def test_unfiled_captures_are_counted_by_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def card(rel: str, status: str, project: str) -> None:
                path = root / "memory" / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f"---\ntitle: T\nstatus: {status}\nproject: {project}\n---\n\nbody\n", encoding="utf-8")

            card("semantic/a.md", "unfiled", "agentm")
            card("semantic/b.md", "unfiled", "crickets")
            card("semantic/c.md", "active", "agentm")
            card("procedural/d.md", '"unfiled"', '"agentm"')
            card("mocs/e.md", "unfiled", "agentm")
            self.assertEqual(pb.count_unfiled(root, "agentm"), 2)
            self.assertEqual(pb.count_unfiled(None, "agentm"), 0)

    def test_a_card_saved_with_windows_line_endings_is_counted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "memory" / "semantic" / "a.md"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"---\r\ntitle: T\r\nstatus: unfiled\r\nproject: agentm\r\n---\r\n\r\nbody\r\n")
            self.assertEqual(pb.count_unfiled(root, "agentm"), 1)


class TheProgress(unittest.TestCase):
    MARKER = ("\n## compaction event — 2026-09-12T10:30:00Z\n- trigger: auto\n- branch: main\n"
              "- /compact instructions: keep the plan\n"
              "- The session was compacted at this point. Entries above this marker\n"
              "  were written before the context was lost; the compaction summary\n"
              "  alone does not carry the per-file specifics /work needs.\n")

    def _last(self, text: str) -> list:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "progress.md"
            path.write_text(text, encoding="utf-8")
            return pb.last_progress_lines(path)

    def test_a_compaction_marker_is_not_progress(self) -> None:
        self.assertEqual(self._last("one\ntwo\nthree\nfour\n" + self.MARKER + self.MARKER), ["two", "three", "four"])

    def test_a_marker_an_editor_put_a_blank_line_in_is_not_progress(self) -> None:
        self.assertEqual(self._last("one\n" + self.MARKER.replace("Z\n", "Z\n\n") + "\ntwo\n"), ["one", "two"])

    def test_what_is_written_right_after_a_marker_is_progress(self) -> None:
        self.assertEqual(self._last("one\n" + self.MARKER + "- two\n## three\n"), ["one", "- two", "## three"])

    def test_the_markers_words_elsewhere_are_progress(self) -> None:
        self.assertEqual(self._last("- branch: main\nand a ## compaction event in prose\n"),
                         ["- branch: main", "and a ## compaction event in prose"])


class TheCommandLine(unittest.TestCase):
    """Device-local state: the task's tracker sits beside its flat pair in `.harness/`."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="agentm-brief-cli-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.repo = self.root / "repo"
        self.harness = self.repo / ".harness"
        self.harness.mkdir(parents=True)
        (self.harness / "project.json").write_text(json.dumps({"vault_project": "demo"}), encoding="utf-8")
        (self.harness / "active-plan").write_text("foo\n", encoding="utf-8")
        (self.harness / "PLAN-foo.md").write_text("# Plan: foo\n\n**Status:** in-progress\n", encoding="utf-8")
        (self.harness / "progress-foo.md").write_text(
            "2026-09-12 10:00 /work — one\n2026-09-12 11:00 /work — two\n", encoding="utf-8")

    def _main(self) -> tuple:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = pb.main(["--cwd", str(self.repo)])
        return rc, out.getvalue()

    def test_a_bound_task_with_a_tracker_prints_the_brief(self) -> None:
        tk.write(self.harness / "tracker-foo.md",
                 tk.new(title="Foo", project="demo", task="foo", objective="Done.",
                        next_step="Read the hook.", today="2026-09-12"))
        rc, out = self._main()
        self.assertEqual(rc, 0)
        self.assertIn("[agentm] demo · task foo", out)
        self.assertIn("Task state (queued): Not started.", out)
        self.assertIn("Task next: Read the hook.", out)
        self.assertIn("  2026-09-12 11:00 /work — two", out)
        self.assertLessEqual(len(out.splitlines()), pb.MAX_LINES)

    def test_no_tracker_prints_nothing_and_exits_three(self) -> None:
        self.assertEqual(self._main(), (pb.NO_BRIEF, ""))

    def test_an_unbound_directory_has_no_brief(self) -> None:
        (self.harness / "project.json").unlink()
        self.assertEqual(self._main(), (pb.NO_BRIEF, ""))


class AFolderRuledProject(unittest.TestCase):
    """A project whose `project.yaml` sets `recall_cwd_match` keeps its trackers
    to the folders it names, as it keeps the rest of its notes."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="agentm-brief-folder-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        vault = self.root / "Vault"
        (vault / ".obsidian").mkdir(parents=True)
        (vault / "agent").mkdir()
        self.rule = vault / "projects" / "demo" / "project.yaml"
        self.rule.parent.mkdir(parents=True)
        self.rule.write_text("slug: demo\nrecall_cwd_match:\n  - /demo-mono/\n", encoding="utf-8")
        tk.write(self.rule.parent / "tracker.md",
                 tk.new(title="Demo", project="demo", objective="Done.",
                        next_step="Read the hook.", today="2026-09-12"))
        # The vault backend lives in a plugin the CI runners do not install; a
        # shim over the in-repo stub stands in for it, as test_harness_memory's does.
        plugin = self.root / "vault-plugin"
        plugin.mkdir()
        (plugin / "storage_vault.py").write_text(
            "from vault_backend_stub import VaultBackend\nPROTOCOL = 'vault'\n", encoding="utf-8")
        for key, value in (("MEMORY_ROOT", str(vault / "agent")), ("OBSIDIAN_VAULT_SCRIPTS", str(plugin))):
            saved = os.environ.get(key)
            os.environ[key] = value
            self.addCleanup(lambda k=key, s=saved: os.environ.pop(k, None) if s is None
                            else os.environ.__setitem__(k, s))

    def repo(self, name: str) -> Path:
        harness = self.root / name / ".harness"
        harness.mkdir(parents=True)
        (harness / "project.json").write_text(json.dumps({"vault_project": "demo"}), encoding="utf-8")
        return harness.parent

    def brief(self, repo: Path) -> Optional[list]:
        with contextlib.redirect_stderr(io.StringIO()):
            return pb.brief_for(repo)

    def test_inside_the_folder_the_brief_prints(self) -> None:
        self.assertTrue(self.brief(self.repo("demo-mono")))

    def test_a_folder_bound_from_outside_gets_no_brief(self) -> None:
        self.assertIsNone(self.brief(self.repo("elsewhere")))

    def test_a_rule_that_cannot_be_read_gets_no_brief(self) -> None:
        self.rule.write_text("slug: demo\nrecall_cwd_match: /demo-mono/\n", encoding="utf-8")
        self.assertIsNone(self.brief(self.repo("demo-mono")))

    def test_an_unmarked_project_is_unaffected(self) -> None:
        self.rule.write_text("slug: demo\n", encoding="utf-8")
        self.assertTrue(self.brief(self.repo("elsewhere")))


if __name__ == "__main__":
    unittest.main()
