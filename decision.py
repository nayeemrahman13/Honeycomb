"""Honeycomb 2-Stage Negative-Space & Concept Decision Model.

Pure Python 3.14 stdlib module (plus sibling modules doe_nexus, rich_nexus, render).
"""

from __future__ import annotations

import http.client
import inference
import json
import logging
import os
import re
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from doe_nexus import load_api_key
from rich_nexus import RichNexus, default_attempt_guard
import render
import table_chart

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MIN_MARGIN_PX = 280
MIN_ANCHOR_GAP_PX = 260
VIEWPORT_BONUS = 0.08
MIN_CANDIDATE_SCORE = 0.25
SHORT_PARAGRAPH_CHARS = 45
LLM_MODEL = inference.MODEL
LLM_REASONING_EFFORT = "none"

# ---------------------------------------------------------------------------
# Precompiled regexes (Stage 1 local scoring)
# ---------------------------------------------------------------------------

_MECHANISM_VERBS = re.compile(
    r"\b("
    r"compress(?:es|ed|ing)?|evaporat(?:es|ed|ing|ion)|condens(?:es|ed|ing|ation)|"
    r"revers(?:es|ed|ing|al)|spin(?:s|ning)?|fling(?:s|ing)?|grind(?:s|ing)?|"
    r"driv(?:es|en|ing)|convert(?:s|ed|ing)|trigger(?:s|ed|ing)?|cancel(?:s|ed|ing)?|"
    r"drop(?:s|ped|ping)?|transfer(?:s|red|ring)?|induc(?:es|ed|ing)|"
    r"absorb(?:s|ed|ing|ption)?|releas(?:es|ed|ing)|block(?:s|ed|ing)?|"
    r"rout(?:es|ed|ing)|pump(?:s|ed|ing)?|heat(?:s|ed|ing)?|cool(?:s|ed|ing)?|"
    r"melt(?:s|ed|ing)?|freez(?:es|ing)|boil(?:s|ed|ing)?|expand(?:s|ed|ing)?|"
    r"contract(?:s|ed|ing)?|accelerat(?:es|ed|ing)|decelerat(?:es|ed|ing)|"
    r"oscillat(?:es|ed|ing)|vibrat(?:es|ed|ing)|reflect(?:s|ed|ing)?|"
    r"refract(?:s|ed|ing)?|diffract(?:s|ed|ing)?|polariz(?:es|ed|ing)|"
    r"ioniz(?:es|ed|ing)|oxidiz(?:es|ed|ing)|reduc(?:es|ed|ing)|"
    r"catalyz(?:es|ed|ing)|synthesiz(?:es|ed|ing)|metaboliz(?:es|ed|ing)|"
    r"respir(?:es|ed|ing|ation)|circulat(?:es|ed|ing)|digest(?:s|ed|ing)?|"
    r"secrete(?:s|d)?|signal(?:s|ed|ing)?|transmit(?:s|ted|ting)?|"
    r"amplif(?:ies|ied|ying)|attenuat(?:es|ed|ing)|modulat(?:es|ed|ing)|"
    r"switch(?:es|ed|ing)?|toggle(?:s|d)?|latch(?:es|ed|ing)?|"
    r"store(?:s|d)?|load(?:s|ed|ing)?|fetch(?:es|ed|ing)?|"
    r"encod(?:es|ed|ing)|decod(?:es|ed|ing)|hash(?:es|ed|ing)?|"
    r"sort(?:s|ed|ing)?|search(?:es|ed|ing)?|merge(?:s|d)?|"
    r"split(?:s|ting)?|join(?:s|ed|ing)?|"
    r"push(?:es|ed|ing)?|pull(?:s|ed|ing)?|"
    r"inject(?:s|ed|ing)?|eject(?:s|ed|ing)?|"
    r"ignit(?:es|ed|ing)|combust(?:s|ed|ing|ion)|"
    r"dissolv(?:es|ed|ing)|precipitat(?:es|ed|ing)|"
    r"crystalliz(?:es|ed|ing)|polymeriz(?:es|ed|ing)|"
    r"ferment(?:s|ed|ing)?|photosynthesiz(?:es|ed|ing)|"
    r"transpir(?:es|ed|ing|ation)|"
    r"propagat(?:es|ed|ing)|"
    r"collid(?:es|ed|ing)|"
    r"bounc(?:es|ed|ing)|"
    r"flow(?:s|ed|ing)?|"
    r"circulat(?:es|ed|ing)|"
    r"drain(?:s|ed|ing)?|"
    r"fill(?:s|ed|ing)?|"
    r"vent(?:s|ed|ing)?|"
    r"seal(?:s|ed|ing)?|"
    r"leak(?:s|ed|ing)?|"
    r"spray(?:s|ed|ing)?|"
    r"atomiz(?:es|ed|ing)|"
    r"mix(?:es|ed|ing)?|"
    r"separat(?:es|ed|ing)|"
    r"filter(?:s|ed|ing)?|"
    r"distill(?:s|ed|ing)?|"
    r"extract(?:s|ed|ing)?|"
    r"deposit(?:s|ed|ing)?|"
    r"etch(?:es|ed|ing)?|"
    r"deplet(?:es|ed|ing)|"
    r"replenis(?:hes|hed|hing)|"
    r"recharg(?:es|ed|ing)|"
    r"discharg(?:es|ed|ing)|"
    r"regulat(?:es|ed|ing)|"
    r"stabiliz(?:es|ed|ing)|"
    r"destabiliz(?:es|ed|ing)|"
    r"equilibrat(?:es|ed|ing)|"
    r"resonat(?:es|ed|ing)|"
    r"interfer(?:es|ed|ing)|"
    r"superpos(?:es|ed|ing)|"
    r"entangl(?:es|ed|ing)|"
    r"tunnel(?:s|ed|ing)?|"
    r"emit(?:s|ted|ting)?|"
    r"radiat(?:es|ed|ing)|"
    r"conduct(?:s|ed|ing)?|"
    r"convect(?:s|ed|ing|ion)|"
    r"insulat(?:es|ed|ing)|"
    r"transduc(?:es|ed|ing)|"
    r"rectif(?:ies|ied|ying)|"
    r"invert(?:s|ed|ing)?|"
    r"step(?:s|ped|ping)?|"
    r"ramp(?:s|ed|ing)?|"
    r"cycle(?:s|d|ing)?|"
    r"loop(?:s|ed|ing)?|"
    r"branch(?:es|ed|ing)?|"
    r"fork(?:s|ed|ing)?|"
    r"throttl(?:es|ed|ing)|"
    r"chok(?:es|ed|ing)|"
    r"clamp(?:s|ed|ing)?|"
    r"pinch(?:es|ed|ing)|"
    r"twist(?:s|ed|ing)?|"
    r"bend(?:s|ing)?|"
    r"stretch(?:es|ed|ing)?|"
    r"shear(?:s|ed|ing)?|"
    r"torqu(?:es|ed|ing)|"
    r"rotat(?:es|ed|ing)|"
    r"orbit(?:s|ed|ing)?|"
    r"precess(?:es|ed|ing)|"
    r"align(?:s|ed|ing)?|"
    r"tilt(?:s|ed|ing)?|"
    r"wobbl(?:es|ed|ing)|"
    r"pulsat(?:es|ed|ing)|"
    r"throb(?:s|bed|bing)?|"
    r"flicker(?:s|ed|ing)?|"
    r"flash(?:es|ed|ing)?|"
    r"glow(?:s|ed|ing)?|"
    r"spark(?:s|ed|ing)?|"
    r"arc(?:s|ed|ing)?|"
    r"discharg(?:es|ed|ing)|"
    r"ground(?:s|ed|ing)?|"
    r"short(?:s|ed|ing)?|"
    r"open(?:s|ed|ing)?|"
    r"clos(?:es|ed|ing)|"
    r"trip(?:s|ped|ping)?|"
    r"reset(?:s|ting)?|"
    r"boot(?:s|ed|ing)?|"
    r"init(?:s|ed|ing)?|"
    r"sync(?:s|ed|ing)?|"
    r"lock(?:s|ed|ing)?|"
    r"unlock(?:s|ed|ing)?|"
    r"gate(?:s|d|ing)?|"
    r"trigger(?:s|ed|ing)?"
    r")\b",
    re.IGNORECASE,
)

_DOMAIN_CUES = {
    "thermal": re.compile(
        r"\b(heat|thermal|temperature|conduction|convection|radiation|"
        r"insulat(?:e|ion|ed)|refrigerant|evaporat(?:e|or|ion)|condens(?:e|er|ation)|"
        r"boil(?:ing)?|melt(?:ing)?|freez(?:ing)?|calorie|joule|kelvin|celsius|"
        r"fahrenheit|thermostat|entropy|enthalpy|latent|sensible|"
        r"heat\s+pump|heat\s+exchanger|thermal\s+mass|specific\s+heat)\b",
        re.IGNORECASE,
    ),
    "bio": re.compile(
        r"\b(cell|cellular|mitochondri|nucleus|nucleic|protein|enzyme|"
        r"metabol(?:ism|ic)|respirat(?:ion|ory)|photosynth(?:esis|etic)|"
        r"circulat(?:ion|ory)|digest(?:ion|ive)|neuron|synapse|hormone|"
        r"immune|antibod(?:y|ies)|bacteri(?:a|um)|virus|viral|dna|rna|"
        r"gene|genetic|genome|chromosome|tissue|organ|muscle|blood|"
        r"heart|lung|liver|kidney|brain|nerve|reflex|homeostasis|"
        r"torpor|hibernat(?:ion|e)|arousal|dormancy|circadian)\b",
        re.IGNORECASE,
    ),
    "mechanical": re.compile(
        r"\b(gear|gears|piston|cylinder|crankshaft|camshaft|bearing|"
        r"spring|lever|pulley|belt|chain|sprocket|clutch|transmission|"
        r"torque|friction|inertia|momentum|velocity|acceleration|"
        r"force|pressure|valve|pump|turbine|rotor|stator|impeller|"
        r"blade|blades|disposal|grinder|shredder|centrifugal|"
        r"hydraulic|pneumatic|actuator|linkage|joint|hinge|"
        r"ratchet|pawl|detent|governor|flywheel|damper|shock)\b",
        re.IGNORECASE,
    ),
    "wave": re.compile(
        r"\b(wave|wavelength|frequency|amplitude|phase|oscillat(?:ion|e)|"
        r"resonan(?:ce|t)|interfer(?:ence|e)|diffract(?:ion|e)|refract(?:ion|e)|"
        r"reflect(?:ion|e)|polariz(?:ation|e)|spectrum|spectral|photon|"
        r"laser|microwave|radio|ultrasound|acoustic|sonar|radar|"
        r"harmonic|standing\s+wave|doppler|modulat(?:ion|e)|"
        r"carrier|sideband|antenna|transducer|piezo|vibrat(?:ion|e))\b",
        re.IGNORECASE,
    ),
    "compute": re.compile(
        r"\b(algorithm|algorithmic|compute|computing|processor|cpu|gpu|"
        r"memory|cache|register|pipeline|thread|process|kernel|"
        r"instruction|opcode|byte|bit|word|address|pointer|stack|heap|"
        r"queue|buffer|packet|protocol|network|router|switch|"
        r"encrypt(?:ion|ed)?|hash(?:ing)?|sort(?:ing)?|search(?:ing)?|"
        r"binary|hex|logic\s+gate|transistor|circuit|chip|silicon|"
        r"neural\s+network|machine\s+learning|model|training|inference|"
        r"latency|latency|throughput|bandwidth|clock|cycle|"
        r"state\s+machine|finite\s+state|automaton|compiler|parser)\b",
        re.IGNORECASE,
    ),
}

_NUMBERS_UNITS = re.compile(
    r"(?:"
    r"\b\d+(?:\.\d+)?\s*(?:%|percent|°\s*[CF]|deg(?:rees?)?\s*[CF]?|"
    r"Hz|kHz|MHz|GHz|BPM|rpm|RPM|ms|us|µs|ns|s|sec|seconds?|"
    r"min|minutes?|h|hr|hours?|km|m|cm|mm|µm|nm|kg|g|mg|"
    r"W|kW|MW|V|mV|A|mA|Ω|ohm|J|kJ|cal|kcal|"
    r"Pa|kPa|MPa|bar|psi|atm|"
    r"L|l|mL|ml|gal|"
    r"m/s|km/h|mph|"
    r"dB|dBA|"
    r"K|°K|"
    r"x|×)(?!\w)"
    r"|"
    r"\b\d+(?:\.\d+)?\s*(?:to|-|–|—)\s*\d+(?:\.\d+)?\b"
    r"|"
    r"\b\d+\s*:\s*\d+\b"
    r"|"
    r"\b\d+(?:\.\d+)?\s*/\s*\d+(?:\.\d+)?\b"
    r")",
    re.IGNORECASE,
)

_CONTRAST = re.compile(
    r"\b(vs\.?|versus|whereas|unlike|instead\s+of|rather\s+than|"
    r"compared\s+to|in\s+contrast|on\s+the\s+other\s+hand|"
    r"but\s+not|not\s+only|however|although|though|while\s+)\b",
    re.IGNORECASE,
)

_TECH_TERMS = re.compile(
    r"\b([A-Z][a-z]+(?:[A-Z][a-z]+)+|[A-Z]{2,}[a-z]*|"
    r"[a-z]+(?:tion|sion|ment|ity|ness|ance|ence|ism|ist|ize|ify|"
    r"ology|ography|metry|scopy|genesis|lysis|stasis|trophy|"
    r"phobia|philia|morphism|tropic|genic|pathic|static|dynamic))\b"
)

_EXPLANATORY = re.compile(
    r"\b(because|therefore|thus|hence|consequently|as\s+a\s+result|"
    r"which\s+means|this\s+means|in\s+other\s+words|for\s+example|"
    r"for\s+instance|specifically|namely|that\s+is|i\.e\.|e\.g\.|"
    r"first|second|third|then|next|finally|step\s+\d|"
    r"causes|leads\s+to|results\s+in|gives\s+rise\s+to|"
    r"so\s+that|in\s+order\s+to|by\s+doing\s+so)(?!\w)",
    re.IGNORECASE,
)

_BOILERPLATE = re.compile(
    r"^\s*(?:"
    r"in\s+this\s+(?:article|section|chapter|post|piece)|"
    r"as\s+(?:we|you)\s+(?:will\s+)?see|"
    r"let(?:'s| us)\s+(?:begin|start|dive|explore|look)|"
    r"welcome\s+to|thank\s+you\s+for\s+reading|"
    r"before\s+we\s+(?:begin|start|dive)|"
    r"in\s+conclusion|to\s+summarize|in\s+summary|"
    r"as\s+mentioned\s+(?:earlier|above|before)|"
    r"stay\s+tuned|read\s+on|more\s+on\s+this\s+later"
    r")\b",
    re.IGNORECASE,
)

_SENTENCE_SPLIT = re.compile(r"[.!?]+(?:\s+|$)")


# ---------------------------------------------------------------------------
# Stage 1: local paragraph scoring
# ---------------------------------------------------------------------------

def _clamp01(x: float) -> float:
    if x < 0.0:
        return 0.0
    if x > 1.0:
        return 1.0
    return x


def _safe_num(value: Any, default: float = 0.0) -> float:
    """Coerce client JSON values to a finite float without raising."""
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        f = float(value)
    else:
        try:
            f = float(str(value).strip())
        except (TypeError, ValueError, OverflowError):
            return default
    if f != f or f in (float("inf"), float("-inf")):
        return default
    return f


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else str(value)


def _score_one(text: str, in_viewport: bool) -> tuple[float, list[str]]:
    """Score a single paragraph's visualizability in 0..1."""
    signals: list[str] = []
    if not text:
        return 0.0, signals

    stripped = text.strip()
    n_chars = len(stripped)
    if n_chars == 0:
        return 0.0, signals

    score = 0.0

    # --- mechanism & causal verbs ---
    mech_matches = _MECHANISM_VERBS.findall(stripped)
    if mech_matches:
        # unique-ish count, capped
        n_mech = min(len(mech_matches), 6)
        score += 0.10 + 0.05 * n_mech
        signals.append("mechanism_verbs")

    # --- domain cues ---
    domain_hits = 0
    for name, rx in _DOMAIN_CUES.items():
        if rx.search(stripped):
            domain_hits += 1
            signals.append(f"domain_{name}")
    if domain_hits:
        score += 0.08 * min(domain_hits, 3)

    # --- numbers, units, ratios, ranges ---
    num_matches = _NUMBERS_UNITS.findall(stripped)
    if num_matches:
        n_num = min(len(num_matches), 5)
        score += 0.08 + 0.04 * n_num
        signals.append("numbers_units")

    # --- explicit contrasts ---
    if _CONTRAST.search(stripped):
        score += 0.10
        signals.append("contrast")

    # --- technical concept density ---
    tech_matches = _TECH_TERMS.findall(stripped)
    if tech_matches:
        density = len(tech_matches) / max(1, n_chars / 100.0)
        score += min(0.15, 0.04 * density)
        signals.append("tech_density")

    # --- explanatory structure ---
    expl_matches = _EXPLANATORY.findall(stripped)
    if expl_matches:
        score += min(0.12, 0.04 * len(expl_matches))
        signals.append("explanatory")

    # --- sentence count / structure ---
    sentences = [s for s in _SENTENCE_SPLIT.split(stripped) if s.strip()]
    if len(sentences) >= 2:
        score += 0.04
        signals.append("multi_sentence")

    # --- viewport focus bonus ---
    if in_viewport:
        score += VIEWPORT_BONUS
        signals.append("in_viewport")

    # --- penalty for very short / boilerplate ---
    if n_chars < SHORT_PARAGRAPH_CHARS:
        score -= 0.25
        signals.append("short_penalty")
    if _BOILERPLATE.search(stripped):
        score -= 0.20
        signals.append("boilerplate_penalty")

    return _clamp01(score), signals


def score_paragraphs(
    paragraphs: list[dict[str, Any]],
    margin_px: int = 360,
    viewport_h: int = 900,
) -> list[dict[str, Any]]:
    """Stage 1: local, < 1 ms scoring + negative-space slot allocation.

    Input paragraphs: list of dicts {id, text, top, height} (optional in_viewport).
    Returns list of dicts preserving input order, each with:
        id, text, top, height, in_viewport, score, signals,
        placement, slot_allocated, anchor_top, rank
    """
    if not paragraphs:
        return []

    placement = "margin" if margin_px >= MIN_MARGIN_PX else "inline-pill"

    results: list[dict[str, Any]] = []
    for index, p in enumerate(paragraphs):
        if not isinstance(p, dict):
            continue
        pid = p.get("id")
        if pid is None:
            pid = index
        text = _safe_text(p.get("text", ""))
        top = _safe_num(p.get("top", 0), 0.0)
        height = _safe_num(p.get("height", 0), 0.0)
        if "in_viewport" in p and p["in_viewport"] is not None:
            in_vp = bool(p["in_viewport"])
        else:
            in_vp = 0 <= top < _safe_num(viewport_h, 900.0)

        score, signals = _score_one(text[:1200], in_vp)
        if isinstance(p.get("table"), dict):
            score = min(1.0, score + 0.35)
            signals.append("structured_table")
        scored_row = {
            "id": pid,
            "text": text,
            "top": top,
            "height": height,
            "in_viewport": in_vp,
            "score": round(score, 4),
            "signals": signals,
            "placement": placement,
            "slot_allocated": False,
            "anchor_top": None,
            "rank": None,
        }
        if isinstance(p.get("table"), dict):
            scored_row["table"] = p["table"]
        results.append(scored_row)

    # --- greedy slot allocation by descending score ---
    candidates = [r for r in results if r["score"] >= MIN_CANDIDATE_SCORE]
    candidates.sort(key=lambda r: (-r["score"], r["top"]))

    allocated_anchors: list[float] = []
    rank = 0
    for cand in candidates:
        anchor = int(cand["top"])
        if placement == "margin":
            # enforce minimum vertical gap between anchored margin cards
            if any(abs(anchor - a) < MIN_ANCHOR_GAP_PX for a in allocated_anchors):
                continue
        allocated_anchors.append(anchor)
        cand["slot_allocated"] = True
        cand["anchor_top"] = anchor
        rank += 1
        cand["rank"] = rank

    return results



_SSL_CTX: ssl.SSLContext | None = None


def _get_ssl_context() -> ssl.SSLContext:
    global _SSL_CTX
    if _SSL_CTX is None:
        ctx = ssl.create_default_context()
        if os.path.isfile("/etc/ssl/cert.pem"):
            ctx.load_verify_locations("/etc/ssl/cert.pem")
        _SSL_CTX = ctx
    return _SSL_CTX


def _fireworks_chat(
    api_key: str,
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.0,
    max_tokens: int = 800,
    response_format: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Direct Fireworks Nexus chat completion strictly using model='auto' & reasoning_effort='none'."""
    payload: dict[str, Any] = {
        "model": LLM_MODEL,
        "reasoning_effort": LLM_REASONING_EFFORT,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if response_format is not None:
        payload["response_format"] = response_format
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {inference.api_key(api_key)}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    guard = default_attempt_guard()
    conn = http.client.HTTPSConnection(inference.HOST, timeout=timeout, context=_get_ssl_context())
    rec = None
    try:
        rec = guard.before_send()
        try:
            conn.request("POST", inference.PATH, body=inference.chat_body(body), headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
        except Exception as exc:
            guard.after_error(rec, exc)
            raise
        guard.after_response(rec, resp.status, raw)
        if resp.status >= 400:
            raise RuntimeError(f"Fireworks HTTP {resp.status}: {raw[:400]!r}")
        return json.loads(raw.decode("utf-8"))
    finally:
        try:
            conn.close()
        except OSError:
            pass


def _strip_xml_decl(svg_str: str) -> str:
    if not svg_str:
        return ""
    s = svg_str.lstrip()
    if s.startswith("<?xml"):
        end = s.find("?>")
        if end != -1:
            s = s[end + 2:].lstrip()
    return s


_SELECT_SYSTEM = (
    "You are a technical editor selecting the highest-leverage concepts in an article "
    "to visualize as compact margin SVG diagrams. Return STRICT JSON matching the schema. "
    "Select 1..{max_slots} VISUALIZE items and explicitly mark filler, intro fluff, "
    "transitions, or low-value paragraphs as SKIP. "
    "Prefer concrete mechanisms, physical/biological cycles, state transitions, "
    "counterintuitive facts, or quantitative comparisons. "
    "Each decision must reference an exact paragraph_id string from the input. "
    "Keep term concise (2-5 words), anchor_phrase an exact short phrase from that paragraph, "
    "excerpt a 1-2 sentence excerpt from that paragraph, and reason <= 90 chars."
)

_SELECT_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "visualization_decisions",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "decisions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "paragraph_id": {"type": "string"},
                            "term": {"type": "string"},
                            "anchor_phrase": {"type": "string"},
                            "reason": {"type": "string"},
                            "excerpt": {"type": "string"},
                            "action": {"type": "string", "enum": ["VISUALIZE", "SKIP"]},
                        },
                        "required": ["paragraph_id", "term", "anchor_phrase", "reason", "excerpt", "action"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["decisions"],
            "additionalProperties": False,
        },
    },
}


def _extract_json(content: Any) -> dict[str, Any]:
    if isinstance(content, dict):
        return content
    if not isinstance(content, str):
        return {}
    s = content.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z0-9]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    try:
        return json.loads(s)
    except Exception:
        pass
    m = re.search(r"\{.*\}", s, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    return {}


def _anchor_top_for(paragraph: dict[str, Any], anchor_phrase: str) -> float:
    text = _safe_text(paragraph.get("text", ""))
    top = _safe_num(paragraph.get("top", 0), 0.0)
    height = _safe_num(paragraph.get("height", 0), 0.0)
    if not text or not anchor_phrase:
        return top
    idx = text.find(anchor_phrase)
    if idx < 0:
        idx = text.lower().find(anchor_phrase.lower())
    if idx < 0:
        return top
    frac = idx / max(1, len(text))
    return round(top + frac * height, 1)


def _render_svg_pair(kind: str, term: str, items: list[Any], meta: dict[str, Any]) -> tuple[str, str, float]:
    t_svg = time.perf_counter()
    svg_bytes = render.svg_for(kind, term, items, meta=meta)
    svg_us = (time.perf_counter() - t_svg) * 1_000_000.0
    if isinstance(svg_bytes, (bytes, bytearray)):
        svg_str = bytes(svg_bytes).decode("utf-8", "replace")
    else:
        svg_str = str(svg_bytes)
    return svg_str, _strip_xml_decl(svg_str), svg_us


def analyze_article(
    paragraphs: list[dict[str, Any]],
    margin_px: int = 360,
    max_slots: int = 4,
    nexus: RichNexus | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """2-Stage Negative-Space & Concept Decision Model over Modal."""
    t0 = time.perf_counter()
    margin_px = _safe_num(margin_px, 360.0)
    try:
        max_slots = int(max_slots)
    except (TypeError, ValueError, OverflowError):
        max_slots = 4
    max_slots = max(1, min(8, max_slots))
    if len(paragraphs) > 200:
        viewport_top = min((p.get("top", 0) for p in paragraphs if p.get("in_viewport")), default=0)
        paragraphs = sorted(paragraphs, key=lambda p: (
            not p.get("in_viewport"), abs(p.get("top", 0) - viewport_top)
        ))[:200]
    scored = score_paragraphs(paragraphs, margin_px=margin_px)
    stage1_ms = (time.perf_counter() - t0) * 1000.0
    placement = "margin" if margin_px >= MIN_MARGIN_PX else "inline-pill"

    ranked = sorted(
        (p for p in scored if p["slot_allocated"]), key=lambda p: p["rank"]
    )
    if not ranked:
        return {
            "slots": [],
            "diagrams": [],
            "skipped": [],
            "stats": {
                "stage1_ms": round(stage1_ms, 3),
                "stage2_select_s": 0.0,
                "stage2_gen_s": 0.0,
                "wall_s": round(time.perf_counter() - t0, 4),
                "svg_total_us": 0.0,
                "model": nexus.model if nexus is not None else None,
                "prompt_tokens": 0,
                "completion_tokens": 0,
            },
        }

    pool = ranked[: max(max_slots * 2, 8)]
    by_id: dict[str, dict[str, Any]] = {}
    for i, p in enumerate(pool):
        raw_id = p.get("id", i)
        by_id[str(raw_id)] = p

    ranked = sorted(scored, key=lambda p: (-_safe_num(p.get("score", 0.0)), _safe_num(p.get("top", 0.0))))
    pool = ranked[: max(max_slots * 2, 8)]
    candidates = [
        {
            "paragraph_id": str(p.get("id", idx)),
            "text": _safe_text(p.get("text", ""))[:4000 if isinstance(p.get("table"), dict) else 1200],
            "score": round(_safe_num(p.get("score", 0.0)), 4),
            "signals": list(p.get("signals", [])),
        }
        for idx, p in enumerate(pool)
    ]

    user_msg = json.dumps({"max_slots": max_slots, "paragraphs": candidates}, ensure_ascii=False)
    messages = [
        {"role": "system", "content": _SELECT_SYSTEM.format(max_slots=max_slots)},
        {"role": "user", "content": user_msg},
    ]

    t_sel = time.perf_counter()
    prompt_tokens = 0
    completion_tokens = 0
    decisions: list[dict[str, Any]] = []
    selection_degraded = False
    owns_nexus = nexus is None
    if owns_nexus:
        pool_sz = max(4, max_slots)
        nexus = RichNexus(api_key, pool_size=pool_sz) if api_key is not None else RichNexus(pool_size=pool_sz)
    model_used = getattr(nexus, "model", "")
    try:
        if not owns_nexus or api_key is None:
            resp = nexus.chat({
                "messages": messages,
                "temperature": 0.0,
                "max_tokens": 900,
                "response_format": _SELECT_SCHEMA,
            }, timeout=20.0)
        else:
            resp = _fireworks_chat(
                api_key,
                messages,
                temperature=0.0,
                max_tokens=900,
                response_format=_SELECT_SCHEMA,
                timeout=20.0,
            )
        if isinstance(resp, dict) and resp.get("model"):
            model_used = str(resp["model"])
        usage = resp.get("usage") if isinstance(resp, dict) else {}
        if not isinstance(usage, dict):
            usage = {}
        prompt_tokens += int(_safe_num(usage.get("prompt_tokens", 0), 0))
        completion_tokens += int(_safe_num(usage.get("completion_tokens", 0), 0))
        choices = resp.get("choices") if isinstance(resp, dict) else None
        choice0 = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
        message = choice0.get("message") if isinstance(choice0.get("message"), dict) else {}
        content = message.get("content", "")
        parsed = _extract_json(content)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("decisions"), list):
            raise ValueError("Invalid diagram selection")
        decisions = parsed["decisions"]
    except Exception as exc:
        logging.warning("Diagram selection failed: %s", type(exc).__name__)
        selection_degraded = True
    stage2_select_s = time.perf_counter() - t_sel

    selected: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for d in decisions:
        if not isinstance(d, dict):
            continue
        action = str(d.get("action", "SKIP")).upper()
        pid_key = str(d.get("paragraph_id", ""))
        orig_pid = by_id[pid_key].get("id", pid_key) if pid_key in by_id else d.get("paragraph_id")
        if action != "VISUALIZE":
            skipped.append({
                "paragraph_id": orig_pid,
                "term": d.get("term", ""),
                "reason": d.get("reason", ""),
                "action": "SKIP",
            })
            continue
        if pid_key not in by_id or pid_key in seen_ids:
            continue
        if len(selected) >= max_slots:
            skipped.append({
                "paragraph_id": orig_pid,
                "term": d.get("term", ""),
                "reason": "max_slots reached",
                "action": "SKIP",
            })
            continue
        seen_ids.add(pid_key)
        d_copy = dict(d)
        d_copy["_pid_key"] = pid_key
        d_copy["paragraph_id"] = orig_pid
        selected.append(d_copy)

    if not selected and selection_degraded:
        top = ranked[0]
        pid_key = str(top.get("id", 0))
        selected.append({
            "_pid_key": pid_key,
            "paragraph_id": top.get("id", 0),
            "term": " ".join((top.get("text", "") or "").split()[:4])[:40] or "Concept",
            "anchor_phrase": "",
            "reason": "fallback top-scored paragraph",
            "excerpt": (top.get("text", "") or "")[:240],
            "action": "VISUALIZE",
        })

    slots: list[dict[str, Any]] = []
    for d in selected:
        p = by_id[d["_pid_key"]]
        anchor_phrase = _safe_text(d.get("anchor_phrase", ""))
        anchor_top = _anchor_top_for(p, anchor_phrase)
        slot = {
            "paragraph_id": d["paragraph_id"],
            "term": _safe_text(d.get("term", "")).strip() or "Concept",
            "anchor_phrase": anchor_phrase,
            "reason": _safe_text(d.get("reason", "")),
            "excerpt": (_safe_text(d.get("excerpt", "")) or _safe_text(p.get("text", ""))[:300]).strip(),
            "placement": placement,
            "anchor_top": anchor_top,
            "score": _safe_num(p.get("score", 0.0)),
            "signals": list(p.get("signals", [])),
        }
        if isinstance(p.get("table"), dict):
            slot["table"] = p["table"]
            table_text = _safe_text(p.get("text", ""))[:4000].strip()
            if table_text:
                slot["excerpt"] = table_text
        slots.append(slot)

    # Enforce non-overlapping vertical spacing for margin cards
    slots.sort(key=lambda s: s["anchor_top"])
    if placement == "margin":
        last_top: float | None = None
        for s in slots:
            if last_top is not None and s["anchor_top"] - last_top < MIN_ANCHOR_GAP_PX:
                s["anchor_top"] = round(last_top + MIN_ANCHOR_GAP_PX, 1)
            last_top = s["anchor_top"]

    t_gen = time.perf_counter()
    diagrams: list[dict[str, Any]] = []
    svg_total_us = 0.0

    if slots:
        try:
            def _plan(slot: dict[str, Any]):
                try:
                    plan = table_chart.plan_topic_with_table(
                        nexus, slot["term"], slot["excerpt"], slot.get("table")
                    )
                    if not isinstance(plan, dict):
                        raise ValueError("plan_topic returned non-dict")
                    kind = str(plan.get("kind", "FLOW")).upper()
                    raw_items = plan.get("items")
                    items = list(raw_items) if isinstance(raw_items, (list, tuple)) else []
                    raw_meta = plan.get("meta")
                    meta = raw_meta if isinstance(raw_meta, dict) else {}
                    if isinstance(slot.get("table"), dict):
                        meta = dict(meta)
                        meta["table"] = slot["table"]
                        kind = table_chart.kind_for_table(kind, slot["table"])
                    svg_str, svg_inline, svg_us = _render_svg_pair(kind, slot["term"], items, meta)
                    return slot, plan, kind, items, meta, svg_str, svg_inline, svg_us, None
                except Exception as exc:
                    return slot, {}, "", [], {}, "", "", 0.0, f"{type(exc).__name__}: {exc}"

            with ThreadPoolExecutor(max_workers=len(slots)) as ex:
                futures = [ex.submit(_plan, slot) for slot in slots]
                results = []
                for slot, future in zip(slots, futures):
                    try:
                        results.append(future.result())
                    except Exception as exc:
                        logging.warning("Diagram generation failed: %s", type(exc).__name__)
                        skipped.append({
                            "paragraph_id": slot["paragraph_id"],
                            "term": slot["term"],
                            "reason": "Diagram generation failed",
                            "action": "SKIP",
                        })
        finally:
            if owns_nexus:
                nexus.close()

        for slot, plan, kind, items, meta, svg_str, svg_inline, svg_us, err in results:
            if err is not None:
                skipped.append({
                    "paragraph_id": slot["paragraph_id"],
                    "term": slot["term"],
                    "reason": err[:240],
                    "action": "ERROR",
                })
                continue
            svg_total_us += svg_us
            prompt_tokens += int(_safe_num(plan.get("prompt_tokens", 0), 0))
            completion_tokens += int(_safe_num(plan.get("completion_tokens", 0), 0))
            if plan.get("model"):
                model_used = str(plan["model"])
            raw_modes = plan.get("modes")
            raw_gauges = plan.get("gauges")
            diagram = {
                "paragraph_id": slot["paragraph_id"],
                "term": slot["term"],
                "anchor_phrase": slot["anchor_phrase"],
                "reason": slot["reason"],
                "excerpt": slot["excerpt"],
                "placement": slot["placement"],
                "anchor_top": slot["anchor_top"],
                "score": slot["score"],
                "signals": slot["signals"],
                "kind": kind,
                "theme": plan.get("theme", "general"),
                "subtitle": plan.get("subtitle", ""),
                "items": items,
                "modes": raw_modes if isinstance(raw_modes, list) else [],
                "gauges": raw_gauges if isinstance(raw_gauges, list) else [],
                "meta": meta,
                "svg": svg_str,
                "svg_inline": svg_inline,
                "svg_us": round(svg_us, 1),
                "model": plan.get("model", model_used),
                "seconds": round(_safe_num(plan.get("seconds", 0.0)), 4),
            }
            if isinstance(slot.get("table"), dict):
                diagram["table"] = slot["table"]
            diagrams.append(diagram)

    elif owns_nexus:
        nexus.close()

    stage2_gen_s = time.perf_counter() - t_gen
    wall_s = time.perf_counter() - t0

    return {
        "slots": slots,
        "diagrams": diagrams,
        "skipped": skipped,
        "stats": {
            "stage1_ms": round(stage1_ms, 3),
            "stage2_select_s": round(stage2_select_s, 4),
            "stage2_gen_s": round(stage2_gen_s, 4),
            "wall_s": round(wall_s, 4),
            "svg_total_us": round(svg_total_us, 1),
            "model": model_used,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "degraded": "Diagram selection failed" if selection_degraded else None,
        },
    }


# ---------------------------------------------------------------------------
# Voice Intent Resolution (Local < 0.5 ms controls + Live Nexus spawn_diagram)
# ---------------------------------------------------------------------------

_RE_QUESTION_LEAD = re.compile(
    r"^\s*(?:wait[,\s]+|hey[,\s]+|um[,\s]+)?(?:why|how|what|when|where|who|is|does|can|could|explain|describe|tell\s+me)\b",
    re.I,
)
_RE_NEXT = re.compile(r"\b(next(?:\s+step)?|forward)\b", re.I)
_RE_PREV = re.compile(r"\b(previous(?:\s+step)?|prev|go\s+back|back)\b", re.I)
_RE_STEP = re.compile(r"\bstep\s+(1|2|3|4|one|two|three|four)\b", re.I)
_RE_COOLING = re.compile(r"(?:flip\s+to\s+cool(?:ing)?|cooling)(?:\s+mode)?", re.I)
_RE_HEATING = re.compile(r"(?:flip\s+to\s+heat(?:ing)?|heating)(?:\s+mode)?", re.I)
_RE_MOTOR_ON = re.compile(r"\b(run\s+motor|spin(?:\s+motor)?|start\s+motor|motor\s+on)\b", re.I)
_RE_MOTOR_OFF = re.compile(r"\b(stop\s+motor|cutaway|motor\s+off)\b", re.I)
_RE_PLAY = re.compile(r"\b(play|resume)\b", re.I)
_RE_PAUSE = re.compile(r"\b(?:pause|stop)\b", re.I)
_RE_PHASE = re.compile(r"(?:set\s+)?phase(?:\s+(?:shift|to|at))?\s+(-?\d{1,3})(?:\s*(?:°|deg(?:rees?)?))?", re.I)
_RE_TORPOR = re.compile(r"\b(deep\s+torpor|torpor)\b", re.I)
_RE_AROUSAL = re.compile(r"\barousal\b", re.I)

_STEP_WORDS = {"1": 1, "2": 2, "3": 3, "4": 4, "one": 1, "two": 2, "three": 3, "four": 4}

_COMMAND_THEME_HINTS: dict[tuple[str, Any], tuple[str, ...]] = {
    ("mode", "cooling"): ("thermal",),
    ("mode", "heating"): ("thermal",),
    ("mode", "motor_on"): ("mechanical",),
    ("mode", "cutaway"): ("mechanical",),
    ("state", "deep_torpor"): ("bio",),
    ("state", "arousal"): ("bio",),
}


def _resolve_target(
    existing_diagrams: list[dict[str, Any]] | None,
    active_paragraph: dict[str, Any] | str | None,
    command: str | None = None,
    value: Any = None,
) -> Any:
    active_id = None
    if isinstance(active_paragraph, dict):
        active_id = active_paragraph.get("id", active_paragraph.get("paragraph_id"))

    if existing_diagrams and isinstance(existing_diagrams, (list, tuple)):
        # 1. Prefer diagram matching command theme (e.g., cooling -> thermal, phase -> wave)
        wanted_themes = ("wave",) if command == "phase" else _COMMAND_THEME_HINTS.get((command or "", value), ())
        if wanted_themes:
            for d in existing_diagrams:
                if isinstance(d, dict) and d.get("theme") in wanted_themes:
                    return d.get("paragraph_id", d.get("id", active_id))
        # 2. Prefer diagram matching active_paragraph
        if active_id is not None:
            for d in existing_diagrams:
                if isinstance(d, dict) and d.get("paragraph_id", d.get("id")) == active_id:
                    return active_id
        # 3. Fallback to first existing diagram
        first = existing_diagrams[0]
        if isinstance(first, dict):
            return first.get("paragraph_id", first.get("id", active_id))

    return active_id if active_id is not None else 0


def _derive_question_term(question: str) -> str:
    cleaned = re.sub(
        r"^\s*(?:wait|hey|um|uh|so|okay|ok)[,\s]+",
        "",
        question.strip(),
        flags=re.I,
    ).rstrip("?!. ")
    if not cleaned:
        return "Concept"
    if len(cleaned) <= 48:
        return cleaned[0].upper() + cleaned[1:]
    cut = cleaned[:47].rsplit(" ", 1)[0]
    return (cut[0].upper() + cut[1:]) if cut else cleaned[:48]


def voice_resolve(
    transcript: str,
    active_paragraph: dict[str, Any] | str | None,
    existing_diagrams: list[dict[str, Any]] | None = None,
    get_nexus: Callable[[], RichNexus] | None = None,
) -> dict[str, Any]:
    """Resolve spoken transcript into either local UI control or a live Modal diagram."""
    t0 = time.perf_counter()
    text = _safe_text(transcript).strip()

    is_question = text.endswith("?") or bool(_RE_QUESTION_LEAD.search(text))
    command: str | None = None
    value: Any = None

    if text and not is_question:
        text = text.rstrip(".! ").strip()
        m_step = _RE_STEP.fullmatch(text)
        m_phase = _RE_PHASE.fullmatch(text)
        if m_step:
            command = "step"
            value = _STEP_WORDS.get(m_step.group(1).lower(), 1)
        elif m_phase:
            command = "phase"
            value = max(0, min(180, int(m_phase.group(1))))
        elif _RE_MOTOR_ON.fullmatch(text):
            command = "mode"
            value = "motor_on"
        elif _RE_MOTOR_OFF.fullmatch(text):
            command = "mode"
            value = "cutaway"
        elif _RE_COOLING.fullmatch(text):
            command = "mode"
            value = "cooling"
        elif _RE_HEATING.fullmatch(text):
            command = "mode"
            value = "heating"
        elif _RE_TORPOR.fullmatch(text):
            command = "state"
            value = "deep_torpor"
        elif _RE_AROUSAL.fullmatch(text):
            command = "state"
            value = "arousal"
        elif _RE_NEXT.fullmatch(text):
            command = "step_delta"
            value = 1
        elif _RE_PREV.fullmatch(text):
            command = "step_delta"
            value = -1
        elif _RE_PLAY.fullmatch(text):
            command = "play"
            value = True
        elif _RE_PAUSE.fullmatch(text):
            command = "pause"
            value = True

    if command is not None:
        target_id = _resolve_target(existing_diagrams, active_paragraph, command=command, value=value)
        latency_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "action": "control",
            "command": command,
            "value": value,
            "target_id": target_id,
            "latency_ms": round(latency_ms, 4),
        }

    para_text = ""
    paragraph_id: Any = 0
    anchor_top: float = 0.0
    if isinstance(active_paragraph, dict):
        para_limit = 4000 if isinstance(active_paragraph.get("table"), dict) else 600
        para_text = _safe_text(active_paragraph.get("text", ""))[:para_limit]
        paragraph_id = active_paragraph.get("id", active_paragraph.get("paragraph_id", 0))
        anchor_top = _safe_num(active_paragraph.get("top", 0), 0.0)
    elif isinstance(active_paragraph, str):
        para_text = active_paragraph[:600]

    term = _derive_question_term(text)
    excerpt = f"Reader question: {text}\nParagraph: {para_text}".strip() if para_text else text

    nexus = get_nexus() if get_nexus else RichNexus(pool_size=4)
    try:
        active_table = active_paragraph.get("table") if isinstance(active_paragraph, dict) else None
        plan = table_chart.plan_topic_with_table(nexus, term, excerpt, active_table)
    finally:
        if get_nexus is None:
            nexus.close()

    if not isinstance(plan, dict):
        plan = {}
    kind = str(plan.get("kind", "FLOW")).upper()
    raw_items = plan.get("items")
    items = list(raw_items) if isinstance(raw_items, (list, tuple)) else []
    raw_meta = plan.get("meta")
    meta = raw_meta if isinstance(raw_meta, dict) else {}
    if isinstance(active_paragraph, dict) and isinstance(active_paragraph.get("table"), dict):
        meta = dict(meta)
        meta["table"] = active_paragraph["table"]
        kind = table_chart.kind_for_table(kind, active_paragraph["table"])
    svg_str, svg_inline, svg_us = _render_svg_pair(kind, term, items, meta)
    raw_modes = plan.get("modes")
    raw_gauges = plan.get("gauges")

    diagram = {
        "paragraph_id": paragraph_id,
        "term": term,
        "anchor_phrase": "",
        "reason": "voice query",
        "excerpt": excerpt,
        "placement": "margin",
        "anchor_top": anchor_top,
        "score": 1.0,
        "signals": ["voice_query"],
        "kind": kind,
        "theme": plan.get("theme", "general"),
        "subtitle": plan.get("subtitle", ""),
        "items": items,
        "modes": raw_modes if isinstance(raw_modes, list) else [],
        "gauges": raw_gauges if isinstance(raw_gauges, list) else [],
        "meta": meta,
        "svg": svg_str,
        "svg_inline": svg_inline,
        "svg_us": round(svg_us, 1),
        "model": plan.get("model") or nexus.model,
        "seconds": round(_safe_num(plan.get("seconds", 0.0)), 4),
    }
    if isinstance(active_paragraph, dict) and isinstance(active_paragraph.get("table"), dict):
        diagram["table"] = active_paragraph["table"]

    latency_s = time.perf_counter() - t0
    return {
        "action": "spawn_diagram",
        "paragraph_id": paragraph_id,
        "diagram": diagram,
        "latency_s": round(latency_s, 4),
        "model": diagram["model"],
    }
