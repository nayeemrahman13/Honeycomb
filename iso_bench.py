"""Blazing-fast pure-Python stdlib isometric benchtop instrument SVG builders.

Zero ElementTree, zero regex on the hot path. Uses exact 2:1 isometric
projection ``iso(x, y, z)`` and precomputed geometry templates so each builder
runs in single-digit microseconds.

All 3 builders return ``(svg_fragment_str, height_int)`` for a 400px-wide
technical reference plate placed at ``x=20, y=top_y`` inside a 440px canvas.
"""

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


def _iso_box(ox, oy, x, y, z, dx, dy, dz, top, left, right, stroke='#4A473F', sw='0.9'):
    """4-tone shaded isometric box in strict painter's order (left, right, top)."""
    p000 = iso(x, y, z, ox, oy)
    p100 = iso(x + dx, y, z, ox, oy)
    p010 = iso(x, y + dy, z, ox, oy)
    p110 = iso(x + dx, y + dy, z, ox, oy)
    p001 = iso(x, y, z + dz, ox, oy)
    p101 = iso(x + dx, y, z + dz, ox, oy)
    p011 = iso(x, y + dy, z + dz, ox, oy)
    p111 = iso(x + dx, y + dy, z + dz, ox, oy)
    # Front-left face (+y), Front-right face (+x), Top face (+z)
    return (
        f'<polygon points="{_pts((p010, p110, p111, p011))}" fill="{left}" stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="round"/>'
        f'<polygon points="{_pts((p100, p110, p111, p101))}" fill="{right}" stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="round"/>'
        f'<polygon points="{_pts((p001, p101, p111, p011))}" fill="{top}" stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="round"/>'
    )


def _iso_shadow(ox, oy, x, y, dx, dy, z=0.0, opacity='0.08'):
    p0 = iso(x, y, z, ox, oy)
    p1 = iso(x + dx, y, z, ox, oy)
    p2 = iso(x + dx, y + dy, z, ox, oy)
    p3 = iso(x, y + dy, z, ox, oy)
    return f'<polygon points="{_pts((p0, p1, p2, p3))}" fill="#14130F" fill-opacity="{opacity}"/>'


def _iso_cyl(ox, oy, cx, cy, z, rx, h, top, body_l, body_r, stroke='#4A473F', sw='0.9'):
    """4-tone isometric vertical cylinder (2:1 ellipse ratio ry = 0.5 * rx)."""
    sx, sy_bot = iso(cx, cy, z, ox, oy)
    sy_top = sy_bot - h
    ry = rx * 0.5
    x_l, x_r = sx - rx, sx + rx
    # Left half lit, right half shaded, top cap sunlit
    return (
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
        f'<ellipse cx="{_fmt(sx)}" cy="{_fmt(sy_top)}" rx="{_fmt(rx)}" ry="{_fmt(ry)}" '
        f'fill="{top}" stroke="{stroke}" stroke-width="{sw}"/>'
    )


def _build_plate_chrome(h, plate_tag, spec_tag='ISO 2:1 · REF'):
    """Precompute technical reference plate (400 x h) with 16px grid & corner brackets."""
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
        f'<rect x="0" y="0" width="400" height="{h}" rx="6" fill="#FBFBF9" stroke="#D6D1C6" stroke-width="1"/>'
        f'<path d="{grid_d}" fill="none" stroke="#E9E5DC" stroke-width="0.6" stroke-opacity="0.8"/>'
        f'<path d="{br}" fill="none" stroke="#71706B" stroke-width="1.2" stroke-linecap="square"/>'
        f'<rect x="14" y="9" width="4" height="10" rx="1" fill="#181816"/>'
        f'<text x="23" y="17.5" font-family="{_FONT_MONO}" font-size="8.6" font-weight="700" '
        f'fill="#14130F" letter-spacing="0.55">{plate_tag}</text>'
        f'<text x="384" y="17.5" text-anchor="end" font-family="{_FONT_MONO}" font-size="8.5" '
        f'fill="#71706B" letter-spacing="0.4">{spec_tag}</text>'
    )


# ---------------------------------------------------------------------------
# Theme palettes (Taste Labs Meridian + Franchi + Toneform visual system)
# ---------------------------------------------------------------------------
# (accent, accent_light, accent_dark, chassis_top, chassis_left, chassis_right, stroke)
_THEMES = {
    'mechanical': ('#C97A14', '#FDF5E9', '#854D09', '#F5F3EE', '#DDD9CF', '#B5AFA2', '#4A473F'),
    'thermal':    ('#D94F34', '#FDF1EE', '#9A2D18', '#F5F3EE', '#DDD9CF', '#B5AFA2', '#4A473F'),
    'wave':       ('#7B4FD1', '#F4F0FC', '#4E2B96', '#F5F3EE', '#DDD9CF', '#B5AFA2', '#4A473F'),
    'electro':    ('#2E63F1', '#EEF3FE', '#1C3FA8', '#F5F3EE', '#DDD9CF', '#B5AFA2', '#4A473F'),
    'bio':        ('#0F8C8C', '#EBF7F7', '#0B5E5E', '#F3F7F5', '#D6DFDB', '#AEBCB6', '#4A473F'),
}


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
        if len(lbl) > 16:
            lbl = lbl[:15] + '…'
        out.append(lbl)
    return out


# ---------------------------------------------------------------------------
# PLATE 01: Isometric Cutaway Mechanism Rig (400 x 214)
# ---------------------------------------------------------------------------
_MECH_H = 214
_MECH_PLATE = _build_plate_chrome(_MECH_H, 'PLATE 01 · CUTAWAY RIG', 'ISO 2:1 · CUTAWAY')


def _precompute_mech_body(theme_key):
    accent, accent_lt, accent_dk, c_top, c_left, c_right, c_str = _THEMES[theme_key]
    ox, oy = 196.0, 128.0
    parts = []
    # 1. Ground shadow under benchtop feet
    parts.append(_iso_shadow(ox, oy, -44, -44, 92, 92, z=-14, opacity='0.08'))
    # 2. Four isometric benchtop rubber feet (back-to-front painter's order)
    for fx, fy in ((-40, -40), (28, -40), (-40, 28), (28, 28)):
        parts.append(_iso_box(ox, oy, fx, fy, -12, 12, 12, 8, '#71706B', '#4A473F', '#2E2C27', '#14130F', '0.7'))
    # 3. 4-tone isometric footed base plinth
    parts.append(_iso_box(ox, oy, -42, -42, -4, 84, 84, 14, c_top, c_left, c_right, c_str, '1'))
    # Base mounting bolts (top deck corners)
    for bx, by in ((-33, -33), (33, -33), (-33, 33), (33, 33)):
        bsx, bsy = iso(bx, by, 10, ox, oy)
        parts.append(f'<circle cx="{_fmt(bsx)}" cy="{_fmt(bsy)}" r="2.2" fill="#B5AFA2" stroke="#4A473F" stroke-width="0.6"/>')

    # 4. Outlet / drain pipe exiting right (+x) with animated flow line
    p_out_a = iso(36, 4, 24, ox, oy)
    p_out_b = iso(78, 4, 24, ox, oy)
    p_out_c = iso(92, 4, 10, ox, oy)
    pipe_d = f'M{_fmt(p_out_a[0])},{_fmt(p_out_a[1])} L{_fmt(p_out_b[0])},{_fmt(p_out_b[1])} L{_fmt(p_out_c[0])},{_fmt(p_out_c[1])}'
    parts.append(f'<path d="{pipe_d}" fill="none" stroke="#4A473F" stroke-width="11" stroke-linecap="round" stroke-linejoin="round"/>')
    parts.append(f'<path d="{pipe_d}" fill="none" stroke="#DDD9CF" stroke-width="8.5" stroke-linecap="round" stroke-linejoin="round"/>')
    parts.append(f'<path d="{pipe_d}" fill="none" stroke="{accent}" stroke-width="2.4" stroke-dasharray="5 5" stroke-linecap="round" class="hc-flow-line"/>')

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
    # Recessed dark interior cavity (cutaway opening)
    parts.append(
        f'<path d="M{_fmt(cx - irx)},{_fmt(cy_top + 4)} L{_fmt(cx - irx)},{_fmt(cy_bot - 4)} '
        f'A{_fmt(irx)},{_fmt(iry)} 0 0 0 {_fmt(cx + irx)},{_fmt(cy_bot - 4)} '
        f'L{_fmt(cx + irx)},{_fmt(cy_top + 4)} Z" '
        f'fill="#1E1D19" stroke="#14130F" stroke-width="0.8"/>'
    )

    # 6. Stationary outer shredder / stator ring (toothed lugs around inner wall)
    parts.append('<g data-role="stator">')
    parts.append(
        f'<ellipse cx="{_fmt(cx)}" cy="{_fmt(cy_bot - 12)}" rx="{_fmt(irx)}" ry="{_fmt(iry)}" '
        f'fill="#34322C" stroke="#71706B" stroke-width="1.2"/>'
    )
    # Discrete stator teeth along the visible inner arc
    for ang_deg in (-155, -125, -90, -55, -25, 10, 170):
        import math
        rad = math.radians(ang_deg)
        tx = cx + (irx - 3.5) * math.cos(rad)
        ty = (cy_bot - 14) + (iry - 2.0) * math.sin(rad)
        parts.append(
            f'<rect x="{_fmt(tx - 2.2)}" y="{_fmt(ty - 6)}" width="4.4" height="10" rx="1" '
            f'fill="#B5AFA2" stroke="#14130F" stroke-width="0.6"/>'
        )
    parts.append('</g>')

    # 7. Spinning central rotor / impeller disc (translated to (rcx, rcy), local (0, 0) pivot)
    rcx, rcy = cx, cy_bot - 10.0
    parts.append(
        f'<g transform="translate({_fmt(rcx)},{_fmt(rcy)})">'
        f'<g class="hc-spin" data-role="rotor" style="transform-origin:0 0">'
        f'<ellipse cx="0" cy="0" rx="24" ry="12" fill="{accent_lt}" stroke="{accent_dk}" stroke-width="1.2"/>'
        f'<line x1="-20" y1="0" x2="20" y2="0" stroke="{accent}" stroke-width="2.4" stroke-linecap="round"/>'
        f'<line x1="0" y1="-10" x2="0" y2="10" stroke="{accent}" stroke-width="2.4" stroke-linecap="round"/>'
        f'<circle cx="-14" cy="-4" r="3.4" fill="{accent}" stroke="{accent_dk}" stroke-width="0.8"/>'
        f'<circle cx="14" cy="4" r="3.4" fill="{accent}" stroke="{accent_dk}" stroke-width="0.8"/>'
        f'<circle cx="0" cy="0" r="5" fill="#4A473F" stroke="#14130F" stroke-width="0.9"/>'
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
    parts.append(_iso_cyl(ox, oy, 0, 0, 56, 19, 18, '#EFECE5', '#DDD9CF', '#B5AFA2', c_str, '0.9'))
    in_top = iso(0, 0, 74, ox, oy)
    in_bot = iso(0, 0, 52, ox, oy)
    parts.append(
        f'<ellipse cx="{_fmt(in_top[0])}" cy="{_fmt(in_top[1])}" rx="13" ry="6.5" fill="#1E1D19" stroke="#4A473F" stroke-width="0.8"/>'
        f'<line x1="{_fmt(in_top[0])}" y1="{_fmt(in_top[1] - 12)}" x2="{_fmt(in_bot[0])}" y2="{_fmt(in_bot[1])}" '
        f'stroke="{accent}" stroke-width="2.2" stroke-dasharray="4 4" stroke-linecap="round" class="hc-flow-line"/>'
    )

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


def iso_mechanism_rig(top_y, fields, theme='mechanical'):
    """Build isometric cutaway mechanism rig (400 x 214) at x=20, y=top_y."""
    theme = theme if isinstance(theme, str) else ''
    tkey = theme if theme in _THEMES else 'mechanical'
    accent = _THEMES[tkey][0]
    labels = _extract_labels(fields, _MECH_DEFAULTS)
    esc = _XML_ESC

    out = [
        f'<g transform="translate(20,{top_y})" data-rig="mechanism" data-theme="{tkey}">',
        _MECH_PLATE,
        _MECH_BODIES[tkey],
    ]
    add = out.append
    for i, lbl in enumerate(labels):
        tx, ty, px, py, lx, anchor = _MECH_PINS[i]
        # Clamp label text length so it always stays inside [8, 392]
        short = lbl[:12] + ('…' if len(lbl) > 12 else '')
        add(
            f'<g class="hc-node" data-step="{i}" data-role="hotspot">'
            f'<line x1="{tx}" y1="{ty}" x2="{px}" y2="{py}" stroke="#71706B" stroke-width="1" stroke-dasharray="2.5 2"/>'
            f'<circle cx="{tx}" cy="{ty}" r="2.6" fill="{accent}"/>'
            f'<rect x="{px - 10}" y="{py - 9.5}" width="20" height="19" rx="4" fill="#FFFFFF" stroke="{accent}" stroke-width="1.4"/>'
            f'<text x="{px}" y="{py + 3.4}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9.2" font-weight="700" fill="#14130F">0{i + 1}</text>'
            f'<text x="{lx}" y="{py + 3.4}" text-anchor="{anchor}" font-family="{_FONT_SANS}" font-size="9.2" font-weight="600" fill="#4A473F">{short.translate(esc)}</text>'
            f'</g>'
        )
    add('</g>')
    return ''.join(out), _MECH_H


# ---------------------------------------------------------------------------
# PLATE 02: Isometric Thermal Loop Rig (400 x 220)
# ---------------------------------------------------------------------------
_THERM_H = 220
_THERM_PLATE = _build_plate_chrome(_THERM_H, 'PLATE 02 · THERMAL LOOP', 'ISO 2:1 · CLOSED LOOP')


def _precompute_thermal_body():
    ox, oy = 200.0, 126.0
    parts = []
    # 1. Ground shadow & 4 benchtop feet
    parts.append(_iso_shadow(ox, oy, -72, -56, 144, 112, z=-16, opacity='0.08'))
    for fx, fy in ((-68, -52), (56, -52), (-68, 40), (56, 40)):
        parts.append(_iso_box(ox, oy, fx, fy, -14, 12, 12, 8, '#71706B', '#4A473F', '#2E2C27', '#14130F', '0.7'))
    # 2. 4-tone isometric lab bench platform
    parts.append(_iso_box(ox, oy, -70, -54, -6, 140, 108, 10, '#F5F3EE', '#DDD9CF', '#B5AFA2', '#4A473F', '1'))

    # 3. Closed isometric refrigerant pipe loop (connecting 4 stations)
    # Station coords in isometric 3D:
    #   Evaporator (left):    (-46,  14, 18) -> screen ~ (140, 116)
    #   Compressor (top):     (-12, -36, 22) -> screen ~ (224, 80)
    #   Condenser (right):    ( 46, -14, 18) -> screen ~ (260, 116)
    #   Expansion Valve (bot):( 12,  36, 14) -> screen ~ (176, 146)
    p_evap = iso(-46, 14, 22, ox, oy)
    p_comp = iso(-12, -36, 24, ox, oy)
    p_cond = iso(46, -14, 22, ox, oy)
    p_valv = iso(12, 36, 14, ox, oy)

    # Cold leg (Valve -> Evaporator -> Compressor) — Franchi Slate-Blue
    cold_d = f'M{_fmt(p_valv[0])},{_fmt(p_valv[1])} L{_fmt(p_evap[0])},{_fmt(p_evap[1])} L{_fmt(p_comp[0])},{_fmt(p_comp[1])}'
    # Hot leg (Compressor -> Condenser -> Valve) — Franchi Vermilion
    hot_d = f'M{_fmt(p_comp[0])},{_fmt(p_comp[1])} L{_fmt(p_cond[0])},{_fmt(p_cond[1])} L{_fmt(p_valv[0])},{_fmt(p_valv[1])}'

    parts.append(f'<g data-role="pipe-cold">')
    parts.append(f'<path d="{cold_d}" fill="none" stroke="#1B3B5E" stroke-width="6.5" stroke-linejoin="round" stroke-linecap="round"/>')
    parts.append(f'<path d="{cold_d}" fill="none" stroke="#5A93C9" stroke-width="3.5" stroke-linejoin="round" stroke-linecap="round"/>')
    parts.append(f'<path d="{cold_d}" fill="none" stroke="#EDF3F9" stroke-width="1.6" stroke-dasharray="5 5" class="hc-flow-line"/>')
    parts.append('</g>')

    parts.append(f'<g data-role="pipe-hot">')
    parts.append(f'<path d="{hot_d}" fill="none" stroke="#9A2D18" stroke-width="6.5" stroke-linejoin="round" stroke-linecap="round"/>')
    parts.append(f'<path d="{hot_d}" fill="none" stroke="#EE7A5F" stroke-width="3.5" stroke-linejoin="round" stroke-linecap="round"/>')
    parts.append(f'<path d="{hot_d}" fill="none" stroke="#FDF1EE" stroke-width="1.6" stroke-dasharray="5 5" class="hc-flow-line"/>')
    parts.append('</g>')

    # Directional flow chevrons along each pipe leg (class="hc-flow-arrow")
    import math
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
    parts.append('<g data-role="compressor">')
    parts.append(_iso_cyl(ox, oy, -12, -36, 4, 17, 30, '#EFECE5', '#B5AFA2', '#837B6D', '#4A473F', '0.9'))
    # Cooling rib & top cap
    c_top = iso(-12, -36, 34, ox, oy)
    parts.append(f'<ellipse cx="{_fmt(c_top[0])}" cy="{_fmt(c_top[1])}" rx="9" ry="4.5" fill="#4A473F" stroke="#14130F" stroke-width="0.7"/>')
    parts.append('</g>')

    # 5. Slate-Blue Evaporator Coil Block (left, data-role="coil-cold")
    parts.append('<g data-role="coil-cold">')
    parts.append(_iso_box(ox, oy, -60, 0, 4, 28, 28, 30, '#BDD2E7', '#5A93C9', '#2B5C8F', '#1B3B5E', '0.95'))
    # Parallel isometric heat-exchange fins on top
    for off in (6, 12, 18, 24):
        fa = iso(-60 + off, 2, 34, ox, oy)
        fb = iso(-60 + off, 26, 34, ox, oy)
        parts.append(f'<line x1="{_fmt(fa[0])}" y1="{_fmt(fa[1])}" x2="{_fmt(fb[0])}" y2="{_fmt(fb[1])}" stroke="#1B3B5E" stroke-width="1"/>')
    parts.append('</g>')

    # 6. Vermilion Condenser Coil Block (right, data-role="coil-hot")
    parts.append('<g data-role="coil-hot">')
    parts.append(_iso_box(ox, oy, 32, -28, 4, 28, 28, 30, '#F3C4B9', '#EE7A5F', '#D94F34', '#9A2D18', '0.95'))
    for off in (6, 12, 18, 24):
        fa = iso(32 + off, -26, 34, ox, oy)
        fb = iso(32 + off, -2, 34, ox, oy)
        parts.append(f'<line x1="{_fmt(fa[0])}" y1="{_fmt(fa[1])}" x2="{_fmt(fb[0])}" y2="{_fmt(fb[1])}" stroke="#9A2D18" stroke-width="1"/>')
    parts.append('</g>')

    # 7. Expansion Valve Block (bottom) — Meridian Ochre
    parts.append('<g data-role="valve">')
    parts.append(_iso_box(ox, oy, 2, 26, 4, 20, 20, 16, '#F5DFB8', '#DE8A1D', '#C97A14', '#854D09', '0.9'))
    vx, vy = iso(12, 36, 20, ox, oy)
    parts.append(
        f'<line x1="{_fmt(vx)}" y1="{_fmt(vy)}" x2="{_fmt(vx)}" y2="{_fmt(vy - 9)}" stroke="#6E3F07" stroke-width="2"/>'
        f'<ellipse cx="{_fmt(vx)}" cy="{_fmt(vy - 9)}" rx="8" ry="4" fill="#F0D2A2" stroke="#854D09" stroke-width="1"/>'
    )
    parts.append('</g>')

    return ''.join(parts)


_THERM_BODY = _precompute_thermal_body()

_THERM_PINS = (
    (138, 108,  84, 108,  68, 'end',   '#2B5C8F'),  # 0: Evaporator (left)
    (224,  68, 128,  52, 112, 'end',   '#4A473F'),  # 1: Compressor (top)
    (264, 108, 316, 108, 332, 'start', '#D94F34'),  # 2: Condenser (right)
    (176, 152, 286, 178, 302, 'start', '#C97A14'),  # 3: Expansion Valve (bottom)
)
_THERM_DEFAULTS = ('Evaporator', 'Compressor', 'Condenser', 'Expansion Valve')


def _as_mapping(item):
    """Unpack either a dict or a frozen tuple of (key, value) pairs."""
    if isinstance(item, dict):
        return item
    if isinstance(item, tuple) and item and isinstance(item[0], tuple) and len(item[0]) == 2:
        return dict(item)
    return None


def iso_thermal_rig(top_y, fields, theme='thermal', modes=None):
    """Build isometric thermal loop rig (400 x 220) at x=20, y=top_y."""
    theme = theme if isinstance(theme, str) else ''
    tkey = theme if theme in _THEMES else 'thermal'
    reversible = bool(modes and isinstance(modes, (list, tuple)) and len(modes) >= 2)
    rev_attr = 'true' if reversible else 'false'
    labels = _extract_labels(fields, _THERM_DEFAULTS)
    esc = _XML_ESC

    out = [
        f'<g transform="translate(20,{top_y})" data-rig="thermal" data-theme="{tkey}" data-reversible="{rev_attr}">',
        _THERM_PLATE,
        _THERM_BODY,
    ]
    add = out.append

    if reversible:
        d0 = _as_mapping(modes[0])
        d1 = _as_mapping(modes[1])
        m0 = str(d0.get('name', 'Heating')) if d0 else str(modes[0])
        m1 = str(d1.get('name', 'Cooling')) if d1 else str(modes[1])
        badge_txt = f'{m0[:10]} ⇄ {m1[:10]}'.translate(esc)
        add(
            f'<rect x="262" y="25" width="126" height="18" rx="4" fill="#181816"/>'
            f'<text x="325" y="37" text-anchor="middle" font-family="{_FONT_MONO}" font-size="8.5" font-weight="700" fill="#FBFBF9">{badge_txt}</text>'
        )

    for i, lbl in enumerate(labels):
        tx, ty, px, py, lx, anchor, col = _THERM_PINS[i]
        short = lbl[:11] + ('…' if len(lbl) > 11 else '')
        add(
            f'<g class="hc-node" data-step="{i}" data-role="hotspot">'
            f'<line x1="{tx}" y1="{ty}" x2="{px}" y2="{py}" stroke="#71706B" stroke-width="1" stroke-dasharray="2.5 2"/>'
            f'<circle cx="{tx}" cy="{ty}" r="2.6" fill="{col}"/>'
            f'<rect x="{px - 10}" y="{py - 9.5}" width="20" height="19" rx="4" fill="#FFFFFF" stroke="{col}" stroke-width="1.4"/>'
            f'<text x="{px}" y="{py + 3.4}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9.2" font-weight="700" fill="#14130F">0{i + 1}</text>'
            f'<text x="{lx}" y="{py + 3.4}" text-anchor="{anchor}" font-family="{_FONT_SANS}" font-size="9.2" font-weight="600" fill="#4A473F">{short.translate(esc)}</text>'
            f'</g>'
        )

    add('</g>')
    return ''.join(out), _THERM_H


# ---------------------------------------------------------------------------
# PLATE 03: Isometric States Telemetry Console (400 x 214)
# ---------------------------------------------------------------------------
_STATES_H = 214
_STATES_PLATE = _build_plate_chrome(_STATES_H, 'PLATE 03 · TELEMETRY BENCH', 'ISO 2:1 · DIAL')
_DIAL_CX = 114
_DIAL_CY = 104


def _precompute_states_body():
    import math
    parts = []
    # 1. Soft benchtop shadow + 4 instrument feet
    parts.append('<polygon points="44,174 364,174 354,184 54,184" fill="#14130F" fill-opacity="0.08"/>')
    for fx in (58, 124, 272, 338):
        parts.append(
            f'<rect x="{fx}" y="168" width="16" height="9" rx="2" fill="#4A473F" stroke="#14130F" stroke-width="0.8"/>'
        )
    # 2. 4-tone isometric-beveled instrument console housing (warm brushed-stone chassis)
    # Top sunlit deck (isometric perspective trapezoid)
    parts.append(
        '<polygon points="46,48 354,48 370,62 30,62" fill="#F5F3EE" stroke="#4A473F" stroke-width="1" stroke-linejoin="round"/>'
    )
    # Right shaded side cheek
    parts.append(
        '<polygon points="354,48 370,62 370,168 354,158" fill="#B5AFA2" stroke="#4A473F" stroke-width="1" stroke-linejoin="round"/>'
    )
    # Front-left main instrument panel
    parts.append(
        '<rect x="30" y="62" width="324" height="106" rx="3" fill="#E5E1D8" stroke="#4A473F" stroke-width="1.1"/>'
    )
    # Recessed inner faceplate
    parts.append(
        '<rect x="38" y="70" width="308" height="90" rx="2.5" fill="#FBFBF9" stroke="#C4BEB1" stroke-width="0.9"/>'
    )

    # 3. Analog Dial Gauge on left half of console (center _DIAL_CX, _DIAL_CY)
    cx, cy = _DIAL_CX, _DIAL_CY
    parts.append(f'<circle cx="{cx}" cy="{cy}" r="39" fill="#DDD9CF" stroke="#4A473F" stroke-width="1.2"/>')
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
        col = '#14130F' if is_major else '#A39E93'
        parts.append(f'<line x1="{_fmt(x1)}" y1="{_fmt(y1)}" x2="{_fmt(x2)}" y2="{_fmt(y2)}" stroke="{col}" stroke-width="{sw}"/>')

    # 4. Recessed dark-ink monospace telemetry readout display (right half)
    parts.append(
        '<rect x="174" y="76" width="164" height="74" rx="3" fill="#181816" stroke="#4A473F" stroke-width="1.2"/>'
        '<line x1="180" y1="93" x2="332" y2="93" stroke="#2F2E2A" stroke-width="0.8"/>'
        f'<text x="182" y="88" font-family="{_FONT_MONO}" font-size="8.5" font-weight="700" fill="#B5AFA2" letter-spacing="0.5">LIVE TELEMETRY</text>'
    )
    return ''.join(parts)


_STATES_BODY = _precompute_states_body()
_STATES_DEFAULTS = ('Stage 1', 'Stage 2', 'Stage 3', 'Stage 4')
_GAUGE_COLORS = ('#6096FF', '#2FC2C2', '#F0A43C')


def iso_states_console(top_y, fields, gauges=None):
    """Build isometric telemetry console with analog dial gauge (400 x 214) at x=20, y=top_y."""
    labels = _extract_labels(fields, _STATES_DEFAULTS)
    n = max(1, len(labels))
    esc = _XML_ESC

    # Compute dial needle angles (deg, 0 = straight up, range [-120, +120])
    dial_label = 'INDEX'
    angles = []
    if gauges and isinstance(gauges, (list, tuple)):
        g0 = _as_mapping(gauges[0])
        if g0 is not None:
            dial_label = str(g0.get('label') or 'INDEX')[:12].upper()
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
        f'<g transform="translate(20,{top_y})" data-rig="states">',
        _STATES_PLATE,
        _STATES_BODY,
        # Dial gauge label under center
        f'<text x="{_DIAL_CX}" y="{_DIAL_CY + 24}" text-anchor="middle" font-family="{_FONT_MONO}" '
        f'font-size="8.5" font-weight="700" fill="#4A473F">{dial_label.translate(esc)}</text>',
        # Rotatable dial needle translated to (_DIAL_CX, _DIAL_CY) with local (0, 0) pivot
        f'<g transform="translate({_DIAL_CX},{_DIAL_CY})">'
        f'<g class="hc-needle" data-angles="{angles_csv}" '
        f'style="transform-origin:0 0;transform:rotate({init_angle}deg)">'
        f'<polygon points="-2.2,6 0,-27 2.2,6" '
        f'fill="#D94F34" stroke="#9A2D18" stroke-width="0.6"/>'
        f'<circle cx="0" cy="0" r="4.8" fill="#181816" stroke="#14130F" stroke-width="0.9"/>'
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
                f'<text x="182" y="{ry}" font-family="{_FONT_MONO}" font-size="8.5" fill="#DDD9CF">{glbl}</text>'
                f'<rect x="254" y="{ry - 7}" width="58" height="6" rx="1.5" fill="#2F2E2A"/>'
                f'<rect x="254" y="{ry - 7}" width="{bar_w}" height="6" rx="1.5" fill="{col}"/>'
                f'<text x="332" y="{ry}" text-anchor="end" font-family="{_FONT_MONO}" font-size="8.5" font-weight="700" fill="{col}">{v0_txt}</text>'
            )
    else:
        for idx, lbl in enumerate(labels[:3]):
            ry = 107 + idx * 17
            col = _GAUGE_COLORS[idx % 3]
            short = lbl[:18].translate(esc)
            add(
                f'<text x="182" y="{ry}" font-family="{_FONT_MONO}" font-size="8.5" fill="{col}">0{idx + 1} · {short}</text>'
            )

    # Coupled stage indicator LEDs along bottom rail (x=24..376)
    slot_w = 352.0 / n
    for i, lbl in enumerate(labels):
        lx = 24.0 + slot_w * (i + 0.5)
        led_fill = '#0F8C8C' if i == 0 else '#EFECE5'
        led_stroke = '#0B5E5E' if i == 0 else '#71706B'
        led_txt = '#FFFFFF' if i == 0 else '#14130F'
        short = lbl[:11] + ('…' if len(lbl) > 11 else '')
        add(
            f'<g class="hc-node" data-step="{i}" data-role="hotspot">'
            f'<rect x="{_fmt(lx - 9)}" y="183" width="18" height="14" rx="3.5" fill="{led_fill}" stroke="{led_stroke}" stroke-width="1.2"/>'
            f'<text x="{_fmt(lx)}" y="193" text-anchor="middle" font-family="{_FONT_MONO}" font-size="8.5" font-weight="700" fill="{led_txt}">0{i + 1}</text>'
            f'<text x="{_fmt(lx)}" y="206" text-anchor="middle" font-family="{_FONT_SANS}" font-size="8.6" font-weight="600" fill="#4A473F">{short.translate(esc)}</text>'
            f'</g>'
        )

    add('</g>')
    return ''.join(out), _STATES_H
