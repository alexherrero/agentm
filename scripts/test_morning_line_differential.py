#!/usr/bin/env python3
"""test_morning_line_differential.py — one line about the night, from two programs.

A session opens on it, printed by `agentmd hook harness-context` since task 214.
The desktop notification sends the same line, composed by
`scripts/health/session_brief.py`. Each case is one machine: what the night left
in the vault and what the scheduled jobs left beside it. Python's line is what
the hook is held to.

When the hook keeps quiet, and that its line is one short line whatever a note
holds, is in Go's own tests (daemon/internal/planhook/morning_test.go).
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO / "scripts"), str(_REPO / "scripts" / "health")]

import go_hook  # noqa: E402
import session_brief  # noqa: E402
from engine_state_isolation import isolate_module  # noqa: E402

NOTES, DIGESTS = "vault/diagnostics/morning/", "vault/diagnostics/digests/"
LEDGER = "home/.cache/agentm/telemetry/digest-history.jsonl"
PARK = "home/.cache/agentm/telemetry/park/"
STATE = "home/.agentm/runner/state/"


def day(ago: int, form: str = "%Y-%m-%d") -> str:
    """The date some days ago, `{0}` in a case: read when a case is built, never at import."""
    return (datetime.now(timezone.utc) - timedelta(days=ago)).strftime(form)


def note(ago: int, headline: str = "enrichment judged 118 · 3 list(s) need you") -> str:
    return f"---\ntitle: Morning\nkind: report\ndate: {day(ago)}\nheadline: {headline}\n---\n\n# Morning\n"


def digest(body: str = "- Spend: $2428.1800\n- Events: 84\n", head: str = "kind: brief\n") -> str:
    return f"---\n{head}---\n\n# Observability digest\n\n{body}"


def ledger(*ago: int) -> str:
    return "".join(json.dumps({"cadence": "daily", "date": day(a)}) + "\n" for a in ago)


def refused(*names) -> str:
    return json.dumps({"at": 1.0, "refused": [{"file": n, "reason": "x"} for n in names]})


STOPPED = json.dumps({"rung": "stop", "consecutive_failures": 8})


def cases() -> dict:
    fresh = {NOTES + "latest_morning_note.md": note(0)}
    page = {DIGESTS + "latest_digest_daily.md": digest(head=f"digest_date: {day(0)}\n")}
    old = {DIGESTS + day(4, "%Y%m%d") + "-digest-daily.md": digest()}
    return {
        "nothing ran here": {},
        # The morning note.
        "a note": fresh,
        "a note over a digest": {**fresh, **page},
        "yesterday's note": {NOTES + "latest_morning_note.md": note(1)},
        "a note that stopped arriving": {NOTES + "latest_morning_note.md": note(4)},
        "a quoted headline": {NOTES + "latest_morning_note.md": note(0, json.dumps("one: \"two\" · café"))},
        "a headline quoted by hand": {NOTES + "latest_morning_note.md": note(0, '"one "two" three"')},
        "no fixed page": {NOTES + f"{day(1)}.md": note(1, "older"), NOTES + f"{day(0)}.md": note(0, "newer"), NOTES + "x.md": "x\n"},
        "a note with no headline": {NOTES + "latest_morning_note.md": f"---\ndate: {day(0)}\n---\n"},
        "a note with no date, over a digest": {NOTES + "latest_morning_note.md": "---\nheadline: x\n---\n", **page},
        "a note with a day there is none of": {NOTES + "latest_morning_note.md": "---\ndate: 2026-13-40\nheadline: x\n---\n"},
        "a note with no head": {NOTES + "latest_morning_note.md": "# Morning\n"},
        "a note with Windows line ends": {NOTES + "latest_morning_note.md": note(0).replace("\n", "\r\n")},
        # The digest behind it.
        "a digest": page,
        "a digest by its own date": {DIGESTS + day(0, "%Y%m%d") + "-digest-daily.md": digest()},
        "a digest with no count": {DIGESTS + "latest_digest_daily.md": digest("- Spend: $0.5\n", f"digest_date: {day(0)}\n")},
        "a digest of another shape": {DIGESTS + "latest_digest_daily.md": digest("nothing\n", f"digest_date: {day(0)}\n")},
        "a digest with no heading": {DIGESTS + "latest_digest_daily.md": f"---\ndigest_date: {day(0)}\n---\nnothing\n"},
        "a month": {DIGESTS + "latest_digest_monthly.md": digest("**Total spend, last 30 days: $5000.5000** (7 windows)\n", f"digest_date: {day(0)}\n")},
        "the finest of a day": {DIGESTS + f"latest_digest_{c}.md": digest(f"- Spend: ${i}.25\n", f"digest_date: {day(0)}\n")
                                for i, c in enumerate(("weekly", "3day", "daily", "monthly", "hourly"), 1)},
        "the newer of two kinds": {DIGESTS + "latest_digest_daily.md": digest(head=f"digest_date: {day(1)}\n"),
                                   DIGESTS + "latest_digest_weekly.md": digest("- Spend: $9\n", f"digest_date: {day(0)}\n")},
        "a page with no date": {DIGESTS + "latest_digest_daily.md": digest()},
        "a parked run's note is no digest": {DIGESTS + day(0, "%Y%m%d") + "-park-x.md": "# Parked\n"},
        "a digest that stopped arriving": old,
        "digests computed and not delivered": {**old, LEDGER: ledger(4, 1, 2)},
        "a digest computed and none delivered": {LEDGER: ledger(3) + "not json\n[]\n{}\n\n"},
        "a ledger with nothing in it": {LEDGER: "not json\n"},
        # What the jobs left.
        "a run parked": {**fresh, PARK + "a-park-state.json": "{}", PARK + "notes.txt": "x"},
        "two runs parked, and a note gone quiet": {NOTES + "latest_morning_note.md": note(3), PARK + "a-park-state.json": "{}", PARK + "b-park-state.json": "{}"},
        "a manifest refused": {**fresh, STATE + "last-cycle.json": refused("dreaming.yaml")},
        "four refused": {**page, STATE + "last-cycle.json": refused("a.yaml", "b.yaml", "c.yaml", "d.yaml")},
        "refused, and one entry that is none": {**fresh, STATE + "last-cycle.json": json.dumps({"refused": [3, {"reason": "x"}, {"file": "a.yaml"}]})},
        "a cycle that is not JSON": {**fresh, STATE + "last-cycle.json": "{"},
        "a job stopped": {**old, STATE + "vault-lint.watchdog.json": STOPPED, STATE + "x.watchdog.json": '{"rung": "retry"}', STATE + "y.watchdog.json": "{"},
        "refused, stopped and parked": {**fresh, STATE + "last-cycle.json": refused("a.yaml", "b.yaml"), PARK + "a-park-state.json": "{}",
                                        **{STATE + f"job-{i}.watchdog.json": STOPPED for i in range(5)}},
        "only a refusal": {STATE + "last-cycle.json": refused("a.yaml", "b.yaml", "c.yaml", "d.yaml")},
        "only a job stopped": {STATE + "a.watchdog.json": STOPPED},
        "only four jobs stopped": {STATE + f"job-{i}.watchdog.json": STOPPED for i in range(4)},
        "a refusal and a job stopped": {STATE + "a.watchdog.json": STOPPED, STATE + "last-cycle.json": refused("a.yaml")},
    }


class OneLine(unittest.TestCase):
    def build(self, files: dict) -> Path:
        root = Path(tempfile.mkdtemp(prefix="agentm-morning-")).resolve()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        for d in ("home", "vault", "proj", "state"):
            (root / d).mkdir()
        for rel, body in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body.encode("utf-8"))
            # Hours old, and never near the edge between two ages.
            put = datetime.now(timezone.utc).timestamp() - 2.5 * 3600
            os.utime(path, (put, put))
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTM", "MEMORY_", "RECALL_", "XDG_", "CLAUDE"))}
        self.env.update(HOME=str(root / "home"), USERPROFILE=str(root / "home"), AGENTM_HOME=str(_REPO),
                        AGENTM_STATE_DIR=str(root / "state"), MEMORY_ROOT=str(root / "vault"),
                        AGENTM_RUNNER_HOME=str(root / "home" / ".agentm" / "runner"))
        return root

    def python(self, root: Path) -> str:
        with mock.patch.dict(os.environ, self.env, clear=True):
            brief = session_brief.build_brief(vault=root / "vault", now=datetime.now(timezone.utc))
        return brief["line"] if brief else ""

    def go(self, root: Path) -> str:
        r = go_hook.run("harness-context", {"cwd": str(root / "proj")}, self.env, cwd=root / "proj")
        self.assertEqual(r.returncode, 0, r.stderr)
        night = [ln for ln in r.stdout.splitlines() if ln.startswith("[agentm] ") and not ln.startswith("[agentm] New project")]
        self.assertLessEqual(len(night), 1, r.stdout)
        return night[0] if night else ""

    def test_every_case(self) -> None:
        go_hook.agentmd()  # skip once, before the first case, where there is no Go
        said = set()
        for name, files in cases().items():
            with self.subTest(name):
                root = self.build(files)
                want = self.python(root)
                if want != (got := self.go(root)):
                    # A loaded machine: the hook says nothing after its time, and
                    # midnight can pass between the two.
                    root = self.build(cases()[name])
                    want, got = self.python(root), self.go(root)
                self.assertEqual(got, want)
                said.add(want.partition("—")[0])
        self.assertEqual(said, {"", "[agentm] Morning ", "[agentm] ⚠ Morning note ", "[agentm] Observability ",
                                "[agentm] ⚠ Observability ", "[agentm] ⚠ Runner "}, "the cases no longer reach every line")


isolate_module(globals())

if __name__ == "__main__":
    unittest.main()
