"""Honeycomb Lens — Parallel Fireworks Nexus (model='auto') Multimodal Swarm Engine.

Pure Python 3 stdlib (plus sibling doe_nexus, rich_nexus, render, svg_lint).
Every runtime LLM / Vision call strictly uses:
    model="auto"
    reasoning_effort="none"
against api.fireworks.ai /inference/v1/chat/completions over a warm HTTPS keep-alive pool.
"""
from __future__ import annotations

import base64
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
import html
import http.client
import inference
import json
import math
import os
import queue
import re
import ssl
import subprocess
import tempfile
import threading
import sys
import time
import traceback
import uuid

from doe_nexus import (
    _retry_after_seconds,
    _strip_think,
    _take_pooled_conn,
    load_api_key,
)
import render
from rich_nexus import (
    ICONS as RICH_ICONS,
    KINDS,
    RESPONSE_FORMAT as RICH_RESPONSE_FORMAT,
    SYSTEM_PROMPT as RICH_SYSTEM_PROMPT,
    THEMES as RICH_THEMES,
    default_attempt_guard,
    validate_rich_plan,
)
from svg_lint import lint_svg


# ---------------------------------------------------------------------------
# Strict JSON Schemas for Swarm Agents
# ---------------------------------------------------------------------------

def _strict_schema(name: str, schema: dict) -> dict:
    return {
        "type": "json_schema",
        "json_schema": {
            "name": name,
            "strict": True,
            "schema": schema,
        },
    }


SCREEN_VISION_SCHEMA = _strict_schema(
    "ScreenVisionMap",
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["app_context", "summary", "free_zones", "targets"],
        "properties": {
            "app_context": {"type": "string"},
            "summary": {"type": "string"},
            "free_zones": {
                "type": "array",
                "minItems": 0,
                "maxItems": 4,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["x", "y", "w", "h", "label"],
                    "properties": {
                        "x": {"type": "number"},
                        "y": {"type": "number"},
                        "w": {"type": "number"},
                        "h": {"type": "number"},
                        "label": {"type": "string"},
                    },
                },
            },
            "targets": {
                "type": "array",
                "minItems": 1,
                "maxItems": 5,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["term", "x", "y", "w", "h", "excerpt", "why"],
                    "properties": {
                        "term": {"type": "string"},
                        "x": {"type": "number"},
                        "y": {"type": "number"},
                        "w": {"type": "number"},
                        "h": {"type": "number"},
                        "excerpt": {"type": "string"},
                        "why": {"type": "string"},
                    },
                },
            },
        },
    },
)

OCR_CONCEPT_SCHEMA = _strict_schema(
    "OcrConceptSelection",
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["concepts"],
        "properties": {
            "concepts": {
                "type": "array",
                "minItems": 1,
                "maxItems": 4,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["term", "ocr_ids", "excerpt", "why"],
                    "properties": {
                        "term": {"type": "string"},
                        "ocr_ids": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": 6,
                            "items": {"type": "string"},
                        },
                        "excerpt": {"type": "string"},
                        "why": {"type": "string"},
                    },
                },
            }
        },
    },
)

INK_ANNOTATION_SCHEMA = _strict_schema(
    "InkAnnotationPlan",
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["annotations"],
        "properties": {
            "annotations": {
                "type": "array",
                "minItems": 1,
                "maxItems": 6,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["style", "color", "x", "y", "w", "h", "tag", "note"],
                    "properties": {
                        "style": {
                            "type": "string",
                            "enum": ["bracket", "underline", "halo", "arrow_callout"],
                        },
                        "color": {
                            "type": "string",
                            "enum": ["amber", "cobalt", "vermilion", "teal"],
                        },
                        "x": {"type": "number"},
                        "y": {"type": "number"},
                        "w": {"type": "number"},
                        "h": {"type": "number"},
                        "tag": {"type": "string"},
                        "note": {"type": "string"},
                    },
                },
            }
        },
    },
)

PITFALL_SCHEMA = _strict_schema(
    "PitfallPlan",
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["insights"],
        "properties": {
            "insights": {
                "type": "array",
                "minItems": 1,
                "maxItems": 3,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["title", "insight", "x", "y", "severity", "followups"],
                    "properties": {
                        "title": {"type": "string"},
                        "insight": {"type": "string"},
                        "x": {"type": "number"},
                        "y": {"type": "number"},
                        "severity": {"type": "string", "enum": ["tip", "gotcha", "key"]},
                        "followups": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": 2,
                            "items": {"type": "string"},
                        },
                    },
                },
            }
        },
    },
)

QUICK_OBJECTS_SCHEMA = _strict_schema(
    "QuickObjects",
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["app_context", "objects"],
        "properties": {
            "app_context": {"type": "string", "description": "<=60 chars"},
            "objects": {
                "type": "array",
                "minItems": 3,
                "maxItems": 5,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    # Field order matters for streaming: short, renderable fields first.
                    "required": [
                        "term", "x", "y", "w", "h", "tag", "quick_explain", "metric",
                        "color", "style", "hero", "excerpt",
                    ],
                    "properties": {
                        "term": {"type": "string", "description": "<=38 chars"},
                        "x": {"type": "number"},
                        "y": {"type": "number"},
                        "w": {"type": "number"},
                        "h": {"type": "number"},
                        "tag": {"type": "string", "description": "<=24 chars"},
                        "quick_explain": {
                            "type": "string",
                            "description": "1-2 crisp COMPLETE sentences, 60-130 chars, never cut off mid-thought",
                        },
                        "metric": {
                            "type": "string",
                            "description": "<=18 chars, e.g. '120V AC', 'up to 200°C', '3-4x COP'",
                        },
                        "color": {"type": "string", "enum": ["amber", "cobalt", "vermilion", "teal"]},
                        "style": {"type": "string", "enum": ["bracket", "underline", "halo"]},
                        "hero": {"type": "boolean"},
                        "excerpt": {"type": "string", "description": "<=260 chars"},
                    },
                },
            },
        },
    },
)

CARD_ENRICHMENT_SCHEMA = _strict_schema(
    "CardEnrichment",
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["takeaway", "misconception_check", "drill_prompts"],
        "properties": {
            "takeaway": {"type": "string"},
            "misconception_check": {"type": "string"},
            "drill_prompts": {
                "type": "array",
                "minItems": 2,
                "maxItems": 2,
                "items": {"type": "string"},
            },
        },
    },
)

REGION_VISION_SCHEMA = _strict_schema(
    "RegionVisionPlan",
    {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "term",
            "extracted_content",
            "app_context",
            "explanation_seed",
            "user_ink_intent",
        ],
        "properties": {
            "term": {"type": "string"},
            "extracted_content": {"type": "string"},
            "app_context": {"type": "string"},
            "explanation_seed": {"type": "string"},
            "user_ink_intent": {"type": "string"},
        },
    },
)

REGION_INK_SCHEMA = _strict_schema(
    "RegionInkPlan",
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["pins"],
        "properties": {
            "pins": {
                "type": "array",
                "minItems": 2,
                "maxItems": 4,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["label", "note", "x", "y", "color"],
                    "properties": {
                        "label": {"type": "string"},
                        "note": {"type": "string"},
                        "x": {"type": "number"},
                        "y": {"type": "number"},
                        "color": {
                            "type": "string",
                            "enum": ["amber", "cobalt", "vermilion", "teal"],
                        },
                    },
                },
            }
        },
    },
)

COMPUTER_USE_ACTION_SCHEMA = _strict_schema(
    "ComputerUseActionPlan",
    {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "action",
            "x",
            "y",
            "scroll_dy",
            "narration",
            "target_term",
            "target_rect",
            "excerpt",
            "reason",
        ],
        "properties": {
            "action": {
                "type": "string",
                "enum": ["spotlight", "scroll_down", "scroll_up", "click_target", "done"],
            },
            "x": {"type": "number"},
            "y": {"type": "number"},
            "scroll_dy": {"type": "integer"},
            "narration": {"type": "string"},
            "target_term": {"type": "string"},
            "target_rect": {
                "type": "object",
                "additionalProperties": False,
                "required": ["x", "y", "w", "h"],
                "properties": {
                    "x": {"type": "number"},
                    "y": {"type": "number"},
                    "w": {"type": "number"},
                    "h": {"type": "number"},
                },
            },
            "excerpt": {"type": "string"},
            "reason": {"type": "string"},
        },
    },
)


# ---------------------------------------------------------------------------
# Helpers & Coordinate Clamping
# ---------------------------------------------------------------------------

def _finite(val, default=None):
    if val is None:
        return default
    try:
        v = float(val)
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def _clamp(val: float, lo: float = 0.0, hi: float = 1.0) -> float:
    v = _finite(val, lo)
    return max(lo, min(hi, v))


def _coord_scale(values) -> float:
    """Detect 0..100 / 0..1000 model coordinate scales (auto-routed models vary)."""
    finite = [v for v in values if v is not None]
    over = [v for v in finite if v > 1.5]
    if len(over) < 2:
        return 1.0
    maxv = max(finite)
    if maxv > 100.0:
        return 1000.0
    if maxv > 1.5:
        return 100.0
    return 1.0


def _norm_rect(raw: dict, default_w: float = 0.16, default_h: float = 0.06) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    xv = _finite(raw.get("x"), 0.3)
    yv = _finite(raw.get("y"), 0.3)
    wv = _finite(raw.get("w"), default_w)
    hv = _finite(raw.get("h"), default_h)
    scale = _coord_scale([xv, yv, wv, hv])
    if scale != 1.0:
        xv, yv, wv, hv = xv / scale, yv / scale, wv / scale, hv / scale
    x = _clamp(xv, 0.0, 0.96)
    y = _clamp(yv, 0.0, 0.94)
    w = _clamp(wv, 0.03, max(0.03, 1.0 - x))
    h = _clamp(hv, 0.025, max(0.025, 1.0 - y))
    return {"x": round(x, 4), "y": round(y, 4), "w": round(w, 4), "h": round(h, 4)}


def _clamp_point(xv, yv, default_x: float, default_y: float,
                 lo_x: float, hi_x: float, lo_y: float, hi_y: float) -> tuple[float, float]:
    x = _finite(xv, default_x)
    y = _finite(yv, default_y)
    scale = _coord_scale([x, y])
    if scale != 1.0:
        x, y = x / scale, y / scale
    return max(lo_x, min(hi_x, x)), max(lo_y, min(hi_y, y))


def _fit_json_list(items: list, max_chars: int) -> str:
    """Serialize as many list items as fit in max_chars without cutting JSON syntax."""
    out: list = []
    for it in items:
        trial = out + [it]
        if len(json.dumps(trial, ensure_ascii=False)) > max_chars:
            break
        out = trial
    return json.dumps(out, ensure_ascii=False)


def _normalize_ocr_blocks(ocr_blocks) -> list[dict]:
    """Assign every valid OCR block a unique id once, so digest and fusion agree."""
    out: list[dict] = []
    used: set[str] = set()
    for b in ocr_blocks or []:
        if not isinstance(b, dict):
            continue
        d = dict(b)
        raw_id = d.get("id")
        rid = str(raw_id).strip() if raw_id is not None else ""
        if not rid or rid in used:
            n = len(out) + 1
            while f"o{n}" in used:
                n += 1
            rid = f"o{n}"
        d["id"] = rid
        used.add(rid)
        out.append(d)
    return out


def _trim(text: str, limit: int) -> str:
    clean = " ".join(str(text or "").strip().split())
    if len(clean) <= limit:
        return clean
    cut = clean[: limit - 1].rsplit(" ", 1)[0]
    return (cut if len(cut) >= limit // 2 else clean[: limit - 1]).rstrip(" ,;:") + "…"


# ---------------------------------------------------------------------------
# Meta-Artifact Guard (never explain screenshots / cropping / overlay UI)
# ---------------------------------------------------------------------------

_META_TEXT_RE = re.compile(
    r"""
    \b(?:excerpts?|cropped|cropping|crops?|fragments?|screenshots?|screen[- ]?shots?|ocr|readability|unreadable|illegible|blurry|low[- ]resolution)\b
    | \bprose\b
    | \bpartial\s+(?:words?|text|prose|sentences?|lines?|content|letters?)\b
    | \b(?:cut[- ]?off|truncated|clipped)\b
    | \b(?:dark|light|black|white|navy)[- ]?(?:background|theme|mode|page|pdf)\b
    | \boverlays?\b
    | \bannotations?\b | \bannotated\b
    | \bcallouts?\b
    | \b(?:dashed|leader)\s+lines?\b
    | \bfloating\s+(?:cards?|labels?|badges?|pins?)\b
    | \bmentions?\b | \bmentioned\b | \bmentioning\b
    | \bvisible\s+(?:content|text|words?|region|area|portion|part|page|screen|here|on[- ]screen)\b
    | \bon[- ]screen\b
    | \bside[- ]by[- ]side\b
    | \bdiagrams?\b
    | \blayered\b
    | \bstacked\s+layers?\b
    | \bpitfalls?\b
    | \bkeep\s+in\s+view\b
    | \bmental\s+models?\b
    | \b(?:model|concept|quick)\s+comparisons?\b
    | \btrade[- ]?offs?\s+(?:callout|card|comparison|to\s+keep|view)\b
    | \b(?:correct|right|proper)\s+(?:model|approach)\s+vs\.?\b
    | \bvs\.?\s+(?:pitfall|common\s+mistake|trade[- ]?off)\b
    | \bcommon\s+(?:pitfall|mistake|error)\b
    | \bnot\s+(?:an?\s+)?equation\b
    | \b(?:text|paper|image|content)\s+(?:fragment|excerpt|snippet|crop)\b
    | \b(?:cropped|partial|cut)\s+(?:text|prose|sentences?|lines?)\b
    | \b(?:at|both)\s+edges?\b
    | \b(?:selected|circled)\s+(?:region|concept|area|content)\b
    | \bpainted\s+ink\s+selection\b
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Term-level forbidden framing words (a concept name never needs these).
_META_TERM_RE = re.compile(
    r"\b(?:excerpts?|cropped|cropping|crops?|fragments?|screenshots?|screen[- ]?shots?|regions?|texts?|papers?|prose"
    r"|images?|ocr|partial|visible|overlays?|annotations?|mentions?|diagrams?|layered|pitfalls?|trade[- ]?offs?)\b",
    re.IGNORECASE,
)


def _is_meta_text(s) -> bool:
    """True if text talks about the screenshot/cropping/OCR/readability/overlay instead of a concept."""
    if not s:
        return False
    return bool(_META_TEXT_RE.search(str(s)))


def _is_meta_term(term) -> bool:
    """True if a candidate concept term is empty or uses meta-artifact framing words."""
    if term is None:
        return True
    t = str(term).strip()
    if not t:
        return True
    return _is_meta_text(t) or bool(_META_TERM_RE.search(t))


_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def _strip_meta_sentences(text) -> str:
    """Drop sentences/lines that are meta-commentary about the image; keep the rest."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(raw) if p.strip()]
    kept = [" ".join(p.split()) for p in parts if not _is_meta_text(p)]
    return " ".join(kept)


_PROMPT_LEAD_RE = re.compile(
    r"^\s*(?:please\s+)?(?:explain|describe|summari[sz]e|define|tell\s+me\s+about"
    r"|what(?:'s|\s+is|\s+are)|how\s+(?:does|do|is)|why\s+(?:does|do|is)|show\s+me)\s+",
    re.IGNORECASE,
)
_PROMPT_GENERIC = {
    "this", "that", "it", "these", "those", "here", "help", "explain", "more",
    "details", "this concept", "the concept", "this part", "the circled part",
}


def _clean_prompt_term(prompt, max_len: int = 44) -> str | None:
    """Turn a user question like 'Explain scaled dot-product attention' into a clean concept term."""
    p = " ".join(str(prompt or "").split())
    p = _PROMPT_LEAD_RE.sub("", p).strip(" ?.!:;,")
    p = re.sub(r"^(?:the|a|an)\s+", "", p, flags=re.IGNORECASE).strip()
    if not p or p.lower() in _PROMPT_GENERIC:
        return None
    if _is_meta_term(p):
        return None
    if len(p) > max_len or len(p.split()) > 6:
        return None
    if _wants_companion(p) and len(p.split()) <= 2:
        return None
    return p[:max_len].strip()


_CONCEPT_HINTS = (
    ("Scaled dot-product attention", r"scaled\s+dot[- ]product|dot[- ]product\s+attention"),
    ("Transformer architecture", r"\btransformers?\b[^.]*\b(?:architecture|encoder|decoder|attention|model)\b"),
    ("Multi-head attention", r"multi[- ]head"),
    ("Self-attention", r"self[- ]attention"),
    ("Encoder-decoder architecture", r"encoder[- ]decoder"),
    ("Attention mechanism", r"\battention\b"),
    ("Transformer", r"\btransformers?\b"),
    ("Positional encoding", r"positional\s+encod"),
    ("Layer normalization", r"layer\s+norm"),
    ("Residual connection", r"residual\s+connect"),
    ("Feed-forward network", r"feed[- ]forward"),
    ("Gradient descent", r"gradient\s+descent"),
    ("Softmax", r"\bsoftmax\b"),
)

_TITLE_PHRASE_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9]*(?:[-'][A-Za-z0-9]+)*"
    r"(?:\s+(?:[A-Z][A-Za-z0-9]*(?:[-'][A-Za-z0-9]+)*|of|for|in|and|with)){0,3})\b"
)
_TITLE_STOP = {
    "the", "a", "an", "this", "that", "these", "those", "in", "on", "at", "for", "to", "of",
    "and", "or", "but", "if", "when", "then", "figure", "table", "section", "equation", "eq",
    "chapter", "page", "note", "notes", "example", "user", "here", "we", "it", "as", "by", "is",
    "are", "was", "were", "be", "can", "may", "will", "should", "must", "from", "into", "over",
    "under", "between", "where", "which", "while", "also", "not", "no", "yes", "there", "their",
    "they", "our", "your", "its", "has", "have", "had", "do", "does", "did", "so", "such", "more",
    "most", "less", "than", "each", "every", "all", "some", "any", "one", "two", "three",
}


def _extract_concept_phrase(text, max_len: int = 44) -> str | None:
    """Extract a clean concept name (e.g. 'Scaled dot-product attention') from extracted/OCR text."""
    clean = _strip_meta_sentences(text)
    if not clean:
        return None
    for phrase, pat in _CONCEPT_HINTS:
        if len(phrase) <= max_len and re.search(pat, clean, re.IGNORECASE):
            return phrase
    for m in _TITLE_PHRASE_RE.finditer(clean):
        words = m.group(1).split()
        while words and words[0].lower() in _TITLE_STOP:
            words = words[1:]
        phrase = " ".join(words).strip(" .,;:")
        if not phrase or _is_meta_term(phrase) or len(phrase) > max_len:
            continue
        if len(words) == 1 and len(phrase) < 4:
            continue
        return phrase
    for m in re.finditer(r"\b([A-Z][A-Za-z0-9-]{2,})\b", clean):
        w = m.group(1)
        if w.lower() in _TITLE_STOP or _is_meta_term(w):
            continue
        return w[:max_len]
    return None


def _derive_concept_term(prompt: str = "", texts=(), max_len: int = 44) -> str | None:
    """Derive a clean concept term from the user prompt and/or extracted/OCR text."""
    if prompt:
        cand = _clean_prompt_term(prompt, max_len=max_len)
        if cand:
            return cand
    for text in texts or ():
        cand = _extract_concept_phrase(text, max_len=max_len)
        if cand:
            return cand
    return None


_COMPANION_RE = re.compile(
    r"\b(?:pitfalls?|trade[- ]?offs?|compare|comparison|contrast|vs\.?|versus|mistakes?|misconceptions?|differences?)\b",
    re.IGNORECASE,
)


def _wants_companion(user_prompt: str) -> bool:
    """True only when the user explicitly asks for pitfalls/tradeoffs/compare/vs/mistake/misconception/difference."""
    return bool(_COMPANION_RE.search(str(user_prompt or "")))


def _strip_xml_decl(svg_data) -> str:
    if not svg_data:
        return ""
    s = svg_data.decode("utf-8", "replace").strip() if isinstance(svg_data, (bytes, bytearray)) else str(svg_data).strip()
    if s.startswith("<?xml"):
        idx = s.find("?>")
        if idx != -1:
            s = s[idx + 2 :].strip()
    return s


def _compile_and_lint(kind: str, term: str, items: list, meta: dict | None = None) -> tuple[str, float, list[str]]:
    safe_kind = kind if kind in KINDS else "FLOW"
    t0 = time.perf_counter_ns()
    raw_bytes = render.svg_for_uncached(safe_kind, term or "Diagram", items, meta=meta)
    t1 = time.perf_counter_ns()
    full_str = raw_bytes.decode("utf-8", "replace") if isinstance(raw_bytes, (bytes, bytearray)) else str(raw_bytes)
    violations = lint_svg(full_str)
    return _strip_xml_decl(full_str), round((t1 - t0) / 1000.0, 2), violations


def _compile_object(kind: str, term: str, items: list, meta: dict | None = None) -> str:
    """Compile the pure floating 4-tone isometric object (transparent cutout, zero card chrome).

    Shipped as ``object_svg_inline`` next to ``svg_inline``. Never raises: returns "" on failure.
    """
    safe_kind = kind if kind in KINDS else "FLOW"
    clean_items = [it for it in (items or []) if isinstance(it, dict)]
    try:
        raw = render.pure_object_svg(safe_kind, term or "Diagram", clean_items, meta=meta)
    except Exception:
        return ""
    return _strip_xml_decl(raw)


def _image_part(b64: str, mime: str = "image/jpeg") -> dict:
    clean = b64.strip()
    if clean.startswith("data:"):
        url = clean
    else:
        url = f"data:{mime};base64,{clean}"
    return {"type": "image_url", "image_url": {"url": url}}


def _ws_join(text) -> str:
    return " ".join(str(text or "").split())


def _compile_partial(
    kind: str,
    term: str,
    items: list,
    theme: str = "general",
    subtitle: str = "",
    why_here: str = "",
    hero_step: int = 0,
) -> tuple[str, float]:
    """Compile a partial (skeleton / step-by-step) 4-tone SVG while a rig plan is still streaming.

    Never raises: falls back to FLOW, then to an empty string.
    """
    safe_kind = kind if kind in KINDS else "FLOW"
    clean_items = [it for it in items if isinstance(it, dict)]
    safe_hero = hero_step if isinstance(hero_step, int) and not isinstance(hero_step, bool) and 0 <= hero_step <= 3 else 0
    meta = {
        "theme": theme if theme in RICH_THEMES else "general",
        "subtitle": subtitle or "",
        "why_here": why_here or "",
        "hero_step": safe_hero,
        "icons": [it.get("icon", "") for it in clean_items],
        "stats": [it.get("stat", "") for it in clean_items],
        "modes": [],
        "gauges": [],
    }
    t0 = time.perf_counter_ns()
    raw = None
    for k in (safe_kind, "FLOW"):
        try:
            raw = render.svg_for_uncached(k, term or "Diagram", clean_items, meta=dict(meta))
            break
        except Exception:
            raw = None
    us = round((time.perf_counter_ns() - t0) / 1000.0, 2)
    if raw is None:
        return "", us
    svg = _strip_xml_decl(raw)
    # A 0-item skeleton renders an empty <desc>; keep partial frames accessible & lint-clean.
    desc_fill = html.escape(subtitle or term or "Assembling diagram", quote=False)
    svg = svg.replace('<desc id="desc"></desc>', f'<desc id="desc">{desc_fill}</desc>', 1)
    return svg, us


# ---------------------------------------------------------------------------
# Incremental (partial-stream) JSON extraction
# ---------------------------------------------------------------------------

_JSON_STRUCT_RE = re.compile(r'["{}\[\]]')
_JSON_WS = " \t\r\n"


def _json_string_end(buf: str, i: int) -> int:
    """Given buf[i] == '"', return the index of the closing quote, or -1 if still streaming."""
    j = i + 1
    while True:
        q = buf.find('"', j)
        if q < 0:
            return -1
        k = q - 1
        backslashes = 0
        while k > i and buf[k] == "\\":
            backslashes += 1
            k -= 1
        if backslashes % 2 == 0:
            return q
        j = q + 1


def _find_top_level_value(buf: str, key: str) -> int:
    """Index of the first char of the value for a top-level `"key":`, or -1 if not streamed yet.

    Keys nested deeper than the root object (or text inside string values) never match.
    """
    depth = 0
    pos = 0
    n = len(buf)
    while True:
        m = _JSON_STRUCT_RE.search(buf, pos)
        if not m:
            return -1
        i = m.start()
        c = buf[i]
        if c == '"':
            end = _json_string_end(buf, i)
            if end < 0:
                return -1
            if depth == 1:
                k = end + 1
                while k < n and buf[k] in _JSON_WS:
                    k += 1
                if k < n and buf[k] == ":" and buf[i + 1 : end] == key:
                    k += 1
                    while k < n and buf[k] in _JSON_WS:
                        k += 1
                    return k if k < n else -1
            pos = end + 1
        elif c in "{[":
            depth += 1
            pos = i + 1
        else:
            depth -= 1
            pos = i + 1


def _extract_partial_hero_step(buf: str, max_step: int = 3) -> int:
    """Best-effort extraction of an integer hero_step from a partial JSON buffer."""
    m = re.search(r'"hero_step"\s*:\s*(-?\d+)', buf or "")
    if not m:
        return 0
    try:
        v = int(m.group(1))
    except ValueError:
        return 0
    return max(0, min(max_step, v))


def _extract_complete_json_string(buf: str, key: str) -> str | None:
    """Return the decoded top-level string value for `key` once its closing quote has streamed."""
    if not buf:
        return None
    v = _find_top_level_value(buf, key)
    if v < 0 or buf[v] != '"':
        return None
    end = _json_string_end(buf, v)
    if end < 0:
        return None
    try:
        val = json.loads(buf[v : end + 1])
    except ValueError:
        return None
    return val if isinstance(val, str) else None


def _extract_completed_array_objects(buf: str, key: str) -> list[dict]:
    """Return every fully-closed {...} object inside top-level `"key": [...]` of a partial JSON stream."""
    if not buf:
        return []
    v = _find_top_level_value(buf, key)
    if v < 0 or buf[v] != "[":
        return []
    out: list[dict] = []
    depth = 0
    start = -1
    pos = v + 1
    while True:
        m = _JSON_STRUCT_RE.search(buf, pos)
        if not m:
            break
        i = m.start()
        c = buf[i]
        if c == '"':
            end = _json_string_end(buf, i)
            if end < 0:
                break
            pos = end + 1
            continue
        if c in "{[":
            if depth == 0 and c == "{":
                start = i
            depth += 1
        else:
            if depth == 0:
                break  # closing bracket of the target array
            depth -= 1
            if depth == 0 and c == "}" and start >= 0:
                try:
                    obj = json.loads(buf[start : i + 1])
                except ValueError:
                    obj = None
                if isinstance(obj, dict):
                    out.append(obj)
                start = -1
        pos = i + 1
    return out


# ---------------------------------------------------------------------------
# Validators
# ---------------------------------------------------------------------------

def validate_vision_map(raw: dict) -> dict:
    app_context = _trim(raw.get("app_context") or "Desktop screen", 120)
    summary = _trim(raw.get("summary") or "", 180)
    free_zones = []
    for z in raw.get("free_zones") or []:
        if not isinstance(z, dict):
            continue
        r = _norm_rect(z, 0.22, 0.4)
        if r["w"] >= 0.12 and r["h"] >= 0.16:
            free_zones.append({**r, "label": _trim(z.get("label") or "Margin", 48)})
    targets = []
    for t in raw.get("targets") or []:
        if not isinstance(t, dict):
            continue
        term = _trim(t.get("term") or "", 48)
        if not term or _is_meta_term(term):
            continue
        excerpt = _trim(t.get("excerpt") or t.get("why") or term, 360)
        if _is_meta_text(excerpt):
            continue
        r = _norm_rect(t, 0.2, 0.08)
        targets.append({
            "term": term,
            **r,
            "excerpt": excerpt,
            "why": _trim(t.get("why") or "Key visual concept on screen", 110),
            "source": "vision",
        })
    return {
        "app_context": app_context,
        "summary": summary,
        "free_zones": free_zones,
        "targets": targets,
    }


def validate_ink_plan(raw: dict) -> list[dict]:
    valid_styles = {"bracket", "underline", "halo", "arrow_callout"}
    valid_colors = {"amber", "cobalt", "vermilion", "teal"}
    out = []
    for idx, a in enumerate(raw.get("annotations") or []):
        if not isinstance(a, dict):
            continue
        style = str(a.get("style") or "bracket").strip().lower()
        if style not in valid_styles:
            style = "bracket"
        color = str(a.get("color") or "amber").strip().lower()
        if color not in valid_colors:
            color = "amber"
        r = _norm_rect(a, 0.18, 0.05)
        out.append({
            "id": f"ink-{idx + 1}",
            "style": style,
            "color": color,
            **r,
            "tag": _trim(a.get("tag") or "Note", 32),
            "note": _trim(a.get("note") or "", 110),
        })
    return out


def validate_pitfall_plan(raw: dict) -> list[dict]:
    valid_sev = {"tip", "gotcha", "key"}
    out = []
    for idx, ins in enumerate(raw.get("insights") or []):
        if not isinstance(ins, dict):
            continue
        title = _trim(ins.get("title") or "", 44)
        body = _trim(ins.get("insight") or "", 180)
        if not title or not body:
            continue
        if _is_meta_text(title) or _is_meta_text(body):
            continue
        sev = str(ins.get("severity") or "key").strip().lower()
        if sev not in valid_sev:
            sev = "key"
        followups = [_trim(f, 70) for f in (ins.get("followups") or []) if str(f).strip()][:2]
        px, py = _clamp_point(ins.get("x"), ins.get("y"), 0.5, 0.35, 0.04, 0.94, 0.06, 0.86)
        out.append({
            "id": f"pin-{idx + 1}",
            "num": f"{idx + 1:02d}",
            "title": title,
            "insight": body,
            "x": round(px, 4),
            "y": round(py, 4),
            "severity": sev,
            "followups": followups,
        })
    return out


_QUICK_COLORS = ("amber", "cobalt", "vermilion", "teal")
_QUICK_STYLES = ("bracket", "underline", "halo")


def validate_quick_object(raw: dict, idx: int = 0) -> dict | None:
    """Normalize one streamed quick-explain object (returns None if unusable)."""
    if not isinstance(raw, dict):
        return None
    term = _trim(raw.get("term") or "", 38)
    if not term or _is_meta_text(term):
        return None
    color = str(raw.get("color") or "amber").strip().lower()
    if color not in _QUICK_COLORS:
        color = "amber"
    style = str(raw.get("style") or "bracket").strip().lower()
    if style not in _QUICK_STYLES:
        style = "bracket"
    hero_raw = raw.get("hero")
    quick = _trim(raw.get("quick_explain") or "", 130)
    tag = _trim(raw.get("tag") or term, 24)
    if _is_meta_text(tag) or _is_meta_text(quick):
        return None
    # Preserve an explicit rationale (e.g. from the vision planner) rather than losing it to quick_explain.
    why = _trim(raw.get("why") or "", 110)
    excerpt = _trim(raw.get("excerpt") or quick or term, 260)
    if _is_meta_text(excerpt):
        excerpt = _strip_meta_sentences(excerpt) or quick or term
    return {
        "index": idx,
        "term": term,
        "tag": tag,
        "quick_explain": quick,
        "why": why,
        "metric": _trim(raw.get("metric") or "", 18),
        "color": color,
        "style": style,
        "hero": hero_raw is True or str(hero_raw).strip().lower() == "true",
        "excerpt": excerpt,
        "anchor_rect": _norm_rect(raw, 0.18, 0.05),
    }


def validate_card_enrichment(raw: dict) -> dict:
    takeaway = _trim(raw.get("takeaway") or "", 140)
    check = _trim(raw.get("misconception_check") or "", 140)
    # Never surface meta-commentary about cropping/OCR/overlay as an insight about the concept.
    if _is_meta_text(takeaway):
        takeaway = ""
    if _is_meta_text(check):
        check = ""
    prompts = [_trim(p, 56) for p in (raw.get("drill_prompts") or []) if str(p).strip()][:2]
    while len(prompts) < 2:
        prompts.append("Show edge cases" if len(prompts) == 0 else "Compare alternatives")
    return {
        "takeaway": takeaway,
        "misconception_check": check,
        "drill_prompts": prompts,
    }


# ---------------------------------------------------------------------------
# Deterministic Target Fusion & Negative-Space Slot Allocator (<1 ms)
# ---------------------------------------------------------------------------

_WORD_RE = re.compile(r"[a-z0-9]+")


def _token_set(s: str) -> set[str]:
    return {w for w in _WORD_RE.findall(str(s or "").lower()) if len(w) > 2}


def _terms_overlap(a: str, b: str) -> bool:
    ta, tb = _token_set(a), _token_set(b)
    if not ta or not tb:
        return a.strip().lower() == b.strip().lower()
    inter = len(ta & tb)
    return (inter / min(len(ta), len(tb))) >= 0.55


def fuse_targets(
    vision_targets: list[dict],
    ocr_concepts: list[dict],
    ocr_blocks: list[dict],
    max_cards: int = 4,
) -> list[dict]:
    """Merge Vision + OCR targets, snap OCR boxes, deduplicate, and cap at max_cards."""
    ocr_by_id = {str(b.get("id")): b for b in (ocr_blocks or []) if isinstance(b, dict) and b.get("id")}
    merged: list[dict] = []

    # 1. OCR-grounded concepts first (exact pixel bounding boxes from Apple Vision)
    for c in ocr_concepts or []:
        if not isinstance(c, dict):
            continue
        term = _trim(c.get("term") or "", 48)
        if not term or _is_meta_term(term):
            continue
        raw_excerpt = _trim(c.get("excerpt") or "", 420)
        if raw_excerpt and _is_meta_text(raw_excerpt):
            continue
        ids = [str(i) for i in (c.get("ocr_ids") or []) if str(i) in ocr_by_id]
        if not ids:
            # Ungrounded OCR concepts have no trustworthy box; let Vision targets win.
            continue
        rects = [_norm_rect(ocr_by_id[i], 0.1, 0.04) for i in ids]
        x0 = min(r["x"] for r in rects)
        y0 = min(r["y"] for r in rects)
        x1 = max(r["x"] + r["w"] for r in rects)
        y1 = max(r["y"] + r["h"] for r in rects)
        if (x1 - x0) * (y1 - y0) > 0.25:
            # Ids far apart would produce a screen-covering box; keep the largest block.
            rect = max(rects, key=lambda r: r["w"] * r["h"])
        else:
            rect = _norm_rect({"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0})
        ocr_text = " ".join(str(ocr_by_id[i].get("text") or "") for i in ids)
        excerpt = _trim(raw_excerpt or ocr_text or term, 420)
        if _is_meta_text(excerpt):
            continue
        if not any(_terms_overlap(term, m["term"]) for m in merged):
            merged.append({
                "term": term,
                **rect,
                "excerpt": excerpt,
                "why": _trim(c.get("why") or "Core concept on screen", 110),
                "source": "ocr+vision",
            })

    # 2. Vision-only targets (charts, equations, UI visuals, diagrams OCR missed)
    for vt in vision_targets or []:
        if not isinstance(vt, dict):
            continue
        term = _trim(vt.get("term") or "", 48)
        if not term or _is_meta_term(term):
            continue
        excerpt = _trim(vt.get("excerpt") or vt.get("why") or term, 420)
        if _is_meta_text(excerpt):
            continue
        if any(_terms_overlap(term, m["term"]) or term.lower() == m["term"].lower() for m in merged):
            continue
        merged.append({
            "term": term,
            **_norm_rect(vt, 0.2, 0.08),
            "excerpt": excerpt,
            "why": _trim(vt.get("why") or "Visual target on screen", 110),
            "source": "vision",
        })

    # Cap first (OCR-grounded concepts come first), then sort top-to-bottom.
    limit = max(1, min(6, int(max_cards)))
    merged = merged[:limit]
    merged.sort(key=lambda t: (t["y"], t["x"]))
    return merged


def _rects_overlap(a: dict, b: dict, pad: float = 0.012) -> bool:
    return not (
        a["x"] + a["w"] + pad <= b["x"]
        or b["x"] + b["w"] + pad <= a["x"]
        or a["y"] + a["h"] + pad <= b["y"]
        or b["y"] + b["h"] + pad <= a["y"]
    )


_OCR_PAD = 0.012
_SLOT_PAD = 0.02
_OCR_OVERLAP_COST = 0.45
_OCR_OVERLAP_CAP = 3.0


def _zone_tier_penalty(zone: dict) -> float:
    """Cost bias by zone tier: open desktop wallpaper strongly preferred, rails penalized."""
    if zone.get("fallback"):
        return 0.75
    tier = str(zone.get("tier") or "").strip().lower()
    if tier == "desktop_open":
        return -0.65
    if tier == "fallback":
        return 0.75
    # window_margin / untagged default zones carry no bias
    return 0.0


def _ocr_avoid_rects(ocr_blocks: list[dict] | None) -> list[dict]:
    """Inflate OCR text boxes by 0.012 padding so slots keep a clean buffer off readable text."""
    rects: list[dict] = []
    for b in ocr_blocks or []:
        if not isinstance(b, dict):
            continue
        try:
            bx = float(b.get("x", 0.0))
            by = float(b.get("y", 0.0))
            bw = float(b.get("w", 0.1))
            bh = float(b.get("h", 0.03))
        except (TypeError, ValueError):
            continue
        if bw <= 0.0 or bh <= 0.0:
            continue
        rects.append({
            "x": bx - _OCR_PAD,
            "y": by - _OCR_PAD,
            "w": bw + 2 * _OCR_PAD,
            "h": bh + 2 * _OCR_PAD,
        })
    return rects


def allocate_screen_slots(
    free_zones: list[dict],
    targets: list[dict],
    card_w: float = 0.24,
    card_h: float = 0.29,
    ocr_blocks: list[dict] | None = None,
) -> list[dict]:
    """Allocate non-overlapping normalized screen slots for floating diagram cards.

    Zones tagged ``tier="desktop_open"`` get a strong preference (-0.65 cost) so
    objects land on open desktop wallpaper; ``window_margin`` / default zones are
    neutral and fallback rails are penalized (+0.75). Candidates overlapping OCR
    text blocks (inflated by 0.012) pay +0.45 each (capped at +3.0).
    """
    usable_zones: list[dict] = []
    for z in free_zones or []:
        if not isinstance(z, dict):
            continue
        x = _clamp(z.get("x", 0.74), 0.01, 0.98)
        y = max(0.055, _clamp(z.get("y", 0.06), 0.0, 0.84))
        x2 = min(0.99, x + _clamp(z.get("w", 0.24), 0.05, 1.0))
        y2 = min(0.84, y + _clamp(z.get("h", 0.5), 0.05, 1.0))
        if (x2 - x) >= 0.16 and (y2 - y) >= 0.20:
            usable_zones.append({
                "x": x, "y": y, "w": x2 - x, "h": y2 - y,
                "tier": z.get("tier"),
                "label": z.get("label"),
            })

    # Add safe fallback rails (right rail, then left rail) at lower priority
    fallback_rails = [
        {"x": 0.74, "y": 0.06, "w": 0.245, "h": 0.78, "fallback": True, "tier": "fallback"},
        {"x": 0.015, "y": 0.06, "w": 0.245, "h": 0.78, "fallback": True, "tier": "fallback"},
    ]
    ocr_rects = _ocr_avoid_rects(ocr_blocks)
    anchors = [_norm_rect(t, 0.14, 0.05) for t in targets]

    if not usable_zones and len(targets) >= 5:
        # Pack up to 5 cards into 3 clean rows per rail so none can collide.
        pack_h = min(card_h, (0.86 - 0.06 - 2 * _SLOT_PAD) / 3)
        rail_slots = [
            {"x": x, "y": round(0.06 + k * (pack_h + _SLOT_PAD), 4), "w": round(card_w, 4), "h": round(pack_h, 4)}
            for x in (0.735, 0.015) for k in range(3)
        ]
        packed: list[dict] = []
        used: set[int] = set()
        for i, anchor in enumerate(anchors[:5]):
            tx = anchor["x"] + anchor["w"] * 0.5
            ty = anchor["y"] + anchor["h"] * 0.5
            best_i = None
            best_cost = 1e9
            for j, s in enumerate(rail_slots):
                if j in used:
                    continue
                cost = abs((s["x"] + s["w"] * 0.5) - tx) * 0.6 + abs((s["y"] + s["h"] * 0.5) - ty)
                if cost < best_cost:
                    best_cost = cost
                    best_i = j
            if best_i is None:
                break
            used.add(best_i)
            s = dict(rail_slots[best_i])
            s["side"] = "right" if (s["x"] + s["w"] * 0.5) >= tx else "left"
            packed.append(s)
        return packed

    placed: list[dict] = []
    slots: list[dict] = []

    def _fallback_candidate(idx: int):
        """Last-resort rail placement that still avoids every already-placed card."""
        for h_try in (card_h, max(0.18, card_h * 0.8), 0.16, 0.13):
            for col in (0, 1):
                cx = 0.735 if col == 0 else 0.015
                max_y = 0.86 - h_try
                steps = int(round((max_y - 0.06) / 0.01))
                # Prefer positions near the target's vertical band, then scan all.
                ys = [0.06 + k * 0.01 for k in range(max(1, steps + 1))]
                for cy in ys:
                    cand = {
                        "x": round(cx, 4),
                        "y": round(_clamp(cy, 0.06, max(0.06, max_y)), 4),
                        "w": round(card_w, 4),
                        "h": round(h_try, 4),
                    }
                    if not any(_rects_overlap(cand, p, pad=_SLOT_PAD) for p in placed):
                        return cand
        # Fit into any remaining free vertical gap in either rail (shrink height if needed).
        for col in (0, 1):
            cx = 0.735 if col == 0 else 0.015
            rail_cards = sorted(
                (p for p in placed if abs(p["x"] - cx) < 0.02 or abs(p["x"] - (cx - 0.005)) < 0.02),
                key=lambda p: p["y"],
            )
            cursor = 0.06
            for p in rail_cards + [{"y": 0.86}]:
                gap = p["y"] - _SLOT_PAD - cursor
                if gap >= 0.05:
                    h_fit = min(card_h, gap)
                    return {
                        "x": round(cx, 4),
                        "y": round(cursor, 4),
                        "w": round(card_w, 4),
                        "h": round(h_fit, 4),
                    }
                cursor = max(cursor, p["y"] + p.get("h", 0.0) + _SLOT_PAD)
        # Extremely dense case: deterministic column stack.
        col = idx % 2
        row = idx // 2
        return {
            "x": round(0.735 if col == 0 else 0.015, 4),
            "y": round(_clamp(0.065 + row * 0.30, 0.06, 0.55), 4),
            "w": round(card_w, 4),
            "h": round(card_h, 4),
        }

    for idx, tgt in enumerate(targets):
        anchor = anchors[idx] if idx < len(anchors) else _norm_rect(tgt, 0.14, 0.05)
        tx = anchor["x"] + anchor["w"] * 0.5
        ty = anchor["y"] + anchor["h"] * 0.5

        best_cand = None
        best_cost = 1e9

        def _try_zones(zones: list[dict]):
            nonlocal best_cand, best_cost
            for z in zones:
                cw = min(card_w, z["w"])
                ch = min(card_h, z["h"])
                span_x = max(0.0, z["w"] - cw)
                span_y = max(0.0, z["h"] - ch)
                # Wider candidate search: multiple x/y positions inside large zones
                # (e.g. wide desktop_open wallpaper so 2-3 objects stack cleanly).
                if span_x <= 1e-6:
                    xs = [z["x"]]
                else:
                    n_x = max(2, int(round(span_x / 0.08)) + 1)
                    xs = [z["x"] + span_x * i / (n_x - 1) for i in range(n_x)]
                y_target = _clamp(ty - ch * 0.35, z["y"], z["y"] + span_y)
                if span_y <= 1e-6:
                    ys = [z["y"]]
                else:
                    n_y = max(3, int(round(span_y / 0.09)) + 1)
                    ys = [z["y"] + span_y * i / (n_y - 1) for i in range(n_y)]
                    ys.append(y_target)
                zone_penalty = _zone_tier_penalty(z)
                for cx in xs:
                    for cy_raw in ys:
                        cy = _clamp(cy_raw, 0.055, max(0.055, 0.84 - ch))
                        cand = {"x": round(cx, 4), "y": round(cy, 4), "w": round(cw, 4), "h": round(ch, 4)}
                        if any(_rects_overlap(cand, p, pad=_SLOT_PAD) for p in placed):
                            continue
                        overlap_anchor = 0.65 if _rects_overlap(cand, anchor, pad=0.008) else 0.0
                        overlap_other = 0.15 * sum(
                            1 for j, a in enumerate(anchors)
                            if j != idx and _rects_overlap(cand, a, pad=0.008)
                        )
                        ocr_overlaps = sum(1 for r in ocr_rects if _rects_overlap(cand, r, pad=0.0))
                        ocr_penalty = min(_OCR_OVERLAP_CAP, _OCR_OVERLAP_COST * ocr_overlaps)
                        dist = abs((cx + cw * 0.5) - tx) * 0.6 + abs((cy + ch * 0.5) - ty)
                        cost = dist + overlap_anchor + overlap_other + zone_penalty + ocr_penalty
                        if cost < best_cost:
                            best_cost = cost
                            best_cand = cand

        _try_zones(usable_zones)
        _try_zones(fallback_rails)
        if best_cand is None:
            best_cand = _fallback_candidate(idx)

        placed.append(best_cand)
        side = "right" if (best_cand["x"] + best_cand["w"] * 0.5) >= tx else "left"
        slots.append({**best_cand, "side": side})

    return slots


# ---------------------------------------------------------------------------
# Thread-safe Snapshot Store & macOS Local Capture
# ---------------------------------------------------------------------------

class SnapshotStore:
    """Thread-safe in-memory LRU store for uploaded screen snapshots."""

    def __init__(self, max_items: int = 16, ttl_seconds: float = 600.0):
        self._lock = threading.Lock()
        self._store: OrderedDict[str, dict] = OrderedDict()
        self._max_items = max_items
        self._ttl = ttl_seconds

    def put(
        self,
        image_b64: str,
        mime: str = "image/jpeg",
        width: int = 1280,
        height: int = 800,
        ocr_blocks: list | None = None,
        free_zones: list | None = None,
    ) -> str:
        snap_id = f"snap-{uuid.uuid4().hex[:10]}"
        now = time.time()
        entry = {
            "snapshot_id": snap_id,
            "image_b64": image_b64,
            "mime": mime or "image/jpeg",
            "width": int(width or 1280),
            "height": int(height or 800),
            "ocr_blocks": list(ocr_blocks or []),
            "free_zones": list(free_zones or []),
            "created_at": now,
        }
        with self._lock:
            self._prune_locked(now)
            self._store[snap_id] = entry
            self._store.move_to_end(snap_id)
            while len(self._store) > self._max_items:
                self._store.popitem(last=False)
        return snap_id

    def get(self, snap_id: str) -> dict | None:
        now = time.time()
        with self._lock:
            self._prune_locked(now)
            entry = self._store.get(snap_id)
            if entry is None:
                return None
            self._store.move_to_end(snap_id)
            return {
                **entry,
                "ocr_blocks": list(entry.get("ocr_blocks") or []),
                "free_zones": list(entry.get("free_zones") or []),
            }

    def _prune_locked(self, now: float) -> None:
        expired = [k for k, v in self._store.items() if now - v["created_at"] > self._ttl]
        for k in expired:
            del self._store[k]


_SNAPSHOT_STORE = SnapshotStore()


def get_snapshot_store() -> SnapshotStore:
    return _SNAPSHOT_STORE


def capture_local_macos_screen(max_dim: int = 1280, quality: int = 68) -> dict:
    """Capture the active macOS display via screencapture + sips into a compact JPEG."""
    if not os.path.isfile("/usr/sbin/screencapture"):
        raise RuntimeError("Local macOS screencapture is only available on macOS")
    max_dim = max(320, min(3840, int(_finite(max_dim, 1280))))
    quality = max(10, min(95, int(_finite(quality, 68))))
    with tempfile.TemporaryDirectory(prefix="honeycomb_cap_") as td:
        raw_path = os.path.join(td, "raw.jpg")
        out_path = os.path.join(td, "resized.jpg")
        subprocess.run(
            ["/usr/sbin/screencapture", "-x", "-t", "jpg", raw_path],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=6,
        )
        subprocess.run(
            [
                "/usr/bin/sips",
                "-Z",
                str(max_dim),
                "-s",
                "format",
                "jpeg",
                "-s",
                "formatOptions",
                str(quality),
                raw_path,
                "--out",
                out_path,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=6,
        )
        dim_out = subprocess.check_output(
            ["/usr/bin/sips", "-g", "pixelWidth", "-g", "pixelHeight", out_path],
            text=True,
            timeout=4,
        )
        w_m = re.search(r"pixelWidth:\s*(\d+)", dim_out)
        h_m = re.search(r"pixelHeight:\s*(\d+)", dim_out)
        width = int(w_m.group(1)) if w_m else max_dim
        height = int(h_m.group(1)) if h_m else int(max_dim * 0.65)
        with open(out_path, "rb") as fh:
            b64 = base64.b64encode(fh.read()).decode("ascii")
    return {
        "image_b64": b64,
        "mime": "image/jpeg",
        "width": width,
        "height": height,
    }


# ---------------------------------------------------------------------------
# Thread-safe Fireworks Nexus Swarm Client (model='auto' strictly)
# ---------------------------------------------------------------------------

def _offline_mode() -> bool:
    """True when live model calls are disabled (offline canvas mode)."""
    return os.environ.get("HONEYCOMB_CANVAS_OFFLINE", "").strip().lower() in (
        "1", "true", "yes", "on",
    )


class OfflineModeError(RuntimeError):
    """Raised when a live model call is attempted while offline mode is on."""


class SwarmNexusClient:
    """High-concurrency Fireworks Nexus (model='auto') client with warm HTTPS keep-alive pool."""

    def __init__(self, key: str | None = None, timeout: int = 28, pool_size: int = 32):
        if _offline_mode():
            raise OfflineModeError(
                "offline mode is enabled (HONEYCOMB_CANVAS_OFFLINE=1); live model calls are disabled"
            )
        self._key = inference.api_key(key)
        ctx = ssl.create_default_context()
        if os.path.isfile("/etc/ssl/cert.pem"):
            ctx.load_verify_locations("/etc/ssl/cert.pem")
        self._ssl_ctx = ctx
        self._timeout = timeout
        self._pool: queue.LifoQueue[http.client.HTTPSConnection] = queue.LifoQueue(maxsize=pool_size)
        # Shared opt-in attempt guard (off unless HONEYCOMB_PROVIDER_ATTEMPT_LIMIT).
        self._guard = default_attempt_guard()
        self._headers = {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + self._key,
            "Connection": "keep-alive",
        }

    def _new_conn(self) -> http.client.HTTPSConnection:
        return http.client.HTTPSConnection(inference.HOST, timeout=self._timeout, context=self._ssl_ctx)

    def prewarm(self, count: int = 16) -> int:
        target = min(count, self._pool.maxsize)
        needed = max(0, target - self._pool.qsize())
        if needed <= 0:
            return 0
        opened = 0
        lock = threading.Lock()

        def _one(_):
            nonlocal opened
            conn = self._new_conn()
            try:
                conn.connect()
                conn._hc_t = time.monotonic()
                self._pool.put_nowait(conn)
                with lock:
                    opened += 1
            except (OSError, http.client.HTTPException, queue.Full):
                try:
                    conn.close()
                except OSError:
                    pass

        with ThreadPoolExecutor(max_workers=needed) as ex:
            list(ex.map(_one, range(needed)))
        return opened

    def close(self) -> None:
        while True:
            try:
                conn = self._pool.get_nowait()
            except queue.Empty:
                break
            try:
                conn.close()
            except OSError:
                pass

    def _post(self, body_bytes: bytes) -> bytes:
        last_exc: Exception | None = None
        for attempt in range(3):
            # Opt-in attempt guard: counted BEFORE any connection is borrowed.
            rec = self._guard.before_send()
            if attempt > 0:
                # On retry, never reuse another idle socket from the pool — it may be stale too.
                conn = self._new_conn()
            else:
                conn = _take_pooled_conn(self._pool, self._new_conn)
            try:
                conn.request("POST", inference.PATH, inference.chat_body(body_bytes), self._headers)
                resp = conn.getresponse()
                raw = resp.read()
            except TimeoutError as exc:
                self._guard.after_error(rec, exc)
                try:
                    conn.close()
                except OSError:
                    pass
                last_exc = exc
                break
            except (OSError, http.client.HTTPException) as exc:
                self._guard.after_error(rec, exc)
                try:
                    conn.close()
                except OSError:
                    pass
                last_exc = exc
                if attempt == 0 and self._guard.allows_retry():
                    continue
                break
            self._guard.after_response(rec, resp.status, raw)
            if resp.status == 200:
                conn._hc_t = time.monotonic()
                try:
                    self._pool.put_nowait(conn)
                except queue.Full:
                    conn.close()
                return raw
            try:
                conn.close()
            except OSError:
                pass
            if resp.status >= 500 and attempt < 2 and self._guard.allows_retry():
                last_exc = RuntimeError(f"Nexus HTTP {resp.status}")
                continue
            if resp.status == 429 and attempt < 2 and self._guard.allows_retry():
                time.sleep(_retry_after_seconds(resp.headers, attempt))
                last_exc = RuntimeError("Nexus HTTP 429")
                continue
            raise RuntimeError(f"Nexus HTTP {resp.status}: {raw[:240]!r}")
        raise last_exc or RuntimeError("Nexus request failed")

    def chat_json(
        self,
        messages: list[dict],
        response_format: dict,
        max_tokens: int = 450,
    ) -> dict:
        payload = {
            "model": "auto",
            "temperature": 0,
            "reasoning_effort": "none",
            "max_tokens": max_tokens,
            "response_format": response_format,
            "messages": messages,
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        t0 = time.perf_counter()
        raw = self._post(body)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        parsed_resp = json.loads(raw)
        choice = (parsed_resp.get("choices") or [{}])[0]
        finish_reason = choice.get("finish_reason")
        content = (choice.get("message") or {}).get("content") or ""
        if not content:
            raise ValueError(f"Empty content from Nexus (finish_reason={finish_reason!r})")
        if finish_reason != "stop":
            raise ValueError(f"Incomplete answer from Nexus (finish_reason={finish_reason!r})")
        data = json.loads(_strip_think(content))
        usage = parsed_resp.get("usage") or {}
        pt = int(usage.get("prompt_tokens", 0))
        ct = int(usage.get("completion_tokens", 0))
        tt = int(usage.get("total_tokens", pt + ct))
        tok_per_s = round(ct / (elapsed_ms / 1000.0), 1) if elapsed_ms > 0 and ct > 0 else 0.0
        return {
            "data": data,
            "model": parsed_resp.get("model", "auto"),
            "elapsed_ms": round(elapsed_ms, 1),
            "prompt_tokens": pt,
            "completion_tokens": ct,
            "total_tokens": tt,
            "tok_per_s": tok_per_s,
        }

    @staticmethod
    def _iter_sse_lines(resp, state: dict):
        """Yield raw SSE lines straight off the socket via resp.fp.readline() (no buffering delay).

        Handles HTTP/1.1 chunked framing by hand (resp.fp bypasses http.client's decoder).
        Sets state["clean"] = True once the terminating 0-size chunk has been consumed, meaning
        the keep-alive socket can safely be returned to the pool.
        """
        fp = resp.fp
        if not getattr(resp, "chunked", False):
            while True:
                line = fp.readline()
                if not line:
                    return
                yield line
                if state.get("done"):
                    return
        pending = b""
        while True:
            size_line = fp.readline()
            if not size_line:
                break
            try:
                size = int(size_line.split(b";", 1)[0].strip() or b"0", 16)
            except ValueError:
                break
            if size == 0:
                while True:  # optional trailers, terminated by a blank line
                    trailer = fp.readline()
                    if not trailer or trailer in (b"\r\n", b"\n"):
                        break
                state["clean"] = True
                break
            data = fp.read(size)
            fp.readline()  # CRLF after chunk data
            if not data:
                break
            pending += data
            while True:
                nl = pending.find(b"\n")
                if nl < 0:
                    break
                yield pending[: nl + 1]
                pending = pending[nl + 1 :]
        if pending:
            yield pending

    def chat_json_stream(
        self,
        messages: list[dict],
        response_format: dict,
        max_tokens: int = 560,
        on_chunk=None,
    ) -> dict:
        """Streaming (SSE) strict-JSON chat call. Invokes on_chunk(buf, delta) for every content token."""
        payload = {
            "model": "auto",
            "temperature": 0,
            "reasoning_effort": "none",
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
            "response_format": response_format,
            "messages": messages,
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {**self._headers, "Accept": "text/event-stream"}
        t0 = time.perf_counter()

        conn = None
        resp = None
        rec = None
        last_exc: Exception | None = None
        for attempt in range(3):
            # Opt-in attempt guard: counted BEFORE any connection is borrowed.
            rec = self._guard.before_send()
            if attempt > 0:
                conn = self._new_conn()
            else:
                conn = _take_pooled_conn(self._pool, self._new_conn)
            try:
                conn.request("POST", inference.PATH, inference.chat_body(body), headers)
                resp = conn.getresponse()
            except TimeoutError as exc:
                self._guard.after_error(rec, exc)
                try:
                    conn.close()
                except OSError:
                    pass
                conn, resp, last_exc = None, None, exc
                break
            except (OSError, http.client.HTTPException) as exc:
                self._guard.after_error(rec, exc)
                try:
                    conn.close()
                except OSError:
                    pass
                conn, resp, last_exc = None, None, exc
                if attempt == 0 and self._guard.allows_retry():
                    continue
                break
            if resp.status == 200:
                self._guard.after_response(rec, 200)
                break
            try:
                raw = resp.read()
            except (OSError, http.client.HTTPException):
                raw = b""
            status = resp.status
            self._guard.after_response(rec, status, raw)
            try:
                conn.close()
            except OSError:
                pass
            headers_out = resp.headers
            conn, resp = None, None
            if status >= 500 and attempt < 2 and self._guard.allows_retry():
                last_exc = RuntimeError(f"Nexus HTTP {status}")
                continue
            if status == 429 and attempt < 2 and self._guard.allows_retry():
                time.sleep(_retry_after_seconds(headers_out, attempt))
                last_exc = RuntimeError("Nexus HTTP 429")
                continue
            raise RuntimeError(f"Nexus HTTP {status}: {raw[:240]!r}")
        if conn is None or resp is None:
            raise last_exc or RuntimeError("Nexus stream request failed")

        buf = ""
        usage: dict = {}
        model = "auto"
        finish_reason = None
        ttft_ms = None
        n_deltas = 0
        state: dict = {"clean": False, "done": False}
        try:
            for line in self._iter_sse_lines(resp, state):
                line = line.strip()
                if not line.startswith(b"data:"):
                    continue
                data_b = line[5:].strip()
                if data_b == b"[DONE]":
                    state["done"] = True
                    continue  # keep draining chunked framing so the socket stays reusable
                try:
                    evt = json.loads(data_b)
                except ValueError:
                    continue
                if not isinstance(evt, dict):
                    continue
                if evt.get("model"):
                    model = evt["model"]
                if evt.get("usage"):
                    usage = evt["usage"]
                choices = evt.get("choices") or []
                if not choices:
                    continue
                choice = choices[0] or {}
                if choice.get("finish_reason"):
                    finish_reason = choice["finish_reason"]
                delta = (choice.get("delta") or {}).get("content")
                if not delta:
                    continue
                if ttft_ms is None:
                    ttft_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                n_deltas += 1
                buf += delta
                if on_chunk is not None:
                    try:
                        on_chunk(buf, delta)
                    except Exception:
                        pass  # a UI callback must never kill the token stream
        except (OSError, http.client.HTTPException) as exc:
            self._guard.after_error(rec, exc)
            try:
                conn.close()
            except OSError:
                pass
            raise RuntimeError(f"Nexus stream interrupted: {type(exc).__name__}: {exc}") from exc
        self._guard.after_stream_end(rec)

        if state["clean"] and not resp.will_close:
            try:
                resp.close()
                conn._hc_t = time.monotonic()
                self._pool.put_nowait(conn)
            except (OSError, queue.Full):
                try:
                    conn.close()
                except OSError:
                    pass
        else:
            try:
                conn.close()
            except OSError:
                pass

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if not buf:
            raise ValueError(f"Empty streamed content from Nexus (finish_reason={finish_reason!r})")
        if finish_reason != "stop":
            raise ValueError(f"Incomplete streamed answer from Nexus (finish_reason={finish_reason!r})")
        data = json.loads(_strip_think(buf))
        pt = int(usage.get("prompt_tokens", 0) or 0)
        ct = int(usage.get("completion_tokens", 0) or 0) or n_deltas
        tt = int(usage.get("total_tokens", 0) or 0) or (pt + ct)
        tok_per_s = round(ct / (elapsed_ms / 1000.0), 1) if elapsed_ms > 0 and ct > 0 else 0.0
        return {
            "data": data,
            "model": model,
            "elapsed_ms": round(elapsed_ms, 1),
            "ttft_ms": ttft_ms,
            "prompt_tokens": pt,
            "completion_tokens": ct,
            "total_tokens": tt,
            "tok_per_s": tok_per_s,
        }


_CLIENT: SwarmNexusClient | None = None
_CLIENT_LOCK = threading.Lock()


def get_swarm_client() -> SwarmNexusClient:
    global _CLIENT
    if _offline_mode():
        raise OfflineModeError(
            "offline mode is enabled (HONEYCOMB_CANVAS_OFFLINE=1); live model calls are disabled"
        )
    with _CLIENT_LOCK:
        if _CLIENT is None:
            _CLIENT = SwarmNexusClient()
        return _CLIENT


def prewarm_swarm_pool(count: int = 16) -> int:
    try:
        return get_swarm_client().prewarm(count)
    except Exception:
        return 0


# ---------------------------------------------------------------------------
# Swarm Telemetry Helper
# ---------------------------------------------------------------------------

class _SwarmStats:
    def __init__(self, emit):
        self._emit = emit or (lambda _ev, _d: None)
        self._lock = threading.Lock()
        self.t0 = time.perf_counter()
        self.wave1_agents = 0
        self.wave2_agents = 0
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_tokens = 0
        self.sum_agent_ms = 0.0
        self.total_svg_us = 0.0
        self.models: set[str] = set()
        self.requested_agents = 0
        self.failed_agents = 0

    def _account_usage_locked(self, res: dict) -> None:
        self.total_prompt_tokens += int(_finite(res.get("prompt_tokens"), 0) or 0)
        self.total_completion_tokens += int(_finite(res.get("completion_tokens"), 0) or 0)
        self.total_tokens += int(_finite(res.get("total_tokens"), 0) or 0)
        self.sum_agent_ms += float(_finite(res.get("elapsed_ms"), 0.0) or 0.0)
        if res.get("model"):
            self.models.add(str(res["model"]))

    def run_agent(self, agent_id: str, role: str, wave: int, fn, finalize=None):
        """Run one agent and emit exactly one terminal ``agent_done`` for it.

        ``finalize(res)`` performs all downstream validation/compilation *before* the agent is
        reported: if it raises (malformed plan, compile error, ...) the agent is reported once
        as ``status="error"`` and counted in ``failed_agents``. Its return value is stored in
        the returned dict under ``"result"``. Callers must never emit their own ``agent_done``.
        """
        with self._lock:
            self.requested_agents += 1
        self._emit("agent_start", {"agent_id": agent_id, "role": role, "wave": wave, "status": "running"})
        t_start = time.perf_counter()
        res = None
        try:
            res = fn()
            if not isinstance(res, dict):
                raise TypeError(f"agent {agent_id} returned {type(res).__name__}, expected dict")
            if not isinstance(res.get("data"), dict):
                raise ValueError(f"agent {agent_id} returned no JSON object data")
            if finalize is not None:
                res = dict(res)
                res["result"] = finalize(res)
        except Exception as exc:
            with self._lock:
                self.failed_agents += 1
                if isinstance(res, dict):
                    # Tokens were spent even though the output was unusable.
                    self._account_usage_locked(res)
            elapsed = round((time.perf_counter() - t_start) * 1000.0, 1)
            self._emit("agent_done", {
                "agent_id": agent_id,
                "role": role,
                "wave": wave,
                "status": "error",
                "error": f"{type(exc).__name__}: {exc}",
                "elapsed_ms": elapsed,
            })
            return None
        with self._lock:
            if wave == 1:
                self.wave1_agents += 1
            else:
                self.wave2_agents += 1
            self._account_usage_locked(res)
        self._emit("agent_done", {
            "agent_id": agent_id,
            "role": role,
            "wave": wave,
            "status": "ok",
            "elapsed_ms": res.get("elapsed_ms", 0.0),
            "model": res.get("model", "auto"),
            "prompt_tokens": res.get("prompt_tokens", 0),
            "completion_tokens": res.get("completion_tokens", 0),
            "tok_per_s": res.get("tok_per_s", 0.0),
        })
        return res

    def add_svg_us(self, us: float) -> None:
        with self._lock:
            self.total_svg_us += float(us or 0.0)

    def summary(self) -> dict:
        wall_ms = round((time.perf_counter() - self.t0) * 1000.0, 1)
        with self._lock:
            prompt_tokens = self.total_prompt_tokens
            completion_tokens = self.total_completion_tokens
            total_tokens = self.total_tokens
            sum_agent_ms = self.sum_agent_ms
            total_svg_us = self.total_svg_us
            models = sorted(self.models) or ["auto"]
            wave1 = self.wave1_agents
            wave2 = self.wave2_agents
            requested = self.requested_agents
            failed = self.failed_agents
        agg_tps = round(completion_tokens / (wall_ms / 1000.0), 1) if wall_ms > 0 else 0.0
        speedup = round(sum_agent_ms / wall_ms, 2) if wall_ms > 0 and sum_agent_ms > 0 else 1.0
        return {
            "wall_ms": wall_ms,
            "total_agents": wave1 + wave2,
            "requested_agents": requested,
            "succeeded_agents": wave1 + wave2,
            "failed_agents": failed,
            "wave1_agents": wave1,
            "wave2_agents": wave2,
            "total_prompt_tokens": prompt_tokens,
            "total_completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "aggregate_tok_per_s": agg_tps,
            "total_svg_us": round(total_svg_us, 2),
            "estimated_sequential_ms": round(sum_agent_ms, 1),
            "parallel_speedup": speedup,
            "models_used": models,
            "model_requested": "auto",
        }


# ---------------------------------------------------------------------------
# Streaming Rig Builder (rig_frame → rig_step × N → validated plan)
# ---------------------------------------------------------------------------

def _clean_rig_item(raw: dict) -> dict:
    icon = str(raw.get("icon") or "").strip()
    return {
        "label": _ws_join(raw.get("label")),
        "body": _ws_join(raw.get("body")),
        "icon": icon if icon in RICH_ICONS else "",
        "stat": _trim(raw.get("stat") or "", 24),
    }


def _stream_rig_plan(
    nx,
    stats: "_SwarmStats",
    emit_fn,
    *,
    agent_id: str,
    role: str,
    wave: int,
    term: str,
    messages: list[dict],
    max_tokens: int = 540,
    ids: dict | None = None,
    t0: float | None = None,
    build=None,
):
    """Run one rig-builder agent, emitting partial 4-tone SVG frames while the plan streams.

    - "rig_frame" once kind/theme/subtitle have fully streamed (0-item skeleton SVG).
    - "rig_step" as each items[] object closes (partial SVG recompiled with items so far).
    Falls back to chat_json (replaying the final JSON through the same path) for clients
    without chat_json_stream. Plan validation, SVG compile/lint and the optional
    ``build(res, plan, svg_inline, svg_us, violations)`` callback all run inside the agent, so a
    malformed plan yields exactly one ``agent_done`` with status "error".
    Returns (res, plan, svg_inline, svg_us, violations, built) or None.
    """
    ids = dict(ids or {})
    base_t = t0 if t0 is not None else time.perf_counter()
    lock = threading.Lock()
    st = {"frame": False, "kind": "", "theme": "", "subtitle": "", "why_here": "", "hero_step": 0, "items": []}
    ctx_text = " ".join(str(m.get("content") or "") for m in (messages or []) if isinstance(m, dict))

    def _ms() -> float:
        return round((time.perf_counter() - base_t) * 1000.0, 1)

    def _meta_now() -> dict:
        return {
            "theme": st["theme"],
            "subtitle": st["subtitle"],
            "why_here": st["why_here"],
            "hero_step": st["hero_step"],
        }

    def _on_chunk(buf: str, delta: str) -> None:
        with lock:
            just_framed = False
            if not st["frame"]:
                kind = _extract_complete_json_string(buf, "kind")
                theme = _extract_complete_json_string(buf, "theme") if kind is not None else None
                subtitle = _extract_complete_json_string(buf, "subtitle") if theme is not None else None
                if kind is None or theme is None or subtitle is None:
                    return
                st["kind"] = kind if kind in KINDS else "FLOW"
                st["theme"] = theme if theme in RICH_THEMES else "general"
                st["kind"], st["theme"] = _coerce_kind_theme(st["kind"], st["theme"], ctx_text)
                st["subtitle"] = _trim(subtitle, 75)
                st["frame"] = True
                just_framed = True
                why = _extract_complete_json_string(buf, "why_here")
                if why is not None:
                    st["why_here"] = _trim(why, 60)
                st["hero_step"] = _extract_partial_hero_step(buf)
                svg, us = _compile_partial(
                    st["kind"], term, [], st["theme"], st["subtitle"], st["why_here"], st["hero_step"]
                )
                stats.add_svg_us(us)
                obj_svg = _compile_object(st["kind"], term, [], _meta_now())
                emit_fn("rig_frame", {
                    **ids,
                    "agent_id": agent_id,
                    "term": term,
                    "kind": st["kind"],
                    "theme": st["theme"],
                    "subtitle": st["subtitle"],
                    "why_here": st["why_here"],
                    "hero_step": st["hero_step"],
                    "svg_inline": svg,
                    "object_svg_inline": obj_svg,
                    "svg_us": us,
                    "elapsed_ms": _ms(),
                })
            else:
                if not st["why_here"]:
                    why = _extract_complete_json_string(buf, "why_here")
                    if why is not None:
                        st["why_here"] = _trim(why, 60)
                st["hero_step"] = _extract_partial_hero_step(buf)
            if not (just_framed or "}" in delta):
                return
            raw_items = _extract_completed_array_objects(buf, "items")
            while len(st["items"]) < min(4, len(raw_items)):
                item = _clean_rig_item(raw_items[len(st["items"])])
                st["items"].append(item)
                svg, us = _compile_partial(
                    st["kind"], term, list(st["items"]), st["theme"], st["subtitle"],
                    st["why_here"], st["hero_step"],
                )
                stats.add_svg_us(us)
                obj_svg = _compile_object(st["kind"], term, list(st["items"]), _meta_now())
                emit_fn("rig_step", {
                    **ids,
                    "agent_id": agent_id,
                    "step_index": len(st["items"]) - 1,
                    "item": item,
                    "items_so_far": len(st["items"]),
                    "why_here": st["why_here"],
                    "hero_step": st["hero_step"],
                    "svg_inline": svg,
                    "object_svg_inline": obj_svg,
                    "svg_us": us,
                    "elapsed_ms": _ms(),
                })

    def _call():
        stream_fn = getattr(nx, "chat_json_stream", None)
        if callable(stream_fn):
            res = stream_fn(messages, RICH_RESPONSE_FORMAT, max_tokens=max_tokens, on_chunk=_on_chunk)
        else:
            res = nx.chat_json(messages, RICH_RESPONSE_FORMAT, max_tokens=max_tokens)
        data = res.get("data") if isinstance(res, dict) else None
        if isinstance(data, dict):
            # Replay the final JSON: catches non-streaming clients and anything the incremental parser missed.
            try:
                _on_chunk(json.dumps(data, ensure_ascii=False), "}")
            except Exception:
                pass
        return res

    def _finalize(res: dict):
        plan, svg_inline, svg_us, violations = _rich_finalize(res, term, ctx_text)
        built = build(res, plan, svg_inline, svg_us, violations) if build is not None else None
        return plan, svg_inline, svg_us, violations, built

    res = stats.run_agent(agent_id, role, wave, _call, _finalize)
    if not res:
        return None
    plan, svg_inline, svg_us, violations, built = res["result"]
    stats.add_svg_us(svg_us)
    return res, plan, svg_inline, svg_us, violations, built


_PHYSICAL_KINDS = ("MECHANISM", "CYCLE", "CIRCUIT", "WAVE", "STATES")
_ABSTRACT_WORDS_RE = re.compile(
    r"\b(transformer|attention|encoder|decoder|token|embedding|neural|model|layer|softmax|query|key|value|"
    r"gradient|loss|training|inference|cache|memory|algorithm|function|variable|equation|matrix|vector|"
    r"probability|statistic|regression|integral|derivative|theorem|supply|demand|surplus|price|market|"
    r"econom|graph|node|pipeline|api|code|class|thread|lock|database|sql|http|json|software|compiler|"
    r"distributed|microservice|architecture|self-attention|multi-head)\b", re.I)
_PHYSICAL_WORDS_RE = re.compile(
    r"\b(pump|compressor|refrigerant|evaporat|condens|valve|coil|motor|rotor|impeller|shredder|disposal|"
    r"turbine|engine|piston|circuit|voltage|current|resistor|capacitor|transistor|induct|magnetic|flux|"
    r"wave|frequency|phase|amplitude|oscillat|interference|acoustic|sound|pressure|temperature|thermal|"
    r"heat|boil|freeze|hibernat|torpor|heart rate|metabolism|cell|muscle|protein|enzyme|battery|antenna|"
    r"photon|lens|optics|chemical|reaction|molecule|atom)\b", re.I)


def _is_abstract_context(text: str) -> bool:
    t = str(text or "")
    abstract = len(_ABSTRACT_WORDS_RE.findall(t))
    physical = len(_PHYSICAL_WORDS_RE.findall(t))
    return abstract >= 2 and abstract > physical


def _coerce_kind_theme(kind: str, theme: str, context: str) -> tuple[str, str]:
    """Keep diagram metaphors relevant: software/ML/math concepts never use physical benchtop rigs."""
    if kind in _PHYSICAL_KINDS and _is_abstract_context(context):
        low = str(context or "").lower()
        if any(w in low for w in ("layer", "stack", "encoder", "decoder", "architecture", "pipeline", "hierarchy")):
            return "STACK", "compute"
        return "FLOW", "compute"
    return kind, theme


def _rich_finalize(res: dict, term: str, context: str = ""):
    """Validate a RichDiagramPlan response and compile/lint it. Raises on any malformed plan."""
    data = res.get("data")
    if isinstance(data, dict) and context:
        k2, t2 = _coerce_kind_theme(str(data.get("kind") or "").upper(), str(data.get("theme") or "general"), context)
        if k2 != str(data.get("kind") or "").upper() or t2 != str(data.get("theme") or "general"):
            data = dict(data)
            data["kind"] = k2
            data["theme"] = t2
    plan = validate_rich_plan(data)
    svg_inline, svg_us, violations = _compile_and_lint(plan["kind"], term, plan["items"], meta=plan.get("meta"))
    return plan, svg_inline, svg_us, violations


# ---------------------------------------------------------------------------
# Pipeline 1: Stream-first Full-Screen Swarm (quick objects → hero rigs)
# ---------------------------------------------------------------------------

def stream_screen_swarm(
    image_b64: str,
    mime: str = "image/jpeg",
    ocr_blocks: list | None = None,
    free_zones: list | None = None,
    user_prompt: str = "",
    max_cards: int = 4,
    emit=None,
    client: SwarmNexusClient | None = None,
    hero_limit: int = 3,
) -> dict:
    """Stream-first Fireworks Nexus (model='auto') swarm over a screen capture.

    Event timeline:
      scan_pulse (0 ms) → quick_object per object as it closes in the token stream →
      rig_frame / rig_step / diagram_card + card_enrichment for up to ``hero_limit`` (≤3) hero
      objects (submitted mid-stream, without waiting for the quick scan to finish) →
      ink_layer / insights (parallel) → plan_ready → swarm_done (with ttfpo_ms).
    If the quick scan yields nothing, falls back to the legacy Vision Scout + OCR Curator fusion.
    """
    emit_fn = emit or (lambda _ev, _d: None)
    nx = client or get_swarm_client()
    stats = _SwarmStats(emit_fn)
    emit_fn("scan_pulse", {"elapsed_ms": 0.0, "phase": "scan", "model_requested": "auto"})

    def _ms() -> float:
        return round((time.perf_counter() - stats.t0) * 1000.0, 1)

    ocr_blocks = _normalize_ocr_blocks(ocr_blocks)
    local_free_zones = []
    for z in free_zones or []:
        if not isinstance(z, dict):
            continue
        r = _norm_rect(z, 0.22, 0.4)
        if r["w"] >= 0.12 and r["h"] >= 0.16:
            entry = {**r, "label": _trim(z.get("label") or "Margin", 48)}
            if z.get("tier"):
                entry["tier"] = z.get("tier")
            local_free_zones.append(entry)
    max_cards = max(1, min(5, int(_finite(max_cards, 4) or 4)))

    # Compact OCR digest for text/hybrid agents
    ocr_lines = []
    for b in ocr_blocks[:90]:
        txt = _trim(b.get("text") or "", 110)
        if not txt:
            continue
        ocr_lines.append({
            "id": str(b.get("id")),
            "t": txt,
            "x": round(_clamp(b.get("x", 0.0)), 3),
            "y": round(_clamp(b.get("y", 0.0)), 3),
            "w": round(_clamp(b.get("w", 0.1)), 3),
            "h": round(_clamp(b.get("h", 0.03)), 3),
        })
    ocr_json = json.dumps(ocr_lines[:65], ensure_ascii=False)
    img_part = _image_part(image_b64, mime) if image_b64 else None
    focus_note = f"\nUser focus request: {user_prompt.strip()}" if user_prompt.strip() else ""

    # ---- Wave 1: 4 concurrent perception & annotation agents ----
    def _vision_scout():
        prompt = (
            "Analyze this live desktop screen. Coordinates are normalized 0..1 with top-left origin (0,0). "
            "1) Identify app_context and a crisp 1-line summary. "
            "2) Find 1-3 empty negative-space free_zones (margins/whitespace where floating 24%-wide cards fit without covering text/code). "
            "3) Identify 2-4 visual or conceptual targets (mechanisms, equations, algorithms, architecture blocks, charts, bugs, key concepts) worth illustrating with exact normalized boxes and rich factual excerpts. "
            "Explain real technical concepts, mechanisms, or code constructs. term must be the concept name (<=38 chars, e.g. 'Transformer architecture', 'Scaled dot-product attention'). "
            "NEVER produce targets whose term or excerpt is about the screenshot, cropping, OCR, partial words, dark/light background, readability, or Honeycomb annotations; skip unreadable regions. "
            "Ignore Honeycomb overlay UI (floating cards, pins, dashed leader lines, circled badges)."
            + focus_note
        )
        content = [{"type": "text", "text": prompt}]
        if img_part:
            content.append(img_part)
        return nx.chat_json(
            [{"role": "user", "content": content}],
            SCREEN_VISION_SCHEMA,
            max_tokens=960,
        )

    def _ocr_curator():
        if ocr_lines:
            prompt = (
                "You are a spatial reading curator. Given OCR text blocks with normalized coordinates (top-left origin), "
                "select 2-4 highest-leverage technical/scientific/engineering concepts, mechanisms, or code constructs worth illustrating. "
                "term must be the concept name (<=38 chars, e.g. 'Transformer architecture', 'Scaled dot-product attention'). "
                "Explain real technical concepts only: NEVER return concepts whose term or excerpt is about the screenshot, cropping, OCR, partial words, readability, background, or Honeycomb annotations; skip unreadable fragments. "
                "Reference the exact ocr_ids for each concept and provide a self-contained excerpt."
                + focus_note
                + f"\nOCR blocks:\n{ocr_json}"
            )
            return nx.chat_json(
                [{"role": "user", "content": prompt}],
                OCR_CONCEPT_SCHEMA,
                max_tokens=760,
            )
        # Fallback multimodal detail scout when no OCR blocks were provided (e.g. pure browser canvas)
        prompt = (
            "Inspect the fine details of this screen (formulas, code lines, labels, technical terms). "
            "Return 2-3 specific, high-value technical targets with exact normalized bounding boxes (top-left origin 0..1) and detailed excerpts. "
            "Explain real technical concepts, mechanisms, or code constructs; term must be the concept name (<=38 chars). "
            "NEVER produce targets whose term or excerpt is about the screenshot, cropping, OCR, partial words, readability, background, or Honeycomb annotations; skip unreadable regions. "
            "Ignore Honeycomb overlay UI (floating cards, pins, dashed leader lines, circled badges)."
            + focus_note
        )
        content = [{"type": "text", "text": prompt}]
        if img_part:
            content.append(img_part)
        return nx.chat_json(
            [{"role": "user", "content": content}],
            SCREEN_VISION_SCHEMA,
            max_tokens=900,
        )

    def _ink_annotator():
        prompt = (
            "You are an architectural technical illustrator painting crisp ink markup directly onto a live screen. "
            "Choose 3-5 exact regions on screen (normalized 0..1, top-left origin) to mark with a bracket, underline, halo, or arrow_callout. "
            "Keep each tag <= 26 chars (punchy label like 'Key bottleneck', 'Reversing valve', 'Race condition') and note <= 80 chars. "
            "Vary colors thoughtfully (amber for key concepts, cobalt for structure/flow, vermilion for warnings/bugs, teal for metrics). "
            "Labels and notes must name real concepts or sub-parts of the content; NEVER annotate cropping, partial words, readability, background, OCR, or Honeycomb overlay UI (floating cards, pins, dashed leader lines, badges)."
            + focus_note
        )
        if ocr_lines:
            prompt += f"\nOCR hints (use for exact boxes):\n{_fit_json_list(ocr_lines[:40], 2800)}"
        content = [{"type": "text", "text": prompt}]
        if img_part:
            content.append(img_part)
        return nx.chat_json(
            [{"role": "user", "content": content}],
            INK_ANNOTATION_SCHEMA,
            max_tokens=760,
        )

    def _pitfall_critic():
        prompt = (
            "You are a sharp technical reviewer looking at this live screen. "
            "Spot 2-3 subtle gotchas, hidden assumptions, edge cases, or 'Wait—notice this!' insights grounded strictly in the visible concept's content. "
            "Insights must explain a real technical point — NEVER about cropping, OCR, partial words, readability, background, or Honeycomb annotations. Ignore Honeycomb overlay UI. "
            "Anchor each insight to a normalized (x, y) coordinate (0..1, top-left origin) and include 1-2 short follow-up questions."
            + focus_note
        )
        if ocr_lines and not img_part:
            prompt += f"\nVisible OCR text:\n{_fit_json_list(ocr_lines[:40], 1800)}"
        content = [{"type": "text", "text": prompt}]
        if img_part:
            content.append(img_part)
        return nx.chat_json(
            [{"role": "user", "content": content}],
            PITFALL_SCHEMA,
            max_tokens=680,
        )

    def _quick_messages() -> list[dict]:
        prompt = (
            "You are Honeycomb Lens quick-scan, annotating a live desktop screen in real time. "
            "Coordinates are normalized 0..1 with top-left origin (0,0). "
            "Return app_context (<=60 chars) and 3-5 objects worth explaining (mechanisms, equations, algorithms, "
            "code constructs, charts, architecture blocks, key terms), most important first. "
            "Explain real concepts, mechanisms, and code constructs only: term must be the concept name (<=38 chars, e.g. 'Transformer architecture', 'Scaled dot-product attention'). "
            "NEVER produce objects whose term, tag, or explanation is about the screenshot, cropping, OCR, partial words, dark/light background, readability, or Honeycomb annotations; skip unreadable regions. "
            "Ignore Honeycomb overlay UI (floating cards, pins, dashed leader lines, circled badges). "
            "For each object give an exact bounding box (x, y, w, h), term (<=38 chars), tag (<=24 chars, punchy), "
            "quick_explain (1-2 crisp COMPLETE sentences, 60-130 chars, never cut off mid-thought; state a fact about the concept: what it is, how it works, or why it matters), "
            "metric (a concrete number/stat <=18 chars, e.g. '120V AC', 'up to 200°C', '3-4x COP', or ''), "
            "color (amber=key concept, cobalt=structure/flow, vermilion=warning/bug, teal=metric), "
            "style (bracket/underline/halo), hero=true for the 1-3 objects that most deserve a full 3D diagram "
            "(use 3 only on wide, content-rich screens), "
            "and excerpt (<=260 chars of factual context visible on screen)."
            + focus_note
        )
        if ocr_lines:
            prompt += f"\nOCR hints (use for exact boxes):\n{_fit_json_list(ocr_lines[:40], 2400)}"
        content = [{"type": "text", "text": prompt}]
        if img_part:
            content.append(img_part)
        return [{"role": "user", "content": content}]

    # ---- Shared streaming state (mutated from the quick-scan thread and the main thread) ----
    # Up to 3 model-flagged heroes (wide 4K screens showcase 2-3 floating 3D sculptures);
    # non-hero top-up after the scan only guarantees a floor of 2 rigs.
    try:
        hero_cap = int(hero_limit) if hero_limit is not None else 3
    except (TypeError, ValueError):
        hero_cap = 3
    rig_budget = max(1, min(3, hero_cap, max_cards))
    topup_floor = min(2, rig_budget)
    lock = threading.RLock()
    zones: list[dict] = list(local_free_zones)
    st = {"app_context": "", "summary": "", "raw_seen": 0, "ttfpo_ms": None}
    records: list[dict] = []
    targets: list[dict] = []
    slots: list[dict] = []
    launched: list[str] = []
    task_futs: list = []
    cards_out: list[dict] = []
    ink_annotations: list[dict] = []
    insights: list[dict] = []
    pool_box: list[ThreadPoolExecutor] = []

    def _public(rec: dict) -> dict:
        return {
            "object_id": rec["object_id"],
            "index": rec["index"],
            "term": rec["term"],
            "tag": rec["tag"],
            "quick_explain": rec["quick_explain"],
            "metric": rec["metric"],
            "color": rec["color"],
            "style": rec["style"],
            "hero": rec["hero"],
            "anchor_rect": rec["anchor_rect"],
            "slot": rec["slot"],
        }

    def _add_object(raw: dict) -> dict | None:
        """Validate, clamp, allocate a non-overlapping slot, and emit quick_object (lock held)."""
        if len(records) >= 5:
            return None
        obj = validate_quick_object(raw, idx=len(records))
        if obj is None:
            return None
        tgt = {
            "term": obj["term"],
            **obj["anchor_rect"],
            "excerpt": obj["excerpt"],
            "why": obj.get("why") or obj["quick_explain"] or obj["tag"],
            "source": str(raw.get("source") or "quick"),
        }
        targets.append(tgt)
        # allocate_screen_slots is greedy & order-stable, so earlier slots never move.
        slot = allocate_screen_slots(zones, targets, ocr_blocks=ocr_blocks)[-1]
        slots.append(slot)
        rec = {
            **obj,
            "object_id": f"obj-{obj['index'] + 1}",
            "card_id": f"card-{obj['index'] + 1}",
            "slot": slot,
            "target": tgt,
            "card_sent": False,
            "enrichment_pending": None,
        }
        records.append(rec)
        elapsed = _ms()
        if st["ttfpo_ms"] is None:
            st["ttfpo_ms"] = elapsed
        emit_fn("quick_object", {**_public(rec), "elapsed_ms": elapsed})
        return rec

    def _launch(rec: dict) -> None:
        """Submit streaming rig-builder + critic for one object onto the live pool (lock held)."""
        if rec["object_id"] in launched or not pool_box:
            return
        launched.append(rec["object_id"])
        task_futs.append(pool_box[0].submit(_rig_task, rec))
        task_futs.append(pool_box[0].submit(_critic_task, rec))

    def _ingest(raw_objs: list) -> None:
        with lock:
            for raw in raw_objs[st["raw_seen"]:]:
                st["raw_seen"] += 1
                rec = _add_object(raw) if isinstance(raw, dict) else None
                if rec and rec["hero"] and len(launched) < rig_budget:
                    _launch(rec)

    def _set_context(ctx) -> None:
        with lock:
            if st["app_context"] or not ctx:
                return
            raw_ctx = _trim(ctx, 120)
            cleaned = _strip_meta_sentences(raw_ctx) or "Desktop screen"
            st["app_context"] = _trim(cleaned, 120)
            emit_fn("scan_context", {"app_context": st["app_context"], "elapsed_ms": _ms()})

    def _on_quick_chunk(buf: str, delta: str) -> None:
        if not st["app_context"]:
            _set_context(_extract_complete_json_string(buf, "app_context"))
        if "}" not in delta:
            return
        objs = _extract_completed_array_objects(buf, "objects")
        if len(objs) > st["raw_seen"]:
            _ingest(objs)

    def _quick_agent():
        stream_fn = getattr(nx, "chat_json_stream", None)
        if callable(stream_fn):
            res = stream_fn(_quick_messages(), QUICK_OBJECTS_SCHEMA, max_tokens=560, on_chunk=_on_quick_chunk)
        else:
            res = nx.chat_json(_quick_messages(), QUICK_OBJECTS_SCHEMA, max_tokens=560)
        data = res.get("data") if isinstance(res, dict) else None
        if isinstance(data, dict):
            _set_context(data.get("app_context"))
            objs = data.get("objects")
            if isinstance(objs, list):
                _ingest(objs)
        return res

    def _ink_task():
        res = stats.run_agent(
            "ink-annotator", "Ink Annotator", 1, _ink_annotator, lambda r: validate_ink_plan(r["data"])
        )
        if not res:
            return None
        anns = res["result"]
        with lock:
            ink_annotations[:] = anns
        emit_fn("ink_layer", {"annotations": anns, "elapsed_ms": res["elapsed_ms"]})
        return None

    def _pitfall_task():
        res = stats.run_agent(
            "pitfall-critic", "Pitfall Critic", 1, _pitfall_critic, lambda r: validate_pitfall_plan(r["data"])
        )
        if not res:
            return None
        ins = res["result"]
        with lock:
            insights[:] = ins
        emit_fn("insights", {"insights": ins, "elapsed_ms": res["elapsed_ms"]})
        return None

    def _rig_task(rec: dict):
        idx = rec["index"]
        tgt = rec["target"]
        clean_ctx = _strip_meta_sentences(st["app_context"])
        excerpt = f"Screen context: {clean_ctx}. {tgt['excerpt']}" if clean_ctx else tgt["excerpt"]
        if user_prompt.strip():
            excerpt += f"\nUser focus: {user_prompt.strip()}"
        messages = [
            {"role": "system", "content": RICH_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps({"term": rec["term"], "excerpt": excerpt[:1800]}, ensure_ascii=False)},
        ]
        def _build_card(res, plan, svg_inline, svg_us, violations):
            return {
                "card_id": rec["card_id"],
                "object_id": rec["object_id"],
                "index": idx,
                "term": rec["term"],
                "why": tgt.get("why", ""),
                "anchor_rect": rec["anchor_rect"],
                "slot": rec["slot"],
                "kind": plan["kind"],
                "theme": plan["theme"],
                "subtitle": plan["subtitle"],
                "why_here": plan.get("why_here", ""),
                "hero_step": plan.get("hero_step", 0),
                "items": plan["items"],
                "modes": plan["modes"],
                "gauges": plan["gauges"],
                "meta": plan["meta"],
                "svg_inline": svg_inline,
                "object_svg_inline": _compile_object(plan["kind"], rec["term"], plan["items"], plan.get("meta")),
                "svg_us": svg_us,
                "lint_ok": len(violations) == 0,
                "lint_violations": violations,
                "streamed": True,
                "model": res["model"],
                "elapsed_ms": res["elapsed_ms"],
                "ready_ms": _ms(),
                "tokens": res["total_tokens"],
            }

        out = _stream_rig_plan(
            nx, stats, emit_fn,
            agent_id=f"rig-{idx + 1}",
            role=f"Rig #{idx + 1}",
            wave=2,
            term=rec["term"],
            messages=messages,
            max_tokens=540,
            ids={"object_id": rec["object_id"], "card_id": rec["card_id"], "index": idx, "slot": rec["slot"]},
            t0=stats.t0,
            build=_build_card,
        )
        if not out:
            return None
        card = out[-1]
        with lock:
            cards_out.append(card)
        emit_fn("diagram_card", card)
        # Card now exists in the client; flush any critic enrichment that arrived early.
        with lock:
            rec["card_sent"] = True
            pending_enrichment = rec.get("enrichment_pending")
            rec["enrichment_pending"] = None
        if pending_enrichment:
            emit_fn("card_enrichment", pending_enrichment)
        return card

    def _critic_task(rec: dict):
        idx = rec["index"]
        tgt = rec["target"]
        prompt = (
            f"Concept: {rec['term']}\nContext: {_strip_meta_sentences(st['app_context'])}\n"
            f"Excerpt: {tgt['excerpt'][:900]}\n"
            "Everything must be about the technical concept itself — never about cropping, OCR, partial words, readability, or Honeycomb annotations. "
            "Return JSON with: 1) a crisp 1-sentence takeaway (<=120 chars), "
            "2) a misconception_check (<=120 chars) warning against a common mistake, "
            "and 3) exactly 2 short drill_prompts (<=44 chars each) to explore deeper."
        )

        def _call():
            return nx.chat_json(
                [{"role": "user", "content": prompt}],
                CARD_ENRICHMENT_SCHEMA,
                max_tokens=220,
            )

        res = stats.run_agent(
            f"critic-{idx + 1}", f"Critic #{idx + 1}", 2, _call, lambda r: validate_card_enrichment(r["data"])
        )
        if not res:
            return None
        enrichment = res["result"]
        payload = {
            "card_id": rec["card_id"],
            "object_id": rec["object_id"],
            **enrichment,
            "elapsed_ms": res["elapsed_ms"],
        }
        with lock:
            if rec.get("card_sent"):
                emit_now = True
            else:
                rec["enrichment_pending"] = payload
                emit_now = False
        if emit_now:
            emit_fn("card_enrichment", payload)
        return payload

    def _safe_result(fut):
        if fut is None:
            return None
        try:
            return fut.result()
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=12) as pool:
        pool_box.append(pool)
        f_quick = pool.submit(stats.run_agent, "quick-objects", "Quick Objects", 1, _quick_agent)
        f_ink = pool.submit(_ink_task) if (img_part or ocr_lines) else None
        f_pit = pool.submit(_pitfall_task) if (img_part or ocr_lines) else None
        _safe_result(f_quick)

        # Stream finished with fewer than 2 heroes → top up with the earliest objects.
        with lock:
            for rec in records:
                if len(launched) >= topup_floor:
                    break
                _launch(rec)
            have_objects = bool(records)

        if not have_objects:
            # ---- Legacy fallback: Vision Scout + OCR Curator → deterministic fusion ----
            vision_map = {"app_context": "Desktop", "summary": "", "free_zones": [], "targets": []}
            ocr_concepts: list[dict] = []
            extra_vision_targets: list[dict] = []
            # Vision agents need an image; without one only the OCR curator can ground targets.
            def _finalize_ocr(r: dict):
                if ocr_lines:
                    raw_concepts = r["data"].get("concepts")
                    if raw_concepts is None:
                        return []
                    if not isinstance(raw_concepts, list):
                        raise ValueError("concepts must be a list")
                    return raw_concepts
                return validate_vision_map(r["data"]).get("targets") or []

            f_vis = (
                pool.submit(
                    stats.run_agent, "vision-scout", "Vision Scout", 1, _vision_scout,
                    lambda r: validate_vision_map(r["data"]),
                )
                if img_part
                else None
            )
            f_ocr = (
                pool.submit(
                    stats.run_agent,
                    "ocr-curator" if ocr_lines else "detail-scout",
                    "OCR Curator" if ocr_lines else "Detail Scout",
                    1,
                    _ocr_curator,
                    _finalize_ocr,
                )
                if (img_part or ocr_lines)
                else None
            )
            r_vis = _safe_result(f_vis)
            if r_vis:
                vision_map = r_vis["result"]
            r_ocr = _safe_result(f_ocr)
            if r_ocr:
                if ocr_lines:
                    ocr_concepts = r_ocr["result"]
                else:
                    extra_vision_targets = r_ocr["result"]
            combined_vision_targets = list(vision_map.get("targets") or []) + extra_vision_targets
            fused = fuse_targets(combined_vision_targets, ocr_concepts, ocr_blocks, max_cards=max_cards)
            if not fused and user_prompt.strip():
                pterm = _clean_prompt_term(user_prompt, max_len=44)
                if pterm and not _is_meta_term(pterm):
                    fused = [{
                        "term": pterm,
                        "x": 0.35,
                        "y": 0.3,
                        "w": 0.25,
                        "h": 0.08,
                        "excerpt": _strip_meta_sentences(f"{vision_map.get('summary', '')} {user_prompt}").strip() or pterm,
                        "why": "User request",
                        "source": "prompt",
                    }]
            _set_context(vision_map.get("app_context"))
            with lock:
                st["summary"] = vision_map.get("summary", "")
                zones.extend(vision_map.get("free_zones") or [])
                for t in fused:
                    why = t.get("why", "")
                    explain = why if not _is_meta_text(why) else t.get("excerpt", "")
                    rec = _add_object({
                        "term": t["term"],
                        "x": t["x"], "y": t["y"], "w": t["w"], "h": t["h"],
                        "tag": t["term"],
                        "quick_explain": explain,
                        "why": why,
                        "metric": "",
                        "color": "amber",
                        "style": "bracket",
                        "hero": True,
                        "excerpt": t.get("excerpt", ""),
                        "source": t.get("source", "vision"),
                    })
                    if rec and len(launched) < rig_budget:
                        _launch(rec)

        with lock:
            plan_payload = {
                "app_context": st["app_context"],
                "summary": st["summary"],
                "free_zones": list(zones),
                "targets": list(targets),
                "slots": list(slots),
                "quick_objects": [_public(r) for r in records],
                "ttfpo_ms": st["ttfpo_ms"],
            }
            pending = list(task_futs)
        emit_fn("plan_ready", plan_payload)

        # All launches are done (only the finished quick-scan thread and this thread ever submit).
        for fut in pending:
            _safe_result(fut)
        _safe_result(f_ink)
        _safe_result(f_pit)

    cards_out.sort(key=lambda c: c.get("index", 0))
    summary = stats.summary()
    summary["ttfpo_ms"] = st["ttfpo_ms"]
    summary["quick_objects"] = len(records)
    emit_fn("swarm_done", summary)
    return {
        "app_context": st["app_context"],
        "summary": st["summary"],
        "quick_objects": [_public(r) for r in records],
        "annotations": ink_annotations,
        "insights": insights,
        "cards": cards_out,
        "ttfpo_ms": st["ttfpo_ms"],
        "stats": summary,
    }


# ---------------------------------------------------------------------------
# Pipeline 2: Circle-to-Explain & Interpret-My-Ink Swarm (5 concurrent agents)
# ---------------------------------------------------------------------------

def stream_region_swarm(
    crop_b64: str,
    mime: str = "image/jpeg",
    crop_rect: dict | None = None,
    full_b64: str = "",
    ocr_text: str = "",
    user_prompt: str = "",
    has_user_ink: bool = False,
    emit=None,
    client: SwarmNexusClient | None = None,
) -> dict:
    """5-agent parallel Fireworks Nexus Vision + Diagram swarm on a circled/painted screen region."""
    emit_fn = emit or (lambda _ev, _d: None)
    nx = client or get_swarm_client()
    stats = _SwarmStats(emit_fn)
    anchor = _norm_rect(crop_rect or {"x": 0.3, "y": 0.3, "w": 0.25, "h": 0.2}, 0.2, 0.15)
    crop_part = _image_part(crop_b64, mime)
    ink_note = (
        " The user has painted colored freehand ink (circles, underlines, arrows, or sketches) directly on top of the screen—read BOTH the underlying content AND what the user's ink is pointing at or asking!"
        if has_user_ink
        else ""
    )
    prompt_note = f"\nUser question: {user_prompt.strip()}" if user_prompt.strip() else ""
    ocr_note = f"\nLocal OCR text: {ocr_text[:700]}" if ocr_text.strip() else ""

    # ---- Wave 1: 3 concurrent region agents ----
    def _region_vision():
        txt = (
            "Examine this screen region and identify the technical concept it shows. "
            "term MUST be the underlying concept name a reader would ask about (<=44 chars, e.g. 'Transformer architecture', 'Scaled dot-product attention'), never a description of the image. "
            "Forbidden words in term: excerpt, cropped, crop, fragment, screenshot, region, text, paper, prose, image, OCR, partial, visible, overlay, annotation, mention. "
            "explanation_seed must explain the concept itself (what it is, how it works, why it matters), not image quality, cropping, or readability. "
            "Ignore any Honeycomb overlay annotations (floating cards, pins, dashed leader lines, circled-region badges) and base answers only on the readable underlying content; "
            "if text is partial, infer the concept from the readable words instead of commenting on missing words."
            + ink_note
            + prompt_note
            + ocr_note
            + "\nReturn JSON with: term, extracted_content (the equation/code/text/visuals that define the concept), "
            "app_context, explanation_seed (clear factual explanation <=320 chars), and user_ink_intent (what the user highlighted/sketched, or 'Circled region')."
        )
        return nx.chat_json(
            [{"role": "user", "content": [{"type": "text", "text": txt}, crop_part]}],
            REGION_VISION_SCHEMA,
            max_tokens=360,
        )

    def _region_ink():
        txt = (
            "Pinpoint 2-4 exact sub-parts INSIDE this screen region (normalized coords 0..1 relative to this crop, top-left origin) "
            "worth calling out with crisp labels (<=22 chars) and short notes (<=75 chars). "
            "Labels and notes MUST name real sub-parts, mechanisms, or quantities of the technical content itself (e.g. 'Query matrix', 'Softmax denominator', 'Residual stream'). "
            "NEVER write labels or notes about cropping, partial/cut-off words, readability, dark background, OCR, or Honeycomb annotations/overlays; "
            "do NOT use generic labels like 'Model comparison', 'Tradeoff callout', or 'Layered diagram' unless that is literally the content. "
            "Ignore overlay UI (floating cards, pins, dashed leader lines, circled badges)."
            + ink_note
            + prompt_note
        )
        return nx.chat_json(
            [{"role": "user", "content": [{"type": "text", "text": txt}, crop_part]}],
            REGION_INK_SCHEMA,
            max_tokens=320,
        )

    def _region_intuition():
        txt = (
            "Look at the technical concept shown in this screen region and give: "
            "1) takeaway: one concrete intuition or worked check about the concept (<=130 chars), "
            "2) misconception_check: one subtle technical pitfall or edge case about the concept (<=130 chars), "
            "3) drill_prompts: exactly 2 short follow-up prompts (<=44 chars each). "
            "Everything must be about the underlying concept (what it is, how it works, why it matters) — never about cropping, OCR, partial words, readability, background color, or Honeycomb overlay annotations. Ignore overlay UI."
            + ink_note
            + prompt_note
        )
        return nx.chat_json(
            [{"role": "user", "content": [{"type": "text", "text": txt}, crop_part]}],
            CARD_ENRICHMENT_SCHEMA,
            max_tokens=260,
        )

    region_info = {
        "term": _trim(_clean_prompt_term(user_prompt, 44) or "Selected concept", 44),
        "extracted_content": _strip_meta_sentences(ocr_text)[:300],
        "app_context": "Screen region",
        "explanation_seed": _strip_meta_sentences(ocr_text)[:300],
        "user_ink_intent": "Painted ink selection" if has_user_ink else "Circled region",
    }
    enrichment = None
    region_pins = []

    def _finalize_region_vision(res: dict) -> dict:
        d = res["data"]
        raw_term = _trim(d.get("term") or "", 46)
        extracted = _strip_meta_sentences(_trim(d.get("extracted_content") or "", 600)).strip()
        seed = _strip_meta_sentences(_trim(d.get("explanation_seed") or "", 320)).strip()
        if not extracted:
            extracted = _strip_meta_sentences(ocr_text)[:600]
        if _is_meta_term(raw_term):
            term = _derive_concept_term(user_prompt, (extracted, ocr_text, seed), max_len=46) or "Selected concept"
        else:
            term = raw_term
        return {
            "term": term,
            "extracted_content": _trim(extracted, 600),
            "app_context": _trim(d.get("app_context") or "Screen region", 80),
            "explanation_seed": _trim(seed, 320),
            "user_ink_intent": _trim(d.get("user_ink_intent") or "", 120),
        }

    def _finalize_region_ink(res: dict) -> list[dict]:
        raw_pins = res["data"].get("pins")
        if raw_pins is None:
            raw_pins = []
        if not isinstance(raw_pins, list):
            raise ValueError("pins must be a list")
        pins = []
        for p in raw_pins:
            if not isinstance(p, dict):
                continue
            label = _trim(p.get("label") or "", 24)
            note = _trim(p.get("note") or "", 85)
            if not label or _is_meta_text(label) or _is_meta_text(note):
                continue
            # Project crop-local coords back to full-screen normalized coords
            px = _clamp(anchor["x"] + _clamp(p.get("x", 0.5)) * anchor["w"])
            py = _clamp(anchor["y"] + _clamp(p.get("y", 0.5)) * anchor["h"])
            color = str(p.get("color") or "amber").strip().lower()
            if color not in ("amber", "cobalt", "vermilion", "teal"):
                color = "amber"
            pins.append({
                "label": label,
                "note": note,
                "x": round(px, 4),
                "y": round(py, 4),
                "color": color,
            })
            if len(pins) >= 3:
                break
        return pins

    with ThreadPoolExecutor(max_workers=6) as pool:
        f_rv = pool.submit(
            stats.run_agent, "region-vision", "Region Vision", 1, _region_vision, _finalize_region_vision
        )
        f_ri = pool.submit(stats.run_agent, "region-ink", "Sub-Pin Painter", 1, _region_ink, _finalize_region_ink)
        f_in = pool.submit(
            stats.run_agent, "region-intuition", "Intuition Critic", 1, _region_intuition,
            lambda r: validate_card_enrichment(r["data"]),
        )

        fmap = {f_rv: "vis", f_ri: "ink", f_in: "int"}
        for fut in as_completed(fmap):
            tag = fmap[fut]
            try:
                res = fut.result()
            except Exception:
                continue
            if not res:
                continue
            if tag == "vis":
                region_info = res["result"]
            elif tag == "ink":
                region_pins = res["result"]
                emit_fn("region_ink", {"crop_rect": anchor, "pins": region_pins})
            elif tag == "int":
                enrichment = res["result"]

        # Place primary card beside the circled region (whichever side has more space)
        right_space = 1.0 - (anchor["x"] + anchor["w"])
        left_space = anchor["x"]
        if right_space >= 0.25 or right_space >= left_space:
            slot_main = {
                "x": round(_clamp(anchor["x"] + anchor["w"] + 0.025, 0.02, 0.74), 4),
                "y": round(_clamp(anchor["y"] - 0.02, 0.06, 0.52), 4),
                "w": 0.25,
                "h": 0.30,
                "side": "right",
            }
        else:
            slot_main = {
                "x": round(_clamp(anchor["x"] - 0.275, 0.015, 0.72), 4),
                "y": round(_clamp(anchor["y"] - 0.02, 0.06, 0.52), 4),
                "w": 0.25,
                "h": 0.30,
                "side": "left",
            }

        if slot_main["y"] + 0.34 + 0.28 <= 0.86:
            comp_x, comp_y = slot_main["x"], slot_main["y"] + 0.34
        elif slot_main["y"] - 0.31 >= 0.055:
            comp_x, comp_y = slot_main["x"], slot_main["y"] - 0.31
        else:
            # Neither above nor below fits cleanly: use the opposite side at the same height.
            comp_x = 0.015 if slot_main["side"] == "right" else 0.735
            comp_y = slot_main["y"]
        slot_comp = {
            "x": round(comp_x, 4),
            "y": round(comp_y, 4),
            "w": 0.25,
            "h": 0.28,
            "side": slot_main["side"],
        }

        term = _trim(region_info.get("term") or "", 46)
        extracted_content = _strip_meta_sentences(region_info.get("extracted_content") or "").strip()
        explanation_seed = _strip_meta_sentences(region_info.get("explanation_seed") or "").strip()
        if _is_meta_term(term):
            term = _derive_concept_term(
                user_prompt,
                (extracted_content, ocr_text, explanation_seed),
                max_len=46,
            ) or ""
        # Build the rig context from the concept itself — never "cropped/excerpt/region" framing.
        excerpt_parts = []
        if term:
            excerpt_parts.append(f"Topic: {term}.")
        if extracted_content:
            excerpt_parts.append(f"Visible concept: {extracted_content}.")
        if explanation_seed:
            excerpt_parts.append(f"Explanation: {explanation_seed}.")
        ink_intent = _strip_meta_sentences(region_info.get("user_ink_intent") or "")
        if has_user_ink and ink_intent:
            excerpt_parts.append(f"User ink intent: {ink_intent}.")
        if user_prompt.strip():
            excerpt_parts.append(f"User question: {user_prompt.strip()}.")
        rich_excerpt = " ".join(excerpt_parts)

        main_card_id = f"region-{uuid.uuid4().hex[:6]}"
        comp_card_id = f"region-cmp-{uuid.uuid4().hex[:6]}"

        def _build_main_rig():
            ink_why = _trim(region_info.get("user_ink_intent") or "", 80)
            if not ink_why or _is_meta_text(ink_why):
                ink_why = "Key concept highlighted"

            def _build_card(res, plan, svg_inline, svg_us, violations):
                return {
                    "card_id": main_card_id,
                    "term": term,
                    "why": ink_why,
                    "anchor_rect": anchor,
                    "slot": slot_main,
                    "kind": plan["kind"],
                    "theme": plan["theme"],
                    "subtitle": plan["subtitle"],
                    "why_here": plan.get("why_here", ""),
                    "hero_step": plan.get("hero_step", 0),
                    "items": plan["items"],
                    "modes": plan["modes"],
                    "gauges": plan["gauges"],
                    "meta": plan["meta"],
                    "svg_inline": svg_inline,
                    "object_svg_inline": _compile_object(plan["kind"], term, plan["items"], plan.get("meta")),
                    "svg_us": svg_us,
                    "lint_ok": len(violations) == 0,
                    "lint_violations": violations,
                    "streamed": True,
                    "model": res["model"],
                    "elapsed_ms": res["elapsed_ms"],
                    "tokens": res["total_tokens"],
                }

            out = _stream_rig_plan(
                nx, stats, emit_fn,
                agent_id="region-rig",
                role="Region Diagram",
                wave=2,
                term=term,
                messages=[
                    {"role": "system", "content": RICH_SYSTEM_PROMPT},
                    {"role": "user", "content": json.dumps({"term": term, "excerpt": rich_excerpt[:1800]}, ensure_ascii=False)},
                ],
                max_tokens=540,
                ids={"card_id": main_card_id, "slot": slot_main, "anchor_rect": anchor},
                t0=stats.t0,
                build=_build_card,
            )
            if not out:
                return None
            card = out[-1]
            emit_fn("diagram_card", card)
            if enrichment:
                emit_fn("card_enrichment", {"card_id": main_card_id, **enrichment})
            return card

        def _build_companion():
            comp_term = f"{term}: design tradeoffs"
            if len(comp_term) > 48:
                comp_term = _trim(term, 40) + ": tradeoffs"
            comp_term = _trim(comp_term, 48)
            comp_excerpt = (
                f"Create a concise COMPARE or BRANCH diagram contrasting two genuine alternative designs or approaches for: {term}.\n"
                f"Contrast two real technical options (e.g. two architectures, algorithms, or design choices) with their tradeoffs; "
                f"do NOT use a 'correct mental model vs pitfall' framing.\n"
                f"Context: {rich_excerpt[:1200]}"
            )

            def _call():
                return nx.chat_json(
                    [
                        {"role": "system", "content": RICH_SYSTEM_PROMPT},
                        {"role": "user", "content": json.dumps({"term": comp_term, "excerpt": comp_excerpt}, ensure_ascii=False)},
                    ],
                    RICH_RESPONSE_FORMAT,
                    max_tokens=480,
                )

            def _finalize(res: dict):
                plan, svg_inline, svg_us, violations = _rich_finalize(res, comp_term, comp_excerpt)
                card = {
                    "card_id": comp_card_id,
                    "term": comp_term,
                    "why": "Design alternatives compared",
                    "anchor_rect": anchor,
                    "slot": slot_comp,
                    "kind": plan["kind"],
                    "theme": plan["theme"],
                    "subtitle": plan["subtitle"],
                    "why_here": plan.get("why_here", ""),
                    "hero_step": plan.get("hero_step", 0),
                    "items": plan["items"],
                    "modes": plan["modes"],
                    "gauges": plan["gauges"],
                    "meta": plan["meta"],
                    "svg_inline": svg_inline,
                    "object_svg_inline": _compile_object(plan["kind"], comp_term, plan["items"], plan.get("meta")),
                    "svg_us": svg_us,
                    "lint_ok": len(violations) == 0,
                    "model": res["model"],
                    "elapsed_ms": res["elapsed_ms"],
                    "tokens": res["total_tokens"],
                }
                return card

            res = stats.run_agent("region-companion", "Companion Tradeoff", 2, _call, _finalize)
            if not res:
                return None
            card = res["result"]
            stats.add_svg_us(card["svg_us"])
            emit_fn("diagram_card", card)
            return card

        # No clean concept could be derived → emit no meta-titled diagram at all.
        main_card = None
        comp_card = None
        f_m = pool.submit(_build_main_rig) if term else None
        f_c = pool.submit(_build_companion) if (term and _wants_companion(user_prompt)) else None
        if f_m is not None:
            try:
                main_card = f_m.result()
            except Exception:
                main_card = None
        if f_c is not None:
            try:
                comp_card = f_c.result()
            except Exception:
                comp_card = None

    summary = stats.summary()
    emit_fn("swarm_done", summary)
    return {"cards": [c for c in (main_card, comp_card) if c], "pins": region_pins, "stats": summary}


# ---------------------------------------------------------------------------
# Pipeline 3: "Swarm Deeper" Fan-out (3 concurrent complementary diagrams)
# ---------------------------------------------------------------------------

def stream_deepen_swarm(
    term: str,
    context: str = "",
    prompt: str = "",
    anchor_rect: dict | None = None,
    emit=None,
    client: SwarmNexusClient | None = None,
) -> dict:
    """Fan out 3 parallel Fireworks Nexus agents exploring complementary deep-dive angles."""
    emit_fn = emit or (lambda _ev, _d: None)
    nx = client or get_swarm_client()
    stats = _SwarmStats(emit_fn)
    anchor = _norm_rect(anchor_rect or {"x": 0.4, "y": 0.35, "w": 0.16, "h": 0.08})

    angles = [
        ("deep-internals", "Internals Rig", f"{term} — Under the Hood", "Explain the exact internal step-by-step physical/computational mechanism."),
        ("deep-edge", "Edge-Case Rig", f"{term} — Failure Modes", "Explain what breaks at edge cases, bottlenecks, or failure states and how systems guard against them."),
        ("deep-compare", "Tradeoff Rig", f"{term} — Tradeoffs", "Compare the primary design choice against its main alternative with concrete pros/cons."),
    ]
    if prompt.strip():
        angles[0] = ("deep-custom", "Focused Rig", _trim(prompt, 46), f"Directly answer the reader's drill-down question: {prompt.strip()}")

    slots = [
        {"x": 0.018, "y": 0.08, "w": 0.245, "h": 0.28, "side": "left"},
        {"x": 0.018, "y": 0.42, "w": 0.245, "h": 0.28, "side": "left"},
        {"x": 0.735, "y": 0.42, "w": 0.245, "h": 0.28, "side": "right"},
    ]

    cards: list[dict] = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        def _run_angle(idx: int):
            aid, role, title, angle_prompt = angles[idx]
            excerpt = f"Topic: {term}. {angle_prompt}\nContext: {context[:1100]}"

            def _call():
                return nx.chat_json(
                    [
                        {"role": "system", "content": RICH_SYSTEM_PROMPT},
                        {"role": "user", "content": json.dumps({"term": title, "excerpt": excerpt}, ensure_ascii=False)},
                    ],
                    RICH_RESPONSE_FORMAT,
                    max_tokens=520,
                )

            def _finalize(res: dict):
                plan, svg_inline, svg_us, violations = _rich_finalize(res, title, excerpt)
                return {
                    "card_id": f"deep-{uuid.uuid4().hex[:6]}",
                    "term": title,
                    "why": role,
                    "anchor_rect": anchor,
                    "slot": slots[idx],
                    "kind": plan["kind"],
                    "theme": plan["theme"],
                    "subtitle": plan["subtitle"],
                    "why_here": plan.get("why_here", ""),
                    "hero_step": plan.get("hero_step", 0),
                    "items": plan["items"],
                    "modes": plan["modes"],
                    "gauges": plan["gauges"],
                    "meta": plan["meta"],
                    "svg_inline": svg_inline,
                    "object_svg_inline": _compile_object(plan["kind"], title, plan["items"], plan.get("meta")),
                    "svg_us": svg_us,
                    "lint_ok": len(violations) == 0,
                    "model": res["model"],
                    "elapsed_ms": res["elapsed_ms"],
                    "tokens": res["total_tokens"],
                }

            res = stats.run_agent(aid, role, 2, _call, _finalize)
            if not res:
                return None
            card = res["result"]
            stats.add_svg_us(card["svg_us"])
            emit_fn("diagram_card", card)
            return card

        futs = [pool.submit(_run_angle, i) for i in range(3)]
        for fut in as_completed(futs):
            try:
                c = fut.result()
            except Exception:
                c = None
            if c:
                cards.append(c)

    summary = stats.summary()
    emit_fn("swarm_done", summary)
    return {"cards": cards, "stats": summary}


# ---------------------------------------------------------------------------
# Pipeline 4: Active Computer-Use Autopilot Swarm (3 concurrent agents)
# ---------------------------------------------------------------------------

def stream_autopilot_step(
    image_b64: str,
    mime: str = "image/jpeg",
    goal: str = "Guide me through the most important concept on this screen",
    step_index: int = 0,
    history: list | None = None,
    ocr_blocks: list | None = None,
    emit=None,
    client: SwarmNexusClient | None = None,
) -> dict:
    """3-agent parallel Fireworks Nexus Vision computer-use step: navigate, paint ink, compile rig."""
    emit_fn = emit or (lambda _ev, _d: None)
    nx = client or get_swarm_client()
    stats = _SwarmStats(emit_fn)
    img_part = _image_part(image_b64, mime) if image_b64 else None
    hist_str = json.dumps(list(history or [])[-4:], ensure_ascii=False)
    ocr_hint = ""
    if ocr_blocks:
        lines = [_trim(b.get("text") or "", 80) for b in ocr_blocks[:35] if isinstance(b, dict)]
        ocr_hint = "\nVisible OCR snippets: " + " | ".join(l for l in lines if l)[:1200]

    def _cu_navigator():
        prompt = (
            f"You are Honeycomb Computer-Use Autopilot (step {step_index + 1} of 3). "
            f"Goal: {str(goal or '').strip() or 'Walk through the key concept on screen.'}\n"
            f"Previous steps: {hist_str}{ocr_hint}\n"
            "Look at the screen (normalized coords 0..1, top-left origin) and choose ONE concrete next action:\n"
            "- 'spotlight': glide cursor to a key unseen concept/equation/code block and explain it.\n"
            "- 'scroll_down' / 'scroll_up': scroll the active document to reveal the next relevant section (set scroll_dy=-6 for down, +6 for up).\n"
            "- 'click_target': click a relevant tab/link/button ONLY if needed for the goal.\n"
            "- 'done': if 3 steps are done or the goal is fully explained.\n"
            "Do not repeat a target_term from Previous steps. Keep narration crisp (<=110 chars)."
        )
        content = [{"type": "text", "text": prompt}]
        if img_part:
            content.append(img_part)
        return nx.chat_json(
            [{"role": "user", "content": content}],
            COMPUTER_USE_ACTION_SCHEMA,
            max_tokens=680,
        )

    def _cu_painter():
        prompt = (
            f"You are the Computer-Use Ink Painter for goal: {str(goal or '').strip() or 'Highlight key technical concepts'}. "
            "Pick 2-3 exact regions on screen (normalized 0..1, top-left origin) to mark with crisp brackets or underlines "
            "that visually guide the reader's eye during this step. Tags <= 24 chars."
        )
        content = [{"type": "text", "text": prompt}]
        if img_part:
            content.append(img_part)
        return nx.chat_json(
            [{"role": "user", "content": content}],
            INK_ANNOTATION_SCHEMA,
            max_tokens=320,
        )

    goal_text = str(goal or "").strip()
    action_plan = {
        "action": "spotlight",
        "x": 0.45,
        "y": 0.38,
        "scroll_dy": 0,
        "narration": "Spotlighting the primary concept on screen.",
        "target_term": "Key Concept",
        "target_rect": {"x": 0.3, "y": 0.3, "w": 0.28, "h": 0.12},
        "excerpt": goal_text,
        "reason": "Guided tour step",
        "step_index": step_index,
    }
    annotations: list[dict] = []
    card_out = None
    nav_emitted = False

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_nav = pool.submit(stats.run_agent, f"cu-nav-{step_index + 1}", "CU Navigator", 1, _cu_navigator)
        f_pnt = pool.submit(
            stats.run_agent, f"cu-ink-{step_index + 1}", "CU Ink Painter", 1, _cu_painter,
            lambda r: validate_ink_plan(r["data"]),
        )

        for fut in as_completed((f_nav, f_pnt)):
            try:
                res = fut.result()
            except Exception:
                continue
            if not res:
                continue
            if fut is f_pnt:
                annotations = res["result"]
                emit_fn("ink_layer", {"annotations": annotations, "elapsed_ms": res["elapsed_ms"]})
            else:
                d = res["data"]
                trect = _norm_rect(d.get("target_rect") or {}, 0.24, 0.10)
                action = d.get("action") if d.get("action") in ("spotlight", "scroll_down", "scroll_up", "click_target", "done") else "spotlight"
                raw_dy = _finite(d.get("scroll_dy"), 0.0)
                mag = max(1, min(12, abs(int(raw_dy)) or 6))
                if action == "scroll_down":
                    scroll_dy = -mag
                elif action == "scroll_up":
                    scroll_dy = mag
                else:
                    scroll_dy = 0
                px, py = _clamp_point(
                    d.get("x"), d.get("y"),
                    trect["x"] + trect["w"] * 0.5, trect["y"] + trect["h"] * 0.5,
                    0.04, 0.96, 0.06, 0.88,
                )
                action_plan = {
                    "action": action,
                    "x": round(px, 4),
                    "y": round(py, 4),
                    "scroll_dy": scroll_dy,
                    "narration": _trim(d.get("narration") or "Guiding to next concept", 130),
                    "target_term": _trim(d.get("target_term") or "", 46),
                    "target_rect": trect,
                    "excerpt": _trim(d.get("excerpt") or d.get("narration") or goal_text, 600),
                    "reason": _trim(d.get("reason") or "", 100),
                    "step_index": step_index,
                }
                nav_emitted = True
                emit_fn("cu_action", action_plan)

        if not nav_emitted:
            action_plan["fallback"] = True
            emit_fn("cu_action", action_plan)

        # Wave 2: Compile a 4-tone isometric diagram card for the spotlighted target
        if action_plan["action"] != "done" and action_plan["target_term"]:
            term = action_plan["target_term"]
            trect = _norm_rect(action_plan["target_rect"], 0.24, 0.10)
            side_right = (trect["x"] + trect["w"] * 0.5) < 0.62
            slot = {
                "x": 0.735 if side_right else 0.018,
                "y": round(_clamp(0.08 + (step_index % 3) * 0.26, 0.07, 0.62), 4),
                "w": 0.245,
                "h": 0.24,
                "side": "right" if side_right else "left",
            }

            def _cu_rig():
                return nx.chat_json(
                    [
                        {"role": "system", "content": RICH_SYSTEM_PROMPT},
                        {
                            "role": "user",
                            "content": json.dumps(
                                {"term": term, "excerpt": f"{action_plan['narration']} {action_plan['excerpt']}"[:1500]},
                                ensure_ascii=False,
                            ),
                        },
                    ],
                    RICH_RESPONSE_FORMAT,
                    max_tokens=500,
                )

            def _finalize_cu_rig(res: dict):
                plan, svg_inline, svg_us, violations = _rich_finalize(res, term, f"{action_plan.get('narration', '')} {action_plan.get('excerpt', '')}")
                return {
                    "card_id": f"cu-card-{step_index + 1}-{uuid.uuid4().hex[:4]}",
                    "term": term,
                    "why": action_plan["narration"],
                    "anchor_rect": trect,
                    "slot": slot,
                    "kind": plan["kind"],
                    "theme": plan["theme"],
                    "subtitle": plan["subtitle"],
                    "why_here": plan.get("why_here", ""),
                    "hero_step": plan.get("hero_step", 0),
                    "items": plan["items"],
                    "modes": plan["modes"],
                    "gauges": plan["gauges"],
                    "meta": plan["meta"],
                    "svg_inline": svg_inline,
                    "object_svg_inline": _compile_object(plan["kind"], term, plan["items"], plan.get("meta")),
                    "svg_us": svg_us,
                    "lint_ok": len(violations) == 0,
                    "model": res["model"],
                    "elapsed_ms": res["elapsed_ms"],
                    "tokens": res["total_tokens"],
                }

            rig_res = stats.run_agent(
                f"cu-rig-{step_index + 1}", f"CU Rig #{step_index + 1}", 2, _cu_rig, _finalize_cu_rig
            )
            if rig_res:
                card_out = rig_res["result"]
                stats.add_svg_us(card_out["svg_us"])
                emit_fn("diagram_card", card_out)

    summary = stats.summary()
    emit_fn("swarm_done", summary)
    return {"action": action_plan, "annotations": annotations, "card": card_out, "stats": summary}


# ---------------------------------------------------------------------------
# Pipeline 5: Intelligent Canvas negotiated streaming path (v1)
# ---------------------------------------------------------------------------

def _canvas_sig(obj) -> str:
    """Canonical signature used to coalesce redundant scene_update frames."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _canvas_source_ids(ctx: dict) -> list[str]:
    blocks = ctx.get("blocks") or []
    if not blocks and ctx.get("prior"):
        blocks = [
            {"id": s["id"], "text": s["text"]}
            for s in (ctx["prior"].get("source_snapshot") or [])
            if isinstance(s, dict) and isinstance(s.get("id"), str)
        ]
    return [b["id"] for b in blocks if isinstance(b, dict) and isinstance(b.get("id"), str)]


def stream_canvas(context, emit=None, *, client=None, request_id=None, scene_id=None,
                  on_final=None) -> dict:
    """Stream one validated teaching plan as self-contained ``scene_update`` events.

    Entry point for the negotiated Canvas v1 path (``HONEYCOMB_CANVAS=1`` +
    per-request ``canvas_v: 1`` + fresh ``request_id``).  The server assigns
    ``request_id`` / ``scene_id`` and revision numbers; the model only sees the
    bounded planning context built by :mod:`canvas_planner` (source IDs and
    text, never local placement data).

    SSE sequence for a successful request:
        scene_update (rev 1..N-1, final=false, validated prefixes)
        scene_update (rev N, final=true, compiled variants)
        swarm_done   (existing summary shape + canvas fields)

    Redundant frames are coalesced, the first useful sentence is emitted as
    soon as it validates, and exactly one final revision precedes
    ``swarm_done``.  Failures emit one ``error`` event and stop (no final, no
    ``swarm_done``).  Returns a summary dict (``ok`` True/False) so the caller
    can persist follow-up context and close the transport once.
    """
    import canvas_contract
    import canvas_planner
    from canvas_render import compile_variants

    emit_fn = emit or (lambda _ev, _d: None)
    t0 = time.perf_counter()

    def _clip_id(value, limit):
        if not isinstance(value, str):
            return ""
        value = value.strip()
        return value[:limit] if value else ""

    rid = _clip_id(request_id, canvas_contract.LIMITS["max_request_id"]) or (
        "r-" + uuid.uuid4().hex[:12]
    )
    sid = _clip_id(scene_id, canvas_contract.LIMITS["max_scene_id"]) or (
        "s-" + uuid.uuid4().hex[:10]
    )

    raw_crop_image = context.get("crop_image") if isinstance(context, dict) else None
    try:
        ctx = canvas_planner.normalize_context(context)
    except Exception as exc:
        code = getattr(exc, "code", "INVALID_CONTEXT")
        message = getattr(exc, "message", None) or f"{type(exc).__name__}: {exc}"
        emit_fn("error", {"error": message, "code": code, "request_id": rid, "scene_id": sid})
        return {"ok": False, "error": message, "code": code, "request_id": rid, "scene_id": sid, "rev": 0}
    # Preserve the server-authorized crop-only capture (draw/ink requests) across
    # normalize_context; it is never part of the text planning payload.
    if isinstance(raw_crop_image, str) and raw_crop_image and not ctx.get("crop_image"):
        ctx["crop_image"] = raw_crop_image

    source_ids = _canvas_source_ids(ctx)
    verified_crop = bool(ctx.get("verified_crop"))

    rev = 0
    final_sent = False
    done_sent = False
    emitted_any = False
    first_update_ms = None
    last_emitted_sig = None
    variants_cache: dict[str, list] = {}
    svg_us_total = 0.0
    final_plan = None
    final_variants: list = []

    def _compile(plan):
        nonlocal svg_us_total
        key = _canvas_sig(plan)
        if key in variants_cache:
            return variants_cache[key]
        try:
            chk = canvas_contract.validate_plan(
                plan, source_ids=source_ids, verified_crop=verified_crop
            )
            if not chk["ok"]:
                variants_cache[key] = []
                return []
            t_c = time.perf_counter()
            variants = compile_variants(chk["plan"], sid, source_ids=source_ids)
            svg_us_total += (time.perf_counter() - t_c) * 1e6
            clean = []
            for v in variants or []:
                if isinstance(v, dict):
                    clean.append({
                        "layout": str(v.get("layout") or ""),
                        "width": v.get("width"),
                        "height": v.get("height"),
                        "svg": v.get("svg"),
                    })
            variants_cache[key] = clean
            return clean
        except Exception:
            # Lint/validation failure on a drawing: callers fall back to the sentence.
            variants_cache[key] = []
            return []

    def _fallback_final(plan):
        """Retain only the validated sentence or return a recovery prompt."""
        answer = plan.get("answer") if isinstance(plan, dict) else ""
        basis = plan.get("basis") if isinstance(plan, dict) else None
        if basis not in canvas_contract.BASES:
            basis = "inference"
        fb = None
        if isinstance(answer, str) and answer.strip():
            cand = {
                "v": 1,
                "mode": "answer",
                "answer": answer.strip()[: canvas_contract.LIMITS["max_answer"]],
                "anchor": "",
                "basis": basis,
                "parts": [],
            }
            chk = canvas_contract.validate_plan(
                cand, source_ids=source_ids, verified_crop=verified_crop
            )
            if chk["ok"]:
                fb = chk["plan"]
        if fb is None:
            try:
                fb = canvas_planner.recovery_plan(
                    "error", blocks=ctx.get("blocks") or [], verified_crop=verified_crop
                )
            except Exception:
                fb = {
                    "v": 1,
                    "mode": "answer",
                    "answer": "I couldn't build that explanation. Try circling the part or asking again.",
                    "anchor": "",
                    "basis": "inference",
                    "parts": [],
                }
        return fb, _compile(fb)

    def _emit_update(plan, variants, final):
        nonlocal rev, final_sent, emitted_any, first_update_ms, last_emitted_sig
        nonlocal final_plan, final_variants
        if done_sent or final_sent:
            return False
        rev += 1
        update = {
            "v": 1,
            "request_id": rid,
            "scene_id": sid,
            "rev": rev,
            "final": bool(final),
            "plan": plan,
            "variants": variants,
        }
        chk = canvas_contract.validate_scene_update(
            update, source_ids=source_ids, verified_crop=verified_crop
        )
        if not chk["ok"]:
            if not final:
                rev -= 1
                return False
            # Never emit an invalid final: keep the sentence or a recovery prompt.
            fb_plan, fb_variants = _fallback_final(plan)
            update = {
                "v": 1,
                "request_id": rid,
                "scene_id": sid,
                "rev": rev,
                "final": True,
                "plan": fb_plan,
                "variants": fb_variants,
            }
            chk = canvas_contract.validate_scene_update(
                update, source_ids=source_ids, verified_crop=verified_crop
            )
            if not chk["ok"]:
                rev -= 1
                return False
        norm = chk["update"]
        emit_fn("scene_update", norm)
        if first_update_ms is None:
            first_update_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        emitted_any = True
        last_emitted_sig = _canvas_sig(norm["plan"])
        if final:
            final_sent = True
            final_plan = norm["plan"]
            final_variants = norm["variants"]
        return True

    def on_prefix(plan):
        if final_sent or done_sent or not isinstance(plan, dict):
            return
        chk = canvas_contract.validate_prefix(
            plan, source_ids=source_ids, verified_crop=verified_crop
        )
        if not chk["ok"]:
            return  # discard invalid partial updates
        norm = chk["plan"]
        # Only emit a frame once it carries something useful to show: the first
        # answer sentence or at least one validated part (header-only frames
        # would just flicker the waiting message).
        has_answer = isinstance(norm.get("answer"), str) and bool(norm["answer"].strip())
        has_parts = isinstance(norm.get("parts"), list) and len(norm["parts"]) > 0
        if not has_answer and not has_parts:
            return
        sig = _canvas_sig(norm)
        if sig == last_emitted_sig:
            return  # coalesce redundant frame
        variants = []
        if chk.get("complete"):
            full = canvas_contract.validate_plan(
                norm, source_ids=source_ids, verified_crop=verified_crop
            )
            if full["ok"]:
                variants = _compile(full["plan"])
        _emit_update(norm, variants, False)

    def _error(code, message):
        if not final_sent and not done_sent:
            emit_fn("error", {
                "error": message,
                "code": code,
                "request_id": rid,
                "scene_id": sid,
            })

    usage = {}
    try:
        plan = canvas_planner.stream_plan(client, ctx, on_prefix, usage=usage)
    except Exception as exc:  # PlanError (context/model) or unexpected
        code = getattr(exc, "code", None) or "CANVAS_ERROR"
        message = getattr(exc, "message", None) or f"{type(exc).__name__}: {exc}"
        _error(code, message)
        return {
            "ok": False,
            "error": message,
            "code": code,
            "request_id": rid,
            "scene_id": sid,
            "rev": rev,
            "emitted": emitted_any,
        }

    # Finalize: validate, compile, and fall back to the sentence if the drawing fails.
    try:
        chk = canvas_contract.validate_plan(
            plan, source_ids=source_ids, verified_crop=verified_crop
        )
        if chk["ok"]:
            f_plan = chk["plan"]
            f_variants = _compile(f_plan)
            if f_plan.get("mode") in ("scene", "mark") and not f_variants:
                f_plan, f_variants = _fallback_final(f_plan)
        else:
            f_plan, f_variants = _fallback_final(plan)
    except Exception as exc:
        _error("CANVAS_ERROR", f"{type(exc).__name__}: {exc}")
        return {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "code": "CANVAS_ERROR",
            "request_id": rid,
            "scene_id": sid,
            "rev": rev,
            "emitted": emitted_any,
        }

    final_notified = {"count": 0}

    def _notify_final(plan_dict):
        """Commit the prior BEFORE the terminal scene_update/swarm_done events."""
        if on_final is None or not isinstance(plan_dict, dict):
            return
        final_notified["count"] += 1
        try:
            on_final(plan_dict)
        except Exception:
            pass

    if not final_sent:
        _notify_final(f_plan)
        ok = _emit_update(f_plan, f_variants, True)
        if not ok:
            fb_plan, fb_variants = _fallback_final(f_plan)
            _notify_final(fb_plan)
            ok = _emit_update(fb_plan, fb_variants, True)
        if not ok:
            _error("CANVAS_ERROR", "could not emit a valid final scene update")
            return {
                "ok": False,
                "error": "could not emit a valid final scene update",
                "code": "CANVAS_ERROR",
                "request_id": rid,
                "scene_id": sid,
                "rev": rev,
                "emitted": emitted_any,
            }

    wall_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    plan_out = final_plan if final_plan is not None else f_plan
    variants_out = final_variants if final_plan is not None else f_variants
    if final_notified["count"] == 0:
        _notify_final(plan_out)
    requests = usage["model_requests"]
    missing = None if requests else 0
    prompt = usage.get("prompt_tokens", missing)
    completion = usage.get("completion_tokens", missing)
    total = usage.get("total_tokens", missing)
    if total is None and prompt is not None and completion is not None:
        total = prompt + completion
    summary = {
        "wall_ms": wall_ms,
        "model_requests": requests,
        "total_agents": 1,
        "requested_agents": 1,
        "succeeded_agents": 1,
        "failed_agents": 0,
        "wave1_agents": 1,
        "wave2_agents": 0,
        "total_prompt_tokens": prompt,
        "total_completion_tokens": completion,
        "total_tokens": total,
        "aggregate_tok_per_s": round(completion * 1000 / wall_ms, 1) if completion is not None and wall_ms else None,
        "total_svg_us": round(svg_us_total, 2),
        "estimated_sequential_ms": wall_ms,
        "parallel_speedup": 1.0,
        "models_used": [usage.get("model", "auto")] if requests else [],
        "model_requested": "auto" if requests else None,
        "mode": "canvas",
        "ok": True,
        "request_id": rid,
        "scene_id": sid,
        "rev": rev,
        "plan_mode": plan_out.get("mode"),
        "variant_count": len(variants_out),
        "ttfpo_ms": first_update_ms,
        "elapsed_ms": wall_ms,
    }
    emit_fn("swarm_done", summary)
    done_sent = True
    return {
        "ok": True,
        "request_id": rid,
        "scene_id": sid,
        "rev": rev,
        "plan": plan_out,
        "variants": variants_out,
        "first_update_ms": first_update_ms,
        "elapsed_ms": wall_ms,
    }


# ---------------------------------------------------------------------------
# Pipeline 6: Generative diagrams — negotiated lesson streaming path (v2)
# ---------------------------------------------------------------------------

def stream_lesson_canvas(context, emit=None, *, client=None, request_id=None, lesson_id=None,
                         on_final=None) -> dict:
    """Stream one validated teaching-beat lesson as ``lesson_update`` events.

    Entry point for the negotiated Canvas v2 path (``HONEYCOMB_CANVAS_V2=1``
    + per-request ``canvas_v: 2`` + fresh ``request_id``).  Mirrors
    :func:`stream_canvas`: the server assigns ids and revisions, the model
    only ever sees the bounded lesson context, and every emitted snapshot is
    a self-contained cumulative lesson validated by :mod:`lesson_contract`.

    SSE sequence for a successful request:
        lesson_update (rev 1..N-1, final=false, phase preview|partial)
        lesson_update (rev N, final=true, phase complete|partial)
        swarm_done    (summary with mode "lesson")

    Failures emit one ``error`` event and stop.  A blank circle (kind
    "circle", empty question) is a full teach request — it never quiet-falls.
    Returns a summary dict (``ok`` True/False).
    """
    import lesson_contract
    import lesson_planner

    emit_fn = emit or (lambda _ev, _d: None)
    t0 = time.perf_counter()

    def _clip_id(value, limit):
        if not isinstance(value, str):
            return ""
        value = value.strip()
        return value[:limit] if value else ""

    rid = _clip_id(request_id, lesson_contract.LIMITS["max_request_id"]) or (
        "r-" + uuid.uuid4().hex[:12]
    )
    lid = _clip_id(lesson_id, lesson_contract.LIMITS["max_lesson_id"]) or (
        "l-" + uuid.uuid4().hex[:10]
    )

    try:
        ctx = lesson_planner.normalize_lesson_context(context)
    except Exception as exc:
        code = getattr(exc, "code", "INVALID_CONTEXT")
        message = getattr(exc, "message", None) or f"{type(exc).__name__}: {exc}"
        emit_fn("error", {"error": message, "code": code, "request_id": rid, "lesson_id": lid})
        return {"ok": False, "error": message, "code": code, "request_id": rid, "lesson_id": lid, "rev": 0}
    # Preserve the server-authorized crop-only capture across normalization;
    # it is never part of the text planning payload.
    raw_crop_image = context.get("crop_image") if isinstance(context, dict) else None
    if isinstance(raw_crop_image, str) and raw_crop_image and not ctx.get("crop_image"):
        ctx["crop_image"] = raw_crop_image

    sid = lesson_planner.source_ids(ctx)
    vcrop = lesson_planner.verified_crop(ctx)

    rev = 0
    final_sent = False
    done_sent = False
    first_update_ms = None
    last_sig = None
    final_lesson = None

    def _phase_for(lesson):
        beats = lesson.get("beats") or []
        if len(beats) <= 1:
            return "preview"
        return "partial"

    def _emit_update(lesson, final, phase=None):
        nonlocal rev, final_sent, first_update_ms, last_sig, final_lesson
        if done_sent or final_sent:
            return False
        rev += 1
        use_phase = phase or _phase_for(lesson)
        update = {
            "v": 2,
            "request_id": rid,
            "lesson_id": lid,
            "rev": rev,
            "phase": use_phase,
            "final": bool(final),
            "lesson": lesson,
        }
        chk = lesson_contract.validate_lesson_update(
            update, source_ids=sid, verified_crop=vcrop
        )
        if not chk["ok"]:
            if not final:
                rev -= 1
                return False
            return False
        norm = chk["update"]
        emit_fn("lesson_update", norm)
        if first_update_ms is None:
            first_update_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        last_sig = _canvas_sig(norm["lesson"])
        if final:
            final_sent = True
            final_lesson = norm["lesson"]
        return True

    def on_prefix(lesson):
        if final_sent or done_sent or not isinstance(lesson, dict):
            return
        # Strip planner-internal phase markers before building the envelope.
        clean = {k: v for k, v in lesson.items() if not k.startswith("_")}
        if not (clean.get("beats") or []):
            return
        sig = _canvas_sig(clean)
        if sig == last_sig:
            return  # coalesce redundant snapshot
        _emit_update(clean, False)

    def _error(code, message, detail=None):
        if not final_sent and not done_sent:
            payload = {
                "error": message,
                "code": code,
                "request_id": rid,
                "lesson_id": lid,
            }
            if detail:
                payload["detail"] = detail
            emit_fn("error", payload)

    usage = {}
    phase = "complete"
    try:
        lesson = lesson_planner.stream_lesson(client, ctx, on_prefix, usage=usage)
    except Exception as exc:
        code = getattr(exc, "code", None) or "LESSON_ERROR"
        detail = None
        message = getattr(exc, "message", None)
        if message is None:
            # Unexpected internal failure (e.g. a raw TypeError): keep the
            # diagnostic detail local and in the payload's `detail`, and show
            # the reader a short recovery action instead of a Python traceback.
            detail = f"{type(exc).__name__}: {exc}"
            traceback.print_exc()
            if code == "LESSON_ERROR":
                message = ("That explanation didn't come through. Circle the part again "
                           "or try a shorter question.")
            else:
                message = detail
        _error(code, message, detail)
        result = {
            "ok": False,
            "error": message,
            "code": code,
            "request_id": rid,
            "lesson_id": lid,
            "rev": rev,
            "emitted": rev > 0,
        }
        if detail:
            result["detail"] = detail
        return result

    if lesson is None:
        # Quiet automatic scan on an empty screen: no visible content.
        emit_fn("swarm_done", {
            "wall_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "model_requests": usage.get("model_requests", 0),
            "total_agents": 1,
            "succeeded_agents": 1,
            "failed_agents": 0,
            "mode": "lesson",
            "ok": True,
            "quiet": True,
            "request_id": rid,
            "lesson_id": lid,
            "rev": rev,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        })
        done_sent = True
        return {"ok": True, "quiet": True, "request_id": rid, "lesson_id": lid, "rev": rev}

    if isinstance(lesson, dict) and lesson.get("_phase") == "partial":
        phase = "partial"
    clean = {k: v for k, v in lesson.items() if not k.startswith("_")}

    final_notified = {"count": 0}

    def _notify_final(lesson_dict):
        if on_final is None or not isinstance(lesson_dict, dict):
            return
        final_notified["count"] += 1
        try:
            on_final(lesson_dict)
        except Exception:
            pass

    if not final_sent:
        _notify_final(clean)
        ok = _emit_update(clean, True, phase=phase)
        if not ok and rev == 0:
            # Nothing valid was ever emitted: emit an honest recovery lesson.
            recovery = lesson_planner.recovery_lesson(
                "error", lesson_planner.effective_blocks(ctx), vcrop
            )
            _notify_final(recovery)
            ok = _emit_update(recovery, True, phase="complete")
        if not ok:
            _error("LESSON_ERROR", "could not emit a valid final lesson update")
            return {
                "ok": False,
                "error": "could not emit a valid final lesson update",
                "code": "LESSON_ERROR",
                "request_id": rid,
                "lesson_id": lid,
                "rev": rev,
                "emitted": rev > 0,
            }

    wall_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    lesson_out = final_lesson if final_lesson is not None else clean
    if final_notified["count"] == 0:
        _notify_final(lesson_out)
    requests = usage.get("model_requests", 0)
    missing = None if requests else 0
    prompt = usage.get("prompt_tokens", missing)
    completion = usage.get("completion_tokens", missing)
    total = usage.get("total_tokens", missing)
    if total is None and prompt is not None and completion is not None:
        total = prompt + completion
    summary = {
        "wall_ms": wall_ms,
        "model_requests": requests,
        "total_agents": 1,
        "requested_agents": 1,
        "succeeded_agents": 1,
        "failed_agents": 0,
        "wave1_agents": 1,
        "wave2_agents": 0,
        "total_prompt_tokens": prompt,
        "total_completion_tokens": completion,
        "total_tokens": total,
        "aggregate_tok_per_s": round(completion * 1000 / wall_ms, 1) if completion is not None and wall_ms else None,
        "estimated_sequential_ms": wall_ms,
        "parallel_speedup": 1.0,
        "models_used": [usage.get("model", "auto")] if requests else [],
        "model_requested": "auto" if requests else None,
        "mode": "lesson",
        "ok": True,
        "request_id": rid,
        "lesson_id": lid,
        "rev": rev,
        "lesson_phase": phase,
        "beat_count": len(lesson_out.get("beats") or []),
        "dropped_beats": usage.get("dropped_beats", 0),
        "ttfpo_ms": first_update_ms,
        "elapsed_ms": wall_ms,
    }
    emit_fn("swarm_done", summary)
    done_sent = True
    return {
        "ok": True,
        "request_id": rid,
        "lesson_id": lid,
        "rev": rev,
        "lesson": lesson_out,
        "phase": phase,
        "first_update_ms": first_update_ms,
        "elapsed_ms": wall_ms,
    }
