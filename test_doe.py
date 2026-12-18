import json
from pathlib import Path
import unittest
from unittest.mock import Mock
import xml.etree.ElementTree as ET

from decision import score_paragraphs, voice_resolve
from doe_nexus import Nexus, validate, layout_hint, parse_plan
from iso_bench import iso_mechanism_rig, iso_states_console, iso_thermal_rig
from iso_rigs_extra import iso_circuit_rig, iso_stack_rig, iso_wave_rig
from render import svg_for, svg_for_uncached
from svg_lint import lint_svg


class TestLookup(unittest.TestCase):
    def setUp(self):
        self.client = Nexus('test')
        self.client.connection = Mock()
        self.addCleanup(self.client.close)

    def test_two_paths(self):
        for op, skip in [('||', 1), ('&&', 2)]:
            result = self.client.lookup('Boolean', f'When does B run with Boolean A {op} B?')
            kind, fields, source = result
            self.assertEqual(source, 'local-boolean')
            self.assertEqual(fields[skip][1], 'Skip B and return ' + ('true.' if skip == 1 else 'false.'))
            self.assertIn('Evaluate B', fields[3 - skip][1])
            self.assertIn(b'&amp;', svg_for(kind, 'a & b', fields))
        self.client.connection.request.assert_not_called()

    def test_context(self):
        for op in ['&&', '&&', '||']:
            self.client.lookup('logic', f'When does B run for Boolean A {op} B?')
        self.assertEqual(self.client.lookup.cache_info().hits, 1)
        self.assertEqual(self.client.lookup.cache_info().misses, 2)

    def test_ambiguous(self):
        self.assertIsNone(layout_hint('norm', 'What is ||v||?'))
        self.assertIsNone(layout_hint('logic', 'When does Boolean A && B || C run?'))

    def test_bad_shape(self):
        with self.assertRaises(ValueError):
            validate(dict(kind='FLOW', items=[]), None)

    def test_failure_is_not_cached(self):
        self.client.connection.request.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.client.lookup('attention', 'What is attention?')
        self.assertEqual(self.client.lookup.cache_info().currsize, 0)

    def test_local_boolean_hyphenated_prose(self):
        # Hyphenated English prose like left-to-right / side-effect must not block local-boolean
        kind, fields, source = self.client.lookup(
            'short-circuit OR',
            'Evaluate A || B with Boolean operands and left-to-right short circuiting without side-effect. When does B run and what is returned?',
        )
        self.assertEqual(source, 'local-boolean')
        self.assertEqual(kind, 'BRANCH')
        self.assertEqual(fields[0], ('Check', 'Is A true?'))
        self.assertEqual(fields[1][1], 'Skip B and return true.')
        self.assertIn('Evaluate B', fields[2][1])
        self.client.connection.request.assert_not_called()

    def test_local_boolean_rejects_arithmetic_minus(self):
        # Arithmetic subtraction must NOT be handled as simple local-boolean
        self.client.connection.request.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.client.lookup('logic', 'Evaluate A && B with Boolean values where x - 1 > 0. When does B run?')

    def test_layout_hints(self):
        self.assertEqual(layout_hint('stack versus queue', 'Compare stack and queue.'), 'COMPARE')
        self.assertEqual(layout_hint('discounts', 'Compare 20% then 30% with 50%.'), 'COMPARE')
        self.assertEqual(layout_hint('cache-aside', 'A hit returns cached data; on a miss read DB.'), 'BRANCH')

    def test_parse_plan_compact_and_cache(self):
        p = parse_plan(json.dumps({'k': 'FLOW', 'i': [{'l': 'Step 1', 'b': 'Do X'}, {'l': 'Step 2', 'b': 'Do Y'}, {'l': 'Result', 'b': 'Done'}]}))
        kind, fields = validate(p, 'FLOW')
        self.assertEqual(kind, 'FLOW')
        self.assertEqual(len(fields), 3)

        c = parse_plan(json.dumps({'h': 'Return cached value.', 'm': 'Fetch DB, store, return.'}), is_cache=True)
        kind, fields = validate(c, 'BRANCH')
        self.assertEqual(kind, 'BRANCH')
        self.assertTrue(fields[0][1].endswith('?'))

    def test_lookup_many_uses_cache_and_local_fastpath(self):
        pairs = [
            ('short-circuit AND', 'When does B run for Boolean A && B?'),
            ('short-circuit OR', 'When does B run for Boolean A || B?'),
            ('short-circuit AND', 'When does B run for Boolean A && B?'),
        ]
        results = self.client.lookup_many(pairs, max_workers=3, prewarm=False)
        self.assertEqual(len(results), 3)
        self.assertTrue(all(r[2] == 'local-boolean' for r in results))
        self.assertEqual(results[0], results[2])
        self.client.connection.request.assert_not_called()


class TestRenderSVG(unittest.TestCase):
    def test_all_kinds_valid_xml_and_features(self):
        cases = [
            ('FLOW', 'eigenvalue multiplicity', (
                ('Subtract λI', 'A−2I=[[0,1],[0,0]] gives Row 1: y=0.'),
                ('Solve free var', 'x is free so v = x(1,0).'),
                ('Answer', 'Dimension is 1; only one independent eigenvector.'),
            )),
            ('COMPARE', 'gradient accumulation', (
                ('True mean', 'Weighted by samples: (2×4 + 6×8)/8 = 7.'),
                ('Mean of means', 'Unweighted: (4 + 8)/2 = 6.'),
            )),
            ('BRANCH', 'cache-aside', (
                ('Check', 'Is the key in the cache?'),
                ('Yes', 'Hit: return cached value immediately.'),
                ('No', 'Miss: read DB, fill cache, return value.'),
            )),
            ('CYCLE', 'water cycle', (
                ('Evaporation', 'Water rises as vapor from oceans and lakes.'),
                ('Condensation', 'Vapor cools into clouds.'),
                ('Precipitation', 'Rain or snow falls back to land.'),
                ('Collection', 'Water gathers in rivers and oceans to repeat.'),
            )),
            ('CYCLE', 'three-step loop', (
                ('Sense', 'Read current temperature.'),
                ('Decide', 'Compare against setpoint.'),
                ('Act', 'Toggle heater and repeat.'),
            )),
            ('PARTS', 'URL anatomy', (
                ('Scheme', 'https — protocol used to fetch the resource.'),
                ('Host', 'example.com — server domain name.'),
                ('Path', '/search — specific endpoint on the server.'),
                ('Query', 'q=tea — key-value search parameter.'),
            )),
        ]
        for kind, term, fields in cases:
            raw = svg_for_uncached(kind, term, fields)
            self.assertTrue(raw.startswith(b'<?xml'))
            root = ET.fromstring(raw)
            self.assertEqual(root.tag, '{http://www.w3.org/2000/svg}svg')
            # Cached call returns identical bytes
            self.assertEqual(svg_for(kind, term, fields), raw)
            # List-of-lists input also works
            self.assertEqual(svg_for(kind, term, [list(f) for f in fields]), raw)

    def test_xml_escaping_and_sqrt_normalization(self):
        raw = svg_for_uncached(
            'FLOW',
            'a < b & "c"',
            (
                ('Step <1>', 'Divide by sqrt(d_k) when x < 5 & y > 0.'),
                ('Step "2"', '<script>alert("xss")</script>'),
                ('Output', 'Safe & sound.'),
            ),
        )
        ET.fromstring(raw)
        self.assertIn(b'&amp;', raw)
        self.assertIn(b'&lt;script&gt;', raw)
        self.assertIn('√dₖ'.encode('utf-8'), raw)

    def test_rich_isometric_primitives_and_svg_lint(self):
        mech_meta = {
            'theme': 'mechanical',
            'subtitle': 'Centrifugal impellers & shredder ring — no sharp blades',
            'icons': ['shield', 'motor', 'gear', 'drop'],
            'stats': ['Splash guard', 'No sharp blades', 'Stationary ring', 'Cold flush'],
            'modes': [{'name': 'Motor On', 'summary': 'Spinning flywheel'}, {'name': 'Cutaway', 'summary': 'Inspect internals'}],
        }
        mech = svg_for_uncached(
            'MECHANISM', 'garbage disposal',
            (('Splash Guard', 'Rubber baffle traps water & debris.'),
             ('Flywheel & Impellers', 'Swivel lugs fling food outward.'),
             ('Shredder Ring', 'Stationary teeth grind particles fine.'),
             ('Drain Flush', 'Cold water washes slurry out.')),
            meta=mech_meta,
        )
        self.assertEqual(lint_svg(mech), [])
        self.assertEqual(svg_for('MECHANISM', 'garbage disposal',
                                 (('Splash Guard', 'Rubber baffle traps water & debris.'),
                                  ('Flywheel & Impellers', 'Swivel lugs fling food outward.'),
                                  ('Shredder Ring', 'Stationary teeth grind particles fine.'),
                                  ('Drain Flush', 'Cold water washes slurry out.')),
                                 meta=mech_meta), mech)
        self.assertIn(b'hc-spin', mech)

        states_meta = {
            'theme': 'bio',
            'subtitle': 'Metabolic drop for winter survival',
            'icons': ['clock', 'cold', 'heart', 'spark'],
            'stats': ['Fat reserves', 'Temp falls', '37°C → 4°C', 'Brown fat'],
            'gauges': [
                {'label': 'Body Temp', 'unit': '%', 'values': [85, 55, 8, 80]},
                {'label': 'Heart Rate', 'unit': '%', 'values': [80, 45, 5, 75]},
            ],
        }
        states = svg_for_uncached(
            'STATES', 'hibernation',
            (('Prep', 'Build fat stores.'), ('Entry', 'Heart rate slows.'),
             ('Deep Torpor', 'Metabolism drops 95%.'), ('Arousal', 'Warm back up.')),
            meta=states_meta,
        )
        self.assertEqual(lint_svg(states), [])
        self.assertIn(b'hc-needle', states)
        self.assertIn(b'hc-gauge-fill', states)

        heat_meta = {
            'theme': 'thermal',
            'subtitle': 'Moves heat via refrigerant phase change',
            'icons': ['cold', 'bolt', 'heat', 'drop'],
            'stats': ['Absorbs heat', 'High P/T', 'Releases heat', 'Pressure drop'],
            'modes': [{'name': 'Heating', 'summary': 'Indoor condenser'}, {'name': 'Cooling', 'summary': 'Reversing valve'}],
        }
        heat = svg_for_uncached(
            'CYCLE', 'heat pump',
            (('Evaporator', 'Liquid absorbs heat & boils.'),
             ('Compressor', 'Raises gas pressure & temp.'),
             ('Condenser', 'Hot gas condenses & releases heat.'),
             ('Expansion Valve', 'Pressure drops to restart loop.')),
            meta=heat_meta,
        )
        self.assertEqual(lint_svg(heat), [])
        self.assertIn(b'data-reversible="true"', heat)
        self.assertIn(b'coil-cold', heat)
        self.assertIn(b'coil-hot', heat)

    def test_svg_lint_all_live_outputs(self):
        base = Path(__file__).parent
        new_path = base / 'new-results.json'
        if new_path.is_file():
            rows = json.loads(new_path.read_text(encoding='utf-8'))
            for r in rows:
                if r.get('kind') and r['kind'] != 'TEXT' and 'items' in r:
                    raw = svg_for_uncached(r['kind'], r['term'], r['items'])
                    self.assertEqual(lint_svg(raw), [], f"Lint failed on {r['term']}")
        rich_path = base / 'rich-results.json'
        if rich_path.is_file():
            data = json.loads(rich_path.read_text(encoding='utf-8'))
            for r in data.get('results', []):
                if r.get('ok') and r.get('kind') != 'TEXT':
                    raw = svg_for_uncached(r['kind'], r['term'], r['items'], meta=r.get('meta'))
                    self.assertEqual(lint_svg(raw), [], f"Lint failed on rich {r['term']}")

    def test_wave_circuit_stack_rigs_and_svg_lint(self):
        items = (
            ('Step 1', 'First stage of the system.'),
            ('Step 2', 'Second stage transfers energy.'),
            ('Step 3', 'Third stage outputs the result.'),
            ('Step 4', 'Fourth stage closes the path.'),
        )
        for kind, theme, marker in [
            ('WAVE', 'wave', b'wave-sum'),
            ('CIRCUIT', 'electro', b'FIELD &amp; COIL'),
            ('STACK', 'compute', b'data-explode'),
        ]:
            raw = svg_for_uncached(kind, f'demo {kind.lower()}', items, meta={'theme': theme})
            self.assertEqual(lint_svg(raw), [], f'Lint failed for {kind}')
            self.assertIn(marker, raw)


class TestDecisionAndExtension(unittest.TestCase):
    def test_stage1_scoring_and_margin_spacing(self):
        paras = [
            {'id': 'p1', 'text': 'Welcome to this nice short introduction.', 'top': 0, 'height': 60},
            {'id': 'p2', 'text': 'A heat pump transfers thermal energy using a compressor, condenser, evaporator, and reversing valve vs resistive heaters (300% efficiency).', 'top': 100, 'height': 120, 'in_viewport': True},
            {'id': 'p3', 'text': 'A second dense paragraph right underneath comparing 56% vs 50% efficiency in induction coils.', 'top': 180, 'height': 100},
            {'id': 'p4', 'text': 'Hibernation drops body temperature from 37 C to 4 C while metabolism slows by 95% during deep torpor before spring arousal.', 'top': 520, 'height': 120},
        ]
        scored = score_paragraphs(paras, margin_px=360)
        self.assertEqual(len(scored), 4)
        margin_slots = [s for s in scored if s.get('slot_allocated')]
        self.assertGreaterEqual(len(margin_slots), 2)
        tops = sorted(s['anchor_top'] for s in margin_slots)
        for a, b in zip(tops, tops[1:]):
            self.assertGreaterEqual(b - a, 260)

        narrow = score_paragraphs(paras, margin_px=180)
        self.assertTrue(all(s.get('placement') == 'inline-pill' for s in narrow if s.get('slot_allocated')))

    def test_local_voice_commands(self):
        existing = [{'id': 'd1', 'paragraph_id': 'p2', 'kind': 'CYCLE', 'term': 'heat pump', 'theme': 'thermal'}]
        res = voice_resolve('Flip to cooling mode', {'id': 'p2', 'text': 'Heat pump'}, existing_diagrams=existing)
        self.assertEqual(res['action'], 'control')
        self.assertEqual(res['command'], 'mode')
        self.assertEqual(res['value'], 'cooling')

        res2 = voice_resolve('set phase to 180', {'id': 'p2', 'text': 'ANC'}, existing_diagrams=existing)
        self.assertEqual(res2['action'], 'control')
        self.assertEqual(res2['command'], 'phase')
        self.assertEqual(res2['value'], 180)

    def test_mv3_manifest_valid(self):
        manifest_path = Path(__file__).parent / 'extension' / 'manifest.json'
        self.assertTrue(manifest_path.is_file())
        m = json.loads(manifest_path.read_text(encoding='utf-8'))
        self.assertEqual(m['manifest_version'], 3)
        self.assertIn('background', m)
        self.assertIn('service_worker', m['background'])
        self.assertIn('http://127.0.0.1:8765/*', m.get('host_permissions', []))


if __name__ == '__main__':
    unittest.main()
