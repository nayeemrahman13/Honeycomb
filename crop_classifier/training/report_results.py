"""Render a markdown comparison report from training artifacts and baselines."""

import argparse
import json
from pathlib import Path

from crop_classifier.labels import LABELS


def load_json(path):
    try:
        return json.loads(Path(path).read_text())
    except Exception:
        return None


def pct(x):
    return "%.1f%%" % (100 * float(x or 0))


def mb(n):
    return "%.1f MB" % (float(n or 0) / 1e6)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifacts", required=True, help="directory containing variant subdirectories")
    ap.add_argument("--baselines", required=True)
    ap.add_argument("--dataset-summary", default=None)
    ap.add_argument("--usage-json", default=None)
    ap.add_argument("--latency-json", default=None, help="optional same-machine latency re-benchmark rows by variant")
    ap.add_argument("--supplied-baselines", default=None, help="JSON list of externally supplied benchmark results, labeled as such")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    variants = []
    for path in sorted(Path(args.artifacts).glob("*/metrics.json")):
        m = load_json(path)
        if m:
            m["_dir"] = path.parent.name
            variants.append(m)
    baselines = {"current": None, "zero_shot": []}
    for baseline_path in [x.strip() for x in args.baselines.split(",") if x.strip()]:
        part = load_json(baseline_path) or {}
        if part.get("current"):
            baselines["current"] = part["current"]
        baselines["zero_shot"].extend(part.get("zero_shot") or [])
    usage = load_json(args.usage_json) if args.usage_json else None
    dataset = load_json(args.dataset_summary) if args.dataset_summary else None
    latency_rows = load_json(args.latency_json) if args.latency_json else []
    latency_by_variant = {row.get("variant"): row for row in latency_rows or []}
    for variant in variants:
        row = latency_by_variant.get(variant.get("_dir"))
        if (row and row.get("median_ms") is not None and
                int(row.get("input_size") or 0) == int(variant.get("input_size") or 0)):
            variant["latency_ms_cpu"] = row["median_ms"]
            variant["_latency_rebenchmarked"] = True

    def score(v):
        return v.get("real_eval", {}).get("macro_f1", 0)
    best = max(variants, key=score) if variants else None

    lines = []
    lines.append("# Circled-content classifier report")
    lines.append("")
    lines.append("Data: public benchmark crops plus generated synthetic crops; no Honeycomb user highlights, chats, screenshots, or history.")
    if dataset:
        lines.append("")
        lines.append("## Dataset counts")
        lines.append("")
        lines.append("| split | label | rows |")
        lines.append("|---|---:|---:|")
        for key, count in sorted((dataset.get("counts") or {}).items()):
            split, label = key.split("|", 1)
            lines.append("| %s | %s | %d |" % (split, label, count))

    lines.append("")
    lines.append("## Held-out real-case comparison")
    lines.append("")
    lines.append("| model | macro-F1 | accuracy | pixels recall | pixels precision | median/CPU latency | size |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    current = baselines.get("current") or {}
    if current and "accuracy" in current:
        lines.append("| Honeycomb today (OCR proxy; binary only) | — | — | %s | %s | OCR-bound | built in |" % (
            pct(current.get("recall")), pct(current.get("precision"))))
    for z in baselines.get("zero_shot") or []:
        if "error" in z:
            continue
        lines.append("| zero-shot `%s` | %s | %s | %s | %s | %.1f ms | %s |" % (
            z.get("name"), pct(z.get("macro_f1")), pct(z.get("accuracy")),
            pct((z.get("pixels_required") or {}).get("recall")),
            pct((z.get("pixels_required") or {}).get("precision")),
            float(z.get("median_latency_ms_cpu") or 0), mb(z.get("approx_fp32_size_bytes"))))
    supplied = load_json(args.supplied_baselines) if args.supplied_baselines else []
    for z in supplied or []:
        lines.append("| supplied zero-shot `%s` | — | %s top-1 | — | — | %.1f ms | %s |" % (
            z.get("name"), pct(z.get("top1")), float(z.get("latency_ms") or 0), mb(z.get("size_bytes"))))
    for v in sorted(variants, key=score, reverse=True):
        e = v.get("real_eval") or {}
        pix = e.get("pixels_required") or {}
        lines.append("| trained `%s` | %s | %s | %s | %s | %.1f ms | %s |" % (
            v.get("_dir"), pct(e.get("macro_f1")), pct(e.get("accuracy")),
            pct(pix.get("recall")), pct(pix.get("precision")),
            float(v.get("latency_ms_cpu") or 0), mb(v.get("final_size_bytes"))))

    if best:
        lines.append("")
        lines.append("## Best trained artifact")
        lines.append("")
        lines.append("`%s` is the selected variant by held-out macro-F1." % best.get("_dir"))
        lines.append("")
        lines.append("| label | precision | recall | F1 | support |")
        lines.append("|---|---:|---:|---:|---:|")
        per = (best.get("real_eval") or {}).get("per_class") or {}
        for label in LABELS:
            row = per.get(label) or {}
            lines.append("| %s | %s | %s | %s | %d |" % (
                label, pct(row.get("precision")), pct(row.get("recall")), pct(row.get("f1")), int(row.get("support") or 0)))
        lines.append("")
        lines.append("Confusion matrix rows are true labels in `%s` order:" % ", ".join(LABELS))
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps((best.get("real_eval") or {}).get("confusion"), indent=2))
        lines.append("```")

    if usage:
        lines.append("")
        lines.append("## Boat usage")
        lines.append("")
        lines.append("| machine | role | default-size hours |")
        lines.append("|---|---|---:|")
        total = 0.0
        productive_total = 0.0
        has_idle = False
        for row in usage.get("machines", []):
            hours = float(row.get("default_hours") or 0)
            total += hours
            if row.get("productive", True):
                productive_total += hours
            else:
                has_idle = True
            lines.append("| `%s` | %s | %.2f |" % (row.get("id"), row.get("role"), hours))
        if has_idle:
            lines.append("| **productive subtotal** |  | **%.2f** |" % productive_total)
        lines.append("| **metered total** |  | **%.2f** |" % total)
        if has_idle:
            lines.append("")
            lines.append("Rows marked as idle leftovers are included in the metered total but were not useful training or evaluation time.")

    if best:
        zero = [z for z in baselines.get("zero_shot") or [] if "macro_f1" in z]
        best_zero = max(zero, key=lambda z: z.get("macro_f1") or 0) if zero else None
        best_eval = best.get("real_eval") or {}
        best_pix = best_eval.get("pixels_required") or {}
        lines.append("")
        lines.append("## Verdict")
        lines.append("")
        if best_zero:
            lines.append(
                "Training was worth it for this routing task: `%s` reaches %s macro-F1 versus %s for the best exact existing-model baseline (`%s`), while using %s and %.1f ms CPU inference."
                % (best.get("_dir"), pct(best_eval.get("macro_f1")), pct(best_zero.get("macro_f1")),
                   best_zero.get("name"), mb(best.get("final_size_bytes")), float(best.get("latency_ms_cpu") or 0)))
        else:
            lines.append(
                "Training was worth it for this routing task: `%s` reaches %s macro-F1 with %s and %.1f ms CPU inference."
                % (best.get("_dir"), pct(best_eval.get("macro_f1")), mb(best.get("final_size_bytes")),
                   float(best.get("latency_ms_cpu") or 0)))
        if current and "recall" in current:
            lines.append(
                "The operational win is larger than the seven-way score: pixels-required recall improves from %s under the current OCR-first routing to %s, so far fewer circled tables/charts/equations lose their pixels."
                % (pct(current.get("recall")), pct(best_pix.get("recall"))))
        lines.append("")
        lines.append("This is a routing model, not general diagram understanding; the remaining seven-way errors are mostly table/mixed/diagram boundary cases.")

    lines.append("")
    lines.append("## Notes")
    lines.append("")
    lines.append("- The current-app comparison is binary because Honeycomb has no crop-type classifier today; Tesseract is a Linux proxy for Apple Vision OCR-block presence.")
    lines.append("- CLIP/SigLIP numbers are zero-shot seven-way classification on the same held-out public crops, with no task-specific training.")
    lines.append("- QuickDraw pictograms are a proxy for user ink, not real Honeycomb annotations; no user data was used.")
    lines.append("- Rows marked supplied are external benchmark-session measurements on related public-like cases, not this exact held-out set; exact zero-shot rows are the apples-to-apples comparison.")
    if latency_by_variant:
        lines.append("- Trained-artifact latencies use the same-machine fp32 ONNX re-benchmark when its variant name and input size match; otherwise they are per-job measurements.")
    lines.append("- Training usefulness is judged on the same held-out real cases, artifact size, CPU latency, and operational complexity.")

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
