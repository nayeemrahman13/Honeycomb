"""Lesson planner for Honeycomb Lens generative diagrams (Canvas v2).

Turns one authorized capture + optional question into a stream of teaching
beats (docs/LENS_GENERATIVE_DIAGRAMS.md). The model streams **independent
JSON records**, one per line (NDJSON): a lesson header first, then beats, then
optional claims. Python validates each closed record with
:mod:`lesson_contract` and emits cumulative snapshots so WebKit can paint the
first drawing before later beats exist.

Key product rule (the blank circle): a ``circle`` request with an empty
question is a *teach* request. It must produce a full lesson — never the
quiet/automatic short-circuit that v1 derived from an empty question.

Provider policy: the client is duck-typed with ``stream_json(messages,
on_delta)``. Development can inject any adapter (Modal/DeepSeek); the
buildathon uses ``canvas_planner.RichNexusPlanClient`` over Fireworks Nexus
``model="auto"``. Pass ``client=None`` for deterministic local planning with
no model call (offline replay/testing).

Public API
----------
LessonPlanError, build_lesson_context(...), normalize_lesson_context(ctx),
estimate_depth(ctx) -> {depth, max_tokens}, lesson_context_for_model(ctx),
build_lesson_messages(ctx), stream_lesson(client, ctx, on_prefix, usage),
local_lesson(ctx), recovery_lesson(reason, blocks, verified_crop),
parse_lesson_records(text) -> {header, beats, claims, errors}
"""

import json
import re
import time

import lesson_contract

MAX_QUESTION = 600
MAX_BLOCK_TEXT = 600
MAX_BLOCKS_TO_MODEL = 48
MAX_SUBJECT = 80
# Hard ceiling for one streamed lesson. A five-beat flagship lesson is
# ~800-1,500 output tokens of NDJSON; the depth hint steers length, this cap
# only stops runaway generations and must never cut a lesson short.
MAX_OUTPUT_TOKENS = 2400


class LessonPlanError(Exception):
    def __init__(self, code, message="", errors=None):
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.errors = errors or []

    def to_dict(self):
        return {"code": self.code, "error": self.message, "errors": self.errors}


def _clip(text, limit):
    if not isinstance(text, str):
        return ""
    text = text.strip()
    return text[:limit]


def _clip_subject(text):
    text = _clip(text, MAX_SUBJECT + 1)
    if len(text) <= MAX_SUBJECT:
        return text
    cut = text[:MAX_SUBJECT] if text[MAX_SUBJECT] == " " else text[:MAX_SUBJECT].rsplit(" ", 1)[0]
    cut = cut.rstrip(" ,;:-")
    return cut or text[:MAX_SUBJECT]


def _is_num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# ---------------------------------------------------------------------------
# Context
# ---------------------------------------------------------------------------


def build_lesson_context(kind="circle", question="", blocks=None, selection=None,
                         prior=None, flags=None, now=None, session_id="", followup=False,
                         crop_image=""):
    """Build a bounded lesson planning context.

    ``kind`` is one of ``circle`` (an explicit selection, question optional),
    ``ask`` (typed question about an approved scope), ``followup`` (a question
    about the active lesson) or ``automatic`` (background scan).
    """
    if kind not in lesson_contract.REQUEST_KINDS:
        raise LessonPlanError("INVALID_KIND", "unknown request kind: %s" % kind)
    question = _clip(question, MAX_QUESTION)
    checked = lesson_contract.validate_source_blocks(blocks or [])
    if not checked["ok"]:
        raise LessonPlanError(
            "INVALID_CONTEXT", "source blocks failed validation", checked["errors"]
        )
    norm_blocks = checked["blocks"]
    if selection is not None:
        if not isinstance(selection, dict):
            raise LessonPlanError("INVALID_CONTEXT", "selection must be an object")
        sel_blocks = lesson_contract.validate_source_blocks(selection.get("ocr_blocks") or [])
        if not sel_blocks["ok"]:
            raise LessonPlanError(
                "INVALID_CONTEXT", "selection blocks failed validation", sel_blocks["errors"]
            )
        selection = dict(selection)
        selection["ocr_blocks"] = sel_blocks["blocks"]
    if now is None:
        now = time.time()
    return {
        "kind": kind,
        "question": question,
        "blocks": norm_blocks,
        "selection": selection,
        "prior": prior,
        "flags": dict(flags or {}),
        "now": now,
        "session_id": session_id or "",
        "followup": bool(followup),
        "crop_image": crop_image if isinstance(crop_image, str) else "",
    }


def normalize_lesson_context(context):
    if isinstance(context, dict) and "kind" in context and "question" in context:
        ctx = dict(context)
        ctx.setdefault("blocks", [])
        ctx.setdefault("selection", None)
        ctx.setdefault("prior", None)
        ctx.setdefault("flags", {})
        ctx.setdefault("session_id", "")
        ctx.setdefault("followup", False)
        ctx.setdefault("crop_image", "")
        ctx.setdefault("now", time.time())
        return ctx
    return build_lesson_context(**(context or {}))


def effective_blocks(ctx):
    """Currently verified blocks; for a circle, the authorized crop blocks."""
    if ctx.get("selection") is not None:
        return list(ctx["selection"].get("ocr_blocks") or [])
    return list(ctx.get("blocks") or [])


def source_ids(ctx):
    return [b["id"] for b in effective_blocks(ctx)]


def verified_crop(ctx):
    sel = ctx.get("selection")
    return bool(sel and sel.get("verified"))


def selection_text(ctx):
    blocks = effective_blocks(ctx)
    if blocks:
        return " ".join(b["text"] for b in blocks)
    return _clip(ctx.get("question"), MAX_BLOCK_TEXT)


# ---------------------------------------------------------------------------
# Depth + token budget (cost rule: budgets are generation-side, never truncate)
# ---------------------------------------------------------------------------

_EQUATION_RE = re.compile(r"^[^A-Za-z]*[A-Za-z]?[\s]*[-+*/=().\d\sA-Za-z]*=[^=]+$")
_LINEAR_RE = re.compile(r"^\s*(-?\d*\.?\d*)\s*\*?\s*([A-Za-z])\s*([+-]\s*\d+\.?\d*)?\s*=\s*(-?\d+\.?\d*)\s*$")


def detect_equation(text):
    """Return the first token in `text` that looks like an equation, or None.

    An equation token may contain digits, arithmetic, parentheses, '=' and
    isolated single-letter variables — but no words (prose is not an equation).
    """
    for token in re.split(r"[.;,\n]", text or ""):
        token = token.strip()
        if not token or "=" not in token or len(token) > 60:
            continue
        if not re.search(r"\d", token) or token.count("=") != 1:
            continue
        # Strip isolated single-letter variables, then require pure arithmetic.
        stripped = re.sub(r"(?<![A-Za-z])[A-Za-z](?![A-Za-z])", " ", token)
        if re.fullmatch(r"[-+*/=().\d\s]+", stripped):
            return token
    return None


def parse_linear_equation(expr):
    """Parse ``a*x + b = c`` (any single letter variable). Returns (a, b, c, var) or None."""
    m = _LINEAR_RE.match(expr.replace(" ", ""))
    if not m:
        return None
    a_raw, var, b_raw, c_raw = m.group(1), m.group(2), m.group(3), m.group(4)
    a = float(a_raw) if a_raw not in ("", "-") else (-1.0 if a_raw == "-" else 1.0)
    b = float(b_raw.replace(" ", "")) if b_raw else 0.0
    c = float(c_raw)
    if a == 0.0:
        return None
    return (a, b, c, var)


def find_equation(ctx):
    """Find an equation in the selection: per block first, then joined text."""
    for block in effective_blocks(ctx):
        found = detect_equation(block.get("text"))
        if found:
            return found
    return detect_equation(selection_text(ctx))


def estimate_depth(ctx):
    """Choose a starting depth and its output-token budget from context cues.

    Cues are form-based (equation present, many related blocks, question
    shape) — never subject templates. The model may override the hint.
    """
    blocks = effective_blocks(ctx)
    question = ctx.get("question") or ""
    text = selection_text(ctx)
    if find_equation(ctx) or re.search(r"\b(simulate|drag|move|try|change)\b", question.lower()):
        depth = "simulation"
    elif len(blocks) >= 6 or re.search(r"\b(architecture|system|how does|pipeline|layers?)\b", question.lower()):
        depth = "architecture"
    elif len(blocks) >= 2 or question or ctx.get("kind") == "circle":
        # A circle and a typed request deserve equal depth: a blank circle on
        # one word ("Transformer") is a full teach request, not a summary.
        depth = "relationship"
    else:
        depth = "simple"
    budgets = {"simple": 200, "relationship": 400, "architecture": 800, "simulation": 1200}
    return {"depth": depth, "max_tokens": budgets[depth]}


# ---------------------------------------------------------------------------
# Model payload + messages
# ---------------------------------------------------------------------------


def lesson_context_for_model(ctx):
    """Bounded model payload: ids and text only — never geometry or placement."""
    blocks = effective_blocks(ctx)
    question = ctx.get("question") or ""
    payload = {
        "request_kind": ctx.get("kind") or "circle",
        "question": question,
        "blocks": [
            {"id": b["id"], "text": _clip(b["text"], MAX_BLOCK_TEXT)}
            for b in blocks[:MAX_BLOCKS_TO_MODEL]
        ],
        "depth_hint": estimate_depth(ctx)["depth"],
        "flags": {
            # A blank circle is an explicit teach request, never automatic.
            "automatic": ctx.get("kind") == "automatic",
            "blank_circle": ctx.get("kind") == "circle" and not question.strip(),
            "followup": bool(ctx.get("followup")),
            "has_user_ink": bool((ctx.get("flags") or {}).get("has_user_ink")),
            "has_crop_image": bool(crop_image_for_model(ctx)),
        },
    }
    prior = ctx.get("prior")
    if isinstance(prior, dict):
        payload["prior"] = {
            "subject": _clip_subject(prior.get("subject")),
            "beats": [
                {"id": b.get("id"), "caption": _clip(b.get("caption") or "", 200)}
                for b in (prior.get("beats") or [])[:8]
                if isinstance(b, dict)
            ],
            "params": prior.get("params") or {},
        }
    return payload


SYSTEM_PROMPT = """You are the drawing tutor inside Honeycomb Lens. The reader circled something they are stuck on. You teach the way a great teacher uses a blackboard: recognize what they already see, draw one connection, then let them change one thing so the reason clicks.

Output STRICT RULES — one JSON record per line (NDJSON), no prose, no code fences, no markdown:

1. First line, the lesson header:
{"subject": "<=80 chars naming the concept", "depth": "simple|relationship|architecture|simulation", "anchor": "<source id from blocks, or ''>", "expandable": ["topic", ...]}

2. Then 2..6 beats, one JSON object per line, IN ORDER. Beat 1 is the preview: it must be independently useful — a reader who stops there still learned one real thing. Each beat:
{"id": "b1", "caption": "<=280 chars, short conversational sentence, the language of the page", "basis": "source|background|illustration|interpretation", "sources": ["o1"], "elements": [...], "interaction": {...}}

3. Optional claim records, one per line, AFTER the beats they cite:
{"beat": "b1", "text": "<=200 chars", "basis": "source|illustration|interpretation", "sources": ["o1"]}

ELEMENTS (each beat needs 1..6; ids must be unique across the WHOLE lesson; reference earlier elements by id):
- {"t":"text","id":"w1","text":"...","style":"ink|accent|proposed","mark":"underline|circle"}
- {"t":"node","id":"n1","label":"...","shape":"box|circle|pill","tone":0..3}
- {"t":"link","from":"n1","to":"n2","style":"solid|dashed|arrow|arc","label":"..."}
- {"t":"equation","id":"e1","expression":"2x + 3 = 11","highlight":["+ 3"]}
- {"t":"plot","id":"p1","x":{"min":0,"max":60,"label":"quantity"},"y":{"min":0,"max":160,"label":"price"},"curves":[{"expr":"140 - 2*x","label":"demand"},{"expr":"20 + 2*x","label":"supply"}],"points":[{"x":"30","y":"80","label":"equilibrium"}],"hlines":[{"at":"P","label":"ceiling"}],"vlines":[{"at":"(140 - P) / 2","label":"Qd"}]}
  Plots always use the letter x as the horizontal variable inside curves (write "140 - 2*x", never Q or t). Both axes are required. Any other letter in a plot must be a parameter declared by a drag or value interaction in this lesson.
  Movable point: declare a drag parameter p, make the moving curve depend on p, and set a point's x to p exactly: {"t":"plot","id":"p2","x":{"min":-2,"max":2,"label":"x"},"y":{"min":-1,"max":5,"label":"y"},"curves":[{"expr":"x*x","label":"curve"},{"expr":"2*p*x-p*p","label":"tangent"}],"points":[{"x":"p","y":"p*p","label":""}]} with {"kind":"drag","id":"x5","prompt":"Drag the marked point along the curve.","param":"p","min":-2,"max":2,"step":0.1,"start":1,"readouts":[{"label":"Slope","expr":"2*p"}]}.
- {"t":"matrix","id":"m1","rows":["tok1","tok2"],"cols":["tok1","tok2"],"marks":[{"r":0,"c":1,"kind":"off"}]}
- {"t":"sequence","id":"s1","items":[{"label":"tok1"},{"label":"tok2","sub":"pronoun"}],"emphasis":[0]}
- {"t":"path","id":"g1","d":"M 100 80 L 140 80 ...","label":"...","rotate":"angle","fill":"none","stroke":2,"width":2}
- {"t":"note","target":"n1 or $caption","text":"...","style":"margin|badge"}

EXPRESSIONS (wherever you see expr/at/rotate/when) use ONLY: numbers, parameters you declared, + - * / %, comparisons, && ||, and min max abs floor ceil round. Example: "max((140 - P) / 2 - (P - 20) / 2, 0)". A name is a parameter only after a drag or value interaction declares it with "param"; derived quantities are written out as expressions of declared parameters, never as new names. With no interaction, use numbers only.

INTERACTIONS (at most one per beat, offer exactly one meaningful experiment in the whole lesson):
- {"kind":"select","id":"x1","prompt":"...","options":[{"value":"a","label":"...","reveal":["g2"],"highlight":["n1"]}]}
- {"kind":"step","id":"x2","prompt":"...","steps":[{"label":"remove 3 from both sides","reveal":["e2"],"highlight":["e1"]}]}
- {"kind":"drag","id":"x3","prompt":"...","param":"P","min":0,"max":160,"step":5,"start":60,"unit":"$","readouts":[{"label":"shortage","expr":"max((140 - P) / 2 - (P - 20) / 2, 0)"}]}
- {"kind":"value","id":"x4","prompt":"...","param":"kv","options":[{"value":1,"label":"1 KV head"}],"readouts":[{"label":"cache size","expr":"kv * 128"}]}
A drag "start" is where the slider opens; pick the state that shows the lesson's point (omitted, it opens mid-range).

TEACHING RULES:
- flags.blank_circle means the reader circled this and asked nothing: that IS the question "help me understand this". Teach it fully at the depth the concept deserves; never answer that there is nothing to explain and never shrink it to a one-line summary.
- depth_hint is only a starting point from the shape of the selection. A single circled term that names a rich idea (an architecture, a mechanism, a theorem) deserves the depth of that idea.
- When flags.has_crop_image is true the attached image is exactly what the reader circled (and any ink they drew). Read it; cite no source ids for what only the image shows.
- Rhythm: Recognize (name what they circled, using their words) -> Illustrate (draw the relationship) -> Explain (why it matters) -> Experiment (one local change they control) -> Understand (the sentence that makes it click).
- Ground every beat: basis "source" only when the supplied blocks literally support it; "illustration" for your own examples (mark them); "interpretation" for readings of prose; "background" for outside knowledge.
- Use the learner's own words, numbers and notation. Short conversational captions. No walls of text.
- Captions must agree with the math on screen: name each quantity the way its element or readout labels it, and never upgrade a raw score to a result (a query·key match score is not yet an attention weight; a weight is the normalized score).
- Scientific sketches must disclose simplifying assumptions in a note or caption. Never present an illustrative example as a measured value from the page.
- For literature, prefer linked annotations on the actual wording over diagrams that distort the reading.
- Only claim computed numbers the runtime can check with expressions. Everything quantitative goes through readouts/expr.
- Art direction: build a precise, connected visual explanation. Begin immediately with a concrete example and a visible relationship. Skip "You circled", generic introductions, title echoes and filler. Keep the subject under six words. Prefer captions under 110 characters.
- For relationships put 2-4 short nodes and their links IN THE SAME beat. Use different tones for distinct roles. Show actual examples, not generic labels. For quantitative changes put the experiment directly on the plot it controls. Never invent a numeric law as a substitute for a qualitative explanation. For passages, make each step highlight the actual quoted words.
- The preview beat needs no interaction and no later beat to make sense.
- Choose depth honestly: simple idea -> 2 beats; relationship -> 3; architecture -> 4-5; simulation -> 4-6. Stop when it clicks."""


def crop_image_for_model(ctx):
    """The authorized crop, only when text alone cannot carry the selection.

    Text is preferred when OCR found words; the crop is attached for ink or
    when the circle holds no readable text (a figure, a diagram, weak OCR).
    """
    image = ctx.get("crop_image") or ""
    if not (isinstance(image, str) and image.startswith("data:image/")):
        return ""
    if ctx.get("kind") != "circle" or ctx.get("followup"):
        return ""
    if (ctx.get("flags") or {}).get("has_user_ink") or not effective_blocks(ctx):
        return image
    return ""


def build_lesson_messages(ctx):
    payload = lesson_context_for_model(ctx)
    text = json.dumps(payload, ensure_ascii=False)
    image = crop_image_for_model(ctx)
    content = text
    if image:
        content = [
            {"type": "text", "text": text},
            {"type": "image_url", "image_url": {"url": image}},
        ]
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": content},
    ]


# ---------------------------------------------------------------------------
# NDJSON record parsing (streamed and final)
# ---------------------------------------------------------------------------


def parse_lesson_records(text):
    """Parse NDJSON lesson records from text.

    Returns {header, beats, claims, bad_lines}. Tolerates code fences and
    blank lines; a line that is not valid JSON is reported, not fatal.
    """
    header = None
    beats = []
    claims = []
    bad_lines = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("```"):
            continue
        try:
            record = json.loads(line)
        except ValueError:
            bad_lines.append(line[:80])
            continue
        if not isinstance(record, dict):
            bad_lines.append(line[:80])
            continue
        if isinstance(record.get("beats"), list) or ("subject" in record and "elements" not in record):
            header = record
        elif "elements" in record:
            beats.append(record)
        elif "beat" in record and "text" in record:
            claims.append(record)
        else:
            bad_lines.append(line[:80])
    return {"header": header, "beats": beats, "claims": claims, "bad_lines": bad_lines}


def _snapshot(header, beats, claims):
    lesson = {"v": 2}
    subject = _clip_subject((header or {}).get("subject"))
    if subject:
        lesson["subject"] = subject
    depth = (header or {}).get("depth")
    if depth in lesson_contract.DEPTHS:
        lesson["depth"] = depth
    anchor = (header or {}).get("anchor")
    if isinstance(anchor, str):
        lesson["anchor"] = anchor
    if beats:
        lesson["beats"] = beats[: lesson_contract.LIMITS["max_beats"]]
    if claims:
        lesson["claims"] = claims[: lesson_contract.LIMITS["max_claims"]]
    expandable = (header or {}).get("expandable")
    if isinstance(expandable, list):
        lesson["expandable"] = [
            _clip(t, lesson_contract.LIMITS["max_topic"])
            for t in expandable[: lesson_contract.LIMITS["max_expandable"]]
            if isinstance(t, str) and t.strip()
        ]
    return lesson


def _prune_lesson(header, beats, claims, validate, source_ids, verified_crop):
    """Largest in-order lesson whose beats (then claims) pass ``validate``.

    A malformed beat is dropped rather than discarding every beat after it;
    a later beat that depends on a dropped one fails and is dropped too.
    Returns the normalized lesson, or None when no beat survives.
    """
    kept = []
    for beat in beats:
        trial = _snapshot(header, kept + [beat], [])
        if validate(trial, source_ids=source_ids, verified_crop=verified_crop)["ok"]:
            kept.append(beat)
    if not kept:
        return None
    kept_claims = []
    for claim in claims:
        trial = _snapshot(header, kept, kept_claims + [claim])
        if validate(trial, source_ids=source_ids, verified_crop=verified_crop)["ok"]:
            kept_claims.append(claim)
    chk = validate(_snapshot(header, kept, kept_claims), source_ids=source_ids, verified_crop=verified_crop)
    return chk["lesson"] if chk["ok"] else None


def _derive_subject(ctx, beats):
    for beat in beats:
        caption = _clip_subject(beat.get("caption"))
        if caption:
            words = caption.split()
            return _clip_subject(" ".join(words[:10]))
    text = selection_text(ctx)
    if text:
        return _clip_subject(" ".join(text.split()[:8]))
    return "Your selection"


# ---------------------------------------------------------------------------
# Local deterministic lesson (offline mode; quotes only, never invents)
# ---------------------------------------------------------------------------


def local_lesson(ctx):
    """Deterministic offline lesson. Generic and form-based only: it quotes
    the authorized source and reacts to *shapes* of content (an equation, two
    adjacent blocks), never subject templates. Never fabricates facts."""
    blocks = effective_blocks(ctx)
    question = ctx.get("question") or ""
    text = selection_text(ctx)
    ids = [b["id"] for b in blocks][:4]
    beats = []

    # Recognize: underline what the reader circled, in their own words.
    focus = _clip(text or question, 160) or "your selection"
    beats.append({
        "id": "b1",
        "caption": "Here's what you circled. Let's start from what's already on the page.",
        "basis": "source",
        "sources": ids[:2],
        "elements": [{"t": "text", "id": "w1", "text": focus, "style": "ink", "mark": "underline"}],
    })

    # Illustrate: equation if the selection is one; otherwise the page's own
    # arrangement of its two longest blocks.
    equation = find_equation(ctx)
    if equation:
        beats.append({
            "id": "b2",
            "caption": "This is an equation: both sides must stay equal, whatever we do.",
            "basis": "source",
            "sources": ids[:1],
            "elements": [{"t": "equation", "id": "e1", "expression": equation}],
        })
    elif len(blocks) >= 2:
        ordered = sorted(blocks, key=lambda b: len(b.get("text", "")), reverse=True)[:2]
        beats.append({
            "id": "b2",
            "caption": "Two parts of your selection, side by side, exactly as the page presents them.",
            "basis": "source",
            "sources": [ordered[0]["id"], ordered[1]["id"]],
            "elements": [
                {"t": "node", "id": "n1", "label": _clip(ordered[0]["text"], 48), "shape": "box"},
                {"t": "node", "id": "n2", "label": _clip(ordered[1]["text"], 48), "shape": "box"},
                {"t": "link", "from": "n1", "to": "n2", "style": "solid"},
            ],
        })

    # Explain: a note anchored to the drawing, quoting the source.
    grounded = _clip(text or question, 160)
    beats.append({
        "id": "b3",
        "caption": "In the page's own words:" if grounded else "The page itself says it best here.",
        "basis": "source",
        "sources": ids[:2],
        "elements": [{"t": "note", "target": "w1", "text": grounded or focus, "style": "margin"}],
    })

    # Experiment: only when a linear equation is actually present (form, not
    # subject): step through solving it, checked by substitution.
    if equation:
        parsed = parse_linear_equation(equation)
        if parsed:
            a, b, c, var = parsed
            rhs = c - b
            if abs(rhs / a - round(rhs / a)) < 1e-9:
                x = int(round(rhs / a))
                e2 = "%s = %s" % (equation.split("=")[0].strip(), _fmt_num(rhs))
                e3 = "%s = %s" % (var, _fmt_num(x))
                beats.append({
                    "id": "b4",
                    "caption": "Try it: take the same thing from both sides, then split both sides evenly. Equality survives both moves.",
                    "basis": "illustration",
                    "elements": [
                        {"t": "equation", "id": "e2", "expression": e2},
                        {"t": "equation", "id": "e3", "expression": e3},
                    ],
                    "interaction": {
                        "kind": "step",
                        "id": "x1",
                        "prompt": "Step through the moves.",
                        "steps": [
                            {"label": "Start", "highlight": ["e1"]},
                            {"label": "Remove %s from both sides" % _fmt_num(b) if b else "Remove nothing", "reveal": ["e2"], "highlight": ["e2"]},
                            {"label": "Split both sides into %s groups" % _fmt_num(a), "reveal": ["e3"], "highlight": ["e3"]},
                        ],
                    },
                })

    # Understand: the one-sentence takeaway plus follow-up topics.
    takeaway = _clip(text or question, 120) or focus
    beats.append({
        "id": "b5",
        "caption": "That's the whole idea in one line.",
        "basis": "source",
        "sources": ids[:1],
        "elements": [{"t": "text", "id": "w2", "text": takeaway, "style": "accent"}],
    })

    lesson = {
        "v": 2,
        "subject": _derive_subject(ctx, []),
        "depth": estimate_depth(ctx)["depth"],
        "beats": beats,
    }
    if ctx.get("selection") is not None and ctx["selection"].get("verified"):
        lesson["anchor"] = "selection"
    elif ids:
        lesson["anchor"] = ids[0]
    if question:
        lesson["expandable"] = [_clip(question, 48)]
    return lesson


def _fmt_num(value):
    if float(value).is_integer():
        return str(int(round(value)))
    return ("%.4f" % value).rstrip("0").rstrip(".")


def recovery_lesson(reason, blocks=None, verified_crop=False):
    """A short, honest recovery lesson (explicit requests always answer)."""
    blocks = blocks or []
    ids = [b["id"] for b in blocks[:2]]
    captions = {
        "unreadable": "I couldn't read that selection clearly. Circle it a little larger, or type your question.",
        "empty": "I don't have anything to look at yet. Circle the part you're stuck on, or ask about this screen.",
        "error": "I couldn't build that explanation. Try circling the part again or asking once more.",
    }
    caption = captions.get(reason, captions["error"])
    lesson = {
        "v": 2,
        "subject": "Try again",
        "depth": "simple",
        "beats": [{
            "id": "b1",
            "caption": caption,
            "basis": "background",
            "sources": ids,
            "elements": [{"t": "text", "id": "w1", "text": "Circle it again, or type a question.", "style": "ink"}],
        }],
    }
    if ids:
        lesson["anchor"] = ids[0]
    elif verified_crop:
        lesson["anchor"] = "selection"
    return lesson


# ---------------------------------------------------------------------------
# Streaming entry point
# ---------------------------------------------------------------------------


def stream_lesson(client, ctx, on_prefix=None, *, usage=None):
    """Stream one lesson and return the final validated lesson dict.

    ``on_prefix(lesson)`` fires with each cumulative snapshot that validates
    (header + closed beats so far). The returned lesson is complete when
    possible; when the stream is cut or the final record set fails complete
    validation, the validated prefix is returned with phase metadata in
    ``lesson["_phase"]`` ("complete" | "partial"). Raises LessonPlanError for
    invalid context or transport failure with nothing salvageable.
    """
    if usage is not None:
        usage.clear()
        usage["model_requests"] = 0
    ctx = normalize_lesson_context(ctx)
    if ctx.get("followup"):
        prior = ctx.get("prior")
        if not isinstance(prior, dict) or not prior.get("beats"):
            raise LessonPlanError("CONTEXT_MISSING", "follow-up needs the active lesson context")
    else:
        blocks = effective_blocks(ctx)
        if not blocks and not ctx.get("selection"):
            if ctx.get("kind") == "automatic":
                return None  # background scans stay quiet on empty screens
            return recovery_lesson("empty", blocks)

    if client is None:
        lesson = local_lesson(ctx) if not ctx.get("followup") else _local_followup(ctx)
        if on_prefix is not None:
            on_prefix(_prefix_view(lesson, 1))
            if len(lesson.get("beats") or []) > 1:
                on_prefix(_prefix_view(lesson, len(lesson["beats"])))
        return _finish_local(lesson)

    messages = build_lesson_messages(ctx)
    sid = source_ids(ctx)
    vcrop = verified_crop(ctx)
    buffer = []
    header = {"subject": _derive_subject(ctx, [])}
    beats = []
    claims = []
    emitted_sig = [None]

    def _emit_snapshot():
        lesson = _snapshot(header, beats, claims)
        chk = lesson_contract.validate_lesson_prefix(lesson, source_ids=sid, verified_crop=vcrop)
        if chk["ok"]:
            norm = chk["lesson"]
        else:
            norm = _prune_lesson(header, beats, claims, lesson_contract.validate_lesson_prefix, sid, vcrop)
            if norm is None:
                return
        first = (norm.get("beats") or [{}])[0]
        if not (first.get("elements") or []):
            return  # not independently useful yet
        sig = json.dumps(norm, sort_keys=True, ensure_ascii=False)
        if sig == emitted_sig[0]:
            return
        emitted_sig[0] = sig
        if on_prefix is not None:
            on_prefix(norm)

    def _consume_line(line):
        nonlocal header, claims
        stripped = line.strip()
        if not stripped or stripped.startswith("```"):
            return
        try:
            record = json.loads(stripped)
        except ValueError:
            return  # drop malformed refinements
        if not isinstance(record, dict):
            return
        if isinstance(record.get("beats"), list) or ("subject" in record and "elements" not in record):
            merged = dict(header or {})
            merged.update({k: v for k, v in record.items() if k in ("subject", "depth", "anchor", "expandable")})
            header = merged
        elif "elements" in record:
            if len(beats) < lesson_contract.LIMITS["max_beats"]:
                beats.append(record)
        elif "beat" in record and "text" in record:
            if len(claims) < lesson_contract.LIMITS["max_claims"]:
                claims.append(record)
        _emit_snapshot()

    def on_delta(delta):
        if not isinstance(delta, str) or not delta:
            return
        buffer.append(delta)
        text = "".join(buffer)
        while "\n" in text:
            line, text = text.split("\n", 1)
            _consume_line(line)
        buffer[:] = [text]

    if usage is not None:
        usage["model_requests"] = usage.get("model_requests", 0) + 1
    try:
        returned = client.stream_json(messages, on_delta)
    except Exception as exc:  # noqa: BLE001 - transport failure
        if beats:
            lesson = _snapshot(header, beats, claims)
            lesson["_phase"] = "partial"
            return lesson
        raise LessonPlanError("MODEL_ERROR", "%s: %s" % (type(exc).__name__, exc))

    final_text = ""
    if isinstance(returned, dict) and isinstance(returned.get("beats"), list):
        # Non-streaming full lesson object.
        header = returned
        beats = list(returned["beats"] or [])
        claims = list(returned.get("claims") or [])
    else:
        if isinstance(returned, str) and returned.strip() and not buffer:
            for line in returned.splitlines():
                _consume_line(line)
        else:
            final_text = "".join(buffer)
            for line in final_text.splitlines():
                _consume_line(line)
        if usage is not None and hasattr(client, "last_usage"):
            usage.update(client.last_usage)

    if not beats:
        # Nothing painted: salvage the header sentence or recover honestly.
        subject = _clip_subject(header.get("subject"))
        if subject:
            return recovery_lesson("error", effective_blocks(ctx), vcrop)
        raise LessonPlanError("EMPTY_RESPONSE", "model produced no teaching beats")

    lesson = _snapshot(header, beats, claims)
    if not lesson.get("subject"):
        lesson["subject"] = _derive_subject(ctx, beats)
    chk = lesson_contract.validate_lesson(lesson, source_ids=sid, verified_crop=vcrop)
    if chk["ok"]:
        return chk["lesson"]
    header = dict(header, subject=lesson["subject"])
    # Drop malformed beats rather than discarding the whole drawing.
    pruned = _prune_lesson(header, beats, claims, lesson_contract.validate_lesson, sid, vcrop)
    if pruned is None:
        pruned = _prune_lesson(header, beats, claims, lesson_contract.validate_lesson_prefix, sid, vcrop)
        if pruned is not None:
            pruned["_phase"] = "partial"
    if pruned is None:
        return recovery_lesson("error", effective_blocks(ctx), vcrop)
    if usage is not None:
        usage["dropped_beats"] = len(beats) - len(pruned.get("beats") or [])
    return pruned


def _prefix_view(lesson, count):
    view = dict(lesson)
    view["beats"] = (lesson.get("beats") or [])[:count]
    view.pop("_phase", None)
    return view


def _finish_local(lesson):
    phase = lesson.pop("_phase", None)
    out = dict(lesson)
    if phase:
        out["_phase"] = phase
    return out


def _local_followup(ctx):
    """Offline follow-up: answer from the prior lesson's own captions."""
    prior = ctx.get("prior") or {}
    question = ctx.get("question") or ""
    captions = [
        _clip(b.get("caption"), 200)
        for b in (prior.get("beats") or [])
        if isinstance(b, dict) and b.get("caption")
    ]
    answer = captions[-1] if captions else "Let's look at that again — circle the part once more."
    if question:
        answer = "About %s — %s" % (_clip(question, 80), answer)
    return {
        "v": 2,
        "subject": _clip_subject(prior.get("subject")) or "Your question",
        "depth": "simple",
        "beats": [{
            "id": "f1",
            "caption": answer,
            "basis": "background",
            "elements": [{"t": "text", "id": "fw1", "text": answer, "style": "ink"}],
        }],
    }
