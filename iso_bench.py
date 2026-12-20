"""Blazing-fast pure-Python stdlib isometric benchtop instrument SVG builders.

Zero ElementTree, zero regex on the hot path. Uses exact 2:1 isometric
projection ``iso(x, y, z)`` and precomputed geometry templates so each builder
runs in single-digit microseconds.

All 3 builders return ``(svg_fragment_str, height_int)`` for a 400px-wide
technical reference plate placed at ``x=20, y=top_y`` inside a 440px canvas.

Light model: one key light from the top-left-front. Every solid keeps its
4-tone faces and adds only light layers — warm AO ink and white sheen/rim from
a shared, namespaced ``<defs>`` block emitted at the start of each precomputed
body (so it survives plate-chrome stripping into pure objects). No SVG filters.
"""

import math

from tokens import (
    GAUGE_COLORS as _GAUGE_COLORS,
    INK,
    INK_2,
    INK_3,
    INK_ON_DARK,
    ISO_THEMES as _THEMES,
    PAPER_PLATE,
    PAPER_PLATE_BORDER,
    PAPER_PLATE_GRID,
    SHADOW_WARM,
    STROKE,
)

# ---------------------------------------------------------------------------
# Fast XML escaping & typography constants
# ---------------------------------------------------------------------------
# Maps XML metacharacters (including ' for single-quoted attributes) and
# deletes XML 1.0 illegal control chars (C0 except \t, \n, \r), lone surrogates
# and U+FFFE/U+FFFF noncharacters via None (keeps final UTF-8 encoding safe).
_XML_ESC = str.maketrans({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&apos;',
    **{chr(c): None for c in range(0x20) if c not in (0x09, 0x0A, 0x0D)},
    **{c: None for c in range(0xD800, 0xE000)},
    0xFFFE: None,
    0xFFFF: None,
})

_FONT_SANS = "system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif"
_FONT_MONO = "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"


# ---------------------------------------------------------------------------
# 2:1 Isometric projection & import-time geometry helpers
# ---------------------------------------------------------------------------
# Exact 2:1 dimetric/isometric projection:
#   +x goes down-right  (+1, +0.5)
#   +y goes down-left   (-1, +0.5)
#   +z goes straight up ( 0, -1.0)
def iso(x, y, z=0.0, ox=0.0, oy=0.0):
    """Project 3D (x, y, z) to 2D (sx, sy) with exact 2:1 isometric axes."""
    return (ox + x - y, oy + 0.5 * (x + y) - z)


def _fmt(v):
    """Compact coordinate formatting (strip trailing .0)."""
    r = round(v, 1)
    if r == int(r):
        return str(int(r))
    return f'{r:.1f}'


def _pts(coords):
    return ' '.join(f'{_fmt(x)},{_fmt(y)}' for x, y in coords)


def _rig_defs(prefix):
    """Shared per-rig material gradients (namespaced ids, no filters).

    ``-ss``  soft warm cast shadow, ``-ao`` contact occlusion (bottom-dark),
    ``-sheen`` top-face key-light sheen, ``-glow`` white halo, ``-pool`` warm
    ground light pool. Never uses the card canvas colour.
    """
    return (
        f'<defs>'
        f'<radialGradient id="{prefix}-ss" cx="50%" cy="50%" r="50%">'
        f'<stop offset="0" stop-color="{SHADOW_WARM}" stop-opacity="0.32"/>'
        f'<stop offset="0.55" stop-color="{SHADOW_WARM}" stop-opacity="0.14"/>'
        f'<stop offset="1" stop-color="{SHADOW_WARM}" stop-opacity="0"/>'
        f'</radialGradient>'
        f'<linearGradient id="{prefix}-ao" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0" stop-color="{INK}" stop-opacity="0"/>'
        f'<stop offset="1" stop-color="{INK}" stop-opacity="0.18"/>'
        f'</linearGradient>'
        f'<linearGradient id="{prefix}-sheen" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0" stop-color="#FFFFFF" stop-opacity="0.58"/>'
        f'<stop offset="0.7" stop-color="#FFFFFF" stop-opacity="0"/>'
        f'</linearGradient>'
        f'<radialGradient id="{prefix}-glow" cx="50%" cy="50%" r="50%">'
        f'<stop offset="0" stop-color="#FFFFFF" stop-opacity="0.55"/>'
        f'<stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/>'
        f'</radialGradient>'
        f'<radialGradient id="{prefix}-pool" cx="50%" cy="50%" r="50%">'
        f'<stop offset="0" stop-color="#FFF8EC" stop-opacity="0.30"/>'
        f'<stop offset="0.6" stop-color="#FFF8EC" stop-opacity="0.10"/>'
        f'<stop offset="1" stop-color="#FFF8EC" stop-opacity="0"/>'
        f'</radialGradient>'
        f'</defs>'
    )


def _iso_box(ox, oy, x, y, z, dx, dy, dz, top, left, right, stroke=STROKE, sw='0.9', light=True, gid='hc'):
    """4-tone shaded isometric box in strict painter's order (left, right, top).

    When ``light`` is True, overlays AO on both side faces, a sheen on the top
    face and a white bevel rim along the two lit top edges. Overlays reuse the
    exact face vertices so geometry never changes.
    """
    p000 = iso(x, y, z, ox, oy)
    p100 = iso(x + dx, y, z, ox, oy)
    p010 = iso(x, y + dy, z, ox, oy)
    p110 = iso(x + dx, y + dy, z, ox, oy)
    p001 = iso(x, y, z + dz, ox, oy)
    p101 = iso(x + dx, y, z + dz, ox, oy)
    p011 = iso(x, y + dy, z + dz, ox, oy)
    p111 = iso(x + dx, y + dy, z + dz, ox, oy)
    # Front-left face (+y), Front-right face (+x), Top face (+z)
    left_pts = _pts((p010, p110, p111, p011))
    right_pts = _pts((p100, p110, p111, p101))
    top_pts = _pts((p001, p101, p111, p011))
    base = (
        f'<polygon points="{left_pts}" fill="{left}" stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="round"/>'
        f'<polygon points="{right_pts}" fill="{right}" stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="round"/>'
        f'<polygon points="{top_pts}" fill="{top}" stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="round"/>'
    )
    if not light:
        return base
    return (
        base
        + f'<polygon points="{left_pts}" fill="url(#{gid}-ao) {INK}"/>'
        + f'<polygon points="{right_pts}" fill="url(#{gid}-ao) {INK}"/>'
        + f'<polygon points="{top_pts}" fill="url(#{gid}-sheen)"/>'
        + f'<path d="M{_fmt(p011[0])},{_fmt(p011[1])} L{_fmt(p111[0])},{_fmt(p111[1])} L{_fmt(p101[0])},{_fmt(p101[1])}" '
          f'fill="none" stroke="#FFFFFF" stroke-opacity="0.65" stroke-width="0.8" stroke-linejoin="round" stroke-linecap="round"/>'
    )


def _iso_shadow(ox, oy, x, y, dx, dy, z=0.0, opacity='0.08', gid='hc'):
    """Soft warm radial-gradient ground shadow, shifted down-right to agree with the top-left key light."""
    cx, cy = iso(x + dx * 0.5 + 3, y + dy * 0.5 + 3, z, ox, oy)
    rx = (dx + dy) * 0.42
    return f'<ellipse cx="{_fmt(cx)}" cy="{_fmt(cy)}" rx="{_fmt(rx)}" ry="{_fmt(rx * 0.5)}" fill="url(#{gid}-ss)"/>'


def _iso_cyl(ox, oy, cx, cy, z, rx, h, top, body_l, body_r, stroke=STROKE, sw='0.9', gid='hc'):
    """4-tone isometric vertical cylinder (2:1 ellipse ratio ry = 0.5 * rx)."""
    sx, sy_bot = iso(cx, cy, z, ox, oy)
    sy_top = sy_bot - h
    ry = rx * 0.5
    x_l, x_r = sx - rx, sx + rx
    # Left half lit, right half shaded, top cap sunlit
    out = (
        f'<path d="M{_fmt(x_l)},{_fmt(sy_top)} L{_fmt(x_l)},{_fmt(sy_bot)} '
        f'A{_fmt(rx)},{_fmt(ry)} 0 0 0 {_fmt(sx)},{_fmt(sy_bot + ry)} '
        f'L{_fmt(sx)},{_fmt(sy_top + ry)} '
        f'A{_fmt(rx)},{_fmt(ry)} 0 0 1 {_fmt(x_l)},{_fmt(sy_top)} Z" '
        f'fill="{body_l}" stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="round"/>'
        f'<path d="M{_fmt(sx)},{_fmt(sy_top + ry)} L{_fmt(sx)},{_fmt(sy_bot + ry)} '
        f'A{_fmt(rx)},{_fmt(ry)} 0 0 0 {_fmt(x_r)},{_fmt(sy_bot)} '
        f'L{_fmt(x_r)},{_fmt(sy_top)} '
        f'A{_fmt(rx)},{_fmt(ry)} 0 0 1 {_fmt(sx)},{_fmt(sy_top + ry)} Z" '
        f'fill="{body_r}" stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="round"/>'
    )
    if h >= 10:
        # Bottom AO band hugging the lower front arc (same bbox as the body).
        yb = max(sy_top + ry, sy_bot - min(h * 0.35, ry * 0.9))
        if yb < sy_bot - 0.5:
            out += (
                f'<path d="M{_fmt(x_l)},{_fmt(yb)} L{_fmt(x_l)},{_fmt(sy_bot)} '
                f'A{_fmt(rx)},{_fmt(ry)} 0 0 0 {_fmt(x_r)},{_fmt(sy_bot)} '
                f'L{_fmt(x_r)},{_fmt(yb)} '
                f'A{_fmt(rx)},{_fmt(ry)} 0 0 1 {_fmt(x_l)},{_fmt(yb)} Z" '
                f'fill="url(#{gid}-ao) {INK}"/>'
            )
        # Vertical specular band on the lit left body.
        hsx = x_l + rx * 0.30
        hy0 = sy_top + min(ry * 0.75, h * 0.3)
        hy1 = sy_bot - min(ry * 0.45, h * 0.2)
        if hy1 > hy0 + 2:
            out += (
                f'<line x1="{_fmt(hsx)}" y1="{_fmt(hy0)}" x2="{_fmt(hsx)}" y2="{_fmt(hy1)}" '
                f'stroke="#FFFFFF" stroke-opacity="0.42" stroke-width="{_fmt(max(1.2, rx * 0.14))}" stroke-linecap="round"/>'
            )
    out += (
        f'<ellipse cx="{_fmt(sx)}" cy="{_fmt(sy_top)}" rx="{_fmt(rx)}" ry="{_fmt(ry)}" '
        f'fill="{top}" stroke="{stroke}" stroke-width="{sw}"/>'
    )
    if h >= 10:
        # Top-cap machined rim highlight (inner ring, same centre as the cap).
        out += (
            f'<ellipse cx="{_fmt(sx)}" cy="{_fmt(sy_top)}" rx="{_fmt(rx * 0.82)}" ry="{_fmt(ry * 0.82)}" '
            f'fill="none" stroke="#FFFFFF" stroke-opacity="0.55" stroke-width="0.9"/>'
        )
    return out


def _build_plate_chrome(h, plate_tag, spec_tag='ISO 2:1 · REF'):
    """Precompute technical reference plate (400 x h) with 16px grid & corner brackets.

    The plate is a warm stone so the #F5F3EE lit top faces separate from it.
    The opening ``<rect x="0" y="0" width="400" height="`` prefix and the two
    ``</text>`` nodes are load-bearing for ``render._strip_plate_chrome``.
    """
    # Single-path 16px graph-paper grid (zero <pattern> ID collisions)
    grid_cmds = []
    for gx in range(16, 400, 16):
        grid_cmds.append(f'M{gx},8V{h - 8}')
    for gy in range(16, h, 16):
        grid_cmds.append(f'M8,{gy}H392')
    grid_d = ' '.join(grid_cmds)

    # 4 corner registration brackets (8px arms)
    br = (
        f'M6,14V6H14 '
        f'M386,6H394V14 '
        f'M6,{h - 14}V{h - 6}H14 '
        f'M386,{h - 6}H394V{h - 14}'
    )

    return (
        f'<rect x="0" y="0" width="400" height="{h}" rx="6" fill="{PAPER_PLATE}" stroke="{PAPER_PLATE_BORDER}" stroke-width="1"/>'
        f'<path d="{grid_d}" fill="none" stroke="{PAPER_PLATE_GRID}" stroke-width="0.6" stroke-opacity="0.6"/>'
        f'<path d="{br}" fill="none" stroke="{INK_3}" stroke-width="1.2" stroke-linecap="square"/>'
        f'<rect x="14" y="9" width="4" height="10" rx="1" fill="#181816"/>'
        f'<text x="23" y="17.5" font-family="{_FONT_MONO}" font-size="8.8" font-weight="700" '
        f'fill="{INK}" letter-spacing="0.55">{plate_tag}</text>'
        f'<text x="384" y="17.5" text-anchor="end" font-family="{_FONT_MONO}" font-size="8.6" '
        f'fill="{INK_3}" letter-spacing="0.4">{spec_tag}</text>'
    )


def _extract_labels(fields, defaults):
    """Extract up to 4 short labels from tuples, dicts, or strings (zero regex)."""
    if not fields:
        return defaults
    if isinstance(fields, dict):
        items = [fields]
    elif isinstance(fields, (list, tuple)):
        items = list(fields)
    else:
        items = [fields]
    out = []
    for item in items[:4]:
        if isinstance(item, dict):
            lbl = str(item.get('label') or item.get('name') or '')
        elif isinstance(item, (tuple, list)) and item:
            lbl = '' if item[0] is None else str(item[0])
        else:
            lbl = '' if item is None else str(item)
        lbl = ' '.join(lbl.split())
        if len(lbl) > 40:
            lbl = lbl[:39].rsplit(' ', 1)[0] or lbl[:39]
        out.append(lbl)
    return out


def _wrap_label(lbl, width=14):
    """Wrap a hotspot label into at most two balanced lines without mid-word cuts."""
    lbl = ' '.join((lbl or '').split())
    if len(lbl) <= width:
        return lbl, ''
    words = lbl.split()
    if len(words) == 1:
        return lbl[:width], lbl[width:2 * width - 1] + ('…' if len(lbl) > 2 * width - 1 else '')
    best = None
    for i in range(1, len(words)):
        a = ' '.join(words[:i])
        b = ' '.join(words[i:])
        score = (max(len(a), len(b)), abs(len(a) - len(b)))
        if best is None or score < best[0]:
            best = (score, a, b)
    _, a, b = best
    if len(a) > width:
        a = a[:width - 1] + '…'
    if len(b) > width:
        b = b[:width - 1] + '…'
    return a, b


def _valid_hero(hero_step, pins):
    return (
        isinstance(hero_step, int)
        and not isinstance(hero_step, bool)
        and 0 <= hero_step < len(pins)
    )


def _hero_halo(accent, cx, cy, rx=28, ry=16):
    """Accent halo ellipse drawn behind the focal part."""
    return (
        f'<ellipse class="hc-hero-glow" cx="{_fmt(cx)}" cy="{_fmt(cy)}" '
        f'rx="{_fmt(rx)}" ry="{_fmt(ry)}" fill="{accent}" fill-opacity="0.16"/>'
    )


def _label_attrs(surface):
    """Text paint for callout labels: ink on paper, light ink + dark halo on dark surfaces."""
    if surface == 'dark':
        return f'fill="{INK_ON_DARK}" stroke="{INK}" stroke-opacity="0.72" stroke-width="2.6" paint-order="stroke" stroke-linejoin="round"'
    return f'fill="{INK_2}"'


_PIN_CACHE = {}


def _build_pin_static(pins, accent, surface, hero_step, size, wrap):
    """Precompute the static chrome of each pin (everything except the label text)."""
    lbl_attrs = _label_attrs(surface)
    fs = _fmt(size)
    out = []
    for i, pin in enumerate(pins):
        tx, ty, px, py, lx, anchor = pin[:6]
        col = pin[6] if len(pin) > 6 else accent
        is_hero = hero_step == i
        hero_cls = ' hc-hero' if is_hero else ''
        hero_attr = ' data-hero="1"' if is_hero else ''
        y1 = _fmt(py + 3.4)
        y2 = _fmt(py + 4.4 + size)
        pre = (
            f'<g class="hc-node hc-pin{hero_cls}" data-step="{i}" data-role="hotspot" data-order="{i}"{hero_attr}>'
            f'<line x1="{tx}" y1="{ty}" x2="{px}" y2="{py}" stroke="{INK_3}" stroke-width="0.8" stroke-opacity="0.55" stroke-dasharray="2.5 2"/>'
            f'<circle cx="{tx}" cy="{ty}" r="4.2" fill="{col}" fill-opacity="0.18"/>'
            f'<circle cx="{tx}" cy="{ty}" r="2.2" fill="{col}"/>'
            f'<rect x="{px - 9}" y="{py - 8.3}" width="20" height="19" rx="4" fill="{INK}" fill-opacity="0.14"/>'
            f'<rect x="{px - 10}" y="{py - 9.5}" width="20" height="19" rx="4" fill="#FFFFFF" stroke="{col}" stroke-width="1.4"/>'
            f'<text x="{px}" y="{y1}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" fill="{INK}">0{i + 1}</text>'
            f'<text x="{lx}" y="{y1}" text-anchor="{anchor}" font-family="{_FONT_SANS}" font-size="{fs}" font-weight="600" {lbl_attrs}>'
        )
        mid = (
            f'</text><text x="{lx}" y="{y2}" text-anchor="{anchor}" font-family="{_FONT_SANS}" '
            f'font-size="{fs}" font-weight="600" {lbl_attrs}>'
        )
        out.append((pre, mid, '</text></g>'))
    return tuple(out)


def _emit_pins(add, pins, labels, accent, surface='light', hero_step=None, size=9.5, wrap=13):
    """Unified hotspot pin emitter (replaces the 7 duplicated pin loops)."""
    key = (pins, accent, surface, hero_step, size, wrap)
    static = _PIN_CACHE.get(key)
    if static is None:
        static = _build_pin_static(pins, accent, surface, hero_step, size, wrap)
        if len(_PIN_CACHE) < 2048:
            _PIN_CACHE[key] = static
    esc = _XML_ESC
    n = min(len(labels), len(static))
    fs_big = f'font-size="{_fmt(size)}"'
    for i in range(n):
        pre, mid, post = static[i]
        pin = pins[i]
        lx, anchor = pin[4], pin[5]
        avail = (lx - 3.0) if anchor == 'end' else (397.0 - lx)
        w = min(wrap, max(8, int(avail / (size * 0.56))))
        l1, l2 = _wrap_label(labels[i], w)
        if '…' in l1 or '…' in l2:
            small = max(8.5, size - 1)
            w2 = min(wrap + 4, max(8, int(avail / (small * 0.56))))
            a, b = _wrap_label(labels[i], w2)
            if '…' not in a and '…' not in b:
                l1, l2, small_fs = a, b, f'font-size="{_fmt(small)}"'
                pre = pre.replace(fs_big, small_fs)
                mid = mid.replace(fs_big, small_fs)
        if l2:
            add(pre + l1.translate(esc) + mid + l2.translate(esc) + post)
        else:
            add(pre + l1.translate(esc) + post)


# ---------------------------------------------------------------------------
# PLATE 01: Isometric Cutaway Mechanism Rig (400 x 214)
# ---------------------------------------------------------------------------
_MECH_H = 214
_MECH_PLATE = _build_plate_chrome(_MECH_H, 'PLATE 01 · CUTAWAY RIG', 'ISO 2:1 · CUTAWAY')


def _precompute_mech_body(theme_key):
    accent, accent_lt, accent_dk, c_top, c_left, c_right, c_str = _THEMES[theme_key]
    ox, oy = 196.0, 128.0
    gid = 'hcm-mech'
    parts = [_rig_defs(gid)]
    # 1. Soft ground shadow under benchtop feet
    parts.append(_iso_shadow(ox, oy, -44, -44, 92, 92, z=-14, gid=gid))
    # 2. Four isometric benchtop rubber feet (back-to-front painter's order)
    for fx, fy in ((-40, -40), (28, -40), (-40, 28), (28, 28)):
        parts.append(_iso_box(ox, oy, fx, fy, -12, 12, 12, 8, '#71706B', '#4A473F', '#2E2C27', INK, '0.7', light=False))
    # 3. 4-tone isometric footed base plinth
    parts.append(_iso_box(ox, oy, -42, -42, -4, 84, 84, 14, c_top, c_left, c_right, c_str, '1', gid=gid))
    # Base mounting bolts (top deck corners)
    for bx, by in ((-33, -33), (33, -33), (-33, 33), (33, 33)):
        bsx, bsy = iso(bx, by, 10, ox, oy)
        parts.append(f'<circle cx="{_fmt(bsx)}" cy="{_fmt(bsy)}" r="2.2" fill="#B5AFA2" stroke="{STROKE}" stroke-width="0.6"/>')

    # 4. Outlet / drain pipe exiting right (+x) with animated flow line
    p_out_a = iso(36, 4, 24, ox, oy)
    p_out_b = iso(78, 4, 24, ox, oy)
    p_out_c = iso(92, 4, 10, ox, oy)
    pipe_d = f'M{_fmt(p_out_a[0])},{_fmt(p_out_a[1])} L{_fmt(p_out_b[0])},{_fmt(p_out_b[1])} L{_fmt(p_out_c[0])},{_fmt(p_out_c[1])}'
    parts.append('<g data-part-step="3">')
    parts.append(f'<path d="{pipe_d}" fill="none" stroke="{STROKE}" stroke-width="11" stroke-linecap="round" stroke-linejoin="round"/>')
    parts.append(f'<path d="{pipe_d}" fill="none" stroke="#DDD9CF" stroke-width="8.5" stroke-linecap="round" stroke-linejoin="round"/>')
    parts.append(f'<path d="{pipe_d}" fill="none" stroke="{accent}" stroke-width="2.4" stroke-dasharray="5 5" stroke-linecap="round" class="hc-flow-line"/>')
    parts.append('</g>')

    # 5. Cutaway cylindrical grinding/action chamber (centered at 0, 0)
    cx, cy_bot = iso(0, 0, 10, ox, oy)
    ch_h = 52.0
    cy_top = cy_bot - ch_h
    rx, ry = 42.0, 21.0
    irx, iry = 35.0, 17.5

    # Outer cylinder back-left and back-right shell
    parts.append(
        f'<path d="M{_fmt(cx - rx)},{_fmt(cy_top)} L{_fmt(cx - rx)},{_fmt(cy_bot)} '
        f'A{_fmt(rx)},{_fmt(ry)} 0 0 0 {_fmt(cx + rx)},{_fmt(cy_bot)} '
        f'L{_fmt(cx + rx)},{_fmt(cy_top)} Z" '
        f'fill="{c_left}" stroke="{c_str}" stroke-width="1"/>'
    )
    # Specular band on the lit left shell wall
    parts.append(
        f'<line x1="{_fmt(cx - rx + 6)}" y1="{_fmt(cy_top + 12)}" x2="{_fmt(cx - rx + 6)}" y2="{_fmt(cy_bot - 8)}" '
        f'stroke="#FFFFFF" stroke-opacity="0.40" stroke-width="2.4" stroke-linecap="round"/>'
    )
    # Recessed dark interior cavity (cutaway opening)
    parts.append(
        f'<path d="M{_fmt(cx - irx)},{_fmt(cy_top + 4)} L{_fmt(cx - irx)},{_fmt(cy_bot - 4)} '
        f'A{_fmt(irx)},{_fmt(iry)} 0 0 0 {_fmt(cx + irx)},{_fmt(cy_bot - 4)} '
        f'L{_fmt(cx + irx)},{_fmt(cy_top + 4)} Z" '
        f'fill="#1E1D19" stroke="{INK}" stroke-width="0.8"/>'
    )

    # 6. Stationary outer shredder / stator ring (radial teeth around inner wall)
    ring_cy = cy_bot - 12.0
    parts.append('<g data-role="stator" data-part-step="2">')
    parts.append(
        f'<ellipse cx="{_fmt(cx)}" cy="{_fmt(ring_cy)}" rx="{_fmt(irx)}" ry="{_fmt(iry)}" '
        f'fill="#34322C" stroke="{INK_3}" stroke-width="1.2"/>'
    )
    for ang_deg in (-162, -126, -90, -54, -18, 18, 54, 90, 126, 162):
        rad = math.radians(ang_deg)
        dx_r, dy_r = irx * math.cos(rad), iry * math.sin(rad)
        tx = cx + dx_r * 0.82
        ty = ring_cy + dy_r * 0.82
        rot = math.degrees(math.atan2(dx_r, -dy_r))
        parts.append(
            f'<g transform="translate({_fmt(tx)},{_fmt(ty)}) rotate({_fmt(rot)})">'
            f'<rect x="-2.2" y="-5" width="4.4" height="10" rx="1" '
            f'fill="#B5AFA2" stroke="{INK}" stroke-width="0.6"/>'
            f'</g>'
        )
    parts.append('</g>')

    # 7. Spinning central rotor / impeller disc — iso-correct: rotate in the
    # horizontal plane (circle) inside a scale(1,0.5) ellipse projection.
    rcx, rcy = cx, cy_bot - 10.0
    parts.append(
        f'<g transform="translate({_fmt(rcx)},{_fmt(rcy)}) scale(1,0.5)">'
        f'<g class="hc-spin" data-role="rotor" data-part-step="1" style="transform-origin:0 0">'
        f'<circle cx="0" cy="0" r="24" fill="{accent_lt}" stroke="{accent_dk}" stroke-width="2.4"/>'
        f'<line x1="-20" y1="0" x2="20" y2="0" stroke="{accent}" stroke-width="4.8" stroke-linecap="round"/>'
        f'<line x1="0" y1="-20" x2="0" y2="20" stroke="{accent}" stroke-width="4.8" stroke-linecap="round"/>'
        f'<circle cx="-14" cy="-14" r="6.8" fill="{accent}" stroke="{accent_dk}" stroke-width="1.6"/>'
        f'<circle cx="14" cy="14" r="6.8" fill="{accent}" stroke="{accent_dk}" stroke-width="1.6"/>'
        f'<circle cx="0" cy="0" r="10" fill="{INK_2}" stroke="{INK}" stroke-width="1.8"/>'
        f'</g></g>'
    )

    # 8. Cutaway section-cut bevel walls (left & right front cheeks)
    parts.append(
        f'<polygon points="{_fmt(cx - rx)},{_fmt(cy_top)} {_fmt(cx - irx)},{_fmt(cy_top + 4)} '
        f'{_fmt(cx - irx)},{_fmt(cy_bot - 4)} {_fmt(cx - rx)},{_fmt(cy_bot)}" '
        f'fill="#FBFBF9" stroke="{c_str}" stroke-width="0.9"/>'
    )
    parts.append(
        f'<polygon points="{_fmt(cx + rx)},{_fmt(cy_top)} {_fmt(cx + irx)},{_fmt(cy_top + 4)} '
        f'{_fmt(cx + irx)},{_fmt(cy_bot - 4)} {_fmt(cx + rx)},{_fmt(cy_bot)}" '
        f'fill="{c_right}" stroke="{c_str}" stroke-width="0.9"/>'
    )

    # Top rim flange (back arc visible above cutaway)
    parts.append(
        f'<path d="M{_fmt(cx - rx)},{_fmt(cy_top)} '
        f'A{_fmt(rx)},{_fmt(ry)} 0 0 1 {_fmt(cx + rx)},{_fmt(cy_top)} '
        f'L{_fmt(cx + irx)},{_fmt(cy_top + 3)} '
        f'A{_fmt(irx)},{_fmt(iry)} 0 0 0 {_fmt(cx - irx)},{_fmt(cy_top + 3)} Z" '
        f'fill="{c_top}" stroke="{c_str}" stroke-width="0.9"/>'
    )

    # 9. Inlet chute / hopper (top center) with downward flow line
    parts.append('<g data-part-step="0">')
    parts.append(_iso_cyl(ox, oy, 0, 0, 56, 19, 18, '#EFECE5', '#DDD9CF', '#B5AFA2', c_str, '0.9', gid=gid))
    in_top = iso(0, 0, 74, ox, oy)
    in_bot = iso(0, 0, 52, ox, oy)
    parts.append(
        f'<ellipse cx="{_fmt(in_top[0])}" cy="{_fmt(in_top[1])}" rx="13" ry="6.5" fill="#1E1D19" stroke="{STROKE}" stroke-width="0.8"/>'
        f'<line x1="{_fmt(in_top[0])}" y1="{_fmt(in_top[1] - 12)}" x2="{_fmt(in_bot[0])}" y2="{_fmt(in_bot[1])}" '
        f'stroke="{accent}" stroke-width="2.2" stroke-dasharray="4 4" stroke-linecap="round" class="hc-flow-line"/>'
    )
    parts.append('</g>')

    return ''.join(parts)


_MECH_BODIES = {k: _precompute_mech_body(k) for k in _THEMES}

# Hotspot anchor geometry: (target_x, target_y, pin_x, pin_y, text_x, anchor)
_MECH_PINS = (
    (184, 52,  92,  52,  76, 'end'),     # 0: Inlet chute (top-left)
    (196, 108, 92, 114,  76, 'end'),     # 1: Central spinning rotor (mid-left)
    (226, 98, 308,  66, 324, 'start'),   # 2: Stationary stator ring (top-right)
    (276, 146, 308, 166, 324, 'start'),  # 3: Outlet / drain pipe (bottom-right)
)
_MECH_DEFAULTS = ('Inlet Chute', 'Spinning Rotor', 'Stator Ring', 'Outlet Pipe')


def iso_mechanism_rig(top_y, fields, theme='mechanical', surface='light', hero_step=None, term=''):
    """Build isometric cutaway mechanism rig (400 x 214) at x=20, y=top_y."""
    theme = theme if isinstance(theme, str) else ''
    tkey = theme if theme in _THEMES else 'mechanical'
    accent = _THEMES[tkey][0]
    labels = _extract_labels(fields, _MECH_DEFAULTS)

    out = [
        f'<g transform="translate(20,{top_y})" data-rig="mechanism" data-theme="{tkey}">',
        _MECH_PLATE,
    ]
    if _valid_hero(hero_step, _MECH_PINS):
        hx, hy = _MECH_PINS[hero_step][:2]
        out.append(_hero_halo(accent, hx, hy))
    out.append(_MECH_BODIES[tkey])
    add = out.append
    _emit_pins(add, _MECH_PINS, labels, accent, surface=surface, hero_step=hero_step, size=10, wrap=14)
    add('</g>')
    return ''.join(out), _MECH_H


# ---------------------------------------------------------------------------
# PLATE 02: Isometric Thermal Loop Rig (400 x 220)
# ---------------------------------------------------------------------------
_THERM_H = 220
_THERM_PLATE = _build_plate_chrome(_THERM_H, 'PLATE 02 · THERMAL LOOP', 'ISO 2:1 · CLOSED LOOP')


def _precompute_thermal_body():
    ox, oy = 200.0, 126.0
    gid = 'hcm-therm'
    parts = [_rig_defs(gid)]
    # 1. Soft ground shadow & 4 benchtop feet
    parts.append(_iso_shadow(ox, oy, -72, -56, 144, 112, z=-16, gid=gid))
    for fx, fy in ((-68, -52), (56, -52), (-68, 40), (56, 40)):
        parts.append(_iso_box(ox, oy, fx, fy, -14, 12, 12, 8, '#71706B', '#4A473F', '#2E2C27', INK, '0.7', light=False))
    # 2. 4-tone isometric lab bench platform
    parts.append(_iso_box(ox, oy, -70, -54, -6, 140, 108, 10, '#F5F3EE', '#DDD9CF', '#B5AFA2', STROKE, '1', gid=gid))

    # 3. Closed isometric refrigerant pipe loop (connecting 4 stations)
    p_evap = iso(-46, 14, 22, ox, oy)
    p_comp = iso(-12, -36, 24, ox, oy)
    p_cond = iso(46, -14, 22, ox, oy)
    p_valv = iso(12, 36, 14, ox, oy)

    # Cold leg (Valve -> Evaporator -> Compressor) — Franchi Slate-Blue
    cold_d = f'M{_fmt(p_valv[0])},{_fmt(p_valv[1])} L{_fmt(p_evap[0])},{_fmt(p_evap[1])} L{_fmt(p_comp[0])},{_fmt(p_comp[1])}'
    # Hot leg (Compressor -> Condenser -> Valve) — Franchi Vermilion
    hot_d = f'M{_fmt(p_comp[0])},{_fmt(p_comp[1])} L{_fmt(p_cond[0])},{_fmt(p_cond[1])} L{_fmt(p_valv[0])},{_fmt(p_valv[1])}'

    parts.append('<g data-role="pipe-cold">')
    parts.append(f'<path d="{cold_d}" fill="none" stroke="#1B3B5E" stroke-width="6.5" stroke-linejoin="round" stroke-linecap="round"/>')
    parts.append(f'<path d="{cold_d}" fill="none" stroke="#5A93C9" stroke-width="3.5" stroke-linejoin="round" stroke-linecap="round"/>')
    parts.append(f'<path d="{cold_d}" fill="none" stroke="#EDF3F9" stroke-width="1.6" stroke-dasharray="5 5" class="hc-flow-line"/>')
    parts.append('</g>')

    parts.append('<g data-role="pipe-hot">')
    parts.append(f'<path d="{hot_d}" fill="none" stroke="#9A2D18" stroke-width="6.5" stroke-linejoin="round" stroke-linecap="round"/>')
    parts.append(f'<path d="{hot_d}" fill="none" stroke="#EE7A5F" stroke-width="3.5" stroke-linejoin="round" stroke-linecap="round"/>')
    parts.append(f'<path d="{hot_d}" fill="none" stroke="#FDF1EE" stroke-width="1.6" stroke-dasharray="5 5" class="hc-flow-line"/>')
    parts.append('</g>')

    # Directional flow chevrons along each pipe leg (class="hc-flow-arrow")
    for (ax, ay), (bx, by), col in (
        (p_evap, p_comp, '#2B5C8F'),
        (p_comp, p_cond, '#D94F34'),
        (p_cond, p_valv, '#D94F34'),
        (p_valv, p_evap, '#2B5C8F'),
    ):
        mx, my = (ax + bx) * 0.5, (ay + by) * 0.5
        ang = round(math.degrees(math.atan2(by - ay, bx - ax)), 1)
        parts.append(
            f'<g transform="translate({_fmt(mx)},{_fmt(my)}) rotate({ang})">'
            f'<g class="hc-flow-arrow">'
            f'<polygon points="-5,-4 5,0 -5,4 -2.5,0" fill="{col}" stroke="#FBFBF9" stroke-width="0.8"/>'
            f'</g></g>'
        )

    # 4. Isometric Compressor Cylinder (top)
    parts.append('<g data-role="compressor" data-part-step="1">')
    parts.append(_iso_cyl(ox, oy, -12, -36, 4, 17, 30, '#EFECE5', '#B5AFA2', '#837B6D', STROKE, '0.9', gid=gid))
    # Cooling rib & top cap
    c_top = iso(-12, -36, 34, ox, oy)
    parts.append(f'<ellipse cx="{_fmt(c_top[0])}" cy="{_fmt(c_top[1])}" rx="9" ry="4.5" fill="{STROKE}" stroke="{INK}" stroke-width="0.7"/>')
    parts.append('</g>')

    # 5. Slate-Blue Evaporator Coil Block (left, data-role="coil-cold")
    parts.append('<g data-role="coil-cold" data-part-step="0">')
    parts.append(_iso_box(ox, oy, -60, 0, 4, 28, 28, 30, '#BDD2E7', '#5A93C9', '#2B5C8F', '#1B3B5E', '0.95', gid=gid))
    # Parallel isometric heat-exchange fins on top
    for off in (6, 12, 18, 24):
        fa = iso(-60 + off, 2, 34, ox, oy)
        fb = iso(-60 + off, 26, 34, ox, oy)
        parts.append(f'<line x1="{_fmt(fa[0])}" y1="{_fmt(fa[1])}" x2="{_fmt(fb[0])}" y2="{_fmt(fb[1])}" stroke="#1B3B5E" stroke-width="1"/>')
    parts.append('</g>')

    # 6. Vermilion Condenser Coil Block (right, data-role="coil-hot")
    parts.append('<g data-role="coil-hot" data-part-step="2">')
    parts.append(_iso_box(ox, oy, 32, -28, 4, 28, 28, 30, '#F3C4B9', '#EE7A5F', '#D94F34', '#9A2D18', '0.95', gid=gid))
    for off in (6, 12, 18, 24):
        fa = iso(32 + off, -26, 34, ox, oy)
        fb = iso(32 + off, -2, 34, ox, oy)
        parts.append(f'<line x1="{_fmt(fa[0])}" y1="{_fmt(fa[1])}" x2="{_fmt(fb[0])}" y2="{_fmt(fb[1])}" stroke="#9A2D18" stroke-width="1"/>')
    parts.append('</g>')

    # 7. Expansion Valve Block (bottom) — Meridian Ochre
    parts.append('<g data-role="valve" data-part-step="3">')
    parts.append(_iso_box(ox, oy, 2, 26, 4, 20, 20, 16, '#F5DFB8', '#DE8A1D', '#C97A14', '#854D09', '0.9', gid=gid))
    vx, vy = iso(12, 36, 20, ox, oy)
    parts.append(
        f'<line x1="{_fmt(vx)}" y1="{_fmt(vy)}" x2="{_fmt(vx)}" y2="{_fmt(vy - 9)}" stroke="#6E3F07" stroke-width="2"/>'
        f'<ellipse cx="{_fmt(vx)}" cy="{_fmt(vy - 9)}" rx="8" ry="4" fill="#F0D2A2" stroke="#854D09" stroke-width="1"/>'
    )
    parts.append('</g>')

    return ''.join(parts)


_THERM_BODY = _precompute_thermal_body()

_THERM_PINS = (
    (138, 108,  88, 108,  77, 'end',   '#2B5C8F'),  # 0: Evaporator (left)
    (224,  68, 128,  52, 112, 'end',   INK_2),      # 1: Compressor (top)
    (264, 108, 312, 108, 328, 'start', '#D94F34'),  # 2: Condenser (right)
    (176, 152, 286, 178, 302, 'start', '#C97A14'),  # 3: Expansion Valve (bottom)
)
_THERM_DEFAULTS = ('Evaporator', 'Compressor', 'Condenser', 'Expansion Valve')
_THERM_SLOT_KWS = (
    ('evapor', 'outdoor coil', 'outdoor'),
    ('compress',),
    ('condens', 'indoor coil', 'indoor'),
    ('valve', 'expansion', 'throttle'),
)


def _thermal_slot_assignment(labels):
    """Assign 4 planner labels onto physical thermal-loop pins by keyword.

    Returns ``order`` where ``order[slot]`` is the original index of the label
    placed on that physical pin, or ``None`` when the labels cannot fill all
    four pins. Keyword-matched labels keep their semantic pin (evaporator left,
    compressor top, condenser right, valve bottom); the rest fill free pins in
    planner order.
    """
    if len(labels) != 4:
        return None
    slots = [None] * 4
    used = [False] * 4
    for i, lbl in enumerate(labels):
        low = (lbl or '').lower()
        for slot, kws in enumerate(_THERM_SLOT_KWS):
            if slots[slot] is None and any(k in low for k in kws):
                slots[slot] = i
                used[i] = True
                break
    for slot in range(4):
        if slots[slot] is None:
            for i in range(4):
                if not used[i]:
                    slots[slot] = i
                    used[i] = True
                    break
    if any(x is None for x in slots):
        return None
    return slots


def _remap_thermal_labels(labels, hero_step):
    """Map 4 planner labels onto physical thermal-loop pins by keyword; remap hero_step."""
    order = _thermal_slot_assignment(labels)
    if order is None:
        return labels, hero_step
    if isinstance(hero_step, int) and hero_step in order:
        hero_step = order.index(hero_step)
    return [labels[i] for i in order], hero_step


def thermal_pin_order(fields):
    """Physical pin order for a 4-step thermal rig: ``order[slot] = step index``.

    The thermal rig pins components to physical slots (evaporator left,
    compressor top, condenser right, valve bottom) regardless of the planner's
    input order. Every step-indexed structure rendered beside the rig — detail
    cards, payload item lists, step controls, hero highlights — must apply this
    same permutation so a hotspot (``data-step`` = slot) always opens its own
    component. Returns ``None`` when the fields are not a 4-slot thermal loop.
    """
    labels = _extract_labels(fields, _THERM_DEFAULTS)
    return _thermal_slot_assignment(labels)


def _as_mapping(item):
    """Unpack either a dict or a frozen tuple of (key, value) pairs."""
    if isinstance(item, dict):
        return item
    if isinstance(item, tuple) and item and isinstance(item[0], tuple) and len(item[0]) == 2:
        return dict(item)
    return None


def iso_thermal_rig(top_y, fields, theme='thermal', modes=None, surface='light', hero_step=None, term=''):
    """Build isometric thermal loop rig (400 x 220) at x=20, y=top_y."""
    theme = theme if isinstance(theme, str) else ''
    tkey = theme if theme in _THEMES else 'thermal'
    reversible = bool(modes and isinstance(modes, (list, tuple)) and len(modes) >= 2)
    rev_attr = 'true' if reversible else 'false'
    labels = _extract_labels(fields, _THERM_DEFAULTS)
    labels, hero_step = _remap_thermal_labels(labels, hero_step)
    esc = _XML_ESC

    out = [
        f'<g transform="translate(20,{top_y})" data-rig="thermal" data-theme="{tkey}" data-reversible="{rev_attr}">',
        _THERM_PLATE,
    ]
    if _valid_hero(hero_step, _THERM_PINS):
        hx, hy = _THERM_PINS[hero_step][:2]
        out.append(_hero_halo(_THEMES[tkey][0], hx, hy, 30, 17))
    out.append(_THERM_BODY)
    add = out.append

    if reversible:
        d0 = _as_mapping(modes[0])
        d1 = _as_mapping(modes[1])
        m0 = str(d0.get('name', 'Heating')) if d0 else str(modes[0])
        m1 = str(d1.get('name', 'Cooling')) if d1 else str(modes[1])
        if m0.lower().endswith(' mode') and m1.lower().endswith(' mode'):
            m0, m1 = m0[:-5], m1[:-5]
        badge_txt = f'{m0[:12]} ⇄ {m1[:12]}'.translate(esc)
        add(
            f'<rect x="262" y="25" width="126" height="18" rx="4" fill="#181816"/>'
            f'<text x="325" y="37" text-anchor="middle" font-family="{_FONT_MONO}" font-size="8.8" font-weight="700" fill="#FBFBF9">{badge_txt}</text>'
        )

    _emit_pins(add, _THERM_PINS, labels, _THEMES[tkey][0], surface=surface, hero_step=hero_step, size=10, wrap=13)

    add('</g>')
    return ''.join(out), _THERM_H


# ---------------------------------------------------------------------------
# PLATE 03: Isometric States Telemetry Console (400 x 214)
# ---------------------------------------------------------------------------
_STATES_H = 224
_STATES_PLATE = _build_plate_chrome(_STATES_H, 'PLATE 03 · TELEMETRY BENCH', 'ISO 2:1 · DIAL')
_DIAL_CX = 114
_DIAL_CY = 104


def _precompute_states_body():
    parts = [_rig_defs('hcm-states')]
    # 1. Soft benchtop shadow + 4 instrument feet
    parts.append(f'<ellipse cx="200" cy="176" rx="160" ry="18" fill="url(#hcm-states-ss)"/>')
    for fx in (58, 124, 272, 338):
        parts.append(
            f'<rect x="{fx}" y="168" width="16" height="9" rx="2" fill="{INK_2}" stroke="{INK}" stroke-width="0.8"/>'
        )
    # 2. 4-tone isometric-beveled instrument console housing (warm brushed-stone chassis)
    # Top sunlit deck (isometric perspective trapezoid)
    parts.append(
        f'<polygon points="46,48 354,48 370,62 30,62" fill="#F5F3EE" stroke="{STROKE}" stroke-width="1" stroke-linejoin="round"/>'
    )
    # Rim highlight along the lit top deck edge
    parts.append(
        '<path d="M30,62 L46,48 L354,48" fill="none" stroke="#FFFFFF" stroke-opacity="0.55" stroke-width="1.1" stroke-linejoin="round" stroke-linecap="round"/>'
    )
    # Right shaded side cheek
    parts.append(
        f'<polygon points="354,48 370,62 370,168 354,158" fill="#B5AFA2" stroke="{STROKE}" stroke-width="1" stroke-linejoin="round"/>'
    )
    # Front-left main instrument panel
    parts.append(
        f'<rect x="30" y="62" width="324" height="106" rx="3" fill="#E5E1D8" stroke="{STROKE}" stroke-width="1.1"/>'
    )
    # Recessed inner faceplate
    parts.append(
        f'<rect x="38" y="70" width="308" height="90" rx="2.5" fill="#FBFBF9" stroke="#C4BEB1" stroke-width="0.9"/>'
    )

    # 3. Analog Dial Gauge on left half of console (center _DIAL_CX, _DIAL_CY)
    cx, cy = _DIAL_CX, _DIAL_CY
    parts.append(f'<circle cx="{cx}" cy="{cy}" r="39" fill="#DDD9CF" stroke="{STROKE}" stroke-width="1.2"/>')
    parts.append(f'<circle cx="{cx}" cy="{cy}" r="34" fill="#FFFFFF" stroke="#B5AFA2" stroke-width="0.9"/>')
    # Colored threshold arcs (Meridian Teal -> Ochre -> Franchi Vermilion)
    parts.append(
        f'<path d="M{cx - 24},{cy + 16} A29,29 0 0 1 {cx - 10},{cy - 27}" fill="none" stroke="#0F8C8C" stroke-width="3" stroke-linecap="round"/>'
        f'<path d="M{cx - 7},{cy - 28} A29,29 0 0 1 {cx + 15},{cy - 25}" fill="none" stroke="#DE8A1D" stroke-width="3" stroke-linecap="round"/>'
        f'<path d="M{cx + 18},{cy - 23} A29,29 0 0 1 {cx + 24},{cy + 16}" fill="none" stroke="#D94F34" stroke-width="3" stroke-linecap="round"/>'
    )
    # Radial tick marks from -120° to +120° (0° = straight up)
    for deg in range(-120, 121, 20):
        rad = math.radians(deg - 90)
        is_major = (deg % 40 == 0)
        r_out = 31.0
        r_in = 24.5 if is_major else 27.5
        x1 = cx + r_in * math.cos(rad)
        y1 = cy + r_in * math.sin(rad)
        x2 = cx + r_out * math.cos(rad)
        y2 = cy + r_out * math.sin(rad)
        sw = '1.3' if is_major else '0.8'
        col = INK if is_major else '#A39E93'
        parts.append(f'<line x1="{_fmt(x1)}" y1="{_fmt(y1)}" x2="{_fmt(x2)}" y2="{_fmt(y2)}" stroke="{col}" stroke-width="{sw}"/>')

    # 4. Recessed dark-ink monospace telemetry readout display (right half)
    # (the header text is content-derived and emitted per call in iso_states_console)
    parts.append(
        '<rect x="174" y="76" width="164" height="74" rx="3" fill="#181816" stroke="#3D3830" stroke-width="1.2"/>'
        '<line x1="180" y1="93" x2="332" y2="93" stroke="#2F2E2A" stroke-width="0.8"/>'
    )
    return ''.join(parts)


_STATES_BODY = _precompute_states_body()
_STATES_DEFAULTS = ('Stage 1', 'Stage 2', 'Stage 3', 'Stage 4')


def _states_header(term, gauges):
    hdr = (term or '').strip().upper() if isinstance(term, str) else ''
    if not hdr and gauges and isinstance(gauges, (list, tuple)):
        g0 = _as_mapping(gauges[0])
        if g0 is not None:
            hdr = str(g0.get('label') or '').strip().upper()
    if not hdr:
        hdr = 'LIVE TELEMETRY'
    return hdr[:22]


def iso_states_console(top_y, fields, gauges=None, theme='bio', term='', surface='light', hero_step=None):
    """Build isometric telemetry console with analog dial gauge (400 x 214) at x=20, y=top_y."""
    theme = theme if isinstance(theme, str) else ''
    tkey = theme if theme in _THEMES else 'bio'
    labels = _extract_labels(fields, _STATES_DEFAULTS)
    n = max(1, len(labels))
    esc = _XML_ESC
    lbl_attrs = _label_attrs(surface)

    # Compute dial needle angles (deg, 0 = straight up, range [-120, +120])
    dial_label = (term.strip().upper()[:12] if isinstance(term, str) and term.strip() else 'INDEX')
    angles = []
    if gauges and isinstance(gauges, (list, tuple)):
        g0 = _as_mapping(gauges[0])
        if g0 is not None:
            dial_label = str(g0.get('label') or dial_label)[:12].upper()
            vals = g0.get('values')
            if not isinstance(vals, (list, tuple)):
                vals = ()
            for v in vals[:n]:
                try:
                    fv = float(v)
                except (TypeError, ValueError, OverflowError):
                    fv = 50.0
                if fv != fv or fv in (float('inf'), float('-inf')):
                    fv = 50.0
                fv = 0.0 if fv < 0.0 else (100.0 if fv > 100.0 else fv)
                angles.append(round(-120.0 + fv * 2.4, 1))
    if len(angles) < n:
        if n == 1:
            angles = [0.0]
        else:
            step = 200.0 / (n - 1)
            angles = [round(-100.0 + i * step, 1) for i in range(n)]

    angles_csv = ','.join(_fmt(a) for a in angles)
    init_angle = _fmt(angles[0])

    out = [
        f'<g transform="translate(20,{top_y})" data-rig="states" data-theme="{tkey}">',
        _STATES_PLATE,
        _STATES_BODY,
        # Content-derived LCD header
        f'<text data-role="lcd-header" x="182" y="88" font-family="{_FONT_MONO}" font-size="9" font-weight="700" '
        f'fill="#B5AFA2" letter-spacing="0.5">{_states_header(term, gauges).translate(esc)}</text>',
        # Dial gauge label under center
        f'<text x="{_DIAL_CX}" y="{_DIAL_CY + 24}" text-anchor="middle" font-family="{_FONT_MONO}" '
        f'font-size="9" font-weight="700" fill="{INK_2}">{dial_label.translate(esc)}</text>',
        # Rotatable dial needle translated to (_DIAL_CX, _DIAL_CY) with local (0, 0) pivot
        f'<g transform="translate({_DIAL_CX},{_DIAL_CY})">'
        f'<g class="hc-needle" data-gauge-needle="0" data-angles="{angles_csv}" '
        f'style="transform-origin:0 0;transform:rotate({init_angle}deg)">'
        f'<polygon points="-2.2,6 0,-27 2.2,6" '
        f'fill="#D94F34" stroke="#9A2D18" stroke-width="0.6"/>'
        f'<circle cx="0" cy="0" r="4.8" fill="#181816" stroke="{INK}" stroke-width="0.9"/>'
        f'<circle cx="0" cy="0" r="1.8" fill="#F5F3EE"/>'
        f'</g></g>',
    ]
    add = out.append

    # Monospace readout display rows (up to 3 gauges or fallback stage summary)
    if gauges and isinstance(gauges, (list, tuple)):
        for idx, g_raw in enumerate(gauges[:3]):
            g = _as_mapping(g_raw)
            if g is None:
                continue
            glbl = str(g.get('label') or f'CH {idx + 1}')[:11].translate(esc)
            gvals = g.get('values')
            if not isinstance(gvals, (list, tuple)) or not gvals:
                gvals = [50]
            v0 = gvals[0]
            try:
                fv0 = float(v0)
                if fv0 != fv0 or fv0 in (float('inf'), float('-inf')):
                    raise ValueError
                bar_w = max(4, min(58, int(fv0 * 0.58)))
            except (TypeError, ValueError, OverflowError):
                bar_w = 24
            v0_txt = str(v0).translate(esc)
            col = _GAUGE_COLORS[idx % 3]
            ry = 107 + idx * 17
            add(
                f'<text x="182" y="{ry}" font-family="{_FONT_MONO}" font-size="9" fill="#DDD9CF">{glbl}</text>'
                f'<rect x="254" y="{ry - 7}" width="58" height="6" rx="1.5" fill="#2F2E2A"/>'
                f'<rect x="254" y="{ry - 7}" width="{bar_w}" height="6" rx="1.5" fill="{col}"/>'
                f'<text x="332" y="{ry}" text-anchor="end" font-family="{_FONT_MONO}" font-size="9" font-weight="700" fill="{col}">{v0_txt}</text>'
            )
    else:
        for idx, lbl in enumerate(labels[:3]):
            ry = 107 + idx * 17
            col = _GAUGE_COLORS[idx % 3]
            short = lbl[:16].translate(esc)
            add(
                f'<text x="182" y="{ry}" font-family="{_FONT_MONO}" font-size="9" fill="{col}">0{idx + 1} · {short}</text>'
            )

    # Coupled stage indicator LEDs along bottom rail (x=24..376)
    slot_w = 352.0 / n
    for i, lbl in enumerate(labels):
        lx = 24.0 + slot_w * (i + 0.5)
        led_fill = '#0F8C8C' if i == 0 else '#EFECE5'
        led_stroke = '#0B5E5E' if i == 0 else INK_3
        led_txt = '#FFFFFF' if i == 0 else INK
        w1, w2 = _wrap_label(lbl, 14)
        is_hero = hero_step == i
        hero_cls = ' hc-hero' if is_hero else ''
        hero_attr = ' data-hero="1"' if is_hero else ''
        add(
            f'<g class="hc-node{hero_cls}" data-step="{i}" data-role="hotspot" data-part-step="{i}" data-order="{i}"{hero_attr}>'
            f'<rect class="hc-led" x="{_fmt(lx - 9)}" y="183" width="18" height="14" rx="3.5" fill="{led_fill}" stroke="{led_stroke}" stroke-width="1.2"/>'
            f'<text x="{_fmt(lx)}" y="193.2" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" fill="{led_txt}">0{i + 1}</text>'
            f'<text x="{_fmt(lx)}" y="204" text-anchor="middle" font-family="{_FONT_SANS}" font-size="10" font-weight="600" {lbl_attrs}>{w1.translate(esc)}</text>'
            + (f'<text x="{_fmt(lx)}" y="215" text-anchor="middle" font-family="{_FONT_SANS}" font-size="10" font-weight="600" {lbl_attrs}>{w2.translate(esc)}</text>' if w2 else '')
            + '</g>'
        )

    add('</g>')
    return ''.join(out), _STATES_H
