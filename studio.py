"""Emil Design-Eng Interactive SVG Studio generator for Honeycomb.

Pure Python stdlib. Reads `rich-results.json` (10 rich everyday/science topics)
and `new-results.json` (56 benchmark cases), renders diagrams via `render.svg_for`,
and emits a self-contained, offline-capable `gallery.html` with zero CDN dependencies.
"""
import html
import inspect
import json
from pathlib import Path
import re
import statistics
import sys
import time

from render import svg_for, svg_with_label_prefix

# Spotlight topics ordered first in the Interactive Showcase
_FEATURED_TERMS = ('heat pump', 'hibernation', 'garbage disposal')

# Fallback mapping when running against an older render.py without MECHANISM/STATES
_LEGACY_KIND_MAP = {
    'MECHANISM': 'PARTS',
    'STATES': 'FLOW',
}

# Detect once whether render.svg_for accepts a `meta` keyword argument
_SVG_ACCEPTS_META = 'meta' in inspect.signature(svg_for).parameters

_KIND_ORDER = ('ALL', 'FLOW', 'COMPARE', 'BRANCH', 'CYCLE', 'PARTS', 'TEXT')

_SIM_KEYWORDS = ('motor', 'run', 'spin', 'active', 'on', 'flow', 'grind', 'simulate', 'live')
# Short keywords need word boundaries so "Rotation"/"Direction"/"Conduction" don't
# accidentally match "on" (and "coffee" doesn't match "off").
_SIM_RE = re.compile(r'\b(?:motor|run|spin|active|on|flow|grind|simulate|live)\b')
_NEG_SIM_RE = re.compile(r'\b(?:inspect|cutaway|off|pause|static|stop)\b')
_POS_OVERRIDE_RE = re.compile(r'\b(?:run motor|motor on|spin|active)\b')


def _safe_float(value, default=0.0):
    if isinstance(value, bool):
        return default
    try:
        f = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if f != f or f in (float('inf'), float('-inf')):
        return default
    return f


def _fmt_num(value, spec, default='0'):
    """Format a numeric row field defensively (None/str/inf never crash the build)."""
    if isinstance(value, bool) or value is None:
        return format(0.0, spec)
    try:
        f = float(value)
    except (TypeError, ValueError, OverflowError):
        return format(0.0, spec)
    if f != f or f in (float('inf'), float('-inf')):
        return default
    return format(f, spec)


def _safe_json_for_script(obj):
    """Serialize JSON safely for embedding inside HTML <script type="application/json">."""
    return (
        json.dumps(obj, ensure_ascii=False, separators=(',', ':'))
        .replace('<', '\\u003c')
        .replace('>', '\\u003e')
        .replace('&', '\\u0026')
    )


def _strip_xml_decl(svg_str):
    if svg_str.startswith('<?xml'):
        parts = svg_str.split('?>', 1)
        if len(parts) == 2:
            return parts[1].lstrip()
    return svg_str


def _format_title(term):
    """Capitalize topic title cleanly while preserving acronyms like MRI / mRNA / XOR."""
    if not term:
        return ''
    words = term.split()
    out = []
    for i, w in enumerate(words):
        if any(c.isupper() for c in w[1:]) or w.isupper():
            out.append(w)
        elif i == 0:
            out.append(w[0].upper() + w[1:])
        else:
            out.append(w)
    return ' '.join(out)


def _normalize_items(raw_items):
    """Return (fields_for_svg, step_details, icons, stats) from list of dicts or pairs."""
    if isinstance(raw_items, dict):
        raw_items = [raw_items]
    elif not isinstance(raw_items, (list, tuple)):
        raw_items = []
    fields = []
    steps = []
    icons = []
    stats = []

    def _txt(v):
        return '' if v is None else (v if isinstance(v, str) else str(v))

    for item in raw_items:
        if isinstance(item, dict):
            label = _txt(item.get('label', item.get('l')))
            body = _txt(item.get('body', item.get('b')))
            icon = _txt(item.get('icon'))
            stat = _txt(item.get('stat'))
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            label = _txt(item[0])
            body = _txt(item[1])
            icon = _txt(item[2]) if len(item) > 2 else ''
            stat = _txt(item[3]) if len(item) > 3 else ''
        else:
            label = ''
            body = _txt(item)
            icon = ''
            stat = ''
        fields.append((label, body))
        steps.append({'label': label, 'body': body, 'icon': icon, 'stat': stat})
        icons.append(icon)
        stats.append(stat)
    return fields, steps, icons, stats


def _build_meta(entry, icons, stats):
    """Construct the shared `meta` contract dict for render.svg_for(..., meta=meta)."""
    existing = entry.get('meta') if isinstance(entry.get('meta'), dict) else {}
    meta = {
        'theme': entry.get('theme') or existing.get('theme') or 'general',
        'subtitle': entry.get('subtitle') or existing.get('subtitle') or '',
        'icons': existing.get('icons') or icons,
        'stats': existing.get('stats') or stats,
        'modes': entry.get('modes') if entry.get('modes') is not None else existing.get('modes', []),
        'gauges': entry.get('gauges') if entry.get('gauges') is not None else existing.get('gauges', []),
    }
    return meta


def _render_svg_safe(kind, term, fields, meta=None, label_prefix='diagram'):
    """Render SVG via render.svg_for with graceful fallback for legacy render.py."""
    t0 = time.perf_counter()
    raw = None
    if _SVG_ACCEPTS_META and meta is not None:
        try:
            raw = svg_for(kind, term, fields, meta=meta)
        except Exception:
            raw = None
    if raw is None:
        try:
            raw = svg_for(kind, term, fields)
        except Exception:
            fallback_kind = _LEGACY_KIND_MAP.get(kind, 'FLOW')
            try:
                raw = svg_for(fallback_kind, term, fields)
            except Exception:
                raw = None
    elapsed_us = (time.perf_counter() - t0) * 1_000_000.0
    if raw is None:
        return '', elapsed_us
    svg_str = _strip_xml_decl(raw.decode('utf-8', 'replace') if isinstance(raw, bytes) else str(raw))
    return svg_with_label_prefix(svg_str, label_prefix), elapsed_us


def _load_rich(rich_path):
    """Load rich-results.json defensively; return (summary_meta, list_of_entries)."""
    p = Path(rich_path) if rich_path else None
    if not p or not p.exists():
        return {}, []
    data = json.loads(p.read_text(encoding='utf-8'))
    if isinstance(data, dict):
        rows = data.get('results') or data.get('topics') or data.get('items') or []
        if not isinstance(rows, list):
            rows = []
        rows = [r for r in rows if isinstance(r, dict)]
        summary = {
            'wall_seconds': data.get('wall_seconds'),
            'p50_seconds': data.get('p50_seconds'),
            'max_seconds': data.get('max_seconds'),
            'ok': data.get('ok'),
            'total': data.get('total', len(rows)),
            'total_tokens': data.get('total_tokens'),
            'model_requested': data.get('model_requested', ''),
        }
        return summary, rows
    if isinstance(data, list):
        rows = [r for r in data if isinstance(r, dict)]
        return {'total': len(rows), 'ok': len(rows)}, rows
    return {}, []


def _load_bench(bench_path):
    """Load new-results.json defensively; return list of benchmark rows."""
    p = Path(bench_path) if bench_path else None
    if not p or not p.exists():
        return []
    data = json.loads(p.read_text(encoding='utf-8'))
    if isinstance(data, dict):
        data = data.get('full') or data.get('results') or []
    if not isinstance(data, list):
        return []
    return [r for r in data if isinstance(r, dict)]


def _mode_triggers_sim(mode_obj):
    if not isinstance(mode_obj, dict):
        return False
    text = (str(mode_obj.get('name', '') or '') + ' ' + str(mode_obj.get('summary', '') or '')).lower()
    if _NEG_SIM_RE.search(text) and not _POS_OVERRIDE_RE.search(text):
        return False
    return bool(_SIM_RE.search(text))


def _sim_noun(kind, theme, term):
    """Kind-aware word for the play/pause sim control (never 'Run Motor' for a heat pump)."""
    k = str(kind or '').upper()
    t = str(theme or '').lower()
    low = str(term or '').lower()
    if k == 'CYCLE' or t == 'thermal' or re.search(r'heat pump', low):
        return 'loop'
    if k == 'WAVE' or t == 'wave':
        return 'wave'
    if k == 'STATES':
        return 'sweep'
    if k == 'CIRCUIT' or t == 'electro':
        return 'field'
    if k == 'MECHANISM' or re.search(r'disposal|motor|fan|turbine|engine|rotor', low):
        return 'motion'
    if k == 'STACK':
        return 'flow'
    return 'sim'


def _sim_label(on, noun):
    return f'Pause {noun}' if on else f'Play {noun}'


def _plate_from_svg(svg_html, kind, theme):
    """Editorial plate tag: prefer the SVG root's data-plate attr, fall back to kind · theme."""
    m = re.search(r'data-plate="([^"]+)"', svg_html or '')
    if m and m.group(1).strip():
        return html.unescape(m.group(1)).strip()
    return f'{kind} · {str(theme or "general").upper()}'


def _cue_for(entry, fields, fallback=''):
    """One-line 'what to look at' cue: subtitle > first item body > fallback (why_here is shown in .why-note)."""
    meta = entry.get('meta') if isinstance(entry.get('meta'), dict) else {}
    sub = entry.get('subtitle') if entry.get('subtitle') is not None else meta.get('subtitle')
    if isinstance(sub, str) and sub.strip():
        return sub.strip()
    for label, body in (fields or []):
        if body and body.strip():
            txt = body.strip()
            return txt if len(txt) <= 96 else txt[:93].rstrip() + '…'
    return fallback


def _why_here_for(entry):
    meta = entry.get('meta') if isinstance(entry.get('meta'), dict) else {}
    why = entry.get('why_here') if entry.get('why_here') is not None else meta.get('why_here')
    return why.strip()[:84] if isinstance(why, str) and why.strip() else ''


def _hero_step_for(entry):
    meta = entry.get('meta') if isinstance(entry.get('meta'), dict) else {}
    raw = entry.get('hero_step') if entry.get('hero_step') is not None else meta.get('hero_step')
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return None
    return n if 0 <= n <= 9 else None


def _render_rich_card(idx, entry, featured=False):
    card_id = f'rich-{idx}'
    term = str(entry.get('term', ''))
    title = _format_title(term)
    kind = str(entry.get('display_kind') or entry.get('kind', 'FLOW')).upper()
    ok = entry.get('ok', True)
    fields, steps, icons, stats = _normalize_items(entry.get('items', []))
    meta = _build_meta(entry, icons, stats)
    if kind == 'CIRCUIT' and 'circuit_hotspots' in entry:
        meta['circuit_roles'] = [entry['circuit_hotspots'].get(label) for label, _ in fields]
    theme = str(meta.get('theme') or 'general').lower()
    subtitle = str(meta.get('subtitle') or '')
    raw_modes = meta.get('modes') or []
    raw_gauges = meta.get('gauges') or []
    modes = [m for m in raw_modes if isinstance(m, dict)] if isinstance(raw_modes, (list, tuple)) else []
    gauges = [g for g in raw_gauges if isinstance(g, dict)] if isinstance(raw_gauges, (list, tuple)) else []
    secs = entry.get('seconds')
    model = str(entry.get('model', ''))
    why_here = _why_here_for(entry)
    hero_step = _hero_step_for(entry)
    cue = _cue_for(entry, fields)
    sim_noun = _sim_noun(kind, theme, term)

    if not ok or not fields:
        err = html.escape(str(entry.get('error', 'No diagram data')))
        return (
            f'<article class="studio-card" data-card-id="{card_id}">'
            f'<div class="card-head"><h3>{html.escape(title)}</h3>'
            f'<span class="kind-pill kind-warn">ERROR</span></div>'
            f'<p class="card-sub">{err}</p></article>'
        ), None

    if kind == 'TEXT':
        svg_html = ''
        svg_us = 0.0
        body = fields[0][1] if fields else ''
        stage_inner = (
            f'<div class="text-prose">'
            f'<div class="text-prose-term">{html.escape(title)}</div>'
            f'<p>{html.escape(body)}</p>'
            f'</div>'
        )
    else:
        svg_html, svg_us = _render_svg_safe(kind, term, fields, meta=meta, label_prefix=card_id)
        stage_inner = svg_html

    has_spin = 'hc-spin' in svg_html
    has_flow = 'hc-flow-line' in svg_html
    has_sim_elements = has_spin or has_flow

    # Determine mode -> sim behavior (keyword-driven only; no arbitrary default-on mode)
    mode_sim_flags = [_mode_triggers_sim(m) for m in modes] if modes else []
    initial_sim = 'on' if (mode_sim_flags and mode_sim_flags[0]) else 'off'
    hide_interference = ' data-hide-interference' if modes and modes[0].get('hide_interference') else ''

    # Controls bar: Mode switcher + Simulate button (if not covered by modes) + Play/Pause
    controls_parts = []
    if len(modes) >= 2:
        mode_btns = []
        for mi, m in enumerate(modes[:2]):
            m_name = html.escape(str(m.get('name', f'Mode {mi + 1}')))
            active_attr = 'true' if mi == 0 else 'false'
            mode_btns.append(
                f'<button type="button" class="ctrl-seg-btn" data-action="mode" '
                f'data-mode-idx="{mi}" aria-pressed="{active_attr}">{m_name}</button>'
            )
        controls_parts.append(f'<div class="ctrl-seg" role="group" aria-label="Mode switcher">{"".join(mode_btns)}</div>')
    elif has_sim_elements:
        controls_parts.append(
            '<button type="button" class="ctrl-btn" data-action="sim" aria-pressed="false">'
            '<span class="ctrl-dot" aria-hidden="true"></span>'
            f'<span class="ctrl-label">{html.escape(_sim_label(False, sim_noun))}</span>'
            '</button>'
        )

    if len(steps) >= 2 and kind != 'TEXT':
        controls_parts.append(
            '<button type="button" class="ctrl-btn ctrl-play" data-action="play" aria-pressed="false">'
            '<span class="play-glyph" aria-hidden="true">&#9654;</span>'
            '<span class="ctrl-label">Step Through</span>'
            '</button>'
        )

    controls_html = (
        f'<div class="card-controls">'
        f'<div class="ctrl-left">{"".join(controls_parts)}</div>'
        f'<div class="ctrl-right"><span class="kbd-hint" title="Focus card to navigate with keyboard">&larr; &rarr; &middot; 1&ndash;{len(steps)}</span></div>'
        f'</div>'
    )

    # Mode summary caption (shown when modes exist)
    mode_caption_html = ''
    if len(modes) >= 2:
        first_sum = html.escape(str(modes[0].get('summary', '')))
        first_name = html.escape(str(modes[0].get('name', '')))
        mode_caption_html = (
            f'<div class="mode-caption" data-role="mode-caption">'
            f'<span class="mode-tag" data-role="mode-tag">{first_name}</span>'
            f'<span class="mode-text" data-role="mode-text">{first_sum}</span>'
            f'</div>'
        )

    # Step pills strip
    pills_html = ''
    if kind != 'TEXT' and steps:
        pill_btns = []
        for si, st in enumerate(steps):
            lbl = html.escape(st['label'] or f'Step {si + 1}')
            pill_btns.append(
                f'<button type="button" class="step-pill" data-action="step" '
                f'data-step-idx="{si}" aria-pressed="false">'
                f'<span class="step-num">{si + 1}</span>'
                f'<span class="step-lbl">{lbl}</span>'
                f'</button>'
            )
        pills_html = f'<div class="step-pills" role="group" aria-label="Inspect steps">{"".join(pill_btns)}</div>'

    # Active detail bar
    detail_html = ''
    if kind != 'TEXT' and steps:
        detail_html = (
            '<div class="detail-bar" data-role="detail-bar" data-empty="true">'
            '<div class="detail-inner" data-role="detail-inner">'
            '<div class="detail-top">'
            '<span class="detail-badge" data-role="detail-badge">Overview</span>'
            '<strong class="detail-title" data-role="detail-title">Click any step or press 1&ndash;'
            f'{len(steps)} to inspect</strong>'
            '<span class="detail-stat" data-role="detail-stat" hidden></span>'
            '</div>'
            '<p class="detail-body" data-role="detail-body">'
            'Select a stage in the diagram above or press Step Through for a guided walkthrough.'
            '</p>'
            '</div>'
            '</div>'
        )

    # Telemetry gauges panel (strictly GPU transform: scaleX)
    gauges_html = ''
    if gauges:
        g_rows = []
        for gi, g in enumerate(gauges[:3]):
            g_label = html.escape(str(g.get('label') or f'Metric {gi + 1}'))
            g_unit = str(g.get('unit') or '')
            raw_vals = g.get('values')
            g_vals = [v for v in raw_vals if isinstance(v, (int, float)) and not isinstance(v, bool)] if isinstance(raw_vals, (list, tuple)) else []
            first_v = g_vals[0] if g_vals else 0
            ratio = max(0.02, min(1.0, _safe_float(first_v, 0) / 100.0))
            unit_disp = f'{first_v}{html.escape(g_unit)}' if g_unit else f'{first_v}%'
            g_rows.append(
                f'<div class="gauge-row" data-gauge-idx="{gi}">'
                f'<div class="gauge-meta">'
                f'<span class="gauge-label">{g_label}</span>'
                f'<span class="gauge-val" data-role="gauge-val">{unit_disp}</span>'
                f'</div>'
                f'<div class="gauge-track">'
                f'<div class="gauge-fill gauge-c{gi % 3}" data-role="gauge-fill" '
                f'style="transform: scaleX({ratio:.4f})"></div>'
                f'</div>'
                f'</div>'
            )
        stage0_lbl = html.escape(steps[0]['label'] if steps else 'Stage 1')
        gauges_html = (
            f'<div class="telemetry-panel" data-role="telemetry">'
            f'<div class="telemetry-head">'
            f'<span class="telemetry-title">Live Telemetry</span>'
            f'<span class="telemetry-stage" data-role="telemetry-stage">Stage 1 &middot; {stage0_lbl}</span>'
            f'</div>'
            f'<div class="gauge-list">{"".join(g_rows)}</div>'
            f'</div>'
        )

    featured_badge = '<span class="featured-pill">Spotlight</span>' if featured else ''
    plate = _plate_from_svg(svg_html, kind, theme)
    kicker_html = f'<div class="card-kicker">FIG. {idx + 1:02d} &middot; {html.escape(plate)}</div>'
    cue_html = (
        f'<p class="card-sub"><span class="cue-label">Look for</span> {html.escape(cue)}</p>'
        if cue else ''
    )
    why_html = (
        f'<div class="why-note"><span class="why-dot" aria-hidden="true"></span>'
        f'<span>{html.escape(why_here)}</span></div>'
        if why_here else ''
    )
    hero_attr = f' data-hero-step="{hero_step}"' if hero_step is not None else ''

    card_cls = 'studio-card is-featured' if featured else 'studio-card'
    subtitle_html = f'<p class="card-sub">{html.escape(subtitle)}</p>' if subtitle else ''
    card_html = (
        f'<article class="{card_cls}" id="{card_id}" data-card-id="{card_id}" '
        f'data-kind="{html.escape(kind)}" data-theme="{html.escape(theme)}" '
        f'data-sim-noun="{html.escape(sim_noun)}"{hero_attr} '
        f'tabindex="0" aria-label="{html.escape(title)} interactive diagram">'
        f'<header class="card-head">'
        f'<div class="card-title-group">'
        f'<div class="card-title-text">'
        f'{kicker_html}'
        f'<div class="card-title-row">{featured_badge}<h3>{html.escape(title)}</h3></div>'
        f'</div>'
        f'</div>'
        f'<div class="card-badges">'
        f'<span class="kind-pill kind-{html.escape(kind.lower())}">{html.escape(kind)}</span>'
        f'</div>'
        f'</header>'
        f'{subtitle_html}'
        f'{cue_html}'
        f'{controls_html}'
        f'{mode_caption_html}'
        f'<div class="svg-stage" data-role="svg-stage" data-mode="0" data-sim="{initial_sim}"{hide_interference} '
        f'data-theme="{html.escape(theme)}">{stage_inner}</div>'
        f'{why_html}'
        f'{pills_html}'
        f'{detail_html}'
        f'{gauges_html}'
        f'</article>'
    )

    payload = {
        'id': card_id,
        'steps': steps,
        'modes': [
            {
                'name': str(m.get('name') or ''),
                'summary': str(m.get('summary') or ''),
                'sim': bool(mode_sim_flags[mi]) if mi < len(mode_sim_flags) else False,
                'hideInterference': bool(m.get('hide_interference')),
            }
            for mi, m in enumerate(modes[:2])
        ],
        'gauges': [
            {
                'label': str(g.get('label') or ''),
                'unit': str(g.get('unit') or ''),
                'values': [
                    _safe_float(v, 0)
                    for v in (g.get('values') if isinstance(g.get('values'), (list, tuple)) else [])
                ],
            }
            for g in gauges[:3]
        ],
        'hasSim': has_sim_elements,
        'simNoun': sim_noun,
        'initialSim': initial_sim == 'on',
    }
    return card_html, payload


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


def _render_bench_card(idx, row):
    card_id = f'bench-{idx}'
    term = str(row.get('term', ''))
    title = _format_title(term)
    kind = str(row.get('kind', 'TEXT')).upper()
    want = str(row.get('want', ''))
    check = str(row.get('check', ''))
    excerpt = str(row.get('excerpt', ''))
    secs = row.get('seconds', 0)
    rep = row.get('repeat_ms', 0)
    svg_us_saved = row.get('svg_us')
    model = str(row.get('model', ''))
    match = _layout_match(row)
    fields, steps, _, _ = _normalize_items(row.get('items', []))

    if not row.get('error') and kind != 'TEXT' and fields:
        svg_html, measured_us = _render_svg_safe(kind, term, fields, meta=None, label_prefix=card_id)
        svg_us = svg_us_saved if svg_us_saved is not None else measured_us
        _theme_m = re.search(r'data-theme="([^"]+)"', svg_html or '')
        _bench_theme = _theme_m.group(1).lower() if _theme_m else 'general'
        stage_html = (
            f'<div class="svg-stage svg-stage-bench" data-role="svg-stage" data-mode="0" data-sim="off" '
            f'data-theme="{html.escape(_bench_theme)}">'
            f'{svg_html}'
            f'</div>'
        )
        pill_btns = []
        for si, st in enumerate(steps):
            lbl = html.escape(st['label'] or f'Step {si + 1}')
            pill_btns.append(
                f'<button type="button" class="step-pill step-pill-sm" data-action="step" '
                f'data-step-idx="{si}" aria-pressed="false">'
                f'<span class="step-num">{si + 1}</span>'
                f'<span class="step-lbl">{lbl}</span>'
                f'</button>'
            )
        pills_html = f'<div class="step-pills" role="group" aria-label="Inspect steps">{"".join(pill_btns)}</div>'
        detail_html = (
            '<div class="detail-bar detail-bar-sm" data-role="detail-bar" data-empty="true">'
            '<div class="detail-inner" data-role="detail-inner">'
            '<div class="detail-top">'
            '<span class="detail-badge" data-role="detail-badge">Inspect</span>'
            f'<strong class="detail-title" data-role="detail-title">Click any step or press 1&ndash;{len(steps)}</strong>'
            '<span class="detail-stat" data-role="detail-stat" hidden></span>'
            '</div>'
            '<p class="detail-body" data-role="detail-body">Click a diagram card or step pill above to spotlight it.</p>'
            '</div>'
            '</div>'
        )
    else:
        svg_us = None
        svg_html = ''
        body = fields[0][1] if fields else str(row.get('error', ''))
        stage_html = (
            f'<div class="text-prose">'
            f'<div class="text-prose-term">{html.escape(title)}</div>'
            f'<p>{html.escape(body)}</p>'
            f'</div>'
        )
        pills_html = ''
        detail_html = ''

    match_cls = 'match-ok' if match else 'match-warn'
    match_txt = 'Layout match' if match else (f'Layout differs (want {want})' if want else 'Layout differs')
    svg_us_num = _safe_float(svg_us, None) if svg_us is not None else None
    svg_meta = f' &middot; {svg_us_num:.1f} &micro;s SVG' if svg_us_num is not None else ''
    search_blob = ' '.join([
        term, kind, want, check, excerpt,
        ' '.join(f'{l} {b}' for l, b in fields),
    ]).lower()
    cue = _cue_for(row, fields, check)
    why_here = _why_here_for(row)
    hero_step = _hero_step_for(row)
    plate_m = re.search(r'data-plate="([^"]+)"', svg_html or '')
    plate = html.unescape(plate_m.group(1)).strip() if plate_m and plate_m.group(1).strip() else kind
    has_sim_elements = bool(svg_html) and ('hc-spin' in svg_html or 'hc-flow-line' in svg_html)
    hero_attr = f' data-hero-step="{hero_step}"' if hero_step is not None else ''
    cue_html = (
        f'<p class="card-sub"><span class="cue-label">Look for</span> {html.escape(cue)}</p>'
        if cue else ''
    )
    why_html = (
        f'<div class="why-note"><span class="why-dot" aria-hidden="true"></span>'
        f'<span>{html.escape(why_here)}</span></div>'
        if why_here else ''
    )

    card_html = (
        f'<article class="studio-card bench-card" id="{card_id}" data-card-id="{card_id}" '
        f'data-kind="{html.escape(kind)}" data-search="{html.escape(search_blob)}" '
        f'data-sim-noun="sim"{hero_attr} '
        f'tabindex="0" aria-label="{html.escape(title)} benchmark case">'
        f'<header class="card-head bench-head">'
        f'<div class="card-title-group">'
        f'<div class="card-title-text">'
        f'<div class="card-kicker">FIG. {idx + 1:02d} &middot; {html.escape(plate)}</div>'
        f'<div class="card-title-row"><h3>{html.escape(title)}</h3></div>'
        f'</div>'
        f'</div>'
        f'<div class="card-badges">'
        f'<span class="kind-pill kind-{html.escape(kind.lower())}">{html.escape(kind)}</span>'
        f'</div>'
        f'</header>'
        f'{cue_html}'
        f'{stage_html}'
        f'{why_html}'
        f'{pills_html}'
        f'{detail_html}'
        f'<details class="bench-data">'
        f'<summary>Benchmark data</summary>'
        f'<div class="bench-data-body">'
        f'<span class="bench-result {match_cls}">{html.escape(match_txt)}</span>'
        f'<span class="bench-meta">{_fmt_num(secs, ".3f")}s &middot; repeat {_fmt_num(rep, ".4f")}ms{svg_meta} &middot; {html.escape(model)}</span>'
        f'<span class="bench-foot"><strong>Check:</strong> {html.escape(check)}</span>'
        f'</div>'
        f'</details>'
        f'</article>'
    )

    payload = None
    if not row.get('error') and kind != 'TEXT' and steps:
        payload = {
            'id': card_id,
            'steps': steps,
            'modes': [],
            'gauges': [],
            'hasSim': has_sim_elements,
            'simNoun': 'sim',
            'initialSim': False,
        }
    return card_html, payload


def build_studio(rich_path=None, bench_path=None, out_path=None):
    base = Path(__file__).parent
    rich_path = Path(rich_path) if rich_path else base / 'rich-results.json'
    bench_path = Path(bench_path) if bench_path else base / 'new-results.json'
    out_path = Path(out_path) if out_path else base / 'gallery.html'

    rich_summary, rich_rows = _load_rich(rich_path)
    bench_rows = _load_bench(bench_path)

    # Partition rich topics into Featured Spotlight (Heat Pump, Hibernation, Garbage Disposal) and Rest
    featured_rows = []
    other_rows = []
    featured_map = {}
    for r in rich_rows:
        t_low = str(r.get('term', '')).strip().lower()
        if t_low in _FEATURED_TERMS and t_low not in featured_map:
            featured_map[t_low] = r
        else:
            other_rows.append(r)
    for ft in _FEATURED_TERMS:
        if ft in featured_map:
            featured_rows.append(featured_map[ft])

    card_payloads = {}
    featured_html_list = []
    other_html_list = []
    rich_idx = 0
    for r in featured_rows:
        c_html, payload = _render_rich_card(rich_idx, r, featured=True)
        featured_html_list.append(c_html)
        if payload:
            card_payloads[payload['id']] = payload
        rich_idx += 1

    for r in other_rows:
        c_html, payload = _render_rich_card(rich_idx, r, featured=False)
        other_html_list.append(c_html)
        if payload:
            card_payloads[payload['id']] = payload
        rich_idx += 1

    bench_html_list = []
    bench_counts = {k: 0 for k in _KIND_ORDER}
    bench_matches = 0
    bench_diagrams = 0
    bench_secs = []
    for i, row in enumerate(bench_rows):
        k = str(row.get('kind', 'TEXT')).upper()
        bench_counts['ALL'] += 1
        if k in bench_counts:
            bench_counts[k] += 1
        if _layout_match(row):
            bench_matches += 1
        if not row.get('error') and k != 'TEXT' and row.get('items'):
            bench_diagrams += 1
        sec_val = _safe_float(row.get('seconds'), None)
        if sec_val is not None:
            bench_secs.append(sec_val)
        c_html, payload = _render_bench_card(i, row)
        bench_html_list.append(c_html)
        if payload:
            card_payloads[payload['id']] = payload

    rich_count = len(rich_rows)
    bench_count = len(bench_rows)
    default_tab = 'showcase' if rich_count > 0 else 'benchmark'

    # Filter pills for Benchmark tab
    filter_pills = []
    for k in _KIND_ORDER:
        cnt = bench_counts.get(k, 0)
        pressed = 'true' if k == 'ALL' else 'false'
        filter_pills.append(
            f'<button type="button" class="filter-pill" data-filter="{k}" aria-pressed="{pressed}">'
            f'<span>{k}</span><span class="filter-count">{cnt}</span>'
            f'</button>'
        )

    # Header summary pills
    stat_pills = []
    if rich_count:
        wall = rich_summary.get('wall_seconds')
        wall_str = f' &middot; {wall:.2f}s wall' if isinstance(wall, (int, float)) else ''
        stat_pills.append(f'<span class="stat-chip"><strong>{rich_count}</strong> Interactive Topics{wall_str}</span>')
    if bench_count:
        p50 = statistics.median(bench_secs) if bench_secs else 0.0
        stat_pills.append(
            f'<span class="stat-chip"><strong>{bench_matches}/{bench_count}</strong> Layout Match &middot; '
            f'p50 {p50:.2f}s</span>'
        )
    stat_pills.append('<span class="stat-chip">Saved model outputs &middot; Offline Zero-CDN</span>')

    # Showcase content
    if rich_count > 0:
        featured_section = ''
        if featured_html_list:
            featured_section = (
                '<section class="studio-section" aria-labelledby="sec-spotlight">'
                '<div class="section-head">'
                '<h2 id="sec-spotlight">Featured Interactive Spotlight</h2>'
                '<p>Each diagram assembles, then runs itself. Click a stage to inspect it, switch modes, or pause the simulation.</p>'
                '</div>'
                f'<div class="spotlight-grid">{"".join(featured_html_list)}</div>'
                '</section>'
            )
        other_section = ''
        if other_html_list:
            other_section = (
                '<section class="studio-section" aria-labelledby="sec-more">'
                '<div class="section-head">'
                '<h2 id="sec-more">Everyday &amp; Science Visuals</h2>'
                f'<p>{len(other_html_list)} additional interactive explanations from saved model outputs.</p>'
                '</div>'
                f'<div class="showcase-grid">{"".join(other_html_list)}</div>'
                '</section>'
            )
        showcase_inner = featured_section + other_section
    else:
        showcase_inner = (
            '<div class="empty-state">'
            '<h2>Interactive Showcase Pending</h2>'
            '<p><code>rich-results.json</code> was not found when building this page. '
            'Run <code>python3 rich_nexus.py &gt; rich-results.json</code> and re-run <code>python3 studio.py</code> '
            'to populate the 10 interactive showcase topics.</p>'
            '</div>'
        )

    data_json = _safe_json_for_script(card_payloads)

    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Honeycomb Interactive SVG Studio ({rich_count} Showcase &middot; {bench_count} Benchmark)</title>
<style>
  :root {{
    color-scheme: light;
    --ease-out: cubic-bezier(0.23, 1, 0.32, 1);
    --ease-in-out: cubic-bezier(0.77, 0, 0.175, 1);
    --ease-snap: cubic-bezier(0.34, 1.56, 0.64, 1);
    --t-struct: 520ms;
    --t-stagger: 28ms;
    --t-pin: 340ms;
    --bg: #F6F4EF;
    --paper-raised: #FBF9F4;
    --surface: #FBF9F4;
    --surface-subtle: #EFECE5;
    --border: #E2DED4;
    --rule: #DDD9CF;
    --border-strong: #C4BEB1;
    --ink: #14130F;
    --ink-2: #4A473F;
    --ink-3: #6B6A64;
    --accent: #14130F;
    --indigo: #2E63F1;
    --sky: #2B5C8F;
    --orange: #D94F34;
    --emerald: #1C7C54;
    --amber: #C97A14;
    --rose: #C73B6B;
    --violet: #7B4FD1;
    --radius-card: 14px;
    --radius-sm: 8px;
    --elev-1: 0 1px 2px rgba(20, 19, 15, 0.06), 0 6px 16px -6px rgba(20, 19, 15, 0.12);
    --elev-2: 0 2px 6px rgba(20, 19, 15, 0.08), 0 18px 42px -12px rgba(20, 19, 15, 0.22);
    --font-sans: system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    --font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  }}

  *, *::before, *::after {{ box-sizing: border-box; }}

  html, body {{
    margin: 0;
    padding: 0;
    background: var(--bg);
    color: var(--ink);
    font-family: var(--font-sans);
    font-size: 14px;
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
    text-rendering: optimizeLegibility;
  }}

  /* Subtle paper grain: one cached 32px tile, zero filters */
  body::after {{
    content: "";
    position: fixed;
    inset: 0;
    z-index: 200;
    pointer-events: none;
    background-image: url("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAAAAABWESUoAAAEK0lEQVR42gEgBN/7AOfu52Fe818w5JtILhXK51AHIB4SYXsP7afhZHeW/wIrAOqO0CqCoXWTDyM3zTeUxSIIAG1rGvDAy9YlZYqsLJ+qAAfRPER+MwUe7vlaYOVhQ9bEO8rXbACKmwprX8kzFUptAOKEBKiXxSUmLmp8B7y+6EH3RcVdTp90f2FRZMb3KNcYADU3E4J6yIPX+5ZZI0B09SWPbGgII4nS5H8eF1qQvEMvALlG5qlHEQnzt58RCib2Ip+jRSUm57wWQq60K/In1Q//AAfDwgYkKS47g9Wpxurh7CoPniz2C3U5/viCBbyaSWdWAK/i/3unz4Bl3GZtxHCia0VE/rMUII1WOebxjG3Tw/yhAOekJhCOFY+1nglFz+hhDIh5SBg75De8J2Vm84NbBfESAFtzi7FRyXIs0sZC5uhkA8Cv7adoMj9tfMcsnqSGCLIqABPhr9eM+Q5vINsRWKtH8Ezh/Cxx4JRUg5/DaptIi/5mANI6AsEOFs0++y9VIerTzol+8vxBrd7zojdi1g+FQgsSAGNPdAaRpLV9/zX/PoBl3wvA01Fob25Fd7FcoaFjb2MxAER6Qy2ExjHe10BmzgkxZre4O69gJPY2DBP2S2FeOmhYAFCQMB9E7Ccxp8jv2rXca78GFGZc0Oi4vc9jVDAHpSvPAGGuhI87Uc9EqL3dXM9pXiSumvAzBbYZdouZrG7PXSfHAP5tPcoLOjd5g+PNGWTABTKEgI2u1DPjJxfFUcXxVv0dANv915HMn7uS94qRlw0HfRVQ0ccbocsZoyVy2/SAfBcyAO9JfToZ1ek8aBq2Tz+64kfV6YbWukaUQXr2Op63jIthAI56YX9kFB8EioTZDRM0cY4lLFJ4v/f1tWutr/1EJj3lAG3j2YTHTbxOppRe2r0x7KUoKt347ZkEJp5tKZv9p5BJAHC3p7s8peGO4JzqonHMfyu5uwy6ysZjvMdPWlot6JALAHEdUZcL2CCcK6spjDWgKw1JMdh9cPqt68mzrKpF/PklABfSsgHBLe0MuQU419dKfVPAVaRox9mVjB7xnTqbT1sfAOoI9hKgN2Vet2948XLiXo/OWJ/1hfjOry/3ccwZb0TFAIwdeQXxvuZ+11DUUKRKhEOIG01bAGhMQSq0ijH17yqbAAlg1WIu4WoT0/1Qn6Gfzyac7yK4Jkc2yew+4wbB83mWADrqBWlNlMCYrMgsg2BmwDionozwqeTDLzRIMENbXGLNABLtLjN0EFA/3tAlrtpHaUvF96nTB82ifQmFqWCvneE2AMFoqpY0UYGYd7RIZWQNZSpFffTVqqguuIjtP+dFeiCHAFarSj4Bk7p7uVRfJ+gQzlxGncMIUWbS7xBJxTzPWKxDAIZ8qhsTSs7+NPCw0tCQ+O3R3jw6qd3XDKQbl93ApJwj93r9s2oxs0kAAAAASUVORK5CYII=");
    background-size: 128px 128px;
    opacity: 0.035;
    mix-blend-mode: multiply;
  }}

  code {{
    font-family: var(--font-mono);
    font-size: 12px;
    background: var(--surface-subtle);
    padding: 1px 5px;
    border-radius: 5px;
    color: var(--ink);
  }}

  /* Zero-animation Raycast rule for keyboard-initiated actions */
  [data-instant],
  [data-instant] * {{
    transition-duration: 0ms !important;
  }}

  .shell {{
    max-width: 1360px;
    margin: 0 auto;
    padding: 28px 24px 64px;
  }}

  /* Top Header */
  .studio-header {{
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    justify-content: space-between;
    gap: 20px;
    padding-bottom: 22px;
    border-bottom: 1px solid var(--border);
    margin-bottom: 28px;
  }}

  .brand {{
    display: flex;
    flex-direction: column;
    gap: 8px;
  }}

  .brand-row {{
    display: flex;
    align-items: center;
    gap: 10px;
  }}

  .brand-mark {{
    width: 32px;
    height: 32px;
    border-radius: 7px;
    background: #14130F;
    color: #FBF9F4;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }}

  .brand h1 {{
    margin: 0;
    font-size: 22px;
    font-weight: 700;
    letter-spacing: -0.025em;
    color: var(--ink);
  }}

  .brand-sub {{
    margin: 0;
    font-size: 13px;
    color: var(--ink-2);
  }}

  .stat-row {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 2px;
  }}

  .stat-chip {{
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 4px 10px;
    border-radius: 999px;
    background: var(--surface);
    border: 1px solid var(--border);
    font-size: 12px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }}

  .stat-chip strong {{
    color: var(--ink);
    font-weight: 600;
  }}

  /* Emil clip-path Segmented View Switcher */
  .view-switcher {{
    position: relative;
    display: inline-grid;
    grid-auto-flow: column;
    grid-auto-columns: max-content;
    padding: 4px;
    background: var(--surface-subtle);
    border: 1px solid var(--border);
    border-radius: 12px;
    user-select: none;
  }}

  .view-tab {{
    position: relative;
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink-2);
    font-family: inherit;
    font-size: 13px;
    font-weight: 600;
    padding: 8px 16px;
    border-radius: 9px;
    cursor: pointer;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    transition: transform 140ms var(--ease-out), color 160ms ease;
  }}

  .view-tab:active {{
    transform: scale(0.97);
  }}

  .view-tab:focus-visible {{
    outline: 2px solid var(--indigo);
    outline-offset: 2px;
  }}

  .view-switcher-overlay {{
    position: absolute;
    inset: 4px;
    display: grid;
    grid-auto-flow: column;
    grid-auto-columns: max-content;
    pointer-events: none;
    background: #14130F;
    border-radius: 9px;
    clip-path: inset(0 50% 0 0 round 9px);
    transition: clip-path 240ms var(--ease-in-out);
    will-change: clip-path;
  }}

  .view-switcher-overlay .view-tab-copy {{
    color: #FFFFFF;
    font-size: 13px;
    font-weight: 600;
    padding: 8px 16px;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    display: flex;
    align-items: center;
    justify-content: center;
  }}

  /* Panels */
  .view-panel {{
    opacity: 1;
    transform: scale(1);
    transition: opacity 200ms var(--ease-out), transform 200ms var(--ease-out);
  }}

  .view-panel[hidden] {{
    display: none;
  }}

  .view-panel.is-entering {{
    opacity: 0;
    transform: scale(0.985);
  }}

  /* Sections */
  .studio-section {{
    margin-bottom: 36px;
  }}

  .section-head {{
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    justify-content: space-between;
    gap: 8px 16px;
    margin-bottom: 16px;
  }}

  .section-head h2 {{
    margin: 0;
    font-size: 16px;
    font-weight: 700;
    letter-spacing: -0.015em;
    color: var(--ink);
  }}

  .section-head p {{
    margin: 0;
    font-size: 13px;
    color: var(--ink-2);
  }}

  /* Grids */
  .spotlight-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(380px, 1fr));
    gap: 20px;
  }}

  .showcase-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(440px, 1fr));
    gap: 20px;
  }}

  .bench-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(430px, 1fr));
    gap: 18px;
  }}

  /* Studio Card: mounted print on warm paper */
  .studio-card {{
    background: var(--paper-raised);
    border: 1px solid var(--rule);
    border-radius: var(--radius-card);
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    box-shadow: var(--elev-1);
    transition: border-color 180ms ease, box-shadow 180ms ease, transform 180ms var(--ease-out);
    outline: none;
  }}

  .studio-card[hidden] {{
    display: none;
  }}

  .studio-card.is-featured {{
    border-color: var(--rule);
    box-shadow: var(--elev-1);
  }}

  .studio-card:focus-visible {{
    border-color: var(--indigo);
    box-shadow: 0 0 0 3px rgba(46, 99, 241, 0.16), var(--elev-1);
  }}

  /* Gallery card entrance + arrival choreography */
  @keyframes hcCardIn {{
    from {{ opacity: 0; transform: translate3d(0, 10px, 0) scale(0.97); }}
    to {{ opacity: 1; transform: none; }}
  }}
  @keyframes hcPartIn {{
    from {{ opacity: 0; translate: 0 6px; scale: 0.985; }}
    to {{ opacity: 1; translate: 0 0; scale: 1; }}
  }}
  @keyframes hcPinIn {{
    0% {{ opacity: 0; scale: 0.6; }}
    60% {{ opacity: 1; scale: 1.08; }}
    100% {{ opacity: 1; scale: 1; }}
  }}
  @keyframes hcTrace {{ to {{ stroke-dashoffset: 0; }} }}

  .view-panel.is-staggering .studio-card {{
    animation: hcCardIn 360ms var(--ease-out) backwards;
    animation-delay: calc(var(--i, 0) * 24ms);
  }}

  .card-head {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }}

  .card-title-group {{
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }}

  .card-title-text {{ min-width: 0; }}

  .card-title-row {{
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }}

  .card-kicker {{
    font-family: var(--font-mono);
    font-size: 9.5px;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--ink-3);
    margin-bottom: 3px;
  }}

  .card-head h3 {{
    margin: 0;
    font-size: 16px;
    font-weight: 700;
    letter-spacing: -0.015em;
    color: var(--ink);
  }}

  .cue-label {{
    font-family: var(--font-mono);
    font-size: 9.5px;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--ink-3);
    margin-right: 6px;
  }}

  .why-note {{
    display: flex;
    align-items: flex-start;
    gap: 7px;
    padding: 0 4px;
    font-family: Georgia, 'Iowan Old Style', serif;
    font-style: italic;
    font-size: 13px;
    line-height: 1.4;
    color: var(--ink-2);
  }}

  .why-note .why-dot {{
    flex: 0 0 auto;
    width: 6px;
    height: 6px;
    border-radius: 50%;
    margin-top: 6px;
    background: var(--indigo);
    box-shadow: 0 0 0 3px rgba(46, 99, 241, 0.12);
  }}

  .card-badges {{
    display: flex;
    align-items: center;
    gap: 8px;
    margin-left: auto;
  }}

  .card-metric {{
    font-family: var(--font-mono);
    font-size: 12px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }}

  .featured-pill {{
    font-size: 12px;
    font-weight: 600;
    padding: 2px 8px;
    border-radius: 999px;
    background: #14130F;
    color: #FFFFFF;
  }}

  .kind-pill {{
    font-size: 12px;
    font-weight: 600;
    padding: 2px 9px;
    border-radius: 999px;
    border: 1px solid transparent;
    letter-spacing: 0.02em;
    font-variant-numeric: tabular-nums;
  }}

  .kind-flow {{ background: #EEF3FE; border-color: #C5D5FB; color: #1C3FA8; }}
  .kind-compare {{ background: #F4F0FC; border-color: #D4C3F2; color: #4E2B96; }}
  .kind-branch {{ background: #EDF7F2; border-color: #B3DFCA; color: #104E34; }}
  .kind-cycle {{ background: #FDF1EE; border-color: #F3C4B9; color: #9A2D18; }}
  .kind-parts {{ background: #FDF5E9; border-color: #F0D2A2; color: #854D09; }}
  .kind-mechanism {{ background: #EFECE5; border-color: #C4BEB1; color: #14130F; }}
  .kind-states {{ background: #EBF7F7; border-color: #B4DFDF; color: #0B5E5E; }}
  .kind-text {{ background: #EFECE5; border-color: #DDD9CF; color: #4A473F; }}
  .kind-warn, .match-warn {{ background: #FDF5E9; border-color: #F0D2A2; color: #854D09; }}

  .card-sub {{
    margin: -4px 0 0;
    font-size: 13px;
    color: var(--ink-2);
    line-height: 1.45;
  }}

  /* Interactive Controls Strip */
  .card-controls {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }}

  .ctrl-left {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }}

  .ctrl-seg {{
    display: inline-flex;
    padding: 3px;
    background: var(--surface-subtle);
    border: 1px solid var(--border);
    border-radius: 9px;
    gap: 2px;
  }}

  .ctrl-seg-btn {{
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink-2);
    font-family: inherit;
    font-size: 12px;
    font-weight: 600;
    padding: 5px 10px;
    border-radius: 6px;
    cursor: pointer;
    transition: transform 140ms var(--ease-out), background-color 160ms ease, color 160ms ease;
  }}

  .ctrl-seg-btn[aria-pressed="true"] {{
    background: var(--surface);
    color: var(--ink);
    box-shadow: 0 1px 2px rgba(20, 19, 15, 0.08);
  }}

  .ctrl-seg-btn:active {{
    transform: scale(0.97);
  }}

  .ctrl-btn {{
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 6px 11px;
    border-radius: 9px;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--ink);
    font-family: inherit;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    transition: transform 140ms var(--ease-out), background-color 160ms ease, border-color 160ms ease, color 160ms ease;
  }}

  .ctrl-btn:active {{
    transform: scale(0.97);
  }}

  .ctrl-btn[aria-pressed="true"] {{
    background: #14130F;
    border-color: #14130F;
    color: #FFFFFF;
  }}

  .ctrl-dot {{
    width: 7px;
    height: 7px;
    border-radius: 999px;
    background: var(--emerald);
    opacity: 0.45;
    transition: opacity 160ms ease;
  }}

  .ctrl-btn[aria-pressed="true"] .ctrl-dot {{
    opacity: 1;
    background: #34D399;
  }}

  .play-glyph {{
    font-size: 12px;
    line-height: 1;
  }}

  .kbd-hint {{
    font-family: var(--font-mono);
    font-size: 12px;
    color: var(--ink-3);
    opacity: 0.72;
    transition: opacity 160ms ease;
  }}

  .studio-card:focus-within .kbd-hint {{
    opacity: 1;
    color: var(--ink-2);
  }}

  /* Mode Caption with subtle blur crossfade */
  .mode-caption {{
    display: flex;
    align-items: baseline;
    gap: 8px;
    padding: 8px 11px;
    border-radius: var(--radius-sm);
    background: var(--bg);
    border: 1px solid var(--border);
    font-size: 12px;
    color: var(--ink-2);
    transition: filter 180ms var(--ease-out), opacity 180ms var(--ease-out);
  }}

  .mode-caption.is-swapping {{
    filter: blur(2px);
    opacity: 0.65;
  }}

  .mode-tag {{
    font-weight: 700;
    color: var(--ink);
    white-space: nowrap;
  }}

  /* SVG Stage & Interactive SVG Hooks: flush with the plate, one frame not three */
  .svg-stage {{
    background: var(--bg);
    border: 0;
    border-radius: var(--radius-sm);
    padding: 6px;
    display: flex;
    justify-content: center;
    align-items: center;
    overflow: hidden;
  }}

  .svg-stage svg {{
    width: 100%;
    max-width: 460px;
    height: auto;
    display: block;
  }}

  .svg-stage[data-hide-interference] [data-role="wave-inv"],
  .svg-stage[data-hide-interference] [data-role="wave-sum"] {{
    display: none;
  }}

  /* Clickable SVG steps */
  .svg-stage [data-step] {{
    cursor: pointer;
    transition: opacity 180ms var(--ease-out), filter 180ms var(--ease-out);
  }}

  /* Dim inactive siblings when a step is active */
  .svg-stage[data-active-step] [data-step] {{
    opacity: 0.34;
  }}

  .svg-stage[data-active-step="0"] [data-step="0"],
  .svg-stage[data-active-step="1"] [data-step="1"],
  .svg-stage[data-active-step="2"] [data-step="2"],
  .svg-stage[data-active-step="3"] [data-step="3"],
  .svg-stage[data-active-step="4"] [data-step="4"],
  .svg-stage[data-active-step="5"] [data-step="5"] {{
    opacity: 1;
    filter: drop-shadow(0 2px 6px rgba(20, 19, 15, 0.14));
  }}

  .svg-stage .is-hero,
  .svg-stage [data-hero] {{
    filter: drop-shadow(0 3px 10px rgba(20, 19, 15, 0.16));
  }}

  /* Arrival choreography: INK -> FRAME -> PARTS -> PINS -> BREATHE */
  .svg-stage.is-reveal svg > g > :not([data-step]):not(.hc-spin):not(.hc-needle) {{
    transform-box: fill-box;
    transform-origin: center;
    opacity: 0;
    animation: hcPartIn var(--t-struct, 520ms) var(--ease-out) backwards;
    animation-delay: calc(140ms + var(--i, 0) * var(--t-stagger, 28ms));
  }}

  .svg-stage.is-reveal [data-step] {{
    transform-box: fill-box;
    transform-origin: center;
    opacity: 0;
    animation: hcPinIn var(--t-pin, 340ms) var(--ease-snap) backwards;
    animation-delay: calc(340ms + var(--i, 0) * 40ms);
  }}

  @keyframes hcCurveDraw {{ to {{ stroke-dashoffset: 0; }} }}
  @keyframes hcAreaIn {{ from {{ opacity: 0; }} to {{ opacity: 1; }} }}
  .svg-stage.is-reveal .hc-curve-line {{ stroke-dasharray: 1; stroke-dashoffset: 1; animation: hcCurveDraw 640ms var(--ease-out) forwards; animation-delay: 260ms; }}
  .svg-stage.is-reveal .hc-area-fill {{ opacity: 0; animation: hcAreaIn 520ms var(--ease-out) forwards; animation-delay: 480ms; }}
  .svg-stage.is-reveal [data-step] line {{
    stroke-dasharray: 1;
    stroke-dashoffset: 1;
    animation: hcTrace 300ms var(--ease-out) forwards;
    animation-delay: calc(340ms + var(--i, 0) * 40ms);
  }}

  .svg-stage.is-reveal:not(.is-settled) .hc-flow-line,
  .svg-stage.is-reveal:not(.is-settled) .hc-spin {{
    animation-play-state: paused;
  }}

  .svg-stage .is-new-part {{
    transform-box: fill-box;
    transform-origin: center;
    animation: hcPinIn 360ms var(--ease-snap) backwards;
  }}

  .svg-stage .is-new-part > * {{
    animation: hcPartIn 320ms var(--ease-out) backwards;
  }}

  /* GPU Rotor Spin & Flow Lines (Garbage Disposal / Mechanisms) */
  .svg-stage .hc-spin {{
    transform-origin: 0 0;
  }}

  .svg-stage[data-sim="on"] .hc-spin {{
    animation: hcSpin 1.05s linear infinite;
  }}

  .svg-stage .hc-flow-line {{
    transition: stroke 200ms ease, opacity 200ms ease;
  }}

  .svg-stage[data-sim="on"] .hc-flow-line,
  .svg-stage[data-theme="thermal"] .hc-flow-line {{
    stroke-dasharray: 6 5;
    animation: hcFlow 0.9s linear infinite;
  }}

  /* Thermal Mode Reversal (Heat Pump: Heating <-> Cooling) */
  .svg-stage[data-mode="1"] .hc-flow-line {{
    animation-direction: reverse;
  }}

  .svg-stage [data-role="coil-cold"],
  .svg-stage [data-role="coil-hot"] {{
    transition: stroke 200ms ease, fill 200ms ease;
  }}

  .svg-stage[data-mode="1"] [data-role="coil-cold"] {{
    stroke: #D94F34 !important;
    fill: #FDF1EE !important;
  }}

  .svg-stage[data-mode="1"] [data-role="coil-hot"] {{
    stroke: #2B5C8F !important;
    fill: #EDF3F9 !important;
  }}

  .svg-stage[data-mode="1"] .hc-flow-arrow {{
    transform-box: fill-box;
    transform-origin: center;
    transform: rotate(180deg);
    transition: transform 220ms var(--ease-in-out);
  }}

  .svg-stage .hc-flow-arrow {{
    transform-box: fill-box;
    transform-origin: center;
    transition: transform 220ms var(--ease-in-out);
  }}

  /* In-SVG telemetry gauge fills (strictly GPU scaleX) & dial needle */
  .svg-stage .hc-gauge-fill {{
    transform-box: fill-box;
    transform-origin: left center;
    transition: transform 240ms var(--ease-out);
  }}

  .svg-stage .hc-needle {{
    transform-origin: 0 0;
    transition: transform 240ms var(--ease-out);
  }}

  @keyframes hcSpin {{
    from {{ transform: rotate(0deg); }}
    to {{ transform: rotate(360deg); }}
  }}

  @keyframes hcFlow {{
    from {{ stroke-dashoffset: 22; }}
    to {{ stroke-dashoffset: 0; }}
  }}

  /* Step Pills Strip */
  .step-pills {{
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }}

  .step-pill {{
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 5px 10px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--ink-2);
    font-family: inherit;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    transition: transform 140ms var(--ease-out), background-color 160ms ease, border-color 160ms ease, color 160ms ease;
  }}

  .step-pill:active {{
    transform: scale(0.97);
  }}

  .step-pill[aria-pressed="true"] {{
    background: #14130F;
    border-color: #14130F;
    color: #FFFFFF;
  }}

  .step-num {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 18px;
    height: 18px;
    border-radius: 999px;
    background: var(--surface-subtle);
    color: var(--ink);
    font-size: 12px;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
  }}

  .step-pill[aria-pressed="true"] .step-num {{
    background: rgba(255, 255, 255, 0.2);
    color: #FFFFFF;
  }}

  /* Active Detail Bar (180ms ease-out + subtle 2px blur crossfade) */
  .detail-bar {{
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    padding: 11px 13px;
    transition: border-color 180ms ease, background-color 180ms ease;
  }}

  .detail-bar[data-empty="false"] {{
    background: #FFFFFF;
    border-color: var(--border-strong);
  }}

  .detail-inner {{
    opacity: 1;
    filter: blur(0px);
    transform: scale(1);
    transition: opacity 180ms var(--ease-out), filter 180ms var(--ease-out), transform 180ms var(--ease-out);
  }}

  .detail-inner.is-swapping {{
    opacity: 0.6;
    filter: blur(2px);
    transform: scale(0.99);
  }}

  .detail-top {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin-bottom: 4px;
  }}

  .detail-badge {{
    font-size: 12px;
    font-weight: 700;
    padding: 1px 8px;
    border-radius: 999px;
    background: var(--surface-subtle);
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }}

  .detail-bar[data-empty="false"] .detail-badge {{
    background: #14130F;
    color: #FFFFFF;
  }}

  .detail-title {{
    font-size: 13px;
    font-weight: 600;
    color: var(--ink);
  }}

  .detail-stat {{
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 600;
    padding: 1px 8px;
    border-radius: 5px;
    background: #EEF3FE;
    color: #1C3FA8;
    font-variant-numeric: tabular-nums;
  }}

  .detail-body {{
    margin: 0;
    font-size: 13px;
    color: var(--ink-2);
    line-height: 1.5;
  }}

  /* Live Telemetry Gauges Panel (GPU transform: scaleX only) */
  .telemetry-panel {{
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }}

  .telemetry-head {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 12px;
  }}

  .telemetry-title {{
    font-weight: 700;
    color: var(--ink);
    letter-spacing: 0.02em;
    text-transform: uppercase;
  }}

  .telemetry-stage {{
    font-weight: 600;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }}

  .gauge-list {{
    display: flex;
    flex-direction: column;
    gap: 9px;
  }}

  .gauge-row {{
    display: flex;
    flex-direction: column;
    gap: 4px;
  }}

  .gauge-meta {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    font-size: 12px;
  }}

  .gauge-label {{
    color: var(--ink-2);
    font-weight: 500;
  }}

  .gauge-val {{
    font-family: var(--font-mono);
    font-weight: 700;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }}

  .gauge-track {{
    height: 8px;
    border-radius: 999px;
    background: var(--surface-subtle);
    overflow: hidden;
  }}

  .gauge-fill {{
    width: 100%;
    height: 100%;
    border-radius: 999px;
    transform-origin: left center;
    transition: transform 240ms var(--ease-out);
    will-change: transform;
  }}

  .gauge-c0 {{ background: #0F8C8C; }}
  .gauge-c1 {{ background: #2E63F1; }}
  .gauge-c2 {{ background: #C97A14; }}

  /* Benchmark Toolbar & Cards */
  .bench-toolbar {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 18px;
    padding: 12px 14px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 14px;
  }}

  .filter-group {{
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }}

  .filter-pill {{
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 6px 11px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--ink-2);
    font-family: inherit;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    font-variant-numeric: tabular-nums;
    transition: transform 140ms var(--ease-out), background-color 160ms ease, border-color 160ms ease, color 160ms ease;
  }}

  .filter-pill:active {{
    transform: scale(0.97);
  }}

  .filter-pill[aria-pressed="true"] {{
    background: #14130F;
    border-color: #14130F;
    color: #FFFFFF;
  }}

  .filter-count {{
    opacity: 0.75;
    font-weight: 500;
  }}

  .search-wrap {{
    position: relative;
    display: flex;
    align-items: center;
    min-width: 240px;
    flex: 0 1 320px;
  }}

  .search-input {{
    width: 100%;
    padding: 7px 32px 7px 12px;
    border-radius: 9px;
    border: 1px solid var(--border);
    background: var(--bg);
    color: var(--ink);
    font-family: inherit;
    font-size: 13px;
    transition: border-color 160ms ease, background-color 160ms ease;
  }}

  .search-input:focus {{
    outline: none;
    border-color: var(--indigo);
    background: var(--surface);
  }}

  .search-clear {{
    position: absolute;
    right: 6px;
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink-3);
    font-size: 14px;
    line-height: 1;
    padding: 4px 6px;
    cursor: pointer;
    border-radius: 6px;
  }}

  .bench-status {{
    font-size: 12px;
    color: var(--ink-2);
    margin-bottom: 14px;
    font-variant-numeric: tabular-nums;
  }}

  .bench-idx {{
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 700;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }}

  .bench-meta {{
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }}

  .bench-foot {{
    font-size: 12px;
    color: var(--ink-2);
  }}

  .bench-foot strong {{
    color: var(--ink);
  }}

  /* Collapsible benchmark data footer (timings, lint, check) */
  .bench-data {{
    border-top: 1px solid var(--border);
    padding-top: 8px;
    margin-top: auto;
  }}

  .bench-data > summary {{
    cursor: pointer;
    list-style: none;
    display: flex;
    align-items: center;
    gap: 7px;
    font-family: var(--font-mono);
    font-size: 10px;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--ink-3);
    padding: 2px 0;
  }}

  .bench-data > summary::-webkit-details-marker {{
    display: none;
  }}

  .bench-data > summary::before {{
    content: "▸";
    font-size: 10px;
    transition: transform 140ms var(--ease-out);
  }}

  .bench-data[open] > summary::before {{
    transform: rotate(90deg);
  }}

  .bench-data-body {{
    display: flex;
    flex-direction: column;
    gap: 5px;
    padding-top: 8px;
  }}

  .bench-result {{
    align-self: flex-start;
    font-size: 11px;
    font-weight: 600;
    padding: 2px 8px;
    border-radius: 999px;
    border: 1px solid transparent;
  }}

  .bench-result.match-ok {{
    background: #EDF7F2;
    border-color: #B3DFCA;
    color: #104E34;
  }}

  .bench-result.match-warn {{
    background: #FDF5E9;
    border-color: #F0D2A2;
    color: #854D09;
  }}

  .text-prose {{
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 16px;
  }}

  .text-prose-term {{
    font-weight: 700;
    font-size: 15px;
    color: var(--ink);
    margin-bottom: 6px;
  }}

  .text-prose p {{
    margin: 0;
    font-size: 13px;
    line-height: 1.55;
    color: var(--ink-2);
  }}

  .empty-state {{
    background: var(--surface);
    border: 1px dashed var(--border-strong);
    border-radius: var(--radius-card);
    padding: 36px 24px;
    text-align: center;
    color: var(--ink-2);
  }}

  .empty-state h2 {{
    margin: 0 0 8px;
    font-size: 16px;
    color: var(--ink);
  }}

  .empty-state p {{
    margin: 0;
    font-size: 13px;
  }}

  /* Hover states strictly gated for fine pointer devices */
  @media (hover: hover) and (pointer: fine) {{
    .view-tab:hover {{
      color: var(--ink);
    }}
    .ctrl-btn:hover:not([aria-pressed="true"]),
    .step-pill:hover:not([aria-pressed="true"]),
    .filter-pill:hover:not([aria-pressed="true"]) {{
      background: var(--surface-subtle);
      border-color: var(--border-strong);
      color: var(--ink);
    }}
    .ctrl-seg-btn:hover:not([aria-pressed="true"]) {{
      color: var(--ink);
    }}
    .studio-card:hover {{
      border-color: var(--border-strong);
      box-shadow: var(--elev-2);
      transform: translateY(-1px);
    }}
    .svg-stage[data-active-step] [data-step]:hover {{
      opacity: 0.78;
    }}
  }}

  /* Reduced motion: remove movement/rotation while preserving opacity/color cues */
  @media (prefers-reduced-motion: reduce) {{
    .svg-stage.is-reveal svg > g > *,
    .svg-stage.is-reveal [data-step],
    .svg-stage.is-reveal .hc-curve-line {{ animation: none !important; stroke-dashoffset: 0 !important; stroke-dasharray: none !important; }}
    .svg-stage.is-reveal .hc-area-fill {{ animation: none !important; opacity: 1 !important; }}
    .svg-stage.is-reveal [data-step] line,
    .svg-stage .is-new-part,
    .svg-stage .is-new-part > *,
    .view-panel.is-staggering .studio-card {{
      animation: none !important;
      opacity: 1 !important;
      transform: none !important;
      stroke-dashoffset: 0 !important;
    }}
    .view-switcher-overlay,
    .view-panel,
    .detail-inner,
    .mode-caption,
    .gauge-fill,
    .svg-stage .hc-gauge-fill,
    .svg-stage .hc-needle,
    .svg-stage .hc-flow-arrow,
    .svg-stage .hc-flow-line,
    .ctrl-btn,
    .ctrl-seg-btn,
    .step-pill,
    .filter-pill,
    .studio-card,
    .view-tab {{
      transition: opacity 160ms ease, color 160ms ease, background-color 160ms ease, border-color 160ms ease !important;
      transform: none !important;
      filter: none !important;
    }}
    .svg-stage[data-sim="on"] .hc-spin,
    .svg-stage[data-sim="on"] .hc-flow-line,
    .svg-stage[data-theme="thermal"] .hc-flow-line {{
      animation: none !important;
    }}
    .studio-card:hover {{
      transform: none !important;
    }}
  }}

  @media (max-width: 560px) {{
    .shell {{ padding: 18px 14px 48px; }}
    .spotlight-grid, .showcase-grid, .bench-grid {{ grid-template-columns: 1fr; }}
  }}
</style>
</head>
<body data-default-tab="{default_tab}">
<div class="shell">
  <header class="studio-header">
    <div class="brand">
      <div class="brand-row">
        <span class="brand-mark" aria-hidden="true">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round">
            <polygon points="12 2 21 7 21 17 12 22 3 17 3 7 12 2"></polygon>
            <polygon points="12 7 16.5 9.6 16.5 14.4 12 17 7.5 14.4 7.5 9.6 12 7" fill="currentColor" stroke="none"></polygon>
          </svg>
        </span>
        <h1>Honeycomb Interactive Studio</h1>
      </div>
      <p class="brand-sub">Isometric explanations that assemble, run themselves, and answer to a click.</p>
      <div class="stat-row">{"".join(stat_pills)}</div>
    </div>

    <div class="view-switcher" role="tablist" aria-label="Studio views" id="view-switcher">
      <button type="button" class="view-tab" role="tab" id="tab-showcase" data-tab="showcase" aria-selected="true">Interactive Showcase ({rich_count})</button>
      <button type="button" class="view-tab" role="tab" id="tab-benchmark" data-tab="benchmark" aria-selected="false">{bench_count}-Case Benchmark</button>
      <div class="view-switcher-overlay" id="view-switcher-overlay" aria-hidden="true">
        <span class="view-tab-copy">Interactive Showcase ({rich_count})</span>
        <span class="view-tab-copy">{bench_count}-Case Benchmark</span>
      </div>
    </div>
  </header>

  <main>
    <section id="panel-showcase" class="view-panel" role="tabpanel" aria-labelledby="tab-showcase">
      {showcase_inner}
    </section>

    <section id="panel-benchmark" class="view-panel" role="tabpanel" aria-labelledby="tab-benchmark" hidden>
      <div class="bench-toolbar">
        <div class="filter-group" role="group" aria-label="Filter benchmark cases by layout kind">
          {"".join(filter_pills)}
        </div>
        <div class="search-wrap">
          <input type="search" id="bench-search" class="search-input" placeholder="Search {bench_count} cases by term, concept, or check..." aria-label="Search benchmark cases" />
          <button type="button" id="bench-search-clear" class="search-clear" aria-label="Clear search" hidden>&times;</button>
        </div>
      </div>
      <div class="bench-status" id="bench-status">Showing {bench_count} of {bench_count} cases &middot; {bench_diagrams} diagrams &middot; {bench_matches}/{bench_count} layout match</div>
      <div class="bench-grid" id="bench-grid">
        {"".join(bench_html_list)}
      </div>
    </section>
  </main>
</div>

<script id="studio-data" type="application/json">{data_json}</script>
<script>
(() => {{
  'use strict';

  const DATA = JSON.parse(document.getElementById('studio-data').textContent || '{{}}');
  const switcher = document.getElementById('view-switcher');
  const overlay = document.getElementById('view-switcher-overlay');
  const tabs = Array.from(switcher.querySelectorAll('.view-tab'));
  const panels = {{
    showcase: document.getElementById('panel-showcase'),
    benchmark: document.getElementById('panel-benchmark'),
  }};

  const playTimers = new Map();
  let activeTab = document.body.dataset.defaultTab || 'showcase';
  const REDUCED_MOTION = Boolean(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

  /* ---- Arrival choreography: INK -> FRAME -> PARTS -> PINS -> BREATHE ---- */
  function revealStage(stage, onSettled) {{
    const settle = () => {{
      stage.classList.remove('is-reveal');
      stage.classList.add('is-settled');
      if (typeof onSettled === 'function') onSettled();
    }};
    if (stage._revealed) {{ stage.classList.add('is-settled'); if (typeof onSettled === 'function') onSettled(); return; }}
    stage._revealed = true;
    if (REDUCED_MOTION) {{ settle(); return; }}
    const root = stage.querySelector('svg > g') || stage.querySelector('svg g');
    if (!root) {{ settle(); return; }}
    let i = 0, p = 0;
    for (const el of root.children) {{
      const isPin = Boolean(el.matches && el.matches('[data-step]'));
      if (el.style && el.style.setProperty) el.style.setProperty('--i', String(Math.min(isPin ? p++ : i++, 12)));
      if (isPin) el.querySelectorAll('line,path').forEach(n => {{ try {{ n.setAttribute('pathLength', '1'); }} catch (_e) {{}} }});
    }}
    stage.classList.remove('is-reveal', 'is-settled');
    void stage.offsetWidth;
    stage.classList.add('is-reveal');
    clearTimeout(stage._revealT);
    stage._revealT = setTimeout(settle, 960);
  }}

  function simLabel(cardEl, info, on) {{
    const noun = (info && info.simNoun) || cardEl.dataset.simNoun || 'sim';
    return on ? `Pause ${{noun}}` : `Play ${{noun}}`;
  }}

  function autoStartSim(cardEl, info) {{
    if (REDUCED_MOTION) return;
    const stage = cardEl.querySelector('[data-role="svg-stage"]');
    if (!stage) return;
    const hasSim = Boolean(stage.querySelector('.hc-spin, .hc-flow-line')) || Boolean(info && info.hasSim);
    if (!hasSim) return;
    const modes = (info && info.modes) || [];
    const allow = modes.length < 2 || (modes[0] && modes[0].sim) || !modes.some(m => m.sim);
    if (!allow) return;
    if (stage.getAttribute('data-sim') !== 'on') {{
      stage.setAttribute('data-sim', 'on');
      const btn = cardEl.querySelector('[data-action="sim"]');
      if (btn) {{
        btn.setAttribute('aria-pressed', 'true');
        const lbl = btn.querySelector('.ctrl-label');
        if (lbl) lbl.textContent = simLabel(cardEl, info, true);
      }}
    }}
  }}

  function playPanelEntrance(tabName) {{
    const panel = panels[tabName];
    if (!panel) return;
    const cards = Array.from(panel.querySelectorAll('.studio-card')).filter(c => !c.hidden);
    panel.classList.remove('is-staggering');
    if (!REDUCED_MOTION) {{
      cards.forEach((c, i) => c.style.setProperty('--i', String(Math.min(i, 12))));
      void panel.offsetWidth;
      panel.classList.add('is-staggering');
      clearTimeout(panel._staggerT);
      panel._staggerT = setTimeout(() => panel.classList.remove('is-staggering'), 360 + 12 * 24 + 80);
    }}
    const stages = Array.from(panel.querySelectorAll('.svg-stage[data-role="svg-stage"]'));
    if (panel._revealIO) {{ panel._revealIO.disconnect(); panel._revealIO = null; }}
    const initStage = (stage, idx) => {{
      if (!stage.querySelector('svg')) return;
      const cardEl = stage.closest('.studio-card');
      const info = cardEl ? DATA[cardEl.dataset.cardId] : null;
      const heroStep = cardEl ? cardEl.dataset.heroStep : null;
      if (heroStep != null) {{
        stage.querySelectorAll('[data-step]').forEach(n => {{
          if (n.getAttribute('data-step') === heroStep) n.classList.add('is-hero');
        }});
        stage.querySelectorAll('[data-hero]').forEach(n => n.classList.add('is-hero'));
      }}
      const delay = Math.min(idx, 6) * 70;
      const run = () => revealStage(stage, () => autoStartSim(cardEl, info));
      if (delay > 0 && !REDUCED_MOTION) setTimeout(run, delay); else run();
    }};
    if (REDUCED_MOTION || !('IntersectionObserver' in window)) {{
      stages.forEach((stage, i) => initStage(stage, i));
      return;
    }}
    const io = new IntersectionObserver((entries) => {{
      entries.forEach((en) => {{
        if (!en.isIntersecting) return;
        const st = en.target;
        io.unobserve(st);
        initStage(st, Number(st.dataset.revealIdx || 0));
      }});
    }}, {{ rootMargin: '180px 0px' }});
    panel._revealIO = io;
    stages.forEach((stage, i) => {{ stage.dataset.revealIdx = String(i); io.observe(stage); }});
  }}

  // clearTimeout on a possibly-undefined handle is harmless; keep helper-free

  /* ---- 1. Clip-path Segmented View Switcher ---- */
  function updateTabClip(tabName, instant) {{
    const idx = tabs.findIndex(t => t.dataset.tab === tabName);
    const btn = tabs[idx >= 0 ? idx : 0];
    if (!btn || !overlay) return;
    const swRect = switcher.getBoundingClientRect();
    const bRect = btn.getBoundingClientRect();
    const innerW = swRect.width - 8;
    if (innerW <= 0) return;
    const leftPct = Math.max(0, ((bRect.left - swRect.left - 4) / innerW) * 100);
    const rightPct = Math.max(0, ((swRect.right - 4 - bRect.right) / innerW) * 100);
    if (instant) switcher.setAttribute('data-instant', 'true');
    else switcher.removeAttribute('data-instant');
    overlay.style.clipPath = `inset(0 ${{rightPct.toFixed(2)}}% 0 ${{leftPct.toFixed(2)}}% round 9px)`;
  }}

  function setActiveTab(tabName, instant = false) {{
    if (!panels[tabName]) return;
    activeTab = tabName;
    tabs.forEach(t => {{
      const isCur = t.dataset.tab === tabName;
      t.setAttribute('aria-selected', String(isCur));
      t.tabIndex = isCur ? 0 : -1;
    }});
    Object.entries(panels).forEach(([name, el]) => {{
      const show = name === tabName;
      if (show) {{
        el.hidden = false;
        if (!instant) {{
          el.classList.add('is-entering');
          requestAnimationFrame(() => {{
            requestAnimationFrame(() => el.classList.remove('is-entering'));
          }});
        }} else {{
          el.classList.remove('is-entering');
        }}
      }} else {{
        el.hidden = true;
      }}
    }});
    if (tabName !== 'showcase') stopAllPlayback();
    updateTabClip(tabName, instant);
    playPanelEntrance(tabName);
  }}

  tabs.forEach((btn, idx) => {{
    btn.addEventListener('click', () => setActiveTab(btn.dataset.tab, false));
    btn.addEventListener('keydown', (e) => {{
      if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {{
        e.preventDefault();
        const next = tabs[(idx + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length];
        next.focus();
        setActiveTab(next.dataset.tab, true);
      }}
    }});
  }});

  window.addEventListener('resize', () => updateTabClip(activeTab, true));
  setActiveTab(activeTab, true);

  /* ---- 2. Card Step Inspection, Telemetry & Playback ---- */
  function stopCardPlay(cardEl) {{
    const id = cardEl.dataset.cardId;
    if (playTimers.has(id)) {{
      clearInterval(playTimers.get(id));
      playTimers.delete(id);
    }}
    const playBtn = cardEl.querySelector('[data-action="play"]');
    if (playBtn) {{
      playBtn.setAttribute('aria-pressed', 'false');
      const glyph = playBtn.querySelector('.play-glyph');
      const lbl = playBtn.querySelector('.ctrl-label');
      if (glyph) glyph.innerHTML = '&#9654;';
      if (lbl) lbl.textContent = 'Step Through';
    }}
  }}

  function stopAllPlayback() {{
    playTimers.forEach((timerId) => clearInterval(timerId));
    playTimers.clear();
    document.querySelectorAll('[data-action="play"][aria-pressed="true"]').forEach(btn => {{
      btn.setAttribute('aria-pressed', 'false');
      const glyph = btn.querySelector('.play-glyph');
      const lbl = btn.querySelector('.ctrl-label');
      if (glyph) glyph.innerHTML = '&#9654;';
      if (lbl) lbl.textContent = 'Step Through';
    }});
  }}

  // Sonner principle #4: pause timers invisibly when tab is hidden
  document.addEventListener('visibilitychange', () => {{
    if (document.hidden) stopAllPlayback();
  }});

  function updateGauges(cardEl, info, stepIdx) {{
    if (!info || !info.gauges || !info.gauges.length) return;
    const idx = stepIdx >= 0 ? stepIdx : 0;
    const panel = cardEl.querySelector('[data-role="telemetry"]');
    if (panel) {{
      const stageEl = panel.querySelector('[data-role="telemetry-stage"]');
      const st = info.steps[idx];
      if (stageEl && st) {{
        stageEl.textContent = `Stage ${{idx + 1}} · ${{st.label || 'Step'}}`;
      }}
      info.gauges.forEach((g, gi) => {{
        const row = panel.querySelector(`[data-gauge-idx="${{gi}}"]`);
        if (!row) return;
        const vals = g.values || [];
        const rawV = vals.length ? vals[Math.min(idx, vals.length - 1)] : 0;
        const ratio = Math.max(0.02, Math.min(1, rawV / 100));
        const fill = row.querySelector('[data-role="gauge-fill"]');
        const valEl = row.querySelector('[data-role="gauge-val"]');
        if (fill) fill.style.transform = `scaleX(${{ratio.toFixed(4)}})`;
        if (valEl) valEl.textContent = g.unit ? `${{rawV}}${{g.unit}}` : `${{rawV}}%`;
      }});
    }}
    // Also sync any in-SVG [data-gauge] .hc-gauge-fill rects if exported by render.py
    const svgGauges = cardEl.querySelectorAll('.svg-stage [data-gauge]');
    svgGauges.forEach((gEl, gi) => {{
      const rawAttr = gEl.getAttribute('data-values');
      let rawV = null;
      if (rawAttr) {{
        const parts = rawAttr.split(',').map(Number).filter(n => !Number.isNaN(n));
        if (parts.length) rawV = parts[Math.min(idx, parts.length - 1)];
      }} else if (info.gauges[gi] && info.gauges[gi].values.length) {{
        const vals = info.gauges[gi].values;
        rawV = vals[Math.min(idx, vals.length - 1)];
      }}
      if (rawV !== null) {{
        const ratio = Math.max(0.02, Math.min(1, rawV / 100));
        const fill = gEl.querySelector('.hc-gauge-fill') || gEl;
        if (fill) fill.style.transform = `scaleX(${{ratio.toFixed(4)}})`;
      }}
    }});
    // Sync any in-SVG analog dial needle (.hc-needle[data-angles])
    cardEl.querySelectorAll('.svg-stage .hc-needle[data-angles]').forEach((nEl) => {{
      const angles = (nEl.getAttribute('data-angles') || '').split(',').map(Number).filter(n => !Number.isNaN(n));
      if (angles.length) {{
        const ang = angles[Math.min(idx, angles.length - 1)];
        nEl.style.transform = `rotate(${{ang}}deg)`;
      }}
    }});
  }}

  function setStep(cardEl, stepIdx, {{ instant = false, toggle = false }} = {{}}) {{
    const info = DATA[cardEl.dataset.cardId];
    if (!info || !info.steps.length) return;

    const stage = cardEl.querySelector('[data-role="svg-stage"]');
    const current = stage && stage.hasAttribute('data-active-step')
      ? Number(stage.getAttribute('data-active-step'))
      : -1;

    let nextIdx = stepIdx;
    if (toggle && current === stepIdx) nextIdx = -1;

    if (instant) cardEl.setAttribute('data-instant', 'true');
    else cardEl.removeAttribute('data-instant');

    if (stage) {{
      if (nextIdx >= 0) stage.setAttribute('data-active-step', String(nextIdx));
      else stage.removeAttribute('data-active-step');
    }}

    cardEl.querySelectorAll('[data-action="step"]').forEach(btn => {{
      const isCur = Number(btn.dataset.stepIdx) === nextIdx;
      btn.setAttribute('aria-pressed', String(isCur));
    }});

    const bar = cardEl.querySelector('[data-role="detail-bar"]');
    const inner = cardEl.querySelector('[data-role="detail-inner"]');
    const badge = cardEl.querySelector('[data-role="detail-badge"]');
    const title = cardEl.querySelector('[data-role="detail-title"]');
    const stat = cardEl.querySelector('[data-role="detail-stat"]');
    const body = cardEl.querySelector('[data-role="detail-body"]');

    const applyDetail = () => {{
      if (nextIdx >= 0 && info.steps[nextIdx]) {{
        const st = info.steps[nextIdx];
        if (bar) bar.setAttribute('data-empty', 'false');
        if (badge) badge.textContent = `Step ${{nextIdx + 1}} of ${{info.steps.length}}`;
        if (title) title.textContent = st.label || `Step ${{nextIdx + 1}}`;
        if (stat) {{
          if (st.stat) {{
            stat.textContent = st.stat;
            stat.hidden = false;
          }} else {{
            stat.hidden = true;
          }}
        }}
        if (body) body.textContent = st.body || '';
      }} else {{
        if (bar) bar.setAttribute('data-empty', 'true');
        if (badge) badge.textContent = 'Overview';
        if (title) title.textContent = `Click any step or press 1–${{info.steps.length}} to inspect`;
        if (stat) stat.hidden = true;
        if (body) body.textContent = 'Select a stage in the diagram above or press Step Through for a guided walkthrough.';
      }}
    }};

    if (!instant && inner && current !== nextIdx) {{
      inner.classList.add('is-swapping');
      setTimeout(() => {{
        applyDetail();
        inner.classList.remove('is-swapping');
      }}, 70);
    }} else {{
      if (inner) inner.classList.remove('is-swapping');
      applyDetail();
    }}

    updateGauges(cardEl, info, nextIdx);
  }}

  function setMode(cardEl, modeIdx) {{
    const info = DATA[cardEl.dataset.cardId];
    const mode = info?.modes?.[modeIdx];
    const stage = cardEl.querySelector('[data-role="svg-stage"]');
    cardEl.removeAttribute('data-instant');
    if (stage) {{
      stage.setAttribute('data-mode', String(modeIdx));
      stage.toggleAttribute('data-hide-interference', Boolean(mode?.hideInterference));
      if (mode) {{
        if (info.hasSim) {{
          stage.setAttribute('data-sim', mode.sim ? 'on' : 'off');
        }}
      }}
    }}
    cardEl.querySelectorAll('[data-action="mode"]').forEach(btn => {{
      btn.setAttribute('aria-pressed', String(Number(btn.dataset.modeIdx) === modeIdx));
    }});

    const cap = cardEl.querySelector('[data-role="mode-caption"]');
    const tag = cardEl.querySelector('[data-role="mode-tag"]');
    const txt = cardEl.querySelector('[data-role="mode-text"]');
    if (cap && mode) {{
      cap.classList.add('is-swapping');
      setTimeout(() => {{
        if (tag) tag.textContent = mode.name;
        if (txt) txt.textContent = mode.summary;
        cap.classList.remove('is-swapping');
      }}, 70);
    }}
  }}

  function toggleSim(cardEl, btn) {{
    const stage = cardEl.querySelector('[data-role="svg-stage"]');
    if (!stage) return;
    cardEl.removeAttribute('data-instant');
    const info = DATA[cardEl.dataset.cardId];
    const nextOn = stage.getAttribute('data-sim') !== 'on';
    stage.setAttribute('data-sim', nextOn ? 'on' : 'off');
    btn.setAttribute('aria-pressed', String(nextOn));
    const lbl = btn.querySelector('.ctrl-label');
    if (lbl) lbl.textContent = simLabel(cardEl, info, nextOn);
  }}

  function togglePlay(cardEl, btn) {{
    const id = cardEl.dataset.cardId;
    const info = DATA[id];
    if (!info || info.steps.length < 2) return;
    if (playTimers.has(id)) {{
      stopCardPlay(cardEl);
      return;
    }}
    cardEl.removeAttribute('data-instant');
    btn.setAttribute('aria-pressed', 'true');
    const glyph = btn.querySelector('.play-glyph');
    const lbl = btn.querySelector('.ctrl-label');
    if (glyph) glyph.innerHTML = '&#10074;&#10074;';
    if (lbl) lbl.textContent = 'Pause';

    const stage = cardEl.querySelector('[data-role="svg-stage"]');
    let cur = stage && stage.hasAttribute('data-active-step')
      ? Number(stage.getAttribute('data-active-step'))
      : -1;
    cur = (cur + 1) % info.steps.length;
    setStep(cardEl, cur, {{ instant: false, toggle: false }});

    const timer = setInterval(() => {{
      cur = (cur + 1) % info.steps.length;
      setStep(cardEl, cur, {{ instant: false, toggle: false }});
    }}, 1800);
    playTimers.set(id, timer);
  }}

  /* Event delegation across all cards */
  document.addEventListener('click', (e) => {{
    const cardEl = e.target.closest('.studio-card');
    if (!cardEl) return;

    const actionBtn = e.target.closest('[data-action]');
    if (actionBtn) {{
      const act = actionBtn.dataset.action;
      if (act === 'step') {{
        stopCardPlay(cardEl);
        setStep(cardEl, Number(actionBtn.dataset.stepIdx), {{ instant: false, toggle: true }});
      }} else if (act === 'mode') {{
        setMode(cardEl, Number(actionBtn.dataset.modeIdx));
      }} else if (act === 'sim') {{
        toggleSim(cardEl, actionBtn);
      }} else if (act === 'play') {{
        togglePlay(cardEl, actionBtn);
      }}
      return;
    }}

    const svgStep = e.target.closest('.svg-stage [data-step]');
    if (svgStep) {{
      const idx = Number(svgStep.getAttribute('data-step'));
      if (!Number.isNaN(idx)) {{
        stopCardPlay(cardEl);
        setStep(cardEl, idx, {{ instant: false, toggle: true }});
      }}
    }}
  }});

  /* Instant zero-animation keyboard navigation on focused cards */
  document.addEventListener('keydown', (e) => {{
    if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA')) return;
    const cardEl = document.activeElement && document.activeElement.closest('.studio-card');
    if (!cardEl) return;
    const info = DATA[cardEl.dataset.cardId];
    if (!info || !info.steps.length) return;

    const stage = cardEl.querySelector('[data-role="svg-stage"]');
    const cur = stage && stage.hasAttribute('data-active-step')
      ? Number(stage.getAttribute('data-active-step'))
      : -1;

    if (e.key === 'ArrowRight') {{
      e.preventDefault();
      stopCardPlay(cardEl);
      const next = cur < 0 ? 0 : (cur + 1) % info.steps.length;
      setStep(cardEl, next, {{ instant: true, toggle: false }});
    }} else if (e.key === 'ArrowLeft') {{
      e.preventDefault();
      stopCardPlay(cardEl);
      const next = cur <= 0 ? info.steps.length - 1 : cur - 1;
      setStep(cardEl, next, {{ instant: true, toggle: false }});
    }} else if (e.key === 'Escape') {{
      if (cur >= 0) {{
        e.preventDefault();
        stopCardPlay(cardEl);
        setStep(cardEl, -1, {{ instant: true, toggle: false }});
      }}
    }} else if (e.key >= '1' && e.key <= '9') {{
      const num = Number(e.key) - 1;
      if (num < info.steps.length) {{
        e.preventDefault();
        stopCardPlay(cardEl);
        setStep(cardEl, num, {{ instant: true, toggle: false }});
      }}
    }}
  }});

  /* ---- 3. 56-Case Benchmark Filter & Live Search (Instant) ---- */
  const filterBtns = Array.from(document.querySelectorAll('.filter-pill'));
  const searchInput = document.getElementById('bench-search');
  const searchClear = document.getElementById('bench-search-clear');
  const benchStatus = document.getElementById('bench-status');
  const benchCards = Array.from(document.querySelectorAll('.bench-card'));
  let activeFilter = 'ALL';

  function applyBenchFilter() {{
    const q = (searchInput ? searchInput.value : '').trim().toLowerCase();
    if (searchClear) searchClear.hidden = !q;
    let shown = 0;
    benchCards.forEach(card => {{
      const kindOk = activeFilter === 'ALL' || card.dataset.kind === activeFilter;
      const searchOk = !q || (card.dataset.search || '').includes(q);
      const vis = kindOk && searchOk;
      card.hidden = !vis;
      if (vis) shown++;
    }});
    if (benchStatus) {{
      benchStatus.textContent = `Showing ${{shown}} of ${{benchCards.length}} cases · {bench_diagrams} diagrams · {bench_matches}/{bench_count} layout match`;
    }}
  }}

  filterBtns.forEach(btn => {{
    btn.addEventListener('click', () => {{
      activeFilter = btn.dataset.filter || 'ALL';
      filterBtns.forEach(b => b.setAttribute('aria-pressed', String(b === btn)));
      applyBenchFilter();
    }});
  }});

  if (searchInput) {{
    searchInput.addEventListener('input', applyBenchFilter);
  }}
  if (searchClear) {{
    searchClear.addEventListener('click', () => {{
      searchInput.value = '';
      searchInput.focus();
      applyBenchFilter();
    }});
  }}
}})();
</script>
</body>
</html>
"""
    out_path.write_text(page, encoding='utf-8')
    return {
        'rich_count': rich_count,
        'bench_count': bench_count,
        'bench_matches': bench_matches,
        'bench_diagrams': bench_diagrams,
        'out_path': str(out_path),
    }


def main():
    args = sys.argv[1:]
    rich_path = args[0] if len(args) > 0 else None
    bench_path = args[1] if len(args) > 1 else None
    out_path = args[2] if len(args) > 2 else None
    info = build_studio(rich_path=rich_path, bench_path=bench_path, out_path=out_path)
    print(
        f"Built {info['out_path']} — {info['rich_count']} interactive showcase topics, "
        f"{info['bench_count']} benchmark cases ({info['bench_diagrams']} diagrams, "
        f"{info['bench_matches']}/{info['bench_count']} match)."
    )


if __name__ == '__main__':
    main()
