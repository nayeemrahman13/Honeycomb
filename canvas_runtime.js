/* Honeycomb Intelligent Canvas runtime (v1) — worker E (Interaction).
 *
 * UMD/CommonJS: works via require() in Node and via <script> in a browser,
 * exposing globalThis.HoneycombCanvasRuntime. Requires canvas_contract.js
 * (HoneycombContract) to be loaded first.
 *
 * Pure state API (no DOM):
 *   createRuntimeState(), applySceneUpdate(state, event, options),
 *   reduceEvent(state, action), seek(state, step, sceneId), computeOutcome(state),
 *   describeOutcome(outcome), runEffects(order, partsById, initial),
 *   sanitizeSvg(svgString), isSuppressed(state, id), pickVariantName(variants, preferred)
 *
 * DOM API:
 *   createCanvas(host, adapters) -> {accept, updateGeometry, clear, dispose, getState, getElement}
 *
 * The runtime never performs network calls. Placement is delegated to
 * adapters.solveLayout(viewport, obstacles, scenes) when supplied; otherwise a
 * simple host-provided rect is used.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(require("./canvas_contract.js"));
  } else {
    root.HoneycombCanvasRuntime = factory(root.HoneycombContract);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (contract) {
  "use strict";

  if (!contract || typeof contract.validateSceneUpdate !== "function") {
    throw new Error(
      "HoneycombCanvasRuntime requires canvas_contract.js (HoneycombContract) to be loaded first."
    );
  }

  var VERSION = 1;
  var SVG_NS = "http://www.w3.org/2000/svg";
  var RECOVERY_PROMPT =
    "I couldn't verify that explanation. Circle the part you want explained again, or ask a specific question.";
  var INITIAL_VALUE = "old";
  var ROW_OPS = { matrix: true, mask: true, select: true };

  var hasOwn = Object.prototype.hasOwnProperty;
  function has(obj, key) {
    return Object.prototype.hasOwnProperty.call(obj, key);
  }
  function isObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }
  function isString(value) {
    return typeof value === "string";
  }
  function isFiniteNumber(value) {
    return typeof value === "number" && isFinite(value);
  }
  function cpLen(text) {
    return Array.from(String(text)).length;
  }
  function clamp(value, lo, hi) {
    if (value < lo) return lo;
    if (value > hi) return hi;
    return value;
  }
  function clonePart(part) {
    return {
      id: part.id,
      op: part.op,
      effect: part.effect == null ? "none" : part.effect,
      label: part.label == null ? "" : part.label,
      refs: (part.refs || []).slice(),
      sources: (part.sources || []).slice()
    };
  }
  function indexParts(parts) {
    var map = {};
    for (var i = 0; i < parts.length; i++) map[parts[i].id] = parts[i];
    return map;
  }
  function cloneScene(scene) {
    var parts = (scene.parts || []).map(clonePart);
    return {
      request_id: scene.request_id,
      scene_id: scene.scene_id,
      rev: scene.rev,
      final: scene.final,
      mode: scene.mode,
      answer: scene.answer,
      anchor: scene.anchor,
      basis: scene.basis,
      parts: parts,
      partsById: indexParts(parts),
      variants: (scene.variants || []).map(function (v) {
        return { layout: v.layout, width: v.width, height: v.height, svg: v.svg };
      }),
      selectedVariant: scene.selectedVariant,
      baseEventOrder: (scene.baseEventOrder || []).slice(),
      eventOrder: (scene.eventOrder || []).slice(),
      swaps: Object.assign({}, scene.swaps),
      selectedStep: scene.selectedStep,
      selectedRow: scene.selectedRow,
      selectedRowPartId: scene.selectedRowPartId,
      drag: scene.drag ? { x: scene.drag.x, y: scene.drag.y } : null,
      focusKey: scene.focusKey,
      status: scene.status,
      error: scene.error || null
    };
  }

  /* ====================================================================== */
  /* Pure state                                                             */
  /* ====================================================================== */

  function createRuntimeState() {
    return {
      v: VERSION,
      activeRequestId: null,
      activeSceneId: null,
      requests: {},
      scenes: {},
      suppressed: {}
    };
  }

  function cloneState(state) {
    return {
      v: state.v,
      activeRequestId: state.activeRequestId,
      activeSceneId: state.activeSceneId,
      requests: Object.assign({}, state.requests),
      scenes: Object.assign({}, state.scenes),
      suppressed: Object.assign({}, state.suppressed)
    };
  }

  function isSuppressed(state, id) {
    return !!(state && state.suppressed && state.suppressed[id]);
  }

  function pickVariantName(variants, preferred) {
    if (!variants || !variants.length) return null;
    if (preferred) {
      for (var i = 0; i < variants.length; i++) {
        if (variants[i].layout === preferred) return preferred;
      }
    }
    for (var j = 0; j < variants.length; j++) {
      if (variants[j].layout === "compact") return "compact";
    }
    for (var k = 0; k < variants.length; k++) {
      if (variants[k].layout === "wide") return "wide";
    }
    return variants[0].layout;
  }

  function pickVariant(variants, preferred) {
    if (!variants || !variants.length) return null;
    var name = pickVariantName(variants, preferred);
    for (var i = 0; i < variants.length; i++) {
      if (variants[i].layout === name) return variants[i];
    }
    return variants[0];
  }

  /* Derive the event execution order from the plan plus applied swap toggles. */
  function deriveEventOrder(parts, swaps) {
    var byId = indexParts(parts);
    var eventIds = [];
    for (var i = 0; i < parts.length; i++) {
      if (parts[i].op === "event") eventIds.push(parts[i].id);
    }
    var eventSet = {};
    eventIds.forEach(function (id) {
      eventSet[id] = true;
    });
    var base = null;
    for (var s = 0; s < parts.length; s++) {
      if (parts[s].op === "stepper") {
        var refs = parts[s].refs.filter(function (r) {
          return eventSet[r];
        });
        if (refs.length > 0) {
          base = refs.slice();
          break;
        }
      }
    }
    if (!base) base = eventIds.slice();
    for (var e = 0; e < eventIds.length; e++) {
      if (base.indexOf(eventIds[e]) === -1) base.push(eventIds[e]);
    }
    var order = base.slice();
    if (swaps) {
      for (var p = 0; p < parts.length; p++) {
        var part = parts[p];
        if (part.op !== "swap" || !swaps[part.id] || part.refs.length !== 2) continue;
        var ia = order.indexOf(part.refs[0]);
        var ib = order.indexOf(part.refs[1]);
        if (ia !== -1 && ib !== -1) {
          var tmp = order[ia];
          order[ia] = order[ib];
          order[ib] = tmp;
        }
      }
    }
    // Keep byId referenced so lint tools see it is intentional; used for validity
    void byId;
    return { base: base, order: order };
  }

  function findRowPart(partsById, rowId, partId) {
    if (!rowId) return null;
    if (partId) {
      var p = partsById[partId];
      if (p && ROW_OPS[p.op] && p.refs.indexOf(rowId) !== -1) return p;
      return null;
    }
    var ids = Object.keys(partsById);
    for (var i = 0; i < ids.length; i++) {
      var cand = partsById[ids[i]];
      if (ROW_OPS[cand.op] && cand.refs.indexOf(rowId) !== -1) return cand;
    }
    return null;
  }

  /* Execute the illustrative-value effects from a fresh initial state. */
  function runEffects(order, partsById, initial) {
    var value = initial && has(initial, "value") ? initial.value : INITIAL_VALUE;
    var copy = initial && has(initial, "copy") ? initial.copy : null;
    var hasCopy = !!(initial && initial.hasCopy);
    var error = null;
    var stopped = false;
    var executed = [];
    var trace = [];
    for (var i = 0; i < order.length; i++) {
      var id = order[i];
      var part = partsById[id] || { id: id, effect: "none", label: "" };
      var effect = part.effect || "none";
      var entry = {
        id: id,
        label: part.label || "",
        effect: effect,
        value: value,
        copy: copy,
        hasCopy: hasCopy,
        status: "pending"
      };
      if (!stopped) {
        if (effect === "observe") {
          copy = value;
          hasCopy = true;
          entry.status = "executed";
          executed.push(id);
        } else if (effect === "clear") {
          value = null;
          entry.status = "executed";
          executed.push(id);
        } else if (effect === "put_observed") {
          if (!hasCopy) {
            error = {
              code: "MISSING_COPY",
              eventId: id,
              message: "Cannot restore the saved copy: nothing has been observed yet."
            };
            stopped = true;
            entry.status = "error";
          } else {
            value = copy;
            entry.status = "executed";
            executed.push(id);
          }
        } else if (effect === "put_new") {
          value = "new";
          entry.status = "executed";
          executed.push(id);
        } else {
          entry.status = "executed";
          executed.push(id);
        }
        entry.value = value;
        entry.copy = copy;
        entry.hasCopy = hasCopy;
      }
      trace.push(entry);
    }
    return {
      value: value,
      copy: copy,
      hasCopy: hasCopy,
      error: error,
      executed: executed,
      trace: trace
    };
  }

  function describeOutcome(outcome) {
    if (!outcome) return "";
    var bits = [];
    if (outcome.step > 0 && outcome.currentEventId) {
      var cur = outcome.events[outcome.step - 1];
      bits.push(
        "Step " +
          outcome.step +
          " of " +
          outcome.total +
          ": " +
          (cur && cur.label ? cur.label : outcome.currentEventId) +
          "."
      );
    } else if (outcome.total > 0) {
      bits.push("Step 0 of " + outcome.total + ": start.");
    }
    if (outcome.error) bits.push(outcome.error.message);
    if (outcome.value === null) bits.push("Cache is empty.");
    else bits.push("Cache holds the " + outcome.value + " value.");
    if (outcomeHasCopy(outcome)) {
      bits.push(
        "Saved copy: " + (outcome.copy === null ? "empty" : outcome.copy + " value") + "."
      );
    }
    if (outcome.mask) {
      var mask = outcome.mask;
      bits.push(
        "Row " +
          (mask.rowIndex != null ? mask.rowIndex + 1 : mask.selectedRow) +
          " selected" +
          (mask.rowLabel ? " (" + mask.rowLabel + ")" : "") +
          "."
      );
      if (mask.unavailable.length) {
        bits.push(
          "Unavailable columns: " +
            (mask.unavailableLabels || mask.unavailable).join(", ") +
            "."
        );
      } else {
        bits.push("No columns are masked.");
      }
    }
    return bits.join(" ");
  }

  function outcomeHasCopy(outcome) {
    return !!(outcome && outcome.hasCopy);
  }

  function computeOutcomeForScene(scene) {
    if (!scene) return null;
    var partsById = scene.partsById || indexParts(scene.parts || []);
    var order = scene.eventOrder || [];
    var step = clamp(Math.floor(Number(scene.selectedStep) || 0), 0, order.length);
    var res = runEffects(order.slice(0, step), partsById, null);
    // Build per-step entries with statuses and snapshots at each step.
    var events = [];
    var run = runEffects(order, partsById, null);
    for (var i = 0; i < order.length; i++) {
      var id = order[i];
      var part = partsById[id] || { id: id, effect: "none", label: "" };
      var stateAt = runEffects(order.slice(0, Math.min(i + 1, step)), partsById, null);
      var ev = run.trace[i];
      var status = "pending";
      if (i < step) {
        status = ev.status;
      }
      events.push({
        id: id,
        label: part.label || "",
        effect: part.effect || "none",
        sources: (part.sources || []).slice(),
        status: status,
        value: status === "pending" ? null : stateAt.value,
        copy: status === "pending" ? null : stateAt.copy,
        hasCopy: status === "pending" ? false : stateAt.hasCopy
      });
    }
    var currentEventId = step > 0 ? order[step - 1] : null;
    var mask = null;
    if (scene.selectedRow) {
      var rowPart = findRowPart(partsById, scene.selectedRow, scene.selectedRowPartId);
      if (rowPart) {
        var rows = rowPart.refs.slice();
        var rowIndex = rows.indexOf(scene.selectedRow);
        var unavailable = rowIndex === -1 ? [] : rows.slice(rowIndex + 1);
        var rowLabels = rows.map(function (rid) {
          var node = partsById[rid];
          return node && node.label ? node.label : rid;
        });
        mask = {
          partId: rowPart.id,
          selectedRow: scene.selectedRow,
          rowIndex: rowIndex,
          rowLabel: rowLabels[rowIndex] || scene.selectedRow,
          rows: rows,
          rowLabels: rowLabels,
          unavailable: unavailable,
          unavailableLabels: unavailable.map(function (rid) {
            var node = partsById[rid];
            return node && node.label ? node.label : rid;
          })
        };
      }
    }
    var outcome = {
      step: step,
      total: order.length,
      value: res.value,
      copy: res.copy,
      hasCopy: res.hasCopy,
      error: res.error,
      executed: res.executed,
      currentEventId: currentEventId,
      events: events,
      mask: mask
    };
    outcome.summary = describeOutcome(outcome);
    return outcome;
  }

  function computeOutcome(state) {
    if (!state || !state.activeSceneId) return null;
    var scene = state.scenes[state.activeSceneId];
    if (!scene) return null;
    return computeOutcomeForScene(scene);
  }

  function seek(state, step, sceneId) {
    if (!state) return state;
    var sid = sceneId || state.activeSceneId;
    var scene = sid ? state.scenes[sid] : null;
    if (!scene) return state;
    var n = (scene.eventOrder || []).length;
    var target = Math.floor(Number(step));
    if (!isFinite(target)) return state;
    target = clamp(target, 0, n);
    if (target === scene.selectedStep) return state;
    var next = cloneState(state);
    var ns = cloneScene(scene);
    ns.selectedStep = target;
    next.scenes[sid] = ns;
    return next;
  }

  function reduceEvent(state, action) {
    if (!state || !isObject(action)) return state;
    var type = action.type;
    if (type === "seek" || type === "step") return seek(state, action.step, action.sceneId);
    var sid = action.sceneId || state.activeSceneId;
    var scene = sid ? state.scenes[sid] : null;
    if (!scene) return state;
    var next, ns, ord;
    switch (type) {
      case "step_forward":
        return seek(state, scene.selectedStep + 1, sid);
      case "step_backward":
        return seek(state, scene.selectedStep - 1, sid);
      case "rewind":
        return seek(state, 0, sid);
      case "swap": {
        var swapPart = scene.partsById[action.partId];
        if (!swapPart || swapPart.op !== "swap" || swapPart.refs.length !== 2) return state;
        if (!scene.partsById[swapPart.refs[0]] || scene.partsById[swapPart.refs[0]].op !== "event") {
          return state;
        }
        if (!scene.partsById[swapPart.refs[1]] || scene.partsById[swapPart.refs[1]].op !== "event") {
          return state;
        }
        if (scene.eventOrder.indexOf(swapPart.refs[0]) === -1) return state;
        if (scene.eventOrder.indexOf(swapPart.refs[1]) === -1) return state;
        next = cloneState(state);
        ns = cloneScene(scene);
        ns.swaps[swapPart.id] = !ns.swaps[swapPart.id];
        if (!ns.swaps[swapPart.id]) delete ns.swaps[swapPart.id];
        ord = deriveEventOrder(ns.parts, ns.swaps);
        ns.baseEventOrder = ord.base;
        ns.eventOrder = ord.order;
        ns.selectedStep = clamp(ns.selectedStep, 0, ord.order.length);
        next.scenes[sid] = ns;
        return next;
      }
      case "select_row": {
        var rowId = action.rowId || action.row;
        var rowPart = findRowPart(scene.partsById, rowId, action.partId);
        if (!rowPart) return state;
        if (scene.selectedRow === rowId && scene.selectedRowPartId === rowPart.id) return state;
        next = cloneState(state);
        ns = cloneScene(scene);
        ns.selectedRow = rowId;
        ns.selectedRowPartId = rowPart.id;
        next.scenes[sid] = ns;
        return next;
      }
      case "select_variant": {
        var found = false;
        for (var i = 0; i < scene.variants.length; i++) {
          if (scene.variants[i].layout === action.layout) found = true;
        }
        if (!found || scene.selectedVariant === action.layout) return state;
        next = cloneState(state);
        ns = cloneScene(scene);
        ns.selectedVariant = action.layout;
        next.scenes[sid] = ns;
        return next;
      }
      case "drag": {
        if (action.x == null && action.y == null) {
          if (!scene.drag) return state;
          next = cloneState(state);
          ns = cloneScene(scene);
          ns.drag = null;
          next.scenes[sid] = ns;
          return next;
        }
        if (!isFiniteNumber(action.x) || !isFiniteNumber(action.y)) return state;
        if (scene.drag && scene.drag.x === action.x && scene.drag.y === action.y) return state;
        next = cloneState(state);
        ns = cloneScene(scene);
        ns.drag = { x: action.x, y: action.y };
        next.scenes[sid] = ns;
        return next;
      }
      case "focus": {
        if (!isString(action.key) || scene.focusKey === action.key) return state;
        next = cloneState(state);
        ns = cloneScene(scene);
        ns.focusKey = action.key;
        next.scenes[sid] = ns;
        return next;
      }
      default:
        return state;
    }
  }

  /* ====================================================================== */
  /* SVG sanitizer (string-level; works in Node and browser)                */
  /* ====================================================================== */

  var BLOCKED_TAGS = {
    script: true,
    foreignobject: true,
    iframe: true,
    object: true,
    embed: true,
    handler: true,
    listener: true,
    audio: true,
    video: true,
    canvas: true,
    link: true,
    meta: true,
    base: true,
    form: true,
    input: true,
    textarea: true,
    button: true,
    select: true
  };
  var URL_ATTRS = {
    href: true,
    "xlink:href": true,
    src: true,
    action: true,
    formaction: true,
    poster: true,
    background: true,
    ping: true,
    "srcset": true
  };

  function svgError(code, message) {
    return { code: code, message: message };
  }

  function isSafeLocalUrl(value) {
    var v = String(value == null ? "" : value).trim();
    if (v === "") return true;
    if (v.charAt(0) === "#") return true;
    return false;
  }

  function containsUnsafeUrl(value) {
    var v = String(value == null ? "" : value);
    var lower = v.toLowerCase();
    if (/(javascript|vbscript|data)\s*:/.test(lower)) return true;
    if (/@import/i.test(v) || /expression\s*\(/i.test(v)) return true;
    var re = /url\(\s*['"]?\s*([^)'"]*)/gi;
    var m;
    while ((m = re.exec(v))) {
      var inner = String(m[1] || "").trim();
      if (inner.charAt(0) !== "#") return true;
    }
    return false;
  }

  /* Validate untrusted SVG markup. Returns {ok, svg, errors}. */
  function sanitizeSvg(svgString) {
    if (!isString(svgString)) {
      return { ok: false, svg: null, errors: [svgError("INVALID_TYPE", "svg must be a string")] };
    }
    if (svgString.length === 0) {
      return { ok: false, svg: null, errors: [svgError("INVALID_VALUE", "svg must not be empty")] };
    }
    if (cpLen(svgString) > contract.LIMITS.max_svg) {
      return { ok: false, svg: null, errors: [svgError("SVG_TOO_LARGE", "svg exceeds size limit")] };
    }
    var errors = [];
    if (/<!\s*(DOCTYPE|ENTITY)/i.test(svgString)) {
      errors.push(svgError("FORBIDDEN_MARKUP", "DOCTYPE/ENTITY declarations are not allowed"));
    }
    if (/<\?\s*xml-stylesheet/i.test(svgString)) {
      errors.push(svgError("FORBIDDEN_MARKUP", "xml-stylesheet processing instructions are not allowed"));
    }
    if (!/^\s*(?:<\?xml[^>]*\?>\s*)?(?:<!--[\s\S]*?-->\s*)*<svg[\s>]/i.test(svgString)) {
      errors.push(svgError("NOT_SVG", "markup must start with an <svg> root element"));
    }
    var styleRe = /<style\b[^>]*>([\s\S]*?)<\/style\s*>/gi;
    var sm;
    while ((sm = styleRe.exec(svgString))) {
      if (containsUnsafeUrl(sm[1])) {
        errors.push(svgError("EXTERNAL_URL", "unsafe URL or CSS in <style>"));
      }
    }
    if (!/<\/svg>\s*$/i.test(svgString) && !/\/>\s*$/.test(svgString)) {
      errors.push(svgError("NOT_SVG", "markup must contain a complete <svg> element"));
    }
    var tagRe = /<\s*(\/?)\s*([A-Za-z_][-A-Za-z0-9_:.]*)([^>]*)>/g;
    var m;
    while ((m = tagRe.exec(svgString))) {
      var closing = m[1] === "/";
      var tag = m[2].toLowerCase();
      var local = tag.indexOf(":") !== -1 ? tag.slice(tag.indexOf(":") + 1) : tag;
      if (BLOCKED_TAGS[local]) {
        errors.push(svgError("BLOCKED_TAG", "blocked element: " + m[2]));
        continue;
      }
      if (closing) continue;
      var attrStr = m[3];
      var attrRe = /([A-Za-z_:][-A-Za-z0-9_:.]*)\s*=\s*(?:"([^"]*)"|'([^']*)')/g;
      var am;
      while ((am = attrRe.exec(attrStr))) {
        var name = am[1].toLowerCase();
        var value = am[2] !== undefined ? am[2] : am[3];
        if (name.indexOf("on") === 0) {
          errors.push(svgError("EVENT_HANDLER", "event handler attribute is not allowed: " + am[1]));
          continue;
        }
        if (URL_ATTRS[name]) {
          if (!isSafeLocalUrl(value)) {
            errors.push(svgError("EXTERNAL_URL", "external URL is not allowed in " + am[1]));
          }
          continue;
        }
        if (containsUnsafeUrl(value)) {
          errors.push(svgError("EXTERNAL_URL", "unsafe URL or CSS in attribute " + am[1]));
          continue;
        }
        if ((local === "animate" || local === "set") && name === "attributename") {
          var target = String(value).toLowerCase();
          if (target.indexOf("href") !== -1 || target.indexOf("on") === 0) {
            errors.push(svgError("FORBIDDEN_MARKUP", "animation may not target " + value));
          }
        }
      }
    }
    if (errors.length) return { ok: false, svg: null, errors: errors };
    return { ok: true, svg: svgString, errors: [] };
  }

  /* ====================================================================== */
  /* Scene update application                                               */
  /* ====================================================================== */

  function checkEnvelope(event) {
    if (!isObject(event)) return { ok: false, reason: "invalid_envelope" };
    if (
      !isString(event.request_id) ||
      event.request_id.length === 0 ||
      cpLen(event.request_id) > contract.LIMITS.max_request_id
    ) {
      return { ok: false, reason: "invalid_envelope" };
    }
    if (
      !isString(event.scene_id) ||
      event.scene_id.length === 0 ||
      cpLen(event.scene_id) > contract.LIMITS.max_scene_id
    ) {
      return { ok: false, reason: "invalid_envelope" };
    }
    if (
      typeof event.rev !== "number" ||
      !isFinite(event.rev) ||
      Math.floor(event.rev) !== event.rev ||
      event.rev < 1
    ) {
      return { ok: false, reason: "invalid_envelope" };
    }
    if (typeof event.final !== "boolean") return { ok: false, reason: "invalid_envelope" };
    return { ok: true };
  }

  function resolveSourceIds(options) {
    if (!options) return null;
    if (Array.isArray(options.sourceIds)) return options.sourceIds.slice();
    if (Array.isArray(options.sources)) {
      return options.sources
        .map(function (b) {
          return b && b.id;
        })
        .filter(function (id) {
          return isString(id);
        });
    }
    return null;
  }

  function sanitizeVariant(variant, sanitizer) {
    var res;
    try {
      res = sanitizer(variant.svg);
    } catch (e) {
      res = {
        ok: false,
        errors: [svgError("SANITIZER_ERROR", String((e && e.message) || e))]
      };
    }
    if (res === true) res = { ok: true, svg: variant.svg };
    if (isString(res)) res = { ok: true, svg: res };
    if (!res || !res.ok) {
      return {
        ok: false,
        errors: (res && res.errors) || [svgError("UNSAFE_SVG", "SVG failed safety checks")]
      };
    }
    var svg = isString(res.svg) ? res.svg : variant.svg;
    if (!isString(svg) || svg.length === 0) {
      return { ok: false, errors: [svgError("UNSAFE_SVG", "SVG is empty after sanitization")] };
    }
    return {
      ok: true,
      variant: { layout: variant.layout, width: variant.width, height: variant.height, svg: svg }
    };
  }

  function recoverFinal(state, event, existing, errors) {
    var next = cloneState(state);
    var req = next.requests[event.request_id];
    if (next.activeRequestId && next.activeRequestId !== event.request_id) {
      var oldReq = next.requests[next.activeRequestId];
      if (oldReq) {
        next.requests[next.activeRequestId] = Object.assign({}, oldReq, { superseded: true });
      }
      var sceneIds = Object.keys(next.scenes);
      for (var i = 0; i < sceneIds.length; i++) {
        if (next.scenes[sceneIds[i]].request_id !== event.request_id) {
          delete next.scenes[sceneIds[i]];
        }
      }
      next.activeSceneId = null;
      req = null;
    }
    if (!req) {
      req = {
        id: event.request_id,
        superseded: false,
        finalized: true,
        sceneIds: [event.scene_id]
      };
      next.requests[event.request_id] = req;
      next.activeRequestId = event.request_id;
      next.suppressed[event.request_id] = true;
    } else {
      var ids = req.sceneIds.indexOf(event.scene_id) === -1
        ? req.sceneIds.concat([event.scene_id])
        : req.sceneIds.slice();
      next.requests[event.request_id] = Object.assign({}, req, { finalized: true, sceneIds: ids });
    }
    var scene = existing && existing.request_id === event.request_id ? cloneScene(existing) : null;
    var answer = "";
    if (scene && isString(scene.answer) && scene.answer.trim() !== "") answer = scene.answer;
    if (!answer && isObject(event.plan)) {
      var p = event.plan;
      var cand = p.answer;
      if (
        isString(cand) &&
        cand.trim() !== "" &&
        cpLen(cand) <= contract.LIMITS.max_answer &&
        contract.MODES.indexOf(p.mode) !== -1 &&
        contract.BASES.indexOf(p.basis) !== -1
      ) {
        answer = cand;
      }
    }
    var status = answer ? "sentence_only" : "recovery";
    var recoveredScene = {
      request_id: event.request_id,
      scene_id: event.scene_id,
      rev: event.rev,
      final: true,
      mode: scene ? scene.mode : "scene",
      answer: answer || RECOVERY_PROMPT,
      anchor: "",
      basis: scene ? scene.basis : "",
      parts: [],
      partsById: {},
      variants: [],
      selectedVariant: null,
      baseEventOrder: [],
      eventOrder: [],
      swaps: {},
      selectedStep: 0,
      selectedRow: null,
      selectedRowPartId: null,
      drag: scene ? scene.drag : null,
      focusKey: scene ? scene.focusKey : null,
      status: status,
      error: { code: "INVALID_FINAL", errors: errors || [] }
    };
    next.scenes[event.scene_id] = recoveredScene;
    next.suppressed[event.scene_id] = true;
    next.activeSceneId = event.scene_id;
    return {
      state: next,
      accepted: true,
      recovered: true,
      reason: status === "sentence_only" ? "invalid_final_sentence_only" : "invalid_final_recovery",
      status: status,
      scene_id: event.scene_id,
      request_id: event.request_id,
      final: true,
      errors: errors || []
    };
  }

  function applySceneUpdate(state, event, options) {
    options = options || {};
    var env = checkEnvelope(event);
    if (!env.ok) return { state: state, accepted: false, reason: env.reason };
    var req = state.requests[event.request_id];
    if (req && req.superseded) return { state: state, accepted: false, reason: "superseded_request" };
    if (req && req.finalized) return { state: state, accepted: false, reason: "after_final" };
    var existing = state.scenes[event.scene_id];
    if (existing && existing.request_id === event.request_id) {
      if (existing.final) return { state: state, accepted: false, reason: "after_final" };
      if (event.rev <= existing.rev) {
        return {
          state: state,
          accepted: false,
          reason: event.rev === existing.rev ? "duplicate_revision" : "stale_revision"
        };
      }
    } else {
      existing = null;
    }

    var sourceIds = resolveSourceIds(options);
    var validated = contract.validateSceneUpdate(event, sourceIds, !!options.verifiedCrop);
    var sanitizer = options.sanitizeSvg || sanitizeSvg;
    var sanitizedVariants = [];
    var unsafe = [];
    if (validated.ok) {
      var rawVariants = validated.update.variants || [];
      for (var vi = 0; vi < rawVariants.length; vi++) {
        var sres = sanitizeVariant(rawVariants[vi], sanitizer);
        if (sres.ok) sanitizedVariants.push(sres.variant);
        else unsafe.push({ index: vi, errors: sres.errors });
      }
      if (event.final && rawVariants.length > 0 && sanitizedVariants.length === 0) {
        var firstErr = unsafe[0] && unsafe[0].errors && unsafe[0].errors[0];
        validated = {
          ok: false,
          errors: [
            {
              code: "UNSAFE_SVG",
              path: "variants",
              message: firstErr ? firstErr.message : "SVG failed safety checks"
            }
          ]
        };
      }
    }

    if (!validated.ok) {
      if (!event.final) {
        return {
          state: state,
          accepted: false,
          reason: "invalid_update",
          errors: validated.errors
        };
      }
      return recoverFinal(state, event, existing, validated.errors);
    }

    // Valid update. Supersede any different active request.
    var next = cloneState(state);
    if (next.activeRequestId && next.activeRequestId !== event.request_id) {
      var oldReq = next.requests[next.activeRequestId];
      if (oldReq) {
        next.requests[next.activeRequestId] = Object.assign({}, oldReq, { superseded: true });
      }
      var staleIds = Object.keys(next.scenes);
      for (var si = 0; si < staleIds.length; si++) {
        if (next.scenes[staleIds[si]].request_id !== event.request_id) {
          delete next.scenes[staleIds[si]];
        }
      }
      next.activeSceneId = null;
      req = null;
    }
    var firstOwned = false;
    if (!req) {
      req = {
        id: event.request_id,
        superseded: false,
        finalized: false,
        sceneIds: []
      };
      next.requests[event.request_id] = req;
      next.activeRequestId = event.request_id;
      next.suppressed[event.request_id] = true;
      firstOwned = true;
    }
    if (!existing) firstOwned = true;

    var plan = (validated.update && validated.update.plan) || {};
    var prev = existing;
    var mode = has(plan, "mode") ? plan.mode : prev ? prev.mode : "answer";
    var answer = has(plan, "answer") ? plan.answer : prev ? prev.answer : "";
    var anchor = has(plan, "anchor") ? plan.anchor : prev ? prev.anchor : "";
    var basis = has(plan, "basis") ? plan.basis : prev ? prev.basis : "";
    var parts = has(plan, "parts")
      ? plan.parts.map(clonePart)
      : prev
      ? prev.parts.map(clonePart)
      : [];
    var partsById = indexParts(parts);

    var swaps = {};
    if (prev) {
      Object.keys(prev.swaps).forEach(function (id) {
        var p = partsById[id];
        if (
          p &&
          p.op === "swap" &&
          p.refs.length === 2 &&
          partsById[p.refs[0]] &&
          partsById[p.refs[0]].op === "event" &&
          partsById[p.refs[1]] &&
          partsById[p.refs[1]].op === "event"
        ) {
          swaps[id] = true;
        }
      });
    }
    var ord = deriveEventOrder(parts, swaps);

    var variants;
    if (sanitizedVariants.length > 0) variants = sanitizedVariants;
    else if (prev && prev.variants.length > 0) variants = prev.variants.slice();
    else variants = [];

    var selectedVariant = pickVariantName(variants, prev ? prev.selectedVariant : null);
    var selectedRow = prev ? prev.selectedRow : null;
    var selectedRowPartId = prev ? prev.selectedRowPartId : null;
    if (selectedRow) {
      var rp = findRowPart(partsById, selectedRow, selectedRowPartId);
      if (!rp) {
        selectedRow = null;
        selectedRowPartId = null;
      } else {
        selectedRowPartId = rp.id;
      }
    }
    var selectedStep = prev ? clamp(prev.selectedStep, 0, ord.order.length) : 0;

    var final = event.final === true;
    var status;
    if (final) {
      if (mode === "quiet") {
        status = "quiet";
        answer = "";
      } else if (mode === "scene" && variants.length === 0) {
        status = "sentence_only";
        parts = [];
        partsById = {};
        ord = { base: [], order: [] };
        selectedRow = null;
        selectedRowPartId = null;
        selectedStep = 0;
      } else {
        status = "final";
      }
    } else {
      status = "streaming";
    }

    var scene = {
      request_id: event.request_id,
      scene_id: event.scene_id,
      rev: event.rev,
      final: final,
      mode: mode,
      answer: answer || "",
      anchor: anchor || "",
      basis: basis || "",
      parts: parts,
      partsById: partsById,
      variants: variants,
      selectedVariant: selectedVariant,
      baseEventOrder: ord.base,
      eventOrder: ord.order,
      swaps: swaps,
      selectedStep: selectedStep,
      selectedRow: selectedRow,
      selectedRowPartId: selectedRowPartId,
      drag: prev && prev.drag ? { x: prev.drag.x, y: prev.drag.y } : null,
      focusKey: prev ? prev.focusKey : null,
      status: status,
      error: null
    };
    next.scenes[event.scene_id] = scene;
    next.suppressed[event.scene_id] = true;
    next.activeSceneId = event.scene_id;

    var reqNow = next.requests[event.request_id];
    var sceneIds = reqNow.sceneIds.indexOf(event.scene_id) === -1
      ? reqNow.sceneIds.concat([event.scene_id])
      : reqNow.sceneIds.slice();
    next.requests[event.request_id] = Object.assign({}, reqNow, {
      finalized: final,
      sceneIds: sceneIds
    });

    return {
      state: next,
      accepted: true,
      recovered: false,
      reason: "ok",
      status: status,
      scene_id: event.scene_id,
      request_id: event.request_id,
      final: final,
      firstOwned: firstOwned,
      rev: event.rev
    };
  }

  /* ====================================================================== */
  /* DOM layer                                                              */
  /* ====================================================================== */

  function localNameOf(node) {
    if (!node) return "";
    var name = String(node.localName || node.tagName || "");
    var idx = name.indexOf(":");
    if (idx !== -1) name = name.slice(idx + 1);
    return name.toLowerCase();
  }

  function childrenOf(node) {
    var out = [];
    if (!node) return out;
    var c = node.children || node.childNodes;
    if (!c) return out;
    for (var i = 0; i < c.length; i++) out.push(c[i]);
    return out;
  }

  function getAttrs(node) {
    var out = [];
    if (!node || !node.attributes) return out;
    var a = node.attributes;
    if (typeof a.length === "number") {
      for (var i = 0; i < a.length; i++) out.push(a[i]);
    }
    return out;
  }

  function isDescendant(root, node) {
    var cur = node;
    while (cur) {
      if (cur === root) return true;
      cur = cur.parentNode;
    }
    return false;
  }

  function traverse(node, fn) {
    if (!node) return;
    fn(node);
    var kids = childrenOf(node);
    for (var i = 0; i < kids.length; i++) traverse(kids[i], fn);
  }

  function detach(node) {
    if (!node) return;
    if (node.parentNode && typeof node.parentNode.removeChild === "function") {
      node.parentNode.removeChild(node);
    } else if (typeof node.remove === "function") {
      node.remove();
    }
  }

  function mk(doc, tag, cls, attrs, text) {
    var node = doc.createElement(tag);
    if (cls) node.setAttribute("class", cls);
    if (attrs) {
      var keys = Object.keys(attrs);
      for (var i = 0; i < keys.length; i++) {
        var v = attrs[keys[i]];
        if (v === null || v === undefined || v === false) continue;
        node.setAttribute(keys[i], v === true ? "" : String(v));
      }
    }
    if (text !== null && text !== undefined) node.textContent = String(text);
    return node;
  }

  function decodeEntities(text) {
    return String(text)
      .replace(/&#x([0-9a-fA-F]+);/g, function (_, hex) {
        return String.fromCodePoint(parseInt(hex, 16));
      })
      .replace(/&#([0-9]+);/g, function (_, dec) {
        return String.fromCodePoint(parseInt(dec, 10));
      })
      .replace(/&lt;/g, "<")
      .replace(/&gt;/g, ">")
      .replace(/&quot;/g, '"')
      .replace(/&apos;/g, "'")
      .replace(/&amp;/g, "&");
  }

  /* Minimal XML-ish SVG parser used when DOMParser is unavailable (Node tests). */
  function miniParseSvg(doc, svgString) {
    var s = svgString;
    var i = 0;
    var n = s.length;
    var root = null;
    var stack = [];

    function appendText(text) {
      if (!text) return true;
      if (!stack.length) return text.trim() === "";
      var parent = stack[stack.length - 1];
      var decoded = decodeEntities(text);
      if (typeof doc.createTextNode === "function") {
        parent.appendChild(doc.createTextNode(decoded));
      } else if (typeof parent.appendChild === "function") {
        var span = doc.createElement("text");
        span.textContent = decoded;
        parent.appendChild(span);
      }
      return true;
    }

    while (i < n) {
      var lt = s.indexOf("<", i);
      if (lt === -1) {
        if (!appendText(s.slice(i))) return null;
        break;
      }
      if (lt > i) {
        if (!appendText(s.slice(i, lt))) return null;
      }
      if (s.slice(lt, lt + 4) === "<!--") {
        var endc = s.indexOf("-->", lt + 4);
        if (endc === -1) return null;
        i = endc + 3;
        continue;
      }
      if (s.slice(lt, lt + 2) === "<!") return null;
      if (s.slice(lt, lt + 2) === "<?") {
        var endp = s.indexOf("?>", lt + 2);
        if (endp === -1) return null;
        i = endp + 2;
        continue;
      }
      if (s.slice(lt, lt + 2) === "</") {
        var gt = s.indexOf(">", lt + 2);
        if (gt === -1) return null;
        var closeName = s.slice(lt + 2, gt).trim();
        if (!stack.length) return null;
        var top = stack.pop();
        if (localNameOf(top) !== localNameOf({ localName: closeName })) return null;
        i = gt + 1;
        continue;
      }
      var j = lt + 1;
      var quote = null;
      while (j < n) {
        var ch = s.charAt(j);
        if (quote) {
          if (ch === quote) quote = null;
        } else if (ch === '"' || ch === "'") {
          quote = ch;
        } else if (ch === ">") {
          break;
        }
        j++;
      }
      if (j >= n) return null;
      var inner = s.slice(lt + 1, j);
      var selfClose = /\/\s*$/.test(inner);
      if (selfClose) inner = inner.replace(/\/\s*$/, "");
      var m = /^([A-Za-z_][-A-Za-z0-9_:.]*)/.exec(inner);
      if (!m) return null;
      var tagName = m[1];
      var attrStr = inner.slice(m[0].length);
      var attrRe = /([A-Za-z_:][-A-Za-z0-9_:.]*)\s*=\s*(?:"([^"]*)"|'([^']*)')/g;
      var node = typeof doc.createElementNS === "function"
        ? doc.createElementNS(SVG_NS, tagName)
        : doc.createElement(tagName);
      var am;
      while ((am = attrRe.exec(attrStr))) {
        node.setAttribute(am[1], decodeEntities(am[2] !== undefined ? am[2] : am[3]));
      }
      if (stack.length) stack[stack.length - 1].appendChild(node);
      else if (!root) root = node;
      else return null;
      if (!selfClose) stack.push(node);
      i = j + 1;
    }
    if (!root || stack.length) return null;
    return root;
  }

  function hardenSvgElement(root) {
    function walk(node) {
      var kids = childrenOf(node).slice();
      for (var i = 0; i < kids.length; i++) {
        var child = kids[i];
        if (!child || typeof child.setAttribute !== "function") continue;
        var tag = localNameOf(child);
        if (BLOCKED_TAGS[tag]) {
          detach(child);
          continue;
        }
        var attrs = getAttrs(child);
        for (var a = 0; a < attrs.length; a++) {
          var attr = attrs[a];
          var rawName = attr.name || attr.nodeName || "";
          var name = rawName.toLowerCase();
          var value = attr.value;
          if (name === "tabindex") {
            child.removeAttribute(rawName);
          } else if (name.indexOf("on") === 0) {
            child.removeAttribute(rawName);
          } else if (URL_ATTRS[name] && !isSafeLocalUrl(value)) {
            child.removeAttribute(rawName);
          } else if (containsUnsafeUrl(value)) {
            child.removeAttribute(rawName);
          } else if ((tag === "animate" || tag === "set") && name === "attributename") {
            var target = String(value).toLowerCase();
            if (target.indexOf("href") !== -1 || target.indexOf("on") === 0) detach(child);
          }
        }
        child.setAttribute("focusable", "false");
        walk(child);
      }
    }
    var rootAttrs = getAttrs(root);
    for (var r = 0; r < rootAttrs.length; r++) {
      var rn = (rootAttrs[r].name || "").toLowerCase();
      if (rn.indexOf("on") === 0 || rn === "tabindex") root.removeAttribute(rootAttrs[r].name);
    }
    walk(root);
    root.setAttribute("aria-hidden", "true");
    root.setAttribute("focusable", "false");
    root.setAttribute("data-hc-diagram", "1");
    return root;
  }

  function parseSvgToElement(doc, svgString) {
    var Parser =
      (doc && doc.defaultView && doc.defaultView.DOMParser) ||
      (typeof DOMParser !== "undefined" ? DOMParser : null);
    if (Parser) {
      try {
        var parsed = new Parser().parseFromString(svgString, "image/svg+xml");
        var proot = parsed && parsed.documentElement;
        if (!proot || localNameOf(proot) !== "svg") return null;
        if (parsed.getElementsByTagName && parsed.getElementsByTagName("parsererror").length) {
          return null;
        }
        if (proot.getElementsByTagName && proot.getElementsByTagName("parsererror").length) {
          return null;
        }
        var imported = typeof doc.importNode === "function" ? doc.importNode(proot, true) : proot;
        return hardenSvgElement(imported);
      } catch (_e) {
        return null;
      }
    }
    var node = miniParseSvg(doc, svgString);
    if (!node || localNameOf(node) !== "svg") return null;
    return hardenSvgElement(node);
  }

  function markPartStates(svg, scene, outcome) {
    var executed = {};
    for (var e = 0; e < outcome.executed.length; e++) executed[outcome.executed[e]] = true;
    var unavailable = {};
    if (outcome.mask) {
      for (var u = 0; u < outcome.mask.unavailable.length; u++) {
        unavailable[outcome.mask.unavailable[u]] = true;
      }
    }
    traverse(svg, function (node) {
      if (!node.getAttribute) return;
      var pid = node.getAttribute("data-part-id");
      if (!pid) return;
      var add = [];
      var isCurrent = pid === outcome.currentEventId;
      var partDef = scene.partsById[pid];
      if (isCurrent) add.push("hc-canvas-part-active");
      if (executed[pid]) add.push("hc-canvas-part-executed");
      if (partDef && partDef.op === "event" && !executed[pid] && !isCurrent) {
        add.push("hc-canvas-part-pending");
      }
      if (pid === scene.selectedRow) add.push("hc-canvas-part-selected");
      if (unavailable[pid]) add.push("hc-canvas-part-unavailable");
      if (add.length) {
        var cls = node.getAttribute("class") || "";
        node.setAttribute("class", (cls ? cls + " " : "") + add.join(" "));
      }
      if (isCurrent) node.setAttribute("data-active", "true");
      if (unavailable[pid]) node.setAttribute("data-unavailable", "true");
      if (pid === scene.selectedRow) node.setAttribute("data-selected", "true");
    });
    svg.setAttribute("data-step", String(outcome.step));
    if (scene.selectedRow) svg.setAttribute("data-selected-row", scene.selectedRow);
  }

  function highlightFor(scene, outcome, action) {
    if (!scene || !outcome) return { sourceIds: [], partId: null, label: "", kind: "none" };
    if (scene.status === "quiet" || scene.status === "recovery") {
      return { sourceIds: [], partId: null, label: "", kind: "none" };
    }
    if (scene.mode === "mark" && scene.anchor) {
      return {
        sourceIds: [scene.anchor],
        partId: "anchor",
        label: "mark",
        kind: "mark"
      };
    }
    if (action && action.type === "select_row" && outcome.mask) {
      var control = scene.partsById[outcome.mask.partId];
      var rowPart = scene.partsById[outcome.mask.selectedRow];
      var src =
        rowPart && rowPart.sources && rowPart.sources.length
          ? rowPart.sources
          : control
          ? control.sources
          : [];
      return {
        sourceIds: src.slice(),
        partId: outcome.mask.partId,
        label: rowPart ? rowPart.label || rowPart.id : outcome.mask.selectedRow,
        kind: "row"
      };
    }
    if (outcome.currentEventId) {
      var ev = scene.partsById[outcome.currentEventId];
      return {
        sourceIds: ev && ev.sources ? ev.sources.slice() : [],
        partId: outcome.currentEventId,
        label: ev ? ev.label || ev.id : outcome.currentEventId,
        kind: "step"
      };
    }
    return { sourceIds: [], partId: null, label: "", kind: "step" };
  }

  function createCanvas(host, adapters) {
    if (!host) throw new Error("createCanvas requires a host element");
    var ad = adapters || {};
    var doc = host.ownerDocument || (typeof document !== "undefined" ? document : null);
    if (!doc) throw new Error("createCanvas requires a host with an ownerDocument");
    var win =
      doc.defaultView || (typeof window !== "undefined" ? window : null);

    var state = createRuntimeState();
    var disposed = false;
    var root = mk(doc, "div", "hc-canvas-root", { "data-hc-canvas": "1" });
    host.appendChild(root);
    var sceneEls = {};

    function call(name, arg1, arg2, arg3) {
      var fn = ad[name];
      if (typeof fn === "function") {
        try {
          return fn(arg1, arg2, arg3);
        } catch (_e) {
          return undefined;
        }
      }
      return undefined;
    }

    function prefersReducedMotion() {
      if (typeof ad.prefersReducedMotion === "function") {
        try {
          return !!ad.prefersReducedMotion();
        } catch (_e) {
          /* ignore */
        }
      }
      if (win && typeof win.matchMedia === "function") {
        try {
          return !!win.matchMedia("(prefers-reduced-motion: reduce)").matches;
        } catch (_e2) {
          /* ignore */
        }
      }
      return false;
    }

    function isInsideSvg(node) {
      var cur = node;
      while (cur) {
        if (cur.getAttribute && cur.getAttribute("data-hc-diagram") === "1") return true;
        cur = cur.parentNode;
      }
      return false;
    }

    function findFocusElement(container, key) {
      if (!container) return null;
      if (key === "card" && container.getAttribute("data-hc-focus-key") === "card") {
        return container;
      }
      var found = null;
      traverse(container, function (node) {
        if (found) return;
        if (node.getAttribute && node.getAttribute("data-hc-focus-key") === key) found = node;
      });
      return found;
    }

    function focusEl(node) {
      if (node && typeof node.focus === "function") node.focus();
    }

    function captureFocus() {
      var ae = doc.activeElement;
      if (!ae || !isDescendant(root, ae)) return null;
      if (isInsideSvg(ae)) return { key: "card", insideSvg: true };
      var key = ae.getAttribute ? ae.getAttribute("data-hc-focus-key") : null;
      return { key: key || "card", insideSvg: false };
    }

    function emitScene(scene, outcome, action) {
      if (!scene || !outcome) return;
      call("onStepChange", {
        scene_id: scene.scene_id,
        request_id: scene.request_id,
        step: outcome.step,
        total: outcome.total,
        eventId: outcome.currentEventId,
        label: outcome.currentEventId && scene.partsById[outcome.currentEventId]
          ? scene.partsById[outcome.currentEventId].label || outcome.currentEventId
          : "",
        sources: highlightFor(scene, outcome, action).sourceIds
      });
      call("onOutcomeChange", {
        scene_id: scene.scene_id,
        request_id: scene.request_id,
        outcome: outcome
      });
      var hl = highlightFor(scene, outcome, action);
      call("onSourceHighlight", hl.sourceIds, hl.partId, {
        scene_id: scene.scene_id,
        request_id: scene.request_id,
        step: outcome.step,
        label: hl.label,
        kind: hl.kind
      });
    }

    function buildControls(doc, scene, outcome, dispatch) {
      var wrap = mk(doc, "div", "hc-canvas-controls", {
        role: "toolbar",
        "aria-label": "Explanation controls"
      });
      var parts = scene.parts || [];
      var stepper = null;
      for (var i = 0; i < parts.length; i++) {
        if (parts[i].op !== "stepper") continue;
        var allEvents = parts[i].refs.length > 0;
        for (var r = 0; r < parts[i].refs.length; r++) {
          var refPart = scene.partsById[parts[i].refs[r]];
          if (!refPart || refPart.op !== "event") allEvents = false;
        }
        if (allEvents) {
          stepper = parts[i];
          break;
        }
      }
      if (stepper) {
        var total = outcome.total;
        var step = outcome.step;
        var btnSpecs = [
          { action: "rewind", cls: "hc-canvas-step-rewind", label: "Rewind to start", text: "⟲ Rewind", disabled: step <= 0 },
          { action: "step_backward", cls: "hc-canvas-step-back", label: "Previous step", text: "‹ Back", disabled: step <= 0 },
          { action: "step_forward", cls: "hc-canvas-step-forward", label: "Next step", text: "Next ›", disabled: step >= total }
        ];
        for (var b = 0; b < btnSpecs.length; b++) {
          (function (spec) {
            var btn = mk(
              doc,
              "button",
              "hc-canvas-btn " + spec.cls + (spec.disabled ? " is-disabled" : ""),
              {
                type: "button",
                "aria-label": spec.label,
                "aria-disabled": spec.disabled ? "true" : "false",
                "data-hc-action": spec.action,
                "data-part-id": stepper.id,
                "data-hc-focus-key": stepper.id + ":" + spec.action
              },
              spec.text
            );
            btn.addEventListener("click", function () {
              dispatch({ type: spec.action, sceneId: scene.scene_id });
            });
            wrap.appendChild(btn);
          })(btnSpecs[b]);
        }
        var stepText =
          total > 0
            ? "Step " + step + " of " + total + (outcome.currentEventId
                ? ": " + (scene.partsById[outcome.currentEventId].label || outcome.currentEventId)
                : "")
            : "No steps";
        wrap.appendChild(
          mk(doc, "span", "hc-canvas-step-label", { "aria-live": "polite" }, stepText)
        );
        if (total > 0) {
          var list = mk(doc, "div", "hc-canvas-steps", { role: "list", "aria-label": "Events" });
          for (var e = 0; e < outcome.events.length; e++) {
            var ev = outcome.events[e];
            var marker = "○ ";
            if (ev.status === "executed") marker = "✓ ";
            else if (ev.status === "error") marker = "! ";
            if (ev.id === outcome.currentEventId) marker = "▶ ";
            var itemAttrs = {
              role: "listitem",
              class:
                "hc-canvas-step-item is-" + ev.status +
                (ev.id === outcome.currentEventId ? " is-current" : ""),
              "data-step-id": ev.id
            };
            if (ev.id === outcome.currentEventId) itemAttrs["aria-current"] = "step";
            list.appendChild(mk(doc, "span", null, itemAttrs, marker + (ev.label || ev.id)));
          }
          wrap.appendChild(list);
        }
      }
      for (var s = 0; s < parts.length; s++) {
        if (parts[s].op !== "swap") continue;
        (function (part) {
          if (part.refs.length !== 2) return;
          var a = scene.partsById[part.refs[0]];
          var c = scene.partsById[part.refs[1]];
          var usable = a && a.op === "event" && c && c.op === "event";
          var pressed = !!scene.swaps[part.id];
          var label = part.label || "Swap order";
          var btn = mk(
            doc,
            "button",
            "hc-canvas-btn hc-canvas-swap" + (usable ? "" : " is-disabled"),
            {
              type: "button",
              "aria-pressed": pressed ? "true" : "false",
              "aria-disabled": usable ? "false" : "true",
              "aria-label": label + (pressed ? " (swapped)" : ""),
              "data-hc-action": "swap",
              "data-part-id": part.id,
              "data-hc-focus-key": part.id + ":swap"
            },
            label + (pressed ? " ✓" : "")
          );
          if (usable) {
            btn.addEventListener("click", function () {
              dispatch({ type: "swap", partId: part.id, sceneId: scene.scene_id });
            });
          }
          wrap.appendChild(btn);
        })(parts[s]);
      }
      for (var m = 0; m < parts.length; m++) {
        if (!ROW_OPS[parts[m].op]) continue;
        (function (part) {
          var group = mk(doc, "div", "hc-canvas-rows", {
            role: "radiogroup",
            "aria-label": part.label || "Select row"
          });
          for (var r = 0; r < part.refs.length; r++) {
            (function (rowId) {
              var node = scene.partsById[rowId];
              var label = node && node.label ? node.label : rowId;
              var checked = scene.selectedRow === rowId;
              var btn = mk(
                doc,
                "button",
                "hc-canvas-btn hc-canvas-row" + (checked ? " is-selected" : ""),
                {
                  type: "button",
                  role: "radio",
                  "aria-checked": checked ? "true" : "false",
                  "aria-label": "Select row " + label,
                  "data-hc-action": "select_row",
                  "data-part-id": part.id,
                  "data-row-id": rowId,
                  "data-hc-focus-key": part.id + ":row:" + rowId
                },
                label
              );
              btn.addEventListener("click", function () {
                dispatch({ type: "select_row", partId: part.id, rowId: rowId, sceneId: scene.scene_id });
              });
              group.appendChild(btn);
            })(part.refs[r]);
          }
          wrap.appendChild(group);
        })(parts[m]);
      }
      if (!childrenOf(wrap).length) return null;
      return wrap;
    }

    function buildCard(scene, dispatch) {
      if (scene.status === "quiet") return null;
      var outcome = computeOutcomeForScene(scene);
      var reduced = prefersReducedMotion();
      var cardCls =
        "hc-canvas-card is-" +
        scene.status +
        (scene.mode ? " is-mode-" + scene.mode : "") +
        (reduced ? " hc-reduced-motion" : "");
      var card = mk(doc, "section", cardCls, {
        role: "group",
        tabindex: "-1",
        "data-hc-focus-key": "card",
        "data-scene-id": scene.scene_id,
        "data-request-id": scene.request_id,
        "data-status": scene.status,
        "data-rev": String(scene.rev),
        "data-final": scene.final ? "true" : "false",
        "data-mode": scene.mode || "",
        "aria-label": "Explanation"
      });

      var head = mk(doc, "div", "hc-canvas-head", { "data-hc-drag": "1" });
      var answerText;
      if (scene.status === "recovery") answerText = RECOVERY_PROMPT;
      else if (scene.answer) answerText = scene.answer;
      else answerText = scene.final ? "" : "Explaining…";
      if (!answerText) answerText = RECOVERY_PROMPT;
      var answerCls = "hc-canvas-answer" + (scene.status === "recovery" ? " hc-canvas-recovery-text" : "");
      head.appendChild(
        mk(doc, "p", answerCls, { role: "status", "aria-live": "polite" }, answerText)
      );
      if (scene.basis === "illustration") {
        head.appendChild(mk(doc, "span", "hc-canvas-basis", null, "Illustrative example"));
      } else if (scene.basis === "inference") {
        head.appendChild(mk(doc, "span", "hc-canvas-basis", null, "Inferred"));
      }
      card.appendChild(head);

      if (!scene.final && scene.status !== "recovery" && scene.status !== "sentence_only") {
        card.appendChild(
          mk(doc, "div", "hc-canvas-progress", { role: "status", "aria-live": "polite" }, "Updating explanation…")
        );
      }
      if (scene.status === "sentence_only") {
        card.appendChild(
          mk(
            doc,
            "div",
            "hc-canvas-notice",
            { role: "status" },
            "The diagram could not be verified, so only the answer is shown."
          )
        );
      }

      var variant = null;
      if (
        scene.mode === "scene" &&
        scene.variants &&
        scene.variants.length > 0 &&
        scene.status !== "sentence_only" &&
        scene.status !== "recovery"
      ) {
        variant = pickVariant(scene.variants, scene.selectedVariant);
        if (variant) {
          var svg = parseSvgToElement(doc, variant.svg);
          if (svg) {
            markPartStates(svg, scene, outcome);
            var diagram = mk(doc, "div", "hc-canvas-diagram", {
              "data-layout": variant.layout,
              "data-hc-diagram": "1"
            });
            diagram.appendChild(svg);
            card.appendChild(diagram);
          }
        }
      }

      if (
        scene.mode === "scene" &&
        scene.parts &&
        scene.parts.length > 0 &&
        (scene.status === "streaming" || scene.status === "final")
      ) {
        var controls = buildControls(doc, scene, outcome, dispatch);
        if (controls) card.appendChild(controls);
      }

      if (outcome.total > 0 || outcome.mask || outcome.error) {
        var outCls = "hc-canvas-outcome" + (outcome.error ? " is-error" : "");
        var out = mk(doc, "div", outCls, {
          role: "status",
          "aria-live": "polite",
          "data-value": outcome.value === null ? "empty" : outcome.value,
          "data-step": String(outcome.step)
        });
        out.appendChild(mk(doc, "span", "hc-canvas-outcome-label", null, "Outcome: "));
        out.appendChild(mk(doc, "span", "hc-canvas-outcome-value", null, outcome.summary));
        card.appendChild(out);
      }

      var note = null;
      if (scene.mode === "mark" && scene.anchor) {
        note = "Marked on source: " + scene.anchor;
      } else if (outcome.total > 0 && outcome.currentEventId) {
        var evPart = scene.partsById[outcome.currentEventId];
        var srcs = evPart && evPart.sources && evPart.sources.length ? evPart.sources : [];
        note =
          "Affected source: " +
          (srcs.length ? srcs.join(", ") + " — " : "") +
          (evPart ? evPart.label || outcome.currentEventId : outcome.currentEventId);
      } else if (outcome.total > 0) {
        note = "Affected source: none (start of sequence).";
      }
      if (note) {
        card.appendChild(
          mk(doc, "div", "hc-canvas-source-note", { "aria-live": "polite" }, note)
        );
      }
      if (outcome.mask) {
        var maskNote =
          "Row " +
          (outcome.mask.rowIndex != null ? outcome.mask.rowIndex + 1 : outcome.mask.selectedRow) +
          " selected (" +
          outcome.mask.rowLabel +
          "). Unavailable columns: " +
          (outcome.mask.unavailableLabels.length
            ? outcome.mask.unavailableLabels.join(", ")
            : "none") +
          ".";
        card.appendChild(
          mk(doc, "div", "hc-canvas-mask-note", { "aria-live": "polite" }, maskNote)
        );
      }

      card.addEventListener("keydown", function (ev) {
        if (!ev || ev.defaultPrevented) return;
        var target = ev.target || {};
        var tag = String(target.tagName || target.localName || "").toLowerCase();
        if (tag === "input" || tag === "textarea" || tag === "select") return;
        if (ev.key === "ArrowRight") {
          if (typeof ev.preventDefault === "function") ev.preventDefault();
          dispatch({ type: "step_forward", sceneId: scene.scene_id });
        } else if (ev.key === "ArrowLeft") {
          if (typeof ev.preventDefault === "function") ev.preventDefault();
          dispatch({ type: "step_backward", sceneId: scene.scene_id });
        } else if (ev.key === "Home") {
          if (typeof ev.preventDefault === "function") ev.preventDefault();
          dispatch({ type: "rewind", sceneId: scene.scene_id });
        }
      });

      head.addEventListener("pointerdown", function (ev) {
        if (!ev) return;
        if (ev.button !== undefined && ev.button !== null && ev.button !== 0) return;
        startDrag(scene.scene_id, card, ev);
      });

      return card;
    }

    function applyDragPosition(scene) {
      var el = sceneEls[scene.scene_id];
      if (!el || !scene.drag) return;
      el.style.left = Math.round(scene.drag.x) + "px";
      el.style.top = Math.round(scene.drag.y) + "px";
      el.setAttribute("data-placement", "drag");
    }

    function startDrag(sceneId, card, ev) {
      var startX = Number(ev.clientX);
      var startY = Number(ev.clientY);
      if (!isFinite(startX) || !isFinite(startY)) return;
      var rect = card.getBoundingClientRect ? card.getBoundingClientRect() : null;
      var origX = parseFloat(card.style.left);
      var origY = parseFloat(card.style.top);
      if (!isFinite(origX)) origX = rect ? rect.left || rect.x || 0 : 0;
      if (!isFinite(origY)) origY = rect ? rect.top || rect.y || 0 : 0;
      var moved = false;
      if (typeof card.setPointerCapture === "function" && ev.pointerId != null) {
        try {
          card.setPointerCapture(ev.pointerId);
        } catch (_e) {
          /* ignore */
        }
      }
      function onMove(mv) {
        if (!mv) return;
        var x = Number(mv.clientX);
        var y = Number(mv.clientY);
        if (!isFinite(x) || !isFinite(y)) return;
        moved = true;
        var nx = origX + (x - startX);
        var ny = origY + (y - startY);
        state = reduceEvent(state, { type: "drag", sceneId: sceneId, x: nx, y: ny });
        var sc = state.scenes[sceneId];
        if (sc) applyDragPosition(sc);
      }
      function onUp() {
        if (typeof doc.removeEventListener === "function") {
          doc.removeEventListener("pointermove", onMove);
          doc.removeEventListener("pointerup", onUp);
          doc.removeEventListener("pointercancel", onUp);
        }
        if (moved) layoutAll();
      }
      if (typeof doc.addEventListener === "function") {
        doc.addEventListener("pointermove", onMove);
        doc.addEventListener("pointerup", onUp);
        doc.addEventListener("pointercancel", onUp);
      }
    }

    function render() {
      if (disposed) return;
      var focusInfo = captureFocus();
      if (focusInfo) {
        var aid = state.activeSceneId;
        if (aid && state.scenes[aid] && state.scenes[aid].focusKey !== focusInfo.key) {
          var ns = cloneState(state);
          var sc = cloneScene(state.scenes[aid]);
          sc.focusKey = focusInfo.key;
          ns.scenes[aid] = sc;
          state = ns;
        }
      }
      var reduced = prefersReducedMotion();
      root.setAttribute("data-reduced-motion", reduced ? "true" : "false");
      if (reduced) root.setAttribute("class", "hc-canvas-root hc-reduced-motion");
      else root.setAttribute("class", "hc-canvas-root");

      var wanted = {};
      Object.keys(state.scenes).forEach(function (sid) {
        if (state.scenes[sid].request_id === state.activeRequestId) wanted[sid] = true;
      });
      Object.keys(sceneEls).forEach(function (sid) {
        if (!wanted[sid]) {
          detach(sceneEls[sid]);
          delete sceneEls[sid];
        }
      });
      var sids = Object.keys(wanted);
      for (var i = 0; i < sids.length; i++) {
        var sid = sids[i];
        var scene = state.scenes[sid];
        var old = sceneEls[sid] || null;
        var focusInCard = !!(focusInfo && old && isDescendant(old, doc.activeElement));
        var card = buildCard(scene, dispatch);
        if (old) detach(old);
        if (card) {
          root.appendChild(card);
          sceneEls[sid] = card;
          if (focusInCard) restoreFocus(card, focusInfo);
        } else {
          delete sceneEls[sid];
        }
      }
      layoutAll();
    }

    function restoreFocus(card, focusInfo) {
      if (!card) return;
      var key = focusInfo.key || "card";
      var target = findFocusElement(card, key);
      if (!target) target = card;
      focusEl(target);
      if (doc.activeElement && isInsideSvg(doc.activeElement)) focusEl(card);
    }

    function dispatch(action) {
      if (disposed) return state;
      var prev = state;
      var prevScene = state.activeSceneId ? state.scenes[state.activeSceneId] : null;
      var prevOutcome = prevScene ? computeOutcomeForScene(prevScene) : null;
      var next = reduceEvent(prev, action);
      if (next === prev) return state;
      state = next;
      var sid = action.sceneId || state.activeSceneId;
      var scene = sid ? state.scenes[sid] : null;
      if (action.type === "drag") {
        if (scene) applyDragPosition(scene);
        return state;
      }
      if (action.type === "focus") return state;
      if (scene && ["step_forward", "step_backward", "rewind", "seek", "step", "swap", "select_row"].includes(action.type)) {
        call("onLocalInteraction", { request_id: scene.request_id, type: action.type });
      }
      render();
      if (!scene) return state;
      var outcome = computeOutcomeForScene(scene);
      var stepChanged = !prevOutcome || prevOutcome.step !== outcome.step ||
        prevOutcome.currentEventId !== outcome.currentEventId;
      var outcomeChanged = !prevOutcome ||
        prevOutcome.value !== outcome.value ||
        prevOutcome.copy !== outcome.copy ||
        prevOutcome.hasCopy !== outcome.hasCopy ||
        JSON.stringify(prevOutcome.error) !== JSON.stringify(outcome.error) ||
        prevOutcome.step !== outcome.step ||
        JSON.stringify(prevOutcome.mask) !== JSON.stringify(outcome.mask);
      var hlAction = action.type === "select_row" ? action : null;
      if (stepChanged || action.type === "swap") {
        var hl = highlightFor(scene, outcome, hlAction);
        call("onStepChange", {
          scene_id: scene.scene_id,
          request_id: scene.request_id,
          step: outcome.step,
          total: outcome.total,
          eventId: outcome.currentEventId,
          label: hl.label,
          sources: hl.sourceIds
        });
        call("onSourceHighlight", hl.sourceIds, hl.partId, {
          scene_id: scene.scene_id,
          request_id: scene.request_id,
          step: outcome.step,
          label: hl.label,
          kind: hl.kind
        });
      } else if (action.type === "select_row" && outcome.mask) {
        var rhl = highlightFor(scene, outcome, action);
        call("onSourceHighlight", rhl.sourceIds, rhl.partId, {
          scene_id: scene.scene_id,
          request_id: scene.request_id,
          step: outcome.step,
          label: rhl.label,
          kind: rhl.kind
        });
      }
      if (outcomeChanged) {
        call("onOutcomeChange", {
          scene_id: scene.scene_id,
          request_id: scene.request_id,
          outcome: outcome
        });
      }
      return state;
    }

    function normalizeRect(rect) {
      if (!rect || typeof rect !== "object") return null;
      var x = rect.x != null ? rect.x : rect.left;
      var y = rect.y != null ? rect.y : rect.top;
      var w = rect.w != null ? rect.w : rect.width;
      var h = rect.h != null ? rect.h : rect.height;
      if (!isFiniteNumber(x) || !isFiniteNumber(y)) return null;
      var out = { x: x, y: y };
      if (isFiniteNumber(w)) out.w = w;
      if (isFiniteNumber(h)) out.h = h;
      return out;
    }

    function normalizePlacements(raw) {
      if (!raw) return null;
      var items = null;
      if (Array.isArray(raw)) items = raw;
      else if (Array.isArray(raw.placements)) items = raw.placements;
      else if (typeof raw === "object") {
        items = Object.keys(raw).map(function (key) {
          var val = raw[key];
          if (isObject(val)) return Object.assign({ scene_id: key }, val);
          return null;
        }).filter(Boolean);
      }
      if (!items) return null;
      var out = [];
      for (var i = 0; i < items.length; i++) {
        var item = items[i];
        if (!isObject(item)) continue;
        var sid = item.scene_id || item.sceneId || item.id;
        if (!isString(sid) || !sid) continue;
        var inner = isObject(item.placement) ? item.placement : null;
        var rect = normalizeRect(item.rect) || normalizeRect(inner && inner.rect) || normalizeRect(inner) || normalizeRect(item);
        var placement = { scene_id: sid, rect: rect };
        var layout = item.layout || (inner && inner.layout);
        if (layout) placement.layout = layout;
        if (item.pin || (inner && inner.pin)) placement.pin = true;
        if (item.dock || (inner && inner.dock)) placement.dock = true;
        out.push(placement);
      }
      return out;
    }

    function getViewport(opts) {
      if (opts && opts.viewport && isFiniteNumber(opts.viewport.width) && isFiniteNumber(opts.viewport.height)) {
        return { width: opts.viewport.width, height: opts.viewport.height };
      }
      if (typeof ad.getViewport === "function") {
        try {
          var v = ad.getViewport();
          if (v && isFiniteNumber(v.width) && isFiniteNumber(v.height)) {
            return { width: v.width, height: v.height };
          }
        } catch (_e) {
          /* ignore */
        }
      }
      if (win && isFiniteNumber(win.innerWidth) && isFiniteNumber(win.innerHeight) && win.innerWidth > 0) {
        return { width: win.innerWidth, height: win.innerHeight };
      }
      return { width: 0, height: 0 };
    }

    function collectScenes() {
      var out = [];
      var sids = Object.keys(state.scenes);
      for (var i = 0; i < sids.length; i++) {
        var sid = sids[i];
        var sc = state.scenes[sid];
        if (sc.request_id !== state.activeRequestId) continue;
        var el = sceneEls[sid];
        if (!el) continue;
        var r = typeof el.getBoundingClientRect === "function" ? el.getBoundingClientRect() : null;
        var variant = pickVariant(sc.variants, sc.selectedVariant);
        var width = r && isFiniteNumber(r.width) && r.width > 0 ? r.width : variant ? variant.width : 0;
        var height = r && isFiniteNumber(r.height) && r.height > 0 ? r.height : variant ? variant.height : 0;
        out.push({
          scene_id: sid,
          request_id: sc.request_id,
          mode: sc.mode,
          status: sc.status,
          anchor: sc.anchor || null,
          basis: sc.basis || null,
          layout: variant ? variant.layout : null,
          width: width,
          height: height,
          x: sc.drag ? sc.drag.x : null,
          y: sc.drag ? sc.drag.y : null,
          pinned: !!sc.drag,
          variants: (sc.variants || []).map(function (v) {
            return { layout: v.layout, width: v.width, height: v.height };
          })
        });
      }
      return out;
    }

    function fallbackPlacements(scenes) {
      var out = [];
      for (var i = 0; i < scenes.length; i++) {
        var sc = scenes[i];
        var rect = null;
        if (typeof ad.getFallbackRect === "function") {
          try {
            rect = ad.getFallbackRect(sc);
          } catch (_e) {
            rect = null;
          }
        } else if (ad.fallbackRect) {
          rect = typeof ad.fallbackRect === "function" ? ad.fallbackRect(sc) : ad.fallbackRect;
        }
        var nr = normalizeRect(rect);
        if (nr) out.push({ scene_id: sc.scene_id, rect: nr, layout: "fallback" });
      }
      return out;
    }

    function applyPlacements(placements) {
      var byId = {};
      for (var i = 0; i < placements.length; i++) byId[placements[i].scene_id] = placements[i];
      var sids = Object.keys(sceneEls);
      for (var s = 0; s < sids.length; s++) {
        var sid = sids[s];
        var el = sceneEls[sid];
        var sc = state.scenes[sid];
        if (!el || !sc) continue;
        var pl = byId[sid] || null;
        if (pl && pl.layout) el.setAttribute("data-layout", pl.layout);
        if (el.classList) {
          if (pl && pl.pin) el.classList.add("is-pin");
          else el.classList.remove("is-pin");
          if (pl && pl.dock) el.classList.add("is-dock");
          else el.classList.remove("is-dock");
        }
        var rect = null;
        var mode = "none";
        if (sc.drag) {
          rect = { x: sc.drag.x, y: sc.drag.y };
          mode = "drag";
        } else if (pl && pl.rect) {
          rect = pl.rect;
          mode = "solved";
        }
        if (rect) {
          el.style.left = Math.round(rect.x) + "px";
          el.style.top = Math.round(rect.y) + "px";
          if (isFiniteNumber(rect.w)) el.style.width = Math.round(rect.w) + "px";
          if (isFiniteNumber(rect.h)) el.style.height = Math.round(rect.h) + "px";
          el.setAttribute("data-placement", mode);
        }
      }
    }

    function computeLeaders(scenes) {
      var leaders = [];
      if (typeof ad.getAnchorRect !== "function") return leaders;
      for (var i = 0; i < scenes.length; i++) {
        var sc = scenes[i];
        if (!sc.anchor || sc.anchor === "selection") continue;
        var ar = null;
        try {
          ar = ad.getAnchorRect(sc.anchor, sc);
        } catch (_e) {
          ar = null;
        }
        var nr = normalizeRect(ar);
        if (!nr) continue;
        var el = sceneEls[sc.scene_id];
        var cr = el && typeof el.getBoundingClientRect === "function" ? el.getBoundingClientRect() : null;
        leaders.push({
          scene_id: sc.scene_id,
          anchor: sc.anchor,
          cardRect: cr
            ? { x: cr.left != null ? cr.left : cr.x || 0, y: cr.top != null ? cr.top : cr.y || 0, w: cr.width, h: cr.height }
            : null,
          anchorRect: nr
        });
      }
      return leaders;
    }

    function layoutAll(opts) {
      if (disposed) return null;
      var scenes = collectScenes();
      var viewport = getViewport(opts);
      var obstacles = [];
      if (opts && Array.isArray(opts.obstacles)) obstacles = opts.obstacles;
      else if (typeof ad.getObstacles === "function") {
        try {
          obstacles = ad.getObstacles() || [];
        } catch (_e) {
          obstacles = [];
        }
      }
      var placements = null;
      if (typeof ad.solveLayout === "function" && scenes.length > 0) {
        try {
          placements = normalizePlacements(ad.solveLayout(viewport, obstacles, scenes));
        } catch (_e) {
          placements = null;
        }
      }
      if (!placements) placements = fallbackPlacements(scenes);
      applyPlacements(placements);
      var rects = [];
      var sids = Object.keys(sceneEls);
      for (var i = 0; i < sids.length; i++) {
        var el = sceneEls[sids[i]];
        if (el && typeof el.getBoundingClientRect === "function") {
          var r = el.getBoundingClientRect();
          rects.push({
            scene_id: sids[i],
            x: r.left != null ? r.left : r.x || 0,
            y: r.top != null ? r.top : r.y || 0,
            w: r.width,
            h: r.height
          });
        }
      }
      var leaders = computeLeaders(scenes);
      var geometry = {
        viewport: viewport,
        scenes: scenes,
        placements: placements,
        rects: rects,
        leaders: leaders
      };
      call("onGeometryChanged", geometry);
      call("onLeaderEndpoints", leaders);
      return geometry;
    }

    function accept(event) {
      if (disposed) {
        return { accepted: false, reason: "disposed", state: state };
      }
      var sourceIds = null;
      if (typeof ad.getSourceIds === "function") {
        try {
          sourceIds = ad.getSourceIds(event);
        } catch (_e) {
          sourceIds = null;
        }
      } else if (Array.isArray(ad.sources)) {
        sourceIds = ad.sources
          .map(function (b) {
            return b && b.id;
          })
          .filter(isString);
      }
      var verifiedCrop = false;
      if (typeof ad.isVerifiedCrop === "function") {
        try {
          verifiedCrop = !!ad.isVerifiedCrop(event);
        } catch (_e2) {
          verifiedCrop = false;
        }
      }
      var options = {
        sourceIds: sourceIds,
        verifiedCrop: verifiedCrop,
        sanitizeSvg: typeof ad.sanitizeSvg === "function" ? ad.sanitizeSvg : sanitizeSvg
      };
      var res = applySceneUpdate(state, event, options);
      if (!res.accepted) {
        call("onRejected", {
          request_id: event && event.request_id,
          scene_id: event && event.scene_id,
          rev: event && event.rev,
          reason: res.reason,
          errors: res.errors || []
        });
        return res;
      }
      state = res.state;
      if (res.firstOwned) {
        call("onSceneOwned", {
          request_id: res.request_id,
          scene_id: res.scene_id,
          requestId: res.request_id,
          sceneId: res.scene_id
        });
      }
      render();
      var scene = state.scenes[res.scene_id];
      var outcome = scene ? computeOutcomeForScene(scene) : null;
      if (scene && outcome) emitScene(scene, outcome, null);
      call("onStatusChange", {
        scene_id: res.scene_id,
        request_id: res.request_id,
        status: res.status,
        final: !!res.final,
        recovered: !!res.recovered,
        rev: res.rev
      });
      return res;
    }

    function updateGeometry(opts) {
      if (disposed) return null;
      return layoutAll(opts || {});
    }

    function clear() {
      if (disposed) return;
      state = createRuntimeState();
      var sids = Object.keys(sceneEls);
      for (var i = 0; i < sids.length; i++) detach(sceneEls[sids[i]]);
      sceneEls = {};
      call("onSourceHighlight", [], null, { kind: "clear" });
      call("onGeometryChanged", { viewport: getViewport(), scenes: [], placements: [], rects: [], leaders: [] });
    }

    function dispose() {
      if (disposed) return;
      clear();
      if (root.parentNode) root.parentNode.removeChild(root);
      if (win && typeof win.removeEventListener === "function" && resizeHandler) {
        win.removeEventListener("resize", resizeHandler);
      }
      disposed = true;
    }

    var resizeHandler = function () {
      if (!disposed) layoutAll();
    };
    if (win && typeof win.addEventListener === "function") {
      win.addEventListener("resize", resizeHandler);
    }

    // Initial reduced-motion marker on the root.
    var reducedInitial = prefersReducedMotion();
    root.setAttribute("data-reduced-motion", reducedInitial ? "true" : "false");
    if (reducedInitial) root.setAttribute("class", "hc-canvas-root hc-reduced-motion");

    return {
      accept: accept,
      updateGeometry: updateGeometry,
      clear: clear,
      dispose: dispose,
      getState: function () {
        return state;
      },
      getElement: function () {
        return root;
      }
    };
  }

  return {
    VERSION: VERSION,
    RECOVERY_PROMPT: RECOVERY_PROMPT,
    INITIAL_VALUE: INITIAL_VALUE,
    createCanvas: createCanvas,
    createRuntimeState: createRuntimeState,
    applySceneUpdate: applySceneUpdate,
    reduceEvent: reduceEvent,
    seek: seek,
    computeOutcome: computeOutcome,
    computeOutcomeForScene: computeOutcomeForScene,
    describeOutcome: describeOutcome,
    runEffects: runEffects,
    deriveEventOrder: deriveEventOrder,
    sanitizeSvg: sanitizeSvg,
    isSuppressed: isSuppressed,
    pickVariantName: pickVariantName
  };
});
