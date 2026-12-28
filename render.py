"""High-speed pure-Python stdlib SVG renderer v3 with Emil Design-Eng polish & interactive hooks."""
from functools import lru_cache
import math
from math import isfinite, isfinite as _isfinite
import re
import table_chart
from iso_bench import _XML_ESC, iso_mechanism_rig, iso_states_console, iso_thermal_rig, thermal_pin_order
from iso_bench import _fmt as _iso_fmt, _iso_box, _iso_shadow, _rig_defs, iso as _iso
from iso_rigs_extra import iso_circuit_rig, iso_stack_rig, iso_wave_rig
from tokens import (
    BG_CARD as _BG_CARD,
    BG_SUBTLE as _BG_SUBTLE,
    BORDER as _BORDER,
    BORDER_STRONG as _BORDER_STRONG,
    GAUGE_COLORS as _GAUGE_COLORS,
    INK as _INK,
    INK_2 as _INK_2,
    INK_3 as _INK_3,
    INK_ON_DARK as _INK_ON_DARK,
    KIND_BADGE as _KIND_BADGE,
    PAPER_CANVAS as _BG_CANVAS,
    PART_COLORS as _PART_COLORS,
    PILL_DARK as _PILL_DARK,
    PILL_DARK_TXT as _PILL_DARK_TXT,
    R_BADGE as _R_BADGE,
    R_CANVAS as _R_CANVAS,
    R_CARD as _R_CARD,
    SHADOW_INK as _SHADOW_INK,
    SHADOW_WARM as _SHADOW_WARM,
    STROKE as _STROKE,
    THEME_PALETTE as _THEME_PALETTE,
)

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
# All palette constants now live in tokens.py (single source shared with the iso rigs).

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
    'scale':    '<path d="M8 2.2v11.6M3.4 5h9.2M3.4 5L1.6 9.2h3.6L3.4 5Zm9.2 0-1.8 4.2h3.6L12.6 5ZM5.4 13.8h5.2"/>',
    'curve':    '<path d="M2.2 12.6C5 12.6 5.4 4.4 9 4.4s3.6 5.4 4.8 8.2"/><path d="M2 14.2h12"/>',
    'sigma':    '<path d="M12.2 3.2H4.2l4.6 4.8-4.6 4.8h8"/>',
    'arrow':    '<path d="M2.6 8h10.4M9.4 4.6L12.8 8l-3.4 3.4"/>',
    'stack':    '<path d="M8 2.4l5.4 2.9L8 8.2 2.6 5.3 8 2.4ZM2.6 8.1L8 11l5.4-2.9M2.6 10.8L8 13.7l5.4-2.9"/>',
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
                if den > 0 and num >= 0 and _isfinite(num) and _isfinite(den) and _isfinite(num / den):
                    return (num / den, tok.strip('.,;:()[]{}!?"\''))
            except (ValueError, OverflowError):
                return None
        return None
    try:
        val = float(t)
        if val >= 0 and _isfinite(val):
            raw = tok.strip('.,;:()[]{}!?"\'')
            val = val / 100.0 if is_pct else val
            if not _isfinite(val):
                return None
            return (val, raw)
    except (ValueError, OverflowError):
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
                # 12-char labels keep the two mono legend rows from colliding
                # even with long raw numbers (left x=48, right end x=404).
                l0 = t0[:12] + ('…' if len(t0) > 12 else '')
                l1 = t1[:12] + ('…' if len(t1) > 12 else '')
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


def thermal_cycle_order(kind, term, fields, theme, modes=None):
    """Slot order svg_for applies to a CYCLE thermal rig: order[slot] = step index.

    Payload builders that mirror step indices outside the SVG (item lists shown
    in detail panels, step controls) must permute their structures with this
    same order so a hotspot pin (data-step = slot) always opens its own
    component. Returns None when no 4-slot thermal rig is rendered.
    """
    if str(kind or '').strip().upper() != 'CYCLE':
        return None
    if not (theme == 'thermal' or modes):
        return None
    if not _is_thermal_cycle(term, fields, theme):
        return None
    return thermal_pin_order(fields)


def _emit_text_lines(add, x, y, lines, size, fill, weight=None, lh=17, esc=_XML_ESC, cls=None):
    w_attr = f' font-weight="{weight}"' if weight else ''
    c_attr = f' class="{cls}"' if cls else ''
    for j, line in enumerate(lines):
        add(f'<text x="{x}" y="{y + j * lh}" font-size="{size}" fill="{fill}"{w_attr}{c_attr}>'
            f'{line.translate(esc)}</text>')


def _node_open(i, hero_step, role='card'):
    """Open a data-step node group, flagging the focal hero step when set."""
    if hero_step == i:
        return f'<g class="hc-node hc-hero" data-step="{i}" data-role="{role}" data-hero="1" data-order="{i}">'
    return f'<g class="hc-node" data-step="{i}" data-role="{role}" data-order="{i}">'


def _is_icon(name):
    return isinstance(name, str) and name in _ICONS


def _emit_icon(add, name, x, y, color):
    if not isinstance(name, str):
        return
    frag = _ICONS.get(name)
    if frag:
        add(f'<g transform="translate({x},{y})" fill="none" stroke="{color}" '
            f'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" color="{color}">'
            f'{frag}</g>')


def _stat_pill_width(text):
    s = str(text)[:24] + ('…' if len(str(text)) > 24 else '')
    return max(44, len(s) * 6 + 16)


def _title_limit(stat, base=38):
    """Title wrap budget that leaves room for a stat pill in the same row."""
    if not stat:
        return base
    pw = _stat_pill_width(stat)
    # Title starts at x=64; pill starts at 408 - pw; keep ~8px gap at 7.4px/char.
    return max(12, min(base, int((408 - pw - 72) / 7.4)))


def _emit_stat_pill(add, text, right_x, y, fill, stroke, color, esc=_XML_ESC):
    if text is None or text == '':
        return
    text = text if isinstance(text, str) else str(text)
    s = text[:24] + ('…' if len(text) > 24 else '')
    pw = max(44, len(s) * 6 + 16)
    px = right_x - pw
    add(f'<rect x="{px}" y="{y}" width="{pw}" height="18" rx="{_R_BADGE}" fill="{fill}" stroke="{stroke}" stroke-width="0.9"/>')
    add(f'<text x="{px + pw // 2}" y="{y + 12.2}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9" '
        f'font-weight="600" fill="{color}" class="hc-num">{s.translate(esc)}</text>')


def _render_flow(add, fields, start_y, icons, stats, esc=_XML_ESC, hero_step=None):
    y = start_y
    n = len(fields)
    for i, (title, body) in enumerate(fields):
        if 'sqrt(' in body:
            body = body.replace('sqrt(d_k)', '√dₖ')
        is_res = (i == n - 1 and n > 1 and _is_result_step(title, body))
        mat = _extract_matrix(body) if '[[' in body else None
        icon = icons[i] if icons and i < len(icons) else None
        stat = stats[i] if stats and i < len(stats) else ''

        title_lim = _title_limit(stat, 26 if is_res else 38)
        t_lines = _wrap(title, title_lim)
        b_lines = _wrap(body, 46)
        h = 16 + max(1, len(t_lines)) * 18 + 5 + len(b_lines) * 17 + (28 if mat else 0) + 12

        add(_node_open(i, hero_step, 'card'))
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
        if _is_icon(icon):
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


def _render_compare(add, fields, start_y, icons, stats, esc=_XML_ESC, hero_step=None):
    if len(fields) != 2:
        return _render_flow(add, fields, start_y, icons, stats, esc, hero_step)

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
        add(_node_open(idx, hero_step, 'card'))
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


def _render_branch(add, fields, start_y, icons, stats, esc=_XML_ESC, hero_step=None):
    if len(fields) != 3:
        return _render_flow(add, fields, start_y, icons, stats, esc, hero_step)

    top = start_y
    t0, b0 = fields[0]
    if 'sqrt(' in b0:
        b0 = b0.replace('sqrt(d_k)', '√dₖ')
    t0_lines = _wrap(t0, 38)
    b0_lines = _wrap(b0, 44)
    h0 = 16 + max(1, len(t0_lines)) * 18 + 5 + len(b0_lines) * 17 + 12 + (22 if stats and stats[0] else 0)

    add(_node_open(0, hero_step, 'card'))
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
    pw_yes = max(48, len(lbl_yes) * 6.2 + 12)
    pw_no = max(48, len(lbl_no) * 6.2 + 12)

    add(f'<rect x="{116 - pw_yes / 2:g}" y="{fmid - 9}" width="{pw_yes:g}" height="18" rx="{_R_BADGE}" fill="#EDF7F2" stroke="#1C7C54" stroke-width="1"/>')
    add(f'<text x="116" y="{fmid + 3}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9" font-weight="700" fill="#104E34">{lbl_yes.translate(esc)}</text>')

    add(f'<rect x="{324 - pw_no / 2:g}" y="{fmid - 9}" width="{pw_no:g}" height="18" rx="{_R_BADGE}" fill="#FDF1EE" stroke="#D94F34" stroke-width="1"/>')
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
        add(_node_open(step_idx, hero_step, 'card'))
        add(f'<rect x="{x}" y="{oy + 1.5}" width="192" height="{max_oh}" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.04"/>')
        add(f'<rect x="{x}" y="{oy}" width="192" height="{max_oh}" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{border}" stroke-width="1"/>')
        add(f'<rect x="{x + 1}" y="{oy + 1}" width="190" height="3.5" rx="1.5" fill="{accent}"/>')
        _emit_text_lines(add, x + 13, oy + 27, tl, '13.5', tcol, '600', 18, esc)
        _emit_text_lines(add, x + 13, oy + 27 + max(1, len(tl)) * 18 + 3, bl, '12', _INK_2, None, 17, esc)
        _emit_stat_pill(add, stats[step_idx] if step_idx < len(stats or ()) else '',
                       x + 180, oy + max_oh - 25, _BG_CANVAS, border, tcol, esc)
        add('</g>')

    return oy + max_oh + 18


def _render_cycle(add, fields, start_y, term, theme, icons, stats, modes, esc=_XML_ESC, hero_step=None):
    n = len(fields)
    thermal = _is_thermal_cycle(term, fields, theme)
    pal = _THEME_PALETTE.get(theme, _THEME_PALETTE['general'])
    if thermal and (theme == 'thermal' or modes):
        # The thermal rig pins components to physical slots (its hotspot
        # data-step is the slot index), so every step-indexed structure drawn
        # beside it — detail cards, icons, stats, hero highlight — must follow
        # the same permutation, or a hotspot opens a different component's card.
        order = thermal_pin_order(fields)
        if order is not None:
            fields = [fields[j] for j in order] + list(fields[4:])
            if icons and len(icons) >= 4:
                icons = [icons[j] for j in order] + list(icons[4:])
            if stats and len(stats) >= 4:
                stats = [stats[j] for j in order] + list(stats[4:])
            if isinstance(hero_step, int) and hero_step in order:
                hero_step = order.index(hero_step)
        rig_svg, rig_h = iso_thermal_rig(start_y, fields, theme='thermal', modes=modes,
                                         hero_step=hero_step, term=term)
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
                c_accent = pal[0]
                c_border = pal[3]
                c_tint = pal[2]
                c_tcol = pal[4]
                coil_role = None

            add(_node_open(idx, hero_step, 'card'))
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

            if _is_icon(icon):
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
        arr_top = '#D94F34' if thermal else pal[0]
        arr_right = '#D94F34' if thermal else pal[0]
        arr_bot = '#2B5C8F' if thermal else pal[0]
        arr_left = '#2B5C8F' if thermal else pal[0]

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
        hub_stroke = _BORDER_STRONG if thermal else pal[3]
        hub_fill = _BG_CARD if thermal else pal[2]
        add(f'<g data-role="rotor" style="transform-box:fill-box;transform-origin:center">')
        add(f'<circle cx="220" cy="{cy_mid}" r="11" fill="{hub_fill}" stroke="{hub_stroke}" stroke-width="1"/>')
        if thermal:
            add(f'<path d="M216 {cy_mid - 3.5}a4.8 4.8 0 0 1 8 0" fill="none" stroke="#D94F34" stroke-width="1.5" stroke-linecap="round"/>')
            add(f'<path d="M224 {cy_mid + 3.5}a4.8 4.8 0 0 1-8 0" fill="none" stroke="#2B5C8F" stroke-width="1.5" stroke-linecap="round"/>')
            add(f'<polygon points="223,{cy_mid - 5.5} 225.5,{cy_mid - 2.5} 221.5,{cy_mid - 2.5}" fill="#D94F34"/>')
            add(f'<polygon points="217,{cy_mid + 5.5} 214.5,{cy_mid + 2.5} 218.5,{cy_mid + 2.5}" fill="#2B5C8F"/>')
        else:
            add(f'<path d="M217 {cy_mid - 3}a4 4 0 1 1 -1 4" fill="none" stroke="{pal[0]}" stroke-width="1.4" stroke-linecap="round"/>')
            add(f'<polygon points="214,{cy_mid - 1} 218,{cy_mid - 4} 218,{cy_mid + 1}" fill="{pal[0]}"/>')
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
        c_accent = '#D94F34' if thermal else pal[0]
        c_border = '#F3C4B9' if thermal else pal[3]
        c_tcol = '#9A2D18' if thermal else pal[4]
        for idx, x, y, h, w in coords:
            tl, bl, _, stat = cards[idx]
            add(_node_open(idx, hero_step, 'card'))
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

    return _render_flow(add, fields, start_y, icons, stats, esc, hero_step)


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


def _render_parts(add, fields, start_y, icons, stats, esc=_XML_ESC, hero_step=None):
    y = start_y - 2
    n = len(fields)
    if n == 0:
        return y + 10

    tokens = _extract_part_tokens(fields)
    if tokens:
        is_url = (
            len(tokens) >= 2
            and tokens[0].lower() in ('http', 'https')
            and '.' in tokens[1]
        )
        add(f'<rect x="20" y="{y + 1.5}" width="400" height="44" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.035"/>')
        add(f'<rect x="20" y="{y}" width="400" height="44" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{_BORDER}" stroke-width="1"/>')
        cx = 32
        cy = y + 11
        for i, tok in enumerate(tokens):
            accent, tint, tcol = _PART_COLORS[i % len(_PART_COLORS)]
            tw = max(36, len(tok) * 7 + 16)
            if cx + tw > 408:
                break
            add(_node_open(i, hero_step, 'hotspot'))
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
            add(_node_open(i, hero_step, 'hotspot'))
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
        t_lines = _wrap(title, _title_limit(stat, 40))
        b_lines = _wrap(body, 48)
        h = 15 + max(1, len(t_lines)) * 18 + 5 + len(b_lines) * 17 + 12

        add(_node_open(i, hero_step, 'card'))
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
                      rig_kind='MECHANISM', circuit_roles=None, hero_step=None, term=''):
    """4-tone isometric benchtop rig (cutaway / wave / circuit / stack) + clickable hotspots + callouts."""
    primary, secondary, tint, border, tcol = _THEME_PALETTE.get(theme, _THEME_PALETTE['mechanical'])
    # Route strictly by kind (never by theme) so card and pure object show the same rig.
    if rig_kind == 'WAVE':
        rig_svg, rig_h = iso_wave_rig(start_y, fields, theme=theme, hero_step=hero_step, term=term)
    elif rig_kind == 'CIRCUIT':
        rig_svg, rig_h = iso_circuit_rig(start_y, fields, theme=theme, hero_step=hero_step,
                                         term=term, roles=circuit_roles)
    elif rig_kind == 'STACK':
        rig_svg, rig_h = iso_stack_rig(start_y, fields, theme=theme, hero_step=hero_step, term=term)
    else:
        rig_svg, rig_h = iso_mechanism_rig(start_y, fields, theme=theme, hero_step=hero_step, term=term)
    add(rig_svg)

    # Numbered callout cards below
    y = start_y + rig_h + 14
    for i, (title, body) in enumerate(fields):
        if 'sqrt(' in body:
            body = body.replace('sqrt(d_k)', '√dₖ')
        icon = icons[i] if icons and i < len(icons) else None
        stat = stats[i] if stats and i < len(stats) else ''
        t_lines = _wrap(title, _title_limit(stat, 38))
        b_lines = _wrap(body, 46)
        h = 15 + max(1, len(t_lines)) * 18 + 5 + len(b_lines) * 17 + 12

        add(_node_open(i, hero_step, 'card'))
        add(f'<rect x="20" y="{y + 1.5}" width="400" height="{h}" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.04"/>')
        add(f'<rect x="20" y="{y}" width="400" height="{h}" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{_BORDER}" stroke-width="1"/>')
        add(f'<rect x="20" y="{y}" width="3.5" height="{h}" rx="1.75" fill="{primary}"/>')

        if _is_icon(icon):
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


def _render_states(add, fields, start_y, theme, icons, stats, gauges, esc=_XML_ESC, hero_step=None, term=''):
    """Connected horizontal phase timeline + GPU-scaleable telemetry gauges + stage cards."""
    primary, secondary, tint, border, tcol = _THEME_PALETTE.get(theme, _THEME_PALETTE['bio'])
    y = start_y
    n = len(fields)

    # 1. 4-tone isometric telemetry console (dial gauge + stage LEDs + LCD)
    if n > 0:
        rig_svg, rig_h = iso_states_console(y, fields, gauges=gauges, theme=theme, term=term, hero_step=hero_step)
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
            g_label = f'Metric {g_idx + 1}'
            g_unit = ''
            g_vals = ()
            if isinstance(g, dict) or (isinstance(g, tuple) and g and isinstance(g[0], tuple) and len(g[0]) == 2):
                try:
                    gd = dict(g)
                except (TypeError, ValueError):
                    gd = {}
                g_label = str(gd.get('label') or f'Metric {g_idx + 1}')
                g_unit = str(gd.get('unit') or '')
                raw_vals = gd.get('values')
                g_vals = raw_vals if isinstance(raw_vals, (list, tuple)) else ()
            elif isinstance(g, (list, tuple)) and len(g) >= 3:
                g_label = str(g[0])
                g_unit = str(g[1])
                g_vals = g[2] if isinstance(g[2], (list, tuple)) else ()

            vals_str = ','.join(str(v) for v in g_vals)
            v0 = g_vals[0] if g_vals else 0
            try:
                fv0 = float(v0)
                if not _isfinite(fv0):
                    raise ValueError
                ratio = max(0.02, min(1.0, fv0 / 100.0))
            except (TypeError, ValueError, OverflowError):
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
        t_lines = _wrap(title, _title_limit(stat, 38))
        b_lines = _wrap(body, 46)
        h = 15 + max(1, len(t_lines)) * 18 + 5 + len(b_lines) * 17 + 12

        add(_node_open(i, hero_step, 'card'))
        add(f'<rect x="20" y="{y + 1.5}" width="400" height="{h}" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.04"/>')
        add(f'<rect x="20" y="{y}" width="400" height="{h}" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{_BORDER}" stroke-width="1"/>')
        add(f'<rect x="20" y="{y}" width="3.5" height="{h}" rx="1.75" fill="{primary}"/>')

        if _is_icon(icon):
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


def _curve_shape(term, fields):
    """Pick the plot metaphor: crossing supply/demand curves vs area under a curve."""
    text = (str(term or '') + ' ' + ' '.join(f'{a} {b}' for a, b in fields)).lower()
    if any(k in text for k in ('deadweight', 'supply', 'demand', 'surplus', 'price ceiling', 'ceiling', 'tariff', 'tax', 'equilibrium', 'monopol', 'elasticity', 'externality')):
        return 'crossing'
    return 'area'


def _curve_readout(fields, stats, shape):
    """Short readout pill text for the plot panel."""
    if shape == 'crossing':
        return 'DWL = ½ · ΔP · ΔQ'
    def _result(txt):
        txt = str(txt or '')
        best = None
        start = 0
        while True:
            i = txt.find('= ', start)
            if i < 0:
                break
            tok = txt[i + 2:].strip().split(' ')[0].strip('.,;')
            if tok and len(tok) <= 10 and any(ch.isdigit() for ch in tok) and not any(ch in tok for ch in 'xyzXYZ()'):
                if tok not in ('0', '0.0'):
                    best = tok
            start = i + 2
        return best

    for item in list(stats or []) + [b for _, b in fields]:
        tok = _result(item)
        if tok:
            return f'∫ f(x) dx = {tok}'
    return '∫ f(x) dx = F(b) − F(a)'


def _short_label(text, limit=14):
    text = ' '.join(str(text or '').split())
    return text if len(text) <= limit else text[:max(1, limit - 1)].rstrip() + '…'


def _format_axis_number(value):
    if abs(value) >= 1000:
        return f'{value:,.0f}'
    if abs(value) >= 100:
        return f'{value:.0f}'
    if abs(value) >= 10:
        return f'{value:.1f}'.rstrip('0').rstrip('.')
    if abs(value) < 1:
        return f'{value:.6g}'
    return f'{value:.2f}'.rstrip('0').rstrip('.')


def _emit_table_chart(add, data, px0, px1, py0, py1, esc=_XML_ESC, label_fill=None):
    """Draw every numeric series in a structured table using its actual values."""
    series = list(data.get('series') or [])
    values = [value for item in series for value in (item.get('values') or [])]
    if not series or not values:
        return False
    count = max(len(item.get('values') or []) for item in series)
    if count < 2:
        return False

    y_min = min(values)
    y_max = max(values)
    if y_min == y_max:
        pad = max(1.0, abs(y_max) * 0.1)
        y_min -= pad
        y_max += pad
    elif y_min > 0 and y_min <= y_max * 0.5:
        y_min = 0.0
    elif y_min <= 0.0:
        pad = (y_max - y_min) * 0.08
        y_min -= pad
        y_max += pad
    if y_min > 0 and y_max > 0:
        raw_span = max(1e-9, y_max - y_min)
        step = 10.0 ** math.floor(math.log10(raw_span))
        y_min = math.floor(y_min / step) * step
        y_max = math.ceil(y_max / step) * step
    elif y_min == 0.0 and y_max > 0:
        step = 10.0 ** math.floor(math.log10(max(1e-9, y_max / 2.0)))
        y_max = math.ceil(y_max / step) * step
    y_span = y_max - y_min

    x_raw = list(data.get('x_raw') or [])
    x_numeric = data.get('x_values')
    use_numeric_x = (
        isinstance(x_numeric, list)
        and len(x_numeric) == count
        and len(set(float(x) for x in x_numeric)) > 1
    )
    if use_numeric_x:
        x_min = min(float(x) for x in x_numeric)
        x_max = max(float(x) for x in x_numeric)
        x_span = x_max - x_min

        def x_pos(index):
            return px0 + 14.0 + ((float(x_numeric[index]) - x_min) / x_span) * (px1 - px0 - 42.0)
    else:
        def x_pos(index):
            return px0 + 14.0 + (index / max(1, count - 1)) * (px1 - px0 - 42.0)

    def y_pos(value):
        inner_top = py0 + 16.0
        inner_bottom = py1 - 4.0
        return inner_bottom - ((value - y_min) / y_span) * (inner_bottom - inner_top)

    label_fill = label_fill or _INK_2
    add(f'<text x="{px0 - 7:.1f}" y="{py0 + 4:.1f}" text-anchor="end" font-family="{_FONT_MONO}" font-size="8.5" fill="{_INK_3}" class="hc-num">{_format_axis_number(y_max).translate(esc)}</text>')
    add(f'<text x="{px0 - 7:.1f}" y="{py1:.1f}" text-anchor="end" font-family="{_FONT_MONO}" font-size="8.5" fill="{_INK_3}" class="hc-num">{_format_axis_number(y_min).translate(esc)}</text>')

    legend_y = py0 + 4.0
    for si, item in enumerate(series):
        color = _PART_COLORS[si % len(_PART_COLORS)][0]
        points = []
        for index, value in enumerate(item.get('values') or []):
            points.append((x_pos(index), y_pos(value)))
        if len(points) < 2:
            continue
        d = ' '.join(('M' if index == 0 else 'L') + f'{x:.1f},{y:.1f}' for index, (x, y) in enumerate(points))
        add(f'<path class="hc-curve-line" pathLength="1" d="{d}" fill="none" stroke="{color}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>')
        for x, y in points:
            add(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.2" fill="#FFFFFF" stroke="{color}" stroke-width="1.3"/>')
        raw = item.get('raw') or []
        if raw:
            lx, ly = points[-1]
            end_label = str(raw[-1])
            add(f'<text x="{min(px1 - 2.0, lx + 5.0):.1f}" y="{ly - 5.0 - si * 2.0:.1f}" font-family="{_FONT_MONO}" font-size="8.8" font-weight="700" fill="{color}" class="hc-num">{end_label.translate(esc)}</text>')
        name = _short_label(item.get('name'), 15)
        ly = legend_y + si * 11.0
        add(f'<line x1="{px0 + 8:.1f}" y1="{ly - 3:.1f}" x2="{px0 + 22:.1f}" y2="{ly - 3:.1f}" stroke="{color}" stroke-width="2.4" stroke-linecap="round"/>')
        add(f'<text x="{px0 + 26:.1f}" y="{ly:.1f}" font-family="{_FONT_MONO}" font-size="8.8" font-weight="700" fill="{label_fill}">{name.translate(esc)}</text>')

    if x_raw:
        first = _short_label(x_raw[0], 10)
        last = _short_label(x_raw[-1], 10)
        add(f'<text x="{x_pos(0):.1f}" y="{py1 + 15:.1f}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="8.5" fill="{_INK_3}">{first.translate(esc)}</text>')
        if len(x_raw) > 1:
            add(f'<text x="{x_pos(len(x_raw) - 1):.1f}" y="{py1 + 15:.1f}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="8.5" fill="{_INK_3}">{last.translate(esc)}</text>')
    return True


def _render_curve(add, fields, start_y, term, theme, icons, stats, esc=_XML_ESC, hero_step=None, table=None):
    """CURVE layout: lit plot panel (axes + grid + curve + shaded area) then numbered step rows."""
    accent, accent_lt, tint, border, tcol = _THEME_PALETTE.get(theme, _THEME_PALETTE['general'])
    shape = _curve_shape(term, fields)
    chart = table_chart.chart_data(table) if table is not None else None
    top = start_y
    panel_h = 192.0
    add(f'<rect x="20" y="{top + 1.5:.1f}" width="400" height="{panel_h:.0f}" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.04"/>')
    add(f'<rect x="20" y="{top:.1f}" width="400" height="{panel_h:.0f}" rx="{_R_CARD}" fill="#FFFFFF" stroke="{_BORDER}" stroke-width="1"/>')
    px0, px1 = 68.0, 388.0
    py0, py1 = top + 32.0, top + 164.0
    add('<g class="hc-plot" data-part-step="0">')
    for gx in range(1, 6):
        gxx = px0 + (px1 - px0) * gx / 6.0
        add(f'<line x1="{gxx:.1f}" y1="{py0:.1f}" x2="{gxx:.1f}" y2="{py1:.1f}" stroke="#ECE8DF" stroke-width="0.9"/>')
    for gy in range(1, 4):
        gyy = py0 + (py1 - py0) * gy / 4.0
        add(f'<line x1="{px0:.1f}" y1="{gyy:.1f}" x2="{px1:.1f}" y2="{gyy:.1f}" stroke="#ECE8DF" stroke-width="0.9"/>')
    add(f'<line x1="{px0:.1f}" y1="{py0 - 5:.1f}" x2="{px0:.1f}" y2="{py1 + 2:.1f}" stroke="{_INK_2}" stroke-width="1.3"/>')
    add(f'<line x1="{px0 - 2:.1f}" y1="{py1:.1f}" x2="{px1 + 4:.1f}" y2="{py1:.1f}" stroke="{_INK_2}" stroke-width="1.3"/>')
    add(f'<polygon points="{px0 - 4:.1f},{py0 + 3:.1f} {px0 + 4:.1f},{py0 + 3:.1f} {px0:.1f},{py0 - 6:.1f}" fill="{_INK_2}"/>')
    add(f'<polygon points="{px1 - 2:.1f},{py1 - 4:.1f} {px1 - 2:.1f},{py1 + 4:.1f} {px1 + 5:.1f},{py1:.1f}" fill="{_INK_2}"/>')

    if chart is not None:
        _emit_table_chart(add, chart, px0, px1, py0, py1, esc)
    elif shape == 'crossing':
        x0, x1 = px0 + 16.0, px1 - 18.0
        yt, yb = py0 + 12.0, py1 - 10.0
        xeq = (x0 + x1) / 2.0
        yeq = (yt + yb) / 2.0
        qc = xeq - 74.0
        t = (qc - x0) / (x1 - x0)
        yd = yt + (yb - yt) * t
        ys = yb + (yt - yb) * t
        add(f'<polygon class="hc-area-fill" points="{qc:.1f},{yd:.1f} {qc:.1f},{ys:.1f} {xeq:.1f},{yeq:.1f}" fill="{accent}" fill-opacity="0.20" stroke="{accent}" stroke-width="1.2" stroke-linejoin="round"/>')
        add(f'<path class="hc-curve-line" pathLength="1" d="M{x0:.1f},{yt:.1f} L{x1:.1f},{yb:.1f}" fill="none" stroke="{accent}" stroke-width="2.4" stroke-linecap="round"/>')
        add(f'<path class="hc-curve-line" pathLength="1" d="M{x0:.1f},{yb:.1f} L{x1:.1f},{yt:.1f}" fill="none" stroke="{accent_lt}" stroke-width="2.4" stroke-linecap="round"/>')
        add(f'<line x1="{qc:.1f}" y1="{yb + 6:.1f}" x2="{qc:.1f}" y2="{yd:.1f}" stroke="{_INK_3}" stroke-width="1" stroke-dasharray="3 2.5"/>')
        add(f'<circle cx="{xeq:.1f}" cy="{yeq:.1f}" r="3.2" fill="#FFFFFF" stroke="{accent}" stroke-width="1.6"/>')
        add(f'<text x="{x1 + 4:.1f}" y="{yb + 3:.1f}" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" fill="{_INK_2}">D</text>')
        add(f'<text x="{x1 + 4:.1f}" y="{yt + 3:.1f}" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" fill="{_INK_2}">S</text>')
        add(f'<text x="{qc:.1f}" y="{py1 + 15:.1f}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9" fill="{_INK_3}">Q_c</text>')
        add(f'<text x="{xeq:.1f}" y="{py1 + 15:.1f}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9" fill="{_INK_3}">Q*</text>')
        add(f'<text x="{(qc + xeq) / 2 + 2:.1f}" y="{(yd + ys) / 2 + 9:.1f}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" fill="{tcol}">DWL</text>')
    else:
        x0, x1 = px0 + 14.0, px1 - 28.0
        ybase = py1
        ytop = py0 + 10.0

        def fx(t):
            return x0 + t * (x1 - x0)

        def fy(t):
            return ybase - 8.0 - (t * t) * (ybase - ytop - 14.0)

        t0, t1 = 0.16, 0.94
        n = 20
        pts = []
        for k in range(n + 1):
            tt = t0 + (t1 - t0) * k / n
            pts.append(f'{fx(tt):.1f},{fy(tt):.1f}')
        area_pts = ' '.join(pts) + f' {fx(t1):.1f},{ybase:.1f} {fx(t0):.1f},{ybase:.1f}'
        add(f'<polygon class="hc-area-fill" points="{area_pts}" fill="{accent}" fill-opacity="0.20" stroke="{accent}" stroke-width="1" stroke-opacity="0.5" stroke-linejoin="round"/>')
        d = ' '.join(('M' if k == 0 else 'L') + f'{fx(t0 + (t1 - t0) * k / n):.1f},{fy(t0 + (t1 - t0) * k / n):.1f}' for k in range(n + 1))
        add(f'<path class="hc-curve-line" pathLength="1" d="{d}" fill="none" stroke="{accent}" stroke-width="2.4" stroke-linecap="round"/>')
        add(f'<circle cx="{fx(t0):.1f}" cy="{fy(t0):.1f}" r="2.8" fill="#FFFFFF" stroke="{accent}" stroke-width="1.5"/>')
        add(f'<circle cx="{fx(t1):.1f}" cy="{fy(t1):.1f}" r="2.8" fill="#FFFFFF" stroke="{accent}" stroke-width="1.5"/>')
        add(f'<line x1="{fx(t0):.1f}" y1="{fy(t0):.1f}" x2="{fx(t0):.1f}" y2="{ybase:.1f}" stroke="{_INK_3}" stroke-width="0.9" stroke-dasharray="2.5 2"/>')
        add(f'<line x1="{fx(t1):.1f}" y1="{fy(t1):.1f}" x2="{fx(t1):.1f}" y2="{ybase:.1f}" stroke="{_INK_3}" stroke-width="0.9" stroke-dasharray="2.5 2"/>')
        add(f'<text x="{fx(t1) - 2:.1f}" y="{fy(t1) - 8:.1f}" text-anchor="end" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" fill="{_INK_2}">f(x)</text>')
        add(f'<text x="{fx(t0):.1f}" y="{py1 + 15:.1f}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9" fill="{_INK_3}">a</text>')
        add(f'<text x="{fx(t1):.1f}" y="{py1 + 15:.1f}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9" fill="{_INK_3}">b</text>')
        add(f'<text x="{(fx(t0) + fx(t1)) / 2 - 14:.1f}" y="{(fy(t1) + ybase) / 2 + 18:.1f}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" fill="{tcol}">area</text>')
    ro = table_chart.endpoint_summary(chart) if chart is not None else _curve_readout(fields, stats, shape)
    rw = max(96.0, len(ro) * 5.9 + 20.0)
    rx = 408.0 - rw
    add(f'<rect x="{rx:.1f}" y="{top + 9:.1f}" width="{rw:.1f}" height="20" rx="5" fill="{tint}" stroke="{border}" stroke-width="1"/>')
    add(f'<text x="{rx + rw / 2:.1f}" y="{top + 22.5:.1f}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" fill="{tcol}" class="hc-num">{ro.translate(esc)}</text>')
    add('</g>')

    y = top + panel_h + 12.0
    for i, (label, body) in enumerate(fields):
        stat = stats[i] if stats and i < len(stats) else ''
        t_lines = _wrap(label, _title_limit(stat, 36))
        b_lines = _wrap(body, 46)
        row_h = 12 + max(1, len(t_lines)) * 16 + 3 + len(b_lines) * 15 + (24 if stat else 0) + 10
        add(_node_open(i, hero_step, 'card'))
        add(f'<rect x="20" y="{y + 1.5:.1f}" width="400" height="{row_h:.0f}" rx="{_R_CARD}" fill="{_SHADOW_INK}" fill-opacity="0.035"/>')
        add(f'<rect x="20" y="{y:.1f}" width="400" height="{row_h:.0f}" rx="{_R_CARD}" fill="{_BG_CARD}" stroke="{_BORDER}" stroke-width="1"/>')
        add(f'<rect x="20" y="{y:.1f}" width="3" height="{row_h:.0f}" rx="1.5" fill="{accent}"/>')
        add(f'<rect x="32" y="{y + 11:.1f}" width="24" height="24" rx="6" fill="{tint}" stroke="{border}" stroke-width="1"/>')
        ic = icons[i] if icons and i < len(icons) else ''
        _emit_icon(add, ic, 36, y + 15, accent)
        _emit_text_lines(add, 66, y + 22, t_lines, '13', _INK, '600', 16, esc)
        by = y + 22 + max(1, len(t_lines)) * 16 + 2
        _emit_text_lines(add, 66, by, b_lines, '11.5', _INK_2, None, 15, esc)
        if stat:
            _emit_stat_pill(add, stat, 408, by + len(b_lines) * 15 - 4, tint, border, tcol, esc)
        add('</g>')
        y += row_h + 10.0
    return y


def _render(kind, term, fields, meta=None):
    esc = _XML_ESC
    out = []
    add = out.append
    out.append('')  # slot 0: xml declaration, SVG opening and canvas

    kind = str(kind or 'FLOW').strip().upper() or 'FLOW'
    fields = _norm_fields(fields)

    theme = 'general'
    subtitle = ''
    icons = None
    stats = None
    modes = None
    gauges = None
    why_here = ''
    hero_step = None
    circuit_roles = None

    meta_dict = None
    if isinstance(meta, dict):
        meta_dict = meta
    elif meta:
        try:
            meta_dict = dict(meta)
        except (TypeError, ValueError):
            meta_dict = None
    if meta_dict:
        raw_theme = meta_dict.get('theme')
        if raw_theme:
            theme = raw_theme if isinstance(raw_theme, str) else str(raw_theme)
        raw_sub = meta_dict.get('subtitle')
        if raw_sub:
            subtitle = raw_sub if isinstance(raw_sub, str) else str(raw_sub)
        raw_icons = meta_dict.get('icons')
        if isinstance(raw_icons, (list, tuple)):
            icons = tuple('' if x is None else (x if isinstance(x, str) else str(x)) for x in raw_icons)
        raw_stats = meta_dict.get('stats')
        if isinstance(raw_stats, (list, tuple)):
            stats = tuple('' if x is None else (x if isinstance(x, str) else str(x)) for x in raw_stats)
        raw_modes = meta_dict.get('modes')
        if isinstance(raw_modes, (list, tuple)):
            modes = list(raw_modes)
        raw_gauges = meta_dict.get('gauges')
        if isinstance(raw_gauges, (list, tuple)):
            gauges = list(raw_gauges)
        raw_roles = meta_dict.get('circuit_roles')
        if isinstance(raw_roles, (list, tuple)):
            circuit_roles = tuple(raw_roles)
        raw_why = meta_dict.get('why_here')
        if raw_why:
            why_s = ' '.join(str(raw_why).split())
            if why_s:
                why_here = why_s[:60] + ('…' if len(why_s) > 60 else '')
        raw_hero = meta_dict.get('hero_step')
        if isinstance(raw_hero, int) and not isinstance(raw_hero, bool) and raw_hero >= 0:
            hero_step = raw_hero

    term_str = '' if term is None else (term if isinstance(term, str) else str(term))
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
        # 58 chars at 11.5px sans stays inside the 400px inner width (x=20..420);
        # longer hooks (up to 66) step down to 10.5px instead of cutting mid-word.
        if len(subtitle) <= 58:
            sub_s, sub_fs = subtitle, '11.5'
        elif len(subtitle) <= 66:
            sub_s, sub_fs = subtitle, '10.5'
        else:
            sub_s, sub_fs = subtitle[:65].rsplit(' ', 1)[0] or subtitle[:65], '10.5'
        add(f'<text x="20" y="50" font-size="{sub_fs}" fill="{_INK_3}">{sub_s.translate(esc)}</text>')
    add(f'<rect x="{pill_x}" y="16" width="{pill_w}" height="22" rx="{_R_BADGE}" fill="{b_fill}" stroke="{b_stroke}" stroke-width="1"/>')
    add(f'<rect x="{pill_x + 8}" y="24.5" width="5" height="5" rx="1" fill="{b_dot}"/>')
    add(f'<text x="{pill_x + 18}" y="30.5" font-family="{_FONT_MONO}" font-size="8.8" font-weight="700" fill="{b_text}" letter-spacing="0.55">{b_label}</text>')
    add(f'<line x1="20" y1="{header_bottom - 2}" x2="420" y2="{header_bottom - 2}" stroke="{_BORDER}" stroke-width="1"/>')
    add(f'<line x1="20" y1="{header_bottom - 2}" x2="56" y2="{header_bottom - 2}" stroke="{b_dot}" stroke-width="2" stroke-linecap="square"/>')

    start_y = header_bottom + 14
    reversible = False

    if kind == 'COMPARE':
        height = _render_compare(add, fields, start_y, icons, stats, esc, hero_step)
    elif kind == 'BRANCH':
        height = _render_branch(add, fields, start_y, icons, stats, esc, hero_step)
    elif kind == 'CYCLE':
        if modes and len(modes) >= 2:
            reversible = True
        height = _render_cycle(add, fields, start_y, term_str, theme, icons, stats, modes, esc, hero_step)
    elif kind == 'PARTS':
        height = _render_parts(add, fields, start_y, icons, stats, esc, hero_step)
    elif kind in ('MECHANISM', 'WAVE', 'CIRCUIT', 'STACK'):
        height = _render_mechanism(add, fields, start_y, theme, icons, stats, esc, rig_kind=kind,
                                   circuit_roles=circuit_roles, hero_step=hero_step, term=term_str)
    elif kind == 'STATES':
        height = _render_states(add, fields, start_y, theme, icons, stats, gauges, esc,
                                hero_step=hero_step, term=term_str)
    elif kind == 'CURVE':
        height = _render_curve(
            add, fields, start_y, term_str, theme, icons, stats, esc, hero_step,
            table=_meta_value(meta, 'table'),
        )
    else:
        height = _render_flow(add, fields, start_y, icons, stats, esc, hero_step)

    add('</g></svg>')

    esc_term = term_str.translate(esc)
    desc_text = '. '.join(f'{name}: {body}' for name, body in fields).translate(esc)
    rev_attr = ' data-reversible="true"' if reversible else ''
    theme_esc = str(theme).translate(esc)
    kind_esc = str(kind).translate(esc)
    _plate_tags = {
        'MECHANISM': 'PLATE 01 · CUTAWAY RIG',
        'STATES': 'PLATE 03 · TELEMETRY BENCH',
        'WAVE': 'PLATE 04 · WAVE BENCH',
        'CIRCUIT': 'PLATE 05 · FIELD & COIL BENCH',
        'STACK': 'PLATE 06 · LAYERED STACK',
        'CURVE': 'PLATE 07 · CURVE BOARD',
    }
    if kind == 'CYCLE' and theme == 'thermal':
        plate_label = 'PLATE 02 · THERMAL LOOP'
    else:
        plate_label = _plate_tags.get(kind, f'{kind} · {str(theme).upper()}')
    plate_esc = plate_label.translate(esc)

    out[0] = (
        f"<?xml version='1.0' encoding='utf-8'?>\n"
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{_W}" height="{height}" '
        f'viewBox="0 0 {_W} {height}" role="img" aria-labelledby="title desc" '
        f'data-kind="{kind_esc}" data-theme="{theme_esc}" data-plate="{plate_esc}"{rev_attr}>'
        f'<title id="title">{esc_term}</title>'
        f'<desc id="desc">{desc_text}</desc>'
        f'<rect width="{_W}" height="{height}" rx="{_R_CANVAS}" fill="{_BG_CANVAS}"/>'
        f'<rect x="0.5" y="0.5" width="{_W - 1}" height="{height - 1}" rx="{_R_CANVAS - 0.5}" fill="none" stroke="{_BORDER}"/>'
        f'<path d="M8,14V8H14 M{_W - 14},8H{_W - 8}V14 M8,{height - 14}V{height - 8}H14 M{_W - 14},{height - 8}H{_W - 8}V{height - 14}" '
        f'fill="none" stroke="{_BORDER_STRONG}" stroke-width="1" stroke-linecap="square"/>'
    )
    return ''.join(out).encode('utf-8')


def _coerce_text(value):
    if value is None:
        return ''
    return value if isinstance(value, str) else str(value)


def _norm_fields(fields):
    """Coerce any item shape into a tuple of (str, str) pairs."""
    if fields is None:
        return ()
    if isinstance(fields, dict):
        items = [fields]
    elif isinstance(fields, (list, tuple)):
        items = list(fields)
    else:
        items = [fields]
    out = []
    for item in items:
        if isinstance(item, dict):
            t = item.get('label', item.get('l'))
            b = item.get('body', item.get('b'))
        elif isinstance(item, (list, tuple)):
            if len(item) >= 2:
                t, b = item[0], item[1]
            elif len(item) == 1:
                t, b = item[0], ''
            else:
                t, b = '', ''
        else:
            t, b = item, ''
        out.append((_coerce_text(t), _coerce_text(b)))
    return tuple(out)


def _freeze(obj):
    """Recursively normalize dicts/lists into hashable tuples for lru_cache."""
    t = type(obj)
    if t is dict:
        try:
            items = sorted(obj.items(), key=lambda kv: str(kv[0]))
        except Exception:
            items = [(str(k), v) for k, v in obj.items()]
        return tuple((str(k), _freeze(v)) for k, v in items)
    if t is list or t is tuple:
        return tuple(_freeze(x) for x in obj)
    if t is set or t is frozenset:
        return tuple(sorted((_freeze(x) for x in obj), key=repr))
    try:
        hash(obj)
    except TypeError:
        return repr(obj)
    return obj


def _normalize_meta(meta):
    """Canonicalize meta into a dict (or None) so equivalent inputs share a cache key."""
    if not meta:
        return None
    if isinstance(meta, dict):
        d = meta
    else:
        try:
            d = dict(meta)
        except (TypeError, ValueError):
            return None
    out = {}
    for k, v in d.items():
        if v is None or v is False:
            continue
        if isinstance(v, (str, list, tuple, dict)) and len(v) == 0:
            continue
        if k == 'theme' and v == 'general':
            continue
        out[str(k)] = v
    return out or None


def _prepare(kind, term, fields, meta):
    kind_s = str(kind or 'FLOW').strip().upper() or 'FLOW'
    term_s = _coerce_text(term)
    if isinstance(fields, (list, tuple)) and fields and any(isinstance(it, dict) for it in fields):
        pairs, merged = _unpack_dict_fields(fields, meta)
    else:
        pairs, merged = _norm_fields(fields), meta
    return kind_s, term_s, pairs, _normalize_meta(merged)


def _unpack_dict_fields(fields, meta):
    """Support rich dict items {label, body, icon, stat} (and mixed shapes) seamlessly."""
    pairs = []
    icons = []
    stats = []
    has_icon = False
    has_stat = False
    for item in fields:
        if isinstance(item, dict):
            lbl = item.get('label', item.get('l'))
            bdy = item.get('body', item.get('b'))
            ic = item.get('icon', '')
            st = item.get('stat', '')
        elif isinstance(item, (list, tuple)):
            lbl = item[0] if len(item) > 0 else ''
            bdy = item[1] if len(item) > 1 else ''
            ic = item[2] if len(item) > 2 else ''
            st = item[3] if len(item) > 3 else ''
        else:
            lbl, bdy, ic, st = item, '', '', ''
        lbl = _coerce_text(lbl)
        bdy = _coerce_text(bdy)
        ic = _coerce_text(ic)
        st = _coerce_text(st)
        pairs.append((lbl, bdy))
        icons.append(ic)
        stats.append(st)
        if ic:
            has_icon = True
        if st:
            has_stat = True
    try:
        merged = dict(meta) if meta else {}
    except (TypeError, ValueError):
        merged = {}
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
    kind_s, term_s, pairs, norm_meta = _prepare(kind, term, fields, meta)
    return _render(kind_s, term_s, pairs, norm_meta)


def svg_with_label_prefix(svg, prefix):
    return svg.replace('aria-labelledby="title desc"', f'aria-labelledby="{prefix}-title {prefix}-desc"', 1).replace(
        '<title id="title">', f'<title id="{prefix}-title">', 1
    ).replace('<desc id="desc">', f'<desc id="{prefix}-desc">', 1)


def svg_for(kind, term, fields, meta=None):
    """Render SVG bytes with LRU caching on hashable tuple-normalized inputs."""
    kind_s, term_s, pairs, norm_meta = _prepare(kind, term, fields, meta)
    return _render_cached(kind_s, term_s, pairs, _freeze(norm_meta) if norm_meta else None)


# ---------------------------------------------------------------------------
# Pure floating 4-tone isometric object (transparent cutout, zero card chrome)
# ---------------------------------------------------------------------------
# _build_plate_chrome emits, in order: plate <rect x="0" y="0" width="400" ...>,
# grid <path>, corner-bracket <path>, tag chip <rect>, PLATE <text>, spec <text>.
_PLATE_CHROME_HEAD = '<rect x="0" y="0" width="400" height="'
_OBJ_W = 400
_COMPARE_OBJ_H = 216

# Twin-pedestal comparison tones: (top, left, right, stroke, tint)
_CMP_TONES = (
    ('#C5D5FB', '#5D86F5', '#2E63F1', '#1C3FA8', '#EEF3FE'),  # Meridian cobalt
    ('#B4DFDF', '#28A6A6', '#0F8C8C', '#0B5E5E', '#EBF7F7'),  # Meridian teal
)


def _strip_plate_chrome(frag):
    """Cut the exact _build_plate_chrome prefix (plate rect → … → spec_tag </text>) from a rig fragment.

    Everything after it — 3D polygons, ellipses, flow lines, rotors, needles and
    [data-step] callout pins — is preserved byte-for-byte.
    """
    start = frag.find(_PLATE_CHROME_HEAD)
    if start == -1:
        return frag
    end = frag.find('</text>', start)          # PLATE header text
    if end != -1:
        end = frag.find('</text>', end + 7)    # spec_tag text
    if end == -1:
        return frag
    return frag[:start] + frag[end + 7:]


def _meta_value(meta, key, default=None):
    """Read a key from a meta dict or a frozen tuple of (key, value) pairs."""
    if not meta:
        return default
    if isinstance(meta, dict):
        val = meta.get(key)
    else:
        val = None
        try:
            for k, v in meta:
                if k == key:
                    val = v
                    break
        except (TypeError, ValueError):
            return default
    return default if val is None else val


def _normalize_object_fields(fields, meta):
    """Coerce dict items / lists / strings into ((label, body), ...) string pairs."""
    if not fields:
        return (), meta
    if isinstance(fields, dict):
        items = [fields]
    elif isinstance(fields, (list, tuple)):
        items = list(fields)
    else:
        items = [fields]
    if any(isinstance(it, dict) for it in items):
        pairs, merged = _unpack_dict_fields(items, meta)
        return pairs, merged
    return _norm_fields(items), meta


def _safe_key_number(text):
    try:
        found = _find_key_number(text or '')
    except Exception:
        return None
    if found is None or not _isfinite(found[0]) or found[0] <= 0:
        return None
    return found


_CMP_DEFS = _rig_defs('hcm-compare')

# Pure-object ground light pool + rim-light path per rig (precomputed, 400px cutout space).
_PURE_POOL = {
    'mechanism': '<ellipse cx="200" cy="168" rx="150" ry="24" fill="url(#hcm-mech-pool)"/>',
    'thermal':   '<ellipse cx="200" cy="178" rx="170" ry="28" fill="url(#hcm-therm-pool)"/>',
    'states':    '<ellipse cx="200" cy="176" rx="160" ry="20" fill="url(#hcm-states-pool)"/>',
    'wave':      '<ellipse cx="204" cy="180" rx="118" ry="16" fill="url(#hcm-wave-pool)"/>',
    'circuit':   '<ellipse cx="200" cy="172" rx="120" ry="26" fill="url(#hcm-circuit-pool)"/>',
    'stack3':    '<ellipse cx="200" cy="196" rx="110" ry="22" fill="url(#hcm-stack-pool)"/>',
    'stack4':    '<ellipse cx="200" cy="196" rx="110" ry="22" fill="url(#hcm-stack-pool)"/>',
    'compare':   '<ellipse cx="200" cy="176" rx="150" ry="22" fill="url(#hcm-compare-pool)"/>',
}
_PURE_RIM = {
    'mechanism': '<path d="M154,112 L154,66 A42,21 0 0 1 238,66" fill="none" stroke="#FFFFFF" stroke-opacity="0.5" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>',
    'thermal':   '<path d="M76,114 L184,60 L324,130" fill="none" stroke="#FFFFFF" stroke-opacity="0.5" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>',
    'states':    '<path d="M30,62 L46,48 L354,48 L370,62" fill="none" stroke="#FFFFFF" stroke-opacity="0.5" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>',
    'wave':      '<path d="M84,54 L98,42 L308,42 L322,54" fill="none" stroke="#FFFFFF" stroke-opacity="0.5" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>',
    'circuit':   '<path d="M108,134 L188,94 L292,146" fill="none" stroke="#FFFFFF" stroke-opacity="0.5" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>',
    'stack3':    '<path d="M120,90 L200,50 L280,90" fill="none" stroke="#FFFFFF" stroke-opacity="0.5" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>',
    'stack4':    '<path d="M120,81 L200,41 L280,81" fill="none" stroke="#FFFFFF" stroke-opacity="0.5" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>',
    'compare':   '<path d="M72,132 L120,108 L168,132 M232,132 L280,108 L328,132" fill="none" stroke="#FFFFFF" stroke-opacity="0.5" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>',
}


def _compare_object(kind, pairs, theme, esc=_XML_ESC, surface='light', hero_step=None):
    """Transparent twin-pedestal 4-tone isometric comparison sculpture (400 x _COMPARE_OBJ_H)."""
    sides = list(pairs[1:3]) if (kind == 'BRANCH' and len(pairs) >= 3) else list(pairs[:2])
    defaults = (('Option A', ''), ('Option B', ''))
    while len(sides) < 2:
        sides.append(defaults[len(sides)])
    labels = [(s[0].strip() or defaults[i][0]) for i, s in enumerate(sides)]

    vals = [None, None]
    raws = ['', '']
    comp = None
    if sides[0][1] and sides[1][1]:
        try:
            comp = _extract_compare_pair(sides)
        except Exception:
            comp = None
    if comp is not None and all(_isfinite(v) and v > 0 for v in (comp[1], comp[4])):
        vals = [comp[1], comp[4]]
        raws = [comp[2], comp[5]]
    else:
        for i in (0, 1):
            found = _safe_key_number(sides[i][1])
            if found is not None:
                vals[i], raws[i] = found

    if vals[0] is not None and vals[1] is not None:
        vmax = max(vals)
        bar_hs = [20.0 + 60.0 * (v / vmax) for v in vals]
        ratio = vmax / min(vals)
    else:
        bar_hs = [48.0, 48.0]
        ratio = None

    ox, oy = 200.0, 148.0
    ped_dz = 16.0
    centers = ((-40.0, 40.0), (40.0, -40.0))  # screen x ≈ 120 / 280, same depth
    fmt = _iso_fmt

    out = [f'<g data-rig="compare" data-theme="{str(theme).translate(esc)}">', _CMP_DEFS]
    add = out.append
    if surface == 'dark':
        lbl_attrs = f'fill="{_INK_ON_DARK}" stroke="{_INK}" stroke-opacity="0.72" stroke-width="2.6" paint-order="stroke" stroke-linejoin="round"'
    else:
        lbl_attrs = f'fill="{_INK_2}"'

    # Proportional link between bar tops (drawn first so it sits behind both sculptures)
    tops = []
    for (cx, cy), bh in zip(centers, bar_hs):
        tops.append(_iso(cx, cy, ped_dz + bh, ox, oy))
    add(
        f'<line class="hc-flow-line" x1="{fmt(tops[0][0])}" y1="{fmt(tops[0][1])}" '
        f'x2="{fmt(tops[1][0])}" y2="{fmt(tops[1][1])}" stroke="{_INK_3}" stroke-width="1.2" '
        f'stroke-dasharray="4 3" stroke-linecap="round"/>'
    )

    for i, ((cx, cy), bh) in enumerate(zip(centers, bar_hs)):
        c_top, c_left, c_right, c_str, c_tint = _CMP_TONES[i]
        tx, ty = tops[i]
        is_hero = hero_step == i
        hero_cls = ' hc-hero' if is_hero else ''
        hero_attr = ' data-hero="1"' if is_hero else ''
        add(f'<g class="hc-node{hero_cls}" data-step="{i}" data-role="hotspot" data-part-step="{i}" data-order="{i}"{hero_attr}>')
        if is_hero:
            hcx = 120 if i == 0 else 280
            add(f'<ellipse class="hc-hero-glow" cx="{hcx}" cy="124" rx="34" ry="26" fill="{c_right}" fill-opacity="0.16"/>')
        # Ground shadow + 4-tone stone pedestal
        add(_iso_shadow(ox, oy, cx - 24, cy - 24, 58, 58, z=0, opacity='0.10', gid='hcm-compare'))
        add(_iso_box(ox, oy, cx - 24, cy - 24, 0, 48, 48, ped_dz, '#F5F3EE', '#DDD9CF', '#B5AFA2', _STROKE, '1', gid='hcm-compare'))
        # Accent inlay stripe on the pedestal's front-left face
        s0 = _iso(cx - 18, cy + 24, ped_dz * 0.5, ox, oy)
        s1 = _iso(cx + 18, cy + 24, ped_dz * 0.5, ox, oy)
        add(
            f'<line x1="{fmt(s0[0])}" y1="{fmt(s0[1])}" x2="{fmt(s1[0])}" y2="{fmt(s1[1])}" '
            f'stroke="{c_right}" stroke-width="2" stroke-linecap="round"/>'
        )
        # Glowing proportional 3D bar
        add(_iso_box(ox, oy, cx - 13, cy - 13, ped_dz, 26, 26, bh, c_top, c_left, c_right, c_str, '0.95', gid='hcm-compare'))
        add(
            f'<ellipse class="hc-flow-line" cx="{fmt(tx)}" cy="{fmt(ty)}" rx="22" ry="11" '
            f'fill="{c_tint}" fill-opacity="0.45" stroke="{c_right}" stroke-width="1.3" stroke-dasharray="4 3"/>'
        )
        # Floating value pill above the bar
        pill_txt = (raws[i][:14] if raws[i] else f'0{i + 1}').translate(esc)
        pill_w = max(40.0, len(raws[i][:14] or '00') * 6.6 + 18.0)
        pill_y = ty - 13.0 - 26.0
        add(
            f'<line x1="{fmt(tx)}" y1="{fmt(pill_y + 18)}" x2="{fmt(tx)}" y2="{fmt(ty - 4)}" '
            f'stroke="{_INK_3}" stroke-width="1" stroke-dasharray="2.5 2"/>'
            f'<rect x="{fmt(tx - pill_w / 2)}" y="{fmt(pill_y)}" width="{fmt(pill_w)}" height="18" rx="4" '
            f'fill="#FFFFFF" stroke="{c_right}" stroke-width="1.4"/>'
            f'<text x="{fmt(tx)}" y="{fmt(pill_y + 12.6)}" text-anchor="middle" font-family="{_FONT_MONO}" '
            f'font-size="10" font-weight="700" fill="{c_str}" class="hc-num">{pill_txt}</text>'
        )
        # Pedestal label under the front corner
        lbl = labels[i][:22] + ('…' if len(labels[i]) > 22 else '')
        lx, _ly = _iso(cx, cy, 0, ox, oy)
        add(
            f'<text x="{fmt(lx)}" y="{fmt(oy + 44)}" text-anchor="middle" font-family="{_FONT_SANS}" '
            f'font-size="10.5" font-weight="600" {lbl_attrs}>{lbl.translate(esc)}</text>'
        )
        add('</g>')

    # Floating VS chip (+ proportional ratio readout) between the pedestals
    add(
        f'<rect x="186" y="{fmt(oy - 15)}" width="28" height="18" rx="4" fill="{_PILL_DARK}"/>'
        f'<text x="200" y="{fmt(oy - 2.6)}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9" '
        f'font-weight="700" fill="{_PILL_DARK_TXT}" letter-spacing="0.4">VS</text>'
    )
    if ratio is not None and _isfinite(ratio):
        ratio_txt = f'{ratio:.1f}×' if ratio < 100 else f'{ratio:.0f}×'
        add(
            f'<text x="200" y="{fmt(oy + 18)}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9.5" '
            f'font-weight="700" {lbl_attrs} class="hc-num">{ratio_txt}</text>'
        )
    add('</g>')
    return ''.join(out), _COMPARE_OBJ_H


_CURVE_OBJ_H = 216


def _curve_object(kind, pairs, theme, esc=_XML_ESC, surface='dark', hero_step=None, term='', table=None):
    """Transparent isometric curve board: standing plot plane on a 4-tone plinth (400 x 216)."""
    accent, accent_lt, tint, border, tcol = _THEME_PALETTE.get(theme, _THEME_PALETTE['general'])
    shape = _curve_shape(term, pairs)
    chart = table_chart.chart_data(table) if table is not None else None
    ox, oy = 200.0, 152.0
    fmt = _iso_fmt
    out = [f'<g data-rig="curve" data-theme="{str(theme).translate(esc)}">', _rig_defs('hcm-curve')]
    add = out.append
    if surface == 'dark':
        lbl_attrs = f'fill="{_INK_ON_DARK}" stroke="{_INK}" stroke-opacity="0.72" stroke-width="2.6" paint-order="stroke" stroke-linejoin="round"'
    else:
        lbl_attrs = f'fill="{_INK_2}"'

    add(_iso_shadow(ox, oy, -58, -30, 116, 60, z=-12, gid='hcm-curve'))
    add(_iso_box(ox, oy, -58, -30, -10, 116, 60, 10, '#F5F3EE', '#DDD9CF', '#B5AFA2', _STROKE, '1', gid='hcm-curve'))

    def P(u, v):
        return _iso(-50.0 + u * 100.0, -26.0, 2.0 + v * 56.0, ox, oy)

    # grid + axes on the standing plot plane
    for k in range(1, 5):
        a, b = P(k / 5.0, 0.0), P(k / 5.0, 1.0)
        add(f'<line x1="{fmt(a[0])}" y1="{fmt(a[1])}" x2="{fmt(b[0])}" y2="{fmt(b[1])}" stroke="#ECE8DF" stroke-width="0.8"/>')
    for k in range(1, 4):
        a, b = P(0.0, k / 4.0), P(1.0, k / 4.0)
        add(f'<line x1="{fmt(a[0])}" y1="{fmt(a[1])}" x2="{fmt(b[0])}" y2="{fmt(b[1])}" stroke="#ECE8DF" stroke-width="0.8"/>')
    a0, a1, a2 = P(0.0, 0.0), P(1.0, 0.0), P(0.0, 1.0)
    add(f'<line x1="{fmt(a0[0])}" y1="{fmt(a0[1])}" x2="{fmt(a1[0])}" y2="{fmt(a1[1])}" stroke="{_INK_2}" stroke-width="1.3"/>')
    add(f'<line x1="{fmt(a0[0])}" y1="{fmt(a0[1])}" x2="{fmt(a2[0])}" y2="{fmt(a2[1])}" stroke="{_INK_2}" stroke-width="1.3"/>')

    if chart is not None:
        series = list(chart.get('series') or [])
        all_values = [value for item in series for value in (item.get('values') or [])]
        count = max((len(item.get('values') or []) for item in series), default=0)
        if series and count >= 2 and all_values:
            y_min = min(all_values)
            y_max = max(all_values)
            if y_min == y_max:
                y_min -= max(1.0, abs(y_max) * 0.1)
                y_max += max(1.0, abs(y_max) * 0.1)
            span = y_max - y_min
            x_values = chart.get('x_values')
            numeric_x = (
                isinstance(x_values, list)
                and len(x_values) == count
                and len(set(float(x) for x in x_values)) > 1
            )
            if numeric_x:
                x_min = min(float(x) for x in x_values)
                x_span = max(1e-9, max(float(x) for x in x_values) - x_min)

                def xu(index):
                    return 0.08 + 0.84 * ((float(x_values[index]) - x_min) / x_span)
            else:
                def xu(index):
                    return 0.08 + 0.84 * (index / max(1, count - 1))

            def yv(value):
                return 0.06 + 0.88 * ((value - y_min) / span)

            for si, item in enumerate(series):
                color = _PART_COLORS[si % len(_PART_COLORS)][0]
                pts = [P(xu(index), yv(value)) for index, value in enumerate(item.get('values') or [])]
                if len(pts) < 2:
                    continue
                d = ' '.join(('M' if index == 0 else 'L') + f'{fmt(p[0])},{fmt(p[1])}' for index, p in enumerate(pts))
                add(f'<path class="hc-curve-line" pathLength="1" d="{d}" fill="none" stroke="{color}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>')
                for point in pts:
                    add(f'<circle cx="{fmt(point[0])}" cy="{fmt(point[1])}" r="2.3" fill="#FFFFFF" stroke="{color}" stroke-width="1.3"/>')
                raw = item.get('raw') or []
                if raw:
                    end = pts[-1]
                    add(f'<text x="{fmt(end[0] + 5)}" y="{fmt(end[1] - 3 - si * 2)}" font-family="{_FONT_MONO}" font-size="8.8" font-weight="700" fill="{color}" class="hc-num">{str(raw[-1]).translate(esc)}</text>')
    elif shape == 'crossing':
        u0, u1 = 0.04, 0.96

        def vd(u):
            return 0.92 - 0.80 * u

        def vs(u):
            return 0.12 + 0.80 * u

        uq = 0.28
        p1, p2, p3 = P(uq, vd(uq)), P(uq, vs(uq)), P(0.5, 0.52)
        add(f'<polygon class="hc-area-fill" points="{fmt(p1[0])},{fmt(p1[1])} {fmt(p2[0])},{fmt(p2[1])} {fmt(p3[0])},{fmt(p3[1])}" fill="{accent}" fill-opacity="0.24" stroke="{accent}" stroke-width="1.2" stroke-linejoin="round"/>')
        d0, d1 = P(u0, vd(u0)), P(u1, vd(u1))
        s0, s1 = P(u0, vs(u0)), P(u1, vs(u1))
        add(f'<path class="hc-curve-line" pathLength="1" d="M{fmt(d0[0])},{fmt(d0[1])} L{fmt(d1[0])},{fmt(d1[1])}" fill="none" stroke="{accent}" stroke-width="2.4" stroke-linecap="round"/>')
        add(f'<path class="hc-curve-line" pathLength="1" d="M{fmt(s0[0])},{fmt(s0[1])} L{fmt(s1[0])},{fmt(s1[1])}" fill="none" stroke="{accent_lt}" stroke-width="2.4" stroke-linecap="round"/>')
        q0 = P(uq, 0.0)
        add(f'<line x1="{fmt(q0[0])}" y1="{fmt(q0[1])}" x2="{fmt(p1[0])}" y2="{fmt(p1[1])}" stroke="{_INK_3}" stroke-width="0.9" stroke-dasharray="3 2.5"/>')
        add(f'<circle cx="{fmt(p3[0])}" cy="{fmt(p3[1])}" r="3" fill="#FFFFFF" stroke="{accent}" stroke-width="1.5"/>')
        add(f'<text x="{fmt(d1[0] + 6)}" y="{fmt(d1[1] + 3)}" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" {lbl_attrs}>D</text>')
        add(f'<text x="{fmt(s1[0] + 6)}" y="{fmt(s1[1] + 3)}" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" {lbl_attrs}>S</text>')
        add(f'<text x="{fmt((p1[0] + p3[0]) / 2 - 2)}" y="{fmt((p1[1] + p2[1]) / 2 + 6)}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" {lbl_attrs}>DWL</text>')
    else:
        u0, u1 = 0.12, 0.94

        def vf(u):
            return 0.06 + 0.88 * ((u - u0) / (u1 - u0)) ** 2

        n = 18
        pts = [P(u0 + (u1 - u0) * k / n, vf(u0 + (u1 - u0) * k / n)) for k in range(n + 1)]
        area_pts = ' '.join(f'{fmt(p[0])},{fmt(p[1])}' for p in pts) + f' {fmt(P(u1, 0.0)[0])},{fmt(P(u1, 0.0)[1])} {fmt(P(u0, 0.0)[0])},{fmt(P(u0, 0.0)[1])}'
        add(f'<polygon class="hc-area-fill" points="{area_pts}" fill="{accent}" fill-opacity="0.24" stroke="{accent}" stroke-width="1" stroke-opacity="0.5" stroke-linejoin="round"/>')
        d = ' '.join(('M' if k == 0 else 'L') + f'{fmt(p[0])},{fmt(p[1])}' for k, p in enumerate(pts))
        add(f'<path class="hc-curve-line" pathLength="1" d="{d}" fill="none" stroke="{accent}" stroke-width="2.4" stroke-linecap="round"/>')
        add(f'<circle cx="{fmt(pts[0][0])}" cy="{fmt(pts[0][1])}" r="2.8" fill="#FFFFFF" stroke="{accent}" stroke-width="1.5"/>')
        add(f'<circle cx="{fmt(pts[-1][0])}" cy="{fmt(pts[-1][1])}" r="2.8" fill="#FFFFFF" stroke="{accent}" stroke-width="1.5"/>')
        lab = P(u1 - 0.03, vf(u1) + 0.10)
        add(f'<text x="{fmt(lab[0])}" y="{fmt(lab[1])}" text-anchor="end" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" {lbl_attrs}>f(x)</text>')
        mid = P((u0 + u1) / 2, 0.22)
        add(f'<text x="{fmt(mid[0])}" y="{fmt(mid[1])}" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" {lbl_attrs}>area</text>')

    # floating readout pill above the board
    ro = table_chart.endpoint_summary(chart) if chart is not None else _curve_readout(pairs, (), shape)
    rw = max(96.0, len(ro) * 5.9 + 20.0)
    rx = 200.0 - rw / 2.0
    add(f'<rect x="{rx:.1f}" y="18" width="{rw:.1f}" height="20" rx="5" fill="{_PILL_DARK}"/>')
    add(f'<text x="200" y="31.5" text-anchor="middle" font-family="{_FONT_MONO}" font-size="9.5" font-weight="700" fill="{_PILL_DARK_TXT}" class="hc-num">{ro.translate(esc)}</text>')

    # hotspot pins around the board (4 steps)
    labels = [a for a, _ in pairs][:4] or ['Curve', 'Area', 'Limits', 'Result']
    targets = (P(0.16, 0.25), P(0.42, 0.80), P(0.68, 0.40), P(0.92, 0.12))
    pins = (
        (int(round(targets[0][0])), int(round(targets[0][1])), 92, 88, 80, 'end'),
        (int(round(targets[1][0])), int(round(targets[1][1])), 308, 78, 324, 'start'),
        (int(round(targets[2][0])), int(round(targets[2][1])), 92, 154, 80, 'end'),
        (int(round(targets[3][0])), int(round(targets[3][1])), 308, 160, 324, 'start'),
    )
    from iso_bench import _emit_pins, _valid_hero, _hero_halo
    if _valid_hero(hero_step, pins):
        hx, hy = pins[hero_step][:2]
        add(_hero_halo(accent, hx, hy, 26, 16))
    _emit_pins(add, pins, labels, accent, surface=surface, hero_step=hero_step, size=9.5, wrap=12)
    add('</g>')
    return ''.join(out), _CURVE_OBJ_H


def pure_object_svg(kind, term, fields, meta=None):
    """Render ONLY the floating 4-tone isometric 3D object as a 100% transparent cutout SVG.

    No card canvas, no graph-paper plate, no grid, no corner brackets, no PLATE header —
    just the sculpture (plus its [data-step] callout pins) on a transparent 400 x h viewBox.
    ``svg_for`` / ``svg_for_uncached`` are unaffected.
    """
    esc = _XML_ESC
    pairs, meta = _normalize_object_fields(fields, meta)
    theme = str(_meta_value(meta, 'theme', '') or 'general')
    modes = _meta_value(meta, 'modes') or None
    gauges = _meta_value(meta, 'gauges') or None
    if modes is not None and not isinstance(modes, (list, tuple)):
        modes = None
    if gauges is not None and not isinstance(gauges, (list, tuple)):
        gauges = None
    subtitle = str(_meta_value(meta, 'subtitle', '') or '')
    raw_hero = _meta_value(meta, 'hero_step', None)
    hero_step = raw_hero if (isinstance(raw_hero, int) and not isinstance(raw_hero, bool) and raw_hero >= 0) else None
    kind_s = str(kind or 'FLOW').strip().upper() or 'FLOW'
    rig_fields = list(pairs)
    term_str = str(term).strip() if term is not None else ''

    # Route strictly by kind first (same rig as the card renderer) with dark-surface labels.
    if kind_s in ('COMPARE', 'BRANCH'):
        frag, h = _compare_object(kind_s, pairs, theme, esc, surface='dark', hero_step=hero_step)
        rig_key = 'compare'
    elif kind_s == 'CYCLE':
        if _is_thermal_cycle(term_str, pairs, theme) and (theme == 'thermal' or modes):
            frag, h = iso_thermal_rig(0, rig_fields, theme='thermal', modes=modes, surface='dark', hero_step=hero_step, term=term_str)
            rig_key = 'thermal'
        else:
            frag, h = iso_stack_rig(0, rig_fields, theme=theme, surface='dark', hero_step=hero_step, term=term_str)
            rig_key = 'stack3' if 0 < len(rig_fields) <= 3 else 'stack4'
    elif kind_s == 'MECHANISM':
        frag, h = iso_mechanism_rig(0, rig_fields, theme=theme, surface='dark', hero_step=hero_step, term=term_str)
        rig_key = 'mechanism'
    elif kind_s == 'WAVE':
        frag, h = iso_wave_rig(0, rig_fields, theme=theme, surface='dark', hero_step=hero_step, term=term_str)
        rig_key = 'wave'
    elif kind_s == 'CIRCUIT':
        frag, h = iso_circuit_rig(0, rig_fields, theme=theme, surface='dark', hero_step=hero_step, term=term_str)
        rig_key = 'circuit'
    elif kind_s == 'STATES':
        frag, h = iso_states_console(0, rig_fields, gauges=gauges, theme=theme, term=term_str, surface='dark', hero_step=hero_step)
        rig_key = 'states'
    elif kind_s == 'CURVE':
        frag, h = _curve_object(
            kind_s, pairs, theme, esc, surface='dark', hero_step=hero_step, term=term_str,
            table=_meta_value(meta, 'table'),
        )
        rig_key = 'curve'
    else:  # STACK / FLOW / PARTS / anything else
        frag, h = iso_stack_rig(0, rig_fields, theme=theme, surface='dark', hero_step=hero_step, term=term_str)
        rig_key = 'stack3' if 0 < len(rig_fields) <= 3 else 'stack4'

    # No-ops for the compare sculpture (it never carries plate chrome).
    frag = _strip_plate_chrome(frag)
    # Rigs are authored at x=20 inside a 440 canvas; the cutout is exactly 400 wide.
    frag = frag.replace('<g transform="translate(20,0)"', '<g transform="translate(0,0)"', 1)

    # Pure-object atmosphere: warm ground light pool behind the sculpture + rim light on top.
    pool = _PURE_POOL.get(rig_key)
    if pool:
        di = frag.find('</defs>')
        if di != -1:
            di += 7
            frag = frag[:di] + pool + frag[di:]
    rim = _PURE_RIM.get(rig_key)
    if rim:
        pi = frag.find('<g class="hc-node hc-pin')
        if pi == -1:
            pi = frag.rfind('</g>')
        if pi != -1:
            frag = frag[:pi] + rim + frag[pi:]

    title_esc = term_str.translate(esc).strip() or kind_s.title().translate(esc)
    desc_txt = '. '.join(f'{n}: {b}' if b else n for n, b in pairs if n or b)
    desc_esc = desc_txt.translate(esc).strip() or subtitle.translate(esc).strip() or f'{title_esc} isometric object'

    head = (
        f"<?xml version='1.0' encoding='utf-8'?>\n"
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{_OBJ_W}" height="{h}" '
        f'viewBox="0 0 {_OBJ_W} {h}" role="img" aria-labelledby="title desc" '
        f'data-kind="{kind_s.translate(esc)}" data-theme="{theme.translate(esc)}" data-object="pure" data-surface="dark">'
        f'<title id="title">{title_esc}</title>'
        f'<desc id="desc">{desc_esc}</desc>'
    )
    return (head + frag + '</svg>').encode('utf-8')
