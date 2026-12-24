#!/usr/bin/env python3
"""The proof page (agentm task 212, step 10): each row's states, the ageing rule,
the missed run it names, the cap it reports, and what it sends.

Every test builds a machine in a scratch folder; none reads this one."""
from __future__ import annotations

import contextlib
import datetime
import io
import json
import os
import re
import site
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
for p in (_HERE, _HERE / "health"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import proof_drills  # noqa: E402
import proof_page as pp  # noqa: E402

import metrics_push as mp  # noqa: E402  (proof_page puts the skill's scripts on the path)
import spend_ledger  # noqa: E402

nr = pp.nr
DAY = datetime.date(2026, 12, 17)


def local(day_offset: int, hour: int, minute: int = 0) -> float:
    d = DAY + datetime.timedelta(days=day_offset)
    return datetime.datetime(d.year, d.month, d.day, hour, minute).timestamp()


NOW = local(0, 9)          # nine in the morning
NIGHT = "2026-12-16"       # the night that ended today
KEYS = [k for k, _, _ in pp.ROWS]


def iso(epoch: float) -> str:
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Machine:
    """A machine on which everything worked last night. A test breaks one thing."""

    def __init__(self, root: Path):
        self.root, self.state = root, root / "runner" / "state"
        self.memory = root / "vault" / "agent"
        self.transcripts = root / "transcripts"
        for d in (self.memory / "memory", root / "vault" / "projects", root / "vault" / ".obsidian", self.transcripts, root / "prefix"):
            d.mkdir(parents=True)
        self.accept("2026-12-15")
        self.env = {"AGENTM_STATE_DIR": str(root / "engine"), "AGENTM_RUNNER_HOME": str(root / "runner"),
                    "AGENTM_INSTALL_PREFIX": str(root / "prefix"), "AGENTM_CLAUDE_PROJECTS": str(self.transcripts),
                    "MEMORY_ROOT": str(self.memory), "HOME": str(root / "home"), "USERPROFILE": str(root / "home"),
                    # PyYAML may sit in the person's own site-packages, found by HOME.
                    "PYTHONUSERBASE": site.getuserbase() or ""}
        self.status = {"health": {
            "probe": {"recorded": True, "ok": True, "at": iso(local(0, 3))},
            "contract": {"state": "healthy", "refused_captures": 0}, "index": {"fresh": True, "last_at": iso(NOW - 60)}}}
        w = self.write
        w("missed-runs.json", {"checked_through": NOW - 600, "gaps": [],
                               "jobs": {j: {"since": 0, "through": NOW} for j in ("canary", "dream")}})
        w("last-cycle.json", {"at": NOW - 590, "loaded": 2, "refused": [], "outcomes": []})
        for job in ("canary", "dream"):
            self.ran(job, local(0, 3))
        self.canary()
        w(f"{pp.SHAPE}/latest.json", {"at": NOW, "ran": True, "clean": True, "said": "12 notes clean"})
        self.grades()
        w(f"{pp.dreaming_check.CHECK}/{NIGHT}.json", {
            "night": NIGHT, "questions": 3, "changed": 4, "ran": ["dream"], "lost": [],
            "before": {"at": local(0, 2), "answered": ["a", "b"], "problem": ""},
            "after": {"at": local(0, 4), "answered": ["a", "b"], "problem": ""}})
        nr.write(self.memory / "diagnostics" / "health" / "latest_retrieval_gate.json",
                 {"at": iso(local(0, 4)), "verdict": "PASS", "measured": True})
        for i in range(7):
            n = (DAY - datetime.timedelta(days=i)).isoformat()
            nr.write(root / "engine" / "recall-misses" / f"{n}.json",
                     {"night": n, "counts": {"missed": 1, "given_unused": 0, "unknown": 2, "excluded": {}}})
        self.hook("hook_success", 0)
        w("machinery-doctor/latest.json", {"at": local(0, 6), "failing": [],
                                           "summary": {"OK": 5, "WARN": 0, "FAIL": 0, "UNVERIFIED": 0}})

    def write(self, rel: str, data) -> None:
        nr.write(self.state / rel, data)

    def edit(self, rel: str, **more) -> None:
        self.write(rel, {**nr.read(self.state / rel), **more})

    def ran(self, job: str, at: float, **more) -> None:
        self.write(f"{job}.json", {"status": "done", "last_run": at, "last_real_run": at, **more})

    def accept(self, date) -> None:
        (self.root / "prefix" / ".agentm-config.json").write_text(
            json.dumps({"plugins.autonomy.recall_counts_accepted": date, "plugins.obsidian-vault.memory_root": "agent",
                        "plugins.obsidian-vault.vault_path": str(self.root / "vault")}), encoding="utf-8")

    def canary(self, stages=pp.CAPTURE_STAGES[:3] + pp.SEARCH_STAGES + ("removal",), broken="", **more) -> None:
        self.write(f"canary/{NIGHT}.json", {"night": NIGHT, "started": iso(local(0, 3)), "ok": not broken, "stages": [
            {"stage": s, "ok": s != broken, "detail": "it broke" if s == broken else ""} for s in stages], **more})

    def grades(self, new_good=10, stale=0, **more) -> None:
        self.write(f"{pp.card_grades.CHECK}/{NIGHT}.json", {
            "night": NIGHT, "at": local(0, 3), "stopped": "",
            "new": [{"card": f"n{i}.md", "graded": True, "good": i < new_good, "faults": {}} for i in range(10)],
            "older": [{"card": f"o{i}.md", "graded": True, "stale": i < stale, "why": "it moved", "claim": "",
                       "compared_with": ["x.md"]} for i in range(5)], **more})

    def hook(self, kind: str, code: int) -> None:
        (self.transcripts / "s.jsonl").write_text(json.dumps({
            "type": "attachment", "uuid": "u1", "timestamp": iso(local(-1, 12)),
            "attachment": {"type": kind, "hookEvent": "SessionStart", "exitCode": code,
                           "command": "bash /x/hooks/kill-switch/kill-switch.sh"}}) + "\n", encoding="utf-8")
        os.utime(self.transcripts / "s.jsonl", (local(-1, 12), local(-1, 12)))

    def evidence(self, now=NOW) -> pp.Evidence:
        return pp.Evidence(now=now, state=self.state, memory_root=self.memory, ask=lambda: self.status)

    def row(self, key: str, now=NOW) -> dict:
        return pp.row(key, self.evidence(now))

    def page(self, now=NOW) -> dict:
        return pp.build(self.evidence(now))


class Case(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.m = Machine(Path(td.name).resolve())
        env = mock.patch.dict(os.environ, self.m.env)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("AGENTM_RECALL_HISTORY", None)

    def reads(self, key: str, state: str, *says: str, now=NOW) -> dict:
        r = self.m.row(key, now)
        self.assertEqual(r["state"], state, r)
        for s in says:
            self.assertIn(s, r["why"])
        return r


class EveryRowAges(Case):
    """The spec: a row whose evidence is older than its own limit reads STALE."""

    # The daemon answers for now, so what ages on these two rows is what the
    # canary, the self-probe and the gate left; its own answer keeps up.
    def follow(self, now: float) -> None:
        self.m.status["health"]["index"]["last_at"] = iso(now - 60)

    def ages(self, key: str, limit: float) -> None:
        """`limit` is written out in each test: read from the row, a limit that
        was wrong by years would still pass."""
        fresh = self.reads(key, pp.PROVEN)
        self.assertLess(fresh["at"], NOW + 1)
        self.assertEqual(fresh["until"], limit)
        # Nothing new arrives. A minute before its limit the row stands; at the
        # limit it is STALE, and it stays so.
        self.follow(limit - 60)
        self.reads(key, pp.PROVEN, now=limit - 60)
        for later in (limit, limit + 5 * pp.DAY):
            self.follow(later)
            self.reads(key, pp.STALE, now=later)

    def test_jobs_run(self):
        self.ages("jobs", local(1, 10, 50))  # 26 hours after the runner's check at 08:50

    # A night's record stands until the next night's window closes, at six.

    def test_capture(self):
        self.ages("capture", local(1, 6))

    def test_card_quality(self):
        self.ages("card_quality", local(1, 6))

    def test_dreaming(self):
        self.ages("dreaming", local(1, 6))

    def test_search(self):
        self.ages("search", local(1, 6))

    def test_card_shape(self):
        self.ages("card_shape", local(1, 21))  # a day and a half after nine

    def test_recall(self):
        self.ages("recall", local(7, 0))  # seven days after its newest night

    def test_the_self_probe_and_the_gate_have_limits_of_their_own(self):
        # Last night's canary is good, so these alone age.
        probe, gate = self.m.status["health"]["probe"], self.m.memory / "diagnostics" / "health" / "latest_retrieval_gate.json"
        for hours, state in ((47, pp.PROVEN), (49, pp.STALE)):
            probe["at"] = iso(NOW - hours * 3600)
            self.reads("capture", state)
        for hours, state in ((35, pp.PROVEN), (37, pp.STALE)):
            nr.write(gate, {"at": iso(NOW - hours * 3600), "verdict": "PASS", "measured": True})
            self.reads("search", state)

    def test_evidence_from_a_clock_that_was_wrong_proves_nothing(self):
        ahead = NOW + 400 * pp.DAY
        self.m.edit("missed-runs.json", checked_through=ahead)
        self.m.status["health"]["probe"]["at"] = iso(ahead)
        nr.write(self.m.memory / "diagnostics" / "health" / "latest_retrieval_gate.json",
                 {"at": iso(ahead), "verdict": "PASS", "measured": True})
        self.m.write(f"{pp.DRILLS}/latest.json", {"at": ahead, "drills": [
            {"key": d.key, "caught": True, "why": ""} for d in proof_drills.DRILLS]})
        for key in ("jobs", "capture", "search"):
            self.assertIsNone(self.reads(key, pp.STALE, "still to come")["until"])
        self.assertEqual({d["state"] for d in self.m.page()["drills"]}, {pp.STALE})

    def test_crickets(self):
        # The row moves on to a new day at midnight, which then has no use in it.
        fresh = self.reads("crickets", pp.PROVEN)
        self.assertEqual(pp.when(fresh["at"]), "2026-12-16")
        r = self.reads("crickets", pp.STALE, "last used on 2026-12-16", now=local(1, 9))
        self.assertEqual(r["at"], fresh["at"])
        # And a page nobody rebuilt since stops showing the old day as proof.
        self.assertEqual(pp.aged(fresh, fresh["until"])["state"], pp.STALE)
        self.assertEqual(fresh["until"], local(1, 12))  # a day and a half after the day ended

    def test_a_red_that_nobody_renewed_goes_stale_too(self):
        self.m.grades(stale=1)
        r = self.reads("card_quality", pp.FAILED)
        self.reads("card_quality", pp.STALE, now=r["until"])

    def test_there_is_a_test_here_for_every_row(self):
        for key in KEYS:
            name = "test_jobs_run" if key == "jobs" else f"test_{key}"
            self.assertTrue(hasattr(self, name), f"no ageing test for {key}")


class OnAMachineThatHasNothing(unittest.TestCase):
    def test_no_row_reads_proven(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = {"AGENTM_STATE_DIR": str(root / "e"), "AGENTM_INSTALL_PREFIX": str(root / "p"),
                   "AGENTM_CLAUDE_PROJECTS": str(root / "t"), "MEMORY_ROOT": str(root / "m"), "HOME": td}

            def nobody():
                raise OSError("no daemon")
            with mock.patch.dict(os.environ, env):
                page = pp.build(pp.Evidence(now=NOW, state=root / "s", memory_root=root / "m", ask=nobody))
        self.assertEqual({r["key"]: r["state"] for r in page["rows"]}, {
            "jobs": pp.STALE, "capture": pp.FAILED, "card_shape": pp.STALE, "card_quality": pp.STALE,
            "dreaming": pp.STALE, "search": pp.FAILED, "recall": pp.STALE, "crickets": pp.FAILED})
        self.assertEqual({d["state"] for d in page["drills"]}, {pp.STALE})
        self.assertIsNone(page["missed"])
        pp.render(page)

    def test_a_row_that_breaks_reads_failed(self):
        def broken(ev):
            raise RuntimeError("boom")
        with mock.patch.object(pp, "ROWS", (("jobs", "Jobs run", broken),)):
            r = pp.row("jobs", pp.Evidence(now=NOW, state=Path("/nowhere"), memory_root=Path("/nowhere")))
        self.assertEqual((r["state"], r["until"]), (pp.FAILED, NOW + pp.AWAKE_LIMIT))


class JobsRun(Case):
    def gap(self, job="canary", due=local(0, 2), noticed=local(0, 8), why="no-cycle") -> None:
        self.m.edit("missed-runs.json", gaps=[{"job": job, "due_at": due, "noticed_at": noticed,
                                               "deadline": noticed, "why": why}])

    def test_a_missed_night_names_the_job(self):
        self.m.ran("canary", local(-1, 3))
        self.gap()
        self.reads("jobs", pp.FAILED, "missed: canary on 2026-12-17", "off or asleep")
        page = self.m.page()
        self.assertEqual([g["job"] for g in page["missed"]], ["canary"])
        self.assertIn('<li><b>canary</b> <span class="due">due 17 Dec, 02:00, not run since</span>', pp.render(page))
        self.assertEqual(pp.numbers(page)["missed_at_canary"], int(local(0, 2)))

    def test_a_skipped_job_says_the_runner_was_up(self):
        self.gap(why="skipped")
        self.reads("jobs", pp.FAILED, "canary", "the runner was up and did not run it")

    def test_it_shows_for_a_day_after_the_job_ran_again_and_is_named_for_a_week(self):
        self.gap()
        self.m.ran("canary", local(0, 8, 30))
        self.reads("jobs", pp.FAILED, "canary")
        later = local(1, 8, 1)
        self.m.edit("missed-runs.json", checked_through=later)
        self.reads("jobs", pp.PROVEN, "run since: canary on 2026-12-17", now=later)
        week = local(8, 9)
        self.m.edit("missed-runs.json", checked_through=week)
        self.assertNotIn("canary", self.reads("jobs", pp.PROVEN, now=week)["why"])

    def test_a_job_that_never_ran_again_stays_red_past_the_week(self):
        self.m.ran("canary", local(-1, 3))
        self.gap()
        now = local(20, 9)
        self.m.edit("missed-runs.json", checked_through=now)
        self.reads("jobs", pp.FAILED, "canary", now=now)

    def test_a_job_turned_off_since_stops_being_owed(self):
        self.m.ran("canary", local(-3, 3))
        self.gap(due=local(-2, 2), noticed=local(-2, 8))
        self.m.edit("missed-runs.json", jobs={"dream": {"since": 0, "through": NOW}})
        self.reads("jobs", pp.PROVEN)

    def test_a_job_that_has_never_run_is_named(self):
        (self.m.state / "canary.json").unlink()
        jobs = self.m.state.parent / "jobs"
        jobs.mkdir()
        (jobs / "canary.yaml").write_text("schedule: daily\nlookback: 20h\ncommand: x\n", encoding="utf-8")
        def since(at):
            self.m.edit("missed-runs.json", jobs={j: {"since": at, "through": NOW} for j in ("canary", "dream")})
        since(local(-1, 9, 30))
        self.reads("jobs", pp.PROVEN)
        since(local(-3, 9))
        self.reads("jobs", pp.FAILED, "canary has never run since it was switched on (2026-12-14)")
        # Skipped by the runner every night, it has still never run.
        self.m.write("canary.json", {"status": "missed", "last_run": NOW - 60, "last_real_run": None})
        self.reads("jobs", pp.FAILED, "canary has never run")

    def test_the_missed_run_check_that_stopped_working(self):
        # The runner still cycles, so only its check for missed runs is old.
        self.m.edit("missed-runs.json", checked_through=local(-10, 9))
        self.reads("jobs", pp.STALE)
        self.m.edit("missed-runs.json", checked_through=NOW - 600)
        self.m.edit("last-cycle.json", missed_error="could not check for missed runs: boom")
        self.reads("jobs", pp.FAILED, "could not check for missed runs: boom")

    def test_no_job_switched_on_is_not_every_job_ran(self):
        self.m.edit("missed-runs.json", jobs={})
        self.reads("jobs", pp.STALE, "no job is switched on")

    def test_a_marker_or_cycle_record_that_cannot_be_read(self):
        for name, says in (("canary.json", "the record of canary's last run can't be read"),
                           ("last-cycle.json", "record of its last cycle can't be read")):
            good = (self.m.state / name).read_text(encoding="utf-8")
            (self.m.state / name).write_text("{", encoding="utf-8")
            self.reads("jobs", pp.FAILED, says)
            (self.m.state / name).write_text(good, encoding="utf-8")
        (self.m.state / "last-cycle.json").unlink()
        self.reads("jobs", pp.STALE, "not finished a cycle")

    def test_a_failed_a_stopped_and_a_refused_job(self):
        self.m.ran("dream", local(0, 3), failed=True)
        self.reads("jobs", pp.FAILED, "dream failed on its last run")
        self.m.write("dream.watchdog.json", {"rung": "stop", "consecutive_failures": 9})
        self.reads("jobs", pp.FAILED, "dream is stopped")
        self.m.edit("last-cycle.json", refused=[{"file": "odd.yaml", "reason": "no command"}])
        self.reads("jobs", pp.FAILED, "odd.yaml is refused: no command")

    def test_a_check_that_found_something_is_not_a_broken_job(self):
        self.m.ran("canary", local(0, 3), failed=True)
        self.reads("jobs", pp.PROVEN)

    def test_a_record_that_cannot_be_read_is_not_a_clean_week(self):
        for bad in ("{", json.dumps({"checked_through": NOW, "gaps": "none", "jobs": {}}),
                    json.dumps({"checked_through": NOW, "gaps": [{"job": 3}], "jobs": {}})):
            (self.m.state / "missed-runs.json").write_text(bad, encoding="utf-8")
            self.reads("jobs", pp.FAILED, "can't be read")


class CaptureAndSearch(Case):
    def test_a_dead_daemon_fails_both(self):
        def dead():
            raise OSError("refused")
        ev = pp.Evidence(now=NOW, state=self.m.state, memory_root=self.m.memory, ask=dead)
        for key in ("capture", "search"):
            r = pp.row(key, ev)
            self.assertEqual((r["state"], "does not answer" in r["why"]), (pp.FAILED, True), r)

    def test_a_canary_record_from_another_night_is_not_last_nights(self):
        self.m.canary(night="2026-01-01")
        for key in ("capture", "search"):
            self.reads(key, pp.FAILED, "can't be read")

    def test_each_reads_its_own_stages_of_the_canary(self):
        self.m.canary(broken="card", stages=("session", "trace", "card", "removal"))
        self.reads("capture", pp.FAILED, "stopped at its card stage: it broke")
        self.reads("search", pp.STALE, "before it reached index")
        self.m.canary(broken="ask")
        self.reads("capture", pp.PROVEN)
        self.reads("search", pp.FAILED, "stopped at its ask stage")

    def test_a_night_with_no_canary_is_not_covered_by_the_night_before(self):
        (self.m.state / "canary" / f"{NIGHT}.json").rename(self.m.state / "canary" / "2026-12-15.json")
        for key in ("capture", "search"):
            self.reads(key, pp.STALE, "no canary ran on the night of 2026-12-16; the newest is 2026-12-15")

    def test_what_fails_capture(self):
        self.m.status["health"]["contract"]["refused_captures"] = 2
        self.reads("capture", pp.FAILED, "2 capture(s) refused")
        for contract, says in (({"state": "broken", "refused_captures": 0}, "has stopped filing"),
                               ({}, "does not say whether it can file")):
            self.m.status["health"]["contract"] = contract
            self.reads("capture", pp.FAILED, says)
        self.m.status["health"]["contract"] = {"state": "default", "refused_captures": 0}
        self.reads("capture", pp.PROVEN)
        self.m.status["health"]["probe"]["ok"] = False
        self.reads("capture", pp.FAILED, "could not find it again")
        self.m.status["health"]["probe"] = {"recorded": False}
        self.reads("capture", pp.STALE, "not tested itself")

    def test_what_fails_search(self):
        gate = self.m.memory / "diagnostics" / "health" / "latest_retrieval_gate.json"
        for rec, state in (({"verdict": "FAIL", "measured": True}, pp.FAILED),
                           ({"verdict": "SKIP", "measured": False}, pp.STALE),
                           ({"verdict": "PASS", "measured": False}, pp.STALE)):
            nr.write(gate, {"at": iso(local(0, 4)), **rec})
            self.reads("search", state, "the retrieval gate")
        gate.unlink()
        self.reads("search", pp.STALE, "kept no result")

    def test_a_stale_index_fails_search_whatever_else_passed(self):
        self.m.status["health"]["index"] = {"fresh": False, "last_at": iso(local(0, 1))}
        r = self.reads("search", pp.FAILED, "the index is stale", "2026-12-17 01:00")
        self.assertEqual(r["at"], local(0, 1))

    def test_a_card_a_real_session_would_have_missed_is_said(self):
        self.m.canary(ask_needed_longer=True)
        self.reads("search", pp.PROVEN, "a real session would have missed it")


class CardShape(Case):
    def check(self, code, out="", err="") -> dict:
        ev = self.m.evidence()
        pp.check_shape(ev, run=lambda argv, **kw: subprocess.CompletedProcess(argv, code, out, err))
        return pp.row("card_shape", ev)

    def test_only_a_count_of_clean_notes_is_a_pass(self):
        r = self.check(0, "check-vault-frontmatter: 4475 notes clean (/Users/x/Vault)\n  scope: a 1\n")
        self.assertEqual((r["state"], r["why"]), (pp.PROVEN, "every note's properties can be read: 4475 notes clean"))
        for code, out in ((0, "check-vault-frontmatter: no vault configured — skipping"), (0, ""), (2, "")):
            self.assertEqual(self.check(code, out)["state"], pp.FAILED, out)

    def test_a_bad_note_fails_and_no_path_is_kept(self):
        r = self.check(1, "", "check-vault-frontmatter: 2 violation(s) across 9 notes in /Users/x/Vault\n")
        self.assertEqual(r["state"], pp.FAILED)
        self.assertTrue(r["why"].endswith("2 violation(s) across 9 notes"), r["why"])

    def test_a_check_that_cannot_run_fails(self):
        def boom(argv, **kw):
            raise subprocess.TimeoutExpired(argv, 1)
        ev = self.m.evidence()
        pp.check_shape(ev, run=boom)
        self.assertIn("could not be run", pp.row("card_shape", ev)["why"])

    def test_the_real_check_passes_and_fails_a_real_note(self):
        ev = self.m.evidence()
        pp.check_shape(ev)  # a vault with no note in it
        self.reads("card_shape", pp.STALE, "no notes to read")
        note = self.m.memory / "memory" / "a.md"
        note.write_text("---\ntitle: fine\n---\n\nBody.\n", encoding="utf-8")
        ev = self.m.evidence()
        self.assertTrue(pp.check_shape(ev)["clean"], nr.read(self.m.state / pp.SHAPE / "latest.json"))
        note.write_text("---\ntitle: not: fine\n---\n\nBody.\n", encoding="utf-8")
        self.assertFalse(pp.check_shape(ev)["clean"])


class CardQuality(Case):
    def test_the_score_comes_with_its_date_and_sample(self):
        self.m.grades(new_good=9)
        r = self.reads("card_quality", pp.PROVEN, "9 of 10 new cards good", "5 of 5 older cards still true",
                       "sample 10 and 5", "graded 2026-12-17 03:00")
        got = pp.numbers({"rows": [r], "drills": [], "missed": [], "spending": {"stops": [], "nights": [], "problem": ""}})
        self.assertEqual([got[k] for k in ("cards_new_good", "cards_new_graded", "cards_older_true",
                                           "cards_older_graded")], [9, 10, 5, 5])

    def test_an_older_score_is_never_shown_as_current(self):
        for now in (local(1, 9), self.m.row("card_quality")["until"]):
            r = self.reads("card_quality", pp.STALE, now=now)
            self.assertIsNone(r["score"])
            self.assertNotIn("10 of 10", r["why"])
            page = self.m.page(now)
            self.assertFalse([k for k in pp.numbers(page) if k.startswith("cards_")])

    def test_a_lapsed_login_is_named(self):
        lines = [{"card": f"n{i}.md", "graded": False, "why_not": w} for i, w in enumerate(
            ("the call failed: Not logged in · Please run /login", "it was not reached"))]
        self.m.grades(new=lines, older=[], stopped="stopped: no price for a call tonight")
        r = self.reads("card_quality", pp.FAILED, "the Claude login has lapsed")
        self.assertNotIn("0 of 0", r["why"])
        self.assertIsNone(r["score"])


class DreamingRecallCrickets(Case):
    def test_a_lost_answer_fails_and_is_counted(self):
        rel = f"{pp.dreaming_check.CHECK}/{NIGHT}.json"
        self.m.edit(rel, after={"at": local(0, 4), "answered": ["a"], "problem": ""},
                    lost=[{"id": "b", "still_in_a_card": False}])
        self.reads("dreaming", pp.FAILED, "lost 1 of 2 answers: b")
        self.assertEqual(pp.numbers(self.m.page())["dreaming_lost"], 1)

    def test_recall_stays_unchecked_until_the_counts_are_accepted(self):
        self.reads("recall", pp.PROVEN, "7 missed, 0 given but unused, 14 unknown")
        self.m.accept("")
        r = self.reads("recall", pp.UNCHECKED, "2026-12-11 to 2026-12-17", "recall_counts_accepted")
        self.reads("recall", pp.STALE, now=r["until"])

    def test_a_hook_that_failed_and_a_doctor_that_stopped(self):
        self.m.hook("hook_non_blocking_error", 127)
        self.reads("crickets", pp.FAILED, "1 hook run, 1 failed, 0 refused", "exit 127")
        self.m.hook("hook_blocking_error", 2)
        self.reads("crickets", pp.PROVEN, "1 refused")
        (self.m.state / "machinery-doctor" / "latest.json").unlink()
        self.reads("crickets", pp.STALE, "doctor")


class TheCap(Case):
    def test_a_cap_of_one_cent_stops_the_checks_and_the_page_says_so(self):
        # The real ledger, asked as a check asks it.
        now = local(0, 3)
        ledger = spend_ledger.Ledger(self.m.state, cap=0.01, clock=lambda: now)
        with self.assertRaises(spend_ledger.Stopped):
            ledger.ask("card-grades", 0.25, model="sonnet")
        page = self.m.page()
        self.assertIn("The spending cap stopped card-grades on the night of 2026-12-16.", pp.cap_words(page["spending"]))
        self.assertIn("of $0.01 on 16 Dec", pp.render(page))
        self.assertEqual((pp.numbers(page)["checks_stopped"], pp.numbers(page)["checks_cap_usd"]), (1, 0.01))

    def test_each_stop_is_on_its_own_night(self):
        sp = {"problem": "", "nights": [], "stops": [{"night": n, "check": c, "why": "the cap"}
                                                     for n, c in (("2026-12-16", "canary"), ("2026-12-17", "field-brief"))]}
        self.assertIn("stopped canary on the night of 2026-12-16, and field-brief on the night of 2026-12-17.", pp.cap_words(sp))

    def test_a_night_under_the_cap_says_nothing(self):
        self.assertEqual(pp.cap_words(self.m.page()["spending"]), "")

    def test_a_ledger_that_cannot_be_read_is_said(self):
        for bad in ("{", json.dumps({"nights": {NIGHT: {"spent_usd": "a"}}})):
            (self.m.state / spend_ledger.LEDGER_NAME).write_text(bad, encoding="utf-8")
            page = self.m.page()
            self.assertIn("can't be read", pp.cap_words(page["spending"]))
            self.assertNotIn("checks_stopped", pp.numbers(page))  # not known is not 0


class Drills(Case):
    def keep(self, at=NOW - 60, **caught) -> None:
        self.m.write(f"{pp.DRILLS}/latest.json", {"at": at, "drills": [
            {"key": d.key, "caught": caught.get(d.key, True), "why": "the row turned FAILED"} for d in proof_drills.DRILLS]})

    def test_a_missed_drill_is_failed_on_the_page_and_as_a_number(self):
        self.keep(stale_index=False)
        page = self.m.page()
        self.assertEqual({d["key"]: d["state"] for d in page["drills"]},
                         {d.key: pp.FAILED if d.key == "stale_index" else pp.PROVEN for d in proof_drills.DRILLS})
        got = pp.numbers(page)
        self.assertEqual((got["drill_stale_index_state"], got["drill_dead_daemon_state"], got["drills_at"]),
                         (3, 0, int(NOW - 60)))

    def test_drills_nobody_ran_again_go_stale(self):
        for hours, state in ((9 * 24 - 1, pp.PROVEN), (9 * 24, pp.STALE)):
            self.keep(at=NOW - hours * 3600)
            self.assertEqual({d["state"] for d in self.m.page()["drills"]}, {state})

    def test_a_record_that_cannot_be_read_is_failed(self):
        for bad in ("{", json.dumps({"at": NOW, "drills": 3})):
            self.m.write(f"{pp.DRILLS}/latest.json", {})
            (self.m.state / pp.DRILLS / "latest.json").write_text(bad, encoding="utf-8")
            self.assertEqual({d["state"] for d in self.m.page()["drills"]}, {pp.FAILED})
        self.m.write(f"{pp.DRILLS}/latest.json", {"at": NOW, "drills": [{"key": [], "caught": True}]})
        self.assertEqual({d["state"] for d in self.m.page()["drills"]}, {pp.STALE})

    def test_every_drill_names_a_row_of_the_page(self):
        self.assertLessEqual({d.row for d in proof_drills.DRILLS}, set(KEYS))
        self.assertEqual([d.key for d in proof_drills.DRILLS],
                         ["dead_daemon", "lapsed_login", "missed_night", "lost_card", "stale_index", "refused_hook"])


class OnlyNumbersLeave(Case):
    def test_every_number_is_on_the_list_and_none_says_more(self):
        self.m.edit("missed-runs.json", gaps=[
            {"job": j, "due_at": local(0, 2), "noticed_at": local(0, 8), "why": "no-cycle"}
            for j in ("canary", "a-private-job")])
        page = self.m.page()
        got = pp.numbers(page)
        lines = [mp.line(k, v, int(NOW)) for k, v in got.items()]
        self.assertEqual(len(lines), len(got))
        for key in KEYS:
            self.assertIn(f"proof_{key}_state", got)
            self.assertGreater(got[f"proof_{key}_until"], got[f"proof_{key}_at"])
        self.assertEqual((got["missed_at_canary"], got["missed_other"]), (int(local(0, 2)), 1))
        self.assertNotIn("private", "".join(lines))

    def test_a_missed_run_record_that_cannot_be_read_sends_no_zero(self):
        (self.m.state / "missed-runs.json").write_text("{", encoding="utf-8")
        self.assertNotIn("missed_other", pp.numbers(self.m.page()))

    def test_the_run_sends_them_through_the_pusher(self):
        sent = []
        cfg = {"url": "http://door.invalid:1", "keychain_item": "i"}
        ev = self.m.evidence()
        with contextlib.redirect_stdout(io.StringIO()):
            code = mp.push(pp.numbers(pp.build(ev)), now=NOW, state=self.m.state, cfg=cfg, token=lambda c: "t",
                           post=lambda url, body, token: sent.append(body.decode()) or 204)
        self.assertEqual(code, 0)
        for ln in "".join(sent).splitlines():
            self.assertRegex(ln, r"^agentm [a-z0-9_]+=-?[0-9.e+]+ [0-9]+$")
        self.assertIn(f"agentm proof_dreaming_state=0.0 {int(NOW)}", sent[0])

    def test_with_no_door_nothing_is_queued(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(mp.push({"unfiled": 1}, now=NOW, state=self.m.state, cfg={}), 0)
        self.assertEqual(out.getvalue(), "")
        self.assertFalse((self.m.state / mp.QUEUE_NAME).exists())


class ThePage(Case):
    def test_it_stands_alone_and_goes_stale_by_itself(self):
        page = self.m.page()
        text = pp.render(page)
        self.assertNotRegex(text, r"(?:src|href)=|https?://|@import")
        for r in page["rows"]:
            # Both places a link is drawn: its card, and its stop on the path.
            self.assertIn(f'id="card-{r["key"]}" data-state="PROVEN" data-until="{int(r["until"])}"', text)
            self.assertIn(f'data-stop data-state="PROVEN" data-until="{int(r["until"])}"', text)
        self.assertIn("setInterval(tick", text)

    def test_the_worst_row_is_first_and_text_is_escaped(self):
        self.m.grades(stale=1)
        self.m.edit(f"{pp.card_grades.CHECK}/{NIGHT}.json", older=[
            {"card": "<script>.md", "graded": True, "stale": True, "why": "<mark>", "claim": "", "compared_with": []}])
        text = pp.render(self.m.page())
        first = re.search(r'<article class="card act"[^>]*><header><h3>([^<]+)</h3>', text).group(1)
        self.assertEqual(first, "Card quality")
        self.assertLess(text.index('id="card-card_quality"'), text.index('id="drills"'))
        self.assertIn("&lt;script&gt; is out of date: &lt;mark&gt;", text)
        self.assertNotIn("<mark>", text)
        self.assertEqual(text.count("<script>"), 1)  # the page's own

    def test_a_record_with_an_odd_value_in_it_does_not_stop_the_page(self):
        self.m.edit("missed-runs.json", gaps=[{"job": "canary", "due_at": local(0, 2), "noticed_at": local(0, 8),
                                               "why": ["no"]}])
        self.m.edit("last-cycle.json", refused=[{"file": "od\udcff.yaml", "reason": "no command"}])
        page = self.m.page()
        self.assertEqual([g["why"] for g in page["missed"]], ["it did not run"])
        out = pp.save(page, self.m.state)
        self.assertIn("od?.yaml is refused", out.read_text(encoding="utf-8"))
        (self.m.state / spend_ledger.LEDGER_NAME).write_text("[" * 200_000, encoding="utf-8")
        self.assertIn("can't be read", pp.cap_words(self.m.page()["spending"]))

    def test_run_keeps_the_page_and_its_data(self):
        with mock.patch.object(pp, "check_shape"), mock.patch.object(mp, "push") as push, \
                mock.patch.object(mp, "_agentmd_status", lambda: self.m.status), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(pp.main(["run", "--no-send"]), 0)
            push.assert_not_called()
            self.assertEqual(pp.main(["run"]), 0)
            push.assert_called_once()
        kept = json.loads((self.m.state / pp.PAGE / "latest.json").read_text(encoding="utf-8"))
        self.assertEqual([r["key"] for r in kept["rows"]], KEYS)
        self.assertTrue((self.m.state / pp.PAGE / "index.html").is_file())
        self.assertTrue((self.m.state / pp.PAGE / "view.json").is_file())
        self.assertIn("Jobs run", out.getvalue())


if __name__ == "__main__":
    unittest.main()
