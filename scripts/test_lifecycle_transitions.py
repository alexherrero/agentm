#!/usr/bin/env python3
"""The governance lanes (filing v2 part 6, task 2).

A transition edits `lifecycle:` and journals who moved it; the policy sinks
the silent to `dormant` and lifts the recalled back, under a cap; `archived`
is unreachable except through a confirm surface — the operator's own hand,
since the dream cycle's archive proposal retired in agentm-vault plan 04;
pinned and superseded never move by policy; the scorecard carries the line.

Since plan 11, the archive lane also moves the file: `→ archived` writes the
note at `archive/<its class path>` and `archived → active` writes it back, in
the same act that writes the field. Every other lane is still in place.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_SCRIPTS = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import corpus_scorecard  # noqa: E402
import dream  # noqa: E402
import lifecycle  # noqa: E402
import lifecycle_transitions as lt  # noqa: E402

TODAY = "2026-09-05"
NOW = TODAY + "T09:00:00+00:00"


def _ago(days: int) -> str:
    return (dt.date.fromisoformat(TODAY) - dt.timedelta(days=days)).isoformat()


class _Rules:
    def __init__(self, dormant=365, archive=1825):
        self._t = {"dormant_after_days": dormant, "archive_after_days": archive}

    def thresholds(self):
        return dict(self._t)

    def lifecycles(self):
        return list(lt.STATES)


class _Vault(unittest.TestCase):
    def setUp(self):
        self.top = Path(tempfile.mkdtemp(prefix="lifecycle-lanes-"))
        self.addCleanup(shutil.rmtree, self.top, ignore_errors=True)
        self.vault = self.top / "vault"
        (self.vault / "memory" / "semantic").mkdir(parents=True)
        self.state = self.top / "state"
        self._env = {k: os.environ.get(k) for k in ("AGENTM_STATE_DIR",)}
        os.environ["AGENTM_STATE_DIR"] = str(self.state)
        self.addCleanup(self._restore)
        self.rules = _Rules()

    def _restore(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _note(self, name, *, lifecycle=None, created=None, extra="", body="A plain body.\n", cls="semantic"):
        rel = f"memory/{cls}/{name}.md"
        p = self.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        fm = f"---\ntitle: {name}\nkind: reference\nstatus: active\nslug: {name}\n"
        if lifecycle:
            fm += f"lifecycle: {lifecycle}\n"
        if created:
            fm += f"created: {created}\n"
        p.write_text(fm + extra + "---\n\n" + body, encoding="utf-8")
        return rel

    def _journal(self):
        return lt.journal_entries()

    def _state(self, rel):
        return lt.lifecycle_of((self.vault / rel).read_text(encoding="utf-8"))


class TheEdit(unittest.TestCase):
    def test_replaces_the_line_and_dates_it_without_touching_the_body(self):
        text = "---\ntitle: T\nlifecycle: active\ntags: [a]\n---\n\nBody stays.\n"
        new = lt.set_lifecycle_text(text, "dormant", since=TODAY)
        self.assertIn("lifecycle: dormant\nlifecycle_since: 2026-09-05\ntags: [a]\n", new)
        self.assertTrue(new.endswith("---\n\nBody stays.\n"))
        self.assertEqual(lt.lifecycle_of(new), "dormant")

    def test_inserts_the_line_when_the_note_carries_none(self):
        text = "---\ntitle: T\n---\nBody.\n"
        new = lt.set_lifecycle_text(text, "dormant", since=TODAY)
        self.assertEqual(new, "---\ntitle: T\nlifecycle: dormant\nlifecycle_since: 2026-09-05\n---\nBody.\n")
        self.assertEqual(lt.lifecycle_of(text), "active", "no axis reads as the default")

    def test_a_second_move_updates_the_date(self):
        once = lt.set_lifecycle_text("---\nlifecycle: active\n---\n", "dormant", since="2026-01-01")
        twice = lt.set_lifecycle_text(once, "active", since=TODAY)
        self.assertEqual(twice, "---\nlifecycle: active\nlifecycle_since: 2026-09-05\n---\n")

    def test_no_frontmatter_is_left_alone(self):
        self.assertEqual(lt.set_lifecycle_text("just a body\n", "dormant", since=TODAY), "just a body\n")


class OneTransition(_Vault):
    def test_moves_in_place_and_journals_who_did_it(self):
        rel = self._note("a", lifecycle="active")
        e = lt.transition(self.vault, rel, "dormant", actor="policy", reason="silent", now=NOW, run_id="r1", rules=self.rules)
        self.assertTrue(e["changed"])
        self.assertEqual(self._state(rel), "dormant")
        self.assertTrue((self.vault / rel).exists(),
                        "only the archive lane moves a file; `dormant` is in place")
        self.assertEqual(sorted(p.name for p in (self.vault / "memory/semantic").iterdir()), ["a.md"])
        j = self._journal()
        self.assertEqual(len(j), 1)
        self.assertEqual({k: j[0][k] for k in ("rel", "from", "to", "actor", "reason", "run_id")},
                         {"rel": rel, "from": "active", "to": "dormant", "actor": "policy", "reason": "silent", "run_id": "r1"})
        self.assertEqual(j[0]["ts"], NOW)

    def test_already_there_is_a_no_op_that_journals_nothing(self):
        rel = self._note("a", lifecycle="dormant")
        e = lt.transition(self.vault, rel, "dormant", actor="policy", now=NOW, rules=self.rules)
        self.assertFalse(e["changed"])
        self.assertEqual(self._journal(), [])

    def test_a_value_the_contract_does_not_name_is_refused(self):
        rel = self._note("a")
        with self.assertRaises(lt.NotOnTheAxis):
            lt.transition(self.vault, rel, "expired", actor="operator", rules=self.rules)
        with self.assertRaises(ValueError):
            lt.transition(self.vault, rel, "dormant", actor="cron", rules=self.rules)

    def test_archived_needs_a_confirm_surface(self):
        rel = self._note("a", lifecycle="dormant")
        with self.assertRaises(lt.ConfirmationRequired):
            lt.transition(self.vault, rel, "archived", actor="policy", now=NOW, rules=self.rules)
        self.assertEqual(self._state(rel), "dormant")
        self.assertEqual(self._journal(), [])
        for actor in lt.CONFIRMED_ACTORS:
            rel2 = self._note(f"b-{actor}", lifecycle="dormant")
            lt.transition(self.vault, rel2, "archived", actor=actor, now=NOW, rules=self.rules)
            # The note is read where the archive lane put it. Same assertion as
            # before plan 11 — the state the confirm surface wrote — against the
            # path the move now gives it.
            self.assertEqual(self._state(lt.archive_destination(rel2)), "archived")
        self.assertEqual([e["actor"] for e in self._journal()], list(lt.CONFIRMED_ACTORS))


class TheArchiveLane(_Vault):
    """Archiving moves the note; reviving moves it back.

    Filing v2 said archive never by moving. Session 5 of the vault-perfection
    series reversed that: Obsidian resolves links by basename, so a moved note
    is still found by every link that named it, and what the move buys is the
    eyeline the frontmatter field never gave — the class folders hold what is
    alive, one folder holds what is not.
    """

    def test_archiving_moves_the_note_and_says_where(self):
        rel = self._note("a", lifecycle="dormant")
        e = lt.transition(self.vault, rel, "archived", actor="operator", now=NOW, rules=self.rules)

        dest = "archive/memory/semantic/a.md"
        self.assertFalse((self.vault / rel).exists(), "the note is still in its class folder")
        self.assertTrue((self.vault / dest).exists(), f"nothing at {dest}")
        self.assertEqual(self._state(dest), "archived")
        self.assertEqual(e["moved_to"], dest)
        # The journal's `rel` stays where the note came from, so a reader
        # following the axis backwards can see the path it left.
        self.assertEqual(self._journal()[0]["rel"], rel)
        self.assertEqual(self._journal()[0]["moved_to"], dest)

    def test_reviving_puts_it_back_in_its_class_folder_active(self):
        rel = self._note("a", lifecycle="dormant")
        lt.transition(self.vault, rel, "archived", actor="operator", now=NOW, rules=self.rules)

        e = lt.revive(self.vault, "a", now=NOW)

        self.assertTrue((self.vault / rel).exists(), "the note did not come back")
        self.assertFalse((self.vault / "archive/memory/semantic/a.md").exists())
        self.assertEqual(self._state(rel), "active")
        self.assertEqual(e["actor"], "operator")
        self.assertEqual([j["to"] for j in self._journal()], ["archived", "active"])

    def test_reviving_a_slug_nothing_archived_carries_says_where_else_to_look(self):
        with self.assertRaises(FileNotFoundError) as caught:
            lt.revive(self.vault, "never-existed")
        self.assertIn("--deep", str(caught.exception),
                      "the refusal should point at the search that reads the "
                      "deletion manifests and git")

    def test_a_note_already_in_the_archive_is_not_moved_twice(self):
        rel = self._note("a", lifecycle="dormant")
        lt.transition(self.vault, rel, "archived", actor="operator", now=NOW, rules=self.rules)
        dest = "archive/memory/semantic/a.md"
        # Asking again is a no-op, not a second nesting level.
        e = lt.transition(self.vault, dest, "archived", actor="operator", now=NOW, rules=self.rules)
        self.assertFalse(e["changed"])
        self.assertFalse((self.vault / "archive/archive").exists())

    def test_an_archived_file_whose_field_disagrees_is_not_nested_deeper(self):
        """The case the no-op above cannot reach.

        A hand edit of `lifecycle:` is an expected act — the design counts one
        as a touch — so a file can sit in `archive/` reading `dormant`. Asked to
        archive it, the lane has real work to do (the field is wrong) and no
        move to make (the file is already there). Without the guard it would
        land at `archive/archive/memory/...`, one level deeper every time.
        """
        p = self.vault / "archive/memory/semantic/a.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("---\ntitle: a\nkind: reference\nstatus: active\nslug: a\n"
                     "lifecycle: dormant\n---\n\nA plain body.\n", encoding="utf-8")

        e = lt.transition(self.vault, "archive/memory/semantic/a.md", "archived",
                          actor="operator", now=NOW, rules=self.rules)

        self.assertTrue(e["changed"], "the disagreeing field was not corrected")
        self.assertNotIn("moved_to", e, "a note already in the archive was moved")
        self.assertTrue(p.exists(), "the note left its archive path")
        self.assertFalse((self.vault / "archive/archive").exists())
        self.assertEqual(self._state("archive/memory/semantic/a.md"), "archived")

    def test_a_collision_refuses_rather_than_overwriting(self):
        rel = self._note("a", lifecycle="dormant")
        squatter = self.vault / "archive/memory/semantic/a.md"
        squatter.parent.mkdir(parents=True, exist_ok=True)
        squatter.write_text("---\ntitle: someone else\n---\n\nnot yours\n", encoding="utf-8")

        with self.assertRaises(FileExistsError):
            lt.transition(self.vault, rel, "archived", actor="operator", now=NOW, rules=self.rules)
        self.assertTrue((self.vault / rel).exists(), "the source was removed anyway")
        self.assertIn("not yours", squatter.read_text(encoding="utf-8"))

    def test_the_summary_still_counts_an_archived_note(self):
        """Both trees are walked. A summary that read only `memory/` would
        report the corpus shrinking as notes were filed."""
        rel = self._note("a", lifecycle="dormant")
        before = len(list(lt.memory_notes(self.vault)))
        lt.transition(self.vault, rel, "archived", actor="operator", now=NOW, rules=self.rules)
        self.assertEqual(len(list(lt.memory_notes(self.vault))), before)


class ThePolicy(_Vault):
    def test_a_silent_active_memory_is_named_to_sink_and_a_recent_one_is_not(self):
        old = self._note("old", lifecycle="active", created=_ago(400))
        fresh = self._note("fresh", lifecycle="active", created=_ago(30))
        bare = self._note("bare", created=_ago(400))  # no axis at all: the default, active
        r = lt.policy_pass(self.vault, now=NOW, rules=self.rules)
        self.assertEqual(sorted(rel for rel, _ in r.demoted), sorted([old, bare]))
        # The pass names; the dreaming binary sinks. Nothing moved, nothing journaled.
        self.assertEqual([self._state(x) for x in (old, bare, fresh)], ["active", "active", "active"])
        self.assertEqual(self._journal(), [])

    def test_a_recalled_dormant_memory_is_named_to_lift(self):
        rel = self._note("back", lifecycle="dormant", created=_ago(900))
        fm = {"kind": "reference", "slug": "back"}
        lifecycle.record_recall_access(self.vault, "back", fm, rel, today=TODAY)
        r = lt.policy_pass(self.vault, now=NOW, rules=self.rules)
        self.assertEqual([rel for rel, _ in r.revived], [rel])
        self.assertEqual(self._state(rel), "dormant", "the pass names the lift; the binary makes it")
        self.assertEqual(self._journal(), [])

    def test_a_dormant_memory_past_the_archive_line_is_named_never_moved(self):
        rel = self._note("cold", lifecycle="dormant", created=_ago(2000))
        near = self._note("nearly", lifecycle="dormant", created=_ago(1700))  # past 0.9 × 1825 = 1642.5
        r = lt.policy_pass(self.vault, now=NOW, rules=self.rules)
        self.assertEqual([x for x, _ in r.archive_candidates], [rel])
        self.assertEqual([x for x, _ in r.previews], [near])
        self.assertEqual(self._state(rel), "dormant", "policy never archives")
        self.assertEqual(self._journal(), [])

    def test_pinned_superseded_and_archived_never_move_by_policy(self):
        pinned = self._note("p", lifecycle="pinned", created=_ago(3000))
        sup = self._note("s", lifecycle="superseded", created=_ago(3000))
        arch = self._note("r", lifecycle="archived", created=_ago(3000))
        r = lt.policy_pass(self.vault, now=NOW, rules=self.rules)
        self.assertEqual((r.demoted, r.revived, r.archive_candidates), ([], [], []))
        self.assertEqual([self._state(x) for x in (pinned, sup, arch)], ["pinned", "superseded", "archived"])
        self.assertEqual(self._journal(), [])

    def test_a_decay_exempt_memory_is_skipped(self):
        rel = self._note("durable", lifecycle="active", created=_ago(3000), extra="lifecycle_tier: durable\n")
        r = lt.policy_pass(self.vault, now=NOW, rules=self.rules)
        self.assertEqual(r.demoted, [])
        self.assertEqual(self._state(rel), "active")

    def test_the_cap_bounds_one_cycle(self):
        for i in range(3):
            self._note(f"old-{i}", lifecycle="active", created=_ago(500))
        r = lt.policy_pass(self.vault, now=NOW, rules=self.rules, cap=1)
        self.assertEqual((len(r.demoted), r.skipped_by_cap), (1, 2))
        self.assertEqual(self._journal(), [])

    def test_the_pass_never_writes_the_binary_does(self):
        rel = self._note("old", lifecycle="active", created=_ago(500))
        r = lt.policy_pass(self.vault, now=NOW, rules=self.rules)
        self.assertEqual([x for x, _ in r.demoted], [rel])
        self.assertEqual(self._state(rel), "active")
        self.assertEqual(self._journal(), [])

    def test_thresholds_come_from_the_contract(self):
        self.assertEqual(lt.thresholds(_Rules(dormant=30, archive=90)), (30.0, 90.0))

        class _Old:
            def thresholds(self):
                return {"archive_after_days": 1825}
        self.assertEqual(lt.thresholds(_Old()), (lt.DEFAULT_DORMANT_AFTER_DAYS, 1825.0))


class TheReading(_Vault):
    def test_summary_counts_states_and_the_weeks_moves(self):
        self._note("p", lifecycle="pinned"); self._note("a1"); self._note("a2", lifecycle="active")
        old = self._note("old", lifecycle="active", created=_ago(400))
        lt.transition(self.vault, old, "dormant", actor="policy", now=NOW, rules=self.rules, reason="silent 400 days")
        lt.journal_append({"ts": _ago(20) + "T00:00:00+00:00", "rel": "memory/semantic/x.md", "from": "active",
                           "to": "dormant", "actor": "policy", "reason": "old", "run_id": None})
        s = lt.summarize(self.vault, now=TODAY, rules=self.rules)
        self.assertEqual(s["populations"]["pinned"], 1)
        self.assertEqual(s["populations"]["active"], 2)
        self.assertEqual(s["populations"]["dormant"], 1)
        self.assertEqual(s["moves"]["sank"], 1, "the three-week-old move is outside the window")
        self.assertIn("dormant 1", lt.describe(s))
        self.assertIn("sank 1", lt.describe(s))
        self.assertEqual(self._state(old), "dormant")

    def test_the_operators_own_moves_are_not_the_nights_sinks_or_revivals(self):
        # #878: a hand edit the night journals as the operator's is not a note
        # the night sank or lifted.
        for name, frm, to, actor in (("night-sank", "active", "dormant", "policy"),
                                     ("hand-sank", "active", "dormant", "operator"),
                                     ("hand-lifted", "dormant", "active", "operator")):
            lt.journal_append({"ts": _ago(1) + "T00:00:00+00:00", "rel": f"memory/semantic/{name}.md",
                               "from": frm, "to": to, "actor": actor, "reason": "r", "run_id": None})
        s = lt.summarize(self.vault, now=TODAY, rules=self.rules)
        self.assertEqual([e["rel"] for e in s["entries"]["sank"]], ["memory/semantic/night-sank.md"])
        self.assertEqual(s["moves"]["revived"], 0)
        self.assertEqual(s["moves"]["by_operator"], 2)
        self.assertIn("sank 1, revived 0", lt.describe(s))

    def test_the_scorecard_carries_the_line(self):
        self._note("a"); self._note("d", lifecycle="dormant", created=_ago(500))
        reading = corpus_scorecard._lifecycle_reading(self.vault, today=TODAY)
        self.assertEqual(reading.label, "lifecycle")
        self.assertEqual(reading.value, 1)
        self.assertIn("active 1", reading.note)
        self.assertIn("dormant 1", reading.note)


class TheCycle(_Vault):
    def test_the_cycle_never_moves_the_axis(self):
        # Sinking, lifting and naming archive candidates are the dreaming
        # binary's. The Python cycle neither moves a memory nor proposes an
        # archive (its lifecycle stage retired in agentm-vault plan 04).
        old = self._note("old", lifecycle="active", created=_ago(500))
        cold = self._note("cold", lifecycle="dormant", created=_ago(2000))
        digest = dream.run_dream(self.vault, run_id="run-cycle")
        self.assertEqual(self._state(old), "active", "sinking is the dreaming binary's, not this cycle's")
        self.assertEqual(self._state(cold), "dormant")
        self.assertEqual([p for p in digest.proposals if p.stage == "lifecycle"], [])
        self.assertEqual(self._journal(), [])


# Every test here gets its own device-local root as well as the state directory
# `_Vault` redirects. `TheCycle` runs the dream cycle, whose lint stage rebuilds
# a graph snapshot under that root, so it left a `vault-*` snapshot in the
# operator's `~/.agentm/memory/_meta` on every run.
import os.path as _osp  # noqa: E402
import sys as _sys  # noqa: E402

if _osp.dirname(_osp.abspath(__file__)) not in _sys.path:
    _sys.path.insert(0, _osp.dirname(_osp.abspath(__file__)))
from engine_state_isolation import isolate_module  # noqa: E402

isolate_module(globals())


if __name__ == "__main__":
    unittest.main()
