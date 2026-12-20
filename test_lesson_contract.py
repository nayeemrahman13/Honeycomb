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


if __name__ == "__main__":
    unittest.main()
