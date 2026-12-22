"""Offline tests for lesson_quick_checks (quick-explain refinement).

No model, network, capture or API key. The real saved counterexample
(render-review/v2-showcase/live_osmosis.json) drives the main suite; healthy
curated fixtures and the other saved live outputs check for interference.
Expected outcomes are calculated independently of the module under test.
Run:
    python3 -m unittest -q test_lesson_quick_checks
"""
import copy
import json
import unittest
from pathlib import Path

import lesson_contract as lc
import lesson_planner as lp
import lesson_quick_checks as lq

ROOT = Path(__file__).resolve().parent
SHOWCASE = ROOT / "render-review" / "v2-showcase"
FLAGSHIP = ROOT / "fixtures" / "canvas" / "lesson" / "flagship"
LESSON_FIXTURES = ROOT / "fixtures" / "canvas" / "lesson"


def live_ctx(record):
    """A planner context matching a saved bench record's selection."""
    return lp.build_lesson_context(
        kind="circle",
        selection={
            "crop": {"x": 0.1, "y": 0.2, "w": 0.6, "h": 0.05},
            "ocr_blocks": record["sources"],
            "verified": bool(record.get("verified_crop")),
        },
    )


def eval_with(expr, params):
    """Evaluate one contract expression against params (test-side helper)."""
    res = lc.compile_expr(expr, set(params))
    if not res["ok"]:
        raise AssertionError("bad expr %r: %s" % (expr, res["errors"]))
    return lc.eval_expr(res["ast"], params)


def expected_direction(left_solute, right_solute):
    """Independent physics: at equal volume and pressure, water crosses the
    membrane toward the side with more impermeant solute. Direction only."""
    if right_solute > left_solute:
        return 1.0
    if right_solute < left_solute:
        return -1.0
    return 0.0


class OsmosisCounterexampleTest(unittest.TestCase):
    """The concrete live osmosis beat, frozen end to end."""

    @classmethod
    def setUpClass(cls):
        cls.record = json.loads((SHOWCASE / "live_osmosis.json").read_text())
        cls.ctx = live_ctx(cls.record)
        cls.input = cls.record["input"]
        cls.before = copy.deepcopy(cls.input)
        cls.out = lq.refine_quick_lesson(cls.input, cls.ctx)

    def particles(self, lesson):
        return next(e for e in lesson["beats"][0]["elements"] if e["t"] == "particles")

    def test_input_untouched_and_deterministic(self):
        self.assertEqual(self.input, self.before)
        again = lq.refine_quick_lesson(self.input, self.ctx)
        self.assertEqual(again, self.out)
        self.assertIsNot(again, self.input)

    def test_frozen_regression_fixture(self):
        """The flagship fixture is exactly refine(live_osmosis) — replay can
        render it and this test catches any drift in the refinement."""
        doc = json.loads((FLAGSHIP / "quick_osmosis.json").read_text())
        self.assertEqual(self.out, doc["input"])
        self.assertEqual(doc["source_ids"], self.record["source_ids"])
        self.assertTrue(doc["verified_crop"])

    def test_validation_parity(self):
        sid = lp.source_ids(self.ctx)
        chk = lc.validate_lesson(self.out, source_ids=sid, verified_crop=True)
        self.assertTrue(chk["ok"], chk["errors"])
        # The planner's relationship-first checks all pass on the fix.
        checks = lp.relationship_first_checks(self.out, self.record["sources"][0]["text"])
        for name, value in checks.items():
            self.assertTrue(value, name)

    def test_unbound_controls_detected_then_resolved(self):
        self.assertEqual(
            [c["interaction"] for c in lq.find_unbound_controls(self.input)],
            ["x1", "x3"],
        )
        self.assertEqual(lq.find_unbound_controls(self.out), [])

    def test_solute_counts_follow_the_control(self):
        species = {sp["id"]: sp for sp in self.particles(self.out)["species"]}
        self.assertEqual(species["s"]["counts"], ["2", "S"])
        for s in (0, 2, 10):
            self.assertEqual(eval_with(species["s"]["counts"][1], {"S": s}), float(s))

    def test_water_counts_equal_volumes(self):
        """Equal compartments: water total preserved from the source drawing
        (14 + 8) and split evenly."""
        species = {sp["id"]: sp for sp in self.particles(self.out)["species"]}
        src_total = sum(eval_with(c, {}) for c in ["14", "8"])
        w = [eval_with(c, {}) for c in species["w"]["counts"]]
        self.assertEqual(w, [11.0, 11.0])
        self.assertEqual(sum(w), src_total)

    def test_flux_direction_derived_independently(self):
        """Left / balanced / right at 0 / 2 / 10 — and at every other drag
        position — matching independently calculated physics."""
        flux = self.particles(self.out)["flux"]
        self.assertEqual(flux["label"], "net water movement")
        for s in (0, 1, 2, 3, 5, 10, 20):
            self.assertEqual(
                eval_with(flux["expr"], {"S": s}),
                expected_direction(2, s),
                "S=%s" % s,
            )

    def test_flux_value_is_a_direction_not_a_rate(self):
        flux = self.particles(self.out)["flux"]
        for s in (0, 2, 10):
            self.assertIn(eval_with(flux["expr"], {"S": s}), (-1.0, 0.0, 1.0))

    def test_no_false_measured_rates(self):
        """The invented readout max(S - 2, 0) labelled 'net water flow' and
        the pinned flux 6 are gone; readouts report counts and a count
        difference only."""
        inter = self.out["beats"][0]["interaction"]
        exprs = {r["expr"] for r in inter["readouts"]}
        self.assertNotIn("max(S - 2, 0)", exprs)
        self.assertNotIn("6", exprs)
        labels = " ".join(r["label"] for r in inter["readouts"])
        self.assertNotIn("flow", labels.lower())
        self.assertEqual(exprs, {"2", "S", "S - 2"})
        for s in (0, 2, 10):
            values = {r["label"]: eval_with(r["expr"], {"S": s}) for r in inter["readouts"]}
            self.assertEqual(values["solute on left"], 2.0)
            self.assertEqual(values["solute on right"], float(s))
            self.assertEqual(values["difference (right-left)"], float(s - 2))

    def test_neutral_side_labels(self):
        comps = self.particles(self.out)["compartments"]
        self.assertEqual([c["id"] for c in comps], ["left", "right"])
        self.assertEqual([c["label"] for c in comps],
                         ["left compartment", "right compartment"])
        # The state-dependent labels are gone from the interactive beat.
        beat1 = json.dumps(self.out["beats"][0])
        self.assertNotIn("low solute", beat1)
        self.assertNotIn("high solute", beat1)

    def test_accessible_control_declares_visible_effect(self):
        inter = self.out["beats"][0]["interaction"]
        self.assertEqual(inter["kind"], "drag")
        self.assertEqual(inter["id"], "x1")
        self.assertEqual(inter["param"], "S")
        self.assertEqual((inter["min"], inter["max"], inter["step"], inter["start"]),
                         (0.0, 20.0, 1.0, 10.0))
        # 0, 2 and 10 are reachable positions on the step grid.
        for s in (0, 2, 10):
            offset = (s - inter["min"]) / inter["step"]
            self.assertEqual(offset, int(offset))
            self.assertTrue(inter["min"] <= s <= inter["max"])
        prompt = inter["prompt"].lower()
        self.assertIn("solute", prompt)
        self.assertIn("drawing", prompt)
        self.assertIn("direction", prompt)

    def test_assumptions_and_illustrative_values_marked(self):
        beat1 = self.out["beats"][0]
        notes = [e for e in beat1["elements"] if e["t"] == "note"]
        self.assertEqual(len(notes), 1)
        note = notes[0]
        self.assertEqual(note["target"], "pt1")
        self.assertTrue(lp._ILLUSTRATION_LABEL_RE.search(note["text"]))
        self.assertIn("equal", note["text"].lower())
        self.assertIn("illustrative", note["text"].lower())

    def test_ids_and_sources_preserved(self):
        self.assertEqual([b["id"] for b in self.out["beats"]], ["b1", "b2", "b3"])
        self.assertEqual(self.out["anchor"], "o1")
        ids = {e["id"] for b in self.out["beats"] for e in b["elements"] if "id" in e}
        self.assertLessEqual({"pt1", "n1", "n2", "w1"}, ids)
        self.assertEqual({c["id"] for c in self.particles(self.out)["compartments"]},
                         {"left", "right"})
        for beat in self.out["beats"]:
            self.assertEqual(beat.get("sources"), ["o1"])
        # The unsafe readout-only control on b3 is gone; its text stays.
        b3 = self.out["beats"][2]
        self.assertNotIn("interaction", b3)
        w1 = next(e for e in b3["elements"] if e["id"] == "w1")
        self.assertEqual(w1["text"], "Net flow = 0 when solute is balanced on both sides.")
        # The select on b2 is untouched (it reveals a real element).
        self.assertEqual(self.out["beats"][1]["interaction"]["id"], "x2")

    def test_prefix_snapshot_is_refined_too(self):
        """Streaming prefix (b2's reveal of w1 still pending): the rebind
        applies under the prefix validator without waiting for the tail."""
        prefix = copy.deepcopy(self.input)
        prefix["beats"] = prefix["beats"][:2]
        out = lq.refine_quick_lesson(prefix, self.ctx)
        chk = lc.validate_lesson_prefix(out, source_ids=lp.source_ids(self.ctx),
                                        verified_crop=True)
        self.assertTrue(chk["ok"], chk["errors"])
        species = {sp["id"]: sp for sp in
                   next(e for e in out["beats"][0]["elements"] if e["t"] == "particles")["species"]}
        self.assertEqual(species["s"]["counts"], ["2", "S"])


class OsmosisRebindGates(unittest.TestCase):
    """The rebind fires only on the osmotic schematic: positive structural
    and semantic checks, no broad heuristics, no forced classes."""

    def lesson_with_particles(self, species, interaction, labels=("left", "right")):
        return {
            "v": 2,
            "subject": "Osmosis across a semi-permeable membrane",
            "anchor": "o1",
            "beats": [{
                "id": "b1",
                "caption": "Water crosses the membrane toward the side with more solute.",
                "basis": "source",
                "sources": ["o1"],
                "elements": [{
                    "t": "particles", "id": "pt1",
                    "compartments": [
                        {"id": "left", "label": labels[0], "tone": 0},
                        {"id": "right", "label": labels[1], "tone": 1},
                    ],
                    "membrane": {"style": "selective", "pores": 4, "label": "semipermeable"},
                    "species": species,
                    "flux": {"expr": "3", "label": "net flow"},
                }],
                "interaction": interaction,
            }],
        }

    def ctx(self):
        blocks = [{"id": "o1", "text": "Osmosis moves water across a semi-permeable membrane.",
                   "x": 0.1, "y": 0.2, "w": 0.6, "h": 0.05}]
        return lp.build_lesson_context(kind="circle", blocks=blocks)

    def drag(self, param="S", **over):
        inter = {"kind": "drag", "id": "x1",
                 "prompt": "Drag the solute count on the right.",
                 "param": param, "min": 0.0, "max": 12.0, "step": 1.0, "start": 9.0,
                 "readouts": [{"label": "solute on right", "expr": param}]}
        inter.update(over)
        return inter

    def osmosis_species(self):
        return [
            {"id": "w", "label": "water", "radius": 4.0, "tone": 0, "crosses": True,
             "counts": ["9", "7"], "speed": "1.2"},
            {"id": "s", "label": "solute", "radius": 7.0, "tone": 2, "crosses": False,
             "counts": ["3", "9"], "speed": "0.7"},
        ]

    def refined_particles(self, lesson):
        out = lq.refine_quick_lesson(lesson, self.ctx())
        return out, next(e for e in out["beats"][0]["elements"] if e["t"] == "particles")

    def test_positive_match_rebinds(self):
        lesson = self.lesson_with_particles(self.osmosis_species(), self.drag())
        out, pt = self.refined_particles(lesson)
        solute = next(sp for sp in pt["species"] if not sp["crosses"])
        water = next(sp for sp in pt["species"] if sp["crosses"])
        self.assertEqual(solute["counts"], ["3", "S"])       # left kept, right = control
        self.assertEqual(water["counts"], ["8", "8"])       # 9 + 7 split evenly
        self.assertEqual(pt["flux"]["expr"], "(S > 3) - (S < 3)")
        self.assertEqual([c["label"] for c in pt["compartments"]],
                         ["left compartment", "right compartment"])
        inter = out["beats"][0]["interaction"]
        self.assertEqual([r["expr"] for r in inter["readouts"]], ["3", "S", "S - 3"])
        chk = lc.validate_lesson(out, source_ids=["o1"])
        self.assertTrue(chk["ok"], chk["errors"])

    def test_value_control_gets_choose_prompt(self):
        inter = {"kind": "value", "id": "x1",
                 "prompt": "Choose the solute count on the right.",
                 "param": "N", "options": [{"value": 9, "label": "9"},
                                           {"value": 4, "label": "4"},
                                           {"value": 0, "label": "0"}]}
        lesson = self.lesson_with_particles(self.osmosis_species(), inter)
        out, _ = self.refined_particles(lesson)
        prompt = out["beats"][0]["interaction"]["prompt"]
        self.assertIn("Choose", prompt)
        solute = next(sp for sp in _.get("species") if not sp["crosses"])
        self.assertEqual(solute["counts"], ["3", "N"])

    def test_equal_water_counts_kept_verbatim(self):
        species = self.osmosis_species()
        species[0]["counts"] = ["10", "10"]
        lesson = self.lesson_with_particles(species, self.drag())
        _, pt = self.refined_particles(lesson)
        water = next(sp for sp in pt["species"] if sp["crosses"])
        self.assertEqual(water["counts"], ["10", "10"])

    def test_three_species_no_rebind(self):
        species = self.osmosis_species() + [
            {"id": "w2", "label": "water vapour", "radius": 3.0, "crosses": True,
             "counts": ["1", "1"]},
        ]
        lesson = self.lesson_with_particles(species, self.drag())
        out, pt = self.refined_particles(lesson)
        self.assertNotIn("interaction", out["beats"][0])
        solute = next(sp for sp in pt["species"] if not sp["crosses"])
        self.assertEqual(solute["counts"], ["3", "9"])  # drawing untouched

    def test_no_membrane_no_rebind(self):
        lesson = self.lesson_with_particles(self.osmosis_species(), self.drag())
        lesson["beats"][0]["elements"][0].pop("membrane")
        out, pt = self.refined_particles(lesson)
        self.assertNotIn("interaction", out["beats"][0])
        self.assertEqual(pt["flux"]["expr"], "3")

    def test_non_osmotic_labels_no_rebind(self):
        """A two-compartment gas exchange schematic must not be rewritten
        with osmosis direction semantics."""
        species = [
            {"id": "o2", "label": "oxygen", "radius": 4.0, "crosses": True,
             "counts": ["9", "7"]},
            {"id": "n2", "label": "nitrogen", "radius": 6.0, "crosses": False,
             "counts": ["3", "9"]},
        ]
        lesson = self.lesson_with_particles(
            species, self.drag(),
            labels=("alveolus", "capillary"))
        lesson["subject"] = "Gas exchange across the respiratory membrane"
        out, pt = self.refined_particles(lesson)
        self.assertNotIn("interaction", out["beats"][0])
        self.assertEqual([c["label"] for c in pt["compartments"]], ["alveolus", "capillary"])
        self.assertEqual(pt["flux"]["expr"], "3")

    def test_bound_control_untouched(self):
        species = self.osmosis_species()
        species[1]["counts"] = ["3", "S"]  # already driven by the control
        lesson = self.lesson_with_particles(species, self.drag())
        lesson["beats"][0]["elements"][0]["flux"] = {
            "expr": "(S > 3) - (S < 3)", "label": "net water movement"}
        out = lq.refine_quick_lesson(lesson, self.ctx())
        self.assertEqual(out, lesson)
        self.assertEqual(lq.find_unbound_controls(lesson), [])

    def test_param_used_in_later_beat_is_bound(self):
        """A control whose parameter drives marks in another beat is a valid
        control-dependent path: never stripped, never rebound."""
        lesson = self.lesson_with_particles(self.osmosis_species(), self.drag())
        lesson["beats"].append({
            "id": "b2", "caption": "Later view.", "basis": "source", "sources": ["o1"],
            "elements": [{"t": "text", "id": "w1", "text": "At S marks the drawn level.",
                          "when": "S > 3", "style": "ink"}],
        })
        out = lq.refine_quick_lesson(lesson, self.ctx())
        self.assertEqual(out, lesson)


class UnboundStripTest(unittest.TestCase):
    """Unbound controls that cannot be rebound: keep the honest static
    explanation, prevent dangling params and references."""

    def ctx(self):
        blocks = [{"id": "o1", "text": "some source sentence",
                   "x": 0.1, "y": 0.2, "w": 0.6, "h": 0.05}]
        return lp.build_lesson_context(kind="circle", blocks=blocks)

    def test_static_caption_kept_when_no_control_reference(self):
        lesson = {
            "v": 2, "subject": "Wave interference", "anchor": "o1",
            "beats": [{
                "id": "b1",
                "caption": "Opposite inputs cancel; equal inputs add.",
                "basis": "source", "sources": ["o1"],
                "elements": [{"t": "text", "id": "w1", "text": "Sum stays flat.",
                              "style": "ink"}],
                "interaction": {"kind": "drag", "id": "x9", "prompt": "Drag.",
                                "param": "A", "min": 0.0, "max": 5.0, "step": 1.0,
                                "start": 2.0,
                                "readouts": [{"label": "amplitude", "expr": "A"}]},
            }],
        }
        out = lq.refine_quick_lesson(lesson, self.ctx())
        beat = out["beats"][0]
        self.assertNotIn("interaction", beat)
        self.assertEqual(beat["caption"], "Opposite inputs cancel; equal inputs add.")
        self.assertEqual(beat["elements"][0]["text"], "Sum stays flat.")
        chk = lc.validate_lesson(out, source_ids=["o1"])
        self.assertTrue(chk["ok"], chk["errors"])

    def test_control_referencing_caption_repaired(self):
        lesson = {
            "v": 2, "subject": "Volcano pressure", "anchor": "o1",
            "beats": [{
                "id": "b1",
                "caption": "Drag the pressure and watch: low pressure keeps magma low.",
                "basis": "background", "sources": ["o1"],
                "elements": [{"t": "path", "id": "p1", "d": "M 10 10 L 40 40"}],
                "interaction": {"kind": "drag", "id": "x1", "prompt": "Drag pressure.",
                                "param": "P", "min": 0.0, "max": 100.0, "step": 5.0,
                                "start": 50.0,
                                "readouts": [{"label": "magma height", "expr": "P"}]},
            }],
        }
        out = lq.refine_quick_lesson(lesson, self.ctx())
        beat = out["beats"][0]
        self.assertNotIn("interaction", beat)
        # The informative post-colon claim survives; the drag instruction goes.
        self.assertEqual(beat["caption"], "Low pressure keeps magma low.")
        self.assertEqual(beat["elements"][0]["id"], "p1")

    def test_control_only_caption_replaced_by_grounded_static_info(self):
        """No filler line: when the caption only instructed the removed
        control, keep the cited source sentence as the static caption."""
        source = "Springs stretch in proportion to the applied force."
        lesson = {
            "v": 2, "subject": "Springs", "anchor": "o1",
            "beats": [{
                "id": "b1",
                "caption": "Try dragging the spring constant to stretch it.",
                "basis": "background", "sources": ["o1"],
                "elements": [{"t": "path", "id": "p1", "d": "M 10 10 L 40 40"}],
                "interaction": {"kind": "drag", "id": "x1", "prompt": "Drag k.",
                                "param": "k", "min": 1.0, "max": 9.0, "step": 1.0,
                                "start": 4.0, "readouts": [{"label": "k", "expr": "k"}]},
            }],
        }
        ctx = lp.build_lesson_context(kind="circle", blocks=[
            {"id": "o1", "text": source, "x": 0.1, "y": 0.2, "w": 0.6, "h": 0.05}])
        out = lq.refine_quick_lesson(lesson, ctx)
        beat = out["beats"][0]
        self.assertNotIn("interaction", beat)
        self.assertEqual(beat["caption"], source)
        self.assertNotIn("Try", beat["caption"])
        self.assertNotIn("statically", beat["caption"])
        self.assertEqual(beat["elements"][0]["id"], "p1")
        chk = lc.validate_lesson(out, source_ids=["o1"])
        self.assertTrue(chk["ok"], chk["errors"])

    def test_strip_skipped_when_param_would_dangle(self):
        """Removing the only declaration of a param another control sets
        would dangle it: the control is kept and the lesson is unchanged."""
        lesson = {
            "v": 2, "subject": "Two controls", "anchor": "o1",
            "beats": [
                {
                    "id": "b1", "caption": "First view.", "basis": "source",
                    "sources": ["o1"],
                    "elements": [{"t": "text", "id": "w1", "text": "Static text.",
                                  "style": "ink"}],
                    "interaction": {"kind": "drag", "id": "x1", "prompt": "Drag.",
                                    "param": "Q", "min": 0.0, "max": 4.0, "step": 1.0,
                                    "start": 2.0,
                                    "readouts": [{"label": "Q", "expr": "Q"}]},
                },
                {
                    "id": "b2", "caption": "Second view.", "basis": "source",
                    "sources": ["o1"],
                    "elements": [{"t": "text", "id": "w2", "text": "Another line.",
                                  "style": "ink"}],
                    "interaction": {"kind": "select", "id": "x2", "prompt": "Choose.",
                                    "options": [{"value": "hi", "label": "Hi",
                                                 "set": {"Q": 4}}]},
                },
            ],
        }
        out = lq.refine_quick_lesson(lesson, self.ctx())
        self.assertEqual(out, lesson)

    def test_partition_controls_never_touched(self):
        """A partition's groups ARE the control: not an interaction, not
        stripped, not rebound."""
        lesson = {
            "v": 2, "subject": "Shared resources", "anchor": "o1",
            "beats": [{
                "id": "b1", "caption": "Twelve items shared into equal groups.",
                "basis": "source", "sources": ["o1"],
                "elements": [{
                    "t": "partition", "id": "a", "items": 12,
                    "itemLabel": "candy", "groupLabel": "bag",
                    "groups": {"param": "g", "start": 3, "choices": [2, 3, 4, 6]},
                    "readouts": [{"label": "per bag", "expr": "12 / g"}],
                }],
            }],
        }
        out = lq.refine_quick_lesson(lesson, self.ctx())
        self.assertEqual(out, lesson)

    def test_invalid_lesson_returned_unchanged(self):
        """Refinement never masks a contract error: a lesson that fails
        validation comes back exactly as it went in."""
        lesson = {
            "v": 2, "subject": "Broken", "anchor": "o1",
            "beats": [{
                "id": "b1", "caption": "A partition plus an extra control.",
                "basis": "source", "sources": ["o1"],
                "elements": [{
                    "t": "partition", "id": "a", "items": 6,
                    "itemLabel": "x", "groupLabel": "y",
                    "groups": {"param": "g", "start": 2, "choices": [2, 3]},
                }],
                "interaction": {"kind": "drag", "id": "x1", "prompt": "Drag.",
                                "param": "Q", "min": 0.0, "max": 4.0, "step": 1.0,
                                "start": 2.0, "readouts": [{"label": "Q", "expr": "Q"}]},
            }],
        }
        self.assertFalse(lc.validate_lesson(lesson, source_ids=["o1"])["ok"])
        out = lq.refine_quick_lesson(lesson, self.ctx())
        self.assertEqual(out, lesson)


class AdversarialControlGatesTest(unittest.TestCase):
    """C2: only a credible right-solute control over a selective membrane
    with a legal integral domain and matching opening count may rebind; the
    rest fail conservative, and partially bound controls are never safe."""

    def ctx(self, text="Osmosis moves water across a semi-permeable membrane toward higher solute concentration."):
        return lp.build_lesson_context(kind="circle", blocks=[
            {"id": "o1", "text": text, "x": 0.1, "y": 0.2, "w": 0.6, "h": 0.05}])

    def species(self, counts=("3", "9")):
        return [
            {"id": "w", "label": "water", "radius": 4.0, "tone": 0, "crosses": True,
             "counts": ["9", "7"], "speed": "1.2"},
            {"id": "s", "label": "solute", "radius": 7.0, "tone": 2, "crosses": False,
             "counts": list(counts), "speed": "0.7"},
        ]

    def drag(self, param="S", **over):
        inter = {"kind": "drag", "id": "x1",
                 "prompt": "Drag the solute count on the right.",
                 "param": param, "min": 0.0, "max": 12.0, "step": 1.0, "start": 9.0,
                 "readouts": [{"label": "solute on right", "expr": param}]}
        inter.update(over)
        return inter

    def lesson(self, inter=None, species=None, caption=None, membrane=None,
               labels=("left", "right"), flux="3"):
        return {
            "v": 2, "subject": "Osmosis across a semi-permeable membrane", "anchor": "o1",
            "beats": [{
                "id": "b1",
                "caption": caption or "Water crosses the membrane toward the side with more solute.",
                "basis": "source", "sources": ["o1"],
                "elements": [{
                    "t": "particles", "id": "pt1",
                    "compartments": [
                        {"id": "left", "label": labels[0], "tone": 0},
                        {"id": "right", "label": labels[1], "tone": 1},
                    ],
                    "membrane": membrane or {"style": "selective", "pores": 4,
                                             "label": "semipermeable"},
                    "species": species if species is not None else self.species(),
                    "flux": {"expr": flux, "label": "net flow"},
                }],
                "interaction": inter if inter is not None else self.drag(),
            }],
        }

    def particles(self, lesson):
        return next(e for e in lesson["beats"][0]["elements"] if e["t"] == "particles")

    def assert_static_strip(self, lesson, out):
        self.assertNotIn("interaction", out["beats"][0])
        before, after = self.particles(lesson), self.particles(out)
        self.assertEqual([s["counts"] for s in after["species"]],
                         [s["counts"] for s in before["species"]])
        self.assertEqual(after["flux"]["expr"], before["flux"]["expr"])
        self.assertEqual(lq.find_unbound_controls(out), [])
        chk = lc.validate_lesson(out, source_ids=["o1"])
        self.assertTrue(chk["ok"], chk["errors"])

    def test_unrelated_temperature_control_not_rebound(self):
        inter = self.drag(param="T", prompt="Drag to change the temperature.",
                          readouts=[{"label": "temperature", "expr": "T"}])
        lesson = self.lesson(inter=inter)
        self.assertEqual([c["interaction"] for c in lq.find_unbound_controls(lesson)], ["x1"])
        out = lq.refine_quick_lesson(lesson, self.ctx())
        self.assert_static_strip(lesson, out)
        self.assertFalse(any(e["t"] == "note" for e in out["beats"][0]["elements"]))

    def test_wrong_membrane_not_rebound(self):
        for membrane in ({"style": "solid", "label": "solid wall"},
                         {"style": "open", "label": "open"},
                         {"style": "selective", "label": "solid impermeable barrier"}):
            with self.subTest(membrane=membrane):
                lesson = self.lesson(membrane=membrane)
                out = lq.refine_quick_lesson(lesson, self.ctx())
                self.assert_static_strip(lesson, out)

    def test_fractional_and_huge_domains_not_rebound(self):
        for over in ({"step": 0.5, "start": 9.0}, {"min": 0.5, "step": 1.0, "start": 9.5},
                     {"max": 1000.0, "step": 1.0}, {"max": 40.0, "step": 1.0}):
            with self.subTest(over=over):
                lesson = self.lesson(inter=self.drag(**over))
                out = lq.refine_quick_lesson(lesson, self.ctx())
                self.assert_static_strip(lesson, out)

    def test_opening_count_must_match_drawn_count(self):
        lesson = self.lesson(inter=self.drag(start=6.0))  # drawing shows 9
        out = lq.refine_quick_lesson(lesson, self.ctx())
        self.assert_static_strip(lesson, out)

    def test_explicit_evidence_not_overwritten(self):
        caption = "The right side holds 10 solute particles and net flow is 6 units per second."
        lesson = self.lesson(caption=caption)
        out = lq.refine_quick_lesson(lesson, self.ctx())
        self.assert_static_strip(lesson, out)
        self.assertEqual(out["beats"][0]["caption"], caption)
        # Explicit numeric evidence in the cited source is also protected.
        src = "Left has 2 solute particles, right has 10; net flow is 6 per second."
        out2 = lq.refine_quick_lesson(self.lesson(), self.ctx(text=src))
        self.assert_static_strip(self.lesson(), out2)

    def test_fixed_direction_caption_not_kept_after_rebind_refusal(self):
        for text in ("Slide the slider: water flows to the right.",
                     "Water flows to the right."):
            with self.subTest(caption=text):
                lesson = self.lesson(caption=text)
                out = lq.refine_quick_lesson(lesson, self.ctx())
                self.assert_static_strip(lesson, out)
                caption = out["beats"][0]["caption"].lower()
                self.assertNotIn("flows", caption)
                self.assertNotIn("right", caption)
                self.assertNotIn("slide", caption)

    def test_partially_bound_constant_flux_repaired(self):
        lesson = self.lesson(species=self.species(("3", "S")), flux="3")
        self.assertEqual([c["interaction"] for c in lq.find_unbound_controls(lesson)], ["x1"])
        before = copy.deepcopy(lesson)
        out = lq.refine_quick_lesson(lesson, self.ctx())
        self.assertEqual(lesson, before)  # pure
        pt = self.particles(out)
        self.assertEqual(pt["flux"]["expr"], "(S > 3) - (S < 3)")
        self.assertEqual([c["label"] for c in pt["compartments"]],
                         ["left compartment", "right compartment"])
        self.assertEqual(next(s for s in pt["species"] if not s["crosses"])["counts"], ["3", "S"])
        self.assertEqual(lq.find_unbound_controls(out), [])

    def test_partially_bound_stale_opposite_labels_repaired(self):
        lesson = self.lesson(species=self.species(("3", "S")),
                             labels=("low solute", "high solute"),
                             flux="(S > 3) - (S < 3)")
        self.assertEqual([c["interaction"] for c in lq.find_unbound_controls(lesson)], ["x1"])
        out = lq.refine_quick_lesson(lesson, self.ctx())
        pt = self.particles(out)
        self.assertEqual([c["label"] for c in pt["compartments"]],
                         ["left compartment", "right compartment"])
        self.assertEqual(lq.find_unbound_controls(out), [])
        self.assertNotIn("low solute", json.dumps(out["beats"][0]))

    def test_partially_bound_rate_readout_repaired(self):
        inter = self.drag(readouts=[{"label": "net water flow to right",
                                     "expr": "max(S - 3, 0)"}])
        lesson = self.lesson(inter=inter, species=self.species(("3", "S")),
                             flux="(S > 3) - (S < 3)")
        self.assertEqual([c["interaction"] for c in lq.find_unbound_controls(lesson)], ["x1"])
        out = lq.refine_quick_lesson(lesson, self.ctx())
        labels = " ".join(r["label"] for r in out["beats"][0]["interaction"]["readouts"])
        self.assertNotIn("flow", labels.lower())
        self.assertEqual(lq.find_unbound_controls(out), [])

    def test_partially_bound_unfixable_frozen_then_stripped(self):
        lesson = self.lesson(species=self.species(("3", "S")),
                             membrane={"style": "solid", "label": "solid wall"},
                             labels=("low solute", "high solute"), flux="3")
        self.assertEqual([c["interaction"] for c in lq.find_unbound_controls(lesson)], ["x1"])
        out = lq.refine_quick_lesson(lesson, self.ctx())
        self.assertNotIn("interaction", out["beats"][0])
        pt = self.particles(out)
        solute = next(s for s in pt["species"] if not s["crosses"])
        self.assertEqual(eval_with(solute["counts"][1], {}), 9.0)  # frozen at opening
        self.assertEqual(lq.find_unbound_controls(out), [])
        chk = lc.validate_lesson(out, source_ids=["o1"])
        self.assertTrue(chk["ok"], chk["errors"])


class HealthyExampleInterferenceTest(unittest.TestCase):
    """Refine must not disturb healthy curated and generated lessons."""

    def iter_lessons(self):
        for path in sorted(LESSON_FIXTURES.glob("*.json")):
            doc = json.loads(path.read_text())
            if "cases" in doc and isinstance(doc["cases"][0].get("lesson"), dict):
                for case in doc["cases"]:
                    yield "%s:%s" % (path.name, case["name"]), case["lesson"], doc
            elif isinstance(doc.get("input"), dict):
                yield path.name, doc["input"], doc
        for path in sorted(FLAGSHIP.glob("*.json")):
            doc = json.loads(path.read_text())
            if isinstance(doc.get("input"), dict):
                yield path.name, doc["input"], doc
        for name in ("live_volcano", "live_globe", "live_wave"):
            doc = json.loads((SHOWCASE / ("%s.json" % name)).read_text())
            yield name, doc["input"], doc

    def ctx_for(self, doc, name):
        if name.startswith("live_"):
            return live_ctx(doc)
        sources = doc.get("sources") or []
        if not sources:
            return None
        if doc.get("verified_crop"):
            return lp.build_lesson_context(
                kind="circle",
                selection={"crop": {"x": 0.1, "y": 0.2, "w": 0.6, "h": 0.05},
                           "ocr_blocks": sources, "verified": True})
        return lp.build_lesson_context(kind="circle", blocks=sources)

    def test_valid_lessons_stay_valid_and_invalid_unchanged(self):
        checked = 0
        for name, lesson, doc in self.iter_lessons():
            with self.subTest(lesson=name):
                checked += 1
                sid = doc.get("source_ids") if name.startswith("live_") \
                    else doc.get("source_ids")
                if name.startswith("live_"):
                    sid = [s["id"] for s in doc["sources"]]
                vcrop = bool(doc.get("verified_crop"))
                before = lc.validate_lesson(lesson, source_ids=sid, verified_crop=vcrop)
                out = lq.refine_quick_lesson(lesson, self.ctx_for(doc, name))
                after = lc.validate_lesson(out, source_ids=sid, verified_crop=vcrop)
                if before["ok"]:
                    self.assertTrue(after["ok"], after["errors"][:3])
                else:
                    self.assertEqual(out, lesson)
                # Nothing unbound -> nothing changed (identity invariant).
                if not lq.find_unbound_controls(lesson):
                    self.assertEqual(out, lesson)
        self.assertGreater(checked, 80)

    def test_curated_osmosis_flagship_untouched(self):
        """The hand-authored osmosis fixture has a bound control and honest
        schematic: it must pass through byte for byte."""
        doc = json.loads((FLAGSHIP / "biology_osmosis_particles.json").read_text())
        ctx = lp.build_lesson_context(
            kind="circle",
            selection={"crop": {"x": 0.22, "y": 0.3, "w": 0.56, "h": 0.08},
                       "ocr_blocks": doc["sources"], "verified": True})
        out = lq.refine_quick_lesson(doc["input"], ctx)
        self.assertEqual(out, doc["input"])
        self.assertEqual(lq.find_unbound_controls(doc["input"]), [])
        # Its own control still drives the drawing.
        beat = out["beats"][0]
        particles = next(e for e in beat["elements"] if e["t"] == "particles")
        solute = next(sp for sp in particles["species"] if not sp["crosses"])
        self.assertEqual(solute["counts"], ["0", "solute"])
        self.assertEqual(eval_with(solute["counts"][1], {"solute": 8}), 8.0)

    def test_live_volcano_unbound_control_statically_repaired(self):
        """The saved volcano output has the same disease on its pressure
        beat: the readout-only drag is removed, the claim is kept."""
        doc = json.loads((SHOWCASE / "live_volcano.json").read_text())
        ctx = live_ctx(doc)
        self.assertEqual([c["interaction"] for c in lq.find_unbound_controls(doc["input"])],
                         ["x1"])
        out = lq.refine_quick_lesson(doc["input"], ctx)
        chk = lc.validate_lesson(out, source_ids=lp.source_ids(ctx), verified_crop=True)
        self.assertTrue(chk["ok"], chk["errors"])
        b3 = next(b for b in out["beats"] if b["id"] == "b3")
        self.assertNotIn("interaction", b3)
        self.assertTrue(b3["elements"])          # informative visual preserved
        self.assertNotIn("Drag", b3["caption"])  # no dangling instruction
        self.assertEqual(lq.find_unbound_controls(out), [])

    def test_live_wave_bound_control_untouched(self):
        doc = json.loads((SHOWCASE / "live_wave.json").read_text())
        ctx = live_ctx(doc)
        self.assertEqual(lq.find_unbound_controls(doc["input"]), [])
        out = lq.refine_quick_lesson(doc["input"], ctx)
        self.assertEqual(out, doc["input"])


if __name__ == "__main__":
    unittest.main()
