#!/usr/bin/env python3
"""The release package (scripts/build_release.py).

Run: python3 scripts/test_build_release.py
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

import yaml

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
sys.path.insert(0, str(_HERE))

import build_release as br  # noqa: E402

_VERSION = "1.2.3"

# A packaged file may name these without needing them in the package.
_NOT_NEEDED = {
    # health-pass runs these on a development checkout, and run-fast-tier skips
    # a suite whose script is not in the tree.
    "check-wiki.py": "its subject is the repository's wiki",
    "wiki_config.py": "check-wiki.py's config reader",
    "check-slop.py": "its subject is the repository's wiki",
    "verify-battery-integrity.py": "its subject is the repository's own battery",
    "check-all.sh": "named in messages; a developer runs it",
    "check-kind-taxonomy.sh": "named in a message",
    "check-no-harness-paths.py": "named in a message",
    "check-slop-allowlist.json": "the wiki check's own data",
    "install.sh": "named in messages",
    "install.ps1": "named in messages",
    "SKILL.md": "a file name, in the operator's other skills",
    "README.md": "a file name, in the operator's folders",
    "hook.md": "a file name",
    "settings.json": "a file name, Claude Code's",
    "settings-fragment-pwsh.json": "a file name; the package installs bash hooks",
}


def _module_names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    if isinstance(node, ast.ImportFrom):
        base = node.module or ""
        return [base] + [f"{base}.{a.name}" if base else a.name for a in node.names]
    return []


class _Package(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory(prefix="agentm-release-")
        cls.root = Path(os.path.realpath(cls.tmp.name))
        cls.archive = br.build(_REPO, _VERSION, cls.root / "out", allow_dirty=True)
        with tarfile.open(cls.archive) as tar:
            cls.members = tar.getmembers()
            tar.extractall(cls.root / "unpacked")
        cls.tree = cls.root / "unpacked" / f"agentm-{_VERSION}"
        cls.names = {m.name.split("/", 1)[1] for m in cls.members}

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()


class TestContents(_Package):
    def test_two_builds_have_one_checksum(self) -> None:
        again = br.build(_REPO, _VERSION, self.root / "again", allow_dirty=True)
        self.assertEqual(again.read_bytes(), self.archive.read_bytes())
        self.assertEqual((self.root / "again" / "SHA256SUMS.txt").read_text(),
                         (self.root / "out" / "SHA256SUMS.txt").read_text())

    def test_the_checksum_line_is_the_archives(self) -> None:
        digest = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.assertEqual((self.root / "out" / "SHA256SUMS.txt").read_text(), f"{digest}  agentm-1.2.3.tar.gz\n")

    def test_another_line_is_kept_and_this_one_replaced(self) -> None:
        out = self.root / "sums"
        out.mkdir()
        (out / "SHA256SUMS.txt").write_text(f"{'a' * 64}  other.zip\n{'b' * 64}  agentm-1.2.3.tar.gz\n")
        (out / "agentm-1.2.3.tar.gz").write_bytes(b"x")
        br.add_checksum(out, out / "agentm-1.2.3.tar.gz")
        self.assertEqual((out / "SHA256SUMS.txt").read_text(),
                         f"{hashlib.sha256(b'x').hexdigest()}  agentm-1.2.3.tar.gz\n{'a' * 64}  other.zip\n")

    def test_version_is_the_plain_one_with_its_commit(self) -> None:
        version, commit = (self.tree / "VERSION").read_text().splitlines()
        head = subprocess.run(["git", "-C", str(_REPO), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        self.assertEqual((version, commit.replace("-dirty", "")), (_VERSION, head))

    def test_one_folder_plain_files_no_owner_no_time(self) -> None:
        for m in self.members:
            self.assertTrue(m.isfile(), m.name)
            self.assertTrue(m.name.startswith(f"agentm-{_VERSION}/"))
            self.assertNotIn("..", PurePosixPath(m.name).parts)
            self.assertEqual((m.uid, m.gid, m.uname, m.gname, m.mtime), (0, 0, "", "", 0))
            self.assertIn(m.mode, (0o644, 0o755))

    def test_the_rules_file_is_the_repositorys(self) -> None:
        """Projects that run on agentm import it from the installed release."""
        self.assertIn("AGENTS.md", self.names)
        self.assertEqual((self.tree / "AGENTS.md").read_bytes(), (_REPO / "AGENTS.md").read_bytes())

    def test_no_test_no_config_no_developer_files(self) -> None:
        for n in self.names:
            base = PurePosixPath(n).name
            self.assertFalse(base.startswith("test_") or base == "conftest.py", n)
            self.assertNotIn(".harness", PurePosixPath(n).parts, n)
            self.assertFalse(n.startswith(("daemon/", "wiki/", ".github/", "scripts/migrate/", "scripts/fixtures/")), n)
            self.assertNotIn(base, (".agentm-config.json", "check-all.sh", ".DS_Store"), n)
            self.assertFalse(base.endswith(".pyc"), n)
        gates = {n for n in self.names if PurePosixPath(n).name.startswith("check-")}
        self.assertEqual(gates, {"scripts/check-payload-parity.py",
                                 "scripts/check-retrieval-regression.sh", "scripts/check-tracker-schema.py",
                                 "scripts/check-vault-frontmatter.py"})

    def test_scripts_keep_their_executable_bit(self) -> None:
        modes = {m.name.split("/", 1)[1]: m.mode for m in self.members}
        self.assertEqual(modes["harness/hooks/lib/locate-agentm.sh"], 0o755)
        self.assertEqual(modes["harness/hooks/lib/locate_agentm.py"], 0o644)

    def test_the_claude_marketplace_is_in_it(self) -> None:
        for n in ("claude/.claude-plugin/marketplace.json", "claude/agentm/hooks/hooks.json",
                  "claude/agentm/skills/memory/SKILL.md"):
            self.assertIn(n, self.names)
        self.assertFalse([n for n in self.names if "/agents/" in n or "adapt-evaluator" in n])


class TestNothingIsMissing(_Package):
    """Everything a packaged file imports, runs or reads by name is packaged."""

    def repo_files(self) -> dict[str, set]:
        out: dict[str, set] = {}
        for p in subprocess.run(["git", "-C", str(_REPO), "ls-files", "scripts", "harness", "templates", "adapters"],
                                capture_output=True, text=True, check=True).stdout.splitlines():
            out.setdefault(PurePosixPath(p).name, set()).add(p)
        return out

    def test_every_import_of_ours_is_packaged(self) -> None:
        ours = {PurePosixPath(p).stem for ps in self.repo_files().values() for p in ps if p.endswith(".py")}
        have = {PurePosixPath(n).stem for n in self.names if n.endswith(".py")} | {"runner", "health"}
        for n in sorted(n for n in self.names if n.endswith(".py")):
            tree = ast.parse((self.tree / n).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                for name in _module_names(node):
                    for part in name.split("."):
                        if part in ours and part not in have:
                            self.fail(f"{n}:{node.lineno} imports {part}, which is not packaged")

    def test_every_sibling_file_named_is_packaged(self) -> None:
        files = self.repo_files()
        have = {PurePosixPath(n).name for n in self.names}
        word = re.compile(r"[\w.-]+\.(?:py|sh|json|md)\b")
        missing = []
        for n in sorted(self.names):
            path = self.tree / n
            if n.endswith(".py"):
                tree = ast.parse(path.read_text(encoding="utf-8"))
                docs = {id(b.body[0].value) for b in ast.walk(tree)
                        if isinstance(b, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                        and b.body and isinstance(b.body[0], ast.Expr)}
                named = {w for c in ast.walk(tree) if isinstance(c, ast.Constant) and isinstance(c.value, str)
                         and id(c) not in docs for w in word.findall(c.value)}
            elif n.endswith((".sh", ".yaml")):
                text = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines()
                                 if not line.lstrip().startswith("#"))
                named = set(word.findall(text))
                named |= {f"{m}.py" for m in re.findall(r"(?:from|import) ([a-z_][a-z0-9_]+)", text)}
            else:
                continue
            for w in sorted(named):
                if any(p.startswith(("scripts/", "harness/skills/memory/scripts/", "harness/hooks/")) and "/fixtures/" not in p
                       for p in files.get(w, ())):
                    if w not in have and w not in _NOT_NEEDED and not w.startswith("test_"):
                        missing.append(f"{n} names {w}")
        self.assertEqual(missing, [], "named by a packaged file and not packaged")

    def test_every_job_template_runs_something_packaged(self) -> None:
        for p in sorted((self.tree / "templates" / "jobs").glob("*.yaml")):
            command = yaml.safe_load(p.read_text(encoding="utf-8"))["command"]
            for rel in re.findall(r"(?:python3|bash) ((?:\.\./)?[\w./-]+\.(?:py|sh))", command):
                self.assertTrue((self.tree / "scripts" / rel).is_file(), f"{p.name}: {rel}")
            for mod in re.findall(r"-m ([\w.]+)", command):
                self.assertTrue((self.tree / "scripts" / (mod.replace(".", "/") + ".py")).is_file(), f"{p.name}: {mod}")

    def test_every_file_crickets_calls_is_packaged(self) -> None:
        # The agentm scripts crickets' bridges run by path (agentm_bridge.py,
        # the governs, process-seam, capability and registry lookups).
        for n in ("scripts/harness_memory.py", "scripts/project_brief.py", "scripts/tracker.py",
                  "scripts/repo_registry.py", "scripts/vault_project.py", "scripts/governs_resolver.py",
                  "scripts/process_seam.py", "scripts/capability_resolver.py", "scripts/opinion_resolver.py",
                  "harness/skills/memory/scripts/orchestration_phase.py"):
            self.assertIn(n, self.names)

    def test_every_python_file_imports_without_the_repository(self) -> None:
        """Each in a fresh interpreter, from the unpacked tree, in a scratch HOME."""
        env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTM", "MEMORY", "PYTHON"))}
        home = self.root / "home"
        home.mkdir(exist_ok=True)
        env.update(HOME=str(home), PYTHONDONTWRITEBYTECODE="1", AGENTM_STATE_DIR=str(home / "s"),
                   XDG_CACHE_HOME=str(home / "c"), AGENTM_RUNNER_HOME=str(home / "r"))
        dirs = [str(self.tree / d) for d in ("scripts", "scripts/health", "harness/skills/memory/scripts")]
        script = (
            "import importlib.util, sys\n"
            f"sys.path[:0] = {dirs!r} + [{str(Path(yaml.__file__).parents[1])!r}]\n"
            "sys.path.insert(0, sys.argv[1].rsplit('/', 1)[0])\n"
            "name = sys.argv[2]\n"
            "spec = importlib.util.spec_from_file_location(name, sys.argv[1])\n"
            "mod = importlib.util.module_from_spec(spec); sys.modules[name] = mod\n"
            "spec.loader.exec_module(mod)\n"
            f"bad = [m for m, v in sys.modules.items() if (getattr(v, '__file__', '') or '').startswith({str(_REPO) + os.sep!r})]\n"
            "sys.exit(f'came from the repository: {bad}' if bad else 0)\n")

        def load(n: str) -> str:
            path = PurePosixPath(n)
            # A package's module is imported by the dotted name it runs under.
            name = f"{path.parent.name}.{path.stem}" if path.parent.name == "runner" else path.stem
            r = subprocess.run([sys.executable, "-c", script, str(self.tree / n), name], capture_output=True, text=True,
                               env=env, cwd=home, timeout=120)
            return "" if r.returncode == 0 else f"{n}: {r.stderr.strip().splitlines()[-1]}"

        files = [n for n in sorted(self.names) if n.endswith(".py") and not n.startswith("claude/")]
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual([e for e in pool.map(load, files) if e], [])


class TestAntigravitysParts(_Package):
    """What `agentmd update` hands agy, made with the release (task 214 step 13)."""

    def test_the_plugin_is_there_and_starts_no_python(self) -> None:
        plugin = self.tree / "antigravity" / "agentm"
        there = {n for n in self.names if n.startswith("antigravity/")}
        self.assertLessEqual({"antigravity/GEMINI.md", "antigravity/agentm/hooks.json", "antigravity/agentm/plugin.json",
                              "antigravity/agentm/skills/memory/SKILL.md"}, there)
        self.assertEqual([n for n in there if n.endswith((".py", ".sh"))], [])
        self.assertEqual(json.loads((plugin / "plugin.json").read_text(encoding="utf-8"))["version"], _VERSION)
        lines = [h["command"] for hook in json.loads((plugin / "hooks.json").read_text(encoding="utf-8")).values()
                 for groups in hook.values() if isinstance(groups, list) for g in groups for h in g.get("hooks", [g])]
        self.assertGreaterEqual(len(lines), 5)
        for line in lines:
            self.assertIn("/bin/agentmd", line)
            self.assertNotIn("python", line)

    def test_the_rules_are_what_a_source_install_writes(self) -> None:
        import payload_render
        body = payload_render.render_local((_REPO / "templates" / "agentmemory-context.md").read_text(encoding="utf-8"))
        self.assertEqual((self.tree / "antigravity" / "GEMINI.md").read_text(encoding="utf-8"), body)

    def test_the_python_updater_is_gone(self) -> None:
        self.assertNotIn("scripts/agentm_update.py", self.names)


class TestRefusals(unittest.TestCase):
    def repo(self, root: Path) -> Path:
        """A small repository with the real builder's inputs, so a build can be dirtied."""
        repo = root / "repo"
        for p in br.release_files(_REPO):
            (repo / p).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(_REPO / p, repo / p)
        shutil.copy2(_HERE / "build_claude_plugin.py", repo / "scripts" / "build_claude_plugin.py")
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        for argv in (["init", "-q"], ["add", "-A"],
                     ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "seed"]):
            subprocess.run(["git", "-C", str(repo), *argv], check=True, env=env)
        return repo

    def test_a_dirty_tree_is_refused_unless_asked_and_then_named(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = self.repo(Path(td))
            br.build(repo, _VERSION, Path(td) / "clean")
            (repo / "NOTICE").write_text("changed\n")
            with self.assertRaisesRegex(br.BuildError, "NOTICE"):
                br.build(repo, _VERSION, Path(td) / "dirty")
            self.assertTrue(br.contents(repo, _VERSION, True)["VERSION"][0].decode().strip().endswith("-dirty"))

    def test_an_untracked_hook_file_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = self.repo(Path(td))
            (repo / "harness" / "hooks" / "lib" / "new.sh").write_text("x\n")
            with self.assertRaisesRegex(br.BuildError, "new.sh"):
                br.build(repo, _VERSION, Path(td) / "out")

    def test_an_ignored_file_never_reaches_the_plugin(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = self.repo(Path(td))
            (repo / ".git" / "info" / "exclude").write_text("*.env\n")
            for d in ("harness/hooks/lib", "harness/skills/memory"):
                (repo / d / "secret.env").write_text("x\n")
            self.assertEqual([n for n in br.contents(repo, _VERSION) if n.endswith(".env")], [])

    def test_fixtures_and_tests_in_a_listed_folder_are_left_out(self) -> None:
        for p in ("harness/skills/memory/scripts/fixtures/a.json", "scripts/runner/test_x.py",
                  "harness/skills/memory/scripts/test_y.py"):
            self.assertFalse(br.packaged(p), p)
        self.assertTrue(br.packaged("harness/skills/memory/scripts/recall.py"))

    def test_a_listed_file_that_is_gone_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = self.repo(Path(td))
            (repo / "scripts" / "project_brief.py").unlink()
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
            with self.assertRaisesRegex(br.BuildError, "project_brief"):
                br.release_files(repo)

    def test_only_a_plain_version(self) -> None:
        for v in ("v1.2.3", "1.2.3-rc.1", "dev", ""):
            r = subprocess.run([sys.executable, str(_HERE / "build_release.py"), "--version", v, "--out", "x"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, v)


if __name__ == "__main__":
    unittest.main()
