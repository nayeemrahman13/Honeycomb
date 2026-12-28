"""Replicate one training configuration across seeds, for robust final selection."""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import time
from pathlib import Path
from typing import Any, Dict, Sequence

from .evaluate import evaluate_model
from .train import train


def run_one(job: Dict[str, Any]) -> Dict[str, Any]:
    started = time.time()
    cfg = dict(job["config"])
    try:
        artifact = train(cfg)
        out = Path(job["out_dir"]) / f"model-seed-{cfg['seed']}.json"
        out.write_text(json.dumps(artifact, indent=2, sort_keys=True))
        return {
            "ok": True,
            "config": cfg,
            "artifact": artifact,
            "synthetic_validation": artifact["validation_metrics"],
            "real_dev": evaluate_model(out, job["dev_path"]),
            "artifact_bytes": out.stat().st_size,
            "wall_seconds": time.time() - started,
        }
    except Exception as exc:
        return {"ok": False, "config": cfg, "error": repr(exc), "wall_seconds": time.time() - started}


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tables", type=int, required=True)
    ap.add_argument("--c", type=float, required=True)
    ap.add_argument("--pair-c", type=float, required=True)
    ap.add_argument("--max-pairs-per-table", type=int, required=True)
    ap.add_argument("--seeds", required=True, help="comma-separated seeds")
    ap.add_argument("--parallel", type=int, default=3)
    ap.add_argument("--dev", default="table_semantics/data/real_holdout.json")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    out_path = Path(args.out)
    out_dir = out_path.with_suffix("")
    out_dir.mkdir(parents=True, exist_ok=True)
    jobs = []
    for seed in [int(x) for x in args.seeds.split(",") if x.strip()]:
        cfg = {
            "tables": args.tables,
            "seed": seed,
            "c": args.c,
            "pair_c": args.pair_c,
            "max_pairs_per_table": args.max_pairs_per_table,
            "max_iter": 700,
            "min_precision": 0.9,
        }
        jobs.append({"config": cfg, "dev_path": args.dev, "out_dir": str(out_dir)})
    with mp.Pool(min(args.parallel, len(jobs))) as pool:
        rows = pool.map(run_one, jobs)
    payload = {"config_template": {k: v for k, v in jobs[0]["config"].items() if k != "seed"}, "results": rows}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, sort_keys=True))
    print(f"wrote {out_path} ok={sum(r.get('ok') for r in rows)}/{len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
