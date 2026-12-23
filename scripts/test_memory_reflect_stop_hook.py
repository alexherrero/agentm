#!/usr/bin/env python3
"""`agentmd hook reflect-stop`, run as Claude Code runs it at the end of a turn.

A synthetic Stop event on stdin, proving the hook ACTUALLY FIRES (the V4 #39
class of bug): with a transcript and a vault it writes the session's episodic
trace, on every Stop; it mines nothing, files no card and touches no `.harness`
marker (task 199 moved mining to the night's lesson compile); it skips, exit 0,
on every absent-input path; and it NEVER blocks session end. What the trace says
is test_trace_parity.py's.

Hermetic: a fake `HOME` whose `current` link names THIS repo as the installed
release, and which doubles as the `~/.claude/projects/<folder>/<sid>.jsonl`
transcript root the hook falls back to.

Run: python3 scripts/test_memory_reflect_stop_hook.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
sys.path.insert(0, str(_HERE))

import go_hook  # noqa: E402

_TRANSCRIPT = (
    '{"type":"user","message":{"role":"user","content":"Always put the summary at the top of the report."}}\n'
    '{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"Done."}]}}\n'
)


class TestMemoryReflectStopHook(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.vault = self.root / "vault"
        (self.vault / "memory").mkdir(parents=True)
        (self.vault / "_inbox").mkdir(parents=True)
        self.proj = self.root / "proj"
        (self.proj / ".harness").mkdir(parents=True)
        self.fake_home = self.root / "home"
        (self.fake_home / ".claude").mkdir(parents=True)
        (self.fake_home / ".claude" / ".agentm-config.json").write_text(
            json.dumps({"schema_version": 2}), encoding="utf-8")
        # An installed release, reached through `current` (task 211: no clone record).
        (self.fake_home / ".local" / "share" / "agentm").mkdir(parents=True)
        if os.name != "nt":  # a link there needs a right most accounts lack
            (self.fake_home / ".local" / "share" / "agentm" / "current").symlink_to(_REPO, target_is_directory=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _env(self, with_vault: bool = True, **over) -> dict:
        env = {k: v for k, v in os.environ.items()
               if k not in ("AGENTM_INSTALL_PREFIX", "AGENTM_HOME", "MEMORY_ROOT", "MEMORY_VAULT_PATH")}
        env.update(HOME=str(self.fake_home), USERPROFILE=str(self.fake_home))
        if os.name == "nt":
            env["AGENTM_HOME"] = str(_REPO)
        if with_vault:
            env["MEMORY_VAULT_PATH"] = str(self.vault)
        env.update(over)
        return env

    def _transcript_path(self, sid: str, cwd: Path) -> Path:
        # The hook's FALLBACK path, used only when the payload carries no
        # `transcript_path`: $HOME/.claude/projects/<cwd-slug>/<sid>.jsonl,
        # where every character but a letter, a digit and '-' is a '-', and there
        # is NO extra leading '-' (an absolute path's own leading '/' supplies it).
        #
        # This used to read `"-" + str(cwd).replace("/", "-")` under a comment
        # saying "mirror the hook's formula" — and mirroring is precisely why it
        # never caught anything: the hook prefixed a second '-', this helper
        # prefixed the same second '-', so the fixture landed exactly where the
        # broken lookup searched. Both sides agreed with each other and neither
        # agreed with Claude Code, so reflection was dead for 57 days with this
        # test green. scripts/test_transcript_slug.py now pins the formula against
        # real directory names; this helper states the convention rather than
        # copying whatever the hook happens to do.
        slug = re.sub(r"[^A-Za-z0-9-]", "-", str(cwd))
        return self.fake_home / ".claude" / "projects" / slug / f"{sid}.jsonl"

    def _place_transcript(self, sid: str, cwd: Path) -> Path:
        tp = self._transcript_path(sid, cwd)
        tp.parent.mkdir(parents=True, exist_ok=True)
        tp.write_text(_TRANSCRIPT, encoding="utf-8")
        return tp

    def _run_hook(self, env: dict, sid: str = "s1", cwd: Path | None = None,
                  raw_payload: str | None = None, transcript_path: str | None = None):
        cwd = cwd or self.proj
        if raw_payload is None:
            payload = {"session_id": sid, "cwd": str(cwd)}
            if transcript_path is not None:
                payload["transcript_path"] = transcript_path
            raw_payload = json.dumps(payload)
        return go_hook.run("reflect-stop", raw_payload, env, cwd=cwd)

    def _traces(self) -> list:
        return sorted((self.vault / "memory" / "episodic").glob("*.md"))

    def _cards(self) -> list:
        return [p for p in (self.vault / "memory").rglob("*.md") if "episodic" not in p.parts]

    # ── fires ────────────────────────────────────────────────────────────────

    def test_writes_the_trace_and_mines_nothing(self) -> None:
        # No `transcript_path` on this payload — the computed-fallback branch,
        # which stays live for hosts too old to send the field. The transcript
        # holds an always-directive the retired miner filed as a HIGH card; the
        # hook now writes the trace and nothing else (task 199).
        self._place_transcript("s1", self.proj)
        r = self._run_hook(self._env(), sid="s1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self._traces()), 1, "the Stop writes the session's trace")
        self.assertEqual(self._cards(), [], "the Stop hook files no card")
        self.assertNotIn('"pass"', r.stdout, "reflect.py is not run")
        self.assertEqual(list((self.proj / ".harness").glob("session-id-*")), [], "no marker")

    def test_an_old_marker_changes_nothing(self) -> None:
        # A `.reflected` marker from before task 199 once made this hook skip.
        # Nothing reads one now: the trace is written regardless.
        self._place_transcript("s2", self.proj)
        reflected = self.proj / ".harness" / "session-id-s2.reflected"
        reflected.write_text("session_id: s2\n", encoding="utf-8")
        r = self._run_hook(self._env(), sid="s2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self._traces()), 1)
        self.assertNotIn("already reflected", r.stderr)

    # ── transcript_path from the payload (the normal route) ──────────────────

    def test_payload_transcript_path_is_used_verbatim(self) -> None:
        # The fixture sits outside the fake HOME's projects tree entirely, so a
        # hook that computed the path instead of reading it could not reach this
        # file by any slug. That is the point: an assertion a mirror can't pass.
        elsewhere = self.root / "elsewhere" / "conversation.jsonl"
        elsewhere.parent.mkdir(parents=True)
        elsewhere.write_text(_TRANSCRIPT, encoding="utf-8")
        r = self._run_hook(self._env(), sid="p1", transcript_path=str(elsewhere))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self._traces()), 1)

    def test_payload_transcript_path_wins_over_the_computed_one(self) -> None:
        # Both paths hold a real transcript, and they disagree. The payload's
        # must win — the precedence is the whole change, and a test that only
        # ever supplies one of the two cannot see it.
        self._place_transcript("p2", self.proj)
        elsewhere = self.root / "elsewhere2" / "conversation.jsonl"
        elsewhere.parent.mkdir(parents=True)
        elsewhere.write_text(_TRANSCRIPT.replace("summary at the top", "glossary at the end"), encoding="utf-8")
        r = self._run_hook(self._env(), sid="p2", transcript_path=str(elsewhere))
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self._traces()[0].read_text(encoding="utf-8")
        self.assertIn("glossary at the end", text)
        self.assertNotIn("summary at the top", text)

    def test_absent_payload_transcript_path_skips_without_guessing(self) -> None:
        # A payload path that doesn't exist must NOT silently retry the computed
        # one. Falling back there would be guessing at a path again, which is
        # what reading the payload exists to retire — so the computed transcript
        # is deliberately present here and must still go unread.
        self._place_transcript("p3", self.proj)
        ghost = self.root / "nope" / "gone.jsonl"
        r = self._run_hook(self._env(), sid="p3", transcript_path=str(ghost))
        self.assertEqual(r.returncode, 0)
        self.assertIn(f"transcript not found: {ghost}", r.stderr)
        self.assertEqual(self._traces(), [])

    # ── graceful-skip / non-blocking ─────────────────────────────────────────

    def test_graceful_skip_no_stdin(self) -> None:
        r = self._run_hook(self._env(), raw_payload="")
        self.assertEqual(r.returncode, 0)
        self.assertIn("no stdin payload", r.stderr)

    def test_graceful_skip_no_session_id(self) -> None:
        r = self._run_hook(self._env(), raw_payload=json.dumps({"cwd": str(self.proj)}))
        self.assertEqual(r.returncode, 0)
        self.assertIn("no session_id", r.stderr)

    def test_graceful_skip_transcript_missing(self) -> None:
        # Valid session_id but no transcript on disk → skip, non-blocking.
        r = self._run_hook(self._env(), sid="ghost")
        self.assertEqual(r.returncode, 0)
        self.assertIn("transcript not found", r.stderr)

    def test_a_later_turn_reaches_the_trace_after_the_first_stop(self) -> None:
        # Task 192 step 7b. The Stop hook fires after every turn, and the trace
        # must follow the session: its `## Ideas` is the only record an idea
        # gets. An idea said after a session's first turn once never reached it
        # (5 of 7 in the 2026-09-16..10-16 window).
        tp = self.root / "session-s5.jsonl"

        def turn(text, uuid, said):
            return (json.dumps({"type": "user", "uuid": uuid, "message": {"role": "user", "content": text}}) + "\n"
                    + json.dumps({"type": "assistant", "message": {"role": "assistant",
                                                                    "content": [{"type": "text", "text": said}]}}) + "\n")

        tp.write_text(turn("Look at the release branch.", "u1", "It is clean.")
                      + turn("I want the summary at the top of the report.", "u2", "Done."), encoding="utf-8")
        first = self._run_hook(self._env(), sid="s5", transcript_path=str(tp))
        self.assertEqual(first.returncode, 0, first.stderr)
        traces = list((self.vault / "memory" / "episodic").glob("*.md"))
        self.assertEqual(len(traces), 1, "the first Stop writes the session's trace")
        self.assertNotIn("## Ideas", traces[0].read_text(encoding="utf-8"))

        idea = "We should also automate the PlayOn recordings later, as that's tedious by hand."
        with tp.open("a", encoding="utf-8") as f:
            f.write(turn(idea, "u3", "Noted."))
        second = self._run_hook(self._env(), sid="s5", transcript_path=str(tp))
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(list((self.vault / "memory" / "episodic").glob("*.md")), traces, "still one trace")
        text = traces[0].read_text(encoding="utf-8")
        self.assertIn("## Ideas", text)
        self.assertIn(idea, text)
        self.assertIn('"message": "u3"', text)

    def test_no_vault_graceful_skip(self) -> None:
        # No vault resolves: the trace has nowhere to go, and the hook still
        # exits 0 without blocking session end.
        self._place_transcript("s3", self.proj)
        r = self._run_hook(self._env(with_vault=False), sid="s3")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self._traces(), [])

    def test_graceful_skip_when_resolver_unavailable(self) -> None:
        bare = self.root / "barehome"
        bare.mkdir()
        env = self._env(HOME=str(bare), USERPROFILE=str(bare))
        env.pop("AGENTM_HOME", None)
        said = str(self._place_transcript("s4", self.proj))
        r = self._run_hook(env, sid="s4", transcript_path=said)
        self.assertEqual(r.stderr, "", "the transcript is there: only the engine is not")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "")
        self.assertEqual(self._traces(), [])


if __name__ == "__main__":
    unittest.main()
