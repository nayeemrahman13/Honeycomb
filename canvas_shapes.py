"""Reusable SVG geometry primitives for Honeycomb's Intelligent Canvas compiler.

Pure stdlib helpers shared by ``canvas_render.py``. Everything here is
deterministic, emits only presentation attributes (never ``style``), escapes
every piece of dynamic text, and keeps coordinates finite and bounded so the
result can be linted by ``svg_lint``.
"""

from __future__ import annotations

import math

from tokens import (
    BORDER,
    BORDER_STRONG,
    INK,
    INK_2,
    INK_3,
    STROKE,
)

FONT_SANS = "system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif"
FONT_MONO = "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"

ACCENT = '#2E63F1'
ACCENT_DARK = '#1C3FA8'
ACCENT_TINT = '#EEF3FE'
ACCENT_BORDER = '#C5D5FB'

# XML escape table mirroring render.py: metacharacters escaped, XML 1.0 illegal
# control characters, lone surrogates and U+FFFE/U+FFFF removed.
XML_ESC = str.maketrans({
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

_CLEAN_TABLE = str.maketrans({
    **{chr(c): None for c in range(0x20) if c not in (0x09, 0x0A, 0x0D)},
    **{c: None for c in range(0xD800, 0xE000)},
    0xFFFE: None,
    0xFFFF: None,
})


def esc(value):
    """XML-escape any value (str or coercible) safely."""
    if value is None:
        return ''
    return str(value).translate(XML_ESC)


def clean_text(value):
    """Collapse whitespace and drop illegal XML characters."""
    if value is None:
        return ''
    s = str(value).translate(_CLEAN_TABLE)
    return ' '.join(s.split())


def truncate_text(value, limit):
    """Clean and truncate to ``limit`` codepoints, appending an ellipsis."""
    s = clean_text(value)
    if limit <= 0:
        return ''
    if len(s) <= limit:
        return s
    if limit == 1:
        return '…'
    return s[:limit - 1].rstrip() + '…'


def fmt(value):
    """Format a finite number compactly (never NaN/None/Infinity)."""
    if isinstance(value, bool):
        raise ValueError('boolean is not a coordinate')
    f = float(value)
    if not math.isfinite(f):
        raise ValueError(f'non-finite coordinate: {value!r}')
    if abs(f) < 0.05:
        f = 0.0
    s = f'{f:.1f}'
    if s.endswith('.0'):
        s = s[:-2]
    if s == '-0':
        s = '0'
    return s


def text_width(text, fs, mono=False):
    """Conservative width estimate (lint uses 0.56 sans / 0.62 mono)."""
    factor = 0.66 if mono else 0.60
    return len(text) * fs * factor


def wrap_text(text, max_width, fs, mono=False, max_lines=2):
    """Word-wrap cleaned text into at most ``max_lines`` lines that fit width.

    Every returned line satisfies ``text_width(line, fs, mono) <= max_width``.
    Overlong tokens are hard-broken; overflow is truncated with an ellipsis.
    """
    s = clean_text(text)
    if not s or max_width <= 0 or max_lines <= 0:
        return []
    char_w = fs * (0.66 if mono else 0.60)
    max_chars = int(max_width // char_w)
    if max_chars < 1:
        return []
    lines = []
    cur = ''
    for word in s.split(' '):
        while len(word) > max_chars:
            if cur:
                lines.append(cur)
                cur = ''
            lines.append(word[:max_chars])
            word = word[max_chars:]
        if not word:
            continue
        cand = word if not cur else cur + ' ' + word
        if len(cand) <= max_chars:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        kept = lines[:max_lines - 1]
        rest = ' '.join(lines[max_lines - 1:])
        if max_chars <= 1:
            last = '…'
        else:
            last = rest[:max_chars - 1].rstrip() + '…'
        kept.append(last)
        lines = kept
    return lines


def _attr_str(attrs):
    parts = []
    for key, val in attrs.items():
        if val is None:
            continue
        parts.append(f'{key}="{esc(val)}"')
    return (' ' + ' '.join(parts)) if parts else ''


def rect(x, y, w, h, rx=None, **attrs):
    if w <= 0 or h <= 0:
        raise ValueError('rect requires positive width and height')
    base = {'x': fmt(x), 'y': fmt(y), 'width': fmt(w), 'height': fmt(h)}
    if rx is not None:
        base['rx'] = fmt(rx)
    base.update({k.replace('_', '-'): v for k, v in attrs.items()})
    return f'<rect{_attr_str(base)}/>'


def line(x1, y1, x2, y2, **attrs):
    base = {'x1': fmt(x1), 'y1': fmt(y1), 'x2': fmt(x2), 'y2': fmt(y2)}
    base.update({k.replace('_', '-'): v for k, v in attrs.items()})
    return f'<line{_attr_str(base)}/>'


def circle(cx, cy, r, **attrs):
    if r <= 0:
        raise ValueError('circle requires positive radius')
    base = {'cx': fmt(cx), 'cy': fmt(cy), 'r': fmt(r)}
    base.update({k.replace('_', '-'): v for k, v in attrs.items()})
    return f'<circle{_attr_str(base)}/>'


def polygon(points, **attrs):
    pts = ' '.join(f'{fmt(x)},{fmt(y)}' for x, y in points)
    base = {'points': pts}
    base.update({k.replace('_', '-'): v for k, v in attrs.items()})
    return f'<polygon{_attr_str(base)}/>'


def path(d, **attrs):
    base = {'d': d}
    base.update({k.replace('_', '-'): v for k, v in attrs.items()})
    return f'<path{_attr_str(base)}/>'


def text(x, y, content, fs=10.0, fill=INK, anchor='start', weight=None,
         mono=False, spacing=None, **attrs):
    """Emit a single-line <text>; ``content`` is cleaned and XML-escaped."""
    s = clean_text(content)
    base = {'x': fmt(x), 'y': fmt(y), 'font-size': fmt(fs)}
    if mono:
        base['font-family'] = FONT_MONO
    if weight is not None:
        base['font-weight'] = str(weight)
    if anchor != 'start':
        base['text-anchor'] = anchor
    if spacing is not None:
        base['letter-spacing'] = fmt(spacing)
    base['fill'] = fill
    base.update({k.replace('_', '-'): v for k, v in attrs.items()})
    return f'<text{_attr_str(base)}>{esc(s)}</text>'


def group(content, **attrs):
    body = ''.join(content) if not isinstance(content, str) else content
    fixed = {k.replace('_', '-'): v for k, v in attrs.items() if v is not None}
    return f'<g{_attr_str(fixed)}>{body}</g>'


def clamp_text_x(x, content, fs, anchor='start', lo=2.0, hi=None, mono=False):
    """Clamp an x coordinate so estimated text extents stay inside [lo, hi]."""
    width = text_width(clean_text(content), fs, mono)
    if anchor == 'middle':
        left, right = x - width / 2.0, x + width / 2.0
    elif anchor == 'end':
        left, right = x - width, x
    else:
        left, right = x, x + width
    if hi is None:
        hi = float('inf')
    if left < lo:
        x += lo - left
    elif right > hi:
        x -= right - hi
    return x


# --- Shared <defs> ----------------------------------------------------------

def _marker(marker_id, color, orient):
    return (
        f'<marker id="{marker_id}" viewBox="0 0 10 10" refX="8.6" refY="5" '
        f'markerWidth="6" markerHeight="6" orient="{orient}">'
        f'<path d="M0.6,0.8 L9.4,5 L0.6,9.2 Z" fill="{color}"/></marker>'
    )


def defs_block(prefix):
    """Scoped <defs> for one variant. ``prefix`` must be XML-id safe."""
    p = esc(prefix)
    return (
        '<defs>'
        + _marker(f'{p}-arrow', STROKE, 'auto')
        + _marker(f'{p}-arrow-back', STROKE, 'auto-start-reverse')
        + _marker(f'{p}-arrow-accent', ACCENT, 'auto')
        + _marker(f'{p}-arrow-accent-back', ACCENT, 'auto-start-reverse')
        + f'<pattern id="{p}-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        + f'<rect x="0" y="0" width="6" height="6" fill="#FDF1EE"/>'
        + f'<line x1="0" y1="0" x2="0" y2="6" stroke="#D94F34" stroke-width="1.3"/>'
        + '</pattern>'
        + '</defs>'
    )


# --- Arrows & glyphs --------------------------------------------------------

def arrow_line(x1, y1, x2, y2, marker_id, color=STROKE, width=1.4, dash=None):
    attrs = {'stroke': color, 'stroke-width': fmt(width), 'marker-end': f'url(#{marker_id})'}
    if dash:
        attrs['stroke-dasharray'] = dash
    return line(x1, y1, x2, y2, **attrs)


def curve_arrow(x1, y1, x2, y2, marker_id, color=STROKE, width=1.4, bow=0.0):
    """Quadratic arrow from (x1,y1) to (x2,y2); ``bow`` offsets the control."""
    mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1.0
    px, py = -dy / length, dx / length
    cx, cy = mx + px * bow, my + py * bow
    d = f'M{fmt(x1)},{fmt(y1)} Q{fmt(cx)},{fmt(cy)} {fmt(x2)},{fmt(y2)}'
    return path(d, fill='none', stroke=color, stroke_width=fmt(width),
                marker_end=f'url(#{marker_id})')


def cubic_arrow(x1, y1, x2, y2, marker_id, color=STROKE, width=1.4):
    dx = max(16.0, abs(x2 - x1) / 2.0)
    d = (f'M{fmt(x1)},{fmt(y1)} C{fmt(x1 + dx)},{fmt(y1)} '
         f'{fmt(x2 - dx)},{fmt(y2)} {fmt(x2)},{fmt(y2)}')
    return path(d, fill='none', stroke=color, stroke_width=fmt(width),
                marker_end=f'url(#{marker_id})')


def arc_arrow(cx, cy, r, a0, a1, marker_id, color=STROKE, width=1.5):
    """Clockwise circular arc (SVG y-down) with an arrowhead at ``a1``."""
    sx, sy = cx + r * math.cos(a0), cy + r * math.sin(a0)
    ex, ey = cx + r * math.cos(a1), cy + r * math.sin(a1)
    sweep = 1 if a1 >= a0 else 0
    large = 1 if abs(a1 - a0) > math.pi + 1e-6 else 0
    d = f'M{fmt(sx)},{fmt(sy)} A{fmt(r)},{fmt(r)} 0 {large} {sweep} {fmt(ex)},{fmt(ey)}'
    return path(d, fill='none', stroke=color, stroke_width=fmt(width),
                marker_end=f'url(#{marker_id})')


def play_glyph(x, y, size, fill=INK):
    return polygon([(x, y - size / 2.0), (x + size, y), (x, y + size / 2.0)], fill=fill)


def swap_glyphs(cx, cy, half, marker_id, color=ACCENT):
    top = arrow_line(cx - half, cy - 4, cx + half, cy - 4, marker_id, color=color, width=1.6)
    bot = arrow_line(cx + half, cy + 4, cx - half, cy + 4, marker_id, color=color, width=1.6)
    return top + bot


def cross_glyph(cx, cy, half, color='#9A2D18', width=1.2):
    return (
        line(cx - half, cy - half, cx + half, cy + half, stroke=color, stroke_width=fmt(width), stroke_linecap='round')
        + line(cx + half, cy - half, cx - half, cy + half, stroke=color, stroke_width=fmt(width), stroke_linecap='round')
    )


def union_bbox(boxes):
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[0] + b[2] for b in boxes)
    y1 = max(b[1] + b[3] for b in boxes)
    return (x0, y0, x1 - x0, y1 - y0)
