"""Generate a standalone visual HTML gallery from benchmark results."""
import html
import json
from pathlib import Path
import sys

from render import svg_for


def _num(value, default=0.0):
    if isinstance(value, bool):
        return default
    try:
        f = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if f != f or f in (float('inf'), float('-inf')):
        return default
    return f


def _layout_match(row):
    """A row counts as a layout match only when it succeeded and has both kind and want."""
    if not isinstance(row, dict) or row.get('error'):
        return False
    kind = row.get('kind')
    want = row.get('want')
    if not isinstance(kind, str) or not isinstance(want, str):
        return False
    kind = kind.strip()
    want = want.strip()
    return bool(kind) and bool(want) and kind == want


def build_gallery(results_path, out_path):
    rows = json.loads(Path(results_path).read_text(encoding='utf-8'))
    if isinstance(rows, dict):
        rows = rows.get('full', [])
    if not isinstance(rows, list):
        rows = []
    rows = [r for r in rows if isinstance(r, dict)]
    cards = []
    diagram_count = 0
    matches = 0
    for i, r in enumerate(rows):
        kind = str(r.get('kind', 'ERROR'))
        term = str(r.get('term', ''))
        want = str(r.get('want', ''))
        check = str(r.get('check', ''))
        secs = _num(r.get('seconds', 0))
        rep = _num(r.get('repeat_ms', 0))
        svg_us = r.get('svg_us')
        svg_us_num = _num(svg_us, None) if svg_us is not None else None
        model = str(r.get('model', ''))
        rendered = False
        if not r.get('error') and kind != 'TEXT' and isinstance(r.get('items'), (list, tuple)) and r['items']:
            diagram_count += 1
            try:
                svg_html = svg_for(kind, term, r['items']).decode('utf-8', 'replace')
                # Strip XML declaration for inline HTML5 embedding
                if svg_html.startswith('<?xml'):
                    svg_html = svg_html.split('?>', 1)[1]
                visual = f'<div class="svg-wrap">{svg_html}</div>'
                rendered = True
            except Exception as exc:
                r = dict(r)
                r['error'] = f'render failed: {type(exc).__name__}: {exc}'
        match = _layout_match(r)
        if match:
            matches += 1
        badge_cls = 'ok' if match else 'warn'
        if not rendered:
            items = r.get('items')
            body = ''
            if isinstance(items, (list, tuple)) and items:
                first = items[0]
                if isinstance(first, (list, tuple)) and len(first) >= 2:
                    body = str(first[1])
                else:
                    body = str(first)
            if not body:
                body = str(r.get('error', ''))
            visual = f'<div class="text-card"><div class="text-term">{html.escape(term)}</div><p>{html.escape(body)}</p></div>'
        svg_meta = f' · SVG {svg_us_num:.1f} µs' if svg_us_num is not None else ''
        cards.append(
            f'<article class="card" data-kind="{html.escape(kind)}">'
            f'<header><span class="idx">#{i+1:02d}</span> '
            f'<span class="pill {badge_cls}">{html.escape(kind)} (want {html.escape(want)})</span>'
            f'<span class="meta">{secs:.3f}s · repeat {rep:.4f}ms{svg_meta} · {html.escape(model)}</span></header>'
            f'{visual}'
            f'<footer><strong>Check:</strong> {html.escape(check)}</footer>'
            f'</article>'
        )

    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Honeycomb SVG Gallery ({diagram_count} Diagrams / {len(rows)} Cases)</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 28px; }}
  h1 {{ margin: 0 0 6px; font-size: 24px; }}
  .sub {{ color: #94a3b8; margin-bottom: 24px; font-size: 14px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(456px, 1fr)); gap: 20px; }}
  .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 14px; padding: 14px; display: flex; flex-direction: column; gap: 10px; }}
  .card header {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-size: 12px; }}
  .idx {{ color: #94a3b8; font-weight: 700; }}
  .pill {{ padding: 2px 8px; border-radius: 999px; font-weight: 600; }}
  .pill.ok {{ background: #064e3b; color: #6ee7b7; }}
  .pill.warn {{ background: #78350f; color: #fde68a; }}
  .meta {{ color: #94a3b8; margin-left: auto; font-family: ui-monospace, monospace; font-size: 11px; }}
  .svg-wrap {{ background: #f8fafc; border-radius: 10px; padding: 6px; display: flex; justify-content: center; }}
  .svg-wrap svg {{ max-width: 100%; height: auto; display: block; }}
  .text-card {{ background: #f8fafc; color: #0f172a; border-radius: 10px; padding: 16px; }}
  .text-term {{ font-weight: 700; font-size: 16px; margin-bottom: 6px; text-transform: capitalize; }}
  .text-card p {{ margin: 0; font-size: 14px; line-height: 1.45; color: #334155; }}
  .card footer {{ font-size: 12px; color: #cbd5e1; border-top: 1px solid #334155; padding-top: 8px; }}
</style>
</head>
<body>
<h1>Honeycomb — Fireworks Nexus (<code>model="auto"</code>) SVG Gallery</h1>
<div class="sub">{len(rows)} cases · {diagram_count} rich diagrams · {matches}/{len(rows)} layout matches</div>
<div class="grid">
{''.join(cards)}
</div>
</body>
</html>"""
    Path(out_path).write_text(page, encoding='utf-8')


if __name__ == '__main__':
    src = sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name('new-results.json')
    dst = sys.argv[2] if len(sys.argv) > 2 else Path(__file__).with_name('gallery.html')
    build_gallery(src, dst)
