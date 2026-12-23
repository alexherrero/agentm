#!/usr/bin/env python3
"""The nightly online-recall pass: judge what is new, and accumulate.

# Why this accumulates rather than re-measures

At the sample this arc has, the always-valid interval spans more than ±0.25 and
excludes nothing. About 45 judged turns clear that bar, 126 reach ±0.15, and 274
reach ±0.10. Re-judging the same turns every night would burn money to learn
nothing; judging *new* ones grows the sample until the number is worth reading.

So each run picks up turns nobody has judged yet, judges as many as the night's
budget allows, and appends. The pool is the measurement; a single night is a
contribution to it.

# Why it is capped, and what the cap costs

Judging bills about $0.20 a turn. Unattended and uncapped over a corpus that
grows daily, that is a three-figure monthly bill for a number nobody reads
daily. The default cap of $2 buys roughly ten turns a night, which reaches a
±0.10 interval in about a month. Raising it buys the number sooner and nothing
else.

# What it will not do

It does not re-judge. A turn's verdict is written once and stays, because a
verdict that changed on re-run would make the pool a mixture of measurements
taken at different times by an instrument known to drift five points. The drift
is reported separately rather than smeared through the history.

It does not delete. A pool that shrinks when traffic ages out would make the
interval narrow and widen for reasons that have nothing to do with recall.

# A failed call is not a verdict

A call that came back with no verdict (a lapsed login, a usage limit, an answer
that would not parse) says nothing about the turn. It goes in the pool's
`failed` list, never in `rows`, so it is in no count and the turn can be asked
again. Until 2026-11-30 a failed row sat among the judged ones and its turn was
never retried: 3,927 of 4,823 rows were failures, 1,928 of them from one night.
A pool still holding such rows is put right when it is loaded, and the rows are
kept whole under `failed`.

The retry rule is deliberately small, because the cap is $2 and thousands of old
failures would take every night of it for most of a year:

* only a turn from the last `RETRY_DAYS` days is asked again. Older ones stay
  out of the count and out of the queue, so they are neither judged nor lost;
* no turn is asked more than `MAX_ATTEMPTS` times, so one that cannot be judged
  stops costing;
* retries go first but take at most `RETRIES_PER_NIGHT` calls. Behind the fresh
  turns they would never run, since the queue is longer than any night;
* `STOP_AFTER_FAILURES` failures in a row end the night. A dead login fails every
  call the same way and for free, so the cap alone would let it spend one attempt
  on every turn in the queue.

# It asks the night's spend ledger before every call

The judge is one of several checks sharing one cap a night (`spend_ledger`,
10 dollars by default; task 212 step 5). Each call first takes a hold of
`HOLD_PER_CALL_USD` from the ledger. When the ledger refuses, at its cap or
because a call came back with no price, the night ends there, the run records
why, and the job says "stopped at cap". The judge's own `--max-spend` still
applies inside that.
"""
from __future__ import annotations

import argparse
import collections
import datetime
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import build_label_worksheet as bw  # noqa: E402
import online_recall_row  # noqa: E402
import recall_traffic  # noqa: E402
import spend_ledger  # noqa: E402
import sufficient_context as sc  # noqa: E402

DEFAULT_CAP_USD = 2.0
CHECK = "recall-judge"
# A call usually costs about $0.20 (CLAUDE_RATE_USD); the hold is well above
# that so a dear call stays inside what the ledger set aside for it.
HOLD_PER_CALL_USD = 0.50
POOL_NAME = "online-recall-pool.json"

VERDICTS = ("sufficient", "insufficient", "n/a")

# Why these four, and why they are small: the module docstring.
RETRY_DAYS = 7
MAX_ATTEMPTS = 3
RETRIES_PER_NIGHT = 3
STOP_AFTER_FAILURES = 5


def pool_path(vault: pathlib.Path) -> pathlib.Path:
    return online_recall_row.labelling_dir(vault) / POOL_NAME


def load_pool(path: pathlib.Path) -> dict:
    """The pool, with every failed call apart from the verdicts."""
    if not path.exists():
        return {"rows": [], "failed": [], "runs": []}
    pool = json.loads(path.read_text(encoding="utf-8"))
    rows = pool.get("rows", [])
    pool["rows"] = [r for r in rows if r.get("verdict") in VERDICTS]
    pool["failed"] = pool.get("failed", []) + [
        r for r in rows if r.get("verdict") not in VERDICTS]
    return pool


def _epoch(ts) -> float | None:
    try:
        return datetime.datetime.fromisoformat(
            str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def unjudged(turns: list, pool: dict, *, now: float = None) -> list:
    """Turns to ask about, retries first.

    Keyed on session+timestamp rather than the prompt hash: 32 hashes cover 83
    turns in this corpus, so a hash-keyed check would skip turns it had never
    actually judged.
    """
    now = time.time() if now is None else now
    judged = {r.get("turn_key") for r in pool.get("rows", [])}
    attempts = collections.Counter(
        r.get("turn_key") for r in pool.get("failed", []))
    retries, fresh, queued = [], [], set()
    for t in turns:
        key = sc.turn_key(t)
        # A resumed session repeats its turns in a second transcript; asking
        # twice in one night buys nothing.
        if key in judged or key in queued:
            continue
        if not attempts[key]:
            fresh.append(t)
            queued.add(key)
            continue
        at = _epoch(t.get("ts"))
        if (at is not None and now - at <= RETRY_DAYS * 86400
                and attempts[key] < MAX_ATTEMPTS
                and len(retries) < RETRIES_PER_NIGHT):
            retries.append(t)
            queued.add(key)
    return retries + fresh


def run(vault: pathlib.Path, *, cap: float = DEFAULT_CAP_USD,
        judge: str = "claude", now: float = None,
        ledger: spend_ledger.Ledger = None) -> dict:
    """One night's contribution to the pool."""
    now = time.time() if now is None else now
    # The ledger reads the real clock at each call, so a run that crosses noon
    # charges its later calls to the new night.
    ledger = ledger or spend_ledger.Ledger()
    inner = sc.caller_for(judge)

    def default_call(prompt, **kw):
        return sc.completeness_grade._call_claude_json(prompt, **kw)

    call = spend_ledger.guarded(inner or default_call, ledger, CHECK,
                                hold_usd=HOLD_PER_CALL_USD)
    out = pool_path(vault)
    pool = load_pool(out)

    everything = [t for t in recall_traffic.iter_injections(with_text=True)
                  if t.get("_prompt") and t.get("_injected")
                  and not bw.is_machine_prompt(t.get("_prompt"))]
    todo = unjudged(everything, pool, now=now)

    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    spent, judged, failed, in_a_row = 0.0, [], [], 0
    stopped_by = None
    # A Gemini judge takes a Gemini model: judge_turn's default is Claude's.
    model, why = (sc.MODEL, "") if judge == "claude" else sc.agy_judge_model()
    if why:
        stopped_by = {"why": "no judge model", "said": f"stopped: {why}"}
    for t in [] if why else todo:
        if spent >= cap or in_a_row >= STOP_AFTER_FAILURES:
            break
        try:
            row = sc.judge_turn(t, replicates=1, caller=call, model=model)
        except spend_ledger.Stopped as exc:
            stopped_by = {"why": exc.why, "said": str(exc)}
            break
        except OSError as exc:
            # The ledger couldn't be written or locked. Stop asking, but keep
            # the verdicts already paid for tonight: the pool is still written.
            stopped_by = {"why": "ledger error",
                          "said": f"stopped: the spend ledger failed ({exc})"}
            break
        spent += float(row.get("cost_usd") or 0)
        row["arm"] = t.get("arm")
        row["ts"] = t.get("ts")
        row.pop("_missing", None)
        if row.get("verdict") in VERDICTS:
            in_a_row = 0
            judged.append(row)
        else:
            in_a_row += 1
            failed.append({**row, "at": at})

    left = len(todo) - len(judged) - len(failed)
    stopped = in_a_row >= STOP_AFTER_FAILURES
    pool["rows"] += judged
    pool["failed"] += failed
    pool["runs"] = pool.get("runs", []) + [{
        "at": at, "judged": len(judged), "failed": len(failed),
        "stopped_on_failures": stopped, "cost_usd": round(spent, 2),
        "ledger_usd": round(call.counted, 2),
        "stopped_by_ledger": stopped_by,
        "corpus": len(everything), "unjudged_remaining": left,
    }]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(pool, indent=2) + "\n", encoding="utf-8")

    scored = [r for r in pool["rows"]
              if r.get("verdict") in ("sufficient", "insufficient")]
    return {
        "judged_tonight": len(judged),
        "failed_tonight": len(failed),
        "stopped_on_failures": stopped,
        "stopped_by_ledger": stopped_by,
        "cost_usd": round(spent, 2),
        # What counted against the night's cap: failed and unpriced calls are
        # counted at their hold, so this can be more than cost_usd.
        "ledger_usd": round(call.counted, 2),
        "pool_total": len(pool["rows"]),
        "pool_scored": len(scored),
        "pool_failed": len(pool["failed"]),
        "unjudged_remaining": left,
        "pool": str(out),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--max-spend", type=float, default=DEFAULT_CAP_USD)
    ap.add_argument("--judge", default="claude")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    try:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import harness_memory
        vault = pathlib.Path(harness_memory.vault_path())
    except Exception as exc:  # noqa: BLE001
        # Graceful-skip, like every other scheduled job here: a missing vault
        # is a machine without this feature, not a failure worth alarming on.
        print(f"online-recall: no vault resolved ({exc}) — skipping",
              file=sys.stderr)
        return 0

    got = run(vault, cap=args.max_spend, judge=args.judge)
    if args.json:
        print(json.dumps(got, indent=2))
    else:
        print(f"online-recall: judged {got['judged_tonight']} new turns "
              f"(${got['cost_usd']:.2f}), pool now {got['pool_total']} "
              f"({got['pool_scored']} scored), "
              f"{got['unjudged_remaining']} still unjudged, "
              f"{got['failed_tonight']} calls failed"
              + (", stopped early on failures"
                 if got["stopped_on_failures"] else ""))
        if got["stopped_by_ledger"]:
            print(f"online-recall: {got['stopped_by_ledger']['said']}")
        # The runner books a job's cost from a JSON last line; without it the
        # judge's nightly spend was booked as $0.00.
        print(json.dumps({"total_cost_usd": got["ledger_usd"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
