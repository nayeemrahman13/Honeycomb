"""Honeycomb Lens · Quick Explain cutaway prototype (Hypothesis G).

A small subject/landmark key expanded locally into a well-composed native
SVG teaches better than regenerating every polygon.  This module owns one
narrow premium case: identifying the magma chamber, the central conduit and
the crater in a schematic volcanic cross-section (docs/LENS_QUICK_EXPLAIN.md,
step 2, "the smallest useful native view").

``build_cutaway_lesson(ctx)`` takes a standard lesson planning context (the
same shape ``lesson_planner.build_lesson_context`` produces) and returns a
validated one-beat v2 lesson record — the full replay shape
``{kind, sources, source_ids, verified_crop, input}`` — or ``None`` when the
request is ambiguous, unrelated, quantitative, about pressure, drawn-over
user ink, a follow-up, a mechanism/"in depth" question, or about a landmark
this prototype does not draw (side vents, calderas ...).  ``None`` is the
honest answer: another path (the full lesson) stays available.

Design rules carried in code (Iris adaptations from LENS_QUICK_EXPLAIN.md):

- One picture, one sentence, no controls: a single artwork element, one
  compact caption, no interaction, no predict/aha thresholds, no badges.
- The passage (chamber -> conduit -> crater) is one continuous geometry
  derived from shared landmark constants; the highlight is the same passage,
  never a divergent redraw, and its emphasis follows exactly what the reader
  selected.
- Region pins, flow anchors and the drawing all read the same landmark
  coordinates, so pins sit on drawn features (no floating pins).
- Schematic is distinguished from measured: the cutaway claim carries basis
  "illustration" and says the geometry is not measured; the naming claim
  cites the source only when the source text actually relates the parts.
- Pure and bounded: no network, no model, no randomness, no time, no
  filesystem.  Deterministic for a given ctx.
"""

from __future__ import annotations

import re

import lesson_contract

CUTAWAY_SPEC = "volcano-conduit-v1"

# ---------------------------------------------------------------------------
# Artboard geometry (all landmark coordinates live here; shapes, region pins
# and flow anchors are derived from these so they can never disagree).
# ---------------------------------------------------------------------------

ART_W = 400.0
ART_H = 280.0
SURFACE_Y = 150.0

LANDMARKS = {
    # id: (x, y) in artboard units
    "chamber": (200.0, 232.0),
    "conduit": (200.0, 133.0),
    "crater": (200.0, 48.0),
}
FOCUS_KEYS = ("chamber", "conduit", "crater")

# Cone silhouette: concave stratovolcano flanks from base to crater rim.
_CONE_BASE_L = (60.0, SURFACE_Y)
_CONE_BASE_R = (340.0, SURFACE_Y)
_CONE_RIM_L = (174.0, 50.0)
_CONE_RIM_R = (226.0, 50.0)
# Passage half-widths (artboard units): the glowing core sits inside the
# walls, and the conduit pin (r 9.5) leaves ember visible on both sides.
_CONDUIT_WALL_HALF = (14.0, 11.0)   # bottom, top
_CONDUIT_CORE_HALF = (8.0, 6.5)     # bottom, top
_CONDUIT_Y = (214.0, 52.0)          # tucked into chamber -> crater mouth

MAX_SHAPES = lesson_contract.LIMITS["max_artwork_shapes"]

# One palette: ember accents for the passage, cool slate rock for context.
ROCK = {
    "haze": "#46587A", "under_a": "#263349", "under_b": "#1D2739",
    "sep": "#4A5D7E", "surface": "#A9B8CF", "cone": "#3F4D68",
    "cone_edge": "#1E2737", "lit": "#52658A", "shade": "#283349",
    "band_lo": "#5A6E94", "band_hi": "#7086B0", "crater": "#141B27",
    "wisp": "#8FA2C2",
}
EMBER = {
    "halo": "#FF6A2A", "wall": "#8A2A10", "deep": "#A32E10", "mid": "#E2551A",
    "core": "#FFC061", "col": "#FFA23F", "vent": "#FFB25A",
    "facet_dk": "#C2401A", "facet_lt": "#F57B34",
}

# Resting opacities for the passage layers; FOCUS_EMPHASIS[focus] overrides
# the layer that the reader's selection names.  Static numbers only — this
# beat has no control, so nothing here is a threshold the reader can trip.
_PASSAGE_BASE = {
    "halo": 0.16, "chamber_mid": 0.95, "chamber_core": 0.95,
    "conduit_core": 0.95, "vent": 0.8,
}
FOCUS_EMPHASIS = {
    "conduit": {"conduit_core": 1.0, "chamber_mid": 0.8, "chamber_core": 0.8, "vent": 0.7, "halo": 0.14},
    "chamber": {"chamber_mid": 1.0, "chamber_core": 1.0, "conduit_core": 0.8, "vent": 0.6, "halo": 0.22},
    "crater": {"vent": 1.0, "conduit_core": 0.9, "chamber_mid": 0.8, "chamber_core": 0.8, "halo": 0.14},
    "passage": {"conduit_core": 1.0, "chamber_mid": 0.9, "chamber_core": 0.9, "vent": 0.85, "halo": 0.18},
}

# ---------------------------------------------------------------------------
# Captions, labels, details (one compact caption; every term word appears so
# terms highlight inline in the caption instead of becoming chip badges).
# ---------------------------------------------------------------------------

CAPTIONS = {
    "conduit": ("Schematic cutaway: the central conduit is the passage that "
                "carries magma from the magma chamber up to the crater."),
    "chamber": ("Schematic cutaway: the magma chamber is the molten rock "
                "reservoir that feeds the conduit on its way to the crater."),
    "crater": ("Schematic cutaway: the crater is the summit opening where "
               "the conduit delivers magma rising from the magma chamber."),
    "passage": ("Schematic cutaway: magma rises from the magma chamber "
                "through the central conduit to the crater at the surface."),
}
REGION_LABELS = {
    "chamber": "Magma chamber",
    "conduit": "Central conduit",
    "crater": "Crater",
}
REGION_TONES = {"chamber": 1, "conduit": 0, "crater": 2}
REGION_DETAILS = {
    "chamber": "Molten rock reservoir below.",
    "conduit": "Pipe carrying magma upward.",
    "crater": "Summit opening of conduit.",
}
# Direction cues along the passage.  Deliberately unlabeled: a flow label
# renders as a pill at the curve midpoint, which sits on top of the narrow
# conduit; the caption carries the direction in words instead.
FLOW_STEPS = (
    {"from": "chamber", "to": "conduit", "tone": 1, "speed": "0.8"},
    {"from": "conduit", "to": "crater", "tone": 1, "speed": "0.8"},
)

SUBJECT = "Inside a volcano: chamber, conduit, crater"

# ---------------------------------------------------------------------------
# Request gate.  Keyword logic on the question and the authorized selection
# only.  Narrow by design: a generic mention of "volcano" never hijacks the
# gesture — the request must be an identification request for a landmark this
# prototype actually draws.
# ---------------------------------------------------------------------------

_VOLCANO_CONTEXT_RE = re.compile(r"\b(volcan\w*|stratovolcano|magma|conduit|crater)\b", re.I)
_ANATOMY_RE = re.compile(r"\b(magma chamber|conduit|crater)\b", re.I)
_RELATION_RE = re.compile(r"\b(carries|carry|connect\w*|leads?|feed\w*|rises?|rising|up to|toward|through)\b", re.I)
_IDENTIFY_RE = re.compile(
    r"\b(what|what'?s|where|where'?s|which|identify|label\w*|show\w*|point\w*|"
    r"name\w*|part\w*|structure\w*|inside|internal|cross[- ]?section|cutaway|"
    r"diagram\w*|anatomy|arrangement|trace|layout|connect\w*)\b", re.I)
# A question with no volcano words may still point straight at the circle.
_DEICTIC_RE = re.compile(r"\b(this|that|it|these|those)\b", re.I)
_PRESSURE_RE = re.compile(
    r"\b(pressure|pressur\w*|compress\w*|squeez\w*|psi|pascals?|\bbar\b|\batm\b|"
    r"gas build\w*|buildup)\b", re.I)
_QUANT_RE = re.compile(
    r"(\d|\bkm\b|\bkilometer\w*|\bmeter\w*|\bmetre\w*|\bmile\w*|\bfeet\b|\bfoot\b|"
    r"degree\w*|celsius|fahrenheit|percent|%|\btons?\b|"
    r"\bhow (?:fast|much|many|deep|hot|tall|wide|long)\b|"
    r"\bdepths? of\b|what depth|"
    r"\brates?\b|\bspeed\w*|temperatures?\b|\bvolume\b|magnitudes?|"
    r"measur\w*|weigh\w*)", re.I)
_MECHANISM_RE = re.compile(
    r"\b(why|how (?:does|do|did|would|can)|explain|mechanism\w*|causes?|caused|"
    r"process\w*|deeper|in depth|in-depth|detailed?|advanced|formal|erupt\w*|"
    r"explod\w*|explosive|viscosit\w*|viscous|silica|decompression|tectonic\w*)\b", re.I)
# Landmarks a real cutaway has but this prototype deliberately does not draw.
# Distinctive terms gate before the volcano-context check (a "side vent"
# question is volcano anatomy, just not ours); ambiguous words (sill, dike)
# only count once a volcano context is established.
_UNSUPPORTED_STRONG_RE = re.compile(
    r"\b(side vents?|flank vents?|lava tubes?|fumaroles?|calderas?|"
    r"parasitic cones?)\b", re.I)
_UNSUPPORTED_WEAK_RE = re.compile(r"\b(sills?|dikes?|dykes?)\b", re.I)

REJECT_REASONS = (
    "invalid-context", "user-ink", "followup", "no-source-text",
    "no-volcano-context", "unsupported-landmark", "pressure", "quantitative",
    "mechanism-or-depth", "no-anatomy-intent",
)


def _norm_ctx(ctx):
    """Bounded local normalization (no lesson_planner dependency)."""
    if not isinstance(ctx, dict):
        return None
    out = dict(ctx)
    out.setdefault("kind", "circle")
    out.setdefault("question", "")
    out.setdefault("blocks", [])
    out.setdefault("selection", None)
    out.setdefault("flags", {})
    out.setdefault("followup", False)
    if not isinstance(out["question"], str):
        out["question"] = ""
    if not isinstance(out["flags"], dict):
        out["flags"] = {}
    return out


def _effective_blocks(ctx):
    sel = ctx.get("selection")
    if isinstance(sel, dict):
        blocks = sel.get("ocr_blocks")
        if isinstance(blocks, list) and blocks:
            return blocks
    blocks = ctx.get("blocks")
    return blocks if isinstance(blocks, list) else []


def _verified_crop(ctx):
    sel = ctx.get("selection")
    return bool(isinstance(sel, dict) and sel.get("verified"))


def _block_text(block):
    return block.get("text") if isinstance(block, dict) and isinstance(block.get("text"), str) else ""


def _selection_text(blocks):
    return " ".join(_block_text(b) for b in blocks).strip()


def _landmark_terms(text):
    found = []
    low = text.lower()
    if "magma chamber" in low:
        found.append("chamber")
    if "conduit" in low:
        found.append("conduit")
    if "crater" in low:
        found.append("crater")
    return found


def classify_cutaway_request(ctx):
    """Return (focus, reason).  focus is one of FOCUS_KEYS + "passage", or
    None with a REJECT_REASONS code when this prototype should stand aside."""
    ctx = _norm_ctx(ctx)
    if ctx is None:
        return None, "invalid-context"
    if (ctx.get("flags") or {}).get("has_user_ink"):
        return None, "user-ink"
    if ctx.get("followup") or ctx.get("kind") == "followup":
        return None, "followup"
    blocks = _effective_blocks(ctx)
    if not blocks or not _selection_text(blocks).strip() and not (ctx.get("question") or "").strip():
        return None, "no-source-text"
    question = ctx["question"]
    sel_text = _selection_text(blocks)
    combined = (question + " " + sel_text).strip()
    if _UNSUPPORTED_STRONG_RE.search(combined):
        return None, "unsupported-landmark"
    if not _VOLCANO_CONTEXT_RE.search(combined):
        return None, "no-volcano-context"
    if _UNSUPPORTED_WEAK_RE.search(combined):
        return None, "unsupported-landmark"
    if question:
        if _PRESSURE_RE.search(question):
            return None, "pressure"
        if _QUANT_RE.search(question):
            return None, "quantitative"
        if _MECHANISM_RE.search(question):
            return None, "mechanism-or-depth"
        # A typed question must itself be about identifying the anatomy.
        # "Pompeii was destroyed by a volcano" (context, no identification)
        # and "What is the capital of France?" beside a volcano crop (an
        # unrelated subject the circle must not hijack) both stop here;
        # only a deictic question ("what is this?") may lean on the crop.
        if _ANATOMY_RE.search(question):
            pass
        elif _VOLCANO_CONTEXT_RE.search(question):
            if not _IDENTIFY_RE.search(question):
                return None, "no-anatomy-intent"
        elif not _DEICTIC_RE.search(question):
            return None, "no-anatomy-intent"
    q_terms = _landmark_terms(question)
    s_terms = _landmark_terms(sel_text)
    if len(q_terms) == 1:
        return q_terms[0], "ok"
    if q_terms:
        return "passage", "ok"
    if len(s_terms) == 1:
        return s_terms[0], "ok"
    return "passage", "ok"


# ---------------------------------------------------------------------------
# Artwork construction
# ---------------------------------------------------------------------------

def _d_cone():
    return ("M %.0f %.0f Q 130 118 %.0f %.0f L %.0f %.0f Q 270 118 %.0f %.0f Z"
            % (_CONE_BASE_L[0], _CONE_BASE_L[1], _CONE_RIM_L[0], _CONE_RIM_L[1],
               _CONE_RIM_R[0], _CONE_RIM_R[1], _CONE_BASE_R[0], _CONE_BASE_R[1]))


def _d_cone_light():
    return ("M %.0f 52 Q 168 118 86 %.0f L %.0f %.0f Z"
            % (LANDMARKS["crater"][0], SURFACE_Y, LANDMARKS["crater"][0], SURFACE_Y))


def _d_cone_shade():
    return ("M %.0f %.0f L %.0f 52 Q 232 118 314 %.0f Z"
            % (LANDMARKS["crater"][0], SURFACE_Y, LANDMARKS["crater"][0], SURFACE_Y))


def _d_conduit(core):
    """One shared passage geometry: both wall and glowing core are derived
    from the same landmark axis (chamber top -> crater mouth)."""
    x = LANDMARKS["crater"][0]
    y0, y1 = _CONDUIT_Y
    wb, wt = _CONDUIT_CORE_HALF if core else _CONDUIT_WALL_HALF
    return "M %.0f %.0f L %.1f %.0f L %.1f %.0f L %.0f %.0f Z" % (
        x - wb, y0, x - wt, y1, x + wt, y1, x + wb, y0)


def _build_shapes(focus):
    emph = dict(_PASSAGE_BASE)
    emph.update(FOCUS_EMPHASIS.get(focus) or {})
    cx, cy = LANDMARKS["chamber"]
    shapes = [
        # Atmosphere: a full-bleed horizon band lifts the cone silhouette.
        {"id": "sh_horizon", "kind": "rect", "x": 0, "y": 106, "w": 400, "h": 44,
         "fill": ROCK["haze"], "opacity": 0.16},
        # Underground context (below the dashed surface line), full bleed.
        {"id": "sh_rock_upper", "kind": "polygon",
         "points": [[0, 150], [400, 150], [400, 213], [0, 213]],
         "fill": ROCK["under_a"]},
        {"id": "sh_rock_lower", "kind": "polygon",
         "points": [[0, 213], [400, 213], [400, 280], [0, 280]],
         "fill": ROCK["under_b"]},
        {"id": "sh_strata_sep", "kind": "polyline",
         "points": [[0, 213], [140, 210], [260, 215], [400, 212]], "fill": "none",
         "stroke": ROCK["sep"], "stroke_width": 1, "dash": "dashed", "opacity": 0.6},
        {"id": "sh_surface", "kind": "polyline",
         "points": [[0, SURFACE_Y], [400, SURFACE_Y]], "fill": "none",
         "stroke": ROCK["surface"], "stroke_width": 1.4, "dash": "dashed", "opacity": 0.75},
        # One soft ash wisp rising from the crater and leaning away from the
        # crater label (kept as one tapered path so nothing floats).
        {"id": "sh_plume", "kind": "path",
         "d": "M 196 40 Q 180 22 152 14 Q 172 10 188 20 Q 200 28 208 40 Z",
         "fill": ROCK["wisp"], "opacity": 0.24},
        # The cone: one clear silhouette, lit/shaded facets, two strata bands.
        {"id": "sh_cone", "kind": "path", "d": _d_cone(),
         "fill": ROCK["cone"], "stroke": ROCK["cone_edge"], "stroke_width": 1.5},
        {"id": "sh_cone_light", "kind": "path", "d": _d_cone_light(),
         "fill": ROCK["lit"], "opacity": 0.55},
        {"id": "sh_cone_shade", "kind": "path", "d": _d_cone_shade(),
         "fill": ROCK["shade"], "opacity": 0.8},
        {"id": "sh_band_low", "kind": "path",
         "d": "M 96 150 Q 146 128 172 88 L 228 88 Q 254 128 304 150 Z",
         "fill": ROCK["band_lo"], "opacity": 0.55},
        {"id": "sh_band_high", "kind": "path",
         "d": "M 148 116 Q 168 102 180 70 L 220 70 Q 232 102 252 116 Q 226 124 200 124 Q 174 124 148 116 Z",
         "fill": ROCK["band_hi"], "opacity": 0.45},
        # Crater: the summit opening where the passage ends (wide enough that
        # the pin leaves both rims and the glowing mouth visible).
        {"id": "sh_crater", "kind": "ellipse", "region": "crater",
         "cx": LANDMARKS["crater"][0], "cy": LANDMARKS["crater"][1], "rx": 34, "ry": 7.5,
         "fill": ROCK["crater"], "stroke": ROCK["surface"], "stroke_width": 0.9},
        {"id": "sh_vent_glow", "kind": "ellipse", "region": "crater",
         "cx": LANDMARKS["crater"][0], "cy": LANDMARKS["crater"][1], "rx": 27, "ry": 5,
         "fill": EMBER["vent"], "opacity": emph["vent"]},
        # The connected passage, chamber to crater, in ember tones.
        {"id": "sh_chamber_halo", "kind": "ellipse", "region": "chamber",
         "cx": cx, "cy": cy, "rx": 76, "ry": 27,
         "fill": EMBER["halo"], "opacity": emph["halo"]},
        {"id": "sh_chamber_out", "kind": "ellipse", "region": "chamber",
         "cx": cx, "cy": cy, "rx": 62, "ry": 21,
         "fill": EMBER["deep"], "stroke": "#5E1A0A", "stroke_width": 1.2},
        {"id": "sh_chamber_mid", "kind": "ellipse", "region": "chamber",
         "cx": cx, "cy": cy, "rx": 46, "ry": 15,
         "fill": EMBER["mid"], "opacity": emph["chamber_mid"]},
        {"id": "sh_chamber_facet_a", "kind": "ellipse", "region": "chamber",
         "cx": cx - 22, "cy": cy + 6, "rx": 10, "ry": 5,
         "fill": EMBER["facet_dk"], "opacity": 0.55},
        {"id": "sh_chamber_facet_b", "kind": "ellipse", "region": "chamber",
         "cx": cx + 18, "cy": cy - 4, "rx": 8, "ry": 4,
         "fill": EMBER["facet_lt"], "opacity": 0.5},
        {"id": "sh_chamber_core", "kind": "ellipse", "region": "chamber",
         "cx": cx, "cy": cy, "rx": 28, "ry": 9,
         "fill": EMBER["core"], "opacity": emph["chamber_core"]},
        {"id": "sh_conduit_out", "kind": "path", "region": "conduit",
         "d": _d_conduit(False), "fill": EMBER["wall"], "stroke": "#1B1210", "stroke_width": 1.0},
        {"id": "sh_conduit_core", "kind": "path", "region": "conduit",
         "d": _d_conduit(True), "fill": EMBER["col"], "opacity": emph["conduit_core"]},
        # Quiet geological context labels placed left of the cone base (zero overlap).
        {"id": "sh_s_t", "kind": "text", "x": 10, "y": 144,
         "text": "Ground surface", "size": 9, "fill": ROCK["surface"]},
        {"id": "sh_b_t", "kind": "text", "x": 10, "y": 227,
         "text": "Bedrock", "size": 8.5, "fill": ROCK["wisp"], "opacity": 0.8},
    ]
    return shapes


def _build_regions(focus):
    """Region pins at the exact landmark coordinates; the focused landmark
    leads, so its pin is numbered 1 and its label lands first."""
    order = [focus] if focus in FOCUS_KEYS else []
    order += [k for k in ("chamber", "conduit", "crater") if k not in order]
    regions = []
    for rid in order:
        lx, ly = LANDMARKS[rid]
        regions.append({
            "id": rid,
            "label": REGION_LABELS[rid],
            "x": round(lx / ART_W, 3),
            "y": round(ly / ART_H, 3),
            "tone": REGION_TONES[rid],
            "detail": REGION_DETAILS[rid],
        })
    return regions


def _build_terms(focus):
    lead = focus if focus in FOCUS_KEYS else "conduit"
    words = [("magma chamber", REGION_TONES["chamber"]),
             ("conduit", REGION_TONES["conduit"]),
             ("crater", REGION_TONES["crater"])]
    words.sort(key=lambda w: (w[0] != ("magma chamber" if lead == "chamber" else lead),))
    return [{"word": w, "tone": t} for w, t in words]


# ---------------------------------------------------------------------------
# Lesson assembly
# ---------------------------------------------------------------------------

def build_cutaway_lesson(ctx):
    """Build the one-beat volcano cutaway lesson for ``ctx``, or None.

    Returns the full replay record
    ``{kind, sources, source_ids, verified_crop, input}`` where ``input`` is
    a complete v2 lesson that passes ``lesson_contract.validate_lesson``
    against the ctx's own source ids, or ``None`` when the request is out of
    scope (see classify_cutaway_request).
    """
    focus, reason = classify_cutaway_request(ctx)
    if focus is None:
        return None
    ctx = _norm_ctx(ctx)
    blocks = _effective_blocks(ctx)
    verified = _verified_crop(ctx)

    # Cite only blocks that actually discuss the volcano; the naming claim
    # is basis "source" only when a cited block relates the parts itself.
    context_blocks = [b for b in blocks if _VOLCANO_CONTEXT_RE.search(_block_text(b))]
    cited = [b for b in blocks if _ANATOMY_RE.search(_block_text(b))][:2]
    if not cited:
        cited = context_blocks[:1]
    cited_ids = [b.get("id") for b in cited if isinstance(b.get("id"), str)]
    relation_src = any(
        len(_landmark_terms(_block_text(b))) >= 2 and _RELATION_RE.search(_block_text(b))
        for b in cited
    )
    basis = "source" if relation_src else "background"
    anchor = cited_ids[0] if cited_ids else ""

    beat = {
        "id": "b1",
        "depth_tier": "intuition",
        "caption": CAPTIONS[focus],
        "basis": basis,
        "elements": [{
            "t": "artwork",
            "id": "volc_cutaway",
            "width": ART_W,
            "height": ART_H,
            "bg": "slate",
            "shapes": _build_shapes(focus),
            "regions": _build_regions(focus),
            "flows": [dict(f) for f in FLOW_STEPS],
        }],
        "terms": _build_terms(focus),
    }
    if cited_ids:
        beat["sources"] = cited_ids

    claims = []
    if relation_src and cited_ids:
        claims.append({
            "beat": "b1", "basis": "source", "sources": cited_ids,
            "text": "Chamber, central conduit and crater arrangement follows the cited source.",
        })
    claims.append({
        "beat": "b1", "basis": "illustration",
        "text": "Schematic drawing: depths, sizes and proportions are illustrative, not measured.",
    })

    lesson = {
        "v": 2,
        "subject": SUBJECT,
        "depth": "relationship",
        "anchor": anchor,
        "beats": [beat],
        "claims": claims,
    }

    source_ids = [b.get("id") for b in blocks if isinstance(b.get("id"), str)]
    chk = lesson_contract.validate_lesson(lesson, source_ids=source_ids, verified_crop=verified)
    if not chk["ok"] or not chk["complete"]:
        return None

    return {
        "kind": "lesson",
        "sources": [dict(b) for b in blocks],
        "source_ids": source_ids,
        "verified_crop": verified,
        "input": lesson,
    }
