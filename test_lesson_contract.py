"""Offline unit tests for the Canvas v2 lesson contract (generative diagrams).

No model, network, capture or API key. Run:
    python3 -m unittest -q test_lesson_contract
"""
import json
import math
import os
import unittest
from pathlib import Path

import lesson_contract as lc

ROOT = Path(__file__).resolve().parent
CONTRACT_DIR = ROOT / "fixtures" / "canvas" / "lesson" / "contract"
FLAGSHIP_DIR = ROOT / "fixtures" / "canvas" / "lesson" / "flagship"

SOURCES = [
    {"id": "o1", "text": "Hydrogen bonding joins water molecules.", "x": 0.2, "y": 0.3, "w": 0.4, "h": 0.02},
    {"id": "o2", "text": "O-H inside a molecule is covalent.", "x": 0.2, "y": 0.34, "w": 0.4, "h": 0.02},
]
SOURCE_IDS = [b["id"] for b in SOURCES]


def base_lesson(**over):
    lesson = {
        "v": 2,
        "subject": "Hydrogen bonding",
        "depth": "relationship",
        "anchor": "o1",
        "beats": [
            {
                "id": "b1",
                "caption": "Recognize the molecule.",
                "basis": "source",
                "sources": ["o1"],
                "elements": [
                    {"t": "text", "id": "w1", "text": "H2O", "mark": "underline"},
                    {"t": "node", "id": "n1", "label": "O", "shape": "circle"},
                ],
            },
            {
                "id": "b2",
                "caption": "Rotate to align.",
                "basis": "illustration",
                "elements": [{"t": "path", "id": "g1", "d": "M 60 60 L 120 60 Z", "rotate": "angle"}],
                "interaction": {
                    "kind": "drag",
                    "id": "x1",
                    "prompt": "Rotate.",
                    "param": "angle",
                    "min": 0,
                    "max": 360,
                    "step": 5,
                    "readouts": [{"label": "aligned", "expr": "angle >= 180"}],
                },
            },
        ],
        "claims": [{"beat": "b1", "text": "Quote from the page.", "basis": "source", "sources": ["o1"]}],
        "expandable": ["Why ice floats"],
    }
    lesson.update(over)
    return lesson


class ExprDSLTest(unittest.TestCase):
    def test_compile_and_eval_arithmetic(self):
        res = lc.compile_expr("min(140 - 2*x, 120) / 2 + 1", {"x"})
        self.assertTrue(res["ok"])
        self.assertAlmostEqual(lc.eval_expr(res["ast"], {"x": 10}), 61.0)

    def test_comparisons_and_logic(self):
        res = lc.compile_expr("P >= 80 && Qd <= Qs", {"P", "Qd", "Qs"})
        self.assertTrue(res["ok"])
        self.assertEqual(lc.eval_expr(res["ast"], {"P": 90, "Qd": 20, "Qs": 30}), 1.0)
        self.assertEqual(lc.eval_expr(res["ast"], {"P": 70, "Qd": 40, "Qs": 20}), 0.0)

    def test_unknown_function_rejected(self):
        res = lc.compile_expr("eval('code')", set())
        self.assertFalse(res["ok"])
        self.assertEqual(res["errors"][0]["code"], "INVALID_EXPR")

    def test_unknown_param_rejected(self):
        res = lc.compile_expr("foo + 1", {"bar"})
        self.assertFalse(res["ok"])
        self.assertEqual(res["errors"][0]["code"], "UNKNOWN_PARAM")

    def test_missing_param_raises_and_safe_returns_none(self):
        res = lc.compile_expr("P * 2", {"P"})
        with self.assertRaises(lc.ExprError):
            lc.eval_expr(res["ast"], {})
        self.assertIsNone(lc.eval_expr_safe(res["ast"], {}))

    def test_division_by_zero_is_safe_not_fatal(self):
        res = lc.compile_expr("1 / z", {"z"})
        self.assertIsNone(lc.eval_expr_safe(res["ast"], {"z": 0}))

    def test_token_and_length_limits(self):
        self.assertFalse(lc.compile_expr("1+" * 40 + "1", set())["ok"])
        self.assertFalse(lc.compile_expr("a + " * 40 + "1", {"a"})["ok"])

    def test_unbalanced_paren_rejected(self):
        self.assertFalse(lc.compile_expr("(1 + 2", set())["ok"])

    def test_modulo_and_functions(self):
        # abs(floor(-2.5))=3, round(2.4)=2, max(1 % 2, 0)=1
        res = lc.compile_expr("abs(floor(-2.5)) + round(2.4) + max(1 % 2, 0)", set())
        self.assertTrue(res["ok"])
        self.assertEqual(lc.eval_expr(res["ast"], {}), 6.0)

    def test_sin_cos_sqrt_and_pi(self):
        # Radians; pi is a builtin constant, not an unknown parameter.
        res = lc.compile_expr("sin(pi / 2) + cos(pi) + sqrt(2)", set())
        self.assertTrue(res["ok"])
        self.assertAlmostEqual(lc.eval_expr(res["ast"], {}), 1.0 + -1.0 + math.sqrt(2), places=9)
        res = lc.compile_expr("pi", set())
        self.assertTrue(res["ok"])
        self.assertAlmostEqual(lc.eval_expr(res["ast"], {}), math.pi, places=12)

    def test_wrong_arity_rejected(self):
        for expr in ("sin(1, 2)", "cos()", "sqrt(1, 2)", "tan(1)"):
            res = lc.compile_expr(expr, set())
            self.assertFalse(res["ok"], expr)
            self.assertEqual(res["errors"][0]["code"], "INVALID_EXPR", expr)

    def test_non_finite_results_hide_never_nan(self):
        # An argument that overflows to infinity must hide the mark via the
        # safe path, never leak NaN into geometry.
        res = lc.compile_expr("sin(1000000000000 * x)", {"x"})
        self.assertTrue(res["ok"])
        self.assertIsNone(lc.eval_expr_safe(res["ast"], {"x": 1e300}))
        res = lc.compile_expr("sqrt(0 - 4)", set())
        self.assertTrue(res["ok"])
        self.assertIsNone(lc.eval_expr_safe(res["ast"], {}))
        with self.assertRaises(lc.ExprError):
            lc.eval_expr(res["ast"], {})

    def test_expression_capability_surface(self):
        # Advertised vocabulary (JS twin exports the identical lists).
        self.assertEqual(lc.EXPR_FUNCS, ["abs", "ceil", "cos", "floor", "max", "min", "round", "sin", "sqrt"])
        self.assertEqual(lc.EXPR_CONSTS, ["pi"])


class PathValidationTest(unittest.TestCase):
    def test_valid_multi_subpath(self):
        d = "M 77 64 C 77 56 103 56 103 64 C 103 72 77 72 77 64 Z M 80 74 L 62 96 Z"
        ok, msg = lc.validate_path_d(d)
        self.assertTrue(ok, msg)

    def test_out_of_bounds_rejected(self):
        ok, msg = lc.validate_path_d("M 0 0 L 500 0")
        self.assertFalse(ok)
        self.assertIn("bounds", msg)

    def test_relative_commands_rejected(self):
        ok, _ = lc.validate_path_d("m 0 0 l 10 10")
        self.assertFalse(ok)

    def test_bad_arity_rejected(self):
        ok, _ = lc.validate_path_d("M 10 10 L 20")
        self.assertFalse(ok)

    def test_must_start_with_move(self):
        ok, _ = lc.validate_path_d("L 10 10")
        self.assertFalse(ok)

    def test_path_style_validates_solid_or_dashed(self):
        # Shared contract fixtures cover this end to end; this pins the rule
        # (parity with the JS twin).
        for style, expect_ok in (("solid", True), ("dashed", True), ("dotted", False)):
            lesson = base_lesson()
            lesson["beats"][1]["elements"].append(
                {"t": "path", "id": "g2", "d": "M 10 10 L 40 40", "style": style}
            )
            res = lc.validate_lesson(lesson, source_ids=SOURCE_IDS, verified_crop=True)
            self.assertEqual(res["ok"], expect_ok, style)
            if expect_ok:
                norm = [e for e in res["lesson"]["beats"][1]["elements"] if e["id"] == "g2"][0]
                self.assertEqual(norm["style"], style)
            else:
                codes = [e["code"] for e in res["errors"]]
                self.assertIn("INVALID_VALUE", codes)


class LessonValidationTest(unittest.TestCase):
    def check(self, lesson, expect_ok, code=None):
        res = lc.validate_lesson(lesson, source_ids=SOURCE_IDS, verified_crop=True)
        self.assertEqual(res["ok"], expect_ok, res["errors"])
        if code is not None and not expect_ok:
            codes = [e["code"] for e in res["errors"]]
            self.assertIn(code, codes)
        return res

    def test_valid_lesson(self):
        self.check(base_lesson(), True)

    def test_prefix_defers_unresolved_refs(self):
        # A link to an element that exists in the snapshot resolves — even one
        # defined in a later beat (progressive: the renderer waits for it).
        lesson = base_lesson()
        lesson["beats"][0]["elements"].append({"t": "link", "from": "n1", "to": "n2", "style": "dashed"})
        lesson["beats"][1]["elements"].append({"t": "node", "id": "n2", "label": "H"})
        pre = lc.validate_lesson_prefix(lesson, source_ids=SOURCE_IDS, verified_crop=True)
        self.assertTrue(pre["ok"])
        # A link to an element that appears NOWHERE is deferred in a prefix...
        lesson["beats"][1]["elements"] = [e for e in lesson["beats"][1]["elements"] if e.get("id") != "n2"]
        pre = lc.validate_lesson_prefix(lesson, source_ids=SOURCE_IDS, verified_crop=True)
        self.assertTrue(pre["ok"])
        self.assertTrue(pre["pending_refs"])
        # ... and rejected by the complete check.
        self.check(lesson, False, "UNKNOWN_REF")

    def test_duplicate_beat_id(self):
        lesson = base_lesson()
        lesson["beats"][1]["id"] = "b1"
        self.check(lesson, False, "DUPLICATE_ID")

    def test_duplicate_element_id_across_beats(self):
        lesson = base_lesson()
        lesson["beats"][1]["elements"][0]["id"] = "w1"
        self.check(lesson, False, "DUPLICATE_ID")

    def test_first_beat_must_carry_an_element(self):
        lesson = base_lesson()
        lesson["beats"][0]["elements"] = []
        self.check(lesson, False, "INVALID_VALUE")

    def test_anchor_selection_requires_verified_crop(self):
        res = lc.validate_lesson(base_lesson(anchor="selection"), source_ids=SOURCE_IDS, verified_crop=False)
        self.assertFalse(res["ok"])
        self.assertIn("INVALID_VALUE", [e["code"] for e in res["errors"]])
        res = lc.validate_lesson(base_lesson(anchor="selection"), source_ids=SOURCE_IDS, verified_crop=True)
        self.assertTrue(res["ok"])

    def test_set_must_target_declared_param(self):
        lesson = base_lesson()
        lesson["beats"][1]["interaction"] = {
            "kind": "step", "id": "x2", "prompt": "Go.",
            "steps": [{"label": "s1", "set": {"angle2": 4}}],
        }
        self.check(lesson, False, "UNKNOWN_PARAM")

    def test_plot_binds_x_identifier(self):
        lesson = base_lesson()
        lesson["beats"][0]["elements"].append({
            "t": "plot", "id": "p1",
            "x": {"min": 0, "max": 60}, "y": {"min": 0, "max": 160},
            "curves": [{"expr": "140 - 2*x"}],
        })
        self.check(lesson, True)
        # ... but a curve cannot invent other free variables.
        lesson["beats"][0]["elements"][-1]["curves"][0]["expr"] = "140 - 2*q"
        self.check(lesson, False, "UNKNOWN_PARAM")

    def test_drag_start_must_sit_inside_the_range(self):
        lesson = base_lesson()
        lesson["beats"][1]["interaction"]["start"] = 90
        res = self.check(lesson, True)
        self.assertEqual(res["lesson"]["beats"][1]["interaction"]["start"], 90.0)
        lesson["beats"][1]["interaction"]["start"] = 400
        self.check(lesson, False, "BAD_RANGE")


class UpdateEnvelopeTest(unittest.TestCase):
    def envelope(self, lesson=None, **over):
        env = {
            "v": 2, "request_id": "r1", "lesson_id": "l1", "rev": 1,
            "phase": "preview", "final": False,
            "lesson": lesson if lesson is not None else base_lesson(),
        }
        env.update(over)
        return env

    def test_valid_preview_and_complete(self):
        self.assertTrue(lc.validate_lesson_update(self.envelope(), source_ids=SOURCE_IDS, verified_crop=True)["ok"])
        env = self.envelope(rev=2, phase="complete", final=True)
        self.assertTrue(lc.validate_lesson_update(env, source_ids=SOURCE_IDS, verified_crop=True)["ok"])

    def test_final_complete_requires_complete_lesson(self):
        lesson = base_lesson()
        lesson["beats"][1].pop("basis")
        env = self.envelope(lesson=lesson, rev=3, phase="complete", final=True)
        res = lc.validate_lesson_update(env, source_ids=SOURCE_IDS, verified_crop=True)
        self.assertFalse(res["ok"])
        self.assertIn("MISSING_FIELD", [e["code"] for e in res["errors"]])

    def test_partial_final_accepts_prefix(self):
        lesson = base_lesson()
        lesson["beats"][1].pop("basis")  # incomplete later beat
        env = self.envelope(lesson=lesson, rev=4, phase="partial", final=True)
        self.assertTrue(lc.validate_lesson_update(env, source_ids=SOURCE_IDS, verified_crop=True)["ok"])

    def test_final_needs_paintable_beat(self):
        env = self.envelope(lesson={"v": 2, "subject": "s", "beats": []}, rev=5, phase="complete", final=True)
        res = lc.validate_lesson_update(env, source_ids=SOURCE_IDS, verified_crop=True)
        self.assertFalse(res["ok"])

    def test_bad_rev_and_phase(self):
        env = self.envelope(rev=0)
        res = lc.validate_lesson_update(env, source_ids=SOURCE_IDS, verified_crop=True)
        self.assertIn("INVALID_REV", [e["code"] for e in res["errors"]])
        env = self.envelope(phase="finished")
        res = lc.validate_lesson_update(env, source_ids=SOURCE_IDS, verified_crop=True)
        self.assertIn("UNKNOWN_PHASE", [e["code"] for e in res["errors"]])


class ContractFixtureSuite(unittest.TestCase):
    """Every fixture in fixtures/canvas/lesson/contract, run against Python."""

    def test_all_contract_fixtures(self):
        files = sorted(CONTRACT_DIR.glob("*.json"))
        self.assertGreater(len(files), 20)
        for path in files:
            with self.subTest(fixture=path.name):
                doc = json.loads(path.read_text())
                sids = doc.get("source_ids")
                vc = bool(doc.get("verified_crop"))
                if doc["kind"] == "lesson":
                    res = lc.validate_lesson(doc["input"], source_ids=sids, verified_crop=vc)
                elif doc["kind"] == "lesson_prefix":
                    res = lc.validate_lesson_prefix(doc["input"], source_ids=sids, verified_crop=vc)
                elif doc["kind"] == "lesson_update":
                    res = lc.validate_lesson_update(doc["input"], source_ids=sids, verified_crop=vc)
                else:
                    self.fail("unknown fixture kind: %s" % doc["kind"])
                self.assertEqual(res["ok"], doc["expect_ok"], res["errors"])
                if not doc["expect_ok"] and doc.get("expect_code"):
                    codes = [e["code"] for e in res["errors"]]
                    self.assertIn(doc["expect_code"], codes)


class FlagshipSuite(unittest.TestCase):
    """The five acceptance scenarios validate against the shared contract."""

    LESSON_FILES = [
        "chemistry_hydrogen_bond.json",
        "cs_grouped_query_attention.json",
        "econ_price_ceiling.json",
        "english_dramatic_irony.json",
        "algebra_balance_scale.json",
    ]

    def test_all_five_flagship_lessons_validate(self):
        for name in self.LESSON_FILES:
            with self.subTest(lesson=name):
                doc = json.loads((FLAGSHIP_DIR / name).read_text())
                res = lc.validate_lesson(doc["input"], source_ids=doc["source_ids"], verified_crop=True)
                self.assertTrue(res["ok"], res["errors"])
                lesson = res["lesson"]
                # Preview beat is independently useful: real content, no dependency.
                self.assertTrue(lesson["beats"][0]["elements"])
                # Exactly one interaction across the lesson (one experiment).
                inters = [b.get("interaction") for b in lesson["beats"] if b.get("interaction")]
                self.assertEqual(len(inters), 1)
                # Claims cite real beats.
                for claim in lesson.get("claims", []):
                    self.assertIn(claim["beat"], {b["id"] for b in lesson["beats"]})

    def test_flagship_interactions_are_arithmetic_checked(self):
        econ = json.loads((FLAGSHIP_DIR / "econ_price_ceiling.json").read_text())["input"]
        drag = [b for b in econ["beats"] if b.get("interaction")][0]["interaction"]
        params = {"P": 60}
        results = {}
        for readout in drag["readouts"]:
            compiled = lc.compile_expr(readout["expr"], {"P"})
            self.assertTrue(compiled["ok"])
            results[readout["label"]] = lc.eval_expr(compiled["ast"], params)
        self.assertEqual(results["quantity demanded"], 40.0)
        self.assertEqual(results["quantity supplied"], 20.0)
        self.assertEqual(results["shortage"], 20.0)
        # Above equilibrium the shortage is clamped to zero.
        params = {"P": 100}
        for readout in drag["readouts"]:
            compiled = lc.compile_expr(readout["expr"], {"P"})
            results[readout["label"]] = lc.eval_expr(compiled["ast"], params)
        self.assertEqual(results["shortage"], 0.0)


class SourceBlockTest(unittest.TestCase):
    def test_valid_blocks(self):
        res = lc.validate_source_blocks(SOURCES)
        self.assertTrue(res["ok"])
        self.assertEqual([b["id"] for b in res["blocks"]], SOURCE_IDS)

    def test_reject_duplicate_and_empty(self):
        res = lc.validate_source_blocks([SOURCES[0], dict(SOURCES[0])])
        self.assertFalse(res["ok"])
        res = lc.validate_source_blocks([{"id": "o1", "text": "x", "x": 0.5, "y": 0.5, "w": 0, "h": 0.1}])
        self.assertFalse(res["ok"])

    def test_crop_to_screen(self):
        screen = lc.crop_to_screen({"x": 0.2, "y": 0.3, "w": 0.4, "h": 0.5},
                                   {"x": 0.25, "y": 0.2, "w": 0.5, "h": 0.1})
        self.assertEqual(screen, {"x": 0.3, "y": 0.4, "w": 0.2, "h": 0.05})


class PartitionContractTest(unittest.TestCase):
    """Compact partition records, shared fixture with the JS twin."""

    def test_shared_partition_cases(self):
        path = Path(__file__).resolve().parent / "fixtures" / "canvas" / "lesson" / "partition_cases.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(doc["cases"]), 8)
        for item in doc["cases"]:
            res = lc.validate_lesson(item["lesson"], source_ids=doc["source_ids"],
                                     verified_crop=doc["verified_crop"])
            self.assertEqual(res["ok"], item["expect_ok"],
                             "%s: %s" % (item["name"], res["errors"][:2]))
            if not item["expect_ok"]:
                codes = [e["code"] for e in res["errors"]]
                for code in item.get("error_codes", []):
                    self.assertIn(code, codes, "%s expected %s got %s" % (item["name"], code, codes))
            else:
                part = next(e for e in res["lesson"]["beats"][0]["elements"] if e["t"] == "partition")
                self.assertEqual(part["groups"]["choices"], item["lesson"]["beats"][0]["elements"][0]["groups"]["choices"])

    def test_compact_attention_flagship(self):
        path = Path(__file__).resolve().parent / "fixtures" / "canvas" / "lesson" / "flagship" / "cs_grouped_query_attention_compact.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        res = lc.validate_lesson(doc["input"], source_ids=doc["source_ids"], verified_crop=True)
        self.assertTrue(res["ok"], res["errors"][:2])
        part = next(e for e in res["lesson"]["beats"][0]["elements"] if e["t"] == "partition")
        self.assertEqual(part["items"], 8)
        self.assertEqual(part["groups"], {"param": "kv", "start": 2, "choices": [2, 8, 1]})


class SharedExpressionCases(unittest.TestCase):
    """sin/cos/sqrt + pi cases, shared fixture with the JS twin."""

    def test_shared_expression_cases(self):
        path = Path(__file__).resolve().parent / "fixtures" / "canvas" / "lesson" / "expression_cases.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(doc["cases"]), 18)
        for item in doc["cases"]:
            with self.subTest(case=item["name"]):
                res = lc.compile_expr(item["expr"], set(item.get("params", ())))
                self.assertEqual(res["ok"], item["expect_ok"], item["name"])
                if not item["expect_ok"]:
                    codes = [e["code"] for e in res["errors"]]
                    self.assertIn(item.get("error_code"), codes, item["name"])
                    continue
                if "eval" in item:
                    value = lc.eval_expr_safe(res["ast"], item["eval"])
                    if item["expect_value"] is None:
                        self.assertIsNone(value, item["name"])
                    else:
                        self.assertIsNotNone(value, item["name"])
                        self.assertAlmostEqual(value, item["expect_value"],
                                                delta=item.get("tolerance", 1e-9), msg=item["name"])


class SharedSequenceCases(unittest.TestCase):
    """The bounded sequence dim range, shared fixture with the JS twin."""

    def test_shared_sequence_cases(self):
        path = Path(__file__).resolve().parent / "fixtures" / "canvas" / "lesson" / "sequence_cases.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(doc["cases"]), 8)
        for item in doc["cases"]:
            with self.subTest(case=item["name"]):
                res = lc.validate_lesson(item["lesson"], source_ids=doc["source_ids"],
                                         verified_crop=doc["verified_crop"])
                self.assertEqual(res["ok"], item["expect_ok"],
                                 "%s: %s" % (item["name"], res["errors"][:2]))
                if not item["expect_ok"]:
                    codes = [e["code"] for e in res["errors"]]
                    for code in item.get("error_codes", []):
                        self.assertIn(code, codes, "%s expected %s got %s" % (item["name"], code, codes))
                else:
                    seq = next(e for e in res["lesson"]["beats"][0]["elements"] if e["t"] == "sequence")
                    if "dim" in item["lesson"]["beats"][0]["elements"][0] and item["lesson"]["beats"][0]["elements"][0]["dim"]:
                        self.assertEqual(seq.get("dim"), item["lesson"]["beats"][0]["elements"][0]["dim"])


class NewDemoSuite(unittest.TestCase):
    """The wave-interference and binary-search demonstrations validate."""

    def _load(self, name):
        doc = json.loads((FLAGSHIP_DIR / name).read_text())
        res = lc.validate_lesson(doc["input"], source_ids=doc["source_ids"], verified_crop=True)
        return doc, res

    def test_wave_interference_validates(self):
        doc, res = self._load("wave_interference.json")
        self.assertTrue(res["ok"], res["errors"][:2])
        lesson = res["lesson"]
        b1 = lesson["beats"][0]
        plots = [e for e in b1["elements"] if e["t"] == "plot"]
        self.assertEqual(len(plots), 2, "input waves above their sum")
        # Identical x scale for inputs and sum; fixed y scales.
        self.assertEqual(plots[0]["x"], plots[1]["x"])
        self.assertEqual((plots[0]["y"]["min"], plots[0]["y"]["max"]), (-1.5, 1.5))
        self.assertEqual((plots[1]["y"]["min"], plots[1]["y"]["max"]), (-2.5, 2.5))
        drag = b1["interaction"]
        self.assertEqual(drag["param"], "phase")
        self.assertEqual((drag["min"], drag["max"], drag["step"], drag["start"]), (0.0, 0.5, 0.125, 0.0))
        # The amplitude readout is checked arithmetic: 2, sqrt(2), 0, then 0.5.
        amp_expr = drag["readouts"][0]["expr"]
        compiled = lc.compile_expr(amp_expr, {"amp2", "phase"})
        self.assertTrue(compiled["ok"])
        for phase, want in ((0.0, 2.0), (0.25, math.sqrt(2)), (0.5, 0.0)):
            self.assertAlmostEqual(lc.eval_expr(compiled["ast"], {"amp2": 1, "phase": phase}), want, places=9)
        self.assertAlmostEqual(lc.eval_expr(compiled["ast"], {"amp2": 0.5, "phase": 0.5}), 0.5, places=9)
        # The transfer beat binds the amplitude param with a default of 1.
        value = [b for b in lesson["beats"] if b.get("interaction", {}).get("param") == "amp2"][0]["interaction"]
        self.assertEqual([o["value"] for o in value["options"]], [1.0, 0.5])

    def test_binary_search_demo_validates(self):
        doc, res = self._load("binary_search_demo.json")
        self.assertTrue(res["ok"], res["errors"][:2])
        lesson = res["lesson"]
        b1 = lesson["beats"][0]
        seqs = [e for e in b1["elements"] if e["t"] == "sequence"]
        self.assertGreaterEqual(len(seqs), 10, "gated alternatives per target")
        # Every gated alternative reads the declared target param.
        for seq in seqs:
            self.assertIn("target", seq["when"])
        value = b1["interaction"]
        self.assertEqual(value["kind"], "value")
        self.assertEqual([o["value"] for o in value["options"]], [14.0, 2.0, 9.0, 20.0, 5.0])
        # The comparisons readout is checked arithmetic.
        compiled = lc.compile_expr(value["readouts"][0]["expr"], {"target"})
        self.assertTrue(compiled["ok"])
        for target, want in ((14, 2.0), (2, 2.0), (9, 1.0), (20, 3.0), (5, 3.0)):
            self.assertEqual(lc.eval_expr(compiled["ast"], {"target": target}), want)

    def test_dramatic_irony_toggle_validates(self):
        doc, res = self._load("english_dramatic_irony.json")
        self.assertTrue(res["ok"], res["errors"][:2])
        lesson = res["lesson"]
        b4 = [b for b in lesson["beats"] if b["id"] == "b4"][0]
        value = b4["interaction"]
        self.assertEqual(value["kind"], "value")
        self.assertEqual([o["value"] for o in value["options"]], [0.0, 1.0])
        # Conditional text switches on the declared mode param; the audience
        # statement carries no gate (retained in both states).
        gated = [e for e in b4["elements"] if e.get("when")]
        self.assertEqual(sorted(e["when"] for e in gated),
                         ["mode == 0", "mode == 0", "mode == 1", "mode == 1"])
        aud = [e for e in b4["elements"] if e.get("id") == "aud"][0]
        self.assertNotIn("when", aud)


class RichVisualsAndPedagogyCases(unittest.TestCase):
    """Shared fixtures for illustration, particles, stage, storyboard, pedagogy, and lesson_asset."""

    def _run_shared_lesson_fixture(self, filename, min_cases):
        path = ROOT / "fixtures" / "canvas" / "lesson" / filename
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(doc["cases"]), min_cases)
        for item in doc["cases"]:
            with self.subTest(fixture=filename, case=item["name"]):
                res = lc.validate_lesson(item["lesson"], source_ids=doc["source_ids"],
                                         verified_crop=doc["verified_crop"])
                self.assertEqual(res["ok"], item["expect_ok"],
                                 "%s: %s" % (item["name"], res["errors"][:3]))
                if not item["expect_ok"]:
                    codes = [e["code"] for e in res["errors"]]
                    for code in item.get("error_codes", []):
                        self.assertIn(code, codes, "%s expected %s got %s" % (item["name"], code, codes))
        return doc

    def test_exported_vocabulary_and_limits(self):
        self.assertEqual(lc.VERSION, 2)
        self.assertEqual(lc.LIMITS["max_prompt"], 160)
        self.assertEqual(lc.LIMITS["max_prompt_ill"], 420)
        self.assertEqual(len(lc.ELEMENT_KINDS), 16)
        self.assertIn("artwork", lc.ELEMENT_KINDS)
        self.assertIn("table", lc.ELEMENT_KINDS)
        self.assertEqual(lc.ARTWORK_SHAPE_KINDS, ["path", "polygon", "polyline", "rect", "circle", "ellipse", "line", "text"])
        self.assertEqual(lc.ARTWORK_BGS, ["none", "paper", "slate", "sky", "ocean", "earth"])
        self.assertEqual(lc.ARTWORK_DASHES, ["solid", "dashed", "dotted"])
        self.assertEqual(lc.ARTWORK_ANCHORS, ["start", "middle", "end"])
        self.assertEqual(len(lc.NODE_ICONS), 60)
        self.assertEqual(lc.NODE_ICONS, sorted(lc.NODE_ICONS))
        self.assertIn("bolt", lc.NODE_ICONS)
        self.assertEqual(lc.NODE_STYLES, ["editorial", "card", "glyph", "badge"])
        self.assertEqual(lc.ILLUSTRATION_STYLES, ["editorial_ink", "watercolor", "cutaway", "chalkboard", "storybook"])
        self.assertEqual(lc.ILLUSTRATION_ASPECTS, ["4:3", "16:9", "1:1"])
        self.assertEqual(lc.MEMBRANE_STYLES, ["selective", "solid", "open"])
        self.assertEqual(len(lc.STAGE_KINDS), 15)
        self.assertEqual(lc.STAGE_ANCHORS, ["center", "left", "right", "top", "bottom"])
        self.assertEqual(lc.STORYBOARD_LAYOUTS, ["split", "strip", "timeline"])
        self.assertEqual(lc.STORYBOARD_STATUSES, ["known", "hidden", "revealed", "active", "dim"])
        self.assertEqual(lc.DEPTH_TIERS, ["intuition", "mechanism", "formal"])

    def test_shared_illustration_and_asset_cases(self):
        doc = self._run_shared_lesson_fixture("illustration_cases.json", 10)
        self.assertGreaterEqual(len(doc["asset_cases"]), 6)
        for item in doc["asset_cases"]:
            with self.subTest(asset_case=item["name"]):
                res = lc.validate_lesson_asset(item["asset"])
                self.assertEqual(res["ok"], item["expect_ok"],
                                 "%s: %s" % (item["name"], res["errors"][:3]))
                if not item["expect_ok"]:
                    codes = [e["code"] for e in res["errors"]]
                    for code in item.get("error_codes", []):
                        self.assertIn(code, codes, "%s expected %s got %s" % (item["name"], code, codes))
                else:
                    self.assertIsNotNone(res["asset"])
                    self.assertEqual(res["asset"]["v"], 2)

    def test_shared_particles_cases(self):
        self._run_shared_lesson_fixture("particles_cases.json", 6)

    def test_shared_stage_cases(self):
        self._run_shared_lesson_fixture("stage_cases.json", 7)

    def test_shared_storyboard_cases(self):
        self._run_shared_lesson_fixture("storyboard_cases.json", 7)

    def test_shared_pedagogy_cases(self):
        self._run_shared_lesson_fixture("pedagogy_cases.json", 10)

    def test_shared_artwork_cases(self):
        self._run_shared_lesson_fixture("artwork_cases.json", 14)

    def test_plot_animate_true_allows_declared_t_in_fills_and_defaults(self):
        # When animate is omitted, a lesson-declared drag param named "t" is still allowed.
        lesson = base_lesson()
        lesson["beats"][0]["elements"].append({
            "t": "plot", "id": "p_decl",
            "x": {"min": 0, "max": 6}, "y": {"min": -2, "max": 2},
            "curves": [{"expr": "sin(x - t)"}],
            "fills": [{"between": [0, None], "from": "0", "to": "t"}],
        })
        lesson["beats"][0]["interaction"] = {
            "kind": "drag", "id": "dt", "prompt": "Move t.", "param": "t", "min": 0, "max": 6, "step": 1
        }
        res = lc.validate_lesson(lesson, source_ids=SOURCE_IDS, verified_crop=True)
        self.assertTrue(res["ok"], res["errors"])

    def test_illustration_bad_flow_ref_rejected_in_prefix(self):
        lesson = {
            "v": 2, "subject": "Prefix flow check", "anchor": "o1",
            "beats": [{
                "id": "b1", "caption": "Intra-element flow refs must resolve immediately.", "basis": "illustration",
                "elements": [{
                    "t": "illustration", "id": "ill1", "prompt": "Cutaway diagram of a volcano.",
                    "regions": [{"id": "r1", "label": "Magma", "x": 0.5, "y": 0.8}],
                    "flows": [{"from": "r1", "to": "vent"}],
                }],
            }],
        }
        res = lc.validate_lesson_prefix(lesson, source_ids=SOURCE_IDS, verified_crop=True)
        self.assertFalse(res["ok"])
        self.assertIn("UNKNOWN_REF", [e["code"] for e in res["errors"]])

    def test_data_url_trailing_newline_rejected(self):
        res = lc.validate_lesson_asset({
            "v": 2, "request_id": "r1", "lesson_id": "l1", "element_id": "ill1",
            "data_url": "data:image/png;base64,AAAA\n",
            "width": 64, "height": 64, "elapsed_ms": 0, "cached": True,
        })
        self.assertFalse(res["ok"])
        self.assertIn("INVALID_VALUE", [e["code"] for e in res["errors"]])


if __name__ == "__main__":
    unittest.main()
