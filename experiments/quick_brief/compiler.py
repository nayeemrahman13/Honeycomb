"""Experiment J: compile a compact quick-brief record into one v2 beat.

The quick_brief prompt (experiments/quick_brief/prompt.txt) asks a model for
a single one-pass record::

    {"say": "<=140 chars", "basis": "source|background|interpretation",
     "show": ["form", ...]}

``compile_brief(record, ctx)`` maps that onto *existing* v2 elements only —
sequence, storyboard, stage, node/link, equation, partition, plot (via
lesson_wave) and artwork (via lesson_cutaway) — and returns a complete
one-beat v2 lesson that passes ``lesson_contract.validate_lesson`` against
the ctx's own source ids, or raises ``ValueError``. Deterministic and
offline; no production file is touched by this experiment.

Rules carried in code:

- ``plain``/``ask`` never repeat the say sentence visually: it lives in the
  caption (and, except for ``ask``, in a claim); the one element is a
  provenance note beside the caption.
- ``bars`` becomes a zero-baseline horizontal stage comparison: one shared
  left edge, a unit label, a zero line and a value label per bar — legible
  when the runtime scales the 360-unit stage down to a 320 px panel.
- ``split`` offers only legal implicit group choices (every divisor of the
  item count) and opens at the record's group count.
- ``waves`` delegates to ``lesson_wave.build_wave_superposition_lesson``
  (exact math; a caption that describes the plots and control, and an
  aha/note gated at the slider's half-turn state) with excess pedagogy
  trimmed;
  ``cutaway`` delegates to ``lesson_cutaway.build_cutaway_lesson`` and never
  overrides its source/landmark checks — a builder abstention is a
  ``ValueError`` here too, and the builder's focus wins over the record's.
- basis "source" always cites ctx source ids; nothing else from the ctx
  (question, prior, session, flags) ever reaches the lesson.
"""

import math

import lesson_contract
import lesson_planner as lp
import lesson_wave

FORMS = ("plain", "order", "contrast", "bars", "link", "equation",
         "split", "waves", "cutaway", "ask")
BRIEF_BASES = ("source", "background", "interpretation")
MAX_SAY, MAX_LABEL, MAX_DETAIL, MAX_EQUATION = 140, 20, 65, 72

_BASIS_NOTES = {
    "source": "Grounded in the selected source text.",
    "background": "Background knowledge, outside the selection.",
    "interpretation": "One reading of the selection, not a quoted fact.",
    "ask": "No drawing yet: the selection is missing the needed context.",
}

# Stage geometry for the bars comparison (artboard units; the runtime scales
# the whole stage to the panel, so these also fix the 320 px proportions).
_SW, _ZERO_X, _TOP, _ROW_H, _BAR_H = 360.0, 64.0, 34.0, 34.0, 18.0


def synthetic_ctx(passage, question="", block_id="s1", verified=True):
    """Tiny helper: a one-block circle context for synthetic input."""
    block = {"id": block_id, "text": passage, "x": 0.2, "y": 0.3,
             "w": 0.55, "h": 0.05}
    return lp.build_lesson_context(
        kind="circle", question=question, blocks=[block],
        selection={"crop": {"x": 0.15, "y": 0.28, "w": 0.6, "h": 0.1},
                   "ocr_blocks": [dict(block)], "verified": verified,
                   "prompt": ""})


def _num(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _label(value, limit, what):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("%s must be a non-empty string" % what)
    text = value.strip()
    if len(text) > limit:
        raise ValueError("%s exceeds %d characters" % (what, limit))
    return text


def _pair(value, what):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError("%s must be a two-item array" % what)
    return value[0], value[1]


def _record(record):
    if not isinstance(record, dict):
        raise ValueError("record must be an object")
    say = _label(record.get("say"), MAX_SAY, "say")
    basis = record.get("basis")
    if basis not in BRIEF_BASES:
        raise ValueError("basis must be one of %s" % ", ".join(BRIEF_BASES))
    show = record.get("show")
    if not isinstance(show, list) or not show or show[0] not in FORMS:
        raise ValueError("show must be a non-empty array opening with a "
                         "known form")
    return say, basis, show


def _bars_objects(rows, unit):
    """Zero-baseline horizontal comparison: shared left edge, unit on top."""
    max_w = _SW - _ZERO_X - 70.0
    plot_h = len(rows) * _ROW_H
    objects = [{"id": "bars_unit", "kind": "label", "x": _SW / 2, "y": 16,
                "label": unit, "tone": 0},
               {"id": "bars_zero", "kind": "rect", "x": _ZERO_X,
                "y": _TOP + plot_h / 2, "w": 2.5, "h": plot_h, "tone": 0}]
    for i, (item, value) in enumerate(rows):
        y = _TOP + i * _ROW_H + _BAR_H / 2
        tone = i % 4
        if value > 0:
            w = max_w * value / max(v for _, v in rows)
            objects.append({"id": "bar_%d" % i, "kind": "bar",
                            "x": _ZERO_X + w / 2, "y": y, "w": w,
                            "h": _BAR_H, "tone": tone, "label": item})
            objects.append({"id": "val_%d" % i, "kind": "label",
                            "x": _ZERO_X + w + 26, "y": y,
                            "label": ("%g" % value), "tone": tone})
        else:  # zero: no pretend bar, just the item at the baseline
            objects.append({"id": "item_%d" % i, "kind": "label",
                            "x": _ZERO_X + 60, "y": y,
                            "label": "%s: 0" % item, "tone": tone})
    return objects, _SW, _TOP + plot_h + 10


def _elements(form, show, basis):
    """The one visible element list for a locally assembled form."""
    if form in ("plain", "ask"):
        return [{"t": "note", "id": "prov", "target": "$caption",
                 "text": _BASIS_NOTES[form if form == "ask" else basis],
                 "style": "margin"}]
    if form == "order":
        items = [_label(s, MAX_LABEL, "order step") for s in show[1:]]
        if not 2 <= len(items) <= 6:
            raise ValueError("order takes 2-6 steps")
        return [{"t": "sequence", "id": "seq", "items": items}]
    if form == "contrast":
        if len(show) != 3:
            raise ValueError("contrast takes exactly two viewpoints")
        panels = [{"id": "p%d" % (i + 1),
                   "title": _label(role, MAX_LABEL, "contrast role"),
                   "speech": _label(detail, MAX_DETAIL, "contrast detail"),
                   "status": "known", "tone": i}
                  for i, (role, detail) in enumerate(
                      _pair(s, "contrast viewpoint") for s in show[1:])]
        return [{"t": "storyboard", "id": "sb", "layout": "split",
                 "panels": panels}]
    if form == "bars":
        unit = _label(show[1], MAX_LABEL, "bars unit")
        rows = [(_label(item, MAX_LABEL, "bars item"), value)
                for item, value in (_pair(p, "bars row")
                                    for p in show[2:])]
        if not 2 <= len(rows) <= 5:
            raise ValueError("bars takes 2-5 rows")
        if not all(_num(v) and v >= 0 for _, v in rows):
            raise ValueError("bars values must be nonnegative JSON numbers")
        if max(v for _, v in rows) <= 0:
            raise ValueError("bars needs at least one positive value")
        objects, width, height = _bars_objects(rows, unit)
        return [{"t": "stage", "id": "bars", "width": width,
                 "height": height, "objects": objects}]
    if form == "link":
        edges = [_pair(e, "link edge") for e in show[1:]]
        if not 1 <= len(edges) <= 4:
            raise ValueError("link takes 1-4 edges")
        labels = []
        for a, b in edges:
            labels += [t for t in (a, b) if t not in labels]
        if len(labels) > 6:
            raise ValueError("link allows at most six distinct labels")
        index = {text: "nd_%d" % (i + 1) for i, text in enumerate(labels)}
        elements = [{"t": "node", "id": index[text],
                     "label": _label(text, MAX_LABEL, "link label"),
                     "shape": "pill"} for text in labels]
        elements += [{"t": "link", "id": "ln_%d" % (i + 1),
                      "from": index[a], "to": index[b], "style": "arrow"}
                     for i, (a, b) in enumerate(edges)]
        return elements
    if form == "equation":
        if len(show) != 2:
            raise ValueError("equation takes exactly one expression")
        return [{"t": "equation", "id": "eq",
                 "expression": _label(show[1], MAX_EQUATION, "equation")}]
    if form == "split":
        if len(show) != 5:
            raise ValueError("split takes items, itemLabel, groups, groupLabel")
        items, groups_n = show[1], show[3]
        if not isinstance(items, int) or isinstance(items, bool) \
                or not 2 <= items <= 12:
            raise ValueError("split items must be an integer 2-12")
        if not isinstance(groups_n, int) or isinstance(groups_n, bool) \
                or groups_n < 1:
            raise ValueError("split groups must be a positive integer")
        if items % groups_n != 0:
            raise ValueError("split items must divide evenly into groups")
        choices = [k for k in range(1, items + 1) if items % k == 0][:6]
        return [{"t": "partition", "id": "pt", "items": items,
                 "itemLabel": _label(show[2], MAX_LABEL, "split itemLabel"),
                 "groupLabel": _label(show[4], MAX_LABEL, "split groupLabel"),
                 "groups": {"param": "g", "start": groups_n,
                            "choices": choices},
                 "readouts": [{"label": "per group",
                               "expr": "%d / g" % items}]}]
    raise ValueError("form %s is not assembled locally" % form)


def _delegated(form, show, ctx, ids, verified, say, basis):
    """waves and cutaway: reuse the trusted local builders, then trim."""
    if form == "waves":
        if len(show) != 4:
            raise ValueError("waves takes a1, a2 and phase")
        a1, a2, phase = show[1], show[2], show[3]
        if not all(_num(v) and 0 < v <= 5 for v in (a1, a2)):
            raise ValueError("wave amplitudes must be numbers in (0, 5]")
        if not _num(phase) or not 0 <= phase <= 1:
            raise ValueError("wave phase must be a number in [0, 1] turns")
        lesson = lesson_wave.build_wave_superposition_lesson(
            a1=a1, a2=a2, phase=phase, source_ids=ids,
            verified_crop=verified)
        lesson.pop("expandable", None)              # excess pedagogy
        beat = lesson["beats"][0]
        beat["terms"] = beat.get("terms", [])[:2]   # likewise
        beat.setdefault("depth_tier", "intuition")
    else:
        if len(show) != 2 or show[1] not in ("conduit", "chamber", "crater"):
            raise ValueError("cutaway focus must be conduit, chamber or crater")
        import lesson_cutaway
        built = lesson_cutaway.build_cutaway_lesson(ctx)
        if built is None:                            # never override its checks
            raise ValueError("cutaway builder declined this selection")
        lesson = built["input"]
        lesson["beats"][0].setdefault("depth_tier", "intuition")
    claim = {"beat": lesson["beats"][0]["id"], "text": say, "basis": basis}
    if basis == "source":
        claim["sources"] = ids[:2]
    lesson.setdefault("claims", []).append(claim)
    return lesson


def _check_basis_matching(lesson, ids):
    idset = set(ids)
    for entry in (list(lesson.get("beats", []))
                  + list(lesson.get("claims", []))):
        sources = entry.get("sources") or []
        if entry.get("basis") == "source" and not sources:
            raise ValueError("a 'source' basis entry cites no sources")
        if any(sid not in idset for sid in sources):
            raise ValueError("cited source id is not in the ctx")


def compile_brief(record, ctx):
    """Compile a quick-brief record + lesson ctx into one complete v2 beat.

    Returns a normalized full one-beat v2 lesson dict that passed
    ``lesson_contract.validate_lesson`` under the ctx's source ids and crop
    verification; raises ``ValueError`` for any invalid record, ctx or
    combination (including builder abstentions).
    """
    say, basis, show = _record(record)
    form = show[0]
    try:
        ctx = lp.normalize_lesson_context(ctx)
    except (lp.LessonPlanError, TypeError) as exc:
        raise ValueError("invalid ctx: %s" % exc)
    ids = lp.source_ids(ctx)
    verified = lp.verified_crop(ctx)
    if basis == "source" and not ids:
        raise ValueError("basis 'source' requires source ids in the ctx")

    if form in ("waves", "cutaway"):
        lesson = _delegated(form, show, ctx, ids, verified, say, basis)
    else:
        elements = _elements(form, show, basis)
        beat = {"id": "b1", "caption": say, "basis": basis,
                "depth_tier": "intuition", "elements": elements}
        claims = []
        if form != "ask":        # an ask is a request, not a claim
            claims = [{"beat": "b1", "text": say, "basis": basis}]
            if basis == "source":
                claims[0]["sources"] = ids[:2]
        if basis == "source":
            beat["sources"] = ids[:2]
        lesson = {"v": 2, "subject": lp._clip_subject(say), "beats": [beat],
                  "depth": "simple" if form in ("plain", "ask", "equation")
                  else "relationship"}
        if claims:
            lesson["claims"] = claims
        if ids:
            lesson["anchor"] = ids[0]

    _check_basis_matching(lesson, ids)
    check = lesson_contract.validate_lesson(
        lesson, source_ids=ids, verified_crop=verified)
    if not check["ok"] or not check["complete"]:
        message = "; ".join(e.get("message", "") for e in check["errors"])
        raise ValueError("compiled lesson failed the v2 contract: %s"
                         % (message or "incomplete lesson"))
    return check["lesson"]
