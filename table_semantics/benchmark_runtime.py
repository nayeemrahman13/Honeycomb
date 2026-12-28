"""Measure local stdlib-runtime canonicalization latency."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path
from typing import Sequence

from .core import TinyTableModel, canonicalize_table


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="table_semantics/artifacts/table_semantics_model.json")
    ap.add_argument("--holdout", default="table_semantics/data/final_test.json")
    ap.add_argument("--repeat", type=int, default=5)
    ap.add_argument("--out", default="table_semantics/artifacts/runtime_benchmark.json")
    args = ap.parse_args(argv)
    cases = json.loads(Path(args.holdout).read_text())["cases"]
    model = TinyTableModel.load(args.model)
    for case in cases:
        canonicalize_table(case, model)
    times = []
    for _ in range(args.repeat):
        for case in cases:
            start = time.perf_counter()
            canonicalize_table(case, model)
            times.append((time.perf_counter() - start) * 1000.0)
    payload = {
        "artifact_bytes": Path(args.model).stat().st_size,
        "tables": len(times),
        "repeat": args.repeat,
        "median_ms_per_table": statistics.median(times),
        "mean_ms_per_table": statistics.mean(times),
        "p95_ms_per_table": sorted(times)[int(0.95 * (len(times) - 1))],
        "min_ms_per_table": min(times),
        "max_ms_per_table": max(times),
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, sort_keys=True))
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
