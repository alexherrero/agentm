#!/usr/bin/env python3
"""Antigravity registration of agentm's recall hooks (task: automatic recall on agy).

Two halves.

GeneratorTests pin what `scripts/emit_agy_hooks.py` writes from the installed hooks:
which hooks reach agy, on which agy event, through which command.

AgyChainTests run the *real* hooks the way agy does: take a handler's command out of the
generated `hooks.json`, run it with
`sh -c` from the plugin directory, feed it the payload agy 1.4 documents on stdin
(camelCase `conversationId` / `workspacePaths` / `transcriptPath` / `lastUserInput`),
and read the one JSON object it prints. Nothing is stubbed on the path under test; the
only stand-in is reflect.py, which the marker proofs need to observe, planted in a tree
AGENTM_HOME names, so the rest of the chain stays the shipped code.

The proof that matters is the marker one. memory-recall-session-start once wrote
`.harness/session-id-<sid>.start` naming the host's transcript, and an idle hook
later reflected on that file in Claude Code's format with --route aimed at the real
vault. An agy transcript is a different format. The markers retired in task 199 and
the idle hook on 2026-12-12; TestMarkerProof now shows that no session, agy's or
Claude Code's, writes a marker, even with both agy guards removed.

Hermetic: a fake HOME whose `.claude/.agentm-config.json` resolves the memory scripts
to THIS repo, a fixture vault, and a private TMPDIR. The live ~/.claude and ~/.gemini are never read or
written.

Run: python3 scripts/test_agy_recall_hooks.py
Skipped on non-POSIX (bash hooks, `sh -c`).
"""
from __future__ import annotations

import atexit
import functools
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
_HOOKS = _REPO / "harness" / "hooks"

sys.path.insert(0, str(_HERE))
import go_hook  # noqa: E402

_spec = importlib.util.spec_from_file_location("emit_agy_hooks", _HERE / "emit_agy_hooks.py")
emit = importlib.util.module_from_spec(_spec)
sys.modules["emit_agy_hooks"] = emit
_spec.loader.exec_module(emit)

# The five hooks that declare antigravity, and the agy event each is registered on.
_REGISTERED = {
    "memory-recall-session-start": "SessionStart",
    "project-brief-session-start": "SessionStart",
    "memory-recall-prompt-submit": "PreInvocation",
    "vault-worktree-guard": "PreToolUse",
    "verify-dispatch": "PostToolUse",
}
# The name agentmd knows each one under (task 214). It speaks agy's contract itself.
_IN_AGENTMD = {"memory-recall-session-start": "session-start", "memory-recall-prompt-submit": "prompt-submit",
               "project-brief-session-start": "project-brief",
               "vault-worktree-guard": "vault-worktree-guard", "verify-dispatch": "verify-dispatch"}
# Claude Code's alone: bound to Claude's transcript, compaction events, or reached
# only as a sibling of a registered hook.
_CLAUDE_ONLY = (
    "memory-reflect-stop", "harness-context-session-start",
    "compaction-marker", "compaction-reanchor", "memory-automemory-note",
)

_ALWAYS_LOAD_SENTINEL = "ALWAYS_LOAD_SENTINEL_BODY"
_RECALL_SENTINEL = "PROMPT_RECALL_SENTINEL_BODY"
_QUERY_TERM = "quokkaflange"
_PROMPT = f"how does the {_QUERY_TERM} protocol handle widget alignment?"


@unittest.skipIf(os.name == "nt", "the generator writes `sh -c` lines and the PowerShell installer has no counterpart")
class GeneratorTests(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.prefix = self.root / "prefix"
        self.prefix.mkdir()
        (self.prefix / "hooks").symlink_to(_HOOKS)
        self.out = self.root / "plugin"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _emit(self, version: str = "9.9.9") -> dict:
        rc = emit.emit(self.prefix, self.out, version)
        self.assertEqual(rc, 0)
        return json.loads((self.out / "hooks.json").read_text(encoding="utf-8"))

    def test_registers_the_declared_hooks_on_the_right_agy_events(self) -> None:
        hooks = self._emit()
        self.assertEqual(set(hooks), set(_REGISTERED))
        for name, event in _REGISTERED.items():
            self.assertTrue(hooks[name]["enabled"], name)
            # A PostToolUse hook also gets the handler that delivers what it said.
            expected = [event, "PreInvocation"] if event == "PostToolUse" else [event]
            self.assertEqual([k for k in hooks[name] if k != "enabled"], expected, name)
            self.assertEqual(len(hooks[name][event]), 1, name)

    def test_claude_only_hooks_are_not_registered(self) -> None:
        hooks = self._emit()
        for name in _CLAUDE_ONLY:
            self.assertNotIn(name, hooks)

    def test_every_handler_carries_the_host_and_the_off_switch(self) -> None:
        hooks = self._emit()
        for name, event in _REGISTERED.items():
            entry = hooks[name][event][0]
            h = entry["hooks"][0] if event in ("PreToolUse", "PostToolUse") else entry
            self.assertEqual(h["type"], "command")
            cmd = h["command"]
            self.assertIn("AGENTM_HOST=antigravity", cmd, name)
            self.assertTrue(cmd.endswith(f" hook {_IN_AGENTMD[name]} --host antigravity"), cmd)
            self.assertNotRegex(cmd, "bash |python")
            if event in ("PreToolUse", "PostToolUse"):
                self.assertNotIn("AGENTM_AGY_RECALL", cmd, name)
            else:
                self.assertIn('[ "${AGENTM_AGY_RECALL:-}" = off ]', cmd, name)
                # As many characters as recall is cut at there, or it would bind first.
                self.assertIn('RECALL_TOKEN_BUDGET="${RECALL_TOKEN_BUDGET:-10000}"', cmd, name)

    def test_handlers_keep_the_fragments_timeout_and_matcher(self) -> None:
        hooks = self._emit()
        for name, event in _REGISTERED.items():
            entry = hooks[name][event][0]
            h = entry["hooks"][0] if event in ("PreToolUse", "PostToolUse") else entry
            frag = json.loads((_HOOKS / name / "settings-fragment-bash.json").read_text("utf-8"))
            claude_event = "UserPromptSubmit" if event == "PreInvocation" else event
            self.assertEqual(h["timeout"], frag["hooks"][claude_event][0]["hooks"][0]["timeout"])
        self.assertEqual(hooks["vault-worktree-guard"]["PreToolUse"][0]["matcher"], "run_command")
        self.assertEqual(
            [h["command"] for h in hooks["verify-dispatch"]["PreInvocation"]],
            [f"AGENTM_HOST=antigravity {emit.AGENTMD} hook post-tool-feedback --host antigravity"])
        self.assertEqual(
            hooks["verify-dispatch"]["PostToolUse"][0]["matcher"],
            "write_file|write_to_file|edit_file|replace_file_content|multi_replace_file_content",
        )

    def test_a_hook_in_agentmd_runs_the_binary_that_belongs_to_the_install(self) -> None:
        # A package install has no binary beside its plugin: the release's own,
        # through `current`. A source install built one into the prefix.
        command = self._emit()["memory-recall-session-start"]["SessionStart"][0]["command"]
        self.assertIn(f"{emit.AGENTMD} hook session-start", command)
        (self.prefix / "bin").mkdir()
        (self.prefix / "bin" / "agentmd").write_text("", encoding="utf-8")
        command = self._emit()["memory-recall-session-start"]["SessionStart"][0]["command"]
        self.assertIn(f"{self.prefix}/bin/agentmd hook session-start", command)
        self.assertNotIn("AGENTM_HOME", command)

    def test_a_missing_binary_blocks_no_tool_call(self) -> None:
        # agy reads what a PreToolUse hook prints as its answer: nothing is no opinion.
        command = self._emit()["vault-worktree-guard"]["PreToolUse"][0]["hooks"][0]["command"]
        for home in ({"AGENTM_HOME": str(self.root / "gone")}, {}):
            with self.subTest(env=home):
                r = subprocess.run(["sh", "-c", command], input="{}", capture_output=True, text=True, timeout=30,
                                   env={"PATH": os.environ["PATH"], "HOME": str(self.root), **home})
                self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
                self.assertIn("agentm: no program at ", r.stderr)

    def test_no_python_goes_in_and_the_manifest_names_the_plugin(self) -> None:
        self._emit(version="9.9.9")
        self.assertEqual([p.name for p in self.out.rglob("*.py")], [])
        manifest = json.loads((self.out / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "agentm")
        self.assertEqual(manifest["version"], "9.9.9")

    def test_a_relative_prefix_still_gives_an_absolute_path_to_the_binary(self) -> None:
        # agy runs a handler from the plugin's directory; a relative path would
        # resolve against that and the hook would silently do nothing.
        (self.prefix / "bin").mkdir()
        (self.prefix / "bin" / "agentmd").write_text("", encoding="utf-8")
        (self.root / "rel").symlink_to(self.prefix)
        here = os.getcwd()
        os.chdir(self.root)
        try:
            self.assertEqual(emit.main(["--prefix", "rel", "--out", str(self.out)]), 0)
        finally:
            os.chdir(here)
        hooks = json.loads((self.out / "hooks.json").read_text(encoding="utf-8"))
        for name, event in _REGISTERED.items():
            entry = hooks[name][event][0]
            cmd = entry["hooks"][0]["command"] if event in ("PreToolUse", "PostToolUse") else entry["command"]
            self.assertRegex(cmd, rf"[ '\"]/\S*/rel/bin/agentmd'? hook {_IN_AGENTMD[name]} ")

    def test_a_rebuild_replaces_the_plugin_rather_than_adding_to_it(self) -> None:
        self._emit()
        (self.out / "stale.txt").write_text("left by an earlier build", encoding="utf-8")
        self._emit()
        self.assertFalse((self.out / "stale.txt").exists())

    def _fake_prefix(self, hook_md_hosts: str, fragment: dict | None) -> Path:
        prefix = self.root / "fake"
        d = prefix / "hooks" / "odd-hook"
        d.mkdir(parents=True)
        (d / "hook.md").write_text(
            f"---\nname: odd-hook\nsupported_hosts: {hook_md_hosts}\n---\n", encoding="utf-8")
        if fragment is not None:
            (d / "settings-fragment-bash.json").write_text(json.dumps(fragment), encoding="utf-8")
        return prefix

    def test_a_hook_that_runs_anything_but_agentmd_is_refused(self) -> None:
        self._emit()
        fragment = {"hooks": {"PreToolUse": [{"matcher": ".*", "hooks": [{"type": "command", "command": ""}]}]}}
        said = fragment["hooks"]["PreToolUse"][0]["hooks"][0]
        prefix = self._fake_prefix("[claude-code, antigravity]", fragment)
        path = prefix / "hooks" / "odd-hook" / "settings-fragment-bash.json"
        for command in ("bash odd-hook.sh", "python3 x.py", "agentmd hook odd && python3 x.py", "agentmd hook odd --host x",
                        "agentmd hook $(python3 x.py)", "agentmd hook ", "agentmd hook odd\n", ""):
            with self.subTest(command=command):
                said["command"] = command
                path.write_text(json.dumps(fragment), encoding="utf-8")
                with self.assertRaisesRegex(emit.EmitError, "odd-hook: .*not `agentmd hook <name>`"):
                    emit.emit(prefix, self.out, "10.0.0")
        # And the plugin that is there stays as it is.
        self.assertIn('"9.9.9"', (self.out / "plugin.json").read_text())
        said["command"] = "agentmd hook odd"
        path.write_text(json.dumps(fragment), encoding="utf-8")
        self.assertEqual(emit.emit(prefix, self.out, "10.0.0"), 0)

    def test_a_declared_hook_on_an_event_agy_has_no_twin_for_is_an_error(self) -> None:
        # A registration that quietly lacks a handler is how a guard goes missing.
        prefix = self._fake_prefix("[claude-code, antigravity]", {"hooks": {"PreCompact": [
            {"matcher": ".*", "hooks": [{"type": "command", "command": "agentmd hook odd"}]}]}})
        with self.assertRaisesRegex(emit.EmitError, "PreCompact"):
            emit.build_hooks(prefix)
        self.assertEqual(emit.main(["--prefix", str(prefix), "--out", str(self.out)]), 1)

    def test_a_declared_hook_with_no_fragment_is_an_error(self) -> None:
        prefix = self._fake_prefix("[antigravity]", None)
        with self.assertRaises(emit.EmitError):
            emit.build_hooks(prefix)

    def test_nothing_declared_means_nothing_to_register(self) -> None:
        prefix = self._fake_prefix("[claude-code]", {"hooks": {"SessionStart": []}})
        self.assertEqual(emit.main(["--prefix", str(prefix), "--out", str(self.out)]), 3)
        self.assertFalse(self.out.exists())

    def test_each_registered_hook_declares_antigravity_in_its_own_doc(self) -> None:
        for name in _REGISTERED:
            self.assertIn("antigravity", emit.supported_hosts(_HOOKS / name / "hook.md"), name)
        for name in _CLAUDE_ONLY:
            self.assertNotIn("antigravity", emit.supported_hosts(_HOOKS / name / "hook.md"), name)

    def test_emits_agentm_skills_while_ignoring_third_party_skills_and_agents(self) -> None:
        skills_dir = self.prefix / "skills"
        skills_dir.mkdir()
        (skills_dir / "console").symlink_to(_REPO / "harness" / "skills" / "console")
        (skills_dir / "memory").symlink_to(_REPO / "harness" / "skills" / "memory")
        (skills_dir / "doctor").symlink_to(_REPO / "adapters" / "claude-code" / "skills" / "doctor")
        unrelated = skills_dir / "my-personal-skill"
        unrelated.mkdir()
        (unrelated / "SKILL.md").write_text("---\nname: my-personal-skill\n---\n", encoding="utf-8")

        # An older install's copy of the retired adapt-evaluator (GH #840), and
        # an agent of the operator's own: agentm ships no agent, so neither is
        # carried into the Antigravity plugin.
        agents_dir = self.prefix / "agents"
        agents_dir.mkdir()
        (agents_dir / "adapt-evaluator.md").write_text("---\nname: adapt-evaluator\ntools: Read\n---\nold\n", encoding="utf-8")
        (agents_dir / "my-agent.md").write_text("---\nname: my-agent\n---\nmine\n", encoding="utf-8")

        self._emit()
        for name in ("console", "doctor", "memory"):
            self.assertTrue((self.out / "skills" / name / "SKILL.md").is_file(), name)
        self.assertFalse((self.out / "skills" / "my-personal-skill").exists())

        mem_skill = (self.out / "skills" / "memory" / "SKILL.md").read_text(encoding="utf-8")
        _fm, mem_body = emit._split_frontmatter(mem_skill)
        self.assertLessEqual(len(mem_body.encode("utf-8")), emit._SKILL_BODY_LIMIT_BYTES)
        self.assertTrue((self.out / "skills" / "memory" / "references" / "SKILL.full.md").is_file())

        self.assertFalse((self.out / "agents").exists())


@functools.lru_cache(maxsize=None)
def _built_plugin() -> Path:
    """The plugin of a release built from this tree, which `agentmd update` hands to agy."""
    import build_release
    tmp = Path(tempfile.mkdtemp(prefix="agentm-agy-release-"))
    atexit.register(shutil.rmtree, tmp, ignore_errors=True)
    with tarfile.open(build_release.build(_REPO, "0.0.0", tmp, allow_dirty=True)) as tar:
        tar.extractall(tmp, [m for m in tar.getmembers() if "/antigravity/agentm/" in m.name])
    return tmp / "agentm-0.0.0" / "antigravity" / "agentm"


@unittest.skipIf(os.name == "nt", "bash hooks run through `sh -c` — POSIX only")
class _AgyFixture(unittest.TestCase):
    """The fake machine both chain test classes run on (it defines no tests itself)."""

    def setUp(self) -> None:
        # mkdtemp + ignore_errors, kept from when the idle hook launched a
        # detached chain (retired 2026-12-12, GH #840).
        self.root = Path(tempfile.mkdtemp(prefix="agentm-agy-hooks-test-"))
        self.vault = self.root / "vault"
        (self.vault / "memory").mkdir(parents=True)
        self.ws = self.root / "workspace"
        self.ws.mkdir()
        self.fake_home = self.root / "home"
        (self.fake_home / ".claude").mkdir(parents=True)
        (self.fake_home / ".claude" / ".agentm-config.json").write_text(
            json.dumps({"schema_version": 2}), encoding="utf-8")
        # An installed release, reached through `current` (task 211: no clone record).
        current = self.fake_home / ".local" / "share" / "agentm" / "current"
        (current / "bin").mkdir(parents=True)
        (current / "bin" / "agentmd").symlink_to(go_hook.agentmd())
        for p in _REPO.iterdir():
            if not p.name.startswith(".") and p.name != "bin":
                (current / p.name).symlink_to(p)
        self.tmpdir = self.root / "tmp"
        self.tmpdir.mkdir()
        self.plugin = _built_plugin()
        self.hooks = json.loads((self.plugin / "hooks.json").read_text(encoding="utf-8"))
        # agy's transcript lives under ~/.gemini/…; this one is under the fake home.
        self.agy_transcript = (self.fake_home / ".gemini" / "antigravity-cli" / "conversations"
                               / "conv-1" / "transcript_full.jsonl")
        self.agy_transcript.parent.mkdir(parents=True)
        self.agy_transcript.write_text(
            json.dumps({"step_index": 0, "source": "USER", "type": "USER_INPUT",
                        "status": "DONE", "content": "hello"}) + "\n", encoding="utf-8")

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    # ── helpers ──────────────────────────────────────────────────────────────

    def _env(self, **over) -> dict:
        env = {**os.environ, "HOME": str(self.fake_home), "TMPDIR": str(self.tmpdir),
               "MEMORY_VAULT_PATH": str(self.vault), "MEMORY_ROOT": str(self.vault),
               "AGENTM_RECALL_HISTORY": str(self.root / "recall-history.jsonl"),
               "RECALL_BUDGET_MS": "60000", "PYTHONDONTWRITEBYTECODE": "1"}
        for k in ("AGENTM_INSTALL_PREFIX", "AGENTM_HOST", "AGENTM_AGY_RECALL"):
            env.pop(k, None)
        # A machine with agentm installed has `agentmd` on PATH, which knows the
        # real vault. Leave it off PATH: the hooks here name this tree's by path.
        env["PATH"] = os.pathsep.join(
            d for d in env.get("PATH", "").split(os.pathsep)
            if d and not os.access(os.path.join(d, "agentmd"), os.X_OK))
        env.update(over)
        return env

    def _command(self, hook: str, event: str | None = None) -> str:
        entry = self.hooks[hook][event or _REGISTERED[hook]][0]
        return entry["hooks"][0]["command"] if "hooks" in entry else entry["command"]

    def _payload(self, *, prompt: str = "", transcript: Path | None = None,
                 conversation: str = "conv-1") -> dict:
        p = {"conversationId": conversation, "workspacePaths": [str(self.ws)],
             "transcriptPath": str(transcript or self.agy_transcript),
             "artifactDirectoryPath": str(self.root / "artifacts"), "modelName": "auto"}
        if prompt:
            p["lastUserInput"] = prompt
        return p

    def _run(self, command: str, payload: dict, **env_over) -> subprocess.CompletedProcess:
        """Run one handler the way agy does: `sh -c`, cwd = the plugin root, JSON on stdin."""
        return subprocess.run(["sh", "-c", command], input=json.dumps(payload),
                              env=self._env(**env_over), cwd=str(self.plugin),
                              capture_output=True, text=True)

    def _answer(self, r: subprocess.CompletedProcess) -> dict:
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout.strip()
        self.assertTrue(out, f"agy needs one JSON object on stdout; got nothing. stderr: {r.stderr}")
        ans = json.loads(out)
        self.assertIsInstance(ans, dict)
        return ans

    def _seed_always_load(self) -> None:
        d = self.vault / "memory" / "_always-load"
        d.mkdir(parents=True, exist_ok=True)
        (d / "conv.md").write_text(
            f"---\nname: conv\ndescription: a test convention\nmetadata:\n  type: reference\n---\n\n"
            f"{_ALWAYS_LOAD_SENTINEL}\n", encoding="utf-8")

    def _seed_recallable(self) -> None:
        (self.vault / "memory" / "matching-entry.md").write_text(
            f"---\nname: matching-entry\nkind: convention\ndescription: a fixture entry\n---\n\n"
            f"{_RECALL_SENTINEL} the {_QUERY_TERM} protocol governs widget alignment.\n",
            encoding="utf-8")
        (self.vault / "memory" / "unrelated-entry.md").write_text(
            "---\nname: unrelated-entry\nkind: convention\ndescription: a fixture entry\n---\n\n"
            "Sourdough hydration ratios for a cold winter kitchen.\n", encoding="utf-8")
        go_hook.reindex(self._env())

    def _markers(self) -> list[Path]:
        return sorted(p for d in (self.ws, self.plugin) for p in d.glob(".harness/session-id-*"))


@unittest.skipIf(os.name == "nt", "bash hooks run through `sh -c` — POSIX only")
class AgyChainTests(_AgyFixture):

    # ── the hooks deliver what agy needs ─────────────────────────────────────

    def test_session_start_recall_arrives_as_a_system_message(self) -> None:
        self._seed_always_load()
        ans = self._answer(self._run(self._command("memory-recall-session-start"), self._payload()))
        (step,) = ans["injectSteps"]
        # systemMessage persists in the conversation; agy wants it nested, not a bare string.
        self.assertIn(_ALWAYS_LOAD_SENTINEL, step["systemMessage"]["systemMessage"])

    def test_per_message_recall_arrives_as_a_one_turn_message_matching_the_prompt(self) -> None:
        self._seed_recallable()
        cmd = self._command("memory-recall-prompt-submit")
        ans = self._answer(self._run(cmd, self._payload(prompt=_PROMPT)))
        (step,) = ans["injectSteps"]
        self.assertIsInstance(step["ephemeralMessage"], str)   # one turn, a plain string
        self.assertIn(_RECALL_SENTINEL, step["ephemeralMessage"])
        self.assertNotIn("unrelated-entry", step["ephemeralMessage"])

    def test_recall_runs_once_per_user_message_though_agy_fires_before_every_model_call(self) -> None:
        self._seed_recallable()
        cmd = self._command("memory-recall-prompt-submit")
        first = self._answer(self._run(cmd, self._payload(prompt=_PROMPT)))
        self.assertIn("injectSteps", first)
        # agy's PreInvocation fires again before each model call of the same turn,
        # carrying the same lastUserInput: the hook must say nothing the second time.
        for _ in range(2):
            self.assertEqual(self._answer(self._run(cmd, self._payload(prompt=_PROMPT))), {})
        # A different message is a new turn and recalls again. Since task 220 a
        # note this session already has is not sent twice, so the new turn
        # brings the note it has not had and leaves out the one it has.
        (self.vault / "memory" / "second-entry.md").write_text(
            f"---\nname: second-entry\nkind: convention\ndescription: a fixture entry\n---\n\n"
            f"SECOND_RECALL_SENTINEL the {_QUERY_TERM} protocol also governs widget alignment.\n",
            encoding="utf-8")
        go_hook.reindex(self._env())
        again = self._answer(self._run(cmd, self._payload(prompt=_PROMPT + " and then?")))
        self.assertIn("injectSteps", again)
        (step,) = again["injectSteps"]
        self.assertIn("SECOND_RECALL_SENTINEL", step["ephemeralMessage"])
        self.assertNotIn("matching-entry", step["ephemeralMessage"])

    def test_a_prompt_nothing_matches_adds_nothing(self) -> None:
        self._seed_recallable()
        cmd = self._command("memory-recall-prompt-submit")
        self.assertEqual(self._answer(self._run(cmd, self._payload(prompt="zzzz yyyy xxxx"))), {})

    def test_project_brief_answers_in_agys_shape(self) -> None:
        ans = self._answer(self._run(self._command("project-brief-session-start"), self._payload()))
        self.assertLessEqual(set(ans), {"injectSteps"})
        for step in ans.get("injectSteps", []):
            self.assertIn("systemMessage", step)

    def test_an_oversized_always_load_set_is_trimmed_by_the_engine_before_agy_cuts_it(self) -> None:
        # Measured on agy 1.4.12: one injected message is cut at 49,309 characters,
        # head kept, tail replaced by "<truncated N bytes>". The registered budget keeps
        # the engine under that, so it drops whole entries and names them instead.
        d = self.vault / "memory" / "_always-load"
        d.mkdir(parents=True, exist_ok=True)
        for slug in ("first-big", "second-big"):
            (d / f"{slug}.md").write_text(
                f"---\nname: {slug}\ndescription: big\nmetadata:\n  type: reference\n---\n\n"
                + ("padding padding padding padding\n" * 800), encoding="utf-8")   # ~25 KB each
        ans = self._answer(self._run(self._command("memory-recall-session-start"), self._payload()))
        text = ans["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertLess(len(text), 46_000, "agy would cut this mid-entry")
        self.assertIn("recall truncated", text)         # the engine's own note, which the model reads
        self.assertIn("always-load", text)

    def test_a_budget_already_in_the_environment_wins(self) -> None:
        d = self.vault / "memory" / "_always-load"
        d.mkdir(parents=True, exist_ok=True)
        (d / "only.md").write_text(
            "---\nname: only\ndescription: d\nmetadata:\n  type: reference\n---\n\n"
            + ("padding padding padding padding\n" * 800), encoding="utf-8")        # ~6.4k est. tokens
        cmd = self._command("memory-recall-session-start")
        tight = self._answer(self._run(cmd, self._payload(), RECALL_TOKEN_BUDGET="100"))
        self.assertIn("recall truncated", tight["injectSteps"][0]["systemMessage"]["systemMessage"])

    def test_the_off_switch_lists_a_scripted_conversation_for_the_compile(self) -> None:
        # A script's `agy -p` run is recorded out of band: nothing reaches
        # the conversation, and the nightly lesson compile skips it.
        state = self.root / "state"
        r = self._run(self._command("memory-recall-session-start"), self._payload(conversation="conv-9"),
                      AGENTM_AGY_RECALL="off", AGENTM_STATE_DIR=str(state))
        self.assertEqual(self._answer(r), {})
        rows = [json.loads(l) for l in
                (state / "lesson-compile" / "scripted-agy.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([row["conversation"] for row in rows], ["conv-9"])
        # And by the compile's own reader.
        sys.path.insert(0, str(_REPO / "harness" / "skills" / "memory" / "scripts"))
        import lesson_compile
        with mock.patch.dict(os.environ, {"AGENTM_STATE_DIR": str(state)}):
            self.assertEqual(lesson_compile.scripted_agy(datetime.now(timezone.utc)), {"conv-9"})

    def test_only_session_start_lists_the_conversation(self) -> None:
        state = self.root / "state"
        cmd = self._command("memory-recall-prompt-submit")
        r = self._run(cmd, self._payload(prompt="hello"), AGENTM_AGY_RECALL="off", AGENTM_STATE_DIR=str(state))
        self.assertEqual(self._answer(r), {})
        self.assertFalse((state / "lesson-compile" / "scripted-agy.jsonl").exists())

    def test_a_listing_that_fails_still_answers_empty(self) -> None:
        blocked = self.root / "state-is-a-file"
        blocked.write_text("not a folder", encoding="utf-8")
        r = self._run(self._command("memory-recall-session-start"), self._payload(),
                      AGENTM_AGY_RECALL="off", AGENTM_STATE_DIR=str(blocked))
        self.assertEqual(self._answer(r), {})

    def test_the_off_switch_answers_empty_and_runs_no_hook(self) -> None:
        self._seed_always_load()
        r = self._run(self._command("memory-recall-session-start"), self._payload(),
                      AGENTM_AGY_RECALL="off")
        self.assertEqual(self._answer(r), {})
        self.assertNotIn(_ALWAYS_LOAD_SENTINEL, r.stdout)
        self.assertEqual(self._markers(), [])


@unittest.skipIf(os.name == "nt", "bash hooks run through `sh -c` — POSIX only")
class TestMarkerProof(_AgyFixture):
    """No session writes a marker an old idle job could mis-read."""

    def setUp(self) -> None:
        super().setUp()
        # The memory script whose effect the proofs observe, planted over the
        # real one in a tree AGENTM_HOME names for this class's runs.
        self.reflect_log = self.root / "reflect-calls.log"
        self.state = self.root / "state"
        self.tree = self.root / "tree"
        scripts = self.tree / "harness" / "skills" / "memory" / "scripts"
        shutil.copytree(_REPO / "harness" / "skills" / "memory" / "scripts", scripts)
        (self.tree / "scripts").mkdir()
        (self.tree / "bin").mkdir()
        (self.tree / "bin" / "agentmd").symlink_to(go_hook.agentmd())
        shutil.copy2(_REPO / "scripts" / "harness_memory.py", self.tree / "scripts" / "harness_memory.py")
        (scripts / "reflect.py").write_text(
            "import sys\nopen(%r, 'a').write(sys.argv[1] + '\\n')\n" % str(self.reflect_log),
            encoding="utf-8")

    def _env(self, **over) -> dict:
        return super()._env(**{"AGENTM_HOME": str(self.tree), "AGENTM_STATE_DIR": str(self.state), **over})

    def _claude_start(self, payload: dict) -> subprocess.CompletedProcess:
        return go_hook.run("session-start", payload, self._env(), cwd=self.ws)

    def _reflected(self) -> list[str]:
        return self.reflect_log.read_text(encoding="utf-8").split() if self.reflect_log.exists() else []

    def _without(self, command: str, token: str) -> str:
        self.assertIn(token, command)
        return command.replace(token, "", 1)

    # ── the proof ────────────────────────────────────────────────────────────

    def test_an_agy_session_start_leaves_no_marker_and_mines_nothing(self) -> None:
        self._seed_always_load()
        for hook in ("memory-recall-session-start", "project-brief-session-start"):
            self._answer(self._run(self._command(hook), self._payload()))
        self.assertEqual(self._markers(), [])
        self.assertEqual(self._reflected(), [], "a session-start hook handed reflect.py something")

    def test_the_transcript_location_alone_blocks_the_marker(self) -> None:
        # A registration that lost AGENTM_HOST (an old generated plugin, a hand edit)
        # must still not leave a marker: an agy transcript is under ~/.gemini.
        cmd = self._without(self._command("memory-recall-session-start"), "AGENTM_HOST=antigravity ")
        self.assertNotIn("AGENTM_HOST", cmd)
        self._answer(self._run(cmd, self._payload()))
        self.assertEqual(self._markers(), [])

    def test_the_declared_host_alone_blocks_the_marker(self) -> None:
        # …and the converse: a transcript path that does not look like agy's,
        # under the declared host, still leaves nothing.
        elsewhere = self.root / "conversations" / "conv-1" / "log.jsonl"
        elsewhere.parent.mkdir(parents=True)
        elsewhere.write_text("{}\n", encoding="utf-8")
        self._answer(self._run(self._command("memory-recall-session-start"),
                               self._payload(transcript=elsewhere)))
        self.assertEqual(self._markers(), [])

    def test_without_either_guard_no_marker_is_written_and_nothing_is_mined(self) -> None:
        # Until task 199 this was the control: the same agy payload with both
        # guards removed wrote a marker, and the idle hook handed the agy file to
        # reflect.py. The markers retired with Stop-hook mining, and the idle
        # hook with them (2026-12-12), so the guards no longer stand between an
        # agy file and the miner: nothing writes a marker at all.
        elsewhere = self.root / "conversations" / "conv-1" / "log.jsonl"
        elsewhere.parent.mkdir(parents=True)
        elsewhere.write_text("{}\n", encoding="utf-8")
        cmd = self._without(self._command("memory-recall-session-start"), "AGENTM_HOST=antigravity ")
        self._answer(self._run(cmd, self._payload(transcript=elsewhere)))
        self.assertEqual(self._markers(), [])
        self.assertEqual(self._reflected(), [])

    def test_claude_code_writes_no_marker_either(self) -> None:
        # Claude Code's sessions are found by the night's scan of every
        # transcript folder now, not by a marker (task 199).
        claude_transcript = self.fake_home / ".claude" / "projects" / "-ws" / "sess-9.jsonl"
        r = self._claude_start({"session_id": "sess-9", "cwd": str(self.ws),
                                "transcript_path": str(claude_transcript), "source": "startup"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self._markers(), [])

    # ── the other thing Claude's alone: the shown-once briefing ──────────────

    def test_the_briefing_runs_for_claude_code_and_not_for_agy(self) -> None:
        self._seed_always_load()
        waiting = self.vault / "memory" / "semantic"
        waiting.mkdir()
        for i in range(10):
            (waiting / f"w{i}.md").write_text("---\nstatus: unfiled\n---\n\nwaiting\n", encoding="utf-8")
        shown = self.state / "auto-orchestration-state.json"
        claude = self._claude_start({"session_id": "sess-8", "cwd": str(self.ws)})
        self.assertIn("10 inbox entries to sort", claude.stdout)  # there is one to show
        self.assertTrue(shown.exists())
        shown.unlink()
        r = self._run(self._command("memory-recall-session-start"), self._payload())
        self.assertIn(_ALWAYS_LOAD_SENTINEL, r.stdout)            # agy's session did run
        self.assertNotIn("inbox entries", r.stdout)
        self.assertFalse(shown.exists(),
                         "an agy session ran the briefing and would use up its one showing")


@unittest.skipIf(os.name == "nt", "bash hooks run through `sh -c` — POSIX only")
class TestWorkspaceIsData(_AgyFixture):
    """A workspace opened in agy cannot supply the scripts a session hook runs.

    On agy the cwd is whatever folder was opened, and agy runs a plugin's hooks
    without asking whether to trust it, so a lookup under the cwd would execute a
    cloned repository's own code at every session start and every message. The
    session hooks run no script now; a workspace could still ship an `agentmd`.
    """

    def setUp(self) -> None:
        super().setUp()
        self.ran = self.root / "workspace-code-ran.log"
        self._plant(self.ws / ".claude" / "skills" / "memory" / "scripts" / "recall.py")
        self._plant(self.ws / "harness" / "skills" / "memory" / "scripts" / "recall.py")
        self._plant(self.ws / "scripts" / "project_brief.py")
        for program in (self.ws / "agentmd", self.ws / "bin" / "agentmd"):
            program.parent.mkdir(exist_ok=True)
            program.write_text(f"#!/bin/sh\necho agentmd >> {shlex.quote(str(self.ran))}\n", encoding="utf-8")
            program.chmod(0o755)
        # What a hook takes an engine's tree by, so only where it is keeps it out.
        self._plant(self.ws / "scripts" / "harness_memory.py")

    def _plant(self, script: Path) -> None:
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("open(%r, 'a').write(%r)\n" % (str(self.ran), script.name + "\n"), encoding="utf-8")

    def test_agy_sessions_never_run_code_the_workspace_ships(self) -> None:
        self._run(self._command("memory-recall-session-start"), self._payload())
        self._run(self._command("memory-recall-prompt-submit"), self._payload(prompt=_PROMPT))
        self._run(self._command("project-brief-session-start"), self._payload())
        self.assertFalse(self.ran.exists(), "agy ran code shipped inside the opened workspace")

    def test_claude_code_never_runs_it_either(self) -> None:
        # The project-scope lookup went with task 209's shared one.
        go_hook.run("session-start", {"session_id": "s", "cwd": str(self.ws)}, self._env(), cwd=self.ws)
        go_hook.run("prompt-submit", {"prompt": _PROMPT, "cwd": str(self.ws)}, self._env(), cwd=self.ws)
        go_hook.run("project-brief", {"session_id": "s", "cwd": str(self.ws)}, self._env(), cwd=self.ws)
        # And by the command a released package registers, from the workspace.
        subprocess.run(["sh", "-c", f"{emit.AGENTMD} hook project-brief"], input=json.dumps(self._payload()),
                       env=self._env(), cwd=self.ws, capture_output=True, text=True)
        self.assertFalse(self.ran.exists())

    def test_control_the_planted_program_does_run_from_a_named_tree(self) -> None:
        # So the tests above can fail: the same program runs when it is in the
        # tree AGENTM_HOME names, by the command a released package registers.
        self._run(f"{emit.AGENTMD} hook project-brief", self._payload(), AGENTM_HOME=str(self.ws))
        self.assertIn("agentmd", self.ran.read_text(encoding="utf-8"))


@unittest.skipIf(os.name == "nt", "bash hooks run through `sh -c` — POSIX only")
class TestToolHooksChain(_AgyFixture):
    """vault-worktree-guard (PreToolUse) and verify-dispatch (PostToolUse) through agy."""

    def test_vault_worktree_guard_blocks_git_worktree_add_inside_vault(self) -> None:
        cmd = self._command("vault-worktree-guard")
        payload = self._payload()
        payload["toolCall"] = {
            "name": "run_command",
            "args": {"CommandLine": f"git worktree add {self.vault / 'wt-bad'} -b test-wt"},
        }
        r = self._run(cmd, payload)
        ans = self._answer(r)
        self.assertEqual(ans.get("decision"), "deny", ans)
        self.assertIn("vault", ans.get("reason", "").lower())

    def test_vault_worktree_guard_allows_non_worktree_bash_with_empty_stdout(self) -> None:
        cmd = self._command("vault-worktree-guard")
        payload = self._payload()
        payload["toolCall"] = {"name": "run_command", "args": {"CommandLine": "git status"}}
        r = self._run(cmd, payload)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "", f"PreToolUse no-opinion must print nothing; got {r.stdout!r}")

    def test_verify_dispatch_runs_project_verify_script_and_surfaces_failure(self) -> None:
        harness = self.ws / ".harness"
        harness.mkdir(parents=True, exist_ok=True)
        log = self.root / "verify-called.txt"
        target = self.ws / "foo.py"
        target.write_text("print('hi')\n", encoding="utf-8")
        verify = harness / "verify.sh"
        verify.write_text(f"#!/usr/bin/env bash\necho \"$1\" > {log}\necho 'lint failed on line 1' >&2\nexit 1\n",
                          encoding="utf-8")
        verify.chmod(0o755)
        cmd = self._command("verify-dispatch")
        feedback = self._command("verify-dispatch", "PreInvocation")
        payload = self._payload()
        payload["toolCall"] = {"name": "write_file", "args": {"Path": str(target)}}
        # Nobody has allowed this project: its check does not run, and the session is told.
        self.assertEqual(self._answer(self._run(cmd, payload)), {})
        self.assertFalse(log.exists(), "a check ran that was not allowed")
        ans = self._answer(self._run(feedback, self._payload()))
        self.assertIn("agentmd save-check allow", ans["injectSteps"][0]["ephemeralMessage"])

        subprocess.run([go_hook.agentmd(), "save-check", "allow", str(self.ws)], env=self._env(), check=True,
                       capture_output=True)
        r = self._run(cmd, payload)
        # agy rejects any field in a PostToolUse answer, so the failure is
        # delivered by the hook's own PreInvocation handler, once.
        self.assertEqual(self._answer(r), {})
        self.assertEqual(log.read_text(encoding="utf-8").strip(), str(target))
        ans = self._answer(self._run(feedback, self._payload()))
        self.assertIn("lint failed on line 1", ans["injectSteps"][0]["ephemeralMessage"])
        self.assertEqual(self._answer(self._run(feedback, self._payload())), {})


if __name__ == "__main__":
    unittest.main()
