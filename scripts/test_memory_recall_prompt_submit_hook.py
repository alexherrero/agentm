#!/usr/bin/env python3
"""The prompt hook end to end: `agentmd hook prompt-submit`, as a host starts it (GH #92).

Twin of test_memory_recall_hook.py. It must actually fire (the V4 #39 class of
bug — a hook that lands but silently no-ops): point at the notes the prompt
matches, leave out the always-load notes session start already sent, stay silent
when there is no vault, and NEVER block the prompt. Not blocking is an exit code:
a non-zero exit is what blocking looks like to the host, so every failure below
asserts exit 0 beside whatever else it checks.

The binary runs on every OS, so this is one suite where a bash and a PowerShell
one were (task 214). Hermetic: a scratch HOME, an engine named by AGENTM_HOME, a
fixture vault named by MEMORY_ROOT and indexed in scratch state. No model is
in reach, so the search is by words. What the hook decides note by note is held in
daemon/internal/recallhook.

Run: python3 scripts/test_memory_recall_prompt_submit_hook.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
sys.path.insert(0, str(_HERE))

import go_hook  # noqa: E402

_HOOK_DIR = _REPO / "harness" / "hooks" / "memory-recall-prompt-submit"
_SENTINEL = "PROMPT_RECALL_SENTINEL_BODY"
# A term that appears in the fixture entry and in the prompt, and nowhere else
# in the vault — so a hit proves the engine matched THIS prompt rather than
# emitting the vault wholesale.
_QUERY_TERM = "quokkaflange"
_PROMPT = f"how does the {_QUERY_TERM} protocol handle widget alignment?"
# Seeded alongside, sharing no tokens with the prompt. A run that surfaces it
# is dumping the vault, not recalling against the query.
_DISTRACTOR_SLUG = "unrelated-entry"


def _budget_ms() -> int:
    """The hook's own time budget, read from the source that enforces it."""
    src = (_REPO / "daemon" / "internal" / "recallhook" / "promptsubmit.go").read_text(encoding="utf-8")
    m = re.search(r"^\s*promptBudgetMS\s*=\s*(\d+)", src, re.MULTILINE)
    assert m, "promptBudgetMS not found in promptsubmit.go"
    return int(m.group(1))


def _host_timeout_s() -> int:
    """The per-run timeout the installed settings give the hook."""
    frag = json.loads((_HOOK_DIR / "settings-fragment-bash.json").read_text(encoding="utf-8"))
    return frag["hooks"]["UserPromptSubmit"][0]["hooks"][0]["timeout"]


class TestMemoryRecallPromptSubmitHook(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.vault = self.root / "vault"
        (self.vault / "memory").mkdir(parents=True)
        self.proj = self.root / "proj"
        (self.proj / ".harness").mkdir(parents=True)
        self.fake_home = self.root / "home"
        self.fake_home.mkdir()  # no config: one here would make this a live install the engine protects

    def tearDown(self) -> None:
        self.tmp.cleanup()

    # ── fixture ──────────────────────────────────────────────────────────────

    def _entry(self, body: str, *, name: str) -> str:
        return (
            f"---\nname: {name}\nkind: convention\n"
            f"description: a fixture entry\n---\n\n{body}\n"
        )

    def _seed_recallable(self, *, always_load: bool = False, index: bool = True) -> None:
        """Seed the entry the prompt matches, plus a distractor that it doesn't.

        `always_load=True` puts the matching entry in the always-load directory
        instead — the SessionStart hook already injected it, so prompt-submit
        must dedup it away.
        """
        rel = Path("memory") / "_always-load" if always_load else Path("memory")
        target = self.vault / rel
        target.mkdir(parents=True, exist_ok=True)
        (target / "matching-entry.md").write_text(
            self._entry(
                f"{_SENTINEL} the {_QUERY_TERM} protocol governs widget alignment.",
                name="matching-entry",
            ),
            encoding="utf-8",
        )
        (self.vault / "memory" / f"{_DISTRACTOR_SLUG}.md").write_text(
            self._entry(
                "Sourdough hydration ratios for a cold winter kitchen.",
                name=_DISTRACTOR_SLUG,
            ),
            encoding="utf-8",
        )
        if index:
            go_hook.reindex(self._env())

    def _env(self, with_vault: bool = True, **over) -> dict:
        env = {**os.environ, "HOME": str(self.fake_home), "USERPROFILE": str(self.fake_home),
               "AGENTM_HOME": str(_REPO), "AGENTM_STATE_DIR": str(self.root / "state"),
               "AGENTM_RECALL_HISTORY": str(self.root / "recall-history.jsonl"), "RECALL_BUDGET_MS": "60000"}
        for k in ("AGENTM_INSTALL_PREFIX", "AGENTM_HOST", "MEMORY_ROOT", "MEMORY_VAULT_PATH"):
            env.pop(k, None)
        if with_vault:
            env["MEMORY_ROOT"] = str(self.vault)
        env.update(over)
        return env

    def _run_hook(self, env: dict, prompt: str | None = _PROMPT, raw_payload: str | None = None):
        if raw_payload is None:
            payload: dict = {"hook_event_name": "UserPromptSubmit", "session_id": "sess-1",
                             "cwd": str(self.proj)}
            if prompt is not None:
                payload["prompt"] = prompt
            raw_payload = json.dumps(payload)
        return go_hook.run("prompt-submit", raw_payload, env, cwd=self.proj)

    # ── fires ────────────────────────────────────────────────────────────────

    def test_fires_recall_injects_the_matching_entry(self) -> None:
        self._seed_recallable()
        r = self._run_hook(self._env())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("`memory/matching-entry.md`", r.stdout)  # recall actually ran
        self.assertIn("MemoryVault — recall hits for your prompt", r.stdout)
        self.assertIn("### matching-entry", r.stdout)    # per-entry header block
        self.assertIn("Loaded 1 relevant entries: matching-entry", r.stderr)

    def test_recall_is_scoped_to_the_prompt(self) -> None:
        # The distractor shares no tokens with the prompt. Surfacing it would
        # mean the hook injects the vault rather than the query's matches.
        self._seed_recallable()
        r = self._run_hook(self._env())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(_DISTRACTOR_SLUG, r.stdout)

    def test_the_prompt_field_is_what_drives_recall(self) -> None:
        # Same vault, a prompt sharing no token with either entry → no
        # injection. Pins that the hook queries with the payload's `prompt`,
        # rather than emitting matches for anything it can find. The prompt
        # avoids the entries' frontmatter vocabulary too (name / kind /
        # description / convention / fixture / entry), which recall reads as
        # searchable content like any other line — and any word of three or
        # more characters counts, stopwords included (minTokenLen in daemon/internal/recallhook).
        self._seed_recallable()
        r = self._run_hook(self._env(), prompt="please summarize yesterday's kubernetes rollout")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(_SENTINEL, r.stdout)
        self.assertIn("Loaded 0 relevant entries", r.stderr)

    def test_always_load_entries_are_deduped_not_reinjected(self) -> None:
        # The SessionStart hook already put always-load entries in context;
        # re-injecting them on every prompt is the waste this dedup prevents.
        self._seed_recallable(always_load=True)
        r = self._run_hook(self._env())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(_SENTINEL, r.stdout)
        self.assertIn("Loaded 0 relevant entries", r.stderr)

    # ── silent + non-blocking (both modes) ───────────────────────────────────

    def test_no_vault_is_silent_but_exits_zero(self) -> None:
        # Repo-local / no-vault mode: nothing to recall, nothing emitted, and
        # the prompt goes through untouched.
        self._seed_recallable()  # present, but unreachable without MEMORY_ROOT
        r = self._run_hook(self._env(with_vault=False))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")

    def test_missing_vault_path_is_silent_but_exits_zero(self) -> None:
        r = self._run_hook(self._env(MEMORY_ROOT=str(self.root / "gone")))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn("vault path not found", r.stderr)

    def test_a_vault_that_is_a_file_never_blocks(self) -> None:
        broken = self.root / "vault-is-a-file"
        broken.write_text("not a vault\n", encoding="utf-8")
        r = self._run_hook(self._env(MEMORY_ROOT=str(broken)))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn("is not a directory", r.stderr)
        self.assertIn("NOTHING WAS SEARCHED", r.stderr)

    def test_graceful_skip_when_no_engine_is_installed(self) -> None:
        # No AGENTM_HOME and a HOME with no release in it: exit 0, silently.
        self._seed_recallable()
        env = self._env()
        del env["AGENTM_HOME"]
        r = self._run_hook(env)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")

    def test_malformed_stdin_is_nonblocking(self) -> None:
        self._seed_recallable()
        r = self._run_hook(self._env(), raw_payload="this is not json{")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn("no prompt on stdin", r.stderr)

    def test_payload_without_a_prompt_field_is_nonblocking(self) -> None:
        self._seed_recallable()
        r = self._run_hook(self._env(), prompt=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn("no prompt on stdin", r.stderr)

    def test_empty_stdin_is_nonblocking(self) -> None:
        r = self._run_hook(self._env(), raw_payload="")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")

    def test_recall_never_writes_the_vault(self) -> None:
        # Its records are the engine's; the vault keeps the files it had.
        self._seed_recallable()
        before = {p: p.read_bytes() for p in self.vault.rglob("*") if p.is_file()}
        r = self._run_hook(self._env())
        self.assertIn("Loaded 1", r.stderr)
        self.assertEqual({p: p.read_bytes() for p in self.vault.rglob("*") if p.is_file()}, before)

    def test_no_index_is_one_line_that_names_the_command(self) -> None:
        self._seed_recallable(index=False)
        r = self._run_hook(self._env())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("agentmd reindex", r.stdout)
        self.assertEqual(r.stdout.count("\n"), 1)

    # ── interactive time budget ──────────────────────────────────────────────

    def test_the_doc_states_the_budget_the_hook_enforces(self) -> None:
        doc = (_HOOK_DIR / "hook.md").read_text(encoding="utf-8")
        m = re.search(r"\*\*Time budget:\*\*\s*(\d+)\s*ms", doc)
        self.assertIsNotNone(m, "hook.md states no time budget")
        self.assertEqual(int(m.group(1)), _budget_ms())

    def test_the_budget_in_the_environment_reaches_the_search(self) -> None:
        self._seed_recallable()
        r = self._run_hook(self._env(RECALL_BUDGET_MS="0"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn("NOTHING WAS SEARCHED", r.stderr)

    def test_the_host_timeout_leaves_room_for_the_budget(self) -> None:
        # The installed timeout is the host's hard kill. A budget at or above it
        # would mean a recall inside its budget could still be killed.
        self.assertGreater(_host_timeout_s() * 1000, _budget_ms())

    def test_completes_well_inside_the_host_timeout(self) -> None:
        # Passing the host's timeout is what costs the operator a prompt, so this
        # runs under the hook's own budget. The fastest of three is the machine's
        # honest cost for the work.
        self._seed_recallable()
        env = self._env()
        del env["RECALL_BUDGET_MS"]
        took = []
        for _ in range(3):
            began = time.monotonic()
            self.assertEqual(self._run_hook(env).returncode, 0)
            took.append(time.monotonic() - began)
        self.assertLess(min(took), _host_timeout_s() / 2)


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
