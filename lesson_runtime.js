/* Honeycomb Lens generative diagrams runtime (v2) — the WebKit renderer.
 *
 * UMD/CommonJS: works via require() in Node and via <script> in a browser,
 * exposing globalThis.HoneycombLessonRuntime. Requires lesson_contract.js
 * (HoneycombLessonContract) to be loaded first.
 *
 * The model never writes SVG. This runtime composes validated elements into
 * SVG at paint time, measures text, routes links between node boxes, samples
 * plot curves, and mounts trusted local interactions. It never performs
 * network calls. Later revisions never reset the learner's edits (params,
 * chosen options, current step, revealed elements persist by stable id).
 *
 * Pure state API (no DOM — Node-testable):
 *   createLessonState(), applyLessonUpdate(state, event, options),
 *   reduceLessonEvent(state, action), computeView(lessonState),
 *   renderBeatSvg(beat, view, options), measureLesson(lesson, view, options)
 *
 * DOM API:
 *   createLessonCanvas(host, adapters) ->
 *     {accept, updateGeometry, clear, dispose, getState, getElement}
 *
 * Adapters (same shape as the v1 canvas runtime):
 *   solveLayout(viewport, obstacles, scenes), getViewport(), getObstacles(),
 *   getFallbackRect(scene), getAnchorRect(anchor, scene), getSourceIds(event),
 *   isVerifiedCrop(event), prefersReducedMotion(), onSourceHighlight(info),
 *   onGeometryChanged(geometry), onLessonOwned(info), onRejected(info),
 *   onLocalInteraction(info), onOutcomeChange(info), onStatusChange(info)
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(require("./lesson_contract.js"));
  } else {
    root.HoneycombLessonRuntime = factory(root.HoneycombLessonContract);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (contract) {
  "use strict";

  if (!contract || typeof contract.validateLessonUpdate !== "function") {
    throw new Error("HoneycombLessonRuntime requires HoneycombLessonContract (lesson_contract.js)");
  }

  var VERSION = 2;

  /* Visual constants (CSS px; the card width adapts via options.cardWidth). */
  var CARD_WIDTH = 400;
  /* Ink-mode board widths tried in order before falling back to the panel;
     the SVG board is 48 px narrower than the card (padding). */
  var INK_WIDTHS = [448, 400, 360, 320];
  var VISUAL_PAD = 12;
  var LINE_GAP = 8;
  var NODE_H = 30;
  var NODE_PAD_X = 12;
  var FONT = "ui-sans-serif, -apple-system, 'Helvetica Neue', Arial, sans-serif";
  var FONT_MONO = "ui-monospace, 'SF Mono', Menlo, monospace";
  var TONES = ["#6ee7ff", "#ffbb72", "#a99bff", "#ff89b3"]; // 4-tone accents
  var INK = "#f4f7ff";
  var INK_SOFT = "#b6c6dc";

  function esc(value) {
    return String(value === null || value === undefined ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function defaultMeasure(text, fontSize, monospace, role) {
    // Approximate metric for Node tests / first paint; the DOM layer replaces
    // this with real 2D-canvas measureText before layout settles.
    var factor = monospace ? 0.62 : 0.545;
    if (role === "formula" || role === "axis") factor = 0.56;
    else if (role === "subject" || role === "reading") factor = 0.53;
    return Math.ceil(String(text).length * fontSize * factor);
  }

  // Editorial roles resolve their font once (CSS computed style) and the same
  // measurement is used for DOM, SVG and layout. Node tests fall back to the
  // declared sizes from the role table.
  function roleSize(measure, role, fallback) {
    if (measure && typeof measure.roleSize === "function") {
      var s = measure.roleSize(role);
      if (typeof s === "number" && s > 0 && isFinite(s)) return s;
    }
    return fallback;
  }

  function astUsesVar(node, name) {
    if (!Array.isArray(node)) return false;
    if (node[0] === "var") return node[1] === name;
    for (var k = 1; k < node.length; k++) {
      var part = node[k];
      if (Array.isArray(part)) {
        if (typeof part[0] === "string" && astUsesVar(part, name)) return true;
        for (var j = 0; j < part.length; j++) {
          if (Array.isArray(part[j]) && astUsesVar(part[j], name)) return true;
        }
      }
    }
    return false;
  }

  function boundDragPoint(elem, inter) {
    // Bind an existing plot point to the beat's drag parameter only when the
    // point's x expression is exactly that declared parameter. No topic or
    // label strings are consulted: the binding is purely structural.
    if (!inter || inter.kind !== "drag" || typeof inter.param !== "string") return null;
    var points = elem.points || [];
    for (var i = 0; i < points.length; i++) {
      var pt = points[i];
      // Exact match only: " p " or "p+0" is a different expression, not the param.
      if (pt && typeof pt.x === "string" && pt.x === inter.param) {
        return { index: i, point: pt, interaction: inter };
      }
    }
    return null;
  }

  function evalPlotPoint(ast, params) {
    if (!ast) return null;
    var v = contract.evalExprSafe(ast, params);
    return typeof v === "number" && isFinite(v) ? v : null;
  }

  function fmtNum(value) {
    if (value === null || value === undefined || !isFinite(value)) return "—";
    var rounded = Math.round(value * 10000) / 10000;
    if (Math.abs(rounded - Math.round(rounded)) < 1e-9) return String(Math.round(rounded));
    return String(rounded);
  }

  function fmtWithUnit(value, unit) {
    if (!unit) return fmtNum(value);
    return /^[$£€¥₹]$/.test(unit) ? unit + fmtNum(value) : fmtNum(value) + unit;
  }

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function decimalsOf(n) {
    var s = String(n);
    if (s.indexOf("e-") >= 0) {
      var parts = s.split("e-");
      return Math.min(12, parseInt(parts[1], 10) + ((parts[0].split(".")[1] || "").length));
    }
    var dot = s.indexOf(".");
    return dot < 0 ? 0 : Math.min(12, s.length - dot - 1);
  }

  // The last legal value on the declared grid (min + k * step <= max). A max
  // that falls between steps (0…1 step 0.4) must NOT become a value off the
  // grid: the endpoint is 0.8 everywhere (range, keys, ARIA, pointer).
  function stepGridMax(min, max, step) {
    if (!(step > 0)) return max;
    var decimals = Math.min(12, Math.max(decimalsOf(step), decimalsOf(min)));
    var f = Math.pow(10, decimals);
    var kMax = Math.floor((max - min) / step + 1e-9);
    var last = Math.round((min + Math.max(0, kMax) * step) * f) / f;
    return Math.min(max, last);
  }

  // Snap to the declared grid RELATIVE TO min (min + k * step), then remove
  // floating-point noise so 0.1 + 0.2 renders as 0.3. Every path that sets a
  // parameter (drag, range, keys, initial value) goes through this one rule.
  function snapToStep(value, min, max, step) {
    if (!(step > 0)) return clamp(value, min, max);
    var decimals = Math.min(12, Math.max(decimalsOf(step), decimalsOf(min)));
    var f = Math.pow(10, decimals);
    // Clamp the step INDEX first so the result always sits on the grid; the
    // epsilon keeps an exact half-step like 0.15 on a 0.1 grid from rounding
    // down because (0.15 / 0.1) is 1.4999999999999998 in binary.
    var kMax = Math.max(0, Math.floor((max - min) / step + 1e-9));
    var k = clamp(Math.round((value - min) / step + 1e-9), 0, kMax);
    var snapped = Math.round((min + k * step) * f) / f;
    return clamp(snapped, min, max);
  }

  function compileAll(lesson) {
    // Pre-compile every expression in a lesson once per revision.
    var params = declaredParams(lesson);
    var out = { when: {}, rotate: {}, curves: {}, at: {}, points: {}, readouts: {} };
    (lesson.beats || []).forEach(function (beat) {
      (beat.elements || []).forEach(function (elem, ei) {
        // `when` also works on elements WITHOUT an id (conditional notes,
        // links): those are keyed by their beat id + element index, never by
        // a shared "?" key that made two branches overwrite each other.
        if (elem.when) out.when[elem.id || ("#" + beat.id + ":" + ei)] = contract.compileExpr(elem.when, params).ast || null;
        if (elem.rotate) out.rotate[elem.id || "?"] = contract.compileExpr(elem.rotate, params).ast || null;
        if (elem.t === "plot") {
          (elem.curves || []).forEach(function (c) {
            out.curves[elem.id + ":" + c.expr] = contract.compileExpr(c.expr, params).ast || null;
          });
          ["vlines", "hlines", "points"].forEach(function (list) {
            (elem[list] || []).forEach(function (item, idx) {
              if (list === "points") {
                out.points[elem.id + ":" + idx + ":x"] = contract.compileExpr(item.x, params).ast || null;
                out.points[elem.id + ":" + idx + ":y"] = contract.compileExpr(item.y, params).ast || null;
              } else {
                out.at[elem.id + ":" + list + ":" + idx] = contract.compileExpr(item.at, params).ast || null;
              }
            });
          });
        }
      });
      var inter = beat.interaction;
      if (inter && inter.readouts) {
        inter.readouts.forEach(function (r, idx) {
          out.readouts[inter.id + ":" + idx] = contract.compileExpr(r.expr, params).ast || null;
        });
      }
    });
    return out;
  }

  function declaredParams(lesson) {
    var params = {};
    (lesson.beats || []).forEach(function (beat) {
      var inter = beat.interaction;
      if (inter && (inter.kind === "drag" || inter.kind === "value") && inter.param) {
        params[inter.param] = true;
      }
    });
    return params;
  }

  function revealTargets(lesson) {
    // Every element id gated behind a reveal effect starts hidden.
    var targets = {};
    (lesson.beats || []).forEach(function (beat) {
      var inter = beat.interaction;
      if (!inter) return;
      var items = inter.options || inter.steps || [];
      items.forEach(function (item) {
        (item.reveal || []).forEach(function (id) { targets[id] = true; });
      });
    });
    return targets;
  }

  function initialParams(lesson) {
    var params = {};
    (lesson.beats || []).forEach(function (beat) {
      var inter = beat.interaction;
      if (!inter) return;
      if (inter.kind === "drag") {
        // Without a model-chosen start, open mid-range: the minimum is
        // usually a degenerate state (a $0 price, a 0° angle).
        var start = typeof inter.start === "number" ? inter.start : (inter.min + inter.max) / 2;
        params[inter.param] = snapToStep(start, inter.min, inter.max, inter.step);
      }
      if (inter.kind === "value") {
        if (inter.options && inter.options.length) params[inter.param] = inter.options[0].value;
        else if (inter.input) params[inter.param] = inter.input.min;
      }
    });
    return params;
  }

  /* ------------------------------------------------------------------ */
  /* Pure lesson state                                                   */
  /* ------------------------------------------------------------------ */

  function createLessonState() {
    return {
      lessons: {},
      activeLessonId: null,
      requestId: null,
      localInteractions: 0
    };
  }

  function cloneLessonState(state) {
    return JSON.parse(JSON.stringify(state));
  }

  function activeLesson(state) {
    return state.lessons[state.activeLessonId] || null;
  }

  function applyLessonUpdate(state, event, options) {
    options = options || {};
    var chk = contract.validateLessonUpdate(event, options.sourceIds || null, !!options.verifiedCrop);
    if (!chk.ok) {
      if (options.onRejected) options.onRejected({ errors: chk.errors, event: event });
      return { accepted: false, final: false, reason: "invalid", errors: chk.errors };
    }
    var update = chk.update;
    var existing = state.lessons[update.lesson_id] || null;
    if (existing) {
      if (update.rev <= existing.rev) {
        return { accepted: false, final: false, reason: "stale" };
      }
      // Later revision of the SAME lesson: never reset learner state.
      existing.rev = update.rev;
      existing.phase = update.phase;
      existing.final = update.final;
      existing.lesson = update.lesson;
      existing.compiled = compileAll(update.lesson);
      // New beats may declare new params: seed only the missing ones.
      var seeded = initialParams(update.lesson);
      Object.keys(seeded).forEach(function (k) {
        if (!(k in existing.params)) existing.params[k] = seeded[k];
      });
    } else {
      if (state.activeLessonId && update.lesson_id !== state.activeLessonId && update.rev !== 1) {
        return { accepted: false, final: false, reason: "superseded" };
      }
      state.lessons = {}; // one active lesson: a fresh manual request supersedes
      state.lessons[update.lesson_id] = {
        lessonId: update.lesson_id,
        requestId: update.request_id,
        rev: update.rev,
        phase: update.phase,
        final: update.final,
        lesson: update.lesson,
        params: initialParams(update.lesson),
        interactions: {},
        revealed: {},
        highlighted: {},
        paintedBeats: {},
        compiled: compileAll(update.lesson)
      };
    }
    state.activeLessonId = update.lesson_id;
    state.requestId = update.request_id;
    var ls = state.lessons[update.lesson_id];
    if (update.final) ls.completedAt = Date.now ? Date.now() : 0;
    return {
      accepted: true,
      final: update.final,
      phase: update.phase,
      lessonId: update.lesson_id,
      newBeats: countNewBeats(ls, update.lesson),
      lesson: update.lesson
    };
  }

  function countNewBeats(lessonState, lesson) {
    var fresh = 0;
    (lesson.beats || []).forEach(function (beat) {
      if (!lessonState.paintedBeats[beat.id]) {
        lessonState.paintedBeats[beat.id] = true;
        fresh += 1;
      }
    });
    return fresh;
  }

  function reduceLessonEvent(state, action) {
    var ls = state.lessons[action.lessonId || state.activeLessonId];
    if (!ls) return state;
    state.localInteractions += 1;
    var lesson = ls.lesson;
    var inter = null;
    (lesson.beats || []).forEach(function (beat) {
      if (beat.interaction && beat.interaction.id === action.interactionId) inter = beat.interaction;
    });
    if (!inter) return state;

    if (inter.kind === "select" && action.type === "select") {
      var idx = clamp(action.index | 0, 0, inter.options.length - 1);
      var prev = ls.interactions[inter.id] || {};
      if (prev.index !== idx) {
        // Options are alternatives: retire the previous option's reveals,
        // then apply the chosen one's effects.
        if (prev.index !== undefined && inter.options[prev.index]) {
          (inter.options[prev.index].reveal || []).forEach(function (id) { delete ls.revealed[id]; });
        }
      }
      var opt = inter.options[idx];
      (opt.reveal || []).forEach(function (id) { ls.revealed[id] = true; });
      (opt.hide || []).forEach(function (id) { delete ls.revealed[id]; });
      ls.highlighted = {};
      (opt.highlight || []).forEach(function (id) { ls.highlighted[id] = true; });
      if (opt.set) applySet(ls.params, opt.set);
      ls.interactions[inter.id] = { kind: "select", index: idx };
    } else if (inter.kind === "step" && action.type === "step") {
      var prevStep = ls.interactions[inter.id] || { index: 0 };
      var next = action.index !== undefined ? action.index : prevStep.index + (action.delta || 1);
      next = clamp(next | 0, 0, inter.steps.length - 1);
      // Steps are cumulative: replay reveals/hides from step 0..next so
      // previous work stays visible and retraceable.
      ls.revealed = {};
      ls.highlighted = {};
      for (var s = 0; s <= next; s++) {
        var step = inter.steps[s];
        (step.reveal || []).forEach(function (id) { ls.revealed[id] = true; });
        (step.hide || []).forEach(function (id) { delete ls.revealed[id]; });
        if (step.set) applySet(ls.params, step.set);
      }
      (inter.steps[next].highlight || []).forEach(function (id) { ls.highlighted[id] = true; });
      ls.interactions[inter.id] = { kind: "step", index: next };
    } else if ((inter.kind === "drag" || inter.kind === "value") && action.type === "param") {
      var value = Number(action.value);
      if (isFinite(value)) {
        if (inter.kind === "drag") {
          value = snapToStep(value, inter.min, inter.max, inter.step);
        } else if (inter.options) {
          var best = inter.options[0].value;
          inter.options.forEach(function (o) {
            if (Math.abs(o.value - value) < Math.abs(best - value)) best = o.value;
          });
          value = best;
        } else if (inter.input) {
          value = snapToStep(value, inter.input.min, inter.input.max, inter.input.step);
        }
        ls.params[inter.param] = value;
        ls.interactions[inter.id] = { kind: inter.kind, value: value };
      }
    } else if (action.type === "finish_reveal") {
      ls.revealFinished = true;
    }
    return state;
  }

  function applySet(params, setMap) {
    Object.keys(setMap || {}).forEach(function (k) {
      var v = setMap[k];
      params[k] = typeof v === "number" ? v : parseFloat(v);
    });
  }

  function computeView(lessonState) {
    if (!lessonState) return { params: {}, visible: {}, highlighted: {}, readouts: {}, gated: {}, hiddenAnon: {} };
    var lesson = lessonState.lesson;
    var params = lessonState.params;
    var compiled = lessonState.compiled;
    var gated = revealTargets(lesson);
    var visible = {};
    var hiddenAnon = {};
    // Index every node definition by id so a later beat's links can find the
    // node they connect to even when that node was declared in another beat.
    var nodesById = {};
    var highlighted = lessonState.highlighted || {};
    (lesson.beats || []).forEach(function (beat) {
      (beat.elements || []).forEach(function (elem, ei) {
        var id = elem.id;
        if (id && elem.t === "node") nodesById[id] = elem;
        if (!id) {
          var akey = "#" + beat.id + ":" + ei;
          if (elem.when) {
            var anonAst = compiled.when[akey];
            if (anonAst && !contract.evalExprSafe(anonAst, params)) { hiddenAnon[akey] = true; return; }
          }
          if (elem.t !== "link") visible["anon:" + akey] = true;
          return;
        }
        if (gated[id] && !lessonState.revealed[id]) return;
        if (elem.when) {
          var ast = compiled.when[id];
          if (ast && !contract.evalExprSafe(ast, params)) return;
        }
        visible[id] = true;
      });
    });
    var readouts = {};
    (lesson.beats || []).forEach(function (beat) {
      var inter = beat.interaction;
      if (inter && inter.readouts) {
        var rows = [];
        inter.readouts.forEach(function (r, idx) {
          var ast = compiled.readouts[inter.id + ":" + idx];
          rows.push({ label: r.label, value: ast ? fmtNum(contract.evalExprSafe(ast, params)) : "—" });
        });
        readouts[inter.id] = rows;
      }
    });
    return { params: params, visible: visible, highlighted: highlighted, readouts: readouts, gated: gated, hiddenAnon: hiddenAnon, nodesById: nodesById };
  }

  /* ------------------------------------------------------------------ */
  /* SVG composition (pure; per beat)                                    */
  /* ------------------------------------------------------------------ */

  function renderBeatSvg(beat, view, options) {
    options = options || {};
    var measure = options.measure || defaultMeasure;
    var cardWidth = options.cardWidth || CARD_WIDTH;
    var inner = Math.max(160, cardWidth - VISUAL_PAD * 2);
    var toneFill = options.tones || TONES;
    var ink = options.ink || INK;
    var inkSoft = options.inkSoft || INK_SOFT;
    var state = {
      y: VISUAL_PAD,
      fragments: [],
      width: inner,
      measure: measure,
      tones: toneFill,
      ink: ink,
      inkSoft: inkSoft,
      view: view,
      editorial: !!options.editorial,
      beat: beat,
      interaction: beat.interaction || null,
      readouts: beat.interaction && view.readouts ? (view.readouts[beat.interaction.id] || []) : []
    };
    var elements = beat.elements || [];
    // Id-less elements (conditional notes/links) hidden by their `when`.
    var hiddenEls = new Set();
    var hiddenAnon = view && view.hiddenAnon;
    if (hiddenAnon) {
      elements.forEach(function (elem, ei) {
        if (!elem.id && hiddenAnon["#" + beat.id + ":" + ei]) hiddenEls.add(elem);
      });
    }
    state.hiddenEls = hiddenEls;
    var nodes = elements.filter(e => e.t === "node" && !isHidden(state,e));
    var links = elements.filter(e => e.t === "link");
    // A link may connect to a node defined in ANOTHER beat (the query row
    // stays while the KV row changes). Pull those node definitions in from
    // the lesson's node index so the wires can actually be drawn; foreign
    // nodes go first so they form the top row. Links hidden by their own
    // `when` must not drag their endpoints into a beat they don't belong to.
    if (links.length && view && view.nodesById) {
      var haveNode = {};
      nodes.forEach(function (n) { haveNode[n.id] = true; });
      var foreign = [];
      links.forEach(function (l) {
        if (isHidden(state, l)) return;
        [l.from, l.to].forEach(function (nid) {
          if (!nid || haveNode[nid]) return;
          var def = view.nodesById[nid];
          if (def && !isHidden(state, def)) { haveNode[nid] = true; foreign.push(def); }
        });
      });
      if (foreign.length) nodes = foreign.concat(nodes);
    }
    var localNodes = elements.filter(function (e) { return e.t === "node"; });
    var networkPlaced = false;
    elements.forEach(function (elem) {
      if (!networkPlaced && nodes.length && (elem === localNodes[0] ||
          (!localNodes.length && elem.t !== "link" && elem.t !== "node"))) {
        networkPlaced = true;
        placeNetwork(nodes, links, state);
      }
      if (elem.t !== "node" && elem.t !== "link") placeElement(elem, state);
    });
    if (!networkPlaced && nodes.length) placeNetwork(nodes, links, state);
    // Notes targeted at placed elements render as margin lines after them.
    var height = Math.max(state.y + VISUAL_PAD, 48);
    var svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + inner + " " + height +
      '" width="' + inner + '" height="' + height + '" ' +
      (state.handleAttrs
        ? state.handleAttrs
        : 'role="' + (links.length ? 'group' : 'img') + '" aria-label="' + esc((beat.caption || "").slice(0, 90)) + '"') +
      ' data-beat-id="' + esc(beat.id) + '">';
    svg += '<title>' + esc((beat.caption || "").slice(0, 90)) + "</title>";
    svg += state.fragments.join("");
    svg += "</svg>";
    return { svg: svg, width: inner, height: height };
  }

  function isHidden(state, elem) {
    if (!elem.id) return !!(state.hiddenEls && state.hiddenEls.has(elem));
    if (state.view.gated[elem.id] && !state.view.visible[elem.id]) return true;
    return !state.view.visible[elem.id];
  }

  function highlightClass(state, elem) {
    if (elem.id && state.view.highlighted[elem.id]) return "hc-el hc-el-hot";
    return "hc-el";
  }

  function tone(state, elem) {
    var t = typeof elem.tone === "number" ? elem.tone : 0;
    return state.tones[clamp(t, 0, 3)];
  }

  function placeElement(elem, state) {
    if (isHidden(state, elem)) return;
    switch (elem.t) {
      case "text": placeText(elem, state); break;
      case "equation": placeEquation(elem, state); break;
      case "plot": placePlot(elem, state); break;
      case "matrix": placeMatrix(elem, state); break;
      case "sequence": placeSequence(elem, state); break;
      case "path": placePath(elem, state); break;
      case "note": placeNote(elem, state); break;
      default: break;
    }
  }

  function placeText(elem, state) {
    var size = 15;
    var w = Math.min(state.measure(elem.text, size, false) + 4, state.width);
    var lines = wrapText(elem.text, state.width, size, state.measure);
    var h = lines.length * (size + 4) + 6;
    var fill = elem.style === "accent" ? state.tones[0] : elem.style === "proposed" ? state.tones[3] : state.ink;
    var frag = '<g class="' + highlightClass(state, elem) + '">';
    lines.forEach(function (line, i) {
      frag += '<text x="' + VISUAL_PAD + '" y="' + (state.y + size + i * (size + 4)) +
        '" font-family="' + FONT + '" font-size="' + size + '" fill="' + fill + '">' + esc(line) + "</text>";
    });
    if (elem.mark === "underline" && lines.length) {
      var lastW = Math.min(state.measure(lines[lines.length - 1], size, false) + 4, state.width);
      frag += '<path d="M ' + VISUAL_PAD + " " + (state.y + size + (lines.length - 1) * (size + 4) + 4) +
        " L " + (VISUAL_PAD + lastW) + " " + (state.y + size + (lines.length - 1) * (size + 4) + 4) +
        '" stroke="' + fill + '" stroke-width="2" fill="none" class="hc-hand"/>';
    }
    if (elem.mark === "circle" && lines.length > 1) {
      // A ring around wrapped lines would cut through them; loop the block.
      frag += '<rect x="' + (VISUAL_PAD - 6) + '" y="' + (state.y - 2) + '" width="' + (w + 12) + '" height="' + (h + 2) +
        '" rx="14" stroke="' + fill + '" stroke-width="2" fill="none" class="hc-hand"/>';
    } else if (elem.mark === "circle") {
      frag += '<ellipse cx="' + (VISUAL_PAD + w / 2) + '" cy="' + (state.y + h / 2) + '" rx="' + (w / 2 + 8) +
        '" ry="' + (h / 2 + 4) + '" stroke="' + fill + '" stroke-width="2" fill="none" class="hc-hand"/>';
    }
    frag += "</g>";
    state.fragments.push(frag);
    state.y += h + LINE_GAP;
  }

  function wrapRoleText(text, maxWidth, measure, role) {
    var size = roleSize(measure, role, 17.3);
    var words = [];
    String(text).split(/\s+/).forEach(function (word) {
      var part = "";
      for (var char of word) {
        if (part && measure(part + char, size, false, role) > maxWidth) {
          words.push(part);
          part = "";
        }
        part += char;
      }
      words.push(part);
    });
    var lines = [];
    var line = "";
    words.forEach(function (word) {
      var candidate = line ? line + " " + word : word;
      if (measure(candidate, size, false, role) <= maxWidth || !line) line = candidate;
      else { lines.push(line); line = word; }
    });
    if (line) lines.push(line);
    return lines.length ? lines : [""];
  }

  function wrapText(text, maxWidth, size, measure) {
    var words = [];
    String(text).split(/\s+/).forEach(function (word) {
      var part = "";
      for (var char of word) {
        if (part && measure(part + char, size, false) > maxWidth) {
          words.push(part);
          part = "";
        }
        part += char;
      }
      words.push(part);
    });
    var lines = [];
    var line = "";
    words.forEach(function (word) {
      var candidate = line ? line + " " + word : word;
      if (measure(candidate, size, false) <= maxWidth || !line) {
        line = candidate;
      } else {
        lines.push(line);
        line = word;
      }
    });
    if (line) lines.push(line);
    return lines.length ? lines : [""];
  }

  // Project each primitive into the same axonometric space. The geometry
  // depends only on shape; the lesson supplies the semantics and colour.
  function nodeGlyph(shape) {
    var art = '<ellipse cx="0" cy="22" rx="27" ry="9" fill="currentColor" opacity=".09"/>';
    if (shape === "circle") {
      art += '<circle r="21" fill="currentColor" fill-opacity=".17" stroke="currentColor"/>';
      for (var r of [0,60,120]) {
        art += '<ellipse rx="21" ry="8" transform="rotate('+r+')" stroke="currentColor" stroke-opacity=".63" fill="none"/>';
      }
      return art + '<circle class="hc-core" r="7" fill="currentColor"/><circle r="3" fill="white"/>';
    }
    if (shape === "pill") {
      for (var y = 11; y >= -11; y -= 11) {
        art += '<g transform="translate(0 '+y+')" stroke="currentColor" stroke-width=".9">' +
          '<path d="M-23 0v6a23 10 0 0 0 46 0v-6" fill="#101c2f"/>' +
          '<ellipse rx="23" ry="10" fill="#0d1d32"/><ellipse rx="23" ry="10" fill="currentColor" fill-opacity=".24"/>' +
          '<path d="M-17 10l5 2" stroke-width="2" stroke-linecap="round"/></g>';
      }
      return art + '<ellipse class="hc-core" cy="-11" rx="10" ry="4" fill="currentColor"/>';
    }
    for (var offset of [10,0,-10]) {
      art += '<g transform="translate(0 '+offset+')" stroke="currentColor" stroke-linejoin="round" stroke-width="1">' +
        '<path d="M-27 0l27 14 27-14v5L0 19-27 5Z" fill="#132038"/>' +
        '<path d="M0 14L27 0v5L0 19Z" fill="currentColor" fill-opacity=".44"/>' +
        '<path d="M-27 0L0-14 27 0 0 14Z" fill="#111d30"/>' +
        '<path d="M-27 0L0-14 27 0 0 14Z" fill="currentColor" fill-opacity=".28"/></g>';
    }
    return art + '<path class="hc-core" d="M-13-10L0-17 13-10 0-3Z" fill="currentColor"/>';
  }

  // Give each connection its own lane. Keep prose off the wires, particularly
  // when several connections share one endpoint.
  function placeNetwork(nodes, links, state) {
    var W = state.width, cols = Math.min(4, nodes.length);
    var cell = (W - 8) / cols;
    var lines = nodes.map(function (n) { return wrapText(n.label, cell - 10, 12, state.measure); });
    var pos = new Map(), y = state.y + 10;
    var edges = links.filter(function (e) {
      return nodes.some(n => n.id === e.from) && nodes.some(n => n.id === e.to) && !isHidden(state, e);
    });
    var routes = [], bodies = [], labels = new Map();
    for (var i = 0; i < nodes.length; i += cols) {
      var group = nodes.slice(i, i + cols);
      var lanes = edges.filter(e => group.some(n => n.id === e.from) && group.some(n => n.id === e.to)).length;
      y += 33 + (lanes ? 20 + 11 * lanes : 0);
      group.forEach(function (n, j) {
        var x = W / 2 + (j - (group.length - 1) / 2) * cell;
        var c = tone(state, n);
        pos.set(n.id, { x: x, y: y });
        var interactive = edges.some(e => e.from === n.id || e.to === n.id);
        var attrs = interactive ? ' data-node="'+esc(n.id)+'" role="button" tabindex="0" aria-pressed="false" aria-label="Trace '+esc(n.label)+'"' : '';
        var glyph = '<g'+attrs+'><g transform="translate(' + x + ' ' + y + ')" class="' + highlightClass(state,n) + '" color="' + c + '">' +
          nodeGlyph(n.shape) + '</g>';
        lines[i+j].forEach(function (line, k) {
          glyph += '<text x="' + x + '" y="' + (y + 49 + k * 15) + '" text-anchor="middle" font-size="12" font-weight="550" fill="' + state.ink + '">' + esc(line) + '</text>';
        });
        bodies.push(glyph + "</g>");
      });
      y += 50 + 15 * Math.max(...lines.slice(i,i+cols).map(l => l.length));
    }
    edges.sort((a,b) => Math.abs(pos.get(a.from).x-pos.get(a.to).x) - Math.abs(pos.get(b.from).x-pos.get(b.to).x));
    var lanesByRow = new Map();
    edges.forEach(function (e,index) {
      var a = pos.get(e.from), b = pos.get(e.to);
      var c = labels.get(e.label)?.color || state.tones[index % state.tones.length];
      var lane = lanesByRow.get(a.y) || 0;
      lanesByRow.set(a.y,lane+1);
      var start = a.y - 27, end = b.y - 27;
      var top = start - 24 - 14 * lane;
      var d = 'M'+a.x+' '+start+' C'+a.x+' '+top+' '+b.x+' '+top+' '+b.x+' '+end;
      if (a.y !== b.y) {
        var side = a.x < W/2 ? 3 : W-3;
        d = 'M'+a.x+' '+a.y+' C'+side+' '+a.y+' '+side+' '+b.y+' '+b.x+' '+b.y;
      }
      var dash = e.style === 'dashed' ? ' stroke-dasharray="4 5"' : '';
      var pair = ' data-from="'+esc(e.from)+'" data-to="'+esc(e.to)+'"';
      routes.push('<g'+pair+'><path '+(dash ? '' : 'pathLength="1" ')+'class="hc-wire" d="'+d+'" fill="none" stroke="'+c+'" stroke-width="1.6"'+dash+'/>');
      if (e.style === 'arrow' && a.y === b.y) {
        routes.push('<path d="M'+(b.x-4)+' '+(end-6)+' l4 6 4 -6" fill="none" stroke="'+c+'" stroke-width="2"/>');
      }
      routes.push('</g>');
      if (e.label) {
        if (!labels.has(e.label)) labels.set(e.label, { text:e.label, color:c, pair:pair });
        else labels.get(e.label).pair = ""; // A shared legend applies to multiple paths.
      }
    });
    state.fragments.push('<g font-family="'+FONT+'">'+routes.join("")+bodies.join("")+'</g>');
    state.y = y;
    labels.forEach(function (l) {
      state.fragments.push('<g'+l.pair+'>');
      var rows = wrapText(l.text, W - 42, 12, state.measure);
      state.fragments.push('<rect x="12" y="'+(state.y+4)+'" width="12" height="2" rx="1" fill="'+l.color+'"/>');
      rows.forEach(function (row) {
        state.fragments.push('<text x="32" y="'+(state.y+9)+'" font-family="'+FONT+'" font-size="12" fill="'+state.inkSoft+'">'+esc(row)+'</text>');
        state.y += 17;
      });
      state.fragments.push("</g>");
    });
    state.y += 5;
  }

  function placeEquation(elem, state) {
    if (state.editorial) { placeEditorialEquation(elem, state); return; }
    var size = 17;
    var expr = elem.expression;
    var hl = (elem.highlight || [])[0];
    var natural = state.measure(expr, size, true);
    // A long expression is set smaller to fit the board, never clipped.
    if (natural > state.width - 8) size = Math.max(9, Math.floor(size * (state.width - 8) / natural * 10) / 10);
    var frag = '<g class="' + highlightClass(state, elem) + '">';
    var cx = state.width / 2;
    var w = Math.min(state.measure(expr, size, true) + 8, state.width);
    if (hl && expr.indexOf(hl) >= 0) {
      var pre = expr.slice(0, expr.indexOf(hl));
      var post = expr.slice(expr.indexOf(hl) + hl.length);
      var total = state.measure(expr, size, true);
      var startX = Math.max(2, cx - total / 2);
      var offset = 0;
      frag += '<text x="' + startX + '" y="' + (state.y + size) + '" font-family="' + FONT_MONO + '" font-size="' + size + '" fill="' + state.ink + '">';
      if (pre) { frag += esc(pre); offset += state.measure(pre, size, true); }
      frag += '<tspan fill="' + state.tones[3] + '" font-weight="600">' + esc(hl) + "</tspan>";
      offset += state.measure(hl, size, true);
      if (post) frag += esc(post);
      frag += "</text>";
    } else {
      frag += '<text x="' + cx + '" y="' + (state.y + size) + '" text-anchor="middle" font-family="' + FONT_MONO + '" font-size="' + size + '" fill="' + state.ink + '">' + esc(expr) + "</text>";
    }
    frag += "</g>";
    state.fragments.push(frag);
    state.y += size + 10 + LINE_GAP;
  }

  function placeEditorialEquation(elem, state) {
    var expr = elem.expression;
    var hl = (elem.highlight || [])[0];
    var size = roleSize(state.measure, "formula", 17.6);
    var natural = state.measure(expr, size, false, "formula");
    // A long expression is set smaller to fit the board, never clipped.
    if (natural > state.width - 8) size = Math.max(9, Math.floor(size * (state.width - 8) / natural * 10) / 10);
    var total = state.measure(expr, size, false, "formula");
    var cx = state.width / 2;
    var startX = Math.max(2, cx - total / 2);
    var frag = '<g class="' + highlightClass(state, elem) + '">';
    frag += '<text data-role="formula" x="' + startX.toFixed(1) + '" y="' + (state.y + size) + '" fill="var(--ed-ink, currentColor)">';
    if (hl && expr.indexOf(hl) >= 0) {
      var pre = expr.slice(0, expr.indexOf(hl));
      var post = expr.slice(expr.indexOf(hl) + hl.length);
      if (pre) frag += esc(pre);
      frag += '<tspan fill="var(--ed-blue, currentColor)" font-weight="600">' + esc(hl) + "</tspan>";
      if (post) frag += esc(post);
    } else {
      frag += esc(expr);
    }
    frag += "</text></g>";
    state.fragments.push(frag);
    state.y += size + 10 + LINE_GAP;
  }

  // Sample a curve and clip it at the frame in data space: off-screen
  // samples are dropped (not flattened onto the border), and the segment is
  // cut exactly where it crosses the top or bottom of the y range.
  function clippedCurveSegments(ast, params, xAxis, yAxis, count) {
    var lo = yAxis.min, hi = yAxis.max;
    var segments = [], seg = [];
    function pushSeg() { if (seg.length > 1) segments.push(seg); seg = []; }
    function at(xv) {
      var yv = contract.evalExprSafe(ast, Object.assign({ x: xv }, params));
      return (typeof yv === "number" && isFinite(yv)) ? { x: xv, y: yv } : null;
    }
    function cross(a, b, bound) {
      var dy = b.y - a.y;
      if (!dy) return null;
      var t = clamp((bound - a.y) / dy, 0, 1);
      return { x: a.x + (b.x - a.x) * t, y: bound };
    }
    var prev = null;
    for (var s = 0; s <= count; s++) {
      var xv = xAxis.min + ((xAxis.max - xAxis.min) * s) / count;
      var cur = at(xv);
      if (!cur) { pushSeg(); prev = null; continue; }
      var cin = cur.y >= lo && cur.y <= hi;
      if (!prev) { if (cin) seg = [cur]; prev = cur; continue; }
      var pin = prev.y >= lo && prev.y <= hi;
      if (pin && cin) {
        seg.push(cur);
      } else if (pin && !cin) {
        var outBound = cur.y < lo ? lo : hi;
        var c1 = cross(prev, cur, outBound);
        if (c1) seg.push(c1);
        pushSeg();
      } else if (!pin && cin) {
        var inBound = prev.y < lo ? lo : hi;
        var c2 = cross(prev, cur, inBound);
        seg = c2 ? [c2, cur] : [cur];
      } else if ((prev.y < lo && cur.y > hi) || (prev.y > hi && cur.y < lo)) {
        // The segment crosses the whole frame between two samples.
        var a = prev.y < lo ? cross(prev, cur, lo) : cross(prev, cur, hi);
        var b = prev.y < lo ? cross(prev, cur, hi) : cross(prev, cur, lo);
        if (a && b) { pushSeg(); segments.push([a, b]); }
      } else {
        pushSeg();
      }
      prev = cur;
    }
    pushSeg();
    return segments;
  }

  function clipId(beat, elem, suffix) {
    var raw = String((beat && beat.id) || "b") + "-" + String((elem && elem.id) || "p") + (suffix ? "-" + suffix : "");
    return "hc-clip-" + raw.replace(/[^A-Za-z0-9_-]/g, "-");
  }

  function placePlot(elem, state) {
    if (state.editorial) { placeEditorialPlot(elem, state); return; }
    var pw = state.width - 16;
    var ph = 170;
    var x0 = 14, y0 = state.y + 6;
    var xAxis = elem.x || { min: 0, max: 100 };
    var yAxis = elem.y;
    var params = state.view.params;
    var compiled = elem.__compiled || {};
    function sx(v) { return x0 + ((v - xAxis.min) / (xAxis.max - xAxis.min)) * (pw - 26); }
    function sy(v) { return y0 + ph - 18 - ((v - yAxis.min) / (yAxis.max - yAxis.min)) * (ph - 30); }
    var frag = '<g class="' + highlightClass(state, elem) + '">';
    // Frame + axes
    frag += '<rect x="' + x0 + '" y="' + y0 + '" width="' + (pw - 20) + '" height="' + (ph - 16) + '" rx="8" fill="none" stroke="' + state.inkSoft + '" stroke-opacity="0.35" stroke-width="1"/>';
    frag += '<path d="M ' + (x0 + 2) + " " + (y0 + ph - 18) + " L " + (x0 + pw - 22) + " " + (y0 + ph - 18) + '" stroke="' + state.inkSoft + '" stroke-width="1.2"/>';
    frag += '<path d="M ' + (x0 + 2) + " " + (y0 + 2) + " L " + (x0 + 2) + " " + (y0 + ph - 18) + '" stroke="' + state.inkSoft + '" stroke-width="1.2"/>';
    if (yAxis.label) {
      frag += '<text x="' + (x0 + 6) + '" y="' + (y0 + 12) + '" font-family="' + FONT + '" font-size="10.5" fill="' + state.inkSoft + '">' + esc(yAxis.label) + "</text>";
    }
    // Curves: sample y = f(x) with the bound identifier "x". Their names go
    // in a legend under the frame, where guide labels cannot collide.
    var legend = [];
    (elem.curves || []).forEach(function (curve, ci) {
      var ast = curve.__ast;
      if (!ast) {
        var params2 = declaredParamsFromState(state);
        ast = contract.compileExpr(curve.expr, params2).ast;
      }
      if (!ast) return;
      // Legacy renderer (Editorial off): baseline sampling, unchanged.
      var pts = [];
      for (var s = 0; s <= 40; s++) {
        var xv0 = xAxis.min + ((xAxis.max - xAxis.min) * s) / 40;
        var yv0 = contract.evalExprSafe(ast, Object.assign({ x: xv0 }, params));
        if (yv0 === null) continue;
        var px0 = sx(xv0), py0 = sy(clamp(yv0, yAxis.min, yAxis.max));
        pts.push((pts.length ? " L " : "M ") + px0.toFixed(1) + " " + py0.toFixed(1));
      }
      if (pts.length > 1) {
        var color = state.tones[ci % 4];
        frag += '<path d="' + pts.join("") + '" stroke="' + color + '" stroke-width="2" fill="none"' +
          (curve.style === "dashed" ? ' stroke-dasharray="6 4"' : "") + "/>";
        if (curve.label) legend.push({ text: curve.label, color: color });
      }
    });
    // Vertical / horizontal guide lines at expression values.
    function guide(listName, axisOf, lineOf) {
      (elem[listName] || []).forEach(function (item, idx) {
        var ast = item.__ast || contract.compileExpr(item.at, declaredParamsFromState(state)).ast;
        if (!ast) return;
        var v = contract.evalExprSafe(ast, params);
        if (v === null) return;
        frag += lineOf(v, item);
      });
    }
    var vlineLabels = 0;
    guide("vlines", xAxis, function (v, item) {
      if (v < xAxis.min || v > xAxis.max) return "";
      var px = sx(v);
      var label = "";
      if (item.label) {
        // Stagger so neighbouring guides keep separate rows; near the right
        // edge the label reads leftward instead of running off the frame.
        var ly = y0 + 12 + (vlineLabels++ % 3) * 12;
        var flip = px + 4 + state.measure(item.label, 10, false) > x0 + pw - 22;
        label = '<text x="' + (flip ? px - 4 : px + 4) + '" y="' + ly + '"' + (flip ? ' text-anchor="end"' : "") +
          ' font-family="' + FONT + '" font-size="10" fill="' + state.tones[3] + '">' + esc(item.label) + "</text>";
      }
      return '<path d="M ' + px + " " + (y0 + 2) + " L " + px + " " + (y0 + ph - 18) + '" stroke="' + state.tones[3] + '" stroke-width="1.6" stroke-dasharray="4 3"/>' + label;
    });
    guide("hlines", yAxis, function (v, item) {
      if (v < yAxis.min || v > yAxis.max) return "";
      var py = sy(v);
      return '<path d="M ' + (x0 + 2) + " " + py + " L " + (x0 + pw - 22) + " " + py + '" stroke="' + state.tones[3] + '" stroke-width="1.6" stroke-dasharray="4 3"/>' +
        (item.label ? '<text x="' + (x0 + 6) + '" y="' + (py - 4) + '" font-family="' + FONT + '" font-size="10" fill="' + state.tones[3] + '">' + esc(item.label) + "</text>" : "");
    });
    (elem.points || []).forEach(function (pt) {
      var ax = contract.compileExpr(pt.x, declaredParamsFromState(state)).ast;
      var ay = contract.compileExpr(pt.y, declaredParamsFromState(state)).ast;
      if (!ax || !ay) return;
      var xv = contract.evalExprSafe(ax, params);
      var yv = contract.evalExprSafe(ay, params);
      if (xv === null || yv === null) return;
      frag += '<circle cx="' + sx(clamp(xv, xAxis.min, xAxis.max)).toFixed(1) + '" cy="' + sy(clamp(yv, yAxis.min, yAxis.max)).toFixed(1) + '" r="4" fill="' + state.tones[2] + '"/>';
      if (pt.label) {
        frag += '<text x="' + (sx(clamp(xv, xAxis.min, xAxis.max)) + 7).toFixed(1) + '" y="' + (sy(clamp(yv, yAxis.min, yAxis.max)) + 3).toFixed(1) + '" font-family="' + FONT + '" font-size="10" fill="' + state.ink + '">' + esc(pt.label) + "</text>";
      }
    });
    var lx = x0 + 2, ly = y0 + ph + 2;
    legend.forEach(function (item) {
      var w = 16 + state.measure(item.text, 10.5, false);
      if (lx + w > x0 + pw - 20 && lx > x0 + 2) { lx = x0 + 2; ly += 14; }
      frag += '<rect x="' + lx + '" y="' + (ly - 4) + '" width="10" height="2" rx="1" fill="' + item.color + '"/>' +
        '<text x="' + (lx + 14) + '" y="' + ly + '" font-family="' + FONT + '" font-size="10.5" fill="' + item.color + '">' + esc(item.text) + "</text>";
      lx += w + 12;
    });
    frag += "</g>";
    state.fragments.push(frag);
    state.y += ph + (legend.length ? ly - (y0 + ph) + 8 : 0) + LINE_GAP;
  }

  function placeEditorialPlot(elem, state) {
    var pw = state.width - 16;
    var x0 = 14, y0 = state.y + 4;
    var xAxis = elem.x || { min: 0, max: 100 };
    var yAxis = elem.y;
    var params = state.view.params;
    var plotL = x0 + 32, plotR = x0 + pw - 22;
    var inter = state.interaction && state.interaction.kind === "drag" ? state.interaction : null;
    var binding = boundDragPoint(elem, inter);
    var axisParams = declaredParamsFromState(state);
    var axisSize = roleSize(state.measure, "axis", 15);
    var readingSize = roleSize(state.measure, "reading", 17);
    var rows = state.readouts || [];
    var readingText = inter && rows.length ? rows[0].label + "  " + rows[0].value : "";
    var readingW = readingText ? state.measure(readingText, readingSize, false, "reading") : 0;
    // Axis labels are measured and kept inside the verified board: a y label
    // too long for the left gutter moves above the plot (taking its own row
    // when the reading would collide) instead of escaping the drawing area.
    var yLabel = yAxis && yAxis.label ? String(yAxis.label) : "";
    var yLabelW = yLabel ? state.measure(yLabel, axisSize, false, "axis") : 0;
    var yLabelAbove = !!yLabel && yLabelW > plotL - 10;
    var topExtra = 0;
    if (yLabelAbove && readingText) {
      var halfPlot = (plotR - plotL) / 2;
      if (yLabelW + 8 > halfPlot - readingW / 2) topExtra = 20;
    }
    var ph = 190 + topExtra;
    var plotT = y0 + 30 + topExtra, plotB = y0 + ph - 30;
    function sx(v) { return plotL + ((v - xAxis.min) / (xAxis.max - xAxis.min)) * (plotR - plotL); }
    function sy(v) { return plotB - ((v - yAxis.min) / (yAxis.max - yAxis.min)) * (plotB - plotT); }
    var frag = '<g class="' + highlightClass(state, elem) + '">';
    var cid = clipId(state.beat, elem);
    // Changing value: the interaction's first checked readout in a steady place.
    if (readingText) {
      frag += '<text data-role="reading" x="' + ((plotL + plotR) / 2).toFixed(1) + '" y="' + (y0 + 16) +
        '" text-anchor="middle">' + esc(readingText) + "</text>";
    }
    // Subtle grid, then axes through zero when zero is in range (else frame edge).
    var grid = "";
    for (var g = 1; g <= 3; g++) {
      var gx = plotL + ((plotR - plotL) * g) / 4;
      var gy = plotT + ((plotB - plotT) * g) / 4;
      grid += "M" + gx.toFixed(1) + " " + plotT + "V" + plotB + "M" + plotL + " " + gy.toFixed(1) + "H" + plotR;
    }
    frag += '<path d="' + grid + '" stroke="var(--ed-ink, currentColor)" opacity=".09" stroke-dasharray="2 4" fill="none"/>';
    var zeroX = (xAxis.min <= 0 && 0 <= xAxis.max) ? sx(0) : plotL;
    var zeroY = (yAxis.min <= 0 && 0 <= yAxis.max) ? sy(0) : plotB;
    frag += '<path d="M' + plotL + " " + zeroY.toFixed(1) + "H" + plotR + "M" + zeroX.toFixed(1) + " " + plotT + "V" + plotB +
      '" stroke="var(--ed-ink, currentColor)" opacity=".27" stroke-width="1" fill="none"/>';
    if (xAxis.label) {
      var xLabel = String(xAxis.label);
      var xFits = state.measure(xLabel, axisSize, false, "axis") <= plotR - plotL - 4;
      frag += '<text data-role="axis" x="' + (xFits ? plotR : plotL).toFixed(1) + '" y="' + (plotB + 19) +
        '" text-anchor="' + (xFits ? "end" : "start") + '">' + esc(xLabel) + "</text>";
    }
    if (yLabel) {
      if (yLabelAbove) {
        frag += '<text data-role="axis" x="' + plotL.toFixed(1) + '" y="' + (plotT - 10) + '" text-anchor="start">' + esc(yLabel) + "</text>";
      } else {
        frag += '<text data-role="axis" x="' + (plotL - 8) + '" y="' + (plotT + 4) + '" text-anchor="end">' + esc(yLabel) + "</text>";
      }
    }
    // Measured label registry: guide and point labels are placed against each
    // other (and the reading) so they never sit on top of one another — e.g.
    // the price-ceiling label and the "equilibrium $80" point label.
    var labelBoxes = [];
    if (readingText) {
      labelBoxes.push({ x: (plotL + plotR) / 2 - readingW / 2, y: y0 + 16 - readingSize + 2, w: readingW, h: readingSize });
    }
    function placeAxisLabel(text, candidates) {
      var w = state.measure(text, axisSize, false, "axis");
      function boxOf(c) { return { x: c.anchor === "end" ? c.x - w : c.x, y: c.y - axisSize + 2, w: w, h: axisSize }; }
      function collides(box, labelsOnly) {
        return labelBoxes.some(function (b) {
          if (labelsOnly && b.line) return false;
          return box.x < b.x + b.w + 2 && box.x + box.w + 2 > b.x && box.y < b.y + b.h + 2 && box.y + box.h + 2 > b.y;
        });
      }
      function inside(box) { return box.x >= plotL - 1 && box.x + box.w <= plotR + 1; }
      var pick = null, pickBox = null;
      // Passes: 0 = inside the plot and clear of everything; 1 = clear of
      // everything (may leave the plot edge); 2 = may cross a guide LINE but
      // never another LABEL; 3 = last resort. A line is tolerable under a
      // paper backing; two labels on top of each other is not.
      for (var pass = 0; pass < 4 && !pick; pass++) {
        for (var i = 0; i < candidates.length; i++) {
          var c = candidates[i], b = boxOf(c);
          if (pass === 0 && !inside(b)) continue;
          if (pass < 2 && collides(b)) continue;
          if (pass === 2 && collides(b, true)) continue;
          pick = c; pickBox = b; break;
        }
      }
      if (!pick) { pick = candidates[0]; pickBox = boxOf(pick); }
      labelBoxes.push(pickBox);
      return { x: pick.x, y: pick.y, anchor: pick.anchor, box: pickBox };
    }
    // A paper backing behind a measured label so a dashed guide (or a curve)
    // never strikes through the words — e.g. the equilibrium label.
    function labelBacking(pick) {
      var b = pick.box;
      return '<rect x="' + (b.x - 3).toFixed(1) + '" y="' + (b.y - 1).toFixed(1) + '" width="' + (b.w + 6).toFixed(1) +
        '" height="' + (b.h + 2).toFixed(1) + '" rx="3" fill="var(--ed-paper, #fffefa)"/>';
    }
    // Curves: the curve that depends on the drag parameter is the changeable
    // one (blue); invariant curves cycle primary ink -> amber -> soft so two
    // static curves (demand and supply) stay distinguishable. Structural only.
    var curveFrags = [];
    var legend = [];
    var invariantIdx = 0;
    var invariantPalette = ["var(--ed-ink, #232321)", "var(--ed-amber, #995405)", "var(--ed-soft, #696967)"];
    (elem.curves || []).forEach(function (curve) {
      var ast = curve.__ast || contract.compileExpr(curve.expr, axisParams).ast;
      if (!ast) return;
      var segments = clippedCurveSegments(ast, params, xAxis, yAxis, 48);
      var pts = [];
      segments.forEach(function (seg) {
        seg.forEach(function (point, idx) {
          pts.push((idx === 0 ? "M " : " L ") + sx(point.x).toFixed(1) + " " + sy(point.y).toFixed(1));
        });
      });
      if (pts.length < 2) return;
      var changeable = !!(inter && astUsesVar(ast, inter.param));
      var color = changeable ? "var(--ed-blue, #1267db)" : invariantPalette[invariantIdx++ % invariantPalette.length];
      curveFrags.push('<path d="' + pts.join("") + '" stroke="' + color + '" stroke-width="' + (changeable ? 3 : 2.4) +
        '" fill="none" stroke-linecap="round"' + (curve.style === "dashed" ? ' stroke-dasharray="6 4"' : "") + "/>");
      if (curve.label) legend.push({ text: curve.label, color: color });
    });
    // Guides: dashed amber reference lines at expression values (a price
    // ceiling, a break-even quantity) — the second, consequential mark.
    // Lines paint here (under the curves); their labels + paper backings are
    // collected and emitted AFTER the curves so a curve never cuts through
    // a guide label.
    var guideColor = "var(--ed-amber, #995405)";
    var guideLabelFrags = [];
    var vlineRow = 0;
    (elem.vlines || []).forEach(function (item) {
      var ast = item.__ast || contract.compileExpr(item.at, axisParams).ast;
      if (!ast) return;
      var v = contract.evalExprSafe(ast, params);
      if (typeof v !== "number" || !isFinite(v) || v < xAxis.min || v > xAxis.max) return;
      var px = sx(v);
      frag += '<path data-guide="v" d="M' + px.toFixed(1) + " " + plotT + "V" + plotB +
        '" stroke="' + guideColor + '" stroke-width="1.6" stroke-dasharray="4 3" fill="none"/>';
      if (item.label) {
        var vLabel = String(item.label);
        var vCands = [];
        for (var vr = 0; vr < 3; vr++) {
          var ly = plotT + 16 + ((vlineRow + vr) % 3) * 17;
          vCands.push({ x: px + 4, y: ly, anchor: "start" });
          vCands.push({ x: px - 4, y: ly, anchor: "end" });
        }
        vlineRow++;
        var vPick = placeAxisLabel(vLabel, vCands);
        guideLabelFrags.push(labelBacking(vPick) + '<text data-role="axis" data-guide-label="v" style="fill:' + guideColor + '" x="' + vPick.x.toFixed(1) +
          '" y="' + vPick.y.toFixed(1) + '"' + (vPick.anchor === "end" ? ' text-anchor="end"' : "") + ">" + esc(vLabel) + "</text>");
      }
      // Later labels (other guides, point labels) avoid this guide's line.
      labelBoxes.push({ x: px - 0.5, y: plotT, w: 1, h: plotB - plotT, line: true });
    });
    (elem.hlines || []).forEach(function (item) {
      var ast = item.__ast || contract.compileExpr(item.at, axisParams).ast;
      if (!ast) return;
      var v = contract.evalExprSafe(ast, params);
      if (typeof v !== "number" || !isFinite(v) || v < yAxis.min || v > yAxis.max) return;
      var py = sy(v);
      frag += '<path data-guide="h" d="M' + plotL + " " + py.toFixed(1) + "H" + plotR +
        '" stroke="' + guideColor + '" stroke-width="1.6" stroke-dasharray="4 3" fill="none"/>';
      if (item.label) {
        // Prefer reading right-to-left against the right edge; move to the
        // left or below the line when a point label already occupies that spot.
        var hLabel = String(item.label);
        var hPick = placeAxisLabel(hLabel, [
          { x: plotR - 4, y: py - 5, anchor: "end" },
          { x: plotL + 4, y: py - 5, anchor: "start" },
          { x: plotR - 4, y: py + 16, anchor: "end" },
          { x: plotL + 4, y: py + 16, anchor: "start" }
        ]);
        guideLabelFrags.push(labelBacking(hPick) + '<text data-role="axis" data-guide-label="h" style="fill:' + guideColor + '" x="' + hPick.x.toFixed(1) +
          '" y="' + hPick.y.toFixed(1) + '"' + (hPick.anchor === "end" ? ' text-anchor="end"' : "") + ">" + esc(hLabel) + "</text>");
      }
      // Point labels placed after the guides avoid this line (above/below it).
      labelBoxes.push({ x: plotL, y: py - 0.5, w: plotR - plotL, h: 1, line: true });
    });
    if (curveFrags.length) {
      frag += '<defs><clipPath id="' + cid + '"><rect x="' + (plotL - 1) + '" y="' + (plotT - 1) + '" width="' + (plotR - plotL + 2) +
        '" height="' + (plotB - plotT + 2) + '" rx="4"/></clipPath></defs>' +
        '<g clip-path="url(#' + cid + ')" fill="none" stroke-linecap="round">' + curveFrags.join("") + "</g>";
    }
    // Guide labels sit above the curves on their paper backings.
    if (guideLabelFrags.length) frag += guideLabelFrags.join("");
    // Points: a point whose x expression is exactly the drag parameter becomes
    // the draggable handle; every other point renders as a quiet dot. A point
    // outside the axis ranges has no honest position on the plot — suppress it
    // rather than pinning it to the frame edge, detached from its curve.
    var boundIdx = binding ? binding.index : -1;
    var handlePoint = null;
    (elem.points || []).forEach(function (pt, idx) {
      var ax = contract.compileExpr(pt.x, axisParams).ast;
      var ay = contract.compileExpr(pt.y, axisParams).ast;
      var xv = evalPlotPoint(ax, params);
      var yv = evalPlotPoint(ay, params);
      if (xv === null || yv === null) return;
      var inFrame = xv >= xAxis.min && xv <= xAxis.max && yv >= yAxis.min && yv <= yAxis.max;
      if (idx === boundIdx && inter) {
        handlePoint = { pt: pt, px: sx(xv), py: sy(yv), xv: xv, yv: yv, inFrame: inFrame };
        return;
      }
      if (!inFrame) return;
      frag += '<circle cx="' + sx(xv).toFixed(1) + '" cy="' + sy(yv).toFixed(1) + '" r="4" fill="var(--ed-blue, #1267db)"/>';
      if (pt.label) {
        var pLabel = String(pt.label);
        var pX = sx(xv), pY = sy(yv);
        var pPick = placeAxisLabel(pLabel, [
          { x: pX + 8, y: pY + 3, anchor: "start" },
          { x: pX - 8, y: pY + 3, anchor: "end" },
          { x: pX + 8, y: pY - 11, anchor: "start" },
          { x: pX - 8, y: pY - 11, anchor: "end" },
          { x: pX + 8, y: pY + 17, anchor: "start" },
          { x: pX - 8, y: pY + 17, anchor: "end" }
        ]);
        frag += labelBacking(pPick) + '<text data-role="axis" x="' + pPick.x.toFixed(1) + '" y="' + pPick.y.toFixed(1) + '"' +
          (pPick.anchor === "end" ? ' text-anchor="end"' : "") + ">" + esc(pLabel) + "</text>";
      }
    });
    if (handlePoint) {
      var hp = handlePoint;
      var curVal = params[inter.param];
      if (typeof curVal !== "number" || !isFinite(curVal)) curVal = hp.xv;
      var valueText = rows.map(function (r) { return r.label + " " + r.value; }).join(", ") ||
        (inter.param + " = " + fmtNum(curVal));
      // The legal endpoint is the last grid step, not a max that may fall
      // between steps: range, keys, pointer and ARIA all share it.
      var gridMax = stepGridMax(inter.min, inter.max, inter.step);
      var handleData = 'data-hc-handle="true" data-hc-interaction="' + esc(inter.id) +
        '" data-hc-param="' + esc(inter.param) +
        '" data-hc-plot-x0="' + sx(inter.min).toFixed(3) + '" data-hc-plot-x1="' + sx(gridMax).toFixed(3) +
        '" data-hc-plot-min="' + inter.min + '" data-hc-plot-max="' + gridMax + '" data-hc-plot-step="' + inter.step + '"';
      // The SVG root carries the slider role/tabindex/aria so keyboard focus
      // is reliable in WebKit; the handle group keeps the hit target + data.
      // It stays a slider even when the point is off-frame: arrow keys and
      // the range fallback keep working, and nothing is drawn at a false
      // coordinate.
      state.handleAttrs = handleData + ' role="slider" tabindex="0" aria-label="' + esc(inter.prompt) +
        '" aria-valuemin="' + inter.min + '" aria-valuemax="' + gridMax +
        '" aria-valuenow="' + fmtNum(curVal) + '" aria-valuetext="' + esc(valueText) + '"';
      if (hp.inFrame) {
        frag += '<path d="M' + hp.px.toFixed(1) + " " + hp.py.toFixed(1) + "V" + zeroY.toFixed(1) +
          '" stroke="var(--ed-blue, #1267db)" stroke-width="1.4" stroke-dasharray="3 4" opacity=".55" fill="none"/>';
        frag += '<g class="hc-handle" ' + handleData + ">" +
          '<circle class="hc-handle-hit" cx="' + hp.px.toFixed(1) + '" cy="' + hp.py.toFixed(1) + '" r="18" fill="transparent" pointer-events="all"/>' +
          '<circle cx="' + hp.px.toFixed(1) + '" cy="' + hp.py.toFixed(1) + '" r="10" fill="var(--ed-blue, #1267db)" opacity=".13"/>' +
          '<circle class="hc-knob" cx="' + hp.px.toFixed(1) + '" cy="' + hp.py.toFixed(1) + '" r="6.6" fill="var(--ed-blue, #1267db)" stroke="var(--ed-paper, #fffefa)" stroke-width="2.4"/>' +
          "</g>";
      }
    }
    // Legend under the plot, only when the model supplied curve labels.
    var lx = x0 + 2, ly = y0 + ph + 2;
    legend.forEach(function (item) {
      var w = 16 + state.measure(item.text, 12, false, "legend");
      if (lx + w > x0 + pw - 20 && lx > x0 + 2) { lx = x0 + 2; ly += 16; }
      frag += '<rect x="' + lx + '" y="' + (ly - 5) + '" width="10" height="2" rx="1" fill="' + item.color + '"/>' +
        '<text data-role="legend" x="' + (lx + 14) + '" y="' + ly + '">' + esc(item.text) + "</text>";
      lx += w + 12;
    });
    frag += "</g>";
    state.fragments.push(frag);
    state.y += ph + (legend.length ? ly - (y0 + ph) + 10 : 0) + LINE_GAP;
  }

  function declaredParamsFromState(state) {
    // Params for compile inside render: lesson params + bound "x" for plots.
    var params = {};
    Object.keys(state.view.params || {}).forEach(function (k) { params[k] = true; });
    params.x = true;
    return params;
  }

  function placeMatrix(elem, state) {
    var rows = elem.rows || [];
    var cols = elem.cols || [];
    if (!rows.length || !cols.length) return;
    var rowLabelW = 0;
    rows.forEach(function (r) { rowLabelW = Math.max(rowLabelW, state.measure(r, 10, false)); });
    var labelW = Math.min(Math.max(24, rowLabelW + 10), Math.floor(state.width * 0.4));
    var cell = Math.min(30, Math.floor((state.width - labelW - VISUAL_PAD * 2) / Math.max(rows.length, cols.length)));
    cell = Math.max(16, cell);
    var colLabelW = 0;
    cols.forEach(function (c) { colLabelW = Math.max(colLabelW, state.measure(c, 10, false)); });
    // Column labels wider than a cell are set on a slant instead of clipped.
    var slant = colLabelW > cell - 2;
    var header = slant ? Math.ceil(colLabelW * 0.71) + 8 : 14;
    var x0 = VISUAL_PAD + labelW;
    var y0 = state.y + header;
    var frag = '<g class="' + highlightClass(state, elem) + '">';
    cols.forEach(function (c, j) {
      var cx = x0 + j * cell + cell / 2;
      if (slant) {
        frag += '<text x="' + cx + '" y="' + (y0 - 4) + '" transform="rotate(-45 ' + cx + " " + (y0 - 4) + ')" font-family="' + FONT + '" font-size="10" fill="' + state.inkSoft + '">' + esc(c) + "</text>";
      } else {
        frag += '<text x="' + cx + '" y="' + (y0 - 3) + '" text-anchor="middle" font-family="' + FONT + '" font-size="10" fill="' + state.inkSoft + '">' + esc(c) + "</text>";
      }
    });
    rows.forEach(function (r, i) {
      frag += '<text x="' + (x0 - 6) + '" y="' + (y0 + i * cell + cell / 2 + 3) + '" text-anchor="end" font-family="' + FONT + '" font-size="10" fill="' + state.inkSoft + '">' + esc(r) + "</text>";
      cols.forEach(function (c, j) {
        frag += '<rect x="' + (x0 + j * cell) + '" y="' + (y0 + i * cell) + '" width="' + (cell - 2) + '" height="' + (cell - 2) + '" rx="3" fill="none" stroke="' + state.inkSoft + '" stroke-opacity="0.3"/>';
      });
    });
    (elem.marks || []).forEach(function (mark) {
      if (mark.r >= rows.length || mark.c >= cols.length) return;
      var mx = x0 + mark.c * cell + (cell - 2) / 2;
      var my = y0 + mark.r * cell + (cell - 2) / 2;
      if (mark.kind === "on") {
        frag += '<rect x="' + (mx - (cell - 8) / 2) + '" y="' + (my - (cell - 8) / 2) + '" width="' + (cell - 8) + '" height="' + (cell - 8) + '" rx="3" fill="' + state.tones[2] + '" fill-opacity="0.55"/>';
      } else if (mark.kind === "off") {
        var r = (cell - 10) / 2;
        frag += '<path d="M ' + (mx - r) + " " + (my - r) + " L " + (mx + r) + " " + (my + r) + ' M ' + (mx + r) + " " + (my - r) + " L " + (mx - r) + " " + (my + r) + '" stroke="' + state.tones[3] + '" stroke-width="1.6"/>';
      } else {
        frag += '<path d="M ' + (mx - r0(mark)) + " " + (my + r0(mark)) + " Q " + mx + " " + (my - r0(mark) * 1.4) + " " + (mx + r0(mark)) + " " + (my + r0(mark)) + '" stroke="' + state.tones[0] + '" stroke-width="1.6" fill="none"/>';
      }
    });
    frag += "</g>";
    state.fragments.push(frag);
    state.y += header + rows.length * cell + 8 + LINE_GAP;

    function r0(mark) {
      return (Math.min(30, cell) - 10) / 2;
    }
  }

  function placeSequence(elem, state) {
    var items = elem.items || [];
    if (!items.length) return;
    var chipH = 26;
    var size = 11.5;
    var x = VISUAL_PAD + 2;
    var y = state.y + 4;
    var frag = '<g class="' + highlightClass(state, elem) + '">';
    var emphasis = elem.emphasis || [];
    var hasSub = items.some(function (it) { return it.sub; });
    items.forEach(function (item, i) {
      var w = state.measure(item.label, size, true) + 14;
      // The chip hugs its label; a longer sub-label widens only its slot so
      // neighbouring sub-labels never collide.
      var slot = Math.min(Math.max(w, item.sub ? state.measure(item.sub, 9.5, false) + 6 : 0), state.width - 4);
      if (x + slot > state.width - 4 && x > VISUAL_PAD + 2) {
        x = VISUAL_PAD + 2;
        y += chipH + (hasSub ? 22 : 6);
      }
      var cx = x + slot / 2;
      var hot = emphasis.indexOf(i) >= 0;
      var fill = hot ? state.tones[0] : state.inkSoft;
      frag += '<g class="hc-seq-chip' + (hot ? " is-hot" : "") + '">';
      frag += '<rect x="' + (cx - w / 2) + '" y="' + y + '" width="' + w + '" height="' + chipH + '" rx="13" fill="' + fill + '" fill-opacity="' + (hot ? "0.22" : "0.1") + '" stroke="' + fill + '" stroke-width="' + (hot ? "1.6" : "1") + '"/>';
      frag += '<text x="' + cx + '" y="' + (y + chipH / 2 + 4) + '" text-anchor="middle" font-family="' + FONT + '" font-size="' + size + '" fill="' + state.ink + '">' + esc(item.label) + "</text>";
      if (item.sub) {
        frag += '<text x="' + cx + '" y="' + (y + chipH + 11) + '" text-anchor="middle" font-family="' + FONT + '" font-size="9.5" fill="' + state.inkSoft + '">' + esc(item.sub) + "</text>";
      }
      frag += "</g>";
      x += slot + 6;
    });
    frag += "</g>";
    state.fragments.push(frag);
    state.y = y + chipH + (hasSub ? 22 : 8) + LINE_GAP;
  }

  function placePath(elem, state) {
    var rotateAst = elem.__rotateAst || null;
    var rotate = 0;
    if (elem.rotate) {
      var ast = elem.__rotateAst || contract.compileExpr(elem.rotate, declaredParamsFromState(state)).ast;
      rotate = contract.evalExprSafe(ast, state.view.params) || 0;
    }
    var bbox = pathBBox(elem.d);
    var cx = bbox.x + bbox.w / 2;
    var cy = bbox.y + bbox.h / 2;
    // Model coordinates are arbitrary: move the drawing into this row and
    // shrink it to the board width so it never lands on earlier elements.
    var scale = bbox.w > state.width - 8 ? (state.width - 8) / bbox.w : 1;
    var drawnW = bbox.w * scale, drawnH = bbox.h * scale;
    var left = (state.width - drawnW) / 2;
    var place = "translate(" + (left - bbox.x * scale).toFixed(1) + " " + (state.y - bbox.y * scale).toFixed(1) + ")" +
      (scale !== 1 ? " scale(" + scale.toFixed(4) + ")" : "");
    var spin = rotate ? ' transform="rotate(' + rotate.toFixed(1) + " " + cx.toFixed(1) + " " + cy.toFixed(1) + ')"' : "";
    var stroke = state.tones[typeof elem.stroke === "number" ? clamp(elem.stroke, 0, 3) : 1];
    var width = typeof elem.width === "number" ? elem.width : 2;
    var frag = '<g class="' + highlightClass(state, elem) + '">';
    frag += '<g transform="' + place + '"><g' + spin + ">";
    frag += '<path d="' + esc(elem.d) + '" stroke="' + stroke + '" stroke-width="' + width +
      '" fill="' + (elem.fill === "solid" ? stroke : "none") + '" fill-opacity="0.14" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>';
    frag += "</g></g>";
    if (elem.label) {
      frag += '<text x="' + (state.width / 2) + '" y="' + (state.y + drawnH + 16) + '" text-anchor="middle" font-family="' + FONT + '" font-size="11" fill="' + state.inkSoft + '">' + esc(elem.label) + "</text>";
    }
    frag += "</g>";
    state.fragments.push(frag);
    state.y += Math.max(drawnH, 20) + (elem.label ? 22 : 6) + LINE_GAP;
  }

  function pathBBox(d) {
    var minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    String(d).replace(/([MLHVQCZ])\s*((?:-?\d+(?:\.\d+)?[,\s]+?)*-?\d+(?:\.\d+)?)?/g, function (m, cmd, argsRaw) {
      if (!argsRaw) return m;
      var args = argsRaw.trim().split(/[,\s]+/).map(parseFloat);
      for (var i = 0; i < args.length; i += 2) {
        var x = args[i], y = args[i + 1];
        if (y === undefined && (cmd === "H" || cmd === "V")) {
          if (cmd === "H") { minX = Math.min(minX, x); maxX = Math.max(maxX, x); }
          else { minY = Math.min(minY, x); maxY = Math.max(maxY, x); }
          continue;
        }
        if (!isFinite(x) || !isFinite(y)) continue;
        minX = Math.min(minX, x); maxX = Math.max(maxX, x);
        minY = Math.min(minY, y); maxY = Math.max(maxY, y);
      }
      return m;
    });
    if (!isFinite(minX)) return { x: 0, y: 0, w: 0, h: 0 };
    return { x: minX, y: minY, w: maxX - minX, h: maxY - minY };
  }

  function placeNote(elem, state) {
    // Notes render as margin text beside the beat (target is decorative).
    var size = 11.5;
    var lines = wrapText(elem.text, state.width - 26, size, state.measure);
    var badge = elem.style === "badge";
    var frag = '<g class="' + highlightClass(state, elem) + ' hc-note">';
    lines.forEach(function (line, i) {
      var ty = state.y + size + i * (size + 3);
      if (i === 0 && !badge) {
        frag += '<path d="M ' + VISUAL_PAD + " " + (ty - size + 3) + " L " + VISUAL_PAD + " " + (ty + 2) + '" stroke="' + state.tones[2] + '" stroke-width="2.4"/>';
      }
      frag += '<text x="' + (VISUAL_PAD + 8) + '" y="' + ty + '" font-family="' + FONT + '" font-size="' + size + '" font-style="italic" fill="' + state.inkSoft + '"' +
        (badge && i === 0 ? ' font-weight="600"' : "") + ">" + esc(line) + "</text>";
    });
    frag += "</g>";
    state.fragments.push(frag);
    state.y += lines.length * (size + 3) + 6 + LINE_GAP;
  }

  function measureLesson(lesson, view, options) {
    options = options || {};
    var cardWidth = options.cardWidth || CARD_WIDTH;
    var measure = options.measure || defaultMeasure;
    var captionSize = options.editorial ? roleSize(measure, "explanation", 17.3) : 13.5;
    var beatSizes = [];
    var controlH = 0;
    (lesson.beats || []).forEach(function (beat) {
      var rendered = renderBeatSvg(beat, view, { measure: measure, cardWidth: cardWidth, tones: options.tones, editorial: options.editorial });
      var captionLines = options.editorial
        ? wrapRoleText(beat.caption || "", cardWidth - 28, measure, "explanation").length
        : wrapText(beat.caption || "", cardWidth - 28, captionSize, measure).length;
      var inter = beat.interaction;
      var ctrl = 0;
      if (inter) ctrl = interactionHeight(inter);
      beatSizes.push({
        id: beat.id,
        width: cardWidth,
        height: 10 + captionLines * 18 + rendered.height + ctrl + 6
      });
    });
    var total = beatSizes.reduce(function (acc, b) { return acc + b.height; }, 0) + 46; // header
    var expandable = lesson.expandable || [];
    if (expandable.length) total += 30;
    return { beats: beatSizes, width: cardWidth, height: Math.max(total, 90) };
  }

  function interactionHeight(inter) {
    switch (inter.kind) {
      case "select": return 34 + Math.ceil((inter.options || []).length / 3) * 24;
      case "step": return 34;
      case "drag": return 56 + ((inter.readouts || []).length ? 22 : 0);
      case "value": return 34 + (inter.readouts || []).length ? 22 : 0;
      default: return 0;
    }
  }

  /* ------------------------------------------------------------------ */
  /* DOM layer                                                           */
  /* ------------------------------------------------------------------ */

  var RECOVERY_HINT = "That explanation didn't finish. Circle the part again or ask a question.";

  // Fit a single drawing in a locally verified margin, near the actual crop.
  // An OCR-free rectangle on its own is insufficient (photos, charts, etc.).
  // maxDist caps how far the drawing may drift from the anchor (default:
  // half the anchor's long side + 280); pass Infinity to allow any verified
  // margin — tiny selections deserve a distant clear area over no drawing.
  function inkPlacement(surface, width, height, obstacles, origin, maxDist) {
    if (!surface || !surface.anchor || !Array.isArray(surface.zones)) return null;
    var a = surface.anchor, best = null, distance = Infinity;
    var cx = a.x + a.w / 2, cy = a.y + a.h / 2;
    var gap = 22;
    var limit = maxDist === undefined ? Math.max(a.w, a.h) / 2 + 280 : maxDist;
    var blocked = [a].concat(obstacles || []);
    surface.zones.forEach(function (z) {
      if (!["dark","light"].includes(z.tone) || z.w < width + 8 || z.h < height + 8) return;
      var left = z.x + 4, right = z.x + z.w - width - 4;
      var top = z.y + 4, bottom = z.y + z.h - height - 4;
      if (left > right || top > bottom) return;
      var x = clamp(cx - width/2, left, right);
      var y = clamp(cy - height/3, top, bottom);
      var candidates = [[a.x+a.w+gap,y], [x,a.y+a.h+gap], [a.x-gap-width,y], [x,a.y-gap-height]];
      // Keep navigation under the pointer when switching to a shorter step.
      if (origin) candidates.unshift([origin.x, origin.bottom - height]);
      candidates.forEach(function (point) {
        var px = clamp(point[0],left,right), py = clamp(point[1],top,bottom);
        if (blocked.some(r => px < r.x+r.w+8 && px+width+8 > r.x &&
            py < r.y+r.h+8 && py+height+8 > r.y)) return;
        var dx = cx - clamp(cx,px,px+width), dy = cy - clamp(cy,py,py+height);
        var d = Math.hypot(dx,dy);
        if (d > limit) return;
        if (origin) d += Math.hypot(origin.x - px, origin.bottom - py - height);
        if (d >= distance) return;
        distance = d;
        best = { x: Math.round(px), y: Math.round(py), tone: z.tone };
      });
    });
    return best;
  }

  // Try candidate board sizes in preference order, near the anchor first;
  // if none fits nearby, retry every size without the distance cap before
  // giving up to the panel. sizes: [{width, height}] largest first.
  function chooseInkPlacement(surface, sizes, obstacles, origin) {
    var diag = { tried: [], chosen: null };
    for (var pass = 0; pass < 2; pass++) {
      var maxDist = pass === 0 ? undefined : Infinity;
      for (var i = 0; i < sizes.length; i++) {
        var s = sizes[i];
        var pos = inkPlacement(surface, s.width, s.height, obstacles, origin, maxDist);
        diag.tried.push({ width: s.width, height: s.height, pass: pass, ok: !!pos });
        if (pos) {
          diag.chosen = { width: s.width, height: s.height, x: pos.x, y: pos.y, tone: pos.tone, pass: pass };
          return { x: pos.x, y: pos.y, tone: pos.tone, width: s.width, height: s.height, pass: pass, diag: diag };
        }
      }
    }
    return { diag: diag };
  }

  function createLessonCanvas(host, adapters) {
    var ad = adapters || {};
    var doc = host && host.ownerDocument ? host.ownerDocument : document;
    var state = createLessonState();
    var root = doc.createElement("div");
    root.className = "hc-lesson-root";
    root.setAttribute("data-hc-lesson-root", "true");
    if (host) host.appendChild(root);
    var card = null;
    var cardBeatEls = {};
    var rafPending = false;
    var disposed = false;

    function prefersReducedMotion() {
      if (typeof ad.prefersReducedMotion === "function") {
        try { if (ad.prefersReducedMotion()) return true; } catch (_e) {}
      }
      if (root && root.getAttribute) {
        var env = root.getAttribute("data-reduced-motion");
        if (env === "true") return true;
      }
      return false;
    }

    function realMeasure() {
      // Measure real text with a 2D canvas so layout uses actual metrics.
      try {
        var canvas = doc.createElement("canvas");
        var ctx = canvas.getContext("2d");
        return function (text, size, mono) {
          ctx.font = (mono ? "500 " : "400 ") + size + "px " + (mono ? FONT_MONO : FONT);
          return Math.ceil(ctx.measureText(String(text)).width);
        };
      } catch (_e) {
        return defaultMeasure;
      }
    }

    var measure = defaultMeasure;
    var handleDrag = null;
    var fontsHooked = false;

    function isEditorial() {
      try {
        if (typeof ad.isEditorial === "function") return !!ad.isEditorial();
        return !!ad.editorial;
      } catch (_e) { return false; }
    }

    // Editorial measurement: resolve each role's real computed font once
    // (Charter / STIX Two Math or their declared fallback) and measure with
    // that same font for DOM, SVG and layout.
    function createEditorialMeasure(ownerCard) {
      try {
        var canvas = doc.createElement("canvas");
        var ctx = canvas.getContext("2d");
        var win = doc.defaultView || (typeof window !== "undefined" ? window : null);
        if (!ctx || !win) return defaultMeasure;
        var oldHosts = ownerCard.querySelectorAll(".hc-probe-host");
        for (var hi = 0; hi < oldHosts.length; hi++) oldHosts[hi].remove();
        var host = doc.createElement("span");
        host.className = "hc-probe-host";
        host.setAttribute("aria-hidden", "true");
        host.style.cssText = "position:absolute;left:0;top:0;width:0;height:0;overflow:hidden;visibility:hidden;pointer-events:none;white-space:pre;";
        var probes = {};
        ["subject", "explanation", "prompt", "formula", "axis", "reading", "control", "legend", "ink"].forEach(function (role) {
          var s = doc.createElement("span");
          s.className = "hc-probe";
          s.setAttribute("data-role", role);
          s.textContent = "Mg";
          host.appendChild(s);
          probes[role] = s;
        });
        ownerCard.appendChild(host);
        function styleOf(role) {
          var probe = probes[role] || probes.ink;
          var cs = win.getComputedStyle(probe);
          return {
            style: cs.fontStyle || "normal",
            weight: cs.fontWeight || "400",
            family: cs.fontFamily || "serif",
            size: parseFloat(cs.fontSize) || 16,
            spacing: parseFloat(cs.letterSpacing) || 0
          };
        }
        function m(text, size, mono, role) {
          var f = styleOf(role || "ink");
          var px = (typeof size === "number" && size > 0 && isFinite(size)) ? size : f.size;
          ctx.font = f.style + " " + f.weight + " " + px + "px " + f.family;
          var str = String(text);
          var w = ctx.measureText(str).width;
          if (f.spacing) w += f.spacing * str.length;
          return Math.ceil(w);
        }
        m.roleSize = function (role) { return styleOf(role).size; };
        m.__card = ownerCard;
        return m;
      } catch (_e) {
        return defaultMeasure;
      }
    }

    function cancelHandleDrag() {
      if (!handleDrag) return;
      var win = doc.defaultView || (typeof window !== "undefined" ? window : null);
      if (win) {
        win.removeEventListener("pointermove", onHandleMove, true);
        win.removeEventListener("pointerup", onHandleEnd, true);
        win.removeEventListener("pointercancel", onHandleEnd, true);
      }
      handleDrag = null;
    }

    function handleSvgPoint(ev) {
      if (!handleDrag) return null;
      var svg = handleDrag.vis ? handleDrag.vis.querySelector("svg") : null;
      if (!svg || typeof svg.getScreenCTM !== "function") return null;
      var ctm = svg.getScreenCTM();
      if (!ctm) return null;
      var inv;
      try { inv = ctm.inverse(); } catch (_e) { return null; }
      var x, y;
      if (typeof svg.createSVGPoint === "function") {
        var pt = svg.createSVGPoint();
        pt.x = ev.clientX;
        pt.y = ev.clientY;
        var mapped = pt.matrixTransform(inv);
        x = mapped.x; y = mapped.y;
      } else {
        x = inv.a * ev.clientX + inv.c * ev.clientY + inv.e;
        y = inv.b * ev.clientX + inv.d * ev.clientY + inv.f;
      }
      return { x: x, y: y };
    }

    function onHandleMove(ev) {
      if (!handleDrag) return;
      if (handleDrag.pointerId !== undefined && ev.pointerId !== undefined && ev.pointerId !== handleDrag.pointerId) return;
      var ls = activeLesson(state);
      // A gesture belongs to the lesson it started on: a new lesson arriving
      // mid-drag must never be steered by the old pointer.
      if (!ls || ls.lessonId !== handleDrag.lessonId) { cancelHandleDrag(); return; }
      // Re-read the live handle mapping: a revision or re-measure can change
      // the plot transform while the pointer is still down.
      var live = handleDrag.vis ? handleDrag.vis.querySelector("[data-hc-handle]") : null;
      if (live) {
        var lx0 = parseFloat(live.getAttribute("data-hc-plot-x0"));
        var lx1 = parseFloat(live.getAttribute("data-hc-plot-x1"));
        var lmin = parseFloat(live.getAttribute("data-hc-plot-min"));
        var lmax = parseFloat(live.getAttribute("data-hc-plot-max"));
        var lstep = parseFloat(live.getAttribute("data-hc-plot-step"));
        if (isFinite(lx0) && isFinite(lx1) && isFinite(lmin) && isFinite(lmax)) {
          handleDrag.x0 = lx0; handleDrag.x1 = lx1; handleDrag.min = lmin; handleDrag.max = lmax;
          handleDrag.step = isFinite(lstep) ? lstep : 0;
        }
      }
      var p = handleSvgPoint(ev);
      if (!p) return;
      var span = handleDrag.x1 - handleDrag.x0;
      if (!(span > 0)) return;
      var raw = handleDrag.min + ((p.x - handleDrag.x0) / span) * (handleDrag.max - handleDrag.min);
      if (!isFinite(raw)) return;
      // Same snap rule as the reducer (relative to min) so pointer drags,
      // keys and the range fallback always land on identical values.
      var step = handleDrag.step;
      if (step > 0) {
        var snapped = snapToStep(raw, handleDrag.min, handleDrag.max, step);
        if (ls.params[handleDrag.param] === snapped) return;
      }
      dispatch({ type: "param", lessonId: ls.lessonId, interactionId: handleDrag.interactionId, param: handleDrag.param, value: raw });
    }

    function onHandleEnd(ev) {
      if (!handleDrag) return;
      if (handleDrag.pointerId !== undefined && ev && ev.pointerId !== undefined && ev.pointerId !== handleDrag.pointerId) return;
      var active = doc.activeElement;
      cancelHandleDrag();
      if (active && active.closest && active.closest("[data-hc-handle]")) {
        try { active.focus({ preventScroll: true }); } catch (_e) {}
      }
    }

    // First touch settles any running reveal at its finished state: the
    // drawing must follow the pointer immediately, never mid-animation.
    function settleReveal() {
      if (!card || card.getAttribute("data-animating") !== "true") return;
      card.setAttribute("data-finish-reveal", "true");
      card.classList.add("is-settled");
      card.querySelectorAll(".hc-lesson-beat.is-new").forEach(function (b) {
        b.classList.remove("is-new");
        b.classList.add("is-settled");
      });
    }

    function handleKeydown(ev) {
      var target = ev.target;
      var h = target && target.closest ? target.closest("[data-hc-handle]") : null;
      if (!h) return;
      var keys = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"];
      if (keys.indexOf(ev.key) < 0) return;
      ev.preventDefault();
      ev.stopPropagation();
      settleReveal();
      var ls = activeLesson(state);
      if (!ls) return;
      var interId = h.getAttribute("data-hc-interaction");
      var param = h.getAttribute("data-hc-param");
      var inter = null;
      (ls.lesson.beats || []).forEach(function (beat) {
        if (beat.interaction && beat.interaction.id === interId) inter = beat.interaction;
      });
      if (!inter || inter.kind !== "drag" || inter.param !== param) return;
      var cur = ls.params[param];
      if (typeof cur !== "number" || !isFinite(cur)) cur = inter.min;
      var next;
      if (ev.key === "Home") next = inter.min;
      else if (ev.key === "End") next = inter.max;
      else if (ev.key === "ArrowLeft" || ev.key === "ArrowDown") next = cur - inter.step;
      else if (ev.key === "ArrowRight" || ev.key === "ArrowUp") next = cur + inter.step;
      else if (ev.key === "PageDown") next = cur - inter.step * 10;
      else next = cur + inter.step * 10;
      dispatch({ type: "param", lessonId: ls.lessonId, interactionId: interId, param: param, value: next });
    }

    function handlePointerDown(ev) {
      var target = ev.target;
      var h = target && target.closest ? target.closest("[data-hc-handle]") : null;
      if (!h) return;
      ev.preventDefault();
      ev.stopPropagation();
      settleReveal();
      var svgEl = h.ownerSVGElement || (h.tagName && String(h.tagName).toLowerCase() === "svg" ? h : null);
      var vis = svgEl && svgEl.parentNode ? svgEl.parentNode : null;
      var x0 = parseFloat(h.getAttribute("data-hc-plot-x0"));
      var x1 = parseFloat(h.getAttribute("data-hc-plot-x1"));
      var min = parseFloat(h.getAttribute("data-hc-plot-min"));
      var max = parseFloat(h.getAttribute("data-hc-plot-max"));
      var step = parseFloat(h.getAttribute("data-hc-plot-step"));
      if (!isFinite(x0) || !isFinite(x1) || !isFinite(min) || !isFinite(max)) return;
      cancelHandleDrag();
      handleDrag = {
        pointerId: ev.pointerId,
        lessonId: state.activeLessonId,
        interactionId: h.getAttribute("data-hc-interaction"),
        param: h.getAttribute("data-hc-param"),
        x0: x0, x1: x1, min: min, max: max, step: isFinite(step) ? step : 0,
        vis: vis
      };
      try { if (h.setPointerCapture) h.setPointerCapture(ev.pointerId); } catch (_e) {}
      var win = doc.defaultView || (typeof window !== "undefined" ? window : null);
      if (win) {
        win.addEventListener("pointermove", onHandleMove, true);
        win.addEventListener("pointerup", onHandleEnd, true);
        win.addEventListener("pointercancel", onHandleEnd, true);
      }
      onHandleMove(ev);
    }

    function bindHandleEvents(vis) {
      if (!vis || vis.__hcHandleBound) return;
      vis.__hcHandleBound = true;
      vis.addEventListener("pointerdown", handlePointerDown);
      vis.addEventListener("keydown", handleKeydown);
    }

    function dispatch(action) {
      try {
        reduceLessonEvent(state, action);
      } catch (_e) { return; }
      if (typeof ad.onLocalInteraction === "function") {
        try { ad.onLocalInteraction({ lesson_id: state.activeLessonId, action: action.type }); } catch (_e) {}
      }
      schedulePaint();
    }

    function accept(event) {
      if (disposed || !event || typeof event !== "object") return { accepted: false };
      var opts = {
        sourceIds: typeof ad.getSourceIds === "function" ? safeCall(ad.getSourceIds, event) : null,
        verifiedCrop: typeof ad.isVerifiedCrop === "function" ? !!safeCall(ad.isVerifiedCrop, event) : false,
        onRejected: function (info) {
          if (typeof ad.onRejected === "function") {
            try { ad.onRejected(info); } catch (_e) {}
          }
        }
      };
      var res = applyLessonUpdate(state, event, opts);
      if (res.accepted) {
        measure = isEditorial() ? defaultMeasure : realMeasure();
        if (isEditorial() && !fontsHooked && doc.fonts && doc.fonts.ready && typeof doc.fonts.ready.then === "function") {
          // Re-measure once local fonts are ready so layout uses final metrics.
          fontsHooked = true;
          doc.fonts.ready.then(function () {
            if (disposed) return;
            var ls = activeLesson(state);
            if (!ls) return;
            ls.measureDirty = true;
            schedulePaint();
          }).catch(function () {});
        }
        if (typeof ad.onLessonOwned === "function") {
          try { ad.onLessonOwned({ request_id: event.request_id, lesson_id: event.lesson_id }); } catch (_e) {}
        }
        if (res.final && typeof ad.onStatusChange === "function") {
          try { ad.onStatusChange({ lesson_id: event.lesson_id, phase: event.phase, final: true }); } catch (_e) {}
        }
        schedulePaint(true);
      }
      return res;
    }

    function safeCall(fn, ...args) {
      try { return fn(...args); } catch (_e) { return null; }
    }

    function schedulePaint(newBeat) {
      if (rafPending || disposed) return;
      rafPending = true;
      var run = function () {
        rafPending = false;
        if (!disposed) paint(newBeat);
      };
      if (typeof requestAnimationFrame === "function") requestAnimationFrame(run);
      else setTimeout(run, 16);
    }

    function paint() {
      var ls = activeLesson(state);
      if (!ls) { clearCard(); return; }
      var view = computeView(ls);
      var lesson = ls.lesson;
      if (!card) {
        card = doc.createElement("div");
        card.className = "hc-lesson-card";
        card.setAttribute("role", "region");
        card.addEventListener("click", function (ev) {
          // A click finishes the reveal instantly (skip-in animations).
          if (card.getAttribute("data-animating") === "true") {
            card.setAttribute("data-finish-reveal", "true");
            card.classList.add("is-settled");
          }
          if (ev.target && ev.target.closest && ev.target.closest("button,input")) return;
        }, true);
        function traceNode(event) {
          var node = event.target.closest("[data-node]");
          if (!node || (event.type === "keydown" && !["Enter", " "].includes(event.key))) return;
          event.preventDefault();
          var svg = node.ownerSVGElement;
          var active = node.getAttribute("aria-pressed") !== "true";
          var id = node.getAttribute("data-node");
          var connected = new Set([id]);
          svg.querySelectorAll("[data-from]").forEach(function (wire) {
            var from = wire.getAttribute("data-from"), to = wire.getAttribute("data-to");
            var hit = from === id || to === id;
            if (hit) { connected.add(from); connected.add(to); }
            wire.classList.toggle("hc-dim", active && !hit);
          });
          svg.querySelectorAll("[data-node]").forEach(function (item) {
            item.setAttribute("aria-pressed", String(active && item === node));
            item.classList.toggle("hc-dim", active && !connected.has(item.getAttribute("data-node")));
          });
        }
        card.addEventListener("click", traceNode);
        card.addEventListener("keydown", traceNode);
        root.appendChild(card);
      }
      var editorial = isEditorial();
      if (editorial) {
        card.setAttribute("data-editorial", "true");
        if (!card.getAttribute("data-tone")) card.setAttribute("data-tone", "dark");
        if (!measure || measure.__card !== card || ls.measureDirty) {
          measure = createEditorialMeasure(card);
          ls.measureDirty = false;
          if (ls.inkStable) ls.inkWidth = 0; // re-measure the chosen width with final metrics
        }
      } else if (card.hasAttribute("data-editorial")) {
        card.removeAttribute("data-editorial");
        card.removeAttribute("data-tone");
      }
      var reduced = prefersReducedMotion();
      card.setAttribute("data-reduced-motion", reduced ? "true" : "false");
      card.classList.toggle("hc-reduced-motion", reduced);

      delete card.dataset.ink;
      card.querySelectorAll(".hc-lesson-beat[hidden]").forEach(step => { step.hidden = false; });
      // Header
      var header = ensureChild(card, "header", "hc-lesson-header");
      header.setAttribute("data-hc-drag", "lesson-card");
      var oldMode = card.querySelector(".hc-lesson-mode");
      if (oldMode) oldMode.remove();
      var oldClose = card.querySelector(".hc-lesson-close");
      if (oldClose) oldClose.remove();
      header.innerHTML = "";
      var h1 = doc.createElement("div");
      h1.className = "hc-lesson-subject";
      h1.textContent = lesson.subject || "Explanation";
      if (editorial) h1.setAttribute("data-role", "subject");
      header.appendChild(h1);
      if (lesson.depth) {
        var meta = doc.createElement("div");
        meta.className = "hc-lesson-meta";
        meta.textContent = ls.final ? (ls.phase === "partial" ? "Partial" : "") : "Drawing…";
        header.appendChild(meta);
      }

      if (ad.onDismiss) {
        var close = doc.createElement("button");
        close.className = "hc-lesson-close";
        close.type = "button";
        close.textContent = "\u00d7";
        close.setAttribute("aria-label", "Close lesson");
        close.addEventListener("click", ad.onDismiss);
        header.appendChild(close);
      }

      // Beats (progressive: keyed by id, new beats animate in)
      var seen = {};
      (lesson.beats || []).forEach(function (beat) {
        seen[beat.id] = true;
        paintBeat(beat, ls, view, reduced);
      });
      Object.keys(cardBeatEls).forEach(function (id) {
        if (!seen[id] && cardBeatEls[id] && cardBeatEls[id].parentNode) {
          cardBeatEls[id].parentNode.removeChild(cardBeatEls[id]);
          delete cardBeatEls[id];
        }
      });

      // Expandable chips
      var footer = ensureChild(card, "footer", "hc-lesson-footer");
      card.appendChild(footer);
      footer.innerHTML = "";
      (lesson.expandable || []).forEach(function (topic) {
        var chip = doc.createElement("button");
        chip.type = "button";
        chip.className = "hc-chip";
        chip.textContent = topic;
        chip.setAttribute("data-hc-focus-key", "chip-" + topic);
        chip.addEventListener("click", function () {
          if (typeof ad.onExpand === "function") {
            try { ad.onExpand({ topic: topic, lesson_id: ls.lessonId }); } catch (_e) {}
          }
        });
        footer.appendChild(chip);
      });

      var nav = ensureChild(card, "nav", "hc-lesson-nav");
      card.appendChild(nav);
      var steps = lesson.beats.map(b => cardBeatEls[b.id]);

      function currentIndex() {
        if (card.dataset.ink) {
          var inkIdx = lesson.beats.findIndex(b => b.id === ls.inkBeat);
          return inkIdx < 0 ? 0 : inkIdx;
        }
        var current = 0;
        steps.forEach(function (step,i) {
          if (step.offsetTop <= card.scrollTop + header.offsetHeight + 8) current = i;
        });
        if (card.scrollTop > 0 && card.scrollHeight - card.clientHeight - card.scrollTop < 2) current = steps.length-1;
        return current;
      }

      function jumpTo(i, event) {
        i = clamp(i, 0, lesson.beats.length - 1);
        ls.inkBeat = lesson.beats[i].id;
        if (card.dataset.ink) {
          ls.focusPending = true;
          ls.pointerJump = !!(event && event.detail) && !reduced;
          schedulePaint();
          return;
        }
        card.scrollTo({top: steps[i].offsetTop - header.offsetHeight, behavior: reduced || !(event && event.detail) ? "instant" : "smooth"});
      }

      function updatePrevNext(current) {
        var prevBtn = nav.querySelector(".hc-lesson-prev"), nextBtn = nav.querySelector(".hc-lesson-next");
        if (prevBtn) prevBtn.disabled = current <= 0;
        if (nextBtn) nextBtn.disabled = current >= lesson.beats.length - 1;
      }

      var navKey = ls.lessonId + JSON.stringify(lesson.beats.map(b => [b.id,b.caption,!!b.interaction]));
      if (nav.dataset.steps !== navKey) {
        nav.dataset.steps = navKey;
        nav.replaceChildren();
        lesson.beats.forEach(function (beat, i) {
          var jump = doc.createElement("button");
          jump.type = "button";
          jump.textContent = beat.interaction ? "Try it" : String(i+1).padStart(2,"0");
          jump.title = beat.caption;
          jump.setAttribute("aria-label", "Step " + (i+1) + ". " + beat.caption);
          jump.addEventListener("click", function (event) { jumpTo(i, event); });
          nav.appendChild(jump);
        });
        // Quiet back/next (the design's "back, next, All steps, close"): they
        // mirror the numbered jumps and keep keyboard order stable.
        [["hc-lesson-prev", "‹", "Previous step", -1], ["hc-lesson-next", "›", "Next step", 1]].forEach(function (spec) {
          var btn = doc.createElement("button");
          btn.type = "button";
          btn.className = spec[0];
          btn.textContent = spec[1];
          btn.setAttribute("aria-label", spec[2]);
          btn.addEventListener("click", function (event) { jumpTo(currentIndex() + spec[3], event); });
          nav.appendChild(btn);
        });
      }
      function markCurrent() {
        if (!card) return;
        var current = currentIndex();
        Array.from(nav.children).slice(0, steps.length).forEach((btn,i) => btn.setAttribute("aria-current", i === current ? "step" : "false"));
        updatePrevNext(current);
      }
      // Never measure for ink while a previous paint left the card compact:
      // compact CSS hides the beats/nav, so the probe would see a header-only
      // height and place a title-only "ink" card. layoutCard re-applies
      // compact only if the full lesson still fails to fit.
      card.removeAttribute("data-compact");
      if (placeInk(ls, steps, header, nav)) {
        var selected = cardBeatEls[ls.inkBeat];
        if (ls.pointerJump && selected && selected.animate) {
          selected.animate([{opacity:0,transform:"translateY(4px)"},{opacity:1,transform:"translateY(0)"}],
            { duration:180, easing:"cubic-bezier(.23,1,.32,1)" });
        }
      } else {
        card.onscroll = markCurrent;
        layoutCard(ls, view);
        if (ls.focusPending && cardBeatEls[ls.inkBeat]) {
          card.scrollTop = cardBeatEls[ls.inkBeat].offsetTop - header.offsetHeight;
        }
        markCurrent();
      }
      ls.pointerJump = false;
      ls.focusPending = false;
      if (typeof ad.onGeometryChanged === "function") {
        try { ad.onGeometryChanged({ lesson_id: ls.lessonId }); } catch (_e) {}
      }
      var revealedIds = Object.keys(view.visible);
      if (ls.final && typeof ad.onOutcomeChange === "function") {
        try { ad.onOutcomeChange({ lesson_id: ls.lessonId, visible: revealedIds.length, params: ls.params }); } catch (_e) {}
      }
    }

    function paintBeat(beat, ls, view, reduced) {
      var el = cardBeatEls[beat.id];
      var isNew = false;
      if (!el) {
        el = doc.createElement("section");
        el.className = "hc-lesson-beat";
        el.setAttribute("data-beat-id", beat.id);
        el.setAttribute("tabindex", "-1");
        cardBeatEls[beat.id] = el;
        card.appendChild(el);
        isNew = !reduced && !ls.final;
      }
      el.setAttribute("data-basis", beat.basis || "background");
      var editorial = isEditorial();
      if (el.getAttribute("data-caption") !== (beat.caption || "")) {
        el.setAttribute("data-caption", beat.caption || "");
        var cap = ensureChild(el, "caption", "hc-lesson-caption");
        cap.textContent = beat.caption || "";
      }
      var capEl = el.querySelector(".hc-lesson-caption");
      if (capEl) {
        if (editorial) capEl.setAttribute("data-role", "explanation");
        else capEl.removeAttribute("data-role");
      }
      // Visual area (reflows to the ink board width when placement narrowed
      // it, or to the panel's real width in Editorial panel mode)
      var boardWidth = ls.inkWidth ? ls.inkWidth - 48 : (ls.panelWidth ? ls.panelWidth - 28 : CARD_WIDTH);
      var rendered = renderBeatSvg(beat, view, { measure: measure, cardWidth: boardWidth, editorial: editorial,
        ink: "var(--hc-lesson-ink)", inkSoft: "var(--hc-lesson-muted)",
        tones: [0,1,2,3].map(i => "var(--hc-tone-" + i + ", " + TONES[i] + ")")
      });
      var vis = ensureChild(el, "visual", "hc-lesson-visual");
      bindHandleEvents(vis);
      if (vis.lastSvg !== rendered.svg || vis.lastWidth !== boardWidth) {
        var active = doc.activeElement;
        var focusKey = null;
        if (active && vis.contains(active) && active.closest) {
          var focusedHandle = active.closest("[data-hc-handle]");
          if (focusedHandle) focusKey = focusedHandle.getAttribute("data-hc-interaction");
        }
        vis.lastSvg = rendered.svg;
        vis.lastWidth = boardWidth;
        vis.innerHTML = rendered.svg;
        if (focusKey) {
          var nextHandle = vis.querySelector('[data-hc-handle][data-hc-interaction="' + focusKey + '"]');
          if (nextHandle && nextHandle.focus) {
            try { nextHandle.focus({ preventScroll: true }); } catch (_e) { try { nextHandle.focus(); } catch (_e2) {} }
          }
        }
      }
      // Interaction controls
      paintInteraction(beat, ls, view, el);
      // Progressive entrance: only new beats animate; a click settles them.
      if (isNew) {
        card.setAttribute("data-animating", "true");
        el.classList.add("is-new");
        setTimeout(function () {
          if (!card || !el.isConnected) return;
          el.classList.remove("is-new");
          el.classList.add("is-settled");
          if (card.getAttribute("data-finish-reveal") === "true" || !activeLesson(state)) {
            card.setAttribute("data-animating", "false");
          }
        }, reduced ? 0 : 380);
      }
      // Source highlight: hovering a beat points back at the page evidence.
      el.onmouseenter = function () {
        if (typeof ad.onSourceHighlight === "function" && (beat.sources || []).length) {
          try {
            ad.onSourceHighlight(beat.sources.slice(0, 8), beat.id, { label: beat.caption, kind: "step" });
          } catch (_e) {}
        }
      };
      el.onmouseleave = function () {
        if (typeof ad.onSourceHighlight === "function") {
          try { ad.onSourceHighlight([], beat.id, { kind: "step" }); } catch (_e) {}
        }
      };
    }

    function paintInteraction(beat, ls, view, el) {
      var inter = beat.interaction;
      var holder = ensureChild(el, "controls", "hc-lesson-controls");
      if (!inter) {
        if (holder.childNodes.length) holder.innerHTML = "";
        return;
      }
      holder.setAttribute("data-interaction", inter.id);
      var sig = JSON.stringify(inter) + ":" + ls.params[inter.param] + ":" + JSON.stringify(ls.interactions[inter.id] || {}) + ":" + JSON.stringify(view.readouts[inter.id] || []);
      if (holder.getAttribute("data-sig") === sig) return;
      holder.setAttribute("data-sig", sig);
      // Keep the pointer-captured input mounted during continuous motion.
      if (inter.kind === "drag" && holder.querySelector(".hc-range") && holder.dataset.rangeSpec === JSON.stringify(inter)) {
        var currentValue = ls.params[inter.param];
        holder.querySelector(".hc-range").value = currentValue;
        holder.querySelector(".hc-drag-value").textContent = fmtWithUnit(currentValue, inter.unit);
        holder.querySelectorAll(".hc-readout").forEach(function (chip,i) {
          var row = view.readouts[inter.id][i];
          chip.textContent = row.label + " = " + row.value;
        });
        return;
      }
      holder.dataset.rangeSpec = JSON.stringify(inter);
      holder.innerHTML = "";
      var prompt = doc.createElement("div");
      prompt.className = "hc-inter-prompt";
      prompt.textContent = inter.prompt;
      if (isEditorial()) prompt.setAttribute("data-role", "prompt");
      holder.appendChild(prompt);

      if (inter.kind === "select") {
        var current = (ls.interactions[inter.id] || {}).index;
        var row = doc.createElement("div");
        row.className = "hc-inter-row";
        row.setAttribute("role", "radiogroup");
        row.setAttribute("aria-label", inter.prompt);
        (inter.options || []).forEach(function (opt, idx) {
          var btn = doc.createElement("button");
          btn.type = "button";
          btn.className = "hc-btn" + (current === idx ? " is-active" : "");
          btn.setAttribute("role", "radio");
          btn.setAttribute("aria-checked", current === idx ? "true" : "false");
          btn.textContent = opt.label;
          btn.setAttribute("data-hc-focus-key", inter.id + "-" + idx);
          btn.addEventListener("click", function () {
            dispatch({ type: "select", lessonId: ls.lessonId, interactionId: inter.id, index: idx });
          });
          row.appendChild(btn);
        });
        holder.appendChild(row);
      } else if (inter.kind === "step") {
        var st = ls.interactions[inter.id] || { index: 0 };
        var stepLabel = doc.createElement("div");
        stepLabel.className = "hc-step-label";
        stepLabel.textContent = (inter.steps[st.index] || {}).label || "";
        var nav = doc.createElement("div");
        nav.className = "hc-inter-row";
        var prev = doc.createElement("button");
        prev.type = "button";
        prev.className = "hc-btn";
        prev.textContent = "‹ Back";
        prev.disabled = st.index <= 0;
        prev.setAttribute("aria-label", "Previous step");
        prev.setAttribute("data-hc-focus-key", inter.id + "-prev");
        prev.addEventListener("click", function () {
          dispatch({ type: "step", lessonId: ls.lessonId, interactionId: inter.id, index: st.index - 1 });
        });
        var next = doc.createElement("button");
        next.type = "button";
        next.className = "hc-btn hc-btn-primary";
        next.textContent = st.index >= inter.steps.length - 1 ? "↺ Restart" : "Next ›";
        next.setAttribute("aria-label", st.index >= inter.steps.length - 1 ? "Restart steps" : "Next step");
        next.setAttribute("data-hc-focus-key", inter.id + "-next");
        next.addEventListener("click", function () {
          var target = st.index >= inter.steps.length - 1 ? 0 : st.index + 1;
          dispatch({ type: "step", lessonId: ls.lessonId, interactionId: inter.id, index: target });
        });
        nav.appendChild(prev);
        nav.appendChild(next);
        holder.appendChild(stepLabel);
        holder.appendChild(nav);
      } else if (inter.kind === "drag") {
        var value = ls.params[inter.param];
        if (typeof value !== "number") value = inter.min;
        var range = doc.createElement("input");
        range.type = "range";
        range.className = "hc-range";
        range.min = inter.min;
        range.max = stepGridMax(inter.min, inter.max, inter.step);
        range.step = inter.step;
        range.value = value;
        range.setAttribute("aria-label", inter.prompt);
        range.setAttribute("data-hc-focus-key", inter.id + "-range");
        range.addEventListener("input", function () {
          dispatch({ type: "param", lessonId: ls.lessonId, interactionId: inter.id, param: inter.param, value: parseFloat(range.value) });
        });
        var readout = doc.createElement("div");
        readout.className = "hc-drag-value";
        readout.textContent = fmtWithUnit(value, inter.unit);
        holder.appendChild(range);
        holder.appendChild(readout);
      } else if (inter.kind === "value") {
        if (inter.options) {
          var vrow = doc.createElement("div");
          vrow.className = "hc-inter-row";
          vrow.setAttribute("role", "radiogroup");
          vrow.setAttribute("aria-label", inter.prompt);
          var cur = ls.params[inter.param];
          (inter.options || []).forEach(function (opt, idx) {
            var btn = doc.createElement("button");
            btn.type = "button";
            btn.className = "hc-btn" + (cur === opt.value ? " is-active" : "");
            btn.setAttribute("role", "radio");
            btn.setAttribute("aria-checked", cur === opt.value ? "true" : "false");
            btn.textContent = opt.label;
            btn.setAttribute("data-hc-focus-key", inter.id + "-" + idx);
            btn.addEventListener("click", function () {
              dispatch({ type: "param", lessonId: ls.lessonId, interactionId: inter.id, param: inter.param, value: opt.value });
            });
            vrow.appendChild(btn);
          });
          holder.appendChild(vrow);
        } else if (inter.input) {
          var num = doc.createElement("input");
          num.type = "number";
          num.className = "hc-input";
          num.min = inter.input.min;
          num.max = inter.input.max;
          num.step = inter.input.step;
          num.value = ls.params[inter.param];
          num.setAttribute("aria-label", inter.prompt);
          num.setAttribute("data-hc-focus-key", inter.id + "-input");
          num.addEventListener("change", function () {
            dispatch({ type: "param", lessonId: ls.lessonId, interactionId: inter.id, param: inter.param, value: parseFloat(num.value) });
          });
          holder.appendChild(num);
        }
      }

      // Readouts (checked arithmetic — the only computed numbers shown)
      var rows = view.readouts[inter.id] || [];
      if (rows.length) {
        var chips = doc.createElement("div");
        chips.className = "hc-readouts";
        rows.forEach(function (r) {
          var chip = doc.createElement("span");
          chip.className = "hc-readout";
          chip.textContent = r.label + " = " + r.value;
          chips.appendChild(chip);
        });
        holder.appendChild(chips);
      }
    }

    // Re-render every beat after the ink board width changes (placement
    // narrowed the card); paintBeat's per-width cache makes this cheap.
    function repaintBeats() {
      var ls = activeLesson(state);
      if (!ls || !card) return;
      var view = computeView(ls);
      var reduced = prefersReducedMotion();
      (ls.lesson.beats || []).forEach(function (beat) { paintBeat(beat, ls, view, reduced); });
    }

    function ensureChild(parent, key, className) {
      var child = parent.firstChild;
      while (child) {
        if (child.getAttribute && child.getAttribute("data-slot") === key) return child;
        child = child.nextSibling;
      }
      child = doc.createElement("div");
      child.setAttribute("data-slot", key);
      child.className = className;
      parent.appendChild(child);
      return child;
    }

    function placeInk(ls, steps, header, nav) {
      var surface = safeCall(ad.getInkSurface);
      var beats = ls.lesson.beats;
      if (!surface || ls.drag || !steps.length || ls.phase === "partial" && ls.final) return false;
      var index = Math.max(0, beats.findIndex(b => b.id === ls.inkBeat));

      var mode = ensureChild(card, "mode", "hc-lesson-mode");
      var toggle = doc.createElement("button");
      toggle.type = "button";
      toggle.addEventListener("click", function () {
        ls.showAll = !ls.showAll;
        ls.focusPending = true;
        schedulePaint();
      });
      mode.appendChild(toggle);
      toggle.textContent = ls.showAll ? "Focus" : "All steps";
      toggle.setAttribute("aria-pressed", String(!!ls.showAll));
      header.insertBefore(mode, header.querySelector(".hc-lesson-close"));
      mode.hidden = !ls.showAll;
      if (ls.showAll) return false;

      // Keep one stable canvas, even when streaming changes the number of beats.
      card.dataset.ink = "dark";
      card.style.maxHeight = "none";
      card.style.overflowY = "visible";
      card.style.height = "";
      card.style.minHeight = "";
      card.setAttribute("aria-label", ls.lesson.subject || "Lesson");
      steps.forEach((step,i) => { step.hidden = i !== index; });
      var close = header.querySelector(".hc-lesson-close");
      mode.hidden = false;
      nav.appendChild(mode);
      if (close) nav.appendChild(close);
      var obstacles = safeCall(ad.getObstacles);

      // A stable placement wins: once a drawing fits at a width, every later
      // beat keeps that same footprint — the LARGEST verified one. Shorter
      // beats leave quiet space instead of shrinking the canvas (which hid
      // the graph on a return visit). A TALLER beat (e.g. opening "Try it")
      // first tries to GROW the footprint within the same clear margin so its
      // slider, readouts and navigation stay visible; only when no larger
      // rectangle fits does it scroll inside the old footprint (with the
      // navigation pinned and a scroll cue).
      var position = null;
      if (ls.inkStable) {
        card.style.width = ls.inkStable.width + "px";
        if ((ls.inkWidth || 0) !== ls.inkStable.width) { ls.inkWidth = ls.inkStable.width; repaintBeats(); }
        card.style.height = ls.inkStable.height + "px";
        card.style.minHeight = ls.inkStable.height + "px";
        card.style.overflowY = "hidden";
        var contentH = card.scrollHeight;
        var taller = contentH > ls.inkStable.height + 1;
        // Once placed, the footprint stays put: re-validate with no distance
        // cap (it already earned its position) and ignore the transient
        // pointer obstacle (often resting on the card's own nav right after a
        // step click). Only a real collision re-probes.
        var stableObstacles = (obstacles || []).filter(function (o) { return !o || o.kind !== "pointer"; });
        var grown = null;
        if (taller) {
          // Keep the top-left anchored while growing downward if possible.
          var growOrigin = ls.inkOrigin
            ? { x: ls.inkOrigin.x, bottom: (ls.inkOrigin.bottom - ls.inkStable.height) + contentH }
            : null;
          grown = inkPlacement(surface, ls.inkStable.width, contentH, stableObstacles, growOrigin, Infinity);
        }
        if (grown) {
          ls.inkStable = { width: ls.inkStable.width, height: contentH };
          card.style.height = contentH + "px";
          card.style.minHeight = contentH + "px";
          card.style.overflowY = "hidden";
          card.removeAttribute("data-scrollable");
          position = { x: grown.x, y: grown.y, tone: grown.tone, width: ls.inkStable.width, height: contentH, pass: 0 };
        } else {
          card.style.overflowY = taller ? "auto" : "hidden";
          position = inkPlacement(surface, ls.inkStable.width, ls.inkStable.height, stableObstacles, ls.inkOrigin, Infinity);
          if (position) position = { x: position.x, y: position.y, tone: position.tone, width: ls.inkStable.width, height: ls.inkStable.height, pass: 0 };
        }
        if (taller && !grown) card.setAttribute("data-scrollable", "true");
        else card.removeAttribute("data-scrollable");
      }
      if (!position) {
        if (!ls.inkStable) {
          card.style.height = "";
          card.style.minHeight = "";
        }
        // Responsive fit: try narrower boards before giving up to the panel.
        // An existing stable footprint keeps its height across the probe.
        var sizes = [];
        for (var wi = 0; wi < INK_WIDTHS.length; wi++) {
          var w = INK_WIDTHS[wi];
          card.style.width = w + "px";
          if ((ls.inkWidth || 0) !== w) { ls.inkWidth = w; repaintBeats(); }
          var probeH = ls.inkStable ? ls.inkStable.height : card.offsetHeight;
          sizes.push({ width: w, height: probeH });
        }
        var chosen = chooseInkPlacement(surface, sizes, obstacles, ls.inkOrigin);
        state.placementDiag = chosen.diag;
        position = chosen.diag.chosen ? chosen : null;
        if (position && !isEditorial()) {
          // The legacy renderer paints at the width the probe loop ended on
          // (not at the wider width the solver chose), so the rectangle that
          // must be verified is the PAINTED one: width x measured height.
          // Validate it against zones and obstacles before pinning the
          // footprint; if it does not fit (e.g. a 448x462 board fits the
          // margin but 320x499 would cover the next line), fall back to the
          // panel instead of saving an overlapping inkStable.
          var paintedW = card.offsetWidth;
          var paintedH = card.offsetHeight;
          var paintedOrigin = { x: position.x, bottom: position.y + paintedH };
          var validated = inkPlacement(surface, paintedW, paintedH, obstacles, paintedOrigin, Infinity);
          position = validated
            ? { x: validated.x, y: validated.y, tone: validated.tone, width: paintedW, height: paintedH, pass: position.pass }
            : null;
        }
      }
      if (!position) {
        delete card.dataset.ink;
        delete ls.inkStable;
        delete ls.inkPlacedBeat;
        card.style.height = "";
        card.style.minHeight = "";
        if (ls.inkWidth) { delete ls.inkWidth; repaintBeats(); }
        if (isEditorial()) card.setAttribute("data-tone", ls.inkTone || "dark");
        steps.forEach(step => { step.hidden = false; });
        if (close) header.appendChild(close);
        mode.hidden = true;
        return false;
      }
      // The probe loop above can leave the card at the last width it tried.
      // Restoring the chosen width belongs to the Editorial renderer; with
      // the flag off the pre-Editorial baseline behavior is kept exactly.
      if (isEditorial()) {
        if ((ls.inkWidth || 0) !== position.width) {
          card.style.width = position.width + "px";
          ls.inkWidth = position.width;
          repaintBeats();
        } else {
          card.style.width = position.width + "px";
        }
      }
      if (ls.panelWidth) delete ls.panelWidth;
      // Keep the largest verified footprint at this width.
      var stableHeight = position.height;
      if (ls.inkStable && ls.inkStable.width === position.width) {
        stableHeight = Math.max(stableHeight, ls.inkStable.height);
      }
      ls.inkStable = { width: position.width, height: stableHeight };
      ls.inkOrigin = { x: position.x, bottom: position.y + stableHeight };
      ls.inkTone = position.tone;
      card.style.height = stableHeight + "px";
      card.style.minHeight = stableHeight + "px";
      card.style.overflowY = card.scrollHeight > stableHeight + 1 ? "auto" : "hidden";
      card.dataset.ink = position.tone;
      if (isEditorial()) card.setAttribute("data-tone", position.tone);
      card.style.left = position.x + "px";
      card.style.top = position.y + "px";
      // Preserve the learner's scroll on local edits; reset only when the
      // active beat actually changes (a step jump), so editing a control
      // never scrolls it out from under the pointer.
      if (ls.inkPlacedBeat !== ls.inkBeat) {
        card.scrollTop = 0;
        ls.inkPlacedBeat = ls.inkBeat;
      }
      card.scrollTop = Math.min(card.scrollTop, Math.max(0, card.scrollHeight - card.clientHeight));
      card.onscroll = null;
      card.setAttribute("data-placement", "ink");
      Array.from(nav.children).slice(0, steps.length).forEach((btn,i) =>
        btn.setAttribute("aria-current",i === index ? "step" : "false"));
      var prevBtn = nav.querySelector(".hc-lesson-prev"), nextBtn = nav.querySelector(".hc-lesson-next");
      if (prevBtn) prevBtn.disabled = index <= 0;
      if (nextBtn) nextBtn.disabled = index >= steps.length - 1;
      return true;
    }

    // Compact pin/dock: the solver found no room for a full card, so the
    // lesson collapses to its header plus an explicit Open button rather
    // than covering protected content. Expansion is the learner's choice.
    function ensureExpandButton(ls, label) {
      var btn = card.querySelector(".hc-lesson-expand");
      if (!btn) {
        btn = doc.createElement("button");
        btn.type = "button";
        btn.className = "hc-lesson-expand";
        btn.addEventListener("click", function () {
          ls.pinExpanded = true;
          ls.focusPending = true;
          schedulePaint();
        });
      }
      btn.textContent = label || "Open lesson";
      headerOf(card).appendChild(btn);
      return btn;
    }

    function headerOf(el) {
      return el.querySelector(".hc-lesson-header") || el;
    }

    // The dock stacks above lesson cards: every vertical clamp must keep the
    // card clear of it (compact pin, expanded panel and panel cap alike).
    function dockAwareBottom(obstacles, viewport) {
      var dockTop = Infinity;
      (obstacles || []).forEach(function (o) {
        if (!o || o.kind !== "dock") return;
        if (typeof o.y === "number" && isFinite(o.y)) dockTop = Math.min(dockTop, o.y);
      });
      return isFinite(dockTop) ? dockTop - 8 : viewport.height - 12;
    }

    // A clamped pin/panel must not land on OCR text: if the preferred top
    // overlaps an obstacle, search vertically inside the dock-safe range for
    // a clear spot (nearest first). Every obstacle kind blocks except the
    // transient pointer — controls the solver avoided (dock chrome, other
    // cards, pins) must not be covered by the nudge either.
    function pinOverlapsSource(x, top, w, h, obstacles) {
      for (var i = 0; i < (obstacles || []).length; i++) {
        var o = obstacles[i];
        if (!o || o.kind === "pointer") continue;
        if (x < o.x + o.w + 4 && x + w + 4 > o.x && top < o.y + o.h + 4 && top + h + 4 > o.y) return true;
      }
      return false;
    }
    function clearVerticalTop(prefTop, x, w, h, obstacles, minTop, maxTop) {
      if (maxTop < minTop) return prefTop;
      var start = clamp(prefTop, minTop, maxTop);
      if (!pinOverlapsSource(x, start, w, h, obstacles)) return start;
      for (var d = 6; d <= maxTop - minTop; d += 6) {
        if (start + d <= maxTop && !pinOverlapsSource(x, start + d, w, h, obstacles)) return start + d;
        if (start - d >= minTop && !pinOverlapsSource(x, start - d, w, h, obstacles)) return start - d;
      }
      return start;
    }

    function layoutCard(ls, view) {
      var viewport = safeCall(ad.getViewport) || { width: 1200, height: 800 };
      // A panel is never pinned to an ink footprint: clear any height the
      // ink placement left behind (e.g. after "All steps" or a lost surface)
      // BEFORE measuring, or min-height overrides the panel's max-height cap.
      card.style.height = "";
      card.style.minHeight = "";
      card.removeAttribute("data-scrollable");
      // A panel renders at the panel's own width, never at an ink width the
      // previous placement left behind (e.g. after "All steps" or a lost
      // ink surface).
      var hadInkWidth = !!ls.inkWidth;
      if (hadInkWidth) delete ls.inkWidth;
      var obstacles = safeCall(ad.getObstacles) || [];
      var bottomLimit = dockAwareBottom(obstacles, viewport);
      if (isEditorial()) card.setAttribute("data-tone", ls.inkTone || "dark");
      // Measure the FULL card every time: with compact mode still applied,
      // hidden beats would report a header-only height and the solver would
      // oscillate (pin -> tiny "card" -> pin). Clear compact first, restore
      // it only if the solver again asks for a pin/dock.
      card.removeAttribute("data-compact");
      var staleExpand = card.querySelector(".hc-lesson-expand");
      if (staleExpand) staleExpand.remove();
      var panelW = Math.min(452, viewport.width - 32);
      card.style.width = panelW + "px";
      // The Editorial panel lays its board out at the panel's real width (the
      // legacy renderer keeps its fixed 400 px board when the flag is off).
      if (isEditorial() && (ls.panelWidth !== panelW || hadInkWidth)) { ls.panelWidth = panelW; repaintBeats(); }
      card.style.maxHeight = "none";
      card.style.overflowY = "auto";
      var naturalHeight = card.offsetHeight;
      var panelCap = Math.max(140, Math.min(640, viewport.height - 132, bottomLimit - 44));
      card.style.maxHeight = panelCap + "px";
      var scene = {
        scene_id: ls.lessonId, width: card.offsetWidth, height: Math.min(naturalHeight, panelCap),
        anchor: ls.lesson.anchor || "selection"
      };
      var placements = safeCall(ad.solveLayout, viewport, obstacles, [scene]);
      var placement = placements && placements[0] || null;
      var rect = placement && placement.rect;
      var dragged = ls.drag && typeof ls.drag.x === "number";

      // Honor the solver's placement type: a pin or dock means the full card
      // does not fit anywhere safe. Collapse instead of floating over text.
      if (!dragged && placement && (placement.pin || placement.dock) && !ls.pinExpanded) {
        var pr = placement.rect;
        if (!pr) {
          // dock handoff with no rect: a collapsed bar just above the dock,
          // never overlapping it (the dock stacks above cards).
          var barW = Math.min(420, viewport.width - 24);
          var barH = 84;
          pr = { x: (viewport.width - barW) / 2, y: Math.max(44, bottomLimit - barH), w: barW, h: barH };
        }
        card.style.width = clamp(Math.round(pr.w), 200, viewport.width - 24) + "px";
        // Respect the solver's allocation in both axes: the compact header
        // must fit inside the pin rect, never overflow it.
        card.style.maxHeight = Math.max(56, Math.round(pr.h)) + "px";
        card.style.overflowY = "hidden";
        card.setAttribute("data-compact", "true");
        card.setAttribute("data-placement", placement.pin ? "pin" : "dock");
        ensureExpandButton(ls);
        card.style.position = "absolute";
        var pinLeft = clamp(Math.round(pr.x), 12, Math.max(12, viewport.width - card.offsetWidth - 12));
        var pinH = card.offsetHeight;
        var pinTopMax = Math.max(44, bottomLimit - pinH);
        var pinTop = clearVerticalTop(Math.round(pr.y), pinLeft, card.offsetWidth, pinH, obstacles, 44, pinTopMax);
        card.style.left = pinLeft + "px";
        card.style.top = pinTop + "px";
        card.style.display = "";
      } else {
        card.removeAttribute("data-compact");
        var staleBtn = card.querySelector(".hc-lesson-expand");
        if (staleBtn) staleBtn.remove();
        if (!rect) rect = safeCall(ad.getFallbackRect, scene);
        if (dragged) {
          rect = { x: ls.drag.x, y: ls.drag.y };
        }
        if (rect) {
          card.style.position = "absolute";
          var panelLeft = clamp(Math.round(rect.x), 12, Math.max(12, viewport.width - scene.width - 12));
          // Same safety margin the solver uses at the bottom edge, and clear
          // of the dock when one is on screen; nudge off OCR text if the
          // clamp would land on it.
          var panelTopMax = Math.max(44, bottomLimit - scene.height);
          var panelTop = dragged ? Math.round(rect.y)
            : clearVerticalTop(Math.round(rect.y), panelLeft, scene.width, scene.height, obstacles, 44, panelTopMax);
          card.style.left = panelLeft + "px";
          card.style.top = clamp(panelTop, 44, panelTopMax) + "px";
          card.style.display = "";
          card.setAttribute("data-placement", placement && placement.pin ? "pin-expanded" : "solved");
        } else {
          card.setAttribute("data-placement", "fallback");
        }
      }
      // Card dragging (same pattern as the v1 canvas runtime).
      if (!card.getAttribute("data-drag-bound")) {
        card.setAttribute("data-drag-bound", "true");
        bindCardDrag(card, ls);
      }
    }

    function bindCardDrag(el, ls) {
      var dragHandle = null;
      el.addEventListener("pointerdown", function (ev) {
        if (el.dataset.ink) return; // direct ink is placed, never dragged loose
        var handle = ev.target && ev.target.closest ? ev.target.closest("[data-hc-drag]") : null;
        if (!handle) return;
        if (ev.target && ev.target.closest && ev.target.closest("button,input")) return;
        dragHandle = { x: ev.clientX, y: ev.clientY, left: el.offsetLeft, top: el.offsetTop };
        el.setPointerCapture && el.setPointerCapture(ev.pointerId);
        ev.preventDefault();
      });
      el.addEventListener("pointermove", function (ev) {
        if (!dragHandle) return;
        var lsNow = activeLesson(state);
        if (!lsNow) return;
        var dragBottom = dockAwareBottom(safeCall(ad.getObstacles) || [], { height: root.clientHeight });
        lsNow.drag = {
          x: clamp(dragHandle.left + ev.clientX - dragHandle.x, 12, root.clientWidth - el.offsetWidth - 12),
          y: clamp(dragHandle.top + ev.clientY - dragHandle.y, 44, Math.max(44, dragBottom - el.offsetHeight))
        };
        el.style.left = Math.round(lsNow.drag.x) + "px";
        el.style.top = Math.round(lsNow.drag.y) + "px";
        if (typeof ad.onGeometryChanged === "function") {
          try { ad.onGeometryChanged({ lesson_id: lsNow.lessonId, dragged: true }); } catch (_e) {}
        }
      });
      var end = function () { dragHandle = null; };
      el.addEventListener("pointerup", end);
      el.addEventListener("pointercancel", end);
    }

    function clearCard() {
      cancelHandleDrag();
      if (card && card.parentNode) card.parentNode.removeChild(card);
      card = null;
      cardBeatEls = {};
    }

    function clear() {
      state = createLessonState();
      clearCard();
    }

    function dispose() {
      disposed = true;
      clearCard();
      if (root && root.parentNode) root.parentNode.removeChild(root);
    }

    return {
      accept: accept,
      updateGeometry: function () { schedulePaint(); },
      clear: clear,
      dispose: dispose,
      getState: function () { return state; },
      getElement: function () { return root; },
      RECOVERY_HINT: RECOVERY_HINT
    };
  }

  return {
    VERSION: VERSION,
    RECOVERY_HINT: RECOVERY_HINT,
    createLessonState: createLessonState,
    cloneLessonState: cloneLessonState,
    applyLessonUpdate: applyLessonUpdate,
    reduceLessonEvent: reduceLessonEvent,
    computeView: computeView,
    renderBeatSvg: renderBeatSvg,
    measureLesson: measureLesson,
    inkPlacement: inkPlacement,
    chooseInkPlacement: chooseInkPlacement,
    INK_WIDTHS: INK_WIDTHS,
    initialParams: initialParams,
    snapToStep: snapToStep,
    stepGridMax: stepGridMax,
    declaredParams: declaredParams,
    revealTargets: revealTargets,
    wrapText: wrapText,
    fmtNum: fmtNum,
    createLessonCanvas: createLessonCanvas
  };
});
