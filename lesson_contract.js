/* Honeycomb Lens generative diagrams contract (v2 lessons) — JS twin.
 *
 * UMD/CommonJS: works via require() in Node and via <script> in a browser,
 * exposing globalThis.HoneycombLessonContract.
 *
 * MUST implement rules, error codes and messages identical to
 * lesson_contract.py. Pure functions only (no DOM, no network).
 *
 * Public API:
 *   VERSION, LIMITS, BASES, PHASES, DEPTHS, REQUEST_KINDS, ELEMENT_KINDS,
 *   INTERACTION_KINDS, ERROR_CODES, EXPR_FUNCS, EXPR_CONSTS
 *   (expression functions: min max abs floor ceil round sin cos sqrt —
 *    radians; constant: pi)
 *   validateSourceBlocks(blocks), cropToScreen(crop, local)
 *   compileExpr(expr, allowedParams) -> {ok, ast, errors}
 *   evalExpr(ast, params) -> number (throws LessonExprError)
 *   evalExprSafe(ast, params) -> number|null
 *   validatePathD(d) -> {ok, message}
 *   validateLesson(lesson, sourceIds, verifiedCrop)
 *   validateLessonPrefix(lesson, sourceIds, verifiedCrop)
 *   validateLessonUpdate(update, sourceIds, verifiedCrop)
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.HoneycombLessonContract = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  var VERSION = 2;

  var LIMITS = {
    max_beats: 12,
    max_elements: 24,
    max_caption: 280,
    max_text: 200,
    max_label: 64,
    max_sublabel: 32,
    max_note: 160,
    max_equation: 120,
    max_subject: 80,
    max_topic: 48,
    max_prompt: 160,
    max_claim_text: 200,
    max_sources: 8,
    max_claims: 24,
    max_expandable: 6,
    max_id: 32,
    max_source_id: 64,
    max_request_id: 128,
    max_lesson_id: 128,
    max_source_blocks: 512,
    max_options: 6,
    max_steps: 8,
    max_readouts: 4,
    max_curves: 4,
    max_vlines: 4,
    max_points: 6,
    max_rows: 8,
    max_cols: 8,
    max_marks: 48,
    max_seq_items: 12,
    max_emphasis: 12,
    max_highlight_spans: 4,
    max_path_chars: 640,
    max_path_cmds: 64,
    path_w: 480.0,
    path_h: 360.0,
    max_expr: 120,
    max_expr_tokens: 24,
    max_expr_depth: 12,
    max_partition_items: 24,
    max_partition_choices: 6,
    max_expanded_marks: 64
  };

  var BASES = ["source", "background", "illustration", "interpretation"];
  var PHASES = ["preview", "partial", "complete"];
  var DEPTHS = ["simple", "relationship", "architecture", "simulation"];
  var REQUEST_KINDS = ["circle", "ask", "followup", "automatic"];
  var ELEMENT_KINDS = ["text", "node", "link", "equation", "plot", "matrix", "sequence", "path", "note", "partition"];
  var INTERACTION_KINDS = ["select", "step", "drag", "value"];
  var LINK_STYLES = ["solid", "dashed", "arrow", "arc"];
  var TEXT_STYLES = ["ink", "accent", "proposed"];
  var MARKS = ["underline", "circle"];
  var NOTE_STYLES = ["margin", "badge"];
  var CURVE_STYLES = ["solid", "dashed"];
  var MATRIX_MARK_KINDS = ["on", "off", "arc"];
  var NODE_SHAPES = ["box", "circle", "pill"];

  var ERROR_CODES = [
    "BAD_RANGE", "BAD_STEP", "CAPTION_REQUIRED", "CAPTION_TOO_LONG", "CLAIM_TEXT_TOO_LONG",
    "DUPLICATE_ID", "EMPTY_BOX", "EMPTY_LESSON", "EMPTY_OPTIONS", "EMPTY_STEPS",
    "EQUATION_TOO_LONG", "EXTRA_FIELD", "FORWARD_REF", "INVALID_EFFECT", "INVALID_EXPR",
    "INVALID_ID", "INVALID_MARK", "INVALID_PATH", "INVALID_REV", "INVALID_ROOT",
    "INVALID_TYPE", "INVALID_VALUE", "INVALID_VERSION", "LABEL_TOO_LONG", "MISSING_FIELD",
    "NOTE_TOO_LONG", "PATH_TOO_LARGE", "PROMPT_TOO_LONG", "SUBJECT_TOO_LONG", "TEXT_TOO_LONG",
    "TOO_MANY_BEATS", "TOO_MANY_CLAIMS", "TOO_MANY_COLS", "TOO_MANY_CURVES", "TOO_MANY_ELEMENTS",
    "TOO_MANY_EXPANDABLE", "TOO_MANY_HIGHLIGHTS", "TOO_MANY_MARKS", "TOO_MANY_OPTIONS",
    "TOO_MANY_POINTS", "TOO_MANY_READOUTS", "TOO_MANY_ROWS", "TOO_MANY_SEQ_ITEMS",
    "TOO_MANY_SOURCES", "TOO_MANY_STEPS", "TOO_MANY_VLINES", "TOPIC_TOO_LONG", "UNKNOWN_BASIS",
    "UNKNOWN_DEPTH", "UNKNOWN_ELEMENT", "UNKNOWN_INTERACTION", "UNKNOWN_PARAM", "UNKNOWN_PHASE",
    "UNKNOWN_REF", "UNRESOLVED_SOURCE"
  ];

  var ID_RE = /^[A-Za-z][A-Za-z0-9_-]{0,31}$/;
  var NUM_RE = /^-?\d+(?:\.\d+)?$/;
  var IDENT_RE = /^[A-Za-z_][A-Za-z0-9_]*$/;

  function LessonExprError(message) {
    var err = new Error(message);
    err.name = "LessonExprError";
    return err;
  }

  /* ---------------- helpers ---------------- */

  function isNumber(v) {
    return typeof v === "number" && isFinite(v);
  }
  function isIntegerNumber(v) {
    return isNumber(v) && Math.floor(v) === v;
  }
  function err(errors, code, path, message) {
    errors.push({ code: code, path: path, message: message });
  }
  function round10(v) {
    return Math.floor(v * 10000000000.0 + 0.5) / 10000000000.0;
  }
  function clamp01(v) {
    if (v < 0) return 0;
    if (v > 1) return 1;
    return v;
  }
  function formatNumber(v) {
    var text = String(Math.round(v * 10000) / 10000);
    return text;
  }

  /* ---------------- expression DSL ---------------- */

  var EXPR_TOKEN_RE = /\s*(\d+\.\d+|\d+|[A-Za-z_][A-Za-z0-9_]*|&&|\|\||<=|>=|==|!=|[-+*/%(),<>])/y;
  var FUNCS = { min: [2, 2], max: [2, 2], abs: [1, 1], floor: [1, 1], ceil: [1, 1], round: [1, 1], sin: [1, 1], cos: [1, 1], sqrt: [1, 1] };
  // Builtin numeric constants (radians world: pi). A declared parameter of
  // the same name takes precedence, so a lesson may still bind its own "pi".
  // Null-prototype map + own-property lookups only (Python parity).
  var EXPR_CONSTS = Object.create(null);
  EXPR_CONSTS.pi = Math.PI;
  // Advertised expression vocabulary (capability surface, Python parity).
  var SUPPORTED_EXPR_FUNCS = Object.keys(FUNCS).sort();
  var SUPPORTED_EXPR_CONSTS = Object.keys(EXPR_CONSTS).sort();

  function tokenizeExpr(text) {
    var tokens = [];
    EXPR_TOKEN_RE.lastIndex = 0;
    var pos = 0;
    while (pos < text.length) {
      if (/^\s$/.test(text.charAt(pos))) {
        pos += 1;
        continue;
      }
      EXPR_TOKEN_RE.lastIndex = pos;
      var m = EXPR_TOKEN_RE.exec(text);
      if (!m) return null;
      tokens.push(m[1]);
      pos = EXPR_TOKEN_RE.lastIndex;
    }
    return tokens;
  }

  function parseExpr(tokens) {
    var i = { i: 0 };
    var depth = { d: 0 };

    function peek() {
      return i.i < tokens.length ? tokens[i.i] : null;
    }
    function take() {
      var t = peek();
      i.i += 1;
      return t;
    }

    function primary() {
      depth.d += 1;
      try {
        if (depth.d > LIMITS.max_expr_depth) return [null, "expression nests too deeply"];
        var tok = peek();
        if (tok === null) return [null, "expression ends unexpectedly"];
        if (tok === "(") {
          take();
          var r = parseOr();
          if (r[1]) return r;
          if (take() !== ")") return [null, "missing )"];
          return [r[0], null];
        }
        if (tok === "-") {
          take();
          var p = primary();
          if (p[1]) return p;
          return [["neg", p[0]], null];
        }
        if (tok === "+") {
          take();
          return primary();
        }
        if (NUM_RE.test(tok)) {
          take();
          return [["num", parseFloat(tok)], null];
        }
        if (IDENT_RE.test(tok)) {
          take();
          if (peek() === "(") {
            if (!Object.prototype.hasOwnProperty.call(FUNCS, tok)) return [null, "unknown function: " + tok];
            var bounds = FUNCS[tok];
            take();
            var args = [];
            if (peek() === ")") {
              take();
            } else {
              for (;;) {
                var a = parseOr();
                if (a[1]) return a;
                args.push(a[0]);
                var sep = take();
                if (sep === ")") break;
                if (sep !== ",") return [null, "expected , or ) in call"];
              }
            }
            if (args.length < bounds[0] || args.length > bounds[1]) {
              return [null, tok + " takes " + bounds[0] + ".." + bounds[1] + " arguments"];
            }
            return [["call", tok, args], null];
          }
          return [["var", tok], null];
        }
        return [null, "unexpected token: " + tok];
      } finally {
        depth.d -= 1;
      }
    }

    function binlevel(ops, sub) {
      var r = sub();
      if (r[1]) return r;
      var node = r[0];
      while (peek() !== null && ops.indexOf(peek()) >= 0) {
        var op = take();
        var right = sub();
        if (right[1]) return right;
        node = ["bin", op, node, right[0]];
      }
      return [node, null];
    }
    function parseMul() { return binlevel(["*", "/", "%"], primary); }
    function parseAdd() { return binlevel(["+", "-"], parseMul); }
    function parseCmp() {
      var r = parseAdd();
      if (r[1]) return r;
      var node = r[0];
      if (peek() !== null && ["<", ">", "<=", ">=", "==", "!="].indexOf(peek()) >= 0) {
        var op = take();
        var right = parseAdd();
        if (right[1]) return right;
        node = ["bin", op, node, right[0]];
      }
      return [node, null];
    }
    function parseAnd() { return binlevel(["&&"], parseCmp); }
    function parseOr() { return binlevel(["||"], parseAnd); }

    var out = parseOr();
    if (out[1]) return out;
    if (i.i !== tokens.length) return [null, "unexpected token: " + tokens[i.i]];
    return [out[0], null];
  }

  function collectVars(node, out) {
    if (!Array.isArray(node)) return;
    if (node[0] === "var") {
      out[node[1]] = true;
      return;
    }
    for (var k = 1; k < node.length; k++) {
      var part = node[k];
      if (Array.isArray(part)) {
        if (typeof part[0] === "string") collectVars(part, out);
        for (var j = 0; j < part.length; j++) {
          if (Array.isArray(part[j])) collectVars(part[j], out);
        }
      }
    }
  }

  function compileExpr(expr, allowedParams) {
    if (typeof expr !== "string" || !expr.trim()) {
      return { ok: false, ast: null, errors: [{ code: "INVALID_EXPR", message: "expression must be a non-empty string" }] };
    }
    var text = expr.trim();
    if (text.length > LIMITS.max_expr) {
      return { ok: false, ast: null, errors: [{ code: "INVALID_EXPR", message: "expression exceeds " + LIMITS.max_expr + " characters" }] };
    }
    var tokens = tokenizeExpr(text);
    if (tokens === null) {
      return { ok: false, ast: null, errors: [{ code: "INVALID_EXPR", message: "invalid character in expression" }] };
    }
    if (!tokens.length) {
      return { ok: false, ast: null, errors: [{ code: "INVALID_EXPR", message: "empty expression" }] };
    }
    if (tokens.length > LIMITS.max_expr_tokens) {
      return { ok: false, ast: null, errors: [{ code: "INVALID_EXPR", message: "expression exceeds " + LIMITS.max_expr_tokens + " tokens" }] };
    }
    var parsed = parseExpr(tokens);
    if (!parsed[0]) {
      return { ok: false, ast: null, errors: [{ code: "INVALID_EXPR", message: parsed[1] || "invalid expression" }] };
    }
    var errors = [];
    if (allowedParams !== null && allowedParams !== undefined) {
      // Null-prototype map: a variable named "__proto__" must be collected as
      // a key (and rejected as unknown), not swallowed as a prototype.
      var used = Object.create(null);
      collectVars(parsed[0], used);
      var hasOwn = Object.prototype.hasOwnProperty;
      Object.keys(used).sort().forEach(function (name) {
        // Own-property checks only: "constructor" / "toString" must not look
        // like known params or functions through the prototype chain (Python
        // parity: Python's set/dict lookups reject them).
        if (!hasOwn.call(allowedParams, name) && !hasOwn.call(FUNCS, name) && !hasOwn.call(EXPR_CONSTS, name)) {
          errors.push({ code: "UNKNOWN_PARAM", message: "unknown parameter: " + name });
        }
      });
    }
    if (errors.length) return { ok: false, ast: null, errors: errors };
    return { ok: true, ast: parsed[0], errors: [] };
  }

  function evalExpr(ast, params) {
    if (!Array.isArray(ast)) throw LessonExprError("invalid ast");
    var kind = ast[0];
    if (kind === "num") return ast[1];
    if (kind === "var") {
      var name = ast[1];
      var hasOwn = Object.prototype.hasOwnProperty;
      if (hasOwn.call(FUNCS, name)) throw LessonExprError("function used as value: " + name);
      if (params !== null && params !== undefined && hasOwn.call(params, name)) {
        var value = params[name];
        if (typeof value !== "number" || !isFinite(value)) {
          throw LessonExprError("parameter is not a finite number: " + name);
        }
        return value;
      }
      if (hasOwn.call(EXPR_CONSTS, name)) return EXPR_CONSTS[name];
      throw LessonExprError("missing parameter: " + name);
    }
    if (kind === "neg") return -evalExpr(ast[1], params);
    if (kind === "call") {
      var fname = ast[1];
      var args = ast[2].map(function (a) { return evalExpr(a, params); });
      switch (fname) {
        case "min": return Math.min(args[0], args[1]);
        case "max": return Math.max(args[0], args[1]);
        case "abs": return Math.abs(args[0]);
        case "floor": return Math.floor(args[0]);
        case "ceil": return Math.ceil(args[0]);
        case "round": return Math.floor(args[0] + 0.5);
        case "sin":
        case "cos":
          // Radians. A non-finite argument (overflow upstream, Infinity)
          // throws, so evalExprSafe hides the mark instead of leaking NaN
          // into geometry. sin/cos of any finite argument is finite.
          if (!isFinite(args[0])) throw LessonExprError(fname + " argument is not finite");
          return fname === "sin" ? Math.sin(args[0]) : Math.cos(args[0]);
        case "sqrt":
          if (!isFinite(args[0]) || args[0] < 0) throw LessonExprError("sqrt requires a non-negative finite argument");
          return Math.sqrt(args[0]);
        default: throw LessonExprError("unknown function: " + fname);
      }
    }
    if (kind === "bin") {
      var op = ast[1];
      var left = evalExpr(ast[2], params);
      var right = evalExpr(ast[3], params);
      switch (op) {
        case "+": return left + right;
        case "-": return left - right;
        case "*": return left * right;
        case "/":
          if (right === 0) throw LessonExprError("division by zero");
          return left / right;
        case "%":
          if (right === 0) throw LessonExprError("modulo by zero");
          return left % right;
        case "<": return left < right ? 1 : 0;
        case ">": return left > right ? 1 : 0;
        case "<=": return left <= right ? 1 : 0;
        case ">=": return left >= right ? 1 : 0;
        case "==": return left === right ? 1 : 0;
        case "!=": return left !== right ? 1 : 0;
        case "&&": return (left !== 0 && right !== 0) ? 1 : 0;
        case "||": return (left !== 0 || right !== 0) ? 1 : 0;
        default: throw LessonExprError("invalid operator: " + op);
      }
    }
    throw LessonExprError("invalid ast node");
  }

  function evalExprSafe(ast, params) {
    try {
      var v = evalExpr(ast, params);
    } catch (e) {
      return null;
    }
    if (!isFinite(v)) return null;
    return v;
  }

  /* ---------------- shared source blocks (v1 rules) ---------------- */

  function cropToScreen(crop, local) {
    ["crop", "local"].forEach(function (name) {
      var box = name === "crop" ? crop : local;
      if (!box || typeof box !== "object") throw new Error(name + " must be an object");
      ["x", "y", "w", "h"].forEach(function (f) {
        if (!isNumber(box[f])) throw new Error(name + "." + f + " must be a finite number");
      });
    });
    return {
      x: round10(crop.x + local.x * crop.w),
      y: round10(crop.y + local.y * crop.h),
      w: round10(local.w * crop.w),
      h: round10(local.h * crop.h)
    };
  }

  function validateSourceBlocks(blocks) {
    var errors = [];
    if (!Array.isArray(blocks)) {
      err(errors, "INVALID_ROOT", "$", "source blocks must be an array");
      return { ok: false, errors: errors, blocks: null };
    }
    if (blocks.length > LIMITS.max_source_blocks) {
      err(errors, "INVALID_VALUE", "$", "source blocks exceeds " + LIMITS.max_source_blocks + " items");
    }
    var normalized = [];
    var seen = {};
    for (var i = 0; i < blocks.length; i++) {
      var block = blocks[i];
      var path = "blocks[" + i + "]";
      if (!block || typeof block !== "object") {
        err(errors, "INVALID_TYPE", path, "source block must be an object");
        continue;
      }
      Object.keys(block).forEach(function (key) {
        if (["id", "text", "x", "y", "w", "h"].indexOf(key) < 0) {
          err(errors, "EXTRA_FIELD", path + "." + key, "unknown field: " + key);
        }
      });
      ["id", "text", "x", "y", "w", "h"].forEach(function (f) {
        if (!(f in block)) err(errors, "MISSING_FIELD", path + "." + f, "missing field: " + f);
      });
      var id = block.id;
      var idOk = false;
      if ("id" in block) {
        if (typeof id !== "string") {
          err(errors, "INVALID_TYPE", path + ".id", "id must be a string");
        } else if (
          id.length === 0 || id.length > LIMITS.max_source_id || id === "selection" || id.trim() !== id
        ) {
          err(errors, "INVALID_ID", path + ".id", "invalid source id: " + id);
        } else if (seen[id]) {
          err(errors, "DUPLICATE_ID", path + ".id", "duplicate source id: " + id);
        } else {
          idOk = true;
          seen[id] = true;
        }
      }
      if ("text" in block) {
        if (typeof block.text !== "string") {
          err(errors, "INVALID_TYPE", path + ".text", "text must be a string");
        } else if (block.text.length === 0) {
          err(errors, "INVALID_VALUE", path + ".text", "text must not be empty");
        }
      }
      var geomOk = true;
      ["x", "y", "w", "h"].forEach(function (f) {
        if (!(f in block) || !isNumber(block[f])) geomOk = false;
      });
      if (geomOk) {
        var x1 = round10(clamp01(block.x));
        var y1 = round10(clamp01(block.y));
        var x2 = round10(clamp01(block.x + block.w));
        var y2 = round10(clamp01(block.y + block.h));
        var w = round10(x2 - x1);
        var h = round10(y2 - y1);
        if (w <= 0 || h <= 0) {
          err(errors, "EMPTY_BOX", path, "source box is empty after clipping");
        } else if (idOk) {
          normalized.push({ id: id, text: block.text, x: x1, y: y1, w: w, h: h });
        }
      }
    }
    return { ok: errors.length === 0, errors: errors, blocks: errors.length === 0 ? normalized : null };
  }

  /* ---------------- path validation ---------------- */

  var PATH_CMD_RE = /^\s*([MLHVQCZ])\s*((?:-?\d+(?:\.\d+)?[,\s]+?)*-?\d+(?:\.\d+)?)?/;

  function validatePathD(d) {
    if (typeof d !== "string" || !d.trim()) return { ok: false, message: "path d must be a non-empty string" };
    var text = d.trim();
    if (text.length > LIMITS.max_path_chars) {
      return { ok: false, message: "path exceeds " + LIMITS.max_path_chars + " characters" };
    }
    if (text.charAt(0) !== "M") return { ok: false, message: "path must start with M" };
    var pos = 0;
    var cmds = 0;
    while (pos < text.length) {
      var m = PATH_CMD_RE.exec(text.slice(pos));
      if (!m) {
        return { ok: false, message: "invalid path command at position " + (pos + 1) };
      }
      var cmd = m[1];
      var argsRaw = (m[2] || "").trim();
      pos += m[0].length;
      cmds += 1;
      if (cmds > LIMITS.max_path_cmds) {
        return { ok: false, message: "path exceeds " + LIMITS.max_path_cmds + " commands" };
      }
      if (cmd === "Z") {
        if (argsRaw) return { ok: false, message: "Z takes no arguments" };
        continue;
      }
      if (!argsRaw) return { ok: false, message: "command " + cmd + " needs coordinates" };
      var args = argsRaw.split(/[,\s]+/).map(parseFloat);
      var arity = { M: 2, L: 2, H: 1, V: 1, C: 6, Q: 4 }[cmd];
      if (args.length !== arity) {
        return { ok: false, message: "command " + cmd + " takes " + arity + " arguments, got " + args.length };
      }
      for (var j = 0; j < args.length; j++) {
        var v = args[j];
        if (!isFinite(v)) return { ok: false, message: "path coordinate is not finite" };
        var isX = cmd === "H" || ((cmd === "M" || cmd === "L" || cmd === "C" || cmd === "Q") && j % 2 === 0);
        var bound = isX ? LIMITS.path_w : LIMITS.path_h;
        if (v < 0 || v > bound) {
          return { ok: false, message: "path coordinate out of bounds: " + v };
        }
      }
    }
    return { ok: true, message: null };
  }

  /* ---------------- lesson validation ---------------- */

  var LESSON_KEYS = ["v", "subject", "depth", "anchor", "beats", "claims", "expandable"];
  var BEAT_KEYS = ["id", "caption", "basis", "sources", "elements", "interaction"];
  var ELEM_COMMON = ["t", "id", "when", "tone"];
  var ELEM_KEYS = {
    text: ELEM_COMMON.concat(["text", "style", "mark"]),
    node: ELEM_COMMON.concat(["label", "shape"]),
    link: ELEM_COMMON.concat(["from", "to", "style", "label"]),
    equation: ELEM_COMMON.concat(["expression", "highlight"]),
    plot: ELEM_COMMON.concat(["x", "y", "curves", "vlines", "hlines", "points"]),
    matrix: ELEM_COMMON.concat(["rows", "cols", "marks"]),
    sequence: ELEM_COMMON.concat(["items", "emphasis", "dim"]),
    path: ELEM_COMMON.concat(["d", "fill", "stroke", "width", "label", "rotate", "style"]),
    note: ELEM_COMMON.concat(["target", "text", "style"]),
    partition: ELEM_COMMON.concat(["items", "itemLabel", "groupLabel", "groups", "readouts", "prompt"])
  };
  var INTERACTION_KEYS = ["kind", "id", "prompt"];
  var INTERACTION_EXTRA = ["options", "steps", "param", "min", "max", "step", "start", "unit", "input", "readouts"];
  var OPTION_KEYS = ["value", "label", "reveal", "highlight", "hide", "set"];
  var READOUT_KEYS = ["label", "expr"];
  var CLAIM_KEYS = ["beat", "text", "basis", "sources"];
  var UPDATE_KEYS = ["v", "request_id", "lesson_id", "rev", "phase", "final", "lesson"];

  function checkId(errors, value, path, field) {
    field = field || "id";
    if (typeof value !== "string") {
      err(errors, "INVALID_TYPE", path + "." + field, field + " must be a string");
      return null;
    }
    if (!ID_RE.test(value)) {
      err(errors, "INVALID_ID", path + "." + field, "invalid id: " + value);
      return null;
    }
    return value;
  }

  function checkShortText(errors, value, path, field, limit, code, allowEmpty) {
    if (typeof value !== "string") {
      err(errors, "INVALID_TYPE", path + "." + field, field + " must be a string");
      return null;
    }
    if (!allowEmpty && value.trim() === "") {
      err(errors, code === "CAPTION_REQUIRED" ? "CAPTION_REQUIRED" : "INVALID_VALUE", path + "." + field, field + " must not be empty");
      return null;
    }
    if (value.length > limit) {
      err(errors, code, path + "." + field, field + " exceeds " + limit + " characters");
      return null;
    }
    return value;
  }

  function checkSources(errors, value, path, sourceSet) {
    if (!Array.isArray(value)) {
      err(errors, "INVALID_TYPE", path + ".sources", "sources must be an array");
      return null;
    }
    if (value.length > LIMITS.max_sources) {
      err(errors, "TOO_MANY_SOURCES", path + ".sources", "sources exceeds " + LIMITS.max_sources + " items");
      return null;
    }
    for (var j = 0; j < value.length; j++) {
      if (typeof value[j] !== "string") {
        err(errors, "INVALID_TYPE", path + ".sources[" + j + "]", "source must be a string");
      } else if (sourceSet !== null && sourceSet !== undefined && sourceSet.indexOf(value[j]) < 0) {
        err(errors, "UNRESOLVED_SOURCE", path + ".sources[" + j + "]", "unknown source: " + value[j]);
      }
    }
    return value.slice();
  }

  function checkEffectLists(errors, obj, path, seenElementIds, allElementIds, pending, requireComplete) {
    ["reveal", "highlight", "hide"].forEach(function (field) {
      if (!(field in obj)) return;
      var value = obj[field];
      var fpath = path + "." + field;
      if (!Array.isArray(value)) {
        err(errors, "INVALID_TYPE", fpath, field + " must be an array");
        return;
      }
      if (value.length > LIMITS.max_elements) {
        err(errors, "INVALID_EFFECT", fpath, field + " exceeds " + LIMITS.max_elements + " ids");
        return;
      }
      for (var j = 0; j < value.length; j++) {
        var ref = value[j];
        if (typeof ref !== "string") {
          err(errors, "INVALID_TYPE", fpath + "[" + j + "]", "ref must be a string");
        } else if (seenElementIds[ref] || allElementIds[ref]) {
          /* resolved */
        } else if (requireComplete) {
          err(errors, "UNKNOWN_REF", fpath + "[" + j + "]", "unknown element: " + ref);
        } else {
          pending.push({ path: fpath + "[" + j + "]", ref: ref });
        }
      }
    });
    if ("set" in obj) {
      var value = obj.set;
      var spath = path + ".set";
      if (!value || typeof value !== "object") {
        err(errors, "INVALID_TYPE", spath, "set must be an object");
      } else {
        Object.keys(value).forEach(function (key) {
          if (!ID_RE.test(key)) {
            err(errors, "INVALID_ID", spath + "." + key, "invalid param name: " + key);
          }
          if (!(isNumber(value[key]) || typeof value[key] === "string")) {
            err(errors, "INVALID_TYPE", spath + "." + key, "param value must be a number or string");
          }
        });
      }
    }
  }

  function validateElement(errors, elem, path, seenElementIds, allElementIds, pending, requireComplete, allowedParams) {
    if (!elem || typeof elem !== "object") {
      err(errors, "INVALID_TYPE", path, "element must be an object");
      return null;
    }
    var kind = elem.t;
    if (typeof kind !== "string" || ELEMENT_KINDS.indexOf(kind) < 0) {
      err(errors, "UNKNOWN_ELEMENT", path + ".t", "unknown element kind: " + kind);
      return null;
    }
    var keys = ELEM_KEYS[kind];
    Object.keys(elem).forEach(function (key) {
      if (keys.indexOf(key) < 0) {
        err(errors, "EXTRA_FIELD", path + "." + key, "unknown field: " + key);
      }
    });

    var elemId = null;
    if ("id" in elem) {
      elemId = checkId(errors, elem.id, path);
      if (elemId !== null) {
        if (seenElementIds[elemId]) {
          err(errors, "DUPLICATE_ID", path + ".id", "duplicate element id: " + elemId);
        } else {
          seenElementIds[elemId] = true;
        }
      }
    }

    var whenOk = false;
    if ("when" in elem) {
      var res = compileExpr(elem.when, allowedParams);
      if (!res.ok) {
        res.errors.forEach(function (item) {
          var code = item.code === "UNKNOWN_PARAM" ? "UNKNOWN_PARAM" : "INVALID_EXPR";
          err(errors, code, path + ".when", item.message);
        });
      } else {
        whenOk = true;
      }
    }

    if ("tone" in elem && elem.tone !== null && elem.tone !== undefined) {
      if (!isIntegerNumber(elem.tone) || elem.tone < 0 || elem.tone > 3) {
        err(errors, "INVALID_VALUE", path + ".tone", "tone must be an integer 0..3");
      }
    }

    var norm = { t: kind };
    if (elemId !== null) norm.id = elemId;

    function ref(field) {
      var value = elem[field];
      if (typeof value !== "string") {
        err(errors, "INVALID_TYPE", path + "." + field, field + " must be a string");
        return null;
      }
      if (seenElementIds[value] || allElementIds[value]) return value;
      if (requireComplete) {
        err(errors, "UNKNOWN_REF", path + "." + field, "unknown element: " + value);
      } else {
        pending.push({ path: path + "." + field, ref: value });
      }
      return value;
    }

    if (kind === "text") {
      var text = checkShortText(errors, elem.text, path, "text", LIMITS.max_text, "TEXT_TOO_LONG");
      if (text === null) return null;
      norm.text = text;
      if ("style" in elem && elem.style !== null && elem.style !== undefined) {
        if (TEXT_STYLES.indexOf(elem.style) < 0) {
          err(errors, "INVALID_VALUE", path + ".style", "style must be one of " + TEXT_STYLES.join(", "));
        } else {
          norm.style = elem.style;
        }
      }
      if ("mark" in elem && elem.mark !== null && elem.mark !== undefined) {
        if (MARKS.indexOf(elem.mark) < 0) {
          err(errors, "INVALID_MARK", path + ".mark", "mark must be underline or circle");
        } else {
          norm.mark = elem.mark;
        }
      }
    } else if (kind === "node") {
      var label = checkShortText(errors, elem.label, path, "label", LIMITS.max_label, "LABEL_TOO_LONG");
      if (label === null) return null;
      norm.label = label;
      if ("shape" in elem && elem.shape !== null && elem.shape !== undefined) {
        if (NODE_SHAPES.indexOf(elem.shape) < 0) {
          err(errors, "INVALID_VALUE", path + ".shape", "shape must be one of " + NODE_SHAPES.join(", "));
        } else {
          norm.shape = elem.shape;
        }
      }
    } else if (kind === "link") {
      var src = ref("from");
      var dst = ref("to");
      if (src === null || dst === null) return null;
      norm.from = src;
      norm.to = dst;
      if ("style" in elem && elem.style !== null && elem.style !== undefined) {
        if (LINK_STYLES.indexOf(elem.style) < 0) {
          err(errors, "INVALID_VALUE", path + ".style", "style must be one of " + LINK_STYLES.join(", "));
        } else {
          norm.style = elem.style;
        }
      }
      if ("label" in elem && typeof elem.label === "string" && elem.label.trim()) {
        var llabel = checkShortText(errors, elem.label, path, "label", LIMITS.max_label, "LABEL_TOO_LONG");
        if (llabel !== null) norm.label = llabel;
      }
    } else if (kind === "equation") {
      var expression = checkShortText(errors, elem.expression, path, "expression", LIMITS.max_equation, "EQUATION_TOO_LONG");
      if (expression === null) return null;
      norm.expression = expression;
      if ("highlight" in elem && elem.highlight !== null && elem.highlight !== undefined) {
        var hl = elem.highlight;
        if (!Array.isArray(hl)) {
          err(errors, "INVALID_TYPE", path + ".highlight", "highlight must be an array");
        } else {
          if (hl.length > LIMITS.max_highlight_spans) {
            err(errors, "TOO_MANY_HIGHLIGHTS", path + ".highlight", "highlight exceeds " + LIMITS.max_highlight_spans + " spans");
          }
          var clean = [];
          for (var h = 0; h < hl.length; h++) {
            var span = hl[h];
            if (typeof span !== "string" || !span.trim()) {
              err(errors, "INVALID_VALUE", path + ".highlight", "highlight spans must be non-empty strings");
            } else if (expression.indexOf(span) < 0) {
              err(errors, "INVALID_VALUE", path + ".highlight", "highlight span must occur in the expression: " + span);
            } else {
              clean.push(span);
            }
          }
          if (clean.length) norm.highlight = clean;
        }
      }
    } else if (kind === "plot") {
      ["x", "y"].forEach(function (axisName) {
        var axis = elem[axisName];
        var apath = path + "." + axisName;
        if (axisName === "x" && (axis === null || axis === undefined)) return;
        if (!axis || typeof axis !== "object") {
          err(errors, "INVALID_TYPE", apath, axisName + " axis must be an object");
          return;
        }
        Object.keys(axis).forEach(function (key) {
          if (["min", "max", "label"].indexOf(key) < 0) {
            err(errors, "EXTRA_FIELD", apath + "." + key, "unknown field: " + key);
          }
        });
        if (!isNumber(axis.min) || !isNumber(axis.max) || axis.min >= axis.max) {
          err(errors, "BAD_RANGE", apath, axisName + " axis requires min < max");
          return;
        }
        var normAxis = { min: axis.min, max: axis.max };
        if (typeof axis.label === "string" && axis.label.trim()) {
          var alabel = checkShortText(errors, axis.label, apath, "label", LIMITS.max_sublabel, "LABEL_TOO_LONG");
          if (alabel !== null) normAxis.label = alabel;
        }
        norm[axisName] = normAxis;
      });
      if (!norm.y) return null;
      var curves = elem.curves;
      if (!Array.isArray(curves) || !curves.length) {
        err(errors, "INVALID_VALUE", path + ".curves", "plot requires at least one curve");
        return null;
      }
      if (curves.length > LIMITS.max_curves) {
        err(errors, "TOO_MANY_CURVES", path + ".curves", "curves exceeds " + LIMITS.max_curves + " items");
        return null;
      }
      var normCurves = [];
      // The x-axis binds the identifier "x" inside curve and point exprs.
      var plotParams = Object.assign({}, allowedParams || {}, { x: true });
      for (var c = 0; c < curves.length; c++) {
        var curve = curves[c];
        var cpath = path + ".curves[" + c + "]";
        if (!curve || typeof curve !== "object") {
          err(errors, "INVALID_TYPE", cpath, "curve must be an object");
          return null;
        }
        Object.keys(curve).forEach(function (key) {
          if (["expr", "label", "style"].indexOf(key) < 0) {
            err(errors, "EXTRA_FIELD", cpath + "." + key, "unknown field: " + key);
          }
        });
        var cres = compileExpr(curve.expr, plotParams);
        if (!cres.ok) {
          cres.errors.forEach(function (item) {
            var code = item.code === "UNKNOWN_PARAM" ? "UNKNOWN_PARAM" : "INVALID_EXPR";
            err(errors, code, cpath + ".expr", item.message);
          });
          return null;
        }
        var nc = { expr: curve.expr };
        if (typeof curve.label === "string" && curve.label.trim()) {
          nc.label = checkShortText(errors, curve.label, cpath, "label", LIMITS.max_sublabel, "LABEL_TOO_LONG");
        }
        if ("style" in curve && curve.style !== null && curve.style !== undefined) {
          if (CURVE_STYLES.indexOf(curve.style) < 0) {
            err(errors, "INVALID_VALUE", cpath + ".style", "style must be solid or dashed");
          } else {
            nc.style = curve.style;
          }
        }
        normCurves.push(nc);
      }
      norm.curves = normCurves;
      [["vlines", "max_vlines", "TOO_MANY_VLINES"], ["hlines", "max_vlines", "TOO_MANY_VLINES"], ["points", "max_points", "TOO_MANY_POINTS"]].forEach(function (spec) {
        var listName = spec[0];
        if (!(listName in elem) || elem[listName] === null || elem[listName] === undefined) return;
        var items = elem[listName];
        var lpath = path + "." + listName;
        if (!Array.isArray(items)) {
          err(errors, "INVALID_TYPE", lpath, listName + " must be an array");
          return;
        }
        if (items.length > LIMITS[spec[1]]) {
          err(errors, spec[2], lpath, listName + " exceeds " + LIMITS[spec[1]] + " items");
          return;
        }
        var clean = [];
        for (var v = 0; v < items.length; v++) {
          var item = items[v];
          var ipath = lpath + "[" + v + "]";
          if (!item || typeof item !== "object") {
            err(errors, "INVALID_TYPE", ipath, "item must be an object");
            continue;
          }
          var allowedKeys = (listName === "vlines" || listName === "hlines") ? ["at", "label", "style"] : ["x", "y", "label"];
          Object.keys(item).forEach(function (key) {
            if (allowedKeys.indexOf(key) < 0) {
              err(errors, "EXTRA_FIELD", ipath + "." + key, "unknown field: " + key);
            }
          });
          var entry = {};
          var failed = false;
          if (listName === "vlines" || listName === "hlines") {
            var r = compileExpr(item.at, allowedParams);
            if (!r.ok) {
              r.errors.forEach(function (e) {
                var code = e.code === "UNKNOWN_PARAM" ? "UNKNOWN_PARAM" : "INVALID_EXPR";
                err(errors, code, ipath + ".at", e.message);
              });
              failed = true;
            } else {
              entry.at = item.at;
            }
          } else {
            ["x", "y"].forEach(function (field) {
              var r2 = compileExpr(item[field], plotParams);
              if (!r2.ok) {
                r2.errors.forEach(function (e) {
                  var code = e.code === "UNKNOWN_PARAM" ? "UNKNOWN_PARAM" : "INVALID_EXPR";
                  err(errors, code, ipath + "." + field, e.message);
                });
                failed = true;
              } else {
                entry[field] = item[field];
              }
            });
          }
          if (failed) continue;
          if (typeof item.label === "string" && item.label.trim()) {
            entry.label = checkShortText(errors, item.label, ipath, "label", LIMITS.max_sublabel, "LABEL_TOO_LONG");
          }
          if ("style" in item && item.style !== null && item.style !== undefined && CURVE_STYLES.indexOf(item.style) >= 0) {
            entry.style = item.style;
          }
          if (Object.keys(entry).length) clean.push(entry);
        }
        if (clean.length) norm[listName] = clean;
      });
    } else if (kind === "matrix") {
      var rows = elem.rows;
      var cols = elem.cols;
      if (!Array.isArray(rows) || !rows.length) {
        err(errors, "INVALID_VALUE", path + ".rows", "matrix requires at least one row label");
        return null;
      }
      if (!Array.isArray(cols) || !cols.length) {
        err(errors, "INVALID_VALUE", path + ".cols", "matrix requires at least one column label");
        return null;
      }
      if (rows.length > LIMITS.max_rows) {
        err(errors, "TOO_MANY_ROWS", path + ".rows", "rows exceeds " + LIMITS.max_rows + " labels");
      }
      if (cols.length > LIMITS.max_cols) {
        err(errors, "TOO_MANY_COLS", path + ".cols", "cols exceeds " + LIMITS.max_cols + " labels");
      }
      var allLabels = rows.concat(cols);
      for (var L = 0; L < allLabels.length; L++) {
        if (typeof allLabels[L] !== "string" || !allLabels[L].trim() || allLabels[L].length > LIMITS.max_sublabel) {
          err(errors, "LABEL_TOO_LONG", path, "row/column labels must be non-empty strings up to " + LIMITS.max_sublabel + " characters");
          return null;
        }
      }
      norm.rows = rows.slice();
      norm.cols = cols.slice();
      if ("marks" in elem && elem.marks !== null && elem.marks !== undefined) {
        var marks = elem.marks;
        if (!Array.isArray(marks)) {
          err(errors, "INVALID_TYPE", path + ".marks", "marks must be an array");
          return null;
        }
        if (marks.length > LIMITS.max_marks) {
          err(errors, "TOO_MANY_MARKS", path + ".marks", "marks exceeds " + LIMITS.max_marks + " items");
        }
        var cleanMarks = [];
        for (var mk = 0; mk < marks.length; mk++) {
          var mark = marks[mk];
          var mpath = path + ".marks[" + mk + "]";
          if (!mark || typeof mark !== "object") {
            err(errors, "INVALID_TYPE", mpath, "mark must be an object");
            continue;
          }
          Object.keys(mark).forEach(function (key) {
            if (["r", "c", "kind"].indexOf(key) < 0) {
              err(errors, "EXTRA_FIELD", mpath + "." + key, "unknown field: " + key);
            }
          });
          if (!isIntegerNumber(mark.r) || mark.r < 0 || mark.r >= rows.length) {
            err(errors, "INVALID_VALUE", mpath + ".r", "row index out of range");
            continue;
          }
          if (!isIntegerNumber(mark.c) || mark.c < 0 || mark.c >= cols.length) {
            err(errors, "INVALID_VALUE", mpath + ".c", "column index out of range");
            continue;
          }
          var kindM = mark.kind || "on";
          if (MATRIX_MARK_KINDS.indexOf(kindM) < 0) {
            err(errors, "INVALID_VALUE", mpath + ".kind", "kind must be one of " + MATRIX_MARK_KINDS.join(", "));
            continue;
          }
          cleanMarks.push({ r: mark.r, c: mark.c, kind: kindM });
        }
        if (cleanMarks.length) norm.marks = cleanMarks;
      }
    } else if (kind === "sequence") {
      var items = elem.items;
      if (!Array.isArray(items) || !items.length) {
        err(errors, "INVALID_VALUE", path + ".items", "sequence requires at least one item");
        return null;
      }
      if (items.length > LIMITS.max_seq_items) {
        err(errors, "TOO_MANY_SEQ_ITEMS", path + ".items", "items exceeds " + LIMITS.max_seq_items + " entries");
        return null;
      }
      var normItems = [];
      for (var s = 0; s < items.length; s++) {
        var item = items[s];
        var ipath = path + ".items[" + s + "]";
        if (typeof item === "string") {
          if (!item.trim() || item.length > LIMITS.max_sublabel) {
            err(errors, "LABEL_TOO_LONG", ipath, "item labels must be non-empty strings up to " + LIMITS.max_sublabel + " characters");
            return null;
          }
          normItems.push({ label: item });
        } else if (item && typeof item === "object") {
          Object.keys(item).forEach(function (key) {
            if (["label", "sub"].indexOf(key) < 0) {
              err(errors, "EXTRA_FIELD", ipath + "." + key, "unknown field: " + key);
            }
          });
          var slabel = checkShortText(errors, item.label, ipath, "label", LIMITS.max_sublabel, "LABEL_TOO_LONG");
          if (slabel === null) return null;
          var entry = { label: slabel };
          if (typeof item.sub === "string" && item.sub.trim()) {
            var sub = checkShortText(errors, item.sub, ipath, "sub", LIMITS.max_sublabel, "LABEL_TOO_LONG");
            if (sub !== null) entry.sub = sub;
          }
          normItems.push(entry);
        } else {
          err(errors, "INVALID_TYPE", ipath, "item must be a string or object");
          return null;
        }
      }
      norm.items = normItems;
      // emphasis marks the accented chips; dim de-emphasizes a bounded range
      // (a discarded interval). A hot chip keeps its emphasis over dim.
      function indexList(field) {
        if (!(field in elem) || elem[field] === null || elem[field] === undefined) return;
        var values = elem[field];
        var fpath = path + "." + field;
        if (!Array.isArray(values)) {
          err(errors, "INVALID_TYPE", fpath, field + " must be an array");
          return;
        }
        if (values.length > LIMITS.max_emphasis) {
          err(errors, "INVALID_VALUE", fpath, field + " exceeds " + LIMITS.max_emphasis + " indices");
          return;
        }
        var clean = [];
        for (var v = 0; v < values.length; v++) {
          if (!isIntegerNumber(values[v]) || values[v] < 0 || values[v] >= normItems.length) {
            err(errors, "INVALID_VALUE", fpath + "[" + v + "]", field + " index out of range");
          } else {
            clean.push(values[v]);
          }
        }
        if (clean.length) norm[field] = clean;
      }
      indexList("emphasis");
      indexList("dim");
    } else if (kind === "path") {
      var dcheck = validatePathD(elem.d);
      if (!dcheck.ok) {
        err(errors, "INVALID_PATH", path + ".d", dcheck.message);
        return null;
      }
      norm.d = elem.d.trim();
      if ("fill" in elem && elem.fill !== null && elem.fill !== undefined) {
        if (["none", "solid"].indexOf(elem.fill) < 0) {
          err(errors, "INVALID_VALUE", path + ".fill", "fill must be none or solid");
        } else {
          norm.fill = elem.fill;
        }
      }
      if ("stroke" in elem && elem.stroke !== null && elem.stroke !== undefined) {
        if (!isIntegerNumber(elem.stroke) || elem.stroke < 0 || elem.stroke > 3) {
          err(errors, "INVALID_VALUE", path + ".stroke", "stroke must be a tone 0..3");
        } else {
          norm.stroke = elem.stroke;
        }
      }
      if ("width" in elem && elem.width !== null && elem.width !== undefined) {
        if (!isNumber(elem.width) || elem.width < 0.5 || elem.width > 6) {
          err(errors, "INVALID_VALUE", path + ".width", "width must be between 0.5 and 6");
        } else {
          norm.width = elem.width;
        }
      }
      if ("style" in elem && elem.style !== null && elem.style !== undefined) {
        if (CURVE_STYLES.indexOf(elem.style) < 0) {
          err(errors, "INVALID_VALUE", path + ".style", "style must be solid or dashed");
        } else {
          norm.style = elem.style;
        }
      }
      if ("rotate" in elem && elem.rotate !== null && elem.rotate !== undefined) {
        var rres = compileExpr(elem.rotate, allowedParams);
        if (!rres.ok) {
          rres.errors.forEach(function (item) {
            var code = item.code === "UNKNOWN_PARAM" ? "UNKNOWN_PARAM" : "INVALID_EXPR";
            err(errors, code, path + ".rotate", item.message);
          });
        } else {
          norm.rotate = elem.rotate;
        }
      }
      if ("label" in elem && typeof elem.label === "string" && elem.label.trim()) {
        var plabel = checkShortText(errors, elem.label, path, "label", LIMITS.max_label, "LABEL_TOO_LONG");
        if (plabel !== null) norm.label = plabel;
      }
    } else if (kind === "note") {
      var target = elem.target;
      if (typeof target !== "string" || !target.trim()) {
        err(errors, "INVALID_VALUE", path + ".target", "note target must be an element id or $caption");
        return null;
      }
      if (target !== "$caption" && !seenElementIds[target] && !allElementIds[target]) {
        if (requireComplete) {
          err(errors, "UNKNOWN_REF", path + ".target", "unknown element: " + target);
          return null;
        }
        pending.push({ path: path + ".target", ref: target });
      }
      var ntext = checkShortText(errors, elem.text, path, "text", LIMITS.max_note, "NOTE_TOO_LONG");
      if (ntext === null) return null;
      norm.target = target;
      norm.text = ntext;
      if ("style" in elem && elem.style !== null && elem.style !== undefined) {
        if (NOTE_STYLES.indexOf(elem.style) < 0) {
          err(errors, "INVALID_VALUE", path + ".style", "style must be margin or badge");
        } else {
          norm.style = elem.style;
        }
      }
    } else if (kind === "partition") {
      // Compact "group and share" relationship: `items` parts split evenly
      // into `groups.param` groups, chosen from `groups.choices`, opening at
      // `groups.start`. One short record replaces a list of every wire in
      // every configuration; the runtime expands it into nodes + links.
      var items = elem.items;
      if (!isIntegerNumber(items) || items < 1 || items > LIMITS.max_partition_items) {
        err(errors, "BAD_RANGE", path + ".items", "items must be an integer 1.." + LIMITS.max_partition_items);
        return null;
      }
      var itemLabel = checkShortText(errors, elem.itemLabel, path, "itemLabel", LIMITS.max_sublabel, "LABEL_TOO_LONG");
      if (itemLabel === null) return null;
      var groupLabel = checkShortText(errors, elem.groupLabel, path, "groupLabel", LIMITS.max_sublabel, "LABEL_TOO_LONG");
      if (groupLabel === null) return null;
      var groups = elem.groups;
      if (!groups || typeof groups !== "object") {
        err(errors, "INVALID_TYPE", path + ".groups", "groups must be an object");
        return null;
      }
      Object.keys(groups).forEach(function (key) {
        if (["param", "start", "choices"].indexOf(key) < 0) {
          err(errors, "EXTRA_FIELD", path + ".groups." + key, "unknown field: " + key);
        }
      });
      var gparam = groups.param;
      if (typeof gparam !== "string" || !ID_RE.test(gparam)) {
        err(errors, "INVALID_ID", path + ".groups.param", "param must be a valid id: " + gparam);
        return null;
      }
      var choices = groups.choices;
      if (!Array.isArray(choices) || !choices.length) {
        err(errors, "EMPTY_OPTIONS", path + ".groups.choices", "choices must be a non-empty array");
        return null;
      }
      if (choices.length > LIMITS.max_partition_choices) {
        err(errors, "TOO_MANY_OPTIONS", path + ".groups.choices", "choices exceeds " + LIMITS.max_partition_choices + " items");
        return null;
      }
      var seenChoice = {}, cleanChoices = [], maxGroups = 0;
      for (var gi = 0; gi < choices.length; gi++) {
        var k = choices[gi];
        if (!isIntegerNumber(k) || k < 1 || k > items) {
          err(errors, "BAD_RANGE", path + ".groups.choices[" + gi + "]", "each choice must be an integer 1..items");
          return null;
        }
        if (seenChoice[k]) {
          err(errors, "DUPLICATE_ID", path + ".groups.choices[" + gi + "]", "duplicate choice: " + k);
          return null;
        }
        if (items % k !== 0) {
          err(errors, "BAD_RANGE", path + ".groups.choices[" + gi + "]", "items must divide evenly into " + k + " groups");
          return null;
        }
        seenChoice[k] = true;
        cleanChoices.push(k);
        if (k > maxGroups) maxGroups = k;
      }
      var start = groups.start;
      if (!isIntegerNumber(start) || !seenChoice[start]) {
        err(errors, "INVALID_VALUE", path + ".groups.start", "start must be one of the choices");
        return null;
      }
      // Expanded mark count: items nodes + max group nodes + items links.
      if (items + maxGroups + items > LIMITS.max_expanded_marks) {
        err(errors, "TOO_MANY_MARKS", path, "partition expands beyond " + LIMITS.max_expanded_marks + " marks");
        return null;
      }
      norm.items = items;
      norm.itemLabel = itemLabel;
      norm.groupLabel = groupLabel;
      norm.groups = { param: gparam, start: start, choices: cleanChoices };
      if (typeof elem.prompt === "string" && elem.prompt.trim()) {
        var pprompt = checkShortText(errors, elem.prompt, path, "prompt", LIMITS.max_prompt, "PROMPT_TOO_LONG");
        if (pprompt !== null) norm.prompt = pprompt;
      }
      if ("readouts" in elem && elem.readouts !== null && elem.readouts !== undefined) {
        var preads = elem.readouts;
        var prpath = path + ".readouts";
        if (!Array.isArray(preads)) {
          err(errors, "INVALID_TYPE", prpath, "readouts must be an array");
        } else if (preads.length > LIMITS.max_readouts) {
          err(errors, "TOO_MANY_READOUTS", prpath, "readouts exceeds " + LIMITS.max_readouts + " items");
        } else {
          var cleanPR = [];
          for (var pr = 0; pr < preads.length; pr++) {
            var pread = preads[pr];
            var prj = prpath + "[" + pr + "]";
            if (!pread || typeof pread !== "object") {
              err(errors, "INVALID_TYPE", prj, "readout must be an object");
              continue;
            }
            Object.keys(pread).forEach(function (key) {
              if (READOUT_KEYS.indexOf(key) < 0) {
                err(errors, "EXTRA_FIELD", prj + "." + key, "unknown field: " + key);
              }
            });
            var prlabel = checkShortText(errors, pread.label, prj, "label", LIMITS.max_sublabel, "LABEL_TOO_LONG");
            if (prlabel === null) continue;
            var prres = compileExpr(pread.expr, allowedParams);
            if (!prres.ok) {
              prres.errors.forEach(function (item) {
                var code = item.code === "UNKNOWN_PARAM" ? "UNKNOWN_PARAM" : "INVALID_EXPR";
                err(errors, code, prj + ".expr", item.message);
              });
              continue;
            }
            cleanPR.push({ label: prlabel, expr: pread.expr });
          }
          if (cleanPR.length) norm.readouts = cleanPR;
        }
      }
    }

    if ("when" in elem && whenOk) norm.when = elem.when;
    if ("tone" in elem && elem.tone !== null && elem.tone !== undefined && isIntegerNumber(elem.tone)) {
      norm.tone = elem.tone;
    }
    return norm;
  }

  function validateInteraction(errors, inter, path, seenElementIds, allElementIds, declaredParams, pending, requireComplete) {
    if (!inter || typeof inter !== "object") {
      err(errors, "INVALID_TYPE", path, "interaction must be an object");
      return null;
    }
    var kind = inter.kind;
    if (typeof kind !== "string" || INTERACTION_KINDS.indexOf(kind) < 0) {
      err(errors, "UNKNOWN_INTERACTION", path + ".kind", "unknown interaction kind: " + kind);
      return null;
    }
    Object.keys(inter).forEach(function (key) {
      if (INTERACTION_KEYS.indexOf(key) < 0 && INTERACTION_EXTRA.indexOf(key) < 0) {
        err(errors, "EXTRA_FIELD", path + "." + key, "unknown field: " + key);
      }
    });
    var interId = checkId(errors, inter.id, path);
    if (interId === null) return null;
    var prompt = checkShortText(errors, inter.prompt, path, "prompt", LIMITS.max_prompt, "PROMPT_TOO_LONG");
    if (prompt === null) return null;
    var norm = { kind: kind, id: interId, prompt: prompt };

    function effectItems(items, ipath, limit, emptyCode, tooManyCode) {
      if (!Array.isArray(items) || !items.length) {
        err(errors, emptyCode, ipath, ipath + " must be a non-empty array");
        return null;
      }
      if (items.length > LIMITS[limit]) {
        err(errors, tooManyCode, ipath, ipath + " exceeds " + LIMITS[limit] + " items");
        return null;
      }
      var clean = [];
      for (var j = 0; j < items.length; j++) {
        var item = items[j];
        var jpath = ipath + "[" + j + "]";
        if (!item || typeof item !== "object") {
          err(errors, "INVALID_TYPE", jpath, "entry must be an object");
          continue;
        }
        Object.keys(item).forEach(function (key) {
          if (OPTION_KEYS.indexOf(key) < 0) {
            err(errors, "EXTRA_FIELD", jpath + "." + key, "unknown field: " + key);
          }
        });
        var label = checkShortText(errors, item.label, jpath, "label", LIMITS.max_label, "LABEL_TOO_LONG");
        if (label === null) continue;
        var entry = { label: label };
        if ("value" in item && item.value !== null && item.value !== undefined) {
          if (isNumber(item.value) || typeof item.value === "string") entry.value = item.value;
        }
        checkEffectLists(errors, item, jpath, seenElementIds, allElementIds, pending, requireComplete);
        ["reveal", "highlight", "hide", "set"].forEach(function (field) {
          if (field in item && item[field] !== null && item[field] !== undefined) {
            entry[field] = item[field];
          }
        });
        clean.push(entry);
      }
      return clean;
    }

    if (kind === "select") {
      var options = effectItems(inter.options, path + ".options", "max_options", "EMPTY_OPTIONS", "TOO_MANY_OPTIONS");
      if (options === null) return null;
      if (!options.some(function (o) { return "value" in o; })) {
        err(errors, "INVALID_VALUE", path + ".options", "select options need values");
        return null;
      }
      norm.options = options;
    } else if (kind === "step") {
      var steps = effectItems(inter.steps, path + ".steps", "max_steps", "EMPTY_STEPS", "TOO_MANY_STEPS");
      if (steps === null) return null;
      norm.steps = steps;
    } else if (kind === "drag" || kind === "value") {
      var param = inter.param;
      if (typeof param !== "string" || !ID_RE.test(param)) {
        err(errors, "INVALID_ID", path + ".param", "param must be a valid id: " + param);
        return null;
      }
      norm.param = param;
      declaredParams[param] = true;
      if (kind === "drag") {
        if (!isNumber(inter.min) || !isNumber(inter.max) || inter.min >= inter.max) {
          err(errors, "BAD_RANGE", path, "drag requires min < max");
          return null;
        }
        if (!isNumber(inter.step) || inter.step <= 0) {
          err(errors, "BAD_STEP", path + ".step", "drag step must be > 0");
          return null;
        }
        norm.min = inter.min;
        norm.max = inter.max;
        norm.step = inter.step;
        if (inter.start !== null && inter.start !== undefined) {
          if (!isNumber(inter.start) || inter.start < inter.min || inter.start > inter.max) {
            err(errors, "BAD_RANGE", path + ".start", "drag start must be a number within min..max");
            return null;
          }
          norm.start = inter.start;
        }
        if (typeof inter.unit === "string" && inter.unit.trim()) {
          var unit = checkShortText(errors, inter.unit, path, "unit", 8, "INVALID_VALUE", true);
          if (unit !== null) norm.unit = unit;
        }
      } else {
        var options = inter.options;
        var inputSpec = inter.input;
        if (options !== null && options !== undefined) {
          if (!Array.isArray(options) || !options.length) {
            err(errors, "EMPTY_OPTIONS", path + ".options", "value options must be a non-empty array");
            return null;
          }
          if (options.length > LIMITS.max_options) {
            err(errors, "TOO_MANY_OPTIONS", path + ".options", "options exceeds " + LIMITS.max_options + " items");
            return null;
          }
          var clean = [];
          for (var o = 0; o < options.length; o++) {
            var opt = options[o];
            var jpath = path + ".options[" + o + "]";
            if (opt && typeof opt === "object") {
              Object.keys(opt).forEach(function (key) {
                if (["value", "label"].indexOf(key) < 0) {
                  err(errors, "EXTRA_FIELD", jpath + "." + key, "unknown field: " + key);
                }
              });
              if (!isNumber(opt.value)) {
                err(errors, "INVALID_TYPE", jpath + ".value", "value option values must be numbers");
                continue;
              }
              if (typeof opt.label !== "string" || !opt.label.trim() || opt.label.length > LIMITS.max_label) {
                err(errors, "LABEL_TOO_LONG", jpath + ".label", "value option labels must be non-empty strings up to " + LIMITS.max_label + " characters");
                continue;
              }
              clean.push({ value: opt.value, label: opt.label });
            } else if (isNumber(opt)) {
              clean.push({ value: opt, label: formatNumber(opt) });
            } else {
              err(errors, "INVALID_TYPE", jpath, "option must be a number or object");
            }
          }
          if (!clean.length) return null;
          norm.options = clean;
        } else if (inputSpec && typeof inputSpec === "object") {
          Object.keys(inputSpec).forEach(function (key) {
            if (["min", "max", "step"].indexOf(key) < 0) {
              err(errors, "EXTRA_FIELD", path + ".input." + key, "unknown field: " + key);
            }
          });
          var stepV = inputSpec.step === undefined ? 1 : inputSpec.step;
          if (!isNumber(inputSpec.min) || !isNumber(inputSpec.max) || inputSpec.min >= inputSpec.max) {
            err(errors, "BAD_RANGE", path + ".input", "value input requires min < max");
            return null;
          }
          if (!isNumber(stepV) || stepV <= 0) {
            err(errors, "BAD_STEP", path + ".input.step", "value input step must be > 0");
            return null;
          }
          norm.input = { min: inputSpec.min, max: inputSpec.max, step: stepV };
        } else {
          err(errors, "INVALID_VALUE", path, "value interaction needs options or input");
          return null;
        }
      }
    }

    if ("readouts" in inter && inter.readouts !== null && inter.readouts !== undefined) {
      var readouts = inter.readouts;
      var rpath = path + ".readouts";
      if (!Array.isArray(readouts)) {
        err(errors, "INVALID_TYPE", rpath, "readouts must be an array");
        return null;
      }
      if (readouts.length > LIMITS.max_readouts) {
        err(errors, "TOO_MANY_READOUTS", rpath, "readouts exceeds " + LIMITS.max_readouts + " items");
        return null;
      }
      var cleanR = [];
      for (var rr = 0; rr < readouts.length; rr++) {
        var readout = readouts[rr];
        var jpath = rpath + "[" + rr + "]";
        if (!readout || typeof readout !== "object") {
          err(errors, "INVALID_TYPE", jpath, "readout must be an object");
          continue;
        }
        Object.keys(readout).forEach(function (key) {
          if (READOUT_KEYS.indexOf(key) < 0) {
            err(errors, "EXTRA_FIELD", jpath + "." + key, "unknown field: " + key);
          }
        });
        var rlabel = checkShortText(errors, readout.label, jpath, "label", LIMITS.max_sublabel, "LABEL_TOO_LONG");
        if (rlabel === null) continue;
        var rres = compileExpr(readout.expr, declaredParams);
        if (!rres.ok) {
          rres.errors.forEach(function (item) {
            var code = item.code === "UNKNOWN_PARAM" ? "UNKNOWN_PARAM" : "INVALID_EXPR";
            err(errors, code, jpath + ".expr", item.message);
          });
          continue;
        }
        cleanR.push({ label: rlabel, expr: readout.expr });
      }
      if (cleanR.length) norm.readouts = cleanR;
    }
    return norm;
  }

  function validateLessonImpl(lesson, sourceIds, verifiedCrop, requireComplete) {
    var errors = [];
    var pending = [];
    if (!lesson || typeof lesson !== "object") {
      err(errors, "INVALID_ROOT", "$", "lesson must be an object");
      return { ok: false, errors: errors, lesson: null, complete: false, pending_refs: pending };
    }
    var sourceSet = sourceIds === null || sourceIds === undefined ? null : sourceIds.slice();
    Object.keys(lesson).forEach(function (key) {
      if (LESSON_KEYS.indexOf(key) < 0) {
        err(errors, "EXTRA_FIELD", key, "unknown field: " + key);
      }
    });

    if ("v" in lesson) {
      if (!isNumber(lesson.v) || lesson.v !== 2) {
        err(errors, "INVALID_VERSION", "v", "v must be 2");
      }
    }

    var subject = null;
    if ("subject" in lesson) {
      subject = checkShortText(errors, lesson.subject, "subject", "subject", LIMITS.max_subject, "SUBJECT_TOO_LONG");
    } else if (requireComplete) {
      err(errors, "MISSING_FIELD", "subject", "missing field: subject");
    }

    if ("depth" in lesson && lesson.depth !== null && lesson.depth !== undefined) {
      if (DEPTHS.indexOf(lesson.depth) < 0) {
        err(errors, "UNKNOWN_DEPTH", "depth", "depth must be one of " + DEPTHS.join(", "));
      }
    }

    if ("anchor" in lesson && lesson.anchor !== null && lesson.anchor !== undefined) {
      var anchor = lesson.anchor;
      if (typeof anchor !== "string") {
        err(errors, "INVALID_TYPE", "anchor", "anchor must be a string");
      } else if (anchor === "selection") {
        if (!verifiedCrop) {
          err(errors, "INVALID_VALUE", "anchor", 'anchor "selection" requires a verified crop');
        }
      } else if (anchor !== "") {
        if (sourceSet !== null && sourceSet.indexOf(anchor) < 0) {
          err(errors, "UNRESOLVED_SOURCE", "anchor", "unknown source: " + anchor);
        }
      }
    }

    var beats = lesson.beats;
    if (!Array.isArray(beats)) {
      err(errors, "INVALID_TYPE", "beats", "beats must be an array");
      beats = [];
    } else {
      if (beats.length > LIMITS.max_beats) {
        err(errors, "TOO_MANY_BEATS", "beats", "beats exceeds " + LIMITS.max_beats + " items");
      }
      if (requireComplete && !beats.length) {
        err(errors, "EMPTY_LESSON", "beats", "a lesson needs at least one beat");
      }
    }

    // Pass 1: collect element ids and declared params for cross-references.
    var allElementIds = {};
    var declaredParams = {};
    beats.forEach(function (beat) {
      if (!beat || typeof beat !== "object") return;
      (beat.elements || []).forEach(function (elem) {
        if (elem && typeof elem === "object" && typeof elem.id === "string") {
          allElementIds[elem.id] = true;
        }
        // A partition declares its own control parameter.
        if (elem && typeof elem === "object" && elem.t === "partition" &&
            elem.groups && typeof elem.groups.param === "string") {
          declaredParams[elem.groups.param] = true;
        }
      });
      if (beat.interaction && typeof beat.interaction === "object" && typeof beat.interaction.param === "string") {
        declaredParams[beat.interaction.param] = true;
      }
    });
    beats.forEach(function (beat) {
      if (!beat || typeof beat !== "object") return;
      var inter = beat.interaction;
      if (!inter || typeof inter !== "object") return;
      var items = inter.options || inter.steps || [];
      if (!Array.isArray(items)) return;
      items.forEach(function (item) {
        if (item && typeof item === "object" && item.set && typeof item.set === "object") {
          Object.keys(item.set).forEach(function (key) {
            if (!declaredParams[key]) {
              if (requireComplete) {
                err(errors, "UNKNOWN_PARAM", "beats", "set target is not a declared param: " + key);
              } else {
                pending.push({ path: "set." + key, ref: key });
              }
            }
          });
        }
      });
    });

    var seenElementIds = {};
    var seenBeatIds = {};
    var normBeats = [];
    for (var i = 0; i < beats.length; i++) {
      var beat = beats[i];
      var bpath = "beats[" + i + "]";
      if (!beat || typeof beat !== "object") {
        err(errors, "INVALID_TYPE", bpath, "beat must be an object");
        continue;
      }
      Object.keys(beat).forEach(function (key) {
        if (BEAT_KEYS.indexOf(key) < 0) {
          err(errors, "EXTRA_FIELD", bpath + "." + key, "unknown field: " + key);
        }
      });
      var beatId = null;
      if (!("id" in beat)) {
        if (requireComplete) err(errors, "MISSING_FIELD", bpath + ".id", "missing field: id");
      } else {
        beatId = checkId(errors, beat.id, bpath);
        if (beatId !== null) {
          if (seenBeatIds[beatId]) {
            err(errors, "DUPLICATE_ID", bpath + ".id", "duplicate beat id: " + beatId);
          } else {
            seenBeatIds[beatId] = true;
          }
        }
      }
      var caption = null;
      if ("caption" in beat) {
        caption = checkShortText(errors, beat.caption, bpath, "caption", LIMITS.max_caption, "CAPTION_TOO_LONG");
      } else if (requireComplete) {
        err(errors, "MISSING_FIELD", bpath + ".caption", "missing field: caption");
      }
      var basisOk = false;
      if ("basis" in beat) {
        if (typeof beat.basis !== "string") {
          err(errors, "INVALID_TYPE", bpath + ".basis", "basis must be a string");
        } else if (BASES.indexOf(beat.basis) < 0) {
          err(errors, "UNKNOWN_BASIS", bpath + ".basis", "basis must be one of " + BASES.join(", "));
        } else {
          basisOk = true;
        }
      } else if (requireComplete) {
        err(errors, "MISSING_FIELD", bpath + ".basis", "missing field: basis");
      }
      if ("sources" in beat && beat.sources !== null && beat.sources !== undefined) {
        checkSources(errors, beat.sources, bpath, sourceSet);
      }
      var elements = beat.elements;
      var normElements = [];
      if (elements !== null && elements !== undefined) {
        if (!Array.isArray(elements)) {
          err(errors, "INVALID_TYPE", bpath + ".elements", "elements must be an array");
        } else {
          if (elements.length > LIMITS.max_elements) {
            err(errors, "TOO_MANY_ELEMENTS", bpath + ".elements", "elements exceeds " + LIMITS.max_elements + " items");
          }
          if (!elements.length && requireComplete) {
            err(errors, "INVALID_VALUE", bpath + ".elements", "a beat needs at least one element");
          }
          for (var j = 0; j < elements.length; j++) {
            var normElem = validateElement(
              errors, elements[j], bpath + ".elements[" + j + "]",
              seenElementIds, allElementIds, pending, requireComplete, declaredParams
            );
            if (normElem !== null) normElements.push(normElem);
          }
        }
      } else if (requireComplete) {
        err(errors, "MISSING_FIELD", bpath + ".elements", "missing field: elements");
      }
      if (i === 0 && requireComplete && !normElements.length) {
        err(errors, "INVALID_VALUE", bpath + ".elements", "the first beat must carry a visible element");
      }
      var normInter = null;
      // One control per beat: a partition's groups ARE the control.
      var hasPartition = (elements || []).some(function (e) {
        return e && typeof e === "object" && e.t === "partition";
      });
      if (hasPartition && "interaction" in beat && beat.interaction !== null && beat.interaction !== undefined) {
        err(errors, "INVALID_VALUE", bpath + ".interaction", "a beat with a partition must not declare another interaction");
      }
      if ("interaction" in beat && beat.interaction !== null && beat.interaction !== undefined) {
        normInter = validateInteraction(
          errors, beat.interaction, bpath + ".interaction",
          seenElementIds, allElementIds, declaredParams, pending, requireComplete
        );
      }
      var normBeat = {};
      if (beatId !== null) normBeat.id = beatId;
      if (caption !== null) normBeat.caption = caption;
      if (basisOk) normBeat.basis = beat.basis;
      if ("sources" in beat && Array.isArray(beat.sources)) normBeat.sources = beat.sources.slice();
      if (normElements.length) normBeat.elements = normElements;
      if (normInter !== null) normBeat.interaction = normInter;
      normBeats.push(normBeat);
    }

    var normClaims = [];
    if ("claims" in lesson && lesson.claims !== null && lesson.claims !== undefined) {
      var claims = lesson.claims;
      if (!Array.isArray(claims)) {
        err(errors, "INVALID_TYPE", "claims", "claims must be an array");
      } else {
        if (claims.length > LIMITS.max_claims) {
          err(errors, "TOO_MANY_CLAIMS", "claims", "claims exceeds " + LIMITS.max_claims + " items");
        }
        for (var ci = 0; ci < claims.length; ci++) {
          var claim = claims[ci];
          var cpath = "claims[" + ci + "]";
          if (!claim || typeof claim !== "object") {
            err(errors, "INVALID_TYPE", cpath, "claim must be an object");
            continue;
          }
          Object.keys(claim).forEach(function (key) {
            if (CLAIM_KEYS.indexOf(key) < 0) {
              err(errors, "EXTRA_FIELD", cpath + "." + key, "unknown field: " + key);
            }
          });
          var beatRef = claim.beat;
          if (typeof beatRef !== "string" || !beatRef.trim()) {
            err(errors, "INVALID_VALUE", cpath + ".beat", "claim needs a beat id");
            continue;
          }
          if (!seenBeatIds[beatRef]) {
            if (requireComplete) {
              err(errors, "UNKNOWN_REF", cpath + ".beat", "unknown beat: " + beatRef);
            } else {
              pending.push({ path: cpath + ".beat", ref: beatRef });
            }
          }
          var ctext = checkShortText(errors, claim.text, cpath, "text", LIMITS.max_claim_text, "CLAIM_TEXT_TOO_LONG");
          if (ctext === null) continue;
          var entry = { beat: beatRef, text: ctext };
          if ("basis" in claim && claim.basis !== null && claim.basis !== undefined) {
            if (BASES.indexOf(claim.basis) < 0) {
              err(errors, "UNKNOWN_BASIS", cpath + ".basis", "basis must be one of " + BASES.join(", "));
            } else {
              entry.basis = claim.basis;
            }
          }
          if ("sources" in claim && claim.sources !== null && claim.sources !== undefined) {
            checkSources(errors, claim.sources, cpath, sourceSet);
            entry.sources = claim.sources.slice();
          }
          normClaims.push(entry);
        }
      }
    }

    var normExpandable = [];
    if ("expandable" in lesson && lesson.expandable !== null && lesson.expandable !== undefined) {
      var expandable = lesson.expandable;
      if (!Array.isArray(expandable)) {
        err(errors, "INVALID_TYPE", "expandable", "expandable must be an array");
      } else {
        if (expandable.length > LIMITS.max_expandable) {
          err(errors, "TOO_MANY_EXPANDABLE", "expandable", "expandable exceeds " + LIMITS.max_expandable + " items");
        }
        for (var xi = 0; xi < expandable.length; xi++) {
          var topic = expandable[xi];
          if (typeof topic !== "string" || !topic.trim()) {
            err(errors, "INVALID_VALUE", "expandable[" + xi + "]", "topics must be non-empty strings");
          } else if (topic.length > LIMITS.max_topic) {
            err(errors, "TOPIC_TOO_LONG", "expandable[" + xi + "]", "topic exceeds " + LIMITS.max_topic + " characters");
          } else {
            normExpandable.push(topic);
          }
        }
      }
    }

    if (errors.length) {
      return { ok: false, errors: errors, lesson: null, complete: false, pending_refs: pending };
    }

    var normalized = { v: 2 };
    if (subject !== null) normalized.subject = subject;
    if ("depth" in lesson && lesson.depth !== null && lesson.depth !== undefined) normalized.depth = lesson.depth;
    if ("anchor" in lesson && lesson.anchor !== null && lesson.anchor !== undefined) normalized.anchor = lesson.anchor;
    if (normBeats.length) normalized.beats = normBeats;
    if (normClaims.length) normalized.claims = normClaims;
    if (normExpandable.length) normalized.expandable = normExpandable;

    var complete = !!(
      typeof lesson.subject === "string" && lesson.subject.trim() &&
      Array.isArray(lesson.beats) && lesson.beats.length &&
      lesson.beats.every(function (b) {
        return b && typeof b === "object" &&
          typeof b.caption === "string" && b.caption.trim() &&
          BASES.indexOf(b.basis) >= 0 &&
          Array.isArray(b.elements) && b.elements.length &&
          typeof b.id === "string";
      })
    );
    return { ok: true, errors: errors, lesson: normalized, complete: complete, pending_refs: pending };
  }

  function validateLesson(lesson, sourceIds, verifiedCrop) {
    return validateLessonImpl(lesson, sourceIds, verifiedCrop, true);
  }

  function validateLessonPrefix(lesson, sourceIds, verifiedCrop) {
    return validateLessonImpl(lesson, sourceIds, verifiedCrop, false);
  }

  function validateLessonUpdate(update, sourceIds, verifiedCrop) {
    var errors = [];
    if (!update || typeof update !== "object") {
      err(errors, "INVALID_ROOT", "$", "lesson update must be an object");
      return { ok: false, errors: errors, update: null };
    }
    Object.keys(update).forEach(function (key) {
      if (UPDATE_KEYS.indexOf(key) < 0) {
        err(errors, "EXTRA_FIELD", key, "unknown field: " + key);
      }
    });
    UPDATE_KEYS.forEach(function (field) {
      if (!(field in update)) {
        err(errors, "MISSING_FIELD", field, "missing field: " + field);
      }
    });

    if ("v" in update) {
      if (!isNumber(update.v) || update.v !== 2) {
        err(errors, "INVALID_VERSION", "v", "v must be 2");
      }
    }
    ["request_id", "lesson_id"].forEach(function (field) {
      if (field in update) {
        var value = update[field];
        if (typeof value !== "string") {
          err(errors, "INVALID_TYPE", field, field + " must be a string");
        } else if (value.length === 0 || value.length > LIMITS["max_" + field]) {
          err(errors, "INVALID_VALUE", field, field + " must be a non-empty string up to " + LIMITS["max_" + field] + " characters");
        }
      }
    });
    if ("rev" in update) {
      var rev = update.rev;
      if (!isNumber(rev)) {
        err(errors, "INVALID_TYPE", "rev", "rev must be a number");
      } else if (!isIntegerNumber(rev) || rev < 1) {
        err(errors, "INVALID_REV", "rev", "rev must be a positive integer");
      }
    }
    var phase = null;
    if ("phase" in update) {
      phase = update.phase;
      if (typeof phase !== "string" || PHASES.indexOf(phase) < 0) {
        err(errors, "UNKNOWN_PHASE", "phase", "phase must be one of preview, partial, complete");
      }
    }
    var finalValue = false;
    if ("final" in update) {
      if (typeof update.final !== "boolean") {
        err(errors, "INVALID_TYPE", "final", "final must be a boolean");
      } else {
        finalValue = update.final;
      }
    }

    var normalizedLesson = null;
    if ("lesson" in update) {
      var lesson = update.lesson;
      var requireComplete = finalValue && phase === "complete";
      var result = validateLessonImpl(lesson, sourceIds, verifiedCrop, requireComplete);
      result.errors.forEach(function (item) {
        var path = item.path === "$" ? "lesson" : "lesson." + item.path;
        err(errors, item.code, path, item.message);
      });
      if (result.ok) normalizedLesson = result.lesson;
      if (finalValue && result.ok) {
        var beats = (normalizedLesson && normalizedLesson.beats) || [];
        if (!beats.length || !(beats[0].elements || []).length) {
          err(errors, "EMPTY_LESSON", "lesson.beats", "a final update needs at least one paintable beat");
        }
      }
    }

    if (errors.length) return { ok: false, errors: errors, update: null };
    return {
      ok: true,
      errors: errors,
      update: {
        v: 2,
        request_id: update.request_id,
        lesson_id: update.lesson_id,
        rev: update.rev,
        phase: update.phase,
        final: update.final,
        lesson: normalizedLesson
      }
    };
  }

  return {
    VERSION: VERSION,
    LIMITS: LIMITS,
    BASES: BASES,
    PHASES: PHASES,
    DEPTHS: DEPTHS,
    REQUEST_KINDS: REQUEST_KINDS,
    ELEMENT_KINDS: ELEMENT_KINDS,
    INTERACTION_KINDS: INTERACTION_KINDS,
    ERROR_CODES: ERROR_CODES,
    EXPR_FUNCS: SUPPORTED_EXPR_FUNCS,
    EXPR_CONSTS: SUPPORTED_EXPR_CONSTS,
    LessonExprError: LessonExprError,
    validateSourceBlocks: validateSourceBlocks,
    validate_source_blocks: validateSourceBlocks,
    cropToScreen: cropToScreen,
    crop_to_screen: cropToScreen,
    compileExpr: compileExpr,
    evalExpr: evalExpr,
    evalExprSafe: evalExprSafe,
    validatePathD: validatePathD,
    validate_lesson: validateLesson,
    validateLesson: validateLesson,
    validateLessonPrefix: validateLessonPrefix,
    validate_lesson_prefix: validateLessonPrefix,
    validateLessonUpdate: validateLessonUpdate,
    validate_lesson_update: validateLessonUpdate
  };
});
