"""Offline tests for the production compact Quick Explain brief writer & compiler.

Covers Python/JS contract parity for all 11 forms, Iris/handoff reader tasks,
strict integrity guards (no silent graph truncation, no mismatched time-window
aggregation, no duplicate contrast roles, no invented quotes, cutaway/pressure
abstention, reversible osmosis), safe downgrade without retries, crop privacy,
loopback HTTP/SSE negotiation, zero image jobs, and replay of all 40 frozen
experiments/quick_brief/{brief-a,brief-b}.json outputs.

Run: python3 -m unittest -q test_lesson_quick_brief
"""
import copy
import http.client
import json
import os
import subprocess
import threading
import unittest
from pathlib import Path
from unittest import mock

import image_gen
import lesson_contract as lc
import lesson_planner as lp
import lesson_quick_brief as qb
import lesson_quick_checks as lq
import server

ROOT = Path(__file__).resolve().parent
EXP_BRIEF = ROOT / "experiments" / "quick_brief"
FLAGSHIP = ROOT / "fixtures" / "canvas" / "lesson" / "flagship"
CROP_RECT = {"x": 0.12, "y": 0.25, "w": 0.62, "h": 0.14}
CROP_IMAGE = "data:image/jpeg;base64,ZmFrZQ=="

NODE_SCRIPT = r"""
const contract = require(process.argv[1] + "/lesson_contract.js");
const fs = require("fs");
const payload = JSON.parse(fs.readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(
  contract.validateLesson(payload.lesson, payload.sourceIds, payload.verified)
));
"""


def _ctx(text, question="", block_id="s1", verified=True, flags=None,
         crop_image="", blocks=None, followup=False, prior=None):
    if blocks is None:
        blocks = [{"id": block_id, "text": text, "x": 0.14, "y": 0.27, "w": 0.56, "h": 0.05}]
    fl = {"quick_explain": True, "quick_writer": "brief"}
    if flags:
        fl.update(flags)
    return lp.build_lesson_context(
        kind="circle",
        question=question,
        blocks=blocks,
        selection={
            "crop": dict(CROP_RECT),
            "ocr_blocks": [dict(b) for b in blocks],
            "verified": verified,
            "prompt": "",
        },
        flags=fl,
        crop_image=crop_image,
        followup=followup,
        prior=prior,
    )


def _node_validate(lesson, source_ids, verified):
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


def _eval_expr(expr, env):
    res = lc.compile_expr(expr, set(env))
    if not res["ok"]:
        raise AssertionError("bad expr %r: %s" % (expr, res["errors"]))
    return lc.eval_expr_safe(res["ast"], env)


class FakeBriefClient:
    def __init__(self, text, chunk=9, exc=None):
        self.text = text
        self.chunk = chunk
        self.exc = exc
        self.calls = 0
        self.messages = None
        self.last_usage = {
            "prompt_tokens": 90,
            "completion_tokens": 48,
            "total_tokens": 138,
            "model": "fake-brief",
        }

    def stream_json(self, messages, on_delta):
        self.calls += 1
        self.messages = messages
        if self.exc is not None:
            raise self.exc
        for i in range(0, len(self.text), self.chunk):
            on_delta(self.text[i:i + self.chunk])
        return self.text


class AllFormsParityTest(unittest.TestCase):
    def setUp(self):
        self.cases = {
            "plain": (
                {"say": "An allele is one variant form of a gene.", "basis": "source", "show": ["plain"]},
                _ctx("An allele is a variant form of a single gene."),
            ),
            "ask": (
                {"say": "Which part of the release is stuck? The memo omits the owners.", "basis": "background", "show": ["ask"]},
                _ctx("Since the reorg, the release train leaves every second Tuesday."),
            ),
            "order": (
                {"say": "The tea cools rapidly at first, then settles at 55°C.", "basis": "source", "show": ["order", "95°C at 3:00", "78°C at 3:10", "61°C at 3:30", "55°C at 4:00"]},
                _ctx("At 3:00 tea read 95°C, ten minutes later 78°, by 3:30 61°, and by 4:00 55°C."),
            ),
            "contrast": (
                {"say": "The audience hears the aside while the other character does not.", "basis": "source", "show": [
                    "contrast",
                    ["Audience (groundlings)", "Hears the secret plan spoken aloud to them."],
                    ["Other character", "Cannot hear the aside on stage."],
                    "speaks a secret plan directly to the groundlings",
                ]},
                _ctx("An actor speaks a secret plan directly to the groundlings while the other character cannot hear it."),
            ),
            "shift": (
                {"say": "Compact brief splits meaning from geometry, cutting output tokens 74%.", "basis": "source", "show": [
                    "shift",
                    ["Before: direct", "Model streams JSON", "Raw SVG coords"],
                    ["Now: brief", "Model brief", "Local compile", "Quick checks"],
                    ["Output tokens", "tok", 2338, 610],
                ]},
                _ctx("Before, direct streaming used 2338 output tokens. Now, compact brief splits meaning from geometry using 610 output tokens."),
            ),
            "bars": (
                {"say": "Bergen receives five times the annual rain of Kirkenes.", "basis": "source", "show": [
                    "bars", "mm/yr", ["Bergen", 2250], ["Trondheim", 1400], ["Kirkenes", 450]
                ]},
                _ctx("Annual precipitation (mm): Bergen 2250, Trondheim 1400, Kirkenes 450."),
            ),
            "link": (
                {"say": "Line A connects Station 1 to Station 2 and Station 3.", "basis": "source", "show": [
                    "link", ["Station 1", "Station 2"], ["Station 2", "Station 3"]
                ]},
                _ctx("Route: Station 1 → Station 2 → Station 3."),
            ),
            "equation": (
                {"say": "Power multiplied by time equals energy used.", "basis": "source", "show": [
                    "equation", "2000 W × 3 h = 6 kWh"
                ]},
                _ctx("Heater 2000 W × 3 h = 6 kWh."),
            ),
            "split": (
                {"say": "Each KV head serves four of the eight query heads.", "basis": "source", "show": [
                    "split", 8, "query heads", 2, "KV heads"
                ]},
                _ctx("Eight query heads share two key/value heads evenly.", "How many query heads per KV head?"),
            ),
            "waves": (
                {"say": "Half a turn apart, equal waves cancel at every point.", "basis": "source", "show": [
                    "waves", 1, 1, 0.5
                ]},
                _ctx("Two equal sine waves travel together, half a period apart.", "What happens to their sum?"),
            ),
            "cutaway": (
                {"say": "The central conduit carries magma from chamber to crater.", "basis": "source", "show": [
                    "cutaway", "conduit"
                ]},
                _ctx("The central conduit of a volcano connects the magma chamber to the crater.", "What is a conduit?"),
            ),
            "osmosis": (
                {"say": "Example: with 2 solute left and 10 right, net water moves right.", "basis": "source", "show": [
                    "osmosis", 2, 10
                ]},
                _ctx("Osmosis moves water across a semipermeable membrane toward higher solute concentration."),
            ),
            "fraction": (
                {"say": "Rae ate more: 1/3 is 4/12 and 1/4 is 3/12.", "basis": "source", "show": [
                    "fraction", ["Rae", 1, 3], ["Ali", 1, 4], "pizza"
                ]},
                _ctx("Rae ate 1/3 of a pizza and Ali ate 1/4 of an identical pizza.", "Who ate more?"),
            ),
            "displacement": (
                {"say": "Walking 3 east and 4 north covers 7 blocks, 5 blocks straight-line.", "basis": "source", "show": [
                    "displacement", 3, "east", 4, "north", "blocks"
                ]},
                _ctx("Walk 3 blocks east and 4 blocks north.", "How far from the start?"),
            ),
            "alignment": (
                {"say": "Earth sits between the Sun and Moon during a lunar eclipse.", "basis": "source", "show": [
                    "alignment", "lunar_eclipse"
                ]},
                _ctx("During a lunar eclipse the Moon enters Earth's shadow.", "Show the alignment."),
            ),
            "wave_amp": (
                {"say": "Wave A has twice the amplitude of wave B at the same frequency.", "basis": "source", "show": [
                    "wave_amp", 2, "wave A", "wave B"
                ]},
                _ctx("Two waves share the same frequency. Wave A has twice the amplitude of wave B."),
            ),
            "threshold": (
                {"say": "Crouch cancel holds up to 42% damage, then breaks above 42%.", "basis": "source", "show": [
                    "threshold", "Damage", "%", 0, 42, 100, "CC holds", "CC breaks"
                ]},
                _ctx("Crouch canceling prevents knockdown up to 42% damage and breaks above 42%."),
            ),
            "scene": (
                {"say": "The flying buttress redirects outward vault thrust down into the pier.", "basis": "source", "show": [
                    "scene",
                    ["box", "wall", 1.5, 1.0, 1.2, 4.0, "Wall", 0, "solid"],
                    ["box", "pier", 7.0, 2.0, 1.5, 3.0, "Pier", 2, "solid"],
                    ["poly", "arch", [[2.7, 2.0], [7.0, 2.6]], "Buttress", 1, "solid"],
                    ["arrow", "wall.right", "pier.left", "Thrust", 3, "solid"],
                ]},
                _ctx("A flying buttress catches outward thrust and carries it down into an outer pier."),
            ),
        }

    def test_all_eleven_forms_compile_and_match_js_contract(self):
        self.assertEqual(set(self.cases.keys()), set(qb.FORMS))
        for form, (rec, ctx) in self.cases.items():
            with self.subTest(form=form):
                lesson = qb.compile_brief(copy.deepcopy(rec), ctx)
                self.assertEqual(lesson["v"], 2)
                self.assertEqual(len(lesson["beats"]), 1)
                self.assertEqual(lq.find_unbound_controls(lesson), [])
                py_chk = lc.validate_lesson(
                    lesson, source_ids=lp.source_ids(ctx), verified_crop=lp.verified_crop(ctx)
                )
                self.assertTrue(py_chk["ok"], py_chk["errors"])
                js_chk = _node_validate(lesson, lp.source_ids(ctx), lp.verified_crop(ctx))
                self.assertTrue(js_chk["ok"], js_chk["errors"])
                # The user-visible caption must ALWAYS contain the model's say sentence.
                self.assertEqual(lesson["beats"][0]["caption"], rec["say"])

    def test_ask_has_no_claims_and_plain_has_provenance_note(self):
        ask_lesson = qb.compile_brief(*self.cases["ask"])
        self.assertNotIn("claims", ask_lesson)
        self.assertEqual(ask_lesson["beats"][0]["elements"][0]["t"], "note")
        plain_lesson = qb.compile_brief(*self.cases["plain"])
        self.assertEqual(len(plain_lesson["claims"]), 1)
        self.assertEqual(plain_lesson["beats"][0]["elements"][0]["t"], "note")


class ReaderTaskIntegrityTest(unittest.TestCase):
    def test_osmosis_four_states_and_non_selective_decline(self):
        ctx = _ctx("Osmosis moves water across a selective membrane toward more solute.")
        lesson = qb.compile_brief({"say": "Water shifts toward more solute.", "basis": "source", "show": ["osmosis", 2, 10]}, ctx)
        beat = lesson["beats"][0]
        pt = beat["elements"][0]
        self.assertEqual(pt["t"], "particles")
        self.assertEqual([c["label"] for c in pt["compartments"]], ["left compartment", "right compartment"])
        solute = next(s for s in pt["species"] if not s["crosses"])
        self.assertEqual(solute["counts"], ["2", "S"])
        expected = [(10, 1.0), (2, 0.0), (0, -1.0), (10, 1.0)]
        for s_val, exp_dir in expected:
            self.assertEqual(_eval_expr(solute["counts"][1], {"S": s_val}), float(s_val))
            self.assertEqual(_eval_expr(pt["flux"]["expr"], {"S": s_val}), exp_dir)
        labels = " ".join(r["label"].lower() for r in beat["interaction"]["readouts"])
        self.assertNotIn("flow", labels)
        self.assertNotIn("rate", labels)

        blocked_ctx = _ctx("An impermeable membrane blocks both water and solute.")
        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief({"say": "Nothing crosses an impermeable membrane.", "basis": "source", "show": ["osmosis", 2, 10]}, blocked_ctx)
        self.assertEqual(cm.exception.code, "osmosis_declined")
        downgraded, meta = qb.compile_brief_or_downgrade(
            {"say": "Nothing crosses an impermeable membrane.", "basis": "source", "show": ["osmosis", 2, 10]},
            blocked_ctx,
        )
        self.assertTrue(meta["downgraded"])
        self.assertEqual(meta["reason"], "osmosis_declined")
        self.assertEqual(downgraded["beats"][0]["caption"], "Nothing crosses an impermeable membrane.")
        self.assertEqual(downgraded["beats"][0]["elements"][0]["t"], "note")

    def test_waves_equal_and_unequal_preserve_say_and_phase(self):
        ctx = _ctx("Two sine waves of equal frequency interfere with a half-turn phase shift.")
        say_eq = "Equal waves half a turn apart cancel completely."
        eq_lesson = qb.compile_brief({"say": say_eq, "basis": "source", "show": ["waves", 1, 1, 0.5]}, ctx)
        self.assertEqual(eq_lesson["beats"][0]["caption"], say_eq)
        self.assertNotIn("expandable", eq_lesson)
        self.assertNotIn("terms", eq_lesson["beats"][0])
        amp_expr = eq_lesson["beats"][0]["interaction"]["readouts"][0]["expr"]
        self.assertAlmostEqual(_eval_expr(amp_expr, {"phase": 0.5}), 0.0, places=6)
        self.assertTrue(any(e["t"] == "note" and "Schematic" in e["text"] for e in eq_lesson["beats"][0]["elements"]))

        say_un = "Amplitudes 1 and 0.5 half a turn apart leave amplitude 0.5."
        un_lesson = qb.compile_brief({"say": say_un, "basis": "source", "show": ["waves", 1, 0.5, 0.5, 2]}, ctx)
        self.assertEqual(un_lesson["beats"][0]["caption"], say_un)
        amp_expr2 = un_lesson["beats"][0]["interaction"]["readouts"][0]["expr"]
        self.assertAlmostEqual(_eval_expr(amp_expr2, {"phase": 0.5}), 0.5, places=6)

    def test_cutaway_accepts_conduit_and_declines_pressure(self):
        ctx = _ctx("The central conduit of a volcano connects the magma chamber to the crater.", "What is a conduit?")
        say = "The central conduit links the magma chamber to the summit crater."
        lesson = qb.compile_brief({"say": say, "basis": "source", "show": ["cutaway", "conduit"]}, ctx)
        self.assertEqual(lesson["beats"][0]["caption"], say)
        self.assertEqual(lesson["beats"][0]["elements"][0]["t"], "artwork")
        self.assertTrue(any(e["t"] == "note" and "Schematic cutaway" in e["text"] for e in lesson["beats"][0]["elements"]))

        p_ctx = _ctx("The central conduit of a volcano connects the magma chamber to the crater.", "How does rising gas pressure trigger an eruption?")
        rec = {"say": "Rising pressure forces magma upward; the cutaway alone omits pressure data.", "basis": "background", "show": ["cutaway", "conduit"]}
        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief(rec, p_ctx)
        self.assertEqual(cm.exception.code, "cutaway_declined")
        down, meta = qb.compile_brief_or_downgrade(rec, p_ctx)
        self.assertTrue(meta["downgraded"])
        self.assertEqual(meta["reason"], "cutaway_declined")
        self.assertEqual(down["beats"][0]["elements"][0]["t"], "note")
        self.assertEqual(down["beats"][0]["caption"], rec["say"])

    def test_contrast_rejects_duplicate_roles_strips_invented_quote_and_hides_neutral_pills(self):
        ctx = _ctx("In an aside, the actor speaks a secret plan directly to the groundlings while the other character cannot hear it.")
        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief({"say": "Two audiences hear different things.", "basis": "source", "show": [
                "contrast", ["Actor A", "Speaks aloud."], ["actor a", "Cannot hear it."]
            ]}, ctx)
        self.assertEqual(cm.exception.code, "duplicate_roles")

        # Invented quote is stripped; listener roles stay distinct.
        lesson = qb.compile_brief({"say": "The audience hears the plan; the other character does not.", "basis": "source", "show": [
            "contrast",
            ["Audience", "Hears the secret plan."],
            ["Other character", "Cannot hear the aside."],
            "Oh, how I deceive him!",
        ]}, ctx)
        panels = lesson["beats"][0]["elements"][0]["panels"]
        self.assertEqual(panels[0]["status"], "known")
        self.assertEqual(panels[1]["status"], "hidden")
        self.assertNotIn("quote", panels[0])
        self.assertNotIn("quote", panels[1])

        # Neutral contrast omits cryptic "known" pills.
        hist_ctx = _ctx("One memoir blames a lantern while the inquest blames a boiler seam.")
        neutral = qb.compile_brief({"say": "Two accounts cite different causes for the fire.", "basis": "source", "show": [
            "contrast",
            ["Alderman's memoir", "Blames a dropped lantern."],
            ["Coroner's inquest", "Points to a boiler seam."],
        ]}, hist_ctx)
        n_panels = neutral["beats"][0]["elements"][0]["panels"]
        self.assertNotIn("status", n_panels[0])
        self.assertNotIn("status", n_panels[1])

    def test_grouping_start_and_source_count_guard(self):
        ctx = _ctx("8 query heads share 2 KV heads equally.", "How many per group?")
        lesson = qb.compile_brief({"say": "Each KV head serves 4 query heads.", "basis": "source", "show": ["split", 8, "query heads", 2, "KV heads"]}, ctx)
        pt = lesson["beats"][0]["elements"][0]
        self.assertEqual(pt["groups"]["start"], 2)
        self.assertEqual(pt["groups"]["choices"], [1, 2, 4, 8])

        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief({"say": "Twelve heads split into groups.", "basis": "source", "show": ["split", 12, "query heads", 3, "KV heads"]}, ctx)
        self.assertEqual(cm.exception.code, "source_mismatch")

    def test_incomplete_evidence_guards_transit_and_time_windows(self):
        transit_ctx = _ctx(
            "Route table: T2 → Docklands → Museum → Central; Docklands ↔ Circle; Museum → Stadium; Central ↔ Circle, Riverside."
        )
        dropped_rec = {
            "say": "The route connects T2 through Docklands and Museum toward Central.",
            "basis": "source",
            "show": ["link", ["T2", "Docklands"], ["Docklands", "Museum"], ["Museum", "Central"]],
        }
        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief(dropped_rec, transit_ctx)
        self.assertEqual(cm.exception.code, "truncated_graph")
        down, meta = qb.compile_brief_or_downgrade(dropped_rec, transit_ctx)
        self.assertTrue(meta["downgraded"])
        self.assertEqual(meta["reason"], "truncated_graph")
        self.assertEqual(down["beats"][0]["elements"][0]["t"], "note")

        app_ctx = _ctx(
            "The heater draws 2,000 watts for three hours each evening, the fridge averages 150 watts around the clock, and the tumble dryer gulps 3,000 watts for forty minutes on laundry day.",
            "Which appliance costs us the most per week?",
        )
        bad_bars = {
            "say": "The heater and fridge use 42 and 25.2 kWh weekly, while laundry frequency is missing.",
            "basis": "source",
            "show": ["bars", "kWh/week", ["Heater", 42], ["Fridge", 25.2], ["Dryer", 2]],
        }
        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief(bad_bars, app_ctx)
        self.assertEqual(cm.exception.code, "mismatched_time_window")
        down2, meta2 = qb.compile_brief_or_downgrade(bad_bars, app_ctx)
        self.assertTrue(meta2["downgraded"])
        self.assertEqual(meta2["reason"], "mismatched_time_window")
        self.assertEqual(down2["beats"][0]["caption"], bad_bars["say"])

        # Even with basis="interpretation", mismatched weekly aggregation is rejected.
        bad_interp_bars = dict(bad_bars, basis="interpretation")
        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief(bad_interp_bars, app_ctx)
        self.assertEqual(cm.exception.code, "mismatched_time_window")
        # Order step slightly over 26 chars downgrades safely, preserving say.
        bs_ctx = _ctx("Binary search checks the middle item and discards half the remaining items.")
        bs_rec = {
            "say": "Each step checks the middle item and discards the half without the target.",
            "basis": "source",
            "show": ["order", "Check the middle item", "Discard the half without the target", "Repeat on the rest"],
        }
        bs_down, bs_meta = qb.compile_brief_or_downgrade(bs_rec, bs_ctx)
        self.assertTrue(bs_meta["downgraded"])
        self.assertEqual(bs_meta["reason"], "form_invalid")
        self.assertEqual(bs_down["beats"][0]["caption"], bs_rec["say"])
        # Valid basis="interpretation" bars keeps sources so _expose_brief_lesson accepts it.
        ok_ctx = _ctx("Annual rainfall: A 200 mm, B 100 mm.")
        ok_bars = qb.compile_brief(
            {"say": "A receives double the annual rainfall of B.", "basis": "interpretation",
             "show": ["bars", "mm/yr", ["A", 200], ["B", 100]]}, ok_ctx,
        )
        self.assertEqual(ok_bars["beats"][0]["sources"], ["s1"])
        self.assertEqual(ok_bars["beats"][0]["basis"], "interpretation")

    def test_table_semantics_rejects_total_rows_in_bars(self):
        table_text = (
            "| Item | Total sales (USD millions) |\n"
            "|---|---:|\n"
            "| North | 10 |\n"
            "| South | 20 |\n"
            "| Total | 30 |"
        )
        ctx = _ctx(table_text)
        bad = {
            "say": "Regional sales are unequal.",
            "basis": "source",
            "show": ["bars", "USD millions", ["North", 10], ["South", 20], ["Total", 30]],
        }
        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief(bad, ctx)
        self.assertEqual(cm.exception.code, "unfair_numeric_comparison")
        down, meta = qb.compile_brief_or_downgrade(bad, ctx)
        self.assertTrue(meta["downgraded"])
        self.assertEqual(meta["reason"], "unfair_numeric_comparison")
        good = dict(bad, show=["bars", "USD millions", ["North", 10], ["South", 20]])
        lesson = qb.compile_brief(good, ctx)
        self.assertEqual(lesson["beats"][0]["elements"][0]["t"], "stage")

    def test_selection_table_object_guards_bars_without_markdown_ocr(self):
        table = {
            "title": "",
            "header": ["Item", "Sales (USD millions)", "Sales (EUR millions)"],
            "rows": [["North", "10", ""], ["South", "", "20"]],
        }
        blocks = [
            {"id": "o1", "text": "Item  Sales (USD millions)  Sales (EUR millions)", "x": 0.14, "y": 0.27, "w": 0.56, "h": 0.025},
            {"id": "o2", "text": "North  10", "x": 0.14, "y": 0.31, "w": 0.2, "h": 0.025},
            {"id": "o3", "text": "South  20", "x": 0.14, "y": 0.35, "w": 0.2, "h": 0.025},
        ]
        rec = {
            "say": "USD and EUR sales are different display units.",
            "basis": "source",
            "show": ["bars", "USD millions", ["North", 10], ["South", 20]],
        }
        control = _ctx("", blocks=blocks)
        control_lesson = qb.compile_brief(copy.deepcopy(rec), control)
        self.assertEqual(control_lesson["beats"][0]["elements"][0]["t"], "stage")

        ctx = _ctx("", blocks=blocks)
        ctx["selection"]["table"] = table
        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief(copy.deepcopy(rec), ctx)
        self.assertEqual(cm.exception.code, "unfair_numeric_comparison")
        down, meta = qb.compile_brief_or_downgrade(copy.deepcopy(rec), ctx)
        self.assertTrue(meta["downgraded"])
        self.assertEqual(meta["reason"], "unfair_numeric_comparison")
        self.assertEqual(down["beats"][0]["elements"][0]["t"], "note")

    def test_shift_flow_bars_and_guards(self):
        ctx = _ctx(
            "Before, direct streaming used 2338 output tokens. Now, compact brief uses 610 output tokens."
        )
        flow_only = qb.compile_brief(
            {"say": "Compact brief moves geometry to local compilers.", "basis": "source",
             "show": ["shift", ["Before", "Stream JSON", "Raw SVG"], ["Now", "Brief", "Compile", "Check"]]},
            ctx,
        )
        els = flow_only["beats"][0]["elements"]
        self.assertEqual(els[0]["t"], "artwork")
        self.assertEqual(els[0]["id"], "shift_flow")
        self.assertEqual(els[-1]["t"], "note")
        self.assertFalse(any(e.get("t") == "stage" for e in els))

        # 4+4 steps stays within max_artwork_shapes (36) and passes contract.
        max_steps = qb.compile_brief(
            {"say": "Four steps changed to four streamlined steps.", "basis": "source",
             "show": ["shift",
                      ["Old", "Parse", "Stream", "Draw", "Retry"],
                      ["New", "Brief", "Compile", "Check", "Paint"]]},
            ctx,
        )
        self.assertLessEqual(len(max_steps["beats"][0]["elements"][0]["shapes"]), lc.LIMITS["max_artwork_shapes"])

        # Duplicate track titles reject cleanly.
        with self.assertRaises(qb.BriefCompileError) as cm:
            qb.compile_brief(
                {"say": "Two tracks share the same label.", "basis": "source",
                 "show": ["shift", ["Pipeline", "A", "B"], ["pipeline", "C", "D"]]},
                ctx,
            )
        self.assertEqual(cm.exception.code, "duplicate_roles")

        # >4 steps downgrades safely without raising invalid_record.
        too_many, meta_many = qb.compile_brief_or_downgrade(
            {"say": "Too many stages downgrade cleanly to prose.", "basis": "source",
             "show": ["shift", ["Before", "1", "2", "3", "4", "5"], ["Now", "A", "B"]]},
            ctx,
        )
        self.assertTrue(meta_many["downgraded"])
        self.assertEqual(meta_many["reason"], "form_invalid")
        self.assertEqual(too_many["beats"][0]["elements"][0]["t"], "note")

        # Mismatched time-window metric downgrades safely.
        app_ctx = _ctx(
            "Heater draws 2000 W three hours each evening; dryer runs 40 minutes on laundry day."
        )
        bad_metric, meta_m = qb.compile_brief_or_downgrade(
            {"say": "Weekly totals cannot be compared without laundry frequency.", "basis": "source",
             "show": ["shift", ["Old", "Estimate", "Sum"], ["New", "Check", "Ask"], ["Energy", "kWh/week", 42, 2]]},
            app_ctx,
        )
        self.assertTrue(meta_m["downgraded"])
        self.assertEqual(meta_m["reason"], "mismatched_time_window")
        self.assertEqual(bad_metric["beats"][0]["elements"][0]["t"], "note")

    def test_quick_aside_fixture_validates_in_python_and_js(self):
        doc = json.loads((FLAGSHIP / "quick_aside.json").read_text())
        chk = lc.validate_lesson(doc["input"], source_ids=doc["source_ids"], verified_crop=doc["verified_crop"])
        self.assertTrue(chk["ok"], chk["errors"])
        js_chk = _node_validate(doc["input"], doc["source_ids"], doc["verified_crop"])
        self.assertTrue(js_chk["ok"], js_chk["errors"])
        panels = doc["input"]["beats"][0]["elements"][0]["panels"]
        self.assertNotEqual(panels[0]["title"], panels[1]["title"])
        self.assertEqual(panels[0]["quote"], panels[1]["quote"])
        self.assertIn(panels[0]["quote"], doc["sources"][0]["text"])

    def test_frozen_forty_experiment_records_compile_or_downgrade_safely(self):
        passages = json.loads((EXP_BRIEF / "passages.json").read_text())
        for name in ("brief-a.json", "brief-b.json"):
            records = json.loads((EXP_BRIEF / name).read_text())
            self.assertEqual(len(records), 20)
            for p, rec in zip(passages, records):
                with self.subTest(file=name, n=p["n"]):
                    ctx = _ctx(p["passage"], p["question"])
                    lesson, meta = qb.compile_brief_or_downgrade(copy.deepcopy(rec), ctx)
                    self.assertEqual(len(lesson["beats"]), 1)
                    chk = lc.validate_lesson(
                        lesson, source_ids=lp.source_ids(ctx), verified_crop=True
                    )
                    self.assertTrue(chk["ok"], chk["errors"])
                    self.assertEqual(lesson["beats"][0]["caption"], rec["say"].strip())
                    self.assertEqual(lq.find_unbound_controls(lesson), [])
                    self.assertIn("downgraded", meta)


class BriefPlannerAndServerTest(unittest.TestCase):
    def setUp(self):
        self._env_names = (
            "HONEYCOMB_SIMPLE_DOCK",
            "HONEYCOMB_CANVAS",
            "HONEYCOMB_CANVAS_V2",
            "HONEYCOMB_CANVAS_OFFLINE",
            "HONEYCOMB_QUICK_EXPLAIN",
            "HONEYCOMB_QUICK_WRITER",
            "HONEYCOMB_QUICK_BRIEF",
        )
        self._env = {k: os.environ.get(k) for k in self._env_names}
        for k in self._env_names:
            os.environ.pop(k, None)
        self._orig = {
            "swarm": server._get_swarm,
            "key": server._load_key,
            "nexus": server._get_nexus,
            "override": server._CANVAS_CLIENT_OVERRIDE,
        }
        self._store = {}

        class _Store:
            def __init__(self, d):
                self.d = d

            def put(self, **kw):
                sid = "snap-1"
                self.d[sid] = kw
                return sid

            def get(self, sid):
                return self.d.get(sid)

        class _Swarm:
            def __init__(self, d):
                self._store = _Store(d)

            def get_snapshot_store(self):
                return self._store

        server._get_swarm = lambda: _Swarm(self._store)
        server._load_key = lambda: "fake-key"
        server._get_nexus = lambda: (_ for _ in ()).throw(AssertionError("live call forbidden"))
        server._CANVAS_CLIENT_OVERRIDE = None
        server._CANVAS_SESSIONS.clear()
        server._CANVAS_REQUESTS.clear()
        self.httpd = server.HoneycombServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        self.httpd.allowed_port = self.port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        server._get_swarm = self._orig["swarm"]
        server._load_key = self._orig["key"]
        server._get_nexus = self._orig["nexus"]
        server._CANVAS_CLIENT_OVERRIDE = self._orig["override"]
        server._CANVAS_SESSIONS.clear()
        server._CANVAS_REQUESTS.clear()
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _req(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Host": "127.0.0.1:%d" % self.port}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(data))
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        return resp, raw

    def _sse(self, raw):
        out = []
        for frame in raw.decode().split("\n\n"):
            if not frame.strip():
                continue
            ev, data = None, None
            for line in frame.splitlines():
                if line.startswith("event: "):
                    ev = line[7:]
                elif line.startswith("data: "):
                    data = json.loads(line[6:])
            out.append((ev, data))
        return out

    def test_health_and_negotiation_matrix(self):
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        os.environ["HONEYCOMB_QUICK_EXPLAIN"] = "1"
        _, raw = self._req("GET", "/api/health")
        h = json.loads(raw)
        self.assertTrue(h.get("quick_explain"))
        self.assertNotIn("quick_writer", h)

        os.environ["HONEYCOMB_QUICK_WRITER"] = "brief"
        _, raw = self._req("GET", "/api/health")
        h = json.loads(raw)
        self.assertEqual(h.get("quick_writer"), "brief")

        # Client WITHOUT quick_writer: "brief" still uses the direct writer.
        direct_client = FakeBriefClient(json.dumps({
            "id": "b1", "caption": "Conduit links chamber to crater.",
            "basis": "source", "sources": ["o1"],
            "elements": [{"t": "text", "id": "w1", "text": "chamber -> conduit -> crater"}],
        }))
        server._CANVAS_CLIENT_OVERRIDE = direct_client
        blocks = [{"id": "o1", "text": "The central conduit connects the magma chamber to the crater.", "x": 0.2, "y": 0.3, "w": 0.5, "h": 0.05}]
        resp, raw = self._req("POST", "/api/explain-region", {
            "canvas_v": 2, "request_id": "r-direct-1", "session_id": "s-d",
            "crop_b64": "ZmFrZQ==", "crop_rect": CROP_RECT,
            "ocr_blocks": blocks, "prompt": "", "quick_explain": True,
        })
        self.assertEqual(resp.status, 200)
        self.assertIn("quick tutor", direct_client.messages[0]["content"])
        self.assertNotIn('"show":[...]', direct_client.messages[0]["content"])
        self.assertEqual(direct_client.calls, 1)

        # Client WITH quick_writer: "brief" uses the compact brief writer and zero image jobs.
        brief_client = FakeBriefClient(json.dumps({
            "say": "The conduit carries magma from the magma chamber up to the crater.",
            "basis": "source",
            "show": ["cutaway", "conduit"],
        }) + "\nTRAILING NOISE")
        server._CANVAS_CLIENT_OVERRIDE = brief_client
        gen_calls = []
        with mock.patch.object(image_gen, "is_configured", return_value=True), \
                mock.patch.object(image_gen, "generate_illustration", side_effect=lambda *a, **k: gen_calls.append(a)):
            resp, raw = self._req("POST", "/api/explain-region", {
                "canvas_v": 2, "request_id": "r-brief-1", "session_id": "s-b",
                "crop_b64": "ZmFrZQ==", "crop_rect": CROP_RECT,
                "ocr_blocks": blocks, "prompt": "What is a conduit?",
                "quick_explain": True, "quick_writer": "brief",
            })
        self.assertEqual(resp.status, 200)
        events = self._sse(raw)
        done = events[-1][1]
        self.assertEqual(events[-1][0], "swarm_done")
        self.assertEqual(done["quick_writer"], "brief")
        self.assertEqual(done["assets_emitted"], 0)
        self.assertEqual(gen_calls, [])
        self.assertEqual(brief_client.calls, 1)
        self.assertIn('"show":[...]', brief_client.messages[0]["content"])
        updates = [d for ev, d in events if ev == "lesson_update"]
        self.assertEqual(updates[-1]["lesson"]["beats"][0]["elements"][0]["t"], "artwork")

        # Follow-up returns to full v2 (never quick or brief).
        fu_client = FakeBriefClient(json.dumps({
            "subject": "Magma", "depth": "simple", "anchor": "o1",
        }) + "\n" + json.dumps({
            "id": "f1", "caption": "Heat lowers rock density.", "basis": "background",
            "elements": [{"t": "text", "id": "fw1", "text": "Hotter rock rises."}],
        }))
        server._CANVAS_CLIENT_OVERRIDE = fu_client
        resp, raw = self._req("POST", "/api/explain-screen", {
            "canvas_v": 2, "request_id": "r-fu-1", "session_id": "s-b",
            "followup": True, "question": "Why does magma rise?",
            "prior_request_id": "r-brief-1", "blocks": blocks,
            "quick_explain": True, "quick_writer": "brief",
        })
        self.assertEqual(resp.status, 200)
        self.assertIn("blackboard", fu_client.messages[0]["content"])
        self.assertEqual(fu_client.calls, 1)

    def test_circle_table_object_reaches_compact_guard(self):
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        os.environ["HONEYCOMB_QUICK_EXPLAIN"] = "1"
        os.environ["HONEYCOMB_QUICK_WRITER"] = "brief"
        record = {
            "say": "USD and EUR sales are different display units.",
            "basis": "source",
            "show": ["bars", "USD millions", ["North", 10], ["South", 20]],
        }
        client = FakeBriefClient(json.dumps(record))
        server._CANVAS_CLIENT_OVERRIDE = client
        blocks = [
            {"id": "o1", "text": "Item  Sales (USD millions)  Sales (EUR millions)", "x": 0.14, "y": 0.27, "w": 0.56, "h": 0.025},
            {"id": "o2", "text": "North  10", "x": 0.14, "y": 0.31, "w": 0.2, "h": 0.025},
            {"id": "o3", "text": "South  20", "x": 0.14, "y": 0.35, "w": 0.2, "h": 0.025},
        ]
        table = {
            "title": "",
            "header": ["Item", "Sales (USD millions)", "Sales (EUR millions)"],
            "rows": [["North", "10", ""], ["South", "", "20"]],
        }

        def payload(rid, include_table):
            body = {
                "canvas_v": 2, "request_id": rid, "session_id": "s-table-guard",
                "crop_b64": "ZmFrZQ==", "crop_rect": CROP_RECT,
                "ocr_blocks": blocks, "prompt": "",
                "quick_explain": True, "quick_writer": "brief",
            }
            if include_table:
                body["table"] = table
            return body

        resp, raw = self._req("POST", "/api/explain-region", payload("r-no-table", False))
        self.assertEqual(resp.status, 200)
        events = self._sse(raw)
        updates = [d for ev, d in events if ev == "lesson_update" and d.get("final")]
        control_elements = updates[-1]["lesson"]["beats"][0]["elements"]
        self.assertEqual(control_elements[0]["t"], "stage")

        resp, raw = self._req("POST", "/api/explain-region", payload("r-with-table", True))
        self.assertEqual(resp.status, 200)
        events = self._sse(raw)
        updates = [d for ev, d in events if ev == "lesson_update" and d.get("final")]
        guarded_elements = updates[-1]["lesson"]["beats"][0]["elements"]
        self.assertEqual(guarded_elements[0]["t"], "note")

        bad_table = dict(table, rows=[["North", "10"]])
        bad_payload = payload("r-bad-table", False)
        bad_payload["table"] = bad_table
        resp, raw = self._req("POST", "/api/explain-region", bad_payload)
        self.assertEqual(resp.status, 400)
        self.assertIn(b"Invalid table payload", raw)

    def test_crop_privacy_and_offline_local_brief(self):
        # Text present without ink: crop image is NOT sent to the model.
        ctx_text = _ctx("An allele is a variant gene.", crop_image=CROP_IMAGE)
        msgs = lp.build_quick_brief_messages(ctx_text)
        self.assertIsInstance(msgs[1]["content"], str)
        self.assertNotIn("image_url", msgs[1]["content"])

        # Empty OCR: crop image IS sent.
        ctx_empty = _ctx("", blocks=[], crop_image=CROP_IMAGE)
        msgs2 = lp.build_quick_brief_messages(ctx_empty)
        self.assertIsInstance(msgs2[1]["content"], list)
        self.assertEqual(msgs2[1]["content"][1]["type"], "image_url")

        # Offline brief planner: zero model calls, valid single beat.
        ctx_part = _ctx("8 query heads share 2 KV heads evenly.")
        usage = {}
        lesson = lp.stream_lesson(None, ctx_part, usage=usage)
        self.assertEqual(usage["model_requests"], 0)
        self.assertEqual(usage["quick_writer"], "brief")
        self.assertEqual(lesson["beats"][0]["elements"][0]["t"], "partition")
        self.assertEqual(lesson["beats"][0]["elements"][0]["groups"]["start"], 2)


if __name__ == "__main__":
    unittest.main()
