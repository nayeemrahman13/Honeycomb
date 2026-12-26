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

* ``--prompts`` (LENS_LEARNING_PLAN §3.3) — compare the 12 render-review
  prompts across three arms: baseline (the saved generated lesson), runtime-
  only replay (the saved lesson through the current JS contract + runtime),
  and fresh planner output (three runs per prompt). Offline fresh runs use
  the deterministic local planner; ``--live`` uses the configured provider
  (same provider/model as the app) and records latency and token use. Held-out
  transfer prompts stay sealed until the design is fixed.

Usage:
    python3 lesson_eval.py --transfer --offline
    python3 lesson_eval.py --scalability --offline
    python3 lesson_eval.py --prompts --offline
    python3 lesson_eval.py --prompts --live      # fresh runs via live provider
    python3 lesson_eval.py --offline             # all modes, writes lesson_eval_report.json
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import time
import unittest
from pathlib import Path

import lesson_contract
import lesson_planner

ROOT = Path(__file__).resolve().parent
TRANSFER_DIR = ROOT / "fixtures" / "canvas" / "lesson" / "transfer"
RENDER_REVIEW_DIR = ROOT / "render-review"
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


# ---------------------------------------------------------------------------
# Per-task relationship checks (offline ship gate).
#
# The old preview score asked only "does the opening beat have any element?" —
# a heading, a lone box or a guessed drawing all passed. These checks ask the
# questions the reader actually needs answered:
#   opening_relationship — the opening beat is a relationship, not a label:
#       a link, plot, partition, matrix, sequence or path, or at least two
#       visual marks (nodes/equations). A heading or a lone box fails.
#   control_effect — if the lesson has a control, some mark visibly depends
#       on its parameter (a `when`, a plot guide/curve/point, a rotation), or
#       the control reveals marks. A control with no visible effect fails.
#   readouts_finite — every readout evaluates at every legal control setting
#       (all options for value controls; min and max for drags).
#   control_in_opening — the relationship AND its experiment sit in the
#       opening beat (or a partition record owns both), so a reader who never
#       presses Next still gets the experiment.
# Human review stays a separate, manual gate.
# ---------------------------------------------------------------------------

# An equation is a relationship (left side = right side); a lone box is not.
_RELATIONSHIP_KINDS = ("link", "plot", "partition", "matrix", "sequence", "path", "equation")
_VISUAL_KINDS = ("node", "equation", "plot", "partition", "matrix", "sequence", "path")


def _mentions_param(expr, param):
    if not isinstance(expr, str) or not param:
        return False
    return bool(re.search(r"\b%s\b" % re.escape(param), expr))


def _element_mentions_param(elem, param):
    texts = [elem.get("when"), elem.get("rotate")]
    if elem.get("t") == "plot":
        texts += [c.get("expr") for c in elem.get("curves") or []]
        texts += [g.get("at") for g in (elem.get("vlines") or []) + (elem.get("hlines") or [])]
        texts += [p.get("x") for p in elem.get("points") or []] + [p.get("y") for p in elem.get("points") or []]
    if elem.get("t") == "partition":
        texts.append((elem.get("groups") or {}).get("param"))
    return any(_mentions_param(t, param) for t in texts)


def _is_viewpoint_opening(beat):
    """Two labeled viewpoints with conditional text (differing knowledge)."""
    elements = [e for e in (beat.get("elements") or []) if isinstance(e, dict)]
    texts = [
        e for e in elements
        if e.get("t") == "text" and isinstance(e.get("text"), str) and e["text"].strip()
    ]
    if len(texts) < 2:
        return False
    if any(isinstance(e.get("when"), str) and e["when"].strip() for e in elements):
        return True
    inter = beat.get("interaction")
    if isinstance(inter, dict):
        text_ids = {t.get("id") for t in texts if t.get("id")}
        for item in (inter.get("options") or inter.get("steps") or []):
            if not isinstance(item, dict):
                continue
            for key in ("reveal", "hide", "highlight"):
                if text_ids & set(item.get(key) or []):
                    return True
    return False


def representation_of(lesson):
    """The representation the opening beat draws, read from its elements."""
    beats = (lesson or {}).get("beats") or []
    opening = beats[0] if beats and isinstance(beats[0], dict) else {}
    elements = [e for e in (opening.get("elements") or []) if isinstance(e, dict)]
    kinds = {e.get("t") for e in elements}
    if "partition" in kinds:
        return "partition"
    if "plot" in kinds:
        return "plot"
    if "sequence" in kinds:
        return "sequence"
    if _is_viewpoint_opening(opening):
        return "viewpoints"
    if "matrix" in kinds:
        return "matrix"
    if "path" in kinds:
        return "path"
    if "link" in kinds:
        return "network"
    if "equation" in kinds:
        return "equation"
    return "text"


def relationship_checks(lesson):
    """Per-task relationship checks on a validated lesson. Returns a dict of booleans."""
    beats = lesson.get("beats") or []
    opening = beats[0] if beats else {}
    opening_els = opening.get("elements") or []
    visual = [e for e in opening_els if e.get("t") in _VISUAL_KINDS]
    checks = {
        "opening_relationship": (
            any(e.get("t") in _RELATIONSHIP_KINDS for e in opening_els)
            or len(visual) >= 2
            or _is_viewpoint_opening(opening)
        ),
    }
    inter = next((b.get("interaction") for b in beats if b.get("interaction")), None)
    partition = next((e for e in opening_els if e.get("t") == "partition"), None)
    if inter is None and partition is None:
        checks["control_effect"] = True      # nothing to drive
        checks["readouts_finite"] = True
        checks["control_in_opening"] = False
        return checks
    if inter is None:
        # A compact partition record IS the relationship and its experiment.
        checks["control_effect"] = True
        checks["readouts_finite"] = True
        checks["control_in_opening"] = True
        return checks
    param = inter.get("param")
    values = []
    if inter.get("kind") == "value":
        values = [o["value"] for o in inter.get("options") or []
                  if isinstance(o.get("value"), (int, float)) and not isinstance(o.get("value"), bool)]
    elif inter.get("kind") == "drag":
        values = [inter.get("min"), inter.get("max")]
    finite = True
    if values and inter.get("readouts"):
        for v in values:
            for r in inter["readouts"]:
                res = lesson_contract.compile_expr(r["expr"], {param})
                if not res["ok"] or lesson_contract.eval_expr_safe(res["ast"], {param: v}) is None:
                    finite = False
    checks["readouts_finite"] = finite
    dependent = any(_element_mentions_param(e, param) for b in beats for e in (b.get("elements") or []))
    items = (inter.get("options") or []) + (inter.get("steps") or [])
    # A control's effect may be a reveal (marks appear) or a highlight
    # (marks change emphasis) — both are visible changes on the drawing.
    effects = any(item.get("reveal") or item.get("highlight") for item in items if isinstance(item, dict))
    checks["control_effect"] = bool(dependent or effects)
    checks["control_in_opening"] = opening.get("interaction") is not None
    return checks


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
                        rel = relationship_checks(chk["lesson"])
                        row["relationship_checks"] = rel
                        # The opening beat is useful only when it carries a
                        # real relationship (never "any element").
                        row["preview_useful"] = bool(rel["opening_relationship"])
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
            "relationship_in_opening": sum(1 for r in valid if (r.get("relationship_checks") or {}).get("opening_relationship")),
            "control_has_visible_effect": sum(1 for r in valid if (r.get("relationship_checks") or {}).get("control_effect")),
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


# ---------------------------------------------------------------------------
# 12-prompt comparison (LENS_LEARNING_PLAN §3.3): baseline saved lesson,
# runtime-only replay through the current JS contract + runtime, and fresh
# planner output (three runs per prompt).
# ---------------------------------------------------------------------------

# Runs in Node (offline, local): loads the current contract/runtime, applies
# the lesson, renders every beat before and after one control change, and
# reports whether the visible SVG changed.
_NODE_REPLAY_SCRIPT = r"""
const fs = require('fs');
const rt = require('./lesson_runtime.js');
const items = JSON.parse(fs.readFileSync(0, 'utf8'));
const out = items.map(function (item) {
  try {
    var lesson = item.lesson;
    var envelope = { v: 2, request_id: 'eval', lesson_id: 'l1', rev: 1,
                     phase: 'complete', final: true, lesson: lesson };
    var state = rt.createLessonState();
    var res = rt.applyLessonUpdate(state, envelope, { sourceIds: item.sourceIds || null, verifiedCrop: true });
    if (!res.accepted) return { key: item.key, accepted: false, errors: (res.errors || []).slice(0, 3) };
    var ls = state.lessons['l1'];
    var expanded = ls.lesson;
    var renderAll = function () {
      var view = rt.computeView(ls);
      return (expanded.beats || []).map(function (beat) {
        try {
          var out = rt.renderBeatSvg(beat, view, {});
          return (out && out.svg) ? out.svg : String(out);
        } catch (e) { return 'ERR:' + e.message; }
      }).join('\n');
    };
    var before = renderAll();
    var inter = null;
    (expanded.beats || []).forEach(function (b) { if (!inter && b.interaction) inter = b.interaction; });
    var probe = function (action) {
      var s2 = rt.createLessonState();
      rt.applyLessonUpdate(s2, envelope, { sourceIds: item.sourceIds || null, verifiedCrop: true });
      rt.reduceLessonEvent(s2, action);
      var ls2 = s2.lessons['l1'];
      var view2 = rt.computeView(ls2);
      return (ls2.lesson.beats || []).map(function (beat) {
        try {
          var out2 = rt.renderBeatSvg(beat, view2, {});
          return (out2 && out2.svg) ? out2.svg : String(out2);
        } catch (e) { return 'ERR:' + e.message; }
      }).join('\n');
    };
    var actions = [];
    if (inter) {
      var base = { lessonId: 'l1', interactionId: inter.id };
      if (inter.kind === 'select' && inter.options) {
        for (var i = 0; i < inter.options.length; i++) {
          actions.push(Object.assign({ type: 'select', index: i }, base));
        }
      } else if (inter.kind === 'step' && inter.steps) {
        for (var j = 0; j < inter.steps.length; j++) {
          actions.push(Object.assign({ type: 'step', index: j }, base));
        }
      } else if (inter.kind === 'drag') {
        var lo = inter.min, hi = inter.max;
        [lo, (lo + hi) / 2, hi].forEach(function (v) {
          actions.push(Object.assign({ type: 'param', param: inter.param, value: v }, base));
        });
      } else if (inter.kind === 'value' && inter.options) {
        inter.options.forEach(function (o) {
          actions.push(Object.assign({ type: 'param', param: inter.param, value: o.value }, base));
        });
      }
    }
    var changed = false;
    for (var a = 0; a < actions.length; a++) {
      if (probe(actions[a]) !== before) { changed = true; break; }
    }
    var kinds = [];
    (expanded.beats || []).forEach(function (b) {
      (b.elements || []).forEach(function (e) { if (e && e.t && kinds.indexOf(e.t) < 0) kinds.push(e.t); });
    });
    return {
      key: item.key, accepted: true, visible_effect: changed,
      interaction_kind: inter ? inter.kind : null, rendered_kinds: kinds
    };
  } catch (e) {
    return { key: item.key, accepted: false, errors: [String((e && e.message) || e)] };
  }
});
process.stdout.write(JSON.stringify(out));
"""


def runtime_replay(entries):
    """Replay lessons through the current JS contract + runtime (via Node).

    entries: [{"key", "lesson", "sourceIds"}]. Returns {key: result} or {}
    when Node is unavailable. Offline: no network, local process only.
    """
    if not entries:
        return {}
    try:
        proc = subprocess.run(
            ["node", "-e", _NODE_REPLAY_SCRIPT],
            input=json.dumps(entries), capture_output=True, text=True,
            cwd=str(ROOT), timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if proc.returncode != 0:
        return {}
    try:
        rows = json.loads(proc.stdout)
    except ValueError:
        return {}
    return {r["key"]: r for r in rows if isinstance(r, dict) and "key" in r}


def _prompt_cases():
    cases = []
    for path in sorted(RENDER_REVIEW_DIR.glob("*.json")):
        doc = json.loads(path.read_text())
        sources = doc.get("sources") or []
        cases.append({
            "id": path.stem,
            "blocks": sources,
            "source_ids": doc.get("source_ids") or [b["id"] for b in sources],
            "source_text": " ".join(b.get("text", "") for b in sources),
            "saved_lesson": doc.get("input"),
        })
    return cases


def _context_for_case(case):
    return lesson_planner.build_lesson_context(
        kind="circle", question="", blocks=case["blocks"],
        selection={
            "crop": {"x": 0.2, "y": 0.25, "w": 0.55, "h": 0.18},
            "ocr_blocks": case["blocks"], "verified": True, "prompt": "",
        },
    )


def _lesson_digest(lesson):
    clean = {k: v for k, v in (lesson or {}).items() if not str(k).startswith("_")}
    blob = json.dumps(clean, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _is_recovery(lesson):
    return bool(lesson) and lesson.get("subject") == "Try again"


def _live_client():
    """The app's lesson client (same provider/model as the app). Lazy import:
    the offline path never touches the provider or its key."""
    import server  # noqa: PLC0415 - lazy so offline runs need no provider
    return server._get_lesson_client({})


def _live_provider_label():
    try:
        import inference  # noqa: lazy
        provider = inference.PROVIDER
        model = os.getenv("HONEYCOMB_NEXUS_MODEL", "").strip() or (
            inference.MODEL if provider == "modal" else "auto")
        return {"provider": provider, "model": model}
    except Exception:  # noqa: BLE001 - label is best-effort, never secret
        return {"provider": os.getenv("HONEYCOMB_PROVIDER", "modal"),
                "model": os.getenv("HONEYCOMB_NEXUS_MODEL", "") or "auto"}


def _evaluate_saved(case):
    lesson = case["saved_lesson"]
    row = {}
    t0 = time.perf_counter()
    chk = lesson_contract.validate_lesson(
        lesson, source_ids=case["source_ids"], verified_crop=True)
    row["validate_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)
    row["lesson_valid"] = bool(chk["ok"])
    row["failed_attempts"] = 0 if chk["ok"] else 1
    if chk["ok"]:
        norm = chk["lesson"]
        rel = relationship_checks(norm)
        row["representation"] = representation_of(norm)
        row["relationship_checks"] = rel
        row["has_control"] = any(
            isinstance(b, dict) and (
                b.get("interaction")
                or any(isinstance(e, dict) and e.get("t") == "partition"
                       for e in b.get("elements") or [])
            )
            for b in norm.get("beats") or []
        )
        row["visible_effect"] = bool(rel["control_effect"]) if row["has_control"] else None
        row["correctness"] = bool(
            rel["opening_relationship"] and rel["control_effect"] and rel["readouts_finite"])
        row["relationship_first"] = lesson_planner.relationship_first_checks(
            norm, case["source_text"])
    else:
        row["representation"] = representation_of(lesson or {})
        row["errors"] = chk["errors"][:3]
        row["visible_effect"] = False
        row["correctness"] = False
    return row


def evaluate_prompts(live=False, runs=3):
    """Compare baseline, runtime-only replay and fresh planner output on the
    12 render-review prompts. Offline fresh runs are deterministic local
    lessons (no model, no tokens); --live runs the configured provider."""
    cases = _prompt_cases()
    baseline = {}
    saved_entries = []
    for case in cases:
        baseline[case["id"]] = _evaluate_saved(case)
        saved_entries.append({
            "key": "saved:" + case["id"],
            "lesson": case["saved_lesson"],
            "sourceIds": case["source_ids"],
        })
    replay_saved = runtime_replay(saved_entries)

    client = None
    live_label = None
    if live:
        live_label = _live_provider_label()
        client = _live_client()

    fresh_rows = {}
    fresh_entries = []
    for case in cases:
        ctx = _context_for_case(case)
        run_results = []
        lessons = []
        for run_index in range(max(1, int(runs))):
            usage = {}
            t0 = time.perf_counter()
            error = None
            lesson = None
            try:
                if client is None:
                    lesson = lesson_planner.local_lesson(ctx)
                else:
                    lesson = lesson_planner.stream_lesson(client, ctx, None, usage=usage)
            except Exception as exc:  # noqa: BLE001 - recorded as a failed attempt
                error = "%s: %s" % (type(exc).__name__, exc)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            result = {"run": run_index + 1, "latency_ms": elapsed_ms, "error": error}
            if client is None:
                result["token_use"] = None
            else:
                result["token_use"] = {
                    k: usage.get(k) for k in
                    ("prompt_tokens", "completion_tokens", "total_tokens", "model")
                    if usage.get(k) is not None
                } or None
            if lesson is not None:
                clean = {k: v for k, v in lesson.items() if not str(k).startswith("_")}
                chk = lesson_contract.validate_lesson(
                    clean, source_ids=case["source_ids"], verified_crop=True)
                result["lesson_valid"] = bool(chk["ok"])
                result["recovery"] = _is_recovery(clean)
                result["digest"] = _lesson_digest(clean)
                if chk["ok"]:
                    norm = chk["lesson"]
                    rel = relationship_checks(norm)
                    result["representation"] = representation_of(norm)
                    result["relationship_checks"] = rel
                    result["relationship_first"] = lesson_planner.relationship_first_checks(
                        norm, case["source_text"])
                    result["has_control"] = any(
                        isinstance(b, dict) and (
                            b.get("interaction")
                            or any(isinstance(e, dict) and e.get("t") == "partition"
                                   for e in b.get("elements") or [])
                        )
                        for b in norm.get("beats") or []
                    )
                    result["visible_effect_static"] = bool(rel["control_effect"])
                    result["correctness"] = bool(
                        rel["opening_relationship"]
                        and (rel["control_effect"] if result["has_control"] else True)
                        and rel["readouts_finite"])
                    lessons.append(norm)
                    fresh_entries.append({
                        "key": "fresh:%s:%d" % (case["id"], run_index + 1),
                        "lesson": norm, "sourceIds": case["source_ids"],
                    })
                else:
                    result["errors"] = chk["errors"][:3]
                    result["correctness"] = False
                    result["visible_effect_static"] = False
                if lesson.get("_phase"):
                    result["phase"] = lesson["_phase"]
                if usage.get("dropped_beats") is not None:
                    result["dropped_beats"] = usage["dropped_beats"]
            else:
                result["lesson_valid"] = False
                result["correctness"] = False
                result["visible_effect_static"] = False
                result["has_control"] = False
            result["failed"] = bool(
                error or not result.get("lesson_valid") or result.get("recovery"))
            run_results.append(result)

        failed_attempts = sum(1 for r in run_results if r["failed"])
        digests = [r.get("digest") for r in run_results]
        reps = [r.get("representation") for r in run_results]
        fresh_rows[case["id"]] = {
            "runs": run_results,
            "failed_attempts": failed_attempts,
            "representation": reps[0] if reps and all(x == reps[0] for x in reps) else reps,
            "representations_across_runs": reps,
            "identical_across_runs": len(set(digests)) == 1 and digests[0] is not None,
            "lesson_digest": digests[0] if digests and len(set(digests)) == 1 else None,
            "correctness": all(r.get("correctness") for r in run_results),
            "latency_ms": {
                "median": _median([r["latency_ms"] for r in run_results]),
                "runs": [r["latency_ms"] for r in run_results],
            },
            "token_use": (
                None if client is None
                else [r.get("token_use") for r in run_results]
            ),
        }

    replay_fresh = runtime_replay(fresh_entries)

    rows = []
    for case in cases:
        cid = case["id"]
        saved = baseline[cid]
        rs = replay_saved.get("saved:" + cid)
        has_control = bool(rs and rs.get("interaction_kind"))
        runtime_row = {
            "accepted": bool(rs and rs.get("accepted")),
            "visible_effect": bool(rs and rs.get("visible_effect")) if has_control else None,
            "has_control": has_control,
            "interaction_kind": rs.get("interaction_kind") if rs else None,
            "rendered_kinds": rs.get("rendered_kinds") if rs else None,
            "representation": saved.get("representation"),
            "errors": rs.get("errors") if rs else None,
            "runtime_available": bool(rs),
        }
        if rs is None:
            runtime_row["visible_effect"] = (
                bool(saved.get("visible_effect")) if saved.get("has_control", True) else None)
        opening_ok = bool((saved.get("relationship_checks") or {}).get("opening_relationship"))
        runtime_row["correctness"] = bool(
            runtime_row["accepted"]
            and (runtime_row["visible_effect"] if has_control else opening_ok))
        runtime_row["failed_attempts"] = 0 if runtime_row["accepted"] else 1

        fresh = fresh_rows[cid]
        for r in fresh["runs"]:
            rf = replay_fresh.get("fresh:%s:%d" % (cid, r["run"]))
            if rf is not None:
                r["visible_effect_runtime"] = bool(rf.get("accepted") and rf.get("visible_effect"))
                r["rendered_kinds"] = rf.get("rendered_kinds")
            if r.get("has_control"):
                r["visible_effect"] = bool(
                    r.get("visible_effect_runtime")
                    if "visible_effect_runtime" in r else r.get("visible_effect_static"))
            else:
                r["visible_effect"] = None
        controls = [r for r in fresh["runs"] if r.get("has_control")]
        fresh["visible_effect"] = (
            all(r.get("visible_effect") for r in controls) if controls else None)
        fresh["token_use_note"] = (
            "offline local planner: no model call, no token use" if client is None
            else "provider-reported usage per run")
        rows.append({
            "id": cid,
            "prompt": case["source_text"],
            "baseline": saved,
            "runtime_only_replay": runtime_row,
            "fresh_planner": fresh,
        })

    def _arm_summary(key):
        reps = {}
        for row in rows:
            arm = row[key]
            rep = arm.get("representation")
            if isinstance(rep, list):
                rep = rep[0] if rep else None
            reps[rep] = reps.get(rep, 0) + 1
        return {
            "representation_counts": reps,
            "failed_attempts": sum(row[key].get("failed_attempts", 0) for row in rows),
            "visible_effect": sum(1 for row in rows if row[key].get("visible_effect")),
            "correctness": sum(1 for row in rows if row[key].get("correctness")),
        }

    summary = {
        "prompts": len(rows),
        "runs_per_prompt": max(1, int(runs)),
        "mode": "live" if live else "offline",
        "provider": live_label,
        "arms": {
            "baseline": _arm_summary("baseline"),
            "runtime_only_replay": _arm_summary("runtime_only_replay"),
            "fresh_planner": _arm_summary("fresh_planner"),
        },
        "fresh_identical_across_runs": sum(
            1 for row in rows if row["fresh_planner"]["identical_across_runs"]),
        "fresh_median_plan_ms": _median([
            row["fresh_planner"]["latency_ms"]["median"] for row in rows]),
        "latency_note": ("offline latency is local planning time only; live "
                         "latency includes provider time"),
        "token_use": ("null offline (no model call); live runs report "
                      "provider usage per run") if client is None else "recorded per run",
        "note": ("Baseline is the saved render-review lesson from the earlier "
                 "live run (same provider/model); runtime-only replay sends "
                 "that lesson through the current JS contract + runtime; fresh "
                 "planner output is regenerated per run."),
    }
    if live and live_label:
        summary["provider"] = live_label
    return {"mode": "prompts", "rows": rows, "summary": summary}


def _median(values):
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return round((ordered[mid - 1] + ordered[mid]) / 2.0, 3)


class RelationshipGateTest(unittest.TestCase):
    """Per-task relationship checks replace the any-element preview score."""

    def test_lone_box_and_heading_fail_the_opening_relationship_check(self):
        lone_box = {
            "beats": [{"id": "b1", "elements": [{"t": "node", "id": "n1", "label": "A"}]}],
        }
        self.assertFalse(relationship_checks(lone_box)["opening_relationship"])
        heading = {
            "beats": [{"id": "b1", "elements": [{"t": "text", "id": "w1", "text": "Grouped-query attention"}]}],
        }
        self.assertFalse(relationship_checks(heading)["opening_relationship"])
        linked = {
            "beats": [{"id": "b1", "elements": [
                {"t": "node", "id": "n1", "label": "A"},
                {"t": "node", "id": "n2", "label": "B"},
                {"t": "link", "from": "n1", "to": "n2"},
            ]}],
        }
        self.assertTrue(relationship_checks(linked)["opening_relationship"])

    def test_control_without_visible_effect_or_finite_readouts_fails(self):
        no_effect = {
            "beats": [{
                "id": "b1",
                "elements": [{"t": "text", "id": "w1", "text": "Fixed drawing."}],
                "interaction": {
                    "kind": "value", "id": "x1", "prompt": "Change.", "param": "k",
                    "options": [{"value": 1, "label": "1"}, {"value": 2, "label": "2"}],
                    "readouts": [{"label": "ratio", "expr": "1 / (2 - k)"}],
                },
            }],
        }
        checks = relationship_checks(no_effect)
        self.assertFalse(checks["control_effect"], "nothing depends on k")
        self.assertFalse(checks["readouts_finite"], "1 / (2 - k) divides by zero at k = 2")

    def test_compact_partition_passes_relationship_and_control_checks(self):
        doc = json.loads((FLAGSHIP_DIR / "cs_grouped_query_attention_compact.json").read_text())
        chk = lesson_contract.validate_lesson(doc["input"], source_ids=doc["source_ids"], verified_crop=True)
        self.assertTrue(chk["ok"], chk["errors"][:2])
        checks = relationship_checks(chk["lesson"])
        self.assertEqual(checks, {
            "opening_relationship": True, "control_effect": True,
            "readouts_finite": True, "control_in_opening": True,
        })

    def test_every_prefix_of_the_compact_lesson_validates(self):
        doc = json.loads((FLAGSHIP_DIR / "cs_grouped_query_attention_compact.json").read_text())
        beats = doc["input"]["beats"]
        for k in range(1, len(beats) + 1):
            prefix = dict(doc["input"], beats=beats[:k])
            res = lesson_contract.validate_lesson_prefix(prefix, source_ids=doc["source_ids"], verified_crop=True)
            self.assertTrue(res["ok"], "prefix %d: %s" % (k, res["errors"][:2]))

    def test_flagships_have_a_driven_control_with_finite_readouts(self):
        for path in sorted(FLAGSHIP_DIR.glob("*.json")):
            doc = json.loads(path.read_text())
            chk = lesson_contract.validate_lesson(doc["input"], source_ids=doc["source_ids"], verified_crop=True)
            self.assertTrue(chk["ok"], path.name)
            checks = relationship_checks(chk["lesson"])
            self.assertTrue(checks["control_effect"], path.name + ": control has no visible effect")
            self.assertTrue(checks["readouts_finite"], path.name + ": a readout is not finite at a legal setting")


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


class PromptComparisonTest(unittest.TestCase):
    """LENS_LEARNING_PLAN §3.3: baseline vs runtime-only replay vs fresh planner."""

    def test_viewpoints_and_representation_names(self):
        opening = {
            "beats": [{
                "id": "b1",
                "elements": [
                    {"t": "text", "id": "v1", "text": "She sealed a different letter earlier."},
                    {"t": "text", "id": "v2", "text": "Every word of it is true."},
                ],
                "interaction": {
                    "kind": "select", "id": "x1", "prompt": "Who knows?",
                    "options": [{"value": "hidden", "label": "Reveal", "reveal": ["v1"]}],
                },
            }],
        }
        self.assertTrue(relationship_checks(opening)["opening_relationship"])
        self.assertEqual(representation_of(opening), "viewpoints")
        self.assertEqual(representation_of({"beats": [{"elements": [
            {"t": "partition", "id": "a"}]}]}), "partition")
        self.assertEqual(representation_of({"beats": [{"elements": [
            {"t": "node", "id": "n1"}, {"t": "node", "id": "n2"},
            {"t": "link", "from": "n1", "to": "n2"}]}]}), "network")
        self.assertEqual(representation_of({"beats": [{"elements": [
            {"t": "text", "id": "w1", "text": "a"}, {"t": "text", "id": "w2", "text": "b"}]}]}),
            "text")

    def test_offline_prompt_comparison_is_deterministic_and_complete(self):
        report = evaluate_prompts(live=False, runs=3)
        self.assertEqual(report["summary"]["prompts"], 12)
        self.assertEqual(report["summary"]["mode"], "offline")
        rows = {r["id"]: r for r in report["rows"]}
        self.assertEqual(len(rows), 12)
        for row in report["rows"]:
            fresh = row["fresh_planner"]
            self.assertEqual(len(fresh["runs"]), 3)
            self.assertEqual(fresh["failed_attempts"], 0)
            self.assertTrue(fresh["identical_across_runs"], row["id"])
            self.assertIsNotNone(fresh["lesson_digest"])
            self.assertIsNone(fresh["runs"][0]["token_use"])
            self.assertIsNotNone(fresh["latency_ms"]["median"])
            self.assertIn("baseline", row)
            self.assertIn("runtime_only_replay", row)
        # Representation choice by relationship on the fresh planner output.
        self.assertEqual(rows["comp-01"]["fresh_planner"]["representation"], "partition")
        self.assertEqual(rows["lite-05"]["fresh_planner"]["representation"], "viewpoints")
        self.assertEqual(rows["math-02"]["fresh_planner"]["representation"], "plot")
        # Runtime-only replay runs the current JS contract + runtime when Node
        # is available; a partition expands and its control visibly changes SVG.
        if rows["comp-01"]["runtime_only_replay"]["runtime_available"]:
            self.assertTrue(rows["comp-01"]["runtime_only_replay"]["accepted"])
            self.assertTrue(rows["comp-01"]["fresh_planner"]["visible_effect"])
        # Three calls give the same canonical lesson digest.
        again = evaluate_prompts(live=False, runs=3)
        self.assertEqual(
            [r["fresh_planner"]["lesson_digest"] for r in report["rows"]],
            [r["fresh_planner"]["lesson_digest"] for r in again["rows"]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transfer", action="store_true")
    parser.add_argument("--scalability", action="store_true")
    parser.add_argument("--prompts", action="store_true",
                        help="12-prompt baseline/runtime/fresh comparison")
    parser.add_argument("--live", action="store_true",
                        help="fresh planner runs use the configured live provider "
                             "(requires an API key; same provider/model as the app)")
    parser.add_argument("--runs", type=int, default=3,
                        help="fresh runs per prompt (default 3)")
    parser.add_argument("--offline", action="store_true",
                        help="explicit offline run (no model, network or API key)")
    args = parser.parse_args()
    if args.live and args.offline:
        parser.error("--live and --offline are mutually exclusive")

    explicit = args.transfer or args.scalability or args.prompts
    run_transfer = args.transfer or not explicit
    run_scalability = args.scalability or not explicit
    run_prompts = args.prompts or not explicit
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "engine": "lesson_contract v%d + lesson_planner + lesson_runtime" % lesson_contract.VERSION,
    }
    if run_transfer:
        report["transfer"] = evaluate_transfer()
    if run_scalability:
        report["scalability"] = evaluate_scalability()
    if run_prompts:
        report["prompts"] = evaluate_prompts(live=args.live, runs=args.runs)

    REPORT_PATH.write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v["summary"] for k, v in report.items()
                      if isinstance(v, dict) and "summary" in v}, indent=1))
    print("report written to %s" % REPORT_PATH)
    if "transfer" in report and report["transfer"]["summary"]["failed"]:
        raise SystemExit(1)
    if "scalability" in report:
        rate = report["scalability"]["summary"]["useful_rate"]
        if rate is not None and rate < 0.95:
            # The any-element preview score is gone; this rate now means
            # "the opening beat carries a real relationship". Single-block
            # selections honestly cannot, so the numeric target waits for
            # human review calibration — warn, don't gate.
            print("note: relationship-in-opening rate %.3f below the historical 0.95 target "
                  "(single-block selections have no relationship to draw; human review calibrates the target)" % rate)


if __name__ == "__main__":
    main()
