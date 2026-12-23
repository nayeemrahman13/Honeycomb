"""Zero-dependency stdlib SVG quality gate inspired by bybit-exchange/svg-diagram.

Provides ``lint_svg(svg_bytes_or_str, *, check_geometry=False) -> list[str]``
and ``lint_svg_geometry(svg_bytes_or_str) -> list[str]`` returning a list of
human-readable violation strings (empty list == PASS).
"""

import math
import re
import xml.etree.ElementTree as ET

_SVG_NS = 'http://www.w3.org/2000/svg'
_SVG_ROOT_TAG = f'{{{_SVG_NS}}}svg'

_BAD_NUM_RE = re.compile(r'(?<![A-Za-z_])(?:NaN|None|Infinity|-?inf)(?![A-Za-z_])', re.IGNORECASE)
_NUM_PAT = r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?'
_TRANSLATE_RE = re.compile(r'translate\(\s*(' + _NUM_PAT + r')(?:\s*[,\s]\s*(' + _NUM_PAT + r'))?\s*\)')
_TRANSFORM_OP_RE = re.compile(r'(translate|scale)\(\s*([^)]*)\)')
_PATH_TOKEN_RE = re.compile(r'[MmLlHhVvZz]|' + _NUM_PAT)
_SKIP_GEOM_TAGS = frozenset({'defs', 'clippath', 'mask', 'marker', 'pattern', 'title', 'desc'})
_MARKER_URL_RE = re.compile(r'^url\(#([\w.-]+)\)$', re.ASCII)
_EVENT_ATTR_RE = re.compile(r'^on[a-z]+$', re.IGNORECASE)
_JS_URI_RE = re.compile(r'j\s*a\s*v\s*a\s*s\s*c\s*r\s*i\s*p\s*t\s*:', re.IGNORECASE)
_ILLEGAL_XML_CHARS_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
_URL_RE = re.compile(r'url\s*\(([^)]*)\)', re.IGNORECASE)
_IMPORT_RE = re.compile(r'@import\b', re.IGNORECASE)
_SAFE_TAGS = frozenset('svg g path rect circle ellipse polygon polyline line text tspan title desc defs use marker pattern linearGradient radialGradient stop'.split())
_SAFE_ATTRS = frozenset('id class role aria-labelledby viewBox width height x y x1 y1 x2 y2 cx cy r rx ry d points transform fill fill-opacity stroke stroke-opacity stroke-width stroke-dasharray stroke-dashoffset stroke-linecap stroke-linejoin opacity font-family font-size font-weight letter-spacing text-anchor dx dy href style color refX refY markerWidth markerHeight markerUnits orient marker-end marker-start marker-mid offset stop-color stop-opacity gradientUnits gradientTransform patternUnits patternTransform paint-order pathLength'.split())
_SAFE_DATA = re.compile(r'data-[a-z][a-z0-9-]*')
_FRAGMENT = re.compile(r'#[\w.-]+', re.ASCII)
_LOCAL_URL = re.compile(r'url\(#[\w.-]+\)', re.ASCII)
_PAINT = re.compile(
    r'(?:[a-zA-Z]+|#[a-fA-F0-9]{3,8}|url\(#[\w.-]+\)(?:\s+(?:[a-zA-Z]+|#[a-fA-F0-9]{3,8}))?)',
    re.ASCII,
)
_SAFE_STYLE = re.compile(
    r'(?:transform-box:fill-box|transform-origin:(?:center|left center|0 0)|'
    r'transform:(?:rotate\(-?\d+(?:\.\d+)?deg\)|scaleX\(\d+(?:\.\d+)?\)))'
)

_NUMERIC_ATTRS = frozenset({
    'x', 'y', 'x1', 'y1', 'x2', 'y2', 'cx', 'cy', 'r', 'rx', 'ry',
    'width', 'height', 'stroke-width', 'font-size', 'opacity',
    'fill-opacity', 'stroke-opacity', 'dx', 'dy',
    'letter-spacing', 'stroke-dashoffset',
})
_GEOM_ATTRS = frozenset({'d', 'points', 'transform', 'viewBox'})
_FORBIDDEN_ELEMENTS = frozenset({
    'script', 'foreignobject', 'iframe', 'object', 'embed', 'handler',
    'animate', 'animatemotion', 'animatetransform', 'animatecolor', 'set', 'discard',
})
_EXTERNAL_REF_TAGS = frozenset({'use', 'image', 'feimage', 'a'})


def _local_name(tag_or_attr):
    if '}' in tag_or_attr:
        return tag_or_attr.rsplit('}', 1)[1]
    return tag_or_attr


def _parse_float(val):
    if val is None:
        return None
    s = val.strip()
    if s.endswith('px'):
        s = s[:-2].strip()
    try:
        v = float(s)
    except ValueError:
        return None
    if not math.isfinite(v):
        return None
    return v


def _parse_translate(transform_str):
    if not transform_str:
        return (0.0, 0.0)
    tx, ty = 0.0, 0.0
    for m in _TRANSLATE_RE.finditer(transform_str):
        tx += float(m.group(1))
        if m.group(2) is not None:
            ty += float(m.group(2))
    return (tx, ty)


def _is_prose_text(el, text_content):
    """Heuristic distinguishing prose sentences from micro badges/ticks/tags."""
    txt = (text_content or '').strip()
    if len(txt) <= 24:
        return False
    words = txt.split()
    if len(words) < 4:
        return False
    # Monospace technical readouts / badges are not prose
    ff = (el.attrib.get('font-family') or '').lower()
    if 'mono' in ff:
        return False
    return True


def _parse_affine_ts(transform_str):
    """Parse cumulative (tx, ty, sx, sy) from translate(...) and scale(...) ops."""
    tx, ty, sx, sy = 0.0, 0.0, 1.0, 1.0
    if not transform_str:
        return (tx, ty, sx, sy)
    for m in _TRANSFORM_OP_RE.finditer(transform_str):
        op = m.group(1)
        nums = re.findall(_NUM_PAT, m.group(2))
        if not nums:
            continue
        if op == 'translate':
            dx = float(nums[0])
            dy = float(nums[1]) if len(nums) >= 2 else 0.0
            tx += dx * sx
            ty += dy * sy
        elif op == 'scale':
            fx = float(nums[0])
            fy = float(nums[1]) if len(nums) >= 2 else fx
            sx *= fx
            sy *= fy
    return (tx, ty, sx, sy)


def _compose_ts(parent, local):
    ptx, pty, psx, psy = parent
    ltx, lty, lsx, lsy = local
    return (ptx + ltx * psx, pty + lty * psy, psx * lsx, psy * lsy)


def _seg_intersects_rect(x1, y1, x2, y2, rx0, ry0, rx1, ry1):
    dx = x2 - x1
    dy = y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x1 - rx0), (dx, rx1 - x1), (-dy, y1 - ry0), (dy, ry1 - y1)):
        if abs(p) < 1e-12:
            if q < 0.0:
                return False
        else:
            t = q / p
            if p < 0.0:
                if t > t1:
                    return False
                if t > t0:
                    t0 = t
            else:
                if t < t0:
                    return False
                if t < t1:
                    t1 = t
    return t0 <= t1


def _parse_path_segments(d_str, tf):
    """Extract straight M/L/H/V line segments from an SVG path d attribute."""
    tx, ty, sx, sy = tf
    tokens = _PATH_TOKEN_RE.findall(d_str or '')
    segs = []
    cmd = None
    i = 0
    cx = cy = start_x = start_y = 0.0

    def _emit(ax, ay, bx, by):
        segs.append((tx + ax * sx, ty + ay * sy, tx + bx * sx, ty + by * sy))

    while i < len(tokens):
        tok = tokens[i]
        if tok.isalpha():
            cmd = tok
            i += 1
            if cmd in ('Z', 'z'):
                if math.hypot(cx - start_x, cy - start_y) > 1e-6:
                    _emit(cx, cy, start_x, start_y)
                cx, cy = start_x, start_y
            continue
        if cmd is None:
            break
        if cmd in ('M', 'm'):
            if i + 1 >= len(tokens) or tokens[i + 1].isalpha():
                break
            x, y = float(tokens[i]), float(tokens[i + 1])
            i += 2
            if cmd == 'm':
                nx, ny = cx + x, cy + y
                cmd = 'l'
            else:
                nx, ny = x, y
                cmd = 'L'
            cx, cy = nx, ny
            start_x, start_y = nx, ny
        elif cmd in ('L', 'l'):
            if i + 1 >= len(tokens) or tokens[i + 1].isalpha():
                break
            x, y = float(tokens[i]), float(tokens[i + 1])
            i += 2
            nx, ny = (cx + x, cy + y) if cmd == 'l' else (x, y)
            _emit(cx, cy, nx, ny)
            cx, cy = nx, ny
        elif cmd in ('H', 'h'):
            x = float(tokens[i])
            i += 1
            nx = cx + x if cmd == 'h' else x
            _emit(cx, cy, nx, cy)
            cx = nx
        elif cmd in ('V', 'v'):
            y = float(tokens[i])
            i += 1
            ny = cy + y if cmd == 'v' else y
            _emit(cx, cy, cx, ny)
            cy = ny
        else:
            break
    return segs


def _is_non_filled(el, inherited_fill=None):
    fill = el.attrib.get('fill')
    if fill is None:
        fill = inherited_fill
    if fill is None:
        return False
    return fill.strip().lower() in ('none', 'transparent')


def _text_bbox(gx, gy, text, fs, ff, anchor):
    factor = 0.62 if 'mono' in (ff or '').lower() else 0.56
    width = len(text) * fs * factor
    a = (anchor or 'start').strip().lower()
    if a == 'middle':
        lx, rx = gx - width / 2.0, gx + width / 2.0
    elif a == 'end':
        lx, rx = gx - width, gx
    else:
        lx, rx = gx, gx + width
    return (lx, gy - fs * 0.9, rx, gy + fs * 0.3)


def _check_markers(root):
    violations = []
    marker_ids = set()
    refs = []
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        local = _local_name(el.tag)
        if local == 'marker':
            mid = (el.attrib.get('id') or '').strip()
            valid = True
            for dim_attr in ('markerWidth', 'markerHeight'):
                if dim_attr in el.attrib:
                    dv = _parse_float(el.attrib.get(dim_attr))
                    if dv is None or dv <= 0:
                        violations.append(
                            f'marker: <marker id="{mid}"> has invalid {dim_attr}={el.attrib.get(dim_attr)!r}'
                        )
                        valid = False
            if mid and valid:
                marker_ids.add(mid)
        for mattr in ('marker-end', 'marker-start', 'marker-mid'):
            mv = el.attrib.get(mattr)
            if mv:
                mm = _MARKER_URL_RE.fullmatch(mv.strip())
                if mm:
                    refs.append((local, mattr, mm.group(1)))
    for local, mattr, mid in refs:
        if mid not in marker_ids:
            violations.append(f'marker: <{local}> {mattr}="url(#{mid})" references missing <marker>')
    return violations


def lint_svg_geometry(svg_bytes_or_str):
    """Run high-signal geometric checks inspired by bybit-exchange/svg-diagram.

    Checks marker resolution, text-vs-text / text-vs-connector overlap, and
    open connectors passing through non-endpoint <rect> boxes. Works on both
    full Honeycomb SVGs and inline WebKit runtime <svg> fragments.
    """
    if isinstance(svg_bytes_or_str, (bytes, bytearray)):
        try:
            svg_str = svg_bytes_or_str.decode('utf-8')
        except UnicodeDecodeError as exc:
            return [f'xml: invalid UTF-8 bytes ({exc})']
    elif isinstance(svg_bytes_or_str, str):
        svg_str = svg_bytes_or_str
    else:
        return [f'xml: expected str or bytes, got {type(svg_bytes_or_str).__name__}']

    bad_char = _ILLEGAL_XML_CHARS_RE.search(svg_str)
    if bad_char:
        return [f'xml: illegal XML 1.0 character U+{ord(bad_char.group(0)):04X} at offset {bad_char.start()}']
    try:
        root = ET.fromstring(svg_str)
    except ET.ParseError as exc:
        return [f'xml: parse error: {exc}']

    violations = _check_markers(root)

    vb_w = _parse_float(root.attrib.get('width'))
    vb_h = _parse_float(root.attrib.get('height'))
    vb_raw = root.attrib.get('viewBox')
    if vb_raw:
        parts = vb_raw.replace(',', ' ').split()
        if len(parts) == 4:
            nums = [_parse_float(p) for p in parts]
            if all(n is not None for n in nums):
                vb_w, vb_h = nums[2], nums[3]

    texts = []       # (bbox, snippet)
    connectors = []  # (x1, y1, x2, y2, tag)
    rects = []       # (x0, y0, x1, y1)

    def _walk_geom(el, tf, inherited_fs, inherited_ff, inherited_fill, inherited_stroke):
        if not isinstance(el.tag, str):
            return
        local = _local_name(el.tag)
        if local.lower() in _SKIP_GEOM_TAGS:
            return
        op = _parse_float(el.attrib.get('opacity'))
        if op is not None and op <= 0:
            return

        cur_tf = _compose_ts(tf, _parse_affine_ts(el.attrib.get('transform')))
        tx, ty, sx, sy = cur_tf
        cur_fs = inherited_fs
        if 'font-size' in el.attrib:
            fs_p = _parse_float(el.attrib.get('font-size'))
            if fs_p is not None:
                cur_fs = fs_p
        cur_ff = el.attrib.get('font-family', inherited_ff)
        cur_fill = el.attrib.get('fill', inherited_fill)
        cur_stroke = el.attrib.get('stroke', inherited_stroke)

        if local == 'text':
            x_num = _parse_float(el.attrib.get('x', '0')) or 0.0
            y_num = _parse_float(el.attrib.get('y', '0')) or 0.0
            eff_fs = (cur_fs if cur_fs is not None else 11.0) * abs(sy)
            anchor = el.attrib.get('text-anchor') or 'start'
            tspans = [c for c in el if isinstance(c.tag, str) and _local_name(c.tag) == 'tspan']
            has_pos_tspan = any(
                ('x' in c.attrib or 'y' in c.attrib or 'dy' in c.attrib) for c in tspans
            )
            if has_pos_tspan:
                cur_tx, cur_ty = x_num, y_num
                if (el.text or '').strip():
                    txt = el.text.strip()
                    texts.append((_text_bbox(tx + cur_tx * sx, ty + cur_ty * sy, txt, eff_fs, cur_ff, anchor), txt[:24]))
                for child in el:
                    if not isinstance(child.tag, str) or _local_name(child.tag) != 'tspan':
                        continue
                    cx = _parse_float(child.attrib.get('x'))
                    cy = _parse_float(child.attrib.get('y'))
                    cdx = _parse_float(child.attrib.get('dx')) or 0.0
                    cdy = _parse_float(child.attrib.get('dy')) or 0.0
                    cur_tx = (cx if cx is not None else cur_tx) + cdx
                    cur_ty = (cy if cy is not None else cur_ty) + cdy
                    ctxt = ''.join(child.itertext()).strip()
                    if ctxt:
                        cfs = cur_fs if cur_fs is not None else 11.0
                        if 'font-size' in child.attrib:
                            cfs_p = _parse_float(child.attrib.get('font-size'))
                            if cfs_p is not None:
                                cfs = cfs_p
                        cff = child.attrib.get('font-family', cur_ff)
                        canchor = child.attrib.get('text-anchor', anchor)
                        texts.append((_text_bbox(tx + cur_tx * sx, ty + cur_ty * sy, ctxt, cfs * abs(sy), cff, canchor), ctxt[:24]))
            else:
                txt = ''.join(el.itertext()).strip()
                if txt:
                    texts.append((_text_bbox(tx + x_num * sx, ty + y_num * sy, txt, eff_fs, cur_ff, anchor), txt[:24]))
            return

        if local == 'rect':
            rx_ = _parse_float(el.attrib.get('x', '0'))
            ry_ = _parse_float(el.attrib.get('y', '0'))
            rw = _parse_float(el.attrib.get('width'))
            rh = _parse_float(el.attrib.get('height'))
            fill_l = (cur_fill or '').strip().lower()
            stroke_l = (cur_stroke or '').strip().lower()
            fop = _parse_float(el.attrib.get('fill-opacity'))
            sop = _parse_float(el.attrib.get('stroke-opacity'))
            fill_inv = (fill_l in ('none', 'transparent')) or (fop is not None and fop <= 0)
            stroke_inv = (not stroke_l or stroke_l in ('none', 'transparent')) or (sop is not None and sop <= 0)
            if None not in (rx_, ry_, rw, rh) and rw > 0 and rh > 0 and not (fill_inv and stroke_inv):
                gx0, gy0 = tx + rx_ * sx, ty + ry_ * sy
                gx1, gy1 = tx + (rx_ + rw) * sx, ty + (ry_ + rh) * sy
                bx0, bx1 = min(gx0, gx1), max(gx0, gx1)
                by0, by1 = min(gy0, gy1), max(gy0, gy1)
                is_bg = (
                    vb_w is not None and vb_h is not None
                    and (bx1 - bx0) >= 0.85 * vb_w
                    and (by1 - by0) >= 0.85 * vb_h
                )
                if not is_bg:
                    rects.append((bx0, by0, bx1, by1))

        elif local == 'line':
            stroke_l = (cur_stroke or '').strip().lower()
            if stroke_l and stroke_l not in ('none', 'transparent'):
                x1 = _parse_float(el.attrib.get('x1', '0'))
                y1 = _parse_float(el.attrib.get('y1', '0'))
                x2 = _parse_float(el.attrib.get('x2', '0'))
                y2 = _parse_float(el.attrib.get('y2', '0'))
                if None not in (x1, y1, x2, y2):
                    connectors.append((tx + x1 * sx, ty + y1 * sy, tx + x2 * sx, ty + y2 * sy, 'line'))

        elif local == 'polyline':
            stroke_l = (cur_stroke or '').strip().lower()
            if stroke_l and stroke_l not in ('none', 'transparent') and _is_non_filled(el, cur_fill):
                nums = re.findall(_NUM_PAT, el.attrib.get('points', ''))
                if len(nums) >= 4 and len(nums) % 2 == 0:
                    pts = [(tx + float(nums[i]) * sx, ty + float(nums[i + 1]) * sy) for i in range(0, len(nums), 2)]
                    for i in range(len(pts) - 1):
                        connectors.append((pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], 'polyline'))

        elif local == 'path':
            stroke_l = (cur_stroke or '').strip().lower()
            if stroke_l and stroke_l not in ('none', 'transparent') and _is_non_filled(el, cur_fill):
                for seg in _parse_path_segments(el.attrib.get('d', ''), cur_tf):
                    connectors.append((*seg, 'path'))

        for child in el:
            _walk_geom(child, cur_tf, cur_fs, cur_ff, cur_fill, cur_stroke)

    _walk_geom(root, (0.0, 0.0, 1.0, 1.0), None, None, None, None)

    # Text-vs-text overlap (tangency epsilon prevents false positives on stacked lines)
    for i in range(len(texts)):
        a, atxt = texts[i]
        for j in range(i + 1, len(texts)):
            b, btxt = texts[j]
            ox = min(a[2], b[2]) - max(a[0], b[0])
            oy = min(a[3], b[3]) - max(a[1], b[1])
            if ox > 2.0 and oy > 2.0:
                violations.append(
                    f'overlap: text-text {atxt!r} overlaps {btxt!r} ({ox:.1f}x{oy:.1f}px)'
                )

    # Text-vs-connector overlap (ignore arrowhead-sized segments < 12px)
    for x1, y1, x2, y2, tag in connectors:
        if math.hypot(x2 - x1, y2 - y1) < 12.0:
            continue
        for (bx0, by0, bx1, by1), snippet in texts:
            ix0, ix1 = bx0 + 0.5, bx1 - 0.5
            iy0, iy1 = by0 + 1.0, by1 - 1.0
            if ix1 <= ix0 or iy1 <= iy0:
                continue
            if _seg_intersects_rect(x1, y1, x2, y2, ix0, iy0, ix1, iy1):
                violations.append(
                    f'overlap: text-connector <{tag}> crosses {snippet!r}'
                )

    # Text-over-box-border (straddling a non-background rect edge)
    for (tx0, ty0, tx1, ty1), snippet in texts:
        for bx0, by0, bx1, by1 in rects:
            ox = min(tx1, bx1) - max(tx0, bx0)
            oy = min(ty1, by1) - max(ty0, by0)
            out_x = max(bx0 - tx0, tx1 - bx1, 0.0)
            out_y = max(by0 - ty0, ty1 - by1, 0.0)
            if ox > 4.0 and oy > 4.0 and (out_x > 6.0 or out_y > 6.0):
                violations.append(
                    f'overlap: text-box-border {snippet!r} straddles rect '
                    f'[{bx0:.0f}..{bx1:.0f}, {by0:.0f}..{by1:.0f}]'
                )

    # Connector-through-non-endpoint-box
    for x1, y1, x2, y2, tag in connectors:
        length = math.hypot(x2 - x1, y2 - y1)
        if length < 18.0:
            continue
        ux, uy = (x2 - x1) / length, (y2 - y1) / length
        tx1, ty1 = x1 + ux * 6.0, y1 + uy * 6.0
        tx2, ty2 = x2 - ux * 6.0, y2 - uy * 6.0
        for bx0, by0, bx1, by1 in rects:
            if (bx1 - bx0) <= 4.0 or (by1 - by0) <= 4.0:
                continue
            near_start = (bx0 - 14.0 <= x1 <= bx1 + 14.0) and (by0 - 14.0 <= y1 <= by1 + 14.0)
            near_end = (bx0 - 14.0 <= x2 <= bx1 + 14.0) and (by0 - 14.0 <= y2 <= by1 + 14.0)
            if near_start or near_end:
                continue
            if _seg_intersects_rect(tx1, ty1, tx2, ty2, bx0 + 2.0, by0 + 2.0, bx1 - 2.0, by1 - 2.0):
                violations.append(
                    f'connector: line-through-box <{tag}> ({x1:.0f},{y1:.0f})->({x2:.0f},{y2:.0f}) '
                    f'crosses rect [{bx0:.0f}..{bx1:.0f}, {by0:.0f}..{by1:.0f}]'
                )

    return violations


def lint_svg(svg_bytes_or_str, *, check_geometry=False):
    """Validate an SVG document against structural, accessibility, security, marker, and layout rules.

    Pass ``check_geometry=True`` to also include overlap and connector-through-box checks.
    Returns a list of violation strings (empty list means PASS).
    """
    violations = []

    if isinstance(svg_bytes_or_str, (bytes, bytearray)):
        try:
            svg_str = svg_bytes_or_str.decode('utf-8')
        except UnicodeDecodeError as exc:
            return [f'xml: invalid UTF-8 bytes ({exc})']
    elif isinstance(svg_bytes_or_str, str):
        svg_str = svg_bytes_or_str
    else:
        return [f'xml: expected str or bytes, got {type(svg_bytes_or_str).__name__}']

    # 1. Valid XML (pre-scan illegal XML 1.0 chars for an actionable message)
    bad_char = _ILLEGAL_XML_CHARS_RE.search(svg_str)
    if bad_char:
        return [f'xml: illegal XML 1.0 character U+{ord(bad_char.group(0)):04X} at offset {bad_char.start()}']
    try:
        root = ET.fromstring(svg_str)
    except ET.ParseError as exc:
        return [f'xml: parse error: {exc}']

    # 2. Root <svg> with xmlns, numeric width/height matching viewBox (0 0 W H)
    root_local = _local_name(root.tag)
    if root_local != 'svg':
        violations.append(f'root: expected <svg>, found <{root_local}>')
    elif root.tag != _SVG_ROOT_TAG:
        violations.append('root: missing xmlns="http://www.w3.org/2000/svg"')

    w_val = _parse_float(root.attrib.get('width'))
    h_val = _parse_float(root.attrib.get('height'))
    if w_val is None or w_val <= 0:
        violations.append(f'root: missing or invalid numeric width ({root.attrib.get("width")!r})')
    if h_val is None or h_val <= 0:
        violations.append(f'root: missing or invalid numeric height ({root.attrib.get("height")!r})')

    vb_raw = root.attrib.get('viewBox')
    vb_w = w_val
    vb_h = h_val
    vb_x = 0.0
    vb_y = 0.0
    if not vb_raw:
        violations.append('root: missing viewBox attribute')
    else:
        vb_parts = vb_raw.replace(',', ' ').split()
        if len(vb_parts) != 4:
            violations.append(f'root: malformed viewBox ({vb_raw!r})')
        else:
            nums = [_parse_float(p) for p in vb_parts]
            if any(n is None for n in nums):
                violations.append(f'root: non-numeric viewBox ({vb_raw!r})')
            else:
                vb_x, vb_y, vb_w, vb_h = nums
                if abs(vb_x) > 1e-3 or abs(vb_y) > 1e-3:
                    violations.append(f'root: viewBox origin should be 0 0, got {vb_x} {vb_y}')
                if w_val is not None and abs(vb_w - w_val) > 1e-3:
                    violations.append(f'root: width ({w_val}) does not match viewBox width ({vb_w})')
                if h_val is not None and abs(vb_h - h_val) > 1e-3:
                    violations.append(f'root: height ({h_val}) does not match viewBox height ({vb_h})')

    # 3. Accessibility: role="img", aria-labelledby, <title id="title">, <desc id="desc">
    if root.attrib.get('role') != 'img':
        violations.append(f'a11y: root <svg> missing role="img" (got {root.attrib.get("role")!r})')
    aria_lb = (root.attrib.get('aria-labelledby') or '').strip()
    if not aria_lb:
        violations.append('a11y: root <svg> missing aria-labelledby')

    has_title_id = False
    has_desc_id = False
    ids_seen = {}
    aria_tokens = aria_lb.split() if aria_lb else []

    def _in_bounds(lx, ly, rx, ry, label, snippet=''):
        if vb_w is None or vb_h is None:
            return
        if lx < vb_x - 2.0 or rx > vb_x + vb_w + 2.0 or ly < vb_y - 2.0 or ry > vb_y + vb_h + 2.0:
            extra = f' ({snippet!r})' if snippet else ''
            violations.append(
                f'bounds: {label} [{lx:.1f}..{rx:.1f}, {ly:.1f}..{ry:.1f}] outside viewBox '
                f'[0..{vb_w:.0f}, 0..{vb_h:.0f}]{extra}'
            )

    def _check_text_bounds(el, gx, gy, cur_fs, cur_ff):
        txt = ''.join(el.itertext()).strip()
        fs = cur_fs if cur_fs is not None else 10.0
        ff = (el.attrib.get('font-family') or cur_ff or '').lower()
        factor = 0.62 if 'mono' in ff else 0.56
        width = len(txt) * fs * factor
        anchor = (el.attrib.get('text-anchor') or 'start').strip().lower()
        if anchor == 'middle':
            lx, rx = gx - width / 2.0, gx + width / 2.0
        elif anchor == 'end':
            lx, rx = gx - width, gx
        else:
            lx, rx = gx, gx + width
        _in_bounds(lx, gy - fs * 0.9, rx, gy + fs * 0.3,
                   f'<text> ({gx:.1f}, {gy:.1f})', txt[:24])

    # Tree traversal tracking cumulative translate(tx, ty) and inherited font-size/family
    def _walk(el, tx, ty, inherited_fs, inherited_ff):
        nonlocal has_title_id, has_desc_id
        if not isinstance(el.tag, str):
            return
        local = _local_name(el.tag)
        local_lower = local.lower()

        # Track accessibility nodes
        if local_lower == 'title' and el.attrib.get('id') == 'title':
            if (el.text or '').strip():
                has_title_id = True
        elif local_lower == 'desc' and el.attrib.get('id') == 'desc':
            if (el.text or '').strip():
                has_desc_id = True

        # 4. Security: strict SVG element/attribute allowlist plus explicit URI/style/id checks.
        if el.tag != f'{{{_SVG_NS}}}{local}' or local not in _SAFE_TAGS or local_lower in _FORBIDDEN_ELEMENTS:
            violations.append(f'security: forbidden <{local}> element')

        el_id = el.attrib.get('id')
        if el_id:
            if el_id in ids_seen:
                violations.append(f'a11y: duplicate id {el_id!r} on <{local}>')
            ids_seen[el_id] = (el.text or '').strip() or ''.join(el.itertext()).strip()

        for attr_k, attr_v in el.attrib.items():
            ak_local = _local_name(attr_k)
            if _EVENT_ATTR_RE.match(ak_local):
                violations.append(f'security: forbidden event handler attribute {ak_local!r} on <{local}>')
            elif _JS_URI_RE.search(attr_v):
                violations.append(f'security: forbidden javascript: URI in {ak_local!r} on <{local}>')
            elif ak_local in ('href', 'src') and attr_v.strip() and not attr_v.strip().startswith('#'):
                violations.append(
                    f'security: external/non-local reference {ak_local}={attr_v.strip()[:60]!r} on <{local}>'
                )
            elif ak_local == 'style' and _IMPORT_RE.search(attr_v):
                violations.append(f'security: @import in style attribute on <{local}>')
            elif ak_local == 'style' and any(
                (t := um.group(1).strip().strip('"\'').strip()) and not t.startswith('#')
                for um in _URL_RE.finditer(attr_v)
            ):
                violations.append(f'security: external url() in style on <{local}>')
            elif (attr_k != ak_local
                    or (ak_local not in _SAFE_ATTRS and not _SAFE_DATA.fullmatch(ak_local))
                    or (ak_local == 'href' and not _FRAGMENT.fullmatch(attr_v))
                    or (ak_local in ('marker-end', 'marker-start', 'marker-mid') and not _LOCAL_URL.fullmatch(attr_v))
                    or (ak_local in ('fill', 'stroke') and not _PAINT.fullmatch(attr_v))
                    or (ak_local == 'style' and not all(
                        _SAFE_STYLE.fullmatch(part) for part in attr_v.split(';')))):
                violations.append(f'security: forbidden attribute {ak_local!r} on <{local}>')

            # 5. No NaN, None, inf in numeric attributes, geom attrs, style, or data-*
            if ak_local in _NUMERIC_ATTRS or ak_local in _GEOM_ATTRS or ak_local == 'style' or ak_local.startswith('data-'):
                if _BAD_NUM_RE.search(attr_v):
                    violations.append(f'numeric: invalid token in <{local} {ak_local}="{attr_v}">')

        if local_lower == 'style':
            css = ''.join(el.itertext())
            if _IMPORT_RE.search(css):
                violations.append('security: @import inside <style>')
            for um in _URL_RE.finditer(css):
                target = um.group(1).strip().strip('"\'').strip()
                if target and not target.startswith('#'):
                    violations.append(f'security: external url({target[:60]!r}) inside <style>')

        op = _parse_float(el.attrib.get('opacity'))
        if op is not None and op <= 0 and local_lower not in ('rect',):
            violations.append(f'invisible: zero-opacity <{local}>')

        dx_t, dy_t = _parse_translate(el.attrib.get('transform'))
        cur_tx = tx + dx_t
        cur_ty = ty + dy_t

        cur_fs = inherited_fs
        if 'font-size' in el.attrib:
            fs_parsed = _parse_float(el.attrib.get('font-size'))
            if fs_parsed is not None:
                cur_fs = fs_parsed
        cur_ff = el.attrib.get('font-family', inherited_ff)

        # 6. All <text> coordinates and estimated extents within viewBox bounds
        # 8. Readable font-size floor (>= 8.5px micro badges/ticks, >= 10px prose)
        if local_lower == 'text':
            x_raw = el.attrib.get('x', '0')
            y_raw = el.attrib.get('y', '0')
            x_num = _parse_float(x_raw)
            y_num = _parse_float(y_raw)
            if x_num is None or y_num is None:
                violations.append(f'text: non-numeric coordinates x={x_raw!r} y={y_raw!r}')
            else:
                _check_text_bounds(el, cur_tx + x_num, cur_ty + y_num, cur_fs, cur_ff)

            txt_content = ''.join(el.itertext()).strip()
            if not txt_content:
                violations.append(f'text: empty <text> element on <{local}>')
            if cur_fs is not None:
                if cur_fs < 8.5:
                    violations.append(f'font: <text> font-size {cur_fs}px < 8.5px floor ({txt_content[:24]!r})')
                elif cur_fs < 10.0 and _is_prose_text(el, txt_content):
                    violations.append(f'font: prose <text> font-size {cur_fs}px < 10px floor ({txt_content[:28]!r})')

        elif local_lower == 'tspan':
            x_num = _parse_float(el.attrib.get('x'))
            y_num = _parse_float(el.attrib.get('y'))
            if x_num is not None or y_num is not None:
                gx = cur_tx + (x_num if x_num is not None else 0.0)
                gy = cur_ty + (y_num if y_num is not None else 0.0)
                _check_text_bounds(el, gx, gy, cur_fs, cur_ff)

        # 7. No degenerate zero-opacity/invisible or negative-dimension <rect>
        if local_lower == 'rect':
            rx_ = _parse_float(el.attrib.get('x', '0'))
            ry_ = _parse_float(el.attrib.get('y', '0'))
            rw = _parse_float(el.attrib.get('width'))
            rh = _parse_float(el.attrib.get('height'))
            if rw is None or rw <= 0:
                violations.append(f'rect: non-positive or missing width ({el.attrib.get("width")!r})')
            if rh is None or rh <= 0:
                violations.append(f'rect: non-positive or missing height ({el.attrib.get("height")!r})')
            if rx_ is not None and ry_ is not None and rw is not None and rh is not None and rw > 0 and rh > 0:
                _in_bounds(cur_tx + rx_, cur_ty + ry_, cur_tx + rx_ + rw, cur_ty + ry_ + rh, '<rect>')

            if op is not None and op <= 0:
                violations.append('rect: degenerate zero-opacity <rect>')

            fill = (el.attrib.get('fill') or '').strip().lower()
            stroke = (el.attrib.get('stroke') or '').strip().lower()
            fop = _parse_float(el.attrib.get('fill-opacity'))
            sop = _parse_float(el.attrib.get('stroke-opacity'))

            fill_invisible = (fill in ('none', 'transparent')) or (fop is not None and fop <= 0)
            stroke_invisible = (not stroke or stroke in ('none', 'transparent')) or (sop is not None and sop <= 0)
            if fill_invisible and stroke_invisible:
                violations.append('rect: invisible <rect> (both fill and stroke transparent/none)')

        elif local_lower in ('circle', 'ellipse'):
            cx = _parse_float(el.attrib.get('cx', '0'))
            cy = _parse_float(el.attrib.get('cy', '0'))
            rx_v = _parse_float(el.attrib.get('r' if local_lower == 'circle' else 'rx'))
            ry_v = _parse_float(el.attrib.get('r' if local_lower == 'circle' else 'ry'))
            if None not in (cx, cy, rx_v, ry_v):
                _in_bounds(cur_tx + cx - abs(rx_v), cur_ty + cy - abs(ry_v),
                           cur_tx + cx + abs(rx_v), cur_ty + cy + abs(ry_v), f'<{local}>')

        elif local_lower == 'polygon':
            nums = re.findall(_NUM_PAT, el.attrib.get('points', ''))
            if len(nums) >= 4 and len(nums) % 2 == 0:
                xs = [cur_tx + float(nums[i]) for i in range(0, len(nums), 2)]
                ys = [cur_ty + float(nums[i]) for i in range(1, len(nums), 2)]
                _in_bounds(min(xs), min(ys), max(xs), max(ys), '<polygon>')

        elif local_lower == 'line':
            x1 = _parse_float(el.attrib.get('x1', '0'))
            y1 = _parse_float(el.attrib.get('y1', '0'))
            x2 = _parse_float(el.attrib.get('x2', '0'))
            y2 = _parse_float(el.attrib.get('y2', '0'))
            if None not in (x1, y1, x2, y2):
                _in_bounds(cur_tx + min(x1, x2), cur_ty + min(y1, y2),
                           cur_tx + max(x1, x2), cur_ty + max(y1, y2), '<line>')

        for child in el:
            _walk(child, cur_tx, cur_ty, cur_fs, cur_ff)

    _walk(root, 0.0, 0.0, None, None)

    if not has_title_id:
        violations.append('a11y: missing non-empty <title id="title">')
    if not has_desc_id:
        violations.append('a11y: missing non-empty <desc id="desc">')
    for tok in aria_tokens:
        if tok not in ids_seen:
            violations.append(f'a11y: aria-labelledby token {tok!r} does not resolve to an element id')
        elif not ids_seen[tok]:
            violations.append(f'a11y: aria-labelledby token {tok!r} resolves to an empty element')

    marker_violations = _check_markers(root)
    violations.extend(marker_violations)
    if check_geometry:
        seen = set(violations)
        for gv in lint_svg_geometry(svg_str):
            if gv not in seen:
                violations.append(gv)
                seen.add(gv)

    return violations
