#!/usr/bin/env python3
"""The morning note (agentm-vault plan 04, task 6).

One note a night: what ran, what needs you, the corpus in one line, and spend,
each section left out when it has nothing to say. These tests build a night's
worth of records — the enrichment run record, the binary's report, the Python
cycle's report and findings, the lifecycle journal, the runner's markers — in
a scratch directory, and hold the note to what they say. The seams are tested
through the real readers: the session brief shows the note's first section,
and the email carries the note.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
_SKILL = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
for p in (_SKILL, _HERE / "health", _HERE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import corpus_scorecard  # noqa: E402
import dream  # noqa: E402
import morning_note as mn  # noqa: E402
import session_brief  # noqa: E402
import session_email  # noqa: E402
from runner import manifest  # noqa: E402

# 05:30 local on the morning of 2026-09-12; the night opened at 02:00.
NOW = datetime(2026, 9, 12, 5, 30).timestamp()
TONIGHT = datetime(2026, 9, 12, 3, 10).timestamp()
THREE_DAYS_AGO = datetime(2026, 9, 9, 3, 10).timestamp()


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch).astimezone().isoformat()


def _go_stamp(epoch: float, fraction: str) -> str:
    """An instant the way agentmd's run record writes it. Go's RFC3339Nano
    drops a fraction's trailing zeros, so the fraction runs from one digit to
    nine."""
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") + f".{fraction}Z"


def _run(at: float, **over) -> dict:
    run = {
        "at": _iso(at), "model": "opus", "pass_version": "enrich/2", "considered": 130,
        "enriched": 118, "skipped": 12, "failed": 0, "notes_sent": 118, "model_calls": 236,
        "tokens": 812334, "total_cost_usd": 4.21,
        "usage": {"strong": {"input_tokens": 700000, "cache_creation_input_tokens": 0,
                             "cache_read_input_tokens": 12334, "output_tokens": 100000,
                             "total_cost_usd": 4.21, "calls": 236}},
        "token_lines": {"strong": 1000000, "cheap": 2000000}, "call_guard": 250,
        "verdicts": {"filed_active": 97, "below_floor": 21, "sank": 2,
                     "sank_notes": ["memory/semantic/old-a.md", "memory/semantic/old-b.md"]},
    }
    run.update(over)
    return run


def _crystallize_run(at: float, **over) -> dict:
    run = {
        "at": _iso(at), "job": "crystallize", "model": "opus", "tier": "strong",
        "why": "pinned to the strong tier without audit", "sources": 412,
        "clusters": 2, "considered": 2, "model_calls": 2, "tokens": 48000,
        "total_cost_usd": 1.40,
        "usage": {"strong": {"input_tokens": 40000, "cache_creation_input_tokens": 0,
                             "cache_read_input_tokens": 9000, "output_tokens": 8000,
                             "total_cost_usd": 1.40, "calls": 2}},
        "by_job": {"crystallize": {"input_tokens": 40000,
                                   "cache_creation_input_tokens": 0,
                                   "cache_read_input_tokens": 9000,
                                   "output_tokens": 8000, "total_cost_usd": 1.40, "calls": 2}},
        "lessons": [{"rel": "memory/crystallized/worktree-guard.md",
                     "subject": "worktree-guard",
                     "title": "A worktree guard refuses what it cannot verify",
                     "why": "Three tasks hit it.",
                     "consolidated_from": ["a", "b", "c"],
                     "stamped": ["memory/semantic/a.md"]}],
    }
    run.update(over)
    return run


def _report() -> dict:
    return {
        "run_id": "tonight-apply-pass", "mode": "apply", "outcome": "applied",
        "decision": {"due": True, "reason": "due"},
        "plan": {"demoted": [{"rel": "memory/semantic/quiet.md", "days": 400}], "revived": [],
                 "archive_candidates": [{"rel": "memory/semantic/ancient.md", "days": 1900}],
                 "archived": [{"rel": "memory/semantic/ancient.md", "days": 1900}],
                 "sinking_within_30_days": [{"rel": "memory/semantic/nearly.md", "days": 355}],
                 "archiving_within_30_days": [{"rel": "memory/semantic/soon.md", "days": 1815}],
                 "skipped_by_cap": 0, "considered": 700},
        "facet": {"rel": "../calendar/2026/2026-09-12-dreaming.md", "acts": 3},
        "copies": {"families": [{"canonical": "a"}], "deferred": 0},
        "refile": {"moves": [], "unflags": [], "blocked": []},
        "promote": {"promotions": [{"rel": "memory/semantic/candidate-x.md"}], "existing": []},
        "calendar": {"written": [], "refreshed": 10},
        "mocs": {"pages": [{"rel": "memory/mocs/fix.md", "changed": True},
                           {"rel": "memory/mocs/idea.md", "changed": False}]},
        "dates": {"glossed": [], "aging": 216},
    }


def _card(vault: Path, slug: str, *, status="active", enriched_at=None) -> None:
    d = vault / "memory" / "semantic"
    d.mkdir(parents=True, exist_ok=True)
    fm = [f"title: {slug.replace('-', ' ')}", "type: preference", f"status: {status}",
          f"slug: {slug}", "captured: 2026-09-04T10:00:00Z"]
    if status == "unfiled":
        fm.append("filing_confidence: low")
    if enriched_at:
        fm.append(f"enriched_at: {enriched_at}")
    (d / f"{slug}.md").write_text("---\n" + "\n".join(fm) + "\n---\n\nA body.\n", encoding="utf-8")


def _ask_fine(args):
    if args[0] == "status":
        return {"health": {"queue": {"unfiled": 42, "oldest_age": "7d19h"}}}
    return {"current": 12, "eligible": 181}


def _ask_down(_args):
    raise corpus_scorecard.DaemonUnavailable("agentmd is not on PATH")


class _Night(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="morning-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.vault = self.root / "agent"
        (self.vault / "memory" / "semantic").mkdir(parents=True)
        self.engine = self.root / "state"
        (self.engine / "dreaming").mkdir(parents=True)
        self.runner = self.root / "runner"
        self.runner.mkdir()
        self.rollup = self.root / "rollup.db"
        # The quota report reads crickets' snapshots from a fixed path: keep it scratch.
        self.snaps = self.root / "rate-limits.jsonl"
        env = mock.patch.dict(os.environ, {"AGENTM_RATE_LIMITS_LOG": str(self.snaps),
                                           "AGENTM_INSTALL_PREFIX": str(self.root / "prefix")})
        env.start()
        self.addCleanup(env.stop)

    # ── the night's records ──
    def runs(self, *runs):
        (self.engine / "enrich-runs.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in runs), encoding="utf-8")

    def crystallize(self, *runs):
        (self.engine / "crystallize-runs.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in runs), encoding="utf-8")

    def binary(self, at=TONIGHT, report=None):
        p = self.engine / "dreaming" / "last-report.json"
        p.write_text(json.dumps(report or _report()), encoding="utf-8")
        os.utime(p, (at, at))

    def python(self, at=TONIGHT, **over):
        cycle = {"run_id": "r", "at": at, "storage_rules_ok": True, "entries": 190,
                 "lint": {"orphan_count": 4, "contradiction_count": 0, "repairable_count": 1},
                 "possible_twins": 1, "same_key": 0, "proposed_facets": 1}
        cycle.update(over)
        (self.engine / "dreaming" / "python-cycle.json").write_text(json.dumps(cycle), encoding="utf-8")

    def findings(self, twins=1, facets=1):
        (self.engine / "dreaming" / "review-proposals.json").write_text(json.dumps({
            "run_id": "r", "at": TONIGHT,
            "twins": [{"a": f"memory/semantic/t{i}-a.md", "b": f"memory/semantic/t{i}-b.md",
                       "similarity": 0.95} for i in range(twins)],
            "same_key": [],
            "facets": [{"label": "garden", "days": 3} for _ in range(facets)],
        }), encoding="utf-8")

    def marker(self, job, at=TONIGHT):
        (self.runner / f"{job}.json").write_text(json.dumps(
            {"status": "done", "last_run": at, "last_real_run": at, "last_cost_usd": 0.0}), encoding="utf-8")

    def last_cycle(self, *outcomes, at=TONIGHT):
        (self.runner / "last-cycle.json").write_text(
            json.dumps({"at": at, "outcomes": list(outcomes)}), encoding="utf-8")

    def journal(self, *entries):
        (self.engine / "lifecycle-journal.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")

    def sessions(self, cost, events, at=NOW - 3600):
        conn = sqlite3.connect(self.rollup)
        conn.execute("CREATE TABLE by_window (window_start TEXT, cost_usd REAL, event_count INTEGER)")
        conn.execute("INSERT INTO by_window VALUES (?, ?, ?)",
                     (datetime.fromtimestamp(at, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), cost, events))
        conn.commit()
        conn.close()

    def full_night(self):
        older = {"strong": {"input_tokens": 400000, "cache_creation_input_tokens": 0,
                            "cache_read_input_tokens": 50000, "output_tokens": 50000,
                            "total_cost_usd": 2.0, "calls": 100}}
        self.runs(_run(THREE_DAYS_AGO, tokens=500000, total_cost_usd=2.0, usage=older), _run(TONIGHT))
        self.binary()
        self.python()
        self.findings()
        for job in ("dreaming", "dream", "corpus-scorecard"):
            self.marker(job)
        self.journal({"ts": "2026-09-11T03:20:00+00:00", "rel": "memory/semantic/quiet.md",
                      "from": "active", "to": "dormant", "actor": "agentmdream"})
        _card(self.vault, "judged-once", status="unfiled", enriched_at="2026-09-12T03:12:00Z")
        _card(self.vault, "never-judged", status="unfiled")
        health = self.vault / "diagnostics" / "health"
        health.mkdir(parents=True)
        (health / "2026-09-12-health-scorecard.md").write_text("# scorecard\n", encoding="utf-8")
        os.utime(health / "2026-09-12-health-scorecard.md", (TONIGHT, TONIGHT))
        self.sessions(1.5, 7)

    def build(self, ask=_ask_fine):
        page, history, head = mn.build(self.vault, now=NOW, engine_dir=self.engine,
                                       runner_dir=self.runner, rollup=self.rollup, ask=ask)
        return page.read_text(encoding="utf-8"), page, history, head


class TheEventWatchersLine(_Night):
    """What `agentmwatch` couldn't do for a day, and why (crickets task 123)."""

    def lines(self, now=NOW, checked=3600, **troubles):
        def stamp(ago):
            return datetime.fromtimestamp(now - ago, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        status = {"last_check": stamp(checked)}
        for key, (ago, why) in troubles.items():
            status[key] = {"since": stamp(ago), "last": stamp(checked), "why": why}
        home = self.root / "watch"
        home.mkdir(exist_ok=True)
        (home / "state.json").write_text(json.dumps({"status": status}), encoding="utf-8")
        page, _, _ = mn.build(self.vault, now=now, engine_dir=self.engine, runner_dir=self.runner,
                              rollup=self.rollup, ask=_ask_fine, watch_dir=home)
        return [ln for ln in page.read_text(encoding="utf-8").splitlines() if "event watcher" in ln]

    def test_a_day_without_github_is_said_with_when_and_why(self):
        self.assertEqual(self.lines(cannot_read_github=(86400, "gh isn't signed in.")),
                         ["- **The event watcher hasn't been able to read GitHub since "
                          "Friday 11 September at 05:30:** gh isn't signed in."])

    def test_a_day_without_starting_a_session_is_said_too(self):
        (line,) = self.lines(cannot_start_sessions=(90000, "the Claude app\nisn't open"))
        self.assertIn("start or wake a session since Friday 11 September", line)
        self.assertTrue(line.endswith("the Claude app isn't open."), line)

    def test_a_blank_or_long_reason_still_ends_as_a_sentence(self):
        for why, end in (("  \n ", ":** it left no reason."), ("a" * 299 + ". More.", "aa."), ("a" * 298 + ". More.", "aa.")):
            (line,) = self.lines(cannot_read_github=(86400, why))
            self.assertTrue(line.endswith(end), line)

    def test_less_than_a_day_is_not_said(self):
        self.assertEqual(self.lines(cannot_read_github=(86000, "x"), cannot_start_sessions=(7200, "x")), [])

    def test_sessions_it_could_not_read_are_said_the_next_morning(self):
        (line,) = self.lines(cannot_read_sessions=(7200, "a saved session has a form it doesn't know"))
        self.assertIn("couldn't look for the session that has a pull request", line)

    def test_a_watcher_that_stopped_checking_is_not_quoted_for_ever(self):
        self.assertEqual(self.lines(checked=3 * 86400, cannot_read_github=(5 * 86400, "x")), [])

    def test_no_watcher_or_a_damaged_file_says_nothing(self):
        for text in (None, "", "[]", "{}", '{"status": 3}', '{"status": {"last_check": "x"}}',
                     '{"status": {"last_check": 1789200000, "cannot_read_github": "x"}}'):
            home = self.root / "watch"
            home.mkdir(exist_ok=True)
            if text is not None:
                (home / "state.json").write_text(text, encoding="utf-8")
            page, _, _ = mn.build(self.vault, now=NOW, engine_dir=self.engine, runner_dir=self.runner,
                                  rollup=self.rollup, ask=_ask_fine, watch_dir=home)
            self.assertNotIn("event watcher", page.read_text(encoding="utf-8"), text)

    def test_the_folder_is_the_one_the_watcher_uses(self):
        with mock.patch.dict(os.environ, {"AGENTM_WATCH_HOME": str(self.root / "w")}):
            self.assertEqual(mn.default_watch_dir(), self.root / "w")
        with mock.patch.dict(os.environ):
            os.environ.pop("AGENTM_WATCH_HOME", None)
            self.assertEqual(mn.default_watch_dir(), Path.home() / ".agentm" / "watch")


class TheSpendLine(_Night):
    """The design's ask (session 4's second loose end): the spend section gains
    per-job lines for enrichment deep, enrichment light and crystallize, beside
    the nightly and seven-day totals. The weekly phase's cadence re-audit reads
    its own line after three runs, and one total cannot answer what that phase
    costs while the batch spends on the same nights."""

    def by_job(self):
        return {"classify-unfiled": {"input_tokens": 500000,
                                     "cache_creation_input_tokens": 0,
                                     "cache_read_input_tokens": 10000,
                                     "output_tokens": 80000,
                                     "total_cost_usd": 3.60, "calls": 190},
                "summarize": {"input_tokens": 200000,
                              "cache_creation_input_tokens": 0,
                              "cache_read_input_tokens": 2334,
                              "output_tokens": 20000,
                              "total_cost_usd": 0.61, "calls": 46}}

    def test_the_spend_line_names_each_job(self):
        self.full_night()
        self.runs(_run(TONIGHT, by_job=self.by_job()))
        self.crystallize(_crystallize_run(TONIGHT))
        text, *_ = self.build()

        for want in ("enrichment deep", "enrichment light", "crystallize"):
            self.assertIn(want, text, f"the spend line does not name {want}")
        # The numbers are the job's own, not the night's total.
        self.assertIn("580,000 tokens · 190 call(s) · $3.60", text)
        self.assertIn("48,000 tokens · 2 call(s) · $1.40", text)

    def test_the_restated_rules_pass_names_its_merge_and_its_spend(self):
        # Task 178 step 8: a merge rewrites a rule, so the note names it; the
        # judge's spend joins the per-job lines as "restated rules".
        self.full_night()
        (self.engine / mn.RESTATED_RUNS).write_text(json.dumps({
            "at": datetime.fromtimestamp(TONIGHT, tz=timezone.utc).isoformat(), "job": "fuzzy-merge",
            "shortlisted": 25, "judged": 2, "same": 1, "merged": 1, "model_calls": 2, "tokens": 46000,
            "total_cost_usd": 0.5,
            "by_job": {"fuzzy-merge": {"input_tokens": 40000, "cache_creation_input_tokens": 0,
                                       "cache_read_input_tokens": 70000, "output_tokens": 6000,
                                       "total_cost_usd": 0.5, "calls": 2}},
            "pairs": [{"a": "memory/semantic/never-edit-a-failing-test.md", "b": "memory/semantic/tests-are-sacred.md",
                       "verdict": "same", "merged": True, "survivor": "memory/semantic/tests-are-sacred.md",
                       "folded": "memory/semantic/never-edit-a-failing-test.md"}]}) + "\n", encoding="utf-8")
        text, *_ = self.build()
        self.assertIn("**Restated rules** — 25 pair(s) at or above the line · 2 judged · 1 the same rule · "
                      "1 merged: [[never-edit-a-failing-test]] into [[tests-are-sacred]].", text)
        self.assertIn("restated rules", text.split("## Spend", 1)[1])
        self.assertIn("46,000 tokens · 2 call(s) · $0.50", text)

    def test_the_idea_judge_names_its_cards_and_its_spend(self):
        # Task 192: a new idea in the inbox waits for the operator, so the note
        # names the cards the judge wrote; its spend joins the per-job lines.
        self.full_night()
        (self.engine / mn.IDEA_JUDGE_RUNS).write_text(json.dumps({
            "at": datetime.fromtimestamp(TONIGHT, tz=timezone.utc).isoformat(), "job": "judge-ideas",
            "mode": "apply", "remarks": 7, "judged": 5, "steering": 3, "repeats": 1, "new": 1, "removed": 1,
            "deferred": 0, "written": ["agent/inbox/automate-the-playon-recordings.md"],
            "model_calls": 5, "tokens": 30000, "total_cost_usd": 0.25,
            "by_job": {"judge-ideas": {"input_tokens": 25000, "cache_creation_input_tokens": 0,
                                       "cache_read_input_tokens": 0, "output_tokens": 5000,
                                       "total_cost_usd": 0.25, "calls": 5}}}) + "\n", encoding="utf-8")
        text, *_ = self.build()
        self.assertIn("**Idea judge** — 5 remark(s) judged · 3 steering · 1 repeat(s) · 1 new · "
                      "1 you had removed, dropped without a call: [[automate-the-playon-recordings]].", text)
        self.assertIn("idea judge", text.split("## Spend", 1)[1])

    def test_a_reporting_idea_judge_says_it_wrote_nothing(self):
        self.full_night()
        (self.engine / mn.IDEA_JUDGE_RUNS).write_text(json.dumps({
            "at": datetime.fromtimestamp(TONIGHT, tz=timezone.utc).isoformat(), "job": "judge-ideas",
            "mode": "report", "judged": 2, "steering": 1, "new": 1, "deferred": 3}) + "\n", encoding="utf-8")
        text, *_ = self.build()
        self.assertIn("3 past the cap, for tonight — reporting only, nothing written.", text)

    def test_the_weekly_phase_gets_its_own_line(self):
        self.full_night()
        self.crystallize(_crystallize_run(TONIGHT))
        text, *_ = self.build()
        self.assertIn("The weekly phase: 1 lesson(s) from 2 recurrence(s)", text)

    def test_the_seven_day_total_carries_the_weekly_phase(self):
        self.full_night()
        self.crystallize(_crystallize_run(TONIGHT))
        text, *_ = self.build()
        # The batch's $4.21 tonight + $2.00 three days ago + the phase's $1.40.
        self.assertIn("$7.61", text)

    def test_a_run_written_before_by_job_existed_still_counts_in_the_totals(self):
        """The per-job lines are a finer reading of the same spend, not a second
        accounting of it. A record written before the meter carried job names
        has no `by_job` block, and must not make the night's total disappear."""
        self.full_night()  # _run() carries no by_job
        text, *_ = self.build()
        self.assertIn("$4.21", text)
        self.assertNotIn("enrichment deep", text)

    def test_every_lesson_is_named_where_you_would_argue_with_it(self):
        """The re-audit trigger for this phase is "any crystallized note you
        would not keep", which cannot be read from a count. A lesson never
        decays and nothing ages it out, so the morning it is written is the
        cheapest morning to disagree with it."""
        self.full_night()
        self.crystallize(_crystallize_run(TONIGHT))
        text, *_ = self.build()
        self.assertIn("Lessons this week", text)
        self.assertIn("[[worktree-guard]]", text)

    def test_the_per_job_cost_reads_the_key_the_go_writer_writes(self):
        """The fixtures above once spelled the cost `cost_usd`, the key the
        reader read, so every per-job line printed $0.00 on the live note while
        the tests passed. The key is taken from the writer's own struct tag."""
        import re
        usage = (_HERE.parent / "daemon" / "internal" / "enrich" / "usage.go").read_text(encoding="utf-8")
        key = re.search(r'CostUSD\s+float64\s+`json:"([^"]+)"`', usage).group(1)
        got = mn._by_job([{"by_job": {"fuzzy-merge": {"output_tokens": 10, key: 3.59, "calls": 17}}}])
        self.assertEqual(got["fuzzy-merge"]["cost"], 3.59)


class TheNote(_Night):
    def test_a_night_writes_one_page_and_its_row_in_the_history(self):
        # Task 201: no dated note. The page is rewritten and the morning is a
        # row in the data file beside it.
        self.full_night()
        text, page, history, head = self.build()
        self.assertEqual(page, self.vault / "diagnostics" / "morning" / "latest_morning_note.md")
        self.assertEqual(sorted(p.name for p in page.parent.iterdir()),
                         ["history.jsonl", "latest_morning_note.md"])
        rows = mn.report_history.read_rows(page.parent, mn.HISTORY_REPORT)
        self.assertEqual([r["date"] for r in rows], ["2026-09-12"])
        self.assertEqual(rows[0]["body"], text)
        self.assertEqual(rows[0]["headline"], head)
        self.assertEqual(history, page.parent / "history.jsonl")
        for section in ("## What ran", "## What needs you", "## The corpus", "## Spend"):
            self.assertIn(section, text)

    def test_the_frontmatter_parses_and_carries_the_headline(self):
        self.full_night()
        text, _, _, head = self.build()
        import yaml
        fm = yaml.safe_load(text.split("\n---\n", 1)[0][4:])
        self.assertEqual(fm["kind"], "report")
        self.assertEqual(str(fm["date"]), "2026-09-12")
        self.assertEqual(fm["headline"], head)
        # Seven, not five: the two forward lists and the day's facet joined
        # what needs the operator's eye when the archive candidates left it.
        self.assertEqual(head, "enrichment judged 118 (97 active, 2 sank) · the binary applied · "
                               "1 possible twin(s) · 7 list(s) need you")

    def test_what_ran(self):
        self.full_night()
        text, *_ = self.build()
        self.assertIn("- **Enrichment** — 118 judged · 97 filed active · 21 below the floor · 2 sank · "
                      "236 calls · 800,000 tokens against the line · opus.", text)
        self.assertNotIn("project records", text)
        self.assertIn("- **The dreaming binary** — apply pass, outcome applied; gate: due.", text)
        self.assertIn("| lifecycle | sank 1, revived 0, archive candidates 1, held by cap 0 |", text)
        self.assertIn("| copies | 1 families collapsed, 0 deferred |", text)
        self.assertIn("| promote | 1 new candidates, 0 already carded |", text)
        self.assertIn("| mocs | 1 regenerated of 2 pages |", text)
        self.assertIn("- **The Python cycle** — 1 possible twin(s) · 0 shared key(s) · 1 proposed "
                      "facet(s) · lint 4 orphan(s), 0 contradiction(s), 1 mis-cased link(s) it would repair.", text)
        # Every step ran, so nothing is listed as skipped.
        self.assertNotIn("Did not run", text)

    def test_a_night_that_merged_project_records_counts_them_beside_the_verdicts(self):
        self.full_night()
        self.runs(_run(TONIGHT, verdicts={"filed_active": 97, "below_floor": 21, "sank": 2, "records": 5}))
        text, *_ = self.build()
        self.assertIn("- **Enrichment** — 118 judged · 97 filed active · 21 below the floor · 2 sank · "
                      "5 project records · 236 calls · ", text)

    def test_what_needs_you(self):
        self.full_night()
        text, *_ = self.build()
        self.assertIn("- **Unfiled below the floor** (1): [[judged-once]]", text)
        self.assertNotIn("[[never-judged]]", text)  # awaiting the batch, not you
        self.assertIn("- **Possible twins** (1): [[t0-a]] and [[t0-b]] (95%)", text)
        self.assertIn("- **Proposed facets** (1): `garden` on 3 days", text)
        self.assertIn("- **Sank this week** (1): [[quiet]]", text)
        # The archive candidates used to be listed here as what the operator had
        # to confirm. The night moves them itself now, so what is worth their eye
        # is what is coming — a threshold can be argued with while it is still
        # thirty days off — and the day's facet, which names every move made.
        self.assertNotIn("Archive candidates", text)
        self.assertIn("- **Sinking within 30 days** (1): [[nearly]] (355 days silent)", text)
        self.assertIn("- **Archiving within 30 days** (1): [[soon]] (1,815 days silent)", text)
        self.assertIn("- **What the night did** (3 act(s)): [[2026-09-12-dreaming]]", text)
        self.assertIn("- The full lists: [[needs-review]].", text)

    def test_the_nights_line_counts_what_recall_may_have_missed(self):
        self.full_night()
        report = _report()
        report["facet"].update(acts=0, recall_missed=2)
        self.binary(report=report)
        text, *_ = self.build()
        self.assertIn("- **What the night did** (0 act(s), 2 possible recall miss(es)): [[2026-09-12-dreaming]]", text)

    def test_a_long_list_shows_five_and_counts_the_rest(self):
        self.full_night()
        self.findings(twins=7)
        text, *_ = self.build()
        self.assertIn("- **Possible twins** (7): ", text)
        self.assertIn("[[t4-a]] and [[t4-b]] (95%), and 2 more", text)
        self.assertNotIn("[[t5-a]]", text)

    def test_the_corpus_line(self):
        self.full_night()
        text, *_ = self.build()
        self.assertIn("semantic 2 · procedural 0 · episodic 0 · entities 0 · crystallized 0 · mocs 0 — "
                      "42 awaiting a judgment, the oldest 7d19h — coverage 12 of 181 stamped at this pass — "
                      "[[2026-09-12-health-scorecard]]", text)

    def test_spend(self):
        self.full_night()
        text, *_ = self.build()
        # Counted the way the line counts: 700,000 in + 100,000 out, the
        # 12,334 cached tokens re-read aside, and those shown as processed.
        self.assertIn("- Last night: 800,000 tokens against the line (strong 800,000 of 2,000,000) · "
                      "812,334 processed · 236 calls of the 250-call guard · $4.21", text)
        self.assertIn("- Seven days: 1,250,000 tokens against the line · 1,312,334 processed across "
                      "2 run(s) · $6.21", text)
        self.assertIn("- Sessions, the last day: $1.50 across 7 event(s)", text)

    def _price_notes(self, *rows):
        conn = sqlite3.connect(self.rollup)
        conn.execute("CREATE TABLE price_notes (day TEXT, reason TEXT, model TEXT, cost_usd REAL)")
        conn.executemany("INSERT INTO price_notes VALUES (?, ?, ?, ?)", rows)
        conn.commit()
        conn.close()

    @staticmethod
    def _utc_day(at):
        return datetime.fromtimestamp(at, tz=timezone.utc).strftime("%Y-%m-%d")

    def test_session_spend_says_why_it_stepped_up(self):
        self.full_night()
        today, yesterday = self._utc_day(NOW), self._utc_day(NOW - 86400)
        self._price_notes((yesterday, "priced-later", "claude-new", 2.5), (today, "priced-later", "claude-new", 4.0),
                          (today, "hour-long-cache", "", 0.0),
                          (self._utc_day(NOW - 3 * 86400), "priced-later", "claude-new", 100.0))
        text, *_ = self.build()
        self.assertIn("across 7 event(s)\n"
                      "  - totals step up: $6.50 was first recorded at $0, before its model had a price "
                      "(claude-new $6.50)\n"
                      f"  - totals step up from {today}: hour-long cache writes now count at twice", text)

    def test_no_step_up_is_mentioned_outside_the_last_day_or_on_an_older_rollup(self):
        self.full_night()
        self.assertNotIn("step up", self.build()[0])
        old = self._utc_day(NOW - 3 * 86400)
        self._price_notes((old, "priced-later", "claude-new", 100.0), (old, "hour-long-cache", "", 0.0))
        self.assertNotIn("step up", self.build()[0])

    def test_a_run_three_days_ago_is_not_last_night(self):
        self.runs(_run(THREE_DAYS_AGO))
        text, *_ = self.build()
        self.assertNotIn("**Enrichment**", text)
        self.assertNotIn("Last night:", text)
        self.assertIn("- Seven days: 800,000 tokens against the line · 812,334 processed across 1 run(s)",
                      text)

    def test_a_run_counts_whatever_the_length_of_its_fraction(self):
        # 2026-09-13. agentmd writes `at` as Go's RFC3339Nano, which trims a
        # fraction's trailing zeros, and fromisoformat takes only three digits
        # or six before Python 3.11. The note read 61 judged over two runs and
        # missed a third, with its 4 project records and $3.16.
        merged = _run(TONIGHT + 3600, notes_sent=4, model_calls=4, tokens=40000, total_cost_usd=3.16,
                      verdicts={"records": 4},
                      usage={"strong": {"input_tokens": 30000, "cache_creation_input_tokens": 0,
                                        "cache_read_input_tokens": 0, "output_tokens": 10000}})
        merged["at"] = _go_stamp(TONIGHT + 3600, "80599")
        nano = _run(TONIGHT + 5400, notes_sent=3, model_calls=6, failed=1, tokens=21000, total_cost_usd=0.5,
                    verdicts={"filed_active": 2, "below_floor": 1, "sank": 0},
                    usage={"strong": {"input_tokens": 15000, "cache_creation_input_tokens": 1000,
                                      "cache_read_input_tokens": 0, "output_tokens": 5000}})
        nano["at"] = _go_stamp(TONIGHT + 5400, "805990123")
        self.runs(_run(TONIGHT), merged, nano)
        text, *_, head = self.build()
        self.assertIn("- **Enrichment** — 125 judged · 99 filed active · 22 below the floor · 2 sank · "
                      "4 project records · 246 calls · 861,000 tokens against the line · opus · 1 failed.",
                      text)
        self.assertIn("- Last night: 861,000 tokens against the line (strong 861,000 of 2,000,000) · "
                      "873,334 processed · 246 calls of the 250-call guard · $7.87", text)
        self.assertIn("- Seven days: 861,000 tokens against the line · 873,334 processed across "
                      "3 run(s) · $7.87", text)
        self.assertTrue(head.startswith("enrichment judged 125 (99 active, 2 sank) · "), head)

    def test_a_run_whose_at_will_not_parse_is_still_left_out(self):
        # Only the fraction's length is evened out. A day or an hour that does
        # not exist stays unreadable, even with a fraction that is padded first.
        for stamp in ("not a time", "2026-02-30T10:10:00.80599Z", "2026-09-12T25:10:00.80599Z"):
            with self.subTest(stamp=stamp):
                unreadable = _run(TONIGHT, notes_sent=500, total_cost_usd=99.0)
                unreadable["at"] = stamp
                self.runs(_run(TONIGHT), unreadable)
                text, *_ = self.build()
                self.assertIn("- **Enrichment** — 118 judged · ", text)
                self.assertIn("across 1 run(s) · $4.21", text)

    def test_a_fraction_is_read_to_the_microsecond_whatever_its_length(self):
        # Nine digits are cut to six, not rounded, as fromisoformat itself does
        # from Python 3.11 on.
        def utc(microsecond):
            return datetime(2026, 9, 14, 1, 26, 17, microsecond, tzinfo=timezone.utc).timestamp()

        self.assertEqual(mn._epoch("2026-09-14T01:26:17Z"), utc(0))
        self.assertEqual(mn._epoch("2026-09-14T01:26:17.8Z"), utc(800000))
        self.assertEqual(mn._epoch("2026-09-14T01:26:17.80599Z"), utc(805990))
        self.assertEqual(mn._epoch("2026-09-14T01:26:17.805990999Z"), utc(805990))
        self.assertEqual(mn._epoch("2026-09-13T18:26:17.80599-07:00"), utc(805990))
        self.assertIsNone(mn._epoch("2026-02-30T01:26:17.80599Z"))
        self.assertIsNone(mn._epoch(""))
        self.assertIsNone(mn._epoch(None))

    def test_a_hand_lowered_line_is_not_the_line_the_night_is_held_to(self):
        # A by-hand run may lower its line and guard with flags; the run record
        # carries what it ran under. The note holds the night to the operator's
        # numbers — on 2026-09-11 it printed "of 736,407" and "of the 237-call
        # guard", which read as a fourfold overspend.
        self.runs(_run(TONIGHT, token_lines={"strong": 736407, "cheap": 2000000}, call_guard=237))
        text, *_ = self.build()
        self.assertIn("(strong 800,000 of 2,000,000)", text)
        self.assertIn("of the 250-call guard", text)
        self.assertNotIn("736,407", text)
        self.assertNotIn("237-call", text)

    def test_the_operators_numbers_agree_with_the_enforcing_copy(self):
        import re
        go = (_HERE.parent / "daemon" / "internal" / "enrich" / "usage.go").read_text(encoding="utf-8")
        go += (_HERE.parent / "daemon" / "internal" / "enrich" / "batch.go").read_text(encoding="utf-8")

        def const(name):
            m = re.search(rf"{name}\s+(?:int64\s+|int\s+)?=\s*([\d_]+)", go)
            self.assertIsNotNone(m, f"{name} not found in the Go source")
            return int(m.group(1).replace("_", ""))

        self.assertEqual(mn.OPERATOR_LINES["strong"], const("StrongTokenLine"))
        self.assertEqual(mn.OPERATOR_LINES["cheap"], const("CheapTokenLine"))
        self.assertEqual(mn.CALL_GUARD, const("CallGuard"))

    def test_a_growing_refusal_set_is_not_silent(self):
        """A refused card leaves no stamp, so nothing on disk says it was asked
        about. The note is where a set that is quietly growing becomes visible."""
        self.full_night()
        self.runs(_run(THREE_DAYS_AGO), _run(TONIGHT, refused=17, refusals_open=19))
        text, *_, head = self.build()
        self.assertIn("19 card(s) stand refused at this pass, 17 of them skipped "
                      "free rather than judged again.", text)
        self.assertIn("19 refused", head)

    def test_the_first_night_of_refusals_reads_without_a_saving(self):
        self.full_night()
        self.runs(_run(TONIGHT, refused=0, refusals_open=19))
        text, *_ = self.build()
        self.assertIn("19 card(s) stand refused at this pass.", text)
        self.assertNotIn("skipped free", text)

    def test_the_enrichment_line_says_what_it_judged_by_cause(self):
        """Task 181 step 4: the night takes what it owes by cause, and the line
        says where it went — here the deep-pass backlog, with nothing never
        judged waiting."""
        self.full_night()
        self.runs(_run(TONIGHT, judged_by={"deep pass": 40, "changed": 2},
                       owed={"changed": 2, "deep pass": 456, "judgment": 3}))
        text, *_ = self.build()
        self.assertIn("By cause, judged 2 changed · 40 deep pass; owed at the start "
                      "2 changed · 456 deep pass · 3 older contract.", text)

    def test_an_unchanged_judgment_is_named_as_not_rewritten(self):
        self.full_night()
        verdicts = dict(_run(TONIGHT)["verdicts"], unchanged=31)
        self.runs(_run(TONIGHT, verdicts=verdicts))
        text, *_ = self.build()
        self.assertIn("· 31 unchanged, not rewritten", text)

    def test_a_run_record_without_causes_reads_as_it_did(self):
        self.full_night()
        text, *_ = self.build()
        self.assertNotIn("By cause", text)

    def test_nothing_standing_says_nothing(self):
        """The silence has to mean 'none', not 'nobody counted' — a run record
        written before the refusal record existed carries neither number."""
        self.full_night()
        text, *_, head = self.build()
        self.assertNotIn("stand refused", text)
        self.assertNotIn("refused", head)

    def test_a_budget_stop_is_named(self):
        self.runs(_run(TONIGHT, stopped_by="the call guard (250 calls)"))
        text, *_ = self.build()
        self.assertIn("· opus. Stopped by the call guard (250 calls).", text)

    def test_a_step_that_did_not_run_says_why(self):
        # The account is from a cycle inside tonight's window, so its word is
        # about tonight.
        self.marker("dreaming", at=THREE_DAYS_AGO)
        self.last_cycle({"job": "dreaming", "ran": False, "skipped_reason": "missed-beyond-lookback"},
                        {"job": "dream", "ran": False, "dry_run": True})
        text, *_ = self.build()
        self.assertIn("- Did not run last night: enrichment (not registered) · the dreaming binary "
                      "(missed-beyond-lookback) · the Python cycle (dry run) · the corpus "
                      "scorecard (not registered).", text)

    def test_a_cycle_from_before_the_window_cannot_say_why(self):
        # 2026-09-13. The note runs inside a cycle, and a cycle writes its
        # account only when it ends, so at 02:26 the note read the account of
        # the cycle that started at 01:52, before the window opened, where
        # every night step was outside the window. It gave that as the reason
        # enrichment did not run. The 02:22 cycle it ran in had held the batch
        # at the budget ceiling, and the 02:56 cycle ran it.
        now = datetime(2026, 9, 13, 2, 26, 12).timestamp()
        for job in ("dreaming", "dream", "corpus-scorecard"):
            self.marker(job, at=datetime(2026, 9, 13, 2, 22, 45).timestamp())
        self.marker("enrich-nightly", at=datetime(2026, 9, 12, 2, 23, 25).timestamp())
        self.runs(_run(datetime(2026, 9, 12, 2, 33).timestamp()))
        self.last_cycle(*({"job": job, "ran": False, "skipped_reason": "outside-window 02:00-06:00"}
                          for job, _label in mn.NIGHT_JOBS),
                        at=datetime(2026, 9, 13, 1, 52, 45).timestamp())
        dated, _, head = mn.build(self.vault, now=now, engine_dir=self.engine, runner_dir=self.runner,
                                  rollup=self.rollup, ask=_ask_fine)
        text = dated.read_text(encoding="utf-8")
        self.assertNotIn("outside-window", text)
        self.assertIn("- Did not run last night: enrichment (no reason on record for the night).", text)
        self.assertTrue(head.startswith("enrichment did not run (no reason on record for the night) · "), head)

    def test_a_cycle_after_the_window_cannot_say_why_either(self):
        # Run by hand at 13:00, the note reads a cycle the window had closed on.
        self.marker("enrich-nightly", at=THREE_DAYS_AGO)
        self.last_cycle({"job": "enrich-nightly", "ran": False, "skipped_reason": "outside-window 02:00-06:00"},
                        at=datetime(2026, 9, 12, 12, 41).timestamp())
        dated, _, _ = mn.build(self.vault, now=datetime(2026, 9, 12, 13, 0).timestamp(), engine_dir=self.engine,
                               runner_dir=self.runner, rollup=self.rollup, ask=_ask_fine)
        text = dated.read_text(encoding="utf-8")
        self.assertIn("- Did not run last night: enrichment (no reason on record for the night)", text)
        self.assertNotIn("outside-window", text)

    def test_a_step_switched_off_says_so_whichever_cycle_saw_it(self):
        # A cycle reads the switch and the watchdog before it looks at the
        # window, so the cycle before the night saw both as well as one inside
        # it would have.
        self.last_cycle({"job": "enrich-nightly", "ran": False, "skipped_reason": "disabled"},
                        {"job": "dreaming", "ran": False, "skipped_reason": "watchdog-stop"},
                        at=datetime(2026, 9, 12, 1, 52).timestamp())
        text, *_ = self.build()
        self.assertIn("- Did not run last night: enrichment (disabled) · the dreaming binary "
                      "(watchdog-stop) · ", text)

    def test_a_batch_run_by_hand_in_the_window_ran(self):
        # Task 7's supervised batch: the manifest is not registered, and the
        # run happened anyway. The note reports the run, not the manifest.
        self.runs(_run(TONIGHT))
        text, *_ = self.build()
        self.assertIn("**Enrichment** — 118 judged", text)
        self.assertNotIn("enrichment (not registered)", text)

    def test_the_task_mover_lists_what_it_moved_held_and_stopped(self):
        # Task 177: closed tasks move to completed/tasks/; the note says what
        # the night moved or would have, and every folder held or stopped.
        self.full_night()
        report = _report()
        report["tasks"] = {"mode": "report", "links": 12, "capped": 0,
                           "folders": [{"project": "agentm", "task": "001-done",
                                        "status": "done", "closed": "2026-09-01"}],
                           "held": [{"from": "projects/agentm/tasks/002-linked",
                                     "reason": "a note under personal/ links into it"}],
                           "stopped": [{"from": "projects/blog/tasks/003-half",
                                        "reason": "a file changed"}]}
        self.binary(report=report)
        text = self.build()[0]
        self.assertIn("| tasks | would move 1 closed task folder(s), 12 link(s) rewritten, held 1, "
                      "waiting on the cap 0 |", text)
        self.assertIn("`agentm/001-done` (done 2026-09-01)", text)
        self.assertIn("**Closed tasks held back** (1): `projects/agentm/tasks/002-linked` — "
                      "a note under personal/ links into it", text)
        self.assertIn("`projects/blog/tasks/003-half`", text)

    def test_a_binary_whose_gate_held(self):
        self.binary(at=THREE_DAYS_AGO)
        self.marker("dreaming")
        text, *_ = self.build()
        self.assertIn("- **The dreaming binary** — ran, and its gate held; the last pass was 3 d ago (applied).",
                      text)
        self.assertNotIn("| lifecycle |", text)
        # A pass whose gate held did not run tonight, and what it said last time
        # about what is coming still stands.
        self.assertIn("- **Sinking within 30 days** (1)", text)

    def test_halted_filing_is_said(self):
        self.python(storage_rules_ok=False, storage_rules_error="routing: not a mapping")
        text, _, _, head = self.build()
        self.assertIn("- **The Python cycle** — filing is halted: the contract did not parse "
                      "(routing: not a mapping).", text)
        self.assertIn("filing is halted", head)

    def test_empty_sections_are_left_out(self):
        text, *_ = self.build(ask=_ask_down)
        self.assertNotIn("## What needs you", text)
        self.assertNotIn("## Spend", text)
        self.assertIn("the queue not measured (agentmd is not on PATH)", text)
        self.assertIn("coverage not measured (agentmd is not on PATH)", text)

    def test_a_coverage_read_that_cannot_be_right_is_read_again(self):
        # 2026-09-11 13:42: "coverage 0 of 0" straight after the batch, while
        # the ledger held 18 of 183. The second read is the one reported.
        _card(self.vault, "a-card")
        answers = iter([{"eligible": 0, "current": 0}, {"eligible": 183, "current": 18}])

        def ask(args):
            if args[0] == "status":
                return {"health": {"queue": {"unfiled": 15}}}
            return next(answers)

        night = mn.gather(self.vault, now=NOW, engine_dir=self.engine, runner_dir=self.runner,
                          rollup=self.rollup, out_dir=self.vault / mn.DIAGNOSTICS_DIR, ask=ask, pause=0)
        self.assertIn("coverage 18 of 183 stamped at this pass", mn.corpus_line(night)[0])

    def test_a_coverage_zero_that_stays_is_not_printed_as_a_zero(self):
        _card(self.vault, "a-card")

        def ask(args):
            if args[0] == "status":
                return {"health": {"queue": {"unfiled": 15}}}
            return {"eligible": 0, "current": 0}

        night = mn.gather(self.vault, now=NOW, engine_dir=self.engine, runner_dir=self.runner,
                          rollup=self.rollup, out_dir=self.vault / mn.DIAGNOSTICS_DIR, ask=ask, pause=0)
        line = mn.corpus_line(night)[0]
        self.assertNotIn("coverage 0 of 0", line)
        self.assertIn("coverage not measured (the ledger answered 0 eligible twice over a corpus of 1 cards",
                      line)

    def test_an_empty_corpus_may_honestly_read_zero(self):
        # No cards at all: zero eligible is the true answer, read once.
        calls = []

        def ask(args):
            calls.append(args[0])
            if args[0] == "status":
                return {"health": {"queue": {"unfiled": 0}}}
            return {"eligible": 0, "current": 0}

        night = mn.gather(self.vault, now=NOW, engine_dir=self.engine, runner_dir=self.runner,
                          rollup=self.rollup, out_dir=self.vault / mn.DIAGNOSTICS_DIR, ask=ask, pause=0)
        self.assertIn("coverage 0 of 0 stamped at this pass", mn.corpus_line(night)[0])
        self.assertEqual(calls.count("ledger"), 1)

    def test_the_night_opens_at_two(self):
        self.assertEqual(mn.night_start(datetime(2026, 9, 12, 5, 30).timestamp()),
                         datetime(2026, 9, 12, 2, 0).timestamp())
        self.assertEqual(mn.night_start(datetime(2026, 9, 12, 2, 0).timestamp()),
                         datetime(2026, 9, 12, 2, 0).timestamp())
        self.assertEqual(mn.night_start(datetime(2026, 9, 12, 1, 30).timestamp()),
                         datetime(2026, 9, 11, 2, 0).timestamp())

    def test_the_cycle_report_name_agrees_with_the_cycle(self):
        self.assertEqual(mn.CYCLE_REPORT.name, dream.CYCLE_REPORT_NAME)

    def test_the_night_writes_nothing_else(self):
        self.full_night()
        before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())
        self.build()
        after = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())
        self.assertEqual(sorted(set(after) - set(before)),
                         ["agent/diagnostics/morning/history.jsonl",
                          "agent/diagnostics/morning/latest_morning_note.md"])

    def test_two_mornings_are_one_page_and_two_rows(self):
        self.full_night()
        self.build()
        page, _, _ = mn.build(self.vault, now=NOW + 86400, engine_dir=self.engine,
                              runner_dir=self.runner, rollup=self.rollup, ask=_ask_fine)
        self.assertEqual(sorted(p.name for p in page.parent.iterdir()),
                         ["history.jsonl", "latest_morning_note.md"])
        rows = mn.report_history.read_rows(page.parent, mn.HISTORY_REPORT)
        self.assertEqual([r["date"] for r in rows], ["2026-09-12", "2026-09-13"])
        self.assertIn("# Morning — 2026-09-13", page.read_text(encoding="utf-8"))
        self.assertIn("# Morning — 2026-09-12", rows[0]["body"])

    def test_the_corpus_line_links_the_scorecards_one_page(self):
        self.full_night()
        health = self.vault / "diagnostics" / "health"
        (health / "2026-09-12-health-scorecard.md").unlink()
        (health / corpus_scorecard.STABLE_NAME).write_text("# scorecard\n", encoding="utf-8")
        os.utime(health / corpus_scorecard.STABLE_NAME, (TONIGHT, TONIGHT))
        text, *_ = self.build()
        self.assertIn("[[latest_health_scorecard]]", text)
        self.assertNotIn("Did not run last night: the corpus scorecard", text)

    def test_a_scorecard_page_from_an_earlier_night_does_not_count_as_tonights_run(self):
        self.full_night()
        health = self.vault / "diagnostics" / "health"
        (health / "2026-09-12-health-scorecard.md").unlink()
        (health / corpus_scorecard.STABLE_NAME).write_text("# scorecard\n", encoding="utf-8")
        os.utime(health / corpus_scorecard.STABLE_NAME, (THREE_DAYS_AGO, THREE_DAYS_AGO))
        (self.runner / "corpus-scorecard.json").unlink()
        night = mn.gather(self.vault, now=NOW, engine_dir=self.engine, runner_dir=self.runner,
                          rollup=self.rollup, out_dir=self.vault / "diagnostics" / "morning",
                          ask=_ask_fine)
        self.assertFalse(night.ran["corpus-scorecard"])

    def test_the_backfill_copies_dated_notes_into_the_history_and_changes_none(self):
        out = self.vault / "diagnostics" / "morning"
        out.mkdir(parents=True)
        old = ('---\ntitle: Morning 2026-09-10\nkind: report\nheadline: "all ran · nothing needs you"\n'
               'window_until: 1789000000\n---\n\n# Morning — 2026-09-10\n\n---\n\n'
               'Written 2026-09-10 12:31Z from `/v`.\n')
        (out / "2026-09-10.md").write_text(old, encoding="utf-8")
        (out / "2026-09-11.md").write_text("---\ntitle: Morning 2026-09-11\n---\n", encoding="utf-8")
        (out / "latest_morning_note.md").write_text("the page\n", encoding="utf-8")
        self.assertEqual(mn.backfill_history(out), (2, 2))
        self.assertEqual(mn.backfill_history(out), (0, 2))
        rows = mn.report_history.read_rows(out, mn.HISTORY_REPORT)
        self.assertEqual([r["date"] for r in rows], ["2026-09-10", "2026-09-11"])
        self.assertEqual(rows[0]["headline"], "all ran · nothing needs you")
        self.assertEqual(rows[0]["window_until"], 1789000000)
        self.assertEqual(rows[0]["at"], "2026-09-10T12:31:00Z")
        self.assertEqual(rows[0]["body"], old)
        self.assertNotIn("window_until", rows[1])
        self.assertEqual((out / "2026-09-10.md").read_text(encoding="utf-8"), old)
        self.assertEqual((out / "latest_morning_note.md").read_text(encoding="utf-8"), "the page\n")


class TheSeams(_Night):
    """The note is read by two surfaces; each is tested through its real reader."""

    def test_the_session_brief_shows_the_first_section(self):
        self.full_night()
        _, _, _, head = self.build()
        brief = session_brief.build_brief(
            vault=self.vault, now=datetime.fromtimestamp(NOW).astimezone(),
            park_dir=self.root / "park", history_path=self.root / "hist.jsonl",
            runner_cycle_path=self.root / "none.json")
        self.assertTrue(brief["line"].startswith(f"[agentm] Morning — {head} (written "))

    def test_the_email_carries_the_note(self):
        self.full_night()
        text, _, _, head = self.build()
        subject, body = session_email.email_body(self.vault, now=datetime.fromtimestamp(NOW).astimezone())
        self.assertEqual(subject, f"AgentM morning — {head}")
        self.assertEqual(body, text.split("\n---\n", 1)[1].lstrip("\n"))

    def test_the_daemon_is_asked_under_the_runners_memory_root(self):
        # The runner exports the memory root as MEMORY_ROOT and, for one
        # release, as its deprecated alias MEMORY_VAULT_PATH. agentmd reads
        # either as the memory root and derives the vault root from it
        # (2026-09-11), so the report no longer strips the variable before
        # asking: under the old strip a scratch export never reached the
        # daemon at all, and the daemon's answer came from its config alone.
        stub = self.vault / "stub_agentmd.py"
        stub.write_text("import json, os, sys\n"
                        "print(json.dumps({'root': os.environ.get('MEMORY_ROOT'),"
                        " 'alias': os.environ.get('MEMORY_VAULT_PATH')}))\n",
                        encoding="utf-8")
        saved = {k: os.environ.get(k) for k in ("MEMORY_ROOT", "MEMORY_VAULT_PATH")}
        old_bin = corpus_scorecard.DAEMON_BIN
        os.environ["MEMORY_ROOT"] = str(self.vault)
        os.environ["MEMORY_VAULT_PATH"] = str(self.vault)
        corpus_scorecard.DAEMON_BIN = sys.executable
        try:
            got = corpus_scorecard._agentmd([str(stub)])
        finally:
            corpus_scorecard.DAEMON_BIN = old_bin
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual(got, {"root": str(self.vault), "alias": str(self.vault)})

    def test_the_job_is_the_nights_last_writer(self):
        template = _HERE.parent / "templates" / "jobs" / "morning-note.yaml"
        with tempfile.TemporaryDirectory() as td:
            shutil.copy(template, Path(td) / "morning-note.yaml")
            (job,) = manifest.load_manifests(Path(td))
        self.assertEqual((job.window, job.order, job.tier, job.dry_run),
                         ("02:00-06:00", 5, "T2", False))
        self.assertIn("morning_note.py", job.command)


class TheRunnerDirectoryIsTheRunnersOwn(unittest.TestCase):
    """`default_runner_state` copies `runner.state.default_state_root`,
    because the skill's scripts stand alone once installed. The note reads the
    night from where the runner writes it only while the two agree, so this
    holds them equal with the cache root moved and with none set (2026-09-14).
    """

    def test_with_the_cache_root_moved(self):
        from runner import state as runner_state

        without = {k: v for k, v in os.environ.items() if k != "AGENTM_RUNNER_HOME"}
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, {**without, "XDG_CACHE_HOME": td}, clear=True), \
                mock.patch.object(Path, "home", return_value=Path(td)):
            # The cache root moves nothing (task 211).
            self.assertEqual(mn.default_runner_state(), Path(td) / ".agentm" / "runner" / "state")
            self.assertEqual(mn.default_runner_state(), runner_state.default_state_root())

    def test_with_no_cache_root_set(self):
        from runner import state as runner_state

        without = {k: v for k, v in os.environ.items() if k not in ("XDG_CACHE_HOME", "AGENTM_RUNNER_HOME")}
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, without, clear=True), \
                mock.patch.object(Path, "home", return_value=Path(td)):
            # The runner home, moved to or not (task 211).
            self.assertEqual(mn.default_runner_state(), Path(td) / ".agentm" / "runner" / "state")
            self.assertEqual(mn.default_runner_state(), runner_state.default_state_root())

    def test_with_the_runner_home_named(self):
        from runner import state as runner_state

        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"AGENTM_RUNNER_HOME": td}):
            self.assertEqual(mn.default_runner_state(), Path(td) / "state")
            self.assertEqual(mn.default_runner_state(), runner_state.default_state_root())


# Every test here gets its own engine state dir.
import os.path as _osp  # noqa: E402
import sys as _sys  # noqa: E402

if _osp.dirname(_osp.abspath(__file__)) not in _sys.path:
    _sys.path.insert(0, _osp.dirname(_osp.abspath(__file__)))
from engine_state_isolation import isolate_module  # noqa: E402

isolate_module(globals())


class NoCloneLine(_Night):
    """Task 211: jobs run from an installed release, so the note no longer
    reports how a primary clone stood against main."""

    def test_the_note_names_no_clone(self):
        dated, _, _ = mn.build(self.vault, now=NOW, engine_dir=self.engine,
                               runner_dir=self.runner, rollup=self.rollup, ask=_ask_fine)
        text = dated.read_text(encoding="utf-8")
        self.assertNotIn("primary clone", text)
        self.assertNotIn("older code", text)
        self.assertFalse(hasattr(mn, "clone_drift"))


class TheRunnerPulse(_Night):
    """Task 198: a runner whose last cycle is hours old is named under What
    needs you; a fresh one says nothing."""

    def _note(self, at):
        (self.runner / "last-cycle.json").write_text(json.dumps({"at": at, "outcomes": []}),
                                                     encoding="utf-8")
        dated, _, _ = mn.build(self.vault, now=NOW, engine_dir=self.engine,
                               runner_dir=self.runner, rollup=self.rollup, ask=_ask_fine)
        return dated.read_text(encoding="utf-8")

    def test_a_stopped_runner_is_named(self):
        needs = self._note(NOW - 5 * 3600).split("## What needs you", 1)[1]
        self.assertIn("**The runner has stopped:** the last cycle began 5h00m ago", needs)

    def test_a_fresh_runner_says_nothing(self):
        self.assertNotIn("The runner", self._note(NOW - 600))


class TheLoginLapse(_Night):
    """Task 198: on 2026-11-01 every enrichment call failed on an expired
    `claude` login and the note said only "7 failed"."""

    def _note(self):
        dated, _, _ = mn.build(self.vault, now=NOW, engine_dir=self.engine,
                               runner_dir=self.runner, rollup=self.rollup, ask=_ask_fine)
        return dated.read_text(encoding="utf-8")

    def test_a_lapsed_login_is_named_with_the_fix(self):
        err = "a.md: enrich: claude exited exit status 1: Failed to authenticate: OAuth session expired"
        self.runs(_run(TONIGHT, failed=7, model_calls=7, errors=[err] * 7))
        text = self._note()
        self.assertIn("7 failed (7 because the Claude login has lapsed — run `claude` then `/login` "
                      "in a terminal)", text)
        needs = text.split("## What needs you", 1)[1]
        self.assertIn("**The Claude login has lapsed — run `claude` then `/login` in a terminal.**", needs)

    def test_other_failures_say_only_failed(self):
        self.runs(_run(TONIGHT, failed=1, errors=["a.md: enrich: the model's answer did not parse"]))
        text = self._note()
        self.assertIn("· 1 failed.", text)
        self.assertNotIn("login has lapsed", text)


class TheVolumeRefusals(_Night):
    """Captures the daily write cap turned away, which left no trace an
    operator could see (#813). Named under what needs you when above zero."""

    def _note(self, refused):
        def ask(args):
            if args[0] == "status":
                return {"health": {"queue": {"unfiled": 0},
                                   "contract": {"state": "healthy", "refused_by_volume": refused}}}
            return {"current": 12, "eligible": 181}
        dated, _, _ = mn.build(self.vault, now=NOW, engine_dir=self.engine,
                               runner_dir=self.runner, rollup=self.rollup, ask=ask)
        return dated.read_text(encoding="utf-8")

    def test_refusals_above_zero_are_named(self):
        text = self._note(3)
        needs = text.split("## What needs you", 1)[1]
        self.assertIn("**Captures turned away by the daily write cap** (3 since the daemon started)", needs)

    def test_zero_says_nothing(self):
        self.assertNotIn("daily write cap", self._note(0))


class TheEnrichmentProblems(unittest.TestCase):
    """Task 219: a card whose model said it could not do the job is listed,
    with what it said."""

    def test_reported_problems_are_listed(self):
        runs = [{"problems": ["agent/memory/a.md: the card is unreadable"]},
                {"problems": ["agent/memory/b.md: two notes pasted together"]}]
        self.assertEqual(mn._problem_sentence(runs),
                         " ⚠ 2 card(s) the model could not do: agent/memory/a.md: the card is unreadable, "
                         "agent/memory/b.md: two notes pasted together.")

    def test_no_problem_says_nothing(self):
        self.assertEqual(mn._problem_sentence([{"errors": ["x"]}, {}]), "")


class TheLessonLine(_Night):
    """Task 199: the lesson compile gets one line beside the vault's size —
    lessons per project, the night's spend against its cap, what waits, and
    a warning for anything the night dropped unread."""

    def lessons(self, *runs):
        d = self.engine / "lesson-compile"
        d.mkdir(parents=True, exist_ok=True)
        (d / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in runs), encoding="utf-8")

    def night_run(self, at=TONIGHT, **over):
        run = {"at": datetime.fromtimestamp(at, tz=timezone.utc).isoformat(), "spent": 0.9644,
               "night_cap_usd": 4.0, "pending": {"zero-mission-reborn": 1, "general": 2}, "dropped": [],
               "projects": [
                   {"project": "agentm", "new": ["a.md", "b.md"], "augmented": ["c.md"], "error": ""},
                   {"project": "general", "new": [], "augmented": [], "error": ""},
                   {"project": "pixelton", "new": [], "augmented": [], "error": "draft: claude exited 1"}]}
        run.update(over)
        return run

    def test_tonights_run_is_one_line_in_the_corpus_section(self):
        self.lessons(self.night_run(THREE_DAYS_AGO, spent=9.0), self.night_run())
        text, *_ = self.build()
        corpus = text.split("## The corpus", 1)[1].split("## Spend", 1)[0]
        self.assertIn("- **Lessons:** agentm 2 new, 1 augmented · general nothing kept · "
                      "pixelton failed (draft: claude exited 1) — $0.96 of the $4.00 cap — "
                      "3 slice(s) waiting (general 2, zero-mission-reborn 1)\n", corpus)

    def test_a_dropped_slice_is_a_warning_on_the_line(self):
        self.lessons(self.night_run(dropped=[{"project": "zero-mission-reborn", "session": "0571d1c4-8a34",
                                              "why": "waited over 3 days"}]))
        text, *_ = self.build()
        self.assertIn("— ⚠ dropped zero-mission-reborn 0571d1c4 (waited over 3 days)", text)

    def test_failed_antigravity_digests_are_a_warning_with_the_reason(self):
        why = "agy does not serve Gemini 3.8 Flash (Medium): error: invalid model selection"
        self.lessons(self.night_run(agy_error=why))
        text, *_ = self.build()
        self.assertIn(f"— ⚠ Antigravity digests failed: {why}", text)

    def test_the_headline_counts_the_nights_the_antigravity_digests_failed(self):
        self.lessons(self.night_run(THREE_DAYS_AGO, agy_error="no model"), self.night_run(agy_error="no model"))
        *_, head = self.build()
        self.assertIn("Antigravity digests failed 2 nights", head)
        self.lessons(self.night_run(THREE_DAYS_AGO, agy_error="no model"), self.night_run(agy_digests=3))
        *_, head = self.build()
        self.assertNotIn("Antigravity digests failed", head)

    def test_a_good_night_gives_no_antigravity_warning(self):
        self.lessons(self.night_run(agy_error=""))
        text, *_ = self.build()
        self.assertNotIn("Antigravity digests failed", text)

    def test_a_note_the_night_rewrote_is_named_with_the_reason(self):
        run = self.night_run(releases=[
            {"project": "agentm", "repo": "me/agentm", "error": "",
             "rewritten": [{"note": "memory/semantic/stack-agentm.md", "why": "The hooks are\none program now."}]},
            {"project": "blog", "repo": "me/blog", "error": "HTTP 503", "rewritten": []}])
        run["projects"][0]["rewritten"] = [{"note": "memory/procedural/unmorph.md", "why": "Up no longer does it."}]
        self.lessons(run)
        text, *_ = self.build()
        self.assertIn("- **Notes brought up to date:** 2\n  - [[unmorph]]: Up no longer does it.\n"
                      "  - [[stack-agentm]] (agentm release): The hooks are one program now.\n", text)
        self.assertIn("- ⚠ Notes not checked against the latest releases: me/blog (HTTP 503)\n", text)

    def test_a_corrected_card_is_named_for_a_rewrite(self):
        run = self.night_run()
        run["projects"][0]["corrected"] = ["memory/semantic/morph-ball-unmorph-is-reserved-for-up.md"]
        self.lessons(run)
        text, *_ = self.build()
        self.assertIn("— ⚠ corrected, so rewrite the card: [[morph-ball-unmorph-is-reserved-for-up]]\n", text)

    def test_a_night_without_a_correction_names_no_card(self):
        self.lessons(self.night_run())
        text, *_ = self.build()
        self.assertNotIn("rewrite the card", text)

    def test_a_night_without_a_compile_says_when_it_last_ran(self):
        self.lessons(self.night_run(THREE_DAYS_AGO))
        text, *_ = self.build()
        self.assertIn("- **Lessons:** the compile did not run last night; it last ran "
                      + datetime.fromtimestamp(THREE_DAYS_AGO).strftime("%Y-%m-%d %H:%M"), text)

    def test_a_run_record_from_before_the_line_still_reads(self):
        old = self.night_run()
        for key in ("night_cap_usd", "pending", "dropped"):
            old.pop(key)
        self.lessons(old)
        text, *_ = self.build()
        self.assertIn("pixelton failed (draft: claude exited 1) — $0.96\n", text)

    def test_no_compile_ever_leaves_no_line(self):
        text, *_ = self.build()
        self.assertNotIn("Lessons:", text)


class TheVaultOffenders(_Night):
    """Notes the three vault gates fail, written where no save-time check saw
    them (task 195): a script's report, another host's tracker. Named under
    what needs you, by path, project and finding; a clean vault says nothing."""

    def _note(self):
        dated, _, _ = mn.build(self.vault, now=NOW, engine_dir=self.engine,
                               runner_dir=self.runner, rollup=self.rollup, ask=_ask_fine)
        return dated.read_text(encoding="utf-8")

    def test_a_planted_offender_is_named_with_its_project(self):
        # The live layout: `projects/` beside the memory root, in a vault
        # witnessed by `.obsidian/`.
        (self.root / ".obsidian").mkdir()
        report = self.root / "projects" / "temple-coordination" / "reports" / "check.md"
        report.parent.mkdir(parents=True)
        report.write_text("---\nkind: check\n---\n\nA report.\n", encoding="utf-8")
        needs = self._note().split("## What needs you", 1)[1]
        self.assertIn("**Notes the vault gates fail** (1)", needs)
        self.assertIn("`projects/temple-coordination/reports/check.md` (temple-coordination): "
                      "`check` isn't a registered type", needs)

    def test_a_tracker_at_an_unknown_status_is_named(self):
        (self.root / ".obsidian").mkdir()
        tracker = self.root / "projects" / "home-tech-next" / "tracker.md"
        tracker.parent.mkdir(parents=True)
        tracker.write_text(
            "---\nkind: tracker\ntitle: Home\nproject: home-tech-next\nstatus: open\n"
            "opened: 2026-10-20\nupdated: 2026-10-21\nclosed:\n---\n\n## Objective\n\nIt runs.\n\n"
            "## State\n\nNot started.\n\n## Next\n\nStart.\n\n## Outcome\n", encoding="utf-8")
        needs = self._note().split("## What needs you", 1)[1]
        self.assertIn("`projects/home-tech-next/tracker.md` (home-tech-next): `status: open` "
                      "is not one of", needs)

    def test_a_clean_vault_says_nothing(self):
        self.full_night()
        self.assertNotIn("vault gates fail", self._note())

    def page(self, rel, **fields):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("---\n" + "".join(f"{k}: {v}\n" for k, v in fields.items()) + "---\n\nBody.\n",
                        encoding="utf-8")

    def test_pages_behind_the_work_are_named_first_and_the_rest_counted(self):
        (self.root / ".obsidian").mkdir()
        self.assertNotIn("fallen behind", self._note())
        self.page("projects/a/charter.md", updated="2026-06-01")
        self.page("projects/a/research/new.md", created="2026-07-01")
        for i in range(mn.FIRST):
            self.page(f"systems/s{i}/system.md", kind="system", updated="2026-01-01")
        self.page("systems/s0/parts/x.md", kind="component", updated="2026-01-01")
        needs = self._note().split("## What needs you", 1)[1]
        line = next(l for l in needs.splitlines() if "Pages that have fallen behind" in l)
        self.assertIn(f"({mn.FIRST + 1})", line)
        self.assertIn("`systems/s1/system.md` (", line)
        self.assertIn("days old)", line)
        self.assertIn("`projects/a/charter.md` (30 days behind the work)", line)
        self.assertIn(", and 1 more", line)

    def test_a_page_check_that_breaks_costs_the_note_one_list(self):
        with mock.patch.object(mn.front_pages, "stale_front_pages", side_effect=RuntimeError("boom")):
            self.assertNotIn("fallen behind", self._note())

    def test_a_sweep_that_breaks_costs_the_note_one_list(self):
        with mock.patch.object(mn, "vault_offenders", side_effect=RuntimeError("boom")):
            self.assertNotIn("vault gates fail", self._note())


class TheDreamingBudget(_Night):
    """Task 227: the note says when dreaming is behind and what share of each quota it used."""

    def backlog(self, *recs):
        d = self.engine / "dreaming-budget"
        d.mkdir(parents=True, exist_ok=True)
        (d / "backlog.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")

    def rec(self, day, waiting=0, oldest=0.0, deferred=0, **kw):
        return {"day": day, "waiting": waiting, "oldest_days": oldest, "deferred": deferred,
                "budget_pct": 10.0, "week": {"gemini-weekly": {"pct": 9.6}}, **kw}

    def share_on(self):
        """Hold Claude to the weekly share, which is off unless asked for."""
        p = self.root / "prefix" / ".agentm-config.json"
        p.parent.mkdir(exist_ok=True)
        cfg = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        p.write_text(json.dumps({**cfg, "dreaming.claude_share": True}), encoding="utf-8")

    def price_the_week(self, spent_last_night=3.0):
        self.share_on()
        rows = [{"t": NOW - 20 * 3600 + i * 60, "session_id": "s", "cost_usd": 1.0 + i * 3.0,
                 "seven_day": {"pct": 10.0 + i, "resets_at": 1_800_000_000}} for i in range(5)]
        self.snaps.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        (self.runner / "spend-ledger.json").write_text(json.dumps({"nights": {
            "2026-09-11": {"spent_usd": spent_last_night}}}), encoding="utf-8")

    def test_a_run_that_deferred_slices_says_so_in_what_needs_you_and_the_headline(self):
        self.backlog(self.rec("2026-09-11", waiting=86, oldest=4.0, deferred=12))
        text, _page, _hist, head = self.build()
        self.assertIn("- **Dreaming is falling behind:** 86 slices waiting, the oldest 4 days; "
                      "this week used 9.6% of the 10% budget", text)
        self.assertIn("raise `dreaming.quota_week_pct`", text)
        self.assertIn("dreaming is falling behind (86 waiting)", head)
        self.assertIn("1 list(s) need you", head)

    def test_a_run_that_is_keeping_up_says_nothing(self):
        self.backlog(self.rec("2026-09-11", waiting=4, oldest=1.0))
        text, _page, _hist, head = self.build()
        self.assertNotIn("falling behind", text)
        self.assertNotIn("falling behind", head)

    def test_no_backlog_record_yet_says_nothing(self):
        text, *_ = self.build()
        self.assertNotIn("falling behind", text)

    def test_a_backlog_that_grew_three_nights_running_is_behind(self):
        self.backlog(*(self.rec(f"2026-09-{d:02d}", waiting=n) for d, n in ((8, 2), (9, 5), (10, 9), (11, 14))))
        text, *_ = self.build()
        self.assertIn("grew 3 nights running (2 to 5 to 9 to 14)", text)

    def test_being_behind_leaves_the_watchdog_markers_alone(self):
        # The budget deferring work is not the job failing: nothing the note
        # reads from the runner changes, and the job's exit code is the compile's.
        self.marker("dreaming-lessons")
        before = (self.runner / "dreaming-lessons.json").read_text(encoding="utf-8")
        self.backlog(self.rec("2026-09-11", waiting=86, oldest=4.0, deferred=12))
        self.build()
        self.assertEqual((self.runner / "dreaming-lessons.json").read_text(encoding="utf-8"), before)

    def test_the_spend_section_shows_the_share_per_quota_and_marks_claude_an_estimate(self):
        self.price_the_week(3.0)   # 3 dollars at 3 dollars a percent: 1% last night
        ledger = self.engine / "dreaming-budget" / "agy-ledger.jsonl"
        ledger.parent.mkdir(parents=True)
        ledger.write_text(json.dumps({"t": TONIGHT, "bucket": "gemini-weekly", "used_pct": 0.75}) + "\n",
                          encoding="utf-8")
        text, *_ = self.build()
        self.assertIn("- Dreaming's Claude share: 1.0% last night · 1.0% of the 10% budget over 7 days "
                      "(estimate until the status line sees it)", text)
        self.assertIn("- Dreaming's Gemini share: 0.75% last night · 0.75% of the 10% budget over 7 days", text)
        self.assertNotIn("Claude and GPT on Antigravity", text, "a quota the run did not use is left out")

    def test_a_claude_week_held_by_dollars_gets_no_share_line(self):
        (self.runner / "spend-ledger.json").write_text(json.dumps({"nights": {
            "2026-09-11": {"spent_usd": 2.5}}}), encoding="utf-8")
        text, *_ = self.build()
        self.assertNotIn("Dreaming's Claude share", text)

    def test_an_unpriced_claude_week_says_so_and_names_the_dollars(self):
        self.share_on()
        (self.runner / "spend-ledger.json").write_text(json.dumps({"nights": {
            "2026-09-11": {"spent_usd": 2.5}}}), encoding="utf-8")
        text, *_ = self.build()
        self.assertIn("Dreaming's Claude share: not priced yet", text)
        self.assertIn("$2.50 last night", text)

    def test_the_lesson_line_says_how_many_writes_the_plain_english_check_flagged(self):
        projects = [{"project": "alpha", "new": ["a.md", "b.md"], "augmented": ["c.md"], "unplain": [{"card": "a.md"}]},
                    {"project": "beta", "new": [], "augmented": [], "unplain": []}]
        night = mn.Night(now=0.0, start=0.0, lessons={"projects": projects, "spent": 1.0, "night_cap_usd": 4.0})
        (line,) = mn.lessons_line(night)
        self.assertIn("the plain-English check flagged 1 of 3 write(s)", line)

    def test_a_night_with_no_writes_or_no_count_says_nothing_about_the_check(self):
        for projects in ([{"project": "alpha", "new": [], "augmented": [], "unplain": []}],
                         [{"project": "alpha", "new": ["a.md"], "augmented": []}]):
            night = mn.Night(now=0.0, start=0.0, lessons={"projects": projects, "spent": 1.0, "night_cap_usd": 4.0})
            (line,) = mn.lessons_line(night)
            self.assertNotIn("plain-English", line)

    def test_the_lesson_line_names_the_nights_share_of_the_claude_week(self):
        night = mn.Night(now=0.0, start=0.0, lessons={"projects": [], "spent": 1.2, "night_cap_usd": None,
                                                      "ledger_cap_usd": 14.0, "claude_mode": "quota"})
        (line,) = mn.lessons_line(night)
        self.assertIn("$1.20 of tonight's $14.00 share of the Claude week", line)


class TheDaemonsShareOfTheLedger(_Night):
    """Task 229: the spend section splits the memory daemon's share of the ledger out."""

    price_the_week = TheDreamingBudget.price_the_week
    share_on = TheDreamingBudget.share_on

    def ledger(self, night):
        (self.runner / "spend-ledger.json").write_text(json.dumps({"nights": {"2026-09-11": night}}),
                                                     encoding="utf-8")

    def test_the_spend_section_splits_the_daemon_from_the_rest(self):
        self.ledger({"spent_usd": 3.4, "cap_usd": 10.0, "by_check": {
            "agentmd classify-unfiled": 1.5, "agentmd enrich": 0.4, "lesson-compile": 1.5},
            "stops": {"agentmd classify-unfiled: budget": {"check": "agentmd classify-unfiled",
                                                          "why": "budget", "times": 1}}})
        text, *_ = self.build()
        self.assertIn("- The spend ledger, last night: $3.40 · the memory daemon $1.90 "
                      "(enrichment deep $1.50 · enrich $0.40) · everything else $1.50 · "
                      "the budget deferred the daemon 1 time(s)", text)

    def test_in_quota_mode_the_line_names_the_nights_share(self):
        self.price_the_week(3.0)
        self.ledger({"spent_usd": 3.0, "cap_usd": 6.0, "by_check": {"agentmd crystallize": 3.0}})
        text, *_ = self.build()
        self.assertIn("- The spend ledger, last night: $3.00 of the night's $6.00 share of the Claude week "
                      "· the memory daemon $3.00 (crystallize $3.00) · everything else $0.00", text)

    def test_a_night_without_the_daemon_says_so(self):
        self.ledger({"spent_usd": 1.0, "by_check": {"lesson-compile": 1.0}})
        text, *_ = self.build()
        self.assertIn("- The spend ledger, last night: $1.00 · none of it the memory daemon's", text)

    def test_no_ledger_no_line(self):
        text, *_ = self.build()
        self.assertNotIn("The spend ledger, last night", text)


class TheModelRelease(_Night):
    """Task 230: a new Claude or Gemini model puts a re-audit reminder in the note.

    The detector (`model_release_watch.py`) leaves a release record and a queued
    task; the note says when the audit is due, moves the line into the headline
    from day 5, says overdue after day 7, and goes quiet once the task leaves
    `queued`. It is a reminder: it never names a failure."""

    def setUp(self):
        super().setUp()
        # A vault with a sibling `projects/` space, the way the real one is laid out.
        (self.root / "standards").mkdir()
        self.tasks = self.root / "projects" / "agentm" / "tasks"
        self.tasks.mkdir(parents=True)
        self.state = self.engine / "model-releases"

    def release(self, first_seen="2026-09-10", name="Claude Fable 5.3", staged=True):
        import model_release_watch as mrw
        day = datetime.fromisoformat(first_seen).date()
        rel = {"id": f"{first_seen}-claude-fable-5-3", "provider": "claude",
               "models": [{"key": "claude-fable-5-3", "name": name}], "name": name,
               "first_seen": first_seen,
               "due": (day + mrw.timedelta(days=mrw.DUE_DAYS)).isoformat(),
               "task": "re-audit-the-harness-for-claude-fable-5-3", "task_dir": None}
        if staged:
            rel["task_dir"] = mrw.stage_task(self.tasks, rel)
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "releases.json").write_text(json.dumps([rel]), encoding="utf-8")
        return rel

    def test_a_release_is_a_line_in_what_needs_you_with_its_due_date(self):
        rel = self.release("2026-09-11")
        text, *_ = self.build()
        self.assertIn("**Claude Fable 5.3 shipped on 2026-09-11: re-run the hobbling audit by 2026-09-18.**", text)
        self.assertIn(f"[[projects/agentm/tasks/{rel['task_dir']}/spec|", text)
        self.assertNotIn("overdue", text)

    def test_the_headline_names_it_from_day_five_and_not_before(self):
        self.release("2026-09-08")      # day 4 on 09-12
        _t, _p, _h, head = self.build()
        self.assertNotIn("re-audit", head)
        self.release("2026-09-07")      # day 5
        _t, _p, _h, head = self.build()
        self.assertIn("Claude Fable 5.3 re-audit due 2026-09-14", head)

    def test_it_says_overdue_after_day_seven(self):
        self.release("2026-09-04")      # day 8
        text, _p, _h, head = self.build()
        self.assertIn("(overdue by 1 day)", text)
        self.assertIn("Claude Fable 5.3 re-audit overdue", head)

    def test_the_line_goes_when_the_task_is_started(self):
        rel = self.release("2026-09-04")
        tracker = self.tasks / rel["task_dir"] / "tracker.md"
        tracker.write_text(tracker.read_text(encoding="utf-8").replace("status: queued", "status: active"),
                           encoding="utf-8")
        text, _p, _h, head = self.build()
        self.assertNotIn("re-run the hobbling audit", text)
        self.assertNotIn("re-audit", head)

    def test_no_release_means_no_line(self):
        text, _p, _h, head = self.build()
        self.assertNotIn("hobbling audit", text)
        self.assertNotIn("re-audit", head)

    def test_a_release_with_no_staged_task_still_reminds(self):
        self.release("2026-09-11", staged=False)
        text, *_ = self.build()
        self.assertIn("re-run the hobbling audit by 2026-09-18", text)
        self.assertIn("No task could be staged", text)

    def test_an_unreadable_release_file_costs_the_note_nothing(self):
        self.state.mkdir(parents=True)
        (self.state / "releases.json").write_text("{not json", encoding="utf-8")
        text, *_ = self.build()
        self.assertNotIn("hobbling audit", text)


class TheModelLists(_Night):
    """Crickets task 113: a model that left the lists, and a preference agy no
    longer serves, from the daily check's state."""

    def state(self, removed=None, checks=()):
        d = self.engine / "model-releases"
        d.mkdir(parents=True, exist_ok=True)
        entry = {"name": "Gemini Hydrogen", "key": "gemini-4-hydrogen", "first_seen": "2026-09-01"}
        if removed:
            entry["removed"] = removed
        (d / "seen.json").write_text(json.dumps({"version": 1, "providers": {
            "gemini": {"models": {}, "lineup": {"gemini hydrogen": {"4": entry}}, "last": {}}}}), encoding="utf-8")
        (d / "status.json").write_text(json.dumps({"pins": {"ok": True, "error": "", "checks": list(checks)}}),
                                       encoding="utf-8")

    WORDING = {"use": "wording reviews", "families": ["Gemini Helium", "Gemini Hydrogen"], "effort": "High",
               "unserved": []}

    def test_a_removal_is_a_line_under_what_ran_for_two_days(self):
        for removed, said in (("2026-09-12", True), ("2026-09-11", True), ("2026-09-10", False), (None, False)):
            with self.subTest(removed=removed):
                self.state(removed, [{**self.WORDING, "state": "ok", "using": "Gemini Helium (High)",
                                      "unserved": ["Gemini Hydrogen"]}])
                text, *_ = self.build()
                line = (f"- **Models that left the list** (1): Gemini Hydrogen (version 4) is no longer listed (gone {removed}); "
                        "asked for by wording reviews.")
                self.assertEqual(line in text, said, text)
                self.assertNotIn("A preferred model", text)

    def test_a_preference_with_nothing_served_needs_you_until_it_clears(self):
        self.state(checks=[{**self.WORDING, "state": "missing", "using": ""}])
        text, *_ = self.build()
        self.assertIn("- **A preferred model is gone:** agy serves no Gemini Helium (High) or Gemini Hydrogen (High), "
                      "which wording reviews ask for.", text)
        self.state(checks=[{**self.WORDING, "state": "fallback", "using": "Gemini Hydrogen (High)"}])
        text, *_ = self.build()
        self.assertIn("- **A preferred model is on its fallback:** agy serves no Gemini Helium (High); wording reviews "
                      "use Gemini Hydrogen (High) instead.", text)
        self.state(checks=[{**self.WORDING, "state": "ok", "using": "Gemini Helium (High)"}])
        text, *_ = self.build()
        self.assertNotIn("A preferred model", text)

    def test_unreadable_state_costs_the_note_nothing(self):
        self.state()
        for name in ("seen.json", "status.json"):
            (self.engine / "model-releases" / name).write_text("[{not json", encoding="utf-8")
        text, *_ = self.build()
        self.assertNotIn("left the list", text)

    def test_a_damaged_removal_does_not_hide_the_missing_preference(self):
        self.state(checks=[{**self.WORDING, "state": "missing", "using": ""}, {"families": "x"}, None])
        (self.engine / "model-releases" / "seen.json").write_text(
            json.dumps({"providers": {"gemini": {"models": {"a": None}, "last": {}, "lineup": {
                "b": {"": {"name": "B", "key": "b", "removed": 7}}}}}}), encoding="utf-8")
        text, *_ = self.build()
        self.assertIn("A preferred model is gone", text)


class TheDeliveryRows(_Night):
    """Task 230: the note names the two health rows only when they WARN."""

    def setUp(self):
        super().setUp()
        (self.root / "standards").mkdir()
        self.repo = self.root / "repo"
        (self.repo / ".harness").mkdir(parents=True)
        (self.engine / "repos.json").write_text(json.dumps({"version": 1, "repos": [
            {"slug": "repo", "root_path": str(self.repo)}]}), encoding="utf-8")

    def delivery(self, *rows):
        (self.engine / "hook-delivery.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def row(self, hook, session, chars, injected, cut=False):
        return {"ts": NOW - 3600, "hook": hook, "session": session, "chars": chars,
                "injected": injected, "cut": cut, "over": chars > 10_000}

    def loops(self, degraded, clean):
        for i in range(degraded + clean):
            f = self.repo / ".harness" / f"loop-{i}.json"
            f.write_text("CROSS-REVIEW-DEGRADED: agy timed out" if i < degraded else "{}", encoding="utf-8")
            os.utime(f, (NOW - 3600, NOW - 3600))

    def test_a_healthy_day_says_nothing_about_either_row(self):
        self.delivery(self.row("session-start", "a", 6000, 4), self.row("prompt-submit", "a", 900, 3))
        self.loops(1, 9)
        text, *_ = self.build()
        self.assertNotIn("Memory is not reaching", text)
        self.assertNotIn("Cross-review is falling back", text)

    def test_no_telemetry_and_no_records_say_nothing(self):
        text, *_ = self.build()
        self.assertNotIn("Memory is not reaching", text)
        self.assertNotIn("Cross-review is falling back", text)

    def test_cut_output_is_named_on_warn(self):
        self.delivery(self.row("session-start", "a", 6000, 4),
                      dict(self.row("session-start", "a", 9000, 4, cut=True), host="antigravity"))
        text, _p, _h, head = self.build()
        self.assertEqual(text.count("**Memory is not reaching the model"), 1)
        self.assertIn("**Memory is not reaching the model as it should on Antigravity:**", text)
        self.assertIn("cut to fit", text)
        self.assertIn("`memory-reached-model:antigravity`", text)
        self.assertIn("need you", head)

    def test_cut_output_from_before_rows_named_a_host_says_so(self):
        self.delivery(self.row("session-start", "a", 9000, 4, cut=True))
        text, *_ = self.build()
        self.assertIn("as it should (the records name no host):**", text)

    def test_the_fallback_rate_is_named_on_warn_with_its_threshold(self):
        self.loops(6, 4)
        text, *_ = self.build()
        self.assertIn("**Cross-review is falling back to a same-model reviewer:**", text)
        self.assertIn("21 of 38", text)
        self.assertIn("`cross-review-fallback-rate`", text)


if __name__ == "__main__":
    unittest.main()
