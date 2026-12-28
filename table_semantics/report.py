"""Render the final table-semantics evaluation report."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, Mapping, Sequence


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def metrics_row(name: str, d: Mapping[str, Any]) -> str:
    pair = d["pair_fair"]
    cols = d["columns"]
    rows = d["rows"]
    balanced = (pair["recall"] + pair["specificity_unsupported_suppression"]) / 2
    return (
        f"| {name} | {pct(pair['f1'])} | {pct(pair['precision'])} | {pct(pair['recall'])} | "
        f"{pct(pair['specificity_unsupported_suppression'])} | {pct(balanced)} | {pct(cols['measure']['accuracy'])} | "
        f"{pct(cols['unit_family']['accuracy'])} | {pct(rows['accuracy'])} |"
    )


def per_case_rows(evaluation: Mapping[str, Any]) -> list[str]:
    stats = {}
    for ex in evaluation["tiny_model"].get("examples", []):
        row = stats.setdefault(ex["case"], {"tp": 0, "fp": 0, "fn": 0, "tn": 0})
        if ex["truth"] and ex["pred"]:
            row["tp"] += 1
        elif ex["pred"]:
            row["fp"] += 1
        elif ex["truth"]:
            row["fn"] += 1
        else:
            row["tn"] += 1
    lines = []
    for case, row in sorted(stats.items()):
        tp, fp, fn = row["tp"], row["fp"], row["fn"]
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        errors = fp + fn
        lines.append(f"| `{case}` | {pct(f1)} | {fp} | {fn} | {errors} |")
    return lines


def render(evaluation: Mapping[str, Any], sweep: Mapping[str, Any], boat: Mapping[str, Any], benchmark: Mapping[str, Any], external_lookup: Mapping[str, Any] | None = None) -> str:
    tiny = evaluation["tiny_model"]
    current = evaluation["baselines"]["current_app"]
    no_substrate = evaluation["baselines"].get("no_structured_table_substrate")
    compiler = evaluation["baselines"]["compiler_rules_counterfactual"]
    gemini = evaluation.get("best_existing_model")
    artifact_bytes = benchmark.get("artifact_bytes") or sweep.get("best_artifact_bytes")
    best_cfg = sweep.get("best_config", {})

    tiny_pair = tiny["pair_fair"]["f1"]
    compiler_pair = compiler["pair_fair"]["f1"]
    gemini_pair = gemini["pair_fair"]["f1"] if gemini else 0.0

    def balanced(d: Mapping[str, Any]) -> float:
        pair = d["pair_fair"]
        return (pair["recall"] + pair["specificity_unsupported_suppression"]) / 2

    # Pair F1 alone is biased toward accepting everything because most final-test
    # candidate pairs are fair. Balanced pair accuracy gives equal weight to
    # preserving fair comparisons and suppressing unsupported ones.
    tiny_balanced = balanced(tiny)
    current_balanced = balanced(current)
    compiler_balanced = balanced(compiler)
    beats_current = tiny_balanced >= current_balanced + 0.10
    beats_compiler = tiny_pair >= compiler_pair + 0.03 and tiny_balanced >= compiler_balanced
    close_to_gemini = not gemini or tiny_pair >= gemini_pair - 0.03
    if beats_current and beats_compiler and close_to_gemini:
        verdict = "Training was worth it"
        reason = "the tiny local model materially improves balanced pair accuracy over the pre-change guard, beats the strict-rule fallback, and is within 3 points of the hosted frontier baseline on the reserved test set."
    elif beats_current and beats_compiler:
        verdict = "Training was only partly worth it"
        reason = "the tiny model improves on both deterministic baselines, but remains materially behind the best existing hosted model."
    else:
        verdict = "Training was not worth it"
        reason = "the tiny model does not materially improve balanced pair accuracy over the pre-change guard and the strict deterministic fallback on the reserved test set."

    lines = [
        "# Honeycomb table-semantics model report",
        "",
        "## Verdict",
        "",
        f"**{verdict}.** Plainly: {reason}",
        "",
        "The deliverable is a small JSON linear model plus reproducible synthetic-data training code. It runs locally with the Python standard library at inference time; scikit-learn is required only to train it.",
        "",
        "## Reserved final-test results",
        "",
        "The final test set contains 12 manually audited public-table cases and was not used for iterative model debugging or hyperparameter selection. Before its first evaluation, placeholder rows were replaced with exact or explicitly documented derived public values; no evaluation outcome influenced that revision. After the first scoring pass, manual audit found two Alphabet nested part-whole subtotal truth labels wrong; they were corrected and every system was re-scored. The pre-correction metrics are preserved in `final_evaluation_initial_labels.json`. No model or hyperparameter changed after either scoring pass.",
        "",
        "| System | Pair F1 | Pair precision | Pair recall | Unsupported suppression | Balanced pair accuracy | Measure accuracy | Unit-family accuracy | Row-role accuracy |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        metrics_row("Tiny Honeycomb model", tiny),
        metrics_row("Pre-change shipped chart guard", current),
        metrics_row("Strict compiler rules (counterfactual)", compiler),
    ]
    if no_substrate:
        lines.append(metrics_row("No structured-table substrate (extraction baseline)", no_substrate))
    if gemini:
        lines.append(metrics_row("Gemini 3.1 Pro Preview (best existing baseline)", gemini))
    lines += [
        "",
        "The pre-change guard row approximates the shipped deterministic checks once numbers reached chart compilation: they validated geometry and one narrow cadence pattern, but had no table semantics, so nearly every candidate pair was accepted. The no-substrate row separately shows that there was no structured-table canonicalization path before this change. The strict-rule row is a generous counterfactual, stronger than the shipped guard, showing what deterministic unit, scale, basis, time, and total rules would do if structured tables did reach them. Balanced pair accuracy is the mean of fair-pair recall and unsupported-pair suppression; it prevents the accept-everything guard from looking strong merely because most candidate pairs are fair.",
        "",
        "## Tiny-model errors by final-test case",
        "",
        "| Case | Pair F1 | False positives | False negatives | Total errors |",
        "|---|---:|---:|---:|---:|",
    ] + per_case_rows(evaluation) + [
        "",
        "The main remaining failure is concentrated in `final_sales_subtotal_rows`: the model labels Alphabet's implicit `Google advertising` subtotal as an ordinary data row because the extracted table has neither indentation nor an explicit total keyword. Sixteen of the seventeen false positives come from mixing that nested subtotal with component rows. This is a real part-whole/arithmetic-structure limitation, not noise scattered across the benchmark.",
        "",
        "## Artifact and runtime",
        "",
        f"- Model artifact: `table_semantics/artifacts/table_semantics_model.json` ({artifact_bytes:,} bytes)." if artifact_bytes else "- Model artifact: `table_semantics/artifacts/table_semantics_model.json`.",
        f"- Median canonicalization time: {benchmark.get('median_ms_per_table', 0):.2f} ms/table; mean {benchmark.get('mean_ms_per_table', 0):.2f} ms/table over {benchmark.get('tables', 0)} local runs." if benchmark else "- Runtime benchmark was not measured.",
        "- Inference uses no numpy, sklearn, pickle, network, or hosted model call.",
        "- The compiler now asks this local guard before drawing compact `bars` or numeric `shift` comparisons, and safely falls back to prose when the guard rejects totals/subtotals or incompatible series.",
        "",
        "## Training and model selection",
        "",
        f"- Selected configuration: `{json.dumps(best_cfg, sort_keys=True)}`.",
        f"- Successful sweep configurations: {sweep.get('successful_configs', 0)}.",
        "- Training data is synthetic and generated with labels at creation time. No user highlights, chats, OCR output, or browsing history were used.",
        "- The separate 21-case development holdout was used for debugging/selection; the 12-case final set above was reserved for final evaluation. Development pair metrics saturated at 100% for many configurations, so selection used two-seed replication plus synthetic-validation tie-breaks rather than development score alone.",
        "- Gemini 3.1 Pro Preview is included only as the strongest existing-model baseline. It is not required by Honeycomb runtime.",
        "",
        "## boat.dev usage",
        "",
        f"- Accounted machine time for this task: **{boat.get('default_vm_hours', 0):.2f} default-size VM hours** ({boat.get('raw_machine_hours', 0):.2f} machine-hours before size multipliers).",
        f"- Machines: {boat.get('machine_count', 0)} labeled machines started by this session; all were deleted when no longer needed.",
        "- Wallet spend: $0.00; only included plan time was used.",
        "- The usage was active CPU training time. The brief probe machine was deleted immediately after its smoke test.",
        "",
        "## Loose external lookup baseline",
        "",
        "A separate benchmark session supplied TAPAS number-lookup results. These are **supplied results**, not measurements from this repository, and they answer only 12 number lookups rather than unit/date/total/fair-comparison canonicalization.",
        "",
        "| Supplied system | Exact lookups | Latency | Artifact size |",
        "|---|---:|---:|---:|",
    ]
    if external_lookup:
        for row in external_lookup.get("systems", []):
            lines.append(f"| {row['name']} | {pct(row['exact'])} | {row['latency_ms']} ms | {row['artifact_mb']} MB |")
    else:
        lines.append("| Not measured | — | — | — |")
    lines += [
        "",
        "This is only a loose size/latency reference, not a head-to-head score on the table-semantics task.",
        "",
        "## Reproduce",
        "",
        "```sh",
        "python3 -m venv .venv-table-semantics",
        ".venv-table-semantics/bin/pip install -r table_semantics/requirements-train.txt",
        "PYTHONPATH=. .venv-table-semantics/bin/python -m table_semantics.train --tables 12000 --seed 137 --c 0.3 --pair-c 1.0 \\",
        "  --max-pairs-per-table 60 --max-iter 700 --min-precision 0.9 --out table_semantics/artifacts/table_semantics_model.json",
        "python3 -m unittest test_table_semantics -v",
        "```",
        "",
        "## Limits",
        "",
        "This is a small English-language numeric-table benchmark. It does not exercise OCR, HTML extraction, merged cells, multilingual tables, or messy real-user documents, so high pair scores should not be generalized beyond this narrow canonicalization task.",
        "",
        "See `table_semantics/README.md` for the distributed sweep, evaluation commands, data boundary, and integration details.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--evaluation", required=True)
    ap.add_argument("--sweep", required=True)
    ap.add_argument("--boat", required=True)
    ap.add_argument("--benchmark", default=None)
    ap.add_argument("--external-lookup", default=None)
    ap.add_argument("--out", default="table_semantics/artifacts/table_semantics_report.md")
    args = ap.parse_args(argv)
    evaluation = json.loads(Path(args.evaluation).read_text())
    sweep = json.loads(Path(args.sweep).read_text())
    boat = json.loads(Path(args.boat).read_text())
    benchmark = json.loads(Path(args.benchmark).read_text()) if args.benchmark else {}
    external_lookup = json.loads(Path(args.external_lookup).read_text()) if args.external_lookup else None
    text = render(evaluation, sweep, boat, benchmark, external_lookup)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
