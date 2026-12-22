"""Quick-explain integrity checks for Canvas v2 lessons (Hypothesis C2).

Quick Explain must only rebind a drawing when the selection's meaning
survives the change (docs/LENS_QUICK_EXPLAIN.md §1). A readout-only control,
or a partially bound control with constant flux, a rate readout or stale
opposite side labels, is never certified safe.

``refine_quick_lesson(lesson, ctx)`` is pure and deterministic. It rebinds or
repairs one osmotic particles beat only when the control credibly sets the
right-side solute count, the membrane is selective (water-only), the domain
is a legal integral 0..32 grid opening on the drawn right-solute count, and
no explicit quantitative evidence or fixed-direction caption would be
falsified. The rebuilt state keeps the left count, sets the right count to
the control parameter, splits the water total evenly (equal volumes) under a
visible assumption note, uses neutral side labels and derives direction only
(-1/0/+1) — never a rate. Otherwise the control is removed (freezing a
partially bound drawing at its opening state) while keeping honest static
information without filler. Safe bound controls, partitions and select/step
controls are left alone.

Public API: refine_quick_lesson(lesson, ctx=None) -> lesson dict;
find_unbound_controls(lesson) -> [{beat, interaction, param, kind}].
"""
import copy
import math
import re

import lesson_contract
import lesson_planner

_WATER_RE = re.compile(r"\bwater\b", re.I)
_SOLUTE_RE = re.compile(r"\b(?:solute|salt)\b", re.I)
_OSMOSIS_RE = re.compile(r"osmosis|osmotic|semi-?permeab|selective(?:ly)?\s+permeab|permeable\s+to\s+water|permeability", re.I)
_NON_SELECTIVE_RE = re.compile(r"\b(?:solid|impermeab|blocked|sealed|closed|non-?selective|unselective)\b|permeable\s+to\s+(?:solute|salt|all|everything)", re.I)
_RIGHT_SOLUTE_RE = re.compile(r"(?:solute|salt)[^.]{0,30}\bright\b|\bright\b[^.]{0,30}(?:solute|salt)", re.I)
_OTHER_QTY_RE = re.compile(r"\b(?:temperature|temp|pressure|volume|time|speed|rate|flow|flux|concentration|molarity)\b", re.I)
_ORDER_LABEL_RE = re.compile(r"\b(?:low|high|higher|lower|more|less|fewer|greater|dilute|concentrated|salty|fresh|hypotonic|hypertonic)\b", re.I)
_VERB_RE = re.compile(r"\b(?:drag|dragging|slide|sliding|slider|adjust|adjusting|set|sets|setting|change|changes|changing|move|moves|moving|watch|try|trying)\b", re.I)
_DIRECTION_RE = re.compile(r"\b(?:moves?|flows?|crosses?|shifts?|goes?|travels?|rushes?|pumps?)\b[^.;]{0,40}?\b(?:right|left)\b", re.I)
_RATE_RE = re.compile(r"\b(?:measured|per second|per minute|per hour|units?/s|mol/s|mL/s|at a rate|rate of)\b", re.I)
_RATE_READOUT_RE = re.compile(r"\b(?:flow|rate|flux|speed|per second|per minute)\b", re.I)
_NUMBER_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:solute|salt|particles?|ions?|molecules?|water)\b"
    r"|\b(?:solute|salt|particles?|ions?|molecules?|flow|flux|rate)\b[^.;]{0,24}?\b\d+(?:\.\d+)?\b"
    r"|\b\d+(?:\.\d+)?\b[^.;]{0,24}?\b(?:flow|flux|rate|per second|per minute)\b"
    r"|\b(?:left|right)\b[^.;]{0,16}?\b\d+\b|\b\d+\b[^.;]{0,16}?\b(?:left|right)\b", re.I)
_SENT_RE = re.compile(r"(?<=[.!?])\s+")
_NEUTRAL_LABELS = ("left compartment", "right compartment")
_FLUX_LABEL = "net water movement"
_ASSUMPTION_NOTE = "Illustrative counts. Equal volumes and pressure. Only water can cross."
_PROMPT = {
    "drag": "Drag the right solute count to see the drawing change direction.",
    "value": "Choose the right solute count to see the drawing change direction.",
}
_MAX_COUNT = 32.0  # the runtime clamps rendered particles to 0..32


def _num(v): return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
def _is_int(v): return _num(v) and abs(v - round(v)) <= 1e-9
def _fmt(v): return lesson_planner._fmt_num(v)
def _unsafe_claim(t): return bool(_DIRECTION_RE.search(t) or _RATE_RE.search(t) or _NUMBER_RE.search(t))
def _beats(lesson): return [(i, b) for i, b in enumerate((lesson or {}).get("beats") or []) if isinstance(b, dict)]
def _elements(lesson): return [e for _, b in _beats(lesson) for e in b.get("elements") or [] if isinstance(e, dict)]
def _uses(lesson, param): return any(lesson_planner._element_mentions_param(e, param) for e in _elements(lesson))


def _controls(lesson):
    for i, beat in _beats(lesson):
        inter = beat.get("interaction")
        param = inter.get("param") if isinstance(inter, dict) else None
        if isinstance(inter, dict) and inter.get("kind") in ("drag", "value") and isinstance(param, str) and param:
            yield i, beat, inter, param


def _eval(expr, param=None, value=0.0):
    if not isinstance(expr, str) or not expr.strip():
        return None
    res = lesson_contract.compile_expr(expr, set() if param is None else {param})
    if not res["ok"]:
        return None
    return lesson_contract.eval_expr_safe(res["ast"], {} if param is None else {param: float(value)})


def _snap(value, lo, hi, step):
    k = min(max(math.floor((value - lo) / step + 0.5), 0), max(0, int(math.floor((hi - lo) / step + 1e-9))))
    return round(lo + k * step, 12)


def _domain(inter, strict=True):
    """(reachable values, opening value); strict requires a legal integral
    0..32 grid, non-strict only computes the runtime opening value."""
    kind = inter.get("kind")
    if kind == "value" and isinstance(inter.get("options"), list) and inter["options"]:
        vals = [o.get("value") if isinstance(o, dict) else o for o in inter["options"]]
        if not strict:
            return None, (float(vals[0]) if _num(vals[0]) else None)
        if not all(_is_int(v) and 0 <= v <= _MAX_COUNT for v in vals):
            return None
        return [int(round(v)) for v in vals], int(round(vals[0]))
    src = inter if kind == "drag" else (inter.get("input") if kind == "value" else None)
    if not isinstance(src, dict):
        return None
    lo, hi, step = src.get("min"), src.get("max"), src.get("step", 1 if kind == "value" else None)
    start = src.get("start") if kind == "drag" else lo
    if not all(_num(x) for x in (lo, hi, step)) or not (lo < hi and step > 0):
        return None
    if not strict:
        return None, _snap(start if _num(start) else (lo + hi) / 2.0, lo, hi, step)
    if not (0 <= lo < hi <= _MAX_COUNT and step >= 1 and all(_is_int(x) for x in (lo, hi, step))):
        return None
    lo, hi, step = int(round(lo)), int(round(hi)), int(round(step))
    if start is not None and (not _num(start) or abs(_snap(start, lo, hi, step) - start) > 1e-9):
        return None
    init = int(round(_snap(start if _num(start) else (lo + hi) / 2.0, lo, hi, step)))
    return (list(range(lo, hi + 1, step)), init) if (init - lo) % step == 0 else None


def _right_solute_control(inter, param):
    prompt = inter.get("prompt") or ""
    if _OTHER_QTY_RE.search(prompt):
        return False
    if _RIGHT_SOLUTE_RE.search(prompt):
        return True
    return any(isinstance(r, dict) and lesson_planner._mentions_param(r.get("expr"), param)
               and _RIGHT_SOLUTE_RE.search(r.get("label") or "") for r in inter.get("readouts") or [])


def _evidence_text(beat, ctx):
    parts = [beat.get("caption") or ""] + [e.get("text") or "" for e in beat.get("elements") or []
                                           if isinstance(e, dict) and e.get("t") in ("text", "note")]
    if isinstance(ctx, dict):
        try:
            parts.append(lesson_planner.selection_text(ctx) or "")
        except Exception:
            pass
        sel = ctx.get("selection")
        if isinstance(sel, dict):
            parts.append(sel.get("prompt") or "")
    return " ".join(parts)


def _osmosis_parts(beat, lesson, check_membrane=True):
    particles = [e for e in beat.get("elements") or [] if isinstance(e, dict) and e.get("t") == "particles"]
    if len(particles) != 1:
        return None
    pe = particles[0]
    comps, membrane, species = pe.get("compartments"), pe.get("membrane"), pe.get("species")
    if not (isinstance(comps, list) and len(comps) == 2 and isinstance(species, list) and len(species) == 2):
        return None
    if check_membrane and (not isinstance(membrane, dict) or membrane.get("style", "selective") != "selective"
                           or _NON_SELECTIVE_RE.search(membrane.get("label") or "")):
        return None
    water = [s for s in species if isinstance(s, dict) and s.get("crosses") is True]
    solute = [s for s in species if isinstance(s, dict) and s.get("crosses") is False]
    if len(water) != 1 or len(solute) != 1:
        return None
    water, solute = water[0], solute[0]
    if not (_WATER_RE.search(water.get("label") or "") and _SOLUTE_RE.search(solute.get("label") or "")):
        return None
    visible = " ".join([beat.get("caption") or "", membrane.get("label") or "" if isinstance(membrane, dict) else "",
                        " ".join(c.get("label") or "" for c in comps if isinstance(c, dict)),
                        (lesson or {}).get("subject") or ""])
    if not _OSMOSIS_RE.search(visible):
        return None
    return {"pe": pe, "comps": comps, "water": water, "solute": solute}


def _probe(beat, lesson, check_membrane=True):
    parts, inter = _osmosis_parts(beat, lesson, check_membrane), beat.get("interaction")
    if parts is None or not isinstance(inter, dict) or inter.get("kind") not in ("drag", "value"):
        return None
    param = inter.get("param")
    if not isinstance(param, str) or not lesson_contract._ID_RE.fullmatch(param) \
            or not _right_solute_control(inter, param):
        return None
    domain = _domain(inter)
    counts = parts["solute"].get("counts")
    left = _eval(counts[0]) if isinstance(counts, list) and len(counts) == 2 else None
    left = int(round(left)) if left is not None and _is_int(left) and 0 <= left <= _MAX_COUNT else None
    return {"parts": parts, "inter": inter, "param": param, "domain": domain,
            "values": domain[0] if domain else None, "initial": domain[1] if domain else None,
            "counts": counts, "left": left}


def _schematic(beat, lesson, ctx=None, for_rebind=False):
    info = _probe(beat, lesson)
    if info is None or info["domain"] is None or info["left"] is None:
        return None
    param, initial, counts = info["param"], info["initial"], info["counts"]
    at_start = _eval(counts[1], param, initial)
    if at_start is None or abs(at_start - initial) > 1e-9:
        return None  # opening the control must not change the drawn count
    wcounts = info["parts"]["water"].get("counts")
    if not (isinstance(wcounts, list) and len(wcounts) == 2):
        return None
    w0, w1 = _eval(wcounts[0]), _eval(wcounts[1])
    if w0 is None or w1 is None or any(not _is_int(w) or not (0 <= w <= _MAX_COUNT) for w in (w0, w1)):
        return None
    total = int(round(w0 + w1))
    if total < 2 or total > 2 * _MAX_COUNT:
        return None
    if for_rebind and (_NUMBER_RE.search(_evidence_text(beat, ctx)) or _unsafe_claim(beat.get("caption") or "")):
        return None  # never overwrite explicit numbers or keep a fixed direction/rate
    return dict(info, w0=w0, w1=w1, total=total)


def _partial_unsafe(beat, lesson):
    info = _probe(beat, lesson, check_membrane=False)
    if info is None or not lesson_planner._element_mentions_param(info["parts"]["pe"], info["param"]):
        return False
    if info["domain"] is None or info["left"] is None:
        return True
    param, initial, values, left, counts = (info["param"], info["initial"], info["values"],
                                            info["left"], info["counts"])
    if not lesson_planner._mentions_param(counts[1], param) \
            or _eval(counts[1], param, initial) != float(initial):
        return True
    flux = info["parts"]["pe"].get("flux")
    if not isinstance(flux, dict) or not lesson_planner._mentions_param(flux.get("expr"), param):
        return True  # constant flux while the drawing reverses
    for v in values:
        if _eval(counts[1], param, v) != v:
            return True
        fv = _eval(flux.get("expr"), param, v)
        sign = 0 if fv is not None and abs(fv) < 1e-6 else (1 if fv and fv > 0 else -1)
        if fv is None or sign != (1 if v > left else (-1 if v < left else 0)):
            return True
    if min(values) < left and any(_ORDER_LABEL_RE.search(c.get("label") or "")
                                  for c in info["parts"]["comps"] if isinstance(c, dict)):
        return True
    return any(isinstance(r, dict) and _RATE_READOUT_RE.search(r.get("label") or "")
               for r in info["inter"].get("readouts") or [])


def _rebuild(beat, lesson, ctx):
    info = _schematic(beat, lesson, ctx, for_rebind=True)
    if info is None:
        return None
    pe, comps, param, left, counts = (info["parts"]["pe"], info["parts"]["comps"],
                                      info["param"], info["left"], info["counts"])
    left_txt = _fmt(left)
    if info["w0"] == info["w1"]:
        water_counts = list(info["parts"]["water"]["counts"])
    else:
        wl = (info["total"] + 1) // 2  # left keeps the extra mark when odd
        water_counts = [_fmt(wl), _fmt(info["total"] - wl)]
    new_pe = dict(pe, compartments=[dict(comps[0], label=_NEUTRAL_LABELS[0]),
                                    dict(comps[1], label=_NEUTRAL_LABELS[1])],
                  species=[dict(sp, counts=water_counts) if sp is info["parts"]["water"]
                           else dict(sp, counts=[counts[0], param]) for sp in pe["species"]],
                  flux={"expr": "(%s > %s) - (%s < %s)" % (param, left_txt, param, left_txt), "label": _FLUX_LABEL})
    elements = [new_pe if e is pe else e for e in beat.get("elements") or []]
    if not any(isinstance(e, dict) and e.get("t") == "note" and e.get("text") == _ASSUMPTION_NOTE for e in elements):
        ids = {e.get("id") for e in _elements(lesson) if isinstance(e.get("id"), str)}
        nid, n = "osm_note", 1
        while nid in ids:
            nid, n = "osm_note%d" % n, n + 1
        elements.append({"t": "note", "id": nid, "target": pe.get("id"), "text": _ASSUMPTION_NOTE, "style": "margin"})
    new_inter = {k: v for k, v in info["inter"].items() if k not in ("prompt", "readouts")}
    new_inter["prompt"] = _PROMPT[info["inter"]["kind"]]
    new_inter["readouts"] = [{"label": "solute on left", "expr": counts[0]},
                             {"label": "solute on right", "expr": param},
                             {"label": "difference (right-left)", "expr": "%s - %s" % (param, left_txt)}]
    base = {k: v for k, v in beat.items() if k != "caption_states"}
    return dict(base, elements=elements, interaction=new_inter)


def _strip(beat, ctx=None):
    nb = {k: v for k, v in beat.items() if k not in ("interaction", "caption_states")}
    cap = beat.get("caption")
    if not (isinstance(cap, str) and (_VERB_RE.search(cap) or _DIRECTION_RE.search(cap))):
        return nb
    head, sep, tail = cap.partition(":")
    tail = tail.strip()
    if sep and _VERB_RE.search(head) and len(tail) >= 8 and not _VERB_RE.search(tail) and not _unsafe_claim(tail):
        return dict(nb, caption=tail[0].upper() + tail[1:])
    kept = [s.strip() for s in _SENT_RE.split(cap) if s.strip() and not _VERB_RE.search(s) and not _unsafe_claim(s)]
    if kept:
        return dict(nb, caption=" ".join(kept))
    texts = [e["text"].strip() for e in beat.get("elements") or [] if isinstance(e, dict)
             and e.get("t") in ("text", "note") and isinstance(e.get("text"), str) and e["text"].strip()]
    src = ""
    if isinstance(ctx, dict):
        try:
            src = (lesson_planner.selection_text(ctx) or "").strip()
        except Exception:
            pass
    fallback = (src if len(src) <= 280 else src[:279].rstrip() + "…") if src else "This diagram is shown without a control."
    return dict(nb, caption=(texts[0] if texts else fallback)[:280])


def _freeze(beat, ctx):
    inter = beat.get("interaction")
    param = inter.get("param") if isinstance(inter, dict) else None
    initial = (_domain(inter, strict=False) or (None, None))[1] if isinstance(inter, dict) else None
    if not isinstance(param, str) or initial is None:
        return None
    if any(e.get("t") != "particles" and lesson_planner._element_mentions_param(e, param)
           for e in beat.get("elements") or [] if isinstance(e, dict)):
        return None
    tok, lit = re.compile(r"\b%s\b" % re.escape(param)), "(%s)" % _fmt(initial)
    sub = lambda v: tok.sub(lit, v) if isinstance(v, str) else v
    out = []
    for e in beat.get("elements") or []:
        if isinstance(e, dict) and e.get("t") == "particles" and lesson_planner._element_mentions_param(e, param):
            species = [dict(sp, counts=[sub(c) for c in sp.get("counts") or []],
                            **({"speed": sub(sp["speed"])} if sp.get("speed") is not None else {}))
                       for sp in e.get("species") or [] if isinstance(sp, dict)]
            e = dict(e, species=species)
            if isinstance(e.get("flux"), dict):
                e["flux"] = dict(e["flux"], expr=sub(e["flux"].get("expr")))
        out.append(e)
    return _strip(dict(beat, elements=out), ctx)


def _param_elsewhere(lesson, param, index):
    for i, beat in _beats(lesson):
        inter = beat.get("interaction")
        if i == index or not isinstance(inter, dict):
            continue
        if any(isinstance(r, dict) and lesson_planner._mentions_param(r.get("expr"), param)
               for r in inter.get("readouts") or []):
            return True
        if any(isinstance(it, dict) and isinstance(it.get("set"), dict) and param in it["set"]
               for it in (inter.get("options") or inter.get("steps") or [])):
            return True
    for e in _elements(lesson):
        g = e.get("groups") if e.get("t") == "partition" else None
        if isinstance(g, dict) and (g.get("param") == param or any(
                isinstance(r, dict) and lesson_planner._mentions_param(r.get("expr"), param)
                for r in e.get("readouts") or [])):
            return True
    return False


def find_unbound_controls(lesson):
    return [{"beat": beat.get("id"), "interaction": inter.get("id"), "param": param, "kind": inter.get("kind")}
            for _, beat, inter, param in _controls(lesson)
            if not _uses(lesson, param) or _partial_unsafe(beat, lesson)]


def _with_phase(lesson, phase):
    return lesson if phase is None else dict(lesson, _phase=phase)


def refine_quick_lesson(lesson, ctx=None):
    """Refine one validated v2 lesson for quick explain. Pure; no mutation."""
    if not isinstance(lesson, dict) or not isinstance(lesson.get("beats"), list):
        return lesson
    sid, vcrop = None, False
    if isinstance(ctx, dict):
        try:
            sid = lesson_planner.source_ids(ctx) or None
        except Exception:
            sid = None
        vcrop = lesson_planner.verified_crop(ctx)
    original, work = copy.deepcopy(lesson), copy.deepcopy(lesson)
    phase = work.pop("_phase", None)
    validator = next((fn for fn in (lesson_contract.validate_lesson, lesson_contract.validate_lesson_prefix)
                      if fn(work, source_ids=sid, verified_crop=vcrop)["ok"]), None)
    if validator is None:
        return _with_phase(original, phase)
    changes = {}
    for i, beat, inter, param in _controls(work):
        unbound = not _uses(work, param)
        if not unbound and not _partial_unsafe(beat, work):
            continue
        rebuilt = _rebuild(beat, work, ctx)
        if rebuilt is not None:
            changes[i] = rebuilt
        elif unbound:
            if not _param_elsewhere(work, param, i):
                changes[i] = _strip(beat, ctx)
        else:
            frozen = _freeze(beat, ctx)
            if frozen is not None:
                changes[i] = frozen
    if not changes:
        return _with_phase(original, phase)
    beats = list(work["beats"])
    for i, new_beat in changes.items():
        beats[i] = new_beat
    chk = validator(dict(work, beats=beats), source_ids=sid, verified_crop=vcrop)
    return _with_phase(chk["lesson"] if chk["ok"] else original, phase)
