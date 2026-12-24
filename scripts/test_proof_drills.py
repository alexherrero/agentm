#!/usr/bin/env python3
"""The weekly drills (agentm task 212, step 10): each planted fault turns its row,
and a drill whose fault goes unseen is itself FAILED.

The drills run for real, against a daemon built from this tree. Only `claude` is
stood in for: a machine that runs the tests may have none."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
for p in (_HERE, _HERE / "health"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import go_hook  # noqa: E402
import proof_drills as pd  # noqa: E402

pp, nr = pd.pp, pd.nr
BY_KEY = {d.key: d for d in pd.DRILLS}

# What the CLI does with no login: it runs the session's hooks, writes them to
# its transcript, and says it is not logged in. The shapes are copied from
# Claude Code 2.1.356, run in an empty home.
CLAUDE = '''#!%s
import json, os, pathlib, subprocess, sys, time, uuid
home = pathlib.Path(os.environ["CLAUDE_CONFIG_DIR"])
settings = json.loads((home / "settings.json").read_text()) if (home / "settings.json").is_file() else {}
folder = home / "projects" / "work"
folder.mkdir(parents=True, exist_ok=True)
with (folder / (str(uuid.uuid4()) + ".jsonl")).open("w") as f:
    for group in settings.get("hooks", {}).get("SessionStart", []):
        for h in group["hooks"]:
            p = subprocess.run(h["command"], shell=True, capture_output=True, text=True)
            f.write(json.dumps({"type": "attachment", "uuid": str(uuid.uuid4()),
                "timestamp": time.strftime("%%Y-%%m-%%dT%%H:%%M:%%S.000Z", time.gmtime()),
                "attachment": {"type": "hook_non_blocking_error" if p.returncode else "hook_success",
                               "hookEvent": "SessionStart", "stderr": p.stderr, "stdout": p.stdout,
                               "exitCode": p.returncode, "command": h["command"]}}) + "\\n")
print(json.dumps({"type": "result", "subtype": "success", "is_error": True, "api_error": "no_credential",
                  "result": "Not logged in \\u00b7 Please run /login", "modelUsage": {}, "total_cost_usd": 0}))
sys.exit(1)
'''


class Case(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name).resolve()
        (self.root / "bin").mkdir()
        # The live settings a drill must not pass on, each pointing somewhere
        # that would show if it did.
        self.live = self.root / "live"
        env = {k: str(self.live / k) for k in (
            "AGENTM_STATE_DIR", "AGENTM_RUNNER_HOME", "AGENTM_INSTALL_PREFIX", "AGENTM_CLAUDE_PROJECTS",
            "MEMORY_ROOT", "CLAUDE_CONFIG_DIR", "AGENTM_RECALL_HISTORY")}
        env["PATH"] = os.pathsep.join([str(self.root / "bin"), os.environ["PATH"]])
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)

    def caught(self, key: str, state: str, *says: str) -> None:
        r = pd.drill(BY_KEY[key])
        self.assertTrue(r["caught"], r)
        self.assertEqual((r["healthy"], r["planted"]), (pp.PROVEN, state), r)
        for s in says:
            self.assertIn(s, r["why"])
        self.assertFalse(self.live.exists(), "the drill reached the machine it ran on")

    def with_claude(self) -> None:
        p = self.root / "bin" / "claude"
        p.write_text(CLAUDE % sys.executable, encoding="utf-8")
        p.chmod(0o755)

    def with_daemon(self) -> None:
        patch = mock.patch.dict(os.environ, {"AGENTMD": go_hook.agentmd()})
        patch.start()
        self.addCleanup(patch.stop)


class TheMissedNight(Case):
    def test_it_turns_jobs_run_and_names_the_job(self):
        self.caught("missed_night", pp.FAILED, "missed: canary")


@unittest.skipIf(os.name == "nt", "the drills stop and stall programs the way macOS and Linux do")
class EachFaultTurnsItsRow(Case):
    def test_a_dead_daemon(self):
        self.with_daemon()
        self.caught("dead_daemon", pp.FAILED, "does not answer")

    def test_a_stale_index(self):
        self.with_daemon()
        self.caught("stale_index", pp.FAILED, "the index is stale")

    def test_a_lost_card(self):
        self.with_daemon()
        self.caught("lost_card", pp.FAILED, "lost 1 of 1 answers: relay-queue")

    def test_a_lapsed_login(self):
        self.with_claude()
        self.caught("lapsed_login", pp.FAILED, "the Claude login has lapsed")

    def test_a_hook_that_cannot_run(self):
        self.with_claude()
        self.caught("refused_hook", pp.FAILED, "kill-switch at SessionStart, exit 127")

    def test_nothing_is_left_running(self):
        self.with_daemon()
        seen = []

        class Watched(pd.Scratch):
            def close(self):
                super().close()
                seen.extend(self.procs)
        with mock.patch.object(pd, "Scratch", Watched):
            pd.drill(BY_KEY["stale_index"])
        self.assertTrue(seen)
        self.assertTrue(all(p.poll() is not None for p in seen))


    def children(self, folder: Path) -> list:
        """Every process whose command line or environment names this folder."""
        out = subprocess.run(["ps", "-axEww", "-o", "pid=,command="] if sys.platform == "darwin" else
                             ["ps", "axeww", "-o", "pid=,command="], capture_output=True, text=True, errors="replace")
        return [ln for ln in out.stdout.splitlines() if str(folder) in ln]

    def gone(self, folder: Path) -> None:
        end = time.monotonic() + 20
        while self.children(folder) and time.monotonic() < end:
            time.sleep(0.2)
        self.assertEqual(self.children(folder), [])

    def test_told_to_stop_it_leaves_no_daemon_and_no_folder(self):
        self.with_daemon()
        tmp = self.root / "tmp-of-the-run"
        tmp.mkdir()
        p = subprocess.Popen([sys.executable, str(_HERE / "health" / "proof_drills.py"), "run", "--only", "stale_index"],
                             env={**os.environ, "TMPDIR": str(tmp)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.monotonic() + 30
        while not list(tmp.glob("agentm-drill-*/daemon.log")) and time.monotonic() < end:
            time.sleep(0.05)
        self.assertTrue(self.children(tmp), "the daemon never started")
        p.terminate()
        self.assertEqual(p.wait(timeout=60), 128 + 15)
        self.gone(tmp)
        self.assertEqual(list(tmp.iterdir()), [])

    def test_a_program_that_hangs_is_stopped_with_what_it_started(self):
        s = pd.Scratch(self.root / "s")
        started = self.root / "s" / "started"
        with mock.patch.object(pd, "STEP_TIMEOUT_S", 2), self.assertRaisesRegex(pd.CannotDrill, "did not finish in 2s"):
            s.run(["bash", "-c", f"bash -c 'echo > {started}; sleep 300; : {self.root}/s' & wait"])
        self.assertTrue(started.exists())
        self.gone(self.root / "s")


class ADrillThatMisses(Case):
    """The spec: a drill that doesn't turn its row is itself FAILED."""

    def rows(self, *rows, says="gone") -> dict:
        def plant(s):
            for state, why in rows:
                yield {"state": state, "why": why}
        return pd.drill(pd.Drill("dead_daemon", "A dead daemon", "capture", says, plant))

    def test_a_fault_that_was_never_noticed(self):
        # The real missed-night drill, with a runner that forgets to look: the
        # row has nothing to read and stays green.
        with mock.patch.object(pd.gaps, "missed_slots", return_value=[]):
            r = pd.drill(BY_KEY["missed_night"])
        self.assertEqual((r["caught"], r["healthy"], r["planted"]), (False, pp.PROVEN, pp.PROVEN), r)
        self.assertIn("the fault went unseen", r["why"])

    def test_what_counts_as_seen(self):
        self.assertTrue(self.rows((pp.PROVEN, ""), (pp.FAILED, "It is Gone"))["caught"])
        self.assertTrue(self.rows((pp.PROVEN, ""), (pp.STALE, "gone"))["caught"])
        for rows, why in (
                (((pp.PROVEN, ""), (pp.PROVEN, "gone")), "went unseen"),
                (((pp.PROVEN, ""), (pp.UNCHECKED, "gone")), "went unseen"),
                (((pp.PROVEN, ""), (pp.FAILED, "something else")), "not for this fault"),
                (((pp.FAILED, "gone"), (pp.FAILED, "gone")), "nothing was planted"),
                (((pp.PROVEN, ""),), "the drill broke")):
            r = self.rows(*rows)
            self.assertFalse(r["caught"], rows)
            self.assertIn(why, r["why"])

    def test_the_run_keeps_a_miss_and_the_page_shows_it_failed(self):
        def missed(s):
            yield {"state": pp.PROVEN, "why": ""}
            yield {"state": pp.PROVEN, "why": "all well"}
        drills = tuple(d._replace(plant=missed) if d.key == "lost_card" else
                       d._replace(plant=lambda s, d=d: iter([{"state": pp.PROVEN, "why": ""},
                                                             {"state": pp.FAILED, "why": d.says}]))
                       for d in pd.DRILLS)
        state = self.root / "runner" / "state"
        with mock.patch.dict(os.environ, {"AGENTM_RUNNER_HOME": str(self.root / "runner")}), \
                mock.patch.object(pd, "DRILLS", drills), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(pd.main(["run"]), 0)
        self.assertIn("FAILED  A lost card", out.getvalue())
        rec = nr.read(state / pp.DRILLS / "latest.json")
        got = {d["key"]: d["state"] for d in pp.drills(pp.Evidence(now=rec["at"] + 60, state=state))}
        self.assertEqual(got.pop("lost_card"), pp.FAILED)
        self.assertEqual(set(got.values()), {pp.PROVEN})

    def test_one_run_by_hand_keeps_nothing(self):
        with mock.patch.dict(os.environ, {"AGENTM_RUNNER_HOME": str(self.root / "runner")}), \
                contextlib.redirect_stdout(io.StringIO()):
            pd.main(["run", "--only", "missed_night"])
        self.assertFalse((self.root / "runner").exists())


class TheScratchCopy(Case):
    def test_it_passes_on_no_live_setting_and_no_way_to_a_model(self):
        s = pd.Scratch(self.root / "s")
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "x", "CLAUDE_CODE_OAUTH_TOKEN": "x",
                                          "MEMORY_VAULT_PATH": "x", "AGENTM_HOME": "x"}):
            env = s.env()
        for k in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "MEMORY_VAULT_PATH", "AGENTM_HOME"):
            self.assertNotIn(k, env)
        self.assertEqual(env["ANTHROPIC_BASE_URL"], pd.CLOSED_PORT)
        for k, v in env.items():
            self.assertNotIn(str(self.live), v, k)
        self.assertTrue(Path(env["TMPDIR"]).is_dir())
        self.assertIn(s.root, Path(env["TMPDIR"]).parents)
        config = json.loads((s.claude_dir / ".agentm-config.json").read_text(encoding="utf-8"))
        self.assertFalse([k for k in config if "metrics" in k or "email" in k or "mail" in k])

    def test_a_daemon_that_serves_other_notes_stops_the_drill(self):
        s = pd.Scratch(self.root / "s")
        with mock.patch.object(pd.subprocess, "Popen") as popen, \
                mock.patch.object(pd.Scratch, "agentmd", "agentmd"), \
                mock.patch.object(s, "status", return_value={"health": {"x": 1}, "vault": str(self.root / "other")}):
            with self.assertRaisesRegex(pd.CannotDrill, "other notes"):
                s.serve()
            popen.assert_called_once()

    def test_a_program_that_is_not_installed_fails_the_drill(self):
        with mock.patch.object(pd.shutil, "which", return_value=None):
            for key in ("dead_daemon", "lapsed_login", "refused_hook"):
                r = pd.drill(BY_KEY[key])
                self.assertFalse(r["caught"])
                self.assertIn("not installed", r["why"])


if __name__ == "__main__":
    unittest.main()
