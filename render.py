"""High-speed pure-Python stdlib SVG renderer v3 with Emil Design-Eng polish & interactive hooks."""
from functools import lru_cache
from math import isfinite
import re
from iso_bench import _XML_ESC, iso_mechanism_rig, iso_states_console, iso_thermal_rig
from iso_rigs_extra import iso_circuit_rig, iso_stack_rig, iso_wave_rig

_FONT_SANS = "system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif"
_FONT_MONO = "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"

# Layout dimensions
_W = 440
_PAD = 20
_INNER_W = 400
_HEADER_H = 54

# Visual design tokens synthesized from Taste Labs search references:
# - Meridian Design Language (deck:8822da8b52bc): warm paper/white cards, graphite-first
#   hierarchy, Cobalt (#2E63F1) primary, 6-swatch categorical ramp, dark pill (#181816), mono labels
# - Francesco Franchi / IL Global Report (sha256:e3634de0...): archival vellum, Slate-Blue (#2B5C8F)
#   and Vermilion (#D94F34) editorial accents, hairline rules
# - Toneform (toneform.app) & Incentex (sha256:50bedd32...): warm stone neutrals (#F6F4EF/#DDD9CF),
#   near-black ink (#14130F), crisp architectural geometry & directional markers
_BG_CANVAS = '#F6F4EF'
_BG_CARD = '#FFFFFF'
_BG_SUBTLE = '#EFECE5'
_BORDER = '#DDD9CF'
_BORDER_STRONG = '#C4BEB1'
_SHADOW_INK = '#14130F'
_INK = '#14130F'
_INK_2 = '#4A473F'
_INK_3 = '#71706B'
_PILL_DARK = '#181816'
_PILL_DARK_TXT = '#FBFBF9'
_R_CANVAS = 10
_R_CARD = 6
_R_BADGE = 4

# Category badge themes: (fill, stroke, text, dot, label)
_KIND_BADGE = {
    'FLOW':      ('#EEF3FE', '#C5D5FB', '#1C3FA8', '#2E63F1', 'FLOW'),
    'COMPARE':   ('#F4F0FC', '#D4C3F2', '#4E2B96', '#7B4FD1', 'COMPARE'),
    'BRANCH':    ('#EDF7F2', '#B3DFCA', '#104E34', '#1C7C54', 'BRANCH'),
    'CYCLE':     ('#FDF1EE', '#F3C4B9', '#9A2D18', '#D94F34', 'CYCLE'),
    'PARTS':     ('#FDF5E9', '#F0D2A2', '#854D09', '#C97A14', 'PARTS'),
    'MECHANISM': ('#EFECE5', '#C4BEB1', '#14130F', '#4A473F', 'MECHANISM'),
    'STATES':    ('#EBF7F7', '#B4DFDF', '#0B5E5E', '#0F8C8C', 'STATES'),
    'WAVE':      ('#F4F0FC', '#D4C3F2', '#4E2B96', '#7B4FD1', 'WAVE'),
    'CIRCUIT':   ('#FDF5E9', '#F0D2A2', '#854D09', '#C97A14', 'CIRCUIT'),
    'STACK':     ('#EEF3FE', '#C5D5FB', '#1C3FA8', '#2E63F1', 'STACK'),
}

# Theme accent palettes: (primary, secondary, tint, border, text)
_THEME_PALETTE = {
    'thermal':    ('#D94F34', '#2B5C8F', '#FDF1EE', '#F3C4B9', '#9A2D18'),
    'bio':        ('#0F8C8C', '#1C7C54', '#EBF7F7', '#B4DFDF', '#0B5E5E'),
    'mechanical': ('#C97A14', '#2E63F1', '#FDF5E9', '#F0D2A2', '#854D09'),
    'wave':       ('#7B4FD1', '#2B5C8F', '#F4F0FC', '#D4C3F2', '#4E2B96'),
    'electro':    ('#2E63F1', '#C97A14', '#EEF3FE', '#C5D5FB', '#1C3FA8'),
    'compute':    ('#2E63F1', '#7B4FD1', '#EEF3FE', '#C5D5FB', '#1C3FA8'),
    'general':    ('#2E63F1', '#0F8C8C', '#EEF3FE', '#C5D5FB', '#1C3FA8'),
}

# Meridian 6-swatch categorical palette for PARTS anatomy breakdown: (accent, tint, text)
_PART_COLORS = (
    ('#2E63F1', '#EEF3FE', '#1C3FA8'),
    ('#0F8C8C', '#EBF7F7', '#0B5E5E'),
    ('#C97A14', '#FDF5E9', '#854D09'),
    ('#D94F34', '#FDF1EE', '#9A2D18'),
    ('#7B4FD1', '#F4F0FC', '#4E2B96'),
    ('#C73B6B', '#FCEEF3', '#8B1F45'),
)

# Gauge bar accents (Meridian categorical)
_GAUGE_COLORS = ('#0F8C8C', '#2E63F1', '#C97A14')

# Precomputed 16x16 vector glyph icon fragments (drawn inside 0..16 box, stroke-based)
_ICONS = {
    'heat':     '<path d="M8 2c2.2 2.4 4 4.4 4 7a4 4 0 1 1-8 0c0-1.6.8-3 1.8-4.2.2 1.2 1 2 1.8 2-.4-1.8.1-3.4.4-4.8Z"/>',
    'cold':     '<path d="M8 2v12M2.8 5l10.4 6M13.2 5L2.8 11M6.5 3.5L8 5l1.5-1.5M6.5 12.5L8 11l1.5 1.5"/>',
    'motor':    '<circle cx="8" cy="8" r="2.2"/><path d="M8 2.2v2.4M8 11.4v2.4M2.2 8h2.4M11.4 8h2.4M3.9 3.9l1.7 1.7M10.4 10.4l1.7 1.7"/>',
    'heart':    '<path d="M8 13.5S2.5 10.1 2.5 6.2A3 3 0 0 1 8 4.4a3 3 0 0 1 5.5 1.8c0 3.9-5.5 7.3-5.5 7.3Z"/>',
    'drop':     '<path d="M8 2.2S3.5 7.2 3.5 10.2a4.5 4.5 0 0 0 9 0C12.5 7.2 8 2.2 8 2.2Z"/>',
    'bolt':     '<path d="M9 1.8L3.5 9h4.2L7 14.2 12.5 7H8.3L9 1.8Z"/>',
    'wave':     '<path d="M1.8 8c1.5-3.2 3-3.2 4.1 0s2.6 3.2 4.1 0 2.7-3.2 4.2 0"/>',
    'chip':     '<rect x="4.5" y="4.5" width="7" height="7" rx="1.2"/><path d="M6.5 2v2.5M9.5 2v2.5M6.5 11.5V14M9.5 11.5V14M2 6.5h2.5M2 9.5h2.5M11.5 6.5H14M11.5 9.5H14"/>',
    'clock':    '<circle cx="8" cy="8" r="5.8"/><path d="M8 4.8V8l2.4 1.5"/>',
    'shield':   '<path d="M8 2l5 2v3.8c0 3.2-2.1 5.4-5 6.4-2.9-1-5-3.2-5-6.4V4l5-2Z"/>',
    'spark':    '<path d="M8 1.8l1.4 4.8L14.2 8l-4.8 1.4L8 14.2l-1.4-4.8L1.8 8l4.8-1.4L8 1.8Z"/>',
    'gear':     '<circle cx="8" cy="8" r="2.5"/><path d="M8 2v1.6M8 12.4V14M2 8h1.6M12.4 8H14M3.8 3.8l1.1 1.1M11.1 11.1l1.1 1.1M12.2 3.8l-1.1 1.1M4.9 11.1l-1.1 1.1"/>',
    'check':    '<path d="M3.2 8.4l3.1 3.1 6.5-6.8"/>',
    'question': '<path d="M5.8 6a2.3 2.3 0 1 1 3.6 1.9c-.9.6-1.4 1.1-1.4 2.1"/><circle cx="8" cy="12.6" r="0.7" fill="currentColor" stroke="none"/>',
}

_RESULT_KEYWORDS = (
    'answer', 'output', 'result', 'conclusion', 'speedup', 'share', 'return',
)

_THERMAL_CUES = (
    'heat', 'thermal', 'refrigerant', 'evaporat', 'condens', 'cool',
)


def _wrap(text, limit):
    """Fast zero-regex word wrapper with hard-wrap fallback for unbreakable tokens."""
    if not text:
        return ()
    if len(text) <= limit:
        return (text,)
    words = text.split()
    lines = []
    cur = ''
    for w in words:
        lw = len(w)
        if not cur:
            if lw <= limit:
                cur = w
            else:
                idx = 0
                while lw - idx > limit:
                    lines.append(w[idx:idx + limit])
                    idx += limit
                cur = w[idx:]
        elif len(cur) + 1 + lw <= limit:
            cur = cur + ' ' + w
        else:
            lines.append(cur)
            if lw <= limit:
                cur = w
            else:
                idx = 0
                while lw - idx > limit:
                    lines.append(w[idx:idx + limit])
                    idx += limit
                cur = w[idx:]
    if cur:
        lines.append(cur)
    return lines


def _extract_matrix(body):
    """Extract a [[...]] matrix expression if present (zero-regex)."""
    start = body.find('[[')
    if start == -1:
        return None
    end = body.find(']]', start + 2)
    if end == -1:
        return None
    prefix_start = start
    while prefix_start > 0 and body[prefix_start - 1] not in ' :;.,(\n':
        prefix_start -= 1
    if start - prefix_start <= 8:
        start = prefix_start
    return body[start:end + 2]


def _parse_num_token(tok):
    """Parse a positive number, fraction (a/b), or percentage (n%) from a token."""
    t = tok.strip('.,;:()[]{}!?≈≠<>≤≥"\'')
    if not t:
        return None
    is_pct = False
    if t.endswith('%'):
        is_pct = True
        t = t[:-1]
    if '/' in t:
        parts = t.split('/')
        if len(parts) == 2 and parts[0] and parts[1]:
            try:
                num = float(parts[0])
                den = float(parts[1])
                if den > 0 and num >= 0 and isfinite(den) and isfinite(num) and isfinite(num / den):
                    return (num / den, tok.strip('.,;:()[]{}!?"\''))
            except ValueError:
                return None
        return None
    try:
        val = float(t)
        if val >= 0 and isfinite(val):
            raw = tok.strip('.,;:()[]{}!?"\'')
            return (val / 100.0 if is_pct else val, raw)
    except ValueError:
        return None
    return None


def _find_key_number(text):
    """Find the most salient numeric result in a comparison card (zero-regex)."""
    tokens = text.split()
    best = None
    best_score = -1
    prev = ''
    for tok in tokens:
        parsed = _parse_num_token(tok)
        if parsed is not None:
            val, raw = parsed
            if prev in ('=', '≈', '→', 'is', 'Answer:', 'answer:', 'Output:', 'cut'):
                score = 9 if (raw.endswith('%') or ('/' in raw and val <= 1.0)) else 8
            elif '/' in raw and val <= 1.0:
                score = 4
            elif raw.endswith('%'):
                score = 3
            else:
                score = 1
            if score >= best_score:
                best_score = score
                best = (val, raw)
        prev = tok
    return best


_LABELED_RATE = re.compile(r'\b((?:Team\s+)?[A-Z]):?\s+(\d+/\d+)(?=\s|[;,.]|$)')


def _extract_compare_pair(fields):
    """Extract a comparable pair (label1, val1, raw1, label2, val2, raw2) or None."""
    if len(fields) < 2:
        return None
    t0, b0 = fields[0]
    t1, b1 = fields[1]

    if t0.lower().startswith('within') and t1.lower().startswith(('overall', 'pooled')):
        rates = _LABELED_RATE.findall(b1)
        if len(rates) == 2 and rates[0][0] != rates[1][0]:
            (label0, raw0), (label1, raw1) = rates
            p0, p1 = _parse_num_token(raw0), _parse_num_token(raw1)
            if p0 and p1 and 0 < p0[0] <= 1 and 0 < p1[0] <= 1:
                return label0, p0[0], raw0, label1, p1[0], raw1
        return None

    n0 = _find_key_number(b0)
    n1 = _find_key_number(b1)
    if n0 is not None and n1 is not None:
        v0, r0 = n0
        v1, r1 = n1
        if v0 > 0 and v1 > 0:
            p0 = r0.endswith('%') or ('/' in r0 and v0 <= 1.0)
            p1 = r1.endswith('%') or ('/' in r1 and v1 <= 1.0)
            if p0 == p1:
                l0 = t0[:18] + ('…' if len(t0) > 18 else '')
                l1 = t1[:18] + ('…' if len(t1) > 18 else '')
                return (l0, v0, r0, l1, v1, r1)
    return None


def _is_result_step(title, body):
    tl = title.lower()
    for kw in _RESULT_KEYWORDS:
        if kw in tl:
            return True
    bl = body.lower()
    return bl.startswith('output =') or bl.startswith('answer:') or bl.startswith('yes:') or bl.startswith('no:')


def _is_thermal_cycle(term, fields, theme):
    if theme == 'thermal':
        return True
    tl = term.lower()
    for cue in _THERMAL_CUES:
        if cue in tl:
            return True
    for title, body in fields:
        s = (title + ' ' + body).lower()
        for cue in _THERMAL_CUES:
            if cue in s:
                return True
    return False


def _emit_text_lines(add, x, y, lines, size, fill, weight=None, lh=17, esc=_XML_ESC, cls=None):
    w_attr = f' font-weight="{weight}"' if weight else ''
    c_attr = f' class="{cls}"' if cls else ''
    for j, line in enumerate(lines):
        add(f'<text x="{x}" y="{y + j * lh}" font-size="{size}" fill="{fill}"{w_attr}{c_attr}>'
            f'{line.translate(esc)}</text>')


def _emit_icon(add, name, x, y, color):
    frag = _ICONS.get(name)
    if frag:
        add(f'<g transform="translate({x},{y})" fill="none" stroke="{color}" '
            f'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" color="{color}">'
            f'{frag}</g>')


def _emit_stat_pill(add, text, right_x, y, fill, stroke, color, esc=_XML_ESC):
    if not text:
        return
    s = text[:24] + ('…' if len(text) > 24 else '')
    pw = max(44, len(s) * 6 + 16)
    px = right_x - pw
    add(f'<rect x="{px}" y="{y}" width="{pw}" height="18" rx="{_R_BADGE}" fill="{fill}" stroke="{stroke}" stroke-width="0.9"/>')
    add(f'<text x="{px + pw // 2}" y="{y + 12.2}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9" '
        f'font-weight="600" fill="{color}" class="hc-num">{s.translate(esc)}</text>')


def _render_flow(add, fields, start_y, icons, stats, esc=_XML_ESC):
    y = start_y
    n = len(fields)
    for i, (title, body) in enumerate(fields):
        if 'sqrt(' in body:
            body = body.replace('sqrt(d_k)', '√dₖ')
        is_res = (i == n - 1 and n > 1 and _is_result_step(title, body))
        mat = _extract_matrix(body) if '[[' in body else None
        icon = icons[i] if icons and i < len(icons) else None
        stat = stats[i] if stats and i < len(stats) else ''

        title_lim = 26 if (is_res or stat) else 38
        t_lines = _wrap(title, title_lim)
        b_lines = _wrap(body, 46)
        h = 16 + max(1, len(t_lines)) * 18 + 5 + len(b_lines) * 17 + (28 if mat else 0) + 12

        add(f'<g class="hc-node" data-step="{i}" data-role="card">')
        add(f'<rect x="20" y="{y + 1.5}" width="400" height="{h}" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.04"/>')
        if is_res:
            add(f'<rect x="20" y="{y}" width="400" height="{h}" rx="{_R_CARD}" fill="#EDF7F2" stroke="#B3DFCA" stroke-width="1"/>')
            add(f'<rect x="20" y="{y}" width="3.5" height="{h}" rx="1.75" fill="#1C7C54"/>')
            badge_fill = '#1C7C54'
            if stat:
                _emit_stat_pill(add, stat, 408, y + 10, '#D6EFE3', '#95D2B4', '#104E34', esc)
            else:
                add(f'<rect x="356" y="{y + 10}" width="52" height="18" rx="{_R_BADGE}" fill="{_PILL_DARK}"/>')
                add(f'<text x="382" y="{y + 22}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="8.8" font-weight="700" fill="{_PILL_DARK_TXT}" letter-spacing="0.45">RESULT</text>')
        else:
            add(f'<rect x="20" y="{y}" width="400" height="{h}" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{_BORDER}" stroke-width="1"/>')
            badge_fill = '#2E63F1'
            if stat:
                _emit_stat_pill(add, stat, 408, y + 10, _BG_SUBTLE, _BORDER, _INK_2, esc)

        cy = y + 23
        if icon and icon in _ICONS:
            add(f'<rect x="30" y="{cy - 12}" width="24" height="24" rx="5" fill="{"#D6EFE3" if is_res else "#EEF3FE"}" stroke="{"#95D2B4" if is_res else "#C5D5FB"}" stroke-width="0.9"/>')
            _emit_icon(add, icon, 34, cy - 8, badge_fill)
        else:
            add(f'<rect x="30" y="{cy - 11.5}" width="24" height="23" rx="{_R_BADGE}" fill="{badge_fill}"/>')
            add(f'<text x="42" y="{cy + 3.6}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="10" font-weight="700" fill="#FFFFFF" class="hc-num">0{i + 1}</text>')

        _emit_text_lines(add, 64, y + 26, t_lines, '13.5', '#104E34' if is_res else _INK, '600', 18, esc)
        body_y = y + 26 + max(1, len(t_lines)) * 18 + 2
        _emit_text_lines(add, 64, body_y, b_lines, '12', '#175E40' if is_res else _INK_2, None, 17, esc)

        if mat:
            my = body_y + len(b_lines) * 17 - 4
            mw = min(340, max(90, len(mat) * 7 + 20))
            add(f'<rect x="64" y="{my}" width="{mw}" height="22" rx="{_R_BADGE}" fill="{_BG_SUBTLE}" stroke="{_BORDER_STRONG}" stroke-width="0.9"/>')
            add(f'<text x="74" y="{my + 14.5}" font-family="{_FONT_MONO}" font-size="11" fill="{_INK}" class="hc-num">{mat.translate(esc)}</text>')
        add('</g>')

        if i < n - 1:
            ay = y + h
            add(f'<g class="hc-flow-arrow" data-role="arrow">')
            add(f'<line x1="220" y1="{ay + 2}" x2="220" y2="{ay + 12}" stroke="{_INK_3}" stroke-width="1.4" stroke-linecap="round"/>')
            add(f'<polygon points="215.5,{ay + 10.5} 224.5,{ay + 10.5} 220,{ay + 16.5}" fill="{_INK_2}"/>')
            add('</g>')

        y += h + (18 if i < n - 1 else 16)
    return y


def _render_compare(add, fields, start_y, icons, stats, esc=_XML_ESC):
    if len(fields) != 2:
        return _render_flow(add, fields, start_y, icons, stats, esc)

    top = start_y
    cols = []
    max_h = 0
    for idx in (0, 1):
        title, body = fields[idx]
        if 'sqrt(' in body:
            body = body.replace('sqrt(d_k)', '√dₖ')
        t_lines = _wrap(title, 19)
        b_lines = _wrap(body, 23)
        stat = stats[idx] if stats and idx < len(stats) else ''
        h = 22 + max(1, len(t_lines)) * 18 + 6 + len(b_lines) * 17 + (22 if stat else 0) + 14
        if h > max_h:
            max_h = h
        cols.append((t_lines, b_lines, stat))

    themes = (
        (20, '#2E63F1', '#EEF3FE', '#1C3FA8'),
        (228, '#0F8C8C', '#EBF7F7', '#0B5E5E'),
    )
    for idx, (x, accent, tint, title_col) in enumerate(themes):
        t_lines, b_lines, stat = cols[idx]
        add(f'<g class="hc-node" data-step="{idx}" data-role="card">')
        add(f'<rect x="{x}" y="{top + 1.5}" width="192" height="{max_h}" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.04"/>')
        add(f'<rect x="{x}" y="{top}" width="192" height="{max_h}" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{_BORDER}" stroke-width="1"/>')
        add(f'<rect x="{x + 1}" y="{top + 1}" width="190" height="3.5" rx="1.5" fill="{accent}"/>')
        _emit_text_lines(add, x + 13, top + 27, t_lines, '13.5', title_col, '600', 18, esc)
        body_y = top + 27 + max(1, len(t_lines)) * 18 + 3
        _emit_text_lines(add, x + 13, body_y, b_lines, '12', _INK_2, None, 17, esc)
        if stat:
            _emit_stat_pill(add, stat, x + 180, top + max_h - 26, tint, accent, title_col, esc)
        add('</g>')

    vsy = top + max_h // 2
    add(f'<rect x="206" y="{vsy - 13}" width="28" height="26" rx="5" fill="{_PILL_DARK}" stroke="{_BG_CANVAS}" stroke-width="3"/>')
    add(f'<text x="220" y="{vsy + 3.5}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" fill="{_PILL_DARK_TXT}" letter-spacing="0.4">VS</text>')

    y = top + max_h + 14
    comp = _extract_compare_pair(fields)
    if comp is not None:
        l0, v0, r0, l1, v1, r1 = comp
        scale = max(v0, v1)
        proportion = (v0 / scale) / (v0 / scale + v1 / scale)
        bar_w = 368
        w0 = max(24, min(bar_w - 24, int(round(bar_w * proportion))))
        w1 = bar_w - w0 - 2

        add(f'<rect x="20" y="{y + 1.5}" width="400" height="66" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.035"/>')
        add(f'<rect x="20" y="{y}" width="400" height="66" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{_BORDER}" stroke-width="1"/>')
        add(f'<text x="36" y="{y + 19}" font-family="{_FONT_MONO}" font-size="8.8" font-weight="700" fill="{_INK_3}" letter-spacing="0.55">PROPORTIONAL SCALE</text>')

        by = y + 27
        add(f'<rect x="36" y="{by}" width="{w0}" height="10" rx="2.5" fill="#2E63F1"/>')
        add(f'<rect x="{36 + w0 + 2}" y="{by}" width="{w1}" height="10" rx="2.5" fill="#0F8C8C"/>')

        ly = y + 54
        left_txt = f'{l0}: {r0}'.translate(esc)
        right_txt = f'{l1}: {r1}'.translate(esc)
        add(f'<rect x="36" y="{ly - 7.5}" width="7" height="7" rx="1.5" fill="#2E63F1"/>')
        add(f'<text x="48" y="{ly}" font-family="{_FONT_MONO}" font-size="10.2" font-weight="600" fill="#1C3FA8" class="hc-num">{left_txt}</text>')
        add(f'<text x="404" y="{ly}" text-anchor="end" font-family="{_FONT_MONO}" font-size="10.2" font-weight="600" fill="#0B5E5E" class="hc-num">{right_txt}</text>')
        y += 82
    else:
        y += 4
    return y


def _render_branch(add, fields, start_y, icons, stats, esc=_XML_ESC):
    if len(fields) != 3:
        return _render_flow(add, fields, start_y, icons, stats, esc)

    top = start_y
    t0, b0 = fields[0]
    if 'sqrt(' in b0:
        b0 = b0.replace('sqrt(d_k)', '√dₖ')
    t0_lines = _wrap(t0, 38)
    b0_lines = _wrap(b0, 44)
    h0 = 16 + max(1, len(t0_lines)) * 18 + 5 + len(b0_lines) * 17 + 12 + (22 if stats and stats[0] else 0)

    add(f'<g class="hc-node" data-step="0" data-role="card">')
    add(f'<rect x="20" y="{top + 1.5}" width="400" height="{h0}" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.04"/>')
    add(f'<rect x="20" y="{top}" width="400" height="{h0}" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="#C5D5FB" stroke-width="1"/>')
    add(f'<rect x="20" y="{top}" width="3.5" height="{h0}" rx="1.75" fill="#2E63F1"/>')

    dcx, dcy = 44, top + h0 // 2
    add(f'<polygon points="{dcx},{dcy - 12} {dcx + 12},{dcy} {dcx},{dcy + 12} {dcx - 12},{dcy}" fill="#EEF3FE" stroke="#2E63F1" stroke-width="1.2"/>')
    _emit_icon(add, 'question', dcx - 8, dcy - 8, '#1C3FA8')

    _emit_text_lines(add, 68, top + 25, t0_lines, '13.5', _INK, '600', 18, esc)
    _emit_text_lines(add, 68, top + 25 + max(1, len(t0_lines)) * 18 + 2, b0_lines, '12', _INK_2, None, 17, esc)
    _emit_stat_pill(add, stats[0] if stats else '', 404, top + h0 - 25, '#EEF3FE', '#C5D5FB', '#1C3FA8', esc)
    add('</g>')

    fy0 = top + h0
    fmid = fy0 + 16
    fy1 = fy0 + 42

    add('<g class="hc-flow-arrow" data-role="arrow">')
    add(f'<path d="M220 {fy0}v16H116v22M220 {fmid}H324v22" fill="none" stroke="{_INK_3}" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>')
    add(f'<polygon points="111.5,{fy1 - 6} 120.5,{fy1 - 6} 116,{fy1}" fill="#1C7C54"/>')
    add(f'<polygon points="319.5,{fy1 - 6} 328.5,{fy1 - 6} 324,{fy1}" fill="#D94F34"/>')
    add('</g>')

    lbl_yes = (fields[1][0].strip()[:8] or 'YES').upper()
    lbl_no = (fields[2][0].strip()[:8] or 'NO').upper()

    add(f'<rect x="92" y="{fmid - 9}" width="48" height="18" rx="{_R_BADGE}" fill="#EDF7F2" stroke="#1C7C54" stroke-width="1"/>')
    add(f'<text x="116" y="{fmid + 3}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9" font-weight="700" fill="#104E34">{lbl_yes.translate(esc)}</text>')

    add(f'<rect x="300" y="{fmid - 9}" width="48" height="18" rx="{_R_BADGE}" fill="#FDF1EE" stroke="#D94F34" stroke-width="1"/>')
    add(f'<text x="324" y="{fmid + 3}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9" font-weight="700" fill="#9A2D18">{lbl_no.translate(esc)}</text>')

    oy = fy1 + 2
    outcomes = []
    max_oh = 0
    for idx in (1, 2):
        ti, bi = fields[idx]
        if 'sqrt(' in bi:
            bi = bi.replace('sqrt(d_k)', '√dₖ')
        tl = _wrap(ti, 19)
        bl = _wrap(bi, 23)
        oh = 22 + max(1, len(tl)) * 18 + 6 + len(bl) * 17 + 14 + (22 if idx < len(stats or ()) and stats[idx] else 0)
        if oh > max_oh:
            max_oh = oh
        outcomes.append((tl, bl))

    o_themes = (
        (1, 20, '#1C7C54', '#B3DFCA', '#104E34'),
        (2, 228, '#D94F34', '#F3C4B9', '#9A2D18'),
    )
    for step_idx, x, accent, border, tcol in o_themes:
        tl, bl = outcomes[step_idx - 1]
        add(f'<g class="hc-node" data-step="{step_idx}" data-role="card">')
        add(f'<rect x="{x}" y="{oy + 1.5}" width="192" height="{max_oh}" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.04"/>')
        add(f'<rect x="{x}" y="{oy}" width="192" height="{max_oh}" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{border}" stroke-width="1"/>')
        add(f'<rect x="{x + 1}" y="{oy + 1}" width="190" height="3.5" rx="1.5" fill="{accent}"/>')
        _emit_text_lines(add, x + 13, oy + 27, tl, '13.5', tcol, '600', 18, esc)
        _emit_text_lines(add, x + 13, oy + 27 + max(1, len(tl)) * 18 + 3, bl, '12', _INK_2, None, 17, esc)
        _emit_stat_pill(add, stats[step_idx] if step_idx < len(stats or ()) else '',
                       x + 180, oy + max_oh - 25, _BG_CANVAS, border, tcol, esc)
        add('</g>')

    return oy + max_oh + 18


def _render_cycle(add, fields, start_y, term, theme, icons, stats, modes, esc=_XML_ESC):
    n = len(fields)
    thermal = _is_thermal_cycle(term, fields, theme)
    if thermal and n == 4 and all(
        role in title.lower()
        for role, (title, _) in zip(('evaporat', 'compress', 'condens', 'valve'), fields)
    ):
        rig_svg, rig_h = iso_thermal_rig(start_y, fields, theme='thermal', modes=modes)
        add(rig_svg)
        start_y += rig_h + 14

    if n == 4:
        top = start_y
        cards = []
        for i, (title, body) in enumerate(fields):
            if 'sqrt(' in body:
                body = body.replace('sqrt(d_k)', '√dₖ')
            tl = _wrap(title, 15)
            bl = _wrap(body, 22)
            stat = stats[i] if stats and i < len(stats) else ''
            h = 20 + max(1, len(tl)) * 17 + 5 + len(bl) * 16 + (22 if stat else 0) + 12
            cards.append((tl, bl, h, stat))

        h_row1 = max(cards[0][2], cards[1][2])
        h_row2 = max(cards[2][2], cards[3][2])
        gap_y = 30
        y1 = top
        y2 = top + h_row1 + gap_y

        coords = (
            (0, 20,  y1, h_row1),
            (1, 234, y1, h_row1),
            (2, 234, y2, h_row2),
            (3, 20,  y2, h_row2),
        )

        # Thermal polarity per quadrant: 0=cold coil, 1=warm/compress, 2=hot coil, 3=cool/expand
        for idx, x, y, h in coords:
            tl, bl, _, stat = cards[idx]
            icon = icons[idx] if icons and idx < len(icons) else None
            if thermal:
                is_hot = (idx in (1, 2))
                c_accent = '#D94F34' if is_hot else '#2B5C8F'
                c_border = '#F3C4B9' if is_hot else '#BDD2E7'
                c_tint = '#FDF1EE' if is_hot else '#EDF3F9'
                c_tcol = '#9A2D18' if is_hot else '#1B3B5E'
                coil_role = 'coil-hot' if idx == 2 else ('coil-cold' if idx == 0 else None)
            else:
                c_accent = '#7B4FD1'
                c_border = '#D4C3F2'
                c_tint = '#F4F0FC'
                c_tcol = '#4E2B96'
                coil_role = None

            add(f'<g class="hc-node" data-step="{idx}" data-role="card">')
            add(f'<rect x="{x}" y="{y + 1.5}" width="186" height="{h}" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.04"/>')
            add(f'<rect x="{x}" y="{y}" width="186" height="{h}" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{c_border}" stroke-width="1"/>')
            if thermal:
                # Top thermal bar + subtle serpentine coil motif on primary cold/hot stages
                add(f'<rect x="{x + 1}" y="{y + 1}" width="184" height="3.5" rx="1.5" fill="{c_accent}"/>')
                if coil_role:
                    add(f'<g data-role="{coil_role}">')
                    cx_coil = x + 152
                    cy_coil = y + 14
                    add(f'<path d="M{cx_coil} {cy_coil}q4-3 8 0t8 0t8 0M{cx_coil} {cy_coil + 5}q4-3 8 0t8 0t8 0" '
                        f'fill="none" stroke="{c_accent}" stroke-width="1.3" stroke-linecap="round" opacity="0.75"/>')
                    add('</g>')

            if icon and icon in _ICONS:
                add(f'<rect x="{x + 10}" y="{y + 10}" width="22" height="22" rx="4.5" fill="{c_tint}" stroke="{c_border}" stroke-width="0.9"/>')
                _emit_icon(add, icon, x + 13, y + 13, c_accent)
            else:
                add(f'<rect x="{x + 10}" y="{y + 11}" width="21" height="20" rx="{_R_BADGE}" fill="{c_accent}"/>')
                add(f'<text x="{x + 20.5}" y="{y + 24.5}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" fill="#FFFFFF" class="hc-num">0{idx + 1}</text>')

            _emit_text_lines(add, x + 38, y + 25, tl, '13', c_tcol, '600', 17, esc)
            _emit_text_lines(add, x + 13, y + 25 + max(1, len(tl)) * 17 + 4, bl, '12', _INK_2, None, 16, esc)
            if stat:
                _emit_stat_pill(add, stat, x + 174, y + h - 25, c_tint, c_border, c_tcol, esc)
            add('</g>')

        # Clockwise directional arrows closing the orbital loop
        arr_top = '#D94F34' if thermal else '#7B4FD1'
        arr_right = '#D94F34' if thermal else '#7B4FD1'
        arr_bot = '#2B5C8F' if thermal else '#7B4FD1'
        arr_left = '#2B5C8F' if thermal else '#7B4FD1'

        ay1 = y1 + h_row1 // 2
        add(f'<g class="hc-flow-arrow" data-role="arrow">')
        add(f'<line x1="208" y1="{ay1}" x2="227" y2="{ay1}" stroke="{arr_top}" stroke-width="1.7" stroke-linecap="round"/>')
        add(f'<polygon points="225,{ay1 - 4.2} 225,{ay1 + 4.2} 232,{ay1}" fill="{arr_top}"/>')
        add('</g>')

        add(f'<g class="hc-flow-arrow" data-role="arrow">')
        add(f'<line x1="327" y1="{y1 + h_row1 + 2}" x2="327" y2="{y2 - 7}" stroke="{arr_right}" stroke-width="1.7" stroke-linecap="round"/>')
        add(f'<polygon points="322.8,{y2 - 8} 331.2,{y2 - 8} 327,{y2 - 1}" fill="{arr_right}"/>')
        add('</g>')

        ay2 = y2 + h_row2 // 2
        add(f'<g class="hc-flow-arrow" data-role="arrow">')
        add(f'<line x1="232" y1="{ay2}" x2="213" y2="{ay2}" stroke="{arr_bot}" stroke-width="1.7" stroke-linecap="round"/>')
        add(f'<polygon points="215,{ay2 - 4.2} 215,{ay2 + 4.2} 208,{ay2}" fill="{arr_bot}"/>')
        add('</g>')

        add(f'<g class="hc-flow-arrow" data-role="arrow">')
        add(f'<line x1="113" y1="{y2 - 2}" x2="113" y2="{y1 + h_row1 + 7}" stroke="{arr_left}" stroke-width="1.7" stroke-linecap="round"/>')
        add(f'<polygon points="108.8,{y1 + h_row1 + 8} 117.2,{y1 + h_row1 + 8} 113,{y1 + h_row1 + 1}" fill="{arr_left}"/>')
        add('</g>')

        # Center orbital / reversing valve glyph
        cy_mid = y1 + h_row1 + gap_y // 2
        hub_stroke = _BORDER_STRONG if thermal else '#D4C3F2'
        hub_fill = _BG_CARD if thermal else '#F4F0FC'
        add(f'<g data-role="rotor" style="transform-box:fill-box;transform-origin:center">')
        add(f'<circle cx="220" cy="{cy_mid}" r="11" fill="{hub_fill}" stroke="{hub_stroke}" stroke-width="1"/>')
        if thermal:
            add(f'<path d="M216 {cy_mid - 3.5}a4.8 4.8 0 0 1 8 0" fill="none" stroke="#D94F34" stroke-width="1.5" stroke-linecap="round"/>')
            add(f'<path d="M224 {cy_mid + 3.5}a4.8 4.8 0 0 1-8 0" fill="none" stroke="#2B5C8F" stroke-width="1.5" stroke-linecap="round"/>')
            add(f'<polygon points="223,{cy_mid - 5.5} 225.5,{cy_mid - 2.5} 221.5,{cy_mid - 2.5}" fill="#D94F34"/>')
            add(f'<polygon points="217,{cy_mid + 5.5} 214.5,{cy_mid + 2.5} 218.5,{cy_mid + 2.5}" fill="#2B5C8F"/>')
        else:
            add(f'<path d="M217 {cy_mid - 3}a4 4 0 1 1 -1 4" fill="none" stroke="#7B4FD1" stroke-width="1.4" stroke-linecap="round"/>')
            add(f'<polygon points="214,{cy_mid - 1} 218,{cy_mid - 4} 218,{cy_mid + 1}" fill="#7B4FD1"/>')
        add('</g>')

        return y2 + h_row2 + 18

    if n == 3:
        top = start_y
        cards = []
        for i, (title, body) in enumerate(fields):
            if 'sqrt(' in body:
                body = body.replace('sqrt(d_k)', '√dₖ')
            tl = _wrap(title, 16)
            bl = _wrap(body, 22)
            stat = stats[i] if stats and i < len(stats) else ''
            h = 20 + max(1, len(tl)) * 17 + 5 + len(bl) * 16 + (22 if stat else 0) + 12
            cards.append((tl, bl, h, stat))

        h1 = cards[0][2]
        h_bot = max(cards[1][2], cards[2][2])
        y2 = top + h1 + 32

        coords = (
            (0, 120, top, h1, 200),
            (1, 232, y2,  h_bot, 188),
            (2, 20,  y2,  h_bot, 188),
        )
        c_accent = '#D94F34' if thermal else '#7B4FD1'
        c_border = '#F3C4B9' if thermal else '#D4C3F2'
        c_tcol = '#9A2D18' if thermal else '#4E2B96'
        for idx, x, y, h, w in coords:
            tl, bl, _, stat = cards[idx]
            add(f'<g class="hc-node" data-step="{idx}" data-role="card">')
            add(f'<rect x="{x}" y="{y + 1.5}" width="{w}" height="{h}" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.04"/>')
            add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{c_border}" stroke-width="1"/>')
            add(f'<rect x="{x + 10}" y="{y + 10}" width="21" height="20" rx="{_R_BADGE}" fill="{c_accent}"/>')
            add(f'<text x="{x + 20.5}" y="{y + 23.5}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" fill="#FFFFFF" class="hc-num">0{idx + 1}</text>')
            _emit_text_lines(add, x + 38, y + 24, tl, '13', c_tcol, '600', 17, esc)
            _emit_text_lines(add, x + 13, y + 24 + max(1, len(tl)) * 17 + 4, bl, '12', _INK_2, None, 16, esc)
            _emit_stat_pill(add, stat, x + w - 12, y + h - 25, _BG_CANVAS, c_border, c_tcol, esc)
            add('</g>')

        add(f'<g class="hc-flow-arrow" data-role="arrow">')
        add(f'<path d="M320 {top + h1 // 2}H342V{y2 - 6}" fill="none" stroke="{c_accent}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>')
        add(f'<polygon points="337.8,{y2 - 8} 346.2,{y2 - 8} 342,{y2 - 1}" fill="{c_accent}"/>')
        ay = y2 + h_bot // 2
        add(f'<line x1="230" y1="{ay}" x2="214" y2="{ay}" stroke="{c_accent}" stroke-width="1.7" stroke-linecap="round"/>')
        add(f'<polygon points="216,{ay - 4.2} 216,{ay + 4.2} 209,{ay}" fill="{c_accent}"/>')
        add(f'<path d="M98 {y2}V{top + h1 // 2}H114" fill="none" stroke="{c_accent}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>')
        add(f'<polygon points="112,{top + h1 // 2 - 4.2} 112,{top + h1 // 2 + 4.2} 119,{top + h1 // 2}" fill="{c_accent}"/>')
        add('</g>')

        return y2 + h_bot + 18

    return _render_flow(add, fields, start_y, icons, stats, esc)


def _extract_part_tokens(fields):
    """Extract leading anatomy tokens like 'https — ...', '/search — ...' if present."""
    tokens = []
    for _, body in fields:
        sep = body.find(' — ')
        if sep == -1:
            sep = body.find(' - ')
        if 0 < sep <= 24:
            tok = body[:sep].strip()
            if tok and ' ' not in tok:
                tokens.append(tok)
            else:
                return None
        else:
            return None
    return tokens if len(tokens) == len(fields) else None


def _render_parts(add, fields, start_y, icons, stats, esc=_XML_ESC):
    y = start_y - 2
    n = len(fields)
    if n == 0:
        return y + 10

    tokens = _extract_part_tokens(fields)
    if tokens:
        is_url = any(t.startswith('http') or '.' in t for t in tokens)
        add(f'<rect x="20" y="{y + 1.5}" width="400" height="44" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.035"/>')
        add(f'<rect x="20" y="{y}" width="400" height="44" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{_BORDER}" stroke-width="1"/>')
        cx = 32
        cy = y + 11
        for i, tok in enumerate(tokens):
            accent, tint, tcol = _PART_COLORS[i % len(_PART_COLORS)]
            tw = max(36, len(tok) * 7 + 16)
            if cx + tw > 408:
                break
            add(f'<g class="hc-node" data-step="{i}" data-role="hotspot">')
            add(f'<rect x="{cx}" y="{cy}" width="{tw}" height="22" rx="{_R_BADGE}" fill="{tint}" stroke="{accent}" stroke-width="0.9"/>')
            add(f'<text x="{cx + tw // 2}" y="{cy + 15}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="11" font-weight="600" fill="{tcol}">{tok.translate(esc)}</text>')
            add('</g>')
            cx += tw + 4
            if is_url and i < n - 1:
                sep = '://' if i == 0 else ('?' if i == n - 2 and '=' in tokens[-1] else '')
                if sep and cx + len(sep) * 7 + 4 < 408:
                    add(f'<text x="{cx + 2}" y="{cy + 15}" font-family="{_FONT_MONO}" font-size="11" font-weight="600" fill="{_INK_3}">{sep}</text>')
                    cx += len(sep) * 7 + 6
        y += 56
    else:
        cx = 20
        row_y = y
        for i, (title, _) in enumerate(fields):
            accent, tint, tcol = _PART_COLORS[i % len(_PART_COLORS)]
            short = title[:18] + ('…' if len(title) > 18 else '')
            cw = len(short) * 6 + 24
            if cx + cw > 420 and cx > 20:
                cx = 20
                row_y += 26
            add(f'<g class="hc-node" data-step="{i}" data-role="hotspot">')
            add(f'<rect x="{cx}" y="{row_y}" width="{cw}" height="21" rx="{_R_BADGE}" fill="{tint}" stroke="{accent}" stroke-width="0.9"/>')
            add(f'<rect x="{cx + 7}" y="{row_y + 7.5}" width="6" height="6" rx="1.5" fill="{accent}"/>')
            add(f'<text x="{cx + 18}" y="{row_y + 14}" font-size="10.5" font-weight="600" fill="{tcol}">{short.translate(esc)}</text>')
            add('</g>')
            cx += cw + 6
        y = row_y + 32

    for i, (title, body) in enumerate(fields):
        if 'sqrt(' in body:
            body = body.replace('sqrt(d_k)', '√dₖ')
        accent, tint, tcol = _PART_COLORS[i % len(_PART_COLORS)]
        stat = stats[i] if stats and i < len(stats) else ''
        t_lines = _wrap(title, 28 if stat else 40)
        b_lines = _wrap(body, 48)
        h = 15 + max(1, len(t_lines)) * 18 + 5 + len(b_lines) * 17 + 12

        add(f'<g class="hc-node" data-step="{i}" data-role="card">')
        add(f'<rect x="20" y="{y + 1.5}" width="400" height="{h}" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.04"/>')
        add(f'<rect x="20" y="{y}" width="400" height="{h}" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{_BORDER}" stroke-width="1"/>')
        add(f'<rect x="20" y="{y}" width="3.5" height="{h}" rx="1.75" fill="{accent}"/>')

        add(f'<rect x="33" y="{y + 17}" width="8" height="8" rx="2" fill="{accent}"/>')
        _emit_text_lines(add, 49, y + 25, t_lines, '13.5', tcol, '600', 18, esc)
        if stat:
            _emit_stat_pill(add, stat, 408, y + 10, tint, accent, tcol, esc)
        _emit_text_lines(add, 37, y + 25 + max(1, len(t_lines)) * 18 + 2, b_lines, '12', _INK_2, None, 17, esc)
        add('</g>')
        y += h + 11

    return y + 6


def _render_mechanism(add, fields, start_y, theme, icons, stats, esc=_XML_ESC,
                      rig_kind='MECHANISM', circuit_roles=None):
    """4-tone isometric benchtop rig (cutaway / wave / circuit / stack) + clickable hotspots + callouts."""
    primary, secondary, tint, border, tcol = _THEME_PALETTE.get(theme, _THEME_PALETTE['mechanical'])
    if rig_kind == 'WAVE':
        rig_svg, rig_h = iso_wave_rig(start_y, fields, theme=theme)
    elif rig_kind == 'CIRCUIT':
        rig_svg, rig_h = iso_circuit_rig(start_y, fields, theme=theme, roles=circuit_roles)
    elif rig_kind == 'STACK':
        rig_svg, rig_h = iso_stack_rig(start_y, fields, theme=theme)
    else:
        rig_svg, rig_h = iso_mechanism_rig(start_y, fields, theme=theme)
    add(rig_svg)

    # Numbered callout cards below
    y = start_y + rig_h + 14
    for i, (title, body) in enumerate(fields):
        if 'sqrt(' in body:
            body = body.replace('sqrt(d_k)', '√dₖ')
        icon = icons[i] if icons and i < len(icons) else None
        stat = stats[i] if stats and i < len(stats) else ''
        t_lines = _wrap(title, 26 if stat else 38)
        b_lines = _wrap(body, 46)
        h = 15 + max(1, len(t_lines)) * 18 + 5 + len(b_lines) * 17 + 12

        add(f'<g class="hc-node" data-step="{i}" data-role="card">')
        add(f'<rect x="20" y="{y + 1.5}" width="400" height="{h}" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.04"/>')
        add(f'<rect x="20" y="{y}" width="400" height="{h}" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{_BORDER}" stroke-width="1"/>')
        add(f'<rect x="20" y="{y}" width="3.5" height="{h}" rx="1.75" fill="{primary}"/>')

        if icon and icon in _ICONS:
            add(f'<rect x="32" y="{y + 11}" width="24" height="24" rx="5" fill="{tint}" stroke="{border}" stroke-width="0.9"/>')
            _emit_icon(add, icon, 36, y + 15, primary)
        else:
            add(f'<rect x="32" y="{y + 12}" width="24" height="22" rx="{_R_BADGE}" fill="{primary}"/>')
            add(f'<text x="44" y="{y + 26.5}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="10" font-weight="700" fill="#FFFFFF" class="hc-num">0{i + 1}</text>')

        _emit_text_lines(add, 66, y + 26, t_lines, '13.5', _INK, '600', 18, esc)
        if stat:
            _emit_stat_pill(add, stat, 408, y + 10, tint, border, tcol, esc)
        _emit_text_lines(add, 66, y + 26 + max(1, len(t_lines)) * 18 + 2, b_lines, '12', _INK_2, None, 17, esc)
        add('</g>')
        y += h + 10

    return y + 6


def _render_states(add, fields, start_y, theme, icons, stats, gauges, esc=_XML_ESC):
    """Connected horizontal phase timeline + GPU-scaleable telemetry gauges + stage cards."""
    primary, secondary, tint, border, tcol = _THEME_PALETTE.get(theme, _THEME_PALETTE['bio'])
    y = start_y
    n = len(fields)

    # 1. 4-tone isometric telemetry console (dial gauge + stage LEDs + LCD)
    if n > 0:
        rig_svg, rig_h = iso_states_console(y, fields, gauges=gauges)
        add(rig_svg)
        y += rig_h + 12

    # 2. Telemetry gauge panel (GPU scaleX fill rects)
    if gauges:
        g_list = gauges[:3]
        gh = 28 + len(g_list) * 32 + 6
        add(f'<rect x="20" y="{y + 1.5}" width="400" height="{gh}" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.035"/>')
        add(f'<rect x="20" y="{y}" width="400" height="{gh}" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{_BORDER}" stroke-width="1"/>')
        add(f'<text x="36" y="{y + 18}" font-family="{_FONT_MONO}" font-size="8.8" font-weight="700" fill="{_INK_3}" letter-spacing="0.55">TELEMETRY</text>')

        gy = y + 32
        track_w = 368
        for g_idx, g in enumerate(g_list):
            if type(g) is dict:
                g_label = str(g.get('label', f'Metric {g_idx + 1}'))
                g_unit = str(g.get('unit', ''))
                g_vals = g.get('values') or ()
            elif g and type(g[0]) is tuple and len(g[0]) == 2:
                g_label = f'Metric {g_idx + 1}'
                g_unit = ''
                g_vals = ()
                for gk, gv in g:
                    if gk == 'label':
                        g_label = str(gv)
                    elif gk == 'unit':
                        g_unit = str(gv)
                    elif gk == 'values':
                        g_vals = gv or ()
            else:
                g_label, g_unit, g_vals = str(g[0]), str(g[1]), g[2]

            vals_str = ','.join(str(v) for v in g_vals)
            v0 = g_vals[0] if g_vals else 0
            try:
                ratio = max(0.02, min(1.0, float(v0) / 100.0))
            except (TypeError, ValueError):
                ratio = 0.5
            g_col = _GAUGE_COLORS[g_idx % len(_GAUGE_COLORS)]
            readout = f'{v0}{g_unit}'.translate(esc)

            add(f'<g data-role="gauge" data-gauge="{g_idx}" data-values="{vals_str.translate(esc)}" data-unit="{g_unit.translate(esc)}">')
            add(f'<text x="36" y="{gy}" font-size="11.5" font-weight="600" fill="{_INK}">{g_label.translate(esc)}</text>')
            add(f'<text x="404" y="{gy}" text-anchor="end" font-family="{_FONT_MONO}" font-size="11" font-weight="700" fill="{g_col}" class="hc-num hc-gauge-val">{readout}</text>')
            by = gy + 6
            add(f'<rect x="36" y="{by}" width="{track_w}" height="8" rx="2.5" fill="{_BG_SUBTLE}"/>')
            add(f'<rect x="36" y="{by}" width="{track_w}" height="8" rx="2.5" fill="{g_col}" '
                f'class="hc-gauge-fill" style="transform-box:fill-box;transform-origin:left center;transform:scaleX({ratio:.3f})"/>')
            add('</g>')
            gy += 32
        y += gh + 12

    # 3. Stage detail cards below
    for i, (title, body) in enumerate(fields):
        if 'sqrt(' in body:
            body = body.replace('sqrt(d_k)', '√dₖ')
        icon = icons[i] if icons and i < len(icons) else None
        stat = stats[i] if stats and i < len(stats) else ''
        t_lines = _wrap(title, 26 if stat else 38)
        b_lines = _wrap(body, 46)
        h = 15 + max(1, len(t_lines)) * 18 + 5 + len(b_lines) * 17 + 12

        add(f'<g class="hc-node" data-step="{i}" data-role="card">')
        add(f'<rect x="20" y="{y + 1.5}" width="400" height="{h}" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.04"/>')
        add(f'<rect x="20" y="{y}" width="400" height="{h}" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{_BORDER}" stroke-width="1"/>')
        add(f'<rect x="20" y="{y}" width="3.5" height="{h}" rx="1.75" fill="{primary}"/>')

        if icon and icon in _ICONS:
            add(f'<rect x="32" y="{y + 11}" width="24" height="24" rx="5" fill="{tint}" stroke="{border}" stroke-width="0.9"/>')
            _emit_icon(add, icon, 36, y + 15, primary)
        else:
            add(f'<rect x="32" y="{y + 12}" width="24" height="22" rx="{_R_BADGE}" fill="{primary}"/>')
            add(f'<text x="44" y="{y + 26.5}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="10" font-weight="700" fill="#FFFFFF" class="hc-num">0{i + 1}</text>')

        _emit_text_lines(add, 66, y + 26, t_lines, '13.5', _INK, '600', 18, esc)
        if stat:
            _emit_stat_pill(add, stat, 408, y + 10, tint, border, tcol, esc)
        _emit_text_lines(add, 66, y + 26 + max(1, len(t_lines)) * 18 + 2, b_lines, '12', _INK_2, None, 17, esc)
        add('</g>')
        y += h + 10

    return y + 6


def _render(kind, term, fields, meta=None):
    esc = _XML_ESC
    out = []
    add = out.append
    out.append('')  # slot 0: xml declaration, SVG opening and canvas

    theme = 'general'
    subtitle = ''
    icons = None
    stats = None
    modes = None
    gauges = None
    circuit_roles = None

    if meta is not None:
        if type(meta) is dict:
            theme = meta.get('theme') or 'general'
            subtitle = meta.get('subtitle') or ''
            icons = meta.get('icons')
            stats = meta.get('stats')
            modes = meta.get('modes')
            gauges = meta.get('gauges')
            circuit_roles = meta.get('circuit_roles')
        else:
            # Frozen tuple of (key, value) pairs
            for k, v in meta:
                if k == 'theme' and v:
                    theme = v
                elif k == 'subtitle' and v:
                    subtitle = v
                elif k == 'icons':
                    icons = v
                elif k == 'stats':
                    stats = v
                elif k == 'modes':
                    modes = v
                elif k == 'gauges':
                    gauges = v
                elif k == 'circuit_roles':
                    circuit_roles = v

    term_str = str(term) if term is not None else ''
    display_term = (term_str[0].upper() + term_str[1:]) if term_str else ''
    title_size = '15' if len(display_term) > 28 else '17' if len(display_term) > 20 else '18.5'
    if len(display_term) > 36:
        display_term = display_term[:35] + '…'

    badge = _KIND_BADGE.get(kind, _KIND_BADGE['FLOW'])
    b_fill, b_stroke, b_text, b_dot, b_label = badge
    pill_w = len(b_label) * 6.4 + 26
    pill_x = _W - _PAD - pill_w

    header_bottom = _HEADER_H + (16 if subtitle else 0)
    add(f'<g font-family="{_FONT_SANS}">')
    add(f'<text x="20" y="33" font-size="{title_size}" font-weight="700" fill="{_INK}" letter-spacing="-0.02em">{display_term.translate(esc)}</text>')
    if subtitle:
        sub_s = subtitle[:72] + ('…' if len(subtitle) > 72 else '')
        add(f'<text x="20" y="50" font-size="11.5" fill="{_INK_3}">{sub_s.translate(esc)}</text>')
    add(f'<rect x="{pill_x}" y="16" width="{pill_w}" height="22" rx="{_R_BADGE}" fill="{b_fill}" stroke="{b_stroke}" stroke-width="1"/>')
    add(f'<rect x="{pill_x + 8}" y="24.5" width="5" height="5" rx="1" fill="{b_dot}"/>')
    add(f'<text x="{pill_x + 18}" y="30.5" font-family="{_FONT_MONO}" font-size="8.8" font-weight="700" fill="{b_text}" letter-spacing="0.55">{b_label}</text>')
    add(f'<line x1="20" y1="{header_bottom - 2}" x2="420" y2="{header_bottom - 2}" stroke="{_BORDER}" stroke-width="1"/>')
    add(f'<line x1="20" y1="{header_bottom - 2}" x2="56" y2="{header_bottom - 2}" stroke="{b_dot}" stroke-width="2" stroke-linecap="square"/>')

    start_y = header_bottom + 14
    reversible = False

    if kind == 'COMPARE':
        height = _render_compare(add, fields, start_y, icons, stats, esc)
    elif kind == 'BRANCH':
        height = _render_branch(add, fields, start_y, icons, stats, esc)
    elif kind == 'CYCLE':
        if modes and len(modes) >= 2:
            reversible = True
        height = _render_cycle(add, fields, start_y, term_str, theme, icons, stats, modes, esc)
    elif kind == 'PARTS':
        height = _render_parts(add, fields, start_y, icons, stats, esc)
    elif kind in ('MECHANISM', 'WAVE', 'CIRCUIT', 'STACK'):
        height = _render_mechanism(add, fields, start_y, theme, icons, stats, esc,
                                   rig_kind=kind, circuit_roles=circuit_roles)
    elif kind == 'STATES':
        height = _render_states(add, fields, start_y, theme, icons, stats, gauges, esc)
    else:
        height = _render_flow(add, fields, start_y, icons, stats, esc)

    add('</g></svg>')

    esc_term = term_str.translate(esc)
    desc_text = '. '.join(f'{name}: {body}' for name, body in fields).translate(esc)
    rev_attr = ' data-reversible="true"' if reversible else ''
    theme_esc = str(theme).translate(esc)
    kind_esc = str(kind).translate(esc)

    out[0] = (
        f"<?xml version='1.0' encoding='utf-8'?>\n"
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{_W}" height="{height}" '
        f'viewBox="0 0 {_W} {height}" role="img" aria-labelledby="title desc" '
        f'data-kind="{kind_esc}" data-theme="{theme_esc}"{rev_attr}>'
        f'<title id="title">{esc_term}</title>'
        f'<desc id="desc">{desc_text}</desc>'
        f'<rect width="{_W}" height="{height}" rx="{_R_CANVAS}" fill="{_BG_CANVAS}"/>'
        f'<rect x="0.5" y="0.5" width="{_W - 1}" height="{height - 1}" rx="{_R_CANVAS - 0.5}" fill="none" stroke="{_BORDER}"/>'
        f'<path d="M8,14V8H14 M{_W - 14},8H{_W - 8}V14 M8,{height - 14}V{height - 8}H14 M{_W - 14},{height - 8}H{_W - 8}V{height - 14}" '
        f'fill="none" stroke="{_BORDER_STRONG}" stroke-width="1" stroke-linecap="square"/>'
    )
    return ''.join(out).encode('utf-8')


def _freeze(obj):
    """Recursively normalize dicts/lists into hashable tuples for lru_cache."""
    t = type(obj)
    if t is dict:
        return tuple((k, _freeze(v)) for k, v in sorted(obj.items()))
    if t is list or t is tuple:
        return tuple(_freeze(x) for x in obj)
    return obj


def _unpack_dict_fields(fields, meta):
    """Support rich dict items {label, body, icon, stat} seamlessly."""
    pairs = []
    icons = []
    stats = []
    has_icon = False
    has_stat = False
    for item in fields:
        lbl = item.get('label', '')
        bdy = item.get('body', '')
        pairs.append((lbl, bdy))
        ic = item.get('icon', '')
        st = item.get('stat', '')
        icons.append(ic)
        stats.append(st)
        if ic:
            has_icon = True
        if st:
            has_stat = True
    merged = dict(meta) if meta else {}
    if has_icon and 'icons' not in merged:
        merged['icons'] = tuple(icons)
    if has_stat and 'stats' not in merged:
        merged['stats'] = tuple(stats)
    return tuple(pairs), merged


@lru_cache(maxsize=512)
def _render_cached(kind, term, fields, frozen_meta):
    return _render(kind, term, fields, frozen_meta)


def svg_for_uncached(kind, term, fields, meta=None):
    """Render SVG bytes without caching."""
    if fields and type(fields[0]) is dict:
        fields, meta = _unpack_dict_fields(fields, meta)
    return _render(kind, term, fields, meta)


def svg_with_label_prefix(svg, prefix):
    return svg.replace('aria-labelledby="title desc"', f'aria-labelledby="{prefix}-title {prefix}-desc"', 1).replace(
        '<title id="title">', f'<title id="{prefix}-title">', 1
    ).replace('<desc id="desc">', f'<desc id="{prefix}-desc">', 1)


def svg_for(kind, term, fields, meta=None):
    """Render SVG bytes with LRU caching on hashable tuple-normalized inputs."""
    if meta is None:
        if type(fields) is tuple and (not fields or type(fields[0]) is tuple):
            return _render_cached(kind, term, fields, None)
        if fields and type(fields[0]) is dict:
            norm_f, norm_m = _unpack_dict_fields(fields, None)
            return _render_cached(kind, term, norm_f, _freeze(norm_m) if norm_m else None)
        return _render_cached(kind, term, tuple(map(tuple, fields)), None)
    if fields and type(fields[0]) is dict:
        norm_f, norm_m = _unpack_dict_fields(fields, meta)
        return _render_cached(kind, term, norm_f, _freeze(norm_m))
    norm_f = (
        fields
        if (type(fields) is tuple and (not fields or type(fields[0]) is tuple))
        else tuple(map(tuple, fields))
    )
    return _render_cached(kind, term, norm_f, _freeze(meta))
