"""Run a strong existing hosted model as the table-semantics baseline.

This uses only the public/synthetic holdout tables.  It is evaluation-only and
never part of the Honeycomb runtime.  Set GEMINI_API_KEY in the environment.
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, Mapping, Sequence

from .core import normalize_table, parse_number
from .evaluate import HOLDOUT

PROMPT = """You are evaluating table semantics for an honest charting system.
Return ONLY valid JSON, no markdown.

For the table below, infer:
1. column measure: one of currency, percent, count, rate, duration, energy, mass, distance, index, generic_number, date, text
2. column unit_family: currency, percent, count, rate, duration, energy, mass, distance, index, generic_number, none
3. column time_granularity: none, year, quarter, month, week, day, multi_year
4. row role: data, total, subtotal, average, note
5. whether every candidate pair is a fair direct numeric comparison for charting.

Fairness rules:
- Values must share a compatible unit dimension. Convertible scales such as USD millions vs USD billions are fair after normalization.
- Counts are not comparable with rates, percentages, currency, or other dimensions.
- Percentages are comparable only when they use the same denominator/base definition.
- Rows inside one column form a snapshot comparison: row roles must match, and total/subtotal rows must not be mixed with component rows.
- Columns inside one row form a trend or multi-series comparison: mixed time granularities such as week vs month or quarter vs year are unfair. Different explicit values of the same granularity (2023 vs 2024, Jan vs Feb) are fair for a trend.
- Aggregate columns such as Total medals must not be charted beside component columns such as Gold/Silver/Bronze, although rows inside the Total column can be compared with one another.
- Related same-unit financial flows such as revenue and operating profit may compare fairly when the time window and units match. Counts of production and deliveries likewise may compare fairly when they describe the same period and population.
- Do not invent missing units or dates. If the basis is unknown or incompatible, mark unfair.

Required JSON shape:
{
  "columns": [{"index": 0, "measure": "text", "unit_family": "none", "time_granularity": "none"}],
  "rows": [{"index": 0, "role": "data"}],
  "pairs": [{"kind": "column_rows", "column": 1, "items": [0, 1], "fair": true}]
}
Use every column and row index. Return exactly one pair object for every candidate pair, preserving kind/column/row/items exactly.
"""


def table_prompt(case: Mapping[str, Any]) -> str:
    table = normalize_table(case)
    columns = []
    for c in range(table["n_cols"]):
        columns.append({"index": c, "header": table["columns"][c]["header"], "values": table["columns"][c]["values"]})
    candidates = []
    for p in case["labels"]["pairs"]:
        item = dict(p)
        item.pop("fair", None)
        if p["kind"] == "column_rows":
            c = p["column"]
            item["description"] = {
                "column_header": table["columns"][c]["header"],
                "rows": [table["rows"][i]["label"] for i in p["items"]],
                "values": [table["columns"][c]["values"][i] for i in p["items"]],
            }
        else:
            r = p["row"]
            item["description"] = {
                "row_label": table["rows"][r]["label"],
                "column_headers": [table["columns"][i]["header"] for i in p["items"]],
                "values": [table["columns"][i]["values"][r] for i in p["items"]],
            }
        candidates.append(item)
    return PROMPT + "\nTABLE:\n" + json.dumps({"title": case.get("title"), "columns": columns, "rows": [{"index": i, "label": r["label"]} for i, r in enumerate(table["rows"])]}, ensure_ascii=False) + "\nCANDIDATE_PAIRS:\n" + json.dumps(candidates, ensure_ascii=False)


def extract_json(text: str) -> Any:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object in response")
    return json.loads(text[start:end + 1])


def normalize_external(case: Mapping[str, Any], raw: Mapping[str, Any]) -> Dict[str, Any]:
    table = normalize_table(case)
    cols_in = {int(x.get("index", -1)): x for x in raw.get("columns", []) if isinstance(x, Mapping)}
    rows_in = {int(x.get("index", -1)): x for x in raw.get("rows", []) if isinstance(x, Mapping)}
    columns = []
    for c in range(table["n_cols"]):
        x = cols_in.get(c, {})
        columns.append({
            "index": c,
            "header": table["columns"][c]["header"],
            "measure": x.get("measure", "text"),
            "unit_family": x.get("unit_family", "none"),
            "time_granularity": x.get("time_granularity", "none"),
        })
    rows = []
    for r in range(table["n_rows"]):
        x = rows_in.get(r, {})
        rows.append({"index": r, "label": table["rows"][r]["label"], "role": x.get("role", "data")})
    pairs = []
    truth_keys = {}
    for p in case["labels"]["pairs"]:
        key = json.dumps({k: v for k, v in p.items() if k != "fair"}, sort_keys=True)
        truth_keys[key] = p
    for x in raw.get("pairs", []):
        if not isinstance(x, Mapping):
            continue
        p = {"kind": x.get("kind"), "items": x.get("items"), "fair": bool(x.get("fair"))}
        if p["kind"] == "column_rows":
            p["column"] = x.get("column")
        else:
            p["row"] = x.get("row")
        pairs.append(p)
    return {"columns": columns, "rows": rows, "pairs": pairs, "comparable_series": [], "warnings": []}


def call_gemini(prompt: str, api_key: str, model: str, retries: int = 3) -> Dict[str, Any]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json", "maxOutputTokens": 12000},
    }
    data = json.dumps(payload).encode()
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "x-goog-api-key": api_key})
            with urllib.request.urlopen(req, timeout=120) as resp:
                body = json.load(resp)
            text = "".join(part.get("text", "") for part in body.get("candidates", [{}])[0].get("content", {}).get("parts", []))
            return extract_json(text)
        except Exception as exc:
            last = exc
            time.sleep(2 + attempt * 4)
    raise RuntimeError(f"Gemini call failed: {last}")


def one_case(case: Mapping[str, Any], api_key: str, model: str) -> Dict[str, Any]:
    raw = call_gemini(table_prompt(case), api_key, model)
    return normalize_external(case, raw)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--holdout", default=str(HOLDOUT))
    ap.add_argument("--out", default="table_semantics/artifacts/gemini_3_1_pro_predictions.json")
    ap.add_argument("--model", default="gemini-3.1-pro-preview")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args(argv)
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise SystemExit("GEMINI_API_KEY is required")
    cases = json.loads(Path(args.holdout).read_text())["cases"]
    out_path = Path(args.out)
    if out_path.exists():
        existing = json.loads(out_path.read_text())
    else:
        existing = []
    done = len(existing)
    results = list(existing)
    remaining = cases[done:]
    print(f"cases={len(cases)} cached={done} remaining={len(remaining)} model={args.model}")
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(one_case, case, key, args.model): i for i, case in enumerate(remaining, start=done)}
        for fut in as_completed(futs):
            i = futs[fut]
            try:
                pred = fut.result()
            except Exception as exc:
                print(f"case {cases[i]['id']} failed: {exc}")
                pred = {"columns": [], "rows": [], "pairs": [], "warnings": [f"baseline_error: {exc}"]}
            while len(results) <= i:
                results.append(None)
            results[i] = pred
            print(f"done {cases[i]['id']} ({sum(x is not None for x in results)}/{len(cases)})")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(results, indent=2))
    if any(x is None for x in results):
        raise SystemExit("some cases missing")
    print(f"wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
