"""Evaluate table-semantics models on the manually audited public holdout."""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

from .core import TinyTableModel, canonicalize_table, extract_time_window, extract_unit, normalize_table, parse_number

HOLDOUT = Path(__file__).with_name("data") / "real_holdout.json"


def prf1(tp: int, fp: int, fn: int) -> Dict[str, float]:
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "tp": tp, "fp": fp, "fn": fn}


def accuracy(y_true: Sequence[Any], y_pred: Sequence[Any]) -> float:
    return sum(a == b for a, b in zip(y_true, y_pred)) / max(1, len(y_true))


def macro_f1(y_true: Sequence[Any], y_pred: Sequence[Any]) -> float:
    labels = sorted(set(y_true) | set(y_pred), key=str)
    vals = []
    for label in labels:
        tp = sum(t == label and p == label for t, p in zip(y_true, y_pred))
        fp = sum(t != label and p == label for t, p in zip(y_true, y_pred))
        fn = sum(t == label and p != label for t, p in zip(y_true, y_pred))
        vals.append(prf1(tp, fp, fn)["f1"])
    return sum(vals) / max(1, len(vals))


def pair_key(p: Mapping[str, Any]) -> Tuple[Any, ...]:
    return (p["kind"], p.get("column", p.get("row")), tuple(p["items"]))


def empty_prediction(case: Mapping[str, Any], reason: str) -> Dict[str, Any]:
    table = normalize_table(case)
    return {
        "columns": [{"index": i, "header": c["header"], "measure": "text", "unit": extract_unit(c["header"], c["values"]), "time": extract_time_window(c["header"])} for i, c in enumerate(table["columns"])],
        "rows": [{"index": i, "label": r["label"], "role": "data"} for i, r in enumerate(table["rows"])],
        "pairs": [],
        "comparable_series": [],
        "warnings": [reason],
    }


def shipped_guard_prediction(case: Mapping[str, Any]) -> Dict[str, Any]:
    """Approximate the pre-change chart guard when numbers reached it.

    The shipped compiler validated geometry and one narrow cadence regex, but
    it did not identify totals, denominators, units, measure classes, or table
    time windows.  In pair space that is close to accepting every candidate.
    """
    table = normalize_table(case)
    columns = [
        {"index": i, "header": c["header"], "measure": "generic_number", "unit": extract_unit(c["header"], c["values"]), "time": extract_time_window(c["header"])}
        for i, c in enumerate(table["columns"])
    ]
    rows = [{"index": i, "label": r["label"], "role": "data"} for i, r in enumerate(table["rows"])]
    pairs = []
    for truth in case["labels"]["pairs"]:
        p = {k: v for k, v in truth.items() if k != "fair"}
        p["fair"] = True
        p["confidence"] = 1.0
        pairs.append(p)
    return {"columns": columns, "rows": rows, "pairs": pairs, "comparable_series": [], "warnings": []}


def compiler_rule_prediction(case: Mapping[str, Any]) -> Dict[str, Any]:
    """Approximate strict text rules if a structured table reached them.

    The pre-change app did not pass structured tables this far; this is a
    generous counterfactual baseline using deterministic unit, scale, basis, time, and total rules.
    """
    table = normalize_table(case)
    cols = []
    for i, col in enumerate(table["columns"]):
        unit = extract_unit(col["header"], col["values"])
        time = extract_time_window(col["header"])
        numeric_frac = sum(parse_number(v) is not None for v in col["values"]) / max(1, len(col["values"]))
        measure = "text" if numeric_frac < 0.5 else ("currency" if unit["family"] == "currency" else "percent" if unit["family"] == "percent" else "generic_number")
        cols.append({"index": i, "header": col["header"], "measure": measure, "unit": unit, "time": time})
    rows = []
    for i, row in enumerate(table["rows"]):
        low = row["label"].lower()
        role = "total" if re.search(r"\b(total|overall|all items)\b", low) else "subtotal" if "subtotal" in low or "sub-total" in low else "data"
        rows.append({"index": i, "label": row["label"], "role": role})
    pairs = []
    for c in range(table["n_cols"]):
        if cols[c]["measure"] == "text":
            continue
        for a in range(table["n_rows"]):
            for b in range(a + 1, table["n_rows"]):
                if parse_number(table["columns"][c]["values"][a]) is None or parse_number(table["columns"][c]["values"][b]) is None:
                    continue
                fair = rows[a]["role"] == rows[b]["role"] == "data"
                pairs.append({"kind": "column_rows", "column": c, "items": [a, b], "fair": fair, "confidence": 1.0 if fair else 0.0})
    for r in range(table["n_rows"]):
        numeric_cols = [c for c in range(table["n_cols"]) if cols[c]["measure"] != "text" and parse_number(table["columns"][c]["values"][r]) is not None]
        for x, a in enumerate(numeric_cols):
            for b in numeric_cols[x + 1:]:
                ua, ub = cols[a]["unit"], cols[b]["unit"]
                ta, tb = cols[a]["time"], cols[b]["time"]
                agg_a = bool(re.search(r"\b(total|combined|all items)\b", cols[a]["header"], re.I))
                agg_b = bool(re.search(r"\b(total|combined|all items)\b", cols[b]["header"], re.I))
                convertible = ua["family"] in {"currency", "count", "energy", "mass", "distance"}
                units_compatible = ua["unit"] == ub["unit"] or convertible
                fair = (
                    ua["family"] == ub["family"] and ua["family"] != "none"
                    and units_compatible
                    and (ua.get("denominator") or "") == (ub.get("denominator") or "")
                    and (ua.get("basis") or "") == (ub.get("basis") or "")
                    and ta["granularity"] == tb["granularity"]
                    and agg_a == agg_b
                    and rows[r]["role"] == "data"
                )
                pairs.append({"kind": "row_columns", "row": r, "items": [a, b], "fair": fair, "confidence": 1.0 if fair else 0.0})
    return {"columns": cols, "rows": rows, "pairs": pairs, "comparable_series": [], "warnings": []}


def score_predictions(cases: Sequence[Mapping[str, Any]], predictions: Sequence[Mapping[str, Any]], include_examples: bool = False) -> Dict[str, Any]:
    col_true: Dict[str, List[Any]] = defaultdict(list)
    col_pred: Dict[str, List[Any]] = defaultdict(list)
    row_true, row_pred = [], []
    tp = fp = fn = tn = 0
    pair_rows = []
    case_counts: Dict[str, Dict[str, int]] = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0, "tn": 0})
    missing_pairs = 0
    for case, pred in zip(cases, predictions):
        truth_cols = {x["index"]: x for x in case["labels"]["columns"]}
        pred_cols = {x["index"]: x for x in pred.get("columns", [])}
        for i, truth in truth_cols.items():
            pc = pred_cols.get(i, {})
            col_true["measure"].append(truth["measure"])
            col_pred["measure"].append(pc.get("measure", pc.get("label", "text")))
            col_true["unit_family"].append(truth.get("unit_family", "none"))
            col_pred["unit_family"].append((pc.get("unit") or {}).get("family", pc.get("unit_family", "none")))
            col_true["time_granularity"].append(truth.get("time_granularity", "none"))
            col_pred["time_granularity"].append((pc.get("time") or {}).get("granularity", pc.get("time_granularity", "none")))
        truth_rows = {x["index"]: x for x in case["labels"]["rows"]}
        pred_rows = {x["index"]: x for x in pred.get("rows", [])}
        for i, truth in truth_rows.items():
            pr = pred_rows.get(i, {})
            row_true.append(truth["role"])
            row_pred.append(pr.get("role", pr.get("label", "data")))
        pred_pairs = {pair_key(p): bool(p.get("fair")) for p in pred.get("pairs", [])}
        for truth in case["labels"]["pairs"]:
            key = pair_key(truth)
            if key not in pred_pairs:
                missing_pairs += 1
                got = False
            else:
                got = pred_pairs[key]
            want = bool(truth["fair"])
            counts = case_counts[case["id"]]
            if got and want:
                tp += 1
                counts["tp"] += 1
            elif got and not want:
                fp += 1
                counts["fp"] += 1
            elif want and not got:
                fn += 1
                counts["fn"] += 1
            else:
                tn += 1
                counts["tn"] += 1
            if include_examples and len(pair_rows) < 2000:
                pair_rows.append({"case": case["id"], "kind": truth["kind"], "key": key, "truth": want, "pred": got})
    pair = prf1(tp, fp, fn)
    pair["specificity_unsupported_suppression"] = tn / (tn + fp) if tn + fp else 0.0
    pair["accuracy"] = (tp + tn) / max(1, tp + tn + fp + fn)
    pair["tn"] = tn
    pair["missing_truth_pairs"] = missing_pairs
    pair_by_case = {}
    for case_id, counts in sorted(case_counts.items()):
        case_pair = prf1(counts["tp"], counts["fp"], counts["fn"])
        case_pair["tn"] = counts["tn"]
        pair_by_case[case_id] = case_pair
    out = {
        "pair_fair": pair,
        "pair_fair_by_case": pair_by_case,
        "columns": {},
        "rows": {
            "accuracy": accuracy(row_true, row_pred),
            "macro_f1": macro_f1(row_true, row_pred),
            "count": len(row_true),
        },
    }
    if include_examples:
        out["examples"] = pair_rows
    for field in ("measure", "unit_family", "time_granularity"):
        out["columns"][field] = {
            "accuracy": accuracy(col_true[field], col_pred[field]),
            "macro_f1": macro_f1(col_true[field], col_pred[field]),
            "count": len(col_true[field]),
        }
    return out


def evaluate_model(model_path: str | Path, holdout_path: str | Path = HOLDOUT, include_examples: bool = False) -> Dict[str, Any]:
    cases = json.loads(Path(holdout_path).read_text())["cases"]
    model = TinyTableModel.load(model_path)
    predictions = [canonicalize_table(case, model) for case in cases]
    return score_predictions(cases, predictions, include_examples=include_examples)


def evaluate_baselines(holdout_path: str | Path = HOLDOUT, include_examples: bool = False) -> Dict[str, Any]:
    cases = json.loads(Path(holdout_path).read_text())["cases"]
    current = [shipped_guard_prediction(case) for case in cases]
    no_substrate = [empty_prediction(case, "No structured-table canonicalization existed before this change") for case in cases]
    compiler = [compiler_rule_prediction(case) for case in cases]
    return {
        "current_app": score_predictions(cases, current, include_examples=include_examples),
        "no_structured_table_substrate": score_predictions(cases, no_substrate, include_examples=include_examples),
        "compiler_rules_counterfactual": score_predictions(cases, compiler, include_examples=include_examples),
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="table_semantics/artifacts/table_semantics_model.json")
    ap.add_argument("--holdout", default=str(HOLDOUT))
    ap.add_argument("--external-predictions", default=None, help="optional JSON list of canonical predictions from an existing model")
    ap.add_argument("--out", default=None)
    ap.add_argument("--include-examples", action="store_true", help="include per-pair example rows in the JSON output")
    args = ap.parse_args(argv)
    cases = json.loads(Path(args.holdout).read_text())["cases"]
    result = {
        "tiny_model": evaluate_model(args.model, args.holdout, include_examples=args.include_examples),
        "baselines": evaluate_baselines(args.holdout, include_examples=args.include_examples),
    }
    if args.external_predictions:
        external = json.loads(Path(args.external_predictions).read_text())
        result["best_existing_model"] = score_predictions(cases, external, include_examples=args.include_examples)
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text)
    print(text[:12000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
