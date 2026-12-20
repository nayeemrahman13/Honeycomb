"""Trusted SVG compilation for Honeycomb's Intelligent Canvas.

Public entry points::

    compile_variants(plan, scene_id, *, source_ids=None) -> list[Variant]
    validate_plan(plan, *, source_ids=None) -> normalized plan dict

Each Variant is ``{"layout": str, "width": int, "height": int, "svg": str}``.
Plans follow the "Teaching plan" contract in
``docs/HONEYCOMB_INTELLIGENT_CANVAS.md``. This module validates defensively on
its own (worker A's ``canvas_contract.py`` may validate earlier) and compiles
the bounded part vocabulary into safe, linted SVGs using the Honeycomb paper /
ink / four-tone palette from ``tokens.py``:

* ``lane`` + ``event``  -> swimlane timeline
* ``stepper``           -> transport controls row
* ``swap``              -> reorder affordance between two events
* ``node`` + ``edge``   -> layered graph, or a closed ring when edges loop
* ``matrix`` + ``mask`` -> labelled grid with ordered node labels on both
                           axes; ``mask`` lists the node labels whose columns
                           are unavailable (hatched, never weights); a
                           single-node ``select`` picks the highlighted row
* ``select``            -> row control on a matrix, or highlight frame around
                           the referenced part(s)

Matrix row-group ownership: a ``matrix`` part OWNS the interactive row
group; ``mask`` and matrix-labelled ``select`` parts are its annotations.
An annotation belongs to the first matrix (in part order) whose refs
contain all of its refs. A ``mask`` without an owning matrix is an
orphan and rejected here. A ``select`` is a matrix row annotation when
all of its refs label one matrix, or a standalone highlight when none of
its refs label any matrix; partial overlap is ambiguous and rejected.
Compiled SVGs expose the mapping both ways: each annotation group carries
``data-matrix`` (its owning matrix part id) and each matrix group carries
``data-annotations`` (the ids of the mask/select parts it owns).

Every part becomes a ``<g data-part-id="...">`` carrying ``data-sources`` with
the source block ids it cites, so runtime code can highlight source blocks.
``<defs>`` ids are scoped with a per-scene prefix. Every emitted variant is
checked with ``svg_lint.lint_svg``; a lint failure or invalid plan raises
``CanvasRenderError`` and never returns unsafe SVG.

Modes: ``quiet`` emits ``[]``; ``mark`` emits one ``pin`` variant; ``answer``
(or a scene without parts) emits one ``answer`` variant; ``scene`` with parts
emits ``compact`` then ``wide`` variants. Over-long labels/answers are
truncated for display (the contract layer rejects them earlier).
"""

from __future__ import annotations

import hashlib
import math
import re

import svg_lint
from canvas_shapes import (
    ACCENT,
    ACCENT_DARK,
    ACCENT_TINT,
    BORDER,
    BORDER_STRONG,
    FONT_MONO,
    FONT_SANS,
    INK,
    INK_2,
    INK_3,
    STROKE,
    arc_arrow,
    arrow_line,
    circle,
    clamp_text_x,
    clean_text,
    cross_glyph,
    cubic_arrow,
    curve_arrow,
    defs_block,
    esc,
    fmt,
    group,
    line,
    path,
    play_glyph,
    polygon,
    rect,
    swap_glyphs,
    text,
    text_width,
    truncate_text,
    union_bbox,
    wrap_text,
)

MODES = ('quiet', 'mark', 'answer', 'scene')
BASES = ('source', 'inference', 'illustration')
OPS = ('lane', 'event', 'stepper', 'swap', 'node', 'edge', 'matrix', 'mask', 'select')
EFFECTS = ('none', 'observe', 'clear', 'put_observed', 'put_new')
EVENT_EFFECTS = ('none', 'observe', 'clear', 'put_observed', 'put_new')

MAX_PARTS = 24
MAX_REFS = 8
LABEL_LIMIT = 48
ANSWER_LIMIT = 160

PAD = 16.0
HEADER_H = 40.0
CONTENT_Y = 52.0
COMPACT_W = 360.0
WIDE_W = 640.0
PIN_W = 280.0
ANSWER_W = 320.0

_PART_ID_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_-]{0,31}$')
_SOURCE_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$')
_BAD_NUM_RE = re.compile(r'(?<![A-Za-z_])(?:NaN|None|Infinity|-?inf)(?![A-Za-z_])', re.IGNORECASE)

_TOP_KEYS = frozenset({'v', 'mode', 'answer', 'anchor', 'basis', 'parts'})
_PART_KEYS = frozenset({'id', 'op', 'label', 'refs', 'sources', 'effect'})

# effect -> (accent, tint, text colour, tag)
_EFFECT_STYLE = {
    'none': ('#C4BEB1', '#FFFFFF', INK_2, ''),
    'observe': ('#2E63F1', '#EEF3FE', '#1C3FA8', 'OBSERVE'),
    'clear': ('#D94F34', '#FDF1EE', '#9A2D18', 'CLEAR'),
    'put_observed': ('#C97A14', '#FDF5E9', '#854D09', 'PUT OLD'),
    'put_new': ('#0F8C8C', '#EBF7F7', '#0B5E5E', 'PUT NEW'),
}

# basis -> (visible label, fill, stroke, text)
_BASIS_STYLE = {
    'source': ('SOURCE', '#EBF7F7', '#B4DFDF', '#0B5E5E'),
    'inference': ('INFERENCE', '#F4F0FC', '#D4C3F2', '#4E2B96'),
    'illustration': ('ILLUSTRATION', '#FDF5E9', '#F0D2A2', '#854D09'),
}


class CanvasRenderError(ValueError):
    """Raised when a teaching plan is invalid or a compiled visual fails lint."""


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _bad_num_token(value):
    return bool(_BAD_NUM_RE.search(value))


def _require(cond, message):
    if not cond:
        raise CanvasRenderError(message)


def _is_str(value):
    return isinstance(value, str)


def validate_plan(plan, *, source_ids=None):
    """Validate and normalize a teaching plan; raise ``CanvasRenderError``.

    Returns a fresh dict with normalized parts (missing optional fields
    defaulted) and all operation arities / references / effect semantics
    checked. ``source_ids`` (optional iterable of known source block ids), when
    supplied, rejects unresolved source references.
    """
    _require(isinstance(plan, dict), 'plan must be an object')
    extra = set(plan.keys()) - _TOP_KEYS
    _require(not extra, f'plan has unknown fields: {sorted(extra)}')
    _require('v' in plan and plan['v'] == 1 and not isinstance(plan['v'], bool),
             'plan.v must be 1')
    mode = plan.get('mode')
    _require(_is_str(mode) and mode in MODES, f'plan.mode must be one of {MODES}')
    basis = plan.get('basis')
    _require(_is_str(basis) and basis in BASES, f'plan.basis must be one of {BASES}')

    answer = plan.get('answer', '' if mode == 'quiet' else None)
    if answer is None:
        raise CanvasRenderError('plan.answer is required')
    _require(_is_str(answer), 'plan.answer must be a string')
    answer = clean_text(answer)
    if mode in ('answer', 'scene'):
        _require(bool(answer), f'plan.answer must be non-empty for mode {mode!r}')

    anchor = plan.get('anchor', '')
    _require(_is_str(anchor), 'plan.anchor must be a string')
    anchor = clean_text(anchor)
    if anchor:
        _require(bool(_SOURCE_ID_RE.match(anchor)) and not _bad_num_token(anchor),
                 f'plan.anchor is not a safe reference id: {anchor!r}')
    if mode in ('mark', 'scene'):
        _require(bool(anchor), f'mode {mode!r} requires a known anchor')

    raw_parts = plan.get('parts', [])
    if mode != 'scene':
        _require(isinstance(raw_parts, list) and not raw_parts,
                 f'only mode "scene" may carry parts (got mode {mode!r})')
        raw_parts = []
    _require(isinstance(raw_parts, list), 'plan.parts must be a list')
    _require(len(raw_parts) <= MAX_PARTS, f'plan.parts exceeds {MAX_PARTS} parts')

    known_sources = None
    if source_ids is not None:
        known_sources = set(str(s) for s in source_ids)

    parts = []
    by_id = {}
    # Effect rule matches the shared contract: put_observed needs an earlier observe.
    seen_observe = False

    for idx, raw in enumerate(raw_parts):
        where = f'parts[{idx}]'
        _require(isinstance(raw, dict), f'{where} must be an object')
        extra = set(raw.keys()) - _PART_KEYS
        _require(not extra, f'{where} has unknown fields: {sorted(extra)}')
        pid = raw.get('id')
        _require(_is_str(pid) and bool(_PART_ID_RE.match(pid)) and not _bad_num_token(pid),
                 f'{where}.id must be a short identifier like "a" or "step_1"')
        _require(pid not in by_id, f'duplicate part id {pid!r}')
        op = raw.get('op')
        _require(_is_str(op) and op in OPS, f'{where}.op is not a supported operation: {op!r}')
        label = raw.get('label', '')
        _require(_is_str(label), f'{where}.label must be a string')
        refs = raw.get('refs', [])
        _require(isinstance(refs, list) and all(_is_str(r) for r in refs),
                 f'{where}.refs must be a list of part ids')
        _require(len(refs) <= MAX_REFS, f'{where}.refs exceeds {MAX_REFS} references')
        sources = raw.get('sources', [])
        _require(isinstance(sources, list) and all(_is_str(s) for s in sources),
                 f'{where}.sources must be a list of source ids')
        _require(len(sources) <= MAX_REFS, f'{where}.sources exceeds {MAX_REFS} references')
        for sid in sources:
            _require(bool(_SOURCE_ID_RE.match(sid)) and not _bad_num_token(sid),
                     f'{where}.sources contains an unsafe id: {sid!r}')
            if known_sources is not None:
                _require(sid in known_sources, f'{where}.sources references unknown source {sid!r}')
        effect = raw.get('effect', 'none')
        _require(_is_str(effect) and effect in EFFECTS,
                 f'{where}.effect is not supported: {effect!r}')

        # Forward references are rejected: every ref must name an earlier part.
        for ref in refs:
            _require(ref in by_id, f'{where} references unknown or later part {ref!r}')

        if op == 'lane':
            _require(effect == 'none', f'{where} lane must have effect "none"')
            _require(not refs, f'{where} lane takes no references')
        elif op == 'event':
            _require(len(refs) == 1, f'{where} event requires exactly one lane reference')
            _require(by_id[refs[0]]['op'] == 'lane', f'{where} event must reference a lane')
            if effect == 'put_observed':
                _require(seen_observe, f'{where} put_observed requires an earlier observe')
            if effect == 'observe':
                seen_observe = True
        elif op == 'stepper':
            _require(effect == 'none', f'{where} stepper must have effect "none"')
            _require(1 <= len(refs) <= MAX_REFS, f'{where} stepper needs 1..{MAX_REFS} event references')
            for ref in refs:
                _require(by_id[ref]['op'] == 'event', f'{where} stepper may only reference events')
        elif op == 'swap':
            _require(effect == 'none', f'{where} swap must have effect "none"')
            _require(len(refs) == 2 and refs[0] != refs[1],
                     f'{where} swap requires exactly two distinct event references')
            for ref in refs:
                _require(by_id[ref]['op'] == 'event', f'{where} swap may only reference events')
        elif op == 'node':
            _require(effect == 'none', f'{where} node must have effect "none"')
            _require(not refs, f'{where} node takes no references')
        elif op == 'edge':
            _require(effect == 'none', f'{where} edge must have effect "none"')
            _require(len(refs) == 2, f'{where} edge requires exactly two node references')
            for ref in refs:
                _require(by_id[ref]['op'] == 'node', f'{where} edge may only reference nodes')
        elif op == 'matrix':
            _require(effect == 'none', f'{where} matrix must have effect "none"')
            _require(1 <= len(refs) <= MAX_REFS, f'{where} matrix needs 1..{MAX_REFS} node references')
            for ref in refs:
                _require(by_id[ref]['op'] == 'node', f'{where} matrix labels must be nodes')
        elif op == 'mask':
            _require(effect == 'none', f'{where} mask must have effect "none"')
            _require(1 <= len(refs) <= MAX_REFS, f'{where} mask needs 1..{MAX_REFS} node references')
            for ref in refs:
                _require(by_id[ref]['op'] == 'node', f'{where} mask must reference matrix label nodes')
        elif op == 'select':
            _require(effect == 'none', f'{where} select must have effect "none"')
            _require(1 <= len(refs) <= MAX_REFS, f'{where} select needs 1..{MAX_REFS} node references')
            for ref in refs:
                _require(by_id[ref]['op'] == 'node', f'{where} select may only reference nodes')

        part = {
            'id': pid,
            'op': op,
            'label': clean_text(label),
            'refs': list(refs),
            'sources': list(sources),
            'effect': effect,
        }
        parts.append(part)
        by_id[pid] = part

    # Matrix row-group ownership (mirrors canvas_contract.py): a matrix owns
    # the row group; mask and matrix-labelled select parts are its
    # annotations, owned by the first matrix whose refs contain all of theirs.
    matrices = [p for p in parts if p['op'] == 'matrix']
    matrix_refsets = [set(mx['refs']) for mx in matrices]
    label_union = set()
    for refset in matrix_refsets:
        label_union.update(refset)
    for p in parts:
        if p['op'] not in ('mask', 'select'):
            continue
        refset = set(p['refs'])
        owned = any(refset <= mrefset for mrefset in matrix_refsets)
        if p['op'] == 'mask':
            _require(owned,
                     f"mask {p['id']!r} must belong to a matrix: refs must label its rows and columns")
        elif refset & label_union:
            # Partial overlap with matrix labels: neither a clean row
            # annotation nor a clean standalone highlight.
            _require(owned,
                     f"select {p['id']!r} partially overlaps matrix labels: "
                     f"refs must all label one matrix or none")

    return {
        'v': 1,
        'mode': mode,
        'answer': answer,
        'anchor': anchor,
        'basis': basis,
        'parts': parts,
    }


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _scene_prefix(scene_id):
    slug = re.sub(r'[^A-Za-z0-9]+', '-', scene_id).strip('-').lower()[:24] or 'scene'
    digest = hashlib.sha1(scene_id.encode('utf-8', 'replace')).hexdigest()[:8]
    return f'hc-{slug}-{digest}'


def _source_attrs(part):
    if part['sources']:
        return {'data_sources': ' '.join(part['sources'])}
    return {}


def _effect_attrs(part):
    # svg_lint rejects the token "none" inside any data-* attribute, so a
    # no-op effect is conveyed by the attribute's absence.
    if part.get('effect', 'none') != 'none':
        return {'data_effect': part['effect']}
    return {}


def _all_sources(parts):
    seen = []
    for p in parts:
        for s in p['sources']:
            if s not in seen:
                seen.append(s)
    return sorted(seen)


def _analyze_graph(parts):
    """Return drawable nodes/edges plus cycle detection and simple-cycle order.

    Nodes that only serve as matrix axis labels (referenced by a matrix and by
    no edge) are label carriers, not graph vertices, so they are left out of
    the graph geometry.
    """
    matrix_label_ids = set()
    for p in parts:
        if p['op'] == 'matrix':
            matrix_label_ids.update(p['refs'])
    edge_node_ids = set()
    for p in parts:
        if p['op'] == 'edge':
            edge_node_ids.update(p['refs'])
    nodes = [p for p in parts if p['op'] == 'node'
             and (p['id'] not in matrix_label_ids or p['id'] in edge_node_ids)]
    edges = [p for p in parts if p['op'] == 'edge']
    node_ids = [n['id'] for n in nodes]
    out_edges = {nid: [] for nid in node_ids}
    in_deg = {nid: 0 for nid in node_ids}
    for e in edges:
        a, b = e['refs']
        out_edges[a].append(e)
        in_deg[b] += 1

    color = {nid: 0 for nid in node_ids}
    has_cycle = False

    def _dfs(u):
        nonlocal has_cycle
        color[u] = 1
        for e in out_edges[u]:
            v = e['refs'][1]
            if color[v] == 1:
                has_cycle = True
            elif color[v] == 0:
                _dfs(v)
        color[u] = 2

    for nid in node_ids:
        if color[nid] == 0:
            _dfs(nid)

    simple_cycle = None
    if len(nodes) >= 2 and len(edges) == len(nodes):
        if all(len(out_edges[nid]) == 1 for nid in node_ids) and all(in_deg[nid] == 1 for nid in node_ids):
            order = []
            seen = set()
            cur = node_ids[0]
            while cur not in seen:
                seen.add(cur)
                order.append(cur)
                cur = out_edges[cur][0]['refs'][1]
            if cur == order[0] and len(order) == len(node_ids):
                simple_cycle = order

    return {
        'nodes': nodes,
        'edges': edges,
        'has_cycle': has_cycle,
        'simple_cycle': simple_cycle,
    }


def _ring_delta(angle, w, h, radius):
    """Angular offset from a ring node's center to its box edge + margin."""
    c, s = abs(math.cos(angle)), abs(math.sin(angle))
    ex = (w / 2.0) / s if s > 1e-6 else float('inf')
    ey = (h / 2.0) / c if c > 1e-6 else float('inf')
    return (min(ex, ey) + 4.0) / radius


def _self_loop(pa, marker_id, color=STROKE):
    """Loop arc above a node box for an edge whose endpoints are the same."""
    cx, cy, w, h = pa
    x1, y1 = cx + w / 4.0, cy - h / 2.0
    x2, y2 = cx - w / 4.0, cy - h / 2.0
    qx, qy = cx + w / 2.0 + 26.0, cy - h / 2.0 - 34.0
    d = f'M{fmt(x1)},{fmt(y1)} Q{fmt(qx)},{fmt(qy)} {fmt(x2)},{fmt(y2)}'
    el = path(d, fill='none', stroke=color, stroke_width=fmt(1.4),
              marker_end=f'url(#{marker_id})')
    bbox = (min(x1, x2, qx) - 6, min(y1, y2, qy) - 6,
            max(x1, x2, qx) - min(x1, x2, qx) + 12,
            max(y1, y2, qy) - min(y1, y2, qy) + 12)
    return el, bbox, (qx, qy + 8.0)


def _box_edge(pa, pb):
    """Trim a center-to-center segment to the two node box boundaries."""
    ax, ay, aw, ah = pa
    bx, by, bw, bh = pb
    dx, dy = bx - ax, by - ay
    dist = math.hypot(dx, dy) or 1.0
    ux, uy = dx / dist, dy / dist
    tx = (aw / 2.0 + 5) / abs(ux) if abs(ux) > 1e-9 else float('inf')
    ty = (ah / 2.0 + 5) / abs(uy) if abs(uy) > 1e-9 else float('inf')
    ta = min(tx, ty)
    tx = (bw / 2.0 + 5) / abs(ux) if abs(ux) > 1e-9 else float('inf')
    ty = (bh / 2.0 + 5) / abs(uy) if abs(uy) > 1e-9 else float('inf')
    tb = min(tx, ty)
    return ax + ux * ta, ay + uy * ta, bx - ux * tb, by - uy * tb


def _kicker(parts, graph_info):
    ops = {p['op'] for p in parts}
    labels = []
    if 'lane' in ops or 'event' in ops:
        labels.append('TIMELINE')
    if graph_info['nodes'] or graph_info['edges']:
        if graph_info['simple_cycle']:
            labels.append('CLOSED LOOP')
        elif graph_info['has_cycle']:
            labels.append('LOOP GRAPH')
        else:
            labels.append('GRAPH')
    if 'matrix' in ops:
        labels.append('MASKED MATRIX' if 'mask' in ops else 'MATRIX')
    if 'stepper' in ops:
        labels.append('CONTROLS')
    if 'swap' in ops:
        labels.append('REORDER')
    if 'select' in ops and not labels:
        labels.append('HIGHLIGHT')
    return ' · '.join(labels) or 'SCENE'


# ---------------------------------------------------------------------------
# Shared chrome
# ---------------------------------------------------------------------------

def _header(W, kicker, basis):
    label, fill, stroke, tcol = _BASIS_STYLE[basis]
    pw = len(label) * 6.2 + 16
    px = W - PAD - pw
    out = [
        text(PAD, 24, kicker, fs=10, fill=INK_3, mono=True, weight=700, spacing=0.6),
        rect(px, 11, pw, 18, rx=4, fill=fill, stroke=stroke, stroke_width=1),
        text(px + pw / 2.0, 23.6, label, fs=10, fill=tcol, anchor='middle',
             mono=True, weight=700, spacing=0.4),
        line(PAD, 34, W - PAD, 34, stroke=BORDER, stroke_width=1),
    ]
    return ''.join(out)


def _assemble(W, layout, mode, basis, scene_prefix, defs_prefix, title, desc,
              body, height, sources):
    src_attr = f' data-sources="{esc(" ".join(sources))}"' if sources else ''
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{fmt(W)}" height="{fmt(height)}" '
        f'viewBox="0 0 {fmt(W)} {fmt(height)}" role="img" aria-labelledby="title desc" '
        f'data-layout="{esc(layout)}" data-mode="{esc(mode)}" data-basis="{esc(basis)}" '
        f'data-scene="{esc(scene_prefix)}"{src_attr}>'
        f'<title id="title">{esc(title)}</title>'
        f'<desc id="desc">{esc(desc)}</desc>'
        f'{defs_block(defs_prefix)}'
        f'<rect x="0" y="0" width="{fmt(W)}" height="{fmt(height)}" rx="10" fill="#F6F4EF"/>'
        f'<rect x="0.5" y="0.5" width="{fmt(W - 1)}" height="{fmt(height - 1)}" rx="9.5" '
        f'fill="none" stroke="{BORDER}" stroke-width="1"/>'
        f'<g font-family="{FONT_SANS}">{body}</g>'
        f'</svg>'
    )


# ---------------------------------------------------------------------------
# Timeline: lane + event
# ---------------------------------------------------------------------------

def _render_timeline(ctx, lanes, events, y):
    W = ctx['W']
    wide = ctx['wide']
    label_w = 120.0 if wide else 88.0
    x0 = PAD + label_w + 6
    x1 = W - PAD
    n = len(events)
    col_w = (x1 - x0) / max(n, 1)
    pill_max = 190.0 if wide else 140.0
    dense = n > 0 and col_w < 44.0
    if dense:
        pill_w = max(12.0, min(20.0, col_w - 2.0))
        inner_pw = 0.0
    else:
        pill_w = max(28.0, min(col_w - 6.0, pill_max)) if n else 0.0
        inner_pw = max(pill_w - 12.0, 8.0)
    idx_map = {ev['id']: i for i, ev in enumerate(events)}

    ev_layout = {}
    for ev in events:
        accent, tint, tcol, tag = _EFFECT_STYLE[ev['effect']]
        if dense:
            lines, tag, pill_h = [], '', pill_w
        else:
            lines = wrap_text(truncate_text(ev['label'], LABEL_LIMIT), inner_pw, 10, max_lines=2)
            show_tag = bool(tag) and bool(lines) and inner_pw >= text_width(tag, 10, mono=True)
            pill_h = max(22.0, 7.0 + len(lines) * 13.0 + (12.0 if show_tag else 0.0) + 6.0)
            tag = tag if show_tag else ''
        ev_layout[ev['id']] = (lines, tag, accent, tint, tcol, pill_h)

    lane_rows = {}
    for lane in lanes:
        evs = [ev for ev in events if ev['refs'][0] == lane['id']]
        if dense:
            lane_rows[lane['id']] = max(38.0, pill_w + 16.0)
        else:
            lane_rows[lane['id']] = max([38.0] + [ev_layout[e['id']][5] + 14.0 for e in evs])

    for li, lane in enumerate(lanes):
        rh = lane_rows[lane['id']]
        fill = '#FAF8F3' if li % 2 == 0 else '#F2EFE8'
        lp = [rect(PAD, y, W - 2 * PAD, rh, rx=6, fill=fill, stroke=BORDER, stroke_width=1)]
        lp.append(line(x0, y + rh / 2.0, x1, y + rh / 2.0, stroke=BORDER_STRONG,
                       stroke_width=1, stroke_dasharray='3 4'))
        llines = wrap_text(truncate_text(lane['label'], LABEL_LIMIT), label_w - 10, 11, max_lines=2)
        lh = len(llines) * 13.0
        base_y = y + rh / 2.0 - lh / 2.0 + 10.5
        for i, ln in enumerate(llines):
            lp.append(text(PAD + 8, base_y + i * 13.0, ln, fs=11, fill=INK, weight=700))
        ctx['out'].append(group(lp, data_part_id=lane['id'], data_op='lane', **_source_attrs(lane)))
        ctx['bboxes'][lane['id']] = (PAD, y, W - 2 * PAD, rh)

        for ev in events:
            if ev['refs'][0] != lane['id']:
                continue
            lines, tag, accent, tint, tcol, pill_h = ev_layout[ev['id']]
            cx = x0 + col_w * (idx_map[ev['id']] + 0.5)
            if dense:
                r = pill_w / 2.0
                cy_d = y + rh / 2.0
                ep = [
                    circle(cx, cy_d, r, fill=tint, stroke=accent, stroke_width=1.2),
                    text(cx, cy_d + 3.5, str(idx_map[ev['id']] + 1), fs=10,
                         fill=tcol if tint != '#FFFFFF' else INK, anchor='middle',
                         mono=True, weight=700),
                ]
                lbl = truncate_text(ev['label'], LABEL_LIMIT)
                if lbl:
                    ep.insert(0, f'<title>{esc(lbl)}</title>')
                ctx['out'].append(group(
                    ep,
                    data_part_id=ev['id'],
                    data_op='event',
                    data_lane=ev['refs'][0],
                    **_effect_attrs(ev),
                    **_source_attrs(ev),
                ))
                ctx['bboxes'][ev['id']] = (cx - r, cy_d - r, pill_w, pill_w)
                continue
            px = cx - pill_w / 2.0
            py = y + (rh - pill_h) / 2.0
            ep = [rect(px, py, pill_w, pill_h, rx=8, fill=tint, stroke=accent, stroke_width=1.2)]
            ty = py + 17.0
            label_fill = tcol if tint != '#FFFFFF' else INK
            for ln in lines:
                ep.append(text(cx, ty, ln, fs=10, fill=label_fill, anchor='middle', weight=600))
                ty += 13.0
            if tag:
                ep.append(text(cx, ty + 1.0, tag, fs=10, fill=tcol, anchor='middle',
                               mono=True, weight=700, spacing=0.3))
            ctx['out'].append(group(
                ep,
                data_part_id=ev['id'],
                data_op='event',
                data_lane=ev['refs'][0],
                **_effect_attrs(ev),
                **_source_attrs(ev),
            ))
            ctx['bboxes'][ev['id']] = (px, py, pill_w, pill_h)

        y += rh + 6.0
    return y + 4.0


# ---------------------------------------------------------------------------
# Stepper: transport controls row
# ---------------------------------------------------------------------------

def _render_steppers(ctx, steppers, y):
    W = ctx['W']
    by_id = ctx['by_id']
    for sp in steppers:
        lines = wrap_text(truncate_text(sp['label'], LABEL_LIMIT), W - 2 * PAD, 10, max_lines=1)
        if lines:
            ctx['out'].append(text(PAD, y + 10, lines[0], fs=10, fill=INK_2))
            y += 14.0
        h = 40.0
        box = [rect(PAD, y, W - 2 * PAD, h, rx=8, fill='#FFFFFF', stroke=BORDER, stroke_width=1)]
        box.append(play_glyph(PAD + 14, y + h / 2.0, 9, fill=INK))
        refs = sp['refs']
        n = len(refs)
        avail = (W - PAD - 8) - (PAD + 30)
        gap = 6.0
        btn_w = (avail - gap * (n - 1)) / n
        for i, rid in enumerate(refs):
            ev = by_id[rid]
            bx = PAD + 30 + i * (btn_w + gap)
            box.append(rect(bx, y + 7, btn_w, 26, rx=5, fill='#F7F5F0',
                            stroke=BORDER_STRONG, stroke_width=1))
            ncx = bx + 12
            box.append(circle(ncx, y + 20, 8, fill=ACCENT))
            box.append(text(ncx, y + 23.5, str(i + 1), fs=10, fill='#FFFFFF',
                            anchor='middle', mono=True, weight=700))
            if btn_w >= 62:
                ll = wrap_text(truncate_text(ev['label'], LABEL_LIMIT), btn_w - 28, 10, max_lines=1)
                if ll:
                    box.append(text(bx + 24, y + 23.5, ll[0], fs=10, fill=INK))
        ctx['out'].append(group(
            box,
            data_part_id=sp['id'],
            data_op='stepper',
            data_refs=' '.join(refs),
            **_source_attrs(sp),
        ))
        ctx['bboxes'][sp['id']] = (PAD, y, W - 2 * PAD, h)
        y += h + 10.0
    return y


# ---------------------------------------------------------------------------
# Swap: reorder affordance between two events
# ---------------------------------------------------------------------------

def _render_swaps(ctx, swaps, y):
    W = ctx['W']
    by_id = ctx['by_id']
    inner = W - 2 * PAD
    for sw in swaps:
        lines = wrap_text(truncate_text(sw['label'], LABEL_LIMIT), inner, 10, max_lines=1)
        if lines:
            ctx['out'].append(text(PAD, y + 10, lines[0], fs=10, fill=INK_2))
            y += 14.0
        arrow_w = 44.0
        gap = 8.0
        chip_w = (inner - arrow_w - 2 * gap) / 2.0
        h = 30.0
        ev_a = by_id[sw['refs'][0]]
        ev_b = by_id[sw['refs'][1]]
        parts = []
        for ev, cx0 in ((ev_a, PAD), (ev_b, PAD + chip_w + gap + arrow_w + gap)):
            parts.append(rect(cx0, y, chip_w, h, rx=6, fill='#FFFFFF',
                              stroke=BORDER_STRONG, stroke_width=1))
            ll = wrap_text(truncate_text(ev['label'], LABEL_LIMIT), chip_w - 16, 10, max_lines=1)
            if ll:
                parts.append(text(cx0 + chip_w / 2.0, y + 19, ll[0], fs=10, fill=INK,
                                  anchor='middle', weight=600))
        acx = PAD + chip_w + gap + arrow_w / 2.0
        parts.append(swap_glyphs(acx, y + h / 2.0, 14, ctx['defs_prefix'] + '-arrow-accent'))
        ctx['out'].append(group(
            parts,
            data_part_id=sw['id'],
            data_op='swap',
            data_refs=' '.join(sw['refs']),
            **_source_attrs(sw),
        ))
        ctx['bboxes'][sw['id']] = (PAD, y, inner, h)
        y += h + 10.0
    return y


# ---------------------------------------------------------------------------
# Graph: node + edge (layered or closed loop)
# ---------------------------------------------------------------------------

def _render_graph(ctx, nodes, edges, y):
    W = ctx['W']
    wide = ctx['wide']
    inner = W - 2 * PAD
    by_id = ctx['by_id']
    info = ctx['graph_info']
    k = len(nodes)
    node_max_w = 150.0 if wide else 108.0
    if info['has_cycle'] and k >= 5:
        r_max = min(inner / 2.0 - 20.0, 150.0 if wide else 104.0)
        node_max_w = min(node_max_w, max(44.0, 2.0 * r_max * math.sin(math.pi / k) - 6.0))
    dp = ctx['defs_prefix']

    nl = {}
    for node in nodes:
        lines = wrap_text(truncate_text(node['label'], LABEL_LIMIT), node_max_w - 16, 11, max_lines=2)
        w = max([64.0] + [text_width(ln, 11) + 20 for ln in lines])
        w = min(w, node_max_w)
        h = max(34.0, 14.0 + len(lines) * 14.0)
        nl[node['id']] = (lines, w, h)
    max_w = max(v[1] for v in nl.values())
    max_h = max(v[2] for v in nl.values())

    positions = {}  # node id -> (cx, cy, w, h)
    edge_svg = []
    node_svg = []
    new_y = y

    if info['has_cycle']:
        order = info['simple_cycle'] or [n['id'] for n in nodes]
        if k == 2:
            R = 52.0
            cx = W / 2.0
            cy = y + 6.0 + R + max_h / 2.0
            positions[order[0]] = (cx, cy - R, nl[order[0]][1], nl[order[0]][2])
            positions[order[1]] = (cx, cy + R, nl[order[1]][1], nl[order[1]][2])
            for e in edges:
                pa = positions[e['refs'][0]]
                pb = positions[e['refs'][1]]
                if e['refs'][0] == e['refs'][1]:
                    el_svg, bb, _ = _self_loop(pa, dp + '-arrow')
                    edge_svg.append(group([el_svg], data_part_id=e['id'], data_op='edge',
                                          data_from=e['refs'][0], data_to=e['refs'][1],
                                          **_source_attrs(e)))
                    ctx['bboxes'][e['id']] = bb
                    continue
                x1, y1, x2, y2 = _box_edge(pa, pb)
                el = [curve_arrow(x1, y1, x2, y2, dp + '-arrow-accent', color=ACCENT,
                                  width=1.6, bow=70.0)]
                if clean_text(e['label']):
                    ll = wrap_text(truncate_text(e['label'], LABEL_LIMIT), 90, 10, max_lines=1)
                    if ll:
                        lx = clamp_text_x((x1 + x2) / 2.0, ll[0], 10, anchor='middle',
                                          lo=PAD, hi=W - PAD)
                        el.append(text(lx, (y1 + y2) / 2.0 + 3.5, ll[0], fs=10,
                                       fill=INK_2, anchor='middle'))
                edge_svg.append(group(el, data_part_id=e['id'], data_op='edge',
                                      data_from=e['refs'][0], data_to=e['refs'][1],
                                      **_source_attrs(e)))
                ctx['bboxes'][e['id']] = (min(x1, x2) - 8, min(y1, y2) - 8,
                                          abs(x2 - x1) + 16, abs(y2 - y1) + 16)
            new_y = y + 6.0 + 2 * R + max_h + 12.0
        else:
            R = min(inner / 2.0 - max_w / 2.0 - 8.0, 150.0 if wide else 104.0)
            R = max(R, 40.0)
            cx = W / 2.0
            cy = y + 6.0 + R + max_h / 2.0
            ang = {}
            for i, nid in enumerate(order):
                a = -math.pi / 2.0 + 2.0 * math.pi * i / k
                ang[nid] = a
                w, h = nl[nid][1], nl[nid][2]
                positions[nid] = (cx + R * math.cos(a), cy + R * math.sin(a), w, h)
            idx_map = {nid: i for i, nid in enumerate(order)}
            for e in edges:
                a_id, b_id = e['refs']
                pa, pb = positions[a_id], positions[b_id]
                if a_id == b_id:
                    el_svg, bb, _ = _self_loop(pa, dp + '-arrow')
                    edge_svg.append(group([el_svg], data_part_id=e['id'], data_op='edge',
                                          data_from=a_id, data_to=b_id, **_source_attrs(e)))
                    ctx['bboxes'][e['id']] = bb
                    continue
                is_ring = idx_map[b_id] == (idx_map[a_id] + 1) % k
                if is_ring:
                    a0 = ang[a_id]
                    a1 = a0 + 2.0 * math.pi / k
                    da = _ring_delta(a0, pa[2], pa[3], R)
                    db = _ring_delta(a1, pb[2], pb[3], R)
                    if a1 - db > a0 + da + 0.05:
                        el = [arc_arrow(cx, cy, R, a0 + da, a1 - db, dp + '-arrow-accent',
                                        color=ACCENT, width=1.6)]
                        if clean_text(e['label']):
                            ll = wrap_text(truncate_text(e['label'], LABEL_LIMIT), 100, 10, max_lines=1)
                            if ll:
                                am = a0 + math.pi / k
                                lx = clamp_text_x(cx + (R - 18) * math.cos(am), ll[0], 10,
                                                  anchor='middle', lo=PAD, hi=W - PAD)
                                ly = cy + (R - 18) * math.sin(am) + 3.5
                                el.append(text(lx, ly, ll[0], fs=10, fill=INK_2, anchor='middle'))
                        sx, sy = cx + R * math.cos(a0 + da), cy + R * math.sin(a0 + da)
                        ex, ey = cx + R * math.cos(a1 - db), cy + R * math.sin(a1 - db)
                        ctx['bboxes'][e['id']] = (min(sx, ex) - 8, min(sy, ey) - 8,
                                                  abs(ex - sx) + 16, abs(ey - sy) + 16)
                    else:
                        x1, y1, x2, y2 = _box_edge(pa, pb)
                        el = [curve_arrow(x1, y1, x2, y2, dp + '-arrow-accent',
                                          color=ACCENT, width=1.6, bow=24.0)]
                        ctx['bboxes'][e['id']] = (min(x1, x2) - 8, min(y1, y2) - 8,
                                                  abs(x2 - x1) + 16, abs(y2 - y1) + 16)
                else:
                    x1, y1, x2, y2 = _box_edge(pa, pb)
                    mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
                    qx, qy = mx * 0.6 + cx * 0.4, my * 0.6 + cy * 0.4
                    d = f'M{fmt(x1)},{fmt(y1)} Q{fmt(qx)},{fmt(qy)} {fmt(x2)},{fmt(y2)}'
                    el = [path(d, fill='none', stroke=STROKE, stroke_width=fmt(1.4),
                               marker_end=f'url(#{dp}-arrow)')]
                    if clean_text(e['label']):
                        ll = wrap_text(truncate_text(e['label'], LABEL_LIMIT), 100, 10, max_lines=1)
                        if ll:
                            lx = clamp_text_x((x1 + 2 * qx + x2) / 4.0, ll[0], 10,
                                              anchor='middle', lo=PAD, hi=W - PAD)
                            ly = (y1 + 2 * qy + y2) / 4.0 + 3.5
                            el.append(text(lx, ly, ll[0], fs=10, fill=INK_2, anchor='middle'))
                    ctx['bboxes'][e['id']] = (min(x1, x2, qx) - 8, min(y1, y2, qy) - 8,
                                              max(x1, x2, qx) - min(x1, x2, qx) + 16,
                                              max(y1, y2, qy) - min(y1, y2, qy) + 16)
                edge_svg.append(group(el, data_part_id=e['id'], data_op='edge',
                                      data_from=a_id, data_to=b_id, **_source_attrs(e)))
            new_y = cy + R + max_h / 2.0 + 12.0
    else:
        node_ids = [n['id'] for n in nodes]
        succs = {nid: [] for nid in node_ids}
        preds = {nid: [] for nid in node_ids}
        for e in edges:
            succs[e['refs'][0]].append(e['refs'][1])
            preds[e['refs'][1]].append(e['refs'][0])
        indeg = {nid: len(preds[nid]) for nid in node_ids}
        layer = {nid: 0 for nid in node_ids}
        queue = [nid for nid in node_ids if indeg[nid] == 0]
        while queue:
            u = queue.pop(0)
            for v in succs[u]:
                layer[v] = max(layer[v], layer[u] + 1)
                indeg[v] -= 1
                if indeg[v] == 0:
                    queue.append(v)
        n_layers = (max(layer.values()) + 1) if layer else 1
        col_nodes = {}
        for nid in node_ids:
            col_nodes.setdefault(layer[nid], []).append(nid)
        row_gap = 18.0
        col_h = {}
        col_max_w = {}
        for L, ids in col_nodes.items():
            col_h[L] = sum(nl[i][2] for i in ids) + row_gap * (len(ids) - 1)
            col_max_w[L] = max(nl[i][1] for i in ids)
        # Wrap long chains into rows of layers so columns never overlap.
        rows = []
        cur_layers = []
        cur_w = 0.0
        col_gap_x = 16.0
        for L in range(n_layers):
            lw = col_max_w[L]
            need = lw if not cur_layers else cur_w + col_gap_x + lw
            if cur_layers and need > inner:
                rows.append(cur_layers)
                cur_layers = [L]
                cur_w = lw
            else:
                cur_layers.append(L)
                cur_w = need
        if cur_layers:
            rows.append(cur_layers)
        layer_row = {}
        for ri, rlayers in enumerate(rows):
            for L in rlayers:
                layer_row[L] = ri
        x_lo = PAD + max_w / 2.0
        x_hi = W - PAD - max_w / 2.0
        row_gap_y = 34.0
        y_top = y + 6.0
        for ri, rlayers in enumerate(rows):
            rh = max(col_h[L] for L in rlayers)
            cy0 = y_top + rh / 2.0
            c = len(rlayers)
            for ci, L in enumerate(rlayers):
                x = W / 2.0 if c == 1 else x_lo + (x_hi - x_lo) * ci / (c - 1)
                cyy = cy0 - col_h[L] / 2.0
                for nid in col_nodes[L]:
                    h = nl[nid][2]
                    positions[nid] = (x, cyy + h / 2.0, nl[nid][1], h)
                    cyy += h + row_gap
            y_top += rh + row_gap_y
        total_h = y_top - row_gap_y - (y + 6.0)
        for e in edges:
            a_id, b_id = e['refs']
            pa, pb = positions[a_id], positions[b_id]
            if a_id == b_id:
                el_svg, bb, _ = _self_loop(pa, dp + '-arrow')
                edge_svg.append(group([el_svg], data_part_id=e['id'], data_op='edge',
                                      data_from=a_id, data_to=b_id, **_source_attrs(e)))
                ctx['bboxes'][e['id']] = bb
                continue
            vertical = layer_row[layer[a_id]] != layer_row[layer[b_id]]
            if vertical:
                x1, y1 = pa[0], pa[1] + pa[3] / 2.0 + 3.0
                x2, y2 = pb[0], pb[1] - pb[3] / 2.0 - 3.0
                dy = max(14.0, abs(y2 - y1) / 2.0)
                d = (f'M{fmt(x1)},{fmt(y1)} C{fmt(x1)},{fmt(y1 + dy)} '
                     f'{fmt(x2)},{fmt(y2 - dy)} {fmt(x2)},{fmt(y2)}')
                el = [path(d, fill='none', stroke=STROKE, stroke_width='1.4',
                           marker_end=f'url(#{dp}-arrow)')]
                lx0, ly0 = (x1 + x2) / 2.0, (y1 + y2) / 2.0 - 3.0
            else:
                x1, y1, x2, y2 = _box_edge(pa, pb)
                if abs(x1 - x2) < 0.5:
                    el = [arrow_line(x1, y1, x2, y2, dp + '-arrow')]
                else:
                    el = [cubic_arrow(x1, y1, x2, y2, dp + '-arrow')]
                lx0, ly0 = (x1 + x2) / 2.0, (y1 + y2) / 2.0 - 5.0
            if clean_text(e['label']):
                ll = wrap_text(truncate_text(e['label'], LABEL_LIMIT), 100, 10, max_lines=1)
                if ll:
                    lx = clamp_text_x(lx0, ll[0], 10, anchor='middle', lo=PAD, hi=W - PAD)
                    el.append(text(lx, ly0, ll[0], fs=10, fill=INK_2, anchor='middle'))
            edge_svg.append(group(el, data_part_id=e['id'], data_op='edge',
                                  data_from=a_id, data_to=b_id, **_source_attrs(e)))
            ctx['bboxes'][e['id']] = (min(x1, x2) - 8, min(y1, y2) - 8,
                                      abs(x2 - x1) + 16, abs(y2 - y1) + 16)
        new_y = y + 6.0 + total_h + 14.0

    for node in nodes:
        nid = node['id']
        cx, cy, w, h = positions[nid]
        px, py = cx - w / 2.0, cy - h / 2.0
        lines = nl[nid][0]
        np = [rect(px, py, w, h, rx=8, fill='#FFFFFF', stroke=ACCENT, stroke_width=1.5)]
        ty = py + h / 2.0 - len(lines) * 7.0 + 10.5
        for i, ln in enumerate(lines):
            np.append(text(cx, ty + i * 14.0, ln, fs=11, fill=INK, anchor='middle', weight=600))
        node_svg.append(group(np, data_part_id=nid, data_op='node', **_source_attrs(node)))
        ctx['bboxes'][nid] = (px, py, w, h)

    wrapper_attrs = {'data_graph': 'cycle' if info['has_cycle'] else 'graph'}
    if info['has_cycle']:
        wrapper_attrs['data_cycle'] = 'true'
    ctx['out'].append(group(edge_svg + node_svg, **wrapper_attrs))
    return new_y


# ---------------------------------------------------------------------------
# Matrix + mask
# ---------------------------------------------------------------------------

def _render_matrices(ctx, matrices, masks, selects, y):
    """Render matrix grids with contract-shaped mask/select overlays.

    Contract semantics: a ``matrix`` lists ordered node labels for both axes
    and OWNS the interactive row group; a ``mask`` lists the node labels
    whose columns are unavailable; a ``select`` whose refs all label the
    matrix is its row annotation. Annotations are owned by the first matrix
    whose refs contain all of theirs (validate_plan guarantees there is
    exactly one such owner or none). Each annotation group carries
    ``data-matrix`` naming its owner and the matrix group carries
    ``data-annotations`` listing the mask/select ids it owns, so runtime
    code can map controls to their owning matrix in both directions.
    """
    W = ctx['W']
    wide = ctx['wide']
    inner = W - 2 * PAD
    by_id = ctx['by_id']
    dp = ctx['defs_prefix']
    drawn_node_ids = {n['id'] for n in ctx['graph_info']['nodes']}
    emitted_labels = ctx.setdefault('label_ids', set())
    consumed_selects = ctx.setdefault('row_select_ids', set())

    masks_for = {mx['id']: [] for mx in matrices}
    for m in masks:
        for mx in matrices:
            if all(r in mx['refs'] for r in m['refs']):
                masks_for[mx['id']].append(m)
                break

    row_select_for = {}
    for mx in matrices:
        for sel in selects:
            if sel['id'] in consumed_selects:
                continue
            if all(r in mx['refs'] for r in sel['refs']):
                row_select_for[mx['id']] = sel
                consumed_selects.add(sel['id'])
                break

    for mx in matrices:
        refs = mx['refs']
        k = len(refs)
        label_w = 140.0 if wide else 96.0
        gap = 4.0
        cell_max = 44.0 if wide else 34.0
        avail = inner - label_w - 6
        cell = min(cell_max, max(14.0, (avail - gap * (k - 1)) / k))
        grid_x = PAD + label_w + 6
        grid_w = k * cell + (k - 1) * gap
        grid_h = k * cell + (k - 1) * gap

        row_labels = {}
        for nid in refs:
            row_labels[nid] = wrap_text(truncate_text(by_id[nid]['label'], LABEL_LIMIT),
                                        label_w - 8, 10, max_lines=2)
        col_max_w = max(cell + gap - 2.0, 28.0)
        col_labels = {}
        max_col_lines = 1
        for nid in refs:
            lines = wrap_text(truncate_text(by_id[nid]['label'], LABEL_LIMIT),
                              col_max_w, 10, max_lines=2)
            col_labels[nid] = lines
            if lines:
                max_col_lines = max(max_col_lines, len(lines))
        col_label_h = max_col_lines * 12.0 + 8.0
        grid_y = y + col_label_h

        parts = []
        for c, nid in enumerate(refs):
            lines = col_labels[nid]
            if not lines:
                continue
            ccx = grid_x + c * (cell + gap) + cell / 2.0
            base = grid_y - 6.0 - (len(lines) - 1) * 12.0
            for i, ln in enumerate(lines):
                lx = clamp_text_x(ccx, ln, 10, anchor='middle', lo=PAD, hi=W - PAD)
                parts.append(text(lx, base + i * 12.0, ln, fs=10, fill=INK_2, anchor='middle'))

        for r, nid in enumerate(refs):
            lines = row_labels[nid]
            rcy = grid_y + r * (cell + gap) + cell / 2.0
            base = rcy + 3.5 - (len(lines) - 1) * 6.0
            rparts = []
            for i, ln in enumerate(lines):
                rparts.append(text(grid_x - 8, base + i * 12.0, ln, fs=10, fill=INK,
                                   anchor='end', weight=600))
            if nid not in drawn_node_ids and nid not in emitted_labels:
                # Label-only node: keep its stable part id and source refs on
                # the matrix row label instead of drawing a graph vertex.
                emitted_labels.add(nid)
                parts.append(group(rparts, data_part_id=nid, data_op='node',
                                   data_role='label',
                                   **_source_attrs(by_id[nid])))
                ctx['bboxes'][nid] = (PAD, grid_y + r * (cell + gap), label_w, cell)
            else:
                parts.extend(rparts)

        for r in range(k):
            for c in range(k):
                cx0 = grid_x + c * (cell + gap)
                cy0 = grid_y + r * (cell + gap)
                parts.append(rect(cx0, cy0, cell, cell, rx=3, fill='#FFFFFF',
                                  stroke=BORDER, stroke_width=1,
                                  data_state='allowed', data_row=str(r), data_col=str(c)))

        mx_masks = masks_for[mx['id']]
        row_sel = row_select_for.get(mx['id'])
        annotation_ids = [m['id'] for m in mx_masks]
        if row_sel is not None:
            annotation_ids.append(row_sel['id'])
        ctx['out'].append(group(
            parts,
            data_part_id=mx['id'],
            data_op='matrix',
            data_refs=' '.join(refs),
            data_annotations=' '.join(annotation_ids) if annotation_ids else None,
            **_source_attrs(mx),
        ))
        ctx['bboxes'][mx['id']] = (PAD, y, inner, col_label_h + grid_h)

        bottom = grid_y + grid_h
        row_idx = (refs.index(row_sel['refs'][0])
                   if row_sel is not None and len(row_sel['refs']) == 1 else None)

        # Build legend entries (shared layout so mask + select never overlap).
        legend_entries = []  # (kind, text, owner_id)
        if mx_masks:
            legend_entries.append(('hatch', 'Masked out, not attention weights', mx_masks[0]['id']))
        if row_sel is not None:
            row_label = wrap_text(truncate_text(row_sel['label'], LABEL_LIMIT),
                                  inner - 20, 10, max_lines=1)
            legend_entries.append(('row', row_label[0] if row_label else 'Selected row', row_sel['id']))

        legend_svg = {owner: [] for _, _, owner in legend_entries}
        legend_y = bottom + 18.0
        xcur = PAD
        for kind, text_label, owner in legend_entries:
            tw = text_width(text_label, 10)
            need = 18 + tw
            if xcur > PAD and xcur + need > W - PAD:
                xcur = PAD
                legend_y += 16.0
            if kind == 'hatch':
                legend_svg[owner].append(rect(xcur, legend_y - 10, 12, 12, rx=2,
                                              fill=f'url(#{dp}-hatch)', stroke='#D94F34',
                                              stroke_width=1))
            else:
                legend_svg[owner].append(rect(xcur, legend_y - 10, 12, 12, rx=2,
                                              fill='none', stroke=ACCENT, stroke_width=2))
            legend_svg[owner].append(text(xcur + 18, legend_y, text_label, fs=10, fill=INK_2))
            xcur += need + 14.0
        if legend_entries:
            bottom = legend_y + 8.0

        # Mask overlays: unavailable columns, marked on the selected row when
        # one is selected (otherwise across every row).
        for mi, mask in enumerate(mx_masks):
            unavail_cols = sorted({refs.index(r) for r in mask['refs']})
            rows = [row_idx] if row_idx is not None else list(range(k))
            mp = []
            if unavail_cols and (row_idx is None or min(unavail_cols) > row_idx):
                sx = grid_x + min(unavail_cols) * (cell + gap) - gap / 2.0
                mp.append(line(sx, grid_y - 2, sx, grid_y + grid_h + 2,
                               stroke='#D94F34', stroke_width=1.2, stroke_dasharray='3 3'))
            for r in rows:
                for c in unavail_cols:
                    cx0 = grid_x + c * (cell + gap)
                    cy0 = grid_y + r * (cell + gap)
                    mp.append(rect(cx0, cy0, cell, cell, rx=3,
                                   fill=f'url(#{dp}-hatch)', stroke='#D94F34', stroke_width=1.2,
                                   data_state='unavailable', data_row=str(r), data_col=str(c)))
                    mp.append(cross_glyph(cx0 + cell / 2.0, cy0 + cell / 2.0,
                                          min(4.0, cell * 0.22)))
            if mi == 0:
                mp.extend(legend_svg.get(mask['id'], []))
            attrs = {
                'data_part_id': mask['id'],
                'data_op': 'mask',
                'data_matrix': mx['id'],
                'data_unavailable': ' '.join(mask['refs']),
            }
            if row_idx is not None:
                attrs['data_row'] = str(row_idx)
                attrs['data_row_node'] = row_sel['refs'][0]
            ctx['out'].append(group(mp, **attrs, **_source_attrs(mask)))
            ctx['bboxes'][mask['id']] = (PAD, y, inner, bottom - y)

        if row_sel is not None:
            sp = []
            if row_idx is not None:
                sp.append(rect(grid_x - 4, grid_y + row_idx * (cell + gap) - 4, grid_w + 8,
                               cell + 8, rx=6, fill='none', stroke=ACCENT, stroke_width=2))
                ctx['bboxes'][row_sel['id']] = (grid_x - 4, grid_y + row_idx * (cell + gap) - 4,
                                                grid_w + 8, cell + 8)
            else:
                ctx['bboxes'][row_sel['id']] = (PAD, y, inner, bottom - y)
            sp.extend(legend_svg.get(row_sel['id'], []))
            sel_attrs = {
                'data_part_id': row_sel['id'],
                'data_op': 'select',
                'data_role': 'row',
                'data_matrix': mx['id'],
                'data_refs': ' '.join(row_sel['refs']),
            }
            if row_idx is not None:
                sel_attrs['data_row'] = str(row_idx)
                sel_attrs['data_target'] = row_sel['refs'][0]
            ctx['out'].append(group(sp, **sel_attrs, **_source_attrs(row_sel)))
        y = bottom + 12.0
    return y


# ---------------------------------------------------------------------------
# Select highlight
# ---------------------------------------------------------------------------

def _render_selects(ctx, selects, y):
    W = ctx['W']
    inner = W - 2 * PAD
    consumed = ctx.get('row_select_ids', set())
    for sel in selects:
        if sel['id'] in consumed:
            continue
        boxes = [ctx['bboxes'].get(r) for r in sel['refs']]
        bb = union_bbox(boxes)
        if not bb:
            continue
        x, yy, w, h = bb
        fx = max(1.0, x - 4.0)
        fy = max(1.0, yy - 4.0)
        fw = min(W - 1.0 - fx, w + 8.0)
        fh = h + 8.0
        el = [rect(fx, fy, fw, fh, rx=7, fill='none', stroke='#7B4FD1', stroke_width=2)]
        label = wrap_text(truncate_text(sel['label'], LABEL_LIMIT), min(inner - 8, 180),
                          10, max_lines=1)
        if label:
            ly = fy - 6.0 if fy - 6.0 >= CONTENT_Y - 10 else fy + fh + 13.0
            lx = clamp_text_x(fx, label[0], 10, lo=PAD, hi=W - PAD)
            el.append(text(lx, ly, label[0], fs=10, fill=INK_3))
            y = max(y, ly + 6.0)
        attrs = {
            'data_part_id': sel['id'],
            'data_op': 'select',
            'data_refs': ' '.join(sel['refs']),
        }
        if len(sel['refs']) == 1:
            attrs['data_target'] = sel['refs'][0]
        ctx['out'].append(group(el, **attrs, **_source_attrs(sel)))
    return y


# ---------------------------------------------------------------------------
# Variants
# ---------------------------------------------------------------------------

def _lint_or_raise(variant):
    violations = svg_lint.lint_svg(variant['svg'])
    if violations:
        raise CanvasRenderError(
            f"compiled {variant['layout']} variant failed lint: " + '; '.join(violations[:6])
        )
    return variant


def _render_scene(norm, scene_prefix, layout):
    W = WIDE_W if layout == 'wide' else COMPACT_W
    wide = layout == 'wide'
    parts = norm['parts']
    by_id = {p['id']: p for p in parts}
    graph_info = _analyze_graph(parts)
    dp = f'{scene_prefix}-{layout}'
    ctx = {
        'W': W,
        'wide': wide,
        'parts': parts,
        'by_id': by_id,
        'bboxes': {},
        'out': [],
        'defs_prefix': dp,
        'graph_info': graph_info,
    }
    kicker = _kicker(parts, graph_info)
    ctx['out'].append(_header(W, kicker, norm['basis']))
    y = CONTENT_Y

    lanes = [p for p in parts if p['op'] == 'lane']
    events = [p for p in parts if p['op'] == 'event']
    nodes = graph_info['nodes']
    edges = graph_info['edges']
    matrices = [p for p in parts if p['op'] == 'matrix']
    masks = [p for p in parts if p['op'] == 'mask']
    steppers = [p for p in parts if p['op'] == 'stepper']
    swaps = [p for p in parts if p['op'] == 'swap']
    selects = [p for p in parts if p['op'] == 'select']

    if lanes or events:
        y = _render_timeline(ctx, lanes, events, y)
    if nodes or edges:
        y = _render_graph(ctx, nodes, edges, y)
    if matrices:
        y = _render_matrices(ctx, matrices, masks, selects, y)
    if steppers:
        y = _render_steppers(ctx, steppers, y)
    if swaps:
        y = _render_swaps(ctx, swaps, y)
    if selects:
        y = _render_selects(ctx, selects, y)

    height = float(max(96, math.ceil(y + PAD - 4)))
    answer = truncate_text(norm['answer'], ANSWER_LIMIT)
    title = answer or kicker
    labels = ', '.join(truncate_text(p['label'], 24) or p['id'] for p in parts[:8])
    desc = f"{kicker} diagram for scene {scene_prefix}. Basis: {norm['basis']}."
    if answer:
        desc += f' {answer}'
    if labels:
        desc += f' Parts: {labels}.'
    body = ''.join(ctx['out'])
    svg = _assemble(W, layout, norm['mode'], norm['basis'], scene_prefix, dp,
                    title, desc, body, height, _all_sources(parts))
    return _lint_or_raise({'layout': layout, 'width': int(W), 'height': int(height), 'svg': svg})


def _render_pin(norm, scene_prefix):
    W = PIN_W
    px = 14.0
    dp = f'{scene_prefix}-pin'
    answer = truncate_text(norm['answer'], ANSWER_LIMIT) or 'Mark'
    lines = wrap_text(answer, W - 2 * px - 20, 11, max_lines=4) or ['Mark']
    basis_label = _BASIS_STYLE[norm['basis']][0]
    content_h = max(28.0, len(lines) * 14.0)
    fy = px + content_h + 14.0
    height = float(math.ceil(fy + px - 2))
    parts = [
        circle(px + 6, px + 10, 6, fill='#FDF5E9', stroke='#C97A14', stroke_width=1.5),
        circle(px + 6, px + 10, 2.4, fill='#C97A14'),
    ]
    ty = px + 14.0
    for i, ln in enumerate(lines):
        parts.append(text(px + 20, ty + i * 14.0, ln, fs=11, fill=INK, weight=600))
    parts.append(text(px, fy, f'BASIS · {basis_label}', fs=10, fill=INK_3, mono=True,
                      weight=700, spacing=0.3))
    anchor = norm['anchor']
    if anchor:
        atxt = 'ANCHOR · ' + truncate_text(anchor, 20)
        basis_w = text_width(f'BASIS · {basis_label}', 10, mono=True)
        ax = W - px - text_width(atxt, 10, mono=True)
        if ax > px + basis_w + 8:
            parts.append(text(ax, fy, atxt, fs=10, fill=INK_3, mono=True))
    body = ''.join(parts)
    title = answer
    desc = f"Mark anchored at {anchor or 'selection'}. Basis: {norm['basis']}. {answer}"
    svg = _assemble(W, 'pin', 'mark', norm['basis'], scene_prefix, dp, title, desc,
                    body, height, [])
    return _lint_or_raise({'layout': 'pin', 'width': int(W), 'height': int(height), 'svg': svg})


def _render_answer(norm, scene_prefix):
    W = ANSWER_W
    px = 16.0
    dp = f'{scene_prefix}-answer'
    answer = truncate_text(norm['answer'], ANSWER_LIMIT) or 'Answer'
    lines = wrap_text(answer, W - 2 * px - 12, 11.5, max_lines=5) or ['Answer']
    basis_label = _BASIS_STYLE[norm['basis']][0]
    text_h = len(lines) * 15.0
    fy = px + text_h + 14.0
    height = float(math.ceil(fy + px - 4))
    parts = [rect(px, px - 1, 3, text_h + 2, rx=1.5, fill=ACCENT)]
    ty = px + 11.0
    for i, ln in enumerate(lines):
        parts.append(text(px + 12, ty + i * 15.0, ln, fs=11.5, fill=INK, weight=600))
    parts.append(text(px + 12, fy, f'BASIS · {basis_label}', fs=10, fill=INK_3,
                      mono=True, weight=700, spacing=0.3))
    body = ''.join(parts)
    title = answer
    desc = f"Answer. Basis: {norm['basis']}. {answer}"
    svg = _assemble(W, 'answer', norm['mode'], norm['basis'], scene_prefix, dp,
                    title, desc, body, height, [])
    return _lint_or_raise({'layout': 'answer', 'width': int(W), 'height': int(height), 'svg': svg})


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compile_variants(plan, scene_id, *, source_ids=None):
    """Compile a validated teaching plan into trusted SVG variants.

    ``scene_id`` scopes ``<defs>`` ids; it must be a non-empty string.
    Returns a list of ``{'layout', 'width', 'height', 'svg'}`` dicts:
    ``[]`` for quiet, ``['pin']`` for mark, ``['answer']`` for answer or an
    empty scene, and ``['compact', 'wide']`` for a scene with parts.
    Raises ``CanvasRenderError`` on invalid plans or lint failures.
    """
    _require(isinstance(scene_id, str) and bool(clean_text(scene_id)),
             'scene_id must be a non-empty string')
    norm = validate_plan(plan, source_ids=source_ids)
    scene_prefix = _scene_prefix(clean_text(scene_id))
    mode = norm['mode']
    if mode == 'quiet':
        return []
    if mode == 'mark':
        return [_render_pin(norm, scene_prefix)]
    if mode == 'answer' or not norm['parts']:
        return [_render_answer(norm, scene_prefix)]
    return [
        _render_scene(norm, scene_prefix, 'compact'),
        _render_scene(norm, scene_prefix, 'wide'),
    ]
