"""Extra pure-Python stdlib isometric benchtop instrument SVG builders.

Companion module to ``iso_bench``. Zero ElementTree, zero regex on the hot path.
Uses exact 2:1 isometric projection ``iso(x, y, z)`` and import-time precomputed
geometry templates so each builder runs in single-digit microseconds.

All 3 builders return ``(svg_fragment_str, height_int)`` for a 400px-wide
technical reference plate placed at ``x=20, y=top_y`` inside a 440px canvas:
  - ``iso_wave_rig``    (PLATE 04 · WAVE BENCH)
  - ``iso_circuit_rig`` (PLATE 05 · FIELD & COIL BENCH)
  - ``iso_stack_rig``   (PLATE 06 · LAYERED STACK)
"""

import math

from iso_bench import (
    _XML_ESC,
    _FONT_MONO,
    _FONT_SANS,
    _THEMES,
    _XML_ESC,
    _build_plate_chrome,
    _emit_pins,
    _extract_labels,
    _fmt,
    _hero_halo,
    _iso_box,
    _iso_cyl,
    _iso_shadow,
    _rig_defs,
    _valid_hero,
    iso,
)
from tokens import INK, INK_2, INK_3, STROKE

# ---------------------------------------------------------------------------
# Theme palettes (all 7 themes: single source in tokens.ISO_THEMES)
# (accent, accent_light, accent_dark, chassis_top, chassis_left, chassis_right, stroke)
# ---------------------------------------------------------------------------
_THEMES_ALL = _THEMES


# ---------------------------------------------------------------------------
# PLATE 04: Isometric Wave / Interferometer Bench (400 x 218)
# ---------------------------------------------------------------------------
_WAVE_H = 218
_WAVE_PLATE = _build_plate_chrome(_WAVE_H, 'PLATE 04 · WAVE BENCH', 'ISO 2:1 · INTERFERE')

# Oscilloscope display bounds (plate-local)
_SCR_X, _SCR_Y, _SCR_W, _SCR_H = 104, 62, 192, 82


def _wave_path(x0, y0, w, h, amp, phase, cycles=2.0, steps=44):
    """Precompute smooth sine wave path inside a w x h viewport."""
    cmds = []
    two_pi = 2.0 * math.pi
    mid_y = y0 + h * 0.5
    for i in range(steps + 1):
        t = i / steps
        x = x0 + t * w
        y = mid_y - amp * math.sin(phase + t * cycles * two_pi)
        cmds.append(f'{"M" if i == 0 else "L"}{_fmt(x)},{_fmt(y)}')
    return ''.join(cmds)


def _short_label(text, limit=11):
    s = ' '.join(str(text or '').split())
    if len(s) <= limit:
        return s
    return s[:limit - 1].rstrip() + '…'


def _derive_wave_readout(term, fields):
    """Content-derived phase readout (falls back to an illustrative label)."""
    try:
        for item in fields or ():
            for s in (item[1] if len(item) > 1 else '', item[0] if item else ''):
                s = str(s).strip()
                if ('Δφ' in s or '°' in s) and 0 < len(s) <= 22:
                    return s.upper()
    except (TypeError, IndexError):
        pass
    t = term.strip().upper() if isinstance(term, str) else ''
    if t and any(k in t for k in ('WAVE', 'INTERFERE', 'PHASE', 'NOISE', 'SIGNAL', 'OSCILL', 'FREQ', 'SOUND', 'ACOUST', 'RESONAN')):
        return t[:22]
    return 'ILLUSTRATIVE PHASE'


def _precompute_wave_body(theme_key):
    accent, accent_lt, accent_dk, c_top, c_left, c_right, c_str = _THEMES_ALL[theme_key]
    gid = 'hcm-wave'
    parts = [_rig_defs(gid)]

    # 1. Soft benchtop shadow + 4 rubber instrument feet
    parts.append(f'<ellipse cx="204" cy="180" rx="118" ry="14" fill="url(#{gid}-ss)"/>')
    for fx in (96, 146, 240, 290):
        parts.append(
            f'<rect x="{fx}" y="172" width="14" height="8" rx="2" '
            f'fill="{INK_2}" stroke="{INK}" stroke-width="0.8"/>'
        )

    # 2. 4-tone isometric-beveled oscilloscope bench housing
    # Top sunlit deck
    parts.append(
        f'<polygon points="98,42 308,42 322,54 84,54" '
        f'fill="{c_top}" stroke="{c_str}" stroke-width="1" stroke-linejoin="round"/>'
    )
    # Key-light sheen strip on the lit half of the top deck
    parts.append('<polygon points="98,42 308,42 302,47 92,47" fill="#FFFFFF" fill-opacity="0.35"/>')
    # Rim highlight along the lit top deck edge
    parts.append(
        '<path d="M84,54 L98,42 L308,42" fill="none" stroke="#FFFFFF" stroke-opacity="0.55" '
        'stroke-width="1.1" stroke-linejoin="round" stroke-linecap="round"/>'
    )
    # Right shaded side cheek
    parts.append(
        f'<polygon points="308,42 322,54 322,172 308,162" '
        f'fill="{c_right}" stroke="{c_str}" stroke-width="1" stroke-linejoin="round"/>'
    )
    # Front-left main faceplate
    parts.append(
        f'<rect x="84" y="54" width="224" height="118" rx="3" '
        f'fill="{c_left}" stroke="{c_str}" stroke-width="1.1"/>'
    )
    # Inner recessed panel
    parts.append(
        f'<rect x="92" y="58" width="208" height="110" rx="2.5" '
        f'fill="#FBFBF9" stroke="#C4BEB1" stroke-width="0.8"/>'
    )

    # 3. Dark-ink OLED/CRT oscilloscope screen + graticule
    parts.append(
        f'<rect x="{_SCR_X - 4}" y="{_SCR_Y - 3}" width="{_SCR_W + 8}" height="{_SCR_H + 6}" '
        f'rx="4" fill="#2A2824" stroke="{STROKE}" stroke-width="1.1"/>'
    )
    parts.append(
        f'<rect x="{_SCR_X}" y="{_SCR_Y}" width="{_SCR_W}" height="{_SCR_H}" '
        f'rx="2.5" fill="#181816" stroke="#3A3832" stroke-width="0.8"/>'
    )
    grat_cmds = []
    for gx in range(_SCR_X + 24, _SCR_X + _SCR_W, 24):
        grat_cmds.append(f'M{gx},{_SCR_Y + 3}V{_SCR_Y + _SCR_H - 3}')
    for gy in range(_SCR_Y + 20, _SCR_Y + _SCR_H, 20):
        grat_cmds.append(f'M{_SCR_X + 3},{gy}H{_SCR_X + _SCR_W - 3}')
    # Center zero-axis line
    mid_y = _SCR_Y + _SCR_H // 2
    parts.append(f'<path d="{" ".join(grat_cmds)}" fill="none" stroke="#2F2E2A" stroke-width="0.7"/>')
    parts.append(
        f'<line x1="{_SCR_X + 4}" y1="{mid_y}" x2="{_SCR_X + _SCR_W - 4}" y2="{mid_y}" '
        f'stroke="{INK_2}" stroke-width="0.8" stroke-dasharray="3 3"/>'
    )

    # 4. Precomputed sine waves: input, phase-shifted (150 deg), and resultant interference sum
    wx, wy, ww, wh = _SCR_X + 8, _SCR_Y + 8, _SCR_W - 16, _SCR_H - 16
    w_in = _wave_path(wx, wy, ww, wh, 22.0, 0.0, cycles=2.0)
    w_inv = _wave_path(wx, wy, ww, wh, 22.0, math.radians(155.0), cycles=2.0)
    # Resultant interference sum (in-phase residual amplitude ~ 2 * A * cos(dphi/2))
    w_sum = _wave_path(wx, wy, ww, wh, 9.5, math.radians(77.5), cycles=2.0)

    parts.append(
        f'<path data-part-step="0" data-role="wave-in" d="{w_in}" fill="none" '
        f'stroke="#6096FF" stroke-width="1.8" stroke-linecap="round"/>'
    )
    parts.append(
        f'<path data-part-step="1" data-role="wave-inv" data-plot="{wx} {ww} {wy + wh / 2} 22" d="{w_inv}" fill="none" '
        f'stroke="{accent}" stroke-width="1.7" stroke-dasharray="4 3" stroke-linecap="round"/>'
    )
    parts.append(
        f'<path data-part-step="2" data-role="wave-sum" d="{w_sum}" fill="none" '
        f'stroke="#F0A43C" stroke-width="2.0" stroke-linecap="round"/>'
    )

    # 5. Phase readout bar + rotary phase trim knob (strict translate -> local 0,0 pivot)
    # (the readout text is content-derived and emitted per call in iso_wave_rig)
    parts.append(
        '<g data-part-step="3">'
        '<rect x="100" y="150" width="152" height="16" rx="2.5" '
        'fill="#181816" stroke="#4A473F" stroke-width="0.8"/>'
        '</g>'
    )
    # Two micro rotary knobs on bottom-right of faceplate (local 0,0 origin)
    for kx, rot in ((268, -30), (288, 35)):
        parts.append(
            f'<g transform="translate({kx},158)">'
            f'<g style="transform-origin:0 0;transform:rotate({rot}deg)">'
            f'<circle cx="0" cy="0" r="6.5" fill="#DDD9CF" stroke="{STROKE}" stroke-width="0.9"/>'
            f'<line x1="0" y1="0" x2="0" y2="-4.8" stroke="{accent_dk}" stroke-width="1.4" stroke-linecap="round"/>'
            f'</g></g>'
        )

    return ''.join(parts)


_WAVE_BODIES = {k: _precompute_wave_body(k) for k in _THEMES_ALL}

# Hotspot anchor geometry: (target_x, target_y, pin_x, pin_y, text_x, anchor)
_WAVE_PINS = (
    (128,  84,  76,  72,  68, 'end'),    # 0: Input wave (top-left)
    (272,  92, 324,  72, 340, 'start'),  # 1: Phase-shifted wave (top-right)
    (138, 122,  76, 134,  68, 'end'),    # 2: Interference sum (bottom-left)
    (248, 158, 324, 156, 340, 'start'),  # 3: Phase readout / dial (bottom-right)
)
_WAVE_DEFAULTS = ('Input Wave', 'Phase Shift', 'Sum Wave', 'Phase Readout')


def iso_wave_rig(top_y, fields, theme='wave', surface='light', hero_step=None, term=''):
    """Build isometric wave / interferometer bench (400 x 218) at x=20, y=top_y."""
    theme = theme if isinstance(theme, str) else ''
    tkey = theme if theme in _THEMES_ALL else 'wave'
    accent, accent_lt = _THEMES_ALL[tkey][0], _THEMES_ALL[tkey][1]
    labels = _extract_labels(fields, _WAVE_DEFAULTS)
    esc = _XML_ESC

    out = [
        f'<g transform="translate(20,{top_y})" data-rig="wave" data-theme="{tkey}">',
        _WAVE_PLATE,
    ]
    if _valid_hero(hero_step, _WAVE_PINS):
        hx, hy = _WAVE_PINS[hero_step][:2]
        out.append(_hero_halo(accent, hx, hy))
    out.append(_WAVE_BODIES[tkey])
    out.append(
        f'<text data-role="phase-readout" data-part-step="3" x="176" y="161" text-anchor="middle" '
        f'font-family="{_FONT_MONO}" font-size="9" font-weight="700" fill="{accent_lt}">'
        f'{_derive_wave_readout(term, fields).translate(esc)}</text>'
    )
    add = out.append
    _emit_pins(add, _WAVE_PINS, labels, accent, surface=surface, hero_step=hero_step, size=9, wrap=13)
    add('</g>')
    return ''.join(out), _WAVE_H


# ---------------------------------------------------------------------------
# PLATE 05: Isometric Field & Coil Bench (400 x 220)
# ---------------------------------------------------------------------------
_CIRCUIT_H = 220
_CIRCUIT_PLATE = _build_plate_chrome(_CIRCUIT_H, 'PLATE 05 · FIELD &amp; COIL BENCH', 'ISO 2:1 · INDUCTION')


def _derive_circuit_readout(term, fields):
    """Content-derived field readout (falls back to an illustrative label)."""
    try:
        for item in fields or ():
            for s in (item[1] if len(item) > 1 else '', item[0] if item else ''):
                s = str(s).strip()
                if ('kHz' in s or 'mT' in s) and 0 < len(s) <= 23:
                    return s.upper()
    except (TypeError, IndexError):
        pass
    t = term.strip().upper() if isinstance(term, str) else ''
    if t and any(k in t for k in ('COIL', 'INDUCT', 'FIELD', 'VOLT', 'CURRENT', 'CIRCUIT', 'MAGNET', 'ELECTRO', 'SOLENOID', 'TRANSFORMER')):
        return t[:23]
    return 'ILLUSTRATIVE FIELD'


def _precompute_circuit_body(theme_key):
    accent, accent_lt, accent_dk, c_top, c_left, c_right, c_str = _THEMES_ALL[theme_key]
    ox, oy = 200.0, 146.0
    gid = 'hcm-circuit'
    parts = [_rig_defs(gid)]

    # 1. Soft ground shadow + 4 benchtop rubber feet
    parts.append(_iso_shadow(ox, oy, -54, -42, 108, 84, z=-14, gid=gid))
    for fx, fy in ((-50, -38), (38, -38), (-50, 26), (38, 26)):
        parts.append(_iso_box(ox, oy, fx, fy, -12, 12, 12, 7, '#71706B', '#4A473F', '#2E2C27', INK, '0.7', light=False))

    # 2. 4-tone isometric lab bench base plinth
    parts.append(_iso_box(ox, oy, -52, -40, -5, 104, 80, 11, c_top, c_left, c_right, c_str, '1', gid=gid))
    # Rim highlight along the lit plinth top edges
    r0 = iso(-52, 40, 6, ox, oy)
    r1 = iso(-52, -40, 6, ox, oy)
    r2 = iso(52, -40, 6, ox, oy)
    parts.append(
        f'<path d="M{_fmt(r0[0])},{_fmt(r0[1])} L{_fmt(r1[0])},{_fmt(r1[1])} L{_fmt(r2[0])},{_fmt(r2[1])}" '
        f'fill="none" stroke="#FFFFFF" stroke-opacity="0.55" stroke-width="1.1" stroke-linejoin="round" stroke-linecap="round"/>'
    )

    # Corner terminal binding posts on base deck
    for bx, by, col in ((-40, 28, '#D94F34'), (-24, 28, '#181816')):
        bsx, bsy = iso(bx, by, 6, ox, oy)
        parts.append(f'<circle cx="{_fmt(bsx)}" cy="{_fmt(bsy)}" r="3" fill="{col}" stroke="{STROKE}" stroke-width="0.7"/>')

    # 3. 4-tone isometric copper induction coil (4 stacked windings + laminated core)
    # Central iron core
    parts.append(_iso_cyl(ox, oy, 0, 0, 6, 13, 34, '#B5AFA2', '#837B6D', '#5A554C', '#34322C', '0.8', gid=gid))
    # Copper-vermilion coil winding tiers (bottom-to-top)
    parts.append('<g data-part-step="2">')
    for k in range(4):
        z = 7 + k * 7
        parts.append(_iso_cyl(ox, oy, 0, 0, z, 31, 6, '#F3C4B9', '#D94F34', '#9A2D18', '#6E2011', '0.85', gid=gid))
    # Inner core top cap peeking through top winding
    core_top = iso(0, 0, 40, ox, oy)
    parts.append(
        f'<ellipse cx="{_fmt(core_top[0])}" cy="{_fmt(core_top[1])}" rx="12" ry="6" '
        f'fill="#DDD9CF" stroke="{STROKE}" stroke-width="0.8"/>'
    )
    parts.append('</g>')

    # 4. Pulsing magnetic flux rings (class="hc-flow-line") rising from coil to floating plate
    parts.append('<g data-part-step="1">')
    for k, (rz, rx, op) in enumerate(((26, 44, '0.85'), (44, 52, '0.72'), (58, 42, '0.62'))):
        fx, fy = iso(0, 0, rz, ox, oy)
        parts.append(
            f'<ellipse class="hc-flow-line" cx="{_fmt(fx)}" cy="{_fmt(fy)}" '
            f'rx="{rx}" ry="{_fmt(rx * 0.5)}" fill="none" '
            f'stroke="{accent}" stroke-width="1.5" stroke-dasharray="5 4" stroke-opacity="{op}"/>'
        )

    # Vertical field guide arrows (left & right of coil)
    for sx_off in (-36, 36):
        parts.append(
            f'<path class="hc-flow-line" d="M{_fmt(ox + sx_off)},{_fmt(oy - 14)} '
            f'Q{_fmt(ox + sx_off * 1.25)},{_fmt(oy - 44)} {_fmt(ox + sx_off * 0.85)},{_fmt(oy - 72)}" '
            f'fill="none" stroke="{accent}" stroke-width="1.4" stroke-dasharray="4 3" stroke-linecap="round"/>'
        )
    parts.append('</g>')

    # 5. Floating iron/steel target plate suspended above coil
    parts.append('<g data-part-step="0">')
    parts.append(_iso_shadow(ox, oy, -26, -20, 52, 40, z=40, gid=gid))
    parts.append(_iso_box(ox, oy, -26, -20, 66, 52, 40, 7, '#EFECE5', '#B5AFA2', '#837B6D', STROKE, '0.95', gid=gid))
    # Induced eddy-current glow ring on top of floating steel plate
    eddy_c = iso(0, 0, 73, ox, oy)
    parts.append(
        f'<ellipse class="hc-flow-line" cx="{_fmt(eddy_c[0])}" cy="{_fmt(eddy_c[1])}" '
        f'rx="16" ry="8" fill="{accent_lt}" fill-opacity="0.35" '
        f'stroke="{accent}" stroke-width="1.3" stroke-dasharray="4 3"/>'
    )
    parts.append('</g>')

    # 6. Monospace voltage / magnetic field readout module (bottom-center)
    # (the readout text is content-derived and emitted per call in iso_circuit_rig)
    parts.append(
        '<g data-part-step="3">'
        '<rect x="134" y="192" width="132" height="19" rx="3.5" '
        'fill="#181816" stroke="#4A473F" stroke-width="0.9"/>'
        '</g>'
    )

    return ''.join(parts)


_CIRCUIT_BODIES = {k: _precompute_circuit_body(k) for k in _THEMES_ALL}

_CIRCUIT_PINS = {
    'target': (174,  74,  92,  62,  76, 'end'),
    'flux':   (244,  98, 308,  68, 324, 'start'),
    'coil':   (168, 128,  92, 132,  76, 'end'),
    'drive':  (254, 154, 308, 152, 324, 'start'),
}
_CIRCUIT_PINS_TUPLE = tuple(_CIRCUIT_PINS.values())
_CIRCUIT_DEFAULTS = ('Steel Target', 'Flux Rings', 'Copper Coil', 'Field Drive')


def iso_circuit_rig(top_y, fields, theme='electro', surface='light', hero_step=None, term='', roles=None):
    """Build isometric copper coil & magnetic field bench (400 x 220) at x=20, y=top_y."""
    theme = theme if isinstance(theme, str) else ''
    tkey = theme if theme in _THEMES_ALL else 'electro'
    accent, accent_lt = _THEMES_ALL[tkey][0], _THEMES_ALL[tkey][1]
    use_default_pins = roles is None
    labels = _extract_labels(fields, _CIRCUIT_DEFAULTS) if use_default_pins else [label for label, _ in fields]
    esc = _XML_ESC

    out = [
        f'<g transform="translate(20,{top_y})" data-rig="circuit" data-theme="{tkey}">',
        _CIRCUIT_PLATE,
    ]
    if use_default_pins:
        if _valid_hero(hero_step, _CIRCUIT_PINS_TUPLE):
            hx, hy = _CIRCUIT_PINS_TUPLE[hero_step][:2]
            out.append(_hero_halo(accent, hx, hy))
    elif isinstance(hero_step, int) and not isinstance(hero_step, bool) and 0 <= hero_step < len(roles):
        pin = _CIRCUIT_PINS.get(roles[hero_step])
        if pin is not None:
            out.append(_hero_halo(accent, pin[0], pin[1]))
    out.append(_CIRCUIT_BODIES[tkey])
    out.append(
        f'<text data-role="field-readout" data-part-step="3" x="200" y="204.5" text-anchor="middle" '
        f'font-family="{_FONT_MONO}" font-size="9" font-weight="700" fill="{accent_lt}">'
        f'{_derive_circuit_readout(term, fields).translate(esc)}</text>'
    )
    add = out.append
    if use_default_pins:
        _emit_pins(add, _CIRCUIT_PINS_TUPLE, labels, accent, surface=surface, hero_step=hero_step, size=10, wrap=14)
    else:
        for i, (lbl, role) in enumerate(zip(labels, roles)):
            pin = _CIRCUIT_PINS.get(role)
            if pin is None:
                continue
            tx, ty, px, py, lx, anchor = pin
            short = _short_label(lbl, 11)
            add(
                f'<g class="hc-node" data-step="{i}" data-role="hotspot">'
                f'<line x1="{tx}" y1="{ty}" x2="{px}" y2="{py}" stroke="#71706B" stroke-width="1" stroke-dasharray="2.5 2"/>'
                f'<circle cx="{tx}" cy="{ty}" r="2.6" fill="{accent}"/>'
                f'<rect x="{px - 10}" y="{py - 9.5}" width="20" height="19" rx="4" fill="#FFFFFF" stroke="{accent}" stroke-width="1.4"/>'
                f'<text x="{px}" y="{py + 3.2}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9.0" font-weight="700" fill="#14130F">0{i + 1}</text>'
                f'<text x="{lx}" y="{py + 3.2}" text-anchor="{anchor}" font-family="{_FONT_SANS}" font-size="9.0" font-weight="600" fill="#4A473F">{short.translate(esc)}</text>'
                f'</g>'
            )
    add('</g>')
    return ''.join(out), _CIRCUIT_H


# ---------------------------------------------------------------------------
# PLATE 06: Isometric Layered Stack (400 x 224)
# ---------------------------------------------------------------------------
_STACK_H = 224
_STACK_PLATE = _build_plate_chrome(_STACK_H, 'PLATE 06 · LAYERED STACK', 'ISO 2:1 · STACK')

# Subtle distinct 4-tone palettes per layer (bottom -> top, Meridian + Franchi)
_LAYER_TONES = (
    ('#F5F3EE', '#DDD9CF', '#B5AFA2', STROKE),  # Layer 0 (warm stone)
    ('#EDF3F9', '#BDD2E7', '#5A93C9', '#1B3B5E'),  # Layer 1 (slate-blue)
    ('#EBF7F7', '#B4DFDF', '#28A6A6', '#0B5E5E'),  # Layer 2 (meridian teal)
    ('#EEF3FE', '#C5D5FB', '#5D86F5', '#1C3FA8'),  # Layer 3 (meridian cobalt)
)


def _precompute_stack_body(theme_key, n_layers):
    accent, accent_lt, accent_dk, c_top, c_left, c_right, c_str = _THEMES_ALL[theme_key]
    ox, oy = 200.0, 174.0
    gid = 'hcm-stack'
    parts = [_rig_defs(gid)]

    # 1. Soft ground shadow under stack base
    parts.append(_iso_shadow(ox, oy, -44, -44, 88, 88, z=-4, gid=gid))

    # Layer vertical spacing so 3 or 4 plates sit centered inside [34..206]
    gap = 34 if n_layers == 3 else 27
    base_z = 8 if n_layers == 3 else 4
    plate_dx, plate_dy, plate_dz = 40, 40, 8

    # 2. Stacked floating isometric plates (bottom-to-top painter's order)
    centers = []
    for i in range(n_layers):
        z = base_z + i * gap
        l_top, l_left, l_right, l_str = _LAYER_TONES[i % len(_LAYER_TONES)]
        layer_parts = [
            f'<g data-explode="{i}" data-layer="{i}" data-part-step="{i}">',
            _iso_box(ox, oy, -plate_dx, -plate_dy, z, plate_dx * 2, plate_dy * 2, plate_dz,
                     l_top, l_left, l_right, l_str, '0.95', gid=gid),
        ]
        # Subtle isometric surface trace lines on top face of each plate
        t_a = iso(-24, -10, z + plate_dz, ox, oy)
        t_b = iso(24, -10, z + plate_dz, ox, oy)
        t_c = iso(-10, -24, z + plate_dz, ox, oy)
        t_d = iso(-10, 24, z + plate_dz, ox, oy)
        layer_parts.append(
            f'<line x1="{_fmt(t_a[0])}" y1="{_fmt(t_a[1])}" x2="{_fmt(t_b[0])}" y2="{_fmt(t_b[1])}" '
            f'stroke="{l_str}" stroke-width="0.7" stroke-opacity="0.45"/>'
            f'<line x1="{_fmt(t_c[0])}" y1="{_fmt(t_c[1])}" x2="{_fmt(t_d[0])}" y2="{_fmt(t_d[1])}" '
            f'stroke="{l_str}" stroke-width="0.7" stroke-opacity="0.45"/>'
        )
        # Small center via pad on plate top
        cx, cy = iso(0, 0, z + plate_dz, ox, oy)
        layer_parts.append(
            f'<ellipse cx="{_fmt(cx)}" cy="{_fmt(cy)}" rx="6" ry="3" '
            f'fill="#FFFFFF" stroke="{accent}" stroke-width="1"/>'
        )
        layer_parts.append('</g>')
        parts.append(''.join(layer_parts))
        centers.append((cx, cy, z))

        # Vertical data flow connectors between layer i and layer i+1
        if i < n_layers - 1:
            z_next = base_z + (i + 1) * gap
            for vx, vy in ((-16, 16), (0, 0), (16, -16)):
                p1 = iso(vx, vy, z + plate_dz, ox, oy)
                p2 = iso(vx, vy, z_next, ox, oy)
                parts.append(
                    f'<line class="hc-flow-line" x1="{_fmt(p1[0])}" y1="{_fmt(p1[1])}" '
                    f'x2="{_fmt(p2[0])}" y2="{_fmt(p2[1])}" stroke="{accent}" '
                    f'stroke-width="1.6" stroke-dasharray="3.5 3" stroke-linecap="round"/>'
                )

    # Rim highlight along the lit top-left edges of the top plate
    z_top = base_z + (n_layers - 1) * gap + plate_dz
    r0 = iso(-plate_dx, plate_dy, z_top, ox, oy)
    r1 = iso(-plate_dx, -plate_dy, z_top, ox, oy)
    r2 = iso(plate_dx, -plate_dy, z_top, ox, oy)
    parts.append(
        f'<path d="M{_fmt(r0[0])},{_fmt(r0[1])} L{_fmt(r1[0])},{_fmt(r1[1])} L{_fmt(r2[0])},{_fmt(r2[1])}" '
        f'fill="none" stroke="#FFFFFF" stroke-opacity="0.55" stroke-width="1.1" stroke-linejoin="round" stroke-linecap="round"/>'
    )

    return ''.join(parts)


_STACK_BODIES = {
    (k, n): _precompute_stack_body(k, n)
    for k in _THEMES_ALL
    for n in (3, 4)
}

# Hotspot pin tables for 3-layer and 4-layer stacks (bottom=0 .. top=n-1)
# (target_x, target_y, pin_x, pin_y, text_x, anchor)
_STACK_PINS_3 = (
    (162, 166,  92, 174,  76, 'end'),    # 0: Bottom layer
    (238, 132, 308, 128, 324, 'start'),  # 1: Middle layer
    (162,  98,  92,  76,  76, 'end'),    # 2: Top layer
)
_STACK_PINS_4 = (
    (162, 170,  92, 182,  76, 'end'),    # 0: Bottom layer
    (238, 143, 308, 154, 324, 'start'),  # 1: Layer 2
    (162, 116,  92, 108,  76, 'end'),    # 2: Layer 3
    (238,  89, 308,  66, 324, 'start'),  # 3: Top layer
)
_STACK_DEFAULTS = ('Base Layer', 'Runtime', 'Service', 'Interface')


def iso_stack_rig(top_y, fields, theme='compute', surface='light', hero_step=None, term=''):
    """Build isometric vertical layered stack (400 x 224) at x=20, y=top_y."""
    theme = theme if isinstance(theme, str) else ''
    tkey = theme if theme in _THEMES_ALL else 'compute'
    accent = _THEMES_ALL[tkey][0]
    labels = _extract_labels(fields, _STACK_DEFAULTS)
    n_layers = 3 if len(labels) <= 3 else 4
    pins = _STACK_PINS_3 if n_layers == 3 else _STACK_PINS_4

    out = [
        f'<g transform="translate(20,{top_y})" data-rig="stack" data-theme="{tkey}" data-layers="{n_layers}">',
        _STACK_PLATE,
    ]
    if _valid_hero(hero_step, pins):
        hx, hy = pins[hero_step][:2]
        out.append(_hero_halo(accent, hx, hy))
    out.append(_STACK_BODIES[(tkey, n_layers)])
    add = out.append
    _emit_pins(add, pins, labels, accent, surface=surface, hero_step=hero_step, size=10, wrap=14)
    add('</g>')
    return ''.join(out), _STACK_H
