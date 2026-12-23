#!/usr/bin/env python3
"""Tests for recall.py's stream-admission contract (GH #92).

`recall.py query` runs this engine. The prompt hook did too when the bug was
found, and has searched the memory index in `agentmd` since task 214.

The bug these pin: on any machine with `sentence-transformers` installed --
`embed.py`'s documented DEFAULT mode -- `memory-recall-prompt-submit` returned
ZERO entries for every prompt, taking ~4s to do it. The hook still fired, still
exited 0, and still reported the overrun honestly, so nothing anywhere went
red. It was indistinguishable from an empty vault.

The mechanism was an ordering-and-accounting problem in three parts:

  1. `_vec_search` embedded the query BEFORE checking whether the vector index
     could be opened at all. A cold sentence-transformers load costs ~3900ms
     against a 300ms budget, and on a host whose sqlite3 lacks
     `enable_load_extension` (macOS system Python) the index can NEVER open --
     so the entire budget was spent producing a vector with nowhere to go.
  2. Having blown the budget, `_vec_search` then re-checked the deadline and
     discarded the embedding it had just paid for.
  3. `_bm25_search` ran next, found no time left, and returned {} on its first
     loop iteration -- despite the call site's comment promising "even if vec
     consumed most of the budget, we try it."

Both halves empty -> zero results.

The contract adopted in response, and pinned here: **a recall stream runs to
completion or does not run at all.** Cheap checks precede expensive ones, an
unaffordable cold model load is declined rather than attempted-and-discarded,
and a corpus walk cut short by the deadline has its results thrown away rather
than fused. That last point is not fastidiousness: `_bm25_search` computes IDF
and `avgdl` over the candidate set the walk actually reached, so a truncated
walk yields a *differently-scored ranking over an arbitrary subset*, not a
prefix of the real one. On the operator's 1745-entry vault a 300ms budget
reaches ~70 entries and confidently reports whichever ones the directory walk
happened to visit first.

These tests are hermetic: no `sentence-transformers`, no `sqlite-vec`, no
network. The expensive dependency is replaced by a spy that records whether it
was called, which is the actual assertion for the ordering rules -- pinning
"the embedder was never invoked" is what stops the 4s cost from silently
returning, and unlike a wall-clock assertion it holds on any machine.

**Timing discipline.** Every test here is about which admission branch a given
budget selects. None is about how fast the host is, and any test that lets the
two get mixed up is testing the runner. Two ways that has actually happened:

  - `deadline=time.monotonic() + 0.300` reads as "300ms of budget" but delivers
    "300ms minus however long this host took to get here", which on a loaded
    shared runner has been the entire budget. Use `_a_budget_of` instead, which
    freezes the clock so the figure is exact.
  - A test that asserts something about a search which RAN has a precondition
    the host can fail to meet. Give it `_GENEROUS_BUDGET_MS` and call
    `_require_a_completed_search` first, so a starved run says it was starved
    rather than failing on the downstream assertion as if the code were broken.

A test that needs the opposite -- a stream that was blocked -- cannot get there
by asking for a 1ms budget either, however safe that sounds. That is the hook
suites' idiom and it relies on a fresh interpreter and a real index open to
burn the millisecond; in-process, with every module already imported, a
one-entry vault walks well inside it. Use `_an_exhausted_budget`, which elapses
the deadline on a fake clock rather than betting on the host being slow.

Run: python3 scripts/test_recall_stream_admission.py
"""
from __future__ import annotations

import contextlib
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_SKILL_SCRIPTS = _HERE.parent / "harness" / "skills" / "memory" / "scripts"
if str(_SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SKILL_SCRIPTS))

import recall  # noqa: E402

# 10x the production interactive budget, for the tests whose subject is what a
# completed search reports rather than how long one takes. Same figure and same
# reasoning as the hook suites' fixtures (PR #418).
_GENEROUS_BUDGET_MS = 3000


def _write_entry(directory: Path, slug: str, body: str, *, tags: str = "") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{slug}.md"
    path.write_text(
        f"---\nname: {slug}\nkind: fix\ntags: [{tags}]\n---\n\n{body}\n",
        encoding="utf-8",
    )
    return path


class _FakeClock:
    """Monotonic clock that advances a fixed step on every read.

    Wall-clock timing cannot express "stop the walk at entry 20" reproducibly —
    a real budget small enough to truncate on a fast machine truncates at zero
    on a slow one, and the difference between those two is exactly the
    difference between this suite testing the discard and not testing it.
    Counting reads makes the truncation point a property of the test rather
    than of the machine running it.
    """

    def __init__(self, start: float = 1000.0, step: float = 0.001):
        self._t = start
        self._step = step

    def now(self) -> float:
        """Read the current value WITHOUT advancing — for computing deadlines."""
        return self._t

    def __call__(self) -> float:
        value = self._t
        self._t += self._step
        return value


@contextlib.contextmanager
def _a_budget_of(ms: float):
    """Hold exactly `ms` of remaining budget open for the duration of the call.

    `deadline = time.monotonic() + 0.300` states an intent the wall clock does
    not keep. It reads as "300ms of budget", but what the code under test
    actually sees is "300ms minus however long this host took to get from that
    line to the admission check" -- and on a loaded shared runner that
    difference has been the whole budget. A frozen clock makes the number the
    test names the number the code reads, on any machine.

    Freezing rather than expiring is the point: these callers are about which
    branch a given remaining budget selects, so the budget has to still be
    there when the branch is chosen.
    """
    clock = _FakeClock(step=0.0)
    deadline = clock.now() + ms / 1000.0
    with unittest.mock.patch.object(recall.time, "monotonic", clock):
        yield deadline


@contextlib.contextmanager
def _an_exhausted_budget():
    """Elapse the budget before the first stream is reached, on any host.

    The obvious alternative -- ask for a 1ms budget and rely on setup costing
    more than that -- is the hook suites' idiom, and it does not transfer
    in-process. There, a fresh interpreter and a real sqlite-vec index open
    guarantee the starvation. Here every module is already imported, and a host
    whose sqlite3 cannot load extensions declines the index in microseconds, so
    a one-entry vault finishes comfortably inside 1ms; observed doing exactly
    that on macOS system Python, which reported `Loaded 1` where the test wanted
    a blocked stream. A clock that jumps a full second per read starves the walk
    everywhere instead of on the slow half of the fleet.

    Safe to patch globally for the duration: `vault_lock` reads the same clock,
    but only inside its contention-retry loop, which an uncontended write in a
    fresh temp vault never enters.
    """
    with unittest.mock.patch.object(recall.time, "monotonic", _FakeClock(step=1.0)):
        yield


class LexicalCompletenessTests(unittest.TestCase):
    """Rule 2: a truncated corpus walk is discarded, never fused."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self._tmp.name) / "vault"
        # Enough entries that a mid-walk deadline leaves a real remainder.
        for i in range(120):
            _write_entry(
                self.vault / "memory", f"entry-{i:03d}",
                f"Entry {i} discusses quokka migration and zorbulax resets.",
            )
        self.addCleanup(self._tmp.cleanup)

    def test_complete_walk_reports_complete(self):
        status: dict = {}
        results = recall._bm25_search(self.vault, ["quokka"], status=status)
        self.assertTrue(status["complete"])
        self.assertEqual(status["walked"], status["total"])
        self.assertTrue(results, "sanity: the corpus does contain 'quokka'")

    def test_elapsed_deadline_marks_the_walk_incomplete(self):
        status: dict = {}
        recall._bm25_search(
            self.vault, ["quokka"],
            deadline=time.monotonic() - 1.0, status=status,
        )
        self.assertFalse(status["complete"])
        self.assertEqual(status["walked"], 0)
        self.assertEqual(status["total"], 120)

    def test_query_discards_an_incomplete_lexical_ranking(self):
        """The behavioral heart of the fix.

        Before GH #92's repair the truncated ranking was fused and returned,
        so recall confidently surfaced whichever entries the directory walk
        reached first. Returning nothing is the correct answer here — an
        arbitrary ranking presented as a real one is worse than silence,
        because nothing downstream can tell the difference.

        The deadline has to elapse PARTWAY through the walk, which is why this
        drives a fake clock instead of passing an already-expired deadline. An
        expired deadline stops the walk at zero entries, so the results are
        empty before any discarding happens and the test passes whether or not
        the discard exists — verified by mutation: deleting the discard left an
        earlier version of this test green. The two assertions that matter are
        paired: the lexical half alone must produce a NON-EMPTY partial
        ranking, and `query()` given the same deadline must return nothing.
        """
        clock = _FakeClock(step=0.001)
        deadline = clock.now() + 0.050  # trips ~50 calls in, mid-walk

        with unittest.mock.patch.object(recall.time, "monotonic", clock):
            lexical_status: dict = {}
            partial = recall._bm25_search(
                self.vault, ["quokka"], deadline=deadline, status=lexical_status,
            )

        self.assertFalse(lexical_status["complete"])
        self.assertGreater(
            lexical_status["walked"], 0,
            "the fake clock must let the walk start, or this test cannot "
            "distinguish discarding from never having anything to discard",
        )
        self.assertLess(lexical_status["walked"], lexical_status["total"])
        self.assertTrue(
            partial,
            "the truncated walk must produce a non-empty ranking — that "
            "arbitrary ranking is precisely what must not reach the caller",
        )

        clock2 = _FakeClock(step=0.001)
        deadline2 = clock2.now() + 0.050
        with unittest.mock.patch.object(recall.time, "monotonic", clock2):
            status: dict = {}
            results = recall.query(
                vault=self.vault, query_text="quokka",
                deadline=deadline2, status=status,
            )

        self.assertFalse(status["lexical"]["complete"])
        self.assertEqual(
            results, [],
            "a partially-walked ranking reached the caller; it must be "
            "discarded, not fused",
        )

    def test_expired_deadline_yields_nothing_to_discard(self):
        """The trivial case, kept separate so the one above stays honest."""
        status: dict = {}
        results = recall.query(
            vault=self.vault,
            query_text="quokka migration",
            deadline=time.monotonic() - 1.0,
            status=status,
        )
        self.assertEqual(results, [])
        self.assertFalse(status["lexical"]["complete"])
        self.assertFalse(status["searched"])

    def test_status_records_coverage_for_a_partial_walk(self):
        """`walked` / `total` must be real numbers, not placeholders.

        They are what the transparency line quotes back to the operator, and a
        hardcoded 0-of-0 would read as plausible while telling them nothing.

        The fake clock is doing the same job here as in the discard test above.
        This used to pass a real 0.5ms deadline and then assert only
        `walked <= total`, which holds for a walk that completed, a walk that
        was truncated, and a walk that never started -- so it could not tell a
        real coverage report from a placeholder, which is the one thing it
        exists to check. The partial walk is now established rather than hoped
        for, and both numbers are pinned against it.
        """
        clock = _FakeClock(step=0.001)
        deadline = clock.now() + 0.050  # trips ~50 calls in, mid-walk
        status: dict = {}
        with unittest.mock.patch.object(recall.time, "monotonic", clock):
            recall._bm25_search(
                self.vault, ["quokka"], deadline=deadline, status=status,
            )
        self.assertFalse(status["complete"])
        self.assertEqual(status["total"], 120)
        self.assertGreater(status["walked"], 0)
        self.assertLess(status["walked"], status["total"])


# Every test here gets its own engine state directory. A served recall records
# its hits in `.heat.json` and `.lifecycle.json`, which have lived there since
# the memory-root trims (agentm-vault plan 05), so a hand run wrote fixture
# hits into the machine's own sidecars.
import os.path as _osp  # noqa: E402
import sys as _sys  # noqa: E402

if _osp.dirname(_osp.abspath(__file__)) not in _sys.path:
    _sys.path.insert(0, _osp.dirname(_osp.abspath(__file__)))
from engine_state_isolation import isolate_module  # noqa: E402

isolate_module(globals())


if __name__ == "__main__":
    unittest.main(verbosity=2)
