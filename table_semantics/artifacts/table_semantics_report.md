# Honeycomb table-semantics model report

## Verdict

**Training was only partly worth it.** Plainly: the tiny model improves on both deterministic baselines, but remains materially behind the best existing hosted model.

The deliverable is a small JSON linear model plus reproducible synthetic-data training code. It runs locally with the Python standard library at inference time; scikit-learn is required only to train it.

## Reserved final-test results

The final test set contains 12 manually audited public-table cases and was not used for iterative model debugging or hyperparameter selection. Before its first evaluation, placeholder rows were replaced with exact or explicitly documented derived public values; no evaluation outcome influenced that revision. After the first scoring pass, manual audit found two Alphabet nested part-whole subtotal truth labels wrong; they were corrected and every system was re-scored. The pre-correction metrics are preserved in `final_evaluation_initial_labels.json`. No model or hyperparameter changed after either scoring pass.

| System | Pair F1 | Pair precision | Pair recall | Unsupported suppression | Balanced pair accuracy | Measure accuracy | Unit-family accuracy | Row-role accuracy |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Tiny Honeycomb model | 96.2% | 92.7% | 100.0% | 81.5% | 90.8% | 94.9% | 89.7% | 96.2% |
| Pre-change shipped chart guard | 82.4% | 70.1% | 100.0% | 0.0% | 50.0% | 0.0% | 89.7% | 92.3% |
| Strict compiler rules (counterfactual) | 92.7% | 91.8% | 93.5% | 80.4% | 87.0% | 56.4% | 89.7% | 96.2% |
| No structured-table substrate (extraction baseline) | 0.0% | 0.0% | 0.0% | 100.0% | 50.0% | 30.8% | 89.7% | 92.3% |
| Gemini 3.1 Pro Preview (best existing baseline) | 99.5% | 99.1% | 100.0% | 97.8% | 98.9% | 94.9% | 94.9% | 100.0% |

The pre-change guard row approximates the shipped deterministic checks once numbers reached chart compilation: they validated geometry and one narrow cadence pattern, but had no table semantics, so nearly every candidate pair was accepted. The no-substrate row separately shows that there was no structured-table canonicalization path before this change. The strict-rule row is a generous counterfactual, stronger than the shipped guard, showing what deterministic unit, scale, basis, time, and total rules would do if structured tables did reach them. Balanced pair accuracy is the mean of fair-pair recall and unsupported-pair suppression; it prevents the accept-everything guard from looking strong merely because most candidate pairs are fair.

## Tiny-model errors by final-test case

| Case | Pair F1 | False positives | False negatives | Total errors |
|---|---:|---:|---:|---:|
| `final_climate_temperature_rain` | 100.0% | 0 | 0 | 0 |
| `final_co2_total_percapita` | 100.0% | 0 | 0 | 0 |
| `final_commonwealth_medals` | 100.0% | 0 | 0 | 0 |
| `final_hospital_beds_rate` | 100.0% | 0 | 0 | 0 |
| `final_inflation_unemployment` | 96.0% | 1 | 0 | 1 |
| `final_museum_visitors_months` | 100.0% | 0 | 0 | 0 |
| `final_quarter_year_sales` | 100.0% | 0 | 0 | 0 |
| `final_referendum_vote_turnout` | 100.0% | 0 | 0 | 0 |
| `final_rent_index_bases` | 100.0% | 0 | 0 | 0 |
| `final_sales_subtotal_rows` | 86.7% | 16 | 0 | 16 |
| `final_world_bank_gdp_scales` | 100.0% | 0 | 0 | 0 |
| `final_world_bank_population` | 100.0% | 0 | 0 | 0 |

The main remaining failure is concentrated in `final_sales_subtotal_rows`: the model labels Alphabet's implicit `Google advertising` subtotal as an ordinary data row because the extracted table has neither indentation nor an explicit total keyword. Sixteen of the seventeen false positives come from mixing that nested subtotal with component rows. This is a real part-whole/arithmetic-structure limitation, not noise scattered across the benchmark.

## Artifact and runtime

- Model artifact: `table_semantics/artifacts/table_semantics_model.json` (48,818 bytes).
- Median canonicalization time: 2.18 ms/table; mean 2.83 ms/table over 60 local runs.
- Inference uses no numpy, sklearn, pickle, network, or hosted model call.
- The compiler now asks this local guard before drawing compact `bars` or numeric `shift` comparisons, and safely falls back to prose when the guard rejects totals/subtotals or incompatible series.

## Training and model selection

- Selected configuration: `{"c": 0.3, "max_iter": 700, "max_pairs_per_table": 60, "min_precision": 0.9, "pair_c": 1.0, "seed": 137, "tables": 12000}`.
- Successful sweep configurations: 108.
- Training data is synthetic and generated with labels at creation time. No user highlights, chats, OCR output, or browsing history were used.
- The separate 21-case development holdout was used for debugging/selection; the 12-case final set above was reserved for final evaluation. Development pair metrics saturated at 100% for many configurations, so selection used two-seed replication plus synthetic-validation tie-breaks rather than development score alone.
- Gemini 3.1 Pro Preview is included only as the strongest existing-model baseline. It is not required by Honeycomb runtime.

## boat.dev usage

- Accounted machine time for this task: **14.81 default-size VM hours** (7.45 machine-hours before size multipliers).
- Machines: 10 labeled machines started by this session; all were deleted when no longer needed.
- Wallet spend: $0.00; only included plan time was used.
- The usage was active CPU training time. The brief probe machine was deleted immediately after its smoke test.

## Loose external lookup baseline

A separate benchmark session supplied TAPAS number-lookup results. These are **supplied results**, not measurements from this repository, and they answer only 12 number lookups rather than unit/date/total/fair-comparison canonicalization.

| Supplied system | Exact lookups | Latency | Artifact size |
|---|---:|---:|---:|
| TAPAS-small | 75.0% | 98 ms | 117 MB |
| TAPAS-base | 75.0% | 519 ms | 443 MB |

This is only a loose size/latency reference, not a head-to-head score on the table-semantics task.

## Reproduce

```sh
python3 -m venv .venv-table-semantics
.venv-table-semantics/bin/pip install -r table_semantics/requirements-train.txt
PYTHONPATH=. .venv-table-semantics/bin/python -m table_semantics.train --tables 12000 --seed 137 --c 0.3 --pair-c 1.0 \
  --max-pairs-per-table 60 --max-iter 700 --min-precision 0.9 --out table_semantics/artifacts/table_semantics_model.json
python3 -m unittest test_table_semantics -v
```

## Limits

This is a small English-language numeric-table benchmark. It does not exercise OCR, HTML extraction, merged cells, multilingual tables, or messy real-user documents, so high pair scores should not be generalized beyond this narrow canonicalization task.

See `table_semantics/README.md` for the distributed sweep, evaluation commands, data boundary, and integration details.
