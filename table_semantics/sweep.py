"""Distributed hyperparameter sweep for the tiny table-semantics model.

Each worker evaluates a shard of deterministic configurations.  The sweep is
legitimately compute-bound: every configuration regenerates synthetic tables,
fits all three linear heads, validates on a fresh synthetic split, and scores
the public development holdout.  Final model selection uses the audited
development holdout with synthetic validation as a tie-breaker; final_test.json is reserved for the one-time final report.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

from .core import TinyTableModel, canonicalize_table
from .evaluate import HOLDOUT, score_predictions
from .train import train


def configs() -> List[Dict[str, Any]]:
    out = []
    # A compact but genuinely useful grid: data scale, regularization, pair
    # regularization, pair caps, and two seed/cap combinations. 108 unique
    # configurations total.
    for tables in (2000, 6000, 12000):
        for c in (0.3, 1.0, 3.0):
            for pair_c in (0.3, 1.0, 3.0):
                for max_pairs in (60, 120):
                    for seed in (13, 137):
                        out.append({
                            "tables": tables,
                            "seed": seed + (17 if max_pairs == 120 else 0),
                            "c": c,
                            "pair_c": pair_c,
                            "max_pairs_per_table": max_pairs,
                            "max_iter": 700,
                            "min_precision": 0.9,
                        })
    # Deduplicate the seed collision pattern while preserving deterministic order.
    seen = set()
    uniq = []
    for cfg in out:
        key = tuple(sorted(cfg.items()))
        if key not in seen:
            seen.add(key)
            uniq.append(cfg)
    return uniq


def score_artifact(artifact: Mapping[str, Any], holdout_path: str | Path = HOLDOUT) -> Dict[str, Any]:
    cases = json.loads(Path(holdout_path).read_text())["cases"]
    model = TinyTableModel(artifact)
    preds = [canonicalize_table(case, model) for case in cases]
    return score_predictions(cases, preds)


def run_one(job: Mapping[str, Any]) -> Dict[str, Any]:
    cfg = dict(job["config"])
    started = time.time()
    try:
        artifact = train(cfg)
        real_dev = score_artifact(artifact)
        synthetic = artifact["validation_metrics"]
        return {
            "ok": True,
            "config": cfg,
            "synthetic_validation": synthetic,
            "real_dev": {
                "pair_fair": real_dev["pair_fair"],
                "columns": real_dev["columns"],
                "rows": real_dev["rows"],
            },
            "artifact_bytes": len(json.dumps(artifact)),
            "artifact": artifact,
            "wall_seconds": round(time.time() - started, 3),
        }
    except Exception as exc:
        return {"ok": False, "config": cfg, "error": repr(exc), "wall_seconds": round(time.time() - started, 3)}


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shard", type=int, required=True)
    ap.add_argument("--shards", type=int, default=1)
    ap.add_argument("--parallel", type=int, default=1)
    ap.add_argument("--out", required=True)
    ap.add_argument("--limit", type=int, default=0, help="debug only: cap configs in this shard")
    args = ap.parse_args(argv)
    all_configs = configs()
    shard_configs = [cfg for i, cfg in enumerate(all_configs) if i % args.shards == args.shard]
    if args.limit:
        shard_configs = shard_configs[:args.limit]
    jobs = [{"config": cfg, "index": i} for i, cfg in enumerate(shard_configs)]
    started = time.time()
    print(f"shard={args.shard}/{args.shards} configs={len(jobs)} parallel={args.parallel}", flush=True)
    if args.parallel > 1:
        with mp.Pool(args.parallel) as pool:
            results = pool.map(run_one, jobs, chunksize=1)
    else:
        results = [run_one(job) for job in jobs]
    payload = {
        "shard": args.shard,
        "shards": args.shards,
        "parallel": args.parallel,
        "configs": len(jobs),
        "wall_seconds": round(time.time() - started, 3),
        "results": results,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, sort_keys=True))
    ok = sum(r["ok"] for r in results)
    print(f"wrote {out} ok={ok}/{len(results)} wall_seconds={payload['wall_seconds']}", flush=True)
    return 0 if ok == len(results) else 2


if __name__ == "__main__":
    raise SystemExit(main())
