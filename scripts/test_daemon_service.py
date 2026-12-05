"""The shipped Linux unit for the memory daemon (templates/services/agentmd.service).

It has to run the same `agentmd serve` the macOS launchd agent runs, from where
the release install puts the binary, and restart it the way that agent does.
The run test starts the unit's own command in an empty home folder that holds
only a vault folder and a config naming it, waits for /health, and stops it
the way systemd does (SIGTERM), which must exit 0.

The run test needs a built agentmd: `$AGENTMD`, which check-all.sh and the
Linux workflow export. Without one it skips and says so. It skips on Windows,
where the daemon does not run.
"""
from __future__ import annotations

import configparser
import json
import os
import shlex
import signal
import socket
import subprocess
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
_UNIT = _REPO / "templates" / "services" / "agentmd.service"
_INSTALL = _REPO / "install.sh"


def _unit() -> configparser.ConfigParser:
    cp = configparser.ConfigParser(interpolation=None, strict=True)
    cp.optionxform = str  # systemd keys are case-sensitive
    cp.read(_UNIT, encoding="utf-8")
    return cp


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class UnitShape(unittest.TestCase):
    def test_runs_agentmd_serve_from_the_release_bin(self):
        svc = _unit()["Service"]
        self.assertEqual(svc["Type"], "simple")
        self.assertEqual(shlex.split(svc["ExecStart"]), ["%h/.local/bin/agentmd", "serve"])
        self.assertTrue(svc["Environment"].startswith("PATH=%h/.local/bin:"))

    def test_restarts_like_the_macos_agent(self):
        """install.sh's plist keeps the daemon alive with a 10-second throttle."""
        plist = _INSTALL.read_text(encoding="utf-8")
        self.assertIn("<key>KeepAlive</key>\n    <true/>", plist)
        self.assertIn("<key>ThrottleInterval</key>\n    <integer>10</integer>", plist)
        svc = _unit()["Service"]
        self.assertEqual(svc["Restart"], "always")
        self.assertEqual(svc["RestartSec"], "10")

    def test_starts_at_login(self):
        self.assertEqual(_unit()["Install"]["WantedBy"], "default.target")


@unittest.skipIf(os.name == "nt", "agentm_update runs on macOS and Linux")
class TheReleaseInstallsLaunchdJob(unittest.TestCase):
    def test_it_is_the_one_a_clones_installer_writes(self):
        """agentm_update.daemon_job() and install.sh --daemon's plist, field for field."""
        import plistlib
        import sys
        from unittest import mock
        sys.path.insert(0, str(_REPO / "scripts"))
        import agentm_update as au
        home = Path("/Users/someone")
        text = _INSTALL.read_text(encoding="utf-8")
        body = text.split('cat > "$DAEMON_PLIST" << PLISTEOF\n', 1)[1].split("\nPLISTEOF\n", 1)[0]
        for name, value in (("DAEMON_LABEL", "com.agentm.daemon"), ("DAEMON_BIN_DIR", f"{home}/.local/bin"),
                            ("DAEMON_BIN", f"{home}/.local/bin/agentmd"), ("DAEMON_LOG_DIR", f"{home}/Library/Logs/agentm")):
            self.assertIn(f'{name}="', text)  # install.sh still sets it
            body = body.replace(f"${name}", value)
        with mock.patch.object(Path, "home", return_value=home):
            self.assertEqual(au.daemon_job(), plistlib.loads(body.encode()))


@unittest.skipIf(os.name == "nt", "the memory daemon does not run on Windows")
@unittest.skipUnless(os.environ.get("AGENTMD"), "needs a built agentmd in $AGENTMD (check-all.sh builds one)")
class UnitRunsInAnEmptyHome(unittest.TestCase):
    def test_serves_health_and_stops_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            (home / "vault").mkdir()
            bindir = home / ".local" / "bin"
            bindir.mkdir(parents=True)
            (bindir / "agentmd").symlink_to(Path(os.environ["AGENTMD"]).resolve())
            port = _free_port()
            (home / ".claude").mkdir()
            (home / ".claude" / ".agentm-config.json").write_text(json.dumps({
                "plugins.obsidian-vault.vault_path": str(home / "vault"),
                "daemon.port": port,
            }), encoding="utf-8")

            svc = _unit()["Service"]
            argv = [w.replace("%h", str(home)) for w in shlex.split(svc["ExecStart"])]
            path = svc["Environment"].split("=", 1)[1].replace("%h", str(home))
            proc = subprocess.Popen(argv, env={"HOME": str(home), "PATH": path},
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            try:
                health = None
                deadline = time.time() + 60
                while time.time() < deadline and proc.poll() is None:
                    try:
                        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                        with opener.open(f"http://127.0.0.1:{port}/health", timeout=2) as r:
                            health = json.loads(r.read())
                        break
                    except OSError:
                        time.sleep(0.25)
                self.assertIsNotNone(health, "agentmd never answered /health")
                self.assertTrue(health["ok"], health)
            finally:
                if proc.poll() is None:
                    proc.send_signal(signal.SIGTERM)  # systemctl stop
                out, _ = proc.communicate(timeout=30)
            self.assertEqual(proc.returncode, 0, out.decode(errors="replace")[-2000:])


if __name__ == "__main__":
    unittest.main()
