#!/usr/bin/env python3
"""sweep_archive_demotion — score candidate finished-work multipliers, in process.

The multiplier recall applies to a note under `archive`, `_archive` or
`completed` (`recall._ARCHIVE_DEMOTION`, the Go arm's `ClassArchiveClass`) was
chosen by this sweep, not by guess. Each candidate is scored on two sets:

  (a) the v6 query set — questions about finished work, whose expected notes
      mostly sit under a project's `completed/` folder; and
  (b) the live-work gold set (gold-set-v3.json) — scored the way the retrieval
      gate scores it (`eval_retrieval_shipped.score`: gate questions only, a
      question whose own expected notes have since become finished work leaves
      the gate), but through in-process `recall.query`, so no daemon is needed
      and nothing touches the live service.

In-process recall has no dense arm, so (b) is a lexical proxy for the gate: it
shows whether a candidate moves live-work questions, not the gate's own number.

Usage: MEMORY_ROOT=<memory root> python3 scripts/health/sweep_archive_demotion.py
           [--values 0.30,0.5,...] [--json out.json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_HERE.parent.parent / "harness" / "skills" / "memory" / "scripts"))

import eval_retrieval_shipped as shipped  # noqa: E402
import eval_v6_retrieval as v6  # noqa: E402
import recall  # noqa: E402

DEFAULT_VALUES = (0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90, 1.00)


def _norm(path: str) -> str:
    while path.startswith("../"):
        path = path[3:]
    return path


def score_v6(vault: Path, query_set: Path) -> dict:
    result = v6.run_eval(vault, query_set)
    return {"r_at_5": result["accuracy"]["new_r_at_5"],
            "p_at_5": result["accuracy"]["new_p_at_5"],
            "avg_rank": result["compression"]["new_avg_rank_to_first_hit"],
            "missing": result["expected_files_missing"]}


def score_gold(vault: Path, k: int = 5) -> dict:
    def rows(_binary, question, kk, mode=None, record=None):
        res = recall.query(vault=vault, query_text=question, k=kk)
        return [(_norm(r["path"]), r.get("score")) for r in res]

    shipped._search_rows = rows
    out = shipped.score("", shipped.load_gold(), k)
    return {"gate_hits": out["gate_hits"], "gate_scored": out["gate_scored"],
            "hits": out["hits"], "scored": out["scored"],
            "false_positives": out.get("false_positives")}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--values", default=",".join(str(v) for v in DEFAULT_VALUES))
    p.add_argument("--json", default=None)
    args = p.parse_args(argv)
    vault = v6._resolve_vault(None)
    if vault is None or not vault.exists():
        print("sweep: set MEMORY_ROOT to the memory root", file=sys.stderr)
        return 2
    rows = []
    for value in [float(v) for v in args.values.split(",")]:
        recall._ARCHIVE_DEMOTION = value
        row = {"multiplier": value, "v6": score_v6(vault, v6._DEFAULT_QUERY_SET),
               "gold": score_gold(vault)}
        rows.append(row)
        print(f"{value:.2f}  v6 R@5 {row['v6']['r_at_5']:.3f} avg-rank {row['v6']['avg_rank']}  "
              f"gold gate {row['gold']['gate_hits']}/{row['gold']['gate_scored']} "
              f"all {row['gold']['hits']}/{row['gold']['scored']} "
              f"fp {row['gold']['false_positives']}", flush=True)
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
