"""Generate a standalone visual HTML gallery from benchmark results."""
import html
import json
from pathlib import Path
import sys

from render import svg_for, svg_with_label_prefix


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
                svg_html = svg_with_label_prefix(svg_html, f'bench-{i}')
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
        meta = str(r.get('meta') or {})
        cue = ''
        if isinstance(r.get('why_here'), str) and r['why_here'].strip():
            cue = r['why_here'].strip()[:60]
        elif isinstance(r.get('subtitle'), str) and r['subtitle'].strip():
            cue = r['subtitle'].strip()
        else:
            items = r.get('items')
            if isinstance(items, (list, tuple)):
                for it in items:
                    if isinstance(it, (list, tuple)) and len(it) >= 2 and str(it[1]).strip():
                        cue = str(it[1]).strip()
                        break
                    if isinstance(it, dict) and str(it.get('body', '')).strip():
                        cue = str(it['body']).strip()
                        break
        if not cue:
            cue = check or str(r.get('error', ''))
        if len(cue) > 96:
            cue = cue[:93].rstrip() + '…'
        cue_html = f'<p class="cue">{html.escape(cue)}</p>' if cue else ''
        cards.append(
            f'<article class="card" data-kind="{html.escape(kind)}">'
            f'<header><span class="idx">FIG. {i+1:02d}</span> '
            f'<span class="pill {badge_cls}">{html.escape(kind)}</span>'
            f'<span class="meta">{html.escape(term)}</span></header>'
            f'{cue_html}'
            f'{visual}'
            f'<details class="bench-data"><summary>Benchmark data</summary>'
            f'<div class="bench-data-body"><strong>Check:</strong> {html.escape(check)}'
            f'<span class="timings">{secs:.3f}s · repeat {rep:.4f}ms{svg_meta} · {html.escape(model)}</span>'
            f'<span class="match {badge_cls}">{"Layout match" if match else "Layout differs"}</span></div></details>'
            f'</article>'
        )

    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Honeycomb SVG Gallery ({diagram_count} Diagrams / {len(rows)} Cases)</title>
<style>
  :root {{ color-scheme: light; }}
  body {{ font-family: system-ui, -apple-system, sans-serif; background: #F6F4EF; color: #14130F; margin: 0; padding: 28px; }}
  h1 {{ margin: 0 0 6px; font-size: 24px; letter-spacing: -0.02em; }}
  .sub {{ color: #4A473F; margin-bottom: 24px; font-size: 14px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(456px, 1fr)); gap: 20px; }}
  .card {{ background: #FBF9F4; border: 1px solid #DDD9CF; border-radius: 14px; padding: 12px; display: flex; flex-direction: column; gap: 10px; box-shadow: 0 1px 2px rgba(20,19,15,.06), 0 6px 16px -6px rgba(20,19,15,.12); }}
  .card header {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-size: 12px; }}
  .idx {{ color: #6B6A64; font-family: ui-monospace, monospace; font-size: 10px; letter-spacing: .08em; }}
  .pill {{ padding: 2px 8px; border-radius: 999px; font-weight: 600; font-size: 11px; }}
  .pill.ok {{ background: #EDF7F2; color: #104E34; }}
  .pill.warn {{ background: #FDF5E9; color: #854D09; }}
  .meta {{ color: #4A473F; margin-left: auto; font-size: 12px; }}
  .cue {{ margin: -4px 0 0; font-size: 13px; color: #4A473F; line-height: 1.45; }}
  .svg-wrap {{ background: #F6F4EF; border-radius: 8px; padding: 6px; display: flex; justify-content: center; }}
  .svg-wrap svg {{ max-width: 100%; height: auto; display: block; }}
  .text-card {{ background: #F6F4EF; color: #14130F; border-radius: 8px; padding: 16px; }}
  .text-term {{ font-weight: 700; font-size: 16px; margin-bottom: 6px; text-transform: capitalize; }}
  .text-card p {{ margin: 0; font-size: 14px; line-height: 1.45; color: #4A473F; }}
  .bench-data {{ border-top: 1px solid #E2DED4; padding-top: 8px; font-size: 12px; color: #4A473F; }}
  .bench-data summary {{ cursor: pointer; font-family: ui-monospace, monospace; font-size: 10px; letter-spacing: .08em; text-transform: uppercase; color: #6B6A64; }}
  .bench-data-body {{ display: flex; flex-direction: column; gap: 4px; padding-top: 8px; }}
  .bench-data strong {{ color: #14130F; }}
  .timings {{ font-family: ui-monospace, monospace; font-size: 11px; color: #6B6A64; }}
  .match {{ align-self: flex-start; padding: 1px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; }}
  .match.ok {{ background: #EDF7F2; color: #104E34; }}
  .match.warn {{ background: #FDF5E9; color: #854D09; }}
</style>
</head>
<body>
<h1>Honeycomb — Benchmark SVG Gallery</h1>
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
