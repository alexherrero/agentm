"""The shipped runner triggers (templates/triggers/) run the runner's one entry.

Each trigger is a copy-in template: a systemd user service and timer and a cron
line for Linux, a launchd agent for macOS. These tests hold all four to the
same contract: they run `scripts/agentm-runner.sh run` from the release install,
every 30 minutes (the interval the runner's health check grades against), and
log where that check reads. The Linux service and the cron line are then run
for real, as written, in an empty home folder with nothing but a stand-in
release and one job, and the job has to run.

The run tests drive bash, so they skip on Windows, where bare `bash` is the WSL
stub; the runner has no Windows trigger.
"""
from __future__ import annotations

import configparser
import json
import os
import plistlib
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
_TRIGGERS = _REPO / "templates" / "triggers"
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_REPO / "harness" / "skills" / "memory" / "scripts"))

import runner_pulse  # noqa: E402

if os.name != "nt":
    import agentm_update  # noqa: E402

RUNNER_ENTRY = "scripts/agentm-runner.sh"
INSTALLED_ENTRY = ".local/share/agentm/current/" + RUNNER_ENTRY
# Where the pulse looks for the log, for a runner home under ~/.agentm/runner.
LOG = ".agentm/runner/telemetry/runner-launchd.log"


def _unit(name: str) -> configparser.ConfigParser:
    cp = configparser.ConfigParser(interpolation=None, strict=True)
    cp.optionxform = str  # systemd keys are case-sensitive
    cp.read(_TRIGGERS / name, encoding="utf-8")
    return cp


def _cron_line() -> str:
    lines = [ln for ln in (_TRIGGERS / "agentm-runner.crontab").read_text(encoding="utf-8").splitlines()
             if ln.strip() and not ln.lstrip().startswith("#")]
    assert len(lines) == 1, lines
    return lines[0]


def _seconds(span: str) -> int:
    m = re.fullmatch(r"(\d+)(min|s|h)", span)
    assert m, span
    return int(m.group(1)) * {"s": 1, "min": 60, "h": 3600}[m.group(2)]


class TriggerShape(unittest.TestCase):
    def test_service_runs_the_runner_entry(self):
        svc = _unit("agentm-runner.service")["Service"]
        self.assertEqual(svc["Type"], "oneshot")
        self.assertEqual(shlex.split(svc["ExecStart"]), ["/bin/bash", "%h/" + INSTALLED_ENTRY, "run"])
        self.assertTrue(svc["Environment"].startswith("PATH=%h/.local/bin:"))
        for key in ("StandardOutput", "StandardError"):
            self.assertEqual(svc[key], "append:%h/" + LOG)

    def test_timer_keeps_the_health_check_interval(self):
        timer = _unit("agentm-runner.timer")
        self.assertEqual(_seconds(timer["Timer"]["OnUnitInactiveSec"]), runner_pulse.RUNNER_INTERVAL)
        self.assertIn("OnActiveSec", timer["Timer"])  # a first run, like launchd's RunAtLoad
        self.assertEqual(timer["Install"]["WantedBy"], "timers.target")

    def test_cron_line_runs_the_runner_entry_every_30_minutes(self):
        fields = _cron_line().split(None, 5)
        self.assertEqual(fields[:5], ["*/30", "*", "*", "*", "*"])
        self.assertEqual(int(fields[0][2:]) * 60, runner_pulse.RUNNER_INTERVAL)
        words = shlex.split(fields[5])
        self.assertEqual(words[1:4], ["/bin/bash", "$HOME/" + INSTALLED_ENTRY, "run"])
        self.assertIn(">> $HOME/" + LOG + " 2>&1", fields[5])

    def test_plist_runs_the_runner_entry(self):
        data = plistlib.loads((_TRIGGERS / "com.agentm.runner.plist").read_bytes())
        self.assertEqual(data["ProgramArguments"], ["/bin/bash", "__HOME__/" + INSTALLED_ENTRY, "run"])
        self.assertEqual(data["StartInterval"], runner_pulse.RUNNER_INTERVAL)
        self.assertTrue(data["RunAtLoad"])
        self.assertEqual(data["StandardOutPath"], "__HOME__/" + LOG)
        self.assertEqual(data["StandardErrorPath"], "__HOME__/" + LOG)

    def test_log_is_where_the_health_check_reads(self):
        home = Path("/h")
        self.assertEqual(runner_pulse.default_log(home / ".agentm" / "runner" / "state"), home / LOG)

    @unittest.skipIf(os.name == "nt", "agentm_update is POSIX-only")
    def test_plist_matches_what_the_updater_reads(self):
        """`agentm-update` reads this plist to find the tree the runner runs;
        the template, filled in, must read as already running `current`."""
        self.assertEqual(agentm_update.RUNNER_LABEL, "com.agentm.runner")
        self.assertEqual(agentm_update.RUNNER_SCRIPT, RUNNER_ENTRY)
        with tempfile.TemporaryDirectory() as h:
            os.environ["HOME"], old = h, os.environ.get("HOME")
            try:
                expected = str(agentm_update.current() / RUNNER_ENTRY)
            finally:
                if old is None:
                    os.environ.pop("HOME")
                else:
                    os.environ["HOME"] = old
            data = plistlib.loads((_TRIGGERS / "com.agentm.runner.plist").read_bytes()
                                  .replace(b"__HOME__", h.encode()))
            self.assertEqual(data["ProgramArguments"][1], expected)


@unittest.skipIf(os.name == "nt", "drives bash; the Windows runner's bare bash is the WSL stub")
class TriggerRunsInAnEmptyHome(unittest.TestCase):
    """Each Linux trigger's own command, run once in an empty home folder."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name).resolve()
        share = self.home / ".local" / "share" / "agentm"
        share.mkdir(parents=True)
        (share / "current").symlink_to(_REPO)  # a stand-in for the release install
        runner = self.home / ".agentm" / "runner"
        for d in ("jobs", "state", "telemetry"):
            (runner / d).mkdir(parents=True)
        (runner / "jobs" / "hello.yaml").write_text(
            'schedule: daily\nlookback: 1d\ndry_run: false\ncommand: touch "$HOME/ran"\n',
            encoding="utf-8")
        # The trigger's PATH starts with ~/.local/bin; a python3 there is this
        # test's own interpreter, which has PyYAML (an install prerequisite).
        # PyYAML may sit in a user site under the real home, which the empty
        # home hides, so the shim names its folder.
        import yaml
        site = Path(yaml.__file__).resolve().parent.parent
        bindir = self.home / ".local" / "bin"
        bindir.mkdir()
        shim = bindir / "python3"
        shim.write_text(f'#!/bin/sh\nPYTHONPATH="{site}" exec "{sys.executable}" "$@"\n', encoding="utf-8")
        shim.chmod(shim.stat().st_mode | stat.S_IXUSR)

    def tearDown(self):
        self._tmp.cleanup()

    def _check_ran(self, proc: subprocess.CompletedProcess):
        log = self.home / LOG
        self.assertEqual(proc.returncode, 0, (proc.stdout, proc.stderr,
                                              log.read_text() if log.exists() else ""))
        self.assertTrue((self.home / "ran").exists(), "the job did not run")
        cycle = json.loads((self.home / ".agentm" / "runner" / "state" / "last-cycle.json").read_text())
        self.assertEqual(cycle["loaded"], 1)
        self.assertEqual([(o["job"], o["ran"], o["exit_code"]) for o in cycle["outcomes"]], [("hello", True, 0)])

    def test_systemd_service_command(self):
        svc = _unit("agentm-runner.service")["Service"]
        home = str(self.home)
        argv = [w.replace("%h", home) for w in shlex.split(svc["ExecStart"])]
        path = svc["Environment"].split("=", 1)[1].replace("%h", home)
        log = self.home / LOG
        with open(log, "ab") as out:  # StandardOutput=append:
            proc = subprocess.run(argv, env={"HOME": home, "PATH": path}, stdout=out,
                                  stderr=subprocess.STDOUT, timeout=300)
        self._check_ran(proc)
        self.assertIn('"loaded": 1', log.read_text())

    def test_cron_command(self):
        command = _cron_line().split(None, 5)[5]
        proc = subprocess.run(["/bin/sh", "-c", command], env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"},
                              capture_output=True, text=True, timeout=300)
        self._check_ran(proc)
        self.assertIn('"loaded": 1', (self.home / LOG).read_text())


if __name__ == "__main__":
    unittest.main()
