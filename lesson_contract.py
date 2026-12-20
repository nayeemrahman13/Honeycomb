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
"""

import math
import re

VERSION = 2

LIMITS = {
    "max_beats": 12,
    "max_elements": 24,
    "max_caption": 280,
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
    "sequence",
    "path",
    "note",
    "partition",
]
INTERACTION_KINDS = ["select", "step", "drag", "value"]
LINK_STYLES = ["solid", "dashed", "arrow", "arc"]
TEXT_STYLES = ["ink", "accent", "proposed"]
MARKS = ["underline", "circle"]
NOTE_STYLES = ["margin", "badge"]
CURVE_STYLES = ["solid", "dashed"]
MATRIX_MARK_KINDS = ["on", "off", "arc"]
NODE_SHAPES = ["box", "circle", "pill"]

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


# ---------------------------------------------------------------------------
# Lesson validation
# ---------------------------------------------------------------------------

_LESSON_KEYS = ["v", "subject", "depth", "anchor", "beats", "claims", "expandable"]
_BEAT_KEYS = ["id", "caption", "basis", "sources", "elements", "interaction"]
_ELEM_COMMON = ["t", "id", "when", "tone"]
_ELEM_KEYS = {
    "text": _ELEM_COMMON + ["text", "style", "mark"],
    "node": _ELEM_COMMON + ["label", "shape"],
    "link": _ELEM_COMMON + ["from", "to", "style", "label"],
    "equation": _ELEM_COMMON + ["expression", "highlight"],
    "plot": _ELEM_COMMON + ["x", "y", "curves", "vlines", "hlines", "points"],
    "matrix": _ELEM_COMMON + ["rows", "cols", "marks"],
    "sequence": _ELEM_COMMON + ["items", "emphasis", "dim"],
    "path": _ELEM_COMMON + ["d", "fill", "stroke", "width", "label", "rotate", "style"],
    "note": _ELEM_COMMON + ["target", "text", "style"],
    "partition": _ELEM_COMMON + ["items", "itemLabel", "groupLabel", "groups", "readouts", "prompt"],
}
_INTERACTION_KEYS = ["kind", "id", "prompt"]
_OPTION_KEYS = ["value", "label", "reveal", "highlight", "hide", "set"]
_STEP_KEYS = ["label", "reveal", "highlight", "hide", "set"]
_READOUT_KEYS = ["label", "expr"]
_CLAIM_KEYS = ["beat", "text", "basis", "sources"]
_UPDATE_KEYS = ["v", "request_id", "lesson_id", "rev", "phase", "final", "lesson"]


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
        curves = elem.get("curves")
        if not _is_array(curves) or not curves:
            _err(errors, "INVALID_VALUE", path + ".curves", "plot requires at least one curve")
            return None
        if len(curves) > LIMITS["max_curves"]:
            _err(errors, "TOO_MANY_CURVES", path + ".curves", "curves exceeds %d items" % LIMITS["max_curves"])
            return None
        norm_curves = []
        # The x-axis binds the identifier "x" inside curve and point exprs.
        plot_params = set(allowed_params or ())
        plot_params.add("x")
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
                    allowed = ("at", "label", "style") if list_name in ("vlines", "hlines") else ("x", "y", "label")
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
