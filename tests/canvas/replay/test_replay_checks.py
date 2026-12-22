"""Tests for the replay harness and checks (stdlib unittest).

Run:  python3 -m unittest discover -s tests/canvas/replay -p 'test_*.py' -v
"""

from __future__ import annotations

import json
import sys
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import replay_checks as rc  # noqa: E402
from replay_harness import (  # noqa: E402
    CHROME_PATH,
    ReplayServer,
    parse_probe_from_dom,
)


class ProbeParsingTests(unittest.TestCase):
    def test_parse_probe_requires_ready_marker(self):
        payload = {"ready": True, "trace": [{"stage": "opening"}], "snapshot": {"stage": "opening"}, "errors": []}
        dom = '<html><body><pre id="replay-probe" data-ready="1">' + json.dumps(payload).replace("&", "&amp;") + "</pre></body></html>"
        parsed = parse_probe_from_dom(dom)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["trace"][0]["stage"], "opening")

    def test_parse_probe_missing_or_not_ready(self):
        self.assertIsNone(parse_probe_from_dom("<html><body></body></html>"))
        self.assertIsNone(parse_probe_from_dom('<pre id="replay-probe">{"ready":true}</pre>'))
        self.assertIsNone(parse_probe_from_dom('<pre id="replay-probe" data-ready="1">not json</pre>'))


class ServerInjectionTests(unittest.TestCase):
    def test_injected_page_embeds_fixture_before_main_scripts(self):
        server = ReplayServer().start()
        try:
            fixture = {"input": {"v": 2, "subject": "Tiny", "beats": []}, "sources": []}
            path = server.inject_fixture("tiny-case", fixture, token="tiny")
            self.assertEqual(path, "__replay__/tiny.html")
            url = server.url(path, {"fixture": "tiny-case", "probe": "1"})
            with urllib.request.urlopen(url, timeout=5) as resp:
                html = resp.read().decode("utf-8")
            self.assertIn('<base href="/">', html)
            self.assertIn("window.__LESSON_FIXTURES__", html)
            self.assertLess(html.index("window.__LESSON_FIXTURES__"), html.index('<script src="lesson_contract.js">'))
            self.assertIn('"tiny-case"', html)
            # The original replay page must be served unchanged (no injection).
            with urllib.request.urlopen(server.url("lesson_replay.html"), timeout=5) as resp:
                original = resp.read().decode("utf-8")
            self.assertNotIn("window.__LESSON_FIXTURES__ = ", original)
            self.assertIn("__replayProbe", original)
        finally:
            server.stop()

    def test_unknown_token_is_404(self):
        server = ReplayServer().start()
        try:
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(server.url("__replay__/nope.html"), timeout=5)
            self.assertEqual(ctx.exception.code, 404)
            ctx.exception.close()
        finally:
            server.stop()


class PlanActionsTests(unittest.TestCase):
    def test_drag_plan_targets_boundary_and_returns(self):
        fx = {"input": {"beats": [{"id": "b1", "elements": [], "interaction": {
            "id": "x1", "kind": "drag", "param": "P", "min": 0, "max": 160, "step": 10, "prompt": "p"}}]}}
        actions, meta = rc.plan_actions(fx)
        self.assertEqual([a["type"] for a in actions], ["focus", "change", "return"])
        self.assertEqual(actions[0]["step"], 0)
        self.assertEqual(actions[1]["control"], "x1")
        self.assertEqual(actions[1]["value"], 160)  # initial is mid-range 80

    def test_partition_compiles_to_value_control(self):
        fx = rc.resolve_fixture("cs_grouped_query_attention_compact").fixture
        actions, meta = rc.plan_actions(fx)
        self.assertEqual([a["type"] for a in actions], ["focus", "change", "return"])
        self.assertEqual(actions[1]["control"], "a:ctrl")
        self.assertEqual(actions[1]["value"], 1)  # choices [2, 8, 1], initial 2

    def test_partition_initial_value_is_independent_of_option_order(self):
        fixture = {"beats": [{"elements": [{"t": "partition", "id": "p",
                   "groups": {"param": "n", "choices": [1, 2, 4], "start": 2}}]}]}
        self.assertEqual(rc.initial_params(rc.derive_interactions(fixture)), {"n": 2})

    def test_step_plan_advances_one_and_returns(self):
        fx = rc.resolve_fixture("algebra_balance_scale").fixture
        actions, meta = rc.plan_actions(fx)
        self.assertEqual(actions[0]["step"], 3)
        self.assertEqual(actions[1]["index"], 1)

    def test_no_interaction_has_no_actions(self):
        fx = rc.resolve_fixture("chem-07").fixture
        actions, meta = rc.plan_actions(fx)
        self.assertEqual(actions, [])


class VisualComparisonTests(unittest.TestCase):
    def _snap(self, html, readouts, rect=None):
        return {
            "visibleSvg": [{"beatId": "b1", "html": html, "rect": rect or {"x": 0, "y": 0, "w": 100, "h": 50},
                            "marks": [{"tag": "path", "attrs": {"d": html}, "rect": rect or {"x": 0, "y": 0, "w": 100, "h": 50}}]}],
            "visibleText": {"card": "caption", "svg": ["label"]},
            "readouts": readouts,
            "beats": [{"rect": {"x": 0, "y": 0, "w": 100, "h": 50}}],
            "card": {"x": 0, "y": 0, "w": 100, "h": 50},
            "params": {"P": 80},
        }

    def test_number_only_change_is_not_visual(self):
        before = self._snap("<svg>A</svg>", ["demand = 30"])
        after = self._snap("<svg>A</svg>", ["demand = 70"])
        vc = rc.visual_changes(before, after)
        self.assertFalse(vc["visual_changed"])
        self.assertTrue(vc["readouts_changed"])

    def test_svg_change_is_visual(self):
        before = self._snap("<svg>A</svg>", ["demand = 30"])
        after = self._snap("<svg>B</svg>", ["demand = 30"])
        vc = rc.visual_changes(before, after)
        self.assertTrue(vc["visual_changed"])
        self.assertTrue(vc["html_changed"])

    def test_rect_move_is_visual(self):
        before = self._snap("<svg>A</svg>", [], {"x": 0, "y": 0, "w": 10, "h": 10})
        after = self._snap("<svg>A</svg>", [], {"x": 5, "y": 0, "w": 10, "h": 10})
        vc = rc.visual_changes(before, after)
        self.assertTrue(vc["visual_changed"])


class ClippingClassificationTests(unittest.TestCase):
    def test_scrollable_below_fold_is_warning_not_failure(self):
        snap = {"clipping": {
            "horizontal": [], "outsideViewport": [], "svgOverflow": [],
            "vertical": [{"mark": "path"}],
            "scrollOverflow": [{"scrollHeight": 600, "clientHeight": 200, "overflowY": "auto"}],
            "cardScrollable": True, "cardHorizontalScroll": False,
        }}
        self.assertEqual(rc._clipping_failures(snap), [])
        self.assertTrue(rc._scroll_warnings(snap))

    def test_scrollable_outside_window_inside_card_is_not_a_failure(self):
        snap = {"clipping": {
            "horizontal": [], "svgOverflow": [], "vertical": [],
            "outsideViewport": [{"mark": "svg", "inCard": True}, {"mark": "path", "inCard": True}],
            "scrollOverflow": [{"scrollHeight": 829, "clientHeight": 638, "overflowY": "auto"}],
            "cardScrollable": True, "cardHorizontalScroll": False,
        }}
        self.assertEqual(rc._clipping_failures(snap), [])
        self.assertIn("inside card", rc._scroll_warnings(snap)[0])

    def test_scrollable_outside_window_and_card_is_a_failure(self):
        snap = {"clipping": {
            "horizontal": [], "svgOverflow": [], "vertical": [],
            "outsideViewport": [{"mark": "svg", "inCard": False}],
            "scrollOverflow": [{"scrollHeight": 829, "clientHeight": 638, "overflowY": "auto"}],
            "cardScrollable": True, "cardHorizontalScroll": False,
        }}
        self.assertEqual(len(rc._clipping_failures(snap)), 1)

    def test_non_scrollable_ink_card_outside_viewport_is_a_failure(self):
        snap = {"clipping": {
            "horizontal": [], "svgOverflow": [], "vertical": [],
            "outsideViewport": [{"mark": "path", "inCard": True}],
            "scrollOverflow": [], "cardScrollable": False, "cardHorizontalScroll": False,
        }}
        self.assertEqual(len(rc._clipping_failures(snap)), 1)

    def test_scrollable_horizontal_and_svg_overflow_stay_strict(self):
        snap = {"clipping": {
            "horizontal": [{"mark": "text"}], "svgOverflow": [{"mark": "path"}], "vertical": [],
            "outsideViewport": [],
            "scrollOverflow": [{"scrollHeight": 600, "clientHeight": 200, "overflowY": "auto"}],
            "cardScrollable": True, "cardHorizontalScroll": False,
        }}
        self.assertEqual(len(rc._clipping_failures(snap)), 2)

    def test_hidden_overflow_is_failure(self):
        snap = {"clipping": {
            "horizontal": [], "outsideViewport": [], "svgOverflow": [],
            "vertical": [{"mark": "path"}],
            "scrollOverflow": [{"scrollHeight": 600, "clientHeight": 200, "overflowY": "hidden"}],
            "cardScrollable": False, "cardHorizontalScroll": False,
        }}
        self.assertTrue(rc._clipping_failures(snap))

    def test_horizontal_and_svg_overflow_are_failures(self):
        snap = {"clipping": {
            "horizontal": [{"mark": "text"}], "outsideViewport": [], "svgOverflow": [{"mark": "path"}],
            "vertical": [], "scrollOverflow": [], "cardScrollable": False, "cardHorizontalScroll": False,
        }}
        failures = rc._clipping_failures(snap)
        self.assertEqual(len(failures), 2)


class FixtureResolutionTests(unittest.TestCase):
    def test_all_18_cases_resolve(self):
        self.assertEqual(len(rc.ALL_CASES), 18)
        cases = rc.all_fixture_cases()
        self.assertEqual(len(cases), 18)
        sources = {c.name: c.source for c in cases}
        self.assertEqual(sources["biol-03"], "injected")
        self.assertEqual(sources["cs_grouped_query_attention_compact"], "http")

    def test_fixed_review_copies_preferred_over_raw_captures(self):
        fixed = rc.resolve_fixture("comp-07")
        self.assertEqual(fixed.source, "review-fixed")
        self.assertEqual(fixed.path, rc.REVIEW_FIXED_DIR / "comp-07.json")
        raw = rc.resolve_fixture("comp-07", originals=True)
        self.assertEqual(raw.source, "injected")
        self.assertEqual(raw.path, rc.REVIEW_DIR / "comp-07.json")
        # A review name without a fixed copy still uses the raw capture.
        no_fixed = rc.resolve_fixture("biol-03")
        self.assertEqual(no_fixed.source, "injected")
        self.assertEqual(no_fixed.path, rc.REVIEW_DIR / "biol-03.json")

    def test_fixture_file_wraps_bare_lesson(self):
        case = rc.resolve_fixture("render-review/biol-03.json")
        self.assertEqual(case.source, "injected")
        self.assertIn("input", case.fixture)

    def test_showcase_cases_resolve_and_build_specs(self):
        self.assertEqual(len(rc.SHOWCASE_CASES), 8)
        cases = rc.showcase_fixture_cases()
        self.assertEqual([c.name for c in cases], rc.SHOWCASE_CASES)
        for c in cases:
            self.assertEqual(c.source, "http")
            kinds = {
                el.get("t")
                for b in c.fixture["input"].get("beats", [])
                for el in b.get("elements", [])
                if isinstance(el, dict) and el.get("t")
            }
            for expected in rc.SHOWCASE_EXPECTED_KINDS[c.name]:
                self.assertIn(expected, kinds, f"{c.name} missing {expected}")
        args = rc.parse_args(["--showcase"])
        specs = rc.build_specs(args)
        self.assertEqual(len(specs), 16)
        self.assertTrue(all(s.editorial for s in specs))
        self.assertTrue(all(s.width == 448 for s in specs))
        self.assertEqual({s.surface for s in specs}, {"light", "dark"})
        self.assertEqual(len(rc.ALL_CASES), 18)


class ShowcaseGeometryMutationTests(unittest.TestCase):
    def test_svg_structure_changed_helper(self):
        self.assertTrue(rc.svg_structure_changed(
            {"svgStructureHash": "aaa11111"},
            {"svgStructureHash": "bbb22222"},
        ))
        self.assertFalse(rc.svg_structure_changed(
            {"svgStructureHash": "aaa11111"},
            {"svgStructureHash": "aaa11111"},
        ))
        self.assertFalse(rc.svg_structure_changed({}, {"svgStructureHash": "bbb22222"}))
        self.assertFalse(rc.svg_structure_changed({"svgStructureHash": ""}, {"svgStructureHash": "bbb22222"}))

    def test_check_showcase_validates_kind_and_mutation(self):
        meta = {"name": "biology_osmosis_particles"}
        ok_trace = [
            {"stage": "opening", "visualKinds": ["equation", "particles", "text"], "svgStructureHash": "11111111"},
            {"stage": "focus", "visualKinds": ["equation", "particles", "text"], "svgStructureHash": "11111111"},
            {"stage": "change", "visualKinds": ["equation", "particles", "text"], "svgStructureHash": "22222222"},
        ]
        ok_findings = {f.check: f.ok for f in rc.check_showcase(meta, ok_trace)}
        self.assertTrue(ok_findings["showcase.visual_kinds"])
        self.assertTrue(ok_findings["showcase.svg_geometry_mutated"])

        bad_trace = [
            {"stage": "opening", "visualKinds": ["text"], "svgStructureHash": "11111111"},
            {"stage": "focus", "visualKinds": ["text"], "svgStructureHash": "11111111"},
            {"stage": "change", "visualKinds": ["text"], "svgStructureHash": "11111111"},
        ]
        bad_findings = {f.check: f.ok for f in rc.check_showcase(meta, bad_trace)}
        self.assertFalse(bad_findings["showcase.visual_kinds"])
        self.assertFalse(bad_findings["showcase.svg_geometry_mutated"])


class ReturnComparisonTests(unittest.TestCase):
    def _snap(self, card, svg_rect, mark_rect, html="<svg>A</svg>", text="caption"):
        return {
            "card": card,
            "params": {"P": 80},
            "visibleSvg": [{
                "beatId": "b1", "html": html, "rect": svg_rect,
                "marks": [{"tag": "path", "text": None, "rect": mark_rect}],
                "texts": ["label"],
            }],
            "visibleText": {"card": text, "svg": ["label"]},
            "beats": [{"id": "b1", "visible": True, "rect": {"x": card["x"] + 10, "y": card["y"] + 20, "w": 100, "h": 50},
                       "visual": {"x": card["x"] + 10, "y": card["y"] + 20, "w": 100, "h": 50}, "controls": None}],
        }

    def test_identical_content_with_taller_card_is_content_match(self):
        opening = self._snap({"x": 28, "y": 10, "w": 448, "h": 238, "right": 476, "bottom": 248},
                             {"x": 38, "y": 50, "w": 428, "h": 60, "right": 466, "bottom": 110},
                             {"x": 48, "y": 60, "w": 50, "h": 10, "right": 98, "bottom": 70})
        ret = self._snap({"x": 28, "y": 10, "w": 448, "h": 412, "right": 476, "bottom": 422},
                         {"x": 38, "y": 50, "w": 428, "h": 60, "right": 466, "bottom": 110},
                         {"x": 48, "y": 60, "w": 50, "h": 10, "right": 98, "bottom": 70})
        rcmp = rc.return_comparison(opening, ret)
        self.assertTrue(rcmp["geometry_same"])
        self.assertFalse(rcmp["frame_same"])
        self.assertFalse(rcmp["absolute_rects_same"])
        self.assertEqual(rcmp["card_height_delta"], 174.0)

    def test_moved_card_with_same_relative_geometry_is_content_match(self):
        opening = self._snap({"x": 28, "y": 10, "w": 448, "h": 238, "right": 476, "bottom": 248},
                             {"x": 38, "y": 50, "w": 428, "h": 60, "right": 466, "bottom": 110},
                             {"x": 48, "y": 60, "w": 50, "h": 10, "right": 98, "bottom": 70})
        ret = self._snap({"x": 40, "y": 100, "w": 448, "h": 238, "right": 488, "bottom": 338},
                         {"x": 50, "y": 140, "w": 428, "h": 60, "right": 478, "bottom": 200},
                         {"x": 60, "y": 150, "w": 50, "h": 10, "right": 110, "bottom": 160})
        rcmp = rc.return_comparison(opening, ret)
        self.assertTrue(rcmp["geometry_same"])
        self.assertFalse(rcmp["frame_same"])

    def test_svg_markup_difference_is_a_content_failure(self):
        opening = self._snap({"x": 28, "y": 10, "w": 448, "h": 238, "right": 476, "bottom": 248},
                             {"x": 38, "y": 50, "w": 428, "h": 60, "right": 466, "bottom": 110},
                             {"x": 48, "y": 60, "w": 50, "h": 10, "right": 98, "bottom": 70}, html="<svg>A</svg>")
        ret = self._snap({"x": 28, "y": 10, "w": 448, "h": 238, "right": 476, "bottom": 248},
                         {"x": 38, "y": 50, "w": 428, "h": 60, "right": 466, "bottom": 110},
                         {"x": 48, "y": 60, "w": 50, "h": 10, "right": 98, "bottom": 70}, html='<svg class="hot">A</svg>')
        rcmp = rc.return_comparison(opening, ret)
        self.assertFalse(rcmp["svg_same"])
        self.assertTrue(rcmp["geometry_same"])

    def test_relative_geometry_shift_is_a_content_failure(self):
        opening = self._snap({"x": 28, "y": 10, "w": 448, "h": 238, "right": 476, "bottom": 248},
                             {"x": 38, "y": 50, "w": 428, "h": 60, "right": 466, "bottom": 110},
                             {"x": 48, "y": 60, "w": 50, "h": 10, "right": 98, "bottom": 70})
        ret = self._snap({"x": 28, "y": 10, "w": 448, "h": 238, "right": 476, "bottom": 248},
                         {"x": 38, "y": 50, "w": 428, "h": 60, "right": 466, "bottom": 110},
                         {"x": 58, "y": 60, "w": 50, "h": 10, "right": 108, "bottom": 70})
        rcmp = rc.return_comparison(opening, ret)
        self.assertFalse(rcmp["geometry_same"])
        self.assertTrue(rcmp["geom_diffs"])


class SummaryTests(unittest.TestCase):
    def test_summary_splits_by_mode_surface_and_engine_errors(self):
        results = [
            {"label": "a", "editorial": False, "surface": "dark", "pass": True, "fixture": "a", "source": "http"},
            {"label": "b", "editorial": False, "surface": "dense", "pass": False, "fixture": "b", "source": "review-fixed"},
            {"label": "c", "editorial": True, "surface": "dark", "pass": True, "fixture": "c", "source": "injected"},
            {"label": "d", "editorial": True, "surface": "dense", "pass": False, "engine_error": True, "fixture": "d", "source": "injected"},
        ]
        s = rc.build_summary(results, "chrome", "note", 1.5)
        self.assertEqual(s["total"], 4)
        self.assertEqual(s["passed"], 2)
        self.assertEqual(s["failed"], 1)
        self.assertEqual(s["engine_errors"], 1)
        self.assertEqual(s["failed_labels"], ["b"])
        self.assertEqual(s["engine_error_labels"], ["d"])
        self.assertEqual(s["by_mode"]["default"], {"total": 2, "passed": 1, "failed": 1, "engine_errors": 0})
        self.assertEqual(s["by_mode"]["editorial"], {"total": 2, "passed": 1, "failed": 0, "engine_errors": 1})
        self.assertEqual(s["by_surface"]["dense"], {"total": 2, "passed": 0, "failed": 1, "engine_errors": 1})
        self.assertEqual(s["by_mode_surface"]["editorial"]["dark"]["passed"], 1)
        self.assertEqual(s["review_fixtures"]["mode"], "fixed")


@unittest.skipUnless(Path(CHROME_PATH).exists(), "headless Chrome not installed")
class ChromeSmokeTests(unittest.TestCase):
    def test_compact_fixture_passes_default_and_editorial(self):
        server = ReplayServer().start()
        engine = rc.ChromeEngine()
        try:
            for editorial in (False, True):
                spec = rc.CaseSpec(rc.resolve_fixture("cs_grouped_query_attention_compact"),
                                   surface="dark", width=448, editorial=editorial)
                res = rc.execute_case(engine, server, spec, timeout=30)
                self.assertTrue(res["pass"], json.dumps([f for f in res["findings"] if not f["ok"]], indent=1)[:800])
                self.assertEqual(res["stages"], ["opening", "focus", "change", "return"])
        finally:
            server.stop()

    def test_dense_compact_pin_is_expanded_and_checked(self):
        server = ReplayServer().start()
        engine = rc.ChromeEngine()
        try:
            spec = rc.CaseSpec(rc.resolve_fixture("chem-07"), surface="dense", width=448, editorial=False)
            res = rc.execute_case(engine, server, spec, timeout=30)
            self.assertEqual(res["stages"], ["opening", "expand"])
            opening = res["stage_summaries"][0]
            self.assertTrue(opening["compact"])
            self.assertIn(opening["placement"], ("pin", "dock"))
            checks = {f["check"]: f["ok"] for f in res["findings"]}
            self.assertTrue(checks.get("opening.compact_pin"), res["findings"])
            self.assertTrue(checks.get("compact.expansion_works"), res["findings"])
            expanded = res["stage_summaries"][1]
            self.assertFalse(expanded["compact"])
            self.assertGreater(expanded["marks"], 0)
            self.assertTrue(res["pass"], json.dumps([f for f in res["findings"] if not f["ok"]], indent=1)[:800])
        finally:
            server.stop()


if __name__ == "__main__":
    unittest.main()
