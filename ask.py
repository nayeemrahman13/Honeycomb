"""Ask Honeycomb: one question -> one visual explanation, grounded in the active passage.

Resolution order:
1. Spoken/typed control commands (next step, flip to cooling, pause ...).
2. Curated offline explanations (ask_examples.json) matched to the question and passage.
3. One concise live Fireworks Nexus plan (when a key is available and local_only is false).
4. A helpful no_match message that keeps the current explanation on screen.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import render
import table_chart
from rich_nexus import KINDS, THEMES, RichNexus

_BASE = Path(__file__).with_name("ask_examples.json")
_EXAMPLES = None
_CACHE: dict[tuple, dict] = {}
_CACHE_MAX = 128

_STOP = {
    "what", "why", "how", "does", "do", "did", "the", "this", "that", "these", "those",
    "with", "from", "about", "into", "when", "where", "which", "there", "here", "they",
    "them", "then", "than", "have", "has", "had", "was", "were", "are", "can", "could",
    "would", "should", "actually", "really", "mean", "means", "explain", "tell", "show",
    "just", "like", "work", "works", "working", "happen", "happens", "please",
}
_FOLLOWUP = ("it", "its", "that", "this", "they", "them", "those", "these", "he", "she")
_GENERIC_KW = {
    "what is", "what are", "how does", "how do", "how it", "why does", "why do", "work",
    "works", "explain", "overview", "how does it", "how can", "instead of the glass",
}


def _examples() -> dict:
    global _EXAMPLES
    if _EXAMPLES is None:
        _EXAMPLES = json.loads(_BASE.read_text(encoding="utf-8"))
    return _EXAMPLES


def _clean(text, limit: int) -> str:
    s = " ".join(str(text or "").strip().split())
    return s[:limit]


def _clean_table(table) -> dict | None:
    if not isinstance(table, dict):
        return None
    header = table.get("header")
    rows = table.get("rows")
    if not isinstance(header, list) or not isinstance(rows, list) or not 2 <= len(header) <= 24:
        return None
    width = len(header)
    if not rows or len(rows) > 200:
        return None
    if not all(isinstance(cell, str) for cell in header):
        return None
    if any(not isinstance(row, list) or len(row) != width or not all(isinstance(cell, str) for cell in row) for row in rows):
        return None
    return {
        "title": str(table.get("title") or "")[:160],
        "header": [cell[:500] for cell in header],
        "rows": [[cell[:500] for cell in row] for row in rows],
    }


def _tokens(question: str) -> list[str]:
    words = re.findall(r"[a-z0-9°]+", question.lower())
    return [w for w in words if len(w) >= 3 and w not in _STOP]


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", str(text or "").strip())
    return [p.strip() for p in parts if p.strip()]


def _clip_xml_decl(svg: str) -> str:
    s = svg.lstrip()
    if s.startswith("<?xml"):
        i = s.find("?>")
        if i != -1:
            s = s[i + 2:].lstrip()
    return s


def _compile_diagram_plan(term: str, plan: dict, table: dict | None = None) -> dict:
    kind = str(plan.get("kind") or "FLOW").upper()
    if kind not in KINDS:
        kind = "FLOW"
    if isinstance(table, dict):
        kind = table_chart.kind_for_table(kind, table)
    theme = str(plan.get("theme") or "general")
    if theme not in THEMES:
        theme = "general"
    items = []
    for it in plan.get("items") or []:
        if isinstance(it, dict):
            items.append({
                "label": str(it.get("label") or "")[:28],
                "body": str(it.get("body") or "")[:180],
                "icon": str(it.get("icon") or "spark"),
                "stat": str(it.get("stat") or "")[:24],
            })
    if not items:
        raise ValueError("plan has no items")
    modes = plan.get("modes") or []
    gauges = plan.get("gauges") or []
    hero_step = plan.get("hero_step", 0)
    if isinstance(hero_step, bool) or not isinstance(hero_step, int) or not (0 <= hero_step < len(items)):
        hero_step = 0
    # Thermal CYCLE rigs pin components to physical slots; the payload item list
    # must follow the same permutation the renderer applies, so the detail panel
    # opened from a hotspot (items[data-step]) is that hotspot's own component.
    slot_order = render.thermal_cycle_order(kind, term, items, theme, modes)
    if slot_order is not None:
        items = [items[j] for j in slot_order] + list(items[4:])
        if hero_step in slot_order:
            hero_step = slot_order.index(hero_step)
    meta = {
        "theme": theme,
        "subtitle": str(plan.get("subtitle") or "")[:75],
        "why_here": str(plan.get("why_here") or "")[:84],
        "hero_step": hero_step,
        "modes": modes,
        "gauges": gauges,
    }
    if isinstance(table, dict):
        meta["table"] = table
    raw = render.svg_for(kind, term, items, meta=meta)
    svg = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    return {
        "kind": kind,
        "theme": theme,
        "subtitle": meta["subtitle"],
        "why_here": meta["why_here"],
        "hero_step": hero_step,
        "items": items,
        "modes": modes,
        "gauges": gauges,
        "svg_inline": _clip_xml_decl(svg),
    }


def _parse_control(question: str):
    q = re.sub(r"[^a-z0-9°\s-]", " ", question.lower()).strip()
    q = re.sub(r"\s+", " ", q)
    if not q:
        return None
    if re.search(r"\b(flip|switch|change|set)\b.*\b(cooling|heat(ing)?)\b", q):
        return ("cooling" if "cool" in q else "heating"), None
    if re.search(r"\b(run|start|turn on|spin)\b.*\b(motor|loop|sim|animation|flow)\b", q) or q in ("run", "play", "start"):
        return "play", None
    if re.search(r"\b(stop|pause|freeze)\b.*\b(motor|loop|sim|animation|flow|it)?\b", q) and not re.search(r"\bwhy\b|\bhow\b", q):
        return "pause", None
    m = re.search(r"\bstep\s*([1-4])\b", q)
    if m:
        return "step", int(m.group(1))
    if re.search(r"\b(next|advance)\b", q) and not re.search(r"\bwhy\b|\bhow\b|\bwhat\b", q):
        return "next", None
    if re.search(r"\b(previous|prev|last)\b.*\b(step|one|explanation)?\b", q) and not re.search(r"\bwhy\b|\bhow\b", q):
        return "prev", None
    if re.search(r"\b(go back|previous explanation|undo|back)\b", q) and len(q.split()) <= 5:
        return "back", None
    if re.search(r"^(replay|again|do that again|show (me )?that again|say that again)$", q):
        return "replay", None
    return None


def _rank_paragraphs(question: str, paragraphs: list[dict], active_id: str | None, explicit_id: str | None, previous: dict | None) -> tuple[str, str]:
    if not paragraphs:
        return "p-0", ""
    by_id = {p["id"]: p for p in paragraphs}
    if explicit_id and explicit_id in by_id:
        return explicit_id, by_id[explicit_id]["text"]
    toks = _tokens(question)
    qlow = question.lower()
    is_followup = any(re.search(r"\b" + re.escape(w) + r"\b", qlow) for w in _FOLLOWUP)
    best_id, best_score = None, -1.0
    for i, p in enumerate(paragraphs):
        text = p["text"].lower()
        score = 0.0
        for tok in toks:
            if tok in text:
                score += 2.0 if len(tok) >= 5 else 1.0
        for phrase in re.findall(r"[a-z][a-z\- ]{5,}", qlow):
            phrase = phrase.strip()
            if len(phrase) >= 8 and phrase in text:
                score += 3.0
        if p["id"] == active_id:
            score += 0.8
        if is_followup and previous and previous.get("paragraph_id") == p["id"]:
            score += 2.5
        if previous and previous.get("paragraph_id") == p["id"]:
            score += 0.6
        score -= i * 0.01
        if score > best_score:
            best_score, best_id = score, p["id"]
    if best_id is None:
        best_id = active_id if active_id in by_id else paragraphs[0]["id"]
    return best_id, by_id[best_id]["text"]


def _topic_score(topic: dict, question: str, paragraph_text: str) -> float:
    qlow = question.lower()
    plow = paragraph_text.lower()
    score = 0.0
    for alias in topic.get("aliases") or []:
        if alias in qlow:
            score += 3.0 + len(alias) * 0.05
    for kw in topic.get("paragraph_keywords") or []:
        if kw in plow:
            score += 1.2
    return score


def _pick_topic(question: str, paragraph_text: str, previous: dict | None) -> dict | None:
    topics = _examples().get("topics") or []
    if not topics:
        return None
    qlow = question.lower()
    alias_scores = []
    for t in topics:
        score = 0.0
        for alias in t.get("aliases") or []:
            if alias in qlow:
                score += 3.0 + len(alias) * 0.05
        for it in t.get("intents") or []:
            for kw in it.get("match") or []:
                if kw in _GENERIC_KW:
                    continue
                if kw in qlow:
                    score += 1.6 + min(len(kw), 24) * 0.02
        alias_scores.append((t, score))
    alias_scores.sort(key=lambda x: x[1], reverse=True)
    best, best_alias = alias_scores[0]

    prev_topic = None
    if previous and previous.get("term"):
        pt = str(previous["term"]).lower()
        for t in topics:
            if pt == t["term"].lower() or pt in (t.get("aliases") or []):
                prev_topic = t
                break
    is_followup = any(re.search(r"\b" + re.escape(w) + r"\b", qlow) for w in _FOLLOWUP)

    if best_alias > 0:
        if prev_topic is not None and is_followup and best is not prev_topic and best_alias < 4.5:
            return prev_topic
        return best
    if prev_topic is not None and is_followup:
        return prev_topic
    generic = {"work", "works", "mean", "means", "explain", "happen", "happens"}
    content = [t for t in _tokens(question) if t not in generic]
    if not content:
        para_scores = sorted(((_topic_score(t, "", paragraph_text), t) for t in topics), key=lambda x: x[0], reverse=True)
        if para_scores and para_scores[0][0] >= 1.2:
            return para_scores[0][1]
    return None


def _match_intent(topic: dict, question: str, previous: dict | None) -> dict:
    intents = topic.get("intents") or []
    qlow = question.lower()
    best, best_score = None, 0.0
    for it in intents:
        score = 0.0
        for kw in it.get("match") or []:
            if kw in qlow:
                score += 1.0 + min(len(kw), 24) * 0.04
        if score > best_score:
            best, best_score = it, score
    if best is None:
        default_id = topic.get("default_intent")
        for it in intents:
            if it.get("id") == default_id:
                return it
        return intents[0] if intents else {}
    return best


_GROUNDING_NOTE = (
    "Illustrative explanation — I couldn't find text in this passage that "
    "supports it, so it is not quoted from the article."
)


def _validate_anchor(quote: str, paragraph_text: str, question: str) -> str:
    """Return a grounding quote only when the passage independently supports it.

    Minimum evidence (finding #22): a curated quote counts only if it appears
    verbatim in the paragraph, and a fallback sentence counts only if it shares
    at least one content token with the question. A sentence with no independent
    connection to the question is never quoted as support — "" is returned so
    the caller marks the answer illustrative instead of sourced.
    """
    q = str(quote or "").strip()
    if q and q in paragraph_text:
        return q
    toks = set(_tokens(question))
    best_s, best_score = "", 0
    for s in _sentences(paragraph_text):
        low = s.lower()
        score = sum(1 for t in toks if t in low)
        if score >= 1 and score > best_score:
            best_s, best_score = s, score
    return best_s[:160]


def _base_result(request_id, question, paragraph_id, action, source, t0, **extra) -> dict:
    out = {
        "request_id": request_id,
        "question": question,
        "active_paragraph_id": paragraph_id,
        "action": action,
        "source": source,
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
    }
    out.update(extra)
    return out


def _build_curated_object(intent: dict, topic: dict, paragraph_id: str, paragraph_text: str, question: str, table: dict | None = None) -> dict:
    otype = str(intent.get("type") or "diagram").lower()
    quote = _validate_anchor(intent.get("anchor_quote") or "", paragraph_text, question)
    answer = str(intent.get("answer") or "").strip()
    term = str(topic.get("term") or intent.get("term") or question[:40])
    obj = {
        "type": otype if otype in ("quick", "ink") else "quick",
        "term": term,
        "anchor": {"paragraph_id": paragraph_id, "quote": quote},
        "answer": answer,
        "grounded": bool(quote),
    }
    if table is not None:
        obj["source_table"] = table
    if not quote:
        # No passage sentence independently supports this answer: present it as
        # illustrative instead of sourced (finding #22).
        obj["grounding_note"] = _GROUNDING_NOTE
    if otype == "diagram":
        plan = dict(intent.get("plan") or {})
        obj["type"] = "diagram"
        obj.update(_compile_diagram_plan(term, plan, table=table))
    return obj


def _live_object(question: str, paragraph_text: str, paragraph_id: str, api_key: str, table: dict | None = None) -> dict | None:
    excerpt = (paragraph_text + "\n\nReader question: " + question).strip()[:4000 if table is not None else 1400]
    term = question.rstrip("?!. ")[:64] or "Question"
    client = RichNexus(api_key, timeout=8, pool_size=2)
    plan = table_chart.plan_topic_with_table(client, term, excerpt, table)
    compiled = _compile_diagram_plan(plan.get("term") or term, plan, table=table)
    quote = _validate_anchor("", paragraph_text, question)
    result = {
        "type": "diagram",
        "term": plan.get("term") or term,
        "anchor": {"paragraph_id": paragraph_id, "quote": quote},
        "answer": str(plan.get("why_here") or plan.get("subtitle") or "").strip(),
        "grounded": bool(quote),
        **({} if quote else {"grounding_note": _GROUNDING_NOTE}),
        **compiled,
    }
    if table is not None:
        result["source_table"] = table
    return result


def resolve_ask(payload: dict, api_key: str | None = None) -> dict:
    """Resolve one spoken/typed question into exactly one action (show one object, control, or no_match)."""
    t0 = time.perf_counter()
    payload = payload if isinstance(payload, dict) else {}
    request_id = payload.get("request_id", 0)
    question = _clean(payload.get("question") or payload.get("transcript"), 500)
    paragraphs = []
    for p in payload.get("paragraphs") or []:
        if isinstance(p, dict) and p.get("id") is not None:
            block = {"id": str(p.get("id")), "text": str(p.get("text") or "")[:4000]}
            table = _clean_table(p.get("table"))
            if table is not None:
                block["table"] = table
            paragraphs.append(block)
    active_id = str(payload.get("active_paragraph_id") or "") or (paragraphs[0]["id"] if paragraphs else "p-0")
    explicit_id = str(payload.get("explicit_paragraph_id") or "") or None
    previous = payload.get("previous") if isinstance(payload.get("previous"), dict) else None
    local_only = bool(payload.get("local_only"))
    if not question:
        return _base_result(request_id, "", active_id, "no_match", "local", t0, message="Ask a question first.")

    # 1. Controls
    ctrl = _parse_control(question)
    if ctrl is not None:
        command, value = ctrl
        return _base_result(request_id, question, active_id, "control", "local", t0, command=command, value=value)

    # 2. Rank the anchor paragraph
    pid, ptext = _rank_paragraphs(question, paragraphs, active_id, explicit_id, previous)
    source_block = next((p for p in paragraphs if p["id"] == pid), {})
    source_table = source_block.get("table")
    if not ptext:
        return _base_result(request_id, question, pid, "no_match", "local", t0,
                             message="I don't have a passage to explain yet. Pick an article or paste some text.")

    # 3. Curated offline explanations
    topic = _pick_topic(question, ptext, previous)
    ink_words = _examples().get("ink_keywords") or []
    if any(k in question.lower() for k in ink_words):
        quote = ""
        if previous and previous.get("quote") and previous.get("paragraph_id") == pid:
            quote = previous["quote"]
        if not quote:
            intent = _match_intent(topic, question, previous) if topic else {}
            quote = _validate_anchor(intent.get("anchor_quote") or "", ptext, question)
        quote = _validate_anchor(quote, ptext, question)
        if quote:
            # Only point at the passage when a real, independently supported
            # quote exists; an ungrounded "where is it" falls through to the
            # honest no_match below instead of claiming "right here".
            obj = {
                "type": "ink",
                "term": (topic or {}).get("term") or (previous or {}).get("term") or "Passage",
                "anchor": {"paragraph_id": pid, "quote": quote},
                "answer": "It is right here in the passage.",
                "grounded": True,
            }
            if source_table is not None:
                obj["source_table"] = source_table
            return _base_result(request_id, question, pid, "show", "local", t0, object=obj, grounded=True)
    if topic is not None:
        intent = _match_intent(topic, question, previous)
        if intent:
            obj = _build_curated_object(intent, topic, pid, ptext, question, table=source_table)
            return _base_result(request_id, question, pid, "show", "local", t0,
                                object=obj, grounded=bool(obj.get("grounded")))

    # 4. One live plan for novel questions
    # Cache key includes the anchor paragraph's identity: identical text in a
    # different paragraph must not reuse a cached answer with a stale anchor.
    cache_key = (pid, hash(ptext), question.lower(), (previous or {}).get("term", ""))
    if cache_key in _CACHE:
        cached = dict(_CACHE[cache_key])
        return _base_result(request_id, question, pid, "show", "cache", t0,
                            object=cached, grounded=bool(cached.get("grounded", True)))
    if not local_only and api_key:
        try:
            obj = (_live_object(question, ptext, pid, api_key, table=source_table)
                   if source_table is not None else _live_object(question, ptext, pid, api_key))
            if obj:
                if len(_CACHE) >= _CACHE_MAX:
                    _CACHE.pop(next(iter(_CACHE)))
                _CACHE[cache_key] = obj
                return _base_result(request_id, question, pid, "show", "live", t0,
                                    object=obj, grounded=bool(obj.get("grounded")))
        except Exception:
            pass

    # 5. Helpful no_match, keeping the current explanation
    suggestions = []
    for t in _examples().get("topics") or []:
        for kw in t.get("paragraph_keywords") or []:
            if kw in ptext.lower():
                suggestions.append((t.get("suggestions") or [""])[0])
                break
    suggestions = [s for s in suggestions if s][:2]
    msg = "I couldn't find that in this passage."
    if suggestions:
        msg += " Try asking: " + " / ".join(suggestions)
    return _base_result(request_id, question, pid, "no_match", "local", t0, message=msg, suggestions=suggestions)
