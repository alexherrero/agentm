#!/usr/bin/env python3
"""Tests for the console's HTML page: `console_page.py`, and the data
`console.py` gathers for it. All data here is made up, and every source that
could read live state is pointed at a temporary folder.

Run: python3 -m unittest scripts.test_console_page
"""
from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
_SKILL = _REPO / "harness" / "skills" / "console"
for _p in (_SKILL / "scripts", _HERE, _HERE / "health", _REPO / "harness" / "skills" / "memory" / "scripts"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import console as c  # noqa: E402
import console_page as cp  # noqa: E402

SECTIONS = ("Latest brief", "Health", "Plans", "Board drift", "Spend", "Runner jobs",
            "Memory activity", "Machinery", "Vault doctor", "Vault lint")
NOW = datetime.datetime(2026, 3, 10, 12, 0).timestamp()


class _Done:
    def __init__(self, stdout="", returncode=0, stderr=""):
        self.stdout, self.returncode, self.stderr = stdout, returncode, stderr


class _Temp(unittest.TestCase):
    """Every path a source could read is a folder of this test's own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home, self.vault, self.crickets = self.tmp / "home", self.tmp / "vault", self.tmp / "crickets"
        for d in (self.home, self.vault, self.tmp / "runner" / "jobs", self.crickets / "src" / "github-projects" / "scripts",
                  self.crickets / "src" / "obsidian-vault" / "scripts"):
            d.mkdir(parents=True)
        (self.crickets / "src" / "github-projects" / "scripts" / "check_project_sync.py").write_text("", "utf-8")
        (self.crickets / "src" / "obsidian-vault" / "scripts" / "doctor_vault.py").write_text("", "utf-8")
        env = patch.dict(os.environ, {
            "HOME": str(self.home), "USERPROFILE": str(self.home), "MEMORY_ROOT": str(self.vault),
            "AGENTM_STATE_DIR": str(self.tmp / "state"), "AGENTM_INSTALL_PREFIX": str(self.tmp / "prefix"),
            "AGENTM_RUNNER_HOME": str(self.tmp / "runner"), "CRICKETS_SCRIPTS_DIR": str(self.crickets),
            "AGENTM_RECALL_HISTORY": str(self.tmp / "recall.jsonl"), "CLAUDE_CONFIG_DIR": ""})
        env.start()
        self.addCleanup(env.stop)

    def write(self, rel: str, text: str) -> Path:
        path = self.vault / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


def _section(name="Health", status="ok", blocks=()):
    return {"name": name, "status": status, "count": "", "figure": "", "blocks": list(blocks)}


def _page(sections, numbers=()):
    return {"made": NOW, "numbers": list(numbers), "sections": sections, "scorecard": "Scorecard line"}


class _Markup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def _tags(html: str) -> list:
    parser = _Markup()
    parser.feed(html)
    return parser.tags


# ── the drawing ──────────────────────────────────────────────────────────────

class RenderTests(unittest.TestCase):
    def test_the_verdict_counts_act_and_look(self):
        self.assertEqual(cp.verdict([_section(status="ok"), _section(status="info")]), ("ok", "Nothing needs a look"))
        self.assertEqual(cp.verdict([_section(status="look")]), ("look", "1 section needs a look"))
        self.assertEqual(cp.verdict([_section(status="act"), _section(status="look"), _section(status="info")]),
                         ("act", "2 sections need a look"))

    def test_a_section_with_no_data_is_counted_and_never_looks_fine(self):
        self.assertEqual(cp.verdict([_section(status="ok"), _section(status="nodata")]),
                         ("nodata", "Nothing needs a look · 1 section has no data"))
        self.assertEqual(cp.verdict([_section(status="look"), _section(status="nodata"), _section(status="nodata")]),
                         ("look", "1 section needs a look · 2 sections have no data"))
        self.assertEqual(cp.verdict([_section(status="nodata"), _section(status="info")]),
                         ("nodata", "No section could be checked · 1 section has no data"))
        self.assertEqual(cp.verdict([_section(status="info")])[0], "nodata")

    def test_the_top_links_to_the_sections_that_need_a_look_worst_first(self):
        page = cp.render(_page([_section("Machinery", "look"), _section("Health", "ok"),
                                _section("Board drift", "act")]))
        links = [a["href"] for t, a in _tags(page) if t == "a"]
        self.assertEqual(links, ["#s-board-drift", "#s-machinery"])
        ids = [a["id"] for t, a in _tags(page) if t == "details"]
        self.assertEqual(ids, ["s-machinery", "s-health", "s-board-drift"])
        self.assertEqual(re.findall(r"<h2>([^<]*)</h2>", page), ["Machinery", "Health", "Board drift"])
        self.assertIn("link.hash", cp.JS)

    def test_each_line_of_a_cell_stays_a_word_apart_in_the_rows_text(self):
        rows = [[{"text": "Broken link", "clip": True, "sub": "Fix: mend"},
                 {"text": "a.md", "clip": True, "more": {"label": "2 more", "lines": ["b.md", "c.md"]}},
                 {"text": "Marked", "sub": "Second", "mark": "look"}, {"time": NOW - 600}]]
        table = {"type": "table", "title": "T", "columns": ["A", "B", "C", "When"], "rows": rows}
        page = cp.render(_page([_section(blocks=[table])])).split("<tbody>")[1].split("</tbody>")[0]
        # a cell's text, as the browser's textContent gives it
        cells = [" ".join(re.sub(r"<[^>]+>", "", td).split()) for td in page.split("</td>")]
        self.assertEqual(cells[:3], ["Broken link Fix: mend", "a.md 2 more b.md c.md", "Marked Second"])
        text = " ".join(cells)
        self.assertIn("10 Mar, 11:50 10 min ago", text)

    def test_a_table_that_may_scroll_says_so_and_a_fitting_one_does_not(self):
        table = {"type": "table", "title": "T", "columns": ["A"], "rows": [["a"]]}
        self.assertIn('class="sidehint"', cp.render(_page([_section(blocks=[table])])))
        self.assertNotIn('class="sidehint"', cp.render(_page([_section(blocks=[{**table, "fit": True}])])))

    def test_only_sections_that_need_a_look_start_open(self):
        page = cp.render(_page([_section(status=s) for s in ("act", "look", "ok", "info", "nodata")]))
        self.assertEqual(["open" in a for t, a in _tags(page) if t == "details"], [True, True, False, False, False])

    def test_a_status_is_a_word_and_a_mark_not_only_a_color(self):
        for status, (_, mark, word) in cp.STATUS.items():
            shown = cp.pill(status)
            self.assertIn(cp.ICONS[mark], shown)
            self.assertIn(f"<span>{word}</span>", shown)

    def test_text_from_data_cannot_become_markup(self):
        bad = '"><img src=x onerror=alert(1)></script><script>alert(2)</script>'
        table = {"type": "table", "title": bad, "columns": [bad, bad], "sort": (0, "ascending"),
                 "rows": [[{"text": bad, "sub": bad, "share": 1, "sort": bad},
                           {"text": bad, "clip": True, "more": {"label": bad, "lines": [bad]}}]], "empty": bad}
        page = cp.render({"made": NOW, "numbers": [(bad, bad)], "scorecard": bad, "sections": [
            {"name": bad, "status": "look", "count": bad, "figure": bad, "blocks": [
                table, {**table, "rows": []}, {"type": "note", "text": bad},
                {"type": "lines", "title": bad, "lines": [bad]}, {"type": "facts", "items": [(bad, bad)]}]}]})
        self.assertNotIn("<img", page)
        self.assertEqual([t for t, _ in _tags(page)].count("script"), 1)
        self.assertFalse(any("onerror" in a for _, a in _tags(page)))

    def test_the_script_is_the_same_whatever_the_data(self):
        page = cp.render(_page([_section(blocks=[{"type": "note", "text": "made up"}])]))
        self.assertEqual(page.split("<script>")[1].split("</script>")[0], cp.JS)

    def test_the_page_names_no_outside_script_font_style_or_picture(self):
        page = cp.render(_page([_section()]))
        for tag, attrs in _tags(page):
            self.assertNotIn(tag, ("link", "img", "iframe", "object", "embed", "image"))
            self.assertFalse({"src", "xlink:href"} & set(attrs), f"{tag} loads something")
            self.assertTrue(attrs.get("href", "#").startswith("#"), f"{tag} leaves the page")
        for banned in ("@import", "@font-face", "url(", "http://", "https://", "fetch(", "XMLHttpRequest"):
            self.assertNotIn(banned, page)

    def test_every_row_is_in_the_page_without_the_script(self):
        rows = [[f"row {i}", {"int": i}] for i in range(40)]
        page = cp.render(_page([_section(blocks=[
            {"type": "table", "title": "T", "columns": ["Name", "N"], "rows": rows, "sort": (1, "descending")}])]))
        static = page.split("<script>")[0]
        self.assertEqual(static.count("<tr>"), 41)
        self.assertNotIn("<input", static)
        self.assertNotIn(" hidden", static.split("</style>")[1].replace('aria-hidden="true"', ""))

    def test_cells_carry_their_sort_value_and_money_reads_in_two_places(self):
        page = cp.render(_page([_section(blocks=[{"type": "table", "title": "T", "columns": ["Cost", "When"],
                                                  "sort": (0, "descending"),
                                                  "rows": [[{"money": 12345.678}, {"time": NOW - 7200}]]}])]))
        self.assertIn('<td class="num" data-v="12345.678"><span>$12,345.68</span></td>', page)
        self.assertIn(f'data-v="{NOW - 7200}"', page)
        self.assertIn("10 Mar, 10:00", page)
        self.assertIn("2 hours ago", page)
        self.assertIn('aria-sort="descending"', page)
        self.assertIn('aria-sort="none"', page)

    def test_a_number_with_no_data_says_so(self):
        page = cp.render(_page([], numbers=[("Health", None), ("Late jobs", "0")]))
        self.assertIn('<span class="big none">No data</span>', page)


class PhoneAndControlTests(_Temp):
    PHONE = cp.CSS.split("@media(max-width:700px){")[1].split("@media(prefers-reduced-motion")[0]

    def test_the_filter_hint_takes_the_muted_color_and_the_box_has_a_clear_edge(self):
        self.assertIn("input::placeholder{color:var(--mut);opacity:1}", cp.CSS)
        self.assertRegex(cp.CSS, r"input,\.more\{[^}]*border:1px solid var\(--mut\)")

    def test_a_stacked_row_marks_its_full_and_labelled_cells(self):
        table = {"type": "table", "title": "T", "columns": ["Check", "What", "Count"],
                 "rows": [["a", "b", {"int": 3}]], "stack": {"full": [1], "label": [2]}}
        page = cp.render(_page([_section(blocks=[table])]))
        self.assertIn('class="stack"', page)
        self.assertIn('<td class="full txt">b</td>', page)
        self.assertIn('<td data-label="Count" class="num" data-v="3">', page)
        self.assertEqual(page.split("<tbody>")[1].count("full "), 1)
        for rule in ("table.stack{display:block;min-width:0!important}", "table.stack td.full{order:1;flex-basis:100%}",
                     "table.stack .clip .first{display:block}", ".sidehint.stacked{display:none}"):
            self.assertIn(rule, self.PHONE)
        # the headings stay, so every column still sorts
        self.assertNotIn("thead{display:none", self.PHONE)
        self.assertEqual(page.count('<button type="button">'), 3)

    def test_each_wide_table_fits_or_stacks_on_a_phone(self):
        self.write("diagnostics/lint/latest_vault_lint.md", _lint_report())
        findings = c.page_vault_lint(self.vault)["blocks"][1]
        self.assertEqual(findings["stack"], {"full": [2, 3], "label": [4]})
        doctor = c.page_vault_doctor(self.vault, runner=lambda cmd, **kw: _Done("[OK] n d\n"))["blocks"][0]
        payload = json.dumps({"summary": {"WARN": 1}, "checks": [{"name": "n", "status": "WARN", "detail": "d"}]})
        machinery = c.page_machinery(_REPO, runner=lambda cmd, **kw: _Done(payload))["blocks"][0]
        import queue_status_lite as qsl
        with patch.object(c, "_plan_state_dir", return_value=(qsl, self.tmp)):
            plans = c.page_plans(_REPO)["blocks"][1]
        for table in (doctor, machinery):
            self.assertEqual(table["stack"], {"full": [2]}, table["title"])
        self.assertEqual(plans["stack"], {"full": [2], "label": [1]})
        (self.tmp / "runner" / "jobs" / "a.yaml").write_text(
            'schedule: daily\nlookback: 24h\ncommand: "true"\ntier: T3\ndry_run: false\n', "utf-8")
        self.assertTrue(c.page_runner_jobs(_REPO, state_root=self.tmp / "state")["blocks"][0]["fit"])

    def test_the_links_at_the_top_look_like_links(self):
        self.assertRegex(cp.CSS, r"\.jump\{[^}]*border:1px solid var\(--mut\)")
        # the words are in a span inside a flex box, so the span carries the line
        self.assertIn(".jump .mark>span{text-decoration:underline", cp.CSS)


class LookTests(unittest.TestCase):
    def test_colors_icons_and_font_match_the_proof_page(self):
        import proof_look
        self.assertEqual(cp.LIGHT, proof_look._LIGHT)
        self.assertEqual(cp.DARK, proof_look._DARK)
        self.assertEqual(cp.ICONS, proof_look._ICONS)
        self.assertIn(cp.FONT, proof_look._CSS)

    def test_text_contrast_is_at_least_4_5_to_1_in_both_themes(self):
        def lum(color):
            h = color.lstrip("#")
            h = "".join(ch * 2 for ch in h) if len(h) == 3 else h
            parts = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
            r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in parts)
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        pairs = [("ink", "bg"), ("mut", "bg"), ("ink", "card"), ("mut", "card"), ("ink", "head"), ("mut", "head"),
                 ("ink", "barfill"), ("mut", "barfill"), ("okin", "okwell"), ("lookin", "lookwell"),
                 ("actin", "act"), ("oldin", "oldwell"), ("okin", "card"), ("hot", "card"), ("lookin", "card"),
                 ("oldin", "card")]
        for theme in (cp.LIGHT + ";" + cp.LIGHT_MORE, cp.DARK + ";" + cp.DARK_MORE):
            colors = dict(re.findall(r"--([a-z]+):(#[0-9a-f]+)", theme))
            for fg, bg in pairs:
                hi, lo = sorted((lum(colors[fg]), lum(colors[bg])), reverse=True)
                self.assertGreaterEqual((hi + 0.05) / (lo + 0.05), 4.5, f"{fg} on {bg}")

    def test_no_text_is_under_13px(self):
        sizes = [int(n) for n in re.findall(r"font(?:-size)?:(?:\d+ )?(\d+)px", cp.CSS)]
        self.assertTrue(sizes)
        self.assertGreaterEqual(min(sizes), 13)


# ── the data ─────────────────────────────────────────────────────────────────

def _lint_report():
    import vault_lint

    class _Model:
        entries, skipped = [object()] * 7, 2

    finding = vault_lint.Finding
    findings = [finding("made-check", "warn", "notes/one.md", "a lone problem", "mend it")]
    findings += [finding("link-check", "error", f"notes/{i}.md", "a repeated problem", "fix the link")
                 for i in range(11)]
    return vault_lint.build_report(_Model(), findings, today="2026-03-09")


class LintTests(_Temp):
    def test_one_line_of_the_report_is_one_row(self):
        findings, other = c.parse_lint_report(_lint_report())
        self.assertEqual(other, [])
        self.assertEqual([(f["severity"], f["check"], f["count"], f["fix"]) for f in findings],
                         [("error", "link-check", 11, "fix the link"), ("warn", "made-check", 1, "mend it")])
        self.assertEqual(findings[0]["paths"][:2], ["notes/0.md", "notes/1.md"])
        self.assertEqual(findings[1]["paths"], ["notes/one.md"])

    def test_a_line_that_does_not_parse_is_shown(self):
        self.write("diagnostics/lint/latest_vault_lint.md", _lint_report() + "A line of some new shape\n")
        section = c.page_vault_lint(self.vault)
        shown = cp.render(_page([section]))
        self.assertIn("A line of some new shape", shown)
        self.assertEqual((section["status"], section["figure"], section["number"]), ("act", "11 errors", "11"))
        # the whole fix and every path the report names are in the row
        self.assertIn('<span class="second">Fix: fix the link</span></summary>', shown)
        self.assertIn('<span class="second">10 more</span></summary>', shown)
        for i in range(8):
            self.assertIn(f"notes/{i}.md", shown)
        self.assertIn("and 3 more that the report doesn&#x27;t name", shown)

    def test_warnings_and_info_alone_are_ok(self):
        self.write("diagnostics/lint/latest_vault_lint.md",
                   "**Summary:** 0 error · 4 warn · 2 info across 9 entries (0 skipped).\n")
        self.assertEqual(c.page_vault_lint(self.vault)["status"], "ok")

    def test_no_report_is_no_data_with_its_reason(self):
        section = c.page_vault_lint(self.vault)
        self.assertEqual((section["status"], section["number"]), ("nodata", None))
        self.assertIn("No report yet", section["blocks"][0]["text"])


class BriefTests(_Temp):
    def _note(self, date):
        self.write("diagnostics/morning/latest_morning_note.md",
                   f'---\ndate: {date}\nheadline: "the made-up job ran"\n---\n\n# Morning\n')

    def test_the_morning_note_gives_its_headline_and_date(self):
        self._note("2026-03-10")
        section = c.page_brief(self.vault, now=NOW)
        self.assertEqual((section["status"], section["figure"]), ("ok", "10 Mar"))
        self.assertIn("the made-up job ran", cp.render(_page([section])))
        self.assertIn("Morning note 2026-03-10: the made-up job ran", c.section_brief(self.vault, now=NOW))

    def test_a_brief_older_than_two_days_needs_a_look(self):
        self._note("2026-03-08")
        self.assertEqual(c.page_brief(self.vault, now=NOW)["status"], "ok")
        self._note("2026-03-07")
        self.assertEqual(c.page_brief(self.vault, now=NOW)["status"], "look")

    def test_with_no_morning_note_the_digest_is_read(self):
        self.write("diagnostics/digests/latest_digest_weekly.md", "# A made-up digest\n")
        self.assertIn("A made-up digest", c.section_brief(self.vault))
        self.assertIn("A made-up digest", cp.render(_page([c.page_brief(self.vault, now=time.time())])))


class NoChecksTests(unittest.TestCase):
    WEIGHTS = {"a": 25, "b": 15, "c": 15, "d": 5}

    def test_zeros_left_out_of_the_index_had_no_checks(self):
        families = {"a": 100.0, "b": 80.0, "c": 0.0, "d": 0.0}
        self.assertEqual(c.families_without_checks(92.5, families, self.WEIGHTS), {"c", "d"})

    def test_a_zero_that_counted_stays_a_zero(self):
        families = {"a": 100.0, "b": 100.0, "c": 0.0, "d": 0.0}
        self.assertEqual(c.families_without_checks(round(4000 / 60, 2), families, self.WEIGHTS), set())

    def test_when_it_cannot_be_told_the_score_stays(self):
        # b and c weigh the same, so either could be the one left out.
        families = {"a": 100.0, "b": 0.0, "c": 0.0}
        self.assertEqual(c.families_without_checks(round(2500 / 40, 2), families, self.WEIGHTS), set())
        self.assertEqual(c.families_without_checks(0.0, {"a": 0.0, "b": 0.0}, self.WEIGHTS), set())

    def _scored(self, *checks):
        import health_score
        card = health_score.compute_scorecard(
            [{"axis": axis, "suite": "s", "check": axis, "pass": passed} for axis, passed in checks])
        found = c.families_without_checks(
            card["health_index"], {f["axis"]: f["score"] for f in card["families"]}, health_score.FAMILY_WEIGHTS)
        return found, {f["axis"] for f in card["families"] if not f["live_count"]}

    def test_it_agrees_with_the_scorer(self):
        found, unchecked = self._scored(("memory persist+recall", True), ("efficiency", True))
        self.assertEqual(found, unchecked)

    def test_a_family_that_failed_every_check_is_never_called_unchecked(self):
        found, unchecked = self._scored(("memory persist+recall", True), ("efficiency", False),
                                        ("capability function", True))
        self.assertTrue(found)
        self.assertLessEqual(found, unchecked)


class StatusTests(_Temp):
    def test_health(self):
        path = self.write("history.jsonl", json.dumps(
            {"ts": NOW, "health_index": 100.0, "families": {"efficiency": 100.0, "docs+voice health": 0.0}}) + "\n")
        section = c.page_health(_REPO, resolve_fn=lambda: path, now=NOW)
        self.assertEqual((section["status"], section["number"]), ("ok", "100"))
        self.assertEqual(section["count"], "2 families, 1 had no checks")
        self.assertIn("no checks", cp.render(_page([section])))
        path.write_text(json.dumps({"health_index": 97.0, "families": {"efficiency": 97.0}}) + "\n", "utf-8")
        section = c.page_health(_REPO, resolve_fn=lambda: path, now=NOW)
        self.assertEqual((section["status"], section["count"]), ("look", "1 family"))
        path.unlink()
        self.assertEqual(c.page_health(_REPO, resolve_fn=lambda: path, now=NOW)["status"], "nodata")

    def test_board_drift(self):
        for out, want in (("check_project_sync: PASS — in sync", "ok"),
                          ("check_project_sync: FAIL — out of sync:\n  one item", "act"),
                          ("check_project_sync: gh not on PATH — skipping", "nodata")):
            section = c.page_board_drift(None, runner=lambda cmd, **kw: _Done(out))
            self.assertEqual(section["status"], want, out)

    def test_machinery_and_vault_doctor(self):
        for status, want in (("OK", "ok"), ("WARN", "look"), ("UNVERIFIED", "look"), ("FAIL", "act")):
            payload = json.dumps({"summary": {status: 1}, "checks": [{"name": "n", "status": status, "detail": "d"}]})
            machinery = c.page_machinery(_REPO, runner=lambda cmd, **kw: _Done(payload))
            self.assertEqual(machinery["status"], want, status)
            if status != "UNVERIFIED":
                doctor = c.page_vault_doctor(self.vault, runner=lambda cmd, **kw: _Done(f"  [{status}] n  d\n"))
                self.assertEqual(doctor["status"], want, status)

    def test_a_doctor_line_that_does_not_parse_is_shown(self):
        section = c.page_vault_doctor(self.vault, runner=lambda cmd, **kw: _Done("[OK] n d\nsomething else\n"))
        self.assertIn("something else", cp.render(_page([section])))

    def test_runner_jobs(self):
        from runner import state as rstate
        jobs = self.tmp / "runner" / "jobs"
        for name in ("alpha", "beta"):
            (jobs / f"{name}.yaml").write_text(
                'schedule: daily\nlookback: 24h\ncommand: "true"\ntier: T3\ndry_run: false\n', "utf-8")
        state = self.tmp / "jobstate"
        rstate.mark_done("alpha", now=NOW - 60, state_root=state)
        section = c.page_runner_jobs(_REPO, state_root=state)
        self.assertEqual((section["status"], section["number"]), ("look", "1"))
        self.assertEqual([r[0] for r in section["blocks"][0]["rows"]], ["beta", "alpha"])
        rstate.mark_done("beta", now=NOW - 60, state_root=state)
        self.assertEqual(c.page_runner_jobs(_REPO, state_root=state)["status"], "ok")

    def test_a_switched_off_job_is_neither_late_nor_on_time(self):
        from runner import state as rstate
        jobs = self.tmp / "runner" / "jobs"
        for name, on in (("alpha", "true"), ("beta", "false"), ("gamma", "false")):
            (jobs / f"{name}.yaml").write_text(
                f'schedule: daily\nlookback: 24h\ncommand: "true"\ntier: T3\ndry_run: false\nenabled: {on}\n', "utf-8")
        state = self.tmp / "jobstate"
        rstate.mark_done("alpha", now=NOW - 60, state_root=state)
        rstate.mark_done("beta", now=NOW - 9000000, state_root=state)
        section = c.page_runner_jobs(_REPO, state_root=state)
        self.assertEqual((section["status"], section["figure"], section["number"], section["count"]),
                         ("ok", "All on time", "0", "3 jobs, 2 switched off"))
        self.assertEqual([(r[0], r[1]["text"]) for r in section["blocks"][0]["rows"]],
                         [("alpha", "On time"), ("beta", "Switched off"), ("gamma", "Switched off")])
        terminal = c.section_runner_jobs(_REPO, state_root=state, now=NOW)
        self.assertIn("gamma: never run for real", terminal)
        self.assertNotIn("switched off", terminal.lower())
        (jobs / "alpha.yaml").unlink()
        section = c.page_runner_jobs(_REPO, state_root=state)
        self.assertEqual((section["status"], section["figure"]), ("info", "All switched off"))

    def test_spend_keeps_what_its_figures_are(self):
        data = {"by_plan": [], "by_model": [], "by_task": [], "by_window": [], "total_spend_usd": 0.0,
                "all_spend_usd": 0.0, "plan_count": 0, "cost_per_plan_usd": 0.0, "current_window": None,
                "window_ceiling_usd": None, "window_utilization_pct": None}
        with patch.object(c, "_spend_data", return_value=data):
            shown = cp.render(_page([c.page_spend(_REPO)]))
        self.assertIn("each session&#x27;s lifetime, not a period&#x27;s", shown)
        self.assertIn("stand-in for cost per merged pull request: nothing joins spend to merges", shown)

    def test_plans_say_which_folder_they_are_in(self):
        import queue_status_lite as qsl
        folder = self.tmp / "made-project"
        folder.mkdir()
        with patch.object(c, "_plan_state_dir", return_value=(qsl, folder)):
            shown = cp.render(_page([c.page_plans(_REPO)]))
        self.assertIn(f"Active plans in {folder}", shown)

    def test_a_reason_keeps_its_own_brackets(self):
        self.assertEqual(c._why("x: n/a (PermissionError(13, 'Permission denied'))"),
                         "Not available: PermissionError(13, 'Permission denied')")
        self.assertEqual(c._why("Runner jobs: none registered (or all still dry-run) under jobs"),
                         "None registered (or every one is still a trial run that changes nothing) under jobs")

    def test_a_scorecard_that_goes_away_costs_only_its_time(self):
        class Gone:
            def is_file(self):
                return True

            def stat(self):
                raise FileNotFoundError("gone")

            def __str__(self):
                return "scorecard.html"

        with patch.object(c, "_scorecard_path", return_value=Gone()):
            page = c.gather_page(None, None, runner=lambda cmd, **kw: _Done(""), now=NOW)
        self.assertIn("scorecard.html (when it was made can't be read)", page["scorecard"])

    def test_spend(self):
        data = {"by_plan": [{"plan": "p", "cost_usd": 4.0, "event_count": 1}],
                "by_model": [{"model": "m", "cost_usd": 1500.25, "event_count": 2}],
                "by_task": [], "by_window": [{"window_start": "2026-03-10T00:00:00Z", "cost_usd": 9.0,
                                              "event_count": 1}],
                "total_spend_usd": 4.0, "all_spend_usd": 1500.25, "plan_count": 1, "cost_per_plan_usd": 4.0,
                "current_window": {"window_start": "2026-03-10T00:00:00Z", "cost_usd": 9.0},
                "window_ceiling_usd": None, "window_utilization_pct": None}
        with patch.object(c, "_spend_data", return_value=data):
            section = c.page_spend(_REPO)
            self.assertIn("$1500.2500 total spend, all recorded sessions; $4.0000 spend in named plans",
                          c.section_spend(_REPO))
        self.assertEqual((section["status"], section["number"]), ("info", "$1,500"))
        with patch.object(c, "_spend_data",
                          return_value={**data, "window_ceiling_usd": 5.0, "window_utilization_pct": 180.0}):
            self.assertEqual(c.page_spend(_REPO)["status"], "look")


class WholePageTests(_Temp):
    def _rollup(self):
        db = self.home / ".cache" / "agentm" / "telemetry" / "rollup.db"
        db.parent.mkdir(parents=True)
        conn = sqlite3.connect(str(db))
        conn.executescript(
            "CREATE TABLE by_plan (plan TEXT, cost_usd REAL, event_count INTEGER);"
            "CREATE TABLE by_task (plan TEXT, task TEXT, cost_usd REAL, event_count INTEGER);"
            "CREATE TABLE by_model (model TEXT, cost_usd REAL, event_count INTEGER);"
            "CREATE TABLE by_window (window_start TEXT, cost_usd REAL, event_count INTEGER);"
            "INSERT INTO by_plan VALUES ('made-plan', 2.0, 1);"
            "INSERT INTO by_model VALUES ('model-a', 5.0, 1), ('model-b', 2.5, 1);")
        conn.commit()
        conn.close()

    def _gather(self, repo_root, calls):
        def runner(cmd, **kwargs):
            calls.append(" ".join(Path(p).name for p in cmd[1:]))
            return _Done("")

        state = self.tmp / "plans"
        state.mkdir(exist_ok=True)
        import queue_status_lite as qsl
        with patch.object(c, "_plan_state_dir", return_value=(qsl, state)):
            return c.gather_page(repo_root, self.vault, runner=runner, now=NOW)

    def test_all_ten_sections_and_the_scorecard_line_are_on_the_page(self):
        for repo_root in (None, _REPO):
            page = cp.render(self._gather(repo_root, []))
            self.assertEqual(tuple(re.findall(r"<h2>([^<]*)</h2>", page)), SECTIONS)
            self.assertIn("Health scorecard page:", page)

    def test_a_section_with_nothing_says_why_and_is_never_ok(self):
        page = self._gather(None, [])
        for section in page["sections"]:
            if section["status"] == "nodata":
                self.assertTrue(section["blocks"][0]["text"], section["name"])
        by_name = {s["name"]: s["status"] for s in page["sections"]}
        for name in ("Latest brief", "Health", "Plans", "Spend", "Runner jobs", "Machinery", "Vault lint"):
            self.assertEqual(by_name[name], "nodata", name)

    def test_each_source_runs_once(self):
        calls = []
        self._rollup()
        self._gather(_REPO, calls)
        self.assertEqual(sorted(calls), sorted(set(calls)))
        self.assertEqual(len(calls), 4, calls)  # board, spend refresh, machinery, vault doctor

    def test_total_spend_is_the_sum_of_the_model_table(self):
        self._rollup()
        page = self._gather(_REPO, [])
        spend = page["sections"][4]
        models = next(b for b in spend["blocks"] if b.get("title") == "Spend by model")
        self.assertEqual(spend["figure"], cp.money(sum(r[1]["money"] for r in models["rows"])))
        self.assertEqual(spend["figure"], "$7.50")

    def test_a_source_that_raises_costs_only_its_own_section(self):
        with patch.object(c, "count_inbox", side_effect=RuntimeError("made-up failure")):
            page = self._gather(None, [])
        self.assertEqual(len(page["sections"]), 10)
        self.assertIn("made-up failure", page["sections"][6]["blocks"][0]["text"])

    def test_the_page_uses_plain_words(self):
        page = cp.render(self._gather(None, []))
        words = re.sub(r"<(style|script)>.*?</\1>|<[^>]+>", " ", page, flags=re.S)
        for banned in (r"\bdark\b", r"\bn/a\b", r"\brollup\b", r"\bdry-run\b"):
            self.assertIsNone(re.search(banned, words, re.I), banned)

    def test_it_works_where_only_the_skill_folder_is_installed(self):
        skill = self.tmp / "install" / "skills" / "console"
        shutil.copytree(_SKILL, skill, ignore=shutil.ignore_patterns("__pycache__"))
        out = self.tmp / "page.html"
        done = subprocess.run([sys.executable, str(skill / "scripts" / "console.py"), "--html", "--output", str(out)],
                              cwd=str(self.tmp), capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        page = out.read_text(encoding="utf-8")
        self.assertEqual(tuple(re.findall(r"<h2>([^<]*)</h2>", page)), SECTIONS)


if __name__ == "__main__":
    unittest.main()
