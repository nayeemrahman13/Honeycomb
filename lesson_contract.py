"""Versioned contract for Honeycomb Lens generative diagrams (v2 lessons).

The v2 path replaces the v1 "teaching plan + compiled SVG variants" model
with **teaching beats**: a model streams a sequence of independently useful
JSON records (one beat each — a visible idea, a short caption and an optional
local interaction) and WebKit composes the drawing progressively as beats
arrive. Python never compiles SVG for v2; it only validates records and
emits cumulative snapshots over SSE.

The JavaScript twin lives in lesson_contract.js and MUST implement identical
rules, error codes and messages. Python standard library only.

Layers (per docs/LENS_GENERATIVE_DIAGRAMS.md)
---------------------------------------------
* **Visual structure** — composable elements: text spans, nodes, links,
  equations, plots (axes + curves + vlines + points), matrices, sequences.
* **Custom geometry** — bounded ``path`` elements in local coordinates with
  optional bounded transforms (``rotate``).
* **Behavior** — validated local interactions (``select``, ``step``,
  ``drag``, ``value``) bound to typed params, with checked arithmetic via a
  tiny expression DSL (no eval, no scripts, no markup, no network). Functions:
  min max abs floor ceil round sin cos sqrt (radians); constant: pi.

Public API
----------
VERSION, LIMITS, BASES, PHASES, DEPTHS, REQUEST_KINDS, ELEMENT_KINDS,
INTERACTION_KINDS, ERROR_CODES, EXPR_FUNCS, EXPR_CONSTS
validate_source_blocks(blocks) -> dict      (same rules as canvas_contract v1)
crop_to_screen(crop, local) -> dict
compile_expr(expr, allowed_params) -> dict  (-> {ok, ast} | {ok, errors})
eval_expr(ast, params) -> float             (raises ExprError)
eval_expr_safe(ast, params) -> float|None
validate_lesson(lesson, source_ids, verified_crop) -> dict
validate_lesson_prefix(lesson, source_ids, verified_crop) -> dict
validate_lesson_update(update, source_ids, verified_crop) -> dict
validate_lesson_asset(asset) -> dict
"""

import math
import re

VERSION = 2

LIMITS = {
    "max_beats": 12,
    "max_elements": 24,
    "max_caption": 280,
    "max_caption_states": 6,
    "max_text": 200,
    "max_label": 64,
    "max_sublabel": 32,
    "max_note": 160,
    "max_equation": 120,
    "max_subject": 80,
    "max_topic": 48,
    "max_prompt": 160,
    "max_claim_text": 200,
    "max_sources": 8,
    "max_claims": 24,
    "max_expandable": 6,
    "max_id": 32,
    "max_source_id": 64,
    "max_request_id": 128,
    "max_lesson_id": 128,
    "max_source_blocks": 512,
    "max_options": 6,
    "max_steps": 8,
    "max_readouts": 4,
    "max_curves": 4,
    "max_vlines": 4,
    "max_points": 6,
    "max_rows": 8,
    "max_cols": 8,
    "max_marks": 48,
    "max_seq_items": 12,
    "max_emphasis": 12,
    "max_highlight_spans": 4,
    "max_path_chars": 640,
    "max_path_cmds": 64,
    "path_w": 480.0,
    "path_h": 360.0,
    "max_expr": 120,
    "max_expr_tokens": 24,
    "max_expr_depth": 12,
    "max_partition_items": 24,
    "max_partition_choices": 6,
    "max_expanded_marks": 64,
    "max_prompt_ill": 420,
    "min_prompt_ill": 6,
    "max_alt": 160,
    "max_src_chars": 2000000,
    "max_asset_dim": 2048,
    "max_regions": 8,
    "max_flows": 6,
    "max_region_label": 48,
    "max_region_detail": 160,
    "max_fills": 3,
    "max_predict": 180,
    "max_aha": 180,
    "max_terms": 6,
    "max_term_word": 40,
    "max_stage_objects": 20,
    "max_stage_dim": 500,
    "max_stage_label": 40,
    "max_species": 3,
    "max_compartments": 2,
    "max_compartment_label": 40,
    "max_membrane_label": 48,
    "max_flux_label": 48,
    "max_panels": 4,
    "min_panels": 2,
    "max_panel_title": 48,
    "max_panel_speech": 160,
    "max_panel_quote": 140,
    "max_panel_date": 24,
    "max_artwork_shapes": 36,
    "max_art_path_chars": 900,
    "max_art_path_cmds": 96,
    "max_art_points": 32,
    "max_art_text": 40,
}

BASES = ["source", "background", "illustration", "interpretation"]
PHASES = ["preview", "partial", "complete"]
DEPTHS = ["simple", "relationship", "architecture", "simulation"]
REQUEST_KINDS = ["circle", "ask", "followup", "automatic"]
ELEMENT_KINDS = [
    "text",
    "node",
    "link",
    "equation",
    "plot",
    "matrix",
    "table",
    "sequence",
    "path",
    "note",
    "partition",
    "illustration",
    "particles",
    "stage",
    "storyboard",
    "artwork",
]
INTERACTION_KINDS = ["select", "step", "drag", "value"]
LINK_STYLES = ["solid", "dashed", "arrow", "arc"]
TEXT_STYLES = ["ink", "accent", "proposed"]
MARKS = ["underline", "circle"]
NOTE_STYLES = ["margin", "badge"]
CURVE_STYLES = ["solid", "dashed"]
MATRIX_MARK_KINDS = ["on", "off", "arc"]
NODE_SHAPES = ["box", "circle", "pill"]
NODE_ICONS = [
    "arrow", "atom", "battery", "bolt", "book", "brain", "bridge", "bulb",
    "cell", "chart", "chip", "clock", "cloud", "code", "coin", "compass",
    "crowd", "database", "dna", "droplet", "eye", "factory", "flag", "flame",
    "flask", "gear", "globe", "heart", "house", "key", "leaf", "lens",
    "lever", "lock", "magnet", "membrane", "molecule", "mountain", "music", "network",
    "person", "planet", "prism", "pulley", "scale", "scroll", "server", "shield",
    "ship", "speech", "stage", "star", "sun", "thermometer", "thought", "tree",
    "volcano", "water", "wave", "wind",
]
NODE_STYLES = ["editorial", "card", "glyph", "badge"]
ILLUSTRATION_STYLES = ["editorial_ink", "watercolor", "cutaway", "chalkboard", "storybook"]
ILLUSTRATION_ASPECTS = ["4:3", "16:9", "1:1"]
MEMBRANE_STYLES = ["selective", "solid", "open"]
STAGE_KINDS = [
    "circle", "rect", "bar", "triangle", "weight", "arrow", "spring", "ray",
    "lens", "prism", "wave", "bucket", "atom", "bond", "label",
]
STAGE_ANCHORS = ["center", "left", "right", "top", "bottom"]
STORYBOARD_LAYOUTS = ["split", "strip", "timeline"]
STORYBOARD_STATUSES = ["known", "hidden", "revealed", "active", "dim"]
DEPTH_TIERS = ["intuition", "mechanism", "formal"]
ARTWORK_SHAPE_KINDS = ["path", "polygon", "polyline", "rect", "circle", "ellipse", "line", "text"]
ARTWORK_BGS = ["none", "paper", "slate", "sky", "ocean", "earth"]
ARTWORK_DASHES = ["solid", "dashed", "dotted"]
ARTWORK_ANCHORS = ["start", "middle", "end"]

ERROR_CODES = [
    "BAD_RANGE",
    "BAD_STEP",
    "CAPTION_REQUIRED",
    "CAPTION_TOO_LONG",
    "CLAIM_TEXT_TOO_LONG",
    "DUPLICATE_ID",
    "EMPTY_BOX",
    "EMPTY_LESSON",
    "EMPTY_OPTIONS",
    "EMPTY_STEPS",
    "EQUATION_TOO_LONG",
    "EXTRA_FIELD",
    "FORWARD_REF",
    "INVALID_EFFECT",
    "INVALID_EXPR",
    "INVALID_ID",
    "INVALID_MARK",
    "INVALID_PATH",
    "INVALID_REV",
    "INVALID_ROOT",
    "INVALID_TYPE",
    "INVALID_VALUE",
    "INVALID_VERSION",
    "LABEL_TOO_LONG",
    "MISSING_FIELD",
    "NOTE_TOO_LONG",
    "PATH_TOO_LARGE",
    "PROMPT_TOO_LONG",
    "SUBJECT_TOO_LONG",
    "TEXT_TOO_LONG",
    "TOO_MANY_BEATS",
    "TOO_MANY_CLAIMS",
    "TOO_MANY_COLS",
    "TOO_MANY_CURVES",
    "TOO_MANY_ELEMENTS",
    "TOO_MANY_EXPANDABLE",
    "TOO_MANY_HIGHLIGHTS",
    "TOO_MANY_MARKS",
    "TOO_MANY_OPTIONS",
    "TOO_MANY_POINTS",
    "TOO_MANY_READOUTS",
    "TOO_MANY_ROWS",
    "TOO_MANY_SEQ_ITEMS",
    "TOO_MANY_SOURCES",
    "TOO_MANY_STEPS",
    "TOO_MANY_VLINES",
    "TOPIC_TOO_LONG",
    "UNKNOWN_BASIS",
    "UNKNOWN_DEPTH",
    "UNKNOWN_ELEMENT",
    "UNKNOWN_INTERACTION",
    "UNKNOWN_PARAM",
    "UNKNOWN_PHASE",
    "UNKNOWN_REF",
    "UNRESOLVED_SOURCE",
]

_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")
_NUM_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_DATA_URL_RE = re.compile(r"\Adata:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+\Z")
_ANCHOR_REF_RE = re.compile(r"\A([A-Za-z][A-Za-z0-9_-]{0,31})\.(center|left|right|top|bottom)\Z")
_HEX_COLOR_RE = re.compile(r"\A#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})\Z")
_ART_PATH_CMD_RE = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]")
_ART_PATH_NUM_RE = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?")
_ART_PATH_ARITY = {
    "M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0,
}


class ExprError(Exception):
    """Raised when an expression cannot be evaluated for the given params."""


# ---------------------------------------------------------------------------
# Expression DSL: tokenize, parse, validate, evaluate. No eval() ever.
# ---------------------------------------------------------------------------

_EXPR_TOKEN_RE = re.compile(
    r"\s*(\d+\.\d+|\d+|[A-Za-z_][A-Za-z0-9_]*|&&|\|\||<=|>=|==|!=|[-+*/%(),<>])"
)
_FUNCS = {
    "min": (2, 2),
    "max": (2, 2),
    "abs": (1, 1),
    "floor": (1, 1),
    "ceil": (1, 1),
    "round": (1, 1),
    "sin": (1, 1),
    "cos": (1, 1),
    "sqrt": (1, 1),
}
# Builtin numeric constants (radians world: pi). A declared parameter of the
# same name takes precedence, so a lesson may still bind its own "pi".
_CONSTS = {"pi": math.pi}
# Advertised expression vocabulary (capability surface, JS parity).
EXPR_FUNCS = sorted(_FUNCS.keys())
EXPR_CONSTS = sorted(_CONSTS.keys())


def _tokenize_expr(text):
    tokens = []
    pos = 0
    n = len(text)
    while pos < n:
        if text[pos].isspace():
            pos += 1
            continue
        m = _EXPR_TOKEN_RE.match(text, pos)
        if not m:
            return None, pos
        tokens.append(m.group(1))
        pos = m.end()
    return tokens, None


def _parse_expr(tokens):
    """Recursive-descent parse. Returns (ast, error_message)."""

    state = {"i": 0, "depth": 0}

    def peek():
        return tokens[state["i"]] if state["i"] < len(tokens) else None

    def take():
        tok = peek()
        state["i"] += 1
        return tok

    def expect(tok):
        got = take()
        if got != tok:
            return False
        return True

    def primary():
        state["depth"] += 1
        try:
            if state["depth"] > LIMITS["max_expr_depth"]:
                return None, "expression nests too deeply"
            tok = peek()
            if tok is None:
                return None, "expression ends unexpectedly"
            if tok == "(":
                take()
                node, err = parse_or()
                if err:
                    return None, err
                if not expect(")"):
                    return None, "missing )"
                return node, None
            if tok == "-":
                take()
                node, err = primary()
                if err:
                    return None, err
                return ("neg", node), None
            if tok == "+":
                take()
                return primary()
            if _NUM_RE.fullmatch(tok):
                take()
                return ("num", float(tok)), None
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", tok):
                take()
                if peek() == "(":
                    if tok not in _FUNCS:
                        return None, "unknown function: %s" % tok
                    lo, hi = _FUNCS[tok]
                    take()
                    args = []
                    if peek() == ")":
                        take()
                    else:
                        while True:
                            arg, err = parse_or()
                            if err:
                                return None, err
                            args.append(arg)
                            sep = take()
                            if sep == ")":
                                break
                            if sep != ",":
                                return None, "expected , or ) in call"
                    if len(args) < lo or len(args) > hi:
                        return None, "%s takes %d..%d arguments" % (tok, lo, hi)
                    return ("call", tok, args), None
                return ("var", tok), None
            return None, "unexpected token: %s" % tok
        finally:
            state["depth"] -= 1

    def binlevel(ops, sub):
        node, err = sub()
        if err:
            return None, err
        while peek() in ops:
            op = take()
            right, err = sub()
            if err:
                return None, err
            node = ("bin", op, node, right)
        return node, None

    def parse_mul():
        return binlevel(("*", "/", "%"), primary)

    def parse_add():
        return binlevel(("+", "-"), parse_mul)

    def parse_cmp():
        node, err = parse_add()
        if err:
            return None, err
        if peek() in ("<", ">", "<=", ">=", "==", "!="):
            op = take()
            right, err = parse_add()
            if err:
                return None, err
            node = ("bin", op, node, right)
        return node, None

    def parse_and():
        return binlevel(("&&",), parse_cmp)

    def parse_or():
        return binlevel(("||",), parse_and)

    ast, err = parse_or()
    if err:
        return None, err
    if state["i"] != len(tokens):
        return None, "unexpected token: %s" % tokens[state["i"]]
    return ast, None


def _collect_vars(node, out):
    if not isinstance(node, tuple):
        return
    if node[0] == "var":
        out.add(node[1])
        return
    for part in node[1:]:
        if isinstance(part, tuple):
            _collect_vars(part, out)
        elif isinstance(part, list):
            for sub in part:
                _collect_vars(sub, out)


def compile_expr(expr, allowed_params=None):
    """Validate an expression string. Returns {ok, ast, errors}."""
    errors = []
    if not isinstance(expr, str) or not expr.strip():
        return {"ok": False, "ast": None, "errors": [{"code": "INVALID_EXPR", "message": "expression must be a non-empty string"}]}
    text = expr.strip()
    if len(text) > LIMITS["max_expr"]:
        return {"ok": False, "ast": None, "errors": [{"code": "INVALID_EXPR", "message": "expression exceeds %d characters" % LIMITS["max_expr"]}]}
    tokens, bad_pos = _tokenize_expr(text)
    if tokens is None:
        return {"ok": False, "ast": None, "errors": [{"code": "INVALID_EXPR", "message": "invalid character at position %d" % (bad_pos + 1)}]}
    if not tokens:
        return {"ok": False, "ast": None, "errors": [{"code": "INVALID_EXPR", "message": "empty expression"}]}
    if len(tokens) > LIMITS["max_expr_tokens"]:
        return {"ok": False, "ast": None, "errors": [{"code": "INVALID_EXPR", "message": "expression exceeds %d tokens" % LIMITS["max_expr_tokens"]}]}
    ast, err = _parse_expr(tokens)
    if ast is None:
        return {"ok": False, "ast": None, "errors": [{"code": "INVALID_EXPR", "message": err or "invalid expression"}]}
    if allowed_params is not None:
        used = set()
        _collect_vars(ast, used)
        for name in sorted(used):
            if name not in allowed_params and name not in _FUNCS and name not in _CONSTS:
                errors.append({"code": "UNKNOWN_PARAM", "message": "unknown parameter: %s" % name})
    if errors:
        return {"ok": False, "ast": None, "errors": errors}
    return {"ok": True, "ast": ast, "errors": []}


def eval_expr(ast, params):
    """Evaluate a compiled AST against a params dict. Raises ExprError."""
    if not isinstance(ast, tuple):
        raise ExprError("invalid ast")
    kind = ast[0]
    if kind == "num":
        return float(ast[1])
    if kind == "var":
        name = ast[1]
        if name in _FUNCS:
            raise ExprError("function used as value: %s" % name)
        if params is not None and name in params:
            value = params[name]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ExprError("parameter is not a finite number: %s" % name)
            return float(value)
        if name in _CONSTS:
            return _CONSTS[name]
        raise ExprError("missing parameter: %s" % name)
    if kind == "neg":
        return -eval_expr(ast[1], params)
    if kind == "call":
        name = ast[1]
        args = [eval_expr(a, params) for a in ast[2]]
        if name == "min":
            return float(min(args))
        if name == "max":
            return float(max(args))
        if name == "abs":
            return abs(args[0])
        if name == "floor":
            return float(math.floor(args[0]))
        if name == "ceil":
            return float(math.ceil(args[0]))
        if name == "round":
            return float(math.floor(args[0] + 0.5))
        if name == "sin" or name == "cos":
            # Radians. A non-finite argument (overflow upstream, inf) raises,
            # so eval_expr_safe hides the mark instead of leaking NaN into
            # geometry. sin/cos of any finite argument is itself finite.
            a = args[0]
            if not math.isfinite(a):
                raise ExprError("%s argument is not finite" % name)
            try:
                return math.sin(a) if name == "sin" else math.cos(a)
            except (ValueError, OverflowError):
                raise ExprError("%s argument out of range" % name)
        if name == "sqrt":
            a = args[0]
            if not math.isfinite(a) or a < 0.0:
                raise ExprError("sqrt requires a non-negative finite argument")
            return math.sqrt(a)
        raise ExprError("unknown function: %s" % name)
    if kind == "bin":
        op = ast[1]
        left = eval_expr(ast[2], params)
        right = eval_expr(ast[3], params)
        if op == "+":
            return left + right
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        if op == "/":
            if right == 0.0:
                raise ExprError("division by zero")
            return left / right
        if op == "%":
            if right == 0.0:
                raise ExprError("modulo by zero")
            return math.fmod(left, right)
        if op == "<":
            return 1.0 if left < right else 0.0
        if op == ">":
            return 1.0 if left > right else 0.0
        if op == "<=":
            return 1.0 if left <= right else 0.0
        if op == ">=":
            return 1.0 if left >= right else 0.0
        if op == "==":
            return 1.0 if left == right else 0.0
        if op == "!=":
            return 1.0 if left != right else 0.0
        if op == "&&":
            return 1.0 if (left != 0.0 and right != 0.0) else 0.0
        if op == "||":
            return 1.0 if (left != 0.0 or right != 0.0) else 0.0
    raise ExprError("invalid ast node")


def eval_expr_safe(ast, params):
    """Evaluate, returning None instead of raising (bad when → hidden)."""
    try:
        value = eval_expr(ast, params)
    except ExprError:
        return None
    if value is None or not math.isfinite(value):
        return None
    return value


# ---------------------------------------------------------------------------
# Shared helpers (identical rules to canvas_contract v1)
# ---------------------------------------------------------------------------


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_integer_number(value):
    return _is_number(value) and float(value).is_integer()


def _is_string(value):
    return isinstance(value, str)


def _is_object(value):
    return isinstance(value, dict)


def _is_array(value):
    return isinstance(value, list)


def _err(errors, code, path, message):
    errors.append({"code": code, "path": path, "message": message})


def _round10(value):
    return math.floor(value * 10000000000.0 + 0.5) / 10000000000.0


def _clamp01(value):
    if value < 0.0:
        return 0.0
    if value > 1.0:
        return 1.0
    return value


def crop_to_screen(crop, local):
    """Convert a crop-local normalized box to display-normalized screen coords."""
    for name, box in (("crop", crop), ("local", local)):
        if not _is_object(box):
            raise ValueError("%s must be an object" % name)
        for field in ("x", "y", "w", "h"):
            if field not in box or not _is_number(box[field]):
                raise ValueError("%s.%s must be a finite number" % (name, field))
    return {
        "x": _round10(crop["x"] + local["x"] * crop["w"]),
        "y": _round10(crop["y"] + local["y"] * crop["h"]),
        "w": _round10(local["w"] * crop["w"]),
        "h": _round10(local["h"] * crop["h"]),
    }


def validate_source_blocks(blocks):
    """Same source-block rules as the v1 contract (shared fixtures)."""
    errors = []
    if not _is_array(blocks):
        _err(errors, "INVALID_ROOT", "$", "source blocks must be an array")
        return {"ok": False, "errors": errors, "blocks": None}
    if len(blocks) > LIMITS["max_source_blocks"]:
        _err(errors, "INVALID_VALUE", "$", "source blocks exceeds %d items" % LIMITS["max_source_blocks"])
    normalized = []
    seen_ids = set()
    for i, block in enumerate(blocks):
        path = "blocks[%d]" % i
        if not _is_object(block):
            _err(errors, "INVALID_TYPE", path, "source block must be an object")
            continue
        for key in block.keys():
            if key not in ("id", "text", "x", "y", "w", "h"):
                _err(errors, "EXTRA_FIELD", path + "." + str(key), "unknown field: %s" % key)
        for field in ("id", "text", "x", "y", "w", "h"):
            if field not in block:
                _err(errors, "MISSING_FIELD", path + "." + field, "missing field: %s" % field)
        block_id = block.get("id")
        id_ok = False
        if "id" in block:
            if not _is_string(block_id):
                _err(errors, "INVALID_TYPE", path + ".id", "id must be a string")
            elif (
                len(block_id) == 0
                or len(block_id) > LIMITS["max_source_id"]
                or block_id == "selection"
                or block_id.strip() != block_id
            ):
                _err(errors, "INVALID_ID", path + ".id", "invalid source id: %s" % block_id)
            elif block_id in seen_ids:
                _err(errors, "DUPLICATE_ID", path + ".id", "duplicate source id: %s" % block_id)
            else:
                id_ok = True
                seen_ids.add(block_id)
        if "text" in block:
            text = block["text"]
            if not _is_string(text):
                _err(errors, "INVALID_TYPE", path + ".text", "text must be a string")
            elif len(text) == 0:
                _err(errors, "INVALID_VALUE", path + ".text", "text must not be empty")
        geom_ok = True
        for field in ("x", "y", "w", "h"):
            if field not in block:
                geom_ok = False
                continue
            if not _is_number(block[field]):
                geom_ok = False
        if geom_ok:
            x1 = _round10(_clamp01(float(block["x"])))
            y1 = _round10(_clamp01(float(block["y"])))
            x2 = _round10(_clamp01(float(block["x"]) + float(block["w"])))
            y2 = _round10(_clamp01(float(block["y"]) + float(block["h"])))
            w = _round10(x2 - x1)
            h = _round10(y2 - y1)
            if w <= 0.0 or h <= 0.0:
                _err(errors, "EMPTY_BOX", path, "source box is empty after clipping")
            elif id_ok:
                normalized.append({"id": block_id, "text": block["text"], "x": x1, "y": y1, "w": w, "h": h})
    ok = len(errors) == 0
    return {"ok": ok, "errors": errors, "blocks": normalized if ok else None}


# ---------------------------------------------------------------------------
# Path (custom geometry) validation
# ---------------------------------------------------------------------------

_PATH_CMD_RE = re.compile(
    r"([MLHVQCZ])\s*((?:-?\d+(?:\.\d+)?[,\s]+?)*-?\d+(?:\.\d+)?)?"
)


def validate_path_d(d):
    """Validate a bounded absolute-coordinate SVG path.

    Allowed commands: M x y, L x y, H x, V y, C x1 y1 x2 y2 x y,
    Q x1 y1 x y, Z. All coordinates must lie in [0..path_w] x [0..path_h].
    Returns (ok, error_message).
    """
    if not _is_string(d) or not d.strip():
        return False, "path d must be a non-empty string"
    text = d.strip()
    if len(text) > LIMITS["max_path_chars"]:
        return False, "path exceeds %d characters" % LIMITS["max_path_chars"]
    if not text.startswith("M"):
        return False, "path must start with M"
    pos = 0
    cmds = 0
    n = len(text)
    while pos < n:
        while pos < n and text[pos].isspace():
            pos += 1
        if pos >= n:
            break
        m = _PATH_CMD_RE.match(text, pos)
        if not m:
            return False, "invalid path command at position %d" % (pos + 1)
        cmd = m.group(1)
        args_raw = (m.group(2) or "").strip()
        pos = m.end()
        cmds += 1
        if cmds > LIMITS["max_path_cmds"]:
            return False, "path exceeds %d commands" % LIMITS["max_path_cmds"]
        if cmd == "Z":
            if args_raw:
                return False, "Z takes no arguments"
            continue
        if not args_raw:
            return False, "command %s needs coordinates" % cmd
        args = [float(v) for v in re.split(r"[,\s]+", args_raw)]
        arity = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "Q": 4}[cmd]
        if len(args) != arity:
            return False, "command %s takes %d arguments, got %d" % (cmd, arity, len(args))
        for j, v in enumerate(args):
            if not math.isfinite(v):
                return False, "path coordinate is not finite"
            if cmd == "H" or (cmd in ("M", "L", "C", "Q") and j % 2 == 0):
                if v < 0.0 or v > LIMITS["path_w"]:
                    return False, "path x coordinate out of bounds: %s" % v
            elif cmd == "V" or j % 2 == 1:
                if v < 0.0 or v > LIMITS["path_h"]:
                    return False, "path y coordinate out of bounds: %s" % v
    return True, None


def _validate_art_path_d(d):
    """Validate a layered artwork SVG path (M/L/H/V/C/S/Q/T/A/Z, upper or lower)."""
    if not _is_string(d) or not d.strip():
        return False, "art path d must be a non-empty string"
    text = d.strip()
    if len(text) > LIMITS["max_art_path_chars"]:
        return False, "art path exceeds %d characters" % LIMITS["max_art_path_chars"]
    pos = 0
    n = len(text)
    cmds = 0
    while pos < n:
        while pos < n and text[pos].isspace():
            pos += 1
        if pos >= n:
            break
        cm = _ART_PATH_CMD_RE.match(text, pos)
        if not cm:
            return False, "invalid art path command at position %d" % (pos + 1)
        cmd = cm.group(0)
        pos = cm.end()
        cmds += 1
        if cmds == 1 and cmd not in ("M", "m"):
            return False, "art path must start with M or m"
        if cmds > LIMITS["max_art_path_cmds"]:
            return False, "art path exceeds %d commands" % LIMITS["max_art_path_cmds"]
        arity = _ART_PATH_ARITY[cmd.upper()]
        nums = 0
        saw_comma = False
        while pos < n:
            while pos < n and text[pos].isspace():
                pos += 1
            if pos >= n:
                break
            if text[pos] == ",":
                if nums == 0 or saw_comma:
                    return False, "invalid comma in art path at position %d" % (pos + 1)
                saw_comma = True
                pos += 1
                continue
            nm = _ART_PATH_NUM_RE.match(text, pos)
            if not nm:
                if saw_comma:
                    return False, "trailing comma in art path at position %d" % (pos + 1)
                if _ART_PATH_CMD_RE.match(text, pos):
                    break
                return False, "invalid art path token at position %d" % (pos + 1)
            raw_num = nm.group(0)
            try:
                val = float(raw_num)
            except ValueError:
                return False, "invalid number in art path: %s" % raw_num
            if not math.isfinite(val):
                return False, "art path coordinate is not finite"
            saw_comma = False
            nums += 1
            pos = nm.end()
        if arity == 0:
            if nums != 0:
                return False, "%s takes no arguments" % cmd
        elif nums == 0 or nums % arity != 0:
            return False, "command %s requires multiples of %d numbers, got %d" % (cmd, arity, nums)
    if cmds == 0:
        return False, "art path must contain at least one command"
    return True, None


# ---------------------------------------------------------------------------
# Lesson validation
# ---------------------------------------------------------------------------

_LESSON_KEYS = ["v", "subject", "depth", "anchor", "beats", "claims", "expandable"]
_BEAT_KEYS = ["id", "caption", "basis", "sources", "elements", "interaction", "predict", "aha", "caption_states", "depth_tier", "terms"]
_ELEM_COMMON = ["t", "id", "when", "tone"]
_ELEM_KEYS = {
    "text": _ELEM_COMMON + ["text", "style", "mark"],
    "node": _ELEM_COMMON + ["label", "shape", "icon", "style"],
    "link": _ELEM_COMMON + ["from", "to", "style", "label"],
    "equation": _ELEM_COMMON + ["expression", "highlight"],
    "plot": _ELEM_COMMON + ["x", "y", "curves", "vlines", "hlines", "points", "animate", "fills"],
    "matrix": _ELEM_COMMON + ["rows", "cols", "marks"],
    "table": _ELEM_COMMON + ["title", "header", "rows"],
    "sequence": _ELEM_COMMON + ["items", "emphasis", "dim"],
    "path": _ELEM_COMMON + ["d", "fill", "stroke", "width", "label", "rotate", "style"],
    "note": _ELEM_COMMON + ["target", "text", "style"],
    "partition": _ELEM_COMMON + ["items", "itemLabel", "groupLabel", "groups", "readouts", "prompt"],
    "illustration": _ELEM_COMMON + ["prompt", "style", "aspect", "alt", "src", "regions", "flows"],
    "particles": _ELEM_COMMON + ["compartments", "membrane", "species", "flux"],
    "stage": _ELEM_COMMON + ["width", "height", "objects"],
    "storyboard": _ELEM_COMMON + ["layout", "panels"],
    "artwork": _ELEM_COMMON + ["width", "height", "bg", "shapes", "regions", "flows"],
}
_INTERACTION_KEYS = ["kind", "id", "prompt"]
_OPTION_KEYS = ["value", "label", "reveal", "highlight", "hide", "set"]
_STEP_KEYS = ["label", "reveal", "highlight", "hide", "set"]
_READOUT_KEYS = ["label", "expr"]
_CLAIM_KEYS = ["beat", "text", "basis", "sources"]
_UPDATE_KEYS = ["v", "request_id", "lesson_id", "rev", "phase", "final", "lesson"]
_ASSET_REQUIRED_KEYS = ["v", "request_id", "lesson_id", "element_id", "data_url", "width", "height", "elapsed_ms", "cached"]
_ASSET_KEYS = _ASSET_REQUIRED_KEYS + ["alt", "style"]
_STAGE_NUMERIC_OR_EXPR = ("x", "y", "dx", "dy", "rotate", "scale", "length", "angle", "opacity")
_STAGE_POS_DIM = ("w", "h", "r")
_STAGE_OBJ_KEYS = (
    "id", "kind", "x", "y", "dx", "dy", "rotate", "scale", "length", "angle",
    "opacity", "w", "h", "r", "attach", "to", "tone", "style", "label", "when",
)
_ART_SHAPE_KEYS = (
    "id", "kind", "region", "d", "points", "x", "y", "w", "h", "rx", "ry",
    "cx", "cy", "r", "x1", "y1", "x2", "y2", "text", "size", "anchor",
    "fill", "stroke", "stroke_width", "opacity", "dash", "dx", "dy",
    "rotate", "scale", "when",
)
_ART_TRANSFORMS = ("dx", "dy", "rotate", "scale")


def _check_id(errors, value, path, field="id"):
    if not _is_string(value):
        _err(errors, "INVALID_TYPE", path + "." + field, "%s must be a string" % field)
        return None
    if not _ID_RE.fullmatch(value):
        _err(errors, "INVALID_ID", path + "." + field, "invalid id: %s" % value)
        return None
    return value


def _check_short_text(errors, value, path, field, limit, code, allow_empty=False):
    if not _is_string(value):
        _err(errors, "INVALID_TYPE", path + "." + field, "%s must be a string" % field)
        return None
    if not allow_empty and value.strip() == "":
        _err(errors, code if code == "CAPTION_REQUIRED" else "INVALID_VALUE", path + "." + field, "%s must not be empty" % field)
        return None
    if len(value) > limit:
        _err(errors, code, path + "." + field, "%s exceeds %d characters" % (field, limit))
        return None
    return value


def _check_tone(errors, value, path):
    if not _is_integer_number(value) or int(value) < 0 or int(value) > 3:
        _err(errors, "INVALID_VALUE", path + ".tone", "tone must be an integer 0..3")
        return None
    return int(value)


def _check_expr_field(errors, value, path, allowed_params):
    res = compile_expr(value, allowed_params)
    if not res["ok"]:
        for item in res["errors"]:
            code = "UNKNOWN_PARAM" if item["code"] == "UNKNOWN_PARAM" else "INVALID_EXPR"
            _err(errors, code, path, item["message"])
        return None
    return value


def _validate_caption_template(errors, text, path, allowed_params):
    ok = True
    i = 0
    while True:
        open_idx = text.find("{{", i)
        close_idx = text.find("}}", i)
        if close_idx != -1 and (open_idx == -1 or close_idx < open_idx):
            _err(errors, "INVALID_EXPR", path, "unmatched '}}' in caption template")
            return False
        if open_idx == -1:
            return ok
        end_idx = text.find("}}", open_idx + 2)
        if end_idx == -1:
            _err(errors, "INVALID_EXPR", path, "unterminated '{{' in caption template")
            return False
        inner = text[open_idx + 2:end_idx]
        if "{{" in inner:
            _err(errors, "INVALID_EXPR", path, "nested '{{' in caption template")
            ok = False
        elif not inner.strip():
            _err(errors, "INVALID_EXPR", path, "empty '{{}}' in caption template")
            ok = False
        else:
            res = compile_expr(inner.strip(), allowed_params)
            if not res["ok"]:
                ok = False
                for item in res["errors"]:
                    code = "UNKNOWN_PARAM" if item["code"] == "UNKNOWN_PARAM" else "INVALID_EXPR"
                    _err(errors, code, path, item["message"])
        i = end_idx + 2


def _check_data_url(errors, value, path):
    if not _is_string(value):
        _err(errors, "INVALID_TYPE", path, "must be a string")
        return None
    if len(value) > LIMITS["max_src_chars"]:
        _err(errors, "INVALID_VALUE", path, "data URL exceeds %d characters" % LIMITS["max_src_chars"])
        return None
    if not _DATA_URL_RE.fullmatch(value):
        _err(errors, "INVALID_VALUE", path, "must be a valid base64 PNG, JPEG, or WebP data URL")
        return None
    return value


def _check_art_paint(errors, value, path):
    if _is_string(value):
        if value == "none" or _HEX_COLOR_RE.fullmatch(value):
            return value, True
        _err(errors, "INVALID_VALUE", path, "must be 'none', a tone 0..3, or a #RGB/#RRGGBB hex color")
        return None, False
    if _is_integer_number(value) and 0 <= int(value) <= 3:
        return int(value), True
    _err(errors, "INVALID_VALUE", path, "must be 'none', a tone 0..3, or a #RGB/#RRGGBB hex color")
    return None, False


def _validate_regions_and_flows(errors, elem, norm, path, allowed_params):
    """Validate optional regions and intra-element flows (illustration and artwork)."""
    seen_region_ids = set()
    if "regions" in elem and elem["regions"] is not None:
        regions = elem["regions"]
        rpath = path + ".regions"
        if not _is_array(regions):
            _err(errors, "INVALID_TYPE", rpath, "regions must be an array")
        elif len(regions) > LIMITS["max_regions"]:
            _err(errors, "INVALID_VALUE", rpath, "regions exceeds %d items" % LIMITS["max_regions"])
        else:
            norm_regions = []
            for j, reg in enumerate(regions):
                jpath = "%s[%d]" % (rpath, j)
                if not _is_object(reg):
                    _err(errors, "INVALID_TYPE", jpath, "region must be an object")
                    continue
                for key in reg.keys():
                    if key not in ("id", "label", "x", "y", "tone", "detail", "when"):
                        _err(errors, "EXTRA_FIELD", jpath + "." + str(key), "unknown field: %s" % key)
                reg_ok = True
                rentry = {}
                if "id" not in reg:
                    _err(errors, "MISSING_FIELD", jpath + ".id", "missing field: id")
                    reg_ok = False
                else:
                    rid = _check_id(errors, reg["id"], jpath)
                    if rid is None:
                        reg_ok = False
                    elif rid in seen_region_ids:
                        _err(errors, "DUPLICATE_ID", jpath + ".id", "duplicate region id: %s" % rid)
                        reg_ok = False
                    else:
                        seen_region_ids.add(rid)
                        rentry["id"] = rid
                if "label" not in reg:
                    _err(errors, "MISSING_FIELD", jpath + ".label", "missing field: label")
                    reg_ok = False
                else:
                    rlabel = _check_short_text(errors, reg["label"], jpath, "label", LIMITS["max_region_label"], "LABEL_TOO_LONG")
                    if rlabel is None:
                        reg_ok = False
                    else:
                        rentry["label"] = rlabel
                for coord in ("x", "y"):
                    if coord not in reg:
                        _err(errors, "MISSING_FIELD", jpath + "." + coord, "missing field: %s" % coord)
                        reg_ok = False
                    elif not _is_number(reg[coord]):
                        _err(errors, "INVALID_TYPE", jpath + "." + coord, "%s must be a finite number" % coord)
                        reg_ok = False
                    elif reg[coord] < 0.04 or reg[coord] > 0.96:
                        _err(errors, "BAD_RANGE", jpath + "." + coord, "%s must be between 0.04 and 0.96" % coord)
                        reg_ok = False
                    else:
                        rentry[coord] = float(reg[coord])
                if "tone" in reg and reg["tone"] is not None:
                    rtone = _check_tone(errors, reg["tone"], jpath)
                    if rtone is None:
                        reg_ok = False
                    else:
                        rentry["tone"] = rtone
                if "detail" in reg and reg["detail"] is not None:
                    rdetail = _check_short_text(errors, reg["detail"], jpath, "detail", LIMITS["max_region_detail"], "TEXT_TOO_LONG")
                    if rdetail is None:
                        reg_ok = False
                    else:
                        rentry["detail"] = rdetail
                if "when" in reg and reg["when"] is not None:
                    rwhen = _check_expr_field(errors, reg["when"], jpath + ".when", allowed_params)
                    if rwhen is None:
                        reg_ok = False
                    else:
                        rentry["when"] = rwhen
                if reg_ok:
                    norm_regions.append(rentry)
            if norm_regions:
                norm["regions"] = norm_regions
    if "flows" in elem and elem["flows"] is not None:
        flows = elem["flows"]
        flpath = path + ".flows"
        if not _is_array(flows):
            _err(errors, "INVALID_TYPE", flpath, "flows must be an array")
        elif len(flows) > LIMITS["max_flows"]:
            _err(errors, "INVALID_VALUE", flpath, "flows exceeds %d items" % LIMITS["max_flows"])
        else:
            norm_flows = []
            for j, flow in enumerate(flows):
                jpath = "%s[%d]" % (flpath, j)
                if not _is_object(flow):
                    _err(errors, "INVALID_TYPE", jpath, "flow must be an object")
                    continue
                for key in flow.keys():
                    if key not in ("from", "to", "label", "tone", "speed", "when"):
                        _err(errors, "EXTRA_FIELD", jpath + "." + str(key), "unknown field: %s" % key)
                flow_ok = True
                fentry = {}
                for end in ("from", "to"):
                    if end not in flow:
                        _err(errors, "MISSING_FIELD", jpath + "." + end, "missing field: %s" % end)
                        flow_ok = False
                    elif not _is_string(flow[end]):
                        _err(errors, "INVALID_TYPE", jpath + "." + end, "%s must be a string" % end)
                        flow_ok = False
                    elif flow[end] not in seen_region_ids:
                        _err(errors, "UNKNOWN_REF", jpath + "." + end, "unknown region: %s" % flow[end])
                        flow_ok = False
                    else:
                        fentry[end] = flow[end]
                if "label" in flow and flow["label"] is not None:
                    flabel = _check_short_text(errors, flow["label"], jpath, "label", LIMITS["max_sublabel"], "LABEL_TOO_LONG")
                    if flabel is None:
                        flow_ok = False
                    else:
                        fentry["label"] = flabel
                if "tone" in flow and flow["tone"] is not None:
                    ftone = _check_tone(errors, flow["tone"], jpath)
                    if ftone is None:
                        flow_ok = False
                    else:
                        fentry["tone"] = ftone
                for expr_field in ("speed", "when"):
                    if expr_field in flow and flow[expr_field] is not None:
                        val = _check_expr_field(errors, flow[expr_field], jpath + "." + expr_field, allowed_params)
                        if val is None:
                            flow_ok = False
                        else:
                            fentry[expr_field] = val
                if flow_ok:
                    norm_flows.append(fentry)
            if norm_flows:
                norm["flows"] = norm_flows
    return seen_region_ids


def _check_sources(errors, value, path, source_set):
    if not _is_array(value):
        _err(errors, "INVALID_TYPE", path + ".sources", "sources must be an array")
        return None
    if len(value) > LIMITS["max_sources"]:
        _err(errors, "TOO_MANY_SOURCES", path + ".sources", "sources exceeds %d items" % LIMITS["max_sources"])
        return None
    for j, src in enumerate(value):
        if not _is_string(src):
            _err(errors, "INVALID_TYPE", "%s.sources[%d]" % (path, j), "source must be a string")
        elif source_set is not None and src not in source_set:
            _err(errors, "UNRESOLVED_SOURCE", "%s.sources[%d]" % (path, j), "unknown source: %s" % src)
    return list(value)


def _check_effect_lists(errors, obj, path, seen_element_ids, all_element_ids, pending, require_complete):
    """Validate reveal/highlight/hide/set effect fields on options/steps."""
    for field in ("reveal", "highlight", "hide"):
        if field not in obj:
            continue
        value = obj[field]
        fpath = path + "." + field
        if not _is_array(value):
            _err(errors, "INVALID_TYPE", fpath, "%s must be an array" % field)
            continue
        if len(value) > LIMITS["max_elements"]:
            _err(errors, "INVALID_EFFECT", fpath, "%s exceeds %d ids" % (field, LIMITS["max_elements"]))
            continue
        for j, ref in enumerate(value):
            if not _is_string(ref):
                _err(errors, "INVALID_TYPE", "%s[%d]" % (fpath, j), "ref must be a string")
            elif ref in seen_element_ids or ref in all_element_ids:
                pass
            elif require_complete:
                _err(errors, "UNKNOWN_REF", "%s[%d]" % (fpath, j), "unknown element: %s" % ref)
            else:
                pending.append({"path": "%s[%d]" % (fpath, j), "ref": ref})
    if "set" in obj:
        value = obj["set"]
        spath = path + ".set"
        if not _is_object(value):
            _err(errors, "INVALID_TYPE", spath, "set must be an object")
        else:
            for key in value.keys():
                if not _ID_RE.fullmatch(str(key)):
                    _err(errors, "INVALID_ID", spath + "." + str(key), "invalid param name: %s" % key)
                if not (_is_number(value[key]) or _is_string(value[key])):
                    _err(errors, "INVALID_TYPE", spath + "." + str(key), "param value must be a number or string")


def _validate_element(errors, elem, path, seen_element_ids, all_element_ids, pending, require_complete, allowed_params):
    """Validate one visual element. Returns normalized element or None."""
    if not _is_object(elem):
        _err(errors, "INVALID_TYPE", path, "element must be an object")
        return None
    kind = elem.get("t")
    if not _is_string(kind) or kind not in ELEMENT_KINDS:
        _err(errors, "UNKNOWN_ELEMENT", path + ".t", "unknown element kind: %s" % kind)
        return None
    keys = _ELEM_KEYS[kind]
    for key in elem.keys():
        if key not in keys:
            _err(errors, "EXTRA_FIELD", path + "." + str(key), "unknown field: %s" % key)

    elem_id = None
    if "id" in elem:
        elem_id = _check_id(errors, elem["id"], path)
        if elem_id is not None:
            if elem_id in seen_element_ids:
                _err(errors, "DUPLICATE_ID", path + ".id", "duplicate element id: %s" % elem_id)
            else:
                seen_element_ids.add(elem_id)

    when_ast = None
    if "when" in elem:
        res = compile_expr(elem["when"], allowed_params)
        if not res["ok"]:
            for item in res["errors"]:
                code = "UNKNOWN_PARAM" if item["code"] == "UNKNOWN_PARAM" else "INVALID_EXPR"
                _err(errors, code, path + ".when", item["message"])
        else:
            when_ast = res["ast"]

    if "tone" in elem and elem["tone"] is not None:
        _check_tone(errors, elem["tone"], path)

    norm = {"t": kind}
    if elem_id is not None:
        norm["id"] = elem_id

    def _ref(field, require=True):
        value = elem.get(field)
        if not _is_string(value):
            _err(errors, "INVALID_TYPE", path + "." + field, "%s must be a string" % field)
            return None
        if value in seen_element_ids or value in all_element_ids:
            return value
        if require_complete:
            _err(errors, "UNKNOWN_REF", path + "." + field, "unknown element: %s" % value)
        else:
            pending.append({"path": path + "." + field, "ref": value})
        return value

    if kind == "text":
        text = _check_short_text(errors, elem.get("text"), path, "text", LIMITS["max_text"], "TEXT_TOO_LONG")
        if text is None:
            return None
        norm["text"] = text
        if "style" in elem and elem["style"] is not None:
            if elem["style"] not in TEXT_STYLES:
                _err(errors, "INVALID_VALUE", path + ".style", "style must be one of %s" % ", ".join(TEXT_STYLES))
            else:
                norm["style"] = elem["style"]
        if "mark" in elem and elem["mark"] is not None:
            if elem["mark"] not in MARKS:
                _err(errors, "INVALID_MARK", path + ".mark", "mark must be underline or circle")
            else:
                norm["mark"] = elem["mark"]
    elif kind == "node":
        label = _check_short_text(errors, elem.get("label"), path, "label", LIMITS["max_label"], "LABEL_TOO_LONG")
        if label is None:
            return None
        norm["label"] = label
        if "shape" in elem and elem["shape"] is not None:
            if elem["shape"] not in NODE_SHAPES:
                _err(errors, "INVALID_VALUE", path + ".shape", "shape must be one of %s" % ", ".join(NODE_SHAPES))
            else:
                norm["shape"] = elem["shape"]
        if "icon" in elem and elem["icon"] is not None:
            if not _is_string(elem["icon"]) or elem["icon"] not in NODE_ICONS:
                _err(errors, "INVALID_VALUE", path + ".icon", "icon must be one of %s" % ", ".join(NODE_ICONS))
            else:
                norm["icon"] = elem["icon"]
        if "style" in elem and elem["style"] is not None:
            if not _is_string(elem["style"]) or elem["style"] not in NODE_STYLES:
                _err(errors, "INVALID_VALUE", path + ".style", "style must be one of %s" % ", ".join(NODE_STYLES))
            else:
                norm["style"] = elem["style"]
    elif kind == "link":
        src = _ref("from")
        dst = _ref("to")
        if src is None or dst is None:
            return None
        norm["from"] = src
        norm["to"] = dst
        if "style" in elem and elem["style"] is not None:
            if elem["style"] not in LINK_STYLES:
                _err(errors, "INVALID_VALUE", path + ".style", "style must be one of %s" % ", ".join(LINK_STYLES))
            else:
                norm["style"] = elem["style"]
        if "label" in elem and _is_string(elem["label"]) and elem["label"].strip():
            label = _check_short_text(errors, elem["label"], path, "label", LIMITS["max_label"], "LABEL_TOO_LONG")
            if label is not None:
                norm["label"] = label
    elif kind == "equation":
        expression = _check_short_text(errors, elem.get("expression"), path, "expression", LIMITS["max_equation"], "EQUATION_TOO_LONG")
        if expression is None:
            return None
        norm["expression"] = expression
        if "highlight" in elem and elem["highlight"] is not None:
            hl = elem["highlight"]
            if not _is_array(hl):
                _err(errors, "INVALID_TYPE", path + ".highlight", "highlight must be an array")
            else:
                if len(hl) > LIMITS["max_highlight_spans"]:
                    _err(errors, "TOO_MANY_HIGHLIGHTS", path + ".highlight", "highlight exceeds %d spans" % LIMITS["max_highlight_spans"])
                clean = []
                for span in hl:
                    if not _is_string(span) or not span.strip():
                        _err(errors, "INVALID_VALUE", path + ".highlight", "highlight spans must be non-empty strings")
                    elif span not in expression:
                        _err(errors, "INVALID_VALUE", path + ".highlight", "highlight span must occur in the expression: %s" % span)
                    else:
                        clean.append(span)
                if clean:
                    norm["highlight"] = clean
    elif kind == "plot":
        for axis_name in ("x", "y"):
            axis = elem.get(axis_name)
            apath = path + "." + axis_name
            if axis_name == "x" and axis is None:
                continue  # x optional (defaults applied by the renderer)
            if not _is_object(axis):
                _err(errors, "INVALID_TYPE", apath, "%s axis must be an object" % axis_name)
                return None
            for key in axis.keys():
                if key not in ("min", "max", "label"):
                    _err(errors, "EXTRA_FIELD", apath + "." + str(key), "unknown field: %s" % key)
            lo = axis.get("min")
            hi = axis.get("max")
            if not _is_number(lo) or not _is_number(hi) or lo >= hi:
                _err(errors, "BAD_RANGE", apath, "%s axis requires min < max" % axis_name)
                return None
            norm_axis = {"min": float(lo), "max": float(hi)}
            if "label" in axis and _is_string(axis["label"]) and axis["label"].strip():
                label = _check_short_text(errors, axis["label"], apath, "label", LIMITS["max_sublabel"], "LABEL_TOO_LONG")
                if label is not None:
                    norm_axis["label"] = label
            norm[axis_name] = norm_axis
        if "y" not in norm:
            return None
        animate = False
        if "animate" in elem and elem["animate"] is not None:
            if not isinstance(elem["animate"], bool):
                _err(errors, "INVALID_TYPE", path + ".animate", "animate must be a boolean")
            else:
                animate = elem["animate"]
                norm["animate"] = animate
        curves = elem.get("curves")
        if not _is_array(curves) or not curves:
            _err(errors, "INVALID_VALUE", path + ".curves", "plot requires at least one curve")
            return None
        if len(curves) > LIMITS["max_curves"]:
            _err(errors, "TOO_MANY_CURVES", path + ".curves", "curves exceeds %d items" % LIMITS["max_curves"])
            return None
        norm_curves = []
        # The x-axis binds the identifier "x" inside curve and point exprs.
        # When animate is strictly true, "t" is also bound.
        plot_params = set(allowed_params or ())
        plot_params.add("x")
        fill_params = set(allowed_params or ())
        if animate:
            plot_params.add("t")
            fill_params.add("t")
        for j, curve in enumerate(curves):
            cpath = "%s.curves[%d]" % (path, j)
            if not _is_object(curve):
                _err(errors, "INVALID_TYPE", cpath, "curve must be an object")
                return None
            for key in curve.keys():
                if key not in ("expr", "label", "style"):
                    _err(errors, "EXTRA_FIELD", cpath + "." + str(key), "unknown field: %s" % key)
            res = compile_expr(curve.get("expr"), plot_params)
            if not res["ok"]:
                for item in res["errors"]:
                    code = "UNKNOWN_PARAM" if item["code"] == "UNKNOWN_PARAM" else "INVALID_EXPR"
                    _err(errors, code, cpath + ".expr", item["message"])
                return None
            nc = {"expr": curve["expr"]}
            if "label" in curve and _is_string(curve["label"]) and curve["label"].strip():
                nc["label"] = _check_short_text(errors, curve["label"], cpath, "label", LIMITS["max_sublabel"], "LABEL_TOO_LONG")
            if "style" in curve and curve["style"] is not None:
                if curve["style"] not in CURVE_STYLES:
                    _err(errors, "INVALID_VALUE", cpath + ".style", "style must be solid or dashed")
                else:
                    nc["style"] = curve["style"]
            norm_curves.append(nc)
        norm["curves"] = norm_curves
        if "fills" in elem and elem["fills"] is not None:
            fills = elem["fills"]
            fpath = path + ".fills"
            if not _is_array(fills):
                _err(errors, "INVALID_TYPE", fpath, "fills must be an array")
            elif len(fills) > LIMITS["max_fills"]:
                _err(errors, "INVALID_VALUE", fpath, "fills exceeds %d items" % LIMITS["max_fills"])
            else:
                clean_fills = []
                for j, fill in enumerate(fills):
                    fipath = "%s[%d]" % (fpath, j)
                    if not _is_object(fill):
                        _err(errors, "INVALID_TYPE", fipath, "fill must be an object")
                        continue
                    for key in fill.keys():
                        if key not in ("between", "from", "to", "tone", "label"):
                            _err(errors, "EXTRA_FIELD", fipath + "." + str(key), "unknown field: %s" % key)
                    fill_ok = True
                    fentry = {}
                    if "between" not in fill:
                        _err(errors, "MISSING_FIELD", fipath + ".between", "missing field: between")
                        fill_ok = False
                    else:
                        between = fill["between"]
                        if not _is_array(between):
                            _err(errors, "INVALID_TYPE", fipath + ".between", "between must be an array")
                            fill_ok = False
                        elif len(between) != 2:
                            _err(errors, "INVALID_VALUE", fipath + ".between", "between must have exactly 2 items")
                            fill_ok = False
                        else:
                            b0, b1 = between[0], between[1]
                            if not _is_integer_number(b0) or int(b0) < 0 or int(b0) >= len(norm_curves):
                                _err(errors, "INVALID_VALUE", fipath + ".between[0]", "curve index out of range")
                                fill_ok = False
                            if b1 is not None and (not _is_integer_number(b1) or int(b1) < 0 or int(b1) >= len(norm_curves)):
                                _err(errors, "INVALID_VALUE", fipath + ".between[1]", "curve index out of range or null")
                                fill_ok = False
                            if fill_ok:
                                fentry["between"] = [int(b0), None if b1 is None else int(b1)]
                    for bound_field in ("from", "to"):
                        if bound_field in fill and fill[bound_field] is not None:
                            val = _check_expr_field(errors, fill[bound_field], fipath + "." + bound_field, fill_params)
                            if val is None:
                                fill_ok = False
                            else:
                                fentry[bound_field] = val
                    if "tone" in fill and fill["tone"] is not None:
                        ftone = _check_tone(errors, fill["tone"], fipath)
                        if ftone is None:
                            fill_ok = False
                        else:
                            fentry["tone"] = ftone
                    if "label" in fill and fill["label"] is not None:
                        flabel = _check_short_text(errors, fill["label"], fipath, "label", LIMITS["max_sublabel"], "LABEL_TOO_LONG")
                        if flabel is None:
                            fill_ok = False
                        else:
                            fentry["label"] = flabel
                    if fill_ok:
                        clean_fills.append(fentry)
                if clean_fills:
                    norm["fills"] = clean_fills
        for list_name, limit, code in (
            ("vlines", "max_vlines", "TOO_MANY_VLINES"),
            ("hlines", "max_vlines", "TOO_MANY_VLINES"),
            ("points", "max_points", "TOO_MANY_POINTS"),
        ):
            if list_name not in elem or elem[list_name] is None:
                continue
            items = elem[list_name]
            lpath = path + "." + list_name
            if not _is_array(items):
                _err(errors, "INVALID_TYPE", lpath, "%s must be an array" % list_name)
                continue
            if len(items) > LIMITS[limit]:
                _err(errors, code, lpath, "%s exceeds %d items" % (list_name, LIMITS[limit]))
                continue
            clean = []
            for j, item in enumerate(items):
                ipath = "%s[%d]" % (lpath, j)
                if not _is_object(item):
                    _err(errors, "INVALID_TYPE", ipath, "item must be an object")
                    continue
                for key in item.keys():
                    allowed = ("at", "label", "style", "draggable") if list_name in ("vlines", "hlines") else ("x", "y", "label")
                    if key not in allowed:
                        _err(errors, "EXTRA_FIELD", ipath + "." + str(key), "unknown field: %s" % key)
                entry = {}
                if list_name in ("vlines", "hlines"):
                    res = compile_expr(item.get("at"), allowed_params)
                    if not res["ok"]:
                        for e in res["errors"]:
                            code2 = "UNKNOWN_PARAM" if e["code"] == "UNKNOWN_PARAM" else "INVALID_EXPR"
                            _err(errors, code2, ipath + ".at", e["message"])
                        continue
                    entry["at"] = item["at"]
                    if "draggable" in item and item["draggable"] is not None:
                        if not isinstance(item["draggable"], bool):
                            _err(errors, "INVALID_TYPE", ipath + ".draggable", "draggable must be a boolean")
                        else:
                            entry["draggable"] = item["draggable"]
                else:
                    for field in ("x", "y"):
                        res = compile_expr(item.get(field), plot_params)
                        if not res["ok"]:
                            for e in res["errors"]:
                                code2 = "UNKNOWN_PARAM" if e["code"] == "UNKNOWN_PARAM" else "INVALID_EXPR"
                                _err(errors, code2, ipath + "." + field, e["message"])
                            continue
                        entry[field] = item[field]
                if "label" in item and _is_string(item["label"]) and item["label"].strip():
                    entry["label"] = _check_short_text(errors, item["label"], ipath, "label", LIMITS["max_sublabel"], "LABEL_TOO_LONG")
                if "style" in item and item["style"] is not None and item["style"] in CURVE_STYLES:
                    entry["style"] = item["style"]
                if entry:
                    clean.append(entry)
            if clean:
                norm[list_name] = clean
    elif kind == "matrix":
        rows = elem.get("rows")
        cols = elem.get("cols")
        if not _is_array(rows) or not rows:
            _err(errors, "INVALID_VALUE", path + ".rows", "matrix requires at least one row label")
            return None
        if not _is_array(cols) or not cols:
            _err(errors, "INVALID_VALUE", path + ".cols", "matrix requires at least one column label")
            return None
        if len(rows) > LIMITS["max_rows"]:
            _err(errors, "TOO_MANY_ROWS", path + ".rows", "rows exceeds %d labels" % LIMITS["max_rows"])
        if len(cols) > LIMITS["max_cols"]:
            _err(errors, "TOO_MANY_COLS", path + ".cols", "cols exceeds %d labels" % LIMITS["max_cols"])
        for j, label in enumerate(rows + cols):
            if not _is_string(label) or not label.strip() or len(label) > LIMITS["max_sublabel"]:
                _err(errors, "LABEL_TOO_LONG", path, "row/column labels must be non-empty strings up to %d characters" % LIMITS["max_sublabel"])
                return None
        norm["rows"] = list(rows)
        norm["cols"] = list(cols)
        if "marks" in elem and elem["marks"] is not None:
            marks = elem["marks"]
            if not _is_array(marks):
                _err(errors, "INVALID_TYPE", path + ".marks", "marks must be an array")
                return None
            if len(marks) > LIMITS["max_marks"]:
                _err(errors, "TOO_MANY_MARKS", path + ".marks", "marks exceeds %d items" % LIMITS["max_marks"])
            clean = []
            for j, mark in enumerate(marks):
                mpath = "%s.marks[%d]" % (path, j)
                if not _is_object(mark):
                    _err(errors, "INVALID_TYPE", mpath, "mark must be an object")
                    continue
                for key in mark.keys():
                    if key not in ("r", "c", "kind"):
                        _err(errors, "EXTRA_FIELD", mpath + "." + str(key), "unknown field: %s" % key)
                r = mark.get("r")
                c = mark.get("c")
                if not _is_integer_number(r) or int(r) < 0 or int(r) >= len(rows):
                    _err(errors, "INVALID_VALUE", mpath + ".r", "row index out of range")
                    continue
                if not _is_integer_number(c) or int(c) < 0 or int(c) >= len(cols):
                    _err(errors, "INVALID_VALUE", mpath + ".c", "column index out of range")
                    continue
                kind_m = mark.get("kind") or "on"
                if kind_m not in MATRIX_MARK_KINDS:
                    _err(errors, "INVALID_VALUE", mpath + ".kind", "kind must be one of %s" % ", ".join(MATRIX_MARK_KINDS))
                    continue
                clean.append({"r": int(r), "c": int(c), "kind": kind_m})
            if clean:
                norm["marks"] = clean
    elif kind == "table":
        header = elem.get("header")
        rows = elem.get("rows")
        if not _is_array(header) or not header:
            _err(errors, "INVALID_VALUE", path + ".header", "table requires at least one column header")
            return None
        if not _is_array(rows) or not rows:
            _err(errors, "INVALID_VALUE", path + ".rows", "table requires at least one row")
            return None
        if len(header) > LIMITS["max_cols"]:
            _err(errors, "TOO_MANY_COLS", path + ".header", "header exceeds %d columns" % LIMITS["max_cols"])
        if len(rows) > LIMITS["max_rows"]:
            _err(errors, "TOO_MANY_ROWS", path + ".rows", "rows exceeds %d rows" % LIMITS["max_rows"])
        clean_header = []
        for j, cell in enumerate(header):
            cpath = "%s.header[%d]" % (path, j)
            if not _is_string(cell) or not cell.strip() or len(cell) > LIMITS["max_sublabel"]:
                _err(errors, "LABEL_TOO_LONG", cpath, "table headers must be non-empty strings up to %d characters" % LIMITS["max_sublabel"])
                return None
            clean_header.append(cell)
        clean_rows = []
        for i, row in enumerate(rows):
            rpath = "%s.rows[%d]" % (path, i)
            if not _is_array(row) or len(row) != len(header):
                _err(errors, "INVALID_VALUE", rpath, "table row must be an array with one cell per column")
                return None
            clean_row = []
            for j, cell in enumerate(row):
                cpath = "%s[%d]" % (rpath, j)
                if not _is_string(cell) or len(cell) > LIMITS["max_sublabel"]:
                    _err(errors, "LABEL_TOO_LONG", cpath, "table cells must be strings up to %d characters" % LIMITS["max_sublabel"])
                    return None
                clean_row.append(cell)
            clean_rows.append(clean_row)
        if "title" in elem and elem["title"] is not None:
            title = elem["title"]
            if not _is_string(title) or len(title) > LIMITS["max_sublabel"]:
                _err(errors, "LABEL_TOO_LONG", path + ".title", "table title must be a string up to %d characters" % LIMITS["max_sublabel"])
                return None
            if title.strip():
                norm["title"] = title
        norm["header"] = clean_header
        norm["rows"] = clean_rows
    elif kind == "sequence":
        items = elem.get("items")
        if not _is_array(items) or not items:
            _err(errors, "INVALID_VALUE", path + ".items", "sequence requires at least one item")
            return None
        if len(items) > LIMITS["max_seq_items"]:
            _err(errors, "TOO_MANY_SEQ_ITEMS", path + ".items", "items exceeds %d entries" % LIMITS["max_seq_items"])
            return None
        norm_items = []
        for j, item in enumerate(items):
            ipath = "%s.items[%d]" % (path, j)
            if _is_string(item):
                if not item.strip() or len(item) > LIMITS["max_sublabel"]:
                    _err(errors, "LABEL_TOO_LONG", ipath, "item labels must be non-empty strings up to %d characters" % LIMITS["max_sublabel"])
                    return None
                norm_items.append({"label": item})
            elif _is_object(item):
                for key in item.keys():
                    if key not in ("label", "sub"):
                        _err(errors, "EXTRA_FIELD", ipath + "." + str(key), "unknown field: %s" % key)
                label = _check_short_text(errors, item.get("label"), ipath, "label", LIMITS["max_sublabel"], "LABEL_TOO_LONG")
                if label is None:
                    return None
                entry = {"label": label}
                if "sub" in item and _is_string(item["sub"]) and item["sub"].strip():
                    sub = _check_short_text(errors, item["sub"], ipath, "sub", LIMITS["max_sublabel"], "LABEL_TOO_LONG")
                    if sub is not None:
                        entry["sub"] = sub
                norm_items.append(entry)
            else:
                _err(errors, "INVALID_TYPE", ipath, "item must be a string or object")
                return None
        norm["items"] = norm_items

        def _index_list(field):
            if field not in elem or elem[field] is None:
                return
            values = elem[field]
            fpath = path + "." + field
            if not _is_array(values):
                _err(errors, "INVALID_TYPE", fpath, "%s must be an array" % field)
                return
            if len(values) > LIMITS["max_emphasis"]:
                _err(errors, "INVALID_VALUE", fpath, "%s exceeds %d indices" % (field, LIMITS["max_emphasis"]))
                return
            clean = []
            for j, idx in enumerate(values):
                if not _is_integer_number(idx) or int(idx) < 0 or int(idx) >= len(norm_items):
                    _err(errors, "INVALID_VALUE", "%s[%d]" % (fpath, j), "%s index out of range" % field)
                    continue
                clean.append(int(idx))
            if clean:
                norm[field] = clean

        # emphasis marks the accented chips; dim de-emphasizes a bounded range
        # (a discarded interval). A hot chip keeps its emphasis over dim.
        _index_list("emphasis")
        _index_list("dim")
    elif kind == "path":
        d = elem.get("d")
        ok, message = validate_path_d(d)
        if not ok:
            _err(errors, "INVALID_PATH", path + ".d", message)
            return None
        norm["d"] = d.strip()
        if "fill" in elem and elem["fill"] is not None:
            if elem["fill"] not in ("none", "solid"):
                _err(errors, "INVALID_VALUE", path + ".fill", "fill must be none or solid")
            else:
                norm["fill"] = elem["fill"]
        if "stroke" in elem and elem["stroke"] is not None:
            if not _is_integer_number(elem["stroke"]) or int(elem["stroke"]) < 0 or int(elem["stroke"]) > 3:
                _err(errors, "INVALID_VALUE", path + ".stroke", "stroke must be a tone 0..3")
            else:
                norm["stroke"] = int(elem["stroke"])
        if "width" in elem and elem["width"] is not None:
            if not _is_number(elem["width"]) or elem["width"] < 0.5 or elem["width"] > 6.0:
                _err(errors, "INVALID_VALUE", path + ".width", "width must be between 0.5 and 6")
            else:
                norm["width"] = float(elem["width"])
        if "style" in elem and elem["style"] is not None:
            if elem["style"] not in CURVE_STYLES:
                _err(errors, "INVALID_VALUE", path + ".style", "style must be solid or dashed")
            else:
                norm["style"] = elem["style"]
        if "rotate" in elem and elem["rotate"] is not None:
            res = compile_expr(elem["rotate"], allowed_params)
            if not res["ok"]:
                for item in res["errors"]:
                    code = "UNKNOWN_PARAM" if item["code"] == "UNKNOWN_PARAM" else "INVALID_EXPR"
                    _err(errors, code, path + ".rotate", item["message"])
            else:
                norm["rotate"] = elem["rotate"]
        if "label" in elem and _is_string(elem["label"]) and elem["label"].strip():
            label = _check_short_text(errors, elem["label"], path, "label", LIMITS["max_label"], "LABEL_TOO_LONG")
            if label is not None:
                norm["label"] = label
    elif kind == "note":
        target = elem.get("target")
        if not _is_string(target) or not target.strip():
            _err(errors, "INVALID_VALUE", path + ".target", "note target must be an element id or $caption")
            return None
        if target != "$caption" and target not in seen_element_ids and target not in all_element_ids:
            if require_complete:
                _err(errors, "UNKNOWN_REF", path + ".target", "unknown element: %s" % target)
                return None
            pending.append({"path": path + ".target", "ref": target})
        text = _check_short_text(errors, elem.get("text"), path, "text", LIMITS["max_note"], "NOTE_TOO_LONG")
        if text is None:
            return None
        norm["target"] = target
        norm["text"] = text
        if "style" in elem and elem["style"] is not None:
            if elem["style"] not in NOTE_STYLES:
                _err(errors, "INVALID_VALUE", path + ".style", "style must be margin or badge")
            else:
                norm["style"] = elem["style"]

    elif kind == "partition":
        # Compact "group and share" relationship: `items` parts split evenly
        # into `groups.param` groups, chosen from `groups.choices`, opening
        # at `groups.start`. One short record replaces a list of every wire
        # in every configuration; the runtime expands it into nodes + links.
        items = elem.get("items")
        if not _is_integer_number(items) or int(items) < 1 or int(items) > LIMITS["max_partition_items"]:
            _err(errors, "BAD_RANGE", path + ".items",
                 "items must be an integer 1..%d" % LIMITS["max_partition_items"])
            return None
        items = int(items)
        item_label = _check_short_text(errors, elem.get("itemLabel"), path, "itemLabel",
                                       LIMITS["max_sublabel"], "LABEL_TOO_LONG")
        if item_label is None:
            return None
        group_label = _check_short_text(errors, elem.get("groupLabel"), path, "groupLabel",
                                        LIMITS["max_sublabel"], "LABEL_TOO_LONG")
        if group_label is None:
            return None
        groups = elem.get("groups")
        if not _is_object(groups):
            _err(errors, "INVALID_TYPE", path + ".groups", "groups must be an object")
            return None
        for key in groups.keys():
            if key not in ("param", "start", "choices"):
                _err(errors, "EXTRA_FIELD", path + ".groups." + str(key), "unknown field: %s" % key)
        gparam = groups.get("param")
        if not _is_string(gparam) or not _ID_RE.fullmatch(gparam):
            _err(errors, "INVALID_ID", path + ".groups.param", "param must be a valid id: %s" % gparam)
            return None
        choices = groups.get("choices")
        if not _is_array(choices) or not choices:
            _err(errors, "EMPTY_OPTIONS", path + ".groups.choices", "choices must be a non-empty array")
            return None
        if len(choices) > LIMITS["max_partition_choices"]:
            _err(errors, "TOO_MANY_OPTIONS", path + ".groups.choices",
                 "choices exceeds %d items" % LIMITS["max_partition_choices"])
            return None
        seen_choice = set()
        clean_choices = []
        max_groups = 0
        for gi, k in enumerate(choices):
            if not _is_integer_number(k) or int(k) < 1 or int(k) > items:
                _err(errors, "BAD_RANGE", "%s.groups.choices[%d]" % (path, gi),
                     "each choice must be an integer 1..items")
                return None
            k = int(k)
            if k in seen_choice:
                _err(errors, "DUPLICATE_ID", "%s.groups.choices[%d]" % (path, gi), "duplicate choice: %d" % k)
                return None
            if items % k != 0:
                _err(errors, "BAD_RANGE", "%s.groups.choices[%d]" % (path, gi),
                     "items must divide evenly into %d groups" % k)
                return None
            seen_choice.add(k)
            clean_choices.append(k)
            if k > max_groups:
                max_groups = k
        start = groups.get("start")
        if not _is_integer_number(start) or int(start) not in seen_choice:
            _err(errors, "INVALID_VALUE", path + ".groups.start", "start must be one of the choices")
            return None
        # Expanded mark count: items nodes + max group nodes + items links.
        if items + max_groups + items > LIMITS["max_expanded_marks"]:
            _err(errors, "TOO_MANY_MARKS", path,
                 "partition expands beyond %d marks" % LIMITS["max_expanded_marks"])
            return None
        norm["items"] = items
        norm["itemLabel"] = item_label
        norm["groupLabel"] = group_label
        norm["groups"] = {"param": gparam, "start": int(start), "choices": clean_choices}
        if _is_string(elem.get("prompt")) and elem["prompt"].strip():
            pprompt = _check_short_text(errors, elem["prompt"], path, "prompt",
                                        LIMITS["max_prompt"], "PROMPT_TOO_LONG")
            if pprompt is not None:
                norm["prompt"] = pprompt
        preads = elem.get("readouts")
        if preads is not None:
            prpath = path + ".readouts"
            if not _is_array(preads):
                _err(errors, "INVALID_TYPE", prpath, "readouts must be an array")
            elif len(preads) > LIMITS["max_readouts"]:
                _err(errors, "TOO_MANY_READOUTS", prpath,
                     "readouts exceeds %d items" % LIMITS["max_readouts"])
            else:
                clean_pr = []
                for pr, pread in enumerate(preads):
                    prj = "%s[%d]" % (prpath, pr)
                    if not _is_object(pread):
                        _err(errors, "INVALID_TYPE", prj, "readout must be an object")
                        continue
                    for key in pread.keys():
                        if key not in _READOUT_KEYS:
                            _err(errors, "EXTRA_FIELD", prj + "." + str(key), "unknown field: %s" % key)
                    prlabel = _check_short_text(errors, pread.get("label"), prj, "label",
                                                LIMITS["max_sublabel"], "LABEL_TOO_LONG")
                    if prlabel is None:
                        continue
                    res = compile_expr(pread.get("expr"), allowed_params)
                    if not res["ok"]:
                        for item in res["errors"]:
                            code = "UNKNOWN_PARAM" if item["code"] == "UNKNOWN_PARAM" else "INVALID_EXPR"
                            _err(errors, code, prj + ".expr", item["message"])
                        continue
                    clean_pr.append({"label": prlabel, "expr": pread["expr"]})
                if clean_pr:
                    norm["readouts"] = clean_pr

    elif kind == "illustration":
        if "prompt" not in elem:
            _err(errors, "MISSING_FIELD", path + ".prompt", "missing field: prompt")
            return None
        prompt_raw = elem["prompt"]
        if not _is_string(prompt_raw):
            _err(errors, "INVALID_TYPE", path + ".prompt", "prompt must be a string")
            return None
        prompt_str = prompt_raw.strip()
        if len(prompt_str) < LIMITS["min_prompt_ill"]:
            _err(errors, "INVALID_VALUE", path + ".prompt",
                 "prompt must be at least %d characters" % LIMITS["min_prompt_ill"])
            return None
        if len(prompt_str) > LIMITS["max_prompt_ill"]:
            _err(errors, "PROMPT_TOO_LONG", path + ".prompt",
                 "prompt exceeds %d characters" % LIMITS["max_prompt_ill"])
            return None
        norm["prompt"] = prompt_str
        if "style" in elem and elem["style"] is not None:
            if not _is_string(elem["style"]) or elem["style"] not in ILLUSTRATION_STYLES:
                _err(errors, "INVALID_VALUE", path + ".style",
                     "style must be one of %s" % ", ".join(ILLUSTRATION_STYLES))
            else:
                norm["style"] = elem["style"]
        if "aspect" in elem and elem["aspect"] is not None:
            if not _is_string(elem["aspect"]) or elem["aspect"] not in ILLUSTRATION_ASPECTS:
                _err(errors, "INVALID_VALUE", path + ".aspect",
                     "aspect must be one of %s" % ", ".join(ILLUSTRATION_ASPECTS))
            else:
                norm["aspect"] = elem["aspect"]
        if "alt" in elem and elem["alt"] is not None:
            alt = _check_short_text(errors, elem["alt"], path, "alt", LIMITS["max_alt"], "TEXT_TOO_LONG", allow_empty=True)
            if alt is not None:
                norm["alt"] = alt
        if "src" in elem and elem["src"] is not None:
            src = _check_data_url(errors, elem["src"], path + ".src")
            if src is not None:
                norm["src"] = src
        _validate_regions_and_flows(errors, elem, norm, path, allowed_params)

    elif kind == "particles":
        comp_count = 0
        if "compartments" not in elem:
            _err(errors, "MISSING_FIELD", path + ".compartments", "missing field: compartments")
        else:
            comps = elem["compartments"]
            cpath = path + ".compartments"
            if not _is_array(comps):
                _err(errors, "INVALID_TYPE", cpath, "compartments must be an array")
            elif len(comps) < 1 or len(comps) > LIMITS["max_compartments"]:
                _err(errors, "BAD_RANGE", cpath, "compartments must have 1..%d items" % LIMITS["max_compartments"])
            else:
                comp_count = len(comps)
                seen_comp_ids = set()
                norm_comps = []
                for j, comp in enumerate(comps):
                    jpath = "%s[%d]" % (cpath, j)
                    if not _is_object(comp):
                        _err(errors, "INVALID_TYPE", jpath, "compartment must be an object")
                        continue
                    for key in comp.keys():
                        if key not in ("id", "label", "tone"):
                            _err(errors, "EXTRA_FIELD", jpath + "." + str(key), "unknown field: %s" % key)
                    comp_ok = True
                    centry = {}
                    if "id" not in comp:
                        _err(errors, "MISSING_FIELD", jpath + ".id", "missing field: id")
                        comp_ok = False
                    else:
                        cid = _check_id(errors, comp["id"], jpath)
                        if cid is None:
                            comp_ok = False
                        elif cid in seen_comp_ids:
                            _err(errors, "DUPLICATE_ID", jpath + ".id", "duplicate compartment id: %s" % cid)
                            comp_ok = False
                        else:
                            seen_comp_ids.add(cid)
                            centry["id"] = cid
                    if "label" not in comp:
                        _err(errors, "MISSING_FIELD", jpath + ".label", "missing field: label")
                        comp_ok = False
                    else:
                        clabel = _check_short_text(errors, comp["label"], jpath, "label", LIMITS["max_compartment_label"], "LABEL_TOO_LONG")
                        if clabel is None:
                            comp_ok = False
                        else:
                            centry["label"] = clabel
                    if "tone" in comp and comp["tone"] is not None:
                        ctone = _check_tone(errors, comp["tone"], jpath)
                        if ctone is None:
                            comp_ok = False
                        else:
                            centry["tone"] = ctone
                    if comp_ok:
                        norm_comps.append(centry)
                if norm_comps:
                    norm["compartments"] = norm_comps
        if "membrane" in elem and elem["membrane"] is not None:
            memb = elem["membrane"]
            mpath = path + ".membrane"
            if not _is_object(memb):
                _err(errors, "INVALID_TYPE", mpath, "membrane must be an object")
            else:
                if comp_count != 2:
                    _err(errors, "INVALID_VALUE", mpath, "membrane requires exactly 2 compartments")
                for key in memb.keys():
                    if key not in ("style", "pores", "label"):
                        _err(errors, "EXTRA_FIELD", mpath + "." + str(key), "unknown field: %s" % key)
                memb_ok = True
                mentry = {}
                mstyle = memb.get("style")
                if mstyle is None:
                    mentry["style"] = "selective"
                elif not _is_string(mstyle) or mstyle not in MEMBRANE_STYLES:
                    _err(errors, "INVALID_VALUE", mpath + ".style",
                         "style must be one of %s" % ", ".join(MEMBRANE_STYLES))
                    memb_ok = False
                else:
                    mentry["style"] = mstyle
                if "pores" in memb and memb["pores"] is not None:
                    pores = memb["pores"]
                    if not _is_integer_number(pores) or int(pores) < 2 or int(pores) > 8:
                        _err(errors, "BAD_RANGE", mpath + ".pores", "pores must be an integer 2..8")
                        memb_ok = False
                    else:
                        mentry["pores"] = int(pores)
                if "label" in memb and memb["label"] is not None:
                    mlabel = _check_short_text(errors, memb["label"], mpath, "label", LIMITS["max_membrane_label"], "LABEL_TOO_LONG")
                    if mlabel is None:
                        memb_ok = False
                    else:
                        mentry["label"] = mlabel
                if memb_ok and comp_count == 2:
                    norm["membrane"] = mentry
        if "species" not in elem:
            _err(errors, "MISSING_FIELD", path + ".species", "missing field: species")
        else:
            species_list = elem["species"]
            spath = path + ".species"
            if not _is_array(species_list):
                _err(errors, "INVALID_TYPE", spath, "species must be an array")
            elif len(species_list) < 1 or len(species_list) > LIMITS["max_species"]:
                _err(errors, "BAD_RANGE", spath, "species must have 1..%d items" % LIMITS["max_species"])
            else:
                seen_species_ids = set()
                norm_species = []
                for j, sp in enumerate(species_list):
                    jpath = "%s[%d]" % (spath, j)
                    if not _is_object(sp):
                        _err(errors, "INVALID_TYPE", jpath, "species entry must be an object")
                        continue
                    for key in sp.keys():
                        if key not in ("id", "label", "radius", "tone", "crosses", "counts", "speed"):
                            _err(errors, "EXTRA_FIELD", jpath + "." + str(key), "unknown field: %s" % key)
                    sp_ok = True
                    sentry = {}
                    if "id" not in sp:
                        _err(errors, "MISSING_FIELD", jpath + ".id", "missing field: id")
                        sp_ok = False
                    else:
                        sid = _check_id(errors, sp["id"], jpath)
                        if sid is None:
                            sp_ok = False
                        elif sid in seen_species_ids:
                            _err(errors, "DUPLICATE_ID", jpath + ".id", "duplicate species id: %s" % sid)
                            sp_ok = False
                        else:
                            seen_species_ids.add(sid)
                            sentry["id"] = sid
                    if "label" not in sp:
                        _err(errors, "MISSING_FIELD", jpath + ".label", "missing field: label")
                        sp_ok = False
                    else:
                        slabel = _check_short_text(errors, sp["label"], jpath, "label", LIMITS["max_sublabel"], "LABEL_TOO_LONG")
                        if slabel is None:
                            sp_ok = False
                        else:
                            sentry["label"] = slabel
                    if "radius" not in sp:
                        _err(errors, "MISSING_FIELD", jpath + ".radius", "missing field: radius")
                        sp_ok = False
                    elif not _is_number(sp["radius"]):
                        _err(errors, "INVALID_TYPE", jpath + ".radius", "radius must be a finite number")
                        sp_ok = False
                    elif sp["radius"] < 2.0 or sp["radius"] > 14.0:
                        _err(errors, "BAD_RANGE", jpath + ".radius", "radius must be between 2 and 14")
                        sp_ok = False
                    else:
                        sentry["radius"] = float(sp["radius"])
                    if "tone" in sp and sp["tone"] is not None:
                        stone = _check_tone(errors, sp["tone"], jpath)
                        if stone is None:
                            sp_ok = False
                        else:
                            sentry["tone"] = stone
                    if "crosses" in sp and sp["crosses"] is not None:
                        if not isinstance(sp["crosses"], bool):
                            _err(errors, "INVALID_TYPE", jpath + ".crosses", "crosses must be a boolean")
                            sp_ok = False
                        else:
                            sentry["crosses"] = sp["crosses"]
                    else:
                        sentry["crosses"] = False
                    if "counts" not in sp:
                        _err(errors, "MISSING_FIELD", jpath + ".counts", "missing field: counts")
                        sp_ok = False
                    elif not _is_array(sp["counts"]):
                        _err(errors, "INVALID_TYPE", jpath + ".counts", "counts must be an array")
                        sp_ok = False
                    else:
                        counts = sp["counts"]
                        if comp_count > 0 and len(counts) != comp_count:
                            _err(errors, "INVALID_VALUE", jpath + ".counts",
                                 "counts length must match compartments count (%d)" % comp_count)
                            sp_ok = False
                        clean_counts = []
                        for k, cexpr in enumerate(counts):
                            val = _check_expr_field(errors, cexpr, "%s.counts[%d]" % (jpath, k), allowed_params)
                            if val is None:
                                sp_ok = False
                            else:
                                clean_counts.append(val)
                        if sp_ok:
                            sentry["counts"] = clean_counts
                    if "speed" in sp and sp["speed"] is not None:
                        sspeed = _check_expr_field(errors, sp["speed"], jpath + ".speed", allowed_params)
                        if sspeed is None:
                            sp_ok = False
                        else:
                            sentry["speed"] = sspeed
                    if sp_ok:
                        norm_species.append(sentry)
                if norm_species:
                    norm["species"] = norm_species
        if "flux" in elem and elem["flux"] is not None:
            flux = elem["flux"]
            fxpath = path + ".flux"
            if not _is_object(flux):
                _err(errors, "INVALID_TYPE", fxpath, "flux must be an object")
            else:
                for key in flux.keys():
                    if key not in ("expr", "label"):
                        _err(errors, "EXTRA_FIELD", fxpath + "." + str(key), "unknown field: %s" % key)
                flux_ok = True
                fxentry = {}
                if "expr" not in flux:
                    _err(errors, "MISSING_FIELD", fxpath + ".expr", "missing field: expr")
                    flux_ok = False
                else:
                    fxexpr = _check_expr_field(errors, flux["expr"], fxpath + ".expr", allowed_params)
                    if fxexpr is None:
                        flux_ok = False
                    else:
                        fxentry["expr"] = fxexpr
                if "label" in flux and flux["label"] is not None:
                    fxlabel = _check_short_text(errors, flux["label"], fxpath, "label", LIMITS["max_flux_label"], "LABEL_TOO_LONG")
                    if fxlabel is None:
                        flux_ok = False
                    else:
                        fxentry["label"] = fxlabel
                if flux_ok:
                    norm["flux"] = fxentry

    elif kind == "stage":
        width = 360.0
        if "width" in elem and elem["width"] is not None:
            if not _is_number(elem["width"]):
                _err(errors, "INVALID_TYPE", path + ".width", "width must be a finite number")
            elif elem["width"] < 120.0 or elem["width"] > 560.0:
                _err(errors, "BAD_RANGE", path + ".width", "width must be between 120 and 560")
            else:
                width = float(elem["width"])
        height = 220.0
        if "height" in elem and elem["height"] is not None:
            if not _is_number(elem["height"]):
                _err(errors, "INVALID_TYPE", path + ".height", "height must be a finite number")
            elif elem["height"] < 80.0 or elem["height"] > 360.0:
                _err(errors, "BAD_RANGE", path + ".height", "height must be between 80 and 360")
            else:
                height = float(elem["height"])
        norm["width"] = width
        norm["height"] = height
        if "objects" not in elem:
            _err(errors, "MISSING_FIELD", path + ".objects", "missing field: objects")
        else:
            objects = elem["objects"]
            opath = path + ".objects"
            if not _is_array(objects):
                _err(errors, "INVALID_TYPE", opath, "objects must be an array")
            elif len(objects) < 1 or len(objects) > LIMITS["max_stage_objects"]:
                _err(errors, "BAD_RANGE", opath, "objects must have 1..%d items" % LIMITS["max_stage_objects"])
            else:
                seen_earlier_ids = set()
                all_stage_ids = set()
                pending_to = []
                norm_objects = []
                for j, obj in enumerate(objects):
                    jpath = "%s[%d]" % (opath, j)
                    if not _is_object(obj):
                        _err(errors, "INVALID_TYPE", jpath, "stage object must be an object")
                        continue
                    for key in obj.keys():
                        if key not in _STAGE_OBJ_KEYS:
                            _err(errors, "EXTRA_FIELD", jpath + "." + str(key), "unknown field: %s" % key)
                    obj_ok = True
                    oentry = {}
                    oid = None
                    if "id" not in obj:
                        _err(errors, "MISSING_FIELD", jpath + ".id", "missing field: id")
                        obj_ok = False
                    else:
                        oid = _check_id(errors, obj["id"], jpath)
                        if oid is None:
                            obj_ok = False
                        elif oid in all_stage_ids:
                            _err(errors, "DUPLICATE_ID", jpath + ".id", "duplicate stage object id: %s" % oid)
                            obj_ok = False
                        else:
                            oentry["id"] = oid
                    if "kind" not in obj:
                        _err(errors, "MISSING_FIELD", jpath + ".kind", "missing field: kind")
                        obj_ok = False
                    elif not _is_string(obj["kind"]) or obj["kind"] not in STAGE_KINDS:
                        _err(errors, "INVALID_VALUE", jpath + ".kind",
                             "kind must be one of %s" % ", ".join(STAGE_KINDS))
                        obj_ok = False
                    else:
                        oentry["kind"] = obj["kind"]
                    for field in _STAGE_NUMERIC_OR_EXPR:
                        if field in obj and obj[field] is not None:
                            val = obj[field]
                            if _is_number(val):
                                oentry[field] = float(val)
                            elif _is_string(val):
                                compiled = _check_expr_field(errors, val, jpath + "." + field, allowed_params)
                                if compiled is None:
                                    obj_ok = False
                                else:
                                    oentry[field] = compiled
                            else:
                                _err(errors, "INVALID_TYPE", jpath + "." + field,
                                     "%s must be a finite number or expression string" % field)
                                obj_ok = False
                    for dim_field in _STAGE_POS_DIM:
                        if dim_field in obj and obj[dim_field] is not None:
                            val = obj[dim_field]
                            if not _is_number(val):
                                _err(errors, "INVALID_TYPE", jpath + "." + dim_field,
                                     "%s must be a finite number" % dim_field)
                                obj_ok = False
                            elif val <= 0.0 or val > LIMITS["max_stage_dim"]:
                                _err(errors, "BAD_RANGE", jpath + "." + dim_field,
                                     "%s must be > 0 and <= %d" % (dim_field, LIMITS["max_stage_dim"]))
                                obj_ok = False
                            else:
                                oentry[dim_field] = float(val)
                    if "attach" in obj and obj["attach"] is not None:
                        attach = obj["attach"]
                        if not _is_string(attach):
                            _err(errors, "INVALID_TYPE", jpath + ".attach", "attach must be a string")
                            obj_ok = False
                        else:
                            am = _ANCHOR_REF_RE.fullmatch(attach)
                            if not am:
                                _err(errors, "INVALID_VALUE", jpath + ".attach",
                                     "attach must match objId.anchor")
                                obj_ok = False
                            elif am.group(1) not in seen_earlier_ids:
                                _err(errors, "UNKNOWN_REF", jpath + ".attach",
                                     "attach must reference an earlier object: %s" % am.group(1))
                                obj_ok = False
                            else:
                                oentry["attach"] = attach
                    if "to" in obj and obj["to"] is not None:
                        to_ref = obj["to"]
                        if not _is_string(to_ref):
                            _err(errors, "INVALID_TYPE", jpath + ".to", "to must be a string")
                            obj_ok = False
                        else:
                            tm = _ANCHOR_REF_RE.fullmatch(to_ref)
                            if not tm:
                                _err(errors, "INVALID_VALUE", jpath + ".to",
                                     "to must match objId.anchor")
                                obj_ok = False
                            else:
                                pending_to.append((jpath + ".to", tm.group(1)))
                                oentry["to"] = to_ref
                    if "tone" in obj and obj["tone"] is not None:
                        otone = _check_tone(errors, obj["tone"], jpath)
                        if otone is None:
                            obj_ok = False
                        else:
                            oentry["tone"] = otone
                    if "style" in obj and obj["style"] is not None:
                        if not _is_string(obj["style"]) or obj["style"] not in CURVE_STYLES:
                            _err(errors, "INVALID_VALUE", jpath + ".style", "style must be solid or dashed")
                            obj_ok = False
                        else:
                            oentry["style"] = obj["style"]
                    if "label" in obj and obj["label"] is not None:
                        olabel = _check_short_text(errors, obj["label"], jpath, "label", LIMITS["max_stage_label"], "LABEL_TOO_LONG")
                        if olabel is None:
                            obj_ok = False
                        else:
                            oentry["label"] = olabel
                    if "when" in obj and obj["when"] is not None:
                        owhen = _check_expr_field(errors, obj["when"], jpath + ".when", allowed_params)
                        if owhen is None:
                            obj_ok = False
                        else:
                            oentry["when"] = owhen
                    if oid is not None and oid not in all_stage_ids:
                        seen_earlier_ids.add(oid)
                        all_stage_ids.add(oid)
                    if obj_ok:
                        norm_objects.append(oentry)
                for to_path, to_target in pending_to:
                    if to_target not in all_stage_ids:
                        _err(errors, "UNKNOWN_REF", to_path, "unknown stage object: %s" % to_target)
                if norm_objects:
                    norm["objects"] = norm_objects

    elif kind == "storyboard":
        layout = "split"
        if "layout" in elem and elem["layout"] is not None:
            if not _is_string(elem["layout"]) or elem["layout"] not in STORYBOARD_LAYOUTS:
                _err(errors, "INVALID_VALUE", path + ".layout",
                     "layout must be one of %s" % ", ".join(STORYBOARD_LAYOUTS))
            else:
                layout = elem["layout"]
        norm["layout"] = layout
        if "panels" not in elem:
            _err(errors, "MISSING_FIELD", path + ".panels", "missing field: panels")
        else:
            panels = elem["panels"]
            ppath = path + ".panels"
            if not _is_array(panels):
                _err(errors, "INVALID_TYPE", ppath, "panels must be an array")
            elif len(panels) < LIMITS["min_panels"] or len(panels) > LIMITS["max_panels"]:
                _err(errors, "BAD_RANGE", ppath,
                     "panels must have %d..%d items" % (LIMITS["min_panels"], LIMITS["max_panels"]))
            else:
                seen_panel_ids = set()
                norm_panels = []
                for j, panel in enumerate(panels):
                    jpath = "%s[%d]" % (ppath, j)
                    if not _is_object(panel):
                        _err(errors, "INVALID_TYPE", jpath, "panel must be an object")
                        continue
                    for key in panel.keys():
                        if key not in ("id", "title", "actor", "icon", "tone", "speech", "quote", "date", "status", "when"):
                            _err(errors, "EXTRA_FIELD", jpath + "." + str(key), "unknown field: %s" % key)
                    panel_ok = True
                    pentry = {}
                    if "id" not in panel:
                        _err(errors, "MISSING_FIELD", jpath + ".id", "missing field: id")
                        panel_ok = False
                    else:
                        pid = _check_id(errors, panel["id"], jpath)
                        if pid is None:
                            panel_ok = False
                        elif pid in seen_panel_ids:
                            _err(errors, "DUPLICATE_ID", jpath + ".id", "duplicate panel id: %s" % pid)
                            panel_ok = False
                        else:
                            seen_panel_ids.add(pid)
                            pentry["id"] = pid
                    if "title" not in panel:
                        _err(errors, "MISSING_FIELD", jpath + ".title", "missing field: title")
                        panel_ok = False
                    else:
                        ptitle = _check_short_text(errors, panel["title"], jpath, "title", LIMITS["max_panel_title"], "LABEL_TOO_LONG")
                        if ptitle is None:
                            panel_ok = False
                        else:
                            pentry["title"] = ptitle
                    if "actor" in panel and panel["actor"] is not None:
                        pactor = _check_short_text(errors, panel["actor"], jpath, "actor", LIMITS["max_sublabel"], "LABEL_TOO_LONG")
                        if pactor is None:
                            panel_ok = False
                        else:
                            pentry["actor"] = pactor
                    if "icon" in panel and panel["icon"] is not None:
                        if not _is_string(panel["icon"]) or panel["icon"] not in NODE_ICONS:
                            _err(errors, "INVALID_VALUE", jpath + ".icon",
                                 "icon must be one of %s" % ", ".join(NODE_ICONS))
                            panel_ok = False
                        else:
                            pentry["icon"] = panel["icon"]
                    if "tone" in panel and panel["tone"] is not None:
                        ptone = _check_tone(errors, panel["tone"], jpath)
                        if ptone is None:
                            panel_ok = False
                        else:
                            pentry["tone"] = ptone
                    if "speech" in panel and panel["speech"] is not None:
                        pspeech = _check_short_text(errors, panel["speech"], jpath, "speech", LIMITS["max_panel_speech"], "TEXT_TOO_LONG")
                        if pspeech is None:
                            panel_ok = False
                        else:
                            pentry["speech"] = pspeech
                    if "quote" in panel and panel["quote"] is not None:
                        pquote = _check_short_text(errors, panel["quote"], jpath, "quote", LIMITS["max_panel_quote"], "TEXT_TOO_LONG")
                        if pquote is None:
                            panel_ok = False
                        else:
                            pentry["quote"] = pquote
                    if "date" in panel and panel["date"] is not None:
                        pdate = _check_short_text(errors, panel["date"], jpath, "date", LIMITS["max_panel_date"], "LABEL_TOO_LONG")
                        if pdate is None:
                            panel_ok = False
                        else:
                            pentry["date"] = pdate
                    if "status" in panel and panel["status"] is not None:
                        if not _is_string(panel["status"]) or panel["status"] not in STORYBOARD_STATUSES:
                            _err(errors, "INVALID_VALUE", jpath + ".status",
                                 "status must be one of %s" % ", ".join(STORYBOARD_STATUSES))
                            panel_ok = False
                        else:
                            pentry["status"] = panel["status"]
                    if "when" in panel and panel["when"] is not None:
                        pwhen = _check_expr_field(errors, panel["when"], jpath + ".when", allowed_params)
                        if pwhen is None:
                            panel_ok = False
                        else:
                            pentry["when"] = pwhen
                    if panel_ok:
                        norm_panels.append(pentry)
                if norm_panels:
                    norm["panels"] = norm_panels

    elif kind == "artwork":
        width = 400.0
        if "width" in elem and elem["width"] is not None:
            if not _is_number(elem["width"]):
                _err(errors, "INVALID_TYPE", path + ".width", "width must be a finite number")
            elif elem["width"] < 120.0 or elem["width"] > 560.0:
                _err(errors, "BAD_RANGE", path + ".width", "width must be between 120 and 560")
            else:
                width = float(elem["width"])
        height = 280.0
        if "height" in elem and elem["height"] is not None:
            if not _is_number(elem["height"]):
                _err(errors, "INVALID_TYPE", path + ".height", "height must be a finite number")
            elif elem["height"] < 80.0 or elem["height"] > 400.0:
                _err(errors, "BAD_RANGE", path + ".height", "height must be between 80 and 400")
            else:
                height = float(elem["height"])
        bg = "none"
        if "bg" in elem and elem["bg"] is not None:
            if not _is_string(elem["bg"]):
                _err(errors, "INVALID_TYPE", path + ".bg", "bg must be a string")
            elif elem["bg"] not in ARTWORK_BGS and not _HEX_COLOR_RE.fullmatch(elem["bg"]):
                _err(errors, "INVALID_VALUE", path + ".bg",
                     "bg must be one of %s or a #RGB/#RRGGBB hex color" % ", ".join(ARTWORK_BGS))
            else:
                bg = elem["bg"]
        norm["width"] = width
        norm["height"] = height
        norm["bg"] = bg
        seen_region_ids = _validate_regions_and_flows(errors, elem, norm, path, allowed_params)
        if "shapes" not in elem:
            _err(errors, "MISSING_FIELD", path + ".shapes", "missing field: shapes")
        else:
            shapes = elem["shapes"]
            spath = path + ".shapes"
            if not _is_array(shapes):
                _err(errors, "INVALID_TYPE", spath, "shapes must be an array")
            elif len(shapes) < 1 or len(shapes) > LIMITS["max_artwork_shapes"]:
                _err(errors, "BAD_RANGE", spath,
                     "shapes must have 1..%d items" % LIMITS["max_artwork_shapes"])
            else:
                seen_shape_ids = set()
                pending_regions = []
                norm_shapes = []

                def _check_art_coord(val, cpath, lo, hi, label):
                    if not _is_number(val):
                        _err(errors, "INVALID_TYPE", cpath, "%s must be a finite number" % label)
                        return None
                    if val < lo or val > hi:
                        _err(errors, "BAD_RANGE", cpath, "%s must be between %s and %s" % (label, lo, hi))
                        return None
                    return float(val)

                def _check_art_pos_dim(val, dpath, label):
                    if not _is_number(val):
                        _err(errors, "INVALID_TYPE", dpath, "%s must be a finite number" % label)
                        return None
                    if val <= 0.0 or val > 600.0:
                        _err(errors, "BAD_RANGE", dpath, "%s must be > 0 and <= 600" % label)
                        return None
                    return float(val)

                for j, shape in enumerate(shapes):
                    jpath = "%s[%d]" % (spath, j)
                    if not _is_object(shape):
                        _err(errors, "INVALID_TYPE", jpath, "shape must be an object")
                        continue
                    for key in shape.keys():
                        if key not in _ART_SHAPE_KEYS:
                            _err(errors, "EXTRA_FIELD", jpath + "." + str(key), "unknown field: %s" % key)
                    s_ok = True
                    sentry = {}
                    if "id" in shape and shape["id"] is not None:
                        sid = _check_id(errors, shape["id"], jpath)
                        if sid is None:
                            s_ok = False
                        elif sid in seen_shape_ids:
                            _err(errors, "DUPLICATE_ID", jpath + ".id", "duplicate shape id: %s" % sid)
                            s_ok = False
                        else:
                            seen_shape_ids.add(sid)
                            sentry["id"] = sid
                    skind = shape.get("kind")
                    if "kind" not in shape:
                        _err(errors, "MISSING_FIELD", jpath + ".kind", "missing field: kind")
                        s_ok = False
                        skind = None
                    elif not _is_string(skind) or skind not in ARTWORK_SHAPE_KINDS:
                        _err(errors, "INVALID_VALUE", jpath + ".kind",
                             "kind must be one of %s" % ", ".join(ARTWORK_SHAPE_KINDS))
                        s_ok = False
                        skind = None
                    else:
                        sentry["kind"] = skind
                    if "region" in shape and shape["region"] is not None:
                        if not _is_string(shape["region"]):
                            _err(errors, "INVALID_TYPE", jpath + ".region", "region must be a string")
                            s_ok = False
                        else:
                            pending_regions.append((jpath + ".region", shape["region"]))
                            sentry["region"] = shape["region"]
                    if skind == "path":
                        if "d" not in shape:
                            _err(errors, "MISSING_FIELD", jpath + ".d", "missing field: d")
                            s_ok = False
                        else:
                            dok, dmsg = _validate_art_path_d(shape["d"])
                            if not dok:
                                _err(errors, "INVALID_PATH", jpath + ".d", dmsg)
                                s_ok = False
                            else:
                                sentry["d"] = shape["d"].strip()
                    elif skind in ("polygon", "polyline"):
                        if "points" not in shape:
                            _err(errors, "MISSING_FIELD", jpath + ".points", "missing field: points")
                            s_ok = False
                        elif not _is_array(shape["points"]):
                            _err(errors, "INVALID_TYPE", jpath + ".points", "points must be an array")
                            s_ok = False
                        elif len(shape["points"]) < 2 or len(shape["points"]) > LIMITS["max_art_points"]:
                            _err(errors, "BAD_RANGE", jpath + ".points",
                                 "points must have 2..%d pairs" % LIMITS["max_art_points"])
                            s_ok = False
                        else:
                            clean_pts = []
                            for pi, pt in enumerate(shape["points"]):
                                ppath = "%s.points[%d]" % (jpath, pi)
                                if not _is_array(pt) or len(pt) != 2:
                                    _err(errors, "INVALID_VALUE", ppath, "each point must be a [x, y] pair")
                                    s_ok = False
                                    continue
                                px = _check_art_coord(pt[0], ppath + "[0]", -200, 800, "x")
                                py = _check_art_coord(pt[1], ppath + "[1]", -200, 600, "y")
                                if px is None or py is None:
                                    s_ok = False
                                else:
                                    clean_pts.append([px, py])
                            if len(clean_pts) == len(shape["points"]):
                                sentry["points"] = clean_pts
                    elif skind == "rect":
                        for f, lo, hi in (("x", -200, 800), ("y", -200, 600)):
                            if f not in shape:
                                _err(errors, "MISSING_FIELD", jpath + "." + f, "missing field: %s" % f)
                                s_ok = False
                            else:
                                cv = _check_art_coord(shape[f], jpath + "." + f, lo, hi, f)
                                if cv is None:
                                    s_ok = False
                                else:
                                    sentry[f] = cv
                        for f in ("w", "h"):
                            if f not in shape:
                                _err(errors, "MISSING_FIELD", jpath + "." + f, "missing field: %s" % f)
                                s_ok = False
                            else:
                                dv = _check_art_pos_dim(shape[f], jpath + "." + f, f)
                                if dv is None:
                                    s_ok = False
                                else:
                                    sentry[f] = dv
                        if "rx" in shape and shape["rx"] is not None:
                            rv = _check_art_coord(shape["rx"], jpath + ".rx", 0, 100, "rx")
                            if rv is None:
                                s_ok = False
                            else:
                                sentry["rx"] = rv
                    elif skind == "circle":
                        for f, lo, hi in (("cx", -200, 800), ("cy", -200, 600)):
                            if f not in shape:
                                _err(errors, "MISSING_FIELD", jpath + "." + f, "missing field: %s" % f)
                                s_ok = False
                            else:
                                cv = _check_art_coord(shape[f], jpath + "." + f, lo, hi, f)
                                if cv is None:
                                    s_ok = False
                                else:
                                    sentry[f] = cv
                        if "r" not in shape:
                            _err(errors, "MISSING_FIELD", jpath + ".r", "missing field: r")
                            s_ok = False
                        else:
                            rv = _check_art_pos_dim(shape["r"], jpath + ".r", "r")
                            if rv is None:
                                s_ok = False
                            else:
                                sentry["r"] = rv
                    elif skind == "ellipse":
                        for f, lo, hi in (("cx", -200, 800), ("cy", -200, 600)):
                            if f not in shape:
                                _err(errors, "MISSING_FIELD", jpath + "." + f, "missing field: %s" % f)
                                s_ok = False
                            else:
                                cv = _check_art_coord(shape[f], jpath + "." + f, lo, hi, f)
                                if cv is None:
                                    s_ok = False
                                else:
                                    sentry[f] = cv
                        for f in ("rx", "ry"):
                            if f not in shape:
                                _err(errors, "MISSING_FIELD", jpath + "." + f, "missing field: %s" % f)
                                s_ok = False
                            else:
                                dv = _check_art_pos_dim(shape[f], jpath + "." + f, f)
                                if dv is None:
                                    s_ok = False
                                else:
                                    sentry[f] = dv
                    elif skind == "line":
                        for f, lo, hi in (("x1", -200, 800), ("y1", -200, 600), ("x2", -200, 800), ("y2", -200, 600)):
                            if f not in shape:
                                _err(errors, "MISSING_FIELD", jpath + "." + f, "missing field: %s" % f)
                                s_ok = False
                            else:
                                cv = _check_art_coord(shape[f], jpath + "." + f, lo, hi, f)
                                if cv is None:
                                    s_ok = False
                                else:
                                    sentry[f] = cv
                    elif skind == "text":
                        for f, lo, hi in (("x", -200, 800), ("y", -200, 600)):
                            if f not in shape:
                                _err(errors, "MISSING_FIELD", jpath + "." + f, "missing field: %s" % f)
                                s_ok = False
                            else:
                                cv = _check_art_coord(shape[f], jpath + "." + f, lo, hi, f)
                                if cv is None:
                                    s_ok = False
                                else:
                                    sentry[f] = cv
                        if "text" not in shape:
                            _err(errors, "MISSING_FIELD", jpath + ".text", "missing field: text")
                            s_ok = False
                        else:
                            tv = _check_short_text(errors, shape["text"], jpath, "text", LIMITS["max_art_text"], "LABEL_TOO_LONG")
                            if tv is None:
                                s_ok = False
                            else:
                                sentry["text"] = tv
                        if "size" in shape and shape["size"] is not None:
                            sv = _check_art_coord(shape["size"], jpath + ".size", 8, 28, "size")
                            if sv is None:
                                s_ok = False
                            else:
                                sentry["size"] = sv
                        if "anchor" in shape and shape["anchor"] is not None:
                            if not _is_string(shape["anchor"]) or shape["anchor"] not in ARTWORK_ANCHORS:
                                _err(errors, "INVALID_VALUE", jpath + ".anchor",
                                     "anchor must be one of %s" % ", ".join(ARTWORK_ANCHORS))
                                s_ok = False
                            else:
                                sentry["anchor"] = shape["anchor"]
                    for paint_field in ("fill", "stroke"):
                        if paint_field in shape and shape[paint_field] is not None:
                            pval, pok = _check_art_paint(errors, shape[paint_field], jpath + "." + paint_field)
                            if not pok:
                                s_ok = False
                            else:
                                sentry[paint_field] = pval
                    if "stroke_width" in shape and shape["stroke_width"] is not None:
                        sw = _check_art_coord(shape["stroke_width"], jpath + ".stroke_width", 0.5, 12, "stroke_width")
                        if sw is None:
                            s_ok = False
                        else:
                            sentry["stroke_width"] = sw
                    if "dash" in shape and shape["dash"] is not None:
                        if not _is_string(shape["dash"]) or shape["dash"] not in ARTWORK_DASHES:
                            _err(errors, "INVALID_VALUE", jpath + ".dash",
                                 "dash must be one of %s" % ", ".join(ARTWORK_DASHES))
                            s_ok = False
                        else:
                            sentry["dash"] = shape["dash"]
                    if "opacity" in shape and shape["opacity"] is not None:
                        oval = shape["opacity"]
                        if _is_number(oval):
                            ov = _check_art_coord(oval, jpath + ".opacity", 0, 1, "opacity")
                            if ov is None:
                                s_ok = False
                            else:
                                sentry["opacity"] = ov
                        elif _is_string(oval):
                            compiled = _check_expr_field(errors, oval, jpath + ".opacity", allowed_params)
                            if compiled is None:
                                s_ok = False
                            else:
                                sentry["opacity"] = compiled
                        else:
                            _err(errors, "INVALID_TYPE", jpath + ".opacity",
                                 "opacity must be a finite number or expression string")
                            s_ok = False
                    for tf in _ART_TRANSFORMS:
                        if tf in shape and shape[tf] is not None:
                            tval = shape[tf]
                            if _is_number(tval):
                                sentry[tf] = float(tval)
                            elif _is_string(tval):
                                compiled = _check_expr_field(errors, tval, jpath + "." + tf, allowed_params)
                                if compiled is None:
                                    s_ok = False
                                else:
                                    sentry[tf] = compiled
                            else:
                                _err(errors, "INVALID_TYPE", jpath + "." + tf,
                                     "%s must be a finite number or expression string" % tf)
                                s_ok = False
                    if "when" in shape and shape["when"] is not None:
                        swhen = _check_expr_field(errors, shape["when"], jpath + ".when", allowed_params)
                        if swhen is None:
                            s_ok = False
                        else:
                            sentry["when"] = swhen
                    if s_ok:
                        norm_shapes.append(sentry)
                for reg_path, reg_ref in pending_regions:
                    if reg_ref not in seen_region_ids:
                        _err(errors, "UNKNOWN_REF", reg_path, "unknown region: %s" % reg_ref)
                if norm_shapes:
                    norm["shapes"] = norm_shapes

    if "when" in elem and when_ast is not None:
        norm["when"] = elem["when"]
    if "tone" in elem and elem.get("tone") is not None and _is_integer_number(elem.get("tone")):
        norm["tone"] = int(elem["tone"])
    return norm


def _validate_interaction(errors, inter, path, seen_element_ids, all_element_ids, declared_params, pending, require_complete):
    """Validate one interaction. Returns normalized interaction or None."""
    if not _is_object(inter):
        _err(errors, "INVALID_TYPE", path, "interaction must be an object")
        return None
    kind = inter.get("kind")
    if not _is_string(kind) or kind not in INTERACTION_KINDS:
        _err(errors, "UNKNOWN_INTERACTION", path + ".kind", "unknown interaction kind: %s" % kind)
        return None
    keys = _INTERACTION_KEYS
    for key in inter.keys():
        if key not in keys and key not in ("options", "steps", "param", "min", "max", "step", "start", "unit", "input", "readouts"):
            _err(errors, "EXTRA_FIELD", path + "." + str(key), "unknown field: %s" % key)
    inter_id = _check_id(errors, inter.get("id"), path)
    if inter_id is None:
        return None
    prompt = _check_short_text(errors, inter.get("prompt"), path, "prompt", LIMITS["max_prompt"], "PROMPT_TOO_LONG")
    if prompt is None:
        return None
    norm = {"kind": kind, "id": inter_id, "prompt": prompt}

    def _effect_items(items, ipath, limit, empty_code, too_many_code, label_limit=LIMITS["max_label"]):
        if not _is_array(items) or not items:
            _err(errors, empty_code, ipath, "%s must be a non-empty array" % ipath)
            return None
        if len(items) > LIMITS[limit]:
            _err(errors, too_many_code, ipath, "%s exceeds %d items" % (ipath, LIMITS[limit]))
            return None
        clean = []
        for j, item in enumerate(items):
            jpath = "%s[%d]" % (ipath, j)
            if not _is_object(item):
                _err(errors, "INVALID_TYPE", jpath, "entry must be an object")
                continue
            for key in item.keys():
                if key not in _OPTION_KEYS:
                    _err(errors, "EXTRA_FIELD", jpath + "." + str(key), "unknown field: %s" % key)
            label = _check_short_text(errors, item.get("label"), jpath, "label", label_limit, "LABEL_TOO_LONG")
            if label is None:
                continue
            entry = {"label": label}
            if "value" in item and item["value"] is not None:
                if _is_number(item["value"]) or _is_string(item["value"]):
                    entry["value"] = item["value"]
            _check_effect_lists(errors, item, jpath, seen_element_ids, all_element_ids, pending, require_complete)
            for field in ("reveal", "highlight", "hide", "set"):
                if field in item and item[field] is not None:
                    entry[field] = item[field]
            clean.append(entry)
        return clean

    if kind in ("select",):
        options = _effect_items(inter.get("options"), path + ".options", "max_options", "EMPTY_OPTIONS", "TOO_MANY_OPTIONS")
        if options is None:
            return None
        if not any("value" in o for o in options):
            _err(errors, "INVALID_VALUE", path + ".options", "select options need values")
            return None
        norm["options"] = options
    elif kind == "step":
        steps = _effect_items(inter.get("steps"), path + ".steps", "max_steps", "EMPTY_STEPS", "TOO_MANY_STEPS", label_limit=LIMITS["max_label"])
        if steps is None:
            return None
        norm["steps"] = steps
    elif kind in ("drag", "value"):
        param = inter.get("param")
        if not _is_string(param) or not _ID_RE.fullmatch(param):
            _err(errors, "INVALID_ID", path + ".param", "param must be a valid id: %s" % param)
            return None
        norm["param"] = param
        declared_params.add(param)
        if kind == "drag":
            lo = inter.get("min")
            hi = inter.get("max")
            step = inter.get("step")
            if not _is_number(lo) or not _is_number(hi) or lo >= hi:
                _err(errors, "BAD_RANGE", path, "drag requires min < max")
                return None
            if not _is_number(step) or step <= 0.0:
                _err(errors, "BAD_STEP", path + ".step", "drag step must be > 0")
                return None
            norm["min"] = float(lo)
            norm["max"] = float(hi)
            norm["step"] = float(step)
            if "start" in inter and inter["start"] is not None:
                start = inter["start"]
                if not _is_number(start) or start < lo or start > hi:
                    _err(errors, "BAD_RANGE", path + ".start", "drag start must be a number within min..max")
                    return None
                norm["start"] = float(start)
            if "unit" in inter and _is_string(inter["unit"]) and inter["unit"].strip():
                unit = _check_short_text(errors, inter["unit"], path, "unit", 8, "INVALID_VALUE", allow_empty=True)
                if unit is not None:
                    norm["unit"] = unit
        else:  # value
            options = inter.get("options")
            input_spec = inter.get("input")
            if options is not None:
                if not _is_array(options) or not options:
                    _err(errors, "EMPTY_OPTIONS", path + ".options", "value options must be a non-empty array")
                    return None
                if len(options) > LIMITS["max_options"]:
                    _err(errors, "TOO_MANY_OPTIONS", path + ".options", "options exceeds %d items" % LIMITS["max_options"])
                clean = []
                for j, opt in enumerate(options):
                    jpath = "%s.options[%d]" % (path, j)
                    if _is_object(opt):
                        for key in opt.keys():
                            if key not in ("value", "label"):
                                _err(errors, "EXTRA_FIELD", jpath + "." + str(key), "unknown field: %s" % key)
                        value = opt.get("value")
                        label = opt.get("label")
                        if not _is_number(value):
                            _err(errors, "INVALID_TYPE", jpath + ".value", "value option values must be numbers")
                            continue
                        if not _is_string(label) or not label.strip() or len(label) > LIMITS["max_label"]:
                            _err(errors, "LABEL_TOO_LONG", jpath + ".label", "value option labels must be non-empty strings up to %d characters" % LIMITS["max_label"])
                            continue
                        clean.append({"value": float(value), "label": label})
                    elif _is_number(opt):
                        clean.append({"value": float(opt), "label": _format_number(float(opt))})
                    else:
                        _err(errors, "INVALID_TYPE", jpath, "option must be a number or object")
                if not clean:
                    return None
                norm["options"] = clean
            elif _is_object(input_spec):
                for key in input_spec.keys():
                    if key not in ("min", "max", "step"):
                        _err(errors, "EXTRA_FIELD", path + ".input." + str(key), "unknown field: %s" % key)
                lo = input_spec.get("min")
                hi = input_spec.get("max")
                step = input_spec.get("step", 1)
                if not _is_number(lo) or not _is_number(hi) or lo >= hi:
                    _err(errors, "BAD_RANGE", path + ".input", "value input requires min < max")
                    return None
                if not _is_number(step) or step <= 0.0:
                    _err(errors, "BAD_STEP", path + ".input.step", "value input step must be > 0")
                    return None
                norm["input"] = {"min": float(lo), "max": float(hi), "step": float(step)}
            else:
                _err(errors, "INVALID_VALUE", path, "value interaction needs options or input")
                return None

    if "readouts" in inter and inter["readouts"] is not None:
        readouts = inter["readouts"]
        rpath = path + ".readouts"
        if not _is_array(readouts):
            _err(errors, "INVALID_TYPE", rpath, "readouts must be an array")
            return None
        if len(readouts) > LIMITS["max_readouts"]:
            _err(errors, "TOO_MANY_READOUTS", rpath, "readouts exceeds %d items" % LIMITS["max_readouts"])
            return None
        clean = []
        for j, readout in enumerate(readouts):
            jpath = "%s[%d]" % (rpath, j)
            if not _is_object(readout):
                _err(errors, "INVALID_TYPE", jpath, "readout must be an object")
                continue
            for key in readout.keys():
                if key not in _READOUT_KEYS:
                    _err(errors, "EXTRA_FIELD", jpath + "." + str(key), "unknown field: %s" % key)
            label = _check_short_text(errors, readout.get("label"), jpath, "label", LIMITS["max_sublabel"], "LABEL_TOO_LONG")
            if label is None:
                continue
            res = compile_expr(readout.get("expr"), declared_params)
            if not res["ok"]:
                for item in res["errors"]:
                    code = "UNKNOWN_PARAM" if item["code"] == "UNKNOWN_PARAM" else "INVALID_EXPR"
                    _err(errors, code, jpath + ".expr", item["message"])
                continue
            clean.append({"label": label, "expr": readout["expr"]})
        if clean:
            norm["readouts"] = clean
    return norm


def _format_number(value):
    text = ("%.4f" % float(value)).rstrip("0").rstrip(".")
    return text if text not in ("", "-") else "0"


def _validate_lesson(lesson, source_ids=None, verified_crop=False, require_complete=False):
    errors = []
    pending = []
    if not _is_object(lesson):
        _err(errors, "INVALID_ROOT", "$", "lesson must be an object")
        return {"ok": False, "errors": errors, "lesson": None, "complete": False, "pending_refs": pending}

    source_set = None if source_ids is None else set(source_ids)
    for key in lesson.keys():
        if key not in _LESSON_KEYS:
            _err(errors, "EXTRA_FIELD", str(key), "unknown field: %s" % key)

    if "v" in lesson:
        if not _is_number(lesson["v"]) or float(lesson["v"]) != 2.0:
            _err(errors, "INVALID_VERSION", "v", "v must be 2")

    if "subject" in lesson:
        subject = _check_short_text(errors, lesson["subject"], "subject", "subject", LIMITS["max_subject"], "SUBJECT_TOO_LONG")
    else:
        subject = None
        if require_complete:
            _err(errors, "MISSING_FIELD", "subject", "missing field: subject")

    if "depth" in lesson and lesson["depth"] is not None:
        if lesson["depth"] not in DEPTHS:
            _err(errors, "UNKNOWN_DEPTH", "depth", "depth must be one of %s" % ", ".join(DEPTHS))

    if "anchor" in lesson and lesson["anchor"] is not None:
        anchor = lesson["anchor"]
        if not _is_string(anchor):
            _err(errors, "INVALID_TYPE", "anchor", "anchor must be a string")
        elif anchor == "selection":
            if not verified_crop:
                _err(errors, "INVALID_VALUE", "anchor", 'anchor "selection" requires a verified crop')
        elif anchor != "":
            if source_set is not None and anchor not in source_set:
                _err(errors, "UNRESOLVED_SOURCE", "anchor", "unknown source: %s" % anchor)

    beats = lesson.get("beats")
    if not _is_array(beats):
        _err(errors, "INVALID_TYPE", "beats", "beats must be an array")
        beats = []
    else:
        if len(beats) > LIMITS["max_beats"]:
            _err(errors, "TOO_MANY_BEATS", "beats", "beats exceeds %d items" % LIMITS["max_beats"])
        if require_complete and not beats:
            _err(errors, "EMPTY_LESSON", "beats", "a lesson needs at least one beat")

    # Pass 1: collect every element id + declared params for cross-references.
    all_element_ids = set()
    declared_params = set()
    for beat in beats:
        if not _is_object(beat):
            continue
        for elem in beat.get("elements") or []:
            if _is_object(elem) and _is_string(elem.get("id")):
                all_element_ids.add(elem["id"])
            # A partition declares its own control parameter.
            if _is_object(elem) and elem.get("t") == "partition":
                groups = elem.get("groups")
                if _is_object(groups) and _is_string(groups.get("param")):
                    declared_params.add(groups["param"])
        inter = beat.get("interaction")
        if _is_object(inter) and _is_string(inter.get("param")):
            declared_params.add(inter["param"])
    # set-target params must be declared by some drag/value interaction.
    for beat in beats:
        if not _is_object(beat):
            continue
        inter = beat.get("interaction")
        if not _is_object(inter):
            continue
        items = inter.get("options") or inter.get("steps") or []
        if not _is_array(items):
            continue
        for item in items:
            if _is_object(item) and _is_object(item.get("set")):
                for key in item["set"].keys():
                    if key not in declared_params:
                        if require_complete:
                            _err(errors, "UNKNOWN_PARAM", "beats", "set target is not a declared param: %s" % key)
                        else:
                            pending.append({"path": "set." + str(key), "ref": key})

    seen_element_ids = set()
    seen_beat_ids = set()
    norm_beats = []
    for i, beat in enumerate(beats):
        bpath = "beats[%d]" % i
        if not _is_object(beat):
            _err(errors, "INVALID_TYPE", bpath, "beat must be an object")
            continue
        for key in beat.keys():
            if key not in _BEAT_KEYS:
                _err(errors, "EXTRA_FIELD", bpath + "." + str(key), "unknown field: %s" % key)
        beat_id = None
        if "id" not in beat:
            if require_complete:
                _err(errors, "MISSING_FIELD", bpath + ".id", "missing field: id")
        else:
            beat_id = _check_id(errors, beat["id"], bpath)
            if beat_id is not None:
                if beat_id in seen_beat_ids:
                    _err(errors, "DUPLICATE_ID", bpath + ".id", "duplicate beat id: %s" % beat_id)
                else:
                    seen_beat_ids.add(beat_id)
        caption = _check_short_text(errors, beat.get("caption"), bpath, "caption", LIMITS["max_caption"], "CAPTION_TOO_LONG") if "caption" in beat else None
        if "caption" not in beat and require_complete:
            _err(errors, "MISSING_FIELD", bpath + ".caption", "missing field: caption")
        basis = beat.get("basis")
        basis_ok = False
        if "basis" in beat:
            if not _is_string(basis):
                _err(errors, "INVALID_TYPE", bpath + ".basis", "basis must be a string")
            elif basis not in BASES:
                _err(errors, "UNKNOWN_BASIS", bpath + ".basis", "basis must be one of %s" % ", ".join(BASES))
            else:
                basis_ok = True
        elif require_complete:
            _err(errors, "MISSING_FIELD", bpath + ".basis", "missing field: basis")
        if "sources" in beat and beat["sources"] is not None:
            _check_sources(errors, beat["sources"], bpath, source_set)
        elements = beat.get("elements")
        norm_elements = []
        if elements is not None:
            if not _is_array(elements):
                _err(errors, "INVALID_TYPE", bpath + ".elements", "elements must be an array")
            else:
                if len(elements) > LIMITS["max_elements"]:
                    _err(errors, "TOO_MANY_ELEMENTS", bpath + ".elements", "elements exceeds %d items" % LIMITS["max_elements"])
                if not elements and require_complete:
                    _err(errors, "INVALID_VALUE", bpath + ".elements", "a beat needs at least one element")
                for j, elem in enumerate(elements):
                    norm_elem = _validate_element(
                        errors, elem, "%s.elements[%d]" % (bpath, j),
                        seen_element_ids, all_element_ids, pending, require_complete, declared_params,
                    )
                    if norm_elem is not None:
                        norm_elements.append(norm_elem)
        elif require_complete:
            _err(errors, "MISSING_FIELD", bpath + ".elements", "missing field: elements")
        # The preview beat (beats[0]) must be an independently useful drawing.
        if i == 0 and require_complete and not norm_elements:
            _err(errors, "INVALID_VALUE", bpath + ".elements", "the first beat must carry a visible element")
        norm_inter = None
        # One control per beat: a partition's groups ARE the control.
        has_partition = any(_is_object(e) and e.get("t") == "partition" for e in (elements or []))
        if has_partition and "interaction" in beat and beat["interaction"] is not None:
            _err(errors, "INVALID_VALUE", bpath + ".interaction",
                 "a beat with a partition must not declare another interaction")
        if "interaction" in beat and beat["interaction"] is not None:
            norm_inter = _validate_interaction(
                errors, beat["interaction"], bpath + ".interaction",
                seen_element_ids, all_element_ids, declared_params, pending, require_complete,
            )
        norm_predict = None
        if "predict" in beat and beat["predict"] is not None:
            norm_predict = _check_short_text(errors, beat["predict"], bpath, "predict", LIMITS["max_predict"], "TEXT_TOO_LONG")
        norm_aha = None
        if "aha" in beat and beat["aha"] is not None:
            aha = beat["aha"]
            apath = bpath + ".aha"
            if not _is_object(aha):
                _err(errors, "INVALID_TYPE", apath, "aha must be an object")
            else:
                for key in aha.keys():
                    if key not in ("when", "text"):
                        _err(errors, "EXTRA_FIELD", apath + "." + str(key), "unknown field: %s" % key)
                aha_when = None
                if "when" not in aha:
                    _err(errors, "MISSING_FIELD", apath + ".when", "missing field: when")
                else:
                    aha_when = _check_expr_field(errors, aha["when"], apath + ".when", declared_params)
                aha_text = None
                if "text" not in aha:
                    _err(errors, "MISSING_FIELD", apath + ".text", "missing field: text")
                else:
                    aha_text = _check_short_text(errors, aha["text"], apath, "text", LIMITS["max_aha"], "TEXT_TOO_LONG")
                if aha_when is not None and aha_text is not None:
                    norm_aha = {"when": aha_when, "text": aha_text}
        norm_caption_states = []
        if "caption_states" in beat and beat["caption_states"] is not None:
            cstates = beat["caption_states"]
            cspath_root = bpath + ".caption_states"
            if not _is_array(cstates):
                _err(errors, "INVALID_TYPE", cspath_root, "caption_states must be an array")
            elif len(cstates) < 1 or len(cstates) > LIMITS["max_caption_states"]:
                _err(errors, "INVALID_VALUE", cspath_root,
                     "caption_states must have 1..%d items" % LIMITS["max_caption_states"])
            else:
                for ci, st in enumerate(cstates):
                    cspath = "%s[%d]" % (cspath_root, ci)
                    if not _is_object(st):
                        _err(errors, "INVALID_TYPE", cspath, "caption state must be an object")
                        continue
                    for key in st.keys():
                        if key not in ("when", "text"):
                            _err(errors, "EXTRA_FIELD", cspath + "." + str(key), "unknown field: %s" % key)
                    st_ok = True
                    st_when = None
                    if "when" in st and st["when"] is not None:
                        st_when = _check_expr_field(errors, st["when"], cspath + ".when", declared_params)
                        if st_when is None:
                            st_ok = False
                    st_text = None
                    if "text" not in st:
                        _err(errors, "MISSING_FIELD", cspath + ".text", "missing field: text")
                        st_ok = False
                    else:
                        st_text = _check_short_text(errors, st["text"], cspath, "text", LIMITS["max_caption"], "CAPTION_TOO_LONG")
                        if st_text is None:
                            st_ok = False
                        elif not _validate_caption_template(errors, st_text, cspath + ".text", declared_params):
                            st_ok = False
                    if st_ok:
                        entry = {"text": st_text}
                        if st_when is not None:
                            entry["when"] = st_when
                        norm_caption_states.append(entry)
        norm_depth_tier = None
        if "depth_tier" in beat and beat["depth_tier"] is not None:
            if not _is_string(beat["depth_tier"]) or beat["depth_tier"] not in DEPTH_TIERS:
                _err(errors, "INVALID_VALUE", bpath + ".depth_tier",
                     "depth_tier must be one of %s" % ", ".join(DEPTH_TIERS))
            else:
                norm_depth_tier = beat["depth_tier"]
        norm_terms = []
        if "terms" in beat and beat["terms"] is not None:
            terms = beat["terms"]
            tpath = bpath + ".terms"
            if not _is_array(terms):
                _err(errors, "INVALID_TYPE", tpath, "terms must be an array")
            elif len(terms) > LIMITS["max_terms"]:
                _err(errors, "INVALID_VALUE", tpath, "terms exceeds %d items" % LIMITS["max_terms"])
            else:
                for j, term in enumerate(terms):
                    jpath = "%s[%d]" % (tpath, j)
                    if not _is_object(term):
                        _err(errors, "INVALID_TYPE", jpath, "term must be an object")
                        continue
                    for key in term.keys():
                        if key not in ("word", "tone"):
                            _err(errors, "EXTRA_FIELD", jpath + "." + str(key), "unknown field: %s" % key)
                    t_ok = True
                    tword = None
                    if "word" not in term:
                        _err(errors, "MISSING_FIELD", jpath + ".word", "missing field: word")
                        t_ok = False
                    else:
                        tword = _check_short_text(errors, term["word"], jpath, "word", LIMITS["max_term_word"], "LABEL_TOO_LONG")
                        if tword is None:
                            t_ok = False
                    ttone = None
                    if "tone" not in term:
                        _err(errors, "MISSING_FIELD", jpath + ".tone", "missing field: tone")
                        t_ok = False
                    else:
                        ttone = _check_tone(errors, term["tone"], jpath)
                        if ttone is None:
                            t_ok = False
                    if t_ok:
                        norm_terms.append({"word": tword, "tone": ttone})
        norm_beat = {}
        if beat_id is not None:
            norm_beat["id"] = beat_id
        if caption is not None:
            norm_beat["caption"] = caption
        if basis_ok:
            norm_beat["basis"] = basis
        if "sources" in beat and beat["sources"] is not None and _is_array(beat["sources"]):
            norm_beat["sources"] = list(beat["sources"])
        if norm_elements:
            norm_beat["elements"] = norm_elements
        if norm_inter is not None:
            norm_beat["interaction"] = norm_inter
        if norm_predict is not None:
            norm_beat["predict"] = norm_predict
        if norm_aha is not None:
            norm_beat["aha"] = norm_aha
        if norm_caption_states:
            norm_beat["caption_states"] = norm_caption_states
        if norm_depth_tier is not None:
            norm_beat["depth_tier"] = norm_depth_tier
        if norm_terms:
            norm_beat["terms"] = norm_terms
        norm_beats.append(norm_beat)

    norm_claims = []
    if "claims" in lesson and lesson["claims"] is not None:
        claims = lesson["claims"]
        if not _is_array(claims):
            _err(errors, "INVALID_TYPE", "claims", "claims must be an array")
        else:
            if len(claims) > LIMITS["max_claims"]:
                _err(errors, "TOO_MANY_CLAIMS", "claims", "claims exceeds %d items" % LIMITS["max_claims"])
            for j, claim in enumerate(claims):
                cpath = "claims[%d]" % j
                if not _is_object(claim):
                    _err(errors, "INVALID_TYPE", cpath, "claim must be an object")
                    continue
                for key in claim.keys():
                    if key not in _CLAIM_KEYS:
                        _err(errors, "EXTRA_FIELD", cpath + "." + str(key), "unknown field: %s" % key)
                beat_ref = claim.get("beat")
                if not _is_string(beat_ref) or not beat_ref.strip():
                    _err(errors, "INVALID_VALUE", cpath + ".beat", "claim needs a beat id")
                    continue
                if beat_ref not in seen_beat_ids:
                    if require_complete:
                        _err(errors, "UNKNOWN_REF", cpath + ".beat", "unknown beat: %s" % beat_ref)
                    else:
                        pending.append({"path": cpath + ".beat", "ref": beat_ref})
                text = _check_short_text(errors, claim.get("text"), cpath, "text", LIMITS["max_claim_text"], "CLAIM_TEXT_TOO_LONG")
                if text is None:
                    continue
                entry = {"beat": beat_ref, "text": text}
                if "basis" in claim and claim["basis"] is not None:
                    if claim["basis"] not in BASES:
                        _err(errors, "UNKNOWN_BASIS", cpath + ".basis", "basis must be one of %s" % ", ".join(BASES))
                    else:
                        entry["basis"] = claim["basis"]
                if "sources" in claim and claim["sources"] is not None:
                    _check_sources(errors, claim["sources"], cpath, source_set)
                    entry["sources"] = list(claim["sources"])
                norm_claims.append(entry)

    norm_expandable = []
    if "expandable" in lesson and lesson["expandable"] is not None:
        expandable = lesson["expandable"]
        if not _is_array(expandable):
            _err(errors, "INVALID_TYPE", "expandable", "expandable must be an array")
        else:
            if len(expandable) > LIMITS["max_expandable"]:
                _err(errors, "TOO_MANY_EXPANDABLE", "expandable", "expandable exceeds %d items" % LIMITS["max_expandable"])
            for j, topic in enumerate(expandable):
                if not _is_string(topic) or not topic.strip():
                    _err(errors, "INVALID_VALUE", "expandable[%d]" % j, "topics must be non-empty strings")
                elif len(topic) > LIMITS["max_topic"]:
                    _err(errors, "TOPIC_TOO_LONG", "expandable[%d]" % j, "topic exceeds %d characters" % LIMITS["max_topic"])
                else:
                    norm_expandable.append(topic)

    ok = len(errors) == 0
    if not ok:
        return {"ok": False, "errors": errors, "lesson": None, "complete": False, "pending_refs": pending}

    normalized = {"v": 2}
    if subject is not None:
        normalized["subject"] = subject
    if "depth" in lesson and lesson["depth"] is not None:
        normalized["depth"] = lesson["depth"]
    if "anchor" in lesson and lesson["anchor"] is not None:
        normalized["anchor"] = lesson["anchor"]
    if norm_beats:
        normalized["beats"] = norm_beats
    if norm_claims:
        normalized["claims"] = norm_claims
    if norm_expandable:
        normalized["expandable"] = norm_expandable
    complete = (
        isinstance(lesson.get("subject"), str)
        and lesson["subject"].strip() != ""
        and isinstance(lesson.get("beats"), list)
        and len(lesson["beats"]) > 0
        and all(
            _is_object(b)
            and _is_string(b.get("caption"))
            and b.get("caption").strip() != ""
            and b.get("basis") in BASES
            and isinstance(b.get("elements"), list)
            and len(b["elements"]) > 0
            and _is_string(b.get("id"))
            for b in lesson["beats"]
        )
    )
    return {"ok": True, "errors": errors, "lesson": normalized, "complete": complete, "pending_refs": pending}


def validate_lesson(lesson, source_ids=None, verified_crop=False):
    """Validate a complete lesson (all cross-references resolved)."""
    return _validate_lesson(lesson, source_ids=source_ids, verified_crop=verified_crop, require_complete=True)


def validate_lesson_prefix(lesson, source_ids=None, verified_crop=False):
    """Validate a streamed lesson prefix (closed beats checked, later refs deferred)."""
    return _validate_lesson(lesson, source_ids=source_ids, verified_crop=verified_crop, require_complete=False)


def validate_lesson_update(update, source_ids=None, verified_crop=False):
    """Validate a lesson_update SSE envelope (cumulative snapshot)."""
    errors = []
    if not _is_object(update):
        _err(errors, "INVALID_ROOT", "$", "lesson update must be an object")
        return {"ok": False, "errors": errors, "update": None}

    for key in update.keys():
        if key not in _UPDATE_KEYS:
            _err(errors, "EXTRA_FIELD", str(key), "unknown field: %s" % key)
    for field in _UPDATE_KEYS:
        if field not in update:
            _err(errors, "MISSING_FIELD", field, "missing field: %s" % field)

    if "v" in update:
        if not _is_number(update["v"]) or float(update["v"]) != 2.0:
            _err(errors, "INVALID_VERSION", "v", "v must be 2")

    for field in ("request_id", "lesson_id"):
        if field in update:
            value = update[field]
            if not _is_string(value):
                _err(errors, "INVALID_TYPE", field, "%s must be a string" % field)
            elif len(value) == 0 or len(value) > LIMITS["max_" + field]:
                _err(
                    errors,
                    "INVALID_VALUE",
                    field,
                    "%s must be a non-empty string up to %d characters" % (field, LIMITS["max_" + field]),
                )

    if "rev" in update:
        rev = update["rev"]
        if not _is_number(rev):
            _err(errors, "INVALID_TYPE", "rev", "rev must be a number")
        elif not _is_integer_number(rev) or float(rev) < 1.0:
            _err(errors, "INVALID_REV", "rev", "rev must be a positive integer")

    phase = None
    if "phase" in update:
        phase = update["phase"]
        if not _is_string(phase) or phase not in PHASES:
            _err(errors, "UNKNOWN_PHASE", "phase", "phase must be one of preview, partial, complete")

    final_value = False
    if "final" in update:
        if not isinstance(update["final"], bool):
            _err(errors, "INVALID_TYPE", "final", "final must be a boolean")
        else:
            final_value = update["final"]

    normalized_lesson = None
    if "lesson" in update:
        lesson = update["lesson"]
        # A final complete snapshot must be a fully valid lesson; preview and
        # partial snapshots (and every streamed prefix) validate as prefixes.
        require_complete = final_value and phase == "complete"
        result = _validate_lesson(
            lesson,
            source_ids=source_ids,
            verified_crop=verified_crop,
            require_complete=require_complete,
        )
        for item in result["errors"]:
            path = "lesson" if item["path"] == "$" else "lesson." + item["path"]
            _err(errors, item["code"], path, item["message"])
        if result["ok"]:
            normalized_lesson = result["lesson"]
        # A final update must carry at least one paintable beat.
        if final_value and result["ok"]:
            beats = normalized_lesson.get("beats") or []
            if not beats or not (beats[0].get("elements") or []):
                _err(errors, "EMPTY_LESSON", "lesson.beats", "a final update needs at least one paintable beat")

    ok = len(errors) == 0
    if not ok:
        return {"ok": False, "errors": errors, "update": None}
    normalized = {
        "v": 2,
        "request_id": update["request_id"],
        "lesson_id": update["lesson_id"],
        "rev": update["rev"],
        "phase": update["phase"],
        "final": update["final"],
        "lesson": normalized_lesson,
    }
    return {"ok": True, "errors": errors, "update": normalized}


def validate_lesson_asset(asset):
    """Validate a lesson_asset SSE envelope carrying a generated illustration."""
    errors = []
    if not _is_object(asset):
        _err(errors, "INVALID_ROOT", "$", "lesson asset must be an object")
        return {"ok": False, "errors": errors, "asset": None}

    for key in asset.keys():
        if key not in _ASSET_KEYS:
            _err(errors, "EXTRA_FIELD", str(key), "unknown field: %s" % key)
    for field in _ASSET_REQUIRED_KEYS:
        if field not in asset:
            _err(errors, "MISSING_FIELD", field, "missing field: %s" % field)

    if "v" in asset:
        if not _is_number(asset["v"]) or float(asset["v"]) != 2.0:
            _err(errors, "INVALID_VERSION", "v", "v must be 2")

    for field in ("request_id", "lesson_id"):
        if field in asset:
            value = asset[field]
            if not _is_string(value):
                _err(errors, "INVALID_TYPE", field, "%s must be a string" % field)
            elif len(value) == 0 or len(value) > LIMITS["max_" + field]:
                _err(
                    errors,
                    "INVALID_VALUE",
                    field,
                    "%s must be a non-empty string up to %d characters" % (field, LIMITS["max_" + field]),
                )

    if "element_id" in asset:
        eid = asset["element_id"]
        if not _is_string(eid):
            _err(errors, "INVALID_TYPE", "element_id", "element_id must be a string")
        elif not _ID_RE.fullmatch(eid):
            _err(errors, "INVALID_ID", "element_id", "invalid id: %s" % eid)

    if "data_url" in asset:
        _check_data_url(errors, asset["data_url"], "data_url")

    for dim in ("width", "height"):
        if dim in asset:
            val = asset[dim]
            if not _is_number(val):
                _err(errors, "INVALID_TYPE", dim, "%s must be a number" % dim)
            elif not _is_integer_number(val) or int(val) < 1 or int(val) > LIMITS["max_asset_dim"]:
                _err(errors, "BAD_RANGE", dim, "%s must be an integer 1..%d" % (dim, LIMITS["max_asset_dim"]))

    if "elapsed_ms" in asset:
        val = asset["elapsed_ms"]
        if not _is_number(val):
            _err(errors, "INVALID_TYPE", "elapsed_ms", "elapsed_ms must be a finite number")
        elif val < 0.0:
            _err(errors, "BAD_RANGE", "elapsed_ms", "elapsed_ms must be >= 0")

    if "cached" in asset:
        if not isinstance(asset["cached"], bool):
            _err(errors, "INVALID_TYPE", "cached", "cached must be a boolean")

    norm_alt = None
    if "alt" in asset and asset["alt"] is not None:
        if not _is_string(asset["alt"]):
            _err(errors, "INVALID_TYPE", "alt", "alt must be a string")
        elif len(asset["alt"]) > LIMITS["max_alt"]:
            _err(errors, "TEXT_TOO_LONG", "alt", "alt exceeds %d characters" % LIMITS["max_alt"])
        else:
            norm_alt = asset["alt"]

    norm_style = None
    if "style" in asset and asset["style"] is not None:
        if not _is_string(asset["style"]) or asset["style"] not in ILLUSTRATION_STYLES:
            _err(errors, "INVALID_VALUE", "style",
                 "style must be one of %s" % ", ".join(ILLUSTRATION_STYLES))
        else:
            norm_style = asset["style"]

    if errors:
        return {"ok": False, "errors": errors, "asset": None}

    normalized = {
        "v": 2,
        "request_id": asset["request_id"],
        "lesson_id": asset["lesson_id"],
        "element_id": asset["element_id"],
        "data_url": asset["data_url"],
        "width": int(asset["width"]),
        "height": int(asset["height"]),
        "elapsed_ms": float(asset["elapsed_ms"]),
        "cached": asset["cached"],
    }
    if norm_alt is not None:
        normalized["alt"] = norm_alt
    if norm_style is not None:
        normalized["style"] = norm_style
    return {"ok": True, "errors": errors, "asset": normalized}
