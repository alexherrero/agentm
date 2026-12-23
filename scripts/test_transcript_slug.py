#!/usr/bin/env python3
"""Tests for the transcript-path slug the Stop hook computes as a FALLBACK.

The hook no longer computes this path on the normal route. Claude Code sends
`transcript_path` on every hook event, the hook reads it, and its docs say to
use it rather than constructing one from `session_id` — the session-id →
filename correspondence is not guaranteed. The formula below survives as the
fallback for hosts too old to send the field, which is why these tests survive
with it. `scripts/test_memory_reflect_stop_hook.py` and
`scripts/test_memory_recall_hook.py` cover the payload branch and pin the
precedence between the two; `verify-hook-resolution.sh` exercises both ends to
end. `memory-recall-session-start` computed the same path for the session
marker it wrote; the markers retired with task 199, so it computes none.

Why this file exists: the slug formula was wrong in production for 57 days and
CI stayed green the whole time, because `verify-hook-resolution.sh` computed the
expected path with the *same* wrong formula the hooks used. The seeded transcript
landed exactly where the buggy lookup searched, so the gate proved only that the
two sides agreed with each other — never that either agreed with Claude Code.

The bug: an absolute path already begins with '/', so `tr '/' '-'` supplies the
leading '-' on its own. Both hooks prefixed another one, so a cwd of '/a/b' came
out as '--a-b' — a directory Claude Code never creates. Every lookup missed,
`memory-reflect-stop` logged "transcript not found (skipping)" every session,
every marker written by `memory-recall-session-start` was unresolvable, and the
orphan sweeper skipped all of them permanently (200 had accumulated).

So these tests deliberately do NOT re-derive the formula. They pin it against
hand-written literals and assert the hook and the gate agree — the two failure
modes a mirror cannot catch. A fallback nothing exercises is a fallback that rots, and a
host old enough to need it is exactly the one least able to report that it
broke, so the pinning stays as strict as when this was the only route.

Run: python3 scripts/test_transcript_slug.py
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

import go_hook  # noqa: E402

_GATE = _HERE / "verify-hook-resolution.sh"

# Known-good pairs: (absolute cwd, the slug Claude Code actually uses).
#
# Written out by hand rather than computed, which is the whole point — a literal
# cannot mirror the formula it is checking. The convention itself was confirmed
# empirically against real directory names under `~/.claude/projects/` (a plain
# repo path, a home directory, and a worktree path); the fixtures below are
# synthetic stand-ins for those shapes, since the PII guardrail rightly keeps
# personal paths out of tracked files.
#
# The third case is the one that matters most: a dot converts too, which is what
# makes `.claude/worktrees/...` sessions resolve at all.
_KNOWN_GOOD = [
    ("/home", "-home"),
    ("/home/u/projects/demo", "-home-u-projects-demo"),
    (
        "/home/u/projects/demo/.claude/worktrees/wt-abc123",
        "-home-u-projects-demo--claude-worktrees-wt-abc123",
    ),
    # A space and an underscore. The shell hook turned only `/` and `.`, so such
    # a session was never found by this route; the operator's machine has some
    # 1,600 folders of this shape.
    ("/home/u/Application Support/my_demo", "-home-u-Application-Support-my-demo"),
]
# Windows, where the gate does not run.
_WINDOWS_KNOWN_GOOD = [(r"C:\Users\u\my.demo", "C--Users-u-my-demo")]

_SLUG_LINE = re.compile(r'^\s*CWD_SLUG=(".*")\s*$', re.MULTILINE)


def _extract_slug_expr(script: Path) -> str:
    """Pull the verbatim `CWD_SLUG=...` right-hand side out of a shell script.

    Reading the real line (rather than reimplementing it here) is the point: a
    reimplementation would be one more mirror to drift.
    """
    text = script.read_text(encoding="utf-8")
    matches = _SLUG_LINE.findall(text)
    if len(matches) != 1:
        raise AssertionError(
            f"{script.name}: expected exactly one CWD_SLUG= assignment, found {len(matches)}"
        )
    return matches[0]


def _run_slug(script: Path, cwd_value: str, var: str) -> str:
    """Evaluate that script's own slug expression for `cwd_value`."""
    expr = _extract_slug_expr(script)
    # Bind whichever variable name the script's expression reads, run the
    # assignment verbatim as it appears on disk, then echo the result.
    script_body = f'{var}="{cwd_value}"\nCWD_SLUG={expr}\nprintf "%s" "$CWD_SLUG"\n'
    out = subprocess.run(
        ["bash", "-c", script_body], capture_output=True, text=True, timeout=30
    )
    if out.returncode != 0:
        # Include the exit code: the stderr is often empty (a missing `bash` or
        # `tr` exits non-zero silently), and "failed: " with nothing after it
        # tells the next reader nothing.
        raise AssertionError(
            f"{script.name}: slug expression exited {out.returncode} "
            f"for cwd={cwd_value!r}; stderr={out.stderr.strip()!r}"
        )
    return out.stdout


def _hook_slug(cwd: str) -> str:
    """The folder the Stop hook looks in for a session of `cwd`, by what it says
    when the transcript is not there."""
    with tempfile.TemporaryDirectory() as home:
        env = {k: v for k, v in os.environ.items() if k not in ("AGENTM_INSTALL_PREFIX", "MEMORY_ROOT", "MEMORY_VAULT_PATH")}
        env.update(HOME=home, USERPROFILE=home, AGENTM_HOME=str(_HERE.parent))
        r = go_hook.run("reflect-stop", {"session_id": "s", "cwd": cwd}, env, cwd=home)
    m = re.search(r"transcript not found: (.*) \(skipping\)", r.stderr)
    if r.returncode != 0 or not m:
        raise AssertionError(f"exit {r.returncode}: {r.stderr!r}")
    path = Path(m.group(1))
    if path.parent.parent != Path(home) / ".claude" / "projects":
        raise AssertionError(f"looked in {path}")
    return path.parent.name


class TestTranscriptSlug(unittest.TestCase):
    def test_stop_hook_matches_known_good_slugs(self) -> None:
        """The regression test: the old '-' + tr '/'→'-' turns '/a/b' into '--a-b',
        which fails here rather than silently missing every lookup."""
        for cwd, expected in _KNOWN_GOOD + _WINDOWS_KNOWN_GOOD:
            with self.subTest(cwd=cwd):
                self.assertEqual(_hook_slug(cwd), expected)

    @unittest.skipIf(os.name == "nt", "the gate's expression is bash — POSIX only")
    def test_gate_agrees_with_the_hooks(self) -> None:
        """`verify-hook-resolution.sh` seeds a transcript at the path it expects.
        If it drifts from the hooks again, that gate goes green on broken
        behavior — exactly how this bug survived 57 days."""
        for cwd, expected in _KNOWN_GOOD:
            with self.subTest(cwd=cwd):
                self.assertEqual(_run_slug(_GATE, cwd, "PROJ"), expected)

    def test_slug_is_only_reached_as_a_fallback(self) -> None:
        """A payload that names its transcript is taken at its word: with that
        file gone, the hook says so and never looks in the computed folder."""
        with tempfile.TemporaryDirectory() as home:
            vault = Path(home) / "vault"
            env = {k: v for k, v in os.environ.items() if k != "MEMORY_VAULT_PATH"}
            env.update(HOME=home, USERPROFILE=home, AGENTM_HOME=str(_HERE.parent), MEMORY_ROOT=str(vault))
            there = Path(home) / ".claude" / "projects" / "-home-u" / "s.jsonl"
            there.parent.mkdir(parents=True)
            there.write_text(json.dumps({"type": "user", "timestamp": "2026-06-15T12:00:00Z", "message": {
                "role": "user", "content": "Always run the battery before a release tag."}}) + "\n", encoding="utf-8")
            named = str(Path(home) / "gone.jsonl")
            r = go_hook.run("reflect-stop", {"session_id": "s", "cwd": "/home/u", "transcript_path": named}, env, cwd=home)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(r.stderr, f"[memory-reflect-stop] transcript not found: {named} (skipping)\n")
            self.assertEqual(list(vault.rglob("*.md")), [])

    def test_no_slug_starts_with_a_double_hyphen(self) -> None:
        """The specific shape of the old bug, named so a regression reads clearly
        rather than as an opaque string mismatch."""
        for cwd, _ in _KNOWN_GOOD:
            with self.subTest(cwd=cwd):
                slug = _hook_slug(cwd)
                self.assertFalse(
                    slug.startswith("--"),
                    f"slug for {cwd} starts with '--' ({slug!r}); an absolute path's "
                    "leading '/' already becomes the single leading '-'",
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
