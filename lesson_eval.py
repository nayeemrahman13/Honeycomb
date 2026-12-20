"""Offline evaluation harness for Honeycomb Lens generative diagrams (v2).

Two modes, both fully offline (no model, network, capture or API key):

* ``--transfer``  (Phase 3) — for each flagship demonstration, load its
  transfer case (a NEW example: different numbers, passage or configuration),
  validate it against the same contract, and drive its interaction the way a
  learner would: propose a candidate answer and let the engine's checked
  arithmetic confirm or refute it. This proves the *mechanism of transfer*:
  the same engine, applied to unseen inputs, computes verifiable outcomes.
  Live learner studies (recruited readers, transfer questions answered in
  their own words) are a separate, human protocol — see
  docs/LENS_GENERATIVE_DIAGRAMS.md, Phase 3.

* ``--scalability`` (Phase 4) — run all 100 selections in
  fixtures/canvas/lesson/eval/manifest.json through the offline engine
  (lesson_planner.local_lesson), validate every generated lesson, and report
  contract-validity, preview usefulness, interaction coverage and compute
  latency per discipline. The 3 held-out selections per discipline are
  counted but NOT evaluated (they wait for the final live evaluation).
  Live accuracy/quality/cost numbers are reported as null until a live run.

Usage:
    python3 lesson_eval.py --transfer --offline
    python3 lesson_eval.py --scalability --offline
    python3 lesson_eval.py --offline            # both, writes lesson_eval_report.json
"""

import argparse
import json
import time
import unittest
from pathlib import Path

import lesson_contract
import lesson_planner

ROOT = Path(__file__).resolve().parent
TRANSFER_DIR = ROOT / "fixtures" / "canvas" / "lesson" / "transfer"
FLAGSHIP_DIR = ROOT / "fixtures" / "canvas" / "lesson" / "flagship"
MANIFEST = ROOT / "fixtures" / "canvas" / "lesson" / "eval" / "manifest.json"
REPORT_PATH = ROOT / "lesson_eval_report.json"


def _find_interaction(lesson, param=None):
    """The interaction owning `param`, or the lesson's first interaction."""
    matches = []
    for beat in lesson.get("beats") or []:
        if beat.get("interaction"):
            matches.append(beat["interaction"])
    if param is not None:
        for inter in matches:
            if inter.get("param") == param:
                return inter
    return matches[0] if matches else None


def _eval_check(expr, params):
    res = lesson_contract.compile_expr(expr, set(params))
    if not res["ok"]:
        return None
    return lesson_contract.eval_expr_safe(res["ast"], params)


def evaluate_transfer():
    """Phase 3: same engine, new examples, learner-verifiable predictions."""
    cases = []
    for path in sorted(TRANSFER_DIR.glob("*.json")):
        doc = json.loads(path.read_text())
        flagship = json.loads((FLAGSHIP_DIR / doc["flagship"]).read_text())
        lesson = doc["input"]
        chk = lesson_contract.validate_lesson(lesson, source_ids=doc["source_ids"], verified_crop=True)
        case = {
            "case": path.name,
            "flagship": doc["flagship"],
            "transfer_question": doc.get("transfer_question", ""),
            "lesson_valid": bool(chk["ok"]),
            "checks": [],
        }
        if chk["ok"]:
            expected = doc.get("expected", {})
            param = expected.get("param")
            inter = _find_interaction(lesson, param)
            case["interaction_kind"] = inter["kind"] if inter else None
            if inter and inter["kind"] in ("drag", "value") and param:
                # The learner proposes the transfer answer; the engine confirms.
                for probe_key, want, label in (
                    ("probe", expected.get("check_value"), "correct candidate"),
                    ("counter_probe", expected.get("counter_value"), "wrong candidate"),
                ):
                    if probe_key not in expected:
                        continue
                    params = {param: expected[probe_key]}
                    got = _eval_check(expected["check_expr"], params)
                    case["checks"].append({
                        "label": label,
                        "param_value": expected[probe_key],
                        "expr": expected["check_expr"],
                        "got": got,
                        "expected": want,
                        "pass": got is not None and abs(float(got) - float(want)) < 1e-9,
                    })
                # For boolean checks, a deliberately wrong candidate must be
                # refuted by the same arithmetic (non-boolean readouts such as
                # "kv / 8" have no single wrong answer, so no auto check).
                check_is_boolean = expected.get("check_value") in (0, 1, 0.0, 1.0, True, False)
                if "counter_probe" not in expected and check_is_boolean and inter.get("options"):
                    wrong = [o["value"] for o in inter["options"] if o["value"] != expected.get("probe")]
                    if wrong:
                        got = _eval_check(expected["check_expr"], {param: wrong[0]})
                        refute = 0 if expected.get("check_value") else 1
                        case["checks"].append({
                            "label": "wrong candidate (%s)" % wrong[0],
                            "param_value": wrong[0],
                            "expr": expected["check_expr"],
                            "got": got,
                            "expected": refute,
                            "pass": got is not None and abs(float(got) - refute) < 1e-9,
                        })
            elif inter and inter["kind"] == "step" and "step_index" in expected:
                # Literature transfer: the divergence lands on a different line.
                steps = inter["steps"]
                idx = expected["step_index"]
                target = expected.get("highlight_target")
                highlights = set(steps[idx].get("highlight") or [])
                case["checks"].append({
                    "label": "divergence step highlights the expected line",
                    "step_index": idx,
                    "target": target,
                    "highlights": sorted(highlights),
                    "pass": target in highlights,
                })
        case["pass"] = case["lesson_valid"] and all(c["pass"] for c in case["checks"]) and bool(case["checks"])
        cases.append(case)
    passed = sum(1 for c in cases if c["pass"])
    return {
        "mode": "transfer",
        "cases": cases,
        "summary": {
            "cases": len(cases),
            "passed": passed,
            "failed": len(cases) - passed,
            "note": ("Offline proof of the transfer MECHANISM: the same engine "
                     "computes verifiable outcomes on new examples. Learner "
                     "studies with human participants are run separately."),
        },
    }


def evaluate_scalability():
    """Phase 4: 100 selections through the offline engine, per discipline."""
    manifest = json.loads(MANIFEST.read_text())
    selections = manifest["selections"]
    by_discipline = {}
    for entry in selections:
        disc = entry["discipline"]
        by_discipline.setdefault(disc, []).append(entry)

    results = []
    for disc in sorted(by_discipline):
        rows = []
        for entry in by_discipline[disc]:
            row = {
                "id": entry["id"],
                "kind": entry["kind"],
                "held_out": bool(entry.get("held_out")),
            }
            if not row["held_out"]:
                t0 = time.perf_counter()
                try:
                    ctx = lesson_planner.build_lesson_context(
                        kind=entry["kind"] if entry["kind"] in lesson_contract.REQUEST_KINDS else "circle",
                        question=entry.get("question") or "",
                        blocks=entry["blocks"],
                        selection={
                            "crop": {"x": 0.2, "y": 0.25, "w": 0.55, "h": 0.18},
                            "ocr_blocks": entry["blocks"],
                            "verified": True,
                            "prompt": "",
                        } if entry["kind"] == "circle" else None,
                    )
                    lesson = lesson_planner.local_lesson(ctx)
                    row["plan_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)
                    chk = lesson_contract.validate_lesson(
                        lesson,
                        source_ids=[b["id"] for b in entry["blocks"]],
                        verified_crop=entry["kind"] == "circle",
                    )
                    row["lesson_valid"] = bool(chk["ok"])
                    if chk["ok"]:
                        beats = chk["lesson"]["beats"]
                        row["beats"] = len(beats)
                        row["preview_useful"] = bool(beats[0].get("elements"))
                        row["has_interaction"] = any(b.get("interaction") for b in beats)
                        row["grounded"] = all(
                            b.get("basis") in ("source", "illustration") for b in beats
                        )
                    else:
                        row["errors"] = [
                            {"code": e["code"], "path": e["path"]} for e in chk["errors"][:4]
                        ]
                except Exception as exc:  # noqa: BLE001 - recorded, not raised
                    row["lesson_valid"] = False
                    row["error"] = "%s: %s" % (type(exc).__name__, exc)
            rows.append(row)
        evaluated = [r for r in rows if not r["held_out"]]
        valid = [r for r in evaluated if r.get("lesson_valid")]
        useful = [r for r in valid if r.get("preview_useful") and r.get("grounded")]
        results.append({
            "discipline": disc,
            "selections": len(rows),
            "evaluated": len(evaluated),
            "held_out": len(rows) - len(evaluated),
            "lesson_valid": len(valid),
            "useful_explanations": len(useful),
            "useful_rate": round(len(useful) / len(evaluated), 4) if evaluated else None,
            "with_interaction": sum(1 for r in valid if r.get("has_interaction")),
            "median_plan_ms": _median([r["plan_ms"] for r in evaluated if "plan_ms" in r]),
            "rows": rows,
        })

    total_evaluated = sum(r["evaluated"] for r in results)
    total_useful = sum(r["useful_explanations"] for r in results)
    total_valid = sum(r["lesson_valid"] for r in results)
    return {
        "mode": "scalability",
        "disciplines": results,
        "summary": {
            "selections": len(selections),
            "evaluated": total_evaluated,
            "held_out": len(selections) - total_evaluated,
            "lesson_valid": total_valid,
            "useful_explanations": total_useful,
            "useful_rate": round(total_useful / total_evaluated, 4) if total_evaluated else None,
            "target_useful_rate": 0.95,
            "live_metrics": {
                "accuracy": None,
                "latency_ms": None,
                "visual_quality": None,
                "cost_per_successful_explanation": None,
                "note": ("Deferred to a live, non-dev evaluation thread: live model "
                         "accuracy, time-to-first-beat paint, human visual review, "
                         "and provider-reported token costs."),
            },
        },
    }


def _median(values):
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return round((ordered[mid - 1] + ordered[mid]) / 2.0, 3)


class TransferTest(unittest.TestCase):
    """Offline gate for Phase 3 (run via python3 -m unittest lesson_eval)."""

    def test_all_transfer_cases_pass(self):
        report = evaluate_transfer()
        self.assertEqual(report["summary"]["failed"], 0, json.dumps(report["cases"], indent=1))
        self.assertGreaterEqual(report["summary"]["cases"], 5)

    def test_scalability_manifest_shape(self):
        manifest = json.loads(MANIFEST.read_text())
        selections = manifest["selections"]
        self.assertEqual(len(selections), 100)
        from collections import Counter
        counts = Counter(e["discipline"] for e in selections)
        self.assertEqual(len(counts), 10)
        self.assertTrue(all(c == 10 for c in counts.values()))
        held = Counter(e["discipline"] for e in selections if e.get("held_out"))
        self.assertTrue(all(c == 3 for c in held.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transfer", action="store_true")
    parser.add_argument("--scalability", action="store_true")
    parser.add_argument("--offline", action="store_true",
                        help="explicit (both modes are always offline)")
    args = parser.parse_args()

    run_transfer = args.transfer or not args.scalability
    run_scalability = args.scalability or not args.transfer
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "engine": "lesson_contract v%d + lesson_planner + lesson_runtime" % lesson_contract.VERSION,
    }
    if run_transfer:
        report["transfer"] = evaluate_transfer()
    if run_scalability:
        report["scalability"] = evaluate_scalability()

    REPORT_PATH.write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v["summary"] for k, v in report.items()
                      if isinstance(v, dict) and "summary" in v}, indent=1))
    print("report written to %s" % REPORT_PATH)
    if "transfer" in report and report["transfer"]["summary"]["failed"]:
        raise SystemExit(1)
    if "scalability" in report:
        rate = report["scalability"]["summary"]["useful_rate"]
        if rate is not None and rate < 0.95:
            raise SystemExit("useful rate %.3f below the 0.95 target" % rate)


if __name__ == "__main__":
    main()
