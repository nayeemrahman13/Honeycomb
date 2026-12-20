/* Versioned contract for Honeycomb Intelligent Canvas (v1).
 * UMD/CommonJS: works via require() in Node and via <script> in a browser,
 * exposing globalThis.HoneycombContract.
 * Rules, error codes, and messages mirror canvas_contract.py exactly.
 *
 * Public API: VERSION, LIMITS, MODES, BASES, EFFECTS, EVENT_EFFECTS,
 * ERROR_CODES, OPERATIONS (alias OP_REGISTRY), validateSourceBlocks
 * (alias validate_source_blocks), cropToScreen (alias crop_to_screen),
 * validatePlan (alias validate_plan), validatePrefix (alias validate_prefix),
 * validateSceneUpdate (alias validate_scene_update).
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.HoneycombContract = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  var VERSION = 1;

  var LIMITS = {
    max_parts: 24,
    max_answer: 160,
    max_label: 48,
    max_refs: 8,
    max_sources: 8,
    max_id: 32,
    max_source_id: 64,
    max_source_blocks: 512,
    max_request_id: 128,
    max_scene_id: 128,
    max_layout: 32,
    max_variants: 8,
    max_svg: 200000
  };

  var MODES = ["quiet", "mark", "answer", "scene"];
  var BASES = ["source", "inference", "illustration"];
  var EVENT_EFFECTS = ["none", "observe", "clear", "put_observed", "put_new"];
  var EFFECTS = ["none", "observe", "clear", "put_observed", "put_new"];

  var OPERATIONS = {
    lane: { arity: [0, 0], ref_op: null, distinct_refs: false, effects: ["none"] },
    event: {
      arity: [1, 1],
      ref_op: "lane",
      distinct_refs: false,
      effects: EVENT_EFFECTS.slice()
    },
    stepper: { arity: [1, 8], ref_op: "event", distinct_refs: false, effects: ["none"] },
    swap: { arity: [2, 2], ref_op: "event", distinct_refs: true, effects: ["none"] },
    node: { arity: [0, 0], ref_op: null, distinct_refs: false, effects: ["none"] },
    edge: { arity: [2, 2], ref_op: "node", distinct_refs: false, effects: ["none"] },
    matrix: { arity: [1, 8], ref_op: "node", distinct_refs: false, effects: ["none"] },
    mask: { arity: [1, 8], ref_op: "node", distinct_refs: false, effects: ["none"] },
    select: { arity: [1, 8], ref_op: "node", distinct_refs: false, effects: ["none"] }
  };
  var OP_REGISTRY = OPERATIONS;

  var ERROR_CODES = [
    "ANCHOR_NOT_VERIFIED",
    "ANCHOR_REQUIRED",
    "ANSWER_TOO_LONG",
    "DUPLICATE_ID",
    "EMPTY_BOX",
    "EXTRA_FIELD",
    "FORWARD_REF",
    "INVALID_EFFECT",
    "INVALID_ID",
    "INVALID_REFS",
    "INVALID_ROOT",
    "INVALID_TYPE",
    "INVALID_VALUE",
    "INVALID_VERSION",
    "LABEL_TOO_LONG",
    "MISSING_COPY",
    "MISSING_FIELD",
    "PARTS_NOT_ALLOWED",
    "SVG_TOO_LARGE",
    "TOO_MANY_PARTS",
    "TOO_MANY_REFS",
    "TOO_MANY_SOURCES",
    "TOO_MANY_VARIANTS",
    "UNKNOWN_OP",
    "UNKNOWN_REF",
    "UNRESOLVED_SOURCE"
  ];

  var ID_RE = /^[A-Za-z][A-Za-z0-9_-]{0,31}$/;
  var PLAN_KEYS = ["v", "mode", "answer", "anchor", "basis", "parts"];
  var PLAN_REQUIRED = ["v", "mode", "answer", "anchor", "basis", "parts"];
  var PART_KEYS = ["id", "op", "effect", "label", "refs", "sources"];
  var BLOCK_KEYS = ["id", "text", "x", "y", "w", "h"];
  var UPDATE_KEYS = ["v", "request_id", "scene_id", "rev", "final", "plan", "variants"];
  var VARIANT_KEYS = ["layout", "width", "height", "svg"];

  var hasOwn = Object.prototype.hasOwnProperty;

  function has(obj, key) {
    return hasOwn.call(obj, key);
  }

  function isNumber(value) {
    return typeof value === "number" && isFinite(value);
  }

  function isIntegerNumber(value) {
    return isNumber(value) && Math.floor(value) === value;
  }

  function isString(value) {
    return typeof value === "string";
  }

  function cpLen(text) {
    return Array.from(text).length;
  }

  function isObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  function isArray(value) {
    return Array.isArray(value);
  }

  function err(errors, code, path, message) {
    errors.push({ code: code, path: path, message: message });
  }

  function round10(value) {
    return Math.floor(value * 10000000000.0 + 0.5) / 10000000000.0;
  }

  function clamp01(value) {
    if (value < 0.0) return 0.0;
    if (value > 1.0) return 1.0;
    return value;
  }

  function cropToScreen(crop, local) {
    var pairs = [["crop", crop], ["local", local]];
    for (var p = 0; p < pairs.length; p++) {
      var name = pairs[p][0];
      var box = pairs[p][1];
      if (!isObject(box)) {
        throw new Error(name + " must be an object");
      }
      var fields = ["x", "y", "w", "h"];
      for (var f = 0; f < fields.length; f++) {
        var field = fields[f];
        if (!has(box, field) || !isNumber(box[field])) {
          throw new Error(name + "." + field + " must be a finite number");
        }
      }
    }
    return {
      x: round10(crop.x + local.x * crop.w),
      y: round10(crop.y + local.y * crop.h),
      w: round10(local.w * crop.w),
      h: round10(local.h * crop.h)
    };
  }

  function extraKeys(obj, allowed) {
    return Object.keys(obj)
      .filter(function (k) {
        return allowed.indexOf(k) === -1;
      })
      .sort();
  }

  function validateSourceBlocks(blocks) {
    var errors = [];
    if (!isArray(blocks)) {
      err(errors, "INVALID_ROOT", "$", "source blocks must be an array");
      return { ok: false, errors: errors, blocks: null };
    }
    if (blocks.length > LIMITS.max_source_blocks) {
      err(
        errors,
        "INVALID_VALUE",
        "$",
        "source blocks exceeds " + LIMITS.max_source_blocks + " items"
      );
    }
    var normalized = [];
    var seenIds = Object.create(null);
    for (var i = 0; i < blocks.length; i++) {
      var block = blocks[i];
      var path = "blocks[" + i + "]";
      if (!isObject(block)) {
        err(errors, "INVALID_TYPE", path, "source block must be an object");
        continue;
      }
      var extras = extraKeys(block, BLOCK_KEYS);
      for (var e = 0; e < extras.length; e++) {
        err(errors, "EXTRA_FIELD", path + "." + String(extras[e]), "unknown field: " + extras[e]);
      }
      for (var m = 0; m < BLOCK_KEYS.length; m++) {
        var mf = BLOCK_KEYS[m];
        if (!has(block, mf)) {
          err(errors, "MISSING_FIELD", path + "." + mf, "missing field: " + mf);
        }
      }

      var blockId = has(block, "id") ? block.id : undefined;
      var idOk = false;
      if (has(block, "id")) {
        if (!isString(blockId)) {
          err(errors, "INVALID_TYPE", path + ".id", "id must be a string");
        } else if (
          cpLen(blockId) === 0 ||
          cpLen(blockId) > LIMITS.max_source_id ||
          blockId === "selection" ||
          blockId.trim() !== blockId
        ) {
          err(errors, "INVALID_ID", path + ".id", "invalid source id: " + blockId);
        } else if (seenIds[blockId]) {
          err(errors, "DUPLICATE_ID", path + ".id", "duplicate source id: " + blockId);
        } else {
          idOk = true;
          seenIds[blockId] = true;
        }
      }

      if (has(block, "text")) {
        var text = block.text;
        if (!isString(text)) {
          err(errors, "INVALID_TYPE", path + ".text", "text must be a string");
        } else if (cpLen(text) === 0) {
          err(errors, "INVALID_VALUE", path + ".text", "text must not be empty");
        }
      }

      var geomOk = true;
      var geomFields = ["x", "y", "w", "h"];
      for (var g = 0; g < geomFields.length; g++) {
        var gf = geomFields[g];
        if (!has(block, gf)) {
          geomOk = false;
          continue;
        }
        var value = block[gf];
        if (!isNumber(value)) {
          if (typeof value === "number") {
            err(errors, "INVALID_VALUE", path + "." + gf, gf + " must be finite");
          } else {
            err(errors, "INVALID_TYPE", path + "." + gf, gf + " must be a number");
          }
          geomOk = false;
        }
      }

      if (geomOk) {
        var x1 = round10(clamp01(Number(block.x)));
        var y1 = round10(clamp01(Number(block.y)));
        var x2 = round10(clamp01(Number(block.x) + Number(block.w)));
        var y2 = round10(clamp01(Number(block.y) + Number(block.h)));
        var w = round10(x2 - x1);
        var h = round10(y2 - y1);
        if (w <= 0.0 || h <= 0.0) {
          err(errors, "EMPTY_BOX", path, "source box is empty after clipping");
        } else if (idOk) {
          normalized.push({
            id: blockId,
            text: block.text,
            x: x1,
            y: y1,
            w: w,
            h: h
          });
        }
      }
    }
    var ok = errors.length === 0;
    return { ok: ok, errors: errors, blocks: ok ? normalized : null };
  }

  function stringRefList(value) {
    if (!isArray(value) || value.length === 0) return false;
    for (var i = 0; i < value.length; i++) {
      if (!isString(value[i])) return false;
    }
    return true;
  }

  function refSet(refs) {
    var set = Object.create(null);
    for (var i = 0; i < refs.length; i++) set[refs[i]] = true;
    return set;
  }

  function isRefSubset(subset, superset) {
    for (var key in subset) {
      if (!has(superset, key)) return false;
    }
    return true;
  }

  function refsIntersectSet(refs, set) {
    for (var i = 0; i < refs.length; i++) {
      if (has(set, refs[i])) return true;
    }
    return false;
  }

  /* Matrix row-group ownership: a matrix owns the interactive row group; a
   * mask must belong to the first matrix (in part order) whose refs contain
   * all of its refs; a select is either a row annotation of one matrix (all
   * refs label it) or a standalone highlight (no ref labels any matrix).
   * Partial overlap is ambiguous and rejected. When requireComplete is false
   * (streamed prefixes) an unowned annotation is accepted because its owning
   * matrix may stream later; final plan validation rejects true orphans. */
  function checkMatrixOwnership(parts, errors, requireComplete) {
    var matrixLabels = []; // {id, refs:Set} in part order
    var labelUnion = Object.create(null);
    for (var m = 0; m < parts.length; m++) {
      var mpart = parts[m];
      if (!isObject(mpart) || mpart.op !== "matrix") continue;
      var mrefs = mpart.refs;
      if (stringRefList(mrefs)) {
        var mset = refSet(mrefs);
        matrixLabels.push({ id: mpart.id, refs: mset });
        for (var u = 0; u < mrefs.length; u++) {
          labelUnion[mrefs[u]] = true;
        }
      }
    }
    for (var i = 0; i < parts.length; i++) {
      var part = parts[i];
      if (!isObject(part)) continue;
      var op = part.op;
      if (op !== "mask" && op !== "select") continue;
      var refs = part.refs;
      if (!stringRefList(refs)) continue; // arity/type errors are already reported above
      var refset = refSet(refs);
      var owner = null;
      for (var k = 0; k < matrixLabels.length; k++) {
        if (isRefSubset(refset, matrixLabels[k].refs)) {
          owner = matrixLabels[k].id;
          break;
        }
      }
      if (owner !== null) continue;
      if (op === "mask") {
        if (requireComplete) {
          err(
            errors,
            "INVALID_REFS",
            "parts[" + i + "].refs",
            "mask " + part.id + " must belong to a matrix: refs must label its rows and columns"
          );
        }
      } else if (refsIntersectSet(refs, labelUnion)) {
        // Select partially overlaps matrix labels: neither a clean row
        // annotation nor a clean standalone highlight.
        if (requireComplete) {
          err(
            errors,
            "INVALID_REFS",
            "parts[" + i + "].refs",
            "select " + part.id + " partially overlaps matrix labels: refs must all label one matrix or none"
          );
        }
      }
    }
  }

  function validatePlanInternal(plan, sourceIds, verifiedCrop, requireComplete) {
    var errors = [];
    var pendingRefs = [];
    if (!isObject(plan)) {
      err(errors, "INVALID_ROOT", "$", "plan must be an object");
      return {
        ok: false,
        errors: errors,
        plan: null,
        complete: false,
        pending_refs: pendingRefs
      };
    }

    var sourceSet = null;
    if (sourceIds !== null && sourceIds !== undefined) {
      sourceSet = Object.create(null);
      for (var s = 0; s < sourceIds.length; s++) {
        sourceSet[sourceIds[s]] = true;
      }
    }

    var extras = extraKeys(plan, PLAN_KEYS);
    for (var e = 0; e < extras.length; e++) {
      err(errors, "EXTRA_FIELD", String(extras[e]), "unknown field: " + extras[e]);
    }

    for (var r = 0; r < PLAN_REQUIRED.length; r++) {
      if (!has(plan, PLAN_REQUIRED[r]) && requireComplete) {
        err(errors, "MISSING_FIELD", PLAN_REQUIRED[r], "missing field: " + PLAN_REQUIRED[r]);
      }
    }

    var modeValid = false;
    var mode = null;
    if (has(plan, "mode")) {
      if (!isString(plan.mode)) {
        err(errors, "INVALID_TYPE", "mode", "mode must be a string");
      } else if (MODES.indexOf(plan.mode) === -1) {
        err(errors, "INVALID_VALUE", "mode", "mode must be one of quiet, mark, answer, scene");
      } else {
        modeValid = true;
        mode = plan.mode;
      }
    }

    if (has(plan, "v")) {
      if (!isNumber(plan.v) || Number(plan.v) !== 1.0) {
        err(errors, "INVALID_VERSION", "v", "v must be 1");
      }
    }

    if (has(plan, "answer")) {
      var answer = plan.answer;
      if (!isString(answer)) {
        err(errors, "INVALID_TYPE", "answer", "answer must be a string");
      } else if (cpLen(answer) > LIMITS.max_answer) {
        err(
          errors,
          "ANSWER_TOO_LONG",
          "answer",
          "answer exceeds " + LIMITS.max_answer + " characters"
        );
      } else if (modeValid && (mode === "answer" || mode === "scene") && answer.trim() === "") {
        err(errors, "INVALID_VALUE", "answer", "answer is required for mode " + mode);
      }
    }

    if (has(plan, "basis")) {
      if (!isString(plan.basis)) {
        err(errors, "INVALID_TYPE", "basis", "basis must be a string");
      } else if (BASES.indexOf(plan.basis) === -1) {
        err(errors, "INVALID_VALUE", "basis", "basis must be one of source, inference, illustration");
      }
    }

    if (has(plan, "anchor")) {
      var anchor = plan.anchor;
      if (!isString(anchor)) {
        err(errors, "INVALID_TYPE", "anchor", "anchor must be a string");
      } else if (anchor === "") {
        if (modeValid && (mode === "mark" || mode === "scene")) {
          err(errors, "ANCHOR_REQUIRED", "anchor", "anchor is required for mode " + mode);
        }
      } else if (anchor === "selection") {
        if (!verifiedCrop) {
          err(errors, "ANCHOR_NOT_VERIFIED", "anchor", 'anchor "selection" requires a verified crop');
        }
      } else if (sourceSet !== null && !sourceSet[anchor]) {
        err(errors, "UNRESOLVED_SOURCE", "anchor", "unknown source: " + anchor);
      }
    }

    var partsPresent = has(plan, "parts");
    var parts = partsPresent ? plan.parts : null;
    var partsIsList = false;
    if (partsPresent) {
      if (!isArray(parts)) {
        err(errors, "INVALID_TYPE", "parts", "parts must be an array");
      } else {
        partsIsList = true;
        if (parts.length > LIMITS.max_parts) {
          err(
            errors,
            "TOO_MANY_PARTS",
            "parts",
            "parts exceeds " + LIMITS.max_parts + " items"
          );
        }
        if (modeValid && mode !== "scene" && parts.length > 0) {
          err(errors, "PARTS_NOT_ALLOWED", "parts", "parts are only allowed in scene mode");
        }
      }
    }

    var normalizedParts = [];
    if (partsIsList) {
      var allIds = Object.create(null);
      if (requireComplete) {
        for (var a = 0; a < parts.length; a++) {
          if (isObject(parts[a]) && has(parts[a], "id")) {
            var pid = parts[a].id;
            if (isString(pid) && ID_RE.test(pid)) {
              allIds[pid] = true;
            }
          }
        }
      }
      var seen = Object.create(null);
      var seenObserve = false;
      for (var i = 0; i < parts.length; i++) {
        var part = parts[i];
        var ppath = "parts[" + i + "]";
        if (!isObject(part)) {
          err(errors, "INVALID_TYPE", ppath, "part must be an object");
          continue;
        }
        var pextras = extraKeys(part, PART_KEYS);
        for (var pe = 0; pe < pextras.length; pe++) {
          err(errors, "EXTRA_FIELD", ppath + "." + String(pextras[pe]), "unknown field: " + pextras[pe]);
        }

        var partId = null;
        if (!has(part, "id")) {
          err(errors, "MISSING_FIELD", ppath + ".id", "missing field: id");
        } else {
          var rawId = part.id;
          if (!isString(rawId)) {
            err(errors, "INVALID_TYPE", ppath + ".id", "id must be a string");
          } else if (!ID_RE.test(rawId)) {
            err(errors, "INVALID_ID", ppath + ".id", "invalid id: " + rawId);
          } else if (has(seen, rawId)) {
            err(errors, "DUPLICATE_ID", ppath + ".id", "duplicate id: " + rawId);
          } else {
            partId = rawId;
          }
        }

        var opValid = false;
        var op = null;
        if (!has(part, "op")) {
          err(errors, "MISSING_FIELD", ppath + ".op", "missing field: op");
        } else {
          var rawOp = part.op;
          if (!isString(rawOp)) {
            err(errors, "INVALID_TYPE", ppath + ".op", "op must be a string");
          } else if (!has(OPERATIONS, rawOp)) {
            err(errors, "UNKNOWN_OP", ppath + ".op", "unknown op: " + rawOp);
          } else {
            opValid = true;
            op = rawOp;
          }
        }

        var effectValue = "none";
        if (has(part, "effect")) {
          var rawEffect = part.effect;
          if (!isString(rawEffect)) {
            err(errors, "INVALID_TYPE", ppath + ".effect", "effect must be a string");
            effectValue = null;
          } else {
            effectValue = rawEffect;
            if (opValid && OPERATIONS[op].effects.indexOf(rawEffect) === -1) {
              if (op === "event") {
                err(errors, "INVALID_EFFECT", ppath + ".effect", "unknown event effect: " + rawEffect);
              } else {
                err(
                  errors,
                  "INVALID_EFFECT",
                  ppath + ".effect",
                  'effect must be "none" for op ' + op
                );
              }
            }
          }
        }

        var labelValue = "";
        if (has(part, "label")) {
          var rawLabel = part.label;
          if (!isString(rawLabel)) {
            err(errors, "INVALID_TYPE", ppath + ".label", "label must be a string");
          } else {
            labelValue = rawLabel;
            if (cpLen(rawLabel) > LIMITS.max_label) {
              err(
                errors,
                "LABEL_TOO_LONG",
                ppath + ".label",
                "label exceeds " + LIMITS.max_label + " characters"
              );
            }
          }
        }

        var refsValue = [];
        if (has(part, "refs")) {
          var rawRefs = part.refs;
          if (!isArray(rawRefs)) {
            err(errors, "INVALID_TYPE", ppath + ".refs", "refs must be an array");
          } else {
            refsValue = rawRefs;
            if (rawRefs.length > LIMITS.max_refs) {
              err(
                errors,
                "TOO_MANY_REFS",
                ppath + ".refs",
                "refs exceeds " + LIMITS.max_refs + " items"
              );
            } else if (opValid) {
              var arity = OPERATIONS[op].arity;
              var count = rawRefs.length;
              if (count < arity[0] || count > arity[1]) {
                var msg;
                if (arity[0] === arity[1]) {
                  msg = "op " + op + " requires " + arity[0] + " refs, got " + count;
                } else {
                  msg = "op " + op + " requires " + arity[0] + ".." + arity[1] + " refs, got " + count;
                }
                err(errors, "INVALID_REFS", ppath + ".refs", msg);
              } else if (
                OPERATIONS[op].distinct_refs &&
                count === 2 &&
                isString(rawRefs[0]) &&
                isString(rawRefs[1]) &&
                rawRefs[0] === rawRefs[1]
              ) {
                err(errors, "INVALID_REFS", ppath + ".refs", "swap requires two distinct events");
              }
            }
            for (var j = 0; j < rawRefs.length; j++) {
              var ref = rawRefs[j];
              var rpath = ppath + ".refs[" + j + "]";
              if (!isString(ref)) {
                err(errors, "INVALID_TYPE", rpath, "ref must be a string");
                continue;
              }
              if (has(seen, ref)) {
                if (opValid) {
                  var targetOp = OPERATIONS[op].ref_op;
                  if (targetOp !== null && seen[ref] !== null && seen[ref] !== targetOp) {
                    err(
                      errors,
                      "INVALID_REFS",
                      rpath,
                      op + " ref must target " + targetOp + ", got " + seen[ref]
                    );
                  }
                }
              } else if (requireComplete) {
                if (allIds[ref]) {
                  err(errors, "FORWARD_REF", rpath, "forward reference: " + ref);
                } else {
                  err(errors, "UNKNOWN_REF", rpath, "unknown part: " + ref);
                }
              } else {
                pendingRefs.push({ part: partId, index: i, ref: ref });
              }
            }
          }
        }

        var sourcesValue = [];
        if (has(part, "sources")) {
          var rawSources = part.sources;
          if (!isArray(rawSources)) {
            err(errors, "INVALID_TYPE", ppath + ".sources", "sources must be an array");
          } else {
            sourcesValue = rawSources;
            if (rawSources.length > LIMITS.max_sources) {
              err(
                errors,
                "TOO_MANY_SOURCES",
                ppath + ".sources",
                "sources exceeds " + LIMITS.max_sources + " items"
              );
            }
            for (var k = 0; k < rawSources.length; k++) {
              var src = rawSources[k];
              var spath = ppath + ".sources[" + k + "]";
              if (!isString(src)) {
                err(errors, "INVALID_TYPE", spath, "source must be a string");
              } else if (sourceSet !== null && !sourceSet[src]) {
                err(errors, "UNRESOLVED_SOURCE", spath, "unknown source: " + src);
              }
            }
          }
        }

        if (opValid && op === "event" && effectValue === "put_observed" && !seenObserve) {
          err(errors, "MISSING_COPY", ppath + ".effect", "put_observed requires an earlier observe");
        }

        if (partId !== null) {
          seen[partId] = opValid ? op : null;
        }
        if (opValid && op === "event" && effectValue === "observe") {
          seenObserve = true;
        }

        normalizedParts.push({
          id: has(part, "id") ? part.id : null,
          op: has(part, "op") ? part.op : null,
          effect: effectValue,
          label: labelValue,
          refs: refsValue.slice(),
          sources: sourcesValue.slice()
        });
      }

      checkMatrixOwnership(parts, errors, requireComplete);
    }

    var ok = errors.length === 0;
    if (!ok) {
      return {
        ok: false,
        errors: errors,
        plan: null,
        complete: false,
        pending_refs: pendingRefs
      };
    }

    var normalized = {};
    var headerFields = ["v", "mode", "answer", "anchor", "basis"];
    for (var h = 0; h < headerFields.length; h++) {
      if (has(plan, headerFields[h])) {
        normalized[headerFields[h]] = plan[headerFields[h]];
      }
    }
    if (partsPresent) {
      normalized.parts = normalizedParts;
    }
    var complete = true;
    for (var q = 0; q < PLAN_REQUIRED.length; q++) {
      if (!has(plan, PLAN_REQUIRED[q])) {
        complete = false;
        break;
      }
    }
    return {
      ok: true,
      errors: errors,
      plan: normalized,
      complete: complete,
      pending_refs: pendingRefs
    };
  }

  function validatePlan(plan, sourceIds, verifiedCrop) {
    return validatePlanInternal(plan, sourceIds, verifiedCrop, true);
  }

  function validatePrefix(partial, sourceIds, verifiedCrop) {
    return validatePlanInternal(partial, sourceIds, verifiedCrop, false);
  }

  function validateSceneUpdate(update, sourceIds, verifiedCrop) {
    var errors = [];
    if (!isObject(update)) {
      err(errors, "INVALID_ROOT", "$", "scene update must be an object");
      return { ok: false, errors: errors, update: null };
    }

    var extras = extraKeys(update, UPDATE_KEYS);
    for (var e = 0; e < extras.length; e++) {
      err(errors, "EXTRA_FIELD", String(extras[e]), "unknown field: " + extras[e]);
    }
    for (var m = 0; m < UPDATE_KEYS.length; m++) {
      if (!has(update, UPDATE_KEYS[m])) {
        err(errors, "MISSING_FIELD", UPDATE_KEYS[m], "missing field: " + UPDATE_KEYS[m]);
      }
    }

    if (has(update, "v")) {
      if (!isNumber(update.v) || Number(update.v) !== 1.0) {
        err(errors, "INVALID_VERSION", "v", "v must be 1");
      }
    }

    var idFields = ["request_id", "scene_id"];
    for (var f = 0; f < idFields.length; f++) {
      var field = idFields[f];
      if (has(update, field)) {
        var value = update[field];
        if (!isString(value)) {
          err(errors, "INVALID_TYPE", field, field + " must be a string");
        } else if (cpLen(value) === 0 || cpLen(value) > LIMITS["max_" + field]) {
          err(
            errors,
            "INVALID_VALUE",
            field,
            field + " must be a non-empty string up to " + LIMITS["max_" + field] + " characters"
          );
        }
      }
    }

    if (has(update, "rev")) {
      var rev = update.rev;
      if (!isNumber(rev)) {
        err(errors, "INVALID_TYPE", "rev", "rev must be a number");
      } else if (!isIntegerNumber(rev) || Number(rev) < 1.0) {
        err(errors, "INVALID_VALUE", "rev", "rev must be a positive integer");
      }
    }

    var finalValue = false;
    if (has(update, "final")) {
      if (typeof update.final !== "boolean") {
        err(errors, "INVALID_TYPE", "final", "final must be a boolean");
      } else {
        finalValue = update.final;
      }
    }

    var normalizedPlan = null;
    if (has(update, "plan")) {
      var result = validatePlanInternal(update.plan, sourceIds, verifiedCrop, finalValue === true);
      for (var pe = 0; pe < result.errors.length; pe++) {
        var item = result.errors[pe];
        var path = item.path === "$" ? "plan" : "plan." + item.path;
        err(errors, item.code, path, item.message);
      }
      if (result.ok) {
        normalizedPlan = result.plan;
      }
    }

    var normalizedVariants = [];
    if (has(update, "variants")) {
      var variants = update.variants;
      if (!isArray(variants)) {
        err(errors, "INVALID_TYPE", "variants", "variants must be an array");
      } else {
        if (variants.length > LIMITS.max_variants) {
          err(
            errors,
            "TOO_MANY_VARIANTS",
            "variants",
            "variants exceeds " + LIMITS.max_variants + " items"
          );
        }
        for (var i = 0; i < variants.length; i++) {
          var variant = variants[i];
          var vpath = "variants[" + i + "]";
          if (!isObject(variant)) {
            err(errors, "INVALID_TYPE", vpath, "variant must be an object");
            continue;
          }
          var vextras = extraKeys(variant, VARIANT_KEYS);
          for (var ve = 0; ve < vextras.length; ve++) {
            err(
              errors,
              "EXTRA_FIELD",
              vpath + "." + String(vextras[ve]),
              "unknown field: " + vextras[ve]
            );
          }
          for (var vm = 0; vm < VARIANT_KEYS.length; vm++) {
            if (!has(variant, VARIANT_KEYS[vm])) {
              err(
                errors,
                "MISSING_FIELD",
                vpath + "." + VARIANT_KEYS[vm],
                "missing field: " + VARIANT_KEYS[vm]
              );
            }
          }
          if (has(variant, "layout")) {
            var layout = variant.layout;
            if (!isString(layout)) {
              err(errors, "INVALID_TYPE", vpath + ".layout", "layout must be a string");
            } else if (cpLen(layout) === 0 || cpLen(layout) > LIMITS.max_layout) {
              err(
                errors,
                "INVALID_VALUE",
                vpath + ".layout",
                "layout must be a non-empty string up to " + LIMITS.max_layout + " characters"
              );
            }
          }
          var dimFields = ["width", "height"];
          for (var df = 0; df < dimFields.length; df++) {
            var dfield = dimFields[df];
            if (has(variant, dfield)) {
              var dvalue = variant[dfield];
              if (!isNumber(dvalue)) {
                err(errors, "INVALID_TYPE", vpath + "." + dfield, dfield + " must be a number");
              } else if (dvalue <= 0.0) {
                err(
                  errors,
                  "INVALID_VALUE",
                  vpath + "." + dfield,
                  dfield + " must be a positive finite number"
                );
              }
            }
          }
          if (has(variant, "svg")) {
            var svg = variant.svg;
            if (!isString(svg)) {
              err(errors, "INVALID_TYPE", vpath + ".svg", "svg must be a string");
            } else if (cpLen(svg) === 0) {
              err(errors, "INVALID_VALUE", vpath + ".svg", "svg must not be empty");
            } else if (cpLen(svg) > LIMITS.max_svg) {
              err(
                errors,
                "SVG_TOO_LARGE",
                vpath + ".svg",
                "svg exceeds " + LIMITS.max_svg + " characters"
              );
            }
          }
          normalizedVariants.push({
            layout: has(variant, "layout") ? variant.layout : undefined,
            width: has(variant, "width") ? variant.width : undefined,
            height: has(variant, "height") ? variant.height : undefined,
            svg: has(variant, "svg") ? variant.svg : undefined
          });
        }
      }
    }

    var ok = errors.length === 0;
    if (!ok) {
      return { ok: false, errors: errors, update: null };
    }
    var normalized = {
      v: update.v,
      request_id: update.request_id,
      scene_id: update.scene_id,
      rev: update.rev,
      final: update.final,
      plan: normalizedPlan,
      variants: normalizedVariants
    };
    return { ok: true, errors: errors, update: normalized };
  }

  return {
    VERSION: VERSION,
    LIMITS: LIMITS,
    MODES: MODES,
    BASES: BASES,
    EFFECTS: EFFECTS,
    EVENT_EFFECTS: EVENT_EFFECTS,
    ERROR_CODES: ERROR_CODES,
    OPERATIONS: OPERATIONS,
    OP_REGISTRY: OP_REGISTRY,
    validateSourceBlocks: validateSourceBlocks,
    validate_source_blocks: validateSourceBlocks,
    cropToScreen: cropToScreen,
    crop_to_screen: cropToScreen,
    validatePlan: validatePlan,
    validate_plan: validatePlan,
    validatePrefix: validatePrefix,
    validate_prefix: validatePrefix,
    validateSceneUpdate: validateSceneUpdate,
    validate_scene_update: validateSceneUpdate
  };
});
