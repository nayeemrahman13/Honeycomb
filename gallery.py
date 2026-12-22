"""Generate a standalone visual HTML gallery from benchmark results."""
import html
import json
from pathlib import Path
import sys

from render import svg_for, svg_with_label_prefix


def build_gallery(results_path, out_path):
    rows = json.loads(Path(results_path).read_text(encoding='utf-8'))
    if isinstance(rows, dict):
        rows = rows.get('full', [])
    cards = []
    diagram_count = 0
    for i, r in enumerate(rows):
        kind = r.get('kind', 'ERROR')
        term = r.get('term', '')
        want = r.get('want', '')
        check = r.get('check', '')
        secs = r.get('seconds', 0)
        rep = r.get('repeat_ms', 0)
        svg_us = r.get('svg_us')
        model = r.get('model', '')
        match = kind == want
        badge_cls = 'ok' if match else 'warn'
        if kind != 'TEXT' and 'items' in r:
            diagram_count += 1
            svg_html = svg_for(kind, term, r['items']).decode('utf-8')
            # Strip XML declaration for inline HTML5 embedding
            if svg_html.startswith('<?xml'):
                svg_html = svg_html.split('?>', 1)[1]
            svg_html = svg_with_label_prefix(svg_html, f'bench-{i}')
            visual = f'<div class="svg-wrap">{svg_html}</div>'
        else:
            body = r['items'][0][1] if r.get('items') else r.get('error', '')
            visual = f'<div class="text-card"><div class="text-term">{html.escape(term)}</div><p>{html.escape(body)}</p></div>'
        svg_meta = f' · SVG {svg_us:.1f} µs' if svg_us is not None else ''
        cards.append(
            f'<article class="card" data-kind="{html.escape(kind)}">'
            f'<header><span class="idx">#{i+1:02d}</span> '
            f'<span class="pill {badge_cls}">{html.escape(kind)} (want {html.escape(want)})</span>'
            f'<span class="meta">{secs:.3f}s · repeat {rep:.4f}ms{svg_meta} · {html.escape(model)}</span></header>'
            f'{visual}'
            f'<footer><strong>Check:</strong> {html.escape(check)}</footer>'
            f'</article>'
        )

    matches = sum(1 for r in rows if r.get('kind') == r.get('want'))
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
    dst = sys.argv[2] if len(sys.argv) > 2 else Path(__file__).with_name('benchmark-gallery.html')
    build_gallery(src, dst)
