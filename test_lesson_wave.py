"""Independent tests for lesson_wave (Hypothesis F2). Offline only: expected
curves/amplitudes come from plain math, not the module's formulas. Run:
    python3 -m unittest -q test_lesson_wave
"""
import json
import math
import os
import subprocess
import unittest

import lesson_contract as lc
import lesson_planner as lp
import lesson_wave

ROOT = os.path.dirname(os.path.abspath(__file__))
CASES = [(1.0, 1.0, 0.0, 1.0), (1.0, 1.0, 0.5, 1.0), (1.0, 0.5, 0.5, 1.0),
         (1.5, 1.0, 0.25, 1.0), (2.3, 1.7, 0.37, 0.7), (0.35, 0.35, 0.618, 1.3),
         (0.123456789, 0.987654321, 0.3, 0.7)]
PHASES = (0.0, 0.05, 0.125, 0.25, 0.333, 0.5, 0.618, 0.75, 0.9, 1.0)
XS = (0.0, 0.017, 0.125, 0.211, 0.25, 0.347, 0.5, 0.663, 0.731, 0.75, 0.87, 0.989, 1.0)


def build(*a, **k): return lesson_wave.build_wave_superposition_lesson(*a, **k)
beat_of = lambda l: l["beats"][0]
plots_of = lambda l: [e for e in beat_of(l)["elements"] if e["t"] == "plot"]
curve = lambda l, pid, i=0: next(p for p in plots_of(l) if p["id"] == pid)["curves"][i]


def ev(expr, params, values):
    res = lc.compile_expr(expr, set(params))
    if not res["ok"]:
        raise AssertionError("contract rejected %r: %s" % (expr, res["errors"]))
    return lc.eval_expr(res["ast"], values)


def truth_wave(a, c, x, p=0.0): return a * math.sin(2.0 * math.pi * (c * x + p))
def truth_amp(a1, a2, p): return math.sqrt(a1*a1 + a2*a2 + 2.0*a1*a2*math.cos(2.0*math.pi*p))
def readout_amp(l, p): return ev(beat_of(l)["interaction"]["readouts"][0]["expr"], {"phase"}, {"phase": p})


def texts(lesson):
    beat = beat_of(lesson)
    return ([beat["caption"], lesson["subject"]]
            + [e["text"] for e in beat["elements"] if e["t"] == "note"]
            + [c["text"] for c in lesson["claims"]])


class ContractAndStructureTest(unittest.TestCase):
    def test_valid_complete_for_many_parameters(self):
        for a1, a2, phase, cycles in CASES:
            with self.subTest(case=(a1, a2, phase, cycles)):
                lesson = build(a1, a2, phase, cycles, source_ids=["o1"])
                res = lc.validate_lesson(lesson, source_ids=["o1"], verified_crop=False)
                self.assertTrue(res["ok"], res["errors"])
                self.assertTrue(res["complete"])
                beat = beat_of(lesson)
                self.assertEqual(len(lesson["beats"]), 1)
                self.assertEqual(beat["interaction"]["start"], phase)
                self.assertEqual(beat["interaction"]["param"], "phase")
                self.assertTrue(lp._interaction_bound_to_elements(
                    beat["interaction"], beat["elements"]))
                self.assertTrue(lp._beat_control_legal(beat))
                self.assertTrue(lp.beat_is_complete_relationship(beat))
    def test_both_plots_share_axes_and_have_distinct_labels(self):
        for a1, a2, phase, cycles in CASES:
            with self.subTest(case=(a1, a2, phase, cycles)):
                plots = plots_of(build(a1, a2, phase, cycles))
                self.assertEqual([p["id"] for p in plots], ["w_in", "w_sum"])
                for plot in plots:
                    self.assertNotIn("when", plot)
                    self.assertGreaterEqual(plot["y"]["max"], a1 + a2)
                    self.assertLessEqual(plot["y"]["min"], -(a1 + a2))
                self.assertEqual(plots[0]["x"], plots[1]["x"])
                self.assertEqual(plots[0]["y"]["min"], plots[1]["y"]["min"])
                self.assertEqual(plots[0]["y"]["max"], plots[1]["y"]["max"])
                labels = [c["label"] for p in plots for c in p["curves"]]
                self.assertEqual(len(labels), 3)
                self.assertEqual(len(set(labels)), 3)
                self.assertEqual([c.get("style") for c in plots[0]["curves"]],
                                 [None, "dashed"])
    def test_autodetection_is_gone(self):
        self.assertFalse(hasattr(lesson_wave, "detect_wave_spec"))
        self.assertFalse(hasattr(lesson_wave, "build_wave_lesson"))
    def test_experiment_call_style_and_anchor(self):
        lesson = build(1.0, 0.5, 0.5, source_ids=["o1", "o2"], verified_crop=True)
        self.assertEqual((lesson["anchor"], beat_of(lesson)["basis"]),
                         ("selection", "illustration"))
        res = lc.validate_lesson(lesson, source_ids=["o1", "o2"], verified_crop=True)
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(build(1.0, 1.0, 0.0, source_ids=["o1"])["anchor"], "o1")
        self.assertEqual(beat_of(build(1.0, 1.0, 0.0))["basis"], "illustration")


class ExactMathTest(unittest.TestCase):
    def test_curves_match_independent_math_off_grid(self):
        for a1, a2, _phase, cycles in CASES:
            lesson = build(a1, a2, 0.0, cycles)
            for phase in PHASES:
                for x in XS:
                    msg = "a=%s,%s cycles=%s phase=%s x=%s" % (a1, a2, cycles, phase, x)
                    w1, w2, sm = [ev(curve(lesson, pid, i)["expr"], {"x", "phase"},
                                       {"x": x, "phase": phase})
                                  for pid, i in (("w_in", 0), ("w_in", 1), ("w_sum", 0))]
                    t1, t2 = truth_wave(a1, cycles, x), truth_wave(a2, cycles, x, phase)
                    self.assertAlmostEqual(w1, t1, places=9, msg=msg)
                    self.assertAlmostEqual(w2, t2, places=9, msg=msg)
                    self.assertAlmostEqual(sm, t1 + t2, places=9, msg=msg)
    def test_readout_matches_independent_amplitude(self):
        for a1, a2, _phase, cycles in CASES:
            lesson = build(a1, a2, 0.0, cycles)
            for phase in PHASES:
                self.assertAlmostEqual(readout_amp(lesson, phase),
                                       truth_amp(a1, a2, phase), places=8,
                                       msg="a=%s,%s phase=%s" % (a1, a2, phase))
    def test_equal_half_turn_is_flat_while_inputs_oscillate(self):
        for a in (1.0, 0.35, 2.5):
            lesson = build(a, a, 0.5)
            sum_expr = curve(lesson, "w_sum")["expr"]
            for x in XS:
                self.assertLess(abs(ev(sum_expr, {"x", "phase"},
                                       {"x": x, "phase": 0.5})), 1e-12)
            self.assertLess(readout_amp(lesson, 0.5), 1e-12)
            peaks = [abs(ev(curve(lesson, "w_in", i)["expr"], {"x", "phase"},
                             {"x": 0.25, "phase": 0.5})) for i in (0, 1)]
            self.assertAlmostEqual(peaks[0], a, places=9)
            self.assertAlmostEqual(peaks[1], a, places=9)
            self.assertIn("zero", beat_of(lesson)["caption"].lower())
    def test_unequal_half_turn_crosses_zero_but_never_flat(self):
        lesson = build(1.0, 0.5, 0.5)
        sum_expr = curve(lesson, "w_sum")["expr"]
        vals = [ev(sum_expr, {"x", "phase"}, {"x": x, "phase": 0.5}) for x in XS]
        self.assertAlmostEqual(max(vals), 0.5, places=6)
        self.assertAlmostEqual(min(vals), -0.5, places=6)
        self.assertAlmostEqual(readout_amp(lesson, 0.5), 0.5, places=9)
        joined = " ".join(texts(lesson)).lower()
        self.assertNotIn("never reaches zero", joined)
        self.assertIn("crosses zero", joined)
    def test_captions_truthful_at_every_phase(self):
        for a1, a2 in ((1.0, 1.0), (1.0, 0.5), (2.3, 1.7)):
            lesson = build(a1, a2, 0.0)
            beat = beat_of(lesson)
            self.assertNotIn("flat line", beat["caption"].lower())
            self.assertNotIn("never", beat["caption"].lower())
            self.assertIn("half a turn", beat["caption"])
            self.assertLessEqual(len(beat["caption"]), 120)
            self.assertTrue(lp._beat_labels_illustration(beat))

    def test_half_turn_always_cancels_across_cycle_counts(self):
        for cycles in (0.1, 0.7, 1, 1.3, 2, 4):
            lesson = build(1, 1, 0.5, cycles)
            for x in XS:
                self.assertAlmostEqual(ev(curve(lesson, "w_sum")["expr"], {"x", "phase"},
                                          {"x": x, "phase": 0.5}), 0.0, places=12)
            self.assertAlmostEqual(readout_amp(lesson, 0.5), 0.0, places=12)

    def test_start_and_cancellation_are_on_the_slider_grid(self):
        for p in (0.37, 0.618, 0.125, 0.5, 0.000001):
            ctrl = beat_of(build(phase=p))["interaction"]
            for target in (ctrl["start"], 0.5, 1.0):
                steps = target / ctrl["step"]
                self.assertAlmostEqual(steps, round(steps), places=8)
        with self.assertRaises(ValueError):
            build(phase=0.1234567)

    def test_arbitrary_initial_values_not_rounded(self):
        a1, a2, phase, cycles = 0.123456789, 0.987654321, 0.37, 0.7
        lesson = build(a1, a2, phase, cycles)
        self.assertEqual(beat_of(lesson)["interaction"]["start"], 0.37)
        for x in (0.0, 0.137, 0.5, 0.911):
            got = ev(curve(lesson, "w_sum")["expr"], {"x", "phase"},
                     {"x": x, "phase": phase})
            want = truth_wave(a1, cycles, x) + truth_wave(a2, cycles, x, phase)
            self.assertAlmostEqual(got, want, places=12)
        self.assertAlmostEqual(readout_amp(lesson, phase),
                               truth_amp(a1, a2, phase), places=12)
        self.assertIn("0.123456789", curve(lesson, "w_in", 0)["expr"])
        self.assertIn("0.987654321", curve(lesson, "w_in", 1)["expr"])
    def test_near_equal_amplitudes_have_no_cancellation_artifact(self):
        a1, a2 = 1.0, 1.0 + 1e-9
        lesson = build(a1, a2, 0.5)
        self.assertAlmostEqual(readout_amp(lesson, 0.5), a2 - a1, places=14)
        self.assertGreater(readout_amp(lesson, 0.5), 0.0)
    def test_rejects_unsupported_ranges_and_values(self):
        for kw in ({"a1": 0.0}, {"a1": -1.0}, {"a1": 5.0001}, {"a2": 0.0}, {"a2": 6.0},
                   {"phase": -0.01}, {"phase": 1.01}, {"cycles": 0.05}, {"cycles": 4.5},
                   {"a1": float("nan")}, {"a2": float("inf")}, {"phase": float("nan")},
                   {"cycles": float("-inf")}, {"a1": True}, {"a2": "1"}, {"phase": None}):
            with self.subTest(kwargs=kw):
                self.assertRaises(ValueError, build, **kw)


NODE_SCRIPT = r"""
const contract = require(process.argv[1] + "/lesson_contract.js");
const p = JSON.parse(require("fs").readFileSync(0, "utf8"));
const xs = [0, 0.137, 0.333, 0.5, 0.731, 0.989], phases = [0, 0.125, 0.37, 0.5, 0.875, 1];
const out = {curves: [], readout: [], validate: null};
for (const expr of p.curves) {
  const r = contract.compileExpr(expr, {x: true, phase: true});
  const v = [];
  if (r.ok) for (const ph of phases) for (const x of xs)
    v.push(contract.evalExpr(r.ast, {x: x, phase: ph}));
  out.curves.push(r.ok ? v : null);
}
const rr = contract.compileExpr(p.readout, {phase: true});
out.readout = phases.map(ph => contract.evalExpr(rr.ast, {phase: ph}));
const res = contract.validateLesson(p.lesson, p.ids, false);
out.validate = {ok: res.ok, errors: res.errors};
console.log(JSON.stringify(out));
"""


class JsParityTest(unittest.TestCase):
    def test_js_and_python_agree(self):
        lesson = build(1.3, 0.8, 0.37, 0.7, source_ids=["o1"])
        exprs = [c["expr"] for p in plots_of(lesson) for c in p["curves"]]
        payload = {"curves": exprs, "lesson": lesson, "ids": ["o1"],
                   "readout": beat_of(lesson)["interaction"]["readouts"][0]["expr"]}
        try:
            proc = subprocess.run(["node", "-e", NODE_SCRIPT, ROOT], input=json.dumps(payload),
                                  capture_output=True, text=True, timeout=30)
        except (FileNotFoundError, OSError):
            self.skipTest("node not available")
        self.assertEqual(proc.returncode, 0, proc.stderr[:500])
        got = json.loads(proc.stdout)
        self.assertTrue(got["validate"]["ok"], got["validate"]["errors"])
        xs, phases = [0, 0.137, 0.333, 0.5, 0.731, 0.989], [0, 0.125, 0.37, 0.5, 0.875, 1]
        for expr, vals in zip(exprs, got["curves"]):
            self.assertIsNotNone(vals, expr)
            want = [ev(expr, {"x", "phase"}, {"x": x, "phase": ph})
                    for ph in phases for x in xs]
            for a, b in zip(vals, want):
                self.assertAlmostEqual(a, b, places=9)
        for ph, val in zip(phases, got["readout"]):
            self.assertAlmostEqual(val, readout_amp(lesson, ph), places=9)


if __name__ == "__main__":
    unittest.main()
