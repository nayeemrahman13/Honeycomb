"""Offline tests for declarative caption_states and typed Tier-1 brief forms."""

import copy
import json
import subprocess
import unittest
from pathlib import Path

import lesson_contract as lc
import lesson_planner as lp
import lesson_quick_brief as qb
import lesson_quick_checks as lq
import svg_lint

ROOT = Path(__file__).resolve().parent
NODE_SCRIPT = r"""
const contract = require(process.argv[1] + "/lesson_contract.js");
const payload = JSON.parse(require("fs").readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(
  contract.validateLesson(payload.lesson, payload.sourceIds, payload.verified)
));
"""


def _ctx(text, question=""):
    blocks = [{"id": "s1", "text": text, "x": 0.12, "y": 0.24, "w": 0.64, "h": 0.08}]
    return lp.build_lesson_context(
        kind="circle",
        question=question,
        selection={"verified": True, "ocr_blocks": blocks},
        flags={"quick_explain": True, "quick_writer": "brief"},
    )


def _node_validate(lesson, source_ids, verified=True):
    proc = subprocess.run(
        ["node", "-e", NODE_SCRIPT, str(ROOT)],
        input=json.dumps({"lesson": lesson, "sourceIds": source_ids, "verified": verified}),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        raise AssertionError("node contract failed: %s" % proc.stderr[:400])
    return json.loads(proc.stdout)


def _assert_parity(testcase, lesson, source_ids, verified=True, expect_ok=True, expect_code=None):
    py_chk = lc.validate_lesson(lesson, source_ids=source_ids, verified_crop=verified)
    js_chk = _node_validate(lesson, source_ids, verified)
    testcase.assertEqual(py_chk["ok"], expect_ok, py_chk["errors"])
    testcase.assertEqual(js_chk["ok"], expect_ok, js_chk["errors"])
    if expect_code:
        testcase.assertIn(expect_code, [e["code"] for e in py_chk["errors"]], py_chk["errors"])
        testcase.assertIn(expect_code, [e["code"] for e in js_chk["errors"]], js_chk["errors"])


class FakeClient:
    def __init__(self, reply):
        self.reply = reply
        self.calls = 0
        self.last_usage = {"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130, "model": "fake"}

    def stream_json(self, messages, on_delta):
        self.calls += 1
        on_delta(self.reply)
        return self.reply


class CaptionStatesContractTest(unittest.TestCase):
    def _base_lesson(self, caption_states):
        return {
            "v": 2,
            "subject": "Reactive caption test",
            "depth": "relationship",
            "anchor": "selection",
            "beats": [{
                "id": "b1",
                "caption": "Opening caption.",
                "basis": "illustration",
                "sources": ["s1"],
                "elements": [{
                    "t": "plot",
                    "id": "p1",
                    "x": {"min": 0, "max": 1, "label": "x"},
                    "y": {"min": -2, "max": 2, "label": "y"},
                    "curves": [{"expr": "k*sin(x)", "label": "wave"}],
                }],
                "interaction": {
                    "kind": "drag",
                    "id": "ctrl",
                    "prompt": "Adjust k.",
                    "param": "k",
                    "min": 0.5,
                    "max": 2.0,
                    "step": 0.5,
                    "start": 1.0,
                },
                "caption_states": caption_states,
            }],
        }

    def test_valid_caption_states_parity(self):
        lesson = self._base_lesson([
            {"when": "k == 1", "text": "Equal at {{k}}."},
            {"text": "Scaled by {{k * 2}}."},
        ])
        _assert_parity(self, lesson, ["s1"], expect_ok=True)

    def test_invalid_caption_states_parity(self):
        bad_cases = [
            ([{"text": "Uses {{unknown}}."}], "UNKNOWN_PARAM"),
            ([{"when": "unknown > 0", "text": "Bad when."}], "UNKNOWN_PARAM"),
            ([{"text": "Unclosed {{k"}], "INVALID_EXPR"),
            ([{"text": "Stray k}}"}], "INVALID_EXPR"),
            ([{"text": "Empty {{}}"}], "INVALID_EXPR"),
            ([{"text": "Nested {{a {{k}}}}"}], "INVALID_EXPR"),
            ([{"text": "Extra", "bad": 1}], "EXTRA_FIELD"),
            ([{"text": "Item %d" % i} for i in range(7)], "INVALID_VALUE"),
        ]
        for states, code in bad_cases:
            with self.subTest(states=states, code=code):
                _assert_parity(self, self._base_lesson(states), ["s1"], expect_ok=False, expect_code=code)

    def test_strip_drops_caption_states(self):
        lesson = self._base_lesson([{"when": "k == 1", "text": "Equal at {{k}}."}])
        stripped = lq._strip(copy.deepcopy(lesson["beats"][0]))
        self.assertNotIn("interaction", stripped)
        self.assertNotIn("caption_states", stripped)


class TypedFormsTest(unittest.TestCase):
    def test_fraction_circular_strip_whole_and_unequal_guard(self):
        cake = qb.compile_brief(
            {"say": "Leo ate more.", "basis": "source", "show": ["fraction", ["Maya", 2, 5], ["Leo", 1, 2], "cake"]},
            _ctx("Maya ate 2/5 of a cake. Leo ate 1/2 of an identical cake.", "Who ate more?"),
        )
        art = cake["beats"][0]["elements"][0]
        self.assertEqual(art["t"], "artwork")
        self.assertEqual(art["bg"], "none")
        self.assertTrue(any(s["kind"] == "circle" for s in art["shapes"]))
        self.assertTrue(any(s.get("text") == "= 4/10" for s in art["shapes"]))
        self.assertTrue(any(s.get("text") == "= 5/10" for s in art["shapes"]))
        _assert_parity(self, cake, ["s1"])

        ribbon = qb.compile_brief(
            {"say": "Nora cut more.", "basis": "source", "show": ["fraction", ["Nora", 3, 4], ["Sam", 5, 8], "ribbon"]},
            _ctx("Nora cut 3/4 of a ribbon. Sam cut 5/8 of an equal-length ribbon.", "Who cut the longer piece?"),
        )
        r_art = ribbon["beats"][0]["elements"][0]
        self.assertTrue(any(s["kind"] == "rect" for s in r_art["shapes"]))
        self.assertTrue(any("6/8" in s.get("text", "") for s in r_art["shapes"]))
        _assert_parity(self, ribbon, ["s1"])

        whole = qb.compile_brief(
            {"say": "All of it.", "basis": "source", "show": ["fraction", ["A", 4, 4], ["B", 1, 2], "pie"]},
            _ctx("A ate 4/4 of a pie and B ate 1/2 of an identical pie."),
        )
        _assert_parity(self, whole, ["s1"])

        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief(
                {"say": "Cannot tell.", "basis": "source", "show": ["fraction", ["Tim", 1, 2], ["Val", 1, 3], "cake"]},
                _ctx("Tim ate 1/2 of a small cake. Val ate 1/3 of a larger cake.", "Who ate more?"),
            )
        self.assertEqual(cm.exception.code, "unequal_wholes")

    def test_displacement_quadrants_and_not_to_scale(self):
        for dirs, exp_label in [
            ((3, "east", 4, "north", "blocks"), "5"),
            ((6, "south", 8, "west", "miles"), "10"),
            ((5, "west", 12, "north", "km"), "13"),
            ((4, "north", 3, "east", "m"), "5"),
        ]:
            with self.subTest(dirs=dirs):
                lesson = qb.compile_brief(
                    {"say": "Route.", "basis": "source", "show": ["displacement", *dirs]},
                    _ctx("Travel legs.", "How far?"),
                )
                art = lesson["beats"][0]["elements"][0]
                self.assertEqual(art["bg"], "none")
                self.assertTrue(any(s.get("text") == exp_label for s in art["shapes"]))
                _assert_parity(self, lesson, ["s1"])

        extreme = qb.compile_brief(
            {"say": "Extreme ratio.", "basis": "source", "show": ["displacement", 1, "east", 10, "north", "km"]},
            _ctx("Go 1 km east and 10 km north."),
        )
        self.assertTrue(any(s.get("text") == "Not to scale" for s in extreme["beats"][0]["elements"][0]["shapes"]))
        _assert_parity(self, extreme, ["s1"])

    def test_alignment_all_modes_and_decline(self):
        for mode in ("lunar_eclipse", "solar_eclipse", "new_moon", "full_moon"):
            with self.subTest(mode=mode):
                lesson = qb.compile_brief(
                    {"say": "Sun-Earth-Moon alignment.", "basis": "source", "show": ["alignment", mode]},
                    _ctx("During this eclipse the Moon and Sun align with Earth.", "Show the alignment."),
                )
                self.assertEqual(lesson["beats"][0]["elements"][0]["id"], mode)
                _assert_parity(self, lesson, ["s1"])

        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief(
                {"say": "Not astronomy.", "basis": "source", "show": ["alignment", "lunar_eclipse"]},
                _ctx("A bank processes loans and deposits."),
            )
        self.assertEqual(cm.exception.code, "alignment_declined")

    def test_wave_amp_custom_labels_ratios_and_decline(self):
        lesson = qb.compile_brief(
            {"say": "Red wave is taller.", "basis": "source", "show": ["wave_amp", 2.5, "Red wave", "Blue wave"]},
            _ctx("Two light waves have the same frequency. Red wave is 2.5 times taller than Blue wave."),
        )
        beat = lesson["beats"][0]
        self.assertEqual(beat["interaction"]["start"], 2.5)
        self.assertEqual(beat["interaction"]["step"], 0.5)
        self.assertEqual([c["label"] for c in beat["elements"][0]["curves"]], ["Red wave", "Blue wave"])
        self.assertTrue(any("Red wave" in st["text"] and "{{ratio}}" in st["text"] for st in beat["caption_states"]))
        _assert_parity(self, lesson, ["s1"])
        exposed = lp._expose_brief_lesson(lesson, _ctx("Two light waves have the same frequency. Red wave is 2.5 times taller than Blue wave."), ["s1"], True)
        self.assertIsNotNone(exposed, "wave_amp must pass _expose_brief_lesson illustration label gate")

        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief(
                {"say": "Not waves.", "basis": "source", "show": ["wave_amp", 2]},
                _ctx("A jacket costs $100."),
            )
        self.assertEqual(cm.exception.code, "waves_declined")

    def test_declarative_caption_states_on_split_osmosis_waves(self):
        split_children = qb.compile_brief(
            {"say": "Each child gets 4.", "basis": "source", "show": ["split", 12, "seedlings", 3, "children"]},
            _ctx("Share 12 seedlings among 3 children."),
        )
        cs = split_children["beats"][0]["caption_states"]
        self.assertTrue(any("1 child" in st["text"] for st in cs))
        self.assertTrue(any("children" in st["text"] and "Each child gets {{12 / g}}" in st["text"] for st in cs))
        _assert_parity(self, split_children, ["s1"])

        split_kv = qb.compile_brief(
            {"say": "Each KV head serves 4.", "basis": "source", "show": ["split", 8, "query heads", 2, "KV heads"]},
            _ctx("Eight query heads share two KV heads."),
        )
        self.assertTrue(any("KV head gets {{8 / g}}" in st["text"] for st in split_kv["beats"][0]["caption_states"]))
        _assert_parity(self, split_kv, ["s1"])

        for noun, text in [
            ("sugar", "Membrane lets water through and blocks sugar."),
            ("salt", "Membrane lets water pass and blocks salt."),
            ("solute", "Osmosis across a semipermeable membrane."),
        ]:
            with self.subTest(noun=noun):
                osm = qb.compile_brief(
                    {"say": "Water moves right.", "basis": "source", "show": ["osmosis", 2, 10]},
                    _ctx(text),
                )
                joined = " ".join(st["text"] for st in osm["beats"][0]["caption_states"])
                self.assertIn(noun, joined)
                _assert_parity(self, osm, ["s1"])

        waves = qb.compile_brief(
            {"say": "Equal waves cancel.", "basis": "source", "show": ["waves", 1, 1, 0.5]},
            _ctx("Two equal sine waves half a turn out of phase."),
        )
        self.assertTrue(len(waves["beats"][0]["caption_states"]) == 3)
        _assert_parity(self, waves, ["s1"])

    def test_planner_no_longer_bypasses_writer_with_regex_helper(self):
        ctx = _ctx("Walk three blocks east and four blocks north.", "How far from the start?")
        fake = FakeClient(json.dumps({
            "say": "You walk 7 blocks; the straight-line shortcut is 5 blocks.",
            "basis": "source",
            "show": ["displacement", 3, "east", 4, "north", "blocks"],
        }))
        usage = {}
        lesson = lp.stream_quick_brief_lesson(fake, ctx, usage=usage)
        self.assertEqual(fake.calls, 1)
        self.assertEqual(usage["quick_brief_form"], "displacement")
        self.assertEqual(lesson["beats"][0]["elements"][0]["id"], "displacement_route")

    def test_say_hard_limit_and_word_boundary_source_quote(self):
        ctx = _ctx("A landing aerial deals 11 frames of shield stun and 15 frames of landing lag after hitting shield (7 frames if L-canceled).")
        say_155 = "x" * 155
        lesson = qb.compile_brief(
            {"say": say_155, "basis": "source", "show": ["bars", "frames", ["L-canceled", 7], ["Shield stun", 11], ["Lag", 15]]},
            ctx,
        )
        self.assertEqual(lesson["beats"][0]["caption"], say_155)
        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief({"say": "y" * 205, "basis": "source", "show": ["plain"]}, ctx)
        self.assertEqual(cm.exception.code, "invalid_record")

        quoted, ids = lp._source_quote(ctx, 108)
        self.assertEqual(ids, ["s1"])
        self.assertTrue(quoted.endswith("…"))
        self.assertNotIn("L-cancele", quoted)
        self.assertLessEqual(len(quoted), 108)

    def test_threshold_form_bounds_expressions_and_exposure(self):
        ctx = _ctx("Crouch canceling prevents knockdown up to 42% damage, then breaks above 42%.")
        lesson = qb.compile_brief(
            {"say": "CC holds up to 42%, then breaks.", "basis": "source",
             "show": ["threshold", "Damage", "%", 0, 42, 100, "CC holds", "CC breaks", "42% (KB 80)"]},
            ctx,
        )
        beat = lesson["beats"][0]
        self.assertEqual(beat["elements"][0]["id"], "threshold_axis")
        self.assertEqual(beat["elements"][0]["bg"], "none")
        self.assertEqual(beat["interaction"]["param"], "v")
        self.assertEqual(len(beat["caption_states"]), 2)
        self.assertEqual(lq.find_unbound_controls(lesson), [])
        _assert_parity(self, lesson, ["s1"])
        exposed = lp._expose_brief_lesson(lesson, ctx, ["s1"], True)
        self.assertIsNotNone(exposed)

        # Negative bounds and fractional step
        neg = qb.compile_brief(
            {"say": "Water freezes at 0°C.", "basis": "background",
             "show": ["threshold", "Temp", "°C", -20, 0, 20, "Solid ice", "Liquid water"]},
            ctx,
        )
        _assert_parity(self, neg, ["s1"])

        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief(
                {"say": "Bad bounds.", "basis": "source",
                 "show": ["threshold", "Damage", "%", 50, 42, 100, "A", "B"]},
                ctx,
            )
        self.assertEqual(cm.exception.code, "form_invalid")

    def test_scene_form_primitives_anchors_and_guards(self):
        examples = [
            ["scene",
             ["box", "hurt", 1.0, 2.0, 1.4, 2.5, "Hurtbox", 1, "zone"],
             ["circle", "sword", 4.5, 3.0, 1.2, "Hitbox", 0, "solid"],
             ["circle", "tip", 6.2, 3.0, 0.5, "Tipper", 3, "solid"],
             ["arrow", "hurt.right", "tip", "Disjoint", 0, "solid"],
             ["arrow", [8.5, 3.0], "hurt.right", "Short", 3, "blocked"]],
            ["scene",
             ["poly", "pipe", [[2.0, 0.5], [2.0, 4.5], [5.0, 4.5], [5.0, 2.8], [8.5, 2.8]], "P-trap", 2, "pipe"],
             ["box", "water", 1.6, 3.8, 3.8, 1.1, "Water seal", 0, "zone"],
             ["arrow", [2.0, 0.5], [2.0, 3.2], "Water", 0, "solid"],
             ["arrow", [8.2, 2.4], [5.4, 2.4], "Sewer gas", 3, "blocked"]],
            ["scene",
             ["box", "pan", 2.0, 0.8, 6.0, 1.2, "Iron pan", 3, "solid"],
             ["box", "glass", 2.0, 2.6, 6.0, 0.6, "Ceramic glass", 2, "dashed"],
             ["box", "coil", 3.0, 4.0, 4.0, 0.8, "Copper coil", 1, "solid"],
             ["arrow", "coil.top", "pan.bottom", "Field", 0, "dashed"]],
            ["scene",
             ["box", "wall", 1.5, 0.8, 1.2, 4.6, "Wall", 0, "solid"],
             ["box", "pier", 7.2, 1.8, 1.4, 3.6, "Pier", 2, "solid"],
             ["poly", "arch", [[2.7, 1.8], [7.2, 2.6]], "Buttress", 1, "solid"],
             ["arrow", "wall.right", "pier.left", "Thrust", 3, "solid"],
             ["arrow", "pier.bottom", [7.9, 5.9], "Ground", 2, "solid"]],
        ]
        ctx = _ctx("Spatial schematic.")
        for ex in examples:
            with self.subTest(scene=ex[1][1]):
                lesson = qb.compile_brief({"say": "Spatial schematic.", "basis": "source", "show": ex}, ctx)
                art = lesson["beats"][0]["elements"][0]
                self.assertEqual(art["id"], "spatial_scene")
                self.assertEqual(art["bg"], "none")
                self.assertLessEqual(len(art["shapes"]), lc.LIMITS["max_artwork_shapes"])
                _assert_parity(self, lesson, ["s1"])

        # Touching boxes keep downward arrow direction (never flipped) and auto-center compact scenes.
        compact = qb.compile_brief(
            {"say": "Compact P-trap.", "basis": "source",
             "show": ["scene",
                      ["box", "sink", 1, 0.5, 2, 1, "Sink", 0],
                      ["box", "pipe1", 1.5, 1.5, 0.6, 1.5, "Drain", 0],
                      ["box", "pipe2", 3.9, 1.5, 0.6, 1.5, "Sewer", 0],
                      ["arrow", "sink", "pipe1", "new water", 0]]},
            ctx,
        )
        c_shapes = compact["beats"][0]["elements"][0]["shapes"]
        arrow_path = next(s["d"] for s in c_shapes if s["kind"] == "path")
        # Extract M x1 y1 L x2 y2 from first subpath and assert y2 > y1 (downward).
        toks = arrow_path.split()
        self.assertGreater(float(toks[5]), float(toks[2]), "touching-box arrow must point downward")
        rects = [s for s in c_shapes if s["kind"] == "rect"]
        mid_x = (min(r["x"] for r in rects) + max(r["x"] + r["w"] for r in rects)) / 2.0
        self.assertAlmostEqual(mid_x, 160.0, delta=2.0)
        _assert_parity(self, compact, ["s1"])

        # Stringified digit tones ("0".."3") accepted from compact brief JSON
        str_tone = qb.compile_brief(
            {"say": "String tones.", "basis": "source",
             "show": ["scene", ["box", "a", 1, 1, 2, 2, "A", "0"], ["box", "b", 6, 1, 2, 2, "B", "2"],
                      ["arrow", "a.right", "b.left", "Flow", "1"]]},
            ctx,
        )
        _assert_parity(self, str_tone, ["s1"])

        # Unknown anchor rejected
        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief(
                {"say": "Bad anchor.", "basis": "source",
                 "show": ["scene", ["box", "a", 1, 1, 2, 2, "A"], ["arrow", "missing", "a", "x"]]},
                ctx,
            )
        self.assertEqual(cm.exception.code, "form_invalid")

        # Out-of-bounds rejected
        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief(
                {"say": "Bad bounds.", "basis": "source",
                 "show": ["scene", ["box", "a", 15, 1, 2, 2, "A"], ["box", "b", 1, 1, 2, 2, "B"]]},
                ctx,
            )
        self.assertEqual(cm.exception.code, "form_invalid")

        # Shape limit overflow safely raises scene_too_complex and downgrades
        crowded = ["scene"] + [["box", "b%d" % i, i * 0.9, 1.0, 0.8, 1.0, "L%d" % i] for i in range(10)] + \
                  []
        # 10 labeled boxes = 20 shapes (valid); verify scene_too_complex guard directly with poly+labels+arrows
        too_many_items = ["scene"] + [["box", "b%d" % i, i, 1, 0.8, 1, "B"] for i in range(11)]
        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief({"say": "Too many.", "basis": "source", "show": too_many_items}, ctx)
        self.assertEqual(cm.exception.code, "form_invalid")

    def test_compiled_scene_geometry_lint_clean(self):
        def _shapes_to_svg(art):
            parts = [
                f'<svg xmlns="http://www.w3.org/2000/svg" width="{art["width"]}" height="{art["height"]}" '
                f'viewBox="0 0 {art["width"]} {art["height"]}">'
                '<defs><clipPath id="cp"><rect x="0" y="0" width="320" height="216"/></clipPath></defs>'
                '<g clip-path="url(#cp)">'
            ]
            for sh in art["shapes"]:
                k = sh["kind"]
                if k == "rect":
                    parts.append(
                        f'<rect x="{sh["x"]}" y="{sh["y"]}" width="{sh["w"]}" height="{sh["h"]}" '
                        f'fill="#3b82f6" stroke="#1d4ed8" stroke-width="{sh.get("stroke_width", 1.5)}"/>'
                    )
                elif k == "circle":
                    parts.append(
                        f'<circle cx="{sh["cx"]}" cy="{sh["cy"]}" r="{sh["r"]}" fill="#3b82f6" stroke="#1d4ed8"/>'
                    )
                elif k == "polyline":
                    pts = " ".join(f"{x},{y}" for x, y in sh["points"])
                    parts.append(f'<polyline points="{pts}" fill="none" stroke="#64748b" stroke-width="{sh.get("stroke_width", 2)}"/>')
                elif k == "line":
                    parts.append(
                        f'<line x1="{sh["x1"]}" y1="{sh["y1"]}" x2="{sh["x2"]}" y2="{sh["y2"]}" '
                        f'stroke="#ef4444" stroke-width="{sh.get("stroke_width", 2)}"/>'
                    )
                elif k == "path":
                    parts.append(
                        f'<path d="{sh["d"]}" fill="none" stroke="#ef4444" stroke-width="{sh.get("stroke_width", 2)}"/>'
                    )
                elif k == "text":
                    parts.append(
                        f'<text x="{sh["x"]}" y="{sh["y"]}" text-anchor="{sh.get("anchor", "start")}" '
                        f'font-size="{sh.get("size", 11)}">{sh["text"]}</text>'
                    )
            parts.append("</g></svg>")
            return "".join(parts)

        scenes = {
            "flying_buttress": [
                "scene",
                ["box", "vault", 1.0, 0.8, 1.4, 2.0, "Vault", 0, "solid"],
                ["box", "wall", 1.0, 2.8, 1.2, 2.4, "Wall", 2, "solid"],
                ["poly", "flyer", [[2.4, 1.8], [6.4, 3.0]], "Flyer", 1, "solid"],
                ["box", "pier", 6.4, 2.2, 1.4, 2.8, "Outer pier", 2, "solid"],
                ["box", "found", 6.0, 5.0, 2.2, 0.8, "Foundation", 2, "solid"],
                ["arrow", "vault.right", "pier.left", "thrust", 0, "solid"],
                ["arrow", "pier.bottom", "found.top", "down", 3, "solid"],
            ],
            "sink_ptrap": [
                "scene",
                ["box", "sink", 1.2, 0.4, 2.2, 1.0, "Sink", 0, "solid"],
                ["poly", "pipe", [[2.3, 1.4], [2.3, 4.6], [5.4, 4.6], [5.4, 2.6], [8.6, 2.6]], "P-trap", 2, "pipe"],
                ["box", "water", 1.9, 3.9, 3.9, 1.0, "Water seal", 0, "zone"],
                ["arrow", "sink.bottom", [2.3, 3.8], "drain", 0, "solid"],
                ["arrow", [8.4, 2.2], [5.8, 2.2], "sewer gas", 3, "blocked"],
            ],
        }
        ctx = _ctx("Spatial schematic.")
        for name, show in scenes.items():
            with self.subTest(scene=name):
                lesson = qb.compile_brief({"say": "Spatial schematic.", "basis": "source", "show": show}, ctx)
                svg = _shapes_to_svg(lesson["beats"][0]["elements"][0])
                self.assertEqual(svg_lint.lint_svg_geometry(svg), [], f"{name}: {svg_lint.lint_svg_geometry(svg)}")

    def test_scene_poly_anchor_snap_filled_arrow_and_callout(self):
        ctx = _ctx("Connected arch schematic.")
        show = [
            "scene",
            ["box", "wall", 1.0, 1.0, 1.2, 4.0, "Wall", 2, "solid"],
            ["box", "pier", 7.2, 2.0, 1.4, 3.0, "Pier", 2, "solid"],
            ["poly", "arch", ["wall.right", [4.8, 1.3], "pier.left"], "Arch", 0, "filled"],
            ["arrow", "wall.right", "arch", "thrust", 3, "solid"],
        ]
        lesson = qb.compile_brief({"say": "Arch bridges wall to pier.", "basis": "source", "show": show}, ctx)
        art = lesson["beats"][0]["elements"][0]
        _assert_parity(self, lesson, ["s1"])
        rects = [s for s in art["shapes"] if s["kind"] == "rect"]
        wall_r, pier_r = rects[0], rects[1]
        poly = next(s for s in art["shapes"] if s["kind"] == "polygon")
        # First vertex snaps flush to wall right edge; last vertex snaps flush to pier left edge.
        self.assertAlmostEqual(poly["points"][0][0], wall_r["x"] + wall_r["w"], delta=0.1)
        self.assertAlmostEqual(poly["points"][-1][0], pier_r["x"], delta=0.1)
        # Arrow from wall.right to arch must point rightward (x2 > x1), never reversed.
        arrow = next(s for s in art["shapes"] if s["kind"] == "path")
        toks = arrow["d"].split()
        self.assertGreater(float(toks[4]), float(toks[1]), f"arrow reversed: {arrow['d']}")

        # Alias "fill" behaves identically to "filled"
        show_alias = copy.deepcopy(show)
        show_alias[3][5] = "fill"
        lesson_alias = qb.compile_brief({"say": "Alias.", "basis": "source", "show": show_alias}, ctx)
        self.assertTrue(any(s["kind"] == "polygon" for s in lesson_alias["beats"][0]["elements"][0]["shapes"]))
        _assert_parity(self, lesson_alias, ["s1"])

        # Crowded junction keeps text/stroke collisions clear via callout/leader placement.
        crowded = [
            "scene",
            ["box", "a", 2.0, 2.0, 1.2, 1.6, "Vessel A", 2, "solid"],
            ["box", "b", 3.4, 2.0, 1.2, 1.6, "Vessel B", 2, "solid"],
            ["box", "c", 4.8, 2.0, 1.2, 1.6, "Vessel C", 2, "solid"],
            ["poly", "p", ["a.top", [3.9, 1.2], "c.top"], "Top bridge pipe", 0, "pipe"],
            ["arrow", "a.right", "b.left", "push", 3, "solid"],
            ["arrow", "b.right", "c.left", "block", 3, "blocked"],
        ]
        c_lesson = qb.compile_brief({"say": "Crowded.", "basis": "source", "show": crowded}, ctx)
        _assert_parity(self, c_lesson, ["s1"])
        c_art = c_lesson["beats"][0]["elements"][0]
        parts = [
            '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="216" viewBox="0 0 320 216">'
        ]
        for sh in c_art["shapes"]:
            k = sh["kind"]
            if k == "rect":
                parts.append(f'<rect x="{sh["x"]}" y="{sh["y"]}" width="{sh["w"]}" height="{sh["h"]}" fill="#3b82f6" stroke="#1d4ed8"/>')
            elif k == "polyline":
                pts = " ".join(f"{x},{y}" for x, y in sh["points"])
                parts.append(f'<polyline points="{pts}" fill="none" stroke="#64748b" stroke-width="{sh.get("stroke_width", 2)}"/>')
            elif k == "line":
                parts.append(f'<line x1="{sh["x1"]}" y1="{sh["y1"]}" x2="{sh["x2"]}" y2="{sh["y2"]}" stroke="#ef4444" stroke-width="{sh.get("stroke_width", 1)}"/>')
            elif k == "path":
                parts.append(f'<path d="{sh["d"]}" fill="none" stroke="#ef4444" stroke-width="{sh.get("stroke_width", 2)}"/>')
            elif k == "text":
                parts.append(f'<text x="{sh["x"]}" y="{sh["y"]}" text-anchor="{sh.get("anchor", "start")}" font-size="{sh.get("size", 11)}">{sh["text"]}</text>')
        parts.append("</svg>")
        # Dotted leader lines may touch their own anchor; assert no text-text or text-box-border collisions.
        viols = [v for v in svg_lint.lint_svg_geometry("".join(parts)) if "text-text" in v or "text-box-border" in v]
        self.assertEqual(viols, [], viols)

