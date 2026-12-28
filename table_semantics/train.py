"""Train the exportable tiny table-semantics model.

Usage:
    python3 -m table_semantics.train --tables 5000 --out table_semantics/artifacts/table_semantics_model.json

Training depends on scikit-learn.  The exported artifact is plain JSON and the
Honeycomb runtime does not depend on sklearn, numpy, or pickle.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

from .core import (
    MEASURE_LABELS,
    ROW_ROLE_LABELS,
    TinyTableModel,
    canonicalize_table,
    column_features,
    column_stats,
    normalize_table,
    pair_features,
    row_features,
)
from .synth import generate_dataset, iter_dataset


def _require_sklearn():
    try:
        from sklearn.linear_model import LogisticRegression
        from sklearn.metrics import accuracy_score, f1_score, precision_recall_fscore_support
        from sklearn.preprocessing import StandardScaler
    except ImportError as exc:
        raise SystemExit("scikit-learn is required for training: python3 -m pip install scikit-learn") from exc
    return LogisticRegression, StandardScaler, accuracy_score, f1_score, precision_recall_fscore_support


def feature_names(rows: Sequence[Mapping[str, float]]) -> List[str]:
    names = sorted({k for row in rows for k in row.keys() if k != "bias"})
    return ["bias"] + names


def dense(rows: Sequence[Mapping[str, float]], names: Sequence[str]):
    """Vectorize sparse feature dictionaries without a large nested Python list."""
    import numpy as np

    out = np.zeros((len(rows), len(names)), dtype=np.float64)
    index = {name: i for i, name in enumerate(names)}
    for r, row in enumerate(rows):
        for name, value in row.items():
            i = index.get(name)
            if i is not None:
                out[r, i] = float(value)
    return out


class FeatureVectorizer:
    """Incrementally vectorize fixed-schema sparse feature dicts."""

    def __init__(self):
        self.names: List[str] | None = None
        self.index: Dict[str, int] = {}
        self.rows = []

    def add(self, features: Mapping[str, float]) -> None:
        import numpy as np

        if self.names is None:
            self.names = feature_names([features])
            self.index = {name: i for i, name in enumerate(self.names)}
        unknown = set(features) - set(self.names)
        if unknown:
            raise ValueError("feature schema changed: %s" % sorted(unknown)[:5])
        row = np.zeros(len(self.names), dtype=np.float64)
        for name, value in features.items():
            row[self.index[name]] = float(value)
        self.rows.append(row)

    def matrix(self):
        import numpy as np

        if not self.rows:
            return np.zeros((0, len(self.names or [])), dtype=np.float64)
        return np.vstack(self.rows)


def collect_column_row_arrays(dataset: Iterable[Mapping[str, Any]]):
    col_vec, row_vec = FeatureVectorizer(), FeatureVectorizer()
    col_y, row_y = [], []
    for item in dataset:
        table = normalize_table(item)
        truth_cols = {x["index"]: x for x in item["labels"]["columns"]}
        truth_rows = {x["index"]: x for x in item["labels"]["rows"]}
        for c in range(table["n_cols"]):
            if c not in truth_cols:
                continue
            st = column_stats(table, c)
            col_vec.add(column_features(table, c, st))
            col_y.append(truth_cols[c]["measure"])
        for r in range(table["n_rows"]):
            if r not in truth_rows:
                continue
            row_vec.add(row_features(table, r))
            row_y.append(truth_rows[r]["role"])
    return col_vec.matrix(), col_y, row_vec.matrix(), row_y, col_vec.names, row_vec.names


def collect_pair_arrays(dataset: Iterable[Mapping[str, Any]], predictor: TinyTableModel, max_per_table: int | None = None):
    vec = FeatureVectorizer()
    pair_y = []
    for item in dataset:
        table = normalize_table(item)
        cols = predictor.column_predictions(table)
        rows = predictor.row_predictions(table)
        labels = item["labels"]["pairs"]
        if max_per_table and len(labels) > max_per_table:
            negatives = [p for p in labels if not p["fair"]]
            positives = [p for p in labels if p["fair"]]
            keep_pos = max(0, max_per_table - len(negatives))
            labels = negatives + positives[:keep_pos]
        for p in labels:
            try:
                fixed = p["column"] if p["kind"] == "column_rows" else p["row"]
                feats = pair_features(table, p["kind"], p["items"][0], p["items"][1], fixed, cols, rows)
            except (IndexError, KeyError):
                continue
            vec.add(feats)
            pair_y.append(bool(p["fair"]))
    return vec.matrix(), pair_y, vec.names


def fit_linear(train_x, train_y, *, c: float, max_iter: int, class_weight="balanced"):
    LogisticRegression, StandardScaler, *_ = _require_sklearn()
    scaler = StandardScaler()
    x = scaler.fit_transform(train_x)
    clf = LogisticRegression(C=c, max_iter=max_iter, class_weight=class_weight, solver="lbfgs")
    clf.fit(x, train_y)
    return scaler, clf


def binary_scores(model, x) -> List[float]:
    return list(model.decision_function(x))


def multiclass_spec(scaler, clf, names: Sequence[str], labels: Sequence[str]) -> Dict[str, Any]:
    return {
        "type": "multinomial_linear",
        "features": list(names),
        "means": [float(x) for x in scaler.mean_],
        "scales": [float(x) for x in scaler.scale_],
        "coefficients": [[float(v) for v in row] for row in clf.coef_],
        "intercepts": [float(x) for x in clf.intercept_],
        "labels": list(labels),
    }


def binary_spec(scaler, clf, names: Sequence[str], threshold: float) -> Dict[str, Any]:
    coef = clf.coef_[0] if len(clf.coef_.shape) == 2 else clf.coef_
    intercept = clf.intercept_[0] if hasattr(clf.intercept_, "__len__") else clf.intercept_
    return {
        "type": "binary_linear",
        "features": list(names),
        "means": [float(x) for x in scaler.mean_],
        "scales": [float(x) for x in scaler.scale_],
        "coefficients": [float(v) for v in coef],
        "intercept": float(intercept),
        "threshold": float(threshold),
    }


def collect_column_row_examples(dataset: Sequence[Mapping[str, Any]]):
    col_x, col_y, row_x, row_y = [], [], [], []
    for item in dataset:
        table = normalize_table(item)
        truth_cols = {x["index"]: x for x in item["labels"]["columns"]}
        truth_rows = {x["index"]: x for x in item["labels"]["rows"]}
        for c in range(table["n_cols"]):
            if c not in truth_cols:
                continue
            st = column_stats(table, c)
            col_x.append(column_features(table, c, st))
            col_y.append(truth_cols[c]["measure"])
        for r in range(table["n_rows"]):
            if r not in truth_rows:
                continue
            row_x.append(row_features(table, r))
            row_y.append(truth_rows[r]["role"])
    return col_x, col_y, row_x, row_y


def make_predictor(col_spec, row_spec):
    artifact = {"format_version": 1, "tasks": {"column_measure": col_spec, "row_role": row_spec}}
    return TinyTableModel(artifact)


def collect_pair_examples(dataset: Sequence[Mapping[str, Any]], predictor: TinyTableModel, max_per_table: int | None = None):
    pair_x, pair_y, pair_meta = [], [], []
    for item in dataset:
        table = normalize_table(item)
        cols = predictor.column_predictions(table)
        rows = predictor.row_predictions(table)
        labels = item["labels"]["pairs"]
        if max_per_table and len(labels) > max_per_table:
            # Keep all negatives and enough positives to preserve hard cases deterministically.
            negatives = [p for p in labels if not p["fair"]]
            positives = [p for p in labels if p["fair"]]
            keep_pos = max(0, max_per_table - len(negatives))
            labels = negatives + positives[:keep_pos]
        for p in labels:
            try:
                if p["kind"] == "column_rows":
                    feats = pair_features(table, p["kind"], p["items"][0], p["items"][1], p["column"], cols, rows)
                else:
                    feats = pair_features(table, p["kind"], p["items"][0], p["items"][1], p["row"], cols, rows)
            except (IndexError, KeyError):
                continue
            pair_x.append(feats)
            pair_y.append(bool(p["fair"]))
            pair_meta.append({"table_id": item.get("id", ""), **p})
    return pair_x, pair_y, pair_meta


def classification_metrics(y_true, y_pred) -> Dict[str, float]:
    *_, accuracy_score, f1_score, _ = (None, None, None, None)
    from sklearn.metrics import accuracy_score, f1_score
    return {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "macro_f1": float(f1_score(y_true, y_pred, average="macro", zero_division=0)),
    }


def prf(y_true, y_pred) -> Dict[str, float]:
    from sklearn.metrics import precision_recall_fscore_support
    p, r, f, _ = precision_recall_fscore_support(y_true, y_pred, average="binary", zero_division=0)
    return {"precision": float(p), "recall": float(r), "f1": float(f)}


def choose_threshold(y_true: Sequence[bool], scores: Sequence[float], min_precision: float = 0.9) -> Tuple[float, Dict[str, float]]:
    import math

    import numpy as np

    probs = np.asarray([1.0 / (1.0 + math.exp(-s)) for s in scores], dtype=np.float64)
    candidates = sorted(set(round(float(p), 4) for p in probs)) + [0.5]
    truth = np.asarray(list(y_true), dtype=bool)

    def metrics_at(t: float) -> Dict[str, float]:
        got = probs >= t
        tp = int(np.count_nonzero(got & truth))
        fp = int(np.count_nonzero(got & ~truth))
        fn = int(np.count_nonzero(~got & truth))
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        return {"precision": precision, "recall": recall, "f1": f1}

    best = (0.5, {"precision": 0.0, "recall": 0.0, "f1": 0.0})
    best_f1 = -1.0
    max_f1_best = best
    for t in candidates:
        m = metrics_at(float(t))
        if m["precision"] >= min_precision and m["recall"] > best[1]["recall"]:
            best = (float(t), m)
        if m["f1"] > best_f1:
            best_f1 = m["f1"]
            max_f1_best = (float(t), m)
            if best[1]["recall"] == 0.0 and m["precision"] < min_precision:
                best = (float(t), m)
    # If the precision constraint cannot be met, use the max-F1 threshold.
    if best[1]["precision"] < min_precision:
        best = max_f1_best
    return best


def train(config: Mapping[str, Any]) -> Dict[str, Any]:
    started = time.time()
    train_count = int(config["tables"])
    valid_count = max(200, train_count // 5)
    train_seed = int(config["seed"])
    valid_seed = train_seed + 100000
    print(f"generated train={train_count} valid={valid_count}")

    col_x, col_y, row_x, row_y, col_names, row_names = collect_column_row_arrays(iter_dataset(train_count, train_seed))
    vcol_x, vcol_y, vrow_x, vrow_y, _, _ = collect_column_row_arrays(iter_dataset(valid_count, valid_seed))
    print(f"column examples={len(col_x)} row examples={len(row_x)}")

    c = float(config.get("c", 1.0))
    max_iter = int(config.get("max_iter", 700))
    col_scaler, col_clf = fit_linear(col_x, col_y, c=c, max_iter=max_iter)
    row_scaler, row_clf = fit_linear(row_x, row_y, c=c, max_iter=max_iter)
    col_spec = multiclass_spec(col_scaler, col_clf, col_names, list(col_clf.classes_))
    row_spec = multiclass_spec(row_scaler, row_clf, row_names, list(row_clf.classes_))

    col_pred = col_clf.predict(col_scaler.transform(vcol_x))
    row_pred = row_clf.predict(row_scaler.transform(vrow_x))
    metrics = {
        "column_measure_validation": classification_metrics(vcol_y, col_pred),
        "row_role_validation": classification_metrics(vrow_y, row_pred),
    }
    print("column", metrics["column_measure_validation"], "row", metrics["row_role_validation"])

    predictor = make_predictor(col_spec, row_spec)
    pair_x, pair_y, pair_names = collect_pair_arrays(iter_dataset(train_count, train_seed), predictor, max_per_table=int(config.get("max_pairs_per_table", 120)))
    vpair_x, vpair_y, _ = collect_pair_arrays(iter_dataset(valid_count, valid_seed), predictor, max_per_table=None)
    print(f"pair examples={len(pair_x)} validation={len(vpair_x)} positive={sum(pair_y)/max(1,len(pair_y)):.3f}")
    pair_scaler, pair_clf = fit_linear(pair_x, pair_y, c=float(config.get("pair_c", c)), max_iter=max_iter)
    scores_val = binary_scores(pair_clf, pair_scaler.transform(vpair_x))
    threshold, pair_metrics = choose_threshold(vpair_y, scores_val, min_precision=float(config.get("min_precision", 0.9)))
    pair_spec = binary_spec(pair_scaler, pair_clf, pair_names, threshold)
    metrics["pair_fair_validation_at_threshold"] = pair_metrics
    metrics["pair_fair_threshold"] = threshold
    print("pair", pair_metrics, "threshold", threshold)

    artifact = {
        "format_version": 1,
        "created_by": "table_semantics.train",
        "training": {
            "synthetic_tables": train_count,
            "validation_tables": valid_count,
            "seed": int(config["seed"]),
            "c": c,
            "pair_c": float(config.get("pair_c", c)),
            "max_iter": max_iter,
            "max_pairs_per_table": int(config.get("max_pairs_per_table", 120)),
            "train_seconds": round(time.time() - started, 3),
        },
        "tasks": {"column_measure": col_spec, "row_role": row_spec, "pair_fair": pair_spec},
        "validation_metrics": metrics,
    }
    return artifact


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tables", type=int, default=4000)
    ap.add_argument("--seed", type=int, default=13)
    ap.add_argument("--c", type=float, default=1.0)
    ap.add_argument("--pair-c", type=float, default=None)
    ap.add_argument("--max-iter", type=int, default=700)
    ap.add_argument("--max-pairs-per-table", type=int, default=120)
    ap.add_argument("--min-precision", type=float, default=0.9)
    ap.add_argument("--out", default="table_semantics/artifacts/table_semantics_model.json")
    args = ap.parse_args(argv)
    cfg = vars(args)
    cfg["pair_c"] = args.pair_c if args.pair_c is not None else args.c
    artifact = train(cfg)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(artifact, indent=2, sort_keys=True))
    print(f"wrote {out} bytes={out.stat().st_size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
