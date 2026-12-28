"""Merge boat.dev sweep shards and select the exported model artifact."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Sequence


def load_results(paths: Sequence[str | Path]) -> List[Dict[str, Any]]:
    rows = []
    for path in paths:
        payload = json.loads(Path(path).read_text())
        for row in payload.get("results", []):
            if row.get("ok"):
                row["shard"] = payload.get("shard")
                rows.append(row)
    return rows


def rank_key(row: Dict[str, Any]):
    pair_dev = row["real_dev"]["pair_fair"]
    pair_syn = row["synthetic_validation"]["pair_fair_validation_at_threshold"]
    cols = row["real_dev"]["columns"]
    # Development holdout is the product-shaped validation set; synthetic
    # validation breaks close ties and larger data wins remaining ties.  A
    # separate final_test.json remains reserved for the report.
    return (
        pair_dev["f1"],
        pair_dev["precision"],
        pair_syn["f1"],
        cols["measure"]["accuracy"],
        row["config"]["tables"],
        -row["wall_seconds"],
    )


def group_key(config: Dict[str, Any]):
    return (
        config["tables"], config["c"], config["pair_c"], config["max_pairs_per_table"],
    )


def select_robustly(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Select the best replicated hyperparameter group, then its best seed.

    The development holdout is small and several configurations saturate it.
    The sweep already contains two seeds per hyperparameter group, so use the
    group mean/minimum rather than a single lucky seed. Sub-millimetre synthetic
    differences are not product evidence; when mean validation F1 rounds to the
    same 0.001, prefer the larger training scale.
    """
    groups: Dict[Any, List[Dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(group_key(row["config"]), []).append(row)

    def group_stats(members: List[Dict[str, Any]]):
        def devf(row): return row["real_dev"]["pair_fair"]["f1"]
        def devp(row): return row["real_dev"]["pair_fair"]["precision"]
        def synf(row): return row["synthetic_validation"]["pair_fair_validation_at_threshold"]["f1"]
        return {
            "min_dev_f1": min(devf(r) for r in members),
            "mean_dev_f1": sum(devf(r) for r in members) / len(members),
            "min_dev_precision": min(devp(r) for r in members),
            "mean_syn_f1": sum(synf(r) for r in members) / len(members),
            "min_syn_f1": min(synf(r) for r in members),
            "replications": len(members),
        }

    def group_rank(item):
        key, members = item
        st = group_stats(members)
        # Round synthetic F1 to the nearest 0.001: beyond that is optimizer/data-split
        # noise for product selection, so larger training data wins the tie.
        return (
            st["min_dev_f1"], st["mean_dev_f1"], st["min_dev_precision"],
            round(st["mean_syn_f1"], 3), key[0], st["mean_syn_f1"], st["min_syn_f1"],
        )

    best_key, members = max(groups.items(), key=group_rank)
    best = max(members, key=rank_key)
    return {"row": best, "group": dict(best=best, key=best_key, members=members, stats=group_stats(members), all_groups={str(k): group_stats(v) for k, v in groups.items()})}


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("shards", nargs="+")
    ap.add_argument("--model-out", default="table_semantics/artifacts/table_semantics_model.json")
    ap.add_argument("--summary-out", default="table_semantics/artifacts/sweep_summary.json")
    args = ap.parse_args(argv)
    rows = load_results(args.shards)
    if not rows:
        raise SystemExit("no successful rows")
    rows.sort(key=rank_key, reverse=True)
    selection = select_robustly(rows)
    best = selection["row"]
    model_out = Path(args.model_out)
    model_out.parent.mkdir(parents=True, exist_ok=True)
    model_out.write_text(json.dumps(best["artifact"], indent=2, sort_keys=True))
    summary = {
        "successful_configs": len(rows),
        "best_config": best["config"],
        "best_real_dev": best["real_dev"],
        "best_synthetic_validation": best["synthetic_validation"],
        "best_artifact_bytes": best["artifact_bytes"],
        "best_wall_seconds": best["wall_seconds"],
        "selection": {
            "method": "two-seed hyperparameter group mean/minimum; synthetic mean F1 rounded to 0.001 before preferring larger training scale",
            "group_key": selection["group"]["key"],
            "group_stats": selection["group"]["stats"],
            "member_seeds": [row["config"]["seed"] for row in selection["group"]["members"]],
        },
        "leaderboard": [
            {
                "rank": i + 1,
                "config": row["config"],
                "synthetic_pair_f1": row["synthetic_validation"]["pair_fair_validation_at_threshold"]["f1"],
                "real_dev_pair": row["real_dev"]["pair_fair"],
                "wall_seconds": row["wall_seconds"],
                "artifact_bytes": row["artifact_bytes"],
            }
            for i, row in enumerate(rows[:20])
        ],
    }
    summary_out = Path(args.summary_out)
    summary_out.parent.mkdir(parents=True, exist_ok=True)
    summary_out.write_text(json.dumps(summary, indent=2, sort_keys=True))
    print(json.dumps({"best_config": best["config"], "best_real_dev_pair": best["real_dev"]["pair_fair"], "model_out": str(model_out), "successful_configs": len(rows)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
