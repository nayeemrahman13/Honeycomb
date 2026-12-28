# Table semantics tiny model

This package canonicalizes structured tables before Honeycomb charts them. It
answers four narrow questions:

- what measure and unit a numeric column uses;
- what time window the column represents, when the table says one;
- whether a row is data, a subtotal, a total, an average, or a note;
- whether two numeric cells are a fair direct comparison for a bar or trend.

The production runtime is stdlib-only Python. The model artifact is plain JSON
(`artifacts/table_semantics_model.json`), not a pickle, and is about 48 KB.
Training uses scikit-learn but inference does not import numpy or sklearn.

## Input shape

The canonicalizer accepts a rectangular table with column headers and displayed
cell strings:

```json
{
  "title": "Sales by region",
  "columns": [
    {"header": "Region", "values": ["North", "South", "Total"]},
    {"header": "2024 sales (USD millions)", "values": ["10", "20", "30"]}
  ]
}
```

Rows can also be supplied as `rows`; the first mostly-text column is treated as
row labels. The output is the semantic JSON returned by
`table_semantics.canonicalize_table`, including per-column units/time windows,
row roles, pair decisions, comparable series, and warnings.

## Quick Explain circle bridge

The Canvas v2 circle endpoint accepts an optional rectangular table object in
the shared `{title, header, rows}` shape. `server.py` validates and sanitizes it
(2-24 columns, 1-200 rows, string cells), carries it in the lesson selection,
and the compact guard consumes it directly in addition to any markdown or
tab-delimited table recovered from text. This path does not require OCR text to
preserve pipe or tab delimiters.

## Data boundary

No user highlights, chats, OCR output, or browsing history are used. Training
is synthetic (`synth.py`). Evaluation uses two small manually audited public
table sets:

- `data/real_holdout.json`: development set used while iterating;
- `data/final_test.json`: final reserved test set, evaluated after model
  selection. A post-first-pass label audit corrected two nested part-whole
  subtotal truth labels; the pre-correction metrics are preserved in
  `artifacts/final_evaluation_initial_labels.json`.

The builders (`data/build_real_holdout.py` and `data/build_final_test.py`)
record source URLs and regenerate both JSON files.

## Reproduce training

Use Python 3.12. Training-only dependencies:

```sh
python3 -m venv .venv-table-semantics
.venv-table-semantics/bin/pip install -r table_semantics/requirements-train.txt
```

Train one model locally:

```sh
PYTHONPATH=. .venv-table-semantics/bin/python -m table_semantics.train \
  --tables 12000 --seed 137 --c 0.3 --pair-c 1.0 \
  --max-pairs-per-table 60 --max-iter 700 --min-precision 0.9 \
  --out table_semantics/artifacts/table_semantics_model.json
```

Run the distributed sweep used for model selection:

```sh
PYTHONPATH=. .venv-table-semantics/bin/python -m table_semantics.sweep \
  --shard 0 --shards 1 --parallel 3 --out sweep-shard-0.json
PYTHONPATH=. python3 -m table_semantics.merge_sweep sweep-shard-0.json
```

On boat.dev the sweep was split across nine labeled large CPU machines with
`--shards 9`; each machine installed the same pinned training requirements in
a fresh venv. Machines were deleted when their shards finished. No boat wallet
or paid overage was used.

## Evaluate

```sh
PYTHONPATH=. python3 -m table_semantics.evaluate \
  --model table_semantics/artifacts/table_semantics_model.json \
  --holdout table_semantics/data/final_test.json \
  --external-predictions table_semantics/artifacts/gemini_3_1_pro_final_predictions.json \
  --out table_semantics/artifacts/final_evaluation.json
```

The rendered headline report is `artifacts/table_semantics_report.md`.
`evaluate.py` reports these systems:

- `tiny_model`: the exported Honeycomb model;
- `current_app`: the pre-change deterministic chart guard approximated in pair
  space. It validated geometry and one narrow cadence regex, but had no table
  semantics, so it accepts nearly every candidate pair;
- `no_structured_table_substrate`: the separate extraction baseline showing
  that no structured-table canonicalization path existed before this change;
- `compiler_rules_counterfactual`: a generous approximation of strict deterministic
  unit, scale, basis, time, and total rules if a structured table somehow reached them;
- `best_existing_model`: Gemini 3.1 Pro Preview answering the same bounded
  canonicalization task. The hosted baseline is evaluation-only.

## Tests

```sh
python3 -m unittest test_table_semantics -v
```

The tests exercise display-number parsing, conservative date/unit extraction,
the JSON runtime, total-row suppression, mixed-time suppression, convertible
currency scales, and trend fairness.
