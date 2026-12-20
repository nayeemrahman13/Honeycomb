"""Tests for canvas_render.compile_variants (Worker C · SVG compilation)."""

import copy
import json
import math
import os
import re
import unittest
import xml.etree.ElementTree as ET

import svg_lint
import canvas_contract
from canvas_render import (
    ANSWER_W,
    CanvasRenderError,
    COMPACT_W,
    PIN_W,
    WIDE_W,
    compile_variants,
    validate_plan,
)

ROOT = os.path.dirname(os.path.abspath(__file__))
EVAL_FIXTURE_DIR = os.path.join(ROOT, 'fixtures', 'canvas', 'eval')

SVG_NS = '{http://www.w3.org/2000/svg}'
NUM_RE = re.compile(r'[-+]?\d*\.?\d+')


def _local(el):
    return el.tag.split('}')[-1] if isinstance(el.tag, str) else ''


def _find(root, name):
    return [el for el in root.iter() if _local(el) == name]


def _part_groups(root):
    out = {}
    for el in root.iter():
        if _local(el) == 'g' and 'data-part-id' in el.attrib:
            pid = el.attrib['data-part-id']
            assert pid not in out, f'duplicate part group {pid}'
            out[pid] = el
    return out


def _texts(el):
    return [''.join(t.itertext()) for t in _find(el, 'text')]


def _attrs(el, attr):
    return [t.attrib.get(attr) for t in _find(el, attr)]


def _rect_box(el):
    r = _find(el, 'rect')[0]
    return tuple(float(r.attrib[k]) for k in ('x', 'y', 'width', 'height'))


CACHE_PLAN = {
    'v': 1,
    'mode': 'scene',
    'answer': 'A pending fetch can put the old value back after invalidation.',
    'anchor': 'o15',
    'basis': 'illustration',
    'parts': [
        {'id': 'a', 'effect': 'none', 'op': 'lane', 'label': 'Reader', 'refs': [], 'sources': ['o14']},
        {'id': 'b', 'effect': 'none', 'op': 'lane', 'label': 'Invalidator', 'refs': [], 'sources': ['o20']},
        {'id': 'read', 'effect': 'observe', 'op': 'event', 'label': 'Fetch begins', 'refs': ['a'], 'sources': ['o14']},
        {'id': 'drop', 'effect': 'clear', 'op': 'event', 'label': 'Delete entry', 'refs': ['b'], 'sources': ['o20']},
        {'id': 'write', 'effect': 'put_observed', 'op': 'event', 'label': 'Store old result', 'refs': ['a'], 'sources': ['o15']},
        {'id': 'play', 'effect': 'none', 'op': 'stepper', 'label': 'Step through', 'refs': ['read', 'drop', 'write'], 'sources': []},
        {'id': 'order', 'effect': 'none', 'op': 'swap', 'label': 'Delete after write', 'refs': ['drop', 'write'], 'sources': []},
    ],
}


def mask_plan(row_node='t3', unavailable=('t4',)):
    """Contract-shaped causal mask: matrix axis nodes, mask future nodes, row select."""
    return {
        'v': 1,
        'mode': 'scene',
        'answer': 'Token 3 cannot attend to token 4.',
        'anchor': 'o1',
        'basis': 'source',
        'parts': [
            {'id': 't1', 'op': 'node', 'label': 'Token 1', 'refs': [], 'sources': []},
            {'id': 't2', 'op': 'node', 'label': 'Token 2', 'refs': [], 'sources': []},
            {'id': 't3', 'op': 'node', 'label': 'Token 3', 'refs': [], 'sources': []},
            {'id': 't4', 'op': 'node', 'label': 'Token 4', 'refs': [], 'sources': []},
            {'id': 'att', 'op': 'matrix', 'label': 'Causal attention', 'refs': ['t1', 't2', 't3', 't4'], 'sources': ['o1']},
            {'id': 'msk', 'op': 'mask', 'label': 'Future columns unavailable', 'refs': list(unavailable), 'sources': ['o1']},
            {'id': 'row', 'op': 'select', 'label': 'Change row', 'refs': [row_node], 'sources': ['o1']},
        ],
    }


def causal_plan():
    """The 5-token causal attention plan from fixtures/canvas/eval/causal-mask.json."""
    return {
        'v': 1,
        'mode': 'scene',
        'answer': 'No. In row 3, token 4 and all future columns are masked out and unavailable.',
        'anchor': 'ca3',
        'basis': 'source',
        'parts': [
            {'id': 't1', 'op': 'node', 'effect': 'none', 'label': 'token 1', 'refs': [], 'sources': ['ca1']},
            {'id': 't2', 'op': 'node', 'effect': 'none', 'label': 'token 2', 'refs': [], 'sources': ['ca1']},
            {'id': 't3', 'op': 'node', 'effect': 'none', 'label': 'token 3', 'refs': [], 'sources': ['ca1']},
            {'id': 't4', 'op': 'node', 'effect': 'none', 'label': 'token 4', 'refs': [], 'sources': ['ca1']},
            {'id': 't5', 'op': 'node', 'effect': 'none', 'label': 'token 5', 'refs': [], 'sources': ['ca1']},
            {'id': 'grid', 'op': 'matrix', 'effect': 'none', 'label': 'Causal attention mask',
             'refs': ['t1', 't2', 't3', 't4', 't5'], 'sources': ['ca2', 'ca3']},
            {'id': 'mask', 'op': 'mask', 'effect': 'none', 'label': 'Future columns unavailable',
             'refs': ['t4', 't5'], 'sources': ['ca3', 'ca4']},
            {'id': 'rows', 'op': 'select', 'effect': 'none', 'label': 'Change row',
             'refs': ['t3'], 'sources': ['ca3']},
        ],
    }


def cycle_plan():
    return {
        'v': 1,
        'mode': 'scene',
        'answer': 'Refrigerant carries heat around a closed loop.',
        'anchor': 's1',
        'basis': 'illustration',
        'parts': [
            {'id': 'evap', 'op': 'node', 'label': 'Evaporator', 'refs': [], 'sources': ['s1']},
            {'id': 'comp', 'op': 'node', 'label': 'Compressor', 'refs': [], 'sources': ['s2']},
            {'id': 'cond', 'op': 'node', 'label': 'Condenser', 'refs': [], 'sources': ['s3']},
            {'id': 'valve', 'op': 'node', 'label': 'Expansion valve', 'refs': [], 'sources': ['s4']},
            {'id': 'e1', 'op': 'edge', 'label': 'vapor', 'refs': ['evap', 'comp'], 'sources': []},
            {'id': 'e2', 'op': 'edge', 'label': '', 'refs': ['comp', 'cond'], 'sources': []},
            {'id': 'e3', 'op': 'edge', 'label': 'liquid', 'refs': ['cond', 'valve'], 'sources': []},
            {'id': 'e4', 'op': 'edge', 'label': '', 'refs': ['valve', 'evap'], 'sources': []},
            {'id': 'sel', 'op': 'select', 'label': 'Heat enters here', 'refs': ['evap'], 'sources': ['s1']},
        ],
    }


def dag_plan():
    return {
        'v': 1,
        'mode': 'scene',
        'answer': 'Tiles move from HBM to SRAM and back to the output.',
        'anchor': 'o1',
        'basis': 'inference',
        'parts': [
            {'id': 'hbm', 'op': 'node', 'label': 'HBM', 'refs': [], 'sources': []},
            {'id': 'sram', 'op': 'node', 'label': 'SRAM tile', 'refs': [], 'sources': []},
            {'id': 'out', 'op': 'node', 'label': 'Output', 'refs': [], 'sources': []},
            {'id': 'load', 'op': 'edge', 'label': 'load', 'refs': ['hbm', 'sram'], 'sources': []},
            {'id': 'store', 'op': 'edge', 'label': 'store', 'refs': ['sram', 'out'], 'sources': []},
            {'id': 'mark', 'op': 'select', 'label': '', 'refs': ['sram'], 'sources': []},
        ],
    }


def _assert_clean(testcase, variants):
    testcase.assertTrue(variants)
    for v in variants:
        testcase.assertEqual(set(v.keys()), {'layout', 'width', 'height', 'svg'})
        testcase.assertIsInstance(v['svg'], str)
        testcase.assertEqual(svg_lint.lint_svg(v['svg']), [],
                             f"lint failed for {v['layout']}: {svg_lint.lint_svg(v['svg'])}")
        root = ET.fromstring(v['svg'])
        testcase.assertEqual(root.attrib['width'], str(v['width']))
        testcase.assertEqual(root.attrib['height'], str(v['height']))
        testcase.assertEqual(root.attrib['viewBox'], f"0 0 {v['width']} {v['height']}")
        ids = [el.attrib['id'] for el in root.iter() if 'id' in el.attrib]
        testcase.assertEqual(len(ids), len(set(ids)), 'duplicate ids in variant')
        defined = set(ids)
        for ref in re.findall(r'url\(#([^)]+)\)', v['svg']):
            testcase.assertIn(ref, defined, f'unresolved local reference #{ref}')


class CacheRaceTests(unittest.TestCase):
    def setUp(self):
        self.variants = compile_variants(CACHE_PLAN, 's1')
        self.by_layout = {v['layout']: v for v in self.variants}

    def test_compact_and_wide_variants_lint(self):
        self.assertEqual([v['layout'] for v in self.variants], ['compact', 'wide'])
        _assert_clean(self, self.variants)
        self.assertEqual(self.by_layout['compact']['width'], int(COMPACT_W))
        self.assertEqual(self.by_layout['wide']['width'], int(WIDE_W))

    def test_timeline_lanes_events_stepper_swap(self):
        for v in self.variants:
            root = ET.fromstring(v['svg'])
            groups = _part_groups(root)
            self.assertEqual(set(groups), {'a', 'b', 'read', 'drop', 'write', 'play', 'order'})
            for g in groups.values():
                self.assertEqual(g.attrib.get('data-op'), next(
                    p['op'] for p in CACHE_PLAN['parts'] if p['id'] == g.attrib['data-part-id']))
            # Lanes: row backgrounds with lane labels and alternating rows
            a_box = _rect_box(groups['a'])
            b_box = _rect_box(groups['b'])
            self.assertLessEqual(a_box[1] + a_box[3], b_box[1])
            self.assertIn('Reader', _texts(groups['a']))
            self.assertIn('Invalidator', _texts(groups['b']))
            # Events: pill rects sitting inside their lane rows, ordered left to right
            boxes = {}
            for eid, lane, effect in (('read', 'a', 'observe'), ('drop', 'b', 'clear'), ('write', 'a', 'put_observed')):
                g = groups[eid]
                self.assertEqual(g.attrib['data-effect'], effect)
                self.assertEqual(g.attrib['data-lane'], lane)
                box = _rect_box(g)
                boxes[eid] = box
                lane_box = _rect_box(groups[lane])
                self.assertGreaterEqual(box[1], lane_box[1])
                self.assertLessEqual(box[1] + box[3], lane_box[1] + lane_box[3] + 0.01)
            self.assertLess(boxes['read'][0], boxes['drop'][0])
            self.assertLess(boxes['drop'][0], boxes['write'][0])
            self.assertIn_any_text(groups['write'], 'PUT OLD')
            self.assertIn('CLEAR', _texts(groups['drop']))
            # Stepper: transport row with play glyph + three numbered buttons
            play = groups['play']
            self.assertEqual(play.attrib['data-refs'], 'read drop write')
            self.assertEqual(len(_find(play, 'polygon')), 1)
            self.assertEqual(len(_find(play, 'circle')), 3)
            play_texts = _texts(play)
            for n in ('1', '2', '3'):
                self.assertIn(n, play_texts)
            self.assertTrue(any(t.startswith('Fetch') for t in play_texts))
            self.assertTrue(any(t.startswith('Store') for t in play_texts))
            # Swap: two event chips with a bidirectional arrow between them
            swap = groups['order']
            self.assertEqual(swap.attrib['data-refs'], 'drop write')
            chips = [r for r in _find(swap, 'rect')]
            self.assertEqual(len(chips), 2)
            self.assertLess(float(chips[0].attrib['x']), float(chips[1].attrib['x']))
            arrows = [ln for ln in _find(swap, 'line') if 'marker-end' in ln.attrib]
            self.assertEqual(len(arrows), 2)
            self.assertIn('Delete entry', _texts(swap))
            self.assertIn('Store old result', _texts(swap))
            # Distinct geometry per op: lane/event/stepper/swap each have their own shape mix
            self.assertTrue(_find(groups['a'], 'rect'))
            self.assertTrue(_find(groups['read'], 'rect'))
            self.assertTrue(_find(groups['play'], 'circle'))
            self.assertTrue(_find(groups['order'], 'line'))

    def assertIn_any_text(self, el, needle):
        self.assertTrue(any(needle in t for t in _texts(el)), f'{needle!r} not in {_texts(el)}')

    def test_sources_attributes_mark_source_blocks(self):
        for v in self.variants:
            root = ET.fromstring(v['svg'])
            groups = _part_groups(root)
            self.assertEqual(groups['a'].attrib.get('data-sources'), 'o14')
            self.assertEqual(groups['b'].attrib.get('data-sources'), 'o20')
            self.assertEqual(groups['read'].attrib.get('data-sources'), 'o14')
            self.assertEqual(groups['drop'].attrib.get('data-sources'), 'o20')
            self.assertEqual(groups['write'].attrib.get('data-sources'), 'o15')
            self.assertNotIn('data-sources', groups['play'].attrib)
            self.assertEqual(root.attrib.get('data-sources'), 'o14 o15 o20')

    def test_a11y_and_basis_marking(self):
        for v in self.variants:
            root = ET.fromstring(v['svg'])
            self.assertEqual(root.attrib['role'], 'img')
            self.assertEqual(root.attrib['aria-labelledby'], 'title desc')
            self.assertEqual(root.attrib['data-basis'], 'illustration')
            title = _find(root, 'title')[0]
            desc = _find(root, 'desc')[0]
            self.assertEqual(title.attrib['id'], 'title')
            self.assertEqual(desc.attrib['id'], 'desc')
            self.assertIn('pending fetch', ''.join(title.itertext()))
            self.assertIn('illustration', ''.join(desc.itertext()))
            # Illustrative plans carry a visible basis badge, not just an attribute
            self.assertIn('ILLUSTRATION', _texts(root))

    def test_scoped_defs_ids_and_no_forbidden_markup(self):
        a = self.by_layout['compact']['svg']
        b = self.by_layout['wide']['svg']

        def ids_of(svg):
            root = ET.fromstring(svg)
            return {el.attrib['id'] for el in root.iter() if 'id' in el.attrib} - {'title', 'desc'}

        defs_a = ids_of(a)
        defs_b = ids_of(b)
        self.assertTrue(defs_a and defs_b)
        self.assertTrue(defs_a.isdisjoint(defs_b), 'defs ids must not collide across variants')
        for i in defs_a:
            self.assertTrue(i.startswith('hc-s1-'), i)
        other = compile_variants(CACHE_PLAN, 's2')[0]['svg']
        other_defs = ids_of(other)
        self.assertTrue(defs_a.isdisjoint(other_defs), 'defs ids must be scoped per scene')
        for svg in (a, b, other):
            for bad in ('<script', '<foreignObject', '<style', ' style=', 'javascript:'):
                self.assertNotIn(bad, svg)
            body = svg.replace('xmlns="http://www.w3.org/2000/svg"', '')
            self.assertNotIn('http://', body)
            self.assertNotIn('https://', body)
            root = ET.fromstring(svg)
            for el in root.iter():
                for k, val in el.attrib.items():
                    self.assertFalse(k.lower().startswith('on'), k)
                    self.assertNotEqual(k.lower(), 'style')
                    if k in ('href', 'src'):
                        self.assertTrue(val.startswith('#'), f'external {k}={val}')

    def test_compact_and_wide_differ(self):
        a, b = self.variants
        self.assertNotEqual(a['width'], b['width'])
        self.assertNotEqual(a['svg'], b['svg'])
        self.assertIn('data-layout="compact"', a['svg'])
        self.assertIn('data-layout="wide"', b['svg'])

    def test_deterministic_output(self):
        again = compile_variants(copy.deepcopy(CACHE_PLAN), 's1')
        self.assertEqual(self.variants, again)
        # validate_plan does not mutate the input
        plan_copy = copy.deepcopy(CACHE_PLAN)
        compile_variants(plan_copy, 's1')
        self.assertEqual(plan_copy, CACHE_PLAN)

    def test_source_ids_validation(self):
        ok = compile_variants(CACHE_PLAN, 's1', source_ids=['o14', 'o15', 'o20'])
        self.assertEqual(ok, self.variants)
        with self.assertRaises(CanvasRenderError):
            compile_variants(CACHE_PLAN, 's1', source_ids=['o14', 'o15'])


class MatrixMaskTests(unittest.TestCase):
    def test_masked_row_marks_future_columns_unavailable(self):
        variants = compile_variants(mask_plan('t3', ('t4',)), 'attn-3')
        self.assertEqual([v['layout'] for v in variants], ['compact', 'wide'])
        _assert_clean(self, variants)
        for v in variants:
            root = ET.fromstring(v['svg'])
            groups = _part_groups(root)
            self.assertEqual(set(groups), {'t1', 't2', 't3', 't4', 'att', 'msk', 'row'})
            # Node labels are axis labels only: no graph geometry is emitted.
            self.assertFalse(any(_local(el) == 'g' and 'data-graph' in el.attrib for el in root.iter()))
            self.assertIn('MASKED MATRIX', _texts(root))
            mat = groups['att']
            self.assertEqual(mat.attrib['data-refs'], 't1 t2 t3 t4')
            self.assertEqual(mat.attrib.get('data-sources'), 'o1')
            cells = {}
            for r in _find(mat, 'rect'):
                if 'data-state' in r.attrib:
                    key = (int(r.attrib['data-row']), int(r.attrib['data-col']))
                    cells[key] = r
                    self.assertEqual(r.attrib['data-state'], 'allowed')
            self.assertEqual(len(cells), 16)
            # Ordered labels on both axes (column labels above, row labels left).
            mat_texts = _texts(mat)
            for label in ('Token 1', 'Token 2', 'Token 3', 'Token 4'):
                self.assertTrue(any(label in t for t in mat_texts))
            # Mask group: future node t4 is unavailable, marked on the selected row 2.
            msk = groups['msk']
            self.assertEqual(msk.attrib['data-matrix'], 'att')
            self.assertEqual(msk.attrib['data-unavailable'], 't4')
            self.assertEqual(msk.attrib['data-row'], '2')
            self.assertEqual(msk.attrib['data-row-node'], 't3')
            self.assertEqual(msk.attrib.get('data-sources'), 'o1')
            unavail = [r for r in _find(msk, 'rect') if r.attrib.get('data-state') == 'unavailable']
            self.assertEqual([(r.attrib['data-row'], r.attrib['data-col']) for r in unavail], [('2', '3')])
            cell = unavail[0]
            self.assertTrue(cell.attrib['fill'].startswith('url(#'))
            self.assertIn('hatch', cell.attrib['fill'])
            hatch_id = cell.attrib['fill'][5:-1]
            self.assertIn(f'id="{hatch_id}"', v['svg'])
            # The hatched cell sits exactly where the allowed row-2 col-3 cell sits.
            allowed = cells[(2, 3)]
            for k in ('x', 'y', 'width', 'height'):
                self.assertAlmostEqual(float(cell.attrib[k]), float(allowed.attrib[k]), places=1)
            # Cells in earlier columns / other rows are not hatched.
            for (r, c), allowed_cell in cells.items():
                if not (r == 2 and c == 3):
                    self.assertNotIn('url(', allowed_cell.attrib.get('fill', ''))
            # Never presented as measured weights: no numeric cell text anywhere.
            for t in _texts(msk):
                self.assertFalse(re.fullmatch(r'[0-9.]+', t.strip()), t)
            self.assertTrue(any('not attention weights' in t for t in _texts(msk)))
            # Select part highlights the chosen row and carries the row control label.
            sel = groups['row']
            self.assertEqual(sel.attrib['data-role'], 'row')
            self.assertEqual(sel.attrib['data-target'], 't3')
            self.assertEqual(sel.attrib['data-row'], '2')
            self.assertIn('Change row', _texts(sel))
            frame = [r for r in _find(sel, 'rect')
                     if r.attrib.get('fill') == 'none' and r.attrib.get('stroke') == '#2E63F1'
                     and float(r.attrib['width']) > float(cell.attrib['width'])]
            self.assertEqual(len(frame), 1)
            # Frame wraps the selected row (same y as row-2 cells, spans grid width).
            self.assertLess(float(frame[0].attrib['y']), float(cells[(2, 0)].attrib['y']))
            self.assertGreater(float(frame[0].attrib['width']), float(cells[(2, 0)].attrib['width']))
            # A dashed boundary separates the allowed columns from the masked ones.
            dashed = [ln for ln in _find(msk, 'line') if ln.attrib.get('stroke-dasharray')]
            self.assertEqual(len(dashed), 1)

    def test_causal_mask_fixture_plan(self):
        variants = compile_variants(causal_plan(), 'causal-3')
        _assert_clean(self, variants)
        root = ET.fromstring(variants[0]['svg'])
        groups = _part_groups(root)
        self.assertEqual(set(groups), {'t1', 't2', 't3', 't4', 't5', 'grid', 'mask', 'rows'})
        self.assertEqual(groups['mask'].attrib['data-row'], '2')
        unavail = sorted((int(r.attrib['data-row']), int(r.attrib['data-col']))
                         for r in _find(groups['mask'], 'rect')
                         if r.attrib.get('data-state') == 'unavailable')
        self.assertEqual(unavail, [(2, 3), (2, 4)])
        self.assertEqual(groups['rows'].attrib['data-target'], 't3')
        texts = _texts(groups['grid']) + _texts(groups['mask']) + _texts(groups['rows'])
        self.assertTrue(any('token 4' in t.lower() for t in texts))
        self.assertTrue(any('change row' in t.lower() for t in texts))

    def test_mask_without_row_selection_marks_whole_column(self):
        plan = mask_plan('t1', ('t4',))
        # Replace the single-node row select with a multi-node select.
        plan['parts'][-1] = {'id': 'row', 'op': 'select', 'label': 'Row', 'refs': ['t1', 't2'], 'sources': []}
        variants = compile_variants(plan, 'attn-3')
        _assert_clean(self, variants)
        root = ET.fromstring(variants[0]['svg'])
        groups = _part_groups(root)
        self.assertNotIn('data-row', groups['msk'].attrib)
        unavail = sorted((int(r.attrib['data-row']), int(r.attrib['data-col']))
                         for r in _find(groups['msk'], 'rect')
                         if r.attrib.get('data-state') == 'unavailable')
        self.assertEqual(unavail, [(0, 3), (1, 3), (2, 3), (3, 3)])
        # Multi-node select is a row control without a specific selected row.
        self.assertEqual(groups['row'].attrib['data-role'], 'row')
        self.assertEqual(groups['row'].attrib['data-refs'], 't1 t2')
        self.assertNotIn('data-row', groups['row'].attrib)
        self.assertIn('Row', _texts(groups['row']))

    def test_mask_on_first_and_other_rows(self):
        first = compile_variants(mask_plan('t1', ('t2', 't3', 't4')), 'attn-3')[0]
        root = ET.fromstring(first['svg'])
        groups = _part_groups(root)
        unavail = sorted((int(r.attrib['data-row']), int(r.attrib['data-col']))
                         for r in _find(groups['msk'], 'rect')
                         if r.attrib.get('data-state') == 'unavailable')
        self.assertEqual(unavail, [(0, 1), (0, 2), (0, 3)])
        # Masking a column before the selected row still hatches only that cell.
        other = compile_variants(mask_plan('t4', ('t2',)), 'attn-3')[0]
        root = ET.fromstring(other['svg'])
        groups = _part_groups(root)
        unavail = [(int(r.attrib['data-row']), int(r.attrib['data-col']))
                   for r in _find(groups['msk'], 'rect')
                   if r.attrib.get('data-state') == 'unavailable']
        self.assertEqual(unavail, [(3, 1)])

    def test_matrix_never_uses_numeric_cells(self):
        v = compile_variants(mask_plan('t2', ('t3', 't4')), 'attn-3')[0]
        root = ET.fromstring(v['svg'])
        mat = _part_groups(root)['att']
        for t in _texts(mat):
            self.assertNotRegex(t, r'\d+\s*%|\d\.\d+')
        # Cells themselves are plain rects with no numeric content or weights.
        for r in _find(mat, 'rect'):
            self.assertEqual(list(r), [])
            for attr in ('data-value', 'data-weight', 'opacity', 'fill-opacity'):
                self.assertNotIn(attr, r.attrib)


class MatrixOwnershipTests(unittest.TestCase):
    """Matrix owns the interactive row group; mask/select are its annotations
    (see canvas_contract.py and the canvas_render.py module docstring)."""

    def test_orphan_mask_rejected(self):
        plan = mask_plan()
        plan['parts'] = [p for p in plan['parts'] if p['op'] != 'matrix']
        with self.assertRaisesRegex(CanvasRenderError, 'must belong to a matrix'):
            compile_variants(plan, 'attn-3')

    def test_partial_select_rejected(self):
        # Some refs label the matrix, others do not: ambiguous ownership.
        plan = mask_plan()
        plan['parts'][-1] = {'id': 'mix', 'op': 'select', 'label': 'Mixed', 'refs': ['t1', 't9x'], 'sources': []}
        plan['parts'].insert(4, {'id': 't9x', 'op': 'node', 'label': 'Outside', 'refs': [], 'sources': []})
        with self.assertRaisesRegex(CanvasRenderError, 'partially overlaps matrix labels'):
            compile_variants(plan, 'attn-3')

    def test_select_must_reference_nodes(self):
        plan = mask_plan()
        plan['parts'][-1] = {'id': 'row', 'op': 'select', 'label': 'Row', 'refs': ['att'], 'sources': []}
        with self.assertRaisesRegex(CanvasRenderError, 'select may only reference nodes'):
            compile_variants(plan, 'attn-3')

    def test_highlight_select_without_matrix_still_renders(self):
        # A select referencing no matrix labels is a standalone highlight.
        plan = mask_plan()
        plan['parts'] = [p for p in plan['parts'] if p['op'] not in ('matrix', 'mask')]
        variants = compile_variants(plan, 'attn-3')
        _assert_clean(self, variants)
        root = ET.fromstring(variants[0]['svg'])
        sel = _part_groups(root)['row']
        self.assertNotIn('data-matrix', sel.attrib)
        self.assertEqual(sel.attrib.get('data-target'), 't3')

    def test_rendered_svg_exposes_owner_mapping(self):
        variants = compile_variants(mask_plan('t3', ('t4',)), 'attn-3')
        _assert_clean(self, variants)
        for v in variants:
            root = ET.fromstring(v['svg'])
            groups = _part_groups(root)
            mat = groups['att']
            # Matrix group declares the row group and lists its annotations.
            self.assertEqual(mat.attrib['data-op'], 'matrix')
            self.assertEqual(mat.attrib.get('data-annotations'), 'msk row')
            # Each annotation names its owning matrix.
            self.assertEqual(groups['msk'].attrib['data-matrix'], 'att')
            self.assertEqual(groups['msk'].attrib['data-op'], 'mask')
            self.assertEqual(groups['row'].attrib['data-matrix'], 'att')
            self.assertEqual(groups['row'].attrib['data-role'], 'row')
            self.assertEqual(groups['row'].attrib['data-target'], 't3')

    def test_matrix_without_annotations_omits_attribute(self):
        plan = mask_plan()
        plan['parts'] = [p for p in plan['parts'] if p['op'] not in ('mask', 'select')]
        variants = compile_variants(plan, 'attn-3')
        _assert_clean(self, variants)
        root = ET.fromstring(variants[0]['svg'])
        mat = _part_groups(root)['att']
        self.assertNotIn('data-annotations', mat.attrib)

    def test_causal_mask_eval_fixtures_compile(self):
        for name in ('causal-mask.json', 'causal-mask-shuffled.json'):
            with self.subTest(fixture=name):
                with open(os.path.join(EVAL_FIXTURE_DIR, name), 'r', encoding='utf-8') as fh:
                    case = json.load(fh)
                source_ids = [b['id'] for b in case['source_blocks']]
                finals = [e for e in case['streams']['candidate_reference']['events']
                          if e.get('type') == 'scene_update' and e.get('final')]
                self.assertEqual(len(finals), 1)
                plan = finals[0]['plan']
                # The fixture plan is contract-valid with ownership enforced.
                chk = canvas_contract.validate_plan(plan, source_ids=source_ids, verified_crop=True)
                self.assertTrue(chk['ok'], chk['errors'])
                variants = compile_variants(plan, case['id'], source_ids=source_ids)
                _assert_clean(self, variants)
                root = ET.fromstring(variants[0]['svg'])
                groups = _part_groups(root)
                self.assertEqual(groups['grid'].attrib.get('data-annotations'), 'mask rows')
                self.assertEqual(groups['mask'].attrib['data-matrix'], 'grid')
                self.assertEqual(groups['rows'].attrib['data-matrix'], 'grid')
                self.assertEqual(groups['rows'].attrib.get('data-role'), 'row')


class GraphCycleTests(unittest.TestCase):
    def test_cycle_renders_closed_loop(self):
        variants = compile_variants(cycle_plan(), 'thermal-1')
        self.assertEqual([v['layout'] for v in variants], ['compact', 'wide'])
        _assert_clean(self, variants)
        for v in variants:
            root = ET.fromstring(v['svg'])
            wrapper = [g for g in root.iter() if _local(g) == 'g' and 'data-graph' in g.attrib]
            self.assertEqual(len(wrapper), 1)
            self.assertEqual(wrapper[0].attrib['data-graph'], 'cycle')
            self.assertEqual(wrapper[0].attrib.get('data-cycle'), 'true')
            self.assertIn('CLOSED LOOP', _texts(root))
            groups = _part_groups(root)
            node_ids = ['evap', 'comp', 'cond', 'valve']
            edge_ids = ['e1', 'e2', 'e3', 'e4']
            for nid in node_ids:
                self.assertEqual(groups[nid].attrib['data-op'], 'node')
            # Node centers all lie on one circle.
            centers = {}
            for nid in node_ids:
                x, y, w, h = _rect_box(groups[nid])
                centers[nid] = (x + w / 2.0, y + h / 2.0)
            cx = sum(p[0] for p in centers.values()) / 4.0
            cy = sum(p[1] for p in centers.values()) / 4.0
            radii = [math.hypot(centers[n][0] - cx, centers[n][1] - cy) for n in node_ids]
            for r in radii:
                self.assertAlmostEqual(r, radii[0], delta=1.0)
            ring_r = radii[0]
            # Edges chain into one directed cycle covering all nodes.
            nxt = {}
            arcs = []
            for eid in edge_ids:
                g = groups[eid]
                self.assertEqual(g.attrib['data-op'], 'edge')
                nxt[g.attrib['data-from']] = g.attrib['data-to']
                path = _find(g, 'path')[0]
                d = path.attrib['d']
                self.assertIn('A', d)
                self.assertIn('marker-end', path.attrib)
                nums = [float(x) for x in NUM_RE.findall(d)]
                # M sx,sy A rx,ry rot large sweep ex,ey -> 9 numbers
                self.assertEqual(len(nums), 9, d)
                sx, sy, ar, ex, ey = nums[0], nums[1], nums[2], nums[7], nums[8]
                self.assertAlmostEqual(ar, ring_r, delta=1.0)
                self.assertAlmostEqual(math.hypot(sx - cx, sy - cy), ring_r, delta=1.5)
                self.assertAlmostEqual(math.hypot(ex - cx, ey - cy), ring_r, delta=1.5)
                self.assertEqual(nums[6], 1.0, 'ring arcs must sweep clockwise')
                a0 = math.atan2(sy - cy, sx - cx)
                a1 = math.atan2(ey - cy, ex - cx)
                span = (a1 - a0) % (2 * math.pi)
                arcs.append((g.attrib['data-from'], g.attrib['data-to'], span, eid))
            self.assertEqual(nxt, {'evap': 'comp', 'comp': 'cond', 'cond': 'valve', 'valve': 'evap'})
            # Arcs plus the node-sized gaps between them close the full ring.
            by_from = {a[0]: a for a in arcs}
            ordered = []
            cur = 'evap'
            for _ in range(4):
                ordered.append(by_from[cur])
                cur = by_from[cur][1]
            self.assertEqual(cur, 'evap')
            gap_sum = 0.0
            for i in range(4):
                g = groups[ordered[i][3]]
                d = _find(g, 'path')[0].attrib['d']
                nums = [float(x) for x in NUM_RE.findall(d)]
                a0 = math.atan2(nums[1] - cy, nums[0] - cx)
                a1 = math.atan2(nums[8] - cy, nums[7] - cx)
                span = (a1 - a0) % (2 * math.pi)
                next_g = groups[ordered[(i + 1) % 4][3]]
                nd = _find(next_g, 'path')[0].attrib['d']
                nn = [float(x) for x in NUM_RE.findall(nd)]
                na0 = math.atan2(nn[1] - cy, nn[0] - cx)
                gap = (na0 - (a0 + span)) % (2 * math.pi)
                self.assertGreater(gap, 0.0)
                self.assertLess(gap, 1.2, 'gap between ring arcs must stay node-sized')
                gap_sum += gap
            self.assertAlmostEqual(sum(a[2] for a in arcs) + gap_sum, 2 * math.pi, delta=0.05)
            # Select highlight wraps the evaporator node in a distinct frame.
            sel = groups['sel']
            self.assertEqual(sel.attrib['data-op'], 'select')
            self.assertEqual(sel.attrib['data-target'], 'evap')
            frame = _find(sel, 'rect')[0]
            self.assertEqual(frame.attrib['stroke'], '#7B4FD1')
            ex, ey, ew, eh = _rect_box(groups['evap'])
            fx, fy, fw, fh = (float(frame.attrib[k]) for k in ('x', 'y', 'width', 'height'))
            self.assertLess(fx, ex)
            self.assertLess(fy, ey)
            self.assertGreater(fx + fw, ex + ew)
            self.assertGreater(fy + fh, ey + eh)
            self.assertEqual(groups['evap'].attrib.get('data-sources'), 's1')

    def test_two_node_cycle_is_closed_loop(self):
        plan = {
            'v': 1, 'mode': 'scene', 'answer': 'Ping pong.', 'anchor': 'o1', 'basis': 'source',
            'parts': [
                {'id': 'a', 'op': 'node', 'label': 'A', 'refs': [], 'sources': []},
                {'id': 'b', 'op': 'node', 'label': 'B', 'refs': [], 'sources': []},
                {'id': 'e1', 'op': 'edge', 'label': '', 'refs': ['a', 'b'], 'sources': []},
                {'id': 'e2', 'op': 'edge', 'label': '', 'refs': ['b', 'a'], 'sources': []},
            ],
        }
        variants = compile_variants(plan, 'two')
        _assert_clean(self, variants)
        root = ET.fromstring(variants[0]['svg'])
        self.assertTrue(any(_local(el) == 'g' and el.attrib.get('data-cycle') == 'true' for el in root.iter()))
        groups = _part_groups(root)
        for eid in ('e1', 'e2'):
            d = _find(groups[eid], 'path')[0].attrib['d']
            self.assertIn('Q', d)
        # The two curves bulge to opposite sides (control x of e1 < control x of e2).
        d1 = [float(x) for x in NUM_RE.findall(_find(groups['e1'], 'path')[0].attrib['d'])]
        d2 = [float(x) for x in NUM_RE.findall(_find(groups['e2'], 'path')[0].attrib['d'])]
        self.assertLess(d1[2], d2[2])

    def test_acyclic_graph_has_explicit_edges(self):
        variants = compile_variants(dag_plan(), 'flash-1')
        _assert_clean(self, variants)
        for v in variants:
            root = ET.fromstring(v['svg'])
            wrapper = [g for g in root.iter() if _local(g) == 'g' and 'data-graph' in g.attrib]
            self.assertEqual(wrapper[0].attrib['data-graph'], 'graph')
            self.assertNotIn('data-cycle', wrapper[0].attrib)
            groups = _part_groups(root)
            load_path = _find(groups['load'], 'path')[0]
            self.assertIn('marker-end', load_path.attrib)
            self.assertIn('C', load_path.attrib['d'])
            self.assertEqual(groups['load'].attrib['data-from'], 'hbm')
            self.assertEqual(groups['load'].attrib['data-to'], 'sram')
            self.assertEqual(groups['store'].attrib['data-from'], 'sram')
            self.assertEqual(groups['store'].attrib['data-to'], 'out')
            self.assertIn('load', _texts(groups['load']))
            # Left-to-right layering: hbm < sram < out
            xs = []
            for nid in ('hbm', 'sram', 'out'):
                x, y, w, h = _rect_box(groups[nid])
                xs.append(x + w / 2.0)
            self.assertLess(xs[0], xs[1])
            self.assertLess(xs[1], xs[2])
            self.assertEqual(groups['mark'].attrib['data-target'], 'sram')
            self.assertIn('INFERENCE', _texts(root))
            self.assertEqual(root.attrib['data-basis'], 'inference')

    def test_cycle_with_chord_edge(self):
        plan = {
            'v': 1, 'mode': 'scene', 'answer': 'Loop with shortcut.', 'anchor': 'o1', 'basis': 'source',
            'parts': [
                {'id': 'a', 'op': 'node', 'label': 'A', 'refs': [], 'sources': []},
                {'id': 'b', 'op': 'node', 'label': 'B', 'refs': [], 'sources': []},
                {'id': 'c', 'op': 'node', 'label': 'C', 'refs': [], 'sources': []},
                {'id': 'e1', 'op': 'edge', 'label': '', 'refs': ['a', 'b'], 'sources': []},
                {'id': 'e2', 'op': 'edge', 'label': '', 'refs': ['b', 'c'], 'sources': []},
                {'id': 'e3', 'op': 'edge', 'label': '', 'refs': ['c', 'a'], 'sources': []},
                {'id': 'e4', 'op': 'edge', 'label': 'skip', 'refs': ['a', 'c'], 'sources': []},
            ],
        }
        variants = compile_variants(plan, 'chord')
        _assert_clean(self, variants)
        root = ET.fromstring(variants[0]['svg'])
        self.assertTrue(any(_local(el) == 'g' and el.attrib.get('data-cycle') == 'true' for el in root.iter()))
        groups = _part_groups(root)
        self.assertIn('Q', _find(groups['e4'], 'path')[0].attrib['d'])


class HostileLabelTests(unittest.TestCase):
    def _plan(self):
        return {
            'v': 1,
            'mode': 'scene',
            'answer': 'A "quoted" <script>alert(1)</script> & ' + 'x' * 400 + ' 日本語のラベル 🧪',
            'anchor': 'o15',
            'basis': 'illustration',
            'parts': [
                {'id': 'a', 'op': 'lane', 'label': '<script>alert("x")</script> & "quotes"', 'refs': [], 'sources': ['o14']},
                {'id': 'b', 'op': 'lane', 'label': 'A' * 300, 'refs': [], 'sources': ['o20']},
                {'id': 'e1', 'op': 'event', 'label': 'Delete "entry" & <img src=x onerror=alert(1)>', 'refs': ['a'], 'sources': ['o14']},
                {'id': 'e2', 'op': 'event', 'label': '日本語のとても長いラベル' * 4, 'refs': ['b'], 'sources': ['o20']},
                {'id': 'st', 'op': 'stepper', 'label': '<b>Step</b> through', 'refs': ['e1', 'e2'], 'sources': []},
                {'id': 'sw', 'op': 'swap', 'label': 'Swap & reorder', 'refs': ['e1', 'e2'], 'sources': []},
                {'id': 'n1', 'op': 'node', 'label': 'N<o>d&e', 'refs': [], 'sources': []},
                {'id': 'n2', 'op': 'node', 'label': 'Target "node"', 'refs': [], 'sources': []},
                {'id': 'ed', 'op': 'edge', 'label': '</text><script>evil()</script>', 'refs': ['n1', 'n2'], 'sources': []},
            ],
        }

    def test_hostile_labels_are_escaped_and_bounded(self):
        variants = compile_variants(self._plan(), 'h<&>1')
        _assert_clean(self, variants)
        for v in variants:
            svg = v['svg']
            self.assertNotIn('<script', svg)
            self.assertNotIn('<img', svg)
            self.assertIn('&lt;script&gt;', svg)
            self.assertIn('&amp;', svg)
            root = ET.fromstring(svg)
            tags = {_local(el).lower() for el in root.iter()}
            self.assertFalse(tags & {'script', 'foreignobject', 'style', 'iframe', 'object', 'embed', 'image', 'a', 'use'})
            for el in root.iter():
                for k, val in el.attrib.items():
                    kl = k.lower()
                    self.assertFalse(kl.startswith('on'), f'event handler attr {k}')
                    self.assertNotEqual(kl, 'style')
                    self.assertNotIn('javascript:', val.lower())
            # Escaped markup appears as literal text, not as elements.
            all_text = ' '.join(_texts(root) + [''.join(t.itertext()) for t in _find(root, 'title') + _find(root, 'desc')])
            self.assertIn('<script>', all_text)
            self.assertIn('"entry"', all_text)
            # Every rendered text node stays within the 48-char label budget (+ellipsis).
            for t in _texts(root):
                self.assertLessEqual(len(t), 48, t)
                self.assertTrue(t.strip())
            # Unicode survives wrapping/truncation.
            self.assertTrue(any('日本語' in t for t in _texts(root)))

    def test_hostile_answer_in_pin_and_answer_variants(self):
        mark = {
            'v': 1, 'mode': 'mark', 'answer': 'Click <script>alert("x")</script> & "here" ' + 'y' * 300,
            'anchor': 'o20', 'basis': 'source', 'parts': [],
        }
        pin = compile_variants(mark, 'm1')
        _assert_clean(self, pin)
        self.assertEqual(pin[0]['layout'], 'pin')
        self.assertNotIn('<script', pin[0]['svg'])
        self.assertIn('&lt;script&gt;', pin[0]['svg'])
        root = ET.fromstring(pin[0]['svg'])
        self.assertIn('ANCHOR · o20', _texts(root))
        for t in _texts(root):
            self.assertLessEqual(len(t), 48, t)

        ans = {
            'v': 1, 'mode': 'answer', 'answer': 'Use "pop" & <clear> ' + 'z' * 500,
            'anchor': '', 'basis': 'inference', 'parts': [],
        }
        variants = compile_variants(ans, 'a1')
        _assert_clean(self, variants)
        self.assertEqual(variants[0]['layout'], 'answer')
        self.assertNotIn('<clear>', variants[0]['svg'])
        self.assertIn('&lt;clear&gt;', variants[0]['svg'])

    def test_unsafe_ids_and_anchors_rejected(self):
        bad_ids = ['inf', 'NaN', 'a b', 'x"y', '<script>', '1abc', 'a' * 40]
        for bad in bad_ids:
            plan = copy.deepcopy(CACHE_PLAN)
            plan['parts'][0]['id'] = bad
            with self.assertRaises(CanvasRenderError, msg=bad):
                validate_plan(plan)
        for bad in ('inf', 'a b', 'x"y', '<o15>'):
            plan = copy.deepcopy(CACHE_PLAN)
            plan['anchor'] = bad
            with self.assertRaises(CanvasRenderError, msg=bad):
                validate_plan(plan)
        for bad in ('inf', 'a b', 'x"y'):
            plan = copy.deepcopy(CACHE_PLAN)
            plan['parts'][0]['sources'] = [bad]
            with self.assertRaises(CanvasRenderError, msg=bad):
                validate_plan(plan)


class InvalidPlanTests(unittest.TestCase):
    def _mut(self, fn):
        plan = copy.deepcopy(CACHE_PLAN)
        fn(plan)
        return plan

    def test_rejections(self):
        cases = {
            'not a dict': lambda p: None,
            'wrong v': lambda p: p.__setitem__('v', 2),
            'unknown mode': lambda p: p.__setitem__('mode', 'diagram'),
            'unknown basis': lambda p: p.__setitem__('basis', 'guess'),
            'extra top field': lambda p: p.__setitem__('style', 'fill:red'),
            'missing answer': lambda p: p.pop('answer'),
            'non-string answer': lambda p: p.__setitem__('answer', 42),
            'mark without anchor': lambda p: (p.__setitem__('mode', 'mark'), p.__setitem__('parts', []), p.__setitem__('anchor', '')),
            'mark with parts': lambda p: (p.__setitem__('mode', 'mark'), p.__setitem__('anchor', 'o15')),
            'answer with parts': lambda p: p.__setitem__('mode', 'answer'),
            'scene without anchor': lambda p: p.__setitem__('anchor', ''),
            'quiet with parts': lambda p: p.__setitem__('mode', 'quiet'),
            'too many parts': lambda p: p.__setitem__('parts', [
                {'id': f'n{i}', 'op': 'node', 'label': f'N{i}', 'refs': [], 'sources': [], 'effect': 'none'}
                for i in range(25)]),
            'missing id': lambda p: p['parts'][0].pop('id'),
            'duplicate id': lambda p: p['parts'][1].__setitem__('id', 'a'),
            'bad id': lambda p: p['parts'][0].__setitem__('id', 'a b'),
            'unknown op': lambda p: p['parts'][0].__setitem__('op', 'chart'),
            'unknown part field': lambda p: p['parts'][0].__setitem__('fill', '#000'),
            'non-string label': lambda p: p['parts'][0].__setitem__('label', 5),
            'forward lane ref': lambda p: p['parts'][2]['refs'].__setitem__(0, 'write'),
            'event without lane': lambda p: p['parts'][2].__setitem__('refs', []),
            'event refs event': lambda p: p['parts'][2].__setitem__('refs', ['drop']),
            'lane with refs': lambda p: p['parts'][0].__setitem__('refs', ['a']),
            'lane with effect': lambda p: p['parts'][0].__setitem__('effect', 'observe'),
            'stepper refs lane': lambda p: p['parts'][5].__setitem__('refs', ['a']),
            'stepper empty refs': lambda p: p['parts'][5].__setitem__('refs', []),
            'swap one ref': lambda p: p['parts'][6].__setitem__('refs', ['drop']),
            'swap same refs': lambda p: p['parts'][6].__setitem__('refs', ['drop', 'drop']),
            'swap refs lane': lambda p: p['parts'][6].__setitem__('refs', ['a', 'b']),
            'stepper effect': lambda p: p['parts'][5].__setitem__('effect', 'clear'),
            'too many refs': lambda p: p['parts'][5].__setitem__('refs', ['read'] * 9),
            'put_observed without observe': lambda p: p['parts'][2].__setitem__('effect', 'none'),
            'unsafe effect': lambda p: p['parts'][2].__setitem__('effect', 'delete'),
            'bad source id': lambda p: p['parts'][0].__setitem__('sources', ['o 14']),
            'non-list refs': lambda p: p['parts'][0].__setitem__('refs', 'a'),
        }
        for name, fn in cases.items():
            if name == 'not a dict':
                plan = 'not a plan'
            else:
                plan = self._mut(fn)
            with self.assertRaises(CanvasRenderError, msg=name) as ctx:
                compile_variants(plan, 's1')
            self.assertTrue(str(ctx.exception), name)

    def test_graph_matrix_mask_validation(self):
        base_nodes = [
            {'id': 'n1', 'op': 'node', 'label': 'One', 'refs': [], 'sources': [], 'effect': 'none'},
            {'id': 'n2', 'op': 'node', 'label': 'Two', 'refs': [], 'sources': [], 'effect': 'none'},
        ]
        def P(*extra):
            return base_nodes + list(extra)
        bad_plans = [
            P({'id': 'e', 'op': 'edge', 'label': '', 'refs': ['n1'], 'sources': [], 'effect': 'none'}),
            P({'id': 'e', 'op': 'edge', 'label': '', 'refs': ['n1', 'n2'], 'sources': [], 'effect': 'observe'}),
            P({'id': 'e', 'op': 'edge', 'label': '', 'refs': ['n1', 'missing'], 'sources': [], 'effect': 'none'}),
            P({'id': 'm', 'op': 'matrix', 'label': '', 'refs': [], 'sources': [], 'effect': 'none'}),
            P({'id': 'm', 'op': 'matrix', 'label': '', 'refs': ['n1', 'n2'], 'sources': [], 'effect': 'none'},
              {'id': 'k', 'op': 'mask', 'label': '', 'refs': [], 'sources': [], 'effect': 'none'}),
            P({'id': 'k', 'op': 'mask', 'label': '', 'refs': ['n1'], 'sources': [], 'effect': 'none'}),
            P({'id': 'm', 'op': 'matrix', 'label': '', 'refs': ['n1', 'n2'], 'sources': [], 'effect': 'none'},
              {'id': 'k', 'op': 'mask', 'label': '', 'refs': ['n1', 'n2'], 'sources': [], 'effect': 'none'},
              {'id': 'k2', 'op': 'mask', 'label': '', 'refs': ['n1'], 'sources': [], 'effect': 'none'},
              {'id': 'x', 'op': 'node', 'label': 'X', 'refs': [], 'sources': [], 'effect': 'none'},
              {'id': 'k3', 'op': 'mask', 'label': '', 'refs': ['x'], 'sources': [], 'effect': 'none'}),
            P({'id': 'm', 'op': 'matrix', 'label': '', 'refs': ['n1', 'n2'], 'sources': [], 'effect': 'none'},
              {'id': 'k', 'op': 'mask', 'label': '', 'refs': ['m'], 'sources': [], 'effect': 'none'}),
            P({'id': 's', 'op': 'select', 'label': '', 'refs': [], 'sources': [], 'effect': 'none'}),
            P({'id': 'm', 'op': 'matrix', 'label': '', 'refs': ['n1', 'n2'], 'sources': [], 'effect': 'none'},
              {'id': 's', 'op': 'select', 'label': '', 'refs': ['missing'], 'sources': [], 'effect': 'none'}),
        ]
        for parts in bad_plans:
            plan = {'v': 1, 'mode': 'scene', 'answer': 'x', 'anchor': 'o1', 'basis': 'source', 'parts': parts}
            with self.assertRaises(CanvasRenderError, msg=repr(parts)):
                compile_variants(plan, 's1')

    def test_contract_valid_shapes_compile(self):
        # Self-loop edge, single-label matrix, duplicate stepper refs and
        # multi-node selects are accepted by the shared contract.
        parts = [
            {'id': 'n1', 'op': 'node', 'label': 'Loop', 'refs': [], 'sources': [], 'effect': 'none'},
            {'id': 'e', 'op': 'edge', 'label': 'retry', 'refs': ['n1', 'n1'], 'sources': [], 'effect': 'none'},
            {'id': 'm', 'op': 'matrix', 'label': 'One', 'refs': ['n1'], 'sources': [], 'effect': 'none'},
            {'id': 'k', 'op': 'mask', 'label': 'Mask', 'refs': ['n1'], 'sources': [], 'effect': 'none'},
            {'id': 's', 'op': 'select', 'label': 'Row', 'refs': ['n1'], 'sources': [], 'effect': 'none'},
        ]
        plan = {'v': 1, 'mode': 'scene', 'answer': 'x', 'anchor': 'o1', 'basis': 'source', 'parts': parts}
        variants = compile_variants(plan, 'shapes')
        _assert_clean(self, variants)
        root = ET.fromstring(variants[0]['svg'])
        self.assertEqual(set(_part_groups(root)), {'n1', 'e', 'm', 'k', 's'})

        lane_parts = [
            {'id': 'l', 'op': 'lane', 'label': 'Lane', 'refs': [], 'sources': [], 'effect': 'none'},
            {'id': 'ev', 'op': 'event', 'label': 'Once', 'refs': ['l'], 'sources': [], 'effect': 'none'},
            {'id': 'st', 'op': 'stepper', 'label': 'Step', 'refs': ['ev', 'ev'], 'sources': [], 'effect': 'none'},
        ]
        plan2 = {'v': 1, 'mode': 'scene', 'answer': 'x', 'anchor': 'o1', 'basis': 'source', 'parts': lane_parts}
        _assert_clean(self, compile_variants(plan2, 'shapes'))

    def test_scene_id_required(self):
        for bad in ('', '   ', None, 5):
            with self.assertRaises(CanvasRenderError):
                compile_variants(CACHE_PLAN, bad)


class VariantModeTests(unittest.TestCase):
    def test_quiet_emits_nothing(self):
        plan = {'v': 1, 'mode': 'quiet', 'answer': '', 'anchor': '', 'basis': 'source', 'parts': []}
        self.assertEqual(compile_variants(plan, 'q1'), [])

    def test_mark_emits_pin(self):
        plan = {
            'v': 1, 'mode': 'mark', 'answer': 'Delete the cached entry here.',
            'anchor': 'o20', 'basis': 'source', 'parts': [],
        }
        variants = compile_variants(plan, 'm1')
        _assert_clean(self, variants)
        self.assertEqual([v['layout'] for v in variants], ['pin'])
        self.assertEqual(variants[0]['width'], int(PIN_W))
        root = ET.fromstring(variants[0]['svg'])
        self.assertEqual(root.attrib['data-mode'], 'mark')
        self.assertEqual(root.attrib['data-layout'], 'pin')
        texts = _texts(root)
        self.assertTrue_any(texts, 'Delete the cached entry here.')
        self.assertIn('ANCHOR · o20', texts)
        self.assertIn('BASIS · SOURCE', texts)

    def test_answer_and_empty_scene_emit_answer_variant(self):
        answer_plan = {
            'v': 1, 'mode': 'answer', 'answer': 'A pending fetch can restore a stale value.',
            'anchor': '', 'basis': 'illustration', 'parts': [],
        }
        variants = compile_variants(answer_plan, 'a1')
        _assert_clean(self, variants)
        self.assertEqual([v['layout'] for v in variants], ['answer'])
        self.assertEqual(variants[0]['width'], int(ANSWER_W))
        root = ET.fromstring(variants[0]['svg'])
        self.assertEqual(root.attrib['data-mode'], 'answer')
        self.assertIn('BASIS · ILLUSTRATION', _texts(root))

        scene_plan = copy.deepcopy(answer_plan)
        scene_plan['mode'] = 'scene'
        scene_plan['anchor'] = 'o15'
        variants = compile_variants(scene_plan, 'a1')
        _assert_clean(self, variants)
        self.assertEqual([v['layout'] for v in variants], ['answer'])
        root = ET.fromstring(variants[0]['svg'])
        self.assertEqual(root.attrib['data-mode'], 'scene')

    def test_source_basis_badge(self):
        plan = copy.deepcopy(CACHE_PLAN)
        plan['basis'] = 'source'
        v = compile_variants(plan, 's1')[0]
        root = ET.fromstring(v['svg'])
        self.assertIn('SOURCE', _texts(root))
        self.assertNotIn('ILLUSTRATION', _texts(root))
        self.assertEqual(root.attrib['data-basis'], 'source')

    def assertTrue_any(self, items, needle):
        self.assertTrue(any(needle in t for t in items), f'{needle!r} not in {items}')


class StabilityTests(unittest.TestCase):
    def test_stable_part_ids_across_layouts_and_prefixes(self):
        variants = compile_variants(CACHE_PLAN, 's1')
        id_sets = []
        for v in variants:
            root = ET.fromstring(v['svg'])
            id_sets.append(list(_part_groups(root).keys()))
        self.assertEqual(id_sets[0], id_sets[1])
        self.assertEqual(set(id_sets[0]), {p['id'] for p in CACHE_PLAN['parts']})
        # Prefix revisions keep the same ids for the same parts.
        prefix = copy.deepcopy(CACHE_PLAN)
        prefix['parts'] = prefix['parts'][:4]
        partial = compile_variants(prefix, 's1')[0]
        root = ET.fromstring(partial['svg'])
        self.assertEqual(set(_part_groups(root)), {'a', 'b', 'read', 'drop'})
        # A different plan using the same ids still renders those ids.
        renamed = copy.deepcopy(CACHE_PLAN)
        renamed['parts'][2]['label'] = 'Fetch starts now'
        v2 = compile_variants(renamed, 's1')[0]
        root = ET.fromstring(v2['svg'])
        self.assertEqual(set(_part_groups(root)), {p['id'] for p in CACHE_PLAN['parts']})

    def test_validate_plan_defaults(self):
        plan = {
            'v': 1, 'mode': 'scene', 'answer': 'x', 'anchor': 'o1', 'basis': 'source',
            'parts': [{'id': 'n', 'op': 'node', 'label': 'N'}],
        }
        norm = validate_plan(plan)
        self.assertEqual(norm['parts'][0]['refs'], [])
        self.assertEqual(norm['parts'][0]['sources'], [])
        self.assertEqual(norm['parts'][0]['effect'], 'none')
        variants = compile_variants(plan, 'd1')
        _assert_clean(self, variants)


if __name__ == '__main__':
    unittest.main()
