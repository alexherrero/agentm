#!/usr/bin/env python3
"""dev_session.py (task 210): dev vaults, the dev session's settings, the dev
daemon and one-off jobs. Every case runs in a scratch HOME holding a fake live
install, so nothing on the machine running the suite is read or written.

Run: python3 scripts/test_dev_session.py
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(_SCRIPTS))
import dev_session  # noqa: E402
import harness_memory  # noqa: E402

_GIT = shutil.which("git")
_CLEARED = ("AGENTM_HOME", "AGENTM_INSTALL_PREFIX", "AGENTM_STATE_DIR", "XDG_STATE_HOME",
            "MEMORY_ROOT", "MEMORY_VAULT_PATH")
CREDENTIAL = "dev-session-canary-credential-0000"


def tree_sums(root: Path) -> dict:
    """Every file under root, by relative path, with its checksum (a link by
    its target)."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in filenames + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]:
            p = Path(dirpath) / name
            rel = p.relative_to(root).as_posix()
            out[rel] = ("link:" + os.readlink(p)) if p.is_symlink() else \
                hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "core.hooksPath=" + os.devnull, *args],
                          capture_output=True, text=True, check=True).stdout


class _Home(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        self.home = self.root / "home"
        self.live = self.root / "LiveVault"
        (self.home / ".claude").mkdir(parents=True)
        (self.live / "agent" / "memory").mkdir(parents=True)
        (self.home / ".claude" / ".agentm-config.json").write_text(json.dumps({
            "plugins.obsidian-vault.vault_path": str(self.live),
            "plugins.obsidian-vault.memory_root": "agent",
            "plugins.autonomy.email_smtp_url": "smtps://user:" + CREDENTIAL + "@mail.invalid",
        }), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k not in _CLEARED}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home),
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.env = env
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)


@unittest.skipUnless(_GIT, "git is needed for a dev vault")
class ScratchVault(_Home):
    def test_a_small_sample_in_a_repository_of_its_own(self) -> None:
        vault = dev_session.make_scratch_vault(self.root / "dev" / "vault")
        notes = list((vault / "agent").rglob("*.md"))
        self.assertGreater(len(notes), 5)
        self.assertTrue((vault / ".git").is_dir())
        self.assertEqual(git(vault, "remote").strip(), "")
        self.assertEqual(git(vault, "status", "--porcelain").strip(), "")

    def test_refuses_a_folder_that_is_not_empty_or_overlaps_the_live_vault(self) -> None:
        busy = self.root / "busy"
        busy.mkdir()
        (busy / "x").write_text("x", encoding="utf-8")
        with self.assertRaises(dev_session.DevSessionError):
            dev_session.make_scratch_vault(busy)
        with self.assertRaises(dev_session.DevSessionError):
            dev_session.make_scratch_vault(self.live / "agent" / "dev")
        self.assertFalse((self.live / "agent" / "dev").exists())


@unittest.skipUnless(_GIT, "git is needed for a dev vault")
class CopiedVault(_Home):
    def setUp(self) -> None:
        super().setUp()
        (self.live / "agent" / "memory" / "a.md").write_text("---\ntitle: a\n---\nA note.\n", encoding="utf-8")
        (self.live / "projects").mkdir()
        (self.live / "projects" / "p.md").write_text("project\n", encoding="utf-8")
        (self.live / "linked.md").symlink_to("projects/p.md")
        plug = self.live / ".obsidian" / "plugins" / "obsidian-git"
        plug.mkdir(parents=True)
        (plug / "data.json").write_text(json.dumps({"token": CREDENTIAL}), encoding="utf-8")
        (self.live / ".obsidian" / "app.json").write_text("{}", encoding="utf-8")
        git(self.live, "init", "-q")
        git(self.live, "remote", "add", "origin", f"https://user:{CREDENTIAL}@example.invalid/vault.git")
        git(self.live, "add", "-A")
        # No automatic maintenance: git starts it in the background after a
        # commit, and it repacks .git/objects while the test compares the tree.
        git(self.live, "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "maintenance.auto=false",
            "-c", "gc.auto=0", "commit", "-qm", "live")

    def test_the_source_is_unchanged_and_the_copy_has_no_remote_or_credential(self) -> None:
        before = tree_sums(self.live)
        vault, prefix = dev_session.make_vault("copy", self.root / "dev" / "vault")
        self.assertEqual(tree_sums(self.live), before, "the source vault changed")
        self.assertEqual(prefix, "agent")
        self.assertEqual((vault / "agent" / "memory" / "a.md").read_text(encoding="utf-8"),
                         "---\ntitle: a\n---\nA note.\n")
        self.assertTrue((vault / "linked.md").is_symlink())
        self.assertTrue((vault / ".obsidian" / "app.json").is_file())
        self.assertFalse((vault / ".obsidian" / "plugins").exists())
        self.assertEqual(git(vault, "remote").strip(), "")
        self.assertEqual(git(vault, "log", "--format=%s").strip(), "dev vault")
        for p in vault.rglob("*"):
            if p.is_file() and not p.is_symlink():
                self.assertNotIn(CREDENTIAL.encode(), p.read_bytes(), p)

    def test_the_cli_prints_the_memory_root(self) -> None:
        out = self.root / "cli-vault"
        p = subprocess.run([sys.executable, str(_SCRIPTS / "dev_session.py"), "vault", "copy", "--out", str(out)],
                           capture_output=True, text=True, env=self.env, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(Path(p.stdout.strip()), out / "agent")


FAKE_CLAUDE = _SCRIPTS / "fixtures" / "fake_claude.py"
_CLAUDE = shutil.which("claude")


def fake_crickets(root: Path, version: str, market: str = "crickets", log: Path = None) -> Path:
    """A crickets checkout with one plugin, `probe`, whose SessionStart hook
    appends its version and the session's dev env to `log`."""
    mkt = root / "dist" / "claude-code"
    plug = mkt / "plugins" / "probe"
    (plug / ".claude-plugin").mkdir(parents=True)
    (plug / "hooks").mkdir()
    (mkt / ".claude-plugin").mkdir(parents=True)
    (mkt / ".claude-plugin" / "marketplace.json").write_text(json.dumps({
        "name": market, "owner": {"name": "t"},
        "plugins": [{"name": "probe", "source": "./plugins/probe", "version": version}]}), encoding="utf-8")
    (plug / ".claude-plugin" / "plugin.json").write_text(json.dumps(
        {"name": "probe", "version": version, "description": "probe"}), encoding="utf-8")
    cmd = f'echo "probe-{version} home=${{AGENTM_HOME:-none}} memory=${{MEMORY_ROOT:-none}}" >> "{log}"'
    (plug / "hooks" / "hooks.json").write_text(json.dumps(
        {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": cmd}]}]}}), encoding="utf-8")
    (root / ".git").mkdir(exist_ok=True)
    return root


def installed_user_entries(home: Path) -> dict:
    p = home / ".claude" / "plugins" / "installed_plugins.json"
    if not p.is_file():
        return {}
    plugins = json.loads(p.read_text(encoding="utf-8"))["plugins"]
    return {k: [e for e in v if e["scope"] == "user"] for k, v in plugins.items()
            if any(e["scope"] == "user" for e in v)}


@unittest.skipUnless(_GIT, "git is needed for a dev vault")
class SessionRoundTrip(_Home):
    """on, then off, with the stand-in CLI: the folder's settings come back
    byte for byte and the released plugins' user-scope entries never change."""

    def setUp(self) -> None:
        super().setUp()
        os.environ["AGENTM_DEV_CLAUDE"] = str(FAKE_CLAUDE)
        self.folder = self.root / "worktree"
        self.folder.mkdir()
        self.crickets = fake_crickets(self.root / "crickets", "9.9.9", log=self.root / "hook.log")
        # A released crickets plugin, installed at user scope.
        inst = self.home / ".claude" / "plugins" / "installed_plugins.json"
        inst.parent.mkdir(parents=True)
        inst.write_text(json.dumps({"version": 2, "plugins": {
            "probe@crickets": [{"scope": "user", "version": "1.0.0"}],
            "other@crickets": [{"scope": "user", "version": "1.0.0"}]}}), encoding="utf-8")
        self.user_before = installed_user_entries(self.home)
        self.data = self.root / "dev-data"

    def on(self, **kw):
        return dev_session.on(self.folder, kw.get("agentm"), self.crickets, "scratch", self.data,
                              kw.get("port", 17321))

    def settings(self) -> dict:
        return json.loads((self.folder / ".claude" / "settings.local.json").read_text(encoding="utf-8"))

    def test_with_an_existing_settings_file(self) -> None:
        (self.folder / ".claude").mkdir()
        original = b'{"permissions": {"allow": ["Bash(ls)"]},\r\n  "env": {"KEEP": "1"}}'  # CRLF, no final newline
        (self.folder / ".claude" / "settings.local.json").write_bytes(original)
        self.on()
        s = self.settings()
        self.assertEqual(s["env"]["KEEP"], "1")
        self.assertEqual(s["env"]["MEMORY_ROOT"], str(self.data / "vault" / "agent"))
        self.assertEqual(s["env"]["AGENTM_INSTALL_PREFIX"], str(self.data / "prefix"))
        self.assertNotIn("AGENTM_HOME", s["env"], "crickets alone sets no AGENTM_HOME")
        self.assertIs(s["enabledPlugins"]["probe@crickets-dev"], True)
        self.assertIs(s["enabledPlugins"]["probe@crickets"], False)
        self.assertNotIn("other@crickets-dev", s["enabledPlugins"], "only the plugins this machine runs")
        self.assertEqual(s["permissions"], {"allow": ["Bash(ls)"]})
        cfg = json.loads((self.data / "prefix" / ".agentm-config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["daemon.port"], 17321)
        self.assertFalse([k for k in cfg if "email" in k or "smtp" in k], cfg)
        self.assertTrue(dev_session.off(self.folder))
        self.assertEqual((self.folder / ".claude" / "settings.local.json").read_bytes(), original)
        self.assertEqual(installed_user_entries(self.home), self.user_before)
        self.assertFalse(dev_session.status(self.folder)["on"])

    def test_without_one(self) -> None:
        self.on()
        self.assertTrue(dev_session.status(self.folder)["on"])
        self.assertTrue(dev_session.off(self.folder))
        self.assertFalse((self.folder / ".claude").exists())
        self.assertEqual(installed_user_entries(self.home), self.user_before)
        local = json.loads((self.home / ".claude" / "plugins" / "installed_plugins.json").read_text())
        self.assertNotIn("probe@crickets-dev", local["plugins"])

    def test_a_second_on_keeps_the_first_snapshot(self) -> None:
        (self.folder / ".claude").mkdir()
        (self.folder / ".claude" / "settings.local.json").write_text('{"a": 1}', encoding="utf-8")
        self.on()
        self.on()
        self.assertEqual(self.settings()["enabledPlugins"]["probe@crickets-dev"], True)
        dev_session.off(self.folder)
        self.assertEqual((self.folder / ".claude" / "settings.local.json").read_text(), '{"a": 1}')

    def test_a_failed_on_leaves_the_folder_as_it_was(self) -> None:
        os.environ["FAKE_CLAUDE_FAIL"] = "disable"
        with self.assertRaises(dev_session.DevSessionError):
            self.on()
        del os.environ["FAKE_CLAUDE_FAIL"]
        self.assertFalse((self.folder / ".claude").exists())
        self.assertEqual(installed_user_entries(self.home), self.user_before)
        self.assertFalse(dev_session.status(self.folder, self.data)["on"])

    def test_the_settings_file_is_kept_out_of_git(self) -> None:
        subprocess.run(["git", "init", "-q", str(self.folder)], check=True, env=self.env)
        self.on()
        r = subprocess.run(["git", "-C", str(self.folder), "status", "--porcelain"],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.stdout.strip(), "", "settings.local.json shows up in git status")
        dev_session.off(self.folder)
        exclude = self.folder / ".git" / "info" / "exclude"
        self.assertNotIn(dev_session.EXCLUDE_LINE, exclude.read_text(encoding="utf-8"))

    def test_with_agentm_the_session_names_the_working_copy(self) -> None:
        _use_prebuilt_agentmd(self)
        self.on(agentm=_SCRIPTS.parent)
        s = self.settings()
        self.assertEqual(Path(s["env"]["AGENTM_HOME"]), _SCRIPTS.parent.resolve())
        self.assertIs(s["enabledPlugins"]["agentm@agentm-dev"], True)
        built = self.data / "marketplaces" / "agentm-dev" / ".claude-plugin" / "marketplace.json"
        self.assertEqual(json.loads(built.read_text())["name"], "agentm-dev")
        # A working copy has no bin/agentmd, so the hooks run the session's own.
        hooks = json.loads((built.parent.parent / "agentm" / "hooks" / "hooks.json").read_text())["hooks"]
        runs = [h["command"] for gs in hooks.values() for g in gs for h in g["hooks"] if "agentmd" in h["command"]]
        own = self.data / "bin" / ("agentmd.exe" if os.name == "nt" else "agentmd")
        self.assertTrue(runs)
        for c in runs:
            self.assertEqual(shlex.split(c)[:2], [own.as_posix(), "hook"])
        self.assertTrue(own.is_file())
        dev_session.off(self.folder)
        self.assertFalse((self.folder / ".claude").exists())


def _prebuilt_agentmd() -> str:
    """A built agentmd for the daemon cases: $AGENTMD (check-all builds one),
    else one built here once, else "" (the cases skip)."""
    global _BUILT
    if _BUILT is not None:
        return _BUILT
    _BUILT = os.environ.get("AGENTMD", "").strip()
    if not _BUILT and shutil.which("go"):
        out = Path(tempfile.mkdtemp(prefix="dev-session-agentmd-")) / ("agentmd.exe" if os.name == "nt" else "agentmd")
        r = subprocess.run(["go", "build", "-o", str(out), "./cmd/agentmd"], cwd=_SCRIPTS.parent / "daemon",
                           capture_output=True, text=True, env={**os.environ, "CGO_ENABLED": "0"})
        _BUILT = str(out) if r.returncode == 0 else ""
    return _BUILT


_BUILT = None


def _use_prebuilt_agentmd(case: unittest.TestCase) -> None:
    """A session with an agentm working copy builds its agentmd; hand it one."""
    if not _prebuilt_agentmd():
        case.skipTest("no agentmd: set $AGENTMD or install Go")
    os.environ["AGENTM_DEV_AGENTMD"] = _prebuilt_agentmd()


class _Session(_Home):
    """A dev session turned on (stand-in CLI) in a scratch folder, with the
    agentm working copy this suite sits in."""

    def setUp(self) -> None:
        super().setUp()
        _use_prebuilt_agentmd(self)
        os.environ["AGENTM_DEV_CLAUDE"] = str(FAKE_CLAUDE)
        self.folder = self.root / "worktree"
        self.folder.mkdir()
        self.data = self.root / "dev-data"
        self.live_before = tree_sums(self.live)
        self.state = dev_session.on(self.folder, _SCRIPTS.parent, None, "scratch", self.data,
                                    dev_session.free_port())
        self.addCleanup(dev_session.off, self.folder)
        self.memory = Path(self.state["vault"]) / "agent"

    def tearDown(self) -> None:
        self.assertEqual(tree_sums(self.live), self.live_before, "the live vault changed")
        self.assertFalse((self.home / ".agentm" / "runner").exists(), "the live runner home was written")


@unittest.skipUnless(_GIT and os.name != "nt", "needs git and a POSIX shell")
class DevDaemon(_Session):
    def setUp(self) -> None:
        super().setUp()
        # Another daemon, standing in for the live one, which stopping this
        # session's must leave alone. Counting the machine's agentmd processes
        # also counted the short-lived ones other tests start.
        folder, self.other = self.root / "another-worktree", self.root / "another-dev-data"
        folder.mkdir()
        dev_session.on(folder, _SCRIPTS.parent, None, "scratch", self.other, dev_session.free_port())
        self.addCleanup(dev_session.off, folder)
        self.other_pid = dev_session.daemon_start(self.other)["pid"]
        self.addCleanup(dev_session.daemon_stop, self.other)

    def test_memory_tools_reach_a_daemon_of_its_own(self) -> None:
        state = json.loads((self.home / ".claude.json").read_text(encoding="utf-8"))
        url = state["projects"][str(self.folder.resolve())]["mcpServers"]["agentmemory"]["url"]
        self.assertEqual(url, f"http://127.0.0.1:{self.state['port']}/mcp")

        d = dev_session.daemon_start(self.data)
        self.assertTrue(dev_session.daemon_status(self.data)["running"])
        self.assertTrue(d["index"].startswith(str(self.data)))
        env = dev_session.run_env(self.data, self.state)
        agentmd = str(self.data / "bin" / "agentmd")
        r = subprocess.run([agentmd, "capture", "-title", "The quokkaflange rule", "-type", "reference",
                            "-why", "a dev daemon round trip",
                            "Align the quokkaflange left flange first, then the right."],
                           env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        landed = [p for p in Path(self.state["vault"]).rglob("*.md")
                  if "quokkaflange" in p.read_text(encoding="utf-8", errors="replace")]
        self.assertTrue(landed, "the capture is not in the dev vault")
        self.assertTrue(dev_session.daemon_stop(self.data))
        self.assertFalse(dev_session.daemon_status(self.data)["running"])
        # The other daemon is still running, under the same process id.
        other = dev_session.daemon_status(self.other)
        self.assertTrue(other["running"])
        self.assertEqual(other["pid"], self.other_pid)

    def test_stop_never_signals_a_process_that_is_not_its_daemon(self) -> None:
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(other.kill)
        (self.data / "daemon.json").write_text(json.dumps(
            {"pid": other.pid, "port": self.state["port"], "binary": str(self.data / "bin" / "agentmd")}))
        self.assertFalse(dev_session.daemon_stop(self.data))
        self.assertIsNone(other.poll(), "a process that was not the dev daemon was signalled")


@unittest.skipUnless(_GIT and shutil.which("bash") and os.name != "nt", "needs git and a POSIX shell")
class OneJob(_Session):
    """`job NAME` runs one job from the working copy against the dev vault,
    with mail and notifications off: the live config's mail server here is a
    listener that counts connections, and it must count none."""

    def setUp(self) -> None:
        import socket
        import threading
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(5)
        self.server.settimeout(0.2)
        self.connections = 0
        self.stop = False

        def accept() -> None:
            while not self.stop:
                try:
                    c, _ = self.server.accept()
                    self.connections += 1
                    c.close()
                except OSError:
                    pass
        threading.Thread(target=accept, daemon=True).start()
        self.addCleanup(self.server.close)
        super().setUp()
        try:  # PyYAML may sit in the user site under the real HOME, which the scratch HOME hides
            import yaml
            os.environ["PYTHONPATH"] = os.pathsep.join(
                p for p in (str(Path(yaml.__file__).parent.parent), os.environ.get("PYTHONPATH", "")) if p)
        except ImportError:
            self.skipTest("the runner needs PyYAML")
        cfg = self.home / ".claude" / ".agentm-config.json"
        live = json.loads(cfg.read_text(encoding="utf-8"))
        live.update({"plugins.autonomy.email_to": "t@example.com",
                     "plugins.autonomy.email_smtp_url": f"smtp://127.0.0.1:{self.server.getsockname()[1]}",
                     "plugins.autonomy.notify_enabled": True})
        cfg.write_text(json.dumps(live), encoding="utf-8")

    def tearDown(self) -> None:
        self.stop = True
        super().tearDown()

    def test_the_mail_and_notification_jobs_reach_nothing(self) -> None:
        (self.memory / "desk" / "briefs").mkdir(parents=True, exist_ok=True)
        for name in ("observability-email-daily", "observability-notify-daily"):
            code, marker = dev_session.run_job(self.data, name, timeout=600)
            self.assertEqual(code, 0, name)
            self.assertEqual(marker.get("status"), "done", (name, marker))
        self.assertEqual(self.connections, 0, "a dev job connected to the live mail server")
        stubbed = self.data / "stubbed.log"
        if stubbed.exists():
            self.assertNotIn("sendmail", stubbed.read_text(encoding="utf-8"))
        self.assertFalse(list(self.data.glob("runner/jobs/observability-email-daily.yaml")))

    def test_a_job_runs_against_the_dev_vault(self) -> None:
        code, marker = dev_session.run_job(self.data, "vault-lint", timeout=600)
        self.assertEqual(code, 0, marker)
        self.assertEqual(marker.get("status"), "done", marker)
        jobs = sorted(p.name for p in (self.data / "runner" / "jobs").iterdir())
        self.assertEqual(jobs, ["vault-lint.yaml"], "only the one job is in the dev runner home")


FAKE_AGY = _SCRIPTS / "fixtures" / "fake_agy.py"
_AGY = shutil.which("agy")
# Read before any case patches HOME: the real Antigravity plugin folder of the
# person running the suite, checked (read-only) by the real-agy case.
_REAL_AGY_PLUGINS = Path.home() / ".gemini" / "config" / "plugins"


def fake_crickets_agy(root: Path) -> Path:
    plug = root / "dist" / "antigravity" / "plugins" / "probe"
    plug.mkdir(parents=True)
    (plug / "plugin.json").write_text(json.dumps({"name": "probe", "version": "9.9.9"}), encoding="utf-8")
    return root


@unittest.skipUnless(_GIT, "git is needed for a dev vault")
class AntigravityInAScratchHome(_Session):
    def setUp(self) -> None:
        super().setUp()
        # A real plugin folder under the (scratch) HOME, as an installed machine has.
        self.real = self.home / ".gemini" / "config" / "plugins" / "agentm"
        self.real.mkdir(parents=True)
        (self.real / "plugin.json").write_text('{"name": "agentm", "version": "10.11.0"}', encoding="utf-8")
        state = dev_session.session_state(self.data)
        state["crickets"] = str(fake_crickets_agy(self.root / "crickets"))
        dev_session._save(self.data, state)

    def test_the_dev_plugins_go_to_the_scratch_home_only(self) -> None:
        os.environ["AGENTM_DEV_AGY"] = str(FAKE_AGY)
        before = dev_session.tree_digest(self.home / ".gemini")
        got = dev_session.agy_install(self.data)
        self.assertEqual(dev_session.tree_digest(self.home / ".gemini"), before, "the real .gemini changed")
        scratch = Path(got["home"]) / ".gemini" / "config"
        self.assertEqual(sorted(p.name for p in (scratch / "plugins").iterdir()), ["agentm", "probe"])
        built = json.loads((scratch / "plugins" / "agentm" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(built["version"], dev_session.DEV_VERSION)
        mcp = json.loads((scratch / "mcp_config.json").read_text(encoding="utf-8"))
        self.assertEqual(mcp["mcpServers"]["agentmemory"]["serverUrl"], f"http://127.0.0.1:{self.state['port']}/mcp")
        self.assertFalse(got["signed_in"], "a fresh scratch HOME has no sign-in")

    def test_a_cli_sign_in_counts_without_being_read(self) -> None:
        home = self.root / "agy-home"
        self.assertFalse(dev_session.agy_signed_in(home))
        token = home / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"
        token.parent.mkdir(parents=True)
        token.write_text("", encoding="utf-8")
        token.chmod(0)  # unreadable: the check must not need to open it
        self.addCleanup(token.chmod, 0o600)
        self.assertTrue(dev_session.agy_signed_in(home))

    def test_refuses_the_real_home(self) -> None:
        os.environ["AGENTM_DEV_AGY"] = str(FAKE_AGY)
        with self.assertRaises(dev_session.DevSessionError):
            dev_session.agy_install(self.data, self.home)

    @unittest.skipUnless(_AGY and os.name != "nt", "needs the real `agy` CLI")
    def test_with_the_real_cli_the_real_plugin_folder_is_unchanged(self) -> None:
        before = dev_session.tree_digest(_REAL_AGY_PLUGINS)
        got = dev_session.agy_install(self.data)
        self.assertEqual(dev_session.tree_digest(_REAL_AGY_PLUGINS), before)
        self.assertIn("agentm", got["installed"])
        self.assertTrue((Path(got["home"]) / ".gemini").is_dir())


@unittest.skipUnless(_CLAUDE and _GIT and os.name != "nt", "needs the real `claude` CLI and a POSIX shell")
class SandboxWithTheRealCli(_Home):
    """The real CLI in a scratch HOME: a session started in the dev folder runs
    the dev copy's hook with the session's env, and one started in another
    folder runs the released copy. A session fires SessionStart before it asks
    for a login, so no credential is involved."""

    def claude(self, cwd: Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([_CLAUDE, *args], cwd=cwd, env=self.env, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=180)

    def test_the_dev_copy_loads_only_in_its_folder(self) -> None:
        self.env["CLAUDE_CONFIG_DIR"] = str(self.home / ".claude")
        os.environ["CLAUDE_CONFIG_DIR"] = self.env["CLAUDE_CONFIG_DIR"]
        log = self.root / "hook.log"
        released = fake_crickets(self.root / "released", "1.0.0", log=log)
        dev = fake_crickets(self.root / "dev", "9.9.9", log=log)
        here, elsewhere = self.root / "here", self.root / "elsewhere"
        here.mkdir()
        elsewhere.mkdir()
        r = self.claude(elsewhere, "plugin", "marketplace", "add", str(released / "dist" / "claude-code"))
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.claude(elsewhere, "plugin", "install", "probe@crickets")
        self.assertEqual(r.returncode, 0, r.stderr)
        before = installed_user_entries(self.home)

        state = dev_session.on(here, None, dev, "scratch", self.root / "dev-data", 17322)
        for folder, want in ((here, "probe-9.9.9 home=none memory=" + str(Path(state["vault"]) / "agent")),
                             (elsewhere, "probe-1.0.0 home=none memory=none")):
            if log.exists():
                log.unlink()
            self.claude(folder, "-p", "hi", "--max-turns", "1")
            self.assertEqual(log.read_text(encoding="utf-8").strip(), want, folder)

        dev_session.off(here)
        self.assertEqual(installed_user_entries(self.home), before)
        self.assertFalse((here / ".claude").exists())


if __name__ == "__main__":
    unittest.main()
