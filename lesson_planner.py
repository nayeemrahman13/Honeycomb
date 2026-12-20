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
parse_lesson_records(text) -> {header, beats, claims, errors},
choose_representation(ctx) -> {kind, reason},
relationship_first_enabled(), lesson_system_prompt(),
beat_is_complete_relationship(beat), experiment_bound_to_opening(opening, beat),
relationship_first_checks(lesson, source_text="")
"""

import json
import os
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


# ---------------------------------------------------------------------------
# Representation choice (docs/LENS_LEARNING_PLAN.md §3.1)
#
# Choose the drawing by the relationship the reader must compare, change or
# predict — never by subject keyword:
#   changing function   -> plot
#   ordered elimination -> sequence
#   differing knowledge -> two viewpoints with conditional text
#   shared resources    -> compact partition
#   genuine network     -> nodes + links (fallback)
# ---------------------------------------------------------------------------


def _clip_words(text, limit):
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-.") or text[:limit]


def _contract_expr(raw, var="x"):
    """Normalize textbook arithmetic to the contract's explicit DSL.

    ``x^2`` -> ``x*x``, ``2x`` -> ``2*x``. Returns None when the result does
    not compile as an expression in ``var``.
    """
    s = "".join((raw or "").split())
    if not s:
        return None

    def _pow(m):
        base, exp = m.group(1), int(m.group(2))
        if exp < 1 or exp > 4:
            return m.group(0)
        return "*".join([base] * exp)

    s = re.sub(r"\b([A-Za-z])\^(\d)\b", _pow, s)
    s = re.sub(r"(\d)(%s|\()" % re.escape(var), r"\1*\2", s)
    s = re.sub(r"\)(\d|%s|\()" % re.escape(var), r")*\1", s)
    if "^" in s:
        return None
    if not lesson_contract.compile_expr(s, {var})["ok"]:
        return None
    return s


def _substitute_var(expr, old, new):
    return re.sub(r"\b%s\b" % re.escape(old), new, expr)


_PARTITION_RE = re.compile(
    r"\b(\d{1,2})\s+([A-Za-z][A-Za-z /-]{0,30}?)\s+"
    r"(?:share|shares|sharing|split|splits|divide|divides|divided|distribute|distributed|"
    r"group|grouped|grouping|assign|assigned|allocate|allocated|spread)\b"
    r"[^.;\n]{0,40}?\b(\d{1,2})\s+([A-Za-z][A-Za-z /-]{0,30}?)(?=\s|$|[.,;:])",
    re.I,
)


def parse_partition_spec(text):
    """Shared resources stated with counts -> compact partition element.

    Form: "<N> <items> share/split/... <G> <groups>", with N divisible by G.
    Returns None unless every number comes from the source text.
    """
    m = _PARTITION_RE.search(text or "")
    if not m:
        return None
    items, item_noun = int(m.group(1)), " ".join(m.group(2).split())
    start, group_noun = int(m.group(3)), " ".join(m.group(4).split())
    if not (1 <= items <= lesson_contract.LIMITS["max_partition_items"]):
        return None
    if not (1 <= start <= items) or items % start != 0:
        return None
    choices = [start] + [k for k in range(1, items + 1) if items % k == 0 and k != start]
    choices = choices[: lesson_contract.LIMITS["max_partition_choices"]]
    item_label = _clip_words(item_noun.split()[0], 24)
    group_label = _clip_words(group_noun, 24)
    param = re.sub(r"[^A-Za-z0-9]", "", group_noun.split()[0]).lower()
    if not re.match(r"^[A-Za-z]", param or ""):
        param = "groups"
    param = param[:24]
    prompt = _clip(
        "Change the number of %s (the %d %s stay put)." % (group_noun, items, item_noun),
        lesson_contract.LIMITS["max_prompt"],
    )
    readouts = [{
        "label": _clip("%s per group" % item_label, 64),
        "expr": "%d / %s" % (items, param),
    }]
    caption = _clip(
        "Source setting: %d %s grouped into %d %s. Change the number of %s."
        % (items, item_noun, start, group_noun, group_noun),
        lesson_contract.LIMITS["max_caption"],
    )
    return {
        "items": items,
        "itemLabel": item_label,
        "groupLabel": group_label,
        "groups": {"param": param, "start": start, "choices": choices},
        "prompt": prompt,
        "readouts": readouts,
        "caption": caption,
        "source_setting": start,
    }


_NUMBERED_LINE_RE = re.compile(r"^\s*(?:step\s*)?(\d+)[.)]\s+(.+)$", re.I)
_ORDINAL_LINE_RE = re.compile(r"^\s*(first|second|third|then|next|finally)[,:]?\s+(.+)$", re.I)
_ELIMINATION_CUE_RE = re.compile(
    r"\b(discard\w*|eliminat\w*|rule[sd]? out|remov\w*|narrow\w*|halv\w*|half|until|"
    r"one at a time|one by one|step by step|in order|repeat)\b",
    re.I,
)


def _sequence_clauses(text):
    for sep in (r";", r"->", r"→", r"\bthen\b"):
        parts = [p.strip(" ,.") for p in re.split(sep, text) if p.strip(" ,.")]
        if len(parts) >= 2:
            return parts
    parts = [p.strip(" .") for p in re.split(r",", text) if p.strip(" .")]
    return parts if len(parts) >= 3 else []


def parse_sequence_spec(blocks, text):
    """Ordered elimination -> sequence of steps, quoted from the source."""
    numbered = []
    for b in blocks:
        t = (b.get("text") or "").strip()
        m = _NUMBERED_LINE_RE.match(t) or _ORDINAL_LINE_RE.match(t)
        if m:
            numbered.append(m.group(2).strip())
    if len(numbered) >= 2:
        clauses = numbered
    elif _ELIMINATION_CUE_RE.search(text or ""):
        clauses = _sequence_clauses(text or "")
        if len(clauses) < 2:
            clauses = [c.strip() for c in re.split(r"(?<=[.!?])\s+", text or "") if c.strip()]
    else:
        return None
    clauses = [c for c in clauses if len(c) >= 2]
    if len(clauses) < 2:
        return None
    clauses = clauses[: lesson_contract.LIMITS["max_seq_items"]]
    items = [{"label": _clip_words(c, lesson_contract.LIMITS["max_sublabel"])} for c in clauses]
    caption = _clip(
        "Ordered elimination: " + " -> ".join(items[i]["label"] for i in range(min(3, len(items)))),
        lesson_contract.LIMITS["max_caption"],
    )
    return {"items": items, "clauses": clauses, "caption": caption}


_ASIDE_CUE_RE = re.compile(
    r"\b(aside|to the audience|secretly|in secret|does not know|doesn't know|do not know|"
    r"unaware|privately)\b",
    re.I,
)
_HIDDEN_CLAUSE_RE = re.compile(r"\(([^()]{4,140})\)")
_CONTRAST_CUE_RE = re.compile(
    r"\b(earlier|different|actually|secret|but|already|before|while|still|not know|never|only)\b",
    re.I,
)


def parse_viewpoint_spec(blocks, text):
    """Differing knowledge -> two labeled viewpoints + conditional text."""
    joined = " ".join((text or "").split())
    if not joined:
        return None
    hidden = None
    public = joined
    m = _HIDDEN_CLAUSE_RE.search(joined)
    if m and _CONTRAST_CUE_RE.search(m.group(1)):
        hidden = m.group(1).strip()
        public = (joined[: m.start()] + joined[m.end():]).strip()
    elif re.search(r"\b(does not know|doesn't know|do not know|unaware|secretly|in secret)\b",
                   joined, re.I):
        parts = re.split(r"\bbut\b|\bwhile\b|\bhowever\b", joined, maxsplit=1, flags=re.I)
        if len(parts) == 2:
            public, hidden = parts[0].strip(), parts[1].strip()
    aside = bool(_ASIDE_CUE_RE.search(joined))
    if not hidden and not aside:
        return None
    if not hidden:
        hidden = "Only the audience hears this; the others on stage do not."
        basis = "interpretation"
    else:
        basis = "source"
    public = public.strip(" ,.;:")
    return {
        "labels": ("What is public", "What is hidden"),
        "public": _clip_words(public or joined, 180),
        "hidden": _clip_words(hidden, 180),
        "basis": basis,
        "caption": _clip("Two viewpoints: " + _clip_words(public or joined, 180),
                         lesson_contract.LIMITS["max_caption"]),
    }


_DERIVATIVE_RE = re.compile(
    r"derivative\s+of\s+([0-9A-Za-z^+\-*/(). ]+?)\s+is\s+([0-9A-Za-z^+\-*/(). ]+)",
    re.I,
)
_FUNCTION_RE = re.compile(r"\b(?:y|f\s*\(\s*x\s*\))\s*=\s*([0-9xX+\-*/().^ ]+)", re.I)


def _sample_range(exprs, xlo, xhi, params):
    vals = []
    for expr in exprs:
        res = lesson_contract.compile_expr(expr, set(params) | {"x"})
        if not res["ok"]:
            continue
        for i in range(41):
            x = xlo + (xhi - xlo) * i / 40.0
            env = dict(params)
            env["x"] = x
            v = lesson_contract.eval_expr_safe(res["ast"], env)
            if v is not None and _is_num(v):
                vals.append(float(v))
    if not vals:
        return -1.0, 1.0
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-9:
        return lo - 1.0, hi + 1.0
    pad = (hi - lo) * 0.15
    return round(lo - pad, 2), round(hi + pad, 2)


def _parse_function_text(joined):
    m = _DERIVATIVE_RE.search(joined)
    if m:
        base_raw = m.group(1).strip(" ,.")
        deriv_raw = m.group(2).strip(" ,.;")
        base_expr = _contract_expr(base_raw, "x")
        deriv_expr = _contract_expr(deriv_raw, "x")
        if base_expr and deriv_expr:
            base_p = _substitute_var(base_expr, "x", "p")
            deriv_p = _substitute_var(deriv_expr, "x", "p")
            if (lesson_contract.compile_expr(base_p, {"p"})["ok"]
                    and lesson_contract.compile_expr(deriv_p, {"p"})["ok"]):
                tangent = "(%s)*(x - p) + (%s)" % (deriv_p, base_p)
                xlo, xhi, start = -2.0, 2.0, 1.0
                ylo, yhi = _sample_range([base_expr, tangent], xlo, xhi, {"p": start})
                plot = {
                    "t": "plot", "id": "p1",
                    "x": {"min": xlo, "max": xhi, "label": "x"},
                    "y": {"min": ylo, "max": yhi, "label": "y"},
                    "curves": [
                        {"expr": base_expr, "label": _clip_words(base_raw, 32)},
                        {"expr": tangent, "label": "tangent"},
                    ],
                    "points": [{"x": "p", "y": base_p}],
                }
                interaction = {
                    "kind": "drag", "id": "x1",
                    "prompt": "Drag the point along the curve.",
                    "param": "p", "min": xlo, "max": xhi, "step": 0.1, "start": start,
                    "readouts": [{"label": "slope", "expr": deriv_p}],
                }
                caption = _clip(
                    "The derivative of %s is %s: drag the point to see the slope change."
                    % (base_raw, deriv_raw),
                    lesson_contract.LIMITS["max_caption"],
                )
                return {
                    "plot": plot, "interaction": interaction,
                    "caption": caption, "basis": "source",
                }
    m = _FUNCTION_RE.search(joined)
    if m:
        raw = m.group(1).strip(" .,;")
        expr = _contract_expr(raw.replace("X", "x"), "x")
        if expr:
            res = lesson_contract.compile_expr(expr, {"x"})
            if res["ok"]:
                v0 = lesson_contract.eval_expr_safe(res["ast"], {"x": -1.0})
                v1 = lesson_contract.eval_expr_safe(res["ast"], {"x": 1.0})
                expr_p = _substitute_var(expr, "x", "p")
                if (v0 is not None and v1 is not None and abs(v0 - v1) > 1e-9
                        and lesson_contract.compile_expr(expr_p, {"p"})["ok"]):
                    xlo, xhi, start = -3.0, 3.0, 1.0
                    ylo, yhi = _sample_range([expr], xlo, xhi, {})
                    plot = {
                        "t": "plot", "id": "p1",
                        "x": {"min": xlo, "max": xhi, "label": "x"},
                        "y": {"min": ylo, "max": yhi, "label": "y"},
                        "curves": [{"expr": expr, "label": _clip_words(raw, 32)}],
                        "points": [{"x": "p", "y": expr_p}],
                    }
                    interaction = {
                        "kind": "drag", "id": "x1",
                        "prompt": "Drag the point along the curve.",
                        "param": "p", "min": xlo, "max": xhi, "step": 0.1, "start": start,
                        "readouts": [{"label": "y", "expr": expr_p}],
                    }
                    caption = _clip(
                        "y = %s as x changes. Drag the point to see how y responds." % raw,
                        lesson_contract.LIMITS["max_caption"],
                    )
                    return {
                        "plot": plot, "interaction": interaction,
                        "caption": caption, "basis": "source",
                    }
    return None


def parse_function_spec(text, blocks=None):
    """A changing function stated in the source -> plot with a handle.

    Tries each source block first so trailing prose in another block cannot
    leak into the parsed expression."""
    candidates = [(b.get("text") or "") for b in (blocks or [])]
    candidates.append(text or "")
    for raw in candidates:
        joined = " ".join(raw.split())
        if not joined:
            continue
        spec = _parse_function_text(joined)
        if spec:
            return spec
    return None


def _representation_spec(ctx):
    """The relationship-based representation for this selection (with spec)."""
    blocks = effective_blocks(ctx)
    text = selection_text(ctx)
    if not (text or "").strip():
        return {"kind": "text", "reason": "no source text to draw"}
    part = parse_partition_spec(text)
    if part:
        return dict(part, kind="partition",
                    reason="shared resources: a count of items split into groups")
    seq = parse_sequence_spec(blocks, text)
    if seq:
        return dict(seq, kind="sequence",
                    reason="ordered elimination: steps that discard part of the set")
    vp = parse_viewpoint_spec(blocks, text)
    if vp:
        return dict(vp, kind="viewpoints",
                    reason="differing knowledge: what is public vs what is hidden")
    fn = parse_function_spec(text, blocks)
    if fn:
        return dict(fn, kind="plot",
                    reason="changing function: a quantity varies with x")
    eq = find_equation(ctx)
    if eq:
        return {"kind": "equation", "reason": "an equation to solve step by step",
                "equation": eq}
    if len(blocks) >= 2:
        return {"kind": "network",
                "reason": "genuine network: separate parts joined by a link"}
    return {"kind": "text",
            "reason": "single statement with no change, order, split or viewpoint"}


def choose_representation(ctx):
    """Pick the drawing by relationship, not subject (public result)."""
    spec = _representation_spec(ctx)
    return {"kind": spec["kind"], "reason": spec["reason"]}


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
        "representation_hint": choose_representation(ctx),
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
- {"t":"sequence","id":"s1","items":[{"label":"tok1"},{"label":"tok2","sub":"pronoun"}],"emphasis":[0],"dim":[1]}
  emphasis marks the hot chip(s); dim de-emphasizes a bounded discarded range (at most 12 indexes).
- {"t":"partition","id":"a","items":8,"itemLabel":"Q","groupLabel":"KV","groups":{"param":"kv","start":2,"choices":[2,8,1]},"prompt":"Change the number of KV heads (the 8 query heads stay put).","readouts":[{"label":"Q per KV","expr":"8 / kv"}]}
  A partition IS its own control: items must divide evenly into every choice, start must be one of the choices, and the beat must not also declare an interaction. Use it for shared resources (items split into groups).
- {"t":"path","id":"g1","d":"M 100 80 L 140 80 ...","label":"...","rotate":"angle","fill":"none","stroke":2,"width":2,"style":"solid|dashed"}
  Paths in one beat share one coordinate scene (place them in the same coordinate space); style "dashed" is for a bond or link that is not a solid stroke.
- {"t":"note","target":"n1 or $caption","text":"...","style":"margin|badge"}
Any element may carry "when":"<expr>" to appear only when its condition holds; select/step options and steps may "reveal", "hide" or "highlight" element ids for conditional text.

EXPRESSIONS (wherever you see expr/at/rotate/when) use ONLY: numbers, parameters you declared, + - * / %, comparisons, && ||, the constant pi, and the functions min max abs floor ceil round sin cos sqrt (sin and cos take radians; sqrt needs a non-negative argument). Example: "max((140 - P) / 2 - (P - 20) / 2, 0)". A name is a parameter only after a drag or value interaction declares it with "param"; derived quantities are written out as expressions of declared parameters, never as new names. With no interaction, use numbers only.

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
- Choose the drawing by what the reader needs to compare, change or predict: a changing function -> a plot; ordered elimination -> a sequence; differing knowledge -> two viewpoints with conditional text; shared resources -> a partition; use nodes and links only for a genuine network. Boxes joined by wires obscure a split or an elimination order.
- For genuine networks put 2-4 short nodes and their links IN THE SAME beat. Use different tones for distinct roles. Show actual examples, not generic labels. For quantitative changes put the experiment directly on the plot it controls. Never invent a numeric law as a substitute for a qualitative explanation. For passages, make each step highlight the actual quoted words.
- Label illustrative values and assumptions: when basis is illustration, say so in the caption or a note (for example "Example: ..." or "Assume ..."). Keep the source setting recoverable: cite the source id and state its setting in the caption or a note.
- The preview beat needs no interaction and no later beat to make sense.
- Choose depth honestly: simple idea -> 2 beats; relationship -> 3; architecture -> 4-5; simulation -> 4-6. Stop when it clicks."""


# ---------------------------------------------------------------------------
# Experiment switch (docs/LENS_DIAGRAM_PLAN.md §2, experiment 3): send a
# complete relationship first. Default OFF = today's behavior byte-for-byte.
# ---------------------------------------------------------------------------


def relationship_first_enabled():
    """True when the "complete relationship first" experiment is on.

    Opt-in rollout switch, same convention as server._flag_enabled. When on,
    the model's FIRST streamed record must be the complete relationship
    (evidence + one visual relationship + every required interaction param
    with a legal initial value); the header, topics, extra prose and optional
    details move to later records. Affects the model streaming path only —
    the deterministic local lesson is unchanged.
    """
    return os.environ.get("HONEYCOMB_RELATIONSHIP_FIRST", "").strip().lower() in (
        "1", "true", "yes", "on",
    )


_PROMPT_RULES_TODAY = """1. First line, the lesson header:
{"subject": "<=80 chars naming the concept", "depth": "simple|relationship|architecture|simulation", "anchor": "<source id from blocks, or ''>", "expandable": ["topic", ...]}

2. Then 2..6 beats, one JSON object per line, IN ORDER. Beat 1 is the preview: it must be independently useful — a reader who stops there still learned one real thing. Each beat:
{"id": "b1", "caption": "<=280 chars, short conversational sentence, the language of the page", "basis": "source|background|illustration|interpretation", "sources": ["o1"], "elements": [...], "interaction": {...}}"""

_PROMPT_RULES_RELATIONSHIP_FIRST = """1. First line, the COMPLETE RELATIONSHIP — one short beat, before anything else:
{"id": "b1", "caption": "<=140 chars: name what they circled and the one relationship drawn", "basis": "source|background|illustration|interpretation", "sources": ["o1"], "elements": [...], "interaction": {...}}
The first record must carry the evidence (basis and sources) and ONE visual relationship that renders on its own: a genuine network of nodes joined by links, a plot with its curves, a compact partition, a matrix, a sequence, or two viewpoints with conditional text. A heading, a lone box or a guessed drawing earns no credit and will not be shown. It must be a complete example: every referenced object is in the beat, and every control opens on a legal initial value. Declare any drag or value interaction complete in this first record: param, min < max, step > 0, start within min..max, and readouts that evaluate at that start. Bind the first experiment to the same objects it controls (the same ids/params or the same curves/items). When basis is illustration, label illustrative values and assumptions in the caption or a note (e.g. "Example: ..." or "Assume ..."). Keep the source setting recoverable: cite the source id and state its setting in the caption or a note. If the interaction is too expensive to describe up front, emit the correct FIXED relationship first (concrete numbers, no parameters) and bind the control to those same elements in the very next beat.

2. Then the lesson header, then 1..5 more beats, one JSON object per line IN ORDER:
{"subject": "<=80 chars naming the concept", "depth": "simple|relationship|architecture|simulation", "anchor": "<source id from blocks, or ''>", "expandable": ["topic", ...]}
Topics, extra prose and optional details live in the header and the later beats — never before the first relationship is on the board. Each later beat:
{"id": "b2", "caption": "<=280 chars, short conversational sentence, the language of the page", "basis": "source|background|illustration|interpretation", "sources": ["o1"], "elements": [...], "interaction": {...}}"""

_RELATIONSHIP_FIRST_PROMPT_SWAPS = (
    (
        _PROMPT_RULES_TODAY,
        _PROMPT_RULES_RELATIONSHIP_FIRST,
    ),
    (
        "- The preview beat needs no interaction and no later beat to make sense.",
        "- The first beat IS the complete relationship: a reader who stops there "
        "has one real, connected thing in sight. Later beats may bind the control "
        "to those same elements, then add prose and optional detail.",
    ),
)


def lesson_system_prompt():
    """The system prompt for the next request (experiment-switch aware).

    OFF returns SYSTEM_PROMPT unchanged. ON rewrites only the record-ordering
    rules; test_lesson_planner pins both variants so SYSTEM_PROMPT edits that
    break the surgery fail loudly instead of silently reverting the lesson.
    """
    if not relationship_first_enabled():
        return SYSTEM_PROMPT
    prompt = SYSTEM_PROMPT
    for old, new in _RELATIONSHIP_FIRST_PROMPT_SWAPS:
        prompt = prompt.replace(old, new, 1)
    return prompt


# A first record earns credit only when it draws a connection: these element
# kinds render a relationship on their own. text/note are prose, a lone node
# is a lone box, and an equation is not a drawing of a relationship. Two
# labeled viewpoints with conditional text count as a relationship too.
_RELATIONSHIP_ELEMENT_KINDS = frozenset(("link", "plot", "matrix", "sequence", "path", "partition"))
_ILLUSTRATION_LABEL_RE = re.compile(
    r"\b(example|illustrative|for instance|e\.g\.|suppose|assume|assumption|"
    r"simplified|schematic|hypothetical|say)\b",
    re.I,
)


def _interaction_initial_value(inter):
    """The value a drag/value control opens on (mirrors initialParams in
    lesson_runtime.js): drag start or mid-range, first value option, or the
    input's min. Returns None when the declaration is not legal."""
    kind = inter.get("kind")
    if kind == "drag":
        lo, hi, step = inter.get("min"), inter.get("max"), inter.get("step")
        if not (_is_num(lo) and _is_num(hi) and _is_num(step)) or not (lo < hi and step > 0):
            return None
        start = inter.get("start")
        if start is None:
            start = (lo + hi) / 2.0
        if not (_is_num(start) and lo <= start <= hi):
            return None
        return float(start)
    if kind == "value":
        options = inter.get("options")
        if isinstance(options, list) and options:
            first = options[0].get("value") if isinstance(options[0], dict) else options[0]
            return float(first) if _is_num(first) else None
        spec = inter.get("input")
        if isinstance(spec, dict) and _is_num(spec.get("min")) and _is_num(spec.get("max")) and spec["min"] < spec["max"]:
            return float(spec["min"])
    return None


def _element_ids(elements):
    return {e.get("id") for e in elements if isinstance(e, dict) and isinstance(e.get("id"), str)}


def _mentions_param(expr, param):
    if not isinstance(expr, str) or not param:
        return False
    return bool(re.search(r"\b%s\b" % re.escape(param), expr))


def _element_mentions_param(elem, param):
    texts = [elem.get("when"), elem.get("rotate")]
    if elem.get("t") == "plot":
        texts += [c.get("expr") for c in elem.get("curves") or [] if isinstance(c, dict)]
        texts += [g.get("at") for g in (elem.get("vlines") or []) + (elem.get("hlines") or []) if isinstance(g, dict)]
        texts += [p.get("x") for p in elem.get("points") or [] if isinstance(p, dict)]
        texts += [p.get("y") for p in elem.get("points") or [] if isinstance(p, dict)]
    if elem.get("t") == "partition":
        texts.append((elem.get("groups") or {}).get("param"))
    return any(_mentions_param(t, param) for t in texts)


def _is_viewpoint_beat(beat):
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


def _relationship_complete(beat):
    """A complete relationship: every referenced object is in the beat and
    the relationship has the parts it needs to render on its own."""
    elements = [e for e in (beat.get("elements") or []) if isinstance(e, dict)]
    nodes = {e.get("id") for e in elements if e.get("t") == "node"}
    for e in elements:
        t = e.get("t")
        if t == "link":
            if e.get("from") in nodes and e.get("to") in nodes:
                return True
        elif t == "plot":
            ya, xa = e.get("y"), e.get("x")
            ok_axes = (
                isinstance(ya, dict) and _is_num(ya.get("min")) and _is_num(ya.get("max"))
                and ya["min"] < ya["max"]
            )
            if isinstance(xa, dict):
                ok_axes = ok_axes and _is_num(xa.get("min")) and _is_num(xa.get("max")) and xa["min"] < xa["max"]
            if ok_axes and (e.get("curves") or e.get("points") or e.get("hlines") or e.get("vlines")):
                return True
        elif t == "partition":
            groups = e.get("groups")
            items = e.get("items")
            choices = groups.get("choices") if isinstance(groups, dict) else None
            if (isinstance(groups, dict) and _is_num(items) and int(items) == items
                    and isinstance(groups.get("param"), str) and groups["param"]
                    and isinstance(choices, list) and choices
                    and all(_is_num(k) and int(k) == k and 1 <= k <= items and items % k == 0
                            for k in choices)
                    and _is_num(groups.get("start")) and groups["start"] in choices):
                return True
        elif t == "matrix":
            if e.get("rows") and e.get("cols"):
                return True
        elif t == "sequence":
            if isinstance(e.get("items"), list) and len(e["items"]) >= 2:
                return True
        elif t == "path":
            if isinstance(e.get("d"), str) and e["d"].strip():
                return True
    return _is_viewpoint_beat(beat)


def _interaction_bound_to_elements(inter, elements):
    """The control touches the same objects: its effects name element ids in
    the beat, or its param drives a mark in the beat."""
    if not isinstance(inter, dict):
        return False
    ids = _element_ids(elements)
    for item in (inter.get("options") or inter.get("steps") or []):
        if not isinstance(item, dict):
            continue
        for key in ("reveal", "highlight", "hide"):
            if ids & set(item.get(key) or []):
                return True
    if inter.get("kind") in ("drag", "value"):
        param = inter.get("param")
        if isinstance(param, str) and param:
            if any(_element_mentions_param(e, param) for e in elements):
                return True
    return False


def _beat_labels_illustration(beat):
    """Illustrative values/assumptions must be labeled in the caption or a
    note. Beats with a source/background/interpretation basis pass."""
    if beat.get("basis") != "illustration":
        return True
    texts = [beat.get("caption") or ""]
    for e in beat.get("elements") or []:
        if isinstance(e, dict) and e.get("t") in ("text", "note") and isinstance(e.get("text"), str):
            texts.append(e["text"])
    return bool(_ILLUSTRATION_LABEL_RE.search(" ".join(texts)))


def _beat_has_evidence(beat):
    """Source setting stays recoverable: the beat cites a source or carries
    evidence text of its own."""
    if beat.get("sources"):
        return True
    for e in beat.get("elements") or []:
        if isinstance(e, dict) and e.get("t") in ("text", "note"):
            if isinstance(e.get("text"), str) and e["text"].strip():
                return True
    return False


def _beat_control_legal(beat):
    """Any drag/value control opens on a legal value whose readouts evaluate
    there; a partition opens on one of its legal choices."""
    for e in beat.get("elements") or []:
        if not isinstance(e, dict):
            continue
        if e.get("t") == "partition":
            groups = e.get("groups")
            if not isinstance(groups, dict):
                return False
            start = groups.get("start")
            if not _is_num(start) or start not in (groups.get("choices") or []):
                return False
            param = groups.get("param")
            if not isinstance(param, str) or not param:
                return False
            for readout in e.get("readouts") or []:
                if not isinstance(readout, dict):
                    continue
                res = lesson_contract.compile_expr(readout.get("expr"), {param})
                if not res["ok"]:
                    return False
                if lesson_contract.eval_expr_safe(res["ast"], {param: float(start)}) is None:
                    return False
    inter = beat.get("interaction")
    if not isinstance(inter, dict) or inter.get("kind") not in ("drag", "value"):
        return True
    param = inter.get("param")
    if not isinstance(param, str) or not param:
        return False
    initial = _interaction_initial_value(inter)
    if initial is None:
        return False
    for readout in inter.get("readouts") or []:
        if not isinstance(readout, dict):
            continue
        res = lesson_contract.compile_expr(readout.get("expr"), {param})
        if not res["ok"]:
            return False
        if lesson_contract.eval_expr_safe(res["ast"], {param: initial}) is None:
            return False
    return True


def beat_is_complete_relationship(beat):
    """True when a beat is a complete relationship that opens a lesson.

    Requires: a complete relationship (a genuine network with its endpoints, a
    plot with axes and curves, a partition with a legal start, a sequence, a
    matrix, a path, or two viewpoints with conditional text); evidence (a
    source id or evidence text); labeled illustrative values when the basis is
    illustration; a legal initial value for any drag/value/partition control;
    and an experiment bound to the same objects it controls (same element ids
    or a param the marks use). A heading, a lone box or a guessed drawing
    earns no credit. Used only when relationship_first_enabled() is on.
    """
    if not isinstance(beat, dict):
        return False
    elements = [e for e in (beat.get("elements") or []) if isinstance(e, dict)]
    if not _relationship_complete(beat):
        return False
    if not _beat_has_evidence(beat):
        return False
    if not _beat_labels_illustration(beat):
        return False
    if not _beat_control_legal(beat):
        return False
    inter = beat.get("interaction")
    if isinstance(inter, dict):
        if inter.get("kind") not in ("drag", "value", "select", "step"):
            return False
        if not _interaction_bound_to_elements(inter, elements):
            return False
    return True


def _relationship_signature(beat):
    """Object descriptors a relationship beat draws, for binding checks."""
    sig = []
    for e in beat.get("elements") or []:
        if not isinstance(e, dict):
            continue
        t = e.get("t")
        if t == "plot":
            for c in e.get("curves") or []:
                if isinstance(c, dict):
                    sig.append(("curve", str(c.get("expr")), str(c.get("label") or "")))
            for p in e.get("points") or []:
                if isinstance(p, dict):
                    sig.append(("point", str(p.get("label") or "")))
        elif t == "link":
            sig.append(("link", str(e.get("from")), str(e.get("to")), str(e.get("label") or "")))
        elif t == "node":
            sig.append(("node", str(e.get("label") or "")))
        elif t == "sequence":
            for it in e.get("items") or []:
                if isinstance(it, dict):
                    sig.append(("seq", str(it.get("label") or "")))
        elif t == "partition":
            sig.append(("partition", e.get("items"), e.get("itemLabel"), e.get("groupLabel")))
        elif t == "matrix":
            sig.append(("matrix", tuple(e.get("rows") or []), tuple(e.get("cols") or [])))
        elif t == "path":
            sig.append(("path", str(e.get("d") or "")))
        elif t == "text" and isinstance(e.get("text"), str):
            sig.append(("text", e["text"]))
    return sig


def experiment_bound_to_opening(opening, beat):
    """A later beat's experiment controls the same objects the opening drew:
    it repeats at least one non-text relationship object and its control
    touches marks in that beat."""
    if not isinstance(opening, dict) or not isinstance(beat, dict):
        return False
    inter = beat.get("interaction")
    if not isinstance(inter, dict):
        return False
    elements = [e for e in (beat.get("elements") or []) if isinstance(e, dict)]
    if not _interaction_bound_to_elements(inter, elements):
        return False
    shared = set(_relationship_signature(opening)) & set(_relationship_signature(beat))
    return any(item[0] != "text" for item in shared)


def _beat_text(beat):
    parts = [beat.get("caption") or ""]
    for e in beat.get("elements") or []:
        if isinstance(e, dict) and isinstance(e.get("text"), str):
            parts.append(e["text"])
    return " ".join(parts)


def relationship_first_checks(lesson, source_text=""):
    """Verify the relationship-first contract on a lesson.

    Returns booleans:
      opening_complete_example — the opening beat draws a complete relationship
      initial_values_legal     — controls open on legal values; readouts evaluate
      experiment_bound         — the first experiment controls the opening objects
      illustrative_labeled     — illustrative values/assumptions are labeled
      source_evidence_present  — the opening cites a source or carries evidence text
      source_setting_recoverable — the source setting stays visible/recoverable
    """
    beats = [b for b in (lesson or {}).get("beats") or [] if isinstance(b, dict)]
    opening = beats[0] if beats else {}
    inter_beat = next((b for b in beats if isinstance(b.get("interaction"), dict)), None)
    checks = {
        "opening_complete_example": bool(opening) and _relationship_complete(opening),
        "initial_values_legal": bool(opening) and _beat_control_legal(opening),
        "experiment_bound": False,
        "illustrative_labeled": bool(opening) and _beat_labels_illustration(opening),
        "source_evidence_present": bool(opening) and _beat_has_evidence(opening),
        "source_setting_recoverable": False,
    }
    if inter_beat is not None:
        if inter_beat is opening:
            checks["experiment_bound"] = _interaction_bound_to_elements(
                opening.get("interaction"), opening.get("elements") or []
            )
            if not checks["initial_values_legal"]:
                checks["initial_values_legal"] = _beat_control_legal(inter_beat)
        else:
            checks["experiment_bound"] = experiment_bound_to_opening(opening, inter_beat)
            if checks["initial_values_legal"]:
                checks["initial_values_legal"] = _beat_control_legal(inter_beat)
            if checks["illustrative_labeled"]:
                checks["illustrative_labeled"] = _beat_labels_illustration(inter_beat)
    else:
        checks["experiment_bound"] = True  # fixed relationship, nothing to bind
    # Source setting: the beat cites a source (or quotes evidence) and, when
    # the source states a setting (partition start, value option), that number
    # is visible in the beat's text.
    if checks["source_evidence_present"]:
        setting = None
        part = next((e for e in opening.get("elements") or []
                     if isinstance(e, dict) and e.get("t") == "partition"), None)
        if part is not None:
            setting = (part.get("groups") or {}).get("start")
        elif isinstance(opening.get("interaction"), dict) and opening["interaction"].get("kind") == "value":
            setting = _interaction_initial_value(opening["interaction"])
        if setting is None:
            checks["source_setting_recoverable"] = True
        else:
            blob = _beat_text(opening)
            val = _fmt_num(setting)
            pat = r"(?<![\d.])%s(?![\d.])" % re.escape(val)
            checks["source_setting_recoverable"] = bool(
                re.search(pat, blob) or (source_text and re.search(pat, source_text))
            )
    return checks


def _strip_leading_non_relationships(beats):
    """Drop leading beats that are not a complete relationship.

    Once one qualifying beat is kept, every later beat is kept in order:
    prose-only beats are legitimate after the first relationship is drawn.
    """
    kept = []
    for beat in beats:
        if kept or beat_is_complete_relationship(beat):
            kept.append(beat)
    return kept


def _relationship_first_beats(beats):
    """Relationship-first filter: open on the first complete relationship and
    drop later experiment beats that are not bound to that opening (or that
    leave illustrative values unlabeled). Returns (kept, dropped_count)."""
    kept = _strip_leading_non_relationships(beats)
    if not kept:
        return [], len(beats)
    opening = kept[0]
    out = [opening]
    for beat in kept[1:]:
        inter = beat.get("interaction") if isinstance(beat, dict) else None
        if isinstance(inter, dict):
            if not experiment_bound_to_opening(opening, beat):
                continue
            if not _beat_labels_illustration(beat):
                continue
        out.append(beat)
    return out, len(beats) - len(out)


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
        {"role": "system", "content": lesson_system_prompt()},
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
    the authorized source and reacts to *shapes* of content (a changing
    function, an ordered elimination, differing knowledge, shared resources,
    an equation, two adjacent blocks), never subject templates. Never
    fabricates facts."""
    blocks = effective_blocks(ctx)
    question = ctx.get("question") or ""
    text = selection_text(ctx)
    ids = [b["id"] for b in blocks][:4]
    beats = []
    focus = _clip(text or question, 160) or "your selection"
    spec = _representation_spec(ctx)
    kind = spec.get("kind")
    equation = spec.get("equation") if kind == "equation" else find_equation(ctx)
    parsed = parse_linear_equation(equation) if equation else None
    solvable = False
    if parsed:
        a, b, c, var = parsed
        rhs = c - b
        solvable = abs(rhs / a - round(rhs / a)) < 1e-9

    # Opening view: the first complete relationship — and its experiment when
    # one is cheap and honest. A reader who never presses Next still gets the
    # drawing and its Try-it control on it.
    if kind == "partition":
        beats.append({
            "id": "b1",
            "caption": spec["caption"],
            "basis": "source",
            "sources": ids[:1],
            "elements": [{
                "t": "partition", "id": "a",
                "items": spec["items"],
                "itemLabel": spec["itemLabel"],
                "groupLabel": spec["groupLabel"],
                "groups": spec["groups"],
                "prompt": spec["prompt"],
                "readouts": spec["readouts"],
            }],
        })
    elif kind == "sequence":
        elements = [{"t": "sequence", "id": "s1", "items": spec["items"], "emphasis": [0]}]
        steps = []
        for i, clause in enumerate(spec["clauses"][: lesson_contract.LIMITS["max_steps"]]):
            tid = "st%d" % (i + 1)
            elements.append({"t": "text", "id": tid, "text": _clip(clause, 200), "style": "ink"})
            steps.append({
                "label": _clip(clause, 64),
                "reveal": [tid],
                "highlight": ["s1"],
            })
        beats.append({
            "id": "b1",
            "caption": spec["caption"],
            "basis": "source",
            "sources": ids[:1],
            "elements": elements,
            "interaction": {
                "kind": "step", "id": "x1",
                "prompt": "Step through the elimination.",
                "steps": steps,
            },
        })
    elif kind == "viewpoints":
        beats.append({
            "id": "b1",
            "caption": spec["caption"],
            "basis": spec["basis"],
            "sources": ids[:1],
            "elements": [
                {"t": "node", "id": "n1", "label": spec["labels"][0], "shape": "box", "tone": 1},
                {"t": "node", "id": "n2", "label": spec["labels"][1], "shape": "box", "tone": 3},
                {"t": "text", "id": "v1", "text": spec["public"], "style": "ink", "mark": "underline"},
                {"t": "text", "id": "v2", "text": spec["hidden"], "style": "accent"},
            ],
            "interaction": {
                "kind": "select", "id": "x1",
                "prompt": "What does the audience know that the others do not?",
                "options": [
                    {"value": "public", "label": "Public only", "highlight": ["n1"]},
                    {"value": "hidden", "label": "Reveal hidden", "reveal": ["v2"], "highlight": ["n2"]},
                ],
            },
        })
    elif kind == "plot":
        beats.append({
            "id": "b1",
            "caption": spec["caption"],
            "basis": spec["basis"],
            "sources": ids[:1],
            "elements": [spec["plot"]],
            "interaction": spec["interaction"],
        })
    elif equation:
        opening = {
            "id": "b1",
            "caption": "This is an equation: both sides must stay equal, whatever we do.",
            "basis": "source",
            "sources": ids[:1],
            "elements": [{"t": "equation", "id": "e1", "expression": equation}],
        }
        if solvable:
            x = int(round(rhs / a))
            opening["interaction"] = {
                "kind": "step",
                "id": "x1",
                "prompt": "Step through the moves.",
                "steps": [
                    {"label": "Start", "highlight": ["e1"]},
                    {"label": "Remove %s from both sides" % _fmt_num(b) if b else "Remove nothing", "reveal": ["e2"], "highlight": ["e2"]},
                    {"label": "Split both sides into %s groups" % _fmt_num(a), "reveal": ["e3"], "highlight": ["e3"]},
                ],
            }
        beats.append(opening)
    elif len(blocks) >= 2:
        ordered = sorted(blocks, key=lambda b: len(b.get("text", "")), reverse=True)[:2]
        beats.append({
            "id": "b1",
            "caption": "Two parts of your selection, side by side, exactly as the page presents them.",
            "basis": "source",
            "sources": [ordered[0]["id"], ordered[1]["id"]],
            "elements": [
                {"t": "node", "id": "n1", "label": _clip(ordered[0]["text"], 48), "shape": "box"},
                {"t": "node", "id": "n2", "label": _clip(ordered[1]["text"], 48), "shape": "box"},
                {"t": "link", "from": "n1", "to": "n2", "style": "solid"},
            ],
        })

    # Recognize: underline what the reader circled, in their own words.
    beats.append({
        "id": "b2",
        "caption": "Here's what you circled. Let's start from what's already on the page.",
        "basis": "source",
        "sources": ids[:2],
        "elements": [{"t": "text", "id": "w1", "text": focus, "style": "ink", "mark": "underline"}],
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
    # subject): the Try-it control sits on the opening equation; the revealed
    # steps land here, checked by substitution.
    if equation and parsed and solvable:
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
    relationship_first = relationship_first_enabled()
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
        if relationship_first:
            # A heading, lone box or guessed drawing earns no credit: hold the
            # snapshot until a complete relationship can open the lesson.
            # Later experiment beats must bind to that opening relationship.
            kept, _dropped = _relationship_first_beats(norm.get("beats") or [])
            if not kept:
                return
            if len(kept) != len(norm.get("beats") or []):
                trial = dict(norm, beats=kept)
                rechk = lesson_contract.validate_lesson_prefix(trial, source_ids=sid, verified_crop=vcrop)
                if not rechk["ok"]:
                    return  # stripping would dangle refs; wait for a cleaner prefix
                norm = rechk["lesson"]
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
            kept = _relationship_first_beats(beats)[0] if relationship_first else beats
            if kept:
                lesson = _snapshot(header, kept, claims)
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

    if relationship_first:
        # The lesson opens on the first complete relationship the model
        # produced; leading headings, lone boxes and guessed drawings earn
        # no credit and are dropped, as are later experiments not bound to
        # that opening relationship.
        kept, dropped = _relationship_first_beats(beats)
        if dropped and usage is not None:
            usage["dropped_beats"] = usage.get("dropped_beats", 0) + dropped
        beats = kept
        if not beats:
            return recovery_lesson("error", effective_blocks(ctx), vcrop)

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
