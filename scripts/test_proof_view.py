#!/usr/bin/env python3
"""The proof page's look, its history, and the numbers it hands to another
program (agentm task 212, step 10). `test_proof_page` holds the rows themselves.

Every test builds a machine in a scratch folder; none reads this one."""
from __future__ import annotations

import contextlib
import copy
import datetime
import html
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

import test_proof_page as t

import proof_drills
import proof_history as ph
import proof_look as look
import proof_view as pv

pp, nr, local, NOW, NIGHT, KEYS = t.pp, t.nr, t.local, t.NOW, t.NIGHT, t.KEYS
MARK = "zqx"  # planted in every text a record holds; it must never leave


def date(days_ago: int) -> str:
    return (t.DAY - datetime.timedelta(days=days_ago)).isoformat()


def hook_record(when: float, code=0, event="SessionStart", name="kill-switch", uid="") -> dict:
    return {"type": "attachment", "uuid": uid or f"{when}-{event}-{code}-{name}", "timestamp": t.iso(when), "attachment": {
        "type": "hook_non_blocking_error" if code else "hook_success", "hookEvent": event, "exitCode": code,
        "command": f"bash /x/hooks/{name}/{name}.sh"}}


class Case(t.Case):
    def session(self, *records, name="s") -> Path:
        p = self.m.transcripts / f"{name}.jsonl"
        p.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        os.utime(p, (NOW, NOW))
        return p

    def built(self, now=NOW) -> dict:
        """As the hourly job builds it."""
        return pp.build(self.m.evidence(now), fill=True)

    def series(self, name: str, now=NOW) -> dict:
        s = self.built(now)["series"][name]
        return {p.pop("date"): p for p in copy.deepcopy(s["points"])}

    def digest(self, *lines) -> None:
        (self.m.state / ph.DIGEST).write_text("".join((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in lines), encoding="utf-8")

    def counts(self, *days, value=100) -> None:
        folder = self.m.memory / "diagnostics" / "health"
        (folder / "history.jsonl").write_text("".join(json.dumps({"date": d, "report": "health-scorecard", "sections": [
            {"readings": [{"label": "class populations", "value": value + i}]}]}) + "\n" for i, d in enumerate(days)), encoding="utf-8")

    def nights(self, **more) -> None:
        self.m.write("spend-ledger.json", {"nights": more.get("nights", {})})


class History(Case):
    def test_a_day_with_no_record_has_no_point_and_a_zero_is_a_zero(self):
        self.session(hook_record(local(-1, 12)), hook_record(local(-3, 9)), hook_record(local(-3, 10), code=127),
                     hook_record(local(0, 8), code=1), hook_record(local(-15, 8)))
        self.assertEqual(self.series("failed_hooks"), {date(3): {"runs": 2, "failed": 1}, date(1): {"runs": 1, "failed": 0}})
        s = self.built()["series"]["failed_hooks"]
        self.assertEqual((s["from"], s["to"]), (date(14), date(1)))
        self.counts(date(31), date(30), date(4), date(0))
        self.assertEqual(self.series("cards"), {date(30): {"cards": 101}, date(4): {"cards": 102}, date(0): {"cards": 103}})

    def test_a_job_that_says_not_yet_and_a_check_that_found_something_are_not_faults(self):
        def ran(job, code, when, **more):
            return {"job": job, "ran": True, "dry_run": False, "exit_code": code, "ts": when, **more}
        day = local(-2, 12)
        self.digest(ran("dream", 0, day), ran("weekly-email", 75, day), ran("canary", 1, day), ran("card-grades", 1, day),
                    ran("dream", 1, day), ran("dream", None, day),
                    ran("dream", 1, day, dry_run=True), {**ran("dream", 1, day), "ran": False},
                    ran("dream", 1, local(0, 1)), ran(["x"], 1, day), "{torn", "[]", {"ran": True}, ran("dream", 1, "yesterday"), ran("dream", 1, 1e300))
        self.assertEqual(self.series("job_runs"), {date(2): {"runs": 6, "faults": 2}})

    def test_each_night_has_its_own_cap_and_tonight_is_not_a_cheap_night(self):
        self.nights(nights={date(3): {"spent_usd": 12.345, "cap_usd": 10}, date(1): {"spent_usd": 0, "cap_usd": 25.0},
                            date(0): {"spent_usd": 0.1, "cap_usd": 25.0}})
        self.assertEqual(self.series("night_cost"), {date(3): {"spent_usd": 12.35, "cap_usd": 10.0}, date(1): {"spent_usd": 0.0, "cap_usd": 25.0}})

    def test_a_source_that_cannot_be_read_is_none_and_the_page_says_so(self):
        (self.m.state / "spend-ledger.json").write_text("{", encoding="utf-8")
        (self.m.state / ph.DIGEST).mkdir()
        with mock.patch.object(ph.report_history, "read_rows", side_effect=RuntimeError):
            page = self.built()
        self.assertEqual([k for k, v in page["series"].items() if v is None], ["cards", "night_cost", "job_runs"])
        self.assertEqual(pp.render(page).count("The record can’t be read, so there is nothing to draw."), 3)
        self.assertIsNone(pv.build(page)["series"]["cards"])


class DaysAreKept(Case):
    def kept(self) -> dict:
        return json.loads((self.m.state / "proof-page" / "hook-days.json").read_text(encoding="utf-8"))["days"]

    def test_a_kept_day_is_not_read_again(self):
        self.session(*(hook_record(local(-d, 12)) for d in (1, 2, 5)))
        first = self.series("failed_hooks")
        self.assertEqual(sorted(first), [date(5), date(2), date(1)])
        # Every transcript but yesterday's is gone. The days read before still stand.
        self.session(hook_record(local(-1, 12)))
        self.assertEqual(self.series("failed_hooks"), first)
        # The next day, only the day that is new is read.
        self.session(hook_record(local(0, 12)), hook_record(local(-3, 12), code=1))
        later = self.series("failed_hooks", now=local(1, 9))
        self.assertEqual(later, {**first, date(0): {"runs": 1, "failed": 0}})

    def test_a_day_that_could_not_be_read_is_tried_again_a_day_later(self):
        good = hook_record(local(-4, 12))
        path = self.session(hook_record(local(-1, 12)), good)
        path.write_text(path.read_text(encoding="utf-8") + json.dumps(good)[:-9] + "\n", encoding="utf-8")
        os.utime(path, (NOW - 9e4, NOW - 9e4))
        self.assertEqual(sorted(self.series("failed_hooks")), [date(1)])
        self.assertEqual(self.kept()[date(4)], {"tried": NOW})
        self.session(hook_record(local(-1, 12)), good)
        self.assertNotIn(date(4), self.series("failed_hooks", now=NOW + 3600))
        self.assertIn(date(4), self.series("failed_hooks", now=NOW + 86400))

    def test_looking_reads_no_old_day_and_writes_nothing(self):
        self.session(hook_record(local(-1, 12)), hook_record(local(-2, 12)))
        before = sorted(self.m.state.rglob("*"))
        page = self.m.page()
        self.assertEqual([p["date"] for p in page["series"]["failed_hooks"]["points"]], [date(1)])
        self.assertEqual(sorted(self.m.state.rglob("*")), before)

    def test_a_day_just_over_is_shown_and_not_kept_yet(self):
        self.session(hook_record(local(-1, 12)))
        self.assertIn(date(1), self.series("failed_hooks", now=local(0, 0, 30)))
        self.assertNotIn(date(1), self.kept())
        self.series("failed_hooks", now=local(0, 1, 30))
        self.assertIn(date(1), self.kept())

    def test_a_kept_file_that_says_something_else_is_read_again(self):
        self.session(hook_record(local(-1, 12)), hook_record(local(-2, 12)))
        for bad in ("{", "[]", json.dumps({"days": 3}), json.dumps({"days": {date(2): 3}}),
                    json.dumps({"days": {date(2): {"runs": "9", "failed": 0}}}), json.dumps({"days": {date(2): {"runs": 1, "failed": 5}}}),
                    json.dumps({"days": {date(2): {"runs": 1e9, "failed": 0}}}), json.dumps({"days": {date(2): {"tried": NOW * 2}}}),
                    json.dumps({"days": {date(2): {"tried": 10 ** 400}}})):
            self.m.write("proof-page/hook-days.json", {})
            (self.m.state / "proof-page" / "hook-days.json").write_text(bad, encoding="utf-8")
            self.assertEqual(self.series("failed_hooks")[date(2)], {"runs": 1, "failed": 0}, bad)


# Every word a view may hold, written out: this list is what its reader was
# promised, and a test that read it from the code would pass with anything on it.
WORDS = set("""
PROVEN UNCHECKED STALE FAILED passed failed none not_reached
jobs capture card_shape card_quality dreaming search recall crickets
dead_daemon lapsed_login missed_night lost_card stale_index refused_hook
schema built_at links drills series missed checks key link state at until numbers
failed_hooks cards night_cost job_runs from to points date runs faults spent_usd cap_usd
days other job times due_at stopped stopped_no_price night
open broken stages daemon_answers self_test refused notes violations
new_good new older_true older older_compared had kept changed gate slow index_fresh
nights given_unused unknown accepted by_event by_exit doctor ok warn fail unverified
session trace card removal index embed ask hidden
session_start user_prompt_submit pre_tool_use post_tool_use stop subagent_stop pre_compact session_end
1 2 126 127 not_started out_of_time
backup canary card-grades corpus-scorecard dream dreaming-check field-brief health-scorecard inbox-digest
machinery-doctor memory-health memory-index-reset metrics-push morning-note proof-drills proof-page recall-misses
retrieval-gate-nightly rotate-logs vault-lint weekly-email
""".split())


def words(v):
    """Every string in it, names of fields too."""
    if isinstance(v, dict):
        for k, x in v.items():
            yield k
            yield from words(x)
    elif isinstance(v, list):
        for x in v:
            yield from words(x)
    elif isinstance(v, str):
        yield v


def places(v, at=()):
    """The way to every value in it."""
    yield at
    for k, x in v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ():
        yield from places(x, at + (k,))


def put(view: dict, at: tuple, value) -> dict:
    out = copy.deepcopy(view)
    into = out
    for k in at[:-1]:
        into = into[k]
    into[at[-1]] = value
    return out


class OnlyNumbersInTheView(Case):
    def full(self) -> None:
        """A machine with something in every field."""
        self.counts(date(2), date(0))
        self.nights(nights={date(1): {"spent_usd": 3.5, "cap_usd": 25.0, "stops": {"a": {
            "check": "canary", "why": "the cap", "first": t.iso(NOW - 9e3)}}}})
        self.digest({"job": "dream", "ran": True, "exit_code": 1, "ts": local(-2, 12)})
        self.session(hook_record(local(-1, 12), code=127), hook_record(local(-1, 13)))
        self.m.edit("missed-runs.json", gaps=[{"job": j, "due_at": local(-d, 2), "noticed_at": local(-d, 8), "why": "no-cycle"}
                                              for j, d in (("canary", 1), ("canary", 3), ("dream", 2), ("a-job-of-mine", 2))])
        self.m.write(f"{pp.DRILLS}/latest.json", {"at": NOW - 60, "drills": [
            {"key": d.key, "caught": True, "why": "seen"} for d in proof_drills.DRILLS]})

    def assertClean(self, view: dict) -> None:
        text = json.dumps(view)
        self.assertNotIn(MARK, text)
        left = {w for w in words(view) if w not in WORDS and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", w)}
        self.assertEqual(left, set())

    def test_what_a_good_day_gives(self):
        self.full()
        v = pv.build(self.built())
        self.assertClean(v)
        self.assertEqual((v["schema"], v["built_at"]), (1, int(NOW)))
        self.assertEqual([x["key"] for x in v["links"]], KEYS)
        links = {x["key"]: x for x in v["links"]}
        self.assertEqual({k: x["numbers"] for k, x in links.items()}, {
            "jobs": {"missed": 4, "older": 0, "open": 0, "broken": 0},
            "capture": {"stages": dict.fromkeys(("session", "trace", "card", "removal"), "passed"), "daemon_answers": True,
                        "self_test": "passed", "refused": 0},
            "card_shape": {"notes": 12, "violations": 0},
            "card_quality": {"new_good": 10, "new": 10, "older_true": 5, "older": 5, "older_compared": 5},
            "dreaming": {"had": 2, "kept": 2, "changed": 4},
            "search": {"stages": dict.fromkeys(("index", "embed", "ask", "hidden"), "passed"), "gate": "passed", "slow": False,
                       "daemon_answers": True, "index_fresh": True},
            "recall": {"nights": 7, "missed": 7, "given_unused": 0, "unknown": 14, "accepted": True},
            "crickets": {"date": NIGHT, "runs": 2, "failed": 1, "refused": 0, "by_event": {"session_start": 1},
                         "by_exit": {"127": 1}, "doctor": {"ok": 5, "warn": 0, "fail": 0, "unverified": 0}}})
        self.assertEqual((links["dreaming"]["state"], links["dreaming"]["until"]), ("PROVEN", int(local(1, 6))))
        self.assertEqual(v["missed"], {"days": 7, "other": 1, "jobs": [
            {"job": "canary", "times": 2, "due_at": int(local(-1, 2))}, {"job": "dream", "times": 1, "due_at": int(local(-2, 2))}]})
        self.assertEqual(v["checks"], {"stopped": 1, "stopped_no_price": 0, "night": NIGHT, "spent_usd": 3.5, "cap_usd": 25.0})
        self.assertEqual(v["series"]["job_runs"]["points"], [{"date": date(2), "runs": 1, "faults": 1}])
        self.assertEqual([d["link"] for d in v["drills"]], ["capture", "card_quality", "jobs", "dreaming", "search", "crickets"])

    def test_text_planted_in_every_record_stays_behind(self):
        """Each source, holding words where its own words go, on a day when
        everything failed and so every row has the most to say."""
        self.full()
        q, s = f"{MARK} note", self.m.state
        self.m.edit("missed-runs.json", gaps=[{"job": q, "due_at": local(-1, 2), "noticed_at": local(-1, 8), "why": q}],
                    jobs={q: {"since": 0, "through": NOW}, "dream": {"since": 0, "through": NOW}})
        self.m.edit("last-cycle.json", refused=[{"file": q, "reason": q}], missed_error=q, outcomes=[{"job": q}])
        self.m.ran("dream", local(0, 3), failed=True, error=q)
        self.m.canary(broken="card", stages=("session", "trace", "card"), said=q)
        rec = nr.read(s / f"canary/{NIGHT}.json")
        self.m.write(f"canary/{NIGHT}.json", {**rec, "stages": [{**x, "detail": q, "title": q} for x in rec["stages"]]})
        self.m.status["health"]["probe"].update(ok=False, error=q)
        self.m.status["health"]["contract"].update(state=q, why=q)
        self.m.status["health"]["index"].update(fresh=False, path=q)
        self.m.write(f"{pp.SHAPE}/latest.json", {"at": NOW, "ran": True, "clean": False, "said": f"3 violation(s) across 9 notes {q}"})
        self.m.grades(stale=2, stopped=q)
        self.m.edit(f"{pp.card_grades.CHECK}/{NIGHT}.json", older=[
            {"card": q, "graded": True, "stale": True, "why": q, "claim": q, "compared_with": [q]}])
        self.m.edit(f"{pp.dreaming_check.CHECK}/{NIGHT}.json", lost=[{"id": q, "still_in_a_card": False}], ran=[q],
                    before={"at": local(0, 2), "answered": [q, "b"], "problem": ""}, after={"at": local(0, 4), "answered": ["b"], "problem": ""})
        nr.write(self.m.memory / "diagnostics" / "health" / "latest_retrieval_gate.json",
                 {"at": t.iso(local(0, 4)), "verdict": q, "measured": True, "note": q})
        nr.write(self.m.root / "engine" / "recall-misses" / f"{date(0)}.json",
                 {"night": date(0), "counts": {"missed": 1, "given_unused": 0, "unknown": 2, "excluded": {q: 1}, q: 4}, "cards": [q]})
        self.session(hook_record(local(-1, 12), code=127, event=MARK, name=MARK), hook_record(local(-1, 13), code=99, name=MARK), hook_record(local(-1, 14)))
        self.m.write("machinery-doctor/latest.json", {"at": local(0, 6), "failing": [MARK, q], "summary": {"OK": 5, "WARN": 0, "FAIL": 1, "UNVERIFIED": 0}, q: q})
        self.digest({"job": q, "ran": True, "exit_code": q, "ts": local(-2, 12), "said": q})
        self.nights(nights={date(1): {"spent_usd": 3.5, "cap_usd": 25.0, q: q, "stops": {q: {"check": q, "why": q, "first": t.iso(NOW - 9e3)}}},
                            q: {"spent_usd": 1.0, "cap_usd": 1.0}})
        folder = self.m.memory / "diagnostics" / "health"
        (folder / "history.jsonl").write_text(json.dumps({"date": q, "report": "health-scorecard", "body": q, "sections": [
            {"title": q, "readings": [{"label": "class populations", "value": 7}]}]}) + "\n", encoding="utf-8")
        self.m.write(f"{pp.DRILLS}/latest.json", {"at": NOW - 60, "drills": [
            {"key": d.key, "caught": False, "why": q} for d in proof_drills.DRILLS] + [{"key": q, "caught": True, "why": q}]})
        self.m.write("proof-page/hook-days.json", {"days": {q: {"runs": 3, "failed": 1}, date(5): {"runs": 3, "failed": 1, "why": q}}})
        page = self.built()
        self.assertIn(MARK, json.dumps(page))  # it did reach the page
        view = pv.build(page)
        self.assertClean(view)
        self.assertEqual((view["missed"]["jobs"], view["missed"]["other"]), ([], 1))
        crickets = next(x for x in view["links"] if x["key"] == "crickets")["numbers"]
        self.assertEqual((crickets["by_event"], crickets["by_exit"]), ({"other": 1, "session_start": 1}, {"127": 1, "other": 1}))

    def test_nothing_else_gets_past_the_gate(self):
        """Put something that has no place there at every place there is."""
        self.full()
        good = pv.build(self.built())
        pv.check(good)
        ways = [at for at in places(good) if at]
        self.assertGreater(len(ways), 150)
        for at in ways:
            for bad in (f"{MARK} a sentence", "/home/x/note.md", "http://door.invalid", -1, float("nan"), float("inf"), 10 ** 12,
                        [MARK], {MARK: 1}, {"why": MARK}):
                with self.subTest(at=at, bad=bad), self.assertRaises(pv.Refused) as e:
                    pv.check(put(good, at, bad))
                self.assertNotIn(MARK, str(e.exception))
        for at in [()] + ways:
            v = good
            for k in at:
                v = v[k]
            if isinstance(v, dict):
                for more in ({"why": 1}, {MARK: 1}, {"name": "canary"}):
                    with self.subTest(at=at, more=more), self.assertRaises(pv.Refused) as e:
                        pv.check(put(good, at, {**v, **more}) if at else {**v, **more})
                    self.assertNotIn(MARK, str(e.exception))
        # A word from the lists, somewhere it has no business.
        for at, word in ((("links", 0, "state"), "canary"), (("links", 0, "key"), "capture"), (("drills", 0, "link"), "dream"),
                         (("missed", "jobs", 0, "job"), "a-job-of-mine"), (("links", 7, "numbers", "by_event"), {"127": 1}),
                         (("series", "cards", "from"), "2026-13-01"), (("schema",), 2), (("links", 0, "numbers", "missed"), True)):
            with self.subTest(at=at), self.assertRaises(pv.Refused):
                pv.check(put(good, at, word))

    def test_a_view_that_is_refused_is_not_written(self):
        self.full()
        page = self.built()
        path = self.m.state / pp.PAGE / pv.NAME
        self.assertTrue(pv.save(page, path))
        kept = path.read_bytes()
        self.assertLess(len(kept), 8192)
        self.assertEqual(json.loads(kept), pv.build(page))
        page["rows"][0]["facts"]["why"] = f"{MARK} a sentence"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            out = pp.save(page, self.m.state)
        self.assertEqual(path.read_bytes(), kept)
        self.assertTrue(out.is_file())  # the page is still built
        self.assertIn("view.json was not written", err.getvalue())
        self.assertNotIn(MARK, err.getvalue())
        # Nor does a disk that won't take the file stop the page.
        del page["rows"][0]["facts"]["why"]
        with mock.patch.object(pv.os, "replace", side_effect=PermissionError), contextlib.redirect_stderr(err):
            self.assertFalse(pv.save(page, path))
        self.assertEqual(path.read_bytes(), kept)

    def test_what_is_not_known_is_null_and_never_zero(self):
        # Evidence that has aged out takes its numbers with it.
        v = pv.build(self.built(now=local(9, 9)))
        self.assertEqual({x["state"] for x in v["links"]}, {"STALE"})
        self.assertEqual({x["key"]: x["numbers"] for x in v["links"] if x["numbers"]}, {
            # Only what the daemon says of itself now is current.
            "capture": {"stages": None, "daemon_answers": True, "self_test": "none", "refused": 0},
            "search": {"stages": None, "gate": "none", "slow": False, "daemon_answers": True, "index_fresh": True}})
        for name in ("missed-runs.json", "spend-ledger.json"):
            (self.m.state / name).write_text("{", encoding="utf-8")
        v = pv.build(self.built())
        self.assertEqual((v["missed"], v["checks"], v["series"]["night_cost"], v["links"][0]["numbers"]), (None,) * 4)


class BadRecordsNeverStopThePage(Case):
    def test_a_ledger_with_odd_values(self):
        for night in ({"spent_usd": 10 ** 400, "cap_usd": 1}, {"spent_usd": 1, "cap_usd": 1, "stops": {"a": {"check": ["x"], "why": "w", "first": ""}}},
                      {"spent_usd": 1, "cap_usd": 1, "stops": {"a": {"check": None, "why": "w", "first": ""}}},
                      {"spent_usd": 1, "cap_usd": 1, "stops": {"a": {"check": "x", "why": [], "first": ""}}}):
            self.nights(nights={date(1): night})
            page = self.built()
            self.assertIn("The spend ledger can&#x27;t be read, so no check may spend.", pp.render(page))
            self.assertIsNone(pv.build(page)["checks"])

    def test_one_bad_hook_record_costs_its_own_day_and_no_chart(self):
        self.counts(date(3), date(0))
        self.session({**hook_record(local(-5, 12)), "uuid": ["x"]}, hook_record(local(-4, 12)), hook_record(local(-1, 12)))
        self.assertEqual(sorted(self.series("failed_hooks")), [date(4), date(1)])
        with mock.patch.object(ph.crickets_row, "hooks_by_day", wraps=ph.crickets_row.hooks_by_day) as read:
            self.built(now=NOW + 3600)
        self.assertEqual(list(read.call_args[0][1]), [])  # nothing is read again an hour later
        self.session({**hook_record(local(-1, 12)), "uuid": ["x"]})
        self.assertEqual(len(self.built()["series"]["cards"]["points"]), 2)
        with mock.patch.object(pp.crickets_row, "row", side_effect=RuntimeError):
            self.assertEqual(len(self.built()["series"]["cards"]["points"]), 2)


class EveryCardInEveryState(Case):
    def card(self, key: str, now=NOW) -> str:
        """What a reader sees on the card, folded parts included."""
        text = pp.render(self.built(now))
        got = re.search(rf'<article class="card (\w+)" id="card-{key}" data-state="(\w+)".*?</article>', text, re.S)
        self.kind, self.state = got.group(1), got.group(2)
        return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", got.group(0))).split())

    def says(self, key: str, state: str, *words, not_=(), now=NOW) -> str:
        text = self.card(key, now)
        self.assertEqual((self.state, self.kind), (state, {"PROVEN": "ok", "FAILED": "act", "STALE": "old", "UNCHECKED": "look"}[state]), text)
        for w in words:
            self.assertIn(w, text)
        for w in not_:
            self.assertNotIn(w, text)
        return text

    def test_proven(self):
        self.says("jobs", "PROVEN", "0 missed in 7 days.")
        self.says("capture", "PROVEN", "its card came out", "Noted passed", "Removed passed")
        self.says("card_shape", "PROVEN", "12 notes, all readable.")
        self.says("card_quality", "PROVEN", "Graded on 17 Dec: 10 of 10 new cards are good, 5 of 5 older ones still true.", "All of those 5")
        self.says("dreaming", "PROVEN", "Kept 2 of 2 answers it had, while changing 4 cards.")
        self.says("search", "PROVEN", "found, and hidden from other sessions", not_=["ran out of time"])
        self.says("recall", "PROVEN", "In the last 7 nights, dreaming listed 21 cards", "7 missed", "0 shown, not used", "14 can’t tell")
        self.says("crickets", "PROVEN", "No hook failed on 16 Dec, in 1 run.", "The machinery doctor found no failure.")
        self.m.canary(ask_needed_longer=True)
        self.says("search", "PROVEN", "The first try ran out of time, so a real session would have missed the card.")

    def test_failed_says_the_real_reason(self):
        self.m.ran("canary", local(-1, 3))
        self.m.edit("missed-runs.json", gaps=[{"job": "canary", "due_at": local(0, 2), "noticed_at": local(0, 8), "why": "no-cycle"}])
        self.says("jobs", "FAILED", "1 missed in 7 days.", "canary due 17 Dec, 02:00, not run since", "off or asleep")
        self.m.ran("dream", local(0, 3), failed=True)
        self.says("jobs", "FAILED", "1 job needs a look.", "dream failed on its last run")
        self.m.canary(broken="trace", stages=("session", "trace", "removal"))
        self.says("capture", "FAILED", "stopped at its trace stage: it broke", "Noted passed", "Traced failed", "Filed not reached",
                  not_=["its card came out"])
        self.m.write(f"{pp.SHAPE}/latest.json", {"at": NOW, "ran": True, "clean": False, "said": "3 violation(s) across 12 notes"})
        self.says("card_shape", "FAILED", "3 violation(s) across 12 notes", not_=["readable"])
        self.m.grades(new_good=2, stale=1)
        self.says("card_quality", "FAILED", "2 of 10 new cards are good, 4 of 5 older ones still true", "o0 is out of date: it moved")
        self.m.edit(f"{pp.dreaming_check.CHECK}/{NIGHT}.json", after={"at": local(0, 4), "answered": ["a"], "problem": ""},
                    lost=[{"id": "b", "still_in_a_card": False}])
        self.says("dreaming", "FAILED", "Kept 1 of 2 answers it had", "Lost 1 of 2 answers: b")
        self.m.status["health"]["index"] = {"fresh": False, "last_at": t.iso(local(0, 1))}
        self.says("search", "FAILED", "The index is stale", not_=["found no loss"])
        (self.m.root / "engine" / "recall-misses" / f"{date(1)}.json").write_text("{", encoding="utf-8")
        self.says("recall", "FAILED", "can't be read", "16 Dec")
        self.m.edit("machinery-doctor/latest.json", failing=["backup-push"], summary={"OK": 4, "WARN": 0, "FAIL": 1, "UNVERIFIED": 0})
        self.says("crickets", "FAILED", "No hook failed on 16 Dec", "backup-push", not_=["found no failure"])

    def test_out_of_date_draws_nothing_old_as_current(self):
        for key in KEYS:
            text = self.says(key, "STALE", now=local(9, 9))
            # These two only look back a week, so what they find has no date.
            self.assertIn("No proof" if key in ("recall", "crickets") else "Out of date", text)
            self.assertNotIn("yet", text)
            for old in ("its card came out", "10 of 10", "2 of 2", "readable", "index is up to date", "passed"):
                self.assertNotIn(old, text)
        self.says("capture", "STALE", "no canary ran on the night of 25 Dec; the newest is 16 Dec", now=local(9, 9))

    def test_unchecked(self):
        self.m.accept("")
        self.says("recall", "UNCHECKED", "7 missed", "These counts wait for you to accept how they are sorted.", "recall_counts_accepted")
        self.m.edit(f"{pp.dreaming_check.CHECK}/{NIGHT}.json", changed=0)
        self.says("dreaming", "UNCHECKED", "no card changed", not_=["while changing"])

    def test_why_hooks_failed_is_only_said_of_all_when_it_is_true_of_all(self):
        gone = [hook_record(local(-1, h), code=127, event="Stop") for h in (10, 11)]
        self.session(*gone, hook_record(local(-1, 9)))
        self.says("crickets", "FAILED", "2 of 3 hook runs failed on 16 Dec. Each time, the command wasn’t there to run.",
                  "2 at the end of a turn", "kill-switch at Stop, exit 127")
        self.session(*gone, hook_record(local(-1, 12), code=1))
        self.says("crickets", "FAILED", "2 times the command wasn’t there to run; 1 time it stopped with an error.", not_=["Each time"])
        self.session(hook_record(local(-1, 12), code=1))
        self.says("crickets", "FAILED", "1 of 1 hook run failed on 16 Dec. It stopped with an error.", not_=["wasn’t there", "Each time"])

    def test_a_long_reason_is_folded_and_whole(self):
        lost = [f"answer-number-{i}" for i in range(40)]
        self.m.write(f"{pp.SHAPE}/latest.json", {"at": NOW, "ran": True, "clean": False, "said": "; ".join(lost)})
        self.says("card_shape", "FAILED", "Read it all", "; ".join(lost))
        self.m.edit(f"{pp.dreaming_check.CHECK}/{NIGHT}.json", questions=40, before={"at": local(0, 2), "answered": lost, "problem": ""},
                    after={"at": local(0, 4), "answered": [], "problem": ""}, lost=[{"id": x, "still_in_a_card": False} for x in lost])
        self.says("dreaming", "FAILED", "Kept 0 of 40 answers it had")

    def test_every_missed_run_is_listed_when_the_jobs_ran_again_too(self):
        gaps = [{"job": f"job-{i}", "due_at": local(-3, 2), "noticed_at": local(-3, 8), "why": "skipped"} for i in range(9)]
        self.m.edit("missed-runs.json", gaps=gaps, jobs={f"job-{i}": {"since": 0, "through": NOW} for i in range(9)})
        for i in range(9):
            self.m.ran(f"job-{i}", local(0, 3))
        self.says("jobs", "PROVEN", "9 missed in 7 days, and run since.", *(f"job-{i} due 14 Dec, 02:00" for i in range(9)))
        # One of them is switched off, and never ran again.
        self.m.ran("job-3", local(-5, 3))
        self.m.edit("missed-runs.json", jobs={f"job-{i}": {"since": 0, "through": NOW} for i in range(9) if i != 3})
        self.says("jobs", "PROVEN", "9 missed in 7 days, and run since or switched off.", "job-3 due 14 Dec, 02:00, switched off since")

    def test_a_job_down_for_weeks_did_not_miss_them_all_this_week(self):
        self.m.ran("canary", local(-20, 3))
        self.m.edit("missed-runs.json", gaps=[{"job": "canary", "due_at": local(-d, 2), "noticed_at": local(-d, 8), "why": "no-cycle"}
                                              for d in range(20)])
        self.says("jobs", "FAILED", "7 missed in 7 days, and 13 before that, not run since.", "canary due 28 Nov, 02:00, not run since")
        view = pv.build(self.built())
        self.assertEqual(view["links"][0]["numbers"], {"missed": 7, "older": 13, "open": 20, "broken": 0})

    def test_a_canary_from_a_clock_that_was_wrong_is_not_drawn(self):
        self.m.canary(started=t.iso(NOW + 400 * pp.DAY), ask_needed_longer=True)
        for key in ("capture", "search"):
            self.says(key, "STALE", "still to come", not_=["Noted", "Found", "Removed"])
        links = {x["key"]: x["numbers"] for x in pv.build(self.built())["links"]}
        self.assertEqual([links["capture"]["stages"], links["search"]["stages"], links["search"]["slow"]], [None, None, False])

    def test_a_guard_and_a_doctor_are_only_spoken_for_when_they_spoke(self):
        self.session(hook_record(local(-1, 12)), {**hook_record(local(-1, 13)), "attachment": {
            "type": "hook_blocking_error", "hookEvent": "PreToolUse", "toolUseID": "x", "command": "bash /x/hooks/kill-switch/kill-switch.sh"}})
        self.says("crickets", "PROVEN", "A guard said no 1 time, which is its job.", "The machinery doctor found no failure.")
        (self.m.state / "machinery-doctor" / "latest.json").unlink()
        self.says("crickets", "STALE", not_=["found no failure"])


class TheLook(Case):
    def test_a_link_is_in_the_column_its_state_puts_it_in(self):
        self.m.grades(stale=1)
        self.m.accept("")
        text = pp.render(self.built())
        needs, working = text.split('<section id="needs">')[1].split('<section id="working">')
        at = [needs.index(f'id="{x}"') for x in ("card-card_quality", "card-recall", "drills")]
        self.assertEqual(at, sorted(at))  # worst first, then the drills
        self.assertEqual(sorted(re.findall(r'id="card-(\w+)"', working)), sorted(set(KEYS) - {"card_quality", "recall"}))
        self.assertIn('<span id="worst"><span class="pill act">', text)
        self.assertIn("<b>6</b> of 8 proven · <b>1</b> failed · <b>1</b> unchecked", text)

    def test_with_nothing_wrong_it_says_so(self):
        self.m.write(f"{pp.DRILLS}/latest.json", {"at": NOW - 60, "drills": [
            {"key": d.key, "caught": True, "why": "seen"} for d in proof_drills.DRILLS]})
        text = pp.render(self.built())
        self.assertIn('id="calm"><p>Nothing. Every link has fresh proof', text)
        self.assertIn('<span id="worst"><span class="pill ok">', text)
        self.assertIn("6 of 6 planted faults caught", text)

    def test_a_drill_that_was_missed_is_the_worst_thing_on_the_page(self):
        self.m.write(f"{pp.DRILLS}/latest.json", {"at": NOW - 60, "drills": [
            {"key": d.key, "caught": d.key != "lost_card", "why": "the fault went unseen: it said all is well"} for d in proof_drills.DRILLS]})
        text = pp.render(self.built())
        self.assertIn('<span id="worst"><span class="pill act">', text)
        self.assertIn("<b>1</b> drill failed", text)
        self.assertIn('id="calm" hidden>', text)
        self.assertIn("5 of 6 planted faults caught", text)
        self.assertIn("<b>A lost card.</b> The fault went unseen", text)
        self.assertIn("not seen on Dreaming", text)

    def test_a_drills_record_that_says_nothing_is_not_six_missed_faults(self):
        (self.m.state / pp.DRILLS).mkdir()
        for bad, says in (("{", "The drills&#x27; record can&#x27;t be read."),
                          (json.dumps({"at": NOW + 400 * pp.DAY, "drills": [{"key": d.key, "caught": True, "why": ""} for d in proof_drills.DRILLS]}),
                           "still to come")):
            (self.m.state / pp.DRILLS / "latest.json").write_text(bad, encoding="utf-8")
            text = pp.render(self.built())
            self.assertIn(says, text)
            for wrong in ("not seen on", "not run yet", "faults caught", "</b> drills failed"):
                self.assertNotIn(wrong, text)
        # A run with no result for one of them.
        self.m.write(f"{pp.DRILLS}/latest.json", {"at": NOW, "drills": [{"key": "dead_daemon", "caught": True, "why": "seen"}]})
        text = pp.render(self.built())
        self.assertIn("1 of 6 planted faults caught", text)
        self.assertEqual(text.count("no result<"), 5)

    def test_a_first_day_says_there_is_no_proof(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            (root / "t").mkdir()
            env = {k: str(root / v) for k, v in {"AGENTM_STATE_DIR": "e", "AGENTM_INSTALL_PREFIX": "p", "AGENTM_CLAUDE_PROJECTS": "t",
                                                 "MEMORY_ROOT": "m", "HOME": "h", "USERPROFILE": "h"}.items()}

            def nobody():
                raise OSError("no daemon")
            with mock.patch.dict(os.environ, env):
                page = pp.build(pp.Evidence(now=NOW, state=root / "s", memory_root=root / "m", ask=nobody), fill=True)
                text = pp.render(page)
                view = pv.build(page)
        self.assertIn("<b>3</b> failed · <b>5</b> no proof<", text)
        for words_ in ("No count in the last 30 days.", "No night has kept its cost yet.", "No job has run on a full day yet.",
                       "That has not run yet."):
            self.assertIn(words_, text)
        self.assertNotIn('id="working"', text)
        self.assertEqual({k: s["points"] for k, s in view["series"].items()}, dict.fromkeys(view["series"], []))

    def test_a_day_with_no_record_is_an_empty_place(self):
        series = {"from": "2026-12-10", "to": "2026-12-13", "points": [
            {"date": "2026-12-10", "failed": 0, "runs": 5}, {"date": "2026-12-13", "failed": 4, "runs": 5}]}
        got = look.columns(series, "Failed", lambda p: p["failed"], str, lambda p: p["date"])
        self.assertEqual(re.findall(r'<div class="(col(?: [^"]*)?)"', got), ["col", "col none", "col none", "col"])
        self.assertEqual(got.count('class="zero"'), 1)
        half = look.columns({**series, "points": series["points"][1:] + [{"date": "2026-12-11", "failed": 1, "runs": 5}]},
                            "Failed", lambda p: p["failed"], str, lambda p: p["date"])
        self.assertEqual(re.findall(r'class="bar" style="height:([\d.]+)%', half), ["25.0", "100.0"])
        self.assertIn('aria-label="Failed: 10 Dec 0, 11 Dec no record, 12 Dec no record, 13 Dec 4"', got)
        points = [{"date": d, "cards": n} for d, n in (("2026-12-01", 5), ("2026-12-02", 6), ("2026-12-09", 8), ("2026-12-11", 9))]
        got = look.line({"points": points}, "Cards")
        self.assertEqual(got.count("<polyline"), 3)  # two gaps, so three pieces
        self.assertIn('points="800.0,', got)          # the ninth is eight tenths of the way from the first to the eleventh

    def test_a_night_is_held_to_its_own_limit(self):
        self.nights(nights={date(3): {"spent_usd": 12.0, "cap_usd": 10.0}, date(2): {"spent_usd": 12.0, "cap_usd": 25.0},
                            date(1): {"spent_usd": 25.0, "cap_usd": 25.0}})
        text = pp.render(self.built())
        self.assertIn("$25 on the night of 16 Dec, within its limit of $25. 1 of 3 nights went over.", text)
        self.assertEqual(text.count('class="bar hot"'), 1)
        for limit in ("$10 limit", "$25 limit"):
            self.assertEqual(text.count(f">{limit}<"), 1)

    def test_text_from_a_record_is_never_markup(self):
        bad = '"><img src=x onerror=alert(1)>'
        self.m.edit("missed-runs.json", gaps=[{"job": bad, "due_at": local(0, 2), "noticed_at": local(0, 8), "why": "skipped"}],
                    jobs={bad: {"since": 0, "through": NOW}})
        self.m.edit("last-cycle.json", refused=[{"file": bad, "reason": bad}])
        self.m.edit(f"{pp.dreaming_check.CHECK}/{NIGHT}.json", lost=[{"id": bad, "still_in_a_card": False}],
                    after={"at": local(0, 4), "answered": ["a"], "problem": ""})
        self.session(hook_record(local(-1, 12), code=9, event=bad, name="x"))
        self.m.write(f"{pp.DRILLS}/latest.json", {"at": NOW, "drills": [
            {"key": d.key, "caught": False, "why": bad} for d in proof_drills.DRILLS]})
        self.nights(nights={date(1): {"spent_usd": 1.0, "cap_usd": 1.0, "stops": {"a": {"check": bad, "why": bad, "first": t.iso(NOW)}}}})
        text = pp.render(self.built())
        self.assertNotIn("<img", text)
        self.assertGreater(text.count("&lt;img src=x"), 5)

    # ── the hard rules of the look ──

    def test_text_is_readable_in_light_and_dark(self):
        def channel(c: float) -> float:
            return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

        def light(value: str) -> float:
            v = value.lstrip("#")
            v = "".join(c * 2 for c in v) if len(v) == 3 else v
            return sum(w * channel(int(v[i:i + 2], 16) / 255) for w, i in ((0.2126, 0), (0.7152, 2), (0.0722, 4)))
        # Text on what it stands on, everywhere the page puts one on the other.
        pairs = """ink/bg mut/bg ink/card mut/card okin/ok okin/okwell actin/act actin/actwell actsub/act act/actin lookin/look
                   lookin/lookwell look/lookin oldin/old oldin/oldwell ok/okin hot/card bg/ink""".split()
        for name, palette in (("light", look._LIGHT), ("dark", look._DARK)):
            colours = dict(re.findall(r"--(\w+):(#[0-9a-f]+);", palette))
            for pair in pairs:
                a, b = sorted((light(colours[c]) for c in pair.split("/")), reverse=True)
                self.assertGreaterEqual((a + 0.05) / (b + 0.05), 4.5, f"{name}: {pair}")

    def test_no_text_is_under_13_px_and_nothing_moves_for_those_who_ask(self):
        sizes = [int(n) for n in re.findall(r"font(?:-size)?:(?:\d+ )?(\d+)px", look._CSS)]
        self.assertGreater(len(sizes), 15)
        self.assertGreaterEqual(min(sizes), 13)
        self.assertNotRegex(pp.render(self.built()), r"<text|style=\"[^\"]*font")
        self.assertIn("@media(prefers-reduced-motion:reduce)", look._CSS)


class Tree(HTMLParser):
    """The page as plain lists, for the stand-in browser below."""
    VOID = {"meta"}

    def __init__(self, text: str):
        super().__init__(convert_charrefs=True)
        self.root = {"tag": "document", "attrs": {}, "kids": []}
        self.open = [self.root]
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        node = {"tag": tag, "attrs": {k: v or "" for k, v in attrs}, "kids": []}
        self.open[-1]["kids"].append(node)
        if tag not in self.VOID:
            self.open.append(node)

    def handle_startendtag(self, tag, attrs):
        self.open[-1]["kids"].append({"tag": tag, "attrs": {k: v or "" for k, v in attrs}, "kids": []})

    def handle_endtag(self, tag):
        assert self.open.pop()["tag"] == tag, tag

    def handle_data(self, data):
        self.open[-1]["kids"].append(data)


# Just enough of a browser to run the page's script: what it asks for that is not
# here throws, so the test fails rather than passes.
BROWSER = r"""
var fs=require('fs'),IN=JSON.parse(fs.readFileSync(0,'utf8')),ticks=[];
function Text(s){this.text=String(s);this.kids=[]}
function El(tag){this.tag=tag;this.attrs={};this.kids=[]}
var P=El.prototype;
function key(k){return'data-'+k}
Object.defineProperties(P,{
 dataset:{get:function(){var a=this.attrs;return new Proxy({},{get:function(_,k){return a[key(k)]},set:function(_,k,v){a[key(k)]=String(v);return true},has:function(_,k){return key(k)in a}})}},
 className:{get:function(){return this.attrs['class']||''},set:function(v){this.attrs['class']=v}},
 hidden:{get:function(){return'hidden'in this.attrs},set:function(v){if(v)this.attrs.hidden='';else delete this.attrs.hidden}},
 classList:{get:function(){var n=this;function l(){return n.className.split(/\s+/).filter(Boolean)}
  return{contains:function(c){return l().indexOf(c)>=0},add:function(c){if(l().indexOf(c)<0)n.className=l().concat(c).join(' ')},
   remove:function(){var a=[].slice.call(arguments);n.className=l().filter(function(c){return a.indexOf(c)<0}).join(' ')}}}},
 textContent:{get:function(){return this.kids.map(function(k){return k instanceof Text?k.text:k.textContent}).join('')},set:function(v){this.kids=v===''?[]:[new Text(v)]}},
 content:{get:function(){return this}},firstChild:{get:function(){return this.kids[0]}},
 nextSibling:{get:function(){var s=this.up.kids;return s[s.indexOf(this)+1]||null}}});
P.getAttribute=function(k){return k in this.attrs?this.attrs[k]:null};P.setAttribute=function(k,v){this.attrs[k]=String(v)};
P.take=function(){if(this.up)this.up.kids.splice(this.up.kids.indexOf(this),1);this.up=null};
P.insertBefore=function(n,at){if(n.take)n.take();var i=at?this.kids.indexOf(at):this.kids.length;if(i<0)throw Error('not a child');this.kids.splice(i,0,n);n.up=this};
P.append=function(){for(var i=0;i<arguments.length;i++)this.insertBefore(arguments[i]instanceof El?arguments[i]:new Text(arguments[i]),null)};
P.replaceWith=function(n){this.up.insertBefore(n,this);this.take()};
P.cloneNode=function(){return make(plain(this))};
P.is=function(sel){var n=this;return sel.split(',').some(function(s){var m=s.trim().match(/[#.]?[\w-]+|\[[\w-]+\]/g);if(m.join('')!==s.trim())throw Error('selector '+s);
 return m.every(function(x){return x[0]==='.'?n.classList.contains(x.slice(1)):x[0]==='#'?n.attrs.id===x.slice(1):x[0]==='['?x.slice(1,-1)in n.attrs:n.tag===x})})};
P.querySelectorAll=function(sel){var out=[];(function go(n){n.kids.forEach(function(k){if(k instanceof El&&k.tag!=='template'){if(k.is(sel))out.push(k);go(k)}})})(this);return out};
P.querySelector=function(sel){return this.querySelectorAll(sel)[0]||null};
function plain(n){return n instanceof Text?n.text:{tag:n.tag,attrs:Object.assign({},n.attrs),kids:n.kids.map(plain)}}
function make(o){if(typeof o==='string')return new Text(o);var n=new El(o.tag);n.attrs=o.attrs;o.kids.forEach(function(k){n.insertBefore(make(k),null)});return n}
var root=make(IN.tree),document=root;
root.getElementById=function(v){var got=null;(function go(n){n.kids.forEach(function(k){if(k instanceof El){if(k.attrs.id===v)got=got||k;go(k)}})})(root);return got};
root.createElement=function(t){return new El(t)};root.addEventListener=function(){};
Date.now=function(){return IN.clock*1000};
var script=root.querySelectorAll('script').map(function(s){return s.textContent}).join(';');
new Function('document','setInterval',script)(document,function(f){ticks.push(f)});
IN.later.forEach(function(c){IN.clock=c;ticks.forEach(function(f){f()})});
function seen(n){return n instanceof Text?n.text:n.hidden||/^(script|style|template|svg)$/.test(n.tag)?'':' '+n.kids.map(seen).join('')+' '}
var cards={};root.querySelectorAll('article').forEach(function(c){if(c.attrs.id)cards[c.attrs.id]={state:c.dataset.state,cls:c.className,hidden:c.hidden,text:seen(c).replace(/\s+/g,' ').trim(),
 column:(function(n){while(n&&n.tag!=='section')n=n.up;return n&&n.attrs.id})(c)}});
var w=root.getElementById('worst').querySelector('.pill');
console.log(JSON.stringify({cards:cards,worst:w.textContent,pill:w.className,sum:root.getElementById('sum').textContent,
 needs:root.getElementById('needs').querySelectorAll('article').map(function(a){return a.attrs.id}),
 stops:root.querySelectorAll('[data-stop]').map(function(s){return s.dataset.state+' '+s.className+' '+s.querySelector('.word').textContent}),
 drills:root.querySelectorAll('[data-drill]').map(function(s){return s.dataset.state+' '+s.className})}));
"""


@unittest.skipUnless(shutil.which("node"), "needs node to run the page's script")
class LeftOpen(Case):
    """The page's own script, run: an open page must not go on saying Proven."""

    def open(self, *later, now=NOW, change=lambda page: None) -> dict:
        page = self.built(now)
        change(page)
        r = subprocess.run([shutil.which("node"), "-e", BROWSER], input=json.dumps(
            {"tree": Tree(pp.render(page)).root, "clock": now, "later": later}), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def drill(self, at=NOW - 60, missed="") -> None:
        self.m.write(f"{pp.DRILLS}/latest.json", {"at": at, "drills": [
            {"key": d.key, "caught": d.key != missed, "why": "went unseen" if d.key == missed else "seen"} for d in proof_drills.DRILLS]})

    def test_while_the_evidence_stands_nothing_changes(self):
        self.drill()
        got = self.open(local(1, 6) - 60)
        self.assertEqual((got["worst"], got["pill"], got["sum"]), ("Proven", "pill ok", "8 of 8 proven"))
        self.assertEqual(got["needs"], ["calm", "drills"])
        self.assertFalse(got["cards"]["calm"]["hidden"])

    def test_at_its_limit_a_link_goes_out_of_date_everywhere(self):
        self.drill()
        # Six in the morning: last night's four checks stop counting together.
        got = self.open(local(1, 6) - 1, local(1, 6))
        gone = ("capture", "card_quality", "dreaming", "search")
        for key in KEYS:
            c = got["cards"][f"card-{key}"]
            want = ("STALE", "needs") if key in gone else ("PROVEN", "working")
            self.assertEqual((c["state"], c["column"]), want, key)
        text = got["cards"]["card-dreaming"]
        self.assertIn("Out of date since 18 Dec, 06:00. What it said until then:", text["text"])
        self.assertEqual(set(text["cls"].split()), {"card", "old", "flipped"})  # `flipped` hides its drawing
        self.assertIn(".flipped .draw{display:none}", look._CSS)
        self.assertEqual((got["worst"], got["pill"], got["sum"]), ("Out of date", "pill old", "4 of 8 proven · 4 out of date"))
        self.assertTrue(got["cards"]["calm"]["hidden"])
        self.assertEqual(sorted(s.split()[0] for s in got["stops"]), ["PROVEN"] * 4 + ["STALE"] * 4)
        self.assertEqual(got["needs"][-1], "drills")

    def test_a_failed_link_goes_out_of_date_where_it_is(self):
        self.m.grades(stale=1)
        got = self.open(local(1, 6))
        c = got["cards"]["card-card_quality"]
        self.assertEqual((c["state"], c["column"]), ("STALE", "needs"))
        self.assertIn("What it said until then:", c["text"])
        self.assertIn("o0 is out of date: it moved", c["text"])
        self.assertEqual(got["worst"], "Out of date")

    def test_drills_that_expire_leave_what_a_fresh_page_would_say(self):
        end = NOW + 120
        for missed in ("", "lost_card"):
            for accepted, worst, pill in (("2026-12-15", "Proven", "ok"), ("", "Unchecked", "look")):
                with self.subTest(missed=missed, accepted=accepted):
                    self.m.accept(accepted)
                    self.drill(at=end - pp.DRILLS_LIMIT, missed=missed)
                    self.assertEqual(self.open()["worst"], "Failed" if missed else worst)
                    got, fresh = self.open(end), self.open(now=end)
                    for g in (got, fresh):
                        self.assertEqual((g["worst"], g["pill"]), (worst, f"pill {pill}"))
                        self.assertNotIn("went unseen", g["cards"]["drills"]["text"].split("What each link said")[0].lower())
                    self.assertEqual((got["sum"], got["cards"]["calm"]["hidden"]), (fresh["sum"], fresh["cards"]["calm"]["hidden"]))
                    self.assertEqual(set(got["drills"]), {"STALE old"})

    def test_drills_that_never_ran_are_not_called_old(self):
        got = self.open(local(1, 6))
        self.assertIn("That has not run yet.", got["cards"]["drills"]["text"])

    def test_the_header_counts_what_a_fresh_page_counts(self):
        """Every hour for ten days, on a page nobody rebuilt."""
        self.drill(missed="lost_card")
        self.m.accept("")
        for hour in range(1, 240, 13):
            when = NOW + hour * 3600
            got = self.open(when)
            aged = [pp.aged(r, when)["state"] for r in self.built()["rows"]]
            self.assertTrue(got["sum"].startswith(f"{aged.count('PROVEN')} of 8 proven"), got["sum"])
            self.assertEqual([got["cards"][f"card-{k}"]["state"] for k in KEYS], aged, hour)


if __name__ == "__main__":
    unittest.main()
