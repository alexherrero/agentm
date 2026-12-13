#!/usr/bin/env python3
"""The one agentm lookup (harness/hooks/lib/locate-agentm.{sh,ps1}, locate_agentm.py).

The three implementations are run against one table of cases, each in a scratch
HOME, so they cannot come to disagree; then the hooks, the vault's verify
script and the runner are held to using it rather than a lookup of their own.

Run: python3 scripts/test_locate_agentm.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
_HOOKS = _REPO / "harness" / "hooks"
_LIB = _HOOKS / "lib"
_BASH = shutil.which("bash")
_PWSH = shutil.which("pwsh")

sys.path.insert(0, str(_LIB))
import locate_agentm  # noqa: E402

_RUNNERS = {"py": [sys.executable, str(_LIB / "locate_agentm.py")]}
if _BASH and os.name != "nt":
    _RUNNERS["sh"] = [_BASH, str(_LIB / "locate-agentm.sh")]
if _PWSH:
    _RUNNERS["ps1"] = [_PWSH, "-NoProfile", "-File", str(_LIB / "locate-agentm.ps1")]


def _tree(root: Path) -> Path:
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "harness_memory.py").write_text("", encoding="utf-8")
    return root


class _Scratch(unittest.TestCase):
    PREFIX = "agentm locate "  # a space, on purpose

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix=self.PREFIX)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.home.mkdir()
        self.share = self.home / ".local" / "share" / "agentm"

    def env(self, **extra: str) -> dict:
        env = {k: v for k, v in os.environ.items()
               if k not in ("AGENTM_HOME", "AGENTM_INSTALL_PREFIX", "AGENTM_ROOT")}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONDONTWRITEBYTECODE="1")
        env.update(extra)
        return env

    def config(self, data: dict, prefix: Path | None = None) -> None:
        d = prefix or self.home / ".claude"
        d.mkdir(parents=True, exist_ok=True)
        (d / ".agentm-config.json").write_text(json.dumps(data), encoding="utf-8")

    def current(self) -> Path:
        """An installed release, reached through `current`."""
        rel = _tree(self.share / "releases" / "9.9.9")
        link = self.share / "current"
        try:
            link.symlink_to(rel, target_is_directory=True)
        except OSError as e:  # Windows without developer mode
            self.skipTest(f"symlinks unavailable: {e}")
        return link


class TestLookup(_Scratch):
    def check(self, want_rc: int, want: Path | None = None, **env: str) -> None:
        for name, argv in _RUNNERS.items():
            with self.subTest(impl=name):
                r = subprocess.run(argv, env=self.env(**env), capture_output=True, text=True, timeout=60)
                self.assertEqual(r.returncode, want_rc, r.stderr)
                self.assertEqual(r.stdout.strip(), str(want) if want else "")
                if want_rc == 1:
                    self.assertEqual(r.stderr.strip(), "")
                if want_rc == 2:
                    self.assertIn("AGENTM_HOME", r.stderr)

    def test_agentm_home_wins_over_everything(self) -> None:
        dev = _tree(self.home / "dev")
        self.current()
        self.config({"source_clones": {"agentm": str(_tree(self.home / "clone"))}})
        self.check(0, dev, AGENTM_HOME=str(dev))

    def test_trailing_slash_is_dropped(self) -> None:
        dev = _tree(self.home / "dev")
        self.check(0, dev, AGENTM_HOME=f"{dev}/")

    def test_missing_agentm_home_is_an_error_not_a_fall_through(self) -> None:
        self.current()
        self.config({"source_clones": {"agentm": str(_tree(self.home / "clone"))}})
        self.check(2, AGENTM_HOME=str(self.home / "gone"))

    def test_agentm_home_that_is_not_an_agentm_tree_is_an_error(self) -> None:
        (self.home / "empty").mkdir()
        self.current()
        self.check(2, AGENTM_HOME=str(self.home / "empty"))

    def test_empty_agentm_home_counts_as_unset(self) -> None:
        self.check(0, self.current(), AGENTM_HOME="")

    def test_current_wins_over_the_recorded_clone_and_is_not_resolved(self) -> None:
        link = self.current()
        self.config({"source_clones": {"agentm": str(_tree(self.home / "clone"))}})
        self.check(0, link)

    # Task 211: a clone the old installer recorded is never used.
    def test_dangling_current_does_not_fall_to_a_recorded_clone(self) -> None:
        link = self.current()
        shutil.rmtree(self.share / "releases")
        self.assertFalse(link.exists())
        clone = _tree(self.home / "clone")
        self.config({"source_clones": {"agentm": str(clone)}})
        self.check(1)

    def test_a_recorded_clone_is_not_used_under_any_prefix(self) -> None:
        clone = _tree(self.home / "clone")
        prefix = self.home / "prefix"
        self.config({"source_clones": {"agentm": str(clone)}}, prefix)
        self.check(1, AGENTM_INSTALL_PREFIX=str(prefix))

    def test_a_recorded_installer_source_is_not_used(self) -> None:
        src = _tree(self.home / "src")
        self.config({"source_clones": {}, "installer_source": str(src / "install.sh")})
        self.check(1)

    def test_recorded_clone_that_is_gone_is_not_found(self) -> None:
        self.config({"source_clones": {"agentm": str(self.home / "gone")}})
        self.check(1)

    def test_nothing_installed_is_silent(self) -> None:
        self.check(1)

    def test_malformed_config_is_not_found(self) -> None:
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / ".agentm-config.json").write_text("{not json", encoding="utf-8")
        self.check(1)

    def test_a_default_clone_path_is_not_guessed(self) -> None:
        _tree(self.home / "Antigravity" / "agentm")
        self.check(1)

    def test_the_module_raises_for_a_bad_agentm_home(self) -> None:
        with self.assertRaises(locate_agentm.AgentmHomeError):
            locate_agentm.locate({"HOME": str(self.home), "AGENTM_HOME": str(self.home / "gone")})


# Hooks that look for nothing of agentm's beyond their own directory. The idle
# hook joined when the idle chain retired (GH #840): it only clears old markers.
_NO_LOOKUP = {"verify-dispatch", "memory-reflect-idle"}


class TestEveryHookUsesIt(unittest.TestCase):
    def test_no_hook_carries_a_lookup_of_its_own(self) -> None:
        own = re.compile(r"source_clones|installer_source|Antigravity/|\.claude/skills/memory|skills/memory/scripts/\$")
        for p in sorted(_HOOKS.rglob("*")):
            if p.parent == _LIB or p.suffix not in (".sh", ".ps1", ".py"):
                continue
            with self.subTest(hook=p.relative_to(_HOOKS)):
                self.assertNotRegex(p.read_text(encoding="utf-8"), own)

    def test_every_hook_that_needs_agentm_calls_the_shared_lookup(self) -> None:
        for d in sorted(p for p in _HOOKS.iterdir() if p.is_dir() and p != _LIB):
            if d.name in _NO_LOOKUP:
                continue
            if d.name == "vault-worktree-guard":  # both shells run the one Python file
                text = (d / "vault_worktree_guard.py").read_text(encoding="utf-8")
                self.assertIn("locate_agentm.locate()", text)
                continue
            for suffix in (".sh", ".ps1"):
                with self.subTest(hook=d.name, suffix=suffix):
                    text = (d / f"{d.name}{suffix}").read_text(encoding="utf-8")
                    self.assertIn(f"locate-agentm{suffix}", text)

    def test_the_lookup_travels_with_the_hooks(self) -> None:
        """Every hook finds it at ../lib, in the repo and in an install."""
        for name in ("locate-agentm.sh", "locate-agentm.ps1", "locate_agentm.py"):
            self.assertTrue((_LIB / name).is_file())

    def test_the_skills_use_the_rule_and_name_no_clone(self) -> None:
        for p in ("harness/skills/memory/SKILL.md", "harness/skills/console/SKILL.md",
                  "adapters/claude-code/skills/doctor/SKILL.md"):
            text = (_REPO / p).read_text(encoding="utf-8")
            with self.subTest(skill=p):
                self.assertIn('AGENTM="${AGENTM_HOME:-$HOME/.local/share/agentm/current}"', text)
                self.assertNotIn("Antigravity/agentm", text)
                self.assertNotRegex(text, r"python3 (?:harness/)?(?:skills|scripts)/")


def _payload(event: str, cwd: Path) -> str:
    return json.dumps({"hook_event_name": event, "session_id": "s", "cwd": str(cwd),
                       "prompt": "hello there", "transcript_path": str(cwd / "t.jsonl"),
                       "tool_name": "Bash" if event == "PreToolUse" else "Write",
                       "tool_input": {"file_path": str(cwd / ".claude/projects/x/memory/n.md"),
                                      "command": "git worktree add x"}})


@unittest.skipIf(_BASH is None or os.name == "nt", "bash hooks")
class TestHooksRun(_Scratch):
    """Each hook, run against this working copy (named in AGENTM_HOME) in a scratch HOME."""

    # compaction-marker splits its event's cwd at a space.
    PREFIX = "agentm-locate-"

    def hooks(self) -> list[Path]:
        return sorted(p for p in _HOOKS.iterdir() if p.is_dir() and p != _LIB)

    def run_hook(self, d: Path, **env: str) -> subprocess.CompletedProcess:
        cwd = self.home / "work"
        cwd.mkdir(exist_ok=True)
        (cwd / "t.jsonl").write_text("", encoding="utf-8")
        event = next(iter(json.loads((d / "settings-fragment-bash.json").read_text())["hooks"]))
        return subprocess.run([_BASH, str(d / f"{d.name}.sh")], input=_payload(event, cwd), cwd=cwd,
                              env=self.env(AGENTM_STATE_DIR=str(self.home / "state"),
                                           XDG_CACHE_HOME=str(self.home / "cache"), **env),
                              capture_output=True, text=True, timeout=120)

    def test_a_working_copy_named_in_agentm_home_runs_every_hook(self) -> None:
        for d in self.hooks():
            with self.subTest(hook=d.name):
                r = self.run_hook(d, AGENTM_HOME=str(_REPO))
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_no_agentm_is_a_quiet_skip(self) -> None:
        for d in self.hooks():
            with self.subTest(hook=d.name):
                r = self.run_hook(d)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_bad_agentm_home_is_shown_and_never_blocks(self) -> None:
        self.current()
        for d in self.hooks():
            if d.name in _NO_LOOKUP:
                continue
            with self.subTest(hook=d.name):
                r = self.run_hook(d, AGENTM_HOME=str(self.home / "gone"))
                # Exit 2 would block the session; the guard stays open at 0.
                self.assertEqual(r.returncode, 0 if d.name == "vault-worktree-guard" else 1)
                self.assertIn("AGENTM_HOME", r.stderr)
                self.assertEqual(r.stdout, "")

    def test_the_guard_without_its_lib_stays_open(self) -> None:
        alone = self.home / "hooks" / "vault-worktree-guard"
        shutil.copytree(_HOOKS / "vault-worktree-guard", alone)
        r = subprocess.run([sys.executable, str(alone / "vault_worktree_guard.py")],
                           input=_payload("PreToolUse", self.home), env=self.env(), cwd=self.home,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_a_workspace_copy_of_the_engine_is_never_run(self) -> None:
        bait = self.home / "work" / ".claude" / "skills" / "memory" / "scripts"
        bait.mkdir(parents=True)
        for name in ("recall.py", "episodic_trace.py", "orchestration_phase.py", "lesson_compile.py"):
            (bait / name).write_text("import pathlib; pathlib.Path('ran').write_text('x')\n", encoding="utf-8")
        for d in self.hooks():
            self.run_hook(d, AGENTM_HOME=str(_REPO))
        self.assertFalse((self.home / "work" / "ran").exists())


@unittest.skipIf(_BASH is None or os.name == "nt", "bash")
class TestVaultVerify(_Scratch):
    def run_it(self, **env: str) -> subprocess.CompletedProcess:
        note = self.home / "note.md"
        note.write_text("x\n", encoding="utf-8")
        return subprocess.run([_BASH, str(_REPO / "templates" / "vault-verify.sh"), str(note)],
                              env=self.env(**env), capture_output=True, text=True, timeout=60)

    def fake(self, root: Path, marker: str) -> Path:
        _tree(root)
        (root / "harness" / "hooks").mkdir(parents=True)
        shutil.copytree(_LIB, root / "harness" / "hooks" / "lib")
        (root / "scripts" / "vault_note_check.py").write_text(f"print({marker!r})\n", encoding="utf-8")
        return root

    def test_runs_the_release_and_the_home_never_a_recorded_clone(self) -> None:
        self.assertEqual((self.run_it().returncode, self.run_it().stdout), (0, ""))
        clone = self.fake(self.home / "clone", "clone")
        self.config({"source_clones": {"agentm": str(clone)}})
        (self.home / ".claude" / "hooks").mkdir()
        (self.home / ".claude" / "hooks" / "lib").symlink_to(_LIB, target_is_directory=True)
        self.assertEqual((self.run_it().returncode, self.run_it().stdout), (0, ""))
        self.fake(self.share / "releases" / "1", "release")
        (self.share / "current").symlink_to(self.share / "releases" / "1", target_is_directory=True)
        self.assertEqual(self.run_it().stdout.strip(), "release")
        dev = self.fake(self.home / "dev", "dev")
        self.assertEqual(self.run_it(AGENTM_HOME=str(dev)).stdout.strip(), "dev")

    def test_bad_agentm_home_is_an_error(self) -> None:
        self.fake(self.share / "releases" / "1", "release")
        (self.share / "current").symlink_to(self.share / "releases" / "1", target_is_directory=True)
        r = self.run_it(AGENTM_HOME=str(self.home / "gone"))
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("AGENTM_HOME", r.stderr)


@unittest.skipIf(_BASH is None or os.name == "nt", "bash")
class TestRunner(_Scratch):
    def tree(self, name: str) -> Path:
        root = _tree(self.home / name)
        shutil.copy2(_REPO / "scripts" / "agentm-runner.sh", root / "scripts" / "agentm-runner.sh")
        (root / "harness" / "hooks").mkdir(parents=True)
        shutil.copytree(_LIB, root / "harness" / "hooks" / "lib")
        (root / "scripts" / "runner").mkdir()
        (root / "scripts" / "runner" / "__init__.py").write_text("", encoding="utf-8")
        (root / "scripts" / "runner" / "cli.py").write_text(
            "import os\nprint(os.environ['AGENTM_ROOT'], os.environ.get('AGENTM_HOME', '-'), sep='|')\n", encoding="utf-8")
        return root

    def run_it(self, script: Path, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run([_BASH, str(script), "run"],
                              env=self.env(MEMORY_ROOT=str(self.home / "m"),
                                           AGENTM_STATE_DIR=str(self.home / "state"), **env),
                              capture_output=True, text=True, timeout=30)

    def test_own_tree_resolved_past_current(self) -> None:
        a = self.tree("a")
        self.share.mkdir(parents=True)
        (self.share / "current").symlink_to(a, target_is_directory=True)
        r = self.run_it(self.share / "current" / "scripts" / "agentm-runner.sh")
        self.assertEqual(r.stdout.strip().split('|'), [os.path.realpath(a), "-"], r.stderr)

    def test_agentm_home_runs_that_tree_once_and_is_kept(self) -> None:
        a, b = self.tree("a"), self.tree("b")
        for script in (a / "scripts" / "agentm-runner.sh", b / "scripts" / "agentm-runner.sh"):
            r = self.run_it(script, AGENTM_HOME=str(b))
            self.assertEqual(r.stdout.strip().split('|'), [os.path.realpath(b), str(b)], r.stderr)

    def test_bad_agentm_home_runs_nothing(self) -> None:
        r = self.run_it(self.tree("a") / "scripts" / "agentm-runner.sh", AGENTM_HOME=str(self.home / "gone"))
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("AGENTM_HOME", r.stderr)


if __name__ == "__main__":
    unittest.main()
