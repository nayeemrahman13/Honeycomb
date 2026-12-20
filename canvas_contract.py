"""Versioned contract for Honeycomb Intelligent Canvas (v1).

Shared validation rules for source blocks, teaching plans, streamed plan
prefixes, and scene_update envelopes. The JavaScript twin lives in
canvas_contract.js and MUST implement identical rules, error codes, and
messages. Python standard library only.

Matrix row-group ownership (v1)
-------------------------------
A ``matrix`` part OWNS the interactive row group. Its ordered ``refs`` are
node labels used for both axes. ``mask`` and matrix-labelled ``select``
parts are annotations OF an owning matrix, grouped by the established
convention: an annotation belongs to the first matrix (in part order)
whose ref list contains every one of its refs.

* ``mask`` is always a matrix annotation: every ref must be a label of one
  matrix. A mask with no owning matrix is an orphan and complete plans are
  rejected with ``INVALID_REFS``.
* ``select`` whose refs all label one matrix is that matrix's row
  annotation (the matrix owns the row group). A ``select`` that references
  no matrix labels at all is a standalone highlight of the referenced
  nodes and needs no matrix. A ``select`` that only partially overlaps
  matrix labels is ambiguous and rejected with ``INVALID_REFS``.
* Prefix validation (``validate_prefix`` and non-final scene updates)
  defers the ownership check: the owning matrix may stream after its
  annotations, so an unowned mask/select is accepted in a prefix and only
  rejected by ``validate_plan`` / final scene updates.

Public API
----------
VERSION, LIMITS, MODES, BASES, EFFECTS, EVENT_EFFECTS, ERROR_CODES,
OPERATIONS (alias OP_REGISTRY)
validate_source_blocks(blocks) -> dict
crop_to_screen(crop, local) -> dict
validate_plan(plan, source_ids=None, verified_crop=False) -> dict
validate_prefix(partial, source_ids=None, verified_crop=False) -> dict
validate_scene_update(update, source_ids=None, verified_crop=False) -> dict
"""

import math
import re

VERSION = 1

LIMITS = {
    "max_parts": 24,
    "max_answer": 160,
    "max_label": 48,
    "max_refs": 8,
    "max_sources": 8,
    "max_id": 32,
    "max_source_id": 64,
    "max_source_blocks": 512,
    "max_request_id": 128,
    "max_scene_id": 128,
    "max_layout": 32,
    "max_variants": 8,
    "max_svg": 200000,
}

MODES = ["quiet", "mark", "answer", "scene"]
BASES = ["source", "inference", "illustration"]
EVENT_EFFECTS = ["none", "observe", "clear", "put_observed", "put_new"]
EFFECTS = ["none", "observe", "clear", "put_observed", "put_new"]

# Operation registry: arity [min, max], ref_op target operation (or None),
# distinct_refs, allowed effects.
OPERATIONS = {
    "lane": {"arity": [0, 0], "ref_op": None, "distinct_refs": False, "effects": ["none"]},
    "event": {"arity": [1, 1], "ref_op": "lane", "distinct_refs": False, "effects": list(EVENT_EFFECTS)},
    "stepper": {"arity": [1, 8], "ref_op": "event", "distinct_refs": False, "effects": ["none"]},
    "swap": {"arity": [2, 2], "ref_op": "event", "distinct_refs": True, "effects": ["none"]},
    "node": {"arity": [0, 0], "ref_op": None, "distinct_refs": False, "effects": ["none"]},
    "edge": {"arity": [2, 2], "ref_op": "node", "distinct_refs": False, "effects": ["none"]},
    "matrix": {"arity": [1, 8], "ref_op": "node", "distinct_refs": False, "effects": ["none"]},
    "mask": {"arity": [1, 8], "ref_op": "node", "distinct_refs": False, "effects": ["none"]},
    "select": {"arity": [1, 8], "ref_op": "node", "distinct_refs": False, "effects": ["none"]},
}
OP_REGISTRY = OPERATIONS

ERROR_CODES = [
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
    "UNRESOLVED_SOURCE",
]

_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")
_PLAN_KEYS = ["v", "mode", "answer", "anchor", "basis", "parts"]
_PLAN_REQUIRED = ["v", "mode", "answer", "anchor", "basis", "parts"]
_PART_KEYS = ["id", "op", "effect", "label", "refs", "sources"]
_BLOCK_KEYS = ["id", "text", "x", "y", "w", "h"]
_UPDATE_KEYS = ["v", "request_id", "scene_id", "rev", "final", "plan", "variants"]
_VARIANT_KEYS = ["layout", "width", "height", "svg"]


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_integer_number(value):
    return _is_number(value) and float(value).is_integer()


def _is_string(value):
    return isinstance(value, str)


def _len(text):
    return len(text)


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
    """Convert a crop-local normalized box to display-normalized screen coords.

    screen.x = crop.x + local.x * crop.w
    screen.y = crop.y + local.y * crop.h
    screen.w = local.w * crop.w
    screen.h = local.h * crop.h
    """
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
    errors = []
    if not _is_array(blocks):
        _err(errors, "INVALID_ROOT", "$", "source blocks must be an array")
        return {"ok": False, "errors": errors, "blocks": None}
    if len(blocks) > LIMITS["max_source_blocks"]:
        _err(
            errors,
            "INVALID_VALUE",
            "$",
            "source blocks exceeds %d items" % LIMITS["max_source_blocks"],
        )
    normalized = []
    seen_ids = set()
    for i, block in enumerate(blocks):
        path = "blocks[%d]" % i
        if not _is_object(block):
            _err(errors, "INVALID_TYPE", path, "source block must be an object")
            continue
        for key in sorted(k for k in block.keys() if k not in _BLOCK_KEYS):
            _err(errors, "EXTRA_FIELD", path + "." + str(key), "unknown field: %s" % key)
        for field in _BLOCK_KEYS:
            if field not in block:
                _err(errors, "MISSING_FIELD", path + "." + field, "missing field: %s" % field)

        block_id = block.get("id")
        id_ok = False
        if "id" in block:
            if not _is_string(block_id):
                _err(errors, "INVALID_TYPE", path + ".id", "id must be a string")
            elif (
                _len(block_id) == 0
                or _len(block_id) > LIMITS["max_source_id"]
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
            elif _len(text) == 0:
                _err(errors, "INVALID_VALUE", path + ".text", "text must not be empty")

        geom_ok = True
        for field in ("x", "y", "w", "h"):
            if field not in block:
                geom_ok = False
                continue
            value = block[field]
            if not _is_number(value):
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    _err(errors, "INVALID_VALUE", path + "." + field, "%s must be finite" % field)
                else:
                    _err(errors, "INVALID_TYPE", path + "." + field, "%s must be a number" % field)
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
                normalized.append(
                    {
                        "id": block_id,
                        "text": block["text"],
                        "x": x1,
                        "y": y1,
                        "w": w,
                        "h": h,
                    }
                )
    ok = len(errors) == 0
    return {"ok": ok, "errors": errors, "blocks": normalized if ok else None}


def _string_ref_list(value):
    return _is_array(value) and len(value) > 0 and all(_is_string(r) for r in value)


def _check_matrix_ownership(parts, errors, require_complete):
    """Enforce matrix row-group ownership for mask/select annotations.

    A ``matrix`` owns the interactive row group; its refs are the ordered
    node labels on both axes. A ``mask`` must have an owning matrix (every
    ref labels one matrix). A ``select`` is either a row annotation of one
    matrix (all refs label it) or a standalone highlight (no ref labels any
    matrix); partial overlap is ambiguous and rejected. Ownership is
    resolved to the first matrix (in part order) whose refs contain every
    ref of the annotation. When ``require_complete`` is False (streamed
    prefixes), an unowned annotation is accepted because its owning matrix
    may stream later; the final plan validation rejects true orphans.
    """
    matrix_labels = []  # (matrix id, label set) in part order
    label_union = set()
    for part in parts:
        if not _is_object(part) or part.get("op") != "matrix":
            continue
        refs = part.get("refs")
        if _string_ref_list(refs):
            refset = set(refs)
            matrix_labels.append((part.get("id"), refset))
            label_union.update(refset)
    for i, part in enumerate(parts):
        if not _is_object(part):
            continue
        op = part.get("op")
        if op not in ("mask", "select"):
            continue
        refs = part.get("refs")
        if not _string_ref_list(refs):
            continue  # arity/type errors are already reported above
        refset = set(refs)
        owner = None
        for matrix_id, matrix_refset in matrix_labels:
            if refset <= matrix_refset:
                owner = matrix_id
                break
        if owner is not None:
            continue
        if op == "mask":
            if require_complete:
                _err(
                    errors,
                    "INVALID_REFS",
                    "parts[%d].refs" % i,
                    "mask %s must belong to a matrix: refs must label its rows and columns"
                    % part.get("id"),
                )
        elif refset & label_union:
            # Select partially overlaps matrix labels: neither a clean row
            # annotation nor a clean standalone highlight.
            if require_complete:
                _err(
                    errors,
                    "INVALID_REFS",
                    "parts[%d].refs" % i,
                    "select %s partially overlaps matrix labels: refs must all label one matrix or none"
                    % part.get("id"),
                )


def _validate_plan(plan, source_ids=None, verified_crop=False, require_complete=False):
    errors = []
    pending_refs = []
    if not _is_object(plan):
        _err(errors, "INVALID_ROOT", "$", "plan must be an object")
        return {
            "ok": False,
            "errors": errors,
            "plan": None,
            "complete": False,
            "pending_refs": pending_refs,
        }

    source_set = None if source_ids is None else set(source_ids)
    keys = list(plan.keys())

    for key in sorted(k for k in keys if k not in _PLAN_KEYS):
        _err(errors, "EXTRA_FIELD", str(key), "unknown field: %s" % key)

    for field in _PLAN_REQUIRED:
        if field not in plan and require_complete:
            _err(errors, "MISSING_FIELD", field, "missing field: %s" % field)

    mode_valid = False
    mode = None
    if "mode" in plan:
        if not _is_string(plan["mode"]):
            _err(errors, "INVALID_TYPE", "mode", "mode must be a string")
        elif plan["mode"] not in MODES:
            _err(errors, "INVALID_VALUE", "mode", "mode must be one of quiet, mark, answer, scene")
        else:
            mode_valid = True
            mode = plan["mode"]

    if "v" in plan:
        if not _is_number(plan["v"]) or float(plan["v"]) != 1.0:
            _err(errors, "INVALID_VERSION", "v", "v must be 1")

    answer_value = None
    if "answer" in plan:
        answer = plan["answer"]
        if not _is_string(answer):
            _err(errors, "INVALID_TYPE", "answer", "answer must be a string")
        else:
            answer_value = answer
            if _len(answer) > LIMITS["max_answer"]:
                _err(
                    errors,
                    "ANSWER_TOO_LONG",
                    "answer",
                    "answer exceeds %d characters" % LIMITS["max_answer"],
                )
            elif mode_valid and mode in ("answer", "scene") and answer.strip() == "":
                _err(errors, "INVALID_VALUE", "answer", "answer is required for mode %s" % mode)

    if "basis" in plan:
        if not _is_string(plan["basis"]):
            _err(errors, "INVALID_TYPE", "basis", "basis must be a string")
        elif plan["basis"] not in BASES:
            _err(errors, "INVALID_VALUE", "basis", "basis must be one of source, inference, illustration")

    if "anchor" in plan:
        anchor = plan["anchor"]
        if not _is_string(anchor):
            _err(errors, "INVALID_TYPE", "anchor", "anchor must be a string")
        else:
            if anchor == "":
                if mode_valid and mode in ("mark", "scene"):
                    _err(errors, "ANCHOR_REQUIRED", "anchor", "anchor is required for mode %s" % mode)
            elif anchor == "selection":
                if not verified_crop:
                    _err(
                        errors,
                        "ANCHOR_NOT_VERIFIED",
                        "anchor",
                        'anchor "selection" requires a verified crop',
                    )
            else:
                if source_set is not None and anchor not in source_set:
                    _err(errors, "UNRESOLVED_SOURCE", "anchor", "unknown source: %s" % anchor)

    parts_present = "parts" in plan
    parts = plan.get("parts") if parts_present else None
    parts_is_list = False
    if parts_present:
        if not _is_array(parts):
            _err(errors, "INVALID_TYPE", "parts", "parts must be an array")
        else:
            parts_is_list = True
            if len(parts) > LIMITS["max_parts"]:
                _err(
                    errors,
                    "TOO_MANY_PARTS",
                    "parts",
                    "parts exceeds %d items" % LIMITS["max_parts"],
                )
            if mode_valid and mode != "scene" and len(parts) > 0:
                _err(errors, "PARTS_NOT_ALLOWED", "parts", "parts are only allowed in scene mode")

    normalized_parts = []
    if parts_is_list:
        all_ids = set()
        if require_complete:
            for part in parts:
                if _is_object(part):
                    pid = part.get("id")
                    if _is_string(pid) and _ID_RE.fullmatch(pid):
                        all_ids.add(pid)
        seen = {}
        seen_observe = False
        for i, part in enumerate(parts):
            ppath = "parts[%d]" % i
            if not _is_object(part):
                _err(errors, "INVALID_TYPE", ppath, "part must be an object")
                continue
            for key in sorted(k for k in part.keys() if k not in _PART_KEYS):
                _err(errors, "EXTRA_FIELD", ppath + "." + str(key), "unknown field: %s" % key)

            part_id = None
            if "id" not in part:
                _err(errors, "MISSING_FIELD", ppath + ".id", "missing field: id")
            else:
                raw_id = part["id"]
                if not _is_string(raw_id):
                    _err(errors, "INVALID_TYPE", ppath + ".id", "id must be a string")
                elif not _ID_RE.fullmatch(raw_id):
                    _err(errors, "INVALID_ID", ppath + ".id", "invalid id: %s" % raw_id)
                elif raw_id in seen:
                    _err(errors, "DUPLICATE_ID", ppath + ".id", "duplicate id: %s" % raw_id)
                else:
                    part_id = raw_id

            op_valid = False
            op = None
            if "op" not in part:
                _err(errors, "MISSING_FIELD", ppath + ".op", "missing field: op")
            else:
                raw_op = part["op"]
                if not _is_string(raw_op):
                    _err(errors, "INVALID_TYPE", ppath + ".op", "op must be a string")
                elif raw_op not in OPERATIONS:
                    _err(errors, "UNKNOWN_OP", ppath + ".op", "unknown op: %s" % raw_op)
                else:
                    op_valid = True
                    op = raw_op

            effect_value = "none"
            if "effect" in part:
                raw_effect = part["effect"]
                if not _is_string(raw_effect):
                    _err(errors, "INVALID_TYPE", ppath + ".effect", "effect must be a string")
                    effect_value = None
                else:
                    effect_value = raw_effect
                    if op_valid:
                        if raw_effect not in OPERATIONS[op]["effects"]:
                            if op == "event":
                                _err(
                                    errors,
                                    "INVALID_EFFECT",
                                    ppath + ".effect",
                                    "unknown event effect: %s" % raw_effect,
                                )
                            else:
                                _err(
                                    errors,
                                    "INVALID_EFFECT",
                                    ppath + ".effect",
                                    'effect must be "none" for op %s' % op,
                                )

            label_value = ""
            if "label" in part:
                raw_label = part["label"]
                if not _is_string(raw_label):
                    _err(errors, "INVALID_TYPE", ppath + ".label", "label must be a string")
                else:
                    label_value = raw_label
                    if _len(raw_label) > LIMITS["max_label"]:
                        _err(
                            errors,
                            "LABEL_TOO_LONG",
                            ppath + ".label",
                            "label exceeds %d characters" % LIMITS["max_label"],
                        )

            refs_value = []
            refs_is_list = False
            if "refs" in part:
                raw_refs = part["refs"]
                if not _is_array(raw_refs):
                    _err(errors, "INVALID_TYPE", ppath + ".refs", "refs must be an array")
                else:
                    refs_is_list = True
                    refs_value = raw_refs
                    if len(raw_refs) > LIMITS["max_refs"]:
                        _err(
                            errors,
                            "TOO_MANY_REFS",
                            ppath + ".refs",
                            "refs exceeds %d items" % LIMITS["max_refs"],
                        )
                    elif op_valid:
                        arity = OPERATIONS[op]["arity"]
                        count = len(raw_refs)
                        if count < arity[0] or count > arity[1]:
                            if arity[0] == arity[1]:
                                msg = "op %s requires %d refs, got %d" % (op, arity[0], count)
                            else:
                                msg = "op %s requires %d..%d refs, got %d" % (
                                    op,
                                    arity[0],
                                    arity[1],
                                    count,
                                )
                            _err(errors, "INVALID_REFS", ppath + ".refs", msg)
                        elif (
                            OPERATIONS[op]["distinct_refs"]
                            and count == 2
                            and _is_string(raw_refs[0])
                            and _is_string(raw_refs[1])
                            and raw_refs[0] == raw_refs[1]
                        ):
                            _err(
                                errors,
                                "INVALID_REFS",
                                ppath + ".refs",
                                "swap requires two distinct events",
                            )
                    for j, ref in enumerate(raw_refs):
                        rpath = "%s.refs[%d]" % (ppath, j)
                        if not _is_string(ref):
                            _err(errors, "INVALID_TYPE", rpath, "ref must be a string")
                            continue
                        if ref in seen:
                            if op_valid:
                                target_op = OPERATIONS[op]["ref_op"]
                                if target_op is not None and seen[ref] is not None and seen[ref] != target_op:
                                    _err(
                                        errors,
                                        "INVALID_REFS",
                                        rpath,
                                        "%s ref must target %s, got %s" % (op, target_op, seen[ref]),
                                    )
                        else:
                            if require_complete:
                                if ref in all_ids:
                                    _err(errors, "FORWARD_REF", rpath, "forward reference: %s" % ref)
                                else:
                                    _err(errors, "UNKNOWN_REF", rpath, "unknown part: %s" % ref)
                            else:
                                pending_refs.append({"part": part_id, "index": i, "ref": ref})

            sources_value = []
            if "sources" in part:
                raw_sources = part["sources"]
                if not _is_array(raw_sources):
                    _err(errors, "INVALID_TYPE", ppath + ".sources", "sources must be an array")
                else:
                    sources_value = raw_sources
                    if len(raw_sources) > LIMITS["max_sources"]:
                        _err(
                            errors,
                            "TOO_MANY_SOURCES",
                            ppath + ".sources",
                            "sources exceeds %d items" % LIMITS["max_sources"],
                        )
                    for j, src in enumerate(raw_sources):
                        spath = "%s.sources[%d]" % (ppath, j)
                        if not _is_string(src):
                            _err(errors, "INVALID_TYPE", spath, "source must be a string")
                        elif source_set is not None and src not in source_set:
                            _err(errors, "UNRESOLVED_SOURCE", spath, "unknown source: %s" % src)

            if op_valid and op == "event" and effect_value == "put_observed" and not seen_observe:
                _err(
                    errors,
                    "MISSING_COPY",
                    ppath + ".effect",
                    "put_observed requires an earlier observe",
                )

            if part_id is not None:
                seen[part_id] = op if op_valid else None
            if op_valid and op == "event" and effect_value == "observe":
                seen_observe = True

            normalized_parts.append(
                {
                    "id": part.get("id"),
                    "op": part.get("op"),
                    "effect": effect_value,
                    "label": label_value,
                    "refs": list(refs_value),
                    "sources": list(sources_value),
                }
            )

        _check_matrix_ownership(parts, errors, require_complete=require_complete)

    ok = len(errors) == 0
    if not ok:
        return {
            "ok": False,
            "errors": errors,
            "plan": None,
            "complete": False,
            "pending_refs": pending_refs,
        }

    normalized = {}
    for field in ("v", "mode", "answer", "anchor", "basis"):
        if field in plan:
            normalized[field] = plan[field]
    if parts_present:
        normalized["parts"] = normalized_parts
    complete = all(field in plan for field in _PLAN_REQUIRED)
    return {
        "ok": True,
        "errors": errors,
        "plan": normalized,
        "complete": complete,
        "pending_refs": pending_refs,
    }


def validate_plan(plan, source_ids=None, verified_crop=False):
    """Validate a complete teaching plan. Returns {ok, errors, plan, complete, pending_refs}."""
    return _validate_plan(plan, source_ids=source_ids, verified_crop=verified_crop, require_complete=True)


def validate_prefix(partial, source_ids=None, verified_crop=False):
    """Validate a streamed plan prefix. Completed fields and parts are checked;
    references to parts that may arrive later are reported in pending_refs.
    Matrix-ownership of mask/select annotations is deferred for the same
    reason: the owning matrix may stream after its annotations, so only
    validate_plan (and final scene updates) reject orphan annotations."""
    return _validate_plan(partial, source_ids=source_ids, verified_crop=verified_crop, require_complete=False)


def validate_scene_update(update, source_ids=None, verified_crop=False):
    errors = []
    if not _is_object(update):
        _err(errors, "INVALID_ROOT", "$", "scene update must be an object")
        return {"ok": False, "errors": errors, "update": None}

    for key in sorted(k for k in update.keys() if k not in _UPDATE_KEYS):
        _err(errors, "EXTRA_FIELD", str(key), "unknown field: %s" % key)
    for field in _UPDATE_KEYS:
        if field not in update:
            _err(errors, "MISSING_FIELD", field, "missing field: %s" % field)

    if "v" in update:
        if not _is_number(update["v"]) or float(update["v"]) != 1.0:
            _err(errors, "INVALID_VERSION", "v", "v must be 1")

    for field in ("request_id", "scene_id"):
        if field in update:
            value = update[field]
            if not _is_string(value):
                _err(errors, "INVALID_TYPE", field, "%s must be a string" % field)
            elif _len(value) == 0 or _len(value) > LIMITS["max_" + field]:
                _err(
                    errors,
                    "INVALID_VALUE",
                    field,
                    "%s must be a non-empty string up to %d characters"
                    % (field, LIMITS["max_" + field]),
                )

    if "rev" in update:
        rev = update["rev"]
        if not _is_number(rev):
            _err(errors, "INVALID_TYPE", "rev", "rev must be a number")
        elif not _is_integer_number(rev) or float(rev) < 1.0:
            _err(errors, "INVALID_VALUE", "rev", "rev must be a positive integer")

    final_valid = False
    final_value = False
    if "final" in update:
        if not isinstance(update["final"], bool):
            _err(errors, "INVALID_TYPE", "final", "final must be a boolean")
        else:
            final_valid = True
            final_value = update["final"]

    normalized_plan = None
    if "plan" in update:
        result = _validate_plan(
            update["plan"],
            source_ids=source_ids,
            verified_crop=verified_crop,
            require_complete=(final_value is True),
        )
        for item in result["errors"]:
            path = "plan" if item["path"] == "$" else "plan." + item["path"]
            _err(errors, item["code"], path, item["message"])
        if result["ok"]:
            normalized_plan = result["plan"]

    normalized_variants = []
    if "variants" in update:
        variants = update["variants"]
        if not _is_array(variants):
            _err(errors, "INVALID_TYPE", "variants", "variants must be an array")
        else:
            if len(variants) > LIMITS["max_variants"]:
                _err(
                    errors,
                    "TOO_MANY_VARIANTS",
                    "variants",
                    "variants exceeds %d items" % LIMITS["max_variants"],
                )
            for i, variant in enumerate(variants):
                vpath = "variants[%d]" % i
                if not _is_object(variant):
                    _err(errors, "INVALID_TYPE", vpath, "variant must be an object")
                    continue
                for key in sorted(k for k in variant.keys() if k not in _VARIANT_KEYS):
                    _err(errors, "EXTRA_FIELD", vpath + "." + str(key), "unknown field: %s" % key)
                for field in _VARIANT_KEYS:
                    if field not in variant:
                        _err(errors, "MISSING_FIELD", vpath + "." + field, "missing field: %s" % field)
                if "layout" in variant:
                    layout = variant["layout"]
                    if not _is_string(layout):
                        _err(errors, "INVALID_TYPE", vpath + ".layout", "layout must be a string")
                    elif _len(layout) == 0 or _len(layout) > LIMITS["max_layout"]:
                        _err(
                            errors,
                            "INVALID_VALUE",
                            vpath + ".layout",
                            "layout must be a non-empty string up to %d characters" % LIMITS["max_layout"],
                        )
                for field in ("width", "height"):
                    if field in variant:
                        value = variant[field]
                        if not _is_number(value):
                            _err(errors, "INVALID_TYPE", vpath + "." + field, "%s must be a number" % field)
                        elif value <= 0.0:
                            _err(
                                errors,
                                "INVALID_VALUE",
                                vpath + "." + field,
                                "%s must be a positive finite number" % field,
                            )
                if "svg" in variant:
                    svg = variant["svg"]
                    if not _is_string(svg):
                        _err(errors, "INVALID_TYPE", vpath + ".svg", "svg must be a string")
                    elif _len(svg) == 0:
                        _err(errors, "INVALID_VALUE", vpath + ".svg", "svg must not be empty")
                    elif _len(svg) > LIMITS["max_svg"]:
                        _err(
                            errors,
                            "SVG_TOO_LARGE",
                            vpath + ".svg",
                            "svg exceeds %d characters" % LIMITS["max_svg"],
                        )
                normalized_variants.append(
                    {
                        "layout": variant.get("layout"),
                        "width": variant.get("width"),
                        "height": variant.get("height"),
                        "svg": variant.get("svg"),
                    }
                )

    ok = len(errors) == 0
    if not ok:
        return {"ok": False, "errors": errors, "update": None}
    normalized = {
        "v": update["v"],
        "request_id": update["request_id"],
        "scene_id": update["scene_id"],
        "rev": update["rev"],
        "final": update["final"],
        "plan": normalized_plan,
        "variants": normalized_variants,
    }
    return {"ok": True, "errors": errors, "update": normalized}
