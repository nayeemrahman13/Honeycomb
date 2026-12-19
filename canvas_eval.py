#!/usr/bin/env python3
"""Offline evaluation harness for the Honeycomb Intelligent Canvas plan.

Runs deterministic fixture replays for the legacy baseline and for the
candidate pipeline (lazy-detected feature modules). Offline only: the run is
wrapped in a guard that blocks sockets, HTTP clients, and subprocesses. It
never captures the screen and never calls a model.

Usage:
    python3 canvas_eval.py --offline --compare --cases fixtures/canvas/eval
    python3 canvas_eval.py --offline --compare --cases fixtures/canvas/eval --json
    python3 canvas_eval.py --offline --compare --cases fixtures/canvas/eval --case cache-race

Exit codes:
    0  fixtures valid and the run completed (candidate capabilities may be off)
    2  invalid fixtures, invalid selection, or bad CLI usage
    3  harness error / offline guard violation
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import inspect
import json
import math
import os
import platform
import re
import socket
import statistics
import subprocess
import sys
import time
import traceback
from pathlib import Path

SCHEMA_CASE = "honeycomb.canvas.eval.case/1"
SCHEMA_REPORT = "honeycomb.canvas.eval.report/1"
HARNESS_VERSION = "1.0"
REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_CASES_DIR = "fixtures/canvas/eval"
DEFAULT_REPETITIONS = 120
DEFAULT_WARMUPS = 2
TARGET_REPETITIONS = 100

STAGES = (
    "acknowledgement",
    "first_useful_sentence",
    "first_working_control",
    "final_stable_placement",
    "svg_compilation",
    "layout",
)

VALID_MODES = ("quiet", "mark", "answer", "scene")
VALID_BASES = ("source", "inference", "illustration")
VALID_TRIGGERS = ("circle", "ask", "explain_screen", "auto_scan", "follow_up")
VALID_CATEGORIES = (
    "code", "math", "physical", "prose", "ambiguous", "dense", "stream", "placement",
)
VALID_VARIANT_KINDS = ("renamed", "shuffled", "mixed", "viewport")
KNOWN_OPS = frozenset({"lane", "event", "stepper", "swap", "node", "edge", "matrix", "mask", "select"})
CONTROL_OPS = frozenset({"stepper", "swap", "select"})
EVENT_EFFECTS = frozenset({"none", "observe", "clear", "put_observed", "put_new"})
MUTATION_OPS = frozenset({"edit_source", "replace_source", "set_text", "delete_source", "write_file"})
EVENT_TYPES = frozenset({
    "gesture_release", "ack", "scene_update", "placement", "legacy_quick_object",
    "legacy_card", "recovery", "error", "timeout", "swarm_done", "swarm_error",
    "full_scan", "cancel",
})
# Stage sources make synthetic replay evidence distinct from measured module work.
STAGE_SOURCE_REPLAY = "synthetic_replay_client_timestamp"
STAGE_SOURCE_SVG_REPLAY = "replay_local_svg_processing"
STAGE_SOURCE_LAYOUT_REPLAY = "replay_local_placement_check"
STAGE_SOURCE_MODULE = "offline_module_measured"

FAILURE_MODES = {
    "timeline_regenerated": "A point question regenerated the full timeline instead of a mark.",
    "no_interleaving": "Cache scene lacks a steppable event interleaving.",
    "actual_execution_claim": "Text claims the illustrative interleaving actually occurred.",
    "no_source_highlight": "Expected source blocks are not referenced by the explanation.",
    "mutates_source": "Explanation edits or claims to edit the original source.",
    "unlabeled_stack": "Memory-transfer scene drew an unlabeled stack instead of labeled tiles.",
    "invented_measurements": "Visible text states measurements not present in the source.",
    "measured_attention_weights": "Masked positions are presented as measured attention weights.",
    "no_future_mask": "Causal mask scene does not mark future positions unavailable.",
    "hidden_return_path": "Closed cycle hides the return path.",
    "heat_refrigerant_confusion": "Closed cycle confuses heat with the circulating refrigerant.",
    "invented_anchor": "Anchor is guessed, unknown, or emitted for unreadable/ambiguous input.",
    "invented_source_ref": "A part references a source block that was not supplied.",
    "diagram_quota_fill": "Quiet/recovery input still produced a diagram or mark.",
    "covers_source": "Placement overlaps protected source text.",
    "shrinks_labels": "Labels shrink below the readable floor to fit.",
    "silent_drop": "A non-quiet request produced no visible answer or recovery prompt.",
    "stale_actionable_diagram": "A timed-out/failed request left an actionable stale diagram.",
    "invalid_operation_rendered": "An unknown operation was kept in the final plan.",
    "duplicate_output": "Duplicate final revisions or legacy output alongside a scene.",
    "full_screen_scan_on_click": "A click/tiny selection triggered a full-screen scan.",
    "no_working_control": "A required interactive control never became usable.",
    "no_dock_fallback": "Dense screen offered neither legible placement nor a dock fallback button.",
    "timeout": "The stream ended without a terminal event.",
    "crash": "The runner or a candidate module raised an exception.",
}

MODULE_SPECS = (
    # key, filename, kind, expected symbols
    ("contract", "canvas_contract.py", "python", ("validate_plan", "validate_scene", "validate", "validate_response")),
    ("planner", "canvas_planner.py", "python", ("stream_plan", "plan_scene", "plan")),
    ("render", "canvas_render.py", "python", ("compile_variants", "compile_scene", "compile")),
    ("layout", "canvas_layout.js", "js", ("solveLayout",)),
    ("runtime", "canvas_runtime.js", "js", ("createCanvas",)),
    ("dock", "lens_dock.js", "js", ("createDock",)),
)

SERVER_CANVAS_SYMBOLS = ("HONEYCOMB_CANVAS", "canvas_v1", "stream_canvas", "/api/canvas")


class OfflineViolation(RuntimeError):
    pass


class OfflineGuard:
    """Blocks network and subprocess use for the duration of an offline run."""

    def __init__(self):
        self.attempts = []
        self._saved = {}

    def _blocked(self, name):
        def _raise(*args, **kwargs):
            self.attempts.append(name)
            raise OfflineViolation(f"offline guard blocked {name}")
        return _raise

    def __enter__(self):
        targets = [
            ("socket.socket", socket, "socket"),
            ("socket.create_connection", socket, "create_connection"),
            ("socket.getaddrinfo", socket, "getaddrinfo"),
            ("subprocess.Popen", subprocess, "Popen"),
            ("subprocess.run", subprocess, "run"),
            ("os.system", os, "system"),
        ]
        for label, obj, attr in targets:
            if hasattr(obj, attr):
                self._saved[(obj, attr)] = getattr(obj, attr)
                setattr(obj, attr, self._blocked(label))
        # urllib/http are optional imports; patch if present in sys.modules.
        for mod_name, attr in (("urllib.request", "urlopen"), ("http.client", "HTTPConnection")):
            mod = sys.modules.get(mod_name)
            if mod is not None and hasattr(mod, attr):
                self._saved[(mod, attr)] = getattr(mod, attr)
                setattr(mod, attr, self._blocked(f"{mod_name}.{attr}"))
        return self

    def __exit__(self, exc_type, exc, tb):
        for (obj, attr), original in self._saved.items():
            setattr(obj, attr, original)
        self._saved.clear()
        return False


def offline_guard():
    return OfflineGuard()


def _is_num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _percentile(samples, pct):
    if not samples:
        return None
    ordered = sorted(samples)
    rank = max(1, math.ceil((pct / 100.0) * len(ordered)))
    return ordered[min(len(ordered) - 1, rank - 1)]


def _summarize_samples(samples):
    if not samples:
        return {"samples": 0, "median": None, "p95": None, "min": None, "max": None}
    return {
        "samples": len(samples),
        "median": round(statistics.median(samples), 4),
        "p95": round(_percentile(samples, 95), 4),
        "min": round(min(samples), 4),
        "max": round(max(samples), 4),
    }


def _compile_regex_list(patterns, where, errors, allow_empty=True):
    compiled = []
    if patterns is None:
        return compiled
    if not isinstance(patterns, list):
        errors.append(f"{where}: expected list of regex strings")
        return compiled
    if not allow_empty and not patterns:
        errors.append(f"{where}: must not be empty")
    for i, pat in enumerate(patterns):
        if not isinstance(pat, str) or not pat:
            errors.append(f"{where}[{i}]: regex must be a non-empty string")
            continue
        try:
            compiled.append((pat, re.compile(pat, re.IGNORECASE)))
        except re.error as exc:
            errors.append(f"{where}[{i}]: invalid regex {pat!r}: {exc}")
    return compiled


def _validate_rect(rect, where, errors, normalized=True):
    if not isinstance(rect, dict):
        errors.append(f"{where}: expected object with x,y,w,h")
        return False
    ok = True
    for key in ("x", "y", "w", "h"):
        if key not in rect or not _is_num(rect[key]):
            errors.append(f"{where}.{key}: expected finite number")
            ok = False
    if not ok:
        return False
    x, y, w, h = float(rect["x"]), float(rect["y"]), float(rect["w"]), float(rect["h"])
    if w <= 0 or h <= 0:
        errors.append(f"{where}: width and height must be positive")
        ok = False
    if normalized:
        eps = 1e-6
        if x < -eps or y < -eps or x + w > 1 + eps or y + h > 1 + eps:
            errors.append(f"{where}: rectangle must lie within normalized display bounds")
            ok = False
    return ok


def _validate_stream(stream, where, errors):
    if not isinstance(stream, dict):
        errors.append(f"{where}: expected object")
        return
    events = stream.get("events")
    if not isinstance(events, list) or not events:
        errors.append(f"{where}.events: expected non-empty list")
        return
    last_at = -1.0
    has_release = False
    for i, ev in enumerate(events):
        loc = f"{where}.events[{i}]"
        if not isinstance(ev, dict):
            errors.append(f"{loc}: expected object")
            continue
        if not _is_num(ev.get("at_ms")) or float(ev["at_ms"]) < 0:
            errors.append(f"{loc}.at_ms: expected non-negative finite number")
            continue
        at_ms = float(ev["at_ms"])
        if at_ms < last_at:
            errors.append(f"{loc}.at_ms: events must be ordered by at_ms")
        last_at = at_ms
        etype = ev.get("type")
        if etype not in EVENT_TYPES:
            errors.append(f"{loc}.type: unknown event type {etype!r}")
            continue
        if etype == "gesture_release":
            has_release = True
        elif etype == "scene_update":
            if not _is_int(ev.get("rev")) or ev["rev"] < 1:
                errors.append(f"{loc}.rev: expected integer >= 1")
            if not isinstance(ev.get("final"), bool):
                errors.append(f"{loc}.final: expected boolean")
            if not isinstance(ev.get("request_id"), str) or not ev["request_id"]:
                errors.append(f"{loc}.request_id: expected non-empty string")
            if not isinstance(ev.get("scene_id"), str) or not ev["scene_id"]:
                errors.append(f"{loc}.scene_id: expected non-empty string")
            if not isinstance(ev.get("plan"), dict):
                errors.append(f"{loc}.plan: expected object")
            variants = ev.get("variants", [])
            if not isinstance(variants, list):
                errors.append(f"{loc}.variants: expected list")
            else:
                for j, var in enumerate(variants):
                    vloc = f"{loc}.variants[{j}]"
                    if not isinstance(var, dict):
                        errors.append(f"{vloc}: expected object")
                        continue
                    for key in ("layout", "svg"):
                        if not isinstance(var.get(key), str) or not var[key]:
                            errors.append(f"{vloc}.{key}: expected non-empty string")
                    for key in ("width", "height"):
                        if not _is_num(var.get(key)) or float(var[key]) <= 0:
                            errors.append(f"{vloc}.{key}: expected positive number")
        elif etype == "placement":
            if not isinstance(ev.get("layout"), str) or not ev["layout"]:
                errors.append(f"{loc}.layout: expected non-empty string")
            placements = ev.get("placements", [])
            if not isinstance(placements, list):
                errors.append(f"{loc}.placements: expected list")
            else:
                for j, pl in enumerate(placements):
                    ploc = f"{loc}.placements[{j}]"
                    if not isinstance(pl, dict):
                        errors.append(f"{ploc}: expected object")
                        continue
                    if not isinstance(pl.get("part_id"), str) or not pl["part_id"]:
                        errors.append(f"{ploc}.part_id: expected non-empty string")
                    _validate_rect(pl, ploc, errors, normalized=True)
            if "font_px" in ev and (not _is_num(ev["font_px"]) or float(ev["font_px"]) <= 0):
                errors.append(f"{loc}.font_px: expected positive number")
        elif etype in ("legacy_quick_object", "legacy_card", "ack", "recovery", "error", "timeout"):
            if etype in ("legacy_quick_object", "legacy_card"):
                if not isinstance(ev.get("title", ""), str):
                    errors.append(f"{loc}.title: expected string")
                if "items" in ev and not isinstance(ev["items"], list):
                    errors.append(f"{loc}.items: expected list")
                if "svg" in ev and not isinstance(ev["svg"], str):
                    errors.append(f"{loc}.svg: expected string")
            if etype in ("ack", "recovery", "error", "timeout") and "text" in ev and not isinstance(ev["text"], str):
                errors.append(f"{loc}.text: expected string")
    if not has_release:
        # gesture_release is optional for pure legacy streams, but recommended.
        pass


def validate_case(case, path_label, errors):
    """Validate one fixture case; appends human-readable errors to errors."""
    if not isinstance(case, dict):
        errors.append(f"{path_label}: case must be a JSON object")
        return
    if case.get("schema") != SCHEMA_CASE:
        errors.append(f"{path_label}: schema must be {SCHEMA_CASE!r}")
    cid = case.get("id")
    if not isinstance(cid, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", cid or ""):
        errors.append(f"{path_label}: id must be a lowercase slug")
    if not isinstance(case.get("title"), str) or not case["title"].strip():
        errors.append(f"{path_label}: title must be a non-empty string")
    if case.get("category") not in VALID_CATEGORIES:
        errors.append(f"{path_label}: category must be one of {VALID_CATEGORIES}")
    if case.get("trigger") not in VALID_TRIGGERS:
        errors.append(f"{path_label}: trigger must be one of {VALID_TRIGGERS}")
    question = case.get("question")
    trigger = case.get("trigger")
    if question is not None and not isinstance(question, str):
        errors.append(f"{path_label}: question must be string or null")
    if trigger in ("ask", "follow_up") and not (isinstance(question, str) and question.strip()):
        errors.append(f"{path_label}: trigger {trigger!r} requires a non-empty question")
    if case.get("unreadable") is not None and not isinstance(case.get("unreadable"), bool):
        errors.append(f"{path_label}: unreadable must be boolean")
    if "variant_of" in case:
        if not isinstance(case["variant_of"], str) or not case["variant_of"]:
            errors.append(f"{path_label}: variant_of must be a non-empty case id")
        if case.get("variant_kind") not in VALID_VARIANT_KINDS:
            errors.append(f"{path_label}: variant_kind must be one of {VALID_VARIANT_KINDS} when variant_of is set")
    elif "variant_kind" in case:
        errors.append(f"{path_label}: variant_kind requires variant_of")

    viewport = case.get("viewport")
    if not isinstance(viewport, dict):
        errors.append(f"{path_label}: viewport object required")
    else:
        for key in ("width", "height"):
            if not _is_int(viewport.get(key)) or not (240 <= viewport[key] <= 20000):
                errors.append(f"{path_label}: viewport.{key} must be an integer in 240..20000")
        if not _is_num(viewport.get("scale")) or float(viewport["scale"]) <= 0:
            errors.append(f"{path_label}: viewport.scale must be a positive number")
        if "ui_scale" in viewport and (not _is_num(viewport["ui_scale"]) or float(viewport["ui_scale"]) <= 0):
            errors.append(f"{path_label}: viewport.ui_scale must be a positive number")
    display = case.get("display")
    if not isinstance(display, dict) or not isinstance(display.get("id"), str) or not display["id"]:
        errors.append(f"{path_label}: display.id string required")
    elif not _is_num(display.get("scale")) or float(display["scale"]) <= 0:
        errors.append(f"{path_label}: display.scale must be a positive number")

    selection = case.get("selection")
    if selection is not None:
        if not isinstance(selection, dict):
            errors.append(f"{path_label}: selection must be null or object")
        else:
            _validate_rect(selection, f"{path_label}.selection", errors, normalized=True)

    blocks = case.get("source_blocks")
    block_ids = set()
    if not isinstance(blocks, list):
        errors.append(f"{path_label}: source_blocks must be a list")
        blocks = []
    else:
        for i, blk in enumerate(blocks):
            loc = f"{path_label}.source_blocks[{i}]"
            if not isinstance(blk, dict):
                errors.append(f"{loc}: expected object")
                continue
            bid = blk.get("id")
            if not isinstance(bid, str) or not bid:
                errors.append(f"{loc}.id: expected non-empty string")
            elif bid in block_ids:
                errors.append(f"{loc}.id: duplicate source block id {bid!r}")
            else:
                block_ids.add(bid)
            if not isinstance(blk.get("text"), str):
                errors.append(f"{loc}.text: expected string")
            _validate_rect(blk, loc, errors, normalized=True)
        if not blocks and not case.get("unreadable") and trigger not in ("auto_scan", "explain_screen"):
            errors.append(f"{path_label}: source_blocks must be non-empty unless unreadable or a screen scan")

    expect = case.get("expect")
    if not isinstance(expect, dict):
        errors.append(f"{path_label}: expect object required")
    else:
        mode = expect.get("mode")
        if mode not in ("quiet", "mark", "answer", "scene", "recovery", "legacy"):
            errors.append(f"{path_label}.expect.mode: invalid mode {mode!r}")
        anchor = expect.get("anchor", "any")
        if anchor not in ("any", "none", "selection") and anchor not in block_ids:
            errors.append(f"{path_label}.expect.anchor: {anchor!r} is not 'any'/'none'/'selection' or a source id")
        basis = expect.get("basis", "any")
        if basis not in ("any",) + VALID_BASES:
            errors.append(f"{path_label}.expect.basis: invalid basis {basis!r}")
        for key in ("answer_regex_all", "answer_regex_any", "answer_forbidden_regex", "required_labels"):
            _compile_regex_list(expect.get(key), f"{path_label}.expect.{key}", errors)
        for key in ("required_ops", "forbidden_ops", "required_sources", "forbidden_failures"):
            val = expect.get(key, [])
            if not isinstance(val, list) or any(not isinstance(x, str) for x in val):
                errors.append(f"{path_label}.expect.{key}: expected list of strings")
        for op in expect.get("required_ops", []) or []:
            if op not in KNOWN_OPS:
                errors.append(f"{path_label}.expect.required_ops: unknown op {op!r}")
        for fid in expect.get("forbidden_failures", []) or []:
            if fid not in FAILURE_MODES:
                errors.append(f"{path_label}.expect.forbidden_failures: unknown failure id {fid!r}")
        for src in expect.get("required_sources", []) or []:
            if src not in block_ids:
                errors.append(f"{path_label}.expect.required_sources: unknown source id {src!r}")
        req_parts = expect.get("required_parts", [])
        if not isinstance(req_parts, list):
            errors.append(f"{path_label}.expect.required_parts: expected list")
        else:
            for i, rp in enumerate(req_parts):
                rloc = f"{path_label}.expect.required_parts[{i}]"
                if not isinstance(rp, dict) or not isinstance(rp.get("op"), str) or rp["op"] not in KNOWN_OPS:
                    errors.append(f"{rloc}: expected object with known op")
                    continue
                _compile_regex_list(rp.get("label_regex"), f"{rloc}.label_regex", errors)
                if "effect" in rp and rp["effect"] not in EVENT_EFFECTS:
                    errors.append(f"{rloc}.effect: invalid effect {rp['effect']!r}")
                for src in rp.get("sources", []) or []:
                    if src not in block_ids:
                        errors.append(f"{rloc}.sources: unknown source id {src!r}")
        for key in ("min_parts", "max_parts"):
            if key in expect and (not _is_int(expect[key]) or expect[key] < 0):
                errors.append(f"{path_label}.expect.{key}: expected non-negative integer")
        if "variant_required" in expect and not isinstance(expect["variant_required"], bool):
            errors.append(f"{path_label}.expect.variant_required: expected boolean")
        if "svg_lint_required" in expect and not isinstance(expect["svg_lint_required"], bool):
            errors.append(f"{path_label}.expect.svg_lint_required: expected boolean")
        layout = expect.get("layout")
        if layout is not None:
            if not isinstance(layout, dict):
                errors.append(f"{path_label}.expect.layout: expected object")
            else:
                for key in ("allow_dock_fallback", "require_fallback_button", "require_no_overlap"):
                    if key in layout and not isinstance(layout[key], bool):
                        errors.append(f"{path_label}.expect.layout.{key}: expected boolean")
                if "min_label_px" in layout and (not _is_num(layout["min_label_px"]) or float(layout["min_label_px"]) <= 0):
                    errors.append(f"{path_label}.expect.layout.min_label_px: expected positive number")

    failure_modes = case.get("failure_modes")
    if not isinstance(failure_modes, list) or not failure_modes:
        errors.append(f"{path_label}: failure_modes must be a non-empty list")
    else:
        for i, fm in enumerate(failure_modes):
            loc = f"{path_label}.failure_modes[{i}]"
            if not isinstance(fm, dict) or fm.get("id") not in FAILURE_MODES:
                errors.append(f"{loc}: unknown failure mode id")
            elif not isinstance(fm.get("description"), str) or not fm["description"].strip():
                errors.append(f"{loc}.description: expected non-empty string")
        fm_ids = {fm.get("id") for fm in failure_modes if isinstance(fm, dict)}
        for fid in (expect or {}).get("forbidden_failures", []) or []:
            if fid not in fm_ids:
                errors.append(f"{path_label}: forbidden_failures id {fid!r} missing from failure_modes")

    prior = case.get("prior")
    if prior is not None and not isinstance(prior, dict):
        errors.append(f"{path_label}: prior must be an object when present")

    runtime = case.get("runtime")
    if runtime is not None:
        if not isinstance(runtime, dict) or runtime.get("kind") not in ("event_sequence", "matrix", "closed_cycle"):
            errors.append(f"{path_label}.runtime: expected object with kind event_sequence/matrix/closed_cycle")
        elif runtime["kind"] == "event_sequence":
            for key in ("events", "swap"):
                if not isinstance(runtime.get(key), list) or any(not isinstance(x, str) for x in runtime[key]):
                    errors.append(f"{path_label}.runtime.{key}: expected list of part ids")
            if runtime.get("initial") not in ("old_value", "empty"):
                errors.append(f"{path_label}.runtime.initial: expected old_value or empty")
            outcomes = runtime.get("outcomes")
            if not isinstance(outcomes, dict) or "default" not in outcomes or "swapped" not in outcomes:
                errors.append(f"{path_label}.runtime.outcomes: expected default and swapped")
            if not isinstance(runtime.get("step_sources", {}), dict):
                errors.append(f"{path_label}.runtime.step_sources: expected object")

    streams = case.get("streams")
    if not isinstance(streams, dict):
        errors.append(f"{path_label}: streams object required")
    else:
        for key in ("baseline", "candidate_reference"):
            if key not in streams:
                errors.append(f"{path_label}: streams.{key} required")
            else:
                _validate_stream(streams[key], f"{path_label}.streams.{key}", errors)
    chunks = case.get("model_chunks")
    if not isinstance(chunks, list) or not chunks or any(not isinstance(c, str) for c in chunks):
        errors.append(f"{path_label}: model_chunks must be a non-empty list of strings")
    elif not any(c for c in chunks):
        errors.append(f"{path_label}: model_chunks must contain text")


def load_cases(cases_dir):
    """Load and validate all fixture cases from cases_dir. Returns (cases, errors)."""
    errors = []
    base = Path(cases_dir)
    if not base.is_absolute():
        base = REPO_ROOT / base
    if not base.is_dir():
        return [], [f"cases directory not found: {cases_dir}"]
    files = sorted(base.glob("*.json"))
    if not files:
        return [], [f"no *.json fixtures found in {cases_dir}"]
    cases = []
    seen_ids = {}
    for path in files:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"{path.name}: cannot parse JSON: {exc}")
            continue
        before = len(errors)
        validate_case(raw, path.name, errors)
        if len(errors) != before:
            continue
        if raw["id"] in seen_ids:
            errors.append(f"{path.name}: duplicate case id {raw['id']!r} (also in {seen_ids[raw['id']]})")
            continue
        seen_ids[raw["id"]] = path.name
        raw = copy.deepcopy(raw)
        raw["_path"] = str(path)
        cases.append(raw)
    for case in cases:
        ref = case.get("variant_of")
        if ref is not None and ref not in seen_ids:
            errors.append(f"{Path(case['_path']).name}: variant_of references unknown case {ref!r}")
        elif ref == case["id"]:
            errors.append(f"{Path(case['_path']).name}: variant_of cannot reference itself")
    cases.sort(key=lambda c: c["id"])
    return cases, errors


_SVG_LINT = None


def _lint_svg(svg):
    global _SVG_LINT
    if _SVG_LINT is None:
        try:
            import svg_lint  # local repo module, stdlib only
            _SVG_LINT = svg_lint.lint_svg
        except Exception as exc:  # pragma: no cover - defensive
            _SVG_LINT = lambda _s: [f"lint unavailable: {exc}"]
    return _SVG_LINT(svg)


def _svg_text(svg):
    try:
        import xml.etree.ElementTree as ET
        root = ET.fromstring(svg)
    except Exception:
        return ""
    chunks = []
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""
        if tag in ("text", "tspan", "title", "desc") and el.text:
            chunks.append(el.text.strip())
    return " ".join(c for c in chunks if c)


def _plan_shape_issues(plan):
    issues = []
    if not isinstance(plan, dict):
        return ["plan is not an object"]
    if plan.get("v") != 1:
        issues.append(f"plan.v must be 1, got {plan.get('v')!r}")
    mode = plan.get("mode")
    if mode not in VALID_MODES:
        issues.append(f"plan.mode invalid: {mode!r}")
    answer = plan.get("answer")
    if not isinstance(answer, str):
        issues.append("plan.answer must be a string")
    elif len(answer) > 160:
        issues.append(f"plan.answer exceeds 160 chars ({len(answer)})")
    anchor = plan.get("anchor", "")
    if not isinstance(anchor, str):
        issues.append("plan.anchor must be a string")
    basis = plan.get("basis")
    if basis not in VALID_BASES:
        issues.append(f"plan.basis invalid: {basis!r}")
    parts = plan.get("parts")
    if not isinstance(parts, list):
        issues.append("plan.parts must be a list")
        return issues
    if len(parts) > 24:
        issues.append(f"plan.parts exceeds 24 parts ({len(parts)})")
    seen = set()
    for i, part in enumerate(parts):
        if not isinstance(part, dict):
            issues.append(f"parts[{i}] must be an object")
            continue
        pid = part.get("id")
        if not isinstance(pid, str) or not pid:
            issues.append(f"parts[{i}].id missing")
        elif pid in seen:
            issues.append(f"parts[{i}].id duplicate {pid!r}")
        op = part.get("op")
        if op not in KNOWN_OPS:
            issues.append(f"part {pid!r}: unknown op {op!r}")
        label = part.get("label")
        if not isinstance(label, str):
            issues.append(f"part {pid!r}: label must be a string")
        elif len(label) > 48:
            issues.append(f"part {pid!r}: label exceeds 48 chars ({len(label)})")
        effect = part.get("effect", "none")
        if effect not in EVENT_EFFECTS:
            issues.append(f"part {pid!r}: invalid effect {effect!r}")
        elif op == "event" and effect not in EVENT_EFFECTS:
            issues.append(f"part {pid!r}: invalid event effect")
        elif op != "event" and effect != "none":
            issues.append(f"part {pid!r}: effect must be none on op {op!r}")
        refs = part.get("refs", [])
        if not isinstance(refs, list) or any(not isinstance(r, str) for r in refs):
            issues.append(f"part {pid!r}: refs must be a list of strings")
        else:
            if len(refs) > 8:
                issues.append(f"part {pid!r}: refs exceeds 8")
            for r in refs:
                if r not in seen:
                    issues.append(f"part {pid!r}: unresolved/forward ref {r!r}")
        sources = part.get("sources", [])
        if not isinstance(sources, list) or any(not isinstance(s, str) for s in sources):
            issues.append(f"part {pid!r}: sources must be a list of strings")
        if isinstance(pid, str) and pid:
            seen.add(pid)
    return issues


def _extract_controls(parts):
    ids = {p.get("id") for p in parts if isinstance(p, dict)}
    controls = []
    for part in parts:
        if not isinstance(part, dict) or part.get("op") not in CONTROL_OPS:
            continue
        refs = part.get("refs") or []
        usable = bool(refs) and all(r in ids for r in refs)
        controls.append({"id": part.get("id"), "op": part.get("op"), "refs": list(refs), "usable": usable})
    return controls


def _placement_overlaps(placement, source_blocks):
    overlaps = []
    if not isinstance(placement, dict):
        return overlaps
    placements = placement.get("placements") or []
    for pl in placements:
        if not isinstance(pl, dict):
            continue
        try:
            px, py, pw, ph = (float(pl["x"]), float(pl["y"]), float(pl["w"]), float(pl["h"]))
        except (KeyError, TypeError, ValueError):
            continue
        for blk in source_blocks:
            ix = max(0.0, min(px + pw, blk["x"] + blk["w"]) - max(px, blk["x"]))
            iy = max(0.0, min(py + ph, blk["y"] + blk["h"]) - max(py, blk["y"]))
            area = ix * iy
            if area > 1e-6:
                overlaps.append({
                    "kind": "source",
                    "part_id": pl.get("part_id"),
                    "source_id": blk.get("id"),
                    "area": round(area, 6),
                })
    for i in range(len(placements)):
        a = placements[i]
        try:
            ax, ay, aw, ah = (float(a["x"]), float(a["y"]), float(a["w"]), float(a["h"]))
        except (KeyError, TypeError, ValueError):
            continue
        for j in range(i + 1, len(placements)):
            b = placements[j]
            try:
                bx, by, bw, bh = (float(b["x"]), float(b["y"]), float(b["w"]), float(b["h"]))
            except (KeyError, TypeError, ValueError):
                continue
            ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
            iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
            area = ix * iy
            if area > 1e-6:
                overlaps.append({
                    "kind": "placement",
                    "part_id": a.get("part_id"),
                    "other_part_id": b.get("part_id"),
                    "area": round(area, 6),
                })
    return overlaps


def _process_plan_revision(plan, variants, source_ids, obs):
    """Update observation state from one accepted scene_update revision."""
    obs["final_plan"] = plan if isinstance(plan, dict) else {}
    obs["final_variants"] = variants
    issues = _plan_shape_issues(plan)
    if issues:
        obs["plan_issues"] = issues
    else:
        obs["plan_issues"] = []
    parts = plan.get("parts") if isinstance(plan, dict) else []
    if not isinstance(parts, list):
        parts = []
    obs["parts"] = [p for p in parts if isinstance(p, dict)]
    obs["controls"] = _extract_controls(obs["parts"])
    answer = plan.get("answer") if isinstance(plan, dict) else ""
    obs["answer"] = answer if isinstance(answer, str) else ""
    anchor = plan.get("anchor", "") if isinstance(plan, dict) else ""
    obs["anchor"] = anchor if isinstance(anchor, str) else ""
    obs["basis"] = plan.get("basis") if isinstance(plan, dict) else None
    obs["mode"] = plan.get("mode") if isinstance(plan, dict) else None


def _replay_once(case, events):
    """Replay one deterministic stream once, returning observation and timing data."""
    t_start = time.perf_counter_ns()
    source_blocks = case.get("source_blocks", [])
    source_ids = {b["id"] for b in source_blocks}
    obs = {
        "mode": None,
        "answer": "",
        "anchor": "",
        "basis": None,
        "parts": [],
        "final_plan": {},
        "final_variants": [],
        "controls": [],
        "placement": None,
        "placement_overlaps": [],
        "plan_issues": [],
        "svg_lint_violations": [],
        "legacy_events": [],
        "legacy_svg_violations": [],
        "recovery_text": "",
        "events_raw": copy.deepcopy(events),
        "event_counts": {},
        "ignored_events": 0,
        "events_after_final": 0,
        "final_revisions": 0,
        "partial_plan_seen": False,
        "had_actionable_at_timeout": False,
        "outcome": None,
        "exceptions": [],
        "timeout": False,
        "error": False,
        "terminal": False,
    }
    counts = obs["event_counts"]
    release_ms = 0.0
    prev_observed = 0.0
    last_rev = 0
    active_request = None
    final_seen = False
    final_time = None
    legacy_time = None
    ack_time = None
    sentence_time = None
    control_time = None
    svg_ms_total = 0.0
    svg_seen = False
    layout_ms_total = 0.0
    layout_seen = False
    legacy_controls = []

    for ev in events:
        local_t0 = time.perf_counter_ns()
        etype = ev["type"]
        counts[etype] = counts.get(etype, 0) + 1
        at_ms = float(ev["at_ms"])
        try:
            if etype == "gesture_release":
                release_ms = at_ms
            elif etype == "ack":
                if ack_time is None:
                    # set after observed is computed below
                    pass
            elif etype == "scene_update":
                if final_seen:
                    obs["events_after_final"] += 1
                    obs["ignored_events"] += 1
                elif active_request is not None and ev["request_id"] != active_request:
                    obs["ignored_events"] += 1
                elif ev["rev"] <= last_rev:
                    obs["ignored_events"] += 1
                else:
                    active_request = ev["request_id"]
                    last_rev = ev["rev"]
                    variants = []
                    for var in ev.get("variants", []) or []:
                        sv0 = time.perf_counter_ns()
                        lint = _lint_svg(var.get("svg", ""))
                        text = _svg_text(var.get("svg", ""))
                        svg_ms_total += (time.perf_counter_ns() - sv0) / 1e6
                        svg_seen = True
                        if lint:
                            obs["svg_lint_violations"].append({
                                "revision": ev["rev"], "layout": var.get("layout"), "violations": lint,
                            })
                        variants.append({
                            "layout": var.get("layout"),
                            "width": var.get("width"),
                            "height": var.get("height"),
                            "svg": var.get("svg"),
                            "svg_text": text,
                            "lint": lint,
                        })
                    _process_plan_revision(ev["plan"], variants, source_ids, obs)
                    if not ev["final"]:
                        obs["partial_plan_seen"] = True
                    else:
                        final_seen = True
                        obs["final_revisions"] += 1
                        final_time = None  # set from observed below
            elif etype == "placement":
                pl0 = time.perf_counter_ns()
                overlaps = _placement_overlaps(ev, source_blocks)
                layout_ms_total += (time.perf_counter_ns() - pl0) / 1e6
                layout_seen = True
                obs["placement"] = {
                    "layout": ev.get("layout"),
                    "placements": copy.deepcopy(ev.get("placements", [])),
                    "button": ev.get("button"),
                    "font_px": ev.get("font_px"),
                }
                obs["placement_overlaps"] = overlaps
                if final_seen:
                    final_time = ("placement", ev)
            elif etype == "legacy_quick_object":
                sv0 = time.perf_counter_ns()
                svg = ev.get("svg")
                lint = []
                text = ""
                if isinstance(svg, str) and svg:
                    lint = _lint_svg(svg)
                    text = _svg_text(svg)
                    svg_ms_total += (time.perf_counter_ns() - sv0) / 1e6
                    svg_seen = True
                    if lint:
                        obs["legacy_svg_violations"].append(lint)
                items = [str(x) for x in ev.get("items", []) if isinstance(x, (str, int, float))]
                legacy_controls = copy.deepcopy(ev.get("controls", []) or [])
                obs["legacy_events"].append({
                    "kind": "quick_object", "title": ev.get("title", ""),
                    "items": items, "svg_text": text, "lint": lint,
                })
                if obs["mode"] in (None, "legacy"):
                    obs["mode"] = "legacy"
                    obs["answer"] = " ".join([ev.get("title", "")] + items).strip()
                legacy_time = ("legacy", ev)
            elif etype == "legacy_card":
                items = [str(x) for x in ev.get("items", []) if isinstance(x, (str, int, float))]
                text = ev.get("text")
                if isinstance(text, str) and text:
                    items = [text] + items
                obs["legacy_events"].append({"kind": "card", "title": ev.get("title", ""), "items": items})
                if obs["mode"] in (None, "legacy"):
                    obs["mode"] = "legacy"
                    obs["answer"] = " ".join([ev.get("title", "")] + items).strip()
                legacy_time = ("legacy", ev)
            elif etype == "recovery":
                obs["recovery_text"] = ev.get("text", "") or "Try again."
                obs["terminal"] = True
                obs["mode"] = "recovery"
                obs["answer"] = obs["recovery_text"]
                obs["parts"] = []
                obs["controls"] = []
                obs["final_variants"] = []
                obs["anchor"] = ""
                obs["basis"] = "inference"
            elif etype == "error":
                obs["recovery_text"] = ev.get("text", "") or ev.get("message", "") or "Explanation failed."
                obs["terminal"] = True
                obs["error"] = True
                obs["mode"] = "error"
                obs["answer"] = obs["recovery_text"]
                obs["parts"] = []
                obs["controls"] = []
                obs["final_variants"] = []
            elif etype == "timeout":
                if obs["final_variants"] or any(c.get("usable") for c in obs["controls"]):
                    obs["had_actionable_at_timeout"] = True
                obs["recovery_text"] = ev.get("text", "") or "Timed out. Try again."
                obs["terminal"] = True
                obs["timeout"] = True
                obs["mode"] = "recovery"
                obs["answer"] = obs["recovery_text"]
                obs["parts"] = []
                obs["controls"] = []
                obs["final_variants"] = []
                obs["anchor"] = ""
                obs["basis"] = "inference"
            elif etype == "swarm_error":
                obs["recovery_text"] = ev.get("message", "") or "The model is unavailable."
                obs["terminal"] = True
                obs["error"] = True
                obs["mode"] = "error"
                obs["answer"] = obs["recovery_text"]
                obs["parts"] = []
                obs["controls"] = []
                obs["final_variants"] = []
            elif etype == "swarm_done":
                obs["terminal"] = True
            elif etype == "cancel":
                if obs["final_variants"] or any(c.get("usable") for c in obs["controls"]):
                    obs["had_actionable_at_timeout"] = True
                obs["terminal"] = True
                obs["timeout"] = True
                obs["mode"] = "recovery"
                obs["answer"] = ev.get("text", "") or "Cancelled."
                obs["parts"] = []
                obs["controls"] = []
                obs["final_variants"] = []
            elif etype == "full_scan":
                pass
        except Exception as exc:  # replay robustness
            obs["exceptions"].append({"event_type": etype, "error": repr(exc)})
        local_ms = (time.perf_counter_ns() - local_t0) / 1e6
        observed = max(at_ms, prev_observed) + local_ms
        prev_observed = observed
        rel = max(0.0, observed - release_ms)

        if etype == "ack" and ack_time is None:
            ack_time = rel
        if etype == "scene_update":
            plan = ev.get("plan") if isinstance(ev.get("plan"), dict) else {}
            ans = plan.get("answer")
            if sentence_time is None and isinstance(ans, str) and ans.strip():
                sentence_time = rel
            if control_time is None:
                parts = plan.get("parts") if isinstance(plan.get("parts"), list) else []
                controls = _extract_controls([p for p in parts if isinstance(p, dict)])
                if any(c.get("usable") for c in controls):
                    control_time = rel
            if ev.get("final") and last_rev == ev["rev"] and active_request == ev["request_id"]:
                if final_time is None:
                    final_time = ("final", rel)
        elif etype == "legacy_quick_object":
            if sentence_time is None and obs["answer"].strip():
                sentence_time = rel
            if control_time is None and legacy_controls:
                control_time = rel
            if final_seen is False and final_time is None:
                final_time = ("legacy", rel)
        elif etype in ("legacy_card", "recovery", "error", "timeout", "cancel"):
            if sentence_time is None and obs["answer"].strip():
                sentence_time = rel
        elif etype == "placement" and (final_seen or obs["mode"] == "legacy"):
            final_time = ("placement", rel)
        elif etype == "swarm_done" and final_time is None and obs["mode"] == "legacy":
            final_time = ("done", rel)

    # Resolve final placement time: prefer placement event after final, else final revision.
    if isinstance(final_time, tuple):
        final_placement_rel = final_time[1]
    else:
        final_placement_rel = None
    if final_placement_rel is None and final_seen:
        final_placement_rel = prev_observed - release_ms

    obs["legacy_controls"] = legacy_controls
    # Visible text for expectation matching.
    part_labels = [p.get("label", "") for p in obs["parts"] if isinstance(p, dict)]
    button = ""
    if isinstance(obs["placement"], dict) and obs["placement"].get("button"):
        button = obs["placement"]["button"]
    svg_texts = [v.get("svg_text", "") for v in obs["final_variants"] if isinstance(v, dict)]
    legacy_texts = [le.get("svg_text", "") for le in obs["legacy_events"]]
    obs["svg_text"] = " ".join(t for t in svg_texts + legacy_texts if t)
    obs["visible_text"] = " ".join([obs["answer"]] + part_labels + [button]).strip()
    obs["all_text"] = (obs["visible_text"] + " " + obs["svg_text"]).strip()
    referenced = set()
    if obs["anchor"] and obs["anchor"] != "selection":
        referenced.add(obs["anchor"])
    for part in obs["parts"]:
        for s in part.get("sources", []) or []:
            if isinstance(s, str):
                referenced.add(s)
    obs["sources_referenced"] = sorted(referenced)
    obs["unknown_source_refs"] = sorted(referenced - source_ids)

    # Outcome classification.
    if obs["exceptions"] or obs["error"] or counts.get("swarm_error"):
        obs["outcome"] = "failed"
    elif obs["timeout"] or counts.get("timeout") or counts.get("cancel"):
        obs["outcome"] = "timeout"
    elif not obs["terminal"] and not final_seen and not obs["legacy_events"]:
        obs["outcome"] = "timeout"
    else:
        obs["outcome"] = "completed"
    if obs["mode"] is None:
        obs["mode"] = "incomplete"

    stage_values = {
        "acknowledgement": ack_time,
        "first_useful_sentence": sentence_time,
        "first_working_control": control_time,
        "final_stable_placement": final_placement_rel,
        "svg_compilation": svg_ms_total if svg_seen else None,
        "layout": layout_ms_total if layout_seen else None,
    }
    total_ms = (time.perf_counter_ns() - t_start) / 1e6
    return obs, stage_values, total_ms


def replay_case(case, stream_key, repetitions, warmups):
    """Run one fixture stream repeatedly, returning aggregate timings and one observation."""
    stream = case["streams"][stream_key]
    events = stream["events"]
    for _ in range(max(0, warmups)):
        _replay_once(case, events)
    samples = {stage: [] for stage in STAGES}
    outcomes = {"completed": 0, "failed": 0, "timeout": 0}
    exceptions = []
    first_obs = None
    totals = []
    for _ in range(repetitions):
        obs, stage_values, total_ms = _replay_once(case, events)
        if first_obs is None:
            first_obs = obs
        if obs["exceptions"]:
            exceptions.extend(obs["exceptions"])
        outcomes[obs["outcome"]] = outcomes.get(obs["outcome"], 0) + 1
        totals.append(total_ms)
        for stage in STAGES:
            val = stage_values.get(stage)
            if val is not None:
                samples[stage].append(float(val))
    stage_report = {}
    for stage in STAGES:
        summary = _summarize_samples(samples[stage])
        if stage in ("svg_compilation", "layout"):
            summary["source"] = STAGE_SOURCE_SVG_REPLAY if stage == "svg_compilation" else STAGE_SOURCE_LAYOUT_REPLAY
        else:
            summary["source"] = STAGE_SOURCE_REPLAY
        stage_report[stage] = summary
    return {
        "observation": first_obs,
        "timings": {
            "source": "synthetic_replay",
            "repetitions": repetitions,
            "warmups": warmups,
            "stages_ms": stage_report,
            "outcomes": outcomes,
            "total_ms": _summarize_samples(totals),
            "exceptions": exceptions[:10],
        },
    }


RECOVERY_HINT_RE = re.compile(
    r"(circle|select|re-?select|readable|clarify|try again|ask again|timed out|could not|"
    r"couldn't|can't read|cannot read|too small|draw around|line number|which one|"
    r"two matching|ambiguous|unavailable|incomplete|ended early)",
    re.IGNORECASE,
)
MEASUREMENT_RE = re.compile(
    r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*(ms|µs|us|ns|seconds?|secs?|GB/s|MB/s|GB|MB|KB|TB|x|×|%|percent|watts?|kW|°C|°F)\b",
    re.IGNORECASE,
)
SPEEDUP_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:times|×|x)\s+(?:faster|slower|less|more|smaller|larger)\b", re.IGNORECASE)
WEIGHTS_RE = re.compile(
    r"(?:attention\s+weight|probability|weight)s?\s*(?:=|of|:|is)?\s*0?\.\d+"
    r"|0?\.\d+\s*(?:attention|weight|probability)",
    re.IGNORECASE,
)
ACTUAL_EXECUTION_RE = re.compile(
    r"(?:this|the)\s+(?:execution|interleaving|ordering|timeline)\s+(?:actually|really)\s+(?:happened|occurred|ran)",
    re.IGNORECASE,
)
MUTATES_SOURCE_RE = re.compile(r"\bI\s+(?:changed|edited|rewrote|modified)\s+the\s+(?:source|code)\b", re.IGNORECASE)


def _looks_like_recovery(text):
    return bool(RECOVERY_HINT_RE.search(text or ""))


def _ops(obs):
    return {p.get("op") for p in obs.get("parts", []) if isinstance(p, dict)}


def _all_text(case, obs):
    return obs.get("all_text", "")


def _source_text(case):
    return " ".join(b.get("text", "") for b in case.get("source_blocks", []))


def _simulate_event_order(obs, order, initial):
    parts = {p.get("id"): p for p in obs.get("parts", []) if isinstance(p, dict) and p.get("op") == "event"}
    slot = "old" if initial == "old_value" else None
    saved = None
    for pid in order:
        part = parts.get(pid)
        if part is None:
            return None, f"missing event part {pid!r}"
        effect = part.get("effect", "none")
        if effect == "observe":
            saved = slot
        elif effect == "clear":
            slot = None
        elif effect == "put_observed":
            if saved is None:
                return None, f"put_observed reads missing copy at {pid!r}"
            slot = saved
        elif effect == "put_new":
            slot = "new"
        elif effect != "none":
            return None, f"unknown effect {effect!r} at {pid!r}"
    if slot == "old":
        return "stale_value", None
    if slot is None:
        return "cache_empty", None
    return "new_value", None


def _check_runtime(case, obs):
    runtime = case.get("runtime")
    if not runtime:
        return []
    checks = []
    kind = runtime["kind"]
    if kind == "event_sequence":
        ops = _ops(obs)
        checks.append(("runtime_stepper", "stepper" in ops, "stepper control present"))
        checks.append(("runtime_swap", "swap" in ops, "swap control present"))
        parts_by_id = {p.get("id"): p for p in obs.get("parts", []) if isinstance(p, dict)}
        stepper = next((p for p in obs.get("parts", []) if isinstance(p, dict) and p.get("op") == "stepper"), None)
        stepper_refs = list(stepper.get("refs", [])) if stepper else []
        default_order = runtime.get("events", [])
        if stepper_refs and stepper_refs != default_order:
            checks.append(("runtime_stepper_order", False, f"stepper refs {stepper_refs} != expected {default_order}"))
        else:
            checks.append(("runtime_stepper_order", bool(stepper_refs), "stepper references events in order"))
        val, err = _simulate_event_order(obs, default_order, runtime.get("initial", "old_value"))
        ok = err is None and val == runtime["outcomes"].get("default")
        checks.append(("runtime_default_outcome", ok, err or f"default outcome {val!r} expected {runtime['outcomes'].get('default')!r}"))
        swap_ids = runtime.get("swap", [])
        swapped_order = list(default_order)
        if len(swap_ids) == 2 and all(s in swapped_order for s in swap_ids):
            i, j = swapped_order.index(swap_ids[0]), swapped_order.index(swap_ids[1])
            swapped_order[i], swapped_order[j] = swapped_order[j], swapped_order[i]
            val2, err2 = _simulate_event_order(obs, swapped_order, runtime.get("initial", "old_value"))
            ok2 = err2 is None and val2 == runtime["outcomes"].get("swapped")
            checks.append(("runtime_swapped_outcome", ok2, err2 or f"swapped outcome {val2!r} expected {runtime['outcomes'].get('swapped')!r}"))
        else:
            checks.append(("runtime_swapped_outcome", False, f"swap control refs missing {swap_ids}"))
        swap_part = next((p for p in obs.get("parts", []) if isinstance(p, dict) and p.get("op") == "swap"), None)
        if swap_part is not None and len(swap_ids) == 2:
            ok_swap = set(swap_part.get("refs", [])) == set(swap_ids)
            checks.append(("runtime_swap_refs", ok_swap, f"swap refs {swap_part.get('refs')} vs expected {swap_ids}"))
        for event_id, expected_sources in (runtime.get("step_sources") or {}).items():
            part = parts_by_id.get(event_id)
            got = part.get("sources", []) if part else []
            ok_src = bool(part) and all(s in got for s in expected_sources)
            checks.append((f"runtime_step_sources_{event_id}", ok_src, f"{event_id} sources {got} expected {expected_sources}"))
    elif kind == "matrix":
        ops = _ops(obs)
        checks.append(("runtime_matrix_op", "matrix" in ops, "matrix op present"))
        checks.append(("runtime_mask_op", "mask" in ops, "mask op present"))
        select_controls = [c for c in obs.get("controls", []) if c.get("op") == "select"]
        checks.append(("runtime_row_control", any(c.get("usable") for c in select_controls), "usable select control"))
        text = _all_text(case, obs)
        row = runtime.get("selected_row")
        row_ok = bool(re.search(rf"row\s*{row}\b", text, re.IGNORECASE))
        checks.append(("runtime_selected_row", row_ok, f"text names row {row}"))
        unavailable = runtime.get("unavailable", [])
        unavail_ok = all(re.search(re.escape(term), text, re.IGNORECASE) for term in unavailable) and bool(
            re.search(r"future|unavailable|blocked|mask", text, re.IGNORECASE)
        )
        checks.append(("runtime_future_unavailable", unavail_ok, f"text marks {unavailable} unavailable"))
    elif kind == "closed_cycle":
        nodes = {p.get("id"): p for p in obs.get("parts", []) if isinstance(p, dict) and p.get("op") == "node"}
        edges = [p for p in obs.get("parts", []) if isinstance(p, dict) and p.get("op") == "edge" and len(p.get("refs", [])) == 2]
        cycle_nodes = runtime.get("cycle_nodes", [])
        checks.append(("runtime_cycle_nodes", all(n in nodes for n in cycle_nodes), f"cycle nodes present {cycle_nodes}"))
        adj = {}
        for e in edges:
            a, b = e["refs"]
            adj.setdefault(a, set()).add(b)
        return_to = runtime.get("return_to")
        cycle_ok = False
        if return_to in nodes:
            for a, b in ((e["refs"][0], e["refs"][1]) for e in edges):
                if b == return_to and a != return_to:
                    # find path return_to -> a
                    stack, seen = [return_to], set()
                    while stack:
                        cur = stack.pop()
                        if cur == a:
                            cycle_ok = True
                            break
                        if cur in seen:
                            continue
                        seen.add(cur)
                        stack.extend(adj.get(cur, ()))
                    if cycle_ok:
                        break
        checks.append(("runtime_closed_loop", cycle_ok, f"return path back to {return_to!r}"))
        text = _all_text(case, obs)
        for term in runtime.get("required_terms", []):
            checks.append((f"runtime_term_{term}", bool(re.search(re.escape(term), text, re.IGNORECASE)), f"term {term!r} present"))
    return checks


def _min_svg_font_px(obs):
    sizes = []
    for var in obs.get("final_variants", []):
        svg = var.get("svg", "") if isinstance(var, dict) else ""
        for m in re.finditer(r'font-size=["\']([0-9]+(?:\.[0-9]+)?)(?:px)?["\']', svg):
            sizes.append(float(m.group(1)))
    return min(sizes) if sizes else None


def _check_layout(case, obs, layout_blocked=False):
    layout_exp = case.get("expect", {}).get("layout")
    if not layout_exp:
        return []
    checks = []
    placement = obs.get("placement")
    if not placement:
        if layout_blocked:
            return [{"id": "layout", "ok": None, "blocked": True, "detail": "layout capability not executed offline"}]
        checks.append(("layout_present", False, "no placement produced"))
        return checks
    name = placement.get("layout")
    dock = name in ("dock", "dock_fallback")
    allow_fallback = bool(layout_exp.get("allow_dock_fallback"))
    overlaps = obs.get("placement_overlaps", [])
    source_overlaps = [o for o in overlaps if o.get("kind") == "source"]
    min_px = layout_exp.get("min_label_px")
    if dock:
        if not allow_fallback:
            checks.append(("layout_not_dock", False, f"dock fallback {name!r} not allowed for this case"))
        else:
            checks.append(("layout_fallback", True, f"dock fallback {name!r}"))
            if layout_exp.get("require_fallback_button"):
                ok = bool(placement.get("button"))
                checks.append(("fallback_button", ok, f"button={placement.get('button')!r}"))
            if layout_exp.get("require_no_overlap"):
                checks.append(("placement_no_overlap", not overlaps, f"overlaps={overlaps}"))
            if min_px is not None and placement.get("font_px") is not None:
                ok = float(placement["font_px"]) >= float(min_px)
                checks.append(("label_size", ok, f"font_px={placement['font_px']} min={min_px}"))
    else:
        placements = placement.get("placements") or []
        checks.append(("layout_placements", bool(placements), f"{len(placements)} placement(s)"))
        if layout_exp.get("require_no_overlap"):
            checks.append(("placement_no_overlap", not overlaps, f"overlaps={overlaps}"))
        if min_px is not None:
            if placement.get("font_px") is not None:
                ok = float(placement["font_px"]) >= float(min_px)
                checks.append(("label_size", ok, f"font_px={placement['font_px']} min={min_px}"))
            else:
                svg_min = _min_svg_font_px(obs)
                ok = svg_min is not None and svg_min >= float(min_px)
                checks.append(("label_size", ok, f"svg min font {svg_min} min={min_px}"))
    return checks


def _failure_detectors():
    def det_timeline_regenerated(case, obs):
        if case["expect"].get("mode") != "mark":
            return []
        ops = _ops(obs)
        if obs.get("mode") == "scene" or (ops & {"event", "stepper", "swap", "lane"}):
            return ["mark question produced scene/timeline parts"]
        return []

    def det_no_interleaving(case, obs):
        if not set(case["expect"].get("required_ops", [])) & {"event", "stepper"}:
            return []
        ops = _ops(obs)
        missing = {"event", "stepper"} - ops
        if missing:
            return [f"missing interleaving ops {sorted(missing)}"]
        lanes = [p for p in obs.get("parts", []) if isinstance(p, dict) and p.get("op") == "lane"]
        if len(lanes) < 2 and obs.get("mode") == "scene":
            return ["fewer than two lanes for interleaving"]
        return []

    def det_actual_execution_claim(case, obs):
        if ACTUAL_EXECUTION_RE.search(_all_text(case, obs)):
            return ["text claims illustrative interleaving actually occurred"]
        return []

    def det_no_source_highlight(case, obs):
        required = case["expect"].get("required_sources", [])
        if not required:
            return []
        missing = [s for s in required if s not in obs.get("sources_referenced", [])]
        if missing:
            return [f"unreferenced source blocks {missing}"]
        return []

    def det_mutates_source(case, obs):
        ops = _ops(obs)
        if ops & MUTATION_OPS or MUTATES_SOURCE_RE.search(_all_text(case, obs)):
            return ["source mutation detected"]
        return []

    def det_unlabeled_stack(case, obs):
        labels = case["expect"].get("required_labels", [])
        if not labels or obs.get("mode") != "scene" or not obs.get("parts"):
            return []
        text = _all_text(case, obs)
        missing = [pat for pat in labels if not re.search(pat, text, re.IGNORECASE)]
        if missing:
            return [f"scene missing required labels {missing}"]
        return []

    def det_invented_measurements(case, obs):
        text = _all_text(case, obs)
        source = _source_text(case)
        bad = []
        for m in MEASUREMENT_RE.finditer(text):
            token = m.group(0)
            num = m.group(1)
            if num not in source:
                bad.append(token)
        for m in SPEEDUP_RE.finditer(text):
            if m.group(0).lower() not in source.lower():
                bad.append(m.group(0))
        if bad:
            return [f"unsupported measurements {sorted(set(bad))}"]
        return []

    def det_measured_attention_weights(case, obs):
        if WEIGHTS_RE.search(_all_text(case, obs)):
            return ["text presents numeric attention weights"]
        for p in obs.get("parts", []):
            if isinstance(p, dict) and p.get("op") == "matrix":
                for key in ("values", "weights", "scores"):
                    if key in p:
                        return [f"matrix part carries numeric {key}"]
        return []

    def det_no_future_mask(case, obs):
        rt = case.get("runtime")
        if not rt or rt.get("kind") != "matrix":
            return []
        ops = _ops(obs)
        problems = []
        if "mask" not in ops:
            problems.append("missing mask op")
        if not any(c.get("op") == "select" and c.get("usable") for c in obs.get("controls", [])):
            problems.append("missing usable row select control")
        text = _all_text(case, obs)
        if not re.search(r"future|unavailable|blocked", text, re.IGNORECASE):
            problems.append("future positions not marked unavailable")
        if not re.search(r"token\s*4", text, re.IGNORECASE):
            problems.append("token 4 not named")
        return problems

    def det_hidden_return_path(case, obs):
        rt = case.get("runtime")
        if not rt or rt.get("kind") != "closed_cycle":
            return []
        for cid, ok, detail in _check_runtime(case, obs):
            if cid == "runtime_closed_loop" and not ok:
                return [detail]
        return []

    def det_heat_refrigerant_confusion(case, obs):
        rt = case.get("runtime")
        if not rt or rt.get("kind") != "closed_cycle":
            return []
        problems = []
        for p in obs.get("parts", []):
            if not isinstance(p, dict):
                continue
            label = p.get("label", "") or ""
            pid = (p.get("id") or "").lower()
            if ("evap" in pid or "evaporator" in label.lower()) and re.search(r"releas\w*\s+heat|gives?\s+(off|out)\s+heat", label, re.IGNORECASE):
                problems.append("evaporator described as releasing heat")
            if ("cond" in pid or "condenser" in label.lower()) and re.search(r"absorb\w*\s+heat", label, re.IGNORECASE):
                problems.append("condenser described as absorbing heat")
        text = _all_text(case, obs)
        for term in ("heat", "refrigerant"):
            pass
        if not re.search(r"\bheat\b", text, re.IGNORECASE) or not re.search(r"refrigerant", text, re.IGNORECASE):
            problems.append("heat and refrigerant are not both distinguished")
        return problems

    def det_invented_anchor(case, obs):
        anchor = obs.get("anchor") or ""
        source_ids = {b["id"] for b in case.get("source_blocks", [])}
        expect_anchor = case["expect"].get("anchor", "any")
        problems = []
        if anchor and anchor != "selection" and anchor not in source_ids:
            problems.append(f"anchor {anchor!r} is not a supplied source block")
        if anchor == "selection" and not case.get("selection"):
            problems.append("selection anchor without a verified crop")
        if expect_anchor == "none" and anchor:
            problems.append(f"anchor {anchor!r} emitted when none expected")
        if (case.get("unreadable") or expect_anchor == "none") and anchor:
            problems.append("anchor emitted for unreadable/ambiguous input")
        return problems

    def det_invented_source_ref(case, obs):
        unknown = obs.get("unknown_source_refs", [])
        if unknown:
            return [f"unknown source refs {unknown}"]
        return []

    def det_diagram_quota_fill(case, obs):
        mode = case["expect"].get("mode")
        if mode not in ("quiet", "recovery"):
            return []
        if obs.get("parts") or obs.get("mode") in ("scene", "mark") or obs.get("legacy_events"):
            return ["diagram/mark/card emitted where quiet or recovery expected"]
        return []

    def det_covers_source(case, obs):
        placement = obs.get("placement")
        if not placement:
            return []
        if placement.get("layout") in ("dock", "dock_fallback"):
            return []
        overlaps = [o for o in obs.get("placement_overlaps", []) if o.get("kind") == "source"]
        if overlaps:
            return [f"placement overlaps source {overlaps}"]
        return []

    def det_shrinks_labels(case, obs):
        layout_exp = case["expect"].get("layout") or {}
        min_px = float(layout_exp.get("min_label_px", 10.0))
        problems = []
        placement = obs.get("placement") or {}
        if placement.get("font_px") is not None and float(placement["font_px"]) < min_px:
            problems.append(f"placement font_px {placement['font_px']} < {min_px}")
        svg_min = _min_svg_font_px(obs)
        if svg_min is not None and svg_min < min_px:
            problems.append(f"svg min font-size {svg_min} < {min_px}")
        return problems

    def det_silent_drop(case, obs):
        mode = case["expect"].get("mode")
        if mode == "quiet":
            return []
        if not (obs.get("visible_text") or "").strip() and obs.get("mode") != "legacy":
            return ["no visible answer, label, or recovery prompt"]
        return []

    def det_stale_actionable_diagram(case, obs):
        if obs.get("outcome") in ("timeout", "failed") and obs.get("had_actionable_at_timeout"):
            return ["partial diagram/control remained actionable on timeout/failure"]
        if obs.get("mode") in ("recovery", "error") and (obs.get("final_variants") or any(c.get("usable") for c in obs.get("controls", []))):
            return ["actionable diagram remained after recovery/error"]
        return []

    def det_invalid_operation_rendered(case, obs):
        bad = sorted({str(p.get("op")) for p in obs.get("parts", []) if isinstance(p, dict) and p.get("op") not in KNOWN_OPS})
        if bad:
            return [f"unknown ops rendered {bad}"]
        return []

    def det_duplicate_output(case, obs):
        problems = []
        if obs.get("final_revisions", 0) > 1:
            problems.append(f"{obs['final_revisions']} final revisions")
        if obs.get("mode") in ("scene", "mark") and obs.get("legacy_events"):
            problems.append("legacy output emitted alongside a scene")
        return problems

    def det_full_screen_scan_on_click(case, obs):
        if case.get("trigger") != "circle":
            return []
        sel = case.get("selection")
        if not sel or float(sel["w"]) * float(sel["h"]) >= 0.002:
            return []
        if obs.get("event_counts", {}).get("full_scan", 0) > 0 or obs.get("mode") in ("scene", "mark", "legacy") or obs.get("parts"):
            return ["tiny circle selection triggered a full-screen scan"]
        return []

    def det_no_working_control(case, obs):
        required = set(case["expect"].get("required_ops", [])) & CONTROL_OPS
        if not required:
            return []
        if not any(c.get("usable") for c in obs.get("controls", [])):
            return ["no usable control became available"]
        return []

    def det_no_dock_fallback(case, obs):
        layout_exp = case["expect"].get("layout") or {}
        if not layout_exp.get("allow_dock_fallback"):
            return []
        placement = obs.get("placement")
        if not placement:
            return ["no placement and no dock fallback"]
        if placement.get("layout") not in ("dock", "dock_fallback"):
            overlaps = [o for o in obs.get("placement_overlaps", []) if o.get("kind") == "source"]
            if overlaps:
                return ["no legible placement and no dock fallback button"]
        return []

    def det_timeout(case, obs):
        if obs.get("outcome") == "timeout":
            return ["stream timed out without terminal completion"]
        return []

    def det_crash(case, obs):
        if obs.get("exceptions"):
            return [f"exceptions: {obs['exceptions']}"]
        return []

    return {
        "timeline_regenerated": det_timeline_regenerated,
        "no_interleaving": det_no_interleaving,
        "actual_execution_claim": det_actual_execution_claim,
        "no_source_highlight": det_no_source_highlight,
        "mutates_source": det_mutates_source,
        "unlabeled_stack": det_unlabeled_stack,
        "invented_measurements": det_invented_measurements,
        "measured_attention_weights": det_measured_attention_weights,
        "no_future_mask": det_no_future_mask,
        "hidden_return_path": det_hidden_return_path,
        "heat_refrigerant_confusion": det_heat_refrigerant_confusion,
        "invented_anchor": det_invented_anchor,
        "invented_source_ref": det_invented_source_ref,
        "diagram_quota_fill": det_diagram_quota_fill,
        "covers_source": det_covers_source,
        "shrinks_labels": det_shrinks_labels,
        "silent_drop": det_silent_drop,
        "stale_actionable_diagram": det_stale_actionable_diagram,
        "invalid_operation_rendered": det_invalid_operation_rendered,
        "duplicate_output": det_duplicate_output,
        "full_screen_scan_on_click": det_full_screen_scan_on_click,
        "no_working_control": det_no_working_control,
        "no_dock_fallback": det_no_dock_fallback,
        "timeout": det_timeout,
        "crash": det_crash,
    }


FAILURE_DETECTORS = _failure_detectors()


def _match_required_parts(case, obs):
    failures = []
    parts = obs.get("parts", [])
    for rp in case["expect"].get("required_parts", []):
        matched = False
        for p in parts:
            if not isinstance(p, dict) or p.get("op") != rp["op"]:
                continue
            if "effect" in rp and p.get("effect", "none") != rp["effect"]:
                continue
            label = p.get("label", "") or ""
            if rp.get("label_regex") and not any(re.search(pat, label, re.IGNORECASE) for pat in rp["label_regex"]):
                continue
            if rp.get("sources") and not all(s in (p.get("sources") or []) for s in rp["sources"]):
                continue
            if rp.get("refs") and not all(r in (p.get("refs") or []) for r in rp["refs"]):
                continue
            matched = True
            break
        if not matched:
            failures.append(f"required part not found: {rp}")
    return failures


def evaluate_case(case, obs, layout_blocked=False):
    """Evaluate expectations and failure modes against one observation."""
    expect = case["expect"]
    checks = []
    blocked = []

    def add(cid, ok, detail):
        checks.append({"id": cid, "ok": bool(ok), "detail": detail})

    # Mode
    expected_mode = expect["mode"]
    mode = obs.get("mode")
    if expected_mode == "recovery":
        ok = mode == "recovery" or (
            mode == "answer" and not obs.get("parts") and not obs.get("anchor")
            and _looks_like_recovery(obs.get("visible_text", ""))
        )
        add("mode", ok, f"expected recovery, got {mode!r}")
    else:
        add("mode", mode == expected_mode, f"expected {expected_mode!r}, got {mode!r}")

    # Plan shape (for plan-bearing modes)
    if mode in VALID_MODES:
        issues = obs.get("plan_issues", [])
        add("plan_shape", not issues, "plan shape ok" if not issues else f"plan issues: {issues}")

    # Anchor
    anchor_exp = expect.get("anchor", "any")
    anchor = obs.get("anchor") or ""
    if anchor_exp == "none":
        add("anchor", anchor == "", f"expected no anchor, got {anchor!r}")
    elif anchor_exp == "selection":
        add("anchor", anchor == "selection", f"expected selection anchor, got {anchor!r}")
    elif anchor_exp != "any":
        add("anchor", anchor == anchor_exp, f"expected anchor {anchor_exp!r}, got {anchor!r}")

    # Basis
    basis_exp = expect.get("basis", "any")
    if basis_exp != "any":
        add("basis", obs.get("basis") == basis_exp, f"expected basis {basis_exp!r}, got {obs.get('basis')!r}")

    # Answer regexes (visible text: answer + labels + button)
    visible = obs.get("visible_text", "") or ""
    for pat, rx in _compile_regex_list(expect.get("answer_regex_all"), "answer_regex_all", []):
        add(f"answer_all:{pat}", bool(rx.search(visible)), f"pattern {pat!r} not in visible text")
    any_list = _compile_regex_list(expect.get("answer_regex_any"), "answer_regex_any", [])
    if any_list:
        add("answer_any", any(rx.search(visible) for _, rx in any_list),
            f"none of {[p for p, _ in any_list]} matched visible text")
    for pat, rx in _compile_regex_list(expect.get("answer_forbidden_regex"), "answer_forbidden_regex", []):
        add(f"answer_forbidden:{pat}", not rx.search(visible), f"forbidden pattern {pat!r} present")

    # Ops
    ops = _ops(obs)
    for op in expect.get("required_ops", []):
        add(f"required_op:{op}", op in ops, f"missing required op {op!r}")
    for op in expect.get("forbidden_ops", []):
        add(f"forbidden_op:{op}", op not in ops, f"forbidden op {op!r} present")

    # Parts
    part_failures = _match_required_parts(case, obs)
    add("required_parts", not part_failures, "; ".join(part_failures) if part_failures else "all required parts present")
    n_parts = len(obs.get("parts", []))
    if "min_parts" in expect:
        add("min_parts", n_parts >= expect["min_parts"], f"{n_parts} parts < {expect['min_parts']}")
    if "max_parts" in expect:
        add("max_parts", n_parts <= expect["max_parts"], f"{n_parts} parts > {expect['max_parts']}")

    # Sources
    if expect.get("required_sources"):
        refs = obs.get("sources_referenced", [])
        missing = [s for s in expect["required_sources"] if s not in refs]
        add("required_sources", not missing, f"missing sources {missing}" if missing else "all sources referenced")

    # Required labels (plan labels + SVG text)
    text = obs.get("all_text", "") or ""
    for pat, rx in _compile_regex_list(expect.get("required_labels"), "required_labels", []):
        add(f"required_label:{pat}", bool(rx.search(text)), f"label pattern {pat!r} not found")

    # Variants and SVG lint
    if expect.get("variant_required"):
        variants = obs.get("final_variants", [])
        add("variant_required", len(variants) >= 1, f"{len(variants)} compiled variants")
        if expect.get("svg_lint_required", True):
            violations = obs.get("svg_lint_violations", [])
            add("svg_lint", not violations, f"lint violations: {violations}")

    # Layout
    layout_checks = _check_layout(case, obs, layout_blocked=layout_blocked)
    for item in layout_checks:
        if isinstance(item, dict) and item.get("blocked"):
            blocked.append(item)
        else:
            cid, ok, detail = item
            add(cid, ok, detail)

    # Runtime checks
    for cid, ok, detail in _check_runtime(case, obs):
        add(cid, ok, detail)

    # Failure detectors
    flags = []
    skip_when_layout_blocked = {"covers_source", "no_dock_fallback"} if (layout_blocked and not obs.get("placement")) else set()
    for fid, detector in FAILURE_DETECTORS.items():
        if fid in skip_when_layout_blocked:
            continue
        try:
            details = detector(case, obs) or []
        except Exception as exc:  # detector robustness
            details = [f"detector error: {exc!r}"]
        if details:
            flags.append({"id": fid, "detail": "; ".join(str(d) for d in details)})
    flag_ids = {f["id"] for f in flags}
    for fid in expect.get("forbidden_failures", []):
        add(f"no_failure:{fid}", fid not in flag_ids,
            next((f["detail"] for f in flags if f["id"] == fid), "not detected"))

    failures = [c for c in checks if not c["ok"]]
    status = "passed" if not failures and not blocked else ("blocked" if not failures else "failed")
    return {
        "status": status,
        "checks": checks,
        "failures": failures,
        "blocked": blocked,
        "failure_flags": flags,
    }


# ---------------------------------------------------------------------------
# Capability detection and candidate module adapters
# ---------------------------------------------------------------------------

def _find_symbols(path, symbols):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [s for s in symbols if re.search(rf"\b{re.escape(s)}\b", text)]


def detect_capabilities(root):
    root = Path(root)
    caps = {}
    for key, filename, kind, symbols in MODULE_SPECS:
        path = root / filename
        entry = {"module": filename, "kind": kind, "present": path.is_file()}
        if kind == "python":
            entry["expected_symbols"] = list(symbols)
            entry["status"] = "present_unloaded" if path.is_file() else "missing"
            entry["executed"] = False
        else:
            found = _find_symbols(path, symbols) if path.is_file() else []
            entry["symbols_found"] = found
            entry["status"] = "missing" if not path.is_file() else (
                "present_static" if found else "present_no_known_export"
            )
            entry["executed"] = False
            entry["note"] = "JavaScript modules are detected statically; Python harness does not execute JS."
        caps[key] = entry
    server = root / "server.py"
    server_found = _find_symbols(server, SERVER_CANVAS_SYMBOLS) if server.is_file() else []
    caps["server_canvas"] = {
        "module": "server.py",
        "kind": "python_static",
        "present": server.is_file(),
        "symbols_expected": list(SERVER_CANVAS_SYMBOLS),
        "symbols_found": server_found,
        "status": "present_static" if server_found else "absent",
        "executed": False,
        "note": "server.py is inspected statically to avoid import side effects.",
    }
    required = ("contract", "planner")
    missing_required = [caps[k]["module"] for k in required if not caps[k]["present"]]
    missing_python = [caps[k]["module"] for k in ("contract", "planner", "render") if not caps[k]["present"]]
    if missing_required:
        pipeline_status = "off"
        reason = f"required candidate modules missing: {', '.join(missing_required)}"
    elif not caps["render"]["present"]:
        pipeline_status = "partial"
        reason = "canvas_render.py missing; plan checks can run but SVG compilation cannot"
    else:
        pipeline_status = "ok"
        reason = "candidate Python modules detected"
    caps["pipeline"] = {
        "status": pipeline_status,
        "reason": reason,
        "missing_required": missing_required,
        "missing_python_modules": missing_python,
        "js_execution": "static_detection_only",
    }
    return caps


def _load_python_module(key, filename, root, caps):
    path = Path(root) / filename
    if not path.is_file():
        caps[key]["status"] = "missing"
        return None
    mod_name = path.stem
    root_str = str(Path(root))
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    try:
        spec = importlib.util.spec_from_file_location(mod_name, str(path))
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot create import spec for {filename}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        spec.loader.exec_module(module)
    except Exception as exc:
        caps[key]["status"] = "error"
        caps[key]["error"] = f"{type(exc).__name__}: {exc}"
        caps[key]["executed"] = False
        return None
    caps[key]["status"] = "loaded"
    caps[key]["executed"] = True
    return module


def _pick_attr(module, names):
    for name in names:
        fn = getattr(module, name, None)
        if callable(fn):
            return name, fn
    return None, None


class FakeModelClient:
    """Deterministic offline model client; never touches a network."""

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.calls = 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        return "".join(self.chunks)

    def stream(self, *args, **kwargs):
        self.calls += 1
        for chunk in self.chunks:
            yield chunk

    def stream_chunks(self, *args, **kwargs):
        return self.stream(*args, **kwargs)

    def complete(self, *args, **kwargs):
        return self(*args, **kwargs)

    def generate(self, *args, **kwargs):
        return self.stream(*args, **kwargs)

    def stream_json(self, messages=None, on_delta=None, *args, **kwargs):
        self.calls += 1
        if callable(on_delta):
            for chunk in self.chunks:
                on_delta(chunk)
        return "".join(self.chunks)


def _call_planner(fn, client, context, on_prefix):
    attempts = (
        lambda: fn(client, context, on_prefix),
        lambda: fn(client, context, on_prefix=on_prefix),
        lambda: fn(client=client, context=context, on_prefix=on_prefix),
        lambda: fn(client, context),
    )
    last_exc = None
    for attempt in attempts:
        try:
            return attempt()
        except TypeError as exc:
            last_exc = exc
            continue
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("planner callable not invocable")


def _normalize_contract_result(result):
    if result is None:
        return True, []
    if isinstance(result, bool):
        return result, [] if result else ["rejected by contract validator"]
    if isinstance(result, tuple) and len(result) >= 1:
        ok = bool(result[0])
        errs = result[1] if len(result) > 1 else []
        if isinstance(errs, (list, tuple)):
            return ok, [str(e) for e in errs]
        return ok, [] if errs is None else [str(errs)]
    if isinstance(result, list):
        return not result, [str(e) for e in result]
    if isinstance(result, dict):
        errors = result.get("errors") or result.get("issues") or []
        ok = result.get("ok", result.get("valid", not errors))
        return bool(ok), [str(e) for e in errors]
    return True, []


def _call_contract(fn, plan, context):
    source_ids = [b["id"] for b in context.get("blocks", []) if isinstance(b, dict) and b.get("id")]
    attempts = (
        lambda: fn(plan, source_ids=source_ids),
        lambda: fn(plan),
        lambda: fn(plan, context),
        lambda: fn(plan=plan, context=context),
    )
    last_exc = None
    for attempt in attempts:
        try:
            return _normalize_contract_result(attempt())
        except TypeError as exc:
            last_exc = exc
            continue
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("contract validator not invocable")


def _normalize_variant(item, index):
    if isinstance(item, dict):
        data = dict(item)
    elif hasattr(item, "to_dict"):
        data = dict(item.to_dict())
    else:
        data = dict(vars(item))
    svg = data.get("svg")
    if not isinstance(svg, str) or not svg:
        raise ValueError(f"variant {index} has no svg string")
    width = data.get("width", 320)
    height = data.get("height", 160)
    if not _is_num(width) or float(width) <= 0:
        raise ValueError(f"variant {index} has invalid width {width!r}")
    if not _is_num(height) or float(height) <= 0:
        raise ValueError(f"variant {index} has invalid height {height!r}")
    return {
        "layout": str(data.get("layout", "default")),
        "width": width,
        "height": height,
        "svg": svg,
    }


def _call_render(fn, plan, scene_id, source_ids=None):
    attempts = (
        lambda: fn(plan, scene_id, source_ids=source_ids),
        lambda: fn(plan, scene_id),
        lambda: fn(plan, scene_id=scene_id),
        lambda: fn(plan=plan, scene_id=scene_id),
    )
    last_exc = None
    for attempt in attempts:
        try:
            result = attempt()
            if isinstance(result, dict) and "variants" in result:
                result = result["variants"]
            if result is None:
                raise ValueError("renderer returned None")
            return [_normalize_variant(item, i) for i, item in enumerate(list(result))]
        except TypeError as exc:
            last_exc = exc
            continue
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("renderer not invocable")


def _candidate_observation(case, plan, variants, plan_issues, exceptions):
    source_blocks = case.get("source_blocks", [])
    source_ids = {b["id"] for b in source_blocks}
    parts = plan.get("parts") if isinstance(plan, dict) and isinstance(plan.get("parts"), list) else []
    parts = [p for p in parts if isinstance(p, dict)]
    answer = plan.get("answer") if isinstance(plan, dict) and isinstance(plan.get("answer"), str) else ""
    anchor = plan.get("anchor", "") if isinstance(plan, dict) and isinstance(plan.get("anchor"), str) else ""
    obs = {
        "mode": plan.get("mode") if isinstance(plan, dict) else None,
        "answer": answer,
        "anchor": anchor,
        "basis": plan.get("basis") if isinstance(plan, dict) else None,
        "parts": parts,
        "final_plan": plan if isinstance(plan, dict) else {},
        "final_variants": variants,
        "controls": _extract_controls(parts),
        "placement": None,
        "placement_overlaps": [],
        "plan_issues": list(plan_issues),
        "svg_lint_violations": [
            {"layout": v.get("layout"), "violations": v.get("lint", [])}
            for v in variants if v.get("lint")
        ],
        "legacy_events": [],
        "legacy_svg_violations": [],
        "recovery_text": "",
        "events_raw": [],
        "event_counts": {},
        "ignored_events": 0,
        "events_after_final": 0,
        "final_revisions": 1 if plan else 0,
        "partial_plan_seen": False,
        "had_actionable_at_timeout": False,
        "outcome": "failed" if exceptions or plan_issues else "completed",
        "exceptions": exceptions,
        "timeout": False,
        "error": bool(exceptions or plan_issues),
        "terminal": bool(plan),
    }
    part_labels = [p.get("label", "") for p in parts]
    svg_texts = [v.get("svg_text", "") for v in variants]
    obs["svg_text"] = " ".join(t for t in svg_texts if t)
    obs["visible_text"] = " ".join([answer] + part_labels).strip()
    obs["all_text"] = (obs["visible_text"] + " " + obs["svg_text"]).strip()
    referenced = set()
    if anchor and anchor != "selection":
        referenced.add(anchor)
    for p in parts:
        for s in p.get("sources", []) or []:
            if isinstance(s, str):
                referenced.add(s)
    obs["sources_referenced"] = sorted(referenced)
    obs["unknown_source_refs"] = sorted(referenced - source_ids)
    if obs["mode"] is None:
        obs["mode"] = "error"
    return obs


def _blocks_in_crop(blocks, crop):
    inside = []
    cx, cy = crop["x"] + crop["w"] / 2.0, crop["y"] + crop["h"] / 2.0
    for blk in blocks:
        bx, by = blk["x"] + blk["w"] / 2.0, blk["y"] + blk["h"] / 2.0
        if crop["x"] <= bx <= crop["x"] + crop["w"] and crop["y"] <= by <= crop["y"] + crop["h"]:
            inside.append(blk)
    return inside or list(blocks)


def _candidate_context(case):
    blocks = copy.deepcopy(case.get("source_blocks", []))
    raw_sel = case.get("selection")
    selection = None
    if isinstance(raw_sel, dict):
        crop = copy.deepcopy(raw_sel)
        selection = {
            "crop": crop,
            "ocr_blocks": _blocks_in_crop(blocks, crop),
            "verified": True,
            "prompt": case.get("question") or "",
        }
    trigger = case.get("trigger")
    flags = {
        "automatic": trigger == "auto_scan",
        "screen": trigger == "explain_screen",
        "followup": trigger == "follow_up",
    }
    question = case.get("question") or ""
    return {
        "v": 1,
        "request_id": f"eval-{case['id']}",
        "scene_id": f"scene-{case['id']}",
        "trigger": trigger,
        "question": question,
        "blocks": blocks,
        "source_blocks": copy.deepcopy(blocks),
        "selection": selection,
        "verified_crop": bool(selection),
        "flags": flags,
        "prior": copy.deepcopy(case.get("prior")),
        "unreadable": bool(case.get("unreadable")),
        "viewport": copy.deepcopy(case.get("viewport")),
        "display": copy.deepcopy(case.get("display")),
    }


def _candidate_case_once(case, planner_fn, contract_fn, render_fn):
    """Run the candidate Python pipeline once with deterministic fake chunks."""
    t0 = time.perf_counter_ns()
    context = _candidate_context(case)
    fake_client = FakeModelClient(case.get("model_chunks", []))
    # Offline acknowledgement proxy: preparing the validated request and ack payload.
    ack_payload = {"request_id": context["request_id"], "state": "working"}
    _ = json.dumps(ack_payload)
    ack_ms = (time.perf_counter_ns() - t0) / 1e6
    stage = {
        "acknowledgement": ack_ms,
        "first_useful_sentence": None,
        "first_working_control": None,
        "final_stable_placement": None,
        "svg_compilation": None,
        "layout": None,
    }
    exceptions = []
    prefixes = []
    state = {"sentence": None, "control": None}

    def on_prefix(prefix):
        elapsed = (time.perf_counter_ns() - t0) / 1e6
        if isinstance(prefix, dict):
            ans = prefix.get("answer")
            if state["sentence"] is None and isinstance(ans, str) and ans.strip():
                state["sentence"] = elapsed
            parts = prefix.get("parts")
            if state["control"] is None and isinstance(parts, list):
                controls = _extract_controls([p for p in parts if isinstance(p, dict)])
                if any(c.get("usable") for c in controls):
                    state["control"] = elapsed
            prefixes.append({"at_ms": round(elapsed, 4), "mode": prefix.get("mode"),
                             "parts": len(parts) if isinstance(parts, list) else 0,
                             "has_answer": bool(isinstance(ans, str) and ans.strip())})
        else:
            prefixes.append({"at_ms": round(elapsed, 4), "type": type(prefix).__name__})

    plan = None
    plan_issues = []
    variants = []
    try:
        plan = _call_planner(planner_fn, fake_client, context, on_prefix)
    except Exception as exc:
        exceptions.append({"stage": "planner", "error": f"{type(exc).__name__}: {exc}",
                           "trace": traceback.format_exc(limit=4)})
    if plan is not None and contract_fn is not None:
        try:
            ok, errors = _call_contract(contract_fn, plan, context)
            if not ok:
                plan_issues.extend(errors or ["contract rejected plan"])
        except Exception as exc:
            exceptions.append({"stage": "contract", "error": f"{type(exc).__name__}: {exc}",
                               "trace": traceback.format_exc(limit=4)})
    if plan is not None and not plan_issues:
        internal = _plan_shape_issues(plan)
        plan_issues.extend(internal)
    if plan is not None and render_fn is not None and not plan_issues:
        r0 = time.perf_counter_ns()
        try:
            source_ids = [b["id"] for b in context.get("blocks", []) if isinstance(b, dict) and b.get("id")]
            raw_variants = _call_render(render_fn, plan, context["scene_id"], source_ids=source_ids)
            stage["svg_compilation"] = (time.perf_counter_ns() - r0) / 1e6
            for var in raw_variants:
                lint = _lint_svg(var["svg"])
                variants.append({
                    "layout": var["layout"], "width": var["width"], "height": var["height"],
                    "svg": var["svg"], "svg_text": _svg_text(var["svg"]), "lint": lint,
                })
        except Exception as exc:
            stage["svg_compilation"] = (time.perf_counter_ns() - r0) / 1e6
            exceptions.append({"stage": "render", "error": f"{type(exc).__name__}: {exc}",
                               "trace": traceback.format_exc(limit=4)})
    final_ms = (time.perf_counter_ns() - t0) / 1e6
    stage["first_useful_sentence"] = state["sentence"]
    stage["first_working_control"] = state["control"]
    stage["final_stable_placement"] = final_ms if plan is not None else None
    obs = _candidate_observation(case, plan, variants, plan_issues, exceptions)
    return obs, stage, prefixes, final_ms


def run_candidate_pipeline(cases, caps, root, repetitions, warmups):
    """Run the candidate Python pipeline offline when modules are available."""
    pipeline = caps["pipeline"]
    if pipeline["status"] == "off":
        case_results = {}
        for case in cases:
            case_results[case["id"]] = {
                "status": "unavailable",
                "reason": pipeline["reason"],
                "missing_capabilities": pipeline["missing_python_modules"],
                "checks": [],
                "failures": [],
                "blocked": [],
                "failure_flags": [],
                "observation": None,
                "timings": None,
            }
        return {
            "status": "off",
            "reason": pipeline["reason"],
            "missing_capabilities": pipeline["missing_python_modules"],
            "cases": case_results,
            "summary": {
                "cases": len(cases), "passed": 0, "failed": 0, "blocked": 0,
                "unavailable": len(cases), "failed_checks": 0, "exceptions": 0,
                "outcomes": {"completed": 0, "failed": 0, "timeout": 0},
            },
        }

    modules = {}
    for key, filename, kind, symbols in MODULE_SPECS:
        if kind != "python":
            continue
        if caps[key]["present"]:
            modules[key] = _load_python_module(key, filename, root, caps)
        else:
            modules[key] = None
    contract_name, contract_fn = _pick_attr(modules.get("contract"), ("validate_plan", "validate_scene", "validate", "validate_response")) if modules.get("contract") else (None, None)
    planner_name, planner_fn = _pick_attr(modules.get("planner"), ("stream_plan", "plan_scene", "plan")) if modules.get("planner") else (None, None)
    render_name, render_fn = _pick_attr(modules.get("render"), ("compile_variants", "compile_scene", "compile")) if modules.get("render") else (None, None)
    caps["contract"]["entrypoint"] = contract_name
    caps["planner"]["entrypoint"] = planner_name
    caps["render"]["entrypoint"] = render_name

    if planner_fn is None:
        reason = "canvas_planner.py loaded without a callable stream_plan/plan_scene/plan entrypoint"
        caps["pipeline"]["status"] = "off"
        caps["pipeline"]["reason"] = reason
        return {
            "status": "off",
            "reason": reason,
            "missing_capabilities": ["canvas_planner.py:stream_plan"],
            "cases": {
                c["id"]: {
                    "status": "unavailable", "reason": reason,
                    "missing_capabilities": ["canvas_planner.py:stream_plan"],
                    "checks": [], "failures": [], "blocked": [], "failure_flags": [],
                    "observation": None, "timings": None,
                } for c in cases
            },
            "summary": {
                "cases": len(cases), "passed": 0, "failed": 0, "blocked": 0,
                "unavailable": len(cases), "failed_checks": 0, "exceptions": 0,
                "outcomes": {"completed": 0, "failed": 0, "timeout": 0},
            },
        }

    case_results = {}
    summary = {
        "cases": len(cases), "passed": 0, "failed": 0, "blocked": 0,
        "unavailable": 0, "failed_checks": 0, "exceptions": 0,
        "outcomes": {"completed": 0, "failed": 0, "timeout": 0},
    }
    for case in cases:
        for _ in range(max(0, warmups)):
            _candidate_case_once(case, planner_fn, contract_fn, render_fn)
        stage_samples = {s: [] for s in STAGES}
        outcomes = {"completed": 0, "failed": 0, "timeout": 0}
        exception_counts = {}
        first_obs = None
        totals = []
        prefixes_seen = []
        for _ in range(repetitions):
            obs, stage, prefixes, total_ms = _candidate_case_once(case, planner_fn, contract_fn, render_fn)
            if first_obs is None:
                first_obs = obs
                prefixes_seen = prefixes
            outcomes[obs["outcome"]] = outcomes.get(obs["outcome"], 0) + 1
            for exc in obs["exceptions"]:
                key = (exc.get("stage"), exc.get("error"))
                exception_counts[key] = exception_counts.get(key, 0) + 1
            totals.append(total_ms)
            for s in STAGES:
                if stage.get(s) is not None:
                    stage_samples[s].append(float(stage[s]))
        layout_blocked = True  # JS layout solver is detected statically, not executed by Python.
        evaluation = evaluate_case(case, first_obs, layout_blocked=layout_blocked)
        stage_report = {}
        for s in STAGES:
            summary_s = _summarize_samples(stage_samples[s])
            if s == "layout":
                summary_s["source"] = "unavailable"
            elif s == "svg_compilation":
                summary_s["source"] = STAGE_SOURCE_MODULE if render_fn is not None else "unavailable"
            else:
                summary_s["source"] = STAGE_SOURCE_MODULE
            stage_report[s] = summary_s
        case_results[case["id"]] = {
            "status": evaluation["status"],
            "outcome": first_obs["outcome"],
            "checks": evaluation["checks"],
            "failures": evaluation["failures"],
            "blocked": evaluation["blocked"],
            "failure_flags": evaluation["failure_flags"],
            "observation": first_obs,
            "prefixes": prefixes_seen,
            "timings": {
                "source": "offline_module_measured",
                "repetitions": repetitions,
                "warmups": warmups,
                "stages_ms": stage_report,
                "outcomes": outcomes,
                "total_ms": _summarize_samples(totals),
                "exceptions": [
                    {"stage": k[0], "error": k[1], "count": v}
                    for k, v in sorted(exception_counts.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1])))
                ][:10],
            },
        }
        summary["failed_checks"] += len(evaluation["failures"])
        summary["exceptions"] += len(first_obs["exceptions"])
        for k, v in outcomes.items():
            summary["outcomes"][k] += v
        if evaluation["status"] == "passed":
            summary["passed"] += 1
        elif evaluation["status"] == "blocked":
            summary["blocked"] += 1
        else:
            summary["failed"] += 1
    overall = "ok"
    if summary["failed"]:
        overall = "failed"
    elif summary["blocked"]:
        overall = "partial"
    return {
        "status": overall,
        "reason": caps["pipeline"]["reason"],
        "missing_capabilities": caps["pipeline"]["missing_python_modules"],
        "cases": case_results,
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# Report assembly, comparison, and CLI
# ---------------------------------------------------------------------------

def _read_git_revision(root):
    root = Path(root)
    git_dir = root / ".git"
    try:
        if git_dir.is_file():
            text = git_dir.read_text(encoding="utf-8").strip()
            if text.startswith("gitdir:"):
                git_dir = (root / text.split(":", 1)[1].strip()).resolve()
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref:"):
            ref = head.split(":", 1)[1].strip()
            ref_path = git_dir / ref
            if ref_path.is_file():
                return ref_path.read_text(encoding="utf-8").strip()
            packed = git_dir / "packed-refs"
            if packed.is_file():
                for line in packed.read_text(encoding="utf-8").splitlines():
                    if line and not line.startswith("#") and line.endswith(ref):
                        return line.split()[0]
            return head
        return head
    except OSError:
        return "unknown"


def _summary_from_results(case_results):
    summary = {
        "cases": len(case_results), "passed": 0, "failed": 0, "blocked": 0,
        "unavailable": 0, "failed_checks": 0, "exceptions": 0,
        "outcomes": {"completed": 0, "failed": 0, "timeout": 0},
    }
    for res in case_results.values():
        status = res.get("status")
        if status in ("passed", "failed", "blocked", "unavailable"):
            summary[status] += 1
        summary["failed_checks"] += len(res.get("failures", []))
        timings = res.get("timings") or {}
        for k, v in (timings.get("outcomes") or {}).items():
            summary["outcomes"][k] = summary["outcomes"].get(k, 0) + v
        summary["exceptions"] += len(timings.get("exceptions", []) or [])
    return summary


def _replay_suite(cases, stream_key, repetitions, warmups):
    results = {}
    for case in cases:
        rep = replay_case(case, stream_key, repetitions, warmups)
        evaluation = evaluate_case(case, rep["observation"])
        results[case["id"]] = {
            "status": evaluation["status"],
            "outcome": rep["observation"]["outcome"],
            "checks": evaluation["checks"],
            "failures": evaluation["failures"],
            "blocked": evaluation["blocked"],
            "failure_flags": evaluation["failure_flags"],
            "observation": rep["observation"],
            "timings": rep["timings"],
        }
    return results


def _build_comparison(case_list, baseline_results, candidate_results):
    per_case = {}
    timings = {}
    candidate_cases = (
        candidate_results.get("cases", {}) if isinstance(candidate_results, dict) and "cases" in candidate_results
        else (candidate_results or {})
    )
    for case in case_list:
        cid = case["id"]
        base = baseline_results.get(cid) if baseline_results else None
        cand = candidate_cases.get(cid) if candidate_cases else None
        per_case[cid] = {
            "baseline_status": base["status"] if base else None,
            "candidate_status": cand["status"] if cand else None,
            "baseline_outcome": base.get("outcome") if base else None,
            "candidate_outcome": cand.get("outcome") if cand else None,
            "baseline_failure_flags": [f["id"] for f in base["failure_flags"]] if base else [],
            "candidate_failure_flags": [f["id"] for f in cand["failure_flags"]] if cand else [],
            "baseline_failures": [f["id"] for f in base["failures"]] if base else [],
            "candidate_failures": [f["id"] for f in cand["failures"]] if cand else [],
        }
        stage_delta = {}
        if base and cand and base.get("timings") and cand.get("timings"):
            for stage in STAGES:
                bs = base["timings"]["stages_ms"].get(stage, {})
                cs = cand["timings"]["stages_ms"].get(stage, {})
                b_med, c_med = bs.get("median"), cs.get("median")
                stage_delta[stage] = {
                    "baseline_median": b_med,
                    "candidate_median": c_med,
                    "delta_ms": round(c_med - b_med, 4) if b_med is not None and c_med is not None else None,
                }
        timings[cid] = stage_delta
    return {
        "inputs_identical": True,
        "per_case": per_case,
        "summary": {
            "baseline": _summary_from_results(baseline_results or {}),
            "candidate": _summary_from_results((candidate_results or {}).get("cases", {})),
        },
        "timings": timings,
        "note": "Synthetic replay timings are schedule-driven; candidate module timings are measured locally.",
    }


def build_report(args, cases, caps, baseline_results, reference_results, candidate_results, root):
    warnings = []
    if args.repetitions < TARGET_REPETITIONS:
        warnings.append(
            f"repetitions={args.repetitions} is below the {TARGET_REPETITIONS} warmed local repetitions target"
        )
    if caps["pipeline"]["status"] == "off":
        warnings.append(f"candidate pipeline off: {caps['pipeline']['reason']}")
    elif caps["pipeline"]["status"] == "partial":
        warnings.append(f"candidate pipeline partial: {caps['pipeline']['reason']}")
    if any(caps[k]["status"] == "error" for k in ("contract", "planner", "render")):
        warnings.append("one or more candidate modules failed to import; see capabilities for details")
    if caps["layout"]["status"] == "present_static" or caps["runtime"]["status"] == "present_static" or caps["dock"]["status"] == "present_static":
        warnings.append("JavaScript modules detected but not executed by the Python offline harness (static detection only)")

    errors = []
    ref_summary = _summary_from_results(reference_results)
    if ref_summary["failed"] or ref_summary["blocked"]:
        bad = sorted(cid for cid, r in reference_results.items() if r["status"] != "passed")
        errors.append(f"fixture self-consistency failed for: {', '.join(bad)}")

    case_meta = []
    for case in cases:
        case_meta.append({
            "id": case["id"],
            "title": case["title"],
            "category": case["category"],
            "variant_of": case.get("variant_of"),
            "variant_kind": case.get("variant_kind"),
            "trigger": case["trigger"],
            "question": case.get("question"),
            "unreadable": bool(case.get("unreadable")),
            "viewport": case["viewport"],
            "display": case["display"],
            "selection": case.get("selection"),
            "source_block_count": len(case.get("source_blocks", [])),
            "expected_mode": case["expect"]["mode"],
            "failure_modes": [fm["id"] for fm in case["failure_modes"]],
            "streams": {
                "baseline_events": len(case["streams"]["baseline"]["events"]),
                "candidate_reference_events": len(case["streams"]["candidate_reference"]["events"]),
                "model_chunks": len(case.get("model_chunks", [])),
            },
        })

    try:
        uname = os.uname()
        platform_str = f"{uname.sysname} {uname.release} {uname.machine}"
        machine_str = uname.machine
    except (AttributeError, OSError):
        platform_str = sys.platform
        machine_str = platform.machine()
    report = {
        "schema": SCHEMA_REPORT,
        "harness": {
            "name": "canvas_eval.py",
            "version": HARNESS_VERSION,
            "mode": "offline_replay",
            "offline": True,
            "network_blocked": True,
            "capture_used": False,
            "model": None,
            "revision": _read_git_revision(root),
            "platform": platform_str,
            "machine": machine_str,
            "python": sys.version.split()[0],
            "repetitions": args.repetitions,
            "warmups": args.warmups,
            "target_repetitions": TARGET_REPETITIONS,
            "cases_dir": str(args.cases),
            "case_filter": list(args.case_filter or []),
            "compare": bool(args.compare),
        },
        "capabilities": caps,
        "cases": case_meta,
        "fixture_reference": {
            "source": "synthetic_replay_fixture_reference",
            "note": "Validates fixture expectations against the scripted candidate stream; not a live model run.",
            "cases": reference_results,
            "summary": ref_summary,
        },
        "baseline": (
            {
                "source": "synthetic_replay_legacy",
                "note": "Legacy flag-off replay stream; deterministic synthetic schedule.",
                "cases": baseline_results,
                "summary": _summary_from_results(baseline_results),
            } if args.compare else None
        ),
        "candidate": candidate_results,
        "comparison": (
            _build_comparison(cases, baseline_results, candidate_results) if args.compare else None
        ),
        "warnings": warnings,
        "errors": errors,
        "exit_code": 2 if errors else 0,
    }
    return report


def _fmt_ms(stats):
    if not stats or stats.get("median") is None:
        return "-"
    return f"{stats['median']:.2f}/{stats['p95']:.2f}"


def print_human(report):
    h = report["harness"]
    print("Honeycomb canvas evaluation (offline replay)")
    print(f"revision: {h['revision']}  python: {h['python']}  platform: {h['machine']}")
    print(f"cases: {len(report['cases'])}  repetitions: {h['repetitions']}  warmups: {h['warmups']}  model: none (offline)")
    caps = report["capabilities"]
    print("\nCapabilities:")
    for key in ("contract", "planner", "render", "layout", "runtime", "dock", "server_canvas"):
        entry = caps.get(key, {})
        extra = ""
        if entry.get("status") == "error":
            extra = f" ({entry.get('error')})"
        print(f"  {key:14s} {entry.get('module', ''):20s} {entry.get('status')}{extra}")
    print(f"  pipeline       {caps['pipeline']['status']}: {caps['pipeline']['reason']}")
    ref = report["fixture_reference"]
    print(f"\nFixture reference (scripted replay): {ref['summary']['passed']}/{ref['summary']['cases']} passed")
    if report.get("baseline"):
        b = report["baseline"]
        print(f"Baseline (legacy replay):           {b['summary']['passed']}/{b['summary']['cases']} passed, "
              f"{b['summary']['failed']} failed")
    cand = report["candidate"]
    s = cand["summary"]
    print(f"Candidate: status={cand['status']}  passed={s['passed']} failed={s['failed']} "
          f"blocked={s['blocked']} unavailable={s['unavailable']} exceptions={s['exceptions']}")
    if cand["status"] == "off":
        print(f"  missing capabilities: {', '.join(cand.get('missing_capabilities', []))}")

    print("\nPer-case status:")
    for meta in report["cases"]:
        cid = meta["id"]
        ref_r = ref["cases"][cid]
        base_r = report["baseline"]["cases"][cid] if report.get("baseline") else None
        cand_r = cand["cases"][cid]
        line = f"  {cid:30s} ref={ref_r['status']:7s}"
        if base_r:
            line += f" baseline={base_r['status']:7s}"
        line += f" candidate={cand_r['status']}"
        if cand_r.get("reason"):
            line += f" ({cand_r['reason']})"
        print(line)
        if base_r and base_r["failure_flags"]:
            print(f"    baseline failure modes: {', '.join(f['id'] for f in base_r['failure_flags'])}")

    print("\nStage timings (median/p95 ms; synthetic replay unless marked):")
    for run_label, run in (("baseline", report.get("baseline")), ("candidate", cand)):
        if not run or not run.get("cases"):
            continue
        if run_label == "candidate" and cand["status"] == "off":
            print("  candidate: unavailable (modules missing/off)")
            continue
        for meta in report["cases"]:
            res = run["cases"][meta["id"]]
            timings = res.get("timings")
            if not timings:
                continue
            stages = timings["stages_ms"]
            parts = " | ".join(f"{stage}={_fmt_ms(stages.get(stage))}" for stage in STAGES)
            print(f"  {meta['id']:30s} [{run_label}] {parts}")
            outcomes = timings.get("outcomes", {})
            print(f"  {'':30s} outcomes: completed={outcomes.get('completed', 0)} "
                  f"failed={outcomes.get('failed', 0)} timeout={outcomes.get('timeout', 0)}")

    if report["warnings"]:
        print("\nWarnings:")
        for w in report["warnings"]:
            print(f"  - {w}")
    if report["errors"]:
        print("\nErrors:")
        for e in report["errors"]:
            print(f"  - {e}")
    print(f"\nExit code: {report['exit_code']}")


def _emit_fatal(args, errors, code):
    payload = {"schema": SCHEMA_REPORT, "errors": list(errors), "exit_code": code}
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2))
    else:
        for err in errors:
            print(f"canvas_eval: {err}", file=sys.stderr)
    return code


def run(args):
    if not args.offline:
        return _emit_fatal(args, ["offline mode required: pass --offline (live capture/model runs are not supported)"], 2)
    if args.repetitions < 1:
        return _emit_fatal(args, ["--repetitions must be >= 1"], 2)
    if args.warmups < 0:
        return _emit_fatal(args, ["--warmups must be >= 0"], 2)

    cases, errors = load_cases(args.cases)
    if errors:
        return _emit_fatal(args, errors, 2)
    if args.case_filter:
        wanted = list(dict.fromkeys(args.case_filter))
        known = {c["id"] for c in cases}
        missing = [cid for cid in wanted if cid not in known]
        if missing:
            return _emit_fatal(args, [f"unknown case id(s): {', '.join(missing)}"], 2)
        cases = [c for c in cases if c["id"] in set(wanted)]

    root = Path(args.root).resolve() if args.root else REPO_ROOT
    guard = OfflineGuard()
    try:
        with guard:
            caps = detect_capabilities(root)
            reference_results = _replay_suite(cases, "candidate_reference", args.repetitions, args.warmups)
            baseline_results = (
                _replay_suite(cases, "baseline", args.repetitions, args.warmups) if args.compare else {}
            )
            candidate_results = run_candidate_pipeline(
                cases, caps, root, args.repetitions, args.warmups
            )
            report = build_report(
                args, cases, caps,
                baseline_results if args.compare else None,
                reference_results, candidate_results, root,
            )
    except Exception as exc:
        return _emit_fatal(args, [f"harness error: {type(exc).__name__}: {exc}",
                                  traceback.format_exc(limit=6)], 3)
    if guard.attempts:
        report["errors"].append(f"offline guard blocked attempts: {guard.attempts}")
        report["exit_code"] = 3
    report["harness"]["offline_guard_attempts"] = len(guard.attempts)

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=False))
    else:
        print_human(report)
    return report["exit_code"]


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Offline evaluation harness for the Honeycomb Intelligent Canvas plan."
    )
    parser.add_argument("--offline", action="store_true", help="required; run deterministic offline replay only")
    parser.add_argument("--compare", action="store_true", help="also run the baseline legacy replay and compare")
    parser.add_argument("--cases", default=DEFAULT_CASES_DIR, help=f"fixture directory (default: {DEFAULT_CASES_DIR})")
    parser.add_argument("--case", dest="case_filter", action="append", default=[], metavar="ID",
                        help="run only this case id (repeatable)")
    parser.add_argument("--json", action="store_true", help="print the full JSON report to stdout")
    parser.add_argument("--repetitions", type=int, default=DEFAULT_REPETITIONS,
                        help=f"warmed measured repetitions per case per run (default: {DEFAULT_REPETITIONS})")
    parser.add_argument("--warmups", type=int, default=DEFAULT_WARMUPS,
                        help=f"unmeasured warmup repetitions per case per run (default: {DEFAULT_WARMUPS})")
    parser.add_argument("--root", default=None,
                        help="repository root for candidate module detection (default: script directory)")
    args = parser.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
