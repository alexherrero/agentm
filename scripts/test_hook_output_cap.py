#!/usr/bin/env python3
"""Every agentm hook's output stays under the host's 10,000-character limit.

Claude Code replaces any hook output over 10,000 characters with a ~2 KB
`<persisted-output>` preview, so a hook that prints more than that is mostly not
read. Over 14 days 1,075 of 1,191 recall injections and all 331 always-load
injections were replaced this way (vault task 218, finding U28).

This suite runs each hook that prints text with the worst input its code allows
and fails when the output passes `hook_output_cap.CAP` (9,000 characters, the
host's limit with headroom). `test_every_hook_is_accounted_for` fails when a hook
is added without saying which of the two kinds it is, so a new one cannot ship
unmeasured.

Nothing here reads or writes the operator's real state: every test builds its
own vault and runs under `engine_state_isolation`.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
_MEMORY = _REPO / "harness" / "skills" / "memory" / "scripts"
sys.path.insert(0, str(_REPO / "scripts"))
sys.path.insert(0, str(_MEMORY))

import go_hook  # noqa: E402
import hook_output_cap  # noqa: E402

CAP = hook_output_cap.CAP
HOOKS = _REPO / "harness" / "hooks"

# Each hook directory is one of: measured below (its output is text a model
# reads), or silent (it prints nothing the host injects; stdout is empty or
# goes to /dev/null, and what it writes goes to stderr or a file).
MEASURED = {
    "memory-recall-session-start",
    "memory-recall-prompt-submit",
    "harness-context-session-start",
    "project-brief-session-start",
    "compaction-reanchor",
    "verify-dispatch",
}
# The ones run here, by the name agentmd knows them under (task 214).
IN_AGENTMD = {
    "memory-recall-session-start": "session-start",
    "harness-context-session-start": "harness-context",
    "compaction-reanchor": "compaction-reanchor",
    "project-brief-session-start": "project-brief",
    "verify-dispatch": "verify-dispatch",
}
SILENT = {
    "compaction-marker",        # appends to a progress file
    "memory-automemory-note",   # appends to the night's queue
    "memory-reflect-stop",      # stderr only
    "vault-worktree-guard",     # a block reason goes to stderr
    "read-only-sessions",       # one line of JSON, or a reason on stderr
}


def _big(slug: str, size: int, fm: str = "") -> str:
    return f"---\nname: {slug}\nkind: reference\n{fm}---\n\n" + ("padding words here " * (size // 18))


class TheCapHelper(unittest.TestCase):
    def test_text_under_the_cap_is_returned_unchanged(self):
        self.assertEqual(hook_output_cap.clamp("a\nb\n"), "a\nb\n")

    def test_long_text_is_cut_at_a_line_and_says_so(self):
        text = "\n".join(f"line {i:04d} " + "x" * 80 for i in range(500))
        out = hook_output_cap.clamp(text)
        self.assertLessEqual(len(out), CAP)
        self.assertTrue(out.endswith(hook_output_cap.CUT_NOTE))
        body = out[: -len(hook_output_cap.CUT_NOTE)].rstrip("\n")
        self.assertTrue(body.split("\n")[-1].endswith("x" * 80), "a line was cut in two")

    def test_one_enormous_line_is_still_cut_to_the_cap(self):
        self.assertLessEqual(len(hook_output_cap.clamp("y" * 50_000)), CAP)

    def test_the_cap_has_headroom_under_the_hosts_limit(self):
        self.assertEqual(hook_output_cap.HOST_LIMIT, 10_000)
        self.assertLessEqual(CAP, hook_output_cap.HOST_LIMIT - 500)


class SessionStartOutput(unittest.TestCase):
    """The always-load tier, with notes as large as the operator could make them."""

    def _vault(self, root: Path, prefs: int = 2_500, others: int = 0) -> Path:
        std = root / "standards"
        std.mkdir(parents=True)
        (std / "user-preferences.md").write_text(_big("user-preferences", prefs, "priority: high\n"))
        (std / "storage-rules.md").write_text(_big("storage-rules", 40_000, "priority: high\n"))
        (std / "security-and-secret-governance.md").write_text(
            "---\nslug: security-and-secret-governance\nkind: reference\npriority: high\n---\n\n"
            "# Security\n\n## Where secrets live, and the one rule about them\n\nIntro line.\n\n"
            + "".join(f"- `thing-{i}` is kept in the keychain item `k{i}`. Never printed. " + "more words " * 60 + "\n"
                      for i in range(40)))
        for i in range(others):
            (std / f"extra-{i:02d}.md").write_text(_big(f"extra-{i}", 30_000))
        agent = root / "agent"
        agent.mkdir()
        return agent

    def _start(self, vault: Path, **kw) -> str:
        out = io.StringIO()
        go_hook.session_start(vault=vault, stdout=out, stderr=io.StringIO(), **kw)
        return out.getvalue()

    def test_a_normal_tier_is_well_under_the_cap(self):
        with tempfile.TemporaryDirectory() as d:
            out = self._start(self._vault(Path(d)))
        self.assertLess(len(out), CAP)

    def test_a_huge_user_preferences_and_many_notes_stay_under_the_cap(self):
        with tempfile.TemporaryDirectory() as d:
            out = self._start(self._vault(Path(d), prefs=80_000, others=60))
        self.assertLess(len(out), CAP)
        self.assertIn("user-preferences", out)

    def test_the_default_token_budget_does_not_let_the_cap_slip(self):
        with tempfile.TemporaryDirectory() as d:
            out = self._start(self._vault(Path(d), prefs=80_000, others=60),
                              token_budget=20_000)
        self.assertLess(len(out), CAP)


class PromptSubmitOutput(unittest.TestCase):
    """Five notes answer the prompt, the most the hook sends, each as large as a
    note can be."""

    def _run(self, fm: str = "") -> str:
        with tempfile.TemporaryDirectory() as d:
            vault = Path(d)
            (vault / "memory").mkdir()
            for i in range(5):
                (vault / "memory" / f"n{i:03d}.md").write_text(
                    _big(f"n{i}", 40_000, fm) + "\nWhat is known about widgets.\n", encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            go_hook.prompt_submit(vault=vault, prompt="what do we know about widgets", stdout=out, stderr=err)
        sent = out.getvalue().count("`memory/n0")
        self.assertIn(f"Loaded {sent} relevant entries", err.getvalue(), "the line counts what was sent")
        return out.getvalue()

    def test_five_huge_notes_send_pointers_well_under_the_cap(self):
        out = self._run()
        self.assertEqual(out.count("`memory/n0"), 5)
        self.assertLess(len(out), 4_000)

    def test_giant_titles_and_summaries_are_cut_to_a_pointers_size(self):
        out = self._run(f"title: {'T' * 5_000}\nsummary: {'S ' * 5_000}\n")
        self.assertEqual(out.count("`memory/n0"), 5)
        self.assertLess(len(out), CAP)

    def test_giant_tags_are_cut_at_the_cap_and_say_so(self):
        out = self._run(f"tags: [{'a tag, ' * 500}]\n")
        self.assertLessEqual(len(out), CAP)
        self.assertTrue(out.rstrip().endswith(hook_output_cap.CUT_NOTE))
        self.assertIn(out.count("`memory/n0"), range(1, 5))


@unittest.skipIf(os.name == "nt", "bash hooks")
class HooksRunEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        (self.home / ".claude").mkdir(parents=True)
        (self.home / ".claude" / ".agentm-config.json").write_text(json.dumps({"schema_version": 2}))
        (self.home / ".local" / "share" / "agentm").mkdir(parents=True)
        (self.home / ".local" / "share" / "agentm" / "current").symlink_to(_REPO, target_is_directory=True)
        self.proj = self.root / "proj"
        (self.proj / ".harness").mkdir(parents=True)
        self.state = self.root / "state"

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, hook: str, payload: dict, **env_over) -> subprocess.CompletedProcess:
        env = {**os.environ, "HOME": str(self.home), "AGENTM_STATE_DIR": str(self.state),
               "AGENTM_RECALL_HISTORY": str(self.root / "recall-history.jsonl")}
        for k in ("AGENTM_INSTALL_PREFIX", "MEMORY_ROOT", "MEMORY_VAULT_PATH", "AGENTM_HOME"):
            env.pop(k, None)
        env.update(env_over)
        return go_hook.run(IN_AGENTMD[hook], payload, env, cwd=self.proj)

    def _allow_the_check(self) -> None:
        self.state.mkdir(exist_ok=True)
        (self.state / "save-checks.json").write_text(json.dumps({"projects": [str(self.proj.resolve())]}))

    def test_the_session_start_hook_with_a_huge_tier_stays_under_the_cap(self):
        vault = SessionStartOutput()._vault(self.root / "v", prefs=80_000, others=40)
        r = self._run("memory-recall-session-start",
                      {"session_id": "s1", "cwd": str(self.proj), "source": "startup"},
                      MEMORY_VAULT_PATH=str(vault))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.strip(), "the hook printed nothing; the test proves nothing")
        self.assertLess(len(r.stdout), CAP)

    def test_the_context_hook_with_three_hundred_named_plans_stays_under_the_cap(self):
        (self.proj / ".harness" / "project.json").write_text(json.dumps({"vault_project": "proj"}))
        for i in range(300):
            (self.proj / ".harness" / f"PLAN-a-fairly-long-plan-name-{i:03d}.md").write_text("# p\n")
        r = self._run("harness-context-session-start", {"session_id": "s", "cwd": str(self.proj)})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Named-plan mode", r.stdout)
        self.assertLess(len(r.stdout), CAP)
        self.assertIn("more", r.stdout)

    def test_the_brief_over_giant_trackers_stays_under_the_cap(self):
        harness = self.proj / ".harness"
        (harness / "project.json").write_text(json.dumps({"vault_project": "proj"}))
        (harness / "active-plan").write_text("big\n")
        (harness / "PLAN-big.md").write_text("# p\n")
        (harness / "progress-big.md").write_text(("word " * 2_000 + "\n") * 9)
        (harness / "tracker-big.md").write_text(
            "---\nkind: tracker\ntitle: T\nproject: proj\nstatus: active\nopened: 2026-09-10\nupdated: 2026-09-12\nclosed:\n---\n\n"
            "## Objective\n\nDone.\n\n## State\n\n" + ("state " * 2_000 + "\n") * 9 + "\n## Next\n\n" + ("next " * 2_000 + "\n") * 9 + "\n## Outcome\n")
        r = self._run("project-brief-session-start", {"session_id": "s", "cwd": str(self.proj)})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Task state (active): state", r.stdout)
        self.assertLess(len(r.stdout), CAP)

    def test_the_reanchor_text_is_short(self):
        for name in ("PLAN.md", "progress.md"):
            (self.proj / ".harness" / name).write_text("x\n")
        r = self._run("compaction-reanchor", {"session_id": "s", "cwd": str(self.proj), "source": "compact"})
        self.assertIn("resumed from a **compaction**", r.stdout)
        self.assertLess(len(r.stdout), 1_000)

    def test_the_verify_hook_with_a_noisy_script_stays_under_the_cap_and_keeps_the_verdict(self):
        verify = self.proj / ".harness" / "verify.sh"
        verify.write_text("#!/usr/bin/env bash\nfor i in $(seq 1 2000); do echo \"noise line $i padding padding\"; done\n"
                          "echo 'FINAL VERDICT: failed' >&2\nexit 1\n")
        verify.chmod(0o755)
        target = self.proj / "a.txt"
        target.write_text("x")
        self._allow_the_check()
        r = self._run("verify-dispatch", {"tool_input": {"file_path": str(target)}})
        self.assertEqual(r.returncode, 1)
        self.assertLess(len(r.stdout) + len(r.stderr), CAP)
        self.assertIn("FINAL VERDICT: failed", r.stderr)
        self.assertIn("noise line 2000", r.stdout)

    def test_the_verify_hook_passes_a_quiet_script_through_untouched(self):
        verify = self.proj / ".harness" / "verify.sh"
        verify.write_text("#!/usr/bin/env bash\necho ok\nexit 0\n")
        verify.chmod(0o755)
        target = self.proj / "a.txt"
        target.write_text("x")
        self._allow_the_check()
        r = self._run("verify-dispatch", {"tool_input": {"file_path": str(target)}})
        self.assertEqual((r.returncode, r.stdout), (0, "ok\n"))


class EveryHookIsAccountedFor(unittest.TestCase):
    def test_every_hook_is_accounted_for(self):
        on_disk = {p.name for p in HOOKS.iterdir() if p.is_dir() and p.name != "lib"}
        unknown = on_disk - MEASURED - SILENT
        self.assertFalse(unknown, f"hooks with no output measurement: {sorted(unknown)}. Add each to "
                                  "MEASURED (and test its worst case here) or to SILENT (and say why).")
        stale = (MEASURED | SILENT) - on_disk
        self.assertFalse(stale, f"named here but gone: {sorted(stale)}")



sys.path.insert(0, str(_REPO / "scripts"))
from engine_state_isolation import isolate_module  # noqa: E402

isolate_module(globals())

if __name__ == "__main__":
    unittest.main()
