"""Zero-dependency stdlib SVG quality gate inspired by bybit-exchange/svg-diagram.

Provides ``lint_svg(svg_bytes_or_str) -> list[str]`` returning a list of
human-readable violation strings (empty list == PASS).
"""

import math
import re
import xml.etree.ElementTree as ET

_SVG_NS = 'http://www.w3.org/2000/svg'
_SVG_ROOT_TAG = f'{{{_SVG_NS}}}svg'

_BAD_NUM_RE = re.compile(r'(?<![A-Za-z_])(?:NaN|None|Infinity|-?inf)(?![A-Za-z_])', re.IGNORECASE)
_TRANSLATE_RE = re.compile(r'translate\(\s*([+-]?(?:\d+\.?\d*|\.\d+))(?:\s*[,\s]\s*([+-]?(?:\d+\.?\d*|\.\d+)))?\s*\)')
_SAFE_TAGS = frozenset('svg g path rect circle ellipse polygon polyline line text tspan title desc defs use'.split())
_SAFE_ATTRS = frozenset('id class role aria-labelledby viewBox width height x y x1 y1 x2 y2 cx cy r rx ry d points transform fill fill-opacity stroke stroke-opacity stroke-width stroke-dasharray stroke-linecap stroke-linejoin opacity font-family font-size font-weight letter-spacing text-anchor dx dy href style color'.split())
_SAFE_DATA = re.compile(r'data-[a-z][a-z0-9-]*')
_FRAGMENT = re.compile(r'#[\w.-]+', re.ASCII)
_PAINT = re.compile(r'(?:[a-zA-Z]+|#[a-fA-F0-9]{3,8}|url\(#[\w.-]+\))', re.ASCII)
_SAFE_STYLE = re.compile(
    r'(?:transform-box:fill-box|transform-origin:(?:center|left center|0 0)|'
    r'transform:(?:rotate\(-?\d+(?:\.\d+)?deg\)|scaleX\(\d+(?:\.\d+)?\)))'
)

_NUMERIC_ATTRS = frozenset({
    'x', 'y', 'x1', 'y1', 'x2', 'y2', 'cx', 'cy', 'r', 'rx', 'ry',
    'width', 'height', 'stroke-width', 'font-size', 'opacity',
    'fill-opacity', 'stroke-opacity', 'dx', 'dy',
})
_GEOM_ATTRS = frozenset({'d', 'points', 'transform', 'viewBox'})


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


def lint_svg(svg_bytes_or_str):
    """Validate an SVG document against 8 structural, accessibility, security, and layout rules.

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

    # 1. Valid XML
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

    # Tree traversal tracking cumulative translate(tx, ty) and inherited font-size
    def _walk(el, tx, ty, inherited_fs):
        nonlocal has_title_id, has_desc_id
        local = _local_name(el.tag)
        local_lower = local.lower()

        # Track accessibility nodes
        if local_lower == 'title' and el.attrib.get('id') == 'title':
            if (el.text or '').strip():
                has_title_id = True
        elif local_lower == 'desc' and el.attrib.get('id') == 'desc':
            if (el.text or '').strip():
                has_desc_id = True

        if el.tag != f'{{{_SVG_NS}}}{local}' or local not in _SAFE_TAGS:
            violations.append(f'security: forbidden <{local}> element')

        for attr_k, attr_v in el.attrib.items():
            ak_local = _local_name(attr_k)
            if (attr_k != ak_local
                    or (ak_local not in _SAFE_ATTRS and not _SAFE_DATA.fullmatch(ak_local))
                    or (ak_local == 'href' and not _FRAGMENT.fullmatch(attr_v))
                    or (ak_local in ('fill', 'stroke') and not _PAINT.fullmatch(attr_v))
                    or (ak_local == 'style' and not all(
                        _SAFE_STYLE.fullmatch(part) for part in attr_v.split(';')))):
                violations.append(f'security: forbidden attribute {ak_local!r} on <{local}>')

            # 5. No NaN, None, inf in numeric attributes or path d / geom attrs
            if ak_local in _NUMERIC_ATTRS or ak_local in _GEOM_ATTRS:
                if _BAD_NUM_RE.search(attr_v):
                    violations.append(f'numeric: invalid token in <{local} {ak_local}="{attr_v}">')

        dx_t, dy_t = _parse_translate(el.attrib.get('transform'))
        cur_tx = tx + dx_t
        cur_ty = ty + dy_t

        cur_fs = inherited_fs
        if 'font-size' in el.attrib:
            fs_parsed = _parse_float(el.attrib.get('font-size'))
            if fs_parsed is not None:
                cur_fs = fs_parsed

        # 6. All <text> x/y coordinates within viewBox bounds (tolerance 2px)
        # 8. Readable font-size floor (>= 8.5px micro badges/ticks, >= 10px prose)
        if local_lower == 'text':
            x_raw = el.attrib.get('x', '0')
            y_raw = el.attrib.get('y', '0')
            x_num = _parse_float(x_raw)
            y_num = _parse_float(y_raw)
            if x_num is None or y_num is None:
                violations.append(f'text: non-numeric coordinates x={x_raw!r} y={y_raw!r}')
            elif vb_w is not None and vb_h is not None:
                gx = cur_tx + x_num
                gy = cur_ty + y_num
                if gx < vb_x - 2.0 or gx > vb_x + vb_w + 2.0 or gy < vb_y - 2.0 or gy > vb_y + vb_h + 2.0:
                    snippet = ''.join(el.itertext()).strip()[:24]
                    violations.append(
                        f'bounds: <text> ({gx:.1f}, {gy:.1f}) outside viewBox '
                        f'[0..{vb_w:.0f}, 0..{vb_h:.0f}] ({snippet!r})'
                    )

            txt_content = ''.join(el.itertext()).strip()
            if cur_fs is not None:
                if cur_fs < 8.5:
                    violations.append(f'font: <text> font-size {cur_fs}px < 8.5px floor ({txt_content[:24]!r})')
                elif cur_fs < 10.0 and _is_prose_text(el, txt_content):
                    violations.append(f'font: prose <text> font-size {cur_fs}px < 10px floor ({txt_content[:28]!r})')

        # 7. No degenerate zero-opacity/invisible or negative-dimension <rect>
        if local_lower == 'rect':
            rw = _parse_float(el.attrib.get('width'))
            rh = _parse_float(el.attrib.get('height'))
            if rw is None or rw <= 0:
                violations.append(f'rect: non-positive or missing width ({el.attrib.get("width")!r})')
            if rh is None or rh <= 0:
                violations.append(f'rect: non-positive or missing height ({el.attrib.get("height")!r})')

            op = _parse_float(el.attrib.get('opacity'))
            if op is not None and op <= 0:
                violations.append('rect: degenerate zero-opacity <rect>')

            fill = (el.attrib.get('fill') or '').strip().lower()
            stroke = (el.attrib.get('stroke') or '').strip().lower()
            fop = _parse_float(el.attrib.get('fill-opacity'))
            sop = _parse_float(el.attrib.get('stroke-opacity'))

            fill_invisible = (fill == 'none') or (fop is not None and fop <= 0)
            stroke_invisible = (not stroke or stroke == 'none') or (sop is not None and sop <= 0)
            if fill_invisible and stroke_invisible:
                violations.append('rect: invisible <rect> (both fill and stroke transparent/none)')

        for child in el:
            _walk(child, cur_tx, cur_ty, cur_fs)

    _walk(root, 0.0, 0.0, None)

    if not has_title_id:
        violations.append('a11y: missing non-empty <title id="title">')
    if not has_desc_id:
        violations.append('a11y: missing non-empty <desc id="desc">')

    return violations
