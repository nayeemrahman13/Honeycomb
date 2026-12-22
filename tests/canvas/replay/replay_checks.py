#!/usr/bin/env python3
"""Deterministic replay checks for saved lesson fixtures.

Usage:
  python3 tests/canvas/replay/replay_checks.py --fixture cs_grouped_query_attention_compact
  python3 tests/canvas/replay/replay_checks.py --fixture econ_price_ceiling --editorial
  python3 tests/canvas/replay/replay_checks.py --fixture-file render-review/biol-03.json --editorial
  python3 tests/canvas/replay/replay_checks.py --all --json out.json
  python3 tests/canvas/replay/replay_checks.py --matrix --json matrix.json --jobs 4

Each case loads lesson_replay.html in a fresh page with ``?probe=1`` and
records snapshots at: opening, before input (focused interactive step),
after input (control changed), and return to start.  Checks compare the
visible SVG, visible text and bounding rectangles together.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from replay_harness import (  # noqa: E402
    DEFAULT_VIEWPORT,
    REPO_ROOT,
    ChromeEngine,
    EngineError,
    ReplayServer,
    select_engine,
)

FLAGSHIP_DIR = REPO_ROOT / "fixtures" / "canvas" / "lesson" / "flagship"
REVIEW_DIR = REPO_ROOT / "render-review"
# Fixed copies of the render-review fixtures (saved originals stay untouched).
REVIEW_FIXED_DIR = REPO_ROOT / "fixtures" / "canvas" / "lesson" / "review"

REVIEW_CASES = [
    "biol-03", "chem-07", "chem-08", "comp-01", "comp-07", "econ-01",
    "hist-02", "lite-05", "math-02", "math-10", "phys-02", "phys-10",
]
FLAGSHIP_CASES = [
    "algebra_balance_scale", "chemistry_hydrogen_bond", "cs_grouped_query_attention",
    "cs_grouped_query_attention_compact", "econ_price_ceiling", "english_dramatic_irony",
]
ALL_CASES = REVIEW_CASES + FLAGSHIP_CASES
SHOWCASE_CASES = [
    "biology_osmosis_particles",
    "physics_lever_stage",
    "geology_volcano_artwork",
    "geology_volcano_cutaway",
    "theater_globe_illustration",
    "literature_othello_storyboard",
    "physics_wave_living",
    "chemistry_catalysis_energy",
]
SHOWCASE_EXPECTED_KINDS: dict[str, list[str]] = {
    "biology_osmosis_particles": ["particles"],
    "physics_lever_stage": ["stage"],
    "geology_volcano_artwork": ["artwork"],
    "geology_volcano_cutaway": ["illustration"],
    "theater_globe_illustration": ["illustration"],
    "literature_othello_storyboard": ["storyboard"],
    "physics_wave_living": ["plot"],
    "chemistry_catalysis_energy": ["plot", "particles"],
}

SURFACES = ["light", "dark", "dense"]
WIDTHS = [320, 448]


# --------------------------------------------------------------------------
# Fixture loading
# --------------------------------------------------------------------------

@dataclass
class FixtureCase:
    name: str
    fixture: dict
    # "http" (flagship fetch path), "review-fixed" (fixed copy of a review
    # fixture, injected) or "injected" (raw saved fixture, injected).
    source: str
    path: Path | None = None


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _wrap_if_needed(raw: dict, name: str) -> dict:
    """Accept either a full replay fixture ({input: {...}}) or a bare lesson."""
    if isinstance(raw.get("input"), dict):
        return raw
    return {
        "kind": "replay-fixture-file",
        "sources": raw.get("sources") or [],
        "source_ids": raw.get("source_ids") or [],
        "verified_crop": bool(raw.get("verified_crop")),
        "input": raw,
    }


def resolve_fixture(spec: str, originals: bool = False) -> FixtureCase:
    """Resolve a fixture name or path.

    For the 12 review names, the fixed copy in fixtures/canvas/lesson/review/
    wins when present (source "review-fixed"); ``originals=True`` keeps the
    raw render-review capture instead.  An explicit path is always honoured
    as given.
    """
    p = Path(spec)
    if p.exists() and p.is_file():
        raw = _load_json(p)
        name = p.stem
        fixture = _wrap_if_needed(raw, name)
        # A full fixture (with input) that lives in the flagship dir can use
        # the HTTP fetch path; everything else uses fixture injection.
        try:
            p.resolve().relative_to(FLAGSHIP_DIR.resolve())
            if "input" in raw:
                return FixtureCase(name=p.stem, fixture=fixture, source="http", path=p)
        except ValueError:
            pass
        return FixtureCase(name=name, fixture=fixture, source="injected", path=p)
    name = spec
    flagship = FLAGSHIP_DIR / f"{name}.json"
    fixed = REVIEW_FIXED_DIR / f"{name}.json"
    review = REVIEW_DIR / f"{name}.json"
    if flagship.exists():
        return FixtureCase(name=name, fixture=_load_json(flagship), source="http", path=flagship)
    if name in REVIEW_CASES and fixed.exists() and not originals:
        return FixtureCase(name=name, fixture=_wrap_if_needed(_load_json(fixed), name), source="review-fixed", path=fixed)
    if review.exists():
        return FixtureCase(name=name, fixture=_wrap_if_needed(_load_json(review), name), source="injected", path=review)
    raise SystemExit(f"unknown fixture '{spec}': not a path, {flagship} or {review}")


def all_fixture_cases(originals: bool = False) -> list[FixtureCase]:
    return [resolve_fixture(n, originals=originals) for n in ALL_CASES]


def showcase_fixture_cases() -> list[FixtureCase]:
    return [resolve_fixture(n) for n in SHOWCASE_CASES]


# --------------------------------------------------------------------------
# Interaction derivation (mirrors expandPartitions / initialParams)
# --------------------------------------------------------------------------

def _js_round(x: float) -> int:
    return int(math.floor(x + 0.5))


def _snap_to_step(v: float, lo: float, hi: float, step: float) -> float:
    if not step:
        return min(max(v, lo), hi)
    snapped = lo + _js_round((v - lo) / step) * step
    return min(max(snapped, lo), hi)


def _step_grid_max(lo: float, hi: float, step: float) -> float:
    if not step:
        return hi
    n = math.floor((hi - lo) / step + 1e-9)
    return lo + n * step


def derive_interactions(fixture: dict) -> list[dict]:
    """Return interactions in beat order, as the runtime compiles them."""
    lesson = fixture.get("input", fixture)
    out = []
    for bi, beat in enumerate(lesson.get("beats", []) or []):
        inter = beat.get("interaction")
        if not inter:
            parts = [e for e in (beat.get("elements") or []) if isinstance(e, dict) and e.get("t") == "partition"]
            if parts:
                part = parts[0]
                groups = part.get("groups") or {}
                inter = {
                    "kind": "value",
                    "id": str(part.get("id")) + ":ctrl",
                    "param": groups.get("param"),
                    "start": groups.get("start"),
                    "options": [
                        {"value": k, "label": f"{k} {part.get('groupLabel', '')}{'s' if k > 1 else ''}"}
                        for k in (groups.get("choices") or [])
                    ],
                }
        if not inter:
            continue
        entry = dict(inter)
        entry["beatIndex"] = bi
        entry["beatId"] = beat.get("id")
        out.append(entry)
    return out


def initial_params(interactions: list[dict]) -> dict:
    params = {}
    for inter in interactions:
        kind = inter.get("kind")
        if kind == "drag":
            lo, hi, step = inter.get("min"), inter.get("max"), inter.get("step")
            start = inter.get("start") if isinstance(inter.get("start"), (int, float)) else (lo + hi) / 2
            params[inter.get("param")] = _snap_to_step(start, lo, hi, step)
        elif kind == "value":
            if inter.get("options"):
                values = [option.get("value") for option in inter["options"]]
                params[inter.get("param")] = inter.get("start") if inter.get("start") in values else values[0]
            elif inter.get("input"):
                params[inter.get("param")] = inter["input"].get("min")
    return params


def plan_actions(fixture: dict) -> tuple[list[dict], dict]:
    """Build the deterministic action plan for one case.

    Returns (actions, meta) where actions is [focus, change, return] for an
    interactive fixture, or [] when the lesson has no interaction.
    """
    interactions = derive_interactions(fixture)
    if not interactions:
        return [], {"interactions": [], "target": None}
    inter = interactions[0]
    kind = inter.get("kind")
    params = initial_params(interactions)
    init_val = params.get(inter.get("param"))
    actions = [{"type": "focus", "step": inter["beatIndex"]}]
    change: dict = {"type": "change", "control": inter.get("id")}
    desc = ""
    if kind == "drag":
        lo, hi, step = inter.get("min"), inter.get("max"), inter.get("step")
        grid_max = _step_grid_max(lo, hi, step)
        target = grid_max if abs(grid_max - init_val) > 1e-9 else lo
        change["value"] = target
        desc = f"drag {inter.get('param')} {init_val} -> {target}"
    elif kind == "value" and inter.get("options"):
        opts = inter["options"]
        target_opt = None
        for o in reversed(opts):
            if o.get("value") != init_val:
                target_opt = o
                break
        if target_opt is None:
            target_opt = opts[0]
        change["value"] = target_opt.get("value")
        change["index"] = opts.index(target_opt)
        desc = f"value {inter.get('param')} {init_val} -> {target_opt.get('value')}"
    elif kind == "select":
        opts = inter.get("options") or []
        target_idx = len(opts) - 1 if len(opts) > 1 else 0
        change["index"] = target_idx
        desc = f"select {inter.get('id')} option 0 -> {target_idx}"
    elif kind == "step":
        steps = inter.get("steps") or []
        target_idx = 1 if len(steps) > 1 else 0
        change["index"] = target_idx
        desc = f"step {inter.get('id')} 0 -> {target_idx}"
    elif kind == "value" and inter.get("input"):
        inp = inter["input"]
        target = inp.get("max") if abs(inp.get("max", 0) - init_val) > 1e-9 else inp.get("min")
        change["value"] = target
        desc = f"value {inter.get('param')} {init_val} -> {target}"
    else:
        return [], {"interactions": interactions, "target": None, "unsupported": kind}
    actions.append(change)
    actions.append({"type": "return"})
    return actions, {"interactions": interactions, "target": inter, "change": change, "description": desc}


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------

@dataclass
class Finding:
    check: str
    ok: bool
    detail: str = ""
    severity: str = "fail"   # fail | warn

    def as_dict(self):
        return {"check": self.check, "ok": self.ok, "detail": self.detail, "severity": self.severity}


def svg_structure_changed(before: dict, after: dict) -> bool:
    """Return True when both snapshots carry non-empty svgStructureHash values that differ."""
    hb = before.get("svgStructureHash")
    ha = after.get("svgStructureHash")
    return bool(isinstance(hb, str) and isinstance(ha, str) and hb and ha and hb != ha)


def check_showcase(meta: dict, trace: list[dict]) -> list[Finding]:
    """Verify showcase primary visual modality and genuine SVG/structure mutation."""
    name = meta.get("name", "")
    expected = SHOWCASE_EXPECTED_KINDS.get(name, [])
    if not expected:
        return []
    by_stage: dict[str, dict] = {}
    for s in trace:
        by_stage.setdefault(s.get("stage"), s)
    opening = by_stage.get("opening") or (trace[0] if trace else {})
    observed = set(opening.get("visualKinds") or [])
    missing = [k for k in expected if k not in observed]
    findings = [
        Finding(
            "showcase.visual_kinds",
            not missing,
            f"expected={expected} observed={sorted(observed)}" + (f" missing={missing}" if missing else ""),
        )
    ]
    before = by_stage.get("focus")
    after = by_stage.get("change")
    if before is not None and after is not None:
        mutated = svg_structure_changed(before, after)
        findings.append(
            Finding(
                "showcase.svg_geometry_mutated",
                mutated,
                f"svgStructureHash {before.get('svgStructureHash')!r} -> {after.get('svgStructureHash')!r}",
            )
        )
    return findings


# Extension point: per-fixture assertions keyed by fixture name.  Each
# callable receives (case_meta, trace) and returns a list of Finding.
# Example:
#   def check_econ_price_ceiling(meta, trace):
#       return [Finding("price_ceiling_caps", ..., ...)]
#   CHECKS["econ_price_ceiling"] = check_econ_price_ceiling
CHECKS: dict[str, callable] = {name: check_showcase for name in SHOWCASE_CASES}


def _rect_close(a: dict | None, b: dict | None, tol: float = 1.0) -> bool:
    if a is None or b is None:
        return a is b
    return all(abs(float(a.get(k, 0)) - float(b.get(k, 0))) <= tol for k in ("x", "y", "w", "h"))


def _marks_diff(a: list, b: list, tol: float = 1.0) -> list[str]:
    """Return human-readable differences between two mark lists."""
    diffs = []
    if len(a) != len(b):
        diffs.append(f"mark count {len(a)} -> {len(b)}")
    for i, (ma, mb) in enumerate(zip(a, b)):
        if ma.get("tag") != mb.get("tag"):
            diffs.append(f"mark {i} tag {ma.get('tag')} -> {mb.get('tag')}")
            continue
        if ma.get("text") != mb.get("text"):
            diffs.append(f"mark {i} text {ma.get('text')!r} -> {mb.get('text')!r}")
        attrs_a, attrs_b = ma.get("attrs") or {}, mb.get("attrs") or {}
        for key in sorted(set(attrs_a) | set(attrs_b)):
            if attrs_a.get(key) != attrs_b.get(key):
                diffs.append(f"mark {i} ({ma.get('tag')}) attr {key}: {attrs_a.get(key)!r} -> {attrs_b.get(key)!r}")
        if not _rect_close(ma.get("rect"), mb.get("rect"), tol):
            diffs.append(f"mark {i} ({ma.get('tag')}) rect moved {ma.get('rect')} -> {mb.get('rect')}")
        if len(diffs) >= 8:
            diffs.append("...")
            break
    return diffs


def visual_changes(before: dict, after: dict) -> dict:
    """Compare the visible SVG, text and rects between two snapshots."""
    sb, sa = before.get("visibleSvg") or [], after.get("visibleSvg") or []
    html_changed = [s.get("html") for s in sb] != [s.get("html") for s in sa]
    text_changed = before.get("visibleText", {}).get("svg") != after.get("visibleText", {}).get("svg")
    readouts_changed = before.get("readouts") != after.get("readouts")
    svg_rect_changed = [s.get("rect") for s in sb] != [s.get("rect") for s in sa]
    beat_rect_changed = [b.get("rect") for b in before.get("beats", [])] != [b.get("rect") for b in after.get("beats", [])]
    mark_diffs = []
    for x, y in zip(sb, sa):
        mark_diffs.extend(_marks_diff(x.get("marks") or [], y.get("marks") or []))
    if len(sb) != len(sa):
        mark_diffs.append(f"visible svg count {len(sb)} -> {len(sa)}")
    card_changed = not _rect_close(before.get("card"), after.get("card"), 1.0)
    return {
        "html_changed": html_changed,
        "text_changed": text_changed,
        "readouts_changed": readouts_changed,
        "svg_rect_changed": svg_rect_changed,
        "beat_rect_changed": beat_rect_changed,
        "card_rect_changed": card_changed,
        "mark_diffs": mark_diffs[:10],
        "visual_changed": bool(html_changed or text_changed or svg_rect_changed or beat_rect_changed or card_changed or mark_diffs),
        "params_before": before.get("params"),
        "params_after": after.get("params"),
    }


def _clipping_failures(snap: dict) -> list[str]:
    c = snap.get("clipping") or {}
    scrollable = bool(c.get("cardScrollable"))
    out = []
    for key in ("horizontal", "vertical", "outsideViewport", "svgOverflow"):
        items = c.get(key) or []
        if key == "vertical" and scrollable:
            # Content below the fold of a scrollable card is reachable by
            # scrolling; reported as a warning, not a clip.
            continue
        if key == "outsideViewport" and scrollable:
            # Marks inside the card's own scroll box are not clipped by the
            # window; only content outside the card remains a failure.
            items = [it for it in items if not it.get("inCard")]
        if items:
            first = items[0]
            out.append(f"{key}: {len(items)} item(s), first={json.dumps(first, separators=(',', ':'))[:180]}")
    if c.get("cardHorizontalScroll"):
        out.append("card scrollWidth exceeds clientWidth")
    for item in c.get("scrollOverflow") or []:
        if str(item.get("overflowY", "")).lower() in ("hidden", "clip"):
            out.append(f"scrollOverflow clipped: {json.dumps(item, separators=(',', ':'))}")
    return out


def _scroll_warnings(snap: dict) -> list[str]:
    c = snap.get("clipping") or {}
    out = []
    for item in c.get("scrollOverflow") or []:
        if str(item.get("overflowY", "")).lower() not in ("hidden", "clip"):
            below = len(c.get("vertical") or [])
            outside_in_card = sum(1 for it in (c.get("outsideViewport") or []) if it.get("inCard"))
            extra = f", {outside_in_card} inside card but outside the window" if outside_in_card else ""
            out.append(f"card scrollable ({item.get('clientHeight')}px visible / {item.get('scrollHeight')}px content), {below} mark(s) below the fold{extra}")
    return out


def check_compact_pin(stage: str, snap: dict, fixture: dict, editorial: bool, lesson_width: int | None) -> list[Finding]:
    """Assert the collapsed pin itself (dense surface): header + expand button
    visible and inside the viewport, no clipping, placement pin/dock."""
    findings: list[Finding] = []
    subject = (fixture.get("input") or fixture).get("subject") or ""
    errs = list(snap.get("errors") or [])
    findings.append(Finding(f"{stage}.no_js_errors", not errs, "; ".join(map(str, errs))[:400]))
    accepted = bool(snap.get("accepted")) and not str(snap.get("status", "")).startswith("NOT ACCEPTED")
    findings.append(Finding(f"{stage}.accepted", accepted, str(snap.get("status", ""))[:300]))
    card = snap.get("card")
    if not accepted or not card:
        findings.append(Finding(f"{stage}.card_rendered", False, "no lesson card"))
        return findings
    card_ok = card["w"] >= 160 and card["h"] >= 40
    findings.append(Finding(f"{stage}.card_rendered", card_ok,
                            f"card={card} placement={snap.get('placement')} compact={snap.get('compact')}"))
    card_text = snap.get("visibleText", {}).get("card") or ""
    header_text = snap.get("headerText") or ""
    all_text = card_text + " " + header_text
    text_ok = bool(card_text) and (not subject or subject in all_text or subject[:24] in all_text)
    findings.append(Finding(f"{stage}.text_present", text_ok,
                            f"subject={subject!r} header={header_text!r} card_text={card_text[:120]!r}"))
    problems = []
    placement = snap.get("placement")
    if placement not in ("pin", "dock"):
        problems.append(f"placement={placement!r} (expected pin or dock)")
    eb = snap.get("expandButton")
    vp = snap.get("viewport") or {}
    if not eb:
        problems.append("no .hc-lesson-expand button")
    else:
        if not eb.get("visible"):
            problems.append("expand button not visible")
        if not ((eb.get("text") or "").strip() or (eb.get("label") or "").strip()):
            problems.append("expand button has no label")
        r = eb.get("rect") or {}
        if r.get("w", 0) <= 0 or r.get("h", 0) <= 0:
            problems.append("expand button has zero size")
        else:
            if r["x"] < card["x"] - 1.5 or r["right"] > card["right"] + 1.5 or r["y"] < card["y"] - 1.5 or r["bottom"] > card["bottom"] + 1.5:
                problems.append(f"expand button outside card {r}")
            if r["x"] < -1.5 or r["y"] < -1.5 or r["right"] > vp.get("width", 0) + 1.5 or r["bottom"] > vp.get("height", 0) + 1.5:
                problems.append(f"expand button outside viewport {r}")
    clip_fail = _clipping_failures(snap)
    if clip_fail:
        problems.append(" | ".join(clip_fail))
    findings.append(Finding(f"{stage}.compact_pin", not problems, "; ".join(problems)[:400]))
    editorial_ok = bool(snap.get("editorial")) == bool(editorial) and bool(snap.get("editorialAttr")) == bool(editorial)
    findings.append(Finding(f"{stage}.editorial_flag", editorial_ok,
                            f"snapshot.editorial={snap.get('editorial')} data-editorial={snap.get('editorialAttr')} expected={bool(editorial)}"))
    return findings


def _rel_rect(rect: dict | None, origin: dict | None) -> dict | None:
    if rect is None or origin is None:
        return None
    return {
        "x": round(float(rect.get("x", 0)) - float(origin.get("x", 0)), 2),
        "y": round(float(rect.get("y", 0)) - float(origin.get("y", 0)), 2),
        "w": rect.get("w"), "h": rect.get("h"),
    }


def _geom_close(a: dict | None, b: dict | None, tol: float = 1.0) -> bool:
    if a is None or b is None:
        return a is b
    return all(abs(float(a.get(k, 0)) - float(b.get(k, 0))) <= tol for k in ("x", "y", "w", "h"))


def _content_geometry(snap: dict) -> list[dict]:
    """Mark/beat geometry relative to the card origin, in DOM order."""
    origin = snap.get("card")
    out = []
    for s in snap.get("visibleSvg") or []:
        out.append({
            "kind": "svg", "beatId": s.get("beatId"), "rect": _rel_rect(s.get("rect"), origin),
            "marks": [{"tag": m.get("tag"), "text": m.get("text"), "rect": _rel_rect(m.get("rect"), origin)}
                      for m in (s.get("marks") or [])],
        })
    for b in snap.get("beats") or []:
        if not b.get("visible"):
            continue
        out.append({
            "kind": "beat", "id": b.get("id"), "rect": _rel_rect(b.get("rect"), origin),
            "visual": _rel_rect(b.get("visual"), origin), "controls": _rel_rect(b.get("controls"), origin),
        })
    return out


def _geometry_diff(a: list[dict], b: list[dict], tol: float = 1.0) -> list[str]:
    diffs = []
    if len(a) != len(b):
        diffs.append(f"element count {len(a)} -> {len(b)}")
    for i, (ea, eb) in enumerate(zip(a, b)):
        if ea.get("kind") != eb.get("kind") or ea.get("beatId") != eb.get("beatId") or ea.get("id") != eb.get("id"):
            diffs.append(f"element {i} identity {ea.get('kind')}/{ea.get('beatId')}/{ea.get('id')} -> {eb.get('kind')}/{eb.get('beatId')}/{eb.get('id')}")
            continue
        for key in ("rect", "visual", "controls"):
            if key in ea or key in eb:
                if not _geom_close(ea.get(key), eb.get(key), tol):
                    diffs.append(f"element {i} {key} rel {ea.get(key)} -> {eb.get(key)}")
        ma, mb = ea.get("marks"), eb.get("marks")
        if ma is not None or mb is not None:
            if len(ma or []) != len(mb or []):
                diffs.append(f"element {i} mark count {len(ma or [])} -> {len(mb or [])}")
            for j, (x, y) in enumerate(zip(ma or [], mb or [])):
                if x.get("tag") != y.get("tag") or x.get("text") != y.get("text"):
                    diffs.append(f"element {i} mark {j} {x.get('tag')}/{x.get('text')!r} -> {y.get('tag')}/{y.get('text')!r}")
                elif not _geom_close(x.get("rect"), y.get("rect"), tol):
                    diffs.append(f"element {i} mark {j} ({x.get('tag')}) rel rect {x.get('rect')} -> {y.get('rect')}")
        if len(diffs) >= 8:
            diffs.append("...")
            break
    return diffs


def return_comparison(opening: dict, ret: dict) -> dict:
    """Compare return-to-start against opening.

    Content (params, SVG markup, visible text, relative mark/beat geometry)
    must match.  The card frame may legitimately differ: the runtime keeps a
    stable ink footprint after visiting a taller beat, which shifts absolute
    rects but not what is drawn.
    """
    params_same = opening.get("params") == ret.get("params")
    same_svg = [s.get("html") for s in (opening.get("visibleSvg") or [])] == [s.get("html") for s in (ret.get("visibleSvg") or [])]
    same_text = ((opening.get("visibleText") or {}).get("card") == (ret.get("visibleText") or {}).get("card")
                 and (opening.get("visibleText") or {}).get("svg") == (ret.get("visibleText") or {}).get("svg"))
    geom_diffs = _geometry_diff(_content_geometry(opening), _content_geometry(ret))
    geometry_same = not geom_diffs
    co, cr = opening.get("card") or {}, ret.get("card") or {}
    frame_same = _geom_close(co, cr, 1.0)
    abs_svg_same = all(_geom_close(a.get("rect"), b.get("rect"), 1.0)
                       for a, b in zip(opening.get("visibleSvg") or [], ret.get("visibleSvg") or []))
    abs_beats_same = len(opening.get("beats") or []) == len(ret.get("beats") or []) and all(
        _geom_close(a.get("rect"), b.get("rect"), 1.0) and _geom_close(a.get("visual"), b.get("visual"), 1.0)
        and _geom_close(a.get("controls"), b.get("controls"), 1.0)
        for a, b in zip(opening.get("beats") or [], ret.get("beats") or [])
    )
    absolute_rects_same = frame_same and abs_svg_same and abs_beats_same
    return {
        "params_same": params_same,
        "svg_same": same_svg,
        "text_same": same_text,
        "geometry_same": geometry_same,
        "geom_diffs": geom_diffs[:8],
        "frame_same": frame_same,
        "absolute_rects_same": absolute_rects_same,
        "card_before": co,
        "card_after": cr,
        "card_height_delta": round(float(cr.get("h", 0)) - float(co.get("h", 0)), 2),
    }


def check_stage(stage: str, snap: dict, fixture: dict, editorial: bool, lesson_width: int | None) -> list[Finding]:
    findings: list[Finding] = []
    subject = (fixture.get("input") or fixture).get("subject") or ""
    # 1. JS errors
    errs = list(snap.get("errors") or [])
    findings.append(Finding(f"{stage}.no_js_errors", not errs, "; ".join(map(str, errs))[:400]))
    # 2. Accepted by contract/runtime
    accepted = bool(snap.get("accepted")) and not str(snap.get("status", "")).startswith("NOT ACCEPTED")
    findings.append(Finding(f"{stage}.accepted", accepted, str(snap.get("status", ""))[:300]))
    card = snap.get("card")
    if not accepted or not card:
        findings.append(Finding(f"{stage}.card_rendered", False, "no lesson card"))
        return findings
    # 3. Card rendered with a sane size
    card_ok = card["w"] >= 160 and card["h"] >= 40
    findings.append(Finding(f"{stage}.card_rendered", card_ok,
                            f"card={card} placement={snap.get('placement')} ink={snap.get('ink')} compact={snap.get('compact')}"))
    # 4. Visible SVG present
    svgs = snap.get("visibleSvg") or []
    mark_count = sum(len(s.get("marks") or []) for s in svgs)
    svg_ok = len(svgs) >= 1 and mark_count >= 1 and all((s.get("rect") or {}).get("w", 0) > 0 for s in svgs)
    findings.append(Finding(f"{stage}.svg_present", svg_ok,
                            f"svgs={len(svgs)} marks={mark_count} texts={len(snap.get('visibleText', {}).get('svg') or [])}"))
    # 5. Visible text present (subject in the card)
    card_text = snap.get("visibleText", {}).get("card") or ""
    header_text = snap.get("headerText") or ""
    all_text = card_text + " " + header_text
    text_ok = bool(card_text) and (not subject or subject in all_text or subject[:24] in all_text)
    findings.append(Finding(f"{stage}.text_present", text_ok,
                            f"subject={subject!r} header={header_text!r} card_text={card_text[:120]!r}"))
    # 6. No clipped essential marks
    clip_fail = _clipping_failures(snap)
    findings.append(Finding(f"{stage}.no_clipping", not clip_fail, " | ".join(clip_fail)[:500]))
    for wmsg in _scroll_warnings(snap):
        findings.append(Finding(f"{stage}.scroll_note", True, wmsg, severity="warn"))
    # 7. Controls accessible (every rendered control has a prompt/name; visible controls sit inside the card)
    ctrl_problems = []
    below_fold = []
    controls = snap.get("controls") or []
    for c in controls:
        if not (c.get("prompt") or "").strip():
            ctrl_problems.append(f"{c.get('interactionId')}: empty prompt")
        for b in c.get("buttons") or []:
            if not ((b.get("text") or "").strip() or (b.get("label") or "").strip()):
                ctrl_problems.append(f"{c.get('interactionId')}: unnamed button")
        for inp in c.get("inputs") or []:
            if not (inp.get("label") or "").strip():
                ctrl_problems.append(f"{c.get('interactionId')}: input without aria-label")
        if c.get("visible"):
            r = c.get("rect") or {}
            if r.get("w", 0) <= 0 or r.get("h", 0) <= 0:
                ctrl_problems.append(f"{c.get('interactionId')}: control has zero size")
            elif r.get("x", 0) < card["x"] - 1.5 or r.get("right", 0) > card["right"] + 1.5:
                ctrl_problems.append(f"{c.get('interactionId')}: control outside card horizontally {r}")
            elif r.get("y", 0) < card["y"] - 1.5 or r.get("bottom", 0) > card["bottom"] + 1.5:
                if (snap.get("clipping") or {}).get("cardScrollable"):
                    below_fold.append(f"{c.get('interactionId')}: control below fold in scrollable card {r}")
                else:
                    ctrl_problems.append(f"{c.get('interactionId')}: control outside card vertically {r}")
    findings.append(Finding(f"{stage}.controls_accessible", not ctrl_problems, " | ".join(ctrl_problems)[:400]))
    for msg in below_fold:
        findings.append(Finding(f"{stage}.control_below_fold", True, msg, severity="warn"))
    # 8. Lesson width respected
    if lesson_width:
        col = snap.get("viewport", {}).get("lessonColumn", {}).get("w", 0)
        width_ok = card["w"] <= lesson_width + 1.5 and card["right"] <= col + 1.5
        findings.append(Finding(f"{stage}.width_respected", width_ok,
                                f"card.w={card['w']} limit={lesson_width} card.right={card['right']} column={col}"))
    # 9. Editorial flag honored
    editorial_ok = bool(snap.get("editorial")) == bool(editorial) and bool(snap.get("editorialAttr")) == bool(editorial)
    findings.append(Finding(f"{stage}.editorial_flag", editorial_ok,
                            f"snapshot.editorial={snap.get('editorial')} data-editorial={snap.get('editorialAttr')} expected={bool(editorial)}"))
    return findings


def _snapshot_summary(snap: dict) -> dict:
    c = snap.get("clipping") or {}
    return {
        "stage": snap.get("stage"),
        "accepted": snap.get("accepted"),
        "status": snap.get("status"),
        "stepId": snap.get("stepId"),
        "stepIndex": snap.get("stepIndex"),
        "params": snap.get("params"),
        "placement": snap.get("placement"),
        "ink": snap.get("ink"),
        "compact": snap.get("compact"),
        "expandButton": snap.get("expandButton"),
        "card": snap.get("card"),
        "svgs": len(snap.get("visibleSvg") or []),
        "marks": sum(len(s.get("marks") or []) for s in (snap.get("visibleSvg") or [])),
        "svgTexts": (snap.get("visibleText") or {}).get("svg"),
        "readouts": snap.get("readouts"),
        "visualKinds": snap.get("visualKinds"),
        "svgStructureHash": snap.get("svgStructureHash"),
        "hasAha": snap.get("hasAha"),
        "hasPredict": snap.get("hasPredict"),
        "hasDepthSwitch": snap.get("hasDepthSwitch"),
        "illustrationLoaded": snap.get("illustrationLoaded"),
        "illustrationPlaceholder": snap.get("illustrationPlaceholder"),
        "clipping": {k: (len(v) if isinstance(v, list) else v) for k, v in c.items()},
        "clippingDetail": {k: v[:4] for k, v in c.items() if isinstance(v, list) and v},
        "errors": snap.get("errors"),
    }


def run_generic_checks(meta: dict, trace: list[dict], fixture: dict, editorial: bool,
                       lesson_width: int | None, actions: list[dict]) -> list[Finding]:
    findings: list[Finding] = []
    if not trace:
        return [Finding("trace.present", False, "no snapshots recorded")]
    stages = [s.get("stage") for s in trace]
    by_stage = {}
    for s in trace:
        by_stage.setdefault(s.get("stage"), s)
    opening = by_stage.get("opening")
    compact_opening = bool(opening and opening.get("compact"))
    if compact_opening:
        # Dense surface: the solver legitimately returns a compact pin.  Check
        # the pin itself, then check the expanded panel the probe opened.
        findings.extend(check_compact_pin("opening", opening, fixture, editorial, lesson_width))
        expanded = by_stage.get("expand")
        if expanded is None:
            findings.append(Finding("compact.expansion_works", False, f"no 'expand' snapshot recorded (stages={stages})"))
        else:
            exp_ok = (not expanded.get("compact")) and bool(expanded.get("card"))
            findings.append(Finding("compact.expansion_works", exp_ok,
                                    f"compact={expanded.get('compact')} placement={expanded.get('placement')} card={expanded.get('card')}"))
        for snap in trace:
            if snap.get("stage") == "opening":
                continue
            findings.extend(check_stage(str(snap.get("stage")), snap, fixture, editorial, lesson_width))
    else:
        for snap in trace:
            findings.extend(check_stage(str(snap.get("stage")), snap, fixture, editorial, lesson_width))
    if opening is not None:
        findings.append(Finding("opening.starts_at_step_0", opening.get("stepIndex") == 0,
                                f"stepIndex={opening.get('stepIndex')} stepId={opening.get('stepId')}"))
    if actions:
        before = by_stage.get("focus")
        after = by_stage.get("change")
        ret = by_stage.get("return")
        if before is None or after is None:
            findings.append(Finding("flow.stages_recorded", False, f"stages={stages}"))
        else:
            target = meta.get("target") or {}
            bi = target.get("beatIndex")
            focused_ok = before.get("stepIndex") == bi
            findings.append(Finding("before_input.focused_step", focused_ok,
                                    f"expected beatIndex={bi} ({target.get('beatId')}) got stepIndex={before.get('stepIndex')} stepId={before.get('stepId')}"))
            # The control must be visible at the focused step.
            ctrl = next((c for c in before.get("controls") or [] if c.get("interactionId") == target.get("id")), None)
            findings.append(Finding("before_input.control_visible", bool(ctrl and ctrl.get("visible")),
                                    f"control={target.get('id')} found={bool(ctrl)} visible={ctrl.get('visible') if ctrl else None}"))
            # After input: params changed and visible SVG/text/rects changed together.
            change = meta.get("change") or {}
            param = target.get("param")
            param_changed = True
            if param is not None and target.get("kind") in ("drag", "value"):
                param_changed = before.get("params", {}).get(param) != after.get("params", {}).get(param)
            findings.append(Finding("after_input.param_changed", param_changed,
                                    f"{param}: {before.get('params', {}).get(param)!r} -> {after.get('params', {}).get(param)!r} ({meta.get('description')})"))
            vc = visual_changes(before, after)
            findings.append(Finding("after_input.visible_changed", vc["visual_changed"],
                                    json.dumps({k: vc[k] for k in ("html_changed", "text_changed", "svg_rect_changed", "beat_rect_changed", "card_rect_changed", "readouts_changed", "mark_diffs")}, separators=(",", ":"))[:500]))
            if not vc["visual_changed"] and vc["readouts_changed"]:
                findings.append(Finding("after_input.not_number_only", False,
                                        "only readout numbers changed; visible SVG/text/rects are identical"))
            if ret is not None:
                findings.append(Finding("return_to_start.step_0", ret.get("stepIndex") == 0,
                                        f"stepIndex={ret.get('stepIndex')} stepId={ret.get('stepId')}"))
                # On a dense compact pin the usable baseline is the expanded
                # panel the probe opened, not the collapsed pin.
                baseline = by_stage.get("expand") if compact_opening else opening
                rcmp = return_comparison(baseline, ret)
                content_ok = rcmp["params_same"] and rcmp["svg_same"] and rcmp["text_same"] and rcmp["geometry_same"]
                detail = json.dumps({
                    "params_same": rcmp["params_same"], "svg_same": rcmp["svg_same"],
                    "text_same": rcmp["text_same"], "geometry_same": rcmp["geometry_same"],
                    "frame_same": rcmp["frame_same"], "absolute_rects_same": rcmp["absolute_rects_same"],
                    "card_height_delta": rcmp["card_height_delta"], "geom_diffs": rcmp["geom_diffs"][:4],
                }, separators=(",", ":"))
                findings.append(Finding("return_to_start.matches_opening", content_ok, detail[:500]))
                if content_ok and not rcmp["absolute_rects_same"]:
                    # Stable ink footprint: a taller beat was visited, so the
                    # card stays larger on return.  Content is identical.
                    findings.append(Finding("return_to_start.frame_changed", True,
                                            f"content matches; card {rcmp['card_before']} -> {rcmp['card_after']} "
                                            f"(height delta {rcmp['card_height_delta']}px)",
                                            severity="warn"))
                elif content_ok and abs(rcmp["card_height_delta"]) > 1.0:
                    findings.append(Finding("return_to_start.card_height_delta", True,
                                            f"card height changed by {rcmp['card_height_delta']}px after return (visible content matches)",
                                            severity="warn"))
    # Per-fixture extension point
    hook = CHECKS.get(meta.get("name", ""))
    if hook:
        try:
            findings.extend(hook(meta, trace))
        except Exception as e:  # a broken hook is a failure, never a crash
            findings.append(Finding(f"custom.{meta.get('name')}", False, f"hook raised {e}: {traceback.format_exc()[-300:]}"))
    return findings


# --------------------------------------------------------------------------
# Running a case
# --------------------------------------------------------------------------

@dataclass
class CaseSpec:
    fixture: FixtureCase
    surface: str = "dark"
    width: int | None = None
    editorial: bool = False
    viewport: tuple[int, int] = DEFAULT_VIEWPORT
    shots_dir: str | None = None
    include_trace: bool = False

    @property
    def label(self) -> str:
        bits = [self.fixture.name, self.surface, f"w{self.width or 'auto'}", "editorial" if self.editorial else "default"]
        return "-".join(bits)


def build_url(server: ReplayServer, spec: CaseSpec) -> tuple[str, FixtureCase]:
    fx = spec.fixture
    if fx.source == "http":
        path = "lesson_replay.html"
    else:
        path = server.inject_fixture(fx.name, fx.fixture)
    params = {
        "fixture": fx.name,
        "surface": spec.surface,
        "motion": "0",
        "width": str(spec.width) if spec.width else None,
        "editorial": "1" if spec.editorial else None,
    }
    return server.url(path, params), fx


def execute_case(engine, server: ReplayServer, spec: CaseSpec, timeout: float = 30.0) -> dict:
    started = time.monotonic()
    url, fx = build_url(server, spec)
    actions, meta = plan_actions(fx.fixture)
    meta["name"] = fx.name
    try:
        rel_path = fx.path.resolve().relative_to(REPO_ROOT) if fx.path else None
    except ValueError:
        rel_path = None
    result = {
        "label": spec.label,
        "fixture": fx.name,
        "source": fx.source,
        "fixture_path": str(rel_path) if rel_path else (str(fx.path) if fx.path else None),
        "surface": spec.surface,
        "width": spec.width,
        "editorial": spec.editorial,
        "actions": actions,
        "action_description": meta.get("description"),
    }
    try:
        run = engine.run_case(
            url, actions,
            width=spec.viewport[0], height=spec.viewport[1],
            timeout=timeout, shots_dir=spec.shots_dir,
            shot_prefix=spec.label, budget_ms=4000,
        )
    except EngineError as e:
        # Browser/engine failure is not a product failure; reported separately.
        result.update({"pass": False, "engine_error": True, "engine": getattr(engine, "name", "?"),
                       "engine_error_detail": str(e),
                       "findings": [Finding("engine.run", False, str(e)).as_dict()],
                       "stages": [], "duration_s": round(time.monotonic() - started, 2)})
        return result
    trace = run.get("trace") or []
    findings = run_generic_checks(meta, trace, fx.fixture, spec.editorial, spec.width, actions)
    top_errors = run.get("errors") or []
    if top_errors:
        findings.append(Finding("engine.page_errors", False, "; ".join(map(str, top_errors))[:400]))
    failed = [f for f in findings if not f.ok and f.severity == "fail"]
    result.update({
        "engine": run.get("engine"),
        "engine_error": False,
        "chrome_attempts": run.get("attempts"),
        "pass": not failed,
        "stages": [s.get("stage") for s in trace],
        "stage_summaries": [_snapshot_summary(s) for s in trace],
        "findings": [f.as_dict() for f in findings],
        "failed_count": len(failed),
        "warnings": [f.as_dict() for f in findings if f.severity == "warn"],
        "screenshots": run.get("screenshots") or [],
        "duration_s": round(time.monotonic() - started, 2),
    })
    if spec.include_trace:
        result["trace"] = trace
    return result


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Deterministic browser replay checks for lesson fixtures.")
    ap.add_argument("--fixture", action="append", default=[], help="fixture name or path (repeatable)")
    ap.add_argument("--fixture-file", action="append", default=[], help="saved lesson JSON to inject (repeatable)")
    ap.add_argument("--editorial", action="store_true", help="render with Editorial on")
    ap.add_argument("--engine", choices=["auto", "webkit", "chrome"], default="auto")
    ap.add_argument("--surface", choices=SURFACES, default="dark")
    ap.add_argument("--width", type=int, default=None, help="lesson width in px (e.g. 320 or 448)")
    ap.add_argument("--viewport", default=f"{DEFAULT_VIEWPORT[0]}x{DEFAULT_VIEWPORT[1]}", help="browser window WxH")
    ap.add_argument("--json", dest="json_out", default=None, help="write JSON results to this path")
    ap.add_argument("--shots", default=None, help="directory for per-stage screenshots")
    ap.add_argument("--originals", action="store_true",
                    help="use the raw render-review captures instead of fixtures/canvas/lesson/review/ fixed copies")
    ap.add_argument("--all", action="store_true", help="run all 18 review cases (default + Editorial, dark, 448)")
    ap.add_argument("--showcase", action="store_true",
                    help="run all 6 showcase cases across Editorial light and dark surfaces (default width 448)")
    ap.add_argument("--matrix", action="store_true", help="run all 18 cases x surfaces x widths x editorial")
    ap.add_argument("--quick", action="store_true", help="with --matrix: dark surface, both widths, both modes (72 cells)")
    ap.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1), help="parallel cases (chrome only)")
    ap.add_argument("--timeout", type=float, default=30.0, help="per-case browser timeout in seconds")
    ap.add_argument("--include-trace", action="store_true", help="embed full snapshots in JSON output")
    ap.add_argument("--list", action="store_true", help="list the 18 review cases and exit")
    return ap.parse_args(argv)


def build_specs(args) -> list[CaseSpec]:
    try:
        vw, vh = (int(x) for x in args.viewport.lower().split("x"))
    except Exception:
        raise SystemExit("--viewport must look like 1440x900")
    specs: list[CaseSpec] = []
    if args.list:
        return []
    if args.showcase:
        for fx in showcase_fixture_cases():
            for surface in ("light", "dark"):
                specs.append(CaseSpec(fx, surface=surface, width=args.width or 448, editorial=True,
                                      viewport=(vw, vh), shots_dir=args.shots,
                                      include_trace=args.include_trace))
        return specs
    if args.matrix or args.all:
        cases = all_fixture_cases(originals=args.originals)
        if args.matrix:
            surfaces = ["dark"] if args.quick else SURFACES
            widths = WIDTHS
            modes = [False, True]
        else:
            surfaces = [args.surface]
            widths = [args.width or 448]
            modes = [False, True]
        for fx in cases:
            for surface in surfaces:
                for width in widths:
                    for editorial in modes:
                        specs.append(CaseSpec(fx, surface=surface, width=width, editorial=editorial,
                                              viewport=(vw, vh), shots_dir=args.shots,
                                              include_trace=args.include_trace))
        return specs
    if not args.fixture and not args.fixture_file:
        raise SystemExit("provide --fixture, --fixture-file, --showcase, --all or --matrix (or --list)")
    for name in args.fixture:
        specs.append(CaseSpec(resolve_fixture(name, originals=args.originals), surface=args.surface, width=args.width,
                              editorial=args.editorial, viewport=(vw, vh), shots_dir=args.shots,
                              include_trace=args.include_trace))
    for path in args.fixture_file:
        fx = resolve_fixture(path)
        fx.source = "injected"
        specs.append(CaseSpec(fx, surface=args.surface, width=args.width,
                              editorial=args.editorial, viewport=(vw, vh), shots_dir=args.shots,
                              include_trace=args.include_trace))
    return specs


def _bucket(rows: list[dict]) -> dict:
    engine_errors = [r for r in rows if r.get("engine_error")]
    failed = [r for r in rows if not r["pass"] and not r.get("engine_error")]
    return {
        "total": len(rows),
        "passed": len(rows) - len(engine_errors) - len(failed),
        "failed": len(failed),
        "engine_errors": len(engine_errors),
    }


def build_summary(results: list[dict], engine_name: str, note: str, duration: float,
                  originals: bool = False) -> dict:
    engine_errors = [r for r in results if r.get("engine_error")]
    failed = [r for r in results if not r["pass"] and not r.get("engine_error")]
    surfaces = sorted({r.get("surface", "?") for r in results})
    by_mode = {
        "default": _bucket([r for r in results if not r.get("editorial")]),
        "editorial": _bucket([r for r in results if r.get("editorial")]),
    }
    by_surface = {s: _bucket([r for r in results if r.get("surface") == s]) for s in surfaces}
    by_mode_surface = {
        mode: {s: _bucket([r for r in results if bool(r.get("editorial")) == (mode == "editorial") and r.get("surface") == s])
               for s in surfaces}
        for mode in ("default", "editorial")
    }
    fixture_sources = {}
    for r in results:
        fixture_sources.setdefault(r.get("fixture"), r.get("source"))
    return {
        "engine": engine_name,
        "engine_note": note,
        "duration_s": duration,
        "total": len(results),
        "passed": len(results) - len(engine_errors) - len(failed),
        "failed": len(failed),
        "engine_errors": len(engine_errors),
        "failed_labels": [r["label"] for r in failed],
        "engine_error_labels": [r["label"] for r in engine_errors],
        "by_mode": by_mode,
        "by_surface": by_surface,
        "by_mode_surface": by_mode_surface,
        "review_fixtures": {
            "mode": "originals" if originals else "fixed",
            "note": ("raw render-review captures" if originals
                     else "fixtures/canvas/lesson/review/<name>.json used when present (source 'review-fixed')"),
        },
        "fixture_sources": fixture_sources,
    }


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.list:
        print("\n".join(ALL_CASES))
        return 0
    specs = build_specs(args)
    started = time.monotonic()
    try:
        engine, note = select_engine(args.engine)
    except EngineError as e:
        print(f"[replay] engine '{args.engine}' unavailable: {e}", file=sys.stderr)
        return 2
    server = ReplayServer().start()
    results: list[dict] = []
    try:
        parallel = isinstance(engine, ChromeEngine) and args.jobs > 1 and len(specs) > 1
        if parallel:
            with ThreadPoolExecutor(max_workers=args.jobs) as pool:
                futs = {pool.submit(execute_case, engine, server, spec, args.timeout): spec for spec in specs}
                for fut in as_completed(futs):
                    res = fut.result()
                    results.append(res)
                    _print_progress(res, args, len(results), len(specs))
        else:
            for spec in specs:
                res = execute_case(engine, server, spec, args.timeout)
                results.append(res)
                _print_progress(res, args, len(results), len(specs))
    finally:
        server.stop()
        if hasattr(engine, "stop"):
            engine.stop()
    # Deterministic output order (parallel runs finish out of order).
    order = {spec.label: i for i, spec in enumerate(specs)}
    results.sort(key=lambda r: order.get(r["label"], 0))
    duration = round(time.monotonic() - started, 2)
    summary = build_summary(results, getattr(engine, "name", "?"), note, duration,
                            originals=bool(args.originals))
    out = {"summary": summary, "cases": results}
    if args.json_out:
        p = Path(args.json_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, indent=1), encoding="utf-8")
    if len(results) > 1:
        print(f"\n{summary['passed']}/{summary['total']} product cases passed in {duration}s ({note})")
        for mode in ("default", "editorial"):
            b = summary["by_mode"][mode]
            print(f"  {mode}: {b['passed']}/{b['total']} passed, {b['failed']} failed, {b['engine_errors']} engine errors")
        for surf, b in summary["by_surface"].items():
            print(f"  surface {surf}: {b['passed']}/{b['total']} passed, {b['failed']} failed, {b['engine_errors']} engine errors")
        if summary["failed_labels"]:
            print("failed: " + ", ".join(summary["failed_labels"]))
        if summary["engine_error_labels"]:
            print("engine errors: " + ", ".join(summary["engine_error_labels"]))
    return 1 if (summary["failed"] or summary["engine_errors"]) else 0


def _print_progress(res: dict, args, done: int, total: int):
    status = "PASS" if res["pass"] else "FAIL"
    if total > 1:
        print(f"[{done}/{total}] {status} {res['label']} ({res.get('duration_s', '?')}s)")
        if not res["pass"]:
            for f in res.get("findings", []):
                if not f["ok"] and f.get("severity", "fail") == "fail":
                    print(f"    - {f['check']}: {f['detail'][:240]}")
    else:
        print(f"{status} {res['label']} engine={res.get('engine')} stages={res.get('stages')} duration={res.get('duration_s')}s")
        for f in res.get("findings", []):
            mark = "ok  " if f["ok"] else ("warn" if f.get("severity") == "warn" else "FAIL")
            detail = f" — {f['detail'][:200]}" if f.get("detail") else ""
            print(f"  [{mark}] {f['check']}{detail}")
        for shot in res.get("screenshots", []):
            print(f"  shot: {shot}")


if __name__ == "__main__":
    sys.exit(main())
