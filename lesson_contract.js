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
 *   validateLessonAsset(asset)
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
    max_caption_states: 6,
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
    max_expanded_marks: 64,
    max_prompt_ill: 420,
    min_prompt_ill: 6,
    max_alt: 160,
    max_src_chars: 2000000,
    max_asset_dim: 2048,
    max_regions: 8,
    max_flows: 6,
    max_region_label: 48,
    max_region_detail: 160,
    max_fills: 3,
    max_predict: 180,
    max_aha: 180,
    max_terms: 6,
    max_term_word: 40,
    max_stage_objects: 20,
    max_stage_dim: 500,
    max_stage_label: 40,
    max_species: 3,
    max_compartments: 2,
    max_compartment_label: 40,
    max_membrane_label: 48,
    max_flux_label: 48,
    max_panels: 4,
    min_panels: 2,
    max_panel_title: 48,
    max_panel_speech: 160,
    max_panel_quote: 140,
    max_panel_date: 24,
    max_artwork_shapes: 36,
    max_art_path_chars: 900,
    max_art_path_cmds: 96,
    max_art_points: 32,
    max_art_text: 40
  };

  var BASES = ["source", "background", "illustration", "interpretation"];
  var PHASES = ["preview", "partial", "complete"];
  var DEPTHS = ["simple", "relationship", "architecture", "simulation"];
  var REQUEST_KINDS = ["circle", "ask", "followup", "automatic"];
  var ELEMENT_KINDS = [
    "text", "node", "link", "equation", "plot", "matrix", "table", "sequence", "path",
    "note", "partition", "illustration", "particles", "stage", "storyboard",
    "artwork"
  ];
  var INTERACTION_KINDS = ["select", "step", "drag", "value"];
  var LINK_STYLES = ["solid", "dashed", "arrow", "arc"];
  var TEXT_STYLES = ["ink", "accent", "proposed"];
  var MARKS = ["underline", "circle"];
  var NOTE_STYLES = ["margin", "badge"];
  var CURVE_STYLES = ["solid", "dashed"];
  var MATRIX_MARK_KINDS = ["on", "off", "arc"];
  var NODE_SHAPES = ["box", "circle", "pill"];
  var NODE_ICONS = [
    "arrow", "atom", "battery", "bolt", "book", "brain", "bridge", "bulb",
    "cell", "chart", "chip", "clock", "cloud", "code", "coin", "compass",
    "crowd", "database", "dna", "droplet", "eye", "factory", "flag", "flame",
    "flask", "gear", "globe", "heart", "house", "key", "leaf", "lens",
    "lever", "lock", "magnet", "membrane", "molecule", "mountain", "music", "network",
    "person", "planet", "prism", "pulley", "scale", "scroll", "server", "shield",
    "ship", "speech", "stage", "star", "sun", "thermometer", "thought", "tree",
    "volcano", "water", "wave", "wind"
  ];
  var NODE_STYLES = ["editorial", "card", "glyph", "badge"];
  var ILLUSTRATION_STYLES = ["editorial_ink", "watercolor", "cutaway", "chalkboard", "storybook"];
  var ILLUSTRATION_ASPECTS = ["4:3", "16:9", "1:1"];
  var MEMBRANE_STYLES = ["selective", "solid", "open"];
  var STAGE_KINDS = [
    "circle", "rect", "bar", "triangle", "weight", "arrow", "spring", "ray",
    "lens", "prism", "wave", "bucket", "atom", "bond", "label"
  ];
  var STAGE_ANCHORS = ["center", "left", "right", "top", "bottom"];
  var STORYBOARD_LAYOUTS = ["split", "strip", "timeline"];
  var STORYBOARD_STATUSES = ["known", "hidden", "revealed", "active", "dim"];
  var DEPTH_TIERS = ["intuition", "mechanism", "formal"];
  var ARTWORK_SHAPE_KINDS = ["path", "polygon", "polyline", "rect", "circle", "ellipse", "line", "text"];
  var ARTWORK_BGS = ["none", "paper", "slate", "sky", "ocean", "earth"];
  var ARTWORK_DASHES = ["solid", "dashed", "dotted"];
  var ARTWORK_ANCHORS = ["start", "middle", "end"];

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
  var DATA_URL_RE = /^data:image\/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/;
  var ANCHOR_REF_RE = /^([A-Za-z][A-Za-z0-9_-]{0,31})\.(center|left|right|top|bottom)$/;
  var HEX_COLOR_RE = /^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/;
  var ART_PATH_CMD_RE = /[MmLlHhVvCcSsQqTtAaZz]/y;
  var ART_PATH_NUM_RE = /[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?/y;
  var ART_PATH_ARITY = { M: 2, L: 2, H: 1, V: 1, C: 6, S: 4, Q: 4, T: 2, A: 7, Z: 0 };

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
  function isPlainObject(v) {
    return v !== null && typeof v === "object" && !Array.isArray(v);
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

  function validateArtPathD(d) {
    if (typeof d !== "string" || !d.trim()) {
      return { ok: false, message: "art path d must be a non-empty string" };
    }
    var text = d.trim();
    if (text.length > LIMITS.max_art_path_chars) {
      return { ok: false, message: "art path exceeds " + LIMITS.max_art_path_chars + " characters" };
    }
    var pos = 0;
    var n = text.length;
    var cmds = 0;
    while (pos < n) {
      while (pos < n && /\s/.test(text.charAt(pos))) pos += 1;
      if (pos >= n) break;
      ART_PATH_CMD_RE.lastIndex = pos;
      var cm = ART_PATH_CMD_RE.exec(text);
      if (!cm) {
        return { ok: false, message: "invalid art path command at position " + (pos + 1) };
      }
      var cmd = cm[0];
      pos = ART_PATH_CMD_RE.lastIndex;
      cmds += 1;
      if (cmds === 1 && cmd !== "M" && cmd !== "m") {
        return { ok: false, message: "art path must start with M or m" };
      }
      if (cmds > LIMITS.max_art_path_cmds) {
        return { ok: false, message: "art path exceeds " + LIMITS.max_art_path_cmds + " commands" };
      }
      var arity = ART_PATH_ARITY[cmd.toUpperCase()];
      var nums = 0;
      var sawComma = false;
      while (pos < n) {
        while (pos < n && /\s/.test(text.charAt(pos))) pos += 1;
        if (pos >= n) break;
        if (text.charAt(pos) === ",") {
          if (nums === 0 || sawComma) {
            return { ok: false, message: "invalid comma in art path at position " + (pos + 1) };
          }
          sawComma = true;
          pos += 1;
          continue;
        }
        ART_PATH_NUM_RE.lastIndex = pos;
        var nm = ART_PATH_NUM_RE.exec(text);
        if (!nm) {
          if (sawComma) {
            return { ok: false, message: "trailing comma in art path at position " + (pos + 1) };
          }
          ART_PATH_CMD_RE.lastIndex = pos;
          if (ART_PATH_CMD_RE.exec(text)) break;
          return { ok: false, message: "invalid art path token at position " + (pos + 1) };
        }
        var rawNum = nm[0];
        var val = parseFloat(rawNum);
        if (!isFinite(val)) {
          return { ok: false, message: "art path coordinate is not finite" };
        }
        sawComma = false;
        nums += 1;
        pos = ART_PATH_NUM_RE.lastIndex;
      }
      if (arity === 0) {
        if (nums !== 0) {
          return { ok: false, message: cmd + " takes no arguments" };
        }
      } else if (nums === 0 || nums % arity !== 0) {
        return { ok: false, message: "command " + cmd + " requires multiples of " + arity + " numbers, got " + nums };
      }
    }
    if (cmds === 0) {
      return { ok: false, message: "art path must contain at least one command" };
    }
    return { ok: true, message: null };
  }

  /* ---------------- lesson validation ---------------- */

  var LESSON_KEYS = ["v", "subject", "depth", "anchor", "beats", "claims", "expandable"];
  var BEAT_KEYS = ["id", "caption", "basis", "sources", "elements", "interaction", "predict", "aha", "caption_states", "depth_tier", "terms"];
  var ELEM_COMMON = ["t", "id", "when", "tone"];
  var ELEM_KEYS = {
    text: ELEM_COMMON.concat(["text", "style", "mark"]),
    node: ELEM_COMMON.concat(["label", "shape", "icon", "style"]),
    link: ELEM_COMMON.concat(["from", "to", "style", "label"]),
    equation: ELEM_COMMON.concat(["expression", "highlight"]),
    plot: ELEM_COMMON.concat(["x", "y", "curves", "vlines", "hlines", "points", "animate", "fills"]),
    matrix: ELEM_COMMON.concat(["rows", "cols", "marks"]),
    table: ELEM_COMMON.concat(["title", "header", "rows"]),
    sequence: ELEM_COMMON.concat(["items", "emphasis", "dim"]),
    path: ELEM_COMMON.concat(["d", "fill", "stroke", "width", "label", "rotate", "style"]),
    note: ELEM_COMMON.concat(["target", "text", "style"]),
    partition: ELEM_COMMON.concat(["items", "itemLabel", "groupLabel", "groups", "readouts", "prompt"]),
    illustration: ELEM_COMMON.concat(["prompt", "style", "aspect", "alt", "src", "regions", "flows"]),
    particles: ELEM_COMMON.concat(["compartments", "membrane", "species", "flux"]),
    stage: ELEM_COMMON.concat(["width", "height", "objects"]),
    storyboard: ELEM_COMMON.concat(["layout", "panels"]),
    artwork: ELEM_COMMON.concat(["width", "height", "bg", "shapes", "regions", "flows"])
  };
  var INTERACTION_KEYS = ["kind", "id", "prompt"];
  var INTERACTION_EXTRA = ["options", "steps", "param", "min", "max", "step", "start", "unit", "input", "readouts"];
  var OPTION_KEYS = ["value", "label", "reveal", "highlight", "hide", "set"];
  var READOUT_KEYS = ["label", "expr"];
  var CLAIM_KEYS = ["beat", "text", "basis", "sources"];
  var UPDATE_KEYS = ["v", "request_id", "lesson_id", "rev", "phase", "final", "lesson"];
  var ASSET_REQUIRED_KEYS = ["v", "request_id", "lesson_id", "element_id", "data_url", "width", "height", "elapsed_ms", "cached"];
  var ASSET_KEYS = ASSET_REQUIRED_KEYS.concat(["alt", "style"]);
  var STAGE_NUMERIC_OR_EXPR = ["x", "y", "dx", "dy", "rotate", "scale", "length", "angle", "opacity"];
  var STAGE_POS_DIM = ["w", "h", "r"];
  var STAGE_OBJ_KEYS = [
    "id", "kind", "x", "y", "dx", "dy", "rotate", "scale", "length", "angle",
    "opacity", "w", "h", "r", "attach", "to", "tone", "style", "label", "when"
  ];
  var ART_SHAPE_KEYS = [
    "id", "kind", "region", "d", "points", "x", "y", "w", "h", "rx", "ry",
    "cx", "cy", "r", "x1", "y1", "x2", "y2", "text", "size", "anchor",
    "fill", "stroke", "stroke_width", "opacity", "dash", "dx", "dy",
    "rotate", "scale", "when"
  ];
  var ART_TRANSFORMS = ["dx", "dy", "rotate", "scale"];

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

  function checkTone(errors, value, path) {
    if (!isIntegerNumber(value) || value < 0 || value > 3) {
      err(errors, "INVALID_VALUE", path + ".tone", "tone must be an integer 0..3");
      return null;
    }
    return value;
  }

  function checkExprField(errors, value, path, allowedParams) {
    var res = compileExpr(value, allowedParams);
    if (!res.ok) {
      res.errors.forEach(function (item) {
        var code = item.code === "UNKNOWN_PARAM" ? "UNKNOWN_PARAM" : "INVALID_EXPR";
        err(errors, code, path, item.message);
      });
      return null;
    }
    return value;
  }

  function validateCaptionTemplate(errors, text, path, allowedParams) {
    var ok = true;
    var i = 0;
    while (true) {
      var openIdx = text.indexOf("{{", i);
      var closeIdx = text.indexOf("}}", i);
      if (closeIdx !== -1 && (openIdx === -1 || closeIdx < openIdx)) {
        err(errors, "INVALID_EXPR", path, "unmatched '}}' in caption template");
        return false;
      }
      if (openIdx === -1) return ok;
      var endIdx = text.indexOf("}}", openIdx + 2);
      if (endIdx === -1) {
        err(errors, "INVALID_EXPR", path, "unterminated '{{' in caption template");
        return false;
      }
      var inner = text.slice(openIdx + 2, endIdx);
      if (inner.indexOf("{{") !== -1) {
        err(errors, "INVALID_EXPR", path, "nested '{{' in caption template");
        ok = false;
      } else if (!inner.trim()) {
        err(errors, "INVALID_EXPR", path, "empty '{{}}' in caption template");
        ok = false;
      } else {
        var res = compileExpr(inner.trim(), allowedParams);
        if (!res.ok) {
          ok = false;
          res.errors.forEach(function (item) {
            var code = item.code === "UNKNOWN_PARAM" ? "UNKNOWN_PARAM" : "INVALID_EXPR";
            err(errors, code, path, item.message);
          });
        }
      }
      i = endIdx + 2;
    }
  }

  function checkDataUrl(errors, value, path) {
    if (typeof value !== "string") {
      err(errors, "INVALID_TYPE", path, "must be a string");
      return null;
    }
    if (value.length > LIMITS.max_src_chars) {
      err(errors, "INVALID_VALUE", path, "data URL exceeds " + LIMITS.max_src_chars + " characters");
      return null;
    }
    if (!DATA_URL_RE.test(value)) {
      err(errors, "INVALID_VALUE", path, "must be a valid base64 PNG, JPEG, or WebP data URL");
      return null;
    }
    return value;
  }

  function checkArtPaint(errors, value, path) {
    if (typeof value === "string") {
      if (value === "none" || HEX_COLOR_RE.test(value)) return { value: value, ok: true };
      err(errors, "INVALID_VALUE", path, "must be 'none', a tone 0..3, or a #RGB/#RRGGBB hex color");
      return { value: null, ok: false };
    }
    if (isIntegerNumber(value) && value >= 0 && value <= 3) return { value: value, ok: true };
    err(errors, "INVALID_VALUE", path, "must be 'none', a tone 0..3, or a #RGB/#RRGGBB hex color");
    return { value: null, ok: false };
  }

  function validateRegionsAndFlows(errors, elem, norm, path, allowedParams) {
    var seenRegionIds = Object.create(null);
    if ("regions" in elem && elem.regions !== null && elem.regions !== undefined) {
      var regions = elem.regions;
      var rpath = path + ".regions";
      if (!Array.isArray(regions)) {
        err(errors, "INVALID_TYPE", rpath, "regions must be an array");
      } else if (regions.length > LIMITS.max_regions) {
        err(errors, "INVALID_VALUE", rpath, "regions exceeds " + LIMITS.max_regions + " items");
      } else {
        var normRegions = [];
        for (var ri = 0; ri < regions.length; ri++) {
          var reg = regions[ri];
          var rjpath = rpath + "[" + ri + "]";
          if (!isPlainObject(reg)) {
            err(errors, "INVALID_TYPE", rjpath, "region must be an object");
            continue;
          }
          Object.keys(reg).forEach(function (key) {
            if (["id", "label", "x", "y", "tone", "detail", "when"].indexOf(key) < 0) {
              err(errors, "EXTRA_FIELD", rjpath + "." + key, "unknown field: " + key);
            }
          });
          var regOk = true;
          var rentry = {};
          if (!("id" in reg)) {
            err(errors, "MISSING_FIELD", rjpath + ".id", "missing field: id");
            regOk = false;
          } else {
            var rid = checkId(errors, reg.id, rjpath);
            if (rid === null) {
              regOk = false;
            } else if (seenRegionIds[rid]) {
              err(errors, "DUPLICATE_ID", rjpath + ".id", "duplicate region id: " + rid);
              regOk = false;
            } else {
              seenRegionIds[rid] = true;
              rentry.id = rid;
            }
          }
          if (!("label" in reg)) {
            err(errors, "MISSING_FIELD", rjpath + ".label", "missing field: label");
            regOk = false;
          } else {
            var rlabel = checkShortText(errors, reg.label, rjpath, "label", LIMITS.max_region_label, "LABEL_TOO_LONG");
            if (rlabel === null) regOk = false;
            else rentry.label = rlabel;
          }
          ["x", "y"].forEach(function (coord) {
            if (!(coord in reg)) {
              err(errors, "MISSING_FIELD", rjpath + "." + coord, "missing field: " + coord);
              regOk = false;
            } else if (!isNumber(reg[coord])) {
              err(errors, "INVALID_TYPE", rjpath + "." + coord, coord + " must be a finite number");
              regOk = false;
            } else if (reg[coord] < 0.04 || reg[coord] > 0.96) {
              err(errors, "BAD_RANGE", rjpath + "." + coord, coord + " must be between 0.04 and 0.96");
              regOk = false;
            } else {
              rentry[coord] = reg[coord];
            }
          });
          if ("tone" in reg && reg.tone !== null && reg.tone !== undefined) {
            var rtone = checkTone(errors, reg.tone, rjpath);
            if (rtone === null) regOk = false;
            else rentry.tone = rtone;
          }
          if ("detail" in reg && reg.detail !== null && reg.detail !== undefined) {
            var rdetail = checkShortText(errors, reg.detail, rjpath, "detail", LIMITS.max_region_detail, "TEXT_TOO_LONG");
            if (rdetail === null) regOk = false;
            else rentry.detail = rdetail;
          }
          if ("when" in reg && reg.when !== null && reg.when !== undefined) {
            var rwhen = checkExprField(errors, reg.when, rjpath + ".when", allowedParams);
            if (rwhen === null) regOk = false;
            else rentry.when = rwhen;
          }
          if (regOk) normRegions.push(rentry);
        }
        if (normRegions.length) norm.regions = normRegions;
      }
    }
    if ("flows" in elem && elem.flows !== null && elem.flows !== undefined) {
      var flows = elem.flows;
      var flpath = path + ".flows";
      if (!Array.isArray(flows)) {
        err(errors, "INVALID_TYPE", flpath, "flows must be an array");
      } else if (flows.length > LIMITS.max_flows) {
        err(errors, "INVALID_VALUE", flpath, "flows exceeds " + LIMITS.max_flows + " items");
      } else {
        var normFlows = [];
        for (var fli = 0; fli < flows.length; fli++) {
          var flow = flows[fli];
          var fljpath = flpath + "[" + fli + "]";
          if (!isPlainObject(flow)) {
            err(errors, "INVALID_TYPE", fljpath, "flow must be an object");
            continue;
          }
          Object.keys(flow).forEach(function (key) {
            if (["from", "to", "label", "tone", "speed", "when"].indexOf(key) < 0) {
              err(errors, "EXTRA_FIELD", fljpath + "." + key, "unknown field: " + key);
            }
          });
          var flowOk = true;
          var flentry = {};
          ["from", "to"].forEach(function (end) {
            if (!(end in flow)) {
              err(errors, "MISSING_FIELD", fljpath + "." + end, "missing field: " + end);
              flowOk = false;
            } else if (typeof flow[end] !== "string") {
              err(errors, "INVALID_TYPE", fljpath + "." + end, end + " must be a string");
              flowOk = false;
            } else if (!seenRegionIds[flow[end]]) {
              err(errors, "UNKNOWN_REF", fljpath + "." + end, "unknown region: " + flow[end]);
              flowOk = false;
            } else {
              flentry[end] = flow[end];
            }
          });
          if ("label" in flow && flow.label !== null && flow.label !== undefined) {
            var fllabel = checkShortText(errors, flow.label, fljpath, "label", LIMITS.max_sublabel, "LABEL_TOO_LONG");
            if (fllabel === null) flowOk = false;
            else flentry.label = fllabel;
          }
          if ("tone" in flow && flow.tone !== null && flow.tone !== undefined) {
            var fltone = checkTone(errors, flow.tone, fljpath);
            if (fltone === null) flowOk = false;
            else flentry.tone = fltone;
          }
          ["speed", "when"].forEach(function (exprField) {
            if (exprField in flow && flow[exprField] !== null && flow[exprField] !== undefined) {
              var evalStr = checkExprField(errors, flow[exprField], fljpath + "." + exprField, allowedParams);
              if (evalStr === null) flowOk = false;
              else flentry[exprField] = evalStr;
            }
          });
          if (flowOk) normFlows.push(flentry);
        }
        if (normFlows.length) norm.flows = normFlows;
      }
    }
    return seenRegionIds;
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
      if ("icon" in elem && elem.icon !== null && elem.icon !== undefined) {
        if (typeof elem.icon !== "string" || NODE_ICONS.indexOf(elem.icon) < 0) {
          err(errors, "INVALID_VALUE", path + ".icon", "icon must be one of " + NODE_ICONS.join(", "));
        } else {
          norm.icon = elem.icon;
        }
      }
      if ("style" in elem && elem.style !== null && elem.style !== undefined) {
        if (typeof elem.style !== "string" || NODE_STYLES.indexOf(elem.style) < 0) {
          err(errors, "INVALID_VALUE", path + ".style", "style must be one of " + NODE_STYLES.join(", "));
        } else {
          norm.style = elem.style;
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
      var animate = false;
      if ("animate" in elem && elem.animate !== null && elem.animate !== undefined) {
        if (typeof elem.animate !== "boolean") {
          err(errors, "INVALID_TYPE", path + ".animate", "animate must be a boolean");
        } else {
          animate = elem.animate;
          norm.animate = animate;
        }
      }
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
      // When animate is strictly true, "t" is also bound.
      var plotParams = Object.assign(Object.create(null), allowedParams || {}, { x: true });
      var fillParams = Object.assign(Object.create(null), allowedParams || {});
      if (animate) {
        plotParams.t = true;
        fillParams.t = true;
      }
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
      if ("fills" in elem && elem.fills !== null && elem.fills !== undefined) {
        var fills = elem.fills;
        var fpath = path + ".fills";
        if (!Array.isArray(fills)) {
          err(errors, "INVALID_TYPE", fpath, "fills must be an array");
        } else if (fills.length > LIMITS.max_fills) {
          err(errors, "INVALID_VALUE", fpath, "fills exceeds " + LIMITS.max_fills + " items");
        } else {
          var cleanFills = [];
          for (var fi = 0; fi < fills.length; fi++) {
            var fill = fills[fi];
            var fipath = fpath + "[" + fi + "]";
            if (!isPlainObject(fill)) {
              err(errors, "INVALID_TYPE", fipath, "fill must be an object");
              continue;
            }
            Object.keys(fill).forEach(function (key) {
              if (["between", "from", "to", "tone", "label"].indexOf(key) < 0) {
                err(errors, "EXTRA_FIELD", fipath + "." + key, "unknown field: " + key);
              }
            });
            var fillOk = true;
            var fentry = {};
            if (!("between" in fill)) {
              err(errors, "MISSING_FIELD", fipath + ".between", "missing field: between");
              fillOk = false;
            } else {
              var between = fill.between;
              if (!Array.isArray(between)) {
                err(errors, "INVALID_TYPE", fipath + ".between", "between must be an array");
                fillOk = false;
              } else if (between.length !== 2) {
                err(errors, "INVALID_VALUE", fipath + ".between", "between must have exactly 2 items");
                fillOk = false;
              } else {
                var b0 = between[0];
                var b1 = between[1];
                if (!isIntegerNumber(b0) || b0 < 0 || b0 >= normCurves.length) {
                  err(errors, "INVALID_VALUE", fipath + ".between[0]", "curve index out of range");
                  fillOk = false;
                }
                if (b1 !== null && (!isIntegerNumber(b1) || b1 < 0 || b1 >= normCurves.length)) {
                  err(errors, "INVALID_VALUE", fipath + ".between[1]", "curve index out of range or null");
                  fillOk = false;
                }
                if (fillOk) {
                  fentry.between = [b0, b1 === null ? null : b1];
                }
              }
            }
            ["from", "to"].forEach(function (boundField) {
              if (boundField in fill && fill[boundField] !== null && fill[boundField] !== undefined) {
                var bval = checkExprField(errors, fill[boundField], fipath + "." + boundField, fillParams);
                if (bval === null) {
                  fillOk = false;
                } else {
                  fentry[boundField] = bval;
                }
              }
            });
            if ("tone" in fill && fill.tone !== null && fill.tone !== undefined) {
              var ftone = checkTone(errors, fill.tone, fipath);
              if (ftone === null) {
                fillOk = false;
              } else {
                fentry.tone = ftone;
              }
            }
            if ("label" in fill && fill.label !== null && fill.label !== undefined) {
              var flabel = checkShortText(errors, fill.label, fipath, "label", LIMITS.max_sublabel, "LABEL_TOO_LONG");
              if (flabel === null) {
                fillOk = false;
              } else {
                fentry.label = flabel;
              }
            }
            if (fillOk) cleanFills.push(fentry);
          }
          if (cleanFills.length) norm.fills = cleanFills;
        }
      }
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
          var allowedKeys = (listName === "vlines" || listName === "hlines") ? ["at", "label", "style", "draggable"] : ["x", "y", "label"];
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
            if (!failed && "draggable" in item && item.draggable !== null && item.draggable !== undefined) {
              if (typeof item.draggable !== "boolean") {
                err(errors, "INVALID_TYPE", ipath + ".draggable", "draggable must be a boolean");
              } else {
                entry.draggable = item.draggable;
              }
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
    } else if (kind === "table") {
      var tableHeader = elem.header;
      var tableRows = elem.rows;
      if (!Array.isArray(tableHeader) || !tableHeader.length) {
        err(errors, "INVALID_VALUE", path + ".header", "table requires at least one column header");
        return null;
      }
      if (!Array.isArray(tableRows) || !tableRows.length) {
        err(errors, "INVALID_VALUE", path + ".rows", "table requires at least one row");
        return null;
      }
      if (tableHeader.length > LIMITS.max_cols) {
        err(errors, "TOO_MANY_COLS", path + ".header", "header exceeds " + LIMITS.max_cols + " columns");
      }
      if (tableRows.length > LIMITS.max_rows) {
        err(errors, "TOO_MANY_ROWS", path + ".rows", "rows exceeds " + LIMITS.max_rows + " rows");
      }
      var cleanTableHeader = [];
      for (var th = 0; th < tableHeader.length; th++) {
        if (typeof tableHeader[th] !== "string" || !tableHeader[th].trim() || Array.from(tableHeader[th]).length > LIMITS.max_sublabel) {
          err(errors, "LABEL_TOO_LONG", path + ".header[" + th + "]", "table headers must be non-empty strings up to " + LIMITS.max_sublabel + " characters");
          return null;
        }
        cleanTableHeader.push(tableHeader[th]);
      }
      var cleanTableRows = [];
      for (var tr = 0; tr < tableRows.length; tr++) {
        var rowPath = path + ".rows[" + tr + "]";
        if (!Array.isArray(tableRows[tr]) || tableRows[tr].length !== tableHeader.length) {
          err(errors, "INVALID_VALUE", rowPath, "table row must be an array with one cell per column");
          return null;
        }
        var cleanTableRow = [];
        for (var tc = 0; tc < tableRows[tr].length; tc++) {
          if (typeof tableRows[tr][tc] !== "string" || Array.from(tableRows[tr][tc]).length > LIMITS.max_sublabel) {
            err(errors, "LABEL_TOO_LONG", rowPath + "[" + tc + "]", "table cells must be strings up to " + LIMITS.max_sublabel + " characters");
            return null;
          }
          cleanTableRow.push(tableRows[tr][tc]);
        }
        cleanTableRows.push(cleanTableRow);
      }
      if ("title" in elem && elem.title !== null && elem.title !== undefined) {
        if (typeof elem.title !== "string" || Array.from(elem.title).length > LIMITS.max_sublabel) {
          err(errors, "LABEL_TOO_LONG", path + ".title", "table title must be a string up to " + LIMITS.max_sublabel + " characters");
          return null;
        }
        if (elem.title.trim()) norm.title = elem.title;
      }
      norm.header = cleanTableHeader;
      norm.rows = cleanTableRows;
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
    } else if (kind === "illustration") {
      if (!("prompt" in elem)) {
        err(errors, "MISSING_FIELD", path + ".prompt", "missing field: prompt");
        return null;
      }
      var promptRaw = elem.prompt;
      if (typeof promptRaw !== "string") {
        err(errors, "INVALID_TYPE", path + ".prompt", "prompt must be a string");
        return null;
      }
      var promptStr = promptRaw.trim();
      if (promptStr.length < LIMITS.min_prompt_ill) {
        err(errors, "INVALID_VALUE", path + ".prompt", "prompt must be at least " + LIMITS.min_prompt_ill + " characters");
        return null;
      }
      if (promptStr.length > LIMITS.max_prompt_ill) {
        err(errors, "PROMPT_TOO_LONG", path + ".prompt", "prompt exceeds " + LIMITS.max_prompt_ill + " characters");
        return null;
      }
      norm.prompt = promptStr;
      if ("style" in elem && elem.style !== null && elem.style !== undefined) {
        if (typeof elem.style !== "string" || ILLUSTRATION_STYLES.indexOf(elem.style) < 0) {
          err(errors, "INVALID_VALUE", path + ".style", "style must be one of " + ILLUSTRATION_STYLES.join(", "));
        } else {
          norm.style = elem.style;
        }
      }
      if ("aspect" in elem && elem.aspect !== null && elem.aspect !== undefined) {
        if (typeof elem.aspect !== "string" || ILLUSTRATION_ASPECTS.indexOf(elem.aspect) < 0) {
          err(errors, "INVALID_VALUE", path + ".aspect", "aspect must be one of " + ILLUSTRATION_ASPECTS.join(", "));
        } else {
          norm.aspect = elem.aspect;
        }
      }
      if ("alt" in elem && elem.alt !== null && elem.alt !== undefined) {
        var ialt = checkShortText(errors, elem.alt, path, "alt", LIMITS.max_alt, "TEXT_TOO_LONG", true);
        if (ialt !== null) norm.alt = ialt;
      }
      if ("src" in elem && elem.src !== null && elem.src !== undefined) {
        var isrc = checkDataUrl(errors, elem.src, path + ".src");
        if (isrc !== null) norm.src = isrc;
      }
      validateRegionsAndFlows(errors, elem, norm, path, allowedParams);
    } else if (kind === "particles") {
      var compCount = 0;
      if (!("compartments" in elem)) {
        err(errors, "MISSING_FIELD", path + ".compartments", "missing field: compartments");
      } else {
        var comps = elem.compartments;
        var cpath = path + ".compartments";
        if (!Array.isArray(comps)) {
          err(errors, "INVALID_TYPE", cpath, "compartments must be an array");
        } else if (comps.length < 1 || comps.length > LIMITS.max_compartments) {
          err(errors, "BAD_RANGE", cpath, "compartments must have 1.." + LIMITS.max_compartments + " items");
        } else {
          compCount = comps.length;
          var seenCompIds = Object.create(null);
          var normComps = [];
          for (var cpi = 0; cpi < comps.length; cpi++) {
            var comp = comps[cpi];
            var cpjpath = cpath + "[" + cpi + "]";
            if (!isPlainObject(comp)) {
              err(errors, "INVALID_TYPE", cpjpath, "compartment must be an object");
              continue;
            }
            Object.keys(comp).forEach(function (key) {
              if (["id", "label", "tone"].indexOf(key) < 0) {
                err(errors, "EXTRA_FIELD", cpjpath + "." + key, "unknown field: " + key);
              }
            });
            var compOk = true;
            var centry = {};
            if (!("id" in comp)) {
              err(errors, "MISSING_FIELD", cpjpath + ".id", "missing field: id");
              compOk = false;
            } else {
              var cid = checkId(errors, comp.id, cpjpath);
              if (cid === null) {
                compOk = false;
              } else if (seenCompIds[cid]) {
                err(errors, "DUPLICATE_ID", cpjpath + ".id", "duplicate compartment id: " + cid);
                compOk = false;
              } else {
                seenCompIds[cid] = true;
                centry.id = cid;
              }
            }
            if (!("label" in comp)) {
              err(errors, "MISSING_FIELD", cpjpath + ".label", "missing field: label");
              compOk = false;
            } else {
              var clabel = checkShortText(errors, comp.label, cpjpath, "label", LIMITS.max_compartment_label, "LABEL_TOO_LONG");
              if (clabel === null) compOk = false;
              else centry.label = clabel;
            }
            if ("tone" in comp && comp.tone !== null && comp.tone !== undefined) {
              var ctone = checkTone(errors, comp.tone, cpjpath);
              if (ctone === null) compOk = false;
              else centry.tone = ctone;
            }
            if (compOk) normComps.push(centry);
          }
          if (normComps.length) norm.compartments = normComps;
        }
      }
      if ("membrane" in elem && elem.membrane !== null && elem.membrane !== undefined) {
        var memb = elem.membrane;
        var mpath = path + ".membrane";
        if (!isPlainObject(memb)) {
          err(errors, "INVALID_TYPE", mpath, "membrane must be an object");
        } else {
          if (compCount !== 2) {
            err(errors, "INVALID_VALUE", mpath, "membrane requires exactly 2 compartments");
          }
          Object.keys(memb).forEach(function (key) {
            if (["style", "pores", "label"].indexOf(key) < 0) {
              err(errors, "EXTRA_FIELD", mpath + "." + key, "unknown field: " + key);
            }
          });
          var membOk = true;
          var mentry = {};
          if (memb.style === null || memb.style === undefined) {
            mentry.style = "selective";
          } else if (typeof memb.style !== "string" || MEMBRANE_STYLES.indexOf(memb.style) < 0) {
            err(errors, "INVALID_VALUE", mpath + ".style", "style must be one of " + MEMBRANE_STYLES.join(", "));
            membOk = false;
          } else {
            mentry.style = memb.style;
          }
          if ("pores" in memb && memb.pores !== null && memb.pores !== undefined) {
            if (!isIntegerNumber(memb.pores) || memb.pores < 2 || memb.pores > 8) {
              err(errors, "BAD_RANGE", mpath + ".pores", "pores must be an integer 2..8");
              membOk = false;
            } else {
              mentry.pores = memb.pores;
            }
          }
          if ("label" in memb && memb.label !== null && memb.label !== undefined) {
            var mlabel = checkShortText(errors, memb.label, mpath, "label", LIMITS.max_membrane_label, "LABEL_TOO_LONG");
            if (mlabel === null) membOk = false;
            else mentry.label = mlabel;
          }
          if (membOk && compCount === 2) norm.membrane = mentry;
        }
      }
      if (!("species" in elem)) {
        err(errors, "MISSING_FIELD", path + ".species", "missing field: species");
      } else {
        var speciesList = elem.species;
        var spath = path + ".species";
        if (!Array.isArray(speciesList)) {
          err(errors, "INVALID_TYPE", spath, "species must be an array");
        } else if (speciesList.length < 1 || speciesList.length > LIMITS.max_species) {
          err(errors, "BAD_RANGE", spath, "species must have 1.." + LIMITS.max_species + " items");
        } else {
          var seenSpeciesIds = Object.create(null);
          var normSpecies = [];
          for (var spi = 0; spi < speciesList.length; spi++) {
            var sp = speciesList[spi];
            var spjpath = spath + "[" + spi + "]";
            if (!isPlainObject(sp)) {
              err(errors, "INVALID_TYPE", spjpath, "species entry must be an object");
              continue;
            }
            Object.keys(sp).forEach(function (key) {
              if (["id", "label", "radius", "tone", "crosses", "counts", "speed"].indexOf(key) < 0) {
                err(errors, "EXTRA_FIELD", spjpath + "." + key, "unknown field: " + key);
              }
            });
            var spOk = true;
            var sentry = {};
            if (!("id" in sp)) {
              err(errors, "MISSING_FIELD", spjpath + ".id", "missing field: id");
              spOk = false;
            } else {
              var sid = checkId(errors, sp.id, spjpath);
              if (sid === null) {
                spOk = false;
              } else if (seenSpeciesIds[sid]) {
                err(errors, "DUPLICATE_ID", spjpath + ".id", "duplicate species id: " + sid);
                spOk = false;
              } else {
                seenSpeciesIds[sid] = true;
                sentry.id = sid;
              }
            }
            if (!("label" in sp)) {
              err(errors, "MISSING_FIELD", spjpath + ".label", "missing field: label");
              spOk = false;
            } else {
              var splabel = checkShortText(errors, sp.label, spjpath, "label", LIMITS.max_sublabel, "LABEL_TOO_LONG");
              if (splabel === null) spOk = false;
              else sentry.label = splabel;
            }
            if (!("radius" in sp)) {
              err(errors, "MISSING_FIELD", spjpath + ".radius", "missing field: radius");
              spOk = false;
            } else if (!isNumber(sp.radius)) {
              err(errors, "INVALID_TYPE", spjpath + ".radius", "radius must be a finite number");
              spOk = false;
            } else if (sp.radius < 2 || sp.radius > 14) {
              err(errors, "BAD_RANGE", spjpath + ".radius", "radius must be between 2 and 14");
              spOk = false;
            } else {
              sentry.radius = sp.radius;
            }
            if ("tone" in sp && sp.tone !== null && sp.tone !== undefined) {
              var stone = checkTone(errors, sp.tone, spjpath);
              if (stone === null) spOk = false;
              else sentry.tone = stone;
            }
            if ("crosses" in sp && sp.crosses !== null && sp.crosses !== undefined) {
              if (typeof sp.crosses !== "boolean") {
                err(errors, "INVALID_TYPE", spjpath + ".crosses", "crosses must be a boolean");
                spOk = false;
              } else {
                sentry.crosses = sp.crosses;
              }
            } else {
              sentry.crosses = false;
            }
            if (!("counts" in sp)) {
              err(errors, "MISSING_FIELD", spjpath + ".counts", "missing field: counts");
              spOk = false;
            } else if (!Array.isArray(sp.counts)) {
              err(errors, "INVALID_TYPE", spjpath + ".counts", "counts must be an array");
              spOk = false;
            } else {
              var counts = sp.counts;
              if (compCount > 0 && counts.length !== compCount) {
                err(errors, "INVALID_VALUE", spjpath + ".counts", "counts length must match compartments count (" + compCount + ")");
                spOk = false;
              }
              var cleanCounts = [];
              for (var ci = 0; ci < counts.length; ci++) {
                var cval = checkExprField(errors, counts[ci], spjpath + ".counts[" + ci + "]", allowedParams);
                if (cval === null) spOk = false;
                else cleanCounts.push(cval);
              }
              if (spOk) sentry.counts = cleanCounts;
            }
            if ("speed" in sp && sp.speed !== null && sp.speed !== undefined) {
              var sspeed = checkExprField(errors, sp.speed, spjpath + ".speed", allowedParams);
              if (sspeed === null) spOk = false;
              else sentry.speed = sspeed;
            }
            if (spOk) normSpecies.push(sentry);
          }
          if (normSpecies.length) norm.species = normSpecies;
        }
      }
      if ("flux" in elem && elem.flux !== null && elem.flux !== undefined) {
        var flux = elem.flux;
        var fxpath = path + ".flux";
        if (!isPlainObject(flux)) {
          err(errors, "INVALID_TYPE", fxpath, "flux must be an object");
        } else {
          Object.keys(flux).forEach(function (key) {
            if (["expr", "label"].indexOf(key) < 0) {
              err(errors, "EXTRA_FIELD", fxpath + "." + key, "unknown field: " + key);
            }
          });
          var fluxOk = true;
          var fxentry = {};
          if (!("expr" in flux)) {
            err(errors, "MISSING_FIELD", fxpath + ".expr", "missing field: expr");
            fluxOk = false;
          } else {
            var fxexpr = checkExprField(errors, flux.expr, fxpath + ".expr", allowedParams);
            if (fxexpr === null) fluxOk = false;
            else fxentry.expr = fxexpr;
          }
          if ("label" in flux && flux.label !== null && flux.label !== undefined) {
            var fxlabel = checkShortText(errors, flux.label, fxpath, "label", LIMITS.max_flux_label, "LABEL_TOO_LONG");
            if (fxlabel === null) fluxOk = false;
            else fxentry.label = fxlabel;
          }
          if (fluxOk) norm.flux = fxentry;
        }
      }
    } else if (kind === "stage") {
      var width = 360;
      if ("width" in elem && elem.width !== null && elem.width !== undefined) {
        if (!isNumber(elem.width)) {
          err(errors, "INVALID_TYPE", path + ".width", "width must be a finite number");
        } else if (elem.width < 120 || elem.width > 560) {
          err(errors, "BAD_RANGE", path + ".width", "width must be between 120 and 560");
        } else {
          width = elem.width;
        }
      }
      var height = 220;
      if ("height" in elem && elem.height !== null && elem.height !== undefined) {
        if (!isNumber(elem.height)) {
          err(errors, "INVALID_TYPE", path + ".height", "height must be a finite number");
        } else if (elem.height < 80 || elem.height > 360) {
          err(errors, "BAD_RANGE", path + ".height", "height must be between 80 and 360");
        } else {
          height = elem.height;
        }
      }
      norm.width = width;
      norm.height = height;
      if (!("objects" in elem)) {
        err(errors, "MISSING_FIELD", path + ".objects", "missing field: objects");
      } else {
        var objects = elem.objects;
        var opath = path + ".objects";
        if (!Array.isArray(objects)) {
          err(errors, "INVALID_TYPE", opath, "objects must be an array");
        } else if (objects.length < 1 || objects.length > LIMITS.max_stage_objects) {
          err(errors, "BAD_RANGE", opath, "objects must have 1.." + LIMITS.max_stage_objects + " items");
        } else {
          var seenEarlierIds = Object.create(null);
          var allStageIds = Object.create(null);
          var pendingTo = [];
          var normObjects = [];
          for (var oi = 0; oi < objects.length; oi++) {
            var obj = objects[oi];
            var ojpath = opath + "[" + oi + "]";
            if (!isPlainObject(obj)) {
              err(errors, "INVALID_TYPE", ojpath, "stage object must be an object");
              continue;
            }
            Object.keys(obj).forEach(function (key) {
              if (STAGE_OBJ_KEYS.indexOf(key) < 0) {
                err(errors, "EXTRA_FIELD", ojpath + "." + key, "unknown field: " + key);
              }
            });
            var objOk = true;
            var oentry = {};
            var oid = null;
            if (!("id" in obj)) {
              err(errors, "MISSING_FIELD", ojpath + ".id", "missing field: id");
              objOk = false;
            } else {
              oid = checkId(errors, obj.id, ojpath);
              if (oid === null) {
                objOk = false;
              } else if (allStageIds[oid]) {
                err(errors, "DUPLICATE_ID", ojpath + ".id", "duplicate stage object id: " + oid);
                objOk = false;
              } else {
                oentry.id = oid;
              }
            }
            if (!("kind" in obj)) {
              err(errors, "MISSING_FIELD", ojpath + ".kind", "missing field: kind");
              objOk = false;
            } else if (typeof obj.kind !== "string" || STAGE_KINDS.indexOf(obj.kind) < 0) {
              err(errors, "INVALID_VALUE", ojpath + ".kind", "kind must be one of " + STAGE_KINDS.join(", "));
              objOk = false;
            } else {
              oentry.kind = obj.kind;
            }
            STAGE_NUMERIC_OR_EXPR.forEach(function (field) {
              if (field in obj && obj[field] !== null && obj[field] !== undefined) {
                var val = obj[field];
                if (isNumber(val)) {
                  oentry[field] = val;
                } else if (typeof val === "string") {
                  var compiled = checkExprField(errors, val, ojpath + "." + field, allowedParams);
                  if (compiled === null) objOk = false;
                  else oentry[field] = compiled;
                } else {
                  err(errors, "INVALID_TYPE", ojpath + "." + field, field + " must be a finite number or expression string");
                  objOk = false;
                }
              }
            });
            STAGE_POS_DIM.forEach(function (dimField) {
              if (dimField in obj && obj[dimField] !== null && obj[dimField] !== undefined) {
                var dval = obj[dimField];
                if (!isNumber(dval)) {
                  err(errors, "INVALID_TYPE", ojpath + "." + dimField, dimField + " must be a finite number");
                  objOk = false;
                } else if (dval <= 0 || dval > LIMITS.max_stage_dim) {
                  err(errors, "BAD_RANGE", ojpath + "." + dimField, dimField + " must be > 0 and <= " + LIMITS.max_stage_dim);
                  objOk = false;
                } else {
                  oentry[dimField] = dval;
                }
              }
            });
            if ("attach" in obj && obj.attach !== null && obj.attach !== undefined) {
              var attach = obj.attach;
              if (typeof attach !== "string") {
                err(errors, "INVALID_TYPE", ojpath + ".attach", "attach must be a string");
                objOk = false;
              } else {
                var am = ANCHOR_REF_RE.exec(attach);
                if (!am) {
                  err(errors, "INVALID_VALUE", ojpath + ".attach", "attach must match objId.anchor");
                  objOk = false;
                } else if (!seenEarlierIds[am[1]]) {
                  err(errors, "UNKNOWN_REF", ojpath + ".attach", "attach must reference an earlier object: " + am[1]);
                  objOk = false;
                } else {
                  oentry.attach = attach;
                }
              }
            }
            if ("to" in obj && obj.to !== null && obj.to !== undefined) {
              var toRef = obj.to;
              if (typeof toRef !== "string") {
                err(errors, "INVALID_TYPE", ojpath + ".to", "to must be a string");
                objOk = false;
              } else {
                var tm = ANCHOR_REF_RE.exec(toRef);
                if (!tm) {
                  err(errors, "INVALID_VALUE", ojpath + ".to", "to must match objId.anchor");
                  objOk = false;
                } else {
                  pendingTo.push([ojpath + ".to", tm[1]]);
                  oentry.to = toRef;
                }
              }
            }
            if ("tone" in obj && obj.tone !== null && obj.tone !== undefined) {
              var otone = checkTone(errors, obj.tone, ojpath);
              if (otone === null) objOk = false;
              else oentry.tone = otone;
            }
            if ("style" in obj && obj.style !== null && obj.style !== undefined) {
              if (typeof obj.style !== "string" || CURVE_STYLES.indexOf(obj.style) < 0) {
                err(errors, "INVALID_VALUE", ojpath + ".style", "style must be solid or dashed");
                objOk = false;
              } else {
                oentry.style = obj.style;
              }
            }
            if ("label" in obj && obj.label !== null && obj.label !== undefined) {
              var olabel = checkShortText(errors, obj.label, ojpath, "label", LIMITS.max_stage_label, "LABEL_TOO_LONG");
              if (olabel === null) objOk = false;
              else oentry.label = olabel;
            }
            if ("when" in obj && obj.when !== null && obj.when !== undefined) {
              var owhen = checkExprField(errors, obj.when, ojpath + ".when", allowedParams);
              if (owhen === null) objOk = false;
              else oentry.when = owhen;
            }
            if (oid !== null && !allStageIds[oid]) {
              seenEarlierIds[oid] = true;
              allStageIds[oid] = true;
            }
            if (objOk) normObjects.push(oentry);
          }
          pendingTo.forEach(function (pair) {
            if (!allStageIds[pair[1]]) {
              err(errors, "UNKNOWN_REF", pair[0], "unknown stage object: " + pair[1]);
            }
          });
          if (normObjects.length) norm.objects = normObjects;
        }
      }
    } else if (kind === "storyboard") {
      var layout = "split";
      if ("layout" in elem && elem.layout !== null && elem.layout !== undefined) {
        if (typeof elem.layout !== "string" || STORYBOARD_LAYOUTS.indexOf(elem.layout) < 0) {
          err(errors, "INVALID_VALUE", path + ".layout", "layout must be one of " + STORYBOARD_LAYOUTS.join(", "));
        } else {
          layout = elem.layout;
        }
      }
      norm.layout = layout;
      if (!("panels" in elem)) {
        err(errors, "MISSING_FIELD", path + ".panels", "missing field: panels");
      } else {
        var panels = elem.panels;
        var ppath = path + ".panels";
        if (!Array.isArray(panels)) {
          err(errors, "INVALID_TYPE", ppath, "panels must be an array");
        } else if (panels.length < LIMITS.min_panels || panels.length > LIMITS.max_panels) {
          err(errors, "BAD_RANGE", ppath, "panels must have " + LIMITS.min_panels + ".." + LIMITS.max_panels + " items");
        } else {
          var seenPanelIds = Object.create(null);
          var normPanels = [];
          for (var pi = 0; pi < panels.length; pi++) {
            var panel = panels[pi];
            var pjpath = ppath + "[" + pi + "]";
            if (!isPlainObject(panel)) {
              err(errors, "INVALID_TYPE", pjpath, "panel must be an object");
              continue;
            }
            Object.keys(panel).forEach(function (key) {
              if (["id", "title", "actor", "icon", "tone", "speech", "quote", "date", "status", "when"].indexOf(key) < 0) {
                err(errors, "EXTRA_FIELD", pjpath + "." + key, "unknown field: " + key);
              }
            });
            var panelOk = true;
            var pentry = {};
            if (!("id" in panel)) {
              err(errors, "MISSING_FIELD", pjpath + ".id", "missing field: id");
              panelOk = false;
            } else {
              var pid = checkId(errors, panel.id, pjpath);
              if (pid === null) {
                panelOk = false;
              } else if (seenPanelIds[pid]) {
                err(errors, "DUPLICATE_ID", pjpath + ".id", "duplicate panel id: " + pid);
                panelOk = false;
              } else {
                seenPanelIds[pid] = true;
                pentry.id = pid;
              }
            }
            if (!("title" in panel)) {
              err(errors, "MISSING_FIELD", pjpath + ".title", "missing field: title");
              panelOk = false;
            } else {
              var ptitle = checkShortText(errors, panel.title, pjpath, "title", LIMITS.max_panel_title, "LABEL_TOO_LONG");
              if (ptitle === null) panelOk = false;
              else pentry.title = ptitle;
            }
            if ("actor" in panel && panel.actor !== null && panel.actor !== undefined) {
              var pactor = checkShortText(errors, panel.actor, pjpath, "actor", LIMITS.max_sublabel, "LABEL_TOO_LONG");
              if (pactor === null) panelOk = false;
              else pentry.actor = pactor;
            }
            if ("icon" in panel && panel.icon !== null && panel.icon !== undefined) {
              if (typeof panel.icon !== "string" || NODE_ICONS.indexOf(panel.icon) < 0) {
                err(errors, "INVALID_VALUE", pjpath + ".icon", "icon must be one of " + NODE_ICONS.join(", "));
                panelOk = false;
              } else {
                pentry.icon = panel.icon;
              }
            }
            if ("tone" in panel && panel.tone !== null && panel.tone !== undefined) {
              var ptone = checkTone(errors, panel.tone, pjpath);
              if (ptone === null) panelOk = false;
              else pentry.tone = ptone;
            }
            if ("speech" in panel && panel.speech !== null && panel.speech !== undefined) {
              var pspeech = checkShortText(errors, panel.speech, pjpath, "speech", LIMITS.max_panel_speech, "TEXT_TOO_LONG");
              if (pspeech === null) panelOk = false;
              else pentry.speech = pspeech;
            }
            if ("quote" in panel && panel.quote !== null && panel.quote !== undefined) {
              var pquote = checkShortText(errors, panel.quote, pjpath, "quote", LIMITS.max_panel_quote, "TEXT_TOO_LONG");
              if (pquote === null) panelOk = false;
              else pentry.quote = pquote;
            }
            if ("date" in panel && panel.date !== null && panel.date !== undefined) {
              var pdate = checkShortText(errors, panel.date, pjpath, "date", LIMITS.max_panel_date, "LABEL_TOO_LONG");
              if (pdate === null) panelOk = false;
              else pentry.date = pdate;
            }
            if ("status" in panel && panel.status !== null && panel.status !== undefined) {
              if (typeof panel.status !== "string" || STORYBOARD_STATUSES.indexOf(panel.status) < 0) {
                err(errors, "INVALID_VALUE", pjpath + ".status", "status must be one of " + STORYBOARD_STATUSES.join(", "));
                panelOk = false;
              } else {
                pentry.status = panel.status;
              }
            }
            if ("when" in panel && panel.when !== null && panel.when !== undefined) {
              var pwhen = checkExprField(errors, panel.when, pjpath + ".when", allowedParams);
              if (pwhen === null) panelOk = false;
              else pentry.when = pwhen;
            }
            if (panelOk) normPanels.push(pentry);
          }
          if (normPanels.length) norm.panels = normPanels;
        }
      }
    } else if (kind === "artwork") {
      var artW = 400;
      if ("width" in elem && elem.width !== null && elem.width !== undefined) {
        if (!isNumber(elem.width)) {
          err(errors, "INVALID_TYPE", path + ".width", "width must be a finite number");
        } else if (elem.width < 120 || elem.width > 560) {
          err(errors, "BAD_RANGE", path + ".width", "width must be between 120 and 560");
        } else {
          artW = elem.width;
        }
      }
      var artH = 280;
      if ("height" in elem && elem.height !== null && elem.height !== undefined) {
        if (!isNumber(elem.height)) {
          err(errors, "INVALID_TYPE", path + ".height", "height must be a finite number");
        } else if (elem.height < 80 || elem.height > 400) {
          err(errors, "BAD_RANGE", path + ".height", "height must be between 80 and 400");
        } else {
          artH = elem.height;
        }
      }
      var artBg = "none";
      if ("bg" in elem && elem.bg !== null && elem.bg !== undefined) {
        if (typeof elem.bg !== "string") {
          err(errors, "INVALID_TYPE", path + ".bg", "bg must be a string");
        } else if (ARTWORK_BGS.indexOf(elem.bg) < 0 && !HEX_COLOR_RE.test(elem.bg)) {
          err(errors, "INVALID_VALUE", path + ".bg", "bg must be one of " + ARTWORK_BGS.join(", ") + " or a #RGB/#RRGGBB hex color");
        } else {
          artBg = elem.bg;
        }
      }
      norm.width = artW;
      norm.height = artH;
      norm.bg = artBg;
      var artRegionIds = validateRegionsAndFlows(errors, elem, norm, path, allowedParams);
      if (!("shapes" in elem)) {
        err(errors, "MISSING_FIELD", path + ".shapes", "missing field: shapes");
      } else {
        var shapes = elem.shapes;
        var shpath = path + ".shapes";
        if (!Array.isArray(shapes)) {
          err(errors, "INVALID_TYPE", shpath, "shapes must be an array");
        } else if (shapes.length < 1 || shapes.length > LIMITS.max_artwork_shapes) {
          err(errors, "BAD_RANGE", shpath, "shapes must have 1.." + LIMITS.max_artwork_shapes + " items");
        } else {
          var seenShapeIds = Object.create(null);
          var pendingRegions = [];
          var normShapes = [];

          function checkArtCoord(val, cpath, lo, hi, label) {
            if (!isNumber(val)) {
              err(errors, "INVALID_TYPE", cpath, label + " must be a finite number");
              return null;
            }
            if (val < lo || val > hi) {
              err(errors, "BAD_RANGE", cpath, label + " must be between " + lo + " and " + hi);
              return null;
            }
            return val;
          }

          function checkArtPosDim(val, dpath, label) {
            if (!isNumber(val)) {
              err(errors, "INVALID_TYPE", dpath, label + " must be a finite number");
              return null;
            }
            if (val <= 0 || val > 600) {
              err(errors, "BAD_RANGE", dpath, label + " must be > 0 and <= 600");
              return null;
            }
            return val;
          }

          for (var si = 0; si < shapes.length; si++) {
            var shape = shapes[si];
            var sjpath = shpath + "[" + si + "]";
            if (!isPlainObject(shape)) {
              err(errors, "INVALID_TYPE", sjpath, "shape must be an object");
              continue;
            }
            Object.keys(shape).forEach(function (key) {
              if (ART_SHAPE_KEYS.indexOf(key) < 0) {
                err(errors, "EXTRA_FIELD", sjpath + "." + key, "unknown field: " + key);
              }
            });
            var sOk = true;
            var sentry = {};
            if ("id" in shape && shape.id !== null && shape.id !== undefined) {
              var shid = checkId(errors, shape.id, sjpath);
              if (shid === null) {
                sOk = false;
              } else if (seenShapeIds[shid]) {
                err(errors, "DUPLICATE_ID", sjpath + ".id", "duplicate shape id: " + shid);
                sOk = false;
              } else {
                seenShapeIds[shid] = true;
                sentry.id = shid;
              }
            }
            var skind = shape.kind;
            if (!("kind" in shape)) {
              err(errors, "MISSING_FIELD", sjpath + ".kind", "missing field: kind");
              sOk = false;
              skind = null;
            } else if (typeof skind !== "string" || ARTWORK_SHAPE_KINDS.indexOf(skind) < 0) {
              err(errors, "INVALID_VALUE", sjpath + ".kind", "kind must be one of " + ARTWORK_SHAPE_KINDS.join(", "));
              sOk = false;
              skind = null;
            } else {
              sentry.kind = skind;
            }
            if ("region" in shape && shape.region !== null && shape.region !== undefined) {
              if (typeof shape.region !== "string") {
                err(errors, "INVALID_TYPE", sjpath + ".region", "region must be a string");
                sOk = false;
              } else {
                pendingRegions.push([sjpath + ".region", shape.region]);
                sentry.region = shape.region;
              }
            }
            if (skind === "path") {
              if (!("d" in shape)) {
                err(errors, "MISSING_FIELD", sjpath + ".d", "missing field: d");
                sOk = false;
              } else {
                var adcheck = validateArtPathD(shape.d);
                if (!adcheck.ok) {
                  err(errors, "INVALID_PATH", sjpath + ".d", adcheck.message);
                  sOk = false;
                } else {
                  sentry.d = shape.d.trim();
                }
              }
            } else if (skind === "polygon" || skind === "polyline") {
              if (!("points" in shape)) {
                err(errors, "MISSING_FIELD", sjpath + ".points", "missing field: points");
                sOk = false;
              } else if (!Array.isArray(shape.points)) {
                err(errors, "INVALID_TYPE", sjpath + ".points", "points must be an array");
                sOk = false;
              } else if (shape.points.length < 2 || shape.points.length > LIMITS.max_art_points) {
                err(errors, "BAD_RANGE", sjpath + ".points", "points must have 2.." + LIMITS.max_art_points + " pairs");
                sOk = false;
              } else {
                var cleanPts = [];
                for (var pti = 0; pti < shape.points.length; pti++) {
                  var pt = shape.points[pti];
                  var ptp = sjpath + ".points[" + pti + "]";
                  if (!Array.isArray(pt) || pt.length !== 2) {
                    err(errors, "INVALID_VALUE", ptp, "each point must be a [x, y] pair");
                    sOk = false;
                    continue;
                  }
                  var ptx = checkArtCoord(pt[0], ptp + "[0]", -200, 800, "x");
                  var pty = checkArtCoord(pt[1], ptp + "[1]", -200, 600, "y");
                  if (ptx === null || pty === null) sOk = false;
                  else cleanPts.push([ptx, pty]);
                }
                if (cleanPts.length === shape.points.length) sentry.points = cleanPts;
              }
            } else if (skind === "rect") {
              [["x", -200, 800], ["y", -200, 600]].forEach(function (spec) {
                var f = spec[0];
                if (!(f in shape)) {
                  err(errors, "MISSING_FIELD", sjpath + "." + f, "missing field: " + f);
                  sOk = false;
                } else {
                  var cv = checkArtCoord(shape[f], sjpath + "." + f, spec[1], spec[2], f);
                  if (cv === null) sOk = false;
                  else sentry[f] = cv;
                }
              });
              ["w", "h"].forEach(function (f) {
                if (!(f in shape)) {
                  err(errors, "MISSING_FIELD", sjpath + "." + f, "missing field: " + f);
                  sOk = false;
                } else {
                  var dv = checkArtPosDim(shape[f], sjpath + "." + f, f);
                  if (dv === null) sOk = false;
                  else sentry[f] = dv;
                }
              });
              if ("rx" in shape && shape.rx !== null && shape.rx !== undefined) {
                var rrx = checkArtCoord(shape.rx, sjpath + ".rx", 0, 100, "rx");
                if (rrx === null) sOk = false;
                else sentry.rx = rrx;
              }
            } else if (skind === "circle") {
              [["cx", -200, 800], ["cy", -200, 600]].forEach(function (spec) {
                var f = spec[0];
                if (!(f in shape)) {
                  err(errors, "MISSING_FIELD", sjpath + "." + f, "missing field: " + f);
                  sOk = false;
                } else {
                  var cv = checkArtCoord(shape[f], sjpath + "." + f, spec[1], spec[2], f);
                  if (cv === null) sOk = false;
                  else sentry[f] = cv;
                }
              });
              if (!("r" in shape)) {
                err(errors, "MISSING_FIELD", sjpath + ".r", "missing field: r");
                sOk = false;
              } else {
                var cr = checkArtPosDim(shape.r, sjpath + ".r", "r");
                if (cr === null) sOk = false;
                else sentry.r = cr;
              }
            } else if (skind === "ellipse") {
              [["cx", -200, 800], ["cy", -200, 600]].forEach(function (spec) {
                var f = spec[0];
                if (!(f in shape)) {
                  err(errors, "MISSING_FIELD", sjpath + "." + f, "missing field: " + f);
                  sOk = false;
                } else {
                  var cv = checkArtCoord(shape[f], sjpath + "." + f, spec[1], spec[2], f);
                  if (cv === null) sOk = false;
                  else sentry[f] = cv;
                }
              });
              ["rx", "ry"].forEach(function (f) {
                if (!(f in shape)) {
                  err(errors, "MISSING_FIELD", sjpath + "." + f, "missing field: " + f);
                  sOk = false;
                } else {
                  var dv = checkArtPosDim(shape[f], sjpath + "." + f, f);
                  if (dv === null) sOk = false;
                  else sentry[f] = dv;
                }
              });
            } else if (skind === "line") {
              [["x1", -200, 800], ["y1", -200, 600], ["x2", -200, 800], ["y2", -200, 600]].forEach(function (spec) {
                var f = spec[0];
                if (!(f in shape)) {
                  err(errors, "MISSING_FIELD", sjpath + "." + f, "missing field: " + f);
                  sOk = false;
                } else {
                  var cv = checkArtCoord(shape[f], sjpath + "." + f, spec[1], spec[2], f);
                  if (cv === null) sOk = false;
                  else sentry[f] = cv;
                }
              });
            } else if (skind === "text") {
              [["x", -200, 800], ["y", -200, 600]].forEach(function (spec) {
                var f = spec[0];
                if (!(f in shape)) {
                  err(errors, "MISSING_FIELD", sjpath + "." + f, "missing field: " + f);
                  sOk = false;
                } else {
                  var cv = checkArtCoord(shape[f], sjpath + "." + f, spec[1], spec[2], f);
                  if (cv === null) sOk = false;
                  else sentry[f] = cv;
                }
              });
              if (!("text" in shape)) {
                err(errors, "MISSING_FIELD", sjpath + ".text", "missing field: text");
                sOk = false;
              } else {
                var tv = checkShortText(errors, shape.text, sjpath, "text", LIMITS.max_art_text, "LABEL_TOO_LONG");
                if (tv === null) sOk = false;
                else sentry.text = tv;
              }
              if ("size" in shape && shape.size !== null && shape.size !== undefined) {
                var sz = checkArtCoord(shape.size, sjpath + ".size", 8, 28, "size");
                if (sz === null) sOk = false;
                else sentry.size = sz;
              }
              if ("anchor" in shape && shape.anchor !== null && shape.anchor !== undefined) {
                if (typeof shape.anchor !== "string" || ARTWORK_ANCHORS.indexOf(shape.anchor) < 0) {
                  err(errors, "INVALID_VALUE", sjpath + ".anchor", "anchor must be one of " + ARTWORK_ANCHORS.join(", "));
                  sOk = false;
                } else {
                  sentry.anchor = shape.anchor;
                }
              }
            }
            ["fill", "stroke"].forEach(function (pf) {
              if (pf in shape && shape[pf] !== null && shape[pf] !== undefined) {
                var p = checkArtPaint(errors, shape[pf], sjpath + "." + pf);
                if (!p.ok) sOk = false;
                else sentry[pf] = p.value;
              }
            });
            if ("stroke_width" in shape && shape.stroke_width !== null && shape.stroke_width !== undefined) {
              var sw = checkArtCoord(shape.stroke_width, sjpath + ".stroke_width", 0.5, 12, "stroke_width");
              if (sw === null) sOk = false;
              else sentry.stroke_width = sw;
            }
            if ("dash" in shape && shape.dash !== null && shape.dash !== undefined) {
              if (typeof shape.dash !== "string" || ARTWORK_DASHES.indexOf(shape.dash) < 0) {
                err(errors, "INVALID_VALUE", sjpath + ".dash", "dash must be one of " + ARTWORK_DASHES.join(", "));
                sOk = false;
              } else {
                sentry.dash = shape.dash;
              }
            }
            if ("opacity" in shape && shape.opacity !== null && shape.opacity !== undefined) {
              var oval = shape.opacity;
              if (isNumber(oval)) {
                var ov = checkArtCoord(oval, sjpath + ".opacity", 0, 1, "opacity");
                if (ov === null) sOk = false;
                else sentry.opacity = ov;
              } else if (typeof oval === "string") {
                var ocomp = checkExprField(errors, oval, sjpath + ".opacity", allowedParams);
                if (ocomp === null) sOk = false;
                else sentry.opacity = ocomp;
              } else {
                err(errors, "INVALID_TYPE", sjpath + ".opacity", "opacity must be a finite number or expression string");
                sOk = false;
              }
            }
            ART_TRANSFORMS.forEach(function (tf) {
              if (tf in shape && shape[tf] !== null && shape[tf] !== undefined) {
                var tval = shape[tf];
                if (isNumber(tval)) {
                  sentry[tf] = tval;
                } else if (typeof tval === "string") {
                  var tcomp = checkExprField(errors, tval, sjpath + "." + tf, allowedParams);
                  if (tcomp === null) sOk = false;
                  else sentry[tf] = tcomp;
                } else {
                  err(errors, "INVALID_TYPE", sjpath + "." + tf, tf + " must be a finite number or expression string");
                  sOk = false;
                }
              }
            });
            if ("when" in shape && shape.when !== null && shape.when !== undefined) {
              var swhen = checkExprField(errors, shape.when, sjpath + ".when", allowedParams);
              if (swhen === null) sOk = false;
              else sentry.when = swhen;
            }
            if (sOk) normShapes.push(sentry);
          }
          pendingRegions.forEach(function (pair) {
            if (!artRegionIds[pair[1]]) {
              err(errors, "UNKNOWN_REF", pair[0], "unknown region: " + pair[1]);
            }
          });
          if (normShapes.length) norm.shapes = normShapes;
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
      var normPredict = null;
      if ("predict" in beat && beat.predict !== null && beat.predict !== undefined) {
        normPredict = checkShortText(errors, beat.predict, bpath, "predict", LIMITS.max_predict, "TEXT_TOO_LONG");
      }
      var normAha = null;
      if ("aha" in beat && beat.aha !== null && beat.aha !== undefined) {
        var aha = beat.aha;
        var apath = bpath + ".aha";
        if (!isPlainObject(aha)) {
          err(errors, "INVALID_TYPE", apath, "aha must be an object");
        } else {
          Object.keys(aha).forEach(function (key) {
            if (["when", "text"].indexOf(key) < 0) {
              err(errors, "EXTRA_FIELD", apath + "." + key, "unknown field: " + key);
            }
          });
          var ahaWhen = null;
          if (!("when" in aha)) {
            err(errors, "MISSING_FIELD", apath + ".when", "missing field: when");
          } else {
            ahaWhen = checkExprField(errors, aha.when, apath + ".when", declaredParams);
          }
          var ahaText = null;
          if (!("text" in aha)) {
            err(errors, "MISSING_FIELD", apath + ".text", "missing field: text");
          } else {
            ahaText = checkShortText(errors, aha.text, apath, "text", LIMITS.max_aha, "TEXT_TOO_LONG");
          }
          if (ahaWhen !== null && ahaText !== null) {
            normAha = { when: ahaWhen, text: ahaText };
          }
        }
      }
      var normCaptionStates = [];
      if ("caption_states" in beat && beat.caption_states !== null && beat.caption_states !== undefined) {
        var cstates = beat.caption_states;
        var csRoot = bpath + ".caption_states";
        if (!Array.isArray(cstates)) {
          err(errors, "INVALID_TYPE", csRoot, "caption_states must be an array");
        } else if (cstates.length < 1 || cstates.length > LIMITS.max_caption_states) {
          err(errors, "INVALID_VALUE", csRoot,
            "caption_states must have 1.." + LIMITS.max_caption_states + " items");
        } else {
          for (var csi = 0; csi < cstates.length; csi++) {
            var st = cstates[csi];
            var csPath = csRoot + "[" + csi + "]";
            if (!isPlainObject(st)) {
              err(errors, "INVALID_TYPE", csPath, "caption state must be an object");
              continue;
            }
            Object.keys(st).forEach(function (key) {
              if (["when", "text"].indexOf(key) < 0) {
                err(errors, "EXTRA_FIELD", csPath + "." + key, "unknown field: " + key);
              }
            });
            var stOk = true;
            var stWhen = null;
            if ("when" in st && st.when !== null && st.when !== undefined) {
              stWhen = checkExprField(errors, st.when, csPath + ".when", declaredParams);
              if (stWhen === null) stOk = false;
            }
            var stText = null;
            if (!("text" in st)) {
              err(errors, "MISSING_FIELD", csPath + ".text", "missing field: text");
              stOk = false;
            } else {
              stText = checkShortText(errors, st.text, csPath, "text", LIMITS.max_caption, "CAPTION_TOO_LONG");
              if (stText === null) stOk = false;
              else if (!validateCaptionTemplate(errors, stText, csPath + ".text", declaredParams)) stOk = false;
            }
            if (stOk) {
              var entry = { text: stText };
              if (stWhen !== null) entry.when = stWhen;
              normCaptionStates.push(entry);
            }
          }
        }
      }
      var normDepthTier = null;
      if ("depth_tier" in beat && beat.depth_tier !== null && beat.depth_tier !== undefined) {
        if (typeof beat.depth_tier !== "string" || DEPTH_TIERS.indexOf(beat.depth_tier) < 0) {
          err(errors, "INVALID_VALUE", bpath + ".depth_tier", "depth_tier must be one of " + DEPTH_TIERS.join(", "));
        } else {
          normDepthTier = beat.depth_tier;
        }
      }
      var normTerms = [];
      if ("terms" in beat && beat.terms !== null && beat.terms !== undefined) {
        var terms = beat.terms;
        var tpath = bpath + ".terms";
        if (!Array.isArray(terms)) {
          err(errors, "INVALID_TYPE", tpath, "terms must be an array");
        } else if (terms.length > LIMITS.max_terms) {
          err(errors, "INVALID_VALUE", tpath, "terms exceeds " + LIMITS.max_terms + " items");
        } else {
          for (var ti = 0; ti < terms.length; ti++) {
            var term = terms[ti];
            var tjpath = tpath + "[" + ti + "]";
            if (!isPlainObject(term)) {
              err(errors, "INVALID_TYPE", tjpath, "term must be an object");
              continue;
            }
            Object.keys(term).forEach(function (key) {
              if (["word", "tone"].indexOf(key) < 0) {
                err(errors, "EXTRA_FIELD", tjpath + "." + key, "unknown field: " + key);
              }
            });
            var tOk = true;
            var tword = null;
            if (!("word" in term)) {
              err(errors, "MISSING_FIELD", tjpath + ".word", "missing field: word");
              tOk = false;
            } else {
              tword = checkShortText(errors, term.word, tjpath, "word", LIMITS.max_term_word, "LABEL_TOO_LONG");
              if (tword === null) tOk = false;
            }
            var ttone = null;
            if (!("tone" in term)) {
              err(errors, "MISSING_FIELD", tjpath + ".tone", "missing field: tone");
              tOk = false;
            } else {
              ttone = checkTone(errors, term.tone, tjpath);
              if (ttone === null) tOk = false;
            }
            if (tOk) normTerms.push({ word: tword, tone: ttone });
          }
        }
      }
      var normBeat = {};
      if (beatId !== null) normBeat.id = beatId;
      if (caption !== null) normBeat.caption = caption;
      if (basisOk) normBeat.basis = beat.basis;
      if ("sources" in beat && Array.isArray(beat.sources)) normBeat.sources = beat.sources.slice();
      if (normElements.length) normBeat.elements = normElements;
      if (normInter !== null) normBeat.interaction = normInter;
      if (normPredict !== null) normBeat.predict = normPredict;
      if (normAha !== null) normBeat.aha = normAha;
      if (normCaptionStates.length) normBeat.caption_states = normCaptionStates;
      if (normDepthTier !== null) normBeat.depth_tier = normDepthTier;
      if (normTerms.length) normBeat.terms = normTerms;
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

  function validateLessonAsset(asset) {
    var errors = [];
    if (!isPlainObject(asset)) {
      err(errors, "INVALID_ROOT", "$", "lesson asset must be an object");
      return { ok: false, errors: errors, asset: null };
    }
    Object.keys(asset).forEach(function (key) {
      if (ASSET_KEYS.indexOf(key) < 0) {
        err(errors, "EXTRA_FIELD", key, "unknown field: " + key);
      }
    });
    ASSET_REQUIRED_KEYS.forEach(function (field) {
      if (!(field in asset)) {
        err(errors, "MISSING_FIELD", field, "missing field: " + field);
      }
    });
    if ("v" in asset) {
      if (!isNumber(asset.v) || asset.v !== 2) {
        err(errors, "INVALID_VERSION", "v", "v must be 2");
      }
    }
    ["request_id", "lesson_id"].forEach(function (field) {
      if (field in asset) {
        var value = asset[field];
        if (typeof value !== "string") {
          err(errors, "INVALID_TYPE", field, field + " must be a string");
        } else if (value.length === 0 || value.length > LIMITS["max_" + field]) {
          err(errors, "INVALID_VALUE", field, field + " must be a non-empty string up to " + LIMITS["max_" + field] + " characters");
        }
      }
    });
    if ("element_id" in asset) {
      var eid = asset.element_id;
      if (typeof eid !== "string") {
        err(errors, "INVALID_TYPE", "element_id", "element_id must be a string");
      } else if (!ID_RE.test(eid)) {
        err(errors, "INVALID_ID", "element_id", "invalid id: " + eid);
      }
    }
    if ("data_url" in asset) {
      checkDataUrl(errors, asset.data_url, "data_url");
    }
    ["width", "height"].forEach(function (dim) {
      if (dim in asset) {
        var val = asset[dim];
        if (!isNumber(val)) {
          err(errors, "INVALID_TYPE", dim, dim + " must be a number");
        } else if (!isIntegerNumber(val) || val < 1 || val > LIMITS.max_asset_dim) {
          err(errors, "BAD_RANGE", dim, dim + " must be an integer 1.." + LIMITS.max_asset_dim);
        }
      }
    });
    if ("elapsed_ms" in asset) {
      var ems = asset.elapsed_ms;
      if (!isNumber(ems)) {
        err(errors, "INVALID_TYPE", "elapsed_ms", "elapsed_ms must be a finite number");
      } else if (ems < 0) {
        err(errors, "BAD_RANGE", "elapsed_ms", "elapsed_ms must be >= 0");
      }
    }
    if ("cached" in asset) {
      if (typeof asset.cached !== "boolean") {
        err(errors, "INVALID_TYPE", "cached", "cached must be a boolean");
      }
    }
    var normAlt = null;
    if ("alt" in asset && asset.alt !== null && asset.alt !== undefined) {
      if (typeof asset.alt !== "string") {
        err(errors, "INVALID_TYPE", "alt", "alt must be a string");
      } else if (asset.alt.length > LIMITS.max_alt) {
        err(errors, "TEXT_TOO_LONG", "alt", "alt exceeds " + LIMITS.max_alt + " characters");
      } else {
        normAlt = asset.alt;
      }
    }
    var normStyle = null;
    if ("style" in asset && asset.style !== null && asset.style !== undefined) {
      if (typeof asset.style !== "string" || ILLUSTRATION_STYLES.indexOf(asset.style) < 0) {
        err(errors, "INVALID_VALUE", "style", "style must be one of " + ILLUSTRATION_STYLES.join(", "));
      } else {
        normStyle = asset.style;
      }
    }
    if (errors.length) return { ok: false, errors: errors, asset: null };
    var normalized = {
      v: 2,
      request_id: asset.request_id,
      lesson_id: asset.lesson_id,
      element_id: asset.element_id,
      data_url: asset.data_url,
      width: asset.width,
      height: asset.height,
      elapsed_ms: asset.elapsed_ms,
      cached: asset.cached
    };
    if (normAlt !== null) normalized.alt = normAlt;
    if (normStyle !== null) normalized.style = normStyle;
    return { ok: true, errors: errors, asset: normalized };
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
    NODE_ICONS: NODE_ICONS,
    NODE_STYLES: NODE_STYLES,
    ILLUSTRATION_STYLES: ILLUSTRATION_STYLES,
    ILLUSTRATION_ASPECTS: ILLUSTRATION_ASPECTS,
    MEMBRANE_STYLES: MEMBRANE_STYLES,
    STAGE_KINDS: STAGE_KINDS,
    STAGE_ANCHORS: STAGE_ANCHORS,
    STORYBOARD_LAYOUTS: STORYBOARD_LAYOUTS,
    STORYBOARD_STATUSES: STORYBOARD_STATUSES,
    DEPTH_TIERS: DEPTH_TIERS,
    ARTWORK_SHAPE_KINDS: ARTWORK_SHAPE_KINDS,
    ARTWORK_BGS: ARTWORK_BGS,
    ARTWORK_DASHES: ARTWORK_DASHES,
    ARTWORK_ANCHORS: ARTWORK_ANCHORS,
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
    validate_lesson_update: validateLessonUpdate,
    validateLessonAsset: validateLessonAsset,
    validate_lesson_asset: validateLessonAsset
  };
});
