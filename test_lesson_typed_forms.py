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
