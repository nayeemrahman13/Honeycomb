from contextlib import contextmanager
from http.client import HTTPConnection, HTTPResponse, IncompleteRead, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

from decision import analyze_article, score_paragraphs, voice_resolve
from doe_nexus import Nexus, validate, layout_hint, parse_plan
from iso_bench import iso_mechanism_rig, iso_states_console, iso_thermal_rig
from iso_rigs_extra import iso_circuit_rig, iso_stack_rig, iso_wave_rig
from render import svg_for, svg_for_uncached
from rich_nexus import ITEM_COUNTS, RichNexus, validate_rich_plan
import server
from svg_lint import lint_svg
from studio import _render_rich_card


_MODAL_ENV = {'MODAL_LLM_BASE_URL': 'https://modal.example.test',
              'MODAL_LLM_MODEL': 'test-model', 'MODAL_LLM_API_KEY': 'test-token'}


class TestLookup(unittest.TestCase):
    def setUp(self):
        self.connection = Mock()
        with patch.dict(os.environ, _MODAL_ENV):
            self.client = Nexus(connection_factory=lambda timeout: self.connection)
        self.addCleanup(self.client.close)

    def test_two_paths(self):
        for op, skip in [('||', 1), ('&&', 2)]:
            result = self.client.lookup('Boolean', f'When does B run with Boolean A {op} B?')
            kind, fields, source = result
            self.assertEqual(source, 'local-boolean')
            self.assertEqual(fields[skip][1], 'Skip B and return ' + ('true.' if skip == 1 else 'false.'))
            self.assertIn('Evaluate B', fields[3 - skip][1])
            self.assertIn(b'&amp;', svg_for(kind, 'a & b', fields))
        self.connection.request.assert_not_called()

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
        self.connection.request.side_effect = TimeoutError()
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
        self.connection.request.assert_not_called()

    def test_local_boolean_rejects_arithmetic_minus(self):
        # Arithmetic subtraction must NOT be handled as simple local-boolean
        self.connection.request.side_effect = TimeoutError()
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
        self.connection.request.assert_not_called()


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


class TestReviewRegressions(unittest.TestCase):
    @staticmethod
    def items(n):
        return [{'label': f'Item {i}', 'body': 'Technical explanation',
                 'icon': 'spark', 'stat': f'Cue {i}'} for i in range(n)]

    def test_saved_showcase_uses_topic_specific_layouts(self):
        rows = json.loads(Path(__file__).with_name('rich-results.json').read_text())['results']
        markers = {'active noise cancellation': 'data-role="wave-inv"',
                   'induction stove': 'data-kind="CIRCUIT"',
                   'electric guitar pickup': 'data-kind="CIRCUIT"',
                   'MRI scanner': 'data-kind="FLOW"'}
        for i, row in enumerate(rows):
            if row['term'] in markers:
                with self.subTest(term=row['term']):
                    card, _ = _render_rich_card(i, row)
                    self.assertIn(markers[row['term']], card)
                    self.assertNotIn('data-role="rotor"', card)

    def test_rich_counts_and_rendered_items(self):
        for kind, (minimum, maximum) in ITEM_COUNTS.items():
            for n in range(2, 5):
                with self.subTest(kind=kind, count=n):
                    data = dict(kind=kind, theme='wave', subtitle='Test', items=self.items(n), modes=[], gauges=[])
                    if not minimum <= n <= maximum:
                        with self.assertRaises(ValueError):
                            validate_rich_plan(data)
                        continue
                    plan = validate_rich_plan(data)
                    svg = svg_for(kind, 'Test', plan['items'], plan['meta'])
                    root = ET.fromstring(svg)
                    self.assertEqual(
                        {int(el.get('data-step')) for el in root.iter() if el.get('data-role') == 'card'},
                        set(range(n)),
                    )
                    if kind in ('CYCLE', 'BRANCH'):
                        for i in range(n):
                            self.assertIn(f'Cue {i}'.encode(), svg)
                    self.assertNotIn('155°'.encode(), svg)
                    self.assertNotIn(b'42mT', svg)
                    if kind != 'WAVE':
                        self.assertNotIn(b'wave-inv', svg)

    def test_compare_and_xml_edge_cases(self):
        svg = svg_for('COMPARE', 'A\x01 and B', [('A', 'The limit is infinity here'),
                                                   ('B', 'P is 1/3 not 2/3')])
        ET.fromstring(svg)
        self.assertNotIn(b'A (pooled)', svg)
        self.assertNotIn(b'\x01', svg)

    def test_saved_circuit_hotspots_follow_labels_after_reordering(self):
        rows = json.loads(Path(__file__).with_name('rich-results.json').read_text())['results']
        expected = {
            'induction stove': {'AC in copper coil': 168, 'Oscillating field': 244, 'Eddy currents in pan': 174},
            'electric guitar pickup': {'Permanent magnets': 244, 'String vibration': 174, 'Copper coil': 168},
        }
        for row in rows:
            if row['term'] not in expected:
                continue
            with self.subTest(term=row['term']):
                card, payload = _render_rich_card(0, {**row, 'items': row['items'][::-1]})
                pins = re.findall(r'data-step="(\d+)" data-role="hotspot"><line x1="(\d+)"', card)
                self.assertEqual({payload['steps'][int(i)]['label']: int(x) for i, x in pins},
                                 expected[row['term']])

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the ANC mode test')
    def test_gallery_anc_off_hides_interference_until_reenabled(self):
        script = r"""
        const assert = require('node:assert/strict');
        const s = require('node:fs').readFileSync('gallery.html', 'utf8');
        const start = s.indexOf('  function setMode(');
        const modeCode = s.slice(start, s.indexOf('  function toggleSim(', start));
        const cardId = /data-card-id="(rich-\d+)"[^>]*>[\s\S]*?<h3>Active noise cancellation<\/h3>/.exec(
          s.split('<article').find(part => part.includes('<h3>Active noise cancellation</h3>'))
        )[1];
        const modes = JSON.parse(/<script id="studio-data" type="application\/json">([\s\S]*?)<\/script>/.exec(s)[1])[cardId].modes;
        const attrs = new Map();
        const stage = {
          setAttribute: (key, value) => attrs.set(key, value),
          toggleAttribute: (key, enabled) => enabled ? attrs.set(key, '') : attrs.delete(key),
        };
        const card = { dataset: {cardId}, removeAttribute() {}, querySelector: selector =>
          selector.includes('svg-stage') ? stage : null, querySelectorAll: () => [] };
        const setMode = new Function('DATA', modeCode + 'return setMode;')({[cardId]: {modes}});
        setMode(card, 1);
        assert.equal(modes[1].name, 'ANC Off');
        assert.equal(attrs.has('data-hide-interference'), true);
        assert.match(s, /\.svg-stage\[data-hide-interference\] \[data-role="wave-inv"\],\s*\.svg-stage\[data-hide-interference\] \[data-role="wave-sum"\]\s*\{\s*display: none;/);
        setMode(card, 0);
        assert.equal(attrs.has('data-hide-interference'), false);
        """
        subprocess.run(['node', '-e', script], check=True, cwd=Path(__file__).resolve().parent)

    def test_pooled_comparison_charts_the_explicit_team_rates(self):
        rows = json.loads(Path(__file__).with_name('new-results.json').read_text())
        for row, (left, right) in zip(
            (r for r in rows if 'paradox' in r['term'].lower()),
            [(b'A: 29/110', b'B: 81/110'), (b'A: 58/110', b'B: 74/110')],
            strict=True,
        ):
            with self.subTest(check=row['check']):
                svg = svg_for('COMPARE', row['term'], row['items'])
                self.assertIn(left, svg)
                self.assertIn(right, svg)
                self.assertNotIn(b'Within groups:', svg.split(b'PROPORTIONAL SCALE')[1])

    def test_svg_security_allowlist(self):
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" '
               'viewBox="0 0 10 10" role="img" aria-labelledby="title desc">'
               '<title id="title">Example</title><desc id="desc">Demo</desc>'
               '<foreignObject/><style/><image href="https://example.com/image.svg"/>'
               '<use href="https://example.com/example.svg#item"/></svg>')
        self.assertEqual(sum(v.startswith('security:') for v in lint_svg(svg)), 5)

    def test_page_keeps_diagrams_when_one_plan_fails(self):
        text = ('The heat pump compresses refrigerant vapor, raising its pressure and temperature. '
                'Because the condenser releases heat, refrigerant cools and condenses.')
        paragraphs = [dict(id=f'p{i}', text=text, top=i * 400, height=100, in_viewport=True)
                      for i in range(3)]
        nexus = Mock(model='test-model')
        nexus.chat.return_value = {'choices': [{'message': {'content': json.dumps({'decisions': [
            dict(paragraph_id=p['id'], term=p['id'], action='VISUALIZE') for p in paragraphs
        ]})}}]}
        def plan(term, excerpt):
            if term == 'p1':
                raise TimeoutError()
            return validate_rich_plan(dict(kind='FLOW', theme='general', subtitle='Test',
                                           items=self.items(3), modes=[], gauges=[]))
        nexus.plan_topic.side_effect = plan
        result = analyze_article(paragraphs, nexus=nexus)
        self.assertEqual([d['paragraph_id'] for d in result['diagrams']], ['p0', 'p2'])
        self.assertEqual([d['paragraph_id'] for d in result['skipped']], ['p1'])
        nexus.close.assert_not_called()

    def test_pool_retries_once_using_fresh_connection(self):
        for rate_limited in (False, True):
            with self.subTest(rate_limited=rate_limited):
                first, another_stale, fresh = Mock(), Mock(), Mock()
                if rate_limited:
                    first.getresponse.return_value = Mock(status=429, **{'getheader.return_value': '0'})
                else:
                    first.getresponse.side_effect = RemoteDisconnected()
                response_socket = Mock()
                response_socket.makefile.return_value = BytesIO(
                    b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}'
                )
                response = HTTPResponse(response_socket)
                response.begin()
                fresh.getresponse.return_value = response
                factory = Mock(return_value=fresh)
                with patch.dict(os.environ, _MODAL_ENV):
                    client = Nexus(connection_factory=factory)
                self.addCleanup(client.close)
                client._release(another_stale)
                client._release(first)
                with patch('nexus_transport.time.sleep') as wait:
                    self.assertEqual(client.chat({}), {})
                wait.assert_called_once()
                if rate_limited:
                    wait.assert_called_once_with(0)
                first.close.assert_called_once()
                another_stale.request.assert_not_called()
                fresh.request.assert_called_once()

    def test_pool_rejects_truncated_content_length_without_retry(self):
        conn = Mock(sock=None)
        socket = Mock()
        socket.makefile.return_value = BytesIO(b'HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n{}')
        response = HTTPResponse(socket)
        response.begin()
        conn.getresponse.return_value = response
        factory = Mock(return_value=conn)
        with patch.dict(os.environ, _MODAL_ENV):
            client = Nexus(connection_factory=factory)
        self.addCleanup(client.close)
        with self.assertRaises(IncompleteRead):
            client.chat({})
        self.assertTrue(client._pool.empty())
        conn.close.assert_called_once()
        factory.assert_called_once()

    def test_modal_chat_and_stream_use_configured_endpoint(self):
        requests = []
        plan = dict(kind='FLOW', theme='general', subtitle='Test', items=self.items(3), modes=[], gauges=[])
        event = b'data: [DONE]\n\n'

        class Upstream(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                requests.append((self.path, dict(self.headers), payload))
                if payload.get('stream'):
                    body, content_type = event, 'text/event-stream'
                else:
                    body = json.dumps({'choices': [{'finish_reason': 'stop',
                        'message': {'content': json.dumps(plan)}}]}).encode()
                    content_type = 'application/json'
                self.send_response(200)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        httpd = ThreadingHTTPServer(('127.0.0.1', 0), Upstream)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        base = f'http://127.0.0.1:{httpd.server_port}/proxy'
        for suffix, key in (('', ''), ('/v1/', 'test-token')):
            with self.subTest(suffix=suffix), patch.dict(os.environ, _MODAL_ENV | {
                'MODAL_LLM_BASE_URL': base + suffix, 'MODAL_LLM_API_KEY': key,
            }):
                client = RichNexus()
                self.addCleanup(client.close)
                self.assertEqual(client.plan_topic('Demo', 'Test')['model'], 'test-model')
                with client.stream({'stream': True}) as read:
                    self.assertEqual(read(4096) + read(4096), event)
                (chat_path, chat_headers, chat), (stream_path, stream_headers, stream) = requests[-2:]
                self.assertEqual(chat_path, '/proxy/v1/chat/completions')
                self.assertEqual(stream_path, chat_path)
                for headers, payload in ((chat_headers, chat), (stream_headers, stream)):
                    self.assertEqual(headers.get('Authorization'), 'Bearer ' + key if key else None)
                    self.assertEqual(payload['model'], 'test-model')
                    self.assertNotIn('reasoning_effort', payload)
                self.assertEqual(chat['response_format']['type'], 'json_schema')
                self.assertEqual(stream_headers['Accept'], 'text/event-stream')

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the shared browser command test')
    def test_browser_commands_and_raw_svg_isolation(self):
        script = r"""
        const assert = require('node:assert/strict');
        const fs = require('node:fs');
        require('./extension/diagram-controls.js');
        const { canonicalCommand } = globalThis.honeycombControls;
        for (const [command, value, expected] of JSON.parse(process.argv[1])) {
          assert.equal(canonicalCommand(command, value), expected);
        }
        const reader = fs.readFileSync('reader.html', 'utf8');
        const source = reader.slice(reader.indexOf('  function showRaceImage('), reader.indexOf('  async function runRace('));
        const stage = { replaceChildren() {}, appendChild(child) { this.child = child; } };
        const document = { createElement(tag) { return { tag, style: {} }; } };
        const show = new Function('document', source + 'return showRaceImage;')(document);
        show(stage, '<svg xmlns="http://www.w3.org/2000/svg"/>');
        assert.equal(stage.child.tag, 'img');
        assert.match(stage.child.src, /^blob:/);
        stage.child.onload();
        assert.match(reader, /showRaceImage\(\$\('#raceRawStage'\), raw\.svg\)/);
        """
        controls = [(voice_resolve(s, {}), expected) for s, expected in [
            ('Cutaway', 'stop_motor'), ('Motor on', 'run_motor'), ('Next step', 'next'),
            ('Back', 'prev'), ('Deep torpor', 'deep_torpor'), ('Stop', 'pause'),
        ]]
        args = [(data['command'], data['value'], expected) for data, expected in controls]
        subprocess.run(['node', '-e', script, json.dumps(args)], check=True, cwd=Path(__file__).resolve().parent)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the extension mount test')
    def test_extension_mount_reuses_closed_root_and_honors_voice_preference(self):
        script = r"""
        const assert = require('node:assert/strict');
        const s = require('node:fs').readFileSync('extension/content.js', 'utf8');
        const read = (start, end) => s.slice(s.indexOf(start), s.indexOf(end));
        const state = { prefs: { voice: false } }, mounted = [];
        const document = {
          documentElement: { appendChild(host) { host.isConnected = true; mounted.push(host); } },
          getElementById: () => mounted[0],
          createElement: () => ({
            shadowRoot: null, style: {}, classList: { toggle(name, hidden) { this[name] = hidden; } },
            appendChild() {}, addEventListener() {}, setAttribute() {},
            attachShadow(options) { assert.equal(options.mode, 'closed'); return {}; },
          }),
        };
        const setup = new Function('state', 'document', `
          const HOST_ID = 'root', window = {};
          const buildShadowDom = () => buildVoicePill(document.createElement('div'));
          ${read('    function ensureHost(', '    function buildShadowDom(')}
          ${read('    function buildVoicePill(', '    function applyPrefs(')}
          return ensureHost;
        `)(state, document);
        setup();
        const root = state.shadow, voice = state.voiceWrap;
        setup();
        assert.equal(mounted.length, 1);
        assert.equal(state.shadow, root);
        assert.equal(state.voiceWrap, voice);
        assert.equal(voice.classList['hc-hidden'], true);
        """
        subprocess.run(['node', '-e', script], check=True, cwd=Path(__file__).resolve().parent)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the extension paragraph test')
    def test_extension_tracks_paragraphs_beyond_the_analysis_cap(self):
        script = r"""
        const assert = require('node:assert/strict');
        const s = require('node:fs').readFileSync('extension/content.js', 'utf8');
        const paragraphs = Array.from({ length: 201 }, (_, i) => ({
          innerText: 'paragraph ' + i + ' '.repeat(60) + 'text',
          dataset: {},
          getBoundingClientRect: () => ({ top: i * 100, bottom: i * 100 + 70, height: 70, width: 200 }),
        }));
        const state = { paragraphIds: new WeakMap(), nextParagraphId: 0,
          paragraphEls: new Map(), visibleParagraphIds: new Set() };
        const create = new Function('state', 'paragraphs', `
          const window = { scrollY: 0, innerHeight: 150, getComputedStyle: () => ({}) };
          const findArticleContainer = () => ({ querySelectorAll: () => paragraphs });
          class IntersectionObserver {
            constructor(callback) { this.callback = callback; }
            observe() {}
          }
          ${s.slice(s.indexOf('    function getParagraphId('), s.indexOf('    function getExistingDiagrams('))}
          return { extractParagraphs, setupIntersectionObserver, getActiveParagraph };
        `)(state, paragraphs);
        const payload = create.extractParagraphs();
        assert.equal(payload.length, 200);
        assert.ok(!payload.some(p => p.id === 'hc-p-200'));
        create.setupIntersectionObserver();
        state.intersectionObserver.callback([{ target: paragraphs[200], isIntersecting: true }]);
        assert.equal(create.getActiveParagraph().id, 'hc-p-200');
        assert.match(create.getActiveParagraph().text, /^paragraph 200 /);

        const existing = paragraphs[1];
        paragraphs.splice(1, 0, { ...existing, innerText: 'new '.repeat(60) });
        create.extractParagraphs();
        assert.equal(state.paragraphIds.get(existing), 'hc-p-1');
        assert.equal(state.paragraphEls.get('hc-p-1'), existing);
        assert.equal(state.paragraphs.size, 202);
        const inserted = paragraphs.splice(1, 1)[0];
        const replacement = { ...inserted };
        paragraphs.splice(1, 0, replacement);
        create.extractParagraphs();
        assert.notEqual(state.paragraphIds.get(replacement), state.paragraphIds.get(inserted));
        """
        subprocess.run(['node', '-e', script], check=True, cwd=Path(__file__).resolve().parent)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the reader request test')
    def test_reader_ignores_analysis_from_previous_article(self):
        script = r"""
        const assert = require('node:assert/strict');
        const fs = require('node:fs');
        const reader = fs.readFileSync('reader.html', 'utf8');
        function extract(first, next) {
          return reader.slice(reader.indexOf(first), reader.indexOf(next));
        }
        const state = { articleVersion: 0, articleRequests: new Set(), analysis: null, cards: new Map() };
        const pending = [], mounted = [], removed = [];
        const fake = new Function('state', 'pending', 'mounted', 'removed', `
          const noop = () => {};
          const setBusy = noop, measureMarginPx = noop, showSkeletons = noop,
            setupParagraphObserver = noop, layoutMarginCards = noop, updateHud = noop, clearCardTimer = noop;
          const collectParagraphs = () => [{}];
          const marginTrack = {}, selExplainBtn = { classList: { remove: noop } };
          const articleKicker = {}, articleTitle = {}, articleDek = {}, prose = {}, voiceStatus = {};
          const mountCard = d => mounted.push(d.term);
          const fetch = (_, options) => new Promise(resolve => pending.push({ resolve, signal: options.signal }));
          ${extract('  function renderArticle(', '  function setupParagraphObserver(')}
          ${extract('  function clearArticleCards(', '  /* ---------- Margin Card Construction')}
          return { renderArticle, analyzeCurrentArticle };
        `)(state, pending, mounted, removed);
        (async () => {
          const first = fake.analyzeCurrentArticle();
          fake.renderArticle({ paragraphs: [] });
          state.cards.set('inline-old', { el: { remove: () => removed.push('inline-old') } });
          const second = fake.analyzeCurrentArticle();
          assert.equal(pending[0].signal.aborted, true);
          assert.equal(pending[1].signal.aborted, false);
          const reply = term => ({ ok: true, json: async () => ({ diagrams: [{ term }] }) });
          pending[1].resolve(reply('second'));
          pending[0].resolve(reply('first'));
          await Promise.all([first, second]);
          assert.deepEqual(mounted, ['second']);
          assert.deepEqual(removed, ['inline-old']);
        })().catch(error => { console.error(error); process.exitCode = 1; });
        """
        subprocess.run(['node', '-e', script], check=True, cwd=Path(__file__).resolve().parent)


class TestServerReview(unittest.TestCase):
    def setUp(self):
        self.extension = 'chrome-extension://' + 'a' * 32
        self.httpd = server.HoneycombServer(('127.0.0.1', 0), server.Handler,
                                            extension_id='a' * 32, extension_token='offline-test')
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.host = f'127.0.0.1:{self.httpd.server_port}'
        self.origin = f'http://{self.host}'

    def request(self, method, path, headers=None, body=None):
        conn = HTTPConnection('127.0.0.1', self.httpd.server_port, timeout=3)
        self.addCleanup(conn.close)
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        return response.status, response.headers, response.read()

    def test_origin_host_type_and_pairing(self):
        path = '/api/voice'
        headers = {'Origin': self.origin, 'Content-Type': 'application/json'}
        for override, status in [
            ({'Host': 'other.test'}, 403),
            ({'Origin': 'https://other.test'}, 403),
            ({'Origin': self.extension}, 403),
            ({'Content-Type': 'text/plain'}, 415),
        ]:
            actual, reply, _ = self.request('POST', path, headers | override, '{}')
            self.assertEqual(actual, status)
            self.assertNotEqual(reply.get('Access-Control-Allow-Origin'), '*')
        body = json.dumps({'transcript': 'next'})
        self.assertEqual(self.request('POST', path, headers, body)[0], 200)
        status, reply, _ = self.request('POST', path,
            headers | {'Origin': self.extension, 'Authorization': 'Bearer offline-test'}, body)
        self.assertEqual(status, 200)
        self.assertEqual(reply['Access-Control-Allow-Origin'], self.extension)
        status, reply, body = self.request('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn(b'Analyze Article', body)
        self.assertIn("script-src", reply['Content-Security-Policy'])

    def test_body_size_bad_fields_and_connection_close(self):
        headers = {'Origin': self.origin, 'Content-Type': 'application/json'}
        path = '/api/analyze-page'
        for data in ({'max_slots': None}, {'paragraphs': [None]}, {'paragraphs': [{'top': None}]}):
            self.assertEqual(self.request('POST', path, headers, json.dumps(data))[0], 400)
        status, reply, _ = self.request('POST', path, headers | {'Content-Length': '1048577'}, b'')
        self.assertEqual(status, 413)
        self.assertEqual(reply['Connection'], 'close')
        status, reply, _ = self.request('POST', '/missing', headers, '{}')
        self.assertEqual(status, 404)
        self.assertEqual(reply['Connection'], 'close')

    def test_sse_handles_split_utf8(self):
        items = TestReviewRegressions.items(3)
        plan = dict(kind='FLOW', theme='general', subtitle='At 90°', items=items, modes=[], gauges=[])
        event = ('data: ' + json.dumps({'choices': [{'delta': {'content':
                  json.dumps(plan, ensure_ascii=False)}}]}, ensure_ascii=False) + '\n\n').encode()
        split = event.index('°'.encode()) + 1
        response = Mock()
        response.read1.side_effect = [event[:split], event[split:], b'']
        @contextmanager
        def stream(_):
            yield response.read1
        nexus = Mock(stream=stream, model='test-model')
        with patch.object(server, '_get_nexus', return_value=nexus):
            status, _, body = self.request('POST', '/api/stream-explain',
                {'Origin': self.origin, 'Content-Type': 'application/json'}, '{"term":"Demo"}')
        self.assertEqual(status, 200)
        self.assertIn(b'event: done', body)
        self.assertIn('At 90°'.encode(), body)
        self.assertIn(b'"model_requested": "test-model"', body)

    def test_health_reports_modal_configuration_without_contacting_upstream(self):
        for url, model, expected in [
            ('', 'test-model', 'MODAL_LLM_BASE_URL is not configured'),
            ('ftp://modal.example.test', 'test-model', 'MODAL_LLM_BASE_URL must be an HTTP(S) base URL'),
            ('http://modal.example.test', 'test-model', 'MODAL_LLM_BASE_URL must use HTTPS for non-loopback hosts'),
            ('https://modal.example.test', '', 'MODAL_LLM_MODEL is not configured'),
            ('https://modal.example.test', 'test-model', None),
            ('http://127.0.0.1:8000', 'test-model', None),
            ('http://[::1]:8000', 'test-model', None),
            ('http://localhost:8000', 'test-model', None),
        ]:
            with self.subTest(url=url, model=model), patch.object(server, '_NEXUS_CLIENT', None), patch.dict(
                os.environ, {'MODAL_LLM_BASE_URL': url, 'MODAL_LLM_MODEL': model, 'MODAL_LLM_API_KEY': ''},
            ), patch('nexus_transport.http.client.HTTPSConnection') as connect:
                status, _, body = self.request('GET', '/api/health')
                self.assertEqual(status, 200)
                data = json.loads(body)
                if expected is None:
                    self.assertIsNone(data['degraded'])
                    self.assertEqual(data['model'], 'test-model')
                else:
                    self.assertIn(expected, data['degraded'])
                connect.assert_not_called()

    def test_remote_http_is_rejected_before_opening_a_connection(self):
        with patch.dict(os.environ, _MODAL_ENV | {'MODAL_LLM_BASE_URL': 'http://modal.example.test'}):
            factory = Mock()
            with self.assertRaisesRegex(ValueError, 'must use HTTPS'):
                RichNexus(connection_factory=factory).chat({})
            factory.assert_not_called()


if __name__ == '__main__':
    unittest.main()
